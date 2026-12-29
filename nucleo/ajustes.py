"""
La ventana de Ajustes (nucleo.Ajustes): el formulario, la página, el logo, descargar y cargar la configuración (los
Ajustes en JSON) y el contexto que llevan todas las páginas (nombre de la organización, subtítulo, pie y enlace al
código fuente).
"""
import base64
import json

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import http_date
from django.views.decorators.http import require_POST

from .models import Ajustes
from .formularios import FormularioBase
from .nagios import PERMISOS as PERMISOS_NAGIOS
from .peticion import una_vez

LOGO_MAXIMO = 256 * 1024
CONFIGURACION_MAXIMA = 2 * LOGO_MAXIMO       # el logo en base64 y lo demás
# los primeros bytes de cada formato admitido; SVG no, que puede llevar código
FORMATOS = (
    (b'\x89PNG\r\n\x1a\n', 'image/png'),
    (b'\xff\xd8\xff', 'image/jpeg'),
)


def tipo_de_imagen(datos):
    """El tipo MIME de la imagen por sus primeros bytes; None si no es PNG, JPEG ni WebP."""
    datos = bytes(datos or b'')
    for firma, tipo in FORMATOS:
        if datos.startswith(firma):
            return tipo
    if datos[:4] == b'RIFF' and datos[8:12] == b'WEBP':
        return 'image/webp'
    return None


def leidos():
    """Los Ajustes para pintar la página: los piden la plantilla base, el menú, las tablas y los filtros, y se leen
    una sola vez por petición. Para cambiarlos, Ajustes.actuales() (no comparte el objeto con la página)."""
    return una_vez('ajustes', Ajustes.actuales)


def contexto(request):
    """Todas las páginas (también la de entrar) llevan los ajustes."""
    return {'ajustes': leidos()}


def usa_vrf():
    return leidos().usa_vrf


