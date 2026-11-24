"""
Diagramas de dependencias de las aplicaciones (Aplicacion.depende_de), dibujados en el servidor como SVG en línea.

Cada flecha va de la aplicación que necesita a la que necesita (PORTAL → WIKI: el portal depende de la wiki), de
izquierda a derecha salvo las que cierran un círculo: si falla una caja, se resienten las que llegan hasta ella
siguiendo las flechas. Las columnas solo ordenan el dibujo: estar a la izquierda de una caja no es depender de ella
si no hay flechas que lleven hasta ella. Se colocan por columnas, como un dibujo de Sugiyama sencillo:
1. Las dependencias circulares (A necesita a B y B a A) se apartan: para colocar las cajas, la flecha que cierra el
   círculo se cuenta al revés, y se pinta discontinua y en rojo.
2. Columnas: lo que no necesita nada, a la derecha del todo; cada aplicación, una columna a la izquierda de la más
   lejana de las que necesita.
3. Las flechas que saltan columnas llevan un punto de paso en cada una, para no atravesar cajas.
4. En cada columna se ordenan las cajas por la media de sus vecinas (varias pasadas, y se queda el orden con menos
   cruces) y luego se acerca cada una a la altura de sus vecinas sin que se monten.
Las cuentas son de pocas decenas de aplicaciones: van en Python, sin librerías.
"""
from collections import defaultdict, deque

ANCHO, ALTO = 188, 44            # caja de una aplicación
SEP_X, SEP_Y = 72, 14            # entre columnas y entre cajas
ALTO_PASO, SEP_PASO = 8, 6       # un punto de paso ocupa poco en su columna
MARGEN = 10
LETRAS = 24                      # lo que cabe en una caja (13 px en negrita); el nombre entero, en su title
MAQ_ALTO, MAQ_SEP, SANGRIA = 34, 6, 18     # las máquinas de la aplicación de la ficha, colgando de su caja
MAQ_LETRAS = 22
PASADAS = 12
LIMITE = 150                     # cajas como mucho en el diagrama de una ficha (las más cercanas)


class Caja:
    """Una caja del dibujo: una aplicación o un punto de paso de una flecha larga (app=None)."""

    def __init__(self, clave, app=None):
        self.clave, self.app = clave, app
        self.capa = 0
        self.y = 0.0
        self.maquinas = []                  # los despliegues (solo la aplicación de la ficha)
        self.antes, self.despues = [], []   # vecinas de la columna de la izquierda y de la de la derecha

    @property
    def paso(self):
        return self.app is None

    @property
    def x(self):
        return MARGEN + self.capa * (ANCHO + SEP_X)

    @property
    def alto(self):
        if self.paso:
            return ALTO_PASO
        return ALTO + (len(self.maquinas) * (MAQ_ALTO + MAQ_SEP) + MAQ_SEP if self.maquinas else 0)

    @property
    def ancla(self):
        """La altura a la que llegan y de la que salen las flechas (la de la caja, sin sus máquinas)."""
        return self.y + (ALTO_PASO if self.paso else ALTO) / 2


def _n(valor):
    """Un número para el SVG, ya en texto: la plantilla los pondría con coma decimal (es-ES)."""
    return f'{valor:.1f}'.removesuffix('.0')


def corta(texto, letras):
    texto = str(texto)
    return texto if len(texto) <= letras else texto[:letras - 1].rstrip() + '…'


def circulares(claves, aristas):
    """Las aristas que cierran un círculo: las que vuelven a una aplicación del camino que se está recorriendo (en
    profundidad, por orden de `claves`). Quitándolas no queda ningún círculo."""
    salen = defaultdict(list)
    for a, b in aristas:
        salen[a].append(b)
    estado, vuelta = {}, set()
    for inicio in claves:
        if inicio in estado:
            continue
        estado[inicio] = 'camino'
        pila = [(inicio, iter(salen[inicio]))]
        while pila:
            nodo, hijos = pila[-1]
            for hijo in hijos:
                if estado.get(hijo) == 'camino':
                    vuelta.add((nodo, hijo))
                elif hijo not in estado:
                    estado[hijo] = 'camino'
                    pila.append((hijo, iter(salen[hijo])))
                    break
            else:
                estado[nodo] = 'hecho'
                pila.pop()
    return vuelta


