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

from .tests_servidor import ancla, servicios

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
# una lista en una línea de un servicio de compose: «clave: [a, b]» o «clave: !reset []»
LISTA = re.compile(r'^([a-z_]+): (?:(![a-z]+) )?\[(.*)\]$')


def listas(lineas):
    """{clave: (etiqueta, [elementos])} de las listas de una línea entre las líneas de un servicio."""
    salida = {}
    for linea in lineas:
        if m := LISTA.match(linea):
            elementos = [e.strip().strip('"\'') for e in m[3].split(',') if e.strip()]
            salida[m[1]] = (m[2], elementos)
    return salida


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

    def test_el_aviso_del_ssh_sin_tildes(self):
        # el cliente ssh enseña el aviso (Banner) con escapes como «\303\251» si su terminal no está en UTF-8 (LANG=C,
        # muchas consolas de Windows): solo ASCII, para que se lea en cualquier puesto
        aviso = self.lee('/etc/ssh/bastionado-aviso.txt')
        self.assertTrue(aviso.strip())
        self.assertTrue(aviso.isascii(), aviso)
        self.assertRegex(self.lee('/etc/ssh/sshd_config.d/01-bastionado.conf'),
                         r'(?m)^Banner /etc/ssh/bastionado-aviso\.txt$')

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
        override, así que con el usuario 999 los quita con !reset: CapBnd 0. cap_drop: [ALL] y no-new-privileges ya
        los pone compose.yaml: el override no los repite (abajo)."""
        override = self.lee('/srv/inventario/compose.override.yaml')
        db = override.split('\n  db:\n', 1)[1].split('\n  web:\n', 1)[0]
        self.assertIn('    cap_add: !reset []\n', db)
        self.assertNotIn('cap_drop', db)
        self.assertNotIn('security_opt', db)
        base = servicios((RAIZ / 'docker' / 'servidor' / 'compose.yaml').read_text(encoding='utf-8'))['db']
        for linea in ('cap_add: [CHOWN, DAC_OVERRIDE, FOWNER, SETGID, SETUID]', 'cap_drop: [ALL]',
                      'security_opt: ["no-new-privileges:true"]'):
            self.assertIn(linea, base)

    def test_el_override_no_repite_nada_de_compose_yaml(self):
        """Docker Compose suma las listas de compose.yaml y del override (security_opt, cap_drop, tmpfs...) y el de
        Debian 13 (2.26, el del servidor) no deja que se repita nada en ellas: «services.db.security_opt array
        items[0,1] must be unique» y aplica_bastionado.sh se paraba en la parte compose, con Docker ya reiniciado. Las
        más nuevas no lo ven (quitan las repetidas), así que se mira aquí: las listas de una línea de cada servicio,
        con las de su ancla (x-app, x-proxy). Las que llevan !reset u !override sustituyen a las de compose.yaml, y
        command y test (el del healthcheck) se sustituyen siempre."""
        compose = (RAIZ / 'docker' / 'servidor' / 'compose.yaml').read_text(encoding='utf-8')
        base = servicios(compose)
        for nombre, lineas in servicios(self.lee('/srv/inventario/compose.override.yaml')).items():
            de_compose = list(base[nombre])
            for nombre_ancla in ('app', 'proxy'):
                if f'<<: *{nombre_ancla}' in de_compose:
                    de_compose += ancla(compose, nombre_ancla)
            antes = listas(de_compose)
            for clave, (etiqueta, elementos) in listas(lineas).items():
                if clave in ('command', 'entrypoint', 'test'):
                    continue
                with self.subTest(servicio=nombre, clave=clave):
                    self.assertEqual(len(elementos), len(set(elementos)))
                    if etiqueta in ('!reset', '!override'):
                        continue
                    self.assertEqual(sorted(set(elementos) & set(antes.get(clave, (None, []))[1])), [])

    def test_el_override_se_comprueba_antes_de_cambiar_nada(self):
        """aplica_bastionado.sh pasa el override nuevo por docker compose config (con el compose.yaml y el .env de la
        instalación) antes de la primera parte: si no lo acepta, para sin haber reiniciado Docker (antes se veía
        después, con los contenedores ya creados otra vez sin el override)."""
        aplica = (BASTIONADO / 'aplica_bastionado.sh').read_text(encoding='utf-8')
        principal = aplica.split('\nif [ "$MODO" = genera ]; then\n', 1)[1]
        self.assertLess(principal.index('comprueba_override'), principal.index('for parte in $PARTES'))
        funcion = aplica.split('comprueba_override() {', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('docker compose -f compose.yaml -f "$GEN$INVENTARIO_DIR/compose.override.yaml"', funcion)
        self.assertIn('config -q', funcion)
        self.assertIn('falla "docker compose no acepta el compose.override.yaml nuevo (no se ha cambiado nada)', funcion)

    def test_sin_root_no_se_llega_a_los_contenedores_tampoco_por_127(self):
        """Con «userland-proxy: false», lo que va a la base en 127.0.0.1:PUERTO_BD lo lleva Docker al contenedor con un
        DNAT en la salida, y el paquete sigue con «oif lo»: la regla que tira lo que va a las redes de Docker de otro
        usuario que root tiene que ir antes de «oif "lo" accept» (si no, cualquier cuenta del servidor llegaba a
        PostgreSQL). Probado en un Debian 13 con su Docker: docs/bastionado.md, «Cómo se ha probado»."""
        nft = self.lee('/etc/bastionado/cortafuegos-a-prueba.nft')
        salida = [linea.strip() for linea in nft.split('chain salida {', 1)[1].split('\n\t}', 1)[0].splitlines()
                  if linea.strip() and not linea.strip().startswith('#')]
        tira = salida.index('ip daddr @redes_docker meta skuid != 0 drop')
        self.assertLess(tira, salida.index('oif "lo" accept'))
        self.assertLess(tira, salida.index('ct state established,related accept'))
        # antes, se apunta (con el usuario)
        self.assertEqual(salida[tira - 1], 'ip daddr @redes_docker meta skuid != 0 limit rate 10/minute burst 20 '
                                           'packets log prefix "bastionado-salida: " level warn flags skuid')
        self.assertIn('ip daddr @redes_docker meta skuid 0 accept', salida)

    def test_cloud_init_no_vuelve_a_poner_la_regla_ni_rehace_las_claves(self):
        """En un servidor de nube, cloud-init vuelve a crear la regla NOPASSWD y borra y rehace las claves SSH del
        servidor si cambia la instancia. Lo que pone la parte sudo en /etc/cloud/cloud.cfg.d (comprobado con
        cloud-init 25.1.4, el de Debian 13: con él, «cloud-init single» de users_groups y ssh no cambia nada)."""
        cfg = self.lee('/etc/cloud/cloud.cfg.d/99-bastionado.cfg')
        self.assertRegex(cfg, r'(?m)^users: \[\]$')
        self.assertRegex(cfg, r'(?m)^ssh_deletekeys: false$')
        # «ssh_genkeytypes: []» no lo acepta el esquema de cloud-init («[] is too short»)
        self.assertNotIn('ssh_genkeytypes', cfg)
        self.assertRegex(self.resultado.stdout, r'(?m)^   sudo +/etc/cloud/cloud.cfg.d/99-bastionado.cfg \(644\)$')

    def test_la_regla_nopasswd_se_quita_a_prueba(self):
        """La regla de cloud-init se quita al final del --aplicar (después del SSH y el cortafuegos, que pueden tardar)
        y queda a prueba: si no se confirma (con sudo, que ya pide la contraseña) desde una sesión nueva, la vuelta
        atrás la pone otra vez. Solo si cada cuenta suya está en GRUPO_ADMIN y tiene contraseña."""
        aplica = (BASTIONADO / 'aplica_bastionado.sh').read_text(encoding='utf-8')
        principal = aplica.split('\nif [ "$MODO" = genera ]; then\n', 1)[1]
        self.assertLess(principal.index('for parte in $PARTES'), principal.index('retira_nopasswd'))
        self.assertLess(principal.index('retira_nopasswd'), principal.index('instrucciones_prueba'))
        retira = aplica.split('retira_nopasswd() {', 1)[1].split('\n}\n', 1)[0]
        for orden in ('guarda "$ORIGINAL" "$f"', 'guarda "$RUN" "$f"', 'visudo -cq', 'A_PRUEBA+=(sudo)',
                      'programa_vuelta'):
            self.assertIn(orden, retira)
        quita = aplica.split('nopasswd_que_se_quita() {', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('miembros_admin | grep -x "$u" >/dev/null', quita)
        self.assertIn('"$(estado_contrasena "$u")" != P', quita)
        self.assertIn('sudo passwd $u', quita)
        vuelta = aplica.split('programa_vuelta() {', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('echo "cp -a \'$RUN/ficheros$f\' \'$f\'"', vuelta)
        instrucciones = aplica.split('instrucciones_prueba() {', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('ssh -o ControlMaster=no -o ControlPath=none', instrucciones)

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

    def test_los_rangos_de_puertos_que_junta_docker(self):
        """docker ps enseña «0.0.0.0:8443-8444->8443-8444/tcp» si un contenedor publica dos puertos seguidos (la
        redirección): comprueba_bastionado.sh tomaba «8443-8444» por un puerto y daba un FALLO que no era."""
        salida = self.bash('for p in 8443-8444 443 8443-8445 80-80 x 9-8 99999; do '
                           'if todos_en_puertos "$p" "80 443 8443 8444"; then echo "$p si"; else echo "$p no"; fi; done')
        self.assertEqual(salida.splitlines(),
                         ['8443-8444 si', '443 si', '8443-8445 no', '80-80 si', 'x no', '9-8 no', '99999 no'])
        self.assertIn('elif todos_en_puertos "$puerto" "$esperados"; then',
                      (BASTIONADO / 'comprueba_bastionado.sh').read_text(encoding='utf-8'))

    def test_la_regla_nopasswd_de_cloud_init(self):
        """Solo los ficheros de cloud-init con nada más que sus reglas «cuenta ALL=(ALL) NOPASSWD:ALL»: otro NOPASSWD
        lo ha puesto alguien a propósito (se avisa, no se quita), y un #include no es un comentario."""
        with tempfile.TemporaryDirectory() as d:
            Path(d, '90-cloud-init-users').write_text(
                '# Created by cloud-init v. 25.1.4 on Thu, 12 Nov 2026 09:14:02 +0000\n\n# User rules for admin1\n'
                'admin1 ALL=(ALL) NOPASSWD:ALL\n')
            Path(d, '50-copias').write_text('copias ALL=(root) NOPASSWD: /usr/local/sbin/copia\n')
            Path(d, '91-cloud-init-mas').write_text('# Created by cloud-init\nadmin2 ALL=(ALL) NOPASSWD:ALL\n'
                                                    '#includedir /etc/otro\n')
            Path(d, 'README').write_text('# sin reglas\n')
            salida = self.bash(f'nopasswd_cloud_init {d}; for f in 90-cloud-init-users 91-cloud-init-mas; do '
                               f'if solo_reglas_cloud_init "{d}/$f"; then echo "$f: solo"; else echo "$f: más"; fi; '
                               f'done; cuentas_nopasswd {d}/90-cloud-init-users')
        self.assertEqual(salida.splitlines(), [f'{d}/90-cloud-init-users', f'{d}/91-cloud-init-mas',
                                               '90-cloud-init-users: solo', '91-cloud-init-mas: más', 'admin1'])

    def test_lo_que_manda_el_hipervisor_a_cloud_init(self):
        """Los nombres de las claves que pueden deshacer lo de /etc/cloud/cloud.cfg.d (van por delante), sin sus
        valores: se puede enseñar."""
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'cloud-config.txt').write_text('#cloud-config\nusers:\n  - default\nchpasswd:\n  list: |\n'
                                                   '    admin1:valor-que-no-sale\nruncmd: []\n')
            Path(d, 'vendor-cloud-config.txt').write_text('#cloud-config\npackage_update: true\n')
            salida = self.bash(f'cloud_init_del_hipervisor {d}')
        self.assertEqual(salida.splitlines(), ['cloud-config.txt: chpasswd users'])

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
