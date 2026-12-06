"""
Lo propio de algunos fabricantes en la lectura del sistema (fabricantes.py): los Fortinet (FortiGate y FortiWeb) que no
dan ENTITY-MIB, o la dan sin la clase del chasis, y los Palo Alto. Con tablas de mentira (cliente.FuenteFija): los
números de serie, los nombres y las IPs son inventados; los sysObjectID y las OIDs, los de las MIBs de cada fabricante.
"""
import asyncio

from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from maquinas.models import CategoriaMaquina, Fabricante, Maquina, Modelo, SistemaOperativo
from nucleo.historial import eventos, modelo_eventos

from . import fabricantes as F
from . import lectura as L
from .aplica import aplica_lectura
from .cliente import ErrorSNMP, FuenteFija
from .tests import switch_qbridge

FORTIGATE_200F = '1.3.6.1.4.1.12356.101.1.2011'           # fgt200F en FORTINET-FORTIGATE-MIB
FORTIGATE_60F = '1.3.6.1.4.1.12356.101.1.644'             # fgt60F
FORTIGATE_SIN_REGISTRO = '1.3.6.1.4.1.12356.101.1.99999'  # uno que la tabla no tiene
FORTIWEB_400E = '1.3.6.1.4.1.12356.107.1.4005'            # fwb400E en FORTINET-FORTIWEB-MIB
PALO_ALTO = '1.3.6.1.4.1.25461.2.3.38'
SERIE = b'FG200FTK00000001'
VERSION = b'v7.2.5,build1517,230606 (GA.F)'


class Contada(FuenteFija):
    """La fuente fija, apuntando cada GET (las OIDs pedidas); `fallan`: las OIDs con las que el GET da error."""

    def __init__(self, datos, fallan=()):
        super().__init__(datos)
        self.gets, self.fallan = [], set(fallan)

    async def get(self, *oids):
        self.gets.append(oids)
        if self.fallan & set(oids):
            raise ErrorSNMP('no responde: ¿la IP, el puerto, la comunidad o un firewall?')
        return await super().get(*oids)


def equipo(objeto, descripcion=b'', propio=None, entity=None, **mas):
    """Un equipo con su grupo system, dos puertos, lo propio de su fabricante (propio: {oid: valor}) y, si se da, el
    chasis de ENTITY-MIB (entity: {columna: valor}, en el índice 1, con su clase 3 si no se dice otra cosa)."""
    d = {L.SYS_NAME: b'fw-sede', L.SYS_DESCR: descripcion, L.SYS_OBJECT: objeto, L.SYS_UPTIME: 360000}
    for i, nombre in ((1, b'port1'), (2, b'port2')):
        d.update({f'{L.IF_NAME}.{i}': nombre, f'{L.IF_TYPE}.{i}': 6, f'{L.IF_ADMIN}.{i}': 1, f'{L.IF_OPER}.{i}': 1,
                  f'{L.IF_HIGH_SPEED}.{i}': 1000})
    if entity is not None:
        d.update({f'{columna}.1': valor for columna, valor in {L.ENT_CLASS: 3, **entity}.items() if valor is not None})
    d.update(propio or {})
    d.update(mas)
    return Contada(d)


def fortigate(objeto=FORTIGATE_200F, serie=SERIE, **mas):
    return equipo(objeto, propio={F.FN_SERIE: serie, F.FG_VERSION: VERSION, F.FG_MEMORIA: 8000000}, **mas)


def fortiweb(objeto=FORTIWEB_400E, version=b'FortiWeb-400E 7.0.2,build0067,221110 (GA)'):
    return equipo(objeto, propio={F.FN_SERIE: b'FV400E3Z00000001', F.FWB_VERSION: version, F.FWB_MEMORIA: 8192})


def sistema(fuente):
    lector = L.Lector(fuente)
    s = asyncio.run(lector.sistema())
    return s, lector.avisos


def datos(s):
    return s.fabricante, s.modelo, s.num_serie, s.version, s.memoria_kb


class Fortinet(SimpleTestCase):
    def test_un_fortigate_sin_entity_mib(self):
        fuente = fortigate()
        s, avisos = sistema(fuente)
        self.assertEqual(datos(s), ('Fortinet', 'FortiGate 200F', 'FG200FTK00000001', '7.2.5 build1517', 8000000))
        self.assertEqual(avisos, [])
        # una sola consulta más (después del grupo system), con lo que faltaba; ningún recorrido de las tablas de
        # Fortinet
        self.assertEqual(len(fuente.gets), 2)
        self.assertEqual(fuente.gets[1], (F.FN_SERIE, F.FG_VERSION, F.FG_MEMORIA))
        self.assertFalse([p for p in fuente.pedidos if p.startswith('1.3.6.1.4.1.12356')])

    def test_entity_mib_sin_la_clase_del_chasis(self):
        # como muchos FortiGate: el modelo y el nº de serie en el índice 1, pero sin entPhysicalClass
        fuente = fortigate(FORTIGATE_60F, serie=b'FGT60FTK00000001',
                           entity={L.ENT_CLASS: None, L.ENT_MODELO: b'FGT_60F', L.ENT_SERIE: b'FGT60FTK00000001'})
        s, _ = sistema(fuente)
        self.assertEqual(datos(s), ('Fortinet', 'FortiGate 60F', 'FGT60FTK00000001', '7.2.5 build1517', 8000000))

    def test_lo_de_entity_mib_gana(self):
        entity = {L.ENT_MODELO: b'FGT_200F', L.ENT_SERIE: b'FG200FTK00000002', L.ENT_FABRICANTE: b'Fortinet',
                  L.ENT_SOFTWARE: b'FortiGate-200F v7.2.4,build1396,230131 (GA.F)'}
        fuente = fortigate(entity=entity)
        s, _ = sistema(fuente)
        # lo de ENTITY-MIB, tal cual; de Fortinet, solo la memoria (lo único que faltaba)
        self.assertEqual(datos(s), ('Fortinet', 'FGT_200F', 'FG200FTK00000002',
                                    'FortiGate-200F v7.2.4,build1396,230131 (GA.F)', 8000000))
        self.assertEqual(fuente.gets[1:], [(F.FG_MEMORIA,)])
        # con la memoria de HOST-RESOURCES-MIB tampoco esa: ninguna consulta más
        fuente = fortigate(entity=entity, **{L.HR_MEMORIA: 4096000})
        s, _ = sistema(fuente)
        self.assertEqual((s.modelo, s.memoria_kb), ('FGT_200F', 4096000))
        self.assertEqual(len(fuente.gets), 1)

    def test_en_modo_transparente_igual(self):
        # sin IPs ni tabla ARP (un FortiGate entre dos segmentos): el sistema sale igual
        s, _ = sistema(fortigate(descripcion=b'Cortafuegos transparente de la sede'))
        self.assertEqual((s.modelo, s.num_serie, s.version), ('FortiGate 200F', 'FG200FTK00000001', '7.2.5 build1517'))

    def test_un_fortiweb(self):
        fuente = fortiweb()
        s, _ = sistema(fuente)
        self.assertEqual(datos(s), ('Fortinet', 'FortiWeb 400E', 'FV400E3Z00000001', '7.0.2 build0067', 8192 * 1024))
        self.assertEqual(fuente.gets[1:], [(F.FN_SERIE, F.FWB_VERSION, F.FWB_MEMORIA)])
        # uno que la tabla no tiene: el modelo con el que empieza su versión
        s, _ = sistema(fortiweb('1.3.6.1.4.1.12356.107.1.99999', b'FortiWeb-1000F 7.4.1,build0123,231020 (GA)'))
        self.assertEqual((s.modelo, s.version), ('FortiWeb 1000F', '7.4.1 build0123'))

    def test_el_modelo_si_la_tabla_no_lo_tiene(self):
        # la descripción, si es solo un modelo
        s, _ = sistema(fortigate(FORTIGATE_SIN_REGISTRO, descripcion=b'FortiGate-200B'))
        self.assertEqual(s.modelo, 'FortiGate 200B')
        # si no, el principio del nº de serie
        for serie, modelo in ((b'FG1K5D3I00000001', 'FortiGate 1500D'), (b'FGT5HD3900000001', 'FortiGate 500D'),
                              (b'FG200FTK00000001', 'FortiGate 200F'), (b'XYZ-00000001', '')):
            with self.subTest(serie=serie):
                s, _ = sistema(fortigate(FORTIGATE_SIN_REGISTRO, serie=serie, descripcion=b'Cortafuegos de la sede'))
                self.assertEqual(s.modelo, modelo)

    def test_una_descripcion_que_no_es_un_modelo(self):
        # su nombre o un nº de serie (aunque empiecen como un Fortinet) no son su modelo: el de su nº de serie. Con el
        # sysObjectID de los FortiGate de hace años (.15), que no dice el modelo
        for descripcion in (b'FGT-Madrid-01', b'FG01', b'FWB-DMZ-1', b'FGT-100F-SEDE', b'FortiGate-VMware',
                            b'FG100FTK19000001', b'FGT60D4614037969', SERIE):
            with self.subTest(descripcion=descripcion):
                s, _ = sistema(fortigate('1.3.6.1.4.1.12356.15', serie=b'FG100FTK19000001', descripcion=descripcion))
                self.assertEqual(s.modelo, 'FortiGate 100F')
        # y la que sí lo es, aunque el nº de serie diga otra cosa
        for descripcion, modelo in ((b'FORTIGATE 200B', 'FortiGate 200B'), (b'FortiGate-50G-5G', 'FortiGate 50G-5G'),
                                    (b'FGR_60F_3G4G', 'FortiGate Rugged 60F-3G4G'),
                                    (b'FGT_60E_POE', 'FortiGate 60E-POE'), (b'FortiGate-1500DT', 'FortiGate 1500DT'),
                                    (b'FG-5001E1', 'FortiGate 5001E1'), (b'FortiGate-VM64-KVM', 'FortiGate VM64-KVM')):
            with self.subTest(descripcion=descripcion):
                s, _ = sistema(fortigate('1.3.6.1.4.1.12356.15', serie=b'FG100FTK19000001', descripcion=descripcion))
                self.assertEqual(s.modelo, modelo)

    def test_si_falla_la_consulta_la_lectura_sigue(self):
        fuente = fortigate()
        fuente.fallan = {F.FN_SERIE}
        s, avisos = sistema(fuente)
        # el nombre y lo que no necesita la consulta (el modelo de su sysObjectID), con un aviso
        self.assertEqual((s.nombre, s.modelo, s.num_serie, s.version), ('fw-sede', 'FortiGate 200F', '', ''))
        self.assertEqual(len(avisos), 1)
        self.assertIn('No se han podido leer los datos propios de FortiGate', avisos[0])
        # y la lectura entera también (con el aviso)
        lectura = asyncio.run(L.lee(fuente, macs=False, vecinos=False, arp=False))
        self.assertEqual((lectura.sistema.modelo, len(lectura.puertos())), ('FortiGate 200F', 2))
        self.assertEqual(len(lectura.avisos), 1)

    def test_si_no_tiene_esas_oids_no_cambia_nada(self):
        s, avisos = sistema(equipo(FORTIGATE_SIN_REGISTRO))
        self.assertEqual((datos(s), avisos), (('Fortinet', '', '', '', 0), []))


