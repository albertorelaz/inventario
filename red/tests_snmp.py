"""
Pruebas de la puerta de enlace y la VLAN de los segmentos leídas por SNMP (red/snmp.puertas_de_enlace), con Lecturas
hechas a mano (las direcciones y las interfaces que daría el lector) y routers inventados.
"""
import ipaddress
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from escaner.snmp import lectura as L
from escaner.snmp import ronda
from maquinas.models import CategoriaMaquina, Maquina
from nucleo.historial import eventos

from .models import VRF, Segmento
from .snmp import puertas_de_enlace


def red(texto, **datos):
    return Segmento.objects.create(red=ipaddress.ip_network(texto), **datos)


def lectura(*direcciones, interfaces=()):
    """direcciones = (ip, prefijo, ifIndex); interfaces = Interfaz."""
    return L.Lectura(L.Sistema(), interfaces={i.indice: i for i in interfaces},
                     direcciones=[L.DireccionPropia(ip, prefijo, indice) for ip, prefijo, indice in direcciones])


class PuertasDeEnlace(TestCase):
    @classmethod
    def setUpTestData(cls):
        router = CategoriaMaquina.objects.get(nombre='Router')
        cls.rt1 = Maquina.objects.create(nombre='rt-sede', categoria=router)
        cls.rt2 = Maquina.objects.create(nombre='rt-sede-2', categoria=router)

    def setUp(self):
        self.ahora = timezone.now()

    def tres_svi(self):
        return lectura(('10.0.10.1', 24, 10), ('10.0.20.1', 24, 20), ('10.0.30.254', 24, 30), ('192.0.2.1', 32, 99),
                       interfaces=[L.Interfaz(10, 'Vlan10', tipo=53), L.Interfaz(20, 'Vlan20', tipo=53),
                                   L.Interfaz(30, 'Vlanif30', tipo=53), L.Interfaz(99, 'Loopback0', tipo=24)])

    def test_un_router_con_tres_svi(self):
        s10, s20, s30 = red('10.0.10.0/24'), red('10.0.20.0/24', vlan=99), red('10.0.30.0/24')
        r = puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora)
        datos = {str(s.red): (str(s.puerta_enlace), s.vlan) for s in Segmento.objects.all()}
        self.assertEqual(datos, {'10.0.10.0/24': ('10.0.10.1/24', 10), '10.0.20.0/24': ('10.0.20.1/24', 20),
                                 '10.0.30.0/24': ('10.0.30.254/24', 30)})
        self.assertEqual(len(r.cambiados), 3)
        # con historial: firmado SNMP y con lo que había antes
        evento = eventos(Segmento.objects.get(pk=s20.pk))[0]
        self.assertEqual((evento['quien'], evento['motivo']),
                         ('SNMP', 'Leída en «rt-sede» (antes sin puerta de enlace, VLAN 99).'))
        # la segunda vez, nada
        r = puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora)
        self.assertEqual((r.cambiados, r.texto()), ([], ''))
        self.assertEqual(len(eventos(Segmento.objects.get(pk=s10.pk))), 2)       # el alta y el cambio

    def test_lo_escrito_a_mano_se_pisa(self):
        s = red('10.0.10.0/24', puerta_enlace=ipaddress.ip_interface('10.0.10.254/24'), vlan=110)
        puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora)
        s.refresh_from_db()
        self.assertEqual((str(s.puerta_enlace), s.vlan), ('10.0.10.1/24', 10))
        self.assertEqual(eventos(s)[0]['motivo'], 'Leída en «rt-sede» (antes 10.0.10.254, VLAN 110).')

    def test_la_vlan_de_un_puerto_de_acceso_y_sin_vlan_se_queda_la_que_hay(self):
        s1, s2 = red('10.0.40.0/24'), red('10.0.50.0/24', vlan=50)
        lec = lectura(('10.0.40.1', 24, 1), ('10.0.50.1', 24, 2),
                      interfaces=[L.Interfaz(1, 'ge-0/0/1', tipo=6, modo='acceso', vlan_acceso=40),
                                  L.Interfaz(2, 'ge-0/0/2', tipo=6)])
        puertas_de_enlace([(self.rt1, lec)], self.ahora)
        s1.refresh_from_db()
        s2.refresh_from_db()
        self.assertEqual((str(s1.puerta_enlace), s1.vlan), ('10.0.40.1/24', 40))
        self.assertEqual((str(s2.puerta_enlace), s2.vlan), ('10.0.50.1/24', 50))

    def test_dos_routers_en_el_mismo_segmento_no_cambian_nada(self):
        s = red('10.0.10.0/24', puerta_enlace=ipaddress.ip_interface('10.0.10.254/24'))
        r = puertas_de_enlace([(self.rt1, lectura(('10.0.10.2', 24, None))),
                               (self.rt2, lectura(('10.0.10.3', 24, None)))], self.ahora)
        s.refresh_from_db()
        self.assertEqual(str(s.puerta_enlace), '10.0.10.254/24')
        self.assertEqual(r.varias, [(s, ['10.0.10.2', '10.0.10.3'])])
        self.assertIn('2 routers candidatos (10.0.10.2, 10.0.10.3)', r.texto())
        self.assertEqual(len(eventos(s)), 1)

    def test_la_misma_ip_en_dos_equipos_es_una_sola_candidata(self):
        s = red('10.0.10.0/24')
        puertas_de_enlace([(self.rt1, lectura(('10.0.10.1', 24, None))),
                           (self.rt2, lectura(('10.0.10.1', 24, None)))], self.ahora)
        s.refresh_from_db()
        self.assertEqual(str(s.puerta_enlace), '10.0.10.1/24')
        self.assertEqual(eventos(s)[0]['motivo'], 'Leída en «rt-sede», «rt-sede-2» (antes sin puerta de enlace, '
                                                  'sin VLAN).')

    def test_un_contenedor_una_vrf_y_otro_prefijo_no_se_tocan(self):
        contenedor = red('10.1.0.0/16')
        red('10.1.5.0/24')
        con_vrf = red('10.0.10.0/24', vrf=VRF.objects.create(nombre='Gestión'))
        otro_prefijo = red('10.0.60.0/24')
        r = puertas_de_enlace([(self.rt1, lectura(('10.1.0.1', 16, None), ('10.0.10.1', 24, None),
                                                  ('10.0.60.1', 25, None), ('10.0.70.1', None, None)))], self.ahora)
        self.assertEqual((r.cambiados, r.varias), ([], []))
        for s in (contenedor, con_vrf, otro_prefijo):
            s.refresh_from_db()
            self.assertIsNone(s.puerta_enlace)
            self.assertIsNone(s.vlan)


