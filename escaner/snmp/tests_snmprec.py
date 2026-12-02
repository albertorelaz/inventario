"""
Las grabaciones de snmpsim (snmprec.py) como fuente de la lectura: los tipos de cada línea y un switch entero leído de
una grabación, con la tabla de MACs de una VLAN en otra al lado (como un Cisco). Grabaciones inventadas: los nombres,
las MACs y las IPs son de ejemplo.
"""
import asyncio
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from . import lectura as L
from . import snmprec
from .tests import mac_indice

TIPOS = '''# una línea de comentario y otra vacía

1.3.6.1.2.1.1.5.0|4|sw-ejemplo
1.3.6.1.2.1.1.2.0|6|1.3.6.1.4.1.9.1.1208
1.3.6.1.2.1.1.3.0|67|123456
1.3.6.1.2.1.2.2.1.6.1|4x|02AA00000001
1.3.6.1.2.1.2.2.1.6.2|4x|
1.3.6.1.2.1.47.1.1.1.1.2.1|4e|Chasis\\x00de ejemplo
1.3.6.1.2.1.4.20.1.1.192.0.2.1|64|192.0.2.1
1.3.6.1.2.1.4.20.1.3.192.0.2.1|64x|ffffff00
1.3.6.1.2.1.31.1.1.1.6.1|70|18446744073709551615
1.3.6.1.2.1.2.2.1.5.1|66|1000000000
1.0.8802.1.1.2.1.4.1|5|
1.3.6.1.2.1.2.2.1.8.9|128|
1.3.6.1.2.1.2.2.1.7.1|2|no es un número
1.3.6.1.2.1.2.2.1.7.x|2|1
una línea que no es de una grabación
'''


def grabacion(lineas):
    return '\n'.join(f'{oid}|{tipo}|{valor}' for oid, tipo, valor in lineas) + '\n'


def switch(carpeta):
    """Un Cisco con dos puertos y la tabla de MACs de la VLAN 20 en sw@20.snmprec."""
    lineas = [(L.SYS_NAME, 4, 'sw-planta1'), (L.SYS_OBJECT, 6, '1.3.6.1.4.1.9.1.1208'),
              (L.SYS_DESCR, 4, 'Cisco IOS Software, de ejemplo'), (f'{L.CISCO_VLANS}.1.20', 2, 1)]
    for i, nombre in ((10101, 'Gi1/0/1'), (10102, 'Gi1/0/2')):
        lineas += [(f'{L.IF_NAME}.{i}', 4, nombre), (f'{L.IF_TYPE}.{i}', 2, 6), (f'{L.IF_ADMIN}.{i}', 2, 1),
                   (f'{L.IF_OPER}.{i}', 2, 1), (f'{L.IF_HIGH_SPEED}.{i}', 66, 1000)]
    (carpeta / 'sw.snmprec').write_text(grabacion(lineas), encoding='utf-8')
    m = mac_indice('02:bb:00:00:00:01')
    vlan = [(f'{L.PUERTO_A_IF}.2', 2, 10102), (f'{L.FDB_PUERTO}.{m}', 2, 2), (f'{L.FDB_ESTADO}.{m}', 2, 3)]
    (carpeta / 'sw@20.snmprec').write_text(grabacion(vlan), encoding='utf-8')
    (carpeta / 'sw@prueba.snmprec').write_text(grabacion(vlan), encoding='utf-8')     # no es una VLAN: fuera
    return carpeta / 'sw.snmprec'


class Grabaciones(SimpleTestCase):
    def test_los_tipos(self):
        v = snmprec.valores(TIPOS)
        self.assertEqual(v, {
            '1.3.6.1.2.1.1.5.0': b'sw-ejemplo', '1.3.6.1.2.1.1.2.0': '1.3.6.1.4.1.9.1.1208',
            '1.3.6.1.2.1.1.3.0': 123456, '1.3.6.1.2.1.2.2.1.6.1': bytes.fromhex('02aa00000001'),
            '1.3.6.1.2.1.2.2.1.6.2': b'', '1.3.6.1.2.1.47.1.1.1.1.2.1': b'Chasis\x00de ejemplo',
            '1.3.6.1.2.1.4.20.1.1.192.0.2.1': '192.0.2.1', '1.3.6.1.2.1.4.20.1.3.192.0.2.1': '255.255.255.0',
            '1.3.6.1.2.1.31.1.1.1.6.1': 2 ** 64 - 1, '1.3.6.1.2.1.2.2.1.5.1': 1000000000})
        # los textos, como los traduce la lectura
        self.assertEqual(L.texto(v['1.3.6.1.2.1.47.1.1.1.1.2.1']), 'Chasisde ejemplo')
        self.assertEqual(L.mac(v['1.3.6.1.2.1.2.2.1.6.1']), '02:aa:00:00:00:01')

    def test_lo_grabado_como_lo_enseña_snmpwalk(self):
        # los 16 primeros bytes tal cual y el resto en hexadecimal, en líneas: se vuelve a juntar
        mapa = bytes(16) + bytes([0x01, 0x11, 0xff, 0xe0]) + bytes(12)
        grabado = bytes(16) + b'\n01 11 FF E0 00 00 00 00 00 00 00 00 00 00 00 00 \n'
        self.assertEqual(snmprec.valor('4x', grabado.hex()), mapa)
        self.assertEqual(L.bits(snmprec.valor('4x', grabado.hex()), desde=1)[:3], [136, 140, 144])
        # un texto de 16 bytes con un salto de línea detrás de verdad (sin hexadecimal), tal cual
        self.assertEqual(snmprec.valor('4x', (b'x' * 16 + b'\n').hex()), b'x' * 16 + b'\n')
        self.assertEqual(snmprec.valor('4x', (b'x' * 17 + b'\n00').hex()), b'x' * 17 + b'\n00')

    def test_un_volcado_cortado_a_medias(self):
        # un mapa de bits largo con el volcado cortado en mitad de un byte («\n00 0»): tal cual, y enseguida (con 60
        # líneas, antes no acababa: cada línea doblaba lo que se tardaba en ver que no casa)
        lineas = b''.join(b'\n' + b'00 ' * 16 for _ in range(60))
        for grabado in (bytes(16) + lineas + b'\n00 0', bytes(16) + lineas + b'\n00 0\n'):
            with self.subTest(final=grabado[-5:]):
                self.assertEqual(snmprec.valor('4x', grabado.hex()), grabado)
        # y entero, con o sin el salto de línea del final, se junta
        self.assertEqual(snmprec.valor('4x', (bytes(16) + lineas + b'\n').hex()), bytes(16 + 60 * 16))
        self.assertEqual(snmprec.valor('4x', (bytes(16) + lineas).hex()), bytes(16 + 60 * 16))

    def test_un_switch_con_la_tabla_de_macs_de_una_vlan_al_lado(self):
        with tempfile.TemporaryDirectory() as carpeta:
            fuente = snmprec.fuente(switch(Path(carpeta)))
        self.assertEqual(sorted(fuente.vlans), [20])
        r = asyncio.run(L.lee(fuente))
        self.assertEqual((r.sistema.nombre, r.sistema.fabricante), ('sw-planta1', 'Cisco'))
        self.assertEqual([(p.nombre, p.estado, p.velocidad) for p in r.puertos()],
                         [('Gi1/0/1', 'conectado', 1000), ('Gi1/0/2', 'conectado', 1000)])
        self.assertEqual([(m.mac, m.interfaz, m.vlan) for m in r.macs], [('02:bb:00:00:00:01', 10102, 20)])
