"""
Entrar con las cuentas del dominio (un Directorio Activo o un OpenLDAP; docs/guia/ldap.md): lo que se comprueba de lo
que se escribe en Ajustes → Dominio (nucleo.Dominio), los ajustes de django-auth-ldap que salen de ahí (los usa
nucleo/entrada_ldap.py), «Probar conexión» y el permiso de las cuentas del dominio.

- Solo vale una conexión cifrada: ldaps://, o ldap:// con StartTLS (siempre: un ldap:// sin cifrar no se puede poner).
  El certificado del servidor se comprueba siempre, con TLS 1.2 o más y con la CA que se pega en Ajustes o, sin ella,
  con las del sistema (las de ca-certificates de la imagen).
- La cuenta de búsqueda es de solo lectura, sin permisos para cambiar nada en el directorio (decisiones del dueño,
  «Solo lectura hacia los demás equipos»): desde aquí no se puede comprobar, y lo piden la página y la guía.
- El inventario solo lee el directorio: busca y entra (nucleo/tests_ldap.SoloLectura).
- Quien entra por primera vez tiene «Solo lectura»; «Uso diario» (el permiso de edición) se lo da la administración
  con da_permiso(), y el dominio no se lo quita.
"""
import hashlib
import ipaddress
import os
import re
import tempfile
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError

from .acceso import solo_local
from .models import TipoDirectorio

# sin CA en Ajustes, las del sistema (ca-certificates de la imagen)
CA_DEL_SISTEMA = '/etc/ssl/certs/ca-certificates.crt'
CA_MAXIMA = 64 * 1024               # el texto de la CA (una CA y sus intermedias caben de sobra)
ESPERA_RED = 5                      # segundos para conectar con cada servidor
ESPERA = 10                         # segundos de cada operación
# «Probar conexión» los prueba uno a uno: con 4 que no respondan, la página no llega a cortarse (60 segundos)
MAXIMO_SERVIDORES = 4
# lo que se copia del directorio a la cuenta en cada entrada (no a su persona)
ATRIBUTOS = {'first_name': 'givenName', 'last_name': 'sn', 'email': 'mail'}
FILTROS = {TipoDirectorio.DIRECTORIO_ACTIVO: '(sAMAccountName=%(user)s)', TipoDirectorio.OPENLDAP: '(uid=%(user)s)'}
# los grupos de permisos (manage.py prepara_grupos): el de quien entra por primera vez y el de edición
SOLO_LECTURA = 'Solo lectura'
EDICION = 'Uso diario'


# ---------------------------------------------------------------------------------------------- lo que se escribe

def servidores(texto):
    """Lo que se escribe en «Servidores» → ([direcciones], starttls). Un nombre sin ldaps:// ni ldap:// es ldaps://, y
    ldap:// va siempre con StartTLS. ValidationError si algo no vale."""
    direcciones = []
    for parte in (texto or '').split():
        if '://' not in parte:
            parte = f'ldaps://{parte}'
        try:
            trozos = urlsplit(parte)
            puerto = trozos.port
        except ValueError:
            raise ValidationError(f'«{parte}» no es un servidor, o su puerto no es un número de 1 a 65535.') from None
        esquema = trozos.scheme.lower()
        if esquema not in ('ldaps', 'ldap'):
            raise ValidationError(f'«{parte}» no empieza por ldaps:// ni por ldap://.')
        if puerto == 0 or trozos.netloc.endswith(':'):
            raise ValidationError(f'«{parte}»: el puerto tiene que ser un número de 1 a 65535.')
        if (not _nombre_valido(trozos.hostname) or trozos.path not in ('', '/') or trozos.query or trozos.fragment
                or '@' in trozos.netloc):
            raise ValidationError(f'«{parte}» no es un servidor (por ejemplo, ldaps://dc1.example.org).')
        direccion = f'{esquema}://{trozos.netloc.lower()}'
        if direccion not in direcciones:
            direcciones.append(direccion)
    if len({d.partition(':')[0] for d in direcciones}) > 1:
        raise ValidationError('Tienen que ser todos ldaps:// o todos ldap:// (con StartTLS).')
    if len(direcciones) > MAXIMO_SERVIDORES:
        raise ValidationError(f'Como mucho {MAXIMO_SERVIDORES} servidores.')
    return direcciones, bool(direcciones) and direcciones[0].startswith('ldap://')


def _nombre_valido(nombre):
    """Un nombre de servidor (letras, números, puntos y guiones) o una IP."""
    if not nombre:
        return False
    try:
        ipaddress.ip_address(nombre)
    except ValueError:
        return re.fullmatch(r'[a-z0-9](?:[a-z0-9._-]*[a-z0-9])?', nombre) is not None
    return True


