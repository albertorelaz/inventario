"""Los plazos del escáner en las plantillas: {% load plazos %}{% plazos as p %} … {{ p.texto_candidata }}."""
from django import template

from escaner.parametros import Plazos

register = template.Library()


@register.simple_tag
def plazos():
    """Los de Ajustes (escaner/parametros.py), leídos una vez por petición."""
    return Plazos()
