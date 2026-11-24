"""
La prueba de «puertas traseras»: un inventario de todos los sitios del código de la aplicación (sin las pruebas ni las
migraciones) que pueden abrir conexiones de red, lanzar procesos o ejecutar código que no está escrito en el propio
fichero, sacado del árbol sintáctico de cada fichero (ast, sin ejecutar nada), comparado con la lista revisada
(docker/seguridad/puertas-traseras.toml), que dice por qué está cada uno. Si aparece uno que no está en la lista, o
la lista tiene uno que ya no existe, falla: alguien tiene que mirarlo y apuntarlo con su motivo (o quitarlo).

Qué cuenta (QUE_CUENTA): importar una librería de red, de procesos o de código dinámico (socket, ssl, http.client,
urllib, requests, smtplib, ldap, pysnmp, subprocess, pickle, marshal, importlib, ctypes...); llamar a sus funciones;
os.system, os.popen, os.exec*, os.spawn*, os.fork; eval, exec, compile y __import__; importlib.import_module con un
texto que no está escrito ahí; las funciones de asyncio que abren conexiones o procesos (open_connection,
create_datagram_endpoint...); decodificar base64 y los textos largos que parecen base64 (código escondido).

Solo la biblioteca estándar: lo lanza también el pipeline (docker/seguridad/examenes.sh) sin instalar nada:
    python -m nucleo.puertas_traseras [--json fichero]       (sale con 1 si hay algo sin revisar)
Lo comprueba también la batería de pruebas (nucleo/tests_seguridad_puertas_traseras.py).
"""
import argparse
import ast
import json
import re
import sys
import tomllib
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
LISTA = RAIZ / 'docker' / 'seguridad' / 'puertas-traseras.toml'
# lo que no es código de la aplicación (o no va en la imagen)
FUERA = {'.git', 'docker', 'docs', 'migrations', '__pycache__', 'venv', '.venv', 'node_modules', 'estaticos',
         'vendor', 'informes'}

# módulo (o el principio de su nombre) → tipo de lo que hace
MODULOS = {
    'socket': 'red', 'ssl': 'red', 'http.client': 'red', 'http.server': 'red', 'urllib.request': 'red',
    'urllib3': 'red', 'requests': 'red', 'httpx': 'red', 'aiohttp': 'red', 'smtplib': 'red', 'ftplib': 'red',
    'telnetlib': 'red', 'poplib': 'red', 'imaplib': 'red', 'nntplib': 'red', 'ldap': 'red', 'ldap3': 'red',
    'paramiko': 'red', 'xmlrpc': 'red', 'socketserver': 'red', 'pysnmp': 'red', 'dns': 'red', 'scapy': 'red',
    'webbrowser': 'red', 'select': 'red', 'selectors': 'red',
    'subprocess': 'proceso', 'pty': 'proceso', 'multiprocessing': 'proceso',
    'pickle': 'código', 'marshal': 'código', 'shelve': 'código', 'ctypes': 'código', 'cffi': 'código',
    'importlib': 'código', 'code': 'código', 'codeop': 'código', 'runpy': 'código', 'dill': 'código',
}
OS = re.compile(r'^os\.(system|popen|exec\w*|spawn\w*|fork\w*|posix_spawn\w*|startfile|kill\w*)$')
INTEGRADAS = {'eval': 'código', 'exec': 'código', 'compile': 'código', '__import__': 'código',
              'breakpoint': 'código'}
# métodos de asyncio (de un bucle o de asyncio) que abren conexiones, servidores o procesos
ASYNCIO = {'open_connection': 'red', 'start_server': 'red', 'open_unix_connection': 'red',
           'start_unix_server': 'red', 'create_connection': 'red', 'create_datagram_endpoint': 'red',
           'create_server': 'red', 'create_unix_connection': 'red', 'sock_connect': 'red', 'sock_sendto': 'red',
           'create_subprocess_exec': 'proceso', 'create_subprocess_shell': 'proceso', 'subprocess_exec': 'proceso',
           'subprocess_shell': 'proceso'}
