"""
Pruebas del modo «Altas y cambios» y de quién importa:
- en «Solo altas» lo que ya está no se toca; en «Altas y cambios» se compara celda a celda, solo en las columnas que
  trae la hoja, y lo distinto sale «Cambia» con «Campo: antes → después» (en la revisión, en la huella y en el
  resultado), en una plantilla automática (Sedes, Tipos de ubicación) y en una escrita a mano (Periféricos);
- la columna que identifica la fila con otras mayúsculas se guarda como viene; celda vacía = no cambia,
  «(borrar)» vacía y en una obligatoria es error; si falta una columna obligatoria, solo fallan las filas nuevas;
- lo exportado y vuelto a importar sale «Ya está» en los dos modos;
- «Uso diario» importa con sus permisos de alta y de cambio, y sin el de cambiar no cambia nada.
Todo con datos inventados.
"""
import csv
import io

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from nucleo.historial import eventos
from nucleo.models import CampoPersonalizado, Etiqueta
from nucleo.pruebas import PruebaWeb
from perifericos.models import Periferico
from ubicaciones.models import Sede, TipoUbicacion

from . import proceso, segundo_plano
from .models import Importacion
from .pruebas import PorLaCola
from .tests import excel_con
from .vistas import TIPO_XLSX


class Cambios(PorLaCola, PruebaWeb):
    """Ayudas: subir un Excel o un CSV en un modo, revisarlo e importarlo (lo que va a la cola, por ella: un Excel de
    varias hojas en «Altas y cambios»)."""

    def sube(self, hojas=None, csv_=None, plantilla='', cambios=True, nombre=None):
        if hojas is not None:
            fichero = SimpleUploadedFile(nombre or 'cambios.xlsx', excel_con(hojas), content_type=TIPO_XLSX)
        else:
            fichero = SimpleUploadedFile(nombre or 'cambios.csv', csv_.encode('utf-8-sig'), content_type='text/csv')
        datos = {'fichero': fichero, 'plantilla': plantilla}
        if cambios:
            datos['cambios'] = 'on'
        r = self.client.post(reverse('importacion:subir'), datos)
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        return importacion, self.abre(r['Location']).context['analisis']

    def filas(self, analisis, hoja=None):
        return next(h for h in analisis.hojas if hoja is None or h.titulo == hoja).filas

    @property
    def fabricante_y_modelo(self):
        """El fabricante y el modelo del monitor de los datos de prueba (nucleo/pruebas.py), como van en la hoja: los
        nombres de esos datos se rehacen, así que no se escriben aquí."""
        return [self.d.modelo_monitor.fabricante.nombre, self.d.modelo_monitor.nombre]

    def importa(self, importacion):
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        self.assertRedirects(r, importacion.get_absolute_url())
        segundo_plano.atiende_pendientes()      # lo que se importa en la cola
        importacion.refresh_from_db()
        return importacion.resultado

    def cambios(self, fila):
        return [str(c) for c in fila.cambios]