class OtrosFabricantes(SimpleTestCase):
    def test_si_no_le_falta_nada_o_no_es_de_una_familia_no_pregunta_nada_mas(self):
        # un ArubaOS-Switch que lo da todo por ENTITY-MIB (la memoria no la piden los switches)
        fuente = Contada({})
        fuente.datos = switch_qbridge().datos
        s, _ = sistema(fuente)
        self.assertEqual(datos(s), ('HP', 'EJ-2400', 'SN-EJ-0001', '16.10', 0))
        self.assertEqual(len(fuente.gets), 1)
        # uno de un fabricante sin familia
        fuente = equipo('1.3.6.1.4.1.8072.3.2.10')
        s, _ = sistema(fuente)
        self.assertEqual(datos(s), ('Net-SNMP', '', '', '', 0))
        self.assertEqual(len(fuente.gets), 1)

    def test_un_palo_alto(self):
        propio = {F.PAN_SERIE: b'012345678901', F.PAN_VERSION: b'10.2.4-h4', F.PAN_MODELO: b'PA-3220'}
        # con ENTITY-MIB (como los da): nada más
        fuente = equipo(PALO_ALTO, propio=propio, entity={L.ENT_MODELO: b'PA-3220', L.ENT_SERIE: b'012345678901',
                                                          L.ENT_SOFTWARE: b'10.2.4-h4'})
        s, _ = sistema(fuente)
        self.assertEqual(datos(s), ('Palo Alto Networks', 'PA-3220', '012345678901', '10.2.4-h4', 0))
        self.assertEqual(len(fuente.gets), 1)
        # sin ella, de PAN-COMMON-MIB, la versión tal cual
        fuente = equipo(PALO_ALTO, propio=propio)
        s, _ = sistema(fuente)
        self.assertEqual(datos(s), ('Palo Alto Networks', 'PA-3220', '012345678901', '10.2.4-h4', 0))
        self.assertEqual(fuente.gets[1:], [(F.PAN_SERIE, F.PAN_VERSION, F.PAN_MODELO)])


class Textos(SimpleTestCase):
    def test_la_version_limpia(self):
        for leida, limpia in (('v7.2.5,build1517,230606 (GA.F)', '7.2.5 build1517'),
                              ('FortiGate-60F v7.4.13,build2933,260929 (GA.M)', '7.4.13 build2933'),
                              ('FortiWeb-Azure 5.91,build1618,180425', '5.91 build1618'),
                              ('v6.4.12, build 2060', '6.4.12 build2060'),
                              (b'v7.0.6,build0366,220606 (GA.F)\x00', '7.0.6 build0366'),
                              ('Versión desconocida', 'Versión desconocida'), (None, '')):
            with self.subTest(leida=leida):
                self.assertEqual(F.limpia_version(leida), limpia)
        # la de otro fabricante, tal cual
        self.assertEqual(F.limpia_version('10.2.4-h4', F.familia_de(PALO_ALTO)), '10.2.4-h4')

    def test_las_familias(self):
        for objeto, nombre in ((FORTIGATE_200F, 'FortiGate'), ('.1.3.6.1.4.1.12356.101.1.644', 'FortiGate'),
                               ('1.3.6.1.4.1.12356.15', 'FortiGate'), (FORTIWEB_400E, 'FortiWeb'),
                               ('1.3.6.1.4.1.12356.106.1.1', 'Fortinet'), (PALO_ALTO, 'Palo Alto')):
            with self.subTest(objeto=objeto):
                self.assertEqual(F.familia_de(objeto).nombre, nombre)
        for objeto in ('1.3.6.1.4.1.123560.1', '1.3.6.1.4.1.12356150.1', '1.3.6.1.4.1.9.1.1', '', None):
            with self.subTest(objeto=objeto):
                self.assertIsNone(F.familia_de(objeto))

    def test_la_tabla_de_modelos(self):
        self.assertGreater(len(F.MODELOS_FORTIGATE), 200)
        for numero, modelo in ((2011, 'FortiGate 200F'), (644, 'FortiGate 60F'), (451, 'FortiGate 50G-5G'),
                               (648, 'FortiGate Rugged 60F-3G4G'), (626, 'FortiWiFi 60D'),
                               (15004, 'FortiFirewall 1801F'), (80005, 'FortiGate VM01')):
            with self.subTest(numero=numero):
                self.assertEqual(F.MODELOS_FORTIGATE[numero], modelo)
        self.assertEqual((F.MODELOS_FORTIWEB[4005], F.MODELOS_FORTIWEB[50001]), ('FortiWeb 400E', 'FortiWeb VM'))

    def test_el_modelo_de_la_serie(self):
        for serie, modelo in (('FG200FTK00000001', 'FortiGate 200F'), ('FGT60FTK00000001', 'FortiGate 60F'),
                              ('FG100E4Q00000001', 'FortiGate 100E'), ('FGT5HD3900000001', 'FortiGate 500D'),
                              ('FG5H1E5800000001', 'FortiGate 501E'), ('FG1K5D3I00000001', 'FortiGate 1500D'),
                              ('FWF60F0000000001', 'FortiWiFi 60F'), ('FR60F00000000001', 'FortiGate Rugged 60F'),
                              ('FV400E3Z00000001', 'FortiWeb 400E'), ('FGVM02TM00000001', 'FortiGate VM'),
                              ('FGVMEV0000000001', 'FortiGate VM'), ('FVVM000000000001', 'FortiWeb VM'),
                              ('S248EPTF00000001', ''), ('FG', ''), ('', '')):
            with self.subTest(serie=serie):
                self.assertEqual(F.modelo_de_la_serie(serie), modelo)

    def test_los_nombres_de_un_modelo(self):
        for texto, modelo in (('FortiGate-200F', 'FortiGate 200F'), ('FORTIGATE 200B', 'FortiGate 200B'),
                              ('FGT_50G_5G', 'FortiGate 50G-5G'), ('FGR_60F_3G4G', 'FortiGate Rugged 60F-3G4G'),
                              ('FortiGateRugged-60F-3G4G', 'FortiGate Rugged 60F-3G4G'), ('FWF_60D', 'FortiWiFi 60D'),
                              ('FG-200F', 'FortiGate 200F'), ('FGT_VM64', 'FortiGate VM64'),
                              ('FortiGate firewall', ''), ('Cortafuegos de la sede', ''), ('FortiGate', '')):
            with self.subTest(texto=texto):
                self.assertEqual(F.modelo_fortinet(texto), modelo)
        s = L.Sistema(objeto=FORTIGATE_60F, modelo='FGT_60F')
        self.assertEqual(F.otros_nombres(s), ['FortiGate 60F', 'FG-60F', 'FGT-60F'])
        self.assertEqual(F.otros_nombres(L.Sistema(objeto=PALO_ALTO, modelo='PA-3220')), [])
        self.assertEqual(F.textos_del_sistema(L.Sistema(objeto=FORTIGATE_60F, version=VERSION.decode())),
                         ['FortiOS 7.2.5 build1517'])
        # la de ENTITY-MIB, que se enseña tal cual, también limpia para el catálogo
        entity = L.Sistema(objeto=FORTIGATE_60F, version='FortiGate-60F v7.4.13,build2933,260929 (GA.M)')
        self.assertEqual(F.textos_del_sistema(entity), ['FortiOS 7.4.13 build2933'])
        self.assertEqual(F.textos_del_sistema(L.Sistema(objeto=FORTIGATE_60F)), [])

    def test_sin_sysobjectid_por_su_fabricante(self):
        """Lo leído por la API de un cortafuegos (escaner/api_panos.py) no trae sysObjectID: para los catálogos, la
        familia del fabricante entero que dice."""
        api = L.Sistema(fabricante='Palo Alto Networks', modelo='PA-3220', version='10.2.4-h4',
                        descripcion='PAN-OS 10.2.4-h4')
        self.assertEqual(F.familia_del_sistema(api).nombre, 'Palo Alto')
        self.assertEqual(F.textos_del_sistema(api), ['PAN-OS 10.2.4-h4'])
        self.assertEqual(F.otros_nombres(api), [])
        fortinet = L.Sistema(fabricante=' fortinet ', modelo='FGT_60F', version='v7.2.5,build1517,230606 (GA.F)')
        self.assertEqual(F.otros_nombres(fortinet), ['FortiGate 60F', 'FG-60F', 'FGT-60F'])
        # FortiOS o FortiWeb: sin su línea no se sabe su sistema
        self.assertEqual(F.textos_del_sistema(fortinet), [])
        # con un sysObjectID, solo el suyo (aunque diga otro fabricante); de otro fabricante, ninguna
        self.assertIsNone(F.familia_del_sistema(L.Sistema(objeto='1.3.6.1.4.1.8072.3.2.10', fabricante='Fortinet')))
        self.assertEqual(F.familia_del_sistema(L.Sistema(objeto=FORTIGATE_60F, fabricante='Otro')).nombre, 'FortiGate')
        self.assertIsNone(F.familia_del_sistema(L.Sistema(fabricante='Nimbo Networks')))
        self.assertIsNone(F.familia_del_sistema(L.Sistema()))


class AlInventario(TestCase):
    """aplica_sistema con un FortiGate: el modelo del catálogo por cualquiera de sus nombres, el nº de serie y el
    sistema operativo por su versión, con las reglas de siempre (fabricantes, modelos y sistemas inventados)."""

    @classmethod
    def setUpTestData(cls):
        cls.fortinet = Fabricante.objects.create(nombre='Fortinet', textos='Fortinet Inc.')
        cls.fg200 = Modelo.objects.create(fabricante=cls.fortinet, nombre='FortiGate 200F', part_number='FG-200F')
        cls.fg60 = Modelo.objects.create(fabricante=cls.fortinet, nombre='Cortafuegos pequeño', part_number='FG-60F')
        # la rama y la versión exacta, escrita a mano con su «v»: la máquina va con la de su versión
        cls.rama = SistemaOperativo.objects.create(nombre='FortiOS 7.2', familia='firmware', fabricante=cls.fortinet)
        cls.fortios = SistemaOperativo.objects.create(nombre='FortiOS v7.2.5', familia='firmware',
                                                      fabricante=cls.fortinet)
        cls.fw = Maquina.objects.create(nombre='fw-sede', categoria=CategoriaMaquina.objects.get(nombre='Firewall'),
                                        memoria_mb=4096)

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def aplica(self, fuente):
        maquina = Maquina.objects.get(pk=self.fw.pk)
        return aplica_lectura(maquina, L.Lectura(sistema=sistema(fuente)[0]), self.ahora)

    def test_un_fortigate_sin_entity_mib(self):
        resumen = self.aplica(fortigate())
        fw = Maquina.objects.get(pk=self.fw.pk)
        self.assertEqual((fw.modelo, fw.num_serie, fw.sistema_operativo),
                         (self.fg200, 'FG200FTK00000001', self.fortios))
        # un equipo de red: su memoria no se toca (como con hrMemorySize)
        self.assertEqual(fw.memoria_mb, 4096)
        self.assertEqual((resumen.datos, resumen.altas), (['sistema operativo', 'modelo', 'nº de serie'], ''))
        evento = modelo_eventos(Maquina).objects.filter(pgh_obj_id=self.fw.pk).order_by('pgh_id').last()
        self.assertEqual((evento.pgh_context.metadata['usuario'], evento.pgh_context.metadata['motivo']),
                         ('SNMP', 'Leído por SNMP en «fw-sede»'))
        # otra lectura igual no deja nada
        self.assertEqual(self.aplica(fortigate()).datos, [])

    def test_el_modelo_de_entity_mib_por_su_part_number(self):
        # «FGT_60F» de ENTITY-MIB casa con el part number «FG-60F» del catálogo
        fuente = fortigate(FORTIGATE_60F, serie=b'FGT60FTK00000001',
                           entity={L.ENT_MODELO: b'FGT_60F', L.ENT_SERIE: b'FGT60FTK00000001'})
        self.aplica(fuente)
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).modelo, self.fg60)

    def test_lo_que_no_esta_en_el_catalogo_no_cambia_lo_que_hay(self):
        Maquina.objects.filter(pk=self.fw.pk).update(modelo=self.fg60)
        resumen = self.aplica(fortigate(FORTIGATE_SIN_REGISTRO, serie=b'XYZ-00000001'))
        fw = Maquina.objects.get(pk=self.fw.pk)
        # sin modelo leído, se queda el que había; el nº de serie, el leído
        self.assertEqual((fw.modelo, fw.num_serie), (self.fg60, 'XYZ-00000001'))
        self.assertNotIn('modelo', resumen.datos)


