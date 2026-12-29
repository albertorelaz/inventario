"""
Lo que va en el servidor (docker/): el proxy, compose.yaml y los scripts, y lo que publica el pipeline para comprobar
las imágenes (su huella). Se comprueba leyendo los ficheros, sin Docker, o lanzando los scripts con un docker de
mentira (actualizar.sh, comprueba_imagen.sh y el paso del pipeline que saca las huellas); lo que solo se ve con las
imágenes construidas (Trivy, nginx -t, las redirecciones) o con Docker de verdad (docker/local/pipeline.sh, un registro
local, docker save/load) lo comprueba quien cambia esos ficheros, y lo apunta en el commit.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

RAIZ = Path(settings.BASE_DIR)
DOCKER = RAIZ / 'docker'
PROXY = DOCKER / 'proxy'
SERVIDOR = DOCKER / 'servidor'
COMPOSE = SERVIDOR / 'compose.yaml'
PIPELINE = RAIZ / '.github' / 'workflows' / 'pipeline.yml'


def bloques_server(conf):
    """Los bloques server { ... } de una configuración de nginx (sin comentarios), con sus directivas."""
    conf = re.sub(r'#[^\n]*', '', conf)
    bloques = []
    for inicio in re.finditer(r'\bserver\s*\{', conf):
        nivel, i = 1, inicio.end()
        while nivel:
            nivel += {'{': 1, '}': -1}.get(conf[i], 0)
            i += 1
        cuerpo = conf[inicio.end():i - 1]
        # solo las directivas del propio server, no las de sus location
        sin_location = re.sub(r'\blocation\b[^{]*\{[^{}]*\}', '', cuerpo)
        bloques.append([' '.join(d.split()) for d in sin_location.split(';') if d.strip()])
    return bloques


def servicios(compose):
    """{servicio: sus líneas} de compose.yaml, leído como texto (PyYAML no está en requirements)."""
    salida, actual, dentro = {}, None, False
    for linea in compose.splitlines():
        if not linea.strip() or linea.lstrip().startswith('#'):
            continue
        if not linea.startswith(' '):
            dentro, actual = linea.startswith('services:'), None
        elif dentro and re.match(r'^  [\w-]+:\s*$', linea):
            actual = linea.strip()[:-1]
            salida[actual] = []
        elif dentro and actual:
            salida[actual].append(linea.strip())
    return salida


def path_sin(carpeta, *quitar):
    """Un PATH como el de ahora, pero sin esas órdenes (como un servidor que no las tiene): una carpeta con un enlace
    a cada una de las demás."""
    carpeta.mkdir(parents=True, exist_ok=True)
    for directorio in os.environ['PATH'].split(os.pathsep):
        if not os.path.isdir(directorio):
            continue
        for nombre in os.listdir(directorio):
            ruta, enlace = Path(directorio) / nombre, carpeta / nombre
            if nombre not in quitar and not enlace.exists() and os.access(ruta, os.X_OK) and ruta.is_file():
                enlace.symlink_to(ruta)
    return str(carpeta)


def ancla(compose, nombre):
    """Las líneas de un bloque x-<nombre>: &<nombre> del principio de compose.yaml."""
    lineas = compose.split(f'x-{nombre}: &{nombre}\n', 1)[1].split('\n\n', 1)[0].splitlines()
    return [linea.strip() for linea in lineas if linea.strip() and not linea.lstrip().startswith('#')]


class Proxy(SimpleTestCase):
    def test_los_puertos_de_la_redireccion_mandan_a_https(self):
        """Un server en 8443 y 8444 que solo redirige, con el mismo certificado que el del 443."""
        bloques = bloques_server((PROXY / 'nginx.conf').read_text(encoding='utf-8'))
        principal = [b for b in bloques if 'listen 443 ssl default_server' in b]
        redirige = [b for b in bloques if 'listen 8443 ssl' in b]
        self.assertEqual(len(principal), 1)
        self.assertEqual(len(redirige), 1)
        principal, redirige = principal[0], redirige[0]
        self.assertIn('listen 8444 ssl', redirige)
        self.assertIn('server_name _', redirige)
        # al puerto HTTPS publicado, como la del 80 (test_las_redirecciones_al_puerto_https_publicado)
        self.assertIn('return 301 https://$host$puerto_https$request_uri', redirige)
        # server_tokens y los ajustes de TLS van fuera de los server, para todos (tests_seguridad_proxy.py)
        for directiva in ('ssl_certificate ', 'ssl_certificate_key ', 'ssl_protocols ', 'server_tokens '):
            with self.subTest(directiva):
                self.assertEqual([d for d in redirige if d.startswith(directiva)],
                                 [d for d in principal if d.startswith(directiva)])
        self.assertFalse([d for d in redirige if d.startswith(('proxy_pass', 'location'))])
        # nadie más escucha en esos puertos
        for bloque in bloques:
            if bloque is not redirige:
                self.assertFalse([d for d in bloque if re.match(r'listen 844[34]\b', d)])

    def test_las_redirecciones_al_puerto_https_publicado(self):
        """El 80 y los puertos de la redirección mandan a https en el puerto publicado (PUERTO_HTTPS): en una segunda
        instalación (9443) o en el PC, no al 443 de otra. nginx no lee el entorno: puerto-https.sh, al arrancar, deja
        «:<puerto>» en $puerto_https en un fichero de /tmp que incluyen; con el 443, nada."""
        bloques = bloques_server((PROXY / 'nginx.conf').read_text(encoding='utf-8'))
        redirigen = [b for b in bloques if any(d.startswith('return 301') for d in b)]
        self.assertEqual(len(redirigen), 2)
        self.assertIn('listen 80 default_server', redirigen[0])
        for bloque in redirigen:
            with self.subTest(bloque[0]):
                pasos = [d for d in bloque if d.startswith(('set ', 'include ', 'return '))]
                self.assertEqual(pasos, ['set $puerto_https ""', 'include /tmp/inventario/puerto_https*.conf',
                                         'return 301 https://$host$puerto_https$request_uri'])
        # la imagen lo lanza al arrancar, y compose.yaml le pasa el puerto (al proxy y a la redirección, por su ancla)
        dockerfile = (PROXY / 'Dockerfile').read_text(encoding='utf-8')
        self.assertIn('\nCOPY --chmod=755 puerto-https.sh /docker-entrypoint.d/40-puerto-https.sh\n', dockerfile)
        compose = COMPOSE.read_text(encoding='utf-8')
        self.assertIn('PUERTO_HTTPS: ${PUERTO_HTTPS:-443}', ancla(compose, 'proxy'))
        self.assertIn('"${IP_SERVICIO:+${IP_SERVICIO}:}${PUERTO_HTTPS:-443}:443"', compose)
        # lo que deja, con cada puerto (en otra carpeta: en el contenedor, /tmp/inventario)
        script = (PROXY / 'puerto-https.sh').read_text(encoding='utf-8')
        self.assertIn('\ndestino=/tmp/inventario\n', script)
        carpeta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        prueba = carpeta / 'puerto-https.sh'
        prueba.write_text(script.replace('destino=/tmp/inventario', f'destino={carpeta}/inventario'))
        fichero = carpeta / 'inventario' / 'puerto_https.conf'
        for puerto, queda in (('9443', 'set $puerto_https ":9443";\n'), ('443', None), ('', None), (None, None),
                              ('9443; return 302 https://example.org', None), ('70000', None), ('0443', None)):
            with self.subTest(puerto=puerto):
                fichero.unlink(missing_ok=True)
                entorno = {k: v for k, v in os.environ.items() if k != 'PUERTO_HTTPS'}
                if puerto is not None:
                    entorno['PUERTO_HTTPS'] = puerto
                r = subprocess.run(['sh', str(prueba)], capture_output=True, text=True, env=entorno)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '', ''))
                self.assertEqual(fichero.read_text() if fichero.exists() else None, queda)
        # si no puede escribir, tampoco falla (el proxy no arrancaría)
        fichero.parent.rmdir()
        fichero.parent.write_text('no es una carpeta')
        r = subprocess.run(['sh', str(prueba)], capture_output=True, text=True,
                           env={**os.environ, 'PUERTO_HTTPS': '9443'})
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_la_aplicacion_con_tls_13_y_su_certificado(self):
        """Las tres location (todo, las de entrar y la de las sondas) mandan a https://web:8000 (por la variable: el
        nombre se resuelve en cada petición), con TLS 1.3, comprobando el certificado de web con la autoridad interna y
        el nombre web, y enseñando el del proxy. Van en el server del 443 (para las tres); la redirección no habla con
        web."""
        conf = (PROXY / 'nginx.conf').read_text(encoding='utf-8')
        bloques = bloques_server(conf)
        [principal] = [b for b in bloques if 'listen 443 ssl default_server' in b]
        self.assertIn('set $web https://web:8000', principal)
        self.assertNotIn('http://web', conf)
        sin_comentarios = re.sub(r'#[^\n]*', '', conf)
        self.assertEqual(re.findall(r'proxy_pass (\S+);', sin_comentarios), ['$web', '$web', '$web'])
        for directiva in ('proxy_ssl_protocols TLSv1.3', 'proxy_ssl_verify on', 'proxy_ssl_verify_depth 1',
                          'proxy_ssl_trusted_certificate /etc/nginx/certs-internos/ca.crt', 'proxy_ssl_name web',
                          'proxy_ssl_server_name on', 'proxy_ssl_session_reuse on',
                          'proxy_ssl_certificate /etc/nginx/certs-internos/proxy.crt',
                          'proxy_ssl_certificate_key /etc/nginx/certs-internos/proxy.key'):
            with self.subTest(directiva):
                self.assertIn(directiva, principal)
        # ninguna location lo cambia por su cuenta, y fuera del 443 no hay
        self.assertEqual(len(re.findall(r'\bproxy_ssl_', sin_comentarios)), 9)
        for bloque in bloques:
            if bloque is not principal:
                self.assertFalse([d for d in bloque if d.startswith('proxy_ssl')])

    def test_nginx_sale_de_nginx_org_y_de_la_rama_de_la_base(self):
        dockerfile = (PROXY / 'Dockerfile').read_text(encoding='utf-8')
        self.assertRegex(dockerfile, r'(?m)^FROM nginxinc/nginx-unprivileged:\d+\.\d+-alpine-slim@sha256:[0-9a-f]{64}$')
        self.assertIn('@nginx https://nginx.org/packages/mainline/alpine/v', dockerfile)
        self.assertIn('apk upgrade --no-cache', dockerfile)
        self.assertIn('apk add --no-cache --upgrade "nginx@nginx~${NGINX_VERSION%.*}"', dockerfile)
        self.assertEqual(len(re.findall(r'(?m)^RUN ', dockerfile)), 1)
        # se construye y corre sin root
        self.assertEqual(re.findall(r'(?m)^USER .*$', dockerfile), ['USER root', 'USER 101'])


class Compose(SimpleTestCase):
    def setUp(self):
        self.compose = COMPOSE.read_text(encoding='utf-8')
        self.servicios = servicios(self.compose)

    def test_los_servicios(self):
        self.assertEqual(sorted(self.servicios),
                         ['db', 'descubrimiento', 'lecturas', 'proxy', 'redireccion', 'tareas', 'web'])

    def test_la_redireccion_solo_con_su_perfil(self):
        redireccion = self.servicios['redireccion']
        self.assertIn('<<: *proxy', redireccion)
        self.assertIn('profiles: [redireccion]', redireccion)
        self.assertIn('- "${IP_SERVICIO:+${IP_SERVICIO}:}${PUERTO_REDIRECCION_1:-8443}:8443"', redireccion)
        self.assertIn('- "${IP_SERVICIO:+${IP_SERVICIO}:}${PUERTO_REDIRECCION_2:-8444}:8444"', redireccion)
        self.assertFalse([linea for linea in redireccion if linea.startswith('depends_on')])
        self.assertFalse([linea for linea in redireccion if re.search(r':(80|443)"$', linea)])

    def test_el_proxy_sigue_solo_en_80_y_443(self):
        proxy = self.servicios['proxy']
        self.assertIn('<<: *proxy', proxy)
        self.assertEqual([linea for linea in proxy if linea.startswith('- "')],
                         ['- "${IP_SERVICIO:+${IP_SERVICIO}:}${PUERTO_HTTP:-80}:80"',
                          '- "${IP_SERVICIO:+${IP_SERVICIO}:}${PUERTO_HTTPS:-443}:443"'])
        self.assertFalse([linea for linea in proxy if linea.startswith('profiles')])

    def test_lo_comun_del_proxy_va_en_su_ancla(self):
        comun = ancla(self.compose, 'proxy')
        for linea in ('image: ${INVENTARIO_PROXY_IMAGEN:?falta INVENTARIO_PROXY_IMAGEN en .env}',
                      'restart: unless-stopped', 'read_only: true', 'tmpfs: ["/tmp:size=64m"]',
                      'security_opt: ["no-new-privileges:true"]', 'cap_drop: [ALL]', 'TZ: ${TZ:-Europe/Madrid}',
                      '- ./certs:/etc/nginx/certs:ro'):
            with self.subTest(linea):
                self.assertIn(linea, comun)
        self.assertFalse([linea for linea in comun if linea.startswith(('ports', 'profiles', 'depends_on'))])

    def test_las_imagenes_son_las_que_compara_comprueba_imagen(self):
        """comprueba_imagen.sh compara las de INVENTARIO_IMAGEN, INVENTARIO_PROXY_IMAGEN e INVENTARIO_BD_IMAGEN
        (docs/guia/huella-de-las-imagenes.md): las de x-app (web, descubrimiento, tareas y lecturas), x-proxy (proxy y
        redireccion) y la de db, cada una en su grupo (las que arrancan las lee de docker compose)."""
        self.assertIn('image: ${INVENTARIO_IMAGEN:?falta INVENTARIO_IMAGEN en .env}', ancla(self.compose, 'app'))
        self.assertIn('image: ${INVENTARIO_PROXY_IMAGEN:?falta INVENTARIO_PROXY_IMAGEN en .env}',
                      ancla(self.compose, 'proxy'))
        comprueba = (SERVIDOR / 'comprueba_imagen.sh').read_text(encoding='utf-8')
        grupos = re.findall(r'"([A-Z_]+)\|(\w+)\|[^|"]+\|([\w ]+)\|[^|"]+"', comprueba)
        self.assertEqual(grupos, [('IMAGEN', 'web', 'web descubrimiento tareas lecturas'),
                                  ('PROXY_IMAGEN', 'proxy', 'proxy redireccion'), ('BD_IMAGEN', 'db', 'db')])
        self.assertEqual(sorted(' '.join(g[2] for g in grupos).split()), sorted(self.servicios))
        for variable, ancla_, servicios_ in (('IMAGEN', 'app', 'web descubrimiento tareas lecturas'),
                                             ('PROXY_IMAGEN', 'proxy', 'proxy redireccion')):
            for servicio in servicios_.split():
                with self.subTest(servicio):
                    self.assertIn(f'<<: *{ancla_}', self.servicios[servicio])
                    self.assertFalse([linea for linea in self.servicios[servicio] if linea.startswith('image:')])
        # la base: la de INVENTARIO_BD_IMAGEN o, sin ella, la que también da por buena comprueba_imagen.sh
        self.assertEqual([linea for linea in self.servicios['db'] if linea.startswith('image:')],
                         ['image: ${INVENTARIO_BD_IMAGEN:-postgres:19}'])
        self.assertIn('\nBASE_DE_COMPOSE=postgres:19 ', comprueba)

    def test_el_puerto_de_la_base_se_puede_cambiar(self):
        """Una segunda instalación en el mismo servidor no puede publicar la base en el mismo puerto."""
        self.assertIn('- "127.0.0.1:${PUERTO_BD:-5433}:5432"', self.servicios['db'])
        self.assertIn('INVENTARIO_BD_PUERTO: "${PUERTO_BD:-5433}"', self.servicios['descubrimiento'])

    def test_la_web_tiene_lo_de_la_copia_de_antes_de_sobrescribir(self):
        """importacion/copia.py: la clave pública, solo para leer, y la carpeta de las copias, en las rutas que dicen
        sus dos variables, en web (importa_global --sobrescribir y lo que falta, en la página) y en tareas (la copia de
        antes de sobrescribir desde la página). Las carpetas del servidor son las que preparan clave_copias.sh y
        actualizar.sh. El descubrimiento (que no sobrescribe) no las ve."""
        for servicio in ('web', 'tareas'):
            with self.subTest(servicio):
                lineas = self.servicios[servicio]
                variables = dict(linea.split(': ', 1) for linea in lineas if linea.startswith('INVENTARIO_COPIAS_'))
                montajes = {destino: (origen, resto) for origen, destino, *resto in
                            (linea[2:].split(':') for linea in lineas if linea.startswith('- ./'))
                            if 'copias' in origen}
                self.assertEqual(variables, {'INVENTARIO_COPIAS_CLAVE_PUBLICA': '/clave-copias/clave-publica.asc',
                                             'INVENTARIO_COPIAS_CARPETA': '/copias'})
                self.assertEqual(montajes, {'/clave-copias': ('./clave-copias', ['ro']), '/copias': ('./copias', [])})
        self.assertIn('PUBLICA=${CLAVE_PUBLICA:-$(dirname "$(realpath "$0")")/clave-copias}',
                      (SERVIDOR / 'clave_copias.sh').read_text(encoding='utf-8'))
        self.assertIn('\nmkdir -p copias\n', (SERVIDOR / 'actualizar.sh').read_text(encoding='utf-8'))
        for otro in ('descubrimiento', 'lecturas', 'proxy', 'redireccion', 'db'):
            self.assertFalse([linea for linea in self.servicios[otro] if 'copias' in linea], otro)
        self.assertFalse([linea for linea in ancla(self.compose, 'app') if 'copias' in linea])

    def test_las_variables_estan_en_el_readme_y_en_env_ejemplo(self):
        """Las de compose.yaml y env.ejemplo (también las de sus comentarios), en la tabla de variables del README."""
        readme = (RAIZ / 'README.md').read_text(encoding='utf-8').split('### Variables de entorno', 1)[1]
        tabla = set(re.findall(r'`([A-Z][A-Z0-9_]+)`', readme.split('\n## ', 1)[0]))
        ejemplo = (SERVIDOR / 'env.ejemplo').read_text(encoding='utf-8')
        en_ejemplo = set(re.findall(r'(?m)^(?:#\s+)?([A-Z][A-Z0-9_]+)=', ejemplo))
        en_compose = set(re.findall(r'\$\{([A-Z][A-Z0-9_]+)', self.compose))
        self.assertGreater(len(en_ejemplo), 10)
        self.assertEqual(sorted((en_ejemplo | en_compose) - tabla), [])
        # la clave de cifrado va vacía (la pone actualizar.sh); una segunda instalación, con otro proyecto
        self.assertRegex(ejemplo, r'(?m)^INVENTARIO_CLAVE_CIFRADO=$')
        # IP_SERVICIO, vacía pero puesta (abajo)
        self.assertRegex(ejemplo, r'(?m)^IP_SERVICIO=$')
        self.assertRegex(ejemplo, r'(?m)^#\s+COMPOSE_PROJECT_NAME=\S+$')
        for texto in ('redireccion', 'PUERTO_REDIRECCION_1', 'PUERTO_REDIRECCION_2', 'sin descubrimiento ni redireccion'):
            self.assertIn(texto, ejemplo)

    def test_compose_no_avisa_de_variables_sin_poner(self):
        """Las variables que compose.yaml usa sin valor de serie (${X} o ${X:+...}) van en env.ejemplo sin comentar,
        aunque sea vacías: si no están en el .env, Docker Compose avisa en cada orden («The "IP_SERVICIO" variable is
        not set. Defaulting to a blank string.», cuatro veces con el 2.26 de Debian), también en actualizar.sh."""
        ejemplo = (SERVIDOR / 'env.ejemplo').read_text(encoding='utf-8')
        sin_valor = set(re.findall(r'\$\{([A-Z][A-Z0-9_]*)(?:\}|:\+)', self.compose))
        self.assertIn('IP_SERVICIO', sin_valor)
        for variable in sorted(sin_valor):
            with self.subTest(variable):
                self.assertRegex(ejemplo, rf'(?m)^{variable}=')

    def test_la_zona_horaria_es_la_del_env(self):
        """Ningún servicio lleva una zona horaria fija: la web y el descubrimiento leen TZ del .env (env_file), y la
        base y el proxy (también la redirección, por su ancla), la misma TZ del .env, con Europe/Madrid si no la dice.
        Así los registros de nginx y de PostgreSQL van en la misma hora que la aplicación."""
        self.assertNotRegex(self.compose, r'(?m)^\s*TZ:\s*[\'"]?[A-Za-z]')
        self.assertIn('env_file: .env', ancla(self.compose, 'app'))
        self.assertIn('TZ: ${TZ:-Europe/Madrid}', ancla(self.compose, 'proxy'))
        self.assertIn('TZ: ${TZ:-Europe/Madrid}', self.servicios['db'])
        for servicio in ('proxy', 'redireccion'):
            self.assertIn('<<: *proxy', self.servicios[servicio])
            self.assertFalse([linea for linea in self.servicios[servicio] if linea.startswith('TZ:')], servicio)
        self.assertRegex((SERVIDOR / 'env.ejemplo').read_text(encoding='utf-8'), r'(?m)^TZ=\S+$')

    def test_los_certificados_internos(self):
        """Del proxy a web, TLS con los certificados de certs-internos/ (nucleo/certificados_internos.py): cada uno ve
        solo su parte y solo para leer (web, su certificado y su clave en la carpeta de INVENTARIO_CERTS_INTERNOS de la
        imagen; el proxy, y la redirección por su ancla, los suyos donde los lee nginx.conf), nadie ve la carpeta
        entera (la clave de la autoridad) y los demás servicios, nada."""
        web = '- ./certs-internos/web:/certs-internos:ro'
        proxy = '- ./certs-internos/proxy:/etc/nginx/certs-internos:ro'
        self.assertIn(web, self.servicios['web'])
        self.assertIn(proxy, ancla(self.compose, 'proxy'))
        for servicio in ('proxy', 'redireccion'):
            self.assertIn('<<: *proxy', self.servicios[servicio])
        montajes = [linea for linea in self.compose.splitlines() if 'certs-internos' in linea
                    and not linea.lstrip().startswith('#')]
        self.assertEqual(sorted(linea.strip() for linea in montajes if linea.strip().startswith('- ')),
                         sorted([web, proxy]))
        for otro in ('tareas', 'lecturas', 'descubrimiento', 'db'):
            self.assertFalse([linea for linea in self.servicios[otro] if 'certs-internos' in linea], otro)
        self.assertFalse([linea for linea in ancla(self.compose, 'app') if 'certs-internos' in linea])
        self.assertIn('INVENTARIO_CERTS_INTERNOS=/certs-internos',
                      (RAIZ / 'Dockerfile').read_text(encoding='utf-8'))
        nginx = (PROXY / 'nginx.conf').read_text(encoding='utf-8')
        for fichero in ('ca.crt', 'proxy.crt', 'proxy.key'):
            self.assertIn(f' /etc/nginx/certs-internos/{fichero};', nginx)

    def test_la_salud_de_web_por_https(self):
        """La comprobación de salud entra por HTTPS (127.0.0.1, en el certificado de web), comprobando el certificado
        con la autoridad y enseñando el de web: sin uno, gunicorn no contesta."""
        [salud] = [linea for linea in self.servicios['web'] if linea.startswith('test: ')]
        for texto in ("ssl.create_default_context(cafile='/certs-internos/ca.crt')",
                      "x.load_cert_chain('/certs-internos/web.crt', '/certs-internos/web.key')",
                      "h.HTTPSConnection('127.0.0.1', 8000, timeout=5, context=x)", "'/cuentas/login/'"):
            self.assertIn(texto, salud)
        self.assertNotIn('HTTPConnection(', salud)
        self.assertNotIn('_create_unverified_context', salud)

    def test_la_cabecera_cuenta_cada_servicio(self):
        cabecera = self.compose.split('\nname:', 1)[0]
        for servicio in self.servicios:
            self.assertRegex(cabecera, rf'(?m)^#   {servicio} ')
        self.assertIn('"redireccion"', cabecera)

    def test_la_aplicacion_entra_en_la_base_sin_superusuario(self):
        """Los contenedores de la aplicación entran con la cuenta «aplicacion» (sin superusuario: cuenta_bd.sh) y su
        contraseña, INVENTARIO_BD_CLAVE_APLICACION, y el descubrimiento con la suya, «escaner» (INVENTARIO_BD_CLAVE_ESCANER,
        y la de la aplicación vacía: el .env le llega entero): cada uno en su environment, que pisa la INVENTARIO_BD_CLAVE
        del .env (env_file), la del superusuario de la base. La base sigue creando a «inventario» con esa."""
        cuentas = {'web': 'aplicacion', 'tareas': 'aplicacion', 'lecturas': 'aplicacion', 'descubrimiento': 'escaner'}
        for servicio, cuenta in cuentas.items():
            with self.subTest(servicio):
                lineas = self.servicios[servicio]
                variable = f'INVENTARIO_BD_CLAVE_{cuenta.upper()}'
                self.assertIn('<<: *app', lineas)
                self.assertIn(f'INVENTARIO_BD_USUARIO: {cuenta}', lineas)
                self.assertIn(f'INVENTARIO_BD_CLAVE: ${{{variable}:?falta {variable} en .env}}', lineas)
                self.assertEqual(len([linea for linea in lineas if linea.startswith('environment:')]), 1)
                # la de la otra cuenta, vacía: el .env les llega entero (env_file)
                otra = 'INVENTARIO_BD_CLAVE_ESCANER' if cuenta == 'aplicacion' else 'INVENTARIO_BD_CLAVE_APLICACION'
                self.assertEqual([linea for linea in lineas if otra in linea], [f'{otra}: ""'])
        self.assertIn('env_file: .env', ancla(self.compose, 'app'))
        self.assertFalse([linea for linea in ancla(self.compose, 'app') if 'INVENTARIO_BD' in linea])
        db = self.servicios['db']
        self.assertIn('POSTGRES_USER: inventario', db)
        self.assertIn('POSTGRES_PASSWORD: ${INVENTARIO_BD_CLAVE:?falta INVENTARIO_BD_CLAVE en .env}', db)
        self.assertFalse([linea for linea in db if 'APLICACION' in linea])
        self.assertIn('test: ["CMD-SHELL", "pg_isready -U inventario -d inventario"]', db)
        # solo la base lleva la del superusuario; la del escáner, solo el descubrimiento
        self.assertEqual(len(re.findall(r'\$\{INVENTARIO_BD_CLAVE[:}]', self.compose)), 1)
        self.assertEqual(len(re.findall(r'\$\{INVENTARIO_BD_CLAVE_ESCANER[:}]', self.compose)), 1)
        self.assertIn('cuenta_bd.sh', self.compose.split('\nname:', 1)[0])

    @unittest.skipUnless(shutil.which('docker') and subprocess.run(['docker', 'compose', 'version'],
                                                                    capture_output=True, check=False).returncode == 0,
                         'sin docker compose')
    def test_docker_compose_no_le_da_la_clave_del_superusuario_a_la_aplicacion(self):
        """Lo que ve docker compose (con todos los perfiles): ningún contenedor de la aplicación lleva la contraseña
        del superusuario de la base, sino la de su cuenta (el descubrimiento, la del escáner, y no la de la aplicación);
        sin ellas en el .env, no arranca nada."""
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        shutil.copy(COMPOSE, carpeta)
        superusuario, aplicacion, escaner = 'clave-del-superusuario-' + '3' * 20, '4' * 64, '8' * 64
        env = ('INVENTARIO_IMAGEN=inventario:prueba\nINVENTARIO_PROXY_IMAGEN=proxy:prueba\n'
               f'INVENTARIO_BD_CLAVE={superusuario}\nCOMPOSE_PROFILES=descubrimiento,redireccion\nIP_SERVICIO=\n')
        entorno = {k: v for k, v in os.environ.items() if not k.startswith(('COMPOSE_', 'INVENTARIO_'))}
        orden = ['docker', 'compose', '-p', 'prueba-cuenta', 'config', '--format', 'json']
        claves = f'INVENTARIO_BD_CLAVE_APLICACION={aplicacion}\nINVENTARIO_BD_CLAVE_ESCANER={escaner}\n'
        (carpeta / '.env').write_text(env + claves)
        r = subprocess.run(orden, cwd=carpeta, capture_output=True, text=True, env=entorno, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        configuracion = json.loads(r.stdout)['services']
        self.assertEqual(configuracion['db']['environment']['POSTGRES_USER'], 'inventario')
        self.assertEqual(configuracion['db']['environment']['POSTGRES_PASSWORD'], superusuario)
        for servicio in ('web', 'tareas', 'descubrimiento', 'lecturas'):
            with self.subTest(servicio):
                variables = configuracion[servicio]['environment']
                cuenta, clave, otra = (('escaner', escaner, aplicacion) if servicio == 'descubrimiento'
                                       else ('aplicacion', aplicacion, escaner))
                self.assertEqual((variables['INVENTARIO_BD_USUARIO'], variables['INVENTARIO_BD_CLAVE']),
                                 (cuenta, clave))
                self.assertNotIn(superusuario, json.dumps(configuracion[servicio]))
                # el .env le llega entero (env_file): la otra, vacía en su environment
                self.assertNotIn(otra, json.dumps(variables))
        for servicio in ('proxy', 'redireccion'):
            for clave in (superusuario, aplicacion, escaner):
                self.assertNotIn(clave, json.dumps(configuracion[servicio]))
        # sin ninguna de las dos, docker compose dice la primera que encuentra, y cuál es depende de su versión
        for falta, variables in (('', ('APLICACION', 'ESCANER')),
                                 (f'INVENTARIO_BD_CLAVE_APLICACION={aplicacion}\n', ('ESCANER',)),
                                 ('INVENTARIO_BD_CLAVE_APLICACION=\nINVENTARIO_BD_CLAVE_ESCANER=' + escaner,
                                  ('APLICACION',)),
                                 (claves + 'INVENTARIO_BD_CLAVE_ESCANER=\n', ('ESCANER',))):
            with self.subTest(falta=falta):
                (carpeta / '.env').write_text(env + falta)
                r = subprocess.run(orden, cwd=carpeta, capture_output=True, text=True, env=entorno, check=False)
                self.assertNotEqual(r.returncode, 0)
                self.assertTrue(any(f'falta INVENTARIO_BD_CLAVE_{v} en .env' in r.stderr for v in variables), r.stderr)


class Tareas(SimpleTestCase):
    """El contenedor de la cola de las importaciones (importacion/segundo_plano.py, manage.py atiende_tareas): la imagen
    de la web, siempre en marcha y sin nada que no necesite."""

    def setUp(self):
        self.compose = COMPOSE.read_text(encoding='utf-8')
        self.tareas = servicios(self.compose)['tareas']

    def test_la_misma_imagen_que_la_web_y_sin_permisos(self):
        self.assertIn('<<: *app', self.tareas)
        self.assertIn('command: ["python", "manage.py", "atiende_tareas"]', self.tareas)
        # sin puertos, sin la red del servidor, sin root ni capacidades, y sin perfil: siempre en marcha
        for clave in ('ports', 'network_mode', 'user', 'cap_add', 'profiles', 'healthcheck', 'expose'):
            with self.subTest(clave):
                self.assertFalse([linea for linea in self.tareas if linea.startswith(f'{clave}:')])
        comun = ancla(self.compose, 'app')
        for linea in ('read_only: true', 'cap_drop: [ALL]', 'security_opt: ["no-new-privileges:true"]',
                      'restart: unless-stopped'):
            with self.subTest(linea):
                self.assertIn(linea, comun)

    def test_se_para_bien(self):
        """init (las señales y los pg_dump y gpg de la copia) y el tiempo para acabar: atiende_tareas espera a la tarea
        en marcha ESPERA_AL_PARAR segundos, y Docker la mata a los stop_grace_period."""
        from importacion.management.commands.atiende_tareas import ESPERA_AL_PARAR
        self.assertIn('init: true', self.tareas)
        [gracia] = [linea for linea in self.tareas if linea.startswith('stop_grace_period:')]
        self.assertEqual(gracia, 'stop_grace_period: 30s')
        self.assertLess(ESPERA_AL_PARAR, 30)

    def test_la_base_como_en_la_web(self):
        self.assertIn('INVENTARIO_BD_SERVIDOR: db', self.tareas)
        self.assertIn('INVENTARIO_BD_PUERTO: "5432"', self.tareas)

    def test_la_cabecera_lo_cuenta(self):
        cabecera = self.compose.split('\nname:', 1)[0]
        self.assertRegex(cabecera, r'(?m)^#   tareas +la cola de las importaciones \(manage\.py atiende_tareas\)')
        self.assertIn('limpieza diaria a las 00:00 UTC', ' '.join(cabecera.replace('#', ' ').split()))

    def test_se_para_antes_de_migrar(self):
        """Con el código de antes y la base de después no atiende nada: actualizar.sh y arrancar.sh lo paran antes del
        migrate (y su up lo vuelve a arrancar). actualizar.sh, también la lectura SNMP periódica (arrancar.sh no la
        arranca: va con el descubrimiento)."""
        for script, parada in ((SERVIDOR / 'actualizar.sh', 'tareas lecturas'),
                               (DOCKER / 'local' / 'arrancar.sh', 'tareas')):
            with self.subTest(script.name):
                texto = script.read_text(encoding='utf-8')
                parar = texto.index(f'\ndocker compose stop {parada}\n')
                self.assertLess(parar, texto.index('python manage.py migrate --noinput'))
                self.assertGreater(texto.index('\ndocker compose up -d --remove-orphans'), parar)

    def test_en_el_readme_y_en_env_ejemplo(self):
        readme = (RAIZ / 'README.md').read_text(encoding='utf-8')
        self.assertRegex(readme, r'(?m)^\| `tareas` \| ')
        self.assertRegex(readme, r'(?m)^\| `INVENTARIO_MAX_FILAS_IMPORTACION` \| ')
        self.assertIn('manage.py atiende_tareas', readme.split('## Desarrollar', 1)[1])
        ejemplo = (SERVIDOR / 'env.ejemplo').read_text(encoding='utf-8')
        # el mismo valor que settings pone si no se dice
        defecto = re.search(r"'INVENTARIO_MAX_FILAS_IMPORTACION', ''\)\.strip\(\) or '(\d+)'",
                            (RAIZ / 'config' / 'settings.py').read_text(encoding='utf-8')).group(1)
        self.assertRegex(ejemplo, rf'(?m)^INVENTARIO_MAX_FILAS_IMPORTACION={defecto}$')


class Lecturas(SimpleTestCase):
    """La lectura SNMP periódica (manage.py lecturas_snmp, que lanza lee_snmp): necesita la clave de cifrado de las
    credenciales de los perfiles, así que va en su propio contenedor y no en el descubrimiento (root, red del servidor,
    NET_RAW), que sigue sin ella. Fallaba en producción: el descubrimiento la lanzaba sin la clave y todos los equipos
    con perfil daban «Falta la clave de cifrado del servidor»."""

    def setUp(self):
        self.compose = COMPOSE.read_text(encoding='utf-8')
        self.servicios = servicios(self.compose)
        self.lecturas = self.servicios['lecturas']

    def test_el_descubrimiento_sigue_sin_la_clave(self):
        descubrimiento = self.servicios['descubrimiento']
        self.assertIn('INVENTARIO_CLAVE_CIFRADO: ""', descubrimiento)
        self.assertIn('user: root', descubrimiento)
        self.assertIn('network_mode: host', descubrimiento)

    def test_lecturas_lleva_la_clave_del_env(self):
        """La del .env (env_file del ancla x-app, como web y tareas): sin vaciarla ni ponerle otra."""
        self.assertIn('<<: *app', self.lecturas)
        self.assertIn('env_file: .env', ancla(self.compose, 'app'))
        self.assertFalse([linea for linea in self.lecturas if 'INVENTARIO_CLAVE_CIFRADO' in linea])
        self.assertFalse([linea for linea in self.lecturas if 'INVENTARIO_SECRET_KEY' in linea])
        self.assertFalse([linea for linea in self.lecturas if linea.startswith('env_file:')])
        self.assertFalse([linea for linea in ancla(self.compose, 'app') if 'INVENTARIO_CLAVE_CIFRADO' in linea])

    def test_sin_root_sin_permisos_y_en_la_red_de_los_contenedores(self):
        self.assertIn('command: ["python", "manage.py", "lecturas_snmp"]', self.lecturas)
        # el usuario de la imagen (10001), sin la red del servidor, sin capacidades ni puertos
        for clave in ('user', 'network_mode', 'cap_add', 'ports', 'expose', 'privileged', 'pid', 'ipc'):
            with self.subTest(clave):
                self.assertFalse([linea for linea in self.lecturas if linea.startswith(f'{clave}:')])
        self.assertRegex((RAIZ / 'Dockerfile').read_text(encoding='utf-8'), r'(?m)^USER inventario$')
        comun = ancla(self.compose, 'app')
        for linea in ('read_only: true', 'cap_drop: [ALL]', 'security_opt: ["no-new-privileges:true"]',
                      'restart: unless-stopped'):
            with self.subTest(linea):
                self.assertIn(linea, comun)
        # la base por la red de los contenedores, como la web
        self.assertIn('INVENTARIO_BD_SERVIDOR: db', self.lecturas)
        self.assertIn('INVENTARIO_BD_PUERTO: "5432"', self.lecturas)

    def test_con_el_perfil_del_descubrimiento_y_se_para_bien(self):
        """Como antes, solo con el descubrimiento (una segunda instalación del mismo servidor no lee por SNMP). init
        recoge los lee_snmp; lecturas_snmp espera a la lectura en marcha (periodicas.para) menos que stop_grace_period."""
        from escaner.periodicas import ESPERA_AL_PARAR
        self.assertIn('profiles: [descubrimiento]', self.lecturas)
        self.assertIn('init: true', self.lecturas)
        [gracia] = [linea for linea in self.lecturas if linea.startswith('stop_grace_period:')]
        self.assertEqual(gracia, 'stop_grace_period: 30s')
        self.assertLess(ESPERA_AL_PARAR, 30)

    def test_actualizar_la_arranca_y_la_para_antes_de_migrar(self):
        texto = (SERVIDOR / 'actualizar.sh').read_text(encoding='utf-8')
        parar = texto.index('\ndocker compose stop tareas lecturas\n')
        self.assertLess(parar, texto.index('python manage.py migrate --noinput'))
        self.assertGreater(texto.index('\ndocker compose up -d --remove-orphans'), parar)
        self.assertIn('\nfor servicio in descubrimiento lecturas redireccion; do', texto)

    def test_en_la_cabecera_y_en_env_ejemplo(self):
        cabecera = ' '.join(self.compose.split('\nname:', 1)[0].replace('#', ' ').split())
        self.assertIn('lecturas la lectura SNMP de los equipos con perfil de acceso (manage.py lecturas_snmp', cabecera)
        ejemplo = ' '.join((SERVIDOR / 'env.ejemplo').read_text(encoding='utf-8').replace('#', ' ').split())
        self.assertIn('la lectura SNMP periódica de los equipos con perfil de acceso (el contenedor lecturas)', ejemplo)

    @unittest.skipUnless(shutil.which('docker') and subprocess.run(['docker', 'compose', 'version'],
                                                                    capture_output=True, check=False).returncode == 0,
                         'sin docker compose')
    def test_docker_compose_la_entiende(self):
        """La configuración que ve docker compose (con el perfil del descubrimiento): la clave del .env en lecturas,
        vacía en el descubrimiento; lecturas, sin root, en la red «default» y sin capacidades."""
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        shutil.copy(COMPOSE, carpeta)
        (carpeta / '.env').write_text('INVENTARIO_IMAGEN=inventario:prueba\nINVENTARIO_PROXY_IMAGEN=proxy:prueba\n'
                                      'INVENTARIO_BD_CLAVE=x\nINVENTARIO_CLAVE_CIFRADO=' + '1' * 64 + '\n'
                                      'INVENTARIO_BD_CLAVE_APLICACION=' + '2' * 64 + '\n'
                                      'INVENTARIO_BD_CLAVE_ESCANER=' + '3' * 64 + '\n')
        # sin las variables del entorno: docker compose las pondría antes que las del .env
        entorno = {k: v for k, v in os.environ.items() if not k.startswith(('COMPOSE_', 'INVENTARIO_'))}
        r = subprocess.run(['docker', 'compose', '-p', 'prueba-lecturas', '--profile', 'descubrimiento', 'config',
                            '--format', 'json'], cwd=carpeta, capture_output=True, text=True, env=entorno, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        configuracion = json.loads(r.stdout)['services']
        lecturas, descubrimiento = configuracion['lecturas'], configuracion['descubrimiento']
        self.assertEqual(lecturas['environment']['INVENTARIO_CLAVE_CIFRADO'], '1' * 64)
        self.assertEqual(descubrimiento['environment']['INVENTARIO_CLAVE_CIFRADO'], '')
        self.assertFalse(lecturas.get('user'))
        self.assertFalse(lecturas.get('network_mode'))
        self.assertEqual(list(lecturas['networks']), ['default'])
        self.assertFalse(lecturas.get('cap_add'))
        self.assertEqual(lecturas['cap_drop'], ['ALL'])
        self.assertEqual(lecturas['command'], ['python', 'manage.py', 'lecturas_snmp'])


class DominioFueraDelEnv(SimpleTestCase):
    """Entrar con las cuentas del dominio se configura en la aplicación (Ajustes → Dominio, con la CA pegada en la
    página), no en el .env ni con ficheros del servidor: ningún contenedor monta una carpeta ldap/, env.ejemplo no
    trae variables INVENTARIO_LDAP y ningún código las lee (un .env que todavía las tenga no cambia nada)."""

    def test_ningun_contenedor_monta_una_carpeta_ldap(self):
        compose = COMPOSE.read_text(encoding='utf-8')
        self.assertFalse([linea for linea in compose.splitlines() if 'ldap' in linea.lower()])

    def test_ni_el_env_ni_el_codigo(self):
        ejemplo = (SERVIDOR / 'env.ejemplo').read_text(encoding='utf-8')
        self.assertNotIn('INVENTARIO_LDAP', ejemplo)
        self.assertIn('Ajustes → Dominio', ejemplo)
        fuera = {'.git', '__pycache__', 'node_modules', 'venv', '.venv'}
        leen = [str(ruta.relative_to(RAIZ)) for ruta in RAIZ.rglob('*.py')
                if not fuera & set(ruta.parts) and not ruta.name.startswith('tests')
                and 'INVENTARIO_LDAP' in ruta.read_text(encoding='utf-8')]
        self.assertEqual(leen, [])
        self.assertFalse((RAIZ / 'config' / 'ajustes_ldap.py').exists())


class Imagen(SimpleTestCase):
    def test_la_web_lleva_pg_dump_y_gpg(self):
        """La copia de antes de sobrescribir (importacion/copia.py) se hace en el contenedor web: pg_dump de la versión
        del PostgreSQL de compose.yaml y gpg, en la imagen final. Alpine trae el cliente de cada versión en su
        repositorio (postgresql19-client): sin otro repositorio ni su clave."""
        dockerfile = (RAIZ / 'Dockerfile').read_text(encoding='utf-8')
        final = dockerfile.rsplit('\nFROM ', 1)[1]
        self.assertRegex(final.splitlines()[0], r'^python:[\d.]+-alpine[\d.]+(@sha256:[0-9a-f]{64})?$')
        paquetes = apk_add(final)[0]
        version = re.search(r'(?m)^    image: \$\{INVENTARIO_BD_IMAGEN:-postgres:(\d+)\}$',
                            COMPOSE.read_text(encoding='utf-8')).group(1)
        self.assertEqual(version, '19')
        for paquete in ('gpg', 'gpg-agent', f'postgresql{version}-client'):
            self.assertIn(paquete, paquetes)
        self.assertNotIn('pgdg', dockerfile)
        self.assertNotIn('pgdg', (RAIZ / '.dockerignore').read_text(encoding='utf-8'))
        # la base de la versión de la imagen de la base y la de las pruebas, sobre Alpine como la web
        for fichero in (DOCKER / 'db' / 'Dockerfile', DOCKER / 'seguridad' / 'Dockerfile'):
            with self.subTest(fichero.parent.name):
                self.assertRegex(fichero.read_text(encoding='utf-8'),
                                 rf'(?m)^FROM postgres:{version}-alpine[\d.]+@sha256:[0-9a-f]{{64}}( AS postgres)?$')
        # la carpeta de las copias es del usuario de la imagen
        uid = re.search(r'adduser -S -D -H -u (\d+) ', final).group(1)
        for script in (SERVIDOR / 'actualizar.sh', DOCKER / 'local' / 'arrancar.sh'):
            with self.subTest(script.name):
                self.assertIn(f'\nchown {uid} copias\nchmod 700 copias\n', script.read_text(encoding='utf-8'))

    @unittest.skipUnless(shutil.which('gpg'), 'sin gpg')
    def test_la_clave_de_apt_postgresql_org(self):
        """La clave con la que se comprueba lo que viene de apt.postgresql.org (el pg_dump 19 de las pruebas en el PC,
        docker/local/pipeline.sh) es la del repositorio de PostgreSQL: la huella que publica postgresql.org. Y solo la
        pública."""
        clave = DOCKER / 'pgdg' / 'apt.postgresql.org.asc'
        with tempfile.TemporaryDirectory() as llavero:
            r = subprocess.run(['gpg', '--homedir', llavero, '--batch', '--show-keys', '--with-colons', str(clave)],
                               capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(re.findall(r'(?m)^fpr:+([0-9A-F]{40}):', r.stdout)[0],
                         'B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8')
        texto = clave.read_text(encoding='ascii')
        self.assertTrue(texto.startswith('-----BEGIN PGP PUBLIC KEY BLOCK-----\n'))
        self.assertNotIn('PRIVATE', texto)


def apt_get_install(texto):
    """Los paquetes de cada apt-get install de un script, un pipeline o una etapa del Dockerfile: las palabras que le
    siguen (también tras un «\\» de fin de línea), sin las opciones y hasta el &&, el ||, el ; o la redirección."""
    ordenes = []
    for orden in texto.replace('\\\n', ' ').split('apt-get install')[1:]:
        paquetes = []
        for palabra in orden.split('\n', 1)[0].split():
            if palabra[0] in '&|;>':
                break
            if not palabra.startswith('-'):
                paquetes.append(palabra)
        ordenes.append(paquetes)
    return ordenes


def apk_add(texto):
    """Lo mismo con cada apk add de una etapa del Dockerfile (Alpine)."""
    return apt_get_install(texto.replace('apk add', 'apt-get install'))


class ImagenLdap(SimpleTestCase):
    """python-ldap (llega con django-auth-ldap, para entrar con las cuentas del dominio) no publica ruedas para Linux:
    se compila en la etapa ldap del Dockerfile, con el código fuente de la versión de requirements.txt, descargado
    comprobando su huella, y la imagen final solo lleva la rueda y las librerías con que funciona, sin compilador ni
    -dev. Lo demás se instala como siempre, comprobando la huella de cada fichero."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # {nombre de la etapa: su texto sin comentarios}, partido por sus FROM; la final, sin «AS», con la clave ''
        dockerfile = re.sub(r'(?m)^#.*\n', '', (RAIZ / 'Dockerfile').read_text(encoding='utf-8'))
        cls.etapas = {}
        for etapa in re.split(r'(?m)^FROM ', dockerfile)[1:]:
            cabecera = etapa.split('\n', 1)[0].split()
            cls.etapas[cabecera[2] if len(cabecera) == 3 and cabecera[1].upper() == 'AS' else ''] = etapa
        cls.requisitos = (RAIZ / 'requirements.txt').read_text(encoding='utf-8')

    def test_requirements_lleva_django_auth_ldap_y_python_ldap(self):
        """En requirements.in, con el mismo formato que las demás (desde una versión y hasta la siguiente mayor); en
        requirements.txt, con su versión exacta y su huella."""
        entrada = (RAIZ / 'requirements.in').read_text(encoding='utf-8')
        for paquete in ('django-auth-ldap', 'python-ldap'):
            with self.subTest(paquete):
                self.assertRegex(entrada, rf'(?m)^{paquete}>=[\d.]+,<\d+$')
                self.assertRegex(self.requisitos, rf'(?m)^{paquete}==[\d.]+ \\\n    --hash=sha256:[0-9a-f]{{64}}')

    def test_la_etapa_ldap_compila_la_rueda_de_la_version_de_requirements(self):
        # la final, la última; la de ldap, con la misma base: la rueda es para su Python y su libc
        self.assertEqual(list(self.etapas), ['vendor', 'ldap', ''])
        ldap = self.etapas['ldap']
        self.assertEqual(ldap.split()[0], self.etapas[''].split()[0])
        self.assertEqual(apk_add(ldap), [['cyrus-sasl-dev', 'gcc', 'musl-dev', 'openldap-dev']])
        self.assertIn('\nCOPY requirements.txt .\n', ldap)
        self.assertIn('pip download --require-hashes --no-deps --no-binary python-ldap --dest /fuente -r ldap.txt',
                      ldap)
        self.assertIn('pip wheel --no-deps --wheel-dir /ruedas /fuente/*.tar.gz', ldap)
        # ldap.txt es la entrada de python-ldap de requirements.txt (con su huella) y resto.txt, todo lo demás: lo
        # mismo que hace la orden de la etapa, aquí con el requirements.txt de hoy
        orden = re.search(r'python -c "([^"]+)"', ldap).group(1)
        entrada = re.search(r"\(\?ms\)\^python-ldap==\.\*\?\(\?=\^\\S\|\\Z\)", orden)
        self.assertTrue(entrada, orden)
        trozo = re.search(r'(?ms)^python-ldap==.*?(?=^\S|\Z)', self.requisitos).group(0)
        self.assertIn('--hash=sha256:', trozo)
        self.assertEqual(trozo.count('python-ldap=='), 1)
        resto = self.requisitos.replace(trozo, '')
        self.assertNotIn('python-ldap==', resto)
        self.assertIn('django-auth-ldap==', resto)

    def test_la_final_lleva_la_rueda_y_las_librerias_sin_compilador(self):
        final = self.etapas['']
        ordenes = apk_add(final)
        for paquete in sum(ordenes, []):
            with self.subTest(paquete):
                self.assertNotRegex(paquete, r'^(gcc|g\+\+|cpp|make|build-base)$|-dev$')
        # libldap y libsasl, en el apk add de gpg y postgresql19-client (el que lee Imagen), en orden alfabético
        for paquete in ('gpg', 'libldap', 'libsasl', 'postgresql19-client'):
            self.assertIn(paquete, ordenes[0])
        self.assertEqual(ordenes[0], sorted(ordenes[0]))
        # python-ldap, solo de la rueda de la etapa ldap, que no se queda en la imagen; lo demás, con su huella
        copia = final.index('\nCOPY --from=ldap /ruedas /tmp/ruedas\n')
        instala = final.index('RUN pip install --require-hashes --no-deps -r /tmp/ruedas/resto.txt')
        self.assertLess(copia, instala)
        orden = final[instala:].split('\n\n', 1)[0]
        self.assertIn('pip install --no-deps --no-index /tmp/ruedas/python_ldap-*.whl', orden)
        self.assertIn('rm -rf /tmp/ruedas', orden)
        # requirements.txt no entra en la imagen: lo que se instala es resto.txt y la rueda
        self.assertNotIn('COPY requirements.txt', final)