def capas(claves, aristas):
    """Columna de cada clave en un grafo sin círculos: lo que no necesita nada, en la última; lo demás, una a la
    izquierda de la más lejana de las que necesita."""
    posicion = {c: n for n, c in enumerate(claves)}
    salen, entran = defaultdict(set), defaultdict(int)
    for a, b in set(aristas):
        salen[a].add(b)
        entran[b] += 1
    # orden topológico (Kahn): cada una antes que las que necesita
    cola = deque(c for c in claves if not entran[c])
    orden = []
    while cola:
        c = cola.popleft()
        orden.append(c)
        for b in sorted(salen[c], key=posicion.get):
            entran[b] -= 1
            if not entran[b]:
                cola.append(b)
    altura = {c: 0 for c in claves}       # (si quedara algún círculo, lo que no se pudo ordenar va a la derecha)
    for c in reversed(orden):
        altura[c] = 1 + max((altura[b] for b in salen[c]), default=-1)
    tope = max(altura.values(), default=0)
    return {c: tope - altura[c] for c in claves}


def _cruces(columna, siguiente):
    """Cuántas flechas se cruzan entre dos columnas seguidas."""
    pos = {c.clave: i for i, c in enumerate(siguiente)}
    tramos = [(i, pos[d.clave]) for i, c in enumerate(columna) for d in c.despues]
    return sum(1 for n, (a, b) in enumerate(tramos) for c, d in tramos[n + 1:] if (a - c) * (b - d) < 0)


def _total_cruces(columnas):
    return sum(_cruces(columnas[i], columnas[i + 1]) for i in range(len(columnas) - 1))


def _ordena(columnas):
    """Ordena las cajas de cada columna por la media de la posición de sus vecinas, hacia un lado y hacia el otro,
    y se queda con el orden que menos se cruza."""
    mejor, cruces = [list(c) for c in columnas], _total_cruces(columnas)
    for pasada in range(PASADAS):
        if not cruces:
            break
        hacia_derecha = pasada % 2 == 0
        rango = range(1, len(columnas)) if hacia_derecha else range(len(columnas) - 2, -1, -1)
        for i in rango:
            vecina = columnas[i - 1] if hacia_derecha else columnas[i + 1]
            pos = {c.clave: n for n, c in enumerate(vecina)}

            def media(caja, n, pos=pos):
                otras = caja.antes if hacia_derecha else caja.despues
                return sum(pos[o.clave] for o in otras) / len(otras) if otras else n
            columnas[i] = [c for _, _, c in sorted((media(c, n), n, c) for n, c in enumerate(columnas[i]))]
        ahora = _total_cruces(columnas)
        if ahora < cruces:
            mejor, cruces = [list(c) for c in columnas], ahora
    return mejor


def _hueco(a, b):
    return SEP_PASO if a.paso or b.paso else SEP_Y


def _separa(columna, deseado):
    """Pone cada caja lo más cerca de su altura deseada sin que se monten (en su orden): la media de empujarlas hacia
    abajo y hacia arriba, que también cumple las separaciones."""
    abajo, arriba = list(deseado), list(deseado)
    for i in range(1, len(columna)):
        abajo[i] = max(abajo[i], abajo[i - 1] + columna[i - 1].alto + _hueco(columna[i - 1], columna[i]))
    for i in range(len(columna) - 2, -1, -1):
        arriba[i] = min(arriba[i], arriba[i + 1] - columna[i].alto - _hueco(columna[i], columna[i + 1]))
    for caja, a, b in zip(columna, abajo, arriba):
        caja.y = (a + b) / 2


def _alturas(columnas):
    for columna in columnas:
        _separa(columna, [0] * len(columna))
    for pasada in range(PASADAS):
        orden = columnas if pasada % 2 == 0 else list(reversed(columnas))
        for columna in orden:
            deseado = []
            for caja in columna:
                vecinas = caja.antes + caja.despues
                media = sum(v.ancla for v in vecinas) / len(vecinas) if vecinas else caja.ancla
                deseado.append(caja.y + media - caja.ancla)
            _separa(columna, deseado)
    arriba = min((c.y for col in columnas for c in col), default=0)
    for col in columnas:
        for c in col:
            c.y += MARGEN - arriba


def _camino(puntos):
    """El trazo de una flecha por sus puntos: curvas entre columnas y rectas dentro de los puntos de paso."""
    (x, y), *resto = puntos
    trazo = [f'M{x:.1f} {y:.1f}']
    for nx, ny in resto:
        if nx - x <= ANCHO + 0.5 and ny == y:
            trazo.append(f'L{nx:.1f} {ny:.1f}')
        else:
            dx = (nx - x) / 2
            trazo.append(f'C{x + dx:.1f} {y:.1f} {nx - dx:.1f} {ny:.1f} {nx:.1f} {ny:.1f}')
        x, y = nx, ny
    return ' '.join(trazo)


