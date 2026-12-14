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

# docker de mentira: el contenedor de la base (su imagen, si está en marcha), su volumen, lo apuntado en ella (su
# comentario) y cuántas intercalaciones tiene de otra versión de ICU, las imágenes que hay (nombre → id) y lo que tiene
# cada una (su libc y su versión de PostgreSQL), los servicios en marcha y con qué imagen falla cada paso, en el JSON
# de $DOCKER_ESTADO; apunta cada llamada en $REGISTRO (las de psql, con lo que hacen: estado, apunta, REINDEX,
# intercalaciones o amcheck)
DOCKER = r'''#!{python}
import json, os, re, sys
args = sys.argv[1:]
RUTA = os.environ['DOCKER_ESTADO']
e = json.load(open(RUTA, encoding='utf-8'))
linea = ' '.join(args)
if args[:3] == ['compose', 'exec', '-T']:
    sql = ' '.join(args[args.index('-c') + 1:]) if '-c' in args else sys.stdin.read()
    apunta = re.fullmatch(r"COMMENT ON DATABASE inventario IS (?:'índices: (.*)'|NULL)", sql)
    linea = 'psql ' + ('amcheck' if 'bt_index_check' in sql else 'intercalaciones' if 'REFRESH VERSION' in sql
                       else 'estado' if 'shobj_description' in sql
                       else f'apunta {apunta.group(1) or ""}'.strip() if apunta else sql)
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
if args[:2] == ['volume', 'ls']:
    filtros = {f"label=com.docker.compose.project={e['proyecto']}", 'label=com.docker.compose.volume=postgres'}
    sale(0, e['volumen'] if filtros <= set(args) else '')
if args[:3] == ['inspect', '--format', '{{.Image}}'] and args[3] == e['contenedor']:
    sale(0, e['en_marcha_con'])
if args[:2] == ['image', 'inspect']:
    imagen = args[-1]
    if imagen not in e['ids']:
        sale(1)
    sale(0, e['ids'][imagen] if '--format' in args else '[{}]')
if args[:2] == ['run', '--rm'] and '--entrypoint' in args:
    programa, imagen = args[args.index('--entrypoint') + 1:args.index('--entrypoint') + 3]
    if programa == 'postgres':
        sale(0, f"postgres (PostgreSQL) {e['version'].get(imagen, 19)}.1")
    sale(0, e['libc'].get(imagen, ''))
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
    # la base, con la imagen del .env (o la de INVENTARIO_BD_IMAGEN, un id): docker compose rehace su contenedor, o lo
    # crea si no estaba
    e['contenedor'] = e['contenedor'] or 'c0ffee'
    e['en_marcha_con'] = os.environ.get('INVENTARIO_BD_IMAGEN') or e['ids'][e['imagen']]
    e['servicios'] += [] if 'db' in e['servicios'] else ['db']
    sale(1 if e['en_marcha_con'] in e.get('no_arranca_con', []) else 0)
if linea.startswith('psql '):
    que = linea.split()[1].replace('REINDEX', 'reindex')
    if e['en_marcha_con'] in e.get(f'{que}_falla_con', []):
        print(f'ERROR:  {que} falla con {e["en_marcha_con"]}', file=sys.stderr)
        sale(3)
    if que == 'estado':
        sale(0, f"{e['marca']}|{e['desfasadas']}")
    if que == 'apunta':
        e['marca'] = f"índices: {linea[len('psql apunta '):]}" if linea != 'psql apunta' else ''
    if que == 'intercalaciones':
        e['desfasadas'] = 0
    sale()
print('docker de mentira: no sé qué hacer con', args, file=sys.stderr)
sale(3)
'''


