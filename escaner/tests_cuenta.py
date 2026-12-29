"""
El escáner con su propia cuenta de la base (nucleo/cuentas_bd.py): las pruebas que pasan por su código (las de la
lista de abajo) otra vez, con cada consulta que sale de él como «escaner», con solo los permisos que le da la
aplicación. Si el escáner necesita algo que no tiene (una tabla nueva que no está en ESCRIBE, una columna...), la
consulta falla aquí como fallaría en el servidor, aunque el escáner se coma el error, y la prueba lo dice.

Lo que sale del escáner: las consultas con un marco de ENTRADAS en la pila (lo que lanza el contenedor descubrimiento:
manage.py descubrimiento, escaner, puertos, escucha e informes_sondas, que apunta lo que mandan las sondas). Antes de cada una, SET ROLE escaner; después, RESET ROLE.

La lista (PRUEBAS) son las clases de pruebas cuyas consultas pasan por ENTRADAS. Una prueba nueva del escáner va en ella
si es de una clase que no está.
"""
import importlib
import sys
import unittest
from pathlib import Path

from django.conf import settings
from django.db import DatabaseError, connection

from nucleo.cuentas_bd import ESCANER, da_permisos

ENTRADAS = frozenset(str(Path(settings.BASE_DIR) / f) for f in (
    'escaner/motor.py', 'escaner/puertos.py', 'escaner/escucha.py',
    'escaner/management/commands/descubrimiento.py', 'escaner/management/commands/escaner.py',
    'escaner/management/commands/puertos.py', 'escaner/management/commands/escucha.py',
    'escaner/management/commands/clasifica_webs.py',
    'sondas/aplica.py', 'sondas/management/commands/informes_sondas.py'))

PRUEBAS = (
    'escaner.tests.ControlDeCalidad', 'escaner.tests.EscaneoDePuertos', 'escaner.tests.EscuchaARP',
    'escaner.tests.EstadoConflicto', 'escaner.tests.Reglas',
    'escaner.tests_certificados.Lectura', 'escaner.tests_certificados.PorNombre',
    'escaner.tests_certificados.MalHecho', 'escaner.tests_certificados.ConCaracteresDeControl',
    'escaner.tests_clasificacion.EnElEscaneo', 'escaner.tests_clasificacion.ElComando',
    'escaner.tests_cola.LaPasada',
    'escaner.tests_conflictos.ConflictoQueNoApuntoElEscaner',
    'escaner.tests_dns.EnElEscaneoDePuertos',
    'escaner.tests_identificacion.ElAmplio', 'escaner.tests_identificacion.EnElEscaneo',
    'escaner.tests_mac.AltaEnlazada', 'escaner.tests_mac.FichaDeLaMaquina', 'escaner.tests_mac.MacDeOtraMaquina',
    'escaner.tests_mac.RevisarQueSeEnlaza', 'escaner.tests_mac.SinPisarLoQueSeCambiaAMano',
    'escaner.tests_parametros.LaEscucha', 'escaner.tests_parametros.LaPasada',
    'escaner.tests_vivas.LoLlaman',
    'escaner.tests_webs.LecturaEnElEscaneo',
    'escaner.tests_webs_nombres.DeVerdadEnElEscaneo', 'escaner.tests_webs_nombres.PorSuNombreEnElEscaneo',
    'red.tests_importar_ips.CandidataImportadaYElEscaner', 'red.tests_principal.EnElEscaner',
    'red.tests_puertos.EscaneoPropio', 'red.tests_puertos.Importar', 'red.tests_puertos_cambios.AltasYCambios',
    'red.tests_segmentos.MetodoDeEscaneo', 'red.tests_vrf.PuertosConVRF',
    'sondas.tests_aplica.AlApuntar', 'sondas.tests_aplica.ElBarrido', 'sondas.tests_aplica.LosPuertos',
    'sondas.tests_aplica.LaIdentificacion', 'sondas.tests_aplica.ElCentralNoSeConecta',
    'sondas.tests_sonda.DeLaSondaAlCentral',
)

DENEGADO = '42501'      # insufficient_privilege


