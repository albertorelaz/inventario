"""
Pruebas de la plantilla «Campos personalizados» y de su lista:

- la Tabla por su nombre («Periféricos») en la plantilla, al importar (también por su clave, maquinas.Maquina) y al
  exportar; «Solo para la categoría» y «Solo para el tipo de periférico», por su nombre;
- lo exportado vuelve «Ya está»;
- cada campo se reconoce por su tabla y su nombre sin mayúsculas (CLAVE_NATURAL): en «Altas y cambios», la misma fila
  con otro tipo de periférico o con otra categoría es ese campo, que cambia (y su clave interna, no);
- una tabla que no existe;
- los filtros de la lista: Tabla, Solo para la categoría, Solo para el tipo de periférico y Tipo de dato;
- un número calculado en el Excel (0,1 + 0,2; 1/3, que llegan con 16 o 17 cifras) se importa redondeado a
  CampoPersonalizado.DECIMALES decimales; uno de más de 20 cifras enteras es un error de la celda.
Sin hojas de máquinas ni de periféricos: solo la de los campos. Todo con datos inventados.
"""
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import load_workbook

from importacion.automaticas import valores_de_lista
from importacion.plantillas import por_clave
from importacion.tests_cambios import Cambios
from importacion.vistas import TIPO_XLSX
from maquinas.models import Maquina
from perifericos.models import TipoPeriferico

from .models import CampoPersonalizado

HOJA = 'Campos personalizados'
CABECERA = ['Tabla *', 'Solo para la categoría', 'Solo para el tipo de periférico', 'Nombre *', 'Tipo de dato']


class ConCampos(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.monitor, cls.camara = cls.d.tipo_monitor, cls.d.tipo_camara
        cls.marco = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Marco',
                                                      tipo_periferico=cls.monitor)
        cls.bahias = CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Bahías', tipo='numero',
                                                       categoria=cls.d.categorias['Hipervisor'])
        cls.turno = CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Turno de limpieza')

    def fila(self, analisis, nombre):
        return next(f for f in self.filas(analisis, HOJA) if f.texto == nombre)


class LaPlantilla(ConCampos):
    def test_la_tabla_es_una_lista_con_los_nombres(self):
        columnas = {c.campo: c for c in por_clave('campos-personalizados').columnas}
        self.assertEqual(columnas['tabla'].lista, 'opciones:nucleo.CampoPersonalizado.tabla')
        self.assertTrue(columnas['tabla'].obligatoria)
        nombres = valores_de_lista('opciones:nucleo.CampoPersonalizado.tabla')
        self.assertIn('Periféricos', nombres)
        self.assertIn('Máquinas', nombres)
        self.assertNotIn('perifericos.Periferico', nombres)
        self.assertNotIn('Campos personalizados', nombres)        # no se ponen campos a sí mismo
        self.assertEqual(columnas['tipo_periferico'].lista, 'objetos:perifericos.TipoPeriferico')
        self.assertEqual(columnas['categoria'].lista, 'objetos:maquinas.CategoriaMaquina')

    def test_por_su_nombre_y_por_su_clave(self):
        importacion, analisis = self.sube({HOJA: [
            CABECERA,
            ['Periféricos', '', 'Cámara', 'Ángulo', 'Número'],
            ['perifericos', '', 'monitor', 'Peana', 'si/no'],         # sin tildes ni mayúsculas
            ['maquinas.Maquina', 'Hipervisor', '', 'Ranuras', ''],      # la clave de siempre
            ['Sedes', '', '', 'Horario', 'Texto'],
        ]}, cambios=False)
        self.assertEqual([(f.estado, f.errores) for f in self.filas(analisis, HOJA)], [('nueva', [])] * 4)
        self.importa(importacion)
        creados = {c.nombre: (c.tabla, c.categoria, c.tipo_periferico, c.tipo)
                   for c in CampoPersonalizado.objects.filter(nombre__in=('Ángulo', 'Peana', 'Ranuras', 'Horario'))}
        self.assertEqual(creados, {
            'Ángulo': ('perifericos.Periferico', None, self.camara, 'numero'),
            'Peana': ('perifericos.Periferico', None, self.monitor, 'si_no'),
            'Ranuras': ('maquinas.Maquina', self.d.categorias['Hipervisor'], None, 'texto'),
            'Horario': ('ubicaciones.Sede', None, None, 'texto'),
        })

    def test_una_tabla_que_no_existe(self):
        _, analisis = self.sube({HOJA: [CABECERA, ['Impresoras 3D', '', '', 'Boquilla', ''],
                                        ['nucleo.CampoPersonalizado', '', '', 'Otro', '']]}, cambios=False)
        for fila in self.filas(analisis, HOJA):
            with self.subTest(fila.texto):
                self.assertEqual(fila.estado, 'error')
                self.assertTrue(any(e.startswith('Tabla:') for e in fila.errores), fila.errores)
        self.assertFalse(CampoPersonalizado.objects.filter(nombre__in=('Boquilla', 'Otro')).exists())

    def test_el_tipo_de_otra_tabla(self):
        # «Solo para el tipo de periférico» solo vale en Periféricos (CampoPersonalizado.clean)
        _, analisis = self.sube({HOJA: [CABECERA, ['Sedes', '', 'Monitor', 'Pantalla de turno', '']]}, cambios=False)
        fila = self.filas(analisis, HOJA)[0]
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any(e.startswith('Solo para el tipo de periférico:') for e in fila.errores), fila.errores)


