"""
«Buscar» en la lista de máquinas: también por su modelo, el fabricante del modelo, su categoría, su proveedor, sus IPs
y sus MACs; cada palabra en algún sitio («bastionix 100»). Sin máquinas repetidas (una con dos IPs que se encuentran
sale una vez) y con las mismas consultas aunque haya más máquinas. Exportar esa búsqueda da solo esas máquinas.
Todo inventado: fabricantes, modelos, proveedores, IPs privadas y MACs 02:...
"""
import csv
import io
import ipaddress

from django.urls import reverse
from openpyxl import load_workbook

from nucleo.models import Proveedor
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from red.models import DireccionIP

from .filtros import MaquinaFiltro
from .models import MAC, Fabricante, Maquina, Modelo


def crea_cortafuegos(d, nombre, i, fabricante=None, proveedor=None):
    """Un cortafuegos del modelo BX-100F de «Bastiónix» con dos IPs (10.20.1.2<i>0, 10.20.1.2<i>1) y dos MACs."""
    fabricante = fabricante or Fabricante.objects.get_or_create(nombre='Bastiónix')[0]
    modelo = Modelo.objects.get_or_create(fabricante=fabricante, nombre='BX-100F',
                                          defaults={'part_number': 'BX100F-K9'})[0]
    maquina = Maquina.objects.create(nombre=nombre, categoria=d.categorias['Firewall'], modelo=modelo, sede=d.sede,
                                     proveedor=proveedor)
    for n in (0, 1):
        ip = DireccionIP.objects.create(direccion=ipaddress.ip_interface(f'10.20.1.{200 + i * 2 + n}/23'),
                                        maquina=maquina)
        MAC.objects.create(direccion=f'02:00:77:00:{i:02x}:{n:02x}', maquina=maquina)
    maquina.ip_principal = ip
    maquina.save()
    return maquina


class BuscarMaquinas(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.distribuidor = Proveedor.objects.create(nombre='Redes Imaginarias S.L.')
        cls.fw = crea_cortafuegos(cls.d, 'perimetro-oficina', 1, proveedor=cls.distribuidor)

    def encontradas(self, q, **filtros):
        """Los nombres de las máquinas que encuentra la lista (en su orden, con repetidas si las hubiera)."""
        r = self.abre(reverse('maquinas:maquina_lista') + '?' + '&'.join(
            [f'q={q}', *(f'{k}={v}' for k, v in filtros.items())]))
        return [fila.record.nombre for fila in r.context['table'].paginated_rows]

    def test_por_modelo_fabricante_categoria_y_proveedor(self):
        for q in ('BX-100', 'bx100f-k9', 'bastionix', 'BASTIÓNIX', 'firewall', 'imaginarias'):
            with self.subTest(q=q):
                self.assertIn('perimetro-oficina', self.encontradas(q))
        self.assertEqual(self.encontradas('bastionix'), ['perimetro-oficina'])

    def test_por_ip_y_por_mac_sin_repetir_la_maquina(self):
        # las dos IPs (10.20.1.202 y .203) y las dos MACs empiezan o contienen lo buscado: sale una vez
        for q in ('10.20.1.20', '02:00:77:00:01', '02-00-77-00-01', '0200.7700.01', '020077000100'):
            with self.subTest(q=q):
                self.assertEqual(self.encontradas(q), ['perimetro-oficina'])
        # la IP, por el principio (no un trozo de en medio)
        self.assertNotIn('perimetro-oficina', self.encontradas('20.1.202'))

    def test_una_palabra_corta_no_busca_en_las_macs(self):
        # «7700» está en sus MACs (02:00:77:00:...), pero sin separadores hacen falta 6 cifras: si no, «2024» o «cafe»
        # encontrarían cualquier máquina con eso en su MAC
        self.assertNotIn('perimetro-oficina', self.encontradas('7700'))
        self.assertIn('perimetro-oficina', self.encontradas('77:00'))

    def test_varias_palabras_todas_en_algun_sitio(self):
        self.assertEqual(self.encontradas('bastionix 100'), ['perimetro-oficina'])
        self.assertEqual(self.encontradas('100 bastionix'), ['perimetro-oficina'])
        self.assertEqual(self.encontradas('oficina  firewall 10.20.1.202'), ['perimetro-oficina'])
        self.assertEqual(self.encontradas('bastionix 999'), [])
        self.assertEqual(self.encontradas('bastionix esxi01'), [])

    def test_con_los_demas_filtros(self):
        firewall = self.d.categorias['Firewall'].pk
        self.assertEqual(self.encontradas('bastionix', categoria=firewall), ['perimetro-oficina'])
        self.assertEqual(self.encontradas('bastionix', categoria=self.d.categorias['Servidor'].pk), [])
        self.assertEqual(self.encontradas('bastionix', categoria_nombre='Firewall'), ['perimetro-oficina'])

    def test_sin_distinct(self):
        # por claves ajenas (modelo, fabricante...) no se repite nada y las IPs y MACs van con Exists: sin DISTINCT
        filtro = MaquinaFiltro({'q': 'bastionix 10.20.1.20'}, queryset=Maquina.objects.all())
        self.assertFalse(filtro.busqueda_repite_filas())
        self.assertFalse(filtro.qs.query.distinct)
        self.assertEqual([m.nombre for m in filtro.qs], ['perimetro-oficina'])

    def test_exportar_la_busqueda(self):
        crea_cortafuegos(self.d, 'perimetro-almacen', 2)
        exportar = reverse('maquinas:maquina_exportar')
        r = self.abre(f'{exportar}?q=bastionix+oficina&categoria={self.d.categorias["Firewall"].pk}&formato=csv')
        filas = list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))
        self.assertEqual([f['Nombre *'] for f in filas], ['perimetro-oficina'])
        self.assertEqual(filas[0]['Fabricante'], 'Bastiónix')
        r = self.abre(f'{exportar}?q=bastionix&formato=xlsx')
        hoja = load_workbook(io.BytesIO(r.content))['Máquinas']
        cabeceras = [c.value for c in hoja[1]]
        nombres = [dict(zip(cabeceras, f))['Nombre *'] for f in hoja.iter_rows(min_row=2, values_only=True)]
        self.assertEqual(sorted(nombres), ['perimetro-almacen', 'perimetro-oficina'])