class Scripts(SimpleTestCase):
    def test_las_copias_solo_para_root(self):
        """Las .dump.gpg diarias salían con 644 (dentro de una carpeta 700): el servicio, con UMask=0077, y copia_bd.sh,
        con umask 077 antes de escribir nada (también si se lanza a mano o desde actualizar.sh). Que salen 600: en
        tests_copias.py."""
        self.assertRegex((SERVIDOR / 'inventario-copia.service').read_text(encoding='utf-8'), r'(?m)^UMask=0077$')
        copia = (SERVIDOR / 'copia_bd.sh').read_text(encoding='utf-8')
        self.assertLess(copia.index('\numask 077\n'), copia.index('mkdir -p "$DIR"'))

    @unittest.skipUnless(shutil.which('bash'), 'sin bash')
    def test_los_scripts_se_pueden_leer(self):
        scripts = sorted(DOCKER.rglob('*.sh'))
        self.assertTrue(scripts)
        for script in scripts:
            with self.subTest(script.relative_to(RAIZ)):
                resultado = subprocess.run(['bash', '-n', str(script)], capture_output=True, text=True)
                self.assertEqual(resultado.returncode, 0, resultado.stderr)

    @unittest.skipUnless(PIPELINE.is_file(), 'sin .github/')
    def test_el_pipeline_del_pc_hace_lo_mismo_que_el_de_github(self):
        """docker/local/pipeline.sh: las órdenes y las variables de pipeline.yml, los mismos exámenes de seguridad, gpg y
        las versiones sin copiar (las dos las leen de docker/seguridad/Dockerfile)."""
        yml = PIPELINE.read_text(encoding='utf-8')
        sh = (DOCKER / 'local' / 'pipeline.sh').read_text(encoding='utf-8')
        for orden in ('pip install --require-hashes -r requirements-dev.txt', 'check --deploy --fail-level WARNING',
                      'python manage.py check\n', 'makemigrations --check --dry-run',
                      'coverage run manage.py test --noinput -v 2 --parallel 2\ncoverage combine\ncoverage report\n'
                      'coverage xml\n', 'docker/seguridad/informe_seguridad.py --carpeta'):
            with self.subTest(orden):
                # en pipeline.yml, en su run: |, con la sangría del paso
                self.assertIn(orden.rstrip('\n').replace('\n', '\n          ') + '\n' if orden.startswith('coverage')
                              else orden, yml)
                self.assertIn(orden, sh)
        # sin los datos de cobertura de otra vuelta, que combine juntaría con los de esta
        self.assertIn("--exclude=./.coverage --exclude='./.coverage.*'", sh)
        # con --parallel, una prueba que falla en otro proceso solo se puede contar con tblib (si no, para la batería)
        self.assertRegex((RAIZ / 'requirements-dev.txt').read_text(encoding='utf-8'), r'(?m)^tblib==\S+ \\$')
        # la capa de los parches, la del día en los dos
        self.assertIn('parches=$(date -u +%F)', yml)
        self.assertEqual(sh.count('--build-arg PARCHES="$(date -u +%F)"'), 2)
        # todos los exámenes de examenes.sh, en los dos (en GitHub, un paso cada uno)
        examenes = (DOCKER / 'seguridad' / 'examenes.sh').read_text(encoding='utf-8')
        del_codigo = re.search(r'(?m)^EXAMENES="([^"]+)"$', examenes).group(1).split()
        self.assertGreater(len(del_codigo), 10)
        self.assertEqual(re.findall(r'(?m)^        run: bash docker/seguridad/examenes\.sh ([\w-]+)$', yml), del_codigo)
        self.assertEqual(' '.join(re.search(r'for examen in ([^;]+);', sh).group(1).split()).replace(' \\', ''),
                         ' '.join(del_codigo))
        for imagen in ('app', 'proxy', 'db'):
            self.assertIn(f'examenes.sh trivy-imagen {imagen} ', yml)
            self.assertIn(f'"$EXAMENES" trivy-imagen {imagen} ', sh)
        self.assertIn('examenes.sh zap "$APP" "$PROXY" "$DB"', yml)
        self.assertIn('"$EXAMENES" zap inventario:pipeline inventario-proxy:pipeline inventario-db:pipeline', sh)
        # ubuntu-latest trae gpg y la imagen de Python no: sin él se saltan las pruebas de las copias cifradas
        self.assertIn('--no-install-recommends gnupg', sh)
        # y la copia de antes de sobrescribir (importacion/copia.py) necesita un pg_dump de la versión del PostgreSQL
        # de las pruebas: en el PC, el de apt.postgresql.org con la clave de docker/pgdg (el de trixie es el 17); en
        # GitHub, el de esa versión, delante en el PATH
        self.assertIn('gnupg jq \\\n  openssh-client "postgresql-client-$VERSION_PG" >/dev/null', sh)
        self.assertIn("VERSION_PG=$(sed -nE 's/^postgres:([0-9]+)[@:.-].*/\\1/p' <<<\"$POSTGRES\")", sh)
        self.assertIn('-e VERSION_PG="$VERSION_PG"', sh)
        self.assertIn('/repo/docker/pgdg/apt.postgresql.org.asc', sh)
        # jq, para los pasos de publicar de pipeline.yml que se lanzan en las pruebas (Pipeline): ubuntu-latest lo
        # trae y la imagen de Python no
        self.assertIn('jq -r', yml)
        herramientas = (DOCKER / 'seguridad' / 'Dockerfile').read_text(encoding='utf-8')
        postgres = re.search(r'(?m)^FROM (postgres:\S+) AS postgres$', herramientas).group(1)
        self.assertIn(f'        image: {postgres}\n', yml)
        version = re.match(r'postgres:(\d+)-alpine[\d.]+@sha256:', postgres).group(1)
        self.assertIn(f'--no-install-recommends postgresql-client-{version}\n', yml)
        self.assertIn(f'echo /usr/lib/postgresql/{version}/bin >> "$GITHUB_PATH"', yml)
        variables = re.findall(r'(?m)^ +((?:INVENTARIO|POSTGRES)_\w+): (.+)$', yml)
        self.assertGreater(len(variables), 5)
        for nombre, valor in variables:
            # lo que pone GitHub y el puerto, que en el PC es uno libre
            if '${{' not in valor and nombre != 'INVENTARIO_BD_PUERTO':
                self.assertIn(f'{nombre}={valor}', sh)
        # ninguna imagen de herramienta copiada: las dos las leen de docker/seguridad/Dockerfile
        for imagen in re.findall(r'(?m)^FROM (\S+) AS ', herramientas):
            self.assertNotIn(imagen.split('@')[1], sh)
            if not imagen.startswith('postgres:'):
                self.assertNotIn(imagen.split('@')[1], yml)
        # python-ldap se compila (sus -dev), las pruebas de LDAP arrancan su propio slapd y las de la configuración de
        # Nagios la comprueban con nagios4 -v: en los dos
        for paquete in ('libldap-dev', 'libsasl2-dev', 'slapd', 'ldap-utils', 'nagios4-core'):
            with self.subTest(paquete):
                self.assertIn(paquete, sum(apt_get_install(yml), []))
                self.assertIn(paquete, sum(apt_get_install(sh), []))

    @unittest.skipUnless(PIPELINE.is_file(), 'sin .github/')
    def test_el_pipeline_de_github(self):
        """Los resultados se ven en cada ejecución, y solo publica quien puede y cuando todo está en verde. Leído
        como texto (PyYAML no está en requirements)."""
        yml = PIPELINE.read_text(encoding='utf-8')
        trabajos = dict(re.findall(r'(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)', yml.split('\njobs:\n', 1)[1]))
        self.assertEqual(list(trabajos), ['sonar-check', 'seguridad', 'publicar', 'atestacion', 'imagenes-publicadas'])
        self.assertIn('\npermissions:\n  contents: read\n\njobs:', yml)
        # solo «publicar» escribe en ghcr.io, y solo después de las pruebas, Sonar y el veredicto de seguridad
        self.assertEqual([t for t, texto in trabajos.items() if 'packages: write' in texto], ['publicar'])
        self.assertIn('    needs: [sonar-check, seguridad]\n', trabajos['publicar'])
        # los exámenes, después de las pruebas: si fallan, no gastan sus minutos (no se publicaría nada)
        self.assertIn('    needs: sonar-check\n', trabajos['seguridad'])
        self.assertNotIn('/var/run/docker.sock', yml)
        seguridad = trabajos['seguridad']
        # el resumen, en la página de la ejecución, y el informe, como artefacto, aunque algo falle
        informe = seguridad.split('      - name: Informe de seguridad\n', 1)[1].split('      - name:', 1)[0]
        self.assertIn('if: always()', informe)
        self.assertIn('>> "$GITHUB_STEP_SUMMARY"', informe)
        artefacto = seguridad.split('      - name: Informe de seguridad (artefacto, 90 días)\n', 1)[1].split('      - name:', 1)[0]
        for linea in ('if: always()', 'name: informe-seguridad', 'path: informes/seguridad', 'retention-days: 90'):
            self.assertIn(linea, artefacto)
        veredicto = seguridad.split('      - name: Veredicto de seguridad\n', 1)[1]
        self.assertIn('if: always()', veredicto)
        # todo fijado por su commit, sin el token en .git/config, y el secreto de Sonar solo en sus dos pasos
        for uso in re.findall(r'uses: (\S+)', yml):
            self.assertRegex(uso, r'@[0-9a-f]{40}$')
        self.assertEqual(yml.count('uses: actions/checkout@'), yml.count('persist-credentials: false'))
        self.assertEqual(yml.count('secrets.SONAR_TOKEN'), 2)
        # el día 1 de cada mes, aunque no haya commits: solo los exámenes de las imágenes publicadas (Disparadores)
        self.assertIn("  schedule:\n    - cron: '17 3 1 * *'", yml)

# docker, chgrp y systemctl (en el PATH) y clave_copias.sh, copia_bd.sh, comprueba_imagen.sh, cambia_postgres.sh y
# rehace_indices.sh (junto a actualizar.sh) de mentira: apuntan desde dónde y con qué se les llama, y hacen lo justo.
# La llamada que sea FALLA, falla
FALSO = r"""#!/bin/sh
printf '%s | %s %s\n' "$(pwd)" "$(basename "$0")" "$*" >> "$REGISTRO"
[ "$(basename "$0") $*" != "$FALLA" ] || exit 1
case "$(basename "$0") $*" in
  "docker compose config --services") printf '%s\n' $ACTIVOS ;;
  "docker compose config") echo "name: inventario-prueba" ;;
  "docker compose ps --status running db") [ -z "$EN_MARCHA" ] || echo "inventario-prueba-db-1  postgres:19  Up  db" ;;
  "docker ps -aq --filter label=com.docker.compose.project=inventario-prueba "*service=db*) echo $PARADA ;;
  "docker volume ls -q --filter label=com.docker.compose.project=inventario-prueba "*volume=postgres) echo $VOLUMEN ;;
  "docker volume ls -q --filter label=com.docker.compose.project=inventario-prueba "*volume=datos) echo $DATOS ;;
  "docker run --rm --entrypoint postgres "*" --version") echo "postgres (PostgreSQL) 19.0 (Debian 19.0-1.pgdg13+1)" ;;
  "systemctl is-active --quiet inventario-copia.timer") [ -n "$TIMER_ACTIVO" ] ;;
  "docker image inspect --format {{.Id}} "*) [ -z "$ID_ANTES" ] || echo "$ID_ANTES" ;;
  "comprueba_imagen.sh --imagen db") echo "$IMAGEN_DB" ;;
  "comprueba_imagen.sh --imagen web") echo "$IMAGEN_WEB" ;;
  "comprueba_imagen.sh --imagen proxy") echo "$IMAGEN_PROXY" ;;
  "comprueba_imagen.sh --ya-esta "*) exit "$YA_ESTA" ;;
  "comprueba_imagen.sh --para-arrancar") exit "$COMPROBACION" ;;
esac
"""
AVISO = ('Guarda una copia del .env fuera del servidor: la copia de la base no lleva esta clave; si se pierde, hay que '
         'volver a escribir las credenciales SNMP de los perfiles (el inventario no se pierde).')


