"""
Ajustes → Dominio: entrar con las cuentas del dominio (nucleo.Dominio; docs/guia/ldap.md). Lo configura y lo prueba
quien puede cambiarlo (nucleo.change_dominio: los superusuarios), y la misma página lista las cuentas del dominio para
darles o quitarles el permiso de edición (auth.change_user, también de los superusuarios).

- La contraseña de la cuenta de búsqueda solo se escribe: se guarda cifrada, no se vuelve a enseñar (ni en la página ni
  en el informe de un error: sensitive_post_parameters) y, vacía, se queda la que había.
- La guardada solo se manda a los servidores, y con el certificado, con los que se guardó: si cambian, hay que volver a
  escribirla, para guardar y para probar. Así nadie la saca apuntando el dominio a un servidor suyo.
- «Probar conexión» prueba lo escrito en el formulario, sin guardarlo (nucleo/dominio.prueba): con htmx, el resultado
  sale debajo sin recargar la página (y sin perder la contraseña escrita); sin JavaScript, la página entera.
- Cada cambio, cada prueba y cada permiso que se da se apuntan en el registro de la aplicación (logger
  «nucleo.auditoria»): quién y qué, nunca la contraseña.
"""
import logging

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from descubrimiento import cifrado

from . import dominio as configuracion
from .formularios import FormularioBase
from .htmx import solo_la_tabla
from .models import Dominio

registro = logging.getLogger('nucleo.auditoria')
PERMISO = 'nucleo.change_dominio'
PERMISO_CUENTAS = 'auth.change_user'


def sin_clave_de_cifrado():
    """Por qué no se puede guardar ahora la contraseña de la cuenta de búsqueda ('' si se puede): se guarda cifrada con
    la clave del servidor (descubrimiento/cifrado.py), y falta o es muy corta."""
    if not cifrado.problema():
        return ''
    return (f'La clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO, en el .env) falta o tiene menos de '
            f'{cifrado.MINIMO} caracteres: sin ella no se puede guardar la contraseña de la cuenta de búsqueda, porque '
            f'se guarda cifrada con ella. La pone actualizar.sh si falta: quien administra el servidor tiene que '
            f'ejecutarlo.')


