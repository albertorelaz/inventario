"""
Lo propio de algunos fabricantes en la lectura del sistema (fabricantes.py): los Fortinet (FortiGate y FortiWeb) que no
dan ENTITY-MIB, o la dan sin la clase del chasis, y los Palo Alto. Con tablas de mentira (cliente.FuenteFija): los
números de serie, los nombres y las IPs son inventados; los sysObjectID y las OIDs, los de las MIBs de cada fabricante.
"""
import asyncio

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from maquinas.models import CategoriaMaquina, Fabricante, Maquina, Modelo, SistemaOperativo
from nucleo.historial import modelo_eventos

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
    def test_uno_sin_familia_no_pregunta_nada_mas(self):
        fuente = Contada({})
        fuente.datos = switch_qbridge().datos
        s, _ = sistema(fuente)
        self.assertEqual(datos(s), ('HP', 'EJ-2400', 'SN-EJ-0001', '16.10', 0))
        self.assertEqual(len(fuente.gets), 1)
        s, _ = sistema(equipo('1.3.6.1.4.1.8072.3.2.10'))
        self.assertEqual(datos(s), ('Net-SNMP', '', '', '', 0))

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
        cls.fortios = SistemaOperativo.objects.create(nombre='FortiOS 7.2', familia='firmware', fabricante=cls.fortinet)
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
        self.assertEqual(resumen.datos, ['sistema operativo', 'modelo', 'nº de serie'])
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
