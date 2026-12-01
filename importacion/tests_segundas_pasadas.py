"""
Pruebas de las segundas pasadas («Lo creado en el mismo libro se completa siempre»): el
responsable de una sede, de una ubicación o de un grupo de personas puede ser una persona que da de alta la hoja
Personas del mismo fichero, que va detrás (las personas nombran sus sedes, ubicaciones y grupos). La fila se crea sin
él, con aviso, y se pone al acabar (proceso.Analisis._segundas_pasadas): en la importación global de la web, al
fusionar («Altas y cambios»), en importa_global y al sobrescribir. Si la fila de la persona tiene errores, la que la
nombra también (y, todo o nada, no se importa nada).
"""
import io
import tempfile
from pathlib import Path
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from nucleo.historial import modelo_eventos
from nucleo.pruebas import PruebaWeb
from personas.models import Contacto, GrupoContactos
from ubicaciones.models import Sede, Ubicacion

from . import proceso, referencias, segundo_plano
from . import tests as pruebas       # por el módulo: con la clase Importar aquí, se volverían a pasar sus pruebas
from .models import Importacion
from .pruebas import PorLaCola
from .sobrescribir import CONFIRMACION
from .tests_sobrescribir import ConCopias

# las personas que da de alta la hoja Personas, y cómo las nombran las hojas de antes: por su login, su código, su
# correo y, la que no tiene ninguno, por su nombre
PERSONAS = [['Nombre *', 'Login', 'Nº de empleado o código', 'Correo'],
            ['Jefa por su login', 'jefa.login', '', ''],
            ['Jefe por su código', '', 'SP-01', ''],
            ['Jefa por su correo', '', '', 'jefa.correo@example.org'],
            ['Jefe sin nada']]
LIBRO = {
    'Personas': PERSONAS,
    'Grupos de personas': [['Nombre *', 'Responsable'], ['Grupo de la segunda pasada', 'jefa.correo@example.org']],
    'Ubicaciones': [['Sede *', 'Nombre *', 'Responsable'], ['Sede del login', 'Sala del código', 'SP-01']],
    'Sedes': [['Nombre *', 'Responsable'], ['Sede del login', 'jefa.login'], ['Sede sin nada', 'Jefe sin nada']],
}
AVISO = 'Responsable: «{}» lo crea la hoja «Personas» de este fichero (fila {}): se pone al acabar de importar.'


def responsables():
    """{lo que tiene responsable: el nombre de su responsable} de lo que da de alta LIBRO."""
    return {**{s.nombre: s.responsable.nombre for s in Sede.objects.exclude(responsable=None)},
            **{u.nombre: u.responsable.nombre for u in Ubicacion.objects.exclude(responsable=None)},
            **{g.nombre: g.responsable.nombre for g in GrupoContactos.objects.exclude(responsable=None)}}


ESPERADOS = {'Sede del login': 'Jefa por su login', 'Sede sin nada': 'Jefe sin nada',
             'Sala del código': 'Jefe por su código', 'Grupo de la segunda pasada': 'Jefa por su correo'}


class PersonasDelLibro(TestCase):
    def test_lo_que_da_de_alta_la_hoja_personas(self):
        from . import lectura
        # el correo de la 4 lo tiene también otra, con login: es la clave de la 4
        otra = ['Otra', 'otra', '', 'jefa.correo@example.org']
        hojas, _ = lectura.lee(pruebas.excel_con({**LIBRO, 'Personas': [*PERSONAS, otra]}))
        del_libro = referencias.personas_del_libro(hojas)
        self.assertEqual({k: str(d) for k, d in del_libro.items()},
                         {'jefa.login': 'hoja «Personas», fila 2', 'sp-01': 'hoja «Personas», fila 3',
                          'jefa.correo@example.org': 'hoja «Personas», fila 4', 'jefe sin nada': 'hoja «Personas», fila 5',
                          'otra': 'hoja «Personas», fila 6',
                          # y el nombre de las que no tienen login
                          'jefe por su codigo': 'hoja «Personas», fila 3', 'jefa por su correo': 'hoja «Personas», fila 4'})
        self.assertEqual((del_libro['sp-01'].hoja, del_libro['sp-01'].fila, del_libro['sp-01'].plantilla),
                         ('Personas', 3, 'personas'))

    def test_tambien_con_otro_nombre_de_la_hoja(self):
        """Con otro nombre de la hoja Personas (Plantilla.antes: ninguna lo usa hoy, se prueba con uno inventado,
        como personas.tests_plantilla.ConOtrosNombres)."""
        from dataclasses import replace

        from . import lectura, plantillas
        plantillas.por_clave('personas')                                  # las plantillas fijas, ya calculadas
        fijas = [replace(p, antes=('Gente',)) if p.clave == 'personas' else p for p in plantillas._FIJAS]
        with mock.patch.object(plantillas, '_FIJAS', fijas):
            hojas, _ = lectura.lee(pruebas.excel_con({'Gente': PERSONAS, 'Sedes': LIBRO['Sedes']}))
            self.assertEqual(str(referencias.personas_del_libro(hojas)['jefa.login']), 'hoja «Gente», fila 2')


