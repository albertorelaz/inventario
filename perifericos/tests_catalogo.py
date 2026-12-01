"""
Pruebas del tipo de cada periférico y de cada campo personalizado sacado del catálogo de los tipos de periférico:

- las migraciones que pasan el texto de antes (monitor, camara...) al catálogo, también en el historial, y vuelven
  atrás;
- no se borra un tipo que usan periféricos; uno sin ellos, sí, con sus campos personalizados;
- el menú «Periféricos» sale del catálogo (su orden, sin los que no van «En el menú»), con la opción marcada en la
  lista y en la ficha, el título de la lista y las direcciones de antes (?tipo=monitor);
- los campos personalizados de un tipo, en el formulario, la ficha y la hoja de su tipo;
- la hoja de un tipo que ya no está en el catálogo, la ayuda nueva de Ajustes y los periféricos de los datos de
  ejemplo.
Todo con datos inventados.
"""
import io
from dataclasses import replace

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from importacion.automaticas import columnas_extra
from importacion.plantillas import POR_CLAVE
from importacion.tests_cambios import Cambios
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.menu import TiposDePeriferico
from nucleo.historial import modelo_eventos
from nucleo.models import Ajustes, CampoPersonalizado
from nucleo.pruebas import PruebaWeb
from nucleo.templatetags.inventario import marca_menu
from personas.models import Contacto

from .models import Periferico, PerifericoEvent, TipoPeriferico


class ElTextoPasaAlCatalogo(TransactionTestCase):
    """perifericos 0005 y nucleo 0003, sobre una base con periféricos y campos personalizados de antes, con su
    historial: hacia delante y otra vez hacia atrás."""
    serialized_rollback = True      # empieza con lo que crean las migraciones (los cuatro tipos...)

    ANTES = [('perifericos', '0004_los_cuatro_tipos'), ('nucleo', '0002_datos_iniciales')]

    def test_ida_y_vuelta(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.ANTES)
        viejas = ejecutor.loader.project_state(self.ANTES).apps
        PerifericoAntes = viejas.get_model('perifericos', 'Periferico')
        CampoAntes = viejas.get_model('nucleo', 'CampoPersonalizado')
        monitor = PerifericoAntes.objects.create(tipo='monitor', num_inventario='MON-7001')
        camara = PerifericoAntes.objects.create(tipo='camara', num_serie='CAM-7002', estado='almacen')
        microfono = PerifericoAntes.objects.create(tipo='microfono', num_serie='MIC-7003')
        otro = PerifericoAntes.objects.create(tipo='otro', num_serie='OTR-7004', estado='retirado')
        raro = PerifericoAntes.objects.create(tipo='docking', num_serie='DOC-7005', comentarios='Base USB-C.')
        # su historial: el alta y un cambio de tipo de cada uno
        PerifericoAntes.objects.filter(pk=microfono.pk).update(tipo='camara')
        brillo = CampoAntes.objects.create(tabla='perifericos.Periferico', tipo_periferico='monitor', nombre='Brillo',
                                           clave='brillo')
        angulo = CampoAntes.objects.create(tabla='perifericos.Periferico', tipo_periferico='Cámaras', nombre='Ángulo',
                                           clave='angulo')                                  # por su plural
        enfoque = CampoAntes.objects.create(tabla='perifericos.Periferico', tipo_periferico='webcam', nombre='Enfoque',
                                            clave='enfoque', comentarios='Solo las de sala.')
        color = CampoAntes.objects.create(tabla='perifericos.Periferico', nombre='Color', clave='color')
        eventos = PerifericoEvent.objects.count()

        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        tipo = {t.nombre: t for t in TipoPeriferico.objects.all()}

        def como(p):
            p = Periferico.objects.get(pk=p.pk)
            return p.tipo.nombre, p.estado, p.comentarios
        self.assertEqual([como(p) for p in (monitor, camara, microfono, otro, raro)],
                         [('Monitor', 'en_uso', ''), ('Cámara', 'almacen', ''), ('Cámara', 'en_uso', ''),
                          ('Otro', 'retirado', ''), ('Otro', 'en_uso', 'Base USB-C.\n\nTipo «docking» (migración).')])
        # el historial: cada fila, con el tipo del catálogo, y ninguna fila de más por la migración
        self.assertEqual(PerifericoEvent.objects.count(), eventos)
        self.assertEqual([e.tipo.nombre for e in PerifericoEvent.objects.filter(pgh_obj_id=microfono.pk)
                          .order_by('pgh_id')], ['Micrófono', 'Cámara'])
        self.assertEqual(PerifericoEvent.objects.get(pgh_obj_id=raro.pk).tipo, tipo['Otro'])
        self.assertFalse(PerifericoEvent.objects.filter(tipo=None).exists())

        def campo(c):
            c = CampoPersonalizado.objects.get(pk=c.pk)
            return c.tipo_periferico and c.tipo_periferico.nombre, c.comentarios
        self.assertEqual([campo(c) for c in (brillo, angulo, enfoque, color)],
                         [('Monitor', ''), ('Cámara', ''),
                          ('Otro', 'Solo las de sala.\n\nSolo para el tipo de periférico «webcam» (migración).'),
                          (None, '')])
        historial = modelo_eventos(CampoPersonalizado).objects.all()
        self.assertEqual({(e.pgh_obj_id, e.tipo_periferico_id) for e in historial},
                         {(brillo.pk, tipo['Monitor'].pk), (angulo.pk, tipo['Cámara'].pk),
                          (enfoque.pk, tipo['Otro'].pk), (color.pk, None)})
        # lo de después de la migración sigue apuntando en el historial, ya con el tipo
        p = Periferico.objects.get(pk=otro.pk)
        p.tipo = tipo['Monitor']
        p.save()
        self.assertEqual(p.events.latest('pgh_id').tipo, tipo['Monitor'])

        # y hacia atrás vuelve el texto (lo que no es de los cuatro, «otro»)
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.ANTES)
        viejas = ejecutor.loader.project_state(self.ANTES).apps
        PerifericoAntes = viejas.get_model('perifericos', 'Periferico')
        self.assertEqual(dict(PerifericoAntes.objects.values_list('num_serie', 'tipo').exclude(num_serie='')),
                         {'CAM-7002': 'camara', 'MIC-7003': 'camara', 'OTR-7004': 'monitor', 'DOC-7005': 'otro'})
        self.assertEqual(PerifericoAntes.objects.get(num_inventario='MON-7001').tipo, 'monitor')
        self.assertEqual(dict(viejas.get_model('nucleo', 'CampoPersonalizado').objects.values_list('nombre',
                                                                                                  'tipo_periferico')),
                         {'Brillo': 'monitor', 'Ángulo': 'camara', 'Enfoque': 'otro', 'Color': ''})
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        self.assertEqual(Periferico.objects.get(pk=raro.pk).tipo, tipo['Otro'])


