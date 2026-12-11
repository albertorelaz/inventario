"""
Notas, historial y Registro de cambios: las notas se borran con su objeto
(Base.notas_objeto) sin ser un campo de nada; las huérfanas que ya hubiera salen en el Registro junto a la Baja de su
objeto; el historial y las notas se descargan en CSV y Excel (nucleo.descargas: una fila por dato cambiado, en la
hora local, con el contexto, el tope con su aviso y lo más reciente primero), desde la pestaña Historial de un objeto
y desde el Registro con sus filtros; y en el Registro, los nombres legibles de lo que no tiene campo de nombre, el
enlace a la importación y ningún enlace a lo que ya no existe.
"""
import csv
import io
from datetime import UTC, datetime, timedelta
from unittest import mock

import pghistory
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.fields import GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from aplicaciones.models import Aplicacion, Despliegue, Software, SoftwareInstalado
from importacion import orden
from importacion.exportar import cabeceras
from importacion.models import Importacion
from importacion.plantillas import todas
from licencias.models import AsignacionLicencia, Licencia
from maquinas.models import Fabricante, Maquina
from ubicaciones.models import Sede

from . import descargas
from . import registro as r
from .ficha import campos_ficha, url_de
from .historial import modelo_eventos
from .models import Ajustes, Base, Etiqueta, Nota
from .pruebas import ConsultasFijas, PruebaWeb
from .rutas import PAGINAS
from .vistas import Historial


def csv_de(respuesta):
    return list(csv.reader(io.StringIO(respuesta.content.decode('utf-8-sig')), delimiter=';'))


def xlsx_de(respuesta):
    hoja = load_workbook(io.BytesIO(respuesta.content)).active
    return [list(fila) for fila in hoja.iter_rows(values_only=True)]


def a_las(modelo, pk, cuando, label=None):
    """Pone la hora de las fotos de un objeto (todas, o las de esa acción): en una prueba, todo lo que pasa lleva la
    misma (la de la transacción) y no se podría ver qué va antes."""
    fotos = modelo_eventos(modelo).objects.filter(pgh_obj_id=pk)
    if label:
        fotos = fotos.filter(pgh_label=label)
    fotos.update(pgh_created_at=cuando)


class Ayudas(PruebaWeb):
    def setUp(self):
        super().setUp()
        self.instalacion = Ajustes.actuales().id_instalacion

    def id_de(self, objeto):
        return f'{objeto._meta.model_name}-{objeto.pk}@{self.instalacion}'

    def con_permisos(self, nombre, *codigos):
        usuario = get_user_model().objects.create_user(nombre, '', None, first_name=nombre.capitalize())
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=codigos))
        return usuario

    def importa_csv(self, texto, plantilla, nombre='cambios.csv'):
        """Sube un CSV en «Altas y cambios» y lo importa (como en la web), y devuelve la importación."""
        datos = {'fichero': SimpleUploadedFile(nombre, texto.encode('utf-8-sig'), content_type='text/csv'),
                 'plantilla': plantilla, 'cambios': 'on'}
        respuesta = self.client.post(reverse('importacion:subir'), datos)
        self.assertEqual(respuesta.status_code, 302)
        importacion = Importacion.objects.order_by('-pk').first()
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        importacion.refresh_from_db()
        self.assertEqual(importacion.estado, Importacion.Estado.HECHA)
        return importacion


