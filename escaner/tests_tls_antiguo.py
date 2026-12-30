"""
Pruebas, de verdad contra servidores de pruebas en 127.0.0.1 (sin red de fuera ni datos de nadie), de:
- el TLS de antes (escaner/saludo_tls.py): un equipo que solo saluda con TLS 1.0 se lee igual (su web, su certificado
  y su servicio) y queda marcado «cifrado débil», con su protocolo y su cifrado; uno de hoy no; y lo que no es TLS o
  pide un certificado de cliente no se reintenta;
- lo que se lee además de la gestión remota de un servidor (escaner/webs.py: lee_gestion): solo GET a las raíces
  públicas que documenta su fabricante (Redfish, el XML del iLO), sin credenciales, cabeceras de sesión ni cookies,
  con su tope de bytes; nunca a lo que no es una gestión remota, a la leída por un nombre ni a los puertos que no se
  tocan.
El certificado es de pruebas, generado aquí; el nº de serie, inventado.
"""
import gc
import json
import ssl
import sys
import tempfile
import types
import warnings
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import SimpleTestCase

from . import huellas_web, saludo_tls, servicios, sondas, webs
from .tests_certificados import firma, nombre
from .tests_servicios import Escucha, http, rapido, respuesta_http
from .tests_webs import Servidor, cabeceras_de, contexto_tls, cuatrocientos, pagina, respuesta


def contexto_antiguo(carpeta, cn='consola.example.org'):
    """Un servidor TLS que solo saluda con TLS 1.0 (como el firmware de un equipo de hace años): (contexto, DER)."""
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    der, cert = firma(nombre(cn), k, nombre(cn), k)
    pem, key = Path(carpeta, 'c.pem'), Path(carpeta, 'k.pem')
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        contexto.minimum_version = contexto.maximum_version = ssl.TLSVersion.TLSv1
        contexto.set_ciphers('ALL:@SECLEVEL=0')
    contexto.load_cert_chain(pem, key)
    return contexto, der


def antiguo(prueba):
    with tempfile.TemporaryDirectory() as carpeta:
        return contexto_antiguo(carpeta)


def moderno(prueba):
    with tempfile.TemporaryDirectory() as carpeta:
        return contexto_tls(carpeta)


