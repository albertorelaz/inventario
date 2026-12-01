"""
Ayudas para las pruebas de la entrada con LDAP (no es un módulo de pruebas): un directorio de pruebas de verdad, un
slapd en 127.0.0.1 con StartTLS y LDAPS, con datos inventados (dc=example,dc=org).

- Directorio: el slapd (slapdtest, que viene con python-ldap). Se arranca con start() y se para con stop(). Los
  certificados son los de prueba que trae slapdtest (su CA es directorio.cafile): ninguna clave en el repositorio.
- hay_slapd(): para skipUnless; en el PC hacen falta los paquetes slapd y ldap-utils (docs/contribuir.md).
- entorno(directorio, **cambios): las variables INVENTARIO_LDAP_* de un .env que entra en ese directorio con StartTLS.
- con_ldap(entorno): override_settings con LDAP activo y los ajustes que da config.ajustes_ldap.lee(entorno).

Las contraseñas de las personas del directorio son de prueba, obvias y de poca entropía (CLAVES).
"""
import os
import shutil
import tempfile

from django.test import override_settings

try:
    from slapdtest import SlapdObject
except ImportError:            # sin python-ldap: hay_slapd() da False y Directorio no se usa
    SlapdObject = object

MODELO = 'accesos.backend.ConBloqueo'        # ModelBackend, sin probar la clave de quien está bloqueado
ENTRADA = 'nucleo.entrada_ldap.EntradaLDAP'

SUFIJO = 'dc=example,dc=org'
PERSONAS = f'ou=Personas,{SUFIJO}'
GRUPOS = f'ou=Grupos,{SUFIJO}'
CUENTAS = f'ou=Cuentas,{SUFIJO}'
LECTOR = f'cn=lector,{CUENTAS}'
USO = f'cn=inventario-uso,{GRUPOS}'
LECTURA = f'cn=inventario-lectura,{GRUPOS}'
SOPORTE = f'cn=equipo-soporte,{GRUPOS}'
POSIX = f'cn=inventario-posix,{GRUPOS}'

CLAVES = {
    'lector': 'prueba-lector',
    'ana.gil': 'prueba-ana',
    'luis.ortega': 'prueba-luis',
    'eva.sanz': 'prueba-eva',
    'marta.ruiz': 'prueba-marta',
    'admin': 'prueba-admin-red',
    'jefa': 'prueba-jefa',
}
PERSONAS_DEL_DIRECTORIO = (
    ('ana.gil', 'Ana', 'Gil'),
    ('luis.ortega', 'Luis', 'Ortega'),
    ('eva.sanz', 'Eva', 'Sanz'),
    ('marta.ruiz', 'Marta', 'Ruiz'),
    ('admin', 'Admin', 'Directorio'),
    ('jefa', 'Julia', 'Jefa'),
)


def _ldif():
    entradas = [
        f'dn: {SUFIJO}\nobjectClass: dcObject\nobjectClass: organization\no: Ejemplo\ndc: example',
        f'dn: {PERSONAS}\nobjectClass: organizationalUnit\nou: Personas',
        f'dn: {GRUPOS}\nobjectClass: organizationalUnit\nou: Grupos',
        f'dn: {CUENTAS}\nobjectClass: organizationalUnit\nou: Cuentas',
        # la cuenta de búsqueda: puede leer (lo que deja slapd sin reglas de acceso) y no escribir (solo la raíz)
        f'dn: {LECTOR}\nobjectClass: organizationalRole\nobjectClass: simpleSecurityObject\ncn: lector\n'
        f'userPassword: {CLAVES["lector"]}',
    ]
    for uid, nombre, apellidos in PERSONAS_DEL_DIRECTORIO:
        entradas.append(f'dn: uid={uid},{PERSONAS}\nobjectClass: inetOrgPerson\nuid: {uid}\ncn: {nombre} {apellidos}\n'
                        f'givenName: {nombre}\nsn: {apellidos}\nmail: {uid}@example.org\nuserPassword: {CLAVES[uid]}')
    persona = f'uid={{}},{PERSONAS}'.format
    entradas += [
        # Uso diario: el equipo de soporte (un grupo dentro del grupo) y algunas personas sueltas
        f'dn: {SOPORTE}\nobjectClass: groupOfNames\ncn: equipo-soporte\nmember: {persona("ana.gil")}',
        f'dn: {USO}\nobjectClass: groupOfNames\ncn: inventario-uso\nmember: {SOPORTE}\n'
        f'member: {persona("marta.ruiz")}\nmember: {persona("admin")}\nmember: {persona("jefa")}',
        f'dn: {LECTURA}\nobjectClass: groupOfNames\ncn: inventario-lectura\nmember: {persona("luis.ortega")}',
        # un grupo que no da ningún grupo del inventario
        f'dn: cn=contabilidad,{GRUPOS}\nobjectClass: groupOfNames\ncn: contabilidad\nmember: {persona("eva.sanz")}',
        f'dn: {POSIX}\nobjectClass: posixGroup\ncn: inventario-posix\ngidNumber: 5000\nmemberUid: luis.ortega',
    ]
    return '\n\n'.join(entradas) + '\n'