@unittest.skipUnless(shutil.which('bash'), 'sin bash')
class RehaceIndices(SimpleTestCase):
    """rehace_indices.sh copiado a una carpeta de instalación, con comprueba_imagen.sh y copia_bd.sh de mentira y el
    docker de arriba. La base, en marcha con la imagen de Debian y sin nada apuntado; la del .env, la de Alpine."""
    IMAGEN = 'ghcr.io/ejemplo/inventario/db:v2'
    TODOS = ['db', 'web', 'tareas', 'lecturas', 'descubrimiento', 'proxy', 'redireccion']
    ESCRIBEN = 'web tareas lecturas descubrimiento'
    MUSL = 'musl 1.2.6 ICU 78'
    GLIBC = 'glibc 2.41 ICU 76'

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
             'volumen': 'inventario-prueba_postgres', 'marca': '', 'desfasadas': 0,
             'imagen': self.IMAGEN, 'ids': {self.IMAGEN: 'sha256:alpine'},
             'libc': {'sha256:debian': LIBC['debian'], self.IMAGEN: LIBC['alpine'], 'sha256:alpine': LIBC['alpine']},
             'version': {}, 'servicios': list(self.TODOS), **estado}
        self.estado.write_text(json.dumps(e))
        self.registro.unlink(missing_ok=True)
        r = subprocess.run(['bash', str(self.aqui / 'rehace_indices.sh'), *opciones], capture_output=True, text=True,
                           env={**os.environ, 'PATH': f'{self.carpeta / "bin"}:{os.environ["PATH"]}',
                                'REGISTRO': str(self.registro), 'DOCKER_ESTADO': str(self.estado),
                                'COPIAS': str(self.copias)}, cwd=self.carpeta)
        self.assertNotIn('docker de mentira', r.stderr)
        return r, json.loads(self.estado.read_text())

    def cambian(self):
        """Las llamadas que paran, arrancan o tocan la base, en orden (no las que solo la leen)."""
        lineas = self.registro.read_text().splitlines() if self.registro.exists() else []
        return [c for c in lineas
                if re.match(r'(INVENTARIO_BD_IMAGEN=\S+ )?compose (stop|start|up)|psql (?!estado$)|copia_bd', c)]

    def sin_la_copia(self, cambian):
        """La copia cifrada, la primera (en COPIAS, con el nombre de la carpeta): las demás llamadas, después."""
        copia, *resto = cambian
        self.assertRegex(copia, rf'^copia_bd\.sh {re.escape(str(self.copias))}/inventario-prueba_antes_rehacer_indices_'
                                r'\d{8}_\d{6}\.dump\.gpg$')
        self.assertEqual(self.copias.stat().st_mode & 0o777, 0o700)
        return resto

    def rehace(self, antes='', libc=MUSL, arranca=True):
        return [*([f'{antes}compose up -d --wait db'] if arranca else []), 'psql REINDEX DATABASE inventario',
                'psql intercalaciones', 'psql amcheck', f'psql apunta {libc}'.strip()]

    def test_de_debian_a_alpine_desde_actualizar(self):
        """--si-cambia (actualizar.sh, paso 5): la libc y el ICU de las dos imágenes no son los mismos. La copia, para
        lo que escribe en la base (no la base, el proxy ni la redirección), apunta que los índices están a medio
        rehacer, arranca la base con la imagen del .env sobre el mismo volumen, REINDEX, intercalaciones al día, amcheck
        y apunta con qué están hechos. Lo parado lo arranca actualizar.sh."""
        r, e = self.lanza('--si-cambia')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f'la base pasa de {self.GLIBC} a {self.MUSL}: se rehacen sus índices', r.stdout)
        self.assertEqual(self.sin_la_copia(self.cambian()), [f'compose stop {self.ESCRIBEN}',
                                                             'psql apunta a medio rehacer', *self.rehace()])
        self.assertEqual(e['servicios'], ['db', 'proxy', 'redireccion'])
        self.assertEqual(e['en_marcha_con'], 'sha256:alpine')
        self.assertEqual(e['marca'], f'índices: {self.MUSL}')
        self.assertIn('Hecho: índices rehechos y comprobados con amcheck, todos bien.', r.stdout)
        # y al volver, igual: lo apuntado (Alpine) no es lo de la imagen del .env (Debian)
        r, e = self.lanza('--si-cambia', en_marcha_con='sha256:alpine', marca=f'índices: {self.MUSL}',
                          ids={self.IMAGEN: 'sha256:debian'},
                          libc={'sha256:alpine': LIBC['alpine'], self.IMAGEN: LIBC['debian']})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f'la base pasa de {self.MUSL} a {self.GLIBC}: se rehacen sus índices', r.stdout)
        self.assertEqual(e['marca'], f'índices: {self.GLIBC}')

    def test_si_no_cambia_no_hace_nada(self):
        """Sin base todavía (primera instalación), con lo apuntado igual a lo de la imagen del .env, sin nada apuntado y
        la misma imagen o con otra de la misma libc y el mismo ICU (una con los parches del día), o recién pasada a otra
        versión de PostgreSQL (cambia_postgres.sh, que la carga con la imagen nueva): ni para ni toca nada."""
        for estado, dice in (({'contenedor': '', 'volumen': ''}, 'no hay base todavía (primera instalación)'),
                             ({'marca': f'índices: {self.MUSL}'},
                              f'sus índices ya están rehechos y comprobados con {self.MUSL}'),
                             ({'en_marcha_con': 'sha256:alpine'}, 'la imagen de la base no cambia'),
                             ({'libc': {'sha256:debian': LIBC['debian'], self.IMAGEN: LIBC['debian']}},
                              f'la imagen nueva de la base tiene la misma libc y el mismo ICU ({self.GLIBC})'),
                             ({'version': {'sha256:debian': 17}},
                              'la base acaba de pasar de PostgreSQL 17 a 19 (cambia_postgres.sh)')):
            with self.subTest(dice):
                r, e = self.lanza('--si-cambia', **estado)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(dice, r.stdout)
                self.assertEqual(self.cambian(), [])
                self.assertEqual(e['servicios'], self.TODOS)

    def test_si_no_sabe_cuales_son_los_rehace(self):
        """Si no puede leer la libc de las imágenes, mejor rehacerlos: no se pierde nada. Lo apuntado, nada."""
        r, e = self.lanza('--si-cambia', libc={})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('la base pasa de ? a ?: se rehacen sus índices', r.stdout)
        self.assertEqual(self.cambian()[-5:], self.rehace(libc=''))
        self.assertEqual(e['marca'], '')

    def test_sin_contenedor_la_arranca_con_la_del_env(self):
        """Sin el contenedor de la base (docker compose down) y con su volumen, no se sabe con qué imagen estaba: la
        arranca con la del .env y, si no tiene nada apuntado, los rehace (antes, la copia, que actualizar.sh no ha
        podido hacer). Si ya tiene apuntados los de esa imagen, nada más."""
        r, e = self.lanza('--si-cambia', contenedor='', servicios=[])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('no está el contenedor de la base (¿docker compose down?)', r.stdout)
        self.assertIn(f'no se sabe con qué libc se hicieron sus índices: se rehacen con {self.MUSL}', r.stdout)
        arranca, *resto = self.cambian()
        self.assertEqual(arranca, 'compose up -d --wait db')
        self.assertEqual(self.sin_la_copia(resto), ['psql apunta a medio rehacer', *self.rehace()])
        self.assertEqual(e['marca'], f'índices: {self.MUSL}')
        r, e = self.lanza('--si-cambia', contenedor='', servicios=[], marca=f'índices: {self.MUSL}')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f'sus índices ya están rehechos y comprobados con {self.MUSL}', r.stdout)
        self.assertEqual(self.cambian(), ['compose up -d --wait db'])

    def test_si_no_se_acabaron_de_rehacer_los_rehace(self):
        """Con la base ya en la imagen del .env, pero con los índices a medio rehacer (una vuelta cortada), apuntados
        con otra libc (vuelta a la de antes y después un docker compose up) o, sin nada apuntado, con intercalaciones de
        otra versión de ICU: los rehace."""
        for estado, dice in (({'marca': 'índices: a medio rehacer'},
                              f'sus índices se quedaron a medio rehacer (una vuelta anterior no acabó): se rehacen con '
                              f'{self.MUSL}'),
                             ({'marca': f'índices: {self.GLIBC}'},
                              f'la base pasa de {self.GLIBC} a {self.MUSL}: se rehacen sus índices'),
                             ({'desfasadas': 872},
                              f'PostgreSQL ve 872 intercalaciones de otra versión de ICU: se rehacen sus índices con '
                              f'{self.MUSL}')):
            with self.subTest(dice):
                r, e = self.lanza('--si-cambia', en_marcha_con='sha256:alpine', servicios=['db', 'proxy'], **estado)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(dice, r.stdout)
                self.assertEqual(self.sin_la_copia(self.cambian()), ['psql apunta a medio rehacer', *self.rehace()])
                self.assertEqual(e['marca'], f'índices: {self.MUSL}')

    def test_a_mano(self):
        """Sin opciones, siempre, con la base en marcha con la imagen del .env (no la cambia): primero la copia cifrada
        y al acabar vuelve a arrancar lo que ha parado."""
        r, e = self.lanza(en_marcha_con='sha256:alpine', marca=f'índices: {self.MUSL}')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.sin_la_copia(self.cambian()),
                         [f'compose stop {self.ESCRIBEN}', 'psql apunta a medio rehacer', *self.rehace(arranca=False),
                          f'compose start {self.ESCRIBEN}'])
        self.assertEqual(sorted(e['servicios']), sorted(self.TODOS))
        self.assertEqual(e['en_marcha_con'], 'sha256:alpine')
        self.assertEqual(e['marca'], f'índices: {self.MUSL}')

    def test_a_mano_sin_lo_que_hace_falta_no_toca_nada(self):
        """Sin la base en marcha no hay copia; con otra imagen que la del .env (la de una actualización a medias, o sin
        ella), cambiarla es cosa de actualizar.sh, que comprueba su huella y le pasa los datos: lo dice y no sigue. Una
        opción que no es (una errata), tampoco."""
        otra = f'La base no está en marcha con la imagen del .env ({self.IMAGEN}): para cambiarla, actualizar.sh'
        for opciones, estado, dice in (((), {'servicios': ['web', 'proxy']}, 'La base no está en marcha:'),
                                       ((), {}, otra),
                                       ((), {'en_marcha_con': 'sha256:alpine', 'ids': {}}, otra),
                                       (('--si-cambio',), {}, '«--si-cambio» no es una opción de rehace_indices.sh')):
            with self.subTest(dice):
                r, e = self.lanza(*opciones, **estado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(dice, r.stdout)
                self.assertIn('No se ha cambiado nada.', r.stdout)
                self.assertEqual(self.cambian(), [])

    def test_si_falla_vuelve_a_la_imagen_de_antes(self):
        """Si la base no arranca con la imagen nueva, o REINDEX o amcheck fallan con ella (dos nombres que con su libc
        son el mismo, por ejemplo), vuelve a la de antes (por su id), rehace y comprueba igual, apunta su libc, arranca
        lo parado y sale con 1: actualizar.sh no sigue, y la vez siguiente lo intenta otra vez."""
        for estado in ({'no_arranca_con': ['sha256:alpine']}, {'reindex_falla_con': ['sha256:alpine']},
                       {'amcheck_falla_con': ['sha256:alpine']}):
            with self.subTest(estado):
                r, e = self.lanza('--si-cambia', **estado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                cambian = self.cambian()
                vuelta = cambian.index('INVENTARIO_BD_IMAGEN=sha256:debian compose up -d --wait db')
                self.assertEqual(cambian[vuelta:], [*self.rehace('INVENTARIO_BD_IMAGEN=sha256:debian ', self.GLIBC),
                                                    f'compose start {self.ESCRIBEN}'])
                self.assertEqual(e['en_marcha_con'], 'sha256:debian')
                self.assertEqual(e['marca'], f'índices: {self.GLIBC}')
                self.assertEqual(sorted(e['servicios']), sorted(self.TODOS))
                self.assertIn('Vuelta a la imagen de antes (sha256:debian)', r.stdout)
                self.assertIn('La base sigue con la imagen de antes, bien, y lo que estaba en marcha, otra vez en '
                              'marcha.', r.stdout)
                self.assertIn('«could not create unique index … is duplicated»', r.stdout)

    def test_si_tampoco_con_la_de_antes_no_arranca_nada(self):
        """Si con la imagen de antes tampoco queda bien, si no hay imagen de antes a la que volver (sin contenedor) o si
        amcheck falla con la misma imagen (a mano), lo que escribe en la base se queda parado y los índices, a medio
        rehacer: hay que cargar la copia."""
        for opciones, estado in ((('--si-cambia',), {'reindex_falla_con': ['sha256:alpine', 'sha256:debian']}),
                                 (('--si-cambia',), {'contenedor': '', 'amcheck_falla_con': ['sha256:alpine']}),
                                 ((), {'en_marcha_con': 'sha256:alpine', 'amcheck_falla_con': ['sha256:alpine']})):
            with self.subTest(opciones=opciones, estado=estado):
                r, e = self.lanza(*opciones, **estado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('La base no ha quedado bien y lo que escribe en ella sigue parado: carga la copia de '
                              'antes de tocar nada', r.stdout)
                self.assertEqual(e['servicios'], ['db', 'proxy', 'redireccion'])
                self.assertEqual(e['marca'], 'índices: a medio rehacer')
                self.assertFalse([c for c in self.cambian() if c.startswith('compose start')])

    def test_si_reindex_falla_con_la_misma_imagen_vuelve_a_arrancar(self):
        """Si falla REINDEX sin haber cambiado de imagen (a mano, o sin contenedor), los datos siguen como estaban (y el
        índice que no ha podido rehacer, también): vuelve a arrancar lo que había parado y dice qué hacer si son dos
        nombres repetidos. Lo apuntado se queda a medio rehacer: la vez siguiente los rehace."""
        for opciones, estado in (((), {'en_marcha_con': 'sha256:alpine'}), (('--si-cambia',), {'contenedor': ''})):
            with self.subTest(opciones=opciones, estado=estado):
                r, e = self.lanza(*opciones, reindex_falla_con=['sha256:alpine'], **estado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('La base sigue como estaba (REINDEX no cambia los datos', r.stdout)
                self.assertIn('Si arriba dice «could not create unique index … is duplicated», con la libc de esta '
                              'imagen dos nombres', r.stdout)
                self.assertNotIn('Vuelta a la imagen de antes', r.stdout)
                self.assertEqual(self.cambian()[-1], f'compose start {self.ESCRIBEN}')
                self.assertEqual(sorted(e['servicios']), sorted(self.TODOS))
                self.assertEqual(e['marca'], 'índices: a medio rehacer')

    def test_lo_que_comprueba_amcheck(self):
        """Cada índice btree válido (no los de las tablas temporales), con todas las filas de su tabla y, en los
        únicos, que no haya repetidos; lo que encuentre, con el nombre del índice, y si no estaba amcheck, se quita."""
        texto = SCRIPT.read_text(encoding='utf-8')
        self.assertIn("EXECUTE format('SELECT %I.bt_index_check($1, heapallindexed => true, checkunique => $2)', "
                      "esquema)\n        USING i.indice, i.unico;", texto)
        # como superusuario, nada de public (es de la aplicación): solo lo de PostgreSQL, y amcheck en un esquema suyo
        self.assertIn("docker compose exec -T -e 'PGOPTIONS=-c search_path=pg_catalog,pg_temp' db \\\n"
                      '    psql -X -q -v ON_ERROR_STOP=1 -U "$USUARIO" -d "$BASE" "$@"', texto)
        self.assertEqual(len(re.findall(r'docker compose exec\b', texto)), 1)
        self.assertIn('CREATE SCHEMA rehace_indices_amcheck;\n    CREATE EXTENSION amcheck SCHEMA rehace_indices_amcheck;',
                      texto)
        self.assertIn('DROP EXTENSION amcheck;\n    DROP SCHEMA rehace_indices_amcheck;', texto)
        self.assertNotRegex(texto, r'CREATE EXTENSION amcheck;')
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