class ExportarYVolver(ConCampos):
    def exporta(self):
        r = self.abre(reverse('nucleo:campopersonalizado_exportar') + '?formato=xlsx')
        return r.content

    def test_por_su_nombre(self):
        hoja = load_workbook(io.BytesIO(self.exporta())).active
        cabecera = [c.value for c in hoja[1]]
        filas = {f[cabecera.index('Nombre *')]: f for f in hoja.iter_rows(min_row=2, values_only=True)}
        marco, bahias = filas['Marco'], filas['Bahías']
        self.assertEqual(marco[cabecera.index('Tabla *')], 'Periféricos')
        self.assertEqual(marco[cabecera.index('Solo para el tipo de periférico')], 'Monitor')
        self.assertEqual(bahias[cabecera.index('Tabla *')], 'Máquinas')
        self.assertEqual(bahias[cabecera.index('Solo para la categoría')], 'Hipervisor')
        self.assertEqual(filas['Turno de limpieza'][cabecera.index('Tabla *')], 'Sedes')

    def test_vuelve_ya_esta(self):
        contenido = self.exporta()
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                datos = {'fichero': SimpleUploadedFile('campos.xlsx', contenido, content_type=TIPO_XLSX)}
                if cambios:
                    datos['cambios'] = 'on'
                analisis = self.abre(self.client.post(reverse('importacion:subir'), datos)['Location']).context[
                    'analisis']
                filas = self.filas(analisis)
                self.assertEqual(len(filas), CampoPersonalizado.objects.count())
                self.assertEqual({(f.estado, tuple(f.errores)) for f in filas}, {('existe', ())})

    def test_la_de_una_tabla_sin_paginas_por_su_clave(self):
        # lo que ya estaba guardado de una tabla que ya no tiene páginas: tal cual, para que se vea qué era
        CampoPersonalizado.objects.filter(pk=self.turno.pk).update(tabla='antigua.Tabla')
        hoja = load_workbook(io.BytesIO(self.exporta())).active
        cabecera = [c.value for c in hoja[1]]
        filas = {f[cabecera.index('Nombre *')]: f for f in hoja.iter_rows(min_row=2, values_only=True)}
        self.assertEqual(filas['Turno de limpieza'][cabecera.index('Tabla *')], 'antigua.Tabla')


class ComoSeReconoce(ConCampos):
    def test_otro_tipo_de_periferico_es_el_mismo_campo(self):
        con_valor = self.d.monitor
        con_valor.campos_extra = {**(con_valor.campos_extra or {}), self.marco.clave: 'Negro'}
        con_valor.save()
        importacion, analisis = self.sube({HOJA: [CABECERA, ['Periféricos', '', 'Cámara', 'marco', '']]})
        fila = self.fila(analisis, 'marco')
        self.assertEqual((fila.estado, fila.errores, fila.existente), ('cambia', [], self.marco))
        self.assertIn('Solo para el tipo de periférico: Monitor → Cámara', self.cambios(fila))
        self.importa(importacion)
        self.marco.refresh_from_db()
        self.assertEqual(self.marco.tipo_periferico, self.camara)
        self.assertEqual(self.marco.nombre, 'marco')            # las mayúsculas del fichero
        self.assertEqual(self.marco.clave, 'marco')             # la clave no cambia: los valores siguen
        self.assertEqual(CampoPersonalizado.objects.filter(tabla='perifericos.Periferico',
                                                           nombre__iexact='marco').count(), 1)
        con_valor.refresh_from_db()
        self.assertEqual(con_valor.campos_extra[self.marco.clave], 'Negro')

    def test_otra_categoria_y_sin_tipo(self):
        importacion, analisis = self.sube({HOJA: [
            CABECERA,
            ['Máquinas', 'Sobremesa', '', 'Bahías', ''],
            ['Periféricos', '', '(borrar)', 'Marco', ''],         # pasa a ser de todos los periféricos
        ]})
        self.assertEqual([f.estado for f in self.filas(analisis, HOJA)], ['cambia', 'cambia'])
        self.importa(importacion)
        self.bahias.refresh_from_db()
        self.marco.refresh_from_db()
        self.assertEqual((self.bahias.categoria, self.marco.tipo_periferico), (self.d.categorias['Sobremesa'], None))

    def test_en_solo_altas_ya_esta_y_no_se_toca(self):
        _, analisis = self.sube({HOJA: [CABECERA, ['Periféricos', '', 'Cámara', 'Marco', '']]}, cambios=False)
        self.assertEqual(self.fila(analisis, 'Marco').estado, 'existe')
        self.marco.refresh_from_db()
        self.assertEqual(self.marco.tipo_periferico, self.monitor)

    def test_el_mismo_nombre_en_otra_tabla_es_otro(self):
        importacion, analisis = self.sube({HOJA: [CABECERA, ['Máquinas', '', '', 'Marco', '']]})
        self.assertEqual(self.fila(analisis, 'Marco').estado, 'nueva')
        self.importa(importacion)
        self.assertEqual(sorted(CampoPersonalizado.objects.filter(nombre='Marco').values_list('tabla', flat=True)),
                         ['maquinas.Maquina', 'perifericos.Periferico'])


