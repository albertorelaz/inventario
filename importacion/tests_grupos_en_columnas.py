"""
Pruebas de los grupos de personas en las columnas de las plantillas (el nombre no se repite en toda la base y la revisión
propone un nombre compuesto):
- «Usada por» de Aplicaciones y el Departamento de Licencias (Regla.grupo): cada grupo por su ruta («Informática /
  Sistemas») o solo por su nombre, sin mirar mayúsculas ni tildes; la «/» pegada, el nombre que está en otro sitio y
  el que no existe dan un error que dice por qué; también los que crea la hoja «Grupos de personas» del mismo libro;
- la exportación los escribe por su ruta, y lo exportado vuelve «Ya está» (también con uno dentro de otro);
- en «Altas y cambios», un grupo se cambia de sitio con la columna ID de lo exportado («Dentro de: A → B»), sin
  ciclos; sin ID, un nombre que ya está en otro sitio sigue siendo el error que propone un nombre compuesto;
- las plantillas automáticas buscan los grupos igual (ReglaFormulario: de_personas).
Todo con datos inventados.
"""
import csv
import io
from unittest import mock

from django import forms

from aplicaciones.models import Aplicacion
from licencias.models import Licencia
from nucleo.ficha import url_de
from personas.models import GrupoContactos

from . import proceso, valores as v
from .automaticas import ReglaFormulario
from .plantillas import por_clave
from .reglas import Pendiente
from .tests import excel_con
from .tests_cambios import Cambios

DONDE = ' (Personas → Grupos de personas)'
NO_HAY = f'no hay ningún grupo de personas «Grupo que no está»{DONDE}'
PEGADA = ('no hay ningún grupo de personas «Informática/Sistemas»: los niveles se separan con « / », con espacios '
          f'(«Informática / Sistemas»){DONDE}')
OTRO_SITIO = ('no hay ningún grupo de personas «Dirección / Sistemas»: «Sistemas» está en «Informática / Sistemas» (se '
              f'escribe con su ruta desde el de más arriba, o solo con su nombre){DONDE}')


