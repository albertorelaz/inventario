from django import forms
from django.core.exceptions import ValidationError
from django.utils.text import capfirst

from aplicaciones.formularios import AplicacionFormulario, TextoConSugerencias
from escaner.snmp.cliente import CLAVE_MINIMA, Credenciales, ErrorSNMP
from maquinas.formularios import MaquinaFormulario
from nucleo.formularios import FormularioBase

from . import cifrado
from .models import (DE_API, DE_HIPERVISOR, DE_REDFISH, DE_SERIE, DETECTADOS, MAS_ADELANTE, SECRETOS, VERSION_SNMP,
                     EquipoDescubierto, PerfilAcceso, TipoPerfil, WebEncontrada)

# el campo del formulario de cada secreto: no se llaman como los del modelo, para que no salgan en su plantilla ni en
# lo exportado (que se sacan de los campos del formulario que son del modelo)
CAMPO_SECRETO = {s: f'nueva_{s}' for s in SECRETOS}
# de qué campo es cada error de Credenciales.comprueba() (escaner/snmp/cliente.py), por lo que dice
DONDE_VA = (('comunidad', CAMPO_SECRETO['comunidad']), ('usuario', 'usuario'), ('sin autenticación', 'cifrado'),
            ('clave de autenticación', CAMPO_SECRETO['clave_autenticacion']),
            ('clave de cifrado', CAMPO_SECRETO['clave_cifrado']))
SOLO_SE_ESCRIBE = 'Solo se escribe: no se vuelve a enseñar. Al editar, vacía = se queda la que había.'
# el secreto de un perfil de hipervisor no se queda si cambian el tipo, el servidor o las huellas (_se_queda)
OTRO_SERVIDOR = ('Con otro servidor, al cambiar el tipo del perfil, al añadir una huella del certificado o al '
                 'quitarlas todas, se vuelve a escribir.')
# y la clave de API del cortafuegos, si se añade una huella o se quitan todas (sin escribirla otra vez, se borra)
OTRA_HUELLA = ('Al añadir una huella del certificado o al quitarlas todas, se vuelve a escribir (o a obtener): si no, '
               'se borra.')