@override_settings(INVENTARIO_CLAVE_CIFRADO='clave-del-servidor-para-las-pruebas-1')
class EnLaRonda(TestCase):
    """La ronda entera pone las puertas de enlace con lo leído; la de un equipo suelto, no."""

    @classmethod
    def setUpTestData(cls):
        from descubrimiento.models import PerfilAcceso
        cls.rt = Maquina.objects.create(nombre='rt-sede', categoria=CategoriaMaquina.objects.get(nombre='Router'))
        with override_settings(INVENTARIO_CLAVE_CIFRADO='clave-del-servidor-para-las-pruebas-1'):
            cls.perfil = PerfilAcceso(nombre='Routers', tipo='snmp_v2c')
            cls.perfil.pon('comunidad', 'comunidad-de-prueba-1')
            cls.perfil.save()
        cls.s = red('10.0.10.0/24')

    def ejecuta(self, **opciones):
        lec = lectura(('10.0.10.1', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)])

        async def lector(host, credenciales, **partes):
            return lec

        with mock.patch.object(ronda, 'perfil_de', lambda m: self.perfil), \
                mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk=self.rt.pk)):
            la_ronda = ronda.Ronda(lector=lector)
            la_ronda.ejecuta(**opciones)
        self.s.refresh_from_db()
        return la_ronda

    def test_un_equipo_suelto_no_las_toca(self):
        la_ronda = self.ejecuta(maquinas=[self.rt])
        self.assertIsNone(la_ronda.puertas)
        self.assertIsNone(self.s.puerta_enlace)

    def test_la_ronda_entera(self):
        la_ronda = self.ejecuta()
        self.assertEqual((str(self.s.puerta_enlace), self.s.vlan), ('10.0.10.1/24', 10))
        self.assertEqual(len(la_ronda.puertas.cambiados), 1)

    def test_si_un_router_no_se_lee_no_las_toca(self):
        """Dos routers con HSRP o VRRP en el mismo segmento: si uno no se lee en una ronda, el otro no pasa por ser
        el único (su IP no se pone de puerta de enlace)."""
        from escaner.snmp import cliente
        rt2 = Maquina.objects.create(nombre='rt-sede-2', categoria=self.rt.categoria)
        lec = lectura(('10.0.10.2', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)])

        async def lector(host, credenciales, **partes):
            if host == 'rt-sede-2':
                raise cliente.ErrorSNMP('no responde')
            return lec

        with mock.patch.object(ronda, 'perfil_de', lambda m: self.perfil), \
                mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk__in=[self.rt.pk, rt2.pk])):
            la_ronda = ronda.Ronda(lector=lector)
            la_ronda.ejecuta()
        self.s.refresh_from_db()
        self.assertIsNone(self.s.puerta_enlace)
        self.assertEqual(la_ronda.puertas.cambiados, [])
        self.assertIn('no se ha podido leer «rt-sede-2»', la_ronda.puertas.texto())
        # con los dos leídos (cada uno con su IP), tampoco: son dos candidatas
        lec2 = lectura(('10.0.10.3', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)])

        async def lector_bien(host, credenciales, **partes):
            return lec2 if host == 'rt-sede-2' else lec

        with mock.patch.object(ronda, 'perfil_de', lambda m: self.perfil), \
                mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk__in=[self.rt.pk, rt2.pk])):
            la_ronda = ronda.Ronda(lector=lector_bien)
            la_ronda.ejecuta()
        self.s.refresh_from_db()
        self.assertIsNone(self.s.puerta_enlace)
        self.assertEqual(len(la_ronda.puertas.varias), 1)
