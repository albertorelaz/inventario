"""
Mapa de la red: las ubicaciones con todo lo que tienen dentro (hipervisores y sus máquinas virtuales, NAS, switches...),
los segmentos (las redes: el 10..., el 192...) y cómo se unen, para verlo de lejos y de cerca. Lo dibuja en el
navegador Cytoscape.js (solo su núcleo, sin extensiones: static/conexiones/mapa.js); aquí se leen los datos y se
calcula dónde va cada cosa, una sola vez y para los tres niveles.

Las redes no se dibujan de entrada (con diez redes, sus líneas cruzando el mapa no se entienden): el navegador las
oculta y las enseña la casilla «Ver redes (nivel 3)». Sin ella, el desplegable «Redes» resalta las máquinas de una
(redes: lo que se resalta de cada una en cada nivel). Los datos las llevan siempre (sus nodos y sus líneas), y su
sitio: una franja encima de todo el mapa (coloca_redes), así que sin ellas el mapa no tiene huecos. Si de lejos no
caben (con muchas redes, su letra no se leería), de lejos no salen (redes_caben): solo en el medio y de cerca, donde
cada línea lleva, junto a su máquina, el nombre de su red (su píldora puede quedar fuera de la pantalla).

Qué sale:
- Las ubicaciones marcadas «En el mapa» (Ubicacion.en_mapa) que no están retiradas (ni su sede), cada una en su sede
  y dentro de la que la contiene. Una sin marcar oculta todo lo que tiene dentro, a cualquier profundidad (las
  ubicaciones y sus máquinas), aunque lo de dentro esté marcado: cada una guarda su marca, y al volver a marcar la de
  arriba, cada una de dentro sale o no según la suya (ocultas).
- Las máquinas sin retirar de esas ubicaciones; las virtuales, dentro de su anfitrión (aunque digan otra ubicación),
  y si su anfitrión no sale, en su ubicación; pero si su anfitrión está en una ubicación oculta, tampoco salen (van con
  él). Las que no tienen ubicación (ni anfitrión con ella), en un recuadro «Sin ubicación», solo con el filtro que lo
  pide.
- Los segmentos con alguna máquina del mapa: cada IP es del segmento más pequeño de su VRF que la contiene (como en
  red/models.py). Cada máquina se une con los segmentos de sus IPs (nivel 3: lo que se habla por IP, a través de los
  routers y cortafuegos que están en varios).
- Los enlaces (cables, LLDP/CDP, de puerto a puerto) entre dos máquinas del mapa (nivel 2), con sus puertos y su
  velocidad. Los que van a una máquina que no sale (en una ubicación oculta o fuera del filtro; no las retiradas), en
  el panel de la que sí sale: «Cables fuera del mapa».
- Las pasarelas: las máquinas que unen segmentos (lo que se habla de un rango a otro pasa por ellas): las que tienen
  la puerta de enlace de un segmento (la IP de Segmento.puerta_enlace, en su VRF) y los equipos de red con IPs en dos
  o más. Un servidor con dos tarjetas en dos redes no lo es (no es un equipo de red).

Los tres niveles (NIVELES, los mismos que lee el navegador): según cuánto se acerca uno, se ve más.
- Lejos: cada ubicación de arriba, un recuadro con, arriba, el símbolo de sus pasarelas y de sus hipervisores (de
  más de HIPERVISORES_LEJOS, uno: «12 hipervisores») y, debajo, su resumen («2 hipervisores · 7 NAS · 3 switches»).
  Con «Ver redes» (si caben), las redes en la franja de encima; de cada pasarela, una línea discontinua, del color de
  la red, a cada red en la que está; de cada ubicación, una más clara a cada red en la que tiene algo más. Los enlaces
  no salen.
- Medio: dentro de cada ubicación, sus máquinas por categoría: un hipervisor es un solo nodo con «+N MV» debajo;
  varias de la misma categoría sin enlaces (7 NAS) van juntas en un nodo «NAS ×7»; los equipos de red
  (conexiones/equipos.py), las que tienen enlaces y las que van solas, cada una en su nodo. Cada nodo, con su nombre,
  su IP y su fabricante y modelo. Las líneas a las redes: de cada equipo de red y cada pasarela, la suya; de lo
  demás, una por ubicación (de su recuadro) y red, para que cientos de máquinas no sean una maraña.
- Cerca: todo: las virtuales dentro de su hipervisor, cada NAS por separado, las líneas de cada máquina a sus
  redes (más claras) y los enlaces de nivel 2 (finos, continuos y grises, con los puertos en sus puntas).
En el medio y de cerca, cada línea a una red lleva su nombre junto a lo que sale (data.red y su sitio en la línea,
data.orden); de una que va a más de REDES_CON_NOMBRE, solo al pulsarla (clase muchas).

La colocación (coloca) es la del nivel más cercano, con todo abierto: cada ubicación es un recuadro del tamaño de todo
lo que tiene, y lo de los otros niveles va encima de lo que resume (el nodo «NAS ×7», en el centro de sus siete NAS).
Así, al acercarse, nada se mueve: aparece lo de dentro. Lo de lejos (las pasarelas y los hipervisores) va en una
rejilla arriba del recuadro de arriba (de lejos, vacío): al acercarse se funde con su máquina, en su sitio. Los
recuadros van en estanterías (filas de un ancho que deja el conjunto más o menos como la pantalla), las ubicaciones
dentro de su sede y las sedes una al lado de otra; las redes, en la franja de encima, cada una sobre sus máquinas.
Cada paso es lineal en lo que coloca: cientos de máquinas se colocan en milisegundos.

Se lee con un número fijo de consultas, sean cuantas sean las máquinas (lee). El permiso es el del diagrama de los
cables (ver los enlaces); el enlace a la ficha de cada cosa, solo si se puede ver.
"""
import functools
import ipaddress
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django import forms
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from nucleo import iconos

from . import simbolos
from .diagrama import abrevia_puerto, corta, texto_segmento, texto_velocidad, velocidad_enlace

# los niveles: por debajo de MEDIO, lejos; desde CERCA, cerca (el zoom de Cytoscape: 1 es el tamaño real). Con la
# letra de cada uno, que llevan los elementos en data.niveles: en cuáles se ven
NIVELES = {'medio': 0.5, 'cerca': 1.1}
LEJOS, MEDIO, CERCA = 'l', 'm', 'n'
REFRESCO = 300              # segundos: el mapa se vuelve a leer solo, sin cambiar lo que se está mirando

# la geometría (en las unidades de Cytoscape: a zoom 1, píxeles)
CELDA = (190, 132)          # lo que ocupa una máquina: su nodo y, debajo, su nombre, su IP y su modelo
NODO = 46
CELDA_MV = (176, 124)
NODO_MV = 38
RELLENO = 28                # dentro de cada recuadro
SEP = 36                    # entre las cosas de un recuadro
SEP_RECUADRO = 64           # entre recuadros: cabe el nombre de cada uno, encima
COLUMNAS_MV = 4             # las virtuales de un hipervisor, en filas de como mucho estas
HUECO_MV = 30               # entre un hipervisor y el recuadro de sus virtuales: cabe su nombre en el nivel medio
HIPERVISORES_LEJOS = 6      # de lejos, cada hipervisor de una ubicación con su símbolo; con más, uno con cuántos
CABLES_CON_PUERTOS = 3      # de cerca, los puertos en la punta de una máquina con más cables, solo al pulsarla
REDES_CON_NOMBRE = 3        # en el medio y de cerca, el nombre de la red en sus líneas, si no van más de estas juntas
ZONA_LEJOS = 0.55           # de lejos, la parte de arriba de cada recuadro con las pasarelas y los hipervisores
PROPORCION = 1.7            # ancho / alto al que tiende cada estantería
LETRAS_NOMBRE, LETRAS_MODELO = 24, 24
EN_EL_RESUMEN = 5           # categorías en el resumen de una ubicación; las demás, «y N más»
COLORES = 10                # los colores de las redes (el navegador tiene la paleta, clara y oscura)
SIN_UBICACION = 'u-sin'
# las redes (con «Ver redes»): una píldora «Red 10.10.10.0/24» (y debajo, de cerca, su descripción), en una franja
# encima del mapa. Su letra: de cerca, LETRA_RED; de lejos, la que se lee en la pantalla (LETRA_PANTALLA px, la de
# LETRA_LEJOS en mapa.js), sin pasar de la que cabe en su hueco (tope). Su ancho y su alto, en veces su letra
LETRA_RED = 15
LETRA_PANTALLA = 13
LETRA_MINIMA = 11           # px: de lejos, con todo el mapa en la pantalla, las redes se leen al menos con esta
PANTALLA = (1000, 650)      # px: el mapa entero en una pantalla normal; de lejos, en ella se leen todas las redes
ALTO_FILA_PX = 4.2 * LETRA_PANTALLA     # px: cada fila de redes, de lejos (una línea en su píldora y aire)
FILAS_REDES = 6
BANDA = 260                 # entre la franja de las redes y el mapa: caben los nombres de las sedes, de lejos
LETRAS_DETALLE = 28         # la descripción de una red, de cerca, en su píldora


