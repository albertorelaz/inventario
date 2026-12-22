"""
Pruebas del buscador del mapa de red (conexiones/mapa_buscar.py y static/conexiones/mapa-buscar.js): lo que lleva cada
máquina en los datos del mapa para buscarla (sus MACs y su número de serie, escapados y solo a quien puede verlos), las
reglas de búsqueda (sin tildes ni separadores, varias palabras, una IP entera o su principio, MACs de cualquier
forma), lo que coincide y no sale en el mapa (cuántas y por qué, con los filtros), que las consultas no crecen, la
página (la caja, la nota y el script, sin nada en línea), dónde va lo sacado (y al cambiar el tamaño del mapa), la
imagen del mapa y la guía. Con el mapa de tests_mapa.ConMapa. Todo inventado: nombres, redes privadas y MACs 02:...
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
        # todo el mapa, sin mirar el zoom de ahora (test_todo_el_mapa_sin_mirar_el_zoom_de_ahora): buscar dos veces lo
        # mismo deja el mapa igual
        self.assertIn('mira: function (vista)', base)
        self.assertIn('mapa.mira(vista)', js)
        self.assertNotIn('.fit(', js)
        # lo sacado no se selecciona (al pulsarlo, su máquina; y sigue seleccionada al volver a leer el mapa)
        self.assertIn('selectable: false', js)
        # en el panel, el número de serie y las MACs (como texto)
        self.assertIn("fila(dl, 'Nº de serie', info.serie);", base)

    def test_al_parar_el_zoom_solo_cambia_lo_que_cambia(self):
        """Con cientos de sacadas, lo que tarda es lo que Cytoscape vuelve a calcular: al parar el zoom, lo sacado se
        mueve y cambia de tamaño sin quitarlo y volverlo a poner, las clases no se vuelven a poner y los iconos van en
        blob: (en data:, calcular el estilo de un nodo tarda unas seis veces más)."""
        js = codigo('conexiones/mapa-buscar.js')
        base = codigo('conexiones/mapa.js')
        # lo sacado solo se quita entero al quitar la búsqueda y al ir a una (mientras se acerca)
        self.assertEqual(js.count('cy.remove(PROPIOS)'), 2)
        self.assertIn('Propios.prototype.quita', js)
        # las clases, con la búsqueda, los datos, el nivel y «Ver redes», no con el zoom
        self.assertIn("var conClases = [version, nivel, mapa.verRedes()].join('|');", js)
        self.assertIn('verRedes: function () { return verRedes; },', base)
        # el tamaño de las sacadas, en sus datos, con una llamada para todas las de una forma
        self.assertIn('eles.data(g.valores)', js)
        self.assertIn("width: 'data(lado)'", js)
        # lo de lejos, solo si cambia el zoom; su halo (un dato), solo si cambia
        self.assertIn("if ((lejos ? 'l' + z : nivel) === letraPuesta) { return; }", base)
        self.assertIn("if (n.data('halo') !== halo) { n.data('halo', halo); }", base)
        # los iconos, en blob: (la Content-Security-Policy los deja: nucleo.tests_seguridad_cabeceras)
        self.assertIn('URL.createObjectURL(new Blob([bytes], {type: \'image/png\'}))', base)
        self.assertIn("imagenes[clave] = enBlob(lienzo.toDataURL('image/png'));", base)
        # buscar un hueco mira miles de casillas: cada una, por un número (sin componer un texto con cada una)
        self.assertIn('if (f(i * 1048576 + j) === false) { return false; }', js)

    def test_el_zoom_coloca_una_vez_al_pararse(self):
        """Con cientos de halladas, colocarlas cuesta décimas de segundo cada vez: no a cada paso de la rueda (mapa.js
        avisa del zoom a los ESPERA ms de cada uno, y van cada 100 o 150 ms), sino cuando el zoom lleva QUIETO ms más
        parado (en seguida si ha cambiado de nivel). Mientras, lo sacado se queda: al colocarlo, se mueve y cambia de
        tamaño (test_al_parar_el_zoom_solo_cambia_lo_que_cambia)."""
        js = codigo('conexiones/mapa-buscar.js')
        self.assertNotIn('zoom: function () { coloca(false); }', js)
        self.assertIn('\n    zoom: alPararse,\n', js)
        parar = funcion(js, 'function alPararse()')
        self.assertIn('if (mapa.nivel() !== nivelColocado) {\n      coloca(false);', parar)
        self.assertIn('espera = window.setTimeout(function () { coloca(false); }, QUIETO);', parar)
        self.assertNotIn('cy.remove(', parar)
        self.assertRegex(js, r'\n  var QUIETO = \d{3};\n')
        # al colocar (por lo que sea) o al quitar la búsqueda, nada pendiente; y el nivel en el que se ha colocado
        coloca = funcion(js, 'function coloca(forzar)')
        self.assertTrue(coloca.startswith('  function coloca(forzar) {\n    window.clearTimeout(espera);\n'))
        self.assertIn('\n    colocado = clave;\n    nivelColocado = nivel;\n', coloca)
        self.assertIn('window.clearTimeout(espera);', funcion(js, 'function quita()'))
        # ni mientras se mueve el zoom: colocaría a medio gesto, o a medio camino al ir a una sacada
        self.assertIn("mapa.cy().on('zoom', function () { window.clearTimeout(espera); });", js)

    def test_todo_el_mapa_es_lo_de_lejos_desde_el_nivel_que_sea(self):
        # lo que se dibuja de lejos, lo mismo al buscar y en «ver todo» (ajusta; los dos, con todoElMapa en mapa.js):
        # las sedes y, con «Ver redes», las redes, sin las que de lejos no caben (data.niveles sin la l) aunque se vean
        # en el medio o de cerca, que de lejos dejarían un hueco encima; y no lo oculto en el nivel en el que se busca:
        # buscar desde el medio o desde lejos, lo mismo
        base = codigo('conexiones/mapa.js')
        cuerpo = funcion(base, 'function todoElMapa()')
        self.assertIn("cy.nodes('.sede').forEach", cuerpo)
        self.assertIn("if (verRedes) {\n      cy.nodes('.segmento').forEach", cuerpo)
        self.assertIn("if ((n.data('niveles') || '').indexOf('l') >= 0) { pildoras.push(n); }", cuerpo)
        self.assertNotIn("hasClass('oculto')", cuerpo)
        self.assertIn('var vista = todoElMapa();\n    if (vista) { cy.viewport(vista); }',
                      funcion(base, 'function ajusta()'))
        self.assertIn('todo: function () { return cy ? todoElMapa() : null; },', base)
        self.assertIn('var vista = mapa.todo(), pan = cy.pan();', codigo('conexiones/mapa-buscar.js'))

    def test_todo_el_mapa_sin_mirar_el_zoom_de_ahora(self):
        """Ni cy.fit ni el tamaño de los nodos en el mapa (boundingBox), que cambian con el zoom: sin eso, «ver todo»
        dejaba el mapa distinto según desde dónde se pulsara, y buscar dos veces lo mismo también. Las sedes, por sus
        esquinas; cada red, del tamaño que tendrá con el zoom que sale (talla, la de tallaRedes), que depende de él:
        desde el más grande, otra vez con el zoom que sale hasta que no cambia."""
        base = codigo('conexiones/mapa.js')
        cuerpo = funcion(base, 'function todoElMapa()')
        self.assertNotIn('.fit(', base)
        self.assertNotIn('boundingBox', cuerpo)
        self.assertNotIn('cy.zoom()', cuerpo)
        self.assertIn("var a = cy.getElementById(n.id() + '-a'), b = cy.getElementById(n.id() + '-b');", cuerpo)
        self.assertIn('var t = talla(n, z, clave), p = n.position();', cuerpo)
        self.assertIn('var t = talla(n, z, clave);', funcion(base, 'function tallaRedes()'))
        self.assertIn("var vista = desde(0, 'l');\n    if (vista && vista.zoom >= umbrales.medio) { vista = "
                      "desde(umbrales.medio, 'n'); }", cuerpo)
        self.assertIn('if (otra.zoom - vista.zoom <= vista.zoom * 1e-9) { return otra; }', cuerpo)

    def test_los_colores_de_tabler_en_rgb(self):
        """Tabler da sus colores en oklch() y en light-dark(), que Cytoscape no entiende (el mapa salía en gris y el
        fondo de los nombres, negro): mapa.js los pasa a rgb() (resueltos en un elemento de la página, con su tema, y
        pintados en un canvas), y el buscador usa lo mismo. Lo que sale, mirado en Chromium con el tema claro y con el
        oscuro."""
        base = codigo('conexiones/mapa.js')
        cuerpo = funcion(base, 'function variable(nombre, defecto)')
        self.assertIn("testigo.style.color = 'var(' + nombre + ')';", cuerpo)
        self.assertIn('pixel.fillStyle = getComputedStyle(testigo).color;', cuerpo)
        # el elemento no se llama como la función que enseña el panel de lo pulsado: la tapaba y pulsar algo fallaba
        self.assertIn('\n  function muestra(e) {\n', base)
        self.assertNotRegex(base, r'\bvar muestra\b|\bmuestra = ')
        self.assertIn("if (pixel.fillStyle === '#010203') { return defecto; }", cuerpo)
        self.assertIn('var p = pixel.getImageData(0, 0, 1, 1).data;', cuerpo)
        self.assertIn('\n    variable: variable,\n', base)
        js = codigo('conexiones/mapa-buscar.js')
        self.assertNotIn('getPropertyValue', js)
        self.assertIn("var marca = mapa.variable('--tblr-yellow', '#f59f00');", js)

    def test_la_nota_de_la_busqueda_debajo_del_aviso_de_las_redes(self):
        # en el montón de abajo a la izquierda (.inv-mapa-abajo), debajo del aviso de las redes que de lejos no caben:
        # no lo pisa ni va suelta encima del mapa
        html = self.abre(MAPA).content.decode()
        fuera = alrededor(html, 'mapa-busqueda')
        self.assertIn('inv-mapa-abajo', ' '.join(clases for _, clases, _ in fuera).split())
        self.assertEqual(alrededor(html, 'mapa-redes-aviso'), fuera)
        self.assertLess(html.index('id="mapa-redes-aviso"'), html.index('id="mapa-busqueda"'))
        self.assertNotIn('position', regla(codigo('conexiones/mapa-buscar.css'), '.inv-mapa-busqueda:not([hidden])'))
        # y al colocar lo sacado, el aviso es un obstáculo (duro), como la nota (aviso) y el panel
        reparte = funcion(codigo('conexiones/mapa-buscar.js'),
                          'function reparte(cy, lista, vistas, nivel, forma, familia, limites, vista)')
        self.assertRegex(reparte, r"\[aviso, document\.getElementById\('mapa-redes-aviso'\), "
                                  r"document\.getElementById\('mapa-panel'\)\]\.forEach")

    def test_ver_redes_con_una_busqueda(self):
        # las redes y sus líneas que aparecen salen atenuadas como lo demás: mapa.js avisa a las extensiones al
        # cambiar «Ver redes» y el buscador vuelve a colocar la búsqueda (con las clases de nuevo: conClases)
        base = codigo('conexiones/mapa.js')
        inicio = base.index("casillaRedes.addEventListener('change'")
        self.assertIn("avisa('redes');", base[inicio:base.index('\n    });\n', inicio)])
        self.assertIn('\n    redes: function () { if (buscada) { coloca(true); } },\n', codigo('conexiones/mapa-buscar.js'))


class LoSacado(SimpleTestCase):
    """Dónde va lo sacado, qué tapa a qué, el tamaño del mapa y la imagen (mapa-buscar.js y mapa.js), con su código:
    lo que hacen se ha mirado en Chromium, a 390, 768, 1024 y 1280 px de ancho."""

    def test_tapa_lo_mismo_sea_cual_sea_lo_buscado_antes(self):
        """A igual z-index, Cytoscape pinta encima lo que entró después, y lo sacado que ya estaba se queda
        (Propios): sin más, qué tapa a qué dependería de lo buscado antes. Cada una lleva el suyo en sus datos
        (data.capa), en el orden en que se coloca, y los fondos, debajo de todas."""
        js = codigo('conexiones/mapa-buscar.js')
        self.assertEqual(js.count("'z-index': 'data(capa)'"), 2)
        self.assertNotRegex(js, r"'z-index': (99|100)\b")
        self.assertIn('var capaFondo = 0, capaSacada = CAPA_SACADAS;', js)
        self.assertIn('capa: capaFondo++', js)
        self.assertIn('capa: capaSacada++', js)
        # más que fondos puede haber en un mapa (uno por bloque de varias)
        self.assertGreaterEqual(int(re.search(r'var CAPA_SACADAS = (\d+);', js).group(1)), 100000)

    def test_nunca_debajo_de_la_nota_ni_encima_de_lo_hallado(self):
        """Sin sitio para todas (cientos, o en un teléfono), ninguna se lleva a la fuerza a lo que se ve encima de
        otra, de lo hallado, de la nota o del panel: más pequeñas, y las que ni así caben no salen y la nota dice
        cuántas."""
        js = codigo('conexiones/mapa-buscar.js')
        reparte = js[js.index('function reparte('):js.index('function tapadas(')]
        # lo que nunca se pisa (duro): lo hallado que se ve, la nota y el panel, y los bloques ya colocados
        self.assertIn('vistas.forEach(function (n) { rejilla.ocupa(n.renderedBoundingBox(MEDIDA), true); });', reparte)
        self.assertIn('if (r) { rejilla.ocupa(r, true); }', reparte)
        self.assertIn('rejilla.ocupa(r, true);\n      b.sitio = r;', reparte)
        # sin hueco, más pequeña (hasta el punto); si ni así, encima de lo que no es duro; si tampoco, una que se ve
        # no sale (y se cuenta)
        self.assertIn('while (!r && b.forma < PUNTO) {', reparte)
        self.assertIn('if (!r) { r = hueco(b, rejilla, limites, true); }', reparte)
        self.assertIn('sinSitio += b.tarjetas.length;', reparte)
        self.assertNotIn('limites.x2 - b.ancho', reparte)
        situa = js[js.index('function situa('):js.index('function reparte(')]
        # si alguna no cabe, todas más pequeñas mientras así quepan más; y otra vez si la nota cambia de alto
        self.assertIn('while (faltan && forma < PUNTO) {', situa)
        self.assertIn('for (var vez = 0; vez < 3 && aviso && aviso.offsetHeight !== alto; vez++) {', situa)
        # lo que no sale no se pone (ni su fondo ni su línea)
        self.assertIn('if (!r) { return; }', situa)
        # la nota: cuántas (y si son todas, como siempre)
        self.assertIn("'Son muchas para verlas todas: ' + (sinSitio === 1 ? '1 no cabe' : sinSitio + ' no caben') +\n"
                      "      ' en la pantalla; acércate o afina la búsqueda.'", js)

    def test_al_cambiar_de_tamano_se_vuelve_a_colocar(self):
        """La ventana, un teléfono girado: Cytoscape lo ve solo (resize) y lo sacado se vuelve a colocar dentro de lo
        que se ve ahora, como al pararse el zoom."""
        base = codigo('conexiones/mapa.js')
        js = codigo('conexiones/mapa-buscar.js')
        self.assertIn("cy.on('resize', function () { avisa('tamano'); });", base)
        self.assertIn('tamano: function () { coloca(false); },', js)
        # coloca solo hace algo si ha cambiado algo, el tamaño también
        self.assertIn("var clave = [version, nivel, z.toFixed(6), Math.round(pan.x), Math.round(pan.y), ancho, alto]"
                      ".join('|');", js)

    def test_la_imagen_cabe_en_el_navegador(self):
        """Con la escala dada, Cytoscape no mira maxWidth ni maxHeight: con una búsqueda en un teléfono (lo sacado,
        de un tamaño fijo en la pantalla, es enorme en el mapa), el lienzo pasaba de lo que aguanta el navegador y
        la imagen salía vacía (0 bytes). La escala, de aquí; y si no sale, más pequeña, y si tampoco, se dice."""
        base = codigo('conexiones/mapa.js')
        self.assertEqual(base.count('cy.png('), 1)
        png = base[base.index('function enPng('):base.index('// ------', base.index('function enPng('))]
        self.assertNotIn('scale: 2', png)
        self.assertIn('var escala = Math.min(2, LADO_PNG / ancho, LADO_PNG / alto);', png)
        self.assertIn('enPng(escala, c) || enPng(Math.min(escala, Math.sqrt(AREA_PNG / (ancho * alto))), c)', png)
        self.assertIn('return blob && blob.size ? blob : null;', png)
        self.assertIn("'No se ha podido hacer la imagen del mapa en este navegador.'", png)
        lado, area = re.search(r'var LADO_PNG = (\d+), AREA_PNG = (\d+e\d+);', base).groups()
        # lo que aguanta Safari en un teléfono: 4096 × 4096
        self.assertLessEqual(float(area), 4096 * 4096)
        self.assertLessEqual(float(area), int(lado) ** 2)

    def test_el_png_lleva_todos_los_iconos(self):
        """Cytoscape lee la imagen de un nodo al pintarlo en la pantalla y el PNG solo lleva las ya leídas: antes de
        hacerlo se piden todas (con su caché) y se espera a que estén, un tiempo como mucho; y otra vez con las que
        lleven los nodos entonces (un cambio de tema mientras tanto les pone otras), dentro del mismo tiempo."""
        base = codigo('conexiones/mapa.js')
        desde = base.index('function leeImagenes(')
        descarga = base[desde:base.index('// ------', desde)]
        self.assertIn("r.getCachedImage(u, 'anonymous', lista);", descarga)
        self.assertIn("img.addEventListener('error', lista);", descarga)
        self.assertIn('Promise.race([Promise.all(esperas),', descarga)
        # hasta que no falte ninguna de las que llevan ahora o se acabe el tiempo, que cuenta desde que se pulsó
        self.assertIn('if (!faltan || queda <= 0) { return Promise.resolve(); }', descarga)
        self.assertIn('.then(function () { return leeImagenes(hasta); });', descarga)
        self.assertIn('leeImagenes(window.performance.now() + ESPERA_PNG).then(', descarga)
        self.assertLess(descarga.index('leeImagenes(window.performance.now()'), descarga.index('enPng(escala, c)'))
        self.assertRegex(base, r'var ESPERA_PNG = \d{4};')

    def test_un_doble_clic_hace_un_png(self):
        """Un segundo clic mientras se hace el PNG no hace otro, tampoco con las imágenes ya leídas: entonces cy.png va
        en el mismo turno que el primer clic y el segundo llega cuando ya ha acabado. Cuenta cuándo se pulsó (su
        timeStamp), no si hay uno en marcha al llegar, y se apunta cuándo acaba al final, después de cy.png."""
        base = codigo('conexiones/mapa.js')
        desde = base.index('function descarga(')
        descarga = base[desde:base.index('// ------', desde)]
        self.assertIn("else if (accion === 'png') { descarga(ev.timeStamp); }", base)
        self.assertIn('if (descargando || (cuando && cuando < descargado)) { return; }', descarga)
        self.assertIn('var acaba = function () { descargando = false; descargado = window.performance.now(); };',
                      descarga)
        self.assertLess(descarga.index('enPng(escala, c)'), descarga.index('}).then(acaba, acaba);'))
        self.assertEqual(descarga.count('descargando = false'), 1)

    def test_una_imagen_por_capa(self):
        """La figura de un nodo va en capas compartidas (lo de en medio, los aros de sus insignias y lo de dentro de
        cada una), no una imagen por combinación; y las propiedades de la imagen, una por capa (si no, las demás capas
        irían con las de por defecto). Solo los aros llevan siempre el color del nodo: un logo con el de su marca y
        unas iniciales son una imagen para todos los tipos de máquina."""
        base = codigo('conexiones/mapa.js')
        js = codigo('conexiones/mapa-buscar.js')
        self.assertIn("var capas = [capa('g|' + partes[0], colorDe(partes[0], color, c), c, function (ctx) {", base)
        self.assertIn("capas.push(capa('a|' + izq + '|' + der, color, c, function (ctx) {", base)
        self.assertIn("capas.push(capa('i|' + partes[1], colorDe(partes[1], color, c), c, function (ctx) {", base)
        self.assertIn("capas.push(capa('d|' + partes[2] + '|' + partes[3], "
                      "partes[2] ? colorDe(partes[2], color, c) : '', c,", base)
        # el aro (con el color del nodo) solo en aro(); lo de dentro, sin él
        dentro = base[base.index('function dentro('):base.index('function capa(')]
        self.assertNotIn('strokeStyle', dentro)
        self.assertEqual(base.count('ctx.lineWidth = NODO * 0.034;'), 1)
        self.assertIn("'background-image': 'data(img)', 'background-fit': porCapa('none'),", base)
        self.assertIn("'background-image-containment': porCapa('over')", base)
        self.assertEqual(base.count("'background-image': "), 1)
        self.assertNotIn("'background-image'", js)
        self.assertIn("mapa.fondo('144%')", js)
        self.assertIn('tallaFondo(46 * AMPLIA)', base)
        self.assertIn('tallaFondo(54 * AMPLIA)', base)
        capas = int(re.search(r'CAPAS = (\d+);', base).group(1))
        self.assertEqual(capas, 4)

    def test_cada_funcion_una_vez(self):
        """Dos funciones con el mismo nombre en un script: la de abajo sustituye a la de arriba en todo él, sin
        aviso."""
        for ruta in ('conexiones/mapa.js', 'conexiones/mapa-buscar.js'):
            nombres = re.findall(r'\bfunction ([A-Za-z_$][\w$]*)\s*\(', codigo(ruta))
            with self.subTest(ruta):
                self.assertGreater(len(nombres), 20)
                self.assertEqual(sorted({n for n in nombres if nombres.count(n) > 1}), [])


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
        # el texto, sin los saltos de línea del párrafo
        guia = ' '.join(guia.split())
        for texto in ('«forti gate», «fortigate» y «Forti-Gate»', '**varias palabras, todas**', '**IP entera**',
                      '**IPs, por su principio**', '**MACs, escritas de cualquier forma**', 'desde 4 cifras', 'desde 6',
                      '**Se colocan en lo que se ve**, sin pisarse, sin tapar lo hallado y nunca debajo de la nota ni '
                      'del panel', '«Son muchas para ver sus nombres: acércate o afina la búsqueda»',
                      'con un icono más pequeño', 'Al cambiar el tamaño del mapa',
                      '**no salen en el mapa**',
                      f'las {mapa_buscar.LIMITE_FUERA} primeras', '«fuera de los filtros»', '«sin ubicación»',
                      '«retirada»', '«ubicación retirada»', '«sede retirada»', 'la de su anfitrión', '**Esc**',
                      'quita la búsqueda', 'Buscar quita la red resaltada', 'desde el nivel en el que se esté',
                      'debajo del aviso de las redes', 'las redes y sus líneas salen atenuadas',
                      '**Al acercarse o alejarse**', 'cuando se para un momento (si cambia de nivel, en seguida)',
                      'Con la rueda, eso se hace una vez, cuando el zoom lleva un momento parado, y no a cada paso'):
            with self.subTest(texto):
                self.assertIn(texto, guia)
        # la nota cuando no caben todas, como la escribe mapa-buscar.js (con un número de ejemplo)
        self.assertRegex(guia, r'«Son muchas para verlas todas: \d+ no caben en la pantalla; acércate o afina la '
                               r'búsqueda»')
        # la imagen, del lado de mapa.js
        lado = re.search(r'var LADO_PNG = (\d+),', codigo('conexiones/mapa.js')).group(1)
        self.assertIn(f'**Descargar PNG** guarda el mapa entero como imagen, tal como se ve en ese nivel, de hasta '
                      f'{lado} píxeles de lado', guia)
        indice = (GUIA / 'README.md').read_text(encoding='utf-8')
        self.assertIn('cómo buscar máquinas en él', indice)
