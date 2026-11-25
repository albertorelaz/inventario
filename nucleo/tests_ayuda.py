"""
La ayuda de cada página (qué significa cada color, cada aviso, cómo funciona): en un panel a la derecha
(nucleo/inc/ayuda.html) que se abre con el botón «Ayuda» de la cabecera, y no en un bloque arriba de la página.
"""
import re

from django.contrib.staticfiles import finders
from django.urls import reverse

from .pruebas import PruebaWeb


class Ayuda(PruebaWeb):
    def paginas(self):
        d = self.d
        # (dirección, clave del panel, un texto de su ayuda)
        return [
            (reverse('escaner:escaner'), 'avisos', 'P · Puerto nuevo abierto'),
            (reverse('escaner:segmento_avisos', args=[d.segmento.pk]), 'avisos', 'Cómo cambia el estado de una IP'),
            (reverse('escaner:conflictos'), 'conflictos', 'Los tres tipos (en los últimos 7 días)'),
            (reverse('escaner:segmento_conflictos', args=[d.segmento.pk]), 'conflictos', 'IP duplicada (a la vez)'),
            (reverse('escaner:segmento_cambios', args=[d.segmento.pk]), 'cambios', 'Qué significa cada cambio'),
            (reverse('red:direccionip_lista'), 'ips', 'Estado de cada IP'),
            (d.segmento.get_absolute_url(), 'ips', 'Actividad (columna «Act.»)'),
            (reverse('red:segmento_ips', args=[d.segmento.pk]), 'ips', 'Ocupada aunque no responda'),
            (d.ip_pc.get_absolute_url(), 'ips', 'Estado de cada IP'),
            (reverse('importacion:inicio'), 'importar', 'Cómo funciona'),
        ]

    def test_cada_pagina_con_su_boton_y_su_panel(self):
        for url, clave, texto in self.paginas():
            with self.subTest(url=url):
                html = self.abre(url).content.decode()
                # el botón, en la cabecera, con lo que necesita el teclado y el lector de pantalla
                boton = re.search(r'<button[^>]*class="btn inv-boton-ayuda"[^>]*>', html, re.S).group(0)
                self.assertIn(f'aria-controls="ayuda-{clave}"', boton)
                self.assertIn('aria-expanded="false"', boton)
                self.assertIn('data-bs-toggle="offcanvas"', boton)
                self.assertLess(html.index('class="btn inv-boton-ayuda"'), html.index('class="page-body"'))
                # el panel, a la derecha y cerrado; no tapa ni bloquea la página
                panel = re.search(rf'<div class="offcanvas offcanvas-end inv-ayuda"[^>]*id="ayuda-{clave}"[^>]*>', html,
                                  re.S).group(0)
                self.assertNotIn(' show', panel)
                self.assertIn('data-bs-backdrop="false"', panel)
                self.assertIn(f'data-inv-ayuda="{clave}"', panel)
                self.assertIn('aria-label="Cerrar la ayuda"', html)
                # el texto de la ayuda está en el panel, y no en el contenido de la página
                contenido = html[html.index('class="page-body"'):]
                self.assertIn(texto, html[html.index(f'id="ayuda-{clave}"'):html.index('class="page-body"')])
                self.assertNotIn(texto, contenido)
                # sin el bloque de antes, arriba de la página
                self.assertNotIn('inv-guia', html)
                self.assertNotIn('<details class="card', contenido[:600])

    def test_un_solo_panel_por_pagina(self):
        for url, clave, _ in self.paginas():
            with self.subTest(url=url):
                self.assertEqual(self.abre(url).content.decode().count('class="btn inv-boton-ayuda"'), 1)

    def test_las_paginas_sin_ayuda_no_tienen_boton(self):
        for url in (reverse('inicio'), self.d.pc.get_absolute_url(), reverse('maquinas:mac_lista')):
            with self.subTest(url=url):
                self.assertNotContains(self.abre(url), 'inv-boton-ayuda')

    def test_los_estados_con_su_explicacion_y_los_dias_de_ajustes(self):
        html = self.abre(reverse('red:direccionip_lista')).content.decode()
        for texto in ('Asignada', 'Revisar', 'Candidata a liberar', 'Reservada', 'Conflicto de IP', 'DHCP dinámico',
                      'Libre', 'Ocupada aunque no responda', 'Ha respondido en los últimos'):
            self.assertIn(texto, html)

    def test_sin_codigo_en_la_pagina_y_con_su_javascript(self):
        html = self.abre(reverse('escaner:escaner')).content.decode()
        self.assertNotRegex(html, r'<button[^>]*inv-boton-ayuda[^>]*onclick')
        with open(finders.find('inventario/inventario.js'), encoding='utf-8') as f:
            js = f.read()
        self.assertIn("'.offcanvas[data-inv-ayuda]'", js)
        self.assertIn("'inv-ayuda-' + panel.dataset.invAyuda", js)
        self.assertIn("ev.key !== 'Escape'", js)
        self.assertIn("setAttribute('aria-expanded'", js)
        self.assertNotIn('recuerdaLeyendas', js)
        with open(finders.find('inventario/inventario.css'), encoding='utf-8') as f:
            css = f.read()
        self.assertIn('body.inv-con-ayuda .page-wrapper', css)
        self.assertIn('@media (max-width: 575.98px) { .inv-ayuda { --inv-ancho-ayuda: 100vw; } }', css)
