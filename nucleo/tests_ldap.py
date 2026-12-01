"""
La entrada con las cuentas de la red (LDAP o Directorio Activo): los ajustes desde el .env (config/ajustes_ldap.py),
la convivencia con las cuentas locales y los permisos sin hablar con el directorio (nucleo/entrada_ldap.py), la página
de entrar, la contraseña de las cuentas de la red, la persona de cada cuenta, manage.py prueba_ldap y la solo
lectura hacia el directorio.

- Configuracion y OtroProceso: sin servidor (OtroProceso, con manage.py en otro proceso, como el descubrimiento o el
  proceso de tareas).
- Simulado, PaginaDeEntrar, Contrasena y PruebaLdapSinServidor: sin servidor, con django-auth-ldap parcheado o un
  servidor que no responde.
- ConDirectorio, CuentaDeLaPersona y PruebaLdap: con un slapd de verdad en 127.0.0.1 (nucleo/pruebas_ldap.py), con
  StartTLS y LDAPS. En el PC hacen falta slapd y ldap-utils (docs/contribuir.md); sin ellos se saltan.
- SoloLectura y PrimerosPasos: sin python-ldap.
"""
import importlib.util
import io
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Group
from django.core.management import CommandError, call_command
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from config.ajustes_ldap import CA_DEL_SISTEMA, lee
from nucleo.pruebas_ldap import (CLAVES, GRUPOS, LECTOR, LECTURA, MODELO, PERSONAS, POSIX, SOPORTE, USO, Directorio,
                                 con_ldap, entorno, hay_slapd)
from personas.models import Contacto

HAY_LDAP = importlib.util.find_spec('ldap') is not None
# la contraseña de la cuenta de búsqueda en estas pruebas: ningún mensaje la enseña
CLAVE = 'prueba-no-se-ve'
NO_PERMITIDO = ('AUTH_LDAP_FIND_GROUP_PERMS', 'AUTH_LDAP_AUTHORIZE_ALL_USERS', 'AUTH_LDAP_MIRROR_GROUPS',
                'AUTH_LDAP_MIRROR_GROUPS_EXCEPT', 'AUTH_LDAP_USER_FLAGS_BY_GROUP')
SIN_LDAP = AssertionError('se ha hablado con el servidor LDAP')
# las operaciones de python-ldap que escriben en el directorio (las de ldap.ldapobject.SimpleLDAPObject)
ESCRITURAS_LDAP = ('add', 'add_s', 'add_ext', 'add_ext_s', 'modify', 'modify_s', 'modify_ext', 'modify_ext_s', 'delete',
                   'delete_s', 'delete_ext', 'delete_ext_s', 'rename', 'rename_s', 'modrdn', 'modrdn_s', 'passwd',
                   'passwd_s', 'extop', 'extop_s')


def puerto_libre():
    """Un puerto de 127.0.0.1 en el que no escucha nadie (una conexión se rechaza al momento)."""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def sin_servidor(**cambios):
    """Variables válidas con el servidor en un puerto cerrado de 127.0.0.1 y las CA del sistema."""
    return {
        'INVENTARIO_LDAP': '1',
        'INVENTARIO_LDAP_SERVIDOR': f'ldap://127.0.0.1:{puerto_libre()}/',
        'INVENTARIO_LDAP_STARTTLS': '1',
        'INVENTARIO_LDAP_CA': '',
        'INVENTARIO_LDAP_CUENTA': LECTOR,
        'INVENTARIO_LDAP_CLAVE': CLAVE,
        'INVENTARIO_LDAP_BASE': PERSONAS,
        'INVENTARIO_LDAP_TIPO_GRUPOS': 'groupOfNames',
        'INVENTARIO_LDAP_GRUPOS': f'Uso diario: {USO} | Solo lectura: {LECTURA}',
        **cambios,
    }


