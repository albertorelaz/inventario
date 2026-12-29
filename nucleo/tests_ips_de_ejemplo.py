"""
Las IPs de ejemplo que enseña la aplicación (las páginas, las ayudas de los campos y de las plantillas de Excel, los
mensajes) son de las de documentación (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24: RFC 5737), nunca de las
privadas (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16), que pueden parecer las de una red de verdad.

Se miran las plantillas (sin sus comentarios) y los textos del código (sin las pruebas, las migraciones, los
docstrings ni los datos de ejemplo: nucleo/ejemplo.py y descubrimiento/ejemplo.py, la red inventada con la que se
prueba).
"""
import ast
import ipaddress
import re

from django.test import SimpleTestCase

from .tests_generico import RAIZ, ficheros

PRIVADAS = [ipaddress.ip_network(r) for r in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')]
# una IP entera («10.20.0.5», «10.20.0.0/23») o su principio con el punto («10.20.0.»)
ENTERA = re.compile(r'(?<![\w.])([0-9]{1,3}(?:\.[0-9]{1,3}){3})(?![\w]|\.[0-9])')
PRINCIPIO = re.compile(r'(?<![\w.])((?:[0-9]{1,3}\.){2,3})(?![\w])')
COMENTARIOS = re.compile(r'{#.*?#}|{%\s*comment\s*%}.*?{%\s*endcomment\s*%}|<!--.*?-->', re.S)


def privadas(texto):
    """Las IPs privadas (o sus principios) que salen en ese texto."""
    salida = []
    for m in ENTERA.finditer(texto):
        try:
            ip = ipaddress.ip_address(m[1])
        except ValueError:
            continue
        if any(ip in red for red in PRIVADAS):
            salida.append(m[1])
    for m in PRINCIPIO.finditer(texto):
        octetos = [int(o) for o in m[1].rstrip('.').split('.')]
        if octetos[0] == 10 or octetos[:2] == [192, 168] or (octetos[0] == 172 and 16 <= octetos[1] <= 31):
            salida.append(m[1])
    return salida


def docstrings(arbol):
    """Los nodos de los docstrings (del módulo, de las clases y de las funciones)."""
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and nodo.body:
            primero = nodo.body[0]
            if isinstance(primero, ast.Expr) and isinstance(primero.value, ast.Constant):
                yield primero.value


def textos_python(texto):
    """[(línea, texto)] de las cadenas de un .py, sin sus docstrings."""
    arbol = ast.parse(texto)
    fuera = {id(n) for n in docstrings(arbol)}
    return [(n.lineno, n.value) for n in ast.walk(arbol)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in fuera]


class IpsDeEjemplo(SimpleTestCase):
    def test_privadas(self):
        self.assertEqual(privadas('Red 10.0.0.0/24, (10.20.0.), https://172.20.0.9:8443, 192.168.1.1'),
                         ['10.0.0.0', '172.20.0.9', '192.168.1.1', '10.20.0.'])
        self.assertEqual(privadas('192.0.2.0/24, (192.0.2.), 198.51.100.7, PAN-OS 10.2.4-h3, AOS-CX GL.10.04.2000, '
                                  'FortiOS 7.4.11, 10.000 caracteres, 172.32.0.1, 127.0.0.1, la 10.2.4'), [])

    def test_las_plantillas_no_ensenan_ips_privadas(self):
        encontrado = []
        for relativa in ficheros():
            if relativa.suffix == '.html' and 'templates' in relativa.parts:
                texto = COMENTARIOS.sub('', (RAIZ / relativa).read_text(encoding='utf-8'))
                encontrado += [f'{relativa}: {ip}' for ip in privadas(texto)]
        self.assertEqual(encontrado, [])

    def test_los_textos_del_codigo_no_ensenan_ips_privadas(self):
        encontrado = []
        for relativa in ficheros():
            if (relativa.suffix == '.py' and 'migrations' not in relativa.parts and relativa.name != 'ejemplo.py'
                    and not relativa.name.startswith(('tests', 'pruebas'))):
                for linea, texto in textos_python((RAIZ / relativa).read_text(encoding='utf-8')):
                    encontrado += [f'{relativa}:{linea}: {ip}' for ip in privadas(texto)]
        self.assertEqual(encontrado, [])