class NotasConSuObjeto(Ayudas):
    def nota(self, objeto, texto):
        return Nota.objects.create(objeto=objeto, texto=texto, autor='Pruebas')

    def notas_de(self, modelo, pk):
        return Nota.objects.filter(tipo_objeto=ContentType.objects.get_for_model(modelo), id_objeto=pk).count()

    def test_borrar_un_objeto_borra_sus_notas(self):
        pc = Maquina.objects.create(nombre='PC-BORRAR')
        self.nota(pc, 'Se recicla en enero')
        self.nota(pc, 'Disco ya borrado')
        de_otro = self.nota(self.d.vm, 'De la VM')
        self.assertEqual(pc.notas_objeto.count(), 2)
        respuesta = self.client.post(url_de(Maquina, 'borrar', pc.pk))
        self.assertEqual(respuesta.status_code, 302)
        self.assertFalse(Maquina.objects.filter(pk=pc.pk).exists())
        self.assertEqual(self.notas_de(Maquina, pc.pk), 0)
        self.assertTrue(Nota.objects.filter(pk=de_otro.pk).exists())         # las de los demás se quedan
        self.assertTrue(Nota.objects.filter(texto='Cambiado el disco').exists())

    def test_tambien_un_despliegue_y_una_asignacion_de_licencia_con_su_campo_notas(self):
        # los dos tienen un campo «notas» de texto: la relación se llama notas_objeto para no taparlo
        despliegue = self.d.despliegue
        despliegue.notas = 'Detrás del proxy'
        despliegue.save()
        self.nota(despliegue, 'Se migra en marzo')
        suite = Licencia.objects.create(producto='Suite ofimática E3', puestos=5)
        asignacion = AsignacionLicencia.objects.create(licencia=suite, maquina=self.d.pc, notas='Puesto de pruebas')
        self.nota(asignacion, 'Se libera al jubilarse el equipo')
        despliegue.refresh_from_db()
        self.assertEqual((despliegue.notas, despliegue.notas_objeto.count()), ('Detrás del proxy', 1))
        self.assertEqual((asignacion.notas, asignacion.notas_objeto.count()), ('Puesto de pruebas', 1))

        self.client.post(url_de(Despliegue, 'borrar', despliegue.pk))
        self.assertFalse(Despliegue.objects.filter(pk=despliegue.pk).exists())
        self.assertEqual(self.notas_de(Despliegue, despliegue.pk), 0)
        # la asignación se borra con su licencia (en cascada): sus notas, también
        suite.delete()
        self.assertFalse(AsignacionLicencia.objects.filter(pk=asignacion.pk).exists())
        self.assertEqual(self.notas_de(AsignacionLicencia, asignacion.pk), 0)

    def test_no_es_un_campo_de_nada(self):
        modelos = [m for m in apps.get_models() if issubclass(m, Base)]
        self.assertGreater(len(modelos), 20)
        for modelo in modelos:
            with self.subTest(modelo=modelo._meta.label):
                self.assertIsInstance(modelo._meta.get_field('notas_objeto'), GenericRelation)
                nombres = {f.name for f in modelo._meta.concrete_fields} | {f.name for f in modelo._meta.many_to_many}
                self.assertNotIn('notas_objeto', nombres)
                self.assertNotIn('notas_objeto', {f.name for f in modelo_eventos(modelo)._meta.fields})
                self.assertEqual(orden._apunta(modelo._meta.label, {'nucleo.Nota'}), set())   # ni el orden
        for modelo, formulario in PAGINAS.items():
            with self.subTest(formulario=modelo._meta.label):
                self.assertNotIn('notas_objeto', formulario.base_fields)
        for plantilla in todas():
            with self.subTest(plantilla=plantilla.clave):
                self.assertNotIn('notas_objeto', {c.campo for c in plantilla.columnas})
                titulos = [t.lower() for t, _, _ in cabeceras(plantilla, apps.get_model(plantilla.modelo))]
                self.assertNotIn('notas objeto', titulos)
        # en la ficha, el campo «notas» del despliegue sí; la relación, no
        nombres = [c.get('campo') for c in campos_ficha(self.d.despliegue)]
        self.assertIn('notas', nombres)
        self.assertNotIn('notas_objeto', nombres)
        self.assertNotContains(self.abre(self.d.despliegue.get_absolute_url()), 'otas objeto')
        exportado = csv_de(self.abre(url_de(Despliegue, 'exportar') + '?formato=csv'))
        self.assertNotIn('notas objeto', [t.lower() for t in exportado[0]])
        # y ninguna app tiene migraciones por hacer
        call_command('makemigrations', check=True, dry_run=True, stdout=io.StringIO())


class HuerfanasEnElRegistro(Ayudas):
    def test_junto_a_la_baja_de_su_objeto(self):
        acme = Fabricante.objects.create(nombre='Acme')
        pk = acme.pk
        with pghistory.context(usuario='Pruebas', motivo='Ya no se compra'):
            acme.delete()
        # una nota que se ha quedado sin su objeto (un borrado que no pasó por Base.notas_objeto)
        Nota.objects.create(tipo_objeto=ContentType.objects.get_for_model(Fabricante), id_objeto=pk,
                            texto='Los monitores viejos eran suyos', tipo='aviso', autor='Pruebas')
        respuesta = self.abre(reverse('nucleo:registro') + '?tipo=maquinas.fabricante')
        de_acme = [f for f in respuesta.context['filas'] if f['id'] == pk]
        baja = next(f for f in de_acme if f['accion'] == 'delete')
        self.assertEqual([n.texto for n in baja['notas']], ['Los monitores viejos eran suyos'])
        self.assertEqual(next(f for f in de_acme if f['accion'] == 'insert')['notas'], [])
        self.assertContains(respuesta, 'Los monitores viejos eran suyos', count=1)
        self.assertContains(respuesta, 'Nota · Atención')

    def test_las_de_lo_que_existe_no_salen(self):
        respuesta = self.abre(reverse('nucleo:registro'))
        self.assertTrue(any(f['id'] == self.d.pc.pk for f in respuesta.context['filas']))
        self.assertNotContains(respuesta, 'Cambiado el disco')          # la nota del PC, en su pestaña Historial
        self.assertTrue(all(f['notas'] == [] for f in respuesta.context['filas']))