def dibuja(apps, aristas, actual=None, despliegues=(), ident='grafo'):
    """
    El dibujo de unas aplicaciones y sus dependencias [(a, b): a depende de b, por pk], listo para la plantilla
    aplicaciones/inc/grafo.html. `actual` (la aplicación de la ficha) se resalta y lleva colgando sus despliegues.
    """
    apps = sorted(apps, key=lambda a: a.nombre.lower())
    claves = [a.pk for a in apps]
    posicion = {c: n for n, c in enumerate(claves)}
    aristas = sorted({(a, b) for a, b in aristas if a in posicion and b in posicion and a != b},
                     key=lambda e: (posicion[e[0]], posicion[e[1]]))
    vuelta = circulares(claves, aristas)
    colocar = [(b, a) if (a, b) in vuelta else (a, b) for a, b in aristas]
    columna_de = capas(claves, colocar)

    cajas = {a.pk: Caja(a.pk, a) for a in apps}
    if actual is not None and actual.pk in cajas:
        cajas[actual.pk].maquinas = list(despliegues)
    for c in cajas.values():
        c.capa = columna_de[c.clave]
    # cada flecha, con sus puntos de paso: [caja de la izquierda, pasos..., caja de la derecha]
    tramos = []
    for (a, b), (u, v) in zip(aristas, colocar):
        cadena = [cajas[u]]
        for capa in range(columna_de[u] + 1, columna_de[v]):
            paso = Caja(('paso', a, b, capa))
            paso.capa = capa
            cajas[paso.clave] = paso
            cadena.append(paso)
        cadena.append(cajas[v])
        for izq, der in zip(cadena, cadena[1:]):
            izq.despues.append(der)
            der.antes.append(izq)
        tramos.append(((a, b) in vuelta, cadena))

    n_columnas = max((c.capa for c in cajas.values()), default=-1) + 1
    columnas = [[] for _ in range(n_columnas)]
    for c in cajas.values():          # por nombre (las cajas ya van así), los pasos detrás de su flecha
        columnas[c.capa].append(c)
    columnas = _ordena(columnas)
    _alturas(columnas)

    # cada flecha sale de la caja y llega a la otra a su propia altura (repartidas por el lado de la caja, en el
    # orden de lo que tienen enfrente), para que no se amontonen en un punto
    salen, llegan = defaultdict(list), defaultdict(list)
    for n, (_, cadena) in enumerate(tramos):
        salen[cadena[0].clave].append((cadena[1].ancla, n))
        llegan[cadena[-1].clave].append((cadena[-2].ancla, n))
    puerto_salida, puerto_llegada = {}, {}
    for puertos, lados in ((puerto_salida, salen), (puerto_llegada, llegan)):
        for clave, lista in lados.items():
            caja = cajas[clave]
            for i, (_, n) in enumerate(sorted(lista)):
                puertos[n] = caja.y + ALTO * (i + 1) / (len(lista) + 1)
    aristas_svg = []
    for n, (circular, cadena) in enumerate(tramos):
        # la circular lleva la punta al principio: la de la izquierda es la que se necesita
        puntos = [(cadena[0].x + ANCHO + (1 if circular else 0), puerto_salida[n])]
        for paso in cadena[1:-1]:
            puntos += [(paso.x, paso.ancla), (paso.x + ANCHO, paso.ancla)]
        puntos.append((cadena[-1].x - (0 if circular else 1), puerto_llegada[n]))
        aristas_svg.append({'d': _camino(puntos), 'circular': circular})

    # en el orden en que se leen (columna a columna, de arriba abajo): es el del tabulador y el del lector de pantalla
    reales = sorted((c for c in cajas.values() if not c.paso), key=lambda c: (c.capa, c.y))
    salida = [_caja_svg(c, actual) for c in reales]
    ancho = 2 * MARGEN + n_columnas * ANCHO + max(0, n_columnas - 1) * SEP_X
    alto = max((c.y + c.alto for c in cajas.values()), default=0) + MARGEN
    return {'id': ident, 'ancho': _n(ancho), 'alto': _n(alto), 'cajas': salida, 'aristas': aristas_svg,
            'n_circulares': len(vuelta), 'n_aplicaciones': len(apps), 'n_dependencias': len(aristas),
            'estados': [a.estado for a in apps]}