class ConGrupos(Cambios):
    """Informática > Sistemas > Microinformática y Dirección > Secretaría (y la «Unidad de Pruebas» de los datos de
    prueba)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        crea = GrupoContactos.objects.create
        cls.informatica = crea(nombre='Informática')
        cls.sistemas = crea(nombre='Sistemas', padre=cls.informatica)
        cls.micro = crea(nombre='Microinformática', padre=cls.sistemas)
        cls.direccion = crea(nombre='Dirección')
        cls.secretaria = crea(nombre='Secretaría', padre=cls.direccion)

    def exporta(self, modelo):
        return self.abre(url_de(modelo, 'exportar') + '?formato=csv').content.decode('utf-8-sig')


class EnLasColumnas(ConGrupos):
    def test_usada_por(self):
        importacion, analisis = self.sube({'Aplicaciones': [
            ['Nombre *', 'Usada por'],
            ['APP-RUTA', 'Informática / Sistemas'],
            ['APP-NOMBRE', 'microinformatica'],                 # sin tildes ni mayúsculas
            ['APP-VARIOS', 'informática /sistemas / Microinformática, Secretaría'],
            ['APP-PEGADA', 'Informática/Sistemas'],
            ['APP-OTRO-SITIO', 'Dirección / Sistemas'],
            ['APP-NO', 'Secretaría, Grupo que no está']]}, cambios=False)
        filas = {f.texto: f for f in self.filas(analisis)}
        self.assertEqual({n: f.estado for n, f in filas.items()},
                         {'APP-RUTA': 'nueva', 'APP-NOMBRE': 'nueva', 'APP-VARIOS': 'nueva', 'APP-PEGADA': 'error',
                          'APP-OTRO-SITIO': 'error', 'APP-NO': 'error'})
        self.assertEqual(filas['APP-PEGADA'].errores, [f'Usada por: {PEGADA}'])
        self.assertEqual(filas['APP-OTRO-SITIO'].errores, [f'Usada por: {OTRO_SITIO}'])
        self.assertEqual(filas['APP-NO'].errores, [f'Usada por: {NO_HAY}'])
        self.importa(importacion)
        usada = {a.nombre: [str(g) for g in a.usada_por.all()]
                 for a in Aplicacion.objects.filter(nombre__startswith='APP-')}
        self.assertEqual(usada, {'APP-RUTA': ['Informática / Sistemas'],
                                 'APP-NOMBRE': ['Informática / Sistemas / Microinformática'],
                                 'APP-VARIOS': ['Dirección / Secretaría', 'Informática / Sistemas / Microinformática']})

    def test_departamento(self):
        importacion, analisis = self.sube({'Licencias': [
            ['Producto *', 'Departamento'],
            ['Por su ruta', 'informatica / SISTEMAS / microinformática'], ['Por su nombre', 'Secretaria'],
            ['Pegada', 'Informática/Sistemas'], ['En otro sitio', 'Dirección / Sistemas'],
            ['Que no está', 'Grupo que no está']]}, cambios=False)
        filas = {f.texto: f for f in self.filas(analisis)}
        self.assertEqual([f.estado for f in filas.values()], ['nueva', 'nueva', 'error', 'error', 'error'])
        self.assertEqual(filas['Pegada'].errores, [f'Departamento: {PEGADA}'])
        self.assertEqual(filas['En otro sitio'].errores, [f'Departamento: {OTRO_SITIO}'])
        self.assertEqual(filas['Que no está'].errores, [f'Departamento: {NO_HAY}'])
        self.importa(importacion)
        self.assertEqual(Licencia.objects.get(producto='Por su ruta').departamento, self.micro)
        self.assertEqual(Licencia.objects.get(producto='Por su nombre').departamento, self.secretaria)

    def test_ambiguo(self):
        """Dos que solo cambian en las tildes (la base los deja): el que está escrito igual o, si no, un error con sus
        rutas."""
        for nombre in ('Atencion', 'Atención'):
            GrupoContactos.objects.create(nombre=nombre, padre=self.direccion)
        _, analisis = self.sube({'Licencias': [['Producto *', 'Departamento'], ['Igual', 'atención'],
                                               ['Ninguno igual', 'ATENCÍON']]}, cambios=False)
        igual, ninguno = self.filas(analisis)
        self.assertEqual((igual.estado, str(igual.datos['departamento'])), ('nueva', 'Dirección / Atención'))
        self.assertEqual(ninguno.estado, 'error')
        self.assertIn('Departamento: hay varios grupos de personas «ATENCÍON»: escribe cuál con su ruta (',
                      ninguno.errores[0])
        self.assertIn('«Dirección / Atencion»', ninguno.errores[0])

    def test_los_que_crea_una_hoja_anterior_del_mismo_libro(self):
        """En la importación global en la web, la hoja «Grupos de personas» se guarda antes de revisar las demás: sus
        grupos se citan por su ruta o por su nombre."""
        importacion, analisis = self.sube({
            'Grupos de personas': [['Nombre *', 'Dentro de'], ['Atención', 'Dirección'], ['Ventanilla', 'Atención']],
            'Aplicaciones': [['Nombre *', 'Usada por'],
                             ['APP-ATENCION', 'Dirección / Atención / Ventanilla, atencion']],
            'Licencias': [['Producto *', 'Departamento'], ['Licencia de atención', 'Dirección / Atención']]},
            cambios=False)
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['nueva'] * 4,
                         [f.errores for h in analisis.hojas for f in h.filas])
        self.assertEqual(self.importa(importacion)['errores'], 0)
        self.assertEqual([str(g) for g in Aplicacion.objects.get(nombre='APP-ATENCION').usada_por.all()],
                         ['Dirección / Atención', 'Dirección / Atención / Ventanilla'])
        self.assertEqual(str(Licencia.objects.get(producto='Licencia de atención').departamento),
                         'Dirección / Atención')

    def test_los_del_mismo_libro_antes_de_guardarlos(self):
        """Sin guardar antes la hoja de los grupos (Pendiente, por su ruta o su nombre): real() da el de verdad al
        crearlo."""
        sin_guardar = mock.patch.object(proceso.Analisis, '_revisa_global',
                                        lambda self, contenido, hojas, guarda: self._revisa(hojas))
        with sin_guardar:
            analisis = proceso.Analisis(excel_con({
                'Grupos de personas': [['Nombre *', 'Dentro de'], ['Atención', 'Dirección']],
                'Aplicaciones': [['Nombre *', 'Usada por'], ['APP-PENDIENTE', 'Dirección / Atención']],
                'Licencias': [['Producto *', 'Departamento'], ['Licencia pendiente', 'ATENCION']]}))
        self.assertFalse(GrupoContactos.objects.filter(nombre='Atención').exists())
        app, = self.filas(analisis, 'Aplicaciones')
        licencia, = self.filas(analisis, 'Licencias')
        self.assertEqual((app.datos['usada_por'], licencia.datos['departamento']),
                         ([Pendiente('personas.GrupoContactos', 'Atención')],
                          Pendiente('personas.GrupoContactos', 'Atención')))
        proceso._crea(analisis.hojas, analisis.resultado)
        self.assertEqual(analisis.resultado['errores'], 0, analisis.resultado)
        atencion = GrupoContactos.objects.get(nombre='Atención')
        self.assertEqual(list(Aplicacion.objects.get(nombre='APP-PENDIENTE').usada_por.all()), [atencion])
        self.assertEqual(Licencia.objects.get(producto='Licencia pendiente').departamento, atencion)

    def test_la_ayuda_de_las_columnas(self):
        for plantilla, campo in (('aplicaciones', 'usada_por'), ('licencias', 'departamento')):
            columna = next(c for c in por_clave(plantilla).columnas if c.campo == campo)
            self.assertIn('por su ruta («Informática / Sistemas») o solo por su nombre', columna.ayuda)


class LoExportadoVuelve(ConGrupos):
    """La exportación escribe los grupos por su ruta (también uno dentro de otro) y lo exportado vuelve «Ya está» en
    los dos modos."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.d.wiki.usada_por.set([cls.micro, cls.secretaria])
        Licencia.objects.filter(pk=cls.d.licencia_perpetua.pk).update(departamento=cls.sistemas)

    def test_ida_y_vuelta(self):
        for modelo, plantilla, clave, columna, esperado in (
                (Aplicacion, 'aplicaciones', 'Nombre *', 'Usada por',
                 {'WIKI': 'Dirección / Secretaría, Informática / Sistemas / Microinformática'}),
                (Licencia, 'licencias', 'Producto *', 'Departamento',
                 {self.d.licencia_perpetua.producto: 'Informática / Sistemas'})):
            texto = self.exporta(modelo)
            filas = {f[clave]: f[columna] for f in csv.DictReader(io.StringIO(texto), delimiter=';')}
            for nombre, celda in esperado.items():
                self.assertEqual(filas[nombre], celda)
            for cambios in (False, True):
                with self.subTest(plantilla=plantilla, cambios=cambios):
                    _, analisis = self.sube(csv_=texto, plantilla=plantilla, cambios=cambios)
                    revisadas = self.filas(analisis)
                    self.assertEqual({f.estado for f in revisadas}, {'existe'},
                                     [(f.errores, self.cambios(f)) for f in revisadas])