class ModoDeLaImportacion(Cambios):
    def test_el_modo_se_elige_al_subir(self):
        solo, _ = self.sube({'Sedes': [['Nombre *'], ['Sede central']]}, cambios=False)
        con, _ = self.sube({'Sedes': [['Nombre *'], ['Sede central']]})
        self.assertEqual((solo.modo, con.modo), ('altas', 'cambios'))
        self.assertEqual(solo.get_modo_display(), 'Solo altas')
        self.assertContains(self.abre(con.get_absolute_url()), 'Altas y cambios')
        # la casilla en la página de importar, sin marcar
        r = self.abre(reverse('importacion:inicio'))
        self.assertContains(r, 'name="cambios"')
        self.assertNotContains(r, 'name="cambios" checked')

    def test_la_huella_cambia_con_el_modo(self):
        contenido = excel_con({'Sedes': [['Nombre *', 'Comentarios'], ['Sede central', 'Edificio principal']]})
        altas = proceso.Analisis(contenido, modo=Importacion.Modo.ALTAS)
        cambios = proceso.Analisis(contenido, modo=Importacion.Modo.CAMBIOS)
        self.assertNotEqual(altas.huella(), cambios.huella())
        self.assertEqual(altas.huella(), proceso.Analisis(contenido).huella())
        # y con lo que cambia: el mismo fichero con otro comentario no es lo mismo
        otro = excel_con({'Sedes': [['Nombre *', 'Comentarios'], ['Sede central', 'Otro edificio']]})
        self.assertNotEqual(cambios.huella(), proceso.Analisis(otro, modo=Importacion.Modo.CAMBIOS).huella())

    def test_si_lo_que_ya_esta_cambia_despues_de_revisar_no_importa(self):
        importacion, analisis = self.sube({'Sedes': [['Nombre *', 'Comentarios'], ['Sede central', 'Edificio principal']]})
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        Sede.objects.filter(pk=self.d.sede.pk).update(comentarios='Lo cambió otra persona')
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella}, follow=True)
        self.assertContains(r, 'El inventario ha cambiado desde que revisaste este fichero')
        self.d.sede.refresh_from_db()
        self.assertEqual(self.d.sede.comentarios, 'Lo cambió otra persona')


