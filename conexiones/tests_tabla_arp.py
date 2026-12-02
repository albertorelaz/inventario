"""
Pruebas de las MACs vistas de la tabla ARP (snmp.aplica_tabla_arp): a qué puerto del cortafuegos (o del router) está
conectado cada equipo.

- Por la API de un PAN-OS (las respuestas de mentira de escaner/tests_api_panos.py): cada MAC en el puerto que dice
  (el de una subinterfaz, el físico, con su VLAN), sin las del propio cortafuegos; firmadas «API»; una segunda
  lectura solo pone al día su última vez, sin repetir ni dejar historial.
- Por SNMP: por el ifIndex de la entrada, el puerto con ese nombre o, si es una subinterfaz, el de su interfaz física;
  una VLAN (SVI), un ifIndex que no se sabe o sin él, nada; sin crear puertos; las mismas consultas con más entradas.
- Con la tabla de MACs de un switch, que es más precisa: no se tocan sus filas, la del mismo equipo pasa a SNMP,
  «Conectada a» (y la ficha de una IP) la prefieren aunque sea más antigua, y no cuenta como que el equipo responda ni
  para los equipos desconocidos. La limpieza de los 365 días, como las de SNMP. La lista, su filtro y la ficha.
- El Excel global (exporta_global e importa_global): vuelven con su origen «Tabla ARP» (las demás, «Plantilla»), y la
  siguiente lectura las pone al día.

MACs de documentación (00:00:5E:00:53:xx) y 02:…; IPs privadas o de documentación; nombres inventados.
"""
import io
import tempfile
from datetime import timedelta
from pathlib import Path

from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from escaner.snmp import lectura as L
from escaner.snmp.aplica import API, aplica_lectura
from escaner.tests_api_panos import lectura_de_mentira
from maquinas.models import MAC, CategoriaMaquina, Maquina
from nucleo.historial import eventos, modelo_eventos
from nucleo.pruebas import PruebaWeb

from . import snmp
from .conectada import conectada_a, donde_se_ve
from .limpiezas import macs_vistas_que_ya_no_se_ven
from .models import MacVista, PuertoRed

PC = '00:00:5e:00:53:21'


def filas(maquina):
    return {(v.puerto.puerto if v.puerto else None, v.mac, v.vlan, v.origen)
            for v in MacVista.objects.filter(switch=maquina).select_related('puerto')}


class PorLaAPI(TestCase):
    @classmethod
    def setUpTestData(cls):
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        cls.fw = Maquina.objects.create(nombre='fw-sede', categoria=categoria['Firewall'])
        cls.pc = Maquina.objects.create(nombre='pc-recepcion', categoria=categoria['Sobremesa'])
        MAC.objects.create(direccion=PC, maquina=cls.pc)

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def lee(self, ahora=None):
        return aplica_lectura(Maquina.objects.get(pk=self.fw.pk), lectura_de_mentira(), ahora or self.ahora,
                              origen=API, de_red=True)

    def test_cada_mac_en_su_puerto(self):
        resumen = self.lee()
        self.assertEqual(filas(self.fw), {
            ('ethernet1/2', '00:00:5e:00:53:20', None, 'arp'), ('ethernet1/2', PC, None, 'arp'),
            # las de la subinterfaz ethernet1/2.20, en su puerto físico y con su VLAN (también la MAC aleatoria)
            ('ethernet1/2', '00:00:5e:00:53:50', 20, 'arp'), ('ethernet1/2', '02:00:00:00:30:77', 20, 'arp'),
            ('ethernet1/1', '00:00:5e:00:53:01', None, 'arp'),
        })      # sin la de su propia dirección secundaria (00:00:5e:00:53:05) ni la incompleta
        self.assertEqual((resumen.macs_arp_nuevas, resumen.macs_arp_al_dia), (5, 0))
        self.assertIn('5 MACs vistas por la tabla ARP nuevas y 0 puestas al día', resumen.texto())
        vista = MacVista.objects.get(mac=PC)
        self.assertEqual((vista.primera_vez, vista.ultima_vez, vista.get_origen_display()),
                         (self.ahora, self.ahora, 'Tabla ARP'))
        alta, = eventos(vista)
        self.assertEqual((alta['quien'], alta['motivo']), ('API', 'Tabla ARP de «fw-sede»'))
        # el PC, conectado a ese puerto del cortafuegos (ningún switch lo ve)
        donde = conectada_a(self.pc)
        self.assertEqual((donde.switch, donde.puerto.puerto, donde.arp), (self.fw, 'ethernet1/2', True))

    def test_otra_lectura_no_repite_ni_deja_historial(self):
        self.lee()
        Evento = modelo_eventos(MacVista)
        antes = Evento.objects.count()
        despues = self.ahora + timedelta(hours=1)
        resumen = self.lee(despues)
        self.assertEqual((resumen.macs_arp_nuevas, resumen.macs_arp_al_dia), (0, 5))
        self.assertEqual(MacVista.objects.filter(switch=self.fw).count(), 5)
        self.assertEqual(set(MacVista.objects.values_list('ultima_vez', flat=True)), {despues})
        self.assertEqual(MacVista.objects.get(mac=PC).primera_vez, self.ahora)
        self.assertEqual(Evento.objects.count(), antes)


