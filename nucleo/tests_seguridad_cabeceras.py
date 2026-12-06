"""
Cabeceras y caché del navegador:
- la Content-Security-Policy no deja ejecutar scripts escritos en la página ('unsafe-inline' fuera de script-src), y
  ninguna plantilla lleva un <script> sin src ni un atributo onclick/onchange/onsubmit...;
- lo que ve quien ha entrado no se queda en la caché del navegador (no-store) ni en su almacenamiento (htmx no guarda
  copias de las páginas: «Atrás» las vuelve a pedir; tema.js borra las que guardaba antes), y los estáticos no se dan a
  otras webs;
- HSTS solo si se pide (INVENTARIO_HSTS_SEGUNDOS, con un certificado de confianza), y entonces check --deploy ya no
  calla su aviso.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from .cabeceras import POLITICA
from .pruebas import PruebaWeb

RAIZ = Path(settings.BASE_DIR)
SCRIPT_EN_LINEA = re.compile(r'<script(?![^>]*\bsrc=)[^>]*>', re.I)
MANEJADOR = re.compile(r'\son[a-z]+\s*=', re.I)


def plantillas():
    return sorted(p for p in RAIZ.glob('*/templates/**/*.html') if '.git' not in p.parts)


class PoliticaDeContenido(SimpleTestCase):
    def test_sin_scripts_en_linea(self):
        directivas = dict(d.split(' ', 1) for d in POLITICA.split('; '))
        self.assertEqual(directivas['script-src'], "'self'")
        self.assertNotIn('unsafe-eval', POLITICA)

    def test_imagenes_de_la_aplicacion_y_de_sus_scripts(self):
        """blob: (los iconos del mapa, que hace su script en el navegador), solo en las imágenes."""
        directivas = dict(d.split(' ', 1) for d in POLITICA.split('; '))
        self.assertEqual(directivas['img-src'], "'self' data: blob:")
        self.assertEqual([nombre for nombre, valor in directivas.items() if 'blob:' in valor], ['img-src'])

    def test_ninguna_plantilla_lleva_codigo_en_la_pagina(self):
        """Con script-src 'self' no se ejecutarían: tienen que ir en un .js de static (inventario.js, tema.js)."""
        self.assertGreater(len(plantillas()), 50)
        for plantilla in plantillas():
            texto = plantilla.read_text(encoding='utf-8')
            with self.subTest(plantilla=str(plantilla.relative_to(RAIZ))):
                self.assertEqual(SCRIPT_EN_LINEA.findall(texto), [])
                self.assertEqual(MANEJADOR.findall(texto), [])
                self.assertNotIn('javascript:', texto.lower())
                self.assertNotIn('hx-on', texto)


@override_settings(SECURE_SSL_REDIRECT=False)
class Paginas(PruebaWeb):
    def test_la_politica_en_las_paginas(self):
        for url in ('/', '/cuentas/login/', '/personas/'):
            with self.subTest(url=url):
                politica = self.client.get(url)['Content-Security-Policy']
                self.assertIn("script-src 'self';", politica)

    def test_el_tema_y_los_confirmar_van_en_static(self):
        html = self.abre('/').content.decode()
        self.assertIn('/static/inventario/tema.js', html.split('</head>', 1)[0])
        self.assertIn('data-inv-confirma', (RAIZ / 'escaner/templates/escaner/escaner.html').read_text(encoding='utf-8'))
        js = (RAIZ / 'nucleo/static/inventario/inventario.js').read_text(encoding='utf-8')
        for atributo in ('data-inv-confirma', 'data-inv-envia', 'data-inv-iconos'):
            self.assertIn(atributo, js)

    def test_sin_cache_para_quien_ha_entrado(self):
        for url in ('/', '/personas/', '/personas/exportar/', '/personas/exportar/?formato=csv',
                    self.d.pc.get_absolute_url()):
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                self.assertIn('no-store', r['Cache-Control'])
                self.assertIn('private', r['Cache-Control'])

    def test_htmx_no_guarda_copias_de_las_paginas(self):
        """Al filtrar una lista, htmx cambia la dirección. Sin copias en el navegador (localStorage), «Atrás» vuelve a
        pedir la página de esa dirección: ni lo que se ha visto se queda en el puesto, ni vuelve una copia con los
        filtros de antes en el formulario y los scripts del final de la página ejecutados otra vez (los menús
        «Exportar» y «Columnas» se abrían y se cerraban solos). La configuración va en la cabeza de la página, antes
        de htmx, y no es código (script-src 'self')."""
        for url in ('/', '/maquinas/?categoria_nombre=Firewall'):
            with self.subTest(url=url):
                cabeza, cuerpo = self.abre(url).content.decode().split('</head>', 1)
                meta = re.findall(r'<meta name="htmx-config" content=\'([^\']*)\'>', cabeza)
                self.assertEqual([json.loads(m) for m in meta], [{'historyCacheSize': 0, 'refreshOnHistoryMiss': True}])
                self.assertIn('/static/vendor/htmx/htmx.min.js', cuerpo)

    def test_atras_pide_la_pagina_desde_arriba_y_con_la_cache(self):
        """«Atrás» y «Adelante» a una dirección de htmx: inventario.js pide la página con location.replace() y no deja
        actuar a htmx, cuyo location.reload(true) volvía a la altura de la página de la que se salía (Chrome: a media
        tabla) y, en Firefox, se saltaba la caché (todos los estilos, los scripts y la fuente otra vez). Se registra al
        ejecutarse el script (no en DOMContentLoaded), antes de que htmx ponga window.onpopstate al cargar la página;
        con un # en la dirección, replace() solo iría al ancla: reload(), sin el true."""
        js = (RAIZ / 'nucleo/static/inventario/inventario.js').read_text(encoding='utf-8')
        inicio = js.index("window.addEventListener('popstate', function (ev) {")
        manejador = js[inicio:js.index('\n  });\n', inicio)]
        self.assertIn('if (!ev.state || !ev.state.htmx) { return; }', manejador)
        self.assertIn('ev.stopImmediatePropagation();', manejador)
        self.assertIn('if (location.hash) { location.reload(); } else { location.replace(location.href); }', manejador)
        self.assertNotIn('reload(true)', manejador)
        self.assertLess(inicio, js.index("document.addEventListener('DOMContentLoaded'"))
        cuerpo = self.abre('/maquinas/?categoria_nombre=Firewall').content.decode().split('</head>', 1)[1]
        self.assertIn('<script src="/static/inventario/inventario.js"></script>', cuerpo)

    def test_se_borran_las_copias_que_guardaba_htmx(self):
        """Las copias de las páginas que htmx guardaba en el navegador antes de historyCacheSize 0 (hasta 10 listas
        enteras, con sus nombres, IPs y nºs de serie) se quedaban: htmx solo las borra cuando guarda una entrada del
        historial (al filtrar una lista), no al entrar ni al salir. tema.js, en la cabeza de cada página (también la de
        entrar, a la que lleva «Salir»), las borra."""
        js = (RAIZ / 'nucleo/static/inventario/tema.js').read_text(encoding='utf-8')
        self.assertIn("try { localStorage.removeItem('htmx-history-cache'); } catch (e) {", js)
        self.assertIn('/static/inventario/tema.js', self.abre('/').content.decode().split('</head>', 1)[0])
        self.client.logout()
        cabeza = self.client.get('/cuentas/login/').content.decode().split('</head>', 1)[0]
        self.assertIn('<script src="/static/inventario/tema.js"></script>', cabeza)

    def test_los_estaticos_no_se_dan_a_otras_webs(self):
        self.assertFalse(settings.WHITENOISE_ALLOW_ALL_ORIGINS)


class Hsts(SimpleTestCase):
    def ajustes(self, **entorno):
        """Los ajustes leídos en otro proceso, con ese entorno (se leen al importar config.settings)."""
        codigo = ('import config.settings as s; '
                  'print(s.SECURE_HSTS_SECONDS, s.SILENCED_SYSTEM_CHECKS, s.SESSION_COOKIE_AGE)')
        env = {**os.environ, 'INVENTARIO_SECRET_KEY': 'solo-para-esta-prueba', **entorno}
        return subprocess.run([sys.executable, '-c', codigo], cwd=RAIZ, env=env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def test_apagado_si_no_se_dice(self):
        self.assertEqual(self.ajustes(INVENTARIO_HSTS_SEGUNDOS=''), "0 ['security.W004'] 3600")

    def test_con_la_variable(self):
        """Encendido, check --deploy vuelve a mirar HSTS (no se calla security.W004)."""
        self.assertEqual(self.ajustes(INVENTARIO_HSTS_SEGUNDOS='3600', INVENTARIO_MINUTOS_SESION='30'),
                         '3600 [] 1800')
