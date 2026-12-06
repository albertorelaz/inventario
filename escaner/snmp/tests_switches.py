"""
La lectura de los switches de Juniper, HPE/Aruba y Extreme con una grabación de cada uno (grabaciones/*.snmprec, con la
forma de las grabaciones públicas de LibreNMS y los valores inventados: ver la cabecera de cada una), y lo que tienen de
raro unos cuantos más con tablas de mentira (cliente.FuenteFija): los BOSS, los Enterasys, los SRX, los Cisco con un
usuario de SNMP v3 sin los contextos de las VLANs. Las MACs, las IPs, los nombres y los nºs de serie son inventados.
"""
import asyncio
from pathlib import Path
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from maquinas.models import CategoriaMaquina, Fabricante, Maquina, Modelo, SistemaOperativo

from . import fabricantes as F
from . import lectura as L
from . import aplica, ronda, snmprec
from .aplica import aplica_lectura, simula_sistema
from .cliente import FuenteFija
from .tests import GEN_ERR, falla_en, mac_indice, mapa

GRABACIONES = Path(__file__).resolve().parent / 'grabaciones'


class Contada(FuenteFija):
    """La fuente fija, apuntando cada GET."""

    def __init__(self, datos, vlans=None):
        super().__init__(datos, vlans=vlans)
        self.gets = []

    async def get(self, *oids):
        self.gets.append(oids)
        return await super().get(*oids)


def grabacion(nombre):
    fuente = snmprec.fuente(GRABACIONES / f'{nombre}.snmprec')
    return Contada({'.'.join(map(str, k)): v for k, v in fuente.datos.items()})


def lee(fuente):
    return asyncio.run(L.lee(fuente))


def sistema(s):
    return s.fabricante, s.modelo, s.num_serie, s.version


def modos(r):
    return {p.nombre: (p.modo, p.vlan_acceso, p.vlans) for p in r.puertos()}


def macs(r):
    nombres = {i.indice: i.nombre for i in r.interfaces.values()}
    return sorted(((m.mac, nombres.get(m.interfaz, m.interfaz), m.vlan) for m in r.macs),
                  key=lambda m: (m[0], str(m[1]), m[2] or 0))


def vecinos(r):
    nombres = {i.indice: i.nombre for i in r.interfaces.values()}
    return [(nombres.get(v.interfaz), v.nombre, v.puerto, v.ip) for v in r.vecinos]