# lo que no abre nada aunque sea de esas librerías: conversiones de direcciones y los datos de una consulta SNMP
NO_ABRE = re.compile(r'^(socket\.(htons|ntohs|htonl|ntohl|inet_ntoa|inet_aton|inet_ntop|inet_pton)|'
                     r'pysnmp\..*\.(CommunityData|UsmUserData|ContextData|ObjectIdentity|ObjectType))$')
BASE64 = re.compile(r'^(b64decode|b32decode|b16decode|a85decode|b85decode|decodebytes|standard_b64decode|'
                    r'urlsafe_b64decode)$')
TEXTO_BASE64 = re.compile(r'^[A-Za-z0-9+/=\s]{120,}$')

QUE_CUENTA = 'red, procesos y código dinámico'


def ficheros(raiz=RAIZ):
    """Los .py de la aplicación: sin las pruebas (tests*.py, carpetas tests), las migraciones ni lo que no va en ella."""
    for fichero in sorted(raiz.rglob('*.py')):
        partes = fichero.relative_to(raiz).parts
        if set(partes[:-1]) & FUERA or fichero.name.startswith('tests') or 'tests' in partes[:-1]:
            continue
        if fichero.name in ('pruebas.py',) or fichero.name == 'manage.py':
            continue
        yield fichero


def _tipo_de_modulo(nombre):
    for modulo, tipo in MODULOS.items():
        if nombre == modulo or nombre.startswith(modulo + '.'):
            return tipo
    return None


def _nombre(nodo):
    """'a.b.c' de una expresión Name/Attribute (None si no es solo nombres)."""
    if isinstance(nodo, ast.Name):
        return nodo.id
    if isinstance(nodo, ast.Attribute):
        base = _nombre(nodo.value)
        return f'{base}.{nodo.attr}' if base else None
    return None


class _Visita(ast.NodeVisitor):
    def __init__(self, fichero):
        self.fichero = fichero
        self.alias = {}             # nombre local → nombre completo (de los import)
        self.ambito = []
        self.puntos = []

    def _apunta(self, nodo, que, tipo):
        self.puntos.append({'fichero': self.fichero, 'linea': nodo.lineno, 'donde': '.'.join(self.ambito),
                            'que': que, 'tipo': tipo})

    def _entra(self, nodo):
        self.ambito.append(nodo.name)
        self.generic_visit(nodo)
        self.ambito.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _entra

    def visit_Import(self, nodo):
        for a in nodo.names:
            self.alias[a.asname or a.name.split('.')[0]] = a.name if a.asname else a.name.split('.')[0]
            tipo = _tipo_de_modulo(a.name)
            if tipo:
                self._apunta(nodo, f'import {a.name}', tipo)

    def visit_ImportFrom(self, nodo):
        modulo = nodo.module or ''
        for a in nodo.names:
            completo = f'{modulo}.{a.name}' if modulo else a.name
            self.alias[a.asname or a.name] = completo
            tipo = _tipo_de_modulo(completo) if nodo.level == 0 else None
            if tipo:
                self._apunta(nodo, f'from {modulo} import {a.name}', tipo)

    def _resuelto(self, nombre):
        cabeza, _, resto = nombre.partition('.')
        base = self.alias.get(cabeza, cabeza)
        return f'{base}.{resto}' if resto else base

    def visit_Call(self, nodo):
        nombre = _nombre(nodo.func)
        if nombre:
            completo = self._resuelto(nombre)
            ultimo = completo.rsplit('.', 1)[-1]
            sin_texto = not (nodo.args and isinstance(nodo.args[0], ast.Constant) and isinstance(nodo.args[0].value, str))
            if completo in INTEGRADAS and nombre == completo:
                self._apunta(nodo, f'{completo}()', INTEGRADAS[completo])
            elif OS.match(completo):
                self._apunta(nodo, f'{completo}()', 'proceso')
            elif completo == 'importlib.import_module':
                if sin_texto:
                    self._apunta(nodo, 'importlib.import_module(texto variable)', 'código')
            elif BASE64.match(ultimo) and (completo.startswith(('base64.', 'binascii.')) or nombre == ultimo):
                self._apunta(nodo, f'{completo}()', 'código')
            elif NO_ABRE.match(completo):
                pass
            elif _tipo_de_modulo(completo):
                self._apunta(nodo, f'{completo}()', _tipo_de_modulo(completo))
            elif ultimo in ASYNCIO and '.' in nombre:
                self._apunta(nodo, f'.{ultimo}()', ASYNCIO[ultimo])
        self.generic_visit(nodo)

    def visit_Constant(self, nodo):
        if isinstance(nodo.value, (str, bytes)):
            texto = nodo.value.decode('latin-1') if isinstance(nodo.value, bytes) else nodo.value
            if TEXTO_BASE64.match(texto) and len(set(texto)) > 20:
                self._apunta(nodo, 'texto que parece base64', 'código')