class AjustesFormulario(FormularioBase):
    GRUPOS = [
        ('Organización', ['nombre', 'subtitulo', 'pie', 'logo_fichero', 'quitar_logo', 'primeros_pasos']),
        ('Formato', ['moneda', 'separador_decimal']),
        ('Código fuente', ['enlace_codigo', 'url_codigo']),
        ('Licencias y certificados', ['dias_aviso']),
        ('Red', ['usa_vrf', 'dias_ip_reciente', 'dias_candidata']),
        ('Escáner', ['minutos_escaner', 'horas_apagada', 'macs_por_puerto', 'dias_avistamientos', 'minutos_snmp']),
        ('Escaneo de puertos', ['frecuencia_puertos', 'puertos_escaner', 'frecuencia_amplio', 'puertos_amplio',
                                'ritmo_amplio']),
        ('Software instalado', ['dias_software_sin_ver', 'software_que_no_se_apunta']),
        ('Seguridad', ['doble_factor']),
    ]
    # no son obligatorios: vacíos, su valor por defecto
    CON_DEFECTO = ('moneda', 'dias_aviso', 'dias_ip_reciente', 'dias_candidata', 'minutos_escaner', 'horas_apagada',
                   'macs_por_puerto', 'dias_avistamientos', 'minutos_snmp', 'dias_software_sin_ver', 'ritmo_amplio')
    # tampoco el separador ni el escaneo amplio (desplegables: si no llegan, el de por defecto), sin decirlo en su ayuda
    SIN_AYUDA_DE_DEFECTO = ('separador_decimal', 'frecuencia_amplio')
    logo_fichero = forms.FileField(label='logo', required=False,
                                   help_text='PNG, JPEG o WebP, de 256 KB como mucho. Se ve sobre fondo oscuro, '
                                             'a 40 píxeles de alto.',
                                   widget=forms.FileInput(attrs={'accept': 'image/png,image/jpeg,image/webp'}))
    quitar_logo = forms.BooleanField(label='quitar el logo', required=False)

    class Meta:
        model = Ajustes
        fields = ['nombre', 'subtitulo', 'pie', 'primeros_pasos', 'moneda', 'separador_decimal', 'enlace_codigo',
                  'url_codigo', 'dias_aviso', 'usa_vrf', 'dias_ip_reciente', 'dias_candidata', 'minutos_escaner',
                  'horas_apagada', 'macs_por_puerto', 'dias_avistamientos', 'minutos_snmp', 'frecuencia_puertos',
                  'puertos_escaner', 'frecuencia_amplio', 'puertos_amplio', 'ritmo_amplio', 'dias_software_sin_ver',
                  'software_que_no_se_apunta', 'doble_factor']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre in self.CON_DEFECTO:
            campo = self.fields[nombre]
            campo.required = False
            campo.help_text = f'{campo.help_text} Vacío: {Ajustes._meta.get_field(nombre).default}.'
        for nombre in self.SIN_AYUDA_DE_DEFECTO + ('doble_factor',):
            self.fields[nombre].required = False
        self.fields['moneda'].widget.attrs.update({'maxlength': 3, 'size': 3, 'autocapitalize': 'characters',
                                                   'style': 'text-transform: uppercase'})
        # nombres de paquetes: sin corrector ni mayúscula al principio
        self.fields['software_que_no_se_apunta'].widget.attrs.update({'rows': 6, 'spellcheck': 'false',
                                                                      'autocapitalize': 'off'})

    def clean_moneda(self):
        # eur o « usd »: el código, en mayúsculas (lo comprueba el validador del modelo)
        return (self.cleaned_data.get('moneda') or '').strip().upper()

    def clean_logo_fichero(self):
        fichero = self.cleaned_data.get('logo_fichero')
        if not fichero:
            return None
        if fichero.size > LOGO_MAXIMO:
            raise forms.ValidationError('El logo pasa de 256 KB.')
        datos = fichero.read()
        if not tipo_de_imagen(datos):
            raise forms.ValidationError('El logo tiene que ser una imagen PNG, JPEG o WebP.')
        return fichero.name[-120:], datos

    def clean_puertos_escaner(self):
        from escaner.puertos import lista_de_puertos
        texto = self.cleaned_data.get('puertos_escaner', '')
        try:
            lista_de_puertos(texto)
        except ValueError as e:
            raise forms.ValidationError(str(e)) from None
        return texto

    def clean_puertos_amplio(self):
        from escaner.puertos import lista_amplia
        texto = self.cleaned_data.get('puertos_amplio', '')
        try:
            lista_amplia(texto)
        except ValueError as e:
            raise forms.ValidationError(str(e)) from None
        return texto

    def clean_software_que_no_se_apunta(self):
        # se guarda limpia: una línea por programa, sin repetir ni vacías (snmp/software.py)
        from escaner.snmp.software import lineas_que_no_se_apuntan
        try:
            return '\n'.join(lineas_que_no_se_apuntan(self.cleaned_data.get('software_que_no_se_apunta', '')))
        except ValueError as e:
            raise forms.ValidationError(str(e)) from None

    def clean_doble_factor(self):
        # obligatorio sin la clave de cifrado del servidor: nadie podría activarlo, y nadie podría entrar
        from accesos.doble_factor import problema
        # si no llega (un formulario o una configuración de antes de este ajuste), se queda como estaba
        valor = self.cleaned_data.get('doble_factor') or self.instance.doble_factor or 'nadie'
        if valor != 'nadie' and problema():
            raise forms.ValidationError(f'No se puede hacer obligatorio. {problema()}')
        return valor

    def clean(self):
        datos = super().clean()
        if datos.get('enlace_codigo') and not datos.get('url_codigo'):
            self.add_error('url_codigo', 'Pon la dirección del código fuente o quita el enlace.')
        for nombre in self.CON_DEFECTO + self.SIN_AYUDA_DE_DEFECTO:
            if nombre in datos and datos[nombre] in (None, ''):
                datos[nombre] = Ajustes._meta.get_field(nombre).default
        return datos

    def save(self, commit=True):
        ajustes = super().save(commit=False)
        nuevo = self.cleaned_data.get('logo_fichero')
        if nuevo:
            ajustes.logo_nombre, ajustes.logo = nuevo
        elif self.cleaned_data.get('quitar_logo'):
            ajustes.logo_nombre, ajustes.logo = '', None
        if commit:
            ajustes.save()
        return ajustes


# los catálogos que se gestionan desde Ajustes: (nombre, tabla, icono). Sale cada uno si su tabla
# tiene página (los que aún no existen salen solos cuando la tengan) y quien mira puede verla
CATALOGOS = [
    ('Categorías de máquina', 'maquinas.CategoriaMaquina', 'ti-category'),
    ('Sistemas operativos', 'maquinas.SistemaOperativo', 'ti-brand-windows'),
    ('Tipos de periférico', 'perifericos.TipoPeriferico', 'ti-printer'),
    ('Ubicaciones', 'ubicaciones.Ubicacion', 'ti-map-pin'),
    ('Campos personalizados', 'nucleo.CampoPersonalizado', 'ti-forms'),
]


def catalogos(usuario):
    """[{'nombre', 'url', 'icono'}] de los catálogos de CATALOGOS que tienen página y el usuario puede ver."""
    from django.apps import apps

    from .ficha import permiso, url_de
    enlaces = []
    for nombre, tabla, icono in CATALOGOS:
        try:
            modelo = apps.get_model(tabla)
        except LookupError:
            continue
        url = url_de(modelo, 'lista')
        if url and usuario.has_perm(permiso(modelo, 'view')):
            enlaces.append({'nombre': nombre, 'url': url, 'icono': icono})
    return enlaces


