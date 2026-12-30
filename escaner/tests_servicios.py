"""
Pruebas de la identificación de servicios (escaner/servicios.py), de verdad, contra servidores de pruebas en 127.0.0.1
(sin red de fuera) que hablan cada protocolo: lo que se reconoce de cada saludo (SSH, FTP, SMTP, POP3, IMAP, Telnet,
VNC, MySQL y MariaDB, PostgreSQL, Redis, Memcached, AJP, JDWP, Java RMI, MongoDB, AMQP, MQTT, RDP, Zookeeper, HTTP y
HTTPS, con sus certificados), con su riesgo; lo que se manda (y lo que no: ni usuarios ni contraseñas, nada a los
puertos de NO_SE_TOCAN); lo que no es de fiar (basura, respuestas enormes, lentas o que no acaban, tamaños que
mienten, caracteres de control) y lo que se reconoce de una respuesta HTTP (Docker, Kubernetes, el kubelet,
Elasticsearch, etcd, Consul, Jenkins, Prometheus...) sin pedir nada más. Y que el resultado son datos simples, que van
y vuelven en JSON limpios.
"""
import hashlib
import json
import socket
import ssl
import struct
import tempfile
import threading
import time
from unittest import mock

from django.test import SimpleTestCase

from . import servicios
from .servicios import Identificado, identifica
from .tests_webs import contexto_tls


class Escucha:
    """Un servidor TCP de pruebas en 127.0.0.1: cada conexión en su hilo, con atiende(conexión). Lo que llega por cada
    una se apunta en recibido (una lista de bytes por conexión). tls: un contexto de servidor (la conexión va con
    TLS)."""

    def __init__(self, prueba, atiende, tls=None):
        self.atiende, self.tls = atiende, tls
        self.recibido = []
        self.escucha = socket.create_server(('127.0.0.1', 0))
        self.puerto = self.escucha.getsockname()[1]
        prueba.addCleanup(self.escucha.close)
        threading.Thread(target=self._acepta, daemon=True).start()

    @property
    def conexiones(self):
        return len(self.recibido)

    def todo(self):
        return b''.join(bytes(r) for r in self.recibido)

    def _acepta(self):
        while True:
            try:
                crudo, _ = self.escucha.accept()
            except OSError:
                return
            registro = bytearray()
            self.recibido.append(registro)
            threading.Thread(target=self._atiende, args=(crudo, registro), daemon=True).start()

    def _atiende(self, crudo, registro):
        conexion = crudo
        try:
            crudo.settimeout(5)
            if self.tls is not None:
                conexion = self.tls.wrap_socket(crudo, server_side=True)
            self.atiende(Apuntada(conexion, registro))
        except (OSError, ssl.SSLError):
            pass
        finally:
            try:
                conexion.close()
            except OSError:
                pass


class Apuntada:
    """Una conexión que apunta lo que lee."""

    def __init__(self, conexion, registro):
        self.conexion, self.registro = conexion, registro

    def recv(self, n=65536):
        datos = self.conexion.recv(n)
        self.registro.extend(datos)
        return datos

    def exacto(self, n):
        datos = b''
        while len(datos) < n:
            trozo = self.recv(n - len(datos))
            if not trozo:
                break
            datos += trozo
        return datos

    def sendall(self, datos):
        self.conexion.sendall(datos)

    def __getattr__(self, nombre):
        return getattr(self.conexion, nombre)


def rapido(puerto, **opciones):
    """identifica() contra 127.0.0.1 con esperas cortas (los servidores de pruebas contestan en el momento)."""
    return identifica('127.0.0.1', puerto, **{'espera': 1, 'plazo': 15, 'saludo': 0.3, **opciones})


# --- servidores de cada protocolo (lo que no esperan, lo cierran: como los de verdad, más o menos)
def saluda(texto, despues=None):
    def atiende(c):
        c.sendall(texto)
        if despues is not None:
            despues(c)
        else:
            time.sleep(0.2)
    return atiende


def responde(espera, respuesta, sigue=False):
    """Contesta `respuesta` si lo primero que llega empieza por `espera`; si no, cierra."""
    def atiende(c):
        while True:
            datos = c.recv()
            if not datos.startswith(espera):
                return
            c.sendall(respuesta)
            if not sigue:
                time.sleep(0.2)
                return
    return atiende


HELLO = (b'*14\r\n$6\r\nserver\r\n$5\r\nredis\r\n$7\r\nversion\r\n$5\r\n7.2.4\r\n$5\r\nproto\r\n:2\r\n$2\r\nid\r\n'
         b':7\r\n$4\r\nmode\r\n$10\r\nstandalone\r\n$4\r\nrole\r\n$6\r\nmaster\r\n$7\r\nmodules\r\n*0\r\n')


def redis(contesta=b'+PONG\r\n'):
    def atiende(c):
        while True:
            datos = c.recv()
            if datos == b'*1\r\n$4\r\nPING\r\n':
                c.sendall(contesta)
            elif datos == b'*1\r\n$5\r\nHELLO\r\n':
                c.sendall(HELLO)
            else:
                return
    return atiende


def bson(documento):
    return servicios._bson(documento)


