"""Lo de las máquinas en Inicio (nucleo/pendientes.py): las garantías que caducan pronto."""
from nucleo.ficha import url_de
from nucleo.pendientes import caduca_pronto
from nucleo.tarjetas import puede_ver, sin_retirados

from .models import Maquina


def garantias(peticion):
    """Las máquinas sin retirar cuya garantía acaba entre hoy y los días de aviso de Ajustes. Las ya vencidas no
    cuentan: un equipo viejo fuera de garantía es lo normal. El enlace va al filtro Garantía «pronto» de la lista."""
    if not puede_ver(peticion, Maquina):
        return None
    return {'texto': 'Garantías de máquinas que caducan pronto', 'color': 'orange',
            'url': url_de(Maquina, 'lista') + '?garantia=pronto',
            'n': sin_retirados(Maquina.objects.filter(caduca_pronto('fin_garantia'))).count()}


PENDIENTES = [garantias]
