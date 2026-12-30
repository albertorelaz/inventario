"""
Pruebas de la lectura de las webs (escaner/webs.py, la lista «Apps encontradas»):
- de verdad, contra servidores HTTP y HTTPS de pruebas en 127.0.0.1 (sin red de fuera): lo que se manda (y lo que
  no), el título (limpio, con sus codificaciones), las redirecciones (las de la misma IP a uno de sus puertos web
  abiertos se siguen; las de otra máquina o a otro puerto solo se apuntan, sin conectarse a él), el límite de bytes,
  el tiempo de espera y el cambio de esquema;
- sin red, adónde redirige: lo que se apunta (un nombre de máquina limpio, LARGO_URL como mucho) y lo que no se
  entiende;
- en el escaneo de puertos, con la lectura simulada: qué puertos se leen (y a qué puertos de su IP puede seguir una
  redirección), lo que se apunta (con su historial firmado «Escáner» y el certificado de Certificados por su huella),
  que no se relee lo leído hace poco, que una lectura que falla no borra lo de antes, que nunca cambia el estado de
  una revisada, que una redirección que no se entiende no impide apuntar la web y que, si la lectura falla entera, el
  escaneo de puertos sigue guardado.
"""
import codecs
import gzip
import hashlib
import http.client
import ipaddress
import os
import socket
import ssl
import tempfile
import threading
import time
from datetime import timedelta
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import serialization
from django.db import DatabaseError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from certificados.models import Certificado
from descubrimiento.models import EstadoWeb, WebEncontrada
from maquinas.models import Maquina
from nucleo.historial import modelo_eventos
from nucleo.models import Ajustes
from nucleo.pruebas import inet, red
from red.models import DireccionIP, PuertoAbierto, Segmento

from . import identificacion, sondas, webs
from .puertos import PUERTOS_COMUNES, SERVICIOS, EscaneoPuertos
from .tests import equipo
from .tests_certificados import clave, firma, nombre


def respuesta(codigo=200, cuerpo=b'', cabeceras=None, largo=True):
    """Una respuesta HTTP/1.1 entera (bytes), con Connection: close y (si largo) Content-Length."""
    partes = [b'HTTP/1.1 %d Pruebas\r\n' % codigo]
    for clave_, valor in (cabeceras or {}).items():
        partes.append(clave_.encode() + b': ' + (valor if isinstance(valor, bytes) else valor.encode()) + b'\r\n')
    if largo:
        partes.append(b'Content-Length: %d\r\n' % len(cuerpo))
    partes.append(b'Connection: close\r\n\r\n')
    return b''.join(partes) + cuerpo


def pagina(titulo, cabeceras=None):
    """Una página HTML con ese título (texto)."""
    cuerpo = f'<!doctype html><html><head><title>{titulo}</title></head><body>Hola</body></html>'.encode()
    return respuesta(200, cuerpo, {'Content-Type': 'text/html; charset=utf-8', **(cabeceras or {})})


def redirige(a, codigo=302):
    return respuesta(codigo, b'', {'Location': a})


def ruta_de(peticion):
    return peticion.split(b'\r\n', 1)[0].split(b' ')[1].decode('ascii')


def cabeceras_de(peticion):
    """{nombre en minúsculas: valor} de una petición."""
    salida = {}
    for linea in peticion.split(b'\r\n\r\n', 1)[0].split(b'\r\n')[1:]:
        nombre_, _, valor = linea.decode('latin-1').partition(':')
        salida[nombre_.strip().lower()] = valor.strip()
    return salida


def contexto_tls(carpeta):
    """Un contexto de servidor TLS con un certificado autofirmado: (contexto, el certificado en DER)."""
    k = clave()
    der, cert = firma(nombre('web.example.org'), k, nombre('web.example.org'), k)
    pem, key = Path(carpeta, 'c.pem'), Path(carpeta, 'k.pem')
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(pem, key)
    return contexto, der


class Servidor:
    """Un servidor de pruebas en 127.0.0.1 (o en otra IP de 127.0.0.0/8: ip), cada conexión en su hilo.
    responde(petición, servidor) da los bytes de la respuesta o una función que recibe la conexión (para lo que no es
    una respuesta normal); si es un dict, {ruta: bytes o función(puerto)}. tls: el contexto de servidor (las conexiones
    van con TLS). antes(conexión): lo que se hace nada más aceptar, antes del saludo TLS (True: ya está, se cierra). Lo
    que llega y no es HTTP (un saludo TLS en un servidor sin TLS), sin_http(conexión, primeros bytes)."""

    def __init__(self, prueba, responde, tls=None, antes=None, sin_http=None, ip='127.0.0.1'):
        self.responde, self.tls, self.antes, self.sin_http = responde, tls, antes, sin_http
        self.peticiones = []
        self.conexiones = 0
        self.sni = []
        self.basta = threading.Event()
        self.escucha = socket.create_server((ip, 0))
        self.puerto = self.escucha.getsockname()[1]
        if tls is not None:
            tls.sni_callback = lambda s, nombre_, c: self.sni.append(nombre_)
        prueba.addCleanup(self.cierra)
        threading.Thread(target=self._acepta, daemon=True).start()

    def cierra(self):
        self.basta.set()
        self.escucha.close()

    def _acepta(self):
        while True:
            try:
                crudo, _ = self.escucha.accept()
            except OSError:
                return
            self.conexiones += 1
            threading.Thread(target=self._atiende, args=(crudo,), daemon=True).start()

    def _atiende(self, crudo):
        conexion = crudo
        try:
            crudo.settimeout(10)
            if self.antes is not None and self.antes(crudo):
                return
            if self.tls is not None:
                conexion = self.tls.wrap_socket(crudo, server_side=True)
            datos = conexion.recv(65536)
            if not datos[:1].isalpha():
                if self.sin_http is not None:
                    self.sin_http(conexion, datos)
                return
            while b'\r\n\r\n' not in datos and len(datos) < 65536:
                trozo = conexion.recv(65536)
                if not trozo:
                    break
                datos += trozo
            self.peticiones.append(datos)
            r = self.responde
            if isinstance(r, dict):
                r = r.get(ruta_de(datos), respuesta(404))
                r = r(self.puerto) if callable(r) else r
            elif callable(r):
                r = r(datos, self)
            if callable(r):
                r(conexion)
            else:
                conexion.sendall(r)
        except OSError:
            pass
        finally:
            conexion.close()
            crudo.close()

    def rutas(self):
        return [ruta_de(p) for p in self.peticiones]


