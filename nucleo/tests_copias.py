"""
Las copias cifradas del servidor (docker/servidor: clave_copias.sh y copia_bd.sh), de verdad con gpg: un llavero
temporal, una contraseña de prueba y un docker falso que devuelve un volcado pequeño. Y descargar y cargar la
configuración (los Ajustes en JSON).
"""
import base64
import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import unquote

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from django.urls import reverse

from .ajustes import configuracion
from .models import Ajustes
from .pruebas import PruebaWeb

SERVIDOR = Path(settings.BASE_DIR) / 'docker' / 'servidor'
CONTRASENA = ' Prueba de copias 58 '         # los espacios de los lados también cuentan
VOLCADO = b'PGDMP\x01\x0f\x00volcado de prueba\x00\xff'


def socket_del_agente(llavero):
    """Dónde escucha el agente de gpg de ese llavero: dentro de él o, si existe /run/user/<uid> (el runner del
    pipeline), en /run/user/<uid>/gnupg/d.<huella de la ruta>, que no se va con el llavero si se mueve."""
    r = subprocess.run(['gpgconf', '--homedir', str(llavero), '--list-dirs', 'agent-socket'], capture_output=True,
                       text=True, check=True)
    return Path(unquote(r.stdout.strip()))


def vivo(pid):
    """El proceso sigue (un zombi ya no cuenta: solo espera a que lo recojan)."""
    try:
        return Path(f'/proc/{pid}/status').read_text().split('State:')[1].split()[0] != 'Z'
    except (OSError, IndexError):
        return False


def para_el_agente(llavero, que='gpg-agent'):
    """gpgconf --kill y esperar a que se vaya: el agente que se está parando aún tiene su socket, y un gpg que llega en
    ese momento se queda sin él (a veces, según la máquina)."""
    socket = socket_del_agente(llavero)
    # su pid, para esperar también a que acabe el proceso (no solo a que quite su socket)
    r = subprocess.run(['gpg-connect-agent', '--homedir', str(llavero), '--no-autostart', 'getinfo pid', '/bye'],
                       capture_output=True, text=True)
    pid = next((int(linea[2:]) for linea in r.stdout.splitlines() if linea[:2] == 'D ' and linea[2:].strip().isdigit()),
               None)
    subprocess.run(['gpgconf', '--homedir', str(llavero), '--kill', que], check=True)
    for _ in range(100):
        if not socket.exists() and (pid is None or not vivo(pid)):
            return
        time.sleep(0.05)
    raise AssertionError(f'el agente de gpg de {llavero} no se para')


