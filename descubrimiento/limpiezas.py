"""
Lo que la limpieza diaria borra del descubrimiento. Cada función recibe el momento de la limpieza y devuelve
cuántas filas ha borrado; nucleo las descubre solas (LIMPIEZAS).
"""
from datetime import timedelta

import pghistory

from .models import EquipoDescubierto, EstadoDescubierto

DIAS_PENDIENTE = 30
DIAS_IGNORADO = 180


def equipos_descubiertos_que_no_se_ven(ahora):
    """Equipos descubiertos pendientes que no se ven desde hace 30 días e ignorados que no se ven desde hace 180

    Los dados de alta y los asociados no se borran nunca: dicen de dónde salió cada máquina.
    """
    viejos = (EquipoDescubierto.objects.filter(estado=EstadoDescubierto.PENDIENTE,
                                               ultima_vez__lt=ahora - timedelta(days=DIAS_PENDIENTE))
              | EquipoDescubierto.objects.filter(estado=EstadoDescubierto.IGNORADO,
                                                 ultima_vez__lt=ahora - timedelta(days=DIAS_IGNORADO)))
    with pghistory.context(motivo=f'Limpieza: pendiente sin verse en {DIAS_PENDIENTE} días o ignorado sin verse en '
                                  f'{DIAS_IGNORADO}.'):
        _, borrados = viejos.delete()
    return borrados.get(EquipoDescubierto._meta.label, 0)


LIMPIEZAS = [equipos_descubiertos_que_no_se_ven]
