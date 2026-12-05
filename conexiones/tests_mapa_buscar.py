"""
Pruebas del buscador del mapa de red (conexiones/mapa_buscar.py y static/conexiones/mapa-buscar.js): lo que lleva cada
máquina en los datos del mapa para buscarla (sus MACs y su número de serie, escapados y solo a quien puede verlos), las
reglas de búsqueda (sin tildes ni separadores, varias palabras, una IP entera o su principio, MACs de cualquier
forma), lo que coincide y no sale en el mapa (cuántas y por qué, con los filtros), que las consultas no crecen, la
página (la caja, la nota y el script, sin nada en línea) y la guía. Con el mapa de tests_mapa.ConMapa. Todo
inventado: nombres, redes privadas y MACs 02:...
"""
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.test import SimpleTestCase
from django.urls import reverse

from maquinas.models import MAC, CategoriaMaquina, Fabricante, Maquina, Modelo
from nucleo.pruebas import ConsultasFijas, inet
from red.models import DireccionIP
from ubicaciones.models import Sede, Ubicacion

from . import mapa, mapa_buscar
from .mapa_buscar import Busqueda, normaliza, texto_de
from .tests_mapa import DATOS, MAPA, ConMapa

BUSCAR = reverse('conexiones:mapa_buscar')
GUIA = Path(settings.BASE_DIR) / 'docs' / 'guia'


def codigo(ruta):
    with open(finders.find(ruta), encoding='utf-8') as f:
        return f.read()


def funcion(js, cabecera):
    """El cuerpo de una función de primer nivel del script (sangrada dos espacios), desde su cabecera hasta su }."""
    inicio = js.index(f'  {cabecera} {{\n')
    return js[inicio:js.index('\n  }\n', inicio) + 4]


def regla(css, selector):
    """Lo de dentro de las llaves de la regla de ese selector."""
    return re.search(re.escape(selector) + r'\s*\{([^}]*)\}', css).group(1)


class _Dentro(HTMLParser):
    """Los elementos que hay alrededor del de un id: sus clases y sus ids, del más de fuera al más de dentro."""
    VACIOS = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}

    def __init__(self, buscado):
        super().__init__()
        self.buscado, self.pila, self.alrededor = buscado, [], None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id') == self.buscado and self.alrededor is None:
            self.alrededor = list(self.pila)
        if tag not in self.VACIOS:
            self.pila.append((tag, attrs.get('class') or '', attrs.get('id') or ''))

    def handle_endtag(self, tag):
        for i in range(len(self.pila) - 1, -1, -1):
            if self.pila[i][0] == tag:
                del self.pila[i:]
                break


def alrededor(html, buscado):
    p = _Dentro(buscado)
    p.feed(html)
    return p.alrededor


