"""
El informe de los exámenes de seguridad y el «Veredicto de seguridad» del pipeline.

Lee los informes crudos que deja docker/seguridad/examenes.sh en una carpeta (informes/seguridad: <examen>.json,
.codigo, .version...) y escribe ahí:
- resumen.md: una tabla con una fila por examen (qué hace, con qué herramienta y versión, qué ha encontrado, ✅ o ❌,
  lo aceptado con su motivo y lo que la herramienta no ha llegado a mirar: ficheros que no ha podido leer, paquetes
  que no mira, librerías que no ha podido revisar), con la fecha, el commit y la huella de las imágenes. En GitHub va
  al resumen de cada ejecución; en el PC, pipeline.sh la escribe al final.
- informe.html: arriba, un panel para verlo de un vistazo (cuántos exámenes en verde, lo encontrado por severidad y una
  tarjeta por examen, agrupados por lo que miran, con una barra por imagen); luego la misma tabla y el detalle de cada
  hallazgo. Un solo fichero, sin nada de fuera y sin JavaScript: se abre en cualquier navegador y se imprime.
- veredicto.json: lo mismo, para máquinas.
Sale con 1 si hay algo que impide publicar: un hallazgo de severidad crítica o alta que no esté aceptado (en
docker/seguridad/aceptados.toml, con su motivo), o un examen que no se ha ejecutado o ha fallado. Un examen que no
corrió sale «no se ejecutó», en rojo: nunca en verde. Con --solo, solo cuentan (y salen) los exámenes que se le dicen:
el pipeline lo usa el día 1 de cada mes para los de las imágenes publicadas (trivy-app,trivy-proxy,trivy-db).

Solo la biblioteca estándar de Python (3.11 o más nuevo): no instala nada.
    python3 docker/seguridad/informe_seguridad.py [--carpeta informes/seguridad] [--commit X] [--rama Y] [--solo A,B]
"""
import argparse
import datetime
import fnmatch
import html
import json
import os
import re
import sys
import tomllib
import zoneinfo
from dataclasses import asdict, dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
ACEPTADOS = Path(__file__).resolve().parent / 'aceptados.toml'
SEVERIDADES = ('critica', 'alta', 'media', 'baja', 'info')
NOMBRE_SEVERIDAD = {'critica': 'crítica', 'alta': 'alta', 'media': 'media', 'baja': 'baja', 'info': 'informativa'}
BLOQUEAN = ('critica', 'alta')
MAXIMO_DETALLE = 80          # hallazgos por examen en el detalle del HTML (los demás, en el informe crudo)
SIN_ARREGLO = 'Sin arreglo publicado todavía: no hay versión que lo corrija (se revisa en cada ejecución).'


@dataclass
class Hallazgo:
    regla: str
    titulo: str
    severidad: str
    fichero: str = ''
    linea: int = 0
    paquete: str = ''
    version: str = ''
    arreglo: str = ''               # la versión que lo arregla (librerías e imágenes)
    explicacion: str = ''           # qué significa, en una frase
    aceptado: str = ''              # el motivo, si está aceptado
    bloquea: bool = False

    @property
    def donde(self):
        if self.fichero:
            return f'{self.fichero}:{self.linea}' if self.linea else self.fichero
        if self.paquete:
            return f'{self.paquete} {self.version}'.strip()
        return ''


@dataclass
class Examen:
    clave: str
    nombre: str
    herramienta: str
    que_hace: str
    crudo: str                      # el informe crudo (en la carpeta)
    codigos_buenos: tuple = (0,)    # los códigos de salida con los que la herramienta ha hecho su trabajo
    version: str = ''
    ejecutado: bool = False
    problema: str = ''              # por qué no se ha ejecutado
    hallazgos: list = field(default_factory=list)
    nota: str = ''                  # lo que conviene saber de su resultado (p. ej. cuántos sin arreglo)

    def cuenta(self, severidad, aceptados=False):
        return sum(1 for h in self.hallazgos if h.severidad == severidad and bool(h.aceptado) == aceptados)

    @property
    def aceptados(self):
        return [h for h in self.hallazgos if h.aceptado]

    @property
    def bloqueantes(self):
        return [h for h in self.hallazgos if h.bloquea]

    @property
    def bien(self):
        return self.ejecutado and not self.bloqueantes


# ------------------------------------------------------------------------------------------- los exámenes, en orden
EXAMENES = [
    ('secretos', 'Secretos en el código', 'gitleaks', 'secretos.json',
     'Busca contraseñas, claves y tokens guardados por error en el código, en toda su historia (también en lo que ya '
     'se borró).', (0,)),
    ('bandit', 'Código Python inseguro', 'bandit', 'bandit.json',
     'Revisa el código de la aplicación en busca de prácticas inseguras conocidas: contraseñas escritas en el código, '
     'órdenes del sistema mal construidas, cifrados débiles, ficheros temporales inseguros...', (0,)),
    ('semgrep', 'Reglas de seguridad (OWASP Top 10)', 'semgrep', 'semgrep.json',
     'Compara el código con cientos de reglas de seguridad de Python, Django, el OWASP Top 10 (los diez riesgos más '
     'comunes de las aplicaciones web) y de secretos.', (0,)),
    ('pip-audit', 'Librerías con fallos conocidos', 'pip-audit', 'pip-audit.json',
     'Comprueba que ninguna de las librerías de Python que lleva la aplicación tiene un fallo de seguridad publicado '
     '(base de datos de PyPI).', (0, 1)),
    ('osv-scanner', 'Librerías con fallos conocidos (OSV)', 'osv-scanner', 'osv-scanner.json',
     'Lo mismo con la base de datos de fallos OSV de Google, y también las librerías web (Tabler, htmx) y las de las '
     'pruebas.', (0, 1)),
    ('guarddog', 'Librerías maliciosas', 'guarddog', 'guarddog.json',
     'Busca señales de código malicioso en cada librería de Python (las de la aplicación y las de las pruebas): '
     'instaladores que descargan o ejecutan cosas, código ofuscado, envío de datos fuera...', (0,)),
    ('puertas-traseras', 'Puertas traseras', 'prueba propia (ast)', 'puertas-traseras.json',
     'Lista todos los sitios del código que pueden conectarse a la red, lanzar programas o ejecutar código, y '
     'comprueba que cada uno está revisado y justificado en una lista: uno nuevo para el pipeline.', (0, 1)),
    ('trivy-config', 'Configuración de las imágenes', 'Trivy (config)', 'trivy-config.json',
     'Revisa los Dockerfile (las recetas de las imágenes) en busca de configuraciones inseguras.', (0,)),
    ('checkov', 'Configuración de imágenes y pipeline', 'checkov', 'checkov.json',
     'Revisa los Dockerfile y el pipeline de GitHub con las buenas prácticas de seguridad (CIS).', (0,)),
    ('hadolint', 'Buenas prácticas de los Dockerfile', 'hadolint', 'hadolint.json',
     'Revisa cómo se construyen las imágenes con las buenas prácticas de Docker.', (0,)),
    ('shellcheck', 'Scripts del servidor', 'shellcheck', 'shellcheck.json',
     'Revisa los scripts de instalación, actualización y copias en busca de errores que harían que fallen o que '
     'hagan otra cosa de la que dicen.', (0, 1)),
    ('trivy-app', 'Imagen de la aplicación', 'Trivy (imagen)', 'trivy-app.json',
     'Busca fallos de seguridad conocidos en todo lo que lleva la imagen de la aplicación: el sistema (Debian) y las '
     'librerías.', (0,)),
    ('trivy-proxy', 'Imagen del proxy', 'Trivy (imagen)', 'trivy-proxy.json',
     'Lo mismo en la imagen del proxy (nginx, el que da el HTTPS).', (0,)),
    ('trivy-db', 'Imagen de la base de datos', 'Trivy (imagen)', 'trivy-db.json',
     'Lo mismo en la imagen de la base de datos (PostgreSQL).', (0,)),
    ('zap', 'Examen dinámico de la web', 'OWASP ZAP (baseline)', 'zap.json',
     'Arranca la aplicación como en producción (sin modo de depuración, detrás del proxy con HTTPS) y la recorre como '
     'lo haría un atacante, sin atacarla: cabeceras de seguridad, cookies, cifrado, errores e información de más.',
     (0, 1, 2)),
]
# los exámenes por lo que miran, para el panel de informe.html (uno que no esté aquí sale en «Otros»)
GRUPOS = [
    ('El código', ('secretos', 'bandit', 'semgrep', 'puertas-traseras')),
    ('Las librerías', ('pip-audit', 'osv-scanner', 'guarddog')),
    ('La configuración', ('trivy-config', 'checkov', 'hadolint', 'shellcheck')),
    ('Las imágenes', ('trivy-app', 'trivy-proxy', 'trivy-db')),
    ('La web en marcha', ('zap',)),
]
IMAGENES = ('trivy-app', 'trivy-proxy', 'trivy-db')


