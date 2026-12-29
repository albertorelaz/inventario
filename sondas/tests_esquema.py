"""
El informe de una sonda (sondas/esquema.py) y su token (sondas/tokens.py), sin base de datos: lo que no es del formato
se rechaza entero, sin descomprimir de más ni repetir lo recibido; lo que es del formato pero de fuera de sus
segmentos se quita y se cuenta; lo identificado en cada puerto (opcional), solo con los campos de
escaner/servicios.Identificado, de su tipo y con sus topes, limpio, y solo de los puertos abiertos que trae el informe.
"""
import base64
import copy
import gzip
import json
import zlib

from django.test import SimpleTestCase

from escaner import servicios, webs
from escaner.tests_servicios import con_pila_grande

from . import esquema, tokens
from .esquema import EsquemaNoValido

REDES = ['10.20.0.0/24', '10.20.5.0/24']


def lectura(**cambia):
    return {**esquema.de_lectura(webs.Lectura(esquema='https', codigo=200, url='https://10.20.0.10/',
                                              titulo='Intranet', huella='A' * 64)), **cambia}


def barrido(**cambia):
    datos = {
        'formato': 1, 'tipo': 'barrido', 'version': 'sha256:' + 'a' * 64, 'empezado': '2026-12-01T10:00:00+00:00',
        'acabado': '2026-12-01T10:00:05+00:00',
        'barrido': {
            'tarjetas': [{'interfaz': 'eth0', 'ip': '10.20.0.5', 'red': '10.20.0.0/24', 'mac': '020000000005'}],
            'segmentos': [
                {'red': '10.20.0.0/24', 'metodo': 'arp', 'error': '',
                 'vistos': [{'ip': '10.20.0.10', 'metodo': 'ARP',
                             'macs': [{'mac': '020000000010', 'fabricante': 'Dell Inc.'}]},
                            {'ip': '10.20.0.5', 'metodo': 'Servidor del escáner',
                             'macs': [{'mac': '020000000005', 'fabricante': ''}]}],
                 'complemento': [{'ip': '10.20.0.20', 'metodo': 'Puerto 22'}]},
                {'red': '10.20.5.0/24', 'metodo': 'ping', 'error': '',
                 'vistos': [{'ip': '10.20.5.1', 'metodo': 'Ping', 'macs': []}], 'complemento': []}]}}
    datos.update(cambia)
    return datos


def identificado(**cambia):
    return {**servicios.Identificado(servicio='ssh', producto='OpenSSH', version='9.6p1',
                                     detalle='SSH-2.0-OpenSSH_9.6p1').como_dict(), **cambia}


def puertos(**cambia):
    datos = {
        'formato': 1, 'tipo': 'puertos', 'version': 'sin imagen', 'empezado': '2026-12-01T10:00:00Z',
        'acabado': '2026-12-01T10:01:00Z',
        'puertos': {
            'lista': [22, 80, 443],
            'ips': [{'ip': '10.20.0.10', 'abiertos': [443, 22], 'nombre_dns': 'srv.example.org'}],
            'certificados': [{'ip': '10.20.0.10', 'puerto': 443, 'nombre': '',
                              'der': base64.b64encode(b'\x30\x03\x02\x01\x01').decode()},
                             {'ip': '10.20.0.10', 'puerto': 443, 'nombre': 'intranet.example.org', 'der': None}],
            'webs': [{'ip': '10.20.0.10', 'puerto': 443, 'nombre': '', 'lectura': lectura()}]}}
    datos.update(cambia)
    return datos


