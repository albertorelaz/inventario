"""
La entrada con las cuentas de la red (LDAP o Directorio Activo): sus ajustes de Django, sacados de las variables
INVENTARIO_LDAP_* del .env (docs/guia/ldap.md). Solo se usa con INVENTARIO_LDAP=1; sin ella, lee() da {} y no se
importa python-ldap.

No se llama ldap.py para no confundirlo con el paquete ldap de python-ldap.

Solo vale una conexión cifrada (ldaps://, o ldap:// con StartTLS) y el certificado del servidor se comprueba siempre:
con la CA de INVENTARIO_LDAP_CA o, sin ella, con las del sistema. Si algo está mal, RuntimeError con el nombre de la
variable (nunca con la clave): así no arranca ningún proceso que cargue settings (la web, el descubrimiento, el proceso
de tareas, manage.py), como pasa sin INVENTARIO_SECRET_KEY, y actualizar.sh se para en migrate con el mensaje.

La cuenta de búsqueda (INVENTARIO_LDAP_CUENTA) es de solo lectura, sin permisos de escritura en el directorio
(decisiones del dueño, «Solo lectura hacia los demás equipos»): desde aquí no se puede comprobar, y lo exigen la guía
y env.ejemplo.
"""
import operator
from functools import reduce
from urllib.parse import urlsplit

# la CA de la organización, dentro del contenedor: la carpeta ldap/ de /srv/inventario, montada solo para leer
CA_EN_EL_CONTENEDOR = '/etc/inventario/ldap/ca.pem'
# sin INVENTARIO_LDAP_CA, las CA del sistema (ca-certificates de la imagen)
CA_DEL_SISTEMA = '/etc/ssl/certs/ca-certificates.crt'

# INVENTARIO_LDAP_TIPO_GRUPOS (sin mirar mayúsculas): la clase de django-auth-ldap, el objectClass de los grupos y el
# atributo con el usuario del filtro por defecto. Los tipos que la admiten siguen los grupos anidados
TIPOS = {
    'active-directory': ('NestedActiveDirectoryGroupType', 'group', 'sAMAccountName'),
    'groupofnames': ('NestedGroupOfNamesType', 'groupOfNames', 'uid'),
    'groupofuniquenames': ('NestedGroupOfUniqueNamesType', 'groupOfUniqueNames', 'uid'),
    'posixgroup': ('PosixGroupType', 'posixGroup', 'uid'),
}
NOMBRES_DE_TIPOS = 'active-directory, groupOfNames, groupOfUniqueNames o posixGroup'


def _error(texto):
    return RuntimeError(f'INVENTARIO_LDAP=1: {texto} (docs/guia/ldap.md)')


def _dn(ldap, variable, texto):
    """Un DN escrito a mano, como lo devuelve el servidor (sin espacios entre sus partes), para poder compararlo."""
    try:
        return ldap.dn.dn2str(ldap.dn.str2dn(texto))
    except ldap.DECODING_ERROR:
        raise _error(f'{variable}: «{texto}» no es un DN (por ejemplo, ou=Personas,dc=example,dc=org)') from None


def _servidores(entorno):
    texto = entorno.get('INVENTARIO_LDAP_SERVIDOR', '').strip()
    if not texto:
        raise _error('falta INVENTARIO_LDAP_SERVIDOR (por ejemplo, ldaps://dc1.example.org)')
    direcciones = texto.split()
    esquemas = set()
    for direccion in direcciones:
        partes = urlsplit(direccion)
        if partes.scheme.lower() not in ('ldaps', 'ldap'):
            raise _error(f'INVENTARIO_LDAP_SERVIDOR: «{direccion}» no empieza por ldaps:// ni por ldap://')
        if not partes.hostname:
            raise _error(f'INVENTARIO_LDAP_SERVIDOR: «{direccion}» no dice el servidor')
        esquemas.add(partes.scheme.lower())
    if len(esquemas) > 1:
        raise _error('INVENTARIO_LDAP_SERVIDOR: las direcciones tienen que ser todas ldaps:// o todas ldap://')
    starttls = entorno.get('INVENTARIO_LDAP_STARTTLS', '').strip() == '1'
    if esquemas == {'ldap'} and not starttls:
        raise _error('INVENTARIO_LDAP_SERVIDOR es ldap:// sin INVENTARIO_LDAP_STARTTLS=1: las contraseñas viajarían '
                     'sin cifrar. Usa ldaps:// o pon INVENTARIO_LDAP_STARTTLS=1')
    if esquemas == {'ldaps'} and starttls:
        raise _error('INVENTARIO_LDAP_STARTTLS=1 es para ldap://; con ldaps:// la conexión ya va cifrada: quítala')
    return ' '.join(direcciones), starttls


