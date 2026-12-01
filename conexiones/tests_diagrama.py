"""
Pruebas de la página «Diagrama de la red» (conexiones/diagrama.py: lee y de_pagina): cada máquina, puerto y enlace
enlaza a su ficha; las velocidades («10G», «1G»); el uplink lento destacado (solo entre equipos de red o con
«Es enlace (a mano)»); las velocidades distintas; un enlace entre sedes en las dos secciones; la sede calculada por sus
cuatro pasos; los recuadros de las ubicaciones; las máquinas retiradas fuera; los equipos de red
sin enlaces; los permisos; que se vuelve a leer sola, y el menú. Los filtros (DiagramaFiltro): por sede, por
ubicación, por segmento (sus IPs y su VLAN) y alrededor de una máquina, que se suman, con los vecinos que no entran
atenuados y su motivo; los que no valen; con las retiradas, y la pestaña «Diagrama» de la ficha. Con cientos de
equipos: el tope por sección, las consultas fijas, el peso de la página y lo que usa diagrama.js para acercar, alejar,
arrastrar y buscar. Los puertos y enlaces de los datos de ejemplo (conexiones/ejemplo.py) y que la guía
(docs/guia/diagrama-de-red.md) dice lo mismo que el código. La colocación, sin base de datos, en
tests_diagrama_dibujo.py.
"""
import io
import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock, skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import connection
from django.db.models import Q
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from maquinas.models import CategoriaMaquina, Maquina
from nucleo.menu import MENU
from nucleo.pruebas import ConsultasFijas, PruebaWeb, inet, red
from red.models import DireccionIP, Segmento
from ubicaciones.models import Sede, Ubicacion

from . import diagrama, ejemplo, equipos
from .models import Enlace, PuertoRed

DIAGRAMA = reverse('conexiones:diagrama')
# la imagen de Docker no lleva docs/ (.dockerignore): ahí no hay guía que comprobar
GUIA = Path(settings.BASE_DIR) / 'docs' / 'guia'


def svg(html):
    """Lo que hay dentro de los <svg> de los diagramas (sin las muestras de la leyenda)."""
    return ''.join(re.findall(r'<svg class="inv-grafo inv-red-svg" width="[0-9.]+" height="[0-9.]+" viewBox.*?</svg>',
                              html, re.S))


def enlaces_de(html):
    return set(re.findall(r'href="([^"]+)"', html))


class ConRed(PruebaWeb):
    """
    Una red inventada en dos sedes: el núcleo, dos switches de planta, un firewall, un punto de acceso, el hipervisor
    de los datos de las pruebas (esxi01) y un switch en la otra sede, con sus puertos y enlaces:
    - sw-core · Te1/1/1 ↔ sw-planta1 · Te1/1/1: 10G, fibra, por LLDP/CDP hace 5 minutos;
    - sw-core · Gi1/0/1 ↔ fw01 · port1: 1G;
    - sw-core · Gi1/0/3 ↔ sw-planta2 · Gi1/0/48: 100M entre switches, el uplink lento;
    - sw-core · Gi1/0/10 ↔ esxi01 · vmnic1: 100M a un hipervisor (no es uplink), con el puerto deshabilitado;
    - sw-planta1 · Gi1/0/24 («Es enlace (a mano)») ↔ esxi01 · vmnic2: 100M, uplink por la marca;
    - sw-planta1 · Gi1/0/2 (10G) ↔ ap-planta1 · eth0 (1G): velocidades distintas;
    - fw01 ↔ sw-norte, sin puertos: entre sedes y sin velocidad;
    - tres puntos de acceso colgados de sw-planta2 en Planta 1: una lista bajo él (un racimo).
    Las máquinas, con el ORM (sin clean(), que rellenaría la sede desde la ubicación).
    """

    def setUp(self):
        super().setUp()
        d = self.d
        # una retirada: con b-maq, su estado «retirada»; sin él, se finge con las averiadas
        if hasattr(Maquina, 'RETIRADOS'):
            self.retirada = 'retirada'
        else:
            parche = mock.patch.object(Maquina, 'RETIRADOS', Q(estado='averiada'), create=True)
            parche.start()
            self.addCleanup(parche.stop)
            self.retirada = 'averiada'
        self.categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.norte = Sede.objects.create(nombre='Sede norte')
        self.planta1 = Ubicacion.objects.create(sede=d.sede, nombre='Planta 1')
        self.rack2 = Ubicacion.objects.create(sede=d.sede, padre=self.planta1, nombre='Rack 2')
        self.planta_baja = Ubicacion.objects.create(sede=self.norte, nombre='Planta baja')
        self.core = self.maquina('sw-core', 'Switch', sede=d.sede, ubicacion=d.cpd, modelo=d.modelo_pc)
        self.planta = self.maquina('sw-planta1', 'Switch', sede=d.sede, ubicacion=self.rack2)
        self.planta2 = self.maquina('sw-planta2', 'Switch', sede=d.sede, ubicacion=self.planta1)
        self.fw = self.maquina('fw01', 'Firewall', sede=d.sede, ubicacion=d.cpd, estado='apagada')
        self.ap = self.maquina('ap-planta1', 'Punto de acceso wifi', sede=d.sede, ubicacion=self.planta1)
        self.sw_norte = self.maquina('sw-norte', 'Switch', sede=self.norte)
        self.esxi = d.esxi
        hace_5 = timezone.now() - timedelta(minutes=5)
        self.diez = self.enlace(self.core, 'Te1/1/1', 10000, self.planta, 'Te1/1/1', 10000, medio='fibra',
                                origen='lldp', ultima_vez=hace_5)
        self.uno = self.enlace(self.core, 'Gi1/0/1', 1000, self.fw, 'port1', 1000, medio='cobre')
        self.lento = self.enlace(self.core, 'Gi1/0/3', 100, self.planta2, 'Gi1/0/48', 100)
        self.al_hipervisor = self.enlace(self.core, 'Gi1/0/10', 100, self.esxi, 'vmnic1', 100)
        PuertoRed.objects.filter(maquina=self.core, puerto='Gi1/0/10').update(estado='deshabilitado')
        self.a_mano = self.enlace(self.planta, 'Gi1/0/24', 100, self.esxi, 'vmnic2', 100)
        PuertoRed.objects.filter(maquina=self.planta, puerto='Gi1/0/24').update(es_enlace_manual=True)
        self.distintas = self.enlace(self.planta, 'Gi1/0/2', 10000, self.ap, 'eth0', 1000)
        self.entre_sedes = Enlace.objects.create(equipo_a=self.fw, equipo_b=self.sw_norte)
        self.aps = [self.maquina(f'ap-planta1-{n}', 'Punto de acceso wifi', sede=d.sede, ubicacion=self.planta1)
                    for n in (1, 2, 3)]
        self.de_los_aps = [self.enlace(self.planta2, f'Gi1/0/{n}', 1000, ap, 'eth0', 1000)
                           for n, ap in enumerate(self.aps, 1)]

    def maquina(self, nombre, categoria, **campos):
        return Maquina.objects.create(nombre=nombre, categoria=self.categoria[categoria], **campos)

    def enlace(self, a, puerto_a, velocidad_a, b, puerto_b, velocidad_b, **campos):
        pa = PuertoRed.objects.create(maquina=a, puerto=puerto_a, velocidad=velocidad_a, estado='conectado')
        pb = PuertoRed.objects.create(maquina=b, puerto=puerto_b, velocidad=velocidad_b, estado='conectado')
        return Enlace.objects.create(equipo_a=a, puerto_a=pa, equipo_b=b, puerto_b=pb, **campos)

    def retira(self, maquina):
        maquina.estado = self.retirada
        maquina.save(update_fields=['estado'])

    def pagina(self, url=DIAGRAMA):
        r = self.abre(url)
        return r, r.content.decode()

    def seccion(self, r, nombre):
        return next(s for s in r.context['diagramas'] if s['nombre'] == nombre)

    def fila(self, r, enlace, seccion='Sede central'):
        return next(e for e in self.seccion(r, seccion)['filas'] if e['pk'] == enlace.pk)

    def trazo(self, html, enlace):
        """La etiqueta <a> del cable de un enlace en el dibujo (la del cable o la de su fila en un racimo)."""
        return re.search(rf'<a href="{re.escape(enlace.get_absolute_url())}" tabindex="-1" class="inv-red-enlace '
                         rf'[^"]*"[^>]*>', html).group(0)

    def cajas(self, seccion):
        """{nombre: caja} de lo dibujado en una sección (también las filas de los racimos)."""
        salida = {c['nombre']: c for c in seccion['cajas']}
        salida.update({f['caja']['nombre']: f['caja'] for r in seccion['racimos'] for f in r['filas']})
        return salida


