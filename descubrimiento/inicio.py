"""Lo del descubrimiento en Inicio (nucleo/pendientes.py): cuántos equipos descubiertos y cuántas apps encontradas esperan
a que alguien los revise."""
from nucleo.ficha import url_de
from nucleo.tarjetas import puede_ver

from . import encontradas
from .models import EquipoDescubierto, EstadoDescubierto, WebEncontrada


def descubiertos_pendientes(peticion):
    """Los equipos descubiertos pendientes de revisar, con el enlace a la cola, que sin filtros abre los pendientes.
    Solo a quien puede verlos."""
    if not puede_ver(peticion, EquipoDescubierto):
        return None
    return {'texto': 'Equipos descubiertos pendientes', 'color': 'yellow', 'url': url_de(EquipoDescubierto, 'lista'),
            'n': EquipoDescubierto.objects.filter(estado=EstadoDescubierto.PENDIENTE).count()}


def webs_por_revisar(peticion):
    """Las apps encontradas por revisar (las nuevas que han respondido como web y no están ya en el inventario), con el
    enlace a la lista, que sin filtros abre esas. Solo a quien puede verlas."""
    if not puede_ver(peticion, WebEncontrada):
        return None
    return {'texto': 'Apps encontradas por revisar', 'color': 'yellow', 'url': url_de(WebEncontrada, 'lista'),
            'n': encontradas.por_revisar(peticion).count()}


PENDIENTES = [descubiertos_pendientes, webs_por_revisar]