class ConBuscador(ConMapa):
    """El mapa de ConMapa con MACs (del switch, de una virtual y de la que está en la ubicación oculta), números de
    serie (uno que parece HTML), un cortafuegos de modelo «Nube-Guard 60» y otra sede, sin nada del mapa."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for maquina, direccion in ((cls.sw, '02:00:00:aa:bb:01'), (cls.vms[1], '02:00:00:aa:bb:02'),
                                   (cls.en_oculta, '02:00:00:aa:bb:03')):
            MAC.objects.create(direccion=direccion, maquina=maquina)
        Maquina.objects.filter(pk=cls.sw.pk).update(num_serie='SN-<b>1</b>&x')
        Maquina.objects.filter(pk=cls.en_oculta.pk).update(num_serie='OCULTA-0001')
        guard = Modelo.objects.create(fabricante=Fabricante.objects.create(nombre='Hooli Seguridad'),
                                      nombre='Nube-Guard 60')
        Maquina.objects.filter(pk=cls.fw.pk).update(modelo=guard, num_serie='NG60-0001')
        cls.otra = Sede.objects.create(nombre='Sede sin mapa')

    def fuera(self, consulta, usuario=None):
        """Lo que dice la dirección del buscador: {nombre: motivo} de la lista y el total."""
        if usuario is not None:
            self.client.force_login(usuario)
        r = self.abre(f'{BUSCAR}?{consulta}')
        self.assertEqual(r['Content-Type'], 'application/json; charset=utf-8')
        d = json.loads(r.content)
        return {f['nombre']: f['motivo'] for f in d['lista']}, d['total'], d

    def usuario(self, *permisos):
        u = get_user_model().objects.create_user('.'.join(['solo'] + [p.split('_')[-1] for p in permisos]), '', None)
        u.user_permissions.add(*Permission.objects.filter(codename__in=permisos))
        return u


class Campos(ConBuscador):
    def test_cada_maquina_con_sus_macs_y_su_numero_de_serie(self):
        _, d = self.datos()
        sw = self.nodo(d, self.sw)['data']['info']
        self.assertEqual(sw['macs'], ['02:00:00:aa:bb:01'])
        self.assertEqual(sw['serie'], 'SN-<b>1</b>&x')
        self.assertEqual(self.nodo(d, self.vms[1])['data']['info']['macs'], ['02:00:00:aa:bb:02'])
        # sin MACs ni número de serie, nada (no hace crecer los datos)
        nas = self.nodo(d, self.nas[0])['data']['info']
        self.assertNotIn('macs', nas)
        self.assertNotIn('serie', nas)
        # lo que ya llevaba, para buscar: el nombre, las IPs, la categoría, el fabricante y el modelo
        fw = self.nodo(d, self.fw)['data']
        self.assertEqual((fw['nombre'], fw['info']['categoria'], fw['info']['fabricante'], fw['info']['modelo']),
                         ('fw-mapa', 'Firewall', 'Hooli Seguridad', 'Nube-Guard 60'))
        self.assertEqual({i['ip'] for i in fw['info']['ips']}, {'10.50.1.1', '10.50.2.1', '10.50.3.1'})

    def test_escapados(self):
        r, _ = self.datos()
        crudo = r.content.decode()
        self.assertNotIn('<b>', crudo)
        self.assertIn('SN-\\u003cb\\u003e1\\u003c/b\\u003e\\u0026x', crudo)

    def test_solo_a_quien_puede_verlos(self):
        def lleva(usuario):
            _, d = self.datos(usuario=usuario)
            infos = [e['data']['info'] for e in d['elementos'] if e['data']['tipo'] == 'maquina']
            return any('macs' in i for i in infos), any('serie' in i for i in infos)
        self.assertEqual(lleva(self.usuario('view_enlace')), (False, False))
        self.assertEqual(lleva(self.usuario('view_enlace', 'view_mac')), (True, False))
        self.assertEqual(lleva(self.usuario('view_enlace', 'view_maquina')), (False, True))
        self.assertEqual(lleva(self.admin), (True, True))


class Reglas(SimpleTestCase):
    def casa(self, q, nombre='', *textos, ips=(), macs=()):
        return Busqueda(q).casa(texto_de(nombre, *textos), list(ips), list(macs))

    def test_sin_tildes_mayusculas_ni_separadores(self):
        self.assertEqual(normaliza('Forti-Gate 60F'), 'fortigate60f')
        self.assertEqual(normaliza('Cámara IP · Planta'), 'camaraipplanta')
        for q in ('nube guard', 'nubeguard', 'Nube-Guard', 'NUBE_GUARD', 'nube.guard'):
            with self.subTest(q):
                self.assertTrue(self.casa(q, 'fw-mapa', 'Firewall', 'Hooli', 'Nube-Guard 60'))
        self.assertTrue(self.casa('camara', 'cam-01', 'Cámara IP'))
        self.assertTrue(self.casa('CÁMARA', 'cam-01', 'camara ip'))
        # una palabra no casa a caballo de dos campos
        self.assertFalse(self.casa('mapafirewall', 'fw-mapa', 'Firewall'))

    def test_varias_palabras_todas(self):
        self.assertTrue(self.casa('hooli guard', 'fw-mapa', 'Firewall', 'Hooli', 'Nube-Guard 60'))
        self.assertTrue(self.casa('guard  fw', 'fw-mapa', 'Firewall', 'Hooli', 'Nube-Guard 60'))
        self.assertFalse(self.casa('hooli nas', 'fw-mapa', 'Firewall', 'Hooli', 'Nube-Guard 60'))

    def test_una_ip_entera_y_las_ips_por_su_principio(self):
        ips = ['10.50.1.10', '192.168.7.4']
        for q in ('10.50.1.10', '10.50.1', '10.50.1.', '10.50', '192.168.7.4', '192'):
            with self.subTest(q):
                self.assertTrue(self.casa(q, 'srv', ips=ips))
        # una IP entera es esa: 10.50.1.1 no es la 10.50.1.10 (ni de la 10.50.1.10 a la 10.50.1.19)
        for q in ('10.50.1.1', '10.50.1.1.', '192.168.7.40', '50.1.10', '10.50.2', '0.1'):
            with self.subTest(q):
                self.assertFalse(self.casa(q, 'srv', ips=ips))
        self.assertTrue(self.casa('10.50.1.1', 'srv', ips=['10.50.1.10', '10.50.1.1']))
        # con puntos, solo en las IPs (10.1 no es «pc101»); de hasta tres cifras, también en los textos
        self.assertFalse(self.casa('10.1', 'pc101'))
        self.assertTrue(self.casa('101', 'pc101'))
        self.assertTrue(self.casa('10', 'pc', ips=['10.0.0.1']))
        # una red: sus IPs
        self.assertTrue(self.casa('10.50.0.0/16', 'srv', ips=ips))
        self.assertTrue(self.casa('10.50.1.7/24', 'srv', ips=ips))
        self.assertFalse(self.casa('10.50.2.0/24', 'srv', ips=ips))
        self.assertTrue(self.casa('fd00:1::', 'srv', ips=['fd00:1::5']))

    def test_las_macs_de_cualquier_forma(self):
        macs = ['020000aabb03']
        for q in ('02:00:00:aa:bb:03', '02-00-00-AA-BB-03', '0200.00aa.bb03', '020000aabb03', 'aabb03', 'aa:bb',
                  'BB-03', 'aabb.03'):
            with self.subTest(q):
                self.assertTrue(self.casa(q, 'srv', macs=macs))
        # sin separadores, desde 6 cifras; con ellos, desde 4
        self.assertFalse(self.casa('bb03', 'srv', macs=macs))
        self.assertFalse(self.casa('b:03', 'srv', macs=macs))
        self.assertFalse(self.casa('aa:bb:04', 'srv', macs=macs))

    def test_sin_nada_que_buscar(self):
        for q in ('', '   ', '- · /', None):
            with self.subTest(q):
                self.assertFalse(Busqueda(q))
        self.assertEqual(len(Busqueda('x' * 500).q), 200)

    def test_las_mismas_reglas_que_el_navegador(self):
        js = codigo('conexiones/mapa-buscar.js')
        for nombre, patron in (('RE_RED', mapa_buscar.RE_RED), ('RE_IP_ENTERA', mapa_buscar.RE_IP_ENTERA),
                               ('RE_PRINCIPIO_IP', mapa_buscar.RE_PRINCIPIO_IP), ('RE_NUMERO', mapa_buscar.RE_NUMERO),
                               ('RE_IPV6', mapa_buscar.RE_IPV6)):
            with self.subTest(nombre):
                en_js = re.search(rf'var {nombre} = /\^(.*)\$/;', js).group(1).replace('\\/', '/')
                self.assertEqual(en_js, patron.pattern)
        self.assertIn("var RE_HEXA = /^[0-9a-f]+$/;", js)
        self.assertIn("w.replace(/[:.\\-]/g, '')", js)                  # los separadores de una MAC
        self.assertIn('hexa.length >= (hexa !== w ? 4 : 6)', js)
        self.assertIn('.slice(0, 200)', js)
        self.assertIn('p.exacta = RE_IP_ENTERA.test(w);', js)                # una IP entera, esa
        self.assertIn("p.exacta ? ip === p.ip : ip.indexOf(p.ip) === 0", js)
        # los campos en los que busca, los mismos
        self.assertIn('[d.nombre, info.categoria, info.fabricante, info.modelo, info.serie]', js)


class FueraDelMapa(ConBuscador):
    def test_cuantas_y_por_que(self):
        lista, total, _ = self.fuera('q=oculta')
        self.assertEqual(lista, {
            'hv-bajo-la-oculta': 'ubicación oculta «Sala oculta»',
            'srv-bajo-la-oculta': 'ubicación oculta «Sala oculta»',
            'srv-en-la-oculta': 'ubicación oculta «Sala oculta»',
            # una virtual va con su anfitrión, aunque diga estar en el CPD
            'vm-bajo-la-oculta': 'ubicación oculta «Sala oculta», la de su anfitrión'})
        self.assertEqual(total, 4)
        self.assertEqual(self.fuera('q=balda')[0], {'srv-en-la-balda': 'ubicación oculta «Sala oculta»'})
        self.assertEqual(self.fuera('q=srv-retirado')[0], {'srv-retirado': 'retirada'})
        self.assertEqual(self.fuera('q=srv%20sin')[0], {'srv-sin-ubicacion': 'sin ubicación'})
        # lo que sale en el mapa, no: la virtual que dice estar en la oculta va con su anfitrión, que sale
        self.assertEqual(self.fuera('q=vm-mapa')[1], 0)
        self.assertEqual(self.fuera('q=armario')[0], {})
        # al desmarcar una de dentro, la suya
        Ubicacion.objects.filter(pk=self.oculta.pk).update(en_mapa=True)
        Ubicacion.objects.filter(pk=self.bajo.pk).update(en_mapa=False)
        self.assertEqual(self.fuera('q=balda')[0], {'srv-en-la-balda': 'ubicación oculta «Sala oculta / Armario de '
                                                                       'la oculta»'})
        self.assertEqual(self.fuera('q=srv-en-la-oculta')[1], 0)

    def test_fuera_de_los_filtros(self):
        self.assertEqual(self.fuera(f'q=sw-mapa&sede={self.otra.pk}')[0], {'sw-mapa': 'fuera de los filtros'})
        self.assertEqual(self.fuera(f'q=fw-mapa&ubicacion={self.rack.pk}')[0], {'fw-mapa': 'fuera de los filtros'})
        lista, total, _ = self.fuera(f'q=nas-mapa&segmento={self.segs[1].pk}')
        self.assertEqual((set(lista.values()), total), ({'fuera de los filtros'}, 3))
        # con la casilla, las sin ubicación salen; con ella y otra sede, están fuera de los filtros
        self.assertEqual(self.fuera('q=srv-sin&sin_ubicacion=on')[1], 0)
        self.assertEqual(self.fuera(f'q=srv-sin&sin_ubicacion=on&sede={self.otra.pk}')[0],
                         {'srv-sin-ubicacion': 'fuera de los filtros'})
        # un filtro que no vale: sin él (como el mapa)
        self.assertEqual(self.fuera('q=sw-mapa&sede=999999')[1], 0)

    def test_lo_que_se_busca_fuera_es_lo_que_no_se_dibuja(self):
        for consulta in ('', 'sin_ubicacion=on', f'ubicacion={self.rack.pk}', f'segmento={self.segs[1].pk}',
                         f'sede={self.otra.pk}', f'ubicacion={self.cpd.pk}&sin_ubicacion=on'):
            with self.subTest(consulta):
                _, d = self.datos(consulta)
                del_mapa = {int(e['data']['id'][1:]) for e in d['elementos'] if e['data']['tipo'] == 'maquina'}
                valores, _ = mapa.MapaFiltro(dict(p.split('=') for p in consulta.split('&') if p) or None).valores()
                lectura = mapa.lee(valores)
                self.assertEqual(mapa_buscar.dibujadas(lectura, mapa.Mapa(lectura, self.admin, valores)), del_mapa)

    def test_por_mac_y_numero_de_serie(self):
        for q in ('aabb03', 'bb:03', '02-00-00-AA-BB-03', 'oculta-0001', 'OCULTA0001'):
            with self.subTest(q):
                self.assertEqual(list(self.fuera(f'q={q}')[0]), ['srv-en-la-oculta'])
        # sin ver las MACs ni las máquinas, por ellas no
        solo = self.usuario('view_enlace')
        self.assertEqual(self.fuera('q=aabb03', solo)[1], 0)
        self.assertEqual(self.fuera('q=oculta-0001', solo)[1], 0)
        # por su nombre, sí, pero sin enlace a su ficha
        _, total, d = self.fuera('q=srv-en-la-oculta', solo)
        self.assertEqual((total, d['lista'][0]['url']), (1, None))
        self.client.force_login(self.admin)
        self.assertEqual(self.fuera('q=srv-en-la-oculta')[2]['lista'][0]['url'], self.en_oculta.get_absolute_url())

    def test_las_primeras_y_cuantas(self):
        with mock.patch.object(mapa_buscar, 'LIMITE_FUERA', 2):
            lista, total, d = self.fuera('q=oculta')
        self.assertEqual(total, 4)
        self.assertEqual([f['nombre'] for f in d['lista']], ['hv-bajo-la-oculta', 'srv-bajo-la-oculta'])

    def test_escapado(self):
        Maquina.objects.create(nombre='<i>oculta</i>&y', categoria=CategoriaMaquina.objects.get(nombre='Servidor'),
                               sede=self.sede, ubicacion=self.oculta)
        r = self.abre(f'{BUSCAR}?q=%3Ci%3Eoculta')
        crudo = r.content.decode()
        self.assertNotIn('<i>', crudo)
        self.assertNotIn('&y', crudo)
        self.assertEqual([f['nombre'] for f in json.loads(crudo)['lista']], ['<i>oculta</i>&y'])
        self.assertEqual(json.loads(crudo)['q'], '<i>oculta')

    def test_sin_nada_que_buscar_ni_consultas(self):
        for q in ('', ' ', '- /'):
            with self.subTest(q):
                with self.assertNumQueries(0):
                    self.assertEqual(mapa_buscar.fuera_del_mapa({'q': q}, None)['total'], 0)

    def test_quien_la_abre(self):
        self.client.logout()
        self.assertEqual(self.client.get(f'{BUSCAR}?q=srv').status_code, 302)
        self.client.force_login(get_user_model().objects.create_user('sin.nada', '', None))
        self.assertEqual(self.client.get(f'{BUSCAR}?q=srv').status_code, 403)
        self.assertEqual(self.fuera('q=srv-retirado', self.usuario('view_enlace'))[1], 1)


class LaPagina(ConBuscador):
    def test_la_caja_la_nota_y_el_script(self):
        html = self.abre(MAPA).content.decode()
        # la caja: la enseña el script (sin él no sirve), con la dirección de lo que no sale
        caja = re.search(r'<form[^>]*id="mapa-buscar"[^>]*>', html).group(0)
        self.assertIn('role="search"', caja)
        self.assertIn(f'data-buscar="{BUSCAR}"', caja)
        self.assertRegex(caja, r'\shidden[\s>]')
        self.assertRegex(html, r'<input type="search"[^>]*id="mapa-buscar-texto"[^>]*name="q"')
        self.assertIn('aria-label="Buscar en el mapa', html)
        self.assertRegex(html, r'id="mapa-busqueda" role="status" hidden')
        # con cientos, solo su icono: la nota lo dice (el script la enseña)
        self.assertRegex(html, r'id="mapa-busqueda-muchas" hidden>Son muchas para ver sus nombres')
        self.assertEqual(len(re.findall(r'data-mapa-buscar-quitar', html)), 2)
        self.assertIn(f'<script src="{static("conexiones/mapa-buscar.js")}" defer></script>', html)
        self.assertIn(f'<link rel="stylesheet" href="{static("conexiones/mapa-buscar.css")}">', html)
        # detrás de mapa.js (se engancha a él)
        self.assertLess(html.index(static('conexiones/mapa.js')), html.index(static('conexiones/mapa-buscar.js')))
        self.assertNotRegex(html, r'\son[a-z]+="')
        self.assertNotIn('style="', html[html.index('id="mapa-buscar"'):html.index('id="mapa-red"')])

    def test_el_script_escribe_texto_y_se_engancha(self):
        js = codigo('conexiones/mapa-buscar.js')
        self.assertNotIn('innerHTML', js)
        self.assertNotIn('insertAdjacentHTML', js)
        self.assertIn('textContent', js)
        self.assertNotIn('localStorage', js)
        self.assertIn('window.inventarioMapa', js)
        base = codigo('conexiones/mapa.js')
        self.assertIn('window.inventarioMapa = {', base)
        for aviso in ("avisa('datos')", "avisa('zoom')", "avisa('red')", "avisa('escape')", "avisa('arranca')"):
            with self.subTest(aviso):
                self.assertIn(aviso, base)
        # todo el mapa, por sus esquinas y no por cy.fit (que mide las etiquetas, de un tamaño que cambia con el
        # zoom): buscar dos veces lo mismo deja el mapa igual
        self.assertIn('mira: function (vista)', base)
        self.assertIn('mapa.mira(vista)', js)
        self.assertNotIn('.fit(', js)
        # lo sacado no se selecciona (al pulsarlo, su máquina; y sigue seleccionada al volver a leer el mapa)
        self.assertIn('selectable: false', js)
        # en el panel, el número de serie y las MACs (como texto)
        self.assertIn("fila(dl, 'Nº de serie', info.serie);", base)

    def test_todo_el_mapa_es_lo_de_lejos_desde_el_nivel_que_sea(self):
        # lo que se dibuja de lejos (como «ver todo» de lejos: ajusta en mapa.js), sin las redes que de lejos no caben
        # (data.niveles sin la l) aunque se vean en el medio o de cerca con «Ver redes», que de lejos dejarían un hueco
        # encima; y no lo oculto en el nivel en el que se busca: buscar desde el medio o desde lejos, lo mismo
        cuerpo = funcion(codigo('conexiones/mapa-buscar.js'), 'function todoElMapa(cy)')
        self.assertIn("(n.data('niveles') || 'l').indexOf('l') < 0", cuerpo)
        self.assertIn("n.hasClass('sin-redes')", cuerpo)
        self.assertNotIn("hasClass('oculto')", cuerpo)

    def test_la_nota_de_la_busqueda_debajo_del_aviso_de_las_redes(self):
        # en el montón de abajo a la izquierda (.inv-mapa-abajo), debajo del aviso de las redes que de lejos no caben:
        # no lo pisa ni va suelta encima del mapa
        html = self.abre(MAPA).content.decode()
        fuera = alrededor(html, 'mapa-busqueda')
        self.assertIn('inv-mapa-abajo', ' '.join(clases for _, clases, _ in fuera).split())
        self.assertEqual(alrededor(html, 'mapa-redes-aviso'), fuera)
        self.assertLess(html.index('id="mapa-redes-aviso"'), html.index('id="mapa-busqueda"'))
        self.assertNotIn('position', regla(codigo('conexiones/mapa-buscar.css'), '.inv-mapa-busqueda:not([hidden])'))
        # y al colocar lo sacado, el aviso es un obstáculo, como la nota (aviso) y el panel
        situa = funcion(codigo('conexiones/mapa-buscar.js'),
                        'function situa(cy, tarjetas, vistas, nivel, pantalla, c)')
        self.assertRegex(situa, r"\[aviso, document\.getElementById\('mapa-redes-aviso'\), "
                                r"document\.getElementById\('mapa-panel'\)\]\.forEach")

    def test_ver_redes_con_una_busqueda(self):
        # las redes y sus líneas que aparecen salen atenuadas como lo demás: mapa.js avisa a las extensiones al
        # cambiar «Ver redes» y el buscador vuelve a colocar la búsqueda
        base = codigo('conexiones/mapa.js')
        inicio = base.index("casillaRedes.addEventListener('change'")
        self.assertIn("avisa('redes');", base[inicio:base.index('\n    });\n', inicio)])
        self.assertIn('\n    redes: function () { if (buscada) { coloca(true); } },\n', codigo('conexiones/mapa-buscar.js'))

    def test_el_zoom_coloca_una_vez_al_pararse(self):
        # con cientos de halladas, colocarlo todo cuesta décimas de segundo: no a cada paso de la rueda (mapa.js avisa
        # del zoom a los 90 ms de cada uno), sino al pararse; mientras se mueve, lo sacado, fuera
        js = codigo('conexiones/mapa-buscar.js')
        self.assertNotIn('zoom: function () { coloca(false); }', js)
        self.assertIn("mapa.cy().on('zoom', alMoverse);", js)
        self.assertIn('\n    zoom: alPararse,\n', js)
        moverse = funcion(js, 'function alMoverse()')
        self.assertIn('cy.remove(PROPIOS);', moverse)
        self.assertNotIn('coloca(', moverse)
        self.assertIn('window.setTimeout(function () { coloca(false); }, QUIETO);', funcion(js, 'function alPararse()'))
        self.assertRegex(js, r'\n  var QUIETO = \d{3};\n')
        # al quitar la búsqueda o al colocarla, nada pendiente
        for cabecera in ('function quita()', 'function coloca(forzar)'):
            with self.subTest(cabecera):
                self.assertIn('window.clearTimeout(espera);', funcion(js, cabecera))


class Consultas(ConsultasFijas):
    """Los datos del mapa y lo que no sale, con el mismo número de consultas sean cuantas sean las máquinas y las
    MACs: cada tanda, un rack con NAS con MACs y una ubicación oculta con servidores con MACs."""

    def setUp(self):
        super().setUp()
        self.cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.sede = Sede.objects.create(nombre='Sede del buscador')

    def crea(self, desde, hasta):
        for n in range(desde, hasta):
            rack = Ubicacion.objects.create(sede=self.sede, nombre=f'Rack buscado {n}')
            oculta = Ubicacion.objects.create(sede=self.sede, nombre=f'Oculta buscada {n}', en_mapa=False)
            for k, (nombre, ubicacion) in enumerate(((f'nas-b-{n}', rack), (f'srv-b-{n}', oculta))):
                m = Maquina.objects.create(nombre=nombre, categoria=self.cat['NAS'], ubicacion=ubicacion,
                                           num_serie=f'SB-{n}-{k}')
                MAC.objects.create(direccion=f'02:00:00:00:{n:02x}:{k:02x}', maquina=m)
                DireccionIP.objects.create(direccion=inet(f'10.70.{n}.{k + 1}/24'), maquina=m)

    def test_las_consultas_no_crecen(self):
        self.no_crecen([DATOS, f'{BUSCAR}?q=srv-b', f'{BUSCAR}?q=02:00:00', f'{BUSCAR}?q=10.70&sede={self.sede.pk}'],
                       self.crea)


@skipUnless(GUIA.is_dir(), 'sin docs/guia')
class LaGuia(SimpleTestCase):
    """docs/guia/mapa-de-red.md dice lo mismo que el buscador."""

    def test_buscar_en_el_mapa(self):
        guia = (GUIA / 'mapa-de-red.md').read_text(encoding='utf-8')
        self.assertIn('## Buscar en el mapa', guia)
        self.assertIn('](#buscar-en-el-mapa)', guia)
        for texto in ('«forti gate», «fortigate» y «Forti-Gate»', '**varias palabras, todas**', '**IP entera**',
                      '**IPs, por su principio**', '**MACs, escritas de cualquier forma**', 'desde 4 cifras', 'desde 6',
                      '**Todas caben en la pantalla**',
                      '«Son muchas para ver sus nombres: acércate o afina la búsqueda»',
                      '**no salen en el mapa**',
                      f'las {mapa_buscar.LIMITE_FUERA} primeras', '«fuera de los filtros»', '«sin ubicación»',
                      '«retirada»', '«ubicación retirada»', '«sede retirada»', 'la de su anfitrión', '**Esc**',
                      'quita la búsqueda', 'Buscar quita la red resaltada', 'desde el nivel en el que se esté',
                      '**Al acercarse o alejarse**', 'cuando se para', 'debajo del aviso de las redes',
                      'las redes y sus líneas salen atenuadas'):
            with self.subTest(texto):
                self.assertIn(texto, guia)
        indice = (GUIA / 'README.md').read_text(encoding='utf-8')
        self.assertIn('cómo buscar máquinas en él', indice)
