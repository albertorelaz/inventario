"""
La lectura por Redfish (redfish.py) contra una gestión remota de mentira en 127.0.0.1, con TLS y un certificado hecho
aquí, y su ronda (ronda_redfish.py) y su orden (lee_redfish): solo GET, la autenticación básica en cada petición y
nunca las credenciales a una que no ha confirmado una persona, a otro equipo por un enlace, con otro certificado, por
HTTP o con TLS de antes; los topes; y un 401 que no se vuelve a probar solo.
"""
import base64
import contextlib
import json
import re
import ssl
import tempfile
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from descubrimiento.models import GestionRedfish, GestionWeb, PerfilAcceso, TipoPerfil, WebEncontrada
from maquinas.models import MAC, Maquina
from nucleo.pruebas import Datos, inet
from red.models import DireccionIP, Segmento

from . import api_https, huellas_web, redfish, ronda_redfish
from .tests_api_panos import _certificado

# todo hecho aquí, en cada prueba: nada parecido a una credencial de verdad
USUARIO = 'lectura-' + 'inventario'
CONTRASENA = 'clave-' + 'de-prueba-' + 'redfish'
CLAVE = 'clave-del-servidor-' + 'para-las-pruebas-rf'
BASICA = 'Basic ' + base64.b64encode(f'{USUARIO}:{CONTRASENA}'.encode()).decode()


def objeto(ruta, **datos):
    return json.dumps({'@odata.id': ruta, **datos}).encode()


def coleccion(ruta, miembros, **datos):
    return objeto(ruta, Members=[{'@odata.id': m} if isinstance(m, str) else m for m in miembros], **datos)


def respuestas_de(serie='SRV0001', sku='ETQ0001', mac_host='02:00:5e:00:53:10', mac_bmc='02:00:5e:00:53:99',
                  nombre='srv-rf01.example.org'):
    """Las de un iDRAC de mentira: un sistema con una tarjeta, un gestor con la suya."""
    v1 = '/redfish/v1'
    return {
        f'{v1}/': objeto(f'{v1}/', RedfishVersion='1.11.0', Product='Integrated Dell Remote Access Controller',
                         Vendor='Dell', Systems={'@odata.id': f'{v1}/Systems'},
                         Managers={'@odata.id': f'{v1}/Managers'}),
        f'{v1}/Systems': coleccion(f'{v1}/Systems', [f'{v1}/Systems/System.Embedded.1']),
        f'{v1}/Systems/System.Embedded.1': objeto(
            f'{v1}/Systems/System.Embedded.1', SerialNumber=serie, SKU=sku, Model='PowerEdge R650',
            Manufacturer='Dell Inc.', HostName=nombre, UUID='4c4c4544-0000-0000-0000-000000000001',
            EthernetInterfaces={'@odata.id': f'{v1}/Systems/System.Embedded.1/EthernetInterfaces'}),
        f'{v1}/Systems/System.Embedded.1/EthernetInterfaces': coleccion(
            f'{v1}/Systems/System.Embedded.1/EthernetInterfaces', [f'{v1}/Systems/System.Embedded.1/EthernetInterfaces/NIC.1']),
        f'{v1}/Systems/System.Embedded.1/EthernetInterfaces/NIC.1': objeto(
            f'{v1}/Systems/System.Embedded.1/EthernetInterfaces/NIC.1', MACAddress=mac_host.upper(),
            PermanentMACAddress=mac_host),
        f'{v1}/Managers': coleccion(f'{v1}/Managers', [f'{v1}/Managers/iDRAC.Embedded.1']),
        f'{v1}/Managers/iDRAC.Embedded.1': objeto(
            f'{v1}/Managers/iDRAC.Embedded.1', FirmwareVersion='7.00.00.00', Model='16G Monolithic',
            EthernetInterfaces={'@odata.id': f'{v1}/Managers/iDRAC.Embedded.1/EthernetInterfaces'}),
        f'{v1}/Managers/iDRAC.Embedded.1/EthernetInterfaces': coleccion(
            f'{v1}/Managers/iDRAC.Embedded.1/EthernetInterfaces', [f'{v1}/Managers/iDRAC.Embedded.1/EthernetInterfaces/NIC.1']),
        f'{v1}/Managers/iDRAC.Embedded.1/EthernetInterfaces/NIC.1': objeto(
            f'{v1}/Managers/iDRAC.Embedded.1/EthernetInterfaces/NIC.1', MACAddress=mac_bmc,
            HostName='srv-rf01-idrac'),
    }