def hay_slapd():
    """Si se puede arrancar un Directorio: python-ldap con slapdtest, slapd y las herramientas de ldap-utils, y los
    esquemas de OpenLDAP."""
    camino = os.pathsep.join([os.environ.get('PATH', os.defpath), '/usr/local/sbin', '/usr/sbin', '/sbin'])
    if not all(shutil.which(programa, path=camino)
               for programa in ('slapd', 'ldapadd', 'ldapmodify', 'ldapwhoami', 'slapadd')):
        return False
    return os.path.isdir('/etc/ldap/schema') and SlapdObject is not object


class Directorio(SlapdObject):
    """Un slapd de pruebas en 127.0.0.1, con los datos de _ldif(): start() lo arranca y stop() lo para y lo borra."""
    suffix = SUFIJO
    openldap_schema_files = ('core.ldif', 'cosine.ldif', 'inetorgperson.ldif', 'nis.ldif')
    # fuera del repositorio (slapdtest usaría la carpeta actual)
    TMPDIR = tempfile.gettempdir()
    slapd_loglevel = '0'

    def __init__(self):
        super().__init__()
        # sin ldapi: con una carpeta temporal larga, la ruta del socket pasa de 107 caracteres y slapd no arranca
        self.default_ldap_uri = self.ldap_uri
        self.cli_sasl_external = False
        puerto = self._avail_tcp_port()
        while puerto == self.port:
            puerto = self._avail_tcp_port()
        # slapdtest añade ldapi_uri a las direcciones en las que escucha
        self.ldaps_uri = f'ldaps://{self.local_host}:{puerto}/'
        self.ldapi_uri = self.ldaps_uri

    def start(self):
        if self._proc is None:
            super().start()
            self.ldapadd(_ldif())


def entorno(directorio, **cambios):
    """Las variables INVENTARIO_LDAP_* para entrar en el directorio de pruebas con StartTLS, su CA y la cuenta de
    búsqueda de solo lectura; los grupos de la red «inventario-uso» y «inventario-lectura» dan «Uso diario» y «Solo
    lectura». `cambios` cambia o añade variables (con '' se queda vacía)."""
    valores = {
        'INVENTARIO_LDAP': '1',
        'INVENTARIO_LDAP_SERVIDOR': directorio.ldap_uri,
        'INVENTARIO_LDAP_STARTTLS': '1',
        'INVENTARIO_LDAP_CA': directorio.cafile,
        'INVENTARIO_LDAP_CUENTA': LECTOR,
        'INVENTARIO_LDAP_CLAVE': CLAVES['lector'],
        'INVENTARIO_LDAP_BASE': PERSONAS,
        'INVENTARIO_LDAP_TIPO_GRUPOS': 'groupOfNames',
        'INVENTARIO_LDAP_BASE_GRUPOS': GRUPOS,
        'INVENTARIO_LDAP_GRUPOS': f'Uso diario: {USO} | Solo lectura: {LECTURA}',
    }
    valores.update(cambios)
    return valores


def con_ldap(valores):
    """override_settings con la entrada con LDAP activa y los ajustes de esas variables (como config/settings.py)."""
    from config.ajustes_ldap import lee
    return override_settings(INVENTARIO_LDAP=True, AUTHENTICATION_BACKENDS=[MODELO, ENTRADA], **lee(valores))
