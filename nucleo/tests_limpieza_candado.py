"""
Pruebas del candado de la limpieza diaria (nucleo/management/commands/limpieza_diaria.py): la lanzan
cada día a las 00:00 UTC el contenedor tareas y el del descubrimiento, y nunca corren dos a la vez.

- Con el candado tomado desde otra conexión (otra limpieza en marcha), sale sin error (código 0), lo dice y no limpia.
- Sin él, lo tiene mientras limpia (otra conexión no lo puede tomar) y al acabar lo suelta: no queda en pg_locks.
- Con una limpieza que falla, sale con error (código 1) y también lo suelta; con un fallo inesperado, igual.

La otra conexión es como la de otro proceso: psycopg directo, con los datos de la base de las pruebas.
"""
import importlib
import importlib.util
import io
from unittest import mock

import psycopg
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase

from nucleo.management.commands import limpieza_diaria
from nucleo.management.commands.limpieza_diaria import LIMPIEZA, YA_EN_MARCHA
from nucleo.registros import Limpiada, Registrada


def otra_conexion():
    """Una conexión a la misma base que las pruebas, aparte de la de Django (como la de otro proceso)."""
    datos = connection.settings_dict
    return psycopg.connect(dbname=datos['NAME'], user=datos['USER'], password=datos['PASSWORD'],
                           host=datos['HOST'] or None, port=datos['PORT'] or None, autocommit=True)


def de_mentira(titulo, n=0, error=''):
    return Limpiada(Registrada(None, titulo), n=n, error=error)


class Candado(TestCase):
    def setUp(self):
        self.otra = otra_conexion()
        self.addCleanup(self.otra.close)

    def en_pg_locks(self):
        """Cuántas conexiones tienen el candado de la limpieza en esta base."""
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted "
                           "AND classid = 0 AND objid = %s::oid AND objsubid = 1 "
                           "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())",
                           [LIMPIEZA])
            return cursor.fetchone()[0]

    def la_otra_lo_toma(self):
        """Si la otra conexión puede tomar el candado (y entonces lo vuelve a soltar)."""
        tomado = self.otra.execute('SELECT pg_try_advisory_lock(%s)', [LIMPIEZA]).fetchone()[0]
        if tomado:
            self.otra.execute('SELECT pg_advisory_unlock(%s)', [LIMPIEZA])
        return tomado

    def lanza(self):
        salida = io.StringIO()
        call_command('limpieza_diaria', stdout=salida, no_color=True)
        return salida.getvalue()

    def test_con_otra_en_marcha_no_hace_nada(self):
        self.assertTrue(self.otra.execute('SELECT pg_try_advisory_lock(%s)', [LIMPIEZA]).fetchone()[0])
        self.assertEqual(self.en_pg_locks(), 1)
        with mock.patch.object(limpieza_diaria, 'limpia') as limpia:
            texto = self.lanza()            # sin CommandError: sale con 0
        limpia.assert_not_called()
        self.assertEqual(texto, YA_EN_MARCHA + '\n')
        self.assertEqual(YA_EN_MARCHA, 'La limpieza diaria ya está en marcha en otro proceso: no se lanza otra.')
        self.assertEqual(self.en_pg_locks(), 1)         # el de la otra sigue
        # cuando la otra acaba, ya se puede
        self.otra.execute('SELECT pg_advisory_unlock(%s)', [LIMPIEZA])
        with mock.patch.object(limpieza_diaria, 'limpia', return_value=[de_mentira('Una de mentira', 2)]) as limpia:
            self.assertIn('Una de mentira: 2 filas', self.lanza())
        limpia.assert_called_once()
        self.assertEqual(self.en_pg_locks(), 0)

    def test_lo_tiene_mientras_limpia_y_lo_suelta(self):
        mientras = []

        def limpia():
            mientras.append((self.en_pg_locks(), self.la_otra_lo_toma()))
            return [de_mentira('Una de mentira', 1)]

        self.assertEqual(self.en_pg_locks(), 0)
        with mock.patch.object(limpieza_diaria, 'limpia', side_effect=limpia):
            texto = self.lanza()
        self.assertEqual(mientras, [(1, False)])        # lo tenía esta y la otra no lo pudo tomar
        self.assertIn('Una de mentira: 1 fila\n', texto)
        self.assertIn('Limpieza diaria: 1 fila en 1 limpieza.', texto)
        self.assertEqual(self.en_pg_locks(), 0)
        self.assertTrue(self.la_otra_lo_toma())
        # las limpiezas de verdad, igual
        self.assertIn('Limpieza diaria:', self.lanza())
        self.assertEqual(self.en_pg_locks(), 0)

    def test_con_una_limpieza_que_falla_tambien_lo_suelta(self):
        resultados = [de_mentira('La que falla', error='RuntimeError: a medias'), de_mentira('La que va', 3)]
        with mock.patch.object(limpieza_diaria, 'limpia', return_value=resultados), \
                self.assertRaisesMessage(CommandError, '1 limpieza ha fallado') as fallo:
            self.lanza()
        self.assertEqual(fallo.exception.returncode, 1)
        self.assertEqual(self.en_pg_locks(), 0)
        self.assertTrue(self.la_otra_lo_toma())
        # un fallo inesperado (fuera de cada limpieza), también
        with mock.patch.object(limpieza_diaria, 'limpia', side_effect=RuntimeError('se cae')), \
                self.assertRaisesMessage(RuntimeError, 'se cae'):
            self.lanza()
        self.assertEqual(self.en_pg_locks(), 0)
        self.assertTrue(self.la_otra_lo_toma())

    def test_no_es_el_de_las_importaciones(self):
        from importacion import proceso
        self.assertEqual((proceso.BLOQUEO, LIMPIEZA), (7203101, 7203103))
        if importlib.util.find_spec('importacion.segundo_plano'):       # el trabajador de e-seg
            self.assertEqual(importlib.import_module('importacion.segundo_plano').TRABAJADOR, 7203102)