# ------------------------------------------------------------------------------------------------ textos
SIN_PLURAL = {'router': 'routers', 'firewall': 'firewalls', 'switch': 'switches', 'hub': 'hubs', 'rack': 'racks',
              'proxy': 'proxies', 'vdi': 'VDI'}


def plural(nombre, n):
    """«7 NAS», «2 hipervisores», «3 switches», «1 punto de acceso wifi» → «2 puntos de acceso wifi»: el nombre de
    una categoría, en minúscula salvo las siglas (NAS, SAI), con su número. Las palabras en inglés que se usan tal cual
    (router, firewall), con su plural de siempre."""
    nombre = str(nombre or 'Sin categoría').strip()
    if nombre.lower().startswith('sin '):
        return f'{n} {nombre.lower()}'
    primera, _, resto = nombre.partition(' ')
    siglas = primera.isupper() and len(primera) > 1
    if not siglas:
        primera = primera[:1].lower() + primera[1:]
    if n != 1 and not siglas:
        clave = primera.lower()
        if clave in SIN_PLURAL:
            primera = SIN_PLURAL[clave]
        elif clave[-1:] in 'aeiouáéó':
            primera += 's'
        elif clave.endswith(('ón', 'án', 'ín')):
            primera = primera[:-2] + {'ó': 'o', 'á': 'a', 'í': 'i'}[primera[-2]] + 'nes'
        elif clave.endswith('z'):
            primera = primera[:-1] + 'ces'
        elif clave[-1:] not in 'sx':
            primera += 'es'
    return f'{n} {primera}{" " + resto if resto else ""}'


def resumen(cuentas, virtuales):
    """«2 hipervisores · 7 NAS · 3 switches · 12 MV»: las categorías con más máquinas primero, como mucho
    EN_EL_RESUMEN, y las virtuales al final."""
    orden = sorted(cuentas.items(), key=lambda c: (-c[1], str(c[0]).lower()))
    partes = [plural(nombre, n) for nombre, n in orden[:EN_EL_RESUMEN]]
    otras = sum(n for _, n in orden[EN_EL_RESUMEN:])
    if otras:
        partes.append(f'{otras} más')
    if virtuales:
        partes.append(f'{virtuales} MV')
    return ' · '.join(partes) or 'Nada dentro'


def _ip(direccion):
    return str(getattr(direccion, 'ip', direccion)) if direccion else ''


def orden_red(s):
    """Las redes en orden: por VRF (la global primero) y por dirección."""
    red = s.red
    return (s.vrf.nombre.lower() if s.vrf_id else '', red is None, red.version if red else 0,
            int(red.network_address) if red else 0, red.prefixlen if red else 0, s.pk)


def pildora(lineas):
    """(ancho, alto) de la píldora de una red con esas líneas de texto, en veces su letra (el texto, con su relleno;
    cada letra, como mucho 0,6 de su altura)."""
    return round(0.6 * max(len(t) for t in lineas) + 2.4, 2), round(1.3 * len(lineas) + 0.9, 2)


# ------------------------------------------------------------------------------------------------ filtros
class MapaFiltro(forms.Form):
    """Los filtros de la página (GET), que se suman. Uno que no vale (un id que no existe) se dice y el mapa sale sin
    él.
    - sede: sus ubicaciones (y, con «Sin ubicación», las sueltas de esa sede calculada);
    - ubicacion: ella y lo que tiene dentro (entre las del mapa);
    - segmento: las máquinas con alguna IP en él (en su VRF, también en sus subsegmentos), con el anfitrión de las
      virtuales que lo están;
    - sin_ubicacion: también las máquinas sin ubicación, en su recuadro."""
    sede = forms.ModelChoiceField(None, required=False, label='Sede', empty_label='Todas', error_messages={
        'invalid_choice': 'La sede pedida no existe o está retirada.'})
    ubicacion = forms.ModelChoiceField(None, required=False, label='Ubicación', empty_label='Todas', error_messages={
        'invalid_choice': 'La ubicación pedida no existe, está retirada o no sale en el mapa.'})
    segmento = forms.ModelChoiceField(None, required=False, label='Segmento', empty_label='Todos', error_messages={
        'invalid_choice': 'El segmento pedido no existe.'})
    sin_ubicacion = forms.BooleanField(required=False, label='Con las máquinas sin ubicación')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from red.models import Segmento
        from ubicaciones.models import Sede, Ubicacion
        campos = self.fields
        campos['sede'].queryset = Sede.objects.filter(~Sede.RETIRADOS)
        campos['ubicacion'].queryset = (Ubicacion.objects.filter(~Ubicacion.RETIRADOS, en_mapa=True)
                                        .select_related('sede'))
        if not self.is_bound or self.data.get('ubicacion'):
            # ni las de dentro de una oculta (una consulta más, solo para el desplegable o una ubicación pedida)
            dentro = ocultas(Ubicacion.objects.values_list('pk', 'padre_id', 'en_mapa'))
            campos['ubicacion'].queryset = campos['ubicacion'].queryset.exclude(pk__in=list(dentro))
        campos['ubicacion'].label_from_instance = lambda u: u.texto_completo()
        campos['segmento'].queryset = (Segmento.objects.select_related('vrf', 'sede')
                                       .order_by(F('vrf__nombre').asc(nulls_first=True), 'red'))
        campos['segmento'].label_from_instance = texto_segmento

    def desplegables(self):
        return [self['sede'], self['ubicacion'], self['segmento']]

    def valores(self):
        """({campo: valor} de los filtros que valen, [lo que se dice de los que no])."""
        if not self.is_bound:
            return {}, []
        self.is_valid()
        errores = [f'{e} El mapa sale sin ese filtro.' for lista in self.errors.values() for e in lista]
        return dict(self.cleaned_data), errores


# ------------------------------------------------------------------------------------------------ lectura
@dataclass
class Lectura:
    """Lo leído: {sede: (nombre, retirada)}, {ubicación: Ubicacion} (todas), las máquinas que salen {pk: Maquina},
    sus IPs [(máquina, dirección, vrf)], los segmentos {pk: Segmento}, los enlaces con alguna punta en una que sale
    (sin los que van a una retirada), las categorías de red y cuántas máquinas sin ubicación no salen."""
    sedes: dict
    ubicaciones: dict
    maquinas: dict
    ips: list
    segmentos: dict
    enlaces: list
    de_red: set
    sin_ubicacion: int = 0
    en_el_mapa: set = field(default_factory=set)        # las ubicaciones que salen
    ocultas: dict = field(default_factory=dict)         # las que no salen por su marca o la de una de arriba (ocultas)


def ocultas(filas):
    """{ubicación: la que la oculta}: las sin marcar «En el mapa» (ellas mismas) y todo lo que tienen dentro, a
    cualquier profundidad (la de más abajo sin marcar de las que la contienen), aunque esté marcado. `filas`:
    (pk, padre, en_mapa, ...) de todas las que hagan falta (las ya leídas: sin consultas)."""
    filas = {f[0]: (f[1], f[2]) for f in filas}
    por = {}            # pk -> la que la oculta, o None
    for inicio in filas:
        camino, pk, oculta = [], inicio, None
        while pk in filas and pk not in por and pk not in camino:
            if not filas[pk][1]:
                oculta = por[pk] = pk
                break
            camino.append(pk)
            pk = filas[pk][0]
        else:
            oculta = por.get(pk)
        for c in camino:
            por[c] = oculta
    return {pk: oculta for pk, oculta in por.items() if oculta is not None}


def ubicaciones_del_mapa(ubicaciones, sedes, filtro, escondidas):
    """Las ubicaciones que salen: ni ocultas (`escondidas`: sin marcar «En el mapa» o dentro de una sin marcar) ni
    retiradas ni de una sede retirada, y con los filtros de sede y ubicación (ella y lo que tiene dentro)."""
    salen = {pk for pk, u in ubicaciones.items()
             if pk not in escondidas and u.estado != 'retirada' and not sedes.get(u.sede_id, ('', False))[1]}
    if filtro.get('sede') is not None:
        salen = {pk for pk in salen if ubicaciones[pk].sede_id == filtro['sede'].pk}
    if filtro.get('ubicacion') is not None:
        dentro = dentro_de(filtro['ubicacion'].pk, ubicaciones)
        salen &= dentro
    return salen


def dentro_de(pk, ubicaciones):
    """Ella y las que tiene dentro, a cualquier profundidad (con las ya leídas)."""
    hijas = defaultdict(list)
    for u in ubicaciones.values():
        hijas[u.padre_id].append(u.pk)
    salida, pendientes = {pk}, [pk]
    while pendientes:
        for h in hijas[pendientes.pop()]:
            if h not in salida:
                salida.add(h)
                pendientes.append(h)
    return salida


