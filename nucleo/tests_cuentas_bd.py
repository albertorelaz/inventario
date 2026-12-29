"""
Las cuentas de la base: lo que puede el escáner (nucleo/cuentas_bd.py) y lo que deja docker/servidor/cuenta_bd.sh,
con su SQL de verdad en la base de pruebas (las pruebas del script con un docker falso están en tests_servidor.py).
Las del script necesitan que la cuenta de las pruebas sea superusuario (como en el pipeline): crean las cuentas,
cambian los dueños y entran como ellas. Todo dentro de la transacción de cada prueba, que se deshace al acabar.
"""
import re
import unittest
from unittest import mock

import pghistory.models
from django.apps import apps
from django.db import connection, transaction
from django.db.models.signals import post_migrate
from django.db.utils import DatabaseError
from django.test import TestCase

from descubrimiento.models import WebEncontrada
from escaner.tests_cuenta import prepara_escaner
from escaner.webs import LEIDO
from nucleo import cuentas_bd
from nucleo.historial import modelo_eventos
from nucleo.tests_servidor import DOCKER
from ubicaciones.models import Sede

CUENTA_BD = DOCKER / 'servidor' / 'cuenta_bd.sh'
DENEGADO = '42501'


def _eventos():
    return {m._meta.db_table for m in apps.get_models() if issubclass(m, pghistory.models.Event)}


class LoQuePuedeElEscaner(TestCase):
    """permisos(): solo lo de la red y del inventario de equipos, y del historial solo leer y añadir."""

    @classmethod
    def setUpTestData(cls):
        cls.permisos = cuentas_bd.permisos()

    def test_nada_de_cuentas_sesiones_ni_claves(self):
        for tabla in ('auth_user', 'auth_group', 'django_session', 'nucleo_dominio', 'nucleo_nota',
                      'nucleo_preferencialista', 'descubrimiento_perfilacceso', 'personas_persona'):
            self.assertNotIn(tabla, self.permisos)
        for etiqueta in cuentas_bd.NO_LEE:
            modelo = cuentas_bd._modelo(etiqueta)
            for m in (modelo, *cuentas_bd._eventos(modelo)):
                self.assertNotIn(m._meta.db_table, self.permisos, etiqueta)
        app = {m._meta.db_table: m._meta.app_label for m in apps.get_models(include_auto_created=True)}
        for tabla in self.permisos:
            self.assertIn(app[tabla], cuentas_bd.LEE, tabla)

    def test_escribe_solo_lo_suyo(self):
        escribe = {cuentas_bd._modelo(e)._meta.db_table: (t, c) for e, t, c in cuentas_bd.ESCRIBE}
        eventos = _eventos()
        for tabla, (tabla_entera, columnas) in self.permisos.items():
            self.assertTrue(set(tabla_entera) <= {'SELECT', 'INSERT', 'UPDATE', 'DELETE'}, tabla)
            self.assertIn('SELECT', tabla_entera, tabla)
            if tabla in eventos:
                self.assertEqual(set(tabla_entera), {'SELECT'} | ({'INSERT'} if 'INSERT' in tabla_entera else set()))
                self.assertEqual(columnas, (), tabla)
            elif tabla == 'pghistory_context':
                self.assertEqual((tabla_entera, columnas), (('INSERT', 'SELECT'), ('metadata', 'updated_at')))
            elif tabla in escribe:
                self.assertEqual(set(tabla_entera) - {'SELECT'}, set(escribe[tabla][0]), tabla)
            else:
                self.assertEqual((tabla_entera, columnas), (('SELECT',), ()), tabla)
        borra = [t for t, (p, _) in self.permisos.items() if 'DELETE' in p]
        self.assertEqual(borra, ['escaner_ipenconflicto'])

    def test_en_el_inventario_solo_sus_columnas(self):
        self.assertEqual(self.permisos['maquinas_maquina'],
                         (('SELECT',), ('estado', 'ip_principal_id', 'modificado', 'visto_por_ultima_vez')))
        self.assertEqual(self.permisos['nucleo_ajustes'],
                         (('SELECT',), ('ultimo_escaneo_amplio', 'ultimo_escaneo_puertos')))

    def test_de_las_apps_encontradas_solo_lo_que_lee(self):
        """Ni su estado ni su revisión, que cambia quien las revisa (a la vez que el escáner las vuelve a leer). Sí qué
        es (escaner/clasificacion.py) y la máquina que gestiona (descubrimiento/gestion.py)."""
        from descubrimiento import gestion
        from escaner import clasificacion
        campos = (*LEIDO, *clasificacion.ESCRITO, *gestion.ESCRITO, 'error', 'leida', 'ultima_vez', 'modificado')
        lo_leido = {WebEncontrada._meta.get_field(c).column for c in campos}
        tabla_entera, columnas = self.permisos[WebEncontrada._meta.db_table]
        self.assertEqual((tabla_entera, set(columnas)), (('INSERT', 'SELECT'), lo_leido))
        self.assertTrue({'estado', 'revisada_por_id', 'revisada', 'aplicacion_id', 'despliegue_id',
                         'comentarios'}.isdisjoint(columnas))

    def test_anade_al_historial_de_lo_que_escribe(self):
        for etiqueta, _, _ in cuentas_bd.ESCRIBE:
            for evento in cuentas_bd._eventos(cuentas_bd._modelo(etiqueta)):
                self.assertIn('INSERT', self.permisos[evento._meta.db_table][0], etiqueta)
        self.assertEqual(self.permisos[modelo_eventos(Sede)._meta.db_table], (('SELECT',), ()))


