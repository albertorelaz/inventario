"""
El fabricante de una tarjeta de red por su MAC, sin internet: los primeros dígitos de la MAC son los que el IEEE
reparte a cada fabricante, y la lista de quién tiene cada uno la trae arp-scan (/usr/share/arp-scan/ieee-oui.txt, en
la imagen: lo usa el escáner). Es un fichero de texto, una línea por prefijo («<prefijo en hexadecimal><TAB><nombre>»),
con los tres tamaños que reparte el IEEE: MA-L (6 cifras, los bloques grandes), MA-M (7) y MA-S (9, los pequeños, que
van dentro de un MA-L del propio IEEE). Manda el más largo que case. Se lee una vez por proceso, al pedir el primero.

Otro fichero (el del paquete ieee-data convertido, uno propio...) con el mismo formato: INVENTARIO_OUI en el .env.

Una MAC con el bit «administrada localmente» (el segundo por la derecha del primer byte: 02:, 06:, 0A:, 0E:, x2, x6,
xA, xE...) no es de ningún fabricante: la ponen el sistema (las aleatorias de los móviles y portátiles en una wifi),
una máquina virtual o un contenedor. Si no está en la lista, se dice eso.

Al revés, de un nombre a sus prefijos (prefijos_de): «Buscar» y el buscador de arriba encuentran lo que tiene una MAC
de un fabricante escribiendo un trozo de su nombre.
"""
import re
import unicodedata
from functools import lru_cache

from django.conf import settings
from django.db.models import F, Q
from django.db.models.functions import Left
from django.db.models.lookups import In

LOCAL = 'MAC aleatoria o local'
RE_NO_HEX = re.compile(r'[^0-9A-Fa-f]')


def limpia(mac):
    """'aa:bb:cc:Dd:ee:FF', 'AA-BB-...', 'aabb.ccdd.eeff' -> 'AABBCCDDEEFF' ('' si no parece una MAC)."""
    hexa = RE_NO_HEX.sub('', str(mac or '')).upper()
    return hexa if len(hexa) == 12 else ''


@lru_cache(maxsize=4)
def _tabla(ruta):
    """({prefijo: fabricante}, largos de prefijo de mayor a menor) del fichero; vacía si no se puede leer."""
    prefijos = {}
    try:
        with open(ruta, encoding='utf-8', errors='replace') as f:
            for linea in f:
                prefijo, _, nombre = linea.partition('\t')
                prefijo, nombre = prefijo.strip().upper(), nombre.strip()
                if nombre and 6 <= len(prefijo) <= 12 and not RE_NO_HEX.search(prefijo):
                    prefijos[prefijo] = nombre[:100]
    except OSError:
        pass
    return prefijos, sorted({len(p) for p in prefijos}, reverse=True)


def tabla():
    return _tabla(settings.INVENTARIO_OUI)


def es_local(mac):
    """La MAC la administra alguien que no es el fabricante (aleatoria, de una virtual...)."""
    m = limpia(mac)
    return bool(m) and bool(int(m[:2], 16) & 0x02)


def registrado(mac):
    """El fabricante al que el IEEE dio el prefijo de la MAC ('' si no está en la lista o no es una MAC)."""
    m = limpia(mac)
    if not m:
        return ''
    prefijos, largos = tabla()
    for largo in largos:
        nombre = prefijos.get(m[:largo])
        if nombre:
            return nombre
    return ''


def fabricante(mac):
    """Lo que se enseña junto a una MAC: su fabricante, «MAC aleatoria o local» si no es de ninguno, o '' si no se
    sabe (o no es una MAC)."""
    return registrado(mac) or (LOCAL if es_local(mac) else '')


