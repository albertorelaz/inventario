"""
El informe de los exámenes de seguridad y su veredicto (docker/seguridad/informe_seguridad.py), con informes pequeños
inventados de cada herramienta (ningún dato de verdad: ficheros del propio repositorio, librerías y fallos de mentira):
- lee el formato de cada una y cuenta lo encontrado por severidad;
- el veredicto: para con algo crítico o alto sin aceptar y con un examen que no se ha ejecutado o ha fallado («no se
  ejecutó», en rojo: nunca verde); no para con lo aceptado (con su motivo) ni con lo que no tiene arreglo publicado;
- resumen.md (una fila por examen) e informe.html (autocontenido: nada de fuera y sin JavaScript).
"""
import contextlib
import importlib.util
import io
import json
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

RAIZ = Path(settings.BASE_DIR)
_spec = importlib.util.spec_from_file_location('informe_seguridad', RAIZ / 'docker' / 'seguridad' / 'informe_seguridad.py')
informe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(informe)

# un informe crudo pequeño de cada herramienta, con su forma de verdad
CRUDOS = {
    'secretos': [],
    'bandit': {'results': [
        {'filename': './app/vistas.py', 'line_number': 12, 'issue_severity': 'LOW', 'issue_confidence': 'HIGH',
         'issue_text': 'Consider possible security implications.', 'test_id': 'B404', 'test_name': 'blacklist'},
        {'filename': './app/sql.py', 'line_number': 30, 'issue_severity': 'MEDIUM', 'issue_confidence': 'LOW',
         'issue_text': 'Possible SQL injection.', 'test_id': 'B608', 'test_name': 'hardcoded_sql_expressions'}]},
    'semgrep': {'results': [{'check_id': 'python.django.security.x.regla-de-prueba', 'path': 'app/vistas.py',
                             'start': {'line': 5}, 'extra': {'severity': 'WARNING', 'message': 'Algo que mirar',
                                                             'metadata': {'owasp': ['A01:2021']}}}], 'errors': []},
    'pip-audit': {'dependencies': [{'name': 'libreria-de-prueba', 'version': '1.0', 'vulns': []}]},
    'osv-scanner': {'results': [{'source': {'path': '/repo/docker/vendor/package-lock.json'}, 'packages': [
        {'package': {'name': 'paquete-de-prueba', 'version': '2.0', 'ecosystem': 'npm'},
         'vulnerabilities': [{'id': 'GHSA-0000-0000-0000', 'summary': 'Un fallo de prueba'}],
         'groups': [{'ids': ['GHSA-0000-0000-0000'], 'aliases': ['CVE-2000-0001'], 'max_severity': '5.3'}]}]}]},
    'guarddog': [{'dependency': 'libreria-de-prueba', 'version': '1.0', 'result': {
        'issues': 1, 'errors': {}, 'results': {'typosquatting': None, 'capability-network-outbound': {'x': 1},
                                               'threat-network-exfiltration': {}}}}],
    'puertas-traseras': {'ficheros': 3, 'puntos': [
        {'fichero': 'app/sondas.py', 'linea': 3, 'donde': '', 'que': 'import subprocess', 'tipo': 'proceso',
         'revisado': True, 'motivo': 'Lanza el ping.'}], 'nuevos': [], 'sobran': []},
    'trivy-config': {'Results': [{'Target': 'Dockerfile', 'Misconfigurations': [
        {'ID': 'DS-0026', 'Title': 'No HEALTHCHECK defined', 'Severity': 'LOW', 'Status': 'FAIL'}]}]},
    'checkov': [{'check_type': 'dockerfile', 'results': {'failed_checks': [
        {'check_id': 'CKV_DOCKER_2', 'check_name': 'Ensure that HEALTHCHECK instructions have been added',
         'file_path': '/Dockerfile', 'file_line_range': [1, 40], 'severity': None}]}},
                {'check_type': 'github_actions', 'results': {'failed_checks': []}}],
    'hadolint': [{'code': 'DL3008', 'level': 'warning', 'file': '/repo/Dockerfile', 'line': 8, 'message': 'Pin'}],
    'shellcheck': {'comments': [{'file': 'docker/x.sh', 'line': 3, 'level': 'info', 'code': 2012, 'message': 'ls'}]},
    'trivy-app': {'Results': [{'Target': '/imagen.tar (debian 13.8)', 'Vulnerabilities': [
        {'VulnerabilityID': 'CVE-2000-1000', 'PkgName': 'libprueba', 'InstalledVersion': '1.0', 'FixedVersion': '',
         'Severity': 'HIGH', 'Title': 'Un fallo sin arreglo'},
        {'VulnerabilityID': 'CVE-2000-1001', 'PkgName': 'libprueba', 'InstalledVersion': '1.0', 'FixedVersion': '',
         'Severity': 'LOW', 'Title': 'Otro'}]}]},
    'trivy-proxy': {'Results': []},
    'trivy-db': {'Results': [{'Target': '/imagen.tar (debian 13.8)', 'Vulnerabilities': None}]},
    'zap': {'@version': '2.17.0', 'site': [{'@name': 'https://proxy', 'alerts': [
        {'pluginid': '10055', 'alert': 'CSP: style-src unsafe-inline', 'riskcode': '2', 'count': '3',
         'desc': '<p>Una explicación</p>', 'instances': [{'uri': 'https://proxy/cuentas/login/'}]}]}]},
}
# lo aceptado en estas pruebas (no el de verdad)
ACEPTADOS = '''
[[aceptado]]
examen = "checkov"
regla = "CKV_DOCKER_2"
motivo = "La salud se comprueba en compose.yaml."

[[aceptado]]
examen = "trivy-config"
regla = "DS-0026"
motivo = "Lo mismo."
'''