class FormaDeLoNuevo(SimpleTestCase):
    """Con qué nombre se da de alta en los catálogos lo leído que no casa con ninguno (fabricantes.sistema_nuevo,
    modelo_nuevo y fabricante_nuevo), y lo que no se da de alta por no tener la forma de lo que es."""

    def test_el_sistema_por_su_rama(self):
        casos = [
            (L.Sistema(objeto=FORTIGATE_200F, version='v7.4.11,build2878,250101 (GA.M)'), ('FortiOS 7.4', '7.4')),
            (L.Sistema(objeto=FORTIGATE_200F, version='7.2.5 build1517'), ('FortiOS 7.2', '7.2')),
            (L.Sistema(objeto=FORTIWEB_400E, version='FortiWeb-400E 7.0.2,build0067,221110 (GA)'),
             ('FortiWeb 7.0', '7.0')),
            (L.Sistema(objeto=PALO_ALTO, version='10.2.4'), ('PAN-OS 10.2', '10.2')),
            # lo leído por la API (sin sysObjectID), por su fabricante
            (L.Sistema(fabricante='Palo Alto Networks', version='11.1.3-h1'), ('PAN-OS 11.1', '11.1')),
            # sin la mayor y la menor, de otro fabricante o de un Fortinet sin su línea (FortiOS o FortiWeb): ninguno
            (L.Sistema(objeto=FORTIGATE_200F, version='7'), None),
            (L.Sistema(objeto=FORTIGATE_200F, version=''), None),
            (L.Sistema(objeto=FORTIGATE_200F, version='desconocida'), None),
            (L.Sistema(objeto='1.3.6.1.4.1.9.1.1208', fabricante='Cisco', version='15.2(7)E8',
                       descripcion='Cisco IOS Software, C2960X Software, Version 15.2(7)E8'), None),
            (L.Sistema(fabricante='Fortinet', version='7.4.11'), None),
            # una versión de relleno no es una rama
            (L.Sistema(objeto=FORTIGATE_200F, version='0.0.0'), None),
            (L.Sistema(objeto=FORTIGATE_200F, version='v0.0'), None),
            (L.Sistema(objeto=PALO_ALTO, version='255.255.255'), None),
            (L.Sistema(objeto=PALO_ALTO, version='10.100.1'), None),
            (L.Sistema(objeto=PALO_ALTO, version='99.0.1'), ('PAN-OS 99.0', '99.0')),
            # los switches (Junos, EXOS, VOSS, BOSS, AOS-CX, ArubaOS-Switch) casan por sus textos: ni su rama ni nada
            (L.Sistema(objeto='1.3.6.1.4.1.2636.1.1.1.2.31', fabricante='Juniper', version='18.4R4'), None),
            (L.Sistema(objeto='1.3.6.1.4.1.1916.2.156', version='15.6.1.4',
                       descripcion='ExtremeXOS (X460-48p) version 15.6.1.4'), None),
            (L.Sistema(objeto='1.3.6.1.4.1.2272.212', version='6.2.0.2', descripcion='VSP-8608 (6.2.0.2)'), None),
            (L.Sistema(objeto='1.3.6.1.4.1.45.3.82.4', version='v7.6.1.033'), None),
            (L.Sistema(objeto='1.3.6.1.4.1.47196.4.1.1.1.1', version='PL.10.10.0002'), None),
            (L.Sistema(objeto='1.3.6.1.4.1.11.2.3.7.11.181', version='YA.16.11.0014'), None),
            # un 1820 (del árbol de ArubaOS-Switch, pero sin él) con una versión que sí empieza por dos números
            (L.Sistema(objeto='1.3.6.1.4.1.11.2.3.7.11.167', version='1.0.5.0'), None),
        ]
        for leido, nuevo in casos:
            with self.subTest(objeto=leido.objeto, version=leido.version):
                self.assertEqual(F.sistema_nuevo(leido), nuevo)

    def test_el_modelo(self):
        cisco, fortiswitch = '1.3.6.1.4.1.9.1.1208', '1.3.6.1.4.1.12356.106.1.4480'
        casos = [
            # un Fortinet, como los escribe Fortinet, si su código es el de un modelo
            (FORTIGATE_200F, 'FGT_200F', 'FortiGate 200F'), (FORTIGATE_200F, 'FG-200F', 'FortiGate 200F'),
            (FORTIGATE_200F, 'fortigate-60epoe', 'FortiGate 60EPOE'), (FORTIGATE_200F, 'FGT_VM64', 'FortiGate VM64'),
            (FORTIGATE_200F, 'FortiGate-Madrid01', ''), (FORTIGATE_200F, 'FGT-Sede-2', ''),
            # de otra línea de Fortinet, con la forma de una referencia
            (fortiswitch, 'FortiSwitch-448E', 'FortiSwitch-448E'),
            # un Palo Alto
            (PALO_ALTO, 'pa-3220', 'PA-3220'), (PALO_ALTO, 'PA-VM', 'PA-VM'), (PALO_ALTO, 'M-200', 'M-200'),
            # los demás: una referencia de una o dos palabras con letras y cifras
            (cisco, 'WS-C2960X-48FPD-L', 'WS-C2960X-48FPD-L'), (cisco, 'PowerEdge R740', 'PowerEdge R740'),
            (cisco, 'Cisco Catalyst 2960-X 48-port PoE Switch', ''), (cisco, 'Unknown', ''),
            (cisco, 'To be filled by O.E.M.', ''), (cisco, 'N/A', ''), (cisco, '', ''), (cisco, '1234', ''),
            (cisco, 'Chassis 1', ''), (cisco, 'Stack', ''), (cisco, 'Linux 5.10', ''), (cisco, 'sw-core', ''),
            (cisco, 'SW-CORE', ''), (cisco, 'FOC1234X0AB', ''), (cisco, 'XX', ''),
            # una pieza con su número pegado (el nombre de un miembro de una pila), una revisión o una arquitectura
            (cisco, 'Chassis1', ''), (cisco, 'Slot1', ''), (cisco, 'Stack1', ''), (cisco, 'Switch1', ''),
            (cisco, 'Fabric 1', ''), (cisco, 'Member 2', ''), (cisco, 'V01', ''), (cisco, 'Ver 2', ''),
            (cisco, 'HW3', ''), (cisco, 'X86-64', ''), (cisco, 'x86_64', ''), (cisco, 'amd64', ''),
            # y lo que sí es un modelo
            (cisco, 'R740', 'R740'), (cisco, 'C9300-48P', 'C9300-48P'), (cisco, 'EX4300-48P', 'EX4300-48P'),
        ]
        for objeto, modelo, nuevo in casos:
            with self.subTest(modelo=modelo):
                leido = L.Sistema(nombre='sw-core.example.org', objeto=objeto, modelo=modelo, num_serie='FOC1234X0AB')
                self.assertEqual(F.modelo_nuevo(leido), nuevo)
        # lo leído por la API de un Palo Alto, sin sysObjectID
        self.assertEqual(F.modelo_nuevo(L.Sistema(fabricante='Palo Alto Networks', modelo='PA-440')), 'PA-440')

    def test_el_fabricante(self):
        # el de su familia, diga lo que diga el equipo
        self.assertEqual(F.fabricante_nuevo(L.Sistema(objeto=FORTIGATE_200F, fabricante='Fortinet Inc.')), 'Fortinet')
        self.assertEqual(F.fabricante_nuevo(L.Sistema(fabricante='Palo Alto Networks')), 'Palo Alto Networks')
        for fabricante, nuevo in (('Nimbo Redes, S.L.', 'Nimbo Redes, S.L.'), ('  Cirro   Sistemas ', 'Cirro Sistemas'),
                                  ('F5', 'F5'), ('Unknown', ''), ('', ''), ('0', ''), ('1234', ''), ('-', ''),
                                  ('Net-SNMP', ''), ('192.0.2.1', ''), ('sw-core', ''), ('Not specified', ''),
                                  ('Inc.', ''), ('S.L.', ''), ('GmbH', '')):
            with self.subTest(fabricante=fabricante):
                leido = L.Sistema(nombre='sw-core', objeto='1.3.6.1.4.1.99999.1', fabricante=fabricante)
                self.assertEqual(F.fabricante_nuevo(leido), nuevo)


    def test_la_rama_de_un_nombre_del_catalogo(self):
        """El sistema operativo del catálogo de la misma rama, escrito de otra forma (rama_del_nombre): para no dar de
        alta otro igual."""
        casos = [('FortiOS 7.2', 'FortiOS', '7.2'), ('FortiOS v7.2', 'FortiOS', '7.2'),
                 ('Fortinet FortiOS 7.2', 'FortiOS', '7.2'), ('FortiOS 7.2.x', 'FortiOS', '7.2'),
                 ('Forti OS 7.2', 'FortiOS', '7.2'), ('FortiOS7.2', 'FortiOS', '7.2'), ('fortios 7.02', 'FortiOS', '7.2'),
                 ('PanOS 10.2', 'PAN-OS', '10.2'), ('PANOS 10.2', 'PAN-OS', '10.2'), ('PAN OS 10.2', 'PAN-OS', '10.2'),
                 ('PAN-OS 10.2.x', 'PAN-OS', '10.2'), ('Palo Alto PAN-OS 10.2', 'PAN-OS', '10.2'),
                 ('FortiWeb 7.0', 'FortiWeb', '7.0'),
                 # con su etiqueta, o por la línea o el fabricante (solo el sistema principal de Fortinet)
                 ('FortiOS 7.0 LTS', 'FortiOS', '7.0'), ('FortiOS 7.4 (rama)', 'FortiOS', '7.4'),
                 ('FortiOS 7.4 Mature', 'FortiOS', '7.4'), ('FortiOS 7.4.x LTS', 'FortiOS', '7.4'),
                 ('FortiGate 7.4', 'FortiOS', '7.4'), ('Fortinet 7.4', 'FortiOS', '7.4'),
                 ('Palo Alto Networks 10.2', 'PAN-OS', '10.2'), ('Fortinet 7.4', 'FortiWeb', None),
                 # una versión exacta, sin la menor, de otro sistema o con algo más: no es la rama
                 ('FortiOS 7.2.5', 'FortiOS', None), ('FortiOS 7', 'FortiOS', None), ('FortiWeb 7.2', 'FortiOS', None),
                 ('FortiOS 7.2 antiguo', 'FortiOS', None), ('MyFortiOS 7.2', 'FortiOS', None),
                 ('Windows 10.2', 'PAN-OS', None), ('FortiOS 7.4 LTS antiguo', 'FortiOS', None)]
        for texto, suyo, rama in casos:
            with self.subTest(texto=texto):
                self.assertEqual(F.rama_del_nombre(texto, suyo), rama)

    def test_la_version_exacta(self):
        """Con qué nombre va la máquina a su sistema operativo (fabricantes.version_exacta): su versión entera, sin el
        build; la de PAN-OS, con su hotfix (es otra versión). Sin la de mantenimiento, None (vale la rama)."""
        casos = [
            (L.Sistema(objeto=FORTIGATE_200F, version='v7.4.11,build2878,250101 (GA.M)'),
             ('FortiOS 7.4.11', '7.4.11', '7.4')),
            (L.Sistema(objeto=FORTIGATE_200F, version='7.2.5 build1517'), ('FortiOS 7.2.5', '7.2.5', '7.2')),
            (L.Sistema(objeto=FORTIGATE_60F, version='FortiGate-60F v7.4.13,build2933,260929 (GA.M)'),
             ('FortiOS 7.4.13', '7.4.13', '7.4')),
            (L.Sistema(objeto=FORTIWEB_400E, version='FortiWeb-400E 7.0.2,build0067,221110 (GA)'),
             ('FortiWeb 7.0.2', '7.0.2', '7.0')),
            (L.Sistema(objeto=PALO_ALTO, version='10.2.4'), ('PAN-OS 10.2.4', '10.2.4', '10.2')),
            (L.Sistema(objeto=PALO_ALTO, version='10.2.4-h3'), ('PAN-OS 10.2.4-h3', '10.2.4-h3', '10.2')),
            (L.Sistema(objeto=PALO_ALTO, version='10.2.04-H3'), ('PAN-OS 10.2.4-h3', '10.2.4-h3', '10.2')),
            # lo leído por la API (sin sysObjectID), por su fabricante
            (L.Sistema(fabricante='Palo Alto Networks', version='11.1.3'), ('PAN-OS 11.1.3', '11.1.3', '11.1')),
            # sin la de mantenimiento, con algo más, de relleno, de otro fabricante o sin su línea: ninguna
            (L.Sistema(objeto=FORTIGATE_200F, version='v7.4,build2878,250101 (GA.M)'), None),
            (L.Sistema(objeto=FORTIGATE_200F, version='7.4.11.2'), None),
            (L.Sistema(objeto=FORTIGATE_200F, version='0.0.0'), None),
            (L.Sistema(objeto=PALO_ALTO, version='255.255.255'), None),
            (L.Sistema(objeto=FORTIGATE_200F, version=''), None),
            (L.Sistema(objeto='1.3.6.1.4.1.9.1.1208', fabricante='Cisco', version='15.2.7'), None),
            (L.Sistema(fabricante='Fortinet', version='7.4.11'), None),
            # con algo pegado que no se reconoce: ninguna, tampoco la de sin el hotfix
            (L.Sistema(objeto=PALO_ALTO, version='10.2.4-h3.xfr'), None),
            (L.Sistema(objeto=PALO_ALTO, version='10.2.4-h3.1'), None),
            (L.Sistema(objeto=PALO_ALTO, version='10.2.9-h1.sa'), None),
            (L.Sistema(objeto=PALO_ALTO, version='11.1.0-b1'), None),
        ]
        for leido, exacta in casos:
            with self.subTest(objeto=leido.objeto, version=leido.version):
                self.assertEqual(F.version_exacta(leido), exacta)

    def test_la_version_sin_reconocer(self):
        """Una versión entera con algo pegado que no se reconoce: se sabe su rama, no su versión (la máquina va con su
        rama, nunca con la de sin el hotfix)."""
        for version, sin_reconocer in (('10.2.4-h3.1', True), ('11.1.0-b1', True), ('7.4.11.2', True),
                                       ('10.2.4-h3', False), ('10.2.4', False), ('10.2', False), ('', False),
                                       ('0.0.0-x', False)):
            with self.subTest(version=version):
                self.assertEqual(F.version_sin_reconocer(L.Sistema(objeto=PALO_ALTO, version=version)),
                                 sin_reconocer)
        self.assertFalse(F.version_sin_reconocer(L.Sistema(objeto='1.3.6.1.4.1.9.1.1208', version='15.2.7-x')))

    def test_lleva_la_version(self):
        """Un nombre del catálogo con la versión, diga lo que diga alrededor, con sus números enteros."""
        casos = [('Cortafuegos 7.4.11 (sede)', '7.4.11', True), ('FortiOS 7.4.11 build2878', '7.4.11', True),
                 ('v7.4.11', '7.4.11', True), ('PAN-OS 10.2.4 Hotfix 3', '10.2.4-h3', True),
                 ('PAN-OS 10.2.4-h3', '10.2.4-h3', True),
                 ('FortiOS 7.4.1', '7.4.12', False), ('FortiOS 7.4.12', '7.4.1', False),
                 ('FortiOS 17.4.11', '7.4.11', False), ('PAN-OS 10.2.4-h3', '10.2.4', False),
                 ('PAN-OS 10.2.4', '10.2.4-h3', False), ('PAN-OS 10.2.4-h31', '10.2.4-h3', False),
                 ('Firmware 7.4.11.2', '7.4.11', False), ('FortiOS 7.4', '7.4.11', False), ('', '7.4.11', False)]
        for texto, version, lleva in casos:
            with self.subTest(texto=texto, version=version):
                self.assertEqual(F.lleva_la_version(texto, version), lleva)

    def test_la_version_de_un_nombre_del_catalogo(self):
        """El sistema operativo del catálogo de la misma versión, escrito de otra forma (version_del_nombre): para
        enlazar la máquina con él y no dar de alta otro igual. Las versiones, enteras: «7.4.1» nunca es la 7.4.12, ni
        «10.2.4» la 10.2.4-h3."""
        casos = [('FortiOS 7.4.11', 'FortiOS', '7.4.11'), ('FortiOS v7.4.11', 'FortiOS', '7.4.11'),
                 ('FortiOS 7.4.11 build2878', 'FortiOS', '7.4.11'), ('Fortinet FortiOS 7.4.11', 'FortiOS', '7.4.11'),
                 ('Forti OS 7.4.11 (build 2878)', 'FortiOS', '7.4.11'), ('fortios 7.04.011', 'FortiOS', '7.4.11'),
                 ('FortiOS 7.4.1', 'FortiOS', '7.4.1'), ('FortiOS 7.4.12', 'FortiOS', '7.4.12'),
                 ('PANOS 10.2.4', 'PAN-OS', '10.2.4'), ('PAN-OS 10.2.4-h3', 'PAN-OS', '10.2.4-h3'),
                 ('PAN-OS 10.2.4 H3', 'PAN-OS', '10.2.4-h3'), ('Palo Alto PAN-OS 10.2.4h3', 'PAN-OS', '10.2.4-h3'),
                 ('FortiWeb 7.0.2', 'FortiWeb', '7.0.2'),
                 # con su build o su etiqueta, como las escribe quien las da de alta a mano
                 ('FortiOS 7.4.11 GA', 'FortiOS', '7.4.11'), ('FortiOS 7.4.11 (GA)', 'FortiOS', '7.4.11'),
                 ('FortiOS v7.4.11 build2878 (GA.M)', 'FortiOS', '7.4.11'),
                 ('FortiOS v7.4.11,build2878,250101 (GA.M)', 'FortiOS', '7.4.11'),
                 ('FortiOS 7.4.11 b2878', 'FortiOS', '7.4.11'), ('FortiOS 7.4.11 Mature', 'FortiOS', '7.4.11'),
                 ('PAN-OS 10.2.4 Hotfix 3', 'PAN-OS', '10.2.4-h3'),
                 ('PAN-OS 10.2.4-h3 (hotfix)', 'PAN-OS', '10.2.4-h3'),
                 # por la línea o por el fabricante solo, como casaban antes («fabricante versión»)
                 ('FortiGate 7.4.11', 'FortiOS', '7.4.11'), ('FortiGate v7.4.11', 'FortiOS', '7.4.11'),
                 ('Fortinet 7.4.11', 'FortiOS', '7.4.11'), ('Palo Alto Networks 10.2.4-h3', 'PAN-OS', '10.2.4-h3'),
                 ('Palo Alto 10.2.4', 'PAN-OS', '10.2.4'),
                 # la rama, de otro sistema o con algo más: no es una versión exacta
                 ('FortiOS 7.4', 'FortiOS', None), ('FortiOS 7.4.x', 'FortiOS', None),
                 ('FortiOS 7.4.11 antiguo', 'FortiOS', None), ('MyFortiOS 7.4.11', 'FortiOS', None),
                 ('FortiWeb 7.4.11', 'FortiOS', None), ('FortiOS 7.4.11.2', 'FortiOS', None),
                 ('Fortinet 7.4.11', 'FortiWeb', None), ('Fortinet FortiWeb 7.4.11', 'FortiOS', None),
                 ('PAN-OS 10.2.4 (hotfix)', 'PAN-OS', None), ('Palo Alto Networks 10.2.4-h3', 'FortiOS', None)]
        for texto, suyo, version in casos:
            with self.subTest(texto=texto):
                self.assertEqual(F.version_del_nombre(texto, suyo), version)


