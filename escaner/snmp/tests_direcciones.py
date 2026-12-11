"""Lo que el lector SNMP lee del propio equipo: sus direcciones IP (IP-MIB), su software instalado y su memoria
(HOST-RESOURCES-MIB), y el número de VLAN de una interfaz de VLAN. Con tablas de mentira (IPs de documentación y
privadas, nombres inventados): no toca la red, y la base solo en manage.py snmp --software (que compara lo leído con el
inventario)."""
import asyncio
import io
import json
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from . import lectura as L
from .cliente import FuenteFija
from .tests import lee, switch_qbridge


def router(**mas):
    """Un router con ipAddrTable: dos IPs en interfaces de VLAN, una de gestión, la de loopback (que no cuenta) y una
    con una máscara que no lo es."""
    d = {
        L.SYS_NAME: b'rt-ejemplo', L.SYS_OBJECT: '1.3.6.1.4.1.9.1.1',
        f'{L.IF_NAME}.20': b'Vlan20', f'{L.IF_TYPE}.20': 53,
        f'{L.IF_NAME}.30': b'Vl30', f'{L.IF_TYPE}.30': 53,
        f'{L.IF_NAME}.1': b'Gi0/0', f'{L.IF_TYPE}.1': 6,
        f'{L.IF_NAME}.99': b'Lo0', f'{L.IF_TYPE}.99': 24,
    }
    for ip, indice, mascara in (('10.20.0.1', 20, '255.255.255.0'), ('10.30.0.1', 30, '255.255.254.0'),
                                ('192.0.2.1', 1, '255.255.255.252'), ('127.0.0.1', 99, '255.0.0.0'),
                                ('198.51.100.7', 1, '255.0.255.0')):
        d.update({f'{L.IP_ADDR}.1.{ip}': ip, f'{L.IP_ADDR}.2.{ip}': indice, f'{L.IP_ADDR}.3.{ip}': mascara})
    d.update(mas)
    return FuenteFija(d)


def servidor():
    """Un servidor con solo ipAddressTable (IPv4 e IPv6), su software y su memoria."""
    v6 = '.'.join(['254', '128'] + ['0'] * 13 + ['1'])
    d = {
        L.SYS_NAME: b'srv-ejemplo', L.SYS_OBJECT: '1.3.6.1.4.1.8072.3.2.10', L.HR_MEMORIA: 16_384_000,
        f'{L.IF_NAME}.2': b'eth0', f'{L.IF_TYPE}.2': 6, f'{L.IF_NAME}.3': b'eth1', f'{L.IF_TYPE}.3': 6,
        # 10.40.0.15/22 en eth0, unicast
        f'{L.IP_ADDRESS}.3.1.4.10.40.0.15': 2, f'{L.IP_ADDRESS}.4.1.4.10.40.0.15': 1,
        f'{L.IP_ADDRESS}.5.1.4.10.40.0.15': f'{L.IP_ADDRESS_PREFIJO}5.2.1.4.10.40.0.0.22',
        # 10.40.0.255: la de difusión (tipo 3), no cuenta
        f'{L.IP_ADDRESS}.3.1.4.10.40.3.255': 2, f'{L.IP_ADDRESS}.4.1.4.10.40.3.255': 3,
        # 172.16.5.9 en eth1, sin prefijo conocido (0.0)
        f'{L.IP_ADDRESS}.3.1.4.172.16.5.9': 3, f'{L.IP_ADDRESS}.4.1.4.172.16.5.9': 1,
        f'{L.IP_ADDRESS}.5.1.4.172.16.5.9': '0.0',
        # la de loopback y una IPv6: fuera
        f'{L.IP_ADDRESS}.3.1.4.127.0.0.1': 1, f'{L.IP_ADDRESS}.4.1.4.127.0.0.1': 1,
        f'{L.IP_ADDRESS}.3.2.16.{v6}': 2, f'{L.IP_ADDRESS}.4.2.16.{v6}': 1,
        f'{L.IP_ADDRESS}.5.2.16.{v6}': f'{L.IP_ADDRESS_PREFIJO}5.2.2.16.{v6}.64',
    }
    for n, (nombre, tipo) in enumerate([(b'Kernel de ejemplo 6.1', 2), (b'controlador-red-ejemplo', 3),
                                        (b'editor-de-textos-ejemplo 2.4', 4), (b'servidor-web-ejemplo 1.25', 4),
                                        (b'paquete-sin-tipo 0.9', 1), (b'', 4), (b'servidor-web-ejemplo 1.25', 4)],
                                       start=1):
        d.update({f'{L.HR_SOFTWARE}.1.{n}': n, f'{L.HR_SOFTWARE}.2.{n}': nombre, f'{L.HR_SOFTWARE}.4.{n}': tipo})
    return FuenteFija(d)