def lee(filtro=None):
    """Lo que sale en el mapa, en un número fijo de consultas (ninguna por fila): las sedes, las ubicaciones, las
    máquinas, sus IPs, los segmentos, los enlaces, las categorías de red y cuántas sin ubicación quedan fuera."""
    from maquinas.models import Maquina
    from red.models import DireccionIP, Segmento
    from ubicaciones.models import Sede, Ubicacion

    from .diagrama import maquinas as con_sede
    from .equipos import categorias_de_red
    from .models import Enlace
    filtro = filtro or {}
    sedes = {pk: (nombre, estado == 'retirada') for pk, nombre, estado in
             Sede.objects.values_list('pk', 'nombre', 'estado')}
    ubicaciones = {u.pk: u for u in Ubicacion.objects.select_related('tipo').order_by('ruta', 'pk')}
    escondidas = ocultas((u.pk, u.padre_id, u.en_mapa) for u in ubicaciones.values())
    salen = ubicaciones_del_mapa(ubicaciones, sedes, filtro, escondidas)
    sin = Q(ubicacion__isnull=True) & (Q(host__isnull=True) | Q(host__ubicacion__isnull=True))
    vivo = ('activa', 'apagada', 'averiada')
    donde = Q(ubicacion__in=salen) | Q(host__ubicacion__in=salen, host__estado__in=vivo)
    if filtro.get('sin_ubicacion'):
        sueltas = sin
        if filtro.get('sede') is not None:
            sueltas &= Q(sede_calculada=filtro['sede'].pk)
        if filtro.get('ubicacion') is not None:
            sueltas = Q(pk__in=[])         # con una ubicación pedida, las sueltas no son de ella
        donde |= sueltas
    # las virtuales cuyo anfitrión está en una ubicación oculta, tampoco (aunque la suya salga): van con él
    consulta = (con_sede().exclude(Maquina.RETIRADOS).filter(donde)
                .exclude(host__ubicacion__in=list(escondidas), host__estado__in=vivo))
    maquinas = {m.pk: m for m in consulta.select_related('categoria', 'modelo__fabricante', 'ip_principal',
                                                         'sistema_operativo', 'cluster').order_by('nombre', 'pk')}
    sin_ubicacion = 0 if filtro.get('sin_ubicacion') else con_sede().exclude(Maquina.RETIRADOS).filter(sin).count()
    ips = list(DireccionIP.objects.filter(maquina__in=consulta.values('pk')).order_by('direccion')
               .values_list('maquina_id', 'direccion', 'vrf_id'))
    segmentos = {s.pk: s for s in Segmento.objects.select_related('vrf')}
    # los de dos que salen (nivel 2) y los que van de una que sale a otra que no (en el panel); a una retirada, no
    enlaces = list(Enlace.objects.filter(Q(equipo_a__in=consulta.values('pk')) | Q(equipo_b__in=consulta.values('pk')))
                   .exclude(equipo_a__estado='retirada').exclude(equipo_b__estado='retirada')
                   .select_related('puerto_a', 'puerto_b', 'equipo_a', 'equipo_b').order_by('pk'))
    segmento = filtro.get('segmento')
    if segmento is not None and segmento.red is not None:
        # las que tienen alguna IP en él (en su VRF, también en sus subsegmentos), y el anfitrión de sus virtuales
        dentro = {m for m, direccion, vrf in ips
                  if vrf == segmento.vrf_id and getattr(direccion, 'ip', None) in segmento.red}
        dentro |= {maquinas[m].host_id for m in dentro if maquinas[m].host_id in maquinas}
        maquinas = {pk: m for pk, m in maquinas.items() if pk in dentro}
        ips = [i for i in ips if i[0] in maquinas]
        enlaces = [e for e in enlaces if e.equipo_a_id in maquinas or e.equipo_b_id in maquinas]
    return Lectura(sedes=sedes, ubicaciones=ubicaciones, maquinas=maquinas, ips=ips, segmentos=segmentos,
                   enlaces=enlaces, de_red=set(categorias_de_red()), sin_ubicacion=sin_ubicacion, en_el_mapa=salen,
                   ocultas=escondidas)


class Segmentos:
    """El segmento de cada IP: el más pequeño de su VRF que la contiene (sin consultas: con los ya leídos). Por
    longitud de máscara, de la más larga a la más corta: una búsqueda en un diccionario por cada longitud que hay."""

    def __init__(self, segmentos):
        self.por_red = {}
        self.longitudes = defaultdict(set)
        for s in segmentos.values():
            if s.red is None:
                continue
            self.por_red[(s.vrf_id, s.red.version, s.red.prefixlen, int(s.red.network_address))] = s
            self.longitudes[s.red.version].add(s.red.prefixlen)
        self.longitudes = {v: sorted(ls, reverse=True) for v, ls in self.longitudes.items()}

    def de(self, direccion, vrf):
        ip = getattr(direccion, 'ip', direccion)
        if ip is None:
            return None
        for largo in self.longitudes.get(ip.version, ()):
            red = ipaddress.ip_network((ip, largo), strict=False)
            s = self.por_red.get((vrf, ip.version, largo, int(red.network_address)))
            if s is not None:
                return s
        return None


# ------------------------------------------------------------------------------------------------ colocación
def _estanterias(bloques, sep, proporcion=PROPORCION):
    """[(x, y)] de cada bloque (su esquina de arriba a la izquierda) en filas, y (ancho, alto) del conjunto. El ancho
    de las filas, el que deja el conjunto con esa proporción (o el del bloque más ancho)."""
    if not bloques:
        return [], 0, 0
    area = sum((b.w + sep) * (b.h + sep) for b in bloques)
    limite = max(max(b.w for b in bloques), math.sqrt(area * proporcion))
    x = y = fila = ancho = 0
    salida = []
    for b in bloques:
        if x > 0 and x + b.w > limite:
            y += fila + sep
            x = fila = 0
        salida.append((x, y))
        x += b.w + sep
        fila = max(fila, b.h)
        ancho = max(ancho, x - sep)
    return salida, ancho, y + fila


class Salida:
    """Los elementos de Cytoscape, en orden (los recuadros antes que lo de dentro)."""

    def __init__(self):
        self.elementos = []
        self.posiciones = {}

    def nodo(self, ident, niveles, tipo, x=None, y=None, padre=None, clases='', **datos):
        datos = {'id': ident, 'niveles': niveles, 'tipo': tipo, **datos}
        if padre:
            datos['parent'] = padre
        elemento = {'group': 'nodes', 'data': datos, 'classes': f'{tipo} {clases}'.strip()}
        if x is not None:
            elemento['position'] = {'x': round(x, 1), 'y': round(y, 1)}
            self.posiciones[ident] = (x, y)
        self.elementos.append(elemento)
        return elemento

    def arista(self, ident, a, b, niveles, tipo, clases='', **datos):
        self.elementos.append({'group': 'edges', 'data': {'id': ident, 'source': a, 'target': b, 'niveles': niveles,
                                                          'tipo': tipo, **datos},
                               'classes': f'{tipo} {clases}'.strip()})

    def esquinas(self, ident, padre, x0, y0, x1, y1, niveles):
        """Dos nodos invisibles en las esquinas de un recuadro: así su tamaño no cambia aunque se oculte lo de
        dentro (Cytoscape calcula el de un recuadro con lo que se ve dentro)."""
        self.nodo(f'{ident}-a', niveles, 'ancla', x0, y0, padre)
        self.nodo(f'{ident}-b', niveles, 'ancla', x1, y1, padre)


class _Celda:
    """Una máquina sola en su celda."""

    def __init__(self, mapa, m, niveles):
        self.mapa, self.m, self.niveles = mapa, m, niveles
        self.w, self.h = CELDA

    def coloca(self, x, y, padre, salida):
        self.mapa.nodo_maquina(salida, self.m, x + self.w / 2, y + NODO / 2 + 6, padre, self.niveles)


class _Grupo:
    """Varias máquinas de la misma categoría sin enlaces: de cerca, cada una en su celda dentro de un recuadro; en
    el nivel medio, un solo nodo («NAS ×7») en su centro."""

    def __init__(self, mapa, ubicacion, categoria, maquinas):
        self.mapa, self.ubicacion, self.categoria, self.maquinas = mapa, ubicacion, categoria, maquinas
        n = len(maquinas)
        self.columnas = max(1, math.ceil(math.sqrt(n * 1.2)))
        filas = math.ceil(n / self.columnas)
        self.w = self.columnas * CELDA[0] + 2 * RELLENO
        self.h = filas * CELDA[1] + 2 * RELLENO

    def coloca(self, x, y, padre, salida):
        cat = self.categoria
        ident = f'g{self.ubicacion}-{cat.pk if cat is not None else 0}'
        nombre = cat.nombre if cat is not None else 'Sin categoría'
        n = len(self.maquinas)
        caja = f'k{ident[1:]}'
        salida.nodo(caja, MEDIO + CERCA, 'caja', padre=padre, nombre=f'{nombre} ({n})')
        salida.esquinas(caja, caja, x, y, x + self.w, y + self.h, MEDIO + CERCA)
        for i, m in enumerate(self.maquinas):
            fila, columna = divmod(i, self.columnas)
            self.mapa.nodo_maquina(salida, m, x + RELLENO + columna * CELDA[0] + CELDA[0] / 2,
                                   y + RELLENO + fila * CELDA[1] + NODO / 2 + 6, caja, CERCA,
                                   representante=ident)
        primera = self.maquinas[0]
        modelos = {self.mapa.texto_modelo(m) for m in self.maquinas}
        salida.nodo(ident, MEDIO, 'grupo', x + self.w / 2, y + self.h / 2 - CELDA[1] / 4, caja,
                    etiqueta='\n'.join(x for x in (f'{nombre} ×{n}', modelos.pop() if len(modelos) == 1 else '') if x),
                    icono=self.mapa.icono(primera), color=self.mapa.color(primera), nombre=f'{nombre} ×{n}',
                    figura=self.mapa.figura(*self.maquinas),
                    miembros=[{'nombre': m.nombre, 'ip': self.mapa.ip(m), 'url': self.mapa.url(m)}
                              for m in self.maquinas])


