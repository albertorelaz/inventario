"""
Pruebas de la red: lo que impide la propia base de datos (IP única por VRF, rangos sin solapes, segmento único),
lo que calcula cada modelo (actividad, segmento de una IP, máscara, MACs esperadas), la ocupación de un segmento,
la pestaña General y los filtros de la lista de IPs.
"""
import ipaddress
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from maquinas.models import MAC
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb, inet, red

from . import general, ocupacion
from .models import DireccionIP, Rango, Segmento


class Restricciones(PruebaWeb):
    """Lo que rechaza la base de datos aunque el cambio no venga de la web (un script, el escáner, psql)."""

    def falla(self, crear):
        with self.assertRaises(IntegrityError), transaction.atomic():
            crear()

    def test_ip_unica_por_vrf(self):
        # la misma IP con otra máscara en la tabla global: no
        self.falla(lambda: DireccionIP.objects.create(direccion=inet('10.20.0.171/24')))
        # en otro VRF sí: los datos de ejemplo ya tienen la .171 en "Gestión"
        self.assertEqual(DireccionIP.objects.filter(direccion__host_es='10.20.0.171').count(), 2)

    def test_rangos_sin_solapes(self):
        self.falla(lambda: Rango.objects.create(inicio=inet('10.20.1.200/23'), fin=inet('10.20.1.241/23')))
        Rango.objects.create(inicio=inet('10.20.1.200/23'), fin=inet('10.20.1.240/23'))      # justo al lado: sí
        Rango.objects.create(inicio=inet('10.20.1.241/23'), fin=inet('10.20.1.254/23'), vrf=self.d.vrf)   # otro VRF

    def test_segmento_unico_por_vrf(self):
        self.falla(lambda: Segmento.objects.create(red=red('10.20.0.0/23')))
        Segmento.objects.create(red=red('10.20.0.0/23'), vrf=self.d.vrf)