class AltasEnLosCatalogos(TestCase):
    """Lo que no casa con los catálogos se da de alta en ellos (catalogo.Altas), firmado como la lectura; lo que ya
    está, no. Con los catálogos vacíos (fabricantes, modelos y sistemas inventados)."""

    @classmethod
    def setUpTestData(cls):
        firewall = CategoriaMaquina.objects.get(nombre='Firewall')
        cls.fw = Maquina.objects.create(nombre='fw-sede', categoria=firewall)
        cls.otro = Maquina.objects.create(nombre='fw-delegacion', categoria=firewall)

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def aplica(self, fuente, maquina=None, **opciones):
        maquina = Maquina.objects.get(pk=(maquina or self.fw).pk)
        return aplica_lectura(maquina, L.Lectura(sistema=sistema(fuente)[0]), self.ahora, **opciones)

    @staticmethod
    def version(texto, objeto=FORTIGATE_200F, serie=SERIE):
        return equipo(objeto, propio={F.FN_SERIE: serie, F.FG_VERSION: texto})

    @staticmethod
    def cuantos():
        return Fabricante.objects.count(), Modelo.objects.count(), SistemaOperativo.objects.count()

    def test_un_fortigate_da_de_alta_su_fabricante_su_sistema_y_su_modelo(self):
        # lo que había a mano lo pisa lo leído, como siempre con los datos [auto]
        viejo = SistemaOperativo.objects.create(nombre='Firmware viejo', familia='firmware')
        Maquina.objects.filter(pk=self.fw.pk).update(sistema_operativo=viejo)
        resumen = self.aplica(fortigate())
        fortinet = Fabricante.objects.get()
        so = SistemaOperativo.objects.get(nombre='FortiOS 7.2.5')
        modelo = Modelo.objects.get()
        # su versión exacta, sin el build; sin la rama en el catálogo, sin fin de soporte
        self.assertEqual((so.familia, so.fabricante, so.version, so.textos, so.fin_soporte),
                         ('firmware', fortinet, '7.2.5', '', None))
        self.assertEqual((modelo.nombre, modelo.fabricante, modelo.part_number), ('FortiGate 200F', fortinet, ''))
        fw = Maquina.objects.get(pk=self.fw.pk)
        self.assertEqual((fw.sistema_operativo, fw.modelo), (so, modelo))
        self.assertIn('Cambia en la máquina: sistema operativo, modelo y nº de serie. Nuevo en los catálogos: el '
                      'fabricante «Fortinet», el sistema operativo «FortiOS 7.2.5» y el modelo «Fortinet FortiGate '
                      '200F».', resumen.texto())
        # cada alta, firmada como la lectura; el cambio de la máquina, como siempre
        for objeto in (fortinet, so, modelo):
            with self.subTest(objeto=str(objeto)):
                alta, = eventos(objeto)
                self.assertEqual((alta['quien'], alta['motivo']), ('SNMP', 'Creado por la lectura de «fw-sede»'))
        self.assertEqual(eventos(fw)[0]['motivo'], 'Leído por SNMP en «fw-sede»')
        # otra lectura igual: nada nuevo
        antes = self.cuantos()
        resumen = self.aplica(fortigate())
        self.assertEqual((resumen.datos, resumen.altas, self.cuantos()), ([], '', antes))

    def test_otra_version_da_de_alta_la_suya_y_cambia_la_maquina(self):
        self.aplica(self.version(VERSION))
        resumen = self.aplica(self.version(b'v7.4.11,build2878,250101 (GA.M)'))
        nueva = SistemaOperativo.objects.get(nombre='FortiOS 7.4.11')
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, nueva)
        self.assertEqual(resumen.datos, ['sistema operativo'])
        self.assertIn('Nuevo en los catálogos: el sistema operativo «FortiOS 7.4.11».', resumen.texto())
        # otra versión de la misma rama, también: la suya
        resumen = self.aplica(self.version(b'v7.4.12,build2900,250301 (GA.M)'))
        self.assertEqual((resumen.datos, Maquina.objects.get(pk=self.fw.pk).sistema_operativo.nombre),
                         (['sistema operativo'], 'FortiOS 7.4.12'))
        self.assertEqual(SistemaOperativo.objects.filter(nombre__startswith='FortiOS').count(), 3)
        # el mismo build otra vez, nada; y la de antes, si vuelve a ella (sin darla de alta otra vez)
        self.assertEqual(self.aplica(self.version(b'v7.4.12,build2900,250301 (GA.M)')).datos, [])
        resumen = self.aplica(self.version(VERSION))
        self.assertEqual((Maquina.objects.get(pk=self.fw.pk).sistema_operativo.nombre, resumen.altas),
                         ('FortiOS 7.2.5', ''))

    def test_lo_que_ya_esta_no_se_repite(self):
        """Como siempre: sin mirar mayúsculas, tildes ni espacios, por los textos del fabricante y del sistema y por el
        part number o los otros nombres del modelo."""
        fortinet = Fabricante.objects.create(nombre='FORTINÉT', textos='Fortinet Technologies')
        # el sistema, por su versión exacta en sus textos (escrita como sea)
        fortios = SistemaOperativo.objects.create(nombre='Firmware de los cortafuegos', textos='FORTIOS v7.2.5',
                                                  familia='firmware')
        mediano = Modelo.objects.create(fabricante=fortinet, nombre='Cortafuegos mediano', part_number='FG-200F')
        antes = self.cuantos()
        resumen = self.aplica(fortigate())
        fw = Maquina.objects.get(pk=self.fw.pk)
        self.assertEqual((fw.sistema_operativo, fw.modelo, resumen.altas, self.cuantos()),
                         (fortios, mediano, '', antes))
        # un modelo que no está, con el fabricante que sí
        self.aplica(fortigate(FORTIGATE_60F, serie=b'FGT60FTK00000001'))
        self.assertEqual(Modelo.objects.get(nombre='FortiGate 60F').fabricante, fortinet)
        self.assertEqual(Fabricante.objects.count(), 1)

    def test_lo_que_no_tiene_su_forma_no_se_da_de_alta(self):
        # sin modelo (ni en su MIB ni en su nº de serie), con un nombre escrito a mano en sysDescr y sin versión
        fuente = equipo(FORTIGATE_SIN_REGISTRO, descripcion=b'FGT-Madrid-01', propio={F.FN_SERIE: b'XYZ-00000001'})
        resumen = self.aplica(fuente)
        fw = Maquina.objects.get(pk=self.fw.pk)
        self.assertEqual((fw.sistema_operativo, fw.modelo, resumen.altas, self.cuantos()), (None, None, '', (0, 0, 0)))

    def test_en_una_ronda_una_sola_vez(self):
        from .aplica import Catalogos
        catalogos = Catalogos()
        primero = self.aplica(fortigate(), catalogos=catalogos)
        segundo = self.aplica(fortigate(serie=b'FG200FTK00000002'), maquina=self.otro, catalogos=catalogos)
        self.assertEqual(self.cuantos(), (1, 1, 1))
        self.assertTrue(primero.altas)
        self.assertEqual(segundo.altas, '')
        self.assertEqual(Maquina.objects.get(pk=self.otro.pk).modelo, Modelo.objects.get())

    def test_si_otro_lo_da_de_alta_a_la_vez_se_usa_ese(self):
        from .aplica import Catalogos
        catalogos = Catalogos()
        catalogos.fabricantes(), catalogos.sistemas()           # leídos antes de que otro los dé de alta
        fortinet = Fabricante.objects.create(nombre='Fortinet')
        fortios = SistemaOperativo.objects.create(nombre='FortiOS 7.2.5', familia='firmware', fabricante=fortinet)
        resumen = self.aplica(fortigate(), catalogos=catalogos)
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, fortios)
        self.assertEqual(self.cuantos(), (1, 1, 1))
        self.assertIn('Nuevo en los catálogos: el modelo «Fortinet FortiGate 200F».', resumen.texto())

    def test_la_api_de_un_palo_alto_firma_api(self):
        from ..tests_api_panos import lectura_de_mentira
        from .aplica import API
        resumen = aplica_lectura(Maquina.objects.get(pk=self.fw.pk), lectura_de_mentira(), self.ahora, origen=API,
                                 de_red=True)
        palo = Fabricante.objects.get()
        so, modelo = SistemaOperativo.objects.get(), Modelo.objects.get()
        self.assertEqual((palo.nombre, so.nombre, so.version, so.fabricante, modelo.nombre, modelo.fabricante),
                         ('Palo Alto Networks', 'PAN-OS 11.1.3', '11.1.3', palo, 'PA-3220', palo))
        fw = Maquina.objects.get(pk=self.fw.pk)
        self.assertEqual((fw.sistema_operativo, fw.modelo), (so, modelo))
        self.assertEqual((eventos(so)[0]['quien'], eventos(so)[0]['motivo']),
                         ('API', 'Creado por la lectura de «fw-sede»'))
        self.assertIn('Nuevo en los catálogos: el fabricante «Palo Alto Networks», el sistema operativo «PAN-OS '
                      '11.1.3» y el modelo «Palo Alto Networks PA-3220».', resumen.texto())

    def leido(self, maquina=None, **datos):
        """Lo leído de un switch (no un Fortinet ni un Palo Alto): con el nombre corto del fabricante, el que da el
        número de empresa de su sysObjectID cuando ENTITY-MIB no lo dice (lectura.FABRICANTES)."""
        datos = {'nombre': 'sw-planta1', 'objeto': '1.3.6.1.4.1.9.1.1208', 'fabricante': 'Cisco',
                 'modelo': 'WS-C2960X-48FPD-L', 'num_serie': 'FOC0000X0AA', **datos}
        return aplica_lectura(Maquina.objects.get(pk=(maquina or self.fw).pk), L.Lectura(sistema=L.Sistema(**datos)),
                              self.ahora)

    def test_el_fabricante_con_su_nombre_largo_no_se_repite(self):
        """«Cisco» (lo leído) es el «Cisco Systems» del catálogo: el que empieza por lo leído, palabra a palabra, si es
        uno; también con otros espacios («Forti net» para Fortinet) o la forma jurídica («Palo Alto Networks,
        Inc.»)."""
        for catalogo, leido, objeto in (('Cisco Systems', 'Cisco', '1.3.6.1.4.1.9.1.1208'),
                                        ('Juniper Networks', 'Juniper', '1.3.6.1.4.1.2636.1.1.1.2.63'),
                                        ('Palo Alto Networks, Inc.', 'Palo Alto', '1.3.6.1.4.1.99999.1'),
                                        ('Nimbo Redes', 'NimboRedes', '1.3.6.1.4.1.99999.1'),
                                        ('Forti net', 'Fortinet', FORTIGATE_200F)):
            with self.subTest(catalogo=catalogo):
                Maquina.objects.filter(pk=self.fw.pk).update(modelo=None)
                Modelo.objects.all().delete()
                Fabricante.objects.all().delete()
                suyo = Fabricante.objects.create(nombre=catalogo)
                modelo = 'FortiGate 200F' if objeto == FORTIGATE_200F else 'XR-2000'
                resumen = self.leido(objeto=objeto, fabricante=leido, modelo=modelo)
                self.assertEqual(list(Fabricante.objects.all()), [suyo])
                nuevo = Modelo.objects.get()
                self.assertEqual((nuevo.fabricante, nuevo.nombre), (suyo, modelo))
                self.assertEqual(Maquina.objects.get(pk=self.fw.pk).modelo, nuevo)
                self.assertNotIn('el fabricante', resumen.altas)

    def test_el_modelo_se_busca_entre_los_del_fabricante_largo(self):
        """El part number de un modelo de «Cisco Systems» casa con lo leído de «Cisco»: no se da de alta otro."""
        cisco = Fabricante.objects.create(nombre='Cisco Systems')
        catalyst = Modelo.objects.create(fabricante=cisco, nombre='Catalyst 2960X 48 PoE',
                                         part_number='WS-C2960X-48FPD-L')
        resumen = self.leido()
        self.assertEqual((Maquina.objects.get(pk=self.fw.pk).modelo, resumen.altas, self.cuantos()),
                         (catalyst, '', (1, 1, 0)))

    def test_si_se_parece_a_varios_no_se_da_de_alta_nada(self):
        """«Cisco» puede ser «Cisco Systems» o «Cisco Meraki»: no se sabe cuál es. No se da de alta ni el fabricante ni
        su modelo, la máquina se queda con el suyo y la orden lo dice."""
        Fabricante.objects.create(nombre='Cisco Systems')
        Fabricante.objects.create(nombre='Cisco Meraki')
        a_mano = Modelo.objects.create(fabricante=Fabricante.objects.get(nombre='Cisco Systems'), nombre='Catalyst')
        Maquina.objects.filter(pk=self.fw.pk).update(modelo=a_mano)
        resumen = self.leido()
        self.assertEqual((self.cuantos(), Maquina.objects.get(pk=self.fw.pk).modelo), ((2, 1, 0), a_mano))
        self.assertIn('No se da de alta el fabricante «Cisco» ni su modelo: se parece a «Cisco Systems» y «Cisco '
                      'Meraki»; pon «Cisco» en los «Textos que lo identifican» del que es.', resumen.texto())
        # con «Cisco» en los textos de uno, ese
        Fabricante.objects.filter(nombre='Cisco Systems').update(textos='Cisco')
        self.leido()
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).modelo.nombre, 'WS-C2960X-48FPD-L')
        self.assertEqual(Fabricante.objects.count(), 2)

    def test_la_misma_version_escrita_de_otra_forma(self):
        """«FortiOS v7.2.5», «FortiOS 7.2.5 build1517», «Fortinet FortiOS 7.2.5» o uno con «FortiOS 7.2.5» en sus textos
        son la versión leída: la máquina va con ese y no se da de alta otro (el más antiguo, si hay varios)."""
        fortinet = Fabricante.objects.create(nombre='Fortinet')
        for nombre, textos in (('FortiOS v7.2.5', ''), ('FortiOS 7.2.5 build1517', ''), ('Fortinet FortiOS 7.2.5', ''),
                               ('Firmware de los cortafuegos', 'FortiOS 7.2.5'), ('fortios 7.2.5', '')):
            with self.subTest(nombre=nombre):
                Maquina.objects.filter(pk=self.fw.pk).update(sistema_operativo=None)
                SistemaOperativo.objects.all().delete()
                suyo = SistemaOperativo.objects.create(nombre=nombre, textos=textos, familia='firmware')
                # la rama no se enlaza aunque esté antes
                SistemaOperativo.objects.create(nombre='FortiOS 7.2', familia='firmware', fabricante=fortinet)
                resumen = self.aplica(fortigate())
                self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, suyo)
                self.assertEqual((SistemaOperativo.objects.count(), resumen.altas.count('sistema operativo')), (2, 0))
        # con varios, el más antiguo
        otro = SistemaOperativo.objects.create(nombre='FortiOS v7.2.5', familia='firmware')
        self.aplica(fortigate())
        self.assertNotEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, otro)
        # y lo leído por la API de un Palo Alto (11.1.3), igual
        from ..tests_api_panos import lectura_de_mentira
        from .aplica import API
        panos = SistemaOperativo.objects.create(nombre='PANOS 11.1.3', familia='firmware')
        aplica_lectura(Maquina.objects.get(pk=self.otro.pk), lectura_de_mentira(), self.ahora, origen=API,
                       de_red=True)
        self.assertEqual(Maquina.objects.get(pk=self.otro.pk).sistema_operativo, panos)

    def test_la_rama_nunca_es_el_sistema_de_la_maquina(self):
        """Con la versión exacta leída, la máquina nunca va con su rama («FortiOS 7.4» del catálogo, aunque lleve esa
        versión en sus textos): se da de alta la versión con el fin de soporte y el fabricante de la rama, y la
        máquina deja la rama. lee_snmp --simular lo dice antes."""
        import datetime

        from .aplica import simula_sistema
        fortinet = Fabricante.objects.create(nombre='Fortinet, Inc.')
        rama = SistemaOperativo.objects.create(nombre='FortiOS 7.4', familia='firmware', fabricante=fortinet,
                                               version='7.4', fin_soporte=datetime.date(2028, 3, 31),
                                               textos='FortiOS 7.4.11 build2878')
        Maquina.objects.filter(pk__in=[self.fw.pk, self.otro.pk]).update(sistema_operativo=rama)
        leido = self.version(b'v7.4.11,build2878,250101 (GA.M)')
        simulado = simula_sistema(Maquina.objects.get(pk=self.otro.pk), sistema(leido)[0], de_red=True)
        self.assertIn('sistema operativo («FortiOS 7.4» → «FortiOS 7.4.11»)', simulado)
        self.assertIn('Se daría de alta en los catálogos: el sistema operativo «FortiOS 7.4.11» (con el fin de soporte '
                      'de «FortiOS 7.4», 31/03/2028)', simulado)
        self.assertEqual(SistemaOperativo.objects.count(), 1)
        resumen = self.aplica(self.version(b'v7.4.11,build2878,250101 (GA.M)'))
        exacta = SistemaOperativo.objects.get(nombre='FortiOS 7.4.11')
        self.assertEqual((exacta.familia, exacta.fabricante, exacta.version, exacta.fin_soporte, exacta.textos),
                         ('firmware', fortinet, '7.4.11', datetime.date(2028, 3, 31), ''))
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, exacta)
        self.assertEqual(resumen.datos, ['sistema operativo', 'modelo', 'nº de serie'])
        # su fabricante, el de la rama: no se da de alta otro «Fortinet»
        self.assertIn('Nuevo en los catálogos: el sistema operativo «FortiOS 7.4.11» (con el fin de soporte de '
                      '«FortiOS 7.4», 31/03/2028) y el modelo «Fortinet, Inc. FortiGate 200F».', resumen.texto())
        self.assertEqual(Fabricante.objects.count(), 1)
        alta, = eventos(exacta)
        self.assertEqual((alta['quien'], alta['motivo']), ('SNMP', 'Creado por la lectura de «fw-sede»'))
        # otra versión de la rama, la suya (también con el fin de soporte de la rama); a la rama, nunca
        self.aplica(self.version(b'v7.4.12,build2900,250301 (GA.M)'))
        nueva = Maquina.objects.get(pk=self.fw.pk).sistema_operativo
        self.assertEqual((nueva.nombre, nueva.fin_soporte), ('FortiOS 7.4.12', datetime.date(2028, 3, 31)))
        # la rama sin fin de soporte: sin fin de soporte
        SistemaOperativo.objects.filter(pk=rama.pk).update(fin_soporte=None)
        resumen = self.aplica(self.version(b'v7.4.13,build2933,250401 (GA.M)'))
        self.assertEqual(SistemaOperativo.objects.get(nombre='FortiOS 7.4.13').fin_soporte, None)
        self.assertIn('el sistema operativo «FortiOS 7.4.13».', resumen.texto())

    def test_7_4_1_no_es_7_4_12(self):
        """Las versiones se comparan enteras: «FortiOS 7.4.1» del catálogo no es la 7.4.12 leída (ni al revés)."""
        corta = SistemaOperativo.objects.create(nombre='FortiOS 7.4.1', familia='firmware')
        self.aplica(self.version(b'v7.4.12,build2900,250301 (GA.M)'))
        larga = Maquina.objects.get(pk=self.fw.pk).sistema_operativo
        self.assertEqual(larga.nombre, 'FortiOS 7.4.12')
        self.aplica(self.version(b'v7.4.1,build2463,230627 (GA.F)'))
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, corta)
        self.assertEqual(SistemaOperativo.objects.count(), 2)

    def palo_alto(self, version, maquina=None):
        """Lo leído por SNMP de un Palo Alto con esa versión (panSysSwVersion, tal cual)."""
        leido = L.Sistema(nombre='fw-sede', objeto=PALO_ALTO, fabricante='Palo Alto Networks', modelo='PA-3220',
                          version=version)
        return aplica_lectura(Maquina.objects.get(pk=(maquina or self.fw).pk), L.Lectura(sistema=leido), self.ahora)

    def test_el_hotfix_de_pan_os_es_otra_version(self):
        """«10.2.4-h3» es otra versión que la 10.2.4 (la publica e instala aparte): cada una con la suya, escrita como
        sea («PAN-OS 10.2.4 h3», «PANOS 10.2.4»), y la de una nunca para la otra."""
        import datetime
        rama = SistemaOperativo.objects.create(nombre='PAN-OS 10.2', familia='firmware',
                                               fin_soporte=datetime.date(2027, 8, 31))
        sin_hotfix = SistemaOperativo.objects.create(nombre='PANOS 10.2.4', familia='firmware')
        self.palo_alto('10.2.4-h3')
        hotfix = Maquina.objects.get(pk=self.fw.pk).sistema_operativo
        self.assertEqual((hotfix.nombre, hotfix.version, hotfix.fin_soporte),
                         ('PAN-OS 10.2.4-h3', '10.2.4-h3', rama.fin_soporte))
        self.palo_alto('10.2.4')
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, sin_hotfix)
        SistemaOperativo.objects.filter(pk=hotfix.pk).update(nombre='PAN-OS 10.2.4 h3')
        self.palo_alto('10.2.4-H3', maquina=self.otro)
        self.assertEqual(Maquina.objects.get(pk=self.otro.pk).sistema_operativo, hotfix)
        self.assertEqual(SistemaOperativo.objects.count(), 3)

    def test_los_nombres_de_antes_y_con_su_etiqueta(self):
        """Lo escrito a mano con el fabricante o la línea («Fortinet 7.4.11», «Palo Alto Networks 10.2.4-h3», que
        casaban por «fabricante versión») o con la etiqueta de la versión («FortiOS 7.4.11 GA», «PAN-OS 10.2.4 Hotfix
        3»...) es esa versión: la máquina se queda con él, otra que no lo tiene va con él y no se da de alta otro sin
        su fin de soporte."""
        import datetime
        fin = datetime.date(2028, 3, 31)
        casos = [('Fortinet 7.4.11', 'fortinet'), ('FortiOS 7.4.11 GA', 'fortinet'),
                 ('FortiOS 7.4.11 (GA)', 'fortinet'),
                 ('FortiOS v7.4.11 build2878 (GA.M)', 'fortinet'), ('FortiOS 7.4.11 b2878', 'fortinet'),
                 ('FortiOS 7.4.11 Mature', 'fortinet'), ('FortiGate 7.4.11', 'fortinet'),
                 ('FortiGate v7.4.11', 'fortinet'), ('Palo Alto Networks 10.2.4-h3', 'palo'),
                 ('PAN-OS 10.2.4 Hotfix 3', 'palo'), ('PAN-OS 10.2.4-h3 (hotfix)', 'palo')]
        for nombre, de_quien in casos:
            with self.subTest(nombre=nombre):
                Maquina.objects.filter(pk__in=[self.fw.pk, self.otro.pk]).update(sistema_operativo=None)
                SistemaOperativo.objects.all().delete()
                suyo = SistemaOperativo.objects.create(nombre=nombre, familia='firmware', fin_soporte=fin)
                Maquina.objects.filter(pk=self.fw.pk).update(sistema_operativo=suyo)
                for maquina, serie in ((self.fw, SERIE), (self.otro, b'FG200FTK00000002')):
                    if de_quien == 'palo':
                        self.palo_alto('10.2.4-h3', maquina=maquina)
                    else:
                        self.aplica(self.version(b'v7.4.11,build2878,250101 (GA.M)', serie=serie), maquina=maquina)
                    self.assertEqual(Maquina.objects.get(pk=maquina.pk).sistema_operativo, suyo)
                self.assertEqual(SistemaOperativo.objects.count(), 1)

    def test_el_que_ya_tiene_la_maquina(self):
        """El que tiene la máquina, escrito como sea, si lleva la versión leída con sus números enteros («Cortafuegos
        7.4.11 (sede)»): se queda. Otra máquina sin él va con la versión dada de alta; una rama, otra versión u otro
        sistema no se quedan."""
        a_mano = SistemaOperativo.objects.create(nombre='Cortafuegos 7.4.11 (sede)', familia='firmware')
        Maquina.objects.filter(pk=self.fw.pk).update(sistema_operativo=a_mano)
        leido = b'v7.4.11,build2878,250101 (GA.M)'
        resumen = self.aplica(self.version(leido))
        self.assertEqual((Maquina.objects.get(pk=self.fw.pk).sistema_operativo, resumen.altas.count('sistema')),
                         (a_mano, 0))
        self.aplica(self.version(leido, serie=b'FG200FTK00000002'), maquina=self.otro)
        exacta = SistemaOperativo.objects.get(nombre='FortiOS 7.4.11')
        self.assertEqual(Maquina.objects.get(pk=self.otro.pk).sistema_operativo, exacta)
        # con la de la versión dada de alta, la máquina sigue con el suyo (no va y viene entre los dos)
        self.aplica(self.version(leido))
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, a_mano)
        # otra versión la cambia
        self.aplica(self.version(b'v7.4.12,build2900,250301 (GA.M)'))
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo.nombre, 'FortiOS 7.4.12')
        # una rama, otra versión con un número más u otro sistema, no
        for nombre in ('Cortafuegos 7.4', 'Cortafuegos 7.4.110', 'FortiWeb 7.4.11', 'Firmware 7.4.11.2'):
            with self.subTest(nombre=nombre):
                otro = SistemaOperativo.objects.create(nombre=nombre, familia='firmware')
                Maquina.objects.filter(pk=self.fw.pk).update(sistema_operativo=otro)
                self.aplica(self.version(leido))
                self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, exacta)

    def test_el_fin_de_soporte_de_la_rama_escrita_de_otra_forma(self):
        """La rama con su etiqueta («FortiOS 7.0 LTS») también da su fin de soporte; con varias de la misma rama, el de
        la más antigua que lo tiene."""
        import datetime
        SistemaOperativo.objects.create(nombre='FortiOS 7.0 LTS', familia='firmware',
                                        fin_soporte=datetime.date(2026, 3, 30))
        resumen = self.aplica(self.version(b'v7.0.17,build0682,250101 (GA.M)'))
        self.assertEqual(SistemaOperativo.objects.get(nombre='FortiOS 7.0.17').fin_soporte, datetime.date(2026, 3, 30))
        self.assertIn('«FortiOS 7.0.17» (con el fin de soporte de «FortiOS 7.0 LTS», 30/03/2026)', resumen.texto())
        SistemaOperativo.objects.create(nombre='FortiOS 7.4', familia='firmware')
        SistemaOperativo.objects.create(nombre='FortiOS 7.4.x', familia='firmware',
                                        fin_soporte=datetime.date(2028, 3, 31))
        resumen = self.aplica(self.version(b'v7.4.11,build2878,250101 (GA.M)'))
        self.assertEqual(SistemaOperativo.objects.get(nombre='FortiOS 7.4.11').fin_soporte, datetime.date(2028, 3, 31))
        self.assertIn('(con el fin de soporte de «FortiOS 7.4.x», 31/03/2028)', resumen.texto())

    def test_con_algo_pegado_su_rama_nunca_otra_version(self):
        """Una versión con algo pegado que no se reconoce («10.2.4-h3.1»): la máquina va con su rama, nunca con la
        10.2.4 (otra versión) por la que empieza lo leído."""
        sin_hotfix = SistemaOperativo.objects.create(nombre='PAN-OS 10.2.4', familia='firmware')
        Maquina.objects.filter(pk=self.otro.pk).update(sistema_operativo=sin_hotfix)
        rama = SistemaOperativo.objects.create(nombre='Palo Alto PAN-OS 10.2', familia='firmware')
        self.palo_alto('10.2.4-h3.1')
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, rama)
        Maquina.objects.filter(pk=self.fw.pk).update(sistema_operativo=None)
        rama.delete()
        self.palo_alto('10.2.4-h3.1', maquina=self.otro)
        nueva = Maquina.objects.get(pk=self.otro.pk).sistema_operativo
        self.assertEqual((nueva.nombre, nueva.version), ('PAN-OS 10.2', '10.2'))

    def test_la_version_con_el_nombre_en_los_textos_de_la_rama_no_se_intenta_dar_de_alta_otra_vez(self):
        """La rama con la versión en sus textos («FortiOS 7.4» con «FortiOS 7.4.11»): la versión dada de alta se
        encuentra después, en la misma ronda y en la siguiente, sin intentar darla de alta otra vez."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from .aplica import Catalogos
        SistemaOperativo.objects.create(nombre='FortiOS 7.4', familia='firmware', textos='FortiOS 7.4.11')
        leido = b'v7.4.11,build2878,250101 (GA.M)'
        catalogos = Catalogos()
        self.aplica(self.version(leido), catalogos=catalogos)
        exacta = SistemaOperativo.objects.get(nombre='FortiOS 7.4.11')
        for catalogos in (catalogos, Catalogos()):
            with CaptureQueriesContext(connection) as consultas:
                self.aplica(self.version(leido, serie=b'FG200FTK00000002'), maquina=self.otro, catalogos=catalogos)
            self.assertFalse([q for q in consultas.captured_queries
                              if 'INSERT INTO "maquinas_sistemaoperativo"' in q['sql']])
            self.assertEqual(Maquina.objects.get(pk=self.otro.pk).sistema_operativo, exacta)
            Maquina.objects.filter(pk=self.otro.pk).update(sistema_operativo=None)
        self.assertEqual(SistemaOperativo.objects.count(), 2)

    def test_sin_la_version_entera_su_rama(self):
        """Si lo leído no dice la versión de mantenimiento (solo «7.2»), como antes: su rama, la del catálogo escrita
        como sea («FortiOS 7.2.x», el más antiguo) o, si no hay, dada de alta («FortiOS 7.2»)."""
        fortinet = Fabricante.objects.create(nombre='Fortinet')
        variante = SistemaOperativo.objects.create(nombre='FortiOS 7.2.x', familia='firmware', fabricante=fortinet)
        SistemaOperativo.objects.create(nombre='Fortinet FortiOS v7.2', familia='firmware')
        self.aplica(self.version(b'v7.2,build1517,230606 (GA.F)'))
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, variante)
        self.assertEqual(SistemaOperativo.objects.count(), 2)
        Maquina.objects.filter(pk=self.fw.pk).update(sistema_operativo=None)
        SistemaOperativo.objects.all().delete()
        self.aplica(self.version(b'v7.2,build1517,230606 (GA.F)'))
        nuevo = Maquina.objects.get(pk=self.fw.pk).sistema_operativo
        self.assertEqual((nuevo.nombre, nuevo.version), ('FortiOS 7.2', '7.2'))

    def test_los_demas_como_siempre(self):
        """Los que no son de fabricantes.py (sysDescr, un texto libre) casan con el catálogo como siempre: el más largo
        por el que empieza lo leído, aunque sea una rama; y no se da de alta ninguno."""
        nimbo = SistemaOperativo.objects.create(nombre='NimboOS 4', familia='firmware')
        self.leido(objeto='1.3.6.1.4.1.99999.1', fabricante='Nimbo Redes', modelo='NX-48',
                   descripcion='NimboOS 4.2.1 (build 77)', version='4.2.1')
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).sistema_operativo, nimbo)
        self.assertEqual(SistemaOperativo.objects.count(), 1)

    def test_lo_que_dio_de_alta_otro_a_la_vez_entra_en_los_catalogos_de_la_ronda(self):
        """Si otro lo ha dado de alta a la vez, se usa ese y entra en los catálogos de la ronda: la siguiente máquina
        no lo intenta dar de alta otra vez."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from .aplica import Catalogos
        catalogos = Catalogos()
        catalogos.fabricantes(), catalogos.sistemas()           # leídos antes de que otro los dé de alta
        fortinet = Fabricante.objects.create(nombre='Fortinet')
        SistemaOperativo.objects.create(nombre='FortiOS 7.2.5', familia='firmware', fabricante=fortinet)
        self.aplica(fortigate(), catalogos=catalogos)
        with CaptureQueriesContext(connection) as consultas:
            self.aplica(fortigate(serie=b'FG200FTK00000002'), maquina=self.otro, catalogos=catalogos)
        self.assertFalse([q for q in consultas.captured_queries if 'INSERT INTO "maquinas_' in q['sql']])
        self.assertEqual(self.cuantos(), (1, 1, 1))

    def test_simular_dice_lo_que_haria_sin_guardar_nada(self):
        """lee_snmp --simular (aplica.simula_sistema): lo que cambiaría en la máquina, con lo de antes (también lo
        escrito a mano) y lo de después, y lo que se daría de alta; sin guardar nada, ni en el historial. Lo que daría
        de alta entra en los catálogos de la ronda: el siguiente equipo no lo repite."""
        from .aplica import Catalogos, simula_sistema
        viejo = SistemaOperativo.objects.create(nombre='Firmware viejo', familia='firmware')
        Maquina.objects.filter(pk=self.fw.pk).update(sistema_operativo=viejo)
        Evento = modelo_eventos(Maquina)
        eventos_antes = Evento.objects.count()
        catalogos = Catalogos()
        texto = simula_sistema(Maquina.objects.get(pk=self.fw.pk), sistema(fortigate())[0], de_red=True,
                               catalogos=catalogos)
        self.assertEqual(texto, 'Si se guardara, cambiaría en la máquina: sistema operativo («Firmware viejo» → '
                                '«FortiOS 7.2.5»), modelo (vacío → «Fortinet FortiGate 200F») y nº de serie (vacío → '
                                '«FG200FTK00000001»). Se daría de alta en los catálogos: el fabricante «Fortinet», el '
                                'sistema operativo «FortiOS 7.2.5» y el modelo «Fortinet FortiGate 200F».')
        fw = Maquina.objects.get(pk=self.fw.pk)
        self.assertEqual((fw.sistema_operativo, fw.modelo, fw.num_serie), (viejo, None, ''))
        self.assertEqual((self.cuantos(), Evento.objects.count()), ((0, 0, 1), eventos_antes))
        otro = simula_sistema(Maquina.objects.get(pk=self.otro.pk), sistema(fortigate(serie=b'FG200FTK00000002'))[0],
                              de_red=True, catalogos=catalogos)
        self.assertEqual(otro, 'Si se guardara, cambiaría en la máquina: sistema operativo (vacío → «FortiOS '
                               '7.2.5»), modelo (vacío → «Fortinet FortiGate 200F») y nº de serie (vacío → '
                               '«FG200FTK00000002»).')
        self.assertEqual(self.cuantos(), (0, 0, 1))
        # lo que ya tiene, nada
        self.aplica(fortigate())
        self.assertEqual(simula_sistema(Maquina.objects.get(pk=self.fw.pk), sistema(fortigate())[0], de_red=True), '')