class ElCuerpo(SimpleTestCase):
    def test_solo_gzip_y_con_topes(self):
        texto = json.dumps(barrido()).encode()
        self.assertEqual(esquema.descomprime(gzip.compress(texto)), texto)
        for malo in (texto, zlib.compress(texto), b'', gzip.compress(texto)[:-5], gzip.compress(texto) + b'x'):
            with self.subTest(malo=malo[:10]):
                with self.assertRaises(EsquemaNoValido):
                    esquema.descomprime(malo)
        # una bomba: 16 MiB de ceros caben en unos KB; no se descomprime más de lo que cabe
        bomba = gzip.compress(b'0' * (esquema.MAXIMO_JSON + 10))
        self.assertLess(len(bomba), esquema.MAXIMO_COMPRIMIDO)
        with self.assertRaisesMessage(EsquemaNoValido, 'sin comprimir, pasa del tamaño máximo'):
            esquema.descomprime(bomba)
        with self.assertRaisesMessage(EsquemaNoValido, 'pasa del tamaño máximo'):
            esquema.descomprime(b'\x1f\x8b' + b'0' * esquema.MAXIMO_COMPRIMIDO)

    def test_el_json(self):
        self.assertEqual(esquema.lee_json(b'{"a": [1, 2]}'), {'a': [1, 2]})
        for malo, que in ((b'{"a": 1, "a": 2}', 'repite una clave'), (b'{"a": NaN}', 'NaN'),
                          (b'{"a": Infinity}', 'NaN'), (b'[' * 100_000 + b']' * 100_000, 'anida de más'),
                          (b'\xff\xfe', 'UTF-8'), (b'{"a": ', 'no es JSON')):
            with self.subTest(que=que):
                with self.assertRaisesMessage(EsquemaNoValido, que):
                    esquema.lee_json(malo)
        # también donde json.loads lo leería entero (con mucha pila no da RecursionError)
        with self.assertRaisesMessage(EsquemaNoValido, 'anida de más'):
            con_pila_grande(lambda: esquema.lee_json(b'[' * 100_000 + b']' * 100_000))
        self.assertEqual(esquema.lee_json(b'{"a": "[[[[{{{{"}'), {'a': '[[[[{{{{'})

    def test_comprime_siempre_igual(self):
        self.assertEqual(esquema.comprime(barrido()), esquema.comprime(barrido()))
        self.assertEqual(esquema.lee_json(esquema.descomprime(esquema.comprime(barrido()))), barrido())


