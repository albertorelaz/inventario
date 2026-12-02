"""
Buscar por el fabricante de la MAC (nucleo/fabricantes.py, prefijos_de): una palabra que está en el nombre de un
fabricante de la lista de prefijos del IEEE (sin tildes ni mayúsculas, un trozo, al menos 4 letras) encuentra lo que
tiene una MAC de cualquiera de sus prefijos: las máquinas (y la lista de cada categoría), el buscador de arriba, las
MACs, las MACs vistas de los switches, los equipos descubiertos y las IPs por su MAC vista. Con varias palabras, cada
una en algún sitio; una palabra de demasiados prefijos no busca por fabricante; las consultas no crecen.

La lista es de mentira, en el formato de la de arp-scan, con fabricantes inventados y MACs administradas localmente
(02:..., 06:..., 0A:..., 0E:...), que no son de ningún fabricante de verdad.
"""
import os
import tempfile

from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from maquinas.models import MAC, Maquina

from . import fabricantes
from .pruebas import ConsultasFijas, PruebaWeb

# Zentrova: tres bloques MA-L y un MA-M dentro del bloque de Quimerix; dentro de su 02A001, un MA-S de otro
LINEAS = [
    '# ieee-oui.txt de mentira',
    '02A001\tZentrova Redes S.A.',
    '02A002\tZentrova Redes S.A.',
    '0EB003\tZENTROVA REDES, S.A.',
    '02A001F00\tPequeña Otra Cía',
    '02C001\tQuimerix Sistemas',
    '02D001\tQuimerix Sistemas',
    '02D0017\tZentrova Redes S.A.',
    '02E001\tIxo',
]
# dos fabricantes con muchos prefijos: uno justo en el máximo y otro con uno más
LINEAS += [f'0A{i:04X}\tJusta Telecom' for i in range(fabricantes.MAX_PREFIJOS_FABRICANTE)]
LINEAS += [f'06{i:04X}\tProlífica Telecom' for i in range(fabricantes.MAX_PREFIJOS_FABRICANTE + 1)]


def _fichero_oui():
    ruta = os.path.join(tempfile.mkdtemp(), 'ieee-oui.txt')
    with open(ruta, 'w', encoding='utf-8') as f:
        f.write('\n'.join(LINEAS) + '\n')
    return ruta


OUI = _fichero_oui()


def con_mac(d, nombre, mac, categoria='Firewall', **campos):
    maquina = Maquina.objects.create(nombre=nombre, categoria=d.categorias[categoria], sede=d.sede, **campos)
    MAC.objects.create(direccion=mac, maquina=maquina)
    return maquina


@override_settings(INVENTARIO_OUI=OUI)
class PrefijosDeUnFabricante(SimpleTestCase):
    def test_todos_sus_prefijos_sin_tildes_ni_mayusculas(self):
        for palabra in ('zentrova', 'ZENTROVA', 'Zéntrova', 'entrov', 'zentrova redes'):
            with self.subTest(palabra):
                suyos, de_otros = fabricantes.prefijos_de(palabra)
                self.assertEqual(suyos, ('02a001', '02a002', '02d0017', '0eb003'))
                # el bloque pequeño de otro dentro del suyo no es suyo: manda el prefijo más largo
                self.assertEqual(de_otros, ('02a001f00',))
        self.assertEqual(fabricantes.prefijos_de('pequena'), (('02a001f00',), ()))
        self.assertEqual(fabricantes.prefijos_de('quimerix'), (('02c001', '02d001'), ('02d0017',)))

    def test_corta_o_de_nadie(self):
        for palabra in ('ixo', 'zen', '40', '02a0', '', None, 'nadie-se-llama-asi'):
            with self.subTest(palabra):
                self.assertIsNone(fabricantes.prefijos_de(palabra))

    def test_el_maximo_de_prefijos(self):
        self.assertEqual(len(fabricantes.prefijos_de('justa')[0]), fabricantes.MAX_PREFIJOS_FABRICANTE)
        self.assertIsNone(fabricantes.prefijos_de('prolifica'))
        self.assertIsNone(fabricantes.prefijos_de('telecom'))       # las dos juntas, tampoco

    def test_se_calcula_una_vez(self):
        fabricantes.prefijos_de('zentrova')
        antes = fabricantes._prefijos_de.cache_info().hits
        fabricantes.prefijos_de('Zentrova')
        self.assertEqual(fabricantes._prefijos_de.cache_info().hits, antes + 1)


