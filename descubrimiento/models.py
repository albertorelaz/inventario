"""
El descubrimiento: cómo entra la aplicación a leer los equipos (Perfil de acceso) y lo que encuentra la red y aún no
está en el inventario (Equipo descubierto: la cola que se revisa).
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import connection, models, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.db.models.query import ModelIterable
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString
from django.utils.text import capfirst

from escaner import huellas_web
from escaner.models import EstadoDeLectura
from escaner.snmp.cliente import AUTH, PRIV
from nucleo.campos import MacField
from nucleo.historial import seguir
from nucleo.models import Base

from . import cifrado


class TipoPerfil(models.TextChoices):
    SNMP_V2C = 'snmp_v2c', 'SNMP v2c'
    SNMP_V3 = 'snmp_v3', 'SNMP v3'
    PANOS = 'panos', 'API XML del cortafuegos (PAN-OS)'
    VCENTER = 'vcenter', 'API de vCenter'
    PROXMOX = 'proxmox', 'API de Proxmox VE'
    REDFISH = 'redfish', 'Redfish (gestión remota de servidores)'


# se ven en el desplegable del tipo, pero todavía no se pueden elegir (hoy, ninguno: el desplegable y el modelo siguen
# sabiendo hacerlo para el siguiente que llegue)
MAS_ADELANTE = ()
# la versión de SNMP de cada tipo, como la pide el cliente (escaner/snmp/cliente.py)
VERSION_SNMP = {TipoPerfil.SNMP_V2C: '2c', TipoPerfil.SNMP_V3: '3'}
# los de la API de un cortafuegos (escaner/api_panos.py)
DE_API = (TipoPerfil.PANOS,)
# los de la API de un hipervisor (escaner/hipervisores): no leen una máquina sino un clúster (Cluster.perfil_de_acceso),
# en el servidor que dice el propio perfil
DE_HIPERVISOR = (TipoPerfil.PROXMOX, TipoPerfil.VCENTER)
# el de Redfish (escaner/redfish.py): no va en una máquina ni en un clúster sino en la gestión remota de un servidor
# (GestionRedfish: la web de su iDRAC, su iLO...), y solo lo lee el contenedor lecturas (no se prueba desde la web)
DE_REDFISH = (TipoPerfil.REDFISH,)
# los que lee la lectura periódica de las máquinas (escaner/snmp/ronda.py) y se pueden probar con una (probar.py)
SE_LEEN = (*VERSION_SNMP, *DE_API)
AUTENTICACIONES = [('', 'Ninguna'), *((p, p) for p in AUTH)]
CIFRADOS = [('', 'Ninguno'), *((p, p) for p in PRIV)]
# la comunidad y las claves, con su artículo (para los avisos)
NOMBRES_SECRETOS = {'comunidad': 'la comunidad', 'clave_autenticacion': 'la clave de autenticación',
                    'clave_cifrado': 'la clave de cifrado', 'clave_api': 'la clave de API',
                    'contrasena': 'la contraseña'}
SECRETOS = tuple(NOMBRES_SECRETOS)
# el puerto y la espera de un perfil nuevo de cada clase: al pasar de una a otra (de SNMP a la API, de la de un
# cortafuegos a la de Proxmox VE...), los de la de antes se cambian por los de la nueva (PerfilAccesoFormulario)
DE_SERIE = {'snmp': (161, 2), 'api': (443, 10), 'proxmox': (8006, 10)}
# la plataforma del clúster que lee cada tipo de hipervisor (maquinas.models.Plataforma)
PLATAFORMA_DE = {TipoPerfil.PROXMOX: 'proxmox', TipoPerfil.VCENTER: 'vmware'}
# pg_advisory_xact_lock: un perfil SNMP recibe su macro de Nagios cada vez (dos a la vez tomarían la misma). Los demás
# candados de la base, en nucleo/management/commands/limpieza_diaria.py
CANDADO_MACRO_NAGIOS = 7203105


def _enumera(partes):
    """«a», «a y b», «a, b y c»."""
    return partes[0] if len(partes) == 1 else f'{", ".join(partes[:-1])} y {partes[-1]}'


# los nombres del propio servidor (el de bucle local: /etc/hosts y RFC 6761, también lo que acaba en «.localhost»)
NOMBRES_LOCALES = ('localhost', 'localhost.localdomain', 'ip6-localhost', 'ip6-loopback')


def _servidor_prohibido(servidor):
    """El servidor de la API de un hipervisor no puede ser una IP que no es de ningún equipo de la red (la del propio
    servidor del inventario, de enlace local, de multidifusión...: descubrimiento/probar.PROHIBIDAS) ni un nombre del
    propio servidor (NOMBRES_LOCALES): {campo: mensaje}."""
    import ipaddress

    from .probar import PROHIBIDAS
    if servidor in NOMBRES_LOCALES or servidor.endswith('.localhost'):
        return {'servidor': f'{servidor} es el propio servidor del inventario: ahí no se mandan las credenciales del '
                            'perfil.'}
    try:
        ip = ipaddress.ip_address(servidor)
    except ValueError:
        return {}
    for atributo, que in PROHIBIDAS:
        if getattr(ip, atributo):
            return {'servidor': f'{ip} es una dirección {que}: ahí no se mandan las credenciales del perfil.'}
    return {}


def _nombre_plataforma(plataforma):
    from maquinas.models import Plataforma
    return Plataforma(plataforma).label


def escrita(secreto):
    """El campo que dice cuándo se escribió un secreto (el historial enseña ese, no el secreto)."""
    return f'{secreto}_escrita'


# los secretos no entran en el historial, ni cifrados (no se guardan credenciales que ya no se usan); cuándo se
# escribió cada uno, sí: así el historial dice que cambió una clave sin enseñarla
@seguir(*SECRETOS)
class PerfilAcceso(Base):
    """
    Cómo entra la aplicación a leer un equipo: SNMP v2c o v3, o la API XML de un cortafuegos PAN-OS; o cómo lee un
    clúster de virtualización: la API de Proxmox VE (con un token de API) o la de vCenter (con un usuario y su
    contraseña).

    Solo lectura: la aplicación nunca escribe en los equipos. Varios equipos comparten un perfil. La comunidad y las
    claves (también la de API, el secreto del token de Proxmox VE y la contraseña de vCenter) se guardan cifradas con
    la clave del .env (cifrado.py) y solo se escriben: no salen en la ficha, la lista, el historial (dice cuándo se
    escribió cada una, sin su valor) ni la exportación. Lo que el tipo, la autenticación o el cifrado dejan sin usar se
    borra al guardar. No se importa: las claves no van en un Excel.

    En la API, el certificado HTTPS del cortafuegos se comprueba siempre (escaner/api_https.py): con la cadena del
    sistema o, si tiene huella_tls (lo normal: uno autofirmado), solo el de esa huella SHA-256. Cada cortafuegos tiene
    su certificado: si el perfil lee varios (o los dos de un par en alta disponibilidad), lleva la huella de cada uno,
    una por línea. La clave de API, en cambio, es una: la usan todos los del perfil.

    Uno de la API de un hipervisor (DE_HIPERVISOR) no se pone en las máquinas sino en el clúster
    (Cluster.perfil_de_acceso) y dice él mismo dónde está la API (servidor y puerto): solo la administración, la que
    cambia los perfiles, decide adónde van sus claves. Su certificado, como el del cortafuegos.

    Uno de Redfish (DE_REDFISH: un usuario de solo lectura y su contraseña, el mismo en muchas gestiones remotas) no va
    en las máquinas ni en los clústeres sino en la gestión remota de cada servidor (GestionRedfish), y solo se le manda
    a la que una persona ha confirmado, con el certificado que tenía al confirmarla (su huella, en GestionRedfish; el
    perfil no lleva ninguna). Lo lee solo el contenedor lecturas (escaner/ronda_redfish.py): no se prueba desde la web.
    """
    nombre = models.CharField('nombre', max_length=100,
                              help_text='Por ejemplo, «Switches de planta»: varios equipos comparten un perfil.')
    tipo = models.CharField('tipo', max_length=10, choices=TipoPerfil.choices, default=TipoPerfil.SNMP_V2C,
                            help_text='Los de SNMP y el del cortafuegos se ponen en las máquinas; los de vCenter y '
                                      'Proxmox VE, en el clúster que leen; el de Redfish, en la gestión remota de '
                                      'los servidores («Apps encontradas»).')
    # cifradas (cifrado.py): nunca se enseñan ni salen en un formulario; se escriben con pon()
    comunidad = models.TextField('comunidad', blank=True, editable=False, help_text='SNMP v2c. Cifrada.')
    comunidad_escrita = models.DateTimeField('comunidad (escrita el)', null=True, blank=True, editable=False)
    usuario = models.CharField('usuario', max_length=100, blank=True,
                               help_text='SNMP v3. En la API de vCenter, la cuenta de solo lectura '
                                         '(inventario@vsphere.local); en la de Proxmox VE, el ID del token '
                                         '(inventario@pve!lectura); en Redfish, el usuario de solo lectura de las '
                                         'gestiones remotas.')
    autenticacion = models.CharField('autenticación', max_length=10, choices=AUTENTICACIONES, blank=True, default='',
                                     help_text='SNMP v3.')
    clave_autenticacion = models.TextField('clave de autenticación', blank=True, editable=False,
                                           help_text='SNMP v3. Cifrada.')
    clave_autenticacion_escrita = models.DateTimeField('clave de autenticación (escrita el)', null=True, blank=True,
                                                       editable=False)
    cifrado = models.CharField('cifrado', max_length=10, choices=CIFRADOS, blank=True, default='',
                               help_text='SNMP v3. Sin autenticación no hay cifrado.')
    clave_cifrado = models.TextField('clave de cifrado', blank=True, editable=False, help_text='SNMP v3. Cifrada.')
    clave_cifrado_escrita = models.DateTimeField('clave de cifrado (escrita el)', null=True, blank=True, editable=False)
    clave_api = models.TextField('clave de API', blank=True, editable=False,
                                 help_text='API del cortafuegos (la de una cuenta de solo lectura) o, en la de Proxmox '
                                           'VE, el secreto del token. Cifrada.')
    clave_api_escrita = models.DateTimeField('clave de API (escrita el)', null=True, blank=True, editable=False)
    # con db_default, el código de antes (actualizar.sh migra con los contenedores de antes en marcha) puede seguir
    # dando de alta perfiles con la base de después
    contrasena = models.TextField('contraseña', blank=True, editable=False, default='', db_default='',
                                  help_text='API de vCenter y Redfish: la de la cuenta de solo lectura. Cifrada.')
    contrasena_escrita = models.DateTimeField('contraseña (escrita el)', null=True, blank=True, editable=False)
    servidor = models.CharField('servidor', max_length=253, blank=True, default='', db_default='',
                                help_text='API de vCenter o de Proxmox VE: el nombre o la IP de vCenter, o de un nodo '
                                          'del clúster de Proxmox VE (vcenter.example.org, 192.0.2.21).')
    huella_tls = models.TextField('huella SHA-256 del certificado', blank=True,
                                  help_text='API del cortafuegos, de vCenter o de Proxmox VE. Con ella, solo se acepta '
                                            'el certificado HTTPS con esa huella (uno autofirmado); vacía, el que '
                                            'valide la cadena del sistema. Si el perfil lee varios cortafuegos '
                                            '(también los dos de un par en alta disponibilidad), la de cada uno, una '
                                            'por línea.')
    puerto = models.PositiveIntegerField('puerto', default=161,
                                         validators=[MinValueValidator(1), MaxValueValidator(65535)],
                                         help_text='SNMP: 161. API del cortafuegos, de vCenter y Redfish: 443 (su '
                                                   'HTTPS). API de Proxmox VE: 8006.')
    espera = models.PositiveSmallIntegerField('espera (s)', default=2,
                                              validators=[MinValueValidator(1), MaxValueValidator(60)],
                                              help_text='Segundos por intento, de 1 a 60 (en la API, por petición: '
                                                        '10 de serie).')
    reintentos = models.PositiveSmallIntegerField('reintentos', default=1, validators=[MaxValueValidator(10)],
                                                  help_text='Cuántas veces se repite una consulta sin respuesta, '
                                                            'hasta 10.')
    # la exportación a Nagios (nucleo/nagios) la lee y nunca la escribe: la recibe al guardarse (save)
    macro_nagios = models.PositiveSmallIntegerField(
        'macro de Nagios', null=True, blank=True, editable=False, unique=True,
        help_text='SNMP. La primera de sus tres macros $USERn$ en el resource.cfg de Nagios (Ajustes → Nagios). La '
                  'recibe al guardarse y no cambia mientras siga siendo SNMP, aunque se borren o cambien otros '
                  'perfiles. Vacía si no es SNMP o si ya no cabe ninguno más.')

    URL = 'perfiles'
    ICONO = 'ti-key'
    CLAVE_NATURAL = ('nombre',)     # la restricción única es sin mayúsculas (por expresión)
    NO_SE_IMPORTA = True            # las claves no van en un Excel (lo lee el motor de importación)
    # cuándo se escribió cada secreto: la ficha lo dice junto al secreto. La macro de Nagios, en el LEEME.txt de la
    # exportación, con lo que va en ella
    NO_FICHA = (*(escrita(s) for s in SECRETOS), 'macro_nagios')

    class Meta:
        ordering = ['nombre']
        verbose_name = 'perfil de acceso'
        verbose_name_plural = 'perfiles de acceso'
        constraints = [models.UniqueConstraint(Lower('nombre'), name='perfilacceso_nombre_unico',
                                               violation_error_message='Ya hay un perfil de acceso con ese nombre.')]

    def __str__(self):
        return self.nombre

    def clean(self):
        nombre = (self.nombre or '').strip()
        if nombre and PerfilAcceso.objects.filter(nombre__iexact=nombre).exclude(pk=self.pk).exists():
            raise ValidationError({'nombre': 'Ya hay un perfil de acceso con ese nombre (aunque cambien las '
                                             'mayúsculas).'})
        if self.tipo in MAS_ADELANTE:
            raise ValidationError({'tipo': 'Ese tipo todavía no se puede elegir: llegará más adelante.'})
        from escaner.api_https import normaliza_huellas, normaliza_servidor
        errores = {}
        try:
            self.huella_tls = normaliza_huellas(self.huella_tls)
        except ValueError as e:
            errores['huella_tls'] = f'{capfirst(str(e))}.'
        if self.es_hipervisor:
            try:
                self.servidor = normaliza_servidor(self.servidor)
            except ValueError as e:
                errores['servidor'] = f'{capfirst(str(e))}.'
            else:
                errores.update(_servidor_prohibido(self.servidor))
            errores.update(self._en_uso_por_hipervisor())
        elif self.es_redfish:
            errores.update(self._en_uso_fuera_de_redfish())
        elif self.pk:
            errores.update(self._en_uso_por_maquinas())
        if not self.es_redfish and self.pk:
            errores.update(self._en_uso_por_redfish())
        if errores:
            raise ValidationError(errores)

    def _en_uso_fuera_de_redfish(self):
        """Uno de Redfish no lo puede tener una máquina ni un clúster (sus lecturas no lo saben usar): {campo:
        mensaje}."""
        if not self.pk:
            return {}
        n = self.maquinas.count()
        if n:
            quien = f'la máquina «{self.maquinas.first()}»' if n == 1 else f'{n} máquinas'
            return {'tipo': f'Lo tiene {quien}: uno de Redfish va en la gestión remota de los servidores («Apps '
                            'encontradas»), no en las máquinas. Quítaselo antes o crea otro perfil.'}
        if self.clusteres.exists():
            return {'tipo': f'Lo tiene el clúster «{self.clusteres.first()}»: uno de Redfish va en la gestión remota '
                            'de los servidores, no en un clúster.'}
        return {}

    def _en_uso_por_redfish(self):
        """Si lo tienen gestiones remotas (GestionRedfish), no puede dejar de ser de Redfish: sus credenciales irían
        a ellas con otro tipo. {campo: mensaje}."""
        n = self.gestiones_redfish.count()
        if not n:
            return {}
        quien = 'una gestión remota' if n == 1 else f'{n} gestiones remotas'
        return {'tipo': f'Lo tiene{"n" if n != 1 else ""} {quien} para leerla{"s" if n != 1 else ""} por Redfish: '
                        'quítaselo antes (en su ficha de «Apps encontradas») o crea otro perfil.'}

    def _en_uso_por_hipervisor(self):
        """Uno de hipervisor no lo puede tener una máquina (la lectura de las máquinas no lo sabe usar) ni, si es de
        Proxmox VE, un clúster de otra plataforma: {campo: mensaje}."""
        if not self.pk:
            return {}
        n = self.maquinas.count()
        if n:
            quien = f'la máquina «{self.maquinas.first()}»' if n == 1 else f'{n} máquinas'
            return {'tipo': f'Lo tiene {quien}: uno de la API de vCenter o de Proxmox VE va en el clúster, no en las '
                            'máquinas. Quítaselo antes o crea otro perfil.'}
        plataforma = PLATAFORMA_DE[self.tipo]
        otros = self.clusteres.exclude(plataforma=plataforma)
        if otros.exists():
            return {'tipo': f'Lo tiene el clúster «{otros.first()}», que no es de {_nombre_plataforma(plataforma)}.'}
        return {}

    def _en_uso_por_maquinas(self):
        """Uno de SNMP o del cortafuegos no lo puede tener un clúster: {campo: mensaje}."""
        if self.clusteres.exists():
            return {'tipo': f'Lo tiene el clúster «{self.clusteres.first()}»: un clúster se lee solo con uno de la API '
                            'de vCenter o de Proxmox VE.'}
        return {}

    @property
    def es_api(self):
        """Se lee por la API de un cortafuegos (no por SNMP)."""
        return self.tipo in DE_API

    @property
    def es_hipervisor(self):
        """Lee un clúster por la API de vCenter o de Proxmox VE (va en el clúster, no en las máquinas)."""
        return self.tipo in DE_HIPERVISOR

    @property
    def es_redfish(self):
        """Lee la gestión remota de los servidores por Redfish (va en GestionRedfish, no en las máquinas)."""
        return self.tipo in DE_REDFISH

    @property
    def es_https(self):
        """Va por HTTPS: comprueba el certificado (huella_tls)."""
        return self.es_api or self.es_hipervisor

    @property
    def huellas(self):
        """Las huellas SHA-256 de huella_tls, en una tupla (una por cortafuegos)."""
        from escaner.api_https import huellas_de
        return huellas_de(self.huella_tls)

    def save(self, *args, **kwargs):
        self._sin_la_clave_de_otro_tipo()
        self.olvida_lo_que_no_usa()
        if self.tipo not in VERSION_SNMP:
            self.macro_nagios = None
        elif self.macro_nagios is None:
            with transaction.atomic():
                # dos perfiles a la vez: el segundo espera aquí a que se guarde el primero y ya ve su macro
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_advisory_xact_lock(%s)', [CANDADO_MACRO_NAGIOS])
                self.macro_nagios = self.macro_libre()
                super().save(*args, **kwargs)
            return
        super().save(*args, **kwargs)

    def macro_libre(self):
        """La primera macro de Nagios de un perfil SNMP que no tiene ningún otro perfil; None si ya no queda ninguna
        (nucleo/nagios/tablas.py: tres seguidas por perfil, desde la 201). Antes, las que van detrás de la más alta:
        la que dejó libre un perfil borrado puede seguir en el resource.cfg de Nagios con su clave, y así no la recibe
        otro perfil mientras quede alguna sin estrenar."""
        from nucleo.nagios.tablas import MACROS_POR_PERFIL, MAX_PERFILES, PRIMERA_MACRO
        usadas = set(PerfilAcceso.objects.exclude(pk=self.pk).exclude(macro_nagios=None)
                     .values_list('macro_nagios', flat=True))
        alta = max(usadas, default=0)
        todas = range(PRIMERA_MACRO, PRIMERA_MACRO + MACROS_POR_PERFIL * MAX_PERFILES, MACROS_POR_PERFIL)
        return next((m for m in sorted(todas, key=lambda m: (m < alta, m)) if m not in usadas), None)

    def usa(self, secreto):
        """El perfil, tal como está, usa ese secreto: la comunidad en SNMP v2c; las claves en v3, si tiene esa
        autenticación o ese cifrado; la clave de API en el cortafuegos y en Proxmox VE (el secreto del token); la
        contraseña en vCenter y en Redfish."""
        if secreto == 'comunidad':
            return self.tipo == TipoPerfil.SNMP_V2C
        if secreto == 'clave_api':
            return self.es_api or self.tipo == TipoPerfil.PROXMOX
        if secreto == 'contrasena':
            return self.tipo in (TipoPerfil.VCENTER, TipoPerfil.REDFISH)
        if self.tipo != TipoPerfil.SNMP_V3:
            return False
        return bool(self.autenticacion if secreto == 'clave_autenticacion' else self.cifrado)

    def _sin_la_clave_de_otro_tipo(self):
        """La clave de API es la del cortafuegos o el secreto del token de Proxmox VE: al pasar de un tipo al otro, la
        que tenía no se queda (no se manda a otro sistema), salvo que se haya escrito otra (pon). El formulario,
        además, pide volver a escribirla (PerfilAccesoFormulario._se_queda)."""
        if not self.pk or not self.clave_api:
            return
        antes = PerfilAcceso.objects.filter(pk=self.pk).values('tipo', 'clave_api').first()
        if antes is not None and antes['tipo'] != self.tipo and antes['clave_api'] == self.clave_api:
            self.clave_api = ''

    def olvida_lo_que_no_usa(self):
        """No se guardan credenciales que el perfil ya no usa: la comunidad, si no es SNMP v2c; el usuario, si es v2c
        o del cortafuegos; lo de SNMP v3, si no es v3; la clave de la autenticación o del cifrado que está en
        «Ninguno»; la clave de API, si no es del cortafuegos ni de Proxmox VE; la contraseña, si no es de vCenter ni de
        Redfish; la huella del certificado, si no va por HTTPS con ella (la de cada gestión remota de Redfish va en su
        GestionRedfish); y el servidor, si no es de un hipervisor."""
        if self.tipo == TipoPerfil.SNMP_V2C or self.es_api:
            self.usuario = ''
        if self.tipo != TipoPerfil.SNMP_V3:
            self.autenticacion = self.cifrado = ''
        if not self.es_https:
            self.huella_tls = ''
        if not self.es_hipervisor:
            self.servidor = ''
        for secreto in SECRETOS:
            if not self.usa(secreto):
                setattr(self, secreto, '')
            if not getattr(self, secreto):
                setattr(self, escrita(secreto), None)

    # ------------------------------------------------------------------ las credenciales cifradas
    def pon(self, secreto, texto):
        """Guarda cifrado un secreto (comunidad, clave_autenticacion, clave_cifrado, clave_api o contrasena) y apunta
        cuándo se escribió. cifrado.SinClave si falta la clave del .env."""
        if secreto not in SECRETOS:
            raise ValueError(secreto)
        setattr(self, secreto, cifrado.cifra(texto))
        setattr(self, escrita(secreto), timezone.now() if texto else None)

    def lee(self, secreto):
        """Un secreto en claro. cifrado.SinClave o cifrado.NoSeDescifra si no se puede leer."""
        if secreto not in SECRETOS:
            raise ValueError(secreto)
        return cifrado.descifra(getattr(self, secreto))

    def guardados(self):
        """Los secretos que tiene guardados."""
        return [s for s in SECRETOS if getattr(self, s)]

    def ilegibles(self):
        """Los secretos guardados que no se pueden leer con la clave del .env (hay que volver a
        escribirlos)."""
        return [s for s in self.guardados() if not cifrado.se_lee(getattr(self, s))]

    def aviso_claves(self):
        """Qué pasa con sus secretos, si no se pueden leer ('' si se leen todos)."""
        malos = self.ilegibles()
        if not malos:
            return ''
        nombres = _enumera([NOMBRES_SECRETOS[s] for s in malos])
        verbo = 'No se puede leer' if len(malos) == 1 else 'No se pueden leer'
        if cifrado.problema():
            return f'{verbo} {nombres}: falta la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO) o no vale.'
        guardo, cual = ('se guardó', 'escribirla') if len(malos) == 1 else ('se guardaron', 'escribirlas')
        return (f'{verbo} {nombres} con la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO): {guardo} con '
                f'otra. Hay que volver a {cual} (Editar).')

    def estado_claves(self):
        """(texto, color) de sus claves, para la lista: guardadas, que no se pueden leer o que faltan."""
        if self.ilegibles():
            return 'No se pueden leer', 'red'
        if any(self.usa(s) and not getattr(self, s) for s in SECRETOS):
            return 'Faltan', 'orange'
        if self.guardados():
            return 'Guardadas', 'green'
        return 'No lleva', 'secondary'

    def credenciales(self):
        """Las credenciales del cliente SNMP (escaner/snmp/cliente.Credenciales), con los secretos en claro. ErrorSNMP
        si el tipo no es de SNMP; cifrado.SinClave o cifrado.NoSeDescifra si no se pueden leer."""
        from escaner.snmp.cliente import Credenciales, ErrorSNMP
        if self.tipo not in VERSION_SNMP:
            raise ErrorSNMP(f'el tipo «{self.get_tipo_display()}» todavía no se puede usar')
        return Credenciales(version=VERSION_SNMP[self.tipo], comunidad=self.lee('comunidad'), usuario=self.usuario,
                            auth=self.autenticacion, auth_clave=self.lee('clave_autenticacion'), priv=self.cifrado,
                            priv_clave=self.lee('clave_cifrado'), puerto=self.puerto, espera=float(self.espera),
                            reintentos=self.reintentos)

    def acceso_hipervisor(self):
        """El acceso a la API de vCenter o de Proxmox VE (escaner/hipervisores/acceso.Acceso), con el secreto en
        claro. ErrorHipervisor si el tipo no es de hipervisor; cifrado.SinClave o cifrado.NoSeDescifra si no se puede
        leer."""
        from escaner.hipervisores.acceso import Acceso, ErrorHipervisor
        if not self.es_hipervisor:
            raise ErrorHipervisor(f'el tipo «{self.get_tipo_display()}» no es el de la API de un hipervisor')
        secreto = self.lee('clave_api' if self.tipo == TipoPerfil.PROXMOX else 'contrasena')
        return Acceso(tipo=self.tipo, servidor=self.servidor, puerto=self.puerto, usuario=self.usuario,
                      secreto=secreto, huella=self.huella_tls, espera=float(self.espera), reintentos=self.reintentos)

    def acceso_api(self):
        """El acceso a la API del cortafuegos (escaner/api_panos.Acceso), con la clave en claro. ErrorAPI si el tipo no
        es de API; cifrado.SinClave o cifrado.NoSeDescifra si no se puede leer."""
        from escaner.api_panos import Acceso, ErrorAPI
        if not self.es_api:
            raise ErrorAPI(f'el tipo «{self.get_tipo_display()}» no es el de la API de un cortafuegos')
        return Acceso(clave=self.lee('clave_api'), puerto=self.puerto, huella=self.huella_tls,
                      espera=float(self.espera), reintentos=self.reintentos)

    def acceso_redfish(self):
        """El usuario y la contraseña de Redfish (escaner/redfish.Acceso), con la contraseña en claro. Solo lo llama la
        lectura del contenedor lecturas (escaner/ronda_redfish.py). ErrorRedfish si el tipo no es de Redfish;
        cifrado.SinClave o cifrado.NoSeDescifra si no se puede leer."""
        from escaner.redfish import Acceso, ErrorRedfish
        if not self.es_redfish:
            raise ErrorRedfish(f'el tipo «{self.get_tipo_display()}» no es el de Redfish')
        return Acceso(usuario=self.usuario, contrasena=self.lee('contrasena'), puerto=self.puerto,
                      espera=float(self.espera), reintentos=min(self.reintentos, 1))

    # ------------------------------------------------------------------ la ficha (nucleo/ficha.valor_html)
    def _html_secreto(self, secreto):
        if secreto in self.ilegibles():
            return format_html('<span class="text-danger">{}</span>', 'No se puede leer: hay que volver a escribirla')
        cuando = getattr(self, escrita(secreto))
        el = f' el {timezone.localtime(cuando):%d/%m/%Y %H:%M}' if cuando else ''
        return format_html('Guardada{} <span class="text-secondary">· solo se escribe: no se enseña</span>', el)

    def html_comunidad(self):
        return self._html_secreto('comunidad')

    def html_clave_autenticacion(self):
        return self._html_secreto('clave_autenticacion')

    def html_clave_cifrado(self):
        return self._html_secreto('clave_cifrado')

    def html_clave_api(self):
        return self._html_secreto('clave_api')

    def html_contrasena(self):
        return self._html_secreto('contrasena')

    def html_huella_tls(self):
        # una por línea
        return format_html_join(SafeString('<br>'), '<code class="text-break">{}</code>', ((h,) for h in self.huellas))


# ---------------------------------------------------------------------------------------------- equipos descubiertos
class EstadoDescubierto(models.TextChoices):
    PENDIENTE = 'pendiente', 'Pendiente'
    DADO_DE_ALTA = 'dado_de_alta', 'Dado de alta'
    ASOCIADO = 'asociado', 'Asociado'
    IGNORADO = 'ignorado', 'Ignorado'


# los que se revisaron con una máquina: dicen de dónde salió cada una (la limpieza no los borra nunca)
CON_MAQUINA = (EstadoDescubierto.DADO_DE_ALTA, EstadoDescubierto.ASOCIADO)


class FuenteDescubierto(models.TextChoices):
    ESCANER = 'escaner', 'Escáner (ARP o ping)'
    SNMP_MACS = 'snmp_macs', 'SNMP: tabla de MACs'
    SNMP_ARP = 'snmp_arp', 'SNMP: tabla ARP'
    SNMP_VECINO = 'snmp_vecino', 'SNMP: vecino LLDP/CDP'
    API_ARP = 'api_arp', 'API: tabla ARP'
    API_HIPERVISOR = 'api_hipervisor', 'API de un hipervisor'
    RESULTADO = 'resultado', 'Resultado de escaneo'


# las de la tabla ARP de un router o un cortafuegos (por SNMP o por su API): no cuentan como que el equipo responda
DE_TABLA_ARP = (FuenteDescubierto.SNMP_ARP, FuenteDescubierto.API_ARP)
# y las que no lo dicen por la red: la IP de una máquina virtual que da su hipervisor (la que dice el agente de dentro)
NO_RESPONDEN = (*DE_TABLA_ARP, FuenteDescubierto.API_HIPERVISOR)


class ConLoQueSeCalcula(ModelIterable):
    """Al leer los equipos descubiertos, cada uno con lo que se calcula (catalogo.calcula) ya puesto: unas pocas
    consultas para todos (EquipoDescubierto.para_exportar)."""

    def __iter__(self):
        from .catalogo import calcula
        equipos = list(super().__iter__())
        calculados = calcula(equipos)
        for e in equipos:
            e._calculado = calculados[e.pk]
            yield e


# lo que trae quien lo ve (apuntar.apunta): se corrige a mano, y lo vuelve a poner el descubrimiento al verlo. El
# sistema operativo, el fabricante y el modelo llevan «_detectado» en el nombre: no son los del catálogo (se calculan,
# catalogo.py), y una columna «modelo» o «fabricante» se exporta como la de las máquinas (importacion/exportar.py)
DETECTADOS = ('nombre', 'sistema_detectado', 'fabricante_detectado', 'modelo_detectado', 'num_serie')


# la última vez que se vio, de dónde y quién lo vio cambian en cada pasada: no cuentan como cambio en el historial
@seguir('ultima_vez', 'fuente', 'visto_por')
class EquipoDescubierto(Base):
    """
    Lo que el descubrimiento (o un resultado de escaneo) encuentra en la red y no está en el inventario: la cola que
    una persona revisa.

    Una fila por equipo: por su MAC o, si no la tiene, por su IP (lo exige la base de datos). La llena
    apuntar.apunta(), a la que llaman el escáner, las tablas de MACs y ARP de los switches y routers, sus vecinos
    LLDP/CDP y la plantilla Resultado de escaneo; no se añade a mano. Nada entra solo en el inventario: se da de
    alta como máquina, se asocia a una que ya existe o se ignora. Los pendientes que no se ven en 30 días y los
    ignorados que no se ven en 180 se borran; los dados de alta y los asociados, nunca (limpiezas.py).
    """
    ip = models.ForeignKey('red.DireccionIP', models.SET_NULL, null=True, blank=True, related_name='descubiertos',
                           verbose_name='IP',
                           help_text='La IP en «Revisar» que se da de alta al verlo (o la que trae el resultado de '
                                     'escaneo).')
    mac = MacField('MAC', null=True, blank=True)
    nombre = models.CharField('nombre detectado', max_length=255, blank=True, help_text='Hostname, DNS o NetBIOS.')
    sistema_detectado = models.CharField('sistema operativo detectado', max_length=255, blank=True,
                                         help_text='Tal cual lo devuelve la herramienta.')
    fabricante_detectado = models.CharField('fabricante detectado', max_length=200, blank=True)
    modelo_detectado = models.CharField('modelo detectado', max_length=200, blank=True)
    num_serie = models.CharField('nº de serie detectado', max_length=100, blank=True)
    visto_por = models.ForeignKey('maquinas.Maquina', models.SET_NULL, null=True, blank=True,
                                  related_name='equipos_vistos', verbose_name='visto por',
                                  help_text='El switch o router de cuya tabla (SNMP) sale; vacío si lo vio el propio '
                                            'servidor (ARP, ping).')
    fuente = models.CharField('fuente', max_length=15, choices=FuenteDescubierto.choices,
                              help_text='Qué lo descubrió (la última vez que se vio).')
    primera_vez = models.DateTimeField('primera vez visto', default=timezone.now)
    ultima_vez = models.DateTimeField('última vez visto', default=timezone.now)
    estado = models.CharField('estado', max_length=15, choices=EstadoDescubierto.choices,
                              default=EstadoDescubierto.PENDIENTE)
    motivo = models.CharField('motivo (si se ignora)', max_length=300, blank=True)
    maquina = models.ForeignKey('maquinas.Maquina', models.SET_NULL, null=True, blank=True,
                                related_name='descubrimientos', verbose_name='máquina',
                                help_text='La creada o asociada al revisarlo.')
    revisado_por = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name='revisado por')
    revisado = models.DateTimeField('revisado el', null=True, blank=True)

    URL = 'equipos'
    ICONO = 'ti-zoom-question'
    COLORES_ESTADO = {'pendiente': 'yellow', 'dado_de_alta': 'green', 'asociado': 'azure', 'ignorado': 'secondary'}
    RELACIONADOS = ('ip', 'visto_por', 'maquina', 'revisado_por')
    RELACIONADO_COMO = {'visto_por': 'vistos por ella', 'maquina': 'revisados con ella'}
    # su plantilla es «Resultado de escaneo» (importacion/reglas.ReglaResultadoEscaneo), que pasa cada fila por
    # apunta(). Lleva también lo que pusieron el descubrimiento y la revisión (la fuente, quién lo vio, cuándo, el
    # estado, el motivo, la máquina, quién lo revisó y cuándo): al importar en la web no se lee (lo ponen el
    # descubrimiento y los botones de su ficha), pero el Excel de todo el inventario (importa_global) lo carga
    # tal cual, para que una instalación nueva no pierda de dónde salió cada máquina
    # lo que solo sale al exportar la lista (la importación lo reconoce y no lo lee): lo que se calcula. Se lee
    # para todas las filas a la vez (para_exportar)
    SOLO_EXPORTACION = [
        ('Fabricante (calculado)', 'fabricante_calculado'), ('Sistema operativo (calculado)', 'sistema_calculado'),
        ('Segmento', 'segmento_calculado'),
    ]

    class Meta:
        ordering = ['-ultima_vez', '-pk']
        verbose_name = 'equipo descubierto'
        verbose_name_plural = 'equipos descubiertos'
        constraints = [
            models.UniqueConstraint(fields=['mac'], name='equipodescubierto_mac_unica',
                                    violation_error_message='Ya hay un equipo descubierto con esa MAC.'),
            models.UniqueConstraint(fields=['ip'], condition=Q(mac__isnull=True),
                                    name='equipodescubierto_ip_unica_sin_mac',
                                    violation_error_message='Ya hay un equipo descubierto sin MAC con esa IP.'),
            models.CheckConstraint(condition=Q(mac__isnull=False) | Q(ip__isnull=False),
                                   name='equipodescubierto_con_mac_o_ip',
                                   violation_error_message='Un equipo descubierto necesita su MAC o su IP.'),
        ]

    def __str__(self):
        if self.nombre:
            return self.nombre
        if self.mac:
            return str(self.mac).upper()
        if self.ip_id:
            return str(self.ip)
        return f'Equipo descubierto {self.pk}'

    def html_revisado_por(self):
        return self.revisado_por.get_full_name() or self.revisado_por.username

    # ------------------------------------------------------------------ lo que se calcula (catalogo.py)
    @classmethod
    def para_exportar(cls, objetos):
        """Los equipos de la exportación, cada uno con lo que se calcula ya puesto al leerlos: unas pocas consultas
        para todos, no unas cuantas por fila (lo llama la exportación por SOLO_EXPORTACION)."""
        objetos = objetos.select_related('ip', 'visto_por', 'maquina', 'revisado_por')
        objetos._iterable_class = ConLoQueSeCalcula
        return objetos

    def calculado(self):
        """Lo que se calcula de él (catalogo.Calculado): el que trae para_exportar() o, si no, solo el suyo."""
        if getattr(self, '_calculado', None) is None:
            from .catalogo import calcula
            self._calculado = calcula([self])[self.pk]
        return self._calculado

    def fabricante_calculado(self):
        """El del catálogo; si no está, lo que dice la lista de su MAC."""
        c = self.calculado()
        if c.fabricante is not None:
            return str(c.fabricante)
        return f'{c.de_la_mac} (por la MAC)' if c.de_la_mac else ''

    def sistema_calculado(self):
        return self.calculado().sistema

    def segmento_calculado(self):
        s = self.calculado().segmento
        return str(s) if s is not None else ''

    def ya_no_lo_tiene(self):
        """La máquina con la que se revisó ya no lo tiene en el inventario: se borró, ya no tiene su MAC o, si no
        tiene MAC, su IP ya no es de esa máquina."""
        from maquinas.models import MAC
        if self.maquina_id is None:
            return True
        if self.mac:
            return not MAC.objects.filter(direccion=self.mac, maquina_id=self.maquina_id).exists()
        return self.ip_id is None or self.ip.maquina_id != self.maquina_id

    def volvio(self):
        """Se revisó con una máquina y ha vuelto a pendiente porque esa máquina ya no lo tiene."""
        return self.estado == EstadoDescubierto.PENDIENTE and self.revisado is not None

    def revisado_con(self):
        """(nombre, URL o None) de la máquina con la que se revisó: la de ahora o, si se borró, la que dice su
        historial. None si nunca se revisó con una."""
        if self.maquina_id:
            return str(self.maquina), self.maquina.get_absolute_url()
        from maquinas.models import Maquina
        from nucleo.historial import modelo_eventos
        evento, de_maquina = modelo_eventos(EquipoDescubierto), modelo_eventos(Maquina)
        cual = (evento.objects.filter(pgh_obj_id=self.pk, maquina_id__isnull=False).order_by('-pgh_id')
                .values_list('maquina_id', flat=True).first()) if evento and self.pk else None
        if cual is None:
            return None
        nombre = (de_maquina.objects.filter(pgh_obj_id=cual).order_by('-pgh_id').values_list('nombre', flat=True)
                  .first()) if de_maquina else None
        return (nombre or f'la máquina {cual}'), None


# ---------------------------------------------------------------------------------------------- apps encontradas
class EstadoWeb(models.TextChoices):
    NUEVA = 'nueva', 'Nueva'
    DADA_DE_ALTA = 'dada_de_alta', 'Dada de alta'
    DESCARTADA = 'descartada', 'Descartada'


class Esquema(models.TextChoices):
    HTTP = 'http', 'HTTP'
    HTTPS = 'https', 'HTTPS'


# las categorías de lo que es (escaner/huellas_web.py); vacía, aún sin clasificar (nunca ha respondido como web)
CATEGORIAS_WEB = list(huellas_web.CATEGORIAS.items())
CONFIANZAS_WEB = list(huellas_web.CONFIANZAS.items())


class GestionWeb(models.TextChoices):
    """Cómo se ha asociado la gestión remota de un servidor (un iDRAC, un iLO) a su máquina."""
    AUTOMATICA = 'automatica', 'Por su nº de serie (escáner)'
    CONFIRMADA = 'confirmada', 'Confirmada por una persona'
    REDFISH = 'redfish', 'Por lo que dice su Redfish'


# cuándo se vio y se leyó por última vez cambian en cada pasada, y el error de la última lectura va y viene (un equipo
# apagado un rato): no cuentan como cambio en el historial. Tampoco lo que se guarda para volver a clasificarla (sus
# pistas, el certificado que enseña, lo que dijo su gestión remota) ni cuándo se clasificó: sí lo que sale de ello
@seguir('ultima_vez', 'leida', 'error', 'huella', 'pistas', 'certificado_visto', 'lectura_gestion', 'clasificada')
class WebEncontrada(Base):
    """
    Una web (una página HTTP o HTTPS) que el escáner ha encontrado en un puerto abierto de la red: la cola de «Apps
    encontradas», que una persona revisa. Una fila por puerto, la de su IP (host vacío: pedida a la IP) y, en un
    servidor con varias webs en la misma IP, una más por cada nombre que enseña otra cosa (host: el nombre con el que
    se ha pedido, en el saludo TLS y en la cabecera Host; escaner/nombres.py). La llena la lectura de las webs del
    escaneo de puertos (escaner/webs.py), que pide «/» y apunta lo que responde; no se añade a mano. Todo lo que trae
    (el título, el servidor, adónde redirige) lo ha escrito quien sea en la red: se guarda limpio y recortado, y se
    enseña como texto. El nombre no: lo ha comprobado el escáner (solo letras, cifras, «-» y puntos, en ASCII). Nada
    entra solo en el inventario: se da de alta como aplicación (con su despliegue en la máquina de la IP) o se
    descarta. Las nuevas que no se ven en 30 días y las descartadas que no se ven en 180 se borran; las dadas de alta,
    nunca (limpiezas.py).
    """
    puerto = models.ForeignKey('red.PuertoAbierto', models.CASCADE, related_name='webs', verbose_name='puerto')
    host = models.CharField('nombre', max_length=253, blank=True,
                            help_text='Con el que se ha pedido la web (en HTTPS, también en el saludo TLS), en la '
                                      'misma IP. Vacío: pedida a la IP.')
    esquema = models.CharField('esquema', max_length=5, choices=Esquema.choices, blank=True,
                               help_text='Con el que ha respondido. Vacío: nunca ha respondido una web.')
    codigo = models.PositiveSmallIntegerField('código HTTP', null=True, blank=True,
                                              help_text='El de la última respuesta (tras las redirecciones seguidas).')
    url = models.CharField('URL', max_length=500, blank=True,
                           help_text='La de la última respuesta, en la misma IP (sin lo que va detrás de «?» o «;»).')
    titulo = models.CharField('título', max_length=200, blank=True, help_text='El <title> de la página.')
    servidor = models.CharField('servidor', max_length=200, blank=True, help_text='Lo que dice su cabecera Server.')
    tipo = models.CharField('tipo de contenido', max_length=100, blank=True)
    redirige_a = models.CharField('redirige a', max_length=500, blank=True,
                                  help_text='Adónde manda, si no se sigue (otra máquina, u otro puerto de su IP que no '
                                            'es una web abierta).')
    certificado = models.ForeignKey('certificados.Certificado', models.SET_NULL, null=True, blank=True,
                                    related_name='webs_encontradas', verbose_name='certificado',
                                    help_text='El que enseña su HTTPS, si está en Certificados.')
    # la huella SHA-256 de ese certificado, esté o no en Certificados (un autofirmado no se apunta): para comparar con
    # ella lo que enseña la misma web leída por un nombre (escaner/webs.py: sin_nada_propio), también en otra pasada
    huella = models.CharField('huella SHA-256 de su certificado', max_length=64, blank=True)
    error = models.CharField('último error', max_length=200, blank=True,
                             help_text='Si la última lectura falló (lo demás es de la última que salió bien).')
    primera_vez = models.DateTimeField('primera vez vista', default=timezone.now)
    ultima_vez = models.DateTimeField('última vez vista', default=timezone.now,
                                      help_text='La última pasada del escaneo de puertos que vio su puerto abierto.')
    leida = models.DateTimeField('leída el', null=True, blank=True)
    estado = models.CharField('estado', max_length=15, choices=EstadoWeb.choices, default=EstadoWeb.NUEVA)
    aplicacion = models.ForeignKey('aplicaciones.Aplicacion', models.SET_NULL, null=True, blank=True,
                                   related_name='webs_encontradas', verbose_name='aplicación',
                                   help_text='La que se dio de alta con ella.')
    despliegue = models.ForeignKey('aplicaciones.Despliegue', models.SET_NULL, null=True, blank=True,
                                   related_name='webs_encontradas', verbose_name='despliegue')
    revisada_por = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name='revisada por')
    revisada = models.DateTimeField('revisada el', null=True, blank=True)
    # qué es (escaner/huellas_web.py): lo pone el escáner en cada lectura y, con lo guardado, clasifica_webs
    categoria = models.CharField('categoría', max_length=20, choices=CATEGORIAS_WEB, blank=True, default='',
                                 db_default='', help_text='Lo que es, por lo que enseña. Vacía: aún sin clasificar.')
    producto = models.CharField('producto', max_length=100, blank=True, default='', db_default='')
    confianza = models.CharField('confianza', max_length=5, choices=CONFIANZAS_WEB, blank=True, default='',
                                 db_default='', help_text='Cuánto dice lo que se ha visto (un título claro: alta; una '
                                                          'palabra suelta: baja).')
    identificadores = models.JSONField('identificadores', default=dict, blank=True,
                                       help_text='De la gestión remota de un servidor: su nº de serie, su modelo y su '
                                                 'nombre, y de dónde sale cada uno.')
    clasificada = models.DateTimeField('clasificada el', null=True, blank=True)
    # lo que se guarda para volver a clasificarla sin leerla: las pistas de su HTML (claves de huellas_web.MARCAS), el
    # sujeto, el emisor y los nombres del certificado que enseña (también uno autofirmado, que Certificados no guarda)
    # y lo que dijo su gestión remota sin entrar (huellas_web.junta)
    pistas = models.JSONField('pistas de su HTML', default=list, blank=True)
    certificado_visto = models.JSONField('certificado que enseña', default=dict, blank=True)
    lectura_gestion = models.JSONField('lo que dice su gestión remota', default=dict, blank=True)
    cifrado_debil = models.CharField('cifrado débil', max_length=100, blank=True, default='', db_default='',
                                     help_text='Solo saluda con TLS de antes: su protocolo y su cifrado.')
    # la máquina que gestiona (la gestión remota de un servidor): la asocia el escáner si su nº de serie es el de una
    # sola máquina, la lectura por Redfish si una MAC o el nº de serie de su servidor es de una sola, o una persona
    # (descubrimiento/gestion.py). Lo que asoció o descartó una persona no lo toca nadie más; lo que asoció la lectura
    # por Redfish, el escáner tampoco
    maquina_gestionada = models.ForeignKey('maquinas.Maquina', models.SET_NULL, null=True, blank=True,
                                           related_name='gestion_remota', verbose_name='gestiona a',
                                           help_text='El servidor del que es la gestión remota.')
    gestion = models.CharField('asociada', max_length=12, choices=GestionWeb.choices, blank=True, default='',
                               db_default='')
    gestion_motivo = models.CharField('por qué', max_length=300, blank=True, default='', db_default='')
    gestion_por = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                    related_name='+', verbose_name='asociada por')
    gestion_el = models.DateTimeField('asociada el', null=True, blank=True)

    URL = 'apps'
    ICONO = 'ti-world-search'
    COLORES_ESTADO = {'nueva': 'yellow', 'dada_de_alta': 'green', 'descartada': 'secondary'}
    RELACIONADOS = ('puerto__ip__maquina', 'certificado', 'aplicacion', 'despliegue__aplicacion',
                    'despliegue__maquina', 'revisada_por', 'maquina_gestionada', 'gestion_por')
    RELACIONADO_COMO = {'aplicacion': 'dadas de alta como ella', 'maquina_gestionada': 'su gestión remota'}
    # el estado sale arriba, con la situación (encontradas.Situacion: por revisar, ya en el inventario...); la huella,
    # con su certificado; lo de la gestión remota, en su tarjeta (con sus identificadores); lo guardado para volver a
    # clasificarla, en ninguna parte (son datos de la red, ya resumidos en lo demás)
    NO_FICHA = ('estado', 'huella', 'identificadores', 'pistas', 'certificado_visto', 'lectura_gestion',
                'maquina_gestionada', 'gestion', 'gestion_motivo', 'gestion_por', 'gestion_el')
    NO_SE_IMPORTA = True            # la llena el escáner: solo se exporta
    # al exportar (la importación no las lee): lo que ha leído el escáner y la revisión; el estado, con la situación
    SOLO_EXPORTACION = [
        ('IP', 'ip_texto'), ('Puerto', 'numero'), ('Nombre', 'host'), ('Máquina', 'maquina'), ('Título', 'titulo'),
        ('URL', 'url'),
        ('Código HTTP', 'codigo'), ('Servidor', 'servidor'), ('Tipo de contenido', 'tipo'),
        ('Redirige a', 'redirige_a'), ('Certificado', 'certificado'), ('Último error', 'error'),
        ('Primera vez vista', 'primera_vez'), ('Última vez vista', 'ultima_vez'), ('Leída el', 'leida'),
        ('Estado', 'situacion_texto'), ('Aplicación', 'aplicacion'), ('Revisada por', 'revisada_por_texto'),
        ('Revisada el', 'revisada'),
        ('Categoría', 'get_categoria_display'), ('Producto', 'producto'), ('Confianza', 'get_confianza_display'),
        ('Nº de serie del servidor', 'num_serie_gestionado'), ('Cifrado débil', 'cifrado_debil'),
        ('Gestiona a', 'maquina_gestionada'), ('Asociada', 'get_gestion_display'),
    ]

    class Meta:
        ordering = ['-ultima_vez', '-pk']
        verbose_name = 'app encontrada'
        verbose_name_plural = 'apps encontradas'
        constraints = [
            # una por puerto y nombre: la de la IP (sin nombre) y una por cada nombre con el que se ha leído
            models.UniqueConstraint(fields=['puerto', 'host'], name='webencontrada_puerto_host_unico',
                                    violation_error_message='Ese puerto ya tiene su app encontrada con ese nombre.'),
        ]

    def __str__(self):
        if self.titulo:
            return self.titulo
        if self.url:
            return self.url
        return f'{self.host or self.ip_texto}:{self.numero}' if self.puerto_id else f'App encontrada {self.pk}'

    @classmethod
    def para_exportar(cls, objetos):
        """Lo que leen las columnas de SOLO_EXPORTACION, para todas las filas a la vez (también si ya están en el
        inventario: encontradas.con_situacion). Lo que puede faltar, con prefetch_related: la exportación vuelve a
        pedir select_related() (importacion.exportar.con_lo_que_leen) y, sin columnas de otras tablas en su plantilla,
        eso deja solo las relaciones que no pueden faltar (el puerto y su IP)."""
        from .encontradas import con_situacion
        return con_situacion(objetos.select_related('puerto__ip').prefetch_related(
            'puerto__ip__maquina', 'certificado', 'aplicacion', 'revisada_por', 'maquina_gestionada'))

    @property
    def ip_texto(self):
        """La IP de su puerto, sin la máscara."""
        return str(self.puerto.ip.direccion.ip)

    @property
    def numero(self):
        return self.puerto.puerto

    @property
    def donde(self):
        """Dónde se ha leído: «192.0.2.10:443» o, la leída por un nombre, «intranet.example.org en 192.0.2.10:443»."""
        donde = f'{self.ip_texto}:{self.numero}'
        return f'{self.host} en {donde}' if self.host else donde

    @property
    def maquina(self):
        """La de la IP de su puerto (None si la IP no es de ninguna)."""
        return self.puerto.ip.maquina

    def revisada_por_texto(self):
        u = self.revisada_por
        return (u.get_full_name() or u.username) if u is not None else ''

    @property
    def num_serie_gestionado(self):
        """El nº de serie del servidor que dice su gestión remota ('' si no lo dice)."""
        return str((self.identificadores or {}).get('num_serie') or '')

    @property
    def es_gestion(self):
        return self.categoria == huellas_web.GESTION

    def situacion_texto(self):
        """La situación (encontradas.Situacion), con lo que trae de con_situacion() o, si no viene de ahí, calculada
        ahora."""
        from .encontradas import en_el_inventario, situacion
        en = getattr(self, 'en_inventario', None)
        if en is None:
            en = bool(en_el_inventario([self]).get(self.pk))
        return situacion(self, en).label

    def html_url(self):
        # solo una web se enlaza (es_web: http o https), y en otra pestaña que no sabe de dónde viene
        from nucleo.ficha import es_web
        if not es_web(self.url):
            return self.url
        return format_html('<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>', self.url, self.url)

    def html_redirige_a(self):
        # otra máquina: no se enlaza (es lo que ha dicho la web, no algo del inventario)
        return _texto_de_la_red(self.redirige_a)

    # lo demás que ha escrito la web, también como texto (aunque empiece por http://, no es un enlace)
    def html_titulo(self):
        return _texto_de_la_red(self.titulo)

    def html_servidor(self):
        return _texto_de_la_red(self.servidor)

    def html_tipo(self):
        return _texto_de_la_red(self.tipo)

    def html_error(self):
        return _texto_de_la_red(self.error)

    def html_codigo(self):
        return html_codigo(self.codigo)

    def html_certificado(self):
        return html_certificado(self.certificado)

    def html_revisada_por(self):
        return self.revisada_por_texto()

    def html_producto(self):
        return _texto_de_la_red(self.producto) if self.producto else None

    def html_cifrado_debil(self):
        if not self.cifrado_debil:
            return None
        return format_html('<span class="badge bg-orange-lt">Cifrado débil</span> <span class="text-break">{}</span>',
                           self.cifrado_debil)


class GestionDescartada(models.Model):
    """
    Una máquina que no es la que gestiona una gestión remota (la web de un iDRAC, un iLO...): la descartó una persona
    (la sugerencia, o la asociación que había). El escáner no la vuelve a asociar ni se vuelve a sugerir
    (descubrimiento/gestion.py). Se borra con la web o con la máquina.
    """
    web = models.ForeignKey(WebEncontrada, models.CASCADE, related_name='gestion_descartada', verbose_name='web')
    maquina = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='+', verbose_name='máquina')
    por = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name='+',
                            verbose_name='descartada por')
    cuando = models.DateTimeField('descartada el', default=timezone.now)

    class Meta:
        verbose_name = 'gestión remota descartada'
        verbose_name_plural = 'gestiones remotas descartadas'
        constraints = [models.UniqueConstraint(fields=['web', 'maquina'], name='gestiondescartada_web_maquina_unica')]

    def __str__(self):
        return f'{self.web_id} → {self.maquina_id}'


# lo que cambia en cada lectura (cuándo, cómo fue, lo leído, la huella que se ha visto) no cuenta como cambio en el
# historial: sí el perfil, el destino confirmado (con su huella, quién y cuándo) y las propuestas descartadas
@seguir('pedida', 'ultima', 'ultima_buena', 'error', 'configuracion', 'corregir', 'rechazada', 'segundos', 'leido',
        'huella_vista')
class GestionRedfish(EstadoDeLectura, models.Model):
    """
    La gestión remota de un servidor (una app encontrada de la categoría «Gestión remota de servidor»: su iDRAC, su
    iLO, su XCC...) que se lee por Redfish con un perfil de acceso de Redfish (un usuario de solo lectura): lo que dice
    de su servidor (su nº de serie, su modelo, su nombre, las MACs de sus tarjetas) para asociarla a su máquina
    (descubrimiento/gestion.py). Una fila por gestión remota con perfil; sin fila, no se lee.

    Las credenciales del perfil solo van a la que una persona con permiso para cambiar los perfiles ha confirmado: su IP
    y su puerto (destino_confirmado) y el certificado que presentaba (huella_confirmada, su SHA-256). Si cambia
    cualquiera de los dos, no se le manda nada hasta que se vuelva a confirmar. Solo la lee el contenedor lecturas
    (escaner/ronda_redfish.py), y solo con GET: la web no descifra nunca la contraseña de un perfil de Redfish.

    Lo de cada lectura (cuándo, cómo fue, lo leído) va como en LecturaSNMP (EstadoDeLectura); unas credenciales que el
    servidor rechaza (rechazada) no se vuelven a mandar solas hasta que cambie el perfil o alguien pida «Leer ahora»:
    así no se bloquea la cuenta. Se borra con su web o con su perfil (o al quitárselo).
    """
    web = models.OneToOneField(WebEncontrada, models.CASCADE, related_name='redfish', verbose_name='gestión remota')
    perfil = models.ForeignKey(PerfilAcceso, models.CASCADE, related_name='gestiones_redfish',
                               verbose_name='perfil de acceso', limit_choices_to={'tipo': TipoPerfil.REDFISH})
    destino_confirmado = models.CharField('destino confirmado', max_length=60, blank=True,
                                          help_text='La IP y el puerto que confirmó una persona. Vacío: sin '
                                                    'confirmar (no se le manda nada).')
    huella_confirmada = models.CharField('certificado confirmado', max_length=95, blank=True,
                                         help_text='La huella SHA-256 del certificado que presentaba al confirmarlo: '
                                                   'solo se le manda algo si presenta ese.')
    confirmado_por = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                       related_name='+', verbose_name='confirmado por')
    confirmado_el = models.DateTimeField('confirmado el', null=True, blank=True)
    pedida = models.DateTimeField('lectura pedida el', null=True, blank=True,
                                  help_text='«Leer ahora»: la lee la siguiente vuelta del contenedor lecturas.')
    ultima = models.DateTimeField('última lectura', null=True, blank=True)
    ultima_buena = models.DateTimeField('última buena', null=True, blank=True)
    error = models.CharField('error', max_length=500, blank=True, help_text='Vacío si la última lectura fue bien.')
    configuracion = models.BooleanField('aviso de configuración', default=False)
    corregir = models.CharField('qué corregir', max_length=200, blank=True)
    rechazada = models.BooleanField('credenciales rechazadas', default=False,
                                    help_text='No se vuelve a leer sola hasta que cambie el perfil o se pida «Leer '
                                              'ahora».')
    segundos = models.FloatField('segundos', null=True, blank=True)
    leido = models.JSONField('lo leído', default=dict, blank=True,
                             help_text='Lo que dijo en la última lectura buena (escaner/redfish.Lectura.como_json).')
    huella_vista = models.CharField('certificado visto', max_length=95, blank=True,
                                    help_text='El que presentó la última vez, si no es el confirmado.')
    propuestas_descartadas = models.JSONField('propuestas descartadas', default=list, blank=True,
                                              help_text='Los valores que una persona no quiso poner en la máquina '
                                                        '([campo, valor]): no se vuelven a proponer.')

    class Meta:
        verbose_name = 'gestión remota por Redfish'
        verbose_name_plural = 'gestiones remotas por Redfish'

    def __str__(self):
        return f'Redfish de {self.web_id}'

    @property
    def destino(self):
        """Adónde iría ahora: «IP:puerto» de su web."""
        return f'{self.web.ip_texto}:{self.web.numero}'

    @property
    def confirmada(self):
        """Su destino de ahora es el confirmado, con un certificado confirmado."""
        return bool(self.huella_confirmada) and self.destino_confirmado == self.destino

    @property
    def sistemas(self):
        return [s for s in (self.leido or {}).get('sistemas') or [] if isinstance(s, dict)]

    @property
    def gestores(self):
        return [g for g in (self.leido or {}).get('gestores') or [] if isinstance(g, dict)]


def estado_redfish(g):
    """(texto, color) de cómo va la lectura por Redfish de una gestión remota (sin su web: sin consultas de más): por
    confirmar (también con un certificado que ha cambiado), aún sin leer, leída bien o con error."""
    if not g.destino_confirmado or not g.huella_confirmada or g.huella_vista:
        return 'Por confirmar', 'orange'
    if g.ultima is None:
        return 'Sin leer', 'secondary'
    if g.error:
        return ('Aviso de configuración', 'orange') if g.configuracion else ('Error', 'red')
    return 'Leída', 'green'


class PasoNombres(models.TextChoices):
    WEBS = 'webs', 'Webs'
    CERTIFICADOS = 'certificados', 'Certificados'


class NombresProbados(models.Model):
    """
    Cuándo se ha pedido por última vez cada nombre nuevo de un puerto (uno que aún no tiene su fila en «Apps
    encontradas»), en las webs o en los certificados: los nombres de un puerto se turnan, primero los que hace más que
    no se piden, para que todos se prueben aunque sean más de los que caben en cada lectura (escaner/nombres.py). Lo
    escribe el escáner, una fila por puerto y paso; los nombres que dejan de ser de ese puerto se olvidan. No se enseña
    ni se sigue en el historial, y se borra con su puerto.
    """
    puerto = models.ForeignKey('red.PuertoAbierto', models.CASCADE, related_name='+', verbose_name='puerto')
    paso = models.CharField('paso', max_length=12, choices=PasoNombres.choices)
    probados = models.JSONField('probados', default=dict, blank=True,
                                help_text='Cada nombre y cuándo se pidió (milisegundos desde 1970, en UTC).')

    class Meta:
        verbose_name = 'nombres probados'
        verbose_name_plural = 'nombres probados'
        constraints = [models.UniqueConstraint(fields=['puerto', 'paso'], name='nombresprobados_puerto_paso_unico')]

    def __str__(self):
        return f'{self.puerto_id} ({self.paso})'


def _texto_de_la_red(texto):
    """Un texto leído de la red, en la ficha: escapado, como texto."""
    return format_html('<span class="text-break">{}</span>', texto)


def html_certificado(c):
    """El certificado de una web encontrada: su nombre (a su ficha) y cuándo caduca, del color de su estado."""
    if c is None:
        return '—'
    return format_html('<a href="{}">{}</a> <span class="badge bg-{}-lt" title="{}">{}</span>', c.get_absolute_url(), c,
                       c.color_estado(), c.get_estado_display(), f'{c.caducidad:%d/%m/%Y}')


def color_codigo(codigo):
    """El color de un código HTTP: verde lo que responde bien, azul una redirección, amarillo lo que pide entrar o no
    está y rojo un error del servidor."""
    if codigo is None:
        return 'secondary'
    return {2: 'green', 3: 'azure', 4: 'yellow', 5: 'red'}.get(codigo // 100, 'secondary')


def html_codigo(codigo):
    if codigo is None:
        return '—'
    return format_html('<span class="badge bg-{}-lt">{}</span>', color_codigo(codigo), codigo)
