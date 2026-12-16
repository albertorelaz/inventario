"""
Pruebas de lo leído de un equipo de red, al inventario (aplica.py y conexiones.snmp.aplica_interfaces), con Lecturas
hechas por el lector desde tablas de mentira (cliente.FuenteFija): sw-planta1 con LLDP hacia sw-core por su uplink, en
el que se ven 3 MACs, un PC conocido en un puerto de acceso y una MAC desconocida en otro. Las MACs son de
documentación (00:00:5E:00:53:xx) y los equipos, inventados.
"""
import asyncio
from datetime import timedelta

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from conexiones import snmp
from conexiones.models import Enlace, MacVista, PuertoRed
from descubrimiento.models import EquipoDescubierto
from escaner.models import Aviso
from maquinas.models import MAC, CategoriaMaquina, Maquina
from nucleo.historial import eventos, modelo_eventos

from . import lectura as L
from .aplica import aplica_lectura
from .cliente import FuenteFija
from .tests import mac_indice, mapa

PC = '00:00:5e:00:53:10'
DESCONOCIDA = '00:00:5e:00:53:20'
DETRAS_DEL_UPLINK = ('00:00:5e:00:53:31', '00:00:5e:00:53:32', '00:00:5e:00:53:33')
CHASIS_CORE = '00:00:5e:00:53:01'
CHASIS_AP = '00:00:5e:00:53:40'
OCTETOS = 8         # los mapas de bits de los puertos del bridge (hasta el 64)


def _bytes(m):
    return bytes(int(x, 16) for x in m.split(':'))


def planta(alias_uplink='Subida a sw-core', troncal=(10, 20, 30), vecino_desconocido=False, extra=()):
    """
    Las tablas de sw-planta1 (Q-BRIDGE-MIB; el puerto n del bridge es la interfaz 100+n):
    - Gi1/0/1: acceso, VLAN 10, 1G, conectado: el PC conocido.
    - Gi1/0/2: acceso, VLAN 20, 100M, conectado: una MAC que no es de nadie.
    - Gi1/0/3: acceso, VLAN 10, desconectado (velocidad 0).
    - Gi1/0/47: deshabilitado, sin VLANs; con vecino_desconocido, un punto de acceso que no está en el inventario.
    - Gi1/0/48: troncal (las VLANs de `troncal`), 10G: el uplink a sw-core por LLDP, con 3 MACs detrás.
    - Vlan10 (interfaz 200): no es un puerto.
    extra = más puertos de acceso sin nada (para contar consultas): (n, ...).
    """
    d = {L.SYS_NAME: b'sw-planta1', L.SYS_DESCR: b'Switch de ejemplo 48G', L.SYS_OBJECT: '1.3.6.1.4.1.11.2.3.7.11.1',
         f'{L.Q_VLAN_FDB}.0.10': 10, f'{L.Q_VLAN_FDB}.0.20': 20, f'{L.Q_VLAN_FDB}.0.30': 30}
    acceso = {1: 10, 2: 20, 3: 10, **{n: 10 for n in extra}}
    for vlan in (10, 20, 30):
        sueltos = [p for p, v in acceso.items() if v == vlan]
        d[f'{L.Q_EGRESO}.0.{vlan}'] = mapa(*sueltos, *([48] if vlan in troncal else []), octetos=OCTETOS)
        d[f'{L.Q_SIN_ETIQUETA}.0.{vlan}'] = mapa(*sueltos, octetos=OCTETOS)
    d.update({f'{L.Q_PVID}.{p}': v for p, v in acceso.items()})
    d[f'{L.Q_PVID}.48'] = 1
    puertos = [(1, 'Despacho 1.01', 1, 1, 1000), (2, '', 1, 1, 100), (3, 'Sala de reuniones', 1, 2, 0),
               (47, '', 2, 2, 0), (48, alias_uplink, 1, 1, 10000), *((n, '', 1, 2, 0) for n in extra)]
    for n, alias, admin, oper, velocidad in puertos:
        i = 100 + n
        d.update({f'{L.IF_NAME}.{i}': f'Gi1/0/{n}'.encode(), f'{L.IF_DESCR}.{i}': f'Puerto {n}'.encode(),
                  f'{L.IF_ALIAS}.{i}': alias.encode(), f'{L.IF_TYPE}.{i}': 6, f'{L.IF_ADMIN}.{i}': admin,
                  f'{L.IF_OPER}.{i}': oper, f'{L.IF_HIGH_SPEED}.{i}': velocidad, f'{L.PUERTO_A_IF}.{n}': i})
    d.update({f'{L.IF_NAME}.200': b'Vlan10', f'{L.IF_TYPE}.200': 53, f'{L.IF_ADMIN}.200': 1, f'{L.IF_OPER}.200': 1})
    # la tabla de MACs (estado 3: aprendida)
    for fdb, m, puerto in [(10, PC, 1), (20, DESCONOCIDA, 2), (10, DETRAS_DEL_UPLINK[0], 48),
                           (20, DETRAS_DEL_UPLINK[1], 48), (30, DETRAS_DEL_UPLINK[2], 48)]:
        d[f'{L.QFDB_PUERTO}.{fdb}.{mac_indice(m)}'] = puerto
        d[f'{L.QFDB_ESTADO}.{fdb}.{mac_indice(m)}'] = 3
    # LLDP: el puerto local 48 (por su nombre) ve a sw-core por su Te1/1/1
    vecinos = [(48, b'Gi1/0/48', CHASIS_CORE, b'Te1/1/1', b'sw-core')]
    if vecino_desconocido:
        vecinos.append((47, b'Gi1/0/47', CHASIS_AP, b'eth0', b'ap-pasillo'))
    for local, nombre_local, chasis, puerto, nombre in vecinos:
        d.update({f'{L.LLDP_LOCAL}.2.{local}': 5, f'{L.LLDP_LOCAL}.3.{local}': nombre_local,
                  f'{L.LLDP_REMOTO}.4.0.{local}.1': 4, f'{L.LLDP_REMOTO}.5.0.{local}.1': _bytes(chasis),
                  f'{L.LLDP_REMOTO}.6.0.{local}.1': 5, f'{L.LLDP_REMOTO}.7.0.{local}.1': puerto,
                  f'{L.LLDP_REMOTO}.9.0.{local}.1': nombre})
    return FuenteFija(d)