class Sedes(Cambios):
    """Una plantilla automática: el formulario de la página sobre la sede que ya está."""

    HOJA = ['Nombre *', 'Código', 'Estado', 'Dirección postal', 'Etiquetas', 'Comentarios']

    def test_solo_altas_no_toca_lo_que_ya_esta(self):
        importacion, analisis = self.sube({'Sedes': [self.HOJA, ['Sede central', 'MAD1', 'Planificada', '', '', 'Otra'],
                                                     ['Sede norte', '', '', '', '', '']]}, cambios=False)
        ya, nueva = self.filas(analisis)
        self.assertEqual((ya.estado, ya.cambios, ya.errores), ('existe', [], []))
        self.assertEqual(nueva.estado, 'nueva')
        self.assertEqual(self.importa(importacion)['creadas'], 1)
        self.d.sede.refresh_from_db()
        self.assertEqual((self.d.sede.codigo, self.d.sede.estado, self.d.sede.comentarios), ('', 'activa', ''))

    def test_cambia_con_antes_y_despues(self):
        importacion, analisis = self.sube({'Sedes': [
            self.HOJA,
            ['Sede central', 'MAD1', 'Planificada', '', 'Informática', 'Edificio principal'],
            ['Sede norte', 'NOR1', '', 'Calle del Ejemplo 1', '', ''],
        ]})
        cambia, nueva = self.filas(analisis)
        self.assertEqual((cambia.estado, cambia.estado_texto, cambia.color), ('cambia', 'Cambia', 'orange'))
        self.assertEqual(cambia.existente, self.d.sede)
        self.assertEqual(self.cambios(cambia), ['Código: (vacío) → MAD1', 'Estado: Activa → Planificada',
                                                'Etiquetas: (vacío) → Informática',
                                                'Comentarios: (vacío) → Edificio principal'])
        self.assertEqual(nueva.estado, 'nueva')
        self.assertEqual((analisis.nuevas, analisis.cambian, analisis.existentes), (1, 1, 0))
        r = self.abre(importacion.get_absolute_url())
        self.assertContains(r, 'Importar 1 fila nueva y 1 cambio')
        self.assertContains(r, 'Planificada</strong>')
        self.d.sede.refresh_from_db()
        self.assertEqual(self.d.sede.codigo, '')                              # revisar no guarda nada

        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas'], resultado['errores']), (1, 1, 0))
        hoja, = resultado['hojas']
        self.assertEqual(hoja['cambiadas'][0]['cambios'][1], 'Estado: Activa → Planificada')
        self.d.sede.refresh_from_db()
        self.assertEqual((self.d.sede.codigo, self.d.sede.estado, self.d.sede.comentarios),
                         ('MAD1', 'planificada', 'Edificio principal'))
        self.assertEqual(list(self.d.sede.etiquetas.all()), [self.d.etiqueta])
        self.assertEqual(self.d.sede.direccion, '')                         # vacía en la hoja: no cambia
        cambio = eventos(self.d.sede)[0]
        self.assertEqual((cambio['motivo'], cambio['quien']), ('Importación (cambios.xlsx)', 'Admin'))
        r = self.abre(importacion.get_absolute_url())
        self.assertContains(r, 'Estado: Activa → Planificada')
        self.assertContains(r, '1 cambio')

    def test_d1_otras_mayusculas_en_lo_que_identifica(self):
        importacion, analisis = self.sube({'Sedes': [['Nombre *', 'Comentarios'], ['SEDE CENTRAL', '']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.existente), ('cambia', self.d.sede))
        self.assertEqual(self.cambios(fila), ['Nombre: Sede central → SEDE CENTRAL'])
        self.importa(importacion)
        self.d.sede.refresh_from_db()
        self.assertEqual(self.d.sede.nombre, 'SEDE CENTRAL')

    def test_d2_vacia_no_cambia_y_borrar_vacia(self):
        Sede.objects.filter(pk=self.d.sede.pk).update(codigo='MAD1', direccion='Calle del Ejemplo 1',
                                                     comentarios='Edificio principal')
        importacion, analisis = self.sube({'Sedes': [
            ['Nombre *', 'Código', 'Dirección postal', 'Comentarios'],
            ['Sede central', '', '(borrar)', ''],               # vacías: no cambian; «(borrar)»: se vacía
        ]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['Dirección postal: Calle del Ejemplo 1 → (vacío)'])
        self.importa(importacion)
        self.d.sede.refresh_from_db()
        self.assertEqual((self.d.sede.codigo, self.d.sede.direccion, self.d.sede.comentarios),
                         ('MAD1', '', 'Edificio principal'))

    def test_d2_borrar_en_una_obligatoria_es_error(self):
        _, analisis = self.sube({'Sedes': [['Nombre *', 'Estado', 'Comentarios'], ['Sede central', '(Borrar)', 'x']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertIn('Estado: «(borrar)» no vale: no se puede quedar vacía', fila.errores)
        self.assertEqual(fila.cambios, [])

    def test_lo_que_no_vale_es_error_de_la_fila(self):
        Sede.objects.create(nombre='Sede norte', codigo='NOR1')
        _, analisis = self.sube({'Sedes': [['Nombre *', 'Código', 'Estado'], ['Sede central', 'nor1', ''],
                                           ['Sede central', '', 'Inventado']]})
        repetido, mala = self.filas(analisis)
        self.assertEqual((repetido.estado, mala.estado), ('error', 'error'))
        self.assertIn('Ya hay una sede con ese código.', ' '.join(repetido.errores))
        self.assertIn('Estado: «Inventado» no es ninguno de estos', ' '.join(mala.errores))

    def test_dos_filas_de_lo_mismo(self):
        # la segunda pisaría lo que cambia la primera: es un error de la fila (en «Solo altas» no se toca ninguna)
        hojas = {'Sedes': [['Nombre *', 'Comentarios'], ['Sede central', 'Primero'], ['sede central', 'Después']]}
        importacion, analisis = self.sube(hojas)
        primera, segunda = self.filas(analisis)
        self.assertEqual(primera.estado, 'cambia')
        self.assertEqual((segunda.estado, segunda.errores),
                         ('error', ['Repetida en el fichero: «Sede central» ya está en la hoja «Sedes», fila 2.']))
        self.importa(importacion)
        self.d.sede.refresh_from_db()
        self.assertEqual(self.d.sede.comentarios, 'Primero')
        _, analisis = self.sube(hojas, cambios=False)
        self.assertEqual([f.estado for f in self.filas(analisis)], ['existe', 'existe'])

    def test_sin_nada_distinto_ya_esta(self):
        _, analisis = self.sube({'Sedes': [['Nombre *', 'Estado'], ['Sede central', 'Activa']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.cambios), ('existe', []))
        self.assertContains(self.abre(Importacion.objects.order_by('-pk').first().get_absolute_url()),
                            'No hay nada nuevo ni distinto que importar.')

    def test_lo_exportado_y_vuelto_a_importar_ya_esta(self):
        self.d.sede.etiquetas.add(self.d.etiqueta)
        Sede.objects.create(nombre='Sede norte', codigo='NOR1', estado='planificada', direccion='Calle del Ejemplo 2',
                            comentarios='Con «comillas»; y punto y coma')
        texto = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=csv').content.decode('utf-8-sig')
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                _, analisis = self.sube(csv_=texto, plantilla='sedes', cambios=cambios)
                self.assertEqual({f.estado for f in self.filas(analisis)}, {'existe'},
                                 [(f.errores, self.cambios(f)) for f in self.filas(analisis)])

    def test_campo_personalizado(self):
        CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Centro de coste')
        importacion, analisis = self.sube({'Sedes': [['Nombre *', 'Centro de coste'], ['Sede central', 'CC-01']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['Centro de coste: (vacío) → CC-01'])
        self.importa(importacion)
        self.d.sede.refresh_from_db()
        self.assertEqual(self.d.sede.campos_extra, {'centro_de_coste': 'CC-01'})


class TiposDeUbicacion(Cambios):
    """Otra automática, con lo que el modelo corrige al validar (el icono sin «ti-»)."""

    def test_exportar_cambiar_el_icono_y_volver_a_importar(self):
        TipoUbicacion.objects.filter(nombre='CPD').update(icono_propio='ti-server-2')
        texto = self.abre(reverse('ubicaciones:tipoubicacion_exportar') + '?formato=csv').content.decode('utf-8-sig')
        filas = list(csv.reader(io.StringIO(texto), delimiter=';'))
        cabecera = filas[0]
        for cambios in (False, True):
            with self.subTest('tal cual', cambios=cambios):
                _, analisis = self.sube(csv_=texto, plantilla='tipos-de-ubicacion', cambios=cambios)
                self.assertEqual({f.estado for f in self.filas(analisis)}, {'existe'},
                                 [(f.errores, self.cambios(f)) for f in self.filas(analisis)])
        # con el icono del CPD cambiado (escrito sin «ti-», como lo corrige el formulario)
        icono, nombre = cabecera.index('Icono'), cabecera.index('Nombre *')
        for fila in filas[1:]:
            if fila[nombre] == 'CPD':
                fila[icono] = 'database'
        salida = io.StringIO()
        csv.writer(salida, delimiter=';').writerows(filas)
        _, analisis = self.sube(csv_=salida.getvalue(), plantilla='tipos-de-ubicacion', cambios=False)
        self.assertEqual({f.estado for f in self.filas(analisis)}, {'existe'})       # «Solo altas»: no se toca
        importacion, analisis = self.sube(csv_=salida.getvalue(), plantilla='tipos-de-ubicacion')
        cambia = [f for f in self.filas(analisis) if f.estado != 'existe']
        self.assertEqual([(f.texto, f.estado, self.cambios(f)) for f in cambia],
                         [('CPD', 'cambia', ['Icono: ti-server-2 → ti-database'])])
        self.importa(importacion)
        self.assertEqual(TipoUbicacion.objects.get(nombre='CPD').icono_propio, 'ti-database')

    def test_d1_y_una_nueva(self):
        importacion, analisis = self.sube({'Tipos de ubicación': [['Nombre *', 'Icono'], ['cpd', ''],
                                                                  ['Laboratorio', 'flask']]})
        cpd, laboratorio = self.filas(analisis)
        self.assertEqual(self.cambios(cpd), ['Nombre: CPD → cpd'])
        self.assertEqual(laboratorio.estado, 'nueva')
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas']), (1, 1))
        self.assertTrue(TipoUbicacion.objects.filter(nombre='cpd').exists())
        self.assertEqual(TipoUbicacion.objects.get(nombre='Laboratorio').icono_propio, 'ti-flask')

    def test_d3_sin_la_columna_obligatoria(self):
        # sin «Nombre» la fila sin ID es nueva y da error; la que lleva el ID de una que ya está se cambia sin él
        from nucleo.models import Ajustes

        from .reglas import texto_id
        cpd = TipoUbicacion.objects.get(nombre='CPD')
        importacion, analisis = self.sube({'Tipos de ubicación': [
            ['ID', 'Icono', 'Comentarios'], ['', 'flask', 'Sin nombre'],
            [texto_id(cpd, Ajustes.actuales().id_instalacion), '', 'Sala de servidores']]})
        fila, ya = self.filas(analisis)
        self.assertEqual((ya.estado, self.cambios(ya)), ('cambia', ['Comentarios: (vacío) → Sala de servidores']))
        self.assertEqual(fila.estado, 'error')
        self.assertEqual(fila.errores, ['Nombre: falta: la hoja no tiene esta columna, y es obligatoria en las filas '
                                        'nuevas'])
        self.assertContains(self.abre(importacion.get_absolute_url()), 'Le faltan columnas obligatorias: Nombre. Sus '
                                                                       'filas nuevas dan error; las que ya están se '
                                                                       'pueden cambiar sin ellas.')


class Perifericos(Cambios):
    """Una plantilla escrita a mano: la regla construye el periférico de la fila y se compara con el que ya está."""

    def test_cambia_con_antes_y_despues(self):
        importacion, analisis = self.sube({'Monitores': [
            ['Fabricante *', 'Modelo *', 'Nº de inventario', 'Estado', 'Usuario', 'Pulgadas', 'Conexiones',
             'Ubicación', 'Etiquetas', 'Comentarios'],
            [*self.fabricante_y_modelo, 'MON-0001', 'En almacén', 'inigo.ejemplo', '27', 'HDMI', 'CPD', 'Informática',
             'Cambiado de puesto'],
        ]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.existente, fila.por), ('cambia', self.d.monitor, 'el mismo nº de inventario'))
        self.assertEqual(self.cambios(fila), [
            'Estado: En uso → En almacén', 'Responsable: lucia.pruebas · Lucía Pruebas → inigo.ejemplo · Íñigo Ejemplo',
            'Ubicación: (vacío) → CPD', 'Comentarios: (vacío) → Cambiado de puesto', 'Etiquetas: (vacío) → Informática',
            'Pulgadas: 24 → 27', 'Conexiones: HDMI, DisplayPort → HDMI'])
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas'], resultado['errores']), (0, 1, 0))
        m = Periferico.objects.get(pk=self.d.monitor.pk)
        self.assertEqual((m.estado, m.responsable, m.ubicacion, m.comentarios),
                         ('almacen', self.d.inigo, self.d.cpd, 'Cambiado de puesto'))
        # la pantalla y las conexiones son campos personalizados (la resolución no viene: no cambia)
        self.assertEqual(m.campos_extra, {'pulgadas': '27', 'resolucion': '1920×1080', 'conexiones': 'HDMI'})
        self.assertEqual((m.tipo, m.modelo), (self.d.tipo_monitor, self.d.modelo_monitor))
        self.assertEqual(list(m.etiquetas.all()), [self.d.etiqueta])
        self.assertEqual(eventos(m)[0]['motivo'], 'Importación (cambios.xlsx)')

    def test_en_la_hoja_de_todos_con_su_tipo(self):
        # la hoja de hoy lleva el tipo en su columna: cambiarlo lo cambia; vacía, no cambia
        importacion, analisis = self.sube({'Periféricos': [
            ['Tipo *', 'Nº de inventario', 'Nº de serie', 'Estado', 'Conexiones'],
            ['Cámara', 'MON-0001', '', 'Averiado', '(borrar)'],
            ['', '', self.d.camara.num_serie, '', ''],
        ]})
        cambia, ya = self.filas(analisis)
        self.assertEqual(self.cambios(cambia), ['Tipo: Monitor → Cámara', 'Estado: En uso → Averiado',
                                                'Conexiones: HDMI, DisplayPort → (vacío)'])
        self.assertEqual((ya.estado, ya.existente), ('existe', self.d.camara))
        self.importa(importacion)
        m = Periferico.objects.get(pk=self.d.monitor.pk)
        self.assertEqual((m.tipo, m.estado, m.campos_extra.get('conexiones')), (self.d.tipo_camara, 'averiado', None))

    def test_un_modelo_nuevo_se_crea_al_importar(self):
        importacion, analisis = self.sube({'Monitores': [['Fabricante *', 'Modelo *', 'Nº de inventario'],
                                                         ['Acme', 'Pantalla 27', 'MON-0001']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila),
                         [f'Modelo: {self.d.modelo_monitor} → Acme Pantalla 27 (se crea al importar)'])
        self.assertIn('Se creará el modelo «Acme Pantalla 27» (y el fabricante «Acme»).', fila.avisos)
        self.importa(importacion)
        m = Periferico.objects.get(pk=self.d.monitor.pk)
        self.assertEqual((m.modelo.fabricante.nombre, m.modelo.nombre), ('Acme', 'Pantalla 27'))

    def test_borrar_y_vacia(self):
        # (con una columna obligatoria que la hoja no trae, en Tipos de ubicación: en los periféricos, el fabricante
        # y el modelo ya no lo son)
        Periferico.objects.filter(pk=self.d.monitor.pk).update(comentarios='En la sala de reuniones')
        importacion, analisis = self.sube({'Monitores': [
            ['Nº de inventario', 'Resolución', 'Comentarios'],
            ['mon-0001', '(borrar)', ''],                       # «(borrar)» vacía, vacía no cambia
            ['MON-0099', '2560×1440', ''],
        ]})
        ya, nueva = self.filas(analisis)
        self.assertEqual(ya.estado, 'cambia')
        self.assertEqual(self.cambios(ya), ['Nº de inventario: MON-0001 → mon-0001', 'Resolución: 1920×1080 → (vacío)'])
        self.assertEqual(nueva.estado, 'nueva')
        self.importa(importacion)
        m = Periferico.objects.get(pk=self.d.monitor.pk)
        self.assertEqual((m.num_inventario, m.campos_extra.get('resolucion'), m.comentarios),
                         ('mon-0001', None, 'En la sala de reuniones'))
        self.assertTrue(Periferico.objects.filter(num_inventario='MON-0099', modelo=None).exists())

    def test_d2_borrar_en_una_obligatoria_es_error(self):
        # el estado de un periférico no se puede quedar vacío
        _, analisis = self.sube({'Monitores': [['Nº de inventario', 'Estado'], ['MON-0001', '(borrar)']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertIn('Estado: «(borrar)» no vale: no se puede quedar vacía', fila.errores)
        # y el modelo sin su fabricante, tampoco
        _, analisis = self.sube({'Monitores': [['Fabricante', 'Modelo', 'Nº de inventario'],
                                               ['(borrar)', self.d.modelo_monitor.nombre, 'MON-0001']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertIn('Fabricante: falta: el modelo va con su fabricante', fila.errores)

    def test_lo_exportado_y_vuelto_a_importar_ya_esta(self):
        CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Puesto')
        Periferico.objects.filter(pk=self.d.monitor.pk).update(campos_extra={'puesto': 'P-12'}, fecha_compra='2026-01-15')
        self.d.monitor.etiquetas.add(self.d.etiqueta)
        # desde la lista de cada tipo, la hoja de todos los periféricos (con su tipo en una columna)
        for tipo, hoja in ((self.d.tipo_monitor, 'Periféricos'), (self.d.tipo_camara, 'Periféricos')):
            r = self.abre(reverse('perifericos:periferico_exportar') + f'?tipo={tipo.pk}&formato=xlsx')
            for cambios in (False, True):
                with self.subTest(tipo=str(tipo), cambios=cambios):
                    fichero = SimpleUploadedFile(f'{hoja}.xlsx', r.content, content_type=TIPO_XLSX)
                    datos = {'fichero': fichero, 'plantilla': ''}
                    if cambios:
                        datos['cambios'] = 'on'
                    subida = self.client.post(reverse('importacion:subir'), datos)
                    analisis = self.abre(subida['Location']).context['analisis']
                    filas = self.filas(analisis, hoja)
                    self.assertTrue(filas)
                    self.assertEqual({f.estado for f in filas}, {'existe'}, [(f.errores, self.cambios(f)) for f in filas])

    def test_el_mismo_por_dos_claves(self):
        # una fila lo reconoce por el nº de serie (no tiene nº de inventario) y otra, con un nº de inventario que no
        # está, también: el mismo periférico, dos veces
        sin_inventario = Periferico.objects.create(tipo=self.d.tipo_monitor, num_serie='SN-MON-1')
        _, analisis = self.sube({'Monitores': [['Nº de serie', 'Nº de inventario', 'Estado'],
                                               ['SN-MON-1', '', 'Averiado'], ['SN-MON-1', 'MON-0777', 'En almacén']]})
        primera, segunda = self.filas(analisis)
        self.assertEqual((primera.estado, primera.por), ('cambia', 'el mismo nº de serie'))
        self.assertEqual((segunda.estado, segunda.por), ('error', 'el mismo nº de serie'))
        self.assertEqual(segunda.errores, [f'Repetida en el fichero: «{sin_inventario}» ya está en la hoja «Monitores», '
                                           'fila 2.'])

    def test_solo_altas_no_toca_lo_que_ya_esta(self):
        importacion, analisis = self.sube({'Monitores': [['Fabricante *', 'Modelo *', 'Nº de inventario', 'Estado'],
                                                         ['Acme', 'Pantalla 27', 'MON-0001', 'Averiado']]}, cambios=False)
        fila, = self.filas(analisis)
        # ni el aviso ni el permiso de crear un modelo que no se va a crear
        self.assertEqual((fila.estado, fila.errores, fila.avisos), ('existe', [], []))
        self.importa(importacion)
        self.d.monitor.refresh_from_db()
        self.assertEqual((self.d.monitor.estado, self.d.monitor.modelo), ('en_uso', self.d.modelo_monitor))


class QuienCambia(Cambios):
    def test_uso_diario_da_de_alta_y_cambia_lo_suyo(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        monitores = [['Fabricante', 'Modelo', 'Nº de inventario', 'Estado'],
                     [*self.fabricante_y_modelo, 'MON-0001', 'Averiado'],
                     [*self.fabricante_y_modelo, 'MON-0100', '']]
        importacion, analisis = self.sube({'Monitores': monitores,
                                           'Sedes': [['Nombre *', 'Comentarios'], ['Sede central', 'Otra cosa'],
                                                     ['Sede oeste', '']]})
        self.assertEqual([f.estado for f in self.filas(analisis, 'Monitores')], ['cambia', 'nueva'])
        # las sedes son un catálogo: «Uso diario» no las da de alta ni las cambia
        cambia, nueva = self.filas(analisis, 'Sedes')
        self.assertEqual((cambia.estado, cambia.errores), ('error', ['No tienes permiso para cambiar sedes.']))
        self.assertEqual((nueva.estado, nueva.errores), ('error', ['No tienes permiso para dar de alta sedes.']))
        # con varias hojas es todo o nada: no se importa nada; con la de los monitores sola, sí
        self.client.post(reverse('importacion:importar', args=[importacion.pk]),
                         {'huella': self.abre(importacion.get_absolute_url()).context['huella']})
        self.d.monitor.refresh_from_db()
        self.assertEqual(self.d.monitor.estado, 'en_uso')
        importacion, _ = self.sube({'Monitores': monitores})
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas']), (1, 1))
        self.d.monitor.refresh_from_db()
        self.assertEqual(self.d.monitor.estado, 'averiado')
        self.d.sede.refresh_from_db()
        self.assertEqual(self.d.sede.comentarios, '')
        self.assertFalse(Sede.objects.filter(nombre='Sede oeste').exists())

    def test_sin_el_permiso_de_cambiar_no_cambia(self):
        diario = self.usuario_con_grupo('Uso diario')
        diario.groups.clear()
        diario.user_permissions.add(*Permission.objects.filter(codename__in=('add_periferico', 'view_periferico')))
        self.client.force_login(diario)
        importacion, analisis = self.sube({'Monitores': [['Fabricante *', 'Modelo *', 'Nº de inventario', 'Estado'],
                                                         [*self.fabricante_y_modelo, 'MON-0001', 'Averiado'],
                                                         [*self.fabricante_y_modelo, 'MON-0001', ''],
                                                         [*self.fabricante_y_modelo, 'MON-0101', '']]})
        cambia, repetida, nueva = self.filas(analisis)
        self.assertEqual((cambia.estado, cambia.errores), ('error', ['No tienes permiso para cambiar periféricos.']))
        self.assertEqual(repetida.estado, 'error')            # el mismo periférico dos veces en el fichero
        self.assertEqual(nueva.estado, 'nueva')
        self.assertEqual(self.importa(importacion)['cambiadas'], 0)
        self.d.monitor.refresh_from_db()
        self.assertEqual(self.d.monitor.estado, 'en_uso')

    def test_sin_cambios_no_pide_el_permiso(self):
        diario = self.usuario_con_grupo('Solo lectura')
        diario.user_permissions.add(Permission.objects.get(codename='add_periferico'))
        self.client.force_login(diario)
        _, analisis = self.sube({'Monitores': [['Fabricante *', 'Modelo *', 'Nº de inventario'],
                                               [*self.fabricante_y_modelo, 'MON-0001']]})
        self.assertEqual([(f.estado, f.errores) for f in self.filas(analisis)], [('existe', [])])
        # y una etiqueta que no existe es error, como en lo nuevo
        _, analisis = self.sube({'Monitores': [['Fabricante *', 'Modelo *', 'Nº de inventario', 'Etiquetas'],
                                               [*self.fabricante_y_modelo, 'MON-0001', 'No existe']]})
        self.assertEqual(self.filas(analisis)[0].estado, 'error')
        self.assertFalse(Etiqueta.objects.filter(nombre='No existe').exists())


class Maquinas(Cambios):
    """La regla de las máquinas, al contrato: sus campos se cambian como en las demás; lo que va a otras tablas (la
    IP, el usuario) no, y se avisa si dice otra cosa; la MAC y el acceso solo añaden."""

    def test_lo_exportado_y_vuelto_a_importar_ya_esta(self):
        r = self.abre(reverse('maquinas:maquina_exportar') + '?categoria_nombre=Sobremesa&formato=xlsx')
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                datos = {'fichero': SimpleUploadedFile('sobremesa.xlsx', r.content, content_type=TIPO_XLSX)}
                if cambios:
                    datos['cambios'] = 'on'
                analisis = self.abre(self.client.post(reverse('importacion:subir'), datos)['Location']).context['analisis']
                fila, = self.filas(analisis, 'Máquinas')
                self.assertEqual((fila.estado, fila.errores, fila.avisos), ('existe', [], []))

    def test_cambia_sus_campos_y_avisa_de_lo_demas(self):
        importacion, analisis = self.sube({'Sobremesa': [
            ['Nombre *', 'Descripción', 'RAM (GB)', 'MAC', 'IP', 'Usuario'],
            ['OFICINAPC042', 'Puesto de recepción', '32', '02:aa:bb:cc:dd:01', '10.20.0.171', 'inigo.ejemplo'],
        ]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila)[:2], ['Descripción: (vacío) → Puesto de recepción',
                                                  'Memoria (GB): (vacío) → 32'])
        # «Usuario» es el título de antes de Responsable, un campo de la máquina: cambia como los demás
        # la MAC es la suya; la IP es suya, pero no su principal: pasa a serlo
        self.assertEqual([c.campo for c in fila.cambios], ['descripcion', 'memoria_mb', 'responsable', 'ip'])
        self.assertEqual(fila.avisos, [])
        self.importa(importacion)
        self.d.pc.refresh_from_db()
        self.assertEqual((self.d.pc.descripcion, self.d.pc.memoria_mb, self.d.pc.responsable, self.d.pc.ip_principal),
                         ('Puesto de recepción', 32 * 1024, self.d.inigo, self.d.ip_pc))
