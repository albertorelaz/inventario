"""
Valores que no son lo que dice su MIB: un número que llega como texto, una MAC corta, un número negativo o enorme, un
texto que no es UTF-8, un mapa de bits que es un número, un índice con un byte de más de 255... Ninguno tira la lectura
del equipo: se salta ese valor (o esa fila) y lo demás se lee, sin quedarse con un valor equivocado (lectura.py,
fabricantes.py, aplica.py, conexiones/snmp.py y la API de los Palo Alto). Las grabaciones son inventadas, como las de
snmpsim (snmprec.py), con IPs de documentación y MACs 02:.
"""
import asyncio
from unittest import mock

from django.test import SimpleTestCase, TestCase

from conexiones.snmp import datos_del_puerto
from escaner import api_panos
from maquinas.models import Maquina

from . import fabricantes as F
from . import lectura as L
from . import snmprec
from .aplica import datos_de_la_maquina
from .cliente import FuenteFija
from .tests import mac_indice, mapa
from .tests_fabricantes_snmp import fortigate, sistema


def _fdb(fdb, indice_mac, puerto, estado, tipo_puerto='2', tipo_estado='2'):
    indice = f'{fdb}.{indice_mac}'
    return [f'{L.QFDB_PUERTO}.{indice}|{tipo_puerto}|{puerto}', f'{L.QFDB_ESTADO}.{indice}|{tipo_estado}|{estado}']