class BorrarUnTipo(PruebaWeb):
    def test_con_periferico_no_y_sin_ellos_con_sus_campos(self):
        borrar = url_de(TipoPeriferico, 'borrar', self.d.tipo_camara.pk)
        r = self.client.post(borrar, follow=True)
        self.assertContains(r, f'No se puede borrar: lo usan Periférico «{self.d.camara}».')
        self.assertTrue(TipoPeriferico.objects.filter(pk=self.d.tipo_camara.pk).exists())
        microfono = TipoPeriferico.objects.get(nombre='Micrófono')
        CampoPersonalizado.objects.create(tabla='perifericos.Periferico', tipo_periferico=microfono, nombre='Patrón')
        general = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Puesto')
        self.client.post(url_de(TipoPeriferico, 'borrar', microfono.pk))
        self.assertFalse(TipoPeriferico.objects.filter(nombre='Micrófono').exists())
        self.assertEqual(list(CampoPersonalizado.objects.filter(tabla='perifericos.Periferico',
                                                                nombre__in=('Patrón', 'Puesto'))), [general])


def opciones():
    return [(texto, filtros, icono, clave) for texto, _, filtros, icono, _, clave in TiposDePeriferico().opciones()]


def marcada(respuesta):
    """El texto de la opción del menú que marca la página."""
    menu = marca_menu(respuesta.context['menu'], respuesta.context['menu_url_activa'], respuesta.context['menu_clave'])
    return [e['texto'] for s in menu for e in s['entradas'] if e['activo']]


