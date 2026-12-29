"""
La API de las sondas (sondas/api.py): sin token, con uno que no vale o con el de una sonda revocada, 401 y nada más (las
tres igual); cada sonda lee solo su configuración (sus segmentos) y manda solo lo de sus segmentos (lo demás se quita y
se cuenta); topes de peticiones, de tamaño y de informes por apuntar; lo que no es del formato se rechaza y se cuenta.
"""
import gzip
import json
import logging
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from nucleo.pruebas import inet, red
from red.models import DireccionIP, Segmento

from . import api, esquema, tokens
from .models import EstadoInforme, ReporteSonda, SegmentoDeSonda, Sonda, TokenSonda
from .tests_esquema import barrido

CONFIGURACION = reverse('sondas:api_configuracion')
INFORME = reverse('sondas:api_informe')


def con_token(token):
    return {'HTTP_AUTHORIZATION': f'Bearer {token}', 'HTTP_X_INVENTARIO_VERSION': 'sha256:' + 'c' * 64}


@override_settings(SECURE_SSL_REDIRECT=False)
class ConSondas(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.seg = Segmento.objects.create(red=red('10.20.0.0/24'), escanear=True)
        cls.seg5 = Segmento.objects.create(red=red('10.20.5.0/24'), escanear=True)
        cls.otro = Segmento.objects.create(red=red('10.20.7.0/24'), escanear=True)
        cls.central = Segmento.objects.create(red=red('10.20.9.0/24'), escanear=True)
        cls.sonda = Sonda.objects.create(nombre='Almacén')
        SegmentoDeSonda.objects.create(sonda=cls.sonda, segmento=cls.seg)
        SegmentoDeSonda.objects.create(sonda=cls.sonda, segmento=cls.seg5)
        cls.vecina = Sonda.objects.create(nombre='Taller')
        SegmentoDeSonda.objects.create(sonda=cls.vecina, segmento=cls.otro)
        DireccionIP.objects.create(direccion=inet('10.20.0.10/24'), estado='asignada')
        DireccionIP.objects.create(direccion=inet('10.20.7.10/24'), estado='asignada')
        DireccionIP.objects.create(direccion=inet('10.20.9.10/24'), estado='asignada')

    def setUp(self):
        self.token = tokens.pon(self.sonda)
        self.token_vecina = tokens.pon(self.vecina)
        # los 4xx que apunta Django (aquí se buscan): sin llenar la salida de las pruebas
        self.enterContext(mock.patch.object(logging.getLogger('django.request'), 'disabled', True))

    def pide_configuracion(self, token=None, **extra):
        return self.client.get(CONFIGURACION, **(con_token(token or self.token) if token is not False else {}),
                               **extra)

    def manda(self, datos=None, token=None, cuerpo=None, **extra):
        if cuerpo is None:
            cuerpo = esquema.comprime(barrido() if datos is None else datos)
        tipo = extra.pop('content_type', 'application/json')
        cabeceras = {'HTTP_CONTENT_ENCODING': 'gzip', **(con_token(token or self.token) if token is not False else {}),
                     **extra}
        return self.client.generic('POST', INFORME, cuerpo, content_type=tipo, **cabeceras)

    def config(self, r):
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r['Content-Encoding'], r['Cache-Control']), ('gzip', 'no-store'))
        return json.loads(gzip.decompress(r.content))


class QuienPuedeEntrar(ConSondas):
    def test_sin_token_o_con_uno_que_no_vale_401_y_nada_mas(self):
        revocada = Sonda.objects.create(nombre='Vieja')
        token_revocada = tokens.pon(revocada)
        tokens.revoca(revocada)
        respuestas = []
        for cabeceras in ({}, {'HTTP_AUTHORIZATION': 'Bearer'}, {'HTTP_AUTHORIZATION': f'Basic {self.token}'},
                          {'HTTP_AUTHORIZATION': f'Bearer {tokens.nuevo()}'},       # con la forma, pero de nadie
                          {'HTTP_AUTHORIZATION': f'Bearer {self.token[:-1]}x'},
                          {'HTTP_AUTHORIZATION': f'Bearer {token_revocada}'}):
            for r in (self.client.get(CONFIGURACION, **cabeceras),
                      self.client.generic('POST', INFORME, esquema.comprime(barrido()), content_type='application/json',
                                          HTTP_CONTENT_ENCODING='gzip', **cabeceras)):
                with self.subTest(cabeceras=cabeceras, metodo=r.request['REQUEST_METHOD']):
                    self.assertEqual(r.status_code, 401)
                    respuestas.append((r.content, r['WWW-Authenticate'], r['Cache-Control'],
                                       r.get('Content-Type'), r.get('Content-Length')))
        self.assertEqual(len(set(respuestas)), 1, 'todas iguales: no dicen si el token existe o está revocado')
        self.assertEqual(respuestas[0][0], b'')
        self.assertFalse(ReporteSonda.objects.exists())
        revocada.refresh_from_db()
        self.assertIsNone(revocada.ultima_conexion)

    def test_la_sesion_no_sirve(self):
        """Con una sesión de la administración y sin token, tampoco: la API solo mira el token."""
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_superuser('admin', '', None))
        self.assertEqual(self.client.get(CONFIGURACION).status_code, 401)
        self.assertEqual(self.client.generic('POST', INFORME, esquema.comprime(barrido()),
                                             content_type='application/json', HTTP_CONTENT_ENCODING='gzip').status_code,
                         401)

    def test_otro_token_y_el_de_antes_ya_no_vale(self):
        antes = self.token
        nuevo = tokens.pon(self.sonda)
        self.assertEqual(self.pide_configuracion(antes).status_code, 401)
        self.assertEqual(self.pide_configuracion(nuevo).status_code, 200)
        # en la base, solo la huella
        self.assertEqual(TokenSonda.objects.get(sonda=self.sonda).huella, tokens.huella(nuevo))
        self.assertFalse(TokenSonda.objects.filter(huella__contains=nuevo[6:20]).exists())

    def test_solo_get_y_solo_post(self):
        self.assertEqual(self.client.post(CONFIGURACION, **con_token(self.token)).status_code, 405)
        self.assertEqual(self.client.get(INFORME, **con_token(self.token)).status_code, 405)


