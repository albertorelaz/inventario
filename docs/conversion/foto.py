"""
La foto de una base: todas sus tablas (sin las de Django que no son del inventario), fila a fila y columna a columna,
en un JSON. Se lanza con cualquiera de los dos códigos (el de antes de convertir y el de después), con la base en
INVENTARIO_BD:

    python manage.py shell -c "exec(open('docs/conversion/foto.py').read())" -- fichero.json

(el fichero, en FOTO). Cada fila va por su clave primaria; los valores, como los devuelve psycopg y pasados a texto los
que JSON no sabe escribir (fechas, decimales, redes...).
"""
import json
import os

from django.db import connection

FUERA = {'django_migrations', 'django_session'}


def _texto(valor):
    if valor is None or isinstance(valor, (bool, int, str)):
        return valor
    if isinstance(valor, float):
        return repr(valor)
    if isinstance(valor, (list, tuple)):
        return [_texto(v) for v in valor]
    if isinstance(valor, dict):
        return {k: _texto(v) for k, v in valor.items()}
    return str(valor)


def foto():
    salida = {}
    with connection.cursor() as c:
        c.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
                  "AND table_type = 'BASE TABLE' ORDER BY table_name")
        tablas = [t for (t,) in c.fetchall() if t not in FUERA]
        for tabla in tablas:
            c.execute("""SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid
                         AND a.attnum = ANY(i.indkey) WHERE i.indrelid = %s::regclass AND i.indisprimary""", [tabla])
            clave = [n for (n,) in c.fetchall()]
            c.execute(f'SELECT * FROM "{tabla}"')
            columnas = [d.name for d in c.description]
            filas = {}
            for fila in c.fetchall():
                datos = dict(zip(columnas, (_texto(v) for v in fila)))
                k = '|'.join(str(datos[n]) for n in clave) if clave else json.dumps(datos, sort_keys=True)
                filas[k] = datos
            salida[tabla] = {'columnas': columnas, 'filas': filas}
    return salida


with open(os.environ['FOTO'], 'w', encoding='utf-8') as f:
    json.dump(foto(), f, ensure_ascii=False, sort_keys=True)
print(f'Foto: {os.environ["FOTO"]}')
