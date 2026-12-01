"""
Pruebas de la hoja «Periféricos»:

- una sola hoja con el tipo en su columna, en «Solo altas» y en «Altas y cambios», con varios tipos;
- las hojas de antes, una por tipo (Monitores, Cámaras, Micrófonos, Otros periféricos: plantillas.HojaAntigua), que
  ponen su tipo, también dos en el mismo libro, y lo que dice la revisión de ellas; lectura.por_hoja;
- un tipo que no existe, uno que no es el de la hoja y el tipo fijo de una lista filtrada;
- los campos personalizados de un tipo (automaticas.columnas_extra con CAMPOS_DE_TIPO y ReglaPeriferico.extras);
- la Sede, que no se guarda, y la Ubicación por su ruta (ubicaciones.rutas), con las piezas comunes de las plantillas:
  excel.ubicaciones(), la rama POR_SU_RUTA de exportar.Valores.de, Valores._sede y lo repetido de exporta_global;
- cómo se reconoce cada fila (su ID, su nº de inventario y, sin él, su nº de serie) y lo exportado vuelve «Ya está»;
- un periférico en una celda: perifericos.busqueda, Periferico.en_celda y Periferico.de_celda.
Las máquinas se crean con el ORM (ninguna hoja de máquinas). Todo con datos inventados.
"""
import io
from dataclasses import replace
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from importacion import excel, exportar, lectura, proceso
from importacion.automaticas import columnas_extra
from importacion.management.commands.exporta_global import _apana
from importacion.plantillas import POR_CLAVE, HojaAntigua, Plantilla, por_clave, todas
from importacion.reglas import texto_id
from importacion.tests import excel_con
from importacion.tests_cambios import Cambios
from importacion.tests_fijos import Fijos
from importacion.valores import Invalido
from importacion.vistas import TIPO_XLSX
from maquinas.models import CategoriaMaquina, Maquina
from nucleo.ajustes import leidos
from nucleo.models import CampoPersonalizado
from ubicaciones.models import Sede, Ubicacion

from . import busqueda
from .models import Periferico, TipoPeriferico

CABECERA = ['Tipo *', 'Nº de inventario', 'Nº de serie', 'Estado', 'Comentarios']