class ElFormato(SimpleTestCase):
    def test_un_barrido_bueno_tal_cual(self):
        limpio, descartados = esquema.comprueba(barrido(), REDES)
        self.assertEqual((limpio, descartados), (barrido(), 0))

    def test_unos_puertos_buenos(self):
        limpio, descartados = esquema.comprueba(puertos(), REDES)
        self.assertEqual(descartados, 0)
        self.assertEqual(limpio['puertos']['ips'][0]['abiertos'], [22, 443])
        self.assertEqual(limpio['puertos']['webs'][0]['lectura'], lectura())
        self.assertNotIn('identificaciones', limpio['puertos'])

    def test_lo_de_fuera_se_quita_y_se_cuenta(self):
        datos = barrido()
        segmentos = datos['barrido']['segmentos']
        segmentos[0]['vistos'].append({'ip': '10.20.9.9', 'metodo': 'ARP', 'macs': []})        # fuera de su red
        segmentos[0]['complemento'].append({'ip': '10.20.0.10', 'metodo': 'Ping'})              # repetida
        segmentos.append({'red': '10.20.7.0/24', 'metodo': 'arp', 'error': '',                   # otro segmento
                          'vistos': [{'ip': '10.20.7.1', 'metodo': 'ARP', 'macs': []}],
                          'complemento': [{'ip': '10.20.7.2', 'metodo': 'Ping'}]})
        limpio, descartados = esquema.comprueba(datos, REDES)
        self.assertEqual(descartados, 1 + 1 + 3)
        self.assertEqual(limpio, barrido())
        # en los puertos: las IPs, los certificados y las webs de fuera
        datos = puertos()
        p = datos['puertos']
        p['ips'].append({'ip': '10.30.0.1', 'abiertos': [22], 'nombre_dns': ''})
        p['certificados'].append({'ip': '10.30.0.1', 'puerto': 443, 'nombre': '', 'der': None})
        p['webs'].append({'ip': '10.30.0.1', 'puerto': 80, 'nombre': '', 'lectura': lectura()})
        p['identificaciones'] = [{'ip': '10.30.0.1', 'puerto': 22, 'datos': identificado()}]
        limpio, descartados = esquema.comprueba(datos, REDES)
        self.assertEqual(descartados, 4)
        esperado = puertos()['puertos']
        esperado['ips'][0]['abiertos'] = [22, 443]          # ordenados
        self.assertEqual(limpio['puertos'], {**esperado, 'identificaciones': []})
        # sin segmentos, nada es suyo
        self.assertEqual(esquema.comprueba(barrido(), [])[0]['barrido']['segmentos'], [])

    def test_un_segmento_con_error_no_dice_lo_que_ha_visto(self):
        datos = barrido()
        datos['barrido']['segmentos'][0]['error'] = 'arp-scan: no se puede abrir eth0'
        limpio, _ = esquema.comprueba(datos, REDES)
        s = limpio['barrido']['segmentos'][0]
        self.assertEqual((s['error'], s['vistos'], s['complemento']), ('arp-scan: no se puede abrir eth0', [], []))

    def test_lo_que_no_es_del_formato_rechaza_el_informe(self):
        def con(cambio, base=barrido):
            datos = base()
            cambio(datos)
            return datos

        def seg(d):
            return d['barrido']['segmentos'][0]

        malos = {
            'no es un objeto': [1, 2],
            'otro formato': con(lambda d: d.update(formato=2)),
            'formato de texto': con(lambda d: d.update(formato='1')),
            'formato verdadero': con(lambda d: d.update(formato=True)),
            'otro tipo': con(lambda d: d.update(tipo='otro')),
            'sin lo de su tipo': con(lambda d: d.pop('barrido')),
            'con lo de otro tipo': con(lambda d: d.update(puertos={})),
            'una clave de más': con(lambda d: d.update(mas=1)),
            'sin versión': con(lambda d: d.pop('version')),
            'una fecha que no es': con(lambda d: d.update(empezado='ayer')),
            'una IP que no es': con(lambda d: seg(d)['vistos'][0].update(ip='10.20.0.300')),
            'una IP con cifras raras': con(lambda d: seg(d)['vistos'][0].update(ip='10.20.0.١')),
            'una IPv6': con(lambda d: seg(d)['vistos'][0].update(ip='2001:db8::1')),
            'una red que no es': con(lambda d: seg(d).update(red='10.20.0.1/24')),
            'un método que no es': con(lambda d: seg(d)['vistos'][0].update(metodo='Magia')),
            'una MAC que no es': con(lambda d: seg(d)['vistos'][0]['macs'][0].update(mac='02:00:00:00:00:10')),
            'demasiadas MACs': con(lambda d: seg(d)['vistos'][0].update(
                macs=[{'mac': '020000000010', 'fabricante': ''}] * (esquema.MACS + 1))),
            'una tarjeta fuera de su red': con(lambda d: d['barrido']['tarjetas'][0].update(ip='10.20.9.5')),
            'una interfaz rara': con(lambda d: d['barrido']['tarjetas'][0].update(interfaz='eth0; rm -rf /')),
            'un texto que no es': con(lambda d: seg(d).update(error=5)),
            'un texto enorme': con(lambda d: seg(d).update(error='x' * 10_000)),
            'un puerto de más': con(lambda d: d['puertos']['ips'][0].update(abiertos=[70_000]), puertos),
            'un puerto que es verdadero': con(lambda d: d['puertos']['ips'][0].update(abiertos=[True]), puertos),
            'un puerto con decimales': con(lambda d: d['puertos'].update(lista=[22.0]), puertos),
            'un certificado que no es base64': con(lambda d: d['puertos']['certificados'][0].update(der='***'),
                                                   puertos),
            'un certificado enorme': con(lambda d: d['puertos']['certificados'][0].update(
                der=base64.b64encode(b'0' * (esquema.DER + 1)).decode()), puertos),
            'un nombre que no vale': con(lambda d: d['puertos']['certificados'][0].update(
                nombre='intranet.example.org/../x'), puertos),
            'una lectura con claves de más': con(lambda d: d['puertos']['webs'][0]['lectura'].update(mas=1),
                                                 puertos),
            'una huella que no vale': con(lambda d: d['puertos']['webs'][0]['lectura'].update(huella='abc'),
                                          puertos),
            'un código que no es': con(lambda d: d['puertos']['webs'][0]['lectura'].update(codigo='200'), puertos),
            'unas pistas que no valen': con(lambda d: d['puertos']['webs'][0]['lectura'].update(pistas=['<x>']),
                                            puertos),
            'demasiadas pistas': con(lambda d: d['puertos']['webs'][0]['lectura'].update(
                pistas=[f'p{i}' for i in range(100)]), puertos),
            'una gestión remota con claves de más': con(lambda d: d['puertos']['webs'][0]['lectura'].update(
                gestion={'num_serie': 'ABC1234', 'clave': 'x'}), puertos),
            'una gestión remota con una fuente que no es': con(lambda d: d['puertos']['webs'][0]['lectura'].update(
                gestion={'num_serie': 'ABC1234', 'fuentes': {'num_serie': 'inventada'}}), puertos),
            'una gestión remota enorme': con(lambda d: d['puertos']['webs'][0]['lectura'].update(
                gestion={'modelo': 'x' * 10_000}), puertos),
        }
        for que, datos in malos.items():
            with self.subTest(que):
                with self.assertRaises(EsquemaNoValido) as e:
                    esquema.comprueba(datos, REDES)
                self.assertLess(len(str(e.exception)), 120)
                self.assertNotIn('rm -rf', str(e.exception))

    def test_los_textos_se_limpian(self):
        datos = barrido()
        datos['barrido']['segmentos'][0]['vistos'][0]['macs'][0]['fabricante'] = 'Dell\x00 Inc.\x1b[31m'
        limpio, _ = esquema.comprueba(datos, REDES)
        fabricante = limpio['barrido']['segmentos'][0]['vistos'][0]['macs'][0]['fabricante']
        self.assertFalse([c for c in fabricante if ord(c) < 32])

    def test_las_identificaciones(self):
        """Opcionales: lo identificado en cada puerto (servicios.Identificado.como_dict), con sus campos y nada más, de
        su tipo y con sus topes; se limpia otra vez. Lo que no es así rechaza el informe."""
        datos = puertos()
        tls = identificado(servicio='https', producto='nginx', tls=True, http=True, huella='ab' * 32)
        datos['puertos']['identificaciones'] = [{'ip': '10.20.0.10', 'puerto': 22, 'datos': identificado()},
                                                {'ip': '10.20.0.10', 'puerto': 443, 'datos': tls}]
        limpio, descartados = esquema.comprueba(datos, REDES)
        self.assertEqual(descartados, 0)
        self.assertEqual(limpio['puertos']['identificaciones'],
                         [{'ip': '10.20.0.10', 'puerto': 22, 'datos': identificado()},
                          {'ip': '10.20.0.10', 'puerto': 443, 'datos': {**tls, 'huella': 'AB' * 32}}])
        # los textos, limpios otra vez (sin control, bidi ni invisibles) y recortados; el servicio, una palabra
        sucio = identificado(producto='Open\x00SSH\u202e\u200b', detalle='línea 1\r\nlínea 2\x1b[31m',
                             servicio='SSH Server', version='9.6p1 (Debian)')
        datos['puertos']['identificaciones'] = [{'ip': '10.20.0.10', 'puerto': 22, 'datos': sucio}]
        d = esquema.comprueba(datos, REDES)[0]['puertos']['identificaciones'][0]['datos']
        self.assertFalse([c for v in d.values() if isinstance(v, str) for c in v
                          if ord(c) < 32 or c in '\u202e\u200b'])
        self.assertEqual(d['producto'], 'Open SSH')
        self.assertEqual(d['servicio'], servicios.Identificado.de_dict(sucio).servicio)
        malos = {
            'no es un objeto': ['OpenSSH'],
            'le falta un campo': {k: v for k, v in identificado().items() if k != 'riesgo'},
            'un campo de más': identificado(cpe='cpe:/a:openbsd:openssh'),
            'un texto que es un número': identificado(producto=5),
            'un sí o no que es un texto': identificado(tls='true'),
            'un sí o no que es un número': identificado(http=1),
            'un riesgo que no existe': identificado(riesgo='inventado'),
            'una huella que no es SHA-256': identificado(huella='abc'),
            'un detalle enorme': identificado(detalle='x' * (servicios.LARGO_DETALLE * 4 + 1)),
            # cada texto en su tope, pero entre todos más de IDENTIFICACION bytes
            'demasiado grande': identificado(**{k: '\U0001F600' * (n * 4)
                                                for k, n in esquema.TEXTOS_IDENTIFICACION.items()}),
        }
        for que, malo in malos.items():
            with self.subTest(que):
                otro = copy.deepcopy(datos)
                otro['puertos']['identificaciones'][0]['datos'] = malo
                with self.assertRaises(EsquemaNoValido) as e:
                    esquema.comprueba(otro, REDES)
                self.assertLess(len(str(e.exception)), 120)
        with self.subTest('la más grande que puede mandar una sonda, sí'):
            grande = servicios.Identificado(**{k: '\U0001F600' * (n + 10) for k, n in
                                               esquema.TEXTOS_IDENTIFICACION.items()}, huella='A' * 64).limpio()
            otro = copy.deepcopy(datos)
            otro['puertos']['identificaciones'][0]['datos'] = grande.como_dict()
            esquema.comprueba(otro, REDES)
        with self.subTest('demasiadas'):
            otro = copy.deepcopy(datos)
            otro['puertos']['identificaciones'] = [{'ip': '10.20.0.10', 'puerto': 22, 'datos': identificado()}] * (
                esquema.LECTURAS + 1)
            with self.assertRaises(EsquemaNoValido):
                esquema.comprueba(otro, REDES)

    def test_solo_de_los_puertos_abiertos_del_informe(self):
        """De una IP de fuera, de un puerto que el informe no trae abierto en esa IP (o abierto, pero que no se ha
        mirado), o repetida: se quita y se cuenta. Los que ya se le conocían (conocidos) también se han mirado."""
        datos = puertos()
        p = datos['puertos']
        p['ips'].append({'ip': '10.20.5.7', 'abiertos': [8009, 9999], 'nombre_dns': '', 'conocidos': [8009]})
        uno = {'ip': '10.20.0.10', 'puerto': 22, 'datos': identificado()}
        p['identificaciones'] = [
            uno,
            {**uno, 'datos': identificado(producto='otro')},           # repetida
            {**uno, 'puerto': 80},                                      # de la lista, pero no está abierto
            {**uno, 'ip': '10.20.0.11'},                                # una IP que no trae el informe
            {**uno, 'ip': '10.30.0.1'},                                 # de fuera de sus segmentos
            {**uno, 'ip': '10.20.5.7', 'puerto': 8009},                 # uno que se le conocía: vale
            {**uno, 'ip': '10.20.5.7', 'puerto': 9999},                 # abierto, pero no se ha mirado
        ]
        limpio, descartados = esquema.comprueba(datos, REDES)
        self.assertEqual(descartados, 5)
        self.assertEqual([(i['ip'], i['puerto']) for i in limpio['puertos']['identificaciones']],
                         [('10.20.0.10', 22), ('10.20.5.7', 8009)])
        self.assertEqual(limpio['puertos']['identificaciones'][0]['datos'], identificado())
        self.assertEqual(limpio['puertos']['ips'][1]['conocidos'], [8009])
        self.assertNotIn('conocidos', limpio['puertos']['ips'][0])
        # unos conocidos que no son puertos rechazan el informe
        for malo in ([0], [70_000], ['22'], [True], 22):
            with self.subTest(conocidos=malo):
                otro = copy.deepcopy(datos)
                otro['puertos']['ips'][1]['conocidos'] = malo
                with self.assertRaises(EsquemaNoValido):
                    esquema.comprueba(otro, REDES)

    def test_la_lectura_de_ida_y_vuelta(self):
        original = webs.Lectura(esquema='https', codigo=301, url='https://10.20.0.10:8443/', titulo='Panel',
                                servidor='nginx', tipo='text/html', redirige_a='https://intranet.example.org/',
                                huella='B' * 64, error='', nombres_certificado=('intranet.example.org',),
                                en_su_puerto='https', fallo_tls=False)
        d = esquema.de_lectura(original)
        self.assertEqual(esquema.lectura_de(esquema._lectura(json.loads(json.dumps(d)), 'web')), original)

    def test_lo_de_que_es_de_ida_y_vuelta(self):
        """Lo que dice qué es (escaner/huellas_web.py) viaja limpio; el informe de una sonda sin ello también vale."""
        gestion = {'num_serie': 'ABC1234', 'fabricante': 'Dell', 'fuentes': {'num_serie': 'redfish'}}
        original = webs.Lectura(esquema='https', codigo=200, url='https://10.20.0.10/', titulo='iDRAC9',
                                sujeto='CN=idrac-ABC1234', emisor='CN=idrac-ABC1234', pistas=('idrac',),
                                cifrado_debil='TLSv1 · ECDHE-RSA-AES256-SHA', gestion=gestion)
        vuelta = esquema.lectura_de(esquema._lectura(json.loads(json.dumps(esquema.de_lectura(original))), 'web'))
        self.assertEqual((vuelta.sujeto, vuelta.emisor, vuelta.pistas, vuelta.cifrado_debil, vuelta.gestion),
                         ('CN=idrac-ABC1234', 'CN=idrac-ABC1234', ('idrac',), 'TLSv1 · ECDHE-RSA-AES256-SHA', gestion))
        de_antes = {k: v for k, v in esquema.de_lectura(original).items() if k not in esquema.LECTURA_OPCIONALES}
        vuelta = esquema.lectura_de(esquema._lectura(de_antes, 'web'))
        self.assertEqual((vuelta.titulo, vuelta.pistas, vuelta.gestion, vuelta.cifrado_debil), ('iDRAC9', (), {}, ''))


class ElToken(SimpleTestCase):
    def test_forma(self):
        t = tokens.nuevo()
        self.assertTrue(tokens.es_uno(t))
        self.assertTrue(t.startswith('sonda-'))
        self.assertEqual(len(t), len('sonda-') + 43)
        self.assertNotEqual(t, tokens.nuevo())
        self.assertEqual(len(tokens.huella(t)), 64)
        for malo in ('', None, 5, t + 'x', t[:-1], 'Sonda-' + t[6:], t.replace(t[10], '%'), f' {t}',
                     'sonda-' + '١' * 43):
            with self.subTest(malo=malo):
                self.assertFalse(tokens.es_uno(malo))

    def test_sin_cabecera_o_mal_puesta(self):
        for cabecera in (None, '', 'Bearer', 'Basic dXNlcjpjbGF2ZQ==', f'bearer {tokens.nuevo()}', 'Bearer x'):
            with self.subTest(cabecera=cabecera):
                self.assertIsNone(tokens.quien(cabecera))
