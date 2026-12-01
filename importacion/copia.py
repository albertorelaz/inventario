"""
La copia cifrada de la base que hace la aplicación antes de sobrescribir el inventario con un Excel («Sobrescribir»,
en la página de importar y en importa_global --sobrescribir). Es como las de docker/servidor/copia_bd.sh: un pg_dump
-Fc de toda la base (con las cuentas, los Ajustes y el historial) cifrado con gpg para la clave de las copias
(clave_copias.sh), así que solo se abre con su clave privada y su contraseña, y se restaura igual (docs/guia/copias.md).

La aplicación necesita, en su servidor (en Docker, en el contenedor tareas, que es el que sobrescribe desde la página,
y en el web, donde se lanza importa_global --sobrescribir y la página avisa de lo que falta):
- pg_dump (de la misma versión que PostgreSQL, o más nueva) y gpg;
- INVENTARIO_COPIAS_CLAVE_PUBLICA: el fichero con la clave pública de las copias (`gpg --armor --export 'Copias del
  inventario'`), que pueda leer. Con la pública solo se cifra: la privada no hace falta (ni debe estar) ahí;
- INVENTARIO_COPIAS_CARPETA: la carpeta donde deja la copia, en la que pueda escribir.
En Docker ya está todo: la imagen lleva pg_dump (el 17, como la base) y gpg, y docker/servidor/compose.yaml pone las
dos variables y monta sus carpetas en los dos, clave-copias/ (solo para leer: la pública la deja ahí clave_copias.sh)
y copias/ (la única en la que escriben), que prepara actualizar.sh.

Si falta algo, o la copia falla o sale vacía, lanza SinCopia con el porqué: quien sobrescribe no sigue (y no se borra
nada). Como en copia_bd.sh, se cifra según sale de pg_dump (en el disco no queda nada en claro), tiene que empezar por
PGDMP y, hasta que está entera, se llama .parcial. Si el proceso muere a media copia, el .parcial se queda: lo borra el
proceso de tareas (manage.py atiende_tareas) al arrancar, cuando ya tiene más de un día.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.utils import timezone

CLAVE = 'INVENTARIO_COPIAS_CLAVE_PUBLICA'
CARPETA = 'INVENTARIO_COPIAS_CARPETA'
INICIO = b'PGDMP'           # el principio de un pg_dump -Fc


class SinCopia(Exception):
    """No se ha podido hacer la copia cifrada: el texto dice por qué (para quien administra el servidor)."""


def falta():
    """Lo que le falta a este servidor para hacer la copia (un texto), o '' si tiene todo. No la hace."""
    clave, carpeta = getattr(settings, CLAVE, ''), getattr(settings, CARPETA, '')
    if not clave:
        return f'falta {CLAVE} en el .env (el fichero con la clave pública de las copias)'
    if not os.path.isfile(clave) or not os.access(clave, os.R_OK):
        return f'no se puede leer la clave pública de las copias ({clave}, {CLAVE})'
    if not carpeta:
        return f'falta {CARPETA} en el .env (la carpeta donde la aplicación deja la copia)'
    if not os.path.isdir(carpeta) or not os.access(carpeta, os.W_OK | os.X_OK):
        return f'no se puede escribir en la carpeta de las copias ({carpeta}, {CARPETA})'
    for programa in ('pg_dump', 'gpg'):
        if shutil.which(programa) is None:
            return f'falta {programa} en el servidor de la aplicación'
    return ''


def _pg_dump():
    """La orden de pg_dump para la base de la aplicación y su entorno (la contraseña, por PGPASSWORD: no sale en la
    lista de procesos)."""
    bd = connection.settings_dict
    orden = ['pg_dump', '-Fc', '--no-password', '--dbname', bd['NAME']]
    for opcion, valor in (('--host', bd.get('HOST')), ('--port', bd.get('PORT')), ('--username', bd.get('USER'))):
        if valor:
            orden += [opcion, str(valor)]
    entorno = {**os.environ, 'PGPASSWORD': bd.get('PASSWORD') or ''}
    return orden, entorno


def _ultima_linea(fichero):
    fichero.seek(0)
    lineas = [x.strip() for x in fichero.read().decode('utf-8', 'replace').splitlines() if x.strip()]
    return lineas[-1] if lineas else ''


def haz(nombre='antes_de_sobrescribir'):
    """Hace la copia cifrada de la base ahora y devuelve su fichero (Path): inventario_<nombre>_<aaaammdd_hhmmss>
    .dump.gpg en INVENTARIO_COPIAS_CARPETA. pg_dump va por su propia conexión: copia lo que ya está guardado (no lo
    que la transacción de quien la llama aún no ha guardado). Si no se puede, SinCopia."""
    if motivo := falta():
        raise SinCopia(motivo)
    carpeta, marca = Path(getattr(settings, CARPETA)), f'{timezone.localtime():%Y%m%d_%H%M%S}'
    fichero, n = carpeta / f'inventario_{nombre}_{marca}.dump.gpg', 2
    while fichero.exists() or fichero.with_name(fichero.name + '.parcial').exists():      # dos en el mismo segundo
        fichero, n = carpeta / f'inventario_{nombre}_{marca}_{n}.dump.gpg', n + 1
    parcial = fichero.with_name(fichero.name + '.parcial')
    orden, entorno = _pg_dump()
    # el llavero de gpg, vacío y de usar y tirar (con --recipient-file no se importa nada en él); en la carpeta
    # temporal del sistema, con su ruta corta
    with (tempfile.TemporaryDirectory(prefix='inventario-gpg-') as llavero, tempfile.TemporaryFile() as err_dump,
          tempfile.TemporaryFile() as err_gpg):
        gpg = subprocess.Popen(['gpg', '--homedir', llavero, '--batch', '--yes', '--no-tty', '--quiet',
                                '--trust-model', 'always', '--recipient-file', getattr(settings, CLAVE),
                                '--output', str(parcial), '--encrypt'],
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_gpg)
        try:
            dump = subprocess.Popen(orden, stdout=subprocess.PIPE, stderr=err_dump, env=entorno)
        except OSError as e:
            gpg.kill()
            gpg.wait()
            parcial.unlink(missing_ok=True)
            raise SinCopia(f'no se puede lanzar pg_dump: {e}') from None
        inicio, roto = b'', ''
        try:
            inicio = dump.stdout.read(len(INICIO))
            if inicio == INICIO:
                gpg.stdin.write(inicio)
                shutil.copyfileobj(dump.stdout, gpg.stdin, 1024 * 1024)
        except OSError as e:            # gpg se ha parado (la tubería rota)
            roto = str(e)
        finally:
            dump.stdout.close()
            if inicio != INICIO:
                gpg.kill()
            try:
                gpg.stdin.close()
            except OSError:
                pass
            codigo_dump, codigo_gpg = dump.wait(), gpg.wait()
        # que no quede ningún programa de gpg con el llavero (con el cifrado no arranca ninguno; por si acaso)
        subprocess.run(['gpgconf', '--homedir', llavero, '--kill', 'all'], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)
        if codigo_dump != 0 or inicio != INICIO:
            parcial.unlink(missing_ok=True)
            raise SinCopia('pg_dump ha fallado o ha salido vacío' + (f': {m}' if (m := _ultima_linea(err_dump)) else ''))
        if codigo_gpg != 0 or roto or not parcial.is_file() or parcial.stat().st_size == 0:
            parcial.unlink(missing_ok=True)
            raise SinCopia('gpg no ha podido cifrar la copia' + (f': {m}' if (m := _ultima_linea(err_gpg) or roto)
                                                                  else ''))
    parcial.chmod(0o600)
    parcial.replace(fichero)
    return fichero
