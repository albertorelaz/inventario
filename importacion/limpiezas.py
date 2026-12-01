"""
Lo que la limpieza diaria hace con las importaciones (nucleo/registros.py las encuentra en LIMPIEZAS: cada una,
f(ahora), devuelve cuántas filas ha borrado o descartado):

- las que nadie ha importado en DIAS_SIN_IMPORTAR días (30) se descartan: se borra el fichero subido (lleva datos
  personales) y se quedan como «Descartada», con quién la subió y cuándo. La página de importar lo sigue haciendo al
  abrirse, por si la limpieza diaria no está en marcha.
- las tareas de la cola (la importación en segundo plano) que terminaron hace más de Tarea.DIAS_TERMINADAS días (30)
  se borran: la importación conserva su resultado. Las que siguen en la cola o en marcha, no.
"""
from datetime import timedelta

from django.db.models import Q

from .models import Importacion, Tarea


def importaciones_sin_importar(ahora):
    """Importaciones que nadie importó en 30 días (se descartan)"""
    return Importacion.descarta_antiguas(ahora)


def tareas_terminadas(ahora):
    """Tareas de importación terminadas hace más de 30 días (se borran; la importación conserva su resultado)"""
    limite = ahora - timedelta(days=Tarea.DIAS_TERMINADAS)
    return (Tarea.objects.exclude(estado__in=Tarea.ACTIVAS)
            .filter(Q(terminada__lt=limite) | Q(terminada__isnull=True, pedida__lt=limite)).delete())


LIMPIEZAS = [importaciones_sin_importar, tareas_terminadas]
