"""
Diagrama físico de la red (en la web, «Vista de cables»): los equipos y los cables que los unen (Enlace), dibujados en
el servidor como SVG en línea, sin librerías, como el de dependencias de las aplicaciones (aplicaciones/grafo.py). La
red de un vistazo, por ubicaciones y segmentos y con niveles al acercarse, es el mapa (conexiones/mapa.py).

Esta parte es solo la geometría, en Python puro y sin consultas: dónde va cada equipo y por dónde pasa cada cable.
Tiene que aguantar redes de cientos de equipos, así que ningún paso compara todos los pares: cada uno cuesta O(V+E) u
O(E log E) por pasada.
1. Cada trozo de la red sin cables con el resto (componente conexa) se coloca aparte, y luego van en estanterías, de
   la más grande a la más pequeña.
2. Arriba va el centro de la red, que se halla podando hojas (los equipos con un solo vecino) hasta que quedan uno o
   dos: en una red en estrella o en árbol, el núcleo. Manda la `raiz` que se pida (la red alrededor de una máquina).
3. Capas: los saltos desde arriba (un recorrido en anchura). Así cada cable une dos capas seguidas o dos equipos de la
   misma: no hay cables largos, al contrario que en el de dependencias.
4. Las hojas de un mismo equipo (puntos de acceso, teléfonos, un servidor con un solo cable), si son 3 o más, van en
   una lista bajo él (un racimo), en columnas de 12: si no, cientos de puntos de acceso estirarían el dibujo hasta
   hacerlo kilométrico.
5. En cada capa se ordenan los equipos por la media de sus vecinos (varias pasadas, y se queda el orden con menos
   cruces, que se cuentan como inversiones) y luego cada uno se acerca a la vertical de sus vecinos sin montarse.
6. Los equipos se agrupan por su ubicación: cada una es un recuadro (dentro del de la ubicación que la contiene) que
   se coloca como una caja más en el de fuera, con lo suyo colocado dentro de la misma manera. Así se ve junto lo de
   un CPD o lo de un aula, y cada recuadro coloca pocas cosas. Los cables entre ubicaciones van de un recuadro a otro:
   dentro del recuadro del que salen llevan un punto de paso en cada capa que cruzan (como las flechas largas del de
   dependencias), para no pasar por detrás de otra caja y parecer que llegan a ella.
7. Una capa que no cabe a lo ancho (cientos de switches de acceso colgados del mismo núcleo, o de la misma aula) se
   parte en bandas, una debajo de otra, cada una con lo que cuelga de sus equipos: así el dibujo sale más o menos
   cuadrado (ANCHO_FILA, o el lado del cuadrado de lo que ocupa, o lo que ocupa el equipo más ancho) y no una tira de
   kilómetros. Los cables que bajan a una banda pasan por las filas de las de encima con un punto de paso en cada una,
   como los que salen de un recuadro. Dentro de un recuadro, sus trozos sueltos van en las mismas filas, para que
   también se partan y los cables que salen de él no pasen por detrás de nada.
Cada cable sale y llega por el borde de su caja, con su propia punta (cabe el nombre del puerto, «Gi1/0/48»), y la
velocidad va en la mitad.

La segunda parte (lee y de_pagina) lee la base con un número fijo de consultas, sean cuantos sean los equipos, y
monta la página: una sección por sede (la calculada, sede_de), con sus equipos en los recuadros de sus ubicaciones,
cada cable con su medio, su velocidad (la menor de sus dos puertos, en Mb/s como la deja el SNMP) y, en rojo, los
uplinks a 100 Mb/s o menos. Las máquinas retiradas no salen.
Se filtra (DiagramaFiltro) por sede, por ubicación, por segmento y alrededor de una máquina, y los filtros se suman:
entran las máquinas que los cumplen todos, y sus vecinos que no, atenuados y con el motivo. Un enlace entre dos
atenuados no se dibuja.
Una sección con más de TOPE_NODOS equipos no se coloca: dice cuántos son, pide filtrar y enseña su lista. Acercar,
alejar, arrastrar, buscar y resaltar los vecinos de una caja van en static/conexiones/diagrama.js, sin dependencias.
"""
import itertools
import math
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field, replace
from urllib.parse import urlencode

from django import forms
from django.db.models import BooleanField, Count, ExpressionWrapper, F, Q
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from . import simbolos

ANCHO_MIN = 214             # cabe el icono (ICONO) y, a su derecha (con aire tras sus insignias), un nombre de LETRAS
ALTO = 54                   # tres líneas: el nombre; «Categoría · IP»; «48 puertos · 30 conectados»
ANCHO_PUERTO = 58           # lo que ocupa cada punta en el borde de una caja: cabe «Gi1/0/48»
SEP_X = 28
SEP_Y = 96                  # entre capas caben las etiquetas de las dos puntas y la de la velocidad
MARGEN = 16
UMBRAL_RACIMO = 3           # hojas de un mismo equipo que ya van en una lista bajo él
FILAS_POR_COLUMNA = 12
FILA_ALTO, FILA_SEP = 30, 4
RACIMO_COLUMNA = 322
PASADAS = 8
LENTO_MBPS = 100            # un uplink a esto o menos se destaca
# los trozos sueltos, en estanterías: se pasa a otra fila al superar esto (o la más ancha, si es más)
ANCHO_ESTANTERIA = 1600
# una capa más ancha que esto (y que el lado del cuadrado de lo que ocupa, y que su equipo más ancho) va en bandas
ANCHO_FILA = 2400
SEP_COMPONENTE = 2 * SEP_X
# los recuadros de las ubicaciones: arriba, su nombre y su ruta, y debajo cabe el nombre del puerto de un cable que
# llega desde arriba a la primera caja de dentro
RECUADRO_MIN = 200
RECUADRO_CABECERA = 58
RECUADRO_RELLENO = 14
# un punto de paso de un cable que sale de un recuadro ocupa poco en su capa
PASO_ANCHO, SEP_PASO = 6, 10
# el arco de un cable entre dos de la misma capa: más hondo cuanto más lejos están, sin llegar a la capa de abajo
ARCO_MIN, ARCO_MAX = 18, 56
ESPACIO_ARCO = 0.75 * ARCO_MAX + 14
# dónde va el nombre del puerto: debajo de la punta en la caja de arriba, encima en la de abajo (la línea base)
ETIQUETA_DEBAJO, ETIQUETA_ENCIMA = 13, 5
LETRAS = 24                 # lo que cabe en una caja; el nombre entero, en su title


# ------------------------------------------------------------------------------------------------- lo que entra
@dataclass
class Nodo:
    """Un equipo. `fuera`: no es de lo que se pide (el otro extremo de un enlace con otra sede), se dibuja atenuado y
    solo es la raíz si no hay otro. `grupo`: la clave de su Grupo (su ubicación); None, fuera de todos."""
    clave: object
    minimo: float = ANCHO_MIN
    alto: float = ALTO
    fuera: bool = False
    datos: object = None
    grupo: object = None


@dataclass
class Arista:
    """Un cable entre los nodos `a` y `b` (sus claves). Puede haber varias entre los mismos dos (cables redundantes).
    Los puertos, si se saben, ordenan las filas de un racimo."""
    clave: object
    a: object
    b: object
    datos: object = None
    puerto_a: str = ''
    puerto_b: str = ''


@dataclass
class Grupo:
    """Un recuadro (una ubicación), dentro del de `padre` (la clave de otro Grupo) si lo tiene."""
    clave: object
    padre: object = None
    minimo: float = RECUADRO_MIN
    datos: object = None


# ------------------------------------------------------------------------------------------------ lo que sale
# Los números, ya en texto (_n): la plantilla los pondría con coma decimal.
@dataclass
class Racimo:
    """Las hojas de un equipo, en una lista bajo él: filas = [(clave del nodo, clave de la arista, x, y)], cada una de
    RACIMO_COLUMNA × FILA_ALTO. `trazo`: el cable que va del equipo a la lista (las aristas de las filas no tienen
    trazo propio)."""
    padre: object
    x: str
    y: str
    ancho: str
    alto: str
    filas: list
    grupo: object = None
    trazo: dict = None


@dataclass
class Recuadro:
    """El recuadro de un Grupo; `nivel` 0 es el de fuera del todo. Van los de fuera antes que los de dentro."""
    grupo: object
    x: str
    y: str
    ancho: str
    alto: str
    nivel: int


@dataclass
class Colocacion:
    """
    cajas: {clave del nodo: (x, y, ancho, alto)}, sin los que van en un racimo.
    trazos: {clave de la arista: {'d': el camino SVG, 'pa' y 'pb': las puntas de a y de b, 'ea' y 'eb': dónde va el
    nombre de cada puerto (centrado), 'm': la mitad, para la velocidad}}, todos como (x, y).
    capas: {clave del nodo: su capa dentro de su recuadro}; raices: la de cada componente; orden: los nodos como se
    leen (de arriba abajo y de izquierda a derecha), el del tabulador.
    """
    cajas: dict
    racimos: list
    trazos: dict
    ancho: str
    alto: str
    recuadros: list = field(default_factory=list)
    capas: dict = field(default_factory=dict)
    raices: list = field(default_factory=list)
    orden: list = field(default_factory=list)


# ------------------------------------------------------------------------------------------------------ ayudas
def _n(valor):
    """Un número para el SVG, ya en texto: la plantilla los pondría con coma decimal (es-ES)."""
    return f'{valor:.1f}'.removesuffix('.0')


def _p(punto):
    return _n(punto[0]), _n(punto[1])


def corta(texto, letras=LETRAS):
    texto = str(texto)
    return texto if len(texto) <= letras else texto[:letras - 1].rstrip() + '…'


def _k(clave):
    """Para ordenar claves de cualquier tipo (números, textos, tuplas) sin que choquen entre ellas."""
    if isinstance(clave, (int, float)) and not isinstance(clave, bool):
        return 0, clave, ''
    if isinstance(clave, str):
        return 1, 0, clave
    return 2, 0, repr(clave)


def natural(texto):
    """Orden natural, como el de los puertos en la base: «2» antes que «10»."""
    trozos = re.split(r'([0-9]+)', str(texto or '').lower())
    return tuple((1, int(t), '') if i % 2 else (0, 0, t) for i, t in enumerate(trozos) if t)


def texto_velocidad(mbps):
    """La velocidad (en Mb/s, como la da el SNMP) para la etiqueta: 100 → «100M», 1000 → «1G», 2500 → «2,5G»."""
    if not mbps:
        return ''
    if mbps < 1000:
        return f'{mbps:.1f}'.removesuffix('.0').replace('.', ',') + 'M'
    return f'{mbps / 1000:.1f}'.removesuffix('.0').replace('.', ',') + 'G'


def clase_velocidad(mbps):
    """La clase CSS del grosor del trazo: 'nd' sin dato, 'lenta' por debajo de 1G, '1g', '10g' (de 10G a 40G sin
    llegar) y '40g' desde 40G."""
    if not mbps:
        return 'nd'
    if mbps < 1000:
        return 'lenta'
    if mbps < 10000:
        return '1g'
    if mbps < 40000:
        return '10g'
    return '40g'


# los nombres largos de las interfaces (Cisco, Arista...) y su forma corta, la que enseñan los propios equipos
_ABREVIATURAS = (('TenGigabitEthernet', 'Te'), ('FortyGigabitEthernet', 'Fo'), ('GigabitEthernet', 'Gi'),
                 ('TwentyFiveGigE', 'Twe'), ('HundredGigE', 'Hu'), ('FastEthernet', 'Fa'), ('Port-channel', 'Po'),
                 ('Ethernet', 'Eth'))
_PUERTO_LARGO = re.compile(r'(' + '|'.join(re.escape(largo) for largo, _ in _ABREVIATURAS) + r')\s*(?=[0-9])',
                           re.IGNORECASE)
_CORTO = {largo.lower(): corto for largo, corto in _ABREVIATURAS}


def abrevia_puerto(nombre):
    """El nombre de un puerto para el dibujo: GigabitEthernet1/0/1 → Gi1/0/1. El nombre tal como lo da el equipo va
    en el title y en la lista."""
    nombre = str(nombre or '')
    largo = _PUERTO_LARGO.match(nombre)
    return _CORTO[largo.group(1).lower()] + nombre[largo.end():] if largo else nombre


