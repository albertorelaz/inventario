"""
rehace_indices.sh (docker/servidor): los índices de la base rehechos y comprobados con amcheck cuando su imagen cambia
de libc o de ICU (de la de Debian a la de Alpine, o al volver). El script, con un docker de mentira que lleva el estado
de la base; y su SQL, de verdad en el PostgreSQL de las pruebas, con un índice que no cuadra con sus filas (lo que
pasa con los de lower() al cambiar de glibc a musl).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.test import SimpleTestCase, TestCase

SERVIDOR = Path(settings.BASE_DIR) / 'docker' / 'servidor'
SCRIPT = SERVIDOR / 'rehace_indices.sh'

# lo que contesta cada imagen a «ldd --version | head -n 2; ls …/libicuuc.so.*» (rehace_indices.sh, libc_e_icu)
LIBC = {'debian': 'ldd (Debian GLIBC 2.41-12) 2.41\nCopyright (C) 2025 Free Software Foundation, Inc.\n'
                  '/usr/lib/x86_64-linux-gnu/libicuuc.so.76\n/usr/lib/x86_64-linux-gnu/libicuuc.so.76.1\n',
        'alpine': 'musl libc (x86_64)\nVersion 1.2.6\n/usr/lib/libicuuc.so.78\n/usr/lib/libicuuc.so.78.1\n'}

# docker de mentira: el contenedor de la base (su imagen, si está en marcha), las imágenes que hay (nombre → id) y lo
# que tiene cada una, los servicios en marcha y con qué imagen falla cada paso, en el JSON de $ESTADO; apunta cada
# llamada en $REGISTRO (las de psql, con lo que hacen: REINDEX, intercalaciones o amcheck)
DOCKER = r'''#!{python}
import json, os, sys
args = sys.argv[1:]
RUTA = os.environ['ESTADO']
e = json.load(open(RUTA, encoding='utf-8'))
linea = ' '.join(args)
if args[:3] == ['compose', 'exec', '-T']:
    sql = ' '.join(args[args.index('-c') + 1:]) if '-c' in args else sys.stdin.read()
    linea = 'psql ' + ('amcheck' if 'bt_index_check' in sql else 'intercalaciones' if 'REFRESH VERSION' in sql
                       else sql)
if args[:3] == ['compose', 'up', '-d'] and os.environ.get('INVENTARIO_BD_IMAGEN'):
    linea = f"INVENTARIO_BD_IMAGEN={os.environ['INVENTARIO_BD_IMAGEN']} {linea}"
with open(os.environ['REGISTRO'], 'a', encoding='utf-8') as f:
    f.write(linea + '\n')


def sale(codigo=0, texto=None):
    json.dump(e, open(RUTA, 'w', encoding='utf-8'))
    if texto:
        print(texto)
    sys.exit(codigo)


if linea == e.get('falla'):
    sale(1)
if args[:2] == ['compose', 'config']:
    sale(0, f"name: {e['proyecto']}\nservices:\n  db:\n    image: postgres")
if args[:2] == ['ps', '-aq']:
    filtros = {f"label=com.docker.compose.project={e['proyecto']}", 'label=com.docker.compose.service=db',
               'label=com.docker.compose.oneoff=False'}
    sale(0, e['contenedor'] if filtros <= set(args) else '')
if args[:3] == ['inspect', '--format', '{{.Image}}'] and args[3] == e['contenedor']:
    sale(0, e['en_marcha_con'])
if args[:2] == ['image', 'inspect']:
    imagen = args[-1]
    if imagen not in e['ids']:
        sale(1)
    sale(0, e['ids'][imagen] if '--format' in args else '[{}]')
if args[:2] == ['run', '--rm'] and '--entrypoint' in args:
    sale(0, e['libc'].get(args[args.index('--entrypoint') + 2], ''))
if args[:2] == ['compose', 'ps'] and '--services' in args:
    sale(0, '\n'.join(e['servicios']))
if args[:2] == ['compose', 'ps']:
    sale(0, 'inventario-prueba-db-1  postgres  Up  db' if 'db' in e['servicios'] else '')
if args[:2] == ['compose', 'stop']:
    e['servicios'] = [s for s in e['servicios'] if s not in args[2:]]
    sale()
if args[:2] == ['compose', 'start']:
    e['servicios'] += [s for s in args[2:] if s not in e['servicios']]
    sale()
if args[:3] == ['compose', 'up', '-d']:
    # la base, con la imagen del .env (o la de INVENTARIO_BD_IMAGEN, un id): docker compose rehace su contenedor
    e['en_marcha_con'] = os.environ.get('INVENTARIO_BD_IMAGEN') or e['ids'][e['imagen']]
    sale(1 if e['en_marcha_con'] in e.get('no_arranca_con', []) else 0)
if linea.startswith('psql '):
    que = 'amcheck' if linea == 'psql amcheck' else 'reindex' if 'REINDEX' in linea else 'intercalaciones'
    if e['en_marcha_con'] in e.get(f'{que}_falla_con', []):
        print(f'ERROR:  {que} falla con {e["en_marcha_con"]}', file=sys.stderr)
        sale(3)
    sale()
print('docker de mentira: no sé qué hacer con', args, file=sys.stderr)
sale(3)
'''


@unittest.skipUnless(shutil.which('bash'), 'sin bash')
class RehaceIndices(SimpleTestCase):
    """rehace_indices.sh copiado a una carpeta de instalación, con comprueba_imagen.sh y copia_bd.sh de mentira y el
    docker de arriba. La base, en marcha con la imagen de Debian; la del .env, la de Alpine."""
    IMAGEN = 'ghcr.io/ejemplo/inventario/db:v2'
    TODOS = ['db', 'web', 'tareas', 'lecturas', 'descubrimiento', 'proxy', 'redireccion']
    ESCRIBEN = 'web tareas lecturas descubrimiento'

    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.carpeta, ignore_errors=True)
        self.aqui = self.carpeta / 'inventario-prueba'
        self.aqui.mkdir()
        shutil.copy(SCRIPT, self.aqui)
        (self.aqui / 'comprueba_imagen.sh').write_text(f'[ "$*" = "--imagen db" ] && echo {self.IMAGEN}\n')
        (self.aqui / 'copia_bd.sh').write_text('echo "copia_bd.sh $*" >> "$REGISTRO"\n')
        (self.carpeta / 'bin').mkdir()
        docker = self.carpeta / 'bin' / 'docker'
        docker.write_text(DOCKER.replace('{python}', sys.executable))
        docker.chmod(0o755)
        self.registro, self.estado, self.copias = (self.carpeta / 'registro', self.carpeta / 'estado.json',
                                                   self.carpeta / 'copias')

    def lanza(self, *opciones, **estado):
        e = {'proyecto': 'inventario-prueba', 'contenedor': 'c0ffee', 'en_marcha_con': 'sha256:debian',
             'imagen': self.IMAGEN, 'ids': {self.IMAGEN: 'sha256:alpine'},
             'libc': {'sha256:debian': LIBC['debian'], self.IMAGEN: LIBC['alpine'], 'sha256:alpine': LIBC['alpine']},
             'servicios': list(self.TODOS), **estado}
        self.estado.write_text(json.dumps(e))
        self.registro.unlink(missing_ok=True)
        r = subprocess.run(['bash', str(self.aqui / 'rehace_indices.sh'), *opciones], capture_output=True, text=True,
                           env={**os.environ, 'PATH': f'{self.carpeta / "bin"}:{os.environ["PATH"]}',
                                'REGISTRO': str(self.registro), 'ESTADO': str(self.estado),
                                'COPIAS': str(self.copias)}, cwd=self.carpeta)
        self.assertNotIn('docker de mentira', r.stderr)
        return r, json.loads(self.estado.read_text())

    def cambian(self):
        """Las llamadas que paran, arrancan o tocan la base, en orden."""
        lineas = self.registro.read_text().splitlines() if self.registro.exists() else []
        return [c for c in lineas if re.match(r'(INVENTARIO_BD_IMAGEN=\S+ )?compose (stop|start|up)|psql |copia_bd', c)]

    def rehace(self, antes=''):
        return [f'{antes}compose up -d --wait db', 'psql REINDEX DATABASE inventario', 'psql intercalaciones',
                'psql amcheck']

    def test_de_debian_a_alpine_desde_actualizar(self):
        """--si-cambia (actualizar.sh, paso 5): la libc y el ICU de las dos imágenes no son los mismos. Para lo que
        escribe en la base (no la base, el proxy ni la redirección), arranca la base con la imagen del .env sobre el
        mismo volumen, REINDEX, intercalaciones al día y amcheck. Lo parado lo arranca actualizar.sh, y la copia ya la
        ha hecho él."""
        r, e = self.lanza('--si-cambia')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('la base pasa de glibc 2.41 ICU 76 a musl 1.2.6 ICU 78: se rehacen sus índices', r.stdout)
        self.assertEqual(self.cambian(), [f'compose stop {self.ESCRIBEN}', *self.rehace()])
        self.assertEqual(e['servicios'], ['db', 'proxy', 'redireccion'])
        self.assertEqual(e['en_marcha_con'], 'sha256:alpine')
        self.assertIn('Hecho: índices rehechos y comprobados con amcheck, todos bien.', r.stdout)
        # y al volver, igual
        r, e = self.lanza('--si-cambia', en_marcha_con='sha256:alpine', ids={self.IMAGEN: 'sha256:debian'},
                          libc={'sha256:alpine': LIBC['alpine'], self.IMAGEN: LIBC['debian']})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('la base pasa de musl 1.2.6 ICU 78 a glibc 2.41 ICU 76: se rehacen sus índices', r.stdout)

    def test_si_no_cambia_no_hace_nada(self):
        """Sin base todavía (primera instalación), con la misma imagen o con otra de la misma libc y el mismo ICU (una
        con los parches del día): ni para ni toca nada."""
        for estado, dice in (({'contenedor': ''}, 'no hay base todavía (primera instalación)'),
                             ({'en_marcha_con': 'sha256:alpine'}, 'la imagen de la base no cambia'),
                             ({'libc': {'sha256:debian': LIBC['debian'], self.IMAGEN: LIBC['debian']}},
                              'la imagen nueva de la base tiene la misma libc y el mismo ICU (glibc 2.41 ICU 76)')):
            with self.subTest(dice):
                r, e = self.lanza('--si-cambia', **estado)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(dice, r.stdout)
                self.assertEqual(self.cambian(), [])
                self.assertEqual(e['servicios'], self.TODOS)

    def test_si_no_sabe_cuales_son_los_rehace(self):
        """Si no puede leer la libc de las imágenes, mejor rehacerlos: no se pierde nada."""
        r, _ = self.lanza('--si-cambia', libc={})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('la base pasa de ? a ?: se rehacen sus índices', r.stdout)
        self.assertEqual(self.cambian()[1:], self.rehace())

    def test_a_mano(self):
        """Sin opciones, siempre: primero la copia cifrada (en COPIAS, con el nombre de la carpeta), y al acabar vuelve
        a arrancar lo que ha parado."""
        r, e = self.lanza()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        copia, *resto = self.cambian()
        self.assertRegex(copia, rf'^copia_bd\.sh {re.escape(str(self.copias))}/inventario-prueba_antes_rehacer_indices_'
                                r'\d{8}_\d{6}\.dump\.gpg$')
        self.assertEqual(self.copias.stat().st_mode & 0o777, 0o700)
        self.assertEqual(resto, [f'compose stop {self.ESCRIBEN}', *self.rehace(), f'compose start {self.ESCRIBEN}'])
        self.assertEqual(sorted(e['servicios']), sorted(self.TODOS))
        # también con la misma imagen: sirve para comprobar la base cuando se quiera
        r, _ = self.lanza(en_marcha_con='sha256:alpine')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.cambian()[1:], resto)

    def test_a_mano_sin_lo_que_hace_falta_no_toca_nada(self):
        """Sin la base en marcha no hay copia, y sin la imagen del .env, docker compose la descargaría sin comprobar
        su huella: lo dice y no sigue. Una opción que no es (una errata), tampoco."""
        for opciones, estado, dice in (((), {'servicios': ['web', 'proxy']}, 'La base no está en marcha'),
                                       ((), {'ids': {}}, f'No está la imagen de la base del .env ({self.IMAGEN})'),
                                       (('--si-cambio',), {}, '«--si-cambio» no es una opción de rehace_indices.sh')):
            with self.subTest(dice):
                r, e = self.lanza(*opciones, **estado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(dice, r.stdout)
                self.assertIn('No se ha cambiado nada.', r.stdout)
                self.assertEqual(self.cambian(), [])

    def test_si_falla_vuelve_a_la_imagen_de_antes(self):
        """Si la base no arranca con la imagen nueva, o REINDEX o amcheck fallan con ella (dos nombres que con su libc
        son el mismo, por ejemplo), vuelve a la de antes (por su id), rehace y comprueba igual, arranca lo parado y
        sale con 1: actualizar.sh no sigue."""
        for estado in ({'no_arranca_con': ['sha256:alpine']}, {'reindex_falla_con': ['sha256:alpine']},
                       {'amcheck_falla_con': ['sha256:alpine']}):
            with self.subTest(estado):
                r, e = self.lanza('--si-cambia', **estado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                cambian = self.cambian()
                vuelta = cambian.index('INVENTARIO_BD_IMAGEN=sha256:debian compose up -d --wait db')
                self.assertEqual(cambian[vuelta:], [*self.rehace('INVENTARIO_BD_IMAGEN=sha256:debian '),
                                                    f'compose start {self.ESCRIBEN}'])
                self.assertEqual(e['en_marcha_con'], 'sha256:debian')
                self.assertEqual(sorted(e['servicios']), sorted(self.TODOS))
                self.assertIn('Vuelta a la imagen de antes (sha256:debian)', r.stdout)
                self.assertIn('La base sigue con la imagen de antes, bien, y lo que estaba en marcha, otra vez en '
                              'marcha.', r.stdout)
                self.assertIn('«could not create unique index … is duplicated»', r.stdout)

    def test_si_tampoco_con_la_de_antes_no_arranca_nada(self):
        """Si con la imagen de antes tampoco queda bien, o era la misma (a mano), lo que escribe en la base se queda
        parado: hay que cargar la copia."""
        for opciones, estado in ((('--si-cambia',), {'reindex_falla_con': ['sha256:alpine', 'sha256:debian']}),
                                 ((), {'en_marcha_con': 'sha256:alpine', 'amcheck_falla_con': ['sha256:alpine']})):
            with self.subTest(opciones=opciones):
                r, e = self.lanza(*opciones, **estado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('La base no ha quedado bien y lo que escribe en ella sigue parado: carga la copia de '
                              'antes de tocar nada', r.stdout)
                self.assertEqual(e['servicios'], ['db', 'proxy', 'redireccion'])
                self.assertFalse([c for c in self.cambian() if c.startswith('compose start')])

    def test_lo_que_comprueba_amcheck(self):
        """Cada índice btree válido (no los de las tablas temporales), con todas las filas de su tabla y, en los
        únicos, que no haya repetidos; lo que encuentre, con el nombre del índice, y si no estaba amcheck, se quita."""
        texto = SCRIPT.read_text(encoding='utf-8')
        self.assertIn('PERFORM bt_index_check(i.indice, heapallindexed => true, checkunique => i.unico);', texto)
        self.assertIn("WHERE a.amname = 'btree' AND c.relpersistence <> 't' AND x.indisvalid AND x.indisready",
                      texto)
        self.assertIn('REINDEX DATABASE $BASE', texto)
        actualizar = (SERVIDOR / 'actualizar.sh').read_text(encoding='utf-8')
        self.assertLess(actualizar.index('\nbash cambia_postgres.sh\n'),
                        actualizar.index('\nbash rehace_indices.sh --si-cambia\n'))
        self.assertLess(actualizar.index('\nbash rehace_indices.sh --si-cambia\n'),
                        actualizar.index('python manage.py migrate --noinput'))


def bloques_sql():
    """Los dos trozos de SQL de rehace_indices.sh: el de las intercalaciones y el de amcheck."""
    return re.findall(r"psql_base <<'SQL' \|\| return 1\n(.*?)\nSQL\n", SCRIPT.read_text(encoding='utf-8'), re.S)


class ElSqlEnPostgresql(TestCase):
    """El SQL de rehace_indices.sh en el PostgreSQL de las pruebas (amcheck es de PostgreSQL, pero crearlo pide
    superusuario: sin él, se salta). Un índice de expresión cuya función cambia lo que devuelve es lo mismo que un
    índice de lower() después de cambiar de glibc a musl: sus filas ya no dan lo que guarda."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.intercalaciones, cls.amcheck = bloques_sql()

    def setUp(self):
        with connection.cursor() as c:
            c.execute("select rolsuper from pg_roles where rolname = current_user")
            superusuario = c.fetchone()[0]
            c.execute("select count(*) from pg_available_extensions where name = 'amcheck'")
            hay_amcheck = c.fetchone()[0]
        if not (superusuario and hay_amcheck):
            self.skipTest('sin superusuario o sin amcheck en el PostgreSQL de las pruebas')
        self.avisos = []
        crudo = connection.connection
        manejador = lambda aviso: self.avisos.append(aviso.message_primary)  # noqa: E731
        crudo.add_notice_handler(manejador)
        self.addCleanup(crudo.remove_notice_handler, manejador)

    def ejecuta(self, sql):
        with connection.cursor() as c:
            c.execute(sql)

    def amcheck_instalado(self):
        with connection.cursor() as c:
            c.execute("select count(*) from pg_extension where extname = 'amcheck'")
            return c.fetchone()[0]

    def test_todo_bien(self):
        self.ejecuta(self.intercalaciones)
        self.assertIn('intercalaciones con la versión al día: 0', self.avisos)
        self.ejecuta(self.amcheck)
        [total] = [int(m.group(1)) for a in self.avisos
                   if (m := re.fullmatch(r'amcheck: (\d+) índices btree, todos bien \(con todas las filas de sus '
                                         r'tablas\)', a))]
        self.assertGreater(total, 100)
        self.assertFalse(self.amcheck_instalado())

    def test_un_indice_que_no_cuadra_con_sus_filas(self):
        # en plpgsql: una función en sql se copiaría dentro del índice (inline) y no se vería el cambio
        self.ejecuta("create function prueba_minusculas(text) returns text language plpgsql immutable "
                     "as 'begin return lower($1); end';"
                     "create table prueba_indices (nombre text);"
                     "create unique index prueba_indices_nombre on prueba_indices (prueba_minusculas(nombre));"
                     "insert into prueba_indices values ('Ⓐlmacén'), ('Otro');"
                     "create or replace function prueba_minusculas(text) returns text language plpgsql immutable "
                     "as 'begin return upper($1); end'")
        with self.assertRaisesRegex(DatabaseError, r'amcheck: 1 de los \d+ índices btree no están bien'):
            with transaction.atomic():
                self.ejecuta(self.amcheck)
        self.assertTrue([a for a in self.avisos if a.startswith('índice prueba_indices_nombre: ')], self.avisos)
        self.assertFalse(self.amcheck_instalado())
