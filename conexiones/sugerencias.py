"""
Enlaces sugeridos: cables que seguramente hay y no están apuntados, con el porqué y lo seguros que son. Nada se apunta
solo: Conexiones → Enlaces sugeridos (y la tarjeta de la ficha de cada máquina) los enseña y quien puede crear enlaces
los acepta (crea el enlace, con origen «Sugerencia aceptada»), los ajusta antes (el formulario del enlace, ya relleno)
o los descarta (no vuelven a salir por ese mismo motivo: SugerenciaDescartada).

Los motivos (CRITERIOS):

- macs: la tabla de MACs de un switch ve la MAC de la máquina en un puerto que no es enlace y, en ese puerto, ninguna
  de otra máquina del inventario. Alta; media si en ese puerto también se ven MACs que no son de nadie (puede haber un
  teléfono o un switch pequeño en medio).
- descripcion: la descripción de un puerto (la que tiene en el equipo) nombra la máquina («PC-AULA3-01», o el nombre
  corto de «srv-web.dominio»). Alta; media si la nombran varios puertos o si el puerto nombra varias máquinas.
- detras: en un puerto se ven las MACs de varias máquinas: hay algo en medio. Si una de ellas es un switch, ese switch
  va a ese puerto. Si no, y la mayoría están en una ubicación con un switch sin tabla de MACs (sin gestionar o que no
  se lee), ese switch va a ese puerto y las máquinas de esa ubicación, a ese switch. Media; baja si en esa ubicación
  hay varios switches así (entonces solo el cable del puerto, uno por switch).
- ubicacion: la máquina no se ve en ninguna tabla de MACs y está en la misma ubicación que un switch sin tabla de MACs
  (un PC y un switch sin gestionar en el mismo aula). Media si es el único switch así de la ubicación; baja si hay
  varios, o si no hay ninguno y está en la ubicación de encima. Los switches con tabla de MACs no: si la máquina
  estuviera en uno, se vería.

De cada MAC cuenta lo que se ve de ella hoy: la vista más reciente en un puerto que no es enlace (como «Conectada a»,
conectada.py), solo de la tabla de MACs de un switch (la ARP de un router dice su puerto, no el del switch). No salen
las máquinas retiradas ni las virtuales (no van con cable), dos equipos que ya tienen un enlace entre ellos, un puerto
que ya está en un enlace ni lo descartado. En «detras» (las máquinas) y en «ubicacion», tampoco las máquinas que ya
tienen algún enlace: ya se sabe dónde van.

Un mismo cable que sale por varios motivos es una sola sugerencia, con todos sus porqués y la confianza del mejor.
Todo de una vez, con unas pocas consultas, haya las máquinas que haya: lo piden la página, Inicio y las fichas.
"""
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.urls import reverse

from nucleo import iconos

ALTA, MEDIA, BAJA = 'alta', 'media', 'baja'
CONFIANZAS = {ALTA: ('Alta', 'green'), MEDIA: ('Media', 'yellow'), BAJA: ('Baja', 'secondary')}
ORDEN = {ALTA: 0, MEDIA: 1, BAJA: 2}

CRITERIOS = {
    'macs': 'Tabla de MACs',
    'descripcion': 'Descripción del puerto',
    'detras': 'Varias máquinas en un puerto',
    'ubicacion': 'Misma ubicación',
}

# un nombre de máquina más corto no se busca en las descripciones de los puertos («pc» casaría con todo)
NOMBRE_MINIMO = 3
# lo que separa las palabras de una descripción: todo menos letras, números, «_», «-» y «.» (que van en los nombres)
SEPARA = re.compile(r'[^\w.-]+')


@dataclass
class Sugerencia:
    equipo: object                  # la máquina (Maquina)
    otro: object                    # el equipo al que iría (Maquina): el switch
    puerto: object = None           # el puerto de otro (PuertoRed), si se sabe
    confianza: str = BAJA
    criterios: list = field(default_factory=list)
    motivos: list = field(default_factory=list)

    @property
    def clave(self):
        """Lo que la identifica en los formularios de la página: «máquina-switch-puerto» (0 sin puerto)."""
        return f'{self.equipo.pk}-{self.otro.pk}-{self.puerto.pk if self.puerto else 0}'

    @property
    def confianza_texto(self):
        return CONFIANZAS[self.confianza][0]

    @property
    def color(self):
        return CONFIANZAS[self.confianza][1]

    @property
    def criterios_texto(self):
        return [CRITERIOS[c] for c in self.criterios]

    @property
    def url_ajustar(self):
        """El formulario de un enlace nuevo, ya relleno con lo sugerido: para cambiar algo antes (el puerto de la
        máquina, el medio)."""
        datos = {'equipo_a': self.equipo.pk, 'equipo_b': self.otro.pk}
        if self.puerto is not None:
            datos['puerto_b'] = self.puerto.pk
        return f'{reverse("conexiones:enlace_nuevo")}?{urlencode(datos)}'