class SuConfiguracion(ConSondas):
    def test_solo_sus_segmentos_y_sus_ips(self):
        with mock.patch.dict('os.environ', {'INVENTARIO_IMAGEN': 'ghcr.io/ejemplo/inventario@sha256:' + 'd' * 64,
                                            'INVENTARIO_IMAGEN_ID': 'sha256:' + 'e' * 64}):
            datos = self.config(self.pide_configuracion(REMOTE_ADDR='192.0.2.50'))
        self.assertEqual(datos['formato'], 1)
        self.assertEqual(datos['sonda'], 'Almacén')
        self.assertEqual([s['red'] for s in datos['segmentos']], ['10.20.0.0/24', '10.20.5.0/24'])
        self.assertEqual([x['ip'] for x in datos['ips']], ['10.20.0.10'])
        self.assertEqual(datos['segmentos'][0]['registradas'], ['10.20.0.10'])
        self.assertEqual(datos['imagen'], {'nombre': 'ghcr.io/ejemplo/inventario@sha256:' + 'd' * 64,
                                           'id': 'sha256:' + 'e' * 64})
        self.assertEqual(datos['barrido']['cada'], 300)
        self.assertTrue(datos['puertos']['toca'])
        texto = json.dumps(datos)
        for ajeno in ('10.20.7', '10.20.9', 'Taller'):
            self.assertNotIn(ajeno, texto)
        # lo último que se sabe de ella
        self.sonda.refresh_from_db()
        self.assertEqual((self.sonda.ultima_ip, self.sonda.version), ('192.0.2.50', 'sha256:' + 'c' * 64))
        self.assertIsNotNone(self.sonda.ultima_conexion)
        # la vecina, solo lo suyo
        vecina = self.config(self.pide_configuracion(self.token_vecina))
        self.assertEqual([s['red'] for s in vecina['segmentos']], ['10.20.7.0/24'])

    def test_una_cada_20_segundos(self):
        self.config(self.pide_configuracion())
        r = self.pide_configuracion()
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r['Retry-After'], '20')
        Sonda.objects.filter(pk=self.sonda.pk).update(ultima_configuracion=timezone.now() - timedelta(seconds=21))
        self.config(self.pide_configuracion())

    def test_sin_escanear_o_sin_asignar_no_va(self):
        Segmento.objects.filter(pk=self.seg5.pk).update(escanear=False)
        SegmentoDeSonda.objects.filter(segmento=self.seg).delete()
        self.assertEqual(self.config(self.pide_configuracion())['segmentos'], [])