def cuatrocientos(conexion, datos=b''):
    """Lo que hace un servidor HTTP con lo que no es HTTP (un saludo TLS): un 400 y cierra."""
    conexion.sendall(respuesta(400, b'Bad Request'))


class LecturaDeVerdad(SimpleTestCase):
    """lee_una contra servidores de pruebas en 127.0.0.1."""

    def test_lo_que_se_manda_y_lo_que_se_apunta(self):
        srv = Servidor(self, pagina('Intranet de pruebas', {'Server': 'ServidorDePruebas/2.4'}))
        # sin proxy aunque el entorno lo tenga: la lectura va siempre directa
        proxies = {n: 'http://127.0.0.1:9' for n in ('http_proxy', 'HTTP_PROXY', 'https_proxy', 'HTTPS_PROXY')}
        with mock.patch.dict(os.environ, proxies):
            lectura = webs.lee_una('127.0.0.1', srv.puerto)
        self.assertEqual(lectura, webs.Lectura(
            esquema='http', codigo=200, url=f'http://127.0.0.1:{srv.puerto}/', titulo='Intranet de pruebas',
            servidor='ServidorDePruebas/2.4', tipo='text/html'))
        peticion = srv.peticiones[0]
        self.assertTrue(peticion.startswith(b'GET / HTTP/1.1\r\n'))
        self.assertEqual(cabeceras_de(peticion), {
            'host': f'127.0.0.1:{srv.puerto}', 'user-agent': webs.AGENTE,
            'accept': 'text/html,application/xhtml+xml,*/*;q=0.8', 'accept-encoding': 'identity',
            'connection': 'close'})     # ni cookies ni credenciales ni nada más
        self.assertEqual(srv.conexiones, 1)

    def test_https_sin_nombre_y_la_huella_de_su_certificado(self):
        with tempfile.TemporaryDirectory() as carpeta:
            contexto, der = contexto_tls(carpeta)
        srv = Servidor(self, pagina('Consola'), tls=contexto)
        lectura = webs.lee_una('127.0.0.1', srv.puerto, https_primero=True)
        self.assertEqual((lectura.esquema, lectura.codigo, lectura.titulo, lectura.url, lectura.error),
                         ('https', 200, 'Consola', f'https://127.0.0.1:{srv.puerto}/', ''))
        self.assertEqual(lectura.huella, hashlib.sha256(der).hexdigest().upper())
        self.assertEqual(srv.sni, [None])           # se pide a la IP: sin SNI
        self.assertEqual(cabeceras_de(srv.peticiones[0])['host'], f'127.0.0.1:{srv.puerto}')

    def test_redireccion_en_la_misma_ip_se_sigue(self):
        srv = Servidor(self, {
            '/': redirige('/entrar?sesion=abc123'),
            '/entrar?sesion=abc123': lambda p: redirige(f'http://127.0.0.1:{p}/app/;jsessionid=XYZ', 301),
            '/app/;jsessionid=XYZ': pagina('Aplicación de pruebas'),
        })
        lectura = webs.lee_una('127.0.0.1', srv.puerto)
        self.assertEqual(srv.rutas(), ['/', '/entrar?sesion=abc123', '/app/;jsessionid=XYZ'])
        # la URL, sin la sesión (ni lo que va detrás de «;» o «?»)
        self.assertEqual((lectura.codigo, lectura.url, lectura.titulo, lectura.redirige_a, lectura.error),
                         (200, f'http://127.0.0.1:{srv.puerto}/app/', 'Aplicación de pruebas', '', ''))

    def test_redireccion_con_usuario_o_caracteres_raros(self):
        srv = Servidor(self, {
            '/': lambda p: redirige(f'http://usuario:clave@127.0.0.1:{p}/con espacio/ñ?x=<y>'.encode()),
            '/con%20espacio/%C3%B1?x=%3Cy%3E': pagina('Dentro'),
        })
        lectura = webs.lee_una('127.0.0.1', srv.puerto)
        self.assertEqual(lectura.titulo, 'Dentro')
        self.assertEqual(lectura.url, f'http://127.0.0.1:{srv.puerto}/con%20espacio/%C3%B1')
        self.assertNotIn('authorization', cabeceras_de(srv.peticiones[1]))      # el usuario de la URL no se manda

    def test_redireccion_a_otra_maquina_no_se_sigue(self):
        srv = Servidor(self, redirige(
            'https://usuario:clave@intranet.example.org:8443/entrar;jsessionid=1?token=secreto#arriba'))
        lectura = webs.lee_una('127.0.0.1', srv.puerto)
        self.assertEqual((lectura.codigo, lectura.url, lectura.redirige_a, lectura.error),
                         (302, f'http://127.0.0.1:{srv.puerto}/', 'https://intranet.example.org:8443/entrar', ''))
        self.assertEqual(srv.conexiones, 1)
        # otra IP (aunque también sea de esta máquina) es otra máquina
        otra = Servidor(self, lambda peticion, s: redirige(f'http://127.0.0.2:{s.puerto}/'))
        lectura = webs.lee_una('127.0.0.1', otra.puerto)
        self.assertEqual((lectura.redirige_a, lectura.error), (f'http://127.0.0.2:{otra.puerto}/', ''))
        self.assertEqual(otra.conexiones, 1)
        ipv6 = Servidor(self, redirige('https://[2001:db8::10]:8443/entrar?sesion=1'))
        self.assertEqual(webs.lee_una('127.0.0.1', ipv6.puerto).redirige_a, 'https://[2001:db8::10]:8443/entrar')

    def test_a_otro_puerto_de_su_ip_solo_si_es_una_web_abierta(self):
        """A otro puerto de la misma IP, solo si es uno de los puertos web que el escaneo acaba de ver abiertos en ella
        (puertos_web). A cualquier otro (uno cerrado, el 9100 de una impresora, que imprime lo que le llega) no se le
        manda nada: ni se conecta. Se apunta adónde redirige."""
        destino = Servidor(self, {'/entrar?sesion=1': pagina('La de verdad')})
        libre = socket.create_server(('127.0.0.1', 0))
        cerrado = libre.getsockname()[1]
        libre.close()
        origenes = {p: Servidor(self, redirige(f'http://127.0.0.1:{p}/entrar?sesion=1'))
                    for p in (destino.puerto, cerrado, 9100)}
        with mock.patch('socket.create_connection', wraps=socket.create_connection) as conecta:
            # uno de sus puertos web abiertos: se sigue
            srv = origenes[destino.puerto]
            lectura = webs.lee_una('127.0.0.1', srv.puerto, puertos_web={srv.puerto, destino.puerto})
            self.assertEqual((lectura.codigo, lectura.url, lectura.titulo, lectura.redirige_a, lectura.error),
                             (200, f'http://127.0.0.1:{destino.puerto}/entrar', 'La de verdad', '', ''))
            self.assertEqual(destino.rutas(), ['/entrar?sesion=1'])
            # el mismo sin que se haya visto abierto como web, uno cerrado y el de una impresora: no se siguen
            for puerto, srv in origenes.items():
                with self.subTest(puerto=puerto):
                    lectura = webs.lee_una('127.0.0.1', srv.puerto, puertos_web={srv.puerto, 8080})
                    self.assertEqual((lectura.codigo, lectura.url, lectura.titulo, lectura.redirige_a, lectura.error),
                                     (302, f'http://127.0.0.1:{srv.puerto}/', '',
                                      f'http://127.0.0.1:{puerto}/entrar', ''))
        self.assertEqual(destino.conexiones, 1)
        self.assertEqual([c.args[0] for c in conecta.call_args_list],
                         [('127.0.0.1', p) for p in (origenes[destino.puerto].puerto, destino.puerto,
                                                     *(srv.puerto for srv in origenes.values()))])

    def test_demasiadas_redirecciones_en_bucle_o_a_lo_que_no_es_una_web(self):
        srv = Servidor(self, {'/': redirige('/1'), '/1': redirige('/2'), '/2': redirige('/3'), '/3': redirige('/4'),
                              '/4': pagina('Demasiado lejos')})
        lectura = webs.lee_una('127.0.0.1', srv.puerto)
        self.assertEqual(srv.rutas(), ['/', '/1', '/2', '/3'])
        self.assertEqual((lectura.codigo, lectura.url, lectura.titulo, lectura.error),
                         (302, f'http://127.0.0.1:{srv.puerto}/3', '', 'Más de 3 redirecciones: no se siguen más.'))
        bucle = Servidor(self, {'/': redirige('/a'), '/a': redirige('/')})
        lectura = webs.lee_una('127.0.0.1', bucle.puerto)
        self.assertEqual((bucle.rutas(), lectura.error), (['/', '/a'], 'Redirige en bucle.'))
        for destino in ('javascript:alert(1)', 'ftp://192.0.2.10/', 'http://[no-es-ipv6]/', 'http://[v1.a:<b>]/',
                        'http://a b/',
                        # una IPv6 con zona (lo de detrás del «%» puede ser cualquier cosa) y nombres que no lo son
                        'http://[fe80::1%25' + 'a' * 600 + ']/x', 'http://[fe80::1%25\u202eotra\x01]/x',
                        'http://[fe80::1%25a\x00b]/x', 'http://a\x00b.example.org/', 'http://\u202eotra.example.org/'):
            with self.subTest(destino[:40]):
                otro = Servidor(self, redirige(destino))
                lectura = webs.lee_una('127.0.0.1', otro.puerto)
                self.assertEqual((lectura.codigo, lectura.redirige_a, lectura.error),
                                 (302, '', 'Redirige a una URL que no se entiende o que no es una web.'))

    def test_limite_de_bytes(self):
        tarde = b'<html>' + b'a' * 100_000 + b'<title>Tarde</title>'
        pronto = b'<html><title>Pronto</title>' + b'a' * 100_000
        with mock.patch.object(webs, 'MAXIMO', 4096):
            for cuerpo, titulo in ((tarde, ''), (pronto, 'Pronto')):
                with self.subTest(titulo):
                    srv = Servidor(self, respuesta(200, cuerpo, {'Content-Type': 'text/html'}))
                    lectura = webs.lee_una('127.0.0.1', srv.puerto)
                    self.assertEqual((lectura.codigo, lectura.titulo, lectura.error), (200, titulo, ''))
            with mock.patch.object(webs, 'ESPERA', 1):
                # una cabecera que no se acaba: no es HTTP válido (y no se queda leyéndola)
                srv = Servidor(self, b'HTTP/1.1 200 OK\r\nX-Relleno: ' + b'a' * 200_000 + b'\r\n\r\n')
                inicio = time.monotonic()
                lectura = webs.lee_una('127.0.0.1', srv.puerto)
                self.assertEqual((lectura.codigo, lectura.error), (None, 'Su respuesta no es HTTP válido.'))
                self.assertLess(time.monotonic() - inicio, 5)

    def test_no_espera_a_que_acabe_la_pagina(self):
        """Con el </title> ya leído no se espera al resto (una página que no se cierra nunca)."""
        def a_medias(conexion):
            conexion.sendall(respuesta(200, b'<html><head><title>Sin esperar</title>', {'Content-Type': 'text/html'},
                                       largo=False))
            srv.basta.wait(10)
        srv = Servidor(self, lambda peticion, s: a_medias)
        inicio = time.monotonic()
        lectura = webs.lee_una('127.0.0.1', srv.puerto)
        self.assertEqual((lectura.titulo, lectura.error), ('Sin esperar', ''))
        self.assertLess(time.monotonic() - inicio, webs.ESPERA)

    def test_tiempo_de_espera(self):
        def nada(conexion):
            srv.basta.wait(10)
        srv = Servidor(self, lambda peticion, s: nada)
        with mock.patch.object(webs, 'ESPERA', 0.5), mock.patch.object(webs, 'PLAZO', 3):
            inicio = time.monotonic()
            lectura = webs.lee_una('127.0.0.1', srv.puerto)
        self.assertEqual((lectura.codigo, lectura.error), (None, 'No responde en 0.5 s.'))
        self.assertLess(time.monotonic() - inicio, 2.5)
        self.assertEqual(srv.conexiones, 1)             # lo que no responde no se prueba con el otro esquema

        def a_gotas(conexion):
            conexion.sendall(b'HTTP/1.1 200 OK\r\nX-Gotas: ')
            while not otro.basta.wait(0.2):
                conexion.sendall(b'a')
        otro = Servidor(self, lambda peticion, s: a_gotas)
        with mock.patch.object(webs, 'ESPERA', 0.5), mock.patch.object(webs, 'PLAZO', 1.5):
            inicio = time.monotonic()
            lectura = webs.lee_una('127.0.0.1', otro.puerto)
        self.assertEqual((lectura.codigo, lectura.error), (None, 'No acaba de responder en 1.5 s.'))
        self.assertLess(time.monotonic() - inicio, 3)

    def test_del_http_al_https(self):
        with tempfile.TemporaryDirectory() as carpeta:
            contexto, _ = contexto_tls(carpeta)
            contexto_400, _ = contexto_tls(carpeta)
        # un puerto TLS que corta lo que no es TLS
        srv = Servidor(self, pagina('Por HTTPS'), tls=contexto)
        lectura = webs.lee_una('127.0.0.1', srv.puerto)
        self.assertEqual((lectura.esquema, lectura.codigo, lectura.titulo), ('https', 200, 'Por HTTPS'))
        self.assertEqual(srv.conexiones, 2)

        # uno que responde un 400 por HTTP («The plain HTTP request was sent to HTTPS port»)
        def antes(crudo):
            if crudo.recv(1, socket.MSG_PEEK) == b'\x16':
                return False
            crudo.recv(65536)
            crudo.sendall(respuesta(400, b'<title>400 The plain HTTP request was sent to HTTPS port</title>',
                                    {'Content-Type': 'text/html'}))
            return True
        con_400 = Servidor(self, pagina('Por HTTPS'), tls=contexto_400, antes=antes)
        lectura = webs.lee_una('127.0.0.1', con_400.puerto)
        self.assertEqual((lectura.esquema, lectura.codigo, lectura.titulo, lectura.error),
                         ('https', 200, 'Por HTTPS', ''))

    def test_del_https_al_http(self):
        srv = Servidor(self, pagina('Por HTTP'), sin_http=cuatrocientos)
        lectura = webs.lee_una('127.0.0.1', srv.puerto, https_primero=True)
        self.assertEqual((lectura.esquema, lectura.codigo, lectura.titulo, lectura.huella, lectura.error),
                         ('http', 200, 'Por HTTP', '', ''))
        # si el otro tampoco responde, se queda lo del primero (un 400 de verdad, el de una web que no quiere su IP)
        siempre_400 = Servidor(self, respuesta(400, b'<title>Bad Request (400)</title>', {'Content-Type': 'text/html'}),
                               sin_http=cuatrocientos)
        lectura = webs.lee_una('127.0.0.1', siempre_400.puerto)
        self.assertEqual((lectura.esquema, lectura.codigo, lectura.titulo, lectura.error),
                         ('http', 400, 'Bad Request (400)', ''))
        self.assertEqual(siempre_400.conexiones, 2)

    def test_lo_que_no_es_una_web(self):
        def ssh(crudo):
            crudo.sendall(b'SSH-2.0-pruebas\r\n')
            return True
        srv = Servidor(self, b'', antes=ssh)
        lectura = webs.lee_una('127.0.0.1', srv.puerto)
        self.assertEqual((lectura.esquema, lectura.codigo, lectura.error), ('', None, 'Lo que responde no es HTTP.'))
        libre = socket.create_server(('127.0.0.1', 0))
        cerrado = libre.getsockname()[1]
        libre.close()
        self.assertEqual(webs.lee_una('127.0.0.1', cerrado).error, 'Rechaza la conexión.')
        self.assertEqual(webs.lee_una('no es una IP', 80).error, 'No se ha podido leer (ValueError).')

    def test_cada_respuesta_se_cierra(self):
        """La respuesta de cada petición se cierra antes que su conexión, también la que no se lee entera (una página
        larga, una redirección) o no es HTTP: no se queda abierta para cuando la recoja el recolector de basura."""
        respuestas = []

        class Apunta(http.client.HTTPResponse):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                respuestas.append(self)

        def ssh(crudo):
            crudo.sendall(b'SSH-2.0-pruebas\r\n')
            return True
        larga = Servidor(self, respuesta(503, b'<title>Service Unavailable</title>' + b'x' * 100_000,
                                         {'Content-Type': 'text/html'}))
        a_otra = Servidor(self, respuesta(302, b'x' * 1000, {'Location': 'http://otra.example.org/'}))
        no_http = Servidor(self, b'', antes=ssh)
        with mock.patch.object(http.client, 'HTTPResponse', Apunta):
            for srv, codigo in ((larga, 503), (a_otra, 302), (no_http, None)):
                self.assertEqual(webs.lee_una('127.0.0.1', srv.puerto).codigo, codigo)
        self.assertGreaterEqual(len(respuestas), 3)
        self.assertEqual([r.closed for r in respuestas], [True] * len(respuestas))

    def test_tipos_trozos_y_compresion(self):
        casos = (
            # lo que no es HTML no se lee
            (respuesta(200, b'{"t": "<title>No</title>"}', {'Content-Type': 'application/json'}), '',
             'application/json'),
            (respuesta(200, gzip.compress(b'<title>Comprimida</title>'),
                       {'Content-Type': 'text/html', 'Content-Encoding': 'gzip'}), 'Comprimida', 'text/html'),
            (respuesta(200, b'7\r\n<title>\r\n8\r\nA trozos\r\n8\r\n</title>\r\n0\r\n\r\n',
                       {'Content-Type': 'text/html', 'Transfer-Encoding': 'chunked'}, largo=False),
             'A trozos', 'text/html'),
            # un tipo que no lo parece: sin tipo (y se busca el título)
            (respuesta(200, b'<title>Sin tipo</title>', {'Content-Type': 'text/html<script>'}), 'Sin tipo', ''),
        )
        for r, titulo, tipo in casos:
            with self.subTest(titulo or tipo):
                srv = Servidor(self, r)
                lectura = webs.lee_una('127.0.0.1', srv.puerto)
                self.assertEqual((lectura.codigo, lectura.titulo, lectura.tipo), (200, titulo, tipo))
        srv = Servidor(self, respuesta(204, b'', {'Server': b'Servidor\x01 de \xc3\xb1 \xe2\x80\xae pruebas'}))
        self.assertEqual(webs.lee_una('127.0.0.1', srv.puerto).servidor, 'Servidor de ñ pruebas')