@override_settings(INVENTARIO_OUI=OUI)
class BuscarPorFabricante(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.perimetro = con_mac(d, 'perimetro-40', '02:a0:01:00:00:01')
        cls.nucleo = con_mac(d, 'nucleo-sw', '0e:b0:03:00:00:02', categoria='Servidor')
        cls.acceso = con_mac(d, 'acceso-mam', '02:d0:01:70:00:05')          # el MA-M de Zentrova
        cls.otro = con_mac(d, 'otro-01', '02:c0:01:00:00:03')               # de Quimerix
        cls.pequena = con_mac(d, 'otra-pequena', '02:a0:01:f0:00:04')       # el MA-S de otro dentro de Zentrova
        cls.justa = con_mac(d, 'justa-01', '0a:01:2b:00:00:06')
        cls.prolifica = con_mac(d, 'muchas-01', '06:00:01:00:00:07')
        # otra MAC en la misma máquina: sale una vez
        MAC.objects.create(direccion='02:a0:02:00:00:08', maquina=cls.perimetro)

    def encontradas(self, q, lista='maquinas:maquina_lista', **filtros):
        r = self.abre(reverse(lista), data={'q': q, **filtros})
        return sorted(str(fila.record) for fila in r.context['table'].paginated_rows)

    def test_maquinas_con_una_mac_de_cualquiera_de_sus_prefijos(self):
        zentrova = ['acceso-mam', 'nucleo-sw', 'perimetro-40']
        for q in ('zentrova', 'ZÉNTROVA', 'trova', 'zentrova redes'):
            with self.subTest(q=q):
                self.assertEqual(self.encontradas(q), zentrova)
        self.assertEqual(self.encontradas('quimerix'), ['otro-01'])
        self.assertEqual(self.encontradas('pequeña'), ['otra-pequena'])
        # la lista de una categoría (la del menú) y con los demás filtros
        self.assertEqual(self.encontradas('zentrova', categoria_nombre='Firewall'), ['acceso-mam', 'perimetro-40'])
        self.assertEqual(self.encontradas('zentrova', categoria=self.d.categorias['Servidor'].pk), ['nucleo-sw'])

    def test_varias_palabras_cada_una_en_algun_sitio(self):
        self.assertEqual(self.encontradas('zentrova 40'), ['perimetro-40'])
        self.assertEqual(self.encontradas('40 zentrova'), ['perimetro-40'])
        self.assertEqual(self.encontradas('zentrova sw'), ['nucleo-sw'])
        self.assertEqual(self.encontradas('zentrova quimerix'), [])

    def test_palabra_corta_no_busca_por_fabricante(self):
        # «Ixo» es un fabricante, pero con 3 letras estaría en cientos de nombres
        con_mac(self.d, 'equipo-1', '02:e0:01:00:00:09')
        self.assertEqual(self.encontradas('ixo'), [])
        self.assertEqual(self.encontradas('zent'), ['acceso-mam', 'nucleo-sw', 'perimetro-40'])
        self.assertEqual(self.encontradas('zen'), [])

    def test_el_maximo_de_prefijos(self):
        self.assertEqual(self.encontradas('justa'), ['justa-01'])
        # con más prefijos que el máximo, la palabra se busca solo en lo demás
        self.assertEqual(self.encontradas('prolifica'), [])
        self.assertEqual(self.encontradas('muchas'), ['muchas-01'])

    def test_buscador_de_arriba(self):
        for q in ('zentrova', 'Zentrova Redes'):
            with self.subTest(q=q):
                r = self.abre(reverse('buscar'), data={'q': q})
                for nombre in ('perimetro-40', 'nucleo-sw', 'acceso-mam'):
                    self.assertContains(r, nombre)
                for nombre in ('otro-01', 'otra-pequena'):
                    self.assertNotContains(r, nombre)
        self.assertNotContains(self.abre(reverse('buscar'), data={'q': 'prolifica'}), 'muchas-01')

    def test_lista_de_macs(self):
        macs = self.encontradas('zentrova', lista='maquinas:mac_lista')
        self.assertEqual(macs, ['02:A0:01:00:00:01', '02:A0:02:00:00:08', '02:D0:01:70:00:05', '0E:B0:03:00:00:02'])
        self.assertEqual(self.encontradas('zentrova 40', lista='maquinas:mac_lista'),
                         ['02:A0:01:00:00:01', '02:A0:02:00:00:08'])

    def test_macs_vistas_equipos_descubiertos_e_ips(self):
        from conexiones.models import MacVista
        from descubrimiento.models import EquipoDescubierto
        vista = MacVista.objects.create(switch=self.d.esxi, mac='02:a0:02:00:00:0a', vlan=1)
        MacVista.objects.create(switch=self.d.esxi, mac='02:c0:01:00:00:0b', vlan=1)
        descubierto = EquipoDescubierto.objects.create(mac='0e:b0:03:00:00:0c', fuente='escaner')
        EquipoDescubierto.objects.create(mac='02:c0:01:00:00:0d', fuente='escaner')
        self.d.ip_revisar.mac_vista = '02:d0:01:70:00:0e'
        self.d.ip_revisar.save()
        for lista, esperado in (('conexiones:macvista_lista', vista),
                                ('descubrimiento:equipodescubierto_lista', descubierto),
                                ('red:direccionip_lista', self.d.ip_revisar)):
            with self.subTest(lista):
                r = self.abre(reverse(lista), data={'q': 'zentrova'})
                self.assertEqual([f.record.pk for f in r.context['table'].paginated_rows], [esperado.pk])


@override_settings(INVENTARIO_OUI=OUI)
class ConsultasAlBuscarPorFabricante(ConsultasFijas):
    def test_no_crecen(self):
        def crea(desde, hasta):
            for i in range(desde, hasta):
                con_mac(self.d, f'zen-{i}', f'02:a0:02:10:00:{i:02x}')
        urls = [reverse('maquinas:maquina_lista') + '?q=zentrova', reverse('maquinas:mac_lista') + '?q=zentrova',
                reverse('maquinas:maquina_lista') + '?q=zentrova+zen&categoria_nombre=Firewall']
        self.no_crecen(urls, crea)
        # leer la lista de prefijos no va a la base de datos: las mismas consultas que buscar otra palabra
        self.assertEqual(self.consultas(reverse('maquinas:maquina_lista') + '?q=zentrova'),
                         self.consultas(reverse('maquinas:maquina_lista') + '?q=zen-'))
