"""
Lo que la comprobación de datos lista de las personas (nucleo/registros.py las encuentra en COMPROBACIONES: cada una
devuelve [(objeto, texto)]; su título, la primera línea de su docstring).

Lo que se quitó o renombró al hacer el Excel de inventario (el login o el correo que se quedó otra persona, el nombre
de un grupo que solo cambiaba en mayúsculas) lo lista la de nucleo, que busca la nota «… (migración)» en los
Comentarios de cualquier tabla: aquí no se repite.
"""
from django.db.models import Q

from .models import NO_VA_EN_EL_LOGIN, Contacto, _y


def logins_que_la_web_no_admite():
    """Personas con un login que la web no admite

    Su login lleva espacios, comas o puntos y comas: la web no lo deja escribir, pero el Excel de inventario lo carga
    tal cual, porque cambiarlo a ciegas rompería el enlace con su cuenta y con los ficheros que lo usan. Mientras no
    se corrija, esa persona no se puede volver a guardar desde la web: corrígelo en su ficha y deja de salir aquí.
    """
    # el docstring sale en la página: la primera línea, de título; el resto, de explicación
    lleva = Q()
    for caracter in NO_VA_EN_EL_LOGIN:
        lleva |= Q(login__contains=caracter)
    salida = []
    for persona in Contacto.objects.filter(lleva).order_by('nombre', 'pk'):
        sobran = [texto for caracter, texto in NO_VA_EN_EL_LOGIN.items() if caracter in persona.login]
        salida.append((persona, f'Su login «{persona.login}» lleva {_y(sobran)}: quítalos en su ficha.'))
    return salida


COMPROBACIONES = [logins_que_la_web_no_admite]