class ElTitulo(SimpleTestCase):
    """titulo_de y limpio, sin red."""

    def test_limpio(self):
        casos = (
            (b'<title>Hola &amp; adi&#243;s</title>', 'Hola & adiós'),
            (b'<TITLE id="t">\n\t Panel   de\r\ncontrol </TITLE >', 'Panel de control'),
            (b'<!-- <title>Viejo</title> --><title>Nuevo</title>', 'Nuevo'),
            (b'<titlex>No</titlex><title>S\xc3\xad</title>', 'Sí'),
            (b'<html>sin titulo</html>', ''),
            (b'<title>Sin cerrar', 'Sin cerrar'),
            (b'<title><b>x</b></title>', '<b>x</b>'),                  # dentro del título no hay etiquetas
            (b'<title>&lt;script&gt;alert(1)&lt;/script&gt;</title>', '<script>alert(1)</script>'),
            ('<title>Uno\x00\x1b[31mDos\u202eTres\u200bCuatro\u2028Cinco</title>'.encode(),
             'Uno [31mDosTresCuatro Cinco'),
            (b'<title>' + b'a' * 500 + b'</title>', 'a' * 199 + '…'),
            (b'<title>' + b'&#x202E;' * 2 + b'Al rev\xc3\xa9s</title>', 'Al revés'),
        )
        for datos, titulo in casos:
            with self.subTest(datos[:40]):
                self.assertEqual(webs.titulo_de(datos), titulo)
        self.assertEqual(webs.limpio('  uno\n\tdos  ', 200), 'uno dos')
        self.assertEqual(webs.limpio('abcdef', 4), 'abc…')

    def test_las_codificaciones(self):
        casos = (
            ('<title>Señal</title>'.encode(), '', 'Señal'),                                    # UTF-8 sin decir
            ('<title>Señal</title>'.encode('latin-1'), '', 'Señal'),                           # si no, windows-1252
            (b'<title>\x80</title>', 'text/html; charset=ISO-8859-1', '€'),                    # latin-1 es 1252
            (b'<meta charset="windows-1252"><title>Caf\xe9</title>', '', 'Café'),
            (b'<meta http-equiv="Content-Type" content="text/html; charset=shift_jis"><title>'
             + 'テスト'.encode('shift_jis') + b'</title>', '', 'テスト'),
            ('<meta charset="iso-8859-1"><title>Señal</title>'.encode(), 'text/html; charset="utf-8"', 'Señal'),
            (codecs.BOM_UTF16_LE + '<title>Señal</title>'.encode('utf-16-le'), 'text/html; charset=latin-1',
             'Señal'),
            ('<meta charset="utf-16"><title>Señal</title>'.encode(), '', 'Señal'),             # UTF-16 en un <meta>
            ('<title>Señal</title>ñ'.encode()[:-1], '', 'Señal'),                              # cortada a medias
            # las que no son de una página no se usan
            (b'<title>+ADw-script+AD4-</title>', 'text/html; charset=utf-7', '+ADw-script+AD4-'),
            (b'<title>SG9sYQ==</title>', 'text/html; charset=base64', 'SG9sYQ=='),
            (b'<title>Uryyb</title>', 'text/html; charset=rot13', 'Uryyb'),
            (b'<title>Hola</title>', 'text/html; charset=x-inventada', 'Hola'),
            (b'<meta charset="../../etc"><title>Hola</title>', '', 'Hola'),
        )
        for datos, tipo, titulo in casos:
            with self.subTest(tipo or datos[:30]):
                self.assertEqual(webs.titulo_de(datos, tipo), titulo)