def _sev_numero(texto):
    """Una puntuación CVSS (o un nivel escrito) → severidad."""
    texto = str(texto or '').strip().lower()
    try:
        n = float(texto)
    except ValueError:
        return {'critical': 'critica', 'high': 'alta', 'moderate': 'media', 'medium': 'media', 'low': 'baja'}.get(
            texto, '')
    return 'critica' if n >= 9 else 'alta' if n >= 7 else 'media' if n >= 4 else 'baja' if n > 0 else 'info'


def _corta(texto, n=300):
    texto = ' '.join(str(texto or '').split())
    return texto if len(texto) <= n else texto[:n - 1] + '…'


def _sin_repo(ruta):
    ruta = str(ruta or '')
    for prefijo in ('/repo/', './'):
        if ruta.startswith(prefijo):
            ruta = ruta[len(prefijo):]
    return ruta


# ------------------------------------------------------------------------------------------------- lectores
def lee_gitleaks(datos):
    return [Hallazgo(f.get('RuleID', ''), f.get('Description', 'Secreto'), 'critica', f.get('File', ''),
                     f.get('StartLine', 0), explicacion=f'En el commit {str(f.get("Commit", ""))[:10]}: un secreto '
                     'guardado en el código lo ve cualquiera con acceso al repositorio; hay que cambiarlo y sacarlo.')
            for f in datos or []]


def lee_bandit(datos):
    sev = {'HIGH': 'alta', 'MEDIUM': 'media', 'LOW': 'baja'}
    return [Hallazgo(f'{r["test_id"]} {r.get("test_name", "")}'.strip(), _corta(r.get('issue_text'), 160),
                     sev.get(r.get('issue_severity'), 'baja'), _sin_repo(r.get('filename')), r.get('line_number', 0),
                     explicacion=f'Confianza {r.get("issue_confidence", "?").lower()}. {r.get("more_info", "")}')
            for r in datos.get('results', [])]


def lee_semgrep(datos):
    sev = {'CRITICAL': 'critica', 'ERROR': 'alta', 'HIGH': 'alta', 'WARNING': 'media', 'MEDIUM': 'media',
           'INFO': 'baja', 'LOW': 'baja'}
    salida = []
    for r in datos.get('results', []):
        extra = r.get('extra', {})
        regla = r.get('check_id', '').rsplit('.', 1)[-1]
        salida.append(Hallazgo(regla, _corta(extra.get('message'), 200), sev.get(extra.get('severity'), 'media'),
                               _sin_repo(r.get('path')), r.get('start', {}).get('line', 0),
                               explicacion=_corta(', '.join(extra.get('metadata', {}).get('owasp', []) or []), 200)))
    return salida


def lee_pip_audit(datos):
    salida = []
    for dep in datos.get('dependencies', []):
        for v in dep.get('vulns', []):
            salida.append(Hallazgo(v.get('id', ''), _corta(v.get('description') or v.get('id'), 200), 'alta',
                                   paquete=dep.get('name', ''), version=dep.get('version', ''),
                                   arreglo=', '.join(v.get('fix_versions', [])),
                                   explicacion='Un fallo publicado en una librería que lleva la imagen: se arregla '
                                               'subiendo a la versión que lo corrige.'))
    return salida


def lee_osv(datos):
    salida = []
    for resultado in datos.get('results', []):
        origen = _sin_repo(resultado.get('source', {}).get('path', ''))
        for paquete in resultado.get('packages', []):
            p = paquete.get('package', {})
            vulns = {v.get('id'): v for v in paquete.get('vulnerabilities') or []}
            if not vulns and not paquete.get('groups'):
                # osv-scanner también lista los paquetes sin fallos (con --licenses, por ejemplo): no son hallazgos
                continue
            for grupo in paquete.get('groups') or [{'ids': list(vulns)}]:
                ids = grupo.get('ids') or []
                primera = vulns.get(ids[0], {}) if ids else {}
                severidad = (_sev_numero(grupo.get('max_severity'))
                             or _sev_numero(primera.get('database_specific', {}).get('severity')) or 'alta')
                salida.append(Hallazgo(ids[0] if ids else '?', _corta(primera.get('summary') or primera.get('details'),
                                                                     200), severidad, origen,
                                       paquete=p.get('name', ''), version=p.get('version', ''),
                                       explicacion=f'{p.get("ecosystem", "")}: ' + ', '.join(grupo.get('aliases', [])
                                                                                            or ids)))
    return salida


