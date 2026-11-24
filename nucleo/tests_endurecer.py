"""Lo que se ha cerrado después de la auditoría de seguridad (los «menores» que quedaban)."""
from django.conf import settings
from django.urls import reverse

from .ficha import url_de
from .models import Etiqueta
from .pruebas import PruebaWeb


class Endurecer(PruebaWeb):
    def test_no_se_puede_pedir_la_tabla_entera_de_golpe(self):
        r = self.abre(reverse('maquinas:maquina_lista') + '?per_page=1000000')
        self.assertEqual(r.context['table'].paginator.per_page, 500)
        r = self.abre(reverse('maquinas:maquina_lista') + '?per_page=20')
        self.assertEqual(r.context['table'].paginator.per_page, 20)

    def test_el_color_de_una_etiqueta_es_hexadecimal(self):
        r = self.client.post(url_de(Etiqueta, 'nuevo'), {'nombre': 'Mala', 'color': 'url(x)'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('color', r.context['form'].errors)
        self.client.post(url_de(Etiqueta, 'nuevo'), {'nombre': 'Buena', 'color': '2196F3'})
        self.assertEqual(Etiqueta.objects.get(nombre='Buena').color, '2196f3')

    def test_la_cookie_de_csrf_no_la_lee_javascript(self):
        self.assertTrue(settings.CSRF_COOKIE_HTTPONLY)

    def test_politica_de_contenido(self):
        r = self.abre('/')
        politica = r.headers['Content-Security-Policy']
        for trozo in ("default-src 'self'", "frame-ancestors 'none'", "object-src 'none'", "form-action 'self'"):
            self.assertIn(trozo, politica)
