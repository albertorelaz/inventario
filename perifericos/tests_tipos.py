"""
Pruebas del catálogo de los tipos de periférico: los cuatro que trae la instalación, el icono y el
plural cuando van vacíos, el nombre sin repetir sin mirar mayúsculas ni tildes, sus páginas, el menú, el enlace de
Ajustes y los permisos de los dos grupos, su plantilla (lo exportado vuelve «Ya está»; en «Altas y cambios» cambian el
plural, el icono y las mayúsculas del nombre) y el Excel entero (vienen con la instalación: no cuentan como datos y
sobrescribir no los borra). Todo con datos inventados.
"""
import csv
import importlib
import io

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from importacion import sobrescribir
from importacion.management.commands.exporta_global import _apana
from importacion.management.commands.importa_global import DE_SERIE, con_datos
from importacion.plantillas import por_clave
from importacion.tests_cambios import Cambios
from nucleo.ajustes import catalogos
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.menu import secciones

from .models import TipoPeriferico

CUATRO = [('Monitor', 'Monitores', 'ti-device-desktop', 1, True, True),
          ('Cámara', 'Cámaras', 'ti-device-computer-camera', 2, True, True),
          ('Micrófono', 'Micrófonos', 'ti-microphone', 3, True, True),
          ('Otro', 'Otros periféricos', 'ti-device-usb', 4, True, True)]
CAMPOS = ('nombre', 'nombre_plural', 'icono_propio', 'orden', 'en_menu', 'se_presta')


class LosDeLaInstalacion(TestCase):
    def test_los_cuatro_con_su_plural_su_icono_y_su_orden(self):
        """Los pone la migración (perifericos 0004), también en la base vacía de las pruebas."""
        self.assertEqual(list(TipoPeriferico.objects.values_list(*CAMPOS)), CUATRO)
        self.assertEqual([t.plural() for t in TipoPeriferico.objects.all()],
                         ['Monitores', 'Cámaras', 'Micrófonos', 'Otros periféricos'])
        # con su historial: el alta, de la migración
        evento = modelo_eventos(TipoPeriferico).objects.get(pgh_obj__nombre='Monitor')
        self.assertEqual(evento.pgh_label, 'insert')

    def test_la_migracion_no_duplica_los_que_ya_hay(self):
        """Uno que ya se llama así, sin mirar mayúsculas ni tildes, se queda como está; los que faltan, se crean."""
        migracion = importlib.import_module('perifericos.migrations.0004_los_cuatro_tipos')
        TipoPeriferico.objects.exclude(nombre='Monitor').delete()
        TipoPeriferico.objects.filter(nombre='Monitor').update(nombre='MONITOR', nombre_plural='Pantallas')
        TipoPeriferico.objects.create(nombre='camara', icono_propio='ti-camera')
        migracion.crea_tipos(apps, None)
        self.assertEqual(sorted(TipoPeriferico.objects.values_list('nombre', 'nombre_plural', 'icono_propio')),
                         [('MONITOR', 'Pantallas', 'ti-device-desktop'), ('Micrófono', 'Micrófonos', 'ti-microphone'),
                          ('Otro', 'Otros periféricos', 'ti-device-usb'), ('camara', '', 'ti-camera')])


class ElTipo(TestCase):
    def test_icono_vacio_y_validado(self):
        docking = TipoPeriferico(nombre='Docking')
        self.assertEqual((docking.icono_visible(), docking.icono()), ('ti-device-usb', ('ti-device-usb', None)))
        docking.icono_propio = ' Plug-Connected '
        docking.full_clean()                            # «plug-connected» es el icono ti-plug-connected
        self.assertEqual(docking.icono_propio, 'ti-plug-connected')
        self.assertEqual(docking.icono_visible(), 'ti-plug-connected')
        with self.assertRaisesMessage(ValidationError, 'Tiene que ser el nombre de un icono de Tabler'):
            TipoPeriferico(nombre='Otra cosa', icono_propio='<b>').full_clean()

    def test_plural_vacio_es_el_nombre(self):
        self.assertEqual(TipoPeriferico(nombre='Docking').plural(), 'Docking')
        self.assertEqual(TipoPeriferico(nombre='Docking', nombre_plural='Dockings').plural(), 'Dockings')

    def test_nombre_sin_repetir_sin_mayusculas_ni_tildes(self):
        for nombre in ('monitor', ' CÁMARA ', 'Camara', 'microfono', 'OTRO'):
            with self.subTest(nombre=nombre), self.assertRaises(ValidationError) as error:
                TipoPeriferico(nombre=nombre).full_clean()
            self.assertEqual(error.exception.message_dict, {'nombre': ['Ya hay un tipo de periférico con ese nombre.']})
        # el mismo tipo, con otras mayúsculas: no choca consigo mismo
        camara = TipoPeriferico.objects.get(nombre='Cámara')
        camara.nombre = 'cámara'
        camara.full_clean()
        # y la base tampoco deja repetirlo con otras mayúsculas (las tildes, solo clean: un índice no lleva unaccent)
        with self.assertRaises(IntegrityError), transaction.atomic():
            TipoPeriferico.objects.create(nombre='MONITOR')

    def test_ningun_dato_le_apunta_aun(self):
        """Sin periféricos ni campos que le apunten (los tipos de cada periférico llegan después): se borra."""
        docking = TipoPeriferico.objects.create(nombre='Docking')
        docking.delete()
        self.assertFalse(TipoPeriferico.objects.filter(nombre='Docking').exists())