def lee_guarddog(datos):
    """threat-*: señales de código malicioso (alta); las de los datos del paquete (typosquatting, el repositorio no
    coincide...): media; capability-*: lo que la librería puede hacer (red, procesos...), una línea informativa por
    librería; un error de guarddog: media si no ha podido ni descargarla, informativa si es una regla suelta."""
    salida = []
    for dep in datos or []:
        resultado = dep.get('result', {}) or {}
        paquete, version = dep.get('dependency', ''), dep.get('version', '')
        capacidades = []
        for regla, encontrado in (resultado.get('results') or {}).items():
            if not encontrado:
                continue
            if regla.startswith('capability-'):
                capacidades.append(regla.removeprefix('capability-'))
                continue
            amenaza = regla.startswith('threat-')
            salida.append(Hallazgo(regla, _corta(encontrado if isinstance(encontrado, str)
                                                 else json.dumps(encontrado, ensure_ascii=False), 200),
                                   'alta' if amenaza else 'media', paquete=paquete, version=version,
                                   explicacion='Una señal de posible código malicioso: hay que revisar esa versión '
                                               'antes de usarla.' if amenaza else
                                               'Algo raro en los datos del paquete (no es código malicioso por sí '
                                               'solo): hay que mirarlo.'))
        if capacidades:
            salida.append(Hallazgo('capacidades', ', '.join(sorted(capacidades)), 'info', paquete=paquete,
                                   version=version, explicacion='Lo que el código de la librería puede hacer (no es '
                                                                'un fallo: lo normal en una librería de su tipo).'))
        for regla, error in (resultado.get('errors') or {}).items():
            descarga = regla == 'download-package'
            salida.append(Hallazgo(f'no se pudo revisar ({regla})', _corta(error, 200), 'media' if descarga else 'info',
                                   paquete=paquete, version=version,
                                   explicacion='guarddog no ha podido revisar esta librería.' if descarga else
                                   'guarddog no ha podido pasarle esta regla (necesita consultar servicios de fuera).'))
    return salida


def lee_puertas_traseras(datos):
    salida = []
    nuevos = {(p['fichero'], p['linea'], p['que']) for p in datos.get('nuevos', [])}
    for p in datos.get('puntos', []):
        nuevo = (p['fichero'], p['linea'], p['que']) in nuevos
        salida.append(Hallazgo(f'{p["tipo"]}: {p["que"]}', 'Sin revisar: no está en la lista' if nuevo
                               else 'Revisado', 'alta' if nuevo else 'info', p['fichero'], p['linea'],
                               explicacion=(p.get('motivo') or '') if not nuevo else
                               'Hay que revisarlo y apuntarlo, con su motivo, en docker/seguridad/puertas-traseras.toml '
                               '(o quitarlo del código).'))
    for p in datos.get('sobran', []):
        salida.append(Hallazgo(f'ya no está: {p["que"]}', 'En la lista, pero ya no en el código', 'baja', p['fichero'],
                               explicacion='Hay que quitarlo de la lista revisada.'))
    return salida


def lee_trivy_config(datos):
    sev = {'CRITICAL': 'critica', 'HIGH': 'alta', 'MEDIUM': 'media', 'LOW': 'baja', 'UNKNOWN': 'info'}
    salida = []
    for r in datos.get('Results', []) or []:
        for m in r.get('Misconfigurations', []) or []:
            if m.get('Status', 'FAIL') != 'FAIL':
                continue
            salida.append(Hallazgo(m.get('ID') or m.get('AVDID', ''), m.get('Title', ''), sev.get(m.get('Severity'),
                                                                                                    'media'),
                                   _sin_repo(r.get('Target')), (m.get('CauseMetadata') or {}).get('StartLine', 0),
                                   explicacion=_corta(m.get('Description'), 250)))
    return salida


def lee_checkov(datos):
    salida = []
    for informe in datos if isinstance(datos, list) else [datos]:
        for c in (informe.get('results') or {}).get('failed_checks', []):
            rango = c.get('file_line_range') or [0]
            salida.append(Hallazgo(c.get('check_id', ''), c.get('check_name', ''),
                                   _sev_numero(c.get('severity')) or 'alta', _sin_repo(c.get('file_path', '').lstrip('/')),
                                   rango[0], explicacion=f'{informe.get("check_type", "")}. {c.get("guideline") or ""}'))
    return salida


def lee_hadolint(datos):
    sev = {'error': 'alta', 'warning': 'media', 'info': 'baja', 'style': 'baja'}
    return [Hallazgo(h.get('code', ''), h.get('message', ''), sev.get(h.get('level'), 'baja'),
                     _sin_repo(h.get('file')), h.get('line', 0),
                     explicacion=f'https://github.com/hadolint/hadolint/wiki/{h.get("code", "")}')
            for h in datos or []]


def lee_shellcheck(datos):
    sev = {'error': 'alta', 'warning': 'media', 'info': 'baja', 'style': 'baja'}
    comentarios = datos.get('comments', []) if isinstance(datos, dict) else datos
    return [Hallazgo(f'SC{c.get("code")}', c.get('message', ''), sev.get(c.get('level'), 'baja'),
                     _sin_repo(c.get('file')), c.get('line', 0),
                     explicacion=f'https://www.shellcheck.net/wiki/SC{c.get("code")}')
            for c in comentarios or []]


def lee_trivy_imagen(datos):
    sev = {'CRITICAL': 'critica', 'HIGH': 'alta', 'MEDIUM': 'media', 'LOW': 'baja', 'UNKNOWN': 'info'}
    salida = []
    for r in datos.get('Results', []) or []:
        for v in r.get('Vulnerabilities', []) or []:
            salida.append(Hallazgo(v.get('VulnerabilityID', ''), _corta(v.get('Title') or v.get('VulnerabilityID'),
                                                                        200),
                                   sev.get(v.get('Severity'), 'info'), _sin_repo(v.get('PkgPath') or ''),
                                   paquete=v.get('PkgName', ''), version=v.get('InstalledVersion', ''),
                                   arreglo=v.get('FixedVersion', ''),
                                   explicacion=f'{r.get("Target", "").replace("/imagen.tar", "imagen")}. ' + (
                                       f'Arreglado en {v["FixedVersion"]}: hay que reconstruir la imagen con él.'
                                       if v.get('FixedVersion') else 'Sin arreglo publicado todavía.')))
    return salida


def lee_zap(datos):
    sev = {'3': 'alta', '2': 'media', '1': 'baja', '0': 'info'}
    salida = []
    for sitio in datos.get('site', []) or []:
        for a in sitio.get('alerts', []) or []:
            instancias = a.get('instances') or [{}]
            salida.append(Hallazgo(f'{a.get("pluginid", "")} {a.get("alert") or a.get("name", "")}'.strip(),
                                   a.get('alert') or a.get('name', ''), sev.get(str(a.get('riskcode')), 'info'),
                                   instancias[0].get('uri', sitio.get('@name', '')),
                                   explicacion=_corta(re.sub(r'<[^>]+>', ' ', a.get('desc', '')), 250)
                                   + f' ({a.get("count", len(instancias))} sitios)'))
    return salida


