"""
Los nombres y los textos de la configuración de Nagios, tal y como los lee Nagios:

- Un «;» sin «\\» delante empieza un comentario: va como «\\;». Una «\\» al final de una línea la une con la siguiente:
  ningún valor acaba en «\\», y ninguno lleva un salto de línea.
- Los nombres de los objetos, sin los caracteres que Nagios no admite (illegal_object_name_chars): solo minúsculas sin
  tildes, cifras, «.», «_» y «-». Los de los servicios (service_description), también con mayúsculas, espacios, «:» y
  «/».
- En una orden, los argumentos van separados por «!» y Nagios cambia las macros ($...$) que lleven: dentro de un
  argumento, «!» va como «\\!» y «$» como «$$». Las comillas, la «\\» y los espacios no van en un argumento: la orden
  se lanza con la shell.
- Los textos libres (display_name, alias, notes...) acaban tal cual en las órdenes de los avisos (las macros
  $HOSTALIAS$, $HOSTNOTES$...): van sin los caracteres que la shell o Nagios interpretan (` $ " ' \\ < >).
"""
import re
import unicodedata
from urllib.parse import quote

from .tablas import LARGO_DESCRIPCION, LARGO_NOMBRE

# los de control, los de formato y los saltos de línea y de párrafo de Unicode: como un espacio
_CONTROL = frozenset({'Cc', 'Cf', 'Zl', 'Zp'})
_FUERA_DEL_TEXTO = str.maketrans('', '', '`$"\'\\<>')
_NO_VA_EN_UN_ARGUMENTO = frozenset('\'"\\`')
_NO_VA_EN_UNA_URL = frozenset('$\'"\\`')
_PORCENTAJE_SUELTO = re.compile(r'%(?![0-9A-Fa-f]{2})')
_MACRO = re.compile(r'[A-Z][A-Z0-9_]*')


def _sin_tildes(texto):
    """Sin tildes ni diéresis («Cámara» → «Camara»): lo demás que no es ASCII se queda (y lo cambia quien llama)."""
    return ''.join(c for c in unicodedata.normalize('NFKD', str(texto or '')) if not unicodedata.combining(c))


def _raro(c):
    return c.isspace() or unicodedata.category(c) in _CONTROL


def nombre(texto, largo=LARGO_NOMBRE):
    """El nombre de un objeto (sin el prefijo): «Cámara IP 1» → «camara-ip-1». 'sin-nombre' si no queda nada."""
    t = re.sub(r'[^a-z0-9._-]+', '-', _sin_tildes(texto).lower())
    t = re.sub(r'\.{2,}', '.', re.sub(r'-{2,}', '-', t))
    return t.strip('-.')[:largo].strip('-.') or 'sin-nombre'


def descripcion(texto, largo=LARGO_DESCRIPCION):
    """El nombre de un servicio (service_description): letras sin tildes, cifras, espacios, «.», «_», «:», «/» y
    «-», hasta 80. 'Servicio' si no queda nada."""
    t = re.sub(r'[^A-Za-z0-9 ._:/-]', '-', _sin_tildes(texto))
    t = re.sub(r'-{2,}', '-', re.sub(r' {2,}', ' ', t))
    return t.strip(' -')[:largo].strip(' -') or 'Servicio'


def plano(valor, largo=None):
    """En una línea: los caracteres de control y los saltos, como espacios, y los espacios seguidos, como uno."""
    t = ''.join(' ' if unicodedata.category(c) in _CONTROL else c for c in str(valor or ''))
    t = ' '.join(t.split())
    return t[:largo].rstrip() if largo else t


def texto(valor, largo):
    """Un texto libre (display_name, alias, notes...): en una línea, sin ` $ " ' \\ < >, hasta largo y con «;» como
    «\\;». '' si no queda nada (entonces no se escribe)."""
    t = ' '.join(plano(valor).translate(_FUERA_DEL_TEXTO).split())
    return t[:largo].rstrip().replace(';', '\\;')


def ruta_de_url(ruta):
    """La ruta de una URL, con «%» delante de lo que no puede ir tal cual (comillas, «$», espacios, tildes...): «/» si
    está vacía."""
    ruta = quote(_PORCENTAJE_SUELTO.sub('%25', ruta or '') or '/', safe="/:@!&()*+,;=-._~%")
    return ruta if ruta.startswith('/') else f'/{ruta}'


def url_de_nota(url):
    """Una URL de notes_url o action_url, con «;» como «\\;». ValueError si lleva espacios, saltos, comillas, «$» o
    «\\» (no debería: las arma la exportación)."""
    if not url:
        return ''
    if any(_raro(c) or c in _NO_VA_EN_UNA_URL for c in url):
        raise ValueError(f'Esa URL no puede ir en la configuración de Nagios: {url!r}')
    return url.replace(';', '\\;')


class Macro(str):
    """Una macro de Nagios ($HOSTADDRESS$, $USER201$...): va tal cual en los argumentos de una orden."""


def macro(nombre_de_la_macro):
    if not _MACRO.fullmatch(nombre_de_la_macro):
        raise ValueError(f'No es el nombre de una macro de Nagios: {nombre_de_la_macro!r}')
    return Macro(f'${nombre_de_la_macro}$')


def argumento(valor):
    """Un argumento de una orden: «$» como «$$», «!» como «\\!» y «;» como «\\;». ValueError si lleva espacios,
    saltos, comillas o «\\»."""
    valor = str(valor)
    if not valor or any(_raro(c) or c in _NO_VA_EN_UN_ARGUMENTO for c in valor):
        raise ValueError(f'Eso no puede ir en un argumento de una orden de Nagios: {valor!r}')
    return valor.replace('$', '$$').replace('!', '\\!').replace(';', '\\;')


def orden(comando, *args):
    """La check_command: la orden y sus argumentos («inv-ssh!$HOSTADDRESS$!22»)."""
    return '!'.join([comando, *(a if isinstance(a, Macro) else argumento(a) for a in args)])


def linea(directiva, valor):
    """Una línea de una definición, con el valor en la columna 28. ValueError si el valor está vacío, lleva un salto
    o acaba en «\\»."""
    valor = str(valor)
    if not valor or '\n' in valor or '\r' in valor or valor.endswith('\\'):
        raise ValueError(f'Ese valor no puede ir en la configuración de Nagios: {directiva} {valor!r}')
    return f'    {directiva.ljust(23)} {valor}'
