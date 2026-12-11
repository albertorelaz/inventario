"""
Pruebas de «Conectada a: switch, puerto» en la ficha de la máquina: la vista más reciente de sus MACs en un
puerto que no es enlace, sin contar las vistas sin puerto; el PC que va detrás de un teléfono IP; una virtual,
por sus MACs o por el puerto de su anfitrión; y las pestañas «MACs vistas» y «Enlaces». Y donde_se_ven(): lo mismo
de todas las máquinas a la vez, para los padres de Nagios.
"""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from maquinas.models import MAC, CategoriaMaquina, Maquina
from nucleo.pruebas import PruebaWeb

from .conectada import conectada_a, donde_se_ven
from .models import Enlace, MacVista, OrigenMacVista, PuertoRed


class ConectadaA(PruebaWeb):
    def setUp(self):
        super().setUp()
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.core = Maquina.objects.create(nombre='sw-core', categoria=categoria['Switch'])
        self.planta = Maquina.objects.create(nombre='sw-planta1', categoria=categoria['Switch'])
        self.telefono = Maquina.objects.create(nombre='tel-0012', categoria=categoria['Teléfono IP'])
        self.puerto = {n: PuertoRed.objects.create(maquina=self.planta, puerto=n) for n in ('Gi1/0/5', 'Gi1/0/12',
                                                                                             'Gi1/0/48')}
        self.core_48 = PuertoRed.objects.create(maquina=self.core, puerto='Gi1/0/48')
        self.core_7 = PuertoRed.objects.create(maquina=self.core, puerto='Gi1/0/7')
        self.hace = lambda **t: timezone.now() - timedelta(**t)

    def ve(self, switch, puerto, mac, cuando, vlan=10):
        return MacVista.objects.create(switch=switch, puerto=puerto, mac=mac, vlan=vlan, primera_vez=cuando,
                                       ultima_vez=cuando)

    def donde(self, maquina):
        c = conectada_a(maquina)
        return None if c is None else (c.switch.nombre, c.puerto.puerto, c.por.nombre if c.por else None)

    def test_fisica_la_vista_mas_reciente(self):
        mac = self.d.mac_pc.direccion
        self.ve(self.planta, self.puerto['Gi1/0/12'], mac, self.hace(days=2))
        self.ve(self.planta, self.puerto['Gi1/0/5'], mac, self.hace(minutes=5))
        self.ve(self.planta, None, mac, self.hace(minutes=1), vlan=20)          # sin puerto: no cuenta
        self.assertEqual(self.donde(self.d.pc), ('sw-planta1', 'Gi1/0/5', None))
        # en la ficha, con el enlace al switch y al puerto
        r = self.abre(self.d.pc.get_absolute_url())
        self.assertContains(r, 'conectada a <a href="' + self.planta.get_absolute_url())
        self.assertContains(r, f'<a href="{self.puerto["Gi1/0/5"].get_absolute_url()}">Gi1/0/5</a> (VLAN 10)')

    def test_por_otra_de_sus_macs(self):
        otra = MAC.objects.create(direccion='02:00:00:00:42:02', maquina=self.d.pc, descripcion='wifi')
        self.ve(self.planta, self.puerto['Gi1/0/12'], self.d.mac_pc.direccion, self.hace(days=1))
        self.ve(self.core, self.core_7, otra.direccion, self.hace(hours=1))
        self.assertEqual(self.donde(self.d.pc), ('sw-core', 'Gi1/0/7', None))

    def test_no_cuenta_un_uplink(self):
        """En el uplink del switch de planta al core se ven las MACs de todo lo de la planta: no es donde está."""
        mac = self.d.mac_pc.direccion
        Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                              puerto_b=self.puerto['Gi1/0/48'])
        self.ve(self.core, self.core_48, mac, self.hace(minutes=1))
        self.ve(self.planta, self.puerto['Gi1/0/48'], mac, self.hace(minutes=2))
        self.assertIsNone(conectada_a(self.d.pc))
        self.ve(self.planta, self.puerto['Gi1/0/12'], mac, self.hace(minutes=10))
        self.assertEqual(self.donde(self.d.pc), ('sw-planta1', 'Gi1/0/12', None))
        # ni uno marcado a mano
        self.puerto['Gi1/0/12'].es_enlace_manual = True
        self.puerto['Gi1/0/12'].save()
        self.assertIsNone(conectada_a(self.d.pc))

    def test_el_pc_de_detras_de_un_telefono(self):
        """El enlace del switch con el teléfono no marca el puerto, así que el PC sigue «Conectada a» él."""
        Enlace.objects.create(equipo_a=self.planta, puerto_a=self.puerto['Gi1/0/5'], equipo_b=self.telefono)
        MAC.objects.create(direccion='02:00:00:00:12:12', maquina=self.telefono)
        self.ve(self.planta, self.puerto['Gi1/0/5'], '02:00:00:00:12:12', self.hace(minutes=3), vlan=20)
        self.ve(self.planta, self.puerto['Gi1/0/5'], self.d.mac_pc.direccion, self.hace(minutes=3))
        self.assertEqual(self.donde(self.d.pc), ('sw-planta1', 'Gi1/0/5', None))
        self.assertEqual(self.donde(self.telefono), ('sw-planta1', 'Gi1/0/5', None))

    def test_virtual_por_sus_macs(self):
        """Se ven sus MACs (el switch del hipervisor no es de red: su puerto no es enlace)."""
        Enlace.objects.create(equipo_a=self.planta, puerto_a=self.puerto['Gi1/0/12'], equipo_b=self.d.esxi,
                              puerto_b=self.d.puerto_esxi)
        self.ve(self.planta, self.puerto['Gi1/0/12'], self.d.mac_vm.direccion, self.hace(minutes=4))
        self.assertEqual(self.donde(self.d.vm), ('sw-planta1', 'Gi1/0/12', None))

    def test_virtual_por_su_anfitrion(self):
        self.assertIsNone(conectada_a(self.d.vm))
        mac_esxi = MAC.objects.create(direccion='02:00:00:00:e5:01', maquina=self.d.esxi)
        self.ve(self.planta, self.puerto['Gi1/0/12'], mac_esxi.direccion, self.hace(minutes=4))
        self.ve(self.d.esxi, None, self.d.mac_vm.direccion, self.hace(minutes=1))     # en su vSwitch, sin puerto
        self.assertEqual(self.donde(self.d.vm), ('sw-planta1', 'Gi1/0/12', 'esxi01'))
        r = self.abre(self.d.vm.get_absolute_url())
        self.assertContains(r, 'Gi1/0/12</a> (VLAN 10), la de su anfitrión')
        # una física no mira a nadie más
        self.assertIsNone(conectada_a(self.d.pc))

    def test_sin_vistas_no_sale_y_solo_lectura_la_ve(self):
        self.assertNotContains(self.abre(self.d.pc.get_absolute_url()), 'conectada a')
        self.ve(self.planta, self.puerto['Gi1/0/12'], self.d.mac_pc.direccion, self.hace(minutes=4))
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertContains(self.abre(self.d.pc.get_absolute_url()), 'conectada a')


