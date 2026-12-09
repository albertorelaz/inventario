"""
La entrada con las cuentas del dominio (Directorio Activo u otro LDAP), configurada en Ajustes → Dominio
(nucleo.Dominio): lo que se comprueba de lo escrito y los ajustes de django-auth-ldap que salen de ahí
(nucleo/dominio.py), la convivencia con las cuentas locales (nucleo/entrada_dominio.py y nucleo/entrada_ldap.py),
«Solo lectura» al entrar por primera vez y el permiso de edición que da la administración, la página de Ajustes →
Dominio con «Probar conexión» (nucleo/ajustes_dominio.py), la página de entrar, la contraseña de las cuentas del
dominio, la persona de cada cuenta, manage.py prueba_ldap y la solo lectura hacia el directorio.

- Configuracion y SinDominio: sin servidor (SinDominio, también en otro proceso, como el descubrimiento o el proceso de
  tareas).
- Simulado, PaginaDeEntrar, Contrasena, PaginaDelDominio y PruebaLdapSinServidor: sin servidor, con django-auth-ldap
  parcheado o un servidor que no responde.
- ConDirectorio, CuentaDeLaPersona, ProbarConexion y PruebaLdap: con un slapd de verdad en 127.0.0.1
  (nucleo/pruebas_ldap.py), con StartTLS y LDAPS. En el PC hacen falta slapd y ldap-utils (docs/contribuir.md); sin
  ellos se saltan.
- EntraConLdap, SoloLectura y PrimerosPasos: sin python-ldap.
"""
import contextlib
import datetime
import importlib.util
import io
import os
import re
import socket
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from django.apps import apps
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from nucleo import dominio as configuracion
from nucleo.models import Dominio, TipoDirectorio
from nucleo.pruebas_ldap import (CLAVES, ENTRADA, LECTOR, MODELO, PERSONAS, SUFIJO, Directorio, con_ldap, hay_slapd,
                                 pon_dominio)
from personas.models import Contacto

HAY_LDAP = importlib.util.find_spec('ldap') is not None
# la contraseña de la cuenta de búsqueda en las pruebas sin servidor: ningún mensaje la enseña
CLAVE = 'prueba-no-se-ve'
SIN_LDAP = AssertionError('se ha hablado con el servidor LDAP')
# las operaciones de python-ldap que escriben en el directorio (las de ldap.ldapobject.SimpleLDAPObject)
ESCRITURAS_LDAP = ('add', 'add_s', 'add_ext', 'add_ext_s', 'modify', 'modify_s', 'modify_ext', 'modify_ext_s', 'delete',
                   'delete_s', 'delete_ext', 'delete_ext_s', 'rename', 'rename_s', 'modrdn', 'modrdn_s', 'passwd',
                   'passwd_s', 'extop', 'extop_s')
HTMX = {'HX-Request': 'true'}
# otra clave de cifrado del servidor: con ella no se lee la contraseña guardada con la de las pruebas
OTRA_CLAVE_CIFRADO = 'otra-clave-de-cifrado-del-servidor-0123'
AVISO_CAIDO = ('No se ha podido consultar el directorio del dominio. Las cuentas locales del inventario sí pueden '
               'entrar; si la tuya es del dominio, inténtalo en unos minutos o avisa al administrador.')
EN_EL_DOMINIO = 'Tu cuenta entra con tu usuario del dominio: la contraseña se cambia en el dominio, no aquí.'
# lo último que dice manage.py prueba_ldap
SOLO_LECTURA = ('La cuenta de búsqueda tiene que ser de solo lectura: sin permisos de escritura en el directorio '
                '(docs/guia/ldap.md)')
NUEVA = ('Puede entrar con su contraseña del dominio. Todavía no tiene cuenta en el inventario: se creará la primera '
         'vez que entre, en «Solo lectura».')
LOCAL = ('Hay una cuenta local con ese usuario (con contraseña del inventario, o superusuario): entra con la '
         'contraseña del inventario, nunca con la del dominio.')
OTRO_DESTINO = ('Has cambiado los servidores o el certificado: vuelve a escribir la contraseña. La guardada solo se '
                'manda adonde se guardó.')


def puerto_libre():
    """Un puerto de 127.0.0.1 en el que no escucha nadie (una conexión se rechaza al momento)."""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def sin_servidor(**cambios):
    """Guarda en Ajustes → Dominio un dominio activado con el servidor en un puerto cerrado de 127.0.0.1 (StartTLS), las
    CA del sistema y la cuenta de búsqueda con la contraseña CLAVE. `cambios` cambia campos; clave=, la contraseña.
    Hace falta con_ldap() (la contraseña se guarda cifrada)."""
    valores = {'activo': True, 'tipo': TipoDirectorio.OPENLDAP, 'servidores': f'ldap://127.0.0.1:{puerto_libre()}',
               'base': PERSONAS, 'cuenta': LECTOR, 'ca': '', 'filtro': '', **cambios}
    clave = valores.pop('clave', CLAVE)
    dominio = Dominio.actual()
    for campo, valor in valores.items():
        setattr(dominio, campo, valor)
    dominio.pon_clave(clave if dominio.cuenta else '')
    dominio.save()
    return dominio


def _clave_ec():
    from cryptography.hazmat.primitives.asymmetric import ec
    return ec.generate_private_key(ec.SECP256R1())


