from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb
from personas.models import Contacto


class Formulario(PruebaWeb):
    def test_el_alta_y_la_edicion_tienen_sus_campos(self):
        # el campo «grupos» (departamentos) tapaba los bloques del formulario: salía sin ningún campo
        for url in (url_de(Contacto, 'nuevo'), url_de(Contacto, 'editar', self.d.lucia.pk)):
            r = self.abre(url)
            for campo in ('nombre', 'login', 'correo', 'grupos'):
                self.assertContains(r, f'name="{campo}"', msg_prefix=f'{url} {campo}')