def es_categoria_de_switch(categoria):
    """Un switch: una categoría de equipos de red con el icono de switch o con «switch» en el nombre."""
    from .equipos import categoria_de_red
    return (categoria is not None and categoria_de_red(categoria)
            and (iconos.de_categoria(categoria, 'fisica') == iconos.POR_CATEGORIA['switch']
                 or 'switch' in categoria.nombre.lower()))


def _mac(mac):
    return mac.upper() if mac else ''


def _plural(n, uno, varios):
    return f'{n} {uno if n == 1 else varios}'


class _Calculo:
    """Lo que se lee de la base una vez y lo que va saliendo (salida: {(máquina, otro, puerto): Sugerencia})."""

    def __init__(self):
        from maquinas.models import MAC, CategoriaMaquina, EstadoMaquina, Maquina, TipoMaquina
        from ubicaciones.models import Ubicacion

        from .equipos import categoria_de_red
        from .models import Enlace, MacVista, PuertoRed, PuertosRed, SugerenciaDescartada

        categorias = {c.pk: c for c in CategoriaMaquina.objects.all()}
        self.de_switch = {pk for pk, c in categorias.items() if es_categoria_de_switch(c)}
        de_red = {pk for pk, c in categorias.items() if categoria_de_red(c)}
        self.maquinas = {m.pk: m for m in Maquina.objects.exclude(estado=EstadoMaquina.RETIRADA)
                         .exclude(tipo=TipoMaquina.VIRTUAL).select_related('categoria', 'cluster', 'ubicacion')}
        self.padre = dict(Ubicacion.objects.values_list('pk', 'padre_id'))

        enlaces = list(Enlace.objects.values_list('equipo_a_id', 'puerto_a_id', 'equipo_b_id', 'puerto_b_id',
                                                  'equipo_a__categoria_id', 'equipo_b__categoria_id'))
        self.unidos = {frozenset((a, b)) for a, _, b, _, _, _ in enlaces}
        self.en_enlace = {p for _, pa, _, pb, _, _ in enlaces for p in (pa, pb) if p}
        self.con_enlace = {m for a, _, b, _, _, _ in enlaces for m in (a, b)}
        # las que ya van a un equipo de red (un switch cuyo cable hacia arriba ya está apuntado)
        self.van_a_la_red = ({a for a, _, _, _, _, cb in enlaces if cb in de_red}
                             | {b for _, _, b, _, ca, _ in enlaces if ca in de_red})
        self.descartadas = set(SugerenciaDescartada.objects.values_list('equipo_id', 'otro_id', 'puerto_id',
                                                                        'criterio'))

        # los switches que tienen tabla de MACs (por SNMP, a mano o por plantilla): ven lo que tienen enchufado
        self.con_tabla = set(MacVista.objects.de_tabla_de_macs().order_by().values_list('switch_id', flat=True)
                             .distinct())
        de_quien = dict(MAC.objects.filter(maquina__isnull=False).values_list('direccion', 'maquina_id'))
        # de cada MAC, la vista más reciente en un puerto que no es enlace (como conectada.donde_se_ven, con el puerto)
        donde = {}
        for mac, switch, puerto in (MacVista.objects.de_tabla_de_macs().filter(puerto__isnull=False)
                                    .filter(~PuertosRed.condicion_es_enlace('puerto__', list(de_red)))
                                    .order_by('-ultima_vez', '-pk').values_list('mac', 'switch_id', 'puerto_id')):
            donde.setdefault(mac, (switch, puerto))
        # en cada puerto, las máquinas que se ven hoy en él (con una MAC suya) y cuántas MACs que no son de nadie
        self.en_puerto = defaultdict(lambda: {'maquinas': {}, 'ajenas': 0})
        self.vistas = set()
        for mac, (switch, puerto) in donde.items():
            maquina = de_quien.get(mac)
            if maquina is None:
                self.en_puerto[(switch, puerto)]['ajenas'] += 1
            elif maquina != switch:
                self.vistas.add(maquina)
                # las virtuales y las retiradas no cuentan (ni como de otra máquina ni como ajenas)
                if maquina in self.maquinas:
                    self.en_puerto[(switch, puerto)]['maquinas'].setdefault(maquina, mac)

        self.descritos = list(PuertoRed.objects.exclude(descripcion='').exclude(pk__in=self.en_enlace)
                              .filter(maquina_id__in=list(self.maquinas)))
        ids = {p for _, p in self.en_puerto} - {p.pk for p in self.descritos}
        self.puertos = {p.pk: p for p in self.descritos}
        self.puertos.update(PuertoRed.objects.in_bulk(ids))
        self.salida = {}

    def es_switch(self, pk):
        m = self.maquinas.get(pk)
        return m is not None and m.categoria_id in self.de_switch

    def sin_tabla(self, pk):
        return self.es_switch(pk) and pk not in self.con_tabla

    def anade(self, equipo, otro, puerto, criterio, confianza, motivo):
        if equipo == otro or equipo not in self.maquinas or otro not in self.maquinas:
            return
        if frozenset((equipo, otro)) in self.unidos or (puerto is not None and puerto in self.en_enlace):
            return
        if (equipo, otro, puerto, criterio) in self.descartadas:
            return
        s = self.salida.get((equipo, otro, puerto))
        if s is None:
            s = self.salida[(equipo, otro, puerto)] = Sugerencia(
                self.maquinas[equipo], self.maquinas[otro], self.puertos.get(puerto), confianza)
        elif ORDEN[confianza] < ORDEN[s.confianza]:
            s.confianza = confianza
        if criterio not in s.criterios:
            s.criterios.append(criterio)
        s.motivos.append(motivo)

    def donde(self, switch, puerto):
        return f'el puerto {self.puertos[puerto].puerto} de {self.maquinas[switch]}'

    # ------------------------------------------------------------------------------------------- los motivos
    def por_macs(self):
        for (switch, puerto), en in self.en_puerto.items():
            if switch not in self.maquinas or len(en['maquinas']) != 1:
                continue
            (maquina, mac), = en['maquinas'].items()
            if en['ajenas']:
                otras = _plural(en['ajenas'], 'MAC que no es', 'MACs que no son')
                self.anade(maquina, switch, puerto, 'macs', MEDIA,
                           f'Su MAC {_mac(mac)} se ve en {self.donde(switch, puerto)}, con {otras} de ninguna máquina '
                           f'del inventario: puede haber algo en medio.')
            else:
                self.anade(maquina, switch, puerto, 'macs', ALTA,
                           f'Su MAC {_mac(mac)} se ve en {self.donde(switch, puerto)} y ninguna de otra máquina.')

    def por_descripcion(self):
        nombres = defaultdict(set)
        for m in self.maquinas.values():
            completo = m.nombre.strip().lower()
            for clave in {completo, completo.split('.')[0]}:
                if len(clave) >= NOMBRE_MINIMO:
                    nombres[clave].add(m.pk)
        nombrada = defaultdict(list)         # {máquina: [(puerto, cuántas nombra ese puerto)]}
        for p in self.descritos:
            encontradas = set()
            for palabra in SEPARA.split(p.descripcion.lower()):
                palabra = palabra.strip('.-_')
                for clave in {palabra, palabra.split('.')[0]}:
                    unas = nombres.get(clave)
                    # un nombre que llevan dos máquinas no dice cuál
                    if unas and len(unas) == 1:
                        encontradas |= unas
            encontradas.discard(p.maquina_id)
            for maquina in encontradas:
                nombrada[maquina].append((p, len(encontradas)))
        for maquina, puertos in nombrada.items():
            for p, nombra in puertos:
                confianza = ALTA if len(puertos) == 1 and nombra == 1 else MEDIA
                self.anade(maquina, p.maquina_id, p.pk, 'descripcion', confianza,
                           f'La descripción de {self.donde(p.maquina_id, p.pk)} es «{p.descripcion}»: la nombra.')

    def por_detras(self):
        for (switch, puerto), en in self.en_puerto.items():
            maquinas = list(en['maquinas'])
            if switch not in self.maquinas or len(maquinas) < 2:
                continue
            donde = self.donde(switch, puerto)
            n = _plural(len(maquinas), 'máquina', 'máquinas')
            switches = [m for m in maquinas if self.es_switch(m)]
            if len(switches) == 1:
                detras = switches[0]
                if detras in self.van_a_la_red and frozenset((detras, switch)) not in self.unidos:
                    continue        # su cable hacia arriba ya está apuntado, a otro sitio (a este, sin puerto: sí)
                self.anade(detras, switch, puerto, 'detras', MEDIA,
                           f'En {donde} se ven las MACs de {n} y una es la de este switch: las demás irán detrás.')
                if not self.sin_tabla(detras):
                    continue        # el suyo tiene tabla de MACs: ella dirá dónde va cada una
                candidatos = [detras]
            else:
                if switches:
                    continue        # varios switches detrás de un puerto: no se sabe cuál va a cuál
                ubicaciones = Counter(self.maquinas[m].ubicacion_id for m in maquinas if self.maquinas[m].ubicacion_id)
                if not ubicaciones:
                    continue
                (ubicacion, cuantas), = ubicaciones.most_common(1)
                if cuantas < 2 or cuantas * 2 <= sum(ubicaciones.values()):
                    continue
                # sin los que ya tienen su cable hacia arriba apuntado a otro sitio (a este switch sí: le faltará el
                # puerto)
                candidatos = [m.pk for m in self.maquinas.values() if m.ubicacion_id == ubicacion
                              and m.pk != switch and self.sin_tabla(m.pk)
                              and (m.pk not in self.van_a_la_red or frozenset((m.pk, switch)) in self.unidos)]
                if not candidatos:
                    continue
                confianza = MEDIA if len(candidatos) == 1 else BAJA
                ubicacion_texto = self.maquinas[candidatos[0]].ubicacion
                for detras in candidatos:
                    self.anade(detras, switch, puerto, 'detras', confianza,
                               f'En {donde} se ven las MACs de {n}, {cuantas} en {ubicacion_texto}, donde está este '
                               f'switch sin tabla de MACs: irán detrás de él.')
                if len(candidatos) > 1:
                    continue        # varios: no se sabe a cuál va cada máquina
            detras = candidatos[0]
            for m in maquinas:
                if (m != detras and m not in self.con_enlace
                        and self.maquinas[m].ubicacion_id
                        and self.maquinas[m].ubicacion_id == self.maquinas[detras].ubicacion_id):
                    self.anade(m, detras, None, 'detras', MEDIA,
                               f'Se ve en {donde} con otras {len(maquinas) - 1}, detrás de algo, y este switch sin '
                               f'tabla de MACs está en su misma ubicación.')

    def por_ubicacion(self):
        sin_tabla = defaultdict(list)
        for m in self.maquinas.values():
            if m.ubicacion_id and self.sin_tabla(m.pk):
                sin_tabla[m.ubicacion_id].append(m.pk)
        for m in self.maquinas.values():
            if (not m.ubicacion_id or self.es_switch(m.pk) or m.pk in self.vistas or m.pk in self.con_enlace):
                continue
            aqui = sin_tabla.get(m.ubicacion_id, [])
            if aqui:
                confianza = MEDIA if len(aqui) == 1 else BAJA
                for switch in aqui:
                    if len(aqui) == 1:
                        motivo = (f'Los dos están en {m.ubicacion} y es el único switch sin tabla de MACs de allí; la '
                                  f'máquina no se ve en ninguna tabla de MACs.')
                    else:
                        motivo = (f'Los dos están en {m.ubicacion}, que tiene {len(aqui)} switches sin tabla de MACs; '
                                  f'la máquina no se ve en ninguna tabla de MACs.')
                    self.anade(m.pk, switch, None, 'ubicacion', confianza, motivo)
                continue
            for switch in sin_tabla.get(self.padre.get(m.ubicacion_id), []):
                self.anade(m.pk, switch, None, 'ubicacion', BAJA,
                           f'La máquina está en {m.ubicacion} y este switch sin tabla de MACs en la ubicación de '
                           f'encima ({self.maquinas[switch].ubicacion}); la máquina no se ve en ninguna tabla de MACs.')