def mongo(bases):
    """Un MongoDB: isMaster por OP_QUERY y lo demás por OP_MSG; bases = lo que contesta a listDatabases."""
    def contesta(c, ident, opcode, documento):
        if opcode == 2004:
            cuerpo = struct.pack('<iqii', 0, 0, 0, 1) + bson(documento)
            c.sendall(struct.pack('<iiii', 16 + len(cuerpo), 99, ident, 1) + cuerpo)
        else:
            cuerpo = struct.pack('<I', 0) + b'\x00' + bson(documento)
            c.sendall(struct.pack('<iiii', 16 + len(cuerpo), 99, ident, 2013) + cuerpo)

    def atiende(c):
        while True:
            cabecera = c.exacto(16)
            if len(cabecera) < 16:
                return
            largo, ident, _, opcode = struct.unpack('<iiii', cabecera)
            if opcode not in (2004, 2013) or not 16 < largo < 4096:
                return
            resto = c.exacto(largo - 16)
            if b'isMaster' in resto:
                contesta(c, ident, opcode, {'ismaster': True, 'maxWireVersion': 17, 'ok': 1})
            elif b'buildInfo' in resto:
                contesta(c, ident, opcode, {'version': '6.0.12', 'ok': 1})
            elif b'listDatabases' in resto:
                contesta(c, ident, opcode, bases)
            else:
                return
    return atiende


def amqp(c):
    if c.exacto(8) != b'AMQP\x00\x00\x09\x01':
        return
    tabla = b''
    for nombre, valor in (('product', 'RabbitMQ'), ('version', '3.12.10'), ('platform', 'Erlang/OTP 26.1')):
        tabla += bytes([len(nombre)]) + nombre.encode() + b'S' + struct.pack('!I', len(valor)) + valor.encode()
    carga = b'\x00\x0a\x00\x0a\x00\x09' + struct.pack('!I', len(tabla)) + tabla
    carga += struct.pack('!I', 5) + b'PLAIN' + struct.pack('!I', 5) + b'en_US'
    c.sendall(b'\x01\x00\x00' + struct.pack('!I', len(carga)) + carga + b'\xce')
    time.sleep(0.2)


def mqtt(codigo):
    def atiende(c):
        if c.recv(1) != b'\x10':
            return
        largo = c.recv(1)[0]
        c.exacto(largo)
        c.sendall(b'\x20\x02\x00' + bytes([codigo]))
        c.recv(2)
        time.sleep(0.2)
    return atiende


def rdp(elegido=None, fallo=None):
    def atiende(c):
        if c.exacto(4) != b'\x03\x00\x00\x13':
            return
        c.exacto(15)
        if fallo is not None:
            neg = b'\x03\x00\x08\x00' + struct.pack('<I', fallo)
        else:
            neg = b'\x02\x00\x08\x00' + struct.pack('<I', elegido)
        c.sendall(b'\x03\x00\x00\x13\x0e\xd0\x00\x00\x12\x34\x00' + neg)
        time.sleep(0.2)
    return atiende


def vnc(version, tipos):
    def atiende(c):
        c.sendall(version)
        c.exacto(12)
        if version == b'RFB 003.003\n':
            c.sendall(struct.pack('!I', tipos[0]))
        else:
            c.sendall(bytes([len(tipos), *tipos]))
        time.sleep(0.2)
    return atiende


def mysql(version):
    carga = b'\x0a' + version + b'\x00' + b'\x01\x00\x00\x00' + b'abcdefgh\x00' + b'\xff\xf7\x21\x02\x00' + b'\x00' * 13
    return saluda(struct.pack('<I', len(carga))[:3] + b'\x00' + carga)


def http(respuesta):
    def atiende(c):
        datos = c.recv()
        if not datos.startswith(b'GET '):
            return
        c.sendall(respuesta)
        time.sleep(0.2)
    return atiende


def respuesta_http(codigo=200, cuerpo=b'', cabeceras=()):
    lineas = [b'HTTP/1.1 %d Algo' % codigo, *(f'{k}: {v}'.encode() for k, v in cabeceras),
              b'Content-Length: %d' % len(cuerpo), b'Connection: close']
    return b'\r\n'.join(lineas) + b'\r\n\r\n' + cuerpo


