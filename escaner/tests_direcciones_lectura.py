"""
Las direcciones propias de cada equipo leído (LecturaSNMP.direcciones) y los segmentos cuya puerta de enlace no ha
cambiado por él en la última ronda entera (LecturaSNMP.puertas_sin_cambiar, de red/snmp.Resultado.por_maquina): en
Lecturas SNMP (en corto: cada dirección con un enlace a su segmento; lo que no ha cambiado, bajo su estado y solo si su
última lectura ha fallado), en la ficha de la máquina (enteras, con lo leído de cada segmento y el porqué) y en lo
exportado. Con las consultas de cada página fijas. Los routers, los segmentos y las IPs son inventados (RFC 5737).
"""
import csv
import io
import ipaddress
import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from descubrimiento.models import PerfilAcceso
from maquinas.models import CategoriaMaquina, Maquina
from nucleo.pruebas import ConsultasFijas
from red.models import VRF, DireccionIP, Segmento
from red.snmp import PUEDE_SER_SU_ROUTER, SIN_SUS_DIRECCIONES, segmentos_de

from .models import LecturaSNMP
from .snmp import lectura as L
from .snmp import ronda
from .snmp.cliente import ErrorSNMP
from .tests_ronda import CLAVE, NO_RESPONDE, Lector


def red(texto, **datos):
    return Segmento.objects.create(red=ipaddress.ip_network(texto), **datos)


def lectura(*direcciones, enruta=True):
    """Un router (enruta, salvo que se diga otra cosa) con una SVI por dirección: direcciones = (ip, prefijo, VLAN)."""
    return L.Lectura(L.Sistema(nombre='rt'),
                     interfaces={vlan: L.Interfaz(vlan, f'Vlan{vlan}', tipo=53) for _, _, vlan in direcciones},
                     direcciones=[L.DireccionPropia(ip, prefijo, vlan) for ip, prefijo, vlan in direcciones],
                     enruta=enruta)


def celda(respuesta, con):
    """La celda (<td>…</td>) de la página que tiene dentro el texto con."""
    return next(c for c in re.findall(r'<td[^>]*>.*?</td>', respuesta.content.decode(), re.S) if con in c)


def frenado(segmento, leida='192.0.2.1', vlan=10, porque=PUEDE_SER_SU_ROUTER, con=()):
    """Una entrada de LecturaSNMP.puertas_sin_cambiar, como las guarda la ronda."""
    return {'segmento': segmento.pk, 'red': str(segmento.red), 'leida': leida, 'vlan': vlan,
            'tiene': 'sin puerta de enlace, sin VLAN', 'porque': porque, 'con': list(con)}


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class EnLaRonda(TestCase):
    """rt-norte y rt-norte-2 comparten el 192.0.2.0/24 (HSRP o VRRP, con la IP virtual escrita a mano). Si rt-norte-2
    no se lee en una ronda entera, su LecturaSNMP guarda que ese segmento no ha cambiado por él, con lo leído; en la
    siguiente ronda entera en la que ya no frena, se quita. La de un equipo suelto no lo toca."""

    @classmethod
    def setUpTestData(cls):
        router = CategoriaMaquina.objects.get(nombre='Router')
        cls.rt1 = Maquina.objects.create(nombre='rt-norte', categoria=router)
        cls.rt2 = Maquina.objects.create(nombre='rt-norte-2', categoria=router)
        DireccionIP.objects.create(direccion=ipaddress.ip_interface('192.0.2.3/24'), maquina=cls.rt2)
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            cls.perfil = PerfilAcceso(nombre='Routers', tipo='snmp_v2c')
            cls.perfil.pon('comunidad', 'comunidad-de-prueba-1')
            cls.perfil.save()
        cls.s1 = red('192.0.2.0/24', puerta_enlace=ipaddress.ip_interface('192.0.2.254/24'))
        cls.s2 = red('198.51.100.0/24')

    def ronda(self, respuestas, maquinas=None):
        todas = Maquina.objects.filter(pk__in=[self.rt1.pk, self.rt2.pk])
        with mock.patch.object(ronda, 'perfil_de', lambda m: self.perfil), \
                mock.patch.object(ronda, 'que_leer', lambda: todas):
            ronda.Ronda(lector=Lector(respuestas)).ejecuta(maquinas=maquinas)

    def test_el_que_no_se_lee_guarda_lo_que_ha_frenado(self):
        norte = lectura(('192.0.2.1', 24, 10), ('198.51.100.1', 24, 20))
        self.ronda({'rt-norte': norte, 'rt-norte-2': ErrorSNMP(NO_RESPONDE)})
        lec1, lec2 = (LecturaSNMP.objects.get(maquina=m) for m in (self.rt1, self.rt2))
        self.assertEqual(lec2.puertas_sin_cambiar, [{
            'segmento': self.s1.pk, 'red': '192.0.2.0/24', 'leida': '192.0.2.1', 'vlan': 10,
            'tiene': '192.0.2.254, sin VLAN', 'porque': PUEDE_SER_SU_ROUTER, 'con': []}])
        # el leído no frena nada, y sus direcciones quedan guardadas
        self.assertEqual((lec1.puertas_sin_cambiar, lec1.direcciones), ([], ['192.0.2.1/24', '198.51.100.1/24']))
        self.s1.refresh_from_db()
        self.assertEqual(str(self.s1.puerta_enlace), '192.0.2.254/24')
        # un equipo suelto (lee_snmp --equipo) no pone las puertas de enlace ni toca lo guardado
        self.ronda({'rt-norte-2': lectura(('192.0.2.3', 24, 10))}, maquinas=[self.rt2])
        self.assertEqual(len(LecturaSNMP.objects.get(maquina=self.rt2).puertas_sin_cambiar), 1)
        # la siguiente ronda entera, con los dos leídos (dos candidatas: no se cambia), ya no frena: se quita
        self.ronda({'rt-norte': norte, 'rt-norte-2': lectura(('192.0.2.3', 24, 10))})
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.rt2).puertas_sin_cambiar, [])

    def test_simulando_no_se_guarda(self):
        with mock.patch.object(ronda, 'perfil_de', lambda m: self.perfil), \
                mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk__in=[self.rt1.pk, self.rt2.pk])):
            ronda.Ronda(lector=Lector({'rt-norte': lectura(('192.0.2.1', 24, 10)),
                                       'rt-norte-2': ErrorSNMP(NO_RESPONDE)}), simular=True).ejecuta()
        self.assertFalse(LecturaSNMP.objects.exists())


