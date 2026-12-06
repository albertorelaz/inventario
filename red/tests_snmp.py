"""
Pruebas de la puerta de enlace y la VLAN de los segmentos leídas por SNMP (red/snmp.puertas_de_enlace), con Lecturas
hechas a mano (las direcciones y las interfaces que daría el lector) y routers inventados. Con un equipo de red sin
leer, solo no cambian los segmentos de los que puede ser el router (por sus IPs del inventario y las direcciones de su
última lectura buena).
"""
import ipaddress
from datetime import timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from escaner.models import LecturaSNMP
from escaner.snmp import cliente, ronda
from escaner.snmp import lectura as L
from maquinas.models import CategoriaMaquina, Maquina
from nucleo.historial import eventos

from .models import VRF, DireccionIP, Segmento
from .snmp import PUEDE_SER_SU_ROUTER, SIN_SUS_DIRECCIONES, direcciones_conocidas, puertas_de_enlace


def red(texto, **datos):
    return Segmento.objects.create(red=ipaddress.ip_network(texto), **datos)


def ip(texto):
    return ipaddress.ip_interface(texto)


def lectura(*direcciones, interfaces=(), enruta=True):
    """direcciones = (ip, prefijo, ifIndex); interfaces = Interfaz. Un router: enruta (solo cuentan los que enrutan),
    salvo que se diga otra cosa."""
    return L.Lectura(L.Sistema(), interfaces={i.indice: i for i in interfaces},
                     direcciones=[L.DireccionPropia(ip, prefijo, indice) for ip, prefijo, indice in direcciones],
                     enruta=enruta)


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

    def test_uno_sin_leer_solo_frena_los_segmentos_de_los_que_puede_ser_el_router(self):
        """rt-sede-2 y rt-sede-3 no se han podido leer: no cambian el 10.0.10.0/24 (una IP del inventario de rt-sede-2)
        ni el 10.0.20.0/24 (una dirección de la última lectura buena de rt-sede-3); el 10.0.30.0/24, sí. El 10.0.50.0/24
        (otra IP de rt-sede-2) no tenía nada leído que poner: no sale."""
        rt3 = Maquina.objects.create(nombre='rt-sede-3', categoria=self.rt1.categoria)
        s10, s20, s30, s50 = red('10.0.10.0/24'), red('10.0.20.0/24'), red('10.0.30.0/24'), red('10.0.50.0/24')
        DireccionIP.objects.create(direccion=ip('10.0.10.2/24'), maquina=self.rt2)
        DireccionIP.objects.create(direccion=ip('10.0.50.2/24'), maquina=self.rt2)
        LecturaSNMP.objects.create(maquina=rt3, ultima=self.ahora, error='No responde.',
                                   direcciones=['10.0.20.3/24', '198.51.100.7'])
        r = puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora, sin_leer=[self.rt2, rt3])
        datos = {str(s.red): s.puerta_enlace and str(s.puerta_enlace) for s in Segmento.objects.all()}
        self.assertEqual(datos, {'10.0.10.0/24': None, '10.0.20.0/24': None, '10.0.30.0/24': '10.0.30.254/24',
                                 '10.0.50.0/24': None})
        self.assertEqual(r.saltados, [(s10, [self.rt2]), (s20, [rt3])])
        self.assertEqual((len(r.cambiados), r.sin_direcciones), (1, []))
        self.assertEqual(r.lineas(), [
            'No se cambia la puerta de enlace de 10.0.10.0/24: no se ha podido leer «rt-sede-2», que puede ser su '
            'router.',
            'No se cambia la puerta de enlace de 10.0.20.0/24: no se ha podido leer «rt-sede-3», que puede ser su '
            'router.',
            'De «rt-sede-2» (sin leer) solo se saben sus IPs del inventario: solo se dejan sin cambiar los segmentos '
            'de esas IPs. Si comparte otro con otro router (HSRP o VRRP), registra en su máquina su IP en ese '
            'segmento.',
            'Puerta de enlace o VLAN leída en 1 segmento.'])
        self.assertEqual((r.solo_inventario, r.recien_leidos), ([self.rt2], []))
        self.assertEqual(len(eventos(Segmento.objects.get(pk=s10.pk))), 1)       # solo el alta
        self.assertNotIn(s50, [s for s, _ in r.saltados])

    def test_varios_sin_leer_y_su_puerta_de_enlace(self):
        """Los dos sin leer pueden ser el router de los dos segmentos: una línea para los dos. Una puerta de enlace
        que es suya también frena, aunque esté fuera del segmento (de antes de que el formulario lo comprobara)."""
        rt3 = Maquina.objects.create(nombre='rt-sede-3', categoria=self.rt1.categoria)
        s10, s20, s30 = red('10.0.10.0/24'), red('10.0.20.0/24'), red('10.0.30.0/24')
        Segmento.objects.filter(pk=s30.pk).update(puerta_enlace=ip('198.51.100.30/24'))
        DireccionIP.objects.create(direccion=ip('10.0.10.2/24'), maquina=self.rt2)
        DireccionIP.objects.create(direccion=ip('10.0.20.2/24'), maquina=self.rt2)
        LecturaSNMP.objects.create(maquina=rt3, ultima=self.ahora, error='No responde.',
                                   direcciones=['10.0.10.3/24', '10.0.20.3/24', '198.51.100.30'])
        r = puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora, sin_leer=[self.rt2, rt3])
        self.assertEqual(r.saltados, [(s10, [self.rt2, rt3]), (s20, [self.rt2, rt3]), (s30, [rt3])])
        self.assertEqual(r.cambiados, [])
        self.assertIn('No se cambia la puerta de enlace de 10.0.10.0/24 y 10.0.20.0/24: no se han podido leer '
                      '«rt-sede-2» y «rt-sede-3», que pueden ser su router.', r.texto())
        self.assertIn('No se cambia la puerta de enlace de 10.0.30.0/24: no se ha podido leer «rt-sede-3»', r.texto())
        # lo de cada uno, para su LecturaSNMP: el segmento, lo leído que no se ha puesto, lo que tiene y quién más lo
        # ha frenado; el leído no frena nada
        por_maquina = r.por_maquina()
        self.assertEqual(por_maquina[self.rt2.pk], [
            {'segmento': s10.pk, 'red': '10.0.10.0/24', 'leida': '10.0.10.1', 'vlan': 10,
             'tiene': 'sin puerta de enlace, sin VLAN', 'porque': PUEDE_SER_SU_ROUTER, 'con': ['«rt-sede-3»']},
            {'segmento': s20.pk, 'red': '10.0.20.0/24', 'leida': '10.0.20.1', 'vlan': 20,
             'tiene': 'sin puerta de enlace, sin VLAN', 'porque': PUEDE_SER_SU_ROUTER, 'con': ['«rt-sede-3»']}])
        self.assertEqual([(p['red'], p['leida'], p['tiene'], p['con']) for p in por_maquina[rt3.pk]], [
            ('10.0.10.0/24', '10.0.10.1', 'sin puerta de enlace, sin VLAN', ['«rt-sede-2»']),
            ('10.0.20.0/24', '10.0.20.1', 'sin puerta de enlace, sin VLAN', ['«rt-sede-2»']),
            ('10.0.30.0/24', '10.0.30.254', '198.51.100.30, sin VLAN', [])])
        self.assertNotIn(self.rt1.pk, por_maquina)

    def test_uno_sin_leer_y_sin_ninguna_direccion_no_frena_nada(self):
        """De rt-sede-2 no se sabe ninguna dirección (ni en el inventario ni de una lectura buena: solo una IPv6 y una
        lectura sin direcciones): no se sabe de qué segmentos puede ser el router y no frena ninguno; el resultado lo
        dice."""
        s10 = red('10.0.10.0/24')
        DireccionIP.objects.create(direccion=ip('2001:db8::2/64'), maquina=self.rt2)
        LecturaSNMP.objects.create(maquina=self.rt2, ultima=self.ahora, error='No responde.')
        self.assertEqual(direcciones_conocidas([self.rt2, self.rt1]), {self.rt2.pk: set(), self.rt1.pk: set()})
        r = puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora, sin_leer=[self.rt2])
        s10.refresh_from_db()
        self.assertEqual(str(s10.puerta_enlace), '10.0.10.1/24')
        self.assertEqual((r.saltados, r.sin_direcciones), ([], [self.rt2]))
        self.assertIn('No se ha podido leer «rt-sede-2» y no se sabe ninguna de sus direcciones (ni en el inventario '
                      'ni de una lectura buena): no se sabe de qué segmentos puede ser el router y no se deja sin '
                      'cambiar ninguno.', r.texto())
        # sin nada que poner, también lo dice
        r = puertas_de_enlace([], self.ahora, sin_leer=[self.rt2])
        self.assertIn('no se sabe ninguna de sus direcciones', r.texto())

    def hsrp(self, ultima_buena):
        """rt-sede (leído) y rt-sede-2 (sin leer) con HSRP en el 10.99.10.0/24, con la IP virtual escrita a mano: de
        rt-sede-2 solo se sabe su IP de gestión del inventario, y su última lectura buena (de ultima_buena) no guardó
        sus direcciones (como las de antes de que se guardaran)."""
        gestion, s10, s20 = (red('10.99.0.0/24'), red('10.99.10.0/24', puerta_enlace=ip('10.99.10.1/24')),
                             red('10.99.20.0/24'))
        DireccionIP.objects.create(direccion=ip('10.99.0.3/24'), maquina=self.rt2)
        LecturaSNMP.objects.create(maquina=self.rt2, ultima=self.ahora, error='No responde.', ultima_buena=ultima_buena)
        leido = lectura(('10.99.0.2', 24, None), ('10.99.10.2', 24, None), ('10.99.20.2', 24, None))
        r = puertas_de_enlace([(self.rt1, leido)], self.ahora, sin_leer=[self.rt2])
        return r, *(Segmento.objects.get(pk=s.pk) for s in (gestion, s10, s20))

    def test_uno_leido_hace_poco_sin_sus_direcciones_no_deja_cambiar_una_puerta_por_otra(self):
        """Justo después de actualizar, las lecturas buenas de antes no tienen sus direcciones: de rt-sede-2 solo se
        sabe su IP de gestión. Mientras no se lea bien (y hasta una semana después de su última lectura buena), la IP
        virtual del 10.99.10.0/24 no pasa a la de rt-sede-2... ni a la de rt-sede: se queda; la vacía del 10.99.20.0/24
        sí se pone. El resultado dice cuáles y por qué."""
        r, gestion, s10, s20 = self.hsrp(self.ahora - timedelta(days=1))
        self.assertEqual((gestion.puerta_enlace, str(s10.puerta_enlace), str(s20.puerta_enlace)),
                         (None, '10.99.10.1/24', '10.99.20.2/24'))
        self.assertEqual((r.saltados, r.sin_reemplazar, r.recien_leidos), ([(gestion, [self.rt2])], [(s10, [self.rt2])],
                                                                          [self.rt2]))
        self.assertEqual((r.solo_inventario, r.sin_direcciones), ([], []))
        self.assertEqual(r.lineas(), [
            'No se cambia la puerta de enlace de 10.99.0.0/24: no se ha podido leer «rt-sede-2», que puede ser su '
            'router.',
            'No se cambia por otra la puerta de enlace de 10.99.10.0/24: no se ha podido leer «rt-sede-2», que puede '
            'ser su router, y no se saben aún sus direcciones.',
            'De «rt-sede-2» no se saben aún sus direcciones (su última lectura buena no las guardó): hasta que se lea '
            'bien una vez, o pasen 7 días desde esa lectura, no se cambia por otra ninguna puerta de enlace ya puesta; '
            'las vacías sí se ponen.',
            'Puerta de enlace o VLAN leída en 1 segmento.'])
        # para su LecturaSNMP, cada segmento con su porqué
        self.assertEqual([(p['red'], p['leida'], p['vlan'], p['tiene'], p['porque'])
                          for p in r.por_maquina()[self.rt2.pk]], [
            ('10.99.0.0/24', '10.99.0.2', None, 'sin puerta de enlace, sin VLAN', PUEDE_SER_SU_ROUTER),
            ('10.99.10.0/24', '10.99.10.2', None, '10.99.10.1, sin VLAN', SIN_SUS_DIRECCIONES)])

    def test_uno_leido_bien_sin_ninguna_direccion_cuenta_como_los_demas(self):
        """rt-sede-2 se leyó bien ayer y no tenía ninguna dirección ([]: un switch solo de nivel 2, o uno cuya lectura
        no las dice): se sabe que no es el router de nadie. Sin leer, frena solo el segmento de su IP del inventario,
        como los demás: ni sale como «no se saben aún sus direcciones» (no hay nada que esperar), ni deja sin cambiar
        las puertas de enlace ya puestas de los demás segmentos."""
        gestion, s10 = red('10.99.0.0/24'), red('10.99.10.0/24', puerta_enlace=ip('10.99.10.1/24'))
        DireccionIP.objects.create(direccion=ip('10.99.0.3/24'), maquina=self.rt2)
        LecturaSNMP.objects.create(maquina=self.rt2, ultima=self.ahora, error='No responde.',
                                   ultima_buena=self.ahora - timedelta(days=1), direcciones=[])
        leido = lectura(('10.99.0.2', 24, None), ('10.99.10.2', 24, None))
        r = puertas_de_enlace([(self.rt1, leido)], self.ahora, sin_leer=[self.rt2])
        self.assertEqual(str(Segmento.objects.get(pk=s10.pk).puerta_enlace), '10.99.10.2/24')
        self.assertEqual((r.saltados, r.sin_reemplazar, r.recien_leidos), ([(gestion, [self.rt2])], [], []))
        self.assertNotIn('no se saben aún', r.texto())

    def test_pasado_el_plazo_solo_sus_ips_del_inventario(self):
        """Con su última lectura buena de hace más de una semana (o ninguna), rt-sede-2 frena solo el segmento de su IP
        del inventario: no frena para siempre las puertas de enlace de todos. El resultado dice qué hacer."""
        r, gestion, s10, s20 = self.hsrp(self.ahora - timedelta(days=8))
        self.assertEqual((gestion.puerta_enlace, str(s10.puerta_enlace), str(s20.puerta_enlace)),
                         (None, '10.99.10.2/24', '10.99.20.2/24'))
        self.assertEqual((r.saltados, r.sin_reemplazar, r.recien_leidos, r.solo_inventario),
                         ([(gestion, [self.rt2])], [], [], [self.rt2]))
        self.assertIn('De «rt-sede-2» (sin leer) solo se saben sus IPs del inventario', r.texto())

    def test_lo_que_no_cambiaria_no_sale(self):
        """Un segmento que ya tiene lo leído no sale como dejado sin cambiar, aunque un equipo sin leer pueda ser su
        router: no se ha dejado nada sin cambiar."""
        s10 = red('10.0.10.0/24', puerta_enlace=ip('10.0.10.1/24'), vlan=10)
        DireccionIP.objects.create(direccion=ip('10.0.10.2/24'), maquina=self.rt2)
        LecturaSNMP.objects.create(maquina=self.rt2, ultima=self.ahora, error='No responde.',
                                   ultima_buena=self.ahora - timedelta(days=1), direcciones=['10.0.10.2/24'])
        r = puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora, sin_leer=[self.rt2])
        self.assertEqual((r.saltados, r.sin_reemplazar), ([], []))
        self.assertNotIn('10.0.10.0/24', r.texto())
        self.assertEqual(len(eventos(Segmento.objects.get(pk=s10.pk))), 1)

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

    def switch(self):
        return Maquina.objects.create(nombre='sw-planta1', categoria=CategoriaMaquina.objects.get(nombre='Switch'))

    def test_solo_cuentan_los_que_enrutan(self):
        """La IP de gestión de un switch que no enruta (ipForwarding 2) no es la puerta de enlace de su segmento, aunque
        sea la única leída en él, ni otra candidata junto a la del router. Las de uno que no dice si enruta, tampoco:
        su segmento se queda como esté, y el resultado lo dice."""
        sw, rt3 = self.switch(), Maquina.objects.create(nombre='rt-sede-3', categoria=self.rt1.categoria)
        red('10.0.10.0/24')
        red('10.0.40.0/24', puerta_enlace=ip('10.0.40.254/24'))
        red('10.0.50.0/24')
        r = puertas_de_enlace([(self.rt1, lectura(('10.0.10.1', 24, None))),
                               (sw, lectura(('10.0.10.5', 24, None), ('10.0.50.5', 24, None), enruta=False)),
                               (rt3, lectura(('10.0.40.1', 24, None), enruta=None))], self.ahora)
        datos = {str(s.red): s.puerta_enlace and str(s.puerta_enlace) for s in Segmento.objects.all()}
        self.assertEqual(datos, {'10.0.10.0/24': '10.0.10.1/24', '10.0.40.0/24': '10.0.40.254/24',
                                 '10.0.50.0/24': None})
        self.assertEqual((r.varias, r.enrutan, r.no_enrutan, r.sin_saber_si_enrutan), ([], [self.rt1], [sw], [rt3]))
        self.assertEqual(r.lineas(), [
            'Puerta de enlace o VLAN leída en 1 segmento.',
            'No se sabe si enruta «rt-sede-3» (no lo dice por SNMP: ipForwarding de IP-MIB): sus direcciones no '
            'cuentan para las puertas de enlace.'])
        # sin ninguno que enrute, nada (y lo mismo se dice)
        r = puertas_de_enlace([(rt3, lectura(('10.0.40.1', 24, None), enruta=None))], self.ahora)
        self.assertEqual((r.cambiados, r.sin_saber_si_enrutan), ([], [rt3]))
        self.assertIn('No se sabe si enruta «rt-sede-3»', r.texto())

    def test_uno_sin_leer_que_no_enrutaba_no_frena(self):
        """rt-sede-2 no se ha podido leer, pero su última lectura buena dijo que no enruta: no es el router de nadie y
        no frena nada, aunque tenga una IP en el segmento. Si no lo dijo (o es de antes de guardarlo), frena como
        los demás."""
        s10 = red('10.0.10.0/24')
        DireccionIP.objects.create(direccion=ip('10.0.10.2/24'), maquina=self.rt2)
        lec = LecturaSNMP.objects.create(maquina=self.rt2, ultima=self.ahora, error='No responde.', enruta=False,
                                         ultima_buena=self.ahora - timedelta(days=1), direcciones=['10.0.10.2/24'])
        for enruta, saltados in ((False, []), (None, [(s10, [self.rt2])]), (True, [(s10, [self.rt2])])):
            with self.subTest(enruta=enruta):
                LecturaSNMP.objects.filter(pk=lec.pk).update(enruta=enruta)
                r = puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora, sin_leer=[self.rt2], guardar=False)
                self.assertEqual((r.saltados, r.no_enrutan_sin_leer), (saltados, [] if saltados else [self.rt2]))
                self.assertEqual(len(r.cambiados), 0 if saltados else 1)
        # y de verdad, sin decir nada de él
        LecturaSNMP.objects.filter(pk=lec.pk).update(enruta=False)
        r = puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora, sin_leer=[self.rt2])
        self.assertEqual(str(Segmento.objects.get(pk=s10.pk).puerta_enlace), '10.0.10.1/24')
        self.assertNotIn('rt-sede-2', r.texto())

    def test_simulado_dice_lo_que_cambiaria_sin_tocar_nada(self):
        """guardar=False (lee_snmp --simular): lo mismo, sin guardar nada ni dejar historial. El resultado dice,
        segmento a segmento, lo que cambiaría, y al final qué equipos cuentan."""
        s10 = red('10.0.10.0/24', vlan=99)
        red('10.0.20.0/24', puerta_enlace=ip('10.0.20.254/24'))
        red('10.0.30.0/24', puerta_enlace=ip('10.0.30.254/24'), vlan=30)        # ya como lo leído: no sale
        antes = {s.pk: (s.puerta_enlace, s.vlan) for s in Segmento.objects.all()}
        r = puertas_de_enlace([(self.rt1, self.tres_svi()),
                               (self.switch(), lectura(('10.0.10.5', 24, None), enruta=False))],
                              self.ahora, guardar=False)
        self.assertEqual({s.pk: (s.puerta_enlace, s.vlan) for s in Segmento.objects.all()}, antes)
        self.assertEqual(len(eventos(Segmento.objects.get(pk=s10.pk))), 1)       # solo el alta
        self.assertTrue(r.simulado)
        self.assertEqual(r.lineas(), [
            'Puertas de enlace (simulado, no se guarda nada): cambiaría la puerta de enlace o la VLAN de 2 segmentos.',
            '10.0.10.0/24: pasaría a 10.0.10.1, VLAN 10. Leída en «rt-sede» (antes sin puerta de enlace, VLAN 99).',
            '10.0.20.0/24: pasaría a 10.0.20.1, VLAN 20. Leída en «rt-sede» (antes 10.0.20.254, sin VLAN).',
            'Cuentan las direcciones de «rt-sede», que enruta; no cuentan las de 1 equipo que no enruta.'])
        # lo que no se podría guardar, también (sin tocar la base)
        with mock.patch.object(Segmento, 'full_clean', side_effect=ValidationError('no vale')):
            r = puertas_de_enlace([(self.rt1, self.tres_svi())], self.ahora, guardar=False)
        self.assertEqual(r.cambiados, [])
        self.assertIn('10.0.10.0/24: no se podría guardar su puerta de enlace (no vale).', r.lineas())
        # sin nada que cambiar ni nadie que enrute, también lo dice
        self.assertEqual(puertas_de_enlace([], self.ahora, guardar=False).lineas(), [
            'Puertas de enlace (simulado, no se guarda nada): no cambiaría la puerta de enlace ni la VLAN de ningún '
            'segmento.',
            'Ningún equipo leído con direcciones dice que enruta: no cuenta ninguno.'])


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

    def ejecuta(self, simular=False, **opciones):
        lec = lectura(('10.0.10.1', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)])

        async def lector(host, credenciales, **partes):
            return lec

        with mock.patch.object(ronda, 'perfil_de', lambda m: self.perfil), \
                mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk=self.rt.pk)):
            la_ronda = ronda.Ronda(lector=lector, simular=simular)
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
        self.assertIs(LecturaSNMP.objects.get(maquina=self.rt).enruta, True)

    def test_simulando_dice_lo_que_cambiaria(self):
        """lee_snmp --simular de la ronda entera: lo que cambiaría, sin guardar nada; de un equipo suelto, nada (como
        sin simular)."""
        la_ronda = self.ejecuta(simular=True)
        self.assertIsNone(self.s.puerta_enlace)
        self.assertFalse(LecturaSNMP.objects.exists())
        self.assertEqual(la_ronda.puertas.lineas(), [
            'Puertas de enlace (simulado, no se guarda nada): cambiaría la puerta de enlace o la VLAN de 1 segmento.',
            '10.0.10.0/24: pasaría a 10.0.10.1, VLAN 10. Leída en «rt-sede» (antes sin puerta de enlace, sin VLAN).',
            'Cuentan las direcciones de «rt-sede», que enruta.'])
        self.assertEqual(len(eventos(self.s)), 1)        # solo el alta
        self.assertIsNone(self.ejecuta(simular=True, maquinas=[self.rt]).puertas)

    def con_dos(self, rt2, leidas):
        """La ronda entera de rt-sede y rt2: leidas = {host: Lectura}; el que no está, no responde."""
        async def lector(host, credenciales, **partes):
            if host not in leidas:
                raise cliente.ErrorSNMP('no responde')
            return leidas[host]

        with mock.patch.object(ronda, 'perfil_de', lambda m: self.perfil), \
                mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk__in=[self.rt.pk, rt2.pk])):
            la_ronda = ronda.Ronda(lector=lector)
            la_ronda.ejecuta()
        self.s.refresh_from_db()
        return la_ronda

    def test_si_un_router_no_se_lee_no_toca_sus_segmentos(self):
        """Dos routers con HSRP o VRRP en el mismo segmento: si uno no se lee en una ronda, el otro no pasa por ser
        el único (su IP no se pone de puerta de enlace) en los segmentos de los que puede ser el router (por su IP del
        inventario); en los demás, sí."""
        rt2 = Maquina.objects.create(nombre='rt-sede-2', categoria=self.rt.categoria)
        DireccionIP.objects.create(direccion=ip('10.0.10.3/24'), maquina=rt2)
        s20 = red('10.0.20.0/24')
        lec = lectura(('10.0.10.2', 24, 10), ('10.0.20.1', 24, 20),
                      interfaces=[L.Interfaz(10, 'Vlan10', tipo=53), L.Interfaz(20, 'Vlan20', tipo=53)])
        la_ronda = self.con_dos(rt2, {'rt-sede': lec})
        s20.refresh_from_db()
        self.assertIsNone(self.s.puerta_enlace)
        self.assertEqual((str(s20.puerta_enlace), s20.vlan), ('10.0.20.1/24', 20))
        self.assertEqual(la_ronda.puertas.saltados, [(self.s, [rt2])])
        self.assertIn('No se cambia la puerta de enlace de 10.0.10.0/24: no se ha podido leer «rt-sede-2», que puede '
                      'ser su router.', la_ronda.puertas.texto())
        # con los dos leídos (cada uno con su IP), tampoco: son dos candidatas
        lec2 = lectura(('10.0.10.3', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)])
        la_ronda = self.con_dos(rt2, {'rt-sede': lec, 'rt-sede-2': lec2})
        self.assertIsNone(self.s.puerta_enlace)
        self.assertEqual(len(la_ronda.puertas.varias), 1)

    def test_uno_leido_que_no_se_ha_podido_guardar_cuenta_como_leido(self):
        """rt-sede-2 se ha leído, pero no se ha podido guardar lo leído: sus direcciones son candidatas como las de los
        demás (dos routers: no se cambia la IP virtual escrita a mano) y no sale como sin leer."""
        from escaner.snmp import aplica
        rt2 = Maquina.objects.create(nombre='rt-sede-2', categoria=self.rt.categoria)
        Segmento.objects.filter(pk=self.s.pk).update(puerta_enlace=ip('10.0.10.1/24'))
        leidas = {'rt-sede': lectura(('10.0.10.2', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)]),
                  'rt-sede-2': lectura(('10.0.10.3', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)])}

        def guarda(maquina, *args, **opciones):
            if maquina.pk == rt2.pk:
                raise RuntimeError('fallo de mentira')
            return aplica.aplica_lectura(maquina, *args, **opciones)

        with mock.patch.object(ronda, 'aplica_lectura', guarda):
            la_ronda = self.con_dos(rt2, leidas)
        self.assertEqual(str(self.s.puerta_enlace), '10.0.10.1/24')
        self.assertEqual((la_ronda.puertas.sin_leer, la_ronda.puertas.saltados), ([], []))
        self.assertEqual(la_ronda.puertas.varias, [(self.s, ['10.0.10.2', '10.0.10.3'])])
        self.assertIn('Se ha leído, pero no se ha podido guardar', LecturaSNMP.objects.get(maquina=rt2).error)
        self.assertNotIn('no se ha podido leer', la_ronda.puertas.texto())

    def test_leido_bien_sin_direcciones_y_luego_sin_leer(self):
        """rt-sede-2 se lee bien y no tiene ninguna dirección: la ronda guarda que no tiene ([]), no que no se saben.
        Si en la siguiente no responde, no frena la puerta de enlace del 10.0.10.0/24 (no es su router) ni dice que
        espera a leerlo bien una vez."""
        rt2 = Maquina.objects.create(nombre='rt-sede-2', categoria=self.rt.categoria)
        Segmento.objects.filter(pk=self.s.pk).update(puerta_enlace=ip('10.0.10.254/24'))
        leidas = {'rt-sede': lectura(('10.0.10.2', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)]),
                  'rt-sede-2': lectura()}
        self.con_dos(rt2, leidas)
        self.assertEqual(LecturaSNMP.objects.get(maquina=rt2).direcciones, [])
        Segmento.objects.filter(pk=self.s.pk).update(puerta_enlace=ip('10.0.10.254/24'))
        la_ronda = self.con_dos(rt2, {'rt-sede': leidas['rt-sede']})
        self.assertEqual(str(self.s.puerta_enlace), '10.0.10.2/24')
        self.assertEqual((la_ronda.puertas.recien_leidos, la_ronda.puertas.sin_reemplazar), ([], []))
        self.assertNotIn('no se saben aún', la_ronda.puertas.texto())
        self.assertEqual(LecturaSNMP.objects.get(maquina=rt2).direcciones, [])      # el error no las cambia

    def test_por_las_direcciones_de_su_ultima_lectura_buena(self):
        """Sin su IP en el inventario, las direcciones de la última lectura buena de rt-sede-2 (LecturaSNMP) dicen de
        qué segmentos puede ser el router. Sin ellas, no se sabe y no frena nada."""
        rt2 = Maquina.objects.create(nombre='rt-sede-2', categoria=self.rt.categoria)
        leidas = {'rt-sede': lectura(('10.0.10.2', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)]),
                  'rt-sede-2': lectura(('10.0.10.3', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)])}
        self.con_dos(rt2, leidas)
        self.assertEqual(LecturaSNMP.objects.get(maquina=rt2).direcciones, ['10.0.10.3/24'])
        la_ronda = self.con_dos(rt2, {'rt-sede': leidas['rt-sede']})
        self.assertIsNone(self.s.puerta_enlace)
        self.assertEqual(la_ronda.puertas.saltados, [(self.s, [rt2])])
        self.assertEqual(LecturaSNMP.objects.get(maquina=rt2).direcciones, ['10.0.10.3/24'])    # el error las deja
        # sin ninguna dirección suya conocida (su última lectura buena, de hace más de una semana, no las guardó), no
        # frena: el que sí se ha leído pasa por el único
        LecturaSNMP.objects.filter(maquina=rt2).update(direcciones=None,
                                                       ultima_buena=timezone.now() - timedelta(days=8))
        la_ronda = self.con_dos(rt2, {'rt-sede': leidas['rt-sede']})
        self.assertEqual(str(self.s.puerta_enlace), '10.0.10.2/24')
        self.assertEqual((la_ronda.puertas.sin_direcciones, la_ronda.puertas.recien_leidos), ([rt2], []))
        self.assertIn('no se sabe ninguna de sus direcciones', la_ronda.puertas.texto())

    def test_un_switch_que_no_enruta(self):
        """sw-planta1 tiene su IP de gestión en el 10.0.10.0/24 y no enruta: leído, su IP no es otra candidata (se pone
        la del router, en vez de quedarse sin cambiar por tener dos); la ronda guarda que no enruta y, si en la
        siguiente no responde, no frena ese segmento."""
        sw = Maquina.objects.create(nombre='sw-planta1', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        Segmento.objects.filter(pk=self.s.pk).update(puerta_enlace=ip('10.0.10.254/24'))
        leidas = {'rt-sede': lectura(('10.0.10.2', 24, 10), interfaces=[L.Interfaz(10, 'Vlan10', tipo=53)]),
                  'sw-planta1': lectura(('10.0.10.5', 24, None), enruta=False)}
        la_ronda = self.con_dos(sw, leidas)
        self.assertEqual(str(self.s.puerta_enlace), '10.0.10.2/24')
        self.assertEqual((la_ronda.puertas.varias, la_ronda.puertas.no_enrutan), ([], [sw]))
        lec = LecturaSNMP.objects.get(maquina=sw)
        self.assertEqual((lec.enruta, lec.direcciones), (False, ['10.0.10.5/24']))
        # sin leer, no frena; y el error no cambia lo guardado
        Segmento.objects.filter(pk=self.s.pk).update(puerta_enlace=ip('10.0.10.254/24'))
        la_ronda = self.con_dos(sw, {'rt-sede': leidas['rt-sede']})
        self.assertEqual(str(self.s.puerta_enlace), '10.0.10.2/24')
        self.assertEqual((la_ronda.puertas.sin_leer, la_ronda.puertas.saltados, la_ronda.puertas.no_enrutan_sin_leer),
                         ([sw], [], [sw]))
        self.assertIs(LecturaSNMP.objects.get(maquina=sw).enruta, False)


class LaMigracion(TransactionTestCase):
    """escaner 0009 (con 0007 y 0008 delante, como en una base de antes) sobre las lecturas que había: las que se
    quedaron con [] al añadir sus direcciones (0006) sin haberlas leído pasan a sin guardar (None); las que las tienen
    siguen igual. Y de vuelta, como estaban."""
    serialized_rollback = True
    ANTES = [('escaner', '0006_direcciones_de_la_lectura')]

    def crea(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.ANTES)
        viejas = ejecutor.loader.project_state([*self.ANTES, *ejecutor.loader.graph.leaf_nodes('maquinas')]).apps
        Lectura, MaquinaAntes = viejas.get_model('escaner', 'LecturaSNMP'), viejas.get_model('maquinas', 'Maquina')
        ahora = timezone.now()
        Lectura.objects.create(maquina_id=MaquinaAntes.objects.create(nombre='sw-de-antes').pk, ultima=ahora,
                               ultima_buena=ahora)
        Lectura.objects.create(maquina_id=MaquinaAntes.objects.create(nombre='rt-de-antes').pk, ultima=ahora,
                               ultima_buena=ahora, direcciones=['10.0.10.3/24'])

    def migra(self, destino=None):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(destino or ejecutor.loader.graph.leaf_nodes())
        return ejecutor

    def test_las_de_antes_quedan_sin_guardar(self):
        self.crea()
        self.migra()
        self.assertEqual(dict(LecturaSNMP.objects.values_list('maquina__nombre', 'direcciones')),
                         {'sw-de-antes': None, 'rt-de-antes': ['10.0.10.3/24']})
        ejecutor = self.migra(self.ANTES)
        Lectura = ejecutor.loader.project_state(self.ANTES).apps.get_model('escaner', 'LecturaSNMP')
        self.assertEqual(sorted(Lectura.objects.values_list('direcciones', flat=True)), [[], ['10.0.10.3/24']])
        self.migra()

    def test_una_base_que_ya_la_paso_con_su_nombre_de_sprint_integracion(self):
        """En sprint-integracion era escaner 0007_direcciones_sin_guardar, detrás de la 0006. Una base que ya la pasó
        con ese nombre (de desarrollo o de pruebas) tiene sus [] de lecturas buenas sin ninguna: se quedan, y la fila
        de aquel nombre se va (la de esta la sustituye). De vuelta y otra vez hacia delante, como cualquier otra."""
        from django.db import connection
        from django.db.migrations.recorder import MigrationRecorder
        de_sprint_integracion = MigrationRecorder(connection).migration_qs.filter(
            app='escaner', name='0007_direcciones_sin_guardar')
        self.addCleanup(de_sprint_integracion.delete)
        self.crea()
        MigrationRecorder(connection).record_applied('escaner', '0007_direcciones_sin_guardar')
        self.migra()
        self.assertEqual(dict(LecturaSNMP.objects.values_list('maquina__nombre', 'direcciones')),
                         {'sw-de-antes': [], 'rt-de-antes': ['10.0.10.3/24']})
        self.assertFalse(de_sprint_integracion.exists())
        self.migra(self.ANTES)
        self.migra()
        self.assertEqual(dict(LecturaSNMP.objects.values_list('maquina__nombre', 'direcciones')),
                         {'sw-de-antes': None, 'rt-de-antes': ['10.0.10.3/24']})