class _Manejador(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def _responde(self):
        s = self.server
        largo = int(self.headers.get('Content-Length') or 0)
        cuerpo = self.rfile.read(largo) if largo else b''
        s.peticiones.append({'metodo': self.command, 'ruta': self.path, 'autorizacion': self.headers.get('Authorization'),
                             'cuerpo': cuerpo})
        if s.lento:
            time.sleep(s.lento)
        if self.headers.get('Authorization') != BASICA:
            estado, datos, extra = 401, b'', {'WWW-Authenticate': 'Basic realm="RedfishService"'}
        elif self.command != 'GET':
            estado, datos, extra = 405, b'', {}
        else:
            r = s.respuestas.get(self.path)
            if callable(r):
                r = r(s)
            estado, datos, extra = (404, b'', {}) if r is None else (r if isinstance(r, tuple) else (200, r, {}))
        self.send_response(estado)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(datos)))
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(datos)

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _responde

    def log_message(self, *args):
        pass


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def contexto_de(cert_pem, clave_pem):
    with tempfile.TemporaryDirectory() as d:
        Path(d, 'cert.pem').write_bytes(cert_pem)
        Path(d, 'clave.pem').write_bytes(clave_pem)
        contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        contexto.load_cert_chain(Path(d, 'cert.pem'), Path(d, 'clave.pem'))
    return contexto


