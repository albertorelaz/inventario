"""
Pruebas de la importación en segundo plano sobre la cola: lo que se pide (segundo_plano.encola: en orden y sin
repetir), la revisión guardada (guardada.py: dice lo mismo que la de al momento, fila a fila, con la misma huella y en
la misma página), el trabajo de revisar e importar (segundo_plano.ejecuta: lo que comprueba antes, el máximo de filas,
otra importación en marcha, un choque con otro proceso, el historial), lo que queda de un proceso que se ha caído
(recupera), los textos que comparten la página y el trabajo (proceso.por_que_no, proceso.que_se_importa), el almacén
de una petición fuera de la web (nucleo.peticion.almacen) y, del proceso que atiende la cola (manage.py atiende_tareas),
lo que se prueba sin su hilo: --una con la cola vacía o con otro proceso en marcha, las copias cifradas a medias que
borra al arrancar, la limpieza diaria a las 00:00 UTC y la limpieza de las tareas terminadas (las pruebas con el hilo
y la base de verdad están en tests_tareas_proceso.py). Con datos inventados.
"""
import io
import os
import re
import signal
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone as tz
from pathlib import Path
from unittest import mock

import psycopg
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.core.management import CommandError, call_command
from django.db import OperationalError, connection, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from nucleo import registros
from nucleo.historial import eventos
from nucleo.models import CampoPersonalizado
from nucleo.peticion import almacen, una_vez
from nucleo.pruebas import PruebaWeb
from ubicaciones.models import Sede, Ubicacion

from . import avance, copia, excel, guardada, lectura, proceso, segundo_plano
from .limpiezas import LIMPIEZAS, importaciones_sin_importar, tareas_terminadas
from .management.commands import atiende_tareas
from .management.commands.atiende_tareas import Trabajador
from .models import Importacion, Tarea
from .segundo_plano import atiende_pendientes, ejecuta, encola, recupera, siguiente, termina
from .tests import excel_con
from .tests_avance import CSV_SEDES, ETIQUETAS, SEDES, UBICACIONES, Apunta, OtraImportacionLoTiene, importacion
from .tests_rendimiento import UNA_VEZ
from .tests_sobrescribir import ConCopias

REVISAR, IMPORTAR = Tarea.Tipo.REVISAR, Tarea.Tipo.IMPORTAR
ESTADOS = ('nueva', 'existe', 'cambia', 'completa', 'error')


def otra_instalacion(tabla):
    """Un ID de otra instalación: no vale aquí, y la fila sale con un aviso (se busca por su clave)."""
    return f'{tabla}-1@{uuid.uuid4()}'


def lo_que_dice(a):
    """Lo que pinta la página de una revisión (al momento, o la guardada), con los nombres que usa la plantilla: de
    cada hoja, las filas que dicen algo."""
    def fila(f):
        e = f.existente
        return (f.numero, str(f.texto), f.estado, f.color, f.estado_texto, [str(x) for x in f.errores],
                [str(x) for x in f.avisos], None if e is None else (str(e), e.get_absolute_url()), str(f.por),
                bool(f.completa_a), [(str(c.titulo), str(c.antes), str(c.despues), str(c)) for c in f.cambios])

    def hoja(h):
        return {'titulo': h.titulo, 'plantilla': h.plantilla.clave,
                'totales': [h.nuevas, h.existentes, h.cambian, h.completan, h.errores],
                'filas_con_errores': list(h.filas_con_errores), 'cabeceras': list(h.hoja.cabeceras),
                'faltan': list(h.hoja.faltan), 'sobran': list(h.hoja.sobran),
                'alias': [tuple(x) for x in h.hoja.alias], 'no_se_leen': list(h.hoja.no_se_leen),
                'fijos': [tuple(x) for x in h.fijos], 'bloquean': list(h.bloquean), 'ignoradas': list(h.ignoradas),
                'filas': [fila(f) for f in h.filas if guardada.dice_algo(f)]}
    return {'modo': a.modo, 'cambia': a.cambia, 'todo_o_nada': a.todo_o_nada, 'marca_vrf': a.marca_vrf,
            'vrf_sin_permiso': a.vrf_sin_permiso, 'otras': list(a.otras),
            'totales': [a.nuevas, a.existentes, a.cambian, a.completan, a.errores],
            'por_estado': [a.total(e) for e in ESTADOS], 'que_se_importa': a.que_se_importa, 'huella': a.huella(),
            'bloqueadas': [h.titulo for h in a.bloqueadas], 'hojas': [hoja(h) for h in a.hojas]}


def celdas(contenido):
    """{hoja: [[valores de cada fila]]} de un Excel."""
    libro = load_workbook(io.BytesIO(contenido))
    return {ws.title: [[c.value for c in fila] for fila in ws.iter_rows()] for ws in libro.worksheets}


def choque():
    """Lo que lanza Django cuando PostgreSQL ve un interbloqueo con otro proceso (el escáner, por ejemplo)."""
    try:
        raise psycopg.errors.DeadlockDetected('deadlock detected')
    except psycopg.errors.DeadlockDetected as e:
        raise OperationalError('deadlock detected') from e


class TareaLoTiene(OtraImportacionLoTiene):
    """El candado TRABAJADOR tomado en otra conexión: hay un proceso atendiendo la cola."""

    def __enter__(self):
        b = connection.settings_dict
        self.conexion = psycopg.connect(dbname=b['NAME'], host=b['HOST'], port=b['PORT'], user=b['USER'],
                                        password=b['PASSWORD'], autocommit=True)
        self.conexion.execute('SELECT pg_advisory_lock(%s)', [segundo_plano.TRABAJADOR])
        return self