class CambiarDeSitio(ConGrupos):
    """«Altas y cambios»: con el ID de lo exportado, un grupo se cambia de sitio; sin él, un nombre que ya está en otro
    sitio es un error que propone un nombre compuesto (el nombre no se repite en toda la base)."""

    def exportado(self, **dentro_de):
        """Lo exportado de los grupos, con el «Dentro de» de los que se dicen cambiado: {nombre: nuevo «Dentro de»}."""
        filas = list(csv.reader(io.StringIO(self.exporta(GrupoContactos)), delimiter=';'))
        cabecera = filas[0]
        nombre, padre = cabecera.index('Nombre *'), cabecera.index('Dentro de')
        for fila in filas[1:]:
            if fila[nombre] in dentro_de:
                fila[padre] = dentro_de[fila[nombre]]
        salida = io.StringIO()
        csv.writer(salida, delimiter=';', lineterminator='\r\n').writerows(filas)
        return salida.getvalue()

    def revisa(self, texto, cambios=True):
        importacion, analisis = self.sube(csv_=texto, plantilla='grupos-de-personas', cambios=cambios)
        return importacion, {f.texto: f for f in self.filas(analisis)}

    def test_con_su_id_se_cambia_de_sitio(self):
        puestos = GrupoContactos.objects.create(nombre='Puestos', padre=self.micro)
        importacion, filas = self.revisa(self.exportado(**{'Microinformática': 'Dirección'}))
        movido = filas['Dirección / Microinformática']
        self.assertEqual((movido.estado, self.cambios(movido)),
                         ('cambia', ['Dentro de: Informática / Sistemas → Dirección']), movido.errores)
        self.assertEqual({f.estado for t, f in filas.items() if f is not movido}, {'existe'})
        self.importa(importacion)
        micro = GrupoContactos.objects.get(pk=self.micro.pk)
        self.assertEqual((micro.padre, micro.ruta), (self.direccion, 'Dirección / Microinformática'))
        self.assertEqual(GrupoContactos.objects.get(pk=puestos.pk).ruta, 'Dirección / Microinformática / Puestos')
        # en «Solo altas», lo que ya está no se toca
        _, filas = self.revisa(self.exportado(**{'Microinformática': 'Informática'}), cambios=False)
        self.assertEqual({f.estado for f in filas.values()}, {'existe'})
        self.assertEqual(GrupoContactos.objects.get(pk=self.micro.pk).padre, self.direccion)

    def test_sin_dar_la_vuelta(self):
        _, filas = self.revisa(self.exportado(**{'Informática': 'Informática / Sistemas / Microinformática'}))
        f = filas['Informática / Sistemas / Microinformática / Informática']
        self.assertEqual(f.estado, 'error')
        self.assertIn('Dentro de: Un grupo no puede estar dentro de sí mismo ni de uno de los que tiene dentro.',
                      f.errores)

    def test_sin_id_propone_un_nombre_compuesto(self):
        texto = 'Nombre *;Dentro de\r\nMicroinformática;Dirección\r\n'
        for cambios in (False, True):
            _, filas = self.revisa(texto, cambios=cambios)
            f, = filas.values()
            self.assertEqual(f.estado, 'error')
            self.assertIn('Ya hay un grupo de personas que se llama así (aunque cambien las mayúsculas): '
                          '«Informática / Sistemas / Microinformática». El nombre no se repite en toda la base, aunque '
                          'esté dentro de otro grupo: si es otro, ponle uno compuesto con el del grupo que lo contiene, '
                          'como «Dirección - Microinformática».', ' '.join(f.errores))
        self.assertEqual(GrupoContactos.objects.get(pk=self.micro.pk).padre, self.sistemas)