def lee(fuente):
    return asyncio.run(L.lee(fuente, arp=False))


class ConDosSwitches(TestCase):
    @classmethod
    def setUpTestData(cls):
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        de_usuario = CategoriaMaquina.objects.filter(tipo='usuario').order_by('pk').first()
        cls.core = Maquina.objects.create(nombre='sw-core', categoria=categoria['Switch'])
        cls.planta = Maquina.objects.create(nombre='sw-planta1', categoria=categoria['Switch'])
        cls.pc = Maquina.objects.create(nombre='pc-0101', categoria=de_usuario)
        MAC.objects.create(direccion=PC, maquina=cls.pc)
        cls.core_te = PuertoRed.objects.create(maquina=cls.core, puerto='Te1/1/1')

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def aplica(self, ahora=None, maquina=None, **tablas):
        return aplica_lectura(maquina or self.planta, lee(planta(**tablas)), ahora or self.ahora)

    def puerto(self, nombre):
        return PuertoRed.objects.get(maquina=self.planta, puerto__iexact=nombre)

    @staticmethod
    def eventos_de_conexiones():
        return sum(modelo_eventos(m).objects.count() for m in (PuertoRed, MacVista, Enlace))


class PrimeraLectura(ConDosSwitches):
    def test_puertos_enlace_macs_y_aviso(self):
        r = self.aplica()
        self.assertTrue(r.de_red)
        # los puertos, con sus datos [auto]; la VLAN no es un puerto
        datos = {p.puerto: (p.descripcion, p.estado, p.velocidad, p.modo, p.vlan_acceso, p.vlans_permitidas,
                            p.visto_por_ultima_vez)
                 for p in PuertoRed.objects.filter(maquina=self.planta)}
        self.assertEqual(datos, {
            'Gi1/0/1': ('Despacho 1.01', 'conectado', 1000, 'acceso', 10, [], self.ahora),
            'Gi1/0/2': ('', 'conectado', 100, 'acceso', 20, [], self.ahora),
            'Gi1/0/3': ('Sala de reuniones', 'desconectado', None, 'acceso', 10, [], self.ahora),
            'Gi1/0/47': ('', 'deshabilitado', None, '', None, [], self.ahora),
            'Gi1/0/48': ('Subida a sw-core', 'conectado', 10000, 'troncal', None, [10, 20, 30], self.ahora)})
        self.assertEqual((r.puertos_nuevos, r.puertos_cambiados), (5, 0))
        alta, = eventos(self.puerto('Gi1/0/48'))
        self.assertEqual((alta['accion'], alta['quien'], alta['motivo']),
                         ('Alta', 'SNMP', 'Leído por SNMP en «sw-planta1»'))

        # el enlace LLDP entre los dos switches
        enlace, = Enlace.objects.all()
        lados = {(enlace.equipo_a_id, enlace.puerto_a_id), (enlace.equipo_b_id, enlace.puerto_b_id)}
        self.assertEqual(lados, {(self.planta.pk, self.puerto('Gi1/0/48').pk), (self.core.pk, self.core_te.pk)})
        self.assertEqual((enlace.origen, r.enlaces_nuevos), ('lldp', 1))

        # las MACs vistas, de origen SNMP, en su puerto y su VLAN
        vistas = set(MacVista.objects.filter(switch=self.planta).values_list('mac', 'puerto__puerto', 'vlan', 'origen'))
        self.assertEqual(vistas, {(PC, 'Gi1/0/1', 10, 'snmp'), (DESCONOCIDA, 'Gi1/0/2', 20, 'snmp'),
                                  *((m, 'Gi1/0/48', v, 'snmp') for m, v in zip(DETRAS_DEL_UPLINK, (10, 20, 30)))})
        self.assertEqual(r.macs_nuevas, 5)

        # un solo aviso U: el del puerto de acceso (el uplink es enlace y el PC es conocido), enlazado a su fila
        aviso, = Aviso.objects.all()
        self.assertEqual((aviso.tipo, aviso.mac), ('U', DESCONOCIDA))
        self.assertIn('sw-planta1 · Gi1/0/2', aviso.texto)
        fila, = EquipoDescubierto.objects.all()
        self.assertEqual((str(fila.mac), fila.fuente, fila.visto_por), (DESCONOCIDA, 'snmp_macs', self.planta))
        self.assertEqual(aviso.equipo_descubierto, fila)
        self.assertEqual((r.cola_nuevos, r.cola_al_dia, r.avisos, r.no_apuntados), (1, 0, [aviso], []))
        self.assertIn('5 puertos nuevos', r.texto())

    def test_una_segunda_lectura_igual_no_da_nada_nuevo(self):
        self.aplica()
        cuantos = (PuertoRed.objects.count(), MacVista.objects.count(), Enlace.objects.count(),
                   Aviso.objects.count(), EquipoDescubierto.objects.count())
        historial = self.eventos_de_conexiones()
        luego = self.ahora + timedelta(minutes=60)
        r = self.aplica(ahora=luego)
        self.assertEqual((PuertoRed.objects.count(), MacVista.objects.count(), Enlace.objects.count(),
                          Aviso.objects.count(), EquipoDescubierto.objects.count()), cuantos)
        self.assertEqual(self.eventos_de_conexiones(), historial)
        self.assertEqual((r.puertos_nuevos, r.puertos_cambiados, r.macs_nuevas, r.enlaces_nuevos, r.cola_nuevos,
                          r.avisos), (0, 0, 0, 0, 0, []))
        self.assertEqual((r.macs_al_dia, r.enlaces_cambiados, r.cola_al_dia), (5, 1, 1))
        # lo que sí cambia, fuera del historial: cuándo se ha visto
        self.assertEqual(set(PuertoRed.objects.filter(maquina=self.planta).values_list('visto_por_ultima_vez',
                                                                                        flat=True)), {luego})
        self.assertEqual(set(MacVista.objects.values_list('ultima_vez', flat=True)), {luego})

    def test_un_cambio_de_descripcion_o_de_vlans_da_un_evento(self):
        self.aplica()
        r = self.aplica(alias_uplink='Subida a sw-core (fibra)', troncal=(10, 20))
        self.assertEqual(r.puertos_cambiados, 1)
        uplink = self.puerto('Gi1/0/48')
        self.assertEqual((uplink.descripcion, uplink.vlans_permitidas), ('Subida a sw-core (fibra)', [10, 20]))
        cambio, alta = eventos(uplink)
        self.assertEqual((cambio['accion'], cambio['quien'], cambio['motivo']),
                         ('Cambio', 'SNMP', 'Leído por SNMP en «sw-planta1»'))
        self.assertEqual({c[0] for c in cambio['cambios']}, {'Descripción', 'VLANs permitidas'})
        # los demás puertos, sin evento nuevo
        self.assertEqual(len(eventos(self.puerto('Gi1/0/1'))), 1)

    def test_conserva_los_comentarios_y_es_enlace_a_mano(self):
        # apuntado a mano con otro nombre de mayúsculas, sus comentarios, «Es enlace (a mano)» y una VLAN equivocada
        a_mano = PuertoRed.objects.create(maquina=self.planta, puerto='gi1/0/3', comentarios='Roseta 1.07',
                                          es_enlace_manual=True, modo='troncal', vlans_permitidas=[5])
        self.aplica()
        a_mano.refresh_from_db()
        self.assertEqual((a_mano.puerto, a_mano.comentarios, a_mano.es_enlace_manual),
                         ('gi1/0/3', 'Roseta 1.07', True))
        self.assertEqual((a_mano.descripcion, a_mano.estado, a_mano.modo, a_mano.vlan_acceso, a_mano.vlans_permitidas),
                         ('Sala de reuniones', 'desconectado', 'acceso', 10, []))
        self.assertEqual(PuertoRed.objects.filter(maquina=self.planta, puerto__iexact='gi1/0/3').count(), 1)
        cambio = eventos(a_mano)[0]
        self.assertEqual((cambio['quien'], cambio['motivo']), ('SNMP', 'Leído por SNMP en «sw-planta1»'))

    def test_un_puerto_que_no_sale_en_la_lectura_se_queda(self):
        viejo = PuertoRed.objects.create(maquina=self.planta, puerto='Gi1/0/40', descripcion='Antigua impresora',
                                         estado='conectado', velocidad=100)
        self.aplica()
        viejo.refresh_from_db()
        self.assertEqual((viejo.descripcion, viejo.estado, viejo.velocidad, viejo.visto_por_ultima_vez),
                         ('Antigua impresora', 'conectado', 100, None))

    def test_un_vecino_que_no_se_reconoce_va_a_la_cola(self):
        r = self.aplica(vecino_desconocido=True)
        fila = EquipoDescubierto.objects.get(mac=CHASIS_AP)
        self.assertEqual((fila.fuente, fila.visto_por, fila.nombre), ('snmp_vecino', self.planta, 'ap-pasillo'))
        self.assertEqual(r.cola_nuevos, 2)
        self.assertEqual(Enlace.objects.count(), 1)         # el del core; con el desconocido, ninguno

    def test_un_enlace_a_mano_que_choca_se_cambia_con_aviso_l(self):
        otro = Maquina.objects.create(nombre='sw-viejo', categoria=self.planta.categoria)
        uplink = PuertoRed.objects.create(maquina=self.planta, puerto='Gi1/0/48')
        a_mano = Enlace.objects.create(equipo_a=self.planta, puerto_a=uplink, equipo_b=otro)
        self.assertEqual(a_mano.origen, 'a_mano')
        r = self.aplica()
        a_mano.refresh_from_db()
        self.assertEqual({a_mano.equipo_a_id, a_mano.equipo_b_id}, {self.planta.pk, self.core.pk})
        self.assertEqual((a_mano.origen, Enlace.objects.count()), ('lldp', 1))
        aviso_l, = Aviso.objects.filter(tipo='L')
        self.assertIn('sw-viejo', aviso_l.texto)
        self.assertIn(aviso_l, r.avisos)
        self.assertIsNone(aviso_l.equipo_descubierto)


