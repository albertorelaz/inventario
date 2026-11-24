"""
Lo que la limpieza diaria hace con las importaciones (nucleo/registros.py las encuentra en LIMPIEZAS: cada una,
f(ahora), devuelve cuántas filas ha borrado o descartado):

- las que nadie ha importado en DIAS_SIN_IMPORTAR días (30) se descartan: se borra el fichero subido (lleva datos
  personales) y se quedan como «Descartada», con quién la subió y cuándo. La página de importar lo sigue haciendo al
  abrirse, por si la limpieza diaria no está en marcha.
"""
from .models import Importacion


def importaciones_sin_importar(ahora):
    """Importaciones que nadie importó en 30 días (se descartan)"""
    return Importacion.descarta_antiguas(ahora)


LIMPIEZAS = [importaciones_sin_importar]