class SusInformes(ConSondas):
    def test_se_guarda_sin_lo_de_fuera(self):
        datos = barrido()
        datos['barrido']['segmentos'].append({'red': '10.20.7.0/24', 'metodo': 'arp', 'error': '',
                                              'vistos': [{'ip': '10.20.7.10', 'metodo': 'ARP', 'macs': []}],
                                              'complemento': []})
        datos['barrido']['segmentos'][0]['vistos'].append({'ip': '10.20.9.10', 'metodo': 'ARP', 'macs': []})
        with self.assertLogs('sondas', 'WARNING') as registro:
            r = self.manda(datos, REMOTE_ADDR='192.0.2.50')
        self.assertEqual(registro.output, ['WARNING:sondas:Sonda Almacén: 3 datos de fuera de sus segmentos, '
                                           'descartados'])
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(r.json()['descartados'], 3)
        informe = ReporteSonda.objects.get()
        self.assertEqual((informe.sonda, informe.tipo, informe.estado, informe.descartados),
                         (self.sonda, 'barrido', EstadoInforme.PENDIENTE, 3))
        guardado = esquema.lee_json(esquema.descomprime(bytes(informe.contenido)))
        self.assertEqual(guardado, barrido())
        self.assertNotIn(b'10.20.7', esquema.descomprime(bytes(informe.contenido)))
        self.sonda.refresh_from_db()
        self.assertEqual(self.sonda.ultimo_informe, informe.recibido)
        self.assertEqual(self.sonda.ultima_ip, '192.0.2.50')
        self.assertEqual(self.sonda.rechazados, 0)

    def test_lo_que_no_es_del_formato_se_rechaza_y_se_cuenta(self):
        malos = [
            ('basura', {'cuerpo': b'\x00\xff' * 50}, 400),
            ('JSON sin comprimir', {'cuerpo': json.dumps(barrido()).encode()}, 400),
            ('JSON roto', {'cuerpo': gzip.compress(b'{"formato": 1,')}, 400),
            ('otro formato', {'datos': {**barrido(), 'formato': 9}}, 400),
            ('claves repetidas', {'cuerpo': gzip.compress(b'{"formato": 1, "formato": 1}')}, 400),
            ('sin gzip', {'HTTP_CONTENT_ENCODING': 'identity'}, 415),
            ('otro tipo', {'content_type': 'text/plain'}, 415),
        ]
        for n, (que, como, codigo) in enumerate(malos, 1):
            with self.subTest(que), self.assertLogs('sondas', 'WARNING') as registro:
                r = self.manda(**como)
                self.assertEqual(r.status_code, codigo, r.content)
                self.assertIn('Sonda Almacén: informe rechazado', registro.output[0])
                self.assertEqual(r['Cache-Control'], 'no-store')
                self.assertLess(len(r.content), 200)
                self.sonda.refresh_from_db()
                self.assertEqual(self.sonda.rechazados, n)
                self.assertTrue(self.sonda.ultimo_rechazo)
        self.assertFalse(ReporteSonda.objects.exists())

    def test_tamano(self):
        with self.assertLogs('sondas', 'WARNING'):
            # más del tope (comprimido): 413, sin leerlo
            r = self.manda(cuerpo=b'\x1f\x8b' + b'0' * (esquema.MAXIMO_COMPRIMIDO + 1))
            self.assertEqual(r.status_code, 413)
            # una bomba de descompresión: 400, sin descomprimir más de lo que cabe
            r = self.manda(cuerpo=gzip.compress(b' ' * (esquema.MAXIMO_JSON + 1)))
            self.assertEqual(r.status_code, 400)
            self.assertIn('sin comprimir', r.json()['error'])
            # sin decir cuánto ocupa
            r = self.manda(CONTENT_LENGTH='')
            self.assertEqual(r.status_code, 411)
        self.assertFalse(ReporteSonda.objects.exists())

    def test_tope_de_informes_por_sonda(self):
        for _ in range(api.POR_VENTANA):
            self.assertEqual(self.manda().status_code, 202)
        r = self.manda()
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r['Retry-After'], '600')
        # la vecina, aparte (lo que manda no es de sus segmentos: se cuenta)
        with self.assertLogs('sondas', 'WARNING'):
            self.assertEqual(self.manda(token=self.token_vecina).status_code, 202)
        # pasado el rato, otra vez
        ReporteSonda.objects.update(recibido=timezone.now() - api.VENTANA - timedelta(seconds=1))
        self.assertEqual(self.manda().status_code, 202)

    def test_tope_de_informes_por_apuntar(self):
        """Si el descubrimiento no los apunta (parado), no se acumulan: 503 hasta que los apunte."""
        hace = timezone.now() - api.VENTANA - timedelta(minutes=1)
        ReporteSonda.objects.bulk_create([ReporteSonda(sonda=self.vecina, recibido=hace, tipo='barrido',
                                                       contenido=b'', tamano=0) for _ in range(api.POR_APUNTAR)])
        r = self.manda()
        self.assertEqual(r.status_code, 503)
        ReporteSonda.objects.update(estado=EstadoInforme.APLICADO)
        self.assertEqual(self.manda().status_code, 202)

    def test_cada_una_solo_lo_suyo(self):
        """La vecina manda lo de los segmentos de la otra: no se guarda nada de ellos."""
        with self.assertLogs('sondas', 'WARNING'):
            r = self.manda(token=self.token_vecina)
        self.assertEqual(r.status_code, 202)
        self.assertEqual(r.json()['descartados'], 1 + 3 + 1 + 1)       # dos segmentos con lo suyo
        informe = ReporteSonda.objects.get()
        self.assertEqual(informe.sonda, self.vecina)
        self.assertEqual(esquema.lee_json(esquema.descomprime(bytes(informe.contenido)))['barrido']['segmentos'], [])