class AdondeRedirige(SimpleTestCase):
    """_destino y _url, sin red: lo que se apunta de una redirección que no se sigue."""
    IP = ipaddress.ip_address('10.20.0.31')

    def destino(self, location):
        return webs._destino(self.IP, 'http', 80, '/', location)

    def test_lo_que_se_apunta(self):
        for location, apuntada in (
                ('http://Intranet.Example.org:8080/a/b;s=1?sesion=1#x', 'http://intranet.example.org:8080/a/b'),
                ('https://intranet.example.org./', 'https://intranet.example.org./'),
                # un nombre con otras letras, como lo pide un navegador
                ('https://Bücher.example.org/x', 'https://xn--bcher-kva.example.org/x'),
                ('http://[2001:DB8::10]/x', 'http://[2001:db8::10]/x'),
                # una ruta larga: sin ella, para no pasar de LARGO_URL
                ('http://intranet.example.org/' + 'r' * 600, 'http://intranet.example.org/')):
            with self.subTest(location[:40]):
                self.assertEqual(self.destino(location), apuntada)
        # a la misma IP: lo que se pide (si es uno de sus puertos web abiertos), a la IP (sin nombre)
        self.assertEqual(self.destino('https://10.20.0.31:9100/x?y=1'), ('https', 9100, '/x?y=1', ''))
        self.assertEqual(webs._url('http', 'a' * 600, 80, '/x'), '')

    def test_la_de_una_pedida_por_su_nombre(self):
        """Pedida por un nombre, la que va a ese mismo nombre (o a la IP) es de la misma IP: se pide con él (el nombre
        no se busca en el DNS). La que va a otro nombre, aunque sea de la misma máquina, se apunta y no se sigue."""
        def destino(location, nombre='intranet.example.org'):
            return webs._destino(self.IP, 'http', 80, '/', location, nombre)
        self.assertEqual(destino('/entrar?x=1'), ('http', 80, '/entrar?x=1', 'intranet.example.org'))
        self.assertEqual(destino('https://Intranet.Example.org./x'), ('https', 443, '/x', 'intranet.example.org'))
        self.assertEqual(destino('https://10.20.0.31:8443/'), ('https', 8443, '/', ''))
        self.assertEqual(destino('https://www.intranet.example.org/'), 'https://www.intranet.example.org/')
        self.assertEqual(destino('https://otra.example.org/'), 'https://otra.example.org/')
        # pedida a la IP, la que va a un nombre no se sigue, como siempre (no se sabe si es de esta IP)
        self.assertEqual(self.destino('https://intranet.example.org/'), 'https://intranet.example.org/')

    def test_lo_que_no_se_entiende(self):
        for location in (
                # una IPv6 con zona: lo de detrás del «%» puede ser cualquier cosa, también caracteres de control o un
                # NUL, que la base de datos no admite
                'http://[fe80::1%25' + 'a' * 600 + ']/x', 'http://[fe80::1%25\u202eotra\x01]/x',
                'http://[fe80::1%25a\x00b]/x', 'http://[fe80::1%25eth0]/x',
                # un nombre que no lo es: con caracteres de control, de cambiar el sentido de la escritura o
                # demasiado largo
                'http://a\x00b.example.org/x', 'http://a\x01b.example.org/x', 'http://\u202eotra.example.org/x',
                'http://' + 'a' * 64 + '.example.org/x', 'http://' + '.'.join(['a' * 63] * 4) + '/x'):
            with self.subTest(location[:40]):
                self.assertIsNone(self.destino(location))


