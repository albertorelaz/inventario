"""
Pruebas de la importación en segundo plano desde la página: qué va a la cola (segundo_plano.va_a_la_cola: lo
grande, todo «Sobrescribir», todo «Fusionar» de un Excel de varias hojas, lo que llega con otra importación en marcha) y
qué sigue al momento; el panel de progreso (en cola, con su puesto y si hay un proceso que la atienda; HX-Refresh al
acabar), Parar y Volver a revisar; la revisión guardada en la página (lo mismo que la de al momento, con su botón
Importar y su huella), su descarga y la del Excel de errores; lo que hacen modo, ignorar y descartar con una importación
en la cola o importándose; y los límites de lectura.py (al_momento). Importar en la cola desde la página (lo grande,
Sobrescribir y Fusionar un Excel de varias hojas): lo mismo que al momento, con su historial; lo que falla (un error,
sin copia, Cambiada, Parar a mitad) no guarda nada, y «Volver a importar»; lo que va a la cola si otra importación está
en marcha; el resultado limitado en la página y su descarga; y la lista de importaciones sin cargar el resultado. Con
datos inventados.
"""
import io
import re
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

import pghistory
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from maquinas.models import Maquina
from nucleo.historial import modelo_eventos
from nucleo.models import Etiqueta
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from ubicaciones.models import Sede

from . import avance, copia, guardada as guardada_, lectura, proceso, segundo_plano, vistas
from .models import Importacion, Tarea
from .sobrescribir import CONFIRMACION
from .tests import excel_con
from .tests_avance import OtraImportacionLoTiene
from .tests_segundo_plano import TareaLoTiene, celdas, lo_que_dice
from .tests_sobrescribir import ConCopias
from .vistas import SE_IMPORTA, TIPO_XLSX

REVISAR, IMPORTAR = Tarea.Tipo.REVISAR, Tarea.Tipo.IMPORTAR
SEDES = [['Nombre *', 'Código', 'Comentarios'], ['Sede central', '', 'La de siempre'], ['Sede norte', 'N', ''],
         ['Sede sur', 'S', ''], ['', 'X', 'sin nombre']]
LIBRO = {'Sedes': [['Nombre *', 'Código'], ['Sede norte', 'N']],
         'Etiquetas': [['Nombre *', 'Color'], ['Urgente', 'f44336']]}
AL_MOMENTO = 'importacion.lectura.FILAS_AL_MOMENTO'


class EnLaPagina(ConCopias, PruebaWeb):
    """Ayudas: subir por la página y ver lo que sale."""

    def sube(self, contenido, nombre='prueba.xlsx', cambios=False, plantilla='', codigo=302):
        datos = {'fichero': SimpleUploadedFile(nombre, contenido, content_type=TIPO_XLSX), 'plantilla': plantilla}
        if cambios:
            datos['cambios'] = 'on'
        r = self.client.post(reverse('importacion:subir'), datos)
        self.assertEqual(r.status_code, codigo, r.content.decode()[:2000] if r.status_code != codigo else '')
        return Importacion.objects.order_by('-pk').first() if codigo == 302 else r

    def tarea(self, i):
        return Tarea.objects.filter(importacion=i).order_by('-pk').first()

    def elige(self, i, modo):
        self.assertEqual(self.client.post(reverse('importacion:modo', args=[i.pk]), {'modo': modo}).status_code, 302)
        i.refresh_from_db()
        return i


