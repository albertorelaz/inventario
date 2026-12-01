"""
El inventario es genérico y se instala vacío: sus datos entran solo con el Excel de inventario (importa_global). Nada
del repositorio (código, pruebas, plantillas, guía, scripts, configuración del servidor y del pipeline) puede hablar de
otra aplicación ni de otras versiones de esta con nombre o número, ni remitir a documentos de trabajo que no están en él
(las decisiones numeradas, las notas de cada grupo de trabajo): quien lo lea no los tiene. Lo que nombra otra aplicación
o versión se escribe aquí a trozos, para que este fichero tampoco lo lleve tal cual. Estas pruebas recorren el árbol y
dicen el fichero y la línea de lo que encuentren, para que no vuelva nada de eso con una rama que se integre. La ayuda
de las órdenes de manage.py, además, no nombra servicios del sistema que el repositorio no instala.
"""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from django.conf import settings
from django.core.management import get_commands, load_command_class
from django.test import SimpleTestCase

RAIZ = Path(settings.BASE_DIR)
ESTE = Path(__file__).resolve()
# lo que no se lee: las capturas y lo que no es texto, y el lock de npm (huellas en base64)
BINARIO = {'.png', '.jpg', '.jpeg', '.gif', '.ico', '.woff', '.woff2', '.ttf', '.xlsx', '.gz', '.zip', '.pyc'}
NO_SE_LEE = {'package-lock.json'}
# sin git (en el contenedor de las pruebas de docker/local/pipeline.sh no está .git): todo menos lo que no es del
# repositorio (.gitignore: lo que se descarga o se genera), en cualquier carpeta o en la raíz
FUERA = {'.git', '__pycache__', 'node_modules'}
FUERA_RAIZ = {'.venv', 'venv', 'vendor', 'estaticos', 'informes', 'htmlcov', '.scannerwork', '.coverage',
              'coverage.xml'}

PROHIBIDO = [
    # otra aplicación, u otra versión de esta con nombre o número
    ('otra versión', re.compile(r'versi[oó]n\s+(anterior|antigua|nueva|previa|vieja|[12](\.0)?(?!\d|\.\d))\b', re.I)),
    ('otra aplicación', re.compile(r'aplicaci[oó]n\s+(anterior|antigua|actual|vieja|de antes|previa)\b', re.I)),
    ('otra aplicación', re.compile(r'\b(inventario|aplicaci[oó]n)\s+[12]\.0\b', re.I)),
    ('otra aplicación', re.compile(r'inventario[-_]it\b|inv_antigu[o]|Ensayo[C]onLaBase', re.I)),
    ('otra base', re.compile(r'\bbase\s+(de\s+datos\s+)?(antigua|anterior|vieja)\b', re.I)),
    ('pasar desde otra', re.compile(r'actualiza_[d]esde|convierte_a_[e]xcel|migrar_[i]nstalacion', re.I)),
    # documentos de trabajo que no están en el repositorio
    ('una decisión numerada', re.compile(r"(?<![\w'\-])D[0-9]{1,2}\b")),
    ('un documento de trabajo',
     re.compile(r'(?<![\w-])(decisiones(-oleada-[a-z])?|software|red|equipos|revision-global)\.md\b')),
    ('un documento de trabajo', re.compile(r'\bDetalle [0-9]+|de la especificaci[oó]n|\bIdeas [0-9]+|\bBR[0-9]+\b')),
    ('un grupo de trabajo', re.compile(r'\boleadas?\b|\btanda [0-9]+|\b[ac]-(imp|red|per|sw|con|des)\b', re.I)),
    ('un hallazgo numerado', re.compile(r'\b(sast|dinamico|dependencias|malicioso|secretos)-[0-9]{1,2}\b')),
    # «(40.7)», «espec. 34»: un apartado de un documento de trabajo. No una versión («Debian (2.26)»), un OID que
    # acaba en «(0.0)» ni un número en una llamada («sleep(0.02)»: sin espacio delante)
    ('un apartado numerado',
     re.compile(r'\bespec\.\s*[0-9]+|(?<=\s)(?<!Debian\s)(?<!núcleo\s)\((?!0\.0\))[0-9]{1,2}\.[0-9]{1,2}\)')),
]


def ficheros():
    """Las rutas (relativas) del repositorio: las de git si está; si no, las del árbol sin lo que no es suyo."""
    if (RAIZ / '.git').exists() and shutil.which('git'):
        r = subprocess.run(['git', '-C', str(RAIZ), 'ls-files', '-z'], capture_output=True, check=False)
        if r.returncode == 0:
            return [Path(f) for f in r.stdout.decode('utf-8').split('\0') if f]
    salida = []
    for ruta in sorted(RAIZ.rglob('*')):
        relativa = ruta.relative_to(RAIZ)
        if (ruta.is_file() and not FUERA.intersection(relativa.parts) and relativa.parts[0] not in FUERA_RAIZ
                and not relativa.name.startswith('.env')):
            salida.append(relativa)
    return salida


