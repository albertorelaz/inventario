"""
Los padres de cada equipo en Nagios: por dónde llega Nagios hasta él. Si un padre cae, Nagios da a sus hijos por
inalcanzables (no por caídos) y no avisa de cada uno.

- Una máquina virtual cuelga de su anfitrión.
- Las demás, de los equipos de red con los que tienen un enlace o, si no, del switch que ve su MAC
  (conexiones/conectada.donde_se_ven). Un punto de acceso wifi, solo de un switch, un router, un cortafuegos... (no de
  otro punto de acceso).
- Dos puntos de acceso con un enlace entre ellos son un radioenlace (un puente entre dos edificios, una red mallada):
  el tráfico pasa por ellos, así que cuentan como equipos de tránsito.
- Los equipos de tránsito (switches, routers, cortafuegos, radioenlaces...), desde el servidor de Nagios: los que
  tiene al lado van sin padres y cada uno de los demás cuelga de los que están un paso más cerca del servidor (de
  todos ellos, si hay varios caminos igual de cortos). Sin el servidor, o si no se sabe a qué está conectado, van sin
  padres: no se sabe por qué lado entra el tráfico. Uno virtual (un cortafuegos en un hipervisor) sin camino hasta el
  servidor, o sin servidor, cuelga de su anfitrión.
- Un padre que no se exporta (una máquina averiada, sin IP...) se cambia por sus propios padres; y si aun así queda
  un ciclo, se quita el padre que lo cierra (Nagios no arranca con uno).

Solo trabaja con las pk de las máquinas (y, al quitar los ciclos, con los nombres de los equipos): no lee la base.
"""
from collections import deque
from dataclasses import dataclass, field


@dataclass
class Red:
    nodos: set                                          # las máquinas que no están retiradas
    transito: set                                       # los equipos de red por los que pasa el tráfico
    wifi: set                                           # los puntos de acceso wifi
    anfitrion: dict = field(default_factory=dict)       # virtual -> su anfitrión
    enlaces: list = field(default_factory=list)         # (a, b): los dos extremos de cada enlace
    visto_en: dict = field(default_factory=dict)        # máquina -> el switch que ve su MAC

    def __post_init__(self):
        # los puntos de acceso con un enlace a otro punto de acceso (radioenlaces), como los de tránsito
        puentes = {x for a, b in self.enlaces if a in self.wifi and b in self.wifi and a != b for x in (a, b)}
        self.transito = set(self.transito) | puentes
        self.wifi = set(self.wifi) - puentes
        self.de_red = self.transito | self.wifi
        self.vecinos = {}
        for a, b in self.enlaces:
            self.vecinos.setdefault(a, set()).add(b)
            self.vecinos.setdefault(b, set()).add(a)
        # entre los de tránsito: por dónde va el tráfico (los enlaces y las MACs que se ven entre ellos)
        self.entre_ellos = {}
        for a, b in [*self.enlaces, *self.visto_en.items()]:
            if a != b and a in self.transito and b in self.transito:
                self.entre_ellos.setdefault(a, set()).add(b)
                self.entre_ellos.setdefault(b, set()).add(a)


def candidatos(red, m):
    """De quién cuelga una máquina que no es de tránsito: su anfitrión; si no tiene, los equipos de red con los que
    tiene un enlace; si no, el switch que ve su MAC. Un punto de acceso, solo de uno de tránsito. [] si de ninguno."""
    if m in red.anfitrion:
        return [red.anfitrion[m]]
    validos = red.transito if m in red.wifi else red.de_red
    enlazados = sorted(v for v in red.vecinos.get(m, ()) if v in validos)
    if enlazados:
        return enlazados
    visto = red.visto_en.get(m)
    return [visto] if visto in validos else []


