"""
Pruebas de los nombres con los que se pide cada web y su certificado (escaner/nombres.py), sin red:
- valido: lo que vale (en minúsculas, sin el punto del final, el de otras letras en «xn--») y lo que no (muy largo, con
  caracteres de control o invisibles, los de cambiar el sentido de la escritura, espacios, lo que parece una IP, partes
  vacías, «_», «localhost», «xn--» mal escrito); los de un certificado, solo completos y en ASCII;
- los comodines: solo «*.» delante de un nombre completo, y cubren una sola parte;
- los nombres de un certificado (CN y SAN DNS, sin las IPs ni los correos);
- los de un puerto (para): en su orden, sin repetir, el comodín solo por nombres conocidos, el tope (los que ya tienen
  su fila, siempre) y lo que no vale, contado;
- los del inventario de una IP (Conocidos): su nombre DNS, el de su máquina si es un nombre DNS, los de las URLs de sus
  aplicaciones y los de las que van a uno de esos nombres (también con el nombre corto);
- a_la_vez: todas, en su orden, y nunca más de POR_IP a la vez a una misma IP.
"""
import ipaddress
import threading
import time
from unittest import mock

from cryptography import x509
from django.test import SimpleTestCase, TestCase

from aplicaciones.models import Aplicacion, Despliegue
from maquinas.models import Maquina
from nucleo.pruebas import inet
from red.models import DireccionIP

from . import nombres
from .tests import equipo
from .tests_certificados import clave, firma, nombre


class Valido(SimpleTestCase):
    def test_los_que_valen(self):
        for texto, limpio in (
                ('intranet.example.org', 'intranet.example.org'),
                ('Intranet.Example.ORG', 'intranet.example.org'),           # en minúsculas
                ('  wiki.example.org.  ', 'wiki.example.org'),              # sin el punto del final ni espacios
                ('srv-web-01.example.com', 'srv-web-01.example.com'),
                ('1a.example.org', '1a.example.org'),                       # una parte puede empezar por una cifra
                ('a' * 63 + '.example.org', 'a' * 63 + '.example.org'),     # 63 por parte
                ('.'.join(['a' * 63] * 3) + '.' + 'b' * 61, '.'.join(['a' * 63] * 3) + '.' + 'b' * 61),   # 253
                ('xn--bcher-kva.example.org', 'xn--bcher-kva.example.org'),
                ('intranet', 'intranet')):                                  # del inventario, puede ser corto
            with self.subTest(texto):
                self.assertEqual(nombres.valido(texto), limpio)

    def test_los_de_otras_letras(self):
        """Del inventario, como lo pide un navegador (en «xn--»); de un certificado, solo si ya viene así."""
        self.assertEqual(nombres.valido('Bücher.example.org'), 'xn--bcher-kva.example.org')
        self.assertEqual(nombres.valido('Bücher.example.org', de_certificado=True), '')
        self.assertEqual(nombres.valido('xn--bcher-kva.example.org', de_certificado=True), 'xn--bcher-kva.example.org')
        # las letras de ancho completo son las de siempre (como en un navegador)
        self.assertEqual(nombres.valido('ｗｉｋｉ.example.org'), 'wiki.example.org')

    def test_los_que_no(self):
        for texto in (
                '', ' ', '.', '..', 'a..b.example.org', '.example.org', 'wiki.example.org..',
                'a' * 64 + '.example.org',                                  # una parte de más de 63
                '.'.join(['a' * 63] * 4),                                   # más de 253
                'x' * 5000,                                                 # ni se mira
                '-wiki.example.org', 'wiki-.example.org', 'wi_ki.example.org', 'wiki.example.org:443',
                'wiki.example.org/x', 'usuario@wiki.example.org', 'wiki example.org', '*.example.org',
                'a*.example.org',
                # caracteres de control, invisibles, de cambiar el sentido de la escritura, espacios raros
                'wiki\x00.example.org', 'wiki\x1b.example.org', 'wi\u200bki.example.org', 'wiki\u202e.example.org',
                '\u202egro.elpmaxe.ikiw', 'wiki\u00a0.example.org', 'wiki\u2028.example.org', 'wiki\ufeff.example.org',
                'wiki\U000e0001.example.org',
                # lo que parece una IP (a la IP ya se pide)
                '192.0.2.10', '192.0.2.10.', '0x7f000001', '017700000001', '2130706433', '192.0.2', 'a.b.0x1f',
                'wiki.example.123', '2001:db8::1', '[2001:db8::1]', '::ffff:192.0.2.10',
                # «localhost»
                'localhost', 'LOCALHOST.', 'app.localhost', 'localhost.localdomain',
                # «--» en la 3.ª y 4.ª letra, solo «xn--» bien escrito
                'ab--cd.example.org', 'xn--.example.org', 'xn--zzzz-.example.org', 'xn--a.example.org',
                'xn--Bcher-kva.example.org'.replace('B', 'b') + '\u200b',
                None, 42, b'wiki.example.org'):
            with self.subTest(repr(texto)[:40]):
                self.assertEqual(nombres.valido(texto), '')

    def test_los_de_un_certificado_completos(self):
        """De un certificado, solo nombres completos: «localhost», «router», «switch» son los de serie de los equipos."""
        self.assertEqual(nombres.valido('router', de_certificado=True), '')
        self.assertEqual(nombres.valido('router.example.org', de_certificado=True), 'router.example.org')

    def test_xn_que_da_letras_invisibles(self):
        """Un «xn--» bien escrito pero cuyas letras son invisibles o de control no vale."""
        invisible = 'a\u200bb'
        try:
            parte = 'xn--' + invisible.encode('punycode').decode('ascii')
        except UnicodeError:
            self.skipTest('sin punycode')
        self.assertEqual(nombres.valido(parte + '.example.org', de_certificado=True), '')


