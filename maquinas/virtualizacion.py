"""
Diagramas de la virtualización: cada clúster con sus hosts (las máquinas físicas del clúster) y, bajo cada host, las
máquinas virtuales alojadas en él (Maquina.host). Se dibujan en el servidor, con HTML y CSS (sin JavaScript).

Manda dónde está alojada cada virtual: sale bajo su host. Su clúster es el de su host (Maquina.save() lo
copia), así que no hay nada que avisar. Las virtuales del clúster sin host van aparte en el mismo diagrama, y también
las que estuvieran en un host de fuera (lo que hubiera de antes y aún no se ha guardado otra vez).
"""
from collections import Counter, defaultdict

from django.db.models import Q

from .models import Cluster, EstadoCluster, EstadoMaquina, Maquina, TipoMaquina

# lo que pinta cada caja: el icono (categoría y, en los hipervisores, la plataforma del clúster) y la IP del title
RELACIONADOS = ('categoria', 'cluster', 'ip_principal', 'sistema_operativo')
# hasta cuántas columnas (hosts, «sin host», «en hosts de fuera») se dibujan colgando del clúster en un árbol
COLUMNAS_EN_ARBOL = 4


def _numero(valor):
    """4.00 -> '4', 2.50 -> '2,5' (vCPU y GB, sin ceros que no dicen nada)."""
    texto = f'{valor:.1f}'.rstrip('0').rstrip('.')
    return texto.replace('.', ',')


def _virtual(vm, cluster, host_sin_cluster=False):
    """Una caja de virtual con su aviso, si su ficha no cuadra con dónde está: una alojada lleva el clúster de su host
    (no se avisa); una sin host, el que se le eligió (el de este diagrama)."""
    aviso = ''
    if not vm.host_id and cluster is not None and vm.cluster_id != cluster.pk:
        aviso = f'Su ficha dice clúster «{vm.cluster}»' if vm.cluster_id else 'Su ficha no tiene clúster'
    return {'m': vm, 'aviso': aviso}


def _host(host, alojadas, cluster):
    """Un host con sus virtuales y lo que tienen asignado entre todas: «3 virtuales · 10 vCPU · 24 de 256 GB»."""
    n = len(alojadas)
    partes = [f'{n} virtual{"es" if n != 1 else ""}']
    cpu = sum(v.cpu or 0 for v in alojadas)
    if cpu:
        partes.append(f'{_numero(cpu)} vCPU')
    memoria_mb = sum(v.memoria_mb or 0 for v in alojadas)
    suya = f'{_numero(host.memoria_mb / 1024)}' if host.memoria_mb else ''     # la del host, también en MB
    if memoria_mb:
        partes.append(f'{_numero(memoria_mb / 1024)}' + (f' de {suya}' if suya else '') + ' GB')
    elif suya:
        partes.append(f'{suya} GB')
    return {'m': host, 'recursos': ' · '.join(partes),
            'vms': [_virtual(v, cluster, host_sin_cluster=cluster is None) for v in alojadas]}


def _diagrama(cluster, hosts, virtuales, clave):
    """
    El diagrama de un clúster (o, con cluster=None, el de los hosts que no son de ningún clúster). `virtuales` puede
    traer de más (la página global pasa todas): aquí se queda con las de sus hosts y las de su clúster.
    """
    ids = {h.pk for h in hosts}
    alojadas = defaultdict(list)
    propias_fuera = []
    for vm in virtuales:
        if vm.host_id in ids:
            alojadas[vm.host_id].append(vm)
        elif cluster is not None and vm.cluster_id == cluster.pk:
            propias_fuera.append(vm)
    cajas = [_host(h, alojadas[h.pk], cluster) for h in hosts]
    sin_host = [_virtual(v, cluster) for v in propias_fuera if not v.host_id]
    fuera = [_virtual(v, cluster) for v in propias_fuera if v.host_id]
    todas = [v for c in cajas for v in c['vms']] + sin_host + fuera
    n_vms = len(todas)
    nombre = f'Clúster {cluster}' if cluster is not None else 'Hosts sin clúster'
    texto = (f'{nombre}: {len(hosts)} host{"s" if len(hosts) != 1 else ""} y {n_vms} máquina'
             f'{"s" if n_vms != 1 else ""} virtual{"es" if n_vms != 1 else ""}')
    # con muchas columnas, los hosts van en una rejilla que pasa a la línea siguiente en vez de desplazarse de lado
    columnas = len(cajas) + bool(sin_host) + bool(fuera)
    return {'clave': clave, 'cluster': cluster, 'hosts': cajas, 'sin_host': sin_host, 'fuera': fuera,
            'rejilla': columnas > COLUMNAS_EN_ARBOL,
            'n_hosts': len(hosts), 'n_vms': n_vms, 'texto': texto, 'n_avisos': sum(1 for v in todas if v['aviso']),
            'maquinas': [*hosts, *(v['m'] for v in todas)]}