class Juniper(SimpleTestCase):
    """Un EX4300 en Virtual Chassis con ELS: sin ENTITY-MIB, con su sysDescr cambiada, los puertos de las VLANs en
    texto y la tabla de MACs por la base de datos de cada VLAN interna."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fuente = grabacion('juniper_ex')
        cls.r = lee(cls.fuente)

    def test_sistema(self):
        # el modelo, del miembro 0 (sysDescr es su nombre); el nº de serie y la versión, de las MIBs de Juniper
        self.assertEqual(sistema(self.r.sistema), ('Juniper', 'EX4300-48MP', 'EJ0123456789', '18.4R4'))
        # una sola consulta más, con lo de Juniper, sin recorrer sus tablas para el sistema
        self.assertEqual(len(self.fuente.gets), 2)
        self.assertEqual(F.textos_del_sistema(self.r.sistema), ['Junos 18.4R4'])
        self.assertEqual(self.r.avisos, [])

    def test_las_vlans_en_texto(self):
        # «3,490,491,662»: los puertos del bridge, no un mapa de bits
        self.assertEqual(modos(self.r), {
            'ge-1/0/0': ('acceso', 30, []), 'ge-1/0/1': ('acceso', 30, []), 'ge-1/0/2': ('acceso', 32, []),
            'ge-1/0/3': ('troncal', None, [30, 33]), 'ge-1/0/4': ('acceso', 1, []), 'xe-1/2/0': ('', None, []),
            'ae0': ('troncal', None, [1, 30, 32, 33])})

    def test_la_vlan_de_cada_mac(self):
        # 131072 es la base de datos de la VLAN interna 2, que es la 30 (JUNIPER-L2ALD-MIB)
        self.assertEqual(macs(self.r), [
            ('02:10:00:00:00:01', 'ge-1/0/0', 30), ('02:10:00:00:00:02', 'ge-1/0/1', 30),
            ('02:10:00:00:00:03', 'ge-1/0/2', 32), ('02:10:00:00:00:04', 'ge-1/0/3', 33),
            ('02:10:00:00:00:05', 'ge-1/0/3', 33), ('02:10:00:00:00:10', 'ae0', 30)])
        self.assertIn(L.JNX_VLAN_NUMERO, self.fuente.pedidos)

    def test_vecinos_y_arp(self):
        self.assertEqual(vecinos(self.r), [('xe-1/2/0', 'sw-core.ejemplo.test', '533', '192.0.2.1')])
        self.assertEqual([(a.ip, a.mac) for a in self.r.arp],
                         [('192.0.2.31', '02:10:00:00:00:01'), ('192.0.2.32', '02:10:00:00:00:02')])

    def test_con_la_base_de_datos_de_cada_vlan(self):
        # si el equipo da jnxL2aldVlanFdbId, esa
        datos = dict(self.fuente.datos)
        datos[(*map(int, L.JNX_VLAN_FDB.split('.')), 2)] = 7
        m = mac_indice('02:10:00:00:00:01')
        datos[(*map(int, f'{L.QFDB_PUERTO}.7.{m}'.split('.')),)] = 490
        fuente = FuenteFija({})
        fuente.datos = datos
        self.assertIn(('02:10:00:00:00:01', 'ge-1/0/0', 30), macs(lee(fuente)))

    def test_el_modelo_y_la_version_de_otros_junos(self):
        casos = [
            # (sysDescr, lo leído, modelo, versión)
            ('Juniper Networks, Inc. ex3400-48t Ethernet Switch, kernel JUNOS 15.1X53-D59.4, Build date: '
             '2018-09-14 21:00:55 UTC Copyright (c) 1996-2018 Juniper Networks, Inc.', {},
             'EX3400-48T', '15.1X53-D59.4'),
            ('Juniper Networks, Inc. JNP10003 [MX10003] internet router, kernel JUNOS 18.4R1.8, Build date: ...',
             {F.JNX_CAJA: b'Juniper JNP10003 [MX10003] Edge Router'}, 'MX10003', '18.4R1.8'),
            ('Juniper Networks, Inc. qfx5130-32cd , kernel JUNOS 22.2R3-S1.3-EVO, Copyright (c) 1996-2023',
             {F.JNX_CAJA: b'QFX5130-32CD'}, 'QFX5130-32CD', '22.2R3-S1.3-EVO'),
            # un SRX con la descripción cambiada: el modelo, de jnxBoxDescr; la versión, de hrSWInstalledName
            ('Juniper SRX240B cortafuegos sede', {F.JNX_CAJA: b'Juniper SRX240H Internet Router',
                                                 F.HR_SOFTWARE_2: b'JUNOS Software Release [12.1X46-D86]'},
             'SRX240H', '12.1X46-D86'),
            # lo de hrSWInstalledName que no es una versión no cuenta; jnxBoxDescr de un Virtual Chassis, tampoco
            ('sw-planta-5', {F.JNX_CAJA: b'Juniper Virtual Chassis Ethernet Switch',
                             F.HR_SOFTWARE_2: b'JUNOS daemons [20161230.114620_builder_junos_151_x53]'}, '', ''),
        ]
        for descripcion, leido, modelo, version in casos:
            with self.subTest(descripcion=descripcion):
                s = L.Sistema(objeto='1.3.6.1.4.1.2636.1.1.1.2.39', descripcion=descripcion)
                self.assertEqual(F._juniper(s, leido), {'modelo': modelo, 'version': version})

    def test_un_srx_lldp_en_la_unidad_y_macs_en_la_vlan(self):
        # sin ELS: el vecino sale en la unidad lógica (ge-0/0/0.0), que es del puerto ge-0/0/0; las MACs, en la
        # interfaz de la VLAN (vlan.2), que no es de ningún puerto: así se quedan (no en «vlan», que es de tipo 6)
        d = {L.SYS_OBJECT: '1.3.6.1.4.1.2636.1.1.1.2.39', L.SYS_DESCR: b'Juniper SRX240B cortafuegos sede'}
        for i, nombre, tipo in ((501, 'ge-0/0/0', 6), (502, 'ge-0/0/0.0', 53), (520, 'vlan', 6), (521, 'vlan.2', 135)):
            d.update({f'{L.IF_NAME}.{i}': nombre.encode(), f'{L.IF_TYPE}.{i}': tipo})
        m = mac_indice('02:50:00:00:00:01')
        d.update({f'{L.FDB_PUERTO}.{m}': 521, f'{L.FDB_ESTADO}.{m}': 3,
                  f'{L.LLDP_REMOTO}.5.0.502.1': b'sw-sede', f'{L.LLDP_REMOTO}.9.0.502.1': b'sw-sede',
                  f'{L.LLDP_REMOTO}.7.0.502.1': b'ge-0/0/47'})
        r = lee(FuenteFija(d))
        self.assertEqual(vecinos(r), [('ge-0/0/0', 'sw-sede', 'ge-0/0/47', '')])
        self.assertEqual(macs(r), [('02:50:00:00:00:01', 'vlan.2', None)])


class ArubaCX(SimpleTestCase):
    """Un AOS-CX: ENTITY-MIB sin la clase del chasis, las VLANs solo en IEEE8021-Q-BRIDGE-MIB y la tabla de MACs de
    BRIDGE-MIB con la longitud de la MAC delante."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fuente = grabacion('aruba_cx')
        cls.r = lee(cls.fuente)

    def test_sistema(self):
        # el nº de serie, de ENTITY-MIB en el índice 101001; el modelo y la versión, de sysDescr y de ENTITY-MIB
        self.assertEqual(sistema(self.r.sistema), ('Aruba', 'JL679A', 'SG00EJ0001', 'PL.10.10.0002'))
        self.assertEqual(len(self.fuente.gets), 2)
        self.assertEqual(F.textos_del_sistema(self.r.sistema), ['AOS-CX PL.10.10.0002', 'AOS-CX 10.10.0002'])

    def test_las_vlans_de_ieee8021(self):
        self.assertEqual(modos(self.r), {
            '1/1/1': ('acceso', 100, []), '1/1/2': ('acceso', 100, []), '1/1/3': ('acceso', 99, []),
            '1/1/4': ('', None, []), '1/1/5': ('troncal', None, [1, 99, 100]),
            '1/1/6': ('troncal', None, [1, 99, 100])})

    def test_las_macs_con_su_longitud_delante(self):
        # la del puerto 0 (sin puerto) no cuenta; BRIDGE-MIB no dice la VLAN
        self.assertEqual(macs(self.r), [('02:20:00:00:00:01', '1/1/1', None), ('02:20:00:00:00:02', '1/1/2', None),
                                        ('02:20:00:00:00:03', '1/1/3', None), ('02:20:00:00:00:09', '1/1/5', None)])

    def test_vecinos_y_arp(self):
        self.assertEqual(vecinos(self.r), [('1/1/5', 'ap-planta-1', '02:dd:00:00:00:01', '')])
        self.assertEqual([(a.ip, a.mac) for a in self.r.arp], [('192.0.2.99', '02:20:00:00:00:03')])

    def test_otras_descripciones(self):
        for descripcion, esperado in (
                ('HPE ANW JL658A 6300M 24SFP+ 4SFP56 Swch FL.10.16.1006', {'modelo': 'JL658A',
                                                                           'version': 'FL.10.16.1006'}),
                ('Aruba JL635A 8325 GL.10.04.2000', {'modelo': 'JL635A', 'version': 'GL.10.04.2000'}),
                ('PL.10.10.0002', {'version': 'PL.10.10.0002'}), ('sw-planta-1', {'version': ''})):
            with self.subTest(descripcion=descripcion):
                self.assertEqual(F._aruba_cx(L.Sistema(descripcion=descripcion), {}), esperado)


