"""Pruebas de la revisión de la interfaz en las páginas del escáner."""
from django.urls import reverse

from nucleo.pruebas import PruebaWeb


class Leyendas(PruebaWeb):
    def test_leyendas_genericas_y_con_todos_los_tipos_de_aviso(self):
        # las leyendas hablaban de las redes de una instalación concreta y no explicaban el aviso P
        for url in (reverse('escaner:escaner'), reverse('escaner:conflictos')):
            with self.subTest(url=url):
                r = self.abre(url)
                self.assertNotContains(r, 'detrás del')       # ninguna red de una instalación concreta
        self.assertContains(self.abre(reverse('escaner:escaner')), 'P · Puerto nuevo abierto')