class _Hipervisor:
    """Un anfitrión con sus virtuales: su nodo arriba y, debajo, el recuadro de sus virtuales (solo de cerca). En el
    nivel medio, su nodo con «+N MV» justo debajo (sin el recuadro vacío)."""

    def __init__(self, mapa, host, virtuales):
        self.mapa, self.host, self.virtuales = mapa, host, virtuales
        self.columnas = min(COLUMNAS_MV, max(1, math.ceil(math.sqrt(len(virtuales)))))
        filas = math.ceil(len(virtuales) / self.columnas)
        self.ancho_mv = self.columnas * CELDA_MV[0] + 2 * RELLENO
        self.w = max(CELDA[0], self.ancho_mv)
        self.h = CELDA[1] + HUECO_MV + filas * CELDA_MV[1] + 2 * RELLENO

    def coloca(self, x, y, padre, salida):
        h = self.host
        cx = x + self.w / 2
        self.mapa.nodo_maquina(salida, h, cx, y + NODO / 2 + 6, padre, MEDIO + CERCA)
        caja = f'v{h.pk}'
        x0, y0 = x + (self.w - self.ancho_mv) / 2, y + CELDA[1] + HUECO_MV
        salida.nodo(caja, CERCA, 'caja', padre=padre, nombre=f'{len(self.virtuales)} MV de {h.nombre}')
        salida.esquinas(caja, caja, x0, y0, x0 + self.ancho_mv, y + self.h, CERCA)
        salida.nodo(f'b{h.pk}', MEDIO, 'insignia', cx, y + CELDA[1] + 18, padre,
                    etiqueta=f'+{len(self.virtuales)} MV', de=f'm{h.pk}')
        for i, vm in enumerate(self.virtuales):
            fila, columna = divmod(i, self.columnas)
            self.mapa.nodo_maquina(salida, vm, x0 + RELLENO + columna * CELDA_MV[0] + CELDA_MV[0] / 2,
                                   y0 + RELLENO + fila * CELDA_MV[1] + NODO_MV / 2 + 6, caja, CERCA,
                                   representante=f'm{h.pk}', virtual=True)


class _Recuadro:
    """Una ubicación (o «Sin ubicación»): lo suyo en estanterías, y dentro las ubicaciones de dentro que salen."""

    def __init__(self, mapa, ident, nombre, maquinas, hijas, arriba):
        self.mapa, self.ident, self.nombre, self.arriba = mapa, ident, nombre, arriba
        self.bloques = mapa.bloques(ident, maquinas) + hijas
        self.posiciones, ancho, alto = _estanterias(self.bloques, SEP)
        self.w = max(ancho, CELDA[0]) + 2 * RELLENO
        self.h = max(alto, CELDA[1] / 2) + 2 * RELLENO

    def coloca(self, x, y, padre, salida):
        mapa = self.mapa
        niveles = LEJOS + MEDIO + CERCA if self.arriba else MEDIO + CERCA
        datos = mapa.datos_ubicacion(self.ident)
        salida.nodo(self.ident, niveles, 'ubicacion', padre=padre, clases='arriba' if self.arriba else '',
                    nombre=self.nombre, **datos)
        salida.esquinas(self.ident, self.ident, x, y, x + self.w, y + self.h, niveles)
        if self.arriba:
            # lo que se ve de lejos: arriba, sus pasarelas y sus hipervisores; debajo (o en medio, si no tiene), el
            # resumen de todo lo que tiene, con letra a la medida de su hueco
            lejanos = mapa.lejanos.get(self.ident, [])
            alto = self.h * (1 - ZONA_LEJOS) if lejanos else self.h
            if lejanos:
                mapa.coloca_lejanos(salida, lejanos, x, y, self.w, self.h * ZONA_LEJOS, self.ident)
            etiqueta = f'{self.nombre}\n{datos["resumen"]}'
            letra = min(90, max(18, self.w / 15))
            ancho = self.w * 0.86
            lineas = 1 + math.ceil(len(datos['resumen']) * 0.55 * letra / ancho)
            tope = min(1.8 * letra, 0.85 * alto / (1.3 * lineas))
            salida.nodo(f'r{self.ident[1:]}', LEJOS, 'resumen', x + self.w / 2, y + self.h - alto / 2, self.ident,
                        etiqueta=etiqueta, letra=round(letra), tope=round(tope, 1), ancho=round(ancho),
                        de=self.ident)
        for (bx, by), b in zip(self.posiciones, self.bloques):
            b.coloca(x + RELLENO + bx, y + RELLENO + by, self.ident, salida)


class _Sede:
    def __init__(self, ident, nombre, recuadros):
        self.ident, self.nombre, self.recuadros = ident, nombre, recuadros
        self.posiciones, ancho, alto = _estanterias(recuadros, SEP_RECUADRO)
        self.w, self.h = ancho + 2 * RELLENO, alto + 2 * RELLENO + 20

    def coloca(self, x, y, salida, url):
        salida.nodo(self.ident, LEJOS + MEDIO + CERCA, 'sede', nombre=self.nombre, url=url,
                    letra=round(min(110, max(24, self.w / 22))), tope=400)
        salida.esquinas(self.ident, self.ident, x, y, x + self.w, y + self.h, LEJOS + MEDIO + CERCA)
        for (bx, by), r in zip(self.posiciones, self.recuadros):
            r.coloca(x + RELLENO + bx, y + RELLENO + 20 + by, self.ident, salida)