def _entradas(red, servidor):
    """Los equipos de tránsito por los que entra el servidor de Nagios en la red: los que tiene al lado si es uno de
    ellos; si no, los primeros que se encuentran subiendo por sus padres (su anfitrión, su switch...)."""
    if servidor in red.transito:
        return set(red.entre_ellos.get(servidor, ()))
    entradas, vistos = set(), {servidor}
    cola = deque(candidatos(red, servidor) if servidor in red.nodos else ())
    while cola:
        x = cola.popleft()
        if x in vistos:
            continue
        vistos.add(x)
        if x in red.transito:
            entradas.add(x)
        elif x in red.nodos:
            cola.extend(candidatos(red, x))
    return entradas


def calcula(red, servidor):
    """(padres de cada máquina por su pk, cómo van los de red, los de tránsito sin camino hasta el servidor). Cómo van
    los de red: 'con-servidor', 'sin-servidor' (no se eligió) o 'no-conectado' (no se sabe a qué está conectado)."""
    crudos = {m: ([] if m in red.transito else candidatos(red, m)) for m in red.nodos}
    # los de tránsito virtuales: de su anfitrión, si no se sabe otro camino (desde el servidor, no: cerraría un ciclo
    # si son la puerta de enlace del servidor de Nagios)
    virtuales = {v: red.anfitrion[v] for v in red.transito if v in red.anfitrion}
    sin_camino = set()
    if servidor is None:
        crudos.update({v: [h] for v, h in virtuales.items()})
        return crudos, 'sin-servidor', sin_camino
    entradas = _entradas(red, servidor)
    if not entradas:
        estado = 'no-conectado'
        crudos.update({v: [h] for v, h in virtuales.items() if v != servidor})
    else:
        estado = 'con-servidor'
        distancia = dict.fromkeys(entradas, 0)
        cola = deque(sorted(entradas))
        while cola:
            v = cola.popleft()
            for u in sorted(red.entre_ellos.get(v, ())):
                if u != servidor and u not in distancia:
                    distancia[u] = distancia[v] + 1
                    cola.append(u)
        for v in red.transito:
            d = distancia.get(v)
            if v == servidor:
                continue
            if d is None and v in virtuales:
                crudos[v] = [virtuales[v]]
            elif d is None:
                sin_camino.add(v)
            elif d:
                crudos[v] = sorted(u for u in red.entre_ellos.get(v, ()) if distancia.get(u) == d - 1)
    if servidor in red.nodos:
        crudos[servidor] = []
    return crudos, estado, sin_camino


def resuelve(crudos, exportados):
    """Los padres de cada máquina que se exporta: los que no se exportan, cambiados por sus propios padres (y así hacia
    arriba), sin ella misma y sin repetir, por pk."""
    salida = {}
    for m in exportados:
        padres, vistos, pila = set(), {m}, list(crudos.get(m, ()))
        while pila:
            p = pila.pop()
            if p in vistos:
                continue
            vistos.add(p)
            if p in exportados:
                padres.add(p)
            else:
                pila.extend(crudos.get(p, ()))
        salida[m] = sorted(padres)
    return salida


def sin_ciclos(padres):
    """Sin los padres que cierran un ciclo: recorre los equipos por su nombre y, de cada uno, sus padres por su nombre;
    el que lleva a uno que ya está en el camino se quita. (padres, quitados: [(hijo, padre)])."""
    padres = {hijo: sorted(ps) for hijo, ps in padres.items()}
    quitados, en_camino, hechos = [], set(), set()
    for raiz in sorted(padres):
        if raiz in hechos:
            continue
        en_camino.add(raiz)
        pila = [(raiz, iter(list(padres[raiz])))]
        while pila:
            nodo, siguientes = pila[-1]
            padre = next(siguientes, None)
            if padre is None:
                pila.pop()
                en_camino.discard(nodo)
                hechos.add(nodo)
            elif padre in en_camino:
                padres[nodo].remove(padre)
                quitados.append((nodo, padre))
            elif padre not in hechos:
                en_camino.add(padre)
                pila.append((padre, iter(list(padres.get(padre, ())))))
    return padres, quitados
