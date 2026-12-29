"""
Lo que la limpieza diaria borra de las sondas (nucleo las encuentra en LIMPIEZAS: cada una, f(ahora), devuelve cuántas
filas ha borrado):

- los informes que llegaron hace más de DIAS_INFORMES días y ya no están por apuntar: lo que traían ya está en el
  inventario (y en su historial), y el informe solo sirve para ver en la ficha de la sonda qué pasó con él. Los que
  siguen por apuntar no se tocan aquí: si llevan más de un día, el descubrimiento los descarta (sondas/aplica.py).

Los informes no van al historial de cambios, así que se borran de una vez, sin pasar por cada fila.
"""
from datetime import timedelta

from .models import EstadoInforme, ReporteSonda

DIAS_INFORMES = 30


def informes_antiguos(ahora):
    """Informes de las sondas de hace más de 30 días, ya apuntados o descartados"""
    return (ReporteSonda.objects.filter(recibido__lt=ahora - timedelta(days=DIAS_INFORMES))
            .exclude(estado=EstadoInforme.PENDIENTE).delete()[0])


LIMPIEZAS = [informes_antiguos]
