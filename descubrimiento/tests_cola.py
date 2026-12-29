"""
La cola de equipos descubiertos: cómo se apunta lo que ve la red (apuntar.apunta) y cómo se ve.

- Una fila por equipo, por su MAC o por su IP si no la tiene (y la base de datos no deja otra); al volver a verlo se
  pone al día.
- Las MACs aleatorias no crean fila (salvo las de QEMU/KVM), ni las de multidifusión ni la de todo ceros.
- Una IP sin registrar se da de alta en Revisar, salvo la de un rango DHCP, la de red o la de difusión.
- Uno revisado cuya máquina ya no lo tiene vuelve a pendiente al verlo, y su ficha dice con cuál se revisó.
- El fabricante, el sistema operativo, el segmento y el nº de serie que propone, sin una consulta por fila.
- La limpieza (30 y 180 días) y lo que pasa al borrar una IP.
- Sin «Añadir»; «Uso diario» revisa, sin borrar; en el menú, abre los pendientes; y lo que lista la comprobación
  de datos.

MACs de documentación (00:00:5E:00:53:xx) y fabricantes inventados.
"""
import io
from datetime import timedelta
from unittest import mock

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from maquinas.models import MAC, Fabricante, Maquina
from nucleo import registros
from nucleo.ficha import url_de
from nucleo.historial import eventos, modelo_eventos
from nucleo.menu import secciones
from nucleo.pruebas import ConsultasFijas, PruebaWeb, inet
from red.models import DireccionIP

from . import catalogo, limpiezas
from .apuntar import apunta, cuenta
from .comprobaciones import COMPROBACIONES, pendientes_con_mac_de_una_maquina
from .limpiezas import LIMPIEZAS, apps_encontradas_que_no_se_ven, equipos_descubiertos_que_no_se_ven
from .models import EquipoDescubierto

MAC_1, MAC_2, MAC_3 = '00:00:5e:00:53:01', '00:00:5e:00:53:02', '00:00:5e:00:53:03'


