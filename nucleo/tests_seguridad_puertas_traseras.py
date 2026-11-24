"""
La prueba de «puertas traseras» (nucleo/puertas_traseras.py): todo sitio del código de la aplicación que abre
conexiones de red, lanza procesos o ejecuta código dinámico está en la lista revisada
(docker/seguridad/puertas-traseras.toml) con su motivo; uno nuevo hace fallar la batería hasta que alguien lo revise.
"""
import tempfile
import textwrap
from pathlib import Path

from django.test import SimpleTestCase

from . import puertas_traseras as pt

SOSPECHOSO = '''
import socket, subprocess, pickle, marshal, base64, asyncio, os
import importlib
from subprocess import run as corre
import urllib.request as u
from http.client import HTTPSConnection
import ldap3
import smtplib

CARGA = "{base64}"

def abre():
    socket.create_connection(("192.0.2.1", 443))
    u.urlopen("https://example.org")
    HTTPSConnection("example.org")
    smtplib.SMTP("mail.example.org")

def lanza(orden):
    corre(orden, shell=True)
    os.system(orden)
    os.execv("/bin/sh", ["sh"])
    os.popen(orden)

def ejecuta(texto, modulo):
    eval(texto)
    exec(base64.b64decode(CARGA))
    compile(texto, "x", "exec")
    __import__(modulo)
    importlib.import_module(modulo)
    importlib.import_module("json")
    pickle.loads(texto)
    marshal.loads(texto)

class Escucha:
    async def bucle(self, loop):
        await loop.create_datagram_endpoint(lambda: None, remote_addr=("192.0.2.1", 53))
        await asyncio.create_subprocess_shell("id")
        socket.htons(3)
'''


class Inventario(SimpleTestCase):
    def test_todo_lo_del_codigo_esta_revisado(self):
        resultado = pt.examen()
        self.assertGreater(resultado['ficheros'], 100)
        self.assertGreater(len(resultado['puntos']), 20)
        nuevos = [f'{p["fichero"]}:{p["linea"]} ({p["donde"] or "módulo"}): {p["que"]}' for p in resultado['nuevos']]
        self.assertEqual(nuevos, [], 'Revísalos y apúntalos, con su motivo, en docker/seguridad/puertas-traseras.toml')
        self.assertEqual(resultado['sobran'], [], 'Ya no están en el código: quítalos de la lista')
        self.assertTrue(all(p['motivo'] for p in resultado['puntos']))

    def test_lo_encuentra_todo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            (raiz / 'app').mkdir()
            (raiz / 'app' / 'migrations').mkdir()
            carga = 'aW1wb3J0IG9zOyBvcy5zeXN0ZW0oImlkIik=' * 5
            (raiz / 'app' / 'malo.py').write_text(textwrap.dedent(SOSPECHOSO).replace('{base64}', carga))
            # las pruebas y las migraciones no son código de la aplicación
            (raiz / 'app' / 'tests_algo.py').write_text('import subprocess\nsubprocess.run(["id"])\n')
            (raiz / 'app' / 'migrations' / '0001_initial.py').write_text('import socket\n')
            puntos = pt.inventario(raiz)
        que = {(p['donde'], p['que']) for p in puntos}
        self.assertEqual({p['fichero'] for p in puntos}, {'app/malo.py'})
        for esperado in (('', 'import socket'), ('', 'import subprocess'), ('', 'import pickle'),
                         ('', 'import importlib'), ('', 'from subprocess import run'),
                         ('', 'import urllib.request'), ('', 'from http.client import HTTPSConnection'),
                         ('', 'import ldap3'), ('', 'import smtplib'), ('', 'texto que parece base64'),
                         ('abre', 'socket.create_connection()'), ('abre', 'urllib.request.urlopen()'),
                         ('abre', 'http.client.HTTPSConnection()'), ('abre', 'smtplib.SMTP()'),
                         ('lanza', 'subprocess.run()'), ('lanza', 'os.system()'), ('lanza', 'os.execv()'),
                         ('lanza', 'os.popen()'), ('ejecuta', 'eval()'), ('ejecuta', 'exec()'),
                         ('ejecuta', 'base64.b64decode()'), ('ejecuta', 'compile()'), ('ejecuta', '__import__()'),
                         ('ejecuta', 'importlib.import_module(texto variable)'), ('ejecuta', 'pickle.loads()'),
                         ('ejecuta', 'marshal.loads()'), ('Escucha.bucle', '.create_datagram_endpoint()'),
                         ('Escucha.bucle', '.create_subprocess_shell()')):
            with self.subTest(esperado):
                self.assertIn(esperado, que)
        # un import_module con el nombre escrito y una conversión de socket no abren nada
        self.assertNotIn(('ejecuta', 'importlib.import_module()'), que)
        self.assertNotIn(('Escucha.bucle', 'socket.htons()'), que)

    def test_uno_nuevo_o_uno_que_ya_no_esta(self):
        puntos = [{'fichero': 'a.py', 'linea': 1, 'donde': 'f', 'que': 'subprocess.run()', 'tipo': 'proceso'},
                  {'fichero': 'a.py', 'linea': 5, 'donde': 'f', 'que': 'subprocess.run()', 'tipo': 'proceso'}]
        revisados = {('a.py', 'f', 'subprocess.run()'): (1, 'motivo'), ('b.py', '', 'import socket'): (1, 'x')}
        nuevos, sobran = pt.compara(puntos, revisados)
        # el segundo del mismo sitio es nuevo: la lista dice que hay uno
        self.assertEqual([p['linea'] for p in nuevos], [5])
        self.assertEqual(sobran, [(('b.py', '', 'import socket'), 1)])

    def test_la_lista_lleva_siempre_el_motivo(self):
        with tempfile.NamedTemporaryFile('w', suffix='.toml', delete=False) as f:
            f.write('[[punto]]\nfichero = "a.py"\nque = "import socket"\nmotivo = ""\n')
        try:
            with self.assertRaisesRegex(ValueError, 'falta el motivo'):
                pt.lista_revisada(Path(f.name))
        finally:
            Path(f.name).unlink()

    def test_se_lanza_sin_django(self):
        """El pipeline lo lanza como «python -m nucleo.puertas_traseras»: solo con la biblioteca estándar."""
        import ast
        arbol = ast.parse(Path(pt.__file__).read_text(encoding='utf-8'))
        modulos = {a.name.split('.')[0] for n in ast.walk(arbol) if isinstance(n, ast.Import) for a in n.names}
        modulos |= {n.module.split('.')[0] for n in ast.walk(arbol) if isinstance(n, ast.ImportFrom) and n.module}
        import sys
        self.assertLessEqual(modulos, set(sys.stdlib_module_names))