class QueVaALaCola(EnLaPagina):
    def test_lo_grande_va_a_la_cola(self):
        with mock.patch(AL_MOMENTO, 2):
            i = self.sube(excel_con({'Sedes': SEDES[:4]}))
        self.assertTrue(i.en_segundo_plano)
        t = self.tarea(i)
        self.assertEqual((t.tipo, t.estado, t.pedida_por, t.datos['porque']),
                         (REVISAR, Tarea.Estado.EN_COLA, self.admin, segundo_plano.GRANDE))
        self.assertEqual((i.entidad, i.es_global, i.revision), ('sedes', False, {}))
        pagina = self.abre(i.get_absolute_url())
        self.assertContains(pagina, 'En cola')
        self.assertContains(pagina, 'Puesto 1 en la cola')
        self.assertContains(pagina, segundo_plano.GRANDE)
        self.assertContains(pagina, 'No hay ningún proceso de tareas en marcha')
        self.assertContains(pagina, reverse('importacion:parar', args=[i.pk]))
        self.assertContains(pagina, f'hx-get="{reverse("importacion:progreso", args=[i.pk])}"')
        self.assertNotIn('analisis', pagina.context)
        with TareaLoTiene():
            pagina = self.abre(i.get_absolute_url())
        self.assertContains(pagina, 'En cola')
        self.assertNotContains(pagina, 'No hay ningún proceso de tareas en marcha')
        self.assertFalse(Sede.objects.filter(nombre='Sede norte').exists())

    def test_la_revision_guardada_es_la_de_al_momento(self):
        csv = '\n'.join(';'.join(f) for f in SEDES).encode()
        with mock.patch(AL_MOMENTO, 2):
            i = self.sube(csv, 'sedes.csv', cambios=True, plantilla='sedes')
        ahora = proceso.analiza(csv, self.admin, 'sedes', Importacion.Modo.CAMBIOS)
        with mock.patch.object(guardada_, 'FILAS_EN_LA_PAGINA', 2):    # de una hoja grande, solo lo que dice algo
            self.assertEqual(segundo_plano.atiende_pendientes(), 1)
        pagina = self.abre(i.get_absolute_url())
        guardada = pagina.context['analisis']
        self.assertEqual(lo_que_dice(guardada), lo_que_dice(ahora))
        self.assertEqual(pagina.context['huella'], ahora.huella())
        self.assertEqual([f.estado for f in guardada.hojas[0].filas], ['cambia', 'error'])
        self.assertEqual(guardada.hojas[0].sin_nada_que_decir, 2)
        self.assertContains(pagina, 'Revisada en segundo plano el')
        self.assertContains(pagina, 'Volver a revisar')
        self.assertContains(pagina, 'Y 2 filas más sin nada que decir')
        self.assertContains(pagina, f'Importar {ahora.que_se_importa}')
        self.assertContains(pagina, f'<input type="hidden" name="huella" value="{ahora.huella()}">', html=True)
        self.assertNotContains(pagina, 'id="progreso"')
        # y se importa con esa huella
        r = self.client.post(reverse('importacion:importar', args=[i.pk]), {'huella': pagina.context['huella']})
        self.assertRedirects(r, i.get_absolute_url())
        self.assertEqual((self.tarea(i).tipo, segundo_plano.atiende_pendientes()), (IMPORTAR, 1))    # en la cola
        i.refresh_from_db()
        self.assertEqual((i.estado, i.resultado['creadas'], i.resultado['cambiadas']), ('hecha', 2, 1))
        self.assertEqual((i.revision, bytes(i.errores_excel)), ({}, b''))
        self.assertEqual(Sede.objects.get(nombre='Sede central').comentarios, 'La de siempre')

    def test_un_libro_pequeno_de_dos_hojas(self):
        # en «Solo altas», al momento
        i = self.sube(excel_con(LIBRO))
        self.assertFalse(i.en_segundo_plano or i.tareas.exists())
        self.assertTrue(i.es_global)
        self.assertIn('analisis', self.abre(i.get_absolute_url()).context)
        self.assertFalse(i.tareas.exists())
        # al elegir «Fusionar», a la cola
        self.elige(i, 'cambios')
        self.assertTrue(i.en_segundo_plano)
        self.assertEqual(self.tarea(i).datos['porque'], segundo_plano.FUSIONAR)
        # en «Altas y cambios» al subirlo, también
        i = self.sube(excel_con(LIBRO), cambios=True)
        self.assertEqual((i.en_segundo_plano, self.tarea(i).datos['porque']), (True, segundo_plano.FUSIONAR))
        # y al sobrescribir
        i = self.elige(self.sube(excel_con(LIBRO)), 'sobrescribir')
        self.assertEqual((i.en_segundo_plano, self.tarea(i).datos['porque']), (True, segundo_plano.SOBRESCRIBIR))
        # un CSV pequeño en «Altas y cambios», al momento
        i = self.sube('Nombre *\nSede norte\n'.encode(), 'sedes.csv', cambios=True, plantilla='sedes')
        self.assertFalse(i.en_segundo_plano or i.tareas.exists())

    def test_un_csv_de_mas_de_5_mb(self):
        filas = lectura.MAX_BYTES_AL_MOMENTO // 100_000 + 1        # pocas, y muy largas
        csv = ('Nombre *;Comentarios\n' + ''.join(f'Sede {n};{"x" * 100_000}\n' for n in range(filas))).encode()
        self.assertLess(filas, lectura.FILAS_AL_MOMENTO)
        i = self.sube(csv, 'sedes.csv', plantilla='sedes')
        self.assertEqual((i.en_segundo_plano, self.tarea(i).datos['porque']), (True, segundo_plano.GRANDE))
        segundo_plano.atiende_pendientes()
        self.assertEqual(self.abre(i.get_absolute_url()).context['analisis'].nuevas, filas)
        # uno de más de MAX_BYTES no pasa del formulario
        r = self.sube(b'x' * (lectura.MAX_BYTES + 1), 'enorme.csv', plantilla='sedes', codigo=400)
        self.assertContains(r, 'Ocupa más de 20 MB', status_code=400)

    def test_con_mas_del_maximo(self):
        with mock.patch(AL_MOMENTO, 2), mock.patch.object(lectura, 'MAX_FILAS', 2):
            i = self.sube(excel_con({'Sedes': SEDES[:4]}))
            segundo_plano.atiende_pendientes()
        pagina = self.abre(i.get_absolute_url())
        self.assertContains(pagina, 'Tiene más de 2 filas con datos y como mucho se pueden importar 2 de una vez '
                                    '(INVENTARIO_MAX_FILAS_IMPORTACION en el .env del servidor)')
        self.assertContains(pagina, reverse('importacion:descartar', args=[i.pk]))
        self.assertNotIn('analisis', pagina.context)

    def test_con_otra_importacion_en_marcha(self):
        i = self.sube(excel_con(LIBRO))
        with OtraImportacionLoTiene():
            pagina = self.abre(i.get_absolute_url())
        self.assertContains(pagina, segundo_plano.OCUPADA)
        self.assertNotIn('analisis', pagina.context)
        i.refresh_from_db()
        self.assertTrue(i.en_segundo_plano)
        self.assertEqual(self.tarea(i).datos['porque'], segundo_plano.OCUPADA)
        segundo_plano.atiende_pendientes()
        self.assertEqual(self.abre(i.get_absolute_url()).context['analisis'].nuevas, 2)

    def test_va_a_la_cola(self):
        pequeno = excel_con({'Sedes': SEDES[:2]})
        casos = (
            ({}, ''),
            ({'en_segundo_plano': True}, segundo_plano.YA),
            ({'modo': Importacion.Modo.SOBRESCRIBIR}, segundo_plano.SOBRESCRIBIR),
            ({'modo': Importacion.Modo.CAMBIOS}, ''),
            ({'modo': Importacion.Modo.CAMBIOS, 'es_global': True}, segundo_plano.FUSIONAR),
            ({'es_global': True}, ''),
        )
        for campos, porque in casos:
            with self.subTest(campos):
                self.assertEqual(segundo_plano.va_a_la_cola(Importacion(contenido=pequeno, **campos)), porque)
        self.assertEqual(segundo_plano.va_a_la_cola(Importacion(contenido=pequeno), al_momento=False),
                         segundo_plano.GRANDE)
        with mock.patch(AL_MOMENTO, 0):
            self.assertEqual(segundo_plano.va_a_la_cola(Importacion(contenido=pequeno)), segundo_plano.GRANDE)
        # lo que no se puede leer, al momento: su revisión lo explica
        self.assertEqual(segundo_plano.va_a_la_cola(Importacion(contenido=b'no es un excel')), '')