class DominioFormulario(FormularioBase):
    GRUPOS = [
        ('Conexión', ['activo', 'tipo', 'servidores', 'base']),
        ('Cuenta de búsqueda (solo lectura)', ['cuenta', 'nueva_clave']),
        ('Certificado', ['ca']),
        ('Avanzado', ['filtro']),
    ]
    nueva_clave = forms.CharField(
        label='contraseña de la cuenta de búsqueda', required=False, strip=False, max_length=256,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}))

    class Meta:
        model = Dominio
        fields = ['activo', 'tipo', 'servidores', 'base', 'cuenta', 'ca', 'filtro']
        widgets = {'ca': forms.Textarea(attrs={'rows': 4, 'spellcheck': 'false', 'class': 'font-monospace'}),
                   'servidores': forms.TextInput(attrs={'spellcheck': 'false'}),
                   'base': forms.TextInput(attrs={'spellcheck': 'false'}),
                   'cuenta': forms.TextInput(attrs={'spellcheck': 'false', 'autocomplete': 'off'}),
                   'filtro': forms.TextInput(attrs={'spellcheck': 'false'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # cómo estaba antes de este formulario: la contraseña guardada solo va adonde se guardó
        self.guardado = Dominio.objects.filter(pk=1).first() or Dominio()
        guardada = self.guardado
        if guardada.clave:
            cuando = timezone.localtime(guardada.clave_escrita) if guardada.clave_escrita else None
            texto = f'Guardada{f" el {cuando:%d/%m/%Y a las %H:%M}" if cuando else ""}: vacía, se queda la que hay.'
            if not guardada.clave_legible:
                texto = ('La guardada no se puede leer con la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO): '
                         'vuelve a escribirla.')
        else:
            texto = 'No hay ninguna guardada.'
        self.fields['nueva_clave'].help_text = (f'{texto} Se guarda cifrada y no se vuelve a enseñar. Si cambias los '
                                                'servidores o el certificado, vuelve a escribirla.')
        self.fields['ca'].max_length = configuracion.CA_MAXIMA

    def clean_servidores(self):
        direcciones, _ = configuracion.servidores(self.cleaned_data.get('servidores', ''))
        return ' '.join(direcciones)

    def clean_base(self):
        base = (self.cleaned_data.get('base') or '').strip()
        return configuracion.dn(base) if base else ''

    def clean_cuenta(self):
        return (self.cleaned_data.get('cuenta') or '').strip()

    def clean_ca(self):
        pem = (self.cleaned_data.get('ca') or '').replace('\r\n', '\n').strip()
        if pem:
            configuracion.certificados(pem)
        return pem

    def clean_filtro(self):
        texto = (self.cleaned_data.get('filtro') or '').strip()
        if texto:
            configuracion.comprueba_filtro(texto)
        return texto

    def otro_destino(self):
        """Si lo escrito manda la contraseña a otro sitio que la guardada: otro servidor u otra CA."""
        datos = self.cleaned_data
        nuevos = set(datos.get('servidores', '').split()) - set(self.guardado.servidores.split())
        return bool(nuevos) or datos.get('ca', '') != self.guardado.ca

    def clean(self):
        datos = super().clean()
        if self.errors:
            return datos
        if datos.get('activo') or getattr(self, 'para_probar', False):
            if not datos.get('servidores'):
                self.add_error('servidores', 'Faltan los servidores (por ejemplo, ldaps://dc1.example.org).')
            if not datos.get('base'):
                self.add_error('base', 'Falta dónde se buscan las personas (por ejemplo, dc=example,dc=org).')
        nueva = datos.get('nueva_clave', '')
        if not datos.get('cuenta'):
            if nueva:
                self.add_error('nueva_clave', 'Sin cuenta de búsqueda no hace falta contraseña: escribe también la '
                                              'cuenta, o deja las dos vacías para buscar sin entrar.')
            return datos
        if nueva and sin_clave_de_cifrado():
            self.add_error('nueva_clave', sin_clave_de_cifrado())
        elif not nueva:
            if not self.guardado.clave:
                self.add_error('nueva_clave', 'Escribe la contraseña de la cuenta de búsqueda.')
            elif not self.guardado.clave_legible:
                self.add_error('nueva_clave', 'La guardada no se puede leer con la clave de cifrado del servidor: '
                                              'vuelve a escribirla.')
            elif self.otro_destino():
                self.add_error('nueva_clave', 'Has cambiado los servidores o el certificado: vuelve a escribir la '
                                              'contraseña. La guardada solo se manda adonde se guardó.')
        return datos

    def clave(self):
        """La contraseña de la cuenta de búsqueda en claro: la escrita o, vacía, la guardada ('' sin cuenta)."""
        if not self.cleaned_data.get('cuenta'):
            return ''
        return self.cleaned_data.get('nueva_clave') or self.guardado.lee_clave()

    def save(self, commit=True):
        dominio = super().save(commit=False)
        if not dominio.cuenta:
            dominio.pon_clave('')
        elif self.cleaned_data.get('nueva_clave'):
            dominio.pon_clave(self.cleaned_data['nueva_clave'])
        if commit:
            dominio.save()
        return dominio


class NuevaCuentaFormulario(forms.Form):
    usuario = forms.CharField(label='usuario del dominio', max_length=150,
                              help_text='Solo el usuario, sin el dominio: nombre.apellido, no DOMINIO\\nombre.apellido.')
    edicion = forms.BooleanField(label='con permiso de edición', required=False,
                                 help_text='Sin marcar, «Solo lectura».')

    def clean_usuario(self):
        usuario = self.cleaned_data['usuario'].strip().lower()
        if any(c in usuario for c in '\\@ /'):
            raise ValidationError('Solo el usuario, sin el dominio ni espacios.')
        if get_user_model().objects.filter(username__iexact=usuario).exists():
            raise ValidationError('Ya hay una cuenta con ese usuario.')
        return usuario


def _contexto(request, formulario, resultado=None):
    puede_cuentas = request.user.has_perm(PERMISO_CUENTAS)
    cuentas = []
    if puede_cuentas:
        cuentas = [{'cuenta': c, 'permiso': configuracion.permiso(c)} for c in configuracion.cuentas_del_dominio()]
    guardado = formulario.guardado
    certificados = []
    if guardado.ca:
        try:
            certificados = configuracion.certificados(guardado.ca)
        except ValidationError:
            certificados = []
    return {'form': formulario, 'titulo': 'Dominio', 'resultado': resultado, 'guardado': guardado,
            'certificados': certificados, 'puede_cuentas': puede_cuentas,
            'puede_crear': request.user.has_perm('auth.add_user'), 'cuentas': cuentas,
            'nueva_cuenta': NuevaCuentaFormulario(), 'usuario_prueba': request.POST.get('usuario_prueba', '').strip(),
            'sin_clave_servidor': sin_clave_de_cifrado()}


@login_required
@permission_required(PERMISO, raise_exception=True)
@sensitive_post_parameters('nueva_clave')
@never_cache
def dominio(request):
    formulario = DominioFormulario(request.POST or None, instance=Dominio.actual())
    if request.method == 'POST' and formulario.is_valid():
        guardado = formulario.save()
        registro.info('Dominio: %s lo guarda (%s, servidores: %s)', request.user.get_username(),
                      'activado' if guardado.activo else 'desactivado', guardado.servidores or '-')
        messages.success(request, 'Dominio guardado.' + (' Ya se puede entrar con las cuentas del dominio.'
                                                         if guardado.activo else ''))
        return redirect('nucleo:dominio')
    return render(request, 'nucleo/dominio.html', _contexto(request, formulario))


@require_POST
@login_required
@permission_required(PERMISO, raise_exception=True)
@sensitive_post_parameters('nueva_clave')
@never_cache
def probar(request):
    """«Probar conexión» con lo escrito en el formulario, sin guardar nada. Con htmx, solo el resultado."""
    formulario = DominioFormulario(request.POST, instance=Dominio.actual())
    formulario.para_probar = True
    resultado = None
    if formulario.is_valid():
        usuario = request.POST.get('usuario_prueba', '').strip()[:150]
        resultado = configuracion.prueba(formulario.instance, formulario.clave(), usuario=usuario)
        registro.info('Dominio: %s prueba la conexión (servidores: %s%s): %s', request.user.get_username(),
                      formulario.instance.servidores, f', usuario {usuario}' if usuario else '',
                      'bien' if resultado.bien else 'con errores')
    ctx = {**_contexto(request, formulario, resultado), 'probado': True}
    if solo_la_tabla(request):
        return render(request, 'nucleo/inc/dominio_prueba.html', ctx)
    return render(request, 'nucleo/dominio.html', ctx)


@require_POST
@login_required
@permission_required(PERMISO_CUENTAS, raise_exception=True)
def cuentas(request):
    """Las cuentas del dominio: darles o quitarles el permiso de edición, o crear una antes de que entre (sin
    contraseña del inventario: entra con la del dominio, con el permiso que se le da aquí)."""
    volver = reverse('nucleo:dominio') + '#cuentas'
    if 'usuario' in request.POST:
        if not request.user.has_perm('auth.add_user'):
            messages.error(request, 'No puedes crear cuentas.')
            return redirect(volver)
        formulario = NuevaCuentaFormulario(request.POST)
        if not formulario.is_valid():
            messages.error(request, 'No se ha creado la cuenta: ' + ' '.join(
                e for lista in formulario.errors.values() for e in lista))
            return redirect(volver)
        usuario, edicion = formulario.cleaned_data['usuario'], formulario.cleaned_data['edicion']
        try:
            with transaction.atomic():
                cuenta = get_user_model().objects.create_user(username=usuario, password=None)
                configuracion.da_permiso(cuenta, edicion)
        except LookupError as e:
            messages.error(request, f'No se ha creado la cuenta: {e}.')
            return redirect(volver)
        registro.info('Dominio: %s crea la cuenta del dominio %s (%s)', request.user.get_username(), usuario,
                      'edición' if edicion else 'solo lectura')
        messages.success(request, f'Cuenta «{usuario}» creada, {"con permiso de edición" if edicion else "en «Solo lectura»"}: '
                                  'entra con su contraseña del dominio.')
        return redirect(volver)
    numero = request.POST.get('cuenta', '')
    if not (numero.isascii() and numero.isdigit()):
        raise Http404
    cuenta = get_object_or_404(configuracion.cuentas_del_dominio(), pk=numero)
    edicion = request.POST.get('edicion') == '1'
    try:
        configuracion.da_permiso(cuenta, edicion)
    except LookupError as e:
        messages.error(request, f'No se ha cambiado el permiso: {e}.')
        return redirect(volver)
    registro.info('Dominio: %s %s el permiso de edición a %s', request.user.get_username(),
                  'da' if edicion else 'quita', cuenta.get_username())
    messages.success(request, f'«{cuenta.get_username()}»: {"con permiso de edición" if edicion else "solo lectura"}.')
    return redirect(volver)