class PorSNMP(TestCase):
    """Un router leído por SNMP: Gi0/1 (un puerto), Gi0/0.100 (una subinterfaz de Gi0/0) y Vlan10 (una SVI)."""

    @classmethod
    def setUpTestData(cls):
        cls.rt = Maquina.objects.create(nombre='rt-sede', categoria=CategoriaMaquina.objects.get(nombre='Router'))
        cls.puertos = {n: PuertoRed.objects.create(maquina=cls.rt, puerto=n) for n in ('Gi0/0', 'Gi0/1')}
        cls.interfaces = {1: L.Interfaz(1, 'GigabitEthernet0/1', tipo=6), 2: L.Interfaz(2, 'Gi0/0', tipo=6),
                          20: L.Interfaz(20, 'Gi0/0.100', tipo=135), 21: L.Interfaz(21, 'Gi0/0.200', tipo=135,
                                                                                    modo='acceso', vlan_acceso=200),
                          30: L.Interfaz(30, 'Vlan10', tipo=53)}

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def aplica(self, entradas, **mas):
        return snmp.aplica_tabla_arp(self.rt, entradas, self.ahora, interfaces=self.interfaces, **mas)

    def test_por_su_ifindex(self):
        r = self.aplica([
            L.EntradaArp('10.0.1.5', '00:00:5E:00:53:A1', 1),           # el puerto, por su nombre corto
            L.EntradaArp('10.0.1.7', '00:00:5e:00:53:a1', 1),           # la misma MAC con otra IP (proxy ARP): una
            L.EntradaArp('10.0.100.5', '00:00:5e:00:53:a2', 20),        # la subinterfaz: su puerto físico
            L.EntradaArp('10.0.200.5', '00:00:5e:00:53:a3', 21),        # con su VLAN, si se sabe
            L.EntradaArp('10.0.10.5', '00:00:5e:00:53:a4', 30),         # una SVI: no es un puerto
            L.EntradaArp('10.0.1.8', '00:00:5e:00:53:a5', 99),          # un ifIndex que no está en lo leído
            L.EntradaArp('10.0.1.9', '00:00:5e:00:53:a6', None),        # sin interfaz
            L.EntradaArp('10.0.1.1', '00:00:5e:00:53:a7', 1),           # la del propio router
            L.EntradaArp('10.0.1.6', '01:00:5e:00:00:01', 1),           # multidifusión
            L.EntradaArp('10.0.1.10', '00:00:00:00:00:00', 1),
            L.EntradaArp('10.0.1.11', 'no es una MAC', 1),
        ], propias=['10.0.1.1'])
        self.assertEqual(filas(self.rt), {('Gi0/1', '00:00:5e:00:53:a1', None, 'arp'),
                                          ('Gi0/0', '00:00:5e:00:53:a2', None, 'arp'),
                                          ('Gi0/0', '00:00:5e:00:53:a3', 200, 'arp')})
        self.assertEqual((r.creados, r.cambiados, r.puertos), (3, 0, 0))
        # no crea puertos
        self.assertEqual(PuertoRed.objects.filter(maquina=self.rt).count(), 2)
        firma = eventos(MacVista.objects.get(mac='00:00:5e:00:53:a1'))[0]
        self.assertEqual((firma['quien'], firma['motivo']), ('SNMP', 'Tabla ARP de «rt-sede»'))

    def test_las_mismas_consultas_con_mas_entradas(self):
        def entradas(desde, cuantas):
            return [L.EntradaArp(f'10.0.1.{n}', f'00:00:5e:00:53:{n:02x}', 1 + n % 2) for n in range(desde, cuantas)]
        self.aplica(entradas(0, 3))
        with CaptureQueriesContext(connection) as pocas:
            self.aplica(entradas(0, 6))
        with CaptureQueriesContext(connection) as muchas:
            self.aplica(entradas(0, 60))
        self.assertEqual(len(muchas.captured_queries), len(pocas.captured_queries))
        self.assertEqual(MacVista.objects.filter(switch=self.rt).count(), 60)

    def test_lo_de_la_tabla_de_macs_no_se_toca(self):
        """La misma MAC en el mismo puerto y VLAN por la tabla de MACs (un equipo que da las dos): no se toca su fila,
        ni su última vez (la tabla ARP no dice que responda). Y la que estaba por la tabla ARP, si luego la ve la tabla
        de MACs del mismo equipo, pasa a ser de ella."""
        antes = self.ahora - timedelta(days=1)
        de_macs = MacVista.objects.create(switch=self.rt, puerto=self.puertos['Gi0/1'], mac='00:00:5e:00:53:b1',
                                          origen='snmp', primera_vez=antes, ultima_vez=antes)
        r = self.aplica([L.EntradaArp('10.0.1.5', '00:00:5e:00:53:b1', 1),
                         L.EntradaArp('10.0.1.6', '00:00:5e:00:53:b2', 1)])
        self.assertEqual((r.creados, r.cambiados), (1, 0))
        de_macs.refresh_from_db()
        self.assertEqual((de_macs.origen, de_macs.ultima_vez), ('snmp', antes))
        # la tabla de MACs del router ve la de la tabla ARP: pasa a SNMP, con su historial
        snmp.aplica_tabla_macs(self.rt, [L.MacVista('00:00:5e:00:53:b2', 1)], self.ahora + timedelta(minutes=5),
                               interfaces=self.interfaces)
        vista = MacVista.objects.get(mac='00:00:5e:00:53:b2')
        self.assertEqual((vista.origen, MacVista.objects.filter(mac='00:00:5e:00:53:b2').count()), ('snmp', 1))
        self.assertEqual(eventos(vista)[0]['motivo'], 'Tabla de MACs de «rt-sede»')