def _texto_app(app):
    detalle = app.get_estado_display()
    if app.criticidad:
        detalle += f' · criticidad {app.get_criticidad_display().lower()}'
    return detalle


def _caja_svg(c, actual):
    app = c.app
    x, y = c.x, c.y
    detalle = _texto_app(app)
    caja = {'x': _n(x), 'y': _n(y), 'ancho': _n(ANCHO), 'alto': _n(ALTO), 'color': app.color_estado(),
            'tx': _n(x + 10), 'ty': _n(y + 19), 'ty2': _n(y + 35),
            'nombre': corta(app.nombre, LETRAS), 'detalle': corta(detalle, LETRAS + 6),
            'titulo': f'{app.nombre} · {detalle}' + (f' · {app.descripcion}' if app.descripcion else ''),
            'etiqueta': f'{app.nombre}, {detalle}', 'url': app.get_absolute_url(),
            'actual': actual is not None and app.pk == actual.pk, 'maquinas': [], 'bus': ''}
    if c.maquinas:
        ancho = ANCHO - SANGRIA
        bus_x = x + SANGRIA / 2
        tramos = [f'M{bus_x:.1f} {y + ALTO:.1f}']
        for n, d in enumerate(c.maquinas):
            m = d.maquina
            my = y + ALTO + MAQ_SEP + n * (MAQ_ALTO + MAQ_SEP)
            # la función (texto libre, puede no tener), el entorno si no es Producción y el puerto
            funcion = ' · '.join(x for x in (d.funcion, '' if d.entorno == 'produccion' else d.get_entorno_display(),
                                             f'puerto {d.puerto}' if d.puerto else '') if x)
            tramos.append(f'V{my + MAQ_ALTO / 2:.1f} H{x + SANGRIA:.1f} M{bus_x:.1f} {my + MAQ_ALTO / 2:.1f}')
            caja['maquinas'].append({
                'x': _n(x + SANGRIA), 'y': _n(my), 'ancho': _n(ancho), 'alto': _n(MAQ_ALTO),
                'tx': _n(x + SANGRIA + 8), 'ty': _n(my + 15), 'ty2': _n(my + 28),
                'color': m.color_estado(), 'nombre': corta(m.nombre, MAQ_LETRAS),
                'detalle': corta(funcion, MAQ_LETRAS + 6),
                'titulo': ' · '.join(x for x in (m.nombre, funcion, m.get_estado_display(), d.notas) if x),
                'etiqueta': f'Desplegada en {m.nombre}' + (f': {funcion}' if funcion else '')
                            + f', máquina {m.get_estado_display().lower()}',
                'url': m.get_absolute_url()})
        caja['bus'] = ' '.join(tramos)
    return caja


# ------------------------------------------------------------------------------------- con los datos de la base
def todas_las_dependencias():
    """[(a, b): la aplicación a depende de la b], por pk, en una sola consulta."""
    from .models import Aplicacion
    relacion = Aplicacion.depende_de.through
    return [(a, b) for a, b in relacion.objects.values_list('from_aplicacion_id', 'to_aplicacion_id') if a != b]


def alcanzables(inicio, aristas, limite=LIMITE):
    """
    La aplicación `inicio`, las que necesita (directa o indirectamente) y las que la necesitan, de las más cercanas a
    las más lejanas y hasta `limite`. Cada sentido se recorre por separado: en un círculo, una aplicación puede
    estar en los dos. Devuelve (claves, si se ha cortado).
    """
    salen, entran = defaultdict(list), defaultdict(list)
    for a, b in aristas:
        salen[a].append(b)
        entran[b].append(a)
    todas, cortado = {inicio}, False
    vistas, frentes = [{inicio}, {inicio}], [[inicio], [inicio]]
    while frentes[0] or frentes[1]:
        for i, vecinas in enumerate((salen, entran)):
            nuevo = []
            for n in frentes[i]:
                for v in vecinas[n]:
                    if v in vistas[i]:
                        continue
                    if v not in todas and len(todas) >= limite:
                        cortado = True
                        continue
                    vistas[i].add(v)
                    todas.add(v)
                    nuevo.append(v)
            frentes[i] = nuevo
    return todas, cortado


def leyenda(estados):
    """Los estados de aplicación que salen en el dibujo, con su color y cuántas hay, en el orden del modelo."""
    from .models import Aplicacion, EstadoAplicacion
    return [{'clave': e, 'texto': texto, 'color': Aplicacion.COLORES_ESTADO.get(e, 'secondary'), 'n': estados.count(e)}
            for e, texto in EstadoAplicacion.choices if e in estados]


