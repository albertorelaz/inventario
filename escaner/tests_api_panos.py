"""
Pruebas del cliente de la API XML de los cortafuegos PAN-OS (escaner/api_panos.py) y de sus peticiones HTTPS
(escaner/api_https.py), sin red de verdad:

- lo que se lee de las tres órdenes (sistema, interfaces y tabla ARP), sus errores (status="error", la clave que no
  vale, lo que no es la API) y el XML peligroso (con DTD o entidades), que no se lee;
- que solo puede pedir esas tres órdenes como peticiones operativas (y la clave de API con keygen): nunca type=config,
  commit, set ni ninguna otra orden;
- la clave, solo en la cabecera X-PAN-KEY: ni en la URL, ni en el cuerpo, ni en un error o un registro;
- el certificado, contra un servidor TLS de mentira en 127.0.0.1 con certificados hechos aquí: con la huella del
  perfil (la misma: se lee; otra: no se manda nada y el error dice la que presenta), sin huella con uno autofirmado (no
  se manda nada y el error dice su huella) y sin huella con uno de una autoridad de confianza (se lee); y lo que no
  responde o rechaza la conexión.

Las IPs son de documentación o privadas, las MACs del equipo 02:… y las de la tabla ARP de documentación
(00:00:5E:00:53:xx: las 02:… son aleatorias y la cola no las apunta); los nombres, inventados.
"""
import contextlib
import datetime
import hashlib
import io
import ipaddress
import logging
import socket
import ssl
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from . import api_https, api_panos
from .snmp import fabricantes
from .snmp import lectura as L
from .snmp import ronda

CLAVE = 'LUFRPT-clave-de-api-de-pruebas-0123456789abcdef=='
CONTRASENA = 'contrasena-de-pruebas-9'

SISTEMA = b"""<response status="success"><result><system>
<hostname>fw-sede</hostname><ip-address>192.0.2.10</ip-address><netmask>255.255.255.0</netmask>
<default-gateway>192.0.2.1</default-gateway><mac-address>02:00:00:00:10:01</mac-address>
<time>Wed Dec  2 10:00:00 2026</time><uptime>12 days, 3:04:05</uptime><devicename>fw-sede</devicename>
<family>3200</family><model>PA-3220</model><serial>SERIE-PRUEBA-0001</serial><sw-version>11.1.3</sw-version>
<app-version>8800-1234</app-version>
</system></result></response>"""

INTERFACES = b"""<response status="success"><result>
<ifnet>
  <entry><name>ethernet1/1</name><zone>exterior</zone><fwd>vr:default</fwd><vsys>1</vsys><dyn-addr/><addr6/>
    <tag>0</tag><ip>198.51.100.2/29</ip><id>16</id><addr/></entry>
  <entry><name>ethernet1/2</name><zone>interior</zone><fwd>vr:default</fwd><vsys>1</vsys><dyn-addr/><addr6/>
    <tag>0</tag><ip>10.30.0.1/24</ip><id>17</id><addr><member>10.30.5.1/24</member></addr></entry>
  <entry><name>ethernet1/2.20</name><zone>invitados</zone><fwd>vr:default</fwd><vsys>1</vsys><dyn-addr/><addr6/>
    <tag>20</tag><ip>10.30.20.1/24</ip><id>256</id><addr/></entry>
  <entry><name>ethernet1/3</name><zone>dmz</zone><fwd>vr:default</fwd><vsys>1</vsys><dyn-addr/><addr6/>
    <tag>0</tag><ip>N/A</ip><id>18</id><addr/></entry>
  <entry><name>loopback.1</name><zone>gestion</zone><fwd>vr:default</fwd><vsys>1</vsys><dyn-addr/><addr6/>
    <tag>0</tag><ip>10.30.255.1/32</ip><id>257</id><addr/></entry>
  <entry><name>tunnel.1</name><zone>vpn</zone><fwd>vr:default</fwd><vsys>1</vsys><dyn-addr/><addr6/>
    <tag>0</tag><ip>N/A</ip><id>258</id><addr/></entry>
</ifnet>
<hw>
  <entry><name>ethernet1/1</name><duplex>full</duplex><type>0</type><state>up</state><st>1000/full/up</st>
    <mac>02:00:00:00:10:11</mac><mode>(autoneg)</mode><speed>1000</speed><id>16</id></entry>
  <entry><name>ethernet1/2</name><duplex>full</duplex><type>0</type><state>up</state><st>10000/full/up</st>
    <mac>02:00:00:00:10:12</mac><mode>(autoneg)</mode><speed>10000</speed><id>17</id></entry>
  <entry><name>ethernet1/3</name><duplex>ukn</duplex><type>0</type><state>down</state><st>ukn/ukn/down</st>
    <mac>02:00:00:00:10:13</mac><mode>(autoneg)</mode><speed>ukn</speed><id>18</id></entry>
  <entry><name>ae1</name><duplex>[n/a]</duplex><type>0</type><state>down</state><st>[n/a]/[n/a]/down</st>
    <mac>02:00:00:00:10:20</mac><mode>(autoneg)</mode><speed>[n/a]</speed><id>19</id></entry>
</hw>
</result></response>"""