def dn(texto):
    """Un DN escrito a mano, como lo devuelve el servidor (sin espacios entre sus partes). ValidationError si no es un
    DN."""
    import ldap
    texto = (texto or '').strip()
    try:
        partes = ldap.dn.str2dn(texto)
    except ldap.DECODING_ERROR:
        partes = None
    if not partes:
        raise ValidationError(f'«{texto}» no es un DN (por ejemplo, dc=example,dc=org).')
    return ldap.dn.dn2str(partes)


def certificados(pem):
    """Los certificados de un texto en PEM: [(a quién es, hasta cuándo vale)]. ValidationError si no es un certificado
    en PEM o si lleva una clave privada."""
    from cryptography import x509
    texto = (pem or '').strip()
    if 'PRIVATE KEY' in texto:
        raise ValidationError('Eso lleva una clave privada: pega solo el certificado de la CA. La clave privada no se '
                              'le da a nadie.')
    if '-----BEGIN CERTIFICATE-----' not in texto:
        raise ValidationError('No es un certificado en PEM: empieza por -----BEGIN CERTIFICATE-----.')
    try:
        lista = x509.load_pem_x509_certificates(texto.encode('ascii'))
    except (ValueError, UnicodeError):
        raise ValidationError('No es un certificado en PEM que se pueda leer: cópialo entero, desde -----BEGIN '
                              'CERTIFICATE----- hasta -----END CERTIFICATE-----.') from None
    return [(c.subject.rfc4514_string(), c.not_valid_after_utc) for c in lista]


def comprueba_filtro(texto):
    """Un filtro de búsqueda de personas: entre paréntesis y con %(user)s. ValidationError si no vale."""
    if not (texto.startswith('(') and texto.endswith(')')):
        raise ValidationError('Un filtro va entre paréntesis: (uid=%(user)s).')
    if '%(user)s' not in texto:
        raise ValidationError('Tiene que llevar %(user)s, que es el usuario que se escribe al entrar.')
    try:
        texto % {'user': 'prueba'}
    except (KeyError, TypeError, ValueError):
        raise ValidationError('Un «%» que no es el de %(user)s se escribe «%%».') from None


def filtro(dominio):
    """El filtro con el que se busca a cada persona: el escrito o, vacío, el de su tipo de directorio."""
    return dominio.filtro or FILTROS.get(dominio.tipo, FILTROS[TipoDirectorio.OPENLDAP])


# ---------------------------------------------------------------------------------------------- la conexión

def ruta_ca(pem):
    """El fichero de la CA para python-ldap, que solo la lee de un fichero: con la de Ajustes, uno de la carpeta
    temporal con su huella en el nombre (si ya está, ese); sin ella, las CA del sistema."""
    pem = (pem or '').strip()
    if not pem:
        return CA_DEL_SISTEMA
    carpeta = os.path.join(tempfile.gettempdir(), 'inventario-ldap')
    os.makedirs(carpeta, mode=0o700, exist_ok=True)
    ruta = os.path.join(carpeta, f'ca-{hashlib.sha256(pem.encode()).hexdigest()[:32]}.pem')
    if not os.path.exists(ruta):
        descriptor, temporal = tempfile.mkstemp(dir=carpeta, suffix='.pem')
        with os.fdopen(descriptor, 'w', encoding='ascii') as fichero:
            fichero.write(pem + '\n')
        os.replace(temporal, ruta)        # de golpe: otro proceso nunca lee uno a medias
    return ruta


def opciones(dominio):
    """Las opciones de cada conexión con el directorio. En este orden: OPT_X_TLS_NEWCTX, la última, hace que las de
    TLS valgan para esta conexión."""
    import ldap
    return {
        ldap.OPT_PROTOCOL_VERSION: ldap.VERSION3,
        ldap.OPT_REFERRALS: 0,
        ldap.OPT_NETWORK_TIMEOUT: ESPERA_RED,
        ldap.OPT_TIMEOUT: ESPERA,
        ldap.OPT_X_TLS_REQUIRE_CERT: ldap.OPT_X_TLS_DEMAND,
        ldap.OPT_X_TLS_PROTOCOL_MIN: ldap.OPT_X_TLS_PROTOCOL_TLS1_2,
        ldap.OPT_X_TLS_CACERTFILE: ruta_ca(dominio.ca),
        ldap.OPT_X_TLS_NEWCTX: 0,
    }


