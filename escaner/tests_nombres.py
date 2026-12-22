"""
Pruebas de los nombres con los que se pide cada web y su certificado (escaner/nombres.py), sin red:
- valido: lo que vale (en minúsculas, sin el punto del final, el de otras letras en «xn--») y lo que no (muy largo, con
  caracteres de control o invisibles, los de cambiar el sentido de la escritura, espacios, lo que parece una IP, partes
  vacías, «_», «localhost», «xn--» mal escrito); los de un certificado, solo completos y en ASCII;
- los comodines: solo «*.» delante de un nombre completo; no se piden ni añaden nombres;
- los nombres de un certificado (CN y SAN DNS, sin las IPs ni los correos), y de uno mal hecho (dos veces la misma
  extensión, un nombre x400Address), lo que se entiende, sin lanzar;
- los de un puerto (para): en su orden, sin repetir, el comodín sin añadir nada (también con miles de comodines,
  deprisa), los topes (los que ya tienen su fila, siempre; los del inventario, aunque el puerto tenga muchas filas; las
  descartadas no cuentan; de un certificado, POR_CERTIFICADO) y lo que no vale, contado; los de las aplicaciones
  desplegadas en el puerto, primero, y los demás por turnos, los que hace más que no se piden primero;
- los topes de una pasada (topes): por IP y en total, primero los que ya tienen su fila;
- los del inventario de una IP (Conocidos): su nombre DNS, el de su máquina si es un nombre DNS, los de las URLs de las
  aplicaciones desplegadas en ella y los de las que van a uno de esos nombres (o a su forma corta; no a uno largo que
  empieza por el corto, que no dice de qué dominio es); nunca los de otra máquina ni los de ninguna; los de cada puerto;
- cuándo se pide cada nombre (probados_en y apunta_probados): los que dejan de ser del puerto se olvidan;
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

    def test_el_comodin_no_anade_nombres(self):
        """Un comodín no se pide, ni se completa con otros nombres (ni siquiera los de las aplicaciones del
        inventario): los que cubre de su IP son los del inventario, que ya van. Tampoco cuenta como uno que no vale."""
        n = nombres.para(inventario=['web1.example.org', 'wiki.example.org'],
                         certificado=['*.example.org', '*.example.com', 'tienda.example.com'])
        self.assertEqual(n.nombres, ['web1.example.org', 'wiki.example.org', 'tienda.example.com'])
        self.assertEqual((n.no_valen, n.no_caben), (0, 0))

    def test_de_un_certificado_solo_se_miran_unos_pocos(self):
        """Un certificado de ~100 KB con miles de comodines: de un certificado solo se miran POR_CERTIFICADO (los demás
        se cuentan, sin mirarlos)."""
        comodines = [f'*.n{i}.example.org' for i in range(5000)] + ['*.example.org'] * 1000
        with mock.patch.object(nombres, 'valido', wraps=nombres.valido) as mirados:
            n = nombres.para(certificado=comodines)
        self.assertEqual(mirados.call_count, 2 * nombres.POR_CERTIFICADO)      # como nombre y como comodín
        self.assertEqual((n.nombres, n.no_caben), ([], len(comodines) - nombres.POR_CERTIFICADO))
        # los que caben en los que se miran, sí
        n = nombres.para(certificado=['wiki.example.org', *comodines])
        self.assertEqual((n.nombres, n.no_caben), (['wiki.example.org'], len(comodines) + 1 - nombres.POR_CERTIFICADO))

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

    def test_primero_los_de_su_puerto(self):
        """Los de las aplicaciones desplegadas en ese puerto van los primeros, aunque los demás no quepan."""
        inventario = [f'a{i}.example.org' for i in range(10)] + ['wiki.example.org', 'zz.example.org']
        n = nombres.para(inventario=inventario, preferidos=['zz.example.org', 'wiki.example.org', 'otra.example.org'])
        self.assertEqual(n.nombres, ['zz.example.org', 'wiki.example.org', *inventario[:8]])
        self.assertEqual((n.no_caben, n.candidatos), (2, inventario))

    def test_los_demas_por_turnos(self):
        """Los que no caben se turnan: primero los que no se han pedido nunca y luego los que hace más que no se piden
        (a la par, los del inventario antes). Así, en unas pocas lecturas se piden todos."""
        inventario = [f'i{i:02d}.example.org' for i in range(14)]
        certificado = [f'c{i:02d}.example.org' for i in range(6)]
        probados, pedidos = {}, []
        for vez in range(3):
            n = nombres.para(inventario=inventario, certificado=certificado, probados=probados)
            pedidos.append(n.nombres)
            probados.update({nombre: vez for nombre in n.nombres})
        self.assertEqual(pedidos[0], inventario[:10])
        self.assertEqual(pedidos[1], inventario[10:] + certificado)         # los que no se habían pedido nunca
        self.assertEqual(pedidos[2], inventario[:10])                       # y otra vez los que hace más
        self.assertEqual({x for p in pedidos[:2] for x in p}, {*inventario, *certificado})
        # los de su puerto, siempre, y los demás por turnos en lo que queda
        n = nombres.para(inventario=inventario, preferidos=inventario[5:7],
                         probados={x: 1 for x in inventario[:12]})
        self.assertEqual(n.nombres, inventario[5:7] + inventario[12:] + inventario[:5] + inventario[7:8])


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
        # una máquina de nombre corto, «web», y una URL que empieza por él (de otro dominio, de ninguna máquina); y la
        # forma corta del nombre DNS de web1
        cls.web = equipo('web', '02:00:00:00:03:04', '10.20.0.44/23')
        Aplicacion.objects.create(nombre='Web de otro dominio', url='https://web.example.net/')
        Aplicacion.objects.create(nombre='Corta', url='http://srv41/')

    def conocidos(self):
        ips = list(DireccionIP.objects.select_related('maquina').order_by('direccion'))
        return nombres.Conocidos(ips), {str(o.direccion.ip): o for o in ips}

    def test_los_de_cada_ip(self):
        c, ips = self.conocidos()
        # su nombre DNS, el de su máquina (es un nombre DNS) y los de las URLs de lo desplegado y de las que van a ellos
        # (y la de una URL a la forma corta de su nombre DNS)
        self.assertEqual(c.de(ips['10.20.0.41']), ['srv41.example.org', 'web1.example.org', 'srv41',
                                                   'wiki.example.org'])
        # un nombre corto de máquina no se pide; la URL que va a él, sí (con ese nombre)
        self.assertEqual(c.de(ips['10.20.0.42']), ['srv-web'])
        self.assertEqual(c.de(ips['10.20.0.43']), ['suelta.example.org'])
        self.assertEqual(c.de(ips['10.20.0.49']), ['web9.example.org'])
        # las de todas las aplicaciones; ni IPs ni lo que no vale
        self.assertEqual(c.urls, {'wiki.example.org', 'srv41.example.org', 'srv-web', 'portal.example.org',
                                  'web9.example.org', 'web.example.net', 'srv41'})

    def test_nunca_los_de_otra_maquina_ni_los_de_ninguna(self):
        """A un equipo solo se le mandan los nombres que el inventario pone en él: ni los de las demás máquinas ni los
        de las aplicaciones que no son de ninguna (portal.example.org). Un nombre largo que empieza por el corto de su
        máquina tampoco («web» no dice de qué dominio es: web.example.net)."""
        c, ips = self.conocidos()
        todos = {n for o in ips.values() for n in c.de(o)}
        self.assertNotIn('portal.example.org', todos)
        self.assertEqual(c.de(ips['10.20.0.44']), [])
        # desplegada en ella, sí
        Despliegue.objects.create(aplicacion=Aplicacion.objects.get(nombre='Web de otro dominio'),
                                  maquina=self.web.maquina, puerto=8080)
        c, ips = self.conocidos()
        self.assertEqual(c.de(ips['10.20.0.44']), ['web.example.net'])
        self.assertEqual((c.del_puerto(ips['10.20.0.44'], 8080), c.del_puerto(ips['10.20.0.44'], 443)),
                         (['web.example.net'], []))

    def test_los_de_cada_puerto(self):
        c, ips = self.conocidos()
        # WIKI está desplegada en web1 sin puerto: es de la máquina, de ningún puerto
        self.assertEqual(c.del_puerto(ips['10.20.0.41'], 8443), [])
        Despliegue.objects.filter(aplicacion__nombre='WIKI').update(puerto=8443)
        c, ips = self.conocidos()
        self.assertEqual(c.del_puerto(ips['10.20.0.41'], 8443), ['wiki.example.org'])
        self.assertEqual(c.del_puerto(ips['10.20.0.43'], 8443), [])            # una IP sin máquina

    def test_con_pocas_consultas(self):
        ips = list(DireccionIP.objects.select_related('maquina'))
        with self.assertNumQueries(2):
            c = nombres.Conocidos(ips)
            for o in ips:
                c.de(o)
                c.del_puerto(o, 443)


class Probados(TestCase):
    """Cuándo se ha pedido cada nombre nuevo de un puerto (descubrimiento.NombresProbados), en cada paso."""

    def test_se_apuntan_y_se_olvidan_los_que_ya_no_son_del_puerto(self):
        from datetime import datetime, timedelta
        from datetime import timezone as tz

        from descubrimiento.models import NombresProbados
        from red.models import PuertoAbierto
        abierto = PuertoAbierto.objects.create(ip=equipo('web1', '02:00:00:00:03:11', '10.20.0.51/23'), puerto=443)
        antes = datetime(2026, 1, 1, tzinfo=tz.utc)
        self.assertEqual(nombres.probados_en([abierto.pk], 'webs'), {})
        nombres.apunta_probados('webs', {abierto.pk: ['a.example.org', 'b.example.org']},
                                {abierto.pk: ['a.example.org', 'b.example.org', 'c.example.org']}, {}, antes)
        en_ms = int(antes.timestamp() * 1000)
        probados = nombres.probados_en([abierto.pk], 'webs')
        self.assertEqual(probados, {abierto.pk: {'a.example.org': en_ms, 'b.example.org': en_ms}})
        self.assertEqual(nombres.probados_en([abierto.pk], 'certificados'), {})       # cada paso, los suyos
        # otra vez: c ahora, y b ya no es del puerto (se olvida); a se queda como estaba
        despues = antes + timedelta(hours=20)
        nombres.apunta_probados('webs', {abierto.pk: ['c.example.org']},
                                {abierto.pk: ['a.example.org', 'c.example.org']}, probados, despues)
        self.assertEqual(NombresProbados.objects.get().probados,
                         {'a.example.org': en_ms, 'c.example.org': int(despues.timestamp() * 1000)})
        # si nada cambia, no se escribe nada
        probados = nombres.probados_en([abierto.pk], 'webs')
        with self.assertNumQueries(0):
            nombres.apunta_probados('webs', {}, {abierto.pk: ['a.example.org', 'c.example.org']}, probados, despues)
        # y se borra con su puerto
        abierto.delete()
        self.assertFalse(NombresProbados.objects.exists())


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
