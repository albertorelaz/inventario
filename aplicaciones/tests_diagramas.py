"""
Pruebas de los diagramas de dependencias: cómo se colocan las cajas (columnas, círculos, flechas largas, sin
montarse y con pocos cruces), el diagrama de la ficha de una aplicación (lo que necesita, lo que la necesita y dónde
está desplegada) y la página «Mapa de dependencias».
"""
import random
import re

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from maquinas.models import Maquina
from nucleo.pruebas import PruebaWeb

from . import grafo
from .models import Aplicacion, Despliegue


def apps(*nombres):
    """Aplicaciones sin guardar (con pk) para probar el dibujo sin base de datos."""
    return {n: Aplicacion(pk=i + 1, nombre=n) for i, n in enumerate(nombres)}


def aristas(a, *pares):
    return [(a[x].pk, a[y].pk) for x, y in pares]


def cajas_por_nombre(g):
    return {c['nombre']: c for c in g['cajas']}


class Colocacion(SimpleTestCase):
    def test_columnas(self):
        a = apps('A', 'B', 'C', 'D')
        # A → B → C y D → C: lo que no necesita nada (C), a la derecha; D, junto a lo que necesita
        columnas = grafo.capas([1, 2, 3, 4], aristas(a, ('A', 'B'), ('B', 'C'), ('D', 'C')))
        self.assertEqual(columnas, {1: 0, 2: 1, 3: 2, 4: 1})
        g = grafo.dibuja(a.values(), aristas(a, ('A', 'B'), ('B', 'C'), ('D', 'C')))
        x = {n: float(c['x']) for n, c in cajas_por_nombre(g).items()}
        self.assertLess(x['A'], x['B'])
        self.assertLess(x['B'], x['C'])
        self.assertEqual(x['B'], x['D'])
        self.assertEqual((g['n_aplicaciones'], g['n_dependencias'], g['n_circulares']), (4, 3, 0))

    def test_dependencias_circulares(self):
        a = apps('A', 'B', 'C')
        pares = aristas(a, ('A', 'B'), ('B', 'C'), ('C', 'A'))
        self.assertEqual(grafo.circulares([1, 2, 3], pares), {(3, 1)})
        g = grafo.dibuja(a.values(), pares)
        self.assertEqual(g['n_circulares'], 1)
        self.assertEqual([x['circular'] for x in g['aristas']], [False, False, True])
        # se colocan como si C → A fuera A → C: A, B y C en columnas seguidas
        x = sorted(float(c['x']) for c in g['cajas'])
        self.assertEqual(len(set(x)), 3)

    def test_flecha_larga_con_punto_de_paso(self):
        a = apps('A', 'B', 'C')
        g = grafo.dibuja(a.values(), aristas(a, ('A', 'B'), ('B', 'C'), ('A', 'C')))
        larga = g['aristas'][1]['d']             # A → C salta la columna de B: recta dentro de su punto de paso
        self.assertEqual(len(g['aristas']), 3)
        self.assertIn(' L', larga)
        self.assertEqual(len(g['cajas']), 3)     # los puntos de paso no se dibujan

    def test_no_se_montan_y_numeros_con_punto(self):
        azar = random.Random(5)
        a = apps(*(f'APP{n:02d}' for n in range(30)))
        lista = list(a.values())
        pares = {(azar.choice(lista).pk, azar.choice(lista).pk) for _ in range(45)}
        g = grafo.dibuja(lista, pares)
        por_columna = {}
        for c in g['cajas']:
            por_columna.setdefault(c['x'], []).append((float(c['y']), float(c['alto'])))
        for cajas in por_columna.values():
            cajas.sort()
            for (y1, alto), (y2, _) in zip(cajas, cajas[1:]):
                self.assertGreaterEqual(y2, y1 + alto + grafo.SEP_Y - 0.15)
        # el SVG lleva los números con punto decimal (la plantilla los pondría con coma)
        numeros = [c[k] for c in g['cajas'] for k in ('x', 'y', 'tx', 'ty')] + [g['ancho'], g['alto']]
        self.assertTrue(all(re.fullmatch(r'-?\d+(\.\d)?', n) for n in numeros), numeros)
        self.assertNotIn(',', ' '.join(x['d'] for x in g['aristas']))

    def test_ordena_para_que_no_se_crucen(self):
        a = apps('A', 'B', 'C', 'D')
        # por nombre, A y B arriba y C y D arriba: A → D y B → C se cruzarían
        g = grafo.dibuja(a.values(), aristas(a, ('A', 'D'), ('B', 'C')))
        y = {n: float(c['y']) for n, c in cajas_por_nombre(g).items()}
        self.assertEqual(y['A'] < y['B'], y['D'] < y['C'])

    def test_nombres_largos_cortados(self):
        largo = Aplicacion(pk=1, nombre='Gestión integral de expedientes administrativos')
        g = grafo.dibuja([largo, Aplicacion(pk=2, nombre='BD')], [(1, 2)])
        caja = cajas_por_nombre(g)['Gestión integral de exp…']
        self.assertTrue(caja['titulo'].startswith('Gestión integral de expedientes administrativos'))

    def test_alcanzables(self):
        # Q necesita a W, W a A y A a W (círculo): desde A, Q también la necesita (aunque W esté en los dos sentidos)
        pares = [('Q', 'W'), ('W', 'A'), ('A', 'W'), ('A', 'B'), ('B', 'C'), ('Z', 'Y')]
        claves, cortado = grafo.alcanzables('A', pares)
        self.assertEqual((claves, cortado), ({'A', 'B', 'C', 'Q', 'W'}, False))
        claves, cortado = grafo.alcanzables('A', pares, limite=3)
        self.assertEqual((len(claves), cortado), (3, True))
        self.assertIn('A', claves)


