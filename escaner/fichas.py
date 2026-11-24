"""
Lo que el escáner añade a la ficha de la máquina: la tarjeta con los avisos sin revisar de sus IPs y de sus MACs.
No se guarda la máquina en el aviso: se calcula con las IPs y las MACs que tiene hoy, así que el «MAC conocida
en otra IP» de una MAC de B que responde en una IP de A sale en las dos fichas (en la de A por la IP y en la de B por
la MAC).
"""
from django.db.models import Q

TOPE_AVISOS = 50


def avisos_de_maquina(maquina, usuario):
    """{'avisos_escaner': [...], 'avisos_escaner_mas': bool} con los avisos sin revisar de la máquina, del más
    reciente al más antiguo y como mucho TOPE_AVISOS; {} sin permiso para ver las IPs (como las páginas del escáner).
    Solo cuentan sus IPs de la tabla global (el escáner no ve las VRF). Una sola consulta."""
    if not usuario.has_perm('red.view_direccionip'):
        return {}
    from maquinas.models import MAC
    from red.models import DireccionIP, _host

    from .models import Aviso
    ips = DireccionIP.objects.filter(maquina=maquina, vrf__isnull=True).annotate(host=_host('direccion')).values('host')
    macs = MAC.objects.filter(maquina=maquina).values('direccion')
    avisos = list(Aviso.objects.filter(Q(ip__in=ips) | Q(mac__in=macs), revisado__isnull=True)[:TOPE_AVISOS + 1])
    return {'avisos_escaner': avisos[:TOPE_AVISOS], 'avisos_escaner_mas': len(avisos) > TOPE_AVISOS}
