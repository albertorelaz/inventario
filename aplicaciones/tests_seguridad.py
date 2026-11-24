"""
Pruebas de seguridad de las aplicaciones: la «URL de acceso» es texto libre (la escribe cualquiera de «Uso diario» o
llega en una importación), así que solo es un enlace si es una dirección web.
"""
import re

from django.utils.html import escape

from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .models import Aplicacion

RE_ENLACE_PELIGROSO = re.compile(r'href="\s*(javascript|data|vbscript):', re.IGNORECASE)


class EnlacesSeguros(PruebaWeb):
    MALAS = ('javascript:alert(document.cookie)', ' JavaScript:alert(1)', 'data:text/html,<script>alert(1)</script>',
             'vbscript:msgbox(1)')

    def test_una_url_que_no_es_web_no_es_un_enlace(self):
        for url in self.MALAS:
            with self.subTest(url=url):
                app = Aplicacion.objects.create(nombre=f'APP-{len(url)}', url=url)
                for pagina in (app.get_absolute_url(), url_de(Aplicacion, 'lista')):
                    html = self.abre(pagina).content.decode()
                    # el navegador quita los espacios del principio: « JavaScript:» también ejecutaría código
                    self.assertIsNone(RE_ENLACE_PELIGROSO.search(html), pagina)
                    self.assertNotIn('<script>alert', html)
                    self.assertIn(escape(url.strip()), html)            # se ve, como texto
                app.delete()

    def test_una_direccion_web_si(self):
        r = self.abre(self.d.wiki.get_absolute_url())
        self.assertContains(r, '<a href="https://wiki.example.org" target="_blank" rel="noopener">')
        # en mayúsculas también es una dirección web, y en todas partes igual que en minúsculas: en la cabecera y en
        # los datos de la ficha, y en la lista
        app = Aplicacion.objects.create(nombre='MAYUSCULAS', url='HTTPS://intranet.example.org')
        lista = self.abre(url_de(Aplicacion, 'lista')).content.decode()
        for obj in (self.d.wiki, app):
            with self.subTest(url=obj.url):
                enlace = f'href="{obj.url}"'
                self.assertEqual(self.abre(obj.get_absolute_url()).content.decode().count(enlace), 2)
                self.assertEqual(lista.count(enlace), 1)