def leyenda(maquinas):
    """
    Los estados de las máquinas que salen en los diagramas, con su color y cuántas hay, en el orden del modelo. Cada
    máquina cuenta una vez: en la página global, una virtual alojada en un host de otro clúster sale en dos diagramas
    (bajo su host y en «En hosts de fuera» del suyo).
    """
    total = Counter(m.estado for m in {m.pk: m for m in maquinas}.values())
    colores = Maquina.COLORES_ESTADO
    return [{'clave': e, 'texto': texto, 'color': colores.get(e, 'secondary'), 'n': total[e]}
            for e, texto in EstadoMaquina.choices if total.get(e)]


def de_cluster(cluster):
    """El diagrama de la ficha de un clúster: sus hosts, sus virtuales y las de su clúster que estén en otro sitio."""
    hosts = list(cluster.maquinas.filter(tipo=TipoMaquina.FISICA).select_related(*RELACIONADOS).order_by('nombre'))
    virtuales = (Maquina.objects.filter(tipo=TipoMaquina.VIRTUAL).filter(Q(host__in=hosts) | Q(cluster=cluster))
                 .select_related('host', *RELACIONADOS).order_by('nombre'))
    return _diagrama(cluster, hosts, list(virtuales), f'c{cluster.pk}')


def todo():
    """
    La página Virtualización: todos los clústeres (los activos primero), los hosts sin clúster que alojan algo y las
    virtuales sin host ni clúster, con sus cuentas. Pocas consultas, se tengan las máquinas que se tengan.
    """
    clusteres = sorted(Cluster.objects.select_related('sede'),
                       key=lambda c: (c.estado == EstadoCluster.RETIRADO, c.nombre.lower()))
    con_alojadas = Maquina.objects.filter(host__isnull=False).values('host')
    hosts = list(Maquina.objects.filter(tipo=TipoMaquina.FISICA)
                 .filter(Q(cluster__isnull=False) | Q(pk__in=con_alojadas))
                 .select_related(*RELACIONADOS).order_by('nombre'))
    virtuales = list(Maquina.objects.filter(tipo=TipoMaquina.VIRTUAL).select_related('host', *RELACIONADOS)
                     .order_by('nombre'))
    por_cluster = defaultdict(list)
    for h in hosts:
        por_cluster[h.cluster_id].append(h)
    diagramas = [_diagrama(c, por_cluster[c.pk], virtuales, f'c{c.pk}') for c in clusteres]
    # hosts sin clúster: solo los que alojan alguna virtual (los demás son equipos físicos sin más)
    sueltos = por_cluster[None]
    sin_cluster = _diagrama(None, sueltos, virtuales, 'sueltos') if sueltos else None
    perdidas = [v for v in virtuales if not v.host_id and not v.cluster_id]
    dibujados = [*diagramas, *([sin_cluster] if sin_cluster else [])]
    return {
        'diagramas': diagramas,
        'sin_cluster': sin_cluster,
        'perdidas': perdidas,
        'leyenda': leyenda([*(m for d in dibujados for m in d['maquinas']), *perdidas]),
        'hay_avisos': any(d['n_avisos'] for d in dibujados),
        'n_clusteres': len(clusteres),
        'n_hosts': sum(1 for h in hosts if h.cluster_id),
        'n_virtuales': len(virtuales),
        'n_sin_host': sum(1 for v in virtuales if not v.host_id),
        'n_sin_cluster': sum(1 for v in virtuales if not v.cluster_id),
    }
