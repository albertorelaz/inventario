"""
Cómo se casa lo que detecta el descubrimiento con el inventario. Solo propone: se ve en la cola y rellenará el
alta; un fallo se corrige con los «Textos que lo identifican» del fabricante.

- Fabricante: el del catálogo cuyo nombre (o uno de sus textos) es lo detectado, comparando sin mayúsculas, tildes,
  signos ni la forma jurídica («Inc.», «S.L.»...); si no hay ninguno igual, el nombre más largo del catálogo por el que
  empieza lo detectado, palabra a palabra («Dell» para «Dell EMC», pero no «HP» para «HPE», que es otra empresa); si
  tampoco, el de los primeros dígitos de su MAC (la lista de arp-scan de escaner/sondas.fabricante), casado igual.
- Sistema operativo: «Sin clasificar» mientras no haya catálogo de sistemas operativos (lo añade b-maq).
- Segmento: el de su IP.
- La máquina a la que se propone asociarlo: la que ya tiene su MAC (solo se puede asociar a ella); si no,
  la de su mismo nº de serie, sin los de relleno («To be filled by O.E.M.», «Default string», «0», los de menos de 4
  caracteres...); y si no, la que se llama como él.
calcula() lo hace para muchas filas con unas pocas consultas para todas (la lista no hace una por fila).
"""
import ipaddress
import re
import unicodedata
from dataclasses import dataclass

from django.db.models import Q
from django.db.models.functions import Trim, Upper

from escaner import sondas

# los «Textos que lo identifican» del fabricante (los añade b-maq: mientras el campo no exista, solo cuenta el nombre)
CAMPO_TEXTOS = 'textos'
# lo que se quita del final de un nombre al compararlo (ya sin puntos: «S.L.» es «sl»)
FORMAS_JURIDICAS = {
    'inc', 'incorporated', 'corp', 'corporation', 'co', 'company', 'ltd', 'limited', 'llc', 'llp', 'plc', 'gmbh', 'ag',
    'kg', 'sa', 'sau', 'sl', 'slu', 'sll', 'sc', 'scp', 'cb', 'srl', 'spa', 'sas', 'sarl', 'bv', 'nv', 'oy', 'oyj',
    'ab', 'as', 'asa', 'aps', 'kk', 'pty', 'pte', 'lda', 'sro', 'zoo', 'bhd', 'sdn',
}
SIN_CLASIFICAR = 'Sin clasificar'
# números de serie que ponen los fabricantes cuando no ponen ninguno (sin mayúsculas, espacios ni signos)
RELLENO = {
    'tobefilledbyoem', 'defaultstring', 'systemserialnumber', 'chassisserialnumber', 'baseboardserialnumber',
    'serialnumber', 'notspecified', 'notapplicable', 'notavailable', 'none', 'null', 'unknown', 'invalid', 'empty',
    'oem', 'default', '0123456789', '123456789', '1234567890', 'xxxxxxxxxx', 'nodata',
}
MINIMO_SERIE = 4


def normaliza(texto):
    """'Nimbo Redes, S.L.' -> 'nimbo redes': sin mayúsculas, tildes ni signos, y sin la forma jurídica del final."""
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode().lower()
    palabras = re.sub(r'[^a-z0-9]+', ' ', texto.replace('.', '')).split()
    while palabras and palabras[-1] in FORMAS_JURIDICAS:
        palabras.pop()
    return ' '.join(palabras)


def textos_de(fabricante):
    """Sus «Textos que lo identifican» (una lista, o un texto separado por comas), si el campo existe."""
    valor = getattr(fabricante, CAMPO_TEXTOS, None)
    if not valor:
        return []
    return [t for t in (valor if isinstance(valor, (list, tuple)) else str(valor).split(',')) if str(t).strip()]