def grabacion_rara():
    """Un switch de tres puertos que da casi todo mal (cada valor raro, con lo que tiene que salir de él)."""
    lineas = [
        # el sistema: el tiempo encendido en texto, la memoria negativa, la ubicación en Latin-1 con un NUL detrás y la
        # clase del chasis como texto («3»)
        f'{L.SYS_DESCR}|4|Switch de ejemplo 24G', f'{L.SYS_OBJECT}|6|1.3.6.1.4.1.11.2.3.7.11.1',
        f'{L.SYS_UPTIME}|4|mucho', f'{L.SYS_NAME}|4|sw-raro', f'{L.SYS_LOCATION}|4x|416c6d6163e96e00',
        f'{L.HR_MEMORIA}|2|-1024',
        f'{L.ENT_CLASS}.1|4|3', f'{L.ENT_SERIE}.1|4|SN-EJ-0009', f'{L.ENT_MODELO}.1|4|EJ-2400',
        # 1/1: ifSpeed como texto (1 Gb/s) y una MAC de 3 bytes (sin MAC)
        f'{L.IF_NAME}.1|4|1/1', f'{L.IF_TYPE}.1|2|6', f'{L.IF_ADMIN}.1|2|1', f'{L.IF_OPER}.1|2|1',
        f'{L.IF_SPEED}.1|4|1000000000', f'{L.IF_MAC}.1|4x|02aabb',
        # 1/2: el tipo como texto, un ifHighSpeed imposible (100 Tb/s) y el ifSpeed de «más de lo que cabe»: sin
        # velocidad; la descripción en Latin-1
        f'{L.IF_NAME}.2|4|1/2', f'{L.IF_TYPE}.2|4|6', f'{L.IF_ADMIN}.2|2|1', f'{L.IF_OPER}.2|2|2',
        f'{L.IF_HIGH_SPEED}.2|66|100000000', f'{L.IF_SPEED}.2|66|4294967295', f'{L.IF_MAC}.2|4x|02aabbccdd02',
        f'{L.IF_ALIAS}.2|4x|416c6d6163e96e',
        # 1/3: un ifHighSpeed negativo y un ifSpeed «²» (una cifra para isdigit(), no para int()); el estado
        # administrativo en texto (no es «deshabilitado»)
        f'{L.IF_NAME}.3|4|1/3', f'{L.IF_TYPE}.3|2|6', f'{L.IF_ADMIN}.3|4|up', f'{L.IF_OPER}.3|2|1',
        f'{L.IF_HIGH_SPEED}.3|2|-5', f'{L.IF_SPEED}.3|4|²',
        # una interfaz con el índice 0: no es una interfaz
        f'{L.IF_NAME}.0|4|fantasma', f'{L.IF_TYPE}.0|2|6',
        # el bridge: el puerto 2 con su interfaz en texto (vale: es un número); las que no son una interfaz, en
        # LosPuertosDelBridge
        f'{L.PUERTO_A_IF}.1|2|1', f'{L.PUERTO_A_IF}.2|4|2', f'{L.PUERTO_A_IF}.3|2|3',
        # las VLANs: la 10 con un mapa de bits (sin etiqueta en el 1, con ella en el 3); la 20, con un número donde va
        # el mapa (no dice nada); el PVID del 2 en un texto que no es un número
        f'{L.Q_VLAN_FDB}.0.10|2|10', f'{L.Q_VLAN_FDB}.0.20|4|veinte',
        f'{L.Q_EGRESO}.0.10|4x|{mapa(1, 3).hex()}', f'{L.Q_SIN_ETIQUETA}.0.10|4x|{mapa(1).hex()}',
        f'{L.Q_EGRESO}.0.20|2|5', f'{L.Q_SIN_ETIQUETA}.0.20|2|5',
        f'{L.Q_PVID}.1|2|10', f'{L.Q_PVID}.2|4|veinte', f'{L.Q_PVID}.3|2|1',
        # LLDP en el 3: el subtipo del chasis en texto («4», una MAC) y el nombre del vecino en Latin-1 («núcleo»)
        f'{L.LLDP_LOCAL}.3.3|4|1/3',
        f'{L.LLDP_REMOTO}.4.0.3.1|4|4', f'{L.LLDP_REMOTO}.5.0.3.1|4x|02cc00000001', f'{L.LLDP_REMOTO}.6.0.3.1|2|5',
        f'{L.LLDP_REMOTO}.7.0.3.1|4|Te1/1/2', f'{L.LLDP_REMOTO}.9.0.3.1|4x|6efa636c656f',
        # y otro con el chasis de MAC (subtipo 4) de 3 bytes: sin chasis
        f'{L.LLDP_REMOTO}.4.0.3.2|2|4', f'{L.LLDP_REMOTO}.5.0.3.2|4x|02cc00', f'{L.LLDP_REMOTO}.9.0.3.2|4|sw-otro',
        # la tabla ARP: una buena, una con la MAC corta, una con la MAC en texto y una IP con un byte de más de 255
        f'{L.ARP_NUEVA}.4.1.1.4.192.0.2.10|4x|02aa00000001', f'{L.ARP_NUEVA}.6.1.1.4.192.0.2.10|2|3',
        f'{L.ARP_NUEVA}.4.1.1.4.192.0.2.11|4x|02aa', f'{L.ARP_NUEVA}.6.1.1.4.192.0.2.11|2|3',
        f'{L.ARP_NUEVA}.4.1.1.4.192.0.2.12|4|02-AA-00-00-00-0C', f'{L.ARP_NUEVA}.6.1.1.4.192.0.2.12|2|3',
        f'{L.ARP_NUEVA}.4.1.1.4.192.0.2.300|4x|02aa00000003', f'{L.ARP_NUEVA}.6.1.1.4.192.0.2.300|2|3',
        # sus direcciones: una con una máscara que no lo es y otra con la interfaz en un texto que no es un número
        f'{L.IP_ADDR}.1.192.0.2.1|64|192.0.2.1', f'{L.IP_ADDR}.2.192.0.2.1|2|1', f'{L.IP_ADDR}.3.192.0.2.1|4|ffff',
        f'{L.IP_ADDR}.1.192.0.2.129|64|192.0.2.129', f'{L.IP_ADDR}.2.192.0.2.129|4|uno',
        f'{L.IP_ADDR}.3.192.0.2.129|64|255.255.255.128',
        # el software: uno con el tipo en texto que no es un número (tipo desconocido, 1) y uno con el nombre en Latin-1
        f'{L.HR_SOFTWARE}.2.1|4|agente-ejemplo', f'{L.HR_SOFTWARE}.4.1|4|app',
        f'{L.HR_SOFTWARE}.2.2|4x|476573746f7220e1', f'{L.HR_SOFTWARE}.4.2|2|4',
    ]
    # la tabla de MACs: una buena; una con un número de más de 255 en la MAC del índice; una con el puerto en un texto
    # que no es un número; una con el estado en texto; una de una VLAN que no está en dot1qVlanFdbId (su número, el de
    # la VLAN) y una de la base de datos 5000 (no es una VLAN: sin VLAN)
    lineas += _fdb(10, mac_indice('02:aa:00:00:00:01'), 1, 3)
    lineas += _fdb(10, '2.170.0.0.0.300', 1, 3)
    lineas += _fdb(10, mac_indice('02:aa:00:00:00:03'), 'tres', 3, tipo_puerto='4')
    lineas += _fdb(10, mac_indice('02:aa:00:00:00:04'), 3, 'learned', tipo_estado='4')
    lineas += _fdb(20, mac_indice('02:aa:00:00:00:05'), 2, 3)
    lineas += _fdb(5000, mac_indice('02:aa:00:00:00:06'), 2, 3)
    return FuenteFija(snmprec.valores('\n'.join(lineas)))