class TLSDeAntes(SimpleTestCase):
    def setUp(self):
        try:
            contexto_antiguo_de_prueba, _ = antiguo(self)
        except ssl.SSLError as e:          # un OpenSSL sin TLS 1.0 ni en el servidor de pruebas
            self.skipTest(f'Sin TLS 1.0 en este OpenSSL: {e}')
        del contexto_antiguo_de_prueba

    def test_la_web_se_lee_y_queda_marcada(self):
        contexto, _ = antiguo(self)
        s = Servidor(self, pagina('Consola'), tls=contexto)
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertEqual((lectura.esquema, lectura.codigo, lectura.titulo), ('https', 200, 'Consola'))
        self.assertTrue(lectura.cifrado_debil.startswith('TLSv1 · '), lectura.cifrado_debil)
        self.assertIn('CN=consola.example.org', lectura.sujeto)
        self.assertEqual(s.conexiones, 2)           # el saludo de hoy, que no sale, y el de antes

    def test_con_tls_de_hoy_no_es_debil(self):
        contexto, _ = moderno(self)
        s = Servidor(self, pagina('Consola'), tls=contexto)
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertEqual((lectura.codigo, lectura.cifrado_debil), (200, ''))
        self.assertEqual(s.conexiones, 1)

    def test_lo_que_no_es_tls_no_se_reintenta(self):
        # un HTTP en un puerto que se prueba primero por HTTPS: el saludo no sale por no ser TLS; después, por HTTP
        s = Servidor(self, pagina('Sin TLS'), sin_http=cuatrocientos)
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertEqual((lectura.esquema, lectura.titulo, lectura.cifrado_debil), ('http', 'Sin TLS', ''))
        self.assertEqual(s.conexiones, 2)           # una por HTTPS (sin el de antes) y otra por HTTP

    def test_el_que_pide_certificado_de_cliente_no_se_reintenta(self):
        error = ssl.SSLError(1, '[SSL: TLSV13_ALERT_CERTIFICATE_REQUIRED] certificate required')
        error.reason = 'TLSV13_ALERT_CERTIFICATE_REQUIRED'
        self.assertFalse(saludo_tls.vale_el_antiguo(error))
        self.assertFalse(saludo_tls.vale_el_antiguo(ssl.SSLEOFError()))
        protocolo = ssl.SSLError(1, '[SSL: UNSUPPORTED_PROTOCOL] unsupported protocol')
        protocolo.reason = 'UNSUPPORTED_PROTOCOL'
        self.assertTrue(saludo_tls.vale_el_antiguo(protocolo))
        self.assertFalse(saludo_tls.vale_el_antiguo(OSError('sin red')))

    def test_su_certificado_se_lee(self):
        contexto, der = antiguo(self)
        s = Servidor(self, pagina('Consola'), tls=contexto)
        self.assertEqual(sondas.certificado('127.0.0.1', s.puerto, espera=3), der)

    def test_su_servicio_dice_que_es_debil(self):
        contexto, _ = antiguo(self)
        s = Escucha(self, http(respuesta_http(200, b'<title>Consola</title>', [('Server', 'nginx')])), tls=contexto)
        r = rapido(s.puerto)
        self.assertTrue(r.tls)
        self.assertIn('cifrado débil (TLSv1 · ', r.detalle)
        # y uno de hoy, no
        contexto, _ = moderno(self)
        r = rapido(Escucha(self, http(respuesta_http(200, b'<title>Consola</title>')), tls=contexto).puerto)
        self.assertNotIn('cifrado débil', r.detalle)

    def test_el_saludo_de_antes_no_comprueba_nada_ni_manda_nada(self):
        c = saludo_tls.antiguo()
        self.assertEqual((c.check_hostname, c.verify_mode), (False, ssl.CERT_NONE))
        self.assertIsNone(c.get_ca_certs() or None)

    def recoge_la_basura(self, lee, *funciones):
        """(lo que avisa al recogerse, los marcos de esas funciones que se quedan en un ciclo) de lee(): con el
        recolector parado mientras lee, para que lo que deje en un ciclo se quede hasta recogerlo aquí."""
        codigos = {f.__code__ for f in funciones}
        ignoradas = []
        gc.collect()
        gc.disable()
        self.addCleanup(gc.enable)
        try:
            with mock.patch.object(sys, 'unraisablehook', ignoradas.append):
                lee()
                gc.set_debug(gc.DEBUG_SAVEALL)
                try:
                    gc.collect()
                    marcos = [o for o in gc.garbage if isinstance(o, types.FrameType) and o.f_code in codigos]
                finally:
                    gc.set_debug(0)
                    gc.garbage.clear()
        finally:
            gc.enable()
        avisos = [f'{u.err_msg}: {u.exc_type.__name__}: {u.exc_value}' for u in ignoradas
                  if 'HTTPResponse' in f'{u.err_msg} {u.object!r}']
        return avisos, [m.f_code.co_name for m in marcos]

    def test_la_web_que_no_se_lee_entera_no_avisa_al_recogerse(self):
        """Un equipo que solo saluda con lo de antes y enseña una página que no se lee entera (el 503 largo de un
        HTTP.sys, una redirección que no se sigue): el error del saludo de hoy no deja un ciclo con lo de la lectura
        («Exception ignored while finalizing file <http.client.HTTPResponse>: ValueError: I/O operation on closed
        file», al recogerlo) y cada respuesta se cierra antes que su conexión."""
        contexto, _ = antiguo(self)
        larga = respuesta(503, b'<html><head><title>Service Unavailable</title></head>' + b'x' * 100_000,
                          {'Content-Type': 'text/html', 'Server': 'Microsoft-HTTPAPI/2.0'})
        a_otra = respuesta(302, b'x' * 1000, {'Location': 'https://otra.example.org/'})
        for codigo, r in ((503, larga), (302, a_otra)):
            with self.subTest(codigo):
                s = Servidor(self, r, tls=contexto)
                leidas = []
                avisos, ciclos = self.recoge_la_basura(
                    lambda: leidas.append(webs.lee_una('127.0.0.1', s.puerto, https_primero=True)),
                    webs._saluda, webs._pide)
                self.assertEqual((leidas[0].codigo, leidas[0].cifrado_debil[:5]), (codigo, 'TLSv1'))
                self.assertEqual(avisos, [])
                self.assertEqual(ciclos, [])

    def test_el_saludo_de_antes_de_los_servicios_no_deja_ciclos(self):
        contexto, _ = antiguo(self)
        s = Escucha(self, http(respuesta_http(200, b'<title>Consola</title>')), tls=contexto)
        leidos = []
        _, ciclos = self.recoge_la_basura(lambda: leidos.append(rapido(s.puerto)), servicios._saludo)
        self.assertIn('cifrado débil', leidos[0].detalle)
        self.assertEqual(ciclos, [])


