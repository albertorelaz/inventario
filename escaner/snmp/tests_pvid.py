"""
Un PVID que no es una VLAN (0, 4095 o más): no dice nada del puerto. Su modo no se sabe (no es «de acceso») salvo que
otra cosa lo diga (va etiquetado en alguna VLAN: troncal; sin etiqueta en una: de acceso en ella), y un «de acceso» sin
VLAN de antes, que dejaba una lectura que lo tomaba por una VLAN, vuelve a «no se sabe». Con switches inventados.
"""
import asyncio

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from conexiones import snmp
from conexiones.models import PuertoRed
from maquinas.models import CategoriaMaquina, Maquina

from . import lectura as L
from .cliente import FuenteFija
from .tests import mapa


def lee(datos):
    return asyncio.run(L.lee(FuenteFija(datos), macs=False, vecinos=False, arp=False, direcciones=False))


def modos(lectura):
    return {p.nombre: (p.modo, p.vlan_acceso, p.vlans, p.sin_vlan) for p in lectura.puertos()}


def switch(pvid, vlans=None, ieee=False, sistema='1.3.6.1.4.1.11.2.3.7.11.1'):
    """Un switch con un puerto por PVID (pvid: {nombre: PVID}; el puerto n es el ifIndex y el puerto del bridge n) y,
    en vlans, {VLAN: (puertos con etiqueta, puertos sin ella)}. ieee: las tablas de IEEE8021-Q-BRIDGE-MIB."""
    d = {L.SYS_NAME: b'sw-ejemplo', L.SYS_OBJECT: sistema}
    for n, (nombre, valor) in enumerate(pvid.items(), start=1):
        d.update({f'{L.IF_NAME}.{n}': nombre.encode(), f'{L.IF_TYPE}.{n}': 6, f'{L.PUERTO_A_IF}.{n}': n})
        if valor is not None:
            d[f'{L.IEEE_PVID}.1.{n}' if ieee else f'{L.Q_PVID}.{n}'] = valor
    for vlan, (etiquetados, sueltos) in (vlans or {}).items():
        egreso, sin_etiqueta = (L.IEEE_EGRESO, L.IEEE_SIN_ETIQUETA) if ieee else (L.Q_EGRESO, L.Q_SIN_ETIQUETA)
        indice = f'1.{vlan}' if ieee else f'0.{vlan}'
        d[f'{egreso}.{indice}'] = mapa(*etiquetados, *sueltos)
        d[f'{sin_etiqueta}.{indice}'] = mapa(*sueltos)
    return d