def ajustes_ldap(dominio, clave):
    """Los ajustes de django-auth-ldap (sin el AUTH_LDAP_ de delante) de esta configuración, con la contraseña de la
    cuenta de búsqueda en claro. ValidationError si los servidores no valen.

    Lo que NO se pone, a propósito: los grupos y los permisos del directorio (GROUP_TYPE, GROUP_SEARCH, REQUIRE_GROUP,
    FIND_GROUP_PERMS, AUTHORIZE_ALL_USERS, MIRROR_GROUPS y USER_FLAGS_BY_GROUP). Los permisos salen solo de los grupos
    del inventario: los pone la administración, LDAP no toca «Es staff» ni «Es superusuario», y has_perm nunca habla
    con el directorio (nucleo/entrada_ldap.py)."""
    import ldap
    from django_auth_ldap.config import LDAPSearch
    direcciones, starttls = servidores(dominio.servidores)
    return {
        'SERVER_URI': ' '.join(direcciones),
        'START_TLS': starttls,
        'BIND_DN': dominio.cuenta,
        'BIND_PASSWORD': clave if dominio.cuenta else '',
        'USER_SEARCH': LDAPSearch(dominio.base, ldap.SCOPE_SUBTREE, filtro(dominio)),
        'USER_ATTR_MAP': dict(ATRIBUTOS),
        'ALWAYS_UPDATE_USER': True,
        'CACHE_TIMEOUT': 0,
        'CONNECTION_OPTIONS': opciones(dominio),
    }


def sin_clave_de_cifrado():
    """Por qué no se puede guardar ni leer ahora la contraseña de la cuenta de búsqueda ('' si se puede): se guarda
    cifrada con la clave del servidor (descubrimiento/cifrado.py), y falta o es muy corta."""
    from descubrimiento import cifrado
    if not cifrado.problema():
        return ''
    return (f'La clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO, en el .env) falta o tiene menos de '
            f'{cifrado.MINIMO} caracteres: sin ella no se puede guardar la contraseña de la cuenta de búsqueda, porque '
            f'se guarda cifrada con ella. La pone actualizar.sh si falta: quien administra el servidor tiene que '
            f'ejecutarlo.')


def activo():
    """Si se entra con las cuentas del dominio (sin crear la fila si falta)."""
    from .models import Dominio
    return Dominio.objects.filter(pk=1, activo=True).exists()


# ---------------------------------------------------------------------------------------------- los permisos

def cuentas_del_dominio():
    """Las cuentas que entran con el dominio: sin contraseña del inventario y sin ser superusuario (nunca entran con
    LDAP las que tienen contraseña del inventario ni los superusuarios: nucleo.acceso.solo_local)."""
    return (get_user_model().objects.filter(is_superuser=False, password__startswith=UNUSABLE_PASSWORD_PREFIX)
            .prefetch_related('groups').order_by('username'))


def permiso(cuenta):
    """El permiso de una cuenta, en palabras: «Edición» (en «Uso diario»), «Solo lectura» o «Sin permisos»."""
    nombres = {g.name for g in cuenta.groups.all()}
    if EDICION in nombres:
        return 'Edición'
    if SOLO_LECTURA in nombres:
        return 'Solo lectura'
    return 'Sin permisos'


def da_permiso(cuenta, edicion):
    """Con edición, la cuenta pasa a «Uso diario» (y sale de «Solo lectura»); sin ella, a «Solo lectura» (y sale de
    «Uso diario»). Sus demás grupos no se tocan. LookupError si falta uno de los dos (los crea manage.py
    prepara_grupos)."""
    grupos = {g.name: g for g in Group.objects.filter(name__in=(EDICION, SOLO_LECTURA))}
    falta = [n for n in (EDICION, SOLO_LECTURA) if n not in grupos]
    if falta:
        raise LookupError(f'falta el grupo «{falta[0]}»: lo crea manage.py prepara_grupos, en cada actualización')
    poner, quitar = (EDICION, SOLO_LECTURA) if edicion else (SOLO_LECTURA, EDICION)
    cuenta.groups.add(grupos[poner])
    cuenta.groups.remove(grupos[quitar])


def da_solo_lectura(cuenta):
    """Lo que tiene una cuenta nueva del dominio: «Solo lectura». False si ese grupo no existe."""
    grupo = Group.objects.filter(name=SOLO_LECTURA).first()
    if grupo is None:
        return False
    cuenta.groups.add(grupo)
    return True


# ---------------------------------------------------------------------------------------------- Probar conexión

@dataclass
class Paso:
    texto: str
    estado: str = 'bien'            # bien, mal o dato