class LosFiltros(ConCampos):
    def lista(self, consulta=''):
        return set(self.abre(reverse('nucleo:campopersonalizado_lista') + consulta).context['filter'].qs)

    def test_por_tabla_categoria_tipo_y_tipo_de_dato(self):
        de_perifericos = set(CampoPersonalizado.objects.filter(tabla='perifericos.Periferico'))
        self.assertIn(self.marco, de_perifericos)
        self.assertEqual(self.lista('?tabla=perifericos.Periferico'), de_perifericos)
        self.assertEqual(self.lista('?tabla=ubicaciones.Sede'), {self.turno})
        self.assertEqual(self.lista(f'?tipo_periferico={self.monitor.pk}'),
                         set(CampoPersonalizado.objects.filter(tipo_periferico=self.monitor)))
        self.assertEqual(self.lista(f'?categoria={self.d.categorias["Hipervisor"].pk}'), {self.bahias})
        self.assertEqual(self.lista('?tabla=maquinas.Maquina&tipo=numero'), {self.bahias})
        self.assertEqual(len(self.lista()), CampoPersonalizado.objects.count())

    def test_en_la_pagina_con_los_nombres(self):
        r = self.abre(reverse('nucleo:campopersonalizado_lista'))
        filtros = r.context['filter'].form.fields
        self.assertIn(('perifericos.Periferico', 'Periféricos'), list(filtros['tabla'].choices))
        self.assertEqual([str(f.label) for n, f in filtros.items() if n in ('tabla', 'categoria', 'tipo_periferico',
                                                                            'tipo')],
                         ['Tabla', 'Solo para la categoría', 'Solo para el tipo de periférico', 'Tipo de dato'])

    def test_el_relacionado_del_tipo_de_periferico_filtra(self):
        # la tarjeta «Relacionado» del tipo enlaza con ?tipo_periferico=<pk>, que ahora filtra
        otro = TipoPeriferico.objects.get(nombre='Otro')
        self.assertEqual(self.lista(f'?tipo_periferico={otro.pk}'), set())


class ElFormulario(ConCampos):
    def test_la_tabla_por_su_nombre_y_se_guarda_su_clave(self):
        r = self.abre(reverse('nucleo:campopersonalizado_nuevo'))
        self.assertIn(('perifericos.Periferico', 'Periféricos'), list(r.context['form'].fields['tabla'].choices))
        r = self.client.post(reverse('nucleo:campopersonalizado_nuevo'), {
            'tabla': 'perifericos.Periferico', 'tipo_periferico': self.camara.pk, 'nombre': 'Lente', 'tipo': 'texto'})
        self.assertEqual(r.status_code, 302, r.context['form'].errors if r.status_code == 200 else '')
        lente = CampoPersonalizado.objects.get(nombre='Lente')
        self.assertEqual((lente.tabla, lente.tipo_periferico), ('perifericos.Periferico', self.camara))
        r = self.client.post(reverse('nucleo:campopersonalizado_nuevo'), {'tabla': 'no.Existe', 'nombre': 'X',
                                                                          'tipo': 'texto'})
        self.assertIn('tabla', r.context['form'].errors)


class UnNumeroDelExcel(ConCampos):
    def test_los_decimales_de_mas_se_redondean(self):
        cluster = self.d.cluster.nombre
        importacion, analisis = self.sube({'Máquinas': [
            ['Nombre *', 'Categoría', 'Clúster', 'Bahías'],
            ['hv-suma', 'Hipervisor', cluster, 0.1 + 0.2],
            ['hv-tercio', 'Hipervisor', cluster, 1 / 3],
            ['hv-enorme', 'Hipervisor', cluster, 1e21]]})
        filas = {f.texto: f for f in self.filas(analisis, 'Máquinas')}
        self.assertEqual(filas['hv-suma'].errores, [])
        self.assertEqual(filas['hv-tercio'].errores, [])
        self.assertTrue(any('20 dígitos antes del punto decimal' in e for e in filas['hv-enorme'].errores),
                        filas['hv-enorme'].errores)
        importacion, _ = self.sube({'Máquinas': [
            ['Nombre *', 'Categoría', 'Clúster', 'Bahías'],
            ['hv-suma', 'Hipervisor', cluster, 0.1 + 0.2],
            ['hv-tercio', 'Hipervisor', cluster, 1 / 3]]})
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(nombre='hv-suma').campos_extra, {'bahias': '0.3'})
        self.assertEqual(Maquina.objects.get(nombre='hv-tercio').campos_extra, {'bahias': '0.3333333333'})
