"""
Los nombres y los textos de la configuración de Nagios, tal y como los lee Nagios:

- Un «;» sin «\\» delante empieza un comentario: va como «\\;». Una «\\» al final de una línea la une con la siguiente:
  ningún valor acaba en «\\», y ninguno lleva un salto de línea.
- Los nombres de los objetos, sin los caracteres que Nagios no admite (illegal_object_name_chars): solo minúsculas sin
  tildes, cifras, «.», «_» y «-». Los de los servicios (service_description), también con mayúsculas, espacios, «:» y
  «/».
- En una orden, los argumentos van separados por «!» y Nagios cambia las macros ($...$) que lleven: dentro de un
  argumento, «!» va como «\\!» y «$» como «$$». La orden se lanza con la shell: un argumento que va entre comillas
  simples en la orden (las rutas de las URL) no lleva comillas, «\\» ni espacios; uno que va sin ellas (IPs, nombres
  de máquina, puertos...), solo letras sin tildes, cifras, «.», «_», «:» y «-». Lo mismo, la IP o el nombre de cada
  equipo (address), que llega a las órdenes como $HOSTADDRESS$.
- Los textos libres (display_name, alias, notes...) y las URL de notes_url y action_url acaban tal cual en las
  órdenes que escriba quien administra Nagios (las macros $HOSTALIAS$, $HOSTNOTES$, $HOSTACTIONURL$...), que la shell
  puede lanzar sin comillas. Por eso un texto solo lleva letras y cifras (de cualquier idioma), espacios y «. , : / @
  + = _ - · « » º ª»: nada que la shell o Nagios interpreten (ni ; | & ( ) { } [ ] # ~ * ? ! % ` $ " ' \\ < > ni
  saltos de línea). Una URL lleva con «%» delante todo lo demás, menos los corchetes de una IPv6. Los espacios sí
  separan palabras: quien use esas macros en sus órdenes, mejor entre comillas dobles.
"""
import re
import unicodedata
from urllib.parse import quote

from .tablas import COMANDOS, LARGO_DESCRIPCION, LARGO_NOMBRE

# los de control, los de formato y los saltos de línea y de párrafo de Unicode: como un espacio
_CONTROL = frozenset({'Cc', 'Cf', 'Zl', 'Zp'})
# lo único que va en un texto libre: letras y cifras de cualquier idioma, espacios y unos pocos signos que la shell no
# interpreta (lo demás, como un espacio)
_FUERA_DEL_TEXTO = re.compile(r'[^\w .,:/@+=·«»ºª-]')
_NO_VA_EN_UN_ARGUMENTO = frozenset('\'"\\`')
# lo único que va en un argumento sin comillas y en la address de un equipo: nada que la shell interprete
_SIN_COMILLAS = re.compile(r'[A-Za-z0-9._:-]+')
_NO_VA_EN_UNA_URL = frozenset('$\'"\\`')
# lo que va tal cual en una URL de notes_url o action_url (con los corchetes de una IPv6 y los «%» que ya lleva); lo
# demás, con «%» delante
_TAL_CUAL_EN_UNA_URL = ':/@-._%=+,[]'
_PORCENTAJE_SUELTO = re.compile(r'%(?![0-9A-Fa-f]{2})')
_MACRO = re.compile(r'[A-Z][A-Z0-9_]*')


def _sin_tildes(texto):
    """Sin tildes ni diéresis («Cámara» → «Camara»): lo demás que no es ASCII se queda (y lo cambia quien llama)."""
    return ''.join(c for c in unicodedata.normalize('NFKD', str(texto or '')) if not unicodedata.combining(c))


def _raro(c):
    return c.isspace() or unicodedata.category(c) in _CONTROL


def nombre(texto, largo=LARGO_NOMBRE, vacio='sin-nombre'):
    """El nombre de un objeto (sin el prefijo): «Cámara IP 1» → «camara-ip-1». vacio ('sin-nombre') si no queda
    ninguna letra ni cifra."""
    t = re.sub(r'[^a-z0-9._-]+', '-', _sin_tildes(texto).lower())
    t = re.sub(r'\.{2,}', '.', re.sub(r'-{2,}', '-', t))
    t = t.strip('-.')[:largo].strip('-.')
    return t if re.search(r'[a-z0-9]', t) else vacio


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
    """Un texto libre (display_name, alias, notes...): en una línea, hasta largo, solo con letras, cifras, espacios y
    «. , : / @ + = _ - · « » º ª» (lo demás, como un espacio). '' si no queda nada (entonces no se escribe)."""
    t = ' '.join(_FUERA_DEL_TEXTO.sub(' ', unicodedata.normalize('NFC', plano(valor))).split())
    return t[:largo].rstrip()