# la tabla ARP: dos completas, una estática en la subinterfaz, una incompleta (sin MAC), una de un móvil (MAC
# aleatoria), una con una IP del propio cortafuegos y el router de fuera
ARP = b"""<response status="success"><result>
<max>3000</max><total>7</total><timeout>1800</timeout><dp>dp0</dp>
<entries>
  <entry><status>  c  </status><ip>10.30.0.20</ip><mac>00:00:5e:00:53:20</mac><ttl>1200</ttl>
    <interface>ethernet1/2</interface><port>ethernet1/2</port></entry>
  <entry><status>  c  </status><ip>10.30.0.21</ip><mac>00:00:5e:00:53:21</mac><ttl>300</ttl>
    <interface>ethernet1/2</interface><port>ethernet1/2</port></entry>
  <entry><status>  s  </status><ip>10.30.20.50</ip><mac>00:00:5e:00:53:50</mac><ttl>0</ttl>
    <interface>ethernet1/2.20</interface><port>ethernet1/2</port></entry>
  <entry><status>  i  </status><ip>10.30.0.99</ip><mac>(incomplete)</mac><ttl>1</ttl>
    <interface>ethernet1/2</interface><port></port></entry>
  <entry><status>  c  </status><ip>10.30.20.77</ip><mac>02:00:00:00:30:77</mac><ttl>900</ttl>
    <interface>ethernet1/2.20</interface><port>ethernet1/2</port></entry>
  <entry><status>  c  </status><ip>10.30.5.1</ip><mac>00:00:5e:00:53:05</mac><ttl>900</ttl>
    <interface>ethernet1/2</interface><port>ethernet1/2</port></entry>
  <entry><status>  c  </status><ip>198.51.100.1</ip><mac>00:00:5e:00:53:01</mac><ttl>1500</ttl>
    <interface>ethernet1/1</interface><port>ethernet1/1</port></entry>
</entries></result></response>"""

CLAVE_GENERADA = b'<response status="success"><result><key>LUFRPT-clave-nueva-de-pruebas==</key></result></response>'
ERROR = (b'<response status="error" code="17"><msg><line><![CDATA[ show -> arp  is unexpected]]></line></msg>'
         b'</response>')
NO_VALE = b'<response status="error" code="403"><result><msg>Invalid credentials.</msg></result></response>'
RESPUESTAS = {api_panos.ORDENES['sistema']: SISTEMA, api_panos.ORDENES['interfaces']: INTERFACES,
              api_panos.ORDENES['arp']: ARP}


def xml(datos):
    return api_panos.respuesta(200, datos)


def lectura_de_mentira(host='192.0.2.10', acceso=None):
    """Lo que lee Cliente.lee() con las respuestas de arriba (sin red): para la ronda y «Probar»."""
    with mock.patch.object(api_https, 'post', side_effect=lambda d, r, c, h: (200, _responde(c))):
        return api_panos.Cliente(host, acceso or api_panos.Acceso(clave=CLAVE)).lee()


def _responde(cuerpo):
    campos = dict(urllib.parse.parse_qsl(cuerpo.decode()))
    return RESPUESTAS[campos['cmd']]