def _cruces(pares):
    """Cuántos cables se cruzan entre dos capas: pares (posición arriba, posición abajo), contados como inversiones
    con una ordenación por mezcla (O(E log E)), sin comparar todos los pares."""
    abajo = [b for _, b in sorted(pares)]

    def cuenta(lista):
        if len(lista) < 2:
            return lista, 0
        mitad = len(lista) // 2
        izq, n_izq = cuenta(lista[:mitad])
        der, n_der = cuenta(lista[mitad:])
        junta, n, i, j = [], n_izq + n_der, 0, 0
        while i < len(izq) and j < len(der):
            if izq[i] <= der[j]:
                junta.append(izq[i])
                i += 1
            else:                       # der[j] va antes que todas las que quedan a la izquierda: se cruzan
                junta.append(der[j])
                n += len(izq) - i
                j += 1
        junta += izq[i:] + der[j:]
        return junta, n
    return cuenta(abajo)[1]


# ------------------------------------------------------------------------------------------- piezas por dentro
class _Item:
    """Lo que se coloca dentro de un recuadro: una caja (un equipo o un racimo), el recuadro de una ubicación o un
    punto de paso."""
    paso = False

    def __init__(self, orden, dentro):
        self.orden, self.dentro = orden, dentro     # orden: para desempatar siempre igual
        self.vecinos = []           # los items de su mismo recuadro a los que le une algún cable (uno por cable)
        self.unicos = []
        self.de_arriba, self.de_abajo = [], []
        self.componente = None
        self.capa = self.indice = 0
        self.x = self.y = 0.0       # dentro de su componente
        self.ax = self.ay = 0.0     # en el dibujo
        self.ancho = self.alto = 0.0
        self.profundidad = 0        # saltos desde la raíz de la red (el del más cercano, en un recuadro)
        self.fuera = False
        self.n_nodos = 0
        self.capa_logica = 0        # su capa (los saltos desde la raíz de su componente); `capa`, la fila en que va
        self.padre_bfs, self.hijos = None, []       # de quién cuelga en el recorrido en anchura, y lo que cuelga de él
        self.estimado = self.alto_estimado = 0.0    # lo que ocupará, más o menos, antes de saber sus puntas
        self.bloque = 0.0           # lo que ocupa a lo ancho con lo que cuelga de él


class _Caja(_Item):
    def __init__(self, orden, dentro, nodo=None, padre=None):
        super().__init__(orden, dentro)
        self.nodo = nodo            # None en un racimo
        self.padre = padre          # en un racimo: la caja de su equipo
        self.hojas = []             # en un racimo: [(nodo, arista)]
        self.arriba, self.abajo = [], []    # los tramos que llegan por cada lado


class _Contenedor(_Item):
    """Un recuadro (o, con grupo None, el dibujo entero)."""

    def __init__(self, orden, dentro, grupo=None, nivel=-1):
        super().__init__(orden, dentro)
        self.grupo, self.nivel = grupo, nivel
        self.items, self.tramos, self.componentes = [], [], []
        self.ox = self.oy = 0.0     # dónde empieza lo de dentro, en el dibujo
        self.contenido = (0.0, 0.0)


class _Paso(_Item):
    """Por donde pasa un cable que sale del recuadro de uno de sus extremos: ocupa su sitio en cada capa que cruza
    (como los puntos de paso de grafo.py), para no pasar por detrás de otra caja y parecer que llega a ella."""
    paso = True

    def __init__(self, orden, dentro, cadena=None):
        super().__init__(orden, dentro)
        self.ancho = PASO_ANCHO
        self.cadena = cadena        # los de un mismo cable en un mismo recuadro, uno debajo de otro


class _Tramo:
    """Un cable dibujado: una arista entre dos cajas, o el que va de un equipo a su racimo (arista None)."""

    def __init__(self, orden, arista, u, v):
        self.orden, self.arista, self.u, self.v = orden, arista, u, v
        self.iu = self.iv = None    # los items que tienen a u y a v en el recuadro más pequeño con los dos
        self.donde = None           # ese recuadro
        self.lado_u = self.lado_v = 'abajo'
        self.pu = self.pv = (0.0, 0.0)
        # los puntos de paso desde cada extremo hasta salir de cada recuadro de los suyos (una lista por recuadro)
        self.pasos_u, self.pasos_v = [], []
        self.medio = []             # los de las filas de en medio de `donde`, de arriba abajo (una capa en bandas)


class _Componente:
    def __init__(self, raiz):
        self.raiz = raiz
        self.capas = []
        self.bandas = []            # (arriba, alto) de cada capa, dentro de la componente
        self.arco_abajo = False     # algún cable entre dos de la última capa: su arco baja de ella
        self.en_bandas = False      # alguna capa partida en bandas (_parte)
        self.x = self.y = self.ay = 0.0
        self.ancho = self.alto = 0.0
        self.n_nodos = 0


# --------------------------------------------------------------------------------------------- la red entera
def _componentes(n, vecinos):
    """Las componentes conexas (listas de índices, cada una en el orden en que se recorre)."""
    de, salida = [-1] * n, []
    for inicio in range(n):
        if de[inicio] >= 0:
            continue
        de[inicio] = len(salida)
        miembros, cola = [inicio], deque([inicio])
        while cola:
            for v in vecinos[cola.popleft()]:
                if de[v] < 0:
                    de[v] = len(salida)
                    miembros.append(v)
                    cola.append(v)
        salida.append(miembros)
    return salida


def _raiz(miembros, vecinos, grado, fuera, pedida=None):
    """La raíz de una componente: la pedida si está en ella; si no, su centro, podando a la vez todas sus hojas
    hasta que quedan 1 o 2 o ya no quedan hojas (un anillo, una malla), y de lo que queda el que tiene más cables o,
    si empatan, el primero. Uno de `fuera` solo si no hay otro: si no, el que no lo es más cerca del centro."""
    if pedida is not None and pedida in miembros:
        return pedida
    g = {m: len(vecinos[m]) for m in miembros}
    quitado = set()
    hojas = [m for m in miembros if g[m] <= 1]
    restantes = len(miembros)
    while restantes > 2 and hojas:
        quitado.update(hojas)
        restantes -= len(hojas)
        nuevas = []
        for h in hojas:
            for v in vecinos[h]:
                if v not in quitado:
                    g[v] -= 1
                    if g[v] == 1:
                        nuevas.append(v)
        hojas = nuevas
    centro = [m for m in miembros if m not in quitado]
    candidatos = [m for m in centro if not fuera[m]]
    if not candidatos:
        vistos, frente = set(centro), list(centro)
        while frente and not candidatos:
            siguiente = []
            for m in frente:
                for v in vecinos[m]:
                    if v not in vistos:
                        vistos.add(v)
                        siguiente.append(v)
            candidatos, frente = [m for m in siguiente if not fuera[m]], siguiente
        candidatos = candidatos or centro
    return min(candidatos, key=lambda m: (-grado[m], m))


def _saltos(raiz, vecinos, profundidad):
    profundidad[raiz] = 0
    cola = deque([raiz])
    while cola:
        m = cola.popleft()
        for v in vecinos[m]:
            if profundidad[v] < 0:
                profundidad[v] = profundidad[m] + 1
                cola.append(v)


def _niveles(grupos):
    """{clave: su padre} y {clave: nivel} de los grupos; un padre que no está (o un círculo) los deja fuera del todo."""
    padre = {c: (g.padre if g.padre in grupos and g.padre != c else None) for c, g in grupos.items()}
    nivel = {}
    for clave in sorted(grupos, key=_k):
        camino, g = [], clave
        while g is not None and g not in nivel:
            if g in camino:             # un círculo: se corta en el último
                padre[camino[-1]] = None
                g = None
                break
            camino.append(g)
            g = padre[g]
        base = nivel[g] + 1 if g is not None else 0
        for c in reversed(camino):
            nivel[c] = base
            base += 1
    return padre, nivel


# ------------------------------------------------------------------------------------------ dentro de un recuadro
def _capas(contenedor):
    """Las componentes de lo que hay en un recuadro (por los cables entre sus items), su raíz (la más cercana a la
    raíz de la red) y sus capas (los saltos desde ella), en el orden en que se recorren."""
    for it in contenedor.items:
        it.unicos = sorted({id(v): v for v in it.vecinos}.values(), key=lambda v: v.orden)
    for inicio in sorted(contenedor.items, key=lambda it: it.orden):
        if inicio.componente is not None:
            continue
        miembros, cola = [inicio], deque([inicio])
        inicio.componente = True
        while cola:
            for v in cola.popleft().unicos:
                if v.componente is None:
                    v.componente = True
                    miembros.append(v)
                    cola.append(v)
        raiz = min(miembros, key=lambda it: (it.fuera, it.profundidad, -len(it.vecinos), it.orden))
        comp = _Componente(raiz)
        for it in miembros:
            it.componente, it.capa = comp, -1
        raiz.capa = 0
        comp.capas, cola = [[raiz]], deque([raiz])
        while cola:
            it = cola.popleft()
            for v in it.unicos:
                if v.capa < 0:
                    v.capa = it.capa + 1
                    v.padre_bfs = it
                    it.hijos.append(v)
                    if v.capa == len(comp.capas):
                        comp.capas.append([])
                    comp.capas[v.capa].append(v)
                    cola.append(v)
        contenedor.componentes.append(comp)


def _junta(contenedor):
    """Los trozos sueltos de un recuadro, en una sola componente con sus capas una al lado de otra (el más grande a la
    izquierda): así se parten en bandas como uno solo y los cables que salen del recuadro tienen un punto de paso en
    cada fila de debajo (o de encima), sin pasar por detrás de lo de otro trozo."""
    comps = sorted(contenedor.componentes,
                   key=lambda c: (-sum(it.n_nodos for capa in c.capas for it in capa), c.raiz.orden))
    junta = _Componente(comps[0].raiz)
    junta.capas = [[it for c in comps if n < len(c.capas) for it in c.capas[n]]
                   for n in range(max(len(c.capas) for c in comps))]
    for capa in junta.capas:
        for it in capa:
            it.componente = junta
    contenedor.componentes = [junta]


def _lados(t):
    """Por qué lado sale un cable de cada extremo: por abajo hacia una fila de más abajo, por arriba hacia una de más
    arriba y, en la misma fila, los dos por abajo (un arco)."""
    if t.iu.capa < t.iv.capa:
        return 'abajo', 'arriba'
    if t.iu.capa > t.iv.capa:
        return 'arriba', 'abajo'
    return 'abajo', 'abajo'


def _ancho_fila(fila, ancho=lambda it: it.estimado):
    return sum(ancho(it) for it in fila) + SEP_X * (len(fila) - 1)


def _alto_filas(filas):
    return sum(max(it.alto_estimado for it in fila) for fila in filas) + SEP_Y * (len(filas) - 1)


def _bandas(capas, limite):
    """Las filas en que van unas capas, de arriba abajo: una por capa hasta la primera (de más de un item) que, con lo
    que cuelga de sus items, no cabe en `limite`. Esa se parte en trozos que caben, en orden, y cada trozo va en su
    banda con lo que cuelga de él (lo de cada item va en la banda de quien cuelga), una debajo de otra; cada banda se
    parte igual si hace falta."""
    for i, capa in enumerate(capas):
        if len(capa) > 1 and _ancho_fila(capa, lambda it: it.bloque) > limite:
            break
    else:
        return [list(capa) for capa in capas]
    trozos, ancho = [[]], 0.0
    for it in capas[i]:
        if trozos[-1] and ancho + SEP_X + it.bloque > limite:
            trozos.append([])
        ancho = (ancho + SEP_X if trozos[-1] else 0.0) + it.bloque
        trozos[-1].append(it)
    banda = {it: n for n, trozo in enumerate(trozos) for it in trozo}
    por_banda = [[trozo] for trozo in trozos]
    for capa in capas[i + 1:]:
        filas = [[] for _ in trozos]
        for it in capa:
            banda[it] = banda[it.padre_bfs]
            filas[banda[it]].append(it)
        for suyas, fila in zip(por_banda, filas):
            if fila:
                suyas.append(fila)
    filas = [list(capa) for capa in capas[:i]]
    for suyas in por_banda:
        filas += _bandas(suyas, limite)
    return filas


def _parte(comp):
    """Ordena las capas de una componente y, si alguna no cabe a lo ancho, las parte en bandas (_bandas): el límite
    es ANCHO_FILA o, si es más, el lado del cuadrado de lo que ocupa sin partir o lo que ocupa su item más ancho. Cada
    item queda con su fila en `capa` y su capa en `capa_logica`."""
    for capa in comp.capas:
        for it in capa:
            it.capa_logica = it.capa
    _ordena(comp)
    ancho = max(_ancho_fila(capa) for capa in comp.capas)
    limite = max(ANCHO_FILA, max(it.estimado for capa in comp.capas for it in capa),
                 math.sqrt(ancho * _alto_filas(comp.capas)))
    if ancho > limite:
        for capa in reversed(comp.capas):
            for it in capa:
                it.bloque = max(it.estimado, _ancho_fila(it.hijos, lambda h: h.bloque) if it.hijos else 0.0)
        comp.capas = _bandas(comp.capas, limite)
        comp.en_bandas = True
    for n, fila in enumerate(comp.capas):
        for it in fila:
            it.capa = n