def un_certificado(nombre='CA de pruebas', dias=365):
    """El certificado (autofirmado, en PEM) de una CA inventada, hecho al momento: ninguna clave en el repositorio."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID
    clave = _clave_ec()
    sujeto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nombre)])
    ahora = datetime.datetime.now(datetime.UTC)
    certificado = (x509.CertificateBuilder().subject_name(sujeto).issuer_name(sujeto).public_key(clave.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(ahora)
                   .not_valid_after(ahora + datetime.timedelta(days=dias)).sign(clave, hashes.SHA256()))
    return certificado.public_bytes(serialization.Encoding.PEM).decode('ascii').strip()


def una_clave_privada():
    """Una clave privada en PEM, hecha al momento (lo que no se puede pegar como CA)."""
    from cryptography.hazmat.primitives import serialization
    return _clave_ec().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption()).decode('ascii').strip()


@contextlib.contextmanager
def sin_el_modulo(nombre):
    """Como si `nombre` no se pudiera importar (lo que pasaría sin python-ldap): solo cambia esa entrada de
    sys.modules y la deja como estaba."""
    habia, antes = nombre in sys.modules, sys.modules.get(nombre)
    sys.modules[nombre] = None
    try:
        yield
    finally:
        if habia:
            sys.modules[nombre] = antes
        else:
            sys.modules.pop(nombre, None)


def grupos(cuenta):
    return sorted(cuenta.groups.values_list('name', flat=True))


def persona(uid):
    return f'uid={uid},{PERSONAS}'


# ---------------------------------------------------------------------------------------------- sin servidor

@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
class Configuracion(SimpleTestCase):
    """nucleo/dominio.py: lo que se comprueba de lo escrito en Ajustes → Dominio y los ajustes de django-auth-ldap que
    salen de ahí."""

    def directorio_activo(self, **cambios):
        return Dominio(**{'activo': True, 'tipo': TipoDirectorio.DIRECTORIO_ACTIVO,
                          'servidores': 'ldaps://dc1.example.org ldaps://dc2.example.org', 'base': 'DC=example,DC=org',
                          'cuenta': 'lector-inventario@example.org', **cambios})

    def test_servidores(self):
        for texto, sale in (
                ('dc1.example.org', (['ldaps://dc1.example.org'], False)),
                ('  ldaps://DC1.Example.org:636/  dc2.example.org dc1.example.org:636 ',
                 (['ldaps://dc1.example.org:636', 'ldaps://dc2.example.org'], False)),
                # ldap://, siempre con StartTLS
                ('ldap://ldap.example.org ldap://192.0.2.10:3389',
                 (['ldap://ldap.example.org', 'ldap://192.0.2.10:3389'], True)),
                ('ldaps://[2001:db8::10]', (['ldaps://[2001:db8::10]'], False)),
                ('', ([], False))):
            with self.subTest(texto):
                self.assertEqual(configuracion.servidores(texto), sale)
        no_es = '«{}» no es un servidor (por ejemplo, ldaps://dc1.example.org).'.format
        for texto, error in (
                ('http://dc1.example.org', '«http://dc1.example.org» no empieza por ldaps:// ni por ldap://.'),
                ('ldaps://dc1.example.org:0', '«ldaps://dc1.example.org:0»: el puerto tiene que ser un número de 1 a '
                                              '65535.'),
                ('ldaps://dc1.example.org:', '«ldaps://dc1.example.org:»: el puerto tiene que ser un número de 1 a '
                                             '65535.'),
                ('ldaps://dc1.example.org:70000',
                 '«ldaps://dc1.example.org:70000» no es un servidor, o su puerto no es un número de 1 a 65535.'),
                ('ldaps://dc1.example.org/dc=example,dc=org', no_es('ldaps://dc1.example.org/dc=example,dc=org')),
                ('ldaps://lector@dc1.example.org', no_es('ldaps://lector@dc1.example.org')),
                ('ldaps://-dc1.example.org', no_es('ldaps://-dc1.example.org')),
                ('ldaps://dc1.example.org?x', no_es('ldaps://dc1.example.org?x')),
                ('ldaps://dc1.example.org ldap://dc2.example.org', 'Tienen que ser todos ldaps:// o todos ldap:// (con '
                                                                   'StartTLS).'),
                (' '.join(f'dc{n}.example.org' for n in range(1, 6)), 'Como mucho 4 servidores.')):
            with self.subTest(texto), self.assertRaises(ValidationError) as fallo:
                configuracion.servidores(texto)
            self.assertEqual(fallo.exception.messages, [error])

    def test_dn(self):
        self.assertEqual(configuracion.dn(' DC=Example, DC=org '), 'DC=Example,DC=org')
        self.assertEqual(configuracion.dn(PERSONAS), PERSONAS)
        for texto in ('example.org', '', '   ', '=example'):
            with self.subTest(texto), self.assertRaises(ValidationError) as fallo:
                configuracion.dn(texto)
            self.assertEqual(fallo.exception.messages,
                             [f'«{texto.strip()}» no es un DN (por ejemplo, dc=example,dc=org).'])

    def test_certificados(self):
        pem = un_certificado('CA de pruebas', dias=30)
        [(nombre, caduca)] = configuracion.certificados(pem)
        self.assertEqual(nombre, 'CN=CA de pruebas')
        self.assertAlmostEqual(caduca, datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=30),
                               delta=datetime.timedelta(minutes=5))
        # la CA y una intermedia
        self.assertEqual(len(configuracion.certificados(f'{pem}\n{un_certificado("Intermedia")}')), 2)
        for texto, error in (
                ('hola', 'No es un certificado en PEM: empieza por -----BEGIN CERTIFICATE-----.'),
                ('-----BEGIN CERTIFICATE-----\nno-es-un-certificado\n-----END CERTIFICATE-----',
                 'No es un certificado en PEM que se pueda leer: cópialo entero, desde -----BEGIN CERTIFICATE----- '
                 'hasta -----END CERTIFICATE-----.'),
                (f'{pem}\n{una_clave_privada()}', 'Eso lleva una clave privada: pega solo el certificado de la CA. La '
                                                  'clave privada no se le da a nadie.')):
            with self.subTest(texto[:20]), self.assertRaises(ValidationError) as fallo:
                configuracion.certificados(texto)
            self.assertEqual(fallo.exception.messages, [error])

    def test_filtro(self):
        for texto in ('(uid=%(user)s)', '(&(objectClass=person)(sAMAccountName=%(user)s))',
                      '(&(uid=%(user)s)(description=100%%))'):
            with self.subTest(texto):
                configuracion.comprueba_filtro(texto)
        porcentaje = 'Un «%» que no es el de %(user)s se escribe «%%».'
        for texto, error in (('uid=%(user)s', 'Un filtro va entre paréntesis: (uid=%(user)s).'),
                             ('(uid=ana.gil)',
                              'Tiene que llevar %(user)s, que es el usuario que se escribe al entrar.'),
                             ('(&(uid=%(user)s)(description=100%))', porcentaje),
                             ('(&(uid=%(user)s)(cn=%(nombre)s))', porcentaje)):
            with self.subTest(texto), self.assertRaises(ValidationError) as fallo:
                configuracion.comprueba_filtro(texto)
            self.assertEqual(fallo.exception.messages, [error])
        self.assertEqual(configuracion.filtro(self.directorio_activo()), '(sAMAccountName=%(user)s)')
        self.assertEqual(configuracion.filtro(Dominio(tipo=TipoDirectorio.OPENLDAP)), '(uid=%(user)s)')
        self.assertEqual(configuracion.filtro(Dominio(tipo=TipoDirectorio.OPENLDAP, filtro='(cn=%(user)s)')),
                         '(cn=%(user)s)')

    def test_directorio_activo(self):
        import ldap
        ajustes = configuracion.ajustes_ldap(self.directorio_activo(), CLAVE)
        self.assertEqual(ajustes['SERVER_URI'], 'ldaps://dc1.example.org ldaps://dc2.example.org')
        self.assertIs(ajustes['START_TLS'], False)
        self.assertEqual((ajustes['BIND_DN'], ajustes['BIND_PASSWORD']), ('lector-inventario@example.org', CLAVE))
        busqueda = ajustes['USER_SEARCH']
        self.assertEqual((busqueda.base_dn, busqueda.scope, busqueda.filterstr),
                         ('DC=example,DC=org', ldap.SCOPE_SUBTREE, '(sAMAccountName=%(user)s)'))
        self.assertEqual(ajustes['USER_ATTR_MAP'], {'first_name': 'givenName', 'last_name': 'sn', 'email': 'mail'})
        self.assertIs(ajustes['ALWAYS_UPDATE_USER'], True)
        self.assertEqual(ajustes['CACHE_TIMEOUT'], 0)
        opciones = ajustes['CONNECTION_OPTIONS']
        self.assertEqual(opciones[ldap.OPT_X_TLS_REQUIRE_CERT], ldap.OPT_X_TLS_DEMAND)
        self.assertEqual(opciones[ldap.OPT_X_TLS_PROTOCOL_MIN], ldap.OPT_X_TLS_PROTOCOL_TLS1_2)
        self.assertEqual(opciones[ldap.OPT_X_TLS_CACERTFILE], configuracion.CA_DEL_SISTEMA)
        self.assertEqual(opciones[ldap.OPT_REFERRALS], 0)
        # la última: hace que las de TLS valgan para cada conexión
        self.assertEqual(list(opciones)[-1], ldap.OPT_X_TLS_NEWCTX)

    def test_openldap_con_starttls_su_ca_y_sin_cuenta(self):
        import ldap
        pem = un_certificado()
        ajustes = configuracion.ajustes_ldap(Dominio(tipo=TipoDirectorio.OPENLDAP, servidores='ldap://ldap.example.org',
                                                     base=PERSONAS, cuenta='', ca=pem), CLAVE)
        self.assertIs(ajustes['START_TLS'], True)
        # sin cuenta de búsqueda, se busca sin entrar (y la contraseña no va a ningún sitio)
        self.assertEqual((ajustes['BIND_DN'], ajustes['BIND_PASSWORD']), ('', ''))
        self.assertEqual(ajustes['USER_SEARCH'].filterstr, '(uid=%(user)s)')
        ruta = ajustes['CONNECTION_OPTIONS'][ldap.OPT_X_TLS_CACERTFILE]
        self.assertEqual(Path(ruta).read_text(encoding='ascii'), f'{pem}\n')
        # la misma CA, el mismo fichero; otra, otro
        self.assertEqual(configuracion.ruta_ca(pem), ruta)
        self.assertNotEqual(configuracion.ruta_ca(un_certificado()), ruta)
        with self.assertRaises(ValidationError):
            configuracion.ajustes_ldap(self.directorio_activo(servidores='http://dc1.example.org'), CLAVE)

    def test_lo_que_no_se_pone(self):
        """Ni los grupos ni los permisos del directorio: los permisos salen solo de los grupos del inventario."""
        from django_auth_ldap.config import LDAPSettings

        from nucleo.entrada_ldap import EntradaLDAP
        dados = configuracion.ajustes_ldap(self.directorio_activo(), CLAVE)
        self.assertLessEqual(set(dados), set(LDAPSettings.defaults))            # todos son de django-auth-ldap
        ajustes = LDAPSettings(EntradaLDAP.settings_prefix, dados)
        for nombre in ('GROUP_TYPE', 'GROUP_SEARCH', 'REQUIRE_GROUP', 'DENY_GROUP', 'MIRROR_GROUPS',
                       'MIRROR_GROUPS_EXCEPT', 'USER_DN_TEMPLATE'):
            with self.subTest(nombre):
                self.assertIsNone(getattr(ajustes, nombre))
        for nombre in ('FIND_GROUP_PERMS', 'AUTHORIZE_ALL_USERS', 'PERMIT_EMPTY_PASSWORD',
                       'BIND_AS_AUTHENTICATING_USER', 'NO_NEW_USERS'):
            with self.subTest(nombre):
                self.assertIs(getattr(ajustes, nombre), False)
        self.assertEqual(ajustes.USER_FLAGS_BY_GROUP, {})

    def test_en_los_ajustes_de_django_nada(self):
        """Todo sale de Ajustes → Dominio: en config/settings.py, solo las dos entradas."""
        self.assertEqual(settings.AUTHENTICATION_BACKENDS, [MODELO, ENTRADA])
        self.assertEqual([c for c in dir(settings) if c.startswith(('AUTH_LDAP_', 'INVENTARIO_LDAP',
                                                                    'INVENTARIO_DOMINIO'))], [])

    def test_explica(self):
        import ldap
        error = ldap.INVALID_CREDENTIALS({'desc': 'Invalid credentials', 'info': f'la de {CLAVE} no vale'})
        self.assertEqual(configuracion.explica(error, CLAVE),
                         'INVALID_CREDENTIALS (Invalid credentials; la de … no vale). La cuenta de búsqueda no entra: '
                         'revisa la cuenta y su contraseña.')
        self.assertEqual(configuracion.explica(ldap.NO_SUCH_OBJECT({'desc': 'No such object'})),
                         'NO_SUCH_OBJECT (No such object).')
        self.assertTrue(configuracion.explica(ldap.SERVER_DOWN()).startswith(
            'SERVER_DOWN. No se puede conectar o el certificado no vale: revisa el nombre del servidor'))


class EntraConLdap(SimpleTestCase):
    """nucleo.acceso: qué cuentas entran con la contraseña del dominio (entra_con_ldap) y cuáles solo con la del
    inventario (solo_local). Sin python-ldap ni la base."""

    def cuenta(self, contrasena, **campos):
        return get_user_model()(username='rosa.prueba', password=contrasena, **campos)

    def test_entra_con_ldap(self):
        from django.contrib.auth.models import AnonymousUser

        from nucleo.acceso import entra_con_ldap, solo_local
        sin_contrasena, con_contrasena = '!sin-contrasena-del-inventario', 'pbkdf2_sha256$1$sal$huella'
        self.assertTrue(entra_con_ldap(self.cuenta(sin_contrasena)))
        self.assertFalse(entra_con_ldap(self.cuenta(con_contrasena)))
        self.assertFalse(entra_con_ldap(self.cuenta(sin_contrasena, is_superuser=True)))
        self.assertFalse(entra_con_ldap(AnonymousUser()))
        self.assertFalse(entra_con_ldap(None))
        self.assertTrue(solo_local(self.cuenta(con_contrasena)))
        self.assertTrue(solo_local(self.cuenta(sin_contrasena, is_superuser=True)))
        self.assertFalse(solo_local(self.cuenta(sin_contrasena)))


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
class SinDominio(TestCase):
    """Con el dominio desactivado o sin configurar, EntradaDominio no hace nada: ni habla con el servidor ni carga
    python-ldap."""

    def test_no_hace_nada(self):
        from nucleo.entrada_dominio import EntradaDominio
        from nucleo.entrada_ldap import EntradaLDAP
        get_user_model().objects.create_user('rosa.local', password='clave-local-rosa')
        cuenta = get_user_model().objects.create_user('ana.gil', password=None)
        with con_ldap(), mock.patch.object(EntradaLDAP, 'authenticate', side_effect=SIN_LDAP) as entra, \
                mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa:
            for como in ('sin configurar', 'desactivado'):
                if como == 'desactivado':
                    sin_servidor(activo=False)
                with self.subTest(como):
                    self.assertIsNone(authenticate(username='ana.gil', password=CLAVES['ana.gil']))
                    self.assertIsNone(EntradaDominio().get_user(cuenta.pk))
                    # mirar si está activado no crea la fila
                    self.assertEqual(Dominio.objects.exists(), como == 'desactivado')
                    # las cuentas locales, igual
                    self.assertIsNotNone(authenticate(username='rosa.local', password='clave-local-rosa'))
        entra.assert_not_called()
        inicializa.assert_not_called()

    def test_otro_proceso_no_carga_python_ldap(self):
        """Lo que hacen al arrancar el descubrimiento y el proceso de tareas: cargar los ajustes y las entradas."""
        orden = ('import sys; from django.contrib.auth import get_backends; '
                 'print([type(b).__name__ for b in get_backends()], '
                 '*(m in sys.modules for m in ("ldap", "django_auth_ldap", "nucleo.entrada_ldap")))')
        r = subprocess.run([sys.executable, 'manage.py', 'shell', '--no-imports', '-c', orden], cwd=settings.BASE_DIR,
                           capture_output=True, text=True, timeout=300, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("['ConBloqueo', 'EntradaDominio'] False False False", r.stdout)


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class Simulado(TestCase):
    """EntradaDominio y EntradaLDAP sin servidor: lo que hacen sin llegar a preguntar al directorio."""

    @classmethod
    def setUpTestData(cls):
        call_command('prepara_grupos', stdout=io.StringIO())

    def setUp(self):
        self.enterContext(con_ldap())
        sin_servidor()
        from nucleo.entrada_dominio import EntradaDominio
        self.entrada = EntradaDominio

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
            for vacia in ('', None):
                self.assertIsNone(self.entrada().authenticate(None, username='rosa.local', password=vacia))
            self.assertEqual(busca.call_count, 6)
            # con la suya entra, por ConBloqueo, sin llegar al directorio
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
        """Mientras no hay ninguna cuenta, nadie entra con el dominio: la primera es la de administrador."""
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

        from nucleo.entrada_ldap import EntradaLDAP
        modelo = get_user_model()
        entrada = EntradaLDAP()
        alguien = _LDAPUser(entrada, username='rosa.red')
        with self.assertRaises(alguien.AuthenticationFailed):       # sin ninguna cuenta
            entrada.get_or_build_user('rosa.red', alguien)
        modelo.objects.create_user('admin', password='clave-local-admin')
        jefa = modelo.objects.create_superuser('jefa', '', None)
        for usuario in ('admin', 'JEFA'):
            with self.subTest(usuario=usuario), self.assertRaises(alguien.AuthenticationFailed):
                entrada.get_or_build_user(usuario, alguien)
        modelo.objects.create_user('Pepa', password=None)
        modelo.objects.create_user('pepa', password=None)
        with self.assertRaises(alguien.AuthenticationFailed):
            entrada.get_or_build_user('pepa', alguien)
        cuenta, nueva = entrada.get_or_build_user('Rosa.Red', alguien)
        self.assertEqual((cuenta.username, nueva), ('rosa.red', True))
        jefa.is_superuser = False
        jefa.save()
        self.assertEqual(entrada.get_or_build_user('jefa', alguien), (jefa, False))

    def test_la_cuenta_de_la_sesion(self):
        """EntradaDominio.get_user: una cuenta desactivada, o el dominio desactivado, cortan la sesión."""
        cuenta = get_user_model().objects.create_user('ana.gil', password=None)
        self.assertEqual(self.entrada().get_user(cuenta.pk), cuenta)
        self.assertIsNone(self.entrada().get_user(cuenta.pk + 1000))
        Dominio.objects.filter(pk=1).update(activo=False)
        self.assertIsNone(self.entrada().get_user(cuenta.pk))
        Dominio.objects.filter(pk=1).update(activo=True)
        cuenta.is_active = False
        cuenta.save()
        self.assertIsNone(self.entrada().get_user(cuenta.pk))

    def test_desactivar_el_dominio_corta_sus_sesiones(self):
        cuenta = get_user_model().objects.create_user('ana.gil', password=None)
        cuenta.groups.add(Group.objects.get(name='Solo lectura'))
        local = get_user_model().objects.create_user('rosa.local', password='clave-local-rosa')
        self.client.force_login(cuenta, backend=ENTRADA)
        self.assertEqual(self.client.get(reverse('inicio')).status_code, 200)
        Dominio.objects.filter(pk=1).update(activo=False)
        self.assertRedirects(self.client.get(reverse('inicio')), f"{reverse('login')}?next=/",
                             fetch_redirect_response=False)
        # las cuentas locales siguen igual
        self.client.force_login(local)
        self.assertEqual(self.client.get(reverse('inicio')).status_code, 200)

    def test_los_permisos_no_hablan_con_el_directorio(self):
        """Como la web (la cuenta de la sesión) y como el proceso de tareas o el descubrimiento (la cuenta leída de la
        base): los permisos salen de los grupos del inventario, por ConBloqueo; EntradaDominio no da ninguno."""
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
            self.assertEqual(self.entrada().get_all_permissions(cuenta), set())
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

    def test_el_directorio_no_responde(self):
        get_user_model().objects.create_user('otra.cuenta', password='clave-local-otra')
        peticion = RequestFactory().post(reverse('login'))
        with self.assertLogs('nucleo', 'WARNING') as registro, self.assertLogs('django_auth_ldap', 'WARNING'):
            self.assertIsNone(authenticate(peticion, username='ana.gil', password=CLAVES['ana.gil']))
        self.assertIs(peticion.ldap_caido, True)
        # lo de LDAP (el registro de accesos, nucleo.acceso, apunta cada entrada fallida con su usuario, a propósito)
        texto = '\n'.join(linea for linea in registro.output if not linea.startswith('WARNING:nucleo.acceso:'))
        self.assertIn('LDAP: error del servidor del directorio (search_for_user_dn): SERVER_DOWN', texto)
        self.assertNotIn('ana.gil', texto)
        self.assertNotIn(CLAVES['ana.gil'], texto)
        self.assertNotIn(CLAVE, texto)
        self.assertFalse(get_user_model().objects.filter(username='ana.gil').exists())

    def test_la_configuracion_no_se_puede_usar(self):
        """Como si el directorio no respondiera (la página de entrar lo avisa), sin hablar con el servidor."""
        get_user_model().objects.create_user('otra.cuenta', password='clave-local-otra')
        casos = [('NoSeDescifra', override_settings(INVENTARIO_CLAVE_CIFRADO=OTRA_CLAVE_CIFRADO)),
                 ('SinClave', override_settings(INVENTARIO_CLAVE_CIFRADO='')),
                 ('OSError', mock.patch('nucleo.dominio.ruta_ca', side_effect=OSError('sin sitio en /tmp'))),
                 ('ValidationError', contextlib.nullcontext())]
        for error, contexto in casos:
            if error == 'ValidationError':        # unos servidores que ya no valen
                Dominio.objects.filter(pk=1).update(servidores='http://dc1.example.org')
            with self.subTest(error), contexto, mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa, \
                    self.assertLogs('nucleo.entrada_ldap', 'ERROR') as registro:
                peticion = RequestFactory().post(reverse('login'))
                self.assertIsNone(authenticate(peticion, username='ana.gil', password=CLAVES['ana.gil']))
            inicializa.assert_not_called()
            self.assertIs(peticion.ldap_caido, True)
            self.assertEqual(registro.output, [f'ERROR:nucleo.entrada_ldap:Dominio: no se puede usar su configuración '
                                               f'({error}); revisa Ajustes → Dominio'])

    def test_sin_python_ldap(self):
        """Si faltara python-ldap (llega con django-auth-ldap), como si el directorio no respondiera."""
        get_user_model().objects.create_user('otra.cuenta', password='clave-local-otra')
        peticion = RequestFactory().post(reverse('login'))
        with sin_el_modulo('nucleo.entrada_ldap'), self.assertLogs('nucleo.entrada_dominio', 'ERROR') as registro:
            self.assertIsNone(self.entrada().authenticate(peticion, username='ana.gil', password=CLAVES['ana.gil']))
        self.assertIs(peticion.ldap_caido, True)
        self.assertEqual(registro.output, ['ERROR:nucleo.entrada_dominio:Dominio: falta python-ldap (llega con '
                                           'django-auth-ldap): no se puede entrar con el dominio'])


# ---------------------------------------------------------------------------------------------- con el directorio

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


class EnElDirectorio:
    """Para las clases con el directorio de pruebas: el dominio activado en Ajustes → Dominio con StartTLS, los grupos
    del inventario y el «admin» local (un superusuario con contraseña), y cómo se entra por la página de entrar."""

    @classmethod
    def setUpClass(cls):
        cls.directorio = directorio()
        cls.enterClassContext(con_ldap())
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        call_command('prepara_grupos', stdout=io.StringIO())
        cls.admin = get_user_model().objects.create_superuser('admin', '', 'clave-local-admin', first_name='Local')
        pon_dominio(cls.directorio)

    def setUp(self):
        super().setUp()
        # mientras dura la prueba, ninguna operación de python-ldap que escribe en el directorio (SoloLectura lo mira
        # también en el código); el slapd de pruebas se cambia con ldapmodify (cambia_en_el_directorio)
        from ldap.ldapobject import SimpleLDAPObject
        for operacion in ESCRITURAS_LDAP:
            escribe = AssertionError(f'{operacion}: se escribe en el directorio')
            self.enterContext(mock.patch.object(SimpleLDAPObject, operacion, autospec=True, side_effect=escribe))

    def servidor(self, uri=None):
        """La dirección como la guarda Ajustes → Dominio (sin la barra del final)."""
        return configuracion.servidores(uri or self.directorio.ldap_uri)[0][0]

    def entra(self, usuario, clave):
        self.client.logout()
        return self.client.post(reverse('login'), {'username': usuario, 'password': clave})

    def entra_bien(self, usuario, clave=None):
        with self.assertLogs('nucleo', 'INFO') as registro:
            r = self.entra(usuario, clave or CLAVES[usuario.lower()])
        self.assertRedirects(r, reverse('inicio'), fetch_redirect_response=False)
        self.registro = registro.output
        return get_user_model().objects.get(pk=self.client.session['_auth_user_id'])

    def no_entra(self, usuario, clave):
        r = self.entra(usuario, clave)
        self.assertContains(r, 'Usuario o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.client.session)
        return r

    def entradas_en_el_directorio(self):
        """Con qué cuenta y contraseña se entra en el directorio (simple_bind_s de python-ldap, que sigue entrando)."""
        from ldap.ldapobject import SimpleLDAPObject
        return mock.patch.object(SimpleLDAPObject, 'simple_bind_s', autospec=True,
                                 side_effect=SimpleLDAPObject.simple_bind_s)

    def cambia_en_el_directorio(self, ldif, deshace):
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
        self.assertIn('INFO:nucleo.entrada_ldap:Entrada con el dominio: ana.gil (cuenta nueva)', self.registro)
        self.assertEqual(cuenta.username, 'ana.gil')
        self.assertFalse(cuenta.has_usable_password())
        self.assertEqual((cuenta.first_name, cuenta.last_name, cuenta.email), ('Ana', 'Gil', 'ana.gil@example.org'))
        # «Solo lectura»: su grupo del directorio (inventario-uso, con el nombre de uno del inventario) no le da nada
        self.assertEqual(grupos(cuenta), ['Solo lectura'])
        self.assertFalse(cuenta.is_staff or cuenta.is_superuser)
        self.assertEqual(self.client.session['_auth_user_backend'], ENTRADA)
        # los permisos, sin hablar con el directorio
        with mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa:
            self.assertEqual(self.client.get(reverse('maquinas:maquina_lista')).status_code, 200)
            with self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.get(reverse('maquinas:maquina_nuevo')).status_code, 403)
        inicializa.assert_not_called()
        # con otras mayúsculas, la misma cuenta, ya no nueva
        self.assertEqual(self.entra_bien('Ana.Gil', CLAVES['ana.gil']), cuenta)
        self.assertIn('INFO:nucleo.entrada_ldap:Entrada con el dominio: ana.gil', self.registro)
        self.assertEqual(get_user_model().objects.filter(username__iexact='ana.gil').count(), 1)

    def test_entra_con_starttls(self):
        self.ana_entra()

    def test_entra_con_ldaps(self):
        pon_dominio(self.directorio, servidores=self.directorio.ldaps_uri)
        self.ana_entra()

    def test_cualquiera_del_directorio_entra_en_solo_lectura(self):
        for usuario in ('eva.sanz', 'luis.ortega'):
            with self.subTest(usuario):
                self.assertEqual(grupos(self.entra_bien(usuario)), ['Solo lectura'])

    def test_la_administracion_da_edicion(self):
        """«Uso diario» (el permiso de edición) se lo da la administración en Ajustes → Dominio, y el dominio no se lo
        cambia al volver a entrar. Sus demás grupos no se tocan."""
        cuenta = self.entra_bien('ana.gil')
        cuenta.groups.add(Group.objects.create(name='Auditoría'))
        administracion = Client()
        administracion.force_login(self.admin)
        for edicion, da, quedan, nueva_maquina in (('1', 'da', ['Auditoría', 'Uso diario'], 200),
                                                   ('0', 'quita', ['Auditoría', 'Solo lectura'], 403)):
            with self.subTest(edicion=edicion):
                with self.assertLogs('nucleo.auditoria', 'INFO') as registro:
                    r = administracion.post(reverse('nucleo:dominio_cuentas'),
                                            {'cuenta': cuenta.pk, 'edicion': edicion})
                self.assertRedirects(r, f"{reverse('nucleo:dominio')}#cuentas", fetch_redirect_response=False)
                self.assertEqual(registro.output,
                                 [f'INFO:nucleo.auditoria:Dominio: admin {da} el permiso de edición a ana.gil'])
                self.assertEqual(grupos(cuenta), quedan)
                self.entra_bien('ana.gil')
                self.assertEqual(grupos(cuenta), quedan)
                with self.assertLogs('django.request', 'WARNING') if nueva_maquina == 403 else contextlib.nullcontext():
                    self.assertEqual(self.client.get(reverse('maquinas:maquina_nuevo')).status_code, nueva_maquina)

    def test_una_cuenta_dada_de_alta_antes(self):
        """La administración la da de alta con edición antes de que entre: al entrar, es la suya, con su permiso."""
        administracion = Client()
        administracion.force_login(self.admin)
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            administracion.post(reverse('nucleo:dominio_cuentas'), {'usuario': 'Luis.Ortega', 'edicion': 'on'})
        alta = get_user_model().objects.get(username='luis.ortega')
        cuenta = self.entra_bien('LUIS.ORTEGA', CLAVES['luis.ortega'])
        self.assertEqual(cuenta, alta)
        self.assertIn('INFO:nucleo.entrada_ldap:Entrada con el dominio: luis.ortega', self.registro)
        self.assertEqual(grupos(cuenta), ['Uso diario'])
        self.assertEqual((cuenta.first_name, cuenta.last_name), ('Luis', 'Ortega'))

    def test_no_entra(self):
        for usuario, clave in (('ana.gil', 'prueba-mala'),
                               ('*', CLAVES['ana.gil']),
                               ('ana*', CLAVES['ana.gil']),
                               ('nadie', 'prueba-nadie')):
            with self.subTest(usuario=usuario):
                self.no_entra(usuario, clave)
        self.assertEqual(list(get_user_model().objects.values_list('username', flat=True)), ['admin'])

    def test_el_filtro_limita_quien_entra(self):
        pon_dominio(self.directorio, filtro='(&(uid=%(user)s)(sn=Gil))')
        self.entra_bien('ana.gil')
        self.no_entra('eva.sanz', CLAVES['eva.sanz'])
        self.assertFalse(get_user_model().objects.filter(username='eva.sanz').exists())

    def test_la_cuenta_local_admin(self):
        """El «admin» del directorio no entra en el «admin» local: solo se busca con la cuenta de búsqueda, y ni su
        contraseña del dominio ni la local llegan al servidor."""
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
        self.assertEqual((jefa.first_name, grupos(jefa)), ('', []))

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

    def test_sin_el_grupo_solo_lectura(self):
        Group.objects.filter(name='Solo lectura').delete()
        cuenta = self.entra_bien('ana.gil')
        self.assertIn('WARNING:nucleo.entrada_ldap:Dominio: no existe el grupo «Solo lectura» (lo crea manage.py '
                      'prepara_grupos): la cuenta nueva ana.gil entra sin permisos', self.registro)
        self.assertEqual(grupos(cuenta), [])

    def test_con_las_ca_del_sistema_no_entra(self):
        for nombre, uri in (('StartTLS', self.directorio.ldap_uri), ('LDAPS', self.directorio.ldaps_uri)):
            with self.subTest(nombre):
                pon_dominio(self.directorio, servidores=uri, ca='')
                with self.assertLogs('nucleo', 'WARNING'), self.assertLogs('django_auth_ldap', 'WARNING'):
                    r = self.entra('ana.gil', CLAVES['ana.gil'])
                self.assertIs(r.wsgi_request.ldap_caido, True)
                # para la página de entrar, el directorio no ha respondido
                self.assertContains(r, AVISO_CAIDO)
                self.assertNotIn('_auth_user_id', self.client.session)
        self.assertFalse(get_user_model().objects.filter(username='ana.gil').exists())

    def test_la_cuenta_de_busqueda_no_entra(self):
        pon_dominio(self.directorio, clave='prueba-mala')
        with self.assertLogs('nucleo', 'WARNING') as registro, self.assertLogs('django_auth_ldap', 'WARNING') as otro:
            r = self.entra('ana.gil', CLAVES['ana.gil'])
        self.assertContains(r, AVISO_CAIDO)
        texto = '\n'.join(registro.output + otro.output)
        self.assertIn('LDAP: error del servidor del directorio (search_for_user_dn): INVALID_CREDENTIALS', texto)
        for no_sale in ('prueba-mala', CLAVES['ana.gil']):
            self.assertNotIn(no_sale, texto)

    def test_el_usuario_con_el_dominio(self):
        """Se entra con el usuario sin más (el login de la persona): con el dominio no se encuentra en el directorio y
        no sale una segunda cuenta para la misma persona."""
        for usuario in ('ana.gil@example.org', 'EXAMPLE\\ana.gil', 'example.org\\ana.gil'):
            with self.subTest(usuario=usuario):
                self.no_entra(usuario, CLAVES['ana.gil'])
        self.assertEqual(list(get_user_model().objects.values_list('username', flat=True)), ['admin'])

    def test_la_contrasena_es_la_del_dominio(self):
        """El inventario no guarda la contraseña de nadie: se cambia en el dominio y vale al momento. La sesión abierta
        sigue sin preguntar al directorio en cada página (dura lo de siempre)."""
        cuenta = self.entra_bien('ana.gil')
        self.cambia_en_el_directorio(
            f'dn: {persona("ana.gil")}\nchangetype: modify\nreplace: userPassword\nuserPassword: prueba-ana-otra\n',
            f'dn: {persona("ana.gil")}\nchangetype: modify\nreplace: userPassword\nuserPassword: {CLAVES["ana.gil"]}\n')
        with mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa:
            self.assertEqual(self.client.get(reverse('maquinas:maquina_lista')).status_code, 200)
        inicializa.assert_not_called()
        self.no_entra('ana.gil', CLAVES['ana.gil'])
        self.assertEqual(self.entra_bien('ana.gil', 'prueba-ana-otra'), cuenta)
        cuenta.refresh_from_db()
        self.assertFalse(cuenta.has_usable_password())


@unittest.skipUnless(hay_slapd(), 'faltan slapd y ldap-utils (docs/contribuir.md)')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class CuentaDeLaPersona(EnElDirectorio, TestCase):
    """La cuenta que se crea al entrar por primera vez con el dominio se enlaza sola con su persona por el login
    (personas/cuentas.py), sin código propio: django-auth-ldap la guarda una vez al crearla."""

    def test_la_primera_entrada_la_enlaza(self):
        ana = Contacto.objects.create(nombre='Ana María Gil', login='ana.gil', correo='ana.maria@example.org')
        cuenta = self.entra_bien('ana.gil')
        ana.refresh_from_db()
        self.assertEqual(ana.cuenta, cuenta)
        # el dominio rellena el nombre y el correo de la cuenta, no los de la persona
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


# ---------------------------------------------------------------------------------------------- las páginas

def sin_lo_que_cambia(html, usuario):
    """La página sin lo que cambia de una vez a otra (la clave del CSRF) ni el usuario que se ha escrito."""
    html = re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"', '', html)
    return html.replace(f'value="{usuario}"', 'value=""')


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class PaginaDeEntrar(TestCase):
    """La página de entrar con el dominio: dice que se entra con la cuenta del dominio, avisa si el directorio no
    responde y nunca dice si el usuario existe."""

    def test_sin_dominio(self):
        r = self.client.get(reverse('login'))
        self.assertNotContains(r, 'del dominio')
        self.assertIs(r.context['ldap'], False)
        self.assertIs(r.context['ldap_caido'], False)

    def test_con_dominio(self):
        get_user_model().objects.create_user('rosa.local', password='clave-local-rosa')
        with con_ldap():
            sin_servidor()
            r = self.client.get(reverse('login'))
        self.assertContains(r, '<p class="small text-secondary text-center mb-4">Entra con tu usuario y tu contraseña '
                               'del dominio.</p>', html=True)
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
        with con_ldap():
            sin_servidor()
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
        """La página es la misma con la contraseña mal, con un usuario que no existe o con el «admin» local (un
        superusuario) con la contraseña mal o con la del dominio."""
        get_user_model().objects.create_superuser('admin', '', 'clave-local-admin')
        paginas = {}
        with con_ldap():
            pon_dominio(directorio())
            for usuario, clave in (('eva.sanz', 'prueba-mala'), ('luis.ortega', 'prueba-mala'),
                                   ('nadie.nadie', 'prueba-nadie'), ('admin', 'prueba-mala'),
                                   ('admin', CLAVES['admin'])):
                with self.subTest(usuario=usuario, clave=clave):
                    r = self.client.post(reverse('login'), {'username': usuario, 'password': clave})
                    self.assertContains(r, 'Usuario o contraseña incorrectos.')
                    self.assertNotIn('_auth_user_id', self.client.session)
                    paginas[usuario, clave] = sin_lo_que_cambia(r.content.decode(), usuario)
        self.assertEqual(len(set(paginas.values())), 1)
        pagina = next(iter(paginas.values()))
        for texto in ('inventario-uso', 'grupo', 'no existe', 'no está', AVISO_CAIDO):
            self.assertNotIn(texto, pagina)
        self.assertEqual(list(get_user_model().objects.values_list('username', flat=True)), ['admin'])


# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class Contrasena(TestCase):
    """La contraseña de las cuentas del dominio se cambia en el dominio: ni el enlace ni la página de cambiarla."""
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
        self.enterContext(con_ldap())
        sin_servidor()

    def test_la_cuenta_del_dominio(self):
        self.client.force_login(self.red, backend=ENTRADA)
        r = self.client.get(reverse('inicio'))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'Cambiar mi contraseña')
        self.assertNotContains(r, f'href="{reverse("password_change")}"')
        datos = {'old_password': self.VIEJA, 'new_password1': self.NUEVA, 'new_password2': self.NUEVA}
        for metodo, argumentos in (('get', {}), ('post', datos)):
            with self.subTest(metodo):
                r = getattr(self.client, metodo)(reverse('password_change'), argumentos, follow=True)
                self.assertRedirects(r, reverse('inicio'))
                self.assertContains(r, EN_EL_DOMINIO)
                self.assertTemplateNotUsed(r, 'nucleo/contrasena.html')
        self.red.refresh_from_db()
        self.assertFalse(self.red.has_usable_password())

    def test_la_cuenta_local(self):
        self.client.force_login(self.local)
        r = self.client.get(reverse('inicio'))
        self.assertContains(r, f'href="{reverse("password_change")}"')
        r = self.client.get(reverse('password_change'))
        self.assertTemplateUsed(r, 'nucleo/contrasena.html')
        self.assertNotContains(r, EN_EL_DOMINIO)
        r = self.client.post(reverse('password_change'), {
            'old_password': self.VIEJA, 'new_password1': self.NUEVA, 'new_password2': self.NUEVA}, follow=True)
        self.assertTemplateUsed(r, 'nucleo/contrasena_hecha.html')
        self.local.refresh_from_db()
        self.assertTrue(self.local.check_password(self.NUEVA))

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


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class PaginaDelDominio(TestCase):
    """Ajustes → Dominio sin servidor: quién puede, guardar (la contraseña de la cuenta de búsqueda, cifrada y solo
    hacia donde se guardó), lo que no vale, las cuentas del dominio con su permiso y la tarjeta de Ajustes."""

    @classmethod
    def setUpTestData(cls):
        call_command('prepara_grupos', stdout=io.StringIO())
        cls.admin = get_user_model().objects.create_superuser('admin', '', 'clave-local-admin')

    def setUp(self):
        self.enterContext(con_ldap())
        self.client.force_login(self.admin)

    def datos(self, **cambios):
        return {'activo': 'on', 'tipo': TipoDirectorio.DIRECTORIO_ACTIVO,
                'servidores': 'dc1.example.org DC2.example.org:636', 'base': 'DC=example, DC=org',
                'cuenta': 'lector@example.org', 'nueva_clave': CLAVE, 'ca': '', 'filtro': '', **cambios}

    def guarda(self, **cambios):
        return self.client.post(reverse('nucleo:dominio'), self.datos(**cambios))

    def mensajes(self, respuesta):
        return [str(m) for m in get_messages(respuesta.wsgi_request)]

    def test_quien_puede(self):
        pagina = reverse('nucleo:dominio')
        self.assertRedirects(Client().get(pagina), f"{reverse('login')}?next={pagina}", fetch_redirect_response=False)
        uso = get_user_model().objects.create_user('rosa.local', password='clave-local-rosa')
        uso.groups.add(Group.objects.get(name='Uso diario'))
        self.client.force_login(uso)
        for metodo, nombre in (('get', 'nucleo:dominio'), ('post', 'nucleo:dominio'), ('post', 'nucleo:dominio_probar'),
                               ('post', 'nucleo:dominio_cuentas')):
            with self.subTest(f'{metodo} {nombre}'), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(getattr(self.client, metodo)(reverse(nombre), self.datos()).status_code, 403)
        self.assertFalse(Dominio.objects.exists())

    def test_guardar(self):
        with self.assertLogs('nucleo.auditoria', 'INFO') as registro:
            r = self.guarda()
        self.assertRedirects(r, reverse('nucleo:dominio'), fetch_redirect_response=False)
        servidores = 'ldaps://dc1.example.org ldaps://dc2.example.org:636'
        self.assertEqual(registro.output, [f'INFO:nucleo.auditoria:Dominio: admin lo guarda (activado, servidores: '
                                           f'{servidores})'])
        dominio = Dominio.objects.get(pk=1)
        self.assertEqual((dominio.activo, dominio.servidores, dominio.base, dominio.cuenta),
                         (True, servidores, 'DC=example,DC=org', 'lector@example.org'))
        # la contraseña, cifrada
        self.assertNotIn(CLAVE, dominio.clave)
        self.assertEqual(dominio.lee_clave(), CLAVE)
        self.assertIsNotNone(dominio.clave_escrita)
        r = self.client.get(reverse('nucleo:dominio'))
        self.assertContains(r, 'Dominio guardado. Ya se puede entrar con las cuentas del dominio.')
        self.assertContains(r, 'Guardada el ')
        # no se vuelve a enseñar, ni cifrada
        self.assertNotContains(r, CLAVE)
        self.assertNotContains(r, dominio.clave)
        # el historial: cuándo se escribió, nunca la contraseña (ni cifrada)
        evento = apps.get_model('nucleo', 'DominioEvent')
        campos = {f.name for f in evento._meta.get_fields()}
        self.assertIn('clave_escrita', campos)
        self.assertNotIn('clave', campos)
        filas = list(evento.objects.values())
        self.assertTrue(filas)
        for fila in filas:
            self.assertNotIn(CLAVE, str(fila))
            self.assertNotIn(dominio.clave, str(fila))

    def test_la_guardada_solo_va_adonde_se_guardo(self):
        self.guarda()
        # vacía, se queda la que había
        self.assertRedirects(self.guarda(nueva_clave=''), reverse('nucleo:dominio'), fetch_redirect_response=False)
        self.assertEqual(Dominio.objects.get(pk=1).lee_clave(), CLAVE)
        for cambios in ({'servidores': 'ldaps://otro.example.org'}, {'servidores': 'dc1.example.org dc3.example.org'},
                        {'ca': un_certificado()}):
            with self.subTest(cambios):
                r = self.guarda(nueva_clave='', **cambios)
                self.assertEqual(r.status_code, 200)
                self.assertFormError(r.context['form'], 'nueva_clave', OTRO_DESTINO)
        # quitar un servidor no la manda a ningún sitio nuevo
        self.assertRedirects(self.guarda(nueva_clave='', servidores='dc1.example.org'), reverse('nucleo:dominio'),
                             fetch_redirect_response=False)
        # escrita otra vez, vale para los nuevos
        self.assertRedirects(self.guarda(servidores='ldaps://otro.example.org'), reverse('nucleo:dominio'),
                             fetch_redirect_response=False)
        # sin cuenta de búsqueda (se busca sin entrar), se borra
        self.guarda(cuenta='', nueva_clave='')
        dominio = Dominio.objects.get(pk=1)
        self.assertEqual((dominio.cuenta, dominio.clave, dominio.clave_escrita), ('', '', None))

    def test_lo_que_no_vale(self):
        casos = (
            ({'servidores': ''}, 'servidores', 'Faltan los servidores (por ejemplo, ldaps://dc1.example.org).'),
            ({'base': ''}, 'base', 'Falta dónde se buscan las personas (por ejemplo, dc=example,dc=org).'),
            ({'servidores': 'http://dc1.example.org'}, 'servidores',
             '«http://dc1.example.org» no empieza por ldaps:// ni por ldap://.'),
            ({'servidores': 'ldaps://dc1.example.org ldap://dc2.example.org'}, 'servidores',
             'Tienen que ser todos ldaps:// o todos ldap:// (con StartTLS).'),
            ({'base': 'example.org'}, 'base', '«example.org» no es un DN (por ejemplo, dc=example,dc=org).'),
            ({'ca': 'hola'}, 'ca', 'No es un certificado en PEM: empieza por -----BEGIN CERTIFICATE-----.'),
            ({'ca': f'{un_certificado()}\n{una_clave_privada()}'}, 'ca',
             'Eso lleva una clave privada: pega solo el certificado de la CA. La clave privada no se le da a nadie.'),
            ({'filtro': 'uid=%(user)s'}, 'filtro', 'Un filtro va entre paréntesis: (uid=%(user)s).'),
            ({'cuenta': ''}, 'nueva_clave', 'Sin cuenta de búsqueda no hace falta contraseña: escribe también la '
                                            'cuenta, o deja las dos vacías para buscar sin entrar.'),
            ({'nueva_clave': ''}, 'nueva_clave', 'Escribe la contraseña de la cuenta de búsqueda.'),
        )
        for cambios, campo, error in casos:
            with self.subTest(cambios=cambios):
                r = self.guarda(**cambios)
                self.assertEqual(r.status_code, 200)
                self.assertFormError(r.context['form'], campo, error)
                # la escrita tampoco se vuelve a enseñar
                self.assertNotContains(r, CLAVE)
        self.assertFalse(Dominio.objects.filter(activo=True).exists())
        # desactivado, sin servidores ni dónde buscar, sí
        self.assertRedirects(self.guarda(activo='', servidores='', base='', cuenta='', nueva_clave=''),
                             reverse('nucleo:dominio'), fetch_redirect_response=False)
        self.assertEqual(self.mensajes(self.client.get(reverse('nucleo:dominio'))), ['Dominio guardado.'])

    def test_sin_clave_de_cifrado(self):
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            aviso = configuracion.sin_clave_de_cifrado()
            self.assertIn('INVENTARIO_CLAVE_CIFRADO', aviso)
            self.assertContains(self.client.get(reverse('nucleo:dominio')), aviso)
            self.assertFormError(self.guarda().context['form'], 'nueva_clave', aviso)
        self.assertFalse(Dominio.objects.filter(activo=True).exists())

    def test_la_guardada_no_se_lee(self):
        """La clave de cifrado del servidor ha cambiado: hay que volver a escribirla."""
        self.guarda()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=OTRA_CLAVE_CIFRADO):
            self.assertContains(self.client.get(reverse('nucleo:dominio')),
                                'La guardada no se puede leer con la clave de cifrado del servidor')
            self.assertFormError(self.guarda(nueva_clave='').context['form'], 'nueva_clave',
                                 'La guardada no se puede leer con la clave de cifrado del servidor: vuelve a '
                                 'escribirla.')
            self.assertRedirects(self.guarda(), reverse('nucleo:dominio'), fetch_redirect_response=False)
            self.assertEqual(Dominio.objects.get(pk=1).lee_clave(), CLAVE)

    def test_las_cuentas_del_dominio(self):
        ana = get_user_model().objects.create_user('ana.gil', password=None, first_name='Ana', last_name='Gil')
        ana.groups.add(Group.objects.get(name='Solo lectura'), Group.objects.create(name='Auditoría'))
        rosa = get_user_model().objects.create_user('rosa.local', password='clave-local-rosa')
        jefa = get_user_model().objects.create_superuser('jefa', '', None)
        r = self.client.get(reverse('nucleo:dominio'))
        # solo las del dominio: ni las que tienen contraseña del inventario ni los superusuarios
        self.assertEqual([(f['cuenta'].username, f['permiso']) for f in r.context['cuentas']],
                         [('ana.gil', 'Solo lectura')])
        self.assertContains(r, 'Todavía no ha entrado')
        self.assertContains(r, 'Dar edición')
        cuentas = reverse('nucleo:dominio_cuentas')
        for edicion, quedan, mensaje, boton in (
                ('1', ['Auditoría', 'Uso diario'], '«ana.gil»: con permiso de edición.', 'Dejar en solo lectura'),
                ('0', ['Auditoría', 'Solo lectura'], '«ana.gil»: solo lectura.', 'Dar edición')):
            with self.subTest(edicion=edicion):
                with self.assertLogs('nucleo.auditoria', 'INFO'):
                    r = self.client.post(cuentas, {'cuenta': ana.pk, 'edicion': edicion})
                self.assertRedirects(r, f"{reverse('nucleo:dominio')}#cuentas", fetch_redirect_response=False)
                self.assertEqual(grupos(ana), quedan)
                r = self.client.get(reverse('nucleo:dominio'))
                self.assertEqual(self.mensajes(r), [mensaje])
                self.assertContains(r, boton)
        # las que no son del dominio, no
        for numero in (rosa.pk, jefa.pk, 'abc', '', '١'):
            with self.subTest(numero=numero), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.post(cuentas, {'cuenta': numero, 'edicion': '1'}).status_code, 404)
        self.assertEqual((grupos(rosa), grupos(jefa)), ([], []))
        # sin el grupo
        Group.objects.filter(name='Uso diario').delete()
        r = self.client.post(cuentas, {'cuenta': ana.pk, 'edicion': '1'})
        self.assertEqual(self.mensajes(r), ['No se ha cambiado el permiso: falta el grupo «Uso diario»: lo crea '
                                            'manage.py prepara_grupos, en cada actualización.'])
        self.assertEqual(grupos(ana), ['Auditoría', 'Solo lectura'])

    def test_dar_de_alta_una_cuenta(self):
        cuentas = reverse('nucleo:dominio_cuentas')
        for usuario, edicion, quedan, mensaje in (
                (' Luis.Ortega ', 'on', ['Uso diario'],
                 'Cuenta «luis.ortega» creada, con permiso de edición: entra con su contraseña del dominio.'),
                ('eva.sanz', '', ['Solo lectura'], 'Cuenta «eva.sanz» creada, en «Solo lectura»: entra con su '
                                                   'contraseña del dominio.')):
            with self.subTest(usuario), self.assertLogs('nucleo.auditoria', 'INFO'):
                r = self.client.post(cuentas, {'usuario': usuario, 'edicion': edicion}, follow=True)
            self.assertEqual(self.mensajes(r), [mensaje])
            cuenta = get_user_model().objects.get(username=usuario.strip().lower())
            self.assertFalse(cuenta.has_usable_password())
            self.assertEqual(grupos(cuenta), quedan)
        antes = get_user_model().objects.count()
        for usuario, error in (('LUIS.ORTEGA', 'Ya hay una cuenta con ese usuario.'),
                               ('EXAMPLE\\luis', 'Solo el usuario, sin el dominio ni espacios.'),
                               ('luis@example.org', 'Solo el usuario, sin el dominio ni espacios.'),
                               ('luis ortega', 'Solo el usuario, sin el dominio ni espacios.')):
            with self.subTest(usuario):
                r = self.client.post(cuentas, {'usuario': usuario}, follow=True)
                self.assertEqual(self.mensajes(r), [f'No se ha creado la cuenta: {error}'])
        self.assertEqual(get_user_model().objects.count(), antes)
        # quien puede cambiar las cuentas pero no crearlas
        gestor = get_user_model().objects.create_user('gestor', password='clave-local-gestor')
        gestor.user_permissions.add(Permission.objects.get(content_type__app_label='auth', codename='change_user'))
        self.client.force_login(gestor)
        self.assertEqual(self.mensajes(self.client.post(cuentas, {'usuario': 'nuevo.nuevo'})),
                         ['No puedes crear cuentas.'])
        self.assertFalse(get_user_model().objects.filter(username='nuevo.nuevo').exists())

    def test_la_tarjeta_de_ajustes(self):
        r = self.client.get(reverse('nucleo:ajustes'))
        self.assertContains(r, 'Que tus compañeros entren con su usuario del dominio, en «Solo lectura» hasta que les '
                               'des edición.')
        self.assertContains(r, f'href="{reverse("nucleo:dominio")}"')
        # mirar Ajustes no crea la fila del dominio
        self.assertFalse(Dominio.objects.exists())
        get_user_model().objects.create_user('ana.gil', password=None)
        sin_servidor()
        self.assertContains(self.client.get(reverse('nucleo:ajustes')),
                            '<span class="badge bg-green-lt">Activado</span> Se entra con las cuentas del dominio: 1 '
                            'cuenta del dominio.', html=True)
        Dominio.objects.filter(pk=1).update(activo=False)
        self.assertContains(self.client.get(reverse('nucleo:ajustes')),
                            'Configurado, pero no se entra con las cuentas del dominio.')
        # quien cambia los Ajustes sin poder cambiar el dominio: sin la tarjeta
        otro = get_user_model().objects.create_user('ajustes', password='clave-local-ajustes')
        otro.user_permissions.add(Permission.objects.get(content_type__app_label='nucleo', codename='change_ajustes'))
        self.client.force_login(otro)
        r = self.client.get(reverse('nucleo:ajustes'))
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.context['dominio'])
        self.assertNotContains(r, 'Configurado, pero no se entra')


@unittest.skipUnless(hay_slapd(), 'faltan slapd y ldap-utils (docs/contribuir.md)')
# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class ProbarConexion(EnElDirectorio, TestCase):
    """«Probar conexión» en Ajustes → Dominio, con el directorio de pruebas: prueba lo escrito sin guardarlo, solo lee
    del directorio y nunca enseña la contraseña de la cuenta de búsqueda."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        with open(self.directorio.cafile, encoding='ascii') as fichero:
            self.ca = fichero.read().strip()

    def datos(self, **cambios):
        return {'activo': 'on', 'tipo': TipoDirectorio.OPENLDAP, 'servidores': self.directorio.ldap_uri,
                'base': PERSONAS, 'cuenta': LECTOR, 'nueva_clave': '', 'ca': self.ca, 'filtro': '',
                'usuario_prueba': '', **cambios}

    def prueba(self, htmx=True, **cambios):
        """(respuesta, [(estado, texto) de cada paso]) de «Probar conexión» con lo escrito."""
        with self.assertLogs('nucleo.auditoria', 'INFO') as registro:
            r = self.client.post(reverse('nucleo:dominio_probar'), self.datos(**cambios), headers=HTMX if htmx else {})
        self.registro = registro.output
        self.assertEqual(r.status_code, 200)
        return r, [(paso.estado, paso.texto) for paso in r.context['resultado'].pasos]

    def test_todo_bien(self):
        antes = Dominio.objects.values().get(pk=1)
        r, pasos = self.prueba()
        self.assertTemplateUsed(r, 'nucleo/inc/dominio_prueba.html')
        self.assertTemplateNotUsed(r, 'nucleo/dominio.html')
        self.assertContains(r, 'Todo bien: con esto se puede entrar con las cuentas del dominio.')
        self.assertEqual(len(pasos), 2, pasos)
        self.assertEqual(pasos[0][0], 'bien')
        self.assertRegex(pasos[0][1], rf'^{re.escape(self.servidor())}: conecta con StartTLS( \(TLS[^)]*\))? y su '
                                      rf'certificado vale; la cuenta de búsqueda entra\.$')
        self.assertEqual(pasos[1], ('bien', f'Encuentra personas con el filtro (uid=%(user)s) debajo de «{PERSONAS}».'))
        self.assertEqual(self.registro, [f'INFO:nucleo.auditoria:Dominio: admin prueba la conexión (servidores: '
                                         f'{self.servidor()}): bien'])
        # no guarda nada
        self.assertEqual(Dominio.objects.values().get(pk=1), antes)
        self.assertNotContains(r, CLAVES['lector'])

    def test_con_ldaps_sin_activar(self):
        """Otros servidores: hay que volver a escribir la contraseña. Sin activarlo, lo dice."""
        r, pasos = self.prueba(activo='', servidores=self.directorio.ldaps_uri, nueva_clave=CLAVES['lector'])
        self.assertContains(r, 'Todo bien: con esto se puede entrar con las cuentas del dominio cuando lo actives y '
                               'guardes.')
        self.assertTrue(pasos[0][1].startswith(f'{self.servidor(self.directorio.ldaps_uri)}: conecta con LDAPS'),
                        pasos)
        self.assertNotContains(r, CLAVES['lector'])

    def test_sin_htmx_la_pagina_entera(self):
        r, pasos = self.prueba(htmx=False, nueva_clave=CLAVES['lector'], usuario_prueba='ana.gil')
        self.assertTemplateUsed(r, 'nucleo/dominio.html')
        self.assertContains(r, 'Todo bien')
        # lo escrito se queda en el formulario, menos la contraseña
        self.assertContains(r, f'value="{self.directorio.ldap_uri}"')
        self.assertContains(r, 'value="ana.gil"')
        self.assertNotContains(r, CLAVES['lector'])

    def test_la_guardada_solo_va_adonde_se_guardo(self):
        """Con otros servidores u otra CA, la guardada no se manda: no se prueba hasta escribirla."""
        with mock.patch('ldap.initialize', side_effect=SIN_LDAP) as inicializa:
            for cambios in ({'servidores': self.directorio.ldaps_uri}, {'ca': un_certificado()}, {'ca': ''},
                            {'servidores': f'{self.directorio.ldap_uri} ldap://127.0.0.1:{puerto_libre()}'}):
                with self.subTest(cambios):
                    r = self.client.post(reverse('nucleo:dominio_probar'), self.datos(**cambios), headers=HTMX)
                    self.assertContains(r, 'No se ha probado: corrige lo escrito.')
                    self.assertContains(r, OTRO_DESTINO)
                    self.assertIsNone(r.context['resultado'])
        inicializa.assert_not_called()

    def test_con_un_usuario(self):
        luis = get_user_model().objects.create_user('luis.ortega', password=None)
        luis.groups.add(Group.objects.get(name='Uso diario'))
        get_user_model().objects.create_user('eva.sanz', password=None, is_active=False)
        antes = list(get_user_model().objects.order_by('pk').values())
        _, pasos = self.prueba(usuario_prueba=' ana.gil ')
        self.assertEqual(pasos[2:], [
            ('dato', f'«ana.gil» está en el directorio: {persona("ana.gil")}. Nombre: Ana Gil; correo: '
                     f'ana.gil@example.org.'),
            ('bien', NUEVA)])
        self.assertEqual(self.registro, [f'INFO:nucleo.auditoria:Dominio: admin prueba la conexión (servidores: '
                                         f'{self.servidor()}, usuario ana.gil): bien'])
        for usuario, estado, texto in (
                ('luis.ortega', 'bien', 'Puede entrar con su contraseña del dominio. Su cuenta del inventario tiene: '
                                        'Edición.'),
                ('eva.sanz', 'mal', 'Su cuenta del inventario está desactivada: no podría entrar.'),
                ('ADMIN', 'mal', LOCAL)):
            with self.subTest(usuario):
                _, pasos = self.prueba(usuario_prueba=usuario)
                self.assertEqual(pasos[-1], (estado, texto))
        for usuario, busqueda in (('nadie.nadie', '(uid=nadie.nadie)'), ('ana*', r'(uid=ana\2a)')):
            with self.subTest(usuario):
                r, pasos = self.prueba(usuario_prueba=usuario)
                self.assertEqual(pasos[-1], ('mal', f'«{usuario}» no está en el directorio con el filtro {busqueda} '
                                                    f'debajo de «{PERSONAS}»: no podría entrar.'))
                self.assertContains(r, 'Algo no va: mira lo que dice cada paso. No se ha guardado nada.')
        # ni crea ni cambia ninguna cuenta
        self.assertEqual(list(get_user_model().objects.order_by('pk').values()), antes)

    def test_lo_que_va_mal(self):
        cerrado = f'ldap://127.0.0.1:{puerto_libre()}'
        for cambios, numero, dice in (
                ({'nueva_clave': 'prueba-mala'}, 0, 'pero INVALID_CREDENTIALS (Invalid credentials). La cuenta de '
                                                    'búsqueda no entra: revisa la cuenta y su contraseña.'),
                ({'ca': un_certificado(), 'nueva_clave': CLAVES['lector']}, 0, 'certificado de la CA'),
                ({'servidores': cerrado, 'nueva_clave': CLAVES['lector']}, 0, f'{cerrado}: SERVER_DOWN'),
                ({'base': f'ou=Nadie,{SUFIJO}'}, 1,
                 f'«ou=Nadie,{SUFIJO}», donde se buscan las personas, no existe en el directorio (o la cuenta de '
                 f'búsqueda no la ve).'),
                ({'filtro': '(&(uid=%(user)s)(sn=Nadie))'}, 1, 'No encuentra a nadie con el filtro '
                                                               '(&(uid=%(user)s)(sn=Nadie)) debajo de '
                                                               f'«{PERSONAS}».')):
            with self.subTest(cambios=cambios):
                r, pasos = self.prueba(**cambios)
                self.assertEqual(pasos[numero][0], 'mal', pasos)
                self.assertIn(dice, pasos[numero][1])
                self.assertContains(r, 'Algo no va: mira lo que dice cada paso. No se ha guardado nada.')
                self.assertTrue(self.registro[0].endswith(': con errores'), self.registro)
                for clave in (CLAVES['lector'], 'prueba-mala'):
                    self.assertNotContains(r, clave)
        # uno de dos que no responde: se dice, y lo demás se prueba con el otro
        _, pasos = self.prueba(servidores=f'{cerrado} {self.directorio.ldap_uri}', nueva_clave=CLAVES['lector'])
        self.assertEqual([estado for estado, _ in pasos], ['mal', 'bien', 'bien'])


