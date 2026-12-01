"""
Pruebas de las personas en las columnas de las plantillas escritas y en su exportación (importacion/referencias.py:
cómo se identifica a una persona): el Responsable técnico y el funcional de Aplicaciones, el Responsable y «Asignada a
personas» de Licencias, la Persona de Asignaciones de licencias y el
Responsable de Certificados; y en las plantillas automáticas, el Responsable de Sedes,
Ubicaciones y Grupos de personas, con su lista desplegable por la clave de cada persona.
- cada celda: la persona cuya clave es ese texto (lo primero que tenga de login, código y correo), si no (login →
  código → correo), «clave · nombre» y, sin login, su nombre si es la única sin login que se llama así;
- una persona que ya no está se acepta con su aviso en lo nuevo, y sin él en lo que ya está y en importa_global (en las
  automáticas, lo nuevo lo decide su formulario, que no la ofrece);
- la exportación escribe a cada persona por su clave (o, sin clave, por su nombre), y lo exportado vuelve «Ya está».
Todo con datos inventados (example.org).
"""
import csv
import io
from datetime import date
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from licencias.models import AsignacionLicencia, Licencia
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import ConsultasFijas
from personas import busqueda
from personas.models import Contacto, GrupoContactos
from ubicaciones.models import Sede, Ubicacion

from . import proceso, referencias
from .tests import excel_con
from .tests_cambios import Cambios

VARIAS_CON_EL_CORREO = ('hay varias personas con el correo «comun@example.org»: «luis.gil · Luis Gil», «eva.mar · Eva '
                        'Mar»: escribe su login (o ponle un login o un código)')
VARIAS_SIN_LOGIN = ('hay varias personas sin login que se llaman «Repetido Sinlogin»: «Repetido Sinlogin», «Repetido '
                    'Sinlogin (R-2)»: escribe su código o su correo (o ponle un login o un código)')


def no_hay(texto):
    return f'no hay ninguna persona con el login, el código o el correo «{texto}» (Personas)'


def personas(cls):
    """Las personas de las pruebas (con el ORM): cls.ana, cls.por_correo..."""
    crea = Contacto.objects.create
    cls.ana = crea(nombre='Ana Gil', login='ana.gil', codigo='E-1', correo='ana.gil@example.org')
    cls.luis = crea(nombre='Luis Gil', login='luis.gil', codigo='E-2', correo='comun@example.org')
    cls.eva = crea(nombre='Eva Mar', login='eva.mar', correo='comun@example.org')
    # el login de una es el correo de otra (gana el login)
    cls.pablo = crea(nombre='Pablo Login', login='pablo@example.org')
    crea(nombre='Pablo Correo', login='pablo.b', correo='pablo@example.org')
    # sin login: su clave es su correo o su código, que tiene también otra con login (gana la de la clave)
    cls.por_correo = crea(nombre='Rosa Sin Login', correo='compartido@example.org')
    cls.rosa = crea(nombre='Rosa Con Login', login='rosa.l', correo='compartido@example.org')
    cls.por_codigo = crea(nombre='Técnico Externo', codigo='PRV-7')
    crea(nombre='Otro Externo', login='ext.dos', codigo='PRV-7')
    # sin login, código ni correo: por su nombre, si es la única sin login que se llama así
    cls.solo_nombre = crea(nombre='Solo Nombre')
    crea(nombre='Repetido Sinlogin')
    crea(nombre='Repetido Sinlogin', codigo='R-2')
    # ya no está
    cls.baja = crea(nombre='Persona De Baja', login='baja.persona', activo=False)


# (lo que dice la celda, la persona que es)
BUENAS = [('ana.gil', 'ana'), ('e-1', 'ana'), ('Ana.Gil@Example.org', 'ana'), ('E-2', 'luis'),
          ('pablo@example.org', 'pablo'), ('compartido@example.org', 'por_correo'), ('PRV-7', 'por_codigo'),
          ('ana.gil · Ana Gil', 'ana'), ('ANA.GIL ·  ana gil', 'ana'), ('Solo Nombre', 'solo_nombre'),
          ('Técnico Externo', 'por_codigo'), ('baja.persona', 'baja')]