@unittest.skipUnless(shutil.which('bash'), 'sin bash')
class Actualizar(SimpleTestCase):
    """actualizar.sh copiado a una carpeta que no es /srv/inventario, lanzado desde otra."""
    ENV = ('INVENTARIO_IMAGEN=ghcr.io/ejemplo/inventario:latest\n# las de verdad, en el servidor\n'
           'INVENTARIO_HOSTS=192.0.2.20,inventario.example.org\nCOMPOSE_PROFILES=\n'
           'INVENTARIO_BD_CLAVE_APLICACION=' + '5' * 64 + '\nINVENTARIO_BD_CLAVE_ESCANER=' + '9' * 64 + '\n')
    BD, APP, PROXY = 'postgres:19', 'ghcr.io/ejemplo/inventario:v1', 'ghcr.io/ejemplo/inventario/proxy:v1'
    # las imágenes: la de la base, la aplicación y el proxy, descargadas y comprobadas con su huella
    IMAGENES = [*(llamada for servicio, imagen in (('db', BD), ('web', APP), ('proxy', PROXY)) for llamada in (
                    f'comprueba_imagen.sh --ya-esta {servicio}', f'comprueba_imagen.sh --imagen {servicio}',
                    f'docker image inspect --format {{{{.Id}}}} {imagen}', f'docker compose pull {servicio}')),
                'comprueba_imagen.sh --para-arrancar']

    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.carpeta, ignore_errors=True)
        self.aqui = self.carpeta / 'inventario-prueba'
        (self.aqui / 'certs').mkdir(parents=True)
        (self.aqui / 'certs' / 'inventario.key').write_text('clave inventada\n')
        shutil.copy(SERVIDOR / 'actualizar.sh', self.aqui)
        shutil.copy(COMPOSE, self.aqui)
        (self.carpeta / 'bin').mkdir()
        for falso in (self.carpeta / 'bin' / 'docker', self.carpeta / 'bin' / 'chgrp', self.carpeta / 'bin' / 'chown',
                      self.carpeta / 'bin' / 'systemctl', self.aqui / 'clave_copias.sh', self.aqui / 'copia_bd.sh',
                      self.aqui / 'comprueba_imagen.sh', self.aqui / 'cambia_postgres.sh',
                      self.aqui / 'rehace_indices.sh', self.aqui / 'cuenta_bd.sh'):
            falso.write_text(FALSO)
            falso.chmod(0o755)
        self.env, self.copias, self.registro = self.aqui / '.env', self.carpeta / 'copias', self.carpeta / 'registro'
        # comprueba_imagen.sh de mentira: ninguna está aún (hay que descargarlas) y las descargadas son las de su
        # huella
        self.entorno = {**os.environ, 'PATH': f'{self.carpeta / "bin"}:{os.environ["PATH"]}',
                        'REGISTRO': str(self.registro), 'COPIAS': str(self.copias), 'ACTIVOS': 'db web proxy',
                        'EN_MARCHA': '', 'PARADA': '', 'VOLUMEN': '', 'DATOS': '', 'TIMER_ACTIVO': '', 'FALLA': '',
                        'ID_ANTES': '',
                        'YA_ESTA': '1',
                        'COMPROBACION': '0', 'IMAGEN_DB': self.BD, 'IMAGEN_WEB': self.APP, 'IMAGEN_PROXY': self.PROXY}

    def escribe_env(self, texto):
        self.env.write_text(texto)
        self.env.chmod(0o600)

    def lanza(self, *opciones, **entorno):
        self.registro.unlink(missing_ok=True)
        r = subprocess.run([shutil.which('bash'), str(self.aqui / 'actualizar.sh'), *opciones], capture_output=True,
                           text=True, env={**self.entorno, **entorno}, cwd=self.carpeta)
        self.assertFalse((self.aqui / '.env.nuevo').exists())
        return r

    def llamadas(self):
        """Las llamadas a los de mentira, por orden: todas desde la carpeta de la instalación."""
        lineas = self.registro.read_text().splitlines() if self.registro.exists() else []
        for linea in lineas:
            self.assertEqual(linea.split(' | ', 1)[0], str(self.aqui), linea)
        return [linea.split(' | ', 1)[1].strip() for linea in lineas]

    def claves(self):
        return re.findall(r'(?m)^INVENTARIO_CLAVE_CIFRADO=(.*)$', self.env.read_text())

    def test_sin_gpg_no_toca_nada(self):
        """gpg cifra las copias en el propio servidor (clave_copias.sh y copia_bd.sh): sin él, antes de pedir la
        contraseña o de escribir la clave en el .env, lo dice y para."""
        self.escribe_env(self.ENV)
        sin = path_sin(self.carpeta / 'sin-gpg', 'gpg', 'gpg-agent')
        r = self.lanza(PATH=f'{self.carpeta / "bin"}:{sin}')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('Falta gpg en el servidor: apt-get install gnupg', r.stdout)
        self.assertIn('No se ha cambiado nada.', r.stdout)
        self.assertEqual(self.env.read_text(), self.ENV)
        self.assertEqual(self.llamadas(), [])

    def test_sin_la_linea_genera_la_clave_una_vez(self):
        for antes in (self.ENV, self.ENV.rstrip('\n'), ''):
            with self.subTest(antes=antes[-20:]):
                self.escribe_env(antes)
                r = self.lanza()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                [clave] = self.claves()
                self.assertRegex(clave, r'^[0-9a-f]{64}$')
                # el resto del .env, igual (con su salto de línea si no lo tenía), y solo lo lee root
                texto = self.env.read_text()
                self.assertTrue(texto.startswith(antes + ('\n' if antes and not antes.endswith('\n') else '')))
                # (en el vacío, después, las contraseñas de la base: test_la_contrasena_de_la_base_se_pone_una_vez)
                self.assertEqual([linea for linea in texto.splitlines()
                                  if not linea.startswith(('#', 'INVENTARIO_BD_CLAVE_APLICACION=',
                                                           'INVENTARIO_BD_CLAVE_ESCANER='))][-1],
                                 f'INVENTARIO_CLAVE_CIFRADO={clave}')
                self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
                self.assertIn(AVISO, r.stdout)
                # la segunda vez no cambia nada ni avisa
                r = self.lanza()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.env.read_text(), texto)
                self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
                self.assertNotIn('Guarda una copia del .env', r.stdout)
                self.assertIn('ya está en el .env: se deja', r.stdout)
        # cada vez, otra
        self.escribe_env('')
        self.lanza()
        self.assertNotEqual(self.claves(), [clave])

    def test_la_linea_vacia_se_rellena_en_su_sitio(self):
        for vacia in ('INVENTARIO_CLAVE_CIFRADO=', 'INVENTARIO_CLAVE_CIFRADO=""', 'INVENTARIO_CLAVE_CIFRADO=  '):
            with self.subTest(vacia):
                lineas = self.ENV.splitlines()
                lineas.insert(2, vacia)
                self.escribe_env('\n'.join(lineas) + '\n')
                r = self.lanza()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                [clave] = self.claves()
                self.assertRegex(clave, r'^[0-9a-f]{64}$')
                lineas[2] = f'INVENTARIO_CLAVE_CIFRADO={clave}'
                self.assertEqual(self.env.read_text(), '\n'.join(lineas) + '\n')
                self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
                self.assertIn(AVISO, r.stdout)

    def test_la_clave_nueva_no_va_en_ninguna_linea_de_ordenes(self):
        """Como las contraseñas de la base (test_la_contrasena_de_la_base_vacia_se_rellena_en_su_sitio): ps enseña la
        línea de órdenes de sed a cualquiera del servidor, y esta clave descifra las credenciales de la copia."""
        ordenes = self.carpeta / 'ordenes'
        for orden in ('sed', 'awk', 'grep', 'tr', 'tail', 'head', 'cat', 'cut', 'tee', 'mv', 'cp'):
            if real := shutil.which(orden):
                apunta = self.carpeta / 'bin' / orden
                apunta.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{ordenes}"\nexec {real} "$@"\n')
                apunta.chmod(0o755)
        lineas = self.ENV.splitlines()
        lineas.insert(2, 'INVENTARIO_CLAVE_CIFRADO=')
        self.escribe_env('\n'.join(lineas) + '\n')
        r = self.lanza()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        [clave] = self.claves()
        self.assertRegex(clave, r'^[0-9a-f]{64}$')
        lineas[2] = f'INVENTARIO_CLAVE_CIFRADO={clave}'
        self.assertEqual(self.env.read_text(), '\n'.join(lineas) + '\n')
        self.assertIn('.env', ordenes.read_text())
        self.assertNotIn(clave, ordenes.read_text())

    def test_la_copia_de_antes_tambien_con_la_base_parada(self):
        """Con su contenedor parado (docker compose stop, o se ha caído), la arranca para la copia; si no arranca, o
        está sin contenedor pero con su volumen (docker compose down), para sin tocar la base. Sin los dos, es la
        primera instalación: sin copia."""
        self.escribe_env(f'{self.ENV}INVENTARIO_CLAVE_CIFRADO={"0" * 64}\n')
        buscar = ('docker ps -aq --filter label=com.docker.compose.project=inventario-prueba --filter '
                  'label=com.docker.compose.service=db --filter label=com.docker.compose.oneoff=False')
        volumenes = [f'docker volume ls -q --filter label=com.docker.compose.project=inventario-prueba --filter '
                     f'label=com.docker.compose.volume={v}' for v in ('postgres', 'datos')]
        antes = ['clave_copias.sh', 'docker compose ps --status running db', 'docker compose config', buscar]
        r = self.lanza(PARADA='c0ffee')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('la base está parada: se arranca para la copia', r.stdout)
        llamadas = self.llamadas()
        self.assertEqual(llamadas[:6], [*antes, 'docker start c0ffee',
                                        'docker exec c0ffee pg_isready -q -U inventario -d inventario'])
        self.assertRegex(llamadas[6], r'^copia_bd\.sh .*/inventario-prueba_antes_actualizar_\d{8}_\d{6}\.dump\.gpg$')
        self.assertIn('cambia_postgres.sh', llamadas)
        # no arranca: no sigue
        r = self.lanza(PARADA='c0ffee', FALLA='docker start c0ffee')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('No se ha podido arrancar la base para hacer la copia de antes de actualizar', r.stdout)
        self.assertEqual(self.llamadas(), [*antes, 'docker start c0ffee'])
        # sin contenedor, con su volumen: no sigue, y dice cómo arrancarla como estaba (con la imagen de otra versión,
        # o una de antes de la 18 con el compose.yaml de ahora, arrancaría vacía)
        r = self.lanza(VOLUMEN='inventario-prueba_postgres')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('La base no tiene contenedor (docker compose down), pero sus datos siguen en su volumen '
                      '(inventario-prueba_postgres)', r.stdout)
        self.assertIn('- Si era PostgreSQL 18 o posterior (el volumen inventario-prueba_postgres), con la '
                      'INVENTARIO_BD_IMAGEN del .env de antes', r.stdout)
        self.assertNotIn('17 o anterior', r.stdout)
        self.assertIn("select count(*) from maquinas_maquina' tiene que dar tus máquinas", r.stdout)
        self.assertIn('No se ha tocado la base.', r.stdout)
        self.assertEqual(self.llamadas(), [*antes, *volumenes])
        r = self.lanza(DATOS='inventario-prueba_datos')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('siguen en su volumen (inventario-prueba_datos)', r.stdout)
        self.assertIn('- Si era PostgreSQL 17 o anterior (el volumen inventario-prueba_datos), con los ficheros de '
                      'docker/servidor de antes (su\n  compose.yaml) y la INVENTARIO_BD_IMAGEN del .env de antes: '
                      'docker compose up -d db. Con el compose.yaml\n  de ahora arrancaría una base vacía.', r.stdout)
        self.assertNotIn('18 o posterior', r.stdout)
        self.assertEqual(self.llamadas(), [*antes, *volumenes])
        r = self.lanza(VOLUMEN='inventario-prueba_postgres', DATOS='inventario-prueba_datos')
        self.assertIn('(inventario-prueba_postgres, inventario-prueba_datos)', r.stdout)
        self.assertIn('17 o anterior', r.stdout)
        self.assertIn('18 o posterior', r.stdout)
        # sin nada: la primera instalación
        r = self.lanza()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('(no hay base todavía: primera instalación)', r.stdout)
        llamadas = self.llamadas()
        self.assertEqual(llamadas[:6], [*antes, *volumenes])
        self.assertFalse([c for c in llamadas if c.startswith(('copia_bd.sh', 'docker start'))])

    def test_la_que_ya_esta_no_se_cambia(self):
        corta = 'corta-de-31-caracteres-12345678'
        self.assertEqual(len(corta), 31)
        for clave, dice in ((corta, 'AVISO: tiene 31 caracteres y hacen falta al menos 32'),
                            ('una-clave-larga-que-alguien-puso-a-mano-1', 'ya está en el .env: se deja')):
            with self.subTest(clave):
                antes = f'{self.ENV}INVENTARIO_CLAVE_CIFRADO={clave}\n'
                self.escribe_env(antes)
                r = self.lanza()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.env.read_text(), antes)
                self.assertIn(dice, r.stdout)
                self.assertNotIn('Guarda una copia del .env', r.stdout)

    def test_los_pasos_en_orden(self):
        self.escribe_env(f'{self.ENV}INVENTARIO_CLAVE_CIFRADO={"0" * 64}\n')
        r = self.lanza(EN_MARCHA='1')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        llamadas = self.llamadas()
        # la copia de antes de actualizar, en COPIAS y con el nombre de la carpeta
        copia = [c for c in llamadas if c.startswith('copia_bd.sh ')]
        self.assertEqual(len(copia), 1)
        self.assertRegex(copia[0], rf'^copia_bd\.sh {re.escape(str(self.copias))}/inventario-prueba_antes_actualizar_'
                                   r'\d{8}_\d{6}\.dump\.gpg$')
        self.assertEqual(self.copias.stat().st_mode & 0o777, 0o700)
        # los servicios con perfil que no están activos se quitan después de arrancar
        con_perfil = [s for s, lineas in servicios(COMPOSE.read_text(encoding='utf-8')).items()
                      if any(linea.startswith('profiles:') for linea in lineas)]
        self.assertEqual(sorted(con_perfil), ['descubrimiento', 'lecturas', 'redireccion'])
        self.assertEqual(llamadas, [
            'clave_copias.sh', 'docker compose ps --status running db', copia[0], 'chgrp 101 certs certs/inventario.key',
            'chown 10001 copias', *self.IMAGENES, 'comprueba_imagen.sh --imagen web', self.internos(),
            'cambia_postgres.sh', 'rehace_indices.sh --si-cambia',
            'docker compose stop tareas lecturas',
            'docker compose up -d --wait db', 'cuenta_bd.sh --para-migrar',
            'docker compose run --rm --no-deps web python manage.py migrate --noinput',
            'docker compose run --rm --no-deps web python manage.py prepara_grupos', 'cuenta_bd.sh',
            'docker compose up -d --remove-orphans', self.RECARGA_PROXY, 'docker compose config --services',
            *(f'docker compose rm -sf {servicio}' for servicio in con_perfil),
            'docker image prune -f', 'docker compose ps'])
        self.assertEqual((self.aqui / 'certs').stat().st_mode & 0o777, 0o750)
        self.assertEqual((self.aqui / 'certs' / 'inventario.key').stat().st_mode & 0o777, 0o640)
        # la carpeta de la copia que hace la web antes de sobrescribir (compose.yaml), solo para ella
        self.assertEqual((self.aqui / 'copias').stat().st_mode & 0o777, 0o700)
        # la de los certificados internos, solo para root (los contenedores ven solo su parte: compose.yaml)
        self.assertEqual((self.aqui / 'certs-internos').stat().st_mode & 0o777, 0o700)
        # la copia diaria es la de /srv/inventario: aquí no se instala
        self.assertIn('(solo en /srv/inventario: esta carpeta no tiene copia diaria)', r.stdout)

    def test_la_copia_diaria_en_la_carpeta_de_su_servicio(self):
        """En la carpeta cuyo copia_bd.sh lanza inventario-copia.service (/srv/inventario), la instala si no está."""
        servicio = (SERVIDOR / 'inventario-copia.service').read_text(encoding='utf-8')
        self.assertIn('\nExecStart=/bin/bash /srv/inventario/copia_bd.sh\n', servicio)
        (self.aqui / 'inventario-copia.service').write_text(servicio.replace('/srv/inventario/', f'{self.aqui}/'))
        shutil.copy(SERVIDOR / 'inventario-copia.timer', self.aqui)
        cp = self.carpeta / 'bin' / 'cp'        # de mentira: nada a /etc/systemd/system
        cp.write_text(FALSO)
        cp.chmod(0o755)
        self.escribe_env(f'{self.ENV}INVENTARIO_CLAVE_CIFRADO={"0" * 64}\n')
        instala = ['systemctl is-active --quiet inventario-copia.timer',
                   'cp inventario-copia.service inventario-copia.timer /etc/systemd/system/',
                   'systemctl daemon-reload', 'systemctl enable --now inventario-copia.timer']
        # si ya está en marcha, se deja
        for activo, esperadas in (('', instala), ('1', instala[:1])):
            with self.subTest(activo=activo):
                r = self.lanza(TIMER_ACTIVO=activo)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                llamadas = self.llamadas()
                self.assertEqual(llamadas[llamadas.index('docker compose ps') + 1:], esperadas)
                self.assertNotIn('no tiene copia diaria', r.stdout)

    def test_un_perfil_activo_se_queda(self):
        self.escribe_env(f'{self.ENV}INVENTARIO_CLAVE_CIFRADO={"0" * 64}\n')
        r = self.lanza(ACTIVOS='db web descubrimiento lecturas proxy')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        llamadas = self.llamadas()
        self.assertNotIn('copia_bd.sh', ' '.join(llamadas))      # la base no estaba en marcha
        self.assertEqual([c for c in llamadas if ' rm ' in c], ['docker compose rm -sf redireccion'])

    def test_con_las_lecturas_en_pausa(self):
        """--lecturas-en-pausa: arranca todo menos lecturas, que no lee nada hasta que se arranque (para mirar antes lo
        que hará la primera ronda, con lee_snmp --simular, o dejarla parada hasta que se diga). Su contenedor, parado
        en el paso 5 con la imagen de antes, se quita: un docker compose start lo arrancaría con el código de antes y la
        base de después. Al acabar dice las dos órdenes. Sin lecturas en COMPOSE_PROFILES, todo como siempre."""
        self.con_clave()
        r = self.lanza('--lecturas-en-pausa', ACTIVOS='db web descubrimiento lecturas proxy')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        llamadas = self.llamadas()
        migrar = llamadas.index('docker compose run --rm --no-deps web python manage.py prepara_grupos')
        self.assertEqual(llamadas[migrar + 1:], [
            'cuenta_bd.sh', 'docker compose config --services', 'docker compose rm -sf lecturas',
            'docker compose up -d --remove-orphans db web descubrimiento proxy', self.RECARGA_PROXY,
            'docker compose config --services', 'docker compose rm -sf redireccion', 'docker image prune -f',
            'docker compose ps'])
        self.assertIn(f"sudo bash -c 'cd {self.aqui} && docker compose exec web python manage.py lee_snmp --simular'",
                      r.stdout)
        self.assertIn(f"sudo bash -c 'cd {self.aqui} && docker compose up -d lecturas'", r.stdout)
        # lo último que dice
        self.assertTrue(r.stdout.rstrip().endswith('docker compose up -d lecturas\''), r.stdout[-300:])
        # sin lecturas en COMPOSE_PROFILES no hay lectura periódica: arranca lo de siempre
        r = self.lanza('--lecturas-en-pausa', ACTIVOS='db web proxy')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        llamadas = self.llamadas()
        arranque = llamadas.index('docker compose up -d --remove-orphans')
        self.assertEqual(llamadas[arranque - 1], 'docker compose config --services')
        self.assertNotIn('lee_snmp --simular', r.stdout)
        self.assertIn('lecturas no va en COMPOSE_PROFILES', r.stdout)

    def test_otra_opcion_no_toca_nada(self):
        """Lo que no sea --lecturas-en-pausa (una errata), antes de tocar nada: no se actualiza sin lo que se quería."""
        self.con_clave()
        antes = self.env.read_text()
        for opciones in (('--lecturas-en-pasa',), ('--lecturas-en-pausa', 'si')):
            with self.subTest(opciones):
                r = self.lanza(*opciones)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(f'Uso: sudo bash {self.aqui}/actualizar.sh [--lecturas-en-pausa]', r.stdout)
                self.assertIn('No se ha cambiado nada.', r.stdout)
                self.assertEqual(self.llamadas(), [])
                self.assertEqual(self.env.read_text(), antes)

    def test_avisa_si_el_override_del_bastionado_es_de_antes(self):
        """Con el compose.override.yaml de un bastionado anterior a lecturas, ese servicio arrancaría sin topes y en la
        red «default», sin la base: lo dice al final, con cómo volver a generarlo. Sin override, o con él al día, nada."""
        self.con_clave()
        override = self.aqui / 'compose.override.yaml'
        viejo = 'services:\n  db:\n    pids_limit: 512\n  web:\n    pids_limit: 256\n  descubrimiento:\n    pids_limit: 256\n'
        for texto, avisa in ((None, []), (viejo, ['lecturas']), (viejo + '  lecturas:\n    pids_limit: 128\n', [])):
            with self.subTest(avisa=avisa, override=texto is not None):
                if texto is None:
                    override.unlink(missing_ok=True)
                else:
                    override.write_text(texto)
                r = self.lanza(ACTIVOS='db web descubrimiento lecturas')
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(re.findall(r'AVISO: (\S+) no está en compose\.override\.yaml', r.stdout), avisa)
                if avisa:
                    self.assertIn(f'sudo bash {self.aqui}/bastionado/aplica_bastionado.sh\n'
                                  '   --solo compose,cortafuegos', r.stdout)

    def test_si_no_puede_pasar_la_base_a_su_version_no_sigue(self):
        """cambia_postgres.sh, si no puede, deja la base de antes y lo demás como estaba y sale con 1: ni migraciones ni
        arranque con la configuración nueva."""
        self.con_clave()
        r = self.lanza(FALLA='cambia_postgres.sh ')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        llamadas = self.llamadas()
        self.assertEqual(llamadas[-1], 'cambia_postgres.sh')
        self.assertEqual(llamadas[-4:-1], ['comprueba_imagen.sh --para-arrancar', 'comprueba_imagen.sh --imagen web',
                                           self.internos()])

    def test_si_no_puede_rehacer_los_indices_no_sigue(self):
        """rehace_indices.sh, si con la imagen nueva de la base sus índices no quedan bien, vuelve a la de antes y sale
        con 1: tampoco sigue."""
        self.con_clave()
        r = self.lanza(FALLA='rehace_indices.sh --si-cambia')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.llamadas()[-2:], ['cambia_postgres.sh', 'rehace_indices.sh --si-cambia'])

    def test_sin_env_no_hace_nada(self):
        r = self.lanza()
        self.assertEqual(r.returncode, 1)
        self.assertIn(f'Falta {self.aqui}/.env', r.stdout)
        self.assertEqual(self.llamadas(), [])
        self.assertFalse(self.env.exists())

    def test_sin_los_ficheros_de_su_version_no_hace_nada(self):
        """Un actualizar.sh nuevo copiado solo (sin el comprueba_imagen.sh de su versión, por ejemplo): para antes de
        tocar nada y dice qué copiar."""
        self.escribe_env(self.ENV)
        for falta in ('comprueba_imagen.sh', 'compose.yaml', 'clave_copias.sh', 'copia_bd.sh', 'cambia_postgres.sh',
                      'rehace_indices.sh', 'cuenta_bd.sh'):
            with self.subTest(falta):
                guardado = (self.aqui / falta).read_bytes()
                (self.aqui / falta).unlink()
                r = self.lanza()
                (self.aqui / falta).write_bytes(guardado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(f'Falta en {self.aqui}: {falta}. Copia aquí los ficheros de docker/servidor de la versión',
                              r.stdout)
                self.assertEqual(self.llamadas(), [])
                self.assertEqual(self.env.read_text(), self.ENV)        # ni la clave de cifrado

    def con_clave(self):
        self.escribe_env(f'{self.ENV}INVENTARIO_CLAVE_CIFRADO={"0" * 64}\n')

    def internos(self):
        """La llamada que hace los certificados entre el proxy y la aplicación (paso 4b), con la imagen de web que
        arranca docker compose (comprueba_imagen.sh --imagen web)."""
        return ('docker run --rm --network none --read-only --user 0 --cap-drop ALL --cap-add CHOWN --cap-add '
                'DAC_OVERRIDE --cap-add FOWNER --security-opt no-new-privileges '
                f'-e INVENTARIO_SECRET_KEY=solo-para-los-certificados -v {self.aqui}/certs-internos:/genera {self.APP} '
                'python manage.py certificados_internos /genera')

    # nginx vuelve a leer sus certificados (y nada más), sin cortar ninguna conexión
    RECARGA_PROXY = 'docker compose kill -s HUP proxy'

    def con_salida_de_internos(self):
        """docker de mentira que contesta como manage.py certificados_internos (lo que diga SALIDA_INTERNOS)."""
        docker = self.carpeta / 'bin' / 'docker'
        docker.write_text(FALSO.replace('case "$(basename "$0") $*" in', 'case "$*" in\n'
                                        '  *certificados_internos*) printf "%s\\n" "$SALIDA_INTERNOS" ;;\nesac\n'
                                        'case "$(basename "$0") $*" in', 1))

    @staticmethod
    def salida_de_internos(proxy):
        return (f'   autoridad: se deja, caduca el 01/01/2036\n   web: nuevo, caduca el 01/01/2028\n'
                f'   proxy: {proxy}, caduca el 01/01/2028')

    def test_los_certificados_internos(self):
        """Con la imagen ya comprobada y antes de tocar la base: si no se pueden hacer (una imagen de antes, sin la
        orden), para sin recrear nada. Si los del proxy son nuevos, el que está en marcha los lee en seguida (con otra
        autoridad, si no, ni él ni web se fiarían del otro mientras se migra); y después de arrancar se recarga
        siempre."""
        self.con_clave()
        r = self.lanza(FALLA=self.internos())
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('No se han podido hacer los certificados de certs-internos/', r.stdout)
        self.assertIn('No se ha recreado ningún contenedor ni se ha tocado la base', r.stdout)
        self.assertEqual(self.llamadas()[-1], self.internos())
        self.con_salida_de_internos()
        for proxy, en_seguida in (('nuevo', True), ('se deja', False)):
            with self.subTest(proxy=proxy):
                salida = self.salida_de_internos(proxy)
                r = self.lanza(SALIDA_INTERNOS=salida)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(f'== 4b. Certificados entre el proxy y la aplicación (certs-internos/)\n{salida}\n'
                              '== 5. Base de datos al día\n', r.stdout)
                llamadas = self.llamadas()
                hechos = llamadas.index(self.internos())
                self.assertEqual(llamadas[hechos + 1] == self.RECARGA_PROXY, en_seguida)
                arranque = llamadas.index('docker compose up -d --remove-orphans')
                self.assertEqual(llamadas[arranque + 1], self.RECARGA_PROXY)
                self.assertEqual(llamadas.count(self.RECARGA_PROXY), 1 + en_seguida)
                self.assertNotIn('docker compose restart proxy', llamadas)
                self.assertNotIn('no se ha podido recargar el proxy', r.stdout)

    def test_los_certificados_internos_no_crean_el_volumen_de_la_base(self):
        """El paso 4b va con docker run, sin red: docker compose run crearía el volumen de la base (y la red), y en la
        primera instalación cambia_postgres.sh lo tomaría por los datos de una base sin su contenedor y no seguiría.
        Entre la comprobación de las imágenes y cambia_postgres.sh, nada de docker compose."""
        self.con_clave()
        r = self.lanza()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        llamadas = self.llamadas()
        entre = llamadas[llamadas.index('comprueba_imagen.sh --para-arrancar') + 1:llamadas.index('cambia_postgres.sh')]
        self.assertEqual(entre, ['comprueba_imagen.sh --imagen web', self.internos()])
        self.assertFalse([c for c in entre if c.startswith('docker compose')])
        self.assertIn(' --network none ', self.internos())

    def test_tras_cortarse_a_medias_el_proxy_lee_los_suyos(self):
        """Una vez hace otros certificados del proxy y se corta antes de arrancar (aquí, al migrar); la siguiente ya
        no los hace («se deja»), pero el proxy, que up no recrea si no ha cambiado, se recarga igual: si no, se
        quedaría con los de antes (con otra autoridad, web ya no le atendería)."""
        self.con_clave()
        self.con_salida_de_internos()
        migrar = 'docker compose run --rm --no-deps web python manage.py migrate --noinput'
        r = self.lanza(SALIDA_INTERNOS=self.salida_de_internos('nuevo'), FALLA=migrar)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.llamadas()[-1], migrar)
        r = self.lanza(SALIDA_INTERNOS=self.salida_de_internos('se deja'))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        llamadas = self.llamadas()
        self.assertEqual(llamadas.count(self.RECARGA_PROXY), 1)
        self.assertEqual(llamadas[llamadas.index('docker compose up -d --remove-orphans') + 1], self.RECARGA_PROXY)

    def test_si_no_se_puede_recargar_el_proxy_avisa_y_sigue(self):
        """Sin proxy en marcha (la primera vez) docker compose kill no hace nada; si falla, lo dice y sigue: el
        resto (la copia diaria) también hace falta, y docker compose ps, justo después, dice cómo está el proxy."""
        self.con_clave()
        self.con_salida_de_internos()
        r = self.lanza(SALIDA_INTERNOS=self.salida_de_internos('nuevo'), FALLA=self.RECARGA_PROXY)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.count('AVISO: no se ha podido recargar el proxy'), 2)
        self.assertIn('docker compose ps', self.llamadas())

    def test_la_que_ya_es_la_de_su_huella_no_se_descarga(self):
        """Cargada con docker load en un servidor sin internet, o ya descargada: no se vuelve a descargar."""
        self.con_clave()
        r = self.lanza(YA_ESTA='0')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        llamadas = self.llamadas()
        desde = llamadas.index('comprueba_imagen.sh --ya-esta db')
        hasta = llamadas.index('docker compose up -d --wait db')
        self.assertEqual(llamadas[desde:hasta], ['comprueba_imagen.sh --ya-esta db', 'comprueba_imagen.sh --ya-esta web',
                                                 'comprueba_imagen.sh --ya-esta proxy',
                                                 'comprueba_imagen.sh --para-arrancar',
                                                 'comprueba_imagen.sh --imagen web', self.internos(),
                                                 'cambia_postgres.sh', 'rehace_indices.sh --si-cambia',
                                                 'docker compose stop tareas lecturas'])
        self.assertEqual(r.stdout.count('ya está la imagen de su huella'), 3)

    def test_no_arranca_una_imagen_que_no_es_la_de_su_huella(self):
        """Ni migraciones ni arranque, y el nombre vuelve a la imagen que tenía (la de los contenedores en marcha)."""
        self.con_clave()
        antes = 'sha256:' + 'a' * 64
        for comprobacion in ('1', '2'):
            with self.subTest(comprobacion=comprobacion):
                r = self.lanza(COMPROBACION=comprobacion, ID_ANTES=antes)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('No se arranca: las imágenes no son las de la huella del .env', r.stdout)
                llamadas = self.llamadas()
                fin = llamadas[llamadas.index('comprueba_imagen.sh --para-arrancar') + 1:]
                self.assertEqual(sorted(fin), sorted(f'docker tag {antes} {i}' for i in (self.BD, self.APP, self.PROXY)))
                self.assertNotIn('migrate', ' '.join(llamadas))
        # con @sha256:… el nombre es siempre el de esa imagen: no hay nada que devolver
        r = self.lanza(COMPROBACION='1', IMAGEN_WEB='ghcr.io/ejemplo/inventario@sha256:' + 'b' * 64, ID_ANTES=antes)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(sorted(c for c in self.llamadas() if c.startswith('docker tag ')),
                         [f'docker tag {antes} {self.PROXY}', f'docker tag {antes} {self.BD}'])
        # y si no había ninguna con ese nombre (una instalación nueva), a la descargada se le quita: docker compose up
        # no la puede arrancar
        r = self.lanza(COMPROBACION='1', ID_ANTES='')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        llamadas = self.llamadas()
        fin = llamadas[llamadas.index('comprueba_imagen.sh --para-arrancar') + 1:]
        self.assertEqual(sorted(fin), sorted(f'docker image {orden} {i}' for i in (self.BD, self.APP, self.PROXY)
                                             for orden in ('inspect', 'rm')))
        self.assertIn(f'{self.APP}: no había otra con ese nombre; a la descargada se le quita (docker image rm)',
                      r.stdout)

    def test_sin_huella_avisa_y_sigue(self):
        """Un .env sin huella: comprueba_imagen.sh avisa (sale con 3) y se arranca sin comprobarlas."""
        self.con_clave()
        r = self.lanza(COMPROBACION='3')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('Sigue sin comprobar las que no tienen huella en el .env', r.stdout)
        self.assertIn('INVENTARIO_HUELLA_OBLIGATORIA=si', r.stdout)
        self.assertIn('docker compose up -d --remove-orphans', self.llamadas())

    def test_sin_internet(self):
        """La de la base, si no se puede descargar, la que ya está (y se compara con su id como las otras); la
        aplicación o el proxy, sin su imagen, no. Ni la base, si no hay ninguna."""
        self.con_clave()
        antes = 'sha256:' + 'a' * 64
        r = self.lanza(FALLA='docker compose pull db', ID_ANTES=antes)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f'AVISO: no se ha podido descargar la imagen de la base ({self.BD}): se queda la que ya está',
                      r.stdout)
        self.assertIn('comprueba_imagen.sh --para-arrancar', self.llamadas())
        r = self.lanza(FALLA='docker compose pull db', ID_ANTES='')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f'No se ha podido descargar {self.BD}. Sin internet, cárgala con docker load', r.stdout)
        for servicio, imagen in (('web', self.APP), ('proxy', self.PROXY)):
            with self.subTest(servicio):
                r = self.lanza(FALLA=f'docker compose pull {servicio}', ID_ANTES=antes)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(f'No se ha podido descargar {imagen}. Sin internet, cárgala con docker load', r.stdout)
                llamadas = self.llamadas()
                self.assertNotIn('comprueba_imagen.sh --para-arrancar', llamadas)
                # las que ya se habían descargado (la base, y la de web si falla la del proxy) vuelven a su nombre
                fin = llamadas[llamadas.index(f'docker compose pull {servicio}') + 1:]
                devueltas = [self.BD, self.APP, self.PROXY] if servicio == 'proxy' else [self.BD, self.APP]
                self.assertEqual(sorted(fin), sorted(f'docker tag {antes} {i}' for i in devueltas))

    CUENTAS = (('INVENTARIO_BD_CLAVE_APLICACION', 'de la aplicación', '5' * 64),
               ('INVENTARIO_BD_CLAVE_ESCANER', 'del escáner (escaner)', '9' * 64))

    def contrasenas_bd(self, variable='INVENTARIO_BD_CLAVE_APLICACION'):
        return re.findall(rf'(?m)^{variable}=(.*)$', self.env.read_text())

    def sin_contrasenas(self, *variables):
        """El .env de siempre sin las líneas de esas contraseñas (sin ninguna, si no se dice)."""
        quitar = variables or [variable for variable, _, _ in self.CUENTAS]
        return ''.join(linea for linea in self.ENV.splitlines(keepends=True) if linea.split('=', 1)[0] not in quitar)

    def test_la_contrasena_de_la_base_se_pone_una_vez(self):
        """Las de las cuentas de la aplicación y del escáner en la base (cuenta_bd.sh): si el .env no las lleva, una
        nueva de cada al final, solo para root, antes de cualquier docker compose (compose.yaml no hace nada sin
        ellas); la segunda vez, se dejan."""
        for antes in (f'{self.sin_contrasenas()}INVENTARIO_CLAVE_CIFRADO={"0" * 64}\n', ''):
            with self.subTest(antes=antes[-20:]):
                self.escribe_env(antes)
                r = self.lanza()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                [clave] = self.contrasenas_bd()
                [del_escaner] = self.contrasenas_bd('INVENTARIO_BD_CLAVE_ESCANER')
                self.assertRegex(clave, r'^[0-9a-f]{64}$')
                self.assertRegex(del_escaner, r'^[0-9a-f]{64}$')
                self.assertNotEqual(clave, del_escaner)
                texto = self.env.read_text()
                self.assertTrue(texto.startswith(antes))
                hoy = time.strftime("%d/%m/%Y")
                self.assertEqual(texto.splitlines()[-4:], [
                    f'# la de la cuenta de la aplicación en la base (cuenta_bd.sh); la puso actualizar.sh el {hoy}',
                    f'INVENTARIO_BD_CLAVE_APLICACION={clave}',
                    f'# la de la cuenta del escáner (escaner) en la base (cuenta_bd.sh); la puso actualizar.sh el {hoy}',
                    f'INVENTARIO_BD_CLAVE_ESCANER={del_escaner}'])
                self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
                salida = r.stdout.splitlines()
                for cuenta in ('de la aplicación', 'del escáner (escaner)'):
                    [i] = [i for i, linea in enumerate(salida) if f'Contraseña de la cuenta {cuenta} en la base' in linea]
                    self.assertEqual(salida[i + 1].strip(), f'Generada y escrita en {self.aqui}/.env.')
                self.assertNotIn(clave, r.stdout + r.stderr)
                self.assertNotIn(del_escaner, r.stdout + r.stderr)
                r = self.lanza()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.env.read_text(), texto)
        # cada vez, otra
        self.escribe_env('')
        self.lanza()
        self.assertNotEqual(self.contrasenas_bd(), [clave])
        # antes que cualquier docker compose
        texto = (SERVIDOR / 'actualizar.sh').read_text(encoding='utf-8')
        self.assertLess(texto.index("pon_clave_bd INVENTARIO_BD_CLAVE_ESCANER 'del escáner (escaner)'"),
                        re.search(r'(?m)^[^#\n]*docker compose', texto).start())

    def test_la_contrasena_de_la_base_vacia_se_rellena_en_su_sitio(self):
        # las órdenes de verdad que lee el .env o escribe el nuevo, apuntando su línea de órdenes: la contraseña no va
        # en ninguna (ps la enseña a cualquiera del servidor)
        ordenes = self.carpeta / 'ordenes'
        for orden in ('sed', 'awk', 'grep', 'tr', 'tail', 'head', 'cat', 'cut', 'tee', 'mv', 'cp'):
            if real := shutil.which(orden):
                apunta = self.carpeta / 'bin' / orden
                apunta.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{ordenes}"\nexec {real} "$@"\n')
                apunta.chmod(0o755)
        for variable, _, _ in self.CUENTAS:
            for vacia in (f'{variable}=', f'{variable}=""', f"{variable}=''", f'{variable}=  ', f'{variable}=\r'):
                with self.subTest(vacia):
                    ordenes.unlink(missing_ok=True)
                    lineas = self.sin_contrasenas(variable).splitlines() + [f'INVENTARIO_CLAVE_CIFRADO={"0" * 64}']
                    lineas.insert(2, vacia)
                    self.escribe_env('\n'.join(lineas) + '\n')
                    r = self.lanza()
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    [clave] = self.contrasenas_bd(variable)
                    self.assertRegex(clave, r'^[0-9a-f]{64}$')
                    lineas[2] = f'{variable}={clave}'
                    self.assertEqual(self.env.read_text(), '\n'.join(lineas) + '\n')
                    self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
                    self.assertIn('.env', ordenes.read_text())
                    self.assertNotIn(clave, ordenes.read_text())

    def test_una_contrasena_de_la_base_que_no_vale_no_toca_nada(self):
        """La que ya está se deja (cuenta_bd.sh se la pone a la cuenta), si vale: al menos 32 letras o cifras. Si no,
        lo dice antes de tocar nada (ni la clave de cifrado)."""
        for variable, _, _ in self.CUENTAS:
            sin = self.sin_contrasenas(variable)
            for valor in ('Una-Puesta-A-Mano-1234567890abcdef', 'corta' * 6, 'con espacios ' + 'a' * 32,
                          'a' * 40 + '$'):
                with self.subTest(variable=variable, valor=valor):
                    antes = f'{sin}{variable}="{valor}"\n'
                    self.escribe_env(antes)
                    r = self.lanza()
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(f'{variable}, en', r.stdout)
                    self.assertIn('hacen falta al menos 32 letras o cifras', r.stdout)
                    self.assertIn('No se ha cambiado nada.', r.stdout)
                    self.assertEqual(self.llamadas(), [])
                    self.assertEqual(self.env.read_text(), antes)
            for valor in ('UnaPuestaAMano1234567890abcdefXY', '"' + 'b' * 40 + '"'):
                with self.subTest(variable=variable, valor=valor):
                    antes = f'{sin}INVENTARIO_CLAVE_CIFRADO={"0" * 64}\n{variable}={valor}\n'
                    self.escribe_env(antes)
                    r = self.lanza()
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertEqual(self.env.read_text(), antes)

    def test_la_del_escaner_no_es_la_de_la_aplicacion(self):
        """Con la misma, el escáner entraría como la aplicación: lo dice antes de tocar nada."""
        antes = (f'{self.sin_contrasenas()}INVENTARIO_BD_CLAVE_APLICACION={"7" * 64}\n'
                 f'INVENTARIO_BD_CLAVE_ESCANER="{"7" * 64}"\n')
        self.escribe_env(antes)
        r = self.lanza()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('INVENTARIO_BD_CLAVE_ESCANER, en', r.stdout)
        self.assertIn('es la misma que INVENTARIO_BD_CLAVE_APLICACION', r.stdout)
        self.assertEqual(self.llamadas(), [])
        self.assertEqual(self.env.read_text(), antes)

    def test_sin_la_cuenta_de_la_base_no_migra(self):
        """Si cuenta_bd.sh falla, actualizar.sh para: ni migraciones ni arranque (la web sigue con lo de antes)."""
        self.con_clave()
        r = self.lanza(FALLA='cuenta_bd.sh --para-migrar')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.llamadas()[-2:], ['docker compose up -d --wait db', 'cuenta_bd.sh --para-migrar'])
        # y si falla la de después de migrar, no arranca con lo nuevo (el historial seguiría de la aplicación)
        r = self.lanza(FALLA='cuenta_bd.sh ')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.llamadas()[-2:], ['docker compose run --rm --no-deps web python manage.py prepara_grupos',
                                                'cuenta_bd.sh'])
        self.assertIn('el historial sigue a nombre de la aplicación', r.stdout + r.stderr)