class QuePuertos(SimpleTestCase):
    def test_los_puertos_web(self):
        self.assertLessEqual(webs.PUERTOS_WEB, set(PUERTOS_COMUNES))
        self.assertLessEqual(webs.SERVICIOS_WEB, set(SERVICIOS.values()))
        for p in (80, 443, 81, 85, 8001, 8002, 8080, 8082, 8083, 8090, 8181, 8443, 7443, 10443, 8006, 10000):
            self.assertIn(p, webs.PUERTOS_WEB)
        # ni gestión remota, ni APIs, ni bases de datos, ni impresoras, ni lo que no es HTTP
        for p in (22, 5985, 5986, 2375, 2376, 6443, 1433, 1521, 3306, 5432, 6379, 9200, 27017, 9100, 631, 8009, 3389):
            self.assertNotIn(p, webs.PUERTOS_WEB)
        self.assertIn(443, webs.HTTPS_PRIMERO)
        self.assertNotIn(80, webs.HTTPS_PRIMERO)

    def test_lo_de_windows_que_habla_http_no_es_una_web(self):
        """WSD y WinRM hablan HTTP (por HTTP.sys) sin ser una página: no se leen como web, aunque se haya visto que
        hablan HTTP (o TLS) o alguien les haya puesto un servicio web. Los demás que hablan HTTP, en cualquier
        puerto, sí."""
        self.assertEqual(webs.NO_SON_WEB, {5357, 5358, 5985, 5986, 47001})
        self.assertFalse(webs.NO_SON_WEB & webs.PUERTOS_WEB)
        for puerto, servicio, visto in ((5357, '', 'wsd'), (5358, '', 'wsd'), (5985, 'winrm', 'winrm'),
                                        (5986, 'winrm-https', 'winrm'), (47001, '', 'winrm'), (5357, 'http', 'http')):
            with self.subTest(puerto=puerto, visto=visto):
                self.assertIsNone(webs.como_web(servicio, puerto, visto, http=True, tls=puerto in (5358, 5986)))
        self.assertIs(webs.como_web('', 5000, 'http', http=True), False)
        self.assertIs(webs.como_web('', 5987, 'https', http=True, tls=True), True)


