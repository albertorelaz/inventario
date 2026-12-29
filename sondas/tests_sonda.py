"""
La sonda de principio a fin (manage.py sonda): en su hilo, sin base de datos y con la red simulada, habla por HTTPS de
verdad con un servidor en 127.0.0.1 que hace de proxy del central (y pasa cada petición a la aplicación): comprueba su
certificado por la huella (o por la autoridad que lo firma) antes de mandar nada, pide su configuración, barre, escanea
los puertos y manda los dos informes, que el central apunta. Con otro certificado no manda nada; sin token o con uno
que no vale, lo dice. También --comprobar, el bucle (que sigue tras un fallo) y que en el servidor no arranca.
"""
import hashlib
import io
import logging
import queue
import socket
import ssl
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from django.core.management import CommandError, call_command
from django.db.backends.base.base import BaseDatabaseWrapper
from django.test import TestCase, override_settings

from escaner import sondas as red_local
from escaner import tests as pruebas_escaner        # (sin importar sus clases: se lanzarían también aquí)
from escaner.tests import red_simulada
from escaner.tests_api_panos import _certificado as certificado
from escaner.tests_webs import contexto_tls
from red.models import DireccionIP

from . import lectura, tokens
from .management.commands import sonda as orden_sonda
from .models import EstadoInforme, ReporteSonda, SegmentoDeSonda, Sonda

CABECERAS_DE_VUELTA = ('Content-Type', 'Content-Encoding', 'Retry-After', 'WWW-Authenticate', 'Cache-Control')


class CentralDeMentira:
    """El proxy del central en 127.0.0.1: TLS con su certificado y cada petición, entera, a la aplicación (el cliente de
    pruebas de Django) en el hilo de la prueba (atiende): así ve la base de la prueba."""

    def __init__(self, prueba, contexto):
        self.prueba, self.contexto = prueba, contexto
        self.cola = queue.Queue()
        self.peticiones = []
        self.escucha = socket.create_server(('127.0.0.1', 0))
        self.puerto = self.escucha.getsockname()[1]
        prueba.addCleanup(self.escucha.close)
        threading.Thread(target=self._acepta, daemon=True).start()

    def _acepta(self):
        while True:
            try:
                crudo, _ = self.escucha.accept()
            except OSError:
                return
            threading.Thread(target=self._atiende, args=(crudo,), daemon=True).start()

    def _atiende(self, crudo):
        try:
            crudo.settimeout(10)
            conexion = self.contexto.wrap_socket(crudo, server_side=True)
            datos = b''
            while b'\r\n\r\n' not in datos:
                trozo = conexion.recv(65536)
                if not trozo:
                    return
                datos += trozo
            cabeza, _, cuerpo = datos.partition(b'\r\n\r\n')
            lineas = cabeza.decode('latin-1').split('\r\n')
            metodo, ruta, _ = lineas[0].split(' ', 2)
            cabeceras = {}
            for linea in lineas[1:]:
                nombre, _, valor = linea.partition(':')
                cabeceras[nombre.strip().lower()] = valor.strip()
            largo = int(cabeceras.get('content-length', '0'))
            while len(cuerpo) < largo:
                trozo = conexion.recv(65536)
                if not trozo:
                    break
                cuerpo += trozo
            hecho, caja = threading.Event(), []
            self.cola.put((metodo, ruta, cabeceras, cuerpo, hecho, caja))
            if hecho.wait(30) and caja:
                conexion.sendall(caja[0])
            conexion.close()
        except (OSError, ssl.SSLError):
            pass
        finally:
            crudo.close()

    def atiende(self, hilo):
        """Las peticiones que llegan, hasta que acaba el hilo de la sonda."""
        while hilo.is_alive() or not self.cola.empty():
            try:
                metodo, ruta, cabeceras, cuerpo, hecho, caja = self.cola.get(timeout=0.05)
            except queue.Empty:
                continue
            self.peticiones.append((metodo, ruta, cabeceras))
            meta = {f'HTTP_{k.upper().replace("-", "_")}': v for k, v in cabeceras.items()
                    if k not in ('content-type', 'content-length', 'host')}
            r = self.prueba.client.generic(metodo, ruta, cuerpo, content_type=cabeceras.get('content-type', ''),
                                           **meta)
            caja.append(b''.join([f'HTTP/1.1 {r.status_code} Prueba\r\n'.encode(),
                                  *(f'{k}: {r[k]}\r\n'.encode() for k in CABECERAS_DE_VUELTA if r.has_header(k)),
                                  f'Content-Length: {len(r.content)}\r\nConnection: close\r\n\r\n'.encode(),
                                  r.content]))
            hecho.set()