@unittest.skipUnless(shutil.which('bash') and shutil.which('openssl'), 'sin bash o sin openssl')
class Arrancar(SimpleTestCase):
    """docker/local/arrancar.sh con su carpeta en una temporal (INVENTARIO_LOCAL) y docker y chgrp de mentira."""
    ANTES = ['INVENTARIO_IMAGEN=inventario:local', 'INVENTARIO_HOSTS=localhost,127.0.0.1', 'COMPOSE_PROFILES=',
             'INVENTARIO_BD_CLAVE_APLICACION=' + '5' * 64, 'INVENTARIO_BD_CLAVE_ESCANER=' + '9' * 64]

    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.carpeta, ignore_errors=True)
        self.local = self.carpeta / 'inventario-local'
        (self.local / 'certs').mkdir(parents=True)
        for nombre in ('inventario.crt', 'inventario.key'):     # con certificado, para no generar uno
            (self.local / 'certs' / nombre).write_text('inventado\n')
        (self.carpeta / 'bin').mkdir()
        for nombre in ('docker', 'chgrp', 'chown'):
            (self.carpeta / 'bin' / nombre).write_text(FALSO)
            (self.carpeta / 'bin' / nombre).chmod(0o755)
        self.env = self.local / '.env'
        self.entorno = {**os.environ, 'PATH': f'{self.carpeta / "bin"}:{os.environ["PATH"]}',
                        'REGISTRO': str(self.carpeta / 'registro'), 'INVENTARIO_LOCAL': str(self.local), 'ACTIVOS': ''}

    def lanza(self):
        r = subprocess.run(['bash', str(DOCKER / 'local' / 'arrancar.sh')], capture_output=True, text=True,
                           env=self.entorno, cwd=self.carpeta)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.local / '.env.nuevo').exists())
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        return r

    def claves(self):
        return re.findall(r'(?m)^INVENTARIO_CLAVE_CIFRADO=(.*)$', self.env.read_text())

    def test_el_env_que_crea_lleva_la_clave(self):
        self.assertIn('creados en', self.lanza().stdout)
        # y las carpetas de la copia de antes de sobrescribir (compose.yaml): la de las copias, solo para la web
        self.assertTrue((self.local / 'clave-copias').is_dir())
        self.assertEqual((self.local / 'copias').stat().st_mode & 0o777, 0o700)
        self.assertIn(f'{self.local} | chown 10001 copias', (self.carpeta / 'registro').read_text())
        [clave] = self.claves()
        self.assertRegex(clave, r'^[0-9a-f]{64}$')
        # y las de las cuentas de la aplicación y del escáner en la base (cuenta_bd.sh, que se copia junto a
        # compose.yaml), distintas
        [aplicacion] = re.findall(r'(?m)^INVENTARIO_BD_CLAVE_APLICACION=([0-9a-f]{64})$', self.env.read_text())
        [escaner] = re.findall(r'(?m)^INVENTARIO_BD_CLAVE_ESCANER=([0-9a-f]{64})$', self.env.read_text())
        self.assertNotEqual(aplicacion, escaner)
        self.assertTrue((self.local / 'cuenta_bd.sh').is_file())
        texto = self.env.read_text()
        r = self.lanza()
        self.assertEqual(self.env.read_text(), texto)
        self.assertNotIn('clave de cifrado nueva', r.stdout)
        self.assertNotIn('contraseña nueva', r.stdout)

    def test_un_env_sin_la_clave_o_vacia(self):
        for vacia in (None, 'INVENTARIO_CLAVE_CIFRADO=', 'INVENTARIO_CLAVE_CIFRADO=""', "INVENTARIO_CLAVE_CIFRADO=' '",
                      'INVENTARIO_CLAVE_CIFRADO=  ', f'INVENTARIO_CLAVE_CIFRADO={"1" * 64}\nINVENTARIO_CLAVE_CIFRADO='):
            with self.subTest(linea=vacia):
                lineas = self.ANTES if vacia is None else [*self.ANTES[:1], vacia, *self.ANTES[1:]]
                self.env.write_text('\n'.join(lineas) + '\n')
                self.env.chmod(0o600)
                self.assertIn('con la clave de cifrado nueva', self.lanza().stdout)
                [clave] = self.claves()
                self.assertRegex(clave, r'^[0-9a-f]{64}$')
                self.assertNotEqual(clave, '1' * 64)
                self.assertEqual(self.env.read_text(),
                                 '\n'.join([*self.ANTES, f'INVENTARIO_CLAVE_CIFRADO={clave}']) + '\n')
        # la que ya tiene se queda, con sus comillas
        con_clave = '\n'.join([*self.ANTES, 'INVENTARIO_CLAVE_CIFRADO="una-clave-que-ya-estaba-antes-12345"']) + '\n'
        self.env.write_text(con_clave)
        self.assertNotIn('clave de cifrado nueva', self.lanza().stdout)
        self.assertEqual(self.env.read_text(), con_clave)

    def test_un_env_sin_la_contrasena_de_la_base_o_vacia(self):
        """Un .env de antes de las cuentas de la aplicación o del escáner en la base: se le añade su contraseña; la
        base, con sus cuentas (cuenta_bd.sh): todo de la aplicación para migrar y, después, el historial cerrado."""
        cifrado = f'INVENTARIO_CLAVE_CIFRADO={"1" * 64}'
        for variable in ('INVENTARIO_BD_CLAVE_APLICACION', 'INVENTARIO_BD_CLAVE_ESCANER'):
            otras = [linea for linea in self.ANTES if not linea.startswith(f'{variable}=')]
            for vacia in (None, f'{variable}=', f'{variable}=""'):
                with self.subTest(linea=vacia, variable=variable):
                    lineas = [*otras, cifrado] + ([] if vacia is None else [vacia])
                    self.env.write_text('\n'.join(lineas) + '\n')
                    self.env.chmod(0o600)
                    (self.carpeta / 'registro').unlink(missing_ok=True)
                    r = self.lanza()
                    self.assertIn(f'con la contraseña nueva de una cuenta en la base ({variable})', r.stdout)
                    self.assertEqual(r.stdout.count('contraseña nueva'), 1)
                    [clave] = re.findall(rf'(?m)^{variable}=(.*)$', self.env.read_text())
                    self.assertRegex(clave, r'^[0-9a-f]{64}$')
                    self.assertEqual(self.env.read_text(), '\n'.join([*otras, cifrado, f'{variable}={clave}']) + '\n')
                    registro = (self.carpeta / 'registro').read_text().splitlines()
                    llamadas = [linea.split(' | ', 1)[1] for linea in registro]
                    migrar = llamadas.index('docker compose run --rm --no-deps web python manage.py migrate --noinput')
                    self.assertLess(llamadas.index('docker compose up -d --wait db'), migrar)
                    # cuenta_bd.sh, que es el de verdad, solo llama a docker: antes y después de migrar
                    psql = [i for i, llamada in enumerate(llamadas) if llamada.startswith('docker compose exec -T -e')]
                    self.assertTrue(psql and min(psql) < migrar < max(psql), llamadas)


# docker de mentira para cambia_postgres.sh: los contenedores, los volúmenes y lo que contestan, en el JSON de $ESTADO,
# que cambia como cambiaría Docker (docker compose run crea el volumen y la carpeta de la versión de la imagen, stop
# para, volume rm lo quita...); apunta cada llamada en $REGISTRO. La llamada que sea «falla» en el estado, falla
DOCKER_DE_LA_BASE = r'''#!{python}
import json, os, sys
args = sys.argv[1:]
with open(os.environ['REGISTRO'], 'a', encoding='utf-8') as f:
    f.write(' '.join(args) + '\n')
RUTA = os.environ['ESTADO']
e = json.load(open(RUTA, encoding='utf-8'))
ANTES = json.dumps(e, sort_keys=True)


def sale(codigo=0, texto=None):
    # solo si ha cambiado, y de una vez: en pg_dump | pg_restore van dos a la vez
    if json.dumps(e, sort_keys=True) != ANTES:
        json.dump(e, open(f'{RUTA}.{os.getpid()}', 'w', encoding='utf-8'))
        os.replace(f'{RUTA}.{os.getpid()}', RUTA)
    if texto:
        print(texto)
    sys.exit(codigo)


if ' '.join(args) == e.get('falla'):
    sale(1)
if args[:4] == ['run', '--rm', '--entrypoint', 'postgres']:
    sale(0, f"postgres (PostgreSQL) {e['nueva']}.0 (Debian {e['nueva']}.0-1.pgdg13+1)")
if args[:2] == ['compose', 'config']:
    sale(0, f"name: {e['proyecto']}\nservices:\n  db:\n    image: postgres")
if args[0] == 'ps':
    # solo el contenedor del servicio db de esta instalación (no uno de docker compose run)
    if not {f"label=com.docker.compose.project={e['proyecto']}", 'label=com.docker.compose.service=db',
            'label=com.docker.compose.oneoff=False'} <= set(args):
        sale(0, '')
    sale(0, e['antes'] if args[1] == '-aq' or e['antes_en_marcha'] else '')
if args[:2] == ['compose', 'ps'] and '--services' in args:
    sale(0, '\n'.join(e['servicios']))
if args[:2] == ['compose', 'stop']:
    e['servicios'] = [s for s in e['servicios'] if s not in args[2:]]
    sale()
if args[:2] == ['compose', 'start']:
    e['servicios'] += [s for s in args[2:] if s not in e['servicios']]
    sale()
if args[:2] == ['compose', 'run']:
    e['compose_file'] = os.environ.get('COMPOSE_FILE', '')
    e['ultimo_fichero'] = open(e['compose_file'].split(':')[-1], encoding='utf-8').read()
    e['copia'] = args[args.index('--name') + 1]
    e['copia_en_marcha'] = True
    e['volumen_existe'] = True
    e['carpetas'].append(str(e['nueva']))
    sale()
if args[0] == 'start':
    e['antes_en_marcha'] = True
    sale()
if args[0] == 'inspect':
    formato, quien = args[2], args[3]
    if 'com.docker.compose.project' in formato:
        sale(0, e['proyecto'])
    if '.State.Running' in formato:
        sale(0, 'true' if e.get('copia_en_marcha') else 'false')
    if '"/var/lib/postgresql/data"' in formato:
        sale(0, e['datos'] if quien == e['antes'] else '')
    if '"/var/lib/postgresql"' in formato:
        sale(0, e['volumen'] if quien == e.get('copia') or not e['datos'] else '')
if args[:2] == ['volume', 'ls']:
    if f"label=com.docker.compose.project={e['proyecto']}" not in args:
        sale(0, '')
    if 'label=com.docker.compose.volume=datos' in args:
        sale(0, e['datos'])
    sale(0, e['volumen'] if e['volumen_existe'] else '')
if args[:2] == ['volume', 'rm']:
    e['volumen_existe'], e['carpetas'] = False, []
    sale()
if args[:2] == ['run', '--rm'] and '--entrypoint' in args:
    programa, ruta = args[args.index('--entrypoint') + 1], args[-1]
    volumen, carpeta = args[args.index('-v') + 1].split(':')[0], (ruta.split('/') + [''])[2]
    if programa == 'ls' and ruta == '/v':
        sale(0, '\n'.join(e['carpetas']))
    if programa == 'ls':
        sale(0 if carpeta in e['carpetas'] else 2)
    if programa == 'stat':
        # cuándo se usó por última vez (su pg_control): la del volumen de antes o la de una carpeta del nuevo
        usada = e.get('usada', {}).get('datos' if volumen == e['datos'] else carpeta)
        sale(1) if usada is None else sale(0, str(usada))
    if programa == 'rm':
        e['carpetas'].remove(carpeta)
        sale()
if args[0] == 'exec':
    resto = args[1:]
    while resto[0] in ('-i', '-e'):
        resto = resto[2:] if resto[0] == '-e' else resto[1:]
    quien, programa = resto[:2]
    nueva = quien == e.get('copia')
    if programa == 'pg_isready':
        sale(0 if e['copia_en_marcha' if nueva else 'antes_en_marcha'] else 2)
    if programa == 'pg_dump':
        sale(0, 'VOLCADO DE PRUEBA')
    if programa == 'pg_restore':
        e['restaurado'] = sys.stdin.read()
        # con la cuenta de la aplicación ya en la base nueva (--role=aplicacion)
        e['restaurado_con_cuenta'] = e.get('cuenta_creada', False)
        sale(1 if e.get('restore_falla') else 0)
    consulta = args[-1]
    if consulta == 'show server_version_num':
        sale(0, str(e['vieja'] * 10000 + 5))
    if 'query_to_xml' in consulta:
        sale(0, e.get('cuenta_nueva', e['cuenta']) if nueva else e['cuenta'])
    if 'count(*) from pg_class' in consulta:
        sale(0, str(e.get('tablas_nueva', 0)))
    if 'CREATE ROLE %I NOLOGIN' in consulta and nueva:
        e['cuenta_creada'] = not e.get('cuenta_falla')
        sale(1 if e.get('cuenta_falla') else 0)
if args[0] == 'stop':
    e['copia_en_marcha'] = False
    sale()
if args[0] == 'rm':
    e['copia_en_marcha'] = False
    e['copia_quitada'] = True
    sale()
if args[0] == 'logs':
    sale(0, 'registro de la base nueva')
print('docker de mentira: no sé qué hacer con', args, file=sys.stderr)
sale(3)
'''


@unittest.skipUnless(shutil.which('bash'), 'sin bash')
class CambiaPostgres(SimpleTestCase):
    """cambia_postgres.sh, copiado a una carpeta de instalación con un comprueba_imagen.sh de mentira (la imagen de la
    base, la del .env) y un docker de mentira que lleva el estado de los contenedores y los volúmenes."""
    IMAGEN = 'ghcr.io/ejemplo/inventario/db:v2'
    TODOS = ['db', 'web', 'tareas', 'lecturas', 'descubrimiento', 'proxy']

    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.carpeta, ignore_errors=True)
        self.aqui = self.carpeta / 'inventario-prueba'
        self.aqui.mkdir()
        shutil.copy(SERVIDOR / 'cambia_postgres.sh', self.aqui)
        (self.aqui / 'comprueba_imagen.sh').write_text(f'[ "$*" = "--imagen db" ] && echo {self.IMAGEN}\n')
        (self.carpeta / 'bin').mkdir()
        docker = self.carpeta / 'bin' / 'docker'
        docker.write_text(DOCKER_DE_LA_BASE.replace('{python}', sys.executable))
        docker.chmod(0o755)
        self.registro, self.estado = self.carpeta / 'registro', self.carpeta / 'estado.json'

    def lanza(self, entorno=None, **estado):
        """Con la base de antes en marcha (la 17, en el volumen «datos» de antes), web, tareas, lecturas,
        descubrimiento y el proxy, sin el volumen nuevo; o lo que se diga."""
        e = {'nueva': 19, 'vieja': 17, 'antes': 'c0ffee', 'antes_en_marcha': True, 'proyecto': 'inventario-prueba',
             'datos': 'inventario-prueba_datos', 'volumen': 'inventario-prueba_postgres', 'volumen_existe': False,
             'carpetas': [], 'servicios': list(self.TODOS), 'cuenta': 'maquinas 3\nsegmentos 5', **estado}
        self.estado.write_text(json.dumps(e))
        self.registro.unlink(missing_ok=True)
        r = subprocess.run(['bash', str(self.aqui / 'cambia_postgres.sh')], capture_output=True, text=True,
                           env={**{k: v for k, v in os.environ.items() if k != 'COMPOSE_FILE'},
                                'PATH': f'{self.carpeta / "bin"}:{os.environ["PATH"]}', 'REGISTRO': str(self.registro),
                                'ESTADO': str(self.estado), **(entorno or {})}, cwd=self.carpeta)
        self.assertNotIn('docker de mentira', r.stderr)
        return r, json.loads(self.estado.read_text())

    def llamadas(self):
        return self.registro.read_text().splitlines() if self.registro.exists() else []

    def cambian(self):
        """Las llamadas que paran, arrancan, crean o quitan algo."""
        return [c for c in self.llamadas()
                if c.startswith(('compose stop', 'compose start', 'compose run', 'start ', 'stop ', 'rm ', 'volume rm'))
                or '--entrypoint rm' in c]

    def test_de_la_17_a_la_19(self):
        """Para lo que escribe en la base (no el proxy ni la base de antes) y arranca la nueva aparte, con la imagen y
        el volumen de la configuración nueva; le pasa la de antes (pg_dump | pg_restore, en una transacción), comprueba
        las filas de cada tabla y la para y la quita. La de antes se queda en marcha y sin tocar, y dice cómo borrarla.
        Lo parado lo arranca actualizar.sh."""
        r, e = self.lanza()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        copia = e['copia']
        self.assertRegex(copia, r'^inventario-prueba-postgres-19-\d+$')
        self.assertEqual(self.cambian(), ['compose stop web tareas lecturas descubrimiento',
                                          f'compose run -d --no-deps --name {copia} db', f'stop -t 120 {copia}',
                                          f'rm -v {copia}'])
        llamadas = self.llamadas()
        self.assertLess(llamadas.index(f'exec {copia} pg_isready -q -h 127.0.0.1 -U inventario -d inventario'),
                        llamadas.index('exec c0ffee pg_dump -U inventario -Fc inventario'))
        # los carga la cuenta de la aplicación, no el superusuario (lo que se ejecuta al cargarlos es suyo), sin los
        # dueños de la copia; las cuentas, creadas antes en la base nueva, sin entrar, la de la aplicación dueña de la
        # base (la contraseña se la pone después cuenta_bd.sh). Las otras dos, para los permisos de la copia
        self.assertIn(f'exec -i {copia} pg_restore -U inventario --role=aplicacion -d inventario --no-owner '
                      '--exit-on-error --single-transaction', llamadas)
        self.assertEqual(e['restaurado'], 'VOLCADO DE PRUEBA\n')
        self.assertTrue(e['restaurado_con_cuenta'])
        [cuenta] = [c for c in llamadas if 'CREATE ROLE' in c]
        self.assertIn(f'{copia} psql -U inventario -d inventario -X -q -v ON_ERROR_STOP=1 -c DO $$ DECLARE cuenta text; '
                      "BEGIN FOREACH cuenta IN ARRAY ARRAY['aplicacion', 'escaner', 'historial'] LOOP IF NOT EXISTS "
                      "(SELECT FROM pg_roles WHERE rolname = cuenta) THEN EXECUTE format('CREATE ROLE %I NOLOGIN', "
                      "cuenta); END IF; END LOOP; END $$; ALTER DATABASE inventario OWNER TO aplicacion", cuenta)
        # las consultas del superusuario en las dos bases, solo con lo de PostgreSQL: un operador o una función que la
        # aplicación dejara en public no se ejecuta como superusuario
        consultas = [c for c in llamadas if ' psql ' in c and 'server_version_num' not in c]
        self.assertEqual(len(consultas), 4)
        for consulta in consultas:
            self.assertTrue(consulta.startswith('exec -e PGOPTIONS=-c search_path=pg_catalog,pg_temp '), consulta)
        self.assertTrue(e['antes_en_marcha'])
        self.assertEqual(e['servicios'], ['db', 'proxy'])
        # sin red (no choca con la IP fija del bastionado) y con la configuración de aquí; el fichero de más, quitado
        compose, sin_red = e['compose_file'].rsplit(':', 1)
        self.assertEqual(compose, 'compose.yaml')
        self.assertEqual(e['ultimo_fichero'], 'services:\n  db:\n    network_mode: none\n    networks: !reset {}\n'
                                              '    ports: !reset []\n')
        self.assertFalse(Path(sin_red).exists())
        self.assertTrue(e['volumen_existe'])
        self.assertIn('PostgreSQL 17 → 19: se pasan los datos a la base nueva', r.stdout)
        self.assertIn('Hecho: 2 tablas, todas con las mismas filas, en PostgreSQL 19 '
                      '(volumen inventario-prueba_postgres).', r.stdout)
        self.assertIn('La de antes sigue en el volumen inventario-prueba_datos, sin tocar (para volver atrás).',
                      r.stdout)
        self.assertIn('      docker volume rm inventario-prueba_datos\n', r.stdout)

    def test_si_no_hace_falta_no_hace_nada(self):
        """Ya en la versión de la imagen y en el volumen nuevo, o sin base todavía (primera instalación): ni para ni
        arranca nada."""
        for estado, dice in (({'vieja': 19, 'datos': ''}, 'ya es PostgreSQL 19: nada que pasar'),
                             ({'antes': '', 'antes_en_marcha': False, 'datos': ''},
                              'no hay base todavía (primera instalación): será PostgreSQL 19'),
                             # sin el contenedor (docker compose down), ya pasada; la de antes sigue, para volver atrás
                             ({'antes': '', 'antes_en_marcha': False, 'volumen_existe': True, 'carpetas': ['19'],
                               'usada': {'datos': 100, '19': 200}}, 'ya es PostgreSQL 19: nada que pasar')):
            with self.subTest(dice):
                r, e = self.lanza(**estado)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(dice, r.stdout)
                self.assertEqual(self.cambian(), [])
                self.assertEqual(e['servicios'], self.TODOS)

    def test_la_base_nueva_con_los_ficheros_de_docker_compose_de_aqui(self):
        """Los que lee docker compose (compose.yaml y el compose.override.yaml del bastionado, o los de COMPOSE_FILE,
        del entorno o del .env) y el que le quita la red."""
        (self.aqui / 'compose.override.yaml').write_text('services: {}\n')
        r, e = self.lanza()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(e['compose_file'].rsplit(':', 1)[0], 'compose.yaml:compose.override.yaml')
        (self.aqui / '.env').write_text('INVENTARIO_BD_CLAVE=x\nCOMPOSE_FILE="compose.yaml:otro.yaml"\n')
        r, e = self.lanza()
        self.assertEqual(e['compose_file'].rsplit(':', 1)[0], 'compose.yaml:otro.yaml')
        r, e = self.lanza(entorno={'COMPOSE_FILE': 'a.yaml:b.yaml'})
        self.assertEqual(e['compose_file'].rsplit(':', 1)[0], 'a.yaml:b.yaml')

    def test_sin_el_contenedor_de_la_base_no_arranca_una_vacia(self):
        """Con los datos de antes en su volumen y sin su contenedor (docker compose down), la base nueva no los
        puede leer: no sigue, sin parar ni crear nada."""
        for estado, volumen in (({}, 'inventario-prueba_datos'),
                                ({'nueva': 20, 'datos': '', 'volumen_existe': True, 'carpetas': ['19']},
                                 'inventario-prueba_postgres')):
            with self.subTest(volumen):
                r, e = self.lanza(antes='', antes_en_marcha=False, **estado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(f'Hay datos de una base de antes (volumen {volumen}) y no su contenedor', r.stdout)
                self.assertIn('No se ha cambiado nada.', r.stdout)
                self.assertEqual(self.cambian(), [])
                self.assertEqual(e['servicios'], self.TODOS)

    def test_sin_el_contenedor_y_con_la_de_antes_usada_despues_no_sigue(self):
        """Se volvió atrás, se siguió con la de antes y docker compose down: la de la 19 no tiene lo de después. No
        sigue, y dice qué hacer."""
        for estado, volumen in (({'usada': {'datos': 300, '19': 200}}, 'inventario-prueba_datos'),
                                ({'nueva': 20, 'datos': '', 'carpetas': ['19', '20'], 'usada': {'19': 300, '20': 200}},
                                 'inventario-prueba_postgres')):
            with self.subTest(volumen):
                r, e = self.lanza(**{'antes': '', 'antes_en_marcha': False, 'volumen_existe': True,
                                     'carpetas': ['19'], **estado})
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                nueva = e['nueva']
                self.assertIn(f'La base de antes (volumen {volumen}) se ha usado después de pasarla a PostgreSQL '
                              f'{nueva}', r.stdout)
                self.assertIn(f'(docker run --rm -v inventario-prueba_postgres:/v --entrypoint rm {self.IMAGEN} -rf '
                              f'/v/{nueva})', r.stdout)
                self.assertEqual(self.cambian(), [])
                self.assertIn(str(nueva), e['carpetas'])

    def test_con_la_base_parada_la_arranca_para_leerla(self):
        r, e = self.lanza(antes_en_marcha=False, servicios=['proxy'])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        cambian = self.cambian()
        self.assertEqual(cambian[0], 'start c0ffee')
        self.assertEqual(cambian[1], f'compose run -d --no-deps --name {e["copia"]} db')
        self.assertEqual(e['restaurado'], 'VOLCADO DE PRUEBA\n')

    def test_una_imagen_de_antes_de_la_18_no(self):
        """Con una imagen de antes de la 18, el volumen en /var/lib/postgresql no recogería los datos: no sigue."""
        r, e = self.lanza(nueva=17)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f'La imagen de la base ({self.IMAGEN}) es PostgreSQL 17, y este compose.yaml necesita la 18',
                      r.stdout)
        self.assertEqual(self.cambian(), [])

    def test_si_algo_falla_todo_sigue_como_estaba(self):
        """Si no se pasan los datos, si la base nueva no estaba vacía o si no tiene las mismas filas: quita lo que
        ha creado (el contenedor y el volumen nuevo), vuelve a arrancar lo que había parado y sale con 1. La de antes,
        en marcha y sin tocar."""
        for estado, dice in (({'restore_falla': True}, 'No se han podido pasar los datos.'),
                             ({'cuenta_falla': True}, 'No se han podido crear las cuentas de la aplicación en la '
                                                      'base nueva.'),
                             ({'tablas_nueva': 7}, 'La base nueva no está vacía'),
                             ({'cuenta_nueva': 'maquinas 3\nsegmentos 4'},
                              'La base nueva no tiene las mismas filas que la de antes.')):
            with self.subTest(dice):
                r, e = self.lanza(**estado)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(dice, r.stdout)
                self.assertIn('La base sigue como estaba (PostgreSQL 17)', r.stdout)
                self.assertIn('No se ha cambiado nada.', r.stdout)
                self.assertEqual(self.cambian()[-3:], [f'rm -fv {e["copia"]}', 'volume rm inventario-prueba_postgres',
                                                       'compose start web tareas lecturas descubrimiento'])
                self.assertFalse(e['volumen_existe'])
                self.assertTrue(e['antes_en_marcha'])
                self.assertEqual(sorted(e['servicios']), sorted(self.TODOS))
        self.assertIn('< segmentos 5\n---\n> segmentos 4', r.stdout)

    def test_en_el_volumen_que_ya_esta_solo_quita_su_carpeta(self):
        """La versión siguiente (de la 19 a la 20) va en el mismo volumen, junto a la de antes, que está en marcha: si
        algo falla, solo se quita la carpeta de la nueva, nunca el volumen. Si sale bien, la de antes sigue en su
        carpeta, y dice cómo borrar solo esa."""
        antes = {'vieja': 19, 'nueva': 20, 'datos': '', 'volumen_existe': True, 'carpetas': ['19']}
        r, e = self.lanza(**antes, cuenta_nueva='maquinas 2')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f'run --rm -v inventario-prueba_postgres:/v --entrypoint rm {self.IMAGEN} -rf /v/20',
                      self.cambian())
        self.assertNotIn('volume rm', ' '.join(self.cambian()))
        self.assertEqual(e['carpetas'], ['19'])
        r, e = self.lanza(**antes)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(e['carpetas'], ['19', '20'])
        self.assertIn('La de antes sigue en 19/ del volumen inventario-prueba_postgres, sin tocar', r.stdout)
        self.assertIn(f'docker run --rm -v inventario-prueba_postgres:/v --entrypoint rm {self.IMAGEN} -rf /v/19',
                      r.stdout)

    def test_si_el_volumen_ya_tiene_esa_version_no_le_pasa_nada_encima(self):
        """De un intento anterior que no acabó: no para nada, no arranca nada ni borra nada; dice cómo quitar solo esa
        carpeta."""
        r, e = self.lanza(volumen_existe=True, carpetas=['19'])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('El volumen inventario-prueba_postgres ya tiene una carpeta 19/', r.stdout)
        self.assertIn('La base sigue como estaba (PostgreSQL 17). No se ha cambiado nada.', r.stdout)
        self.assertIn(f'docker run --rm -v inventario-prueba_postgres:/v --entrypoint rm {self.IMAGEN} -rf /v/19',
                      r.stdout)
        self.assertEqual(self.cambian(), [])
        self.assertEqual(e['carpetas'], ['19'])
        self.assertEqual(e['servicios'], self.TODOS)


# docker de mentira para cuenta_bd.sh: apunta cada llamada y guarda lo que le llega por la entrada (el SQL, las
# contraseñas y la comprobación); LISTA, FALLA_CLAVE (la cuenta con la que falla) y QUEDA dicen qué contesta
DOCKER_DE_LA_CUENTA = r"""#!/bin/sh
printf '%s\n' "$*" >> "$REGISTRO"
case "$*" in
  *' pg_isready '*) exit "$LISTA" ;;
  *'\password '*)
    cuenta=${*##* }
    cat > "$ENTRADAS/clave_$cuenta"
    printf 'Enter new password for user "%s": \nEnter it again: \n' "$cuenta" >&2
    [ "$FALLA_CLAVE" != "$cuenta" ] || { echo 'psql: error: la base no contesta' >&2; exit 1; } ;;
  *' -At -v modo='*) cat > "$ENTRADAS/comprueba"; printf '%s' "$QUEDA" ;;
  *) cat > "$ENTRADAS/sql" ;;
esac
"""