@unittest.skipUnless(SERVIDOR.is_dir() and shutil.which('bash') and shutil.which('gpg'), 'sin docker/ o sin gpg')
class Copias(SimpleTestCase):
    def setUp(self):
        # en la carpeta temporal del sistema: el agente de gpg pone su socket en el llavero (108 caracteres como mucho)
        carpeta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        self.llavero, self.copias, self.volcado = carpeta / 'llavero', carpeta / 'copias', carpeta / 'volcado'
        # la carpeta de la clave pública para la web (en el servidor, clave-copias/ junto al script)
        self.publica = carpeta / 'clave-copias'
        self.volcado.write_bytes(VOLCADO)
        (carpeta / 'bin').mkdir()
        (carpeta / 'bin' / 'docker').write_text('#!/bin/sh\nexec cat "$VOLCADO"\n')
        (carpeta / 'bin' / 'docker').chmod(0o755)
        # DIR, de otra cosa: no la toca
        self.otra = carpeta / 'otra'
        self.entorno = {**os.environ, 'PATH': f'{carpeta / "bin"}:{os.environ["PATH"]}', 'LLAVERO': str(self.llavero),
                        'INVENTARIO_COPIAS_DIR': str(self.copias), 'DIR': str(self.otra), 'VOLCADO': str(self.volcado),
                        'CLAVE_PUBLICA': str(self.publica)}

    def lanza(self, script, entrada='', *argumentos):
        # con la umask de una sesión normal (022): lo que tiene que quedar solo para root lo dice el script
        anterior = os.umask(0o022)
        try:
            return subprocess.run(['bash', str(SERVIDOR / script), *argumentos], input=entrada, capture_output=True,
                                  text=True, env=self.entorno)
        finally:
            os.umask(anterior)

    def crea_la_clave(self):
        r = self.lanza('clave_copias.sh', f'{CONTRASENA}\n{CONTRASENA}\n')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def abre(self, copia, contrasena, llavero):
        """gpg --decrypt con esa contraseña. Luego se para su agente: que no se quede con ella para la siguiente."""
        r = subprocess.run(['gpg', '--homedir', str(llavero), '--batch', '--pinentry-mode', 'loopback',
                            '--passphrase-fd', '0', '--decrypt', str(copia)], input=contrasena.encode(),
                           capture_output=True)
        para_el_agente(llavero)
        return r

    def test_sin_clave_falla_sin_escribir_nada(self):
        r = self.lanza('copia_bd.sh')
        self.assertEqual(r.returncode, 1)
        self.assertIn('sudo bash /srv/inventario/clave_copias.sh', r.stdout)
        self.assertFalse(self.copias.exists())

    def test_la_clave_se_crea_una_vez(self):
        r = self.crea_la_clave()
        self.assertIn(f'{self.llavero}/clave-privada.asc', r.stdout)
        self.assertIn('Sin la contraseña y sin esa clave no se puede abrir ninguna copia', r.stdout)
        self.assertEqual(self.llavero.stat().st_mode & 0o777, 0o700)
        privada = (self.llavero / 'clave-privada.asc').read_text()
        self.assertEqual((self.llavero / 'clave-privada.asc').stat().st_mode & 0o777, 0o600)
        # a trozos: entero, con la pública de más abajo, gitleaks lo toma por una clave privada en el código
        self.assertIn('-----BEGIN PGP PRIVATE' + ' KEY BLOCK-----', privada)
        # otra vez: ya hay clave, no pide nada ni la cambia
        r = self.lanza('clave_copias.sh')
        self.assertEqual((r.returncode, r.stdout), (0, ''))
        self.assertEqual((self.llavero / 'clave-privada.asc').read_text(), privada)

    def test_no_deja_ningun_agente_de_gpg(self):
        """Ni al crear la clave ni al mirar si ya está (gpg arranca su agente solo): en el servidor no se queda en
        marcha, y en las pruebas no queda uno para la siguiente."""
        self.crea_la_clave()
        self.assertFalse(socket_del_agente(self.llavero).exists())
        self.assertEqual(self.lanza('clave_copias.sh').returncode, 0)
        self.assertFalse(socket_del_agente(self.llavero).exists())

    def test_un_agente_sin_su_carpeta_no_estorba(self):
        """Un agente de gpg que ya estaba con la ruta del llavero, pero no con su carpeta de claves privadas: el de un
        llavero que se ha movido (se perdió la clave, docs/guia/copias.md) cuando gpg pone los sockets en
        /run/user/<uid>/gnupg, donde no se van con el llavero (lo que pasaba en el runner de GitHub). La clave nueva iba
        a ese agente, que no tenía dónde escribirla: «agent_genkey failed: No such file or directory». clave_copias.sh
        lo para antes de crearla."""
        self.llavero.mkdir(mode=0o700)
        entorno = {**os.environ, 'GNUPGHOME': str(self.llavero)}
        subprocess.run(['gpg-connect-agent', '/bye'], env=entorno, check=True, capture_output=True)
        self.addCleanup(subprocess.run, ['gpgconf', '--homedir', str(self.llavero), '--kill', 'all'],
                        capture_output=True)
        self.assertTrue(socket_del_agente(self.llavero).exists())
        (self.llavero / 'private-keys-v1.d').rmdir()
        r = self.crea_la_clave()
        self.assertNotIn('agent_genkey failed', r.stderr)
        self.assertTrue((self.publica / 'clave-publica.asc').is_file())
        self.assertFalse(socket_del_agente(self.llavero).exists())

    def test_deja_la_publica_para_la_web(self):
        """La pública de ahora, en la carpeta que compose.yaml monta en la web (solo para leer): con ella cifra
        importacion/copia.py, y lo cifrado se abre con la contraseña. Cada vez, la de ahora (también si se pierde la
        clave y se crea otra)."""
        self.crea_la_clave()
        fichero = self.publica / 'clave-publica.asc'
        self.assertEqual(self.publica.stat().st_mode & 0o777, 0o755)
        self.assertEqual(fichero.stat().st_mode & 0o777, 0o644)
        publica = fichero.read_text()
        self.assertTrue(publica.startswith('-----BEGIN PGP PUBLIC KEY BLOCK-----'))
        self.assertNotIn('PRIVATE', publica)
        self.assertEqual(sorted(p.name for p in self.publica.iterdir()), ['clave-publica.asc'])
        # como copia.py: un llavero vacío de usar y tirar y --recipient-file
        cifrada, vacio = self.llavero.parent / 'cifrada.gpg', self.llavero.parent / 'vacio'
        vacio.mkdir(mode=0o700)
        subprocess.run(['gpg', '--homedir', str(vacio), '--batch', '--yes', '--no-tty', '--quiet', '--trust-model',
                        'always', '--recipient-file', str(fichero), '--output', str(cifrada), '--encrypt'],
                       input=VOLCADO, check=True, capture_output=True)
        para_el_agente(vacio, 'all')
        self.assertNotIn(b'volcado de prueba', cifrada.read_bytes())
        self.assertEqual(self.abre(cifrada, CONTRASENA, self.llavero).stdout, VOLCADO)
        # otra vez: la misma, sin tocarla; si falta, la vuelve a dejar
        antes = fichero.stat()
        r = self.lanza('clave_copias.sh')
        self.assertEqual((r.returncode, r.stdout), (0, ''))
        self.assertEqual((fichero.stat().st_ino, fichero.stat().st_mtime_ns), (antes.st_ino, antes.st_mtime_ns))
        fichero.unlink()
        self.assertEqual(self.lanza('clave_copias.sh').returncode, 0)
        self.assertEqual(fichero.read_text(), publica)
        # se ha perdido la clave (docs/guia/copias.md): la nueva sustituye a la de antes
        self.llavero.rename(self.llavero.with_name('perdida'))
        self.crea_la_clave()
        self.assertNotEqual(fichero.read_text(), publica)
        self.assertTrue(fichero.read_text().startswith('-----BEGIN PGP PUBLIC KEY BLOCK-----'))
        self.assertEqual(sorted(p.name for p in self.publica.iterdir()), ['clave-publica.asc'])

    def test_sin_clave_si_las_contrasenas_no_valen(self):
        for entrada, error in ((f'{CONTRASENA}\nPrueba-de-otra-61\n', 'No son iguales'),
                               ('corta\ncorta\n', 'menos de 10 caracteres'), ('', 'Hace falta un terminal')):
            with self.subTest(entrada=entrada):
                r = self.lanza('clave_copias.sh', entrada)
                self.assertEqual(r.returncode, 1)
                self.assertIn(error, r.stdout)
                self.assertEqual(self.lanza('copia_bd.sh').returncode, 1)
                self.assertFalse(self.publica.exists())

    def test_la_copia_va_cifrada_y_se_abre_con_la_contrasena(self):
        self.crea_la_clave()
        r = self.lanza('copia_bd.sh')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('Copia hecha', r.stdout)
        # la de antes de actualizar (actualizar.sh), donde se le dice
        aparte = self.llavero.parent / 'inventario_antes_actualizar.dump.gpg'
        self.assertEqual(self.lanza('copia_bd.sh', '', str(aparte)).returncode, 0)
        [copia] = self.copias.glob('inventario_*')
        self.assertRegex(copia.name, r'^inventario_\d{8}_\d{4}\.dump\.gpg$')
        self.assertFalse(self.otra.exists())
        # cuenta las de la carpeta en la que la deja (antes, con FICHERO, contaba las diarias)
        self.assertIn(f'copias guardadas en {self.copias}: 1', r.stdout)
        r = self.lanza('copia_bd.sh', '', str(aparte.with_name('otra_antes_actualizar.dump.gpg')))
        self.assertIn(f'copias guardadas en {aparte.parent}: 2', r.stdout)
        # solo para root (600), aunque se lance con otra umask (a mano, desde actualizar.sh)
        for fichero in (copia, aparte, self.copias / '.bloqueo'):
            self.assertEqual(fichero.stat().st_mode & 0o777, 0o600, fichero.name)
        self.assertEqual(self.copias.stat().st_mode & 0o777, 0o700)
        for fichero in (copia, aparte):
            with self.subTest(fichero.name):
                self.assertNotIn(b'volcado de prueba', fichero.read_bytes())
                mala = self.abre(fichero, CONTRASENA.strip(), self.llavero)
                self.assertEqual((mala.returncode, mala.stdout), (2, b''))
                self.assertEqual(self.abre(fichero, CONTRASENA, self.llavero).stdout, VOLCADO)
        # en un servidor nuevo, con la clave privada que se guardó fuera
        nuevo = self.llavero.parent / 'nuevo'
        nuevo.mkdir(mode=0o700)
        importa = subprocess.run(['gpg', '--homedir', str(nuevo), '--batch', '--import',
                                  str(self.llavero / 'clave-privada.asc')], check=True, capture_output=True, text=True)
        para_el_agente(nuevo)      # el que arrancó la importación
        mala = self.abre(copia, 'Prueba-de-otra-61', nuevo)
        self.assertEqual(mala.returncode, 2, mala.stderr.decode(errors='replace'))
        buena = self.abre(copia, CONTRASENA, nuevo)
        self.assertEqual(buena.stdout, VOLCADO, self.que_ve_gpg(nuevo, importa, mala, buena))

    def que_ve_gpg(self, llavero, *salidas):
        """Si no se abre la copia, todo lo que ayuda a ver por qué (en el runner de GitHub no se reproduce): lo que
        dijo gpg, cómo quedó guardada la clave privada (formato, sin la clave) y dónde está el socket del agente."""
        lineas = [getattr(r, 'stderr', '') if isinstance(r.stderr, str) else r.stderr.decode(errors='replace')
                  for r in salidas]
        for fichero in sorted((llavero / 'private-keys-v1.d').glob('*')):
            lineas.append(f'{fichero.name}: {fichero.read_bytes()[:60]!r} ({fichero.stat().st_size} bytes)')
        for orden in (['gpg', '--homedir', str(llavero), '-K', '--with-keygrip'],
                      ['gpgconf', '--homedir', str(llavero), '--list-dirs'],
                      ['gpg-connect-agent', '--homedir', str(llavero), '--no-autostart', 'getinfo version', '/bye']):
            r = subprocess.run(orden, capture_output=True, text=True)
            lineas.append(f'$ {" ".join(orden[:1] + orden[3:])}\n{r.stdout}{r.stderr}')
        # con qué contraseña quedó la clave importada (en el runner, «Bad passphrase» con la buena)
        copia = next(iter(sorted(self.copias.glob('*.gpg'))), None)
        for prueba in ('', CONTRASENA.strip(), CONTRASENA + '\n', CONTRASENA):
            if copia:
                r = subprocess.run(['gpg', '--homedir', str(llavero), '--batch', '--pinentry-mode', 'loopback',
                                    '--passphrase-fd', '0', '--decrypt', str(copia)], input=prueba.encode(),
                                   capture_output=True)
                para_el_agente(llavero)
                lineas.append(f'con {prueba!r}: salida {r.returncode}, {len(r.stdout)} bytes')
        for orden in (['gpg', '--list-packets', str(self.llavero / 'clave-privada.asc')], ['gpg', '--version'],
                      ['gpg-agent', '--version']):
            r = subprocess.run(orden, capture_output=True, text=True)
            lineas.append(f'$ {" ".join(orden[:2])}\n' + '\n'.join(r.stdout.splitlines()[:14]))
        lineas.append(f'env: { {k: v for k, v in os.environ.items() if "GPG" in k or "GNUPG" in k or k in ("LANG", "LC_ALL", "XDG_RUNTIME_DIR")} }')
        return '\n'.join(lineas)

    def test_vacia_o_fallida_no_deja_nada(self):
        self.crea_la_clave()
        for volcado in (b'', b'error: service "db" is not running\n', None):     # None: el docker falso falla
            with self.subTest(volcado=volcado):
                self.volcado.unlink(missing_ok=True)
                if volcado is not None:
                    self.volcado.write_bytes(volcado)
                r = self.lanza('copia_bd.sh')
                self.assertEqual(r.returncode, 1)
                self.assertIn('La copia ha fallado o ha salido vacía', r.stdout)
                self.assertEqual(list(self.copias.glob('inventario_*')), [])

    def test_una_copia_cada_vez(self):
        self.crea_la_clave()
        self.copias.mkdir()
        with open(self.copias / '.bloqueo', 'w') as bloqueo:
            fcntl.flock(bloqueo, fcntl.LOCK_EX)         # otra copia en marcha
            segunda = subprocess.Popen(['bash', str(SERVIDOR / 'copia_bd.sh')], env=self.entorno,
                                       stdout=subprocess.DEVNULL)
            with self.assertRaises(subprocess.TimeoutExpired):
                segunda.wait(timeout=1)
            self.assertEqual(list(self.copias.glob('inventario_*')), [])
        self.assertEqual(segunda.wait(timeout=30), 0)
        self.assertEqual(len(list(self.copias.glob('inventario_*.dump.gpg'))), 1)


