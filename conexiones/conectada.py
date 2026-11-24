"""
«Conectada a: switch, puerto» en la ficha de una máquina: la vista más reciente de alguna de sus MACs en un
puerto que no es enlace. Las vistas sin puerto (un puerto interno del switch) no cuentan, ni las que están en un
uplink o troncal hacia otro equipo de red: ahí se ven las MACs de todo lo que va detrás. Una virtual sale donde se
ven sus propias MACs y, si no se han visto, en el puerto de su anfitrión.
"""
from dataclasses import dataclass
from datetime import datetime

from .models import MacVista, PuertosRed


@dataclass
class Conexion:
    switch: object
    puerto: object
    vlan: int | None
    cuando: datetime
    por: object = None          # el anfitrión, si es la suya (una virtual cuyas MACs no se han visto)


def vista_mas_reciente(maquina):
    """La MAC vista más reciente de la máquina en un puerto que no es enlace, o None."""
    from maquinas.models import MAC
    return (MacVista.objects.filter(mac__in=MAC.objects.filter(maquina=maquina).values('direccion'),
                                    puerto__isnull=False)
            .exclude(switch=maquina)
            .filter(~PuertosRed.condicion_es_enlace('puerto__'))
            .select_related('switch__categoria', 'switch__cluster', 'puerto')
            .order_by('-ultima_vez', '-pk').first())


def conectada_a(maquina):
    """Dónde está enchufada (Conexion) o None si no se sabe."""
    vista = vista_mas_reciente(maquina)
    if vista is not None:
        return Conexion(vista.switch, vista.puerto, vista.vlan, vista.ultima_vez)
    if maquina.tipo == 'virtual' and maquina.host_id:
        vista = vista_mas_reciente(maquina.host)
        if vista is not None:
            return Conexion(vista.switch, vista.puerto, vista.vlan, vista.ultima_vez, por=maquina.host)
    return None