@dataclass
class Prueba:
    pasos: list = field(default_factory=list)

    def anota(self, texto, estado='bien'):
        self.pasos.append(Paso(texto, estado))

    @property
    def bien(self):
        return bool(self.pasos) and all(p.estado != 'mal' for p in self.pasos)


# qué revisar según el error del servidor (el nombre del error de python-ldap)
_SIN_PERMISO = 'el servidor no deja buscar así: revisa la cuenta de búsqueda y que pueda leer las personas'
QUE_REVISAR = {
    'SERVER_DOWN': 'No se puede conectar o el certificado no vale: revisa el nombre del servidor, que el cortafuegos '
                   'deje salir hacia él (puerto 636, o 389 con ldap://) y el certificado de la CA',
    'CONNECT_ERROR': 'No se ha podido cifrar la conexión: revisa el certificado de la CA (el que firma el del '
                     'servidor) y que el nombre del servidor sea el de su certificado',
    'TIMEOUT': 'El servidor no ha contestado a tiempo',
    'INVALID_CREDENTIALS': 'La cuenta de búsqueda no entra: revisa la cuenta y su contraseña',
    'INAPPROPRIATE_AUTH': f'La cuenta de búsqueda no entra: {_SIN_PERMISO}',
    'INSUFFICIENT_ACCESS': _SIN_PERMISO.capitalize(),
    'STRONG_AUTH_REQUIRED': _SIN_PERMISO.capitalize(),
    'CONFIDENTIALITY_REQUIRED': _SIN_PERMISO.capitalize(),
    'UNWILLING_TO_PERFORM': _SIN_PERMISO.capitalize(),
    'FILTER_ERROR': 'El filtro de búsqueda no es un filtro de LDAP válido',
}


def explica(error, clave=''):
    """El error del servidor: su tipo, lo que dice y qué revisar; nunca la contraseña de la cuenta de búsqueda."""
    datos = error.args[0] if error.args and isinstance(error.args[0], dict) else {}
    detalle = '; '.join(str(datos[c]) for c in ('desc', 'info') if datos.get(c))
    tipo = type(error).__name__
    texto = f'{tipo}' + (f' ({detalle})' if detalle else '') + '.'
    if tipo in QUE_REVISAR:
        texto += f' {QUE_REVISAR[tipo]}.'
    return texto.replace(clave, '…') if clave else texto


def _cifrado(conexion):
    import ldap
    try:
        return f' ({conexion.get_option(ldap.OPT_X_TLS_VERSION)}, {conexion.get_option(ldap.OPT_X_TLS_CIPHER)})'
    except (ValueError, ldap.LDAPError):
        return ''


def _conecta(dominio, direccion, starttls):
    """Una conexión cifrada con un servidor, con su certificado comprobado, sin entrar todavía. LDAPError si no se
    puede."""
    import ldap
    conexion = ldap.initialize(direccion, bytes_mode=False)
    for opcion, valor in opciones(dominio).items():
        conexion.set_option(opcion, valor)
    if starttls:
        conexion.start_tls_s()
    else:       # ldaps://: conecta y cifra con la primera pregunta, la de la raíz del directorio
        conexion.search_s('', ldap.SCOPE_BASE, '(objectClass=*)', ['1.1'])
    return conexion


def _cierra(conexion):
    import ldap
    try:
        conexion.unbind_s()
    except ldap.LDAPError:
        pass


def prueba(dominio, clave, usuario=''):
    """«Probar conexión» con la configuración de `dominio` (guardada o no) y la contraseña de la cuenta de búsqueda en
    claro: cada servidor (si conecta, con qué cifrado, si su certificado vale y si entra la cuenta de búsqueda), si
    existe la base y si encuentra personas con el filtro; con un usuario, si está en el directorio y qué pasaría al
    entrar. Solo lee: busca y entra con la cuenta de búsqueda. No pide la contraseña de nadie ni crea cuentas."""
    import ldap
    resultado = Prueba()
    direcciones, starttls = servidores(dominio.servidores)
    if not direcciones:
        resultado.anota('Faltan los servidores.', 'mal')
        return resultado
    como = 'StartTLS' if starttls else 'LDAPS'
    abiertas, buena = [], None
    try:
        for direccion in direcciones:
            try:
                conexion = _conecta(dominio, direccion, starttls)
            except ldap.LDAPError as error:
                resultado.anota(f'{direccion}: {explica(error, clave)}', 'mal')
                continue
            abiertas.append(conexion)
            texto = f'{direccion}: conecta con {como}{_cifrado(conexion)} y su certificado vale'
            try:
                conexion.simple_bind_s(dominio.cuenta, clave if dominio.cuenta else '')
            except ldap.LDAPError as error:
                resultado.anota(f'{texto}, pero {explica(error, clave)}', 'mal')
                continue
            entra = ('la cuenta de búsqueda entra' if dominio.cuenta else
                     'sin cuenta de búsqueda (se busca sin entrar)')
            resultado.anota(f'{texto}; {entra}.')
            buena = buena or conexion
        if buena is not None:
            _busca(buena, dominio, usuario, resultado, clave)
    finally:
        for conexion in abiertas:
            _cierra(conexion)
    return resultado


