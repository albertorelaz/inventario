"""
Lo que pone el proxy y solo vale si viene de él, y la configuración TLS
y de cabeceras del proxy:
- X-Forwarded-For y X-Forwarded-Proto solo cuentan si la petición viene del proxy (INVENTARIO_PROXIES): quien llega
  directo a gunicorn no se hace pasar por la IP del primer acceso ni por HTTPS;
- el primer acceso crea una sola cuenta aunque lleguen dos a la vez (candado de PostgreSQL);
- nginx: sin versión en ninguna respuesta, solo suites ECDHE con cifrado autenticado en TLS 1.2, sin tickets de sesión,
  y X-Forwarded-For con la IP de quien se conecta (no la que traiga el navegador).
"""
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from . import proxy
from .acceso import ip_cliente
from .tests_servidor import PROXY, bloques_server

PC_ADMIN = '10.20.0.50'
URL = '/cuentas/primer-acceso/'


@override_settings(INVENTARIO_PRIMER_ACCESO=[PC_ADMIN], SECURE_SSL_REDIRECT=False)
class SoloDelProxy(TestCase):
    def test_directo_a_gunicorn_no_se_elige_la_ip(self):
        """Desde el propio servidor (la IP del puente de Docker) o desde otro contenedor, con la IP del PC del
        administrador en X-Forwarded-For: como si no la llevara."""
        with override_settings(INVENTARIO_PROXIES=['10.254.1.2']):
            r = self.client.get(URL, REMOTE_ADDR='10.254.1.1', HTTP_X_FORWARDED_FOR=PC_ADMIN,
                                HTTP_X_FORWARDED_PROTO='https')
            self.assertEqual(r.status_code, 403)
            r = self.client.post(URL, {'usuario': 'intruso', 'clave1': 'caballo-bateria-grapa',
                                       'clave2': 'caballo-bateria-grapa'},
                                 REMOTE_ADDR='10.254.1.1', HTTP_X_FORWARDED_FOR=PC_ADMIN)
            self.assertEqual(r.status_code, 403)
            self.assertFalse(get_user_model().objects.exists())
            # por el proxy, sí
            self.assertEqual(self.client.get(URL, REMOTE_ADDR='10.254.1.2', HTTP_X_FORWARDED_FOR=PC_ADMIN).status_code,
                             200)

    def test_el_proxy_por_su_nombre(self):
        """«proxy», el nombre del servicio en compose.yaml: lo resuelve el DNS de Docker (aquí, de mentira)."""
        proxy._resueltas.clear()
        with override_settings(INVENTARIO_PROXIES=['proxy']), \
                mock.patch('nucleo.proxy.socket.getaddrinfo', return_value=[(2, 1, 6, '', ('10.254.1.2', 0))]) as dns:
            f = RequestFactory()
            self.assertEqual(ip_cliente(f.get('/', REMOTE_ADDR='10.254.1.2', HTTP_X_FORWARDED_FOR=PC_ADMIN)), PC_ADMIN)
            self.assertEqual(ip_cliente(f.get('/', REMOTE_ADDR='10.254.1.9', HTTP_X_FORWARDED_FOR=PC_ADMIN)),
                             '10.254.1.9')
        dns.assert_called_once()            # se guarda un rato: no se pregunta al DNS en cada petición
        proxy._resueltas.clear()
        # fuera de Docker el nombre no se resuelve: no hay proxy
        with override_settings(INVENTARIO_PROXIES=['proxy']), \
                mock.patch('nucleo.proxy.socket.getaddrinfo', side_effect=OSError(-2, 'Name or service not known')):
            self.assertEqual(proxy.ips_del_proxy(), frozenset())
        proxy._resueltas.clear()

    @override_settings(SECURE_SSL_REDIRECT=True, INVENTARIO_PROXIES=['10.254.1.2'])
    def test_tampoco_se_inventa_https(self):
        r = self.client.get('/cuentas/login/', REMOTE_ADDR='10.254.1.1', HTTP_X_FORWARDED_PROTO='https')
        self.assertEqual(r.status_code, 301)
        self.assertTrue(r['Location'].startswith('https://'))
        r = self.client.get('/cuentas/login/', REMOTE_ADDR='10.254.1.2', HTTP_X_FORWARDED_PROTO='https')
        self.assertEqual(r.status_code, 200)

    def test_el_primer_acceso_con_candado(self):
        """Dos a la vez no crean dos cuentas: la cuenta se crea con un candado de PostgreSQL y mirando otra vez,
        dentro, que no haya ninguna."""
        datos = {'usuario': 'admin', 'clave1': 'caballo-bateria-grapa', 'clave2': 'caballo-bateria-grapa'}
        with CaptureQueriesContext(connection) as consultas:
            r = self.client.post(URL, datos, REMOTE_ADDR=PC_ADMIN)
        self.assertRedirects(r, '/', fetch_redirect_response=False)
        self.assertTrue(any('pg_advisory_xact_lock' in c['sql'] for c in consultas.captured_queries))
        # si otra la creó mientras: no se crea otra
        self.client.logout()
        with mock.patch('nucleo.acceso.get_user_model') as modelo:
            modelo.return_value.objects.exists.side_effect = [False, True]
            r = self.client.post(URL, {**datos, 'usuario': 'otra'}, REMOTE_ADDR=PC_ADMIN)
        self.assertRedirects(r, '/cuentas/login/', fetch_redirect_response=False)
        self.assertEqual(list(get_user_model().objects.values_list('username', flat=True)), ['admin'])


