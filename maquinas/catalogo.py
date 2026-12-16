"""
Casar lo escrito o lo detectado con los catálogos de fabricantes y de sistemas operativos. Lo usan el
descubrimiento (descubrimiento/catalogo.py: lo que propone en la cola y en el alta), el fabricante de la tarjeta de
una MAC y las plantillas.

- Fabricante: el del catálogo cuyo nombre, o uno de sus «Textos que lo identifican», es el texto, comparando sin
  mayúsculas, tildes, signos ni la forma jurídica («Inc.», «S.L.»...); si no hay ninguno igual, el nombre (o texto)
  más largo del catálogo por el que empieza, palabra a palabra («Dell» para «Dell EMC», pero no «HP» para «HPE», que
  es otra empresa). Si dos se escriben igual, el más antiguo.
- Sistema operativo: con exacto (las plantillas), el que se llama así o tiene ese texto, sin mayúsculas, tildes ni
  signos; sin exacto (el descubrimiento), además, el más largo por el que empieza lo detectado, palabra a palabra
  («Windows 10 Pro» para «Microsoft Windows 10 Pro 22H2» si tiene el texto «Microsoft Windows 10 Pro»). Aquí no se
  quita la forma jurídica, y los puntos separan («Debian 12.5» no es «Debian 125»), así que cada número de una versión
  cuenta entero: «FortiOS 7.4.1» no es el principio de «FortiOS 7.4.12». Si no casa con ninguno, None: el
  descubrimiento lo enseña como «Sin clasificar». Los Fortinet y Palo Alto leídos por SNMP o por la API no pasan por
  aquí: van con su versión exacta (escaner/snmp/catalogo.py).
- La MAC: el fabricante de la tarjeta según sus primeros dígitos (la lista de arp-scan del escáner), como texto; y
  de_la_tarjeta(), ese texto casado con el catálogo (el Fabricante, o el texto si no casa con ninguno).

Fabricantes y Sistemas leen el catálogo entero en una consulta: para muchas filas, se crea uno y se pasa a cada
llamada (catalogo=). Lo que se da de alta mientras se usa (la lectura SNMP, que crea lo que no está) entra con anade().
Antes de dar de alta uno, la lectura SNMP mira también parecidos(): los que pueden ser el mismo aunque no casen.
"""
import re
import unicodedata

from escaner import sondas

# lo que se quita del final del nombre de un fabricante al compararlo (ya sin puntos: «S.L.» es «sl»)
FORMAS_JURIDICAS = {
    'inc', 'incorporated', 'corp', 'corporation', 'co', 'company', 'ltd', 'limited', 'llc', 'llp', 'plc', 'gmbh', 'ag',
    'kg', 'sa', 'sau', 'sl', 'slu', 'sll', 'sc', 'scp', 'cb', 'srl', 'spa', 'sas', 'sarl', 'bv', 'nv', 'oy', 'oyj',
    'ab', 'as', 'asa', 'aps', 'kk', 'pty', 'pte', 'lda', 'sro', 'zoo', 'bhd', 'sdn',
}
SIN_CLASIFICAR = 'Sin clasificar'
# el campo de los «Textos que lo identifican» de un fabricante o un sistema operativo
CAMPO_TEXTOS = 'textos'


def _sin_tildes(texto):
    return unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode().lower()


# números de serie que ponen los fabricantes cuando no ponen ninguno, y los que se escriben a mano cuando no se sabe
# (sin mayúsculas, tildes, espacios ni signos): ni identifican un equipo ni se repiten (Maquina.clean() los deja vacíos)
RELLENO = {
    'tobefilledbyoem', 'defaultstring', 'systemserialnumber', 'chassisserialnumber', 'baseboardserialnumber',
    'serialnumber', 'notspecified', 'notapplicable', 'notavailable', 'none', 'null', 'unknown', 'invalid', 'empty',
    'oem', 'default', '0123456789', '123456789', '1234567890', 'xxxxxxxxxx', 'nodata',
    'sinserie', 'sinnumero', 'sinnumerodeserie', 'sinns', 'notiene', 'nodisponible', 'desconocido', 'pendiente',
    'ninguno', 'nose',
}
MINIMO_SERIE = 4


def serie_util(texto):
    """El nº de serie si sirve para reconocer el equipo; '' si es de relleno o demasiado corto."""
    texto = (texto or '').strip()
    clave = re.sub(r'[^a-z0-9]', '', _sin_tildes(texto))
    if len(clave) < MINIMO_SERIE or clave in RELLENO or len(set(clave)) == 1:      # «0000000», «XXXXXXXX»
        return ''
    return texto


def normaliza(texto):
    """'Nimbo Redes, S.L.' -> 'nimbo redes': sin mayúsculas, tildes ni signos, y sin la forma jurídica del final."""
    palabras = re.sub(r'[^a-z0-9]+', ' ', _sin_tildes(texto).replace('.', '')).split()
    while palabras and palabras[-1] in FORMAS_JURIDICAS:
        palabras.pop()
    return ' '.join(palabras)


def normaliza_sistema(texto):
    """'Debian GNU/Linux 12.5' -> 'debian gnu linux 12 5': sin mayúsculas, tildes ni signos (los puntos separan)."""
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', _sin_tildes(texto)).split())


def separa(texto):
    """Los «Textos que lo identifican» escritos separados por comas, limpios y sin repetir (sin mirar mayúsculas)."""
    vistos, salida = set(), []
    for t in str(texto or '').split(','):
        t = ' '.join(t.split())
        if t and t.lower() not in vistos:
            vistos.add(t.lower())
            salida.append(t)
    return salida


def limpia(texto):
    """'a,  b ,,A' -> 'a, b': como se guardan los «Textos que lo identifican»."""
    return ', '.join(separa(texto))