# ---------------------------------------------------------------------------------------------------- lo que llega
class LoQueSeLee(SimpleTestCase):
    def test_el_sistema(self):
        sistema, gestion = api_panos.lee_sistema(xml(SISTEMA))
        self.assertEqual((sistema.nombre, sistema.fabricante, sistema.modelo, sistema.num_serie, sistema.version),
                         ('fw-sede', 'Palo Alto Networks', 'PA-3220', 'SERIE-PRUEBA-0001', '11.1.3'))
        # la descripción empieza por el sistema operativo: casa con el del catálogo
        self.assertEqual(sistema.descripcion, 'PAN-OS 11.1.3')
        # y, como lo de un Palo Alto por SNMP, su versión detrás de «PAN-OS» (snmp/fabricantes.py, por su fabricante)
        self.assertEqual(fabricantes.textos_del_sistema(sistema), ['PAN-OS 11.1.3'])
        self.assertEqual(gestion, '192.0.2.10')
        vacio, sin_gestion = api_panos.lee_sistema(xml(b'<response status="success"><result/></response>'))
        self.assertEqual((vacio.nombre, vacio.descripcion, sin_gestion), ('', '', ''))

    def test_las_interfaces_y_sus_direcciones(self):
        interfaces, direcciones = api_panos.lee_interfaces(xml(INTERFACES))
        por_nombre = {i.nombre: i for i in interfaces.values()}
        # los puertos: las físicas y el agregado, con su estado, su velocidad y su MAC; sin su descripción
        self.assertEqual(sorted(i.nombre for i in interfaces.values() if i.es_puerto),
                         ['ae1', 'ethernet1/1', 'ethernet1/2', 'ethernet1/3'])
        e12 = por_nombre['ethernet1/2']
        self.assertEqual((e12.estado, e12.velocidad, e12.mac, e12.descripcion),
                         ('conectado', 10000, '02:00:00:00:10:12', None))
        self.assertEqual((por_nombre['ethernet1/3'].estado, por_nombre['ethernet1/3'].velocidad), ('desconectado', 0))
        # las lógicas no son puertos; la subinterfaz lleva su VLAN
        for nombre in ('ethernet1/2.20', 'loopback.1', 'tunnel.1'):
            self.assertFalse(por_nombre[nombre].es_puerto, nombre)
        self.assertEqual(por_nombre['ethernet1/2.20'].vlan_acceso, 20)
        # la zona de cada una (la de <ifnet>); las que no están en <ifnet>, sin zona
        self.assertEqual({n: i.zona for n, i in por_nombre.items()}, {
            'ethernet1/1': 'exterior', 'ethernet1/2': 'interior', 'ethernet1/2.20': 'invitados', 'ethernet1/3': 'dmz',
            'loopback.1': 'gestion', 'tunnel.1': 'vpn', 'ae1': ''})
        # las direcciones con su prefijo y su interfaz (la secundaria también; las N/A, no)
        self.assertEqual([(d.ip, d.prefijo, interfaces[d.interfaz].nombre) for d in direcciones], [
            ('198.51.100.2', 29, 'ethernet1/1'), ('10.30.0.1', 24, 'ethernet1/2'), ('10.30.5.1', 24, 'ethernet1/2'),
            ('10.30.20.1', 24, 'ethernet1/2.20'), ('10.30.255.1', 32, 'loopback.1')])

    def test_la_tabla_arp(self):
        interfaces, _ = api_panos.lee_interfaces(xml(INTERFACES))
        entradas, aviso = api_panos.lee_arp(xml(ARP), interfaces)
        # sin la incompleta; con su interfaz por el nombre
        self.assertEqual([(e.ip, e.mac, interfaces[e.interfaz].nombre) for e in entradas], [
            ('10.30.0.20', '00:00:5e:00:53:20', 'ethernet1/2'), ('10.30.0.21', '00:00:5e:00:53:21', 'ethernet1/2'),
            ('10.30.20.50', '00:00:5e:00:53:50', 'ethernet1/2.20'),
            ('10.30.20.77', '02:00:00:00:30:77', 'ethernet1/2.20'),
            ('10.30.5.1', '00:00:5e:00:53:05', 'ethernet1/2'), ('198.51.100.1', '00:00:5e:00:53:01', 'ethernet1/1')])
        # y el puerto físico que dice (el de la subinterfaz también): a qué puerto está conectado cada equipo
        self.assertEqual([e.puerto for e in entradas], ['ethernet1/2'] * 5 + ['ethernet1/1'])
        self.assertEqual(aviso, '')
        # si dice que tiene más de las que da, se avisa
        _, aviso = api_panos.lee_arp(xml(ARP.replace(b'<total>7</total>', b'<total>4000</total>')))
        self.assertEqual(aviso, 'El cortafuegos dice que su tabla ARP tiene 4000 entradas y ha dado 7.')

    def test_la_lectura_entera_como_la_de_snmp(self):
        lectura = lectura_de_mentira()
        self.assertIsInstance(lectura, L.Lectura)
        self.assertEqual(len(lectura.puertos()), 4)
        self.assertEqual(len(lectura.arp), 6)
        # la de gestión es suya, sin prefijo: no es la puerta de enlace de ningún segmento
        self.assertEqual((lectura.direcciones[-1].ip, lectura.direcciones[-1].prefijo), ('192.0.2.10', None))
        self.assertEqual((lectura.macs, lectura.vecinos, lectura.software), ([], [], []))
        # un cortafuegos enruta: sus direcciones cuentan para la puerta de enlace de los segmentos (red/snmp.py)
        self.assertIs(lectura.enruta, True)


class Errores(SimpleTestCase):
    def test_una_clave_generada_que_no_vale_no_se_da(self):
        """Si keygen devuelve una clave que no puede ir en la cabecera X-PAN-KEY, no se da por buena (no se guarda)."""
        destino = api_https.Destino('192.0.2.10', 443, ':'.join(['AB'] * 32), 1.0, 0)
        for mala in (b'LUFRPT-dos trozos==', b'LUFRPT-con\ttabulador==', 'LUFRPT-ñ=='.encode()):
            with self.subTest(mala), mock.patch.object(api_https, 'post', return_value=(
                    200, b'<response status="success"><result><key>' + mala + b'</key></result></response>')):
                with self.assertRaisesMessage(api_panos.ErrorAPI, 'responde con una clave de API que no vale'):
                    api_panos.pide_clave(destino, 'lector-api', CONTRASENA)

    def test_un_error_de_la_api(self):
        with self.assertRaisesMessage(api_panos.ErrorAPI, 'responde con un error (código 17): show -> arp is '
                                                          'unexpected'):
            api_panos.respuesta(200, ERROR)

    def test_la_clave_que_no_vale(self):
        for estado, datos in ((403, NO_VALE), (200, NO_VALE), (403, b'<html>Forbidden</html>'), (403, b'')):
            with self.subTest(estado=estado, datos=datos[:20]):
                with self.assertRaises(api_panos.ErrorAPI) as e:
                    api_panos.respuesta(estado, datos)
                self.assertEqual(str(e.exception), api_panos.CLAVE_NO_VALE)

    def test_lo_que_no_es_la_api(self):
        for estado, datos, texto in (
                (200, b'<html><body>Hola</body></html>', 'responde HTTP 200 sin el XML de la API'),
                (200, b'no es XML', 'responde HTTP 200 sin el XML de la API'),
                (500, b'<response status="success"><result/></response>', 'responde HTTP 500')):
            with self.subTest(texto):
                with self.assertRaisesMessage(api_panos.ErrorAPI, texto):
                    api_panos.respuesta(estado, datos)

    def test_el_xml_peligroso_no_se_lee(self):
        """Con DTD o entidades (la «bomba» de las mil risas, o una que lee un fichero del servidor): no se lee."""
        for datos in (b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
                      b'<response status="success"><result><x>&b;</x></result></response>',
                      b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY f SYSTEM "file:///etc/passwd">]>'
                      b'<response status="success"><result><x>&f;</x></result></response>'):
            with self.subTest(datos=datos[:60]):
                with self.assertRaisesMessage(api_panos.ErrorAPI, 'sin el XML de la API'):
                    api_panos.respuesta(200, datos)

    def test_los_errores_no_llevan_la_clave_ni_la_contrasena(self):
        eco = f'<response status="error"><msg><line>clave {CLAVE} y {CONTRASENA}</line></msg></response>'.encode()
        with mock.patch.object(api_https, 'post', return_value=(200, eco)):
            with self.assertRaises(api_panos.ErrorAPI) as e:
                api_panos.Cliente('192.0.2.10', api_panos.Acceso(clave=CLAVE)).orden('sistema')
            self.assertNotIn(CLAVE, str(e.exception))
            with self.assertRaises(api_panos.ErrorAPI) as e:
                api_panos.pide_clave(api_https.Destino('192.0.2.10'), 'lector-api', CONTRASENA)
            self.assertNotIn(CONTRASENA, str(e.exception))
        acceso = api_panos.Acceso(clave=CLAVE)
        self.assertNotIn(CLAVE, repr(acceso) + str(acceso))
        with self.assertRaisesMessage(api_panos.ErrorAPI, 'falta la clave de API'):
            api_panos.Cliente('192.0.2.10', api_panos.Acceso())

    def test_una_clave_que_no_puede_ir_en_una_cabecera(self):
        """Con un salto de línea (inyectaría otra cabecera), un espacio o algo que no es ASCII, no sale nada; y si
        http.client rechazara una cabecera, su error (que la repite) no se dice."""
        with mock.patch('http.client.HTTPSConnection.request') as manda:
            for mala in (f'{CLAVE}\r\nX-Otra: 1', f'{CLAVE} x', f'{CLAVE}ñ', f'{CLAVE}\x00'):
                with self.subTest(clave=repr(mala)):
                    with self.assertRaisesMessage(api_panos.ErrorAPI, 'la clave de API tiene espacios'):
                        api_panos.Cliente('192.0.2.10', api_panos.Acceso(clave=mala))
            manda.assert_not_called()
            manda.side_effect = ValueError(f'Invalid header value {CLAVE!r}')
            with self.assertRaises(api_https.ErrorHTTPS) as e:
                api_https.post(api_https.Destino('192.0.2.10', 443, '', 1.0, 0), '/api/', b'', {'X-PAN-KEY': CLAVE})
        self.assertNotIn(CLAVE, str(e.exception))