@unittest.skipUnless(shutil.which('bash'), 'sin bash')
class CuentaBd(SimpleTestCase):
    """cuenta_bd.sh, copiado a una carpeta de instalación con su .env, y un docker de mentira. Que el SQL hace lo que
    dice en un PostgreSQL de verdad (las cuentas, el historial que solo se añade, migrar y volver) lo comprueba
    nucleo/tests_cuentas_bd.py, con el superusuario de las pruebas (el de GitHub lo es); la copia y restaurarla, quien
    lo cambia, con Docker: ver el commit."""
    CLAVE, CLAVE_ESCANER = '6' * 64, '8' * 64
    PSQL = ('compose exec -T -e PGOPTIONS=-c search_path=pg_catalog,pg_temp db psql -U inventario -d inventario -X -q '
            '-v ON_ERROR_STOP=1')
    VARIABLES = ('INVENTARIO_BD_CLAVE_APLICACION', 'INVENTARIO_BD_CLAVE_ESCANER')

    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.carpeta, ignore_errors=True)
        self.aqui, self.entradas = self.carpeta / 'inventario-prueba', self.carpeta / 'entradas'
        self.aqui.mkdir()
        self.entradas.mkdir()
        shutil.copy(SERVIDOR / 'cuenta_bd.sh', self.aqui)
        (self.carpeta / 'bin').mkdir()
        docker = self.carpeta / 'bin' / 'docker'
        docker.write_text(DOCKER_DE_LA_CUENTA)
        docker.chmod(0o755)
        self.registro, self.env = self.carpeta / 'registro', self.aqui / '.env'
        self.env.write_text(f'INVENTARIO_BD_CLAVE=del-superusuario\nINVENTARIO_BD_CLAVE_APLICACION={self.CLAVE}\n'
                            f'INVENTARIO_BD_CLAVE_ESCANER={self.CLAVE_ESCANER}\n')

    def lanza(self, *opciones, **entorno):
        self.registro.unlink(missing_ok=True)
        for fichero in self.entradas.iterdir():
            fichero.unlink()
        base = {k: v for k, v in os.environ.items() if k not in self.VARIABLES}
        return subprocess.run(['bash', str(self.aqui / 'cuenta_bd.sh'), *opciones], capture_output=True, text=True,
                              cwd=self.carpeta,
                              env={**base, 'PATH': f'{self.carpeta / "bin"}:{os.environ["PATH"]}', 'LISTA': '0',
                                   'FALLA_CLAVE': '', 'QUEDA': '', 'REGISTRO': str(self.registro),
                                   'ENTRADAS': str(self.entradas), **entorno})

    def llamadas(self):
        return self.registro.read_text().splitlines() if self.registro.exists() else []

    def claves(self):
        return [(self.entradas / f'clave_{cuenta}').read_text() for cuenta in ('aplicacion', 'escaner')]

    def test_las_cuentas_sin_superusuario_y_el_historial_de_historial(self):
        r = self.lanza()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.llamadas(), ['compose exec -T db pg_isready -q -U inventario -d inventario',
                                           f'{self.PSQL} --single-transaction -v modo=',
                                           f'{self.PSQL} -c \\password aplicacion',
                                           f'{self.PSQL} -c \\password escaner', f'{self.PSQL} -At -v modo='])
        sql = (self.entradas / 'sql').read_text()
        # como superusuario, solo con lo de PostgreSQL (también en psql, arriba: PGOPTIONS): la aplicación es la
        # dueña de la base, y un operador o una función suya con el nombre de uno de PostgreSQL (o un search_path
        # puesto para la base) se ejecutaría como superusuario
        self.assertTrue(sql.startswith('SET search_path = pg_catalog, pg_temp;\n'), sql[:80])
        self.assertIn("SET LOCAL cuenta_bd.modo = :'modo';", sql)
        self.assertIn('ALTER DATABASE inventario RESET ALL;', sql)
        # las tres cuentas, si no están (se puede lanzar las veces que haga falta), y siempre sin ningún permiso de
        # más; ninguna es de otra cuenta (con SET ROLE tendría lo suyo) y nadie es de historial
        for cuenta, entra in (('aplicacion', 'LOGIN'), ('escaner', 'LOGIN'), ('historial', 'NOLOGIN')):
            self.assertIn(f"IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{cuenta}') THEN\n"
                          f"    CREATE ROLE {cuenta} {entra};", sql)
        self.assertIn("WHERE m.member = cuenta::regrole OR (cuenta = 'historial' AND m.roleid = cuenta::regrole)", sql)
        self.assertIn("EXECUTE format('REVOKE %s FROM %s GRANTED BY %s CASCADE', grupo.grupo, grupo.miembro, "
                      "grupo.quien);", sql)
        self.assertIn('ALTER ROLE aplicacion LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION '
                      'NOBYPASSRLS;', sql)
        self.assertIn('ALTER ROLE escaner LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION '
                      'NOBYPASSRLS CONNECTION LIMIT 20;', sql)
        self.assertIn('ALTER ROLE historial NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;',
                      sql)
        self.assertIn('ALTER DATABASE inventario OWNER TO aplicacion;', sql)
        # lo de public a nombre de otro, uno a uno (REASSIGN OWNED BY inventario se llevaría lo del sistema), sin lo de
        # las extensiones ni las secuencias de una columna (van con su tabla): lo del historial, de historial
        self.assertNotIn('REASSIGN', sql)
        for orden in ("EXECUTE format('ALTER %s %s OWNER TO %s', objeto.clase, objeto.nombre, objeto.dueno);",
                      "EXECUTE format('ALTER %s %s OWNER TO aplicacion', objeto.clase, objeto.nombre);",
                      "EXECUTE format('ALTER ROUTINE %s OWNER TO %s', objeto.nombre, objeto.dueno);",
                      "EXECUTE format('ALTER COLLATION %s OWNER TO aplicacion', objeto.nombre);",
                      "EXECUTE format('ALTER STATISTICS %s OWNER TO aplicacion', objeto.nombre);"):
            self.assertIn(orden, sql)
        self.assertEqual(sql.count("d.deptype = 'e'"), 4)
        self.assertIn("c.relkind = 'S' AND d.deptype IN ('a', 'i')", sql)
        # el historial: sus tablas (las de pghistory y la de los contextos), de historial, igual que public (su dueño
        # podría tirarlas); la aplicación solo las lee y les añade, y de los contextos completa los recientes
        self.assertIn("AND a.attname IN ('pgh_id', 'pgh_created_at', 'pgh_label')) = 3);", sql)
        self.assertIn('ALTER SCHEMA public OWNER TO historial;', sql)
        self.assertIn('ALTER SCHEMA public OWNER TO pg_database_owner;', sql)
        self.assertIn('REVOKE CREATE ON SCHEMA public FROM PUBLIC;', sql)
        self.assertIn("EXECUTE format('REVOKE ALL ON TABLE %s FROM aplicacion', objeto.nombre);", sql)
        self.assertIn("EXECUTE format('GRANT SELECT, INSERT ON TABLE %s TO aplicacion', objeto.nombre);", sql)
        self.assertIn('GRANT UPDATE (metadata, updated_at) ON TABLE public.pghistory_context TO aplicacion;', sql)
        self.assertIn("EXECUTE format('GRANT SELECT ON SEQUENCE %s TO aplicacion', objeto.nombre);", sql)
        self.assertIn("IF OLD.created_at < now() - interval '1 hour' THEN", sql)
        self.assertIn('CREATE OR REPLACE TRIGGER historial_contexto_reciente BEFORE UPDATE ON public.pghistory_context',
                      sql)
        # la función, solo sin --para-migrar (en una base vacía la trae la copia que se carga)
        self.assertIn("SELECT :'modo' <> 'migrar' AS cierra \\gset\n\\if :cierra\nCREATE OR REPLACE FUNCTION "
                      "public.historial_contexto_reciente()", sql)
        # las contraseñas, por la entrada de \password (dos veces): ni en la línea de órdenes, ni en el SQL, ni en
        # pantalla. Tampoco lo que dice psql al pedirlas
        self.assertEqual(self.claves(), [f'{self.CLAVE}\n{self.CLAVE}\n', f'{self.CLAVE_ESCANER}\n{self.CLAVE_ESCANER}\n'])
        for clave in (self.CLAVE, self.CLAVE_ESCANER):
            self.assertNotIn(clave, self.registro.read_text() + sql + r.stdout + r.stderr)
        self.assertNotIn('Enter', r.stdout + r.stderr)
        self.assertNotIn('del-superusuario', self.registro.read_text() + sql)
        # y lo comprueba: los permisos, la base, lo de public que siga a nombre de otro y el historial
        comprueba = (self.entradas / 'comprueba').read_text()
        self.assertTrue(comprueba.startswith('SET search_path = pg_catalog, pg_temp;\n'), comprueba[:80])
        self.assertIn("SELECT format('la cuenta %s es de la cuenta %s', m.member::regrole, m.roleid::regrole) "
                      "FROM pg_auth_members m", comprueba)
        self.assertIn("FROM pg_db_role_setting s", comprueba)
        self.assertIn("SELECT format('esquema %I (de %s)', n.nspname, n.nspowner::regrole) FROM pg_namespace n",
                      comprueba)
        self.assertIn('rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolcanlogin',
                      comprueba)
        self.assertIn("datname = 'inventario' AND datdba <> 'aplicacion'::regrole", comprueba)
        for catalogo in ('pg_class', 'pg_proc', 'pg_type', 'pg_collation', 'pg_statistic_ext'):
            self.assertIn(f"SELECT '{catalogo}'::regclass", comprueba)
        # sobre el historial, nadie más que leer (y PUBLIC ni eso) ni dar permisos; añadir, solo la aplicación y el
        # escáner (lo prueba de verdad nucleo/tests_cuentas_bd.py)
        self.assertIn("AND (p.is_grantable OR p.grantee = 0\n        OR NOT (p.privilege_type = 'SELECT'\n"
                      "                OR (p.privilege_type = 'INSERT' AND p.grantee IN ('aplicacion'::regrole, "
                      "'escaner'::regrole))))", comprueba)
        self.assertIn("'los contextos del historial de hace más de una hora se pueden cambiar'", comprueba)
        self.assertIn('Hecho: la base y todo lo suyo son de aplicacion, que no es superusuario, y el historial, de '
                      'historial', r.stdout)

    def test_para_migrar(self):
        """--para-migrar: lo mismo, con todo de la aplicación (también el historial); lo dice al acabar. Otra opción, no
        toca nada."""
        r = self.lanza('--para-migrar')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.llamadas(), ['compose exec -T db pg_isready -q -U inventario -d inventario',
                                           f'{self.PSQL} --single-transaction -v modo=migrar',
                                           f'{self.PSQL} -c \\password aplicacion',
                                           f'{self.PSQL} -c \\password escaner', f'{self.PSQL} -At -v modo=migrar'])
        self.assertIn('Hecho: la base y todo lo suyo son de aplicacion, para migrar. Después, bash cuenta_bd.sh sin '
                      '--para-migrar.', r.stdout)
        for opcion in ('--para-migra', 'para-migrar', '-h'):
            with self.subTest(opcion):
                r = self.lanza(opcion)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(f'«{opcion}» no es una opción de cuenta_bd.sh. No se ha cambiado nada.', r.stdout)
                self.assertEqual(self.llamadas(), [])

    def test_la_contrasena_como_la_lee_docker_compose(self):
        """La última línea del .env, sin espacios ni comillas a los lados; la del entorno, antes que la del .env."""
        otra = '7' * 64
        for variable, clave, i in (('INVENTARIO_BD_CLAVE_APLICACION', self.CLAVE, 0),
                                   ('INVENTARIO_BD_CLAVE_ESCANER', self.CLAVE_ESCANER, 1)):
            resto = ''.join(linea for linea in self.env.read_text().splitlines(keepends=True)
                            if not linea.startswith(variable))
            for env in (f'{variable}="{clave}"\n', f"export {variable} = '{clave}'  \r\n",
                        f'{variable}={otra}\n{variable}={clave}\n'):
                with self.subTest(env):
                    (self.aqui / '.env').write_text(resto + env)
                    r = self.lanza()
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertEqual(self.claves()[i], f'{clave}\n{clave}\n')
            (self.aqui / '.env').write_text(resto + f'{variable}={clave}\n')
            r = self.lanza(**{variable: otra})
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(self.claves()[i], f'{otra}\n{otra}\n')

    def test_sin_contrasena_o_con_una_que_no_vale_no_toca_nada(self):
        buenas = self.env.read_text()
        for variable in self.VARIABLES:
            resto = ''.join(linea for linea in buenas.splitlines(keepends=True) if not linea.startswith(variable))
            for env in ('', f'{variable}=\n', f'{variable}=""\n', f'{variable}=' + 'a' * 31 + '\n',
                        f'{variable}=' + 'a' * 40 + '$\n', f'{variable}={self.CLAVE}\n{variable}=\n'):
                with self.subTest(variable=variable, env=env):
                    self.env.write_text(resto + env)
                    r = self.lanza()
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(f'{variable}, en {self.aqui}/.env, falta o no vale: hacen falta al menos 32 letras '
                                  'o cifras', r.stdout)
                    self.assertIn('No se ha cambiado nada.', r.stdout)
                    self.assertEqual(self.llamadas(), [])
        # la del escáner no puede ser la de la aplicación: entraría como ella
        self.env.write_text(f'INVENTARIO_BD_CLAVE_APLICACION={self.CLAVE}\nINVENTARIO_BD_CLAVE_ESCANER="{self.CLAVE}"\n')
        r = self.lanza()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('es la misma que INVENTARIO_BD_CLAVE_APLICACION', r.stdout)
        self.assertEqual(self.llamadas(), [])
        self.env.unlink()
        r = self.lanza()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f'Falta {self.aqui}/.env', r.stdout)

    def test_con_la_base_parada_no_toca_nada(self):
        r = self.lanza(LISTA='2')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('La base no está en marcha (docker compose up -d --wait db). No se ha cambiado nada.', r.stdout)
        self.assertEqual(len(self.llamadas()), 1)

    def test_si_algo_falla_lo_dice_y_sale_con_error(self):
        """Sin una contraseña puesta: el error de psql, sin lo que dice al pedirla, y no sigue. Con algo que no ha
        quedado como debe (la comprobación): lo que es, y sale con 1."""
        for cuenta in ('aplicacion', 'escaner'):
            with self.subTest(cuenta):
                r = self.lanza(FALLA_CLAVE=cuenta)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('psql: error: la base no contesta', r.stdout)
                self.assertIn(f'No se ha podido poner la contraseña de la cuenta {cuenta}.', r.stdout)
                self.assertNotIn('Enter', r.stdout + r.stderr)
                self.assertEqual(self.llamadas()[-1], f'{self.PSQL} -c \\password {cuenta}')
        r = self.lanza(QUEDA='aplicacion puede UPDATE en maquinas_maquinaevent')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('aplicacion puede UPDATE en maquinas_maquinaevent', r.stdout)
        self.assertIn('Las cuentas de la aplicación no han quedado como deben', r.stdout)
        self.assertNotIn('Hecho', r.stdout)

    def test_la_lanzan_antes_y_despues_de_migrar(self):
        """actualizar.sh y arrancar.sh, con la base en marcha: --para-migrar antes de migrar (las migraciones ya van
        con la cuenta de la aplicación, que puede cambiar también las tablas del historial) y sin la opción después
        (el historial, de historial). Al restaurar una copia (copia_bd.sh, docs/guia/copias.md y cargar_copia.sh), en
        la base vacía: --para-migrar antes de cargarla (la carga la cuenta, --role, no el superusuario: lo que se
        ejecuta al cargarla no va como superusuario) y sin la opción después de migrar."""
        migrar = 'docker compose run --rm --no-deps web python manage.py migrate --noinput'
        antes, despues = 'bash cuenta_bd.sh --para-migrar\n', 'bash cuenta_bd.sh\n'
        for script in (SERVIDOR / 'actualizar.sh', DOCKER / 'local' / 'arrancar.sh'):
            with self.subTest(script.name):
                texto = script.read_text(encoding='utf-8')
                self.assertLess(texto.index('\ndocker compose up -d --wait db\n'), texto.index(f'\n{antes}'))
                self.assertLess(texto.index(f'\n{antes}'), texto.index(f'\n{migrar}\n'))
                self.assertLess(texto.index('\ndocker compose run --rm --no-deps web python manage.py prepara_grupos\n'),
                                texto.index(f'\n{despues}'))
                self.assertEqual((texto.count(f'\n{antes}'), texto.count(f'\n{despues}')), (1, 1))
        self.assertIn('cuenta_bd.sh; do', (DOCKER / 'local' / 'arrancar.sh').read_text(encoding='utf-8'))
        cargar = (DOCKER / 'local' / 'cargar_copia.sh').read_text(encoding='utf-8')
        # en un inventario del PC de antes de las cuentas, lo dice antes de borrar nada
        self.assertLess(cargar.index('lanza antes arrancar.sh. No se ha borrado nada.'), cargar.index('dropdb'))
        self.assertLess(cargar.index('createdb -U inventario --template=template0 inventario'),
                        cargar.index(f'\n{antes}'))
        self.assertLess(cargar.index(f'\n{antes}'),
                        cargar.index('pg_restore -U inventario --role=aplicacion -d inventario --no-owner'))
        self.assertLess(cargar.index('pg_restore'), cargar.index(f'\n{migrar}\n'))
        self.assertLess(cargar.index(f'\n{migrar}\n'), cargar.index(f'\n{despues}'))
        self.assertEqual((cargar.count(f'\n{antes}'), cargar.count(f'\n{despues}')), (1, 1))
        self.assertNotIn('psql -U inventario', cargar)
        for nombre, texto in (('copia_bd.sh', (SERVIDOR / 'copia_bd.sh').read_text(encoding='utf-8')),
                              ('copias.md', (RAIZ / 'docs' / 'guia' / 'copias.md').read_text(encoding='utf-8'))):
            with self.subTest(nombre):
                para_migrar = texto.index('bash cuenta_bd.sh --para-migrar')
                self.assertLess(texto.index('createdb -U inventario --template=template0 inventario'), para_migrar)
                self.assertLess(para_migrar,
                                texto.index('pg_restore -U inventario --role=aplicacion --no-owner -d inventario'))
                self.assertLess(texto.index('pg_restore'), texto.index(migrar))
                cerrar = [m.start() for m in re.finditer(r'bash cuenta_bd\.sh(?! --para-migrar)', texto)]
                self.assertEqual(len(cerrar), 1, nombre)
                self.assertLess(texto.index('manage.py prepara_grupos'), cerrar[0])
                self.assertEqual(texto.count('bash cuenta_bd.sh --para-migrar'), 1)


# docker de mentira para comprueba_imagen.sh (y para el paso del pipeline que saca las huellas): lo que sabe, en el JSON
# de $IMAGENES, y apunta cada llamada en $REGISTRO
DOCKER_DE_IMAGENES = r'''#!{python}
import io, json, os, sys, tarfile
args = sys.argv[1:]
with open(os.environ['REGISTRO'], 'a', encoding='utf-8') as f:
    f.write(' '.join(args) + '\n')
datos = json.load(open(os.environ['IMAGENES'], encoding='utf-8'))
imagenes = datos.get('imagenes', {})


def imagen(ref):
    if ref not in imagenes:
        print(f'Error: No such image: {ref}', file=sys.stderr)
        sys.exit(1)
    return imagenes[ref]


def lee_env():
    """El .env como lo lee docker compose: export, espacios, comillas, comentarios; la del entorno antes."""
    valores = {}
    for linea in open('.env', encoding='utf-8'):
        linea = linea.rstrip('\n').rstrip('\r')
        if '=' not in linea or linea.lstrip().startswith('#'):
            continue
        nombre, valor = (x.strip() for x in linea.split('=', 1))
        nombre = nombre[7:].strip() if nombre.startswith('export ') else nombre
        if valor and valor[0] in '"\'':
            valor = valor[1:valor.index(valor[0], 1)]
        else:
            valor = valor.split(' #')[0].strip()
        valores[nombre] = os.environ.get(nombre, valor)
    return valores


if args[:2] == ['info', '--format']:
    print(datos.get('almacen', '[[Backing Filesystem extfs] [Supports d_type true]]'))
elif args[:3] == ['compose', 'config', '--environment']:
    if datos.get('sin_environment'):
        sys.exit(1)
    # como docker compose: las del .env, sin comillas ni comentarios, y antes las del entorno
    for nombre, valor in lee_env().items():
        print(f'{nombre}={valor}')
elif args[:4] == ['compose', 'config', '--format', 'json']:
    # lo que arranca: lo de compose.yaml con el .env, y lo que cambie (o añada) un compose.override.yaml
    if datos.get('compose_falla'):
        print('error while interpolating services.db: falta INVENTARIO_BD_CLAVE en .env', file=sys.stderr)
        sys.exit(1)
    env = lee_env()
    servicios = {'db': env.get('INVENTARIO_BD_IMAGEN') or 'postgres:19', 'web': env.get('INVENTARIO_IMAGEN'),
                 'proxy': env.get('INVENTARIO_PROXY_IMAGEN'), **datos.get('servicios', {})}
    print(json.dumps({'name': 'inventario', 'networks': {'default': {'name': 'inventario_default'}},
                      'services': {nombre: {'command': None, 'depends_on': {'db': {'condition': 'service_healthy'}},
                                            'environment': {'TZ': 'Europe/Madrid'}, 'image': imagen_,
                                            'networks': {'default': None}}
                                   for nombre, imagen_ in sorted(servicios.items()) if imagen_},
                      'volumes': {'postgres': {'name': 'inventario_postgres'}},
                      'x-app': {'image': env.get('INVENTARIO_IMAGEN')}}, indent=2))
elif args[:3] == ['compose', 'config', '--quiet']:
    if datos.get('compose_falla'):
        print('error while interpolating services.db: falta INVENTARIO_BD_CLAVE en .env', file=sys.stderr)
        sys.exit(1)
elif args[:3] == ['buildx', 'imagetools', 'create']:
    # latest, a la huella dada (o a otra, si el registro hiciera otra cosa)
    etiqueta, origen = args[args.index('-t') + 1], args[-1]
    datos['etiquetas'][etiqueta] = datos.get('create_da') or origen.split('@')[1]
    json.dump(datos, open(os.environ['IMAGENES'], 'w', encoding='utf-8'))
elif args[:4] == ['compose', 'ps', '-q', '--status']:
    print('\n'.join(c['id'] for c in datos.get('contenedores', [])))
elif args[:2] == ['inspect', '--format']:
    for c in datos.get('contenedores', []):
        if c['id'] in args[3:]:
            print(f"/{c['nombre']}|{c['servicio']}|{c['imagen']}")
elif args[:3] == ['image', 'inspect', '--format']:
    formato, i = args[3], imagen(args[4])
    if formato == '{{.Id}}':
        print(i['id'])
    elif 'RepoDigests' in formato:
        print(''.join(f'{d}\n' for d in i.get('digests', [])))
    elif 'image.version' in formato:
        print(i.get('version', ''))
    elif 'image.revision' in formato:
        print(i.get('revision', ''))
elif args[:1] == ['save']:
    manifiesto = json.dumps([{'Config': f'blobs/sha256/{c}', 'RepoTags': None, 'Layers': []}
                             for c in imagen(args[1])['configs']]).encode()
    salida = io.BytesIO()
    with tarfile.open(fileobj=salida, mode='w') as tar:
        for nombre, contenido in (('oci-layout', b'{}'), ('manifest.json', manifiesto)):
            info = tarfile.TarInfo(nombre)
            info.size = len(contenido)
            tar.addfile(info, io.BytesIO(contenido))
    sys.stdout.buffer.write(salida.getvalue())
elif args[:3] == ['buildx', 'imagetools', 'inspect']:
    ref = [a for a in args[3:] if a != '--raw' and not a.startswith('{{') and a != '--format'][0]
    if '--raw' in args:
        print(json.dumps(datos['manifiestos'][ref]))
    else:
        print(json.dumps({'mediaType': 'application/vnd.oci.image.index.v1+json', 'digest': datos['etiquetas'][ref]}))
'''


def huella(letra):
    return 'sha256:' + letra * 64