class SoloLosEquiposDeRed(ConDosSwitches):
    def test_un_servidor_sin_puertos_no_hace_nada(self):
        servidor = Maquina.objects.create(nombre='srv-ficheros', categoria=CategoriaMaquina.objects.filter(
            tipo='servidor').order_by('pk').first())
        r = self.aplica(maquina=servidor)
        self.assertFalse(r.de_red)
        self.assertIn('No es un equipo de red', r.texto())
        self.assertEqual((PuertoRed.objects.count(), MacVista.objects.count(), Enlace.objects.count(),
                          Aviso.objects.count()), (1, 0, 0, 0))

    def test_uno_que_no_es_de_red_pero_ya_tiene_puertos_si(self):
        servidor = Maquina.objects.create(nombre='srv-hipervisor', categoria=CategoriaMaquina.objects.filter(
            tipo='servidor').order_by('pk').first())
        PuertoRed.objects.create(maquina=servidor, puerto='vmnic0')
        r = self.aplica(maquina=servidor)
        self.assertTrue(r.de_red)
        self.assertEqual(PuertoRed.objects.filter(maquina=servidor).count(), 6)


class PocasConsultas(ConDosSwitches):
    def consultas(self, extra):
        lectura = lee(planta(extra=extra))
        snmp.aplica_interfaces(self.planta, lectura.interfaces, self.ahora)
        luego = self.ahora + timedelta(hours=1)
        with CaptureQueriesContext(connection) as c:
            r = snmp.aplica_interfaces(self.planta, lectura.interfaces, luego)
        self.assertEqual((r.puertos, r.cambiados), (0, 0))
        return len(c.captured_queries)

    def test_sin_una_consulta_por_puerto(self):
        self.assertEqual(self.consultas(()), self.consultas(tuple(range(4, 40))))

    def test_los_cambiados_van_juntos(self):
        lectura = lee(planta(extra=tuple(range(4, 20))))
        snmp.aplica_interfaces(self.planta, lectura.interfaces, self.ahora)
        for i in lectura.interfaces.values():
            i.descripcion = f'{i.descripcion} (nueva)'
        with CaptureQueriesContext(connection) as c:
            r = snmp.aplica_interfaces(self.planta, lectura.interfaces, self.ahora + timedelta(hours=1))
        self.assertEqual(r.cambiados, 21)
        self.assertLess(len(c.captured_queries), 12)