def _medio(t, siguiente):
    """Los puntos de paso de un cable entre dos filas que no van seguidas (las de una capa partida en bandas): uno en
    cada fila de en medio, como los de los que salen de un recuadro, para no pasar por detrás de lo que hay en ellas."""
    arriba, abajo = (t.iu, t.iv) if t.iu.capa < t.iv.capa else (t.iv, t.iu)
    comp = arriba.componente
    arriba.vecinos.remove(abajo)
    abajo.vecinos.remove(arriba)
    anterior = arriba
    for fila in range(arriba.capa + 1, abajo.capa):
        p = _Paso(next(siguiente), t.donde, (t.orden, 'medio'))
        p.componente, p.capa = comp, fila
        comp.capas[fila].append(p)
        p.vecinos.append(anterior)
        anterior.vecinos.append(p)
        anterior = p
        t.medio.append(p)
    anterior.vecinos.append(abajo)
    abajo.vecinos.append(anterior)


def _pasos(t, extremo, lado, siguiente):
    """Los puntos de paso de un cable desde uno de sus extremos hasta salir de cada recuadro que no tiene el otro:
    uno en cada capa de más abajo (o de más arriba) que la de lo que lo lleva dentro. Devuelve una lista por
    recuadro."""
    listas, it = [], extremo
    while it.dentro is not t.donde:
        comp = it.componente
        anterior, pasos = it, []
        for capa in (range(it.capa + 1, len(comp.capas)) if lado == 'abajo' else range(it.capa - 1, -1, -1)):
            p = _Paso(next(siguiente), it.dentro, (t.orden, extremo is t.u, len(listas)))
            p.componente, p.capa = comp, capa
            comp.capas[capa].append(p)
            p.vecinos.append(anterior)
            anterior.vecinos.append(p)
            anterior = p
            pasos.append(p)
        listas.append(pasos)
        it = it.dentro
    return listas


def _ordena(comp):
    """Ordena cada capa por la media de la posición de sus vecinos en la de arriba y en la de abajo (una pasada hacia
    cada lado) y se queda con el orden que menos se cruza."""
    capas = comp.capas
    huecos = [[] for _ in range(len(capas) - 1)]
    for capa in capas:
        for n, it in enumerate(capa):
            it.indice = n
            it.de_arriba = [v for v in it.vecinos if v.capa == it.capa - 1]
            it.de_abajo = [v for v in it.vecinos if v.capa == it.capa + 1]
            if it.capa < len(huecos):
                huecos[it.capa] += [(it, v) for v in it.de_abajo]

    def total():
        return sum(_cruces([(u.indice, v.indice) for u, v in hueco]) for hueco in huecos)
    mejor, cruces = [list(c) for c in capas], total()
    for pasada in range(PASADAS):
        if not cruces:
            break
        hacia_abajo = pasada % 2 == 0
        for i in (range(1, len(capas)) if hacia_abajo else range(len(capas) - 2, -1, -1)):
            def media(it, hacia_abajo=hacia_abajo):
                otros = it.de_arriba if hacia_abajo else it.de_abajo
                return sum(o.indice for o in otros) / len(otros) if otros else it.indice
            capas[i] = sorted(capas[i], key=lambda it: (media(it), it.indice))
            for n, it in enumerate(capas[i]):
                it.indice = n
        ahora = total()
        if ahora < cruces:
            mejor, cruces = [list(c) for c in capas], ahora
    comp.capas = mejor
    for capa in mejor:
        for n, it in enumerate(capa):
            it.indice = n


def _hueco(a, b):
    return SEP_PASO if a.paso or b.paso else SEP_X


def _separa(capa, deseado):
    """Pone cada item lo más cerca de su x deseada sin que se monten (en su orden): la media de empujarlos hacia la
    derecha y hacia la izquierda, que también cumple las separaciones (como grafo._separa, en horizontal)."""
    derecha, izquierda = list(deseado), list(deseado)
    for i in range(1, len(capa)):
        derecha[i] = max(derecha[i], derecha[i - 1] + capa[i - 1].ancho + _hueco(capa[i - 1], capa[i]))
    for i in range(len(capa) - 2, -1, -1):
        izquierda[i] = min(izquierda[i], izquierda[i + 1] - capa[i].ancho - _hueco(capa[i], capa[i + 1]))
    for it, a, b in zip(capa, derecha, izquierda):
        it.x = (a + b) / 2


def _coloca_componente(comp):
    """Las alturas (cada fila, la de su item más alto) y la x de cada item: primero seguidos y luego, unas pasadas,
    cada uno hacia la media de sus vecinos. En una componente partida en bandas, cada banda empieza a la izquierda y
    los puntos de paso van aparte (_tronco)."""
    y = 0.0
    for capa in comp.capas:
        alto = max(it.alto for it in capa)
        comp.bandas.append((y, alto))
        for it in capa:
            it.y = y
        y += alto + SEP_Y
    comp.alto = y - SEP_Y + (ESPACIO_ARCO if comp.arco_abajo else 0)
    if comp.en_bandas:
        filas = [[it for it in capa if not it.paso] for capa in comp.capas]
    else:
        filas = comp.capas
    for capa in filas:
        x = 0.0
        for n, it in enumerate(capa):
            if n:
                x += _hueco(capa[n - 1], it)
            it.x = x
            x += it.ancho
    todos = [it for capa in filas for it in capa]
    if len(todos) > 1:
        for pasada in range(PASADAS):
            for capa in (filas if pasada % 2 == 0 else filas[::-1]):
                deseado = []
                for it in capa:
                    suyos = [v for v in it.vecinos if not (comp.en_bandas and v.paso)]
                    if suyos:
                        centro = sum(v.x + v.ancho / 2 for v in suyos) / len(suyos)
                        deseado.append(centro - it.ancho / 2)
                    else:
                        deseado.append(it.x)
                _separa(capa, deseado)
    izquierda = min(it.x for it in todos)
    for it in todos:
        it.x -= izquierda
    if comp.en_bandas:
        _tronco(comp, filas)
        todos = [it for capa in comp.capas for it in capa]
    comp.ancho = max(it.x + it.ancho for it in todos)
    comp.n_nodos = sum(it.n_nodos for it in todos)


def _tronco(comp, filas):
    """Los puntos de paso de una componente partida en bandas, a la derecha de todo lo que hay en sus filas: cada cable,
    recto en su sitio de arriba abajo (todos juntos, como un tronco), y sale hacia su caja en el hueco de encima (o de
    debajo) de ella. Los que llegan antes, más cerca de las cajas: así, al salir, no cruzan los que siguen."""
    cadenas = defaultdict(list)
    for capa in comp.capas:
        for it in capa:
            if it.paso:
                cadenas[it.cadena].append(it)
    if not cadenas:
        return
    con_pasos = {p.capa for pasos in cadenas.values() for p in pasos}
    base = max((it.x + it.ancho for n, fila in enumerate(filas) if n in con_pasos for it in fila), default=-SEP_X)
    base += SEP_X
    orden = sorted(cadenas.values(), key=lambda pasos: (max(p.capa for p in pasos), min(p.capa for p in pasos),
                                                        min(p.orden for p in pasos)))
    for n, pasos in enumerate(orden):
        for p in pasos:
            p.x = base + n * (PASO_ANCHO + SEP_PASO)


def _estanterias(contenedor):
    """Las componentes del dibujo, de la más grande a la más pequeña y de izquierda a derecha, pasando a otra fila al
    superar la más ancha (o ANCHO_ESTANTERIA, si es más). En el recuadro de una ubicación hay una sola (_junta): los
    cables que salen de él no pasan por detrás de otra."""
    comps = sorted(contenedor.componentes, key=lambda c: (-c.n_nodos, -c.ancho * c.alto, c.raiz.orden))
    contenedor.componentes = comps
    if not comps:
        contenedor.contenido = (0.0, 0.0)
        return
    limite = max(max(c.ancho for c in comps), ANCHO_ESTANTERIA) if contenedor.grupo is None else math.inf
    x = y = alto_fila = ancho = 0.0
    for c in comps:
        if x > 0 and x + c.ancho > limite:
            y += alto_fila + SEP_Y
            x = alto_fila = 0.0
        c.x, c.y = x, y
        x += c.ancho + SEP_COMPONENTE
        alto_fila = max(alto_fila, c.alto)
        ancho = max(ancho, c.x + c.ancho)
    contenedor.contenido = (ancho, y + alto_fila)


# --------------------------------------------------------------------------------------------------- trazos
def _etiqueta(punto, lado):
    x, y = punto
    return (x, y + ETIQUETA_DEBAJO) if lado == 'abajo' else (x, y - ETIQUETA_ENCIMA)


def _borde(it, abajo):
    """La y del borde de abajo (o de arriba) de la capa de un item, en el dibujo."""
    comp = it.componente
    arriba, alto = comp.bandas[it.capa]
    return comp.ay + arriba + (alto if abajo else 0)


def _cadena(t, de_u):
    """Por dónde pasa un cable desde su punta en un extremo hasta el hueco entre capas del recuadro que tiene sus dos
    extremos: recto por su capa y, en cada recuadro del que sale, por sus puntos de paso y recto hasta su borde. Los
    puntos seguidos van en vertical (la misma x) o de una capa a la siguiente, por el hueco entre ellas."""
    it, punta, lado, pasos = (t.u, t.pu, t.lado_u, t.pasos_u) if de_u else (t.v, t.pv, t.lado_v, t.pasos_v)
    abajo = lado == 'abajo'
    x, y = punta
    puntos = [(x, y)]
    for en_este in pasos:
        puntos.append((x, _borde(it, abajo)))
        for p in en_este:
            x = p.ax + p.ancho / 2
            puntos += [(x, _borde(p, not abajo)), (x, _borde(p, abajo))]
        it = it.dentro
        puntos.append((x, it.ay + it.alto if abajo else it.ay))
    puntos.append((x, _borde(it, abajo)))
    return puntos


def _camino(puntos):
    """El trazo SVG por unos puntos: recto en vertical y, de una capa a otra, una curva que tuerce en el hueco. Los
    tramos rectos seguidos hacia el mismo lado van en uno (el tronco de una capa en bandas cruza muchas filas)."""
    (x, y), *resto = puntos
    d, sentido = [], 0
    for nx, ny in resto:
        if abs(nx - x) < 0.05:
            if abs(ny - y) > 0.05:
                nuevo = 1 if ny > y else -1
                if nuevo == sentido:
                    d[-1] = f'V{_n(ny)}'
                else:
                    d.append(f'V{_n(ny)}')
                sentido = nuevo
        else:
            ym = (y + ny) / 2
            d.append(f'C{_n(x)} {_n(ym)} {_n(nx)} {_n(ym)} {_n(nx)} {_n(ny)}')
            sentido = 0
        x, y = nx, ny
    return d


def _trazo(t):
    """El camino de un cable. Entre capas, una curva vertical que tuerce en el hueco entre ellas (si una caja es más
    baja que su capa, baja recta hasta el hueco). Entre dos de la misma capa, un arco por debajo, más hondo cuanto
    más lejos están. Si sale de un recuadro, pasa por sus puntos de paso, sin cruzar por detrás de otras cajas."""
    de_u, de_v = _cadena(t, True), _cadena(t, False)
    if t.iu.capa == t.iv.capa:
        (x1, yb), (x2, _) = de_u[-1], de_v[-1]
        hondo = min(ARCO_MAX, ARCO_MIN + abs(x2 - x1) * 0.1)
        d = (_camino(de_u) + [f'C{_n(x1)} {_n(yb + hondo)} {_n(x2)} {_n(yb + hondo)} {_n(x2)} {_n(yb)}']
             + _camino(de_v[::-1]))
        inicio, mitad = de_u[0], ((x1 + x2) / 2, yb + 0.75 * hondo)
    else:
        arriba, abajo = (de_u, de_v) if t.iu.capa < t.iv.capa else (de_v, de_u)
        medio = []                      # recto por cada fila de en medio, por su punto de paso
        for p in t.medio:
            x = p.ax + p.ancho / 2
            medio += [(x, _borde(p, False)), (x, _borde(p, True))]
        d = _camino(arriba + medio + abajo[::-1])
        # la velocidad, en el último hueco: el que llega a la caja de abajo
        (x1, y1), (x2, y2) = (medio or arriba)[-1], abajo[-1]
        inicio, mitad = arriba[0], ((x1 + x2) / 2, (y1 + y2) / 2)
    return {'d': ' '.join([f'M{_n(inicio[0])} {_n(inicio[1])}'] + d), 'pa': _p(t.pu), 'pb': _p(t.pv),
            'ea': _p(_etiqueta(t.pu, t.lado_u)), 'eb': _p(_etiqueta(t.pv, t.lado_v)), 'm': _p(mitad)}