class Modelos(PruebaWeb):
    def test_actividad(self):
        ip = DireccionIP(direccion=inet('10.20.0.9/23'))
        self.assertEqual(ip.actividad, 'inactiva')                    # no ha respondido nunca
        ahora = timezone.now()
        for dias, actividad in ((1, 'reciente'), (6.9, 'reciente'), (7.1, 'dudosa'), (44.9, 'dudosa'), (45.1, 'inactiva')):
            with self.subTest(dias=dias):
                ip.ultima_respuesta = ahora - timedelta(days=dias)
                self.assertEqual(ip.actividad, actividad)

    def test_mascara_del_segmento(self):
        ip = DireccionIP(direccion=inet('10.20.0.99/32'))
        ip.clean()
        self.assertEqual(str(ip.direccion), '10.20.0.99/23')
        ip = DireccionIP(direccion=inet('10.20.0.99/24'))        # escrita con máscara: se respeta
        ip.clean()
        self.assertEqual(str(ip.direccion), '10.20.0.99/24')
        ip = DireccionIP(direccion=inet('10.20.9.9/32'))          # solo dentro de un contenedor: se queda igual
        ip.clean()
        self.assertEqual(str(ip.direccion), '10.20.9.9/32')

    def test_segmento_maquina_y_macs_de_una_ip(self):
        d = self.d
        self.assertEqual(d.ip_pc.segmento(), d.segmento)
        self.assertIsNone(d.ip_vrf.segmento())                     # en el VRF "Gestión" no hay segmentos
        self.assertEqual((d.ip_pc.maquina, d.ip_revisar.maquina), (d.pc, None))
        self.assertEqual(d.ip_pc.macs_esperadas(), {'02:aa:bb:cc:dd:01'})
        self.assertEqual(d.ip_revisar.macs_esperadas(), set())
        # una máquina con dos tarjetas (dos MACs): en cualquiera de sus IPs vale cualquiera de las dos
        MAC.objects.create(direccion='02:aa:bb:cc:dd:09', maquina=d.pc, descripcion='wlan0')
        ip = DireccionIP.objects.create(direccion=inet('10.20.0.172/23'), maquina=d.pc)
        self.assertEqual(ip.macs_esperadas(), {'02:aa:bb:cc:dd:01', '02:aa:bb:cc:dd:09'})
        self.assertEqual(DireccionIP.objects.get(pk=d.ip_pc.pk).macs_esperadas(), ip.macs_esperadas())

    def test_segmentos_padre_e_hijos(self):
        d = self.d
        self.assertEqual(d.segmento.padre(), d.contenedor)
        self.assertIsNone(d.contenedor.padre())
        self.assertEqual(list(d.contenedor.subsegmentos()), [d.segmento])
        self.assertEqual(list(d.segmento.rangos()), [d.dhcp])

    def test_pestanas(self):
        pestanas = {clave: n for clave, _, _, n in self.d.segmento.pestanas_extra()}
        self.assertEqual((pestanas['ips'], pestanas['avisos'], pestanas['conflictos']), (4, 1, 0))  # la del VRF no
        self.assertEqual({clave: n for clave, _, _, n in self.d.ip_pc.pestanas_extra()},
                         {'historico': 1, 'avisos': 0, 'puertos': 0})

    def test_rango(self):
        r = self.d.dhcp
        self.assertEqual((r.tamano, str(r)), (14, '10.20.1.241 – 10.20.1.254'))
        self.assertTrue(r.contiene('10.20.1.245'))
        self.assertFalse(r.contiene('10.20.1.240'))
        with self.assertRaisesMessage(ValidationError, 'anterior a la primera'):
            Rango(inicio=inet('10.20.1.10/23'), fin=inet('10.20.1.5/23')).clean()
        with self.assertRaisesMessage(ValidationError, 'misma versión'):
            Rango(inicio=inet('10.20.1.10/23'), fin=inet('2001:db8::1/64')).clean()
        Rango().clean()          # sin direcciones todavía: ya lo dirá el formulario
        self.assertEqual(str(Rango()), '')

    def test_un_rango_de_una_ipv6_a_una_ipv4_es_un_error_del_formulario(self):
        # (al revés que arriba: la base no puede construir ese rango para comprobar que no se solapa con otro)
        from nucleo.ficha import url_de
        url = url_de(Rango, 'nuevo')
        r = self.client.post(url, {'inicio': '2001:db8::10', 'fin': '192.0.2.20', 'uso': 'dhcp'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('misma versión', ' '.join(r.context['form'].errors['fin']))
        with self.assertRaisesMessage(ValidationError, 'misma versión'):
            Rango(inicio=inet('2001:db8::10/64'), fin=inet('192.0.2.20/24'), uso='dhcp').full_clean()


class Ocupacion(PruebaWeb):
    def test_resumen(self):
        r = ocupacion.resumen(self.d.segmento, libres_max=3)
        self.assertEqual(r['total'], 510)
        # 4 registradas, 14 del DHCP y el resto libres
        self.assertEqual(dict(r['cuenta']), {'asignada': 2, 'revisar': 1, 'candidata': 1, 'dhcp': 14, 'libre': 492})
        self.assertEqual([str(x) for x in r['libres']], ['10.20.0.1', '10.20.0.2', '10.20.0.3'])
        self.assertEqual((r['libres_mas'], r['pct_ocupado'], r['pendientes']), (489, 4, 2))
        self.assertEqual([b['clave'] for b in r['barra']], ['asignada', 'revisar', 'candidata', 'dhcp', 'libre'])

    def test_mapa(self):
        mapa = ocupacion.construye(self.d.segmento)
        self.assertEqual((mapa['total'], mapa['libres'], len(mapa['bloques'])), (512, 492, 2))
        celdas = {c['texto']: c for c in mapa['bloques'][0]['celdas']}
        self.assertEqual(celdas['0']['estado'], 'red')                       # dirección de red
        self.assertEqual(celdas['171']['estado'], 'asignada')
        self.assertIn('/red/ips/nuevo/?direccion=10.20.0.1%2F23', celdas['1']['url'])   # clic en libre = alta
        self.assertIsNone(ocupacion.construye(self.d.contenedor))           # /16: demasiado grande para el mapa

    def test_general_del_segmento(self):
        g = general.segmento(self.d.segmento)
        pendientes = {p['texto']: p['n'] for p in g['pendientes']}
        self.assertEqual((pendientes['IPs a revisar'], pendientes['Candidatas a liberar'], pendientes['Avisos sin revisar']),
                         (1, 1, 1))
        self.assertEqual(g['n_libres'], 492)
        self.assertEqual((g['tramos'][0]['desde'], g['tramos'][0]['hasta']), ('10.20.0.1', '10.20.0.144'))
        # la candidata tiene una reserva DHCP de un equipo que nunca ha aparecido
        self.assertEqual([c['grupo'] for c in g['candidatas']], [3])
        self.assertEqual([r['para'] for r in g['reservas_nunca']], ['IMPRESORA-01'])
        self.assertIn(('Sobremesa', 1), g['que_hay'])
        self.assertEqual(g['datos']['utilizables'], 510)

    def test_general_de_una_ip(self):
        g = general.ip(self.d.ip_pc)
        self.assertEqual((g['segmento'], g['coincide'], g['mac_vista']), (self.d.segmento, True, '02:AA:BB:CC:DD:01'))
        self.assertEqual(g['dhcp']['estado'], 'sin')
        self.assertEqual(g['equipo']['responsable'], self.d.lucia)          # el responsable de su máquina
        g = general.ip(self.d.ip_candidata)
        self.assertEqual(g['dhcp']['estado'], 'mal')                         # reservada para otro equipo
        self.assertIn('IMPRESORA-01', g['dhcp']['texto'])


class Lista(PruebaWeb):
    def filtra(self, consulta):
        return set(self.abre(reverse('red:direccionip_lista') + '?' + consulta).context['filter'].qs)

    def test_filtros(self):
        d = self.d
        self.assertEqual(self.filtra(f'segmento={d.segmento.pk}&estado=asignada'), {d.ip_pc, d.ip_vm})
        self.assertEqual(self.filtra('actividad=reciente'), {d.ip_pc})
        self.assertEqual(self.filtra('sin_maquina=true&estado=revisar'), {d.ip_revisar})
        self.assertEqual(self.filtra('q=oficinapc'), {d.ip_pc})                  # por el nombre DNS
        self.assertEqual(self.filtra('q=10.20.1.'), {d.ip_candidata})            # por el principio
        self.assertEqual(self.filtra(f'maquina={d.vm.pk}'), {d.ip_vm})

    def test_segmentos(self):
        r = self.abre(reverse('red:segmento_lista') + '?q=10.20.0')
        self.assertEqual(set(r.context['filter'].qs), {self.d.segmento, self.d.contenedor})


class FormulariosConDatosMalos(PruebaWeb):
    """Sin dirección, o con algo que no es una IP: el error sale en su campo (antes daba un error 500)."""

    def test_rango(self):
        for inicio in ('', 'abc'):
            with self.subTest(inicio=inicio):
                r = self.client.post(url_de(Rango, 'nuevo'), {'inicio': inicio, 'fin': '10.20.1.5', 'estado': 'activo'})
                self.assertEqual(r.status_code, 200)
                self.assertIn('inicio', r.context['form'].errors)

    def test_direccion_ip(self):
        for direccion in ('', '10.20.300.1'):
            with self.subTest(direccion=direccion):
                r = self.client.post(url_de(DireccionIP, 'nuevo'), {'direccion': direccion, 'estado': 'asignada'})
                self.assertEqual(r.status_code, 200)
                self.assertIn('direccion', r.context['form'].errors)
        self.assertEqual(str(DireccionIP()), '')


class PuertaDeEnlace(TestCase):
    def test_dentro_de_la_red_y_con_su_mascara(self):
        s = Segmento(red=ipaddress.ip_network('10.40.0.0/24'), puerta_enlace=ipaddress.ip_interface('10.40.0.1'))
        s.full_clean()
        self.assertEqual(str(s.puerta_enlace), '10.40.0.1/24')
        s.puerta_enlace = ipaddress.ip_interface('10.41.0.1')
        with self.assertRaisesMessage(ValidationError, 'tiene que estar dentro de 10.40.0.0/24'):
            s.full_clean()
        Segmento(red=ipaddress.ip_network('10.42.0.0/24')).full_clean()           # sin puerta de enlace: vale


class RangosReservados(PruebaWeb):
    def test_no_se_proponen_como_libres(self):
        Rango.objects.create(inicio=inet('192.168.50.1/24'), fin=inet('192.168.50.20/24'), uso='reservado')
        r = ocupacion.resumen(self.d.segmento_sin, libres_max=3)
        self.assertEqual([str(x) for x in r['libres']], ['192.168.50.21', '192.168.50.22', '192.168.50.23'])
        self.assertEqual((r['cuenta']['reservada'], r['n_libres']), (20, 254 - 20))
        self.assertEqual(general.segmento(self.d.segmento_sin)['tramos'][0]['desde'], '192.168.50.21')