class ElMenu(PruebaWeb):
    def test_sale_del_catalogo_en_su_orden(self):
        pk = {t.nombre: t.pk for t in TipoPeriferico.objects.all()}
        self.assertEqual(opciones(), [
            ('Monitores', f'tipo={pk["Monitor"]}', 'ti-device-desktop', f'perifericos.periferico.{pk["Monitor"]}'),
            ('Cámaras', f'tipo={pk["Cámara"]}', 'ti-device-computer-camera', f'perifericos.periferico.{pk["Cámara"]}'),
            ('Micrófonos', f'tipo={pk["Micrófono"]}', 'ti-microphone', f'perifericos.periferico.{pk["Micrófono"]}'),
            ('Otros periféricos', f'tipo={pk["Otro"]}', 'ti-device-usb', f'perifericos.periferico.{pk["Otro"]}'),
            ('Todos los periféricos', '', 'ti-list', 'perifericos.periferico')])
        # uno nuevo sin plural ni icono, delante por su orden; uno que no va en el menú no sale
        TipoPeriferico.objects.create(nombre='Docking', orden=0)
        TipoPeriferico.objects.filter(nombre='Micrófono').update(en_menu=False)
        self.assertEqual([(texto, icono) for texto, _, icono, _ in opciones()],
                         [('Docking', 'ti-device-usb'), ('Monitores', 'ti-device-desktop'),
                          ('Cámaras', 'ti-device-computer-camera'), ('Otros periféricos', 'ti-device-usb'),
                          ('Todos los periféricos', 'ti-list')])
        # en la página, con lo que se cambia en la misma petición (se lee una vez por petición)
        r = self.abre(reverse('inicio'))
        seccion = next(s for s in r.context['menu'] if s['titulo'] == 'Periféricos')
        self.assertEqual([e['texto'] for e in seccion['entradas']],
                         ['Docking', 'Monitores', 'Cámaras', 'Otros periféricos', 'Todos los periféricos'])

    def test_la_opcion_marcada_y_el_titulo(self):
        lista = reverse('perifericos:periferico_lista')
        r = self.abre(f'{lista}?tipo={self.d.tipo_camara.pk}')
        self.assertEqual((r.context['titulo'], marcada(r)), ('Cámaras', ['Cámaras']))
        r = self.abre(lista)
        self.assertEqual((r.context['titulo'], marcada(r)), ('Periféricos', ['Todos los periféricos']))
        # la ficha, la de su tipo; con su plural cambiado, el título y el menú lo dicen
        TipoPeriferico.objects.filter(pk=self.d.tipo_monitor.pk).update(nombre_plural='Pantallas')
        r = self.abre(self.d.monitor.get_absolute_url())
        self.assertEqual((r.context['menu_clave'], marcada(r)),
                         (f'perifericos.periferico.{self.d.tipo_monitor.pk}', ['Pantallas']))
        self.assertEqual(self.abre(f'{lista}?tipo={self.d.tipo_monitor.pk}').context['titulo'], 'Pantallas')
        # el formulario de uno nuevo desde la lista de un tipo
        r = self.abre(reverse('perifericos:periferico_nuevo') + f'?tipo={self.d.tipo_camara.pk}')
        self.assertEqual(marcada(r), ['Cámaras'])

    def test_las_direcciones_de_antes(self):
        lista = reverse('perifericos:periferico_lista')
        for antes, tipo in (('monitor', self.d.tipo_monitor), ('CAMARA', self.d.tipo_camara),
                            ('Micrófonos', TipoPeriferico.objects.get(nombre='Micrófono')),
                            ('otro', TipoPeriferico.objects.get(nombre='Otro'))):
            with self.subTest(antes):
                r = self.client.get(f'{lista}?tipo={antes}&estado=en_uso')
                self.assertRedirects(r, f'{lista}?tipo={tipo.pk}&estado=en_uso')
        # un tipo que ya no está: la lista sin ese filtro, con los demás
        self.assertRedirects(self.client.get(f'{lista}?tipo=impresora&estado=en_uso'), f'{lista}?estado=en_uso')
        self.assertRedirects(self.client.get(f'{lista}?tipo=impresora'), lista)


class CamposDeUnTipo(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.marco = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Marco',
                                                      tipo_periferico=cls.d.tipo_monitor)
        cls.puesto = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Puesto')
        Periferico.objects.filter(pk=cls.d.monitor.pk).update(campos_extra={'marco': 'Negro', 'puesto': 'P-12'})

    def test_en_el_formulario_y_en_la_ficha(self):
        nuevo = reverse('perifericos:periferico_nuevo')
        self.assertIn('extra_marco', self.abre(f'{nuevo}?tipo={self.d.tipo_monitor.pk}').context['form'].fields)
        campos = self.abre(f'{nuevo}?tipo={self.d.tipo_camara.pk}').context['form'].fields
        self.assertEqual(('extra_marco' in campos, 'extra_puesto' in campos), (False, True))
        # al guardar, el del tipo elegido
        r = self.client.post(nuevo, {'tipo': self.d.tipo_monitor.pk, 'estado': 'en_uso', 'num_serie': 'MON-S-9',
                                     'extra_marco': 'Blanco', 'extra_puesto': ''})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Periferico.objects.get(num_serie='MON-S-9').campos_extra, {'marco': 'Blanco'})
        ficha = {f['etiqueta'] for f in self.abre(self.d.monitor.get_absolute_url()).context['campos']}
        self.assertTrue({'Marco', 'Puesto'} <= ficha)
        ficha = {f['etiqueta'] for f in self.abre(self.d.camara.get_absolute_url()).context['campos']}
        self.assertEqual(('Marco' in ficha, 'Puesto' in ficha), (False, True))

    def test_en_la_hoja_de_su_tipo(self):
        # con el tipo fijo en la plantilla, los suyos y los generales (la hoja de todos lleva todos:
        # tests_plantilla.py)
        monitores, camaras = (replace(POR_CLAVE['perifericos'], fijos={'tipo': tipo}) for tipo in ('Monitor', 'Cámara'))
        # (la pantalla y las conexiones de los datos de prueba, como las deja la migración: perifericos.pantalla)
        self.assertEqual([c.titulo for c in columnas_extra(monitores)],
                         ['Pulgadas', 'Resolución', 'Conexiones', 'Marco', 'Puesto'])
        self.assertEqual([c.titulo for c in columnas_extra(camaras)], ['Conexiones', 'Puesto'])
        # aunque el tipo se escriba distinto en el catálogo (sin tilde, en mayúsculas)
        TipoPeriferico.objects.filter(pk=self.d.tipo_camara.pk).update(nombre='CAMARA')
        CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Ángulo',
                                          tipo_periferico=self.d.tipo_camara)
        self.assertEqual([c.titulo for c in columnas_extra(camaras)], ['Conexiones', 'Puesto', 'Ángulo'])

    def test_solo_en_los_campos_de_perifericos(self):
        campo = CampoPersonalizado(tabla='maquinas.Maquina', nombre='Marco', tipo_periferico=self.d.tipo_monitor)
        with self.assertRaisesMessage(ValidationError, 'El tipo de periférico solo vale para campos de Periféricos.'):
            campo.full_clean()
        # el desplegable, el del catálogo en su orden
        r = self.abre(url_de(CampoPersonalizado, 'nuevo'))
        self.assertEqual([str(t) for t in r.context['form'].fields['tipo_periferico'].queryset],
                         ['Monitor', 'Cámara', 'Micrófono', 'Otro'])


