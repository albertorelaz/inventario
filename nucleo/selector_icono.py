"""
El campo para elegir un icono de Tabler (el de un tipo de ubicación, el de un tipo de periférico...): se escribe su
nombre y salen debajo los iconos que coinciden, de todos los que carga la aplicación, para elegir uno con un clic. A
la izquierda se ve el elegido. La lista de iconos sale de la propia hoja de estilos de Tabler Icons que ya carga la
página: siempre son los de la versión instalada y no hay que mandar miles de nombres en cada formulario.
"""
from django import forms


class SelectorIcono(forms.TextInput):
    template_name = 'nucleo/inc/selector_icono.html'

    def __init__(self, attrs=None):
        super().__init__({'autocomplete': 'off', 'spellcheck': 'false',
                          'placeholder': 'Busca un icono (en inglés): server, school, building…', **(attrs or {})})
