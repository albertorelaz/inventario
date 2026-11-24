"""Pruebas de la revisión de la interfaz en las páginas de red."""
from nucleo.pruebas import PruebaWeb


class FichaDeSegmento(PruebaWeb):
    def test_enlaces_en_singular_con_una_sola_candidata_o_un_solo_aviso(self):
        # salía «Las 1 candidatas» y «Los 1 sin revisar»
        r = self.abre(self.d.segmento.get_absolute_url())
        self.assertContains(r, 'La candidata')
        self.assertContains(r, 'El aviso sin revisar')
        self.assertNotContains(r, 'Las 1 ')
        self.assertNotContains(r, 'Los 1 ')
