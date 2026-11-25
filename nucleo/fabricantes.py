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
"""
import re
from functools import lru_cache

from django.conf import settings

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
