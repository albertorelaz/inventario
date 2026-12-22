"""
Pruebas de los nombres con los que se pide cada web y su certificado (escaner/nombres.py), sin red:
- valido: lo que vale (en minúsculas, sin el punto del final, el de otras letras en «xn--») y lo que no (muy largo, con
  caracteres de control o invisibles, los de cambiar el sentido de la escritura, espacios, lo que parece una IP, partes
  vacías, «_», «localhost», «xn--» mal escrito); los de un certificado, solo completos y en ASCII;
- los comodines: solo «*.» delante de un nombre completo, y cubren una sola parte;
- los nombres de un certificado (CN y SAN DNS, sin las IPs ni los correos), y de uno mal hecho (dos veces la misma
  extensión, un nombre x400Address), lo que se entiende, sin lanzar;
- los de un puerto (para): en su orden, sin repetir, el comodín solo por nombres conocidos (también con miles de
  comodines, deprisa), los topes (los que ya tienen su fila, siempre; los del inventario, aunque el puerto tenga muchas
  filas; las descartadas no cuentan; de un certificado, POR_CERTIFICADO) y lo que no vale, contado;
- los topes de una pasada (topes): por IP y en total, primero los que ya tienen su fila;
- los del inventario de una IP (Conocidos): su nombre DNS, el de su máquina si es un nombre DNS, los de las URLs de sus
  aplicaciones y los de las que van a uno de esos nombres (también con el nombre corto); para un comodín, los de las
  URLs que no son de otra máquina;
- a_la_vez: todas, en su orden, y nunca más de POR_IP a la vez a una misma IP.
"""
import ipaddress
import threading
import time
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtensionOID
from django.test import SimpleTestCase, TestCase

from aplicaciones.models import Aplicacion, Despliegue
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
        """De un certificado, solo nombres completos: «localhost», «router» o «switch» son los de serie de los
        equipos."""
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


def mal_hecho(cual, cn='web1.example.org'):
    """Un certificado (DER) que cryptography carga pero no sabe leer entero, como el que puede enseñar cualquier equipo:
    'duplicada', con dos veces la extensión de los otros nombres (SAN), o 'x400', con un nombre x400Address en ella.
    Firmado por una CA de pruebas (no es autofirmado); la firma del de 'duplicada' ya no vale, pero nadie la mira."""
    return mal_hecho_con_clave(cual, cn)[0]


def mal_hecho_con_clave(cual, cn='web1.example.org'):
    """mal_hecho y su clave (para un servidor de pruebas que lo enseña)."""
    k, kca = clave(), clave()
    san = x509.SubjectAlternativeName([x509.DNSName('intranet.example.org')])
    _, cert = firma(nombre(cn), k, nombre('CA de pruebas'), kca)
    b = (x509.CertificateBuilder().subject_name(cert.subject).issuer_name(cert.issuer).public_key(k.public_key())
         .serial_number(cert.serial_number).not_valid_before(cert.not_valid_before_utc)
         .not_valid_after(cert.not_valid_after_utc))
    if cual == 'x400':
        # SAN = SEQUENCE { [3] x400Address vacío }
        b = b.add_extension(x509.UnrecognizedExtension(ExtensionOID.SUBJECT_ALTERNATIVE_NAME, b'\x30\x02\xa3\x00'),
                            critical=False)
        return b.sign(kca, hashes.SHA256()).public_bytes(serialization.Encoding.DER), k
    # la SAN y otra extensión con lo mismo (la de los nombres del emisor), y su OID cambiado después por el de la SAN
    b = b.add_extension(san, critical=False).add_extension(
        x509.UnrecognizedExtension(ExtensionOID.ISSUER_ALTERNATIVE_NAME, san.public_bytes()), critical=False)
    der = b.sign(kca, hashes.SHA256()).public_bytes(serialization.Encoding.DER)
    return der.replace(bytes.fromhex('0603551d12'), bytes.fromhex('0603551d11')), k