class ElPanel(EnLaPagina):
    def test_hx_refresh_al_acabar(self):
        with mock.patch(AL_MOMENTO, 2):
            i = self.sube(excel_con({'Sedes': SEDES[:4]}))
        url = reverse('importacion:progreso', args=[i.pk])
        r = self.abre(url)
        self.assertContains(r, 'id="progreso"')
        self.assertContains(r, 'hx-trigger="every 2s"')
        self.assertNotIn('HX-Refresh', r.headers)
        # en marcha: la fase, la hoja y por dónde va
        t = segundo_plano.siguiente()
        Tarea.objects.filter(pk=t.pk).update(fase='Revisando', hoja='Sedes', hechas=1, total=4)
        r = self.abre(url)
        self.assertContains(r, 'Revisando')
        self.assertContains(r, 'Revisando · hoja «Sedes»: 1 de 4 filas')
        self.assertContains(r, 'style="width: 25%"')
        self.assertNotContains(r, 'no responde')
        Tarea.objects.filter(pk=t.pk).update(latido=t.latido - timedelta(minutes=3))
        self.assertContains(self.abre(url), 'El proceso de tareas no responde desde hace 3 min.')
        Tarea.objects.filter(pk=t.pk).update(estado=Tarea.Estado.EN_COLA)
        segundo_plano.atiende_pendientes()
        r = self.abre(url)
        self.assertEqual((r['HX-Refresh'], r.content), ('true', b''))

    def test_parar_en_cola_y_volver_a_revisar(self):
        with mock.patch(AL_MOMENTO, 2):
            i = self.sube(excel_con({'Sedes': SEDES[:4]}))
        r = self.client.post(reverse('importacion:parar', args=[i.pk]), follow=True)
        t = self.tarea(i)
        self.assertEqual((t.estado, t.error), (Tarea.Estado.PARADA, segundo_plano.PARADA_ANTES))
        self.assertIsNotNone(t.terminada)
        self.assertContains(r, 'La revisión en segundo plano se ha parado')
        self.assertContains(r, segundo_plano.PARADA_ANTES)
        self.assertContains(r, reverse('importacion:revisar', args=[i.pk]))
        self.assertEqual(segundo_plano.atiende_pendientes(), 0)
        # Volver a revisar: otra en la cola, con el mismo porqué
        self.client.post(reverse('importacion:revisar', args=[i.pk]))
        otra = self.tarea(i)
        self.assertEqual((otra.estado, otra.datos['porque']), (Tarea.Estado.EN_COLA, segundo_plano.GRANDE))
        self.assertEqual(segundo_plano.atiende_pendientes(), 1)
        self.assertIn('analisis', self.abre(i.get_absolute_url()).context)

    def test_parar_en_marcha(self):
        with mock.patch(AL_MOMENTO, 2):
            i = self.sube(excel_con({'Sedes': SEDES[:4]}))
        t = segundo_plano.siguiente()
        self.client.post(reverse('importacion:parar', args=[i.pk]))
        t.refresh_from_db()
        self.assertEqual((t.estado, t.parar), (Tarea.Estado.EN_MARCHA, True))
        self.assertContains(self.abre(reverse('importacion:progreso', args=[i.pk])), 'Parándose')


