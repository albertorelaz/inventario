"""
Pruebas de la plantilla Personas: su hoja y sus columnas (el login no es obligatorio; los grupos, «Grupos»), cómo se
reconoce cada fila (por lo primero que tenga de login, código y correo), la persona sin ninguno de los tres (se crea,
con un aviso), la empresa que se crea si falta (con su permiso), lo creado y citado en el mismo libro, la cuenta en el
inventario que se enlaza sola al crearla y la ida y vuelta de lo exportado.
"""
import datetime
import io
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from importacion import plantillas
from importacion.models import Importacion
from importacion.plantillas import por_clave
from importacion.tests import excel_con
from licencias.models import AsignacionLicencia
from nucleo.ficha import url_de
from nucleo.models import Etiqueta, Proveedor
from ubicaciones.models import Sede, Ubicacion
from ubicaciones.tests_catalogo import ConCSV

from .models import Contacto, GrupoContactos

TIPO_XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


class ConExcel(ConCSV):
    def importa_excel(self, contenido):
        """Sube un Excel (sus bytes, o {hoja: [cabeceras, fila...]}), lo revisa e importa lo nuevo: (filas revisadas por
        hoja, resultado)."""
        contenido = excel_con(contenido) if isinstance(contenido, dict) else contenido
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('datos.xlsx', contenido, content_type=TIPO_XLSX)})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        respuesta = self.abre(r['Location'])
        filas = {h.titulo: h.filas for h in respuesta.context['analisis'].hojas}
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': respuesta.context['huella']})
        importacion.refresh_from_db()
        return filas, importacion.resultado


class HojaYColumnas(ConExcel):
    def test_la_hoja_personas_con_sus_columnas(self):
        p = por_clave('personas')
        self.assertEqual((p.hoja, p.antes, p.seccion, p.menu), ('Personas', (), 'Personas', 'Personas'))
        titulos = {c.titulo: c for c in p.columnas}
        for titulo in ('Nombre', 'Login', 'Nº de empleado o código', 'Correo', 'Teléfono', 'Cargo', 'Tipo', 'Empresa',
                       'Sede', 'Ubicación', 'Fecha de alta', 'Fecha de baja', 'Descripción', 'Grupos', 'Activo',
                       'Etiquetas', 'Comentarios'):
            self.assertIn(titulo, titulos)
        self.assertEqual([c.titulo for c in p.obligatorias], ['Nombre'])           # el login no
        self.assertEqual([c.alias for c in p.columnas if c.alias], [])             # sin otros títulos
        self.assertNotIn('cuenta', {c.campo for c in p.columnas})                  # la cuenta no va en la plantilla
        self.assertTrue(titulos['Empresa'].abierta)                                 # se puede escribir otra

    def test_la_descarga_y_el_excel_exportado_se_llaman_personas(self):
        libro = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantilla', args=['personas'])).content))
        self.assertIn('Personas', libro.sheetnames)
        exportado = self.abre(url_de(Contacto, 'exportar') + '?formato=xlsx')
        self.assertEqual(load_workbook(io.BytesIO(exportado.content)).sheetnames, ['Personas'])
        self.assertIn('personas_', exportado['Content-Disposition'])

    def test_la_hoja_personas_se_importa(self):
        filas, resultado = self.importa_excel({'Personas': [['Nombre *', 'Login', 'Grupos'],
                                                            ['Persona Nueva', 'persona.nueva', 'Unidad de Pruebas']]})
        self.assertEqual([f.estado for f in filas['Personas']], ['nueva'])
        self.assertEqual(resultado['creadas'], 1)
        self.assertEqual(list(Contacto.objects.get(login='persona.nueva').grupos.all()), [self.d.grupo])