def _ca(entorno):
    propia = entorno.get('INVENTARIO_LDAP_CA', '').strip()
    ruta = propia or CA_DEL_SISTEMA
    try:
        with open(ruta, 'rb') as fichero:
            pem = b'-----BEGIN CERTIFICATE-----' in fichero.read()
    except OSError:
        if propia:
            raise _error(f'INVENTARIO_LDAP_CA: no se puede leer {ruta}. El certificado de la CA (en PEM) va en la '
                         f'carpeta ldap/ de /srv/inventario, con permisos 644, y dentro del contenedor es '
                         f'{CA_EN_EL_CONTENEDOR}') from None
        raise _error(f'INVENTARIO_LDAP_CA está vacía y no se pueden leer las CA del sistema ({ruta}). Pon en '
                     f'INVENTARIO_LDAP_CA la CA que firma el certificado del servidor LDAP') from None
    if not pem:
        raise _error(f'INVENTARIO_LDAP_CA: {ruta} no es un certificado en PEM (empieza por -----BEGIN CERTIFICATE-----)')
    return ruta


def _cuenta(entorno):
    cuenta = entorno.get('INVENTARIO_LDAP_CUENTA', '').strip()
    clave = entorno.get('INVENTARIO_LDAP_CLAVE', '').strip()
    if cuenta and not clave:
        raise _error('INVENTARIO_LDAP_CUENTA sin INVENTARIO_LDAP_CLAVE: van las dos (la cuenta de búsqueda, de solo '
                     'lectura) o ninguna (búsqueda anónima)')
    if clave and not cuenta:
        raise _error('INVENTARIO_LDAP_CLAVE sin INVENTARIO_LDAP_CUENTA: van las dos (la cuenta de búsqueda, de solo '
                     'lectura) o ninguna (búsqueda anónima)')
    return cuenta, clave


def _grupos(ldap, entorno):
    """INVENTARIO_LDAP_GRUPOS, «Grupo del inventario: DN | Otro grupo: DN» → {nombre: (DN, ...)}. El nombre llega hasta
    los primeros «:», y un grupo puede repetirse con otro DN (sin mirar mayúsculas: vale el nombre como se escribió la
    primera vez)."""
    texto = entorno.get('INVENTARIO_LDAP_GRUPOS', '').strip()
    grupos, nombres = {}, {}
    for entrada in (e.strip() for e in texto.split('|')):
        if not entrada:
            continue
        nombre, dos_puntos, dn = (x.strip() for x in entrada.partition(':'))
        if not dos_puntos or not nombre or not dn:
            raise _error(f'INVENTARIO_LDAP_GRUPOS: «{entrada}» no es «Grupo del inventario: DN del grupo de la red»')
        nombre = nombres.setdefault(nombre.lower(), nombre)
        dn = _dn(ldap, 'INVENTARIO_LDAP_GRUPOS', dn)
        if dn not in grupos.setdefault(nombre, ()):
            grupos[nombre] += (dn,)
    if not grupos:
        raise _error('falta INVENTARIO_LDAP_GRUPOS: qué grupos de la red dan los grupos del inventario (por ejemplo, '
                     '«Uso diario: cn=inventario-uso,ou=Grupos,dc=example,dc=org»). Solo entra quien está en alguno')
    return grupos