class LaLectura(SimpleTestCase):
    def test_un_pvid_que_no_es_una_vlan(self):
        r = lee(switch({'1/1': 0, '1/2': 4095, '1/3': 0, '1/4': 10, '1/5': 5000, '1/6': -1},
                       vlans={10: ((2,), (4,)), 20: ((2,), ()), 30: ((), (3,))}))
        self.assertEqual(modos(r), {
            '1/1': ('', None, [], True),                # PVID 0 y en ninguna VLAN: no se sabe
            '1/2': ('troncal', None, [10, 20], False),  # PVID 4095, pero etiquetado en la 10 y la 20: troncal
            '1/3': ('acceso', 30, [], False),           # PVID 0, pero sin etiqueta en la 30: de acceso en ella
            '1/4': ('acceso', 10, [], False),
            '1/5': ('', None, [], True),
            '1/6': ('', None, [], True)})

    def test_las_vlans_0_y_4095_no_son_vlans(self):
        # un equipo que pone sus puertos en la «VLAN» 0 o 4095 de la tabla de VLANs: no van en ninguna
        r = lee(switch({'1/1': 0, '1/2': 0, '1/3': 1}, vlans={0: ((), (1,)), 4095: ((2,), ()), 1: ((), (3,))}))
        self.assertEqual(modos(r), {'1/1': ('', None, [], True), '1/2': ('', None, [], True),
                                    '1/3': ('acceso', 1, [], False)})

    def test_por_ieee8021_q_bridge(self):
        r = lee(switch({'1/1': 0, '1/2': 20}, vlans={20: ((), (2,))}, ieee=True))
        self.assertEqual(modos(r), {'1/1': ('', None, [], True), '1/2': ('acceso', 20, [], False)})

    def test_un_cisco_con_vmvlan_0(self):
        # vmVlan 0: un puerto de VLAN dinámica que aún no la tiene. No es «de acceso» (ni en la VLAN 0)
        d = {L.SYS_NAME: b'sw-cisco', L.SYS_OBJECT: '1.3.6.1.4.1.9.1.1208'}
        for i, nombre in ((10101, 'Gi1/0/1'), (10102, 'Gi1/0/2'), (10103, 'Gi1/0/3')):
            d.update({f'{L.IF_NAME}.{i}': nombre.encode(), f'{L.IF_TYPE}.{i}': 6, f'{L.CISCO_TRONCAL}.{i}': 2})
        d.update({f'{L.CISCO_VLAN_PUERTO}.10101': 0, f'{L.CISCO_VLAN_PUERTO}.10102': 20,
                  f'{L.CISCO_VLAN_PUERTO}.10103': 4095})
        self.assertEqual(modos(lee(d)), {'Gi1/0/1': ('', None, [], True), 'Gi1/0/2': ('acceso', 20, [], False),
                                         'Gi1/0/3': ('', None, [], True)})

    def test_rapid_city_si_el_pvid_no_vale(self):
        # un BOSS: el PVID de Q-BRIDGE-MIB, 0; el de RAPID-CITY, la 20 (y la del 2, 0 en las dos: no se sabe)
        d = switch({'1/1': 0, '1/2': 0}, sistema='1.3.6.1.4.1.45.3.82.4')
        d.update({f'{L.RC_VLAN_PUERTOS}.20': bytes([0b01000000]), f'{L.RC_PUERTO_VLAN}.1': 20,
                  f'{L.RC_PUERTO_VLAN}.2': 0, f'{L.RC_PUERTO_ETIQUETA}.1': 2, f'{L.RC_PUERTO_ETIQUETA}.2': 2})
        self.assertEqual(modos(lee(d)), {'1/1': ('acceso', 20, [], False), '1/2': ('', None, [], True)})


class LoQueSeGuarda(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sw = Maquina.objects.create(nombre='sw-ejemplo', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        cls.ahora = timezone.now()

    def puertos(self):
        return {p.puerto: (p.modo, p.vlan_acceso, p.vlans_permitidas)
                for p in PuertoRed.objects.filter(maquina=self.sw)}

    def test_de_acceso_sin_vlan_vuelve_a_no_se_sabe(self):
        # lo que dejaba una lectura que tomaba el PVID 0 por una VLAN, y lo apuntado con su VLAN (a mano o de
        # plantilla) o troncal
        for nombre, modo, vlan, permitidas in (('1/1', 'acceso', None, []), ('1/2', 'acceso', 30, []),
                                               ('1/3', 'troncal', None, [10, 20]), ('1/4', 'acceso', None, [])):
            PuertoRed.objects.create(maquina=self.sw, puerto=nombre, modo=modo, vlan_acceso=vlan,
                                     vlans_permitidas=permitidas)
        r = lee(switch({'1/1': 0, '1/2': 0, '1/3': 4095, '1/4': None, '1/5': 0}))
        snmp.aplica_interfaces(self.sw, r.interfaces, self.ahora)
        self.assertEqual(self.puertos(), {
            '1/1': ('', None, []),                  # el equipo dice que no tiene VLAN: «no se sabe»
            '1/2': ('acceso', 30, []),              # con su VLAN, se queda
            '1/3': ('troncal', None, [10, 20]),     # troncal, se queda
            '1/4': ('acceso', None, []),            # sin PVID: el equipo no dice nada de él, se queda
            '1/5': ('', None, [])})                 # nuevo: sin modo
        # y el historial lo dice: solo el 1/1 cambia
        self.assertEqual(PuertoRed.pgh_event_model.objects.filter(pgh_obj__puerto='1/1').count(), 2)