def comentario(valor):
    """Un texto en un comentario de un .cfg: en una línea y sin «\\» (al final de la línea, la uniría con la
    siguiente)."""
    return plano(valor.replace('\\', ' '))


def ruta_de_url(ruta):
    """La ruta de una URL, con «%» delante de lo que no puede ir tal cual (comillas, «$», espacios, tildes...): «/» si
    está vacía."""
    ruta = quote(_PORCENTAJE_SUELTO.sub('%25', ruta or '') or '/', safe="/:@!&()*+,;=-._~%")
    return ruta if ruta.startswith('/') else f'/{ruta}'


def url_de_nota(url):
    """Una URL de notes_url o action_url, con «%» delante de lo que la shell o Nagios interpretan (; & ( ) ! * ' ? #
    ~...): solo quedan tal cual las letras sin tilde, las cifras, «: / @ - . _ % = + ,» y los corchetes de una IPv6.
    ValueError si lleva espacios, saltos, comillas, «$» o «\\» (no debería: las arma la exportación)."""
    if not url:
        return ''
    if any(_raro(c) or c in _NO_VA_EN_UNA_URL for c in url):
        raise ValueError(f'Esa URL no puede ir en la configuración de Nagios: {url!r}')
    # quote() deja siempre «~» tal cual: también con «%» (detrás de «:» o «=», la shell lo puede cambiar)
    return quote(url, safe=_TAL_CUAL_EN_UNA_URL).replace('~', '%7E')


class Macro(str):
    """Una macro de Nagios ($HOSTADDRESS$, $USER201$...): va tal cual en los argumentos de una orden."""


def macro(nombre_de_la_macro):
    if not _MACRO.fullmatch(nombre_de_la_macro):
        raise ValueError(f'No es el nombre de una macro de Nagios: {nombre_de_la_macro!r}')
    return Macro(f'${nombre_de_la_macro}$')


def argumento(valor, entre_comillas=False):
    """Un argumento de una orden. Sin comillas en la orden, tal cual: ValueError si lleva algo que no sea una letra
    sin tilde, una cifra, «.», «_», «:» o «-». Entre comillas simples, con «$» como «$$», «!» como «\\!» y «;» como
    «\\;»: ValueError si lleva espacios, saltos, comillas o «\\»."""
    valor = str(valor)
    if not entre_comillas:
        if not _SIN_COMILLAS.fullmatch(valor):
            raise ValueError(f'Eso no puede ir en un argumento de una orden de Nagios: {valor!r}')
        return valor
    if not valor or any(_raro(c) or c in _NO_VA_EN_UN_ARGUMENTO for c in valor):
        raise ValueError(f'Eso no puede ir en un argumento de una orden de Nagios: {valor!r}')
    return valor.replace('$', '$$').replace('!', '\\!').replace(';', '\\;')


def orden(comando, *args):
    """La check_command: la orden y sus argumentos («inv-ssh!$HOSTADDRESS$!22»). Cada uno, entre comillas o no según
    vaya en la línea de la orden (tablas.COMANDOS)."""
    linea_de_la_orden = dict(COMANDOS)[comando]
    return '!'.join([comando, *(a if isinstance(a, Macro) else argumento(a, f"'$ARG{n}$'" in linea_de_la_orden)
                                for n, a in enumerate(args, 1))])


def direccion(valor):
    """La address de un equipo: una IP o un nombre de máquina. ValueError si lleva algo que no sea una letra sin
    tilde, una cifra, «.», «_», «:» o «-» (no debería: la arma la exportación)."""
    if not _SIN_COMILLAS.fullmatch(valor or ''):
        raise ValueError(f'Esa IP o ese nombre no puede ir en la configuración de Nagios: {valor!r}')
    return valor


def linea(directiva, valor):
    """Una línea de una definición, con el valor en la columna 28. ValueError si el valor está vacío, lleva un salto
    o acaba en «\\»."""
    valor = str(valor)
    if not valor or '\n' in valor or '\r' in valor or valor.endswith('\\'):
        raise ValueError(f'Ese valor no puede ir en la configuración de Nagios: {directiva} {valor!r}')
    return f'    {directiva.ljust(23)} {valor}'