class LosSaludos(SimpleTestCase):
    """Cada protocolo, contra un servidor que lo habla: lo que se reconoce y su riesgo."""

    def test_ssh(self):
        s = Escucha(self, saluda(b'SSH-2.0-OpenSSH_9.2p1 Debian-2+deb12u3\r\n'))
        r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.producto, r.version, r.riesgo, r.error), ('ssh', 'OpenSSH', '9.2p1', '', ''))
        self.assertEqual(r.detalle, 'SSH-2.0-OpenSSH_9.2p1 Debian-2+deb12u3')
        self.assertEqual(s.todo(), b'')             # solo se escucha: no se le manda nada
        r = rapido(Escucha(self, saluda(b'SSH-1.5-dropbear_2019.78\r\n')).puerto)
        self.assertEqual((r.servicio, r.producto, r.version), ('ssh', 'Dropbear', '2019.78'))
        self.assertIn('protocolo SSH antiguo', r.detalle)

    def test_ftp_smtp_pop3_e_imap(self):
        for saludo, que in ((b'220 (vsFTPd 3.0.5)\r\n', ('ftp', 'vsftpd', '3.0.5')),
                            (b'220 mail.example.org ESMTP Postfix (Debian/GNU)\r\n', ('smtp', 'Postfix', '')),
                            (b'+OK Dovecot ready.\r\n', ('pop3', 'Dovecot', '')),
                            (b'* OK [CAPABILITY IMAP4rev1 STARTTLS AUTH=PLAIN] Dovecot ready.\r\n',
                             ('imap', 'Dovecot', ''))):
            with self.subTest(saludo):
                r = rapido(Escucha(self, saluda(saludo)).puerto)
                self.assertEqual((r.servicio, r.producto, r.version, r.riesgo), (*que, ''))

    def test_telnet(self):
        r = rapido(Escucha(self, saluda(b'\xff\xfd\x18\xff\xfd\x20\xff\xfd\x23\xff\xfd\x27')).puerto)
        self.assertEqual((r.servicio, r.riesgo), ('telnet', 'telnet'))

    def test_vnc(self):
        s = Escucha(self, vnc(b'RFB 003.008\n', [1]))
        r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.version, r.riesgo), ('vnc', '3.8', 'vnc'))
        self.assertIn('sin contraseña', r.detalle)
        self.assertEqual(s.todo(), b'RFB 003.008\n')           # solo su versión: no elige ninguna seguridad
        r = rapido(Escucha(self, vnc(b'RFB 003.008\n', [2, 18])).puerto)
        self.assertEqual((r.servicio, r.riesgo), ('vnc', ''))
        self.assertIn('contraseña de VNC', r.detalle)
        r = rapido(Escucha(self, vnc(b'RFB 003.003\n', [1])).puerto)
        self.assertEqual((r.servicio, r.version, r.riesgo), ('vnc', '3.3', 'vnc'))

    def test_mysql_y_mariadb(self):
        r = rapido(Escucha(self, mysql(b'8.0.35-0ubuntu0.22.04.1')).puerto)
        self.assertEqual((r.servicio, r.producto, r.version, r.riesgo), ('mysql', 'MySQL', '8.0.35', ''))
        r = rapido(Escucha(self, mysql(b'5.5.5-10.11.6-MariaDB-0+deb12u1')).puerto)
        self.assertEqual((r.servicio, r.producto, r.version), ('mysql', 'MariaDB', '10.11.6'))
        # el que no deja entrar desde aquí también dice quién es
        error = b'\xff\x6a\x04Host \'192.0.2.9\' is not allowed to connect to this MySQL server'
        r = rapido(Escucha(self, saluda(struct.pack('<I', len(error))[:3] + b'\x00' + error)).puerto)
        self.assertEqual((r.servicio, r.producto), ('mysql', 'MySQL'))
        self.assertIn('No deja entrar desde aquí', r.detalle)

    def test_postgresql(self):
        peticion = struct.pack('!ii', 8, 80877103)
        s = Escucha(self, responde(peticion, b'N'))
        with mock.patch.dict(servicios.PISTAS, {s.puerto: ('postgresql',)}):
            r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.producto, r.detalle, r.tls), ('postgresql', 'PostgreSQL', 'No admite TLS.',
                                                                      False))
        self.assertEqual(s.todo(), peticion)        # solo la petición de TLS: nunca un usuario
        with tempfile.TemporaryDirectory() as carpeta:
            contexto, der = contexto_tls(carpeta)

        def con_tls(c):
            if c.exacto(8) != peticion:
                return
            c.sendall(b'S')
            tls = contexto.wrap_socket(c.conexion, server_side=True)
            tls.recv(1)
            tls.close()
        s = Escucha(self, con_tls)
        with mock.patch.dict(servicios.PISTAS, {s.puerto: ('postgresql',)}):
            r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.huella), ('postgresql', hashlib.sha256(der).hexdigest().upper()))
        self.assertIn('Admite TLS', r.detalle)
        self.assertIn('Certificado de web.example.org (autofirmado)', r.detalle)

    def test_redis(self):
        s = Escucha(self, redis())
        r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.producto, r.version, r.riesgo), ('redis', 'Redis', '7.2.4', 'redis'))
        # solo PING y HELLO (sin AUTH ni nada que cambie algo), en la conexión de Redis
        self.assertIn(b'*1\r\n$4\r\nPING\r\n*1\r\n$5\r\nHELLO\r\n', [bytes(x) for x in s.recibido])
        self.assertNotIn(b'AUTH', s.todo())
        r = rapido(Escucha(self, redis(b'-NOAUTH Authentication required.\r\n')).puerto)
        self.assertEqual((r.servicio, r.riesgo, r.detalle), ('redis', '', 'Pide contraseña.'))
        r = rapido(Escucha(self, redis(b'-DENIED Redis is running in protected mode\r\n')).puerto)
        self.assertEqual((r.servicio, r.riesgo), ('redis', ''))
        self.assertIn('modo protegido', r.detalle)

    def test_memcached(self):
        r = rapido(Escucha(self, responde(b'version\r\n', b'VERSION 1.6.21\r\n')).puerto)
        self.assertEqual((r.servicio, r.version, r.riesgo), ('memcached', '1.6.21', 'memcached'))

    def test_ajp_jdwp_y_rmi(self):
        s = Escucha(self, responde(b'\x12\x34\x00\x01\x0a', b'AB\x00\x01\x09'))
        r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.riesgo), ('ajp13', 'ajp'))
        self.assertIn(b'\x12\x34\x00\x01\x0a', [bytes(x) for x in s.recibido])        # el CPing, solo
        r = rapido(Escucha(self, responde(b'JDWP-Handshake', b'JDWP-Handshake')).puerto)
        self.assertEqual((r.servicio, r.riesgo), ('jdwp', 'jdwp'))
        r = rapido(Escucha(self, responde(b'JRMI\x00\x02\x4b', b'\x4e\x00\x09127.0.0.1\x00\x00\xc3\x50')).puerto)
        self.assertEqual((r.servicio, r.riesgo), ('java-rmi', 'rmi'))

    def test_mongodb(self):
        s = Escucha(self, mongo({'totalSize': 8192, 'ok': 1}))
        r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.version, r.riesgo), ('mongodb', '6.0.12', 'mongodb'))
        self.assertIn('sin pedir usuario', r.detalle)
        for orden in (b'insert', b'drop', b'delete', b'update', b'createUser', b'saslStart'):
            self.assertNotIn(orden, s.todo())
        r = rapido(Escucha(self, mongo({'ok': 0, 'errmsg': 'command listDatabases requires authentication',
                                        'code': 13})).puerto)
        self.assertEqual((r.servicio, r.riesgo), ('mongodb', ''))
        self.assertIn('pide usuario', r.detalle)

    def test_amqp(self):
        r = rapido(Escucha(self, amqp).puerto)
        self.assertEqual((r.servicio, r.producto, r.version, r.riesgo), ('amqp', 'RabbitMQ', '3.12.10', ''))
        self.assertIn('Erlang/OTP 26.1', r.detalle)

    def test_mqtt(self):
        s = Escucha(self, mqtt(0))
        r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.riesgo), ('mqtt', 'mqtt'))
        hasta = time.monotonic() + 3          # lo último que llega, el servidor lo lee en su hilo
        while not s.todo().endswith(b'\xe0\x00') and time.monotonic() < hasta:
            time.sleep(0.05)
        connect, = [bytes(x) for x in s.recibido if bytes(x).startswith(b'\x10')]
        # MQTT 3.1.1, solo «sesión limpia»: ni usuario ni contraseña (0x80, 0x40), ni mensaje de despedida; y al
        # acabar, DISCONNECT
        self.assertEqual(connect[2:10], b'\x00\x04MQTT\x04\x02')
        self.assertIn(b'inventario-', connect)
        self.assertTrue(connect.endswith(b'\xe0\x00'))
        r = rapido(Escucha(self, mqtt(5)).puerto)
        self.assertEqual((r.servicio, r.riesgo, r.detalle), ('mqtt', '', 'MQTT: pide usuario y contraseña.'))

    def test_rdp(self):
        r = rapido(Escucha(self, rdp(elegido=0)).puerto)
        self.assertEqual((r.servicio, r.riesgo), ('rdp', 'rdp'))
        r = rapido(Escucha(self, rdp(elegido=2)).puerto)
        self.assertEqual((r.servicio, r.riesgo, r.detalle), ('rdp', '', 'Exige NLA (CredSSP).'))
        r = rapido(Escucha(self, rdp(fallo=5)).puerto)
        self.assertEqual((r.servicio, r.riesgo), ('rdp', ''))

    def test_zookeeper(self):
        texto = (b'Zookeeper version: 3.8.3-6ad6d364c7c0bcf0de452d54ebefa3058098ab56, built on 2023-10-05\n'
                 b'Latency min/avg/max: 0/0.0/0\nMode: standalone\nNode count: 5\n')
        r = rapido(Escucha(self, responde(b'srvr', texto)).puerto)
        self.assertEqual((r.servicio, r.version, r.riesgo), ('zookeeper', '3.8.3', ''))
        self.assertIn('modo standalone', r.detalle)

    def test_http_en_cualquier_puerto(self):
        cuerpo = json.dumps({'name': 'nodo1', 'cluster_name': 'docker-cluster', 'tagline': 'You Know, for Search',
                             'version': {'number': '8.11.1'}}).encode()
        s = Escucha(self, http(respuesta_http(200, cuerpo, [('Content-Type', 'application/json')])))
        r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.producto, r.version, r.riesgo, r.http, r.tls),
                         ('elasticsearch', 'Elasticsearch', '8.11.1', 'elasticsearch', True, False))
        peticion, = [bytes(x) for x in s.recibido if bytes(x).startswith(b'GET')]
        self.assertTrue(peticion.startswith(b'GET / HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n' % s.puerto))
        for cabecera in (b'Authorization', b'Cookie'):
            self.assertNotIn(cabecera, peticion)
        # la API de Docker
        r = rapido(Escucha(self, http(respuesta_http(404, b'{"message":"page not found"}', [
            ('Api-Version', '1.43'), ('Server', 'Docker/24.0.5 (linux)'), ('Ostype', 'linux')]))).puerto)
        self.assertEqual((r.servicio, r.version, r.riesgo), ('docker', '24.0.5', 'docker'))

    def test_https_con_su_certificado(self):
        with tempfile.TemporaryDirectory() as carpeta:
            contexto, der = contexto_tls(carpeta)
        s = Escucha(self, http(respuesta_http(200, b'<title>Consola</title>', [('Server', 'nginx/1.24.0')])),
                    tls=contexto)
        r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.producto, r.version, r.tls, r.http), ('https', 'nginx', '1.24.0', True, True))
        self.assertEqual(r.huella, hashlib.sha256(der).hexdigest().upper())
        self.assertIn('título «Consola»', r.detalle)
        self.assertIn('Certificado de web.example.org (autofirmado)', r.detalle)

        # TLS que dentro no habla HTTP
        def calla(c):
            c.recv()
        r = rapido(Escucha(self, calla, tls=contexto).puerto)
        self.assertEqual((r.servicio, r.tls, r.http), ('tls', True, False))
        self.assertTrue(r.huella)

    def test_el_que_pide_https_por_http(self):
        """Un 400 de «hay que entrar por HTTPS» en un puerto que se prueba primero por HTTP: después, por TLS."""
        with tempfile.TemporaryDirectory() as carpeta:
            contexto, _ = contexto_tls(carpeta)
        avisa = respuesta_http(400, b'The plain HTTP request was sent to HTTPS port', [('Server', 'nginx')])

        def los_dos(c):
            primero = c.conexion.recv(1, socket.MSG_PEEK)
            if primero == b'\x16':
                tls = contexto.wrap_socket(c.conexion, server_side=True)
                tls.recv(4096)
                tls.sendall(respuesta_http(200, b'<title>Bien</title>'))
                time.sleep(0.2)
            elif c.recv().startswith(b'GET'):
                c.sendall(avisa)
        s = Escucha(self, los_dos)
        with mock.patch.dict(servicios.PISTAS, {s.puerto: ('http',)}):
            r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.tls, r.http), ('https', True, True))
        self.assertIn('título «Bien»', r.detalle)

    def test_etcd_por_su_version(self):
        def atiende(c):
            ruta = c.recv().split(b' ')[1]
            c.sendall(respuesta_http(200, b'{"etcdserver":"3.5.9","etcdcluster":"3.5.0"}') if ruta == b'/version'
                      else respuesta_http(404, b'404 page not found\n'))
        s = Escucha(self, atiende)
        with mock.patch.object(servicios, 'PUERTOS_ETCD', frozenset({s.puerto})), \
                mock.patch.dict(servicios.PISTAS, {s.puerto: ('http',)}):
            r = rapido(s.puerto)
        self.assertEqual((r.servicio, r.version, r.riesgo), ('etcd', '3.5.9', 'etcd'))