@unittest.skipUnless(shutil.which('bash') and shutil.which('tar'), 'sin bash o sin tar')
class CompruebaImagen(SimpleTestCase):
    """comprueba_imagen.sh con un docker de mentira: lo que sabe Docker de cada imagen, del almacén clásico (su id es
    el de su configuración) o del de containerd (el de su manifiesto: el de la configuración sale de docker save)."""
    APP, PROXY, BD = 'ghcr.io/ejemplo/inventario:v1', 'ghcr.io/ejemplo/inventario/proxy:v1', 'postgres:19'
    # id (configuración) y huella del registro (manifiesto) de cada una
    ID_APP, HUELLA_APP, ID_PROXY, HUELLA_PROXY = huella('1'), huella('2'), huella('3'), huella('4')
    ID_BD, HUELLA_BD = huella('b'), huella('c')
    CONTAINERD = '[[driver-type io.containerd.snapshotter.v1]]'

    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.carpeta, ignore_errors=True)
        self.aqui = self.carpeta / 'inventario-prueba'
        self.aqui.mkdir()
        shutil.copy(SERVIDOR / 'comprueba_imagen.sh', self.aqui)
        (self.carpeta / 'bin').mkdir()
        docker = self.carpeta / 'bin' / 'docker'
        docker.write_text(DOCKER_DE_IMAGENES.replace('{python}', sys.executable))
        docker.chmod(0o755)
        self.env, self.registro, self.datos = self.aqui / '.env', self.carpeta / 'registro', self.carpeta / 'imagenes'
        self.entorno = {**{k: v for k, v in os.environ.items() if not k.startswith('INVENTARIO_')},
                        'PATH': f'{self.carpeta / "bin"}:{os.environ["PATH"]}', 'REGISTRO': str(self.registro),
                        'IMAGENES': str(self.datos)}
        self.imagenes()
        self.escribe_env()

    def imagenes(self, almacen='clasico', app=None, proxy=None, otras=None, **datos):
        """Las que hay en este Docker: la aplicación y el proxy de la versión (o las que se digan) y otras."""
        def una(repo, id_, huella_registro, version='v1'):
            return {'id': id_ if almacen == 'clasico' else huella_registro, 'configs': [id_[7:]],
                    'digests': [f'{repo}@{huella_registro}'], 'version': version}
        imagenes = {self.APP: app or una('ghcr.io/ejemplo/inventario', self.ID_APP, self.HUELLA_APP),
                    self.PROXY: proxy or una('ghcr.io/ejemplo/inventario/proxy', self.ID_PROXY, self.HUELLA_PROXY),
                    self.BD: una('postgres', self.ID_BD, self.HUELLA_BD, '')}
        # también por su huella del registro y por el id que les da Docker
        for i in list(imagenes.values()):
            imagenes[i['id']] = i
            for digest in i['digests']:
                imagenes[digest] = i
        imagenes.update(otras or {})
        self.datos.write_text(json.dumps({'almacen': self.CONTAINERD if almacen == 'containerd' else
                                          '[[Backing Filesystem extfs]]', 'imagenes': imagenes, **datos}))

    def escribe_env(self, *lineas, app=None, id_app=None, proxy=None, id_proxy=None, id_bd=None):
        self.env.write_text('\n'.join([
            '# las del pipeline (imagenes.sha256)', f'INVENTARIO_IMAGEN={app or self.APP}',
            f'INVENTARIO_IMAGEN_ID={self.ID_APP if id_app is None else id_app}',
            f'INVENTARIO_PROXY_IMAGEN={proxy or self.PROXY}',
            f'INVENTARIO_PROXY_IMAGEN_ID={self.ID_PROXY if id_proxy is None else id_proxy}',
            f'INVENTARIO_BD_IMAGEN={self.BD}', f'INVENTARIO_BD_IMAGEN_ID={self.ID_BD if id_bd is None else id_bd}',
            'INVENTARIO_SECRET_KEY=no-se-lee', *lineas]) + '\n')

    def lanza(self, *argumentos, **entorno):
        self.registro.unlink(missing_ok=True)
        return subprocess.run(['bash', str(self.aqui / 'comprueba_imagen.sh'), *argumentos], capture_output=True,
                              text=True, env={**self.entorno, **entorno}, cwd=self.carpeta)

    def llamadas(self):
        return self.registro.read_text().splitlines() if self.registro.exists() else []

    def test_las_del_env_con_su_id_en_los_dos_almacenes(self):
        for almacen in ('clasico', 'containerd'):
            with self.subTest(almacen):
                self.imagenes(almacen)
                r = self.lanza()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 3)
                for linea in (f'== La aplicación (web descubrimiento tareas lecturas): {self.APP}',
                              f'id de la imagen:     {self.ID_APP}',
                              f'huella del registro: {self.HUELLA_APP}', 'versión:             v1',
                              f'id esperado:         {self.ID_PROXY} (.env)', f'== La base (db): {self.BD}',
                              f'id esperado:         {self.ID_BD} (.env)', 'Bien: cada imagen es la de su huella.'):
                    self.assertIn(linea, r.stdout)
                self.assertNotIn('en el .env:', r.stdout)
                # con el de containerd, el id de la configuración sale de docker save (con el clásico no hace falta)
                guardadas = [c for c in self.llamadas() if c.startswith('save ')]
                self.assertEqual(guardadas, [f'save {self.APP}', f'save {self.PROXY}', f'save {self.BD}']
                                 if almacen == 'containerd' else [])
                # las imágenes, las que dice docker compose
                self.assertIn('compose config --format json', self.llamadas())

    def test_otra_imagen_con_el_mismo_nombre(self):
        """Otra etiqueta con el mismo nombre (descargada o cargada con docker load): su id es otro."""
        otra = {'id': huella('9'), 'configs': ['9' * 64], 'digests': [], 'version': 'v1'}
        for almacen in ('clasico', 'containerd'):
            with self.subTest(almacen):
                self.imagenes(almacen, app=otra if almacen == 'clasico' else {**otra, 'id': huella('8')})
                r = self.lanza()
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn('MAL: su id no es el que se espera: no es la imagen que publicó el pipeline', r.stdout)
                if almacen == 'clasico':
                    self.assertIn('huella del registro: ninguna (Docker no la sabe', r.stdout)
                self.assertIn('ERROR: 1 de las imágenes no es la de su huella', r.stdout)
                self.assertEqual(self.lanza('--para-arrancar').returncode, 1)
                self.assertEqual(self.lanza('--ya-esta', 'web').returncode, 1)
                self.assertEqual(self.lanza('--ya-esta', 'proxy').returncode, 0)

    def test_una_huella_mal_escrita(self):
        for mal in (self.ID_APP[:20], self.ID_APP[7:], self.ID_APP + '0', 'sha256:' + 'g' * 64, 'md5:' + '1' * 32):
            with self.subTest(mal):
                self.escribe_env(id_app=mal)
                r = self.lanza()
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(f'MAL: «{mal.lower()}» (.env) no es una huella: tiene que ser sha256: y 64 cifras',
                              r.stdout)
                self.assertEqual(self.lanza('--ya-esta', 'web').returncode, 1)
                self.assertEqual(self.lanza('--para-arrancar').returncode, 1)
        # en mayúsculas vale: es la misma
        self.imagenes(app={'id': huella('a'), 'configs': ['a' * 64], 'digests': []})
        self.escribe_env(id_app='sha256:' + 'A' * 64)
        self.assertEqual(self.lanza().returncode, 0)

    def test_sin_huella_avisa(self):
        self.escribe_env(id_app='', id_proxy='')
        r = self.lanza()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn('AVISO: no hay con qué compararla (ni INVENTARIO_IMAGEN=…@sha256:… ni INVENTARIO_IMAGEN_ID',
                      r.stdout)
        self.assertIn('AVISO: 2 de las imágenes sin huella', r.stdout)
        self.assertEqual(self.lanza('--para-arrancar').returncode, 3)
        self.assertEqual(self.lanza('--ya-esta', 'web').returncode, 1)     # sin huella, se descarga como siempre

    def test_huella_obligatoria(self):
        """INVENTARIO_HUELLA_OBLIGATORIA: con sí (como se escriba), sin huella no se arranca; con no (o nada), avisa y
        sigue; con otra cosa, no se adivina: falla."""
        for valor, sale in (('si', 1), ('sí', 1), ('SI', 1), ('Sí', 1), ('SÍ', 1), ('"si"', 1), ('si # obligatoria', 1),
                            ('s', 1), ('yes', 1), ('true', 1), ('1', 1), ('no', 3), ('NO', 3), ('false', 3), ('0', 3),
                            ('', 3), ('quizá', 1), ('si,no', 1), ('verdadero', 1)):
            for idioma in ('C.UTF-8', 'C'):
                with self.subTest(valor=valor, idioma=idioma):
                    self.escribe_env(f'INVENTARIO_HUELLA_OBLIGATORIA={valor}', id_app='')
                    r = self.lanza('--para-arrancar', LC_ALL=idioma)
                    self.assertEqual(r.returncode, sale, r.stdout)
                    if sale == 1 and valor in ('quizá', 'si,no', 'verdadero'):
                        self.assertIn(f'ERROR: INVENTARIO_HUELLA_OBLIGATORIA=«{valor}» en el .env: tiene que ser si o no',
                                      r.stdout)
                        self.assertEqual(self.lanza().returncode, 1)
                    elif sale == 1:
                        self.assertIn('ERROR: con INVENTARIO_HUELLA_OBLIGATORIA=si, cada imagen tiene que tener su '
                                      'huella', r.stdout)
                        self.assertEqual(self.lanza().returncode, 3)      # solo enseñarlas: avisa
        # con todas sus huellas, da igual
        self.escribe_env('INVENTARIO_HUELLA_OBLIGATORIA=si')
        self.assertEqual(self.lanza('--para-arrancar').returncode, 0)

    def test_por_su_huella_del_registro(self):
        """INVENTARIO_IMAGEN=…@sha256:… (con o sin su id); cargada con docker load, Docker no se la sabe."""
        por_huella = f'ghcr.io/ejemplo/inventario@{self.HUELLA_APP}'
        for almacen in ('clasico', 'containerd'):
            with self.subTest(almacen):
                self.imagenes(almacen)
                for id_app in ('', self.ID_APP):
                    self.escribe_env(app=por_huella, id_app=id_app)
                    r = self.lanza()
                    self.assertEqual(r.returncode, 0, r.stdout)
                    self.assertIn(f'huella esperada:     {self.HUELLA_APP} (.env)', r.stdout)
                    self.assertEqual(self.lanza('--ya-esta', 'web').returncode, 0)
                # y su id es otro: la huella y el id no son de la misma imagen
                self.escribe_env(app=por_huella, id_app=self.ID_PROXY)
                self.assertEqual(self.lanza().returncode, 1)
        cargada = {'id': self.ID_APP, 'configs': [self.ID_APP[7:]], 'digests': []}
        self.imagenes(otras={f'ghcr.io/ejemplo/inventario@{huella("7")}': cargada})
        self.escribe_env(app=f'ghcr.io/ejemplo/inventario@{huella("7")}', id_app='')
        r = self.lanza()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('Docker no se la sabe: si se cargó con docker load, compara su id', r.stdout)

    def test_con_imagenes_sha256(self):
        """El artefacto del pipeline: las imágenes que dice, con sus huellas, haya .env o no. En el puesto de
        administración no lo hay; en el servidor, después de docker load, el .env aún dice las imágenes que había
        (docs/guia/huella-de-las-imagenes.md): lo dice, pero no cuenta."""
        fichero = self.carpeta / 'imagenes.sha256'
        lineas = ['# Imágenes del inventario publicadas por el pipeline: versión v1', f'INVENTARIO_IMAGEN={self.APP}',
                  f'INVENTARIO_IMAGEN_ID={self.ID_APP}',
                  f'#   huella del registro: ghcr.io/ejemplo/inventario@{self.HUELLA_APP}',
                  f'INVENTARIO_PROXY_IMAGEN={self.PROXY}', f'INVENTARIO_PROXY_IMAGEN_ID={self.ID_PROXY}',
                  f'INVENTARIO_BD_IMAGEN={self.BD}', f'INVENTARIO_BD_IMAGEN_ID={self.ID_BD}']
        fichero.write_text('\n'.join(lineas) + '\n')
        self.env.unlink()
        r = self.lanza(str(fichero))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 3)
        self.assertIn(f'id esperado:         {self.ID_APP} (imagenes.sha256)', r.stdout)
        self.assertNotIn('compose', ' '.join(self.llamadas()))
        # en el servidor, con el .env de la v0 (sin id, o con el suyo) y la v1 ya cargada: BIEN
        antes = {'id': huella('5'), 'configs': ['5' * 64], 'digests': [], 'version': 'v0'}
        self.imagenes(otras={'ghcr.io/ejemplo/inventario:latest': antes})
        for id_app in ('', huella('5')):
            with self.subTest(id_app=id_app):
                self.escribe_env(app='ghcr.io/ejemplo/inventario:latest', id_app=id_app)
                r = self.lanza(str(fichero))
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 3)
                self.assertIn(f'== La aplicación (web descubrimiento tareas lecturas): {self.APP}\n   en el .env, otra: '
                              f'ghcr.io/ejemplo/inventario:latest{" con el id " + id_app if id_app else ""} (para '
                              'arrancar estas, sus líneas INVENTARIO_* en el .env)', r.stdout)
                self.assertEqual(r.stdout.count('en el .env, otra'), 1)        # las otras dos ya están
                self.assertNotIn('compose config --format json', self.llamadas())
                # y, con las del .env, la de antes no es la de su id (o no lo tiene)
                self.assertEqual(self.lanza().returncode, 0 if id_app else 3)
        # una de las del fichero no es la suya: MAL, aunque el .env no lo diga
        self.imagenes(proxy={'id': huella('9'), 'configs': ['9' * 64], 'digests': []})
        r = self.lanza(str(fichero))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('MAL: su id no es el que se espera: no es la imagen que publicó el pipeline', r.stdout)
        # uno al que le falta una (recortado o mal copiado): MAL, aunque las demás estén BIEN
        self.imagenes()
        for nombre, sin in (('la base', lineas[:-2]), ('el proxy', lineas[:4] + lineas[6:])):
            with self.subTest(sin=nombre):
                fichero.write_text('\n'.join(sin) + '\n')
                r = self.lanza(str(fichero))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 2)
                grupo = 'BD_IMAGEN' if nombre == 'la base' else 'PROXY_IMAGEN'
                self.assertIn(f'   MAL: imagenes.sha256 no trae INVENTARIO_{grupo}: no es el que escribe el pipeline',
                              r.stdout)
                self.assertNotIn('Bien: cada imagen es la de su huella', r.stdout)
        self.assertEqual(self.lanza(str(self.carpeta / 'no-esta')).returncode, 2)

    def test_imagen_y_huella(self):
        for huella_dada, sale in ((self.ID_APP, 0), (self.HUELLA_APP, 0), (self.ID_PROXY, 1), ('sha256:1', 1)):
            with self.subTest(huella_dada):
                r = self.lanza(self.APP, huella_dada)
                self.assertEqual(r.returncode, sale, r.stdout)
        r = self.lanza(self.APP, self.ID_APP, self.PROXY, self.HUELLA_PROXY)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(r.stdout.count('BIEN'), 2)
        self.assertEqual(self.lanza(self.APP, self.ID_APP, self.PROXY).returncode, 2)
        self.assertEqual(self.lanza('ghcr.io/ejemplo/no-esta:v1', self.ID_APP).returncode, 1)

    def test_ya_esta_e_imagen_no_dicen_nada(self):
        for argumentos, sale, dice in ((('--ya-esta', 'web'), 0, ''), (('--ya-esta', 'proxy'), 0, ''),
                                       (('--ya-esta', 'db'), 0, ''), (('--imagen', 'web'), 0, f'{self.APP}\n'),
                                       (('--imagen', 'proxy'), 0, f'{self.PROXY}\n'),
                                       (('--imagen', 'db'), 0, f'{self.BD}\n'),
                                       (('--ya-esta', 'descubrimiento'), 2, ''), (('--ya-esta',), 2, '')):
            with self.subTest(argumentos):
                r = self.lanza(*argumentos)
                self.assertEqual((r.returncode, r.stdout), (sale, dice), r.stderr)
        # la que arranca docker compose: la del entorno antes que la del .env
        r = self.lanza('--imagen', 'web', INVENTARIO_IMAGEN='ghcr.io/ejemplo/inventario:v2')
        self.assertEqual(r.stdout, 'ghcr.io/ejemplo/inventario:v2\n')
        # sin la imagen, hay que descargarla; y la base, sin su id, se descarga como siempre
        self.escribe_env(app='ghcr.io/ejemplo/inventario:v2', id_bd='')
        self.assertEqual(self.lanza('--ya-esta', 'web').returncode, 1)
        self.assertEqual(self.lanza('--ya-esta', 'db').returncode, 1)

    def test_los_contenedores_en_marcha(self):
        """Los de esta instalación: los que usan la imagen del .env y los que usan otra, que también se comparan."""
        antes = {'id': huella('5'), 'configs': ['5' * 64], 'digests': [], 'version': 'v0'}
        self.imagenes(otras={huella('5'): antes}, contenedores=[
            {'id': 'c1', 'nombre': 'inventario-web-1', 'servicio': 'web', 'imagen': self.ID_APP},
            {'id': 'c2', 'nombre': 'inventario-descubrimiento-1', 'servicio': 'descubrimiento', 'imagen': huella('5')},
            {'id': 'c3', 'nombre': 'inventario-proxy-1', 'servicio': 'proxy', 'imagen': self.ID_PROXY},
            {'id': 'c4', 'nombre': 'inventario-db-1', 'servicio': 'db', 'imagen': self.ID_BD}])
        r = self.lanza()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('en marcha:           inventario-web-1 (con esta imagen)', r.stdout)
        self.assertIn('en marcha:           inventario-proxy-1 (con esta imagen)', r.stdout)
        self.assertIn('en marcha:           inventario-db-1 (con esta imagen)', r.stdout)
        self.assertIn(f'== En marcha con otra imagen (inventario-descubrimiento-1): {huella("5")}', r.stdout)
        self.assertEqual(r.stdout.count('MAL: su id no es el que se espera'), 1)
        # antes de arrancar no cuentan (son los de las imágenes que había)
        self.assertEqual(self.lanza('--para-arrancar').returncode, 0)

    def test_sin_docker_compose_config_environment(self):
        """Un docker compose que no lo tiene: el .env, leído aquí como él (comillas, export, comentarios, el
        entorno)."""
        self.imagenes(sin_environment=True)
        self.env.write_text('\n'.join([
            'INVENTARIO_IMAGEN=otra:v0', f'export INVENTARIO_IMAGEN = "{self.APP}"',
            f"INVENTARIO_IMAGEN_ID='{self.ID_APP}'", f'INVENTARIO_PROXY_IMAGEN={self.PROXY}  # la de la versión',
            f'INVENTARIO_PROXY_IMAGEN_ID={huella("0")}\r']) + '\n')
        r = self.lanza()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(r.stdout.count('BIEN'), 1)     # la aplicación (la base, sin id)
        self.assertEqual(self.lanza(INVENTARIO_PROXY_IMAGEN_ID=self.ID_PROXY).returncode, 3)    # la base, sin id
        self.assertEqual(self.lanza(INVENTARIO_PROXY_IMAGEN_ID=self.ID_PROXY, INVENTARIO_BD_IMAGEN_ID=self.ID_BD)
                         .returncode, 0)

    def test_la_que_arranca_docker_compose(self):
        """Un compose.override.yaml (o COMPOSE_FILE) que cambia la imagen de un servicio: se comprueba la que arranca de
        verdad, no la de la variable; y un servicio que no es del inventario no tiene con qué compararse."""
        otra = {'id': huella('9'), 'configs': ['9' * 64], 'digests': []}
        for servicio, titulo in (('web', '== La aplicación (web descubrimiento tareas lecturas): otra:local'),
                                 ('descubrimiento', '== Descubrimiento arranca con otra imagen: otra:local'),
                                 ('redireccion', '== Redireccion arranca con otra imagen: otra:local'),
                                 ('db', '== La base (db): otra:local')):
            with self.subTest(servicio):
                self.imagenes(otras={'otra:local': otra}, servicios={servicio: 'otra:local'})
                r = self.lanza()
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(titulo, r.stdout)
                self.assertIn('MAL: su id no es el que se espera', r.stdout)
                self.assertIn('compose.override.yaml o COMPOSE_FILE', r.stdout)
                self.assertEqual(self.lanza('--para-arrancar').returncode, 1)
                if servicio in ('web', 'db'):
                    self.assertEqual(self.lanza('--imagen', servicio).stdout, 'otra:local\n')
                    self.assertEqual(self.lanza('--ya-esta', servicio).returncode, 1)
                if servicio == 'web':
                    self.assertIn(f'{titulo}\n   en el .env: {self.APP} (docker compose arranca la de arriba',
                                  r.stdout)
        # si la que pone es la misma imagen (su id es el del .env), vale
        self.imagenes(otras={'otra:local': {**otra, 'id': self.ID_APP}}, servicios={'web': 'otra:local'})
        self.assertEqual(self.lanza('--para-arrancar').returncode, 0)
        # otro servicio: avisa (y con la huella obligatoria, no se arranca)
        self.imagenes(otras={'vigia:1': otra}, servicios={'vigia': 'vigia:1'})
        r = self.lanza()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn('== Otro servicio (vigia): vigia:1', r.stdout)
        self.assertIn('AVISO: no es un servicio del inventario', r.stdout)
        self.escribe_env('INVENTARIO_HUELLA_OBLIGATORIA=si')
        self.assertEqual(self.lanza('--para-arrancar').returncode, 1)
        # y si docker compose no entiende la configuración, no se sabe qué arrancaría
        self.imagenes(compose_falla=True)
        r = self.lanza('--para-arrancar')
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn('docker compose no entiende la configuración', r.stderr)
        self.assertIn('falta INVENTARIO_BD_CLAVE', r.stderr)

    def test_varias_plataformas(self):
        self.imagenes('containerd', app={'id': self.HUELLA_APP, 'configs': [self.ID_APP[7:], '9' * 64], 'digests': []})
        r = self.lanza()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('MAL: trae 2 plataformas: no se sabe cuál comprobar', r.stdout)

    def test_sin_env_ni_fichero(self):
        self.env.unlink()
        r = self.lanza()
        self.assertEqual(r.returncode, 2)
        self.assertIn('Falta', r.stderr)
        self.assertEqual(self.llamadas(), [])


def claves_de_prueba(carpeta, *nombres, contrasena=''):
    """Claves de usar y tirar (ed25519), como las que crea quien administra el repositorio
    (docs/guia/huella-de-las-imagenes.md): la privada en carpeta/<nombre> y la pública en carpeta/<nombre>.pub."""
    carpeta.mkdir(parents=True, exist_ok=True)
    for nombre in nombres:
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', contrasena, '-C', f'prueba-{nombre}', '-f',
                        str(carpeta / nombre)], check=True, stdin=subprocess.DEVNULL, capture_output=True)
    return [carpeta / nombre for nombre in nombres]


def firma(fichero, clave, uso='inventario-imagenes'):
    """La firma de fichero (fichero.sig), como la hace el pipeline: con otra clave u otro uso, una que no vale."""
    Path(f'{fichero}.sig').unlink(missing_ok=True)
    subprocess.run(['ssh-keygen', '-q', '-Y', 'sign', '-f', str(clave), '-n', uso, str(fichero)], check=True,
                   stdin=subprocess.DEVNULL, capture_output=True)


def huella_de_la_clave(publica):
    """La huella de una clave pública (SHA256:…), la que dicen ssh-keygen -l, comprueba_imagen.sh y el pipeline."""
    return subprocess.run(['ssh-keygen', '-l', '-f', str(publica)], check=True, capture_output=True,
                          text=True).stdout.split()[1]


@unittest.skipUnless(shutil.which('bash') and shutil.which('tar') and shutil.which('ssh-keygen'),
                     'sin bash, tar o ssh-keygen')
class FirmaDeLasHuellas(SimpleTestCase):
    """comprueba_imagen.sh con la clave de la firma (firma-imagenes.pub, en la carpeta de la instalación): las huellas
    solo valen con su firma buena, la del pipeline (imagenes.sha256.sig). Con el docker de mentira y las imágenes de
    CompruebaImagen, y claves de usar y tirar."""
    APP, PROXY, BD = CompruebaImagen.APP, CompruebaImagen.PROXY, CompruebaImagen.BD
    ID_APP, HUELLA_APP = CompruebaImagen.ID_APP, CompruebaImagen.HUELLA_APP
    ID_PROXY, HUELLA_PROXY = CompruebaImagen.ID_PROXY, CompruebaImagen.HUELLA_PROXY
    ID_BD, HUELLA_BD, CONTAINERD = CompruebaImagen.ID_BD, CompruebaImagen.HUELLA_BD, CompruebaImagen.CONTAINERD
    imagenes, escribe_env = CompruebaImagen.imagenes, CompruebaImagen.escribe_env
    lanza, llamadas = CompruebaImagen.lanza, CompruebaImagen.llamadas

    def setUp(self):
        CompruebaImagen.setUp(self)
        self.privada, self.otra = claves_de_prueba(self.carpeta / 'claves', 'pipeline', 'otra')
        self.clave = self.aqui / 'firma-imagenes.pub'
        # el imagenes.sha256 de la versión, el que escribe el pipeline (Pipeline), con las líneas del .env de setUp
        self.fichero = self.carpeta / 'imagenes.sha256'
        self.fichero.write_text('\n'.join([
            '# Imágenes del inventario publicadas por el pipeline: versión v1', f'INVENTARIO_IMAGEN={self.APP}',
            f'INVENTARIO_IMAGEN_ID={self.ID_APP}',
            f'#   huella del registro: ghcr.io/ejemplo/inventario@{self.HUELLA_APP}',
            f'INVENTARIO_PROXY_IMAGEN={self.PROXY}', f'INVENTARIO_PROXY_IMAGEN_ID={self.ID_PROXY}',
            f'#   huella del registro: ghcr.io/ejemplo/inventario/proxy@{self.HUELLA_PROXY}',
            f'INVENTARIO_BD_IMAGEN={self.BD}', f'INVENTARIO_BD_IMAGEN_ID={self.ID_BD}']) + '\n')

    def instala_la_clave(self, *claves):
        """firma-imagenes.pub en la carpeta de la instalación, con la pública de esas claves."""
        self.clave.write_text(''.join(Path(f'{clave}.pub').read_text() for clave in claves))

    def en_la_instalacion(self, clave=None):
        """imagenes.sha256 en la carpeta de la instalación, firmado con esa clave (con la del pipeline, si no se
        dice)."""
        aqui = self.aqui / 'imagenes.sha256'
        shutil.copy(self.fichero, aqui)
        firma(aqui, clave or self.privada)
        return aqui

    def test_imagenes_sha256_con_su_firma(self):
        """Con su firma buena: BIEN de la firma y de las tres, haya .env o no (en el puesto, antes de docker save)."""
        self.instala_la_clave(self.privada)
        firma(self.fichero, self.privada)
        for con_env in (True, False):
            with self.subTest(con_env=con_env):
                if not con_env:
                    self.env.unlink()
                r = self.lanza(str(self.fichero))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(f'== Firma de imagenes.sha256\n   BIEN: la firma es buena (la clave ED25519 '
                              f'{huella_de_la_clave(self.clave)} de firma-imagenes.pub): estas huellas las publicó el '
                              'pipeline\n', r.stdout)
                self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 3)
                self.assertNotIn('AVISO', r.stdout)
                self.assertTrue(r.stdout.endswith('Bien: cada imagen es la de su huella.\n'), r.stdout)

    def test_sin_firma_buena_no_dice_bien_de_ninguna(self):
        """Sin su firma, cambiado después de firmarlo, firmado con otra clave, para otro uso o con la firma de otro
        fichero: MAL, sale con 1 y no mira ninguna imagen (ni llama a docker). Cambiado para que diga el id de otra
        imagen que sí está: sin la firma, diría BIEN."""
        self.instala_la_clave(self.privada)
        self.imagenes(proxy={'id': huella('9'), 'configs': ['9' * 64], 'digests': []})
        original = self.fichero.read_text()
        cambiado = original.replace(self.ID_PROXY, huella('9'))
        otro = self.carpeta / 'otro'
        otro.write_text(cambiado)
        firma(otro, self.privada)
        for caso, texto, firmar, dice in (
                ('sin firma', cambiado, None, 'MAL: falta su firma, '),
                ('cambiado', original, lambda: firma(self.fichero, self.privada) or self.fichero.write_text(cambiado),
                 'MAL: la firma no es buena'),
                ('otra clave', cambiado, lambda: firma(self.fichero, self.otra), 'MAL: la firma no es buena'),
                ('otro uso', cambiado, lambda: firma(self.fichero, self.privada, 'git'), 'MAL: la firma no es buena'),
                ('la de otro fichero', original, lambda: shutil.copy(f'{otro}.sig', f'{self.fichero}.sig'),
                 'MAL: la firma no es buena'),
                ('no es una firma', cambiado, lambda: Path(f'{self.fichero}.sig').write_text('no es una firma\n'),
                 'MAL: la firma no es buena')):
            with self.subTest(caso):
                Path(f'{self.fichero}.sig').unlink(missing_ok=True)
                self.fichero.write_text(texto)
                if firmar:
                    firmar()
                r = self.lanza(str(self.fichero))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(dice, r.stdout)
                self.assertNotIn('BIEN', r.stdout)
                self.assertIn('\nERROR: ', r.stdout)
                self.assertIn('no se compara ninguna imagen (docs/guia/huella-de-las-imagenes.md, «La firma de las '
                              'huellas»)', r.stdout)
                self.assertEqual(self.llamadas(), [])
        # sin la clave, el cambiado diría BIEN: es lo que evita la firma
        self.clave.unlink()
        self.assertEqual(self.lanza(str(self.fichero)).returncode, 0)

    def test_sin_la_clave_avisa_y_sigue_como_siempre(self):
        firma(self.fichero, self.otra)
        aviso = (f'   AVISO: sin la clave de la firma ({self.aqui}/firma-imagenes.pub) no se comprueba quién publicó '
                 'estas huellas\n')
        for argumentos in ((str(self.fichero),), (), ('--para-arrancar',)):
            with self.subTest(argumentos):
                r = self.lanza(*argumentos)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.stdout.count(aviso), 1)
                self.assertEqual(r.stdout.count('AVISO'), 1)
                self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 3)
        # --ya-esta e --imagen no dicen nada, con la clave o sin ella
        for con_clave in (False, True):
            if con_clave:
                self.instala_la_clave(self.privada)
            for argumentos, dice in ((('--ya-esta', 'web'), ''), (('--imagen', 'proxy'), f'{self.PROXY}\n')):
                with self.subTest(argumentos, con_clave=con_clave):
                    r = self.lanza(*argumentos)
                    self.assertEqual((r.returncode, r.stdout), (0, dice), r.stderr)

    def test_sin_ssh_keygen(self):
        """Con la clave hace falta ssh-keygen (openssh-client): sin él, lo dice y sale con 1. Sin la clave, como
        siempre."""
        firma(self.fichero, self.privada)
        self.en_la_instalacion()
        sin = path_sin(self.carpeta / 'sin-ssh-keygen', 'ssh-keygen')
        camino = f'{self.carpeta / "bin"}:{sin}'
        self.instala_la_clave(self.privada)
        for argumentos in ((str(self.fichero),), (), ('--para-arrancar',)):
            with self.subTest(argumentos):
                r = self.lanza(*argumentos, PATH=camino)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('hace falta ssh-keygen: apt-get install openssh-client', r.stdout)
                self.assertNotIn('BIEN', r.stdout)
        self.clave.unlink()
        self.assertEqual(self.lanza(str(self.fichero), PATH=camino).returncode, 0)
        self.assertEqual(self.lanza('--para-arrancar', PATH=camino).returncode, 0)

    def test_para_arrancar_las_del_env_firmadas(self):
        """--para-arrancar (actualizar.sh, paso 4) y sin nada: el id de cada imagen del .env (como lo ve docker
        compose) tiene que ser el del imagenes.sha256 firmado de la carpeta de la instalación. Si no, no compara
        ninguna imagen ni deja arrancar. El nombre puede ser otro: lo que arranca se compara después por su id."""
        self.instala_la_clave(self.privada)
        aqui = self.en_la_instalacion()
        for argumentos in ((), ('--para-arrancar',)):
            with self.subTest(argumentos):
                r = self.lanza(*argumentos)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('== Firma de las huellas del .env (imagenes.sha256 de aquí)\n   BIEN: la firma es buena',
                              r.stdout)
                self.assertIn('   BIEN: el id de cada imagen del .env (INVENTARIO_*_ID) es el de imagenes.sha256\n',
                              r.stdout)
                self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 3)
        # el id en mayúsculas es el mismo. Y el nombre puede ser otro: con internet, la huella del registro en vez de
        # la etiqueta; la de un registro interno (docs/bastionado.md, «registro»); latest; o, para la base, nada (la
        # de compose.yaml). Lo que arranca, con el id del .env, es la imagen firmada
        imagen_app = {'id': self.ID_APP, 'configs': [self.ID_APP[7:]], 'digests': [], 'version': 'v1'}
        imagen_proxy = {'id': self.ID_PROXY, 'configs': [self.ID_PROXY[7:]], 'digests': [], 'version': 'v1'}
        self.imagenes(otras={'registro.example.org:5000/inventario:v1': imagen_app,
                             'registro.example.org:5000/inventario/proxy:v1': imagen_proxy,
                             'ghcr.io/ejemplo/inventario:latest': imagen_app})
        for caso, kwargs, lineas in (
                ('huella del registro', {'app': f'ghcr.io/ejemplo/inventario@{self.HUELLA_APP}'}, ()),
                ('registro interno', {'app': 'registro.example.org:5000/inventario:v1',
                                      'proxy': 'registro.example.org:5000/inventario/proxy:v1'}, ()),
                ('latest', {'app': 'ghcr.io/ejemplo/inventario:latest', 'id_bd': self.ID_BD.upper()}, ()),
                ('la base sin nombre', {}, ('INVENTARIO_BD_IMAGEN=',))):
            with self.subTest(caso):
                self.escribe_env(*lineas, **kwargs)
                for argumentos in (('--para-arrancar',), ()):
                    r = self.lanza(*argumentos)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertIn('BIEN: el id de cada imagen del .env (INVENTARIO_*_ID) es el de', r.stdout)
                    self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 3)
        # con otro nombre y el id firmado, si lo que arranca es otra imagen, no arranca (su id no es el del .env)
        self.imagenes(otras={'ghcr.io/ejemplo/inventario:v2': {'id': huella('7'), 'configs': ['7' * 64],
                                                                'digests': [], 'version': 'v2'}})
        self.escribe_env(app='ghcr.io/ejemplo/inventario:v2')
        r = self.lanza('--para-arrancar')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('BIEN: el id de cada imagen del .env (INVENTARIO_*_ID) es el de', r.stdout)
        self.assertIn('MAL: su id no es el que se espera: no es la imagen que publicó el pipeline', r.stdout)
        # un id que no es el suyo
        for caso, linea, kwargs in (
                ('otro id', f'INVENTARIO_PROXY_IMAGEN_ID: en el .env, {huella("9")}; en imagenes.sha256, '
                            f'{self.ID_PROXY}', {'id_proxy': huella('9')}),
                ('sin id', f'INVENTARIO_BD_IMAGEN_ID: en el .env, (nada); en imagenes.sha256, {self.ID_BD}',
                 {'id_bd': ''}),
                ('el del proxy en la aplicación', f'INVENTARIO_IMAGEN_ID: en el .env, {self.ID_PROXY}; en '
                                                  f'imagenes.sha256, {self.ID_APP}', {'id_app': self.ID_PROXY})):
            with self.subTest(caso):
                self.escribe_env(**kwargs)
                for argumentos in (('--para-arrancar',), ()):
                    r = self.lanza(*argumentos)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(f'   MAL: {linea}', r.stdout)
                    self.assertIn('ERROR: el .env no dice las imágenes del imagenes.sha256 firmado: no se compara '
                                  'ninguna imagen', r.stdout)
                    self.assertNotIn('BIEN: es la imagen', r.stdout)
                    self.assertNotIn('compose config --format json', self.llamadas())
        # la del entorno cuenta, como para docker compose
        self.escribe_env()
        self.assertEqual(self.lanza('--para-arrancar', INVENTARIO_PROXY_IMAGEN_ID=huella('9')).returncode, 1)
        self.assertEqual(self.lanza('--para-arrancar').returncode, 0)
        # el de la carpeta cambiado, sin su firma, firmado con otra clave o sin él: tampoco
        for caso, cambia, dice in (
                ('cambiado', lambda: aqui.write_text(aqui.read_text() + '# una línea más\n'), 'la firma no es buena'),
                ('otra clave', lambda: firma(aqui, self.otra), 'la firma no es buena'),
                ('sin firma', lambda: Path(f'{aqui}.sig').unlink(), 'MAL: falta su firma'),
                ('sin él', aqui.unlink, f'MAL: falta {aqui}: cópialo, con su firma (.sig), del artefacto')):
            with self.subTest(caso):
                self.en_la_instalacion()
                cambia()
                r = self.lanza('--para-arrancar')
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(dice, r.stdout)
                self.assertNotIn('BIEN', r.stdout)
                # --ya-esta no la mira (no dice nada): la que no deja arrancar es --para-arrancar
                self.assertEqual(self.lanza('--ya-esta', 'web').returncode, 0)

    def test_firma_obligatoria(self):
        """INVENTARIO_FIRMA_OBLIGATORIA: con sí (como se escriba), sin la clave no se arranca; sin --para-arrancar,
        solo avisa; con no o nada, como siempre; con otra cosa, no se adivina: falla."""
        for valor, arrancar, sin_mas in (('si', 1, 0), ('sí', 1, 0), ('SÍ', 1, 0), ('yes', 1, 0), ('1', 1, 0),
                                         ('no', 0, 0), ('', 0, 0), ('quizá', 1, 1)):
            with self.subTest(valor):
                self.escribe_env(f'INVENTARIO_FIRMA_OBLIGATORIA={valor}')
                r = self.lanza('--para-arrancar')
                self.assertEqual(r.returncode, arrancar, r.stdout + r.stderr)
                if valor == 'quizá':
                    self.assertIn('ERROR: INVENTARIO_FIRMA_OBLIGATORIA=«quizá» en el .env: tiene que ser si o no',
                                  r.stdout)
                elif arrancar:
                    self.assertIn('ERROR: con INVENTARIO_FIRMA_OBLIGATORIA=si, sin la clave de la firma no se arranca',
                                  r.stdout)
                    self.assertNotIn('BIEN', r.stdout)
                self.assertEqual(self.lanza().returncode, sin_mas)
        # la del entorno antes que la del .env, como en docker compose
        self.escribe_env('INVENTARIO_FIRMA_OBLIGATORIA=no')
        self.assertEqual(self.lanza('--para-arrancar', INVENTARIO_FIRMA_OBLIGATORIA='si').returncode, 1)
        # con la clave y la firma buena, da igual
        self.instala_la_clave(self.privada)
        self.en_la_instalacion()
        self.escribe_env('INVENTARIO_FIRMA_OBLIGATORIA=si')
        self.assertEqual(self.lanza('--para-arrancar').returncode, 0)

    def test_la_clave_de_antes_y_la_nueva(self):
        """Al cambiar la clave, firma-imagenes.pub puede llevar las dos (así se puede volver atrás a una versión firmada
        con la de antes), con comentarios, líneas vacías y saltos de línea de Windows. Lo que no es una clave, no."""
        antes = Path(f'{self.otra}.pub').read_text().replace('\n', '\r\n')
        self.clave.write_text(f'# la de antes\r\n{antes}\n{Path(f"{self.privada}.pub").read_text()}')
        for clave in (self.privada, self.otra):
            with self.subTest(clave.name):
                firma(self.fichero, clave)
                r = self.lanza(str(self.fichero))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(f'(la clave ED25519 {huella_de_la_clave(f"{clave}.pub")} de firma-imagenes.pub)',
                              r.stdout)
        [tercera] = claves_de_prueba(self.carpeta / 'claves', 'tercera')
        firma(self.fichero, tercera)
        self.assertEqual(self.lanza(str(self.fichero)).returncode, 1)
        self.clave.write_text('no es una clave\n')
        r = self.lanza(str(self.fichero))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('firma-imagenes.pub no es una clave pública de ssh-keygen', r.stdout)
        # ni la clave ni las huellas firmadas van con los ficheros de cada versión: se ponen aparte, una vez. Los del
        # repositorio (los que lleva git archive), no los que haya dejado alguien en su copia
        from nucleo.tests_generico import ficheros
        servidor = SERVIDOR.relative_to(RAIZ)
        self.assertEqual([str(f) for f in ficheros() if f.parent == servidor
                          and f.name.startswith(('firma-imagenes', 'imagenes.'))], [])


def bloque_run(yml, paso):
    """El run: | de un paso de pipeline.yml, sin su sangría."""
    resto = yml.split(f'- name: {paso}\n', 1)[1].split('        run: |\n', 1)[1]
    lineas = []
    for linea in resto.splitlines():
        if linea.strip() and not linea.startswith('          '):
            break
        lineas.append(linea[10:])
    return '\n'.join(lineas) + '\n'