@login_required
@permission_required('nucleo.change_ajustes', raise_exception=True)
def ajustes(request):
    actuales = Ajustes.actuales()
    formulario = AjustesFormulario(request.POST or None, request.FILES or None, instance=actuales)
    if request.method == 'POST' and formulario.is_valid():
        formulario.save()
        messages.success(request, 'Ajustes guardados.')
        return redirect('nucleo:ajustes')
    return render(request, 'nucleo/ajustes.html', {'form': formulario, 'titulo': 'Ajustes',
                                                   'catalogos': catalogos(request.user),
                                                   'dominio': estado_del_dominio(request.user),
                                                   'nagios': request.user.has_perms(PERMISOS_NAGIOS)})


def estado_del_dominio(usuario):
    """Para la tarjeta «Dominio» de Ajustes (None si no lo puede cambiar): si está activado y cuántas cuentas del
    dominio hay. Sin crear la fila si falta."""
    if not usuario.has_perm('nucleo.change_dominio'):
        return None
    from .dominio import cuentas_del_dominio
    from .models import Dominio
    guardado = Dominio.objects.filter(pk=1).first()
    return {'activo': bool(guardado and guardado.activo), 'configurado': bool(guardado and guardado.servidores),
            'cuentas': cuentas_del_dominio().count()}


def configuracion(ajustes):
    """Los Ajustes para el JSON: los campos de la página y el logo, en base64."""
    datos = {campo: getattr(ajustes, campo) for campo in AjustesFormulario.Meta.fields}
    datos['logo_nombre'] = ajustes.logo_nombre
    datos['logo'] = base64.b64encode(ajustes.logo).decode() if ajustes.logo else None
    return datos


@login_required
@permission_required('nucleo.change_ajustes', raise_exception=True)
def descargar_configuracion(request):
    respuesta = JsonResponse(configuracion(Ajustes.actuales()), json_dumps_params={'ensure_ascii': False, 'indent': 2})
    respuesta['Content-Disposition'] = 'attachment; filename="configuracion.json"'
    return respuesta


@require_POST
@login_required
@permission_required('nucleo.change_ajustes', raise_exception=True)
def cargar_configuracion(request):
    """Un JSON de descargar_configuracion: lo que no trae se queda como está y lo que trae pasa por el formulario."""
    actuales = Ajustes.actuales()
    datos = configuracion(actuales)
    fichero = request.FILES.get('configuracion')
    try:
        cargados = json.loads(fichero.read()) if fichero and fichero.size <= CONFIGURACION_MAXIMA else None
        if not isinstance(cargados, dict):
            raise ValueError
        desconocidos = sorted(set(cargados) - set(datos))
        if desconocidos:
            raise forms.ValidationError(f'no sé qué es {", ".join(desconocidos)}.')
        # cada uno, del tipo de JSON con el que se descarga (el logo, texto); null, solo donde el campo lo admite
        tipos = {**{campo: type(valor) for campo, valor in datos.items()}, 'logo': str}
        mal = sorted(c for c, v in cargados.items()
                     if type(v) is not tipos[c] and not (v is None and Ajustes._meta.get_field(c).null))
        if mal:
            raise forms.ValidationError(f'{", ".join(mal)}: no es del tipo del fichero que se descarga '
                                        '(texto, número o true/false).')
        datos.update(cargados)
        logo = base64.b64decode(datos['logo'] or '', validate=True)
        ficheros = {'logo_fichero': SimpleUploadedFile(datos['logo_nombre'] or 'logo', logo)} if logo else {}
    except forms.ValidationError as e:
        error = e.message
    except (ValueError, RecursionError):    # el JSON (también uno muy anidado) o el base64
        error = ('no es un fichero de configuración (el JSON de «Descargar la configuración», de '
                 f'{CONFIGURACION_MAXIMA // 1024} KB o menos).')
    else:
        formulario = AjustesFormulario({**datos, 'quitar_logo': not logo}, ficheros, instance=actuales)
        if formulario.is_valid():
            formulario.save()
            messages.success(request, 'Configuración cargada.')
            return redirect('nucleo:ajustes')
        error = '; '.join(f'{campo}: {" ".join(lista)}' for campo, lista in formulario.errors.items())
    messages.error(request, f'No se ha cargado la configuración: {error}')
    return redirect('nucleo:ajustes')


def logo(request):
    """El logo, sin pedir sesión: sale también en la página de entrar."""
    actuales = Ajustes.actuales()
    tipo = tipo_de_imagen(actuales.logo)
    if not tipo:
        raise Http404
    respuesta = HttpResponse(bytes(actuales.logo), content_type=tipo)
    respuesta['Last-Modified'] = http_date(actuales.modificado.timestamp())
    # la URL lleva ?v=<fecha de cambio>: el navegador la puede guardar mucho tiempo
    respuesta['Cache-Control'] = 'public, max-age=31536000, immutable'
    respuesta['Content-Security-Policy'] = "default-src 'none'"
    return respuesta