def lee(fuente, **partes):
    return asyncio.run(L.lee(fuente, **partes))


class Utilidades(SimpleTestCase):
    def test_entero(self):
        for valor, esperado in ((7, 7), ('7', 7), (b' 7 ', 7), (b'007', 7), (0, 0), (-3, -3), ('-3', None),
                                ('²', None), ('٣', None), ('7.5', None), (7.5, None), (True, None), (None, None),
                                (b'\xff', None), ('', None), ('1' * 21, None)):
            with self.subTest(valor=valor):
                self.assertEqual(L.entero(valor), esperado)
        self.assertIsNone(L.entero(-1, 0))
        self.assertIsNone(L.entero(2 ** 40, maximo=2 ** 31))
        self.assertEqual((L.indice_valido(0), L.indice_valido(5), L.indice_valido(2 ** 31)), (None, 5, None))
        self.assertEqual([L.vlan_valida(v) for v in (0, 1, '20', 4094, 4095, -1, b'x')],
                         [None, 1, 20, 4094, None, None, None])

    def test_texto(self):
        # UTF-8, si lo es; si no, la página de códigos de Windows o Latin-1; sin caracteres de control
        self.assertEqual(L.texto('Almacén'.encode()), 'Almacén')
        self.assertEqual(L.texto(b'Almac\xe9n'), 'Almacén')
        self.assertEqual(L.texto(b'sw\x00-1\x07 '), 'sw-1')
        self.assertEqual(L.texto(b'\x81\x8d'), '')            # ni cp1252: Latin-1, y son de control
        self.assertEqual(L.texto(bytearray(b'abc')), 'abc')
        self.assertEqual((L.texto(None), L.texto(5)), ('', '5'))

    def test_velocidad(self):
        self.assertEqual(L.velocidad(1000, None), 1000)
        self.assertEqual(L.velocidad(None, b'100000000'), 100)               # ifSpeed en texto
        self.assertEqual(L.velocidad(0, 10_000_000), 10)
        self.assertEqual(L.velocidad(None, 4294967295), 0)                   # «más de lo que cabe»: no se sabe
        self.assertEqual(L.velocidad(100_000_000, 1_000_000_000), 1000)      # ifHighSpeed imposible: la de ifSpeed
        self.assertEqual(L.velocidad(-5, '²'), 0)
        self.assertEqual(L.velocidad(b'diez', None), 0)

    def test_mac(self):
        self.assertEqual(L.mac(bytes.fromhex('02aabbccddee')), '02:aa:bb:cc:dd:ee')
        for valor in ('02:AA:BB:CC:DD:EE', '2:aa:bb:cc:dd:ee', '02aa.bbcc.ddee', '02aabbccddee', '02 aa bb cc dd ee',
                      b'02-aa-bb-cc-dd-ee', (2, 170, 187, 204, 221, 238), ['2', '170', '187', '204', '221', '238']):
            with self.subTest(valor=valor):
                self.assertEqual(L.mac(valor), '02:aa:bb:cc:dd:ee')
        # una corta o larga, un índice con un número de más de 255 o negativo, unos bytes que no son texto, un número
        for valor in (b'\x02\xaa\xbb', bytes(7), (2, 170, 187, 204, 221, 300), (2, 170, 187, 204, 221, -1),
                      (2, 170, 187), '02:aa:bb:cc:dd', '02:aa:bb:cc:dd:ee:ff', '02:aa:bb:cc:dd:zz', '02:aa-bb:cc:dd:ee',
                      b'\xff' * 12, 12345, 2.5, None, ''):
            with self.subTest(valor=valor):
                self.assertEqual(L.mac(valor), '')

    def test_bits(self):
        self.assertEqual(L.bits(mapa(1, 3), desde=1), [1, 3])
        for valor in (5, '5', None, [1, 2]):
            with self.subTest(valor=valor):
                self.assertEqual(L.bits(valor), [])


