"""
La línea de los filtros de las listas (nucleo/inc/lista_tarjeta.html): «Buscar», el botón «Búsqueda avanzada» que
despliega el resto (plegados salvo que haya alguno puesto, y dice cuántos) y «Exportar» lo que se ve, todo en un
formulario. Los filtros por un objeto concreto, como chips encima de la tabla. «Exportar» lleva «Buscar» y los
filtros. Debajo, la tabla compacta: una línea por fila.
"""
import csv
import io
import re
from urllib.parse import parse_qs, urlparse

from django.urls import reverse

from .pruebas import PruebaWeb


class BarraDeFiltros(PruebaWeb):
    LISTA = 'maquinas:maquina_lista'

    def pagina(self, consulta=''):
        r = self.abre(reverse(self.LISTA) + consulta)
        return r, r.content.decode()

    def formulario(self, html):
        formularios = re.findall(r'<form[^>]*class="inv-lista-filtros".*?</form>', html, re.S)
        self.assertEqual(len(formularios), 1)
        return formularios[0]

    def panel(self, html):
        return re.search(r'<div class="collapse[^"]*" id="inv-mas-filtros">', html).group(0)

    def contador(self, html):
        return re.search(r'<span[^>]*data-inv-filtros-activos[^>]*>(\d+)</span>', html)

    def test_una_linea_buscar_filtros_y_exportar_en_un_formulario(self):
        r, html = self.pagina()
        formulario = self.formulario(html)
        linea = formulario.split('class="inv-barra-filtros"')[1].split('id="inv-mas-filtros"')[0]
        # en la línea: Buscar, el botón del panel y Exportar (Excel y CSV)
        self.assertIn('name="q"', linea)
        self.assertIn('data-bs-toggle="collapse" data-bs-target="#inv-mas-filtros"', linea)
        self.assertIn('data-inv-exportar="xlsx"', linea)
        self.assertIn('data-inv-exportar="csv"', linea)
        # los demás filtros, en el panel y plegado
        self.assertIn('name="categoria"', formulario.split('id="inv-mas-filtros"')[1])
        self.assertNotIn('show', self.panel(html))
        self.assertIn('aria-expanded="false"', linea)
        self.assertIn(' hidden>0</span>', linea)                # sin ninguno puesto, el contador no se ve
        # «Exportar» solo una vez en la página: en la línea, no arriba con «Importar» y «Añadir»
        self.assertEqual(html.count('ti-table-export'), 1)
        # htmx: al cambiar un filtro pide solo la tabla
        self.assertIn('hx-target="#tabla"', formulario)
        # sin código en la página (Content-Security-Policy)
        self.assertNotRegex(formulario, r'\son[a-z]+=|<script|style=')

    def test_el_boton_dice_busqueda_avanzada(self):
        servidor = self.d.categorias['Servidor'].pk
        for consulta in ('', f'?categoria={servidor}'):
            with self.subTest(consulta=consulta):
                _, html = self.pagina(consulta)
                boton = re.search(r'<button[^>]*inv-boton-filtros.*?</button>', html, re.S).group(0)
                self.assertIn('>Búsqueda avanzada</span>', boton)
                self.assertIn('>Avanzada</span>', boton)            # en el móvil, más corto
                self.assertNotIn('> Filtros', boton)
                self.assertIn('data-inv-filtros-activos', boton)     # con su contador
        # también la lista de la pestaña de una ficha (nucleo/pestana_lista.html)
        html = self.abre(reverse('red:segmento_ips', args=[self.d.segmento.pk])).content.decode()
        self.assertIn('Búsqueda avanzada', html)

    def test_la_tabla_es_compacta(self):
        servidor = self.d.categorias['Servidor'].pk
        paginas = [self.pagina(f'?categoria={servidor}')[1],
                   # también la de la pestaña de una ficha (nucleo/pestana_lista.html)
                   self.abre(reverse('red:segmento_ips', args=[self.d.segmento.pk])).content.decode()]
        for html in paginas:
            tabla = re.search(r'<table[^>]*>', html.split('id="tabla"')[1]).group(0)
            self.assertIn('table-sm', tabla)
            self.assertIn('inv-tabla-compacta', tabla)
            self.assertIn('class="inv-resultados', html)

    def test_buscar_no_despliega_el_panel(self):
        _, html = self.pagina('?q=srv')
        self.assertNotIn('show', self.panel(html))
        self.assertIn('value="srv"', self.formulario(html))

    def test_con_un_filtro_puesto_el_panel_se_ve_y_dice_cuantos(self):
        servidor = self.d.categorias['Servidor'].pk
        _, html = self.pagina(f'?q=srv&categoria={servidor}&tipo=virtual&sede=')
        self.assertIn('show', self.panel(html))
        self.assertIn('aria-expanded="true"', self.formulario(html))
        self.assertEqual(self.contador(html).group(1), '2')
        self.assertNotIn(' hidden>2', html)
        # uno de varias opciones (las etiquetas) también cuenta
        _, html = self.pagina(f'?etiquetas={self.d.etiqueta.pk}')
        self.assertIn('show', self.panel(html))
        self.assertEqual(self.contador(html).group(1), '1')

    def test_los_ocultos_van_como_chip_y_no_despliegan(self):
        _, html = self.pagina('?categoria_nombre=Servidor')
        formulario = self.formulario(html)
        self.assertIn('type="hidden" name="categoria_nombre" value="Servidor"', formulario)
        self.assertNotIn('show', self.panel(html))
        tabla = html.split('id="tabla"')[1]
        self.assertIn('Categoría: Servidor', tabla.split('resultado')[0])     # el chip, encima de la tabla

    def test_exportar_lleva_buscar_y_los_filtros(self):
        servidor = self.d.categorias['Servidor'].pk
        r, html = self.pagina(f'?q=srv&categoria={servidor}&page=1')
        url = r.context['url_exportar']
        consulta = parse_qs(urlparse(url).query)
        self.assertEqual(consulta['q'], ['srv'])
        self.assertEqual(consulta['categoria'], [str(servidor)])
        self.assertNotIn('page', consulta)
        self.assertIn(f'href="{url.replace("&", "&amp;")}formato=xlsx"', html)
        # y lo exportado, solo lo que se ve
        visibles = {f.record.nombre for f in r.context['table'].paginated_rows}
        self.assertTrue(visibles)
        texto = self.abre(url + 'formato=csv').content.decode('utf-8-sig')
        exportadas = {f['Nombre *'] for f in csv.DictReader(io.StringIO(texto), delimiter=';')}
        self.assertEqual(exportadas, visibles)
        todas = self.abre(reverse('maquinas:maquina_exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.assertGreater(len(list(csv.DictReader(io.StringIO(todas), delimiter=';'))), len(exportadas))

    def test_otras_listas_con_la_misma_linea(self):
        for lista in ('red:direccionip_lista', 'personas:contacto_lista', 'aplicaciones:aplicacion_lista',
                      'licencias:licencia_lista', 'certificados:certificado_lista', 'perifericos:periferico_lista',
                      'ubicaciones:sede_lista'):
            with self.subTest(lista=lista):
                html = self.abre(reverse(lista)).content.decode()
                formulario = self.formulario(html)
                self.assertIn('name="q"', formulario)
                self.assertIn('data-inv-exportar="xlsx"', formulario)

    def test_la_pestana_de_una_ficha_exporta_con_lo_que_fija(self):
        segmento = self.d.segmento
        r = self.abre(reverse('red:segmento_ips', args=[segmento.pk]) + '?estado=candidata')
        html = r.content.decode()
        self.assertEqual(r.context['exportar_fijos'], f'segmento={segmento.pk}')
        self.assertIn(f'data-inv-exportar-fijos="segmento={segmento.pk}"', self.formulario(html))
        self.assertNotIn('name="segmento"', self.formulario(html))
        self.assertIn('show', self.panel(html))                  # el estado está puesto