class Apuntar(PruebaWeb):
    def apunta(self, **datos):
        return apunta(**{'fuente': 'escaner', **datos})

    def test_una_fila_por_mac_que_se_pone_al_dia(self):
        antes = timezone.now() - timedelta(days=2)
        primero = self.apunta(mac='00-00-5E-00-53-01', ip='10.20.0.200', ahora=antes, nombre='impresora-planta2',
                              fabricante_detectado='Nimbo Redes, S.L.')
        self.assertTrue(primero.nuevo)
        e = primero.equipo
        self.assertEqual((e.mac, e.ip, e.estado, e.primera_vez, e.ultima_vez), (MAC_1, self.d.ip_revisar, 'pendiente',
                                                                                antes, antes))
        # otra vez, desde un switch, en otra IP y sin nombre: la misma fila, con lo nuevo y sin perder el nombre
        visto = self.apunta(mac=MAC_1, ip=self.d.ip_candidata, fuente='snmp_macs', visto_por=self.d.esxi,
                            modelo_detectado='Impresora 9000')
        self.assertFalse(visto.nuevo)
        e.refresh_from_db()
        self.assertEqual(EquipoDescubierto.objects.filter(mac=MAC_1).count(), 1)
        self.assertEqual((e.ip, e.fuente, e.visto_por, e.nombre, e.modelo_detectado, e.primera_vez),
                         (self.d.ip_candidata, 'snmp_macs', self.d.esxi, 'impresora-planta2', 'Impresora 9000', antes))
        self.assertGreater(e.ultima_vez, antes)
        # uno antiguo (un resultado de escaneo de hace un mes) no pisa lo de después, pero adelanta la primera vez
        hace_un_mes = timezone.now() - timedelta(days=30)
        self.apunta(mac=MAC_1, ip='10.20.0.201', fuente='resultado', ahora=hace_un_mes, nombre='otro-nombre')
        e.refresh_from_db()
        self.assertEqual((e.ip, e.fuente, e.nombre, e.primera_vez), (self.d.ip_candidata, 'snmp_macs',
                                                                    'impresora-planta2', hace_un_mes))

    def test_una_fila_por_ip_si_no_hay_mac_y_luego_trae_su_mac(self):
        sin_mac = self.apunta(ip='10.20.0.200', nombre='equipo-enrutado').equipo
        self.assertEqual(self.apunta(ip='10.20.0.200').equipo, sin_mac)
        self.assertEqual(EquipoDescubierto.objects.count(), 1)
        # visto después con su MAC (la tabla ARP de un router): es él
        con_mac = self.apunta(ip='10.20.0.200', mac=MAC_2, fuente='snmp_arp').equipo
        self.assertEqual((con_mac.pk, con_mac.mac), (sin_mac.pk, MAC_2))
        # y visto otra vez solo por la IP (un ping), sigue siendo él
        self.assertEqual(self.apunta(ip='10.20.0.200').equipo.pk, sin_mac.pk)
        self.assertEqual(EquipoDescubierto.objects.count(), 1)

    def test_la_base_de_datos_no_deja_otra_fila(self):
        EquipoDescubierto.objects.create(mac=MAC_1, fuente='escaner')
        EquipoDescubierto.objects.create(ip=self.d.ip_revisar, fuente='escaner')
        for datos in ({'mac': MAC_1}, {'ip': self.d.ip_revisar}, {}):
            with self.subTest(datos), self.assertRaises(IntegrityError), transaction.atomic():
                EquipoDescubierto.objects.create(fuente='escaner', **datos)
        # con MAC, la misma IP sí (dos equipos que la han usado)
        EquipoDescubierto.objects.create(mac=MAC_2, ip=self.d.ip_revisar, fuente='escaner')

    def test_lo_que_ya_esta_en_el_inventario_no_entra(self):
        """Ni una MAC que es de una máquina ni, sin MAC, una IP que es de una. La IP con la que se ve esa MAC, si no
        está registrada, sí se da de alta como lo hace el escáner (escaner/altas.py): Asignada y enlazada a esa
        máquina o, si la máquina está excluida del descubrimiento, en Revisar (puede ser otra IP suya); la de un
        rango DHCP, no."""
        MAC.objects.create(direccion=MAC_1, maquina=self.d.pc)
        r = self.apunta(mac=MAC_1, ip='10.20.0.202')
        self.assertIsNone(r.equipo)
        self.assertIn('La MAC 00:00:5E:00:53:01 es de «OFICINAPC042»: ya está en el inventario.', r.texto)
        self.assertIn('La IP 10.20.0.202 no estaba registrada: se ha dado de alta como Asignada, enlazada a '
                      '«OFICINAPC042» por su MAC.', r.texto)
        ip = DireccionIP.objects.get(direccion__host_es='10.20.0.202')
        self.assertEqual((r.ip, ip.estado, ip.mac_vista, ip.maquina), (ip, 'asignada', MAC_1, self.d.pc))
        self.assertEqual(eventos(ip)[0]['motivo'], 'Alta automática en Asignada: la ha visto el descubrimiento '
                         '(Escáner (ARP o ping)) con la MAC 00:00:5E:00:53:01 y no estaba registrada. Enlazada a '
                         'OFICINAPC042 por su MAC.')
        # la de una máquina excluida del descubrimiento, en Revisar y sin máquina
        Maquina.objects.filter(pk=self.d.pc.pk).update(excluir_descubrimiento=True)
        r = self.apunta(mac=MAC_1, ip='10.20.0.203')
        self.assertIn('La IP 10.20.0.203 no estaba registrada: se ha dado de alta en Revisar (puede ser otra IP de '
                      '«OFICINAPC042»).', r.texto)
        ip = DireccionIP.objects.get(direccion__host_es='10.20.0.203')
        self.assertEqual((ip.estado, ip.mac_vista, ip.maquina), ('revisar', MAC_1, None))
        Maquina.objects.filter(pk=self.d.pc.pk).update(excluir_descubrimiento=False)
        # la segunda vez ya está registrada: nada más
        self.assertEqual(self.apunta(mac=MAC_1, ip='10.20.0.202').texto,
                         'La MAC 00:00:5E:00:53:01 es de «OFICINAPC042»: ya está en el inventario.')
        registradas = DireccionIP.objects.count()
        self.assertIsNone(self.apunta(mac=MAC_1, ip='10.20.1.250').ip)
        self.assertEqual(DireccionIP.objects.count(), registradas)
        r = self.apunta(ip='10.20.0.171')
        self.assertIsNone(r.equipo)
        self.assertIn('La IP 10.20.0.171 es de «OFICINAPC042»', r.texto)
        # una MAC que no es de nadie en la IP de una máquina sí: es otro equipo
        self.assertTrue(self.apunta(mac=MAC_2, ip='10.20.0.171').nuevo)
        self.assertFalse(EquipoDescubierto.objects.filter(mac=MAC_1).exists())

    def test_d36_que_macs_cuentan(self):
        for mac, sirve in (('00:00:5e:00:53:10', True), ('52:54:00:12:34:56', True), ('02:aa:bb:cc:dd:01', False),
                           ('06:00:00:00:00:01', False), ('da:a1:19:00:00:01', False), ('fe:00:00:00:00:01', False),
                           ('01:00:5e:00:00:fb', False), ('ff:ff:ff:ff:ff:ff', False), ('00:00:00:00:00:00', False)):
            with self.subTest(mac):
                self.assertEqual(cuenta(mac), sirve)
        r = self.apunta(mac='02:aa:bb:cc:dd:77')
        self.assertIsNone(r.equipo)
        self.assertIn('La MAC 02:AA:BB:CC:DD:77 es aleatoria', r.texto)
        self.assertTrue(self.apunta(mac='52:54:00:12:34:56').nuevo)       # una virtual de QEMU/KVM
        # con una IP que se registra, un móvil con MAC aleatoria se apunta por la IP, sin MAC
        e = self.apunta(mac='da:a1:19:00:00:01', ip='10.20.0.200').equipo
        self.assertEqual((e.mac, e.ip), (None, self.d.ip_revisar))

    def test_d37_una_ip_sin_registrar(self):
        r = self.apunta(mac=MAC_1, ip='10.20.0.50', nombre='nuevo-equipo')
        ip = DireccionIP.objects.get(direccion__host_es='10.20.0.50')
        self.assertEqual((ip.estado, str(ip.direccion), ip.mac_vista, ip.maquina), ('revisar', '10.20.0.50/23', MAC_1,
                                                                                   None))
        self.assertEqual(r.equipo.ip, ip)
        self.assertIn('La IP 10.20.0.50 no estaba registrada: se ha dado de alta en Revisar.', r.texto)
        evento = modelo_eventos(DireccionIP).objects.filter(pgh_obj_id=ip.pk).select_related('pgh_context').get()
        self.assertIn('la ha visto el descubrimiento (Escáner (ARP o ping)) con la MAC 00:00:5E:00:53:01',
                      evento.pgh_context.metadata['motivo'])

    def test_d37_las_que_no_se_registran(self):
        registradas = DireccionIP.objects.count()
        # del rango DHCP, la de red y la de difusión de su segmento, y fuera de todos los segmentos
        for ip, motivo in (('10.20.1.250', 'es de un rango DHCP'),
                           ('10.20.0.0', 'es la dirección de red de 10.20.0.0/23'),
                           ('10.20.1.255', 'es la dirección de difusión de 10.20.0.0/23'),
                           ('172.31.0.9', 'no cae en ningún segmento')):
            with self.subTest(ip):
                r = self.apunta(ip=ip)
                self.assertIsNone(r.equipo)
                self.assertEqual(r.texto, f'La IP {ip} {motivo}: no se da de alta en Revisar y, sin una MAC que '
                                          f'cuente, el equipo no se apunta.')
                r = self.apunta(ip=ip, mac='02:aa:bb:cc:dd:51')              # una aleatoria tampoco cuenta
                self.assertIsNone(r.equipo)
        # con una MAC que cuenta, solo por la MAC
        r = self.apunta(ip='10.20.1.250', mac=MAC_3)
        self.assertEqual((r.equipo.mac, r.equipo.ip), (MAC_3, None))
        self.assertIn('La IP 10.20.1.250 es de un rango DHCP: no se da de alta en Revisar y el equipo se apunta solo '
                      'por su MAC.', r.texto)
        self.assertEqual(DireccionIP.objects.count(), registradas)

    def test_d37_una_ip_que_solo_cae_en_un_contenedor(self):
        """Un segmento que agrupa a otros (10.20.0.0/16) no cuenta: el escáner no lo recorre, y la IP se quedaría
        con su máscara (DireccionIP.clean tampoco lo usa)."""
        self.assertTrue(self.d.contenedor.es_contenedor)
        r = self.apunta(ip='10.20.5.5', mac=MAC_1)
        self.assertEqual((r.equipo.mac, r.equipo.ip), (MAC_1, None))
        self.assertIn('La IP 10.20.5.5 no cae en ningún segmento', r.texto)
        self.assertFalse(DireccionIP.objects.filter(direccion__host_es='10.20.5.5').exists())
        # la que cae también en uno de dentro, con la máscara de ese
        self.assertEqual(str(self.apunta(ip='10.20.0.51', mac=MAC_2).equipo.ip.direccion), '10.20.0.51/23')

    def test_visto_en_una_ip_que_no_se_registra_se_queda_sin_ip(self):
        """Cada vez que se ve, su fila toma la IP con la que se ha visto; si esa no se registra (DHCP, la de red
        o la de difusión), se queda sin IP: la de antes ya no es la suya (al asociarlo, pasaría a la máquina)."""
        antes = timezone.now() - timedelta(hours=1)
        e = self.apunta(mac=MAC_1, ip='10.20.0.52', ahora=antes).equipo
        self.assertEqual(str(e.ip), '10.20.0.52')
        r = self.apunta(mac=MAC_1, ip='10.20.1.250')
        e.refresh_from_db()
        self.assertIsNone(e.ip)
        self.assertIn('Se queda sin IP: la de antes (10.20.0.52) ya no es la suya.', r.texto)
        self.assertTrue(DireccionIP.objects.filter(direccion__host_es='10.20.0.52').exists())   # la IP sigue
        # visto sin IP (una tabla de MACs), la conserva; un resultado antiguo no pisa lo de después
        self.apunta(mac=MAC_1, ip='10.20.0.52')
        self.apunta(mac=MAC_1, fuente='snmp_macs')
        self.apunta(mac=MAC_1, ip='10.20.1.251', ahora=antes)
        e.refresh_from_db()
        self.assertEqual(str(e.ip), '10.20.0.52')

    def test_sin_mac_ni_ip_o_mal_escritas(self):
        for datos in ({}, {'mac': 'no-es-una-mac'}, {'ip': '10.20.0.999'}):
            with self.subTest(datos):
                self.assertIsNone(self.apunta(**datos).equipo)
        with self.assertRaises(ValueError):
            apunta(fuente='a_mano', mac=MAC_1)
        with self.assertRaises(TypeError):
            apunta(fuente='escaner', mac=MAC_1, color='rojo')

    def revisado(self, **datos):
        e = self.apunta(**datos).equipo
        EquipoDescubierto.objects.filter(pk=e.pk).update(estado='dado_de_alta', maquina=self.d.pc,
                                                          revisado=timezone.now(), revisado_por=self.admin)
        e.refresh_from_db()
        return e

    def test_d35_vuelve_a_pendiente_si_su_maquina_ya_no_lo_tiene(self):
        # con MAC: mientras la máquina la tiene, sigue dado de alta
        e = self.revisado(mac=MAC_1, ip='10.20.0.200')
        mac = MAC.objects.create(direccion=MAC_1, maquina=self.d.pc)
        self.apunta(mac=MAC_1)
        e.refresh_from_db()
        self.assertEqual(e.estado, 'dado_de_alta')
        # sin la MAC, vuelve
        mac.delete()
        r = self.apunta(mac=MAC_1)
        e.refresh_from_db()
        self.assertEqual((e.estado, e.maquina), ('pendiente', self.d.pc))
        self.assertIn('Vuelve a pendiente: «OFICINAPC042» ya no lo tiene.', r.texto)
        self.assertTrue(e.volvio())
        self.assertContains(self.abre(e.get_absolute_url()), 'pero esa máquina ya no lo tiene: ha vuelto a pendiente.')

    def test_d35_sin_mac_la_ip_ya_no_es_suya_o_se_borra_la_maquina(self):
        e = self.revisado(ip=self.d.ip_revisar)
        DireccionIP.objects.filter(pk=self.d.ip_revisar.pk).update(maquina=self.d.pc)      # se dio de alta con ella
        self.d.ip_revisar.refresh_from_db()
        self.apunta(ip=self.d.ip_revisar)
        e.refresh_from_db()
        self.assertEqual(e.estado, 'dado_de_alta')
        DireccionIP.objects.filter(pk=self.d.ip_revisar.pk).update(maquina=self.d.vm)
        self.d.ip_revisar.refresh_from_db()
        self.apunta(ip=self.d.ip_revisar)
        e.refresh_from_db()
        self.assertEqual(e.estado, 'pendiente')
        # con la máquina borrada: la ficha dice con cuál se revisó (por su historial)
        otro = self.revisado(mac=MAC_2)
        maquina = Maquina.objects.create(nombre='EQUIPO-QUE-SE-BORRA')
        EquipoDescubierto.objects.filter(pk=otro.pk).update(maquina=maquina)
        maquina.delete()
        self.apunta(mac=MAC_2)
        otro.refresh_from_db()
        self.assertEqual((otro.estado, otro.maquina), ('pendiente', None))
        self.assertEqual(otro.revisado_con(), ('EQUIPO-QUE-SE-BORRA', None))
        self.assertContains(self.abre(otro.get_absolute_url()), '«EQUIPO-QUE-SE-BORRA», que ya no existe,')

    def test_los_ignorados_siguen_ignorados(self):
        e = self.apunta(mac=MAC_1).equipo
        EquipoDescubierto.objects.filter(pk=e.pk).update(estado='ignorado', motivo='Móvil de una visita')
        self.apunta(mac=MAC_1)
        e.refresh_from_db()
        self.assertEqual(e.estado, 'ignorado')

    def test_el_historial_no_cuenta_cuando_se_vio_ni_de_donde(self):
        e = self.apunta(mac=MAC_1, nombre='uno').equipo
        eventos = modelo_eventos(EquipoDescubierto).objects.filter(pgh_obj_id=e.pk)
        self.assertEqual(eventos.count(), 1)
        self.apunta(mac=MAC_1, fuente='snmp_vecino', visto_por=self.d.esxi)
        self.assertEqual(eventos.count(), 1)
        self.apunta(mac=MAC_1, nombre='otro')
        self.assertEqual(eventos.count(), 2)


