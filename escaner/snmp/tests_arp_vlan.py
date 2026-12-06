"""
La tabla ARP de un FortiGate leída por SNMP: sus VLANs (vlan20, lan-voz...) son interfaces que no son puertos, y sin
tabla de MACs no se sabría por qué puerto se ve cada equipo. Lector.arp mira en IF-MIB (ifStackTable, las filas
activas) el puerto que el equipo dice que tiene cada una debajo: si es uno solo y no hay nada más debajo, la entrada va
a ese puerto, con la VLAN si su nombre la dice y nada de lo que dice el equipo la contradice; si no (varios, ninguno,
un túnel, un puerto y algo que no lo es), como antes, no se apunta en ningún puerto. Después,
conexiones.snmp.aplica_tabla_arp la deja en las MACs vistas de ese puerto, con su VLAN.

La grabación es inventada, como las de snmpsim (snmprec.py): el sysObjectID es el de un FortiGate 200F; los nombres,
las IPs (de documentación) y las MACs (02:...), inventados.
"""
import asyncio

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from conexiones.models import MacVista
from maquinas.models import CategoriaMaquina, Maquina

from . import lectura as L
from . import snmprec
from .aplica import aplica_lectura
from .cliente import NO_RESPONDE, ErrorSNMP, FuenteFija
from .tests import GEN_ERR, falla_en, mac_indice, mapa
from .tests_fabricantes_snmp import FORTIGATE_200F

# las interfaces: (ifIndex, nombre, ifType); 6 = Ethernet, 161 = agregado, 135 = VLAN (l2vlan), 131 = túnel,
# 209 = un bridge (el «switch por software» de un FortiGate), 127 = la MAC del lado del cable de un CMTS (no es un
# puerto)
INTERFACES = [
    (1, 'port1', 6), (2, 'port2', 6), (3, 'port3', 6), (4, 'port4', 6), (5, 'agg-nucleo', 161),
    (10, 'vlan20', 135), (11, 'lan-voz', 135), (12, 'vlan30', 135), (13, 'sw-lan', 209), (14, 'ssl.root', 131),
    (15, 'vlan50', 135), (16, 'vlan60', 135), (17, 'emac-60', 135), (18, 'bucle-a', 135), (19, 'bucle-b', 135),
    (20, 'puente0', 209), (21, 'sub-lan', 135), (22, 'sub-cable', 135), (23, 'cable-mac', 127), (24, 'vlan70', 135),
]
# ifStackTable: (la de arriba, la de abajo, ifStackStatus); 1 = active, 2 = notInService
PILA = [
    (10, 2, 1),                 # vlan20, sobre port2
    (11, 2, 1),                 # lan-voz, sobre port2 (sin el número en el nombre)
    (12, 5, 1), (5, 3, 1), (5, 4, 1),       # vlan30 sobre el agregado, y el agregado sobre port3 y port4
    (13, 1, 1), (13, 2, 1),     # el switch por software, sobre dos puertos: no se sabe por cuál
    (14, 0, 1),                 # el túnel, sin nada debajo
    (15, 1, 2),                 # vlan50, con su fila sin activar
    (16, 17, 1), (17, 4, 1),    # vlan60 sobre otra interfaz que no es un puerto, y esa sobre port4
    (18, 19, 1), (19, 18, 1),   # un ciclo (una tabla mal hecha): sin vueltas ni puerto
    (0, 1, 1), (1, 0, 1),       # lo de encima y debajo de nada: no cuenta
    # un bridge con un puerto de un lado y, del otro, algo que no es un puerto (el lado del cable de un CMTS, con sus
    # módems detrás): no todo lo que se ve por él va por port3
    (20, 21, 1), (20, 22, 1), (21, 3, 1), (22, 23, 1), (23, 0, 1),
    (24, 4, 1), (24, 99, 1),    # vlan70, sobre port4 y una interfaz que no está entre las leídas: tampoco
]
# la tabla ARP: (ifIndex, IP, MAC)
ARP = [
    (10, '192.0.2.20', '020000002001'), (11, '192.0.2.21', '020000002101'), (12, '198.51.100.30', '020000003001'),
    (13, '198.51.100.40', '020000004001'), (14, '203.0.113.14', '020000001401'), (15, '203.0.113.50', '020000005001'),
    (16, '203.0.113.60', '020000006001'), (18, '203.0.113.18', '020000001801'), (1, '192.0.2.10', '020000001001'),
    (20, '198.51.100.20', '020000002002'), (24, '198.51.100.70', '020000007001'),
]