class BuscarOtrasListas(PruebaWeb):
    def encontrados(self, lista, q):
        r = self.abre(reverse(lista) + f'?q={q}')
        return [fila.record for fila in r.context['table'].paginated_rows]

    def test_perifericos_por_modelo_fabricante_tipo_y_varias_palabras(self):
        monitor = self.d.modelo_monitor
        for q in (monitor.nombre, monitor.fabricante.nombre, 'monitor', f'{monitor.fabricante.nombre} monitor'):
            with self.subTest(q=q):
                encontrados = self.encontrados('perifericos:periferico_lista', q)
                self.assertTrue(encontrados)
                self.assertTrue(all(p.modelo_id == monitor.pk or p.tipo.nombre == 'Monitor' for p in encontrados))
                self.assertEqual(len(encontrados), len(set(encontrados)))

    def test_ips_por_el_nombre_de_su_maquina(self):
        fw = crea_cortafuegos(self.d, 'perimetro-oficina', 1)
        ips = self.encontrados('red:direccionip_lista', 'perimetro')
        self.assertEqual(sorted(str(ip.direccion.ip) for ip in ips), ['10.20.1.202', '10.20.1.203'])
        self.assertTrue(all(ip.maquina_id == fw.pk for ip in ips))
        # y por varias palabras: el principio de la IP y el nombre de la máquina
        ips = self.encontrados('red:direccionip_lista', '10.20.1.203 perimetro')
        self.assertEqual([str(ip.direccion.ip) for ip in ips], ['10.20.1.203'])


class ConsultasAlBuscar(ConsultasFijas):
    def test_buscar_por_modelo_ip_y_mac_no_crece(self):
        fabricante = Fabricante.objects.create(nombre='Bastiónix')

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                crea_cortafuegos(self.d, f'perimetro-{i:02d}', i, fabricante=fabricante)
        lista, exportar = reverse('maquinas:maquina_lista'), reverse('maquinas:maquina_exportar')
        self.no_crecen([f'{lista}?q=bastionix', f'{lista}?q=10.20.1.2', f'{lista}?q=02:00:77',
                        f'{lista}?q=bastionix+bx-100f+perimetro', f'{exportar}?q=bastionix+02:00:77&formato=csv'], crea)
        # y cada máquina, una vez: 12 cortafuegos con dos IPs y dos MACs cada uno
        r = self.abre(f'{lista}?q=02:00:77&per_page=100')
        nombres = [f.record.nombre for f in r.context['table'].paginated_rows]
        self.assertEqual(len(nombres), 3 * self.N)
        self.assertEqual(len(nombres), len(set(nombres)))