@override_settings(SECURE_SSL_REDIRECT=False)
class DeLaSondaAlCentral(TestCase):
    @classmethod
    def setUpTestData(cls):
        pruebas_escaner.Reglas.setUpTestData.__func__(cls)
        cls.sonda = Sonda.objects.create(nombre='Almacén')
        for s in (cls.seg, cls.seg_l2, cls.seg_enrutado):
            SegmentoDeSonda.objects.create(sonda=cls.sonda, segmento=s)

    def setUp(self):
        self.token = tokens.pon(self.sonda)
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name)
        # los 401 que se prueban, sin ensuciar la salida
        for nombre in ('django.request', 'sondas'):
            parche = mock.patch.object(logging.getLogger(nombre), 'disabled', True)
            parche.start()
            self.addCleanup(parche.stop)
        contexto, self.der = contexto_tls(self.carpeta)
        self.central = CentralDeMentira(self, contexto)
        self.huella = hashlib.sha256(self.der).hexdigest()

    def entorno(self, **mas):
        return {'INVENTARIO_SONDA_SERVIDOR': f'https://127.0.0.1:{self.central.puerto}',
                'INVENTARIO_SONDA_TOKEN': self.token, 'INVENTARIO_SONDA_HUELLA': self.huella,
                'INVENTARIO_SONDA_CA': '', 'INVENTARIO_IMAGEN': '', 'INVENTARIO_IMAGEN_ID': 'sha256:' + 'f' * 64,
                **mas}

    @contextmanager
    def sin_base(self, hilo):
        """La sonda no tiene base de datos: lo que haga en su hilo con una, falla la prueba."""
        real = BaseDatabaseWrapper.ensure_connection
        usadas = []

        def ensure_connection(conexion):
            if threading.current_thread() is hilo[0]:
                usadas.append(True)
                raise AssertionError('la sonda ha usado la base de datos')
            return real(conexion)
        with mock.patch.object(BaseDatabaseWrapper, 'ensure_connection', ensure_connection):
            yield
        self.assertEqual(usadas, [])

    def sonda_(self, *opciones, **entorno):
        """manage.py sonda con esas opciones, en su hilo (como en su contenedor), mientras el central atiende. (salida,
        errores, la excepción si ha salido con error)."""
        salida, errores, fallo, hilo = io.StringIO(), io.StringIO(), [], [None]

        def corre():
            try:
                call_command('sonda', *opciones, stdout=salida, stderr=errores)
            except BaseException as e:  # noqa: BLE001
                fallo.append(e)
        with self.sin_base(hilo), override_settings(SONDA=True), \
                mock.patch.dict('os.environ', self.entorno(**entorno)), \
                red_simulada(arp=pruebas_escaner.Reglas.RED, ping={'192.168.1.10', '172.16.5.1'},
                             puertos={'192.168.1.11': 443}), \
                mock.patch.object(red_local, 'abiertos', return_value={'10.20.0.50': {22}}), \
                mock.patch.object(red_local, 'nombres_dns', return_value={'10.20.0.50': 'pc-a.example.org'}):
            hilo[0] = threading.Thread(target=corre)
            hilo[0].start()
            self.central.atiende(hilo[0])
            hilo[0].join()
        return salida.getvalue(), errores.getvalue(), (fallo[0] if fallo else None)

    def test_una_vuelta_entera(self):
        salida, errores, fallo = self.sonda_('--una-vez')
        self.assertIsNone(fallo, errores)
        self.assertEqual([(m, r) for m, r, _ in self.central.peticiones],
                         [('GET', '/sondas/api/configuracion/'), ('POST', '/sondas/api/informe/'),
                          ('POST', '/sondas/api/informe/')])
        _, _, cabeceras = self.central.peticiones[1]
        self.assertEqual((cabeceras['content-type'], cabeceras['content-encoding']), ('application/json', 'gzip'))
        self.assertEqual(cabeceras['authorization'], f'Bearer {self.token}')
        self.assertIn('Barrido de 3 segmentos', salida)
        self.assertIn('Escaneo de puertos', salida)
        self.assertNotIn(self.token, salida + errores)
        barrido, puertos = ReporteSonda.objects.order_by('pk')
        self.assertEqual((barrido.tipo, puertos.tipo), ('barrido', 'puertos'))
        self.assertEqual((barrido.descartados, puertos.descartados), (0, 0))
        self.sonda.refresh_from_db()
        self.assertEqual((self.sonda.version, self.sonda.ultima_ip), ('sha256:' + 'f' * 64, '127.0.0.1'))
        # el central lo apunta: las altas en Revisar, los puertos y el nombre DNS, firmados por la sonda
        call_command('informes_sondas', stdout=io.StringIO())
        self.assertEqual(set(ReporteSonda.objects.values_list('estado', flat=True)), {EstadoInforme.APLICADO})
        alta = DireccionIP.objects.get(direccion='10.20.0.60/23')
        self.assertEqual(alta.estado, 'revisar')
        self.assertEqual(alta.pgh_event_model.objects.filter(pgh_obj_id=alta.pk).get().pgh_context.metadata['usuario'],
                         'Sonda Almacén')
        pc = DireccionIP.objects.get(pk=self.a.pk)
        self.assertEqual(pc.nombre_dns, 'pc-a.example.org')
        self.assertTrue(pc.puertos_abiertos.filter(puerto=22).exists())
        # la siguiente vuelta, sin puertos (no toca hasta dentro de unas horas)
        Sonda.objects.filter(pk=self.sonda.pk).update(ultima_configuracion=None)
        self.central.peticiones.clear()
        _, errores, fallo = self.sonda_('--una-vez')
        self.assertIsNone(fallo, errores)
        self.assertEqual(len(self.central.peticiones), 2)

    def test_con_otro_certificado_no_manda_nada(self):
        _, _, fallo = self.sonda_('--una-vez', INVENTARIO_SONDA_HUELLA='ab' * 32)
        self.assertIsInstance(fallo, CommandError)
        self.assertIn('el certificado del central no es el esperado', str(fallo))
        self.assertIn(self.huella.upper()[:8], str(fallo).replace(':', '').upper())
        self.assertEqual(self.central.peticiones, [])
        self.assertFalse(ReporteSonda.objects.exists())

    def test_con_la_autoridad_que_lo_firma(self):
        """Sin huella, con INVENTARIO_SONDA_CA: la cadena y el nombre (aquí, la IP) contra esa autoridad."""
        ca, ca_clave, ca_pem, _, _ = certificado('CA de pruebas del inventario', autoridad=True)
        _, _, pem, clave, _ = certificado('inventario.example.org', ip='127.0.0.1', emisor=(ca, ca_clave))
        (self.carpeta / 'ca.pem').write_bytes(ca_pem)
        (self.carpeta / 's.pem').write_bytes(pem)
        (self.carpeta / 's.key').write_bytes(clave)
        contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        contexto.load_cert_chain(self.carpeta / 's.pem', self.carpeta / 's.key')
        self.central.contexto = contexto
        salida, errores, fallo = self.sonda_('--comprobar', INVENTARIO_SONDA_HUELLA='',
                                             INVENTARIO_SONDA_CA=str(self.carpeta / 'ca.pem'))
        self.assertIsNone(fallo, errores)
        self.assertIn('Segmentos que lee: 10.20.0.0/23, 172.16.5.0/24, 192.168.1.0/24', salida)
        # con otra autoridad, no
        (self.carpeta / 'otra.pem').write_bytes(certificado('Otra CA', autoridad=True)[2])
        Sonda.objects.filter(pk=self.sonda.pk).update(ultima_configuracion=None)
        self.central.peticiones.clear()
        _, _, fallo = self.sonda_('--comprobar', INVENTARIO_SONDA_HUELLA='',
                                  INVENTARIO_SONDA_CA=str(self.carpeta / 'otra.pem'))
        self.assertIn('no se puede comprobar el certificado del central con la autoridad de INVENTARIO_SONDA_CA',
                      str(fallo))
        self.assertNotIn('perfil', str(fallo))
        self.assertEqual(self.central.peticiones, [])

    def test_comprobar(self):
        salida, errores, fallo = self.sonda_('--comprobar')
        self.assertIsNone(fallo, errores)
        self.assertIn('acepta el token de la sonda «Almacén»', salida)
        self.assertNotIn('no lleva la misma imagen', errores)
        self.assertEqual([r for _, r, _ in self.central.peticiones], ['/sondas/api/configuracion/'])
        self.assertFalse(ReporteSonda.objects.exists())

    def test_sin_token_que_valga(self):
        tokens.revoca(self.sonda)
        _, _, fallo = self.sonda_('--una-vez')
        self.assertIn('el central no acepta el token', str(fallo))
        self.assertFalse(ReporteSonda.objects.exists())
        _, _, fallo = self.sonda_('--una-vez', INVENTARIO_SONDA_TOKEN='no-es-un-token')
        self.assertIn('INVENTARIO_SONDA_TOKEN: no es un token de sonda', str(fallo))

    def test_avisa_si_no_lleva_la_imagen_del_central(self):
        """La del central (la de su .env) va en la configuración; la sonda la compara con la suya (aquí, en el mismo
        proceso, se cambia lo que dice la sonda de sí misma)."""
        with mock.patch.object(lectura, 'version', return_value='sha256:' + 'a' * 64):
            _, errores, fallo = self.sonda_('--comprobar')
        self.assertIsNone(fallo)
        self.assertIn('Esta sonda no lleva la misma imagen que el central', errores)