# --------------------------------------------------------------------------------------------------- coloca
def coloca(nodos, aristas, raiz=None, grupos=()):
    """
    Coloca los nodos (Nodo) y sus cables (Arista) y devuelve una Colocacion, con los números ya en texto. `raiz`: la
    clave del nodo que va arriba en su componente. `grupos` (Grupo): los recuadros en que van los nodos con `grupo`;
    un grupo que no está, como si no lo tuvieran. Las aristas con un extremo que no está o con los dos iguales no se
    dibujan. Sale igual sea cual sea el orden de lo que entra.
    """
    nodos = sorted({n.clave: n for n in nodos}.values(), key=lambda n: _k(n.clave))
    indice = {n.clave: i for i, n in enumerate(nodos)}
    aristas = sorted((e for e in aristas if e.a in indice and e.b in indice and e.a != e.b),
                     key=lambda e: _k(e.clave))
    total = len(nodos)
    vecinos, grado, de_nodo = [set() for _ in range(total)], [0] * total, [[] for _ in range(total)]
    for e in aristas:
        a, b = indice[e.a], indice[e.b]
        vecinos[a].add(b)
        vecinos[b].add(a)
        for m in (a, b):
            grado[m] += 1
            de_nodo[m].append(e)
    vecinos = [sorted(v) for v in vecinos]
    fuera = [n.fuera for n in nodos]

    # la red entera: componentes, su raíz y los saltos desde ella
    pedida = indice.get(raiz)
    raices = [_raiz(m, vecinos, grado, fuera, pedida) for m in _componentes(total, vecinos)]
    profundidad = [-1] * total
    for r in raices:
        _saltos(r, vecinos, profundidad)

    # los recuadros
    grupos = {g.clave: g for g in sorted(grupos, key=lambda g: _k(g.clave))}
    padre_de, nivel = _niveles(grupos)
    grupo_de = [n.grupo if n.grupo in grupos else None for n in nodos]
    usados = set()
    for g in grupo_de:
        while g is not None and g not in usados:
            usados.add(g)
            g = padre_de[g]

    # las hojas de un mismo equipo (y de una misma ubicación), en racimos
    es_raiz = set(raices)
    por_padre = defaultdict(list)
    for m in range(total):
        if grado[m] == 1 and m not in es_raiz:
            e = de_nodo[m][0]
            p = indice[e.b] if indice[e.a] == m else indice[e.a]
            por_padre[(p, grupo_de[m])].append((m, e))
    en_racimo, racimos_de = set(), []
    for (p, g), hojas in sorted(por_padre.items(), key=lambda par: (par[0][0], _k(par[0][1]))):
        if len(hojas) < UMBRAL_RACIMO:
            continue
        clave_padre = nodos[p].clave

        def puerto(par, clave_padre=clave_padre):
            m, e = par
            return natural(e.puerto_a if e.a == clave_padre else e.puerto_b), m
        racimos_de.append((p, g, sorted(hojas, key=puerto)))
        en_racimo.update(m for m, _ in hojas)

    contenedores = {None: _Contenedor(-1, None)}
    base = total + len(racimos_de)
    for n, g in enumerate(sorted(usados, key=lambda g: (nivel[g], _k(g)))):     # los de fuera, antes
        c = _Contenedor(base + n, contenedores[padre_de[g]], grupos[g], nivel[g])
        contenedores[g] = c
        c.dentro.items.append(c)
    cajas = [None] * total
    for m, nodo in enumerate(nodos):
        if m not in en_racimo:
            c = cajas[m] = _Caja(m, contenedores[grupo_de[m]], nodo=nodo)
            c.profundidad, c.fuera, c.n_nodos = profundidad[m], nodo.fuera, 1
            c.dentro.items.append(c)
    racimos = []
    for n, (p, g, hojas) in enumerate(racimos_de):
        r = _Caja(total + n, contenedores[g], padre=cajas[p])
        r.hojas = [(nodos[m], e) for m, e in hojas]
        r.profundidad, r.n_nodos = profundidad[p] + 1, len(hojas)
        r.fuera = all(nodo.fuera for nodo, _ in r.hojas)
        r.dentro.items.append(r)
        racimos.append(r)

    # los cables: cada uno, entre los dos items del recuadro más pequeño que tiene sus dos extremos
    tramos = [_Tramo(n, e, cajas[indice[e.a]], cajas[indice[e.b]])
              for n, e in enumerate(e for e in aristas if indice[e.a] not in en_racimo
                                    and indice[e.b] not in en_racimo)]
    for r in racimos:
        r.tramo = _Tramo(len(tramos), None, r.padre, r)
        tramos.append(r.tramo)
    for t in tramos:
        iu, iv = t.u, t.v
        while iu.dentro.nivel > iv.dentro.nivel:
            iu = iu.dentro
        while iv.dentro.nivel > iu.dentro.nivel:
            iv = iv.dentro
        while iu.dentro is not iv.dentro:
            iu, iv = iu.dentro, iv.dentro
        t.iu, t.iv, t.donde = iu, iv, iu.dentro
        t.donde.tramos.append(t)
        iu.vecinos.append(iv)
        iv.vecinos.append(iu)

    # cada recuadro, como un item más en el de fuera: lo más cercano a la raíz de lo que tiene dentro
    por_nivel = sorted(contenedores.values(), key=lambda c: -c.nivel)
    for c in por_nivel:
        if c.grupo is not None:
            c.profundidad = min(it.profundidad for it in c.items)
            c.fuera = all(it.fuera for it in c.items)
            c.n_nodos = sum(it.n_nodos for it in c.items)
    for c in por_nivel:
        _capas(c)
        if c.grupo is not None and len(c.componentes) > 1:
            _junta(c)

    # lo que ocupará cada cosa, más o menos (las puntas de cada lado, por las capas), para partir las capas anchas en
    # bandas, de dentro afuera; y después, el tamaño de cada recuadro con las suyas
    puntas = Counter()
    for t in tramos:
        for extremo, lado in zip((t.u, t.v), _lados(t)):
            puntas[extremo, lado] += 1
    for c in cajas:
        if c is not None:
            c.estimado = max(c.nodo.minimo, ANCHO_PUERTO * max(puntas[c, 'arriba'], puntas[c, 'abajo']))
            c.alto_estimado = c.nodo.alto
    for r in racimos:
        columnas = math.ceil(len(r.hojas) / FILAS_POR_COLUMNA)
        r.ancho = r.estimado = FILA_SEP + columnas * (RACIMO_COLUMNA + FILA_SEP)
        r.alto = r.alto_estimado = FILA_SEP + min(len(r.hojas), FILAS_POR_COLUMNA) * (FILA_ALTO + FILA_SEP)
    for c in por_nivel:
        for comp in c.componentes:
            _parte(comp)
        if c.grupo is not None:
            filas = c.componentes[0].capas
            c.estimado = max(c.grupo.minimo, max(_ancho_fila(f) for f in filas) + 2 * RECUADRO_RELLENO)
            c.alto_estimado = RECUADRO_CABECERA + _alto_filas(filas) + RECUADRO_RELLENO

    # el lado de cada punta: arriba si el otro extremo está en una fila de más arriba; abajo si no
    for t in tramos:
        t.lado_u, t.lado_v = _lados(t)
        if t.iu.capa == t.iv.capa and t.iu.capa == len(t.iu.componente.capas) - 1:
            t.iu.componente.arco_abajo = True
        getattr(t.u, t.lado_u).append(t)
        getattr(t.v, t.lado_v).append(t)
    # los que salen de un recuadro, con sus puntos de paso dentro de él, y los que bajan a otra banda, con los suyos
    # en las filas de en medio; y el orden de cada fila, ya con ellos
    siguiente = itertools.count(base + len(usados))
    for t in tramos:
        t.pasos_u = _pasos(t, t.u, t.lado_u, siguiente)
        t.pasos_v = _pasos(t, t.v, t.lado_v, siguiente)
        if abs(t.iu.capa - t.iv.capa) > 1:
            _medio(t, siguiente)
    for c in por_nivel:
        for comp in c.componentes:
            _ordena(comp)
    for c in cajas:
        if c is not None:
            c.ancho = max(c.nodo.minimo, ANCHO_PUERTO * max(len(c.arriba), len(c.abajo)))
            c.alto = c.nodo.alto

    # de dentro afuera: lo de cada recuadro, y su tamaño
    for c in por_nivel:
        for comp in c.componentes:
            _coloca_componente(comp)
        _estanterias(c)
        if c.grupo is not None:
            ancho, alto = c.contenido
            c.ancho = max(c.grupo.minimo, ancho + 2 * RECUADRO_RELLENO)
            c.alto = RECUADRO_CABECERA + alto + RECUADRO_RELLENO

    # de fuera adentro: dónde va cada cosa en el dibujo
    raiz_c = contenedores[None]
    raiz_c.ox = raiz_c.oy = MARGEN
    for c in reversed(por_nivel):
        for comp in c.componentes:
            comp.ay = c.oy + comp.y
            for capa in comp.capas:
                for it in capa:
                    it.ax, it.ay = c.ox + comp.x + it.x, comp.ay + it.y
                    if isinstance(it, _Contenedor):
                        it.ox, it.oy = it.ax + RECUADRO_RELLENO, it.ay + RECUADRO_CABECERA

    # las puntas, repartidas por su lado en el orden de lo que tienen enfrente (así no se cruzan los redundantes)
    for c in [c for c in cajas if c is not None] + racimos:
        for lado, lista in (('arriba', c.arriba), ('abajo', c.abajo)):
            y = c.ay if lado == 'arriba' else c.ay + c.alto

            def enfrente(t, c=c):
                # su primer punto de paso o, si no tiene, el primero de en medio o la otra caja
                otra = next((p[0] for p in (t.pasos_u if t.u is c else t.pasos_v) if p), None)
                if otra is None and t.medio:
                    otra = t.medio[0] if (t.u is c) == (t.iu.capa < t.iv.capa) else t.medio[-1]
                if otra is None:
                    otra = t.v if t.u is c else t.u
                return otra.ax + otra.ancho / 2, t.orden
            lista.sort(key=enfrente)
            for i, t in enumerate(lista):
                punto = (c.ax + c.ancho * (i + 0.5) / len(lista), y)
                if t.u is c:
                    t.pu = punto
                else:
                    t.pv = punto

    trazos = {t.arista.clave: _trazo(t) for t in tramos if t.arista is not None}
    salida_racimos = []
    for r in racimos:
        filas = []
        for k, (nodo, e) in enumerate(r.hojas):
            columna, fila = divmod(k, FILAS_POR_COLUMNA)
            filas.append((nodo.clave, e.clave, _n(r.ax + FILA_SEP + columna * (RACIMO_COLUMNA + FILA_SEP)),
                          _n(r.ay + FILA_SEP + fila * (FILA_ALTO + FILA_SEP))))
        salida_racimos.append(Racimo(r.padre.nodo.clave, _n(r.ax), _n(r.ay), _n(r.ancho), _n(r.alto), filas,
                                     r.dentro.grupo.clave if r.dentro.grupo else None, _trazo(r.tramo)))
    recuadros = [Recuadro(c.grupo.clave, _n(c.ax), _n(c.ay), _n(c.ancho), _n(c.alto), c.nivel)
                 for c in sorted(contenedores.values(), key=lambda c: (c.nivel, c.orden)) if c.grupo is not None]
    capas, leidos = {}, []
    for c in cajas:
        if c is not None:
            capas[c.nodo.clave] = c.capa_logica
            leidos.append((c.ay, c.ax, c.orden, c.nodo.clave))
    for r in racimos:
        for k, (nodo, _) in enumerate(r.hojas):
            columna, fila = divmod(k, FILAS_POR_COLUMNA)
            capas[nodo.clave] = r.capa_logica
            leidos.append((r.ay + fila * (FILA_ALTO + FILA_SEP), r.ax + columna * RACIMO_COLUMNA, r.orden + k / 1e4,
                           nodo.clave))
    ancho, alto = raiz_c.contenido
    return Colocacion(
        cajas={c.nodo.clave: (_n(c.ax), _n(c.ay), _n(c.ancho), _n(c.alto)) for c in cajas if c is not None},
        racimos=salida_racimos, trazos=trazos, ancho=_n(ancho + 2 * MARGEN), alto=_n(alto + 2 * MARGEN),
        recuadros=recuadros, capas=capas, raices=[nodos[r].clave for r in raices],
        orden=[clave for *_, clave in sorted(leidos, key=lambda x: x[:3])])