@unittest.skipUnless(PIPELINE.is_file(), 'sin .github/')
class Pipeline(SimpleTestCase):
    """Lo que publica el pipeline para comprobar las imágenes: su huella, su atestación y su SBOM. Las tres imágenes
    (aplicación, proxy y base) las construye y examina el trabajo seguridad y las publica el trabajo publicar."""
    PASO = 'Huella de las imágenes (en el resumen y en imagenes.sha256)'

    def setUp(self):
        self.yml = PIPELINE.read_text(encoding='utf-8')
        self.publicar = self.trabajos()['publicar']

    def test_las_acciones_van_fijadas_por_su_commit(self):
        usos = re.findall(r'(?m)^\s+(?:- )?uses: (\S+)(.*)$', self.yml)
        self.assertGreater(len(usos), 8)
        for accion, comentario in usos:
            with self.subTest(accion):
                self.assertRegex(accion, r'^[\w-]+/[\w-]+@[0-9a-f]{40}$')
                self.assertRegex(comentario, r'^ # v\d')

    def trabajos(self):
        """{trabajo: su texto} de pipeline.yml."""
        jobs = self.yml.split('\njobs:\n', 1)[1]
        return dict(re.findall(r'(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)', jobs))

    def pasos(self, trabajo):
        return trabajo.split('\n      - ')[1:]     # [0], la cabecera

    def test_los_permisos_de_la_atestacion_solo_en_su_trabajo(self):
        """id-token y attestations write, solo en el trabajo que firma: ni en el que construye (que también corre en las
        examen de cada mes), ni en el que publica, ni en los demás."""
        trabajos = self.trabajos()
        self.assertEqual(sorted(trabajos), ['atestacion', 'imagenes-publicadas', 'publicar', 'seguridad', 'sonar-check'])
        self.assertIn('\npermissions:\n  contents: read\n\njobs:\n', self.yml)
        atestacion = trabajos['atestacion']
        self.assertIn('    needs: publicar\n', atestacion)
        self.assertIn("    if: github.ref == 'refs/heads/main' && vars.PUBLICAR_IMAGENES == 'si' && "
                      "github.event.repository.visibility == 'public'\n", atestacion)
        self.assertRegex(atestacion, r'    permissions:\n      contents: read\n      id-token: write +#[^\n]+\n'
                                     r'      attestations: write +#[^\n]+\n')
        self.assertNotIn('actions/checkout', atestacion)
        for nombre, trabajo in trabajos.items():
            if nombre != 'atestacion':
                for permiso in ('id-token', 'attestations', 'attest-build-provenance'):
                    self.assertNotIn(permiso, trabajo, nombre)
        self.assertRegex(self.publicar, r'    permissions:\n      contents: read\n      packages: write +#[^\n]+\n')
        self.assertIn('    permissions:\n      contents: read\n    outputs:\n', trabajos['seguridad'])
        # quien publica no lee el código del repositorio: solo las imágenes examinadas (el artefacto)
        self.assertNotIn('actions/checkout', self.publicar)
        self.assertNotIn('artifact-metadata', self.yml)      # solo para guardarla en el registro, que no se hace

    def test_cada_imagen_con_su_atestacion_y_su_sbom(self):
        trabajos = self.trabajos()
        atestaciones = [p for p in self.pasos(trabajos['atestacion']) if 'attest-build-provenance@' in p]
        self.assertEqual(len(atestaciones), 3)
        for paso, nombre in zip(atestaciones, ('app', 'proxy', 'db')):
            self.assertIn('continue-on-error: true', paso)
            self.assertIn(f'subject-digest: ${{{{ needs.publicar.outputs.huella_{nombre} }}}}', paso)
            self.assertIn(f'subject-name: ${{{{ needs.publicar.outputs.{nombre} }}}}', paso)
            self.assertIn(f'      huella_{nombre}: ${{{{ steps.huellas.outputs.{nombre} }}}}\n', self.publicar)
            self.assertIn(f'      {nombre}: ${{{{ needs.seguridad.outputs.{nombre} }}}}\n', self.publicar)
            self.assertIn(f'      {nombre}: ${{{{ steps.nombre.outputs.{nombre} }}}}\n', trabajos['seguridad'])
        # todo lo que sube, firma o etiqueta, solo en el trabajo que publica: en main, con PUBLICAR_IMAGENES=si, y nunca
        # desde el examen de cada mes
        publicar = ("if: github.ref == 'refs/heads/main' && vars.PUBLICAR_IMAGENES == 'si' && "
                    "github.event_name != 'schedule'")
        self.assertIn(f'    {publicar}\n', self.publicar)
        self.assertIn('    needs: [sonar-check, seguridad]\n', self.publicar)
        for nombre, trabajo in trabajos.items():
            if nombre != 'publicar':
                for texto in ('imagetools', 'docker push', 'cyclonedx', 'packages: write'):
                    self.assertNotIn(texto, trabajo, nombre)
        [sbom] = [p for p in self.pasos(self.publicar) if '--format cyclonedx' in p]
        # el Trivy de los exámenes (docker/seguridad/Dockerfile, por su huella), con la imagen como fichero: sin el
        # socket de Docker y sin red
        self.assertIn('TRIVY: ${{ needs.seguridad.outputs.trivy }}', sbom)
        self.assertIn("echo \"trivy=$(sed -n 's/^FROM \\(\\S*\\) AS trivy$/\\1/p' docker/seguridad/Dockerfile)\"",
                      trabajos['seguridad'])
        self.assertIn('docker run --rm --network none ', sbom)
        self.assertIn('"$TRIVY" image --quiet --input /imagen.tar --format cyclonedx', sbom)
        self.assertIn('--output "/salida/sbom-${par%% *}.cdx.json"', sbom)
        self.assertIn('for par in "aplicacion $APP" "proxy $PROXY" "db $DB"; do', sbom)
        self.assertNotIn('docker.sock', self.yml)
        # sin SBOM, el artefacto con imagenes.sha256 se sube igual
        self.assertIn('continue-on-error: true', sbom)
        [artefacto] = [p for p in self.pasos(self.publicar) if 'upload-artifact@' in p]
        self.assertIn('name: imagenes-${{ needs.seguridad.outputs.version }}', artefacto)
        self.assertIn('path: ${{ runner.temp }}/imagenes', artefacto)
        self.assertIn('if-no-files-found: error', artefacto)

    def test_la_version_hecha_a_mano_no_pisa_la_del_commit(self):
        """Las imágenes que se rehacen a mano (Run workflow: el mismo commit, con los parches del día) llevan el día y
        el número de la ejecución detrás, y las de una ejecución relanzada (Re-run), el intento: la etiqueta de una
        versión es siempre la imagen de su huella (imagenes.sha256), aunque el mismo commit se reconstruya otro día o
        dos veces el mismo día. La capa de los parches, la del día (PARCHES)."""
        self.assertEqual(self.yml.count('build-args: PARCHES=${{ steps.nombre.outputs.parches }}'), 2)
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        (carpeta / 'docker' / 'seguridad').mkdir(parents=True)
        shutil.copy(DOCKER / 'seguridad' / 'Dockerfile', carpeta / 'docker' / 'seguridad' / 'Dockerfile')
        trivy = re.search(r'(?m)^FROM (\S+) AS trivy$', (DOCKER / 'seguridad' / 'Dockerfile').read_text()).group(1)
        vistas = set()
        for evento, numero, intento, version in (
                ('push', '57', '1', r'abcdef1'), ('push', '57', '', r'abcdef1'), ('push', '57', '2', r'abcdef1-r2'),
                ('workflow_dispatch', '58', '1', r'abcdef1-\d{4}-\d{2}-\d{2}-e58'),
                ('workflow_dispatch', '59', '1', r'abcdef1-\d{4}-\d{2}-\d{2}-e59'),
                ('workflow_dispatch', '59', '3', r'abcdef1-\d{4}-\d{2}-\d{2}-e59-r3')):
            with self.subTest(evento=evento, numero=numero, intento=intento):
                (carpeta / 'salida').write_text('')
                entorno = {**os.environ, 'GITHUB_SHA': 'abcdef1' + '0' * 33, 'GITHUB_EVENT_NAME': evento,
                           'GITHUB_RUN_NUMBER': numero, 'GITHUB_RUN_ATTEMPT': intento,
                           'GITHUB_REPOSITORY': 'Ejemplo/Inventario', 'GITHUB_OUTPUT': str(carpeta / 'salida')}
                r = subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', '-c',
                                    bloque_run(self.yml, 'Nombre y versión de las imágenes')],
                                   capture_output=True, text=True, env=entorno, cwd=carpeta)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                salida = dict(linea.split('=', 1) for linea in (carpeta / 'salida').read_text().splitlines())
                self.assertRegex(salida['version'], rf'^{version}$')
                self.assertRegex(salida['parches'], r'^\d{4}-\d{2}-\d{2}$')
                if evento == 'workflow_dispatch':
                    self.assertTrue(salida['version'].startswith(f'abcdef1-{salida["parches"]}-e{numero}'))
                if intento != '':
                    vistas.add(salida['version'])
                self.assertEqual(salida['db'], 'ghcr.io/ejemplo/inventario/db')
                self.assertEqual(salida['trivy'], trivy)
        # cada ejecución y cada intento, su versión
        self.assertEqual(len(vistas), 5)

    def test_latest_solo_al_final_y_por_la_huella_comprobada(self):
        """Se sube solo la versión; latest pasa a ella al final, por su huella (sin volver a subirla), después de la
        huella, el SBOM y el artefacto: si algo falla antes, latest se queda donde estaba."""
        pasos = [p.split('\n', 1)[0] for p in self.pasos(self.publicar)]
        orden = ['name: Subir a ghcr.io', f'name: {self.PASO}', 'name: SBOM de las imágenes (Trivy, CycloneDX)',
                 'name: Huella y SBOM de las imágenes (artefacto)', 'name: latest, a las imágenes comprobadas']
        self.assertEqual([p for p in pasos if p in orden], orden)
        self.assertEqual(pasos[-1], orden[-1])
        subir = bloque_run(self.yml, 'Subir a ghcr.io')
        self.assertIn('docker push "$imagen:$VERSION"', subir)
        self.assertIn('for imagen in "$APP" "$PROXY" "$DB"; do', subir)
        self.assertNotIn('latest"', subir)
        self.assertNotIn('docker tag', subir)
        self.assertNotIn(':latest', bloque_run(self.yml, self.PASO))
        self.assertEqual(self.publicar.count(':latest"'), 2)   # el create y el inspect del último paso
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        (carpeta / 'bin').mkdir()
        docker = carpeta / 'bin' / 'docker'
        docker.write_text(DOCKER_DE_IMAGENES.replace('{python}', sys.executable))
        docker.chmod(0o755)
        self.gh_de_mentira(carpeta)
        script = carpeta / 'latest.sh'
        script.write_text(bloque_run(self.yml, 'latest, a las imágenes comprobadas'))
        app, proxy, db = 'ghcr.io/ejemplo/inventario', 'ghcr.io/ejemplo/inventario/proxy', 'ghcr.io/ejemplo/inventario/db'
        for create_da, sbom, sale in (('', 'success', 0), ('', 'failure', 0), (huella('8'), 'success', 1)):
            with self.subTest(create_da=create_da, sbom=sbom):
                (carpeta / 'imagenes.json').write_text(json.dumps({'create_da': create_da, 'etiquetas': {
                    f'{app}:latest': huella('7'), f'{proxy}:latest': huella('7'), f'{db}:latest': huella('7')}}))
                for f in ('resumen', 'r'):
                    (carpeta / f).write_text('')
                entorno = {**os.environ, 'PATH': f'{carpeta / "bin"}:{os.environ["PATH"]}', 'APP': app, 'PROXY': proxy,
                           'DB': db, 'HUELLA_APP': huella('2'), 'HUELLA_PROXY': huella('4'), 'HUELLA_DB': huella('6'),
                           'SBOM': sbom, 'REGISTRO': str(carpeta / 'r'), 'IMAGENES': str(carpeta / 'imagenes.json'),
                           'GITHUB_STEP_SUMMARY': str(carpeta / 'resumen'), 'GITHUB_REPOSITORY': 'ejemplo/inventario',
                           'GITHUB_SHA': 'a' * 40, 'CABEZA': 'a' * 40, 'VERSION': 'aaaaaaa'}
                r = subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', str(script)],
                                   capture_output=True, text=True, env=entorno, cwd=carpeta)
                self.assertEqual(r.returncode, sale, r.stdout + r.stderr)
                llamadas = (carpeta / 'r').read_text().splitlines()
                self.assertIn(f'buildx imagetools create --prefer-index=false -t {app}:latest {app}@{huella("2")}',
                              llamadas)
                if sale:
                    self.assertIn(f'::error::{app}:latest ({huella("8")}) no es la imagen comprobada', r.stdout)
                    continue
                self.assertIn(f'buildx imagetools create --prefer-index=false -t {proxy}:latest {proxy}@{huella("4")}',
                              llamadas)
                self.assertIn(f'buildx imagetools create --prefer-index=false -t {db}:latest {db}@{huella("6")}',
                              llamadas)
                etiquetas = json.loads((carpeta / 'imagenes.json').read_text())['etiquetas']
                self.assertEqual(etiquetas, {f'{app}:latest': huella('2'), f'{proxy}:latest': huella('4'),
                                             f'{db}:latest': huella('6')})
                self.assertEqual('Sin el SBOM' in (carpeta / 'resumen').read_text(), sbom != 'success')
                self.assertIn('gh api repos/ejemplo/inventario/commits/main --jq .sha', llamadas)

    @staticmethod
    def gh_de_mentira(carpeta):
        """gh en el PATH: apunta la llamada y contesta con el commit de main (CABEZA); sin CABEZA, falla."""
        gh = carpeta / 'bin' / 'gh'
        gh.write_text('#!/bin/sh\nprintf "gh %s\\n" "$*" >> "$REGISTRO"\n[ -n "$CABEZA" ] || exit 1\necho "$CABEZA"\n')
        gh.chmod(0o755)

    def test_una_ejecucion_vieja_no_se_lleva_latest_atras(self):
        """Relanzada (Re-run) cuando main ya va por otro commit, publica su versión pero latest no se mueve (aviso en
        el resumen); si no se puede saber el commit de main, falla sin mover latest."""
        paso = self.pasos(self.publicar)[-1]
        self.assertIn('GH_TOKEN: ${{ github.token }}', paso)
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        (carpeta / 'bin').mkdir()
        docker = carpeta / 'bin' / 'docker'
        docker.write_text(DOCKER_DE_IMAGENES.replace('{python}', sys.executable))
        docker.chmod(0o755)
        self.gh_de_mentira(carpeta)
        script = carpeta / 'latest.sh'
        script.write_text(bloque_run(self.yml, 'latest, a las imágenes comprobadas'))
        app, proxy, db = 'ghcr.io/ejemplo/inventario', 'ghcr.io/ejemplo/inventario/proxy', 'ghcr.io/ejemplo/inventario/db'
        for cabeza, sale in (('b' * 40, 0), ('', 1)):
            with self.subTest(cabeza=cabeza):
                latest = {f'{app}:latest': huella('7'), f'{proxy}:latest': huella('7'), f'{db}:latest': huella('7')}
                (carpeta / 'imagenes.json').write_text(json.dumps({'create_da': '', 'etiquetas': dict(latest)}))
                for f in ('resumen', 'r'):
                    (carpeta / f).write_text('')
                entorno = {**os.environ, 'PATH': f'{carpeta / "bin"}:{os.environ["PATH"]}', 'APP': app, 'PROXY': proxy,
                           'DB': db, 'HUELLA_APP': huella('2'), 'HUELLA_PROXY': huella('4'), 'HUELLA_DB': huella('6'),
                           'SBOM': 'success', 'REGISTRO': str(carpeta / 'r'),
                           'IMAGENES': str(carpeta / 'imagenes.json'), 'GITHUB_STEP_SUMMARY': str(carpeta / 'resumen'),
                           'GITHUB_REPOSITORY': 'ejemplo/inventario', 'GITHUB_SHA': 'a' * 40, 'CABEZA': cabeza,
                           'VERSION': 'aaaaaaa'}
                r = subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', str(script)],
                                   capture_output=True, text=True, env=entorno, cwd=carpeta)
                self.assertEqual(r.returncode, sale, r.stdout + r.stderr)
                llamadas = (carpeta / 'r').read_text().splitlines()
                self.assertEqual(llamadas, ['gh api repos/ejemplo/inventario/commits/main --jq .sha'])
                self.assertEqual(json.loads((carpeta / 'imagenes.json').read_text())['etiquetas'], latest)
                if cabeza:
                    self.assertIn(f'::warning::main ya va por el commit {cabeza}: la versión aaaaaaa se ha publicado, '
                                  'pero latest no se mueve', r.stdout)
                    self.assertIn('latest no se mueve', (carpeta / 'resumen').read_text())

    def lanza_paso(self, paso, carpeta, datos, **entorno):
        """Un paso de pipeline.yml con el docker de mentira (lo que sabe, en datos) y lo que pone GitHub."""
        (carpeta / 'bin').mkdir(exist_ok=True)
        docker = carpeta / 'bin' / 'docker'
        docker.write_text(DOCKER_DE_IMAGENES.replace('{python}', sys.executable))
        docker.chmod(0o755)
        script = carpeta / 'paso.sh'
        script.write_text(bloque_run(self.yml, paso))
        (carpeta / 'imagenes.json').write_text(json.dumps(datos))
        for f in ('resumen', 'salida'):
            (carpeta / f).write_text('')
        entorno = {**os.environ, 'PATH': f'{carpeta / "bin"}:{os.environ["PATH"]}', 'REGISTRO': str(carpeta / 'r'),
                   'IMAGENES': str(carpeta / 'imagenes.json'), 'GITHUB_STEP_SUMMARY': str(carpeta / 'resumen'),
                   'GITHUB_OUTPUT': str(carpeta / 'salida'), 'GITHUB_SHA': '0' * 40, 'GITHUB_RUN_ID': '7',
                   'GITHUB_SERVER_URL': 'https://github.example', 'GITHUB_REPOSITORY': 'ejemplo/inventario', **entorno}
        return subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', str(script)], capture_output=True,
                              text=True, env=entorno, cwd=carpeta), entorno

    def test_la_base_es_la_del_pipeline(self):
        """La imagen de la base la construye (docker/db), la examina y la publica el pipeline, como las otras dos: va a
        imagenes.sha256 con su huella del registro y su id. Las pruebas pasan con la postgres:19 (de Alpine) de la que
        parte."""
        trabajos = self.trabajos()
        self.assertNotIn('outputs:', trabajos['sonar-check'])
        self.assertIn('          context: docker/db\n', trabajos['seguridad'])
        self.assertIn('examenes.sh trivy-imagen db "$IMAGEN"', trabajos['seguridad'])
        self.assertIn('for par in "IMAGEN $APP app" "PROXY_IMAGEN $PROXY proxy" "BD_IMAGEN $DB db"; do',
                      bloque_run(self.yml, self.PASO))
        base = re.search(r'(?m)^FROM (postgres:19-alpine[\d.]+@sha256:[0-9a-f]{64})$',
                         (DOCKER / 'db' / 'Dockerfile').read_text(encoding='utf-8')).group(1)
        self.assertIn(f'        image: {base}\n', trabajos['sonar-check'])
        self.assertIn('image: ${INVENTARIO_BD_IMAGEN:-postgres:19}', COMPOSE.read_text(encoding='utf-8'))

    @unittest.skipUnless(shutil.which('bash') and shutil.which('jq'), 'sin bash o sin jq')
    def test_imagenes_sha256_es_lo_que_lee_comprueba_imagen(self):
        """El paso que saca las huellas, con un docker de mentira (el registro y la imagen examinada, la del artefacto
        del trabajo seguridad), y su imagenes.sha256, en comprueba_imagen.sh. Con la imagen subida como índice de
        plataformas o no, y la examinada con el id de su configuración (almacén clásico) o el de su manifiesto
        (containerd)."""
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        app, proxy, bd = 'ghcr.io/ejemplo/inventario', 'ghcr.io/ejemplo/inventario/proxy', 'ghcr.io/ejemplo/inventario/db'
        id_app, h_app, p_app, id_proxy, h_proxy = huella('1'), huella('2'), huella('5'), huella('3'), huella('4')
        id_bd, h_bd, p_bd = huella('b'), huella('c'), huella('a')
        manifiesto = {'schemaVersion': 2, 'config': {'digest': id_app}}
        indice = {'manifests': [{'digest': huella('6'), 'platform': {'os': 'unknown', 'architecture': 'unknown'}},
                                {'digest': p_app, 'platform': {'os': 'linux', 'architecture': 'amd64'}}]}
        indice_bd = {'manifests': [{'digest': huella('f'), 'platform': {'os': 'linux', 'architecture': 'arm64'}},
                                   {'digest': p_bd, 'platform': {'os': 'linux', 'architecture': 'amd64'}}]}
        for como, revisada, crudo, revisada_bd in (('índice', h_app, indice, id_bd), ('índice', id_app, indice, p_bd),
                                                   ('índice', p_app, indice, h_bd), ('manifiesto', id_app, None, id_bd),
                                                   ('otra', huella('9'), None, id_bd),
                                                   ('otra base', id_app, None, huella('9'))):
            with self.subTest(como=como, revisada=revisada, revisada_bd=revisada_bd):
                datos = {
                    'etiquetas': {f'{app}:abc1234': h_app, f'{proxy}:abc1234': h_proxy, f'{bd}:abc1234': h_bd},
                    'manifiestos': {f'{app}@{h_app}': crudo or manifiesto, f'{app}@{p_app}': manifiesto,
                                    f'{proxy}@{h_proxy}': {'config': {'digest': id_proxy}},
                                    f'{bd}@{h_bd}': indice_bd, f'{bd}@{p_bd}': {'config': {'digest': id_bd}}},
                    'imagenes': {f'{app}:abc1234': {'id': revisada}, f'{proxy}:abc1234': {'id': id_proxy},
                                 f'{bd}:abc1234': {'id': revisada_bd}}}
                r, entorno = self.lanza_paso(self.PASO, carpeta, datos, APP=app, PROXY=proxy, DB=bd,
                                             VERSION='abc1234', CARPETA=str(carpeta / 'imagenes'))
                if como.startswith('otra'):
                    # la de ghcr.io no es la que se ha examinado: no se publica la huella
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(f'::error::{app if como == "otra" else bd}: la de ghcr.io', r.stdout)
                    self.assertIn('no es la examinada', r.stdout)
                    continue
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                fichero = (carpeta / 'imagenes' / 'imagenes.sha256').read_text()
                self.assertEqual([linea for linea in fichero.splitlines() if not linea.startswith('#')], [
                    f'INVENTARIO_IMAGEN={app}:abc1234', f'INVENTARIO_IMAGEN_ID={id_app}',
                    f'INVENTARIO_PROXY_IMAGEN={proxy}:abc1234', f'INVENTARIO_PROXY_IMAGEN_ID={id_proxy}',
                    f'INVENTARIO_BD_IMAGEN={bd}:abc1234', f'INVENTARIO_BD_IMAGEN_ID={id_bd}'])
                self.assertIn(f'#   huella del registro: {app}@{h_app}\n', fichero)
                self.assertIn(f'#   huella del registro: {bd}@{h_bd}\n', fichero)
                self.assertIn('commit ' + '0' * 40, fichero)
                self.assertEqual((carpeta / 'salida').read_text(), f'app={h_app}\nproxy={h_proxy}\ndb={h_bd}\n')
                resumen = (carpeta / 'resumen').read_text()
                self.assertIn(f'| `{app}:abc1234` | `{h_app}` | `{id_app}` |', resumen)
                self.assertIn(f'| `{bd}:abc1234` | `{h_bd}` | `{id_bd}` |', resumen)
                # las variables son las de env.ejemplo, y comprueba_imagen.sh las lee (en el puesto, sin .env)
                ejemplo = (SERVIDOR / 'env.ejemplo').read_text(encoding='utf-8')
                for variable in re.findall(r'(?m)^(INVENTARIO_\w+)=', fichero):
                    self.assertRegex(ejemplo, rf'(?m)^{variable}=')
                puesto = carpeta / 'puesto'
                puesto.mkdir(exist_ok=True)
                shutil.copy(SERVIDOR / 'comprueba_imagen.sh', puesto)
                (carpeta / 'imagenes.json').write_text(json.dumps({'imagenes': {
                    f'{app}:abc1234': {'id': id_app, 'digests': [f'{app}@{h_app}']},
                    f'{proxy}:abc1234': {'id': id_proxy, 'digests': [f'{proxy}@{h_proxy}']},
                    f'{bd}:abc1234': {'id': id_bd, 'digests': [f'{bd}@{h_bd}']}}}))
                r = subprocess.run(['bash', str(puesto / 'comprueba_imagen.sh'), str(carpeta / 'imagenes' /
                                                                                  'imagenes.sha256')],
                                   capture_output=True, text=True, env=entorno, cwd=carpeta)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 3)


@unittest.skipUnless(PIPELINE.is_file() and shutil.which('bash') and shutil.which('ssh-keygen'),
                     'sin .github/, bash o ssh-keygen')
class FirmaEnElPipeline(SimpleTestCase):
    """El paso de publicar que firma imagenes.sha256 con el secreto FIRMA_IMAGENES (una clave privada de ssh-keygen):
    lanzado como en GitHub, con claves de usar y tirar, y su firma comprobada con comprueba_imagen.sh."""
    PASO = 'Firma de imagenes.sha256'
    setUp, trabajos, pasos, lanza_paso = Pipeline.setUp, Pipeline.trabajos, Pipeline.pasos, Pipeline.lanza_paso
    APP, PROXY, BD = CompruebaImagen.APP, CompruebaImagen.PROXY, CompruebaImagen.BD

    def test_el_paso(self):
        """Justo después de escribir imagenes.sha256 y antes del artefacto y de latest; si falla, no sigue. El secreto,
        solo aquí y por el entorno; la clave, fuera de la carpeta del artefacto y borrada también si algo falla."""
        pasos = [p.split('\n', 1)[0] for p in self.pasos(self.publicar)]
        huellas = f'name: {Pipeline.PASO}'
        orden = [huellas, f'name: {self.PASO}', 'name: Huella y SBOM de las imágenes (artefacto)',
                 'name: latest, a las imágenes comprobadas']
        self.assertEqual([p for p in pasos if p in orden], orden)
        self.assertEqual(pasos.index(f'name: {self.PASO}'), pasos.index(huellas) + 1)
        [paso] = [p for p in self.pasos(self.publicar) if p.startswith(f'name: {self.PASO}\n')]
        # si falla, ni artefacto ni latest: ni él sigue sin más ni los de después corren igual
        self.assertNotIn('continue-on-error', paso)
        self.assertNotIn('\n        if:', paso)
        for despues in self.pasos(self.publicar)[self.pasos(self.publicar).index(paso) + 1:]:
            self.assertNotIn('always()', despues)
            self.assertNotIn('failure()', despues)
        self.assertEqual(self.yml.count('secrets.FIRMA_IMAGENES'), 1)
        self.assertIn('          FIRMA_IMAGENES: ${{ secrets.FIRMA_IMAGENES }}\n', paso)
        self.assertIn('          CARPETA: ${{ runner.temp }}/imagenes\n', paso)
        run = bloque_run(self.yml, self.PASO)
        self.assertNotIn('set -x', run)
        # el valor del secreto solo se mira si está y se escribe en el fichero de la clave: nunca en la salida
        self.assertEqual([linea.strip() for linea in run.splitlines() if '$FIRMA_IMAGENES' in linea],
                         ['if [ -z "$FIRMA_IMAGENES" ]; then',
                          '''(umask 077 && printf '%s\\n' "$FIRMA_IMAGENES" | tr -d '\\r' > "$privada/clave")'''])
        self.assertIn('privada=$(mktemp -d "$RUNNER_TEMP/firma.XXXXXX")\ntrap \'rm -rf "$privada"\' EXIT\n', run)
        # el nombre y el uso, los que comprueba el servidor
        servidor = (SERVIDOR / 'comprueba_imagen.sh').read_text(encoding='utf-8')
        self.assertIn('\nFIRMANTE=inventario\nUSO_FIRMA="inventario-imagenes"\n', servidor)
        self.assertIn('ssh-keygen -q -Y sign -f "$privada/clave" -n inventario-imagenes "$fichero" < /dev/null', run)
        self.assertIn('ssh-keygen -Y verify -f "$privada/permitidas" -I inventario -n inventario-imagenes', run)
        # la firma va en el artefacto: la carpeta que sube
        [artefacto] = [p for p in self.pasos(self.publicar) if 'upload-artifact@' in p]
        self.assertIn('path: ${{ runner.temp }}/imagenes\n', artefacto)

    def lanza_firma(self, carpeta, secreto):
        """El paso, con imagenes.sha256 ya escrito (el de esta versión) y el secreto que se diga (vacío: sin él)."""
        imagenes, runner = carpeta / 'imagenes', carpeta / 'runner'
        for sobra in (imagenes, runner):
            shutil.rmtree(sobra, ignore_errors=True)
            sobra.mkdir()
        (imagenes / 'imagenes.sha256').write_text('\n'.join([
            '# Imágenes del inventario publicadas por el pipeline: versión v1', f'INVENTARIO_IMAGEN={self.APP}',
            f'INVENTARIO_IMAGEN_ID={CompruebaImagen.ID_APP}', f'INVENTARIO_PROXY_IMAGEN={self.PROXY}',
            f'INVENTARIO_PROXY_IMAGEN_ID={CompruebaImagen.ID_PROXY}', f'INVENTARIO_BD_IMAGEN={self.BD}',
            f'INVENTARIO_BD_IMAGEN_ID={CompruebaImagen.ID_BD}']) + '\n')
        datos = {'imagenes': {
            self.APP: {'id': CompruebaImagen.ID_APP, 'digests': []},
            self.PROXY: {'id': CompruebaImagen.ID_PROXY, 'digests': []},
            self.BD: {'id': CompruebaImagen.ID_BD, 'digests': []}}}
        r, entorno = self.lanza_paso(self.PASO, carpeta, datos, FIRMA_IMAGENES=secreto, CARPETA=str(imagenes),
                                     RUNNER_TEMP=str(runner))
        return r, entorno, imagenes, sorted(os.listdir(imagenes)), os.listdir(runner)

    def test_con_el_secreto_firma_y_borra_la_clave(self):
        """La firma, en el artefacto (imagenes.sha256.sig), y la huella de la clave en el resumen; la clave privada,
        borrada y nunca en la salida. Tal cual, sin el salto de línea del final o con los de Windows (pegada en
        GitHub). Y comprueba_imagen.sh, con la pública como firma-imagenes.pub, dice que es buena."""
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        [privada] = claves_de_prueba(carpeta / 'claves', 'pipeline')
        texto = privada.read_text()
        servidor = carpeta / 'servidor'
        servidor.mkdir()
        shutil.copy(SERVIDOR / 'comprueba_imagen.sh', servidor)
        shutil.copy(f'{privada}.pub', servidor / 'firma-imagenes.pub')
        for como, secreto in (('tal cual', texto), ('sin el último salto', texto.rstrip('\n')),
                              ('con saltos de Windows', texto.replace('\n', '\r\n'))):
            with self.subTest(como):
                r, entorno, imagenes, hay, queda = self.lanza_firma(carpeta, secreto)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(hay, ['imagenes.sha256', 'imagenes.sha256.sig'])
                self.assertEqual(queda, [])
                resumen = (carpeta / 'resumen').read_text()
                self.assertIn(f'con la clave\n`{huella_de_la_clave(f"{privada}.pub")}`: la de `firma-imagenes.pub` en '
                              'el servidor', resumen)
                self.assertNotIn('sin firmar', resumen + r.stdout)
                for linea in texto.splitlines()[1:-1]:
                    self.assertNotIn(linea, r.stdout + r.stderr + resumen)
                r = subprocess.run(['bash', str(servidor / 'comprueba_imagen.sh'), str(imagenes / 'imagenes.sha256')],
                                   capture_output=True, text=True, env=entorno, cwd=carpeta)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('BIEN: la firma es buena', r.stdout)
                self.assertEqual(r.stdout.count('BIEN: es la imagen de esa huella'), 3)

    def test_sin_el_secreto_publica_sin_firmar_y_lo_dice(self):
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        r, _, _, hay, queda = self.lanza_firma(carpeta, '')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((hay, queda), (['imagenes.sha256'], []))
        self.assertIn('::warning::imagenes.sha256 sin firmar: falta el secreto FIRMA_IMAGENES (docs/guia/huella-de-las-'
                      'imagenes.md, «La firma de las huellas»)', r.stdout)
        self.assertIn('**`imagenes.sha256` sin firmar: falta el secreto FIRMA_IMAGENES',
                      (carpeta / 'resumen').read_text())
        # ese apartado de la guía es el que dice cómo ponerlo
        guia = (RAIZ / 'docs' / 'guia' / 'huella-de-las-imagenes.md').read_text(encoding='utf-8')
        self.assertIn('\n## La firma de las huellas\n', guia)
        self.assertIn('FIRMA_IMAGENES', guia.split('\n## La firma de las huellas\n', 1)[1].split('\n## ', 1)[0])

    def test_con_un_secreto_que_no_vale_falla(self):
        """Lo que no es una clave privada sin contraseña (el pipeline no la puede escribir): falla, sin firma y sin
        dejar la clave."""
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        [privada] = claves_de_prueba(carpeta / 'claves', 'pipeline')
        [con_contrasena] = claves_de_prueba(carpeta / 'claves', 'con-contrasena', contrasena='solo-para-pruebas')
        for como, secreto in (('no es una clave', 'no es una clave'),
                              ('la pública', Path(f'{privada}.pub').read_text()),
                              ('con contraseña', con_contrasena.read_text())):
            with self.subTest(como):
                r, _, _, hay, queda = self.lanza_firma(carpeta, secreto)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('::error::FIRMA_IMAGENES no es una clave privada de ssh-keygen sin contraseña', r.stdout)
                self.assertEqual((hay, queda), (['imagenes.sha256'], []))


FICHA = re.compile(r"\s*(==|!=|&&|\|\||\(|\)|'[^']*'|[\w.-]+)")


def evalua(expresion, contexto):
    """El if: de un trabajo de pipeline.yml, como lo evalúa GitHub: ==, != (las cadenas, sin distinguir mayúsculas),
    &&, || y paréntesis, con cadenas entre comillas simples y las variables de contexto (la que no está, vacía). Sin
    funciones: un trabajo no lleva always() ni success() en su if."""
    fichas, pos = FICHA.findall(expresion), 0
    if FICHA.sub('', expresion).strip():
        raise ValueError(f'no sé leer «{expresion}»')

    def termino():
        nonlocal pos
        ficha = fichas[pos]
        pos += 1
        if ficha == '(':
            valor = o()
            if fichas[pos] != ')':
                raise ValueError(expresion)
            pos += 1
            return valor
        if ficha.startswith("'"):
            return ficha[1:-1]
        if ficha in ('==', '!=', '&&', '||', ')') or '(' in ficha:
            raise ValueError(expresion)
        return contexto.get(ficha, '')

    def comparacion():
        nonlocal pos
        izquierda = termino()
        if pos < len(fichas) and fichas[pos] in ('==', '!='):
            igual = fichas[pos] == '=='
            pos += 1
            return (str(izquierda).lower() == str(termino()).lower()) == igual
        return bool(izquierda)

    def y():
        nonlocal pos
        valor = comparacion()
        while pos < len(fichas) and fichas[pos] == '&&':
            pos += 1
            valor = comparacion() and valor
        return valor

    def o():
        nonlocal pos
        valor = y()
        while pos < len(fichas) and fichas[pos] == '||':
            pos += 1
            valor = y() or valor
        return valor

    resultado = o()
    if pos != len(fichas):
        raise ValueError(expresion)
    return resultado


