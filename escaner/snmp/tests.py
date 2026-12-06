"""Lectura por SNMP con tablas de mentira (los equipos, las MACs y las IPs son inventados)."""
import asyncio
import os

from django.test import SimpleTestCase

from . import lectura as L
from .cliente import Cliente, Credenciales, ErrorSNMP, FuenteFija, lee_ya


def mac_indice(m):
    return '.'.join(str(int(x, 16)) for x in m.split(':'))


def mapa(*puertos, octetos=4):
    """Mapa de bits de SNMP con esos puertos encendidos (el puerto 1 es el bit más alto del primer byte)."""
    datos = bytearray(octetos)
    for p in puertos:
        datos[(p - 1) // 8] |= 0x80 >> ((p - 1) % 8)
    return bytes(datos)


GEN_ERR = 'el equipo responde con error genErr (posición 1)'


def falla_en(fuente, *oids, error=GEN_ERR):
    """La fuente, con un error de SNMP (el de cliente.Cliente con un genErr) al recorrer esas tablas: lo demás, como
    siempre. El recorrido queda apuntado en sus pedidos."""
    walk = fuente.walk

    async def recorre(oid):
        leido = await walk(oid)
        if oid in oids:
            raise ErrorSNMP(error)
        return leido

    fuente.walk = recorre
    return fuente


def switch_qbridge():
    """Un switch con Q-BRIDGE-MIB: el puerto del bridge n es la interfaz 100+n. 1 y 2 de acceso (VLAN 10 y 20),
    3 troncal (10, 20 y 30), 4 apagado; la interfaz 200 es la VLAN 10 (no es un puerto)."""
    d = {
        L.SYS_NAME: b'sw-planta2', L.SYS_DESCR: b'Switch de ejemplo 24G', L.SYS_OBJECT: '1.3.6.1.4.1.11.2.3.7.11.1',
        L.SYS_UPTIME: 123456, L.SYS_LOCATION: b'Armario planta 2', L.SYS_CONTACT: b'',
        # ENTITY-MIB: 1 = chasis (clase 3), 2 = módulo (clase 9)
        f'{L.ENT_CLASS}.1': 3, f'{L.ENT_CLASS}.2': 9, f'{L.ENT_SERIE}.1': b'SN-EJ-0001', f'{L.ENT_SERIE}.2': b'MOD-1',
        f'{L.ENT_MODELO}.1': b'EJ-2400', f'{L.ENT_SOFTWARE}.1': b'16.10', f'{L.ENT_FABRICANTE}.1': b'',
        f'{L.Q_VLAN_FDB}.0.10': 10, f'{L.Q_VLAN_FDB}.0.20': 20, f'{L.Q_VLAN_FDB}.0.30': 30,
        f'{L.Q_EGRESO}.0.10': mapa(1, 3), f'{L.Q_SIN_ETIQUETA}.0.10': mapa(1),
        f'{L.Q_EGRESO}.0.20': mapa(2, 3), f'{L.Q_SIN_ETIQUETA}.0.20': mapa(2),
        f'{L.Q_EGRESO}.0.30': mapa(3), f'{L.Q_SIN_ETIQUETA}.0.30': mapa(),
        f'{L.Q_PVID}.1': 10, f'{L.Q_PVID}.2': 20, f'{L.Q_PVID}.3': 1, f'{L.Q_PVID}.4': 1,
    }
    for n, (nombre, alias, tipo, admin, oper, velocidad) in enumerate([
            ('1/1', 'Despacho 2.14', 6, 1, 1, 1000), ('1/2', '', 6, 1, 2, 0), ('1/3', 'Hacia sw-core', 6, 1, 1, 10000),
            ('1/4', '', 6, 2, 2, 0)], start=1):
        i = 100 + n
        d.update({f'{L.IF_NAME}.{i}': nombre.encode(), f'{L.IF_DESCR}.{i}': f'Puerto {nombre}'.encode(),
                  f'{L.IF_ALIAS}.{i}': alias.encode(), f'{L.IF_TYPE}.{i}': tipo, f'{L.IF_ADMIN}.{i}': admin,
                  f'{L.IF_OPER}.{i}': oper, f'{L.IF_HIGH_SPEED}.{i}': velocidad,
                  f'{L.IF_MAC}.{i}': bytes([2, 0, 0, 0, 1, n]), f'{L.PUERTO_A_IF}.{n}': i})
    d.update({f'{L.IF_NAME}.200': b'vlan10', f'{L.IF_TYPE}.200': 53, f'{L.IF_ADMIN}.200': 1, f'{L.IF_OPER}.200': 1})
    # tabla de MACs: dos aprendidas en el 1 y el 2, tres detrás del troncal, y la propia (estado 4) que no cuenta
    for fdb, m, puerto, estado in [(10, '02:aa:00:00:00:01', 1, 3), (20, '02:aa:00:00:00:02', 2, 3),
                                   (10, '02:aa:00:00:00:03', 3, 3), (20, '02:aa:00:00:00:04', 3, 3),
                                   (30, '02:aa:00:00:00:05', 3, 3), (10, '02:00:00:00:01:01', 0, 4)]:
        d[f'{L.QFDB_PUERTO}.{fdb}.{mac_indice(m)}'] = puerto
        d[f'{L.QFDB_ESTADO}.{fdb}.{mac_indice(m)}'] = estado
    # LLDP: el puerto local 3 (por nombre) ve a sw-core por su Te1/1/2, con su IP de gestión
    d.update({f'{L.LLDP_LOCAL}.2.3': 5, f'{L.LLDP_LOCAL}.3.3': b'1/3', f'{L.LLDP_LOCAL}.4.3': b'1/3',
              f'{L.LLDP_REMOTO}.4.0.3.1': 4, f'{L.LLDP_REMOTO}.5.0.3.1': bytes([2, 0xcc, 0, 0, 0, 1]),
              f'{L.LLDP_REMOTO}.6.0.3.1': 5, f'{L.LLDP_REMOTO}.7.0.3.1': b'Te1/1/2',
              f'{L.LLDP_REMOTO}.8.0.3.1': b'Hacia planta 2', f'{L.LLDP_REMOTO}.9.0.3.1': b'sw-core',
              f'{L.LLDP_DIRECCION}.0.3.1.1.4.192.0.2.1': 2})
    # ARP (tabla vieja): dos entradas buenas y una no válida
    d.update({f'{L.ARP_VIEJA}.2.200.192.0.2.10': bytes.fromhex('02aa00000001'), f'{L.ARP_VIEJA}.4.200.192.0.2.10': 3,
              f'{L.ARP_VIEJA}.2.200.192.0.2.11': bytes.fromhex('02aa00000002'), f'{L.ARP_VIEJA}.4.200.192.0.2.11': 3,
              f'{L.ARP_VIEJA}.2.200.192.0.2.12': bytes.fromhex('02aa00000009'), f'{L.ARP_VIEJA}.4.200.192.0.2.12': 2})
    return FuenteFija(d)


def switch_cisco():
    """Un Cisco: sin Q-BRIDGE, con la tabla de MACs por VLAN (comunidad@vlan), VTP, CDP y la tabla ARP nueva."""
    d = {
        L.SYS_NAME: b'sw-cpd.ejemplo.test', L.SYS_DESCR: b'Cisco IOS Software, de ejemplo', L.SYS_OBJECT:
            '1.3.6.1.4.1.9.1.1208',
        f'{L.CISCO_VLANS}.1.1': 1, f'{L.CISCO_VLANS}.1.10': 1, f'{L.CISCO_VLANS}.1.20': 1, f'{L.CISCO_VLANS}.1.1002': 1,
        f'{L.CISCO_VLAN_PUERTO}.10101': 10,
        f'{L.CISCO_TRONCAL}.10101': 2, f'{L.CISCO_TRONCAL}.10148': 1,
        # troncal: VLANs 1, 10 y 20 de las 0-1023, y la 1030 de las 1024-2047
        f'{L.CISCO_PERMITIDAS[0]}.10148': mapa(2, 11, 21, octetos=128),
        f'{L.CISCO_PERMITIDAS[1]}.10148': mapa(7, octetos=128),
        f'{L.CDP}.3.10148.1': 1, f'{L.CDP}.4.10148.1': bytes([192, 0, 2, 1]), f'{L.CDP}.6.10148.1': b'sw-core',
        f'{L.CDP}.7.10148.1': b'TenGigabitEthernet1/1/1', f'{L.CDP}.8.10148.1': b'cisco WS-C3850',
        f'{L.ARP_NUEVA}.4.1.1.4.192.0.2.20': bytes.fromhex('02bb00000001'), f'{L.ARP_NUEVA}.6.1.1.4.192.0.2.20': 3,
        f'{L.ARP_NUEVA}.4.1.2.16.' + '.'.join(['254', '128'] + ['0'] * 13 + ['1']): bytes.fromhex('02bb00000002'),
    }
    for i, nombre in [(10101, 'Gi1/0/1'), (10148, 'Gi1/0/48')]:
        d.update({f'{L.IF_NAME}.{i}': nombre.encode(), f'{L.IF_TYPE}.{i}': 6, f'{L.IF_ADMIN}.{i}': 1,
                  f'{L.IF_OPER}.{i}': 1, f'{L.IF_SPEED}.{i}': 1_000_000_000})
    vlans = {
        10: {f'{L.PUERTO_A_IF}.1': 10101, f'{L.PUERTO_A_IF}.48': 10148,
             f'{L.FDB_PUERTO}.{mac_indice("02:bb:00:00:00:01")}': 1, f'{L.FDB_ESTADO}.{mac_indice("02:bb:00:00:00:01")}': 3,
             f'{L.FDB_PUERTO}.{mac_indice("02:cc:00:00:00:09")}': 48, f'{L.FDB_ESTADO}.{mac_indice("02:cc:00:00:00:09")}': 3},
        20: {f'{L.PUERTO_A_IF}.48': 10148,
             f'{L.FDB_PUERTO}.{mac_indice("02:bb:00:00:00:03")}': 48, f'{L.FDB_ESTADO}.{mac_indice("02:bb:00:00:00:03")}': 3},
    }
    return FuenteFija(d, vlans=vlans)


def lee(fuente):
    return asyncio.run(L.lee(fuente))


class LecturaQBridge(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.r = lee(switch_qbridge())

    def test_sistema(self):
        s = self.r.sistema
        self.assertEqual((s.nombre, s.fabricante, s.modelo, s.num_serie, s.version, s.ubicacion),
                         ('sw-planta2', 'HP', 'EJ-2400', 'SN-EJ-0001', '16.10', 'Armario planta 2'))

    def test_puertos(self):
        puertos = {p.nombre: p for p in self.r.puertos()}
        self.assertEqual(list(puertos), ['1/1', '1/2', '1/3', '1/4'])           # la VLAN 10 no es un puerto
        self.assertEqual([p.estado for p in puertos.values()], ['conectado', 'desconectado', 'conectado', 'deshabilitado'])
        self.assertEqual((puertos['1/1'].descripcion, puertos['1/1'].velocidad, puertos['1/1'].mac),
                         ('Despacho 2.14', 1000, '02:00:00:00:01:01'))
        self.assertEqual([(p.modo, p.vlan_acceso, p.vlans) for p in puertos.values()],
                         [('acceso', 10, []), ('acceso', 20, []), ('troncal', None, [10, 20, 30]), ('acceso', 1, [])])

    def test_tabla_de_macs(self):
        nombres = {i.indice: i.nombre for i in self.r.interfaces.values()}
        self.assertEqual(sorted((m.mac, nombres[m.interfaz], m.vlan) for m in self.r.macs), [
            ('02:aa:00:00:00:01', '1/1', 10), ('02:aa:00:00:00:02', '1/2', 20), ('02:aa:00:00:00:03', '1/3', 10),
            ('02:aa:00:00:00:04', '1/3', 20), ('02:aa:00:00:00:05', '1/3', 30)])

    def test_vecinos_y_arp(self):
        [v] = self.r.vecinos
        self.assertEqual((v.protocolo, v.interfaz, v.nombre, v.puerto, v.chasis, v.ip, v.descripcion_puerto),
                         ('LLDP', 103, 'sw-core', 'Te1/1/2', '02:cc:00:00:00:01', '192.0.2.1', 'Hacia planta 2'))
        self.assertEqual(sorted((a.ip, a.mac) for a in self.r.arp),
                         [('192.0.2.10', '02:aa:00:00:00:01'), ('192.0.2.11', '02:aa:00:00:00:02')])

    def test_por_partes(self):
        fuente = switch_qbridge()
        r = asyncio.run(L.lee(fuente, macs=False, vecinos=False, arp=False))
        self.assertEqual((r.macs, r.vecinos, r.arp), ([], [], []))
        self.assertNotIn(L.QFDB_PUERTO, fuente.pedidos)


class LecturaCisco(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.r = lee(switch_cisco())

    def test_vlans_por_vtp(self):
        i = self.r.interfaces
        self.assertEqual((self.r.sistema.fabricante, i[10101].modo, i[10101].vlan_acceso), ('Cisco', 'acceso', 10))
        self.assertEqual((i[10148].modo, i[10148].vlans), ('troncal', [1, 10, 20, 1030]))
        self.assertEqual(i[10148].velocidad, 1000)               # de ifSpeed cuando no hay ifHighSpeed

    def test_tabla_de_macs_por_vlan(self):
        # una lectura por VLAN operativa (no la 1002, que es de las reservadas)
        self.assertEqual(sorted((m.mac, m.interfaz, m.vlan) for m in self.r.macs), [
            ('02:bb:00:00:00:01', 10101, 10), ('02:bb:00:00:00:03', 10148, 20), ('02:cc:00:00:00:09', 10148, 10)])

    def test_cdp_y_arp_nueva(self):
        [v] = self.r.vecinos
        self.assertEqual((v.protocolo, v.interfaz, v.nombre, v.puerto, v.ip, v.plataforma),
                         ('CDP', 10148, 'sw-core', 'TenGigabitEthernet1/1/1', '192.0.2.1', 'cisco WS-C3850'))
        self.assertEqual([(a.ip, a.mac, a.interfaz) for a in self.r.arp], [('192.0.2.20', '02:bb:00:00:00:01', 1)])


class Utilidades(SimpleTestCase):
    def test_mac(self):
        for valor in (bytes.fromhex('02aabbccddee'), '02-AA-BB-CC-DD-EE', '02aa.bbcc.ddee', (2, 170, 187, 204, 221, 238)):
            self.assertEqual(L.mac(valor), '02:aa:bb:cc:dd:ee')
        self.assertEqual([L.mac(x) for x in (b'', b'\x00' * 6, 'hola', None)], ['', '', '', ''])

    def test_bits(self):
        self.assertEqual(L.bits(mapa(1, 8, 9)), [0, 7, 8])
        self.assertEqual(L.bits(mapa(1, 8, 9), desde=1), [1, 8, 9])

    def test_equipo_sin_nada(self):
        r = lee(FuenteFija({L.SYS_NAME: b'impresora'}))
        self.assertEqual((r.sistema.nombre, r.interfaces, r.macs, r.vecinos, r.arp), ('impresora', {}, [], [], []))

    def test_las_claves_no_salen_en_un_error(self):
        c = Credenciales(version='3', usuario='lector', auth='SHA', auth_clave='secreta-1', priv='AES',
                         priv_clave='secreta-2', comunidad='secreta-3')
        self.assertNotIn('secreta', repr(c) + str(c) + repr([c]))


AGENTE = os.environ.get('INVENTARIO_SNMP_PRUEBA')        # p. ej. 127.0.0.1:1161 con un snmpd y la comunidad «publica»


class ContraUnAgente(SimpleTestCase):
    """Contra un snmpd de verdad si se indica en INVENTARIO_SNMP_PRUEBA (no en el pipeline)."""

    def setUp(self):
        if not AGENTE:
            self.skipTest('sin INVENTARIO_SNMP_PRUEBA')
        self.host, puerto = AGENTE.rsplit(':', 1)
        self.puerto = int(puerto)

    def test_lee_un_linux(self):
        r = lee_ya(self.host, Credenciales(comunidad='publica', puerto=self.puerto))
        self.assertEqual(r.sistema.fabricante, 'Net-SNMP')
        self.assertTrue(r.sistema.nombre)
        self.assertTrue(any(i.nombre == 'lo' for i in r.interfaces.values()))

    def test_comunidad_mala(self):
        async def pide():
            async with Cliente(self.host, Credenciales(comunidad='otra', puerto=self.puerto, espera=0.3,
                                                       reintentos=0)) as cliente:
                return await cliente.get(L.SYS_NAME)
        with self.assertRaisesMessage(ErrorSNMP, 'no responde'):
            asyncio.run(pide())


class Comando(SimpleTestCase):
    def test_resumen_sin_guardar_nada(self):
        import io
        from unittest import mock

        from django.core.management import call_command
        salida = io.StringIO()
        with mock.patch('escaner.management.commands.snmp.getpass', return_value='publica') as pregunta, \
                mock.patch('escaner.management.commands.snmp.lee_ya', return_value=lee(switch_qbridge())) as lectura:
            call_command('snmp', '192.0.2.5', stdout=salida)
        self.assertEqual(lectura.call_args.args[1].comunidad, 'publica')
        self.assertEqual(pregunta.call_count, 1)
        texto = salida.getvalue()
        for trozo in ('sw-planta2', 'Fabricante: HP', 'Puertos (4)', 'troncal 10,20,30', 'VLAN 10', '3 MACs',
                      'Despacho 2.14', '1/3            → sw-core Te1/1/2 (192.0.2.1) [LLDP]', 'Tabla ARP: 2'):
            self.assertIn(trozo, texto)

    def test_lo_que_da_el_equipo_no_parte_las_lineas(self):
        # el nombre, la descripción y la ubicación del equipo, los nombres y las descripciones de sus puertos y sus
        # vecinos los da el equipo, y la lectura les deja los saltos de línea: escritos tal cual (un equipo hostil o una
        # respuesta de SNMP v2c falsa), colaban líneas que parecían de la orden o tapaban lo escrito (un retorno de
        # carro). Van como en la línea de lee_snmp (ronda.una_linea)
        import io
        from unittest import mock

        from django.core.management import call_command

        def resumen(fuente):
            salida = io.StringIO()
            with mock.patch('escaner.management.commands.snmp.getpass', return_value='publica'), \
                    mock.patch('escaner.management.commands.snmp.lee_ya', return_value=lee(fuente)):
                call_command('snmp', '192.0.2.5', stdout=salida, no_color=True)
            return salida.getvalue()

        fuente = switch_qbridge()
        hostil = {L.SYS_NAME: b'sw-planta2\r\nPuertos (0)', L.SYS_DESCR: b'Switch\nFabricante: Otro',
                  L.SYS_LOCATION: 'Armario\u2028planta 2'.encode(), f'{L.IF_NAME}.101': b'1/1\rX',
                  f'{L.IF_ALIAS}.101': b'Despacho\n\nMACs en la tabla: 0',
                  f'{L.LLDP_REMOTO}.9.0.3.1': b'sw-core\n[LLDP]', f'{L.LLDP_REMOTO}.7.0.3.1': b'Te1/1/2\tY'}
        fuente.datos.update({tuple(map(int, oid.split('.'))): valor for oid, valor in hostil.items()})
        texto = resumen(fuente)
        lineas = texto.split('\n')
        self.assertEqual(len(lineas), len(resumen(switch_qbridge()).split('\n')))
        self.assertEqual(texto.splitlines(), lineas[:-1])           # ningún otro salto de línea (\r, \u2028...)
        self.assertNotRegex(texto, r'[\x00-\x09\x0b-\x1f\x7f-\x9f]')
        self.assertEqual(lineas[0], r'sw-planta2\r\nPuertos (0)')
        for linea in (r'  Descripción: Switch\nFabricante: Otro', r'  Ubicación: Armario\u2028planta 2'):
            self.assertIn(linea, lineas)
        self.assertTrue(any(t.startswith(r'  1/1\rX ') and t.endswith(r'Despacho\n\nMACs en la tabla: 0')
                            for t in lineas), texto)
        self.assertIn(r'→ sw-core\n[LLDP] Te1/1/2\tY (192.0.2.1) [LLDP]', texto)

    def test_v3_sin_usuario(self):
        from django.core.management import CommandError, call_command
        with self.assertRaisesMessage(CommandError, '--usuario'):
            call_command('snmp', '192.0.2.5', '--v3')
