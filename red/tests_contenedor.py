from nucleo.pruebas import PruebaWeb


class LibresDeUnContenedor(PruebaWeb):
    def test_no_dice_que_no_quedan_libres(self):
        # un segmento que agrupa otros no busca sus libres: antes decía «No queda ninguna libre»
        r = self.abre(self.d.contenedor.get_absolute_url())
        self.assertContains(r, 'Agrupa otros segmentos')
        self.assertNotContains(r, 'No queda ninguna libre')
        self.assertNotContains(r, 'en 0 tramos')

    def test_uno_normal_sigue_listando_sus_libres(self):
        r = self.abre(self.d.segmento.get_absolute_url())
        self.assertContains(r, 'Clic en un tramo para registrar su primera dirección')
        self.assertNotContains(r, 'Agrupa otros segmentos')