class LaHojaDeUnTipo(Cambios):
    def test_con_su_campo_y_su_tipo_del_catalogo(self):
        CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Marco',
                                          tipo_periferico=self.d.tipo_monitor)
        importacion, analisis = self.sube({'Monitores': [['Nº de inventario', 'Marco'], ['MON-0500', 'Gris']]},
                                          cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'nueva', fila.errores)
        self.importa(importacion)
        p = Periferico.objects.get(num_inventario='MON-0500')
        self.assertEqual((p.tipo, p.campos_extra), (self.d.tipo_monitor, {'marco': 'Gris'}))

    def test_un_tipo_que_ya_no_esta_en_el_catalogo(self):
        TipoPeriferico.objects.filter(pk=self.d.tipo_monitor.pk).update(nombre='Pantalla')
        _, analisis = self.sube({'Monitores': [['Nº de inventario'], ['MON-0501']]}, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertEqual(fila.errores,
                         ['Tipo: no existe el tipo de periférico «Monitor» (Catálogos → Tipos de periférico)'])
        # la de las cámaras lo encuentra sin la tilde ni las mayúsculas
        TipoPeriferico.objects.filter(pk=self.d.tipo_camara.pk).update(nombre='CAMARA')
        importacion, analisis = self.sube({'Cámaras': [['Nº de serie'], ['CAM-0502']]}, cambios=False)
        fila, = self.filas(analisis, 'Cámaras')
        self.assertEqual(fila.estado, 'nueva', fila.errores)
        self.importa(importacion)
        self.assertEqual(Periferico.objects.get(num_serie='CAM-0502').tipo, self.d.tipo_camara)


class AyudaDeAjustes(TestCase):
    def test_el_ping_y_el_arp_en_cada_pasada(self):
        self.assertEqual(Ajustes._meta.get_field('frecuencia_puertos').help_text,
                         'El ping y el ARP van en cada pasada del escáner (Minutos entre pasadas del escáner).')


class DatosDeEjemplo(TestCase):
    def test_un_monitor_por_cada_sobremesa_y_la_camara_del_almacen(self):
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        sobremesas = Maquina.objects.filter(categoria__nombre='Sobremesa', nombre__startswith='PC-')
        monitores = (Periferico.objects.filter(tipo__nombre='Monitor').exclude(estado='retirado')
                     .select_related('responsable'))
        self.assertTrue(sobremesas)
        self.assertEqual(sorted(m.num_inventario for m in monitores),
                         sorted(f'MON-{m.nombre.removeprefix("PC-")}' for m in sobremesas))
        # la persona del monitor es la de su puesto (la n tiene el PC-000n)
        personas = list(Contacto.objects.order_by('pk'))
        for m in monitores:
            with self.subTest(m.num_inventario):
                self.assertEqual(m.responsable, personas[int(m.num_inventario.removeprefix('MON-')) - 1])
        camara = Periferico.objects.get(tipo__nombre='Cámara')
        self.assertEqual((camara.num_serie, camara.estado, camara.ubicacion.nombre),
                         ('EJ-CAM-0001', 'almacen', 'Almacén'))
        # y el micrófono compartido y el monitor retirado (perifericos.tests_web)
        self.assertEqual(Periferico.objects.count(), len(sobremesas) + 3)
