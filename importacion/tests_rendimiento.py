"""
Exportar sin una consulta por celda (cada app prueba que las de sus listas no crecen con las filas) y lo que eso
arregló: las licencias y las aplicaciones no se podían exportar (sus columnas «Asignada a personas», «Asignada a
máquinas» y «Desplegada en» son lo que apunta a ellas desde otra tabla), y ahora lo exportado se vuelve a importar.
Al revisar un fichero, lo que se busca en los catálogos (categoría, fabricante, modelo, ubicación, etiquetas) y los
campos personalizados se leen una vez, no en cada fila; y la descarga de todas las plantillas calcula cada lista
desplegable una vez.
"""
import csv
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from nucleo.models import CampoPersonalizado
from nucleo.pruebas import ConsultasFijas, PruebaWeb

# lo que se lee una vez por hoja (o por petición) por muchas filas que tenga el fichero
UNA_VEZ = ('maquinas_categoriamaquina', 'maquinas_fabricante', 'maquinas_modelo', 'ubicaciones_ubicacion',
           'nucleo_etiqueta', 'nucleo_campopersonalizado')


class Exportar(PruebaWeb):
    def exporta(self, lista):
        r = self.abre(reverse(f'{lista}_exportar') + '?formato=csv')
        return list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';')), r

    def test_licencias_con_a_quien_estan_asignadas(self):
        filas, _ = self.exporta('licencias:licencia')
        por_producto = {f['Producto *']: f for f in filas}
        asignadas = {p: (f['Asignada a personas'], f['Asignada a máquinas']) for p, f in por_producto.items()}
        self.assertEqual(asignadas[self.d.licencia_pronto.producto], ('lucia.pruebas', 'OFICINAPC042'))
        self.assertEqual(asignadas['FortiGuard UTP'], ('', 'srv-web'))
        self.assertEqual(asignadas['Visio 2021'], ('', ''))

    def test_aplicaciones_con_sus_servidores(self):
        filas, _ = self.exporta('aplicaciones:aplicacion')
        por_nombre = {f['Nombre *']: f for f in filas}
        self.assertEqual((por_nombre['WIKI']['Desplegada en'], por_nombre['WIKI']['Responsable técnico']),
                         ('srv-web', 'lucia.pruebas'))
        self.assertEqual((por_nombre['PORTAL']['Desplegada en'], por_nombre['PORTAL']['Depende de']), ('', 'WIKI'))

    def test_lo_exportado_se_vuelve_a_importar(self):
        for lista, plantilla in (('licencias:licencia', 'licencias'), ('aplicaciones:aplicacion', 'aplicaciones')):
            with self.subTest(plantilla=plantilla):
                _, r = self.exporta(lista)
                subida = self.client.post(reverse('importacion:subir'), {
                    'fichero': SimpleUploadedFile(f'{plantilla}.csv', r.content), 'plantilla': plantilla})
                analisis = self.abre(subida['Location']).context['analisis']
                filas = analisis.hojas[0].filas
                self.assertTrue(filas)
                self.assertEqual({f.estado for f in filas}, {'existe'}, [f.errores for f in filas])


class Revisar(PruebaWeb):
    def setUp(self):
        super().setUp()
        # un campo personalizado en cada tabla: cada fila lo lleva
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Extensión')
        CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Centro de coste')
        self.abre(reverse('importacion:inicio'))        # la primera página crea los Ajustes (y relee lo demás)

    def revisa(self, plantilla, cabecera, fila, filas):
        """Las consultas a los catálogos y a los campos personalizados al revisar un CSV de `filas` filas (todas con
        el mismo modelo, la misma ubicación y la misma etiqueta)."""
        texto = cabecera + '\r\n' + ''.join(fila.format(i=i) + '\r\n' for i in range(filas))
        subida = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile(f'{plantilla}.csv', texto.encode('utf-8-sig')), 'plantilla': plantilla})
        with CaptureQueriesContext(connection) as capturadas:
            analisis = self.abre(subida['Location']).context['analisis']
        self.revisadas = analisis.hojas[0].filas
        self.assertEqual({f.estado for f in self.revisadas}, {'nueva'}, [f.errores for f in self.revisadas])
        # las búsquedas por nombre (no cuenta el «existe» de cada clave ajena: lo comprueba full_clean(), como en la web)
        return sum(1 for q in capturadas.captured_queries
                   if any(f'"{t}"' in q['sql'] for t in UNA_VEZ) and ' AS "a" FROM ' not in q['sql'])

    def test_catalogos_y_campos_personalizados_una_vez(self):
        casos = (('maquinas', 'Nombre *;Categoría;Fabricante;Modelo;Ubicación;Etiquetas;Extensión',
                  f'PC-NUEVO-{{i}};Sobremesa;{self.d.dell};{self.d.modelo_pc.nombre};CPD;Informática;{{i}}'),
                 ('sedes', 'Nombre *;Centro de coste', 'Sede nueva {i};CC-{i}'))      # una plantilla automática
        for plantilla, cabecera, fila in casos:
            with self.subTest(plantilla=plantilla):
                self.assertEqual(self.revisa(plantilla, cabecera, fila, 4), self.revisa(plantilla, cabecera, fila, 12))

    def test_el_campo_personalizado_se_lee_de_cada_fila(self):
        self.revisa('maquinas', 'Nombre *;Extensión', 'PC-NUEVO-{i};{i}', 3)
        self.assertEqual([f.datos['objeto'].campos_extra for f in self.revisadas],
                         [{'extension': '0'}, {'extension': '1'}, {'extension': '2'}])


class Plantillas(ConsultasFijas):
    def test_todas_las_plantillas(self):
        def crea(desde, cuantas):
            # campos de lista en máquinas: cada plantilla de categoría lleva su lista desplegable
            for i in range(desde, desde + cuantas):
                CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre=f'Lista {i}', tipo='lista',
                                                  valores='Uno\nDos')
        self.no_crecen([reverse('importacion:plantillas')], crea)