def prepara_escaner():
    """La cuenta del escáner en el servidor de pruebas (sin permisos, como la crea cuenta_bd.sh) y que la cuenta de las
    pruebas pueda hacerse pasar por ella (SET ROLE), y sus permisos en la base de pruebas. Fuera de toda transacción:
    las cuentas son de todo el servidor. SkipTest si la cuenta de las pruebas no puede."""
    with connection.cursor() as cursor:
        try:
            cursor.execute("""
                DO $$ BEGIN
                  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '%s') THEN
                    CREATE ROLE %s NOLOGIN;
                  END IF;
                EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;  -- otra prueba a la vez
                END $$""" % (ESCANER, connection.ops.quote_name(ESCANER)))
        except DatabaseError as error:  # sin CREATEROLE
            raise unittest.SkipTest(f'La cuenta de las pruebas no puede crear la cuenta {ESCANER}: {error}') from None
        cursor.execute("SELECT pg_has_role(current_user, %s, 'SET')", [ESCANER])
        if not cursor.fetchone()[0]:
            try:
                cursor.execute(f'GRANT {connection.ops.quote_name(ESCANER)} TO CURRENT_USER '
                               'WITH SET TRUE, INHERIT FALSE')
            except Exception as error:  # noqa: BLE001
                raise unittest.SkipTest(f'La cuenta de las pruebas no puede entrar como {ESCANER}: {error}') from None
    if not da_permisos():
        raise unittest.SkipTest(f'No está la cuenta {ESCANER}')


class ComoEscaner:
    """Las consultas del escáner (con un marco de ENTRADAS en la pila), como «escaner»; las que le deniegan, en
    denegadas, y cada prueba falla si hay alguna."""

    @classmethod
    def setUpClass(cls):
        prepara_escaner()
        cls.denegadas = []
        cls.puesta = [False]
        cls.enterClassContext(connection.execute_wrapper(cls._como_escaner))
        super().setUpClass()

    def setUp(self):
        super().setUp()
        self.addCleanup(self._sin_denegadas)

    def _sin_denegadas(self):
        denegadas, self.denegadas[:] = list(self.denegadas), []
        self.assertEqual(denegadas, [], f'Al escáner le falta permiso en la base para: {denegadas}')

    @classmethod
    def _rol(cls, conexion, orden):
        """SET ROLE / RESET ROLE en un cursor aparte (el de la consulta puede ser de servidor). Si la transacción está
        rota (la consulta ha fallado), no se puede: se vuelve a intentar antes de la siguiente."""
        try:
            with conexion.connection.cursor() as cursor:
                cursor.execute(orden)
        except Exception:  # noqa: BLE001
            return False
        return True

    @classmethod
    def _como_escaner(cls, execute, sql, params, many, context):
        conexion = context['connection']
        marco = sys._getframe(1)
        del_escaner = False
        while marco is not None:
            if marco.f_code.co_filename in ENTRADAS:
                del_escaner = True
                break
            marco = marco.f_back
        if cls.puesta[0] and cls._rol(conexion, 'RESET ROLE'):
            cls.puesta[0] = False
        if not del_escaner:
            return execute(sql, params, many, context)
        cls.puesta[0] = cls._rol(conexion, f'SET ROLE {conexion.ops.quote_name(ESCANER)}')
        try:
            return execute(sql, params, many, context)
        except Exception as error:
            if getattr(error.__cause__, 'sqlstate', None) == DENEGADO:
                cls.denegadas.append(f'{error.__cause__} ({str(sql)[:200]})')
            raise
        finally:
            if cls.puesta[0] and cls._rol(conexion, 'RESET ROLE'):
                cls.puesta[0] = False


def _como_escaner(ruta):
    """(nombre, clase): la de la ruta con ComoEscaner delante, con el módulo en el nombre (hay dos LaPasada)."""
    modulo, clase = ruta.rsplit('.', 1)
    original = getattr(importlib.import_module(modulo), clase)
    nombre = f'{modulo.replace(".", "_")}_{clase}'
    nueva = type(nombre, (ComoEscaner, original), {'__module__': __name__, '__qualname__': nombre,
                                                   '__doc__': f'{ruta}, con la cuenta del escáner.'})
    return nombre, nueva


globals().update(_como_escaner(ruta) for ruta in PRUEBAS)