class ArubaOSSwitch(SimpleTestCase):
    """Un 2530 sin ENTITY-MIB, con un trunk (Trk1, de tipo 54) y la base de datos de MACs de cada VLAN."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fuente = grabacion('aruba_switch')
        cls.r = lee(cls.fuente)

    def test_sistema(self):
        self.assertEqual(sistema(self.r.sistema), ('HP', 'J9775A', 'CN00EJ0001', 'YA.16.11.0014'))
        self.assertEqual(self.fuente.gets[1], (F.HP_SERIE, F.HP_VERSION))
        self.assertEqual(F.textos_del_sistema(self.r.sistema),
                         ['ArubaOS-Switch YA.16.11.0014', 'ArubaOS-Switch 16.11.0014'])

    def test_el_trunk_es_un_puerto(self):
        self.assertEqual(modos(self.r), {
            '1': ('acceso', 20, []), '2': ('acceso', 20, []), '3': ('acceso', 30, []), '4': ('acceso', 1, []),
            '47': ('', None, []), '48': ('', None, []), 'Trk1': ('troncal', None, [1, 20, 30])})
        # las MACs que se ven por él van en él, con la VLAN de su base de datos
        self.assertEqual(macs(self.r), [
            ('02:30:00:00:00:01', '1', 20), ('02:30:00:00:00:02', '2', 20), ('02:30:00:00:00:03', '3', 30),
            ('02:30:00:00:00:10', 'Trk1', 20), ('02:30:00:00:00:11', 'Trk1', 1)])

    def test_vecinos(self):
        self.assertEqual(vecinos(self.r), [('47', 'sw-core', '41', ''), ('48', 'sw-core', '42', '')])

    def test_otras_descripciones(self):
        for descripcion, modelo, version in (
                ('HP J9146A E2910al-24G-PoE Switch, revision W.15.08.0012, ROM W.14.06 (Formerly ProCurve)',
                 'J9146A', 'W.15.08.0012'),
                ('HPE OfficeConnect Switch 1820 8G J9979A, PT.02.01, Linux 3.6.5', 'J9979A', 'PT.02.01'),
                ('HP Stack, revision KA.15.03.3004, ROM KA.15.05', '', 'KA.15.03.3004')):
            with self.subTest(descripcion=descripcion):
                self.assertEqual(F._procurve(L.Sistema(descripcion=descripcion), {}),
                                 {'modelo': modelo, 'version': version})
        # los 1820 (y los 1920S, los Instant On) no llevan ArubaOS-Switch, aunque su sysObjectID sea del mismo árbol
        otro = L.Sistema(objeto='1.3.6.1.4.1.11.2.3.7.11.167', version='PT.01.14',
                         descripcion='HP 1820-8G Switch J9979A, PT.01.14, Linux 3.6.5')
        self.assertEqual(F.textos_del_sistema(otro), [])


class Extreme(SimpleTestCase):
    def test_exos(self):
        # EXOS 15: sin ENTITY-MIB ni las VLANs en Q-BRIDGE-MIB (en EXTREME-VLAN-MIB, ranura a ranura)
        fuente = grabacion('extreme_exos')
        r = lee(fuente)
        # la versión es la que corre (sysDescr), no la de la imagen principal; el nº de serie, de extremeSystemID
        self.assertEqual(sistema(r.sistema), ('Extreme Networks', 'X460-48p', '1234X-00001', '15.6.1.4'))
        self.assertEqual(len(fuente.gets), 2)
        self.assertEqual(modos(r), {'1:1': ('acceso', 10, []), '1:2': ('acceso', 10, []),
                                    '1:3': ('troncal', None, [10, 20]), '1:4': ('acceso', 1, [])})
        # un apilado no dice su modelo
        self.assertEqual(F._exos(L.Sistema(descripcion='ExtremeXOS (Stack) version 16.2.5.4 16.2.5.4-patch1-31'), {}),
                         {'modelo': '', 'version': '16.2.5.4', 'num_serie': ''})
        # un modelo con paréntesis dentro (los Summit X480 y X650) y uno de los de antes, que no dicen el modelo
        for descripcion, modelo, version in (
                ('ExtremeXOS (X480-24x(10G4X)) version 15.3.5.2 v1535b2-patch1-13 by release-manager',
                 'X480-24x(10G4X)', '15.3.5.2'),
                ('ExtremeXOS (X650-24x(SSns)) version 15.3.5.2 v1535b2-patch1-14', 'X650-24x(SSns)', '15.3.5.2'),
                ('ExtremeXOS version 12.5.4.5 v1254b5 by release-manager', '', '12.5.4.5')):
            with self.subTest(descripcion=descripcion):
                leido = {F.EXTREME_ID: b'800000-00-01 1234X-00002'}
                self.assertEqual(F._exos(L.Sistema(descripcion=descripcion), leido),
                                 {'modelo': modelo, 'version': version, 'num_serie': '1234X-00002'})

    def test_su_sistema_no_va_por_la_version_exacta(self):
        # la versión exacta (y la de su rama, si no se reconoce) es solo de los Fortinet y Palo Alto: el sistema de un
        # switch casa con el catálogo como el de los demás (aplica.sistema_de, por sus textos)
        r = lee(grabacion('extreme_exos'))
        self.assertIsNone(F.version_exacta(r.sistema))
        self.assertFalse(F.version_sin_reconocer(r.sistema))
        junos = L.Sistema(objeto='1.3.6.1.4.1.2636.1.1.1.2.31', fabricante='Juniper Networks', version='21.4.1')
        self.assertIsNone(F.version_exacta(junos))
        self.assertIn('Junos 21.4.1', F.textos_del_sistema(junos))

    def test_voss(self):
        # VSP 8608: dot1dBasePortIfIndex da 0 en todos (los puertos van por su ifIndex) y sin ENTITY-MIB
        fuente = grabacion('extreme_voss')
        r = lee(fuente)
        self.assertEqual(sistema(r.sistema), ('Extreme Networks', 'VSP-8608', 'EJ00ND0001', '6.2.0.2'))
        self.assertEqual(modos(r), {'1/1': ('troncal', None, [10, 20]), '1/2': ('troncal', None, [10, 20]),
                                    '1/3': ('acceso', 10, []), '1/4': ('acceso', 20, [])})
        # la del MLT 1 (6144, que no es una interfaz), en el primero de sus puertos conectados (RC-MLT-MIB), y lo dice
        self.assertEqual(macs(r), [('02:40:00:00:00:01', '1/3', 10), ('02:40:00:00:00:02', '1/4', 20),
                                   ('02:40:00:00:00:03', '1/1', 10), ('02:40:00:00:00:04', '1/1', 10)])
        self.assertEqual(r.avisos, ['MLT 1 (ifIndex 6144) no es un puerto del switch: su MAC va en «1/1», el primero '
                                    'de sus puertos conectados (sus puertos: «1/1», «1/2»).'])
        self.assertEqual(vecinos(r), [('1/1', 'sw-core-a', '1/10', '')])
        self.assertEqual([(a.ip, a.mac) for a in r.arp], [('198.51.100.10', '02:40:00:00:00:01')])

    def voss(self, mlt_en_interfaces=False, mlts=True, puertos_mlt=(192, 196), conectados=None,
             objeto='1.3.6.1.4.1.2272.212', descripcion=b'VSP-8608 (6.2.0.2)', nombres=('1/1', '1/2', '1/3')):
        """Un VOSS de mentira: los puertos 1/1, 1/2 y 1/3 (ifIndex 192, 196 y 200; dot1dBasePortIfIndex, 0), una MAC
        en el 1/3 y dos en el MLT 1 (ifIndex 6144). Conectados, los ifIndex de `conectados` (sin él, ninguno: el
        switch no da ifOperStatus)."""
        d = {L.SYS_OBJECT: objeto, L.SYS_DESCR: descripcion}
        for i, nombre in zip((192, 196, 200), nombres):
            d.update({f'{L.IF_NAME}.{i}': nombre.encode(), f'{L.IF_TYPE}.{i}': 6, f'{L.PUERTO_A_IF}.{i}': 0})
            if conectados is not None:
                d[f'{L.IF_OPER}.{i}'] = 1 if i in conectados else 2
        if mlt_en_interfaces:
            d.update({f'{L.IF_NAME}.6144': b'MLT 1', f'{L.IF_TYPE}.6144': 161})
        for m, puerto in (('02:40:00:00:00:01', 200), ('02:40:00:00:00:04', 6144), ('02:40:00:00:00:05', 6144)):
            d.update({f'{L.QFDB_PUERTO}.10.{mac_indice(m)}': puerto, f'{L.QFDB_ESTADO}.10.{mac_indice(m)}': 3})
        if mlts:
            miembros = bytearray(88)
            for i in puertos_mlt:
                miembros[i // 8] |= 0x80 >> (i % 8)
            d.update({f'{L.RC_MLT_INDICE}.1': 6144, f'{L.RC_MLT_PUERTOS}.1': bytes(miembros),
                      f'{L.RC_MLT_INDICE}.2': 0, f'{L.RC_MLT_PUERTOS}.2': bytes(88)})
        return Contada(d)

    def test_voss_mlt(self):
        # el MLT no es una interfaz: sus MACs, en el primero de sus puertos (el de ifIndex más bajo), con un aviso;
        # aquí ninguno dice que esté conectado
        fuente = self.voss(puertos_mlt=(200, 196))
        r = lee(fuente)
        self.assertEqual(macs(r), [('02:40:00:00:00:01', '1/3', 10), ('02:40:00:00:00:04', '1/2', 10),
                                   ('02:40:00:00:00:05', '1/2', 10)])
        self.assertEqual(r.avisos, ['MLT 1 (ifIndex 6144) no es un puerto del switch: sus 2 MACs van en «1/2», el '
                                    'primero de sus puertos (ninguno conectado; sus puertos: «1/2», «1/3»).'])
        # el MLT es una interfaz (un agregado, como el Po1 de un Cisco o el ae0 de un Juniper): en él, sin leer la
        # tabla de los MLT
        fuente = self.voss(mlt_en_interfaces=True)
        r = lee(fuente)
        self.assertEqual(macs(r), [('02:40:00:00:00:01', '1/3', 10), ('02:40:00:00:00:04', 'MLT 1', 10),
                                   ('02:40:00:00:00:05', 'MLT 1', 10)])
        self.assertEqual(r.avisos, [])
        self.assertNotIn(L.RC_MLT_INDICE, fuente.pedidos)
        # sin sus puertos, sin puerto (y lo dice); sin la tabla de los MLT, como antes: sin puerto y sin aviso
        r = lee(self.voss(puertos_mlt=()))
        self.assertEqual(macs(r)[1:], [('02:40:00:00:00:04', None, 10), ('02:40:00:00:00:05', None, 10)])
        self.assertEqual(r.avisos, ['MLT 1 (ifIndex 6144): no es un puerto del switch y no dice sus puertos '
                                    '(rcMltPortMembers): sus 2 MACs van sin puerto.'])
        fuente = self.voss(mlts=False)
        r = lee(fuente)
        self.assertEqual(macs(r)[1:], [('02:40:00:00:00:04', None, 10), ('02:40:00:00:00:05', None, 10)])
        self.assertEqual(r.avisos, [])
        self.assertIn(L.RC_MLT_INDICE, fuente.pedidos)
        self.assertNotIn(L.RC_MLT_PUERTOS, fuente.pedidos)

    def test_voss_mlt_con_el_primer_puerto_caido(self):
        # rcMltPortMembers es lo configurado: con el 1/1 caído (para eso tiene el MLT varios), al 1/2, que sigue
        # conectado; los dos conectados, al 1/1
        r = lee(self.voss(conectados={196, 200}))
        self.assertEqual(macs(r)[1:], [('02:40:00:00:00:04', '1/2', 10), ('02:40:00:00:00:05', '1/2', 10)])
        self.assertEqual(r.avisos, ['MLT 1 (ifIndex 6144) no es un puerto del switch: sus 2 MACs van en «1/2», el '
                                    'primero de sus puertos conectados (sus puertos: «1/1», «1/2»).'])
        r = lee(self.voss(conectados={192, 196, 200}))
        self.assertEqual(macs(r)[1:], [('02:40:00:00:00:04', '1/1', 10), ('02:40:00:00:00:05', '1/1', 10)])

    def test_voss_mlt_nombres_con_comas(self):
        # los VSP 9000 llaman a sus puertos «Slot 6, Port 1»: cada nombre, entre comillas
        r = lee(self.voss(conectados={192, 196, 200}, nombres=('Slot 6, Port 1', 'Slot 6, Port 2', 'Slot 6, Port 3'),
                          objeto='1.3.6.1.4.1.2272.209', descripcion=b'VSP-9012 (4.1.6.0)'))
        self.assertEqual(r.avisos, ['MLT 1 (ifIndex 6144) no es un puerto del switch: sus 2 MACs van en «Slot 6, '
                                    'Port 1», el primero de sus puertos conectados (sus puertos: «Slot 6, Port 1», '
                                    '«Slot 6, Port 2»).'])

    def test_voss_mlt_de_un_fabric_engine_no_de_un_exos(self):
        # los VOSS de Extreme (Fabric Engine, 1916, que no son EXOS) dan los MLT igual; un EXOS no los tiene
        fuente = self.voss(objeto='1.3.6.1.4.1.1916.2.473', descripcion=b'7520-48Y-8C-FabricEngine (9.0.4.0)',
                           conectados={192, 196, 200})
        r = lee(fuente)
        self.assertEqual(macs(r)[1:], [('02:40:00:00:00:04', '1/1', 10), ('02:40:00:00:00:05', '1/1', 10)])
        self.assertEqual(len(r.avisos), 1)
        fuente = self.voss(objeto='1.3.6.1.4.1.1916.2.168',
                           descripcion=b'ExtremeXOS (X460-48p) version 15.6.1.4 v1561b4 by release-manager')
        r = lee(fuente)
        self.assertEqual(macs(r)[1:], [('02:40:00:00:00:04', None, 10), ('02:40:00:00:00:05', None, 10)])
        self.assertNotIn(L.RC_MLT_INDICE, fuente.pedidos)

    def test_voss_mlt_con_sus_puertos_que_no_son_un_mapa_de_bits(self):
        # rcMltPortMembers que no son bytes: sus puertos no se saben (sus MACs, sin puerto y lo dice), pero el resto de
        # la tabla de MACs se lee (bits() da ValueError con lo que no es un mapa de bits)
        fuente = self.voss(conectados={192, 196, 200})
        fuente.datos[tuple(map(int, f'{L.RC_MLT_PUERTOS}.1'.split('.')))] = 5
        r = lee(fuente)
        self.assertEqual(macs(r), [('02:40:00:00:00:01', '1/3', 10), ('02:40:00:00:00:04', None, 10),
                                   ('02:40:00:00:00:05', None, 10)])
        self.assertEqual(r.avisos, ['MLT 1 (ifIndex 6144): no es un puerto del switch y no dice sus puertos '
                                    '(rcMltPortMembers): sus 2 MACs van sin puerto.'])

    def test_voss_mlt_con_una_interfaz_que_no_se_sabe(self):
        # si dot1dBasePortIfIndex da para ese número algo que no es una interfaz (-1), su interfaz no se sabe: ni se
        # toma el número por ella ni se busca entre los MLT (sin puerto, como cualquier otro puerto así)
        fuente = self.voss(conectados={192, 196, 200})
        fuente.datos[tuple(map(int, f'{L.PUERTO_A_IF}.6144'.split('.')))] = -1
        r = lee(fuente)
        self.assertEqual(macs(r), [('02:40:00:00:00:01', '1/3', 10), ('02:40:00:00:00:04', None, 10),
                                   ('02:40:00:00:00:05', None, 10)])
        self.assertNotIn(L.RC_MLT_INDICE, fuente.pedidos)

    def test_el_aviso_del_mlt_en_la_linea_de_la_lectura_periodica(self):
        # el aviso no se queda en manage.py snmp: va también en la línea de cada equipo de lee_snmp (la lectura
        # periódica, docker compose logs lecturas), como los de la API
        r = lee(self.voss(conectados={192, 196, 200}))
        equipo = ronda.Equipo(SimpleNamespace(nombre='sw-core'), None, donde='192.0.2.20', de_red=True, lectura=r)
        self.assertIn(' 3 MACs, 0 vecinos, 0 entradas ARP y 0 programas leídos. MLT 1 (ifIndex 6144) no es un puerto '
                      'del switch: sus 2 MACs van en «1/1», el primero de sus puertos conectados', equipo.texto())

    def test_con_muchos_mlt_la_linea_cabe_en_el_syslog(self):
        """Un VOSS da un aviso por cada MLT con MACs en cada ronda: con unas decenas, la línea pasaba de los 8096
        bytes que el rsyslog del servidor manda al syslog interno y se cortaba a medio aviso, sin lo guardado. Lo
        guardado va antes que los avisos; los avisos, hasta TOPE_AVISOS bytes, los de los MLT al final, y de los que
        no caben, cuántos son."""
        r = lee(self.voss(conectados={192, 196, 200}))
        mlt = r.avisos[0]
        self.assertTrue(mlt.startswith(L.AVISO_MLT))
        otro = 'No se ha podido leer lldpRemTable (genErr): los vecinos de LLDP no salen.'
        r.avisos = [mlt.replace('MLT 1 (ifIndex 6144)', f'MLT {n} (ifIndex {6143 + n})') for n in range(1, 61)]
        r.avisos.append(otro)
        resumen = aplica.Resumen(de_red=True, puertos_nuevos=3)
        equipo = ronda.Equipo(SimpleNamespace(nombre='sw-core'), None, donde='192.0.2.20', de_red=True, lectura=r,
                              resumen=resumen)
        texto = equipo.texto()
        self.assertLess(len(texto.encode()), 4500)
        self.assertIn(f'0 programas leídos. {resumen.texto()} {otro} MLT 1 (ifIndex 6144) no es un puerto', texto)
        puestos = texto.count('no es un puerto del switch')
        self.assertTrue(10 < puestos < 60, puestos)
        self.assertTrue(texto.endswith(f' Y {60 - puestos} avisos más (todos, al final de manage.py snmp).'), texto)
        # con pocos, todos (como antes)
        r.avisos = r.avisos[:3]
        self.assertNotIn('avisos más', equipo.texto())
        self.assertEqual(equipo.texto().count('no es un puerto del switch'), 3)

    def test_la_linea_de_la_lectura_periodica_es_una_sola(self):
        # el aviso lleva el nombre del puerto que da el equipo (ifName): con un salto de línea o una secuencia de
        # escape, la línea de lee_snmp (docker compose logs lecturas, el syslog) salía partida y las de después las
        # escribía el equipo. La lectura guarda el nombre como lo lee (lectura.texto: sin el ESC, que no es de un
        # nombre, pero con los saltos de línea); el aviso lo lleva como se guarda (sin espacios de más)
        nombre = '1/1\nbastionado-salida: IN= OUT=eth0 SRC=192.0.2.10 DST=203.0.113.66 \x1b[2K\u2028x'
        r = lee(self.voss(conectados={192, 196, 200}, nombres=(nombre, '1/2', '1/3')))
        self.assertEqual(r.interfaces[192].nombre, nombre.replace('\x1b', ''))
        guardado = '1/1 bastionado-salida: IN= OUT=eth0 SRC=192.0.2.10 DST=203.0.113.66 [2K x'
        self.assertIn(f'«{guardado}»', r.avisos[0])
        equipo = ronda.Equipo(SimpleNamespace(nombre='sw-core'), None, donde='192.0.2.20', de_red=True, lectura=r)
        linea = equipo.texto()
        self.assertEqual(linea.splitlines(), [linea])
        self.assertNotIn('\x1b', linea)
        self.assertIn(f'en «{guardado}», el primero de sus puertos conectados', linea)
        # el error lleva lo que dijo la base (el de lo que no se ha podido guardar, con el nombre tal cual): sus
        # caracteres de control, escritos como en Python (ronda.Equipo.texto)
        equipo = ronda.Equipo(SimpleNamespace(nombre='sw-core'), None, donde='192.0.2.20',
                              error=f'Se ha leído, pero no se ha podido guardar lo leído ({nombre}\r\x00\x85\t).')
        self.assertEqual(equipo.texto(), r'sw-core (192.0.2.20): Se ha leído, pero no se ha podido guardar lo leído '
                         r'(1/1\nbastionado-salida: IN= OUT=eth0 SRC=192.0.2.10 DST=203.0.113.66 \x1b[2K\u2028x'
                         r'\r\x00\x85\t).')

    def test_el_aviso_del_mlt_con_saltos_de_linea_en_los_nombres_no_parte_la_linea(self):
        # el nombre de un puerto lo da el equipo: con saltos de línea (un equipo hostil o una respuesta de SNMP v2c
        # falsa), en el aviso va como se guarda (conexiones.snmp.nombre_de_puerto: sin espacios de más), y la línea
        # de lee_snmp sigue siendo una: no se le pueden colar líneas que parezcan de la orden o de otro equipo. El
        # aviso ya es una línea también en manage.py snmp, que lo escribe tal cual
        falsa = 'La pasada de snmp ha fallado (código 1)'
        r = lee(self.voss(conectados={192, 196, 200}, nombres=(f'1/1\n{falsa}\nX', '1/2\r\u2028Y\t', '1/3')))
        self.assertEqual(r.avisos, [f'MLT 1 (ifIndex 6144) no es un puerto del switch: sus 2 MACs van en «1/1 {falsa} '
                                    f'X», el primero de sus puertos conectados (sus puertos: «1/1 {falsa} X», «1/2 '
                                    f'Y»).'])
        # en la línea de lee_snmp va tal cual: no le queda nada que escribir como en Python (ronda.Equipo.texto)
        equipo = ronda.Equipo(SimpleNamespace(nombre='sw-core'), None, donde='192.0.2.20', de_red=True, lectura=r)
        linea = equipo.texto()
        self.assertEqual(linea.splitlines(), [linea])
        self.assertTrue(linea.endswith(f' {r.avisos[0]}'), linea)
        self.assertNotIn('\\', linea)

    def test_el_aviso_del_mlt_con_un_nombre_que_no_cabe(self):
        # un nombre de más de lo que cabe en el inventario va en el aviso cortado, como se guarda
        # (lectura.como_se_guarda, lo mismo que conexiones.snmp.nombre_de_puerto): con el nombre entero no se
        # encontraba en Puertos para marcarlo como enlace. Y la línea de lee_snmp no crece con él (va dos veces)
        largo = 'Slot 6, Port 1 ' + 'x' * 20000 + ' fin'
        guardado = 'Slot 6, Port 1 ' + 'x' * 85
        self.assertEqual(len(guardado), L.LARGO_PUERTO)
        r = lee(self.voss(conectados={192, 196, 200}, nombres=(largo, '1/2', '1/3')))
        self.assertEqual(r.avisos, [f'MLT 1 (ifIndex 6144) no es un puerto del switch: sus 2 MACs van en '
                                    f'«{guardado}», el primero de sus puertos conectados (sus puertos: «{guardado}», '
                                    f'«1/2»).'])

    def test_la_tabla_de_los_mlt_solo_si_hace_falta(self):
        # un VOSS con todas las MACs en sus puertos no la lee; otro fabricante, nunca (aunque una MAC no tenga puerto)
        fdb = tuple(map(int, L.QFDB_PUERTO.split('.')))
        fuente = grabacion('extreme_voss')
        fuente.datos = {k: v for k, v in fuente.datos.items() if k[:len(fdb)] != fdb or v != 6144}
        lee(fuente)
        self.assertNotIn(L.RC_MLT_INDICE, fuente.pedidos)
        fuente = self.voss()
        fuente.datos[tuple(map(int, L.SYS_OBJECT.split('.')))] = '1.3.6.1.4.1.9.1.1208'
        r = lee(fuente)
        self.assertNotIn(L.RC_MLT_INDICE, fuente.pedidos)
        self.assertIn(('02:40:00:00:00:04', None, 10), macs(r))

    def test_un_error_de_snmp_en_la_tabla_de_los_mlt_no_es_de_todo_el_equipo(self):
        # rcMltTable solo afina la tabla de MACs: si el equipo da un error de SNMP (un genErr, un OID que no avanza) en
        # cualquiera de sus dos columnas, las MACs de los MLT van sin puerto, como sin la tabla, con un aviso; el resto
        # del equipo se lee (Lector._opcional)
        aviso = f'No se ha podido leer rcMltTable ({GEN_ERR}): las MACs de los MLT van sin puerto.'
        for oid in (L.RC_MLT_INDICE, L.RC_MLT_PUERTOS):
            with self.subTest(oid=oid):
                fuente = falla_en(self.voss(conectados={192, 196, 200}), oid)
                r = lee(fuente)
                self.assertEqual(macs(r), [('02:40:00:00:00:01', '1/3', 10), ('02:40:00:00:00:04', None, 10),
                                           ('02:40:00:00:00:05', None, 10)])
                self.assertEqual(r.avisos, [aviso])
                self.assertIn(oid, fuente.pedidos)
                # la grabación del VSP 8608: lo demás, como sin el error
                bien, mal = lee(grabacion('extreme_voss')), lee(falla_en(grabacion('extreme_voss'), oid))
                self.assertEqual(macs(mal), [('02:40:00:00:00:01', '1/3', 10), ('02:40:00:00:00:02', '1/4', 20),
                                             ('02:40:00:00:00:03', '1/1', 10), ('02:40:00:00:00:04', None, 10)])
                self.assertEqual(mal.avisos, [aviso])
                for parte in ('sistema', 'interfaces', 'vecinos', 'arp', 'direcciones'):
                    self.assertEqual(getattr(mal, parte), getattr(bien, parte), parte)

    def test_boss(self):
        # un ERS 4950 sin ENTITY-MIB: el modelo y la versión, de sysDescr; los troncales, de RAPID-CITY (Q-BRIDGE-MIB
        # solo da la VLAN de cada puerto)
        d = {L.SYS_OBJECT: '1.3.6.1.4.1.45.3.82.4',
             L.SYS_DESCR: b'Ethernet Routing Switch 4950GTS-PWR+     HW:02       FW:7.5.0.2   SW:v7.6.1.033 BN:33 '
                          b'(c) Extreme Networks'}
        for i in (1, 2, 3):
            d.update({f'{L.IF_NAME}.{i}': f'1/{i}'.encode(), f'{L.IF_TYPE}.{i}': 6, f'{L.PUERTO_A_IF}.{i}': i,
                      f'{L.Q_PVID}.{i}': {1: 20, 2: 1, 3: 1}[i]})
        # el bit n es el ifIndex n (el primero, el 0); el puerto 2 etiqueta todas menos la suya (4)
        d.update({f'{L.RC_VLAN_PUERTOS}.1': bytes([0b00110000]), f'{L.RC_VLAN_PUERTOS}.20': bytes([0b01100000]),
                  f'{L.RC_PUERTO_ETIQUETA}.1': 2, f'{L.RC_PUERTO_ETIQUETA}.2': 4, f'{L.RC_PUERTO_ETIQUETA}.3': 2})
        fuente = Contada(d)
        r = lee(fuente)
        self.assertEqual(sistema(r.sistema), ('Extreme Networks', '4950GTS-PWR+', '', 'v7.6.1.033'))
        self.assertEqual(len(fuente.gets), 1)       # de BOSS no se pide nada: todo sale de sysDescr
        self.assertEqual(modos(r), {'1/1': ('acceso', 20, []), '1/2': ('troncal', None, [1, 20]),
                                    '1/3': ('acceso', 1, [])})

    def test_enterasys(self):
        for descripcion, modelo, version in (
                (b'Enterasys Networks, Inc. G3G124-24P Rev 06.03.08.0012', 'G3G124-24P', '06.03.08.0012'),
                (b'Extreme Networks, Inc. B5G124-48P2 Rev 06.81.05.0003', 'B5G124-48P2', '06.81.05.0003')):
            with self.subTest(descripcion=descripcion):
                fuente = Contada({L.SYS_OBJECT: '1.3.6.1.4.1.5624.2.1.124', L.SYS_DESCR: descripcion})
                s = asyncio.run(L.Lector(fuente).sistema())
                self.assertEqual(sistema(s), ('Extreme Networks', modelo, '', version))
                self.assertEqual(len(fuente.gets), 1)

    def test_las_familias_de_extreme(self):
        self.assertEqual(F.familia_de('1.3.6.1.4.1.1916.2.156', 'ExtremeXOS (X460-48p) version 15.6.1.4').nombre,
                         'EXOS')
        for objeto, descripcion in (('1.3.6.1.4.1.1916.2.473', '7520-48Y-8C-FabricEngine (9.0.4.0)'),
                                    ('1.3.6.1.4.1.2272.212', 'VSP-8608 (6.2.0.2)')):
            with self.subTest(objeto=objeto):
                self.assertEqual(F.familia_de(objeto, descripcion).nombre, 'VOSS')


class Generales(SimpleTestCase):
    def test_un_error_de_snmp_en_la_pila_no_es_de_todo_el_equipo(self):
        # el EX4300 y el AOS-CX tienen la ARP en la interfaz de una VLAN (irb.30, vlan99): se mira ifStackTable, que
        # solo afina la ARP; con un error de SNMP en ella, el equipo se lee igual que sin él, con un aviso
        # (Lector._opcional)
        for nombre in ('juniper_ex', 'aruba_cx'):
            with self.subTest(grabacion=nombre):
                fuente = falla_en(grabacion(nombre), L.IF_STACK)
                bien, mal = lee(grabacion(nombre)), lee(fuente)
                self.assertIn(L.IF_STACK, fuente.pedidos)
                self.assertEqual(mal.avisos, bien.avisos + [f'No se ha podido leer ifStackTable ({GEN_ERR}): las '
                                                            'entradas ARP de las VLANs van sin el puerto de debajo.'])
                self.assertTrue(mal.arp)
                for parte in ('sistema', 'interfaces', 'macs', 'vecinos', 'arp', 'direcciones'):
                    self.assertEqual(getattr(mal, parte), getattr(bien, parte), parte)

    def test_los_agregados(self):
        for tipo, nombre, es in ((53, 'Po1', True), (53, 'Port-channel12', True), (54, 'Trk1', True),
                                 (161, 'ae0', True), (53, 'Vlan10', False), (53, 'Tunnel1', False),
                                 (54, 'DEFAULT_VLAN', False)):
            with self.subTest(nombre=nombre):
                self.assertEqual(L.Interfaz(1, nombre=nombre, tipo=tipo).es_puerto, es)

    def test_una_lista_en_texto_solo_si_lo_parece(self):
        # de un Juniper, también sin comas; de otro, solo si alguna lleva coma (un mapa de bits de un byte puede ser
        # una cifra: b'1' son los puertos 3, 4 y 8)
        self.assertTrue(L._en_texto({1: b'3', 2: b''}, juniper=True))
        self.assertFalse(L._en_texto({1: b'1'}))
        self.assertTrue(L._en_texto({1: b'3,4', 2: b'1'}))
        self.assertFalse(L._en_texto({1: b'3,4', 2: mapa(1)}))
        self.assertEqual(L._puertos_de(b'1', False), [3, 4, 8])
        self.assertEqual(L._puertos_de(b'3,662', True), [3, 662])

    def test_el_puerto_del_bridge_que_no_esta_en_su_tabla(self):
        lector = L.Lector(FuenteFija({}))
        lector._interfaces = {7: L.Interfaz(7), 8193: L.Interfaz(8193)}
        # el de la tabla; si no está o es 0, el número si es una interfaz; sin tabla, el número tal cual
        self.assertEqual([lector.interfaz_del_puerto(p, {1: 7, 2: 0}) for p in (1, 2, 8193, 9)], [7, None, 8193, None])
        self.assertEqual(lector.interfaz_del_puerto(9, {}), 9)
        # pero no si cae entre los puertos de la tabla y esa interfaz ya es la de otro: es un puerto que falta en ella
        # (un Dell SONiC: el puerto 52 en la interfaz 53, sin el 53); fuera de ellos, sí (un RouterOS, que da el
        # ifIndex, más bajo que sus puertos; un AOS6, más alto)
        lector._interfaces = {i: L.Interfaz(i) for i in (1, 2, 52, 53, 54, 57, 1033)}
        puertos = {0: 1, 1: 2, 51: 52, 52: 53, 56: 57, 33: 1033}
        self.assertEqual([lector.interfaz_del_puerto(p, puertos) for p in (52, 53, 54, 55)], [53, None, 54, None])
        self.assertEqual(lector.interfaz_del_puerto(1033, puertos), 1033)
        puertos = {21: 52, 22: 53, 23: 2}
        self.assertEqual([lector.interfaz_del_puerto(p, puertos) for p in (2, 53, 21)], [2, 53, 52])

    def test_las_macs_de_un_puerto_que_falta_en_la_tabla_del_bridge(self):
        # Dell SONiC: los puertos del bridge van uno por debajo de su ifIndex y faltan el 53 al 55; las MACs del 53 no
        # van al puerto de la interfaz 53, que es la del 52: sin puerto
        d = {L.SYS_OBJECT: '1.3.6.1.4.1.674.11000.5000.100.2.1', L.SYS_NAME: b'sw-sonic'}
        for i, nombre in ((52, 'Eth1/52'), (53, 'Eth1/53'), (57, 'Eth1/54')):
            d |= {f'{L.IF_NAME}.{i}': nombre.encode(), f'{L.IF_TYPE}.{i}': 6}
        d |= {f'{L.PUERTO_A_IF}.51': 52, f'{L.PUERTO_A_IF}.52': 53, f'{L.PUERTO_A_IF}.56': 57}
        for m, puerto in (('02:bb:00:00:00:01', 52), ('02:bb:00:00:00:02', 53), ('02:bb:00:00:00:03', 56)):
            d |= {f'{L.QFDB_PUERTO}.1.{mac_indice(m)}': puerto, f'{L.QFDB_ESTADO}.1.{mac_indice(m)}': 3}
        r = lee(FuenteFija(d))
        self.assertEqual(macs(r), [('02:bb:00:00:00:01', 'Eth1/53', 1), ('02:bb:00:00:00:02', None, 1),
                                   ('02:bb:00:00:00:03', 'Eth1/54', 1)])

    def test_un_cisco_sin_las_tablas_de_cada_vlan(self):
        # las de cada VLAN vacías, sin error (un usuario v3 sin los contextos vlan-N): la de por defecto, con un aviso
        m = mac_indice('02:bb:00:00:00:01')
        d = {L.SYS_OBJECT: '1.3.6.1.4.1.9.1.1208', f'{L.CISCO_VLANS}.1.1': 1, f'{L.CISCO_VLANS}.1.10': 1,
             f'{L.IF_NAME}.10101': b'Gi1/0/1', f'{L.IF_TYPE}.10101': 6, f'{L.PUERTO_A_IF}.1': 10101,
             f'{L.FDB_PUERTO}.{m}': 1, f'{L.FDB_ESTADO}.{m}': 3}
        r = lee(FuenteFija(d, vlans={1: {}, 10: {}}))
        self.assertEqual(macs(r), [('02:bb:00:00:00:01', 'Gi1/0/1', None)])
        self.assertEqual(len(r.avisos), 1)
        self.assertIn('contextos vlan-N', r.avisos[0])
        # y sin nada en ninguna, nada y sin aviso
        del d[f'{L.FDB_PUERTO}.{m}']
        r = lee(FuenteFija(d, vlans={1: {}, 10: {}}))
        self.assertEqual((r.macs, r.avisos), ([], []))


class SuSistemaConElCatalogo(TestCase):
    """El sistema operativo de un switch casa con el catálogo por sus textos («Junos 18.4R4»: aplica.sistema_de), como
    antes de las altas: si no casa con ninguno, la máquina se queda con el suyo y no se da de alta ninguno (ni su rama,
    «Junos 18.4», que es solo de los Fortinet y Palo Alto: fabricantes.CON_VERSION_EXACTA)."""

    @classmethod
    def setUpTestData(cls):
        cls.switch = CategoriaMaquina.objects.get(nombre='Switch')

    def lee_en(self, maquina, grabado):
        resumen = aplica_lectura(Maquina.objects.get(pk=maquina.pk), L.Lectura(sistema=lee(grabacion(grabado)).sistema),
                                 timezone.now())
        return Maquina.objects.get(pk=maquina.pk).sistema_operativo, resumen

    def test_el_escrito_a_mano_de_otra_forma_se_queda(self):
        for grabado, a_mano in (('juniper_ex', 'Junos OS 18.4R4'), ('extreme_exos', 'ExtremeXOS 15.6.1.4'),
                                ('extreme_voss', 'VSP Operating System 6.2.0.2')):
            with self.subTest(grabado=grabado):
                suyo = SistemaOperativo.objects.create(nombre=a_mano, familia='firmware')
                maquina = Maquina.objects.create(nombre=f'sw-{grabado}', categoria=self.switch,
                                                 sistema_operativo=suyo)
                antes = set(SistemaOperativo.objects.values_list('pk', flat=True))
                sistema, resumen = self.lee_en(maquina, grabado)
                self.assertEqual(sistema, suyo)
                self.assertEqual(set(SistemaOperativo.objects.values_list('pk', flat=True)), antes)
                self.assertNotIn('sistema operativo', resumen.altas)

    def test_sin_sistema_se_queda_sin_el(self):
        maquina = Maquina.objects.create(nombre='sw-core', categoria=self.switch)
        sistema, resumen = self.lee_en(maquina, 'juniper_ex')
        self.assertIsNone(sistema)
        self.assertFalse(SistemaOperativo.objects.filter(nombre__istartswith='Junos').exists())
        self.assertNotIn('sistema operativo', resumen.altas)

    def test_con_sus_textos_casa(self):
        # el que lleva lo leído en sus «Textos que lo identifican», aunque se llame de otra forma
        suyo = SistemaOperativo.objects.create(nombre='Junos OS 18.4R4', familia='firmware', textos='Junos 18.4R4')
        maquina = Maquina.objects.create(nombre='sw-core', categoria=self.switch)
        self.assertEqual(self.lee_en(maquina, 'juniper_ex')[0], suyo)


class SuModeloConElCatalogo(TestCase):
    """Un ArubaOS-Switch dice «HP» (el número de empresa 11), que en un catálogo con «HP Inc.» (PCs, impresoras) es ese,
    y no «Hewlett Packard Enterprise», que no puede llevar «HP» en sus textos (ya identifica a «HP Inc.»). Su part
    number leído (J9775A) es el del único modelo del catálogo que lo lleva, de cualquier fabricante (aplica.modelo_de):
    no se da de alta «HP Inc. J9775A» ni cambia el modelo de la máquina."""

    @classmethod
    def setUpTestData(cls):
        cls.switch = CategoriaMaquina.objects.get(nombre='Switch')
        cls.hp_inc = Fabricante.objects.create(nombre='HP Inc.')
        Modelo.objects.create(fabricante=cls.hp_inc, nombre='LaserJet Pro M404dn', part_number='W1A53A')
        cls.hpe = Fabricante.objects.create(nombre='Hewlett Packard Enterprise', textos='HPE, Aruba')
        cls.aruba_2530 = Modelo.objects.create(fabricante=cls.hpe, nombre='Aruba 2530-48G', part_number='J9775A')
        cls.sw = Maquina.objects.create(nombre='sw-planta2', categoria=cls.switch, modelo=cls.aruba_2530)

    @staticmethod
    def leido():
        return lee(grabacion('aruba_switch')).sistema

    def lee_en(self, maquina):
        resumen = aplica_lectura(Maquina.objects.get(pk=maquina.pk), L.Lectura(sistema=self.leido()), timezone.now())
        return Maquina.objects.get(pk=maquina.pk).modelo, resumen

    @staticmethod
    def cuantos():
        return Fabricante.objects.count(), Modelo.objects.count()

    def test_el_part_number_es_del_modelo_de_otro_fabricante(self):
        self.assertEqual(self.leido().fabricante, 'HP')
        self.assertEqual(simula_sistema(Maquina.objects.get(pk=self.sw.pk), self.leido(), de_red=True),
                         'Si se guardara, cambiaría en la máquina: nº de serie (vacío → «CN00EJ0001»).')
        modelo, resumen = self.lee_en(self.sw)
        self.assertEqual((modelo, self.cuantos(), resumen.altas), (self.aruba_2530, (2, 2), ''))
        self.assertNotIn('modelo', resumen.datos)
        # una sin modelo va con ese
        otra = Maquina.objects.create(nombre='sw-planta3', categoria=self.switch)
        self.assertEqual(self.lee_en(otra)[0], self.aruba_2530)
        self.assertEqual(self.cuantos(), (2, 2))

    def test_sin_hp_en_el_catalogo_tampoco_se_da_de_alta_el_fabricante(self):
        Modelo.objects.filter(fabricante=self.hp_inc).delete()
        self.hp_inc.delete()
        Fabricante.objects.filter(pk=self.hpe.pk).update(textos='')
        modelo, resumen = self.lee_en(self.sw)
        self.assertEqual((modelo, self.cuantos(), resumen.altas), (self.aruba_2530, (1, 1), ''))

    def test_si_lo_llevan_varios_no_se_sabe_cual(self):
        """Con ese nombre o part number en modelos de varios fabricantes, no se sabe cuál es: la máquina se queda con el
        suyo, no se da de alta otro y la orden lo dice."""
        aruba = Fabricante.objects.create(nombre='Aruba Networks')
        Modelo.objects.create(fabricante=aruba, nombre='J9775A')
        a_mano = Modelo.objects.create(fabricante=self.hpe, nombre='Switch de planta')
        Maquina.objects.filter(pk=self.sw.pk).update(modelo=a_mano)
        modelo, resumen = self.lee_en(self.sw)
        self.assertEqual((modelo, self.cuantos()), (a_mano, (3, 4)))
        self.assertIn('No se da de alta el modelo «J9775A» ni cambia el de la máquina: es el nombre o el part number '
                      'de «Hewlett Packard Enterprise Aruba 2530-48G» y «Aruba Networks J9775A», de fabricantes '
                      'distintos; déjalo solo en el que es.', resumen.texto())
        # con el del fabricante leído, ese
        suyo = Modelo.objects.create(fabricante=self.hp_inc, nombre='Conmutador', part_number='J9775A')
        self.assertEqual(self.lee_en(self.sw)[0], suyo)