def lee_todo(fuente, **partes):
    return asyncio.run(L.lee(fuente, **partes))


class Direcciones(SimpleTestCase):
    def test_de_ipaddrtable_con_la_mascara(self):
        r = lee(router())
        self.assertEqual([(d.ip, d.prefijo, d.interfaz) for d in r.direcciones], [
            ('10.20.0.1', 24, 20), ('10.30.0.1', 23, 30), ('192.0.2.1', 30, 1), ('198.51.100.7', None, 1)])

    def test_ipaddrtable_manda_sobre_ipaddresstable(self):
        fuente = router(**{f'{L.IP_ADDRESS}.3.1.4.10.99.0.1': 1, f'{L.IP_ADDRESS}.4.1.4.10.99.0.1': 1})
        r = lee(fuente)
        self.assertNotIn('10.99.0.1', [d.ip for d in r.direcciones])
        self.assertNotIn(L.IP_ADDRESS, fuente.pedidos)

    def test_de_ipaddresstable_con_el_prefijo_del_oid(self):
        r = lee(servidor())
        self.assertEqual([(d.ip, d.prefijo, d.interfaz) for d in r.direcciones],
                         [('10.40.0.15', 22, 2), ('172.16.5.9', None, 3)])      # ni difusión, ni loopback, ni IPv6

    def test_un_equipo_sin_ninguna(self):
        r = lee(FuenteFija({L.SYS_NAME: b'impresora'}))
        self.assertEqual((r.direcciones, r.avisos), ([], []))

    def test_se_pueden_dejar_sin_leer(self):
        fuente = router()
        r = lee_todo(fuente, direcciones=False)
        self.assertEqual(r.direcciones, [])
        self.assertNotIn(L.IP_ADDR, fuente.pedidos)

    def test_prefijos(self):
        self.assertEqual([L._prefijo_de_la_mascara(m) for m in ('255.255.255.0', bytes([255, 255, 0, 0]),
                                                                '255.255.255.255', '255.0.255.0', '', None)],
                         [24, 16, 32, None, None, None])
        self.assertEqual([L._prefijo_del_oid(o) for o in (f'{L.IP_ADDRESS_PREFIJO}1.1.4.10.0.0.0.8', '0.0', '',
                                                          f'{L.IP_ADDRESS_PREFIJO}1.2.16.0.128')],
                         [8, None, None, None])


class Software(SimpleTestCase):
    def test_sin_sistema_operativo_ni_controladores(self):
        r = lee_todo(servidor(), software=True)
        self.assertEqual([(s.nombre, s.tipo) for s in r.software], [
            ('editor-de-textos-ejemplo 2.4', 4), ('servidor-web-ejemplo 1.25', 4), ('paquete-sin-tipo 0.9', 1)])

    def test_solo_si_se_pide(self):
        fuente = servidor()
        r = lee_todo(fuente)
        self.assertEqual(r.software, [])
        self.assertNotIn(L.HR_SOFTWARE, fuente.pedidos)

    def test_memoria(self):
        self.assertEqual(lee(servidor()).sistema.memoria_kb, 16_384_000)
        self.assertEqual(lee(router()).sistema.memoria_kb, 0)


class VlanDeLaInterfaz(SimpleTestCase):
    def test_cada_forma(self):
        for nombre in ('Vlan20', 'Vl20', 'Vlanif20', 'vlan.20', 'irb.20', 'VLAN 20', 'vlan20', 'VLAN0020'):
            with self.subTest(nombre=nombre):
                self.assertEqual(L.vlan_de_la_interfaz(nombre), 20)

    def test_las_que_no_son_svi(self):
        for nombre in ('Gi1/0/20', 'eth0', 'Lo0', 'Vlan', 'vlan0', 'Vlan4095', 'Port-channel20', 'xe-0/0/20.0', '',
                       None, 'Vlan20 extra'):
            with self.subTest(nombre=nombre):
                self.assertIsNone(L.vlan_de_la_interfaz(nombre))