class LoQueSeElige(EnLaPagina):
    def revisada(self, libro=None, **sube):
        i = self.sube(excel_con(libro or LIBRO), cambios=True, **sube)
        segundo_plano.atiende_pendientes()
        i.refresh_from_db()
        self.assertTrue(i.revision)
        return i

    def test_modo_e_ignorar_encolan_otra_revision(self):
        i = self.revisada({**LIBRO, 'Etiquetas': [['Nombre *', 'Color', 'Sabor'], ['Urgente', 'f44336', 'dulce']]})
        self.assertEqual(self.abre(i.get_absolute_url()).context['analisis'].bloqueadas[0].titulo, 'Etiquetas')
        importar = segundo_plano.encola(i, IMPORTAR, self.admin, huella='abc')
        self.client.post(reverse('importacion:ignorar', args=[i.pk]), {'hoja': 'Etiquetas', 'ignorar': ['Sabor']})
        i.refresh_from_db()
        importar.refresh_from_db()
        self.assertEqual((i.ignoradas, i.revision, i.revisada), ({'Etiquetas': ['Sabor']}, {}, None))
        self.assertEqual((importar.estado, importar.error), (Tarea.Estado.PARADA, segundo_plano.YA_NO_VALE))
        self.assertEqual(self.tarea(i).estado, Tarea.Estado.EN_COLA)
        segundo_plano.atiende_pendientes()
        self.assertEqual(self.abre(i.get_absolute_url()).context['analisis'].bloqueadas, [])
        # el modo, también
        self.elige(i, 'altas')
        self.assertEqual((i.modo, i.revision, self.tarea(i).estado), ('altas', {}, Tarea.Estado.EN_COLA))
        segundo_plano.atiende_pendientes()
        self.assertFalse(self.abre(i.get_absolute_url()).context['analisis'].cambia)

    def test_nada_se_escribe_mientras_se_importa(self):
        i = self.revisada()
        segundo_plano.encola(i, IMPORTAR, self.admin, huella='abc')
        segundo_plano.siguiente()               # en marcha: su fila está bloqueada en el proceso de tareas
        for url, datos in ((reverse('importacion:modo', args=[i.pk]), {'modo': 'altas'}),
                           (reverse('importacion:ignorar', args=[i.pk]), {'hoja': 'Sedes', 'ignorar': ['x']}),
                           (reverse('importacion:descartar', args=[i.pk]), {}),
                           (reverse('importacion:revisar', args=[i.pk]), {})):
            with self.subTest(url):
                self.assertContains(self.client.post(url, datos, follow=True), SE_IMPORTA)
        antes = (i.modo, i.ignoradas, i.estado, i.revision)
        i.refresh_from_db()
        self.assertEqual((i.modo, i.ignoradas, i.estado, i.revision), antes)
        self.assertEqual(i.tareas.filter(tipo=REVISAR, estado=Tarea.Estado.EN_COLA).count(), 0)

    def test_descartar_para_lo_de_la_cola(self):
        i = self.revisada()
        self.client.post(reverse('importacion:revisar', args=[i.pk]))
        t = segundo_plano.siguiente()           # revisándose
        self.client.post(reverse('importacion:descartar', args=[i.pk]))
        i.refresh_from_db()
        t.refresh_from_db()
        self.assertEqual((i.estado, i.revision, t.parar), (Importacion.Estado.DESCARTADA, {}, True))

    def test_las_descargas(self):
        i = self.revisada({'Sedes': SEDES, 'Etiquetas': [['Nombre *', 'Color'], ['Urgente', 'zz']]})
        # el Excel de errores, el guardado tal cual (sin volver a revisar)
        with mock.patch.object(proceso, 'analiza') as analiza:
            r = self.abre(reverse('importacion:errores', args=[i.pk]))
        analiza.assert_not_called()
        self.assertEqual(r.content, bytes(i.errores_excel))
        self.assertEqual(r['Content-Disposition'], 'attachment; filename="errores_prueba.xlsx"')
        self.assertIn('Errores', celdas(r.content)['Etiquetas'][0])
        # la revisión: hoja, fila, qué, resultado y el detalle de las que dicen algo
        url = reverse('importacion:revision_descargar', args=[i.pk])
        libro = load_workbook(io.BytesIO(self.abre(url + '?formato=xlsx').content))
        filas = [[c.value for c in f] for f in libro.worksheets[0].iter_rows()]
        self.assertEqual(filas[0], ['Hoja', 'Fila', 'Qué', 'Resultado', 'Detalle'])
        self.assertEqual(sorted((f[0], f[1], f[3]) for f in filas[1:]),
                         [('Etiquetas', 2, 'Error'), ('Sedes', 2, 'Cambia'), ('Sedes', 5, 'Error')])
        self.assertIn('Comentarios: (vacío) → La de siempre', next(f[4] for f in filas if f[:2] == ['Sedes', 2]))
        csv = self.abre(url + '?formato=csv').content.decode('utf-8-sig')
        self.assertIn('Etiquetas', csv)
        # sin revisión guardada, nada que descargar
        al_momento = self.sube(excel_con(LIBRO))
        self.abre(reverse('importacion:revision_descargar', args=[al_momento.pk]), 404)


class LosLimites(PruebaWeb):
    """lectura.al_momento y los textos de los límites."""

    def test_al_momento(self):
        cuatro = excel_con({'Sedes': SEDES[:4], 'Hoja1': [['algo']]})
        cabe, plantillas, otras = lectura.al_momento(cuatro)
        self.assertEqual((cabe, [p.clave for p in plantillas], otras), (True, ['sedes'], ['Hoja1']))
        with mock.patch(AL_MOMENTO, 2):
            self.assertFalse(lectura.al_momento(cuatro)[0])
        with mock.patch(AL_MOMENTO, 3):
            self.assertTrue(lectura.al_momento(cuatro)[0])
        # una hoja con muchas filas vacías: no se sigue leyendo
        with mock.patch.object(lectura, 'MAX_FILAS_LEIDAS', 3):
            cabe, plantillas, _ = lectura.al_momento(cuatro)
        self.assertEqual((cabe, [p.clave for p in plantillas]), (False, ['sedes']))
        # grande: sin contar sus filas, solo de qué son sus hojas
        with mock.patch.object(lectura, 'MAX_BYTES_AL_MOMENTO', 100), mock.patch.object(lectura, 'cuenta') as cuenta:
            cabe, plantillas, otras = lectura.al_momento(cuatro)
        cuenta.assert_not_called()
        self.assertEqual((cabe, [p.clave for p in plantillas], otras), (False, ['sedes'], ['Hoja1']))
        with mock.patch.object(lectura, 'MAX_DESCOMPRIMIDO', 100):
            self.assertFalse(lectura.al_momento(cuatro)[0])
        with mock.patch.multiple(lectura, MAX_DESCOMPRIMIDO=50, MAX_DESCOMPRIMIDO_GRANDE=100), \
                self.assertRaisesMessage(lectura.FicheroInvalido, 'demasiado grande por dentro'):
            lectura.al_momento(cuatro)
        # un CSV
        csv = 'Nombre *\na\nb\nc\n'.encode()
        self.assertEqual(lectura.al_momento(csv, 'sedes')[0], True)
        with mock.patch(AL_MOMENTO, 2):
            self.assertEqual(lectura.al_momento(csv, 'sedes')[0], False)
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'Es un Excel, no un CSV'):
            lectura.al_momento(cuatro, 'sedes')
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'No es un Excel .xlsx'):
            lectura.al_momento(b'no es un excel')

    def test_los_textos(self):
        self.assertEqual((lectura.en_mb(lectura.MAX_BYTES), lectura.en_mb(lectura.MAX_BYTES_AL_MOMENTO)), (20, 5))
        self.assertLessEqual(lectura.MAX_BYTES + 64 * 1024, 20 * 1024 * 1024)     # client_max_body_size 20m
        pagina = self.abre(reverse('importacion:inicio'))
        self.assertContains(pagina, 'Hasta 200 filas (y 5 MB) se revisan al momento')
        self.assertContains(pagina, f'Como mucho {lectura.MAX_FILAS:,} filas con datos'.replace(',', '.'))
        self.assertContains(pagina, '<code>INVENTARIO_MAX_FILAS_IMPORTACION</code> en el .env del servidor) y 20 MB')