class LecturaEnElEscaneo(TestCase):
    """La lectura en el escaneo de puertos, con lee_una simulada."""

    @classmethod
    def setUpTestData(cls):
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        cls.web1 = equipo('web1', '02:00:00:00:02:01', '10.20.0.31/23', nombre_dns='web1.example.org')
        cls.sin_maquina = DireccionIP.objects.create(direccion=inet('10.20.0.32/23'))
        cls.excluida = equipo('rayos-x', '02:00:00:00:02:03', '10.20.0.33/23')
        Maquina.objects.filter(nombre='rayos-x').update(excluir_descubrimiento=True)
        cls.cert = Certificado.objects.create(nombre_comun='web1.example.org', caducidad=timezone.localdate() +
                                              timedelta(days=200), huella='AB' * 32)

    ABIERTOS = {'10.20.0.31': {22, 80, 443, 5432, 8080, 9100}, '10.20.0.32': {8000}, '10.20.0.33': {80}}

    def lecturas(self, titulo='Intranet'):
        return {
            ('10.20.0.31', 80): webs.Lectura(esquema='http', codigo=301, url='http://10.20.0.31/',
                                             redirige_a='https://web1.example.org/'),
            ('10.20.0.31', 443): webs.Lectura(esquema='https', codigo=200, url='https://10.20.0.31/',
                                              titulo=titulo, servidor='ServidorDePruebas', tipo='text/html',
                                              huella='AB' * 32),
            ('10.20.0.32', 8000): webs.Lectura(esquema='http', codigo=200, url='http://10.20.0.32:8000/',
                                               titulo='Sin máquina'),
        }

    def escanea(self, abiertos=None, lecturas=None):
        """Devuelve (escaneo, llamadas a lee_una a la IP, salida); las de por nombre, en self.por_nombre. lecturas =
        {(ip, puerto): Lectura} o, por nombre, {(ip, puerto, nombre): Lectura}; la que no está, no responde HTTP."""
        abiertos = self.ABIERTOS if abiertos is None else abiertos
        lecturas = self.lecturas() if lecturas is None else lecturas
        llamadas, salida, por_nombre = [], [], []
        self.puertos_web = {}           # {(ip, puerto): los puertos a los que puede seguir una redirección}

        def lector(ip, puerto, https_primero=False, puertos_web=frozenset(), nombre=''):
            if nombre:
                por_nombre.append((ip, puerto, https_primero, nombre))
                return lecturas.get((ip, puerto, nombre), webs.Lectura(error='Lo que responde no es HTTP.'))
            llamadas.append((ip, puerto, https_primero))
            self.puertos_web[(ip, puerto)] = puertos_web
            return lecturas.get((ip, puerto), webs.Lectura(error='Lo que responde no es HTTP.'))
        with mock.patch.object(sondas, 'abiertos', side_effect=lambda o: {ip: set(abiertos.get(ip, ())) for ip in o}), \
                mock.patch.object(sondas, 'nombres_dns', return_value={}), \
                mock.patch.object(sondas, 'certificado', return_value=None), \
                mock.patch.object(identificacion, 'lee', return_value=identificacion.Resultado()), \
                mock.patch.object(webs, 'lee_una', side_effect=lector):
            e = EscaneoPuertos(salida=salida.append).ejecuta(Ajustes.actuales())
        self.por_nombre = sorted(por_nombre)
        return e, sorted(llamadas), salida

    def web(self, ip, puerto, host=''):
        return WebEncontrada.objects.get(puerto__ip__direccion=inet(f'{ip}/23'), puerto__puerto=puerto, host=host)

    def hace(self, horas):
        """Como si todas se hubieran leído hace esas horas."""
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=horas))

    def test_lee_los_puertos_web_y_apunta_lo_que_responden(self):
        e, llamadas, salida = self.escanea()
        # ni el 22, el 5432 o el 9100 ni la máquina excluida; el 443, primero por HTTPS
        self.assertEqual(llamadas, [('10.20.0.31', 80, False), ('10.20.0.31', 443, True), ('10.20.0.31', 8080, False),
                                    ('10.20.0.32', 8000, False)])
        # una redirección a otro puerto de su IP solo se sigue a sus puertos web abiertos (ni al 22, ni al 5432, ni al
        # 9100 de una impresora)
        web1 = frozenset({80, 443, 8080})
        self.assertEqual(self.puertos_web, {('10.20.0.31', 80): web1, ('10.20.0.31', 443): web1,
                                            ('10.20.0.31', 8080): web1, ('10.20.0.32', 8000): frozenset({8000})})
        self.assertEqual(WebEncontrada.objects.count(), 4)
        https = self.web('10.20.0.31', 443)
        self.assertEqual((https.esquema, https.codigo, https.url, https.titulo, https.servidor, https.tipo,
                          https.certificado, https.error, https.estado),
                         ('https', 200, 'https://10.20.0.31/', 'Intranet', 'ServidorDePruebas', 'text/html', self.cert,
                          '', EstadoWeb.NUEVA))
        self.assertEqual((https.primera_vez, https.ultima_vez, https.leida), (e.ahora, e.ahora, e.ahora))
        http = self.web('10.20.0.31', 80)
        self.assertEqual((http.codigo, http.redirige_a, http.certificado), (301, 'https://web1.example.org/', None))
        sin_web = self.web('10.20.0.31', 8080)
        self.assertEqual((sin_web.esquema, sin_web.codigo, sin_web.error), ('', None, 'Lo que responde no es HTTP.'))
        self.assertEqual(self.web('10.20.0.32', 8000).titulo, 'Sin máquina')        # una IP sin máquina, también
        eventos = modelo_eventos(WebEncontrada).objects.filter(pgh_obj_id=https.pk).select_related('pgh_context')
        self.assertEqual({(ev.pgh_context.metadata['usuario'], ev.pgh_context.metadata['motivo']) for ev in eventos},
                         {('Escáner', 'Leída en https://10.20.0.31')})
        # y por su nombre (el DNS de la IP), los que han respondido: ese nombre no responde (no se apunta)
        self.assertEqual(self.por_nombre, [('10.20.0.31', 80, False, 'web1.example.org'),
                                           ('10.20.0.31', 443, True, 'web1.example.org')])
        self.assertIn('Webs: 4 puertos web, 4 leídos, 3 responden, 3 nuevas, 2 lecturas por nombre (2 sin nada '
                      'distinto de lo de su IP: no se apuntan)', salida)
        self.assertEqual(len(e.webs.nuevas), 3)

    def test_no_relee_lo_leido_hace_poco(self):
        self.escanea()
        e, llamadas, salida = self.escanea()
        self.assertEqual(llamadas, [])
        self.assertIn('Webs: 4 puertos web, 0 leídos, 0 responden, 0 nuevas, 4 leídos hace poco (no se releen)',
                      salida)
        self.assertEqual(set(WebEncontrada.objects.values_list('ultima_vez', flat=True)), {e.ahora})   # vistas, sí
        self.hace(3)            # la que falló se vuelve a probar; las que respondieron, aún no
        _, llamadas, _ = self.escanea()
        self.assertEqual(llamadas, [('10.20.0.31', 8080, False)])
        self.hace(21)
        _, llamadas, _ = self.escanea()
        self.assertEqual(len(llamadas), 4)

    def test_una_lectura_que_falla_no_borra_lo_de_antes(self):
        self.escanea()
        https = self.web('10.20.0.31', 443)
        eventos = modelo_eventos(WebEncontrada).objects.filter(pgh_obj_id=https.pk)
        antes = eventos.count()
        self.hace(21)
        lecturas = self.lecturas()
        lecturas[('10.20.0.31', 443)] = webs.Lectura(error='No responde en 5 s.')
        e, _, _ = self.escanea(lecturas=lecturas)
        https.refresh_from_db()
        self.assertEqual((https.codigo, https.titulo, https.certificado, https.error, https.leida),
                         (200, 'Intranet', self.cert, 'No responde en 5 s.', e.ahora))
        self.assertEqual(eventos.count(), antes)        # el error no es un cambio del historial
        self.hace(21)
        self.escanea(lecturas=self.lecturas(titulo='Intranet nueva'))
        https.refresh_from_db()
        self.assertEqual((https.titulo, https.error), ('Intranet nueva', ''))
        self.assertEqual(eventos.count(), antes + 1)

    def test_la_que_no_respondia_y_ahora_si(self):
        """Cambia todo lo leído (en escaner/tests_cuenta.py, con la cuenta del escáner: solo puede esas columnas)."""
        self.escanea(lecturas={})
        self.assertEqual(set(WebEncontrada.objects.values_list('esquema', 'codigo')), {('', None)})
        self.hace(3)
        lecturas = self.lecturas()
        lecturas[('10.20.0.31', 8080)] = webs.Lectura(
            esquema='https', codigo=302, url='https://10.20.0.31:8080/', titulo='Panel', servidor='ServidorDePruebas',
            tipo='text/html', redirige_a='https://web1.example.org/panel', huella='AB' * 32)
        e, _, salida = self.escanea(lecturas=lecturas)
        web = self.web('10.20.0.31', 8080)
        self.assertEqual((web.esquema, web.codigo, web.url, web.titulo, web.servidor, web.tipo, web.redirige_a,
                          web.certificado, web.error, web.leida, web.modificado >= e.ahora),
                         ('https', 302, 'https://10.20.0.31:8080/', 'Panel', 'ServidorDePruebas', 'text/html',
                          'https://web1.example.org/panel', self.cert, '', e.ahora, True))
        self.assertIn('Webs: 4 puertos web, 4 leídos, 4 responden, 4 nuevas, 3 lecturas por nombre (3 sin nada '
                      'distinto de lo de su IP: no se apuntan)', salida)    # nuevas en la lista

    def test_una_redireccion_que_no_se_entiende_no_impide_apuntarla(self):
        """Lo que llegaba tal cual a «Redirige a» (una IPv6 con una zona de 600 caracteres, que no cabe; caracteres de
        control; un NUL, que la base de datos no admite) ahora no se entiende: la web se apunta, con su error."""
        lecturas = {}
        for puerto, location in ((80, 'http://[fe80::1%25' + 'a' * 600 + ']/x'),
                                 (443, 'http://[fe80::1%25\u202eotra\x01]/x'), (8080, 'http://[fe80::1%25a\x00b]/x')):
            srv = Servidor(self, redirige(location))
            lecturas[('10.20.0.31', puerto)] = webs.lee_una('127.0.0.1', srv.puerto)
        e, _, _ = self.escanea(lecturas=lecturas)
        self.assertEqual(e.webs.errores, [])
        for puerto in (80, 443, 8080):
            with self.subTest(puerto=puerto):
                web = self.web('10.20.0.31', puerto)
                self.assertEqual((web.esquema, web.codigo, web.redirige_a, web.error),
                                 ('http', 302, '', 'Redirige a una URL que no se entiende o que no es una web.'))

    def test_no_cambia_el_estado_ni_la_revision(self):
        self.escanea()
        WebEncontrada.objects.filter(puerto__puerto=443).update(estado=EstadoWeb.DESCARTADA, comentarios='No es nada')
        self.hace(21)
        self.escanea(lecturas=self.lecturas(titulo='Otro título'))
        https = self.web('10.20.0.31', 443)
        self.assertEqual((https.titulo, https.estado, https.comentarios),
                         ('Otro título', EstadoWeb.DESCARTADA, 'No es nada'))

    def test_wsd_y_winrm_no_se_leen_aunque_hablen_http(self):
        """El 5357 (WSD) y el 5985 (WinRM) de un Windows hablan HTTP: se escanean e identifican, pero no se leen ni se
        apuntan como web. La que ya estaba apuntada (de antes) se queda como estaba, con su estado: no se lee ni se ve,
        y es la limpieza la que la quita si nadie la ha revisado (o se descarta con su filtro)."""
        abiertos = {'10.20.0.31': {80, 443, 5357, 5985}}
        self.escanea(abiertos)
        PuertoAbierto.objects.filter(ip=self.web1, puerto=5357).update(http=True, servicio_visto='wsd')
        PuertoAbierto.objects.filter(ip=self.web1, puerto=5985).update(http=True, servicio_visto='winrm')
        antes = timezone.now() - timedelta(days=2)
        de_antes = WebEncontrada.objects.create(
            puerto=PuertoAbierto.objects.get(ip=self.web1, puerto=5357), esquema='http', codigo=503,
            url='http://10.20.0.31:5357/', titulo='Service Unavailable', servidor='Microsoft-HTTPAPI/2.0',
            primera_vez=antes, ultima_vez=antes, leida=antes)
        self.hace(21)
        e, llamadas, _ = self.escanea(abiertos)
        self.assertEqual(llamadas, [('10.20.0.31', 80, False), ('10.20.0.31', 443, True)])
        self.assertFalse(WebEncontrada.objects.filter(puerto__puerto=5985).exists())
        de_antes.refresh_from_db()
        self.assertEqual((de_antes.estado, de_antes.ultima_vez, de_antes.titulo), (EstadoWeb.NUEVA, antes,
                                                                                   'Service Unavailable'))
        # sin clasificar, se clasifica con lo guardado, como las demás de antes
        self.assertEqual((de_antes.categoria, de_antes.producto), ('windows', 'WSD (dispositivos de Windows)'))

    def test_si_la_lectura_falla_el_escaneo_sigue(self):
        with mock.patch.object(webs, 'lee', side_effect=RuntimeError('sin red')), \
                self.assertLogs('escaner.puertos', 'ERROR') as log:
            e, _, salida = self.escanea()
        self.assertIsNone(e.webs)
        self.assertIn('  !! No se pudieron leer las webs: RuntimeError: sin red', salida)
        self.assertIn('no se pudieron leer las webs', log.output[0])           # en el log, con su traza
        self.assertIn('RuntimeError: sin red', log.output[0])
        self.assertTrue(PuertoAbierto.objects.filter(ip=self.web1, puerto=443).exists())
        self.assertEqual(Ajustes.actuales().ultimo_escaneo_puertos, e.ahora)
        # y si una no se puede apuntar, las demás sí
        apunta = webs.apunta

        def falla_una(objetivo, *args):
            if objetivo.puerto == 80:
                raise DatabaseError('sin permiso')
            return apunta(objetivo, *args)
        with mock.patch.object(webs, 'apunta', side_effect=falla_una):
            e, _, salida = self.escanea()
        self.assertEqual(e.webs.errores, [('http://10.20.0.31', 'sin permiso')])
        self.assertIn('  !! http://10.20.0.31: sin permiso', salida)
        self.assertEqual(WebEncontrada.objects.count(), 3)