def pestanas(maquina):
    return {clave: n for clave, _, _, n in maquina.pestanas_extra()}


class Pestanas(PruebaWeb):
    def test_en_los_equipos_de_red_y_en_las_que_ya_tienen_algo(self):
        switch = Maquina.objects.create(nombre='sw-planta1', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        self.assertEqual({k: n for k, n in pestanas(switch).items() if k in ('puertos_red', 'macs_vistas', 'enlaces')},
                         {'puertos_red': 0, 'macs_vistas': 0, 'enlaces': 0})
        self.assertFalse({'macs_vistas', 'enlaces'} & set(pestanas(self.d.pc)))
        # cada una, en la que ya tiene algo de eso: el PC con un cable apuntado, el hipervisor con su tabla de MACs
        Enlace.objects.create(equipo_a=switch, equipo_b=self.d.pc, medio='cobre')
        MacVista.objects.create(switch=self.d.esxi, mac=self.d.mac_vm.direccion)
        self.assertEqual(pestanas(self.d.pc)['enlaces'], 1)
        self.assertNotIn('macs_vistas', pestanas(self.d.pc))
        self.assertEqual((pestanas(self.d.esxi)['macs_vistas'], pestanas(self.d.esxi)['puertos_red']), (1, 1))
        self.assertNotIn('enlaces', pestanas(self.d.esxi))
        r = self.abre(switch.get_absolute_url())
        urls = {p['clave']: p['url'] for p in r.context['pestanas']}
        self.assertEqual(urls['macs_vistas'], reverse('conexiones:macvista_lista') + f'?switch={switch.pk}')
        self.assertEqual(urls['enlaces'], reverse('conexiones:enlace_lista') + f'?maquina={switch.pk}')
        self.assertEqual(len(self.abre(urls['enlaces']).context['filter'].qs), 1)


class DondeSeVen(TestCase):
    """donde_se_ven(): de todas las máquinas a la vez, el switch que ve alguna de sus MACs (la vista más reciente) en
    un puerto que no es enlace; sin la tabla ARP."""

    @classmethod
    def setUpTestData(cls):
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        cls.sw1 = Maquina.objects.create(nombre='sw-planta-1', categoria=categoria['Switch'])
        cls.sw2 = Maquina.objects.create(nombre='sw-planta-2', categoria=categoria['Switch'])
        cls.fw = Maquina.objects.create(nombre='fw-ejemplo', categoria=categoria['Firewall'])
        cls.servidor = Maquina.objects.create(nombre='servidor-ejemplo', categoria=categoria['Servidor'])
        cls.puerto = {(s.nombre, n): PuertoRed.objects.create(maquina=s, puerto=n)
                      for s in (cls.sw1, cls.sw2) for n in ('Gi1/0/5', 'Gi1/0/48')}
        cls.puerto_fw = PuertoRed.objects.create(maquina=cls.fw, puerto='port1')
        MAC.objects.create(direccion='00:00:5e:00:53:10', maquina=cls.servidor)
        MAC.objects.create(direccion='00:00:5e:00:53:11', maquina=cls.servidor, descripcion='la otra tarjeta')

    def ve(self, switch, puerto, mac, minutos, origen=OrigenMacVista.SNMP):
        cuando = timezone.now() - timedelta(minutes=minutos)
        puerto = self.puerto[switch.nombre, puerto] if isinstance(puerto, str) else puerto
        return MacVista.objects.create(switch=switch, puerto=puerto, mac=mac, primera_vez=cuando, ultima_vez=cuando,
                                       origen=origen)

    def test_en_un_puerto_de_acceso(self):
        self.ve(self.sw1, 'Gi1/0/5', '00:00:5e:00:53:10', 5)
        self.assertEqual(donde_se_ven(), {self.servidor.pk: self.sw1.pk})

    def test_gana_la_vista_mas_reciente(self):
        self.ve(self.sw1, 'Gi1/0/5', '00:00:5e:00:53:10', 60)
        self.ve(self.sw2, 'Gi1/0/5', '00:00:5e:00:53:11', 5)       # la otra tarjeta, en otro switch
        self.assertEqual(donde_se_ven(), {self.servidor.pk: self.sw2.pk})

    def test_no_cuenta_un_uplink(self):
        """En el enlace entre los dos switches se ve todo lo que va detrás: no es donde está."""
        Enlace.objects.create(equipo_a=self.sw1, puerto_a=self.puerto['sw-planta-1', 'Gi1/0/48'], equipo_b=self.sw2,
                              puerto_b=self.puerto['sw-planta-2', 'Gi1/0/48'])
        self.ve(self.sw1, 'Gi1/0/48', '00:00:5e:00:53:10', 1)
        self.ve(self.sw2, 'Gi1/0/5', '00:00:5e:00:53:10', 30)
        self.assertEqual(donde_se_ven(), {self.servidor.pk: self.sw2.pk})
        # ni uno marcado a mano
        acceso = self.puerto['sw-planta-2', 'Gi1/0/5']
        acceso.es_enlace_manual = True
        acceso.save()
        self.assertEqual(donde_se_ven(), {})

    def test_no_cuenta_la_tabla_arp(self):
        """Aunque sea más reciente: la tabla ARP del cortafuegos dice su puerto, no el switch."""
        self.ve(self.sw1, 'Gi1/0/5', '00:00:5e:00:53:10', 60)
        self.ve(self.fw, self.puerto_fw, '00:00:5e:00:53:10', 1, origen=OrigenMacVista.ARP)
        self.assertEqual(donde_se_ven(), {self.servidor.pk: self.sw1.pk})
        MacVista.objects.filter(switch=self.sw1).delete()
        self.assertEqual(donde_se_ven(), {})

    def test_sin_puerto_no_cuenta(self):
        self.ve(self.sw1, None, '00:00:5e:00:53:10', 1)
        self.assertEqual(donde_se_ven(), {})

    def test_ni_la_del_propio_switch_ni_la_que_no_es_de_ninguna(self):
        MAC.objects.create(direccion='00:00:5e:00:53:01', maquina=self.sw1)
        MAC.objects.create(direccion='00:00:5e:00:53:02')                       # sin máquina
        for mac in ('00:00:5e:00:53:01', '00:00:5e:00:53:02', '00:00:5e:00:53:03'):
            self.ve(self.sw1, 'Gi1/0/5', mac, 1)
        self.assertEqual(donde_se_ven(), {})

    def test_tres_consultas_haya_las_que_haya(self):
        for i in range(5):
            maquina = Maquina.objects.create(nombre=f'servidor-ejemplo-{i}')
            MAC.objects.create(direccion=f'00:00:5e:00:53:{0x20 + i:02x}', maquina=maquina)
            self.ve(self.sw1 if i % 2 else self.sw2, 'Gi1/0/5', f'00:00:5e:00:53:{0x20 + i:02x}', i)
        with self.assertNumQueries(3):
            donde = donde_se_ven()
        self.assertEqual(len(donde), 5)