class ExportarElHistorial(Ayudas):
    def cambia_la_etiqueta(self):
        """Cambia dos datos de la etiqueta Informática con una importación en «Altas y cambios», con el alta y el
        cambio en horas conocidas."""
        etiqueta = self.d.etiqueta
        importacion = self.importa_csv('Nombre;Color;Descripción\nInformática;ff0000;Del departamento\n', 'etiquetas')
        a_las(Etiqueta, etiqueta.pk, datetime(2025, 12, 1, 9, 0, tzinfo=UTC), 'insert')
        a_las(Etiqueta, etiqueta.pk, datetime(2026, 1, 15, 23, 30, tzinfo=UTC), 'update')
        return etiqueta, importacion

    def test_un_cambio_de_dos_datos_son_dos_filas_en_hora_local_y_con_su_importacion(self):
        etiqueta, importacion = self.cambia_la_etiqueta()
        url = url_de(Etiqueta, 'historial_exportar', etiqueta.pk)
        respuesta = self.abre(url + '?formato=csv')
        self.assertEqual(respuesta['Content-Disposition'],
                         f'attachment; filename="historial-etiqueta-{etiqueta.pk}_{timezone.localdate():%Y%m%d}.csv"')
        filas = csv_de(respuesta)
        self.assertEqual(filas[0], r.COLUMNAS_HISTORIAL)
        cambios = [f for f in filas[1:] if f[1] == 'Cambio']
        self.assertEqual(sorted((f[5], f[6], f[7]) for f in cambios),
                         [('Color', '2196f3', 'ff0000'), ('Descripción', '', 'Del departamento')])
        pagina = reverse('importacion:importar', args=[importacion.pk])
        for fila in cambios:
            self.assertEqual(fila[:5], ['16/01/2026 00:30', 'Cambio', 'Etiqueta', self.id_de(etiqueta), 'Informática'])
            self.assertEqual(fila[8:], ['Admin', 'Importación (cambios.csv)', pagina, str(importacion.pk)])
        # lo más reciente primero: el cambio, y luego el alta (un dato por fila, con antes vacío)
        self.assertEqual([f[1] for f in filas[1:]][:2], ['Cambio', 'Cambio'])
        altas = [f for f in filas[1:] if f[1] == 'Alta']
        self.assertIn(['01/12/2025 10:00', 'Alta', 'Etiqueta', self.id_de(etiqueta), 'Informática', 'Nombre', '',
                       'Informática', 'Pruebas', 'Datos de ejemplo', '', ''], altas)
        self.assertEqual(filas[1:], cambios + altas)

        # en Excel, lo mismo, con la fecha como fecha (en la hora local) y el número de la importación como número
        libro = xlsx_de(self.abre(url + '?formato=xlsx'))
        self.assertEqual(list(libro[0]), r.COLUMNAS_HISTORIAL)
        self.assertEqual(libro[1][:5], [datetime(2026, 1, 16, 0, 30), 'Cambio', 'Etiqueta', self.id_de(etiqueta),
                                        'Informática'])
        self.assertEqual(libro[1][8:], ['Admin', 'Importación (cambios.csv)', pagina, importacion.pk])
        self.assertEqual(len(libro), len(filas))

        # desde el Registro, con sus filtros, las mismas filas
        registro = csv_de(self.abre(reverse('nucleo:registro_exportar')
                                    + '?tipo=nucleo.etiqueta&dias=3650&formato=csv'))
        self.assertEqual(registro, filas)
        self.assertEqual(csv_de(self.abre(reverse('nucleo:registro_exportar') + '?tipo=nucleo.etiqueta&formato=csv')),
                         [r.COLUMNAS_HISTORIAL])       # en los últimos 7 días, nada

    def test_enlace_a_la_importacion_para_quien_puede_verla(self):
        etiqueta, importacion = self.cambia_la_etiqueta()
        resultado = reverse('importacion:revision', args=[importacion.pk])
        registro = self.abre(reverse('nucleo:registro') + '?tipo=nucleo.etiqueta&dias=3650')
        cambio = next(f for f in registro.context['filas'] if f['accion'] == 'update')
        self.assertEqual((cambio['motivo'], cambio['url_importacion']), ('Importación (cambios.csv)', resultado))
        self.assertContains(registro, f'<a href="{resultado}">Importación (cambios.csv)</a>', html=True)
        historial = self.abre(url_de(Etiqueta, 'historial', etiqueta.pk))
        self.assertContains(historial, f'<a href="{resultado}">Importación (cambios.csv)</a>', html=True)
        self.abre(resultado)
        # otra cuenta que importa, pero no la subió: la ve sin enlace (no puede abrirla)
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.abre(resultado, 404)
        for url in (reverse('nucleo:registro') + '?tipo=nucleo.etiqueta&dias=3650',
                    url_de(Etiqueta, 'historial', etiqueta.pk)):
            pagina = self.abre(url)
            self.assertContains(pagina, 'Importación (cambios.csv)')
            self.assertNotContains(pagina, resultado)
        # una importación que ya no existe no se enlaza
        self.client.force_login(self.admin)
        importacion.delete()
        self.assertNotContains(self.abre(reverse('nucleo:registro') + '?tipo=nucleo.etiqueta&dias=3650'), resultado)

    def test_una_baja_es_una_fila_y_los_campos_personalizados_van_uno_a_uno(self):
        from .models import CampoPersonalizado
        CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Planta', tipo='texto')
        sede = Sede.objects.create(nombre='Sede sur', campos_extra={'planta': 'Baja'})
        sede.campos_extra = {'planta': 'Primera'}
        sede.save()
        pk = sede.pk
        sede.delete()
        filas = csv_de(self.abre(reverse('nucleo:registro_exportar') + '?tipo=ubicaciones.sede&formato=csv'))
        de_esta = [f for f in filas[1:] if f[3] == f'sede-{pk}@{self.instalacion}']
        self.assertEqual([f[1] for f in de_esta][0], 'Baja')
        self.assertEqual(de_esta[0][4:8], ['Sede sur', '', '', ''])
        self.assertIn(['Planta', 'Baja', 'Primera'], [f[5:8] for f in de_esta if f[1] == 'Cambio'])
        self.assertIn(['Planta', '', 'Baja'], [f[5:8] for f in de_esta if f[1] == 'Alta'])

    def test_con_el_permiso_de_ver_esa_tabla(self):
        Nota.objects.create(objeto=self.d.sede, texto='Se reforma la entrada', autor='Pruebas')
        self.client.force_login(self.con_permisos('sedes', 'view_sede'))
        filas = csv_de(self.abre(reverse('nucleo:registro_exportar') + '?formato=csv'))
        self.assertEqual({f[2] for f in filas[1:]}, {'Sede'})
        notas = csv_de(self.abre(reverse('nucleo:registro_notas') + '?formato=csv'))
        self.assertEqual([f[3] for f in notas[1:]], ['Se reforma la entrada'])
        # «Qué» con una tabla que no puede ver: nada
        self.assertEqual(csv_de(self.abre(reverse('nucleo:registro_exportar') + '?tipo=maquinas.maquina&formato=csv')),
                         [r.COLUMNAS_HISTORIAL])
        self.abre(url_de(Sede, 'historial_exportar', self.d.sede.pk) + '?formato=csv')
        self.abre(url_de(Sede, 'notas_exportar', self.d.sede.pk) + '?formato=csv')
        self.abre(url_de(Maquina, 'historial_exportar', self.d.pc.pk) + '?formato=csv', 403)
        self.abre(url_de(Maquina, 'notas_exportar', self.d.pc.pk) + '?formato=csv', 403)


