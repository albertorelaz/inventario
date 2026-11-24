"""
El bastionado del servidor (docker/servidor/bastionado y docs/bastionado.md): que no lleva datos de ninguna organización,
que lo de cada una no va a git y lo que genera aplica_bastionado.sh con la configuración de ejemplo (--genera, sin root
ni cambiar nada). Que de verdad cierra lo que dice (el cortafuegos con Docker, el SSH, la vuelta atrás) se probó en un
Debian 13 con Docker simulado: lo cuenta docs/bastionado.md, «Cómo se ha probado».
"""
import ipaddress
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

RAIZ = Path(settings.BASE_DIR)
BASTIONADO = RAIZ / 'docker' / 'servidor' / 'bastionado'
EJEMPLO = BASTIONADO / 'bastionado.conf.ejemplo'
GUIA = RAIZ / 'docs' / 'bastionado.md'
# las direcciones que puede llevar lo que va a git: las de documentación (RFC 5737), las redes internas de Docker que ya
# usa daemon.json, las de 127.0.0.0/8 y los resolvedores públicos con los que comprueba_bastionado.sh prueba que no hay
# salida a internet
PERMITIDAS = [ipaddress.ip_network(r) for r in ('192.0.2.0/24', '198.51.100.0/24', '203.0.113.0/24', '10.254.0.0/16',
                                                '127.0.0.0/8', '0.0.0.0/32')]
PRUEBAS_INTERNET = {'1.1.1.1', '8.8.8.8', '9.9.9.9'}
IPV4 = re.compile(r'(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?:/\d{1,2})?(?![\d.])')


def direcciones(texto):
    for ip in IPV4.findall(texto):
        try:
            yield ipaddress.ip_address(ip)
        except ValueError:
            continue


@unittest.skipUnless(BASTIONADO.is_dir(), 'sin docker/servidor/bastionado')
class SinDatosDeNadie(SimpleTestCase):
    def test_solo_direcciones_de_documentacion(self):
        ficheros = [GUIA, *sorted(p for p in BASTIONADO.rglob('*') if p.is_file())]
        for fichero in ficheros:
            with self.subTest(fichero.relative_to(RAIZ)):
                for ip in direcciones(fichero.read_text(encoding='utf-8')):
                    self.assertTrue(any(ip in red for red in PERMITIDAS) or str(ip) in PRUEBAS_INTERNET,
                                    f'{ip} no es una dirección de documentación')

    def test_lo_de_cada_organizacion_no_va_a_git(self):
        ignorados = (RAIZ / '.gitignore').read_text(encoding='utf-8').splitlines()
        self.assertIn('bastionado.conf', ignorados)
        self.assertNotIn('bastionado.conf.ejemplo', ignorados)

    def test_el_ejemplo_tiene_todo_lo_que_lee_el_script(self):
        """Cada variable que comun.sh pone por defecto está explicada en el ejemplo."""
        comun = (BASTIONADO / 'comun.sh').read_text(encoding='utf-8')
        defecto = comun.split('carga_conf() {', 1)[1].split('. "$CONF"', 1)[0]
        variables = set(re.findall(r'\b([A-Z][A-Z0-9_]+)=', defecto))
        ejemplo = set(re.findall(r'(?m)^([A-Z][A-Z0-9_]+)=', EJEMPLO.read_text(encoding='utf-8')))
        self.assertGreater(len(variables), 30)
        self.assertEqual(sorted(variables - ejemplo), [])


