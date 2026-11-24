"""
Lo que la limpieza diaria borra del escáner (nucleo las encuentra en LIMPIEZAS: cada una, f(ahora), devuelve cuántas
filas ha borrado):

- los avistamientos (el histórico de respuestas de las IPs) que acabaron hace más de «Días que se guardan los
  avistamientos» de Ajustes (365 si no se cambia). Un periodo que sigue abierto (la IP sigue respondiendo) no se borra
  aunque empezara antes: cuenta cuándo acabó.

Los avistamientos no van al historial de cambios, así que se borran de una vez, sin pasar por cada fila.
"""
from datetime import timedelta

from .models import Avistamiento

DIAS_AVISTAMIENTOS = 365        # el de siempre (el de Ajustes, si no lo tiene o no vale)


def dias_avistamientos(ajustes=None):
    """Los días que se guardan los avistamientos, de Ajustes (de 1 en adelante; si no, el de siempre)."""
    from nucleo.models import Ajustes
    valor = getattr(Ajustes.actuales() if ajustes is None else ajustes, 'dias_avistamientos', DIAS_AVISTAMIENTOS)
    return valor if isinstance(valor, int) and not isinstance(valor, bool) and valor >= 1 else DIAS_AVISTAMIENTOS


def avistamientos_antiguos(ahora):
    """Avistamientos que acabaron hace más de los días de Ajustes."""
    return Avistamiento.objects.filter(hasta__lt=ahora - timedelta(days=dias_avistamientos())).delete()[0]


LIMPIEZAS = [avistamientos_antiguos]
