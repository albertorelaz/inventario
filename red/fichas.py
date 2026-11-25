"""
Lo que la red añade a la ficha de la máquina: la pestaña «Puertos abiertos», con los que no están cerrados de todas
sus IPs (la máquina de un puerto se calcula: la de su IP).
"""
from django.urls import reverse


def pestana_puertos(maquina):
    """La pestaña de Maquina.pestanas_extra(): la lista de puertos de la máquina dentro de su ficha
    (maquinas.vistas.MaquinaPuertos) y cuántos no están cerrados, con una sola consulta para todas sus IPs."""
    from .models import EstadoPuerto, PuertoAbierto
    abiertos = PuertoAbierto.objects.filter(ip__maquina=maquina).exclude(estado=EstadoPuerto.CERRADO).count()
    return ('puertos', 'Puertos abiertos', reverse('maquinas:maquina_puertos', args=[maquina.pk]), abiertos)
