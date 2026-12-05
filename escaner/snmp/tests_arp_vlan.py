"""
La tabla ARP de un FortiGate leída por SNMP: sus VLANs (vlan20, lan-voz...) son interfaces que no son puertos, y sin
tabla de MACs no se sabría por qué puerto se ve cada equipo. Lector.arp mira en IF-MIB (ifStackTable, las filas
activas) el puerto que el equipo dice que tiene cada una debajo: si es uno solo, la entrada va a ese puerto, con la VLAN
si su nombre la dice; si no (varios, ninguno, un túnel), como antes, no se apunta en ningún puerto. Después,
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
from .cliente import FuenteFija
from .tests_fabricantes_snmp import FORTIGATE_200F

# las interfaces: (ifIndex, nombre, ifType); 6 = Ethernet, 161 = agregado, 135 = VLAN (l2vlan), 131 = túnel,
# 209 = un bridge (el «switch por software» de un FortiGate)
INTERFACES = [
    (1, 'port1', 6), (2, 'port2', 6), (3, 'port3', 6), (4, 'port4', 6), (5, 'agg-nucleo', 161),
    (10, 'vlan20', 135), (11, 'lan-voz', 135), (12, 'vlan30', 135), (13, 'sw-lan', 209), (14, 'ssl.root', 131),
    (15, 'vlan50', 135), (16, 'vlan60', 135), (17, 'emac-60', 135), (18, 'bucle-a', 135), (19, 'bucle-b', 135),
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
]
# la tabla ARP: (ifIndex, IP, MAC)
ARP = [
    (10, '192.0.2.20', '020000002001'), (11, '192.0.2.21', '020000002101'), (12, '198.51.100.30', '020000003001'),
    (13, '198.51.100.40', '020000004001'), (14, '203.0.113.14', '020000001401'), (15, '203.0.113.50', '020000005001'),
    (16, '203.0.113.60', '020000006001'), (18, '203.0.113.18', '020000001801'), (1, '192.0.2.10', '020000001001'),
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
        })
        self.assertEqual(fuente.pedidos.count(L.IF_STACK), 1)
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