class Mapa:
    """Monta los elementos del mapa con lo leído (lee) y lo que puede ver el usuario."""

    def __init__(self, datos, usuario=None, filtro=None):
        puede = usuario.has_perm if usuario is not None else (lambda permiso: False)
        self.d, self.filtro = datos, filtro or {}
        # de qué puede salir la plataforma de cada máquina (y su sistema operativo): lo que puede ver el usuario
        self.fuentes = simbolos.fuentes_de(usuario)
        self.ver = {clave: puede(permiso) for clave, permiso in (
            ('maquina', 'maquinas.view_maquina'), ('ubicacion', 'ubicaciones.view_ubicacion'),
            ('sede', 'ubicaciones.view_sede'), ('segmento', 'red.view_segmento'), ('enlace', 'conexiones.view_enlace'))}
        self.indice = Segmentos(datos.segmentos)
        # el color de cada red, por su sitio entre todas (no cambia con los filtros, y diez seguidas no lo repiten)
        self.color_red = {s.pk: n % COLORES for n, s in enumerate(sorted(datos.segmentos.values(), key=orden_red))}
        self._ubicacion_datos = {}
        self.lejano_de = {}         # máquina -> su nodo de lejos (el suyo, o el de «12 hipervisores»)
        self.redes = []             # las del desplegable «Redes» (lista_redes)
        # si de lejos, con todo el mapa en una pantalla normal, las redes se leen (coloca_redes), y con qué letra (px)
        self.redes_caben, self.letra_redes = True, None
        self.dibujos = set()        # los de los símbolos de lo que sale (van una vez en los datos)

    # -------------------------------------------------------------- lo de cada máquina
    def url(self, m):
        return m.get_absolute_url() if self.ver['maquina'] else None

    @staticmethod
    def ip(m):
        return _ip(m.ip_principal.direccion) if m.ip_principal_id else ''

    @staticmethod
    def texto_modelo(m):
        if not m.modelo_id:
            return ''
        return corta(f'{m.modelo.fabricante.nombre} {m.modelo.nombre}', LETRAS_MODELO)

    @staticmethod
    def icono(m):
        """El de su categoría: el de su símbolo, y el que pinta el mapa si no lo trae dibujado (uno propio)."""
        return iconos.de_categoria(m.categoria if m.categoria_id else None, m.tipo)

    @functools.cached_property
    def por_maquina(self):
        """{máquina: su Simbolo} (simbolos.de_maquinas), con lo que puede ver el usuario. Se lee la primera vez que
        hace falta: el buscador (mapa_buscar.fuera_del_mapa) lee el mapa sin dibujarlo, y no lo necesita."""
        return simbolos.de_maquinas(self.d.maquinas.values(), self.fuentes)

    def simbolo(self, *maquinas):
        """El Simbolo de una máquina o el común de varias («NAS ×7»)."""
        lista = [self.por_maquina.get(m.pk) or simbolos.simbolo(m, (), self.fuentes) for m in maquinas]
        return lista[0] if len(lista) == 1 else simbolos.comun(lista)

    def figura(self, *maquinas):
        """Lo que pinta el mapa de una o de varias (Simbolo.figura), apuntando los dibujos que usa (van una vez en
        los datos: dibujos)."""
        s = self.simbolo(*maquinas)
        self.dibujos.update(s.dibujos())
        return s.figura

    def color(self, m):
        """El color del nodo, por el tipo de su categoría (las virtuales, el suyo)."""
        if m.tipo == 'virtual':
            return 'virtual'
        return (m.categoria.tipo if m.categoria_id else '') or 'otro'

    def nodo_maquina(self, salida, m, x, y, padre, niveles, representante=None, virtual=False):
        """El nodo de una máquina, con lo que enseña el panel al pulsarlo."""
        self.colocadas[m.pk] = representante or f'm{m.pk}'
        info = self.info[m.pk]
        modelo = self.texto_modelo(m)
        clases = [c for c, si in (('mv', virtual), ('de-red', m.categoria_id in self.d.de_red),
                                  (m.estado, m.estado != 'activa')) if si]
        salida.nodo(f'm{m.pk}', niveles, 'maquina', x, y, padre, ' '.join(clases),
                    etiqueta='\n'.join(t for t in (corta(m.nombre, LETRAS_NOMBRE), self.ip(m), modelo) if t),
                    nombre=m.nombre, icono=self.icono(m), color=self.color(m), figura=self.figura(m), info=info)

    def describe(self, m, ips):
        """Lo que dice el panel de una máquina (el navegador lo escribe como texto)."""
        ubicacion = self.d.ubicaciones.get(m.ubicacion_id) if m.ubicacion_id else None
        sede = self.d.sedes.get(m.sede_calculada, ('', False))[0] if m.sede_calculada else ''
        s = self.simbolo(m)
        return {
            'categoria': m.categoria.nombre if m.categoria_id else '', 'tipo': m.get_tipo_display(),
            'estado': m.get_estado_display(), 'ip': self.ip(m),
            'ips': [{'ip': ip, 'segmento': str(s.red) if s else '', 'red': s.pk if s else None} for ip, s in ips],
            'fabricante': m.modelo.fabricante.nombre if m.modelo_id else '',
            'modelo': m.modelo.nombre if m.modelo_id else '',
            'plataforma': s.texto_plataforma, 'sistema': s.sistema_texto,
            'ubicacion': self.texto_ubicacion.get(ubicacion.pk, '') if ubicacion else '', 'sede': sede,
            'url': self.url(m)}

    # -------------------------------------------------------------- bloques de una ubicación
    def bloques(self, ident, maquinas):
        """Lo de una ubicación, en este orden: los equipos de red, los hipervisores, los grupos de una misma
        categoría y las que van solas."""
        red, hipervisores, por_categoria = [], [], defaultdict(list)
        for m in maquinas:
            if self.virtuales.get(m.pk):
                hipervisores.append(_Hipervisor(self, m, self.virtuales[m.pk]))
            elif m.categoria_id in self.d.de_red:
                red.append(_Celda(self, m, MEDIO + CERCA))
            else:
                por_categoria[m.categoria_id].append(m)
        grupos, solas = [], []
        for categoria, lista in sorted(por_categoria.items(),
                                       key=lambda c: (c[1][0].categoria.nombre.lower() if c[0] else '~', c[0] or 0)):
            juntas = [m for m in lista if m.pk not in self.con_enlaces]
            if len(juntas) >= 2:
                grupos.append(_Grupo(self, ident[1:], lista[0].categoria if categoria else None, juntas))
            else:
                juntas = []
            solas += [_Celda(self, m, MEDIO + CERCA) for m in lista if m not in juntas]
        return red + hipervisores + grupos + solas

    def datos_ubicacion(self, ident):
        return self._ubicacion_datos[ident]

    def coloca_lejanos(self, salida, maquinas, x, y, ancho, alto, padre):
        """Lo que se ve de lejos en un recuadro de arriba (sus pasarelas y sus hipervisores, en ese orden), en una
        rejilla en su parte de arriba (x, y, ancho, alto): las pasarelas, cada una; los hipervisores, cada uno hasta
        HIPERVISORES_LEJOS y, con más, uno con cuántos. Cada nodo lleva el lado más grande que cabe en su celda
        (tope): el navegador lo dibuja de un tamaño fijo en la pantalla, sin pasar de ahí."""
        pasarelas = [m for m in maquinas if m.pk in self.pasarelas]
        hipervisores = [m for m in maquinas if m.pk not in self.pasarelas]
        nodos = [(m, None) for m in pasarelas]
        if len(hipervisores) > HIPERVISORES_LEJOS:
            nodos.append((hipervisores[0], hipervisores))
        else:
            nodos += [(m, None) for m in hipervisores]
        x0, y0 = x + RELLENO, y + RELLENO
        ancho, alto = max(1, ancho - 2 * RELLENO), max(1, alto - RELLENO)
        n = len(nodos)
        # las columnas que dejan las celdas más grandes (cada una, el nodo y debajo su nombre y su IP, que piden el
        # doble de ancho que de alto)
        columnas = max(range(1, n + 1), key=lambda c: min(ancho / c / 2, alto / math.ceil(n / c) / 1.6))
        filas = math.ceil(n / columnas)
        celda_w, celda_h = ancho / columnas, alto / filas
        lado = min(celda_w * 0.5, celda_h / 1.6 * 0.6)
        for i, (m, varios) in enumerate(nodos):
            fila, columna = divmod(i, columnas)
            en_fila = min(columnas, n - fila * columnas)
            cx = x0 + (ancho - en_fila * celda_w) / 2 + (columna + 0.5) * celda_w
            cy = y0 + fila * celda_h + lado / 2
            clases = ['de-red' if m.categoria_id in self.d.de_red else '',
                      'pasarela' if varios is None and m.pk in self.pasarelas else 'hipervisor']
            comun = {'icono': self.icono(m), 'color': self.color(m), 'tope': round(lado, 1),
                     'ancho': round(celda_w * 0.95), 'figura': self.figura(*(varios or [m]))}
            if varios is None:
                salida.nodo(f'f{m.pk}', LEJOS, 'lejano', cx, cy, padre, ' '.join(c for c in clases if c),
                            etiqueta='\n'.join(t for t in (corta(m.nombre, LETRAS_NOMBRE), self.ip(m)) if t),
                            nombre=m.nombre, de=f'm{m.pk}', **comun)
                self.lejano_de[m.pk] = f'f{m.pk}'
            else:
                nombre = plural(m.categoria.nombre if m.categoria_id else 'Hipervisor', len(varios))
                salida.nodo(f'f{padre}-hv', LEJOS, 'lejano', cx, cy, padre, ' '.join(c for c in clases if c),
                            etiqueta=nombre, nombre=nombre,
                            miembros=[{'nombre': h.nombre, 'ip': self.ip(h), 'url': self.url(h)} for h in varios],
                            **comun)
                self.lejano_de.update((h.pk, f'f{padre}-hv') for h in varios)

    # -------------------------------------------------------------- todo
    def monta(self):
        """Los elementos de Cytoscape del mapa y las cifras de arriba."""
        d = self.d
        salida = Salida()
        self.colocadas = {}
        self.texto_ubicacion = {pk: f'{d.sedes.get(u.sede_id, ("", False))[0]} · {u.ruta or u.nombre}'
                                for pk, u in d.ubicaciones.items()}
        # las IPs de cada máquina, con su segmento
        ips = defaultdict(list)
        for maquina, direccion, vrf in d.ips:
            ips[maquina].append((_ip(direccion), self.indice.de(direccion, vrf)))
        # dónde va cada máquina: las virtuales, con su anfitrión si sale; las demás, en su ubicación (la de más
        # arriba que sale) o en «Sin ubicación»
        self.virtuales = defaultdict(list)
        sitio = {}
        for m in d.maquinas.values():
            if m.tipo == 'virtual' and m.host_id in d.maquinas:
                self.virtuales[m.host_id].append(m)
            else:
                sitio[m.pk] = self.sitio(m)
        # los enlaces: los de dos del mapa se dibujan; los de una del mapa con otra que no, en su panel
        self.enlaces = [e for e in d.enlaces if e.equipo_a_id in d.maquinas and e.equipo_b_id in d.maquinas]
        self.con_enlaces = {pk for e in self.enlaces for pk in (e.equipo_a_id, e.equipo_b_id)}
        self.pasarelas = self.busca_pasarelas(ips)
        self.info = {}
        for m in d.maquinas.values():
            self.info[m.pk] = self.describe(m, ips[m.pk])
            if m.pk in self.pasarelas:
                self.info[m.pk]['une'] = sorted({str(s.red) for _, s in ips[m.pk] if s is not None})
        for e in d.enlaces:
            for suya, puerto, otra, su_puerto in ((e.equipo_a, e.puerto_a, e.equipo_b, e.puerto_b),
                                                  (e.equipo_b, e.puerto_b, e.equipo_a, e.puerto_a)):
                if suya.pk in d.maquinas and otra.pk not in d.maquinas:
                    self.info[suya.pk].setdefault('fuera', []).append({
                        'nombre': otra.nombre, 'url': self.url(otra),
                        'puertos': ' → '.join(p.puerto if p else '?' for p in (puerto, su_puerto))
                        if puerto or su_puerto else ''})
        for host, lista in self.virtuales.items():
            self.info[host]['mv'] = [{'nombre': vm.nombre, 'url': self.url(vm)} for vm in lista]
        for m in d.maquinas.values():
            if m.host_id in d.maquinas and m.tipo == 'virtual':
                self.info[m.pk]['host'] = d.maquinas[m.host_id].nombre
        # las ubicaciones que salen, una dentro de otra (la de más arriba que sale)
        por_ubicacion = defaultdict(list)
        for pk, donde in sitio.items():
            if donde is not None:
                por_ubicacion[donde].append(d.maquinas[pk])
        hijas = defaultdict(list)
        for pk in sorted(d.en_el_mapa, key=lambda pk: (d.ubicaciones[pk].ruta.lower(), pk)):
            hijas[self.de_arriba(pk)].append(pk)
        if self.filtro.get('segmento') is not None:
            # con un segmento, solo las ubicaciones con algo de él (en ellas o en las de dentro)
            def con_algo(pk):
                hijas[pk] = [h for h in hijas.get(pk, []) if con_algo(h)]
                return bool(por_ubicacion.get(pk) or hijas[pk])
            hijas[None] = [pk for pk in hijas.get(None, []) if con_algo(pk)]
        # el resumen de cada una: lo de dentro, también lo de las de dentro
        cuentas, virtuales = self.cuentas(por_ubicacion, hijas)
        self.lejanos = self.lo_de_lejos(sitio, hijas)
        for pk in list(d.en_el_mapa) + ([SIN_UBICACION] if por_ubicacion.get(SIN_UBICACION) else []):
            u = d.ubicaciones.get(pk)
            ident = f'u{pk}' if pk != SIN_UBICACION else SIN_UBICACION
            self._ubicacion_datos[ident] = {
                'resumen': resumen(cuentas[pk], virtuales[pk]),
                'info': {'ruta': u.ruta if u else '', 'sede': d.sedes.get(u.sede_id, ('', False))[0] if u else '',
                         'tipo': u.tipo.nombre if u and u.tipo_id else '',
                         'url': u.get_absolute_url() if u and self.ver['ubicacion'] else None,
                         'resumen': resumen(cuentas[pk], virtuales[pk])},
                'icono': u.icono()[0] if u else 'ti-map-pin-off'}

        def recuadro(pk, arriba):
            dentro = [recuadro(h, False) for h in hijas.get(pk, [])]
            u = d.ubicaciones[pk]
            return _Recuadro(self, f'u{pk}', u.nombre, por_ubicacion.get(pk, []), dentro, arriba)
        # las sedes, con sus ubicaciones de arriba; el recuadro «Sin ubicación», aparte
        por_sede = defaultdict(list)
        for pk in hijas.get(None, []):
            por_sede[d.ubicaciones[pk].sede_id].append(recuadro(pk, True))
        columnas = []
        for sede in sorted(por_sede, key=lambda s: (d.sedes.get(s, ('', False))[0].lower(), s)):
            columnas.append(_Sede(f's{sede}', d.sedes.get(sede, ('', False))[0], por_sede[sede]))
        if por_ubicacion.get(SIN_UBICACION):
            sin = _Recuadro(self, SIN_UBICACION, 'Sin ubicación', por_ubicacion[SIN_UBICACION], [], True)
            columnas.append(_Sede('s-sin', 'Sin ubicación', [sin]))
        # las sedes, una al lado de otra; las redes, en una franja encima, cada una sobre sus máquinas
        posiciones, ancho, alto = _estanterias(columnas, SEP_RECUADRO * 2, proporcion=16 / 9)
        for (x, y), c in zip(posiciones, columnas):
            url = None
            if c.ident != 's-sin' and self.ver['sede']:
                url = reverse('ubicaciones:sede', args=[int(c.ident[1:])])
            c.coloca(x, y, salida, url)
        miembros = self.miembros(ips)
        self.coloca_redes(salida, miembros, ancho, alto)
        padres = {e['data']['id']: e['data'].get('parent') for e in salida.elementos if e['group'] == 'nodes'}
        self.aristas(salida, miembros, padres)
        self.redes = self.lista_redes(salida, miembros, padres)
        return salida, ancho, alto

    def busca_pasarelas(self, ips):
        """Las máquinas del mapa que unen segmentos: con la puerta de enlace de alguno (en su VRF) o, si son equipos
        de red, con IPs en dos o más."""
        d = self.d
        puertas = {(s.vrf_id, _ip(s.puerta_enlace)) for s in d.segmentos.values() if s.puerta_enlace}
        suyas = {(maquina, vrf, _ip(direccion)) for maquina, direccion, vrf in d.ips}
        salida = {maquina for maquina, vrf, ip in suyas if (vrf, ip) in puertas}
        for m in d.maquinas.values():
            if m.categoria_id in d.de_red and len({s.pk for _, s in ips[m.pk] if s is not None}) >= 2:
                salida.add(m.pk)
        return salida & set(d.maquinas)

    def lo_de_lejos(self, sitio, hijas):
        """{recuadro de arriba (su ident): [máquinas]}: lo que se ve de lejos en cada uno (también lo de las de
        dentro): sus pasarelas y sus hipervisores, por nombre. Las virtuales, en el de su anfitrión."""
        d = self.d
        arriba = {SIN_UBICACION: SIN_UBICACION}

        def baja(pk, de):
            arriba[pk] = de
            for h in hijas.get(pk, []):
                baja(h, de)
        for pk in hijas.get(None, []):
            baja(pk, pk)
        salida = defaultdict(list)
        for m in d.maquinas.values():
            if m.pk not in self.pasarelas and not self.virtuales.get(m.pk):
                continue
            donde = sitio.get(m.pk)
            if donde is None and m.pk not in sitio:         # una virtual: donde está su anfitrión
                donde = sitio.get(m.host_id)
            if donde in arriba:
                de = arriba[donde]
                salida[f'u{de}' if de != SIN_UBICACION else SIN_UBICACION].append(m)
        for lista in salida.values():
            lista.sort(key=lambda m: (m.nombre.lower(), m.pk))
        return salida

    def sitio(self, m):
        """La ubicación que sale en la que va una máquina (la suya o la de más arriba que sale), SIN_UBICACION si no
        tiene, o None si su ubicación no sale."""
        d = self.d
        pk = m.ubicacion_id
        if pk is None and m.host_id:
            host = d.maquinas.get(m.host_id)
            pk = host.ubicacion_id if host is not None else None
        if pk is None:
            return SIN_UBICACION if self.filtro.get('sin_ubicacion') else None
        return pk if pk in d.en_el_mapa else None

    def de_arriba(self, pk):
        """La ubicación de más arriba que sale en la que está otra (None: va directamente en su sede). Las de arriba
        de una que sale salen también, salvo las que deja fuera un filtro o están retiradas: se saltan."""
        d, vistas = self.d, {pk}
        padre = d.ubicaciones[pk].padre_id
        while padre is not None and padre not in vistas:
            if padre in d.en_el_mapa:
                return padre
            vistas.add(padre)
            padre = d.ubicaciones[padre].padre_id if padre in d.ubicaciones else None
        return None

    def cuentas(self, por_ubicacion, hijas):
        """({ubicación: Counter(categoría)}, {ubicación: virtuales}) de lo que tiene, también dentro de las suyas."""
        cuentas, virtuales = defaultdict(Counter), defaultdict(int)

        def suma(pk):
            for m in por_ubicacion.get(pk, []):
                cuentas[pk][m.categoria.nombre if m.categoria_id else 'Sin categoría'] += 1
                virtuales[pk] += len(self.virtuales.get(m.pk, []))
            for h in hijas.get(pk, []):
                suma(h)
                cuentas[pk].update(cuentas[h])
                virtuales[pk] += virtuales[h]
        for pk in hijas.get(None, []):
            suma(pk)
        suma(SIN_UBICACION)
        return cuentas, virtuales

    def miembros(self, ips):
        """{segmento: [máquinas]} de las IPs de las máquinas del mapa."""
        salida = defaultdict(list)
        for pk, lista in ips.items():
            if pk not in self.d.maquinas:
                continue
            for _, s in lista:
                if s is not None and pk not in salida[s.pk]:
                    salida[s.pk].append(pk)
        return salida

    def coloca_redes(self, salida, miembros, ancho, alto):
        """Las redes, en una franja encima del mapa (con «Ver redes»; si no, el navegador las oculta y el mapa no
        tiene huecos): cada una, una píldora «Red 10.10.10.0/24» encima de la media de sus máquinas (así su línea baja
        casi recta), en filas: las menos con las que de lejos, con todo el mapa en una pantalla normal (PANTALLA), se
        leen (con LETRA_MINIMA px). Si no se puede con FILAS_REDES, de lejos no caben (redes_caben): no salen de lejos
        (ni sus líneas de lejos), solo en el medio y de cerca, en las filas que dejan la letra más grande. Por orden de
        izquierda a derecha, una en cada fila (las líneas de las de arriba pasan entre las de abajo), y en cada fila
        separadas lo que pide la más ancha: así ninguna pisa a otra ni el nombre de una sede (debajo, BANDA)."""
        d = self.d
        redes = []
        for pk, lista in miembros.items():
            xs = [salida.posiciones[f'm{m}'][0] for m in lista if f'm{m}' in salida.posiciones]
            if xs:
                redes.append((sum(xs) / len(xs), d.segmentos[pk]))
        if not redes:
            return
        redes.sort(key=lambda r: (r[0], orden_red(r[1])))
        textos = {s.pk: self.textos_red(s) for _, s in redes}
        formas = {pk: (pildora(t[:1]), pildora(t)) for pk, t in textos.items()}
        # la más ancha y la más alta, en veces su letra: de lejos (una línea) y de cerca (todas)
        (ancho_l, alto_l), (ancho_n, alto_n) = [(max(f[i][0] for f in formas.values()),
                                                 max(f[i][1] for f in formas.values())) for i in (0, 1)]
        n = len(redes)
        opciones = []
        for filas in range(1, min(n, FILAS_REDES) + 1):
            # el zoom con todo en la pantalla (cada fila, de lejos, ALTO_FILA_PX) y la letra que les queda
            zoom = min(PANTALLA[0] / max(ancho, 1), (PANTALLA[1] - filas * ALTO_FILA_PX) / max(alto + BANDA, 1))
            letra = min(LETRA_PANTALLA, ancho * zoom / math.ceil(n / filas) / 1.2 / ancho_l)
            opciones.append((letra, filas, zoom))
        legibles = [o for o in opciones if o[0] >= LETRA_MINIMA]
        letra, filas, zoom = legibles[0] if legibles else max(opciones, key=lambda o: (o[0], -o[1]))
        self.redes_caben, self.letra_redes = bool(legibles), round(letra, 1)
        niveles = LEJOS + MEDIO + CERCA if self.redes_caben else MEDIO + CERCA
        por_fila = math.ceil(n / filas)
        # el hueco de cada una: el ancho del mapa repartido, y como poco el que pide su letra de cerca; la letra más
        # grande que cabe a lo ancho en él (de lejos y de cerca)
        hueco = max(ancho / por_fila, ancho_n * LETRA_RED * 1.2)
        tope = {'l': round(hueco / 1.2 / ancho_l, 1), 'n': round(hueco / 1.2 / ancho_n, 1)}
        franja = hueco * por_fila
        x0 = (ancho - franja) / 2
        alto_fila = max(tope['l'] * alto_l, tope['n'] * alto_n) + 2 * LETRA_PANTALLA / zoom
        for fila in range(filas):
            lista = redes[fila::filas]
            y = -BANDA - (filas - fila - 0.5) * alto_fila
            # cada una, encima de sus máquinas, sin pisar a la de al lado ni salirse de la franja
            xs = []
            for x, _ in lista:
                xs.append(max(x, x0 + hueco / 2, xs[-1] + hueco if xs else x))
            for i in range(len(xs) - 1, -1, -1):
                xs[i] = min(xs[i], x0 + franja - hueco / 2, xs[i + 1] - hueco if i + 1 < len(xs) else xs[i])
            for x, (_, s) in zip(xs, lista):
                self.nodo_red(salida, s, x, y, textos[s.pk], formas[s.pk], tope, niveles)

    @staticmethod
    def textos_red(s):
        """Las líneas de la píldora de una red: «Red 10.10.10.0/24» y, de cerca, su descripción, su VLAN y su VRF."""
        vrf = s.vrf.nombre if s.vrf_id else ''
        detalle = ' · '.join(t for t in (s.descripcion, f'VLAN {s.vlan}' if s.vlan else '',
                                         f'VRF {vrf}' if vrf else '') if t)
        return [f'Red {s.red}'] + ([corta(detalle, LETRAS_DETALLE)] if detalle else [])

    def nodo_red(self, salida, s, x, y, textos, formas, tope, niveles):
        """Una red: una píldora con «Red 10.10.10.0/24» y, en el medio y de cerca, su descripción debajo (dentro).
        Su tamaño, en veces su letra (forma: de lejos, una línea; si no, todas); el navegador le pone la letra (sin
        pasar de tope, el de lejos o el de cerca) y con ella su tamaño."""
        vrf = s.vrf.nombre if s.vrf_id else ''
        salida.nodo(f'red{s.pk}', niveles, 'segmento', x, y, color=self.color_red.get(s.pk, 0),
                    etiqueta='\n'.join(textos), nombre=textos[0], forma={'l': formas[0], 'n': formas[1]},
                    letra=LETRA_RED, tope=tope,
                    info={'red': str(s.red), 'pk': s.pk, 'vrf': vrf, 'vlan': s.vlan, 'descripcion': s.descripcion,
                          'puerta_enlace': _ip(s.puerta_enlace) if s.puerta_enlace else '',
                          'url': s.get_absolute_url() if self.ver['segmento'] else None})

    @staticmethod
    def recuadro_de_arriba(ident, padres):
        """La ubicación de arriba (la del resumen de lejos) en la que está un nodo."""
        p = padres.get(ident)
        while p is not None and padres.get(p) is not None and not padres[p].startswith('s'):
            p = padres[p]
        return p

    def aristas(self, salida, miembros, padres):
        """Las líneas: de nivel 3 (máquina ↔ red) para cada nivel, y de nivel 2 (los enlaces) de cerca. De lejos,
        de cada pasarela a sus redes y de cada recuadro de arriba a las redes de lo demás que tiene; en el medio, de
        cada equipo de red y cada pasarela a las suyas y de cada recuadro a las de lo demás; de cerca, de cada máquina
        a las suyas. Las de nivel 3 se ven solo con «Ver redes»; las de lejos, si las redes caben de lejos. En el medio
        y de cerca, cada una con el nombre de su red (red), su sitio entre las que salen de lo mismo (orden: por
        dónde está su red, de izquierda a derecha) y el más largo de sus nombres (largo): el navegador lo pone junto a
        lo que sale (de una máquina, en la línea; de un recuadro, dentro, arriba a la derecha) y así se sabe a qué red
        va aunque su píldora no esté en la pantalla. De lo que va a más de REDES_CON_NOMBRE, solo al pulsarlo
        (muchas)."""
        d = self.d
        x_red = {pk: salida.posiciones[f'red{pk}'][0] for pk in miembros if f'red{pk}' in salida.posiciones}
        nombre_red = {pk: f'Red {d.segmentos[pk].red}' for pk in x_red}

        def con_nombre(redes, al_reves=False):
            """{red: (orden, clase, largo)} de las líneas de un nodo a sus redes (de un recuadro, de derecha a
            izquierda: sus nombres van de la esquina de la derecha hacia la izquierda)."""
            clase = ' muchas' if len(redes) > REDES_CON_NOMBRE else ''
            largo = max(len(nombre_red[pk]) for pk in redes)
            orden = sorted(redes, key=lambda pk: (x_red[pk], pk), reverse=al_reves)
            return {pk: (i, clase, largo) for i, pk in enumerate(orden)}

        def su_recuadro(ident):
            """La ubicación (la de más abajo) en la que está un nodo."""
            p = padres.get(ident)
            while p is not None and not p.startswith('u'):
                p = padres.get(p)
            return p

        def solo(ident):
            """Un nodo de una máquina que en el medio lleva sus propias líneas: un equipo de red o una pasarela."""
            pk = int(ident[1:]) if ident.startswith('m') else None
            return pk is not None and (pk in self.pasarelas or d.maquinas[pk].categoria_id in d.de_red)
        lejos, medio, cerca, pasarelas = Counter(), Counter(), [], []
        for pk, lista in sorted(miembros.items()):
            for m in lista:
                ident = f'm{m}'
                if ident not in salida.posiciones or pk not in x_red:
                    continue
                cerca.append((m, pk))
                representante = self.colocadas.get(m, ident)
                if not solo(representante):
                    representante = su_recuadro(representante) or representante
                medio[(representante, pk)] += 1
                if m in self.pasarelas and f'f{m}' in salida.posiciones:
                    pasarelas.append((m, pk))
                    continue
                arriba = self.recuadro_de_arriba(ident, padres)
                if arriba is not None:
                    lejos[(arriba, pk)] += 1
        suyas = defaultdict(list)
        for m, pk in cerca:
            suyas[f'm{m}'].append(pk)
        for ident, pk in medio:
            suyas[ident, MEDIO].append(pk)
        sitio = {clave: con_nombre(redes, isinstance(clave, tuple) and clave[0].startswith('u'))
                 for clave, redes in suyas.items()}
        for m, pk in cerca:
            orden, clase, largo = sitio[f'm{m}'][pk]
            salida.arista(f'l3n-{m}-{pk}', f'm{m}', f'red{pk}', CERCA, 'l3', 'cerca' + clase,
                          color=self.color_red.get(pk, 0), red=nombre_red[pk], orden=orden, largo=largo)
        for (ident, pk), n in sorted(medio.items()):
            orden, clase, largo = sitio[ident, MEDIO][pk]
            clases = ('medio' if ident.startswith('m') else 'medio recuadro') + clase
            salida.arista(f'l3m-{ident}-{pk}', ident, f'red{pk}', MEDIO, 'l3', clases, color=self.color_red.get(pk, 0),
                          n=n, red=nombre_red[pk], orden=orden, largo=largo)
        if self.redes_caben:
            # de lejos, solo si las redes se ven de lejos
            for m, pk in pasarelas:
                salida.arista(f'l3l-f{m}-{pk}', f'f{m}', f'red{pk}', LEJOS, 'l3', 'lejos pasarela',
                              color=self.color_red.get(pk, 0))
            for (ident, pk), n in sorted(lejos.items()):
                salida.arista(f'l3l-{ident}-{pk}', ident, f'red{pk}', LEJOS, 'l3', 'lejos recuadro',
                              color=self.color_red.get(pk, 0), n=n)
        cables = Counter(pk for e in self.enlaces for pk in (e.equipo_a_id, e.equipo_b_id))
        for e in self.enlaces:
            a, b = f'm{e.equipo_a_id}', f'm{e.equipo_b_id}'
            if a not in salida.posiciones or b not in salida.posiciones:
                continue
            pa = e.puerto_a if e.puerto_a_id else None
            pb = e.puerto_b if e.puerto_b_id else None
            mbps, _ = velocidad_enlace(e)
            # en la punta de una con muchos cables, el puerto solo al pulsarla (si no, tapan su nombre)
            clases = [e.medio or ''] + [c for c, pk in (('muchos-a', e.equipo_a_id), ('muchos-b', e.equipo_b_id))
                                        if cables[pk] > CABLES_CON_PUERTOS]
            salida.arista(f'l2-{e.pk}', a, b, CERCA, 'l2', ' '.join(c for c in clases if c),
                          etiqueta=texto_velocidad(mbps),
                          pa=corta(abrevia_puerto(pa.puerto), 12) if pa else '',
                          pb=corta(abrevia_puerto(pb.puerto), 12) if pb else '',
                          info={'a': d.maquinas[e.equipo_a_id].nombre, 'b': d.maquinas[e.equipo_b_id].nombre,
                                'puerto_a': pa.puerto if pa else '', 'puerto_b': pb.puerto if pb else '',
                                'velocidad': texto_velocidad(mbps), 'medio': e.get_medio_display(),
                                'origen': e.get_origen_display(),
                                'url': e.get_absolute_url() if self.ver['enlace'] else None})

    def lista_redes(self, salida, miembros, padres):
        """Las redes del mapa para el desplegable «Redes», en orden (orden_red): cada una con su texto, su color,
        cuántas máquinas del mapa tienen una IP en ella (equipos) y lo que se resalta al elegirla (resalta), en cada
        nivel: de cerca, esas máquinas; en el medio, lo que las representa (la misma máquina, su grupo «NAS ×7» o, de
        una virtual, el «+N MV» de su anfitrión: el anfitrión no está en la red); de lejos, su símbolo (el de una
        pasarela o un hipervisor; de una virtual, el de su anfitrión) y el resumen del recuadro de arriba en el que
        está; y en todos, las ubicaciones en las que está. El navegador atenúa lo demás."""
        d = self.d
        salida_redes = []
        for s in sorted((d.segmentos[pk] for pk in miembros), key=orden_red):
            resalta, equipos = set(), 0
            for m in miembros[s.pk]:
                ident = f'm{m}'
                if ident not in salida.posiciones:
                    continue
                equipos += 1
                resalta.add(ident)
                representante = self.colocadas.get(m, ident)
                virtual = representante != ident and representante.startswith('m')
                if virtual:
                    representante = f'b{representante[1:]}'
                lejano = self.lejano_de.get(d.maquinas[m].host_id if virtual else m)
                arriba = self.recuadro_de_arriba(ident, padres)
                resumen = f'r{arriba[1:]}' if arriba else None
                resalta.update(i for i in (representante, lejano, resumen) if i in padres)
                # las ubicaciones en las que está, todas (de lejos se marca la de arriba; las demás no se atenúan)
                p = padres.get(ident)
                while p is not None and not p.startswith('s'):
                    if p.startswith('u'):
                        resalta.add(p)
                    p = padres.get(p)
            if not equipos:
                continue
            salida_redes.append({
                'id': f'red{s.pk}', 'pk': s.pk, 'red': str(s.red), 'texto': f'Red {s.red}',
                'descripcion': s.descripcion, 'vlan': s.vlan, 'vrf': s.vrf.nombre if s.vrf_id else '',
                'color': self.color_red.get(s.pk, 0), 'equipos': equipos, 'resalta': sorted(resalta)})
        return salida_redes