def textos_de(objeto):
    """Sus «Textos que lo identifican» (una lista, o un texto separado por comas)."""
    valor = getattr(objeto, CAMPO_TEXTOS, None)
    if not valor:
        return []
    return separa(', '.join(str(t) for t in valor) if isinstance(valor, (list, tuple)) else valor)


def _juntas(clave):
    """'palo alto networks' -> {'palo', 'paloalto', 'paloaltonetworks'}: sus primeras palabras, juntas."""
    salida, junto = set(), ''
    for palabra in clave.split():
        junto += palabra
        salida.add(junto)
    return salida


class _Catalogo:
    """Los objetos de un catálogo por su nombre y sus textos ya normalizados (una consulta para todos)."""
    normaliza = staticmethod(normaliza)

    def __init__(self, objetos):
        self.exactos = {}
        self.objetos = []           # todos, del más antiguo al más nuevo: también el que no gana ninguna clave
        for o in objetos:
            self.objetos.append(o)
            for texto in (o.nombre, *textos_de(o)):
                clave = self.normaliza(texto)
                if clave:
                    self.exactos.setdefault(clave, o)       # si dos se escriben igual, el más antiguo
        self.por_largo = sorted(self.exactos.items(), key=lambda par: -len(par[0]))

    def anade(self, objeto):
        """Uno recién dado de alta (la lectura SNMP: escaner/snmp/catalogo.py), sin volver a leer el catálogo: si su
        nombre o un texto suyo ya identifica a otro, gana el otro, como al leerlo."""
        if all(o is not objeto and (o.pk is None or o.pk != objeto.pk) for o in self.objetos):
            self.objetos.append(objeto)
        for texto in (objeto.nombre, *textos_de(objeto)):
            clave = self.normaliza(texto)
            if clave:
                self.exactos.setdefault(clave, objeto)
        self.por_largo = sorted(self.exactos.items(), key=lambda par: -len(par[0]))

    def busca(self, texto, exacto=False):
        """El que se escribe igual o, sin exacto, el más largo por el que empieza el texto (palabra a palabra: «hp»
        no vale para «hpe»). None si no hay ninguno."""
        clave = self.normaliza(texto)
        if not clave:
            return None
        if clave in self.exactos:
            return self.exactos[clave]
        if exacto:
            return None
        return next((o for nombre, o in self.por_largo if clave.startswith(nombre + ' ')), None)

    def parecidos(self, texto):
        """Los que pueden ser el del texto aunque busca() no lo encuentre, por su nombre o un texto suyo, palabra a
        palabra y sin mirar los espacios: escrito con otros espacios («Forti net», «PaloAlto Networks» para «Palo Alto
        Networks»), uno que empieza por el texto («Cisco Systems» para «Cisco», el nombre corto que da el número de
        empresa de un equipo) o uno por el que empieza («Paloalto» para «Palo Alto Networks»); no «HPE» para «HP».
        Para no dar de alta otro igual (la lectura SNMP: escaner/snmp/catalogo.py). Del más antiguo al más nuevo, sin
        repetir; [] si ninguno."""
        clave = self.normaliza(texto)
        if not clave:
            return []
        suyas, junta = _juntas(clave), clave.replace(' ', '')
        vistos = {}
        for nombre, o in self.exactos.items():
            if nombre.replace(' ', '') in suyas or junta in _juntas(nombre):
                vistos.setdefault(id(o), o)
        return sorted(vistos.values(), key=lambda o: (o.pk is None, o.pk or 0))


class Fabricantes(_Catalogo):
    """Los fabricantes del catálogo, por su nombre y sus textos ya normalizados (una consulta para todos)."""

    def __init__(self, fabricantes=None):
        if fabricantes is None:
            from .models import Fabricante
            fabricantes = Fabricante.objects.order_by('pk')
        super().__init__(fabricantes)


class Sistemas(_Catalogo):
    """Los sistemas operativos del catálogo, por su nombre y sus textos ya normalizados (una consulta para todos)."""
    normaliza = staticmethod(normaliza_sistema)

    def __init__(self, sistemas=None):
        if sistemas is None:
            from .models import SistemaOperativo
            sistemas = SistemaOperativo.objects.order_by('pk')
        super().__init__(sistemas)


def fabricante(texto, catalogo=None):
    """El Fabricante del catálogo de un texto (escrito, detectado o el de una MAC), o None."""
    return (Fabricantes() if catalogo is None else catalogo).busca(texto)


def sistema_operativo(texto, exacto=False, catalogo=None):
    """El SistemaOperativo del catálogo de un texto: con exacto, el que se llama así o tiene ese texto (las
    plantillas); sin él, además, el más largo por el que empieza (lo detectado). None si no casa con ninguno."""
    return (Sistemas() if catalogo is None else catalogo).busca(texto, exacto=exacto)


def de_la_mac(mac, prefijos=None):
    """El fabricante de la tarjeta según los primeros dígitos de la MAC: {prefijo de 6 cifras: texto} si se da (las
    pruebas) o la lista de arp-scan del escáner (escaner/sondas.fabricante). '' si no se sabe."""
    if not mac:
        return ''
    if prefijos is None:
        return sondas.fabricante(mac)
    return prefijos.get(sondas.mac_limpia(mac)[:6], '')


def de_la_tarjeta(mac, catalogo=None, prefijos=None):
    """El fabricante de la tarjeta de una MAC: el del catálogo que casa con el texto de sus primeros dígitos
    (de_la_mac y fabricante()) o, si no casa con ninguno, ese texto; '' si no se sabe. Para muchas MACs, el catálogo
    se lee una vez y se pasa (catalogo=)."""
    texto = de_la_mac(mac, prefijos)
    if not texto:
        return ''
    return fabricante(texto, catalogo) or texto