class EnLaWeb(PorLaCola, PruebaWeb):
    """Fusionar («Altas y cambios» de un Excel de varias hojas) se revisa y se importa en la cola (PorLaCola e
    importar())."""
    sube, comprueba, huella, filas = (pruebas.Importar.sube, pruebas.Importar.comprueba, pruebas.Importar.huella,
                                      pruebas.Importar.filas)

    def importar(self, importacion):
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': self.huella(importacion)},
                             follow=True)
        segundo_plano.atiende_pendientes()      # lo que se importa en la cola (Fusionar)
        importacion.refresh_from_db()
        return r

    def nada_guardado(self):
        self.assertFalse(Sede.objects.filter(nombre__in=['Sede del login', 'Sede sin nada']).exists())
        self.assertFalse(GrupoContactos.objects.filter(nombre='Grupo de la segunda pasada').exists())
        self.assertFalse(Contacto.objects.filter(nombre__startswith='Jef').exists())

    def test_global(self):
        importacion, analisis = self.comprueba(LIBRO)
        self.assertEqual([h.titulo for h in analisis.hojas], ['Sedes', 'Ubicaciones', 'Grupos de personas', 'Personas'])
        self.assertEqual([(h.titulo, f.estado, f.errores) for h in analisis.hojas for f in h.filas],
                         [(h.titulo, 'nueva', []) for h in analisis.hojas for f in h.filas])
        avisos = [a for h in analisis.hojas for f in h.filas for a in f.avisos]
        for texto, fila in (('jefa.login', 2), ('Jefe sin nada', 5), ('SP-01', 3), ('jefa.correo@example.org', 4)):
            self.assertIn(AVISO.format(texto, fila), avisos)
        self.nada_guardado()                # la revisión no deja nada
        # la huella de la revisión es la misma al importar (si no, Cambiada: no se importaría nada)
        self.assertEqual(proceso.analiza(bytes(importacion.contenido)).huella(), self.huella(importacion))
        self.assertContains(self.importar(importacion), 'Importado: 8 altas.')
        self.assertEqual(importacion.estado, Importacion.Estado.HECHA)
        self.assertEqual(responsables(), ESPERADOS)
        # en el historial: el alta sin responsable y el cambio que lo pone, los dos de la importación
        for obj in (Sede.objects.get(nombre='Sede del login'), Ubicacion.objects.get(nombre='Sala del código'),
                    GrupoContactos.objects.get(nombre='Grupo de la segunda pasada')):
            with self.subTest(obj=obj):
                filas = list(modelo_eventos(type(obj)).objects.filter(pgh_obj_id=obj.pk).order_by('pgh_id'))
                self.assertEqual([(e.pgh_label, e.responsable_id) for e in filas],
                                 [('insert', None), ('update', obj.responsable_id)])
                self.assertEqual({e.pgh_context.metadata['importacion'] for e in filas}, {importacion.pk})

    def test_la_fila_de_la_persona_con_un_error(self):
        libro = {**LIBRO, 'Personas': [[*PERSONAS[0], 'Activo'], [*PERSONAS[1], 'quizá'], *PERSONAS[2:]]}
        importacion, analisis = self.comprueba(libro)
        [sede, sin_nada] = self.filas(analisis, 'Sedes')
        self.assertEqual(self.filas(analisis, 'Personas')[0].estado, 'error')
        self.assertEqual((sede.estado, sin_nada.estado), ('error', 'nueva'))
        self.assertIn('Responsable: no se ha creado «jefa.login» (la fila 2 de la hoja «Personas»: mira su fila).',
                      sede.errores)
        self.importar(importacion)
        self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.nada_guardado()

    def test_la_persona_del_libro_que_ya_no_esta(self):
        """Como en su formulario, a quien ya no está (Activo = No) no se le da lo nuevo, aunque la cree el mismo
        fichero: el mismo error que si ya estuviera guardada."""
        libro = {**LIBRO, 'Personas': [[*PERSONAS[0], 'Activo'], [*PERSONAS[1], 'No'], *PERSONAS[2:]]}
        importacion, analisis = self.comprueba(libro)
        [sede, sin_nada] = self.filas(analisis, 'Sedes')
        self.assertEqual(self.filas(analisis, 'Personas')[0].estado, 'nueva')
        self.assertEqual((sede.estado, sin_nada.estado), ('error', 'nueva'))
        self.assertIn('Responsable: Esa opción no se puede elegir: ya no está o no existe.', sede.errores)
        # lo mismo que con la que ya estaba guardada
        Contacto.objects.create(nombre='Baja de antes', login='baja.antes', activo=False)
        _, analisis = self.comprueba({'Sedes': [['Nombre *', 'Responsable'], ['Sede de la baja', 'baja.antes']]})
        self.assertIn('Responsable: Esa opción no se puede elegir: ya no está o no existe.',
                      self.filas(analisis, 'Sedes')[0].errores)
        self.importar(importacion)
        self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.nada_guardado()

    def test_la_que_no_esta_en_ningun_sitio(self):
        _, analisis = self.comprueba({**LIBRO, 'Sedes': [['Nombre *', 'Responsable'], ['Sede del login', 'nadie.aqui']]})
        [sede] = self.filas(analisis, 'Sedes')
        self.assertEqual(sede.estado, 'error')
        self.assertIn('Responsable: no hay ninguna persona con el login, el código o el correo «nadie.aqui» (Personas)',
                      sede.errores)

    def test_un_csv_o_una_hoja_no(self):
        """Sin la hoja Personas en el mismo fichero (un Excel de una sola hoja), la persona tiene que estar antes."""
        _, analisis = self.comprueba({'Sedes': LIBRO['Sedes']})
        self.assertEqual([f.estado for f in self.filas(analisis, 'Sedes')], ['error', 'error'])

    def test_fusionar(self):
        """«Altas y cambios»: una sede que ya está pasa a tener como responsable a una persona nueva del libro."""
        r = self.sube(pruebas.excel_con({'Sedes': [['Nombre *', 'Responsable'], ['Sede central', 'jefa.login']],
                                         'Personas': PERSONAS}))
        self.assertEqual(r.status_code, 302)
        importacion = Importacion.objects.order_by('-pk').first()
        importacion.modo = Importacion.Modo.CAMBIOS
        importacion.save(update_fields=['modo'])
        analisis = self.abre(importacion.get_absolute_url()).context['analisis']
        [sede] = self.filas(analisis, 'Sedes')
        self.assertEqual((sede.estado, [str(c) for c in sede.cambios]),
                         ('cambia', ['Responsable: (vacío) → jefa.login (lo crea la hoja «Personas»: se pone al '
                                     'acabar)']))
        self.assertIn(AVISO.format('jefa.login', 2), sede.avisos)
        self.assertIsNone(Sede.objects.get(nombre='Sede central').responsable)
        self.importar(importacion)
        self.assertEqual(importacion.estado, Importacion.Estado.HECHA)
        self.assertEqual(Sede.objects.get(nombre='Sede central').responsable.login, 'jefa.login')


