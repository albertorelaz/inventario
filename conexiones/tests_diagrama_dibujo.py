"""
Pruebas de cómo se colocan los equipos y sus cables en el diagrama de la red (conexiones/diagrama.py), sin base de
datos: las capas desde el centro de la red, los racimos de hojas, los cables redundantes, los anillos, los trozos
sueltos en estanterías, los recuadros de las ubicaciones, sin cruces evitables, sin montarse, sin cables por detrás
de otras cajas y con cientos de equipos. No miden tiempos (dependen de la máquina): con cientos de equipos basta con
que termine.
"""
import random
import re
from collections import defaultdict

from django.test import SimpleTestCase

from . import diagrama
from .diagrama import ALTO, ANCHO_FILA, ANCHO_MIN, MARGEN, SEP_Y, Arista, Grupo, Nodo, coloca


def red(pares, **nodos):
    """Nodos y aristas a partir de pares ('a', 'b'); las aristas se llaman e0, e1… y los nodos, como en los pares.
    `nodos`: los que llevan algo (grupo, fuera) o no tienen cables."""
    claves = list(dict.fromkeys([n for par in pares for n in par] + list(nodos)))
    return ([Nodo(c, **nodos.get(c, {})) for c in claves],
            [Arista(f'e{i}', a, b) for i, (a, b) in enumerate(pares)])


def caja(c, clave):
    return tuple(float(v) for v in c.cajas[clave])


def centro(c, clave):
    x, _, ancho, _ = caja(c, clave)
    return x + ancho / 2


def cruces(c, aristas):
    """Los cables que se cruzan entre dos capas seguidas, contados a mano (por pares), por el centro de las cajas."""
    por_hueco = defaultdict(list)
    for e in aristas:
        a, b = (e.a, e.b) if c.capas[e.a] < c.capas[e.b] else (e.b, e.a)
        if c.capas[b] == c.capas[a] + 1 and a in c.cajas and b in c.cajas:
            por_hueco[c.capas[a]].append((centro(c, a), centro(c, b)))
    return sum(1 for tramos in por_hueco.values() for n, (a, b) in enumerate(tramos) for x, y in tramos[n + 1:]
               if (a - x) * (b - y) < 0)


def segmentos(d):
    """Los trozos de un camino SVG de los que salen los trazos: ('V', x, y1, x, y2) y ('C', x1, y1, x2, y2, ys de los
    puntos de control)."""
    salida, x, y = [], 0.0, 0.0
    for orden, numeros in re.findall(r'([MVC])([^MVC]*)', d):
        n = [float(v) for v in numeros.split()]
        if orden == 'M':
            x, y = n
        elif orden == 'V':
            salida.append(('V', x, y, x, n[0], ()))
            y = n[0]
        else:
            salida.append(('C', x, y, n[4], n[5], (n[1], n[3])))
            x, y = n[4], n[5]
    return salida


def mas_ancha(c):
    """Lo que ocupa a lo ancho la caja, el racimo o el recuadro más ancho del dibujo."""
    return max([float(w) for _, _, w, _ in c.cajas.values()] + [float(r.ancho) for r in c.racimos]
               + [float(r.ancho) for r in c.recuadros])


def rectangulos(c):
    """Las cajas y los racimos del dibujo: {clave: (x, y, ancho, alto)}; los racimos, como ('racimo', su equipo)."""
    salida = {k: tuple(float(v) for v in caja) for k, caja in c.cajas.items()}
    for r in c.racimos:
        salida[('racimo', r.padre, r.grupo)] = tuple(float(v) for v in (r.x, r.y, r.ancho, r.alto))
    return salida