class Paginas(Cambios):
    def test_lista_con_su_icono_y_su_plural(self):
        TipoPeriferico.objects.create(nombre='Docking', orden=5, en_menu=False, se_presta=False)
        r = self.abre(url_de(TipoPeriferico, 'lista'))
        self.assertEqual([t.nombre for t in r.context['table'].data],
                         ['Monitor', 'Cámara', 'Micrófono', 'Otro', 'Docking'])            # por su orden
        self.assertContains(r, 'ti-device-computer-camera')
        self.assertContains(r, 'Otros periféricos')
        self.assertContains(r, '<span class="text-secondary">Docking</span>', html=True)     # sin plural: el nombre
        filtrada = self.abre(url_de(TipoPeriferico, 'lista') + '?en_menu=false')
        self.assertEqual([t.nombre for t in filtrada.context['table'].data], ['Docking'])
        filtrada = self.abre(url_de(TipoPeriferico, 'lista') + '?se_presta=true&q=otros')
        self.assertEqual([t.nombre for t in filtrada.context['table'].data], ['Otro'])

    def test_alta_ficha_cambio_e_historial(self):
        r = self.abre(url_de(TipoPeriferico, 'nuevo'))
        self.assertContains(r, 'data-inv-iconos')                   # el buscador de iconos
        r = self.client.post(url_de(TipoPeriferico, 'nuevo'), {'nombre': 'Camara', 'orden': 0})
        self.assertEqual(r.context['form'].errors['nombre'], ['Ya hay un tipo de periférico con ese nombre.'])
        r = self.client.post(url_de(TipoPeriferico, 'nuevo'), {
            'nombre': 'Auriculares', 'nombre_plural': 'Auriculares', 'icono_propio': 'headphones', 'orden': 5,
            'en_menu': 'on', 'comentarios': 'Los de las videollamadas'})
        self.assertEqual(r.status_code, 302)
        auriculares = TipoPeriferico.objects.get(nombre='Auriculares')
        self.assertEqual((auriculares.icono_propio, auriculares.en_menu, auriculares.se_presta),
                         ('ti-headphones', True, False))
        ficha = self.abre(auriculares.get_absolute_url())
        self.assertContains(ficha, 'ti-headphones')
        datos = {c['etiqueta']: c['valor'] for c in ficha.context['campos']}
        self.assertEqual(datos['Nombre en plural'], 'Auriculares')
        r = self.client.post(url_de(TipoPeriferico, 'editar', auriculares.pk), {
            'nombre': 'Auriculares', 'nombre_plural': 'Cascos', 'icono_propio': 'ti-headphones', 'orden': 5,
            'se_presta': 'on'})
        self.assertEqual(r.status_code, 302)
        historial = self.abre(url_de(TipoPeriferico, 'historial', auriculares.pk))
        cambios = [c for e in historial.context['eventos'] for c in e['cambios']]
        self.assertIn(('Nombre en plural', 'Auriculares', 'Cascos'), cambios)

    def test_en_el_menu_de_catalogos_detras_de_las_categorias(self):
        catalogos = [(o[0], o[1], o[4], o[5]) for o in dict((s, o) for s, _, o in secciones())['Catálogos']]
        self.assertEqual(catalogos[:2], [
            ('Categorías de máquina', 'maquinas:categoriamaquina_lista', 'maquinas.view_categoriamaquina',
             'maquinas.categoriamaquina'),
            ('Tipos de periférico', 'perifericos:tipoperiferico_lista', 'perifericos.view_tipoperiferico',
             'perifericos.tipoperiferico')])
        # la ficha marca su opción
        r = self.abre(TipoPeriferico.objects.first().get_absolute_url())
        self.assertEqual(r.context['menu_clave'], 'perifericos.tipoperiferico')

    def test_desde_ajustes(self):
        r = self.abre(reverse('nucleo:ajustes'))
        self.assertIn({'nombre': 'Tipos de periférico', 'url': url_de(TipoPeriferico, 'lista'), 'icono': 'ti-printer'},
                      r.context['catalogos'])

    def test_los_dos_grupos_lo_ven_y_no_lo_cambian(self):
        monitor = TipoPeriferico.objects.get(nombre='Monitor')
        for grupo in ('Uso diario', 'Solo lectura'):
            with self.subTest(grupo=grupo):
                usuario = self.usuario_con_grupo(grupo)
                self.client.force_login(usuario)
                r = self.abre(url_de(TipoPeriferico, 'lista'))
                menu = {e['texto'] for s in r.context['menu'] for e in s['entradas']}
                self.assertIn('Tipos de periférico', menu)
                self.abre(monitor.get_absolute_url())
                self.abre(url_de(TipoPeriferico, 'nuevo'), 403)
                self.abre(url_de(TipoPeriferico, 'editar', monitor.pk), 403)
                self.abre(url_de(TipoPeriferico, 'borrar', monitor.pk), 403)
                self.assertIn('Tipos de periférico', [c['nombre'] for c in catalogos(usuario)])
                usuario.delete()