class Catalogo:
    """Los fabricantes del catálogo, por su nombre y sus textos ya normalizados (una consulta para todos)."""

    def __init__(self, fabricantes=None):
        from maquinas.models import Fabricante
        if fabricantes is None:
            fabricantes = Fabricante.objects.order_by('pk')
        self.exactos = {}
        for f in fabricantes:
            for texto in (f.nombre, *textos_de(f)):
                clave = normaliza(texto)
                if clave:
                    self.exactos.setdefault(clave, f)       # si dos se escriben igual, el más antiguo
        self.por_largo = sorted(self.exactos.items(), key=lambda par: -len(par[0]))

    def busca(self, texto):
        """El fabricante de un texto: el que se escribe igual o, si no, el más largo por el que empieza (palabra a
        palabra: «hp» no vale para «hpe»). None si no hay ninguno."""
        clave = normaliza(texto)
        if not clave:
            return None
        if clave in self.exactos:
            return self.exactos[clave]
        return next((f for nombre, f in self.por_largo if clave.startswith(nombre + ' ')), None)


def de_la_mac(mac, prefijos=None):
    """El fabricante de la tarjeta según los primeros dígitos de la MAC: {prefijo de 6 cifras: texto} si se da (las
    pruebas) o la lista de arp-scan del escáner. '' si no se sabe."""
    if not mac:
        return ''
    if prefijos is None:
        return sondas.fabricante(mac)
    return prefijos.get(sondas.mac_limpia(mac)[:6], '')


def sistema_operativo(detectado):
    """El del catálogo que casa con lo detectado. Sin catálogo de sistemas operativos (b-maq), «Sin clasificar» si se
    detectó algo; '' si no."""
    return SIN_CLASIFICAR if (detectado or '').strip() else ''


def serie_util(texto):
    """El nº de serie si sirve para reconocer el equipo; '' si es de relleno o demasiado corto."""
    texto = (texto or '').strip()
    clave = re.sub(r'[^a-z0-9]', '', texto.lower())
    if len(clave) < MINIMO_SERIE or clave in RELLENO or len(set(clave)) == 1:      # «0000000», «XXXXXXXX»
        return ''
    return texto


@dataclass
class Calculado:
    """Lo que se calcula de un equipo descubierto."""
    fabricante: object = None       # el Fabricante del catálogo
    por: str = ''                   # cómo se encontró: 'detectado' o 'MAC'
    de_la_mac: str = ''             # lo que dice la lista de la MAC (sale si no está en el catálogo)
    sistema: str = ''
    segmento: object = None
    propuesta: object = None        # la máquina a la que se propone asociarlo: la de su MAC, la de su nº de serie
    propuesta_por: str = ''         # o la que se llama como él (si solo hay una): 'MAC', 'nº de serie' o 'nombre'


def segmentos(ips):
    """{pk de la IP: su segmento (el más pequeño de su VRF que la contiene) o None}, con una consulta para todas."""
    from red.models import Segmento, _es_ip
    ips = {ip.pk: ip for ip in ips if ip is not None and _es_ip(ip.direccion)}
    if not ips:
        return {}
    condicion = Q()
    for ip in ips.values():
        condicion |= Q(red__contiene=str(ip.direccion.ip), vrf_id=ip.vrf_id)
    candidatos = list(Segmento.objects.filter(condicion).order_by())
    salida = {}
    for pk, ip in ips.items():
        dentro = [s for s in candidatos if s.vrf_id == ip.vrf_id and s.red.version == ip.direccion.version
                  and ip.direccion.ip in s.red]
        salida[pk] = max(dentro, key=lambda s: s.red.prefixlen, default=None)
    return salida


def por_mac(equipos):
    """{pk del equipo: la máquina que ya tiene su MAC}, con una consulta para todos: solo se puede asociar a ella (la
    comprobación de datos los lista). Los que ya tienen máquina no se proponen."""
    from maquinas.models import MAC
    from nucleo.campos import normaliza_mac
    macs = {}
    for e in equipos:
        if e.mac and not e.maquina_id:
            macs.setdefault(normaliza_mac(e.mac), []).append(e.pk)
    if not macs:
        return {}
    return {pk: m.maquina for m in MAC.objects.filter(direccion__in=list(macs), maquina__isnull=False)
            .select_related('maquina') for pk in macs.get(normaliza_mac(m.direccion), ())}