class DelCertificado(SimpleTestCase):
    def test_uno_mal_hecho_no_lanza(self):
        """cryptography lanza al leer sus extensiones (DuplicateExtension, UnsupportedGeneralNameType: ni ValueError):
        sale lo que se entiende, el CN."""
        for cual, error in (('duplicada', x509.DuplicateExtension), ('x400', x509.UnsupportedGeneralNameType)):
            with self.subTest(cual):
                der = mal_hecho(cual)
                with self.assertRaises(error):
                    x509.load_der_x509_certificate(der).extensions.get_extension_for_class(
                        x509.SubjectAlternativeName)
                self.assertEqual(nombres.del_certificado(der), ['web1.example.org'])
        # uno que ni se carga (otra versión de X.509: InvalidVersion, tampoco es ValueError)
        der = mal_hecho('duplicada')
        cambiado = der.replace(bytes.fromhex('a003020102'), bytes.fromhex('a003020107'), 1)
        self.assertNotEqual(cambiado, der)
        self.assertEqual(nombres.del_certificado(cambiado), [])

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

    def test_de_un_certificado_solo_se_miran_unos_pocos(self):
        """Un certificado de ~100 KB con miles de comodines y un inventario con miles de URLs: de un certificado solo
        se miran POR_CERTIFICADO (los demás se cuentan), y lo que cubren se busca de una pasada por las URLs."""
        urls = [f'app{i}.example.org' for i in range(3000)]
        comodines = [f'*.n{i}.example.org' for i in range(5000)] + ['*.example.org'] * 1000
        with mock.patch.object(nombres, 'valido', wraps=nombres.valido) as mirados:
            n = nombres.para(certificado=comodines, urls=urls)
        self.assertEqual(mirados.call_count, 2 * nombres.POR_CERTIFICADO)      # como nombre y como comodín
        self.assertEqual((n.nombres, n.no_caben), ([], len(comodines) - nombres.POR_CERTIFICADO))
        # los que caben en los que se miran, sí
        n = nombres.para(certificado=['*.example.org', *comodines], urls=urls)
        self.assertEqual(len(n.nombres), nombres.POR_PUERTO)
        self.assertEqual(n.no_caben, len(urls) - nombres.POR_PUERTO + len(comodines) + 1 - nombres.POR_CERTIFICADO)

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
        n = nombres.para(inventario=muchos[:12])
        self.assertEqual((n.nombres, n.no_caben), (muchos[:nombres.POR_PUERTO], 2))
        # los que ya tienen su fila van siempre, aunque pasen del tope; los del certificado, solo hasta él
        ya = [f'ya{i:02d}.example.org' for i in range(12)]
        n = nombres.para(certificado=muchos[:3], ya=ya)
        self.assertEqual((n.nombres, n.no_caben), (ya, 3))
        n = nombres.para(certificado=muchos[:3], ya=ya[:8])
        self.assertEqual((n.nombres, n.no_caben), (ya[:8] + muchos[:2], 1))

    def test_los_del_inventario_caben_aunque_haya_muchas_filas(self):
        """Un puerto con POR_PUERTO filas (o más) no deja sitio a los nombres nuevos del certificado, pero sí a los
        del inventario: el que se apunta en el inventario se prueba siempre."""
        ya = [f'ya{i:02d}.example.org' for i in range(nombres.POR_PUERTO)]
        n = nombres.para(inventario=['nueva.example.org', ya[0]], certificado=['otra.example.org'], ya=ya)
        self.assertEqual((n.nombres, n.no_caben), (ya + ['nueva.example.org'], 1))
        # y ocupan el sitio de los del certificado
        n = nombres.para(inventario=['nueva.example.org'], certificado=['otra.example.org', 'mas.example.org'],
                         ya=ya[:8])
        self.assertEqual((n.nombres, n.no_caben), (ya[:8] + ['nueva.example.org', 'otra.example.org'], 1))

    def test_las_descartadas_no_ocupan_sitio(self):
        """Las filas descartadas se releen, pero descartarlas libra su sitio para los nombres nuevos."""
        ya = [f'ya{i:02d}.example.org' for i in range(nombres.POR_PUERTO)]
        nuevos = ['otra.example.org', 'mas.example.org', 'y-otra.example.org']
        self.assertEqual(nombres.para(certificado=nuevos, ya=ya).nombres, ya)
        n = nombres.para(certificado=nuevos, ya=ya, descartadas=ya[:2])
        self.assertEqual((n.nombres, n.no_caben), (ya + nuevos[:2], 1))


class Topes(SimpleTestCase):
    def test_por_ip_y_en_total_primero_los_de_releer(self):
        trabajos = [(ip, f'n{i:02d}', i % 3 == 0) for ip in ('192.0.2.10', '192.0.2.11') for i in range(40)]
        hechos, no_caben = nombres.topes(trabajos, ip_de=lambda t: t[0], releer=lambda t: t[2])
        self.assertEqual(no_caben, 2 * (40 - nombres.POR_IP_EN_RONDA))
        for ip in ('192.0.2.10', '192.0.2.11'):
            de_la_ip = [t for t in hechos if t[0] == ip]
            with self.subTest(ip):
                self.assertEqual(len(de_la_ip), nombres.POR_IP_EN_RONDA)
                # los 14 de releer, todos y los primeros; luego los demás, en su orden
                releer = [t for t in trabajos if t[0] == ip and t[2]]
                self.assertEqual(de_la_ip[:len(releer)], releer)
                self.assertEqual(de_la_ip[len(releer):], [t for t in trabajos if t[0] == ip and not t[2]][
                    :nombres.POR_IP_EN_RONDA - len(releer)])
        with mock.patch.object(nombres, 'POR_RONDA', 5):
            hechos, no_caben = nombres.topes(trabajos, ip_de=lambda t: t[0])
        self.assertEqual((hechos, no_caben), (trabajos[:5], 75))
        self.assertIn(f'de {nombres.POR_IP_EN_RONDA} por IP', nombres.que_topes())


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
        # una de otra máquina (de nombre web9.example.org), sin desplegar en ninguna
        equipo('web9.example.org', '02:00:00:00:03:09', '10.20.0.49/23')
        Aplicacion.objects.create(nombre='De otra', url='https://web9.example.org/')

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
        # las de todas las aplicaciones; ni IPs ni lo que no vale
        self.assertEqual(c.urls, {'wiki.example.org', 'srv41.example.org', 'srv-web', 'portal.example.org',
                                  'web9.example.org'})

    def test_los_de_un_comodin_no_son_de_otra_maquina(self):
        """Un comodín del certificado de una IP solo se completa con los nombres de las URLs que no son de ninguna
        máquina (los de un proxy inverso) o son de la suya: a un equipo no se le mandan los nombres de las demás."""
        c, ips = self.conocidos()
        # portal.example.org no es de ninguna; wiki.example.org es de web1 (está desplegada en ella)
        libres = {'portal.example.org'}
        self.assertEqual(c.comodin(ips['10.20.0.41']), libres | {'srv41.example.org', 'wiki.example.org'})
        self.assertEqual(c.comodin(ips['10.20.0.42']), libres | {'srv-web'})
        self.assertEqual(c.comodin(ips['10.20.0.43']), libres)
        self.assertEqual(c.comodin(ips['10.20.0.49']), libres | {'web9.example.org'})

    def test_con_pocas_consultas(self):
        ips = list(DireccionIP.objects.select_related('maquina'))
        with self.assertNumQueries(4):
            c = nombres.Conocidos(ips)
            for o in ips:
                c.de(o)
                c.comodin(o)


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