class GruposFalsos:
    """Para resolver un AUTH_LDAP_REQUIRE_GROUP sin servidor: la persona está en estos grupos (DN sin mayúsculas)."""

    def __init__(self, *dns):
        self.dns = {dn.lower() for dn in dns}

    def is_member_of(self, dn):
        return dn.lower() in self.dns


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
class Configuracion(SimpleTestCase):
    """config.ajustes_ldap.lee: de las variables INVENTARIO_LDAP_* a los ajustes de django-auth-ldap."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        carpeta = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.ca = os.path.join(carpeta, 'ca.pem')
        with open(cls.ca, 'w') as f:
            f.write('-----BEGIN CERTIFICATE-----\nMIIBprueba\n-----END CERTIFICATE-----\n')
        cls.no_es_pem = os.path.join(carpeta, 'ca.der')
        with open(cls.no_es_pem, 'wb') as f:
            f.write(b'\x30\x82\x01\x0a')

    def directorio_activo(self, **cambios):
        return {
            'INVENTARIO_LDAP': '1',
            'INVENTARIO_LDAP_SERVIDOR': 'ldaps://dc1.example.org',
            'INVENTARIO_LDAP_CUENTA': 'lector-inventario@example.org',
            'INVENTARIO_LDAP_CLAVE': CLAVE,
            'INVENTARIO_LDAP_BASE': 'DC=example,DC=org',
            'INVENTARIO_LDAP_GRUPOS': 'Uso diario: CN=Inventario Uso, OU=Grupos, DC=example, DC=org | '
                                      'Solo lectura: CN=Inventario Lectura,OU=Grupos,DC=example,DC=org',
            **cambios,
        }

    def openldap(self, **cambios):
        return {
            'INVENTARIO_LDAP': '1',
            'INVENTARIO_LDAP_SERVIDOR': 'ldap://ldap.example.org',
            'INVENTARIO_LDAP_STARTTLS': '1',
            'INVENTARIO_LDAP_CA': self.ca,
            'INVENTARIO_LDAP_CUENTA': LECTOR,
            'INVENTARIO_LDAP_CLAVE': CLAVE,
            'INVENTARIO_LDAP_BASE': PERSONAS,
            'INVENTARIO_LDAP_BASE_GRUPOS': GRUPOS,
            'INVENTARIO_LDAP_TIPO_GRUPOS': 'groupOfNames',
            'INVENTARIO_LDAP_GRUPOS': f'Uso diario: {USO} | Solo lectura: {LECTURA}',
            **cambios,
        }

    def test_sin_ldap_no_hay_ajustes(self):
        for valor in (None, '', '0', 'si', 'true'):
            with self.subTest(valor=valor):
                variables = self.directorio_activo(INVENTARIO_LDAP=valor)
                if valor is None:
                    del variables['INVENTARIO_LDAP']
                self.assertEqual(lee(variables), {})
        self.assertNotEqual(lee(self.directorio_activo(INVENTARIO_LDAP=' 1 ')), {})

    def test_directorio_activo(self):
        import ldap
        from django_auth_ldap.config import LDAPGroupQuery, NestedActiveDirectoryGroupType
        a = lee(self.directorio_activo())
        self.assertEqual(a['AUTH_LDAP_SERVER_URI'], 'ldaps://dc1.example.org')
        self.assertIs(a['AUTH_LDAP_START_TLS'], False)
        self.assertEqual((a['AUTH_LDAP_BIND_DN'], a['AUTH_LDAP_BIND_PASSWORD']), ('lector-inventario@example.org', CLAVE))
        busqueda = a['AUTH_LDAP_USER_SEARCH']
        self.assertEqual((busqueda.base_dn, busqueda.scope, busqueda.filterstr),
                         ('DC=example,DC=org', ldap.SCOPE_SUBTREE, '(sAMAccountName=%(user)s)'))
        grupos = a['AUTH_LDAP_GROUP_SEARCH']
        self.assertEqual((grupos.base_dn, grupos.scope, grupos.filterstr),
                         ('DC=example,DC=org', ldap.SCOPE_SUBTREE, '(objectClass=group)'))
        self.assertIsInstance(a['AUTH_LDAP_GROUP_TYPE'], NestedActiveDirectoryGroupType)
        # el DN como lo devuelve el servidor, sin los espacios de detrás de las comas
        uso, lectura = 'CN=Inventario Uso,OU=Grupos,DC=example,DC=org', 'CN=Inventario Lectura,OU=Grupos,DC=example,DC=org'
        self.assertEqual(a['INVENTARIO_LDAP_GRUPOS'], {'Uso diario': (uso,), 'Solo lectura': (lectura,)})
        # entra quien está en cualquiera de los dos, y nadie más
        requisito = a['AUTH_LDAP_REQUIRE_GROUP']
        self.assertIsInstance(requisito, LDAPGroupQuery)
        self.assertTrue(requisito.resolve(None, GruposFalsos(uso)))
        self.assertTrue(requisito.resolve(None, GruposFalsos(lectura.lower())))
        self.assertFalse(requisito.resolve(None, GruposFalsos('CN=Otro,OU=Grupos,DC=example,DC=org')))
        self.assertFalse(requisito.resolve(None, GruposFalsos()))
        self.assertEqual(a['AUTH_LDAP_USER_ATTR_MAP'], {'first_name': 'givenName', 'last_name': 'sn', 'email': 'mail'})
        self.assertIs(a['AUTH_LDAP_ALWAYS_UPDATE_USER'], True)
        self.assertEqual(a['AUTH_LDAP_CACHE_TIMEOUT'], 0)
        opciones = a['AUTH_LDAP_CONNECTION_OPTIONS']
        self.assertEqual(list(opciones.items()), [
            (ldap.OPT_REFERRALS, 0), (ldap.OPT_NETWORK_TIMEOUT, 5), (ldap.OPT_TIMEOUT, 10),
            (ldap.OPT_X_TLS_REQUIRE_CERT, ldap.OPT_X_TLS_DEMAND), (ldap.OPT_X_TLS_CACERTFILE, CA_DEL_SISTEMA),
            (ldap.OPT_X_TLS_NEWCTX, 0)])

    def test_openldap_con_starttls(self):
        import ldap
        from django_auth_ldap.config import NestedGroupOfNamesType
        a = lee(self.openldap())
        self.assertEqual(a['AUTH_LDAP_SERVER_URI'], 'ldap://ldap.example.org')
        self.assertIs(a['AUTH_LDAP_START_TLS'], True)
        self.assertEqual(a['AUTH_LDAP_USER_SEARCH'].filterstr, '(uid=%(user)s)')
        self.assertEqual(a['AUTH_LDAP_USER_SEARCH'].base_dn, PERSONAS)
        self.assertEqual((a['AUTH_LDAP_GROUP_SEARCH'].base_dn, a['AUTH_LDAP_GROUP_SEARCH'].filterstr),
                         (GRUPOS, '(objectClass=groupOfNames)'))
        self.assertIsInstance(a['AUTH_LDAP_GROUP_TYPE'], NestedGroupOfNamesType)
        self.assertEqual(a['AUTH_LDAP_CONNECTION_OPTIONS'][ldap.OPT_X_TLS_CACERTFILE], self.ca)
        self.assertEqual(list(a['AUTH_LDAP_CONNECTION_OPTIONS'])[-1], ldap.OPT_X_TLS_NEWCTX)

    def test_los_demas_tipos_de_grupos_y_el_filtro(self):
        from django_auth_ldap import config
        for tipo, clase, objeto in (('GROUPOFNAMES', config.NestedGroupOfNamesType, 'groupOfNames'),
                                    ('groupOfUniqueNames', config.NestedGroupOfUniqueNamesType, 'groupOfUniqueNames'),
                                    ('posixgroup', config.PosixGroupType, 'posixGroup'),
                                    ('Active-Directory', config.NestedActiveDirectoryGroupType, 'group')):
            with self.subTest(tipo=tipo):
                a = lee(self.openldap(INVENTARIO_LDAP_TIPO_GRUPOS=f'  {tipo} '))
                self.assertIs(type(a['AUTH_LDAP_GROUP_TYPE']), clase)
                self.assertEqual(a['AUTH_LDAP_GROUP_SEARCH'].filterstr, f'(objectClass={objeto})')
        a = lee(self.directorio_activo(INVENTARIO_LDAP_FILTRO=' (&(objectClass=user)(sAMAccountName=%(user)s)) '))
        self.assertEqual(a['AUTH_LDAP_USER_SEARCH'].filterstr, '(&(objectClass=user)(sAMAccountName=%(user)s))')

    def test_varios_servidores_y_espacios(self):
        a = lee(self.directorio_activo(INVENTARIO_LDAP_SERVIDOR='  ldaps://dc1.example.org   ldaps://dc2.example.org:636 ',
                                       INVENTARIO_LDAP_BASE=' DC=example,DC=org ', INVENTARIO_LDAP_STARTTLS=' 0 '))
        self.assertEqual(a['AUTH_LDAP_SERVER_URI'], 'ldaps://dc1.example.org ldaps://dc2.example.org:636')
        self.assertEqual(a['AUTH_LDAP_USER_SEARCH'].base_dn, 'DC=example,DC=org')

    def test_busqueda_anonima(self):
        a = lee(self.openldap(INVENTARIO_LDAP_CUENTA=' ', INVENTARIO_LDAP_CLAVE=''))
        self.assertEqual((a['AUTH_LDAP_BIND_DN'], a['AUTH_LDAP_BIND_PASSWORD']), ('', ''))

    def test_los_grupos(self):
        a = lee(self.openldap(INVENTARIO_LDAP_GRUPOS=f' Uso diario : {USO} || uso diario: cn=equipo-soporte, {GRUPOS} | '
                                                     f'Solo lectura:{LECTURA}|Uso diario: {USO} | '))
        self.assertEqual(a['INVENTARIO_LDAP_GRUPOS'], {'Uso diario': (USO, f'cn=equipo-soporte,{GRUPOS}'),
                                                       'Solo lectura': (LECTURA,)})

    def test_no_pone_lo_que_haria_hablar_con_el_directorio(self):
        for a in (lee(self.directorio_activo()), lee(self.openldap())):
            self.assertFalse(set(a) & set(NO_PERMITIDO))
            self.assertEqual(set(a) - {'INVENTARIO_LDAP_GRUPOS'}, {c for c in a if c.startswith('AUTH_LDAP_')})

    def no_arranca(self, variables, *nombres):
        with self.assertRaises(RuntimeError) as error:
            lee(variables)
        mensaje = str(error.exception)
        self.assertTrue(mensaje.startswith('INVENTARIO_LDAP=1: '), mensaje)
        self.assertTrue(mensaje.endswith('(docs/guia/ldap.md)'), mensaje)
        for nombre in nombres:
            self.assertIn(nombre, mensaje)
        self.assertNotIn(CLAVE, mensaje)
        return mensaje

    def test_errores(self):
        ad, ol = self.directorio_activo, self.openldap
        casos = [
            (ad(INVENTARIO_LDAP_SERVIDOR=''), 'INVENTARIO_LDAP_SERVIDOR'),
            (ad(INVENTARIO_LDAP_BASE='  '), 'INVENTARIO_LDAP_BASE'),
            (ad(INVENTARIO_LDAP_BASE='dc example'), 'INVENTARIO_LDAP_BASE'),
            (ol(INVENTARIO_LDAP_BASE_GRUPOS='grupos'), 'INVENTARIO_LDAP_BASE_GRUPOS'),
            (ad(INVENTARIO_LDAP_GRUPOS=''), 'INVENTARIO_LDAP_GRUPOS'),
            (ad(INVENTARIO_LDAP_GRUPOS=' | '), 'INVENTARIO_LDAP_GRUPOS'),
            (ol(INVENTARIO_LDAP_STARTTLS=''), 'INVENTARIO_LDAP_STARTTLS', 'sin cifrar'),
            (ad(INVENTARIO_LDAP_STARTTLS='1'), 'INVENTARIO_LDAP_STARTTLS'),
            (ad(INVENTARIO_LDAP_SERVIDOR='http://dc1.example.org'), 'INVENTARIO_LDAP_SERVIDOR'),
            (ad(INVENTARIO_LDAP_SERVIDOR='ldapi://%2Frun%2Fslapd'), 'INVENTARIO_LDAP_SERVIDOR'),
            (ad(INVENTARIO_LDAP_SERVIDOR='dc1.example.org'), 'INVENTARIO_LDAP_SERVIDOR'),
            (ad(INVENTARIO_LDAP_SERVIDOR='ldaps://'), 'INVENTARIO_LDAP_SERVIDOR'),
            (ad(INVENTARIO_LDAP_SERVIDOR='ldaps://dc1.example.org ldap://dc2.example.org'), 'INVENTARIO_LDAP_SERVIDOR'),
            (ad(INVENTARIO_LDAP_FILTRO='(sAMAccountName=ana)'), 'INVENTARIO_LDAP_FILTRO', '%(user)s'),
            (ad(INVENTARIO_LDAP_FILTRO='(&(cn=50%)(sAMAccountName=%(user)s))'), 'INVENTARIO_LDAP_FILTRO'),
            (ad(INVENTARIO_LDAP_CLAVE=''), 'INVENTARIO_LDAP_CUENTA', 'INVENTARIO_LDAP_CLAVE'),
            (ad(INVENTARIO_LDAP_CUENTA=''), 'INVENTARIO_LDAP_CLAVE', 'INVENTARIO_LDAP_CUENTA'),
            (ad(INVENTARIO_LDAP_TIPO_GRUPOS='novell'), 'INVENTARIO_LDAP_TIPO_GRUPOS', 'posixGroup'),
            (ad(INVENTARIO_LDAP_GRUPOS='Uso diario cn=uso,dc=example,dc=org'), 'INVENTARIO_LDAP_GRUPOS'),
            (ad(INVENTARIO_LDAP_GRUPOS='Uso diario:  '), 'INVENTARIO_LDAP_GRUPOS'),
            (ad(INVENTARIO_LDAP_GRUPOS=': cn=uso,dc=example,dc=org'), 'INVENTARIO_LDAP_GRUPOS'),
            (ad(INVENTARIO_LDAP_GRUPOS='Uso diario: inventario-uso'), 'INVENTARIO_LDAP_GRUPOS'),
            (ol(INVENTARIO_LDAP_CA='/no/existe/ca.pem'), 'INVENTARIO_LDAP_CA', '644', '/etc/inventario/ldap/ca.pem'),
            (ol(INVENTARIO_LDAP_CA=tempfile.gettempdir()), 'INVENTARIO_LDAP_CA'),
            (ol(INVENTARIO_LDAP_CA=self.no_es_pem), 'INVENTARIO_LDAP_CA', 'PEM'),
        ]
        for variables, *nombres in casos:
            with self.subTest(nombres=nombres, variables={k: v for k, v in variables.items() if v != CLAVE}):
                self.no_arranca(variables, *nombres)

    def test_sin_las_ca_del_sistema(self):
        with mock.patch('config.ajustes_ldap.CA_DEL_SISTEMA', '/no/existe/ca-certificates.crt'):
            self.no_arranca(self.directorio_activo(), 'INVENTARIO_LDAP_CA', '/no/existe/ca-certificates.crt')

    def test_sin_ldap_solo_las_cuentas_locales(self):
        self.assertIs(settings.INVENTARIO_LDAP, False)
        self.assertEqual(settings.AUTHENTICATION_BACKENDS, [MODELO])
        self.assertFalse([c for c in dir(settings) if c.startswith('AUTH_LDAP_')])


class EntraConLdap(SimpleTestCase):
    """nucleo.acceso.entra_con_ldap: si una cuenta entra con la contraseña de la red (sin python-ldap)."""

    def cuenta(self, contrasena, **campos):
        return get_user_model()(username='rosa.prueba', password=contrasena, **campos)

    def test_entra_con_ldap(self):
        from django.contrib.auth.models import AnonymousUser

        from nucleo.acceso import entra_con_ldap
        sin_contrasena, con_contrasena = '!sin-contrasena-del-inventario', 'pbkdf2_sha256$1$sal$huella'
        self.assertFalse(entra_con_ldap(self.cuenta(sin_contrasena)))          # sin LDAP, nadie
        with self.settings(INVENTARIO_LDAP=True):
            self.assertTrue(entra_con_ldap(self.cuenta(sin_contrasena)))
            self.assertFalse(entra_con_ldap(self.cuenta(con_contrasena)))
            self.assertFalse(entra_con_ldap(self.cuenta(sin_contrasena, is_superuser=True)))
            self.assertFalse(entra_con_ldap(AnonymousUser()))
            self.assertFalse(entra_con_ldap(None))


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
class OtroProceso(SimpleTestCase):
    """Lo que hacen al arrancar el descubrimiento y el proceso de tareas: cargar los ajustes en otro proceso."""

    def manage(self, *orden, **variables):
        return subprocess.run([sys.executable, 'manage.py', *orden], cwd=settings.BASE_DIR, capture_output=True,
                              text=True, timeout=300, env={**os.environ, **variables})

    def test_arranca_sin_hablar_con_el_servidor(self):
        # el «servidor» escucha en un puerto de 127.0.0.1: si alguien conectara, accept() lo vería
        with socket.socket() as servidor:
            servidor.bind(('127.0.0.1', 0))
            servidor.listen()
            servidor.setblocking(False)
            variables = sin_servidor(INVENTARIO_LDAP_SERVIDOR=f'ldap://127.0.0.1:{servidor.getsockname()[1]}/')
            r = self.manage('check', **variables)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = self.manage('shell', '--no-imports', '-c', 'from django.conf import settings as s; '
                            'print(s.AUTHENTICATION_BACKENDS, s.INVENTARIO_LDAP, s.AUTH_LDAP_START_TLS)', **variables)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"['{MODELO}', 'nucleo.entrada_ldap.EntradaLDAP'] True True", r.stdout)
            with self.assertRaises(BlockingIOError):
                servidor.accept()

    def test_sin_ldap_no_se_carga_python_ldap(self):
        variables = {k: v for k, v in os.environ.items() if not k.startswith('INVENTARIO_LDAP')}
        r = subprocess.run([sys.executable, 'manage.py', 'shell', '--no-imports', '-c',
                            'import sys; from django.conf import settings as s; '
                            'print(s.AUTHENTICATION_BACKENDS, "ldap" in sys.modules)'],
                           cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=300, env=variables)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"['{MODELO}'] False", r.stdout)

    def test_con_la_ca_mal_no_arranca(self):
        r = self.manage('check', **sin_servidor(INVENTARIO_LDAP_CA='/no/existe/ca.pem'))
        self.assertNotEqual(r.returncode, 0)
        salida = r.stdout + r.stderr
        self.assertIn('INVENTARIO_LDAP_CA', salida)
        self.assertIn('docs/guia/ldap.md', salida)
        self.assertNotIn(CLAVE, salida)


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
class Simulado(TestCase):
    """EntradaLDAP sin servidor: lo que hace sin llegar a preguntar al directorio."""

    @classmethod
    def setUpTestData(cls):
        call_command('prepara_grupos', stdout=io.StringIO())

    def setUp(self):
        self.enterContext(con_ldap(sin_servidor()))
        from nucleo.entrada_ldap import EntradaLDAP
        self.entrada = EntradaLDAP

    def pregunta(self):
        """Lo que se habría preguntado al directorio (la autenticación de django-auth-ldap, parcheada)."""
        return mock.patch('django_auth_ldap.backend._LDAPUser.authenticate', return_value=None)

    def busca(self):
        """La búsqueda de la persona en el directorio con la cuenta de búsqueda, sin su contraseña (parcheada)."""
        return mock.patch('django_auth_ldap.backend._LDAPUser._search_for_user_dn', autospec=True, return_value=None)

    def test_cuenta_local_con_contrasena(self):
        """Con la contraseña mal, solo se busca en el directorio (busca_sin_entrar), sin su contraseña ni entrar."""
        cuenta = get_user_model().objects.create_user('rosa.local', password='clave-local-rosa')
        with self.pregunta() as autentica, self.busca() as busca:
            for usuario in ('rosa.local', 'Rosa.Local', '  ROSA.LOCAL '):
                with self.subTest(usuario=usuario):
                    self.assertIsNone(self.entrada().authenticate(None, username=usuario, password='otra-clave'))
                    self.assertIsNone(authenticate(username=usuario, password='otra-clave'))
            self.assertEqual([llamada.args[0]._username for llamada in busca.call_args_list],
                             ['rosa.local', 'rosa.local', 'Rosa.Local', 'Rosa.Local', 'ROSA.LOCAL', 'ROSA.LOCAL'])
            # sin contraseña, ni eso (como con cualquier otro usuario)
            self.assertIsNone(self.entrada().authenticate(None, username='rosa.local', password=''))
            self.assertEqual(busca.call_count, 6)
            # con la suya entra, por ModelBackend, sin llegar al directorio
            self.assertEqual(authenticate(username='rosa.local', password='clave-local-rosa'), cuenta)
            self.assertEqual(busca.call_count, 6)
        autentica.assert_not_called()

    def test_superusuario_sin_contrasena(self):
        get_user_model().objects.create_superuser('jefa', '', None)
        with self.pregunta() as autentica, self.busca() as busca:
            self.assertIsNone(self.entrada().authenticate(None, username='Jefa', password=CLAVES['jefa']))
            self.assertIsNone(authenticate(username='jefa', password=CLAVES['jefa']))
        autentica.assert_not_called()
        self.assertEqual(busca.call_count, 2)

    def test_sin_ninguna_cuenta(self):
        self.assertFalse(get_user_model().objects.exists())
        with self.pregunta() as autentica, self.busca() as busca:
            self.assertIsNone(authenticate(username='ana.gil', password=CLAVES['ana.gil']))
        autentica.assert_not_called()
        busca.assert_not_called()
        self.assertFalse(get_user_model().objects.exists())

    def test_las_demas_si_preguntan(self):
        get_user_model().objects.create_user('otra.cuenta', password='clave-local-otra')
        get_user_model().objects.create_user('ana.gil', password=None)
        with self.pregunta() as autentica:
            self.assertIsNone(authenticate(username='luis.ortega', password=CLAVES['luis.ortega']))
            self.assertIsNone(authenticate(username='Ana.Gil', password=CLAVES['ana.gil']))
        self.assertEqual(autentica.call_count, 2)

    def test_la_cuenta_que_encuentra(self):
        """get_or_build_user aplica la misma regla, por si la cuenta cambió entre la comprobación y la búsqueda."""
        from django_auth_ldap.backend import _LDAPUser
        modelo = get_user_model()
        entrada = self.entrada()
        persona = _LDAPUser(entrada, username='rosa.red')
        with self.assertRaises(persona.AuthenticationFailed):       # sin ninguna cuenta
            entrada.get_or_build_user('rosa.red', persona)
        modelo.objects.create_user('admin', password='clave-local-admin')
        jefa = modelo.objects.create_superuser('jefa', '', None)
        for usuario in ('admin', 'JEFA'):
            with self.subTest(usuario=usuario), self.assertRaises(persona.AuthenticationFailed):
                entrada.get_or_build_user(usuario, persona)
        modelo.objects.create_user('Pepa', password=None)
        modelo.objects.create_user('pepa', password=None)
        with self.assertRaises(persona.AuthenticationFailed):
            entrada.get_or_build_user('pepa', persona)
        cuenta, nueva = entrada.get_or_build_user('Rosa.Red', persona)
        self.assertEqual((cuenta.username, nueva), ('rosa.red', True))
        jefa.is_superuser = False
        jefa.save()
        self.assertEqual(entrada.get_or_build_user('jefa', persona), (jefa, False))

    def test_cuenta_desactivada(self):
        cuenta = get_user_model().objects.create_user('ana.gil', password=None)
        self.assertEqual(self.entrada().get_user(cuenta.pk), cuenta)
        self.assertTrue(hasattr(self.entrada().get_user(cuenta.pk), 'ldap_user'))
        cuenta.is_active = False
        cuenta.save()
        self.assertIsNone(self.entrada().get_user(cuenta.pk))
        self.assertIsNone(self.entrada().get_user(cuenta.pk + 1000))

    def test_los_permisos_no_hablan_con_el_directorio(self):
        """Como la web (la cuenta de la sesión, con ldap_user) y como el proceso de tareas o el descubrimiento (la
        cuenta leída de la base)."""
        modelo = get_user_model()
        cuenta = modelo.objects.create_user('rosa.red', password=None)
        cuenta.groups.add(Group.objects.get(name='Uso diario'))
        with mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa:
            for como, leida in (('de la base', modelo.objects.get(pk=cuenta.pk)),
                                ('de la sesión', self.entrada().get_user(cuenta.pk))):
                with self.subTest(como):
                    self.assertTrue(leida.has_perm('maquinas.view_maquina'))
                    self.assertTrue(leida.has_perm('maquinas.add_maquina'))
                    self.assertFalse(leida.has_perm('auth.change_user'))
                    self.assertFalse(leida.has_perm('red.add_segmento'))
                    self.assertTrue(leida.has_module_perms('maquinas'))
                    self.assertFalse(leida.has_module_perms('auth'))
                    self.assertIn('maquinas.view_maquina', leida.get_all_permissions())
        inicializa.assert_not_called()

    def test_el_parche_de_initialize_vale(self):
        """La comprobación de arriba sirve: django-auth-ldap llama a ldap.initialize al hablar con el servidor."""
        get_user_model().objects.create_user('otra.cuenta', password='clave-local-otra')
        with mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa, self.assertRaises(AssertionError), \
                self.assertLogs('django_auth_ldap', 'WARNING'):
            authenticate(username='ana.gil', password=CLAVES['ana.gil'])
        inicializa.assert_called_once()

    def test_las_cuentas_locales_entran_sin_el_directorio(self):
        cuenta = get_user_model().objects.create_user('rosa.local', password='clave-local-rosa')
        with mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa:
            self.assertEqual(authenticate(username='rosa.local', password='clave-local-rosa'), cuenta)
        inicializa.assert_not_called()

    def test_sin_saber_sus_grupos_no_entra(self):
        import ldap
        get_user_model().objects.create_user('otra.cuenta', password='clave-local-otra')
        cuenta = get_user_model().objects.create_user('ana.gil', password=None)
        peticion = RequestFactory().post(reverse('login'))
        with mock.patch('django_auth_ldap.backend._LDAPUser.authenticate', return_value=cuenta), \
                mock.patch('nucleo.entrada_ldap.sincroniza_grupos', side_effect=ldap.SERVER_DOWN({'desc': 'caído'})), \
                self.assertLogs('nucleo', 'WARNING') as registro:
            self.assertIsNone(authenticate(peticion, username='ana.gil', password=CLAVES['ana.gil']))
        self.assertIs(peticion.ldap_caido, True)
        self.assertIn('(sincroniza_grupos): SERVER_DOWN', '\n'.join(registro.output))

    def test_el_directorio_no_responde(self):
        get_user_model().objects.create_user('otra.cuenta', password='clave-local-otra')
        peticion = RequestFactory().post(reverse('login'))
        with self.assertLogs('nucleo', 'WARNING') as registro, self.assertLogs('django_auth_ldap', 'WARNING'):
            self.assertIsNone(authenticate(peticion, username='ana.gil', password=CLAVES['ana.gil']))
        self.assertIs(peticion.ldap_caido, True)
        # lo de LDAP (el registro de accesos, nucleo.acceso, apunta cada entrada fallida con su usuario, a propósito)
        texto = '\n'.join(linea for linea in registro.output if not linea.startswith('WARNING:nucleo.acceso:'))
        self.assertIn('search_for_user_dn', texto)
        self.assertIn('SERVER_DOWN', texto)
        self.assertNotIn('ana.gil', texto)
        self.assertNotIn(CLAVES['ana.gil'], texto)
        self.assertFalse(get_user_model().objects.filter(username='ana.gil').exists())


_DIRECTORIO = []


def directorio():
    """El slapd de pruebas de este módulo: se arranca la primera vez que se pide y se para en tearDownModule."""
    if not _DIRECTORIO:
        nuevo = Directorio()
        nuevo.start()
        _DIRECTORIO.append(nuevo)
    return _DIRECTORIO[0]


def tearDownModule():
    while _DIRECTORIO:
        _DIRECTORIO.pop().stop()


def persona(uid):
    return f'uid={uid},{PERSONAS}'


class EnElDirectorio:
    """Para las clases con el directorio de pruebas: LDAP activo con StartTLS, los grupos del inventario y el «admin»
    local (un superusuario con contraseña), y cómo se entra por la página de entrar."""

    @classmethod
    def setUpClass(cls):
        cls.directorio = directorio()
        cls.enterClassContext(con_ldap(entorno(cls.directorio)))
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        call_command('prepara_grupos', stdout=io.StringIO())
        cls.admin = get_user_model().objects.create_superuser('admin', '', 'clave-local-admin', first_name='Local')

    def setUp(self):
        super().setUp()
        # mientras dura la prueba, ninguna operación de python-ldap que escribe en el directorio (SoloLectura lo mira
        # también en el código); el slapd de pruebas se cambia con ldapmodify (cambia_en_la_red)
        from ldap.ldapobject import SimpleLDAPObject
        for operacion in ESCRITURAS_LDAP:
            self.enterContext(mock.patch.object(SimpleLDAPObject, operacion, autospec=True,
                                                side_effect=AssertionError(f'{operacion}: se escribe en el directorio')))

    def entra(self, usuario, clave):
        self.client.logout()
        return self.client.post(reverse('login'), {'username': usuario, 'password': clave})

    def entra_bien(self, usuario, clave=None):
        with self.assertLogs('nucleo', 'INFO') as registro:
            r = self.entra(usuario, clave or CLAVES[usuario.lower()])
        self.assertRedirects(r, reverse('inicio'), fetch_redirect_response=False)
        self.registro = '\n'.join(registro.output)
        return get_user_model().objects.get(pk=self.client.session['_auth_user_id'])

    def no_entra(self, usuario, clave):
        r = self.entra(usuario, clave)
        self.assertContains(r, 'Usuario o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.client.session)
        return r

    def grupos(self, cuenta):
        return sorted(cuenta.groups.values_list('name', flat=True))

    def entradas_en_el_directorio(self):
        """Con qué cuenta y contraseña se entra en el directorio (simple_bind_s de python-ldap, que sigue entrando)."""
        from ldap.ldapobject import SimpleLDAPObject
        return mock.patch.object(SimpleLDAPObject, 'simple_bind_s', autospec=True,
                                 side_effect=SimpleLDAPObject.simple_bind_s)

    def cambia_en_la_red(self, ldif, deshace):
        """Cambia el directorio de pruebas y lo deja como estaba al acabar la prueba."""
        self.directorio.ldapmodify(ldif)
        self.addCleanup(self.directorio.ldapmodify, deshace)


@unittest.skipUnless(hay_slapd(), 'faltan slapd y ldap-utils (docs/contribuir.md)')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class ConDirectorio(EnElDirectorio, TestCase):
    """Con un directorio de verdad (nucleo/pruebas_ldap.py), entrando por la página de entrar."""

    def ana_entra(self):
        cuenta = self.entra_bien('ana.gil')
        self.assertIn('Entrada con LDAP: ana.gil (Uso diario)', self.registro)
        self.assertEqual(cuenta.username, 'ana.gil')
        self.assertFalse(cuenta.has_usable_password())
        self.assertEqual((cuenta.first_name, cuenta.last_name, cuenta.email), ('Ana', 'Gil', 'ana.gil@example.org'))
        # por el grupo de dentro (equipo-soporte, en inventario-uso)
        self.assertEqual(self.grupos(cuenta), ['Uso diario'])
        self.assertFalse(cuenta.is_staff or cuenta.is_superuser)
        # los permisos, sin hablar con el directorio
        with mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa:
            self.assertEqual(self.client.get(reverse('maquinas:maquina_lista')).status_code, 200)
            self.assertEqual(self.client.get(reverse('maquinas:maquina_nuevo')).status_code, 200)
            with self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.get(reverse('red:segmento_nuevo')).status_code, 403)
        inicializa.assert_not_called()
        # con otras mayúsculas, la misma cuenta
        self.assertEqual(self.entra_bien('Ana.Gil', CLAVES['ana.gil']), cuenta)
        self.assertEqual(get_user_model().objects.filter(username__iexact='ana.gil').count(), 1)

    def test_entra_con_starttls(self):
        self.ana_entra()

    def test_entra_con_ldaps(self):
        with con_ldap(entorno(self.directorio, INVENTARIO_LDAP_SERVIDOR=self.directorio.ldaps_uri,
                              INVENTARIO_LDAP_STARTTLS='')):
            self.ana_entra()

    def test_solo_lectura(self):
        cuenta = self.entra_bien('luis.ortega')
        self.assertEqual(self.grupos(cuenta), ['Solo lectura'])
        self.assertEqual(self.client.get(reverse('maquinas:maquina_lista')).status_code, 200)
        with self.assertLogs('django.request', 'WARNING'):
            self.assertEqual(self.client.get(reverse('maquinas:maquina_nuevo')).status_code, 403)

    def test_no_entra(self):
        for usuario, clave in (('ana.gil', 'prueba-mala'),
                               ('eva.sanz', CLAVES['eva.sanz']),        # en ningún grupo de la lista
                               ('*', CLAVES['ana.gil']),
                               ('ana*', CLAVES['ana.gil']),
                               ('nadie', 'prueba-nadie')):
            with self.subTest(usuario=usuario):
                self.no_entra(usuario, clave)
        self.assertEqual(list(get_user_model().objects.values_list('username', flat=True)), ['admin'])

    def test_cambia_de_grupo_en_la_red(self):
        cuenta = self.entra_bien('marta.ruiz')
        self.assertEqual(self.grupos(cuenta), ['Uso diario'])
        # a mano: uno de la lista que la red no le da, y otro que la lista no nombra
        auditoria = Group.objects.create(name='Auditoría')
        cuenta.groups.add(auditoria, Group.objects.get(name='Solo lectura'))
        self.entra_bien('marta.ruiz')
        self.assertEqual(self.grupos(cuenta), ['Auditoría', 'Uso diario'])
        # en la red, de inventario-uso a inventario-lectura
        self.cambia_en_la_red(
            f'dn: {USO}\nchangetype: modify\ndelete: member\nmember: {persona("marta.ruiz")}\n\n'
            f'dn: {LECTURA}\nchangetype: modify\nadd: member\nmember: {persona("marta.ruiz")}\n',
            f'dn: {LECTURA}\nchangetype: modify\ndelete: member\nmember: {persona("marta.ruiz")}\n\n'
            f'dn: {USO}\nchangetype: modify\nadd: member\nmember: {persona("marta.ruiz")}\n')
        self.entra_bien('marta.ruiz')
        self.assertEqual(self.grupos(cuenta), ['Auditoría', 'Solo lectura'])
        self.assertIn('Entrada con LDAP: marta.ruiz (Solo lectura)', self.registro)

    def test_un_grupo_de_la_lista_que_no_existe(self):
        with con_ldap(entorno(self.directorio, INVENTARIO_LDAP_GRUPOS=f'Uso diario: {USO} | Grupo inventado: {USO}')):
            cuenta = self.entra_bien('ana.gil')
        self.assertIn('WARNING:nucleo.entrada_ldap:LDAP: el grupo «Grupo inventado»', self.registro)
        self.assertFalse(Group.objects.filter(name__iexact='Grupo inventado').exists())
        self.assertEqual(self.grupos(cuenta), ['Uso diario'])

    def test_los_grupos_sin_mirar_mayusculas(self):
        with con_ldap(entorno(self.directorio, INVENTARIO_LDAP_GRUPOS=f'USO DIARIO: {USO.upper()}')):
            cuenta = self.entra_bien('ana.gil')
        self.assertEqual(self.grupos(cuenta), ['Uso diario'])

    def test_la_cuenta_local_admin(self):
        """El «admin» del directorio no entra en el «admin» local: solo se busca con la cuenta de búsqueda, y ni su
        contraseña de la red ni la local llegan al servidor."""
        with self.entradas_en_el_directorio() as entradas:
            for usuario in ('admin', 'ADMIN'):
                with self.subTest(usuario=usuario):
                    self.no_entra(usuario, CLAVES['admin'])
            self.client.post(reverse('login'), {'username': 'admin', 'password': 'clave-local-admin'})
        self.assertEqual({(llamada.args[1], llamada.args[2]) for llamada in entradas.call_args_list},
                         {(LECTOR, CLAVES['lector'])})
        self.assertEqual(int(self.client.session['_auth_user_id']), self.admin.pk)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.has_usable_password())
        self.assertEqual((self.admin.first_name, self.admin.last_name), ('Local', ''))

    def test_un_superusuario_sin_contrasena(self):
        jefa = get_user_model().objects.create_superuser('jefa', '', None)
        with self.entradas_en_el_directorio() as entradas:
            self.no_entra('jefa', CLAVES['jefa'])
        self.assertEqual({llamada.args[1] for llamada in entradas.call_args_list}, {LECTOR})
        jefa.refresh_from_db()
        self.assertEqual((jefa.first_name, self.grupos(jefa)), ('', []))

    def test_una_cuenta_desactivada(self):
        cuenta = self.entra_bien('ana.gil')
        self.assertEqual(self.client.get(reverse('inicio')).status_code, 200)
        cuenta.is_active = False
        cuenta.save()
        # la sesión que tenía abierta se corta en la página siguiente
        self.assertRedirects(self.client.get(reverse('inicio')), f"{reverse('login')}?next=/",
                             fetch_redirect_response=False)
        self.no_entra('ana.gil', CLAVES['ana.gil'])
        cuenta.refresh_from_db()
        self.assertFalse(cuenta.is_active)

    def test_posixgroup(self):
        with con_ldap(entorno(self.directorio, INVENTARIO_LDAP_TIPO_GRUPOS='posixGroup',
                              INVENTARIO_LDAP_GRUPOS=f'Solo lectura: {POSIX}')):
            cuenta = self.entra_bien('luis.ortega')
            self.assertEqual(self.grupos(cuenta), ['Solo lectura'])
            self.no_entra('ana.gil', CLAVES['ana.gil'])

    def test_con_las_ca_del_sistema_no_entra(self):
        for nombre, cambios in (('StartTLS', {}),
                                ('LDAPS', {'INVENTARIO_LDAP_SERVIDOR': self.directorio.ldaps_uri,
                                           'INVENTARIO_LDAP_STARTTLS': ''})):
            with self.subTest(nombre), con_ldap(entorno(self.directorio, INVENTARIO_LDAP_CA='', **cambios)), \
                    self.assertLogs('nucleo', 'WARNING'), self.assertLogs('django_auth_ldap', 'WARNING'):
                r = self.entra('ana.gil', CLAVES['ana.gil'])
                self.assertIs(r.wsgi_request.ldap_caido, True)
                # para la página de entrar, el directorio no ha respondido
                self.assertContains(r, AVISO_CAIDO)
                self.assertNotIn('_auth_user_id', self.client.session)
        self.assertFalse(get_user_model().objects.filter(username='ana.gil').exists())

    def test_el_usuario_con_el_dominio(self):
        """Se entra con el usuario sin más (el login de la persona): con el dominio no se encuentra en el directorio y
        no sale una segunda cuenta para la misma persona."""
        for usuario in ('ana.gil@example.org', 'EXAMPLE\\ana.gil', 'example.org\\ana.gil'):
            with self.subTest(usuario=usuario):
                self.no_entra(usuario, CLAVES['ana.gil'])
        self.assertEqual(list(get_user_model().objects.values_list('username', flat=True)), ['admin'])

    def test_quien_sale_de_los_grupos(self):
        """No vuelve a entrar; la sesión que tenía abierta sigue sin preguntar al directorio en cada página (dura lo de
        siempre), y se corta desactivando la cuenta (test_una_cuenta_desactivada)."""
        cuenta = self.entra_bien('ana.gil')
        # el equipo de soporte, en el que está, sale de inventario-uso
        self.cambia_en_la_red(f'dn: {USO}\nchangetype: modify\ndelete: member\nmember: {SOPORTE}\n',
                              f'dn: {USO}\nchangetype: modify\nadd: member\nmember: {SOPORTE}\n')
        with mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa:
            self.assertEqual(self.client.get(reverse('maquinas:maquina_lista')).status_code, 200)
        inicializa.assert_not_called()
        self.no_entra('ana.gil', CLAVES['ana.gil'])
        cuenta.refresh_from_db()
        self.assertTrue(cuenta.is_active)


AVISO_CAIDO = ('No se ha podido consultar el directorio de la red (LDAP). Las cuentas locales del inventario sí pueden '
               'entrar; si la tuya es de la red, inténtalo en unos minutos o avisa al administrador.')
EN_LA_RED = 'Tu cuenta entra con tu usuario de la red: la contraseña se cambia en la red, no aquí.'


def sin_lo_que_cambia(html, usuario):
    """La página sin lo que cambia de una vez a otra (la clave del CSRF) ni el usuario que se ha escrito."""
    html = re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"', '', html)
    return html.replace(f'value="{usuario}"', 'value=""')


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class PaginaDeEntrar(TestCase):
    """La página de entrar con LDAP: dice que se entra con la cuenta de la red, avisa si el directorio no responde y
    nunca dice si el usuario existe ni en qué grupos está."""

    def test_sin_ldap(self):
        r = self.client.get(reverse('login'))
        self.assertNotContains(r, 'de la red')
        self.assertIs(r.context['ldap'], False)
        self.assertIs(r.context['ldap_caido'], False)

    def test_con_ldap(self):
        get_user_model().objects.create_user('rosa.local', password='clave-local-rosa')
        with con_ldap(sin_servidor()):
            r = self.client.get(reverse('login'))
        self.assertContains(r, '<p class="small text-secondary text-center mb-4">Entra con tu usuario y tu contraseña '
                               'de la red.</p>', html=True)
        self.assertIs(r.context['ldap'], True)
        self.assertIs(r.context['ldap_caido'], False)
        self.assertNotContains(r, 'alert-')

    def test_el_directorio_no_responde(self):
        """El mismo aviso con cualquier usuario, también con una cuenta local o un superusuario con la contraseña mal:
        la página no dice qué usuarios son cuentas locales. Con la suya, la cuenta local entra sin el directorio."""
        local = get_user_model().objects.create_user('rosa.local', password='clave-local-rosa')
        get_user_model().objects.create_superuser('jefa', '', 'clave-local-jefa')
        get_user_model().objects.create_superuser('pepe.jefe', '', None)
        paginas = {}
        with con_ldap(sin_servidor()):
            for usuario, clave in (('ana.gil', CLAVES['ana.gil']), ('nadie.nadie', 'prueba-nadie'),
                                   ('rosa.local', 'otra-clave'), ('ROSA.LOCAL', 'otra-clave'),
                                   ('jefa', 'otra-clave'), ('pepe.jefe', 'otra-clave')):
                with self.subTest(usuario=usuario):
                    with self.assertLogs('nucleo', 'WARNING'), self.assertLogs('django_auth_ldap', 'WARNING'):
                        r = self.client.post(reverse('login'), {'username': usuario, 'password': clave})
                    self.assertContains(r, f'<div class="alert alert-warning" role="alert">{AVISO_CAIDO}</div>',
                                        html=True)
                    self.assertNotContains(r, 'Usuario o contraseña incorrectos')
                    self.assertNotIn('_auth_user_id', self.client.session)
                    paginas[usuario] = sin_lo_que_cambia(r.content.decode(), usuario)
            self.assertEqual(len(set(paginas.values())), 1)
            # con la suya, la cuenta local entra igual, sin preguntar al directorio
            with mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa:
                r = self.client.post(reverse('login'), {'username': 'rosa.local', 'password': 'clave-local-rosa'})
            inicializa.assert_not_called()
        self.assertRedirects(r, reverse('inicio'), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session['_auth_user_id']), local.pk)

    @unittest.skipUnless(hay_slapd(), 'faltan slapd y ldap-utils (docs/contribuir.md)')
    def test_no_dice_si_existe(self):
        """eva.sanz está en el directorio, pero en ningún grupo de la lista: la página es la misma que con la contraseña
        mal, con un usuario que no existe o con el «admin» local (un superusuario) con la contraseña mal."""
        call_command('prepara_grupos', stdout=io.StringIO())
        get_user_model().objects.create_superuser('admin', '', 'clave-local-admin')
        paginas = {}
        with con_ldap(entorno(directorio())):
            for usuario, clave in (('eva.sanz', CLAVES['eva.sanz']), ('eva.sanz', 'prueba-mala'),
                                   ('luis.ortega', 'prueba-mala'), ('nadie.nadie', 'prueba-nadie'),
                                   ('admin', 'prueba-mala'), ('admin', CLAVES['admin'])):
                with self.subTest(usuario=usuario, clave=clave):
                    r = self.client.post(reverse('login'), {'username': usuario, 'password': clave})
                    self.assertContains(r, 'Usuario o contraseña incorrectos.')
                    self.assertNotIn('_auth_user_id', self.client.session)
                    paginas[usuario, clave] = sin_lo_que_cambia(r.content.decode(), usuario)
        self.assertEqual(len(set(paginas.values())), 1)
        pagina = next(iter(paginas.values()))
        for texto in ('contabilidad', 'inventario-uso', 'grupo', 'no existe', 'no está', AVISO_CAIDO):
            self.assertNotIn(texto, pagina)
        self.assertEqual(list(get_user_model().objects.values_list('username', flat=True)), ['admin'])


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class Contrasena(TestCase):
    """La contraseña de las cuentas de la red se cambia en la red: ni el enlace ni la página de cambiarla."""
    # contraseñas de usar y tirar, en variables (gitleaks toma por un secreto un texto suelto tras «password»)
    VIEJA, NUEVA = 'Prueba-de-antes-31', 'Prueba-de-ahora-47'

    @classmethod
    def setUpTestData(cls):
        call_command('prepara_grupos', stdout=io.StringIO())
        cls.red = get_user_model().objects.create_user('rosa.red', password=None)
        cls.local = get_user_model().objects.create_user('rosa.local', password=cls.VIEJA)
        for cuenta in (cls.red, cls.local):
            cuenta.groups.add(Group.objects.get(name='Uso diario'))

    def setUp(self):
        self.enterContext(con_ldap(sin_servidor()))

    def test_la_cuenta_de_la_red(self):
        self.client.force_login(self.red)
        r = self.client.get(reverse('inicio'))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'Cambiar mi contraseña')
        self.assertNotContains(r, f'href="{reverse("password_change")}"')
        datos = {'old_password': self.VIEJA, 'new_password1': self.NUEVA, 'new_password2': self.NUEVA}
        for metodo, argumentos in (('get', {}), ('post', datos)):
            with self.subTest(metodo):
                r = getattr(self.client, metodo)(reverse('password_change'), argumentos, follow=True)
                self.assertRedirects(r, reverse('inicio'))
                self.assertContains(r, EN_LA_RED)
                self.assertTemplateNotUsed(r, 'nucleo/contrasena.html')
        self.red.refresh_from_db()
        self.assertFalse(self.red.has_usable_password())

    def test_la_cuenta_local(self):
        self.client.force_login(self.local)
        r = self.client.get(reverse('inicio'))
        self.assertContains(r, f'href="{reverse("password_change")}"')
        r = self.client.get(reverse('password_change'))
        self.assertTemplateUsed(r, 'nucleo/contrasena.html')
        self.assertNotContains(r, EN_LA_RED)
        r = self.client.post(reverse('password_change'), {
            'old_password': self.VIEJA, 'new_password1': self.NUEVA, 'new_password2': self.NUEVA}, follow=True)
        self.assertTemplateUsed(r, 'nucleo/contrasena_hecha.html')
        self.local.refresh_from_db()
        self.assertTrue(self.local.check_password(self.NUEVA))

    def test_sin_ldap_no_cambia_nada(self):
        with self.settings(INVENTARIO_LDAP=False):
            self.client.force_login(self.red)
            self.assertContains(self.client.get(reverse('inicio')), f'href="{reverse("password_change")}"')
            self.assertTemplateUsed(self.client.get(reverse('password_change')), 'nucleo/contrasena.html')

    def test_sin_entrar(self):
        self.assertRedirects(self.client.get(reverse('password_change')),
                             f'{reverse("login")}?next={reverse("password_change")}', fetch_redirect_response=False)

    def test_el_filtro(self):
        from django.contrib.auth.models import AnonymousUser
        from django.template import Context, Template
        plantilla = Template('{% load inventario %}{{ cuenta|entra_con_ldap }}')
        for cuenta, entra in ((self.red, 'True'), (self.local, 'False'), (AnonymousUser(), 'False')):
            with self.subTest(cuenta=str(cuenta)):
                self.assertEqual(plantilla.render(Context({'cuenta': cuenta})), entra)


@unittest.skipUnless(hay_slapd(), 'faltan slapd y ldap-utils (docs/contribuir.md)')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class CuentaDeLaPersona(EnElDirectorio, TestCase):
    """La cuenta que se crea al entrar por primera vez con LDAP se enlaza sola con su persona por el login
    (personas/cuentas.py), sin código propio: django-auth-ldap la guarda una vez al crearla."""

    def test_la_primera_entrada_la_enlaza(self):
        ana = Contacto.objects.create(nombre='Ana María Gil', login='ana.gil', correo='ana.maria@example.org')
        cuenta = self.entra_bien('ana.gil')
        ana.refresh_from_db()
        self.assertEqual(ana.cuenta, cuenta)
        # LDAP rellena el nombre y el correo de la cuenta, no los de la persona
        self.assertEqual((cuenta.first_name, cuenta.last_name, cuenta.email), ('Ana', 'Gil', 'ana.gil@example.org'))
        self.assertEqual((ana.nombre, ana.correo), ('Ana María Gil', 'ana.maria@example.org'))
        # en las siguientes, la misma cuenta y la misma persona
        self.assertEqual(self.entra_bien('Ana.Gil', CLAVES['ana.gil']), cuenta)
        ana.refresh_from_db()
        self.assertEqual(ana.cuenta, cuenta)

    def test_una_persona_dada_de_alta_despues(self):
        cuenta = self.entra_bien('ana.gil')
        self.assertFalse(Contacto.objects.filter(cuenta=cuenta).exists())
        ana = Contacto.objects.create(nombre='Ana Gil', login='ana.gil')
        self.assertEqual(ana.cuenta, cuenta)

    def test_un_desenlace_a_mano_se_respeta(self):
        ana = Contacto.objects.create(nombre='Ana Gil', login='ana.gil')
        cuenta = self.entra_bien('ana.gil')
        ana.refresh_from_db()
        self.assertEqual(ana.cuenta, cuenta)
        # quien gestiona las cuentas la quita en el formulario de la persona (lo que hace ContactoFormulario)
        ana.cuenta, ana.cuenta_a_mano = None, True
        ana.save()
        self.assertEqual(self.entra_bien('ana.gil'), cuenta)
        ana.refresh_from_db()
        self.assertIsNone(ana.cuenta)
        self.assertEqual(get_user_model().objects.filter(username__iexact='ana.gil').count(), 1)

    def test_no_se_le_da_a_quien_ya_tiene_otra(self):
        otra = get_user_model().objects.create_user('agil.local', password='clave-local-agil')
        ana = Contacto.objects.create(nombre='Ana Gil', login='ana.gil', cuenta=otra)
        cuenta = self.entra_bien('ana.gil')
        self.assertNotEqual(cuenta, otra)
        ana.refresh_from_db()
        self.assertEqual(ana.cuenta, otra)
        self.assertFalse(Contacto.objects.filter(cuenta=cuenta).exists())


SOLO_LECTURA = ('La cuenta de búsqueda tiene que ser de solo lectura: sin permisos de escritura en el directorio '
                '(docs/guia/ldap.md)')


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
class PruebaLdapSinServidor(TestCase):
    """manage.py prueba_ldap sin LDAP activo y con el servidor parado."""

    def test_sin_ldap(self):
        with self.assertRaises(CommandError) as error:
            call_command('prueba_ldap', stdout=io.StringIO())
        self.assertEqual(str(error.exception),
                         'LDAP no está activado (INVENTARIO_LDAP=1 en el .env; docs/guia/ldap.md)')
        with self.assertRaises(CommandError):
            call_command('prueba_ldap', 'ana.gil', stdout=io.StringIO())

    def test_el_servidor_no_responde(self):
        with con_ldap(sin_servidor()):
            for argumentos in ((), ('ana.gil',)):
                with self.subTest(argumentos=argumentos), self.assertRaises(CommandError) as error:
                    call_command('prueba_ldap', *argumentos, stdout=io.StringIO())
                mensaje = str(error.exception)
                self.assertIn('SERVER_DOWN', mensaje)
                self.assertIn('INVENTARIO_LDAP_SERVIDOR', mensaje)
                self.assertNotIn(CLAVE, mensaje)


@unittest.skipUnless(hay_slapd(), 'faltan slapd y ldap-utils (docs/contribuir.md)')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class PruebaLdap(EnElDirectorio, TestCase):
    """manage.py prueba_ldap con el directorio de pruebas: comprueba sin crear ni cambiar cuentas."""

    def prueba(self, *argumentos):
        salida = io.StringIO()
        call_command('prueba_ldap', *argumentos, stdout=salida)
        texto = salida.getvalue()
        self.assertEqual(texto.splitlines()[-1], SOLO_LECTURA)
        return texto

    def no_puede(self, usuario, motivo):
        salida = io.StringIO()
        with self.assertRaises(SystemExit) as fin:
            call_command('prueba_ldap', usuario, stdout=salida)
        self.assertEqual(fin.exception.code, 1)
        texto = salida.getvalue()
        self.assertIn('Puede entrar: no\n', texto)
        motivos = texto.split('Puede entrar: no\n')[1].splitlines()[:-1]
        self.assertEqual(motivos, [f'- {motivo}'], texto)
        self.assertEqual(texto.splitlines()[-1], SOLO_LECTURA)
        return texto

    def test_sin_usuario(self):
        texto = self.prueba()
        self.assertIn(f'Servidor: {self.directorio.ldap_uri}\n', texto)
        self.assertRegex(texto, r'- Conecta con StartTLS \(TLS[^)]*\) y el certificado del servidor vale')
        self.assertIn(self.directorio.cafile, texto)
        self.assertIn(f'- La cuenta de búsqueda {LECTOR} entra.', texto)
        for nombre, dn in (('Uso diario', USO), ('Solo lectura', LECTURA)):
            self.assertIn(f'- «{nombre}»: existe en el inventario.\n'
                          f'  · {dn}: existe en el directorio y está dentro de INVENTARIO_LDAP_BASE_GRUPOS.', texto)
        self.assertIn('Todo en orden.', texto)

    def test_con_ldaps(self):
        with con_ldap(entorno(self.directorio, INVENTARIO_LDAP_SERVIDOR=self.directorio.ldaps_uri,
                              INVENTARIO_LDAP_STARTTLS='')):
            self.assertIn('- Conecta con LDAPS (TLS', self.prueba())
            self.assertIn('Puede entrar: sí', self.prueba('ana.gil'))

    def test_los_grupos_que_revisar(self):
        no_existe = f'cn=no-existe,{GRUPOS}'
        with con_ldap(entorno(self.directorio, INVENTARIO_LDAP_GRUPOS=f'Uso diario: {USO} | Grupo inventado: '
                                                                       f'{no_existe} | Solo lectura: {LECTOR}')):
            texto = self.prueba()
        self.assertIn(f'  · {USO}: existe en el directorio y está dentro de INVENTARIO_LDAP_BASE_GRUPOS.', texto)
        self.assertIn('- «Grupo inventado»: no existe en el inventario (o hay varios que solo cambian en mayúsculas). '
                      'Créalo en Administración (LDAP no lo crea)', texto)
        self.assertIn(f'  · {no_existe}: no existe en el directorio', texto)
        self.assertIn(f'  · {LECTOR}: existe en el directorio, pero no es del tipo de INVENTARIO_LDAP_TIPO_GRUPOS (no '
                      f'cumple (objectClass=groupOfNames)); está fuera de INVENTARIO_LDAP_BASE_GRUPOS', texto)
        self.assertIn('Hay 3 cosas que revisar.', texto)
        self.assertFalse(Group.objects.filter(name__iexact='Grupo inventado').exists())

    def test_puede_entrar(self):
        Contacto.objects.create(nombre='Ana Gil', login='ana.gil')
        texto = self.prueba('ana.gil')
        for linea in (f'- En el directorio: {persona("ana.gil").lower()}',
                      '- Nombre: Ana Gil',
                      '- Correo: ana.gil@example.org',
                      f'- Grupos de la red: {SOPORTE.lower()}; {USO.lower()}',
                      '- Grupos del inventario que le daría LDAP: Uso diario',
                      '- Cuenta en el inventario: ninguna: se crearía al entrar, sin contraseña del inventario, y se '
                      'enlazaría con la persona «ana.gil · Ana Gil»',
                      'Puede entrar: sí'):
            self.assertIn(f'{linea}\n', texto)
        self.assertNotIn('Puede entrar: no', texto)

    def test_no_pueden(self):
        texto = self.no_puede('eva.sanz', 'no está en ningún grupo de la red de INVENTARIO_LDAP_GRUPOS')
        self.assertIn('- Grupos de la red: cn=contabilidad,ou=grupos,dc=example,dc=org\n', texto)
        self.assertIn('- Grupos del inventario que le daría LDAP: ninguno\n', texto)
        texto = self.no_puede('admin', 'hay una cuenta local con contraseña del inventario o un superusuario con ese '
                                       'usuario: entra con la contraseña del inventario, nunca con la de la red')
        self.assertIn('- Cuenta en el inventario: admin (superusuario)\n', texto)
        self.no_puede('ADMIN', 'hay una cuenta local con contraseña del inventario o un superusuario con ese usuario: '
                               'entra con la contraseña del inventario, nunca con la de la red')
        no_esta = ('no está en el directorio con ese filtro (INVENTARIO_LDAP_FILTRO, debajo de INVENTARIO_LDAP_BASE), '
                   'o el filtro da más de una entrada')
        texto = self.no_puede('nadie.nadie', no_esta)
        self.assertIn(f'- En el directorio: no está con el filtro (uid=%(user)s) debajo de {PERSONAS}.', texto)
        # con el dominio no se encuentra: se escribe el usuario sin más
        self.no_puede('ana.gil@example.org', no_esta)

    def test_una_cuenta_desactivada_y_sin_cuentas(self):
        get_user_model().objects.create_user('ana.gil', password=None, is_active=False)
        texto = self.no_puede('ana.gil', 'su cuenta está desactivada en Administración')
        self.assertIn('- Cuenta en el inventario: ana.gil (de la red, sin contraseña del inventario, desactivada)\n',
                      texto)
        get_user_model().objects.all().delete()
        self.no_puede('ana.gil', 'todavía no hay ninguna cuenta en el inventario: LDAP no deja entrar a nadie hasta '
                                 'que exista la primera (la de administrador)')

    def test_no_crea_ni_cambia_ninguna_cuenta(self):
        luis = get_user_model().objects.create_user('luis.ortega', password=None, first_name='Luisito')
        Contacto.objects.create(nombre='Luis Ortega', login='luis.ortega')
        antes = list(get_user_model().objects.order_by('pk').values())
        with mock.patch('django_auth_ldap.backend._LDAPUser._get_or_create_user', side_effect=AssertionError) as crea:
            texto = self.prueba('luis.ortega')
            self.prueba('ana.gil')
            self.prueba()
        crea.assert_not_called()
        self.assertIn('- Grupos del inventario que le daría LDAP: Solo lectura\n', texto)
        self.assertIn('- Cuenta en el inventario: luis.ortega (de la red, sin contraseña del inventario, de la persona '
                      '«luis.ortega · Luis Ortega»)\n', texto)
        self.assertEqual(list(get_user_model().objects.order_by('pk').values()), antes)
        self.assertEqual(self.grupos(luis), [])

    def test_la_clave_de_la_cuenta_de_busqueda_mal(self):
        with con_ldap(entorno(self.directorio, INVENTARIO_LDAP_CLAVE=CLAVE)):
            for argumentos in ((), ('ana.gil',)):
                with self.subTest(argumentos=argumentos), self.assertRaises(CommandError) as error:
                    call_command('prueba_ldap', *argumentos, stdout=io.StringIO())
                mensaje = str(error.exception)
                self.assertIn('INVALID_CREDENTIALS', mensaje)
                self.assertIn('INVENTARIO_LDAP_CLAVE', mensaje)
                self.assertNotIn(CLAVE, mensaje)


class SoloLectura(SimpleTestCase):
    """Ni la aplicación ni su servidor cambian nada en los demás equipos («Solo lectura hacia los demás
    equipos»): hacia el directorio LDAP, solo buscar y comparar, con una cuenta de búsqueda de solo lectura. Ningún
    fichero de código del repositorio (Python, scripts, plantillas, la configuración del servidor y del pipeline, el
    Dockerfile) usa las operaciones de escritura de python-ldap (add, modify, delete, rename, modrdn y passwd, con _s,
    _ext y _ext_s) ni las herramientas que escriben (ldapadd, ldapmodify, ldapdelete, ldapmodrdn y ldappasswd).

    Fuera quedan esta prueba (las nombra) y nucleo/pruebas_ldap.py, que prepara y cambia el slapd de pruebas en
    127.0.0.1, como escaner/tests_seguridad.SoloLectura con SNMP."""
    ESCRIBEN = re.compile(r'\b(?:(?:add|modify|delete|rename|modrdn|passwd)(?:_s|_ext|_ext_s)|modrdn'
                          r'|ldap(?:add|modify|delete|modrdn|passwd))\b', re.IGNORECASE)
    # lo que se usa del directorio: buscar, comparar y entrar
    LEEN = {'search_s', 'search_ext_s', 'compare_s', 'compare_ext_s', 'simple_bind_s', 'start_tls_s', 'whoami_s',
            'unbind_s'}
    CODIGO = {'.py', '.sh', '.html', '.js', '.yml', '.yaml', '.toml', '.cfg', '.ini', '.conf', '.service', '.timer',
              '.txt', '.properties'}
    SIN_MIRAR = {'.git', '__pycache__', 'node_modules', 'venv', '.venv'}

    def ficheros(self):
        raiz = Path(settings.BASE_DIR)
        fuera = {Path(__file__).resolve(), (raiz / 'nucleo' / 'pruebas_ldap.py').resolve()}
        for carpeta, subcarpetas, nombres in os.walk(raiz):
            subcarpetas[:] = [c for c in subcarpetas if c not in self.SIN_MIRAR]
            for nombre in nombres:
                ruta = Path(carpeta) / nombre
                if (ruta.suffix in self.CODIGO or nombre.startswith('Dockerfile')) and ruta.resolve() not in fuera:
                    yield ruta

    def test_nada_escribe_en_el_directorio(self):
        raiz = Path(settings.BASE_DIR)
        ficheros = list(self.ficheros())
        # mira de verdad el repositorio
        for ruta in (('nucleo', 'entrada_ldap.py'), ('nucleo', 'management', 'commands', 'prueba_ldap.py'),
                     ('config', 'ajustes_ldap.py'), ('Dockerfile',), ('docker', 'local', 'pipeline.sh'),
                     ('.github', 'workflows', 'pipeline.yml')):
            self.assertIn(raiz.joinpath(*ruta), ficheros)
        self.assertNotIn(raiz / 'nucleo' / 'pruebas_ldap.py', ficheros)
        escriben = [f'{ruta.relative_to(raiz)}:{n}: {linea.strip()}' for ruta in ficheros
                    for n, linea in enumerate(ruta.read_text(errors='replace').splitlines(), start=1)
                    if self.ESCRIBEN.search(linea)]
        self.assertEqual(escriben, [])

    def test_la_expresion(self):
        for escribe in ('conexion.modify_s(dn, cambios)', 'c.add_ext_s(dn, modlist)', 'ldappasswd -x -D cn=admin',
                        'c.delete_s(dn)', 'c.modrdn_s(dn, rdn)', 'c.rename_s(dn, rdn)', 'c.passwd_s(dn, a, b)',
                        'c.modify_ext(dn, m)', 'ldapadd -f datos.ldif', 'ldapmodify -H ldaps://dc1.example.org',
                        'ldapdelete', 'ldapmodrdn', 'c.modrdn(dn, rdn)'):
            self.assertRegex(escribe, self.ESCRIBEN)
        for lee in ('c.search_s(base, ldap.SCOPE_SUBTREE)', 'c.simple_bind_s(dn, clave)', 'apt-get install ldap-utils',
                    'ldapwhoami -x', 'c.search_ext_s(', 'c.compare_s(', 'c.start_tls_s()', 'cuenta.groups.add(grupo)',
                    'qs.delete()', 'os.rename(a, b)', '/etc/passwd', 'slapadd -l datos.ldif', 'delete_s3'):
            self.assertNotRegex(lee, self.ESCRIBEN)

    # las llamadas con el nombre de una operación de python-ldap que escribe pero que no son a una conexión: los grupos
    # de la cuenta (Django) y un conjunto de Python
    NO_SON_DEL_DIRECTORIO = {'cuenta.groups.add', 'esquemas.add'}

    @staticmethod
    def llamada(texto):
        """«a.b.c(» → ('a.b', '.', 'c')."""
        return texto[:-1].rpartition('.')

    @unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
    def test_la_aplicacion_solo_busca_y_compara(self):
        """Las operaciones de python-ldap que llama la aplicación: solo las que leen (django-auth-ldap también solo
        busca, compara y entra). Con todas las de SimpleLDAPObject, también las asíncronas sin _s (add, modify, delete,
        rename, modrdn, passwd, extop), que la expresión de arriba no puede mirar en todo el repositorio."""
        from ldap.ldapobject import SimpleLDAPObject
        operaciones = {n for n in dir(SimpleLDAPObject) if not n.startswith('_')}
        self.assertLessEqual(set(ESCRITURAS_LDAP), operaciones)
        raiz = Path(settings.BASE_DIR)
        usadas, escriben = set(), []
        for ruta in (raiz / 'nucleo' / 'entrada_ldap.py', raiz / 'config' / 'ajustes_ldap.py',
                     raiz / 'nucleo' / 'management' / 'commands' / 'prueba_ldap.py'):
            for objeto, _, operacion in map(self.llamada, re.findall(r'\b\w+(?:\.\w+)*\(', ruta.read_text())):
                if operacion not in operaciones:
                    continue
                if operacion in ESCRITURAS_LDAP and f'{objeto}.{operacion}' not in self.NO_SON_DEL_DIRECTORIO:
                    escriben.append(f'{ruta.name}: {objeto}.{operacion}(')
                elif operacion not in ESCRITURAS_LDAP:
                    usadas.add(operacion)
        self.assertEqual(escriben, [])
        self.assertIn('search_s', usadas)
        self.assertLessEqual(usadas & {n for n in operaciones if n.endswith('_s')}, self.LEEN)

    @unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
    def test_las_asincronas_tambien(self):
        """La comprobación de arriba ve las operaciones sin _s, y no las confunde con los grupos de Django."""
        from ldap.ldapobject import SimpleLDAPObject
        operaciones = {n for n in dir(SimpleLDAPObject) if not n.startswith('_')}
        for escribe, sale in (('conexion.add(dn, modlist)', 'conexion.add'), ('c.modify(dn, m)', 'c.modify'),
                              ('self.c.delete(dn)', 'self.c.delete'), ('c.rename(dn, rdn)', 'c.rename'),
                              ('c.passwd(dn, a, b)', 'c.passwd'), ('c.extop(peticion)', 'c.extop')):
            with self.subTest(escribe):
                objeto, _, operacion = self.llamada(re.findall(r'\b\w+(?:\.\w+)*\(', escribe)[0])
                self.assertIn(operacion, operaciones)
                self.assertIn(operacion, ESCRITURAS_LDAP)
                self.assertEqual(f'{objeto}.{operacion}', sale)
        self.assertEqual([self.llamada(t) for t in re.findall(r'\b\w+(?:\.\w+)*\(', 'cuenta.groups.add(*poner)')],
                         [('cuenta.groups', '.', 'add')])


class PrimerosPasos(TestCase):
    """El paso de las cuentas de Inicio dice cómo entran los compañeros, con LDAP o sin él."""

    def paso(self):
        from nucleo.primeros_pasos import pasos
        return next(p for p in pasos() if p['titulo'] == 'Las cuentas de tus compañeros')

    def test_sin_ldap(self):
        self.assertEqual(self.paso()['texto'], 'En Administración → Usuarios, cada una con su grupo de permisos: «Solo '
                                               'lectura» o «Uso diario».')

    def test_con_ldap(self):
        with self.settings(INVENTARIO_LDAP=True):
            paso = self.paso()
        self.assertEqual(paso['texto'], 'Con LDAP, cada compañero entra con su usuario de la red y su cuenta se crea '
                                        'sola, con los grupos de INVENTARIO_LDAP_GRUPOS.')
        self.assertEqual(paso['url'], reverse('admin:auth_user_changelist'))