@unittest.skipUnless(HAY_LDAP, 'falta python-ldap')
class PruebaLdapSinServidor(TestCase):
    """manage.py prueba_ldap sin el dominio configurado, con lo guardado que no se puede leer y con el servidor
    parado."""

    def setUp(self):
        self.enterContext(con_ldap())

    def test_sin_configurar(self):
        for argumentos in ((), ('ana.gil',)):
            with self.subTest(argumentos=argumentos), self.assertRaises(CommandError) as error:
                call_command('prueba_ldap', *argumentos, stdout=io.StringIO())
            self.assertEqual(str(error.exception), 'El dominio no está configurado: se configura en Ajustes → Dominio '
                                                   '(docs/guia/ldap.md)')
        self.assertFalse(Dominio.objects.exists())

    def test_el_servidor_no_responde(self):
        dominio = sin_servidor()
        salida = io.StringIO()
        with self.assertRaises(SystemExit) as fin:
            call_command('prueba_ldap', 'ana.gil', stdout=salida)
        self.assertEqual(fin.exception.code, 1)
        lineas = salida.getvalue().splitlines()
        self.assertEqual(len(lineas), 3, lineas)
        self.assertTrue(lineas[0].startswith(f'MAL  {dominio.servidores}: SERVER_DOWN'), lineas)
        self.assertIn('revisa el nombre del servidor', lineas[0])
        self.assertEqual(lineas[1:], ['Algo no va: revisa lo marcado con MAL.', SOLO_LECTURA])
        self.assertNotIn(CLAVE, salida.getvalue())

    def test_desactivado(self):
        sin_servidor(activo=False)
        salida = io.StringIO()
        with self.assertRaises(SystemExit):
            call_command('prueba_ldap', stdout=salida)
        self.assertEqual(salida.getvalue().splitlines()[0], 'El dominio está desactivado: se prueba lo guardado, pero '
                                                            'nadie entra con él hasta que se active en Ajustes → '
                                                            'Dominio.')

    def test_la_guardada_no_se_lee(self):
        sin_servidor()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''), self.assertRaises(CommandError) as error:
            call_command('prueba_ldap', stdout=io.StringIO())
        self.assertIn('INVENTARIO_CLAVE_CIFRADO', str(error.exception))
        with override_settings(INVENTARIO_CLAVE_CIFRADO=OTRA_CLAVE_CIFRADO), self.assertRaises(CommandError) as error:
            call_command('prueba_ldap', stdout=io.StringIO())
        self.assertEqual(str(error.exception),
                         'La contraseña guardada de la cuenta de búsqueda no se puede leer con la clave de cifrado del '
                         'servidor (INVENTARIO_CLAVE_CIFRADO): vuelve a escribirla en Ajustes → Dominio.')