# (lo que dice la celda, el error)
MALAS = [('comun@example.org', VARIAS_CON_EL_CORREO), ('Repetido Sinlogin', VARIAS_SIN_LOGIN),
         ('ana.gil · Otra Persona', no_hay('ana.gil · Otra Persona')), ('nadie.nunca', no_hay('nadie.nunca')),
         ('Ana Gil', no_hay('Ana Gil'))]       # por el nombre, solo las que no tienen login


class Referencias(TestCase):
    """importacion.referencias.persona y texto_persona, sin plantillas."""

    @classmethod
    def setUpTestData(cls):
        personas(cls)

    def test_las_que_se_encuentran(self):
        for texto, quien in BUENAS:
            with self.subTest(texto):
                self.assertEqual(referencias.persona(texto), getattr(self, quien))
        self.assertIsNone(referencias.persona(''))
        self.assertIsNone(referencias.persona(None))
        # entre las que se dice (la consulta): el correo de dos, sin una, ya no es ambiguo
        self.assertEqual(referencias.persona('comun@example.org', consulta=Contacto.objects.exclude(pk=self.eva.pk)),
                         self.luis)

    def test_las_que_no(self):
        for texto, mensaje in MALAS:
            with self.subTest(texto):
                with self.assertRaises((busqueda.NoEncontrada, busqueda.Ambigua)) as e:
                    referencias.persona(texto)
                self.assertEqual(str(e.exception), mensaje)
        with self.assertRaises(busqueda.Ambigua) as e:
            referencias.persona('comun@example.org')
        self.assertEqual(e.exception.opciones, ['luis.gil · Luis Gil', 'eva.mar · Eva Mar'])

    def test_como_se_escribe(self):
        for quien, texto in (('ana', 'ana.gil'), ('pablo', 'pablo@example.org'),
                             ('por_correo', 'compartido@example.org'), ('por_codigo', 'PRV-7'),
                             ('solo_nombre', 'Solo Nombre')):
            with self.subTest(quien):
                persona = getattr(self, quien)
                self.assertEqual(referencias.texto_persona(persona), texto)
                self.assertEqual(referencias.persona(texto), persona)       # y lo escrito la vuelve a encontrar
        self.assertEqual(referencias.texto_persona(None), '')