LECTORES = {'secretos': lee_gitleaks, 'bandit': lee_bandit, 'semgrep': lee_semgrep, 'pip-audit': lee_pip_audit,
            'osv-scanner': lee_osv, 'guarddog': lee_guarddog, 'puertas-traseras': lee_puertas_traseras,
            'trivy-config': lee_trivy_config, 'checkov': lee_checkov, 'hadolint': lee_hadolint,
            'shellcheck': lee_shellcheck, 'trivy-app': lee_trivy_imagen, 'trivy-proxy': lee_trivy_imagen,
            'trivy-db': lee_trivy_imagen, 'zap': lee_zap}


# ------------------------------------------------------------------------------------- lo que no ha llegado a mirar
def _lista(cosas, n=3):
    cosas = list(cosas)
    return ', '.join(cosas[:n]) + (f' y {len(cosas) - n} más' if len(cosas) > n else '')


def _n(n, uno, varios):
    return f'{n} {uno if n == 1 else varios}'


def lo_que_no_mira(clave, datos, carpeta):
    """Lo que la herramienta se ha saltado o ha mirado a medias, según su propio informe (o su salida): un examen en
    verde no dice nada de lo que no ha mirado, así que va en la nota del resumen. Y lo que no tiene severidad."""
    notas = []
    if clave == 'semgrep':
        errores = datos.get('errors') or []
        tipo = [(e.get('type')[0] if isinstance(e.get('type'), list) and e.get('type') else str(e.get('type') or '?'))
                for e in errores]
        parcial = [e.get('path') or '' for e, t in zip(errores, tipo) if t == 'PartialParsing']
        if parcial:
            html_ = sum(1 for p in parcial if p.endswith('.html'))
            notas.append(_n(len(parcial), 'fichero leído', 'ficheros leídos') + ' solo en parte' + (
                f' ({html_} de ellos, plantillas HTML: semgrep no entiende las etiquetas de Django)' if html_ else '')
                + '.')
        tiempo = [e for e, t in zip(errores, tipo) if t == 'Timeout']
        if tiempo:
            notas.append(_n(len(tiempo), 'regla agotó', 'reglas agotaron') + ' el tiempo sin acabar de mirar un '
                         'fichero: ' + _lista(f'{str(e.get("rule_id", "?")).rsplit(".", 1)[-1]} en '
                                              f'{e.get("path", "?")}' for e in tiempo) + '.')
        otros = [(e, t) for e, t in zip(errores, tipo) if t not in ('PartialParsing', 'Timeout')]
        if otros:
            notas.append(_n(len(otros), 'error', 'errores') + ' al leer: '
                         + _lista(f'{t} en {e.get("path") or "?"}' for e, t in otros) + '.')
    elif clave == 'bandit' and datos.get('errors'):
        notas.append(_n(len(datos['errors']), 'fichero', 'ficheros') + ' que bandit no ha podido leer: '
                     + _lista(_sin_repo(e.get('filename')) for e in datos['errors']) + '.')
    elif clave == 'pip-audit':
        saltadas = [f'{d.get("name")} ({d.get("skip_reason")})' for d in datos.get('dependencies', [])
                    if d.get('skip_reason')]
        if saltadas:
            notas.append(_n(len(saltadas), 'librería', 'librerías') + f' sin mirar: {_lista(saltadas)}.')
    elif clave == 'osv-scanner':
        log = carpeta / 'osv-scanner.log'
        texto = log.read_text(encoding='utf-8', errors='replace') if log.is_file() else ''
        filtrados = re.findall(r'Package (\S+) has been filtered out because: (.*)', texto)
        if filtrados:
            notas.append('No mira ' + _n(len(filtrados), 'paquete', 'paquetes')
                         + ' (docker/seguridad/osv-scanner.toml): ' + _lista((f'{p}, «{_corta(m, 120).rstrip(".")}»' for p, m in filtrados), 5) + '.')
    elif clave == 'checkov':
        errores = sum((i.get('summary') or {}).get('parsing_errors', 0) or 0
                      for i in (datos if isinstance(datos, list) else [datos]))
        if errores:
            notas.append(_n(errores, 'fichero', 'ficheros') + ' que checkov no ha podido leer.')
        # un pipeline que no cumple su esquema (checkov 3.4 no conoce el permiso attestations: write) se lo salta
        # entero y sin avisar: ni pasa ni falla nada de github_actions
        tipos = {i.get('check_type') for i in (datos if isinstance(datos, list) else [datos]) if isinstance(i, dict)}
        if 'github_actions' not in tipos:
            notas.append('No ha mirado el pipeline (.github/workflows): no da ningún resultado de github_actions '
                         '(checkov 3.4 se salta un pipeline con el permiso attestations, que su esquema no conoce).')
    elif clave == 'guarddog':
        sin_descarga = [f'{d.get("dependency")} {d.get("version")}' for d in datos or []
                        if 'download-package' in ((d.get('result') or {}).get('errors') or {})]
        reglas = sum(1 for d in datos or [] for r in ((d.get('result') or {}).get('errors') or {})
                     if r != 'download-package')
        if sin_descarga:
            notas.append('No ha podido revisar ' + _n(len(sin_descarga), 'librería', 'librerías')
                         + f': {_lista(sin_descarga, 5)}.')
        if reglas:
            notas.append(_n(reglas, 'regla', 'reglas') + ' sin pasar a alguna librería (las que consultan servicios '
                         'de fuera; en el detalle).')
    elif clave.startswith('trivy-') and clave != 'trivy-config':
        sin = sum(1 for r in datos.get('Results', []) or [] for v in r.get('Vulnerabilities', []) or []
                  if v.get('Severity', 'UNKNOWN') == 'UNKNOWN')
        if sin:
            notas.append(f'{sin} sin severidad asignada todavía (UNKNOWN: cuentan como informativas).')
    return notas


# ------------------------------------------------------------------------------------------------- aceptados
def aceptados(ruta=ACEPTADOS):
    """Las excepciones revisadas: [{examen, regla, fichero, paquete, motivo}] (regla, fichero y paquete admiten *)."""
    if not ruta.is_file():
        return []
    lista = tomllib.loads(ruta.read_text(encoding='utf-8')).get('aceptado', [])
    for a in lista:
        if not str(a.get('motivo', '')).strip() or not a.get('examen'):
            raise ValueError(f'{ruta.name}: cada aceptado lleva examen y motivo ({a})')
    return lista