@unittest.skipUnless(hay_slapd(), 'faltan slapd y ldap-utils (docs/contribuir.md)')
class PruebaLdap(EnElDirectorio, TestCase):
    """manage.py prueba_ldap con el directorio de pruebas: lo mismo que «Probar conexión», con lo guardado, sin crear ni
    cambiar nada."""

    def prueba(self, *argumentos, sale=0):
        salida = io.StringIO()
        if sale:
            with self.assertRaises(SystemExit) as fin:
                call_command('prueba_ldap', *argumentos, stdout=salida)
            self.assertEqual(fin.exception.code, sale)
        else:
            call_command('prueba_ldap', *argumentos, stdout=salida)
        lineas = salida.getvalue().splitlines()
        self.assertEqual(lineas[-1], SOLO_LECTURA)
        return lineas[:-1]

    def test_sin_usuario(self):
        lineas = self.prueba()
        self.assertEqual(len(lineas), 3, lineas)
        self.assertRegex(lineas[0], rf'^BIEN {re.escape(self.servidor())}: conecta con StartTLS( \(TLS[^)]*\))? y su '
                                    rf'certificado vale; la cuenta de búsqueda entra\.$')
        self.assertEqual(lineas[1:], [f'BIEN Encuentra personas con el filtro (uid=%(user)s) debajo de «{PERSONAS}».',
                                      'Todo bien.'])

    def test_con_un_usuario(self):
        lineas = self.prueba('ana.gil')
        self.assertEqual(lineas[2:], [f'     «ana.gil» está en el directorio: {persona("ana.gil")}. Nombre: Ana Gil; '
                                      f'correo: ana.gil@example.org.', f'BIEN {NUEVA}', 'Todo bien.'])

    def test_no_puede(self):
        lineas = self.prueba('admin', sale=1)
        self.assertEqual(lineas[-2:], [f'MAL  {LOCAL}', 'Algo no va: revisa lo marcado con MAL.'])

    def test_no_crea_ni_cambia_nada(self):
        luis = get_user_model().objects.create_user('luis.ortega', password=None, first_name='Luisito')
        antes = list(get_user_model().objects.order_by('pk').values())
        with mock.patch('django_auth_ldap.backend._LDAPUser._get_or_create_user', side_effect=AssertionError) as crea:
            lineas = self.prueba('luis.ortega')
            self.prueba('ana.gil')
            self.prueba()
        crea.assert_not_called()
        self.assertIn('BIEN Puede entrar con su contraseña del dominio. Su cuenta del inventario tiene: Sin permisos.',
                      lineas)
        self.assertEqual(list(get_user_model().objects.order_by('pk').values()), antes)
        self.assertEqual(grupos(luis), [])


