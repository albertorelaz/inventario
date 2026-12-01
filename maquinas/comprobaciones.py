"""
Lo que la comprobación de datos lista de las máquinas (nucleo/registros.py las encuentra en COMPROBACIONES: cada una
devuelve [(objeto, texto)]; su título, la primera línea de su docstring).

Son cosas que la web y la importación ya no dejan escribir, pero que pueden venir de antes: la migración no las cambia
porque no sabe cuál de las dos cosas está mal (la virtual con otro clúster que su anfitrión sí la cambia, con su nota:
la lista la de nucleo, que busca «(migración)» en los Comentarios).
"""
from django.db.models import F, Q

from .models import Maquina, TipoCategoria, TipoMaquina


def virtuales_mal_alojadas():
    """Máquinas virtuales alojadas en algo que no es un equipo físico de tipo Servidor

    Una virtual solo se aloja en un equipo físico de una categoría de tipo Servidor (normalmente un hipervisor): esta
    está alojada en otra virtual o en un equipo de otro tipo. Corrige su «Alojada en» o la categoría del anfitrión.
    """
    malas = (Maquina.objects.filter(host__isnull=False)
             .filter(~Q(host__tipo=TipoMaquina.FISICA) | ~Q(host__categoria__tipo=TipoCategoria.SERVIDOR)
                     | Q(host__categoria__isnull=True))
             .select_related('host__categoria').order_by('nombre', 'pk'))
    salida = []
    for m in malas:
        if m.host.tipo != TipoMaquina.FISICA:
            que = 'otra máquina virtual'
        elif m.host.categoria_id:
            que = f'un equipo de la categoría «{m.host.categoria}», que no es de tipo Servidor'
        else:
            que = 'un equipo sin categoría'
        salida.append((m, f'Está alojada en «{m.host}», {que}.'))
    return salida


def fisicas_con_cluster_que_no_son_servidores():
    """Equipos físicos con clúster que no son de una categoría de tipo Servidor

    El clúster de un equipo físico dice de qué grupo de hipervisores es: solo tiene sentido en los servidores. Quítale
    el clúster o cámbiale la categoría.
    """
    malas = (Maquina.objects.filter(tipo=TipoMaquina.FISICA, cluster__isnull=False)
             .filter(~Q(categoria__tipo=TipoCategoria.SERVIDOR) | Q(categoria__isnull=True))
             .select_related('categoria', 'cluster').order_by('nombre', 'pk'))
    return [(m, f'Es del clúster «{m.cluster}» y su categoría es '
                + (f'«{m.categoria}», que no es de tipo Servidor.' if m.categoria_id else 'ninguna.'))
            for m in malas]


def ubicaciones_de_otra_sede():
    """Máquinas cuya ubicación es de otra sede

    Su sede dice una y su ubicación está en otra: una de las dos está mal (la web ya no deja guardarla así).
    """
    malas = (Maquina.objects.filter(sede__isnull=False, ubicacion__isnull=False)
             .exclude(ubicacion__sede=F('sede')).select_related('sede', 'ubicacion__sede').order_by('nombre', 'pk'))
    return [(m, f'Su sede es «{m.sede}» y su ubicación, «{m.ubicacion.texto_completo()}».') for m in malas]


COMPROBACIONES = [virtuales_mal_alojadas, fisicas_con_cluster_que_no_son_servidores, ubicaciones_de_otra_sede]