class FrenteALaTablaDeMacs(PruebaWeb):
    """La tabla ARP de fw-sede ve el PC (d.pc) en su ethernet1/2; la tabla de MACs de sw-planta1, en su Gi1/0/5."""

    def setUp(self):
        super().setUp()
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.fw = Maquina.objects.create(nombre='fw-sede', categoria=categoria['Firewall'])
        self.sw = Maquina.objects.create(nombre='sw-planta1', categoria=categoria['Switch'])
        self.eth2 = PuertoRed.objects.create(maquina=self.fw, puerto='ethernet1/2')
        self.gi5 = PuertoRed.objects.create(maquina=self.sw, puerto='Gi1/0/5')
        self.ahora = timezone.now().replace(microsecond=0)
        self.mac = self.d.mac_pc.direccion

    def ve(self, maquina, puerto, origen, hace, mac=None, vlan=None):
        cuando = self.ahora - hace
        return MacVista.objects.create(switch=maquina, puerto=puerto, mac=mac or self.mac, vlan=vlan, origen=origen,
                                       primera_vez=cuando, ultima_vez=cuando)

    def test_conectada_a_prefiere_el_switch_aunque_sea_mas_antiguo(self):
        self.ve(self.fw, self.eth2, 'arp', timedelta(minutes=5))
        self.ve(self.sw, self.gi5, 'snmp', timedelta(days=2), vlan=10)
        donde = conectada_a(self.d.pc)
        self.assertEqual((donde.switch, donde.puerto, donde.arp), (self.sw, self.gi5, False))
        r = self.abre(self.d.pc.get_absolute_url())
        self.assertContains(r, f'<a href="{self.gi5.get_absolute_url()}">Gi1/0/5</a> (VLAN 10)')
        self.assertNotContains(r, 'por su tabla ARP')
        # sin la del switch, la del cortafuegos, diciendo de dónde sale
        MacVista.objects.filter(switch=self.sw).delete()
        donde = conectada_a(self.d.pc)
        self.assertEqual((donde.switch, donde.puerto, donde.arp), (self.fw, self.eth2, True))
        r = self.abre(self.d.pc.get_absolute_url())
        self.assertContains(r, f'<a href="{self.eth2.get_absolute_url()}">ethernet1/2</a>')
        self.assertContains(r, 'por su tabla ARP')

    def test_una_virtual_en_el_puerto_de_su_anfitrion_antes_que_en_la_tabla_arp(self):
        self.ve(self.fw, self.eth2, 'arp', timedelta(minutes=5), mac=self.d.mac_vm.direccion)
        self.assertTrue(conectada_a(self.d.vm).arp)
        MAC.objects.create(direccion='02:00:00:00:e5:01', maquina=self.d.esxi)
        self.ve(self.sw, self.gi5, 'snmp', timedelta(days=1), mac='02:00:00:00:e5:01')
        donde = conectada_a(self.d.vm)
        self.assertEqual((donde.switch, donde.por, donde.arp), (self.sw, self.d.esxi, False))

    def test_la_ficha_de_una_ip_dice_donde_se_ve_su_mac(self):
        self.ve(self.fw, self.eth2, 'arp', timedelta(minutes=5), vlan=20)
        url = self.d.ip_pc.get_absolute_url()
        r = self.abre(url)
        self.assertContains(r, f'en el puerto <a href="{self.eth2.get_absolute_url()}">ethernet1/2</a> de')
        self.assertContains(r, '(VLAN 20) <span class="text-secondary" title="Lo dice la tabla ARP de fw-sede')
        self.ve(self.sw, self.gi5, 'snmp', timedelta(days=3))
        r = self.abre(url)
        self.assertContains(r, f'en el puerto <a href="{self.gi5.get_absolute_url()}">Gi1/0/5</a> de')
        self.assertNotContains(r, 'por su tabla ARP')
        self.assertEqual(donde_se_ve('02-AA-BB-CC-DD-01').switch, self.sw)
        self.assertIsNone(donde_se_ve('no es una MAC'))
        # quien no ve las MACs vistas no lo ve
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Permission
        usuario = get_user_model().objects.create_user('sin.macs', '', None)
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=('view_direccionip', 'view_maquina')))
        self.client.force_login(usuario)
        r = self.abre(url)
        self.assertContains(r, 'MAC vista')
        self.assertNotContains(r, 'en el puerto')

    def test_no_cuenta_como_que_responda_ni_para_los_desconocidos(self):
        from escaner.vivas import vistos
        # un PC sin IPs que solo se ve en la tabla ARP: no se ha visto; en la tabla de MACs de un switch, sí
        solo = Maquina.objects.create(nombre='pc-solo-arp', categoria=self.d.pc.categoria)
        MAC.objects.create(direccion='00:00:5e:00:53:c1', maquina=solo)
        self.ve(self.fw, self.eth2, 'arp', timedelta(minutes=1), mac='00:00:5e:00:53:c1')
        self.assertEqual(vistos(Maquina.objects.filter(pk=solo.pk)), {})
        self.ve(self.sw, self.gi5, 'snmp', timedelta(hours=2), mac='00:00:5e:00:53:c1')
        self.assertEqual(vistos(Maquina.objects.filter(pk=solo.pk)), {solo.pk: self.ahora - timedelta(hours=2)})
        # una MAC de nadie en un puerto con pocas: la tabla ARP no da aviso U (su IP ya va a la cola con su aviso B)
        self.ve(self.fw, self.eth2, 'arp', timedelta(minutes=1), mac='00:00:5e:00:53:c2')
        r = snmp.desconocidos(self.fw, self.ahora)
        self.assertEqual((r.avisos, r.cola), ([], []))

    def test_la_limpieza_de_los_365_dias(self):
        vieja = self.ve(self.fw, self.eth2, 'arp', timedelta(days=400))
        a_mano = self.ve(self.fw, self.eth2, 'a_mano', timedelta(days=400), mac='00:00:5e:00:53:d1')
        reciente = self.ve(self.fw, self.eth2, 'arp', timedelta(days=10), mac='00:00:5e:00:53:d2')
        self.assertEqual(macs_vistas_que_ya_no_se_ven(self.ahora), 1)
        self.assertEqual(set(MacVista.objects.filter(switch=self.fw).values_list('pk', flat=True)),
                         {a_mano.pk, reciente.pk})
        self.assertFalse(MacVista.objects.filter(pk=vieja.pk).exists())

    def test_la_lista_su_filtro_y_la_pestana_del_cortafuegos(self):
        self.ve(self.fw, self.eth2, 'arp', timedelta(minutes=5))
        self.ve(self.sw, self.gi5, 'snmp', timedelta(minutes=5))
        lista = reverse('conexiones:macvista_lista')
        r = self.abre(f'{lista}?origen=arp')
        self.assertContains(r, 'Tabla ARP')
        self.assertContains(r, self.eth2.get_absolute_url())
        self.assertNotContains(r, self.gi5.get_absolute_url())
        # la pestaña «MACs vistas» del cortafuegos
        r = self.abre(self.fw.get_absolute_url())
        self.assertContains(r, f'{lista}?switch={self.fw.pk}')
        # la ficha de la MAC vista, con su origen
        r = self.abre(MacVista.objects.get(switch=self.fw).get_absolute_url())
        self.assertContains(r, 'Tabla ARP')