@unittest.skipUnless(shutil.which('bash') and BASTIONADO.is_dir(), 'sin bash')
class Genera(SimpleTestCase):
    """aplica_bastionado.sh --genera con la configuración de ejemplo: solo escribe en una carpeta."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.carpeta = tempfile.mkdtemp(prefix='bastionado-')
        entorno = {**os.environ, 'BASTIONADO_CONF': str(EJEMPLO)}
        cls.resultado = subprocess.run(['bash', str(BASTIONADO / 'aplica_bastionado.sh'), '--genera', cls.carpeta],
                                       capture_output=True, text=True, env=entorno)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.carpeta, ignore_errors=True)
        super().tearDownClass()

    def lee(self, ruta):
        return (Path(self.carpeta) / ruta.lstrip('/')).read_text(encoding='utf-8')

    def test_genera_sin_errores(self):
        self.assertEqual(self.resultado.returncode, 0, self.resultado.stderr)
        for ruta in ('/etc/bastionado/cortafuegos-a-prueba.nft', '/etc/ssh/sshd_config.d/01-bastionado.conf',
                     '/etc/sudoers.d/90-bastionado', '/etc/docker/daemon.json', '/srv/inventario/compose.override.yaml',
                     '/etc/audit/rules.d/50-bastionado.rules', '/etc/sysctl.d/90-bastionado.conf'):
            with self.subTest(ruta):
                self.assertNotRegex(self.lee(ruta), r'@[A-Z_]+@')

    def test_el_cortafuegos_cierra_todo_y_no_toca_lo_de_docker(self):
        nft = self.lee('/etc/bastionado/cortafuegos-a-prueba.nft')
        sin_comentarios = re.sub(r'(?m)^\s*#.*$', '', nft)
        self.assertNotIn('flush ruleset', sin_comentarios)
        self.assertIn('delete table inet bastionado', sin_comentarios)
        self.assertEqual(sin_comentarios.count('policy drop'), 3)
        for linea in ('type filter hook input priority filter - 10; policy drop;',
                      'type filter hook output priority filter - 10; policy drop;',
                      'type filter hook forward priority filter - 10; policy drop;'):
            self.assertIn(linea, nft)
        # SSH solo desde la administración; la web, solo desde los usuarios y solo 80 y 443
        self.assertRegex(nft, r'set admin \{[^}]*elements = \{ 192\.0\.2\.16/28 \}')
        self.assertIn('ip saddr @admin tcp dport 22 ct state new accept', nft)
        self.assertRegex(nft, r'set puertos_web \{[^}]*elements = \{ 80, 443 \}')
        # solo sale la web (el tramo dinámico de sus dos redes); la base y el proxy, no
        self.assertRegex(nft, r'set contenedores_con_salida \{[^}]*elements = \{ 10\.254\.250\.64/26, '
                              r'10\.254\.250\.192/26 \}')
        salida_web = nft.split('chain salida_web {', 1)[1].split('}', 1)[0]
        self.assertNotIn('0.0.0.0/0', salida_web)
        # lo último de cada cadena: apuntarlo y tirarlo
        for cadena in ('entrada', 'salida', 'adelante'):
            cuerpo = nft.split(f'chain {cadena} {{', 1)[1].split('\n\t}', 1)[0].strip().splitlines()
            self.assertEqual(cuerpo[-1].strip(), 'counter drop', cadena)
            self.assertIn(f'log prefix "bastionado-{cadena}: "', cuerpo[-2])

    @unittest.skipUnless(shutil.which('nft') and hasattr(os, 'geteuid') and os.geteuid() == 0,
                         'nft -c necesita nft y root')
    def test_nft_lo_acepta(self):
        r = subprocess.run(['nft', '-c', '-f', str(Path(self.carpeta) / 'etc/bastionado/cortafuegos-a-prueba.nft')],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_ssh_solo_con_clave_y_sin_reenvios(self):
        ssh = self.lee('/etc/ssh/sshd_config.d/01-bastionado.conf')
        for linea in ('PermitRootLogin no', 'PasswordAuthentication no', 'KbdInteractiveAuthentication no',
                      'AuthenticationMethods publickey', 'AllowGroups sudo', 'DisableForwarding yes'):
            with self.subTest(linea):
                self.assertRegex(ssh, rf'(?m)^{linea}$')

    def test_sudo_siempre_con_contrasena(self):
        self.assertNotIn('NOPASSWD', self.lee('/etc/sudoers.d/90-bastionado'))

    def test_docker_y_los_contenedores(self):
        daemon = self.lee('/etc/docker/daemon.json')
        for clave in ('"icc": false', '"no-new-privileges": true', '"userland-proxy": false', '"live-restore": true',
                      '"log-driver": "journald"'):
            with self.subTest(clave):
                self.assertIn(clave, daemon)
        # sin «/» en la etiqueta: rsyslog corta ahí el nombre del programa y en el syslog interno solo saldría «docker»
        self.assertIn('"tag": "docker-{{.Name}}"', daemon)
        override = self.lee('/srv/inventario/compose.override.yaml')
        self.assertEqual(override.count('mem_limit:'), 5)
        self.assertEqual(override.count('pids_limit:'), 5)
        self.assertIn('user: "999:999"', override)
        self.assertIn('pull_policy: never', override)
        self.assertNotIn('privileged', override)
        self.assertNotIn('docker.sock', override)

    def test_la_base_sin_ningun_permiso(self):
        """compose.yaml le da a la base los permisos de su arranque como root (cap_add); docker compose suma los del
        override, así que con el usuario 999 los quita con !reset: CapBnd 0."""
        override = self.lee('/srv/inventario/compose.override.yaml')
        db = override.split('\n  db:\n', 1)[1].split('\n  web:\n', 1)[0]
        self.assertIn('    cap_drop: [ALL]\n', db)
        self.assertIn('    cap_add: !reset []\n', db)
        self.assertIn('cap_add: [CHOWN, DAC_OVERRIDE, FOWNER, SETGID, SETUID]',
                      (RAIZ / 'docker' / 'servidor' / 'compose.yaml').read_text(encoding='utf-8'))

    @unittest.skipUnless(shutil.which('docker') and subprocess.run(['docker', 'compose', 'version'],
                                                                    capture_output=True, check=False).returncode == 0,
                         'sin docker compose')
    def test_docker_compose_no_le_deja_ningun_permiso_a_la_base(self):
        """Lo que arranca docker compose con compose.yaml y el override (sin arrancar nada: config)."""
        with tempfile.TemporaryDirectory() as carpeta:
            shutil.copy(RAIZ / 'docker' / 'servidor' / 'compose.yaml', carpeta)
            shutil.copy(Path(self.carpeta) / 'srv/inventario/compose.override.yaml', carpeta)
            Path(carpeta, '.env').write_text(
                'INVENTARIO_IMAGEN=ejemplo/app:1\nINVENTARIO_PROXY_IMAGEN=ejemplo/proxy:1\nINVENTARIO_BD_CLAVE=prueba\n'
                'COMPOSE_PROFILES=descubrimiento,redireccion\n')
            r = subprocess.run(['docker', 'compose', '-p', 'prueba-bastionado', 'config', '--format', 'json'],
                               capture_output=True, text=True, cwd=carpeta, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        servicios = json.loads(r.stdout)['services']
        self.assertEqual((servicios['db'].get('cap_add'), servicios['db']['cap_drop'], servicios['db']['user']),
                         (None, ['ALL'], '999:999'))
        self.assertEqual({nombre: s.get('cap_add') for nombre, s in servicios.items() if s.get('cap_add')},
                         {'descubrimiento': ['NET_RAW']})


@unittest.skipUnless(shutil.which('bash') and shutil.which('ps') and Path('/proc/self/environ').exists(),
                     'sin bash, ps o /proc')
class Ayudas(SimpleTestCase):
    """Las ayudas de comun.sh que fallaron al probar el bastionado en un Debian 13 con su Docker."""

    def bash(self, codigo, entorno=None):
        r = subprocess.run(['bash', '-c', f'set -euo pipefail; shopt -s lastpipe; . "{BASTIONADO}/comun.sh"; {codigo}'],
                           capture_output=True, text=True, env=entorno or os.environ)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_cliente_ssh_tambien_con_sudo(self):
        """sudo no pasa SSH_CONNECTION: la IP de la sesión se lee del entorno de los procesos de antes."""
        sesion = {**os.environ, 'SSH_CONNECTION': '192.0.2.20 50000 192.0.2.10 22'}
        # «; true»: que la shell de la «sesión» se quede (si no, bash hace exec y no queda nadie con SSH_CONNECTION)
        r = subprocess.run(['bash', '-c', f'env -u SSH_CONNECTION bash -c \'. "{BASTIONADO}/comun.sh"; cliente_ssh\'; true'],
                           capture_output=True, text=True, env=sesion)
        self.assertEqual(r.stdout.strip(), '192.0.2.20', r.stderr)
        sin_sesion = {k: v for k, v in os.environ.items() if k != 'SSH_CONNECTION'}
        self.assertEqual(self.bash('cliente_ssh', sin_sesion).strip(), '')

    def test_limpia_redes_viejas_sin_config_networks(self):
        """Las redes declaradas salen de «docker compose config» (el Compose de Debian no tiene --networks): se quita
        solo la que ya no está, y las de los volúmenes con el mismo nombre no cuentan."""
        salida = self.bash(r'''
docker() {
  case "$1 $2" in
    "compose config") printf 'name: inventario\nservices:\n  db:\n    networks:\n      datos: null\nnetworks:\n'
                      printf '  datos:\n    name: inventario_datos\n  frontal:\n    name: inventario_frontal\n'
                      printf 'volumes:\n  viejo:\n    name: inventario_viejo\n' ;;
    "network ls") printf 'inventario_default|default\ninventario_datos|datos\ninventario_frontal|frontal\n' ;;
    "network rm") return 0 ;;
  esac
}
limpia_redes_viejas .''')
        self.assertIn('la red inventario_default', salida)
        self.assertNotIn('inventario_datos', salida)
        self.assertNotIn('inventario_frontal', salida)
