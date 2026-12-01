"""
Lo que la comprobación de datos lista de las sedes y las ubicaciones (nucleo/registros.py las encuentra en
COMPROBACIONES: cada una devuelve [(objeto, texto)]; su título, la primera línea de su docstring). Cada una es una sola
consulta, haya las filas que haya, y una fila deja de salir en cuanto se corrige.

Son los nombres que las plantillas no pueden citar porque llevan uno de sus separadores (ubicaciones.rutas): el « · »
que separa la sede de la ruta («Sede central · Edificio B / Planta 1») y la « / » que separa cada nivel. La web ya no
deja escribirlos (Sede.clean y Ubicacion.clean), pero pueden estar en la base (lo que se guardó antes de esa regla, o
lo cambiado sin pasar por el formulario).
"""
from django.db.models.functions import Lower, Trim

from .models import BARRA_DE_NIVEL, PUNTO_DE_SEDE, SEPARA_NIVELES, SEPARA_SEDE, Sede, Ubicacion


def sedes_con_punto():
    """Sedes con « · » en el nombre

    En las plantillas, el « · » entre espacios separa la sede de la ruta de una ubicación («Sede central · Planta 1»):
    una sede que lo lleva no se puede citar. Cámbialo por un guion en su ficha y deja de salir aquí.
    """
    # la misma regla que Sede.clean (sobre el nombre sin los espacios de los extremos)
    salida = []
    for sede in (Sede.objects.alias(nombre_limpio=Trim('nombre'))
                 .filter(nombre_limpio__regex=PUNTO_DE_SEDE.pattern).order_by(Lower('nombre'), 'pk')):
        salida.append((sede, f'Su nombre «{sede.nombre.strip()}» lleva «{SEPARA_SEDE.strip()}» entre espacios, que en '
                             'las plantillas separa la sede de la ruta de una ubicación («Sede central'
                             f'{SEPARA_SEDE}Planta 1»): cámbialo por un guion.'))
    return salida


def ubicaciones_con_barra():
    """Ubicaciones con « / » en el nombre

    En las plantillas, la « / » con un espacio a algún lado separa cada nivel de la ruta de una ubicación («Edificio B
    / Planta 1»): una ubicación que la lleva en su nombre no se puede citar. Cámbiala por un guion en su ficha (pegada
    a las dos palabras, como en «Sala E/S», sí vale) y deja de salir aquí.
    """
    # la misma regla que Ubicacion.clean (sobre el nombre sin los espacios de los extremos)
    salida = []
    for ubicacion in (Ubicacion.objects.alias(nombre_limpio=Trim('nombre'))
                      .filter(nombre_limpio__regex=BARRA_DE_NIVEL.pattern).select_related('sede')
                      .order_by(Lower('sede__nombre'), 'ruta', 'pk')):
        salida.append((ubicacion, f'Su nombre «{ubicacion.nombre.strip()}» (en {ubicacion.sede.nombre}) lleva '
                                  f'«{SEPARA_NIVELES.strip()}», que en las plantillas separa cada nivel de la ruta '
                                  f'(«Edificio B{SEPARA_NIVELES}Planta 1»): cámbiala por un guion.'))
    return salida


COMPROBACIONES = [sedes_con_punto, ubicaciones_con_barra]