class ElCodigoDelModelo(SimpleTestCase):
    """El código del modelo leído como palabra entera en los nombres del catálogo de su fabricante
    (fabricantes.CodigoDeModelo): otras formas de escribir el mismo modelo, nunca otro."""

    def test_un_fortigate(self):
        for modelo in ('FGT_61F', 'FortiGate 61F', 'FortiGate-61F', 'FG-61F'):
            with self.subTest(modelo=modelo):
                codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_60F, modelo=modelo))
                self.assertEqual((codigo.codigo, codigo.linea), ('61f', 'FortiGate'))
        codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_60F, modelo='FGT_61F'))
        casos = [('61F', True), ('61f', True), ('FortiGate-61F', True), ('FGT-61F', True), ('FGT61F', True),
                 ('FortiGate 61F (FG-61F)', True), ('Forti Gate 61F', True), ('Cortafuegos 61F de la sede', True),
                 ('FG-61F-BDL-950-12', True),
                 # otro número, otro modelo con un añadido o de otra línea: no
                 ('161F', False), ('60F', False), ('61', False), ('61FX', False), ('FortiGate 61F-3G4G', False),
                 ('FortiGate 61F PoE', False), ('FortiWiFi 61F', False), ('FWF-61F', False),
                 ('FortiGate Rugged 61F', False), ('', False)]
        for texto, casa in casos:
            with self.subTest(texto=texto):
                self.assertEqual(codigo.casa(texto), casa)
        # el añadido es parte del código
        codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_60F, modelo='FGT_60F_3G4G'))
        self.assertEqual((codigo.casa('FortiGate 60F-3G4G (FG-60F-3G4G)'), codigo.casa('FortiGate 60F')),
                         (True, False))
        # la de un FortiWiFi, no la de un FortiGate
        codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_60F, modelo='FWF_61F'))
        self.assertEqual((codigo.casa('FortiWiFi-61F'), codigo.casa('FortiGate 61F'), codigo.casa('61F')),
                         (True, False, True))

    def test_otro_producto_de_fortinet_no(self):
        """El mismo código en otro producto de Fortinet (FortiAnalyzer, FortiManager, FortiSwitch, FortiAP...), por su
        nombre o por el principio de su código (FAZ-, FMG-...), no es el modelo de un FortiGate; el fabricante, su
        sistema y sus servicios en el nombre, sí."""
        codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_200F, modelo='FortiGate 200F'))
        for texto in ('FortiAnalyzer 200F', 'FAZ-200F', 'FortiManager 200F', 'FMG-200F', 'FortiMail 200F',
                      'FortiADC 200F', 'FortiAuthenticator 200F', 'FortiProxy 200F', 'FortiSwitch 200F', 'FS-200F',
                      'FortiNAC 200F', 'Forti Analyzer 200F', 'FortiSandbox 200F (FSA-200F)'):
            with self.subTest(texto=texto):
                self.assertFalse(codigo.casa(texto))
        for texto in ('200F', 'Fortinet FortiGate 200F', 'FortiGate-200F (FG-200F)', 'Cortafuegos 200F',
                      'FortiGate-200F Hardware plus FortiCare and FortiGuard UTP bundle', 'FortiGate 200F FortiOS'):
            with self.subTest(texto=texto):
                self.assertTrue(codigo.casa(texto))
        codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_200F, modelo='FortiGate 40F'))
        self.assertEqual([codigo.casa(t) for t in ('FortiAP 40F', 'FAP-40F', 'FortiExtender 40F', 'FEX-40F')],
                         [False] * 4)

    def test_los_anadidos_escritos_de_otra_forma(self):
        """«3G/4G» separado y «DSLJ» también son parte del código: otro modelo."""
        codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_200F, modelo='FortiGate 40F'))
        self.assertEqual((codigo.casa('FortiGate 40F 3G/4G'), codigo.casa('FortiGate 40F')), (False, True))
        codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_200F, modelo='FortiGate 60E'))
        self.assertFalse(codigo.casa('FortiGate 60E-DSLJ'))
        codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_200F, modelo='FWF_80F'))
        self.assertEqual((codigo.casa('FortiWiFi 80F-2R'), codigo.casa('FortiWiFi 80F')), (False, True))
        codigo = F.codigo_del_modelo(L.Sistema(objeto=FORTIGATE_200F, modelo='FGT_60E_DSLJ'))
        self.assertEqual((codigo.codigo, codigo.casa('FortiGate 60E-DSLJ'), codigo.casa('60E')),
                         ('60edslj', True, False))
        self.assertEqual(F.modelo_nuevo(L.Sistema(objeto=FORTIGATE_200F, modelo='FGT_60E_DSLJ')), 'FortiGate 60E-DSLJ')

    def test_un_palo_alto(self):
        for leido in (L.Sistema(objeto=PALO_ALTO, modelo='PA-3220'),
                      L.Sistema(fabricante='Palo Alto Networks', modelo='pa-3220')):
            codigo = F.codigo_del_modelo(leido)
            for texto, casa in (('Palo Alto PA-3220', True), ('PA-3220 Firewall', True), ('PA3220', True),
                                ('PA 3220', True), ('PA-3220 (2019)', True), ('PA-32200', False), ('PA-220', False),
                                ('3220', False)):
                with self.subTest(texto=texto):
                    self.assertEqual(codigo.casa(texto), casa)
        # una PA-VM no es la de una licencia («PA-VM-300»): lo leído no la dice
        codigo = F.codigo_del_modelo(L.Sistema(objeto=PALO_ALTO, modelo='PA-VM'))
        self.assertEqual([codigo.casa(t) for t in ('PA-VM', 'Palo Alto PA-VM', 'PA-VM-300', 'PA-VM 50')],
                         [True, True, False, False])

    def test_sin_codigo(self):
        """De los demás (y de lo que no es un modelo de verdad) no se sabe qué parte del modelo es su código."""
        for leido in (L.Sistema(objeto=FORTIGATE_60F, modelo='FGT-Sede-2'), L.Sistema(objeto=FORTIGATE_60F),
                      L.Sistema(objeto=PALO_ALTO, modelo='M-200'),
                      L.Sistema(objeto='1.3.6.1.4.1.12356.106.1.4480', modelo='FortiSwitch-448E'),
                      L.Sistema(objeto='1.3.6.1.4.1.9.1.1208', fabricante='Cisco', modelo='WS-C2960X-48FPD-L')):
            with self.subTest(modelo=leido.modelo):
                self.assertIsNone(F.codigo_del_modelo(leido))


