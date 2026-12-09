"""
Ayudas para las pruebas de la entrada con el dominio (no es un módulo de pruebas): un directorio de pruebas de verdad,
un slapd en 127.0.0.1 con StartTLS y LDAPS, con datos inventados (dc=example,dc=org).

- Directorio: el slapd (slapdtest, que viene con python-ldap). Se arranca con start() y se para con stop(). Los
  certificados son los de prueba que trae slapdtest (su CA es directorio.cafile): ninguna clave en el repositorio.
- hay_slapd(): para skipUnless; en el PC hacen falta los paquetes slapd y ldap-utils (docs/contribuir.md).
- con_ldap(): override_settings con una clave de cifrado del servidor de pruebas (la contraseña de la cuenta de
  búsqueda se guarda cifrada con ella).
- pon_dominio(directorio, **cambios): guarda en Ajustes → Dominio (nucleo.Dominio) la configuración que entra en ese
  directorio con StartTLS, su CA y la cuenta de búsqueda de solo lectura.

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
ENTRADA = 'nucleo.entrada_dominio.EntradaDominio'   # la de las cuentas del dominio (llama a EntradaLDAP)

SUFIJO = 'dc=example,dc=org'
PERSONAS = f'ou=Personas,{SUFIJO}'
GRUPOS = f'ou=Grupos,{SUFIJO}'
CUENTAS = f'ou=Cuentas,{SUFIJO}'
LECTOR = f'cn=lector,{CUENTAS}'
# un grupo del directorio con nombre de grupo del inventario: no da nada (los permisos los da la administración)
USO = f'cn=inventario-uso,{GRUPOS}'
# la clave de cifrado del servidor en estas pruebas (cifrado.MINIMO caracteres o más)
CLAVE_CIFRADO = 'solo-para-las-pruebas-del-dominio-0123456789'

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
    entradas.append(f'dn: {USO}\nobjectClass: groupOfNames\ncn: inventario-uso\nmember: {persona("ana.gil")}\n'
                    f'member: {persona("admin")}')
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


def con_ldap():
    """override_settings con la clave de cifrado del servidor de estas pruebas. EntradaDominio ya está en
    AUTHENTICATION_BACKENDS (config/settings.py): sin el dominio activado, no hace nada."""
    return override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_CIFRADO)


def pon_dominio(directorio, **cambios):
    """Guarda en Ajustes → Dominio la configuración que entra en el directorio de pruebas: activado, OpenLDAP, StartTLS
    (directorio.ldap_uri), su CA y la cuenta de búsqueda de solo lectura con su contraseña. `cambios` cambia campos;
    clave=, la contraseña de la cuenta de búsqueda. Hace falta con_ldap() (la contraseña se guarda cifrada)."""
    from nucleo.dominio import servidores
    from nucleo.models import Dominio, TipoDirectorio
    with open(directorio.cafile, encoding='ascii') as fichero:
        ca = fichero.read().strip()
    clave = cambios.pop('clave', CLAVES['lector'])
    valores = {'activo': True, 'tipo': TipoDirectorio.OPENLDAP, 'servidores': directorio.ldap_uri, 'base': PERSONAS,
               'cuenta': LECTOR, 'ca': ca, 'filtro': '', **cambios}
    valores['servidores'] = ' '.join(servidores(valores['servidores'])[0])
    dominio = Dominio.actual()
    for campo, valor in valores.items():
        setattr(dominio, campo, valor)
    dominio.pon_clave(clave if dominio.cuenta else '')
    dominio.save()
    return dominio