# ---------------------------------------------------------------------------------------------------- lo que sale
class SoloLasOrdenesDeLectura(SimpleTestCase):
    """El cliente no puede mandar otra cosa que las tres órdenes «show» como peticiones operativas (y keygen para la
    clave de API): ni type=config, commit, set, export, import, user-id, report, log, ni ninguna otra orden."""

    PROHIBIDAS = [
        {'type': 'config', 'action': 'set', 'xpath': '/config', 'element': '<x/>'},
        {'type': 'config', 'action': 'get', 'xpath': '/config'},
        {'type': 'config', 'action': 'show'},
        {'type': 'commit', 'cmd': '<commit></commit>'},
        {'type': 'op', 'cmd': '<request><restart><system></system></restart></request>'},
        {'type': 'op', 'cmd': '<clear><session><all/></session></clear>'},
        {'type': 'op', 'cmd': '<set><system><setting><target-vsys>vsys1</target-vsys></setting></system></set>'},
        {'type': 'op', 'cmd': api_panos.ORDENES['arp'] + '<request><restart><system/></restart></request>'},
        {'type': 'op', 'cmd': api_panos.ORDENES['arp'], 'action': 'set'},
        {'type': 'op', 'cmd': api_panos.ORDENES['arp'], 'key': CLAVE},
        {'type': 'op'},
        {'type': 'export', 'category': 'configuration'},
        {'type': 'import', 'category': 'software'},
        {'type': 'user-id', 'cmd': '<uid-message/>'},
        {'type': 'report', 'reporttype': 'predefined'},
        {'type': 'log', 'log-type': 'traffic'},
        {'type': 'version'},
        {'type': 'keygen', 'user': 'a', 'password': 'b', 'cmd': '<x/>'},
        {'cmd': api_panos.ORDENES['sistema']},
        {},
    ]

    def test_la_lista_cerrada(self):
        self.assertEqual(set(api_panos.ORDENES), {'sistema', 'interfaces', 'arp'})
        self.assertEqual(sorted(api_panos.ORDENES.values()), sorted([
            '<show><system><info></info></system></show>', '<show><interface>all</interface></show>',
            "<show><arp><entry name='all'/></arp></show>"]))
        for orden in api_panos.ORDENES.values():
            self.assertTrue(orden.startswith('<show>'))

    def test_lo_demas_no_sale(self):
        with mock.patch.object(api_https, 'post') as post:
            for campos in self.PROHIBIDAS:
                with self.subTest(campos=campos):
                    with self.assertRaisesMessage(api_panos.ErrorAPI, 'no está en lo que la aplicación puede pedir'):
                        api_panos._pide(api_https.Destino('192.0.2.10'), campos)
            cliente = api_panos.Cliente('192.0.2.10', api_panos.Acceso(clave=CLAVE))
            for nombre in ('config', 'commit', 'set', 'restart', 'show', ''):
                with self.subTest(orden=nombre):
                    with self.assertRaisesMessage(api_panos.ErrorAPI, 'no es una de las órdenes'):
                        cliente.orden(nombre)
        post.assert_not_called()

    def test_una_lectura_entera_solo_manda_las_tres_y_la_clave_en_su_cabecera(self):
        enviados = []

        def post(destino, ruta, cuerpo, cabeceras):
            enviados.append((ruta, dict(urllib.parse.parse_qsl(cuerpo.decode())), cabeceras))
            return 200, _responde(cuerpo)
        with mock.patch.object(api_https, 'post', side_effect=post):
            api_panos.Cliente('192.0.2.10', api_panos.Acceso(clave=CLAVE)).lee()
        self.assertEqual([c for _, c, _ in enviados], [{'type': 'op', 'cmd': o} for o in api_panos.ORDENES.values()])
        for ruta, campos, cabeceras in enviados:
            self.assertEqual(ruta, '/api/')                         # nada en la URL
            self.assertEqual(cabeceras['X-PAN-KEY'], CLAVE)         # la clave, solo en su cabecera
            self.assertNotIn(CLAVE, ruta + str(campos))

    def test_solo_una_puerta(self):
        """Lo único que manda algo es _pide(), y lo primero que hace es pasar el cuerpo por _cuerpo()."""
        codigo = Path(api_panos.__file__).read_text(encoding='utf-8')
        self.assertEqual(codigo.count('api_https.post('), 1)
        pide = codigo.split('def _pide(', 1)[1].split('\ndef ', 1)[0]
        self.assertIn('api_https.post(', pide)
        self.assertLess(pide.index('_cuerpo(campos)'), pide.index('api_https.post('))
        for prohibido in ("'config'", "'commit'", "'set'", "'export'", "'import'", '<request>', '<clear>', '<set>'):
            self.assertNotIn(prohibido, codigo)