def _encaja(valor, patron):
    return patron is None or fnmatch.fnmatchcase(str(valor), str(patron))


def aplica(examen, hallazgo, lista):
    for a in lista:
        if a['examen'] != examen.clave:
            continue
        regla = a.get('regla')
        if (regla is not None and not (_encaja(hallazgo.regla, regla) or _encaja(hallazgo.regla.split()[0], regla))):
            continue
        if _encaja(hallazgo.fichero, a.get('fichero')) and _encaja(hallazgo.paquete, a.get('paquete')):
            return a['motivo'].strip()
    return ''


# ------------------------------------------------------------------------------------------------- lectura de todo
def lee_examen(carpeta, clave, nombre, herramienta, crudo, que_hace, buenos, lista):
    examen = Examen(clave, nombre, herramienta, que_hace, crudo, buenos)
    version = carpeta / f'{clave}.version'
    examen.version = version.read_text(encoding='utf-8').strip() if version.is_file() else ''
    codigo = carpeta / f'{clave}.codigo'
    if not codigo.is_file():
        examen.problema = 'No se ha ejecutado (no hay rastro de él en esta ejecución).'
        return examen
    try:
        numero = int(codigo.read_text(encoding='utf-8').strip())
    except ValueError:
        numero = -1
    if numero not in buenos:
        log = carpeta / f'{clave}.log'
        ultima = ''
        if log.is_file():
            lineas = [x for x in log.read_text(encoding='utf-8', errors='replace').splitlines() if x.strip()]
            ultima = f' Última línea de su salida: «{_corta(lineas[-1], 200)}».' if lineas else ''
        examen.problema = f'La herramienta ha fallado (código {numero}).{ultima}'
        return examen
    try:
        datos = json.loads((carpeta / crudo).read_text(encoding='utf-8') or 'null')
    except (OSError, ValueError) as e:
        examen.problema = f'Su informe ({crudo}) falta o no se puede leer: {e.__class__.__name__}.'
        return examen
    if datos is None and clave not in ('secretos', 'hadolint', 'guarddog'):
        examen.problema = f'Su informe ({crudo}) está vacío.'
        return examen
    try:
        examen.hallazgos = LECTORES[clave](datos)
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        examen.problema = f'Su informe ({crudo}) no tiene la forma esperada: {e.__class__.__name__}: {e}.'
        return examen
    examen.ejecutado = True
    sin_arreglo = 0
    for h in examen.hallazgos:
        h.aceptado = aplica(examen, h, lista)
        if not h.aceptado and clave.startswith('trivy-') and clave != 'trivy-config' and h.severidad in BLOQUEAN \
                and not h.arreglo:
            # en las imágenes, lo que aún no tiene arreglo no se puede arreglar: se cuenta y se vigila
            h.aceptado = SIN_ARREGLO
            sin_arreglo += 1
        h.bloquea = h.severidad in BLOQUEAN and not h.aceptado
    notas = []
    if sin_arreglo:
        notas.append(f'{sin_arreglo} críticas o altas sin arreglo publicado todavía.')
    if clave == 'puertas-traseras':
        notas.append(f'{sum(1 for h in examen.hallazgos if h.severidad == "info")} puntos revisados y justificados '
                     f'en {datos.get("ficheros", "?")} ficheros.')
    try:
        notas += lo_que_no_mira(clave, datos, carpeta)
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        notas.append(f'No se ha podido saber qué se ha saltado ({e.__class__.__name__}).')
    examen.nota = ' '.join(notas)
    examen.hallazgos.sort(key=lambda h: (SEVERIDADES.index(h.severidad), bool(h.aceptado), h.donde, h.regla))
    return examen


def lee_todo(carpeta, ruta_aceptados=ACEPTADOS):
    lista = aceptados(ruta_aceptados)
    return [lee_examen(carpeta, clave, nombre, herramienta, crudo, que_hace, buenos, lista)
            for clave, nombre, herramienta, crudo, que_hace, buenos in EXAMENES]


def datos_de_la_ejecucion(carpeta, commit=None, rama=None):
    """Fecha, commit y rama (los de GitHub Actions, o los que se le dicen: pipeline.sh los saca de git), enlace a la
    ejecución de GitHub y huellas de las imágenes."""
    commit = commit or os.environ.get('GITHUB_SHA') or ''
    rama = rama or os.environ.get('GITHUB_HEAD_REF') or os.environ.get('GITHUB_REF_NAME') or ''
    cambios = False
    ejecucion = ''
    if os.environ.get('GITHUB_RUN_ID'):
        ejecucion = (f'{os.environ.get("GITHUB_SERVER_URL", "https://github.com")}/{os.environ.get("GITHUB_REPOSITORY")}'
                     f'/actions/runs/{os.environ["GITHUB_RUN_ID"]}')
    imagenes = {}
    for f in sorted(carpeta.glob('trivy-*.imagen')):
        imagenes[f.stem.removeprefix('trivy-')] = f.read_text(encoding='utf-8').strip()
    try:
        zona = zoneinfo.ZoneInfo('Europe/Madrid')
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        zona = datetime.timezone.utc
    return {'fecha': datetime.datetime.now(zona).strftime('%d/%m/%Y %H:%M %Z'),
            'commit': commit or '?', 'cambios_sin_commit': cambios, 'rama': rama or '?', 'ejecucion': ejecucion,
            'imagenes': imagenes, 'donde': 'GitHub Actions' if os.environ.get('GITHUB_ACTIONS') else 'PC (pipeline.sh)'}


# ------------------------------------------------------------------------------------------------- textos
def resultado_texto(examen):
    """(icono, texto) de la columna Resultado."""
    if not examen.ejecutado:
        return '❌', 'NO SE EJECUTÓ'
    # las informativas, solo si hay (no bloquean, pero también se cuentan: el total cuadra con el informe crudo)
    sin_aceptar = [f'{examen.cuenta(s)} {NOMBRE_SEVERIDAD[s]}{"s" if examen.cuenta(s) != 1 else ""}'
                   for s in SEVERIDADES if s != 'info' or examen.cuenta(s)]
    return ('✅' if examen.bien else '❌'), ' · '.join(sin_aceptar)


def aceptados_texto(examen, corto=False):
    """Cuántos y por qué (cada motivo una vez; corto: solo su principio, para la tabla del resumen)."""
    if not examen.aceptados:
        return '—'
    motivos = {}
    for h in examen.aceptados:
        motivos[h.aceptado] = motivos.get(h.aceptado, 0) + 1
    return '; '.join(f'{n} × {_corta(m, 110) if corto else m}' for m, n in motivos.items())


def herramienta_texto(examen):
    """La herramienta con su versión (la versión ya lleva el nombre: «gitleaks v8.30.1»)."""
    return examen.version or examen.herramienta