class ConLaHoja(Cambios):
    """Los datos de prueba, con otra sede que tiene una ubicación con la misma ruta que una de la central y una
    ubicación retirada."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.norte = Sede.objects.create(nombre='Sede norte')
        cls.planta = {}
        for sede in (cls.d.sede, cls.norte):
            edificio = Ubicacion.objects.create(sede=sede, nombre='Edificio B')
            cls.planta[sede.nombre] = Ubicacion.objects.create(sede=sede, nombre='Planta 1', padre=edificio)
        cls.sotano = Ubicacion.objects.create(sede=cls.d.sede, nombre='Sótano', estado='retirada')
        cls.microfono = TipoPeriferico.objects.get(nombre='Micrófono')
        cls.otro = TipoPeriferico.objects.get(nombre='Otro')

    def estados(self, analisis, hoja=None):
        return [f.estado for f in self.filas(analisis, hoja)]


class LaHojaDeTodos(ConLaHoja):
    def test_con_varios_tipos_en_los_dos_modos(self):
        hojas = {'Periféricos': [
            CABECERA,
            ['Monitor', 'MON-0100', '', '', 'En recepción'],
            ['cámara', '', 'CAM-0100', 'En almacén', ''],        # sin tildes ni mayúsculas
            ['Micrófono', '', 'MIC-0100', '', ''],
            ['Monitor', 'MON-0001', '', 'Averiado', ''],          # ya está
        ]}
        _, analisis = self.sube(hojas, cambios=False)
        self.assertEqual(self.estados(analisis), ['nueva', 'nueva', 'nueva', 'existe'])
        importacion, analisis = self.sube(hojas)
        self.assertEqual(self.estados(analisis), ['nueva', 'nueva', 'nueva', 'cambia'])
        self.assertEqual(self.cambios(self.filas(analisis)[3]), ['Estado: En uso → Averiado'])
        # la hoja de hoy no dice nada de nombres de antes en la revisión
        self.assertNotContains(self.abre(importacion.get_absolute_url()), 'nombre de antes')
        self.importa(importacion)
        self.assertEqual(sorted(Periferico.objects.filter(comentarios='En recepción').values_list('tipo__nombre',
                                                                                                  flat=True)),
                         ['Monitor'])
        self.assertEqual(Periferico.objects.get(num_serie='CAM-0100').tipo, self.d.tipo_camara)
        self.assertEqual(Periferico.objects.get(num_serie='MIC-0100').tipo, self.microfono)
        self.assertEqual(Periferico.objects.get(pk=self.d.monitor.pk).estado, 'averiado')

    def test_el_tipo_es_obligatorio_en_lo_nuevo(self):
        _, analisis = self.sube({'Periféricos': [['Nº de serie', 'Estado'], ['SIN-TIPO-1', ''],
                                                 [self.d.camara.num_serie, 'Averiado']]})
        nueva, ya = self.filas(analisis)
        self.assertEqual(nueva.errores, ['Tipo: falta: la hoja no tiene esta columna, y es obligatoria en las filas '
                                         'nuevas'])
        self.assertEqual((ya.estado, self.cambios(ya)), ('cambia', ['Estado: En almacén → Averiado']))

    def test_un_tipo_que_no_existe_y_uno_que_no_es_el_de_la_hoja(self):
        _, analisis = self.sube({
            'Periféricos': [CABECERA, ['Impresora 3D', '', 'IMP-1', '', ''], ['camara', '', 'CAM-0101', '', '']],
            'Monitores': [['Tipo', 'Nº de serie'], ['Cámara', 'MON-S-1'], ['monitor', 'MON-S-2'], ['', 'MON-S-3']],
        }, cambios=False)
        no_existe, clave_de_antes = self.filas(analisis, 'Periféricos')
        self.assertEqual(no_existe.errores, ['Tipo: no existe el tipo de periférico «Impresora 3D» (Catálogos → Tipos '
                                             'de periférico)'])
        self.assertEqual(clave_de_antes.estado, 'nueva')         # «camara», como se guardaba antes del catálogo
        otro, igual, vacia = self.filas(analisis, 'Monitores')
        self.assertEqual(otro.errores, ['Tipo: dice «Cámara» y la hoja «Monitores» es la de los de tipo «Monitor»: '
                                        'déjala vacía o pon «Monitor»'])
        self.assertEqual((igual.estado, vacia.estado), ('nueva', 'nueva'))


class LasHojasDeAntes(ConLaHoja):
    def test_las_cuatro_en_el_mismo_libro(self):
        importacion, analisis = self.sube({
            'Monitores': [['Fabricante *', 'Modelo *', 'Nº de inventario', 'Pulgadas'],
                          ['Lenovo', 'ThinkVision T24', 'MON-0200', '27']],
            'Cámaras': [['Nº de serie'], ['CAM-0200']],
            'Micrófonos': [['Nº de serie'], ['MIC-0200']],
            'Otros periféricos': [['Nº de serie', 'Comentarios'], ['DOC-0200', 'Una base de conexión']],
        }, cambios=False)
        self.assertEqual([(h.titulo, h.plantilla.clave, [f.estado for f in h.filas]) for h in analisis.hojas],
                         [('Monitores', 'perifericos', ['nueva']), ('Cámaras', 'perifericos', ['nueva']),
                          ('Micrófonos', 'perifericos', ['nueva']), ('Otros periféricos', 'perifericos', ['nueva'])])
        # ninguna echa de menos la columna Tipo: la pone la hoja
        self.assertEqual([h.hoja.faltan for h in analisis.hojas], [[], [], [], []])
        r = self.abre(importacion.get_absolute_url())
        for hoja, tipo in (('Monitores', 'Monitor'), ('Otros periféricos', 'Otro')):
            self.assertContains(r, f'Hoja con el nombre de antes: se lee como «Periféricos», con Tipo «{tipo}».')
        self.importa(importacion)
        self.assertEqual({p.num_inventario or p.num_serie: p.tipo.nombre
                          for p in Periferico.objects.filter(num_serie__endswith='0200') | Periferico.objects.filter(
                              num_inventario='MON-0200')},
                         {'MON-0200': 'Monitor', 'CAM-0200': 'Cámara', 'MIC-0200': 'Micrófono', 'DOC-0200': 'Otro'})

    def test_una_sola(self):
        _, analisis = self.sube({'Cámaras': [['Nº de serie'], ['CAM-0300']]}, cambios=False)
        fila, = self.filas(analisis, 'Cámaras')
        self.assertEqual((fila.estado, fila.datos['objeto'].tipo), ('nueva', self.d.tipo_camara))
        self.assertEqual(analisis.hojas[0].hoja.lo_que_pone, [('Tipo', 'Cámara')])

    def test_la_de_personas_con_otro_nombre_tambien_lo_dice(self):
        # ninguna plantilla tiene hoy otro nombre de su hoja: uno inventado (personas.tests_plantilla.ConOtrosNombres)
        from importacion import plantillas
        plantillas.por_clave('personas')
        fijas = [replace(p, antes=('Gente',)) if p.clave == 'personas' else p for p in plantillas._FIJAS]
        with mock.patch.object(plantillas, '_FIJAS', fijas):
            importacion, _ = self.sube({'Gente': [['Nombre *', 'Login'], ['Persona Nueva', 'persona.nueva']]},
                                       cambios=False)
            self.assertContains(self.abre(importacion.get_absolute_url()),
                                'Hoja con el nombre de antes: se lee como «Personas».')

    def test_una_categoria_de_maquina_no_las_tapa(self):
        CategoriaMaquina.objects.create(nombre='Monitores', tipo='dispositivo')
        # la hoja de antes de esa categoría (las máquinas van ya en una sola hoja: b-maq) se llama de otra forma
        antiguas = {h.fijos['categoria']: h.nombre for h in por_clave('maquinas').antiguas}
        self.assertEqual(antiguas['Monitores'], 'Monitores (máquinas)')
        self.assertEqual(lectura.por_hoja(todas())['monitores'].modelo, 'perifericos.Periferico')

    def test_por_hoja(self):
        def p(clave, hoja, **extra):
            return Plantilla(clave, hoja, 'Pruebas', '', 'perifericos.Periferico', '', (), **extra)
        hoy = p('hoy', 'Hoy', antes=('Antes',), antiguas=(HojaAntigua('Antigua', {'tipo': 'Monitor'}),))
        otra = p('otra', 'Otra', fijos={'estado': 'en_uso'}, antes=('Hoy',),
                 antiguas=(HojaAntigua('Antes', {'tipo': 'Cámara'}),))
        tercera = p('tercera', 'Antigua')
        mapa = lectura.por_hoja([hoy, otra, tercera])
        # el nombre de hoy gana a uno de antes y a una de antes de otra; una de antes gana a un nombre de antes
        self.assertEqual({k: (v.clave, v.fijos) for k, v in mapa.items()},
                         {'hoy': ('hoy', {}), 'otra': ('otra', {'estado': 'en_uso'}), 'antigua': ('tercera', {}),
                          'antes': ('otra', {'estado': 'en_uso', 'tipo': 'Cámara'})})
        # las de verdad: las cuatro de antes, y la de hoy sin nada fijo
        mapa = lectura.por_hoja(todas())
        self.assertEqual({k: mapa[k].fijos for k in ('monitores', 'camaras', 'microfonos', 'otros perifericos',
                                                     'perifericos')},
                         {'monitores': {'tipo': 'Monitor'}, 'camaras': {'tipo': 'Cámara'},
                          'microfonos': {'tipo': 'Micrófono'}, 'otros perifericos': {'tipo': 'Otro'},
                          'perifericos': {}})
        self.assertEqual(POR_CLAVE['perifericos'].antes, ())         # Plantilla.antes sigue siendo de textos


class DesdeLaListaDeUnTipo(Fijos, ConLaHoja):
    """La lista filtrada por un tipo: el tipo va fijo, también en un CSV sin la columna Tipo."""

    def test_el_boton_importar_y_el_tipo_fijo(self):
        lista = self.abre(reverse('perifericos:periferico_lista') + f'?tipo={self.d.tipo_camara.pk}')
        self.assertIn(f'tipo={self.d.tipo_camara.pk}', lista.context['url_subir'])
        filtros = f'tipo={self.d.tipo_camara.pk}'
        importacion, analisis = self.sube_desde('perifericos', filtros, csv_='Nº de serie;Tipo\r\nCAM-0400;\r\n'
                                                'CAM-0401;Monitor\r\n', plantilla='perifericos')
        nueva, mala = self.filas(analisis)
        self.assertEqual(nueva.estado, 'nueva')
        self.assertEqual(mala.estado, 'error')
        self.assertIn('Tipo: dice «Monitor», y la lista filtrada desde la que se importa pone «Cámara» (valor fijo): '
                      'déjala vacía o pon «Cámara».', mala.errores)
        self.importa(importacion)
        self.assertEqual(Periferico.objects.get(num_serie='CAM-0400').tipo, self.d.tipo_camara)

    def test_un_csv_de_antes_de_monitores(self):
        # sin la columna Tipo: desde la lista de los monitores, el tipo va fijo
        csv_ = 'Fabricante *;Modelo *;Nº de inventario;Pulgadas\r\nLenovo;ThinkVision T24;MON-0402;24\r\n'
        _, analisis = self.sube_desde('perifericos', f'tipo={self.d.tipo_monitor.pk}', csv_=csv_,
                                      plantilla='perifericos')
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.datos['objeto'].tipo), ('nueva', self.d.tipo_monitor))

    def test_desde_la_lista_de_una_ubicacion_tambien_su_sede(self):
        # la ruta sola sería de dos sedes: la lista fija la ubicación con su sede (la columna Sede, que no se guarda)
        planta = self.planta['Sede norte']
        importacion, analisis = self.sube_desde('perifericos', f'ubicacion={planta.pk}',
                                                {'Periféricos': [CABECERA, ['Micrófono', '', 'MIC-0403', '', '']]})
        self.assertEqual(dict(analisis.hojas[0].fijos), {'Ubicación': 'Edificio B / Planta 1', 'Sede': 'Sede norte'})
        self.assertEqual(self.estados(analisis), ['nueva'])
        self.importa(importacion)
        self.assertEqual(Periferico.objects.get(num_serie='MIC-0403').ubicacion, planta)


class CamposDeUnTipo(ConLaHoja):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.marco = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Marco', obligatorio=True,
                                                      tipo_periferico=cls.d.tipo_monitor)
        cls.angulo = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Ángulo', tipo='numero',
                                                       tipo_periferico=cls.d.tipo_camara)
        cls.puesto = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Puesto',
                                                       obligatorio=True)

    def test_la_cabecera(self):
        columnas = {c.titulo: c for c in por_clave('perifericos').columnas}
        # la de todos lleva todos; la de un tipo nunca es obligatoria (lo es en las filas nuevas de su tipo)
        self.assertEqual([(t, columnas[t].obligatoria) for t in ('Marco', 'Ángulo', 'Puesto')],
                         [('Marco', False), ('Ángulo', False), ('Puesto', True)])
        self.assertIn('de los de tipo «Monitor»', columnas['Marco'].ayuda)
        # con el tipo fijo, los suyos y los generales
        camaras = replace(POR_CLAVE['perifericos'], fijos={'tipo': 'cámara'})
        # (con las conexiones de los datos de prueba, como las deja la migración: perifericos.pantalla)
        self.assertEqual([c.titulo for c in columnas_extra(camaras)], ['Conexiones', 'Ángulo', 'Puesto'])
        # uno que se llama como el de otro tipo (de una base de antes: hoy no se deja) lleva su tipo detrás
        CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='marco',
                                          tipo_periferico=self.d.tipo_camara)
        self.assertEqual([c.titulo for c in columnas_extra(POR_CLAVE['perifericos'])],
                         ['Pulgadas', 'Resolución', 'Conexiones', 'Marco (Monitor)', 'Ángulo', 'Puesto',
                          'marco (Cámara)'])
        self.assertEqual([c.titulo for c in columnas_extra(camaras)], ['Conexiones', 'Ángulo', 'Puesto', 'marco'])

    def test_la_hoja_de_maquinas_lleva_los_de_cada_categoria(self):
        """Las máquinas van en una sola hoja con su categoría en una columna (b-maq): lleva los campos de todas, sin
        marcarlos obligatorios en la cabecera; con la categoría fija (una hoja de antes), los suyos y los generales."""
        nucleos = CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Núcleos', obligatorio=True,
                                                    categoria=self.d.categorias['Hipervisor'])
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Activo contable')
        columnas = [c for c in por_clave('maquinas').columnas if c.campo.startswith('extra_')]
        self.assertEqual({c.titulo for c in columnas}, {'Núcleos', 'Activo contable'})
        self.assertFalse(next(c for c in columnas if c.campo == nucleos.nombre_campo).obligatoria)
        campos = {categoria: {c.titulo for c in columnas_extra(replace(POR_CLAVE['maquinas'],
                                                                       fijos={'categoria': categoria}))}
                  for categoria in ('Hipervisor', 'Sobremesa')}
        self.assertEqual(campos, {'Hipervisor': {'Núcleos', 'Activo contable'}, 'Sobremesa': {'Activo contable'}})

    def test_fila_a_fila(self):
        Periferico.objects.filter(pk=self.d.monitor.pk).update(campos_extra={'marco': 'Blanco'})
        importacion, analisis = self.sube({'Periféricos': [
            ['Tipo *', 'Nº de inventario', 'Nº de serie', 'Marco', 'Ángulo', 'Puesto'],
            ['Monitor', 'MON-0500', '', 'Negro', '', 'P-1'],          # con lo suyo
            ['Monitor', 'MON-0501', '', '', '', 'P-2'],               # le falta el de su tipo
            ['Cámara', '', 'CAM-0500', '', '90', 'P-3'],              # no lleva el de los monitores
            ['Cámara', '', 'CAM-0501', 'Gris', '', 'P-4'],            # el de otro tipo
            ['Monitor', 'MON-0001', '', '', '', 'P-5'],               # ya está: vacía no cambia
        ]})
        bien, sin_marco, camara, ajeno, ya = self.filas(analisis)
        self.assertEqual([f.estado for f in (bien, camara, ya)], ['nueva', 'nueva', 'cambia'])
        self.assertEqual(sin_marco.errores, ['Marco: falta (es obligatoria)'])
        self.assertEqual(ajeno.errores, ['Marco: solo es de los de tipo «Monitor»'])
        self.assertEqual(self.cambios(ya), ['Puesto: (vacío) → P-5'])
        importacion, analisis = self.sube({'Periféricos': [
            ['Tipo *', 'Nº de inventario', 'Nº de serie', 'Marco', 'Ángulo', 'Puesto'],
            ['Monitor', 'MON-0500', '', 'Negro', '', 'P-1'], ['Cámara', '', 'CAM-0500', '', '90', 'P-3']]})
        self.importa(importacion)
        self.assertEqual(Periferico.objects.get(num_inventario='MON-0500').campos_extra, {'marco': 'Negro',
                                                                                          'puesto': 'P-1'})
        self.assertEqual(Periferico.objects.get(num_serie='CAM-0500').campos_extra, {'angulo': '90', 'puesto': 'P-3'})

    def test_lo_de_otro_tipo_que_ya_tenia_no_es_un_error(self):
        # lo que entró tal cual (importa_global) y se exporta igual: «Ya está»
        Periferico.objects.filter(pk=self.d.camara.pk).update(campos_extra={'marco': 'Gris', 'puesto': 'P-9'})
        r = self.abre(reverse('perifericos:periferico_exportar') + '?formato=xlsx')
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                datos = {'fichero': SimpleUploadedFile('perifericos.xlsx', r.content, content_type=TIPO_XLSX)}
                if cambios:
                    datos['cambios'] = 'on'
                analisis = self.abre(self.client.post(reverse('importacion:subir'), datos)['Location']).context[
                    'analisis']
                camara = next(f for f in self.filas(analisis) if f.existente == self.d.camara)
                self.assertEqual((camara.estado, camara.errores), ('existe', []))

    def test_tal_cual_en_importa_global(self):
        contenido = excel_con({'Periféricos': [
            ['Tipo *', 'Nº de serie', 'Marco', 'Ángulo', 'Puesto'],
            ['Cámara', 'CAM-0600', 'Gris', '45', ''],                 # el de otro tipo, y sin los obligatorios
            ['Monitor', 'MON-S-600', '', '', '']]})
        with transaction.atomic():
            analisis = proceso.Analisis(contenido, grande=True, solo=['perifericos'])
            self.assertEqual([(f.estado, f.errores) for f in analisis.hojas[0].filas], [('nueva', []), ('nueva', [])])
            self.assertEqual(Periferico.objects.get(num_serie='CAM-0600').campos_extra, {'marco': 'Gris', 'angulo': '45'})
            transaction.set_rollback(True)


class LaUbicacionPorSuRuta(ConLaHoja):
    def test_con_la_sede_y_sin_ella(self):
        _, analisis = self.sube({'Periféricos': [
            ['Tipo *', 'Nº de serie', 'Sede', 'Ubicación'],
            ['Otro', 'U-1', 'Sede central', 'Edificio B / Planta 1'],
            ['Otro', 'U-2', '', 'Sede norte · Edificio B /Planta 1'],
            ['Otro', 'U-3', '', 'Edificio B / Planta 1'],                    # en las dos sedes
            ['Otro', 'U-4', 'Sede central', 'Sede norte · Edificio B / Planta 1'],
            ['Otro', 'U-5', 'Sede central', 'Sótano'],                       # retirada
            ['Otro', 'U-6', 'Sede central', ''],                             # la sede sola
            ['Otro', 'U-7', '', 'CPD'],
            ['Otro', 'U-8', 'Sede norte', 'Planta 1'],                       # solo su nombre
            ['Otro', 'U-9', 'Sede que no hay', 'CPD'],
        ]}, cambios=False)
        filas = self.filas(analisis)
        self.assertEqual([f.datos['objeto'].ubicacion for f in filas[:2]],
                         [self.planta['Sede central'], self.planta['Sede norte']])
        self.assertEqual(filas[2].errores, ['Ubicación: hay varias «Edificio B / Planta 1»: escribe cuál con su sede '
                                            '(«Sede central · Edificio B / Planta 1», «Sede norte · Edificio B / '
                                            'Planta 1»)'])
        self.assertEqual(filas[3].errores, ['Ubicación: «Sede norte · Edificio B / Planta 1» es de otra sede: tiene '
                                            'que ser de «Sede central»'])
        self.assertEqual(filas[4].errores, ['Ubicación: «Sótano» está retirada o es de una sede retirada: para lo '
                                            'nuevo ya no se ofrece'])
        self.assertEqual((filas[5].estado, filas[5].avisos),
                         ('nueva', ['La sede sola no se guarda: es auxiliar de la ubicación.']))
        self.assertEqual((filas[6].estado, filas[6].datos['objeto'].ubicacion), ('nueva', self.d.cpd))
        self.assertEqual(filas[7].errores, ['Ubicación: no hay ninguna «Planta 1» en la sede «Sede norte»: se escribe '
                                            'con la ruta desde la sede, una dentro de otra («Edificio B / Planta 1»)'])
        self.assertIn('Sede: no existe la sede «Sede que no hay» (o está retirada)', filas[8].errores)

    def test_lo_que_ya_esta_en_una_retirada(self):
        Periferico.objects.filter(pk=self.d.camara.pk).update(ubicacion=self.sotano)
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                _, analisis = self.sube({'Periféricos': [['Tipo *', 'Nº de serie', 'Sede', 'Ubicación'],
                                                         ['Cámara', 'CAM-0077', 'Sede central', 'Sótano']]},
                                        cambios=cambios)
                fila, = self.filas(analisis)
                self.assertEqual((fila.estado, fila.errores), ('existe', []))

    def test_al_exportar_y_en_la_lista_de_la_plantilla(self):
        Periferico.objects.filter(pk=self.d.camara.pk).update(ubicacion=self.planta['Sede norte'])
        p = por_clave('perifericos')
        titulos = [c.titulo for c in p.en_fichero]
        fila = next(f for f in exportar.filas(p, Periferico.objects.filter(pk=self.d.camara.pk)))
        self.assertEqual((fila[titulos.index('Sede')], fila[titulos.index('Ubicación')]),
                         ('Sede norte', 'Edificio B / Planta 1'))
        sin = next(f for f in exportar.filas(p, Periferico.objects.filter(pk=self.d.monitor.pk)))
        self.assertEqual((sin[titulos.index('Sede')], sin[titulos.index('Ubicación')]), ('', ''))
        # la lista desplegable: las rutas, con la sede si se repiten, sin las retiradas
        self.assertEqual(excel.ubicaciones(), ['CPD', 'Sede central · Edificio B', 'Sede central · Edificio B / Planta 1',
                                               'Sede norte · Edificio B', 'Sede norte · Edificio B / Planta 1'])
        self.assertEqual(next(c for c in p.columnas if c.campo == 'ubicacion').lista, 'ubicacion')

    def test_lo_repetido_de_las_ubicaciones_al_exportarlo_todo(self):
        # dos «Rack 1» en la misma sede, en sitios distintos, y uno que solo cambia en mayúsculas en el mismo sitio
        Ubicacion.objects.create(sede=self.d.sede, nombre='Rack 1', padre=self.planta['Sede central'])
        Ubicacion.objects.create(sede=self.d.sede, nombre='Rack 1', padre=self.d.cpd)
        Ubicacion.objects.create(sede=self.d.sede, nombre='rack 1 ', padre=self.d.cpd)

        def apanado():
            lineas = []
            with transaction.atomic():
                _apana(lineas.append)
                transaction.set_rollback(True)
            return [linea for linea in lineas if linea.startswith('Ubicación')]
        if getattr(Maquina, 'POR_SU_RUTA', ()):
            # con la Ubicación de las máquinas por su ruta: entre hermanas
            self.assertEqual(apanado(), ['Ubicación «rack 1 » → «rack 1 (2)»'])
        else:
            # hasta entonces, en toda la sede (las máquinas aún la buscan por su nombre)
            self.assertEqual(apanado(), ['Ubicación «Rack 1» → «Rack 1 (2)»', 'Ubicación «rack 1 » → «rack 1 (3)»'])
        with mock.patch.object(Maquina, 'POR_SU_RUTA', ('ubicacion',), create=True):
            self.assertEqual(apanado(), ['Ubicación «rack 1 » → «rack 1 (2)»'])


class ComoSeReconoce(ConLaHoja):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Periferico.objects.filter(pk=cls.d.monitor.pk).update(num_serie='SN-MON-1')
        cls.sin_inventario = Periferico.objects.create(tipo=cls.otro, num_serie='SN-SUELTO')

    def test_por_su_id_su_inventario_y_su_serie(self):
        _, analisis = self.sube({'Periféricos': [
            ['ID', 'Tipo *', 'Nº de inventario', 'Nº de serie'],
            [texto_id(self.d.camara, leidos().id_instalacion), 'Cámara', '', 'OTRA-SERIE'],
            ['', 'Monitor', 'mon-0001', 'OTRA-SERIE-2'],
            ['', 'Otro', '', 'sn-suelto'],
            ['', 'Otro', 'INV-NUEVO', 'SN-SUELTO-2'],
        ]}, cambios=False)
        por = [(f.estado, f.existente, f.por) for f in self.filas(analisis)]
        self.assertEqual(por, [('existe', self.d.camara, 'el mismo ID'),
                               ('existe', self.d.monitor, 'el mismo nº de inventario'),
                               ('existe', self.sin_inventario, 'el mismo nº de serie'),
                               ('nueva', None, '')])

    def test_un_nº_de_inventario_que_no_esta_y_el_nº_de_serie_de_uno_sin_el(self):
        # se le pone el nº de inventario (Altas y cambios)
        importacion, analisis = self.sube({'Periféricos': [CABECERA, ['Otro', 'INV-0900', 'SN-SUELTO', '', '']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.existente, fila.por, self.cambios(fila)),
                         (self.sin_inventario, 'el mismo nº de serie', ['Nº de inventario: (vacío) → INV-0900']))
        self.importa(importacion)
        self.assertEqual(Periferico.objects.get(pk=self.sin_inventario.pk).num_inventario, 'INV-0900')

    def test_el_nº_de_serie_de_uno_con_otro_nº_de_inventario(self):
        _, analisis = self.sube({'Periféricos': [CABECERA, ['Monitor', '', 'SN-MON-1', '', ''],
                                                 ['Monitor', 'MON-0901', 'sn-mon-1', '', '']]}, cambios=False)
        sin, con = self.filas(analisis)
        aviso = (f'El nº de serie «SN-MON-1» es también el de «{self.d.monitor}» (nº de inventario MON-0001): se da de '
                 'alta como otro periférico.')
        self.assertEqual((sin.estado, sin.avisos), ('nueva', [aviso]))
        self.assertEqual(con.estado, 'nueva')

    def test_repetidos_en_el_fichero(self):
        _, analisis = self.sube({'Periféricos': [
            CABECERA,
            ['Otro', '', 'REPE-1', '', ''], ['Otro', '', 'repe-1', '', ''],          # sin nº de inventario: el mismo
            ['Otro', 'INV-1', 'REPE-2', '', ''], ['Otro', 'INV-2', 'REPE-2', '', ''],     # con él, dos distintos
            ['Otro', 'INV-3', '', '', ''], ['Otro', 'inv-3', '', '', ''],
        ]}, cambios=False)
        self.assertEqual(self.estados(analisis), ['nueva', 'error', 'nueva', 'nueva', 'nueva', 'error'])
        filas = self.filas(analisis)
        self.assertEqual(filas[1].errores, ['Repetida en el fichero: el nº de serie «repe-1» ya está en la hoja '
                                            '«Periféricos», fila 2.'])
        self.assertEqual(filas[5].errores, ['Repetida en el fichero: el nº de inventario «inv-3» ya está en la hoja '
                                            '«Periféricos», fila 6.'])

    def test_importa_global_solo_por_su_clave(self):
        # el nº de serie de uno sin nº de inventario que crea una fila de antes no hace «ya está» a otro que tiene nº
        # de inventario: cada fila es la que es en la base de la que viene
        contenido = excel_con({'Periféricos': [CABECERA, ['Otro', '', 'S-GLOBAL', '', ''],
                                               ['Otro', 'INV-GLOBAL', 'S-GLOBAL', '', '']]})
        with transaction.atomic():
            analisis = proceso.Analisis(contenido, grande=True, solo=['perifericos'])
            self.assertEqual([(f.estado, f.errores) for f in analisis.hojas[0].filas], [('nueva', []), ('nueva', [])])
            transaction.set_rollback(True)

    def test_el_nº_de_serie_repetido_al_exportarlo_todo(self):
        uno = Periferico.objects.create(tipo=self.otro, num_serie='S-REPE')
        dos = Periferico.objects.create(tipo=self.otro, num_serie='s-repe')                   # sin nº de inventario
        con = Periferico.objects.create(tipo=self.otro, num_serie='S-REPE', num_inventario='INV-R')   # con él
        with transaction.atomic():
            # el mismo nº de inventario: hoy no se deja (la restricción), pero exporta_global lo sigue apañando
            with connection.cursor() as c:
                c.execute('DROP INDEX periferico_inventario_unico')
            repe = Periferico.objects.create(tipo=self.otro, num_serie='S-REPE', num_inventario='inv-r')
            lineas = []
            _apana(lineas.append)
            quedan = {p.pk: (p.num_inventario, p.num_serie) for p in Periferico.objects.filter(
                pk__in=[uno.pk, dos.pk, con.pk, repe.pk])}
            transaction.set_rollback(True)
        # el nº de inventario repetido, primero; después, el nº de serie solo entre los que no tienen nº de inventario
        self.assertEqual(quedan, {uno.pk: ('', 'S-REPE'), dos.pk: ('', ''), con.pk: ('INV-R', 'S-REPE'),
                                  repe.pk: ('', '')})
        self.assertEqual([linea.split(':')[1].strip() for linea in lineas if 'S-REPE' in linea.upper()
                          or 'INV-R' in linea.upper()],
                         ['sin nº de inventario «inv-r» (es el de «Otro · INV-R»)',
                          'sin nº de serie «s-repe» (es el de «Otro · S-REPE»)',
                          'sin nº de serie «S-REPE» (es el de «Otro · S-REPE»)'])


class LoExportadoYaEsta(ConLaHoja):
    def test_en_los_dos_modos(self):
        CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Marco',
                                          tipo_periferico=self.d.tipo_monitor)
        Periferico.objects.filter(pk=self.d.monitor.pk).update(campos_extra={'marco': 'Negro'},
                                                               ubicacion=self.planta['Sede norte'])
        Periferico.objects.create(tipo=self.microfono, num_serie='MIC-0700', ubicacion=self.planta['Sede central'])
        Periferico.objects.create(tipo=self.otro, num_serie='OTRO-0700', ubicacion=self.sotano)
        for filtro in ('', f'tipo={self.d.tipo_monitor.pk}&'):
            r = self.abre(reverse('perifericos:periferico_exportar') + f'?{filtro}formato=xlsx')
            self.assertEqual(load_workbook(io.BytesIO(r.content)).sheetnames, ['Periféricos'])
            for cambios in (False, True):
                with self.subTest(filtro=filtro, cambios=cambios):
                    datos = {'fichero': SimpleUploadedFile('perifericos.xlsx', r.content, content_type=TIPO_XLSX)}
                    if cambios:
                        datos['cambios'] = 'on'
                    analisis = self.abre(self.client.post(reverse('importacion:subir'), datos)['Location']).context[
                        'analisis']
                    filas = self.filas(analisis, 'Periféricos')
                    self.assertTrue(filas)
                    self.assertEqual({(f.estado, tuple(f.errores)) for f in filas}, {('existe', ())},
                                     [(f.errores, self.cambios(f)) for f in filas])


class UnPerifericoEnUnaCelda(TestCase):
    @classmethod
    def setUpTestData(cls):
        monitor, camara = TipoPeriferico.objects.get(nombre='Monitor'), TipoPeriferico.objects.get(nombre='Cámara')
        cls.con = Periferico.objects.create(tipo=monitor, num_inventario='MON-0800', num_serie='S-0800')
        cls.sin = Periferico.objects.create(tipo=camara, num_serie='S-0800')        # el mismo nº de serie
        cls.solo_serie = Periferico.objects.create(tipo=camara, num_serie='CAM-0800')
        cls.dos = [Periferico.objects.create(tipo=monitor, num_inventario=f'MON-080{n}', num_serie='S-0809')
                   for n in (1, 2)]                       # el mismo nº de serie, con nº de inventario
        cls.nada = Periferico.objects.create(tipo=camara)

    def test_busca_y_texto(self):
        self.assertEqual(busqueda.busca(' mon-0800 '), self.con)
        self.assertEqual(busqueda.busca('cam-0800'), self.solo_serie)
        # el nº de serie: primero el de los que no tienen nº de inventario
        self.assertEqual(busqueda.busca('S-0800'), self.sin)
        self.assertEqual(busqueda.busca('mon-0802'), self.dos[1])
        self.assertIsNone(busqueda.busca(''))
        with self.assertRaisesMessage(busqueda.NoEncontrado, 'no hay ningún periférico con el nº de inventario ni el '
                                                             'nº de serie «NO-ESTA»'):
            busqueda.busca('NO-ESTA')
        with self.assertRaisesMessage(busqueda.Ambiguo, 'hay varios periféricos con el nº de serie «S-0809»: escribe '
                                                        'su nº de inventario'):
            busqueda.busca('S-0809')
        # entre los de una consulta
        with self.assertRaises(busqueda.NoEncontrado):
            busqueda.busca('MON-0800', Periferico.objects.exclude(pk=self.con.pk))
        # lo que escribe lo vuelve a encontrar
        for p in (self.con, self.sin, self.solo_serie):
            with self.subTest(str(p)):
                self.assertEqual(busqueda.busca(busqueda.texto(p)), p)
        self.assertEqual((busqueda.texto(self.con), busqueda.texto(self.sin), busqueda.texto(self.nada)),
                         ('MON-0800', 'S-0800', ''))

    def test_los_espacios_de_dentro_cuentan(self):
        # se guarda sin los espacios de los lados (clean), pero con los de dentro: lo escrito vuelve a encontrarlo
        doble = Periferico.objects.create(tipo=TipoPeriferico.objects.get(nombre='Otro'), num_inventario='INV  0810')
        solo_serie = Periferico.objects.create(tipo=TipoPeriferico.objects.get(nombre='Otro'), num_serie='SER  0810')
        for p in (doble, solo_serie):
            with self.subTest(str(p)):
                self.assertEqual(busqueda.busca(busqueda.texto(p)), p)
                self.assertEqual(Periferico.de_celda(f' {p.en_celda()} ', None), p)
        with self.assertRaises(busqueda.NoEncontrado):
            busqueda.busca('INV 0810')

    def test_los_ganchos_del_modelo(self):
        self.assertEqual((self.con.en_celda(), self.solo_serie.en_celda()), ('MON-0800', 'CAM-0800'))
        self.assertEqual(Periferico.de_celda('MON-0800', None), self.con)
        self.assertEqual(Periferico.de_celda('cam-0800', Periferico.objects.all()), self.solo_serie)
        self.assertIsNone(Periferico.de_celda('NO-ESTA', None))
        self.assertIsNone(Periferico.de_celda('MON-0800', Periferico.objects.filter(tipo__nombre='Cámara')))
        with self.assertRaisesMessage(Invalido, 'hay varios periféricos con el nº de serie «S-0809»'):
            Periferico.de_celda('S-0809', None)