def _busca(conexion, dominio, usuario, resultado, clave):
    import ldap
    from ldap.filter import escape_filter_chars
    try:
        conexion.search_s(dominio.base, ldap.SCOPE_BASE, '(objectClass=*)', ['1.1'])
    except ldap.NO_SUCH_OBJECT:
        resultado.anota(f'«{dominio.base}», donde se buscan las personas, no existe en el directorio (o la cuenta de '
                        f'búsqueda no la ve).', 'mal')
        return
    except ldap.LDAPError as error:
        resultado.anota(f'No se puede leer «{dominio.base}»: {explica(error, clave)}', 'mal')
        return
    todas = filtro(dominio) % {'user': '*'}
    try:
        hay = [e for e in conexion.search_ext_s(dominio.base, ldap.SCOPE_SUBTREE, todas, ['1.1'], sizelimit=2)
               if e[0]]
    except ldap.SIZELIMIT_EXCEEDED:
        hay = True
    except ldap.LDAPError as error:
        resultado.anota(f'No se puede buscar con el filtro {todas}: {explica(error, clave)}', 'mal')
        return
    if hay:
        resultado.anota(f'Encuentra personas con el filtro {filtro(dominio)} debajo de «{dominio.base}».')
    else:
        resultado.anota(f'No encuentra a nadie con el filtro {filtro(dominio)} debajo de «{dominio.base}».', 'mal')
    usuario = (usuario or '').strip()
    if not usuario:
        return
    busqueda = filtro(dominio) % {'user': escape_filter_chars(usuario)}
    try:
        entradas = [e for e in conexion.search_s(dominio.base, ldap.SCOPE_SUBTREE, busqueda, list(ATRIBUTOS.values()))
                    if e[0]]
    except ldap.LDAPError as error:
        resultado.anota(f'No se puede buscar a «{usuario}»: {explica(error, clave)}', 'mal')
        return
    if not entradas:
        resultado.anota(f'«{usuario}» no está en el directorio con el filtro {busqueda} debajo de «{dominio.base}»: no '
                        f'podría entrar.', 'mal')
        return
    if len(entradas) > 1:
        resultado.anota(f'Con «{usuario}» salen {len(entradas)} entradas: el filtro tiene que dar una sola, y así no '
                        f'podría entrar.', 'mal')
        return
    persona, atributos = entradas[0]

    def valor(atributo):
        valores = atributos.get(atributo) or [b'']
        return valores[0].decode('utf-8', 'replace') if isinstance(valores[0], bytes) else str(valores[0])

    nombre = ' '.join(v for v in (valor('givenName'), valor('sn')) if v)
    resultado.anota(f'«{usuario}» está en el directorio: {persona}. Nombre: {nombre or "(sin nombre)"}; correo: '
                    f'{valor("mail") or "(sin correo)"}.', 'dato')
    resultado.anota(*_su_cuenta(usuario))


def _su_cuenta(usuario):
    """(texto, estado) de lo que pasaría con su cuenta del inventario al entrar con el dominio."""
    cuentas = list(get_user_model().objects.filter(username__iexact=usuario).prefetch_related('groups'))
    if any(solo_local(c) for c in cuentas):
        return ('Hay una cuenta local con ese usuario (con contraseña del inventario, o superusuario): entra con la '
                'contraseña del inventario, nunca con la del dominio.', 'mal')
    if len(cuentas) > 1:
        return 'Hay varias cuentas con ese usuario que solo cambian en mayúsculas: no podría entrar.', 'mal'
    if cuentas and not cuentas[0].is_active:
        return 'Su cuenta del inventario está desactivada: no podría entrar.', 'mal'
    if cuentas:
        return (f'Puede entrar con su contraseña del dominio. Su cuenta del inventario tiene: {permiso(cuentas[0])}.',
                'bien')
    return ('Puede entrar con su contraseña del dominio. Todavía no tiene cuenta en el inventario: se creará la '
            'primera vez que entre, en «Solo lectura».', 'bien')