class EnLasPlantillas(Cambios):
    """Cada columna que nombra a una persona, en su plantilla, por la web."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        personas(cls)

    # (hoja, cabecera, fila n con el texto, [(título de la columna, dónde deja la persona en los datos de la fila)])
    def hojas(self):
        return [
            ('Aplicaciones', ['Nombre *', 'Responsable técnico', 'Responsable funcional'],
             lambda n, t: [f'APP-PERSONA-{n}', t, t],
             [('Responsable técnico', 'responsable'), ('Responsable funcional', 'responsable_funcional')]),
            ('Licencias', ['Producto *', 'Responsable', 'Asignada a personas'],
             lambda n, t: [f'Licencia de la persona {n}', t, t],
             [('Responsable', 'responsable'), ('Asignada a personas', 'asignada_a_personas')]),
            # una asignación por fila, cada una desde otro día (dos de la misma persona y el mismo Desde se repiten)
            ('Asignaciones de licencias', ['Licencia (producto) *', 'Persona', 'Desde'],
             lambda n, t: [self.d.licencia_perpetua.producto, t, date(2024, 1, n).strftime('%d/%m/%Y')],
             [('Persona', 'contacto')]),
            ('Certificados', ['Nombre (CN) *', 'Caduca *', 'Responsable'],
             lambda n, t: [f'persona-{n}.example.org', '01/01/2030', t], [('Responsable', 'responsable')]),
        ]

    def comprueba(self, hoja, cabecera, fila, campos):
        textos = [t for t, _ in BUENAS + MALAS]
        _, analisis = self.sube({hoja: [cabecera, *(fila(n, t) for n, t in enumerate(textos, start=1))]},
                                cambios=False)
        filas = dict(zip(textos, self.filas(analisis)))
        for texto, quien in BUENAS:
            f, persona = filas[texto], getattr(self, quien)
            with self.subTest(hoja=hoja, texto=texto):
                self.assertEqual(f.estado, 'nueva', f.errores)
                for titulo, campo in campos:
                    self.assertEqual(f.datos[campo], [persona] if campo == 'asignada_a_personas' else persona)
                ya_no_esta = [a for a in f.avisos if 'ya no está' in a]
                self.assertEqual(ya_no_esta, [f'{titulo}: «{texto}» ya no está.' for titulo, _ in campos]
                                 if quien == 'baja' else [])
        for texto, mensaje in MALAS:
            f = filas[texto]
            with self.subTest(hoja=hoja, texto=texto):
                self.assertEqual(f.estado, 'error')
                for titulo, _ in campos:
                    self.assertIn(f'{titulo}: {mensaje}', f.errores)

    def test_cada_columna(self):
        for hoja, cabecera, fila, campos in self.hojas():
            self.comprueba(hoja, cabecera, fila, campos)

    def test_lo_que_no_es_ninguna_persona_pero_si_una_maquina(self):
        # una máquina es un error que dice cuál es su columna; una máquina que se llama como el correo de dos personas,
        # un error que las nombra
        Maquina.objects.create(nombre='comun@example.org')
        _, analisis = self.sube({'Licencias': [['Producto *', 'Asignada a personas'],
                                               ['Licencia con una máquina', 'OFICINAPC042, e-1'],
                                               ['Licencia ambigua', 'comun@example.org']]}, cambios=False)
        con_maquina, ambigua = self.filas(analisis)
        self.assertEqual(con_maquina.errores, ['Asignada a personas: no hay ninguna persona con el login, el código o '
                                               'el correo «OFICINAPC042» (Personas) (es el nombre de una máquina: va '
                                               'en «Asignada a máquinas»)'])
        self.assertEqual(ambigua.errores, [f'Asignada a personas: {VARIAS_CON_EL_CORREO}'])

    def test_ya_no_esta_en_lo_que_ya_esta(self):
        wiki = self.d.wiki
        fila = [['Nombre *', 'Responsable técnico'], [wiki.nombre, 'baja.persona']]
        # «Solo altas»: lo que ya está no se toca, y no avisa
        _, analisis = self.sube({'Aplicaciones': fila}, cambios=False)
        f, = self.filas(analisis)
        self.assertEqual((f.estado, f.avisos), ('existe', []))
        # «Altas y cambios»: si se le pone, avisa; si ya la tiene, no
        _, analisis = self.sube({'Aplicaciones': fila})
        f, = self.filas(analisis)
        self.assertEqual((f.estado, self.cambios(f), f.avisos),
                         ('cambia',
                          ['Responsable técnico: lucia.pruebas · Lucía Pruebas → baja.persona · Persona De Baja'],
                          ['Responsable técnico: «baja.persona» ya no está.']))
        Aplicacion.objects.filter(pk=wiki.pk).update(responsable=self.baja)
        _, analisis = self.sube({'Aplicaciones': fila})
        f, = self.filas(analisis)
        self.assertEqual((f.estado, f.avisos), ('existe', []))

    def test_ya_no_esta_en_importa_global(self):
        # allí lo de antes entra igual: no avisa
        analisis = proceso.Analisis(excel_con({'Licencias': [['Producto *', 'Responsable', 'Asignada a personas'],
                                                             ['Licencia de antes', 'baja.persona', 'baja.persona']]}),
                                    grande=True, solo=['licencias'])
        f, = self.filas(analisis)
        self.assertEqual((f.estado, f.avisos), ('nueva', []))
        self.assertEqual(Licencia.objects.get(producto='Licencia de antes').responsable, self.baja)

    def test_las_que_crea_una_hoja_anterior_del_mismo_libro(self):
        """Por su código y por su correo (en la importación global en la web, la hoja Personas ya está guardada cuando
        se revisan las demás). La misma persona, por su correo en «Asignada a personas» y por su código en la hoja de
        asignaciones, tiene la licencia una vez (la de esa hoja, con su Desde)."""
        importacion, analisis = self.sube({
            'Personas': [['Nombre *', 'Nº de empleado o código', 'Correo'], ['Nueva Externa', 'N-90', ''],
                         ['Nueva Sin Código', '', 'nueva@example.org'], ['Nueva Las Dos', 'N-91', 'dos@example.org']],
            'Aplicaciones': [['Nombre *', 'Responsable técnico', 'Responsable funcional'], ['APP-NUEVAS', 'n-90',
                                                                                          'Nueva@Example.org']],
            'Licencias': [['Producto *', 'Responsable', 'Asignada a personas'],
                          ['Licencia de las nuevas', 'N-90', 'nueva@example.org, dos@example.org']],
            'Asignaciones de licencias': [['Licencia (producto) *', 'Persona', 'Desde'],
                                          ['Licencia de las nuevas', 'N-91', '01/02/2026']],
            'Certificados': [['Nombre (CN) *', 'Caduca *', 'Responsable'], ['nuevas.example.org', '01/01/2030',
                                                                            'nueva@example.org']],
        }, cambios=False)
        self.assertEqual({h.titulo: [f.estado for f in h.filas] for h in analisis.hojas},
                         {'Personas': ['nueva'] * 3, 'Aplicaciones': ['nueva'], 'Licencias': ['nueva'],
                          'Asignaciones de licencias': ['nueva'], 'Certificados': ['nueva']},
                         [f.errores for h in analisis.hojas for f in h.filas])
        resultado = self.importa(importacion)
        self.assertEqual(resultado['errores'], 0, resultado)
        externa, sin_codigo, las_dos = (Contacto.objects.get(nombre=n) for n in ('Nueva Externa', 'Nueva Sin Código',
                                                                                 'Nueva Las Dos'))
        app = Aplicacion.objects.get(nombre='APP-NUEVAS')
        self.assertEqual((app.responsable, app.responsable_funcional), (externa, sin_codigo))
        licencia = Licencia.objects.get(producto='Licencia de las nuevas')
        self.assertEqual(licencia.responsable, externa)
        self.assertEqual(sorted((a.contacto.nombre, a.desde) for a in licencia.asignaciones.all()),
                         [('Nueva Las Dos', date(2026, 2, 1)), ('Nueva Sin Código', timezone.localdate())])
        self.assertEqual(Certificado.objects.get(nombre_comun='nuevas.example.org').responsable, sin_codigo)
        self.assertEqual(las_dos.asignaciones_licencia.count(), 1)

    def test_las_del_mismo_libro_antes_de_guardarlas(self):
        """Sin guardar antes la hoja Personas (si se revisara todo junto, sin guardar la primera parte de la
        importación global), por su login, su código o su correo, aunque cambien las tildes: lo que crea esa hoja
        (Pendiente), y real() da la de verdad al crearla."""
        sin_guardar = mock.patch.object(proceso.Analisis, '_revisa_global',
                                        lambda self, contenido, hojas, guarda: self._revisa(hojas))
        with sin_guardar:
            analisis = proceso.Analisis(excel_con({
                'Personas': [['Nombre *', 'Login', 'Nº de empleado o código'], ['José Nuevo', 'josé.nuevo', ''],
                             ['Otra Nueva', '', 'N-92']],
                'Licencias': [['Producto *', 'Responsable', 'Asignada a personas'],
                              ['Licencia pendiente', 'JOSE.NUEVO', 'n-92, jose.nuevo']]}))
        self.assertFalse(Contacto.objects.filter(nombre='José Nuevo').exists())
        licencia, = self.filas(analisis, 'Licencias')
        self.assertEqual(licencia.estado, 'nueva', licencia.errores)
        self.assertEqual([p.tipo for p in [licencia.datos['responsable'], *licencia.datos['asignada_a_personas']]],
                         ['contacto', 'contacto-codigo', 'contacto'])
        proceso._crea(analisis.hojas, analisis.resultado)
        nueva = Licencia.objects.get(producto='Licencia pendiente')
        self.assertEqual(nueva.responsable.login, 'josé.nuevo')
        self.assertEqual(sorted(a.contacto.nombre for a in nueva.asignaciones.all()), ['José Nuevo', 'Otra Nueva'])


class LoExportadoVuelve(Cambios):
    """La exportación escribe a cada persona por su clave (o, sin clave, por su nombre) y lo exportado vuelve «Ya
    está», en los dos modos, también con personas cuya clave es un código o un correo que tiene también otra (con
    login) y con una que ya no está."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        personas(cls)
        d = cls.d
        Aplicacion.objects.filter(pk=d.wiki.pk).update(responsable=cls.por_correo, responsable_funcional=cls.por_codigo)
        Aplicacion.objects.filter(pk=d.portal.pk).update(responsable=cls.solo_nombre, responsable_funcional=cls.baja)
        Licencia.objects.filter(pk=d.licencia_perpetua.pk).update(responsable=cls.por_codigo)
        AsignacionLicencia.objects.create(licencia=d.licencia_perpetua, contacto=cls.por_correo)
        AsignacionLicencia.objects.create(licencia=d.licencia_perpetua, contacto=cls.por_codigo, desde=date(2024, 1, 1),
                                          hasta=date(2024, 6, 30))
        AsignacionLicencia.objects.create(licencia=d.licencia_perpetua, contacto=cls.baja)
        Certificado.objects.filter(pk=d.certificado.pk).update(responsable=cls.por_correo)
        Certificado.objects.filter(pk=d.certificado_pronto.pk).update(responsable=cls.baja)

    def exporta(self, lista, filtros=''):
        r = self.abre(reverse(f'{lista}_exportar') + f'?formato=csv{filtros}')
        return r.content, list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))

    def test_por_su_clave(self):
        _, filas = self.exporta('aplicaciones:aplicacion')
        por_nombre = {f['Nombre *']: f for f in filas}
        self.assertEqual((por_nombre['WIKI']['Responsable técnico'], por_nombre['WIKI']['Responsable funcional']),
                         ('compartido@example.org', 'PRV-7'))
        self.assertEqual((por_nombre['PORTAL']['Responsable técnico'], por_nombre['PORTAL']['Responsable funcional']),
                         ('Solo Nombre', 'baja.persona'))
        _, filas = self.exporta('licencias:licencia')
        visio = next(f for f in filas if f['Producto *'] == self.d.licencia_perpetua.producto)
        self.assertEqual((visio['Responsable'], sorted(visio['Asignada a personas'].split(', '))),
                         ('PRV-7', ['baja.persona', 'compartido@example.org']))
        _, filas = self.exporta('licencias:asignacionlicencia')
        self.assertEqual(sorted(f['Persona'] for f in filas if f['Licencia (producto) *'] == 'Visio 2021'),
                         ['PRV-7', 'baja.persona', 'compartido@example.org'])
        _, filas = self.exporta('certificados:certificado')
        self.assertEqual({f['Nombre (CN) *']: f['Responsable'] for f in filas},
                         {'web.example.org': 'compartido@example.org', 'intranet.example.org': 'baja.persona'})

    def test_vuelve_ya_esta(self):
        for lista, plantilla, filtros in (('aplicaciones:aplicacion', 'aplicaciones', ''),
                                          ('licencias:licencia', 'licencias', ''),
                                          ('licencias:asignacionlicencia', 'asignaciones-de-licencias', ''),
                                          ('certificados:certificado', 'certificados', '')):
            contenido, _ = self.exporta(lista, filtros)
            for cambios in (False, True):
                with self.subTest(plantilla=plantilla, cambios=cambios):
                    _, analisis = self.sube(csv_=contenido.decode('utf-8-sig'), plantilla=plantilla, cambios=cambios)
                    filas = self.filas(analisis)
                    self.assertTrue(filas)
                    self.assertEqual({f.estado for f in filas}, {'existe'}, [(f.errores, f.cambios) for f in filas])
                    self.assertEqual([a for f in filas for a in f.avisos if 'ya no está' in a], [])


