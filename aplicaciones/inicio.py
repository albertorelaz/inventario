"""Lo del catálogo de software en Inicio (nucleo/pendientes.py): lo que está instalado y ya no tiene soporte."""
from django.utils import timezone

from nucleo.ficha import url_de
from nucleo.tarjetas import puede_ver

from .filtros import instalado
from .models import Software


def sin_soporte_instalado(peticion):
    """Los programas del catálogo con el fin de soporte ya pasado que están instalados en alguna máquina sin retirar.
    Solo a quien puede ver el catálogo de software."""
    if not puede_ver(peticion, Software):
        return None
    n = Software.objects.filter(instalado(), fin_soporte__lt=timezone.localdate()).count()
    return {'texto': 'Software sin soporte instalado', 'n': n, 'color': 'orange',
            'url': url_de(Software, 'lista') + '?sin_soporte=true&instalado=true'}


PENDIENTES = [sin_soporte_instalado]