class Textos(SimpleTestCase):
    """Los textos que comparten la página y el trabajo de la cola."""

    def test_por_que_no(self):
        casos = ((None, 'Este fichero ya se importó o se descartó.'),
                 (copia.SinCopia('falta pg_dump'), 'No se ha podido hacer la copia cifrada de antes de sobrescribir '
                                                   '(falta pg_dump): no se ha borrado ni importado nada.'),
                 (proceso.Cambiada(), 'El inventario ha cambiado desde que revisaste este fichero y ya no sale lo '
                                      'mismo: revísalo otra vez antes de importar. No se ha importado nada.'),
                 (lectura.FicheroInvalido('No es un Excel.'), 'No es un Excel. No se ha importado nada.'),
                 (proceso.NoImportada([('Sedes', 3, 'Falta el nombre.')]),
                  'Todo o nada: 1 fila con errores; la 3 de la hoja «Sedes»: Falta el nombre. No se ha importado '
                  'nada.'),
                 (PermissionDenied('Solo un administrador.'), 'Solo un administrador. No se ha importado nada.'),
                 (PermissionDenied(), 'No tienes permiso para importarlo. No se ha importado nada.'))
        for error, texto in casos:
            with self.subTest(error=error):
                self.assertEqual(proceso.por_que_no(error), texto)

    def test_que_se_importa(self):
        for cuantas, texto in (((3, 2, 1), '3 filas nuevas, 2 cambios y 1 que completa lo nuevo'),
                               ((1, 0, 0), '1 fila nueva'), ((0, 1, 2), '1 cambio y 2 que completan lo nuevo'),
                               ((0, 0, 0), '')):
            with self.subTest(cuantas=cuantas):
                self.assertEqual(proceso.que_se_importa(*cuantas), texto)

    def test_un_choque(self):
        try:
            choque()
        except OperationalError as e:
            self.assertTrue(proceso.choca(e))
        self.assertTrue(proceso.choca(psycopg.errors.LockNotAvailable('canceling statement due to lock timeout')))
        self.assertFalse(proceso.choca(OperationalError('server closed the connection unexpectedly')))
        self.assertFalse(proceso.choca(ValueError('x')))


class ElAlmacen(PruebaWeb):
    """nucleo.peticion.almacen(): lo de una petición, fuera de la web."""

    def test_una_vez_dentro(self):
        calcula = mock.Mock(return_value=1)
        una_vez('prueba', calcula)
        una_vez('prueba', calcula)
        self.assertEqual(calcula.call_count, 2)         # sin almacén, cada vez
        with almacen():
            una_vez('prueba', calcula)
            una_vez('prueba', calcula)
            self.assertEqual(calcula.call_count, 3)
            with almacen():                             # uno nuevo dentro; al salir, vuelve el de fuera
                una_vez('prueba', calcula)
            una_vez('prueba', calcula)
            self.assertEqual(calcula.call_count, 4)
        una_vez('prueba', calcula)
        self.assertEqual(calcula.call_count, 5)

    def test_en_el_trabajo_los_catalogos_una_vez(self):
        # como tests_rendimiento.Revisar, pero en la cola: los campos personalizados se leen una vez, no en cada fila
        CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Centro de coste')
        self.abre(reverse('importacion:inicio'))        # la primera página crea los Ajustes

        def consultas(filas):
            texto = 'Nombre *;Centro de coste\r\n' + ''.join(f'Sede nueva {filas}-{n};CC-{n}\r\n' for n in range(filas))
            i = importacion(texto.encode('utf-8-sig'), 'sedes', usuario=self.admin)
            encola(i, REVISAR, self.admin)
            with CaptureQueriesContext(connection) as capturadas:
                self.assertEqual(atiende_pendientes(), 1)
            i.refresh_from_db()
            self.assertEqual((i.revision['nuevas'], i.revision['errores']), (filas, 0))
            return sum(1 for q in capturadas.captured_queries
                       if any(f'"{t}"' in q['sql'] for t in UNA_VEZ) and ' AS "a" FROM ' not in q['sql'])
        self.assertEqual(consultas(4), consultas(12))


class LaCola(PruebaWeb):
    """encola y siguiente: en orden de llegada, una sola esperando por tipo, y lo que deja de valer."""

    def nueva(self, **datos):
        return importacion(CSV_SEDES.encode(), 'sedes', usuario=self.admin, **datos)

    def test_en_orden_y_una_por_tipo(self):
        a, b, c = self.nueva(), self.nueva(), self.nueva()
        otro = get_user_model().objects.create_superuser('otra.admin', '', None)
        primera = encola(a, REVISAR, self.admin)
        self.assertTrue(a.en_segundo_plano)
        segunda = encola(b, REVISAR, self.admin)
        # la misma revisión otra vez: es la que ya esperaba, ahora de quien la pide (en su mismo puesto)
        self.assertEqual(encola(a, REVISAR, otro), primera)
        importar = encola(c, IMPORTAR, self.admin, huella='abc')
        self.assertEqual(encola(c, IMPORTAR, otro, huella='otra'), importar)
        self.assertEqual(Tarea.objects.count(), 3)
        self.assertEqual(set(Importacion.objects.filter(pk__in=[a.pk, b.pk, c.pk])
                             .values_list('en_segundo_plano', flat=True)), {True})
        vistas = []
        while (t := siguiente()) is not None:
            vistas.append(t)
            self.assertEqual((t.estado, t.intentos), (Tarea.Estado.EN_MARCHA, 1))
            self.assertIsNotNone(t.empezada)
            self.assertEqual(t.latido, t.empezada)
        self.assertEqual(vistas, [primera, segunda, importar])
        self.assertEqual((vistas[0].pedida_por, vistas[2].datos), (otro, {'huella': 'abc'}))
        self.assertEqual(set(Tarea.objects.values_list('estado', flat=True)), {Tarea.Estado.EN_MARCHA})
        # la que está en marcha es la que hay: no se pide otra
        self.assertEqual(encola(c, IMPORTAR, self.admin, huella='abc'), importar)

    def test_una_revision_nueva_para_la_importacion_en_cola(self):
        i = self.nueva()
        importar = encola(i, IMPORTAR, self.admin, huella='abc')
        revisar = encola(i, REVISAR, self.admin)
        importar.refresh_from_db()
        self.assertEqual((importar.estado, importar.error), (Tarea.Estado.PARADA, segundo_plano.YA_NO_VALE))
        self.assertIsNotNone(importar.terminada)
        self.assertEqual(revisar.estado, Tarea.Estado.EN_COLA)
        # con la revisión ya en marcha (se revisa con lo de antes), la nueva va detrás
        self.assertEqual(siguiente(), revisar)
        detras = encola(i, REVISAR, self.admin)
        self.assertNotEqual(detras, revisar)
        self.assertEqual(list(i.tareas.filter(estado__in=Tarea.ACTIVAS).values_list('pk', flat=True)),
                         [revisar.pk, detras.pk])

    def test_las_descartadas_no_se_atienden(self):
        i = self.nueva()
        t = encola(i, REVISAR, self.admin)
        i.descarta()
        self.assertEqual(atiende_pendientes(), 0)
        t.refresh_from_db()
        self.assertEqual(t.estado, Tarea.Estado.PARADA)
        # y si alguna se quedara en la cola, el trabajo no la hace
        otra = self.nueva()
        t = encola(otra, REVISAR, self.admin)
        Importacion.objects.filter(pk=otra.pk).update(estado=Importacion.Estado.DESCARTADA, contenido=b'')
        self.assertEqual(atiende_pendientes(), 1)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.error), (Tarea.Estado.FALLIDA, 'Este fichero ya se importó o se descartó.'))
        otra.refresh_from_db()
        self.assertEqual(otra.revision, {})

    def test_parada_antes_de_empezar(self):
        t = encola(self.nueva(), REVISAR, self.admin)
        Tarea.objects.filter(pk=t.pk).update(parar=True)
        self.assertEqual(atiende_pendientes(), 1)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.error), (Tarea.Estado.PARADA, segundo_plano.PARADA_POR_QUIEN_LA_PIDIO))

    def test_trabajador_en_marcha(self):
        self.assertFalse(segundo_plano.trabajador_en_marcha())
        with TareaLoTiene():
            self.assertTrue(segundo_plano.trabajador_en_marcha())
        with OtraImportacionLoTiene():      # otro candado (BLOQUEO): no es el del proceso de tareas
            self.assertFalse(segundo_plano.trabajador_en_marcha())