def inventario(raiz=RAIZ):
    """Todos los puntos del código de la aplicación: [{fichero, linea, donde, que, tipo}]."""
    puntos = []
    for fichero in ficheros(raiz):
        visita = _Visita(fichero.relative_to(raiz).as_posix())
        visita.visit(ast.parse(fichero.read_text(encoding='utf-8'), filename=str(fichero)))
        puntos += visita.puntos
    return puntos


def clave(punto):
    return punto['fichero'], punto['donde'], punto['que']


def lista_revisada(ruta=LISTA):
    """{(fichero, donde, que): (veces, motivo)} de la lista revisada."""
    revisados = {}
    for p in tomllib.loads(ruta.read_text(encoding='utf-8')).get('punto', []):
        if not str(p.get('motivo', '')).strip():
            raise ValueError(f'{ruta.name}: falta el motivo de {p}')
        revisados[(p['fichero'], p.get('donde', ''), p['que'])] = (int(p.get('veces', 1)), p['motivo'].strip())
    return revisados


def compara(puntos, revisados):
    """(nuevos: los puntos que la lista no tiene, sobran: [(clave, cuántos)] de la lista que ya no están)."""
    vistos = Counter(clave(p) for p in puntos)
    nuevos, contados = [], Counter()
    for p in puntos:
        k = clave(p)
        contados[k] += 1
        if contados[k] > revisados.get(k, (0, ''))[0]:
            nuevos.append(p)
    sobran = [(k, veces - vistos[k]) for k, (veces, _) in sorted(revisados.items()) if vistos[k] < veces]
    return nuevos, sobran


def examen(raiz=RAIZ, ruta=LISTA):
    """El resultado completo, como lo guarda --json."""
    puntos = inventario(raiz)
    revisados = lista_revisada(ruta)
    nuevos, sobran = compara(puntos, revisados)
    nuevos_ids = {id(p) for p in nuevos}
    for p in puntos:
        p['revisado'] = id(p) not in nuevos_ids
        p['motivo'] = revisados.get(clave(p), (0, ''))[1] if p['revisado'] else ''
    return {'herramienta': 'nucleo/puertas_traseras.py (ast)', 'que_cuenta': QUE_CUENTA,
            'ficheros': len(list(ficheros(raiz))), 'puntos': puntos, 'nuevos': nuevos,
            'sobran': [{'fichero': k[0], 'donde': k[1], 'que': k[2], 'veces': n} for k, n in sobran]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--json', help='Deja el resultado en este fichero (JSON).')
    args = parser.parse_args(argv)
    resultado = examen()
    if args.json:
        Path(args.json).write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'{len(resultado["puntos"])} puntos de {QUE_CUENTA} en {resultado["ficheros"]} ficheros; '
          f'{len(resultado["nuevos"])} sin revisar, {len(resultado["sobran"])} en la lista que ya no están.')
    for p in resultado['nuevos']:
        print(f'  SIN REVISAR  {p["fichero"]}:{p["linea"]} ({p["donde"] or "módulo"}): {p["que"]} [{p["tipo"]}]')
    for p in resultado['sobran']:
        print(f'  YA NO ESTÁ   {p["fichero"]} ({p["donde"] or "módulo"}): {p["que"]}')
    return 1 if resultado['nuevos'] or resultado['sobran'] else 0


if __name__ == '__main__':
    sys.exit(main())