class ExportarSinConsultasDeMas(ConsultasFijas):
    """Las personas de lo exportado salen de lo ya leído: las consultas no crecen con las filas."""

    def crea(self, desde, cuantas):
        for i in range(desde, desde + cuantas):
            sin_login = Contacto.objects.create(nombre=f'Persona {i}', codigo=f'C-{i}')
            con_correo = Contacto.objects.create(nombre=f'Otra {i}', correo=f'otra{i}@example.org')
            licencia = Licencia.objects.create(producto=f'Licencia {i}', responsable=sin_login)
            AsignacionLicencia.objects.create(licencia=licencia, contacto=con_correo)
            Aplicacion.objects.create(nombre=f'APP-{i}', responsable=sin_login, responsable_funcional=con_correo)
            Certificado.objects.create(nombre_comun=f'c{i}.example.org', caducidad=date(2030, 1, 1),
                                       responsable=con_correo)

    def test_exportar(self):
        self.no_crecen([reverse(f'{lista}_exportar') + '?formato=csv'
                        for lista in ('aplicaciones:aplicacion', 'licencias:licencia', 'licencias:asignacionlicencia',
                                      'certificados:certificado')], self.crea)


# ---------------------------------------------------------------------- las plantillas automáticas
# las hojas automáticas con un Responsable: (hoja, plantilla, cabecera, fila n con el texto, el modelo y su nombre)
AUTOMATICAS = [
    ('Sedes', 'sedes', ['Nombre *', 'Responsable'], lambda n, t: [f'Sede de la persona {n}', t],
     Sede, lambda n: f'Sede de la persona {n}'),
    ('Ubicaciones', 'ubicaciones', ['Sede *', 'Nombre *', 'Responsable'],
     lambda n, t: ['Sede central', f'Sala de la persona {n}', t], Ubicacion, lambda n: f'Sala de la persona {n}'),
    ('Grupos de personas', 'grupos-de-personas', ['Nombre *', 'Responsable'],
     lambda n, t: [f'Grupo de la persona {n}', t], GrupoContactos, lambda n: f'Grupo de la persona {n}'),
]
# en las automáticas, la que ya no está la rechaza su formulario (no la ofrece para lo nuevo)
YA_NO_ESTA = 'Responsable: Esa opción no se puede elegir: ya no está o no existe.'