def resumen_md(examenes, meta):
    verde = all(e.bien for e in examenes)
    lineas = ['# Exámenes de seguridad', '',
              f'**Veredicto: {"✅ se puede publicar" if verde else "❌ NO se puede publicar"}** — '
              + ('ningún examen ha encontrado nada crítico ni alto sin aceptar, y todos se han ejecutado.' if verde
                 else 'hay hallazgos críticos o altos sin aceptar, o algún examen no se ha ejecutado (en rojo).'), '',
              f'- Fecha: {meta["fecha"]} ({meta["donde"]})',
              f'- Commit: `{meta["commit"][:12]}`' + (' con cambios sin commit' if meta['cambios_sin_commit'] else '')
              + f' (rama `{meta["rama"]}`)']
    if meta['ejecucion']:
        lineas.append(f'- Ejecución: {meta["ejecucion"]}')
    if meta.get('solo'):
        lineas.append(f'- Solo estos exámenes: {", ".join(e.nombre for e in examenes)} (los demás no se han pasado)')
    for nombre, huella in meta['imagenes'].items():
        lineas.append(f'- Imagen {nombre}: `{huella}`')
    lineas += ['', '| | Examen | Herramienta | Qué hace | Resultado (sin aceptar) | Aceptados (motivo) |',
               '|---|---|---|---|---|---|']
    for e in examenes:
        icono, texto = resultado_texto(e)
        if not e.ejecutado:
            texto = f'**{texto}**: {e.problema}'
        elif e.nota:
            texto += f' ({e.nota})'
        celdas = [icono, e.nombre, herramienta_texto(e), e.que_hace, texto, aceptados_texto(e, corto=True)]
        lineas.append('| ' + ' | '.join(c.replace('|', '\\|').replace('\n', ' ') for c in celdas) + ' |')
    lineas += ['', 'Bloquea la publicación de las imágenes: un hallazgo de severidad crítica o alta sin aceptar, o un '
               'examen que no se ha ejecutado. Lo aceptado está en `docker/seguridad/aceptados.toml`, cada cosa con su '
               'motivo. El panel para verlo de un vistazo y el detalle de cada hallazgo están en `informe.html` '
               '(artefacto «informe-seguridad»).', '']
    return '\n'.join(lineas)


CSS = """
:root { --verde: #1a7f37; --rojo: #cf222e; --gris: #57606a; --fondo: #f6f8fa; --borde: #d0d7de; }
* { box-sizing: border-box; }
body { font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color: #1f2328; margin: 24px auto;
       max-width: 1200px; padding: 0 16px; }
h1 { font-size: 24px; margin-bottom: 4px; } h2 { font-size: 18px; margin-top: 32px; border-bottom: 1px solid var(--borde); }
.veredicto { font-size: 18px; padding: 12px 16px; border-radius: 6px; margin: 16px 0; color: #fff; }
.verde { background: var(--verde); } .rojo { background: var(--rojo); }
.meta { color: var(--gris); margin: 0; padding-left: 18px; } .meta code { color: #1f2328; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 16px; }
th, td { border: 1px solid var(--borde); padding: 6px 8px; vertical-align: top; text-align: left; }
th { background: var(--fondo); }
td.icono { font-size: 18px; text-align: center; width: 36px; }
tr.mal td { background: #ffebe9; } .no { color: var(--rojo); font-weight: 600; }
.sev { display: inline-block; padding: 1px 8px; border-radius: 10px; font-size: 12px; font-weight: 600; color: #fff; }
.critica { background: #8b0000; } .alta { background: var(--rojo); } .media { background: #bf8700; }
.baja { background: #57606a; } .info { background: #8c959f; }
.aceptado { color: var(--gris); } small { color: var(--gris); }
code { font: 12px ui-monospace, SFMono-Regular, Menlo, monospace; word-break: break-all; }
.cifras { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin: 12px 0 8px; }
.cifra { border: 1px solid var(--borde); border-radius: 8px; padding: 12px 16px; background: var(--fondo); }
.cifra b { display: block; font-size: 34px; line-height: 1.15; }
.cifra.bien b { color: var(--verde); } .cifra.mal b { color: var(--rojo); } .cifra span { color: var(--gris); }
.leyenda { color: var(--gris); font-size: 12px; margin: 14px 0 0; }
.leyenda i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin: 0 4px 0 10px; }
.grupo h3 { font-size: 12px; letter-spacing: .06em; text-transform: uppercase; color: var(--gris); margin: 18px 0 8px; }
.tarjetas { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 10px; }
.tarjeta { display: block; border: 1px solid var(--borde); border-left: 6px solid var(--verde); border-radius: 8px;
           padding: 10px 12px; color: inherit; text-decoration: none; }
.tarjeta:hover { background: var(--fondo); } .tarjeta.mal { border-left-color: var(--rojo); background: #ffebe9; }
.tarjeta .herr, .tarjeta .pie { display: block; color: var(--gris); font-size: 12px; }
.chips { display: flex; gap: 6px; margin: 8px 0 6px; }
.chip { min-width: 36px; padding: 2px 6px; border-radius: 6px; text-align: center; font-weight: 600; color: #fff; }
.chip.cero { background: #eaeef2; color: var(--gris); font-weight: 400; }
.barra { display: flex; height: 14px; margin: 4px 0 6px; border-radius: 4px; overflow: hidden; background: #eaeef2; }
.barra span { display: block; height: 100%; min-width: 2px; }
@media print { body { margin: 0; max-width: none; } h2 { break-after: avoid; } tr, .tarjeta, .cifra { break-inside: avoid; } }
"""


def _plural(n, uno, varios):
    return f'{n} {uno if n == 1 else varios}'


def _cifra(numero, texto, bien=None):
    """Una de las cifras grandes del panel (bien: en verde; False: en rojo; None: sin color)."""
    clase = '' if bien is None else (' bien' if bien else ' mal')
    return f'<div class="cifra{clase}"><b>{html.escape(numero)}</b><span>{html.escape(texto)}</span></div>'


def _chips(examen):
    """Lo encontrado sin aceptar, un número por severidad (las informativas, solo si hay)."""
    partes = []
    for s in SEVERIDADES:
        n = examen.cuenta(s)
        if s == 'info' and not n:
            continue
        titulo = _plural(n, NOMBRE_SEVERIDAD[s], NOMBRE_SEVERIDAD[s] + 's') + ' sin aceptar'
        partes.append(f'<span class="chip {s if n else "cero"}" title="{html.escape(titulo)}">{n}</span>')
    return '<span class="chips">' + ''.join(partes) + '</span>'