class EnImportaGlobal(ConCopias, TestCase):
    def fichero(self, libro=None):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        fichero = Path(carpeta.name) / 'libro.xlsx'
        fichero.write_bytes(pruebas.excel_con(libro or LIBRO))
        return str(fichero)

    def importa(self, fichero, **opciones):
        salida, errores = io.StringIO(), io.StringIO()
        try:
            call_command('importa_global', fichero, stdout=salida, stderr=errores, **opciones)
        except CommandError as e:
            raise AssertionError(f'{e}\n{errores.getvalue()}') from None
        return salida.getvalue()

    def test_importa_global(self):
        self.importa(self.fichero())
        self.assertEqual(responsables(), ESPERADOS)

    def test_la_fila_de_la_persona_con_un_error(self):
        libro = {**LIBRO, 'Personas': [[*PERSONAS[0], 'Activo'], [*PERSONAS[1], 'quizá'], *PERSONAS[2:]]}
        errores = io.StringIO()
        with self.assertRaises(CommandError):
            call_command('importa_global', self.fichero(libro), stdout=io.StringIO(), stderr=errores)
        self.assertIn('Hoja «Sedes», fila 2: Responsable: no se ha creado «jefa.login» (la fila 2 de la hoja '
                      '«Personas»: mira su fila).', errores.getvalue())
        self.assertFalse(Sede.objects.exists())

    def test_la_persona_del_libro_que_ya_no_esta(self):
        """importa_global carga lo que hay tal cual: el responsable que ya no está también."""
        libro = {**LIBRO, 'Personas': [[*PERSONAS[0], 'Activo'], [*PERSONAS[1], 'No'], *PERSONAS[2:]]}
        self.importa(self.fichero(libro))
        self.assertEqual(responsables(), ESPERADOS)
        self.assertFalse(Sede.objects.get(nombre='Sede del login').responsable.activo)

    def test_sobrescribir(self):
        Sede.objects.create(nombre='Sede de antes')
        self.importa(self.fichero(), sobrescribir=True, confirmacion=CONFIRMACION)
        self.assertEqual(responsables(), ESPERADOS)
        self.assertFalse(Sede.objects.filter(nombre='Sede de antes').exists())
        self.assertEqual(len(self.hechas()), 1)

    def test_fusionar(self):
        Sede.objects.create(nombre='Sede del login')
        salida = self.importa(self.fichero(), fusionar=True)
        self.assertIn('Sedes: 1 alta, 1 cambio', salida)
        self.assertEqual(responsables(), ESPERADOS)