# ================================================================================== con los datos de la base
# La sede de cada máquina es la calculada, la misma que usa el filtro Sede de las máquinas: la suya
# o, si está vacía, la de su ubicación, la de su anfitrión o la de la ubicación de su anfitrión.
# La regla de b-maq hasta tener su con_sede(); al integrar b-maq, se borra SEDE_CALCULADA y queda la
# suya. Es el mismo nombre de anotación ('sede_calculada'), así que nada más cambia.
SEDE_CALCULADA = Coalesce('sede', 'ubicacion__sede', 'host__sede', 'host__ubicacion__sede')
REFRESCO = 300              # segundos: la página se vuelve a pedir sola (htmx) y enseña lo último que dejó el SNMP
SIN_UBICACION = 'sin-ubicacion'     # la clave del recuadro de los equipos sin ubicación
LETRAS_PUERTO = 9           # lo que cabe del nombre de un puerto junto a su punta
# las filas de un racimo: la rama del bus, el puerto del padre, la caja de la máquina, su puerto y la velocidad
FILA_RAMA, FILA_PUERTO, FILA_CAJA, FILA_SU_PUERTO = 12, 14, 74, 252
FILA_CAJA_ANCHO, FILA_LETRAS = 174, 20
# el símbolo de cada máquina (conexiones/simbolos.py), a la izquierda de su caja: su figura (un cuadro de ICONO de
# lado, con sus insignias montadas en sus esquinas de arriba); en una fila de un racimo, solo su dibujo de en medio, de
# FILA_ICONO
ICONO, FILA_ICONO = simbolos.LADO, simbolos.FILA
ESTADOS_CAIDOS = ('desconectado', 'deshabilitado')
# la leyenda de los grosores (clase_velocidad)
GROSORES = [{'clase': 'lenta', 'texto': 'menos de 1G'}, {'clase': '1g', 'texto': '1G'},
            {'clase': '10g', 'texto': '10G'}, {'clase': '40g', 'texto': '40G o más'},
            {'clase': 'nd', 'texto': 'sin velocidad'}]
SALTOS, MAX_SALTOS = 2, 4   # alrededor de una máquina: hasta cuántos enlaces de ella, por defecto y como mucho
# una sección con más equipos que estos no se coloca: se pide filtrar y sale solo su lista (que sí se lee)
TOPE_NODOS = 1000
_SIN = object()


def maquinas():
    """Las máquinas con su sede calculada en la anotación 'sede_calculada': la de b-maq (Maquina.objects.con_sede())
    si existe; si no, la misma regla aquí (SEDE_CALCULADA)."""
    from maquinas.models import Maquina
    con_sede = getattr(Maquina.objects, 'con_sede', None)
    return con_sede() if con_sede is not None else Maquina.objects.annotate(sede_calculada=SEDE_CALCULADA)


def con_retirada(consulta):
    """Las máquinas con la anotación 'es_retirada' (cumple Maquina.RETIRADOS), en la
    misma consulta. Mientras no exista, sin ella: ninguna cuenta como retirada."""
    from maquinas.models import Maquina
    retiradas = getattr(Maquina, 'RETIRADOS', None)
    if retiradas is None:
        return consulta
    return consulta.annotate(es_retirada=ExpressionWrapper(retiradas, output_field=BooleanField()))


def texto_segmento(segmento):
    """Un segmento en el desplegable: «10.10.20.0/23 · Puestos de trabajo (VLAN 20)», y su VRF si no es de la tabla
    global (la misma red puede estar en dos)."""
    texto = str(segmento)
    if segmento.descripcion:
        texto += f' · {segmento.descripcion}'
    if segmento.vlan:
        texto += f' (VLAN {segmento.vlan})'
    if segmento.vrf_id:
        texto += f' · VRF {segmento.vrf}'
    return texto


def _plural(n, uno, varios):
    return f'{n} {uno if n == 1 else varios}'


class DiagramaFiltro(forms.Form):
    """
    Los filtros de la página (GET), que se suman: cada uno deja menos. Uno que no vale (un id que no existe) se dice
    arriba y el diagrama sale sin él (valores()).
    - sede: la sede calculada (sede_de), la misma que la del filtro Sede de las máquinas;
    - ubicacion: las máquinas de esa ubicación o de las que tiene dentro (una virtual sin ubicación, por la de su
      anfitrión);
    - segmento: las que tienen alguna IP en él (en su VRF, también en sus subsegmentos) y, si tiene VLAN, las que
      tienen un puerto en ella, de acceso o permitida en un troncal; si tiene sede, solo las de su sede;
    - maquina (oculto) y saltos: ella y las que están a esos enlaces o menos;
    - retiradas: también las máquinas retiradas (sin la casilla, no salen).
    """
    sede = forms.ModelChoiceField(None, required=False, label='Sede', empty_label='Todas', error_messages={
        'invalid_choice': 'La sede pedida no existe o está retirada.'})
    ubicacion = forms.ModelChoiceField(None, required=False, label='Ubicación', empty_label='Todas', error_messages={
        'invalid_choice': 'La ubicación pedida no existe o está retirada.'})
    segmento = forms.ModelChoiceField(None, required=False, label='Segmento', empty_label='Todos', error_messages={
        'invalid_choice': 'El segmento pedido no existe.'})
    maquina = forms.ModelChoiceField(None, required=False, label='Alrededor de', widget=forms.HiddenInput,
                                     error_messages={'invalid_choice': 'La máquina pedida no existe.'})
    saltos = forms.TypedChoiceField(
        label='Saltos', choices=[(n, f'A {_plural(n, "salto", "saltos")}') for n in range(1, MAX_SALTOS + 1)],
        coerce=int, required=False, empty_value=SALTOS, initial=SALTOS,
        error_messages={'invalid_choice': f'Los saltos van de 1 a {MAX_SALTOS}: salen los de {SALTOS}.'})
    retiradas = forms.BooleanField(required=False, label='Con las retiradas')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from red.models import Segmento
        from ubicaciones.models import Sede, Ubicacion
        campos = self.fields
        campos['sede'].queryset = Sede.objects.filter(~Sede.RETIRADOS)
        campos['ubicacion'].queryset = Ubicacion.objects.filter(~Ubicacion.RETIRADOS).select_related('sede')
        campos['ubicacion'].label_from_instance = lambda u: u.texto_completo()
        campos['segmento'].queryset = (Segmento.objects.select_related('vrf', 'sede')
                                       .order_by(F('vrf__nombre').asc(nulls_first=True), 'red'))
        campos['segmento'].label_from_instance = texto_segmento
        campos['maquina'].queryset = con_retirada(maquinas())

    def desplegables(self):
        return [self['sede'], self['ubicacion'], self['segmento']]

    def valores(self):
        """({campo: valor} de los filtros que valen, [lo que se dice de los que no]): uno que no vale no está."""
        if not self.is_bound:
            return {'saltos': SALTOS}, []
        self.is_valid()
        valores = {'saltos': SALTOS, **self.cleaned_data}
        errores = [f'{e} El diagrama sale sin ese filtro.' if campo != 'saltos' else e
                   for campo, lista in self.errors.items() for e in lista]
        return valores, errores


def _texto_sede(sede, sedes):
    return sedes.get(sede, '') if sede is not None else ''


def _otra_sede(sede, sedes):
    nombre = _texto_sede(sede, sedes)
    return 'sede', f'Otra sede: {nombre}' if nombre else 'Sin sede'


def _cerca(raiz, enlaces, saltos):
    """Las máquinas a `saltos` enlaces o menos de la raíz: {pk: saltos}, con un recorrido en anchura por los enlaces
    ya leídos."""
    vecinos = defaultdict(set)
    for e in enlaces:
        vecinos[e.equipo_a_id].add(e.equipo_b_id)
        vecinos[e.equipo_b_id].add(e.equipo_a_id)
    distancia, frente = {raiz: 0}, [raiz]
    for paso in range(1, saltos + 1):
        siguiente = []
        for m in frente:
            for v in sorted(vecinos[m]):
                if v not in distancia:
                    distancia[v] = paso
                    siguiente.append(v)
        frente = siguiente
    return distancia


def _ubicacion_filtrada(m):
    """La ubicación de una máquina para el filtro: la suya o, si no tiene, la de su anfitrión (una virtual va con su
    host, como en la sede calculada)."""
    if m.ubicacion_id:
        return m.ubicacion_id
    return m.host.ubicacion_id if m.host_id else None


def _dentro_de(pk, ubicaciones):
    """La ubicación y las que tiene dentro, a cualquier profundidad, con las ya leídas ({pk: (dentro de, ...)})."""
    hijas = defaultdict(list)
    for u, (padre, *_) in ubicaciones.items():
        hijas[padre].append(u)
    salida, pendientes = {pk}, [pk]
    while pendientes:
        for h in hijas[pendientes.pop()]:
            if h not in salida:
                salida.add(h)
                pendientes.append(h)
    return salida


def _motivos(filtro, datos):
    """Por qué no entra una máquina en lo que se pide: una función que da (tipo, texto) del primer filtro que no
    cumple, o None si los cumple todos. Los tipos: 'sede', 'ubicacion', 'segmento' y 'saltos'."""
    sede, ubicacion = filtro.get('sede'), filtro.get('ubicacion')
    segmento, alrededor = filtro.get('segmento'), filtro.get('maquina')
    saltos = filtro.get('saltos') or SALTOS
    cerca = _cerca(alrededor.pk, datos.enlaces, saltos) if alrededor is not None else None

    def motivo(m):
        suya = sede_de(m)
        if sede is not None and suya != sede.pk:
            return _otra_sede(suya, datos.sedes)
        if datos.dentro is not None and _ubicacion_filtrada(m) not in datos.dentro:
            return 'ubicacion', f'Fuera de {ubicacion.nombre}'
        if datos.en_segmento is not None:
            if m.pk not in datos.en_segmento:
                return 'segmento', 'Fuera del segmento'
            if segmento.sede_id and suya != segmento.sede_id:     # la VLAN 20 de una sede no es la de otra
                return _otra_sede(suya, datos.sedes)
        if cerca is not None and m.pk not in cerca:
            return 'saltos', f'A más de {_plural(saltos, "salto", "saltos")}'
        return None
    return motivo


def _minuscula(texto):
    return texto[:1].lower() + texto[1:]


def sede_de(maquina):
    """El id de la sede calculada de una máquina, o None: la anotación, si viene de maquinas(); si no
    (una máquina suelta), la misma regla con lo que tenga."""
    calculada = getattr(maquina, 'sede_calculada', _SIN)
    if calculada is not _SIN:
        return calculada
    if maquina.sede_id:
        return maquina.sede_id
    if maquina.ubicacion_id:
        return maquina.ubicacion.sede_id
    if maquina.host_id:
        host = maquina.host
        if host.sede_id:
            return host.sede_id
        if host.ubicacion_id:
            return host.ubicacion.sede_id
    return None


def _puertos(enlace):
    """Los puertos que tiene el enlace (sin consultas: vienen con él)."""
    return [p for p in (enlace.puerto_a if enlace.puerto_a_id else None,
                        enlace.puerto_b if enlace.puerto_b_id else None) if p is not None]


def velocidad_enlace(enlace):
    """(La velocidad del enlace en Mb/s o None, si sus dos puntas dicen velocidades distintas): la menor de las de sus
    dos puertos que se sepan, tal cual las deja el SNMP (ifHighSpeed)."""
    va = enlace.puerto_a.velocidad if enlace.puerto_a_id else None
    vb = enlace.puerto_b.velocidad if enlace.puerto_b_id else None
    sabidas = [v for v in (va, vb) if v]
    return (min(sabidas) if sabidas else None), len(sabidas) == 2 and va != vb