class LoQueNoSeToca(SimpleTestCase):
    def test_a_las_impresoras_y_los_automatas_no_se_les_manda_nada(self):
        s = Escucha(self, lambda c: c.recv())
        with mock.patch.object(servicios, 'NO_SE_TOCAN', frozenset({s.puerto})):
            r = rapido(s.puerto)
        self.assertEqual(s.todo(), b'')
        self.assertEqual(s.conexiones, 1)
        self.assertEqual((r.servicio, r.riesgo), ('', ''))
        self.assertIn('no se le manda nada', r.detalle)
        self.assertTrue({9100, 9101, 9102, 9103, 515, 502, 102, 44818, 20000} <= servicios.NO_SE_TOCAN)

    def test_lo_que_se_prueba_en_cada_puerto(self):
        self.assertEqual(servicios.orden_de(6379)[0], 'redis')
        self.assertEqual(servicios.orden_de(8009)[0], 'ajp')
        self.assertEqual(servicios.orden_de(22)[0], 'saludo')           # habla primero
        self.assertEqual(servicios.orden_de(445), ['saludo', 'tls', 'http'])       # SMB: nada más
        self.assertEqual(len(servicios.orden_de(31337)), len(set(servicios.orden_de(31337))))
        self.assertEqual(set(servicios.orden_de(31337)), {'saludo', *servicios.ORDEN})

    def test_un_puerto_cerrado_o_lo_que_no_es_una_ip(self):
        libre = socket.socket()
        libre.bind(('127.0.0.1', 0))
        puerto = libre.getsockname()[1]
        libre.close()
        r = rapido(puerto)
        self.assertEqual((r.servicio, r.error, r.conecto), ('', 'Rechaza la conexión.', False))
        for ip, puerto in (('no-es-una-ip', 22), ('127.0.0.1', 0), ('127.0.0.1', 70000), (None, 'a')):
            with self.subTest(ip=ip, puerto=puerto):
                self.assertEqual(identifica(ip, puerto).error, 'No es una IP y un puerto.')