class Comprobaciones(SimpleTestCase):
    def sin_montarse(self, c):
        """Ninguna caja ni racimo se monta en otro (de izquierda a derecha, comparando solo con las que siguen
        abiertas en esa x) y todo cabe en el dibujo."""
        ancho, alto = float(c.ancho), float(c.alto)
        cajas = sorted((x, y, w, h, k) for k, (x, y, w, h) in rectangulos(c).items())
        abiertas = []
        for x, y, w, h, k in cajas:
            self.assertTrue(x >= 0 and y >= 0 and x + w <= ancho + 0.05 and y + h <= alto + 0.05, k)
            abiertas = [a for a in abiertas if a[0] + a[2] > x + 0.05]
            for ax, ay, aw, ah, ak in abiertas:
                self.assertFalse(ay < y + h - 0.05 and y < ay + ah - 0.05, f'{ak} y {k} se montan')
            abiertas.append((x, y, w, h, k))

    def sin_cables_por_detras(self, c, aristas):
        """Ningún cable pasa por detrás de una caja o de un racimo que no son los suyos (sería como si llegara a
        ellos). Las cajas, en una rejilla, para no comparar cada trozo con todas."""
        rect = rectangulos(c)
        celda = 256
        rejilla = defaultdict(list)
        for k, (x, y, w, h) in rect.items():
            for i in range(int(x // celda), int((x + w) // celda) + 1):
                for j in range(int(y // celda), int((y + h) // celda) + 1):
                    rejilla[i, j].append(k)
        extremos = {e.clave: {e.a, e.b} for e in aristas}
        trazos = [(c.trazos[k], extremos[k]) for k in c.trazos]
        trazos += [(r.trazo, {r.padre, ('racimo', r.padre, r.grupo)}) for r in c.racimos]
        for trazo, suyos in trazos:
            for _, x1, y1, x2, y2, controles in segmentos(trazo['d']):
                ys = (y1, y2, *controles)
                izq, der, arr, aba = min(x1, x2), max(x1, x2), min(ys), max(ys)
                vistas = set()
                for i in range(int(izq // celda), int(der // celda) + 1):
                    for j in range(int(arr // celda), int(aba // celda) + 1):
                        for k in rejilla.get((i, j), ()):
                            if k in vistas or k in suyos:
                                continue
                            vistas.add(k)
                            x, y, w, h = rect[k]
                            dentro_x = x + 0.5 < der and izq < x + w - 0.5 if der > izq else x + 0.5 < izq < x + w - 0.5
                            self.assertFalse(dentro_x and y + 0.5 < aba and arr < y + h - 0.5,
                                             f'{trazo["d"]} pasa por detrás de {k}')


class Capas(Comprobaciones):
    def test_estrella(self):
        nodos, aristas = red([('centro', 'p1'), ('centro', 'p2')])
        c = coloca(nodos, aristas)
        self.assertEqual(c.raices, ['centro'])
        self.assertEqual(c.capas, {'centro': 0, 'p1': 1, 'p2': 1})
        self.assertEqual(caja(c, 'centro')[1], MARGEN)
        self.assertEqual({caja(c, p)[1] for p in ('p1', 'p2')}, {MARGEN + ALTO + SEP_Y})
        # con más puntas, en un racimo justo debajo
        nodos, aristas = red([('centro', f'p{n}') for n in range(5)])
        c = coloca(nodos, aristas)
        self.assertEqual(list(c.cajas), ['centro'])
        self.assertEqual(len(c.racimos), 1)
        self.assertEqual(float(c.racimos[0].y), MARGEN + ALTO + SEP_Y)
        self.assertEqual({c.capas[f'p{n}'] for n in range(5)}, {1})

    def test_arbol_sin_cruces(self):
        nodos, aristas = red([('nucleo', 'd1'), ('nucleo', 'd2'), ('d1', 'a1'), ('d2', 'a2'), ('d1', 'a3'),
                              ('d2', 'a4')])
        random.Random(3).shuffle(nodos)
        c = coloca(nodos, aristas)
        self.assertEqual(c.raices, ['nucleo'])
        self.assertEqual(c.capas, {'nucleo': 0, 'd1': 1, 'd2': 1, 'a1': 2, 'a2': 2, 'a3': 2, 'a4': 2})
        self.assertEqual(cruces(c, aristas), 0)
        # cada uno, más cerca de los suyos que de los del otro
        self.assertLess(max(centro(c, 'a1'), centro(c, 'a3')), min(centro(c, 'a2'), centro(c, 'a4')))
        self.assertLess(centro(c, 'd1'), centro(c, 'd2'))
        self.sin_montarse(c)
        self.sin_cables_por_detras(c, aristas)
        # el lector de pantalla los lee de arriba abajo
        self.assertEqual(c.orden[0], 'nucleo')
        self.assertEqual(set(c.orden[1:3]), {'d1', 'd2'})

    def test_anillo(self):
        # sin hojas que podar, la poda se para y va arriba el primero
        nodos, aristas = red([(f'n{i}', f'n{(i + 1) % 6}') for i in range(6)])
        c = coloca(nodos, aristas)
        self.assertEqual(c.raices, ['n0'])
        self.assertEqual(c.capas, {'n0': 0, 'n1': 1, 'n5': 1, 'n2': 2, 'n4': 2, 'n3': 3})
        self.assertEqual(cruces(c, aristas), 0)

    def test_triangulo(self):
        nodos, aristas = red([('a', 'b'), ('b', 'c'), ('c', 'a')])
        c = coloca(nodos, aristas)
        self.assertEqual(c.capas, {'a': 0, 'b': 1, 'c': 1})
        # b-c, en la misma capa: un arco por debajo de las dos cajas, con las dos puntas abajo
        trazo = c.trazos['e1']
        fondo = caja(c, 'b')[1] + ALTO
        self.assertEqual({float(trazo['pa'][1]), float(trazo['pb'][1])}, {fondo})
        (_, _, _, _, _, controles), = segmentos(trazo['d'])
        self.assertTrue(all(y > fondo for y in controles))
        self.assertGreater(float(trazo['m'][1]), fondo)
        # sus etiquetas, debajo de cada punta
        self.assertGreater(float(trazo['ea'][1]), fondo)
        # y cabe en el dibujo
        self.assertLessEqual(fondo + diagrama.ESPACIO_ARCO, float(c.alto))
        self.sin_cables_por_detras(c, aristas)

    def test_la_raiz_dada_manda(self):
        nodos, aristas = red([('a', 'b'), ('b', 'c'), ('c', 'd'), ('d', 'e')])
        self.assertEqual(coloca(nodos, aristas).raices, ['c'])
        c = coloca(nodos, aristas, raiz='e')
        self.assertEqual(c.raices, ['e'])
        self.assertEqual(c.capas, {'e': 0, 'd': 1, 'c': 2, 'b': 3, 'a': 4})
        self.assertEqual(caja(c, 'e')[1], MARGEN)
        # una raíz que no está no cambia nada
        self.assertEqual(coloca(nodos, aristas, raiz='z').raices, ['c'])

    def test_uno_de_fuera_no_es_raiz_si_hay_otros(self):
        # el centro es de fuera (otra sede): va arriba el más cercano a él que no lo es
        nodos, aristas = red([('centro', 'x'), ('centro', 'y')], centro={'fuera': True})
        c = coloca(nodos, aristas)
        self.assertEqual(c.raices, ['x'])
        self.assertEqual(c.capas['centro'], 1)
        # si todos son de fuera, el centro
        nodos, aristas = red([('centro', 'x'), ('centro', 'y')], centro={'fuera': True}, x={'fuera': True},
                             y={'fuera': True})
        self.assertEqual(coloca(nodos, aristas).raices, ['centro'])

    def test_sin_cruces_desordenado(self):
        # x cuelga de a y de c, e y de b: en el orden del recorrido, c-x cruza b-y; la media de los vecinos lo arregla
        nodos, aristas = red([('r', 'a'), ('r', 'b'), ('r', 'c'), ('a', 'x'), ('c', 'x'), ('b', 'y')])
        c = coloca(nodos, aristas, raiz='r')
        self.assertEqual(c.capas['x'], 2)
        self.assertEqual(cruces(c, aristas), 0)
        # un K2,2 (dos accesos con un cable a cada uno de dos núcleos), dado al revés
        nodos, aristas = red([('acc2', 'nucleo2'), ('acc1', 'nucleo2'), ('acc2', 'nucleo1'), ('acc1', 'nucleo1')])
        c = coloca(nodos[::-1], aristas[::-1])
        self.assertEqual(c.raices, ['acc1'])
        self.assertEqual(cruces(c, aristas), 0)
        self.sin_montarse(c)

    def test_cruces_por_inversiones(self):
        azar = random.Random(7)
        for _ in range(50):
            pares = [(azar.randrange(6), azar.randrange(6)) for _ in range(azar.randrange(15))]
            a_mano = sum(1 for n, (a, b) in enumerate(pares) for x, y in pares[n + 1:] if (a - x) * (b - y) < 0)
            self.assertEqual(diagrama._cruces(pares), a_mano)

    def test_dos_componentes_en_la_misma_estanteria(self):
        nodos, aristas = red([('a', 'b'), ('a', 'c'), ('x', 'y')])
        c = coloca(nodos, aristas)
        self.assertEqual(c.raices, ['a', 'x'])
        # la más grande, primero; la otra, a su derecha y a la misma altura
        self.assertEqual(caja(c, 'a')[1], caja(c, 'x')[1])
        derecha = max(caja(c, k)[0] + caja(c, k)[2] for k in 'abc')
        self.assertGreaterEqual(min(caja(c, 'x')[0], caja(c, 'y')[0]), derecha + diagrama.SEP_COMPONENTE - 0.05)
        # muchas: pasan a otra fila al superar ANCHO_ESTANTERIA
        nodos, aristas = red([(f'a{n:02d}', f'b{n:02d}') for n in range(12)])
        c = coloca(nodos, aristas)
        filas = sorted({caja(c, f'a{n:02d}')[1] for n in range(12)})
        self.assertEqual(len(filas), 2)
        self.assertGreater(filas[1], filas[0] + 2 * ALTO + SEP_Y)
        self.assertLessEqual(float(c.ancho), diagrama.ANCHO_ESTANTERIA + 2 * MARGEN)
        self.sin_montarse(c)

    def test_sueltos_y_aristas_que_no_se_dibujan(self):
        nodos = [Nodo('solo'), Nodo('a'), Nodo('b')]
        aristas = [Arista('e0', 'a', 'b'), Arista('e1', 'a', 'a'), Arista('e2', 'a', 'nadie')]
        c = coloca(nodos, aristas)
        self.assertEqual(set(c.cajas), {'solo', 'a', 'b'})
        self.assertEqual(list(c.trazos), ['e0'])
        vacio = coloca([], [])
        self.assertEqual((vacio.cajas, vacio.trazos, vacio.racimos), ({}, {}, []))
        self.assertEqual(vacio.ancho, str(2 * MARGEN))


class Racimos(Comprobaciones):
    def hojas(self, n, puerto=lambda i: f'Gi1/0/{i + 1}'):
        nodos = [Nodo('sw')] + [Nodo(f'h{i:02d}') for i in range(n)]
        aristas = [Arista(f'e{i:02d}', 'sw', f'h{i:02d}', puerto_a=puerto(i)) for i in range(n)]
        return nodos, aristas

    def test_dos_hojas_son_cajas_sueltas(self):
        c = coloca(*self.hojas(2))
        self.assertEqual(c.racimos, [])
        self.assertEqual(set(c.cajas), {'sw', 'h00', 'h01'})
        self.assertEqual(len(c.trazos), 2)

    def test_tres_hojas_en_un_racimo(self):
        nodos, aristas = self.hojas(3)
        c = coloca(nodos, aristas)
        self.assertEqual(list(c.cajas), ['sw'])
        r, = c.racimos
        self.assertEqual((r.padre, r.grupo), ('sw', None))
        self.assertEqual([f[:2] for f in r.filas], [('h00', 'e00'), ('h01', 'e01'), ('h02', 'e02')])
        # las aristas del racimo no tienen trazo propio: un solo cable del switch al racimo, con una sola punta
        self.assertEqual(c.trazos, {})
        self.assertEqual(caja(c, 'sw')[2], ANCHO_MIN)
        self.assertEqual(float(r.trazo['pa'][1]), MARGEN + ALTO)
        self.assertEqual(float(r.trazo['pb'][1]), float(r.y))
        self.assertGreater(float(r.y), MARGEN + ALTO)
        self.assertEqual(c.capas['h02'], 1)
        self.sin_montarse(c)

    def test_treinta_en_columnas_de_doce(self):
        # los puertos, en orden natural (Gi1/0/2 antes que Gi1/0/10), aunque lleguen desordenados
        nodos, aristas = self.hojas(30, puerto=lambda i: f'Gi1/0/{30 - i}')
        random.Random(1).shuffle(aristas)
        c = coloca(nodos, aristas)
        r, = c.racimos
        columnas = defaultdict(list)
        for _, _, x, y in r.filas:
            columnas[float(x)].append(float(y))
        self.assertEqual([len(columnas[x]) for x in sorted(columnas)], [12, 12, 6])
        self.assertEqual(r.filas[0][0], 'h29')       # Gi1/0/1
        self.assertEqual(r.filas[-1][0], 'h00')      # Gi1/0/30
        self.assertEqual(float(r.ancho), diagrama.FILA_SEP + 3 * (diagrama.RACIMO_COLUMNA + diagrama.FILA_SEP))
        self.assertEqual(float(r.alto), diagrama.FILA_SEP + 12 * (diagrama.FILA_ALTO + diagrama.FILA_SEP))
        self.sin_montarse(c)
        # las filas no se montan y caben en el racimo
        for x, ys in columnas.items():
            ys.sort()
            self.assertTrue(all(b - a >= diagrama.FILA_ALTO for a, b in zip(ys, ys[1:])))
            self.assertLessEqual(ys[-1] + diagrama.FILA_ALTO, float(r.y) + float(r.alto))

    def test_una_hoja_con_dos_cables_no_es_hoja(self):
        nodos, aristas = self.hojas(3)
        aristas.append(Arista('otro', 'sw', 'h00'))
        c = coloca(nodos, aristas)
        self.assertEqual(c.racimos, [])
        self.assertEqual(set(c.trazos), {'e00', 'e01', 'e02', 'otro'})


class Cables(Comprobaciones):
    def test_dos_cables_entre_los_mismos_dos(self):
        nodos, aristas = red([('sw1', 'sw2'), ('sw2', 'sw1')])
        c = coloca(nodos, aristas)
        self.assertEqual(set(c.trazos), {'e0', 'e1'})
        uno, otro = c.trazos['e0'], c.trazos['e1']
        self.assertNotEqual(uno['pa'], otro['pb'])
        self.assertNotEqual(uno['pb'], otro['pa'])
        # e0 va de sw1 a sw2 y e1 al revés: en cada caja, cada uno por su punta y sin cruzarse
        arriba = sorted((float(uno['pa'][0]), float(otro['pb'][0])))
        abajo = sorted((float(uno['pb'][0]), float(otro['pa'][0])))
        self.assertGreater(arriba[1] - arriba[0], diagrama.ANCHO_PUERTO - 0.05)
        self.assertEqual(arriba.index(float(uno['pa'][0])), abajo.index(float(uno['pb'][0])))

    def test_ancho_segun_sus_puntas(self):
        nodos, aristas = red([('sw', f'h{n}') for n in range(5)] + [(f'h{n}', f'x{n}') for n in range(5)])
        c = coloca(nodos, aristas)
        self.assertEqual(caja(c, 'sw')[2], 5 * diagrama.ANCHO_PUERTO)
        self.assertEqual(caja(c, 'h0')[2], ANCHO_MIN)
        puntas = sorted(float(c.trazos[f'e{n}']['pa'][0]) for n in range(5))
        self.assertTrue(all(b - a >= diagrama.ANCHO_PUERTO - 0.05 for a, b in zip(puntas, puntas[1:])))
        self.sin_cables_por_detras(c, aristas)

    def test_curva_vertical_y_etiquetas(self):
        # dos debajo de uno: cada cable tuerce en el hueco entre las capas (uno solo, alineado, sería una recta)
        nodos, aristas = red([('arriba', 'abajo1'), ('arriba', 'abajo2')])
        c = coloca(nodos, aristas, raiz='arriba')
        self.assertEqual(coloca(*red([('arriba', 'abajo')]), raiz='arriba').trazos['e0']['d'].split()[2], 'V166')
        t = c.trazos['e0']
        x, y = (float(v) for v in t['pa'])
        x2, y2 = (float(v) for v in t['pb'])
        self.assertEqual(y, MARGEN + ALTO)
        self.assertEqual(y2, MARGEN + ALTO + SEP_Y)
        ym = (y + y2) / 2
        self.assertEqual(t['d'], f'M{diagrama._n(x)} {diagrama._n(y)} C{diagrama._n(x)} {diagrama._n(ym)} '
                                 f'{diagrama._n(x2)} {diagrama._n(ym)} {diagrama._n(x2)} {diagrama._n(y2)}')
        # el puerto de arriba, debajo de su punta; el de abajo, encima; la velocidad, en la mitad
        self.assertGreater(float(t['ea'][1]), y)
        self.assertLess(float(t['eb'][1]), y2)
        self.assertEqual(float(t['m'][1]), ym)
        # números con punto, ya en texto
        self.assertTrue(all(isinstance(v, str) and ',' not in v for v in (*t['pa'], *t['pb'], c.ancho, c.alto)))


class Recuadros(Comprobaciones):
    """Los equipos, agrupados por su ubicación: cada una, un recuadro dentro del de la que la contiene."""

    def red_por_ubicacion(self):
        grupos = [Grupo('cpd'), Grupo('planta1'), Grupo('rack2', 'planta1'), Grupo('aula3', 'planta1'),
                  Grupo('aula4', 'planta1'), Grupo('vacia')]
        en = {'sw-core': 'cpd', 'fw01': 'cpd', 'pve01': 'cpd', 'pve02': 'cpd', 'pve03': 'cpd', 'router': 'cpd',
              'sw-planta1': 'rack2', 'sw-aula3': 'aula3', 'ap-1': 'aula3', 'ap-2': 'aula3', 'ap-3': 'aula3',
              'sw-aula4': 'aula4', 'ap-4': 'aula4', 'sw-perdido': 'no-existe'}
        nodos, aristas = red([
            ('sw-core', 'fw01'), ('fw01', 'router'), ('sw-core', 'pve01'), ('sw-core', 'pve02'), ('sw-core', 'pve03'),
            ('sw-core', 'sw-planta1'), ('sw-planta1', 'sw-core'), ('sw-planta1', 'sw-aula3'),
            ('sw-planta1', 'sw-aula4'), ('sw-aula3', 'ap-1'), ('sw-aula3', 'ap-2'), ('sw-aula3', 'ap-3'),
            ('sw-aula4', 'ap-4'), ('sw-planta1', 'sw-suelto'), ('pve01', 'pve02'), ('sw-perdido', 'sw-suelto')],
            **{k: {'grupo': g} for k, g in en.items()})
        return nodos, aristas, grupos, en

    def dentro(self, interior, exterior):
        x, y, w, h = (float(v) for v in interior)
        ex, ey, ew, eh = (float(v) for v in exterior)
        return ex <= x and ey <= y and x + w <= ex + ew and y + h <= ey + eh

    def test_cada_equipo_en_el_recuadro_de_su_ubicacion(self):
        nodos, aristas, grupos, en = self.red_por_ubicacion()
        c = coloca(nodos, aristas, grupos=grupos)
        recuadros = {r.grupo: r for r in c.recuadros}
        # sin la vacía; los de fuera antes que los de dentro (se dibujan debajo)
        self.assertEqual([(r.grupo, r.nivel) for r in c.recuadros],
                         [('cpd', 0), ('planta1', 0), ('aula3', 1), ('aula4', 1), ('rack2', 1)])

        def rect(r):
            return r.x, r.y, r.ancho, r.alto
        for clave, grupo in en.items():
            if grupo in recuadros and clave in c.cajas:
                self.assertTrue(self.dentro(c.cajas[clave], rect(recuadros[grupo])), clave)
        for g in ('rack2', 'aula3', 'aula4'):
            self.assertTrue(self.dentro(rect(recuadros[g]), rect(recuadros['planta1'])), g)
        # los sueltos (y los de una ubicación que no está) fuera de todos
        for clave in ('sw-suelto', 'sw-perdido'):
            self.assertFalse(any(self.dentro(c.cajas[clave], rect(r)) for r in c.recuadros), clave)
        # las hojas de aula3, en un racimo dentro de su recuadro
        r, = c.racimos
        self.assertEqual((r.padre, r.grupo), ('sw-aula3', 'aula3'))
        self.assertTrue(self.dentro((r.x, r.y, r.ancho, r.alto), rect(recuadros['aula3'])))
        # el centro de la red, arriba: el recuadro del CPD
        self.assertEqual(c.raices, ['sw-core'])
        self.assertEqual(float(recuadros['cpd'].y), MARGEN)
        # los recuadros de un mismo nivel no se montan
        for nivel in (0, 1):
            mismos = sorted((float(r.x), float(r.y), float(r.ancho), float(r.alto)) for r in c.recuadros
                            if r.nivel == nivel)
            for (x, y, w, h), (x2, y2, _, h2) in zip(mismos, mismos[1:]):
                self.assertTrue(x + w <= x2 or y + h <= y2 or y2 + h2 <= y)
        self.sin_montarse(c)

    def test_los_cables_entre_ubicaciones_no_pasan_por_detras_de_otras_cajas(self):
        nodos, aristas, grupos, _ = self.red_por_ubicacion()
        c = coloca(nodos, aristas, grupos=grupos)
        self.assertEqual(len(c.trazos), len(aristas) - 3)
        self.sin_cables_por_detras(c, aristas)
        # el núcleo baja al switch de la planta saliendo del recuadro del CPD por abajo
        cpd = next(r for r in c.recuadros if r.grupo == 'cpd')
        for e in ('e5', 'e6'):
            self.assertIn(f'V{diagrama._n(float(cpd.y) + float(cpd.alto))}', c.trazos[e]['d'])

    def test_ubicaciones_en_circulo_o_sin_padre(self):
        grupos = [Grupo('a', 'b'), Grupo('b', 'a'), Grupo('c', 'no-existe'), Grupo('d', 'd')]
        nodos, aristas = red([('x', 'y'), ('y', 'z'), ('z', 'w')], x={'grupo': 'a'}, y={'grupo': 'b'},
                             z={'grupo': 'c'}, w={'grupo': 'd'})
        c = coloca(nodos, aristas, grupos=grupos)
        self.assertEqual({r.grupo for r in c.recuadros}, {'a', 'b', 'c', 'd'})
        self.sin_montarse(c)
        self.sin_cables_por_detras(c, aristas)

    def test_sale_igual_en_cualquier_orden(self):
        nodos, aristas, grupos, _ = self.red_por_ubicacion()
        c = coloca(nodos, aristas, grupos=grupos)
        azar = random.Random(11)
        for _ in range(3):
            for lista in (nodos, aristas, grupos):
                azar.shuffle(lista)
            self.assertEqual(coloca(nodos, aristas, grupos=grupos), c)


def cientos(con_ubicaciones=False):
    """1 núcleo, 30 de distribución, 300 de acceso, 900 hojas (0, 3 o 6 por acceso) y 40 cables redundantes.
    Con ubicaciones: el núcleo en el CPD; cada distribución, en el rack de su planta; cada acceso, con sus hojas, en
    un aula de esa planta."""
    nodos, aristas, grupos = [Nodo('nucleo', grupo='cpd')], [], [Grupo('cpd')]
    for d in range(30):
        dist = f'd{d:02d}'
        nodos.append(Nodo(dist, grupo=f'rack{d}'))
        grupos += [Grupo(f'planta{d}'), Grupo(f'rack{d}', f'planta{d}')]
        aristas.append(Arista(f'n-{dist}', 'nucleo', dist, puerto_a=f'Te1/1/{d + 1}'))
        for a in range(10):
            acc = f'a{d:02d}{a}'
            nodos.append(Nodo(acc, grupo=f'aula{d}-{a}'))
            grupos.append(Grupo(f'aula{d}-{a}', f'planta{d}'))
            aristas.append(Arista(f'{dist}-{acc}', dist, acc, puerto_a=f'Gi1/0/{a + 1}'))
            for h in range(((d * 10 + a) % 3) * 3):
                nodos.append(Nodo(f'h{acc}{h}', grupo=f'aula{d}-{a}'))
                aristas.append(Arista(f'{acc}-{h}', acc, f'h{acc}{h}', puerto_a=f'Gi1/0/{h + 1}'))
    for r in range(40):
        d = r % 30
        a, b = ('nucleo', f'd{d:02d}') if r < 30 else (f'd{d:02d}', f'a{d:02d}{r % 10}')
        aristas.append(Arista(f'redundante{r}', a, b))
    if not con_ubicaciones:
        for n in nodos:
            n.grupo = None
        grupos = []
    return nodos, aristas, grupos


class Cientos(Comprobaciones):
    def no_es_una_tira(self, c):
        """Los racimos y las bandas acotan el ancho: más o menos cuadrado, y nunca mucho más que lo más ancho que hay
        dentro (sin bandas, cientos de equipos salían en una tira de más de 60.000 px de ancho y menos de 1.000 de
        alto)."""
        ancho, alto = float(c.ancho), float(c.alto)
        self.assertLess(ancho, 4 * max(1600, mas_ancha(c)))
        self.assertLess(ancho, 3 * alto)

    def test_cientos_de_equipos(self):
        nodos, aristas, _ = cientos()
        self.assertEqual((len(nodos), len(aristas)), (1231, 1270))
        c = coloca(nodos, aristas)
        self.assertEqual(c.raices, ['nucleo'])
        self.assertEqual(sum(len(r.filas) for r in c.racimos) + len(c.cajas), 1231)
        self.sin_montarse(c)
        self.sin_cables_por_detras(c, aristas)
        self.assertEqual(max(c.capas.values()), 3)
        self.no_es_una_tira(c)

    def test_cientos_de_equipos_por_ubicacion(self):
        nodos, aristas, grupos = cientos(con_ubicaciones=True)
        c = coloca(nodos, aristas, grupos=grupos)
        self.assertEqual(len(c.recuadros), len(grupos))
        self.assertEqual(sum(len(r.filas) for r in c.racimos) + len(c.cajas), 1231)
        self.sin_montarse(c)
        self.sin_cables_por_detras(c, aristas)
        recuadros = {r.grupo: tuple(float(v) for v in (r.x, r.y, r.ancho, r.alto)) for r in c.recuadros}
        for n in nodos:
            if n.clave in c.cajas:
                x, y, w, h = caja(c, n.clave)
                rx, ry, rw, rh = recuadros[n.grupo]
                self.assertTrue(rx <= x and ry <= y and x + w <= rx + rw and y + h <= ry + rh, n.clave)
        for x, y, w, h in recuadros.values():
            self.assertTrue(x >= 0 and y >= 0 and x + w <= float(c.ancho) and y + h <= float(c.alto))
        self.no_es_una_tira(c)


class Bandas(Comprobaciones):
    """Una capa que no cabe a lo ancho se parte en bandas, una debajo de otra, cada una con lo que cuelga de sus
    equipos; los cables que bajan a una banda pasan por las de encima por un tronco, sin pasar por detrás de nada."""

    def switches(self, n, grupos=False):
        """Un núcleo con `n` switches debajo, cada uno con dos puntos de acceso (menos de UMBRAL_RACIMO: van en
        cajas sueltas). Con grupos: el núcleo en el CPD y lo demás en un aula."""
        nodos = [Nodo('nucleo', grupo='cpd' if grupos else None)]
        aristas = []
        for s in range(n):
            nodos.append(Nodo(f's{s:03d}', grupo='aula' if grupos else None))
            aristas.append(Arista(f'n{s:03d}', 'nucleo', f's{s:03d}', puerto_a=f'Gi1/0/{s + 1}'))
            for h in range(2):
                nodos.append(Nodo(f'ap{s:03d}{h}', grupo='aula' if grupos else None))
                aristas.append(Arista(f'h{s:03d}{h}', f's{s:03d}', f'ap{s:03d}{h}', puerto_a=f'Gi1/0/{h + 1}'))
        return nodos, aristas, ([Grupo('cpd'), Grupo('aula')] if grupos else [])

    def test_pocos_en_una_fila(self):
        nodos, aristas, _ = self.switches(4)
        c = coloca(nodos, aristas)
        self.assertEqual({caja(c, f's{s:03d}')[1] for s in range(4)}, {MARGEN + ALTO + SEP_Y})

    def test_una_capa_ancha_en_bandas_con_lo_suyo_debajo(self):
        nodos, aristas, _ = self.switches(40)
        c = coloca(nodos, aristas)
        filas = {caja(c, f's{s:03d}')[1] for s in range(40)}
        self.assertGreater(len(filas), 3)
        # sigue siendo la capa 1, y los puntos de acceso de cada switch, justo debajo de él
        self.assertEqual({c.capas[f's{s:03d}'] for s in range(40)}, {1})
        for s in range(40):
            for h in range(2):
                self.assertEqual(caja(c, f'ap{s:03d}{h}')[1], caja(c, f's{s:03d}')[1] + ALTO + SEP_Y)
        self.assertLess(float(c.ancho), 2 * ANCHO_FILA)
        self.sin_montarse(c)
        self.sin_cables_por_detras(c, aristas)
        # el cable a un switch de la última banda baja recto por el tronco, a la derecha de todas las cajas
        ultimo = max(range(40), key=lambda s: caja(c, f's{s:03d}')[1])
        tramos = [t for t in segmentos(c.trazos[f'n{ultimo:03d}']['d']) if t[0] == 'V']
        x = max(t[1] for t in tramos)
        self.assertGreater(max(abs(t[4] - t[2]) for t in tramos), 3 * (ALTO + SEP_Y))
        self.assertTrue(all(x > cx + w for k, (cx, _, w, _) in rectangulos(c).items() if k != 'nucleo'))

    def test_dentro_de_un_recuadro_y_saliendo_por_arriba(self):
        nodos, aristas, grupos = self.switches(40, grupos=True)
        c = coloca(nodos, aristas, grupos=grupos)
        aula = next(r for r in c.recuadros if r.grupo == 'aula')
        self.assertGreater(len({caja(c, f's{s:03d}')[1] for s in range(40)}), 3)
        self.assertLess(float(aula.ancho), 2 * ANCHO_FILA)
        self.sin_montarse(c)
        self.sin_cables_por_detras(c, aristas)
        # cada cable al núcleo sale del aula recto por su borde de arriba
        borde = float(aula.y)
        for s in range(40):
            self.assertTrue(any(t[0] == 'V' and (min(t[2], t[4]) < borde < max(t[2], t[4]) or borde in (t[2], t[4]))
                                for t in segmentos(c.trazos[f'n{s:03d}']['d'])), s)

    def test_trescientos_switches_en_treinta_aulas(self):
        """El caso de la revisión: un núcleo en el CPD y 300 switches de acceso repartidos en 30 aulas, cada uno con
        dos puntos de acceso. Sin bandas, 126.004 × 530 px; ahora, poco más ancho que el propio núcleo (con 300
        puntas)."""
        nodos, aristas, grupos = [Nodo('nucleo', grupo='cpd')], [], [Grupo('cpd')]
        for s in range(300):
            aula = f'aula{s // 10}'
            nodos.append(Nodo(f's{s:03d}', grupo=aula))
            aristas.append(Arista(f'n{s:03d}', 'nucleo', f's{s:03d}'))
            for h in range(2):
                nodos.append(Nodo(f'ap{s:03d}{h}', grupo=aula))
                aristas.append(Arista(f'h{s:03d}{h}', f's{s:03d}', f'ap{s:03d}{h}'))
        grupos += [Grupo(f'aula{a}') for a in range(30)]
        c = coloca(nodos, aristas, grupos=grupos)
        self.assertLess(float(c.ancho), 1.5 * caja(c, 'nucleo')[2])
        self.assertEqual(sum(len(r.filas) for r in c.racimos) + len(c.cajas), 901)
        self.sin_montarse(c)
        self.sin_cables_por_detras(c, aristas)
        recuadros = {r.grupo: tuple(float(v) for v in (r.x, r.y, r.ancho, r.alto)) for r in c.recuadros}
        for n in nodos:
            x, y, w, h = caja(c, n.clave)
            rx, ry, rw, rh = recuadros[n.grupo]
            self.assertTrue(rx <= x and ry <= y and x + w <= rx + rw and y + h <= ry + rh, n.clave)

    def test_sale_igual_en_cualquier_orden(self):
        nodos, aristas, grupos = self.switches(40, grupos=True)
        c = coloca(nodos, aristas, grupos=grupos)
        azar = random.Random(5)
        for lista in (nodos, aristas):
            azar.shuffle(lista)
        self.assertEqual(coloca(nodos, aristas, grupos=grupos), c)


class Ayudas(SimpleTestCase):
    def test_velocidades(self):
        for mbps, texto, clase in ((None, '', 'nd'), (0, '', 'nd'), (10, '10M', 'lenta'), (100, '100M', 'lenta'),
                                   (1000, '1G', '1g'), (2500, '2,5G', '1g'), (10000, '10G', '10g'),
                                   (25000, '25G', '10g'), (40000, '40G', '40g'), (100000, '100G', '40g')):
            self.assertEqual(diagrama.texto_velocidad(mbps), texto, mbps)
            self.assertEqual(diagrama.clase_velocidad(mbps), clase, mbps)
        self.assertEqual(diagrama.LENTO_MBPS, 100)

    def test_abrevia_puerto(self):
        for largo, corto in (('GigabitEthernet1/0/1', 'Gi1/0/1'), ('TenGigabitEthernet1/1/1', 'Te1/1/1'),
                             ('FastEthernet0/24', 'Fa0/24'), ('TwentyFiveGigE1/0/1', 'Twe1/0/1'),
                             ('FortyGigabitEthernet1/0/49', 'Fo1/0/49'), ('HundredGigE1/0/1', 'Hu1/0/1'),
                             ('Ethernet1/1', 'Eth1/1'), ('Port-channel10', 'Po10'), ('port-channel2', 'Po2'),
                             ('GigabitEthernet 1/0/2', 'Gi1/0/2'), ('Gi1/0/48', 'Gi1/0/48'), ('ether5', 'ether5'),
                             ('port 12', 'port 12'), ('Ethernet-mgmt', 'Ethernet-mgmt'), ('', ''), (None, '')):
            self.assertEqual(diagrama.abrevia_puerto(largo), corto, largo)

    def test_corta_y_orden_natural(self):
        self.assertEqual(diagrama.corta('sw-planta1', 24), 'sw-planta1')
        self.assertEqual(diagrama.corta('switch-de-la-planta-primera-norte', 12), 'switch-de-l…')
        self.assertEqual(sorted(['Gi1/0/10', 'Gi1/0/2', 'gi1/0/1', 'Po1'], key=diagrama.natural),
                         ['gi1/0/1', 'Gi1/0/2', 'Gi1/0/10', 'Po1'])