class Comando(TestCase):
    def lanza(self, lectura, *argumentos):
        salida = io.StringIO()
        with mock.patch('escaner.management.commands.snmp.getpass', return_value='publica'), \
                mock.patch('escaner.management.commands.snmp.lee_ya', return_value=lectura) as lee_ya:
            call_command('snmp', '192.0.2.5', *argumentos, stdout=salida)
        return salida.getvalue(), lee_ya

    def test_direcciones_y_software(self):
        texto, lee_ya = self.lanza(lee_todo(servidor(), software=True), '--software')
        self.assertTrue(lee_ya.call_args.kwargs['software'])
        for trozo in ('Memoria: 16000 MB', 'Direcciones del equipo (2)', '10.40.0.15/22       eth0',
                      '172.16.5.9          eth1', 'Software instalado: 3', 'Se darían de alta en el catálogo (3):'):
            self.assertIn(trozo, texto)

    def test_sin_software_no_lo_pide_ni_lo_cuenta(self):
        texto, lee_ya = self.lanza(lee(router()))
        self.assertFalse(lee_ya.call_args.kwargs['software'])
        self.assertNotIn('Software instalado', texto)
        self.assertIn('10.20.0.1/24        Vlan20', texto)
        # un switch sin direcciones no enseña el apartado
        texto, _ = self.lanza(lee(switch_qbridge()))
        self.assertNotIn('Direcciones del equipo', texto)

    def test_json_con_todo(self):
        texto, _ = self.lanza(lee_todo(servidor(), software=True), '--software', '--json')
        datos = json.loads(texto)
        self.assertEqual(datos['direcciones'], [{'ip': '10.40.0.15', 'prefijo': 22, 'interfaz': 2},
                                                {'ip': '172.16.5.9', 'prefijo': None, 'interfaz': 3}])
        self.assertEqual([s['nombre'] for s in datos['software']],
                         ['editor-de-textos-ejemplo 2.4', 'servidor-web-ejemplo 1.25', 'paquete-sin-tipo 0.9'])
        self.assertEqual(datos['sistema']['memoria_kb'], 16_384_000)
        self.assertEqual({'sistema', 'interfaces', 'macs', 'vecinos', 'arp', 'direcciones', 'software', 'avisos',
                          'enruta'}, set(datos))
        self.assertIsNone(datos['enruta'])          # no da ipForwarding

    def test_si_enruta(self):
        for valor, trozo in ((1, 'Enruta: sí (ipForwarding): sus direcciones cuentan para la puerta de enlace'),
                             (2, 'Enruta: no (ipForwarding): sus direcciones no cuentan'),
                             (None, 'Enruta: no lo dice (no da ipForwarding): sus direcciones no cuentan')):
            with self.subTest(valor=valor):
                texto, _ = self.lanza(lee(router(**({L.IP_FORWARDING: valor} if valor else {}))))
                self.assertIn(trozo, texto)


class Enruta(SimpleTestCase):
    """Si el equipo enruta, de su ipForwarding (IP-MIB), en la misma consulta que el sistema: 1, sí; 2, no. Sin él, o
    con otro valor, no se sabe (None): sus direcciones no cuentan para la puerta de enlace de los segmentos."""

    def test_de_su_ipforwarding(self):
        for valor, enruta in ((1, True), (2, False), (b'1', True), (0, None), (3, None), (b'no', None), (True, None)):
            with self.subTest(valor=valor):
                self.assertIs(lee(router(**{L.IP_FORWARDING: valor})).enruta, enruta)
        self.assertIsNone(lee(router()).enruta)

    def test_va_en_la_consulta_del_sistema(self):
        """En el mismo GET que el sistema (no es una consulta más); uno que no lo da (como hrMemorySize) no pierde el
        sistema: lo que no tiene sale sin valor."""
        fuente, consultas = router(), []
        get = fuente.get

        async def apunta(*oids):
            consultas.append(oids)
            return await get(*oids)

        fuente.get = apunta
        lectura = lee(fuente)
        self.assertTrue(any(L.SYS_NAME in oids and L.IP_FORWARDING in oids for oids in consultas))
        self.assertEqual((lectura.sistema.nombre, lectura.enruta), ('rt-ejemplo', None))