class LoQueSeEnsena(TestCase):
    def test_el_segmento_de_cada_direccion(self):
        """El más pequeño de la tabla global en el que cae (con VRF, no: el equipo no dice de cuál es); las que no caen
        en ninguno o no se entienden, no salen."""
        s24, s25, s6 = red('192.0.2.0/24'), red('192.0.2.0/25'), red('2001:db8::/64')
        red('198.51.100.0/24', vrf=VRF.objects.create(nombre='Gestión'))
        self.assertEqual(segmentos_de(['192.0.2.10/24', '192.0.2.200/24', '198.51.100.7', '2001:db8::1/64',
                                       'no es una IP', '203.0.113.9']),
                         {'192.0.2.10/24': s25, '192.0.2.200/24': s24, '2001:db8::1/64': s6})
        self.assertEqual(segmentos_de([]), {})

    def test_lo_que_no_ha_cambiado_y_por_que(self):
        s1, s2, s3 = red('192.0.2.0/24'), red('198.51.100.0/24'), red('203.0.113.0/24')
        maquina = Maquina.objects.create(nombre='rt-este', categoria=CategoriaMaquina.objects.get(nombre='Router'))
        lec = LecturaSNMP.objects.create(maquina=maquina, ultima=timezone.now(), error='No responde.',
                                         puertas_sin_cambiar=[
                                             frenado(s1, con=['«rt-oeste»']), frenado(s2, '198.51.100.1', None),
                                             frenado(s3, '203.0.113.1', 30, SIN_SUS_DIRECCIONES),
                                             'algo que no es un segmento', {'red': '192.0.2.128/25'}])
        grupos = lec.sin_cambiar()
        self.assertEqual([g['corto'] for g in grupos], ['no se ha podido leer y puede ser su router',
                                                        'no se ha podido leer y aún no se saben sus direcciones',
                                                        'no se ha podido leer'])
        self.assertEqual(grupos[0]['segmentos'], [
            {'url': s1.get_absolute_url(), 'red': '192.0.2.0/24', 'leida': '192.0.2.1, VLAN 10',
             'tiene': 'sin puerta de enlace, sin VLAN', 'con': '«rt-oeste»'},
            {'url': s2.get_absolute_url(), 'red': '198.51.100.0/24', 'leida': '198.51.100.1',
             'tiene': 'sin puerta de enlace, sin VLAN', 'con': ''}])
        self.assertIn('o pasen 7 días desde esa lectura', grupos[1]['largo'])
        # sin el segmento, sin enlace
        self.assertEqual(grupos[2]['segmentos'][0]['url'], '')
        self.assertTrue(lec.texto_sin_cambiar().startswith(
            '192.0.2.0/24, 198.51.100.0/24: no se ha podido leer este equipo y puede ser su router (una de sus '
            'direcciones'))
        self.assertIn(' 203.0.113.0/24: no se ha podido leer este equipo y aún no se saben sus direcciones',
                      lec.texto_sin_cambiar())
        # vacío o con algo que no es una lista, nada
        lec.puertas_sin_cambiar = {'no': 'es una lista'}
        self.assertEqual((lec.sin_cambiar(), lec.texto_sin_cambiar()), ([], ''))