# ------------------------------------------------------------------ importar en la cola desde la página
GRANDE = {'Sedes': SEDES[:4], 'Etiquetas': [['Nombre *', 'Color'], ['Urgente', 'f44336'], ['Revisar', '']]}


def sin_urls(resultado):
    """El resultado sin las direcciones de lo creado (sus pk cambian de una base a otra)."""
    return {**resultado, 'hojas': [{k: ([{c: v for c, v in f.items() if c != 'url'} for f in v] if isinstance(v, list)
                                        else v) for k, v in h.items()} for h in resultado['hojas']]}


class ImportarEnLaCola(EnLaPagina):
    def revisada(self, libro=GRANDE, cambios=True, **sube):
        """Subida (va a la cola) y revisada en ella: (la importación, la huella que enseña su página)."""
        i = self.sube(excel_con(libro), cambios=cambios, **sube)
        segundo_plano.atiende_pendientes()
        return i, self.abre(i.get_absolute_url()).context['huella']

    def importar(self, i, huella, **datos):
        r = self.client.post(reverse('importacion:importar', args=[i.pk]), {'huella': huella, **datos})
        self.assertRedirects(r, i.get_absolute_url())
        return r

    def historial(self, desde):
        """Los eventos del historial de las sedes y las etiquetas desde desde ({modelo: último pk}): qué, de qué y con
        qué contexto (sin la importación, que es otra)."""
        filas = []
        for modelo in (Sede, Etiqueta):
            for e in (modelo_eventos(modelo).objects.filter(pk__gt=desde[modelo]).select_related('pgh_context')
                      .order_by('pk')):
                metadatos = {k: v for k, v in e.pgh_context.metadata.items() if k != 'importacion'}
                filas.append((modelo.__name__, e.pgh_label, e.nombre, sorted(metadatos.items())))
        return filas

    def ultimos(self):
        return {m: modelo_eventos(m).objects.order_by('-pk').values_list('pk', flat=True).first() or 0
                for m in (Sede, Etiqueta)}

    def test_lo_mismo_que_al_momento(self):
        """Un Excel de varias hojas, grande, en «Fusionar»: el resultado y el historial, los mismos que daba la página
        al importarlo al momento (proceso.importa en la petición)."""
        with mock.patch(AL_MOMENTO, 2):
            i, huella = self.revisada()
        self.assertEqual(self.tarea(i).datos['porque'], segundo_plano.FUSIONAR)
        url = reverse('importacion:importar', args=[i.pk])
        antes = self.ultimos()
        with transaction.atomic():          # lo que hacía la página, y se deshace
            otra = Importacion.objects.create(fichero=i.fichero, contenido=bytes(i.contenido), modo=i.modo,
                                              usuario=self.admin, es_global=True)
            with pghistory.context(user=self.admin.pk, url=url):
                al_momento = proceso.importa(otra, self.admin, huella)
            historial = self.historial(antes)
            transaction.set_rollback(True)
        self.importar(i, huella)
        t = self.tarea(i)
        self.assertEqual((t.tipo, t.estado, t.datos['huella']), (IMPORTAR, Tarea.Estado.EN_COLA, huella))
        pagina = self.abre(i.get_absolute_url())
        self.assertContains(pagina, 'En cola para importar')
        self.assertFalse(Sede.objects.filter(nombre='Sede norte').exists())
        self.assertEqual(segundo_plano.atiende_pendientes(), 1)
        i.refresh_from_db()
        self.assertEqual((i.estado, self.tarea(i).estado), (Importacion.Estado.HECHA, Tarea.Estado.HECHA))
        self.assertEqual(sin_urls(i.resultado), sin_urls(al_momento))
        self.assertEqual(self.historial(antes), historial)
        self.assertTrue(historial)
        self.assertEqual((bytes(i.contenido), i.revision), (b'', {}))
        pagina = self.abre(i.get_absolute_url())
        self.assertContains(pagina, 'Importado: 4 altas y 1 cambio.')
        self.assertContains(pagina, 'con el motivo «Importación (prueba.xlsx)»')
        self.assertContains(pagina, 'Descargar el resultado')

    def test_sobrescribir_con_un_error_no_borra_nada(self):
        i, huella = self.revisada({**LIBRO, 'Ubicaciones': [['Sede *', 'Nombre *'], ['Sede que no está', 'Sala']]})
        i = self.elige(i, 'sobrescribir')
        segundo_plano.atiende_pendientes()
        sedes = list(Sede.objects.values_list('nombre', flat=True))
        huella = self.abre(i.get_absolute_url()).context['huella']
        self.importar(i, huella, confirmacion=CONFIRMACION)
        segundo_plano.atiende_pendientes()
        t, pagina = self.tarea(i), self.abre(i.get_absolute_url())
        self.assertEqual((t.tipo, t.estado), (IMPORTAR, Tarea.Estado.FALLIDA))
        self.assertIn('Todo o nada: 1 fila con errores', t.error)
        self.assertContains(pagina, 'La importación en segundo plano ha fallado')
        self.assertEqual(list(Sede.objects.values_list('nombre', flat=True)), sedes)
        self.assertTrue(Maquina.objects.filter(pk=self.d.pc.pk).exists())
        self.assertEqual(self.hechas(), [])

    def test_sin_copia(self):
        """La web mira si se puede hacer la copia (copia.falta) y el trabajo lo vuelve a mirar: si al hacerla falla,
        «fallida» con el texto de siempre, y nada borrado."""
        i, _ = self.revisada(LIBRO, cambios=False)
        i = self.elige(i, 'sobrescribir')
        segundo_plano.atiende_pendientes()
        huella = self.abre(i.get_absolute_url()).context['huella']
        with mock.patch('importacion.copia.haz', side_effect=copia.SinCopia('gpg no ha podido cifrar la copia')):
            self.importar(i, huella, confirmacion=CONFIRMACION)
            segundo_plano.atiende_pendientes()
        t = self.tarea(i)
        texto = proceso.por_que_no(copia.SinCopia('gpg no ha podido cifrar la copia'))
        self.assertEqual((t.estado, t.error), (Tarea.Estado.FALLIDA, texto))
        self.assertContains(self.abre(i.get_absolute_url()), texto)
        self.assertTrue(Maquina.objects.filter(pk=self.d.pc.pk).exists())
        self.assertFalse(Sede.objects.filter(nombre='Sede norte').exists())
        # sin lo de la copia en este servidor, ni se encola
        with self.settings(INVENTARIO_COPIAS_CARPETA=''):
            r = self.client.post(reverse('importacion:importar', args=[i.pk]),
                                 {'huella': huella, 'confirmacion': CONFIRMACION}, follow=True)
        self.assertContains(r, 'No se ha podido hacer la copia cifrada de antes de sobrescribir (falta '
                               'INVENTARIO_COPIAS_CARPETA en el .env')
        self.assertEqual(self.tarea(i).pk, t.pk)

    def test_quien_no_es_administrador_no_encola_un_sobrescribir(self):
        diario = self.usuario_con_grupo('Uso diario')
        self.client.force_login(diario)
        i, _ = self.revisada(LIBRO, cambios=False)
        Importacion.objects.filter(pk=i.pk).update(modo=Importacion.Modo.SOBRESCRIBIR)
        with self.assertLogs('django.request', 'WARNING'):
            r = self.client.post(reverse('importacion:importar', args=[i.pk]),
                                 {'huella': 'x', 'confirmacion': CONFIRMACION})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(i.tareas.filter(tipo=IMPORTAR).exists())
        # y si lo pidió cuando lo era, el trabajo no lo hace
        segundo_plano.encola(i, IMPORTAR, diario, huella='x')
        segundo_plano.atiende_pendientes()
        self.assertIn('solo lo puede hacer un administrador', self.tarea(i).error)
        self.assertFalse(Sede.objects.filter(nombre='Sede norte').exists())

    def test_parar_a_media_importacion(self):
        i, huella = self.revisada()
        self.importar(i, huella)
        fila = avance.Avance.fila

        def gancho(av, hoja=''):            # en la fila 2 de las que se guardan, se pide parar
            if av.texto == 'Guardando' and av.hechas == 1:
                av.parar(segundo_plano.PARADA_POR_QUIEN_LA_PIDIO)
            fila(av, hoja)
        with mock.patch.object(avance.Avance, 'fila', gancho):
            segundo_plano.atiende_pendientes()
        t = self.tarea(i)
        self.assertEqual((t.estado, t.error), (Tarea.Estado.PARADA, segundo_plano.PARADA_POR_QUIEN_LA_PIDIO))
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.COMPROBADA)
        self.assertFalse(Sede.objects.filter(nombre__in=['Sede norte', 'Sede sur']).exists())
        self.assertFalse(Etiqueta.objects.filter(nombre='Urgente').exists())
        pagina = self.abre(i.get_absolute_url())
        self.assertContains(pagina, 'La importación en segundo plano se ha parado')
        self.assertNotContains(pagina, 'id="volver-a-importar"')
        self.assertIn('analisis', pagina.context)           # se puede importar otra vez con su botón

    def test_ocupada_al_importar(self):
        csv = 'Nombre *\nSede norte\n'.encode()
        i = self.sube(csv, 'sedes.csv', plantilla='sedes')
        huella = self.abre(i.get_absolute_url()).context['huella']
        self.assertFalse(i.en_segundo_plano)
        with OtraImportacionLoTiene():
            r = self.client.post(reverse('importacion:importar', args=[i.pk]), {'huella': huella}, follow=True)
            self.assertContains(r, vistas.OCUPADA_AL_IMPORTAR)
            self.assertContains(r, 'En cola para importar')
        t = self.tarea(i)
        self.assertEqual((t.tipo, t.estado, t.datos['huella']), (IMPORTAR, Tarea.Estado.EN_COLA, huella))
        segundo_plano.atiende_pendientes()
        i.refresh_from_db()
        self.assertEqual((i.estado, i.en_segundo_plano), (Importacion.Estado.HECHA, True))
        self.assertTrue(Sede.objects.filter(nombre='Sede norte').exists())

    def test_cambiada(self):
        i, huella = self.revisada()
        Sede.objects.filter(nombre='Sede central').update(comentarios='Otra cosa')
        self.importar(i, huella)
        self.assertEqual(segundo_plano.atiende_pendientes(), 2)     # la importación y la revisión de nuevo
        importar = i.tareas.get(tipo=IMPORTAR)
        self.assertEqual((importar.estado, importar.error), (Tarea.Estado.FALLIDA, segundo_plano.CAMBIADA))
        self.assertEqual(self.tarea(i).datos['porque'], segundo_plano.CAMBIADA)
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.COMPROBADA)
        self.assertNotEqual(self.abre(i.get_absolute_url()).context['huella'], huella)
        # mientras se revisa otra vez, lo dice el panel, y no se importa
        self.client.post(reverse('importacion:revisar', args=[i.pk]))
        pagina = self.abre(reverse('importacion:progreso', args=[i.pk]))
        self.assertContains(pagina, 'En cola')
        r = self.client.post(reverse('importacion:importar', args=[i.pk]), {'huella': huella}, follow=True)
        self.assertContains(r, vistas.SE_REVISA)
        self.assertFalse(i.tareas.filter(tipo=IMPORTAR, estado=Tarea.Estado.EN_COLA).exists())

    def test_volver_a_importar(self):
        i, huella = self.revisada()
        self.importar(i, huella)
        segundo_plano.siguiente()                   # en marcha, y el proceso se cae
        segundo_plano.recupera('Se ha parado el proceso de tareas a mitad.')
        self.assertEqual(self.tarea(i).estado, Tarea.Estado.INTERRUMPIDA)
        pagina = self.abre(i.get_absolute_url())
        self.assertContains(pagina, 'La importación en segundo plano se ha interrumpido')
        self.assertContains(pagina, 'Volver a importar')
        self.assertContains(pagina, f'<input type="hidden" name="huella" value="{huella}">', html=True)
        self.importar(i, huella)
        self.assertEqual(segundo_plano.atiende_pendientes(), 1)
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.HECHA)
        # al sobrescribir, con la confirmación otra vez
        j, _ = self.revisada(LIBRO, cambios=False)
        j = self.elige(j, 'sobrescribir')
        segundo_plano.atiende_pendientes()
        segundo_plano.encola(j, IMPORTAR, self.admin, huella='x')
        segundo_plano.siguiente()
        segundo_plano.recupera('Se ha parado el proceso de tareas a mitad.')
        self.assertContains(self.abre(j.get_absolute_url()), 'id="confirmacion-otra-vez"')

    def test_el_resultado_limitado_y_su_descarga(self):
        sedes = [['Nombre *', 'Código'], *([f'Sede {n}', ''] for n in range(4)), ['', 'X']]
        with mock.patch(AL_MOMENTO, 2):         # grande: una hoja, que se importa sin su fila con error
            i, huella = self.revisada({'Sedes': sedes}, cambios=False)
        self.assertTrue(i.en_segundo_plano)
        self.importar(i, huella)
        segundo_plano.atiende_pendientes()
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.HECHA, self.tarea(i).error)
        with mock.patch.object(vistas, 'FILAS_DEL_RESULTADO', 1):
            pagina = self.abre(i.get_absolute_url())
        self.assertContains(pagina, 'Y 3 altas más.')
        self.assertContains(pagina, 'Lo que no sale aquí está en la descarga del resultado.')
        self.assertContains(pagina, 'registro de cambios</a> con el motivo «Importación (prueba.xlsx)»')
        hojas = pagina.context['hojas_resultado']
        self.assertEqual([(len(h['creadas']), h['mas_creadas'], len(h['errores'])) for h in hojas], [(1, 3, 1)])
        url = reverse('importacion:resultado_descargar', args=[i.pk])
        libro = load_workbook(io.BytesIO(self.abre(url + '?formato=xlsx').content))
        filas = [[c.value for c in f] for f in libro.worksheets[0].iter_rows()]
        self.assertEqual(filas[0], ['Hoja', 'Fila', 'Qué', 'Resultado', 'Detalle'])
        self.assertEqual(sorted((f[0], f[3]) for f in filas[1:]),
                         sorted([('Sedes', 'Alta')] * 4 + [('Sedes', 'Error')]))
        self.assertIn('Sede 0', [f[2] for f in filas])
        self.assertIn('Sedes;', self.abre(url + '?formato=csv').content.decode('utf-8-sig'))
        # solo de las importadas
        otra = self.sube(excel_con(LIBRO))
        self.abre(reverse('importacion:resultado_descargar', args=[otra.pk]), 404)

    def test_dos_clics_y_lo_que_no_espera(self):
        """Con la importación en marcha en la cola (su fila bloqueada), Importar otra vez no pide otra; modo, ignorar
        y descartar no escriben (test_nada_se_escribe_mientras_se_importa)."""
        i, huella = self.revisada()
        self.importar(i, huella)
        self.importar(i, huella)
        self.assertEqual(i.tareas.filter(tipo=IMPORTAR).count(), 1)
        segundo_plano.siguiente()
        self.importar(i, huella)
        self.assertEqual(i.tareas.filter(tipo=IMPORTAR).count(), 1)
        self.assertContains(self.abre(i.get_absolute_url()), 'Importando')