class UnEquipoQueDaValoresRaros(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lectura = lee(grabacion_rara(), software=True)

    def test_el_sistema(self):
        s = self.lectura.sistema
        # sin tiempo encendido ni memoria (no se sabe), la ubicación en su texto, y el chasis por su clase en texto
        self.assertEqual((s.nombre, s.ubicacion, s.activo_desde, s.memoria_kb), ('sw-raro', 'Almacén', 0, 0))
        self.assertEqual((s.modelo, s.num_serie), ('EJ-2400', 'SN-EJ-0009'))

    def test_los_puertos(self):
        self.assertEqual(sorted(self.lectura.interfaces), [1, 2, 3])          # sin la del índice 0
        puertos = self.lectura.puertos()
        self.assertEqual([(p.nombre, p.estado, p.velocidad, p.mac) for p in puertos], [
            ('1/1', 'conectado', 1000, ''), ('1/2', 'desconectado', 0, '02:aa:bb:cc:dd:02'),
            ('1/3', 'conectado', 0, '')])
        self.assertEqual(self.lectura.interfaces[2].descripcion, 'Almacén')
        # el 1 de acceso en la 10, el 3 troncal; el 2 no se sabe (su PVID no es un número): sin modo, no «de acceso»
        self.assertEqual([(p.modo, p.vlan_acceso, p.vlans) for p in puertos], [
            ('acceso', 10, []), ('', None, []), ('troncal', None, [10])])

    def test_la_tabla_de_macs(self):
        # la buena; la de una VLAN sin su base de datos, con la VLAN de su número; la de la 5000, sin VLAN. Las demás
        # filas, fuera
        self.assertEqual(sorted((m.mac, m.interfaz, m.vlan) for m in self.lectura.macs), [
            ('02:aa:00:00:00:01', 1, 10), ('02:aa:00:00:00:05', 2, 20), ('02:aa:00:00:00:06', 2, None)])

    def test_vecinos_arp_direcciones_y_software(self):
        self.assertEqual([(v.interfaz, v.nombre, v.chasis, v.puerto) for v in self.lectura.vecinos], [
            (3, 'núcleo', '02:cc:00:00:00:01', 'Te1/1/2'), (3, 'sw-otro', '', '')])
        self.assertEqual([(e.ip, e.mac, e.interfaz) for e in self.lectura.arp], [
            ('192.0.2.10', '02:aa:00:00:00:01', 1), ('192.0.2.12', '02:aa:00:00:00:0c', 1)])
        self.assertEqual([(d.ip, d.prefijo, d.interfaz) for d in self.lectura.direcciones], [
            ('192.0.2.1', None, 1), ('192.0.2.129', 25, None)])
        self.assertEqual([(s.nombre, s.tipo) for s in self.lectura.software], [('agente-ejemplo', 1), ('Gestor á', 4)])

    def test_sin_avisos(self):
        # nada ha hecho fallar una parte: cada valor raro se ha saltado donde estaba
        self.assertEqual(self.lectura.avisos, [])


def _fdb_bridge(mac, puerto):
    """Una fila de la tabla de MACs de BRIDGE-MIB (dot1dTpFdbTable): la MAC, en ese puerto del bridge, aprendida."""
    return [f'{L.FDB_PUERTO}.{mac_indice(mac)}|2|{puerto}', f'{L.FDB_ESTADO}.{mac_indice(mac)}|2|3']


class LosPuertosDelBridge(SimpleTestCase):
    """dot1dBasePortIfIndex da la interfaz de cada puerto del bridge. Un valor que no es una interfaz (-1, un texto)
    dice que la de ese puerto no se sabe: sus MACs van sin puerto y su VLAN no es la de ninguna interfaz. Nunca se toma
    el número del puerto del bridge por su interfaz, que sería la de otro (lo que se hace sin esa tabla, o con el 0 de
    los que dan «no tiene», los VOSS)."""

    def test_un_linux_que_da_menos_uno_en_todos(self):
        # como un punto de acceso con Linux: el bridge tiene sus puertos 1 a 9 con la interfaz -1, y sus interfaces
        # 1 a 7 son la de loopback, un túnel, la Ethernet, las dos de wifi y el propio bridge: el puerto 4 del bridge
        # no es eth0 (la interfaz 4), ni el 5 es wlan0
        lineas = [f'{L.SYS_NAME}|4|ap-norte', f'{L.SYS_OBJECT}|6|1.3.6.1.4.1.207.1.4.999']
        for indice, nombre, tipo in ((1, 'lo', 24), (2, 'sit0', 131), (3, 'dl2t0', 1), (4, 'eth0', 6),
                                     (5, 'wlan0', 71), (6, 'wlan1', 71), (7, 'brtrunk', 209)):
            lineas += [f'{L.IF_NAME}.{indice}|4|{nombre}', f'{L.IF_TYPE}.{indice}|2|{tipo}']
        lineas += [f'{L.PUERTO_A_IF}.{p}|2|-1' for p in range(1, 10)]
        for puerto in range(1, 8):
            lineas += _fdb_bridge(f'02:ab:00:00:00:0{puerto}', puerto)
        lectura = lee(FuenteFija(snmprec.valores('\n'.join(lineas))), vecinos=False, arp=False, direcciones=False)
        self.assertEqual(sorted((m.mac, m.interfaz) for m in lectura.macs),
                         [(f'02:ab:00:00:00:0{p}', None) for p in range(1, 8)])
        self.assertEqual(lectura.avisos, [])

    def test_unos_si_y_otros_no(self):
        # el puerto 1, en su interfaz; el 2 da -2 y el 3 un texto: sin interfaz (ni sus MACs ni su VLAN van a la 2 o
        # la 3); el 4 da 0 (no tiene) y el 5 no está en la tabla: el número tal cual, si no es la interfaz de otro
        lineas = [f'{L.SYS_NAME}|4|sw-mezcla', f'{L.SYS_OBJECT}|6|1.3.6.1.4.1.11.2.3.7.11.1']
        for indice in range(1, 6):
            lineas += [f'{L.IF_NAME}.{indice}|4|1/{indice}', f'{L.IF_TYPE}.{indice}|2|6']
        lineas += [f'{L.PUERTO_A_IF}.1|2|1', f'{L.PUERTO_A_IF}.2|2|-2', f'{L.PUERTO_A_IF}.3|4|tres',
                   f'{L.PUERTO_A_IF}.4|2|0']
        for puerto in range(1, 6):
            lineas += _fdb_bridge(f'02:ab:00:00:01:0{puerto}', puerto)
        # la VLAN 10, sin etiqueta en los puertos 1 a 3 del bridge (y su PVID)
        lineas += [f'{L.Q_EGRESO}.0.10|4x|{mapa(1, 2, 3).hex()}', f'{L.Q_SIN_ETIQUETA}.0.10|4x|{mapa(1, 2, 3).hex()}']
        lineas += [f'{L.Q_PVID}.{p}|2|10' for p in (1, 2, 3)]
        lectura = lee(FuenteFija(snmprec.valores('\n'.join(lineas))), vecinos=False, arp=False, direcciones=False)
        self.assertEqual(sorted((m.mac, m.interfaz) for m in lectura.macs), [
            ('02:ab:00:00:01:01', 1), ('02:ab:00:00:01:02', None), ('02:ab:00:00:01:03', None),
            ('02:ab:00:00:01:04', 4), ('02:ab:00:00:01:05', 5)])
        self.assertEqual([(i.indice, i.modo, i.vlan_acceso) for i in lectura.puertos()], [
            (1, 'acceso', 10), (2, '', None), (3, '', None), (4, '', None), (5, '', None)])


class UnaParteQueFalla(SimpleTestCase):
    """Si aun así algo que da el equipo hace fallar una parte (lo que no se ha previsto), esa parte sale vacía con un
    aviso y las demás se leen. Los errores del equipo (ErrorSNMP: no responde) siguen siendo de todo el equipo."""

    def test_la_tabla_arp(self):
        with mock.patch.object(L.Lector, 'arp', mock.AsyncMock(side_effect=TypeError('valor raro'))):
            lectura = lee(grabacion_rara())
        self.assertEqual(lectura.arp, [])
        self.assertEqual(lectura.avisos, ['No se ha podido leer la tabla ARP: el equipo da un valor que no se entiende '
                                          '(TypeError). Sale vacío; lo demás se ha leído.'])
        # lo demás, leído
        self.assertEqual(len(lectura.macs), 3)
        self.assertEqual(len(lectura.direcciones), 2)

    def test_las_vlans_ni_a_medias(self):
        # si fallan las VLANs después de poner el modo de algún puerto, ninguno se queda con modo: no se sabe
        async def a_medias(lector, interfaces, es_cisco):
            interfaces[1].modo, interfaces[1].vlan_acceso = 'acceso', 10
            raise ValueError('valor raro')

        with mock.patch.object(L.Lector, 'vlans', a_medias):
            lectura = lee(grabacion_rara())
        self.assertEqual({(p.modo, p.vlan_acceso, tuple(p.vlans)) for p in lectura.puertos()}, {('', None, ())})
        self.assertIn('No se ha podido leer las VLANs de los puertos', lectura.avisos[0])
        self.assertEqual(len(lectura.macs), 3)

    def test_un_error_del_equipo_sigue_siendo_de_todo_el_equipo(self):
        from .cliente import ErrorSNMP
        with mock.patch.object(L.Lector, 'arp', mock.AsyncMock(side_effect=ErrorSNMP('no responde'))):
            with self.assertRaises(ErrorSNMP):
                lee(grabacion_rara())


class LoDeCadaFabricante(SimpleTestCase):
    def test_la_memoria_de_un_fortigate(self):
        # en texto, la de verdad; negativa, en texto que no es un número o imposible (más de 1 PB), ninguna
        for valor, esperado in ((b'8000000', 8000000), (-1, 0), (b'mucha', 0), (2 ** 41, 0), ('²', 0)):
            with self.subTest(valor=valor):
                s, avisos = sistema(fortigate(**{F.FG_MEMORIA: valor}))
                self.assertEqual((s.memoria_kb, avisos), (esperado, []))

    def test_textos_y_modelos(self):
        # la serie con un NUL y la versión en Latin-1: su texto
        s, _ = sistema(fortigate(serie=b'FG200FTK00000001\x00', **{F.FG_VERSION: b'v7.2.5,build1517 (GA.F) \xe9'}))
        self.assertEqual((s.num_serie, s.version), ('FG200FTK00000001', '7.2.5 build1517'))
        # un sysObjectID con un número que no lo es («²»): sin modelo de su registro, el de su nº de serie
        s, _ = sistema(fortigate('1.3.6.1.4.1.12356.101.1.²'))
        self.assertEqual(s.modelo, 'FortiGate 200F')


class LoQueSeGuarda(TestCase):
    def test_la_velocidad_del_puerto(self):
        # lo que no cabe en el campo ni es la de un puerto, ninguna (como 0: no se sabe)
        for velocidad, esperado in ((1000, 1000), (0, None), (-10, None), (L.VELOCIDAD_MAXIMA + 1, None),
                                    (True, None), ('1000', None), (None, None)):
            with self.subTest(velocidad=velocidad):
                self.assertEqual(datos_del_puerto(L.Interfaz(1, velocidad=velocidad))['velocidad'], esperado)

    def test_las_macs_de_un_bridge_sin_interfaces(self):
        # las MACs de los puertos del bridge sin interfaz (-1), en las MACs vistas sin puerto: no en eth0 ni en wlan0,
        # las interfaces con el número de esos puertos
        from conexiones.models import MacVista
        from conexiones.snmp import aplica_interfaces, aplica_tabla_macs
        lineas = [f'{L.IF_NAME}.4|4|eth0', f'{L.IF_TYPE}.4|2|6', f'{L.IF_NAME}.5|4|wlan0', f'{L.IF_TYPE}.5|2|71',
                  f'{L.PUERTO_A_IF}.4|2|-1', f'{L.PUERTO_A_IF}.5|2|-1', *_fdb_bridge('02:ab:00:00:02:04', 4),
                  *_fdb_bridge('02:ab:00:00:02:05', 5)]
        lectura = lee(FuenteFija(snmprec.valores('\n'.join(lineas))), vecinos=False, arp=False, direcciones=False)
        ap = Maquina.objects.create(nombre='ap-norte')
        aplica_interfaces(ap, lectura.interfaces)
        aplica_tabla_macs(ap, lectura.macs, interfaces=lectura.interfaces)
        self.assertEqual(sorted(MacVista.objects.filter(switch=ap).values_list('mac', 'puerto')),
                         [('02:ab:00:00:02:04', None), ('02:ab:00:00:02:05', None)])
        self.assertEqual(sorted(ap.puertos_red.values_list('puerto', flat=True)), ['eth0', 'wlan0'])

    def test_la_memoria_de_la_maquina(self):
        maquina = Maquina(nombre='srv-ejemplo')
        for memoria, esperado in ((2048 * 1024, 2048), ('mucha', None), (-4096, None), (2 ** 50, None), (512, None)):
            with self.subTest(memoria=memoria):
                datos = datos_de_la_maquina(maquina, L.Sistema(memoria_kb=memoria), de_red=False)
                self.assertEqual(datos.get('memoria_mb'), esperado)


class LaApiDelCortafuegos(SimpleTestCase):
    """Lo mismo en lo que da la API XML de un PAN-OS (escaner/api_panos.py)."""

    def test_velocidad_vlan_y_total(self):
        interfaces = b"""<response status="success"><result><ifnet>
          <entry><name>ethernet1/1.20</name><zone>z</zone><tag>99999</tag><ip>N/A</ip></entry>
          <entry><name>ethernet1/1.30</name><zone>z</zone><tag>\xc2\xb2</tag><ip>N/A</ip></entry>
          <entry><name>ethernet1/1.40</name><zone>z</zone><tag>40</tag><ip>N/A</ip></entry>
        </ifnet><hw>
          <entry><name>ethernet1/1</name><state>up</state><mac>02:00:00:00:10:11</mac><speed>99999999999</speed></entry>
          <entry><name>ethernet1/2</name><state>up</state><mac>02:00:00:00:10</mac><speed>\xc2\xb2</speed></entry>
          <entry><name>ethernet1/3</name><state>up</state><mac>02:00:00:00:10:13</mac><speed>-100</speed></entry>
        </hw></result></response>"""
        leidas, _ = api_panos.lee_interfaces(api_panos.respuesta(200, interfaces))
        por_nombre = {i.nombre: i for i in leidas.values()}
        self.assertEqual([(n, por_nombre[n].velocidad, por_nombre[n].mac) for n in ('ethernet1/1', 'ethernet1/2',
                                                                                      'ethernet1/3')],
                         [('ethernet1/1', 0, '02:00:00:00:10:11'), ('ethernet1/2', 0, ''),
                          ('ethernet1/3', 0, '02:00:00:00:10:13')])
        # una etiqueta que no es una VLAN: sin modo (ni VLAN)
        self.assertEqual([(por_nombre[n].modo, por_nombre[n].vlan_acceso) for n in
                          ('ethernet1/1.20', 'ethernet1/1.30', 'ethernet1/1.40')],
                         [('', None), ('', None), ('acceso', 40)])
        arp = b"""<response status="success"><result><total>\xc2\xb2</total><entries>
          <entry><status>c</status><ip>192.0.2.20</ip><mac>02:00:00:00:53:20</mac><interface>x</interface></entry>
          <entry><status>c</status><ip>192.0.2.21</ip><mac>02:00:00:00:53</mac><interface>x</interface></entry>
          <entry><status>c</status><ip>192.0.2.300</ip><mac>02:00:00:00:53:22</mac><interface>x</interface></entry>
        </entries></result></response>"""
        entradas, aviso = api_panos.lee_arp(api_panos.respuesta(200, arp))
        self.assertEqual(([(e.ip, e.mac) for e in entradas], aviso), ([('192.0.2.20', '02:00:00:00:53:20')], ''))
