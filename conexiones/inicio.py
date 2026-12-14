"""Lo de las conexiones en Inicio (nucleo/pendientes.py): cuántos enlaces sugeridos hay por revisar."""
from django.urls import reverse

from nucleo.tarjetas import puede_ver

from .models import Enlace


def enlaces_sugeridos(peticion):
    """Los enlaces sugeridos (conexiones/sugerencias.py), con el enlace a su página. Solo a quien puede ver los
    enlaces."""
    if not puede_ver(peticion, Enlace):
        return None
    from .sugerencias import sugerencias
    return {'texto': 'Enlaces sugeridos por revisar', 'color': 'azure', 'url': reverse('conexiones:sugerencias'),
            'n': len(sugerencias())}


PENDIENTES = [enlaces_sugeridos]