# ---------------------------------------------------------------------------------------------------- HTTPS
def _certificado(nombre, ip=None, emisor=None, autoridad=False):
    """(PEM del certificado, PEM de su clave, DER) hecho aquí: autofirmado o firmado por emisor=(cert, clave)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    clave = ec.generate_private_key(ec.SECP256R1())
    sujeto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nombre)])
    ahora = datetime.datetime.now(datetime.timezone.utc)
    firma_cert, firma_clave = emisor if emisor else (None, clave)
    constructor = (x509.CertificateBuilder().subject_name(sujeto)
                   .issuer_name(firma_cert.subject if firma_cert is not None else sujeto)
                   .public_key(clave.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(ahora - datetime.timedelta(days=1))
                   .not_valid_after(ahora + datetime.timedelta(days=30))
                   .add_extension(x509.BasicConstraints(ca=autoridad, path_length=None), critical=True)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(clave.public_key()), critical=False))
    if emisor:
        constructor = constructor.add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(firma_clave.public_key()), critical=False)
    if autoridad:
        constructor = constructor.add_extension(x509.KeyUsage(
            digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False,
            key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False),
            critical=True)
    else:
        constructor = constructor.add_extension(x509.SubjectAlternativeName(
            [x509.DNSName(nombre)] + ([x509.IPAddress(ipaddress.ip_address(ip))] if ip else [])), critical=False)
        constructor = constructor.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
                                                critical=False)
    cert = constructor.sign(firma_clave, hashes.SHA256())
    pem = cert.public_bytes(serialization.Encoding.PEM)
    pem_clave = clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption())
    return cert, clave, pem, pem_clave, cert.public_bytes(serialization.Encoding.DER)


class _Manejador(BaseHTTPRequestHandler):
    def do_POST(self):
        largo = int(self.headers.get('Content-Length') or 0)
        cuerpo = self.rfile.read(largo)
        self.server.peticiones.append({'ruta': self.path, 'cabeceras': dict(self.headers), 'cuerpo': cuerpo})
        campos = dict(urllib.parse.parse_qsl(cuerpo.decode()))
        if campos.get('type') == 'keygen':
            ok = campos.get('password') == CONTRASENA
            estado, datos = (200, CLAVE_GENERADA) if ok else (403, NO_VALE)
        elif self.headers.get('X-PAN-KEY') != CLAVE:
            estado, datos = 403, NO_VALE
        else:
            estado, datos = 200, RESPUESTAS.get(campos.get('cmd'), ERROR)
        self.send_response(estado)
        self.send_header('Content-Type', 'application/xml')
        self.send_header('Content-Length', str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def log_message(self, *args):
        pass


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass                # un saludo TLS que el cliente corta (el certificado no vale): es lo que se prueba


@contextlib.contextmanager
def servidor_tls(cert_pem, clave_pem):
    """Un cortafuegos de mentira en 127.0.0.1 (puerto libre), con ese certificado: (servidor, puerto)."""
    with tempfile.TemporaryDirectory() as d:
        Path(d, 'cert.pem').write_bytes(cert_pem)
        Path(d, 'clave.pem').write_bytes(clave_pem)
        contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        contexto.load_cert_chain(Path(d, 'cert.pem'), Path(d, 'clave.pem'))
        servidor = _Servidor(('127.0.0.1', 0), _Manejador)
        servidor.peticiones = []
        servidor.socket = contexto.wrap_socket(servidor.socket, server_side=True)
        hilo = threading.Thread(target=servidor.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        hilo.start()
        try:
            yield servidor, servidor.server_address[1]
        finally:
            servidor.shutdown()
            servidor.server_close()


class ConCertificados(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _, _, cls.autofirmado, cls.autofirmado_clave, der = _certificado('fw-sede.example.org', ip='127.0.0.1')
        cls.huella = api_https.huella_de(der)
        cls.huella_otra = api_https.huella_de(_certificado('otro.example.org')[4])
        ca, ca_clave, cls.ca_pem, _, _ = _certificado('CA de pruebas del inventario', autoridad=True)
        _, _, cls.firmado, cls.firmado_clave, _ = _certificado('fw-sede.example.org', ip='127.0.0.1',
                                                               emisor=(ca, ca_clave))

    def acceso(self, puerto, **datos):
        return api_panos.Acceso(clave=CLAVE, puerto=puerto, espera=5.0, reintentos=0, **datos)


class Certificado(ConCertificados):
    def test_con_la_huella_del_perfil_se_lee(self):
        with servidor_tls(self.autofirmado, self.autofirmado_clave) as (servidor, puerto):
            lectura = api_panos.lee_equipo('127.0.0.1', self.acceso(puerto, huella=self.huella))
        self.assertEqual((lectura.sistema.nombre, len(lectura.arp)), ('fw-sede', 6))
        self.assertEqual(len(servidor.peticiones), 3)
        for p in servidor.peticiones:
            self.assertEqual(p['ruta'], '/api/')
            self.assertEqual(p['cabeceras']['X-PAN-KEY'], CLAVE)
            self.assertNotIn(CLAVE.encode(), p['cuerpo'])
            self.assertEqual(dict(urllib.parse.parse_qsl(p['cuerpo'].decode()))['type'], 'op')
        # la huella del perfil, escrita de cualquier forma
        for escrita in (self.huella.lower(), self.huella.replace(':', ''), f'SHA256:{self.huella}',
                        f'sha256 Fingerprint={self.huella}', ' '.join(self.huella.split(':'))):
            self.assertEqual(api_https.normaliza_huella(escrita), self.huella)

    def test_con_otra_huella_no_se_manda_nada(self):
        with servidor_tls(self.autofirmado, self.autofirmado_clave) as (servidor, puerto):
            with self.assertRaises(api_panos.ErrorAPI) as e:
                api_panos.lee_equipo('127.0.0.1', self.acceso(puerto, huella=self.huella_otra))
        texto = str(e.exception)
        self.assertIn('el certificado que presenta no es el de la huella del perfil', texto)
        self.assertIn(self.huella, texto)
        self.assertIn('No se le ha mandado nada', texto)
        self.assertEqual(e.exception.huella, self.huella)
        self.assertEqual(servidor.peticiones, [])           # ni la petición ni la clave
        # es de la configuración: un aviso en la ronda, con lo que hay que corregir
        self.assertEqual(e.exception.certificado, api_panos.CERTIFICADO_OTRO)
        self.assertEqual(ronda.que_corregir(e.exception), 'compara la huella que presenta con la de su consola y, solo '
                                                           'si es la suya, cámbiala o añádela en el perfil (Editar)')

    def test_sin_huella_uno_autofirmado_dice_su_huella(self):
        with servidor_tls(self.autofirmado, self.autofirmado_clave) as (servidor, puerto):
            with self.assertRaises(api_panos.ErrorAPI) as e:
                api_panos.lee_equipo('127.0.0.1', self.acceso(puerto))
        texto = str(e.exception)
        self.assertRegex(texto, r'no se puede comprobar su certificado \(self.signed certificate\)')
        self.assertIn(f'La huella SHA-256 del certificado que presenta es {self.huella}', texto)
        self.assertIn('«Huella SHA-256 del certificado» del perfil', texto)
        self.assertEqual(e.exception.huella, self.huella)
        self.assertEqual(servidor.peticiones, [])
        self.assertEqual(e.exception.certificado, api_panos.CERTIFICADO_SIN_COMPROBAR)
        self.assertEqual(ronda.que_corregir(e.exception), 'compara la huella que presenta con la de su consola y, solo '
                                                           'si es la suya, cópiala en el perfil (Editar)')

    def test_una_huella_en_blanco_es_sin_huella(self):
        # solo espacios o saltos de línea (escrita en la base o desde la consola, sin pasar por el formulario): no es
        # ninguna huella, así que se comprueba la cadena, como sin huella, y a uno autofirmado no se le manda nada
        for blanco in (' ', '\n', ' \n ', '\t\r\n'):
            with self.subTest(huella=repr(blanco)):
                with servidor_tls(self.autofirmado, self.autofirmado_clave) as (servidor, puerto):
                    with self.assertRaises(api_panos.ErrorAPI) as e:
                        api_panos.lee_equipo('127.0.0.1', self.acceso(puerto, huella=blanco))
                    with self.assertRaises(api_panos.ErrorAPI):
                        api_panos.pide_clave(api_https.Destino('127.0.0.1', puerto, blanco, 5.0, 0), 'lector-api',
                                             CONTRASENA)
                self.assertRegex(str(e.exception), r'no se puede comprobar su certificado \(self.signed certificate\)')
                self.assertEqual(servidor.peticiones, [])

    def test_sin_huella_uno_de_una_autoridad_de_confianza_se_lee(self):
        with tempfile.NamedTemporaryFile(suffix='.pem') as ca:
            ca.write(self.ca_pem)
            ca.flush()
            contexto = api_https._minimo(ssl.create_default_context(cafile=ca.name))
            with servidor_tls(self.firmado, self.firmado_clave) as (servidor, puerto), \
                    mock.patch.object(api_https, 'contexto_con_cadena', return_value=contexto):
                lectura = api_panos.lee_equipo('127.0.0.1', self.acceso(puerto))
                self.assertEqual(lectura.sistema.modelo, 'PA-3220')
                # con la cadena buena pero otro nombre, no
                with self.assertRaises(api_panos.ErrorAPI) as e:
                    api_panos.lee_equipo('localhost', self.acceso(puerto))
                self.assertIn('no se puede comprobar su certificado', str(e.exception))
        self.assertEqual(len(servidor.peticiones), 3)

    def test_la_clave_que_no_vale(self):
        with servidor_tls(self.autofirmado, self.autofirmado_clave) as (_, puerto):
            acceso = api_panos.Acceso(clave='otra-clave', puerto=puerto, huella=self.huella, espera=5.0, reintentos=0)
            with self.assertRaisesMessage(api_panos.ErrorAPI, api_panos.CLAVE_NO_VALE):
                api_panos.lee_equipo('127.0.0.1', acceso)

    def test_pedir_la_clave_por_post(self):
        with servidor_tls(self.autofirmado, self.autofirmado_clave) as (servidor, puerto):
            destino = api_https.Destino('127.0.0.1', puerto, self.huella, 5.0, 0)
            self.assertEqual(api_panos.pide_clave(destino, 'lector-api', CONTRASENA), 'LUFRPT-clave-nueva-de-pruebas==')
            with self.assertRaisesMessage(api_panos.ErrorAPI, api_panos.CUENTA_NO_VALE):
                api_panos.pide_clave(destino, 'lector-api', 'otra-contrasena')
        primera = servidor.peticiones[0]
        self.assertEqual(primera['ruta'], '/api/')                  # la contraseña, en el cuerpo del POST
        self.assertNotIn('X-PAN-KEY', primera['cabeceras'])
        self.assertEqual(dict(urllib.parse.parse_qsl(primera['cuerpo'].decode())),
                         {'type': 'keygen', 'user': 'lector-api', 'password': CONTRASENA})
        # sin huella y con uno autofirmado, la contraseña tampoco sale
        with servidor_tls(self.autofirmado, self.autofirmado_clave) as (servidor, puerto):
            with self.assertRaisesMessage(api_panos.ErrorAPI, 'no se puede comprobar su certificado'):
                api_panos.pide_clave(api_https.Destino('127.0.0.1', puerto, '', 5.0, 0), 'lector-api', CONTRASENA)
        self.assertEqual(servidor.peticiones, [])

    def test_ni_la_clave_ni_la_contrasena_en_los_registros(self):
        """Con todos los registros de Python en DEBUG y la salida capturada: ni la clave ni la contraseña."""
        apuntados, raiz = [], logging.getLogger()

        class Guarda(logging.Handler):
            def emit(self, registro):
                apuntados.append(self.format(registro))
        guarda, nivel = Guarda(logging.DEBUG), raiz.level
        raiz.addHandler(guarda)
        raiz.setLevel(logging.DEBUG)
        salida = io.StringIO()
        try:
            with contextlib.redirect_stdout(salida), contextlib.redirect_stderr(salida), \
                    servidor_tls(self.autofirmado, self.autofirmado_clave) as (_, puerto):
                api_panos.lee_equipo('127.0.0.1', self.acceso(puerto, huella=self.huella))
                api_panos.pide_clave(api_https.Destino('127.0.0.1', puerto, self.huella, 5.0, 0), 'lector-api',
                                     CONTRASENA)
                with contextlib.suppress(api_panos.ErrorAPI):
                    api_panos.lee_equipo('127.0.0.1', self.acceso(puerto))
        finally:
            raiz.removeHandler(guarda)
            raiz.setLevel(nivel)
        for texto in [*apuntados, salida.getvalue()]:
            self.assertNotIn(CLAVE, texto)
            self.assertNotIn(CONTRASENA, texto)


class VariasHuellas(ConCertificados):
    """Un perfil que lee varios cortafuegos, cada uno con su certificado: la huella de cada uno, una por línea."""

    def test_dos_cortafuegos_con_un_perfil(self):
        _, _, otro, otro_clave, der = _certificado('fw-sede-b.example.org', ip='127.0.0.1')
        huella_b = api_https.huella_de(der)
        las_dos = f'{self.huella}\n{huella_b}'
        with servidor_tls(self.autofirmado, self.autofirmado_clave) as (a, puerto_a), \
                servidor_tls(otro, otro_clave) as (b, puerto_b):
            for puerto in (puerto_a, puerto_b):
                lectura = api_panos.lee_equipo('127.0.0.1', self.acceso(puerto, huella=las_dos))
                self.assertEqual(lectura.sistema.nombre, 'fw-sede')
            # con solo la del primero, el segundo no se lee, no se le manda nada y el error dice qué hacer
            with self.assertRaises(api_panos.ErrorAPI) as e:
                api_panos.lee_equipo('127.0.0.1', self.acceso(puerto_b, huella=self.huella))
            self.assertIn(f'no es el de la huella del perfil (presenta {huella_b})', str(e.exception))
            self.assertIn('si es otro cortafuegos del perfil, añade la suya (una por línea)', str(e.exception))
            # con dos que no son la suya, lo dice
            with self.assertRaises(api_panos.ErrorAPI) as e:
                api_panos.lee_equipo('127.0.0.1', self.acceso(puerto_b, huella=f'{self.huella}\n{self.huella_otra}'))
            self.assertIn('no es el de ninguna de las 2 huellas del perfil', str(e.exception))
        self.assertEqual((len(a.peticiones), len(b.peticiones)), (3, 3))

    def test_normaliza_huellas(self):
        h1, h2 = self.huella, self.huella_otra
        # una por línea, con comas o con punto y coma; escritas de cualquier forma; sin repetir
        texto = f'sha256 Fingerprint={h1}\r\n\n  SHA256:{h2.replace(":", "").lower()} ; {h1.lower()}\n'
        self.assertEqual(api_https.normaliza_huellas(texto), f'{h1}\n{h2}')
        self.assertEqual(api_https.normaliza_huellas(f'{h1},{h2}'), f'{h1}\n{h2}')
        self.assertEqual(api_https.huellas_de(f'{h1}\n{h2}'), (h1, h2))
        self.assertEqual((api_https.normaliza_huellas(' \n '), api_https.huellas_de('')), ('', ()))
        with self.assertRaisesMessage(ValueError, 'la 2.ª: una huella SHA-256 son 64 cifras'):
            api_https.normaliza_huellas(f'{h1}\nAB:CD')
        with self.assertRaisesMessage(ValueError, 'son 21 huellas: como mucho, 20'):
            api_https.normaliza_huellas('\n'.join(f'{n:064X}' for n in range(21)))


@contextlib.contextmanager
def servidor_a_gotas(cert_pem, clave_pem, cada=0.1):
    """Un cortafuegos de mentira que acepta la conexión TLS y responde a gotas, un byte cada `cada` segundos, sin
    acabar nunca: (puerto, cuántas conexiones ha aceptado)."""
    with tempfile.TemporaryDirectory() as d:
        Path(d, 'cert.pem').write_bytes(cert_pem)
        Path(d, 'clave.pem').write_bytes(clave_pem)
        contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        contexto.load_cert_chain(Path(d, 'cert.pem'), Path(d, 'clave.pem'))
    escucha = socket.create_server(('127.0.0.1', 0))
    escucha.settimeout(0.2)
    para, conexiones = threading.Event(), []

    def gotea(tcp):
        try:
            with contexto.wrap_socket(tcp, server_side=True) as tls:
                tls.settimeout(1)
                tls.recv(65536)
                for byte in b'HTTP/1.1 200 OK\r\nContent-Type: application/xml\r\nX-Relleno: ' + b'a' * 10000:
                    if para.wait(cada):
                        return
                    tls.sendall(bytes([byte]))
        except OSError:
            pass

    def atiende():
        while not para.is_set():
            try:
                tcp, _ = escucha.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            conexiones.append(tcp)
            threading.Thread(target=gotea, args=(tcp,), daemon=True).start()

    hilo = threading.Thread(target=atiende, daemon=True)
    hilo.start()
    try:
        yield escucha.getsockname()[1], conexiones
    finally:
        para.set()
        escucha.close()
        hilo.join(2)


class ConPlazo(ConCertificados):
    """Un cortafuegos que responde a gotas: la espera de cada intento no basta (cada byte llega a tiempo), el plazo
    sí. El de la ronda y el de «Probar» se ponen en sus pruebas (tests_ronda_api y descubrimiento/tests_api)."""

    def test_una_peticion_no_pasa_de_su_plazo(self):
        with servidor_a_gotas(self.autofirmado, self.autofirmado_clave) as (puerto, conexiones):
            destino = api_https.Destino('127.0.0.1', puerto, self.huella, espera=0.5, reintentos=3).con_plazo(1.0)
            empieza = time.monotonic()
            with self.assertRaisesMessage(api_https.ErrorHTTPS, 'no ha acabado de responder en el plazo de su '
                                                                'lectura (0.5 s por intento)'):
                api_https.post(destino, '/api/', b'type=op', {})
            self.assertLess(time.monotonic() - empieza, 2.0)
        self.assertEqual(len(conexiones), 1)        # sin plazo, no se repite

    def test_la_lectura_entera_tampoco(self):
        with servidor_a_gotas(self.autofirmado, self.autofirmado_clave) as (puerto, _):
            empieza = time.monotonic()
            with self.assertRaisesMessage(api_panos.ErrorAPI, 'no ha acabado de responder en el plazo'):
                api_panos.lee_equipo('127.0.0.1', api_panos.Acceso(clave=CLAVE, puerto=puerto, huella=self.huella,
                                                                   espera=0.5, reintentos=5, plazo=1.0))
            self.assertLess(time.monotonic() - empieza, 2.0)


class SinRespuesta(SimpleTestCase):
    def test_no_responde(self):
        """Uno que acepta la conexión y no dice nada: lo intenta 1 + reintentos veces y lo dice."""
        escucha = socket.create_server(('127.0.0.1', 0))
        try:
            puerto = escucha.getsockname()[1]
            with self.assertRaisesMessage(api_https.ErrorHTTPS, 'no responde en 0.3 s (1 reintento)'):
                api_https.post(api_https.Destino('127.0.0.1', puerto, '', 0.3, 1), '/api/', b'', {})
        finally:
            escucha.close()

    def test_rechaza_la_conexion(self):
        libre = socket.create_server(('127.0.0.1', 0))
        puerto = libre.getsockname()[1]
        libre.close()
        with self.assertRaisesMessage(api_panos.ErrorAPI, f'rechaza la conexión al puerto {puerto}'):
            api_panos.lee_equipo('127.0.0.1', api_panos.Acceso(clave=CLAVE, puerto=puerto, espera=2.0, reintentos=0))

    def test_huellas(self):
        self.assertEqual(api_https.huella_de(b'x'), ':'.join(f'{b:02X}' for b in hashlib.sha256(b'x').digest()))
        self.assertEqual(api_https.normaliza_huella(''), '')
        for mala in ('AB:CD', 'zz' * 32, '0' * 63, 'sha1:' + '0' * 64):
            with self.subTest(mala):
                with self.assertRaises(ValueError):
                    api_https.normaliza_huella(mala)