class TopeConSuAviso(Ayudas):
    def tres_ultimos(self):
        """Tres cambios de tres tablas, en este orden, después de todo lo demás."""
        ahora = timezone.now()
        a_las(Maquina, self.d.pc.pk, ahora + timedelta(hours=1))
        a_las(Sede, self.d.sede.pk, ahora + timedelta(hours=2))
        a_las(Etiqueta, self.d.etiqueta.pk, ahora + timedelta(hours=3))

    def test_el_fichero_dice_que_se_corta_y_trae_lo_mas_reciente(self):
        self.tres_ultimos()
        url = reverse('nucleo:registro_exportar') + '?dias=3650&formato='
        # sin pasar del tope, sin aviso y de lo más reciente a lo más antiguo: la etiqueta, la sede y el PC
        enteras = csv_de(self.abre(url + 'csv'))
        self.assertEqual(enteras[0], r.COLUMNAS_HISTORIAL)
        tablas = [f[2] for f in enteras[1:]]
        primera_de = {t: tablas.index(t) for t in ('Etiqueta', 'Sede', 'Máquina')}
        self.assertEqual(primera_de['Etiqueta'], 0)
        self.assertEqual(set(tablas[:primera_de['Sede']]), {'Etiqueta'})
        self.assertEqual(set(tablas[primera_de['Sede']:primera_de['Máquina']]), {'Sede'})
        self.assertEqual(enteras[1 + primera_de['Máquina']][4], 'OFICINAPC042')
        # con el tope en 3: el aviso, las cabeceras y las 3 primeras de antes
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 3):
            for formato, lee in (('csv', csv_de), ('xlsx', xlsx_de)):
                with self.subTest(formato=formato):
                    filas = lee(self.abre(url + formato))
                    self.assertEqual(filas[0][0], descargas.AVISO_TOPE)
                    self.assertEqual(list(filas[1]), r.COLUMNAS_HISTORIAL)
                    self.assertEqual(len(filas), 5)
                    self.assertEqual([f[3] for f in filas[2:]], [f[3] for f in enteras[1:4]])
                    self.assertEqual([f[5] for f in filas[2:]], [f[5] for f in enteras[1:4]])

    def test_sin_formulas_tampoco_en_las_cabeceras(self):
        """La cabecera de un campo personalizado es su nombre (lo pone la administración): en el CSV, con un apóstrofo
        delante si Excel lo tomaría por una fórmula, como las celdas; en el Excel, como texto."""
        cabeceras = ['=HYPERLINK("http://ejemplo.example";"x")', '@SUMA(1)', '+1', '-1', 'Nombre']
        filas = csv_de(descargas.descarga('lista', cabeceras, [['=1+1', 'b']], 'csv'))
        self.assertEqual(filas[0], ['\'=HYPERLINK("http://ejemplo.example";"x")', "'@SUMA(1)", "'+1", "'-1", 'Nombre'])
        self.assertEqual(filas[1], ["'=1+1", 'b'])
        self.assertEqual(xlsx_de(descargas.descarga('lista', cabeceras, [], 'xlsx'))[0], cabeceras)

    def test_lo_pegado_de_word_cabe_en_el_excel(self):
        """Una nota con el salto de línea de Word (\\x0b) u otro carácter de control, que un Excel no admite: en el
        Excel, el salto como un salto de línea y los demás fuera (con ellos, la descarga daba error)."""
        respuesta = descargas.descarga('notas', ['Texto'], [['Pegado de Word\x0bsegunda\x0cpágina\x02']], 'xlsx')
        self.assertEqual(xlsx_de(respuesta)[1], ['Pegado de Word\nsegunda\npágina'])
        self.assertEqual(descargas.para_excel('a\x0bb\x1fc\td\ne', salto=' '), 'a bc\td\ne')

    def test_el_ancho_de_las_columnas_del_excel(self):
        """Cada columna, tan ancha como lo más largo de sus primeras filas (un texto, su línea más larga; una fecha,
        como se ve) o su título, entre ANCHO_MIN y ANCHO_MAX: no solo como su título (los nombres y las MACs no se
        leían al abrirlo)."""
        filas = [['corto', '02:00:5E:00:53:01, 02:00:5E:00:53:02', 'y' * 300, datetime(2026, 12, 5, 10, 0),
                  'una línea\nmuy larga ' + 'z' * 25],
                 ['b', '', None, None, '']]
        columnas = ['Nombre', 'MAC', 'Notas', 'Fecha de alta', 'Texto']

        def anchos():
            hoja = load_workbook(io.BytesIO(descargas.descarga('pruebas', columnas, filas, 'xlsx').content)).active
            return [hoja.column_dimensions[letra].width for letra in 'ABCDE']
        self.assertEqual(anchos(), [descargas.ANCHO_MIN, 38, descargas.ANCHO_MAX, 18, 37])
        # solo las primeras filas: las de después no cuentan (sin ellas, el título)
        filas = [['b', '', None, None, ''], filas[0]]
        with mock.patch.object(descargas, 'MUESTRA_ANCHO', 1):
            self.assertEqual(anchos(), [descargas.ANCHO_MIN] * 3 + [len('Fecha de alta') + 4, descargas.ANCHO_MIN])

    def test_la_pagina_lo_dice(self):
        url = reverse('nucleo:registro') + '?tipo=nucleo.etiqueta&dias=3650'
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 1000):
            self.assertEqual(self.abre(url).context['aviso_tope'], '')
        # una foto (el alta de la etiqueta) con varios datos: puede que pase de 1 fila
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 1):
            respuesta = self.abre(url)
            self.assertEqual(respuesta.context['aviso_tope'], r.AVISO_PUEDE)
            self.assertContains(respuesta, 'Puede que la descarga de los cambios pase')
            Etiqueta.objects.create(nombre='Producción')
            respuesta = self.abre(url)
            self.assertEqual(respuesta.context['aviso_tope'], descargas.AVISO_TOPE)      # dos fotos: seguro
            self.assertContains(respuesta, descargas.AVISO_TOPE)
            # las notas, aparte
            self.assertEqual(respuesta.context['aviso_tope_notas'], '')
            Nota.objects.create(objeto=self.d.etiqueta, texto='Una')
            Nota.objects.create(objeto=self.d.etiqueta, texto='Otra')
            self.assertEqual(self.abre(url).context['aviso_tope_notas'], descargas.AVISO_TOPE)

    def test_en_la_pestana_historial(self):
        url = url_de(Etiqueta, 'historial', self.d.etiqueta.pk)
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 100):
            respuesta = self.abre(url)
            self.assertEqual((respuesta.context['aviso_tope'], respuesta.context['aviso_tope_notas']), ('', ''))
        # con todo leído, se sabe: el alta (nombre y color) da una fila por dato
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 2):
            self.assertEqual(self.abre(url).context['aviso_tope'], '')
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 1):
            respuesta = self.abre(url)
            self.assertEqual(respuesta.context['aviso_tope'], descargas.AVISO_TOPE)
            self.assertContains(respuesta, f'Cambios: {descargas.AVISO_TOPE}')
            filas = csv_de(self.abre(url_de(Etiqueta, 'historial_exportar', self.d.etiqueta.pk) + '?formato=csv'))
            self.assertEqual((filas[0], len(filas)), ([descargas.AVISO_TOPE], 3))
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 0):
            respuesta = self.abre(url)
            self.assertEqual(respuesta.context['aviso_tope_notas'], '')
            Nota.objects.create(objeto=self.d.etiqueta, texto='Una')
            self.assertContains(self.abre(url), f'Notas: {descargas.AVISO_TOPE}')
            notas = csv_de(self.abre(url_de(Etiqueta, 'notas_exportar', self.d.etiqueta.pk) + '?formato=csv'))
            self.assertEqual(notas, [[descargas.AVISO_TOPE], r.COLUMNAS_NOTAS])

    def test_la_pestana_ensena_los_mas_recientes(self):
        etiqueta = self.d.etiqueta
        for color in ('111111', '222222', '333333'):
            etiqueta.color = color
            etiqueta.save()
        with mock.patch.object(Historial, 'LIMITE', 2):
            respuesta = self.abre(url_de(Etiqueta, 'historial', etiqueta.pk))
        cambios = [e for e in respuesta.context['eventos'] if not e.get('nota')]
        # los dos últimos, comparados con la foto de antes (no como un alta)
        self.assertEqual([e['cambios'] for e in cambios], [[('Color', '222222', '333333')],
                                                           [('Color', '111111', '222222')]])
        self.assertContains(respuesta, '4 cambios: se enseñan los 2 más recientes')
        filas = csv_de(self.abre(url_de(Etiqueta, 'historial_exportar', etiqueta.pk) + '?formato=csv'))
        self.assertEqual([f[6:8] for f in filas[1:4]], [['222222', '333333'], ['111111', '222222'],
                                                        ['2196f3', '111111']])