def por_serie(equipos):
    """{pk del equipo: la máquina con su nº de serie} (sin los de relleno, sin mayúsculas, y solo si hay una), con una
    consulta para todos. Los que ya tienen máquina no se proponen."""
    from maquinas.models import Maquina
    series = {}
    for e in equipos:
        serie = serie_util(e.num_serie).upper()
        if serie and not e.maquina_id:
            series.setdefault(serie, []).append(e.pk)
    if not series:
        return {}
    maquinas = {}
    for m in Maquina.objects.annotate(serie=Upper(Trim('num_serie'))).filter(serie__in=list(series)).order_by('pk'):
        maquinas.setdefault(m.serie, []).append(m)
    return {pk: unas[0] for serie, unas in maquinas.items() if len(unas) == 1 for pk in series[serie]}


def corto(nombre):
    """'PC01.example.org' -> 'pc01': el nombre del equipo sin el dominio y sin mayúsculas. Un nombre que es una IP
    (alguna herramienta la da cuando no sabe el nombre) no se corta: '10.20.0.5' no es «10»."""
    nombre = str(nombre or '').strip().lower()
    try:
        ipaddress.ip_address(nombre)
        return nombre
    except ValueError:
        return nombre.split('.')[0]


def por_nombre(equipos):
    """{pk del equipo: la máquina que se llama como él} (sin mayúsculas; si no hay ninguna que se llame igual, la que
    tiene su mismo nombre sin el dominio, «pc01» y «pc01.example.org»), solo si hay una, con una consulta para todos.
    Los que ya tienen máquina no se proponen."""
    from django.db.models import Func, TextField, Value
    from django.db.models.functions import Lower

    from maquinas.models import Maquina
    nombres = {e.pk: (e.nombre.strip().lower(), corto(e.nombre)) for e in equipos
               if e.nombre.strip() and not e.maquina_id}
    if not nombres:
        return {}
    buscados = {n for par in nombres.values() for n in par if n}
    sin_dominio = Func(Lower('nombre'), Value('.'), Value(1), function='split_part', output_field=TextField())
    maquinas = list(Maquina.objects.annotate(entero=Lower('nombre'), corto=sin_dominio)
                    .filter(Q(entero__in=buscados) | Q(corto__in=buscados)).order_by('pk')
                    .only('pk', 'nombre', 'tipo'))
    salida = {}
    for pk, (entero, sin) in nombres.items():
        iguales = [m for m in maquinas if m.entero == entero]
        if not iguales and sin:
            iguales = [m for m in maquinas if m.corto == sin]
        if len(iguales) == 1:
            salida[pk] = iguales[0]
    return salida


def calcula(equipos, prefijos=None, catalogo=None):
    """{pk: Calculado} de varios equipos descubiertos (con su IP ya leída: select_related), con cinco consultas para
    todos: el catálogo de fabricantes, los segmentos y las máquinas por su MAC, por nº de serie y por nombre (la que
    se propone para asociarlo: la de su MAC; si no, la de su nº de serie; y si no, la que se llama como él)."""
    equipos = list(equipos)
    if not equipos:
        return {}
    catalogo = catalogo or Catalogo()
    de_ip = segmentos(e.ip for e in equipos if e.ip_id)
    propuestas = {}
    for buscar, por in ((por_mac, 'MAC'), (por_serie, 'nº de serie'), (por_nombre, 'nombre')):
        sin_propuesta = [e for e in equipos if e.pk not in propuestas]
        propuestas.update({pk: (m, por) for pk, m in buscar(sin_propuesta).items()})
    salida = {}
    for e in equipos:
        propuesta, por = propuestas.get(e.pk, (None, ''))
        c = Calculado(sistema=sistema_operativo(e.sistema_detectado), segmento=de_ip.get(e.ip_id),
                      propuesta=propuesta, propuesta_por=por)
        c.fabricante = catalogo.busca(e.fabricante_detectado)
        if c.fabricante is not None:
            c.por = 'detectado'
        else:
            c.de_la_mac = de_la_mac(e.mac, prefijos)
            c.fabricante = catalogo.busca(c.de_la_mac)
            c.por = 'MAC' if c.fabricante is not None else ''
        salida[e.pk] = c
    return salida