class LaListaSinElResultado(ConsultasFijas):
    """La lista de importaciones, las recientes de Importar y la exportación, con resultados de miles de filas: no
    cargan el resultado (ni nada de lo que pesa), y sus consultas no crecen. En el Estado, lo de la cola."""

    def crea(self, desde, cuantas):
        for n in range(desde, desde + cuantas):
            creadas = [{'fila': f, 'texto': f'Sede {f}', 'url': '/'} for f in range(2, 3002)]
            i = Importacion.objects.create(
                fichero=f'grande{n}.xlsx', usuario=self.admin, entidad='sedes', estado=Importacion.Estado.HECHA,
                en_segundo_plano=True, resultado={'creadas': 3000, 'cambiadas': 0, 'errores': 0, 'existentes': 5,
                                                  'hojas': [{'hoja': 'Sedes', 'creadas': creadas, 'cambiadas': [],
                                                             'completadas': [], 'errores': [], 'existentes': 5}]})
            Tarea.objects.create(importacion=i, tipo=Tarea.Tipo.REVISAR, estado=Tarea.Estado.HECHA)

    def test_no_cargan_el_resultado(self):
        urls = [reverse('importacion:lista'), reverse('importacion:inicio'), reverse('importacion:exportar'),
                reverse('importacion:exportar') + '?formato=csv']
        with mock.patch.object(Importacion, 'refresh_from_db', side_effect=AssertionError('carga un campo diferido')):
            self.no_crecen(urls, self.crea)
            with CaptureQueriesContext(connection) as consultas:
                self.abre(reverse('importacion:lista'))
        entero = re.compile(r'"importacion_importacion"\."resultado"(?:, (?!\'\$)| FROM)')     # no solo sus claves
        self.assertEqual([c['sql'] for c in consultas if entero.search(c['sql'])], [])

    def test_el_estado_de_la_cola(self):
        self.crea(0, 1)
        i = Importacion.objects.create(fichero='en_marcha.xlsx', usuario=self.admin, en_segundo_plano=True)
        Tarea.objects.create(importacion=i, tipo=Tarea.Tipo.IMPORTAR, estado=Tarea.Estado.EN_MARCHA, hechas=12,
                             total=100)
        Tarea.objects.create(importacion=i, tipo=Tarea.Tipo.REVISAR, estado=Tarea.Estado.HECHA)
        j = Importacion.objects.create(fichero='en_cola.xlsx', usuario=self.admin, en_segundo_plano=True)
        Tarea.objects.create(importacion=j, tipo=Tarea.Tipo.REVISAR, estado=Tarea.Estado.EN_COLA)
        k = Importacion.objects.create(fichero='revisando.xlsx', usuario=self.admin, en_segundo_plano=True)
        Tarea.objects.create(importacion=k, tipo=Tarea.Tipo.REVISAR, estado=Tarea.Estado.EN_MARCHA, hechas=9,
                             total=20)
        lista = self.abre(reverse('importacion:lista'))
        for texto in ('Importando 12 %', 'En cola', 'Revisando 45 %', '3000 altas · 5 ya estaban'):
            self.assertContains(lista, texto)
        self.assertContains(self.abre(reverse('importacion:inicio')), 'Importando 12 %')
        from .lista import COLUMNAS
        libro = load_workbook(io.BytesIO(self.abre(reverse('importacion:exportar') + '?formato=xlsx').content))
        filas = {f[1]: dict(zip(COLUMNAS, f)) for f in list(libro['Importaciones'].iter_rows(values_only=True))[1:]}
        self.assertEqual((filas['grande0.xlsx']['Hojas'], filas['grande0.xlsx']['Altas'],
                          filas['grande0.xlsx']['En segundo plano'], filas['grande0.xlsx']['Ya estaban']),
                         ('Sedes', 3000, 'Sí', 5))
        self.assertEqual(filas['en_marcha.xlsx']['Estado'], 'Sin importar · Importando 12 %')
        self.assertEqual(filas['en_marcha.xlsx']['Altas'], None)