class EnLasAutomaticas(ConGrupos):
    """ReglaFormulario busca los grupos como las plantillas escritas (personas.grupos.busca): una columna de un grupo
    (un enlace, y varios separados por comas) de cualquier plantilla automática."""

    def regla(self):
        analisis = mock.Mock(grande=False, pendientes={}, sin_topes=False)
        return ReglaFormulario(analisis, por_clave('sedes'))

    def test_uno_y_varios(self):
        regla = self.regla()
        uno = forms.ModelChoiceField(queryset=GrupoContactos.objects.all())
        varios = forms.ModelMultipleChoiceField(queryset=GrupoContactos.objects.all())
        self.assertEqual(regla.convierte('grupo', uno, 'informatica / sistemas', {}), str(self.sistemas.pk))
        self.assertEqual(regla.convierte('grupo', uno, 'Secretaría', {}), str(self.secretaria.pk))
        self.assertEqual(regla.convierte('grupos', varios, 'Microinformática, Dirección / Secretaría', {}),
                         [str(self.micro.pk), str(self.secretaria.pk)])
        for bruto, mensaje in (('Informática/Sistemas', PEGADA), ('Dirección / Sistemas', OTRO_SITIO),
                               ('Grupo que no está', NO_HAY)):
            for campo in (uno, varios):
                with self.subTest(bruto=bruto, campo=type(campo).__name__):
                    with self.assertRaises(v.Invalido) as e:
                        regla.convierte('grupo', campo, bruto, {})
                    self.assertEqual(str(e.exception), mensaje)
        # lo que crea una hoja anterior del mismo libro (uno), al crear
        regla.a.pendientes = {'personas.GrupoContactos': {v.clave('Atención'): {'nombre': 'Atención'}}}
        pendientes = {}
        self.assertEqual(regla.convierte('grupo', uno, 'atencion', pendientes, {}), '')
        self.assertEqual(pendientes, {'grupo': ('personas.GrupoContactos', 'Atención')})
        atencion = GrupoContactos.objects.create(nombre='Atención', padre=self.direccion)
        self.assertEqual(regla._con_lo_creado({}, pendientes)['grupo'], str(atencion.pk))
        self.assertEqual(regla.busca(GrupoContactos, 'Dirección / Atención'), atencion)