class LaPagina(ConRed):
    def test_cada_maquina_puerto_y_enlace_enlaza_a_su_ficha(self):
        r, html = self.pagina()
        enlaces = enlaces_de(svg(html))
        maquinas = {e.equipo_a for e in Enlace.objects.all()} | {e.equipo_b for e in Enlace.objects.all()}
        for m in maquinas:
            self.assertIn(m.get_absolute_url(), enlaces, m.nombre)
        for p in PuertoRed.objects.filter(maquina__in=maquinas).exclude(pk=self.d.puerto_esxi.pk):
            self.assertIn(p.get_absolute_url(), enlaces, str(p))
        for e in Enlace.objects.all():
            self.assertIn(e.get_absolute_url(), enlaces, str(e))
            self.assertIn(e.get_absolute_url(), enlaces_de(html.split('La misma red como lista', 1)[1]))
        # cada caja, con su clave; cada cable, entre dos cajas que existen
        claves = set(re.findall(r'data-clave="(m[0-9]+)"', html))
        self.assertEqual(claves, {f'm{m.pk}' for m in maquinas})
        for a, b in re.findall(r'data-a="([^"]+)" data-b="([^"]+)"', html):
            self.assertLessEqual({a, b}, claves)
        self.assertEqual(r.context['n_enlaces'], Enlace.objects.count())
        self.assertEqual(r.context['n_equipos'], len(maquinas))

    def test_las_velocidades_en_las_etiquetas_y_su_grosor(self):
        _, html = self.pagina()
        dibujo = svg(html)
        self.assertIn('class="inv-red-vel">10G</text>', dibujo)
        self.assertIn('class="inv-red-vel">1G</text>', dibujo)
        self.assertIn('inv-v-10g inv-m-fibra', self.trazo(html, self.diez))
        self.assertIn('inv-v-1g inv-m-cobre', self.trazo(html, self.uno))
        # el title dice los dos puertos con su velocidad, el medio, el origen y cuándo se vio
        r, _ = self.pagina()
        self.assertEqual(self.fila(r, self.diez)['titulo'],
                         'sw-core · Te1/1/1 (10G) ↔ sw-planta1 · Te1/1/1 (10G) · Fibra · LLDP/CDP · visto hace 5 min')

    def test_el_uplink_lento_se_destaca_y_sale_en_el_aviso(self):
        r, html = self.pagina()
        self.assertIn('inv-lento', self.trazo(html, self.lento))
        self.assertIn('inv-v-lenta', self.trazo(html, self.lento))
        self.assertEqual([e['pk'] for e in r.context['lentos']], [self.lento.pk, self.a_mano.pk])
        aviso = html.split('id="uplinks-lentos"', 1)[1].split('</div>\n', 2)[1]
        self.assertIn(self.lento.get_absolute_url(), aviso)
        self.assertEqual(r.context['n_lentos'], 2)

    def test_a_un_hipervisor_no_es_uplink_salvo_con_es_enlace_a_mano(self):
        r, html = self.pagina()
        al_hipervisor = self.fila(r, self.al_hipervisor)
        self.assertEqual((al_hipervisor['uplink'], al_hipervisor['lento'], al_hipervisor['velocidad']),
                         (False, False, '100M'))
        self.assertNotIn('inv-lento', self.trazo(html, self.al_hipervisor))
        # su puerto deshabilitado: trazo tenue
        self.assertIn('inv-caido', self.trazo(html, self.al_hipervisor))
        self.assertIn('Gi1/0/10: deshabilitado', al_hipervisor['titulo'])
        a_mano = self.fila(r, self.a_mano)
        self.assertEqual((a_mano['uplink'], a_mano['lento']), (True, True))
        self.assertIn('inv-lento', self.trazo(html, self.a_mano))

    def test_velocidades_distintas_en_el_title_y_en_la_lista_sin_destacarlas(self):
        r, html = self.pagina()
        fila = self.fila(r, self.distintas)
        self.assertEqual((fila['mbps'], fila['velocidad'], fila['velocidades']), (1000, '1G', '10G / 1G'))
        self.assertIn('las dos puntas dicen velocidades distintas', fila['titulo'])
        self.assertNotIn('inv-lento', self.trazo(html, self.distintas))
        lista = html.split('La misma red como lista', 1)[1]
        self.assertIn('>10G / 1G</a>', lista)

    def test_un_enlace_sin_puertos_no_tiene_velocidad(self):
        self.assertEqual(diagrama.velocidad_enlace(self.entre_sedes), (None, False))
        r, html = self.pagina()
        fila = self.fila(r, self.entre_sedes)
        self.assertEqual((fila['velocidad'], fila['puerto_a'], fila['puerto_b']), ('', None, None))
        self.assertIn('inv-v-nd', self.trazo(html, self.entre_sedes))
        self.assertTrue(fila['uplink'])          # entre equipos de red, pero sin velocidad no es lento
        self.assertFalse(fila['lento'])

    def test_un_enlace_entre_sedes_sale_en_las_dos_con_el_otro_extremo_atenuado(self):
        r, html = self.pagina()
        central, norte = self.seccion(r, 'Sede central'), self.seccion(r, 'Sede norte')
        for s in (central, norte):
            self.assertIn(self.entre_sedes.pk, [e['pk'] for e in s['filas']])
        self.assertTrue(self.cajas(central)['sw-norte']['fuera'])
        self.assertEqual(self.cajas(central)['sw-norte']['otra'], 'Otra sede: Sede norte')
        self.assertFalse(self.cajas(central)['fw01']['fuera'])
        self.assertTrue(self.cajas(norte)['fw01']['fuera'])
        self.assertFalse(self.cajas(norte)['sw-norte']['fuera'])
        self.assertIn(f'class="inv-caja inv-red-nodo inv-fuera" data-clave="m{self.sw_norte.pk}"', html)
        # y cuenta una vez en las cifras
        self.assertEqual(r.context['n_enlaces'], Enlace.objects.count())

    def test_los_recuadros_de_las_ubicaciones_uno_dentro_de_otro(self):
        r, html = self.pagina()
        central = self.seccion(r, 'Sede central')
        recuadros = {g['nombre']: g for g in central['recuadros']}
        self.assertEqual({n: g['ruta'] for n, g in recuadros.items()},
                         {'CPD': 'Sede central › CPD', 'Planta 1': 'Sede central › Planta 1',
                          'Rack 2': 'Sede central › Planta 1 › Rack 2'})
        self.assertEqual((recuadros['Planta 1']['nivel'], recuadros['Rack 2']['nivel']), (0, 1))

        def dentro(caja, recuadro):
            x, y, ancho, alto = (float(caja[k]) for k in ('x', 'y', 'ancho', 'alto'))
            rx, ry, rancho, ralto = (float(recuadro[k]) for k in ('x', 'y', 'ancho', 'alto'))
            return rx <= x and x + ancho <= rx + rancho and ry <= y and y + alto <= ry + ralto
        cajas = self.cajas(central)
        self.assertTrue(dentro(cajas['sw-core'], recuadros['CPD']))
        self.assertTrue(dentro(cajas['sw-planta1'], recuadros['Rack 2']))
        self.assertTrue(dentro(recuadros['Rack 2'], recuadros['Planta 1']))
        self.assertTrue(dentro(cajas['ap-planta1-2'], recuadros['Planta 1']))
        self.assertFalse(dentro(cajas['sw-norte'], recuadros['CPD']))      # el de otra sede, fuera de todos
        self.assertIn(reverse('ubicaciones:ubicacion', args=[self.rack2.pk]), enlaces_de(svg(html)))
        # en la otra sede, el que no tiene ubicación va en «Sin ubicación», aunque no la tenga ninguno
        self.assertEqual({g['nombre']: g['ruta'] for g in self.seccion(r, 'Sede norte')['recuadros']},
                         {'Sin ubicación': 'Sede norte'})
        Maquina.objects.filter(pk=self.sw_norte.pk).update(ubicacion=self.planta_baja)
        otro = self.maquina('sw-norte2', 'Switch', sede=self.norte)
        Enlace.objects.create(equipo_a=self.sw_norte, equipo_b=otro)
        r, _ = self.pagina()
        self.assertEqual({g['nombre']: g['ruta'] for g in self.seccion(r, 'Sede norte')['recuadros']},
                         {'Planta baja': 'Sede norte › Planta baja', 'Sin ubicación': 'Sede norte'})

    def test_las_hojas_de_un_switch_en_una_lista_bajo_el(self):
        r, html = self.pagina()
        racimo, = self.seccion(r, 'Sede central')['racimos']
        self.assertEqual([f['caja']['nombre'] for f in racimo['filas']],
                         ['ap-planta1-1', 'ap-planta1-2', 'ap-planta1-3'])
        fila = racimo['filas'][0]
        self.assertEqual([p['texto'] for p in fila['puertos']], ['Gi1/0/1', 'eth0'])
        self.assertEqual(fila['enlace']['velocidad'], '1G')
        self.assertIn(f'class="inv-caja inv-maquina inv-red-nodo" data-clave="m{self.aps[0].pk}"', html)

    def test_el_title_de_cada_caja(self):
        r, _ = self.pagina()
        core = self.cajas(self.seccion(r, 'Sede central'))['sw-core']
        self.assertEqual(core['titulo'].split('\n'), [
            'sw-core', 'Switch · Activa', 'Sede: Sede central', 'Ubicación: CPD', '4 puertos, 3 conectados',
            f'Modelo: {self.d.modelo_pc.fabricante} {self.d.modelo_pc.nombre}'])
        self.assertEqual(core['linea3'], '4 puertos · 3 conectados')

    def test_la_leyenda_con_los_estados_de_sus_maquinas(self):
        r, html = self.pagina()
        leyenda = {l['texto']: l['n'] for l in self.seccion(r, 'Sede central')['leyenda']}
        self.assertEqual(leyenda, {'Activa': 8, 'Apagada': 1})
        for texto in ('menos de 1G', '40G o más', 'sin velocidad', 'Fibra', 'Inalámbrica', 'uplink a 100 Mb/s o menos',
                      'puerto desconectado o deshabilitado', 'atenuado: de otra sede'):
            self.assertIn(texto, html)
        s = self.seccion(r, 'Sede central')
        self.assertIn('sw-core y 9 equipos más unidos por 10 enlaces; 2 uplinks a 100 Mb/s o menos', s['texto'])

    def test_se_vuelve_a_leer_sola_y_dice_cuando_se_vio_cada_enlace(self):
        r, html = self.pagina()
        self.assertIn(f'hx-get="{DIAGRAMA}" hx-trigger="every {diagrama.REFRESCO}s" hx-select="#diagrama-vivo"', html)
        self.assertIn('conexiones/diagrama.js', html)
        self.assertIn('El último enlace visto por LLDP/CDP, hace 5 min.', html)
        self.assertEqual(self.fila(r, self.diez)['visto'], 'hace 5 min')
        self.assertEqual(self.fila(r, self.uno)['visto'], '')          # a mano: no se ve

    def test_los_equipos_de_red_sin_enlaces_en_su_tarjeta(self):
        suelto = self.maquina('sw-suelto', 'Switch', sede=self.norte)
        PuertoRed.objects.create(maquina=suelto, puerto='Gi1/0/1')
        PuertoRed.objects.create(maquina=suelto, puerto='Gi1/0/2')
        r, html = self.pagina()
        self.assertEqual([(m['nombre'], m['sede'], m['puertos']) for m in r.context['sin_enlaces']],
                         [('sw-suelto', 'Sede norte', 2)])
        tarjeta = html.split('id="sin-enlaces"', 1)[1]
        self.assertIn(suelto.get_absolute_url(), tarjeta)
        self.assertIn(reverse('conexiones:enlace_lista') + f'?maquina={suelto.pk}', tarjeta)
        self.assertNotIn(self.d.pc.nombre, tarjeta)         # un PC sin enlaces, no

    def test_las_retiradas_no_se_dibujan_y_la_cifra_lo_cuenta(self):
        self.retira(self.planta2)
        r, html = self.pagina()
        self.assertEqual(r.context['retirados'], 1 + len(self.aps))
        self.assertIn('enlaces con máquinas retiradas, sin dibujar', html)
        self.assertNotIn(f'data-clave="m{self.planta2.pk}"', html)
        self.assertNotIn(self.lento.pk, [e['pk'] for s in r.context['diagramas'] for e in s['filas']])
        self.assertNotIn('sw-planta2', [m['nombre'] for m in r.context['sin_enlaces']])
        # los puntos de acceso que solo tenían enlace con ella no salen (no son extremo de nada que se dibuje)...
        self.assertNotIn(f'data-clave="m{self.aps[0].pk}"', html)
        # ...y, como son equipos de red, salen entre los que no tienen enlaces
        self.assertIn('ap-planta1-1', [m['nombre'] for m in r.context['sin_enlaces']])