def _barra_imagen(examen, tope):
    """Todo lo que tiene una imagen por severidad, lo aceptado también (en las imágenes, casi todo lo crítico y alto es
    lo que aún no tiene arreglo), a la escala de la imagen que más tiene; y debajo, las cuentas."""
    segmentos, cuentas = [], []
    for s in SEVERIDADES:
        n = examen.cuenta(s) + examen.cuenta(s, aceptados=True)
        if n:
            titulo = _plural(n, NOMBRE_SEVERIDAD[s], NOMBRE_SEVERIDAD[s] + 's')
            segmentos.append(f'<span class="{s}" style="width:{100 * n / tope:.2f}%" title="{html.escape(titulo)}"></span>')
            cuentas.append(titulo)
    if not cuentas:
        texto = 'Ninguna vulnerabilidad conocida.'
    else:
        lista = ', '.join(cuentas[:-1]) + ' y ' + cuentas[-1] if len(cuentas) > 1 else cuentas[0]
        texto = f'{_plural(len(examen.hallazgos), "vulnerabilidad conocida", "vulnerabilidades conocidas")}: {lista}.'
    sin_arreglo = sum(1 for h in examen.hallazgos if h.aceptado == SIN_ARREGLO)
    graves = sum(examen.cuenta(s) + examen.cuenta(s, aceptados=True) for s in BLOQUEAN)
    if sin_arreglo:
        texto += (f' Las {sin_arreglo} críticas o altas' if sin_arreglo == graves > 1 else
                  ' La crítica o alta' if sin_arreglo == graves == 1 else
                  f' {sin_arreglo} de las críticas o altas')
        texto += (' no tienen arreglo publicado todavía: se vigilan.' if sin_arreglo > 1 else
                  ' no tiene arreglo publicado todavía: se vigila.')
    return f'<div class="barra">{"".join(segmentos)}</div><span class="pie">{html.escape(texto)}</span>'


def _tarjeta(examen, tope):
    """Un examen en el panel: verde o rojo, su herramienta, lo que ha encontrado y un enlace a su detalle."""
    e_ = html.escape
    if not examen.ejecutado:
        cuerpo = f'<span class="no">NO SE EJECUTÓ</span><span class="pie">{e_(_corta(examen.problema, 160))}</span>'
    else:
        cuerpo = _chips(examen)
        if examen.clave in IMAGENES:
            cuerpo += _barra_imagen(examen, tope)
        elif not examen.hallazgos:
            cuerpo += '<span class="pie">Sin hallazgos</span>'
        otros = [h for h in examen.aceptados if h.aceptado != SIN_ARREGLO]
        if otros:
            cuerpo += f'<span class="pie">{_plural(len(otros), "aceptado", "aceptados")}, con su motivo</span>'
    return (f'<a class="tarjeta {"bien" if examen.bien else "mal"}" href="#{e_(examen.clave)}">'
            f'{"✅" if examen.bien else "❌"} <b>{e_(examen.nombre)}</b>'
            f'<span class="herr">{e_(herramienta_texto(examen))}</span>{cuerpo}</a>')


def panel_html(examenes):
    """Lo de arriba del informe: cuatro cifras, la leyenda de colores y una tarjeta por examen, por lo que miran."""
    verdes = sum(1 for e in examenes if e.bien)
    paran = sum(len(e.bloqueantes) for e in examenes)
    no_paran = sum(e.cuenta(s) for e in examenes for s in ('media', 'baja'))
    en_imagenes = sum(e.cuenta(s) for e in examenes if e.clave in IMAGENES for s in ('media', 'baja'))
    texto_no_paran = 'medios y bajos sin aceptar: no la paran'
    if en_imagenes:
        texto_no_paran += f' ({en_imagenes} de ellos, en las imágenes)'
    aceptados = [h for e in examenes for h in e.aceptados]
    sin_arreglo = sum(1 for h in aceptados if h.aceptado == SIN_ARREGLO)
    texto_aceptados = 'aceptados, cada uno con su motivo'
    if sin_arreglo:
        texto_aceptados += f' (de ellos, {sin_arreglo} de las imágenes, sin arreglo publicado todavía)'
    partes = ['<h2>De un vistazo</h2><div class="cifras">',
              _cifra(f'{verdes} de {len(examenes)}', 'exámenes en verde', verdes == len(examenes)),
              _cifra(str(paran), 'críticos o altos sin aceptar: paran la publicación', paran == 0),
              _cifra(str(no_paran), texto_no_paran, None),
              _cifra(str(len(aceptados)), texto_aceptados, None), '</div>',
              '<p class="leyenda">Lo encontrado sin aceptar, por severidad:'
              + ''.join(f'<i class="{s}"></i>{NOMBRE_SEVERIDAD[s]}' for s in SEVERIDADES)
              + ' (lo que no es un fallo, solo se cuenta). Cada tarjeta lleva a su detalle.</p>']
    totales = [len(e.hallazgos) for e in examenes if e.clave in IMAGENES]
    tope = max(totales + [1])
    por_clave = {e.clave: e for e in examenes}
    agrupados = [(titulo, [por_clave[c] for c in claves if c in por_clave]) for titulo, claves in GRUPOS]
    en_grupo = {c for _, claves in GRUPOS for c in claves}
    agrupados.append(('Otros', [e for e in examenes if e.clave not in en_grupo]))
    for titulo, grupo in agrupados:
        if grupo:
            partes.append(f'<div class="grupo"><h3>{html.escape(titulo)}</h3><div class="tarjetas">'
                          + ''.join(_tarjeta(e, tope) for e in grupo) + '</div></div>')
    return '\n'.join(partes)