def grabacion(pila=PILA, arp=ARP, mas=()):
    lineas = [f'{L.SYS_NAME}|4|fw-norte', f'{L.SYS_OBJECT}|6|{FORTIGATE_200F}', f'{L.SYS_DESCR}|4|FortiGate-200F']
    for indice, nombre, tipo in INTERFACES:
        lineas += [f'{L.IF_NAME}.{indice}|4|{nombre}', f'{L.IF_TYPE}.{indice}|2|{tipo}', f'{L.IF_ADMIN}.{indice}|2|1',
                   f'{L.IF_OPER}.{indice}|2|1']
    lineas += [f'{L.IF_STACK}.{arriba}.{abajo}|2|{estado}' for arriba, abajo, estado in pila]
    for indice, ip, mac in arp:
        lineas += [f'{L.ARP_NUEVA}.4.{indice}.1.4.{ip}|4x|{mac}', f'{L.ARP_NUEVA}.6.{indice}.1.4.{ip}|2|3']
    return FuenteFija(snmprec.valores('\n'.join([*lineas, *mas])))


def lee(fuente, **partes):
    return asyncio.run(L.lee(fuente, **partes))


def por_ip(lectura):
    return {e.ip: (e.interfaz, e.puerto, e.vlan) for e in lectura.arp}