class ExportarLasNotas(Ayudas):
    def setUp(self):
        super().setUp()
        self.disco = Nota.objects.get(texto='Cambiado el disco')
        self.monitor = Nota.objects.create(objeto=self.d.pc, texto='Monitor nuevo', tipo='aviso', autor='Admin')
        self.sede = Nota.objects.create(objeto=self.d.sede, texto='=Se reforma la entrada', tipo='peligro',
                                        autor='Pruebas')
        Nota.objects.filter(pk=self.disco.pk).update(creado=datetime(2026, 1, 15, 23, 30, tzinfo=UTC))
        Nota.objects.filter(pk=self.monitor.pk).update(creado=timezone.now() - timedelta(days=2))
        Nota.objects.filter(pk=self.sede.pk).update(creado=timezone.now() - timedelta(days=1))

    def test_las_de_un_objeto(self):
        respuesta = self.abre(url_de(Maquina, 'notas_exportar', self.d.pc.pk) + '?formato=csv')
        self.assertIn(f'filename="notas-maquina-{self.d.pc.pk}_', respuesta['Content-Disposition'])
        filas = csv_de(respuesta)
        self.assertEqual(filas[0], r.COLUMNAS_NOTAS)
        self.assertEqual(filas[1][1:], ['Admin', 'Atención', 'Monitor nuevo', 'Máquina', self.id_de(self.d.pc),
                                        'OFICINAPC042'])
        self.assertEqual(filas[2], ['16/01/2026 00:30', 'Pruebas', 'Información', 'Cambiado el disco', 'Máquina',
                                    self.id_de(self.d.pc), 'OFICINAPC042'])
        self.assertEqual(len(filas), 3)
        libro = xlsx_de(self.abre(url_de(Maquina, 'notas_exportar', self.d.pc.pk) + '?formato=xlsx'))
        self.assertEqual(libro[2][0], datetime(2026, 1, 16, 0, 30))
        self.assertEqual(libro[2][1:], filas[2][1:])

    def test_todas_desde_el_registro_con_sus_filtros(self):
        url = reverse('nucleo:registro_notas')
        filas = csv_de(self.abre(url + '?formato=csv'))           # los últimos 7 días
        self.assertEqual([f[3] for f in filas[1:]], ["'=Se reforma la entrada", 'Monitor nuevo'])
        self.assertEqual(filas[1][4:], ['Sede', self.id_de(self.d.sede), 'Sede central'])
        self.assertEqual([f[3] for f in csv_de(self.abre(url + '?dias=3650&formato=csv'))[1:]],
                         ["'=Se reforma la entrada", 'Monitor nuevo', 'Cambiado el disco'])
        self.assertEqual([f[3] for f in csv_de(self.abre(url + '?dias=3650&tipo=ubicaciones.sede&formato=csv'))[1:]],
                         ["'=Se reforma la entrada"])
        self.assertEqual([f[3] for f in csv_de(self.abre(url + f'?dias=3650&autor=u{self.admin.pk}&formato=csv'))[1:]],
                         ['Monitor nuevo'])
        self.assertEqual(csv_de(self.abre(url + '?autor=Escáner&formato=csv')), [r.COLUMNAS_NOTAS])
        # en Excel, el texto como texto (lo que empieza por = no es una fórmula)
        libro = xlsx_de(self.abre(url + '?formato=xlsx'))
        self.assertEqual(libro[1][3], '=Se reforma la entrada')

    def test_la_de_lo_que_ya_no_existe(self):
        acme = Fabricante.objects.create(nombre='Acme')
        pk = acme.pk
        acme.delete()
        Nota.objects.create(tipo_objeto=ContentType.objects.get_for_model(Fabricante), id_objeto=pk,
                            texto='Ya no se compra', autor='Pruebas')
        filas = csv_de(self.abre(reverse('nucleo:registro_notas') + '?tipo=maquinas.fabricante&formato=csv'))
        self.assertEqual(filas[1][3:], ['Ya no se compra', 'Fabricante', f'fabricante-{pk}@{self.instalacion}',
                                        'Acme (ya no existe)'])


