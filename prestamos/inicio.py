"""Lo de los préstamos y las líneas móviles en Inicio (nucleo/pendientes.py): los préstamos vencidos y las líneas por
renovar."""
from nucleo.ficha import url_de
from nucleo.tarjetas import puede_ver

from .models import LineaMovil, Prestamo


def vencidos(peticion):
    """Los préstamos sin devolver con la devolución prevista ya pasada; el que no tiene devolución prevista no vence
    nunca. En rojo: hay que reclamarlos."""
    if not puede_ver(peticion, Prestamo):
        return None
    return {'texto': 'Préstamos vencidos', 'n': Prestamo.objects.vencidos().count(), 'color': 'red',
            'url': url_de(Prestamo, 'lista') + '?estado=vencido'}


def lineas_por_renovar(peticion):
    """Las líneas que no están de baja con el fin de permanencia de hoy a los días de aviso de Ajustes (las que ya lo
    pasaron no cuentan). Siempre en naranja: una permanencia que acabó no caduca (LineaMovil.caducadas va vacía)."""
    if not puede_ver(peticion, LineaMovil):
        return None
    return {'texto': 'Líneas por renovar', 'n': LineaMovil.por_renovar().count(), 'color': 'orange',
            'url': url_de(LineaMovil, 'lista') + '?situacion=renovar'}


PENDIENTES = [vencidos, lineas_por_renovar]