def sugerencias():
    """Todas las sugerencias, las más seguras primero y, dentro, por el nombre de la máquina."""
    calculo = _Calculo()
    calculo.por_macs()
    calculo.por_descripcion()
    calculo.por_detras()
    calculo.por_ubicacion()
    return sorted(calculo.salida.values(),
                  key=lambda s: (ORDEN[s.confianza], s.equipo.nombre.lower(), s.otro.nombre.lower(),
                                 s.puerto.puerto if s.puerto else '', s.equipo.pk, s.otro.pk))


def de_maquina(lista, maquina):
    """Las de la lista en las que está la máquina, en cualquiera de los dos lados."""
    return [s for s in lista if maquina.pk in (s.equipo.pk, s.otro.pk)]


def filtra(lista, confianza='', criterio='', maquina=None, q=''):
    """Las de la lista que cumplen los filtros de la página (los vacíos no filtran)."""
    q = q.strip().lower()
    salida = []
    for s in lista:
        if confianza and s.confianza != confianza:
            continue
        if criterio and criterio not in s.criterios:
            continue
        if maquina is not None and maquina not in (s.equipo.pk, s.otro.pk):
            continue
        if q and q not in s.equipo.nombre.lower() and q not in s.otro.nombre.lower():
            continue
        salida.append(s)
    return salida