def es_uplink(enlace, ids_de_red):
    """Un uplink: sus dos extremos son equipos de red (como Enlace.marca_es_enlace, con los ids de las
    máquinas de red ya leídos) o uno de sus puertos tiene «Es enlace (a mano)»."""
    if enlace.equipo_a_id in ids_de_red and enlace.equipo_b_id in ids_de_red:
        return True
    return any(p.es_enlace_manual for p in _puertos(enlace))


@dataclass
class Lectura:
    """Lo que lee lee(): los enlaces (con sus puertos), las máquinas de sus extremos (con su sede calculada), los ids
    de las que son equipos de red, {máquina: (puertos, conectados)}, {sede: nombre}, {ubicación: (dentro de, nombre,
    ruta, sede)}, los equipos de red sin enlaces (con los filtros) y cuántos enlaces con una máquina retirada quedan
    sin dibujar. Con los filtros, también las máquinas del segmento (en_segmento) y las ubicaciones de la pedida y de
    las que tiene dentro (dentro); None, sin ese filtro."""
    enlaces: list
    maquinas: dict
    de_red: set
    puertos: dict
    sedes: dict
    ubicaciones: dict
    sin_enlaces: list
    retirados: int = 0
    en_segmento: set = None
    dentro: set = None


def del_segmento(segmento):
    """Los ids de las máquinas de un segmento, en dos consultas: las que tienen alguna IP en él (en su VRF, también
    en sus subsegmentos: Segmento.ips()) y, si tiene VLAN, las que tienen un puerto en ella, de acceso o permitida en
    un troncal. Que sean de su sede lo mira quien lo usa (con la sede calculada)."""
    from .models import PuertoRed
    salida = set(segmento.ips().exclude(maquina=None).order_by().values_list('maquina_id', flat=True))
    if segmento.vlan:
        v = segmento.vlan
        salida |= set(PuertoRed.objects.filter(Q(vlan_acceso=v) | Q(vlans_permitidas__contains=[v])).order_by()
                      .values_list('maquina_id', flat=True))
    return salida


def lee(filtro=None):
    """Lo que se dibuja, en un número fijo de consultas: ninguna por fila. Sin las máquinas retiradas ni sus enlaces
    (Maquina.RETIRADOS), salvo con
    filtro['retiradas']. `filtro`: los valores de DiagramaFiltro.valores(); de ellos, aquí solo se aplican a los
    equipos de red sin enlaces (los enlaces se leen todos: los vecinos de lo que entra salen atenuados)."""
    from maquinas.models import Maquina
    from ubicaciones.models import Sede, Ubicacion

    from .equipos import categorias_de_red, de_red
    from .models import Enlace, PuertoRed
    filtro = filtro or {}
    retiradas = getattr(Maquina, 'RETIRADOS', None)
    quita = retiradas is not None and not filtro.get('retiradas')
    enlaces, retirados = Enlace.objects.select_related('puerto_a', 'puerto_b'), 0
    if quita:
        de_retiradas = Maquina.objects.filter(retiradas).values('pk')
        retirados = Enlace.objects.filter(Q(equipo_a__in=de_retiradas) | Q(equipo_b__in=de_retiradas)).count()
        enlaces = enlaces.exclude(equipo_a__in=de_retiradas).exclude(equipo_b__in=de_retiradas)
    enlaces = list(enlaces)
    extremos = {pk for e in enlaces for pk in (e.equipo_a_id, e.equipo_b_id)}
    # aparte de los enlaces: la anotación de la sede va sobre Maquina, no sobre Enlace
    relacionados = ['categoria', 'ip_principal', 'modelo__fabricante', 'host', 'sistema_operativo', 'cluster']
    if hasattr(Maquina, 'lectura_snmp'):        # su última lectura del SNMP, cuando la tenga red-auto
        relacionados.append('lectura_snmp')
    consulta = maquinas() if quita else con_retirada(maquinas())     # con las retiradas, su title lo dice
    por_pk = {m.pk: m for m in consulta.filter(pk__in=extremos).select_related(*relacionados)}
    ubicaciones = {pk: resto for pk, *resto in Ubicacion.objects.values_list('pk', 'padre_id', 'nombre', 'ruta',
                                                                              'sede_id')}
    segmento, ubicacion = filtro.get('segmento'), filtro.get('ubicacion')
    en_segmento = del_segmento(segmento) if segmento is not None else None
    dentro = _dentro_de(ubicacion.pk, ubicaciones) if ubicacion is not None else None
    red = categorias_de_red()
    sueltos = []
    if filtro.get('maquina') is None:           # alrededor de una máquina no sale la lista
        sueltos = maquinas().filter(de_red(categorias=red)).exclude(pk__in=extremos)
        if quita:
            sueltos = sueltos.exclude(retiradas)
        if filtro.get('sede') is not None:
            sueltos = sueltos.filter(sede_calculada=filtro['sede'].pk)
        if dentro is not None:
            sueltos = sueltos.filter(Q(ubicacion__in=dentro) | Q(ubicacion__isnull=True, host__ubicacion__in=dentro))
        if en_segmento is not None:
            sueltos = sueltos.filter(pk__in=en_segmento)
            if segmento.sede_id:
                sueltos = sueltos.filter(sede_calculada=segmento.sede_id)
        sueltos = list(sueltos.select_related('categoria', 'ip_principal').order_by('nombre'))
    cuentas = (PuertoRed.objects.filter(maquina__in=[*por_pk, *(m.pk for m in sueltos)]).order_by().values('maquina')
               .annotate(total=Count('pk'), conectados=Count('pk', filter=Q(estado='conectado'))))
    red = set(red)
    return Lectura(
        enlaces=enlaces, maquinas=por_pk, de_red={pk for pk, m in por_pk.items() if m.categoria_id in red},
        puertos={c['maquina']: (c['total'], c['conectados']) for c in cuentas},
        sedes=dict(Sede.objects.values_list('pk', 'nombre')), ubicaciones=ubicaciones,
        sin_enlaces=sueltos, retirados=retirados, en_segmento=en_segmento, dentro=dentro)


# ------------------------------------------------------------------------------------------------ la página
def _ip(maquina):
    ip = maquina.ip_principal if maquina.ip_principal_id else None
    direccion = getattr(ip, 'direccion', None)
    return str(getattr(direccion, 'ip', direccion)) if direccion else ''


class _Pagina:
    """Lo que hace falta para montar las secciones: lo leído, lo que puede ver el usuario y cada máquina ya descrita
    (una vez, aunque salga en dos secciones)."""

    def __init__(self, datos, usuario):
        puede = usuario.has_perm if usuario is not None else (lambda permiso: False)
        self.datos = datos
        self.ver_maquina = puede('maquinas.view_maquina')
        self.ver_puerto = puede('conexiones.view_puertored')
        self.ver_ubicacion = puede('ubicaciones.view_ubicacion')
        self.ver_sede = puede('ubicaciones.view_sede')
        self.ahora = timezone.now()
        self._maquinas = {}
        # el símbolo de cada máquina (conexiones/simbolos.py), con lo que puede ver el usuario
        self.fuentes = simbolos.fuentes_de(usuario)
        self.simbolos = simbolos.de_maquinas(datos.maquinas.values(), self.fuentes)
        self.dibujos = set()        # los de los símbolos dibujados: van una vez en la página (simbolos.sprite)
        self.figuras = {}           # {figura: su id}: cada una, un <g> en la página (simbolos.figuras)
        self.leyenda = {}           # {máquina: (Simbolo, categoría)} de las dibujadas, para la leyenda de los iconos

    def simbolo(self, m):
        return self.simbolos.get(m.pk) or simbolos.simbolo(m, (), self.fuentes)

    def figura(self, m, fila=False):
        """El id de la figura de una máquina dibujada, en una caja o en una fila de un racimo (fila: solo lo de en
        medio; simbolos.de_fila), que va una vez en la página (simbolos.figuras: con cientos de switches iguales,
        una). La apunta en la leyenda tal como se dibuja: solo lo dibujado (una sección con demasiados equipos no
        dibuja nada) y, si sale en una caja, lo de la caja. Un icono propio que no va dibujado, con el de su tipo (en
        la leyenda también)."""
        s = self.simbolo(m)
        if simbolos.dibujo(s.base) is None:
            s = replace(s, base=simbolos.de_tipo(s.tipo))
        if fila:
            s = simbolos.de_fila(s)
        if not fila or m.pk not in self.leyenda:
            self.leyenda[m.pk] = (s, m.categoria.nombre if m.categoria_id else '')

        def pieza(nombre):
            if not nombre:
                return '', ''
            if simbolos.dibujo(nombre) is None:
                nombre = simbolos.de_tipo(s.tipo)
            self.dibujos.add(nombre)
            return nombre, simbolos.estilo(nombre)
        figura = ((s.tipo, pieza(s.grande)) if fila else
                  (s.tipo, pieza(s.grande), pieza(s.izquierda), pieza(s.derecha), s.letras))
        return self.figuras.setdefault(figura, f'inv-f{len(self.figuras)}')

    def maquina(self, m):
        """Lo que se dice de una máquina en su caja, en su title y en la lista."""
        if m.pk in self._maquinas:
            return self._maquinas[m.pk]
        from nucleo.ficha import hace
        d = self.datos
        sede = sede_de(m)
        categoria = m.categoria.nombre if m.categoria_id else ''
        ip = _ip(m)
        total, conectados = d.puertos.get(m.pk, (0, 0))
        puertos = (f'{_plural(total, "puerto", "puertos")}, {conectados} conectado{"s" if conectados != 1 else ""}'
                   if total else '')
        ubicacion = d.ubicaciones.get(m.ubicacion_id) if m.ubicacion_id else None
        visto = getattr(m, 'visto_por_ultima_vez', None)        # lo pone b-maq
        lectura = getattr(getattr(m, 'lectura_snmp', None), 'ultima_buena', None)    # red-auto
        retirada = getattr(m, 'es_retirada', False)             # solo se dibuja con «Con las retiradas»
        s = self.simbolo(m)
        lineas = [m.nombre, ' · '.join(x for x in (categoria, m.get_estado_display()) if x),
                  'Retirada (sale por «Con las retiradas»)' if retirada else '',
                  f'Sede: {_texto_sede(sede, d.sedes)}' if sede is not None else 'Sin sede',
                  f'Ubicación: {ubicacion[2] or ubicacion[1]}' if ubicacion else '',
                  f'IP principal: {ip}' if ip else '', puertos.capitalize(), *s.lineas(),
                  f'Modelo: {m.modelo}' if m.modelo_id else '',
                  f'Visto por última vez: {hace(visto, self.ahora)}' if visto else '',
                  f'Leído por SNMP: {hace(lectura, self.ahora)}' if lectura else '']
        info = {
            'clave': f'm{m.pk}', 'pk': m.pk, 'nombre': m.nombre, 'corto': corta(m.nombre), 'sede': sede,
            'sede_nombre': _texto_sede(sede, d.sedes),
            'url': m.get_absolute_url() if self.ver_maquina else None, 'color': m.color_estado(),
            'estado': m.estado, 'estado_texto': m.get_estado_display(),
            'detalle': corta(' · '.join(x for x in (categoria, ip) if x) or m.get_tipo_display(), LETRAS + 4),
            'puertos': puertos.replace(', ', ' · '),
            'titulo': '\n'.join(x for x in lineas if x), 'retirada': retirada,
            'etiqueta': ', '.join(x for x in (m.nombre, categoria, m.get_estado_display().lower(),
                                              'retirada' if retirada else '') if x)}
        self._maquinas[m.pk] = info
        return info

    def puerto(self, p):
        """El nombre de un puerto junto a su punta: abreviado en el dibujo; tal cual lo da el equipo, en su title."""
        from nucleo.ficha import hace
        if p is None:
            return None
        partes = [f'Puerto {p.puerto}', p.get_estado_display(), texto_velocidad(p.velocidad),
                  f'VLAN {p.vlan_acceso}' if p.vlan_acceso else '', p.descripcion,
                  f'visto {hace(p.visto_por_ultima_vez, self.ahora)}' if p.visto_por_ultima_vez else '']
        return {'texto': p.puerto, 'corto': corta(abrevia_puerto(p.puerto), LETRAS_PUERTO),
                'url': p.get_absolute_url() if self.ver_puerto else None,
                'titulo': ' · '.join(x for x in partes if x)}

    def enlace(self, e, motivo):
        """Lo de un cable: su velocidad, si es un uplink lento, si un puerto está caído, su medio y su title.
        `motivo(pk)`: por qué va atenuado cada extremo en esta sección ((tipo, texto) o None)."""
        from nucleo.ficha import hace
        d = self.datos
        mbps, distintas = velocidad_enlace(e)
        uplink = es_uplink(e, d.de_red)
        lento = uplink and mbps is not None and mbps <= LENTO_MBPS
        caidos = [p for p in _puertos(e) if p.estado in ESTADOS_CAIDOS]
        a, b = self.maquina(d.maquinas[e.equipo_a_id]), self.maquina(d.maquinas[e.equipo_b_id])

        def lado(m, p):
            if p is None:
                return m['nombre']
            v = texto_velocidad(p.velocidad)
            return f'{m["nombre"]} · {p.puerto}' + (f' ({v})' if v else '')
        pa, pb = (e.puerto_a if e.puerto_a_id else None), (e.puerto_b if e.puerto_b_id else None)
        visto = f'visto {hace(e.ultima_vez, self.ahora)}' if e.ultima_vez else ''
        partes = [f'{lado(a, pa)} ↔ {lado(b, pb)}', e.get_medio_display(), e.get_origen_display(), visto]
        if distintas:
            partes.append('las dos puntas dicen velocidades distintas')
        if lento:
            partes.append(f'uplink a {LENTO_MBPS} Mb/s o menos')
        partes += [f'{(a if p.maquina_id == e.equipo_a_id else b)["nombre"]} · {p.puerto}: '
                   f'{p.get_estado_display().lower()}' for p in caidos]
        clases = [f'inv-v-{clase_velocidad(mbps)}', f'inv-m-{e.medio or "cobre"}']
        clases += [c for c, si in (('inv-lento', lento), ('inv-caido', caidos), ('inv-distintas', distintas)) if si]
        va = texto_velocidad(pa.velocidad) if pa else ''
        vb = texto_velocidad(pb.velocidad) if pb else ''
        return {
            'pk': e.pk, 'url': e.get_absolute_url(), 'a': a, 'b': b,
            'puerto_a': self.puerto(pa), 'puerto_b': self.puerto(pb),
            'mbps': mbps, 'velocidad': texto_velocidad(mbps),
            'velocidades': f'{va} / {vb}' if distintas else texto_velocidad(mbps),
            'distintas': distintas, 'uplink': uplink, 'lento': lento, 'caido': bool(caidos),
            'medio': e.get_medio_display(), 'origen': e.get_origen_display(), 'ultima_vez': e.ultima_vez,
            'visto': hace(e.ultima_vez, self.ahora) if e.ultima_vez else '',
            # en la lista, por qué va atenuado cada extremo («otra sede: Sede norte», «fuera del segmento»...)
            'fuera_a': _minuscula(motivo(e.equipo_a_id)[1]) if motivo(e.equipo_a_id) else '',
            'fuera_b': _minuscula(motivo(e.equipo_b_id)[1]) if motivo(e.equipo_b_id) else '',
            'texto': f'{lado(a, pa)} ↔ {lado(b, pb)}', 'titulo': ' · '.join(x for x in partes if x),
            'clases': ' '.join(clases)}