class ExcelGlobal(TestCase):
    """Las MACs vistas de la tabla ARP de un cortafuegos, por el Excel entero (exporta_global e importa_global en la
    instalación vacía, como en importacion/tests_global.py): vuelven como «Tabla ARP» (lo dice su columna Origen, que
    solo se exporta), no como «Plantilla». Si no, tras la ida y vuelta serían como las de la tabla de MACs de un
    switch para siempre: la lectura no las pondría al día, la limpieza no las borraría y «Conectada a» las
    preferiría."""

    def test_vuelven_de_la_tabla_arp(self):
        from importacion.tests_global import tablas
        instalacion = {m: list(m._default_manager.values_list('pk', flat=True)) for m in tablas(todas=True)}
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        fw = Maquina.objects.create(nombre='fw-sede', categoria=categoria['Firewall'])
        sw = Maquina.objects.create(nombre='sw-planta1', categoria=categoria['Switch'])
        pc = Maquina.objects.create(nombre='pc-recepcion', categoria=categoria['Sobremesa'])
        MAC.objects.create(direccion=PC, maquina=pc)
        ahora = timezone.now().replace(microsecond=0)
        hace = ahora - timedelta(days=3)
        aplica_lectura(fw, lectura_de_mentira(), hace, origen=API, de_red=True)
        gi5 = PuertoRed.objects.create(maquina=sw, puerto='Gi1/0/5')
        MacVista.objects.create(switch=sw, puerto=gi5, mac='00:00:5e:00:53:e1', origen='snmp', primera_vez=hace,
                                ultima_vez=hace)

        def vistas():
            return {(s, p, m, v): o for s, p, m, v, o in MacVista.objects.values_list(
                'switch__nombre', 'puerto__puerto', 'mac', 'vlan', 'origen')}
        antes = vistas()
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        fichero = str(Path(carpeta.name) / 'todo.xlsx')
        call_command('exporta_global', fichero, stdout=io.StringIO())
        # vacía, como recién instalada
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL DEFERRED')
            for m, pks in instalacion.items():
                cursor.execute(f'DELETE FROM {m._meta.db_table} WHERE NOT ({m._meta.pk.column} = ANY(%s))', [pks])
        call_command('importa_global', fichero, stdout=io.StringIO(), stderr=io.StringIO())
        # las del cortafuegos, de su tabla ARP; la del switch (SNMP), «Plantilla», como siempre
        self.assertEqual(vistas(), {k: 'arp' if o == 'arp' else 'plantilla' for k, o in antes.items()})
        self.assertEqual(sum(o == 'arp' for o in antes.values()), 5)
        # la siguiente lectura las pone al día, sin repetirlas, y el PC sigue «por su tabla ARP»
        fw = Maquina.objects.get(nombre='fw-sede')
        resumen = aplica_lectura(fw, lectura_de_mentira(), ahora, origen=API, de_red=True)
        self.assertEqual((resumen.macs_arp_nuevas, resumen.macs_arp_al_dia), (0, 5))
        self.assertEqual(set(MacVista.objects.filter(switch=fw).values_list('origen', 'ultima_vez')),
                         {('arp', ahora)})
        self.assertTrue(conectada_a(Maquina.objects.get(nombre='pc-recepcion')).arp)
