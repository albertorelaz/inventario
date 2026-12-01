"""
Pruebas de la columna ID: la primera de todas las plantillas y exportaciones,
«<tabla>-<número>@<instalación>», con la que la importación reconoce cada fila aunque cambie todo lo demás.
- sale en las exportaciones (CSV y Excel) y, vacía, en las plantillas;
- de esta instalación y tabla: la fila es esa (renombrar en «Altas y cambios»; en «Solo altas», «Ya está») y gana a
  lo que diga su clave, con aviso;
- de otra tabla, de una fila que ya no existe o algo que no es un ID: error de la fila; de otra instalación: no vale
  aquí, y la fila se busca por su clave, con aviso.
Todo con datos inventados.
"""
import csv
import io
import uuid

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from aplicaciones.models import Aplicacion
from maquinas.models import Maquina
from nucleo.models import Ajustes
from perifericos.models import Periferico
from ubicaciones.models import Sede

from . import proceso, tests_cambios
from .models import Importacion
from .reglas import lee_texto_id, texto_id
from .tests import excel_con


def instalacion():
    return Ajustes.actuales().id_instalacion


def filas_csv(texto):
    return list(csv.reader(io.StringIO(texto), delimiter=';'))


def a_csv(filas):
    salida = io.StringIO()
    csv.writer(salida, delimiter=';', lineterminator='\r\n').writerows(filas)
    return salida.getvalue()