def _ubicacion_de(m, datos):
    """La ubicación en cuyo recuadro va una máquina: la suya o, si no tiene, la de su anfitrión (una virtual va con
    su host), si es de su misma sede calculada."""
    sede = sede_de(m)
    for pk in (m.ubicacion_id, m.host.ubicacion_id if m.host_id else None):
        if pk and pk in datos.ubicaciones and datos.ubicaciones[pk][3] == sede:
            return pk
    return None


def _grupos(nodos, pagina, ruta_sin):
    """Los recuadros de las ubicaciones de los nodos (y de las que las contienen) y, si alguno no tiene, el de «Sin
    ubicación» (con `ruta_sin` por ruta), aunque no la tenga ninguno. Los atenuados (fuera) van fuera de todos."""
    datos = pagina.datos
    grupos, sin = {}, []
    for n in nodos:
        if n.fuera:
            continue
        pk = _ubicacion_de(n.datos, datos)
        if pk is None:
            sin.append(n)
            continue
        n.grupo = pk
        while pk is not None and pk not in grupos and pk in datos.ubicaciones:
            padre, nombre, _, _ = datos.ubicaciones[pk]
            grupos[pk] = Grupo(pk, padre, datos={'nombre': nombre})
            pk = padre
    for pk, g in grupos.items():
        # sede › ubicación › sububicación, desde los nombres de las que la contienen
        camino, arriba, vistos = [], pk, set()
        while arriba is not None and arriba in datos.ubicaciones and arriba not in vistos:
            vistos.add(arriba)
            camino.append(datos.ubicaciones[arriba][1])
            arriba = datos.ubicaciones[arriba][0]
        ruta = ' › '.join([_texto_sede(datos.ubicaciones[pk][3], datos.sedes)] + camino[::-1])
        g.datos.update({'ruta': ruta, 'url': reverse('ubicaciones:ubicacion', args=[pk]) if pagina.ver_ubicacion
                        else None})
    if sin:
        grupos[SIN_UBICACION] = Grupo(SIN_UBICACION, datos={'nombre': 'Sin ubicación', 'ruta': ruta_sin, 'url': None,
                                                             'sin': True})
        for n in sin:
            n.grupo = SIN_UBICACION
    for g in grupos.values():
        g.datos['corto'], g.datos['ruta_corta'] = corta(g.datos['nombre'], 40), corta(g.datos['ruta'], 70)
        g.minimo = max(RECUADRO_MIN, 2 * RECUADRO_RELLENO + max(len(g.datos['corto']) * 7.8,
                                                                len(g.datos['ruta_corta']) * 6.2))
    return list(grupos.values())


def _seccion(ident, titulo, enlaces, pagina, motivo, ruta_sin, raiz=None, url=None, icono='ti-building'):
    """Una sección: los equipos que entran (los de una sede o los de alrededor de una máquina) y, atenuados, sus
    vecinos que no, colocados con coloca() en los recuadros de sus ubicaciones, y lo que necesita la plantilla.
    `motivo(pk)`: por qué va atenuado un equipo en esta sección ((tipo, texto) o None); `raiz`: el que va arriba (la
    máquina alrededor de la que se mira), con la clase inv-actual."""
    datos = pagina.datos
    nodos, aristas, de_enlace = {}, [], {}
    for e in enlaces:
        for pk in (e.equipo_a_id, e.equipo_b_id):
            if pk not in nodos:
                nodos[pk] = Nodo(pk, fuera=motivo(pk) is not None, datos=datos.maquinas[pk])
        de_enlace[e.pk] = pagina.enlace(e, motivo)
        aristas.append(Arista(e.pk, e.equipo_a_id, e.equipo_b_id, datos=e,
                              puerto_a=e.puerto_a.puerto if e.puerto_a_id else '',
                              puerto_b=e.puerto_b.puerto if e.puerto_b_id else ''))
    # con demasiados equipos no se coloca (ni se lee nada más): sale el aviso y la lista, abierta
    demasiados = ''
    if len(nodos) > TOPE_NODOS:
        cuantos = f'{len(nodos):,}'.replace(',', '.')
        demasiados = (f'{cuantos} equipos alrededor de {datos.maquinas[raiz].nombre}: demasiados para dibujarlos de '
                      f'una vez. Mira menos saltos alrededor o filtra por segmento.' if raiz in nodos else
                      f'{cuantos} equipos con enlaces en {titulo}: demasiados para dibujarlos de una vez. Filtra por '
                      f'segmento o mira alrededor de una máquina.')
        dibujo = {'ancho': '0', 'alto': '0', 'cajas': [], 'trazos': [], 'puertos': [], 'racimos': [],
                  'recuadros': [], 'raices': [], 'nombres': []}
    else:
        dibujo = _dibujo(nodos, aristas, de_enlace, pagina, motivo, ruta_sin, raiz)
    return _resumen(ident, titulo, enlaces, nodos, de_enlace, dibujo, pagina, motivo, raiz, url, icono, demasiados)


def _dibujo(nodos, aristas, de_enlace, pagina, motivo, ruta_sin, raiz):
    """La geometría de una sección (coloca(), en los recuadros de sus ubicaciones) con lo que necesita la plantilla:
    las cajas, los cables, las etiquetas de los puertos, los racimos, los recuadros y los nombres del buscador.
    Va en bucles de plantilla: con 300 switches y 600 hojas (tests_diagrama.CientosDeEquipos) la página se monta en
    menos de un segundo en local, así que no hace falta pasarlo a format_html."""
    datos = pagina.datos
    grupos = _grupos(list(nodos.values()), pagina, ruta_sin)
    col = coloca(list(nodos.values()), aristas, raiz=raiz, grupos=grupos)

    def caja(pk, fuera, fila=False):
        """La de una máquina en esta sección (una copia: la que no entra va atenuada, con el motivo), con su figura
        (la de una caja o la de una fila de un racimo)."""
        info = dict(pagina.maquina(datos.maquinas[pk]))
        info['fuera'], info['otra'], info['actual'] = fuera, '', pk == raiz
        info['figura'] = pagina.figura(datos.maquinas[pk], fila)
        if fuera:
            info['otra'] = motivo(pk)[1]
            info['titulo'] += f'\nAtenuada ({_minuscula(info["otra"])})'
            info['etiqueta'] += f' ({_minuscula(info["otra"])})'
        return info

    cajas = []
    for pk, (x, y, ancho, alto) in col.cajas.items():
        c = caja(pk, nodos[pk].fuera)
        x0, y0 = float(x), float(y)
        c.update({'x': x, 'y': y, 'ancho': ancho, 'alto': alto, 'tx': _n(x0 + ICONO + 20), 'ty': _n(y0 + 17),
                  'ty2': _n(y0 + 32), 'ty3': _n(y0 + 46), 'linea3': c['otra'] if c['fuera'] else c['puertos'],
                  'fx': _n(x0 + 8), 'fy': _n(y0 + (ALTO - ICONO) / 2)})
        cajas.append(c)
    trazos, puertos = [], []
    for clave, t in col.trazos.items():
        e = de_enlace[clave]
        unidos = {'data_a': e['a']['clave'], 'data_b': e['b']['clave']}
        trazos.append({**e, **unidos, 'd': t['d'], 'mx': t['m'][0], 'my': _n(float(t['m'][1]) + 4)})
        for p, (px, py) in ((e['puerto_a'], t['ea']), (e['puerto_b'], t['eb'])):
            if p is not None:
                puertos.append({**p, **unidos, 'x': px, 'y': py})
    racimos = []
    for r in col.racimos:
        ry = float(r.y)
        bus, columnas, filas = [r.trazo['d']], {}, []
        for clave_nodo, clave_arista, fx, fy in r.filas:
            fx, fy = float(fx), float(fy)
            medio = fy + FILA_ALTO / 2
            e = de_enlace[clave_arista]
            del_padre, de_la_hoja = ((e['puerto_a'], e['puerto_b']) if e['a']['pk'] == r.padre
                                     else (e['puerto_b'], e['puerto_a']))
            c = caja(clave_nodo, nodos[clave_nodo].fuera, fila=True)
            c.update({'x': _n(fx + FILA_CAJA), 'y': _n(fy), 'ancho': _n(FILA_CAJA_ANCHO), 'alto': _n(FILA_ALTO),
                      'tx': _n(fx + FILA_CAJA + FILA_ICONO + 10), 'ty': _n(fy + 13), 'ty2': _n(fy + 25),
                      'ix': _n(fx + FILA_CAJA + 5), 'iy': _n(fy + (FILA_ALTO - FILA_ICONO) / 2),
                      'corto': corta(c['nombre'], FILA_LETRAS),
                      'detalle': c['otra'] if c['fuera'] else corta(c['detalle'], FILA_LETRAS + 6)})
            columnas.setdefault(fx, []).append(medio)
            unidos = {'data_a': e['a']['clave'], 'data_b': e['b']['clave']}
            filas.append({
                'caja': c, 'enlace': {**e, **unidos, 'd': f'M{_n(fx + 4)} {_n(medio)}H{_n(fx + FILA_RAMA)}',
                                      'vx': _n(fx + RACIMO_COLUMNA - 4), 'vy': _n(medio + 4)},
                'puertos': ([{**del_padre, **unidos, 'x': _n(fx + FILA_PUERTO), 'y': _n(medio + 4)}] if del_padre
                            else [])})
            if de_la_hoja:
                filas[-1]['puertos'].append({**de_la_hoja, **unidos, 'x': _n(fx + FILA_SU_PUERTO),
                                             'y': _n(medio + 4),
                                             'corto': corta(abrevia_puerto(de_la_hoja['texto']), 6)})
        # el bus: del cable que llega al racimo a la primera fila de cada columna y, en cada una, hasta la última
        arriba = ry + FILA_SEP / 2
        llega_x, _ = (float(v) for v in r.trazo['pb'])
        xs = sorted(columnas)
        bus.append(f'M{_n(llega_x)} {_n(ry)}V{_n(arriba)}M{_n(min(xs[0] + 4, llega_x))} {_n(arriba)}'
                   f'H{_n(max(xs[-1] + 4, llega_x))}')
        bus += [f'M{_n(x + 4)} {_n(arriba)}V{_n(max(columnas[x]))}' for x in xs]
        racimos.append({'x': r.x, 'y': r.y, 'ancho': r.ancho, 'alto': r.alto, 'bus': ' '.join(bus),
                        'filas': filas})
    por_grupo = {g.clave: g for g in grupos}
    recuadros = []
    for r in col.recuadros:
        g = por_grupo[r.grupo].datos
        x0, y0 = float(r.x), float(r.y)
        recuadros.append({**g, 'x': r.x, 'y': r.y, 'ancho': r.ancho, 'alto': r.alto, 'nivel': min(r.nivel, 3),
                          'tx': _n(x0 + RECUADRO_RELLENO), 'ty': _n(y0 + 21), 'ty2': _n(y0 + 37),
                          'titulo': g['ruta'] if not g.get('sin') else ' · '.join(x for x in ('Sin ubicación',
                                                                                              g['ruta']) if x)})
    # el buscador: los nombres de lo dibujado (las cajas y las filas de los racimos), sin repetir
    vistos = {}
    for c in cajas + [f['caja'] for r in racimos for f in r['filas']]:
        vistos.setdefault((c['nombre'].lower(), c['clave']), {'nombre': c['nombre'], 'clave': c['clave']})
    return {'ancho': col.ancho, 'alto': col.alto, 'cajas': cajas, 'trazos': trazos, 'puertos': puertos,
            'racimos': racimos, 'recuadros': recuadros, 'raices': [f'm{pk}' for pk in col.raices],
            'nombres': [vistos[k] for k in sorted(vistos)]}