# ------------------------------------------------------------------------------------------------ las fichas
def fila_ubicacion(ubicacion):
    """La fila «Mapa de red» de la ficha de una ubicación (nucleo.ficha.CAMPOS_DE_FUERA, detrás de «En el mapa»): el
    enlace al mapa con ella y lo de dentro, si sale; si no sale, por qué: sin marcar, o dentro de una sin marcar (la
    de más abajo, enlazada). Las retiradas, sin fila. Una consulta (las de su sede), si está dentro de otra."""
    from django.utils.html import format_html

    from ubicaciones.models import Ubicacion
    if ubicacion.pk is None or ubicacion.estado == 'retirada':
        return None
    por = None
    if ubicacion.en_mapa and ubicacion.padre_id:
        filas = {f[0]: f for f in Ubicacion.objects.filter(sede_id=ubicacion.sede_id)
                 .values_list('pk', 'padre_id', 'en_mapa', 'ruta')}
        por = filas.get(ocultas(filas.values()).get(ubicacion.pk))
    if not ubicacion.en_mapa:
        valor = 'No sale: «Mostrar en el mapa» está sin marcar'
    elif por is not None:
        valor = format_html('No sale: está dentro de «<a href="{}">{}</a>», que tiene «Mostrar en el mapa» sin marcar',
                            Ubicacion(pk=por[0]).get_absolute_url(), por[3])
    else:
        valor = _ver_en_el_mapa(f'ubicacion={ubicacion.pk}')
    return ('en_mapa', {'campo': 'mapa', 'etiqueta': 'Mapa de red', 'valor': valor, 'vacio': False})