class SedeCalculada(ConRed):
    """La sede de cada máquina, por los cuatro pasos de b-maq: la suya; la de su ubicación; la de su
    anfitrión; la de la ubicación de su anfitrión. Sin ninguna, «Sin sede», al final."""

    def setUp(self):
        super().setUp()
        self.almacen = self.maquina('sw-almacen', 'Switch', ubicacion=self.planta_baja)          # 2: su ubicación
        self.virtual = self.maquina('srv-virtual1', 'Servidor', tipo='virtual', host=self.esxi)  # 3: su anfitrión
        self.pve = self.maquina('pve-norte', 'Hipervisor', ubicacion=self.planta_baja)
        self.virtual2 = self.maquina('srv-virtual2', 'Servidor', tipo='virtual', host=self.pve)  # 4: la de su ubicación
        self.operador = self.maquina('rt-operador', 'Router')                                     # ninguna
        for a, b in ((self.almacen, self.sw_norte), (self.virtual, self.esxi), (self.pve, self.sw_norte),
                     (self.virtual2, self.pve), (self.operador, self.fw)):
            Enlace.objects.create(equipo_a=a, equipo_b=b, medio='virtual' if a.tipo == 'virtual' else '')
        self.esperada = {self.almacen: self.norte.pk, self.virtual: self.d.sede.pk, self.pve: self.norte.pk,
                         self.virtual2: self.norte.pk, self.operador: None, self.core: self.d.sede.pk}

    def test_cada_una_en_la_seccion_que_le_toca(self):
        r, _ = self.pagina()
        self.assertEqual([s['nombre'] for s in r.context['diagramas']], ['Sede central', 'Sede norte', 'Sin sede'])
        de = {s['nombre']: {n for n, c in self.cajas(s).items() if not c['fuera']} for s in r.context['diagramas']}
        self.assertLessEqual({'sw-almacen', 'pve-norte', 'srv-virtual2', 'sw-norte'}, de['Sede norte'])
        self.assertIn('srv-virtual1', de['Sede central'])
        self.assertEqual(de['Sin sede'], {'rt-operador'})
        # la virtual va en el recuadro de su anfitrión (el CPD)
        central = self.seccion(r, 'Sede central')
        cpd = next(g for g in central['recuadros'] if g['nombre'] == 'CPD')
        caja = self.cajas(central)['srv-virtual1']
        self.assertLessEqual(float(cpd['x']), float(caja['x']))
        self.assertLessEqual(float(caja['y']) + float(caja['alto']), float(cpd['y']) + float(cpd['alto']))

    def test_sede_de_con_y_sin_la_anotacion(self):
        anotadas = {m.pk: m for m in diagrama.maquinas().filter(pk__in=[m.pk for m in self.esperada])}
        for m, sede in self.esperada.items():
            with self.subTest(maquina=m.nombre):
                self.assertEqual(diagrama.sede_de(anotadas[m.pk]), sede)
                self.assertEqual(diagrama.sede_de(Maquina.objects.get(pk=m.pk)), sede)      # una suelta

    @skipUnless(hasattr(Maquina.objects, 'con_sede'), 'Maquina.objects.con_sede() lo pone b-maq')
    def test_dice_lo_mismo_que_la_de_b_maq(self):
        de_b_maq = dict(Maquina.objects.con_sede().filter(pk__in=[m.pk for m in self.esperada])
                        .values_list('pk', 'sede_calculada'))
        for m in self.esperada:
            self.assertEqual(diagrama.sede_de(Maquina.objects.get(pk=m.pk)), de_b_maq[m.pk], m.nombre)