def _nombres(apps):
    nombres = [a.nombre for a in sorted(apps, key=lambda a: a.nombre.lower())]
    return ', '.join(nombres[:8]) + (f' y {len(nombres) - 8} más' if len(nombres) > 8 else '')


def de_aplicacion(app):
    """El diagrama de la ficha de una aplicación: las que necesita y las que la necesitan (también de lejos) y dónde
    está desplegada. None si no tiene nada de eso."""
    from .models import FUNCIONES_HABITUALES, Aplicacion, Entorno
    aristas = todas_las_dependencias()
    claves, cortado = alcanzables(app.pk, aristas)
    # por entorno (Producción primero) y, en cada uno, de la web a los datos: las funciones de siempre en su orden y
    # las demás detrás, por orden alfabético
    entornos = {e: n for n, e in enumerate(Entorno.values)}
    orden = {f: n for n, f in enumerate(FUNCIONES_HABITUALES)}
    # la ficha ya los trae con su máquina (AplicacionFicha.precarga): no se vuelven a pedir
    precargados = 'despliegues' in getattr(app, '_prefetched_objects_cache', {})
    despliegues = sorted(app.despliegues.all() if precargados else app.despliegues.select_related('maquina'),
                         key=lambda d: (entornos.get(d.entorno, len(entornos)),
                                        orden.get(d.funcion.strip().lower(), len(orden)), d.funcion.lower(),
                                        d.maquina.nombre.lower()))
    if len(claves) == 1 and not despliegues:
        return None
    apps = list(Aplicacion.objects.filter(pk__in=claves))
    g = dibuja(apps, aristas, actual=app, despliegues=despliegues, ident=f'grafo-{app.pk}')
    por_pk = {a.pk: a for a in apps}
    necesita = [por_pk[b] for a, b in aristas if a == app.pk and b in por_pk]
    necesitada = [por_pk[a] for a, b in aristas if b == app.pk and a in por_pk]
    partes = []
    if necesita:
        partes.append(f'necesita {_nombres(necesita)}')
    if necesitada:
        partes.append(f'la necesita{"n" if len(necesitada) > 1 else ""} {_nombres(necesitada)}')
    if despliegues:
        n = len(despliegues)
        partes.append(f'está desplegada en {n} máquina{"s" if n > 1 else ""}')
    lejos = len(claves) - 1 - len({*necesita, *necesitada})
    if lejos > 0:
        partes.append(f'y hay {lejos} aplicaci{"ones" if lejos > 1 else "ón"} más en la cadena')
    g.update({'texto': f'{app.nombre}: ' + '; '.join(partes) + '.', 'cortado': cortado,
              'titulo': f'Dependencias y despliegues de {app.nombre}', 'leyenda': leyenda(g['estados']),
              'n_despliegues': len(despliegues)})
    return g


def mapa():
    """El mapa de la página global: las aplicaciones que dependen de otras o de las que dependen otras (las demás,
    aparte), y lo mismo como lista para leer."""
    from .models import Aplicacion
    aristas = todas_las_dependencias()
    con = {pk for arista in aristas for pk in arista}
    apps = list(Aplicacion.objects.all())
    por_pk = {a.pk: a for a in apps}
    en_mapa = [a for a in apps if a.pk in con]
    necesita, necesitada = defaultdict(list), defaultdict(list)
    for a, b in sorted(set(aristas), key=lambda e: por_pk[e[1]].nombre.lower()):
        necesita[a].append(por_pk[b])
        necesitada[b].append(por_pk[a])
    for lista in necesitada.values():
        lista.sort(key=lambda x: x.nombre.lower())
    g = None
    if en_mapa:
        g = dibuja(en_mapa, aristas, ident='grafo-mapa')
        n, d = g['n_aplicaciones'], g['n_dependencias']
        g.update({'titulo': 'Mapa de dependencias de las aplicaciones', 'leyenda': leyenda(g['estados']),
                  'texto': f'{n} aplicaciones unidas por {d} dependencia{"s" if d != 1 else ""}'
                           + (f', {g["n_circulares"]} circular{"es" if g["n_circulares"] != 1 else ""}'
                              if g['n_circulares'] else '') + '.'})
    return {'grafo': g, 'sueltas': [a for a in apps if a.pk not in con],
            'filas': [{'app': a, 'necesita': necesita[a.pk], 'necesitada': necesitada[a.pk]} for a in en_mapa]}
