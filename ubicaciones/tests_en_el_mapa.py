"""
Pruebas de «En el mapa» de las ubicaciones (si salen en el mapa de la red, conexiones/mapa.py): la migración que la
añade (marcada en todas las que ya están, también en su historial), el formulario («Mostrar en el mapa»), la ficha, la
lista y su filtro, el historial y la plantilla «Ubicaciones» (columna «En el mapa», Sí o No, de ida y vuelta). Lo que
hace en el mapa lo prueba conexiones/tests_mapa.py.
"""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.urls import reverse

from importacion import exportar, segundo_plano
from importacion.models import Importacion
from importacion.plantillas import por_clave
from importacion.tests import excel_con
from importacion.vistas import TIPO_XLSX
from nucleo.historial import eventos, modelo_eventos
from nucleo.pruebas import PruebaWeb

from .models import Sede, Ubicacion

ANTES = ('ubicaciones', '0002_datos_iniciales')


class LaMigracion(TransactionTestCase):
    """ubicaciones 0003 sobre una base con ubicaciones y su historial: todas quedan en el mapa, y las filas de su
    historial también (sin un cambio que no ha hecho nadie)."""
    serialized_rollback = True      # los tipos de ubicación que trae la instalación vuelven al acabar

    def test_todas_las_que_ya_estan_salen_en_el_mapa(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate([ANTES])
        viejas = ejecutor.loader.project_state([ANTES]).apps
        SedeAntes, UbicacionAntes = viejas.get_model('ubicaciones', 'Sede'), viejas.get_model('ubicaciones',
                                                                                                 'Ubicacion')
        sede = SedeAntes.objects.create(nombre='Sede de la migración')
        cpd = UbicacionAntes.objects.create(sede=sede, nombre='CPD', ruta='CPD')
        retirada = UbicacionAntes.objects.create(sede=sede, nombre='Sala vieja', ruta='Sala vieja', estado='retirada')
        UbicacionAntes.objects.filter(pk=cpd.pk).update(comentarios='Un cambio, con su fila en el historial')

        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        self.assertEqual(sorted(Ubicacion.objects.filter(sede_id=sede.pk).values_list('nombre', 'en_mapa')),
                         [('CPD', True), ('Sala vieja', True)])
        historial = modelo_eventos(Ubicacion).objects.filter(pgh_obj_id__in=[cpd.pk, retirada.pk])
        self.assertEqual(historial.count(), 3)
        self.assertEqual(set(historial.values_list('en_mapa', flat=True)), {True})
        # en el alta sale como todo lo demás (de nada a Sí); después, ningún cambio
        self.assertFalse([c for e in eventos(Ubicacion.objects.get(pk=cpd.pk)) for c in e['cambios']
                          if c[0] == 'En el mapa' and c[1] is not None])
        # y lo nuevo sale por defecto
        self.assertTrue(Ubicacion.objects.create(sede=Sede.objects.get(pk=sede.pk), nombre='Nueva').en_mapa)


class EnLaWeb(PruebaWeb):
    def test_el_formulario_la_ficha_y_el_historial(self):
        u = self.d.cpd
        r = self.abre(reverse('ubicaciones:ubicacion_editar', args=[u.pk]))
        self.assertContains(r, 'Mostrar en el mapa')
        # sin marcar, tampoco lo de dentro, aunque lo tenga marcado
        self.assertContains(r, 'Sin marcar, ni ella ni nada de lo que tiene dentro (las ubicaciones de dentro y sus '
                               'máquinas), aunque lo tengan marcado.')
        datos = {'sede': u.sede_id, 'nombre': u.nombre, 'estado': u.estado}
        r = self.client.post(reverse('ubicaciones:ubicacion_editar', args=[u.pk]), datos)
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        u.refresh_from_db()
        self.assertFalse(u.en_mapa)             # sin marcar: no sale
        cambios = [c for e in eventos(u) for c in e['cambios'] if c[0] == 'En el mapa' and c[1] is not None]
        self.assertEqual(len(cambios), 1)
        self.assertEqual(cambios[0][1:], ('Sí', 'No'))
        r = self.abre(u.get_absolute_url())
        self.assertContains(r, 'En el mapa')
        self.client.post(reverse('ubicaciones:ubicacion_editar', args=[u.pk]), {**datos, 'en_mapa': 'on'})
        u.refresh_from_db()
        self.assertTrue(u.en_mapa)

    def test_la_lista_y_su_filtro(self):
        oculta = Ubicacion.objects.create(sede=self.d.sede, nombre='Almacén de pruebas', en_mapa=False)
        lista = reverse('ubicaciones:ubicacion_lista')
        r = self.abre(lista)
        self.assertContains(r, 'En el mapa')
        self.assertEqual({u.pk for u in self.abre(f'{lista}?en_mapa=false').context['table'].data},
                         {oculta.pk})
        self.assertNotIn(oculta.pk, {u.pk for u in self.abre(f'{lista}?en_mapa=true').context['table'].data})


class LaPlantilla(PruebaWeb):
    """La columna «En el mapa» (Sí o No; vacía, Sí) de la plantilla «Ubicaciones», que es la del Excel global: lo
    exportado se vuelve a importar igual."""

    def sube_e_importa(self, hojas):
        r = self.client.post(reverse('importacion:subir'), {'fichero': SimpleUploadedFile(
            'ubicaciones.xlsx', excel_con(hojas), content_type=TIPO_XLSX)})
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        segundo_plano.atiende_pendientes()
        importacion.refresh_from_db()
        return importacion.resultado

    def test_la_columna(self):
        p = por_clave('ubicaciones')
        columna = next(c for c in p.columnas if c.campo == 'en_mapa')
        self.assertEqual((columna.titulo, columna.formato), ('En el mapa', 'Sí / No'))
        self.assertIn('Vacía: Sí.', columna.ayuda)

    def test_de_ida_y_vuelta(self):
        Ubicacion.objects.create(sede=self.d.sede, nombre='Almacén', en_mapa=False)
        p = por_clave('ubicaciones')
        titulos = [c.titulo for c in p.en_fichero]
        filas = list(exportar.filas(p, Ubicacion.objects.order_by('pk')))
        en_mapa = {f[titulos.index('Nombre')]: f[titulos.index('En el mapa')] for f in filas}
        self.assertEqual(en_mapa, {'CPD': 'Sí', 'Almacén': 'No'})
        # en otra sede, lo exportado vuelve con su «En el mapa»
        Sede.objects.create(nombre='Sede de la plantilla')
        sin_id = [t for t in titulos if t != 'ID']
        hoja = [sin_id] + [[('Sede de la plantilla' if t == 'Sede' else f[titulos.index(t)]) for t in sin_id]
                           for f in filas]
        hoja.append(['Sede de la plantilla' if t == 'Sede' else 'Sala sin decir' if t == 'Nombre' else ''
                     for t in sin_id])
        resultado = self.sube_e_importa({p.hoja: hoja})
        self.assertEqual(resultado['errores'], 0, resultado)
        self.assertEqual(sorted(Ubicacion.objects.filter(sede__nombre='Sede de la plantilla')
                                .values_list('nombre', 'en_mapa')),
                         [('Almacén', False), ('CPD', True), ('Sala sin decir', True)])