def fila_sede(sede):
    """La fila «Mapa de red» de la ficha de una sede: el enlace al mapa con sus ubicaciones (las retiradas, sin
    fila)."""
    if sede.pk is None or sede.estado == 'retirada':
        return None
    return ('estado', {'campo': 'mapa', 'etiqueta': 'Mapa de red', 'valor': _ver_en_el_mapa(f'sede={sede.pk}'),
                       'vacio': False})


def _ver_en_el_mapa(consulta):
    from django.utils.html import format_html
    return format_html('<a href="{}?{}"><i class="ti ti-map-2 me-1" aria-hidden="true"></i>Ver en el mapa</a>',
                       reverse('conexiones:mapa'), consulta)


# ------------------------------------------------------------------------------------------------ la página
def datos(filtro=None, usuario=None):
    """Lo que manda la dirección de los datos del mapa (JSON): los elementos de Cytoscape, los niveles, las cifras,
    las redes del desplegable «Redes» (Mapa.lista_redes), si caben de lejos (redes_caben: si no, «Ver redes» no las
    dibuja de lejos y lo dice) y lo que no valía de los filtros. `filtro`: un MapaFiltro o lo que se le da
    (request.GET). Cada máquina, también con lo que busca el buscador del mapa (mapa_buscar)."""
    from .mapa_buscar import anade_campos
    formulario = filtro if isinstance(filtro, MapaFiltro) else MapaFiltro(filtro or None)
    valores, errores = formulario.valores()
    lectura = lee(valores)
    mapa = Mapa(lectura, usuario, valores)
    salida, ancho, alto = mapa.monta()
    anade_campos(salida.elementos, lectura, usuario)
    nodos = [e for e in salida.elementos if e['group'] == 'nodes']
    maquinas = [e for e in nodos if e['data']['tipo'] == 'maquina']
    cifras = {
        'ubicaciones': sum(1 for e in nodos if e['data']['tipo'] == 'ubicacion' and e['data']['id'] != SIN_UBICACION),
        'maquinas': len(maquinas),
        'virtuales': sum(1 for e in maquinas if 'mv' in e['classes'].split()),
        'segmentos': sum(1 for e in nodos if e['data']['tipo'] == 'segmento'),
        'enlaces': sum(1 for e in salida.elementos if e['data']['tipo'] == 'l2'),
        'ocultas': sum(1 for pk in lectura.ocultas if lectura.ubicaciones[pk].estado != 'retirada'),
        'sin_ubicacion': lectura.sin_ubicacion,
    }
    # los iconos y los logos: cada dibujo una vez, y la leyenda de lo que sale
    leyenda = simbolos.leyenda((mapa.simbolo(m), m.categoria.nombre if m.categoria_id else '')
                               for m in lectura.maquinas.values())
    mapa.dibujos.update(f['dibujo'] for grupo in leyenda for f in grupo['filas'] if f['svg'])
    return {'elementos': salida.elementos, 'niveles': NIVELES, 'cifras': cifras, 'errores': errores,
            'dibujos': simbolos.tabla(mapa.dibujos), 'leyenda': leyenda,
            'redes': mapa.redes, 'redes_caben': mapa.redes_caben,
            'tamano': {'ancho': round(ancho), 'alto': round(alto)},
            'leido': timezone.localtime().strftime('%H:%M')}