class Comodines(SimpleTestCase):
    def test_comodin(self):
        self.assertEqual(nombres.comodin('*.Example.org'), 'example.org')
        self.assertEqual(nombres.comodin('*.intranet.example.org.'), 'intranet.example.org')
        for texto in ('*.org', '*', '*.', 'a*.example.org', '*a.example.org', '*.*.example.org', 'example.org',
                      '*.\u202eexample.org', '*.192.0.2.10', None):
            with self.subTest(repr(texto)):
                self.assertEqual(nombres.comodin(texto), '')

    def test_cubre_una_sola_parte(self):
        self.assertTrue(nombres.cubre('example.org', 'wiki.example.org'))
        self.assertFalse(nombres.cubre('example.org', 'example.org'))
        self.assertFalse(nombres.cubre('example.org', 'a.wiki.example.org'))
        self.assertFalse(nombres.cubre('example.org', 'wikiexample.org'))


class DelCertificado(SimpleTestCase):
    def test_cn_y_otros_nombres_dns(self):
        k = clave()
        der, _ = firma(nombre('Intranet.example.org'), k, nombre('Intranet.example.org'), k,
                       dns=('www.example.org', '*.example.org'), ips=('192.0.2.10',))
        self.assertEqual(nombres.del_certificado(der), ['Intranet.example.org', 'www.example.org', '*.example.org'])
        sin_cn, _ = firma(x509.Name([]), k, nombre('CA'), k, dns=('wiki.example.org',))
        self.assertEqual(nombres.del_certificado(sin_cn), ['wiki.example.org'])
        self.assertEqual(nombres.del_certificado(b'no es un certificado'), [])


class Para(SimpleTestCase):
    def test_en_su_orden_y_sin_repetir(self):
        n = nombres.para(inventario=['web1.example.org', 'intranet.example.org'],
                         certificado=['Web1.example.org', 'www.example.org', 'intranet.example.org.'],
                         ya=['wiki.example.org'])
        self.assertEqual(n.nombres, ['wiki.example.org', 'web1.example.org', 'intranet.example.org',
                                     'www.example.org'])
        self.assertEqual((n.no_valen, n.no_caben), (0, 0))

    def test_el_comodin_solo_por_nombres_conocidos_que_cubre(self):
        n = nombres.para(inventario=['web1.example.org'], certificado=['*.example.org', '*.example.com'],
                         urls=['wiki.example.org', 'a.b.example.org', 'example.org', 'portal.example.com',
                               'otra.example.net'])
        # el propio también (ya iba), los de las URLs que cubre; nunca «*.example.org» tal cual
        self.assertEqual(n.nombres, ['web1.example.org', 'portal.example.com', 'wiki.example.org'])

    def test_lo_que_no_vale_se_cuenta(self):
        hostiles = ['localhost', 'router', '192.0.2.10', 'a' * 300 + '.example.org', 'wi\u200bki.example.org',
                    '\u202egro.elpmaxe', 'xn--zzzz.example.org', 'wiki..example.org', '*.org', 'a*.example.org']
        n = nombres.para(certificado=['wiki.example.org', *hostiles])
        self.assertEqual((n.nombres, n.no_valen), (['wiki.example.org'], len(hostiles)))
        self.assertEqual(n.ejemplo, "'localhost'")
        # el ejemplo, limpio y corto: para el log
        n = nombres.para(certificado=['\u202e\x00' + 'a' * 500])
        self.assertLessEqual(len(n.ejemplo), 80)
        self.assertNotIn('\x00', n.ejemplo)
        self.assertNotIn('\u202e', n.ejemplo)

    def test_el_tope(self):
        muchos = [f'n{i:02d}.example.org' for i in range(30)]
        n = nombres.para(inventario=muchos[:5], certificado=muchos[5:])
        self.assertEqual(n.nombres, muchos[:nombres.POR_PUERTO])
        self.assertEqual(n.no_caben, 30 - nombres.POR_PUERTO)
        # los que ya tienen su fila van siempre, aunque pasen del tope; los nuevos, solo hasta él
        ya = [f'ya{i:02d}.example.org' for i in range(12)]
        n = nombres.para(inventario=muchos[:3], ya=ya)
        self.assertEqual((n.nombres, n.no_caben), (ya, 3))
        n = nombres.para(inventario=muchos[:3], ya=ya[:8])
        self.assertEqual((n.nombres, n.no_caben), (ya[:8] + muchos[:2], 1))