class Diagramas(PruebaWeb):
    def test_ficha_con_dependencias_y_despliegues(self):
        d = self.d
        r = self.abre(d.wiki.get_absolute_url())
        g = r.context['grafo']
        self.assertEqual(g['texto'], 'WIKI: la necesita PORTAL; está desplegada en 1 máquina.')
        html = r.content.decode()
        self.assertIn('<svg class="inv-grafo"', html)
        self.assertIn(f'href="{d.portal.get_absolute_url()}"', html)
        self.assertIn(f'href="{d.vm.get_absolute_url()}"', html)
        self.assertIn('Frontal web · puerto 443', html)
        # la aplicación de la ficha se resalta y no se enlaza a sí misma
        self.assertIn('class="inv-caja inv-actual"', html)
        self.assertIn('aria-label="WIKI, Producción · criticidad media (esta aplicación)"', html)
        self.assertNotIn(f'<a href="{d.wiki.get_absolute_url()}" class="inv-caja"', html)
        self.assertIn('aria-label="Desplegada en srv-web: Frontal web · puerto 443, máquina activa"', html)
        self.assertIn('<title id="grafo-%d-titulo">Dependencias y despliegues de WIKI</title>' % d.wiki.pk, html)

    def test_ficha_de_la_que_necesita(self):
        r = self.abre(self.d.portal.get_absolute_url())
        self.assertEqual(r.context['grafo']['texto'], 'PORTAL: necesita WIKI.')
        self.assertContains(r, f'href="{self.d.wiki.get_absolute_url()}" class="inv-caja"')
        self.assertContains(r, 'marker-end="url(#grafo-%d-punta)"' % self.d.portal.pk)

    def test_cadena_entera(self):
        d = self.d
        intranet = Aplicacion.objects.create(nombre='INTRANET')
        directorio = Aplicacion.objects.create(nombre='DIRECTORIO')
        intranet.depende_de.add(d.portal)        # INTRANET → PORTAL → WIKI → DIRECTORIO
        d.wiki.depende_de.add(directorio)
        g = self.abre(d.wiki.get_absolute_url()).context['grafo']
        self.assertEqual(g['texto'], 'WIKI: necesita DIRECTORIO; la necesita PORTAL; está desplegada en 1 máquina; '
                                     'y hay 1 aplicación más en la cadena.')
        x = {n: float(c['x']) for n, c in cajas_por_nombre(g).items()}
        self.assertLess(x['INTRANET'], x['PORTAL'])
        self.assertLess(x['PORTAL'], x['WIKI'])
        self.assertLess(x['WIKI'], x['DIRECTORIO'])
        # en el orden en que se leen (el del tabulador): de izquierda a derecha
        self.assertEqual([c['nombre'] for c in g['cajas']], ['INTRANET', 'PORTAL', 'WIKI', 'DIRECTORIO'])
        # en la de DIRECTORIO salen todas: las cuatro la necesitan, de cerca o de lejos
        self.assertEqual(self.abre(directorio.get_absolute_url()).context['grafo']['n_aplicaciones'], 4)

    def test_ficha_sin_nada_que_dibujar(self):
        sola = Aplicacion.objects.create(nombre='SOLITARIA')
        r = self.abre(sola.get_absolute_url())
        self.assertIsNone(r.context['grafo'])
        self.assertNotContains(r, 'Dependencias y despliegues')
        # solo con despliegues, sí: la aplicación y sus máquinas, por función (de la web a los datos)
        Despliegue.objects.create(aplicacion=sola, maquina=self.d.esxi, funcion='Base de datos', puerto=5432)
        Despliegue.objects.create(aplicacion=sola, maquina=self.d.vm, funcion='Frontal web')
        g = self.abre(sola.get_absolute_url()).context['grafo']
        self.assertEqual([m['nombre'] for m in g['cajas'][0]['maquinas']], ['srv-web', 'esxi01'])
        self.assertEqual(g['cajas'][0]['maquinas'][1]['detalle'], 'Base de datos · puerto 5432')

    def test_mapa(self):
        d = self.d
        url = reverse('aplicaciones:mapa')
        r = self.abre(url)
        c = r.context
        self.assertEqual(c['grafo']['texto'], '2 aplicaciones unidas por 1 dependencia.')
        self.assertEqual([f['app'] for f in c['filas']], [d.portal, d.wiki])
        self.assertEqual((c['filas'][0]['necesita'], c['filas'][1]['necesitada']), ([d.wiki], [d.portal]))
        self.assertEqual(c['sueltas'], [])
        html = r.content.decode()
        for app in (d.wiki, d.portal):
            self.assertIn(f'href="{app.get_absolute_url()}" class="inv-caja"', html)
        self.assertIn('El mismo mapa como lista', html)
        self.assertEqual(c['menu_url_activa'], url)
        # las que ni necesitan ni las necesitan, aparte
        sola = Aplicacion.objects.create(nombre='SOLITARIA', estado='retirada')
        r = self.abre(url)
        self.assertEqual(r.context['sueltas'], [sola])
        self.assertContains(r, 'style="--c: var(--tblr-secondary)"')

    def test_mapa_circular(self):
        self.d.wiki.depende_de.add(self.d.portal)
        g = self.abre(reverse('aplicaciones:mapa')).context['grafo']
        self.assertEqual(g['n_circulares'], 1)
        self.assertIn('2 dependencias, 1 circular.', g['texto'])
        self.assertContains(self.abre(reverse('aplicaciones:mapa')), 'cierra una dependencia circular')

    def test_mapa_vacio(self):
        self.d.portal.depende_de.clear()
        r = self.abre(reverse('aplicaciones:mapa'))
        self.assertIsNone(r.context['grafo'])
        self.assertContains(r, 'Ninguna aplicación depende todavía de otra')
        self.assertEqual(len(r.context['sueltas']), 2)

    def test_sin_consultas_de_mas(self):
        url = reverse('aplicaciones:mapa')
        self.abre(url)
        with CaptureQueriesContext(connection) as antes:
            self.abre(url)
        anterior = self.d.wiki
        for n in range(12):
            app = Aplicacion.objects.create(nombre=f'APP{n}')
            app.depende_de.add(anterior)
            anterior = app
        with CaptureQueriesContext(connection) as despues:
            self.abre(url)
        self.assertEqual(len(despues), len(antes))
        maquina = Maquina.objects.create(nombre='srv-otra', tipo='virtual')
        Despliegue.objects.create(aplicacion=self.d.wiki, maquina=maquina)
        with CaptureQueriesContext(connection) as ficha:
            grafo.de_aplicacion(self.d.wiki)
        self.assertLessEqual(len(ficha), 3)

    def test_permisos(self):
        self.client.force_login(get_user_model().objects.create_user('nadie', '', None))
        self.abre(reverse('aplicaciones:mapa'), 403)
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.abre(reverse('aplicaciones:mapa'))