class LaLectura(SimpleTestCase):
    def test_cada_entrada_con_el_puerto_de_debajo(self):
        fuente = grabacion()
        lectura = lee(fuente)
        self.assertEqual(por_ip(lectura), {
            '192.0.2.20': (10, 'port2', 20),            # la VLAN, de su nombre
            '192.0.2.21': (11, 'port2', None),          # su nombre no la dice: el puerto, sin VLAN
            '198.51.100.30': (12, 'agg-nucleo', 30),    # el agregado (un puerto), no sus miembros
            '198.51.100.40': (13, '', None),            # dos puertos debajo: ninguno
            '203.0.113.14': (14, '', None),             # el túnel, sin nada debajo
            '203.0.113.50': (15, '', None),             # su fila de la pila no está activa
            '203.0.113.60': (16, 'port4', 60),          # cruzando la de en medio
            '203.0.113.18': (18, '', None),             # el ciclo, sin colgarse
            '192.0.2.10': (1, '', None),                # la de un puerto, como siempre (el puerto es su interfaz)
            '198.51.100.20': (20, '', None),            # debajo, un puerto y algo que no lo es: ninguno
            '198.51.100.70': (24, '', None),            # debajo, un puerto y una interfaz que no se ha leído
        })
        self.assertEqual(fuente.pedidos.count(L.IF_STACK), 1)
        self.assertEqual(lectura.avisos, [])

    def test_la_vlan_del_nombre_si_nada_la_contradice(self):
        # el nombre lo escribe quien configura el equipo («vlan30» puede no ser la 30): si el equipo dice otra cosa (la
        # VLAN del puerto de debajo, o la de esa MAC en su tabla de MACs en ese puerto), sin VLAN
        mas = [
            # port3, de acceso en la 31 (PVID y sin etiqueta en ella)
            f'{L.Q_PVID}.3|2|31', f'{L.Q_EGRESO}.0.31|4x|{mapa(3).hex()}',
            f'{L.Q_SIN_ETIQUETA}.0.31|4x|{mapa(3).hex()}',
            # la tabla de MACs: la de vlan20 en port2 y en la 20; la de vlan50, en port4 pero en la 51
            f'{L.Q_VLAN_FDB}.0.20|2|20', f'{L.Q_VLAN_FDB}.0.51|2|51',
            f'{L.QFDB_PUERTO}.20.{mac_indice("02:00:00:00:20:01")}|2|2',
            f'{L.QFDB_ESTADO}.20.{mac_indice("02:00:00:00:20:01")}|2|3',
            f'{L.QFDB_PUERTO}.51.{mac_indice("02:00:00:00:50:01")}|2|4',
            f'{L.QFDB_ESTADO}.51.{mac_indice("02:00:00:00:50:01")}|2|3',
        ]
        arp = [(10, '192.0.2.20', '020000002001'), (12, '198.51.100.30', '020000003001'),
               (15, '203.0.113.50', '020000005001'), (16, '203.0.113.60', '020000006001')]
        lectura = lee(grabacion(pila=[(10, 2, 1), (12, 3, 1), (15, 4, 1), (16, 1, 1)], arp=arp, mas=mas))
        self.assertEqual(por_ip(lectura), {
            '192.0.2.20': (10, 'port2', 20),            # su tabla de MACs la ve en la 20: la del nombre
            '198.51.100.30': (12, 'port3', None),       # port3 es de acceso en la 31, no en la 30
            '203.0.113.50': (15, 'port4', None),        # su tabla de MACs la ve en port4 en la 51, no en la 50
            '203.0.113.60': (16, 'port1', 60),          # nada dice otra cosa: la del nombre
        })
        self.assertEqual(lectura.avisos, [])

    def test_sin_entradas_de_una_vlan_no_se_lee_la_pila(self):
        fuente = grabacion(arp=[(1, '192.0.2.10', '020000001001'), (2, '192.0.2.11', '020000001101')])
        lectura = lee(fuente)
        self.assertEqual(por_ip(lectura), {'192.0.2.10': (1, '', None), '192.0.2.11': (2, '', None)})
        self.assertNotIn(L.IF_STACK, fuente.pedidos)
        # y sin la tabla ARP, tampoco
        fuente = grabacion()
        lee(fuente, arp=False)
        self.assertNotIn(L.IF_STACK, fuente.pedidos)

    def test_sin_las_interfaces_como_antes(self):
        lector = L.Lector(grabacion())
        entradas = asyncio.run(lector.arp())
        self.assertEqual({e.puerto for e in entradas}, {''})

    def test_un_equipo_sin_la_pila_o_con_valores_raros(self):
        # sin ifStackTable: como antes, sin puerto
        self.assertEqual({e.puerto for e in lee(grabacion(pila=[])).arp}, {''})
        # filas que no se entienden: un estado en texto, un índice de más, un ifIndex enorme; no tiran la lectura y la
        # buena sigue valiendo
        raras = [f'{L.IF_STACK}.11.2|4|active', f'{L.IF_STACK}.10.2.7|2|1', f'{L.IF_STACK}.12.{2 ** 40}|2|1']
        lectura = lee(grabacion(pila=[(10, 2, 1)], mas=raras))
        self.assertEqual({ip: v for ip, v in por_ip(lectura).items() if v[1]}, {'192.0.2.20': (10, 'port2', 20)})
        self.assertEqual(lectura.avisos, [])

    def test_un_error_de_snmp_en_la_pila_no_es_de_todo_el_equipo(self):
        # ifStackTable solo afina la ARP: si el equipo da un error de SNMP en ella (un genErr, un OID que no avanza),
        # la ARP va como antes de leerla (sin el puerto de debajo) y con un aviso; el equipo no sale entero en error
        fuente = falla_en(grabacion(), L.IF_STACK)
        lectura = lee(fuente)
        self.assertEqual(por_ip(lectura), {ip: (interfaz, '', None) for ip, (interfaz, _, _) in
                                           por_ip(lee(grabacion())).items()})
        self.assertEqual(lectura.avisos, [f'No se ha podido leer ifStackTable ({GEN_ERR}): las entradas ARP de las '
                                          'VLANs van sin el puerto de debajo.'])
        self.assertEqual(len(lectura.interfaces), len(INTERFACES))
        self.assertIn(L.IF_STACK, fuente.pedidos)
        # la tabla ARP no es de las que solo afinan: su error sigue siendo de todo el equipo
        with self.assertRaisesMessage(ErrorSNMP, GEN_ERR):
            lee(falla_en(grabacion(), L.ARP_NUEVA))

    def test_si_no_responde_a_tiempo_a_la_pila(self):
        # ha respondido a todo lo de antes: el aviso no manda a mirar la IP, el puerto, la comunidad o un firewall (el
        # cliente.NO_RESPONDE de un equipo que no responde), que están bien
        lectura = lee(falla_en(grabacion(), L.IF_STACK, error=NO_RESPONDE))
        self.assertEqual(lectura.avisos, ['No se ha podido leer ifStackTable (el equipo responde, pero no a tiempo a '
                                          'esa tabla): las entradas ARP de las VLANs van sin el puerto de debajo.'])


class EnLosPuertos(TestCase):
    """Lo leído, al inventario (aplica_lectura, como la ronda): cada MAC en las MACs vistas del puerto de debajo, con
    la VLAN si se sabe y el origen «Tabla ARP»; las demás, en ninguno."""

    def test_las_macs_vistas_del_cortafuegos(self):
        fw = Maquina.objects.create(nombre='fw-norte', categoria=CategoriaMaquina.objects.get(nombre='Firewall'))
        aplica_lectura(fw, lee(grabacion()), timezone.now(), de_red=True)
        vistas = {(v.puerto.puerto, v.mac, v.vlan, v.origen)
                  for v in MacVista.objects.filter(switch=fw).select_related('puerto')}
        self.assertEqual(vistas, {
            ('port2', '02:00:00:00:20:01', 20, 'arp'), ('port2', '02:00:00:00:21:01', None, 'arp'),
            ('agg-nucleo', '02:00:00:00:30:01', 30, 'arp'), ('port4', '02:00:00:00:60:01', 60, 'arp'),
            ('port1', '02:00:00:00:10:01', None, 'arp'),
        })