class Calcula(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.nimbo = Fabricante.objects.create(nombre='Nimbo')
        cls.nimbo_redes = Fabricante.objects.create(nombre='Nimbo Redes')
        cls.acme = Fabricante.objects.create(nombre='Acme')
        cls.acmenet = Fabricante.objects.create(nombre='Acmenet')

    def fabricante(self, detectado='', mac=None, prefijos=None):
        e = EquipoDescubierto.objects.create(mac=mac or MAC_1, fabricante_detectado=detectado, fuente='escaner')
        try:
            return catalogo.calcula([e], prefijos=prefijos or {})[e.pk]
        finally:
            e.delete()

    def test_normaliza_sin_forma_juridica(self):
        for texto, normal in (('Nimbo Redes, S.L.', 'nimbo redes'), ('ACME Inc.', 'acme'), ('Ácmé  Co., Ltd.', 'acme'),
                              ('Nimbo Redes S.A.U.', 'nimbo redes'), ('Acmenet GmbH & Co. KG', 'acmenet'), ('', '')):
            with self.subTest(texto):
                self.assertEqual(catalogo.normaliza(texto), normal)

    def test_d42_el_fabricante(self):
        casos = (('Nimbo Redes, S.L.', self.nimbo_redes), ('NIMBO', self.nimbo),
                 # el más largo por el que empieza, palabra a palabra
                 ('Nimbo Redes Ibérica', self.nimbo_redes), ('Nimbo Cloud', self.nimbo), ('Acme Labs Inc.', self.acme),
                 # dos que se parecen: «Acmenet» no es «Acme», ni «Acmenetworks» es «Acmenet»
                 ('Acmenet', self.acmenet), ('Acmenetworks', None), ('Otra marca', None))
        for detectado, esperado in casos:
            with self.subTest(detectado):
                c = self.fabricante(detectado)
                self.assertEqual((c.fabricante, c.por), (esperado, 'detectado' if esperado else ''))

    def test_d42_por_la_mac(self):
        prefijos = {'00005E': 'Acmenet Systems, Inc.'}
        c = self.fabricante('', MAC_1, prefijos)
        self.assertEqual((c.fabricante, c.por, c.de_la_mac), (self.acmenet, 'MAC', 'Acmenet Systems, Inc.'))
        # lo detectado manda sobre la MAC
        self.assertEqual(self.fabricante('Nimbo', MAC_1, prefijos).fabricante, self.nimbo)
        # el de la MAC que no está en el catálogo se ve, sin fabricante
        c = self.fabricante('', MAC_1, {'00005E': 'Fabricante Desconocido Ltd'})
        self.assertEqual((c.fabricante, c.de_la_mac), (None, 'Fabricante Desconocido Ltd'))
        # sin tabla inyectada, la del escáner (escaner/sondas.fabricante)
        with mock.patch('nucleo.fabricantes.tabla', return_value=({'00005E': 'Nimbo Redes S.L.'}, [6])):
            self.assertEqual(catalogo.de_la_mac(MAC_1), 'Nimbo Redes S.L.')

    def test_d42_los_textos_que_lo_identifican(self):
        """Los «Textos que lo identifican» del fabricante cuentan como su nombre."""
        Fabricante.objects.filter(pk=self.nimbo.pk).update(textos='Nimbus Networks, NMB')
        self.assertEqual(self.fabricante('NMB Ltd').fabricante, self.nimbo)
        self.assertEqual(self.fabricante('Nimbus Networks Europe').fabricante, self.nimbo)

    def test_d42_el_sistema_del_catalogo(self):
        """El sistema operativo: el nombre del del catálogo que casa con lo detectado (por su nombre o sus textos, o
        el más largo por el que empieza), con una consulta para todos los equipos; si no casa, «Sin clasificar»."""
        from maquinas.models import SistemaOperativo
        SistemaOperativo.objects.create(nombre='Debian 12', familia='linux', textos='Debian GNU/Linux 12')
        SistemaOperativo.objects.create(nombre='Windows 11 Pro', familia='windows',
                                        textos='Microsoft Windows 11 Pro')
        equipos = [EquipoDescubierto.objects.create(mac=f'00:00:5e:00:53:{i:02x}', sistema_detectado=texto,
                                                    fuente='escaner')
                   for i, texto in enumerate(('Debian GNU/Linux 12 (bookworm)', 'microsoft windows 11 pro',
                                              'Linux 6.1', ''), start=0x10)]
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as consultas:
            calculados = catalogo.calcula(equipos, prefijos={})
        self.assertEqual(sum('"maquinas_sistemaoperativo"' in c['sql'] for c in consultas.captured_queries), 1)
        self.assertEqual([calculados[e.pk].sistema for e in equipos],
                         ['Debian 12', 'Windows 11 Pro', 'Sin clasificar', ''])
        self.assertEqual(catalogo.sistema_operativo('Debian GNU/Linux 12'), 'Debian 12')

    def test_d42_sistema_segmento_y_nº_de_serie(self):
        e = apunta(fuente='escaner', mac=MAC_1, ip='10.20.0.200', sistema_detectado='Linux 6.1', num_serie='SERIE-0001')
        c = catalogo.calcula([e.equipo])[e.equipo.pk]
        self.assertEqual((c.sistema, c.segmento, c.propuesta), ('Sin clasificar', self.d.segmento, self.d.esxi))
        self.assertEqual(catalogo.sistema_operativo(''), '')
        for relleno in ('To be filled by O.E.M.', 'Default string', '0', 'ABC', '00000000', 'System Serial Number',
                        'XXXXXXXXXX', ' '):
            with self.subTest(relleno):
                self.assertEqual(catalogo.serie_util(relleno), '')
        self.assertEqual(catalogo.serie_util(' SN-12345 '), 'SN-12345')
        # dos máquinas con el mismo nº de serie (solo puede pasar si una es virtual): no propone ninguna
        Maquina.objects.create(nombre='OTRA-CON-LA-MISMA', tipo='virtual', num_serie='serie-0001')
        self.assertIsNone(catalogo.calcula([e.equipo])[e.equipo.pk].propuesta)

    def test_en_la_lista_y_la_ficha(self):
        e = apunta(fuente='escaner', mac=MAC_1, ip='10.20.0.200', fabricante_detectado='Nimbo Redes S.L.',
                   sistema_detectado='Linux', num_serie='SERIE-0001').equipo
        r = self.abre(url_de(EquipoDescubierto, 'lista'))
        html = r.content.decode()
        for trozo in ('00:00:5E:00:53:01', '10.20.0.200', '>Nimbo Redes</a>', 'Sin clasificar', '10.20.0.0/23',
                      '(su nº de serie)', 'esxi01'):
            self.assertIn(trozo, html)
        r = self.abre(e.get_absolute_url())
        self.assertContains(r, 'Lo que se calcula')
        self.assertContains(r, 'Se propone asociarlo a')


class SinUnaConsultaPorFila(ConsultasFijas):
    def test_la_lista(self):
        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                apunta(fuente='snmp_macs', mac=f'00:00:5e:00:53:{i + 16:02x}', ip=f'10.20.0.{20 + i}',
                       visto_por=self.d.esxi, fabricante_detectado='Acme Inc.', num_serie=f'SN-LISTA-{i:04d}',
                       sistema_detectado='Linux')
                Maquina.objects.create(nombre=f'CON-SERIE-{i}', num_serie=f'SN-LISTA-{i:04d}')
        lista = url_de(EquipoDescubierto, 'lista')
        self.no_crecen([lista, f'{lista}?estado=', f'{lista}?q=10.20', f'{lista}?segmento={self.d.segmento.pk}'], crea)


class Limpieza(PruebaWeb):
    def test_d43_plazos(self):
        ahora = timezone.now()

        def equipo(mac, estado, dias):
            return EquipoDescubierto.objects.create(mac=mac, fuente='escaner', estado=estado,
                                                    ultima_vez=ahora - timedelta(days=dias))
        se_van = [equipo('00:00:5e:00:53:21', 'pendiente', 31), equipo('00:00:5e:00:53:22', 'ignorado', 181)]
        se_quedan = [equipo('00:00:5e:00:53:23', 'pendiente', 29), equipo('00:00:5e:00:53:24', 'ignorado', 179),
                     equipo('00:00:5e:00:53:25', 'dado_de_alta', 1000), equipo('00:00:5e:00:53:26', 'asociado', 1000)]
        self.assertEqual(LIMPIEZAS, [equipos_descubiertos_que_no_se_ven, apps_encontradas_que_no_se_ven])
        self.assertEqual(equipos_descubiertos_que_no_se_ven(ahora), 2)
        self.assertEqual(set(EquipoDescubierto.objects.all()), set(se_quedan))
        self.assertFalse(EquipoDescubierto.objects.filter(pk__in=[e.pk for e in se_van]).exists())
        self.assertEqual((limpiezas.DIAS_PENDIENTE, limpiezas.DIAS_IGNORADO), (30, 180))
        self.assertEqual(equipos_descubiertos_que_no_se_ven(ahora), 0)

    def test_en_los_registros_de_nucleo(self):
        """nucleo encuentra solas la limpieza y las comprobaciones del descubrimiento (nucleo/registros.py):
        limpieza_diaria borra lo que ya no se ve y comprueba_datos lista los pendientes cuya MAC ya es de una
        máquina."""
        self.assertEqual([r.funcion for r in registros.limpiezas() if r.app == 'Descubrimiento'], LIMPIEZAS)
        self.assertEqual([r.funcion for r in registros.comprobaciones() if r.app == 'Descubrimiento'],
                         COMPROBACIONES)
        viejo = EquipoDescubierto.objects.create(mac='00:00:5e:00:53:21', fuente='escaner',
                                                 ultima_vez=timezone.now() - timedelta(days=31))
        salida = io.StringIO()
        call_command('limpieza_diaria', stdout=salida)
        self.assertIn('Equipos descubiertos pendientes que no se ven desde hace 30 días e ignorados que no se ven '
                      'desde hace 180: 1 fila', salida.getvalue())
        self.assertFalse(EquipoDescubierto.objects.filter(pk=viejo.pk).exists())
        EquipoDescubierto.objects.create(mac='00:00:5e:00:53:27', fuente='escaner')
        MAC.objects.create(direccion='00:00:5e:00:53:27', maquina=self.d.pc)
        salida = io.StringIO()
        call_command('comprueba_datos', stdout=salida)
        self.assertIn('Equipos descubiertos pendientes cuya MAC ya es de una máquina: 1', salida.getvalue())
        self.assertIn('Su MAC 00:00:5E:00:53:27 es de «OFICINAPC042»: asócialo a ella.', salida.getvalue())

    def test_d43_al_borrar_una_ip(self):
        ip = DireccionIP.objects.create(direccion=inet('10.20.0.90/23'), estado='revisar')
        solo_ip = EquipoDescubierto.objects.create(ip=ip, fuente='escaner')
        con_mac = EquipoDescubierto.objects.create(ip=ip, mac=MAC_1, fuente='escaner')
        otra = EquipoDescubierto.objects.create(ip=self.d.ip_revisar, fuente='escaner')
        r = self.client.post(url_de(DireccionIP, 'borrar', ip.pk))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(EquipoDescubierto.objects.filter(pk=solo_ip.pk).exists())
        con_mac.refresh_from_db()
        self.assertIsNone(con_mac.ip)
        self.assertTrue(EquipoDescubierto.objects.filter(pk=otra.pk).exists())
        # también al borrar varias de una vez
        DireccionIP.objects.filter(pk=self.d.ip_revisar.pk).delete()
        self.assertFalse(EquipoDescubierto.objects.filter(pk=otra.pk).exists())


class Paginas(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.pendiente = apunta(fuente='escaner', mac=MAC_1, ip='10.20.0.200', nombre='pendiente-1').equipo
        cls.visto = apunta(fuente='snmp_macs', mac=MAC_2, visto_por=cls.d.esxi, nombre='visto-por-esxi').equipo
        cls.ignorado = apunta(fuente='resultado', mac=MAC_3, ip='192.168.50.7', nombre='ignorado-1').equipo
        EquipoDescubierto.objects.filter(pk=cls.ignorado.pk).update(estado='ignorado', motivo='Es de una visita')
        EquipoDescubierto.objects.filter(pk=cls.visto.pk).update(estado='asociado', maquina=cls.d.pc)

    def nombres(self, url):
        return {str(e) for e in self.abre(url).context['table'].data}

    def test_en_el_menu_y_abre_los_pendientes(self):
        opciones = dict((s, o) for s, _, o in secciones())['Descubrimiento']
        self.assertEqual([o[0] for o in opciones], ['Equipos descubiertos', 'Apps encontradas', 'Servicios expuestos',
                                                    'Perfiles de acceso'])
        lista = url_de(EquipoDescubierto, 'lista')
        r = self.abre(lista)
        self.assertEqual({str(e) for e in r.context['table'].data}, {'pendiente-1'})
        self.assertContains(r, 'name="estado" value="pendiente" checked><span>Pendiente</span>')
        self.assertEqual(r.context['url_exportar'], f'{lista}exportar/?estado=pendiente&')
        self.assertEqual(r.context['menu_url_activa'], lista)
        # sin ningún estado marcado (el formulario manda los demás filtros, aunque estén vacíos: «?q=»), o un enlace
        # con «?estado=» o cualquier otro filtro: todos
        todos = {'pendiente-1', 'visto-por-esxi', 'ignorado-1'}
        self.assertEqual(self.nombres(f'{lista}?q='), todos)
        self.assertEqual(self.nombres(f'{lista}?estado='), todos)
        self.assertEqual(self.nombres(f'{lista}?estado=ignorado'), {'ignorado-1'})

    def test_filtros(self):
        lista = url_de(EquipoDescubierto, 'lista')
        for filtro, esperado in ((f'fuente=resultado', {'ignorado-1'}),
                                 (f'segmento={self.d.segmento.pk}', {'pendiente-1'}),
                                 (f'segmento={self.d.segmento_sin.pk}', {'ignorado-1'}),
                                 (f'visto_por={self.d.esxi.pk}', {'visto-por-esxi'}),
                                 (f'maquina={self.d.pc.pk}', {'visto-por-esxi'}),
                                 (f'ip={self.d.ip_revisar.pk}', {'pendiente-1'}),
                                 ('q=00-00-5e-00-53-03', {'ignorado-1'}), ('q=192.168', {'ignorado-1'}),
                                 ('q=pendiente', {'pendiente-1'})):
            with self.subTest(filtro):
                self.assertEqual(self.nombres(f'{lista}?{filtro}'), esperado)

    def test_relacionado_en_la_maquina_y_la_ip(self):
        textos = {r['texto']: r for r in self.abre(self.d.pc.get_absolute_url()).context['relacionados']}
        self.assertEqual(textos['Equipos descubiertos (revisados con ella)']['url'],
                         f'{url_de(EquipoDescubierto, "lista")}?maquina={self.d.pc.pk}')
        textos = {r['texto']: r for r in self.abre(self.d.esxi.get_absolute_url()).context['relacionados']}
        self.assertEqual(textos['Equipos descubiertos (vistos por ella)']['n'], 1)
        textos = {r['texto']: r for r in self.abre(self.d.ip_revisar.get_absolute_url()).context['relacionados']}
        self.assertEqual(textos['Equipos descubiertos']['n'], 1)

    def test_d39_sin_anadir_y_uso_diario_revisa_sin_borrar(self):
        self.assertIsNone(url_de(EquipoDescubierto, 'nuevo'))
        self.assertNotContains(self.abre(url_de(EquipoDescubierto, 'lista')), 'Añadir')
        diario = self.usuario_con_grupo('Uso diario')
        self.assertTrue(diario.has_perm('descubrimiento.change_equipodescubierto'))
        self.assertFalse(diario.has_perm('descubrimiento.add_equipodescubierto'))
        self.assertFalse(diario.has_perm('descubrimiento.delete_equipodescubierto'))
        self.client.force_login(diario)
        e = self.pendiente
        ficha = self.abre(e.get_absolute_url())
        self.assertContains(ficha, 'Editar')
        self.assertNotContains(ficha, url_de(EquipoDescubierto, 'borrar', e.pk))
        self.abre(url_de(EquipoDescubierto, 'editar', e.pk))
        self.abre(url_de(EquipoDescubierto, 'historial', e.pk))
        self.abre(url_de(EquipoDescubierto, 'borrar', e.pk), 403)
        self.assertEqual(self.client.post(url_de(EquipoDescubierto, 'borrar', e.pk)).status_code, 403)
        self.assertTrue(EquipoDescubierto.objects.filter(pk=e.pk).exists())

    def test_solo_lectura_solo_ve(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        e = self.pendiente
        self.abre(url_de(EquipoDescubierto, 'lista'))
        self.assertNotContains(self.abre(e.get_absolute_url()), url_de(EquipoDescubierto, 'editar', e.pk))
        self.abre(url_de(EquipoDescubierto, 'editar', e.pk), 403)

    def test_el_formulario_no_lleva_la_revision(self):
        r = self.abre(url_de(EquipoDescubierto, 'editar', self.pendiente.pk))
        campos = set(r.context['form'].fields)
        self.assertEqual(campos & {'estado', 'motivo', 'maquina', 'revisado_por', 'revisado', 'primera_vez',
                                   'ultima_vez', 'fuente', 'visto_por'}, set())
        datos = {'mac': MAC_1, 'ip': self.d.ip_revisar.pk, 'nombre': 'corregido-a-mano', 'comentarios': ''}
        r = self.client.post(url_de(EquipoDescubierto, 'editar', self.pendiente.pk), datos)
        self.assertEqual(r.status_code, 302)
        self.pendiente.refresh_from_db()
        self.assertEqual((self.pendiente.nombre, self.pendiente.estado), ('corregido-a-mano', 'pendiente'))

    def test_sin_mac_ni_ip_lo_dice_el_formulario(self):
        """Sin MAC ni IP, el error de la restricción en el formulario (con la MAC vacía como '', el formulario lo daba
        por bueno y la base lo rechazaba: un error 500). Sin la MAC pero con la IP, se guarda sin MAC."""
        url = url_de(EquipoDescubierto, 'editar', self.pendiente.pk)
        r = self.client.post(url, {'mac': '', 'ip': '', 'nombre': 'sin-nada', 'comentarios': ''})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Un equipo descubierto necesita su MAC o su IP.')
        self.pendiente.refresh_from_db()
        self.assertEqual(self.pendiente.mac, MAC_1)
        r = self.client.post(url, {'mac': '', 'ip': self.d.ip_revisar.pk, 'nombre': 'solo-ip', 'comentarios': ''})
        self.assertEqual(r.status_code, 302)
        self.pendiente.refresh_from_db()
        self.assertEqual((self.pendiente.mac, self.pendiente.nombre), (None, 'solo-ip'))

    def test_exportar_y_el_registro_de_cambios(self):
        r = self.abre(f'{url_de(EquipoDescubierto, "exportar")}?estado=&formato=csv')
        filas = [f.split(';') for f in r.content.decode('utf-8-sig').splitlines()]
        columnas = {titulo.rstrip(' *'): n for n, titulo in enumerate(filas[0])}
        fila = next(f for f in filas[1:] if f[columnas['Nombre']] == 'pendiente-1')
        self.assertEqual((fila[columnas['MAC']].lower(), fila[columnas['IP']]), (MAC_1, '10.20.0.200'))
        visto = next(f for f in filas[1:] if f[columnas['Nombre']] == 'visto-por-esxi')
        self.assertEqual(visto[columnas['IP']], '')
        # en el registro de cambios, uno sin nombre sale por su MAC
        sin_nombre = apunta(fuente='escaner', mac='00:00:5e:00:53:44').equipo
        r = self.abre(reverse('nucleo:registro') + '?tipo=descubrimiento.equipodescubierto')
        self.assertIn('00:00:5E:00:53:44', [f['nombre'] for f in r.context['filas'] if f['id'] == sin_nombre.pk])

    def test_d63_pendientes_con_mac_de_una_maquina(self):
        self.assertIn(pendientes_con_mac_de_una_maquina, COMPROBACIONES)
        self.assertEqual(pendientes_con_mac_de_una_maquina.__doc__.splitlines()[0],
                         'Equipos descubiertos pendientes cuya MAC ya es de una máquina')
        self.assertEqual(pendientes_con_mac_de_una_maquina(), [])
        MAC.objects.create(direccion=MAC_1, maquina=self.d.vm)
        MAC.objects.create(direccion=MAC_2, maquina=self.d.pc)          # la del asociado: ya está
        self.assertEqual(pendientes_con_mac_de_una_maquina(),
                         [(self.pendiente, 'Su MAC 00:00:5E:00:53:01 es de «srv-web»: asócialo a ella.')])