@unittest.skipUnless(SERVIDOR.is_dir() and shutil.which('bash'), 'sin docker/ o sin bash')
class SinGpg(SimpleTestCase):
    """Un servidor sin gpg (Debian no lo trae siempre; sin internet no se instala en el momento): clave_copias.sh y
    copia_bd.sh lo dicen antes de pedir la contraseña o de hacer nada."""

    def test_lo_dicen_sin_pedir_la_contrasena(self):
        from .tests_servidor import path_sin
        carpeta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        entorno = {**os.environ, 'PATH': path_sin(carpeta / 'bin', 'gpg', 'gpg-agent'),
                   'LLAVERO': str(carpeta / 'llavero'), 'INVENTARIO_COPIAS_DIR': str(carpeta / 'copias'),
                   'CLAVE_PUBLICA': str(carpeta / 'clave-copias')}
        for script, hecho in (('clave_copias.sh', 'No se ha creado la clave.'),
                              ('copia_bd.sh', 'No se ha hecho la copia.')):
            with self.subTest(script):
                r = subprocess.run([shutil.which('bash'), str(SERVIDOR / script)], input=f'{CONTRASENA}\n' * 2,
                                   capture_output=True, text=True, env=entorno)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('Falta gpg en el servidor: apt-get install gnupg', r.stdout)
                self.assertIn(hecho, r.stdout)
                self.assertNotIn('Contraseña', r.stdout + r.stderr)
                self.assertEqual(sorted(p.name for p in carpeta.iterdir()), ['bin'])


