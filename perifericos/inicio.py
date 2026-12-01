"""Lo de los periféricos en Inicio (nucleo/pendientes.py): las garantías que caducan pronto."""
from nucleo.ficha import url_de
from nucleo.pendientes import caduca_pronto
from nucleo.tarjetas import puede_ver, sin_retirados

from .models import Periferico


def garantias(peticion):
    """Los periféricos sin retirar cuya garantía acaba entre hoy y los días de aviso de Ajustes (como los de las
    máquinas), con el enlace al filtro Garantía «pronto» de la lista."""
    if not puede_ver(peticion, Periferico):
        return None
    return {'texto': 'Garantías de periféricos que caducan pronto', 'color': 'orange',
            'url': url_de(Periferico, 'lista') + '?garantia=pronto',
            'n': sin_retirados(Periferico.objects.filter(caduca_pronto('fin_garantia'))).count()}


PENDIENTES = [garantias]