class ConocidosDelInventario(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.web1 = equipo('web1.example.org', '02:00:00:00:03:01', '10.20.0.41/23', nombre_dns='srv41.example.org')
        cls.corta = equipo('srv-web', '02:00:00:00:03:02', '10.20.0.42/23')
        cls.sin_maquina = DireccionIP.objects.create(direccion=inet('10.20.0.43/23'), nombre_dns='Suelta.Example.org.')
        wiki = Aplicacion.objects.create(nombre='WIKI', url='https://Wiki.example.org:8443/inicio')
        Despliegue.objects.create(aplicacion=wiki, maquina=cls.web1.maquina)
        Aplicacion.objects.create(nombre='Por su nombre', url='http://srv41.example.org/app')
        Aplicacion.objects.create(nombre='Por el corto', url='http://srv-web/')
        Aplicacion.objects.create(nombre='A la IP', url='http://10.20.0.42/')
        Aplicacion.objects.create(nombre='Otra', url='https://portal.example.org/')
        Aplicacion.objects.create(nombre='Rara', url='https://\u202eotra.example.org/')
        Aplicacion.objects.create(nombre='Sin URL')

    def conocidos(self):
        ips = list(DireccionIP.objects.select_related('maquina').order_by('direccion'))
        return nombres.Conocidos(ips), {str(o.direccion.ip): o for o in ips}

    def test_los_de_cada_ip(self):
        c, ips = self.conocidos()
        # su nombre DNS, el de su máquina (es un nombre DNS) y los de las URLs de lo desplegado y de las que van a ellos
        self.assertEqual(c.de(ips['10.20.0.41']), ['srv41.example.org', 'web1.example.org', 'wiki.example.org'])
        # un nombre corto de máquina no se pide; la URL que va a él, sí (con ese nombre)
        self.assertEqual(c.de(ips['10.20.0.42']), ['srv-web'])
        self.assertEqual(c.de(ips['10.20.0.43']), ['suelta.example.org'])
        # las de todas las aplicaciones, para los comodines; ni IPs ni lo que no vale
        self.assertEqual(c.urls, {'wiki.example.org', 'srv41.example.org', 'srv-web', 'portal.example.org'})

    def test_con_pocas_consultas(self):
        ips = list(DireccionIP.objects.select_related('maquina'))
        with self.assertNumQueries(2):
            c = nombres.Conocidos(ips)
            for o in ips:
                c.de(o)


class ALaVez(SimpleTestCase):
    def test_todas_en_su_orden_y_pocas_a_la_vez_a_cada_ip(self):
        trabajos = [(ip, i) for i in range(12) for ip in ('192.0.2.10', '192.0.2.11')]
        a_la_vez, maximo, cerrojo = {}, {}, threading.Lock()

        def lee(trabajo):
            ip = trabajo[0]
            with cerrojo:
                a_la_vez[ip] = a_la_vez.get(ip, 0) + 1
                maximo[ip] = max(maximo.get(ip, 0), a_la_vez[ip])
            time.sleep(0.05)
            with cerrojo:
                a_la_vez[ip] -= 1
            return f'{ip}-{trabajo[1]}'
        salida = nombres.a_la_vez(trabajos, lee, simultaneas=20, ip_de=lambda t: t[0])
        self.assertEqual(salida, [(t, f'{t[0]}-{t[1]}') for t in trabajos])
        for ip, cuantas in maximo.items():
            with self.subTest(ip):
                self.assertTrue(1 < cuantas <= nombres.POR_IP, cuantas)     # a la vez, pero no más de POR_IP
        self.assertEqual(nombres.a_la_vez([], lee, 20, ip_de=lambda t: t[0]), [])

    def test_con_una_ip_que_no_es_texto(self):
        ip = ipaddress.ip_address('192.0.2.10')
        with mock.patch.object(nombres, 'POR_IP', 1):
            self.assertEqual(nombres.a_la_vez([(ip, 1), (ip, 2)], lambda t: t[1], 5, ip_de=lambda t: t[0]),
                             [((ip, 1), 1), ((ip, 2), 2)])
