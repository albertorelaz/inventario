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
        self.assertIn('ip saddr @admin ip daddr @principal tcp dport 22 ct state new accept', nft)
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

    def test_ssh_y_la_web_solo_en_la_ip_principal(self):
        """Con varias IPs (la principal y secundarias en otras redes del mismo cable), lo que se abre desde fuera (SSH,
        la web publicada por Docker, el ping y ENTRADA_EXTRA) solo en IP_PRINCIPAL: en las secundarias el servidor
        solo recibe las respuestas de lo que empieza él (el escáner y lecturas). Probado de verdad en espacios de red:
        prueba_varias_ips.sh."""
        nft = self.lee('/etc/bastionado/cortafuegos-a-prueba.nft')
        self.assertRegex(nft, r'set principal \{[^}]*elements = \{ 192\.0\.2\.10 \}')
        entrada = [linea.strip() for linea in nft.split('chain entrada {', 1)[1].split('\n\t}', 1)[0].splitlines()
                   if linea.strip() and not linea.strip().startswith('#')]
        abren = [linea for linea in entrada if re.search(r'tcp dport 22 |echo-request|@extra_entrada', linea)]
        self.assertEqual(len(abren), 5, abren)
        for linea in abren:
            with self.subTest(linea):
                self.assertIn('ip daddr @principal', linea)
        adelante = nft.split('chain adelante {', 1)[1].split('\n\t}', 1)[0]
        self.assertIn('ct status dnat meta l4proto tcp ct original ip daddr @principal ct original proto-dst '
                      '@puertos_web ip saddr @usuarios accept', adelante)
        # sshd solo escucha en ella (ListenAddress se suma: una sola línea)
        ssh = self.lee('/etc/ssh/sshd_config.d/01-bastionado.conf')
        self.assertEqual(re.findall(r'(?m)^ListenAddress .*$', ssh), ['ListenAddress 192.0.2.10'])
        # y si al arrancar la IP aún no está, ssh.service se reintenta (el de Debian no reintenta el 255 de «Cannot
        # bind any address»: nadie entraría hasta ir a la consola)
        unidad = self.lee('/etc/systemd/system/ssh.service.d/bastionado.conf')
        for linea in ('Wants=network-online.target', 'After=network-online.target', 'StartLimitIntervalSec=0',
                      'RestartPreventExitStatus=', 'RestartSec=10'):
            with self.subTest(linea):
                self.assertRegex(unidad, rf'(?m)^{re.escape(linea)}$')
        self.assertRegex(self.resultado.stdout,
                         r'(?m)^   ssh +/etc/systemd/system/ssh\.service\.d/bastionado\.conf \(644\)$')

    def test_rp_filter_nunca_estricto(self):
        """El filtro de origen en modo laxo (2): el estricto (1) tira las respuestas que vuelven por otra tarjeta que
        la de ida (rutas asimétricas, VLANs). El valor que vale es el mayor de all y el de la tarjeta: all=2 manda."""
        sysctl = self.lee('/etc/sysctl.d/90-bastionado.conf')
        self.assertRegex(sysctl, r'(?m)^net\.ipv4\.conf\.all\.rp_filter = 2$')
        self.assertRegex(sysctl, r'(?m)^net\.ipv4\.conf\.default\.rp_filter = 2$')
        self.assertNotRegex(sysctl, r'(?m)^[^#]*rp_filter *= *1')

    def test_la_vuelta_atras_del_ssh_tambien_si_sshd_se_ha_parado(self):
        """Si sshd no pudo escuchar (IP_PRINCIPAL que no está) y se ha parado, la vuelta atrás no puede recargarlo:
        lo arranca, con la unidad de antes (daemon-reload). Y si sshd -t no acepta lo nuevo, vuelve también la unidad."""
        aplica = (BASTIONADO / 'aplica_bastionado.sh').read_text(encoding='utf-8')
        vuelta = aplica.split('programa_vuelta() {', 1)[1].split('\n}\n', 1)[0]
        for linea in ("""echo '[ "${1:-}" = arranque ] || systemctl daemon-reload'""",
                      """echo 'elif systemctl is-active --quiet ssh; then systemctl reload ssh'""",
                      """echo 'elif [ "${1:-}" != arranque ] && systemctl is-enabled --quiet ssh; then systemctl """
                      """restart ssh; fi'"""):
            with self.subTest(linea):
                self.assertIn(linea, vuelta)
        ssh = aplica.split('parte_ssh() {', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('if ! comprueba_ssh || ! comprueba_principal; then', ssh)
        self.assertIn('devuelve "$RUN" /etc/systemd/system/ssh.service.d/bastionado.conf', ssh)
        self.assertLess(ssh.index('recarga daemon-reload'), ssh.index('recarga reload ssh'))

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
        self.assertEqual(override.count('mem_limit:'), 7)
        self.assertEqual(override.count('pids_limit:'), 7)
        self.assertIn('user: "999:999"', override)
        self.assertIn('pull_policy: never', override)
        self.assertNotIn('privileged', override)
        self.assertNotIn('docker.sock', override)

    def test_cada_servicio_de_compose_yaml_esta_en_el_override(self):
        """Un servicio de compose.yaml que no estuviera en el override se quedaría sin topes de memoria y en la red
        «default», en la que no está la base: tareas, el primero que pasó, no llegaba a la base con el bastionado."""
        compose = servicios((RAIZ / 'docker' / 'servidor' / 'compose.yaml').read_text(encoding='utf-8'))
        override = servicios(self.lee('/srv/inventario/compose.override.yaml'))
        self.assertGreaterEqual(set(compose), {'db', 'web', 'tareas', 'lecturas', 'proxy'})
        self.assertEqual(sorted(set(compose) - set(override)), [])
        for nombre, lineas in override.items():
            with self.subTest(nombre):
                self.assertTrue(any(linea.startswith('mem_limit: ') for linea in lineas))
                self.assertTrue(any(linea.startswith('pids_limit: ') for linea in lineas))
                # en una red del override, salvo el que usa la del servidor
                if 'network_mode: host' not in compose[nombre]:
                    self.assertTrue(any(linea.startswith('networks:') for linea in lineas))

    def test_tareas_sin_salida(self):
        """tareas, con la base en «datos» y con IP fija fuera del tramo de la web: el cortafuegos no la deja salir."""
        override = servicios(self.lee('/srv/inventario/compose.override.yaml'))
        self.assertIn('ipv4_address: 10.254.250.131', override['tareas'])
        self.assertIn('ipv4_address: 10.254.250.130', override['db'])
        self.assertIn('mem_limit: 2g', override['tareas'])
        nft = self.lee('/etc/bastionado/cortafuegos-a-prueba.nft')
        salida = re.search(r'set contenedores_con_salida \{.*?elements = \{([^}]*)\}', nft, re.S)[1]
        tramos = [ipaddress.ip_network(t.strip()) for t in salida.split(',') if t.strip()]
        for ip in ('10.254.250.130', '10.254.250.131', '10.254.250.11', '10.254.250.12'):
            with self.subTest(ip):
                self.assertFalse(any(ipaddress.ip_address(ip) in t for t in tramos))

    def test_lecturas_solo_sale_al_snmp_a_la_api_y_al_dns(self):
        """La lectura SNMP periódica (el contenedor lecturas, con la clave de cifrado de los perfiles): en «datos» (para
        llegar a la base) con IP fija fuera del tramo de la web, y el cortafuegos solo la deja salir a UDP PUERTOS_SNMP
        de RANGOS_SNMP, a TCP PUERTOS_API de RANGOS_API (la API de los cortafuegos) y al DNS interno (los equipos que
        se leen por su nombre). Ni LDAP, ni correo, ni lo de SALIDA_EXTRA_WEB, ni internet."""
        override = servicios(self.lee('/srv/inventario/compose.override.yaml'))
        self.assertEqual(override['lecturas'], ['mem_limit: 512m', 'pids_limit: 128', 'networks:', 'datos:',
                                                'ipv4_address: 10.254.250.132', 'pull_policy: never'])
        nft = self.lee('/etc/bastionado/cortafuegos-a-prueba.nft')
        self.assertRegex(nft, r'set contenedor_lecturas \{\n\t\ttype ipv4_addr\n\t\telements = \{ 10\.254\.250\.132 \}')
        salida = re.search(r'set contenedores_con_salida \{.*?elements = \{([^}]*)\}', nft, re.S)[1]
        tramos = [ipaddress.ip_network(t.strip()) for t in salida.split(',') if t.strip()]
        self.assertFalse(any(ipaddress.ip_address('10.254.250.132') in t for t in tramos))
        # en «adelante», antes del drop: su cadena, con solo esas dos reglas
        adelante = [linea.strip() for linea in nft.split('chain adelante {', 1)[1].split('\n\t}', 1)[0].splitlines()
                    if linea.strip() and not linea.strip().startswith('#')]
        self.assertLess(adelante.index('ip saddr @contenedor_lecturas jump salida_lecturas'),
                        adelante.index('counter drop'))
        cadena = [linea.strip() for linea in nft.split('chain salida_lecturas {', 1)[1].split('\n\t}', 1)[0].splitlines()
                  if linea.strip() and not linea.strip().startswith('#')]
        self.assertEqual(cadena, ['ip daddr @dns meta l4proto { tcp, udp } th dport 53 accept',
                                  'ip daddr @snmp udp dport @puertos_snmp accept',
                                  'ip daddr @api tcp dport @puertos_api accept'])
        self.assertRegex(nft, r'set snmp \{[^}]*elements = \{ 198\.51\.100\.0/26 \}')
        self.assertRegex(nft, r'set puertos_snmp \{[^}]*elements = \{ 161 \}')

    def test_la_api_de_los_cortafuegos_solo_desde_lecturas_y_la_web(self):
        """RANGOS_API y PUERTOS_API (443 si no se dice): la API XML de los cortafuegos, por HTTPS, solo la pueden
        usar lecturas (la lectura periódica) y la web («Probar» y «Obtener la clave de API»); el propio servidor y el
        descubrimiento (cadena salida), no. Vacío, a ninguno; un puerto que no lo es, no se genera."""
        nft = self.lee('/etc/bastionado/cortafuegos-a-prueba.nft')
        self.assertRegex(nft, r'set api \{[^}]*elements = \{ 198\.51\.100\.1 \}')
        self.assertRegex(nft, r'set puertos_api \{[^}]*elements = \{ 443 \}')
        cadenas = {c: nft.split(f'chain {c} {{', 1)[1].split('\n\t}', 1)[0] for c in ('salida', 'salida_web',
                                                                                     'salida_lecturas', 'entrada')}
        self.assertIn('ip daddr @api tcp dport @puertos_api accept', cadenas['salida_web'])
        self.assertIn('ip daddr @api tcp dport @puertos_api accept', cadenas['salida_lecturas'])
        self.assertNotIn('@api', cadenas['salida'] + cadenas['entrada'])
        # la guarda de capa 2 deja salir hacia ellos
        self.assertIn('198.51.100.1', self.lee('/etc/bastionado/guarda-l2-a-prueba.nft'))
        ejemplo = EJEMPLO.read_text(encoding='utf-8')
        self.assertRegex(ejemplo, r'(?m)^RANGOS_API="198\.51\.100\.1"$')
        self.assertRegex(ejemplo, r'(?m)^PUERTOS_API="443"$')
        with tempfile.TemporaryDirectory() as d:
            for rangos, puertos, bien in (('', '443', True), ('198.51.100.1 198.51.100.2', '443 8443', True),
                                          ('no-es-una-red', '443', False), ('198.51.100.1', '', False),
                                          ('198.51.100.1', 'https', False)):
                with self.subTest(rangos=rangos, puertos=puertos):
                    conf = Path(d, 'bastionado.conf')
                    conf.write_text(ejemplo.replace('RANGOS_API="198.51.100.1"', f'RANGOS_API="{rangos}"')
                                    .replace('PUERTOS_API="443"', f'PUERTOS_API="{puertos}"'), encoding='utf-8')
                    gen = Path(d, f'gen-{len(rangos)}-{len(puertos)}')
                    r = subprocess.run(['bash', str(BASTIONADO / 'aplica_bastionado.sh'), '--genera', str(gen)],
                                       capture_output=True, text=True, env={**os.environ, 'BASTIONADO_CONF': str(conf)})
                    if not bien:
                        self.assertNotEqual(r.returncode, 0)
                        self.assertRegex(r.stderr, r'(RANGOS|PUERTOS)_API')
                        continue
                    self.assertEqual(r.returncode, 0, r.stderr)
                    generado = (gen / 'etc/bastionado/cortafuegos-a-prueba.nft').read_text(encoding='utf-8')
                    conjunto = generado.split('set api {', 1)[1].split('}', 1)[0]
                    if rangos:
                        self.assertIn('elements = { 198.51.100.1, 198.51.100.2 ', conjunto)
                        self.assertRegex(generado, r'set puertos_api \{[^}]*elements = \{ 443, 8443 \}')
                    else:
                        self.assertNotIn('elements', conjunto)        # a ninguno

    def test_la_memoria_de_lecturas_se_puede_cambiar(self):
        """MEMORIA_LECTURAS de bastionado.conf (512m si no se dice), con lo que valen las demás."""
        comun = (BASTIONADO / 'comun.sh').read_text(encoding='utf-8')
        self.assertIn(' MEMORIA_LECTURAS=512m\n', comun)
        self.assertIn('MEMORIA_TAREAS MEMORIA_LECTURAS; do', comun)
        self.assertRegex(EJEMPLO.read_text(encoding='utf-8'), r'(?m)^MEMORIA_LECTURAS="512m"$')
        ejemplo = EJEMPLO.read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory() as d:
            for memoria, bien in (('768m', True), ('1g', True), ('mucha', False)):
                with self.subTest(memoria):
                    conf = Path(d, 'bastionado.conf')
                    conf.write_text(ejemplo.replace('MEMORIA_LECTURAS="512m"', f'MEMORIA_LECTURAS="{memoria}"'),
                                    encoding='utf-8')
                    gen = Path(d, f'gen-{memoria}')
                    r = subprocess.run(['bash', str(BASTIONADO / 'aplica_bastionado.sh'), '--genera', str(gen)],
                                       capture_output=True, text=True, env={**os.environ, 'BASTIONADO_CONF': str(conf)})
                    if bien:
                        self.assertEqual(r.returncode, 0, r.stderr)
                        override = servicios((gen / 'srv/inventario/compose.override.yaml').read_text(encoding='utf-8'))
                        self.assertIn(f'mem_limit: {memoria}', override['lecturas'])
                    else:
                        self.assertNotEqual(r.returncode, 0)
                        self.assertIn('MEMORIA_LECTURAS: un número con m o g', r.stderr)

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

    def test_la_red_de_los_contenedores_es_de_docker_para_el_cortafuegos(self):
        """Que un usuario sin root no llegue a la base por 127.0.0.1 depende de que su red (RED_CONTENEDORES) esté en
        @redes_docker: va en el conjunto aunque ya esté dentro de DOCKER_REDES (auto-merge las junta)."""
        nft = self.lee('/etc/bastionado/cortafuegos-a-prueba.nft')
        self.assertRegex(nft, r'set redes_docker \{[^}]*auto-merge\n\t\telements = \{ 10\.254\.0\.0/16, '
                              r'10\.254\.255\.0/24, 10\.254\.250\.0/24 \}')

    def test_red_contenedores_fuera_de_docker_redes_no_vale(self):
        """Con DOCKER_REDES cambiada (para no chocar con la red de la organización) y RED_CONTENEDORES como venía, la
        base quedaba fuera de @redes_docker y cualquier usuario del servidor llegaba a ella por 127.0.0.1, sin ningún
        aviso: ahora para antes de generar nada."""
        ejemplo = EJEMPLO.read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory() as d:
            for redes, bien in (('172.30.0.0/16', False), ('10.254.250.0/25', False), ('10.254.250.0/24', True),
                                ('172.30.0.0/16 10.254.0.0/16', True)):
                with self.subTest(redes):
                    conf = Path(d, 'bastionado.conf')
                    conf.write_text(re.sub(r'(?m)^DOCKER_REDES=.*$', f'DOCKER_REDES="{redes}"', ejemplo), encoding='utf-8')
                    r = subprocess.run(['bash', str(BASTIONADO / 'aplica_bastionado.sh'), '--genera', str(Path(d, 'gen'))],
                                       capture_output=True, text=True, env={**os.environ, 'BASTIONADO_CONF': str(conf)})
                    if bien:
                        self.assertEqual(r.returncode, 0, r.stderr)
                    else:
                        self.assertNotEqual(r.returncode, 0)
                        self.assertIn('RED_CONTENEDORES (10.254.250.0/24) tiene que estar dentro de DOCKER_REDES', r.stderr)

    def test_lo_que_esta_a_prueba_vuelve_tambien_si_se_reinicia(self):
        """La señal de que hay algo a prueba estaba en /run (tmpfs) y el temporizador de la vuelta atrás es de
        systemd-run (transitorio): un reinicio antes de confirmar dejaba el SSH nuevo y el sudoers sin la regla como si
        se hubieran confirmado. Ahora la señal está en disco y una unidad fija lanza la misma vuelta atrás al arrancar,
        antes que el SSH. Aquí se simula el arranque con la señal puesta: su ExecStart, con rutas de prueba."""
        comun = (BASTIONADO / 'comun.sh').read_text(encoding='utf-8')
        self.assertIn('\nPRUEBA=/var/lib/bastionado/a-prueba\n', comun)
        for script in ('aplica_bastionado.sh', 'comprueba_bastionado.sh', 'deshace_bastionado.sh'):
            self.assertNotIn('/run/bastionado', (BASTIONADO / script).read_text(encoding='utf-8'), script)
        unidad = (BASTIONADO / 'plantillas' / 'bastionado-vuelta-arranque.service').read_text(encoding='utf-8')
        for linea in ('ConditionPathExists=@PRUEBA@', 'Before=ssh.service ssh.socket', 'Type=oneshot',
                      'WantedBy=multi-user.target'):
            self.assertRegex(unidad, rf'(?m)^{re.escape(linea)}$')
        aplica = (BASTIONADO / 'aplica_bastionado.sh').read_text(encoding='utf-8')
        vuelta = aplica.split('programa_vuelta() {', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('instala_vuelta_arranque', vuelta)
        self.assertIn('echo "rm -f $PRUEBA"', vuelta)
        self.assertIn('systemctl enable --quiet bastionado-vuelta-arranque.service',
                      aplica.split('instala_vuelta_arranque() {', 1)[1].split('\n}\n', 1)[0])
        # deshace_bastionado.sh la quita (la guarda «original» como nueva) y la desactiva
        self.assertIn('recarga disable bastionado-vuelta-arranque.service',
                      (BASTIONADO / 'deshace_bastionado.sh').read_text(encoding='utf-8'))
        orden = re.search(r'(?m)^ExecStart=/bin/sh -c (.*)$', unidad)[1]
        with tempfile.TemporaryDirectory() as d:
            copias, senal = Path(d, 'copias'), Path(d, 'a-prueba')
            run = copias / '20261124-101500'
            run.mkdir(parents=True)
            hecho = Path(d, 'hecho')
            (run / 'vuelta.sh').write_text(f'echo "$1" > {hecho}\nrm -f {senal}\n')
            senal.write_text(f'{run} 1795535210\n')
            codigo = orden.replace('@PRUEBA@', str(senal)).replace('@COPIAS@', str(copias)).replace('$$', '$')
            r = subprocess.run(['sh', '-c', f"logger() {{ echo \"logger $*\"; }}; eval {codigo}"], capture_output=True,
                               text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(hecho.read_text().strip(), 'arranque')
            self.assertFalse(senal.exists())
            # una señal que no apunta a una carpeta de las copias: no se lanza nada, y se apunta como FALLO
            senal.write_text(f'{d} 1795535210\n')
            r = subprocess.run(['sh', '-c', f"logger() {{ echo \"logger $*\"; }}; eval {codigo}"], capture_output=True,
                               text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn('FALLO', r.stdout)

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
                'INVENTARIO_BD_CLAVE_APLICACION=prueba-de-la-aplicacion\nINVENTARIO_BD_CLAVE_ESCANER=prueba-del-escaner\n'
                'COMPOSE_PROFILES=descubrimiento,redireccion\n')
            r = subprocess.run(['docker', 'compose', '-p', 'prueba-bastionado', 'config', '--format', 'json'],
                               capture_output=True, text=True, cwd=carpeta, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        servicios = json.loads(r.stdout)['services']
        self.assertEqual((servicios['db'].get('cap_add'), servicios['db']['cap_drop'], servicios['db']['user']),
                         (None, ['ALL'], '999:999'))
        self.assertEqual({nombre: s.get('cap_add') for nombre, s in servicios.items() if s.get('cap_add')},
                         {'descubrimiento': ['NET_RAW']})
        # la base solo en «datos»; tareas y lecturas también, para llegar a ella (y con su tope de memoria)
        self.assertEqual(sorted(servicios['db']['networks']), ['datos'])
        for nombre in ('tareas', 'lecturas'):
            with self.subTest(nombre):
                self.assertEqual(sorted(servicios[nombre]['networks']), ['datos'])
                self.assertTrue(servicios[nombre].get('mem_limit'))
        self.assertEqual(servicios['lecturas']['networks']['datos']['ipv4_address'], '10.254.250.132')
        self.assertFalse(servicios['lecturas'].get('user'))
        self.assertEqual({nombre for nombre, s in servicios.items() if 'default' in (s.get('networks') or {})}, set())


def con_cambios(texto, **cambios):
    """bastionado.conf.ejemplo con esas variables cambiadas."""
    for variable, valor in cambios.items():
        texto, n = re.subn(rf'(?m)^{variable}=.*$', f'{variable}="{valor}"', texto)
        assert n == 1, variable
    return texto


@unittest.skipUnless(shutil.which('bash') and BASTIONADO.is_dir(), 'sin bash')
class VariasIPs(SimpleTestCase):
    """Un servidor con una tarjeta, su IP principal, IPs secundarias en otras redes del mismo cable y rutas estáticas
    (docs/bastionado.md, «Un servidor con varias IPs y rutas estáticas»). La tarjeta es «lo» y sus IPs las da un «ip»
    de mentira: --genera lee las de la tarjeta para la guarda de capa 2."""

    SECUNDARIAS = '198.51.100.10/25 203.0.113.10/26'
    RUTAS = '203.0.113.128/25:192.0.2.1 198.51.100.128/25:192.0.2.254'
    ESCANEO = '192.0.2.0/24 198.51.100.0/25 203.0.113.0/26 203.0.113.128/25 198.51.100.128/25'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.carpeta = Path(tempfile.mkdtemp(prefix='bastionado-'))
        falso = cls.carpeta / 'bin' / 'ip'
        falso.parent.mkdir()
        # la principal y una secundaria en la tarjeta; la otra secundaria aún no está (se pone después)
        falso.write_text('#!/bin/sh\n[ "$*" = "-o -4 addr show dev lo scope global" ] || exit 0\n'
                         "echo '1: lo    inet 192.0.2.10/24 brd 192.0.2.255 scope global lo\\       valid_lft forever'\n"
                         "echo '1: lo    inet 198.51.100.10/25 brd 198.51.100.127 scope global lo\\       valid_lft "
                         "forever'\n")
        falso.chmod(0o755)
        cls.entorno = {**os.environ, 'PATH': f'{falso.parent}:{os.environ.get("PATH", "")}'}
        cls.resultado = cls.genera('varias', IPS_SECUNDARIAS=cls.SECUNDARIAS, RUTAS=cls.RUTAS, TARJETAS='lo',
                                   RANGOS_ESCANEO=cls.ESCANEO, RANGOS_SNMP=cls.ESCANEO,
                                   RANGOS_API='198.51.100.1 203.0.113.130')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.carpeta, ignore_errors=True)
        super().tearDownClass()

    @classmethod
    def genera(cls, nombre, **cambios):
        conf = cls.carpeta / f'{nombre}.conf'
        conf.write_text(con_cambios(EJEMPLO.read_text(encoding='utf-8'), **cambios), encoding='utf-8')
        return subprocess.run(['bash', str(BASTIONADO / 'aplica_bastionado.sh'), '--genera', str(cls.carpeta / nombre)],
                              capture_output=True, text=True, env={**cls.entorno, 'BASTIONADO_CONF': str(conf)})

    def lee(self, nombre, ruta):
        return (self.carpeta / nombre / ruta.lstrip('/')).read_text(encoding='utf-8')

    def test_genera_sin_errores(self):
        self.assertEqual(self.resultado.returncode, 0, self.resultado.stderr)
        self.assertIn('AVISO: 203.0.113.10 (IP_PRINCIPAL o IPS_SECUNDARIAS) no está en ninguna tarjeta del servidor: '
                      'la guarda de capa 2 no la deja salir, ni por ARP', self.resultado.stdout)

    def test_la_guarda_deja_salir_las_secundarias(self):
        """El escáner barre cada red por ARP desde la IP que el servidor tiene en ella (arp-scan --arpspa) y lecturas
        sale por la secundaria a su red: la guarda de capa 2 deja salir las IPs de la tarjeta (todas, también las
        secundarias), y solo esas. Una de IPS_SECUNDARIAS que no está en la tarjeta, no: con una errata sería la de
        otro equipo (la puerta de enlace...) y el descubrimiento podría suplantarlo; se avisa y, cuando esté puesta, se
        vuelve a aplicar."""
        guarda = self.lee('varias', '/etc/bastionado/guarda-l2-a-prueba.nft')
        self.assertIn('type filter hook egress device "lo" priority 0; policy drop;', guarda)
        ips = '192.0.2.10, 198.51.100.10'
        self.assertIn(f'ether type arp arp saddr ether 00:00:00:00:00:00 arp saddr ip {{ {ips} }} accept', guarda)
        self.assertIn(f'ether type ip ip saddr {{ {ips} }} ip daddr @permitidas accept', guarda)
        self.assertNotIn('203.0.113.10,', guarda)
        self.assertNotIn('203.0.113.10 }', guarda)
        # las redes de detrás de las rutas también (lo que va por la puerta lleva la IP del equipo de lejos)
        permitidas = re.search(r'set permitidas \{[^}]*elements = \{ ([^}]*) \}', guarda)[1].split(', ')
        for red in ('203.0.113.128/25', '198.51.100.128/25', '203.0.113.130'):
            with self.subTest(red):
                self.assertIn(red, permitidas)

    def test_muchas_redes_en_los_rangos(self):
        """RANGOS_ESCANEO, RANGOS_SNMP y RANGOS_API: muchas redes, las del cable y las de detrás de las rutas."""
        nft = self.lee('varias', '/etc/bastionado/cortafuegos-a-prueba.nft')
        for conjunto in ('escaneo', 'snmp'):
            with self.subTest(conjunto):
                elementos = re.search(rf'set {conjunto} \{{[^}}]*elements = \{{ ([^}}]*) \}}', nft)[1]
                self.assertEqual(elementos.split(', '), self.ESCANEO.split())

    @unittest.skipUnless(shutil.which('nft') and hasattr(os, 'geteuid') and os.geteuid() == 0,
                         'nft -c necesita nft y root')
    def test_nft_lo_acepta(self):
        for fichero in ('cortafuegos-a-prueba.nft', 'guarda-l2-a-prueba.nft'):
            with self.subTest(fichero):
                r = subprocess.run(['nft', '-c', '-f', str(self.carpeta / 'varias/etc/bastionado' / fichero)],
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(all(shutil.which(o) for o in ('ip', 'nft', 'python3')) and hasattr(os, 'geteuid')
                         and os.geteuid() == 0, 'espacios de red: root, ip, nft y python3')
    def test_de_verdad_en_espacios_de_red(self):
        """prueba_varias_ips.sh: el cortafuegos y la guarda cargados en un servidor de espacios de red con varias IPs y
        rutas estáticas (también asimétricas): lo que tiene que pasar pasa y lo que no, no."""
        r = subprocess.run(['bash', str(BASTIONADO / 'prueba_varias_ips.sh')], capture_output=True, text=True,
                           timeout=300)
        if r.returncode == 77:
            self.skipTest(r.stderr.strip())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r'(?m)^Resumen: [0-9]+ bien, 0 mal$')

    def test_sin_ip_principal_como_con_una_sola(self):
        """Sin IP_PRINCIPAL (un servidor con una sola IP): el SSH y la web contestan en cualquiera de las suyas, como
        siempre (al cortafuegos de entrada solo llega lo que va a una IP del servidor) y sshd escucha en todas."""
        r = self.genera('una', IP_PRINCIPAL='')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(self.lee('una', '/etc/bastionado/cortafuegos-a-prueba.nft'),
                         r'set principal \{[^}]*elements = \{ 0\.0\.0\.0/0 \}')
        self.assertNotRegex(self.lee('una', '/etc/ssh/sshd_config.d/01-bastionado.conf'), r'(?m)^ListenAddress')

    def test_lo_que_no_vale_en_la_configuracion(self):
        """carga_conf para antes de generar nada si la configuración de la red no tiene sentido."""
        casos = [
            ({'IP_PRINCIPAL': '192.0.2.10/24'}, 'IP_PRINCIPAL en '),
            ({'USA_DHCP': 'si'}, 'IP_PRINCIPAL es de un servidor con las IPs fijas'),
            ({'IP_PRINCIPAL': '', 'IPS_SECUNDARIAS': '198.51.100.10/25'}, 'IPS_SECUNDARIAS sin IP_PRINCIPAL'),
            ({'IPS_SECUNDARIAS': '198.51.100.10/25 192.0.2.10/24'}, 'IPS_SECUNDARIAS: 192.0.2.10/24 es IP_PRINCIPAL'),
            ({'IPS_SECUNDARIAS': '198.51.100.300/25'}, 'IPS_SECUNDARIAS en '),
            ({'RUTAS': '203.0.113.128/25'}, 'RUTAS en '),
            ({'RUTAS': '203.0.113.128/25:192.0.2.1/24'}, 'RUTAS en '),
            ({'RUTAS': '203.0.113.128/25:192.0.2.1:22'}, 'RUTAS en '),
            ({'RUTAS': '203.0.113.128/25:192.0.2.1 198.51.100.128/25:192.0.2.254', 'IPS_SECUNDARIAS': '198.51.100.10'},
             None),
            ({'IP_PRINCIPAL': '', 'USA_DHCP': 'si'}, None),
        ]
        for n, (cambios, error) in enumerate(casos):
            with self.subTest(cambios):
                conf = self.carpeta / f'caso{n}.conf'
                conf.write_text(con_cambios(EJEMPLO.read_text(encoding='utf-8'), **cambios), encoding='utf-8')
                r = subprocess.run(['bash', '-c', f'. "{BASTIONADO}/comun.sh"; MODO=genera CONF="{conf}" '
                                                  f'AQUI="{BASTIONADO}"; carga_conf; echo bien'],
                                   capture_output=True, text=True)
                if error is None:
                    self.assertEqual((r.returncode, r.stdout.strip()), (0, 'bien'), r.stderr)
                else:
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(error, r.stderr)


@unittest.skipUnless(shutil.which('bash') and shutil.which('ps') and Path('/proc/self/environ').exists(),
                     'sin bash, ps o /proc')
class Ayudas(SimpleTestCase):
    """Las ayudas de comun.sh que fallaron al probar el bastionado en un Debian 13 con su Docker."""

    def bash(self, codigo, entorno=None):
        r = subprocess.run(['bash', '-c', f'set -euo pipefail; shopt -s lastpipe; . "{BASTIONADO}/comun.sh"; {codigo}'],
                           capture_output=True, text=True, env=entorno or os.environ)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    @staticmethod
    def funcion(nombre):
        """Una función de aplica_bastionado.sh (que no se puede cargar sin lanzarlo), para probarla sola."""
        aplica = (BASTIONADO / 'aplica_bastionado.sh').read_text(encoding='utf-8')
        return f'{nombre}() {{' + aplica.split(f'\n{nombre}() {{', 1)[1].split('\n}\n', 1)[0] + '\n}\n'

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

    def test_sudo_sin_contrasena_segun_sudo(self):
        """Lo que dice «sudo -l -U» de cada administrador y cada cuenta con shell, no solo la palabra NOPASSWD en
        /etc/sudoers.d: «Defaults:cuenta !authenticate» (o una regla de un @include de fuera) también es sudo sin
        contraseña, y comprueba_bastionado.sh decía «sudo siempre con contraseña»."""
        salida = self.bash(r'''
getent() {
  case "$1" in
    group) echo 'sudo:x:27:admin1,admin2' ;;
    passwd) printf 'root:x:0:0::/root:/bin/bash\nadmin1:x:1000:1000::/home/admin1:/bin/bash\n'
            printf 'admin2:x:1001:1001::/home/admin2:/bin/bash\nweb:x:1002:1002::/home/web:/bin/sh\n'
            printf 'copias:x:999:999::/var/lib/copias:/usr/sbin/nologin\n' ;;
  esac
}
sudo() {
  [ "$1 $2 $3" = "-n -l -U" ] || return 1
  case "$4" in
    admin1) printf 'Matching Defaults entries for admin1 on srv:\n    env_reset, use_pty, !authenticate\n\n'
            printf 'User admin1 may run the following commands on srv:\n    (ALL : ALL) ALL\n' ;;
    admin2) printf 'Matching Defaults entries for admin2 on srv:\n    env_reset, use_pty\n\n'
            printf 'User admin2 may run the following commands on srv:\n    (ALL : ALL) ALL\n' ;;
    web) printf 'User web may run the following commands on srv:\n    (root) NOPASSWD: /usr/local/sbin/x\n' ;;
    copias) printf 'User copias may run the following commands on srv:\n    (ALL) NOPASSWD: ALL\n' ;;
    *) printf 'User %s is not allowed to run sudo on srv.\n' "$4" ;;
  esac
}
GRUPO_ADMIN=sudo
sudo_sin_contrasena''')
        # copias no tiene shell (no entra nadie con ella) y root no cuenta
        self.assertEqual(salida.splitlines(), ['admin1: !authenticate', 'web: NOPASSWD'])
        comprueba = (BASTIONADO / 'comprueba_bastionado.sh').read_text(encoding='utf-8')
        self.assertIn('sin_contrasena=$(sudo_sin_contrasena)', comprueba)
        self.assertIn('NOPASSWD|!authenticate', comprueba)
        self.assertIn('sudo_sin_contrasena |', (BASTIONADO / 'aplica_bastionado.sh').read_text(encoding='utf-8'))

    def test_la_vuelta_atras_de_una_parte_fichero_a_fichero(self):
        """El paso 9 (--solo ssh,cortafuegos) guarda en la misma carpeta los ficheros del SSH y las unidades del
        cortafuegos. La vuelta atrás de la guía copiaba la carpeta entera: deshacer «solo el SSH» borraba también las
        unidades (y al reiniciar, sin cortafuegos, Docker no arrancaba) y dejaba las carpetas de encima con los
        permisos de las copias (755). Ahora guarda apunta de qué parte es cada fichero y deshace_bastionado.sh
        --carpeta R --solo ssh devuelve solo esos, uno a uno."""
        with tempfile.TemporaryDirectory() as d:
            raiz, r = Path(d, 'raiz'), Path(d, 'copias', '20261124-101500')
            sshd, aviso = raiz / 'etc/ssh/sshd_config.d/01-bastionado.conf', raiz / 'etc/ssh/bastionado-aviso.txt'
            unidad = raiz / 'etc/systemd/system/bastionado-cortafuegos.service'
            auditd = raiz / 'etc/audit/plugins.d/syslog.conf'
            for f in (sshd.parent, unidad.parent, auditd.parent):
                f.mkdir(parents=True)
            (raiz / 'etc/audit').chmod(0o750)
            auditd.parent.chmod(0o750)
            aviso.write_text('aviso de antes\n')
            auditd.write_text('active = no\n')
            r.mkdir(parents=True)
            # lo que hace instala: guarda (lo de antes, con su parte) y pone lo nuevo
            salida = self.bash(f'''
for e in "ssh {sshd}" "ssh {aviso}" "cortafuegos {unidad}" "auditd {auditd}"; do
  read -r p f <<<"$e"
  guarda {r} "$f" "$p"
  echo nuevo > "$f"
done
guarda {r} {sshd} ssh                      # una segunda vez no cambia nada
echo "== ssh"; ficheros_de_carpeta {r} ssh
echo "== todo"; ficheros_de_carpeta {r}
echo "== ninguna"; ficheros_de_carpeta {r} aide
ficheros_de_carpeta {r} ssh | while read -r t f; do devuelve {r} "$f"; done
ficheros_de_carpeta {r} auditd | while read -r t f; do devuelve {r} "$f"; done
''')
            self.assertEqual(salida.split('== ninguna')[0].splitlines(), [
                '== ssh', f'~ {aviso}', f'- {sshd}',
                '== todo', f'~ {auditd}', f'~ {aviso}', f'- {sshd}', f'- {unidad}'])
            self.assertEqual(salida.split('== ninguna')[1].strip(), '')
            self.assertFalse(sshd.exists())
            self.assertEqual(aviso.read_text(), 'aviso de antes\n')
            self.assertEqual(unidad.read_text(), 'nuevo\n')           # el cortafuegos sigue
            self.assertEqual(auditd.read_text(), 'active = no\n')
            self.assertEqual(oct((raiz / 'etc/audit').stat().st_mode & 0o777), '0o750')
            self.assertEqual(oct(auditd.parent.stat().st_mode & 0o777), '0o750')
            self.assertEqual(Path(r, 'partes.txt').read_text().splitlines(),
                             [f'ssh {sshd}', f'ssh {aviso}', f'cortafuegos {unidad}', f'auditd {auditd}'])
        deshace = (BASTIONADO / 'deshace_bastionado.sh').read_text(encoding='utf-8')
        # si la carpeta trajo el cortafuegos, se quita entero (y antes, que Docker no dependa de él)
        self.assertIn("- /etc/systemd/system/bastionado-cortafuegos.service", deshace)
        self.assertIn('quita_cortafuegos', deshace.split('if [ -n "$CARPETA" ]; then\n  # el cortafuegos', 1)[1])
        guia = GUIA.read_text(encoding='utf-8')
        self.assertNotIn('cp -a $R/ficheros/. /', guia)
        self.assertNotIn('tail -1\')', guia)
        self.assertIn('deshace_bastionado.sh --carpeta $R --solo ssh --aplicar', guia)

    def test_las_copias_sin_cifrar_tambien_las_ocultas(self):
        """comprueba_bastionado.sh da FALLO por todo lo que no es .gpg en /root/backups: dejaba fuera cualquier nombre
        con punto delante (para no contar el .bloqueo de copia_bd.sh), y una copia en claro oculta no salía."""
        comprueba = (BASTIONADO / 'comprueba_bastionado.sh').read_text(encoding='utf-8')
        orden = re.search(r'(?m)^claras=\$\((find /root/backups .*)\)$', comprueba)[1]
        self.assertIn('"$DIR/.bloqueo"', (RAIZ / 'docker' / 'servidor' / 'copia_bd.sh').read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as d:
            diarias = Path(d, 'inventario_diarias')
            diarias.mkdir()
            for nombre in ('.bloqueo', 'inventario_20261124_0300.dump.gpg', 'inventario_20261124_0400.dump.gpg.parcial',
                           '.inventario.sql', 'otra.tgz'):
                (diarias / nombre).write_text('x')
            salida = self.bash(orden.replace('/root/backups', d))
        self.assertEqual(sorted(Path(f).name for f in salida.split()), ['.inventario.sql', 'otra.tgz'])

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

    def test_la_ip_del_servidor_por_la_que_entra_la_sesion(self):
        """Con IP_PRINCIPAL, aplica_bastionado.sh no cambia el SSH ni el cortafuegos desde una sesión que ha entrado
        por otra IP del servidor (lo nuevo no la dejaría volver a entrar): la lee de SSH_CONNECTION, también con sudo."""
        sesion = {**os.environ, 'SSH_CONNECTION': '192.0.2.20 50000 198.51.100.10 22'}
        r = subprocess.run(['bash', '-c', f'env -u SSH_CONNECTION bash -c \'. "{BASTIONADO}/comun.sh"; servidor_ssh\'; true'],
                           capture_output=True, text=True, env=sesion)
        self.assertEqual(r.stdout.strip(), '198.51.100.10', r.stderr)
        sin_sesion = {k: v for k, v in os.environ.items() if k != 'SSH_CONNECTION'}
        self.assertEqual(self.bash('servidor_ssh', sin_sesion).strip(), '')
        self.assertIn('s=$(servidor_ssh)', (BASTIONADO / 'aplica_bastionado.sh').read_text(encoding='utf-8'))

    def test_las_ips_y_las_rutas_del_servidor(self):
        """ips_servidor: todas las IPv4 de cada tarjeta, también las secundarias, sin las de Docker; las de DHCP,
        «dinamica». ruta_esta: la ruta con esa puerta (192.0.2.1 no es 192.0.2.10)."""
        salida = self.bash(r'''
ip() {
  case "$*" in
    "-o -4 addr show scope global")
      printf '%s\n' '2: eth0    inet 192.0.2.10/24 brd 192.0.2.255 scope global eth0\       valid_lft forever' \
        '2: eth0    inet 198.51.100.10/25 brd 198.51.100.127 scope global eth0\       valid_lft forever' \
        '3: eth1    inet 203.0.113.50/24 brd 203.0.113.255 scope global dynamic eth1\       valid_lft 85000sec' \
        '4: docker0    inet 10.254.255.1/24 brd 10.254.255.255 scope global docker0\       valid_lft forever' \
        '5: br-0a1b2c3d4e5f    inet 10.254.250.1/24 brd 10.254.250.255 scope global br-0a1b2c3d4e5f\       valid_lft forever' ;;
    "-4 route show exact 203.0.113.128/25") echo '203.0.113.128/25 via 192.0.2.1 dev eth0 proto static' ;;
    "-4 route show exact 198.51.100.128/25") echo '198.51.100.128/25 via 192.0.2.254 dev eth0' ;;
  esac
}
ips_servidor
for r in 203.0.113.128/25:192.0.2.1 203.0.113.128/25:192.0.2.10 198.51.100.128/25:192.0.2.25 \
         198.51.100.128/25:192.0.2.254 203.0.113.0/25:192.0.2.1; do
  if ruta_esta "$r"; then echo "$r si"; else echo "$r no"; fi
done
for r in 203.0.113.128/25:192.0.2.1 203.0.113.128/25 203.0.113.128/25:192.0.2.1/24 192.0.2.1:203.0.113.128/25 \
         203.0.113.128/25:192.0.2.1:22 203.0.113.0/33:192.0.2.1; do
  if es_ruta "$r"; then echo "$r vale"; else echo "$r no vale"; fi
done''')
        self.assertEqual(salida.splitlines(), [
            'eth0 192.0.2.10/24 fija', 'eth0 198.51.100.10/25 fija', 'eth1 203.0.113.50/24 dinamica',
            '203.0.113.128/25:192.0.2.1 si', '203.0.113.128/25:192.0.2.10 no', '198.51.100.128/25:192.0.2.25 no',
            '198.51.100.128/25:192.0.2.254 si', '203.0.113.0/25:192.0.2.1 no',
            '203.0.113.128/25:192.0.2.1 vale', '203.0.113.128/25 no vale', '203.0.113.128/25:192.0.2.1/24 no vale',
            '192.0.2.1:203.0.113.128/25 no vale', '203.0.113.128/25:192.0.2.1:22 no vale',
            '203.0.113.0/33:192.0.2.1 no vale'])

    def test_donde_esta_la_red_para_el_arranque(self):
        """comprueba_bastionado.sh mira que cada IP y cada ruta de bastionado.conf esté en un fichero de la red que se
        lee al arrancar (si no, se pierde al reiniciar): ifupdown, systemd-networkd, netplan o NetworkManager (con
        espacios en el nombre). La dirección, como palabra entera: 192.0.2.1 no está en «192.0.2.10/24»."""
        with tempfile.TemporaryDirectory() as raiz:
            ficheros = {
                'etc/network/interfaces': 'auto eth0\niface eth0 inet static\n    address 192.0.2.10/24\n'
                                          '    gateway 192.0.2.1\n    up ip addr add 198.51.100.10/25 dev eth0\n'
                                          '    up ip route add 203.0.113.128/25 via 192.0.2.1\n'
                                          '    up ip route add 203.0.113.5 via 192.0.2.254\n',
                'etc/network/interfaces.d/secundaria': 'iface eth0 inet static\n    address 203.0.113.10/26\n',
                'etc/systemd/network/10-eth0.network': '[Network]\nAddress=192.0.2.100/24\n',
                'etc/netplan/50-cloud-init.yaml': 'network:\n  ethernets:\n    eth0:\n      addresses:\n'
                                                  '        - 192.0.2.10/24\n',
                'etc/NetworkManager/system-connections/oficina 1.nmconnection': '[ipv4]\n'
                                                                                'address1=192.0.2.10/24,192.0.2.1\n',
            }
            for ruta, texto in ficheros.items():
                Path(raiz, ruta).parent.mkdir(parents=True, exist_ok=True)
                Path(raiz, ruta).write_text(texto)
            Path(raiz, 'etc/netplan/viejo.yaml.bak').write_text('192.0.2.10\n')
            salida = self.bash(f'''
echo "== todos"; ficheros_red "{raiz}"
echo "== principal"; donde_red "{raiz}" 192.0.2.10
echo "== puerta"; donde_red "{raiz}" 192.0.2.1
echo "== ruta"; donde_red "{raiz}" 203.0.113.128 192.0.2.1
echo "== secundaria"; donde_red "{raiz}" 203.0.113.10
echo "== ninguna"; donde_red "{raiz}" 198.51.100.128 192.0.2.254
for r in 203.0.113.128/25:192.0.2.1 203.0.113.5:192.0.2.254; do
  read -r red puerta <<<"$(partes_ruta "$r")"
  echo "== $r: $red $puerta"; donde_red "{raiz}" "$red" "$puerta"
done''')
        r = raiz
        self.assertEqual(salida.splitlines(), [
            '== todos', f'{r}/etc/network/interfaces', f'{r}/etc/network/interfaces.d/secundaria',
            f'{r}/etc/systemd/network/10-eth0.network', f'{r}/etc/netplan/50-cloud-init.yaml',
            f'{r}/etc/NetworkManager/system-connections/oficina 1.nmconnection',
            '== principal', f'{r}/etc/network/interfaces', f'{r}/etc/netplan/50-cloud-init.yaml',
            f'{r}/etc/NetworkManager/system-connections/oficina 1.nmconnection',
            '== puerta', f'{r}/etc/network/interfaces',
            f'{r}/etc/NetworkManager/system-connections/oficina 1.nmconnection',
            '== ruta', f'{r}/etc/network/interfaces',
            '== secundaria', f'{r}/etc/network/interfaces.d/secundaria',
            '== ninguna',
            # una ruta a un solo equipo va sin máscara: se buscaba «203.0.113.5:192.0.2.254» y no estaba nunca
            '== 203.0.113.128/25:192.0.2.1: 203.0.113.128 192.0.2.1', f'{r}/etc/network/interfaces',
            '== 203.0.113.5:192.0.2.254: 203.0.113.5 192.0.2.254', f'{r}/etc/network/interfaces'])
        comprueba = (BASTIONADO / 'comprueba_bastionado.sh').read_text(encoding='utf-8')
        self.assertIn('read -r red puerta <<<"$(partes_ruta "$r")"', comprueba)
        self.assertIn('persiste "La ruta a ${r%:*} por $puerta" "$red" "$puerta"', comprueba)

    def test_quien_entra_desde_la_red_de_una_secundaria(self):
        """Quien entra a la IP principal (la administración, los usuarios...) desde la red de una IP secundaria llega
        por su router y el servidor le contesta directamente por el cable (tiene una IP en su red): un cortafuegos con
        estado en ese router solo ve la ida y corta el TCP. entran_desde_secundarias dice qué variables tienen equipos
        en esas redes (las de las IPs de las tarjetas y las de IPS_SECUNDARIAS aunque aún no estén; no la de la
        principal ni una /32), para avisar. Sin IP_PRINCIPAL se entra por cualquiera: nada."""
        salida = self.bash(r'''
ip() {
  [ "$*" = "-o -4 addr show scope global" ] || return 0
  printf '%s\n' '2: eth0    inet 192.0.2.10/24 brd 192.0.2.255 scope global eth0\       valid_lft forever' \
    '2: eth0    inet 198.51.100.10/25 brd 198.51.100.127 scope global eth0\       valid_lft forever' \
    '2: eth0    inet 203.0.113.99/32 scope global eth0\       valid_lft forever'
}
IP_PRINCIPAL=192.0.2.10 IPS_SECUNDARIAS="198.51.100.10/25 203.0.113.10/26 203.0.113.99"
RED_ADMIN=192.0.2.16/28 REDES_USUARIOS="192.0.2.0/24 198.51.100.0/24" RED_MONITORIZACION=203.0.113.0/24
RECOGIDA_IP=198.51.100.200 ENTRADA_EXTRA="tcp:203.0.113.40:10050 udp:192.0.2.70:161"
echo "== secundarias"; redes_secundarias
echo "== entran"; entran_desde_secundarias
echo "== usuarios, cualquiera"; REDES_USUARIOS="" RED_MONITORIZACION="" ENTRADA_EXTRA=""; entran_desde_secundarias
echo "== sin principal"; IP_PRINCIPAL=""; redes_secundarias; entran_desde_secundarias
for p in "192.0.2.0/24 192.0.2.16/28" "192.0.2.16/28 192.0.2.0/24" "192.0.2.20 192.0.2.16/28" \
         "192.0.2.40 192.0.2.16/28" "198.51.100.0/24 198.51.100.200/25" "198.51.100.70/26 198.51.100.10/25" \
         "0.0.0.0/0 203.0.113.10/26"; do
  if se_solapan $p; then echo "$p si"; else echo "$p no"; fi
done''')
        self.assertEqual(salida.splitlines(), [
            '== secundarias', '198.51.100.10/25', '203.0.113.10/26',
            '== entran', 'REDES_USUARIOS 198.51.100.10/25', 'RED_MONITORIZACION 203.0.113.10/26',
            'ENTRADA_EXTRA 203.0.113.10/26',
            '== usuarios, cualquiera', 'REDES_USUARIOS 198.51.100.10/25 203.0.113.10/26',
            '== sin principal',
            '192.0.2.0/24 192.0.2.16/28 si', '192.0.2.16/28 192.0.2.0/24 si', '192.0.2.20 192.0.2.16/28 si',
            '192.0.2.40 192.0.2.16/28 no', '198.51.100.0/24 198.51.100.200/25 si',
            '198.51.100.70/26 198.51.100.10/25 si', '0.0.0.0/0 203.0.113.10/26 si'])
        # los dos scripts lo avisan
        for script in ('aplica_bastionado.sh', 'comprueba_bastionado.sh'):
            with self.subTest(script):
                self.assertIn('entran_desde_secundarias | while read -r',
                              (BASTIONADO / script).read_text(encoding='utf-8'))

    def test_la_ip_principal_de_este_servidor_fija_y_por_la_que_se_entra(self):
        """Con IP_PRINCIPAL, aplica_bastionado.sh no cambia el SSH ni el cortafuegos (comprueba_principal) si no es de
        este servidor, si la ha dado un DHCP (caduca y, con USA_DHCP="no", el cortafuegos no deja renovarla: el SSH y la
        web, que solo contestan en ella, se quedarían sin IP; antes solo avisaba) o si la sesión ha entrado por otra."""
        salida = self.bash(r'''
ip() {
  [ "$*" = "-o -4 addr show scope global" ] || return 0
  printf '%s\n' '2: eth0    inet 192.0.2.10/24 brd 192.0.2.255 scope global eth0\       valid_lft forever' \
    '2: eth0    inet 198.51.100.10/25 brd 198.51.100.127 scope global eth0\       valid_lft forever' \
    '3: eth1    inet 203.0.113.50/24 brd 203.0.113.255 scope global dynamic eth1\       valid_lft 85000sec'
}
servidor_ssh() { echo "$SESION"; }
''' + self.funcion('comprueba_principal') + r'''
for caso in 192.0.2.10: 192.0.2.10:192.0.2.10 192.0.2.10:198.51.100.10 203.0.113.50: 203.0.113.50:203.0.113.50 \
            203.0.113.99: :198.51.100.10; do
  IFS=: read -r IP_PRINCIPAL SESION <<<"$caso"
  if r=$(comprueba_principal); then echo "$caso sigue"; else echo "$caso para:$r"; fi
done''')
        lineas = salida.splitlines()
        self.assertEqual([x.split(':   ')[0] for x in lineas], [
            '192.0.2.10: sigue', '192.0.2.10:192.0.2.10 sigue', '192.0.2.10:198.51.100.10 para',
            '203.0.113.50: para', '203.0.113.50:203.0.113.50 para', '203.0.113.99: para', ':198.51.100.10 sigue'])
        self.assertIn('Esta sesión ha entrado por 198.51.100.10 y lo nuevo solo deja entrar por IP_PRINCIPAL',
                      lineas[2])
        for n in (3, 4):
            self.assertIn('IP_PRINCIPAL (203.0.113.50) la ha dado un DHCP (ip -4 addr: dynamic) y caduca', lineas[n])
        self.assertIn('IP_PRINCIPAL (203.0.113.99) no es de este servidor', lineas[5])
        # el SSH y el cortafuegos la miran antes de cambiar nada
        self.assertIn('if ! comprueba_ssh || ! comprueba_principal; then', self.funcion('parte_ssh'))
        self.assertIn('comprueba_principal', self.funcion('comprueba_origen'))
        self.assertIn('if ! comprueba_origen; then', self.funcion('parte_cortafuegos'))

    def test_los_avisos_de_la_red_antes_de_aplicar(self):
        """avisos_red (aplica_bastionado.sh, antes de cambiar nada si va el SSH o el cortafuegos): lo que no está en la
        configuración de la red no vuelve al reiniciar (la principal, sobre todo: el SSH y la web solo contestan en
        ella), también una ruta a un solo equipo (sin máscara), y quien entra a la principal desde la red de una
        secundaria. Los avisos se cuentan también dentro de «... | while» (lastpipe)."""
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'interfaces').write_text(
                'auto eth0\niface eth0 inet static\n    address 192.0.2.10/24\n    gateway 192.0.2.1\n'
                '    up ip route add 203.0.113.128/25 via 192.0.2.1\n    up ip route add 203.0.113.5 via 192.0.2.254\n'
                'iface eth0 inet static\n    address 198.51.100.10/25\n')
            Path(d, '.env').write_text('IP_SERVICIO=192.0.2.10\n')
            codigo = r'''
ip() {
  case "$*" in
    "-o -4 addr show scope global")
      printf '%s\n' '2: eth0    inet 192.0.2.10/24 brd 192.0.2.255 scope global eth0\       valid_lft forever' \
        '2: eth0    inet 198.51.100.10/25 brd 198.51.100.127 scope global eth0\       valid_lft forever' \
        '2: eth0    inet 203.0.113.10/26 brd 203.0.113.63 scope global eth0\       valid_lft forever' ;;
    "-4 route show exact 203.0.113.128/25") echo '203.0.113.128/25 via 192.0.2.1 dev eth0' ;;
    "-4 route show exact 203.0.113.5") echo '203.0.113.5 via 192.0.2.254 dev eth0' ;;
    "-4 route show exact 198.51.100.128/25") echo '198.51.100.128/25 via 192.0.2.254 dev eth0' ;;
  esac
}
''' + self.funcion('avisos_red') + f'''
AVISOS=0 USA_DHCP=no INVENTARIO_DIR="{d}" IP_PRINCIPAL=192.0.2.10 IPS_SECUNDARIAS="198.51.100.10/25 203.0.113.10/26"
RANGOS_ESCANEO="198.51.100.0/25 203.0.113.0/26" RED_ADMIN=192.0.2.16/28 RED_MONITORIZACION="" RECOGIDA_IP=""
REDES_USUARIOS="192.0.2.0/24 198.51.100.0/24" ENTRADA_EXTRA="tcp:203.0.113.40:10050"
RUTAS="203.0.113.128/25:192.0.2.1 203.0.113.5:192.0.2.254 198.51.100.128/25:192.0.2.254"
ficheros_red() {{ echo "{d}/interfaces"; }}
echo "== con la configuración de la red"; avisos_red; echo "avisos: $AVISOS"
ficheros_red() {{ :; }}
AVISOS=0 IPS_SECUNDARIAS="" RUTAS="" REDES_USUARIOS="192.0.2.0/24" ENTRADA_EXTRA=""
echo "== sin ella"; avisos_red; echo "avisos: $AVISOS"'''
            salida = self.bash(codigo)
        con, sin = salida.split('== sin ella\n')
        avisos = [x.split(':', 2)[1].strip() for x in con.splitlines() if 'AVISO:' in x]
        self.assertEqual(avisos, [
            'IPS_SECUNDARIAS', 'RUTAS',
            'REDES_USUARIOS tiene equipos en la red de una IP secundaria (198.51.100.10/25)',
            'ENTRADA_EXTRA tiene equipos en la red de una IP secundaria (203.0.113.10/26)'], con)
        self.assertIn(f'IPS_SECUNDARIAS: 203.0.113.10/26 no está en la configuración de la red ({d}/interfaces): al '
                      'reiniciar no vuelve', con)
        self.assertIn('RUTAS: la ruta a 198.51.100.128/25 por 192.0.2.254 no está en la configuración de la red', con)
        self.assertNotIn('203.0.113.5', con)
        self.assertIn('avisos: 4', con)
        # sin ficheros de la red: la principal no vuelve; y las dos de la tarjeta que no están en bastionado.conf
        self.assertIn('IP_PRINCIPAL (192.0.2.10) no está en la configuración de la red (no hay ficheros de ifupdown, '
                      'systemd-networkd, netplan ni NetworkManager): al reiniciar no vuelve', sin)
        self.assertIn('avisos: 3', sin)

    def test_los_avisos_de_la_red_antes_de_cambiar_el_ssh(self):
        """avisos_red va una sola vez, antes de la primera parte, si va el SSH o el cortafuegos (también con --solo
        ssh): el SSH ya pone ListenAddress IP_PRINCIPAL. Iba dentro del cortafuegos, que va detrás del SSH: con «--solo
        ssh,cortafuegos --aplicar», el aviso de una principal que no está en la configuración de la red salía con el
        SSH ya cambiado, y con --solo ssh, nunca (al reiniciar, sshd no tiene dónde escuchar: a la consola)."""
        aplica = (BASTIONADO / 'aplica_bastionado.sh').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'(?m)^ *avisos_red$', aplica), ['  avisos_red'])
        for parte in ('parte_ssh', 'parte_cortafuegos'):
            self.assertNotIn('avisos_red', self.funcion(parte))
        antes_de_las_partes = aplica.split('\nfor parte in $PARTES; do\n', 1)[0]
        bloque = antes_de_las_partes[antes_de_las_partes.rindex('\nif [ -z "$SOLO" ]'):]
        self.assertIn('  avisos_red\n', bloque)

        def salida(solo, con_avisos=True):
            return self.bash('avisos_red() { [ -z "$CON" ] || aviso "IP_PRINCIPAL no está en la configuración"; }\n'
                             f'CON="{"si" if con_avisos else ""}" SOLO="{solo}"\n{bloque}\necho "avisos: $AVISOS"')
        con = '\n== la red del servidor\n   AVISO: IP_PRINCIPAL no está en la configuración\navisos: 1\n'
        for solo in ('', 'ssh', 'cortafuegos', 'apt,ssh', 'ssh,cortafuegos'):
            with self.subTest(solo=solo):
                self.assertEqual(salida(solo), con)
        self.assertEqual(salida('ssh', con_avisos=False), '\n== la red del servidor\n   Sin avisos.\navisos: 0\n')
        for solo in ('apt', 'sudo,aide', 'sshd'):
            with self.subTest(solo=solo):
                self.assertEqual(salida(solo), 'avisos: 0\n')

    def test_las_instrucciones_de_la_prueba_a_la_ip_principal(self):
        """La sesión nueva para confirmar, a la IP principal (el SSH solo contesta en ella: un nombre que lleve a una
        secundaria no entra) y, si hay quien entra desde la red de una secundaria, probarlo desde allí."""
        codigo = r'''
ip() {
  [ "$*" = "-o -4 addr show scope global" ] || return 0
  printf '%s\n' '2: eth0    inet 192.0.2.10/24 brd 192.0.2.255 scope global eth0\       valid_lft forever' \
    '2: eth0    inet 198.51.100.10/25 brd 198.51.100.127 scope global eth0\       valid_lft forever'
}
AQUI=/srv/inventario/bastionado MINUTOS_CONFIRMAR=5 SUDO_USER=admin1 IPS_SECUNDARIAS=198.51.100.10/25
RED_ADMIN=192.0.2.16/28 RED_MONITORIZACION="" RECOGIDA_IP="" ENTRADA_EXTRA=""
''' + self.funcion('instrucciones_prueba') + r'''
A_PRUEBA=(ssh cortafuegos)
echo "== principal"; IP_PRINCIPAL=192.0.2.10 REDES_USUARIOS=192.0.2.0/24; instrucciones_prueba
echo "== desde una secundaria"; REDES_USUARIOS="192.0.2.0/24 198.51.100.0/24"; instrucciones_prueba
echo "== solo sudo"; A_PRUEBA=(sudo); instrucciones_prueba
echo "== una sola IP"; A_PRUEBA=(ssh cortafuegos) IP_PRINCIPAL=""; instrucciones_prueba'''
        partes = dict(re.findall(r'(?ms)^== ([^\n]+)\n(.*?)(?=^== |\Z)', self.bash(codigo)))
        self.assertIn('ssh -o ControlMaster=no -o ControlPath=none admin1@192.0.2.10\n', partes['principal'])
        self.assertIn('un nombre que lleve a una secundaria no entra', partes['principal'])
        self.assertNotIn('red de una IP secundaria', partes['principal'])
        self.assertIn('Y desde un puesto de la red de una IP secundaria (el AVISO de arriba): la web y el SSH a '
                      '192.0.2.10', partes['desde una secundaria'])
        self.assertIn('nc -zv -w 5 192.0.2.10 443', partes['desde una secundaria'])
        self.assertNotIn('red de una IP secundaria', partes['solo sudo'])
        self.assertIn('admin1@este_servidor\n', partes['una sola IP'])
        self.assertNotIn('secundaria', partes['una sola IP'])

    def test_un_valor_del_env_sin_cargarlo(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, '.env').write_text('IP_SERVICIO=192.0.2.10\nPUERTO_HTTPS=443\nexport IP_SERVICIO="192.0.2.11"\n'
                                       '# IP_SERVICIO=203.0.113.1\n')
            salida = self.bash(f'INVENTARIO_DIR={d}; echo "[$(valor_env IP_SERVICIO)] [$(valor_env NO_ESTA)]"; '
                               f'INVENTARIO_DIR={d}/no; echo "[$(valor_env IP_SERVICIO)]"')
        self.assertEqual(salida.splitlines(), ['[192.0.2.11] []', '[]'])
