"""Lo de los equipos descubiertos en Inicio (nucleo/pendientes.py): cuántos esperan a que alguien los revise."""
from nucleo.ficha import url_de
from nucleo.tarjetas import puede_ver

from .models import EquipoDescubierto, EstadoDescubierto


def descubiertos_pendientes(peticion):
    """Los equipos descubiertos pendientes de revisar, con el enlace a la cola, que sin filtros abre los pendientes.
    Solo a quien puede verlos."""
    if not puede_ver(peticion, EquipoDescubierto):
        return None
    return {'texto': 'Equipos descubiertos pendientes', 'color': 'yellow', 'url': url_de(EquipoDescubierto, 'lista'),
            'n': EquipoDescubierto.objects.filter(estado=EstadoDescubierto.PENDIENTE).count()}


PENDIENTES = [descubiertos_pendientes]