class Permisos(ConRed):
    def test_solo_lectura_la_abre_y_sin_grupo_no(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r, html = self.pagina()
        self.assertTrue(r.context['diagramas'])
        self.client.force_login(get_user_model().objects.create_user('nadie', '', None))
        self.abre(DIAGRAMA, 403)

    def test_sin_ver_los_puertos_van_sin_enlace(self):
        usuario = get_user_model().objects.create_user('solo.enlaces', '', None)
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=('view_enlace', 'view_maquina')))
        self.client.force_login(usuario)
        r, html = self.pagina()
        dibujo = svg(html)
        enlaces = enlaces_de(dibujo)
        self.assertFalse([u for u in enlaces if '/puertos/' in u])
        self.assertIn('>Te1/1/1</text>', dibujo)                 # el nombre del puerto sigue, como texto
        self.assertIn(self.core.get_absolute_url(), enlaces)
        self.assertIn(self.diez.get_absolute_url(), enlaces)
        # sin ver las ubicaciones, los recuadros sin enlace
        self.assertFalse([u for u in enlaces if '/ubicaciones/' in u])

    def test_sin_ver_las_maquinas_las_cajas_sin_enlace(self):
        usuario = get_user_model().objects.create_user('solo.cables', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_enlace'))
        self.client.force_login(usuario)
        _, html = self.pagina()
        self.assertNotIn(self.core.get_absolute_url(), enlaces_de(svg(html)))
        self.assertIn(f'<g class="inv-caja inv-red-nodo" data-clave="m{self.core.pk}"', html)

    def test_el_menu(self):
        conexiones = next(opciones for titulo, _, opciones in MENU if titulo == 'Conexiones')
        self.assertEqual(conexiones[-1], ('Diagrama de la red', 'conexiones:diagrama', '', 'ti-topology-complex',
                                          'conexiones.view_enlace', 'conexiones.diagrama'))
        r = self.abre(DIAGRAMA)
        self.assertEqual(r.context['menu_url_activa'], DIAGRAMA)
        self.assertEqual(r.context['titulo'], 'Diagrama de la red')


class SinEnlaces(PruebaWeb):
    def test_el_estado_vacio_y_sus_botones(self):
        r = self.abre(DIAGRAMA)
        html = r.content.decode()
        self.assertEqual(r.context['diagramas'], [])
        self.assertIn('Todavía no hay ningún enlace entre equipos', html)
        self.assertIn('se importan con la plantilla «Enlaces»', html)
        self.assertIn(f'href="{reverse("conexiones:enlace_nuevo")}"', html)
        self.assertIn(reverse('importacion:inicio') + '?plantilla=enlaces', html)
        # «Solo lectura»: ni añadir ni importar
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        html = self.abre(DIAGRAMA).content.decode()
        self.assertNotIn(f'href="{reverse("conexiones:enlace_nuevo")}"', html)
        self.assertNotIn('?plantilla=enlaces', html)
        self.assertIn('Todavía no hay ningún enlace entre equipos', html)


class ConFiltros(ConRed):
    """Las ayudas de las pruebas de los filtros: lo que entra (sin atenuar) y lo atenuado, con su motivo."""

    def entran(self, r):
        return {n for s in r.context['diagramas'] for n, c in self.cajas(s).items() if not c['fuera']}

    def atenuados(self, r):
        return {n: c['otra'] for s in r.context['diagramas'] for n, c in self.cajas(s).items() if c['fuera']}

    def dibujados(self, r):
        return {e['pk'] for s in r.context['diagramas'] for e in s['filas']}

    def secciones(self, r):
        return [s['nombre'] for s in r.context['diagramas']]

    def virtual(self):
        """Una máquina virtual sin sede ni ubicación, alojada en esxi01 (Sede central, CPD), con su enlace."""
        vm = self.maquina('srv-virtual1', 'Servidor', tipo='virtual', host=self.esxi)
        Enlace.objects.create(equipo_a=vm, equipo_b=self.esxi, medio='virtual')
        return vm


class PorSede(ConFiltros):
    def test_una_sola_seccion_y_los_de_otra_sede_atenuados_con_su_motivo(self):
        r, html = self.pagina(f'{DIAGRAMA}?sede={self.norte.pk}')
        self.assertEqual(self.secciones(r), ['Sede norte'])
        self.assertEqual(self.entran(r), {'sw-norte'})
        self.assertEqual(self.atenuados(r), {'fw01': 'Otra sede: Sede central'})
        self.assertEqual(self.dibujados(r), {self.entre_sedes.pk})
        self.assertEqual((r.context['n_equipos'], r.context['n_enlaces']), (1, 1))
        self.assertIn('atenuado: de otra sede', html)
        self.assertIn('(otra sede: Sede central)', html.split('La misma red como lista', 1)[1])
        # se vuelve a leer sola con el mismo filtro
        self.assertIn(f'hx-get="{DIAGRAMA}?sede={self.norte.pk}" hx-trigger="every', html)
        # al filtrar con htmx, el «Quitar filtros» llega fuera de banda (el formulario no se cambia entero)
        self.assertIn('hx-select-oob="#diagrama-acciones"', html)
        acciones = re.search(r'<div class="inv-filtro inv-filtro-acciones" id="diagrama-acciones">(.*?)</div>', html,
                             re.S).group(1)
        self.assertIn(f'<a href="{DIAGRAMA}" class="btn btn-link px-0">Quitar filtros</a>', acciones)
        _, sin_filtro = self.pagina()
        self.assertIn('id="diagrama-acciones"', sin_filtro)
        self.assertNotIn('Quitar filtros', sin_filtro)
        r, _ = self.pagina(f'{DIAGRAMA}?sede={self.d.sede.pk}')
        self.assertEqual(self.secciones(r), ['Sede central'])
        self.assertEqual(self.atenuados(r), {'sw-norte': 'Otra sede: Sede norte'})
        self.assertNotIn('sw-norte', self.entran(r))

    def test_una_virtual_sin_sede_alojada_en_un_host_de_la_sede_entra(self):
        vm = self.virtual()             # el tercer paso de la sede calculada: la de su anfitrión
        r, _ = self.pagina(f'{DIAGRAMA}?sede={self.d.sede.pk}')
        self.assertIn(vm.nombre, self.entran(r))
        r, _ = self.pagina(f'{DIAGRAMA}?sede={self.norte.pk}')
        self.assertNotIn(vm.nombre, set(self.entran(r)) | set(self.atenuados(r)))

    def test_los_equipos_de_red_sin_enlaces_de_esa_sede(self):
        self.maquina('sw-suelto-norte', 'Switch', sede=self.norte)
        self.maquina('sw-suelto-central', 'Switch', ubicacion=self.planta1)        # su sede, la de su ubicación
        r, _ = self.pagina(f'{DIAGRAMA}?sede={self.d.sede.pk}')
        self.assertEqual([m['nombre'] for m in r.context['sin_enlaces']], ['sw-suelto-central'])
        r, _ = self.pagina(f'{DIAGRAMA}?sede={self.norte.pk}')
        self.assertEqual([m['nombre'] for m in r.context['sin_enlaces']], ['sw-suelto-norte'])

    def test_una_sede_sin_enlaces_lo_dice(self):
        vacia = Sede.objects.create(nombre='Sede vacía')
        r, html = self.pagina(f'{DIAGRAMA}?sede={vacia.pk}')
        self.assertEqual(r.context['diagramas'], [])
        self.assertIn('Ningún enlace con estos filtros.', html)
        self.assertNotIn('Todavía no hay ningún enlace', html)


class PorUbicacion(ConFiltros):
    def test_lo_de_una_ubicacion_y_lo_que_tiene_dentro(self):
        r, html = self.pagina(f'{DIAGRAMA}?ubicacion={self.planta1.pk}')
        self.assertEqual(self.secciones(r), ['Sede central'])
        self.assertEqual(self.entran(r), {'sw-planta1', 'sw-planta2', 'ap-planta1', 'ap-planta1-1', 'ap-planta1-2',
                                          'ap-planta1-3'})          # sw-planta1, en Rack 2, dentro de Planta 1
        self.assertEqual(self.atenuados(r), {'sw-core': 'Fuera de Planta 1', 'esxi01': 'Fuera de Planta 1'})
        self.assertNotIn(self.al_hipervisor.pk, self.dibujados(r))     # entre dos atenuados
        self.assertIn('atenuado: fuera de Planta 1', html)
        r, _ = self.pagina(f'{DIAGRAMA}?ubicacion={self.rack2.pk}')
        self.assertEqual(self.entran(r), {'sw-planta1'})

    def test_una_virtual_sin_ubicacion_va_con_la_de_su_anfitrion(self):
        vm = self.virtual()
        r, _ = self.pagina(f'{DIAGRAMA}?ubicacion={self.d.cpd.pk}')
        self.assertLessEqual({vm.nombre, 'esxi01', 'sw-core', 'fw01'}, self.entran(r))


class PorSegmento(ConFiltros):
    """El segmento 10.30.20.0/23 (VLAN 20, Sede central): sw-planta1 por su IP; ap-planta1 por una IP de su
    subsegmento; sw-planta2 por su VLAN de acceso; sw-core y esxi01 (el de los datos de las pruebas, con su troncal
    1, 10 y 20) por la VLAN permitida en un troncal. fw01 tiene una IP del segmento, pero en otro VRF; sw-norte, un
    puerto en la VLAN 20 de otra sede."""

    def setUp(self):
        super().setUp()
        d = self.d
        self.puestos = Segmento.objects.create(red=red('10.30.20.0/23'), descripcion='Puestos de trabajo', vlan=20,
                                               sede=d.sede)
        Segmento.objects.create(red=red('10.30.21.0/24'), descripcion='Planta 1')
        DireccionIP.objects.create(direccion=inet('10.30.20.2/23'), maquina=self.planta)
        DireccionIP.objects.create(direccion=inet('10.30.21.5/24'), maquina=self.ap)
        DireccionIP.objects.create(direccion=inet('10.30.20.9/23'), maquina=self.fw, vrf=d.vrf)
        PuertoRed.objects.filter(maquina=self.planta2, puerto='Gi1/0/48').update(vlan_acceso=20)
        PuertoRed.objects.filter(maquina=self.core, puerto='Te1/1/1').update(modo='troncal',
                                                                         vlans_permitidas=[1, 20, 30])
        PuertoRed.objects.create(maquina=self.sw_norte, puerto='Gi0/1', vlan_acceso=20)
        self.url = f'{DIAGRAMA}?segmento={self.puestos.pk}'

    def test_por_sus_ips_y_su_vlan_y_solo_las_de_su_sede(self):
        r, html = self.pagina(self.url)
        self.assertEqual(self.secciones(r), ['Sede central'])
        self.assertEqual(self.entran(r), {'sw-planta1', 'ap-planta1', 'sw-planta2', 'sw-core', 'esxi01'})
        self.assertEqual(self.atenuados(r), {'fw01': 'Fuera del segmento', 'ap-planta1-1': 'Fuera del segmento',
                                             'ap-planta1-2': 'Fuera del segmento',
                                             'ap-planta1-3': 'Fuera del segmento'})
        # la VLAN 20 de otra sede no es la de esta: sw-norte no sale (su enlace, con fw01, es entre dos que no entran)
        self.assertNotIn(self.entre_sedes.pk, self.dibujados(r))
        self.assertIn('atenuado: fuera del segmento', html)
        # sin sede, el segmento es de todas: sw-norte entra, en la suya
        Segmento.objects.filter(pk=self.puestos.pk).update(sede=None)
        r, _ = self.pagina(self.url)
        self.assertEqual(self.secciones(r), ['Sede central', 'Sede norte'])
        self.assertIn('sw-norte', self.entran(r))

    def test_sus_ips_en_su_vrf_y_con_las_de_sus_subsegmentos(self):
        self.assertEqual(diagrama.del_segmento(Segmento.objects.get(pk=self.puestos.pk)),
                         {self.planta.pk, self.ap.pk, self.planta2.pk, self.core.pk, self.esxi.pk, self.sw_norte.pk})
        # sin VLAN, solo por sus IPs
        Segmento.objects.filter(pk=self.puestos.pk).update(vlan=None)
        self.assertEqual(diagrama.del_segmento(Segmento.objects.get(pk=self.puestos.pk)), {self.planta.pk, self.ap.pk})
        # el mismo segmento en el VRF de fw01: solo ella
        en_el_vrf = Segmento.objects.create(red=red('10.30.20.0/23'), vrf=self.d.vrf)
        self.assertEqual(diagrama.del_segmento(en_el_vrf), {self.fw.pk})

    def test_sede_y_segmento_a_la_vez(self):
        Segmento.objects.filter(pk=self.puestos.pk).update(sede=None)
        r, _ = self.pagina(f'{self.url}&sede={self.norte.pk}')
        self.assertEqual(self.secciones(r), ['Sede norte'])
        self.assertEqual(self.entran(r), {'sw-norte'})
        self.assertEqual(self.atenuados(r), {'fw01': 'Otra sede: Sede central'})
        r, _ = self.pagina(f'{DIAGRAMA}?sede={self.norte.pk}')
        self.assertEqual(self.entran(r), {'sw-norte'})
        r, _ = self.pagina(f'{self.url}&sede={self.d.sede.pk}')
        self.assertEqual(self.entran(r), {'sw-planta1', 'ap-planta1', 'sw-planta2', 'sw-core', 'esxi01'})

    def test_los_equipos_de_red_sin_enlaces_del_segmento(self):
        dentro = self.maquina('sw-suelto-vlan20', 'Switch', sede=self.d.sede)
        PuertoRed.objects.create(maquina=dentro, puerto='Gi1/0/1', modo='troncal', vlans_permitidas=[20])
        self.maquina('sw-suelto-otro', 'Switch', sede=self.d.sede)
        fuera = self.maquina('sw-suelto-norte', 'Switch', sede=self.norte)
        PuertoRed.objects.create(maquina=fuera, puerto='Gi1/0/1', vlan_acceso=20)
        r, _ = self.pagina(self.url)
        self.assertEqual([m['nombre'] for m in r.context['sin_enlaces']], ['sw-suelto-vlan20'])

    def test_el_desplegable_de_los_segmentos(self):
        _, html = self.pagina(self.url)
        self.assertIn(f'<option value="{self.puestos.pk}" selected>10.30.20.0/23 · Puestos de trabajo (VLAN 20)'
                      f'</option>', html)
        self.assertEqual(diagrama.texto_segmento(Segmento(red=red('10.20.0.0/23'), vrf=self.d.vrf)),
                         '10.20.0.0/23 · VRF Gestión')


class Alrededor(ConFiltros):
    def test_a_un_salto_y_a_dos_con_la_raiz_arriba(self):
        r, html = self.pagina(f'{DIAGRAMA}?maquina={self.planta.pk}&saltos=1')
        self.assertEqual(self.secciones(r), ['Alrededor de sw-planta1'])
        self.assertEqual(self.entran(r), {'sw-planta1', 'sw-core', 'esxi01', 'ap-planta1'})
        self.assertEqual(self.atenuados(r), {'fw01': 'A más de 1 salto', 'sw-planta2': 'A más de 1 salto'})
        # un enlace entre dos atenuados no se dibuja
        self.assertNotIn(self.entre_sedes.pk, self.dibujados(r))
        self.assertFalse(self.dibujados(r) & {e.pk for e in self.de_los_aps})
        seccion, = r.context['diagramas']
        self.assertIn(f'm{self.planta.pk}', seccion['raices'])
        cajas = self.cajas(seccion)
        self.assertEqual([n for n, c in cajas.items() if c['actual']], ['sw-planta1'])
        self.assertEqual(float(cajas['sw-planta1']['y']), min(float(c['y']) for c in cajas.values()))
        self.assertIn(f'inv-red-nodo inv-actual" data-clave="m{self.planta.pk}"', html)
        self.assertIn('Alrededor de sw-planta1', html)
        # dos saltos, los de por defecto
        r, _ = self.pagina(f'{DIAGRAMA}?maquina={self.planta.pk}')
        self.assertEqual(self.entran(r), {'sw-planta1', 'sw-core', 'esxi01', 'ap-planta1', 'fw01', 'sw-planta2'})
        self.assertEqual(set(self.atenuados(r).values()), {'A más de 2 saltos'})
        self.assertEqual(set(self.atenuados(r)), {'sw-norte', 'ap-planta1-1', 'ap-planta1-2', 'ap-planta1-3'})
        self.assertIn(f'm{self.planta.pk}', r.context['diagramas'][0]['raices'])

    def test_sin_la_lista_de_los_sueltos_y_con_su_enlace_para_quitarlo(self):
        self.maquina('sw-suelto', 'Switch', sede=self.d.sede)
        r, html = self.pagina(f'{DIAGRAMA}?maquina={self.planta.pk}&sede={self.d.sede.pk}')
        self.assertEqual(r.context['sin_enlaces'], [])
        self.assertNotIn('id="sin-enlaces"', html)
        quitar = f'{DIAGRAMA}?sede={self.d.sede.pk}'
        self.assertEqual(r.context['alrededor']['quitar'], quitar)
        self.assertIn(f'<a href="{quitar}" class="btn btn-link px-0 text-nowrap"', html)
        self.assertIn(f'<input type="hidden" name="maquina" value="{self.planta.pk}"', html)
        # con la sede, sw-norte (a dos saltos) va atenuado por ser de otra
        self.assertEqual(self.atenuados(r)['sw-norte'], 'Otra sede: Sede norte')

    def test_una_maquina_sin_enlaces(self):
        r, html = self.pagina(f'{DIAGRAMA}?maquina={self.d.pc.pk}')
        self.assertEqual(r.context['diagramas'], [])
        self.assertIn(f'{self.d.pc.nombre} no tiene ningún enlace que dibujar.', html)


class FiltrosQueNoValen(ConFiltros):
    def test_el_error_arriba_y_el_diagrama_sin_ese_filtro(self):
        r, html = self.pagina(f'{DIAGRAMA}?sede=999999&ubicacion=x&segmento=999999&maquina=999999&saltos=9')
        self.assertEqual(len(r.context['errores_filtro']), 5)
        self.assertIn('La sede pedida no existe o está retirada. El diagrama sale sin ese filtro.',
                      r.context['errores_filtro'])
        self.assertIn('id="errores-filtro"', html)
        self.assertEqual(self.secciones(r), ['Sede central', 'Sede norte'])
        self.assertEqual(self.atenuados(r), {'sw-norte': 'Otra sede: Sede norte', 'fw01': 'Otra sede: Sede central'})
        self.assertIsNone(r.context['alrededor'])
        # el formulario enseña lo que vale: ninguna sede elegida
        self.assertNotIn('selected>Sede', html)

    def test_los_que_valen_se_aplican(self):
        r, _ = self.pagina(f'{DIAGRAMA}?sede={self.norte.pk}&segmento=999999')
        self.assertEqual(r.context['errores_filtro'],
                         ['El segmento pedido no existe. El diagrama sale sin ese filtro.'])
        self.assertEqual(self.secciones(r), ['Sede norte'])
        # unos saltos que no valen: los de por defecto
        r, _ = self.pagina(f'{DIAGRAMA}?maquina={self.planta.pk}&saltos=0')
        self.assertEqual(r.context['errores_filtro'], ['Los saltos van de 1 a 4: salen los de 2.'])
        self.assertIn('fw01', self.entran(r))

    def test_una_sede_retirada_no_vale(self):
        Sede.objects.filter(pk=self.norte.pk).update(estado='retirada')
        r, _ = self.pagina(f'{DIAGRAMA}?sede={self.norte.pk}')
        self.assertEqual(len(r.context['errores_filtro']), 1)
        self.assertEqual(self.secciones(r), ['Sede central', 'Sede norte'])


class ConLasRetiradas(ConFiltros):
    def test_salen_y_su_title_lo_dice(self):
        self.retira(self.planta2)
        r, html = self.pagina(f'{DIAGRAMA}?retiradas=on')
        self.assertEqual(r.context['retirados'], 0)
        self.assertIn(f'data-clave="m{self.planta2.pk}"', html)
        self.assertIn(self.lento.pk, self.dibujados(r))
        caja = self.cajas(self.seccion(r, 'Sede central'))['sw-planta2']
        self.assertIn('Retirada (sale por «Con las retiradas»)', caja['titulo'].split('\n'))
        self.assertTrue(caja['retirada'])
        self.assertNotIn('Retirada', self.cajas(self.seccion(r, 'Sede central'))['sw-core']['titulo'])
        self.assertIn('name="retiradas" class="form-check-input" id="id_retiradas" checked', html)
        # sin la casilla, no, y alrededor de ella se dice por qué no hay nada
        r, html = self.pagina(f'{DIAGRAMA}?maquina={self.planta2.pk}')
        self.assertEqual(r.context['diagramas'], [])
        self.assertIn('sw-planta2 está retirada: sus enlaces salen con «Con las retiradas».', html)
        r, _ = self.pagina(f'{DIAGRAMA}?maquina={self.planta2.pk}&retiradas=on&saltos=1')
        self.assertEqual(self.entran(r), {'sw-planta2', 'sw-core', 'ap-planta1-1', 'ap-planta1-2', 'ap-planta1-3'})


class Pestana(ConRed):
    def pestanas(self, maquina):
        return {clave: (url, n) for clave, _, url, n in maquina.pestanas_extra()}

    def test_en_las_que_tienen_enlaces_y_sin_una_consulta_mas(self):
        suelto = self.maquina('sw-suelto', 'Switch', sede=self.d.sede)
        url = f'{DIAGRAMA}?maquina={self.planta.pk}'
        self.assertEqual(self.pestanas(self.planta)['diagrama'], (url, None))
        claves = [clave for clave, *_ in self.planta.pestanas_extra()]
        self.assertEqual(claves[claves.index('enlaces') + 1], 'diagrama')
        self.assertNotIn('diagrama', self.pestanas(suelto))             # un switch sin enlaces, no
        self.assertNotIn('diagrama', self.pestanas(self.d.pc))          # un PC sin enlaces, no
        # la misma cuenta de enlaces que la pestaña Enlaces: con ella o sin ella, las mismas consultas
        for m in (self.planta, suelto):
            m.categoria                                                  # ya leída, como en la ficha
        with CaptureQueriesContext(connection) as con:
            equipos.pestanas(self.planta)
        with CaptureQueriesContext(connection) as sin:
            equipos.pestanas(suelto)
        self.assertEqual(len(con), len(sin))
        # en la ficha, y lleva a la red alrededor de ella
        ficha = self.abre(self.planta.get_absolute_url())
        pestana = next(p for p in ficha.context['pestanas'] if p['clave'] == 'diagrama')
        self.assertEqual((pestana['url'], pestana['n'], pestana['texto']), (url, None, 'Diagrama'))
        self.assertContains(ficha, f'href="{url}"')
        r, _ = self.pagina(url)
        self.assertEqual([s['nombre'] for s in r.context['diagramas']], ['Alrededor de sw-planta1'])


# ------------------------------------------------------------------------------------- cientos de equipos
class Tope(ConRed):
    """Una sección con más de TOPE_NODOS equipos no se coloca: sale su aviso y su lista, abierta. Las demás, sí."""

    def test_la_seccion_grande_con_su_aviso_y_su_lista_y_la_otra_dibujada(self):
        with mock.patch('conexiones.diagrama.TOPE_NODOS', 3):
            r, html = self.pagina()
        central, norte = self.seccion(r, 'Sede central'), self.seccion(r, 'Sede norte')
        self.assertIn('equipos con enlaces en Sede central: demasiados para dibujarlos de una vez. Filtra por '
                      'segmento o mira alrededor de una máquina', central['demasiados'])
        self.assertRegex(central['demasiados'], r'^10 equipos con enlaces')
        self.assertEqual((central['cajas'], central['trazos'], central['racimos']), ([], [], []))
        self.assertNotIn(f'id="{central["id"]}-dibujo"', html)
        self.assertIn(central['demasiados'], html)
        # su lista, abierta, con todos sus enlaces
        self.assertIn(f'<details id="{central["id"]}-lista" class="inv-red-lista" open>', html)
        self.assertEqual(len(central['filas']), 10)
        self.assertIn(self.lento.get_absolute_url(), html)
        # la otra sección (sw-norte y, atenuado, fw01), dibujada
        self.assertFalse(norte['demasiados'])
        self.assertEqual({c['nombre'] for c in norte['cajas']}, {'sw-norte', 'fw01'})
        self.assertIn(f'id="{norte["id"]}-dibujo"', html)
        self.assertIn(f'<details id="{norte["id"]}-lista" class="inv-red-lista">', html)

    def test_alrededor_de_una_maquina_pide_menos_saltos(self):
        with mock.patch('conexiones.diagrama.TOPE_NODOS', 3):
            r, _ = self.pagina(f'{DIAGRAMA}?maquina={self.core.pk}&saltos=2')
        seccion = r.context['diagramas'][0]
        self.assertIn('equipos alrededor de sw-core: demasiados para dibujarlos de una vez. Mira menos saltos',
                      seccion['demasiados'])
        self.assertEqual(seccion['cajas'], [])

    def test_sin_pasar_del_tope_se_dibuja(self):
        r, _ = self.pagina()
        self.assertFalse(any(s['demasiados'] for s in r.context['diagramas']))


class MoverseEnElDibujo(ConRed):
    """Acercar, alejar, ajustar y buscar (diagrama.js): sus botones, el buscador con los nombres de cada sección, el
    script por src y los data-clave, data-a y data-b con los que resalta los vecinos."""

    def test_los_botones_y_el_buscador_de_cada_seccion(self):
        r, html = self.pagina()
        for s in r.context['diagramas']:
            dibujo = f'{s["id"]}-dibujo'
            with self.subTest(seccion=s['nombre']):
                self.assertIn(f'id="{dibujo}" role="region" tabindex="0" aria-label="{s["etiqueta"]}" data-inv-zoom>',
                              html)
                for accion, texto, icono in (('alejar', 'Alejar', 'ti-zoom-out'), ('acercar', 'Acercar', 'ti-zoom-in'),
                                             ('ajustar', 'Ajustar al ancho', 'ti-arrows-maximize'),
                                             ('real', 'Tamaño real', 'ti-zoom-reset')):
                    self.assertRegex(html, rf'<button type="button" class="btn btn-icon" data-inv-zoom="{accion}" '
                                           rf'aria-controls="{dibujo}" title="{texto}" aria-label="{texto}"><i class="ti '
                                           rf'{icono}"')
                self.assertIn(f'<input type="search" id="{s["id"]}-buscar" class="form-control" '
                              f'list="{s["id"]}-nombres" placeholder="Buscar en el diagrama"', html)
                self.assertIn(f'data-inv-buscar="{dibujo}"', html)
                # el datalist: los nombres de lo dibujado en la sección (también las filas de los racimos)
                lista = re.search(rf'<datalist id="{s["id"]}-nombres">(.*?)</datalist>', html, re.S).group(1)
                nombres = re.findall(r'<option value="([^"]+)" data-clave="m(\d+)">', lista)
                self.assertEqual({n for n, _ in nombres}, set(self.cajas(s)))
                self.assertEqual({int(pk) for _, pk in nombres}, {c['pk'] for c in self.cajas(s).values()})
        self.assertIn('Sede norte', [s['nombre'] for s in r.context['diagramas']])
        # sin JavaScript no salen: los enseña el script
        self.assertIn('<div class="inv-red-herramientas" data-inv-herramientas hidden>', html)

    def test_el_datalist_de_una_seccion_solo_sus_nombres(self):
        r, html = self.pagina()
        norte = self.seccion(r, 'Sede norte')
        lista = re.search(rf'<datalist id="{norte["id"]}-nombres">(.*?)</datalist>', html, re.S).group(1)
        self.assertEqual(re.findall(r'value="([^"]+)"', lista), ['fw01', 'sw-norte'])

    def test_el_script_va_por_src_y_ninguno_en_linea(self):
        from django.templatetags.static import static
        _, html = self.pagina()
        self.assertIn(f'<script src="{static("conexiones/diagrama.js")}" defer></script>', html)
        self.assertIn(f'<link rel="stylesheet" href="{static("conexiones/diagrama.css")}">', html)

        def en_linea(texto):
            return re.findall(r'<script(?![^>]*\bsrc=)[^>]*>.*?</script>', texto, re.S)
        # los de la plantilla base (el del tema) y ninguno más: los mismos que en cualquier otra página
        otra = self.abre(reverse('conexiones:enlace_lista')).content.decode()
        self.assertEqual(en_linea(html), en_linea(otra))
        self.assertNotRegex(html, r'\son[a-z]+="')          # ni manejadores en los atributos

    def test_cada_caja_con_su_clave_y_los_enlaces_entre_cajas_que_existen(self):
        _, html = self.pagina()
        dibujo = svg(html)
        cajas = re.findall(r'<(?:a|g)\b[^>]*class="inv-caja [^"]*"[^>]*>', dibujo)
        self.assertGreater(len(cajas), 10)
        claves = set()
        for c in cajas:
            clave = re.search(r'data-clave="(m\d+)"', c)
            self.assertIsNotNone(clave, c)
            claves.add(clave.group(1))
        unidos = re.findall(r'data-a="([^"]*)" data-b="([^"]*)"', dibujo)
        self.assertGreater(len(unidos), 10)
        for a, b in unidos:
            self.assertIn(a, claves)
            self.assertIn(b, claves)
        # cada cable tiene los suyos, y también la etiqueta de cada puerto (para atenuarla con él)
        self.assertEqual(len(re.findall(r'class="inv-red-enlace [^"]*" data-a=', dibujo)), 10 + 1)
        self.assertNotRegex(dibujo, r'class="inv-red-p"(?! data-a="m\d+" data-b="m\d+")')

    def test_los_estilos_de_impresion(self):
        from django.contrib.staticfiles import finders
        with open(finders.find('conexiones/diagrama.css'), encoding='utf-8') as f:
            css = f.read()
        impresion = css[css.index('@media print'):]
        self.assertIn('.inv-red-herramientas', impresion)
        self.assertIn('max-height: none', impresion)


class CientosDeEquipos(ConsultasFijas):
    """
    Que funcione con cientos de equipos: las consultas de la página no crecen con los equipos, en las
    cinco direcciones, y una sección de 300 switches de acceso y 600 hojas se dibuja en menos de 2 KB de HTML por caja.
    crea() da de alta switches de acceso con su IP en un segmento, colgados de un núcleo, con dos puntos de acceso y
    un puerto deshabilitado cada uno, con bulk_create y solo los campos que siguen en b-maq.
    """

    def setUp(self):
        super().setUp()
        d = self.d
        if not hasattr(Maquina, 'RETIRADOS'):           # para que «Con las retiradas» haga algo
            parche = mock.patch.object(Maquina, 'RETIRADOS', Q(estado='averiada'), create=True)
            parche.start()
            self.addCleanup(parche.stop)
        categorias = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.switch, self.ap = categorias['Switch'], categorias['Punto de acceso wifi']
        self.cpd = Ubicacion.objects.create(sede=d.sede, nombre='CPD de pruebas')
        self.aula = Ubicacion.objects.create(sede=d.sede, nombre='Aula 3')
        self.core = Maquina.objects.create(nombre='sw-nucleo', categoria=self.switch, sede=d.sede, ubicacion=self.cpd)
        self.segmento = Segmento.objects.create(red=red('10.77.0.0/16'), descripcion='Acceso', vlan=77, sede=d.sede)

    def crea(self, desde, cuantas):
        d = self.d
        switches = Maquina.objects.bulk_create([
            Maquina(nombre=f'sw-acceso-{n:04d}', categoria=self.switch, sede=d.sede, ubicacion=self.aula)
            for n in range(desde, desde + cuantas)])
        ips = DireccionIP.objects.bulk_create([
            DireccionIP(direccion=inet(f'10.77.{n // 250}.{n % 250 + 1}/16'), maquina=m)
            for n, m in enumerate(switches, desde)])
        for m, ip in zip(switches, ips):
            m.ip_principal = ip
        Maquina.objects.bulk_update(switches, ['ip_principal'])
        aps = Maquina.objects.bulk_create([
            Maquina(nombre=f'ap-{n:04d}-{i}', categoria=self.ap, sede=d.sede, ubicacion=self.aula)
            for n in range(desde, desde + cuantas) for i in (1, 2)])
        puertos, pares = [], []
        for n, m in enumerate(switches, desde):
            subida = PuertoRed(maquina=self.core, puerto=f'Gi{n // 48 + 1}/0/{n % 48 + 1}', velocidad=1000,
                               estado='conectado')
            suyos = [PuertoRed(maquina=m, puerto='Gi1/0/48', velocidad=1000, estado='conectado'),
                     PuertoRed(maquina=m, puerto='Gi1/0/1', velocidad=1000, estado='conectado'),
                     PuertoRed(maquina=m, puerto='Gi1/0/2', velocidad=1000, estado='conectado'),
                     PuertoRed(maquina=m, puerto='Gi1/0/3', estado='deshabilitado')]
            de_aps = [PuertoRed(maquina=ap, puerto='eth0', velocidad=1000, estado='conectado')
                      for ap in aps[2 * (n - desde):2 * (n - desde) + 2]]
            puertos += [subida, *suyos, *de_aps]
            pares += [(self.core, subida, m, suyos[0]), (m, suyos[1], de_aps[0].maquina, de_aps[0]),
                      (m, suyos[2], de_aps[1].maquina, de_aps[1])]
        PuertoRed.objects.bulk_create(puertos)
        Enlace.objects.bulk_create([Enlace(equipo_a=a, puerto_a=pa, equipo_b=b, puerto_b=pb, medio='cobre')
                                    for a, pa, b, pb in pares])

    def test_las_consultas_no_crecen_con_los_equipos(self):
        self.no_crecen([DIAGRAMA, f'{DIAGRAMA}?sede={self.d.sede.pk}', f'{DIAGRAMA}?segmento={self.segmento.pk}',
                        f'{DIAGRAMA}?maquina={self.core.pk}&saltos=2', f'{DIAGRAMA}?retiradas=on'], self.crea)

    def test_trescientos_switches_y_seiscientas_hojas_en_menos_de_2_kb_por_caja(self):
        self.crea(0, 300)
        r = self.abre(DIAGRAMA)
        html = r.content.decode()
        seccion = next(s for s in r.context['diagramas'] if s['nombre'] == self.d.sede.nombre)
        self.assertFalse(seccion['demasiados'])
        self.assertEqual(seccion['n_equipos'], 901)
        cajas = len(re.findall(r'class="inv-caja [^"]*" data-clave="m\d+"', html))
        self.assertEqual(cajas, 901)
        self.assertLess(len(html.encode()) / cajas, 2048, f'{len(html.encode()) // cajas} bytes por caja')
        # todos en la misma aula: sus switches van en bandas y el dibujo no es una tira (antes, 126.004 px de ancho y
        # 530 de alto); poco más ancho que el núcleo, con sus 300 puntas
        ancho, alto = float(seccion['ancho']), float(seccion['alto'])
        nucleo = float(next(c for c in seccion['cajas'] if c['nombre'] == 'sw-nucleo')['ancho'])
        self.assertLess(ancho, 1.5 * nucleo)
        self.assertLess(ancho, 4 * alto)
        aula = next(g for g in seccion['recuadros'] if g['nombre'] == 'Aula 3')
        self.assertLess(float(aula['ancho']), ancho)


class ConLosDatosDeEjemplo(TestCase):
    """
    Los puertos y enlaces de manage.py datos_de_ejemplo (conexiones/ejemplo.py): el diagrama tiene algo que enseñar
    en una instalación de prueba. Sin nucleo.pruebas.Datos: los datos de ejemplo solo se cargan en una base vacía.
    """

    @classmethod
    def setUpTestData(cls):
        cls.salida = io.StringIO()
        call_command('datos_de_ejemplo', stdout=cls.salida)
        cls.admin = get_user_model().objects.create_superuser('admin', '', None)

    def setUp(self):
        self.client.force_login(self.admin)

    def pagina(self):
        r = self.client.get(DIAGRAMA, secure=True)
        self.assertEqual(r.status_code, 200)
        return r, r.content.decode()

    def test_sus_puertos_y_enlaces_en_la_salida(self):
        self.assertIn(f'{PuertoRed.objects.count()} puertos y {Enlace.objects.count()} enlaces',
                      self.salida.getvalue())
        self.assertEqual(Enlace.objects.count(), len(ejemplo.ENLACES))
        self.assertNotIn('Puertos y enlaces de ejemplo: falta', self.salida.getvalue())
        self.assertFalse(PuertoRed.objects.filter(enlaces_a=None, enlaces_b=None, estado='conectado').exists())

    def test_el_nucleo_arriba_y_debajo_su_lista_y_el_uplink_lento(self):
        r, html = self.pagina()
        self.assertEqual([s['nombre'] for s in r.context['diagramas']], ['Sede central'])
        seccion, = r.context['diagramas']
        core = Maquina.objects.get(nombre='sw-core')
        self.assertEqual(seccion['raices'], [f'm{core.pk}'])
        # el cortafuegos y los tres hipervisores cuelgan solo del núcleo: una lista bajo él
        racimo, = seccion['racimos']
        self.assertEqual(sorted(f['caja']['nombre'] for f in racimo['filas']), ['fw01', 'pve01', 'pve02', 'pve03'])
        self.assertTrue(all(f'm{core.pk}' in (f['enlace']['data_a'], f['enlace']['data_b']) for f in racimo['filas']))
        self.assertGreaterEqual(len(racimo['filas']), diagrama.UMBRAL_RACIMO)
        # el uplink a 100 Mb/s, destacado y en el aviso; el de 10G, no
        lento = Enlace.objects.get(puerto_a__maquina=core, puerto_a__puerto='48')
        self.assertEqual(lento.puerto_b.maquina.nombre, 'sw-planta2')
        self.assertEqual([e['pk'] for e in r.context['lentos']], [lento.pk])
        trazo = re.search(rf'<a href="{re.escape(lento.get_absolute_url())}" tabindex="-1" class="inv-red-enlace '
                          rf'[^"]*"', html).group(0)
        self.assertIn('inv-lento', trazo)
        self.assertIn('id="uplinks-lentos"', html)
        diez = Enlace.objects.get(puerto_a__maquina=core, puerto_a__puerto='49')
        self.assertEqual(diagrama.velocidad_enlace(diez), (10000, False))
        del_de_10g = re.search(rf'<a href="{re.escape(diez.get_absolute_url())}" [^>]*>', html).group(0)
        self.assertNotIn('inv-lento', del_de_10g)

    def test_sw_norte_entre_los_equipos_de_red_sin_enlaces(self):
        r, html = self.pagina()
        # y el WAF de los datos de ejemplo, que no tiene enlaces
        self.assertEqual([(m['nombre'], m['sede'], m['puertos']) for m in r.context['sin_enlaces']],
                         [('sw-norte', 'Oficina norte', 3), ('waf01', 'Sede central', 0)])
        self.assertIn(Maquina.objects.get(nombre='sw-norte').get_absolute_url(), html.split('id="sin-enlaces"', 1)[1])

    def test_la_pestana_diagrama_de_la_ficha(self):
        pve = Maquina.objects.get(nombre='pve01')
        self.assertIn('diagrama', [p[0] for p in equipos.pestanas(pve)])
        self.assertNotIn('diagrama', [p[0] for p in equipos.pestanas(Maquina.objects.get(nombre='sw-norte'))])

    def test_con_una_maquina_que_falta_lo_dice_y_crea_el_resto(self):
        Enlace.objects.all().delete()
        PuertoRed.objects.all().delete()
        Maquina.objects.filter(nombre='sw-norte').delete()
        dicho = []
        ejemplo.crea(SimpleNamespace(salida=dicho.append))
        self.assertEqual(dicho[0], 'Puertos y enlaces de ejemplo: falta sw-norte')
        self.assertEqual(dicho[1], f'{len(ejemplo.PUERTOS) - 3} puertos y {len(ejemplo.ENLACES)} enlaces')
        self.assertEqual(Enlace.objects.count(), len(ejemplo.ENLACES))
        # sin una punta de un enlace, ni ese enlace ni los puertos de la que falta: los de la otra punta, sí
        Enlace.objects.all().delete()
        PuertoRed.objects.all().delete()
        Maquina.objects.filter(nombre__in=['fw01', 'ap-planta2']).delete()
        dicho = []
        ejemplo.crea(SimpleNamespace(salida=dicho.append))
        self.assertEqual(dicho[0], 'Puertos y enlaces de ejemplo: faltan ap-planta2, fw01, sw-norte')
        self.assertEqual(Enlace.objects.count(), len(ejemplo.ENLACES) - 2)
        self.assertEqual(PuertoRed.objects.count(), len(ejemplo.PUERTOS) - 3 - 2)
        sueltos = PuertoRed.objects.filter(enlaces_a=None, enlaces_b=None, estado='conectado')
        self.assertEqual(set(sueltos.values_list('maquina__nombre', 'puerto')),
                         {('sw-core', '47'), ('sw-planta2', '1')})


@skipUnless(GUIA.is_dir(), 'sin docs/guia')
class LaGuia(SimpleTestCase):
    """docs/guia/diagrama-de-red.md dice lo mismo que el código."""

    def test_el_tope_el_umbral_y_la_velocidad_lenta(self):
        guia = (GUIA / 'diagrama-de-red.md').read_text(encoding='utf-8')
        self.assertIn(f'tope de {diagrama.TOPE_NODOS:,} equipos por sección'.replace(',', '.'), guia)
        self.assertIn(f'uplink a {diagrama.LENTO_MBPS} Mb/s o menos', guia)
        self.assertIn(f'Cuando {diagrama.UMBRAL_RACIMO} o más equipos cuelgan', guia)
        self.assertIn(f'en columnas de {diagrama.FILAS_POR_COLUMNA}', guia)
        self.assertIn(f'cada {diagrama.REFRESCO // 60} minutos', guia)
        self.assertIn(f'a 1, 2, 3 o {diagrama.MAX_SALTOS} cables de ella ({diagrama.SALTOS}, si no se dice)', guia)
        for g in diagrama.GROSORES:
            if g['clase'] != 'nd':
                self.assertIn(f'«{g["texto"]}»' if g['clase'] != 'lenta' else 'por debajo de 1G', guia)
        indice = (GUIA / 'README.md').read_text(encoding='utf-8')
        self.assertIn('el diagrama físico de la red con sus velocidades', indice)
        self.assertIn('](diagrama-de-red.md)', (GUIA / 'categorias-y-menu.md').read_text(encoding='utf-8'))