def informe_html(examenes, meta):
    e_ = html.escape
    verde = all(e.bien for e in examenes)
    partes = ['<!doctype html><html lang="es"><head><meta charset="utf-8">',
              '<meta name="viewport" content="width=device-width, initial-scale=1">',
              f'<title>Exámenes de seguridad · {e_(meta["commit"][:12])}</title><style>{CSS}</style></head><body>',
              '<h1>Exámenes de seguridad del inventario</h1>',
              f'<div class="veredicto {"verde" if verde else "rojo"}">Veredicto: '
              + ('✅ se puede publicar: ningún examen ha encontrado nada crítico ni alto sin aceptar.' if verde else
                 '❌ NO se puede publicar: hay hallazgos críticos o altos sin aceptar, o algún examen no se ha '
                 'ejecutado.') + '</div><ul class="meta">',
              f'<li>Fecha: {e_(meta["fecha"])} ({e_(meta["donde"])})</li>',
              f'<li>Commit: <code>{e_(meta["commit"])}</code>'
              + (' con cambios sin commit' if meta['cambios_sin_commit'] else '')
              + f' · rama <code>{e_(meta["rama"])}</code></li>']
    if meta['ejecucion']:
        partes.append(f'<li>Ejecución: <code>{e_(meta["ejecucion"])}</code></li>')
    if meta.get('solo'):
        partes.append(f'<li>Solo estos exámenes: {e_(", ".join(e.nombre for e in examenes))} (los demás no se han '
                      'pasado)</li>')
    for nombre, huella in meta['imagenes'].items():
        partes.append(f'<li>Imagen {e_(nombre)}: <code>{e_(huella)}</code></li>')
    partes.append('</ul>')
    partes.append(panel_html(examenes))
    partes.append('<h2>Resumen</h2><table><thead><tr><th></th><th>Examen</th><th>Herramienta</th>'
                  '<th>Qué hace</th><th>Resultado (sin aceptar)</th><th>Aceptados (motivo)</th></tr></thead><tbody>')
    for e in examenes:
        icono, texto = resultado_texto(e)
        resultado = (f'<span class="no">{e_(texto)}</span><br><small>{e_(e.problema)}</small>' if not e.ejecutado
                     else e_(texto) + (f'<br><small>{e_(e.nota)}</small>' if e.nota else ''))
        partes.append(f'<tr class="{"" if e.bien else "mal"}"><td class="icono">{icono}</td>'
                      f'<td><a href="#{e_(e.clave)}">{e_(e.nombre)}</a></td>'
                      f'<td>{e_(herramienta_texto(e))}</td><td>{e_(e.que_hace)}</td>'
                      f'<td>{resultado}</td><td><small>{e_(aceptados_texto(e))}</small></td></tr>')
    partes.append('</tbody></table><p><small>Bloquea la publicación de las imágenes un hallazgo de severidad crítica o '
                  'alta sin aceptar, o un examen que no se ha ejecutado. Lo aceptado está en '
                  '<code>docker/seguridad/aceptados.toml</code>, cada cosa con su motivo. Los informes crudos de cada '
                  'herramienta van junto a este fichero.</small></p><h2>Detalle de cada examen</h2>')
    for e in examenes:
        icono, texto = resultado_texto(e)
        partes.append(f'<h3 id="{e_(e.clave)}">{icono} {e_(e.nombre)} <small>({e_(herramienta_texto(e))} · '
                      f'informe crudo: <code>{e_(e.crudo)}</code>)</small></h3>'
                      f'<p>{e_(e.que_hace)}</p>')
        if not e.ejecutado:
            partes.append(f'<p class="no">No se ejecutó: {e_(e.problema)}</p>')
            continue
        if not e.hallazgos:
            partes.append('<p>Sin hallazgos.</p>')
            continue
        partes.append('<table><thead><tr><th>Severidad</th><th>Regla</th><th>Dónde</th><th>Qué es y qué significa</th>'
                      '</tr></thead><tbody>')
        for h in e.hallazgos[:MAXIMO_DETALLE]:
            arreglo = f' · se arregla en {h.arreglo}' if h.arreglo else ''
            aceptado = f'<br><span class="aceptado">Aceptado: {e_(h.aceptado)}</span>' if h.aceptado else ''
            partes.append(f'<tr class="{"mal" if h.bloquea else ""}"><td><span class="sev {h.severidad}">'
                          f'{NOMBRE_SEVERIDAD[h.severidad]}</span></td><td><code>{e_(h.regla)}</code></td>'
                          f'<td><code>{e_(h.donde)}</code>{e_(arreglo)}</td><td>{e_(h.titulo)}'
                          f'{"<br><small>" + e_(h.explicacion) + "</small>" if h.explicacion else ""}{aceptado}</td>'
                          '</tr>')
        partes.append('</tbody></table>')
        if len(e.hallazgos) > MAXIMO_DETALLE:
            partes.append(f'<p><small>Y {len(e.hallazgos) - MAXIMO_DETALLE} más, de severidad igual o menor: en el '
                          f'informe crudo <code>{e_(e.crudo)}</code>.</small></p>')
    partes.append('</body></html>\n')
    return '\n'.join(partes)


def escribe(carpeta, examenes, meta):
    (carpeta / 'resumen.md').write_text(resumen_md(examenes, meta), encoding='utf-8')
    (carpeta / 'informe.html').write_text(informe_html(examenes, meta), encoding='utf-8')
    veredicto = {'publicable': all(e.bien for e in examenes), **meta,
                 'examenes': [{**{k: v for k, v in asdict(e).items() if k != 'hallazgos'}, 'bien': e.bien,
                               'bloqueantes': [asdict(h) for h in e.bloqueantes],
                               'cuentas': {s: e.cuenta(s) for s in SEVERIDADES},
                               'aceptados': len(e.aceptados)} for e in examenes]}
    (carpeta / 'veredicto.json').write_text(json.dumps(veredicto, ensure_ascii=False, indent=2), encoding='utf-8')
    return veredicto


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--carpeta', default=str(RAIZ / 'informes' / 'seguridad'))
    parser.add_argument('--aceptados', default=str(ACEPTADOS))
    parser.add_argument('--commit')
    parser.add_argument('--rama')
    parser.add_argument('--con-cambios', action='store_true', help='El código tiene cambios sin commit.')
    parser.add_argument('--solo', metavar='EXAMEN,...',
                        help='Solo estos exámenes (sus claves, separadas por comas): los demás ni salen ni cuentan para '
                             'el veredicto. El de cada mes de las imágenes publicadas: trivy-app,trivy-proxy,trivy-db.')
    args = parser.parse_args(argv)
    solo = [c.strip() for c in (args.solo or '').split(',') if c.strip()]
    desconocidos = [c for c in solo if c not in {e[0] for e in EXAMENES}]
    if args.solo is not None and (not solo or desconocidos):
        parser.error(f'--solo: no conozco el examen «{", ".join(desconocidos)}»' if desconocidos else
                     '--solo: falta qué exámenes')
    carpeta = Path(args.carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    examenes = lee_todo(carpeta, Path(args.aceptados))
    if solo:
        examenes = [e for e in examenes if e.clave in solo]
    meta = datos_de_la_ejecucion(carpeta, args.commit, args.rama)
    meta['cambios_sin_commit'] = meta['cambios_sin_commit'] or args.con_cambios
    meta['solo'] = solo
    veredicto = escribe(carpeta, examenes, meta)
    for e in examenes:
        icono, texto = resultado_texto(e)
        extra = e.problema if not e.ejecutado else e.nota
        print(f'{icono} {e.nombre:<40} {texto}{"  (" + extra + ")" if extra else ""}')
    print(f'\nVeredicto: {"se puede publicar" if veredicto["publicable"] else "NO se puede publicar"}. '
          f'Informe: {carpeta / "informe.html"}')
    return 0 if veredicto['publicable'] else 1


if __name__ == '__main__':
    sys.exit(main())