def directivas_de_fuera(conf):
    """Las directivas de nginx.conf que están fuera de los bloques server (las que valen para todos)."""
    conf = re.sub(r'#[^\n]*', '', conf)
    fuera, nivel, actual = [], 0, ''
    for c in conf:
        if c == '{':
            nivel += 1
            actual = ''
        elif c == '}':
            nivel -= 1
            actual = ''
        elif c == ';':
            if nivel == 0 and actual.strip():
                fuera.append(' '.join(actual.split()))
            actual = ''
        else:
            actual += c
    return fuera


class Nginx(SimpleTestCase):
    def setUp(self):
        self.conf = (PROXY / 'nginx.conf').read_text(encoding='utf-8')
        self.fuera = directivas_de_fuera(self.conf)
        self.bloques = bloques_server(self.conf)

    def test_sin_version_en_ninguna_respuesta(self):
        """En todos los server: el 443, la redirección del 80 y la de los otros dos puertos."""
        self.assertIn('server_tokens off', self.fuera)
        for bloque in self.bloques:
            self.assertFalse([d for d in bloque if d.startswith('server_tokens') and d != 'server_tokens off'])

    def test_tls_como_la_ccn_stic_807(self):
        self.assertIn('ssl_protocols TLSv1.2 TLSv1.3', self.fuera)
        [suites] = [d.split()[1] for d in self.fuera if d.startswith('ssl_ciphers ')]
        for suite in suites.split(':'):
            with self.subTest(suite):
                # intercambio ECDHE (secreto perfecto hacia delante) y cifrado autenticado: ni CBC, ni SHA-1, ni RSA
                self.assertRegex(suite, r'^ECDHE-(ECDSA|RSA)-(AES(128|256)-GCM-SHA(256|384)|CHACHA20-POLY1305)$')
        self.assertIn('ssl_session_tickets off', self.fuera)
        self.assertIn('ssl_prefer_server_ciphers off', self.fuera)
        # ningún server lo cambia por su cuenta
        for bloque in self.bloques:
            self.assertFalse([d for d in bloque if d.startswith(('ssl_protocols', 'ssl_ciphers', 'ssl_session_tickets'))])

    def test_x_forwarded_for_con_la_ip_de_quien_se_conecta(self):
        cabeceras = re.findall(r'proxy_set_header X-Forwarded-For (\S+);', self.conf)
        self.assertTrue(cabeceras)
        self.assertEqual(set(cabeceras), {'$remote_addr'})
        self.assertEqual(set(re.findall(r'proxy_set_header X-Forwarded-Proto (\S+);', self.conf)), {'https'})

    def test_el_proxy_es_el_de_compose(self):
        """El nombre por defecto de INVENTARIO_PROXIES es el del servicio del proxy en compose.yaml."""
        from .tests_servidor import COMPOSE, servicios
        self.assertIn(settings.INVENTARIO_PROXIES[0], servicios(COMPOSE.read_text(encoding='utf-8')))
        self.assertTrue(Path(PROXY / 'nginx.conf').is_file())