class DeLaLecturaSNMP(Ayudas):
    """Lo que apunta y quita la lectura SNMP (escaner/snmp/software.py) va firmado «SNMP»: el Registro lo ofrece en
    «Quién» y filtra por él, en la página y en su descarga."""

    def test_quien_snmp(self):
        srv = Maquina.objects.create(nombre='srv-ejemplo')
        with pghistory.context(usuario='SNMP', motivo='Leído por SNMP en «srv-ejemplo»: no estaba en el catálogo'):
            libc = Software.objects.create(nombre='libc6', version='2.36-9', automatico=True)
        with pghistory.context(usuario='SNMP', motivo='El SNMP no lo ve en «srv-ejemplo» desde hace más de 7 días'):
            SoftwareInstalado.objects.create(maquina=srv, software=libc).delete()
        respuesta = self.abre(reverse('nucleo:registro'))
        self.assertIn(('SNMP', 'SNMP'), respuesta.context['autores'])
        self.assertContains(respuesta, '<option value="SNMP">SNMP</option>', html=True)
        respuesta = self.abre(reverse('nucleo:registro') + '?autor=SNMP')
        self.assertEqual(sorted((f['tipo'], f['accion'], f['quien']) for f in respuesta.context['filas']),
                         [('Software', 'insert', 'SNMP'), ('Software instalado', 'delete', 'SNMP'),
                          ('Software instalado', 'insert', 'SNMP')])
        filas = csv_de(self.abre(reverse('nucleo:registro_exportar') + '?autor=SNMP&formato=csv'))
        self.assertEqual({(f[2], f[8]) for f in filas[1:]}, {('Software', 'SNMP'), ('Software instalado', 'SNMP')})
        self.assertIn('El SNMP no lo ve en «srv-ejemplo» desde hace más de 7 días', [f[9] for f in filas[1:]])