class ComoSeReconoce(ConExcel):
    """Por lo primero que tenga la fila de login, código y correo (personas.busqueda.identifica)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.sin_login = Contacto.objects.create(nombre='Pepa Sin Login', codigo='E-1')
        cls.con_todo = Contacto.objects.create(nombre='Luis Con Todo', login='luis.todo', codigo='E-2',
                                               correo='luis@example.org')
        cls.solo_correo = Contacto.objects.create(nombre='Eva Solo Correo', correo='eva@example.org')

    def test_lo_que_ya_esta(self):
        filas, _ = self.importa_csv(
            'Nombre *;Login;Nº de empleado o código;Correo\r\n'
            'Luis;LUIS.TODO;;\r\n'                          # su login, con otras mayúsculas
            'Pepa;;e-1;\r\n'                                # su código: es lo que la reconoce
            'Eva;;;Eva@Example.org\r\n'                     # su correo
            'Luis otra vez;;E-2;\r\n'                       # el código de alguien con login: es él
            'Alguien;;;luis.todo\r\n', 'personas')          # su correo es el login de otra: es ella
        self.assertEqual([f.estado for f in filas], ['existe'] * 5)
        self.assertEqual([f.existente for f in filas],
                         [self.con_todo, self.sin_login, self.solo_correo, self.con_todo, self.con_todo])
        self.assertEqual([f.por for f in filas], ['el mismo login', 'el mismo código', 'el mismo correo',
                                                  'el mismo código', 'el correo de la fila es su login'])

    def test_con_su_propio_login_es_otra_aunque_comparta_lo_demas(self):
        filas, resultado = self.importa_csv(
            'Nombre *;Login;Nº de empleado o código;Correo\r\n'
            'Técnica Uno;tecnica.uno;PRV-9;soporte@example.org\r\n'
            'Técnico Dos;tecnico.dos;PRV-9;soporte@example.org\r\n'     # de la misma empresa: no es repetida
            'Ana Nueva;ana.nueva;E-1;\r\n', 'personas')                   # el código de Pepa (que no tiene login)
        self.assertEqual([f.estado for f in filas], ['nueva'] * 3, [f.errores for f in filas])
        self.assertIn('El código «E-1» es con lo que se reconoce a «Pepa Sin Login»: se crea otra persona; si es la '
                      'misma, cámbiala a ella en vez de importar esta fila.', filas[2].avisos)
        self.assertEqual(resultado['creadas'], 3)
        self.assertEqual(Contacto.objects.filter(codigo='PRV-9').count(), 2)

    def test_lo_que_tienen_varias_no_se_sabe_quien_es(self):
        Contacto.objects.create(nombre='Otro con E-2', login='otro.e2', codigo='E-2')
        filas, _ = self.importa_csv('Nombre *;Nº de empleado o código\r\nQuién;E-2\r\n', 'personas')
        self.assertEqual(filas[0].estado, 'error')
        self.assertIn('Nº de empleado o código: hay varias personas con el código «E-2»: «luis.todo · Luis Con Todo», '
                      '«otro.e2 · Otro con E-2»; si es una de ellas, escribe su login, y si es otra, ponle un login o '
                      'un código', filas[0].errores)

    def test_repetida_en_el_fichero(self):
        filas, _ = self.importa_csv('Nombre *;Login;Correo\r\nUna;;una@example.org\r\nOtra;;UNA@example.org\r\n'
                                    'Tres;tres;\r\nTres bis;Tres;\r\n', 'personas')
        self.assertEqual([f.estado for f in filas], ['nueva', 'error', 'nueva', 'error'])
        self.assertIn('Repetida en el fichero: el correo «una@example.org» ya está en la hoja «Personas», fila 2.',
                      filas[1].errores)
        self.assertIn('Repetida en el fichero: el login «tres» ya está en la hoja «Personas», fila 4.',
                      filas[3].errores)

    def test_sin_login_codigo_ni_correo_se_crea_con_un_aviso(self):
        texto = 'Nombre *;Cargo\r\nSin Nada;Becaria\r\n'
        filas, resultado = self.importa_csv(texto, 'personas')
        self.assertEqual(filas[0].estado, 'nueva')
        self.assertIn('Sin login, código ni correo (ni ID): se crea, pero al volver a importarla solo se reconocerá por '
                      'su ID (el que le pone la exportación).', filas[0].avisos)
        self.assertEqual(resultado['creadas'], 1)
        # y otra vez: no se sabe que ya está
        filas, resultado = self.importa_csv(texto, 'personas')
        self.assertEqual((filas[0].estado, resultado['creadas']), ('nueva', 1))
        self.assertEqual(Contacto.objects.filter(nombre='Sin Nada').count(), 2)


class LaEmpresa(ConExcel):
    """La empresa (un proveedor) se crea si falta, con su permiso; la que crea la hoja «Proveedores» del mismo libro,
    sin aviso."""

    def test_se_crea_si_falta(self):
        existente = Proveedor.objects.create(nombre='Externa Ejemplo S.L.')
        filas, resultado = self.importa_csv(
            'Nombre *;Login;Tipo;Empresa\r\n'
            'Uno;uno;Externa;Empresa Nueva S.L.\r\n'
            'Dos;dos;Externa;EMPRESA NUEVA S.L.\r\n'
            'Tres;tres;Externa;externa ejemplo s.l.\r\n', 'personas')
        self.assertEqual([f.estado for f in filas], ['nueva'] * 3)
        self.assertIn('Se creará el proveedor «Empresa Nueva S.L.».', filas[0].avisos)
        self.assertFalse([a for a in filas[2].avisos if 'proveedor' in a])
        self.assertEqual(resultado['creadas'], 3)
        nueva = Proveedor.objects.get(nombre__iexact='empresa nueva s.l.')         # una sola
        self.assertEqual({c.login: c.empresa for c in Contacto.objects.filter(login__in=['uno', 'dos', 'tres'])},
                         {'uno': nueva, 'dos': nueva, 'tres': existente})

    def test_sin_permiso_para_crear_proveedores(self):
        usuario = self.usuario_con_grupo('Uso diario')          # puede dar de alta personas, pero no proveedores
        get_user_model().objects.filter(pk=usuario.pk).update(is_staff=True)
        self.client.force_login(usuario)
        filas, resultado = self.importa_csv('Nombre *;Login;Empresa\r\nUno;uno;Otra Empresa S.L.\r\n'
                                            'Dos;dos;\r\n', 'personas')
        self.assertEqual([f.estado for f in filas], ['error', 'nueva'])
        self.assertIn('No tienes permiso para crear el proveedor «Otra Empresa S.L.».', filas[0].errores)
        self.assertFalse(Proveedor.objects.filter(nombre='Otra Empresa S.L.').exists())
        self.assertEqual(resultado['creadas'], 1)

    def test_la_de_la_hoja_proveedores_del_mismo_libro(self):
        filas, resultado = self.importa_excel({
            'Personas': [['Nombre *', 'Login', 'Empresa'], ['Uno', 'uno', 'empresa de la hoja']],
            'Proveedores': [['Nombre *'], ['Empresa de la Hoja']]})
        self.assertEqual(list(filas), ['Proveedores', 'Personas'])
        self.assertFalse(filas['Personas'][0].avisos)
        self.assertEqual(resultado['creadas'], 2)
        self.assertEqual(Contacto.objects.get(login='uno').empresa.nombre, 'Empresa de la Hoja')


class EnElMismoLibro(ConExcel):
    LIBRO = {'Sedes': [['Nombre *', 'Responsable'], ['Sede nueva', 'jefa.nueva']],
             'Personas': [['Nombre *', 'Login'], ['Jefa Nueva', 'jefa.nueva']]}

    def test_creada_y_citada(self):
        """La responsable de una sede nueva, que crea la hoja Personas del mismo libro: la de las sedes va antes
        (importacion/orden.py). La sede se crea sin ella y se pone al acabar (proceso.Analisis._segundas_pasadas),
        con aviso en la revisión."""
        filas, _ = self.importa_excel(self.LIBRO)
        self.assertEqual(list(filas), ['Sedes', 'Personas'])
        self.assertEqual([f.estado for h in filas.values() for f in h], ['nueva', 'nueva'])
        self.assertIn('Responsable: «jefa.nueva» lo crea la hoja «Personas» de este fichero (fila 2): se pone al '
                      'acabar de importar.', filas['Sedes'][0].avisos)
        self.assertEqual(Sede.objects.get(nombre='Sede nueva').responsable, Contacto.objects.get(login='jefa.nueva'))

    def test_creada_y_citada_en_importa_global(self):
        """importa_global (y sobrescribir) la pone al acabar todas las hojas: así vuelve lo exportado."""
        from importacion import proceso
        analisis = proceso.Analisis(excel_con(self.LIBRO), grande=True)
        self.assertEqual([f.errores for h in analisis.hojas for f in h.filas], [[], []])
        analisis.sin_errores()
        self.assertEqual(Sede.objects.get(nombre='Sede nueva').responsable, Contacto.objects.get(login='jefa.nueva'))

    def test_la_que_no_esta_en_ningun_sitio_en_importa_global(self):
        from importacion import proceso
        libro = {**self.LIBRO, 'Personas': [['Nombre *', 'Login'], ['Otra Persona', 'otra.persona']]}
        analisis = proceso.Analisis(excel_con(libro), grande=True)
        with self.assertRaises(proceso.NoImportada) as e:
            analisis.sin_errores()
        self.assertIn(('Sedes', 2, 'Responsable: no hay ninguna persona con el login, el código o el correo '
                                '«jefa.nueva» (Personas).'), e.exception.filas)

    # una persona con la sede, la ubicación y el grupo que crean otras hojas del mismo libro (van antes)
    DONDE = {'Personas': [['Nombre *', 'Login', 'Sede', 'Ubicación', 'Grupos'],
                          ['Persona Nueva', 'persona.nueva', 'Sede nueva', 'Planta 1 / Sala 2', 'Servicio nuevo']],
             'Grupos de personas': [['Nombre *'], ['Servicio nuevo']],
             'Ubicaciones': [['Sede *', 'Dentro de', 'Nombre *'], ['Sede nueva', '', 'Planta 1'],
                             ['Sede nueva', 'Planta 1', 'Sala 2']],
             'Sedes': [['Nombre *'], ['Sede nueva']]}

    def comprueba_donde(self):
        persona = Contacto.objects.get(login='persona.nueva')
        self.assertEqual((persona.sede.nombre, persona.ubicacion.texto_completo(),
                          [g.nombre for g in persona.grupos.all()]),
                         ('Sede nueva', 'Sede nueva · Planta 1 / Sala 2', ['Servicio nuevo']))

    def test_su_sede_ubicacion_y_grupos_de_otras_hojas(self):
        filas, resultado = self.importa_excel(self.DONDE)
        self.assertEqual(list(filas), ['Sedes', 'Ubicaciones', 'Grupos de personas', 'Personas'])
        self.assertEqual([f.errores for h in filas.values() for f in h], [[]] * 5)
        self.assertEqual(resultado['creadas'], 5)
        self.comprueba_donde()

    def test_su_sede_ubicacion_y_grupos_de_otras_hojas_en_importa_global(self):
        from importacion import proceso
        analisis = proceso.Analisis(excel_con(self.DONDE), grande=True)
        analisis.sin_errores()
        self.comprueba_donde()

    def test_la_cuenta_se_enlaza_sola_al_crearla(self):
        cuenta = get_user_model().objects.create_user('cuenta.importada', '', None)
        _, resultado = self.importa_csv('Nombre *;Login\r\nCuenta Importada;Cuenta.Importada\r\n', 'personas')
        self.assertEqual(resultado['creadas'], 1)
        self.assertEqual(Contacto.objects.get(login='cuenta.importada').cuenta, cuenta)


class IdaYVuelta(ConExcel):
    """Lo exportado de la lista se vuelve a importar: todo «Ya está» (la que no tiene login, código ni correo, por su
    ID) y, en una base sin ellas (sin su ID, que sería el de una fila borrada), vuelven igual."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        empresa = Proveedor.objects.create(nombre='Externa Ejemplo S.L.')
        planta = Ubicacion.objects.create(sede=cls.d.sede, nombre='Planta 1')
        cls.otro_grupo = GrupoContactos.objects.create(nombre='Secretaría')
        cls.etiqueta = Etiqueta.objects.create(nombre='VIP')
        Contacto.objects.filter(pk=cls.d.lucia.pk).update(
            codigo='E-7', correo='lucia@example.org', telefono='910 000 001', cargo='Técnica', tipo='externa',
            empresa=empresa, sede=cls.d.sede, ubicacion=planta, fecha_alta=datetime.date(2024, 9, 1),
            descripcion='De guardia los lunes', comentarios='Habla inglés')
        cls.d.lucia.grupos.set([cls.d.grupo, cls.otro_grupo])
        cls.d.lucia.etiquetas.set([cls.etiqueta])
        Contacto.objects.create(nombre='Solo Código', codigo='PRV-9', tipo='externa', empresa=empresa)
        Contacto.objects.create(nombre='Mismo Código', login='mismo.codigo', codigo='PRV-9', correo='s@example.org')
        Contacto.objects.create(nombre='Solo Correo', correo='s@example.org', activo=False,
                                fecha_baja=datetime.date(2025, 6, 30))
        Contacto.objects.create(nombre='Sin Nada', cargo='Becaria')

    def datos(self):
        campos = ('nombre', 'login', 'codigo', 'correo', 'telefono', 'cargo', 'tipo', 'empresa__nombre', 'sede__nombre',
                  'ubicacion__ruta', 'fecha_alta', 'fecha_baja', 'activo', 'descripcion', 'comentarios')
        return sorted((*fila, tuple(sorted(c.grupos.values_list('nombre', flat=True))),
                       tuple(c.etiquetas.values_list('nombre', flat=True)))
                      for c, fila in ((Contacto.objects.get(pk=pk), fila) for pk, *fila in
                                      Contacto.objects.values_list('pk', *campos)))

    def test_exportada_y_vuelta_a_importar(self):
        antes = self.datos()
        exportado = self.abre(url_de(Contacto, 'exportar') + '?formato=xlsx&activo=todas').content
        filas, resultado = self.importa_excel(exportado)
        por_nombre = {f.texto.rpartition(' · ')[2]: f for f in filas['Personas']}
        self.assertEqual({n: f.estado for n, f in por_nombre.items() if f.estado != 'existe'}, {})
        self.assertEqual(por_nombre['Solo Código'].existente.nombre, 'Solo Código')    # no «Mismo Código»
        self.assertEqual(por_nombre['Solo Correo'].existente.nombre, 'Solo Correo')
        self.assertEqual((por_nombre['Sin Nada'].existente.nombre, por_nombre['Sin Nada'].por), ('Sin Nada', 'el mismo ID'))
        self.assertEqual(resultado['creadas'], 0)
        # en una base sin ellas, vuelven igual
        AsignacionLicencia.objects.filter(contacto__isnull=False).delete()      # si no, no se borran
        Contacto.objects.all().delete()
        libro = load_workbook(io.BytesIO(exportado))
        for celda, in libro['Personas'].iter_rows(min_row=2, max_col=1):
            celda.value = None
        sin_ids = io.BytesIO()
        libro.save(sin_ids)
        filas, resultado = self.importa_excel(sin_ids.getvalue())
        self.assertEqual(resultado['creadas'], len(antes), [f.errores for f in filas['Personas'] if f.errores])
        self.assertEqual(self.datos(), antes)


