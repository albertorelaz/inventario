"""
Lo que las conexiones añaden a la ficha de una máquina (tarjetas de nucleo/tarjetas.py): «Enlaces sugeridos», los
cables que seguramente tiene y no están apuntados (conexiones/sugerencias.py), con sus botones. Solo sale si hay
alguno y a quien puede ver los enlaces.
"""
from django.urls import reverse

from nucleo.tarjetas import TOPE, Tarjeta, puede_ver

from .models import Enlace


def enlaces_sugeridos(maquina, peticion):
    if not puede_ver(peticion, Enlace):
        return None
    from .sugerencias import de_maquina, sugerencias
    suyas = de_maquina(sugerencias(), maquina)
    if not suyas:
        return None
    return {'filas': suyas[:TOPE], 'n': len(suyas), 'mas': max(0, len(suyas) - TOPE),
            'url': f'{reverse("conexiones:sugerencias")}?maquina={maquina.pk}',
            'puede_crear': peticion.user.has_perm('conexiones.add_enlace')}


TARJETAS = [Tarjeta('maquinas.Maquina', 'conexiones/inc/maquina_sugerencias.html', enlaces_sugeridos, orden=60)]