# ---------------------------------------------------------------------------------------------- solo lectura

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
    # lo que habla con el directorio
    CON_EL_DIRECTORIO = (('nucleo', 'entrada_ldap.py'), ('nucleo', 'entrada_dominio.py'), ('nucleo', 'dominio.py'),
                         ('nucleo', 'ajustes_dominio.py'), ('nucleo', 'management', 'commands', 'prueba_ldap.py'))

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
        for ruta in (*self.CON_EL_DIRECTORIO, ('Dockerfile',), ('docker', 'local', 'pipeline.sh'),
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
        for ruta in self.CON_EL_DIRECTORIO:
            fichero = raiz.joinpath(*ruta)
            for objeto, _, operacion in map(self.llamada, re.findall(r'\b\w+(?:\.\w+)*\(', fichero.read_text())):
                if operacion not in operaciones:
                    continue
                if operacion in ESCRITURAS_LDAP and f'{objeto}.{operacion}' not in self.NO_SON_DEL_DIRECTORIO:
                    escriben.append(f'{fichero.name}: {objeto}.{operacion}(')
                elif operacion not in ESCRITURAS_LDAP:
                    usadas.add(operacion)
        self.assertEqual(escriben, [])
        self.assertLessEqual({'search_s', 'search_ext_s', 'simple_bind_s', 'start_tls_s', 'unbind_s'}, usadas)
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
    """El paso de las cuentas de Inicio dice cómo entran los compañeros, con el dominio o sin él."""

    def paso(self):
        from nucleo.primeros_pasos import pasos
        return next(p for p in pasos() if p['titulo'] == 'Las cuentas de tus compañeros')

    def test_sin_dominio(self):
        paso = self.paso()
        self.assertEqual(paso['texto'], 'Que entren con su usuario del dominio (Ajustes → Dominio) o, en '
                                        'Administración → Usuarios, cada una con su grupo de permisos: «Solo lectura» '
                                        'o «Uso diario».')
        self.assertEqual(paso['url'], reverse('nucleo:dominio'))

    def test_con_dominio(self):
        with con_ldap():
            sin_servidor()
        self.assertEqual(self.paso()['texto'], 'Con el dominio activado, cada compañero entra con su usuario del '
                                               'dominio y su cuenta se crea sola, en «Solo lectura»: el permiso de '
                                               'edición se lo das en Ajustes → Dominio.')