# Buscar por el fabricante de la MAC: una palabra de «Buscar» (o lo escrito en el buscador de arriba) que está en el
# nombre de algún fabricante de la lista encuentra lo que tiene una MAC con uno de sus prefijos. Una marca tiene
# decenas de prefijos: se buscan todos de una vez, por su tamaño (el principio de la MAC como texto, de 6, 7 o 9
# cifras, entre los de ese tamaño: a PostgreSQL le cuesta menos que una expresión regular), en la misma consulta. Con
# menos de MIN_LETRAS_FABRICANTE letras no se mira (una palabra corta está en cientos de nombres) y, si los prefijos
# pasan de MAX_PREFIJOS_FABRICANTE («systems», «technology»...), tampoco: la palabra se busca solo en lo demás.
MIN_LETRAS_FABRICANTE = 4
MAX_PREFIJOS_FABRICANTE = 300


def normaliza(texto):
    """'Compañía Óptica' -> 'compania optica' (sin tildes ni mayúsculas, como unaccent + lower)."""
    return ''.join(c for c in unicodedata.normalize('NFKD', str(texto)) if not unicodedata.combining(c)).lower()


@lru_cache(maxsize=4)
def _indice(ruta):
    """De la lista: ({nombre sin tildes: [sus prefijos]}, {prefijo MA-L: [los prefijos más largos dentro de él]})."""
    prefijos, _ = _tabla(ruta)
    por_nombre, dentro = {}, {}
    for prefijo, nombre in prefijos.items():
        por_nombre.setdefault(normaliza(nombre), []).append(prefijo)
        if len(prefijo) > 6:
            dentro.setdefault(prefijo[:6], []).append(prefijo)
    return por_nombre, dentro


@lru_cache(maxsize=512)
def _prefijos_de(ruta, palabra):
    por_nombre, dentro = _indice(ruta)
    nombres = {n for n in por_nombre if palabra in n}
    if not nombres:
        return None
    incluidos = sorted(p for n in nombres for p in por_nombre[n])
    if len(incluidos) > MAX_PREFIJOS_FABRICANTE:
        return None
    # manda el prefijo más largo: un bloque MA-M o MA-S de otro fabricante dentro de uno de estos no es de este
    suyos = set(incluidos)
    nombre_de = _tabla(ruta)[0]
    excluidos = sorted({q for p in incluidos for q in dentro.get(p[:6], ())
                        if len(q) > len(p) and q.startswith(p) and q not in suyos
                        and normaliza(nombre_de[q]) not in nombres})
    if len(incluidos) + len(excluidos) > MAX_PREFIJOS_FABRICANTE:
        return None
    return tuple(p.lower() for p in incluidos), tuple(q.lower() for q in excluidos)


def prefijos_de(palabra):
    """
    Los prefijos (en minúsculas, sin separadores) de los fabricantes en cuyo nombre está la palabra, sin tildes ni
    mayúsculas: (los suyos, los de otros dentro de ellos, que no cuentan). Todos los tamaños de la lista (MA-L, MA-M
    y MA-S), como en `registrado`: una MAC es del fabricante de su prefijo más largo. None si la palabra tiene menos
    de MIN_LETRAS_FABRICANTE letras, no está en ningún nombre o sale a más de MAX_PREFIJOS_FABRICANTE prefijos. Se
    calcula una vez por proceso y palabra.
    """
    palabra = normaliza((palabra or '').strip())
    if sum(c.isalpha() for c in palabra) < MIN_LETRAS_FABRICANTE:
        return None
    return _prefijos_de(settings.INVENTARIO_OUI, palabra)


def condicion_fabricante(palabra, campo):
    """La condición para una consulta: `campo` (la MAC como texto, en minúsculas y sin separadores: «texto_mac»)
    empieza por uno de los prefijos de los fabricantes de la palabra (prefijos_de), o None si no los hay."""
    prefijos = prefijos_de(palabra)
    if not prefijos:
        return None
    incluidos, excluidos = prefijos
    condicion = _empieza_por(campo, incluidos)
    if excluidos:
        condicion &= ~_empieza_por(campo, excluidos)
    return condicion


def _empieza_por(campo, prefijos):
    """`campo` empieza por uno de los prefijos: su principio, de cada tamaño, está entre los de ese tamaño."""
    condicion = Q()
    for largo in sorted({len(p) for p in prefijos}):
        condicion |= Q(In(Left(F(campo), largo), sorted(p for p in prefijos if len(p) == largo)))
    return condicion