class LoQueLlegaNoEsDeFiar(SimpleTestCase):
    def test_basura(self):
        r = rapido(Escucha(self, saluda(bytes(range(256)) * 4)).puerto)
        self.assertEqual(r.servicio, '')
        self.assertIn('bytes que no son texto', r.detalle)

    def test_lo_enorme_se_corta(self):
        """Uno que manda 25 MB en cada conexión: de cada una se lee lo justo y se cierra mucho antes (lo que el servidor
        llega a mandar es lo que cabe en los búferes del sistema), dentro del plazo."""
        trozos, enviado = 400, []

        def enorme(c):
            mandado = 0
            try:
                for _ in range(trozos):
                    c.sendall(b'A' * 65536)
                    mandado += 65536
            except OSError:
                pass
            enviado.append(mandado)
        antes = time.monotonic()
        s = Escucha(self, enorme)
        r = rapido(s.puerto)
        self.assertLess(time.monotonic() - antes, 15)
        self.assertLessEqual(len(r.detalle), servicios.LARGO_DETALLE)
        hasta = time.monotonic() + 5
        while len(enviado) < s.conexiones and time.monotonic() < hasta:
            time.sleep(0.05)
        self.assertTrue(enviado)
        self.assertTrue(all(m < trozos * 65536 for m in enviado), enviado)
        self.assertTrue(all(len(x) < 64 * 1024 for x in s.recibido))        # y lo que se le manda, poco

    def test_el_que_no_acaba_nunca(self):
        """Uno que manda un byte cada poco, sin acabar, y otro que no contesta nada: los dos, dentro del plazo."""
        def gotea(c):
            for _ in range(1000):
                c.sendall(b'x')
                time.sleep(0.05)

        def calla(c):
            time.sleep(10)
        for atiende in (gotea, calla):
            with self.subTest(atiende.__name__):
                antes = time.monotonic()
                r = rapido(Escucha(self, atiende).puerto, plazo=3)
                self.assertLess(time.monotonic() - antes, 5)
                self.assertEqual(r.servicio, '')

    def test_los_caracteres_de_control_y_los_invisibles(self):
        r = rapido(Escucha(self, saluda(b'SSH-2.0-OpenSSH_9.2\x1b[31m \xe2\x80\xae\x00rojo\x07\r\n')).puerto)
        self.assertEqual(r.servicio, 'ssh')
        for raro in ('\x1b', '\u202e', '\x00', '\x07'):
            self.assertNotIn(raro, r.detalle)
            self.assertNotIn(raro, r.version)
        r = rapido(Escucha(self, http(respuesta_http(200, b'', [('Server', 'Apache/2.4.57\x01 <script>')]))).puerto)
        self.assertEqual((r.servicio, r.producto, r.version), ('http', 'Apache httpd', '2.4.57'))
        self.assertNotIn('\x01', r.detalle)

    def test_los_tamanos_que_mienten(self):
        """Respuestas con un largo que no es el que dicen: se reconoce lo que se pueda, sin fallar."""
        # un MongoDB que dice que su respuesta mide 2 GB
        def mentiroso(c):
            c.exacto(16)
            c.sendall(struct.pack('<iiii', 0x7fffffff, 1, 1, 1) + b'\x00' * 40)
        # BSON con largos negativos y textos que se salen
        self.assertEqual(servicios._de_bson(b'\xff\xff\xff\xff\x02a\x00\xff\xff\xff\x7fb\x00'), {})
        self.assertEqual(servicios._de_bson(struct.pack('<i', 20) + b'\x02a\x00' + struct.pack('<i', 900) + b'x' * 9),
                         {})
        self.assertEqual(servicios._mongo_respuesta(struct.pack('<iiii', 10, 0, 0, 1)), None)
        # una tabla de AMQP que se sale y un saludo de MySQL de 3 bytes
        self.assertEqual(servicios._tabla_amqp(b'\x00\x00\x10\x00\x05abcdeS\xff\xff\xff\xff'), {})
        self.assertIsNone(servicios._mysql(b'\x05\x00\x00'))
        # trozos de HTTP que no se entienden
        self.assertEqual(servicios._sin_trozos(b'zz\r\nhola\r\n0\r\n\r\n'), b'')
        self.assertEqual(servicios._sin_trozos(b'ffffffffffffff\r\nhola'), b'hola')
        with mock.patch.dict(servicios.PISTAS, {}):
            s = Escucha(self, mentiroso)
            r = rapido(s.puerto)
        self.assertEqual(r.servicio, '')

    def test_las_respuestas_http_raras(self):
        crudo = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Encoding: gzip\r\n\r\n')
        import gzip
        comprimido = gzip.compress(b'{"tagline": "The OpenSearch Project: https://opensearch.org/", '
                                   b'"version": {"distribution": "opensearch", "number": "2.11.0"}}')
        crudo += b'%x\r\n' % len(comprimido) + comprimido + b'\r\n0\r\n\r\n'
        codigo, cabeceras, cuerpo = servicios._respuesta_http(crudo)
        r = servicios._reconoce_http(codigo, cabeceras, cuerpo, tls=False, puerto=9200)
        self.assertEqual((r.servicio, r.producto, r.version, r.riesgo),
                         ('elasticsearch', 'OpenSearch', '2.11.0', 'elasticsearch'))
        # cabeceras con nombres que no lo son, una bomba de gzip, una línea de estado rara
        self.assertIsNone(servicios._respuesta_http(b'HTTP/1.1 999999 X\r\n\r\n'))
        self.assertIsNone(servicios._respuesta_http(b'NO ES HTTP'))
        _, cabeceras, _ = servicios._respuesta_http(b'HTTP/1.1 200 OK\r\nmal cabecera: x\r\nServer: y\r\n\r\n')
        self.assertEqual(cabeceras, {'server': 'y'})
        bomba = gzip.compress(b'\x00' * 10_000_000)
        _, _, cuerpo = servicios._respuesta_http(b'HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\n\r\n' + bomba)
        self.assertLessEqual(len(cuerpo), servicios.CUERPO)
        self.assertIsNone(servicios._json(b'[' * 100000 + b']' * 100000))
        # también donde json.loads lo leería entero (con mucha pila no da RecursionError): se cuenta antes de leerlo
        self.assertIsNone(con_pila_grande(lambda: servicios._json(b'[' * 100000 + b']' * 100000)))

    def test_lo_anidado_se_cuenta_antes_de_leerlo(self):
        self.assertEqual(servicios._json(b'[' * servicios.ANIDADO + b']' * servicios.ANIDADO),
                         json.loads('[' * servicios.ANIDADO + ']' * servicios.ANIDADO))
        self.assertIsNone(servicios._json(b'[' * (servicios.ANIDADO + 1) + b']' * (servicios.ANIDADO + 1)))
        # lo que va dentro de un texto no cuenta, tampoco con comillas escapadas
        texto = b'{"a": "' + b'[' * 100 + b'\\"{{{' + b'"}'
        self.assertEqual(servicios._json(texto), json.loads(texto))
        self.assertFalse(servicios.anida_de_mas(b'{"a": [1, {"b": "]]]]"}], "c": {}}', maximo=3))
        self.assertTrue(servicios.anida_de_mas(b'{"a": [1, {"b": [[]]}]}', maximo=4))