def lee(entorno):
    """Los ajustes de Django de la entrada con LDAP sacados de las variables INVENTARIO_LDAP_* de `entorno` (un dict
    como os.environ), más INVENTARIO_LDAP_GRUPOS; {} si INVENTARIO_LDAP no es «1»."""
    if entorno.get('INVENTARIO_LDAP', '').strip() != '1':
        return {}
    import ldap
    from django_auth_ldap import config

    servidores, starttls = _servidores(entorno)
    ca = _ca(entorno)
    cuenta, clave = _cuenta(entorno)

    base = entorno.get('INVENTARIO_LDAP_BASE', '').strip()
    if not base:
        raise _error('falta INVENTARIO_LDAP_BASE: dónde se buscan las personas (por ejemplo, dc=example,dc=org)')
    base = _dn(ldap, 'INVENTARIO_LDAP_BASE', base)
    base_grupos = entorno.get('INVENTARIO_LDAP_BASE_GRUPOS', '').strip()
    base_grupos = _dn(ldap, 'INVENTARIO_LDAP_BASE_GRUPOS', base_grupos) if base_grupos else base

    tipo = entorno.get('INVENTARIO_LDAP_TIPO_GRUPOS', '').strip() or 'active-directory'
    if tipo.lower() not in TIPOS:
        raise _error(f'INVENTARIO_LDAP_TIPO_GRUPOS: «{tipo}» no es ninguno de estos: {NOMBRES_DE_TIPOS}')
    clase, clase_de_los_grupos, atributo = TIPOS[tipo.lower()]

    filtro = entorno.get('INVENTARIO_LDAP_FILTRO', '').strip() or f'({atributo}=%(user)s)'
    if '%(user)s' not in filtro:
        raise _error('INVENTARIO_LDAP_FILTRO tiene que llevar %(user)s, que es el usuario que se escribe al entrar '
                     '(por ejemplo, (sAMAccountName=%(user)s))')
    try:
        filtro % {'user': 'prueba'}
    except (KeyError, TypeError, ValueError):
        raise _error('INVENTARIO_LDAP_FILTRO: un «%» que no es el de %(user)s se escribe «%%»') from None

    grupos = _grupos(ldap, entorno)
    dns = [dn for los_de_uno in grupos.values() for dn in los_de_uno]

    # Lo que NO se pone (AUTH_LDAP_FIND_GROUP_PERMS, AUTHORIZE_ALL_USERS, MIRROR_GROUPS, MIRROR_GROUPS_EXCEPT ni
    # USER_FLAGS_BY_GROUP), a propósito:
    # - Con sus valores por defecto, has_perm no consulta el directorio (django_auth_ldap/backend.py de la 5.4.0:
    #   LDAPBackend.get_group_permissions, sin ldap_user y sin AUTHORIZE_ALL_USERS, da un conjunto vacío, y
    #   _LDAPUser.get_group_permissions solo busca con FIND_GROUP_PERMS). Así los permisos salen solo de ModelBackend
    #   y de los grupos del inventario, y un proceso que no es la web (el descubrimiento, o el de tareas, que mira los
    #   permisos de quien lanzó una importación) nunca habla con el servidor LDAP.
    # - Los grupos del inventario los pone sincroniza_grupos (nucleo/entrada_ldap.py), solo los de
    #   INVENTARIO_LDAP_GRUPOS, y LDAP no toca «Es staff» ni «Es superusuario».
    return {
        'AUTH_LDAP_SERVER_URI': servidores,
        'AUTH_LDAP_START_TLS': starttls,
        'AUTH_LDAP_BIND_DN': cuenta,
        'AUTH_LDAP_BIND_PASSWORD': clave,
        'AUTH_LDAP_USER_SEARCH': config.LDAPSearch(base, ldap.SCOPE_SUBTREE, filtro),
        'AUTH_LDAP_GROUP_SEARCH': config.LDAPSearch(base_grupos, ldap.SCOPE_SUBTREE,
                                                    f'(objectClass={clase_de_los_grupos})'),
        'AUTH_LDAP_GROUP_TYPE': getattr(config, clase)(),
        # solo entra quien está en alguno de los grupos de la red de la lista
        'AUTH_LDAP_REQUIRE_GROUP': reduce(operator.or_, (config.LDAPGroupQuery(dn) for dn in dns)),
        # en cada entrada, el nombre, los apellidos y el correo de la cuenta (no los de su persona)
        'AUTH_LDAP_USER_ATTR_MAP': {'first_name': 'givenName', 'last_name': 'sn', 'email': 'mail'},
        'AUTH_LDAP_ALWAYS_UPDATE_USER': True,
        'AUTH_LDAP_CACHE_TIMEOUT': 0,
        # en este orden: OPT_X_TLS_NEWCTX, la última, hace que las de TLS valgan para esta conexión
        'AUTH_LDAP_CONNECTION_OPTIONS': {
            ldap.OPT_REFERRALS: 0,
            ldap.OPT_NETWORK_TIMEOUT: 5,
            ldap.OPT_TIMEOUT: 10,
            ldap.OPT_X_TLS_REQUIRE_CERT: ldap.OPT_X_TLS_DEMAND,
            ldap.OPT_X_TLS_CACERTFILE: ca,
            ldap.OPT_X_TLS_NEWCTX: 0,
        },
        'INVENTARIO_LDAP_GRUPOS': grupos,
    }