class DatosDelPuerto(TestCase):
    def test_lo_que_no_vale_se_queda_vacio(self):
        i = L.Interfaz(indice=1, nombre='Gi1/0/1', tipo=6, descripcion='x' * 300, estado='raro', velocidad=0,
                       modo='troncal', vlans=[30, 10, 10, 0, 5000])
        self.assertEqual(snmp.datos_del_puerto(i), {'descripcion': 'x' * 200, 'estado': '', 'velocidad': None,
                                                    'modo': 'troncal', 'vlan_acceso': None,
                                                    'vlans_permitidas': [10, 30]})
        # sin modo (el equipo no dice sus VLANs): no se tocan el modo ni las VLANs
        self.assertNotIn('modo', snmp.datos_del_puerto(L.Interfaz(indice=1, nombre='ether1', tipo=6)))


# ---------------------------------------------------------------------------------------------------- la tabla ARP
class TablaArp(TestCase):
    """aplica_arp: la tabla ARP de un router a la cola, como la vería el escáner, sin contar como que
    el equipo responde."""

    @classmethod
    def setUpTestData(cls):
        import ipaddress

        from red.models import DireccionIP, Rango, Segmento
        cls.router = Maquina.objects.create(nombre='rt-sede', categoria=CategoriaMaquina.objects.get(nombre='Router'))
        de_usuario = CategoriaMaquina.objects.filter(tipo='usuario').order_by('pk').first()
        cls.pc = Maquina.objects.create(nombre='pc-0101', categoria=de_usuario)
        MAC.objects.create(direccion=PC, maquina=cls.pc)
        Segmento.objects.create(red=ipaddress.ip_network('10.0.10.0/24'))
        Rango.objects.create(inicio=ipaddress.ip_interface('10.0.10.100/24'),
                             fin=ipaddress.ip_interface('10.0.10.199/24'), uso='dhcp')
        cls.ip_pc = DireccionIP.objects.create(direccion=ipaddress.ip_interface('10.0.10.11/24'), maquina=cls.pc,
                                               estado='asignada')
        cls.ip_router = DireccionIP.objects.create(direccion=ipaddress.ip_interface('10.0.10.1/24'),
                                                   maquina=cls.router, estado='asignada')

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def aplica(self, *entradas, propias=()):
        from .aplica import aplica_arp
        return aplica_arp(self.router, [L.EntradaArp(ip, m) for ip, m in entradas], self.ahora, propias=propias)

    @staticmethod
    def ip(texto):
        from red.models import DireccionIP
        return DireccionIP.objects.filter(direccion__host_es=texto).first()

    def test_una_mac_desconocida_con_una_ip_que_se_registra(self):
        r = self.aplica(('10.0.10.50', DESCONOCIDA))
        ip = self.ip('10.0.10.50')
        self.assertEqual((ip.estado, ip.maquina, ip.mac_vista), ('revisar', None, DESCONOCIDA))
        # no cuenta como que responda
        self.assertEqual((ip.ultima_respuesta, ip.visto_por), (None, ''))
        self.assertIn('SNMP: tabla ARP de «rt-sede»', eventos(ip)[0]['motivo'])
        fila = EquipoDescubierto.objects.get()
        self.assertEqual((fila.mac, fila.ip, fila.fuente, fila.visto_por, fila.estado),
                         (DESCONOCIDA, ip, 'snmp_arp', self.router, 'pendiente'))
        aviso, = Aviso.objects.all()
        self.assertEqual((aviso.tipo, aviso.ip, aviso.mac, aviso.equipo_descubierto), ('B', '10.0.10.50', DESCONOCIDA,
                                                                                     fila))
        self.assertIn('rt-sede', aviso.texto)
        self.assertEqual((r.ips, r.avisos, r.cola_nuevos), ([ip], [aviso], 1))
        # la siguiente lectura no repite el aviso (7 días) y solo pone al día la fila
        luego = self.ahora + timedelta(hours=1)
        from .aplica import aplica_arp
        r = aplica_arp(self.router, [L.EntradaArp('10.0.10.50', DESCONOCIDA)], luego)
        fila.refresh_from_db()
        self.assertEqual((r.cola_al_dia, r.avisos, Aviso.objects.count(), fila.ultima_vez), (1, [], 1, luego))
        self.assertIsNone(self.ip('10.0.10.50').ultima_respuesta)

    def test_la_mac_de_una_maquina_con_una_ip_nueva(self):
        """Asignada y enlazada a su máquina, con su aviso A y sin fila en la cola."""
        r = self.aplica(('10.0.10.12', PC))
        ip = self.ip('10.0.10.12')
        self.assertEqual((ip.estado, ip.maquina, ip.ultima_respuesta), ('asignada', self.pc, None))
        self.assertFalse(EquipoDescubierto.objects.exists())
        aviso, = Aviso.objects.all()
        self.assertEqual((aviso.tipo, aviso.equipo_descubierto), ('A', None))
        self.assertIn('pc-0101', aviso.texto)
        self.assertIn('Asignada', aviso.texto)
        self.assertEqual((r.ips, r.cola_nuevos), ([ip], 0))

    def test_una_ip_de_dhcp_solo_por_su_mac(self):
        r = self.aplica(('10.0.10.150', DESCONOCIDA))
        self.assertIsNone(self.ip('10.0.10.150'))
        fila = EquipoDescubierto.objects.get()
        self.assertEqual((fila.mac, fila.ip), (DESCONOCIDA, None))
        self.assertEqual((r.ips, r.avisos, Aviso.objects.count()), ([], [], 0))
        # la siguiente, en bloque
        from .aplica import aplica_arp
        luego = self.ahora + timedelta(hours=1)
        with self.assertNumQueries(5):
            r = aplica_arp(self.router, [L.EntradaArp('10.0.10.150', DESCONOCIDA)], luego)
        fila.refresh_from_db()
        self.assertEqual((r.cola_al_dia, fila.ultima_vez), (1, luego))

    def test_una_mac_aleatoria_no_da_nada(self):
        r = self.aplica(('10.0.10.60', '02:00:5e:00:53:21'), ('10.0.10.61', '01:00:5e:00:00:01'))
        self.assertEqual((r.no_cuentan, r.ips), (2, []))
        self.assertIsNone(self.ip('10.0.10.60'))
        self.assertFalse(EquipoDescubierto.objects.exists())
        self.assertFalse(Aviso.objects.exists())

    def test_las_direcciones_del_propio_router_no_cuentan(self):
        r = self.aplica(('10.0.10.2', DESCONOCIDA), propias=['10.0.10.2'])
        self.assertEqual((r.propias, r.ips), (1, []))
        self.assertFalse(EquipoDescubierto.objects.exists())

    def test_la_misma_mac_en_varias_ips_cuenta_una_vez(self):
        """Un proxy ARP: la misma MAC en muchas IPs. Solo la primera se apunta."""
        r = self.aplica(('10.0.10.71', DESCONOCIDA), ('10.0.10.70', DESCONOCIDA), ('10.0.10.72', DESCONOCIDA))
        self.assertEqual((r.repetidas, [str(i.direccion.ip) for i in r.ips]), (2, ['10.0.10.71']))
        self.assertEqual(EquipoDescubierto.objects.count(), 1)

    def test_mac_conocida_e_ip_registrada_no_da_nada_con_dos_consultas(self):
        import ipaddress

        from red.models import DireccionIP
        for n in (1, 50):
            with self.subTest(n):
                entradas = [('10.0.10.11', PC)]
                for i in range(2, n + 1):
                    m = Maquina.objects.create(nombre=f'pc-{n}-{i}', categoria=self.pc.categoria)
                    mac = f'00:00:5e:00:53:{0x80 + i:02x}'
                    MAC.objects.create(direccion=mac, maquina=m)
                    DireccionIP.objects.create(direccion=ipaddress.ip_interface(f'10.0.10.{200 + i}/24'), maquina=m,
                                               estado='asignada')
                    entradas.append((f'10.0.10.{200 + i}', mac))
                antes = DireccionIP.objects.get(pk=self.ip_pc.pk).ultima_respuesta
                with self.assertNumQueries(2):
                    r = self.aplica(*entradas)
                self.assertEqual((r.conocidas, r.ips, r.avisos), (n, [], []))
                self.assertEqual(DireccionIP.objects.get(pk=self.ip_pc.pk).ultima_respuesta, antes)
        self.assertFalse(EquipoDescubierto.objects.exists())

    def test_mac_conocida_en_un_rango_dhcp_no_da_nada_con_consultas_fijas(self):
        """Los clientes DHCP que ya están en el inventario: apunta() no haría nada con ellos (ni fila ni alta de la
        IP), así que se saltan de una vez, sin pasar por apunta() uno a uno."""
        cuantas = {}
        for n in (1, 50):
            with self.subTest(n):
                entradas = []
                for i in range(1, n + 1):
                    m = Maquina.objects.create(nombre=f'pc-dhcp-{n}-{i}', categoria=self.pc.categoria)
                    mac = f'00:00:5e:00:53:{(0x30 if n == 1 else 0x40) + i:02x}'
                    MAC.objects.create(direccion=mac, maquina=m)
                    entradas.append((f'10.0.10.{100 + i}', mac))
                # también la de red o la de difusión del segmento y una IP fuera de todos los segmentos
                entradas += [('10.0.10.255', PC), ('172.31.9.9', PC)]
                with CaptureQueriesContext(connection) as c:
                    r = self.aplica(*entradas)
                cuantas[n] = len(c.captured_queries)
                self.assertEqual((r.conocidas, r.ips, r.avisos, r.cola_nuevos, r.no_apuntados), (n + 2, [], [], 0, []))
        self.assertEqual(cuantas[1], cuantas[50])
        self.assertLessEqual(cuantas[1], 6)
        self.assertFalse(EquipoDescubierto.objects.exists())
        self.assertFalse(Aviso.objects.exists())

    def test_mac_conocida_en_dhcp_con_fila_en_la_cola_la_pone_al_dia(self):
        """Si su MAC aún tiene fila en la cola (de antes de ser de una máquina), sigue pasando por apunta()."""
        fila = EquipoDescubierto.objects.create(mac=PC, fuente='escaner', ultima_vez=self.ahora - timedelta(days=1))
        r = self.aplica(('10.0.10.150', PC))
        fila.refresh_from_db()
        self.assertEqual((r.conocidas, r.cola_al_dia, fila.ultima_vez), (0, 1, self.ahora))