class ModelosEscritosDeOtraForma(TestCase):
    """Un modelo del catálogo de su fabricante con otro nombre que lleva el código leído («61F», «FortiGate 61F
    (FG-61F)», «Palo Alto PA-3220») es el leído: no se da de alta otro. Solo si es uno, y nunca «161F» ni «60F»."""

    @classmethod
    def setUpTestData(cls):
        firewall = CategoriaMaquina.objects.get(nombre='Firewall')
        cls.fw = Maquina.objects.create(nombre='fw-sede', categoria=firewall)
        cls.fortinet = Fabricante.objects.create(nombre='Fortinet')
        cls.palo = Fabricante.objects.create(nombre='Palo Alto Networks')

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def aplica(self, leido):
        return aplica_lectura(Maquina.objects.get(pk=self.fw.pk), L.Lectura(sistema=leido), self.ahora)

    @staticmethod
    def fgt_61f(modelo='FGT_61F'):
        """Un FortiGate 61F que da su modelo por ENTITY-MIB (FGT_61F) o por la tabla de modelos de su MIB."""
        if modelo is None:
            return sistema(fortigate('1.3.6.1.4.1.12356.101.1.645', serie=b'FGT61FTK00000001'))[0]
        return L.Sistema(nombre='fw-sede', objeto=FORTIGATE_60F, modelo=modelo, num_serie='FGT61FTK00000001')

    def otro(self, fabricante, nombre, part_number=''):
        Maquina.objects.filter(pk=self.fw.pk).update(modelo=None)
        Modelo.objects.all().delete()
        return Modelo.objects.create(fabricante=fabricante, nombre=nombre, part_number=part_number)

    def test_un_fortigate(self):
        for nombre, part_number, leido in (('61F', '', 'FGT_61F'), ('FortiGate-61F', '', 'FortiGate 61F'),
                                           ('FGT-61F', '', None), ('FortiGate 61F (FG-61F)', '', 'FGT_61F'),
                                           ('Cortafuegos de las delegaciones', 'FG-61F-BDL-950-12', 'FGT_61F'),
                                           ('61F', '', None)):
            with self.subTest(nombre=nombre, leido=leido):
                suyo = self.otro(self.fortinet, nombre, part_number)
                resumen = self.aplica(self.fgt_61f(leido))
                self.assertEqual(Maquina.objects.get(pk=self.fw.pk).modelo, suyo)
                self.assertEqual(Modelo.objects.count(), 1)
                self.assertNotIn('el modelo', resumen.altas)
        suyo = self.otro(self.fortinet, 'FortiGate-200F (FG-200F)')
        self.aplica(sistema(fortigate())[0])
        self.assertEqual((Maquina.objects.get(pk=self.fw.pk).modelo, Modelo.objects.count()), (suyo, 1))

    def test_un_palo_alto(self):
        from ..tests_api_panos import lectura_de_mentira
        from .aplica import API
        for nombre in ('Palo Alto PA-3220', 'PA-3220 Firewall'):
            with self.subTest(nombre=nombre):
                suyo = self.otro(self.palo, nombre)
                self.aplica(L.Sistema(nombre='fw-sede', objeto=PALO_ALTO, fabricante='Palo Alto Networks',
                                      modelo='PA-3220'))
                self.assertEqual((Maquina.objects.get(pk=self.fw.pk).modelo, Modelo.objects.count()), (suyo, 1))
                # y lo leído por la API, igual
                Maquina.objects.filter(pk=self.fw.pk).update(modelo=None)
                aplica_lectura(Maquina.objects.get(pk=self.fw.pk), lectura_de_mentira(), self.ahora, origen=API,
                               de_red=True)
                self.assertEqual((Maquina.objects.get(pk=self.fw.pk).modelo, Modelo.objects.count()), (suyo, 1))

    def test_otro_codigo_otra_linea_u_otro_fabricante_no(self):
        """«161F», «60F», «FortiGate 61F-3G4G» y «FortiWiFi 61F» de Fortinet, o «61F» de otro fabricante, no son el
        61F leído: se da de alta «FortiGate 61F»."""
        nimbo = Fabricante.objects.create(nombre='Nimbo Redes')
        Modelo.objects.create(fabricante=nimbo, nombre='61F')
        for nombre in ('161F', '60F', 'FortiGate 61F-3G4G', 'FortiWiFi 61F', 'FortiGate Rugged 61F'):
            Modelo.objects.create(fabricante=self.fortinet, nombre=nombre)
        resumen = self.aplica(self.fgt_61f())
        nuevo = Maquina.objects.get(pk=self.fw.pk).modelo
        self.assertEqual((nuevo.fabricante, nuevo.nombre), (self.fortinet, 'FortiGate 61F'))
        self.assertIn('Nuevo en los catálogos: el modelo «Fortinet FortiGate 61F».', resumen.texto())

    def test_otro_producto_de_fortinet_no_es_el_fortigate(self):
        """El FortiAnalyzer, el FortiManager o el FortiAP con el mismo código no es el FortiGate leído: ni lo pisa el
        modelo puesto a mano, ni hace dudar con el FortiGate del catálogo que sí es."""
        a_mano = Modelo.objects.create(fabricante=self.fortinet, nombre='Cortafuegos central')
        for otros in (('FortiAnalyzer 200F',), ('FAZ-200F', 'FMG-200F'), ('FortiManager 200F', 'FortiAP 200F')):
            with self.subTest(otros=otros):
                Maquina.objects.filter(pk=self.fw.pk).update(modelo=a_mano)
                Modelo.objects.exclude(pk=a_mano.pk).delete()
                for nombre in otros:
                    Modelo.objects.create(fabricante=self.fortinet, nombre=nombre)
                resumen = self.aplica(sistema(fortigate())[0])
                nuevo = Maquina.objects.get(pk=self.fw.pk).modelo
                self.assertEqual(nuevo.nombre, 'FortiGate 200F')
                self.assertIn('el modelo «Fortinet FortiGate 200F».', resumen.texto())
                self.assertNotIn('su código está en', resumen.texto())
        # con el FortiGate del catálogo escrito de otra forma, ese (no hay duda con el FortiAnalyzer)
        Maquina.objects.filter(pk=self.fw.pk).update(modelo=a_mano)
        Modelo.objects.exclude(pk=a_mano.pk).delete()
        Modelo.objects.create(fabricante=self.fortinet, nombre='FortiAnalyzer 200F')
        suyo = Modelo.objects.create(fabricante=self.fortinet, nombre='FortiGate-200F (FG-200F)')
        resumen = self.aplica(sistema(fortigate())[0])
        self.assertEqual((Maquina.objects.get(pk=self.fw.pk).modelo, resumen.altas), (suyo, ''))

    def test_una_pa_vm_no_es_la_de_una_licencia(self):
        """Lo leído «PA-VM» no dice su licencia: no es el «PA-VM-300» del catálogo, aunque sea el único."""
        Modelo.objects.create(fabricante=self.palo, nombre='PA-VM-300')
        self.aplica(L.Sistema(nombre='fw-sede', objeto=PALO_ALTO, fabricante='Palo Alto Networks', modelo='PA-VM'))
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).modelo.nombre, 'PA-VM')

    def test_si_lo_llevan_varios_no_se_sabe_cual(self):
        """Con el código en varios modelos del fabricante, no se sabe cuál es: la máquina se queda con el suyo, no se da
        de alta otro y la orden lo dice; con el nombre leído en el part number de uno, ese."""
        from .aplica import simula_sistema
        corto = Modelo.objects.create(fabricante=self.fortinet, nombre='61F')
        Modelo.objects.create(fabricante=self.fortinet, nombre='FGT 61F (delegaciones)')
        a_mano = Modelo.objects.create(fabricante=self.fortinet, nombre='Cortafuegos pequeño')
        Maquina.objects.filter(pk=self.fw.pk).update(modelo=a_mano)
        resumen = self.aplica(self.fgt_61f())
        self.assertEqual((Maquina.objects.get(pk=self.fw.pk).modelo, Modelo.objects.count()), (a_mano, 3))
        self.assertIn('No se da de alta el modelo «FortiGate 61F» ni cambia el de la máquina: su código está en '
                      '«Fortinet 61F» y «Fortinet FGT 61F (delegaciones)»; pon «FortiGate 61F» de part number del que '
                      'es.', resumen.texto())
        self.assertIn('No se daría de alta el modelo «FortiGate 61F»',
                      simula_sistema(Maquina.objects.get(pk=self.fw.pk), self.fgt_61f(), de_red=True))
        Modelo.objects.filter(pk=corto.pk).update(part_number='FortiGate 61F')
        self.aplica(self.fgt_61f())
        self.assertEqual(Maquina.objects.get(pk=self.fw.pk).modelo, corto)


@override_settings(SECURE_SSL_REDIRECT=False)
class LaVersionEnLaLista(TestCase):
    """La lista de máquinas (su columna «Sistema operativo», la del firmware de los equipos de red) y su ficha dicen la
    versión exacta leída, no la rama."""

    def test_la_lista_y_la_ficha(self):
        from django.contrib.auth import get_user_model
        from django.urls import reverse
        self.client.force_login(get_user_model().objects.create_superuser('admin', '', None))
        fw = Maquina.objects.create(nombre='fw-sede', categoria=CategoriaMaquina.objects.get(nombre='Firewall'))
        rama = SistemaOperativo.objects.create(nombre='FortiOS 7.4', familia='firmware')
        Maquina.objects.filter(pk=fw.pk).update(sistema_operativo=rama)
        leido = equipo(FORTIGATE_200F, propio={F.FN_SERIE: SERIE, F.FG_VERSION: b'v7.4.11,build2878,250101 (GA.M)'})
        aplica_lectura(Maquina.objects.get(pk=fw.pk), L.Lectura(sistema=sistema(leido)[0]), timezone.now())
        for url in (reverse('maquinas:maquina_lista'), Maquina.objects.get(pk=fw.pk).get_absolute_url()):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), 'FortiOS 7.4.11')