def _resumen(ident, titulo, enlaces, nodos, de_enlace, dibujo, pagina, motivo, raiz, url, icono, demasiados):
    """Lo que dice una sección (dibujada o no): el texto del lector de pantalla, la leyenda, la lista de sus enlaces
    y el resumen de su cabecera."""
    datos = pagina.datos
    # lo que la resume: la raíz pedida o el que tiene más enlaces de los suyos, cuántos más y cuántos enlaces
    propias = [pk for pk, nodo in nodos.items() if not nodo.fuera]
    grado = Counter(pk for e in enlaces for pk in (e.equipo_a_id, e.equipo_b_id))
    principal = raiz if raiz in nodos else min(propias or nodos, key=lambda pk: (
        -grado[pk], datos.maquinas[pk].nombre.lower(), pk))
    n_lentos = sum(1 for e in de_enlace.values() if e['lento'])
    texto = (f'{datos.maquinas[principal].nombre} y {_plural(len(nodos) - 1, "equipo más", "equipos más")} unidos '
             f'por {_plural(len(enlaces), "enlace", "enlaces")}')
    if n_lentos:
        texto += f'; {_plural(n_lentos, "uplink", "uplinks")} a {LENTO_MBPS} Mb/s o menos'
    estados = Counter(datos.maquinas[pk].estado for pk in propias)
    colores = {datos.maquinas[pk].estado: datos.maquinas[pk].color_estado() for pk in propias}
    from maquinas.models import Maquina
    leyenda = [{'texto': texto_estado, 'color': colores[valor], 'n': estados[valor]}
               for valor, texto_estado in Maquina._meta.get_field('estado').choices if estados[valor]]
    filas = sorted(de_enlace.values(), key=lambda e: (e['a']['nombre'].lower(), natural(
        e['puerto_a']['texto'] if e['puerto_a'] else ''), e['b']['nombre'].lower(), e['pk']))
    # por qué van atenuados los que no entran, para la leyenda: «de otra sede», «fuera del segmento»...
    motivos = {}
    for pk, nodo in nodos.items():
        if nodo.fuera:
            tipo, texto_motivo = motivo(pk)
            motivos.setdefault(tipo, 'de otra sede' if tipo == 'sede' else _minuscula(texto_motivo))
    n_fuera = len(nodos) - len(propias)
    resumen = [_plural(len(propias), 'equipo', 'equipos'), _plural(len(enlaces), 'enlace', 'enlaces')]
    if n_fuera:
        resumen.append(_plural(n_fuera, 'de otra sede', 'de otras sedes') if set(motivos) == {'sede'}
                       else _plural(n_fuera, 'atenuado', 'atenuados'))
    if n_lentos:
        resumen.append(_plural(n_lentos, 'uplink lento', 'uplinks lentos'))
    return {
        'id': ident, 'nombre': titulo, 'url': url, 'icono': icono, **dibujo, 'demasiados': demasiados,
        'filas': filas, 'leyenda': leyenda,
        'n_equipos': len(propias), 'n_enlaces': len(enlaces), 'n_lentos': n_lentos,
        'hay_fuera': bool(n_fuera), 'atenuados': ', '.join(motivos[t] for t in sorted(motivos)),
        'hay_caidos': any(e['caido'] for e in de_enlace.values()),
        'resumen': ' · '.join(resumen), 'titulo_svg': f'Vista de cables: {titulo}', 'texto': texto + '.',
        'etiqueta': f'Vista de cables de {titulo}. {texto}.'}


def _por_sede(enlaces, entran, motivo, pagina):
    """Una sección por sede (la calculada, por nombre, y al final «Sin sede»), con los enlaces de lo que entra en
    ella: un enlace entre dos sedes sale en las dos, con el otro extremo atenuado."""
    datos = pagina.datos
    por_sede = defaultdict(list)
    for e in enlaces:
        sedes = {sede_de(datos.maquinas[pk]) for pk in (e.equipo_a_id, e.equipo_b_id) if pk in entran}
        for s in sorted(sedes, key=lambda s: (s is None, s or 0)):
            por_sede[s].append(e)
    secciones = []
    for s in sorted(por_sede, key=lambda s: (s is None, _texto_sede(s, datos.sedes).lower(), s or 0)):
        def en_esta(pk, s=s):
            # lo que no entra, con su motivo; lo que entra pero es de otra sede, también atenuado
            m = datos.maquinas[pk]
            return motivo(m) or (_otra_sede(sede_de(m), datos.sedes) if sede_de(m) != s else None)
        titulo = _texto_sede(s, datos.sedes) or 'Sin sede'
        secciones.append(_seccion(
            f'red-{s}' if s is not None else 'red-sin-sede', titulo, por_sede[s], pagina, en_esta,
            _texto_sede(s, datos.sedes) or 'Sin sede',
            url=reverse('ubicaciones:sede', args=[s]) if s is not None and pagina.ver_sede else None))
    return secciones


def _sin_filtros(valores):
    """La URL de la página con los filtros que valen menos los de alrededor de una máquina (lo que la quita)."""
    params = {clave: valores[clave].pk for clave in ('sede', 'ubicacion', 'segmento') if valores.get(clave)}
    if valores.get('retiradas'):
        params['retiradas'] = 'on'
    return reverse('conexiones:diagrama') + (f'?{urlencode(params)}' if params else '')


def de_pagina(filtro=None, usuario=None):
    """
    El contexto de la página «Vista de cables». `filtro`: un DiagramaFiltro (o lo que se le da: request.GET);
    sin él, todo. Sin la máquina: una sección por sede con lo que entra en los filtros; con ella, una sola,
    «Alrededor de X», con X arriba. Además, las cifras de arriba, los uplinks lentos, los equipos de red sin enlaces
    (con los mismos filtros) y el formulario de los filtros, con lo que no valía dicho en errores_filtro.
    """
    from importacion.permisos import puede_importar
    from maquinas.models import Maquina

    from .models import MedioEnlace
    formulario = filtro if isinstance(filtro, DiagramaFiltro) else DiagramaFiltro(filtro or None)
    valores, errores = formulario.valores()
    datos = lee(valores)
    pagina = _Pagina(datos, usuario)
    motivo = _motivos(valores, datos)
    con_los_dos = [e for e in datos.enlaces if e.equipo_a_id in datos.maquinas and e.equipo_b_id in datos.maquinas]
    entran = {pk for pk, m in datos.maquinas.items() if motivo(m) is None}
    # un enlace entre dos que no entran no se dibuja
    enlaces = [e for e in con_los_dos if e.equipo_a_id in entran or e.equipo_b_id in entran]
    alrededor = valores.get('maquina')
    if alrededor is None:
        secciones = _por_sede(enlaces, entran, motivo, pagina)
    elif enlaces:
        secciones = [_seccion(
            f'red-alrededor-{alrededor.pk}', f'Alrededor de {alrededor.nombre}', enlaces, pagina,
            lambda pk: motivo(datos.maquinas[pk]), '', raiz=alrededor.pk,
            url=alrededor.get_absolute_url() if pagina.ver_maquina else None, icono='ti-topology-star-3')]
    else:
        secciones = []
    lentos = {e['pk']: e for s in secciones for e in s['filas'] if e['lento']}
    vistos = [e.ultima_vez for e in enlaces if e.ultima_vez]
    sin_enlaces = []
    for m in datos.sin_enlaces:
        total, _ = datos.puertos.get(m.pk, (0, 0))
        sin_enlaces.append({
            'nombre': m.nombre, 'url': m.get_absolute_url() if pagina.ver_maquina else None,
            'categoria': m.categoria.nombre if m.categoria_id else '', 'color': m.color_estado(),
            'estado': m.get_estado_display(), 'sede': _texto_sede(sede_de(m), datos.sedes), 'puertos': total,
            'url_enlaces': reverse('conexiones:enlace_lista') + f'?maquina={m.pk}'})
    hay_filtros = any(valores.get(c) for c in ('sede', 'ubicacion', 'segmento', 'maquina', 'retiradas'))
    vacio = ''
    if not secciones and con_los_dos:
        if alrededor is not None and getattr(alrededor, 'es_retirada', False) and not valores.get('retiradas'):
            vacio = f'{alrededor.nombre} está retirada: sus enlaces salen con «Con las retiradas».'
        elif alrededor is not None:
            vacio = f'{alrededor.nombre} no tiene ningún enlace que dibujar.'
        else:
            vacio = 'Ningún enlace con estos filtros.'
    puede_anadir = usuario is not None and usuario.has_perm('conexiones.add_enlace')
    url_importar = (reverse('importacion:inicio') + '?plantilla=enlaces'
                    if usuario is not None and puede_importar(usuario, 'conexiones.Enlace') else None)
    # el formulario, con lo que vale (lo que no, ya no sale: se dice arriba)
    mostrado = DiagramaFiltro(initial={c: v for c, v in valores.items() if v is not None})
    # la leyenda de los símbolos (lo dibujado y el ejemplo) y sus dibujos, una vez en la página; sin nada dibujado
    # (secciones con demasiados equipos), sin leyenda
    leyenda = simbolos.leyenda(pagina.leyenda.values()) if pagina.leyenda else []
    pagina.dibujos.update(f['dibujo'] for grupo in leyenda for f in grupo['filas'] if f['svg'])
    muestra = simbolos.muestra()
    if leyenda:
        pagina.dibujos.update(muestra['dibujos'])
    return {
        'diagramas': secciones, 'lentos': sorted(lentos.values(), key=lambda e: e['texto'].lower()),
        'sin_enlaces': sin_enlaces, 'retirados': datos.retirados,
        'n_equipos': len(entran), 'n_enlaces': len(enlaces), 'n_lentos': len(lentos),
        'ahora': pagina.ahora, 'ultimo_visto': max(vistos) if vistos else None,
        'refresco': REFRESCO, 'refresco_minutos': REFRESCO // 60,
        'grosores': GROSORES, 'medios': [{'clase': v, 'texto': t} for v, t in MedioEnlace.choices],
        'lento_mbps': LENTO_MBPS,
        'sprite': simbolos.sprite(pagina.dibujos) + simbolos.figuras(pagina.figuras), 'leyenda_simbolos': leyenda,
        'muestra': muestra,
        'puede_anadir': puede_anadir, 'url_importar': url_importar,
        'filtro': mostrado, 'errores_filtro': errores, 'hay_filtros': hay_filtros, 'vacio': vacio,
        'con_retiradas': getattr(Maquina, 'RETIRADOS', None) is not None,
        'alrededor': {'nombre': alrededor.nombre, 'quitar': _sin_filtros(valores)} if alrededor is not None else None}