class Informe(SimpleTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.carpeta = Path(self._tmp.name)
        self.aceptados = self.carpeta / 'aceptados.toml'
        self.aceptados.write_text(ACEPTADOS, encoding='utf-8')
        for clave, nombre, herramienta, crudo, *_ in informe.EXAMENES:
            self.pon(clave, CRUDOS[clave], crudo)

    def tearDown(self):
        self._tmp.cleanup()

    def pon(self, clave, datos, crudo=None, codigo=0):
        crudo = crudo or next(e[3] for e in informe.EXAMENES if e[0] == clave)
        (self.carpeta / crudo).write_text(json.dumps(datos), encoding='utf-8')
        (self.carpeta / f'{clave}.codigo').write_text(f'{codigo}\n', encoding='utf-8')
        (self.carpeta / f'{clave}.version').write_text(f'{clave} 1.0\n', encoding='utf-8')

    def examenes(self):
        return {e.clave: e for e in informe.lee_todo(self.carpeta, self.aceptados)}

    def test_cada_examen_y_su_herramienta(self):
        """Los de examenes.sh (más las tres imágenes y ZAP), en el mismo orden que en el pipeline."""
        examenes_sh = (RAIZ / 'docker' / 'seguridad' / 'examenes.sh').read_text(encoding='utf-8')
        del_codigo = re.search(r'(?m)^EXAMENES="([^"]+)"$', examenes_sh).group(1).split()
        claves = [e[0] for e in informe.EXAMENES]
        self.assertEqual(sorted(claves), sorted(del_codigo + ['trivy-app', 'trivy-proxy', 'trivy-db', 'zap']))
        self.assertEqual(set(informe.LECTORES), set(claves))
        for clave, nombre, herramienta, crudo, que_hace, buenos in informe.EXAMENES:
            self.assertTrue(que_hace.endswith('.') and len(que_hace) > 40, clave)

    def test_lee_cada_herramienta(self):
        e = self.examenes()
        self.assertTrue(all(x.ejecutado for x in e.values()), {k: x.problema for k, x in e.items()})
        cuenta = {k: tuple(x.cuenta(s) for s in informe.SEVERIDADES) for k, x in e.items()}
        self.assertEqual(cuenta['bandit'], (0, 0, 1, 1, 0))
        self.assertEqual(cuenta['semgrep'], (0, 0, 1, 0, 0))
        self.assertEqual(cuenta['osv-scanner'], (0, 0, 1, 0, 0))              # CVSS 5.3: media
        self.assertEqual(cuenta['guarddog'], (0, 0, 0, 0, 1))                 # solo lo que puede hacer
        self.assertEqual(cuenta['hadolint'], (0, 0, 1, 0, 0))
        self.assertEqual(cuenta['shellcheck'], (0, 0, 0, 1, 0))
        self.assertEqual(cuenta['zap'], (0, 0, 1, 0, 0))
        self.assertEqual(cuenta['puertas-traseras'], (0, 0, 0, 0, 1))
        self.assertEqual(e['puertas-traseras'].nota, '1 puntos revisados y justificados en 3 ficheros.')
        self.assertEqual((e['bandit'].hallazgos[0].fichero, e['bandit'].hallazgos[0].linea), ('app/sql.py', 30))
        self.assertEqual(e['hadolint'].hallazgos[0].fichero, 'Dockerfile')
        # lo aceptado, con su motivo; en las imágenes, lo que no tiene arreglo
        self.assertEqual(e['checkov'].aceptados[0].aceptado, 'La salud se comprueba en compose.yaml.')
        app = e['trivy-app']
        self.assertTrue(app.bien)
        self.assertIn('Sin arreglo publicado', app.hallazgos[0].aceptado)
        self.assertEqual(app.nota, '1 críticas o altas sin arreglo publicado todavía.')
        self.assertTrue(all(x.bien for x in e.values()))

    def test_cuenta_todo_y_dice_lo_que_no_ha_mirado(self):
        """El resumen cuadra con el informe crudo: las informativas también se cuentan (si hay), osv-scanner no se
        inventa hallazgos con los paquetes que lista sin fallos, y la nota dice lo que cada herramienta se ha saltado
        (un examen en verde no dice nada de lo que no ha mirado)."""
        osv = json.loads(json.dumps(CRUDOS['osv-scanner']))
        osv['results'][0]['packages'].append({'package': {'name': 'sin-fallos', 'version': '1.0', 'ecosystem': 'npm'},
                                              'licenses': ['MIT']})                    # sin vulnerabilities ni groups
        self.pon('osv-scanner', osv)
        (self.carpeta / 'osv-scanner.log').write_text(
            'Scanned /repo/docker/vendor/package-lock.json file and found 3 packages\n'
            'Package npm/paquete-ignorado/1.0.0 has been filtered out because: Solo para construir.\n'
            'Filtered 1 ignored package/s from the scan.\n', encoding='utf-8')
        semgrep = dict(CRUDOS['semgrep'], errors=[
            {'type': ['PartialParsing', [{'path': 'app/templates/a.html'}]], 'path': 'app/templates/a.html'},
            {'type': ['PartialParsing', [{'path': 'Dockerfile'}]], 'path': 'Dockerfile'},
            {'type': 'Timeout', 'rule_id': 'python.x.regla-lenta', 'path': 'app/reglas.py'},
            {'type': 'Syntax error', 'path': 'app/templates/b.html'}])
        self.pon('semgrep', semgrep)
        self.pon('guarddog', [
            {'dependency': 'libreria-de-prueba', 'version': '1.0', 'result': {'errors': {
                'download-package': 'archive parser anomaly'}}},
            {'dependency': 'otra-de-prueba', 'version': '2.0', 'result': {'results': {}, 'errors': {
                'potentially_compromised_email_domain': 'failed to run rule: Connection refused'}}}])
        self.pon('pip-audit', {'dependencies': [{'name': 'local', 'skip_reason': 'no está en PyPI'}]})
        trivy = json.loads(json.dumps(CRUDOS['trivy-app']))
        trivy['Results'][0]['Vulnerabilities'].append(
            {'VulnerabilityID': 'CVE-2000-1002', 'PkgName': 'libprueba', 'InstalledVersion': '1.0', 'FixedVersion': '',
             'Severity': 'UNKNOWN', 'Title': 'Aún sin severidad'})
        self.pon('trivy-app', trivy)
        e = self.examenes()
        self.assertEqual([h.paquete for h in e['osv-scanner'].hallazgos], ['paquete-de-prueba'])
        self.assertEqual(e['osv-scanner'].nota, 'No mira 1 paquete (docker/seguridad/osv-scanner.toml): '
                                                'npm/paquete-ignorado/1.0.0, «Solo para construir».')
        self.assertIn('2 ficheros leídos solo en parte (1 de ellos, plantillas HTML', e['semgrep'].nota)
        self.assertIn('1 regla agotó el tiempo sin acabar de mirar un fichero: regla-lenta en app/reglas.py.',
                      e['semgrep'].nota)
        self.assertIn('1 error al leer: Syntax error en app/templates/b.html.', e['semgrep'].nota)
        self.assertIn('No ha podido revisar 1 librería: libreria-de-prueba 1.0.', e['guarddog'].nota)
        self.assertIn('1 regla sin pasar a alguna librería', e['guarddog'].nota)
        self.assertEqual(e['pip-audit'].nota, '1 librería sin mirar: local (no está en PyPI).')
        self.assertEqual(e['bandit'].nota, '')                      # sin nada que decir, sin nota
        self.assertEqual(e['trivy-app'].nota, '1 críticas o altas sin arreglo publicado todavía. 1 sin severidad '
                                              'asignada todavía (UNKNOWN: cuentan como informativas).')
        # el total del resumen, el del informe crudo: 1 alta aceptada (sin arreglo) + 1 baja + 1 informativa
        self.assertEqual(informe.resultado_texto(e['trivy-app']),
                         ('✅', '0 críticas · 0 altas · 0 medias · 1 baja · 1 informativa'))
        self.assertEqual(informe.resultado_texto(e['bandit'])[1], '0 críticas · 0 altas · 1 media · 1 baja')
        # checkov sin nada de github_actions (se ha saltado el pipeline entero): se dice, pero no para
        self.assertEqual(e['checkov'].nota, '')
        self.pon('checkov', CRUDOS['checkov'][:1])
        checkov = self.examenes()['checkov']
        self.assertIn('No ha mirado el pipeline (.github/workflows)', checkov.nota)
        self.assertTrue(checkov.bien)
        # y la nota sale en resumen.md
        informe.main(['--carpeta', str(self.carpeta), '--aceptados', str(self.aceptados)])
        resumen = (self.carpeta / 'resumen.md').read_text(encoding='utf-8')
        self.assertIn('npm/paquete-ignorado/1.0.0', resumen)
        self.assertIn('1 informativa (1 críticas o altas sin arreglo', resumen)

    def test_lo_que_para(self):
        # un secreto, una librería con un fallo y una amenaza de guarddog: críticas y altas sin aceptar
        self.pon('secretos', [{'RuleID': 'generic-api-key', 'Description': 'Clave', 'File': 'app/x.py',
                               'StartLine': 3, 'Commit': '0123456789abcdef'}])
        self.pon('pip-audit', {'dependencies': [{'name': 'libreria-de-prueba', 'version': '1.0', 'vulns': [
            {'id': 'PYSEC-2000-1', 'fix_versions': ['1.1'], 'description': 'Un fallo de prueba'}]}]}, codigo=1)
        self.pon('guarddog', [{'dependency': 'otra-de-prueba', 'version': '0.1', 'result': {
            'results': {'threat-network-exfiltration': {'setup.py:3': 'envía datos'}}}}])
        # en una imagen, uno alto que ya tiene arreglo
        self.pon('trivy-proxy', {'Results': [{'Target': 'imagen', 'Vulnerabilities': [
            {'VulnerabilityID': 'CVE-2000-2000', 'PkgName': 'libssl', 'InstalledVersion': '1', 'FixedVersion': '2',
             'Severity': 'CRITICAL', 'Title': 'Con arreglo'}]}]})
        e = self.examenes()
        for clave, severidad in (('secretos', 'critica'), ('pip-audit', 'alta'), ('guarddog', 'alta'),
                                 ('trivy-proxy', 'critica')):
            with self.subTest(clave):
                self.assertFalse(e[clave].bien)
                self.assertEqual([h.severidad for h in e[clave].bloqueantes], [severidad])
        self.assertEqual(e['pip-audit'].bloqueantes[0].arreglo, '1.1')
        # aceptándolo, ya no para
        self.aceptados.write_text(ACEPTADOS + '\n[[aceptado]]\nexamen = "pip-audit"\nregla = "PYSEC-2000-1"\n'
                                  'paquete = "libreria-*"\nmotivo = "No se usa esa parte."\n', encoding='utf-8')
        self.assertTrue(self.examenes()['pip-audit'].bien)

    def test_un_examen_que_no_se_ejecuta_nunca_sale_en_verde(self):
        (self.carpeta / 'zap.codigo').unlink()                                       # no corrió
        self.pon('osv-scanner', {}, codigo=127)                                     # la herramienta falló
        (self.carpeta / 'osv-scanner.log').write_text('algo\nopen x: no such file or directory\n')
        (self.carpeta / 'semgrep.json').write_text('{roto')                         # informe que no se lee
        self.pon('checkov', {'otra': 'forma'})                                       # forma que no se espera
        (self.carpeta / 'checkov.json').write_text('"texto"')
        e = self.examenes()
        for clave in ('zap', 'osv-scanner', 'semgrep', 'checkov'):
            with self.subTest(clave):
                self.assertFalse(e[clave].ejecutado)
                self.assertFalse(e[clave].bien)
                self.assertEqual(informe.resultado_texto(e[clave]), ('❌', 'NO SE EJECUTÓ'))
        self.assertIn('no such file or directory', e['osv-scanner'].problema)
        self.assertIn('código 127', e['osv-scanner'].problema)

    def test_resumen_e_informe(self):
        self.pon('secretos', [{'RuleID': 'regla<script>', 'Description': '<b>x</b>', 'File': 'a.py', 'StartLine': 1}])
        (self.carpeta / 'trivy-app.imagen').write_text('inventario:pipeline sha256:' + 'a' * 64 + '\n')
        codigo = informe.main(['--carpeta', str(self.carpeta), '--aceptados', str(self.aceptados),
                               '--commit', '0123456789abcdef0123', '--rama', 'prueba', '--con-cambios'])
        self.assertEqual(codigo, 1)
        resumen = (self.carpeta / 'resumen.md').read_text(encoding='utf-8')
        self.assertIn('❌ NO se puede publicar', resumen)
        self.assertIn('`0123456789ab` con cambios sin commit (rama `prueba`)', resumen)
        self.assertIn('sha256:' + 'a' * 64, resumen)
        filas = [linea for linea in resumen.splitlines() if linea.startswith('| ✅') or linea.startswith('| ❌')]
        self.assertEqual(len(filas), len(informe.EXAMENES))
        self.assertIn('| ✅ | Configuración de imágenes y pipeline | checkov 1.0 |', resumen)
        self.assertIn('1 × La salud se comprueba en compose.yaml.', resumen)
        html = (self.carpeta / 'informe.html').read_text(encoding='utf-8')
        # autocontenido: sin JavaScript ni nada de fuera, y lo de las herramientas, escapado
        self.assertNotIn('<script', html.lower())
        self.assertFalse(re.search(r'(src|href)="(https?:)?//', html))
        self.assertNotIn('@import', html)
        self.assertIn('regla&lt;script&gt;', html)
        self.assertIn('&lt;b&gt;x&lt;/b&gt;', html)
        self.assertIn('@media print', html)
        for _, nombre, *_ in informe.EXAMENES:
            self.assertIn(nombre, html)
        veredicto = json.loads((self.carpeta / 'veredicto.json').read_text(encoding='utf-8'))
        self.assertFalse(veredicto['publicable'])
        # todo en verde: sale con 0
        self.pon('secretos', [])
        self.assertEqual(informe.main(['--carpeta', str(self.carpeta), '--aceptados', str(self.aceptados)]), 0)
        self.assertIn('✅ se puede publicar', (self.carpeta / 'resumen.md').read_text(encoding='utf-8'))

    def test_el_panel(self):
        """Arriba del informe, antes de la tabla: las cifras, una tarjeta por examen (verde o roja, con su enlace al
        detalle) agrupadas por lo que miran, y una barra por imagen con lo que no tiene arreglo."""
        e = self.examenes()
        lista = list(e.values())
        html = informe.informe_html(lista, informe.datos_de_la_ejecucion(self.carpeta, 'abc', 'prueba'))
        self.assertLess(html.index('<h2>De un vistazo</h2>'), html.index('<h2>Resumen</h2>'))
        panel = informe.panel_html(lista)
        self.assertIn(f'<b>{len(lista)} de {len(lista)}</b><span>exámenes en verde</span>', panel)
        self.assertIn('<div class="cifra bien"><b>0</b><span>críticos o altos sin aceptar', panel)
        for clave, *_ in informe.EXAMENES:
            with self.subTest(clave):
                self.assertEqual(panel.count(f'<a class="tarjeta bien" href="#{clave}">'), 1)
        for titulo, _ in informe.GRUPOS:
            self.assertIn(f'<h3>{titulo}</h3>', panel)
        self.assertNotIn('<h3>Otros</h3>', panel)
        # la imagen de la aplicación: el alto sin arreglo (aceptado, en la barra) y el bajo (sin aceptar, en su número)
        app = panel.split('href="#trivy-app">', 1)[1].split('</a>', 1)[0]
        self.assertIn('2 vulnerabilidades conocidas: 1 alta y 1 baja.', app)
        self.assertIn('La crítica o alta no tiene arreglo publicado todavía: se vigila.', app)
        self.assertEqual(app.count('<span class="alta" style="width:'), 1)
        self.assertIn('<span class="chip baja" title="1 baja sin aceptar">1</span>', app)
        self.assertIn('Ninguna vulnerabilidad conocida.', panel.split('href="#trivy-proxy">', 1)[1])
        # un secreto: su tarjeta en rojo, y las cifras lo dicen; un examen que no corrió, también en rojo
        self.pon('secretos', [{'RuleID': 'generic-api-key', 'Description': 'Clave', 'File': 'app/x.py',
                               'StartLine': 3}])
        (self.carpeta / 'zap.codigo').unlink()
        panel = informe.panel_html(list(self.examenes().values()))
        self.assertIn(f'<b>{len(lista) - 2} de {len(lista)}</b>', panel)
        self.assertIn('<div class="cifra mal"><b>1</b><span>críticos o altos sin aceptar', panel)
        self.assertIn('<a class="tarjeta mal" href="#secretos">', panel)
        self.assertIn('<span class="chip critica" title="1 crítica sin aceptar">1</span>', panel)
        zap = panel.split('<a class="tarjeta mal" href="#zap">', 1)[1].split('</a>', 1)[0]
        self.assertIn('NO SE EJECUTÓ', zap)

    def test_solo_algunos_examenes(self):
        """--solo (el examen de cada mes de las imágenes publicadas): solo esos salen y cuentan; los demás, aunque no
        estén o estén mal, no paran. Uno de esos que no se ejecuta, sí. Un examen que no existe es un error."""
        for clave, *_ in informe.EXAMENES:
            if not clave.startswith('trivy-') or clave == 'trivy-config':
                (self.carpeta / f'{clave}.codigo').unlink()
        self.pon('trivy-app', {'Results': []})
        solo = ['--carpeta', str(self.carpeta), '--aceptados', str(self.aceptados), '--solo',
                'trivy-app,trivy-proxy,trivy-db']
        self.assertEqual(informe.main(solo), 0)
        resumen = (self.carpeta / 'resumen.md').read_text(encoding='utf-8')
        self.assertIn('✅ se puede publicar', resumen)
        self.assertIn('- Solo estos exámenes: Imagen de la aplicación, Imagen del proxy, Imagen de la base de datos', resumen)
        filas = [linea for linea in resumen.splitlines() if linea.startswith('| ✅') or linea.startswith('| ❌')]
        self.assertEqual(len(filas), 3)
        self.assertNotIn('gitleaks', resumen)
        self.assertIn('Solo estos exámenes', (self.carpeta / 'informe.html').read_text(encoding='utf-8'))
        veredicto = json.loads((self.carpeta / 'veredicto.json').read_text(encoding='utf-8'))
        self.assertEqual([e['clave'] for e in veredicto['examenes']], ['trivy-app', 'trivy-proxy', 'trivy-db'])
        # sin --solo, los que no se han ejecutado paran
        self.assertEqual(informe.main(solo[:-2]), 1)
        # uno de los pedidos que no se ha ejecutado, también
        (self.carpeta / 'trivy-db.codigo').unlink()
        self.assertEqual(informe.main(solo), 1)
        for malo in ('trivy-app,no-existe', ',', ''):
            with self.subTest(malo), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                informe.main(solo[:-1] + [malo])

    def test_los_aceptados_de_verdad_llevan_motivo(self):
        lista = informe.aceptados()
        self.assertTrue(lista)
        claves = {e[0] for e in informe.EXAMENES}
        for a in lista:
            self.assertIn(a['examen'], claves)
            self.assertGreater(len(a['motivo']), 20)