@contextlib.contextmanager
def redfish_de_mentira(contexto=None, respuestas=None, lento=0):
    """Una gestión remota con Redfish de mentira en 127.0.0.1 (puerto libre): (servidor, puerto). contexto: el TLS
    (None: por HTTP, sin TLS)."""
    servidor = _Servidor(('127.0.0.1', 0), _Manejador)
    servidor.peticiones, servidor.respuestas, servidor.lento = [], respuestas or respuestas_de(), lento
    if contexto is not None:
        servidor.socket = contexto.wrap_socket(servidor.socket, server_side=True)
    hilo = threading.Thread(target=servidor.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
    hilo.start()
    try:
        yield servidor, servidor.server_address[1]
    finally:
        servidor.shutdown()
        servidor.server_close()


def acceso(puerto, **datos):
    return redfish.Acceso(**{'usuario': USUARIO, 'contrasena': CONTRASENA, 'puerto': puerto, 'espera': 3,
                             'reintentos': 0, **datos})


class Certificados:
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _, _, cls.cert, cls.clave, der = _certificado('bmc.example.org', ip='127.0.0.1')
        cls.huella = api_https.huella_de(der)
        cls.contexto = contexto_de(cls.cert, cls.clave)
        _, _, cert2, clave2, der2 = _certificado('otro.example.org', ip='127.0.0.1')
        cls.huella_otra = api_https.huella_de(der2)
        cls.contexto_otro = contexto_de(cert2, clave2)
        cls.enterClassContext(api_https.bucle_local_en_pruebas())


class PorLaRed(Certificados, SimpleTestCase):
    def test_lee_solo_con_get_y_la_basica_en_cada_peticion(self):
        with redfish_de_mentira(self.contexto) as (s, puerto):
            lec = redfish.lee(acceso(puerto), '127.0.0.1', self.huella)
        (sis,), (ges,) = lec.sistemas, lec.gestores
        self.assertEqual((sis.num_serie, sis.sku, sis.modelo, sis.fabricante, sis.nombre),
                         ('SRV0001', 'ETQ0001', 'PowerEdge R650', 'Dell Inc.', 'srv-rf01.example.org'))
        self.assertEqual(sis.macs, ['02:00:5e:00:53:10'])
        self.assertEqual((ges.firmware, ges.macs, ges.nombre), ('7.00.00.00', ['02:00:5e:00:53:99'], 'srv-rf01-idrac'))
        self.assertEqual(lec.producto, 'Integrated Dell Remote Access Controller')
        self.assertEqual({p['metodo'] for p in s.peticiones}, {'GET'})
        self.assertTrue(all(p['autorizacion'] == BASICA for p in s.peticiones))
        self.assertTrue(all(p['ruta'].startswith('/redfish/v1/') for p in s.peticiones))
        self.assertFalse(any('Sessions' in p['ruta'] for p in s.peticiones))      # sin sesiones de Redfish
        self.assertEqual(len(s.peticiones), lec.peticiones)
        self.assertEqual(len(s.peticiones), 9)

    def test_sin_huella_confirmada_no_conecta(self):
        with redfish_de_mentira(self.contexto) as (s, puerto):
            with self.assertRaises(redfish.ErrorRedfish) as e:
                redfish.lee(acceso(puerto), '127.0.0.1', '')
        self.assertEqual(s.peticiones, [])
        self.assertEqual(e.exception.corregir, redfish.CONFIRMAR)

    def test_con_otro_certificado_no_manda_nada(self):
        with redfish_de_mentira(self.contexto_otro) as (s, puerto):
            with self.assertRaises(redfish.ErrorRedfish) as e:
                redfish.lee(acceso(puerto), '127.0.0.1', self.huella)
        self.assertEqual(s.peticiones, [])          # ni una petición: se compara antes de mandar nada
        self.assertEqual(e.exception.huella, self.huella_otra)
        self.assertIn('no es el que se confirmó', str(e.exception))
        self.assertNotIn(CONTRASENA, str(e.exception))

    def test_por_http_no_manda_nada(self):
        with redfish_de_mentira(None) as (s, puerto):
            with self.assertRaises(redfish.ErrorRedfish):
                redfish.lee(acceso(puerto), '127.0.0.1', self.huella)
        self.assertEqual([p for p in s.peticiones if p['autorizacion']], [])

    def test_con_tls_de_antes_no_manda_nada(self):
        from .tests_tls_antiguo import contexto_antiguo
        with tempfile.TemporaryDirectory() as carpeta:
            try:
                contexto, der = contexto_antiguo(carpeta, cn='bmc-viejo.example.org')
            except ssl.SSLError as e:
                self.skipTest(f'Sin TLS 1.0 en este OpenSSL: {e}')
        with redfish_de_mentira(contexto) as (s, puerto):
            with self.assertRaises(redfish.ErrorRedfish) as e:
                redfish.lee(acceso(puerto), '127.0.0.1', api_https.huella_de(der))
        self.assertEqual(s.peticiones, [])
        self.assertIn('TLS de antes', str(e.exception))
        self.assertTrue(e.exception.corregir)

    def test_la_ip_tiene_que_ser_de_un_equipo(self):
        # fuera de las pruebas, 127.0.0.1 no vale (comprueba_ip): ni se conecta
        with redfish_de_mentira(self.contexto) as (s, puerto):
            with mock.patch.object(api_https, '_bucle_local_en_pruebas', False):
                with self.assertRaises(redfish.ErrorRedfish):
                    redfish.lee(acceso(puerto), '127.0.0.1', self.huella)
        self.assertEqual(s.peticiones, [])

    def test_un_enlace_a_otro_equipo_no_se_sigue(self):
        with redfish_de_mentira(self.contexto) as (otro, puerto_otro):
            respuestas = respuestas_de()
            fuera = [f'https://127.0.0.1:{puerto_otro}/redfish/v1/Systems/X', f'//127.0.0.1:{puerto_otro}/redfish/v1/S',
                     '/redfish/v1/../../etc/passwd', '/otra/cosa', '/redfish/v1/Systems/a%2Fb', '/redfish/v1/S?x=1',
                     {'@odata.id': 12}, 'nada']
            respuestas['/redfish/v1/Systems'] = coleccion('/redfish/v1/Systems',
                                                          ['/redfish/v1/Systems/System.Embedded.1', *fuera])
            respuestas['/redfish/v1/'] = objeto('/redfish/v1/', Systems={'@odata.id': '/redfish/v1/Systems'},
                                                Managers={'@odata.id': f'https://127.0.0.1:{puerto_otro}/redfish/v1/M'})
            with redfish_de_mentira(self.contexto, respuestas) as (s, puerto):
                lec = redfish.lee(acceso(puerto), '127.0.0.1', self.huella)
        self.assertEqual(otro.peticiones, [])
        self.assertEqual(len(lec.sistemas), 1)
        self.assertEqual(lec.gestores, [])
        self.assertTrue(all(redfish.RUTA.fullmatch(p['ruta']) for p in s.peticiones), s.peticiones)
        self.assertTrue(any('no se siguen' in a for a in lec.avisos), lec.avisos)

    def test_un_401_para_ahi(self):
        with redfish_de_mentira(self.contexto) as (s, puerto):
            with self.assertRaises(redfish.ErrorRedfish) as e:
                redfish.lee(acceso(puerto, contrasena='otra-' + 'que-no'), '127.0.0.1', self.huella)
        self.assertTrue(e.exception.credenciales)
        self.assertIn('credenciales no válidas', str(e.exception))
        self.assertEqual(len(s.peticiones), 1)

    def test_una_redireccion_no_se_sigue(self):
        respuestas = respuestas_de()
        respuestas['/redfish/v1/'] = (302, b'', {'Location': 'https://198.51.100.9/redfish/v1/'})
        with redfish_de_mentira(self.contexto, respuestas) as (s, puerto):
            with self.assertRaises(redfish.ErrorRedfish) as e:
                redfish.lee(acceso(puerto), '127.0.0.1', self.huella)
        self.assertIn('redirección', str(e.exception))
        self.assertEqual(len(s.peticiones), 1)

    def test_tope_de_miembros(self):
        respuestas = respuestas_de()
        tarjetas = '/redfish/v1/Systems/System.Embedded.1/EthernetInterfaces'
        respuestas[tarjetas] = coleccion(tarjetas, [f'{tarjetas}/N{i}' for i in range(100)])
        for i in range(100):
            respuestas[f'{tarjetas}/N{i}'] = objeto(f'{tarjetas}/N{i}', MACAddress=f'02:00:00:00:{i // 256:02x}:{i % 256:02x}')
        with redfish_de_mentira(self.contexto, respuestas) as (s, puerto):
            lec = redfish.lee(acceso(puerto), '127.0.0.1', self.huella)
        self.assertLessEqual(sum(1 for p in s.peticiones if p['ruta'].startswith(f'{tarjetas}/')), redfish.MAS_MIEMBROS)
        self.assertTrue(any('solo se siguen' in a for a in lec.avisos), lec.avisos)

    def test_tope_de_peticiones(self):
        with mock.patch.object(redfish, 'MAS_PETICIONES', 3):
            with redfish_de_mentira(self.contexto) as (s, puerto):
                with self.assertRaises(redfish.ErrorRedfish) as e:
                    redfish.lee(acceso(puerto), '127.0.0.1', self.huella)
        self.assertEqual(len(s.peticiones), 3)
        self.assertIn('peticiones', str(e.exception))

    def test_tope_de_tamano(self):
        respuestas = respuestas_de()
        respuestas['/redfish/v1/'] = objeto('/redfish/v1/', Relleno='x' * 5000)
        with mock.patch.object(redfish, 'MAXIMO_RESPUESTA', 2000):
            with redfish_de_mentira(self.contexto, respuestas) as (s, puerto):
                with self.assertRaises(redfish.ErrorRedfish):
                    redfish.lee(acceso(puerto), '127.0.0.1', self.huella)

    def test_tope_de_tiempo(self):
        with redfish_de_mentira(self.contexto, lento=0.6) as (s, puerto):
            empieza = time.monotonic()
            with self.assertRaises(redfish.ErrorRedfish):
                redfish.lee(acceso(puerto), '127.0.0.1', self.huella, plazo=1)
        self.assertLess(time.monotonic() - empieza, 5)
        self.assertLess(len(s.peticiones), 4)


class SinDatosDeMas(SimpleTestCase):
    def test_el_acceso_no_ensena_la_contrasena(self):
        a = acceso(443)
        self.assertNotIn(CONTRASENA, repr(a))
        self.assertNotIn(CONTRASENA, str(a))
        self.assertNotIn(CONTRASENA, repr(redfish.ErrorRedfish('x')))

    def test_rutas(self):
        for buena in ('/redfish/v1/', '/redfish/v1/Systems', '/redfish/v1/Systems/System.Embedded.1'):
            self.assertEqual(redfish.ruta_de(buena), buena)
        for mala in ('https://x/redfish/v1/', '//x/redfish/v1/', '/redfish/v1/..', '/redfish/v1/./a', '/redfish/v2/',
                     '/redfish/v1/a b', '/redfish/v1/a%2e', '/redfish/v1//a', '', None, 3, {'@odata.id': None}):
            self.assertEqual(redfish.ruta_de(mala), '', mala)

    def test_las_mac_de_multidifusion_no_valen(self):
        self.assertEqual(redfish.mac('03:00:5E:00:53:01'), '')
        self.assertEqual(redfish.mac('00:00:00:00:00:00'), '')
        self.assertEqual(redfish.mac('02-00-5E-00-53-01'), '02:00:5e:00:53:01')

    def test_solo_la_ronda_descifra_la_contrasena(self):
        """acceso_redfish() (lo que descifra la contraseña de un perfil de Redfish) solo se llama desde la ronda, que
        solo lanza el contenedor lecturas: ni la web ni el descubrimiento."""
        raiz = Path(settings.BASE_DIR)
        usan = sorted(str(p.relative_to(raiz)) for p in raiz.rglob('*.py')
                      if 'acceso_redfish(' in p.read_text(encoding='utf-8') and not p.name.startswith('tests'))
        self.assertEqual(usan, ['descubrimiento/models.py', 'escaner/ronda_redfish.py'])
        modelo = Path(raiz, 'descubrimiento/models.py').read_text(encoding='utf-8')
        self.assertEqual(len(re.findall(r'acceso_redfish\(', modelo)), 1)       # solo su definición


# ---------------------------------------------------------------------------------------------------- la ronda
@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class ConUnaGestion(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.d = Datos()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            cls.perfil = PerfilAcceso(nombre='iDRAC de solo lectura', tipo=TipoPerfil.REDFISH, puerto=443, espera=3,
                                      reintentos=0, usuario=USUARIO)
            cls.perfil.pon('contrasena', CONTRASENA)
            cls.perfil.save()
        cls.srv = Maquina.objects.create(nombre='srv-rf01')
        MAC.objects.create(maquina=cls.srv, direccion='02:00:5e:00:53:10')
        cls.ip = DireccionIP.objects.create(direccion=inet('10.20.0.41/23'))
        cls.web = cls.web_en(cls.ip, 443)

    @classmethod
    def web_en(cls, ip, puerto, esquema='https', **campos):
        from red.models import PuertoAbierto
        abierto = PuertoAbierto.objects.create(ip=ip, puerto=puerto, servicio=esquema)
        return WebEncontrada.objects.create(
            puerto=abierto, esquema=esquema, codigo=200, url=f'{esquema}://{ip.direccion.ip}:{puerto}/',
            titulo='iDRAC9', categoria=huellas_web.GESTION, producto='iDRAC 9', confianza=huellas_web.ALTA,
            huella='AB' * 32, **campos)

    def gestion(self, web=None, confirmada=True, **campos):
        web = web or self.web
        datos = {'destino_confirmado': f'{web.ip_texto}:{web.numero}', 'huella_confirmada': ':'.join(['AB'] * 32)}
        return GestionRedfish.objects.create(web=web, perfil=self.perfil, **(datos if confirmada else {}), **campos)

    def lector(self, **datos):
        """Un lector de mentira: apunta con qué se le llama y da una lectura como la del iDRAC de mentira."""
        llamadas = []

        def lee(acceso_, host, huella):
            llamadas.append((acceso_, host, huella))
            if 'error' in datos:
                raise datos['error']
            return redfish.Lectura(
                version='1.11.0', producto='iDRAC', sistemas=[redfish.Sistema(
                    ruta='/redfish/v1/Systems/1', num_serie=datos.get('serie', 'SRV0001'), sku='ETQ0001',
                    modelo='PowerEdge R650', fabricante='Dell Inc.', nombre='srv-rf01',
                    macs=datos.get('macs', ['02:00:5e:00:53:10']))],
                gestores=[redfish.Gestor(ruta='/redfish/v1/Managers/1', firmware='7.0', macs=['02:00:5e:00:53:99'])],
                peticiones=9)
        lee.llamadas = llamadas
        return lee


class LaRonda(ConUnaGestion):
    def test_sin_confirmar_no_toca_ni_se_le_manda_nada(self):
        g = self.gestion(confirmada=False)
        self.assertNotIn(g, list(ronda_redfish.que_toca()))
        lector = self.lector()
        (x,) = ronda_redfish.Ronda(lector=lector).ejecuta(gestiones=[g])
        self.assertEqual(lector.llamadas, [])
        self.assertTrue(x.error and x.configuracion)

    def test_confirmada_se_lee_y_se_asocia(self):
        g = self.gestion()
        self.assertEqual(list(ronda_redfish.que_toca()), [g])
        lector = self.lector()
        (x,) = ronda_redfish.Ronda(lector=lector).ejecuta()
        ((a, host, huella),) = lector.llamadas
        self.assertEqual((a.usuario, a.contrasena, host, huella), (USUARIO, CONTRASENA, '10.20.0.41', g.huella_confirmada))
        self.assertEqual(x.error, '')
        g.refresh_from_db()
        self.assertIsNotNone(g.ultima_buena)
        self.assertEqual(g.leido['series'], ['ETQ0001', 'SRV0001'])
        self.assertEqual(g.leido['macs'], ['02:00:5e:00:53:10'])
        self.web.refresh_from_db()
        self.assertEqual((self.web.maquina_gestionada, self.web.gestion), (self.srv, GestionWeb.REDFISH))
        # ya leída: no vuelve a tocar hasta mañana o hasta que se pida
        self.assertEqual(list(ronda_redfish.que_toca()), [])
        self.assertEqual(list(ronda_redfish.que_toca(timezone.now() + timedelta(days=1, minutes=1))), [g])
        GestionRedfish.objects.filter(pk=g.pk).update(pedida=timezone.now() + timedelta(seconds=1))
        self.assertEqual(list(ronda_redfish.que_toca()), [g])

    def test_lo_que_no_se_le_manda(self):
        """Por HTTP, con TLS de antes, por un nombre, en otro puerto, en una VRF, en un segmento de una sonda o con
        el destino cambiado: no se llama al lector."""
        from nucleo.pruebas import red
        from red.models import VRF
        from sondas.models import SegmentoDeSonda, Sonda
        n = iter(range(50, 99))

        def otra_ip(**campos):
            return DireccionIP.objects.create(direccion=inet(f'10.20.0.{next(n)}/23'), **campos)
        casos = {
            'http': lambda: self.gestion(self.web_en(otra_ip(), 443, 'http')),
            'tls de antes': lambda: self.gestion(self.web_en(otra_ip(), 443, cifrado_debil='TLSv1 · AES128-SHA')),
            'otro puerto': lambda: self.gestion(self.web_en(otra_ip(), 8443)),
            'por nombre': lambda: self.gestion(self.web_en(otra_ip(), 443, host='bmc.example.org')),
            'vrf': lambda: self.gestion(self.web_en(otra_ip(vrf=VRF.objects.create(nombre='Aislada')), 443)),
            'cambiado': lambda: self.gestion(self.web_en(otra_ip(), 443), confirmada=False,
                                             destino_confirmado='10.20.0.99:443',
                                             huella_confirmada=':'.join(['AB'] * 32)),
        }
        sonda = Sonda.objects.create(nombre='sonda-rf')
        SegmentoDeSonda.objects.create(sonda=sonda, segmento=Segmento.objects.create(red=red('10.20.4.0/24')))
        ip_sonda = DireccionIP.objects.create(direccion=inet('10.20.4.10/24'))
        casos['sonda'] = lambda: self.gestion(self.web_en(ip_sonda, 443))
        for caso, crea in casos.items():
            with self.subTest(caso):
                g = crea()
                lector = self.lector()
                (x,) = ronda_redfish.Ronda(lector=lector).ejecuta(gestiones=[g])
                self.assertEqual(lector.llamadas, [])
                self.assertTrue(x.error, caso)
                self.assertTrue(x.configuracion, caso)
                self.assertIn('No se le ha mandado nada', x.error)
        g = GestionRedfish.objects.get(web__puerto__ip=ip_sonda)
        self.assertIn('las sondas no llevan credenciales', g.error)

    def test_las_credenciales_rechazadas_no_se_vuelven_a_probar_solas(self):
        g = self.gestion()
        lector = self.lector(error=redfish.ErrorRedfish(redfish.CREDENCIALES.format(estado=401), credenciales=True,
                                                        corregir=redfish.PERFIL))
        ronda_redfish.Ronda(lector=lector).ejecuta()
        g.refresh_from_db()
        self.assertTrue(g.rechazada)
        self.assertIn('credenciales no válidas', g.error.lower())
        self.assertEqual(g.estado, g.AVISO)
        # ni mañana, ni pasado
        self.assertEqual(list(ronda_redfish.que_toca(timezone.now() + timedelta(days=3))), [])
        # con el perfil cambiado (otra contraseña) o con «Leer ahora», sí
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(modificado=timezone.now() + timedelta(seconds=1))
        self.assertEqual(list(ronda_redfish.que_toca()), [g])
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(modificado=g.ultima - timedelta(seconds=1))
        self.assertEqual(list(ronda_redfish.que_toca()), [])
        GestionRedfish.objects.filter(pk=g.pk).update(pedida=timezone.now() + timedelta(seconds=1))
        self.assertEqual(list(ronda_redfish.que_toca()), [g])

    def test_otro_certificado_lo_deja_por_confirmar(self):
        g = self.gestion()
        otra = ':'.join(['CD'] * 32)
        lector = self.lector(error=redfish.ErrorRedfish('el certificado que presenta no es el que se confirmó',
                                                        corregir=redfish.CONFIRMAR, huella=otra))
        ronda_redfish.Ronda(lector=lector).ejecuta()
        g.refresh_from_db()
        self.assertEqual(g.huella_vista, otra)
        self.assertEqual(g.huella_confirmada, ':'.join(['AB'] * 32))       # la confirmada no cambia sola
        from descubrimiento.models import estado_redfish
        self.assertEqual(estado_redfish(g)[0], 'Por confirmar')

    def test_sin_la_clave_del_servidor_no_lee(self):
        g = self.gestion()
        lector = self.lector()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            (x,) = ronda_redfish.Ronda(lector=lector).ejecuta(gestiones=[g])
        self.assertEqual(lector.llamadas, [])
        self.assertTrue(x.configuracion)

    def test_simular_no_guarda(self):
        g = self.gestion()
        ronda_redfish.Ronda(simular=True, lector=self.lector()).ejecuta()
        g.refresh_from_db()
        self.assertIsNone(g.ultima)

    def test_si_le_cambian_el_destino_mientras_lee_no_se_guarda(self):
        g = self.gestion()

        class Cambiada(ronda_redfish.Ronda):
            def _guarda(self, leido, ahora):       # alguien le quita la confirmación mientras se lee
                GestionRedfish.objects.filter(pk=g.pk).update(destino_confirmado='', huella_confirmada='')
                super()._guarda(leido, ahora)
        (x,) = Cambiada(lector=self.lector()).ejecuta()
        self.assertFalse(x.guardada)
        g.refresh_from_db()
        self.assertIsNone(g.ultima)
        self.web.refresh_from_db()
        self.assertIsNone(self.web.maquina_gestionada)

    def test_no_queda_la_contrasena_en_ningun_sitio(self):
        self.gestion()
        ronda_redfish.Ronda(lector=self.lector()).ejecuta()
        with connection.cursor() as c:
            c.execute("SELECT row_to_json(g)::text FROM descubrimiento_gestionredfish g")
            filas = [f[0] for f in c.fetchall()]
            c.execute("SELECT row_to_json(e)::text FROM descubrimiento_gestionredfishevent e")
            filas += [f[0] for f in c.fetchall()]
        self.assertTrue(filas)
        self.assertFalse([f for f in filas if CONTRASENA in f or BASICA in f])


class DeVerdadContraLaDeMentira(Certificados, ConUnaGestion):
    """La ronda con el lector de verdad, contra la gestión remota de mentira en 127.0.0.1."""

    def test_confirmada_se_lee(self):
        ip = DireccionIP.objects.create(direccion=inet('127.0.0.1/8'))
        with redfish_de_mentira(self.contexto) as (s, puerto):
            PerfilAcceso.objects.filter(pk=self.perfil.pk).update(puerto=puerto)
            web = self.web_en(ip, puerto)
            g = GestionRedfish.objects.create(web=web, perfil=PerfilAcceso.objects.get(pk=self.perfil.pk),
                                              destino_confirmado=f'127.0.0.1:{puerto}', huella_confirmada=self.huella)
            (x,) = ronda_redfish.Ronda().ejecuta(gestiones=[GestionRedfish.objects.select_related(
                'perfil', 'web__puerto__ip').get(pk=g.pk)])
        self.assertEqual(x.error, '')
        self.assertTrue(s.peticiones)
        self.assertTrue(all(p['metodo'] == 'GET' and p['autorizacion'] == BASICA for p in s.peticiones))
        web.refresh_from_db()
        self.assertEqual(web.maquina_gestionada, self.srv)

    def test_con_otro_certificado_no_le_llega_nada(self):
        ip = DireccionIP.objects.create(direccion=inet('127.0.0.1/8'))
        with redfish_de_mentira(self.contexto_otro) as (s, puerto):
            PerfilAcceso.objects.filter(pk=self.perfil.pk).update(puerto=puerto)
            web = self.web_en(ip, puerto)
            g = GestionRedfish.objects.create(web=web, perfil=PerfilAcceso.objects.get(pk=self.perfil.pk),
                                              destino_confirmado=f'127.0.0.1:{puerto}', huella_confirmada=self.huella)
            ronda_redfish.Ronda().ejecuta(gestiones=[GestionRedfish.objects.select_related(
                'perfil', 'web__puerto__ip').get(pk=g.pk)])
        self.assertEqual(s.peticiones, [])
        g.refresh_from_db()
        self.assertEqual((g.huella_vista, g.configuracion), (self.huella_otra, True))


class LaOrden(ConUnaGestion):
    def test_dice_cada_una_y_toma_su_candado(self):
        self.gestion()
        salida = StringIO()
        with mock.patch.object(redfish, 'lee', self.lector()):
            call_command('lee_redfish', stdout=salida)
        texto = salida.getvalue()
        self.assertIn('iDRAC 9 en', texto)
        self.assertIn('1 gestión remota leída, sin errores.', texto)
        self.assertNotIn(CONTRASENA, texto)

    def test_sin_nada_que_leer_no_dice_nada(self):
        salida = StringIO()
        call_command('lee_redfish', stdout=salida)
        self.assertEqual(salida.getvalue(), '')

    def test_otra_en_marcha(self):
        from nucleo.management.commands.limpieza_diaria import LIMPIEZA
        from nucleo.tests_limpieza_candado import otra_conexion

        from .management.commands.lee_redfish import YA_EN_MARCHA
        from .snmp import ronda
        self.assertNotIn(ronda_redfish.CANDADO, (7203101, 7203102, LIMPIEZA, ronda.CANDADO, 7203105, 7203106))
        self.gestion()
        otra = otra_conexion()
        self.addCleanup(otra.close)
        self.assertTrue(otra.execute('SELECT pg_try_advisory_lock(%s)', [ronda_redfish.CANDADO]).fetchone()[0])
        lector = self.lector()
        salida = StringIO()
        with mock.patch.object(redfish, 'lee', lector):
            call_command('lee_redfish', stdout=salida)
        self.assertEqual(salida.getvalue(), YA_EN_MARCHA + '\n')
        self.assertEqual(lector.llamadas, [])

    def test_una_sin_confirmar_no_se_lee_ni_a_mano(self):
        from django.core.management.base import CommandError
        g = self.gestion(confirmada=False)
        with self.assertRaises(CommandError):
            call_command('lee_redfish', web=g.web_id, stdout=StringIO())