class ElBucle(TestCase):
    """manage.py sonda siempre en marcha: tras un fallo, vuelve a probar (cada vez más despacio); al pedirle que pare,
    para. Sin red ni central: vuelta() de mentira."""

    def test_sigue_tras_un_fallo_y_para(self):
        from .cliente import ErrorCentral, NoAutorizada
        vueltas, manejadores, esperas = [], {}, []
        resultados = [ErrorCentral('el central no responde'), NoAutorizada('el central no acepta el token'),
                      RuntimeError('arp-scan se ha caído'), 300]

        def vuelta(_, central):
            r = resultados[len(vueltas)]
            vueltas.append(r)
            if len(vueltas) == len(resultados):
                manejadores[orden_sonda.signal.SIGTERM]()
            if isinstance(r, Exception):
                raise r
            return r
        salida, errores = io.StringIO(), io.StringIO()
        entorno = {'INVENTARIO_SONDA_SERVIDOR': 'https://inventario.example.org', 'INVENTARIO_SONDA_TOKEN': tokens.nuevo(),
                   'INVENTARIO_SONDA_HUELLA': 'cd' * 32, 'INVENTARIO_SONDA_CA': ''}
        with override_settings(SONDA=True), mock.patch.dict('os.environ', entorno), \
                mock.patch.object(orden_sonda.Command, 'vuelta', vuelta), \
                mock.patch.object(orden_sonda.signal, 'signal', side_effect=lambda s, h: manejadores.__setitem__(s, h)), \
                mock.patch.object(orden_sonda.Command, '_espera', side_effect=lambda s, parar: esperas.append(s)):
            call_command('sonda', stdout=salida, stderr=errores)
        self.assertEqual(len(vueltas), 4)
        self.assertEqual([round(s) for s in esperas], [60, orden_sonda.ESPERA_SIN_TOKEN, 60, 300])
        self.assertIn('!! el central no responde. Se vuelve a probar en 60 s', errores.getvalue())
        self.assertIn('!! Ha fallado la lectura (RuntimeError: arp-scan se ha caído)', errores.getvalue())
        self.assertIn('Parando la sonda', salida.getvalue())

    def test_en_el_servidor_no(self):
        with self.assertRaisesMessage(CommandError, 'va con INVENTARIO_MODO=sonda'):
            call_command('sonda', '--una-vez')

    def test_sin_su_configuracion(self):
        with override_settings(SONDA=True), mock.patch.dict('os.environ', {'INVENTARIO_SONDA_SERVIDOR': '',
                                                                           'INVENTARIO_SONDA_TOKEN': ''}):
            with self.assertRaisesMessage(CommandError, 'falta INVENTARIO_SONDA_SERVIDOR, INVENTARIO_SONDA_TOKEN'):
                call_command('sonda', '--una-vez')
        for servidor in ('http://inventario.example.org', 'https://inventario.example.org/sondas/',
                         'https://usuario@inventario.example.org', 'inventario.example.org'):
            entorno = {'INVENTARIO_SONDA_SERVIDOR': servidor, 'INVENTARIO_SONDA_TOKEN': tokens.nuevo(),
                       'INVENTARIO_SONDA_HUELLA': 'cd' * 32}
            with self.subTest(servidor), override_settings(SONDA=True), mock.patch.dict('os.environ', entorno):
                with self.assertRaisesMessage(CommandError, 'INVENTARIO_SONDA_SERVIDOR'):
                    call_command('sonda', '--una-vez')