REDFISH_DELL = json.dumps({'@odata.id': '/redfish/v1', 'Vendor': 'Dell',
                           'Oem': {'Dell': {'ServiceTag': 'ABC1234'}}}).encode()
XML_ILO = (b'<?xml version="1.0"?><RIMP><HSI><SBSN>AB12345678</SBSN><SPN>ProLiant DL360 Gen10</SPN></HSI>'
           b'<MP><PN>Integrated Lights-Out 5 (iLO 5)</PN><FWRI>2.10</FWRI></MP></RIMP>')


class LaGestionRemota(SimpleTestCase):
    def https(self, rutas):
        contexto, _ = moderno(self)
        return Servidor(self, rutas, tls=contexto)

    def sin_credenciales(self, servidor):
        for peticion in servidor.peticiones:
            self.assertTrue(peticion.startswith(b'GET '), peticion[:40])
            cabeceras = cabeceras_de(peticion)
            for prohibida in ('authorization', 'cookie', 'x-auth-token', 'proxy-authorization'):
                self.assertNotIn(prohibida, cabeceras)

    def test_un_idrac_dice_su_numero_de_serie_sin_entrar(self):
        s = self.https({'/': pagina('iDRAC9'), '/redfish/v1/': respuesta(200, REDFISH_DELL, {
            'Content-Type': 'application/json'})})
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertEqual(s.rutas(), ['/', '/redfish/v1/'])
        self.sin_credenciales(s)
        self.assertEqual(lectura.gestion, {'fabricante': 'Dell', 'num_serie': 'ABC1234',
                                           'fuentes': {'fabricante': 'redfish', 'num_serie': 'redfish'}})
        c = huellas_web.clasifica(webs.datos_de_la_lectura(lectura, s.puerto))
        self.assertEqual((c.producto, c.identificadores['num_serie']), ('iDRAC 9', 'ABC1234'))

    def test_un_ilo_con_su_xml(self):
        s = self.https({'/': pagina('iLO 5'), '/xmldata?item=all': respuesta(200, XML_ILO, {
            'Content-Type': 'text/xml'})})
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertEqual(s.rutas(), ['/', '/xmldata?item=all', '/redfish/v1/'])      # (el de Redfish, un 404)
        self.sin_credenciales(s)
        g = lectura.gestion
        self.assertEqual((g['num_serie'], g['modelo'], g['fuentes']['num_serie']),
                         ('AB12345678', 'ProLiant DL360 Gen10', 'xmldata'))

    def test_lo_que_no_es_una_gestion_remota_no_se_pide_mas(self):
        s = self.https({'/': pagina('Printer status')})
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertEqual((s.rutas(), lectura.gestion), (['/'], {}))

    def test_por_su_nombre_no_se_pide_mas(self):
        s = self.https({'/': pagina('iDRAC9'), '/redfish/v1/': respuesta(200, REDFISH_DELL)})
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True, nombre='srv01-idrac.example.org')
        self.assertEqual((s.rutas(), lectura.gestion), (['/'], {}))

    def test_ni_en_los_puertos_que_no_se_tocan(self):
        s = self.https({'/': pagina('iDRAC9'), '/redfish/v1/': respuesta(200, REDFISH_DELL)})
        with mock.patch.object(webs, 'NO_SE_TOCAN', frozenset({s.puerto})):
            lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertEqual((s.rutas(), lectura.gestion), (['/'], {}))
        self.assertTrue(servicios.NO_SE_TOCAN)      # (la lista de verdad: impresoras, equipos industriales)

    def test_lo_que_responde_de_mas_no_se_lee(self):
        enorme = json.dumps({'Vendor': 'Dell', 'Relleno': 'x' * huellas_web.GESTION_MAXIMO}).encode()
        s = self.https({'/': pagina('iDRAC9'), '/redfish/v1/': respuesta(200, enorme)})
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertEqual(lectura.gestion, {})

    def test_las_pistas_de_su_html(self):
        cuerpo = (b'<!doctype html><html><head><title>Login</title><script src="/js/idrac.js"></script></head>'
                  b'<body></body></html>')
        s = self.https({'/': respuesta(200, cuerpo, {'Content-Type': 'text/html'})})
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertIn('idrac', lectura.pistas)
        self.assertIn('/redfish/v1/', s.rutas())        # con la pista basta para saber que es un iDRAC