PNG = b'\x89PNG\r\n\x1a\n' + bytes(40)


class Configuracion(PruebaWeb):
    def carga(self, contenido):
        fichero = SimpleUploadedFile('configuracion.json', contenido, 'application/json')
        return self.client.post(reverse('nucleo:cargar_configuracion'), {'configuracion': fichero}, follow=True)

    def test_solo_quien_cambia_los_ajustes(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.assertEqual(self.client.get(reverse('nucleo:descargar_configuracion')).status_code, 403)
        self.assertEqual(self.carga(b'{"nombre": "Otra"}').status_code, 403)
        self.assertEqual(Ajustes.actuales().nombre, '')

    def test_ida_y_vuelta(self):
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(
            nombre='Organización de prueba', pie='Informática', usa_vrf=True, horas_apagada=48,
            frecuencia_puertos=24, puertos_escaner='22, 443', logo=PNG, logo_nombre='logo.png')
        antes = configuracion(Ajustes.actuales())
        self.assertContains(self.abre(reverse('nucleo:ajustes')), 'Descargar la configuración')
        r = self.abre(reverse('nucleo:descargar_configuracion'))
        self.assertEqual(r['Content-Disposition'], 'attachment; filename="configuracion.json"')
        descargada = json.loads(r.content)
        self.assertEqual(descargada, antes)
        self.assertEqual(base64.b64decode(descargada['logo']), PNG)
        Ajustes.objects.all().delete()
        self.assertContains(self.carga(r.content), 'Configuración cargada.')
        self.assertEqual(configuracion(Ajustes.actuales()), antes)
        # con «"logo": null», se quita
        self.carga(json.dumps({'logo': None}).encode())
        self.assertFalse(Ajustes.actuales().tiene_logo)

    def test_lo_que_no_vale_no_cambia_nada(self):
        antes = configuracion(Ajustes.actuales())
        for contenido, error in (
                (b'no es json', 'no es un fichero de configuración'),
                (b'["nombre"]', 'no es un fichero de configuración'),
                (json.dumps({'pie': 'x' * 512 * 1024}).encode(), 'de 512 KB o menos'),
                (b'{"nombre": "Otra", "clave": 1, "id_instalacion": 2}', 'no sé qué es clave, id_instalacion.'),
                (b'{"horas_apagada": 0}', 'horas_apagada: '),
                (b'{"nombre": "Otra", "horas_apagada": 0}', 'horas_apagada: '),     # tampoco cambia el bueno
                (b'[' * 100000 + b']' * 100000, 'no es un fichero de configuración'),
                (b'{"nombre": ["a", "b"], "usa_vrf": "no"}', 'nombre, usa_vrf: no es del tipo'),
                (b'{"horas_apagada": true, "logo_nombre": null}', 'horas_apagada, logo_nombre: no es del tipo'),
                (b'{"logo": 1}', 'logo: no es del tipo'),
                (b'{"frecuencia_puertos": 5}', 'frecuencia_puertos: '),
                (b'{"logo": "no es base64"}', 'no es un fichero de configuración'),
                (json.dumps({'logo': base64.b64encode(b'<svg></svg>').decode()}).encode(), 'PNG, JPEG o WebP')):
            with self.subTest(contenido=contenido[:40]):
                r = self.carga(contenido)
                self.assertContains(r, 'No se ha cargado la configuración: ')
                self.assertContains(r, error)
                self.assertEqual(configuracion(Ajustes.actuales()), antes)
