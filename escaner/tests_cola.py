"""
Lo que el escáner y el SNMP mandan a la cola de equipos descubiertos, con la red simulada y MACs de documentación
(00:00:5E:00:53:xx; las 06:... son aleatorias):

- la pasada (motor.py): las altas en Revisar, con su aviso B enlazado a su fila; las que se dan de alta en Asignada no; las IPs que
  ya estaban en Revisar sin máquina y responden, puestas al día en bloque (sin más consultas con más IPs); las de DHCP,
  solo por su MAC; --simular no apunta; una llamada que falla no para la pasada;
- escaner/cola.a_la_cola: lo de la tabla de MACs de un switch, con sus avisos U enlazados por la MAC;
- revisar la fila (dar de alta, asociar, ignorar) revisa sus avisos, y «Volver a pendientes» no los reabre; borrarla
  (la limpieza) los deja sin enlace, y al sobrescribir el inventario se quedan, sin enlace;
- las páginas: «En la cola» en la lista de avisos (con su permiso y sin una consulta por aviso), los avisos en la
  ficha del equipo descubierto y la columna «Equipo descubierto» de las descargas.
"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from conexiones.models import MacVista, PuertoRed
from conexiones.snmp import FUENTE_TABLA_MACS, ParaLaCola, desconocidos
from descubrimiento.apuntar import apunta
from descubrimiento.limpiezas import equipos_descubiertos_que_no_se_ven
from descubrimiento.models import EquipoDescubierto
from importacion import sobrescribir
from maquinas.models import MAC, Maquina
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.pruebas import PruebaWeb, inet, red
from red.models import DireccionIP, Rango, Segmento

from .cola import a_la_cola
from .models import Aviso
from .tests import pasada, servidor
from .tests_exportar import Descargas, como_dict

RED = '10.20.0.0/23'
MAC_1, MAC_2, MAC_3 = '00:00:5e:00:53:10', '00:00:5e:00:53:11', '00:00:5e:00:53:12'


def limpia(mac):
    """Como da las MACs el barrido ARP (escaner/sondas.arp)."""
    return mac.replace(':', '').upper()


def ip_de(texto):
    return DireccionIP.objects.filter(direccion__host_es=texto).first()


def eventos(equipo):
    return modelo_eventos(EquipoDescubierto).objects.filter(pgh_obj_id=equipo.pk).order_by('pgh_id')


class LaPasada(TestCase):
    @classmethod
    def setUpTestData(cls):
        Segmento.objects.create(red=red(RED), escanear=True)
        Rango.objects.create(inicio=inet('10.20.1.241/23'), fin=inet('10.20.1.254/23'), uso='dhcp')
        servidor()

    def pasa(self, *vistos, **kwargs):
        """Una pasada en la que responden por ARP vistos = (IP, MAC, fabricante)."""
        return pasada(arp={RED: [(ip, limpia(mac), fab) for ip, mac, fab in vistos]}, **kwargs)

    def test_alta_en_revisar_a_la_cola_con_su_aviso_b(self):
        p = self.pasa(('10.20.0.60', MAC_1, 'Acme Redes'))
        ip = ip_de('10.20.0.60')
        self.assertEqual((ip.estado, ip.maquina), ('revisar', None))
        e = EquipoDescubierto.objects.get()
        self.assertEqual((e.mac, e.ip, e.fuente, e.visto_por, e.fabricante_detectado, e.estado, e.ultima_vez),
                         (MAC_1, ip, 'escaner', None, 'Acme Redes', 'pendiente', p.ahora))
        aviso = Aviso.objects.get()
        self.assertEqual((aviso.tipo, aviso.equipo_descubierto), ('B', e))
        self.assertIn('1 equipos nuevos en la cola de equipos descubiertos y 0 puestos al día', p.salida[0])
        # en el historial, firmado por el escáner y con la pasada
        evento, = eventos(e)
        self.assertEqual((evento.pgh_context.metadata['usuario'], evento.pgh_context.metadata['pasada']),
                         ('Escáner', p.id_pasada))

    def test_con_una_mac_aleatoria_o_sin_mac_por_su_ip(self):
        self.pasa(('10.20.0.61', '06:00:00:00:00:61', ''))
        e = EquipoDescubierto.objects.get()
        self.assertEqual((e.mac, e.ip), (None, ip_de('10.20.0.61')))
        self.assertEqual(Aviso.objects.get().equipo_descubierto, e)

    def test_d16_la_mac_de_una_maquina_asignada_y_sin_fila(self):
        impresora = Maquina.objects.create(nombre='impresora')
        MAC.objects.create(direccion=MAC_2, maquina=impresora)
        self.pasa(('10.20.0.62', MAC_2, ''))
        ip = ip_de('10.20.0.62')
        self.assertEqual((ip.estado, ip.maquina), ('asignada', impresora))
        self.assertFalse(EquipoDescubierto.objects.exists())
        aviso = Aviso.objects.get()
        self.assertEqual((aviso.tipo, aviso.equipo_descubierto), ('A', None))

    def test_las_de_revisar_sin_maquina_que_responden(self):
        # dadas de alta antes de que el escáner las mandara a la cola (o llegadas en el Excel de otra instalación)
        ip = DireccionIP.objects.create(direccion=inet('10.20.0.70/23'), estado='revisar')
        p = self.pasa(('10.20.0.70', MAC_3, 'Acme'))
        e = EquipoDescubierto.objects.get()
        self.assertEqual((e.mac, e.ip, e.fabricante_detectado, e.ultima_vez), (MAC_3, ip, 'Acme', p.ahora))
        self.assertFalse(Aviso.objects.exists())            # no se vuelve a dar de alta: ni aviso nuevo
        # la siguiente pasada la pone al día, sin duplicarla y sin nada en su historial; también ignorada
        EquipoDescubierto.objects.filter(pk=e.pk).update(estado='ignorado', motivo='Es de una visita')
        p = self.pasa(('10.20.0.70', MAC_3, 'Acme'))
        self.assertIn('0 equipos nuevos en la cola de equipos descubiertos y 1 puestos al día', p.salida[0])
        e.refresh_from_db()
        self.assertEqual((EquipoDescubierto.objects.count(), e.ultima_vez, e.estado), (1, p.ahora, 'ignorado'))
        self.assertEqual(eventos(e).filter(pgh_label='update').count(), 1)      # solo el del update de la prueba
        # por su IP, si responde sin MAC que cuente
        sin_mac = DireccionIP.objects.create(direccion=inet('10.20.0.71/23'), estado='revisar')
        self.pasa(('10.20.0.71', '06:00:00:00:00:71', ''))
        p = self.pasa(('10.20.0.71', '06:00:00:00:00:71', ''))
        fila = EquipoDescubierto.objects.get(ip=sin_mac)
        self.assertEqual((fila.mac, fila.ultima_vez), (None, p.ahora))

    def test_la_misma_mac_en_dos_ips_no_va_y_viene(self):
        a = DireccionIP.objects.create(direccion=inet('10.20.0.72/23'), estado='revisar')
        DireccionIP.objects.create(direccion=inet('10.20.0.73/23'), estado='revisar')
        vistos = (('10.20.0.72', MAC_1, ''), ('10.20.0.73', MAC_1, ''))
        self.pasa(*vistos)
        e = EquipoDescubierto.objects.get()
        self.assertEqual(e.ip, a)
        p = self.pasa(*vistos)
        e.refresh_from_db()
        self.assertEqual((e.ip, p.cola['al_dia']), (a, 1))
        self.assertEqual(eventos(e).count(), 1)

    def test_las_consultas_no_crecen_con_las_ips(self):
        def consultas(n):
            with transaction.atomic():
                vistos = []
                for i in range(n):
                    ip, mac = f'10.20.0.{100 + i}', f'00:00:5e:00:53:{0x40 + i:02x}'
                    o = DireccionIP.objects.create(direccion=inet(f'{ip}/23'), estado='revisar')
                    apunta(fuente='escaner', ip=o, mac=mac, ahora=timezone.now() - timedelta(hours=1))
                    vistos.append((ip, mac, ''))
                with CaptureQueriesContext(connection) as capturadas:
                    p = self.pasa(*vistos)
                self.assertEqual((p.cola['nuevos'], p.cola['al_dia']), (0, n))
                transaction.set_rollback(True)
            return len(capturadas)
        self.assertEqual(consultas(20), consultas(1))

    def test_dhcp_solo_por_su_mac(self):
        maquina = Maquina.objects.create(nombre='portatil')
        MAC.objects.create(direccion=MAC_2, maquina=maquina)
        self.pasa(('10.20.1.245', MAC_1, 'Acme'), ('10.20.1.246', '06:00:00:00:02:46', ''),
                  ('10.20.1.247', MAC_2, ''), ('10.20.0.0', MAC_3, ''))
        # la de una MAC que cuenta, sin IP (no se da de alta); la aleatoria y la de una máquina, nada
        self.assertEqual(set(EquipoDescubierto.objects.values_list('mac', 'ip')), {(MAC_1, None), (MAC_3, None)})
        self.assertEqual((ip_de('10.20.1.245'), ip_de('10.20.0.0')), (None, None))
        # la siguiente pasada, al día en bloque; sin MAC, nada
        p = self.pasa(('10.20.1.245', MAC_1, 'Acme'), ('10.20.1.248', '', ''))
        self.assertEqual((p.cola['nuevos'], p.cola['al_dia'], EquipoDescubierto.objects.count()), (0, 1, 2))
        self.assertEqual(EquipoDescubierto.objects.get(mac=MAC_1).ultima_vez, p.ahora)

    def test_simular_no_apunta(self):
        DireccionIP.objects.create(direccion=inet('10.20.0.70/23'), estado='revisar')
        p = self.pasa(('10.20.0.60', MAC_1, ''), ('10.20.0.70', MAC_2, ''), ('10.20.1.245', MAC_3, ''), simular=True)
        self.assertFalse(EquipoDescubierto.objects.exists())
        self.assertNotIn('cola', p.salida[0])

    def test_si_falla_sigue(self):
        DireccionIP.objects.create(direccion=inet('10.20.0.70/23'), estado='revisar')
        with mock.patch('descubrimiento.apuntar.apunta', side_effect=RuntimeError('se ha caído')):
            p = self.pasa(('10.20.0.60', MAC_1, ''), ('10.20.0.70', MAC_2, ''))
        self.assertIn('  !! No se pudo apuntar 10.20.0.60 en la cola de equipos descubiertos: se ha caído', p.salida)
        self.assertIn('  !! No se pudo apuntar 10.20.0.70 en la cola de equipos descubiertos: se ha caído', p.salida)
        # lo demás de la pasada, guardado: el alta, su aviso (sin enlace) y la última respuesta
        self.assertEqual(ip_de('10.20.0.60').estado, 'revisar')
        self.assertIsNone(Aviso.objects.get(tipo='B').equipo_descubierto)
        self.assertEqual(ip_de('10.20.0.70').ultima_respuesta, p.ahora)


class ALaCola(TestCase):
    """Lo que el SNMP manda a la cola: lo que da conexiones.snmp.desconocidos sobre la tabla de MACs de un switch."""

    def test_enlaza_los_avisos_u_por_su_mac(self):
        ahora = timezone.now()
        switch = Maquina.objects.create(nombre='sw-pruebas')
        for n, mac in ((3, MAC_1), (4, MAC_2)):
            puerto = PuertoRed.objects.create(maquina=switch, puerto=str(n))
            MacVista.objects.create(switch=switch, puerto=puerto, mac=mac, vlan=10, origen='snmp', primera_vez=ahora,
                                    ultima_vez=ahora)
        # MAC_2 ya tenía su aviso sin revisar: desconocidos no da otro, pero sigue yendo a la cola
        antes = Aviso.objects.create(tipo='U', mac=MAC_2, texto='De la lectura anterior', creado=ahora - timedelta(hours=1))
        r = desconocidos(switch, ahora)
        self.assertEqual((len(r.cola), [a.mac for a in r.avisos]), (2, [MAC_1]))
        self.assertEqual(a_la_cola(r.cola, r.avisos), (2, 0, []))
        fila = EquipoDescubierto.objects.get(mac=MAC_1)
        self.assertEqual((fila.fuente, fila.visto_por, fila.ip), ('snmp_macs', switch, None))
        self.assertEqual(Aviso.objects.get(pk=r.avisos[0].pk).equipo_descubierto, fila)
        self.assertIsNone(Aviso.objects.get(pk=antes.pk).equipo_descubierto)       # solo los que se le dan
        self.assertEqual(eventos(fila).get().pgh_context.metadata['usuario'], 'SNMP')
        # la siguiente lectura: puestos al día
        self.assertEqual(a_la_cola(desconocidos(switch, ahora + timedelta(minutes=5)).cola), (0, 2, []))

    def test_lo_que_no_se_apunta(self):
        maquina = Maquina.objects.create(nombre='pc-conocido')
        MAC.objects.create(direccion=MAC_3, maquina=maquina)
        ahora = timezone.now()
        conocida = ParaLaCola(fuente=FUENTE_TABLA_MACS, visto_por=None, ahora=ahora, mac=MAC_3)
        rota = ParaLaCola(fuente='inventada', visto_por=None, ahora=ahora, mac=MAC_1)
        nuevos, al_dia, no = a_la_cola([conocida, rota, ParaLaCola(FUENTE_TABLA_MACS, None, ahora, mac=MAC_2)])
        self.assertEqual((nuevos, al_dia, [x for x, _ in no]), (1, 0, [conocida, rota]))
        self.assertIn('ya está en el inventario', no[0][1])
        self.assertIn('No se ha podido apuntar', no[1][1])


class AlRevisarLaFila(PruebaWeb):
    """Revisar la fila revisa sus avisos: «<quien> (al revisar el equipo descubierto)»."""

    def setUp(self):
        super().setUp()
        self.equipo = apunta(fuente='escaner', mac=MAC_1, ip='10.20.0.210', nombre='impresora-sala').equipo
        self.b = Aviso.objects.create(tipo='B', ip='10.20.0.210', mac=MAC_1, texto='Responde 10.20.0.210.',
                                      equipo_descubierto=self.equipo)
        self.u = Aviso.objects.create(tipo='U', mac=MAC_1, texto='Equipo desconocido en un puerto.',
                                      equipo_descubierto=self.equipo)
        self.ya = Aviso.objects.create(tipo='U', mac=MAC_1, texto='Revisado antes.', equipo_descubierto=self.equipo,
                                       revisado=timezone.now() - timedelta(days=9), revisado_por='Otra persona')
        self.otro = Aviso.objects.create(tipo='B', ip='10.20.0.211', texto='De otro equipo.')

    def url(self, accion):
        return url_de(EquipoDescubierto, accion, self.equipo.pk)

    def revisados(self):
        return {a.pk: a.revisado_por for a in Aviso.objects.filter(revisado__isnull=False)}

    def comprueba(self):
        self.assertEqual(self.revisados(), {self.b.pk: 'Admin (al revisar el equipo descubierto)',
                                            self.u.pk: 'Admin (al revisar el equipo descubierto)',
                                            self.ya.pk: 'Otra persona'})

    def test_al_darlo_de_alta(self):
        r = self.abre(self.url('alta'))
        datos = {}
        for campo in r.context['form']:         # lo que enviaría el navegador con el formulario tal como sale
            valor = campo.value()
            if valor not in (None, '', False, []):
                datos[campo.html_name] = [getattr(v, 'pk', v) for v in valor] if isinstance(valor, list) else valor
        r = self.client.post(self.url('alta'), datos)
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        self.comprueba()

    def test_al_asociarlo(self):
        self.client.post(self.url('asociar'), {'maquina': self.d.pc.pk})
        self.equipo.refresh_from_db()
        self.assertEqual(self.equipo.estado, 'asociado')
        self.comprueba()

    def test_al_ignorarlo_y_volver_a_pendientes_no_los_reabre(self):
        self.client.post(self.url('ignorar'), {'motivo': 'Es de una visita'})
        self.comprueba()
        self.client.post(self.url('pendiente'))
        self.equipo.refresh_from_db()
        self.assertEqual(self.equipo.estado, 'pendiente')
        self.comprueba()

    def test_la_ficha_ensena_sus_avisos(self):
        ficha = self.abre(self.equipo.get_absolute_url())
        self.assertEqual([a.pk for a in ficha.context['avisos']], [self.ya.pk, self.u.pk, self.b.pk])
        for texto in ('Avisos del escáner', 'Responde 10.20.0.210.', 'Revisado antes.', 'revisado por Otra persona'):
            self.assertContains(ficha, texto)
        self.assertNotContains(ficha, 'De otro equipo.')
        self.assertNotContains(ficha, '>En la cola</a>')        # ya está en ella
        # sin permiso para ver las IPs (el de las páginas del escáner), no
        mira = get_user_model().objects.create_user('mira', '', None)
        mira.user_permissions.add(Permission.objects.get(codename='view_equipodescubierto'))
        self.client.force_login(mira)
        ficha = self.abre(self.equipo.get_absolute_url())
        self.assertEqual(ficha.context['avisos'], [])
        self.assertNotContains(ficha, 'Responde 10.20.0.210.')

    def test_borrar_la_fila_deja_el_aviso_sin_enlace(self):
        avisos = Aviso.objects.count()
        EquipoDescubierto.objects.filter(pk=self.equipo.pk).update(ultima_vez=timezone.now() - timedelta(days=31))
        self.assertEqual(equipos_descubiertos_que_no_se_ven(timezone.now()), 1)
        self.b.refresh_from_db()
        self.assertEqual((self.b.equipo_descubierto, self.b.revisado), (None, None))
        self.assertEqual(Aviso.objects.count(), avisos)

    def test_al_sobrescribir_se_quedan_sin_enlace(self):
        _, _, anular = sobrescribir.que_se_borra()
        self.assertIn('equipo_descubierto', [f.name for f in anular[Aviso]])
        avisos = Aviso.objects.count()
        sobrescribir.vacia()
        self.assertFalse(EquipoDescubierto.objects.exists())
        self.assertEqual(Aviso.objects.count(), avisos)
        self.assertFalse(Aviso.objects.filter(equipo_descubierto__isnull=False).exists())


class EnLaListaDeAvisos(PruebaWeb):
    def setUp(self):
        super().setUp()
        self.equipo = apunta(fuente='escaner', mac=MAC_1, ip='10.20.0.210').equipo
        Aviso.objects.create(tipo='B', ip='10.20.0.210', mac=MAC_1, texto='Con su fila.', equipo_descubierto=self.equipo)

    def test_en_la_cola_solo_con_su_permiso(self):
        enlace = f'<a href="{self.equipo.get_absolute_url()}">En la cola</a>'
        ip = ip_de('10.20.0.210')
        for url in (reverse('escaner:escaner'), reverse('escaner:segmento_avisos', args=[self.d.segmento.pk]),
                    reverse('escaner:ip_avisos', args=[ip.pk])):
            with self.subTest(url):
                self.assertContains(self.abre(url), enlace, html=True)
        sin_cola = get_user_model().objects.create_user('sin.cola', '', None)
        sin_cola.user_permissions.add(Permission.objects.get(codename='view_direccionip'))
        self.client.force_login(sin_cola)
        r = self.abre(reverse('escaner:escaner'))
        self.assertContains(r, 'Con su fila.')
        self.assertNotContains(r, 'En la cola')

    def test_sin_una_consulta_por_aviso(self):
        url = reverse('escaner:escaner')

        def consultas():
            self.abre(url)
            with CaptureQueriesContext(connection) as capturadas:
                self.abre(url)
            return len(capturadas)
        antes = consultas()
        for n in range(5):
            mac = f'00:00:5e:00:53:{0x60 + n:02x}'
            equipo = apunta(fuente='escaner', mac=mac, ip=f'10.20.0.{220 + n}').equipo
            Aviso.objects.create(tipo='B', ip=f'10.20.0.{220 + n}', mac=mac, texto='Otra', equipo_descubierto=equipo)
        self.assertEqual(consultas(), antes)


class LaDescarga(Descargas):
    def test_lleva_su_fila_de_la_cola(self):
        con_mac = apunta(fuente='escaner', mac=MAC_1, ip='10.20.0.211').equipo
        solo_ip = apunta(fuente='resultado', ip='10.20.0.212').equipo
        Aviso.objects.create(tipo='B', ip='10.20.0.211', mac=MAC_1, texto='Con MAC', equipo_descubierto=con_mac)
        Aviso.objects.create(tipo='B', ip='10.20.0.212', texto='Solo por su IP', equipo_descubierto=solo_ip)
        en_csv, en_xlsx = self.ambas(reverse('escaner:avisos_exportar'))
        for filas in (en_csv, en_xlsx):
            columna = {f['Texto']: f['Equipo descubierto'] or '' for f in como_dict(filas)}
            self.assertEqual((columna['Con MAC'], columna['Solo por su IP']), ('00:00:5E:00:53:10', '10.20.0.212'))
            self.assertEqual(columna['Responde 10.20.0.200 y no estaba registrada.'], '')