def con_pila_grande(funcion):
    """Lo que da funcion() en un hilo con 512 MB de pila: como en una máquina en la que json.loads lee entero un JSON
    muy anidado, sin RecursionError (pasa en el CI)."""
    salida = {}

    def corre():
        try:
            salida['valor'] = funcion()
        except BaseException as e:      # se vuelve a lanzar en el hilo de la prueba
            salida['error'] = e
    anterior = threading.stack_size(512 * 1024 * 1024)
    try:
        hilo = threading.Thread(target=corre)
        hilo.start()
        hilo.join()
    finally:
        threading.stack_size(anterior)
    if 'error' in salida:
        raise salida['error']
    return salida['valor']


def de_http(codigo, cuerpo=b'', cabeceras=None, puerto=8080, tls=False):
    return servicios._reconoce_http(codigo, {k.lower(): v for k, v in (cabeceras or {}).items()}, cuerpo, tls, puerto)


class LoQueDiceUnaWeb(SimpleTestCase):
    """Lo que se reconoce de la respuesta a «/» (sin pedir nada más)."""

    def test_kubernetes_y_el_kubelet(self):
        anonimo = json.dumps({'kind': 'Status', 'apiVersion': 'v1', 'status': 'Failure', 'code': 403,
                              'message': 'forbidden: User "system:anonymous" cannot get path "/"'}).encode()
        r = de_http(403, anonimo, puerto=6443, tls=True)
        self.assertEqual((r.servicio, r.riesgo), ('kubernetes-api', ''))
        r = de_http(200, json.dumps({'paths': ['/api', '/apis', '/healthz']}).encode(), puerto=6443, tls=True)
        self.assertEqual((r.servicio, r.riesgo), ('kubernetes-api', 'kubernetes'))
        r = de_http(404, b'404 page not found\n', puerto=10250, tls=True)
        self.assertEqual((r.servicio, r.riesgo), ('kubelet', 'kubelet'))
        r = de_http(401, b'Unauthorized', puerto=10250, tls=True)
        self.assertEqual((r.servicio, r.riesgo), ('kubelet', ''))
        r = de_http(404, b'404 page not found\n', puerto=8080)          # en otro puerto, una web cualquiera
        self.assertEqual((r.servicio, r.riesgo), ('http', ''))

    def test_los_demas(self):
        for respuesta, que in (
                ((200, b'', {'X-Jenkins': '2.426.1', 'Server': 'Jetty(10.0.18)'}), ('jenkins', 'Jenkins', '2.426.1')),
                ((302, b'', {'Location': '/graph'}, 9090), ('prometheus', 'Prometheus', '')),
                ((200, b'<html><head><title>Node Exporter</title></head><a href="/metrics">Metrics</a></html>', {},
                  9100), ('prometheus-exportador', 'Node Exporter', '')),
                ((302, b'', {'kbn-name': 'kibana', 'Location': '/app/home'}), ('kibana', 'Kibana', '')),
                ((204, b'', {'X-Influxdb-Version': 'v2.7.4'}), ('influxdb', 'InfluxDB', 'v2.7.4')),
                ((200, b'{"couchdb":"Welcome","version":"3.3.2"}', {}), ('couchdb', 'CouchDB', '3.3.2')),
                ((200, b'', {'X-Consul-Default-Acl-Policy': 'allow'}), ('consul', 'Consul', '')),
                ((200, b'', {'Docker-Distribution-Api-Version': 'registry/2.0'}),
                 ('docker-registry', 'Registro de Docker', 'registry/2.0')),
                ((200, b'<title>Apache Tomcat/9.0.83</title>', {}), ('http', 'Apache Tomcat', '9.0.83')),
                ((404, b'', {'Server': 'Microsoft-HTTPAPI/2.0'}, 5985),
                 ('winrm', 'Windows Remote Management (WinRM)', '2.0')),
                ((404, b'', {'Server': 'Microsoft-HTTPAPI/2.0'}, 47001),
                 ('winrm', 'Windows Remote Management (WinRM)', '2.0')),
                ((503, b'<TITLE>Service Unavailable</TITLE>', {'Server': 'Microsoft-HTTPAPI/2.0'}, 5357),
                 ('wsd', 'Web Services for Devices (WSD)', '2.0')),
                # en otro puerto, el mismo HTTP.sys es una web cualquiera (la lista de webs decide qué es)
                ((503, b'', {'Server': 'Microsoft-HTTPAPI/2.0'}, 8530), ('http', 'Microsoft HTTPAPI', '2.0')),
                ((200, b'', {'Server': 'Microsoft-IIS/10.0'}), ('http', 'Microsoft IIS', '10.0')),
        ):
            with self.subTest(que):
                r = de_http(*respuesta)
                self.assertEqual((r.servicio, r.producto, r.version), que)
                self.assertTrue(r.http)

    def test_elasticsearch_con_contrasena(self):
        r = de_http(401, b'{"error":{"type":"security_exception"},"status":401}',
                    {'X-elastic-product': 'Elasticsearch', 'WWW-Authenticate': 'Basic realm="security"'}, 9200)
        self.assertEqual((r.servicio, r.riesgo), ('elasticsearch', ''))