def de_texto(relativa):
    return relativa.suffix.lower() not in BINARIO and relativa.name not in NO_SE_LEE


def busca(expresiones):
    """[«fichero:línea: qué (lo que dice)»] de lo que casa con alguna de las expresiones [(qué, expresión)]."""
    encontrado = []
    for relativa in ficheros():
        ruta = RAIZ / relativa
        if not de_texto(relativa) or ruta.resolve() == ESTE or not ruta.is_file():
            continue
        try:
            texto = ruta.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            continue
        for numero, linea in enumerate(texto.splitlines(), 1):
            for que, expresion in expresiones:
                m = expresion.search(linea)
                if m:
                    alrededor = linea[max(m.start() - 50, 0):m.end() + 50].strip()
                    encontrado.append(f'{relativa}:{numero}: {que} («{m.group(0)}»): …{alrededor}…')
    return encontrado


@unittest.skipUnless((RAIZ / 'docker').is_dir(), 'sin el árbol del repositorio (la imagen no lleva docker/)')
class Generico(SimpleTestCase):
    def test_lee_el_repositorio(self):
        """Que de verdad mira: el código, la guía, los scripts del servidor y el pipeline."""
        vistos = {str(f) for f in ficheros() if de_texto(f)}
        faltan = [f for f in ('manage.py', 'Dockerfile', 'README.md', 'docs/guia/instalar.md',
                              '.github/workflows/pipeline.yml', 'docker/servidor/compose.yaml',
                              'docker/servidor/actualizar.sh', 'importacion/reglas.py',
                              'nucleo/migrations/0001_initial.py') if f not in vistos]
        self.assertEqual(faltan, [])
        self.assertGreater(len(vistos), 300)
        self.assertFalse([f for f in vistos if f.endswith('.png')])

    def test_las_expresiones_encuentran_lo_que_buscan(self):
        """Cada expresión casa con lo que tiene que encontrar y no con lo que se parece y vale."""
        casos = {
            'otra versión': [f'la versión {x}' for x in ('anterior', 'nueva', '2.0', '1')],
            'otra aplicación': [f'la aplicación {x}' for x in ('actual', 'anterior')] + ['el inventario' + '-it'] +
                               [f'inventario {n}.0' for n in (1, 2)],
            'otra base': [f'la base {x}' for x in ('antigua', 'de datos anterior')],
            'una decisión numerada': ['(D46)', 'D31: un puerto', 'D33-D35'],
            'un documento de trabajo': ['decisiones.md', 'software.md 25.1', 'Detalle 5', 'BR15'],
            'un grupo de trabajo': ['la oleada B', 'tanda 5', 'el motor de a-imp'],
            'un hallazgo numerado': ['(sast-1, dinamico-2)'],
            'un apartado numerado': ['en segundo plano (40.7): lo', 'la ubicación (31.11)', 'espec. 34 y 35',
                                     '(espec.35)'],
        }
        for que, textos in casos.items():
            for texto in textos:
                with self.subTest(texto):
                    self.assertTrue(any(q == que and e.search(texto) for q, e in PROHIBIDO), texto)
        # lo que se parece y vale: una celda de Excel, un nº de serie, una versión de una librería, la red, un /24
        for texto in ("ws['D2']", "'SERIE-D1'", 'Django 5.2', 'la red del servidor', 'versión 17 de PostgreSQL',
                      'la versión 1.4.0 de Tabler', 'bg-red', 'la aplicación', 'la base de datos', 'imagen-1',
                      'docs/guia/diagrama-de-red.md', 'el Docker Compose de Debian (2.26)', 'otro núcleo (6.18)',
                      'sin prefijo conocido (0.0)', 'time.sleep(0.02)', 'Decimal(1.5)', 'nftables (1.0.6)'):
            with self.subTest(texto):
                self.assertFalse([q for q, e in PROHIBIDO if e.search(texto)], texto)

    def test_nada_de_otra_aplicacion_ni_de_documentos_que_no_estan(self):
        self.assertEqual(busca(PROHIBIDO), [])

    def test_la_ayuda_de_las_ordenes_no_nombra_servicios_que_no_hay(self):
        """«la lanza el temporizador inv-escaner»: un servicio o un temporizador de systemd que el repositorio no
        instala (las tareas de descubrimiento las lanza el contenedor descubrimiento: manage.py descubrimiento)."""
        unidades = {f.stem for f in ficheros() if f.suffix in ('.service', '.timer')}
        # las de las apps del repositorio (no las de Django ni las de las librerías)
        nuestras = {nombre: app for nombre, app in get_commands().items() if (RAIZ / app.split('.')[0]).is_dir()}
        self.assertIn('escaner', nuestras)
        for nombre, app in sorted(nuestras.items()):
            ayuda = str(load_command_class(app, nombre).help)
            with self.subTest(nombre):
                self.assertNotIn('systemd', ayuda)
                for unidad in re.findall(r'(?:temporizador|servicio)\s+([a-z][\w@.-]*-[\w@.-]+)', ayuda):
                    self.assertIn(unidad, unidades)