@unittest.skipUnless(PIPELINE.is_file(), 'sin .github/')
class Disparadores(SimpleTestCase):
    """En GitHub solo gasta minutos lo que va a producción: los push a main y «Run workflow» (en main, publican) y, el
    día 1 de cada mes, los exámenes de las imágenes publicadas. Las pull requests y las demás ramas se prueban en el PC
    (docker/local/pipeline.sh). Cada trabajo, con su límite de tiempo; la atestación, solo en un repositorio público."""

    def setUp(self):
        self.yml = PIPELINE.read_text(encoding='utf-8')
        self.trabajos = dict(re.findall(r'(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)',
                                        self.yml.split('\njobs:\n', 1)[1]))
        self.on = self.yml.split('\non:\n', 1)[1].split('\n\n', 1)[0]

    def corren(self, evento, rama='main', publicar='si', visibilidad='private'):
        """Los trabajos que corren con ese evento, en esa rama, con PUBLICAR_IMAGENES y la visibilidad del repositorio
        (un trabajo con needs, solo si han corrido los que necesita)."""
        contexto = {'github.event_name': evento, 'github.ref': f'refs/heads/{rama}', 'vars.PUBLICAR_IMAGENES': publicar,
                    'github.event.repository.visibility': visibilidad}
        corren = []
        for nombre, texto in self.trabajos.items():
            condicion = re.search(r'(?m)^    if: (.+)$', texto)
            needs = re.search(r'(?m)^    needs: (?:\[([^\]]+)\]|(\S+))$', texto)
            necesita = [n.strip() for n in (needs.group(1) or needs.group(2)).split(',')] if needs else []
            if all(n in corren for n in necesita) and (not condicion or evalua(condicion.group(1), contexto)):
                corren.append(nombre)
        return corren

    def test_el_evaluador(self):
        contexto = {'a': 'x', 'b': 'Y'}
        for expresion, valor in (("a == 'x'", True), ("a != 'x'", False), ("b == 'y'", True), ("c == ''", True),
                                 ("a == 'x' && b == 'z'", False), ("a == 'z' || b == 'y'", True),
                                 ("(a == 'z' || b == 'y') && c != ''", False), ("c", False), ("a", True)):
            with self.subTest(expresion):
                self.assertEqual(evalua(expresion, contexto), valor)
        for mala in ("always()", "a == ", "a 'x'", "(a == 'x'"):
            with self.subTest(mala), self.assertRaises((ValueError, IndexError)):
                evalua(mala, contexto)

    def test_solo_push_a_main_a_mano_y_cada_mes(self):
        """Sin pull_request (ni pull_request_target): las pull requests, también las de Dependabot, no gastan minutos;
        el push, solo el de main; y a mano."""
        self.assertEqual(re.findall(r'(?m)^  ([\w-]+):', self.on), ['push', 'workflow_dispatch', 'schedule'])
        self.assertIn('  push:\n    branches: [main]\n', self.on)
        self.assertNotIn('pull_request', self.on)
        self.assertNotIn('tags', self.on)

    def test_ningun_push_se_salta_por_lo_que_cambia(self):
        """Sin paths ni paths-ignore: todos los ficheros del repositorio entran en la batería o en los exámenes. Los de
        texto (también docs/, los .md y .github/) los lee tests_generico.py (y gitleaks y semgrep, los de secretos); la
        guía y el README, además, tests_guia.py, tests_bastionado.py y la tabla de variables de Compose; y lo que no es
        texto son las capturas de la guía, que mira tests_guia.py (su tamaño, su ancho y que alguna página las use), y
        el lock de npm, que revisa osv-scanner. Un push que solo cambie la guía puede romper la batería: si no la
        pasara, el siguiente push a main no publicaría."""
        self.assertNotIn('paths', self.on)
        from nucleo.tests_generico import de_texto, ficheros
        todos = [str(f) for f in ficheros()]
        textos = {f for f in todos if de_texto(Path(f))}
        for fichero in ('README.md', 'docs/contribuir.md', 'docs/bastionado.md', 'docs/guia/instalar.md',
                        '.github/dependabot.yml', '.github/workflows/pipeline.yml', '.coveragerc'):
            self.assertIn(fichero, textos)
        capturas = [f for f in todos if re.fullmatch(r'docs/guia/img/[\w-]+\.png', f)]
        self.assertTrue(capturas)
        self.assertEqual(sorted(set(todos) - textos - set(capturas)), ['docker/vendor/package-lock.json'])

    def test_el_cron_es_mensual_y_no_publica(self):
        """El día 1 de cada mes (no cada lunes) y solo el trabajo de los exámenes de las imágenes publicadas: ni
        pruebas, ni Sonar, ni construir, ni publicar."""
        cron = re.search(r"(?m)^    - cron: '([^']+)'$", self.on).group(1).split()
        self.assertEqual(len(cron), 5)
        minuto, hora, dia, mes, semana = cron
        self.assertTrue(minuto.isdigit() and hora.isdigit() and dia.isdigit() and 1 <= int(dia) <= 28, cron)
        self.assertEqual((mes, semana), ('*', '*'))
        for publicar in ('si', 'no'):
            for visibilidad in ('private', 'public'):
                with self.subTest(publicar=publicar, visibilidad=visibilidad):
                    self.assertEqual(self.corren('schedule', publicar=publicar, visibilidad=visibilidad),
                                     ['imagenes-publicadas'] if publicar == 'si' else [])
        mensual = self.trabajos['imagenes-publicadas']
        for nada in ('manage.py', 'coverage', 'sonarqube', 'build-push-action', 'docker push', 'imagetools',
                     'docker save', 'packages: write', 'id-token', 'zap', 'name: imagenes'):
            self.assertNotIn(nada, mensual)
        self.assertRegex(mensual, r'    permissions:\n      contents: read\n      packages: read +#[^\n]+\n    steps:')
        self.assertIn('informe_seguridad.py --carpeta informes/seguridad --solo trivy-app,trivy-proxy,trivy-db\n',
                      mensual)
        veredicto = mensual.split('      - name: Veredicto de las imágenes publicadas\n', 1)[1]
        self.assertIn('if: always()', veredicto)
        self.assertIn('exit 1', veredicto)
        # el examen de cada mes va en su propio grupo: ni cancela un push a main ni lo cancela uno
        self.assertEqual(self.concurrencia('imagenes-publicadas'), ('mensual-${{ github.ref }}', 'true'))

    def concurrencia(self, trabajo):
        """El grupo de concurrencia de un trabajo y si cancela el que está en marcha."""
        bloque = re.search(r'(?m)^    concurrency:\n      group: (.+)\n      cancel-in-progress: (\w+)\n',
                           self.trabajos[trabajo])
        return bloque.groups() if bloque else None

    def test_un_push_nuevo_no_deja_una_publicacion_a_medias(self):
        """La concurrencia va en cada trabajo, no en el flujo: el push siguiente cancela las pruebas y los exámenes del
        anterior (no gastan minutos en lo que ya no vale), pero no su publicación, que mueve latest imagen a imagen: la
        siguiente espera a que acabe. La atestación, sin grupo: si fuera en el de publicar, al llegar dejaría fuera la
        publicación que espera."""
        self.assertNotRegex(self.yml, r'(?m)^concurrency:')
        self.assertEqual(self.concurrencia('sonar-check'), ('pruebas-${{ github.ref }}', 'true'))
        self.assertEqual(self.concurrencia('seguridad'), ('pruebas-${{ github.ref }}', 'true'))
        self.assertEqual(self.concurrencia('publicar'), ('publicar-${{ github.ref }}', 'false'))
        self.assertIsNone(self.concurrencia('atestacion'))
        self.assertNotIn('concurrency:', self.trabajos['atestacion'])
        # sonar-check y seguridad comparten grupo porque nunca corren a la vez en una ejecución
        self.assertIn('    needs: sonar-check\n', self.trabajos['seguridad'])

    @unittest.skipUnless(shutil.which('bash'), 'sin bash')
    def test_el_examen_de_cada_mes_mira_las_latest_de_ghcr(self):
        """El paso, con un docker y un examenes.sh de mentira: descarga las tres latest (el nombre del repositorio, en
        minúsculas) y pasa Trivy a cada una con su nombre en el informe; la que no se descarga, sale en el aviso."""
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        (carpeta / 'bin').mkdir()
        (carpeta / 'docker' / 'seguridad').mkdir(parents=True)
        no_se_descarga = '[ "$*" != "pull --quiet ghcr.io/ejemplo/inventario/proxy:latest" ]'
        for falso, sale in ((carpeta / 'bin' / 'docker', no_se_descarga),
                            (carpeta / 'docker' / 'seguridad' / 'examenes.sh', 'true')):
            falso.write_text(f'#!/bin/sh\nprintf "%s %s\\n" "$(basename "$0")" "$*" >> "$REGISTRO"\n{sale}\n')
            falso.chmod(0o755)
        script = carpeta / 'paso.sh'
        script.write_text(bloque_run(self.yml, 'Fallos conocidos en las imágenes publicadas (Trivy)'))
        entorno = {**os.environ, 'PATH': f'{carpeta / "bin"}:{os.environ["PATH"]}', 'REGISTRO': str(carpeta / 'r'),
                   'GITHUB_REPOSITORY': 'Ejemplo/Inventario'}
        r = subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', str(script)], capture_output=True,
                           text=True, env=entorno, cwd=carpeta)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        base = 'ghcr.io/ejemplo/inventario'
        self.assertEqual((carpeta / 'r').read_text().splitlines(), [
            f'docker pull --quiet {base}:latest', f'examenes.sh trivy-imagen app {base}:latest',
            f'docker pull --quiet {base}/proxy:latest', f'examenes.sh trivy-imagen proxy {base}/proxy:latest',
            f'docker pull --quiet {base}/db:latest', f'examenes.sh trivy-imagen db {base}/db:latest'])
        self.assertIn(f'::error::No se ha podido descargar {base}/proxy:latest', r.stdout)

    def test_sonar_avisa_pero_no_frena(self):
        """El «quality gate» de Sonar (Sonar way, que en el plan gratuito no se ajusta) avisa en el resumen, pero no
        para la publicación: la paran las pruebas y los exámenes de seguridad. Sin el secreto, sí se para."""
        sonar = self.trabajos['sonar-check']
        paso = sonar.split('- name: SonarQube Cloud\n', 1)[1].split('\n      - name:', 1)[0]
        self.assertIn('continue-on-error: true', paso)
        self.assertIn('id: analisis', paso)
        aviso = sonar.split('- name: Aviso de Sonar (no frena)\n', 1)[1].split('\n      - name:', 1)[0]
        self.assertIn("steps.analisis.outcome == 'failure'", aviso)
        self.assertIn('::warning::', aviso)
        self.assertIn('GITHUB_STEP_SUMMARY', aviso)
        self.assertIn('exit 1', sonar.split('- name: Sin Sonar no hay imágenes\n', 1)[1])

    def test_publicar_exige_main_y_publicar_imagenes(self):
        """Publica (y firma) solo un push a main o «Run workflow» en main, con PUBLICAR_IMAGENES=si y después de las
        pruebas y los exámenes. «Run workflow» en otra rama no lanza nada: no gasta minutos (se prueba en el PC)."""
        for evento in ('push', 'workflow_dispatch'):
            for rama in ('main', 'otra', 'claude/una-rama', 'dependabot/pip/librerias'):
                for publicar in ('si', 'no', ''):
                    with self.subTest(evento=evento, rama=rama, publicar=publicar):
                        corren = self.corren(evento, rama, publicar)
                        if rama != 'main':
                            self.assertEqual(corren, [])
                            continue
                        self.assertEqual(corren[:2], ['sonar-check', 'seguridad'])
                        self.assertEqual('publicar' in corren, publicar == 'si')
                        self.assertNotIn('imagenes-publicadas', corren)
        # y en el trabajo seguridad, las imágenes para publicar (su artefacto), igual: main y PUBLICAR_IMAGENES=si
        seguridad = self.trabajos['seguridad']
        condicion = ("if: github.ref == 'refs/heads/main' && vars.PUBLICAR_IMAGENES == 'si' && "
                     "steps.informe.outputs.codigo == '0'")
        self.assertEqual(seguridad.count(condicion), 2)
        self.assertEqual(seguridad.count('vars.PUBLICAR_IMAGENES'), 2)

    def test_la_atestacion_solo_en_un_repositorio_publico(self):
        """En uno privado (sin Enterprise Cloud) GitHub no las hace: no se lanza, sale «skipped», sin avisos; el resumen
        de publicar lo dice y la huella vale igual."""
        for visibilidad, con in (('private', False), ('internal', False), ('public', True), ('', False)):
            with self.subTest(visibilidad):
                corren = self.corren('push', visibilidad=visibilidad)
                self.assertIn('publicar', corren)
                self.assertEqual('atestacion' in corren, con)
        self.assertNotIn('Enterprise', self.trabajos['atestacion'].split('    steps:\n', 1)[1])
        huella = bloque_run(self.yml, 'Huella de las imágenes (en el resumen y en imagenes.sha256)')
        self.assertIn('if [ "$VISIBILIDAD" = public ]; then', huella)
        self.assertIn('VISIBILIDAD: ${{ github.event.repository.visibility }}', self.trabajos['publicar'])

    def test_cada_trabajo_con_su_limite_de_tiempo(self):
        """Sin timeout-minutes, un trabajo colgado gasta hasta 6 horas."""
        self.assertEqual(len(self.trabajos), 5)
        for nombre, texto in self.trabajos.items():
            with self.subTest(nombre):
                limite = re.search(r'(?m)^    timeout-minutes: (\d+)$', texto)
                self.assertTrue(limite, nombre)
                self.assertTrue(5 <= int(limite.group(1)) <= 60, limite.group(1))

    def test_lo_que_dicen_los_documentos(self):
        """Cuándo corre: en GitHub, solo lo que va a producción; en el PC, lo demás (y cómo probar una pull request)."""
        readme = (RAIZ / 'README.md').read_text(encoding='utf-8').split('## Pipeline (GitHub Actions)', 1)[1]
        readme = readme.split('\n## ', 1)[0]
        for texto in ('En GitHub solo corre lo que va a producción', 'día 1 de cada mes', 'bash docker/local/pipeline.sh',
                      '(docs/contribuir.md#probar-una-pull-request-o-una-rama)'):
            self.assertIn(texto, readme)
        contribuir = (RAIZ / 'docs' / 'contribuir.md').read_text(encoding='utf-8')
        self.assertIn('\n## Probar una pull request o una rama\n', contribuir)
        prueba = contribuir.split('\n## Probar una pull request o una rama\n', 1)[1].split('\n## ', 1)[0]
        for orden in ('git fetch origin', 'git switch --detach origin/', 'bash docker/local/pipeline.sh'):
            self.assertIn(orden, prueba)
        for ruta in ('README.md', 'docs/contribuir.md', 'docs/guia/huella-de-las-imagenes.md',
                     '.github/workflows/pipeline.yml', '.github/dependabot.yml', 'Dockerfile', 'docker/db/Dockerfile',
                     'docker/local/pipeline.sh'):
            texto = (RAIZ / ruta).read_text(encoding='utf-8')
            for viejo in ('cada lunes', 'cada semana', 'Cada pull request pasa', 'interval: weekly'):
                with self.subTest(ruta=ruta, viejo=viejo):
                    self.assertNotIn(viejo, texto)
        rc = (RAIZ / '.coveragerc').read_text(encoding='utf-8')
        self.assertIn('\nconcurrency = multiprocessing, thread\nparallel = true\n', rc)
        # [skip ci] vale en el título y en el cuerpo, y tiene otras formas; un squash lo trae de los commits que junta
        ramas = contribuir.split('\n## Ramas y pull requests\n', 1)[1].split('\n## ', 1)[0]
        for forma in ('[skip ci]', '[ci skip]', '[no ci]', '[skip actions]', '[actions skip]', 'skip-checks: true',
                      'squash', "git log -1 --format=%B | grep -ciE"):
            self.assertIn(forma, ramas)
        # pipeline.sh no es todo el pipeline: lo que no hace, dicho; y se prueba la fusión, no la rama
        for falta in ('Sonar', 'no ejecuta los cambios de `.github/workflows`', 'una costumbre, no un control'):
            self.assertIn(falta, prueba)
        self.assertIn('git merge --no-ff -m "Prueba de la fusión" origin/', prueba)
        # «Run workflow» en otra rama ya no prueba nada en GitHub
        for texto in (readme, contribuir, self.yml):
            self.assertNotIn('también la prueba en GitHub', texto)
            self.assertNotIn('pasa las pruebas y los exámenes pero no publica', texto)
            self.assertNotIn('prueba y examina pero no publica', texto)



SONDA = DOCKER / 'sonda'
# lo que no se instala nunca en la máquina de la sonda (solo hay Docker con su plugin compose)
NO_EN_LA_SONDA = ('apt', 'apt-get', 'aptitude', 'dpkg', 'snap', 'pip', 'pip3', 'python3', 'systemctl', 'crontab',
                  'update-rc.d', 'service', 'curl', 'wget', 'nmap', 'arp-scan', 'fping')


def sin_comentarios(texto):
    return '\n'.join(linea for linea in texto.splitlines() if not linea.lstrip().startswith('#'))


class ComposeDeLaSonda(SimpleTestCase):
    """docker/sonda/compose.yaml: un solo servicio, la imagen del central fijada por su huella, la red de la máquina con
    NET_RAW y nada más, sin escribir fuera de /tmp, que arranca solo con la máquina; sin base de datos ni secretos del
    central (solo su token, en config/.env)."""

    def setUp(self):
        self.texto = (SONDA / 'compose.yaml').read_text(encoding='utf-8')
        self.servicios = servicios(self.texto)

    def test_un_servicio_encerrado(self):
        self.assertEqual(list(self.servicios), ['sonda'])
        lineas = self.servicios['sonda']
        for linea in ('image: ${INVENTARIO_IMAGEN:?falta INVENTARIO_IMAGEN en .env}',
                      'command: ["python", "manage.py", "sonda"]', 'restart: unless-stopped', 'network_mode: host',
                      'cap_drop: [ALL]', 'cap_add: [NET_RAW]', 'read_only: true', 'tmpfs: ["/tmp:size=16m"]',
                      'security_opt: ["no-new-privileges:true"]', 'init: true', 'env_file: [config/.env]',
                      '- ./config:/config:ro'):
            with self.subTest(linea):
                self.assertIn(linea, lineas)
        self.assertRegex(self.texto, r'(?m)^name: sonda$')
        # nada de lo que le daría más que la red: ni privilegios, ni el socket de Docker, ni puertos publicados (no
        # escucha: habla ella con el central), ni otras carpetas de la máquina
        cuerpo = sin_comentarios(self.texto)
        for prohibido in ('privileged', 'docker.sock', 'ports:', 'pid:', 'ipc:', 'devices:', 'SYS_ADMIN', 'NET_ADMIN',
                          'build:', 'depends_on'):
            with self.subTest(prohibido):
                self.assertNotIn(prohibido, cuerpo)
        volumenes = [linea for linea in lineas if linea.startswith('- ') and ':' in linea and '/' in linea]
        self.assertEqual(volumenes, ['- ./config:/config:ro'])

    def test_sin_base_ni_secretos_del_central(self):
        cuerpo = sin_comentarios(self.texto)
        for prohibido in ('INVENTARIO_BD', 'INVENTARIO_CLAVE_CIFRADO', 'SNMP', 'LDAP', 'INVENTARIO_HOSTS', 'postgres'):
            with self.subTest(prohibido):
                self.assertNotIn(prohibido, cuerpo)
        lineas = self.servicios['sonda']
        entorno = lineas[lineas.index('environment:') + 1:lineas.index('volumes:')]
        self.assertEqual(entorno, ['INVENTARIO_MODO: sonda', 'INVENTARIO_SECRET_KEY: aleatoria',
                                   'INVENTARIO_IMAGEN: ${INVENTARIO_IMAGEN}',
                                   'INVENTARIO_IMAGEN_ID: ${INVENTARIO_IMAGEN_ID:-}'])

    def test_los_ejemplos_sin_valores(self):
        """env.ejemplo y config.env.ejemplo: solo los nombres, vacíos (el token lo escribe la administración en la
        sonda; ningún valor que parezca de verdad)."""
        for fichero, nombres in (('env.ejemplo', ['INVENTARIO_IMAGEN', 'INVENTARIO_IMAGEN_ID']),
                                 ('config.env.ejemplo', ['INVENTARIO_SONDA_SERVIDOR', 'INVENTARIO_SONDA_TOKEN',
                                                         'INVENTARIO_SONDA_HUELLA', 'INVENTARIO_SONDA_CA'])):
            with self.subTest(fichero):
                lineas = [linea for linea in sin_comentarios((SONDA / fichero).read_text(encoding='utf-8')).splitlines()
                          if linea.strip()]
                self.assertEqual(lineas, [f'{n}=' for n in nombres])

    def test_el_proxy_la_corta(self):
        """La API de las sondas, en el proxy con su propio tope de peticiones y de tamaño: el de esquema.py."""
        from sondas import esquema
        conf = (PROXY / 'nginx.conf').read_text(encoding='utf-8')
        self.assertIn('limit_req_zone $binary_remote_addr zone=sondas:10m rate=30r/m;', conf)
        bloque = conf.split('location ^~ /sondas/api/ {', 1)[1].split('}', 1)[0]
        directivas = [' '.join(d.split()) for d in sin_comentarios(bloque).split(';') if d.strip()]
        self.assertIn('limit_req zone=sondas burst=30 nodelay', directivas)
        self.assertIn('limit_req_status 429', directivas)
        self.assertIn(f'client_max_body_size {esquema.MAXIMO_COMPRIMIDO // (1024 * 1024)}m', directivas)
        self.assertEqual(esquema.MAXIMO_COMPRIMIDO % (1024 * 1024), 0)


# docker (y lo que no tiene que llamar nunca: NO_EN_LA_SONDA) de mentira: apuntan desde dónde y con qué se les llama
FALSO_SONDA = r"""#!/bin/sh
printf '%s | %s %s\n' "$(pwd)" "$(basename "$0")" "$*" >> "$REGISTRO"
[ "$(basename "$0") $*" != "$FALLA" ] || exit 1
case "$(basename "$0") $*" in
  "docker image inspect --format {{.Id}} "*) [ -z "$ID" ] || echo "$ID" ;;
esac
"""


@unittest.skipUnless(shutil.which('bash'), 'sin bash')
class InstalarLaSonda(SimpleTestCase):
    """docker/sonda/instalar.sh, con un docker de mentira: comprueba que Docker está (si no, lo dice y para, sin
    instalar nada), deja la carpeta (compose.yaml, .env y config/.env) y lanza docker compose pull y up -d. Nada más:
    ni apt, ni systemctl, ni crontab."""
    SERVIDOR = 'https://inventario.example.org'
    HUELLA = 'AB:' * 31 + 'AB'
    IMAGEN = 'registro.example.org/inventario@sha256:' + 'b' * 64
    IMAGEN_ID = 'sha256:' + 'c' * 64
    TOKEN = 'sonda-' + 'x' * 43                 # inventado: tiene la forma, nada más

    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.carpeta, ignore_errors=True)
        self.ficheros = self.carpeta / 'docker-sonda'
        shutil.copytree(SONDA, self.ficheros)
        self.destino = self.carpeta / 'srv' / 'sonda'
        (self.carpeta / 'bin').mkdir()
        for nombre in ('docker', *NO_EN_LA_SONDA):
            falso = self.carpeta / 'bin' / nombre
            falso.write_text(FALSO_SONDA)
            falso.chmod(0o755)
        self.registro = self.carpeta / 'registro'
        self.entorno = {**os.environ, 'PATH': f'{self.carpeta / "bin"}:{os.environ["PATH"]}',
                        'REGISTRO': str(self.registro), 'FALLA': '', 'ID': ''}

    def lanza(self, *opciones, token=None, **entorno):
        self.registro.unlink(missing_ok=True)
        r = subprocess.run([shutil.which('bash'), str(self.ficheros / 'instalar.sh'), '--carpeta', str(self.destino),
                            *opciones], capture_output=True, text=True, env={**self.entorno, **entorno},
                           cwd=self.carpeta, input=(token + '\n') if token is not None else '')
        self.assertNotIn(self.TOKEN, r.stdout + r.stderr)
        for nuevo in self.destino.rglob('*.nuevo') if self.destino.exists() else ():
            self.fail(f'se ha quedado {nuevo}')
        return r

    def primera_vez(self, *mas):
        return self.lanza('--servidor', self.SERVIDOR, '--huella', self.HUELLA, '--imagen', self.IMAGEN,
                          '--imagen-id', self.IMAGEN_ID, *mas, token=self.TOKEN)

    def llamadas(self):
        lineas = self.registro.read_text().splitlines() if self.registro.exists() else []
        return [(linea.split(' | ', 1)[0], linea.split(' | ', 1)[1].strip()) for linea in lineas]

    def ordenes(self):
        return [orden for _, orden in self.llamadas()]

    def lee(self, fichero):
        return [linea for linea in sin_comentarios(fichero.read_text()).splitlines() if linea.strip()]

    def test_no_instala_nada_en_la_maquina(self):
        """Ni en el texto del script ni al lanzarlo: ni paquetes (apt, pip…), ni servicios (systemctl), ni cron
        (crontab), ni herramientas de red (van en la imagen)."""
        texto = sin_comentarios((SONDA / 'instalar.sh').read_text(encoding='utf-8'))
        for orden in NO_EN_LA_SONDA:
            with self.subTest(orden):
                self.assertNotRegex(texto, rf'(?<![\w./-]){re.escape(orden)}(?![\w-])')
        for ruta in ('/etc/systemd', '/etc/cron', '/lib/systemd', '/etc/apt', '/etc/init.d', '.service', '.timer'):
            self.assertNotIn(ruta, texto)
        r = self.primera_vez()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ordenes(), ['docker compose version', 'docker compose pull', 'docker compose up -d'])
        # el pull y el up, desde la carpeta de la sonda (su compose.yaml y su .env)
        self.assertEqual([donde for donde, _ in self.llamadas()][1:], [str(self.destino)] * 2)
        self.assertIn('arranca sola con la máquina', r.stdout)
        self.assertIn('docker compose exec sonda python manage.py sonda --comprobar', r.stdout)

    def test_sin_docker_lo_dice_y_para(self):
        sin = path_sin(self.carpeta / 'sin-docker', 'docker')
        r = self.lanza(PATH=sin)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('Falta Docker en esta máquina', r.stdout)
        self.assertIn('él no instala nada', r.stdout)
        self.assertIn('No se ha cambiado nada.', r.stdout)
        self.assertFalse(self.destino.exists())
        self.assertEqual(self.ordenes(), [])

    def test_sin_el_plugin_compose_lo_dice_y_para(self):
        r = self.lanza(FALLA='docker compose version')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('Falta el plugin compose de Docker', r.stdout)
        self.assertIn('No se ha cambiado nada.', r.stdout)
        self.assertFalse(self.destino.exists())
        self.assertEqual(self.ordenes(), ['docker compose version'])

    def test_la_primera_vez(self):
        r = self.primera_vez()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.destino / 'compose.yaml').read_text(), (SONDA / 'compose.yaml').read_text())
        self.assertEqual(self.lee(self.destino / '.env'), [f'INVENTARIO_IMAGEN={self.IMAGEN}',
                                                           f'INVENTARIO_IMAGEN_ID={self.IMAGEN_ID}'])
        self.assertEqual(self.lee(self.destino / 'config' / '.env'), [
            f'INVENTARIO_SONDA_SERVIDOR={self.SERVIDOR}', f'INVENTARIO_SONDA_TOKEN={self.TOKEN}',
            'INVENTARIO_SONDA_HUELLA=' + 'ab' * 32])
        # el token, solo para root
        self.assertEqual(self.destino.stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.destino / 'config').stat().st_mode & 0o777, 0o700)
        for fichero in ('.env', 'config/.env'):
            self.assertEqual((self.destino / fichero).stat().st_mode & 0o777, 0o600, fichero)
        self.assertEqual((self.destino / 'compose.yaml').stat().st_mode & 0o777, 0o644)

    def test_actualizar_deja_lo_demas(self):
        """Con la imagen nueva y nada más: el token, el servidor y la huella se quedan (no los vuelve a pedir)."""
        self.primera_vez()
        config = (self.destino / 'config' / '.env').read_text()
        nueva, nuevo_id = self.IMAGEN.replace('b' * 64, 'd' * 64), 'sha256:' + 'e' * 64
        r = self.lanza('--imagen', nueva, '--imagen-id', nuevo_id)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.destino / 'config' / '.env').read_text(), config)
        self.assertEqual(self.lee(self.destino / '.env'),
                         [f'INVENTARIO_IMAGEN={nueva}', f'INVENTARIO_IMAGEN_ID={nuevo_id}'])
        self.assertEqual(self.ordenes(), ['docker compose version', 'docker compose pull', 'docker compose up -d'])
        # y desde la propia carpeta (sin copiar compose.yaml sobre sí mismo)
        shutil.copy(self.ficheros / 'instalar.sh', self.destino)
        self.registro.unlink(missing_ok=True)
        r = subprocess.run([shutil.which('bash'), str(self.destino / 'instalar.sh'), '--carpeta', str(self.destino)],
                           capture_output=True, text=True, env=self.entorno, cwd=self.carpeta, input='')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.destino / 'config' / '.env').read_text(), config)

    def test_otro_token(self):
        self.primera_vez()
        otro = 'sonda-' + 'y' * 43
        r = self.lanza('--token', token=otro)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f'INVENTARIO_SONDA_TOKEN={otro}', self.lee(self.destino / 'config' / '.env'))

    def test_con_la_autoridad_en_vez_de_la_huella(self):
        ca = self.carpeta / 'ca.pem'
        ca.write_text('-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n')
        r = self.lanza('--servidor', self.SERVIDOR, '--ca', str(ca), '--imagen', self.IMAGEN, token=self.TOKEN)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.destino / 'config' / 'ca.crt').read_text(), ca.read_text())
        self.assertIn('INVENTARIO_SONDA_CA=/config/ca.crt', self.lee(self.destino / 'config' / '.env'))
        self.assertFalse([linea for linea in self.lee(self.destino / 'config' / '.env') if 'HUELLA' in linea])
        # al actualizar, sigue con ella
        r = self.lanza('--imagen', self.IMAGEN)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('INVENTARIO_SONDA_CA=/config/ca.crt', self.lee(self.destino / 'config' / '.env'))

    def test_lo_que_no_vale_no_cambia_nada(self):
        ca = self.carpeta / 'no-es-un-certificado.pem'
        ca.write_text('hola\n')
        base = {'--servidor': self.SERVIDOR, '--huella': self.HUELLA, '--imagen': self.IMAGEN}
        casos = [
            ({'--servidor': 'http://inventario.example.org'}, self.TOKEN, '--servidor:'),
            ({'--servidor': 'https://inventario.example.org/sondas'}, self.TOKEN, '--servidor:'),
            ({'--servidor': 'https://inventario.example.org;reboot'}, self.TOKEN, '--servidor:'),
            ({'--huella': 'ab' * 31}, self.TOKEN, '--huella:'),
            ({'--huella': None}, self.TOKEN, 'Falta --huella'),
            ({'--ca': str(ca), '--huella': None}, self.TOKEN, 'no es un certificado PEM'),
            ({'--ca': str(ca)}, self.TOKEN, 'O --huella o --ca'),
            ({'--imagen': 'registro.example.org/inventario:latest'}, self.TOKEN, '--imagen:'),
            ({'--imagen-id': 'sha256:corto'}, self.TOKEN, '--imagen-id:'),
            ({}, 'sonda-corto', 'Ese no es un token de sonda'),
            ({}, '', 'Ese no es un token de sonda'),
        ]
        for cambios, token, texto in casos:
            with self.subTest(cambios=cambios, token=token):
                opciones = []
                for clave, valor in {**base, **cambios}.items():
                    if valor is not None:
                        opciones += [clave, valor]
                r = self.lanza(*opciones, token=token)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(texto, r.stdout)
                self.assertIn('No se ha cambiado nada.', r.stdout)
                self.assertFalse(self.destino.exists())
                self.assertEqual(self.ordenes(), ['docker compose version'])
        r = self.lanza('--no-existe')
        self.assertEqual(r.returncode, 1)
        self.assertIn('«--no-existe» no es una opción', r.stdout)

    def test_sin_descargar(self):
        """Con la imagen ya cargada (docker load): no la descarga, comprueba su id y arranca sin ir al registro."""
        imagen = 'registro.example.org/inventario:v1'
        r = self.lanza('--servidor', self.SERVIDOR, '--huella', self.HUELLA, '--imagen', imagen, '--imagen-id',
                       self.IMAGEN_ID, '--sin-descargar', token=self.TOKEN, ID=self.IMAGEN_ID)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ordenes(), ['docker compose version',
                                          f'docker image inspect --format {{{{.Id}}}} {imagen}',
                                          'docker compose up -d --pull never'])
        # otra imagen con ese nombre: no arranca
        r = self.lanza('--imagen', imagen, '--imagen-id', self.IMAGEN_ID, '--sin-descargar', ID='sha256:' + 'f' * 64)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('no es la del central', r.stdout)
        self.assertNotIn('docker compose up -d --pull never', self.ordenes())
        # sin cargar
        r = self.lanza('--imagen', imagen, '--imagen-id', self.IMAGEN_ID, '--sin-descargar', ID='')
        self.assertEqual(r.returncode, 1)
        self.assertIn('cárgala antes con docker load', r.stdout)
        # sin su id (la primera vez), no
        shutil.rmtree(self.destino)
        r = self.lanza('--servidor', self.SERVIDOR, '--huella', self.HUELLA, '--imagen', imagen, '--sin-descargar',
                       token=self.TOKEN, ID=self.IMAGEN_ID)
        self.assertEqual(r.returncode, 1)
        self.assertIn('--imagen-id: con --sin-descargar', r.stdout)
        self.assertFalse(self.destino.exists())


# la imagen de Docker no lleva docker/ (.dockerignore): ahí no hay nada que comprobar
for _nombre, _clase in list(globals().items()):
    if isinstance(_clase, type) and issubclass(_clase, SimpleTestCase) and _clase.__module__ == __name__:
        globals()[_nombre] = unittest.skipUnless(DOCKER.is_dir(), 'sin docker/')(_clase)