# sin DEBUG (como en el pipeline), la web manda a https lo que llega por http
@override_settings(SECURE_SSL_REDIRECT=False)
class ElExcelEnteroPorLaPagina(ConCopias, TestCase):
    """El ensayo de Fusionar y Sobrescribir por la página con el Excel entero, con los datos de ejemplo de esta
    aplicación (más de FILAS_AL_MOMENTO filas): subido por un administrador, va a la cola; revisado como «Fusionar», no
    crea ni cambia nada; «Sobrescribir», con la confirmación, deja lo mismo, campo a campo, y su copia cifrada se abre
    con la clave de prueba."""

    def test_fusionar_y_sobrescribir(self):
        from .tests_global import diferencias, esperado, volcado
        from .tests_sobrescribir import abre
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        admin = get_user_model().objects.create_superuser('admin.cola', '', None)
        self.client.force_login(admin)
        with tempfile.TemporaryDirectory() as carpeta:
            fichero = Path(carpeta) / 'inventario.xlsx'
            call_command('exporta_global', str(fichero), stdout=io.StringIO())
            contenido = fichero.read_bytes()
        antes = esperado()
        self.assertGreater(lectura.cuenta(contenido, grande=True)[0], lectura.FILAS_AL_MOMENTO)
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('inventario.xlsx', contenido, content_type=TIPO_XLSX), 'cambios': 'on'})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000] if r.status_code != 302 else '')
        i = Importacion.objects.order_by('-pk').first()
        self.assertEqual((i.en_segundo_plano, i.tareas.get().datos['porque']), (True, segundo_plano.FUSIONAR))
        self.assertEqual(segundo_plano.atiende_pendientes(), 1)
        fusionar = self.client.get(i.get_absolute_url()).context['analisis']
        self.assertEqual((fusionar.errores, fusionar.nuevas, fusionar.cambian, fusionar.completan), (0, 0, 0, 0),
                         [(h.titulo, f.numero, f.estado, f.errores, [str(c) for c in f.cambios])
                          for h in fusionar.hojas for f in h.filas if f.estado not in ('existe',)][:10])
        # Sobrescribir, con la confirmación
        self.client.post(reverse('importacion:modo', args=[i.pk]), {'modo': 'sobrescribir'})
        self.assertEqual(segundo_plano.atiende_pendientes(), 1)
        pagina = self.client.get(i.get_absolute_url())
        self.assertEqual(pagina.context['analisis'].errores, 0)
        self.client.post(reverse('importacion:importar', args=[i.pk]),
                         {'huella': pagina.context['huella'], 'confirmacion': CONFIRMACION})
        self.assertEqual(segundo_plano.atiende_pendientes(), 1)
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.HECHA, i.tareas.order_by('-pk').first().error)
        self.assertEqual(diferencias(antes, volcado()), [])
        [hecha] = self.hechas()
        self.assertTrue(abre(hecha).startswith(b'PGDMP'))
        self.assertContains(self.client.get(i.get_absolute_url()), f'La copia cifrada de antes: {hecha}.')