class NombresYEnlacesEnElRegistro(Ayudas):
    def setUp(self):
        super().setUp()
        self.suite = Licencia.objects.create(producto='Suite ofimática E3', puestos=5)
        self.en_el_pc = AsignacionLicencia.objects.create(licencia=self.suite, maquina=self.d.pc)
        self.en_la_vm = AsignacionLicencia.objects.create(licencia=self.suite, maquina=self.d.vm)

    def nombres(self, respuesta):
        return {(f['tipo'], f['nombre']) for f in respuesta.context['filas']}

    def test_lo_que_no_tiene_campo_de_nombre_se_llama_como_en_su_ficha(self):
        respuesta = self.abre(reverse('nucleo:registro'))
        for esperado in (('Despliegue', 'WIKI en srv-web'),
                         ('Asignación de licencia', 'Suite ofimática E3 → OFICINAPC042'),
                         ('Software instalado', 'Tomcat 9.0.85 en srv-web'),
                         ('Periférico', str(self.d.monitor))):
            self.assertIn(esperado, self.nombres(respuesta))
        self.assertFalse(any(f['nombre'].startswith('#') for f in respuesta.context['filas']))
        # y en la descarga
        filas = csv_de(self.abre(reverse('nucleo:registro_exportar') + '?tipo=aplicaciones.despliegue&formato=csv'))
        self.assertEqual({f[4] for f in filas[1:]}, {'WIKI en srv-web'})
        # la sede, por su nombre, no por su dirección postal
        Sede.objects.filter(pk=self.d.sede.pk).update(direccion='Calle Mayor 1')
        self.d.sede.refresh_from_db()
        self.d.sede.save()
        self.assertIn(('Sede', 'Sede central'), self.nombres(self.abre(reverse('nucleo:registro'))))

    def test_sin_enlaces_a_lo_que_ya_no_existe(self):
        vm, pk = self.d.vm, self.d.vm.pk
        urls = [url_de(Maquina, None, pk), url_de(Despliegue, None, self.d.despliegue.pk),
                url_de(AsignacionLicencia, None, self.en_la_vm.pk)]
        vm.comentarios = 'Se apaga en enero'
        vm.save()
        with pghistory.context(usuario='Pruebas', motivo='Se apaga'):
            vm.delete()             # con ella, su despliegue, su software instalado y su licencia
        respuesta = self.abre(reverse('nucleo:registro'))
        filas = respuesta.context['filas']
        de_la_vm = [f for f in filas if f['objeto'] is Maquina and f['id'] == pk]
        self.assertEqual({f['accion'] for f in de_la_vm}, {'insert', 'update', 'delete'})
        self.assertTrue(all(f['url'] is None and f['url_historial'] is None for f in de_la_vm))
        self.assertEqual({f['nombre'] for f in de_la_vm}, {'srv-web'})
        # lo que se borró con ella, con su nombre (el de la VM, de su última foto) y sin enlace
        borrados = [f for f in filas if (f['objeto'], f['id']) in {(Despliegue, self.d.despliegue.pk),
                                                                    (SoftwareInstalado, self.d.software_vm.pk),
                                                                    (AsignacionLicencia, self.en_la_vm.pk)}]
        self.assertEqual({f['nombre'] for f in borrados},
                         {'WIKI en srv-web', 'Tomcat 9.0.85 en srv-web', 'Suite ofimática E3 → srv-web'})
        self.assertTrue(all(f['url'] is None for f in borrados))
        for url in urls:
            self.assertNotContains(respuesta, f'href="{url}"')
        # lo que sigue existiendo, con su enlace
        del_pc = next(f for f in filas if f['objeto'] is AsignacionLicencia and f['id'] == self.en_el_pc.pk)
        self.assertEqual(del_pc['url'], url_de(AsignacionLicencia, None, self.en_el_pc.pk))
        self.assertContains(respuesta, f'href="{url_de(Maquina, None, self.d.esxi.pk)}"')