class ElResultado(SimpleTestCase):
    def test_va_y_vuelve_en_json_limpio(self):
        r = Identificado(servicio='redis', producto='Redis', version='7.2.4', detalle='hola', riesgo='redis',
                         tls=False, http=False)
        self.assertEqual(Identificado.de_dict(json.loads(json.dumps(r.como_dict()))), r)
        # lo que llega de otra máquina se vuelve a limpiar: tipos que no son, un riesgo que no existe, textos largos
        raro = Identificado.de_dict({'servicio': 'SSH <b>\x00', 'producto': ['x'], 'version': '1.0 beta\u202e',
                                     'detalle': 'x' * 5000, 'riesgo': 'inventado', 'tls': 'sí', 'http': True,
                                     'huella': 'no es una huella', 'otra': 1})
        self.assertEqual((raro.servicio, raro.producto, raro.version, raro.riesgo, raro.tls, raro.http, raro.huella),
                         ('ssh-b', '', '1.0', '', False, True, ''))
        self.assertEqual(len(raro.detalle), servicios.LARGO_DETALLE)
        self.assertEqual(Identificado.de_dict('no es un dict'), Identificado())

    def test_todos_los_riesgos_tienen_su_texto(self):
        for codigo, (titulo, explicacion) in servicios.RIESGOS.items():
            with self.subTest(codigo):
                self.assertLessEqual(len(codigo), 20)
                self.assertTrue(titulo and explicacion.endswith('.'))
                self.assertEqual(servicios.titulo_riesgo(codigo), titulo)
        self.assertEqual(servicios.titulo_riesgo('no'), '')

    def test_varios_a_la_vez(self):
        a = Escucha(self, saluda(b'SSH-2.0-OpenSSH_9.2\r\n'))
        b = Escucha(self, responde(b'version\r\n', b'VERSION 1.6.21\r\n'))
        hechos = servicios.identifica_varios([('127.0.0.1', a.puerto), ('127.0.0.1', b.puerto)], espera=1, plazo=10,
                                             saludo=0.3)
        self.assertEqual([(ip, p, r.servicio) for ip, p, r in hechos],
                         [('127.0.0.1', a.puerto, 'ssh'), ('127.0.0.1', b.puerto, 'memcached')])
        self.assertEqual(servicios.identifica_varios([]), [])

    def test_sin_django(self):
        """Lo puede usar otro programa sin la base de datos ni Django: solo importa la biblioteca de Python (y
        cryptography, para resumir un certificado, solo si hace falta)."""
        import ast
        from pathlib import Path
        arbol = ast.parse(Path(servicios.__file__).read_text(encoding='utf-8'))
        modulos = {n.module.split('.')[0] for n in ast.walk(arbol) if isinstance(n, ast.ImportFrom) and n.module}
        modulos |= {a.name.split('.')[0] for n in ast.walk(arbol) if isinstance(n, ast.Import) for a in n.names}
        self.assertFalse(modulos & {'django', 'nucleo', 'red', 'escaner', 'pghistory'}, modulos)