class ConOtrosNombres(TestCase):
    """El mecanismo de los otros nombres de una hoja y de una columna (Plantilla.antes, HOJAS_ANTES y Columna.alias),
    para cuando cambie un título, en importa_global y en una instalación vacía: ninguna plantilla los usa hoy, así que
    se prueban con nombres inventados puestos con mock.patch (como importacion.tests_cabeceras)."""

    def test_en_importa_global(self):
        por_clave('personas')                                        # las plantillas fijas, ya calculadas
        fijas = [replace(p, antes=('Gente',), columnas=tuple(replace(c, alias=('Equipos',)) if c.campo == 'grupos'
                                                             else c for c in p.columnas))
                 if p.clave == 'personas' else p for p in plantillas._FIJAS]
        with (mock.patch.object(plantillas, '_FIJAS', fijas),
              mock.patch.object(GrupoContactos, 'HOJAS_ANTES', ('Cuadrillas',), create=True),
              tempfile.TemporaryDirectory() as carpeta):
            fichero = Path(carpeta) / 'otros_nombres.xlsx'
            fichero.write_bytes(excel_con({
                'Gente': [['Nombre *', 'Login', 'Equipos'], ['Persona Nueva', 'persona.nueva', 'Soporte']],
                'Cuadrillas': [['Nombre *', 'Dentro de'], ['Informática', ''], ['Soporte', 'Informática']]}))
            salida = io.StringIO()
            call_command('importa_global', str(fichero), stdout=salida, stderr=io.StringIO())
        self.assertIn('Gente: 1', salida.getvalue())
        persona = Contacto.objects.get(login='persona.nueva')
        self.assertEqual([g.ruta for g in persona.grupos.all()], ['Informática / Soporte'])
        self.assertEqual(por_clave('personas').antes, ())                  # sin el mock, como estaba