class EnLasAutomaticas(Cambios):
    """El Responsable de Sedes, Ubicaciones y Grupos de personas (plantillas automáticas: ReglaFormulario.busca) busca
    a la persona como las plantillas escritas (importacion.referencias), y su lista desplegable la da por su clave."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        personas(cls)

    def test_cada_hoja(self):
        textos = [t for t, _ in BUENAS + MALAS]
        for hoja, plantilla, cabecera, fila, modelo, nombre in AUTOMATICAS:
            with self.subTest(hoja=hoja):
                importacion, analisis = self.sube(
                    {hoja: [cabecera, *(fila(n, t) for n, t in enumerate(textos, start=1))]}, cambios=False)
                filas = dict(zip(textos, self.filas(analisis)))
                for texto, quien in BUENAS:
                    f = filas[texto]
                    if quien == 'baja':
                        self.assertEqual((f.estado, f.errores), ('error', [YA_NO_ESTA]), texto)
                        continue
                    self.assertEqual(f.estado, 'nueva', (texto, f.errores))
                    self.assertEqual(f.datos['datos']['responsable'], str(getattr(self, quien).pk), texto)
                for texto, mensaje in MALAS:
                    f = filas[texto]
                    self.assertEqual((f.estado, f.errores), ('error', [f'Responsable: {mensaje}']), texto)
                # al importar, cada una con la suya (una sola hoja: las buenas)
                self.importa(importacion)
                for n, (texto, quien) in enumerate(BUENAS, start=1):
                    if quien != 'baja':
                        self.assertEqual(modelo.objects.get(nombre=nombre(n)).responsable, getattr(self, quien), texto)

    def test_la_lista_desplegable_con_las_claves(self):
        from .excel import listas
        from .plantillas import por_clave
        for _, plantilla, *_ in AUTOMATICAS:
            columna = next(c for c in por_clave(plantilla).columnas if c.campo == 'responsable')
            self.assertEqual(columna.lista, 'objetos:personas.Contacto')
            self.assertIn('Su login, su nº de empleado o código o su correo', columna.ayuda)
        valores = listas([por_clave('sedes')])['objetos:personas.Contacto']
        for quien, texto in (('ana', 'ana.gil'), ('por_correo', 'compartido@example.org'), ('por_codigo', 'PRV-7'),
                             ('solo_nombre', 'Solo Nombre')):
            self.assertIn(texto, valores, quien)
            self.assertEqual(referencias.persona(texto), getattr(self, quien))     # y la vuelve a encontrar
        self.assertNotIn('baja.persona', valores)                                   # ya no está: no para lo nuevo
        self.assertFalse([t for t in valores if referencias.CON_SU_NOMBRE in t])

    def test_cambiar_el_responsable(self):
        Sede.objects.filter(pk=self.d.sede.pk).update(responsable=self.por_correo)
        importacion, analisis = self.sube({'Sedes': [['Nombre *', 'Responsable'], ['Sede central', 'e-1']]})
        f, = self.filas(analisis)
        self.assertEqual((f.estado, [c.campo for c in f.cambios]), ('cambia', ['responsable']), f.errores)
        self.importa(importacion)
        self.assertEqual(Sede.objects.get(pk=self.d.sede.pk).responsable, self.ana)

    def test_las_que_crea_una_hoja_anterior_del_mismo_libro(self):
        """Una persona que crea la hoja Personas del mismo libro, si va antes que la automática y no está guardada aún
        (Pendiente), por su código o su correo: al crear, la misma búsqueda la encuentra ya en la base. (Hoy la hoja
        de las sedes va antes que la de las personas: se prueba con ese orden cambiado.)"""
        from . import reglas
        de_hoy = reglas.orden()
        antes = ['personas', *(c for c in de_hoy if c != 'personas')]
        sin_guardar = mock.patch.object(proceso.Analisis, '_revisa_global',
                                        lambda self, contenido, hojas, guarda: self._revisa(hojas))
        with mock.patch('importacion.proceso.orden', return_value=antes), sin_guardar:
            analisis = proceso.Analisis(excel_con({
                'Personas': [['Nombre *', 'Nº de empleado o código', 'Correo'], ['Jefa Nueva', 'N-80', ''],
                             ['Jefe Nuevo', '', 'jefe.nuevo@example.org']],
                'Sedes': [['Nombre *', 'Responsable'], ['Sede de la jefa', 'n-80'],
                          ['Sede del jefe', 'Jefe.Nuevo@example.org']]}))
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['nueva'] * 4,
                         [f.errores for h in analisis.hojas for f in h.filas])
        jefa, jefe = self.filas(analisis, 'Sedes')
        self.assertEqual((jefa.datos['pendientes'], jefe.datos['pendientes']),
                         ({'responsable': ('personas.Contacto', 'N-80')},
                          {'responsable': ('personas.Contacto', 'jefe.nuevo@example.org')}))
        proceso._crea(analisis.hojas, analisis.resultado)
        self.assertEqual(analisis.resultado['errores'], 0, analisis.resultado)
        self.assertEqual(Sede.objects.get(nombre='Sede de la jefa').responsable.nombre, 'Jefa Nueva')
        self.assertEqual(Sede.objects.get(nombre='Sede del jefe').responsable.nombre, 'Jefe Nuevo')

    def test_en_importa_global(self):
        """Allí cada fila ya está guardada: sin pendientes, por su clave, y la que ya no está entra igual."""
        analisis = proceso.Analisis(excel_con({'Sedes': [['Nombre *', 'Responsable'], ['Sede de antes', 'PRV-7'],
                                                         ['Sede de la que se fue', 'baja.persona']]}),
                                    grande=True, solo=['sedes'])
        analisis.sin_errores()
        self.assertEqual(Sede.objects.get(nombre='Sede de antes').responsable, self.por_codigo)
        self.assertEqual(Sede.objects.get(nombre='Sede de la que se fue').responsable, self.baja)


class LoExportadoVuelveEnLasAutomaticas(Cambios):
    """Sedes, Ubicaciones y Grupos de personas: el Responsable sale por su clave (o, sin clave, por su nombre) y lo
    exportado vuelve «Ya está» en los dos modos (en «Altas y cambios», sin cambios), también con uno que ya no está."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        personas(cls)
        d = cls.d
        Sede.objects.filter(pk=d.sede.pk).update(responsable=cls.por_correo)
        Sede.objects.create(nombre='Sede norte', responsable=cls.por_codigo)
        Sede.objects.create(nombre='Sede sur', responsable=cls.baja)
        Ubicacion.objects.filter(pk=d.cpd.pk).update(responsable=cls.solo_nombre)
        Ubicacion.objects.create(sede=d.sede, padre=d.cpd, nombre='Rack 9', responsable=cls.luis)
        GrupoContactos.objects.filter(pk=d.grupo.pk).update(responsable=cls.por_correo)
        arriba = GrupoContactos.objects.create(nombre='Informática', responsable=cls.baja)
        GrupoContactos.objects.create(nombre='Sistemas', padre=arriba, responsable=cls.por_codigo)

    def test_por_su_clave_y_vuelve(self):
        esperado = {
            'sedes': (Sede, {'Sede central': 'compartido@example.org', 'Sede norte': 'PRV-7',
                             'Sede sur': 'baja.persona'}),
            'ubicaciones': (Ubicacion, {'CPD': 'Solo Nombre', 'Rack 9': 'luis.gil'}),
            'grupos-de-personas': (GrupoContactos, {'Unidad de Pruebas': 'compartido@example.org',
                                                    'Informática': 'baja.persona', 'Sistemas': 'PRV-7'}),
        }
        for plantilla, (modelo, responsables) in esperado.items():
            texto = self.abre(url_de(modelo, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
            filas = list(csv.DictReader(io.StringIO(texto), delimiter=';'))
            self.assertEqual({f['Nombre *']: f['Responsable'] for f in filas}, responsables)
            for cambios in (False, True):
                with self.subTest(plantilla=plantilla, cambios=cambios):
                    _, analisis = self.sube(csv_=texto, plantilla=plantilla, cambios=cambios)
                    revisadas = self.filas(analisis)
                    self.assertEqual(len(revisadas), len(responsables))
                    self.assertEqual({f.estado for f in revisadas}, {'existe'},
                                     [(f.errores, self.cambios(f)) for f in revisadas])