class TiposMasAdelante(forms.Select):
    """El desplegable del tipo, con los que llegarán más adelante a la vista pero sin poder elegirlos."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcion = super().create_option(name, value, label, selected, index, subindex=subindex, attrs=attrs)
        if value in MAS_ADELANTE:
            opcion['attrs']['disabled'] = True
            opcion['label'] = f'{label} (más adelante)'
        return opcion


def _secreto(etiqueta, ayuda, largo=200):
    """Un campo de contraseña: no enseña lo guardado ni, si el formulario vuelve con errores, lo escrito."""
    return forms.CharField(label=etiqueta, required=False, strip=False, max_length=largo, help_text=ayuda,
                           widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}))


def clase(tipo):
    """'api', 'proxmox' o 'snmp': la clase de un tipo de perfil, por el puerto y la espera de serie (DE_SERIE). La API
    del cortafuegos, la de vCenter y Redfish van por el 443; la de Proxmox VE, por el 8006."""
    if tipo == TipoPerfil.PROXMOX:
        return 'proxmox'
    return 'api' if tipo in DE_API or tipo in (TipoPerfil.VCENTER, TipoPerfil.REDFISH) else 'snmp'


def campo_del_secreto(secreto, tipo):
    """El campo del formulario en el que se escribe un secreto con ese tipo de perfil: el suyo (CAMPO_SECRETO), salvo
    el secreto del token de Proxmox VE, que se guarda en la clave de API pero se escribe en su bloque, y la contraseña
    de Redfish, que se guarda en la de vCenter pero se escribe en el suyo."""
    if secreto == 'clave_api' and tipo == TipoPerfil.PROXMOX:
        return 'nuevo_secreto_token'
    if secreto == 'contrasena' and tipo == TipoPerfil.REDFISH:
        return 'nueva_contrasena_redfish'
    return CAMPO_SECRETO[secreto]


# todos los campos en los que se escribe un secreto: no van en el informe de un error (descubrimiento/vistas.py)
CAMPOS_SECRETOS = (*CAMPO_SECRETO.values(), 'nuevo_secreto_token', 'nueva_contrasena_redfish')


# el usuario de cada tipo de hipervisor (y el de Redfish), con su campo en el formulario: se guarda en
# PerfilAcceso.usuario, pero en cada uno se llama distinto (y en SNMP v3 sigue siendo el suyo)
CAMPO_USUARIO = {TipoPerfil.PROXMOX: 'id_token', TipoPerfil.VCENTER: 'cuenta', TipoPerfil.REDFISH: 'usuario_redfish'}


class PerfilAccesoFormulario(FormularioBase):
    nueva_comunidad = _secreto('comunidad', f'SNMP v2c. {SOLO_SE_ESCRIBE}')
    nueva_clave_autenticacion = _secreto('clave de autenticación',
                                         f'Al menos {CLAVE_MINIMA} caracteres. {SOLO_SE_ESCRIBE}')
    nueva_clave_cifrado = _secreto('clave de cifrado', f'Al menos {CLAVE_MINIMA} caracteres. {SOLO_SE_ESCRIBE}')
    nueva_clave_api = _secreto('clave de API', 'La de la cuenta de solo lectura del cortafuegos (o «Obtener la clave '
                                               f'de API», en la ficha del perfil). {SOLO_SE_ESCRIBE} {OTRA_HUELLA}',
                               largo=1000)
    nueva_contrasena = _secreto('contraseña', f'La de la cuenta de solo lectura de vCenter. {SOLO_SE_ESCRIBE} '
                                              f'{OTRO_SERVIDOR}')
    # el secreto del token de Proxmox VE se guarda en la clave de API (PerfilAcceso.usa), pero tiene su campo: va en
    # su bloque, junto al ID del token (campo_del_secreto)
    nuevo_secreto_token = _secreto('secreto del token', 'El que da Proxmox VE una sola vez, al crear el token '
                                                        f'(«value»). {SOLO_SE_ESCRIBE} {OTRO_SERVIDOR}')
    # el usuario de la API de Proxmox VE y de la de vCenter (se guardan en «usuario», como el de SNMP v3)
    id_token = forms.CharField(label='ID del token', required=False, max_length=100,
                               widget=forms.TextInput(attrs={'autocomplete': 'off', 'spellcheck': 'false'}),
                               help_text='Usuario@reino!nombre del token, como lo da Proxmox VE al crearlo: '
                                         'inventario@pve!lectura.')
    cuenta = forms.CharField(label='usuario', required=False, max_length=100,
                             widget=forms.TextInput(attrs={'autocomplete': 'off', 'spellcheck': 'false'}),
                             help_text='La cuenta de solo lectura de vCenter, con su dominio: '
                                       'inventario@vsphere.local.')
    # el usuario de solo lectura de Redfish y su contraseña (se guardan en «usuario» y en la contraseña, como los de
    # vCenter, pero tienen su bloque)
    usuario_redfish = forms.CharField(label='usuario', required=False, max_length=100,
                                      widget=forms.TextInput(attrs={'autocomplete': 'off', 'spellcheck': 'false'}),
                                      help_text='El de solo lectura creado en las gestiones remotas (el mismo en '
                                                'todas las del perfil): rol ReadOnly de Redfish; en un iDRAC, el '
                                                'privilegio Login; en un iLO, Login.')
    nueva_contrasena_redfish = _secreto('contraseña', 'La de ese usuario. Solo va a las gestiones remotas cuyo destino '
                                                      f'ha confirmado una persona. {SOLO_SE_ESCRIBE}')

    GRUPOS = [
        ('Perfil', ['nombre', 'tipo', 'puerto', 'espera', 'reintentos']),
        ('SNMP v2c', [CAMPO_SECRETO['comunidad']], TipoPerfil.SNMP_V2C),
        ('SNMP v3', ['usuario', 'autenticacion', CAMPO_SECRETO['clave_autenticacion'], 'cifrado',
                     CAMPO_SECRETO['clave_cifrado']], TipoPerfil.SNMP_V3),
        ('API del cortafuegos', [CAMPO_SECRETO['clave_api']], TipoPerfil.PANOS),
        ('API de Proxmox VE', ['id_token', 'nuevo_secreto_token'], TipoPerfil.PROXMOX),
        ('API de vCenter', ['cuenta', CAMPO_SECRETO['contrasena']], TipoPerfil.VCENTER),
        ('Redfish', ['usuario_redfish', 'nueva_contrasena_redfish'], TipoPerfil.REDFISH),
        # los de varios tipos, separados por espacios (inventario.js: bloquesPorTipo)
        ('Dónde está la API', ['servidor'], f'{TipoPerfil.PROXMOX} {TipoPerfil.VCENTER}'),
        ('Certificado HTTPS', ['huella_tls'], ' '.join((*DE_API, *DE_HIPERVISOR))),
        ('Comentarios', ['comentarios']),
    ]

    class Meta:
        model = PerfilAcceso
        fields = ['nombre', 'tipo', 'usuario', 'autenticacion', 'cifrado', 'servidor', 'huella_tls', 'puerto',
                  'espera', 'reintentos', 'comentarios']
        widgets = {'tipo': TiposMasAdelante,
                   'servidor': forms.TextInput(attrs={'autocomplete': 'off', 'spellcheck': 'false'}),
                   'huella_tls': forms.Textarea(attrs={'rows': 2, 'autocomplete': 'off', 'spellcheck': 'false'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['puerto'].help_text += (' Al cambiar de tipo, el puerto y la espera de serie del de antes (161 y '
                                            '2 s en SNMP; 443 y 10 s en el cortafuegos, vCenter y Redfish; 8006 y '
                                            '10 s en Proxmox VE) cambian a los del nuevo.')
        for tipo, campo in CAMPO_USUARIO.items():
            if self.instance.tipo == tipo and campo not in self.initial:
                self.initial[campo] = self.instance.usuario
        self.fields['usuario'].help_text = 'SNMP v3.'
        self.se_quedan = False          # si se queda con los secretos que tenía (clean: _se_queda)
        self.borrados = []              # los que tenía, usa y no se quedan sin volver a escribirlos (save)

    def clean(self):
        datos = super().clean()
        motivo = cifrado.problema()
        if motivo:
            raise ValidationError(motivo)       # sin la clave del .env no se guarda nada
        tipo = datos.get('tipo')
        self.se_quedan = self._se_queda(datos)      # con lo de antes en la instancia (_post_clean la cambia)
        self._de_serie(tipo, datos)
        if tipo in DE_API:
            self._valor('clave_api', CAMPO_SECRETO['clave_api'], datos)     # la que había, si no se puede leer
            return datos
        if tipo in DE_HIPERVISOR:
            self._hipervisor(tipo, datos)
            return datos
        if tipo in DE_REDFISH:
            self._redfish(datos)
            return datos
        if tipo not in VERSION_SNMP:
            return datos                        # un tipo de más adelante: lo dice el modelo
        perfil = PerfilAcceso(tipo=tipo, autenticacion=datos.get('autenticacion') or '',
                              cifrado=datos.get('cifrado') or '')
        valores = {}
        for secreto, campo in CAMPO_SECRETO.items():
            valores[secreto] = self._valor(secreto, campo, datos) if perfil.usa(secreto) else ''
        if any(v is None for v in valores.values()):
            return datos                        # el error ya está en su campo
        try:
            Credenciales(version=VERSION_SNMP[tipo], comunidad=valores['comunidad'], usuario=datos.get('usuario') or '',
                         auth=perfil.autenticacion, auth_clave=valores['clave_autenticacion'], priv=perfil.cifrado,
                         priv_clave=valores['clave_cifrado']).comprueba()
        except ErrorSNMP as e:
            # sus mensajes no llevan nunca la clave (escaner/snmp/cliente.py)
            texto = str(e)
            campo = next((c for que, c in DONDE_VA if que in texto), None)
            self.add_error(campo, f'{capfirst(texto)}.')
        return datos

    def clean_huella_tls(self):
        """Las huellas, como se peguen (la de los navegadores, la de openssl con su «sha256 Fingerprint=», con
        «SHA256:»...; varias, una por línea), como las guarda el modelo: una por línea, «AB:CD:…»."""
        from escaner.api_https import normaliza_huellas
        try:
            return normaliza_huellas(self.cleaned_data.get('huella_tls'))
        except ValueError as e:
            raise ValidationError(f'{capfirst(str(e))}.') from None

    def clean_nueva_clave_api(self):
        """La clave de API, sin los espacios o saltos de línea de alrededor (al pegarla); con otros, no vale."""
        return self._clave(CAMPO_SECRETO['clave_api'], 'Una clave de API no lleva espacios ni otros caracteres que '
                                                       'no se ven: cópiala otra vez.')

    def clean_nuevo_secreto_token(self):
        """El secreto del token de Proxmox VE, como la clave de API: va en una cabecera HTTP."""
        return self._clave('nuevo_secreto_token', 'El secreto del token no lleva espacios ni otros caracteres que no '
                                                  'se ven: cópialo otra vez.')

    def _clave(self, campo, mensaje):
        """Lo escrito, sin los espacios o saltos de línea de alrededor; con otros, ValidationError(mensaje)."""
        from escaner.api_panos import clave_valida
        clave = (self.cleaned_data.get(campo) or '').strip()
        if clave and not clave_valida(clave):
            raise ValidationError(mensaje)
        return clave

    def _hipervisor(self, tipo, datos):
        """Lo de la API de Proxmox VE (el ID del token y su secreto) o de vCenter (el usuario y su contraseña): el
        usuario, al campo «usuario» del perfil; el servidor y los secretos, que estén. Lo que no puede ir en una
        cabecera HTTP no vale."""
        from escaner.hipervisores.acceso import token_valido, usuario_valido
        campo = CAMPO_USUARIO[tipo]
        usuario = (datos.get(campo) or '').strip()
        datos['usuario'] = usuario
        if not usuario:
            self.add_error(campo, 'Falta: va con su ' + ('secreto.' if tipo == TipoPerfil.PROXMOX else 'contraseña.'))
        elif tipo == TipoPerfil.PROXMOX and not token_valido(usuario):
            self.add_error(campo, 'Un ID de token es usuario@reino!nombre (inventario@pve!lectura), sin espacios: '
                                  'cópialo como lo da Proxmox VE.')
        elif tipo == TipoPerfil.VCENTER and not usuario_valido(usuario):
            self.add_error(campo, 'El usuario no lleva «:» ni espacios u otros caracteres que no se ven.')
        if not (datos.get('servidor') or '').strip():
            self.add_error('servidor', 'Falta: el nombre o la IP de vCenter, o de un nodo del clúster de Proxmox VE.')
        secreto = 'clave_api' if tipo == TipoPerfil.PROXMOX else 'contrasena'
        campo = campo_del_secreto(secreto, tipo)
        if self._valor(secreto, campo, datos) != '':
            return
        if self._no_se_queda(secreto):
            self.add_error(campo, self._otra_vez(secreto))
        else:
            self.add_error(campo, 'Falta: ' + ('el secreto del token (lo da Proxmox VE una sola vez, al crearlo).'
                                               if tipo == TipoPerfil.PROXMOX else 'la contraseña de la cuenta.'))

    def _redfish(self, datos):
        """Lo de Redfish: el usuario, al campo «usuario» del perfil; la contraseña, que esté. Lo que no puede ir en la
        autenticación HTTP básica no vale."""
        from escaner.hipervisores.acceso import usuario_valido
        usuario = (datos.get('usuario_redfish') or '').strip()
        datos['usuario'] = usuario
        if not usuario:
            self.add_error('usuario_redfish', 'Falta: va con su contraseña.')
        elif not usuario_valido(usuario):
            self.add_error('usuario_redfish', 'El usuario no lleva «:» ni espacios u otros caracteres que no se ven.')
        if self._valor('contrasena', 'nueva_contrasena_redfish', datos) == '':
            self.add_error('nueva_contrasena_redfish', 'Falta: la contraseña del usuario.')

    def clean_nueva_contrasena(self):
        """La contraseña de vCenter, tal cual (sin quitarle espacios: pueden ser suyos), sin caracteres de control."""
        return self._contrasena(CAMPO_SECRETO['contrasena'])

    def clean_nueva_contrasena_redfish(self):
        """La de Redfish, como la de vCenter."""
        return self._contrasena('nueva_contrasena_redfish')

    def _contrasena(self, campo):
        contrasena = self.cleaned_data.get(campo) or ''
        if contrasena and not contrasena.isprintable():
            raise ValidationError('La contraseña lleva saltos de línea u otros caracteres que no se ven: escríbela '
                                  'otra vez.')
        return contrasena

    def _de_serie(self, tipo, datos):
        """Al cambiar de clase (de SNMP a la API, de la del cortafuegos a la de Proxmox VE...; uno nuevo es de SNMP
        hasta que se elige otro tipo), el puerto y la espera que siguen con los de serie de la clase de antes pasan a
        los de la nueva (DE_SERIE)."""
        antes = clase(self.instance.tipo) if self.instance.pk else 'snmp'
        if not tipo or clase(tipo) == antes:
            return
        for campo, de_antes, de_ahora in zip(('puerto', 'espera'), DE_SERIE[antes], DE_SERIE[clase(tipo)]):
            if datos.get(campo) == de_antes:
                datos[campo] = de_ahora

    def _se_queda(self, datos):
        """¿Puede quedarse el perfil con los secretos que ya tenía, si no se escriben otros? Solo si sigue siendo del
        mismo tipo (la clave de API del cortafuegos no es el secreto del token de Proxmox VE, ni al revés); en los que
        van por HTTPS (el cortafuegos y los hipervisores), si no se añade ninguna huella del certificado ni se quitan
        todas (_mismas_huellas); y, en uno de hipervisor, del mismo servidor: lo que se guardó para un sistema no se
        manda a otro (ni a otro certificado) sin volver a escribirlo. El puerto no cuenta."""
        from escaner.api_https import normaliza_servidor
        tipo = datos.get('tipo')
        if not self.instance.pk or tipo != self.instance.tipo:
            return False
        if (tipo in DE_API or tipo in DE_HIPERVISOR) and not self._mismas_huellas(datos):
            return False
        if tipo not in DE_HIPERVISOR:
            return True
        try:
            return normaliza_servidor(datos.get('servidor')) == self.instance.servidor
        except ValueError:
            return False                # el error ya está en su campo (PerfilAcceso.clean)

    def _mismas_huellas(self, datos):
        """¿Se fía de los mismos certificados que antes, o de menos? Con una huella nueva, la clave iría a un equipo
        que presente ese certificado; sin ninguna (antes tenía), a cualquiera que valide la cadena del sistema para su
        nombre: las dos cosas piden volver a escribirla. Quitar una de varias (un cortafuegos que ya no está), no."""
        from escaner.api_https import huellas_de
        if 'huella_tls' not in datos:
            return True                 # no vale lo escrito: el error ya está en su campo
        antes, ahora = set(self.instance.huellas), set(huellas_de(datos.get('huella_tls')))
        return not (ahora - antes) and (bool(ahora) or not antes)

    def _no_se_queda(self, secreto):
        """¿Tenía ese secreto y, con el tipo, el servidor o las huellas de ahora, no se puede quedar con él
        (_se_queda)?"""
        return bool(getattr(self.instance, secreto)) and not self.se_quedan

    @staticmethod
    def _otra_vez(secreto):
        """El error de un secreto de hipervisor que hay que volver a escribir porque ha cambiado el tipo, el servidor o
        las huellas del certificado."""
        que = 'el secreto del token' if secreto == 'clave_api' else 'la contraseña'
        return (f'Escribe {que} otra vez: con otro tipo de perfil, otro servidor, una huella del certificado nueva o '
                'sin ninguna, lo que tenía guardado no se manda sin volver a escribirlo.')

    def avisos(self):
        """Lo que se ha guardado y conviene saber (nucleo/vistas.ConAvisos): la clave de API del cortafuegos que se ha
        borrado (por añadir una huella o quitarlas todas, o por cambiar de tipo) sin volver a escribirla. La de un
        hipervisor no llega aquí: el formulario pide escribirla."""
        if 'clave_api' in self.borrados and self.instance.es_api:
            return ['Se ha borrado la clave de API que tenía guardada: con una huella del certificado nueva, sin '
                    'ninguna o con otro tipo de perfil, no se manda sin volver a escribirla. Escríbela (Editar) u '
                    'obtenla otra vez (Obtener la clave de API).']
        return []

    def _valor(self, secreto, campo, datos):
        """El secreto con el que va a quedar el perfil: lo escrito o, si se deja vacío, lo que ya tenía (si se puede
        quedar con él: _se_queda; si no, ''). None (con el error en su campo) si lo que tenía no se puede leer con la
        clave del .env: hay que volver a escribirlo."""
        escrito = datos.get(campo) or ''
        if escrito or not getattr(self.instance, secreto):
            return escrito
        if not self.se_quedan:
            return ''
        try:
            return self.instance.lee(secreto)
        except (cifrado.SinClave, cifrado.NoSeDescifra):
            self.add_error(campo, 'La que había no se puede leer con la clave de cifrado del servidor (se guardó con '
                                  'otra): escríbela otra vez.')
            return None

    def save(self, commit=True):
        perfil = super().save(commit=False)
        for secreto in SECRETOS:
            escrito = self.cleaned_data.get(campo_del_secreto(secreto, perfil.tipo))
            if escrito and perfil.usa(secreto):
                perfil.pon(secreto, escrito)
            elif not self.se_quedan:
                if getattr(perfil, secreto) and perfil.usa(secreto):
                    self.borrados.append(secreto)
                setattr(perfil, secreto, '')        # la de otro tipo, otro servidor u otras huellas no se queda
        if commit:
            perfil.save()
            self._save_m2m()
        return perfil


LO_RELLENA = 'Lo rellena el descubrimiento.'


class EquipoDescubiertoFormulario(FormularioBase):
    """Lo detectado, para corregirlo. Lo de la revisión (estado, motivo, máquina, quién y cuándo) y cuándo se vio
    no salen: los ponen el descubrimiento y los botones de su ficha. La IP solo ofrece las que no son de ninguna máquina
    (y la que ya tiene)."""
    CREAR_SOLO = {'ip': 'una IP que no sea de ninguna máquina'}        # crear al vuelo (nucleo/crear.py)

    class Meta:
        model = EquipoDescubierto
        fields = ['mac', 'ip', *DETECTADOS, 'comentarios']

    def __init__(self, *args, **kwargs):
        from django.db.models import Q

        from red.models import DireccionIP
        super().__init__(*args, **kwargs)
        for nombre in ('mac', 'ip', *DETECTADOS):
            campo = self.fields[nombre]
            campo.help_text = f'{campo.help_text} {LO_RELLENA}'.strip()
        self.fields['ip'].queryset = (DireccionIP.objects.filter(Q(maquina__isnull=True) | Q(pk=self.instance.ip_id))
                                      .select_related('vrf'))
        self.fields['ip'].error_messages['invalid_choice'] = ('Esa IP no se puede elegir: es de una máquina (asócialo '
                                                              'a ella) o no existe.')


# ---------------------------------------------------------------------------------------------- revisar
def _con_el_modelo_nuevo(grupos):
    """Los bloques del formulario de máquina, con el fabricante y el modelo nuevos detrás del «Modelo»."""
    salida = []
    for titulo, campos, *resto in grupos:
        if 'modelo' in campos:
            n = campos.index('modelo') + 1
            campos = [*campos[:n], 'fabricante_nuevo', 'modelo_nuevo', *campos[n:]]
        salida.append((titulo, campos, *resto))
    return salida


class DarDeAltaFormulario(MaquinaFormulario):
    """
    El formulario de la máquina nueva, relleno con lo detectado (revision.iniciales_del_alta). Si el modelo no está
    en el catálogo, se escriben su fabricante y su modelo y se crean al guardar (con aviso, como en la importación:
    piden crear fabricantes y modelos). En una virtual no se crean (no llevan modelo).
    """
    fabricante_nuevo = forms.CharField(label='fabricante del modelo nuevo', required=False, max_length=100,
                                       help_text='Si el modelo no está en el catálogo. Si tampoco está el fabricante, '
                                                 'se crea al guardar.')
    modelo_nuevo = forms.CharField(label='modelo nuevo', required=False, max_length=100,
                                   help_text='Si no está en el catálogo (el desplegable «Modelo» vacío): se crea al '
                                             'guardar, con su fabricante.')

    GRUPOS = _con_el_modelo_nuevo(MaquinaFormulario.GRUPOS)
    # el modelo que falta va con «Fabricante nuevo» y «Modelo nuevo»
    SIN_CREAR = (*MaquinaFormulario.SIN_CREAR, 'modelo')

    def __init__(self, *args, usuario=None, **kwargs):
        # quién lo usa, también para MaquinaFormulario: el perfil de acceso, solo la administración
        super().__init__(*args, usuario=usuario, **kwargs)
        self.nuevo = None                   # importacion.reglas.Nuevo: lo que se crea al guardar
        self.modelo_del_catalogo = None     # el modelo escrito, que sí estaba en el catálogo
        self.avisos = []

    def clean(self):
        from importacion.reglas import Nuevo
        from maquinas.models import Fabricante, Modelo
        datos = super().clean()
        fab = ' '.join((datos.get('fabricante_nuevo') or '').split())
        mod = ' '.join((datos.get('modelo_nuevo') or '').split())
        if datos.get('modelo') or datos.get('tipo') != 'fisica' or not (fab or mod):
            return datos
        if not fab:
            self.add_error('fabricante_nuevo', 'Falta: el modelo va con su fabricante.')
            return datos
        if not mod:
            self.avisos.append(f'«{fab}» sin modelo: el fabricante no se guarda (en el inventario va con el modelo).')
            return datos
        fabricante = Fabricante.objects.filter(nombre__iexact=fab).first()
        modelo = Modelo.objects.filter(fabricante=fabricante, nombre__iexact=mod).first() if fabricante else None
        if modelo is not None:
            self.modelo_del_catalogo = modelo
            return datos
        texto = f'{fabricante.nombre if fabricante else fab} {mod}'
        if self.usuario is not None:
            if not self.usuario.has_perm('maquinas.add_modelo'):
                self.add_error('modelo_nuevo', f'No tienes permiso para crear el modelo «{texto}»: elige uno del '
                                               f'catálogo o déjalo vacío.')
            elif fabricante is None and not self.usuario.has_perm('maquinas.add_fabricante'):
                self.add_error('fabricante_nuevo', f'No tienes permiso para crear el fabricante «{fab}».')
        self.nuevo = Nuevo(fabricante.nombre if fabricante else fab, mod)
        return datos


class AsociarFormulario(forms.Form):
    """La máquina que ya existe a la que se asocia."""
    maquina = forms.ModelChoiceField(label='máquina', queryset=None,
                                     help_text='Se propone la que ya tiene su MAC; si no, la de su mismo nº de serie; '
                                               'y si no, la que se llama como él.')

    def __init__(self, *args, **kwargs):
        from maquinas.models import Maquina
        super().__init__(*args, **kwargs)
        self.fields['maquina'].queryset = Maquina.objects.order_by('nombre', 'pk')


class IgnorarFormulario(forms.Form):
    """Ignorar pide el motivo: es lo que verá quien lo revise después."""
    motivo = forms.CharField(label='motivo', max_length=300,
                             help_text='Por ejemplo, «Móvil de un invitado» o «Equipo de pruebas del proveedor».',
                             error_messages={'required': 'Di por qué se ignora: es lo que verá quien lo revise '
                                                        'después.'})


# ---------------------------------------------------------------------------------------------- apps encontradas
class WebEncontradaFormulario(FormularioBase):
    """Solo los comentarios: lo leído lo pone el escáner, y el estado y la revisión, los botones de su ficha."""

    class Meta:
        model = WebEncontrada
        fields = ['comentarios']


class AltaWebFormulario(AplicacionFormulario):
    """
    «Dar de alta como aplicación» una app encontrada: el formulario de la aplicación nueva, relleno con lo que se ha
    leído de la web (encontradas.iniciales_del_alta) y, si su IP es de una máquina (`maquina`), su despliegue en ella:
    el entorno, la función y el puerto. Sin máquina, solo la aplicación.
    """

    def __init__(self, *args, maquina=None, **kwargs):
        from aplicaciones.models import Despliegue
        super().__init__(*args, **kwargs)
        self.maquina = maquina
        if maquina is None:
            return
        largo = Despliegue._meta.get_field('funcion').max_length
        campos = {
            'entorno': Despliegue._meta.get_field('entorno').formfield(),
            'funcion': forms.CharField(label='función', max_length=largo, required=False,
                                       help_text=Despliegue._meta.get_field('funcion').help_text,
                                       widget=TextoConSugerencias(Despliegue.funciones_usadas(),
                                                                  attrs={'maxlength': largo})),
            'puerto': forms.IntegerField(label='puerto', min_value=1, max_value=65535,
                                         help_text='El de la web o, si redirige a otro de su misma IP, ese.'),
        }
        self.fields.update(campos)
        self.GRUPOS = [AplicacionFormulario.GRUPOS[0], (f'Su despliegue en {maquina}', list(campos)),
                       *AplicacionFormulario.GRUPOS[1:]]


# ---------------------------------------------------------------------------------------------- probar un perfil
class ProbarFormulario(forms.Form):
    """
    El equipo que se lee al probar un perfil (probar.py). Mientras las máquinas no tengan su perfil de acceso, se
    escribe su IP o su nombre; cuando lo tengan (maquinas, las de ese perfil), solo se elige una de ellas.
    """

    def __init__(self, *args, maquinas=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.con_maquinas = maquinas is not None
        if self.con_maquinas:
            self.fields['maquina'] = forms.ModelChoiceField(
                label='máquina', queryset=maquinas, help_text='Solo las que se leen con este perfil.',
                error_messages={'invalid_choice': 'Esa máquina no se lee con este perfil.'})
        else:
            self.fields['equipo'] = forms.CharField(
                label='equipo', max_length=253,
                help_text='Su IP o su nombre: se le mandan la comunidad o las claves del perfil para leerlo.')

    def clean_equipo(self):
        from .probar import DestinoNoValido, es_equipo, ip_del_destino
        texto = self.cleaned_data['equipo'].strip()
        if not es_equipo(texto):
            raise ValidationError('Escribe una IP (192.0.2.1) o un nombre de equipo (sw-planta1.example.org).')
        try:
            self.ip = ip_del_destino(texto)
        except DestinoNoValido as e:
            raise ValidationError(str(e)) from None
        return texto

    def donde(self):
        """(equipo que se lee, con la espera corta propia, IP en la que se lee o None): la máquina elegida, en su IP
        principal o por su nombre, o lo escrito, en la IP que se comprobó al validarlo."""
        from .probar import donde
        if self.con_maquinas:
            return donde(self.cleaned_data['maquina']), True, None
        return self.cleaned_data['equipo'], False, self.ip


# ---------------------------------------------------------------------------------------------- la clave de API
class ClaveAPIFormulario(forms.Form):
    """
    Obtener la clave de API de un perfil de la API de un cortafuegos (vistas.PerfilAccesoClaveAPI): el cortafuegos al
    que se le pide (uno de los que se leen con el perfil) y el usuario y la contraseña de su cuenta de solo lectura,
    una vez. La contraseña va al cortafuegos por HTTPS, con su certificado comprobado, y no se guarda en ningún sitio:
    solo la clave que devuelve, cifrada.
    """
    usuario = forms.CharField(label='usuario', max_length=100,
                              help_text='La cuenta de solo lectura de la API en el cortafuegos.',
                              widget=forms.TextInput(attrs={'autocomplete': 'off', 'spellcheck': 'false'}))
    contrasena = forms.CharField(label='contraseña', max_length=200, strip=False,
                                 help_text='Se le manda al cortafuegos para que dé la clave y no se guarda.',
                                 widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'off'}))

    def __init__(self, *args, maquinas=None, **kwargs):
        from maquinas.models import Maquina
        super().__init__(*args, **kwargs)
        self.fields['maquina'] = forms.ModelChoiceField(
            label='cortafuegos', queryset=maquinas if maquinas is not None else Maquina.objects.none(),
            help_text='Solo los que se leen con este perfil.',
            error_messages={'invalid_choice': 'Esa máquina no se lee con este perfil.'})
        self.order_fields(['maquina', 'usuario', 'contrasena'])