class Plantilla(Cambios):
    def csv(self, texto):
        return texto.replace('\n', '\r\n')

    def test_sus_columnas(self):
        plantilla = por_clave('tipos-de-periferico')
        self.assertEqual((plantilla.hoja, plantilla.seccion, plantilla.menu, plantilla.modelo),
                         ('Tipos de periférico', 'Catálogos', 'Tipos de periférico', 'perifericos.TipoPeriferico'))
        self.assertEqual([(c.titulo, c.obligatoria) for c in plantilla.columnas],
                         [('Nombre', True), ('Nombre en plural', False), ('Icono', False), ('Orden', False),
                          ('En el menú', False), ('Se presta', False), ('Comentarios', False)])
        ayudas = {c.titulo: c.ayuda for c in plantilla.columnas}
        self.assertIn('Vacía: Sí.', ayudas['En el menú'])
        self.assertIn('Vacía: Sí.', ayudas['Se presta'])
        self.assertIn('Vacío: el nombre.', ayudas['Nombre en plural'])

    def test_importar_altas(self):
        importacion, analisis = self.sube(csv_=self.csv(
            'Nombre *;Nombre en plural;Icono;Orden;En el menú;Se presta;Comentarios\n'
            'Docking;Dockings;plug-connected;5;No;No;En las salas\n'
            'Auriculares;;;;;;\n'
            'Camara;;;;;;\n'
            'monitor;;;;;;\n'), plantilla='tipos-de-periferico', cambios=False)
        docking, auriculares, camara, monitor = self.filas(analisis)
        self.assertEqual((docking.estado, auriculares.estado, monitor.estado), ('nueva', 'nueva', 'existe'))
        self.assertEqual(camara.estado, 'error')
        self.assertIn('Ya hay un tipo de periférico con ese nombre.', ' '.join(str(e) for e in camara.errores))
        importacion, analisis = self.sube(csv_=self.csv(
            'Nombre *;Nombre en plural;Icono;Orden;En el menú;Se presta;Comentarios\n'
            'Docking;Dockings;plug-connected;5;No;No;En las salas\n'
            'Auriculares;;;;;;\n'), plantilla='tipos-de-periferico', cambios=False)
        self.assertEqual(self.importa(importacion)['creadas'], 2)
        self.assertEqual(TipoPeriferico.objects.filter(nombre__in=('Docking', 'Auriculares')).order_by('nombre')
                         .values_list(*CAMPOS, 'comentarios')[::1],
                         [('Auriculares', '', '', 0, True, True, ''),
                          ('Docking', 'Dockings', 'ti-plug-connected', 5, False, False, 'En las salas')])

    def exportado(self):
        texto = self.abre(url_de(TipoPeriferico, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        return list(csv.reader(io.StringIO(texto), delimiter=';'))

    def como_csv(self, filas):
        salida = io.StringIO()
        csv.writer(salida, delimiter=';').writerows(filas)
        return salida.getvalue()

    def test_lo_exportado_vuelve_ya_esta(self):
        TipoPeriferico.objects.create(nombre='Docking', nombre_plural='Dockings', icono_propio='ti-plug-connected',
                                      orden=9, en_menu=False, se_presta=False, comentarios='Con «comillas»; y punto')
        filas = self.exportado()
        self.assertEqual(filas[0][:2], ['ID', 'Nombre *'])
        self.assertEqual(len(filas), 6)
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                _, analisis = self.sube(csv_=self.como_csv(filas), plantilla='tipos-de-periferico', cambios=cambios)
                self.assertEqual({f.estado for f in self.filas(analisis)}, {'existe'},
                                 [(f.errores, self.cambios(f)) for f in self.filas(analisis)])

    def test_altas_y_cambios_el_plural_el_icono_y_las_mayusculas(self):
        filas = self.exportado()
        cabecera = filas[0]
        nombre, plural, icono = (cabecera.index(c) for c in ('Nombre *', 'Nombre en plural', 'Icono'))
        for fila in filas[1:]:
            if fila[nombre] == 'Otro':
                fila[plural] = 'Otros'
            elif fila[nombre] == 'Cámara':
                fila[icono] = 'camera'                      # sin «ti-»: lo pone el modelo
            elif fila[nombre] == 'Monitor':
                fila[nombre] = 'MONITOR'                    # con otras mayúsculas, como viene
        # sin la columna ID: se reconoce por el nombre sin mayúsculas
        sin_id = [f[1:] for f in filas]
        _, analisis = self.sube(csv_=self.como_csv(sin_id), plantilla='tipos-de-periferico', cambios=False)
        self.assertEqual({f.estado for f in self.filas(analisis)}, {'existe'})        # «Solo altas»: no se toca
        importacion, analisis = self.sube(csv_=self.como_csv(sin_id), plantilla='tipos-de-periferico')
        cambian = sorted((f.texto, f.estado, self.cambios(f)) for f in self.filas(analisis) if f.estado != 'existe')
        self.assertEqual(cambian, [
            ('Cámara', 'cambia', ['Icono: ti-device-computer-camera → ti-camera']),
            ('MONITOR', 'cambia', ['Nombre: Monitor → MONITOR']),
            ('Otro', 'cambia', ['Nombre en plural: Otros periféricos → Otros'])])
        self.importa(importacion)
        self.assertEqual(list(TipoPeriferico.objects.values_list('nombre', 'nombre_plural', 'icono_propio')), [
            ('MONITOR', 'Monitores', 'ti-device-desktop'), ('Cámara', 'Cámaras', 'ti-camera'),
            ('Micrófono', 'Micrófonos', 'ti-microphone'), ('Otro', 'Otros', 'ti-device-usb')])


class ExcelEntero(TestCase):
    def test_no_cuentan_como_datos_y_sobrescribir_no_los_borra(self):
        TipoPeriferico.objects.create(nombre='Docking', orden=9)
        self.assertIn('perifericos.TipoPeriferico', DE_SERIE)
        self.assertEqual(con_datos(), [])                   # importa_global sigue viendo una instalación vacía
        borrar, _, _ = sobrescribir.que_se_borra()
        self.assertNotIn(TipoPeriferico, borrar)
        sobrescribir.vacia()
        self.assertEqual(TipoPeriferico.objects.count(), 5)

    def test_exporta_global_aparta_los_que_solo_cambian_en_las_tildes(self):
        """La web y la plantilla no dejan escribirlos, pero el Excel no los distinguiría: el más nuevo lleva « (2)»,
        con su nota (como los demás catálogos, exporta_global.REPETIDOS)."""
        TipoPeriferico.objects.create(nombre='Camara')
        dice = []
        with transaction.atomic():
            _apana(dice.append)
            camara = TipoPeriferico.objects.get(nombre='Camara (2)')
            transaction.set_rollback(True)
        self.assertIn('Tipo de periférico «Camara» → «Camara (2)»', dice)
        self.assertEqual(camara.comentarios, 'Se llamaba «Camara» (migración).')