class ColumnaID(tests_cambios.Cambios):
    def exporta_sedes(self):
        return filas_csv(self.abre(reverse('ubicaciones:sede_exportar') + '?formato=csv').content.decode('utf-8-sig'))

    def test_texto_del_id(self):
        texto = texto_id(self.d.sede, instalacion())
        self.assertEqual(texto, f'sede-{self.d.sede.pk}@{instalacion()}')
        self.assertEqual(lee_texto_id(f' {texto.upper()} '), ('sede', self.d.sede.pk, instalacion()))
        for malo in ('', 'sede-1', '23@' + str(instalacion()), 'sede-x@' + str(instalacion()), 'sede-1@no-es-un-uuid'):
            with self.subTest(malo):
                self.assertIsNone(lee_texto_id(malo))

    def test_en_las_exportaciones_y_las_plantillas(self):
        cabecera, fila = self.exporta_sedes()
        self.assertEqual((cabecera[:2], fila[0]), (['ID', 'Nombre *'], texto_id(self.d.sede, instalacion())))
        r = self.abre(reverse('perifericos:periferico_exportar') + f'?tipo={self.d.tipo_monitor.pk}&formato=xlsx')
        hoja = load_workbook(io.BytesIO(r.content))['Periféricos']
        self.assertEqual((hoja['A1'].value, hoja['A2'].value), ('ID', texto_id(self.d.monitor, instalacion())))
        # la plantilla la lleva vacía, también la de todas las plantillas y su Léeme
        hoja = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantilla', args=['sedes'])).content))['Sedes']
        self.assertEqual((hoja['A1'].value, hoja['A2'].value), ('ID', None))
        libro = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantillas')).content))
        self.assertTrue(all(libro[h]['A1'].value == 'ID' for h in libro.sheetnames if h not in ('Léeme', 'Listas')))
        leeme = '\n'.join(str(c.value) for fila in libro['Léeme'].iter_rows() for c in fila if c.value)
        self.assertIn('La columna ID la pone la exportación', leeme)
        self.assertContains(self.abre(reverse('importacion:plantilla_csv', args=['sedes'])), 'ID;Nombre *;')

    def test_renombrar_una_sede_por_su_id(self):
        norte = Sede.objects.create(nombre='Sede norte')
        cabecera, *filas = self.exporta_sedes()
        nombre = cabecera.index('Nombre *')
        for fila in filas:
            fila[nombre] = {'Sede central': 'Sede principal', 'Sede norte': 'Sede septentrional'}[fila[nombre]]
        texto = a_csv([cabecera, *filas])
        # «Solo altas»: la reconoce y no la toca
        _, analisis = self.sube(csv_=texto, plantilla='sedes', cambios=False)
        self.assertEqual([(f.estado, f.existente, f.por) for f in self.filas(analisis)],
                         [('existe', self.d.sede, 'el mismo ID'), ('existe', norte, 'el mismo ID')])
        # «Altas y cambios»: renombra las dos, sin crear ninguna
        importacion, analisis = self.sube(csv_=texto, plantilla='sedes')
        self.assertEqual([self.cambios(f) for f in self.filas(analisis)],
                         [['Nombre: Sede central → Sede principal'], ['Nombre: Sede norte → Sede septentrional']])
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas']), (0, 2))
        self.assertEqual(sorted(Sede.objects.values_list('nombre', flat=True)), ['Sede principal', 'Sede septentrional'])

    def test_el_id_gana_a_la_clave(self):
        norte = Sede.objects.create(nombre='Sede norte', codigo='NOR1')
        id_ = texto_id(self.d.sede, instalacion())
        _, analisis = self.sube({'Sedes': [['ID', 'Nombre *', 'Código'], [id_, 'Sede norte', 'MAD1']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.existente, fila.por), (self.d.sede, 'el mismo ID'))
        self.assertIn('Por su ID es «Sede central»; por la misma nombre sería «Sede norte»: vale el ID.', fila.avisos)
        # y la sede del ID no se puede llamar como la otra
        self.assertEqual(fila.estado, 'error')
        self.assertIn('Nombre: Ya hay una sede con ese nombre (aunque cambien las mayúsculas).', fila.errores)
        norte.refresh_from_db()
        self.assertEqual(norte.codigo, 'NOR1')

    def test_id_de_otra_tabla(self):
        id_ = texto_id(self.d.pc, instalacion())
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                _, analisis = self.sube({'Sedes': [['ID', 'Nombre *'], [id_, 'Sede central']]}, cambios=cambios)
                fila, = self.filas(analisis)
                self.assertEqual(fila.estado, 'error')
                self.assertEqual(fila.errores[0], f'ID: «{id_}» es de otra tabla (maquina), no de sedes: ¿se copió '
                                                  'de otra hoja?')

    def test_id_de_otra_instalacion(self):
        otra = uuid.uuid4()
        _, analisis = self.sube({'Sedes': [['ID', 'Nombre *', 'Comentarios'],
                                           [f'sede-{self.d.sede.pk}@{otra}', 'Sede norte', 'Nueva'],
                                           [f'sede-999@{otra}', 'Sede central', 'Edificio principal']]})
        nueva, ya = self.filas(analisis)
        aviso = 'es de otra instalación: aquí no vale, y la fila se busca por lo demás (su nombre, su nº de serie...).'
        # no es la sede de ese número: se busca por su nombre
        self.assertEqual((nueva.estado, nueva.existente), ('nueva', None))
        self.assertEqual(nueva.avisos[0], f'El ID «sede-{self.d.sede.pk}@{otra}» {aviso}')
        self.assertEqual((ya.estado, ya.existente, ya.por), ('cambia', self.d.sede, 'la misma nombre'))
        self.assertTrue(ya.avisos[0].endswith(aviso))

    def test_id_de_una_fila_borrada(self):
        borrada = Sede.objects.create(nombre='Sede cerrada')
        id_ = texto_id(borrada, instalacion())
        borrada.delete()
        _, analisis = self.sube({'Sedes': [['ID', 'Nombre *'], [id_, 'Sede cerrada']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('error', [
            f'ID: «{id_}» ya no está en el inventario (se borró): para darlo de alta otra vez, deja el ID vacío.']))
        self.assertFalse(Sede.objects.filter(nombre='Sede cerrada').exists())

    def test_lo_que_no_es_un_id(self):
        _, analisis = self.sube({'Sedes': [['ID', 'Nombre *'], ['23', 'Sede norte'], ['(borrar)', 'Sede central'],
                                           ['', 'Sede sur']]})
        numero, borrar, vacio = self.filas(analisis)
        self.assertEqual((numero.estado, numero.errores), ('error', [
            'ID: «23» no es un ID de una exportación (tabla-número@instalación): en lo nuevo, déjalo vacío.']))
        self.assertEqual(borrar.estado, 'error')
        self.assertIn('ID: «(borrar)» no vale aquí', borrar.errores[0])
        self.assertEqual(vacio.estado, 'nueva')                          # vacío: lo nuevo

    def test_el_mismo_id_dos_veces(self):
        id_ = texto_id(self.d.sede, instalacion())
        _, analisis = self.sube({'Sedes': [['ID', 'Nombre *', 'Comentarios'], [id_, 'Sede uno', 'a'],
                                           [id_, 'Sede dos', 'b']]})
        primera, segunda = self.filas(analisis)
        self.assertEqual(primera.estado, 'cambia')
        self.assertEqual((segunda.estado, segunda.errores), (
            'error', ['Repetida en el fichero: «Sede central» ya está en la hoja «Sedes», fila 2.']))

    def test_una_consulta_para_toda_la_hoja(self):
        sedes = [Sede.objects.create(nombre=f'Sede {n:02}') for n in range(12)]

        def consultas(cuantas):
            contenido = excel_con({'Sedes': [['ID', 'Nombre *'], *[[texto_id(s, instalacion()), s.nombre]
                                                                   for s in sedes[:cuantas]]]})
            with CaptureQueriesContext(connection) as capturadas:
                proceso.Analisis(contenido, modo=Importacion.Modo.ALTAS)
            return sum(1 for q in capturadas.captured_queries if 'FROM "ubicaciones_sede"' in q['sql']
                       and '"ubicaciones_sede"."id" IN' in q['sql'])
        self.assertEqual((consultas(2), consultas(12)), (1, 1))


class EnLasReglasEscritas(tests_cambios.Cambios):
    """Las reglas escritas a mano: la de periféricos y la de máquinas llaman a existe() aunque no encuentren la fila
    por su clave; las que no (aplicaciones), el motor la da igual por la del ID."""

    def test_un_periferico_con_otro_numero_de_inventario(self):
        r = self.abre(reverse('perifericos:periferico_exportar') + f'?tipo={self.d.tipo_monitor.pk}&formato=xlsx')
        libro = load_workbook(io.BytesIO(r.content))
        hoja = libro['Periféricos']
        columna = next(c.column for c in hoja[1] if c.value == 'Nº de inventario')
        hoja.cell(2, columna, 'MON-0002')
        salida = io.BytesIO()
        libro.save(salida)
        importacion, analisis = self.sube_libro(salida.getvalue())
        fila, = self.filas(analisis, 'Periféricos')
        self.assertEqual((fila.estado, fila.existente, fila.por), ('cambia', self.d.monitor, 'el mismo ID'))
        self.assertEqual(self.cambios(fila), ['Nº de inventario: MON-0001 → MON-0002'])
        self.importa(importacion)
        self.assertEqual(Periferico.objects.get(pk=self.d.monitor.pk).num_inventario, 'MON-0002')

    def test_una_maquina_renombrada(self):
        id_ = texto_id(self.d.pc, instalacion())
        importacion, analisis = self.sube({'Sobremesa': [['ID', 'Nombre *'], [id_, 'OFICINAPC043']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.existente, fila.por), ('cambia', self.d.pc, 'el mismo ID'))
        self.assertEqual(self.cambios(fila), ['Nombre: OFICINAPC042 → OFICINAPC043'])
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(pk=self.d.pc.pk).nombre, 'OFICINAPC043')

    def test_una_regla_que_no_llama_a_existe_sin_encontrarla(self):
        id_ = texto_id(self.d.wiki, instalacion())
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                _, analisis = self.sube({'Aplicaciones': [['ID', 'Nombre *'], [id_, 'WIKI-NUEVA']]}, cambios=cambios)
                fila, = self.filas(analisis)
                self.assertEqual((fila.existente, fila.por), (self.d.wiki, 'el mismo ID'))
                self.assertNotEqual(fila.estado, 'nueva')
        self.assertFalse(Aplicacion.objects.filter(nombre='WIKI-NUEVA').exists())

    def sube_libro(self, contenido):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from .vistas import TIPO_XLSX
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('monitores.xlsx', contenido, content_type=TIPO_XLSX), 'cambios': 'on'})
        return Importacion.objects.order_by('-pk').first(), self.abre(r['Location']).context['analisis']