class LasPaginas(ConsultasFijas):
    """rt-sur: cinco direcciones (una fuera de todos los segmentos) y un segmento que no ha cambiado por él."""

    def setUp(self):
        super().setUp()
        self.ahora = timezone.now()
        self.router = CategoriaMaquina.objects.get(nombre='Router')
        self.s1 = red('192.0.2.0/24', descripcion='Oficina sur')
        self.s2 = red('198.51.100.0/25')
        self.s3 = red('203.0.113.0/24')
        self.rt = Maquina.objects.create(nombre='rt-sur', categoria=self.router, perfil_de_acceso=self.d.perfil)
        self.lec = LecturaSNMP.objects.create(
            maquina=self.rt, perfil=self.d.perfil, ultima=self.ahora, ultima_buena=self.ahora,
            direcciones=['192.0.2.1/24', '198.51.100.1/25', '192.0.2.65/26', '203.0.113.1/24', '198.51.100.200'],
            puertas_sin_cambiar=[frenado(self.s3, '203.0.113.2', 30, con=['«rt-sur-2»'])])

    def test_la_lista(self):
        r = self.abre(reverse('escaner:lecturas_snmp'))
        # las tres primeras, cada una con un enlace a su segmento; las demás, en la ficha
        self.assertContains(r, f'<a href="{self.s1.get_absolute_url()}" title="Segmento 192.0.2.0/24: Oficina sur">'
                               f'192.0.2.1/24</a>', html=True)
        self.assertContains(r, f'<a href="{self.s2.get_absolute_url()}" title="Segmento 198.51.100.0/25">'
                               f'198.51.100.1/25</a>', html=True)
        self.assertContains(r, '192.0.2.65/26')
        self.assertNotContains(r, '203.0.113.1/24')
        self.assertContains(r, f'<a href="{self.rt.get_absolute_url()}#lectura-periodica" class="text-secondary '
                               f'text-nowrap">y 2 más</a>', html=True)
        # leído bien después de la ronda entera (un --equipo suelto), lo que no ha cambiado por él en ella no sale en
        # la fila: junto a «Bien» parecería de esta lectura (lo dice la ficha, con su ronda)
        self.assertContains(r, '<span class="badge bg-green-lt">Bien</span>', html=True)
        self.assertNotContains(r, 'Puerta de enlace sin cambiar')
        # con la última lectura fallida, en corto y bajo su error (en Estado: Direcciones, solo las direcciones), con
        # el porqué entero en el título; el error, partido donde haga falta
        LecturaSNMP.objects.filter(pk=self.lec.pk).update(error='No responde.')
        r = self.abre(reverse('escaner:lecturas_snmp'))
        self.assertContains(r, '<span class="text-danger text-break">No responde.</span>', html=True)
        self.assertContains(r, 'Puerta de enlace sin cambiar por él en <a href="'
                               f'{self.s3.get_absolute_url()}" title="Leída 203.0.113.2, VLAN 30; se queda como está '
                               '(sin puerta de enlace, sin VLAN)">203.0.113.0/24</a>: no se ha podido leer y puede '
                               'ser su router.', html=False)
        self.assertContains(r, 'title="No se ha podido leer este equipo y puede ser su router (una de sus direcciones')
        self.assertIn('Puerta de enlace sin cambiar por él', celda(r, 'No responde.'))
        self.assertNotIn('Puerta de enlace', celda(r, '192.0.2.65/26'))
        # uno sin direcciones (nunca leído bien: None; o leído bien sin ninguna, []), con su raya y sin consultar los
        # segmentos
        for direcciones in (None, []):
            with self.subTest(direcciones=direcciones):
                LecturaSNMP.objects.filter(pk=self.lec.pk).update(direcciones=direcciones, puertas_sin_cambiar=[])
                r = self.abre(reverse('escaner:lecturas_snmp'))
                self.assertEqual([(lec.con_segmento, lec.mas_direcciones) for lec in r.context['lecturas']],
                                 [([], 0)])
                self.assertContains(r, '<td class="small"><span class="text-secondary">—</span></td>', html=True)
                self.assertNotContains(r, 'Puerta de enlace sin cambiar')

    def test_la_ficha(self):
        r = self.abre(self.rt.get_absolute_url())
        self.assertContains(r, 'id="lectura-periodica"')
        # todas, con su segmento (la 192.0.2.65/26, en el 192.0.2.0/24: no hay uno más pequeño); la que no cae en
        # ninguno, sin enlace
        self.assertContains(r, f'<a href="{self.s3.get_absolute_url()}" title="Segmento 203.0.113.0/24">'
                               f'203.0.113.1/24</a>', html=True)
        self.assertContains(r, f'<a href="{self.s1.get_absolute_url()}" title="Segmento 192.0.2.0/24: Oficina sur">'
                               f'192.0.2.65/26</a>', html=True)
        self.assertContains(r, '<span title="No cae en ningún segmento de la tabla global">198.51.100.200</span>',
                            html=True)
        self.assertNotContains(r, 'más</a>')
        # lo que no ha cambiado por él, entero
        self.assertContains(r, 'En la última ronda entera no se ha cambiado por este equipo la puerta de enlace de:')
        self.assertContains(r, f'<li><a href="{self.s3.get_absolute_url()}">203.0.113.0/24</a>: leída 203.0.113.2, '
                               'VLAN 30; se queda como está (sin puerta de enlace, sin VLAN); también por '
                               '«rt-sur-2».</li>', html=True)
        self.assertContains(r, 'Por qué: no se ha podido leer este equipo y puede ser su router')

    def test_sin_permiso_para_ver_los_segmentos_ni_las_maquinas(self):
        """Quien ve los perfiles de acceso (y con ellos Lecturas SNMP y la tarjeta de la ficha) pero no los segmentos:
        las direcciones y las redes de lo que no ha cambiado, sin enlace a su segmento y sin su descripción en el
        título, como en el mapa. Antes, un enlace que daba 403 y la descripción de un segmento que no puede ver. Sin
        ver las máquinas, igual: su nombre y «y 2 más», sin enlace a su ficha."""
        def permiso(app, codigo):
            return Permission.objects.get(content_type__app_label=app, codename=codigo)

        LecturaSNMP.objects.filter(pk=self.lec.pk).update(error='No responde.')
        usuario = get_user_model().objects.create_user('solo.perfiles', '', None)
        usuario.user_permissions.add(permiso('descubrimiento', 'view_perfilacceso'))
        self.client.force_login(usuario)
        r = self.abre(reverse('escaner:lecturas_snmp'))
        html = r.content.decode()
        self.assertIn('<span class="text-nowrap">192.0.2.1/24</span>', celda(r, '192.0.2.65/26'))
        self.assertNotIn('Oficina sur', html)
        for s in (self.s1, self.s2, self.s3):
            self.assertNotIn(s.get_absolute_url(), html)
        self.assertContains(r, 'Puerta de enlace sin cambiar por él en 203.0.113.0/24: no se ha podido leer')
        self.assertNotIn(self.rt.get_absolute_url(), html)
        self.assertContains(r, '<span class="text-secondary text-nowrap">y 2 más</span>', html=True)
        # con las máquinas, su ficha: la tarjeta, igual, sin los segmentos
        usuario.user_permissions.add(permiso('maquinas', 'view_maquina'))
        r = self.abre(reverse('escaner:lecturas_snmp'))
        self.assertContains(r, f'<a href="{self.rt.get_absolute_url()}">rt-sur</a>', html=True)
        r = self.abre(self.rt.get_absolute_url())
        html = r.content.decode()
        self.assertContains(r, 'id="lectura-periodica"')
        self.assertContains(r, '203.0.113.1/24')
        self.assertNotIn('Oficina sur', html)
        for s in (self.s1, self.s2, self.s3):
            self.assertNotIn(s.get_absolute_url(), html)
        self.assertContains(r, '<li>203.0.113.0/24: leída 203.0.113.2, VLAN 30; se queda como está (sin puerta de '
                               'enlace, sin VLAN); también por «rt-sur-2».</li>', html=True)
        # y con los segmentos, sus enlaces (como el administrador)
        usuario.user_permissions.add(permiso('red', 'view_segmento'))
        r = self.abre(self.rt.get_absolute_url())
        self.assertContains(r, f'<a href="{self.s1.get_absolute_url()}" title="Segmento 192.0.2.0/24: Oficina sur">'
                               f'192.0.2.65/26</a>', html=True)
        self.assertContains(r, f'<li><a href="{self.s3.get_absolute_url()}">203.0.113.0/24</a>:')

    def test_si_no_enruta(self):
        """Si su última lectura buena dice que no enruta, «(no enruta)» tras sus direcciones, en la lista y en la ficha:
        no cuentan para la puerta de enlace de los segmentos. Si enruta o no se sabe, nada."""
        nota = ('<span class="text-secondary text-nowrap" title="Su última lectura buena dice que no enruta '
                '(ipForwarding): sus direcciones no cuentan para la puerta de enlace de los segmentos">(no enruta)'
                '</span>')
        for enruta in (False, True, None):
            LecturaSNMP.objects.filter(pk=self.lec.pk).update(enruta=enruta)
            for url in (reverse('escaner:lecturas_snmp'), self.rt.get_absolute_url()):
                with self.subTest(enruta=enruta, url=url):
                    r = self.abre(url)
                    if enruta is False:
                        self.assertContains(r, nota, count=1, html=True)
                    else:
                        self.assertNotContains(r, 'no enruta')
        # sin direcciones, tampoco
        LecturaSNMP.objects.filter(pk=self.lec.pk).update(enruta=False, direcciones=[])
        self.assertNotContains(self.abre(reverse('escaner:lecturas_snmp')), 'no enruta')

    def test_la_descarga(self):
        url = reverse('escaner:lecturas_snmp_exportar') + '?formato=csv'
        filas = list(csv.reader(io.StringIO(self.abre(url).content.decode('utf-8-sig')), delimiter=';'))
        self.assertEqual(filas[0][-3:], ['Cómo', 'Direcciones', 'Puerta de enlace sin cambiar'])
        fila = next(f for f in filas[1:] if f[0] == 'rt-sur')
        self.assertEqual(fila[-2], '192.0.2.1/24, 198.51.100.1/25, 192.0.2.65/26, 203.0.113.1/24, 198.51.100.200')
        # lo que no ha cambiado por él, como en la lista: solo si su última lectura ha fallado (no junto a «Bien»)
        self.assertEqual((fila[4], fila[-1]), ('Bien', ''))
        LecturaSNMP.objects.filter(pk=self.lec.pk).update(error='No responde.')
        filas = list(csv.reader(io.StringIO(self.abre(url).content.decode('utf-8-sig')), delimiter=';'))
        fila = next(f for f in filas[1:] if f[0] == 'rt-sur')
        self.assertTrue(fila[-1].startswith('203.0.113.0/24: no se ha podido leer este equipo y puede ser su router'))

    def test_las_consultas_no_crecen(self):
        def crea(desde, hasta):
            for n in range(desde, hasta):
                m = Maquina.objects.create(nombre=f'rt-{n:02d}', categoria=self.router, perfil_de_acceso=self.d.perfil)
                LecturaSNMP.objects.create(
                    maquina=m, perfil=self.d.perfil, ultima=self.ahora, ultima_buena=self.ahora, error='No responde.',
                    direcciones=[f'192.0.2.{n + 10}/24', f'198.51.100.{n + 10}/25', f'203.0.113.{n + 10}/24',
                                 f'198.51.100.{n + 150}'],
                    puertas_sin_cambiar=[frenado(self.s1), frenado(self.s2, '198.51.100.1', 20, SIN_SUS_DIRECCIONES)])

        lista, exportar = reverse('escaner:lecturas_snmp'), reverse('escaner:lecturas_snmp_exportar')
        self.no_crecen([lista, exportar + '?formato=csv', self.d.perfil.get_absolute_url()], crea, n=6)

    def test_la_ficha_hace_las_mismas_consultas_con_muchas_direcciones(self):
        cuantas = []
        for n in (1, 40):
            LecturaSNMP.objects.filter(pk=self.lec.pk).update(
                direcciones=[f'192.0.2.{i}/24' for i in range(1, n + 1)],
                puertas_sin_cambiar=[frenado(self.s3)] * n)
            cuantas.append(self.consultas(self.rt.get_absolute_url()))
        self.assertEqual(cuantas[0], cuantas[1])