class LaRevisionGuardada(ConCopias, PruebaWeb):
    """La revisión guardada, pintada con guardada.Revision, dice lo mismo fila a fila que la revisión al momento (con
    la misma huella y el mismo texto de cada cambio), y la página sale igual."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Inaugurada', tipo='fecha')
        CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Presupuesto', tipo='numero')
        cls.norte = Sede.objects.create(nombre='Sede norte', codigo='N',
                                        campos_extra={'inaugurada': '2025-03-15', 'presupuesto': '1000'})

    def en_la_cola(self, i):
        """La revisa en la cola (con la cuenta del administrador) y devuelve la revisión guardada."""
        t = encola(i, REVISAR, self.admin)
        self.assertEqual(atiende_pendientes(), 1)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.error), (Tarea.Estado.HECHA, ''))
        i.refresh_from_db()
        self.assertIsNotNone(i.revisada)
        return guardada.Revision(i.revision)

    def al_momento(self, i):
        return proceso.analiza(bytes(i.contenido), self.admin, i.plantilla, i.modo, i.ignoradas, i.fijos)

    def pagina(self, i, revision=None):
        """La página de la importación: revisada al momento o, con revision, la guardada (sin la línea de cuándo se
        revisó en segundo plano, lo único que añade)."""
        if revision is None:        # como si no fuera por la cola
            Importacion.objects.filter(pk=i.pk).update(en_segundo_plano=False)
            try:
                r = self.abre(i.get_absolute_url())
            finally:
                Importacion.objects.filter(pk=i.pk).update(en_segundo_plano=True)
            self.assertNotIn('revisada', r.context)
        else:
            r = self.abre(i.get_absolute_url())
            self.assertEqual(r.context['huella'], revision.huella())
        html = re.sub(r'<div class="[^"]*" id="revisada">.*?</div>', '', r.content.decode(), flags=re.S)
        return re.sub(r'\s+', ' ', re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"|"X-CSRFToken": "[^"]*"', '', html))

    def iguales(self, i):
        """La guardada y la de al momento dicen lo mismo (y el Excel de errores es el mismo). Devuelve las dos."""
        ahora, guardada_ = self.al_momento(i), self.en_la_cola(i)
        self.assertEqual(lo_que_dice(guardada_), lo_que_dice(ahora))
        self.assertTrue(ahora.errores)
        self.assertEqual(celdas(bytes(i.errores_excel)), celdas(excel.errores(ahora)))
        self.assertEqual((i.entidad, i.es_global), (Importacion.entidad_de(h.plantilla.clave for h in ahora.hojas),
                                                    ahora.todo_o_nada))
        return ahora, guardada_

    def test_un_csv_en_altas_y_cambios(self):
        # todas sus filas dicen algo: cambia (también fechas e importes), un error en la fila, un aviso, un error del
        # dato de una que ya está
        csv = ('ID;Nombre *;Código;Estado;Inaugurada;Presupuesto\n'
               ';Sede norte;NORTE;;16/04/2026;1250,50\n'
               ';Sede sur;S;Rota;;\n'
               f'{otra_instalacion("sede")};Sede este;E;;;\n'
               ';Sede oeste;O;;31/02/2026;\n'
               ';Sede central;;;;mucho\n')
        i = importacion(csv.encode(), 'sedes', Importacion.Modo.CAMBIOS, usuario=self.admin)
        ahora, revision = self.iguales(i)
        h = revision.hojas[0]
        self.assertEqual([f.estado for f in h.filas], ['cambia', 'error', 'nueva', 'error', 'error'])
        self.assertEqual([str(c) for c in h.filas[0].cambios],
                         ['Código: N → NORTE', 'Inaugurada: 15/03/2025 → 16/04/2026', 'Presupuesto: 1000 → 1250.5'])
        self.assertEqual((h.filas[0].existente.get_absolute_url(), str(h.filas[0].existente)),
                         (self.norte.get_absolute_url(), 'Sede norte'))
        self.assertTrue(h.filas[2].avisos)
        self.assertEqual((h.no_se_ensenan, h.sin_nada_que_decir), (0, 0))
        self.assertEqual(revision.huella(), ahora.huella())
        # la misma página: la misma plantilla la pinta igual
        self.assertEqual(self.pagina(i, revision), self.pagina(i))

    def test_un_excel_de_varias_hojas(self):
        i = importacion(excel_con({
            'Sedes': [['ID', 'Nombre *', 'Código'], ['', 'Sede norte', 'NORTE'],
                      [otra_instalacion('sede'), 'Sede este', 'E']],
            'Ubicaciones': [['ID', 'Sede *', 'Nombre *'], [otra_instalacion('ubicacion'), 'Sede este', 'Sala 1'],
                            ['', 'Nadie', 'Sala 2']]}), modo=Importacion.Modo.CAMBIOS, usuario=self.admin)
        ahora, revision = self.iguales(i)
        self.assertTrue(revision.todo_o_nada)
        self.assertEqual([[f.estado for f in h.filas] for h in revision.hojas], [['cambia', 'nueva'],
                                                                                 ['nueva', 'error']])
        self.assertEqual(self.pagina(i, revision), self.pagina(i))
        # en la página, hasta FILAS_EN_LA_PAGINA por hoja; las demás, contadas (y en la descarga)
        with mock.patch.object(guardada, 'FILAS_EN_LA_PAGINA', 1):
            corta = guardada.Revision(i.revision)
        self.assertEqual([(len(h.filas), h.no_se_ensenan, len(h.guardadas)) for h in corta.hojas],
                         [(1, 1, 2), (1, 1, 2)])
        self.assertEqual(corta.errores, 1)

    def test_sobrescribir(self):
        i = importacion(excel_con({'Sedes': SEDES, 'Ubicaciones': [*UBICACIONES, ['Nadie', 'Sala 3']],
                                   'Etiquetas': ETIQUETAS}), modo=Importacion.Modo.SOBRESCRIBIR, usuario=self.admin,
                        es_global=True)
        with mock.patch.object(guardada, 'FILAS_EN_LA_PAGINA', 1):     # de una hoja grande, solo lo que dice algo
            ahora, revision = self.iguales(i)
        self.assertEqual((revision.borradas, revision.total_borradas, revision.sin_hoja),
                         (ahora.borradas, ahora.total_borradas, ahora.sin_hoja))
        self.assertTrue(revision.total_borradas)
        # se borra todo y todo es nuevo: solo dice algo la que tiene un error, las demás se cuentan
        self.assertEqual([(len(h.filas), h.sin_nada_que_decir) for h in revision.hojas], [(0, 2), (0, 2), (1, 2)])
        self.assertContains(self.client.get(i.get_absolute_url()), f'Se borrarán {ahora.total_borradas} filas')
        with mock.patch.object(proceso, 'analiza', return_value=revision):
            self.assertContains(self.client.get(i.get_absolute_url()), f'Se borrarán {ahora.total_borradas} filas')
        # y no se ha borrado nada
        self.assertTrue(Sede.objects.filter(pk=self.norte.pk).exists())
        self.assertEqual(self.hechas(), [])

    def test_lo_que_no_dice_nada_se_cuenta(self):
        i = importacion(CSV_SEDES.encode() + b'Sede central;\n;sin nombre\n', 'sedes', usuario=self.admin)
        with mock.patch.object(guardada, 'FILAS_EN_LA_PAGINA', 1):     # de una hoja grande, solo lo que dice algo
            revision = self.en_la_cola(i)
        [h] = revision.hojas
        self.assertEqual((h.nuevas, h.existentes, h.errores), (2, 2, 1))       # la sede norte ya está
        self.assertEqual(([f.numero for f in h.filas], h.sin_nada_que_decir, h.no_se_ensenan), ([6], 4, 0))
        self.assertEqual(lo_que_dice(revision), lo_que_dice(self.al_momento(i)))
        # una hoja que cabe en la página, entera (como al momento)
        [h] = self.en_la_cola(i).hojas
        self.assertEqual(([f.numero for f in h.filas], h.sin_nada_que_decir), ([2, 3, 4, 5, 6], 0))

    def test_un_fichero_que_no_se_puede_importar(self):
        i = importacion(b'no es un excel', usuario=self.admin)
        self.en_la_cola(i)
        self.assertEqual((i.revision, bytes(i.errores_excel)),
                         ({'error': 'No es un Excel .xlsx. Si es un .xls antiguo, ábrelo en Excel y guárdalo como '
                                    '.xlsx.'}, b''))


class ElTrabajo(ConCopias, PruebaWeb):
    """segundo_plano.ejecuta: importar como la página, lo que comprueba antes, el máximo de filas, otra importación en
    marcha y un choque con otro proceso."""

    def setUp(self):
        super().setUp()
        self.sedes = sorted(Sede.objects.values_list('nombre', flat=True))

    def nada_hecho(self, i):
        """Ni importada ni revisada, y el inventario como estaba."""
        i.refresh_from_db()
        self.assertEqual((i.estado, i.revision, i.revisada), (Importacion.Estado.COMPROBADA, {}, None))
        self.assertTrue(bytes(i.contenido))
        self.assertEqual(sorted(Sede.objects.values_list('nombre', flat=True)), self.sedes)
        self.assertFalse(Ubicacion.objects.filter(nombre__startswith='Sala').exists())

    def cuenta(self, nombre, *permisos, **campos):
        usuario = get_user_model().objects.create_user(nombre, '', None, **campos)
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=permisos))
        return usuario

    def huella(self, i, usuario=None):
        return proceso.analiza(bytes(i.contenido), usuario or self.admin, i.plantilla, i.modo, i.ignoradas,
                               i.fijos).huella()

    def una(self, avance_=None):
        """Hace la siguiente tarea de la cola y devuelve (tarea, estado, texto) sin apuntarlo en ella."""
        t = siguiente()
        return (t, *ejecuta(t, avance_ or avance.Avance()))

    def lo_importado(self, i):
        """Lo que queda de importarla: la importación y el historial de las sedes que ha creado."""
        i.refresh_from_db()
        resultado = {**i.resultado, 'hojas': [{**h, 'creadas': [{k: v for k, v in c.items() if k != 'url'}
                                                                for c in h['creadas']]}
                                              for h in i.resultado['hojas']]}
        nuevas = Sede.objects.exclude(nombre__in=self.sedes).order_by('nombre')
        historial = [(s.nombre, [(e['quien'], e['motivo'], e['pagina'], e['importacion']) for e in eventos(s)])
                     for s in nuevas]
        return (i.estado, bytes(i.contenido), i.entidad, i.es_global, resultado), historial

    def test_importar_como_la_web(self):
        en_la_web = importacion(CSV_SEDES.encode(), 'sedes', usuario=self.admin)
        en_la_cola = importacion(CSV_SEDES.encode(), 'sedes', usuario=self.admin)
        huella = self.huella(en_la_web)
        with transaction.atomic():
            r = self.client.post(reverse('importacion:importar', args=[en_la_web.pk]), {'huella': huella})
            self.assertEqual(r.status_code, 302)
            web, historial_web = self.lo_importado(en_la_web)
            transaction.set_rollback(True)          # lo mismo otra vez, ahora en la cola
        self.assertEqual(web[0], Importacion.Estado.HECHA)
        t = encola(en_la_cola, IMPORTAR, self.admin, huella=huella)
        self.assertEqual(atiende_pendientes(), 1)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.error), (Tarea.Estado.HECHA, ''))
        cola, historial_cola = self.lo_importado(en_la_cola)
        self.assertEqual(cola, web)
        # el historial: la cuenta que la pidió, la página de importar y el motivo de siempre
        para = {en_la_web.pk: en_la_cola.pk, reverse('importacion:importar', args=[en_la_web.pk]):
                reverse('importacion:importar', args=[en_la_cola.pk])}
        self.assertEqual(historial_cola, [(s, [tuple(para.get(x, x) for x in e) for e in es])
                                          for s, es in historial_web])
        self.assertEqual(historial_cola[0][1], [('Admin', 'Importación (prueba.csv)',
                                                 reverse('importacion:importar', args=[en_la_cola.pk]),
                                                 en_la_cola.pk)])
        self.assertEqual(len(historial_cola), 3)

    def test_con_el_inventario_cambiado(self):
        i = importacion('Nombre;Código\nSede central;SC\nSede nueva;SN\n'.encode(), 'sedes', Importacion.Modo.CAMBIOS,
                        usuario=self.admin)
        encola(i, IMPORTAR, self.admin, huella=self.huella(i))
        Sede.objects.filter(nombre='Sede central').update(codigo='OTRO')
        t, estado, texto = self.una()
        self.assertEqual((estado, texto), (Tarea.Estado.FALLIDA, segundo_plano.CAMBIADA))
        [revisar] = i.tareas.filter(estado=Tarea.Estado.EN_COLA)
        self.assertEqual((revisar.tipo, revisar.pedida_por, revisar.datos['porque']),
                         (REVISAR, self.admin, segundo_plano.CAMBIADA))
        self.nada_hecho(i)
        self.assertEqual(Sede.objects.get(nombre='Sede central').codigo, 'OTRO')

    def test_una_global_con_un_error_no_guarda_nada(self):
        i = importacion(excel_con({'Sedes': SEDES, 'Ubicaciones': [*UBICACIONES, ['Nadie', 'Sala 3']]}),
                        modo=Importacion.Modo.CAMBIOS, usuario=self.admin, es_global=True)
        t = encola(i, IMPORTAR, self.admin, huella=self.huella(i))
        self.assertEqual(atiende_pendientes(), 1)
        t.refresh_from_db()
        self.assertEqual(t.estado, Tarea.Estado.FALLIDA)
        self.assertTrue(t.error.startswith('Todo o nada: 1 fila con errores; la 4 de la hoja «Ubicaciones»'), t.error)
        self.assertTrue(t.error.endswith('No se ha importado nada.'))
        self.nada_hecho(i)

    def test_las_cuentas_que_no_pueden(self):
        libro = excel_con({'Sedes': SEDES, 'Ubicaciones': UBICACIONES})
        borrada = self.cuenta('borrada', 'add_sede')
        casos = (
            (borrada, Importacion.Modo.ALTAS, 'La cuenta que la pidió ya no existe: no se ha hecho nada.'),
            (self.cuenta('desactivada', 'add_sede', is_active=False), Importacion.Modo.ALTAS,
             'La cuenta que la pidió está desactivada: no se ha hecho nada.'),
            (self.cuenta('sin.permiso'), Importacion.Modo.ALTAS,
             'La cuenta que la pidió ya no puede importar (hace falta poder dar de alta alguna tabla del inventario): '
             'no se ha hecho nada.'),
            (self.cuenta('sin.admin', 'add_sede', 'add_ubicacion', 'change_sede', 'change_ubicacion'),
             Importacion.Modo.SOBRESCRIBIR, 'Sobrescribir el inventario solo lo puede hacer un administrador, y la '
                                            'cuenta que lo pidió ya no lo es: no se ha hecho nada.'),
        )
        for usuario, modo, texto in casos:
            for tipo in (REVISAR, IMPORTAR):
                with self.subTest(usuario=usuario.username, tipo=tipo):
                    i = importacion(libro, modo=modo, usuario=usuario, es_global=True)
                    t = encola(i, tipo, usuario, huella='')
                    if usuario is borrada:
                        Tarea.objects.filter(pk=t.pk).update(pedida_por=None)     # como al borrarla (SET_NULL)
                    with mock.patch.object(proceso, 'analiza') as analiza, \
                            mock.patch.object(lectura, 'cuenta') as cuenta:
                        self.assertEqual(atiende_pendientes(), 1)
                    analiza.assert_not_called()
                    cuenta.assert_not_called()
                    t.refresh_from_db()
                    self.assertEqual((t.estado, t.error), (Tarea.Estado.FALLIDA, texto))
                    self.nada_hecho(i)
        borrada.delete()
        self.assertTrue(Tarea.objects.filter(pedida_por=None).exists())
        # la de otra cuenta, solo si la pide un administrador
        i = importacion(libro, usuario=self.admin)
        t = encola(i, REVISAR, self.cuenta('otra', 'add_sede'))
        atiende_pendientes()
        t.refresh_from_db()
        self.assertEqual((t.estado, t.error), (Tarea.Estado.FALLIDA, 'La cuenta que la pidió ya no puede ver esta '
                                                                     'importación (la subió otra cuenta): no se ha '
                                                                     'hecho nada.'))

    def test_con_permiso_y_sin_ser_administrador(self):
        # con sus permisos: revisa (y lo que no puede hacer es un error de su fila) e importa
        usuario = self.cuenta('uso.diario', 'add_sede')
        i = importacion('Nombre;Código\nSede nueva;SN\nSede central;SC\n'.encode(), 'sedes',
                        Importacion.Modo.CAMBIOS, usuario=usuario)
        encola(i, REVISAR, usuario)
        atiende_pendientes()
        i.refresh_from_db()
        revision = guardada.Revision(i.revision)
        self.assertEqual((revision.nuevas, revision.errores), (1, 1))       # cambiar sedes no puede
        encola(i, IMPORTAR, usuario, huella=revision.huella())
        atiende_pendientes()
        i.refresh_from_db()
        self.assertEqual((i.estado, i.resultado['creadas'], i.resultado['errores']), (Importacion.Estado.HECHA, 1, 1))

    def test_mas_filas_que_el_maximo(self):
        libro = excel_con({'Sedes': [['Nombre *'], *[[f'Sede {n}'] for n in range(5)]], 'Etiquetas': ETIQUETAS})
        i = importacion(libro, usuario=self.admin, es_global=True)
        encola(i, REVISAR, self.admin)
        apunta = Apunta()
        with mock.patch.object(lectura, 'MAX_FILAS', 2), mock.patch.object(lectura, 'lee', wraps=lectura.lee) as lee:
            texto = lectura.maximo_superado(2, mas=True)
            self.assertEqual(self.una(apunta)[1:], (Tarea.Estado.HECHA, ''))
            lee.assert_not_called()             # ni se ha leído
            # y se ha dejado de contar al pasarlo
            self.assertEqual(apunta.fases, [[segundo_plano.CONTANDO, 0, 3, ['Sedes']]])
            i.refresh_from_db()
            self.assertEqual(i.revision, {'error': texto})
            self.assertTrue(texto.startswith('Tiene más de 2 filas con datos y como mucho se pueden importar 2 '))
            encola(i, IMPORTAR, self.admin, huella='abc')
            self.assertEqual(self.una()[1:], (Tarea.Estado.FALLIDA, f'{texto} No se ha importado nada.'))
            lee.assert_not_called()
        self.assertEqual(sorted(Sede.objects.values_list('nombre', flat=True)), self.sedes)

    def test_otra_importacion_en_marcha(self):
        libro = excel_con({'Sedes': SEDES, 'Ubicaciones': UBICACIONES})

        class AlEsperar(Apunta):
            """Hace algo (haz) la vez n que empieza la fase de esperar a otra importación."""

            def __init__(self, n, haz):
                super().__init__()
                self.n, self.haz = n, haz

            def fase(self, texto, total=0):
                super().fase(texto, total)
                if texto == segundo_plano.ESPERANDO and sum(f[0] == texto for f in self.fases) == self.n:
                    self.haz(self)

        def para(a):
            a.parar(segundo_plano.PARADA_POR_QUIEN_LA_PIDIO)

        with mock.patch.object(segundo_plano, 'ESPERA', 0.01):
            for tipo in (REVISAR, IMPORTAR):
                with self.subTest(tipo=tipo):
                    i = importacion(libro, modo=Importacion.Modo.CAMBIOS, usuario=self.admin, es_global=True)
                    encola(i, tipo, self.admin, huella=self.huella(i))
                    # espera, con su fase, hasta que la paran
                    espera = AlEsperar(3, para)
                    with OtraImportacionLoTiene():
                        self.assertEqual(self.una(espera)[1:], (Tarea.Estado.PARADA,
                                                                segundo_plano.PARADA_POR_QUIEN_LA_PIDIO))
                    self.assertEqual([f[0] for f in espera.fases].count(segundo_plano.ESPERANDO), 3)
                    self.nada_hecho(i)
        # parada desde otro hilo mientras espera (como la página): no espera a que pase el rato
        i = importacion(libro, modo=Importacion.Modo.CAMBIOS, usuario=self.admin, es_global=True)
        encola(i, REVISAR, self.admin)
        un = avance.Avance()
        with OtraImportacionLoTiene(), mock.patch.object(segundo_plano, 'ESPERA', 60):
            threading.Timer(0.3, un.parar, [segundo_plano.PARADA_POR_QUIEN_LA_PIDIO]).start()
            antes = time.monotonic()
            self.assertEqual(self.una(un)[1], Tarea.Estado.PARADA)
            self.assertLess(time.monotonic() - antes, 30)
        self.assertEqual(un.texto, segundo_plano.ESPERANDO)
        # cuando acaba la otra, sigue: revisa e importa
        encola(i, REVISAR, self.admin)
        with mock.patch.object(segundo_plano, 'ESPERA', 0.01):
            with OtraImportacionLoTiene() as otra:
                revisa = AlEsperar(1, lambda a: otra.suelta())
                self.assertEqual(self.una(revisa)[1:], (Tarea.Estado.HECHA, ''))
            self.assertIn(segundo_plano.ESPERANDO, [f[0] for f in revisa.fases])
            i.refresh_from_db()
            encola(i, IMPORTAR, self.admin, huella=guardada.Revision(i.revision).huella())
            with OtraImportacionLoTiene() as otra:
                importa = AlEsperar(1, lambda a: otra.suelta())
                self.assertEqual(self.una(importa)[1:], (Tarea.Estado.HECHA, ''))
        self.assertTrue(Ubicacion.objects.filter(nombre='Sala 2').exists())

    def test_un_choque_con_otro_proceso(self):
        i = importacion(CSV_SEDES.encode(), 'sedes', usuario=self.admin)
        original = proceso.Analisis._revisa
        veces = []

        def choca_la_primera(analisis, *args, **kwargs):
            veces.append(1)
            if len(veces) == 1:
                choque()
            return original(analisis, *args, **kwargs)
        t = encola(i, REVISAR, self.admin)
        with mock.patch.object(proceso.Analisis, '_revisa', choca_la_primera), \
                self.assertLogs('importacion.segundo_plano', 'WARNING'):
            t, estado, texto = self.una()
            self.assertEqual((estado, texto), (Tarea.Estado.INTERRUMPIDA, segundo_plano.CHOQUE))
            # la revisión vuelve a la cola (es su primer intento) y a la siguiente sale bien
            self.assertEqual(termina(t, estado, texto), Tarea.Estado.EN_COLA)
            t.refresh_from_db()
            self.assertEqual((t.estado, t.error, t.intentos, t.terminada), (Tarea.Estado.EN_COLA, segundo_plano.CHOQUE,
                                                                            1, None))
            self.assertEqual(atiende_pendientes(), 1)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.intentos), (Tarea.Estado.HECHA, 2))
        i.refresh_from_db()
        self.assertEqual(i.revision['nuevas'], 3)
        # si choca siempre, a la segunda queda interrumpida
        siempre = importacion(CSV_SEDES.encode(), 'sedes', usuario=self.admin)
        t = encola(siempre, REVISAR, self.admin)
        with mock.patch.object(proceso.Analisis, '_revisa', side_effect=lambda *a, **k: choque()), \
                self.assertLogs('importacion.segundo_plano', 'WARNING'):
            self.assertEqual(atiende_pendientes(), 2)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.error, t.intentos), (Tarea.Estado.INTERRUMPIDA, segundo_plano.CHOQUE, 2))
        self.nada_hecho(siempre)
        # al importar: interrumpida (se vuelve a lanzar desde su página) y nada guardado
        t = encola(i, IMPORTAR, self.admin, huella=guardada.Revision(i.revision).huella())
        with mock.patch.object(proceso, '_crea', side_effect=lambda *a, **k: choque()), \
                self.assertLogs('importacion.segundo_plano', 'WARNING'):
            self.assertEqual(atiende_pendientes(), 1)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.error), (Tarea.Estado.INTERRUMPIDA, segundo_plano.CHOQUE))
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.COMPROBADA)
        self.assertEqual(sorted(Sede.objects.values_list('nombre', flat=True)), self.sedes)

    def test_un_fallo_inesperado(self):
        i = importacion(CSV_SEDES.encode(), 'sedes', usuario=self.admin)
        t = encola(i, IMPORTAR, self.admin, huella='abc')
        with mock.patch.object(proceso, 'importa', side_effect=RuntimeError('algo raro')), \
                self.assertLogs('importacion.segundo_plano', 'ERROR') as registro:
            self.assertEqual(atiende_pendientes(), 1)
        self.assertIn('algo raro', '\n'.join(registro.output))
        t.refresh_from_db()
        self.assertEqual((t.estado, t.error), (Tarea.Estado.FALLIDA, segundo_plano.INESPERADO))
        self.assertIsNotNone(t.terminada)

    def test_parada_por_el_proceso(self):
        # la corta el proceso que la atiende al pararse (una actualización): una revisión vuelve a la cola sin contar
        # como intento; una importación queda interrumpida
        for tipo, queda, intentos in ((REVISAR, Tarea.Estado.EN_COLA, 0), (IMPORTAR, Tarea.Estado.INTERRUMPIDA, 1)):
            with self.subTest(tipo=tipo):
                i = importacion(CSV_SEDES.encode(), 'sedes', usuario=self.admin)
                encola(i, tipo, self.admin, huella=self.huella(i))
                un = avance.Avance()
                un.parar('Se ha parado el proceso de tareas.', interrumpida=True)
                t, estado, texto = self.una(un)
                self.assertEqual((estado, texto), (Tarea.Estado.INTERRUMPIDA, 'Se ha parado el proceso de tareas.'))
                self.assertEqual(termina(t, estado, texto, un), queda)
                t.refresh_from_db()
                self.assertEqual((t.estado, t.intentos), (queda, intentos))
                self.nada_hecho(i)
                Tarea.objects.filter(estado=Tarea.Estado.EN_COLA).update(estado=Tarea.Estado.PARADA)


class Recupera(TestCase):
    """recupera(): lo que se queda «en marcha» de un proceso que ya no está."""

    def test_una_de_cada(self):
        i = importacion(CSV_SEDES.encode(), 'sedes', en_segundo_plano=True)

        def tarea(tipo, intentos, estado=Tarea.Estado.EN_MARCHA):
            return Tarea.objects.create(importacion=i, tipo=tipo, estado=estado, intentos=intentos)
        importar, primera, segunda = tarea(IMPORTAR, 1), tarea(REVISAR, 1), tarea(REVISAR, 2)
        viva, en_cola = tarea(REVISAR, 1), tarea(REVISAR, 0, Tarea.Estado.EN_COLA)
        hecha = tarea(IMPORTAR, 1, Tarea.Estado.HECHA)
        motivo = 'El proceso de tareas se paró a mitad: no se ha guardado nada.'
        self.assertEqual(recupera(motivo, salvo=[viva]), 3)
        estados = {t.pk: (t.estado, t.error) for t in Tarea.objects.all()}
        self.assertEqual(estados[importar.pk], (Tarea.Estado.INTERRUMPIDA, motivo))
        self.assertEqual(estados[primera.pk], (Tarea.Estado.EN_COLA, motivo))
        self.assertEqual(estados[segunda.pk], (Tarea.Estado.FALLIDA, f'{segundo_plano.CORTADA_DOS_VECES} {motivo}'))
        self.assertEqual([estados[t.pk][0] for t in (viva, en_cola, hecha)],
                         [Tarea.Estado.EN_MARCHA, Tarea.Estado.EN_COLA, Tarea.Estado.HECHA])
        importar.refresh_from_db()
        self.assertIsNotNone(importar.terminada)
        # salvo, también por su pk; sin ella, la que seguía en marcha
        self.assertEqual(recupera(motivo, salvo=[viva.pk]), 0)
        self.assertEqual(recupera(motivo), 1)
        viva.refresh_from_db()
        self.assertEqual(viva.estado, Tarea.Estado.EN_COLA)


# ------------------------------------------------------------------ el proceso que atiende la cola, sin su hilo
class LaOrden(TestCase):
    """manage.py atiende_tareas --una con la cola vacía: toma el candado, recupera lo que se quedó a mitad y lo suelta
    al salir; con otro proceso en marcha, no espera: la cola la atiende ese."""

    def test_con_la_cola_vacia(self):
        i = importacion(CSV_SEDES.encode(), 'sedes', en_segundo_plano=True)
        # lo que dejó «en marcha» un proceso que ya no está
        importar = Tarea.objects.create(importacion=i, tipo=IMPORTAR, estado=Tarea.Estado.EN_MARCHA, intentos=1)
        antes = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
        salida = io.StringIO()
        call_command('atiende_tareas', una=True, stdout=salida)
        self.assertEqual(salida.getvalue(), '1 tarea se había quedado a mitad: las revisiones vuelven a la cola y las '
                                            'importaciones quedan «interrumpidas».\nCola vacía: 0 tareas atendidas.\n')
        importar.refresh_from_db()
        self.assertEqual((importar.estado, importar.error),
                         (Tarea.Estado.INTERRUMPIDA, atiende_tareas.SE_PARO_A_MITAD))
        self.assertFalse(segundo_plano.trabajador_en_marcha())         # ha soltado el candado
        self.assertEqual({s: signal.getsignal(s) for s in antes}, antes)  # y las señales, como estaban

    def test_con_otro_proceso_en_marcha(self):
        salida = io.StringIO()
        with TareaLoTiene(), self.assertRaisesMessage(CommandError, atiende_tareas.OTRO_UNA):
            call_command('atiende_tareas', una=True, stdout=salida)
        self.assertEqual(salida.getvalue(), '')
        with self.assertRaisesMessage(CommandError, '--cada: tienen que ser más de 0 segundos.'):
            call_command('atiende_tareas', una=True, cada=0, stdout=salida)

    def test_textos(self):
        for segundos, texto in ((0.3, 'menos de 1 s'), (12, '12 s'), (60, '1 min'), (185, '3 min 5 s'),
                                (7800, '2 h 10 min'), (7200, '2 h')):
            with self.subTest(segundos=segundos):
                self.assertEqual(atiende_tareas.duracion(segundos), texto)


class CopiasAMedias(SimpleTestCase):
    """Al tomar el candado, borra las copias cifradas a medias (.parcial) de más de un día: las deja copia.haz si el
    proceso muere a media copia. Las de menos pueden ser de un importa_global --sobrescribir en marcha."""

    def test_las_de_mas_de_un_dia(self):
        with tempfile.TemporaryDirectory() as carpeta, override_settings(INVENTARIO_COPIAS_CARPETA=carpeta):
            hace = time.time()

            def fichero(nombre, horas):
                ruta = Path(carpeta) / nombre
                ruta.write_bytes(b'cifrado')
                os.utime(ruta, (hace - horas * 3600, hace - horas * 3600))
                return ruta
            vieja = fichero('inventario_antes_de_sobrescribir_20261101_101010.dump.gpg.parcial', 25)
            reciente = fichero('inventario_antes_de_sobrescribir_20261124_101010.dump.gpg.parcial', 2)
            entera = fichero('inventario_antes_de_sobrescribir_20261101_090909.dump.gpg', 25)
            otra = fichero('otra_cosa.dump.gpg.parcial', 25)
            enlace = Path(carpeta) / 'inventario_enlace.dump.gpg.parcial'
            enlace.symlink_to(entera)
            os.utime(enlace, (hace - 90000, hace - 90000), follow_symlinks=False)
            salida = []
            self.assertEqual(Trabajador(salida.append).borra_copias_a_medias(), 1)
            self.assertEqual(sorted(p.name for p in Path(carpeta).iterdir()),
                             sorted(p.name for p in (reciente, entera, otra, enlace)))
            self.assertFalse(vieja.exists())
            self.assertEqual(salida, [f'Borrada la copia cifrada a medias {vieja.name} (de hace más de un día).'])
        # sin la carpeta en el .env (o si ya no está), nada
        with override_settings(INVENTARIO_COPIAS_CARPETA=''):
            self.assertEqual(Trabajador().borra_copias_a_medias(), 0)
        with override_settings(INVENTARIO_COPIAS_CARPETA='/no/existe/la/carpeta'):
            self.assertEqual(Trabajador().borra_copias_a_medias(), 0)


class LaLimpiezaDiaria(SimpleTestCase):
    """El proceso de tareas lanza manage.py limpieza_diaria cada día a las 00:00 UTC, sin esperar a que acabe, y no
    lanza otra mientras sigue en marcha la del día anterior."""

    def test_a_las_00_utc(self):
        hora = [datetime(2026, 11, 24, 23, 59, 58, tzinfo=tz.utc).timestamp()]
        salida = []
        t = Trabajador(salida.append, reloj=lambda: hora[0])
        self.assertEqual(t.proxima_limpieza, datetime(2026, 11, 25, tzinfo=tz.utc).timestamp())
        with mock.patch.object(atiende_tareas.subprocess, 'Popen') as popen:
            popen.return_value.poll.return_value = None         # sigue en marcha
            t.mira_la_limpieza()
            popen.assert_not_called()
            hora[0] += 3                                        # las 00:00:01
            t.mira_la_limpieza()
            t.mira_la_limpieza()
            popen.assert_called_once_with([sys.executable, str(Path(atiende_tareas.settings.BASE_DIR) / 'manage.py'),
                                           'limpieza_diaria'])
            self.assertEqual(t.proxima_limpieza, datetime(2026, 11, 26, tzinfo=tz.utc).timestamp())
            hora[0] += 86400                                    # al día siguiente sigue en marcha: no se lanza otra
            t.mira_la_limpieza()
            self.assertEqual(popen.call_count, 1)
            self.assertEqual(t.proxima_limpieza, datetime(2026, 11, 27, tzinfo=tz.utc).timestamp())
            popen.return_value.poll.return_value = 1            # ha acabado (con un fallo)
            t.mira_la_limpieza()
            hora[0] += 86400
            popen.return_value.poll.return_value = None
            t.mira_la_limpieza()
            self.assertEqual(popen.call_count, 2)
        self.assertEqual(salida, ['Lanzo la limpieza diaria.',
                                  'La limpieza diaria del día anterior sigue en marcha: hoy no se lanza otra.',
                                  'La limpieza diaria ha fallado (código 1): lo que dice está más arriba.',
                                  'Lanzo la limpieza diaria.'])

    def test_si_no_se_puede_lanzar(self):
        salida = []
        t = Trabajador(salida.append, reloj=lambda: 0)
        t.proxima_limpieza = 0
        with mock.patch.object(atiende_tareas.subprocess, 'Popen', side_effect=OSError('sin memoria')):
            t.mira_la_limpieza()
        self.assertEqual(salida, ['Lanzo la limpieza diaria.', 'No se puede lanzar la limpieza diaria: sin memoria'])
        self.assertIsNone(t.limpiando)


class TareasTerminadas(TestCase):
    """La limpieza diaria borra las tareas terminadas hace más de 30 días; la importación conserva su resultado."""

    def test_las_de_hace_31_dias(self):
        ahora = timezone.now()
        i = importacion(b'', 'sedes', estado=Importacion.Estado.HECHA, resultado={'creadas': 3})

        def tarea(estado, dias, terminada=True):
            hace = ahora - timedelta(days=dias)
            return Tarea.objects.create(importacion=i, tipo=IMPORTAR, estado=estado, pedida=hace,
                                        terminada=hace if terminada else None)
        vieja, sin_fecha = tarea(Tarea.Estado.HECHA, 31), tarea(Tarea.Estado.PARADA, 40, terminada=False)
        reciente = tarea(Tarea.Estado.FALLIDA, 29)
        activas = [tarea(Tarea.Estado.EN_COLA, 40, terminada=False), tarea(Tarea.Estado.EN_MARCHA, 40, terminada=False)]
        self.assertEqual(tareas_terminadas(ahora), (2, {'importacion.Tarea': 2}))
        self.assertEqual(sorted(Tarea.objects.values_list('pk', flat=True)), sorted(t.pk for t in [reciente, *activas]))
        self.assertFalse(Tarea.objects.filter(pk__in=[vieja.pk, sin_fecha.pk]).exists())
        i.refresh_from_db()
        self.assertEqual((i.estado, i.resultado), (Importacion.Estado.HECHA, {'creadas': 3}))
        # con el momento que se le pasa: dentro de dos días, la de hace 29 ya tiene 31
        self.assertEqual(tareas_terminadas(ahora + timedelta(days=2))[0], 1)
        self.assertIn(f'{Tarea.DIAS_TERMINADAS} días', tareas_terminadas.__doc__)

    def test_la_encuentra_la_limpieza_diaria(self):
        self.assertEqual(LIMPIEZAS, [importaciones_sin_importar, tareas_terminadas])
        de_importacion = [r for r in registros.limpiezas() if r.app == 'Importación desde CSV o Excel']
        self.assertEqual([r.funcion for r in de_importacion], LIMPIEZAS)
        self.assertEqual(de_importacion[1].titulo, 'Tareas de importación terminadas hace más de 30 días (se borran; '
                                                   'la importación conserva su resultado)')
        salida = io.StringIO()
        call_command('limpieza_diaria', stdout=salida, no_color=True)
        self.assertIn('Tareas de importación terminadas hace más de 30 días (se borran; la importación conserva su '
                      'resultado): 0 filas\n', salida.getvalue())