class ArpEnLaLectura(ConDosSwitches):
    """aplica_lectura pasa la tabla ARP de la lectura por aplica_arp y lo cuenta en su resumen."""

    def test_la_tabla_arp_va_a_la_cola(self):
        import ipaddress

        from red.models import Segmento
        Segmento.objects.create(red=ipaddress.ip_network('10.0.20.0/24'))
        lectura = lee(planta())
        lectura.arp = [L.EntradaArp('10.0.20.30', DESCONOCIDA, 200)]
        r = aplica_lectura(self.planta, lectura, self.ahora)
        self.assertEqual(r.ips_nuevas, 1)
        self.assertIn('1 IPs de la tabla ARP dadas de alta', r.texto())
        self.assertTrue(any(a.tipo == 'B' and a.ip == '10.0.20.30' for a in r.avisos))


class DatosDeLaMaquina(TestCase):
    """Los datos [auto] de la máquina leída (aplica_sistema), con maquinas.catalogo: el sistema operativo y el modelo
    del catálogo, el nº de serie si sirve y la memoria de los servidores. Fabricantes, modelos y sistemas inventados."""

    @classmethod
    def setUpTestData(cls):
        from maquinas.models import Fabricante, Modelo, SistemaOperativo
        cls.nimbo = Fabricante.objects.create(nombre='Nimbo Redes', textos='NIMBO NETWORKS, Nimbo Redes S.L.')
        cls.otro = Fabricante.objects.create(nombre='Cirro Sistemas')
        cls.nx48 = Modelo.objects.create(fabricante=cls.nimbo, nombre='NX-4800 48P', part_number='NX4800-48P-ES')
        Modelo.objects.create(fabricante=cls.otro, nombre='NX-4800 48P')        # el mismo nombre, de otro fabricante
        cls.nos4 = SistemaOperativo.objects.create(nombre='NimboOS 4', familia='firmware', fabricante=cls.nimbo,
                                                   textos='Nimbo Network Operating System 4')
        cls.linux = SistemaOperativo.objects.create(nombre='Distro de ejemplo 12', familia='linux',
                                                    textos='Linux distro-ejemplo 12')
        cls.viejo = SistemaOperativo.objects.create(nombre='NimboOS 3', familia='firmware')
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        servidor = CategoriaMaquina.objects.filter(tipo='servidor').order_by('pk').first()
        cls.sw = Maquina.objects.create(nombre='sw-planta2', categoria=categoria['Switch'], sistema_operativo=cls.viejo,
                                        num_serie='SERIE-A-MANO', memoria_mb=64)
        cls.srv = Maquina.objects.create(nombre='srv-ejemplo', categoria=servidor, memoria_mb=8192)

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    @staticmethod
    def sistema(**datos):
        base = {'nombre': 'sw-planta2', 'descripcion': 'Nimbo Network Operating System 4.2.1, build 77',
                'fabricante': 'NIMBO NETWORKS', 'modelo': 'nx 4800-48p', 'num_serie': 'NB2401A0042',
                'version': '4.2.1', 'memoria_kb': 2097152}
        return L.Sistema(**{**base, **datos})

    def aplica(self, maquina=None, **datos):
        maquina = maquina or Maquina.objects.get(pk=self.sw.pk)
        return aplica_lectura(maquina, L.Lectura(sistema=self.sistema(**datos)), self.ahora)

    def eventos(self, maquina):
        return modelo_eventos(Maquina).objects.filter(pgh_obj_id=maquina.pk).order_by('pgh_id')

    def test_sistema_operativo_modelo_y_serie_del_catalogo(self):
        antes = self.eventos(self.sw).count()
        resumen = self.aplica()
        sw = Maquina.objects.get(pk=self.sw.pk)
        self.assertEqual((sw.sistema_operativo, sw.modelo, sw.num_serie), (self.nos4, self.nx48, 'NB2401A0042'))
        # un equipo de red: la memoria no se toca
        self.assertEqual(sw.memoria_mb, 64)
        self.assertEqual(resumen.datos, ['sistema operativo', 'modelo', 'nº de serie'])
        self.assertIn('Cambia en la máquina: sistema operativo, modelo y nº de serie.', resumen.texto())
        # un solo evento, firmado SNMP y con su motivo
        self.assertEqual(self.eventos(self.sw).count(), antes + 1)
        evento = self.eventos(self.sw).last()
        self.assertEqual((evento.pgh_context.metadata['usuario'], evento.pgh_context.metadata['motivo']),
                         ('SNMP', 'Leído por SNMP en «sw-planta2»'))
        self.assertEqual(evento.sistema_operativo_id, self.nos4.pk)

    def test_una_segunda_lectura_igual_no_da_evento(self):
        self.aplica()
        antes = self.eventos(self.sw).count()
        resumen = self.aplica()
        self.assertEqual(resumen.datos, [])
        self.assertNotIn('Cambia en la máquina', resumen.texto())
        self.assertEqual(self.eventos(self.sw).count(), antes)

    def test_lo_que_no_tiene_la_forma_de_lo_que_es_no_cambia_lo_que_hay(self):
        """Un sistema que no es de una familia de fabricantes.py (sysDescr es un texto libre), un modelo de relleno,
        solo cifras, sin cifras, de una pieza, el nombre del equipo o su nº de serie, o un fabricante de relleno: ni se
        da de alta nada ni cambia la máquina."""
        from maquinas.models import Fabricante, Modelo, SistemaOperativo
        antes = (Fabricante.objects.count(), Modelo.objects.count(), SistemaOperativo.objects.count())
        casos = [{'modelo': m} for m in ('Unknown', 'To be filled by O.E.M.', '0000', '48', 'Otro modelo', 'Chassis 1',
                                         'sw-planta2', 'sw-planta2.example.org', 'NB-0000042', '7.4.1', '')]
        casos += [{'fabricante': f, 'modelo': 'ZZ-100'} for f in ('Unknown', '', '1234', '192.0.2.1', 'Net-SNMP')]
        for caso in casos:
            with self.subTest(**caso):
                datos = {'descripcion': 'Sistema desconocido 9.1', 'version': '9.1', 'fabricante': 'Fabricante raro',
                         'num_serie': 'NB-0000042', **caso}
                resumen = self.aplica(**datos)
                sw = Maquina.objects.get(pk=self.sw.pk)
                self.assertEqual((sw.sistema_operativo, sw.modelo), (self.viejo, None))
                self.assertNotIn('modelo', resumen.datos)
                self.assertEqual(resumen.altas, '')
        self.assertEqual((Fabricante.objects.count(), Modelo.objects.count(), SistemaOperativo.objects.count()), antes)

    def test_un_modelo_nuevo_se_da_de_alta_con_su_fabricante(self):
        from maquinas.models import Fabricante, Modelo
        resumen = self.aplica(descripcion='Sistema desconocido 9.1', fabricante='Fabricante raro', modelo='ZZ-100')
        raro = Fabricante.objects.get(nombre='Fabricante raro')
        zz = Modelo.objects.get(fabricante=raro, nombre='ZZ-100')
        self.assertEqual(Maquina.objects.get(pk=self.sw.pk).modelo, zz)
        self.assertIn('Cambia en la máquina: modelo y nº de serie. Nuevo en los catálogos: el fabricante «Fabricante '
                      'raro» y el modelo «Fabricante raro ZZ-100».', resumen.texto())
        # firmados como la lectura
        for objeto in (raro, zz):
            alta = eventos(objeto)[-1]
            self.assertEqual((alta['quien'], alta['motivo']), ('SNMP', 'Creado por la lectura de «sw-planta2»'))
        # con un fabricante que ya está (por sus textos), solo el modelo
        resumen = self.aplica(fabricante='Nimbo Redes, S.L.', modelo='NX-9000')
        self.assertEqual(Modelo.objects.get(nombre='NX-9000').fabricante, self.nimbo)
        self.assertEqual(Fabricante.objects.filter(nombre__icontains='nimbo').count(), 1)
        self.assertIn('Nuevo en los catálogos: el modelo «Nimbo Redes NX-9000».', resumen.texto())
        # el que ya está, sin mayúsculas, signos ni espacios, no se repite
        self.aplica(fabricante='NIMBO NETWORKS', modelo='nx9000')
        self.assertEqual(Modelo.objects.filter(nombre__iexact='NX-9000').count(), 1)

    def test_el_sistema_por_la_version_y_el_modelo_por_su_part_number(self):
        self.aplica(descripcion='Switch gestionable', version='Nimbo Network Operating System 4', modelo='NX4800-48P-ES')
        sw = Maquina.objects.get(pk=self.sw.pk)
        self.assertEqual((sw.sistema_operativo, sw.modelo), (self.nos4, self.nx48))

    def test_un_numero_de_serie_de_relleno_no_pisa_el_que_hay(self):
        for relleno in ('To be filled by O.E.M.', '0000000000', 'abc', '   '):
            with self.subTest(relleno=relleno):
                self.aplica(num_serie=relleno)
                self.assertEqual(Maquina.objects.get(pk=self.sw.pk).num_serie, 'SERIE-A-MANO')

    def test_el_numero_de_serie_de_otro_equipo_fisico_no_se_pone(self):
        """La base no deja repetirlo entre los equipos físicos: lo demás se pone, el nº de serie no, y la lectura lo
        dice (también la simulación). El de una virtual no cuenta."""
        from .aplica import simula_sistema
        otra = Maquina.objects.create(nombre='sw-almacen', num_serie='nb2401a0042')
        sw = Maquina.objects.get(pk=self.sw.pk)
        nota = ('El nº de serie leído, «NB2401A0042», es el de la máquina «sw-almacen»: no se pone (no se puede '
                'repetir entre los equipos físicos).')
        self.assertIn(nota, simula_sistema(sw, self.sistema(), de_red=True))
        resumen = self.aplica()
        sw = Maquina.objects.get(pk=self.sw.pk)
        self.assertEqual((sw.sistema_operativo, sw.modelo, sw.num_serie), (self.nos4, self.nx48, 'SERIE-A-MANO'))
        self.assertEqual(resumen.datos, ['sistema operativo', 'modelo'])
        self.assertIn(f'Cambia en la máquina: sistema operativo y modelo. {nota}', resumen.texto())
        # el de una virtual, sí se pone
        Maquina.objects.filter(pk=otra.pk).update(tipo='virtual')
        resumen = self.aplica()
        self.assertEqual(Maquina.objects.get(pk=self.sw.pk).num_serie, 'NB2401A0042')
        self.assertEqual(resumen.notas, [])

    def test_la_memoria_en_mb_en_los_servidores(self):
        resumen = self.aplica(maquina=Maquina.objects.get(pk=self.srv.pk), descripcion='Linux distro-ejemplo 12.4',
                              fabricante='', modelo='', num_serie='', version='', memoria_kb=16384000)
        srv = Maquina.objects.get(pk=self.srv.pk)
        self.assertEqual((srv.memoria_mb, srv.sistema_operativo), (16000, self.linux))
        self.assertFalse(resumen.de_red)
        self.assertIn('Cambia en la máquina: sistema operativo y memoria (MB).', resumen.texto())
        # sin hrMemorySize, la que hay se queda
        self.aplica(maquina=srv, descripcion='', fabricante='', modelo='', num_serie='', version='', memoria_kb=0)
        self.assertEqual(Maquina.objects.get(pk=self.srv.pk).memoria_mb, 16000)

    def test_los_catalogos_una_vez_por_ronda(self):
        from .aplica import Catalogos, aplica_sistema
        catalogos = Catalogos()
        aplica_sistema(Maquina.objects.get(pk=self.sw.pk), self.sistema(), self.ahora, de_red=True,
                       catalogos=catalogos)
        with CaptureQueriesContext(connection) as c:
            aplica_sistema(Maquina.objects.get(pk=self.srv.pk), self.sistema(nombre='srv-ejemplo'), self.ahora,
                           catalogos=catalogos)
        # solo el cambio de la máquina (sin el nº de serie, que ya es el del switch): sistemas, fabricantes y modelos
        # ya estaban leídos
        self.assertEqual(sum(1 for q in c.captured_queries if 'UPDATE "maquinas_maquina"' in q['sql']), 1)
        self.assertEqual(Maquina.objects.get(pk=self.srv.pk).num_serie, '')
        self.assertFalse(any('maquinas_sistemaoperativo' in q['sql'] or 'maquinas_modelo' in q['sql']
                             for q in c.captured_queries))