class ConsultasQueNoCrecen(ConsultasFijas):
    def crea(self, desde, cuantas):
        """Despliegues, licencias asignadas, software instalado y notas (con sus cambios), y fabricantes que se borran
        con una nota que se queda huérfana."""
        tipo = ContentType.objects.get_for_model(Fabricante)
        suite = Licencia.objects.get_or_create(producto='Suite ofimática E3', defaults={'puestos': 500})[0]
        for i in range(desde, desde + cuantas):
            maquina = Maquina.objects.create(nombre=f'srv-{i}')
            aplicacion = Aplicacion.objects.create(nombre=f'Aplicación {i}')
            despliegue = Despliegue.objects.create(aplicacion=aplicacion, maquina=maquina, puerto=8000 + i)
            despliegue.puerto += 1
            despliegue.save()
            AsignacionLicencia.objects.create(licencia=suite, maquina=maquina)
            SoftwareInstalado.objects.create(maquina=maquina, software=Software.objects.create(nombre=f'Paquete {i}'))
            Nota.objects.create(objeto=despliegue, texto=f'Nota {i}')
            Nota.objects.create(objeto=self.d.vm, texto=f'De la VM {i}')
            self.d.vm.comentarios = f'Cambio {i}'
            self.d.vm.save()
            acme = Fabricante.objects.create(nombre=f'Acme {i}')
            pk = acme.pk
            acme.delete()
            Nota.objects.create(tipo_objeto=tipo, id_objeto=pk, texto=f'Huérfana {i}')

    def test_registro_historial_y_descargas(self):
        vm = self.d.vm.pk
        self.no_crecen([
            reverse('nucleo:registro') + '?dias=3650',
            reverse('nucleo:registro_exportar') + '?dias=3650&formato=csv',
            reverse('nucleo:registro_exportar') + '?dias=3650&formato=xlsx',
            reverse('nucleo:registro_notas') + '?dias=3650&formato=csv',
            url_de(Maquina, 'historial', vm),
            url_de(Maquina, 'historial_exportar', vm) + '?formato=csv',
            url_de(Maquina, 'notas_exportar', vm) + '?formato=xlsx',
        ], self.crea)