class LosPermisosEnLaBase(TestCase):
    """da_permisos(): lo que queda en la base es exactamente permisos()."""

    @classmethod
    def setUpClass(cls):
        prepara_escaner()
        super().setUpClass()

    def en_la_base(self):
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT c.relname, p.privilege_type FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) p
                 WHERE c.relnamespace = 'public'::regnamespace AND p.grantee = %s::regrole""", [cuentas_bd.ESCANER])
            tablas = cursor.fetchall()
            cursor.execute("""
                SELECT c.relname, a.attname, p.privilege_type
                  FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid CROSS JOIN LATERAL aclexplode(a.attacl) p
                 WHERE c.relnamespace = 'public'::regnamespace AND p.grantee = %s::regrole""", [cuentas_bd.ESCANER])
            columnas = cursor.fetchall()
        hay = {}
        for tabla, privilegio in tablas:
            hay.setdefault(tabla, (set(), set()))[0].add(privilegio)
        for tabla, columna, privilegio in columnas:
            self.assertEqual(privilegio, 'UPDATE', (tabla, columna))
            hay.setdefault(tabla, (set(), set()))[1].add(columna)
        return {t: (tuple(sorted(p)), tuple(sorted(c))) for t, (p, c) in hay.items()}

    def test_lo_que_hay_es_lo_de_permisos(self):
        self.assertTrue(cuentas_bd.da_permisos())
        self.assertEqual(self.en_la_base(), cuentas_bd.permisos())

    def test_quita_lo_que_sobra(self):
        with connection.cursor() as cursor:
            cursor.execute('GRANT ALL ON TABLE auth_user, red_direccionip TO escaner')
        cuentas_bd.da_permisos()
        self.assertEqual(self.en_la_base(), cuentas_bd.permisos())

    def test_sin_la_cuenta_no_hace_nada(self):
        with mock.patch.object(cuentas_bd, 'ESCANER', 'cuenta_que_no_existe'):
            self.assertFalse(cuentas_bd.da_permisos())

    def test_los_da_al_migrar(self):
        nucleo = apps.get_app_config('nucleo')
        self.assertTrue(post_migrate.disconnect(sender=nucleo, dispatch_uid='nucleo_permisos_escaner'))
        self.addCleanup(post_migrate.connect, cuentas_bd.al_migrar, sender=nucleo,
                        dispatch_uid='nucleo_permisos_escaner')
        with mock.patch.object(cuentas_bd, 'da_permisos') as da:
            cuentas_bd.al_migrar(nucleo, using='default')
        da.assert_called_once_with('default')


def _superusuario():
    with connection.cursor() as cursor:
        cursor.execute('SELECT rolsuper FROM pg_roles WHERE rolname = current_user')
        return cursor.fetchone()[0]


class ElScript(TestCase):
    """El SQL de cuenta_bd.sh en la base de pruebas: lo que deja, que su comprobación lo da por bueno, y que la
    aplicación y el escáner, entrando con su cuenta, solo pueden leer el historial y añadirle."""

    @classmethod
    def setUpClass(cls):
        # antes de la transacción de la clase: si no, se quedaría abierta
        if not _superusuario():
            raise unittest.SkipTest('Hace falta que la cuenta de las pruebas sea superusuario (como en el pipeline).')
        partes = re.findall(r"<<'SQL'\n(.*?)\nSQL\n", CUENTA_BD.read_text(encoding='utf-8'), re.S)
        assert len(partes) == 2, 'cuenta_bd.sh: se esperan dos trozos de SQL (los cambios y la comprobación)'
        cls.cambios, cls.comprobacion = partes
        super().setUpClass()

    def sql(self, texto, migrar):
        """El SQL del script como lo manda psql: con las variables puestas, el \\if resuelto y la base de pruebas en
        lugar de «inventario»."""
        texto = re.sub(r"SELECT :'modo' <> 'migrar' AS cierra \\gset\n\\if :cierra\n(.*?)\\endif\n",
                       '' if migrar else r'\1', texto, flags=re.S)
        texto = texto.replace(":'modo'", "'migrar'" if migrar else "''")
        base = connection.settings_dict['NAME']
        texto = texto.replace('DATABASE inventario ', f'DATABASE {connection.ops.quote_name(base)} ')
        texto = texto.replace("datname = 'inventario'", f"datname = '{base}'")
        self.assertNotIn(":'modo'", texto)
        self.assertNotRegex(texto, r'(?m)^\\')
        return texto

    def lanza(self, migrar=False):
        """El script (sin las contraseñas) y su comprobación: lo que sale tiene que estar vacío."""
        with connection.cursor() as cursor:
            cursor.execute(self.sql(self.cambios, migrar))
            cursor.execute('RESET search_path; RESET client_min_messages')
        self.assertEqual(self.comprueba(migrar), [])

    def comprueba(self, migrar=False):
        """Lo que dice la comprobación del script (lo que no está como debe)."""
        with connection.cursor() as cursor:
            cursor.execute(self.sql(self.comprobacion, migrar))
            while cursor.description is None:       # el SET de antes de la consulta
                self.assertTrue(cursor.nextset())
            queda = [fila[0] for fila in cursor.fetchall()]
            cursor.execute('RESET search_path')
        return queda

    def como(self, cuenta):
        with connection.cursor() as cursor:
            cursor.execute(f'SET ROLE {connection.ops.quote_name(cuenta)}')
        self.addCleanup(self.sin_cuenta)

    def sin_cuenta(self):
        with connection.cursor() as cursor:
            cursor.execute('RESET ROLE')

    def denegado(self, sql, params=()):
        with self.assertRaises(DatabaseError) as error, transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
        self.assertEqual(getattr(error.exception.__cause__, 'sqlstate', None), DENEGADO, sql)

    def cambia(self, sql, params=()):
        """Las filas que cambia una orden (en un savepoint, que se deshace)."""
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
            filas = cursor.rowcount
            transaction.set_rollback(True)
        return filas

    def contexto(self, hace):
        """Un contexto del historial de hace un rato (intervalo de PostgreSQL), como superusuario."""
        with connection.cursor() as cursor:
            cursor.execute("""INSERT INTO pghistory_context (id, created_at, updated_at, metadata)
                              VALUES (gen_random_uuid(), now() - %s::interval, now() - %s::interval, '{"a": 1}')
                              RETURNING id""", [hace, hace])
            return cursor.fetchone()[0]

    def test_la_aplicacion_lee_el_historial_y_le_anade_nada_mas(self):
        self.lanza(migrar=True)
        self.lanza()
        self.lanza()        # otra vez: igual
        viejo, nuevo = self.contexto('2 hours'), self.contexto('1 minute')
        eventos = modelo_eventos(Sede)
        tabla = connection.ops.quote_name(eventos._meta.db_table)
        self.como('aplicacion')
        with pghistory.context(usuario='prueba'):
            sede = Sede.objects.create(nombre='Sede de prueba')
            sede.nombre = 'Otro nombre'
            sede.save()
        self.assertEqual(eventos.objects.filter(pgh_obj_id=sede.pk).count(), 2)
        for sql in (f'UPDATE {tabla} SET pgh_label = %s', f'DELETE FROM {tabla}', f'TRUNCATE {tabla}',
                    f'DROP TABLE {tabla}', f'ALTER TABLE {tabla} ADD COLUMN otra integer',
                    f'ALTER TABLE {tabla} DISABLE TRIGGER ALL', f'SELECT 1 FROM {tabla} FOR UPDATE',
                    'DELETE FROM pghistory_context', 'UPDATE pghistory_context SET created_at = now()',
                    'DROP FUNCTION public.historial_contexto_reciente()',
                    'DROP TRIGGER historial_contexto_reciente ON pghistory_context',
                    'ALTER SCHEMA public RENAME TO otro'):
            self.denegado(sql, ['x'] if '%s' in sql else ())
        # de los contextos, lo que completa pghistory, si es de hace menos de una hora
        self.assertEqual(self.cambia('UPDATE pghistory_context SET metadata = %s WHERE id = %s',
                                     ['{"b": 2}', nuevo]), 1)
        self.assertEqual(self.cambia('UPDATE pghistory_context SET metadata = %s WHERE id = %s',
                                     ['{"b": 2}', viejo]), 0)
        # y lo suyo, como siempre
        self.assertEqual(self.cambia('UPDATE ubicaciones_sede SET nombre = %s', ['Otro más']), 1)
        self.assertEqual(self.cambia('ALTER TABLE ubicaciones_tipoubicacion ADD COLUMN otra integer'), -1)

    def test_el_escaner_lee_lo_suyo_y_anade_al_historial(self):
        self.lanza(migrar=True)
        self.como('aplicacion')
        self.assertTrue(cuentas_bd.da_permisos())       # como al migrar: la aplicación es la dueña de todo
        self.sin_cuenta()
        self.lanza()
        nuevo = self.contexto('1 minute')
        self.como('escaner')
        with connection.cursor() as cursor:
            cursor.execute('SELECT count(*) FROM maquinas_maquina')
            cursor.execute('SELECT count(*) FROM maquinas_maquinaevent')
        for sql in ('SELECT 1 FROM django_session', 'SELECT 1 FROM auth_user', 'SELECT 1 FROM nucleo_dominio',
                    'SELECT 1 FROM descubrimiento_perfilacceso', 'UPDATE maquinas_maquina SET nombre = %s',
                    'DELETE FROM red_direccionip', 'UPDATE maquinas_maquinaevent SET pgh_label = %s',
                    'DELETE FROM maquinas_maquinaevent', 'DELETE FROM pghistory_context',
                    'CREATE TABLE otra (id integer)'):
            self.denegado(sql, ['x'] if '%s' in sql else ())
        self.assertEqual(self.cambia('UPDATE maquinas_maquina SET estado = estado'), 0)
        self.assertEqual(self.cambia('DELETE FROM escaner_ipenconflicto'), 0)
        self.assertEqual(self.cambia('UPDATE pghistory_context SET metadata = %s WHERE id = %s',
                                     ['{"b": 2}', nuevo]), 1)

    def test_otra_cuenta_puede_leer_el_historial_pero_no_cambiarlo(self):
        """Una cuenta de solo lectura (para consultas) no estorba; una que pueda cambiar el historial, sí."""
        self.lanza()
        tabla = connection.ops.quote_name(modelo_eventos(Sede)._meta.db_table)
        with connection.cursor() as cursor:
            cursor.execute('CREATE ROLE prueba_consultas NOLOGIN')
            cursor.execute(f'GRANT SELECT ON TABLE {tabla}, pghistory_context TO prueba_consultas')
            cursor.execute('GRANT SELECT (metadata) ON TABLE pghistory_context TO prueba_consultas')
        self.assertEqual(self.comprueba(), [])
        for orden, dice in ((f'GRANT UPDATE ON TABLE {tabla} TO prueba_consultas', 'prueba_consultas puede UPDATE'),
                            (f'GRANT SELECT ON TABLE {tabla} TO PUBLIC', 'PUBLIC puede SELECT'),
                            (f'GRANT INSERT ON TABLE {tabla} TO prueba_consultas', 'prueba_consultas puede INSERT'),
                            ('GRANT UPDATE (metadata) ON TABLE pghistory_context TO prueba_consultas',
                             'prueba_consultas puede UPDATE la columna metadata'),
                            (f'GRANT SELECT ON TABLE {tabla} TO prueba_consultas WITH GRANT OPTION',
                             'prueba_consultas puede SELECT (y darlo)')):
            with self.subTest(orden), transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(orden)
                self.assertTrue(any(linea.startswith(dice) for linea in self.comprueba()), self.comprueba())
                transaction.set_rollback(True)

    def test_para_migrar_la_aplicacion_puede_cambiar_el_historial(self):
        self.lanza()
        self.lanza(migrar=True)
        tabla = connection.ops.quote_name(modelo_eventos(Sede)._meta.db_table)
        self.como('aplicacion')
        self.assertEqual(self.cambia(f'ALTER TABLE {tabla} ADD COLUMN otra integer'), -1)
        self.assertGreaterEqual(self.cambia(f'DELETE FROM {tabla}'), 0)
