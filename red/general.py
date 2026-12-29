"""
Datos de las tarjetas de la pestaña General de los segmentos y de las IPs:
pendientes, libres por tramos, DHCP, candidatas a liberar ordenadas, avisos, últimos cambios del escáner, qué hay
en el segmento; y en cada IP, por qué está en su estado, su equipo, su reserva DHCP y sus últimas respuestas.

Los plazos (días de IP reciente y de candidata, minutos del escáner) son los de Ajustes (escaner/parametros.py). Lo del
escáner (histórico, avisos, conflictos, cambios) es de la tabla global: un segmento o una IP con VRF no lo lee.
"""
import ipaddress
import re
from collections import Counter, defaultdict
from urllib.parse import urlencode

from django.urls import reverse
from django.utils import timezone

from escaner.parametros import Plazos
from escaner.sondas import bonita, fabricante, mac_limpia
from nucleo.ficha import hace

from . import ocupacion

GRUPOS_CANDIDATAS = {
    1: 'Su equipo usa ahora otra IP',
    2: 'Su descripción dice que está libre o que no funciona',
    3: 'Reserva DHCP de un equipo que nunca aparece',
    4: 'Con nombre, sin reserva DHCP',
    5: 'Otras',
}


def _lista_ips(segmento, **filtros):
    """Las IPs del segmento, con unos filtros, en su pestaña «Direcciones IP» (sin salir de su ficha)."""
    return reverse('red:segmento_ips', args=[segmento.pk]) + ('?' + urlencode(filtros) if filtros else '')


def de_la_red(avisos, red):
    """Los avisos (un queryset) de las IPs de una red (de su primera a su última dirección) y los de la red entera o
    de una red dentro de ella, sin leer los de las demás: los de un segmento que agrupa otros (un /16) llevan los de
    sus subsegmentos (sus /24), también los que son de todo el /24, como «Escáner sin visibilidad»."""
    from django.db.models import Q
    return avisos.filter(Q(ip__gte=str(red.network_address), ip__lte=str(red.broadcast_address))
                         | Q(red__dentro_de=str(red)))


def avisos_abiertos(red=None, ip=None):
    """Avisos sin revisar de un segmento (red) o de una IP (texto)."""
    from escaner.models import Aviso
    abiertos = Aviso.objects.filter(revisado__isnull=True)
    if ip is not None:
        return list(abiertos.filter(ip=ip))
    return list(de_la_red(abiertos, red))


def sonda_de(segmento):
    """La sonda que lee este segmento en vez del escáner del servidor (sondas/), o None."""
    from django.core.exceptions import ObjectDoesNotExist
    try:
        return segmento.sonda_asignada.sonda
    except (ObjectDoesNotExist, AttributeError):
        return None


def escaner_de(segmento, ahora=None, plazos=None):
    from escaner.models import EstadoSegmento
    ahora = ahora or timezone.now()
    plazos = plazos or Plazos()
    est = None
    if segmento.vrf_id is None:         # con VRF no lo recorre (lo que quedara de antes no vale)
        try:
            est = segmento.estado_escaner
        except EstadoSegmento.DoesNotExist:
            est = None
    return {
        'cubierto': segmento.escaneado, 'solo_global': segmento.vrf_id is not None, 'metodo': segmento.metodo_escaneo,
        'sonda': sonda_de(segmento),
        'responden': est.respuestas if est else None, 'ultimo_ok': est.ultimo_ok if est else None,
        'desde': est.cobertura_desde if est else None,
        'candidatas_desde': (est.cobertura_desde + plazos.candidata) if est and est.cobertura_desde else None,
        'nota': est.nota if est else '',
        'retrasado': bool(est and est.ultimo_ok and ahora - est.ultimo_ok > plazos.retrasado),
        'retrasado_txt': plazos.texto_retrasado,
        'ultimo_txt': (f'{timezone.localtime(est.ultimo_ok):%d/%m/%Y %H:%M} ({hace(est.ultimo_ok, ahora)})'
                       if est and est.ultimo_ok else ''),
    }


def _cambios_escaner(filtro, limite=10):
    """Últimos cambios de estado y altas que ha hecho el escáner o una sonda (del historial de las IPs)."""
    from escaner.vistas import ALTAS_Y_CAMBIOS_DE_ESTADO, DEL_ESCANER
    from nucleo.historial import modelo_eventos

    from .models import DireccionIP
    evento = modelo_eventos(DireccionIP)
    if evento is None:
        return []
    filas = (evento.objects.filter(ALTAS_Y_CAMBIOS_DE_ESTADO, DEL_ESCANER, **filtro)
             .select_related('pgh_context').order_by('-pgh_created_at')[:limite])
    ahora = timezone.now()
    return [{'ip': e.direccion.ip, 'id': e.pgh_obj_id, 'cuando': hace(e.pgh_created_at, ahora), 'momento': e.pgh_created_at,
             'alta': e.pgh_label == 'insert', 'estado': e.estado,
             'texto': (e.pgh_context.metadata or {}).get('motivo', '')} for e in filas]


# ---------------------------------------------------------------------------------------------- segmento
# lo que la pestaña General lee de cada IP: un segmento grande tiene miles, y sin esto se leerían también sus
# comentarios, sus fechas y sus campos personalizados (de su máquina basta el número: «qué hay» se cuenta aparte)
CAMPOS_IP = ('direccion', 'estado', 'nombre_dns', 'descripcion', 'reserva_nombre', 'reserva_mac', 'ultima_respuesta',
             'mac_vista', 'maquina')


def segmento(s):
    from django.db.models import Q

    from escaner.conflictos import calcula
    from escaner.models import Avistamiento
    from maquinas.models import MAC

    ahora = timezone.now()
    plazos = Plazos()
    global_ = s.vrf_id is None          # con VRF, nada del escáner: lo que hay con sus direcciones es de la global
    red = s.red
    ips = list(s.ips().only(*CAMPOS_IP))
    rangos = list(s.rangos())
    por_ip = {str(o.direccion.ip): o for o in ips}
    dhcp = [(int(r.inicio.ip), int(r.fin.ip), r) for r in rangos if r.uso == 'dhcp']
    apartados = [(int(r.inicio.ip), int(r.fin.ip)) for r in rangos]      # DHCP y reservados: nunca libres
    escaner = escaner_de(s, ahora, plazos)
    candidatas = [o for o in ips if o.estado == 'candidata']
    macs_maquina = defaultdict(set)             # máquina de una candidata -> sus MACs
    for maquina, mac in MAC.objects.filter(maquina__in={o.maquina_id for o in candidatas if o.maquina_id}
                                           ).values_list('maquina_id', 'direccion'):
        macs_maquina[maquina].add(mac_limpia(mac))

    # del histórico del escáner, solo lo de las MACs y las IPs de este segmento que salen en las tarjetas (todo lo que
    # ha visto en la red serían decenas de miles de filas)
    reciente = ahora - plazos.reciente
    de_candidatas = {m for o in candidatas for m in (*macs_maquina.get(o.maquina_id, ()), mac_limpia(o.reserva_mac),
                                                     mac_limpia(o.mac_vista)) if m} if global_ else set()
    ultimas_ips_mac = defaultdict(set)          # MAC -> IPs donde se ha visto en los días de IP reciente
    for ip_vista, mac in (Avistamiento.objects.filter(hasta__gte=reciente, mac__in=de_candidatas)
                          .values_list('ip', 'mac').distinct().order_by() if de_candidatas else ()):
        ultimas_ips_mac[mac_limpia(mac)].add(ip_vista)
    reservadas = {m for m in (mac_limpia(o.reserva_mac) for o in ips) if m} if global_ else set()
    macs_vistas = {mac_limpia(m) for m in (Avistamiento.objects.filter(mac__in=reservadas).values_list('mac', flat=True)
                                           .distinct().order_by() if reservadas else ())}
    en_dhcp = Q()
    for _, _, r in dhcp:
        en_dhcp |= Q(ip__gte=str(r.inicio.ip), ip__lte=str(r.fin.ip))
    vivas_ahora = set(Avistamiento.objects.filter(en_dhcp, hasta__gte=ahora - plazos.vivas)
                      .values_list('ip', flat=True).distinct().order_by() if dhcp and global_ else ())

    # pendientes: el número va en el color de su estado; lo que no es un estado, con borde
    clase = Counter(o.estado for o in ips)
    # los de sus IPs registradas (cada IP se calcula por su cuenta: da lo mismo filtrar antes que después)
    conflictos = [c for c in calcula(dias=30, red=red, plazos=plazos) if c['ip'] in por_ip] if global_ else []
    avisos = avisos_abiertos(red=red) if global_ else []
    pendientes = [
        {'texto': 'IPs a revisar', 'n': clase['revisar'], 'url': _lista_ips(s, estado='revisar'), 'fondo': ocupacion.COLORES['revisar'][0]},
        {'texto': 'Candidatas a liberar', 'n': clase['candidata'], 'url': _lista_ips(s, estado='candidata'),
         'fondo': ocupacion.COLORES['candidata'][0]},
        {'texto': 'Conflictos de IP', 'n': sum(1 for c in conflictos if c['real']),
         'url': reverse('escaner:segmento_conflictos', args=[s.pk]), 'fondo': ocupacion.COLORES['conflicto'][0]},
        {'texto': 'Conflictos puntuales', 'n': sum(1 for c in conflictos if not c['real']),
         'url': reverse('escaner:segmento_conflictos', args=[s.pk]), 'borde': ocupacion.COLORES['conflicto'][0]},
        {'texto': 'Avisos sin revisar', 'n': len(avisos), 'url': reverse('escaner:segmento_avisos', args=[s.pk]),
         'borde': '#6b7280'},
    ]

    # libres (fuera de los rangos DHCP y reservados), agrupadas en tramos seguidos
    tramos = []
    # no se buscan en un segmento que agrupa otros (están en cada subsegmento), en IPv6 ni en los de más de un /16
    libres_calculadas = not s.es_contenedor and red.version == 4 and red.num_addresses <= 65536
    if libres_calculadas:
        primera, ultima = int(red.network_address), int(red.broadcast_address)
        if red.prefixlen < 31:
            primera, ultima = primera + 1, ultima - 1
        registradas = {int(o.direccion.ip) for o in ips}
        for n in range(primera, ultima + 1):
            if n in registradas or any(a <= n <= b for a, b in apartados):
                continue
            if tramos and n == tramos[-1][1] + 1:
                tramos[-1][1] = n
            else:
                tramos.append([n, n])
    url_alta = reverse('red:direccionip_nuevo')
    tramos = [{'desde': str(ipaddress.ip_address(a)), 'hasta': str(ipaddress.ip_address(b)), 'n': b - a + 1,
               'alta': f'{url_alta}?' + urlencode({'direccion': f'{ipaddress.ip_address(a)}/{red.prefixlen}',
                                                   'estado': 'asignada', 'vrf': s.vrf_id or ''})} for a, b in tramos]

    # DHCP: rango dinámico en uso, reservas que nunca aparecen y reservas usadas por otra MAC
    dinamicos = [{'rango': str(r), 'tam': b - a + 1, 'url': r.get_absolute_url(),
                  'en_uso': sum(1 for v in vivas_ahora if a <= int(ipaddress.ip_address(v)) <= b)} for a, b, r in dhcp]
    reservas = [o for o in ips if o.reserva_dhcp]
    reservas_nunca, reservas_otra = [], []
    for o in reservas:
        mac_res = mac_limpia(o.reserva_mac)
        vista = mac_limpia(o.mac_vista)
        if global_ and mac_res and mac_res not in macs_vistas:
            reservas_nunca.append({'ip': o, 'para': o.reserva_nombre or o.reserva_dhcp})
        if mac_res and vista and vista != mac_res and o.ultima_respuesta and ahora - o.ultima_respuesta < plazos.reciente:
            reservas_otra.append({'ip': o, 'para': o.reserva_nombre or o.reserva_dhcp, 'mac_para': bonita(mac_res),
                                  'usa': bonita(vista), 'vista': vista})
    if reservas_otra:
        from maquinas.models import MAC
        from nucleo.campos import normaliza_mac
        duenos = {mac_limpia(m.direccion): str(m.maquina) for m in MAC.objects.filter(
            direccion__in=[normaliza_mac(r['vista']) for r in reservas_otra], maquina__isnull=False).select_related('maquina')}
        for r in reservas_otra:
            fab = fabricante(r['vista'])
            r['quien'] = duenos.get(r['vista']) or (f'un equipo {fab}' if fab else 'un equipo desconocido')

    # candidatas a liberar, de la más segura a la menos
    lista = []
    for o in candidatas:
        macs = set(macs_maquina.get(o.maquina_id, ()))
        macs |= {m for m in (mac_limpia(o.reserva_mac), mac_limpia(o.mac_vista)) if m}
        otra = sorted({i for m in macs for i in ultimas_ips_mac.get(m, ()) if i != str(o.direccion.ip)})
        nombre = o.descripcion or o.nombre_dns
        if otra:
            grupo, motivo = 1, f'Su equipo responde ahora en {", ".join(otra[:3])}'
        elif re.search(r'libre|no funciona', o.descripcion or '', re.I):
            grupo, motivo = 2, o.descripcion
        elif global_ and o.reserva_mac and mac_limpia(o.reserva_mac) not in macs_vistas:
            grupo, motivo = 3, f'Reserva DHCP: {o.reserva_dhcp}'
        elif nombre and not o.reserva_dhcp:
            grupo, motivo = 4, nombre
        else:
            grupo, motivo = 5, nombre or o.reserva_dhcp or 'Sin descripción'
        if o.ultima_respuesta:
            dias = (ahora - o.ultima_respuesta).days
            cuando = f'{dias} día{"s" if dias != 1 else ""} sin responder (última vez el {timezone.localtime(o.ultima_respuesta):%d/%m/%Y})'
        elif not global_:
            dias, cuando = None, 'sin datos de respuesta (el escáner solo ve la tabla global)'
        else:
            dias = None
            desde = f' (comprobado desde el {timezone.localtime(escaner["desde"]):%d/%m/%Y})' if escaner['desde'] else ''
            cuando = f'nunca ha respondido{desde}'
        lista.append({'ip': o, 'grupo': grupo, 'motivo': motivo, 'dias': dias, 'cuando': cuando})
    # de más a menos días sin responder: primero las que no han respondido nunca; a igualdad, las más seguras
    lista.sort(key=lambda c: (c['dias'] is not None, -(c['dias'] or 0), c['grupo'], int(c['ip'].direccion.ip)))
    grupos = [{'n': n, 'texto': GRUPOS_CANDIDATAS[g]} for g, n in sorted(Counter(c['grupo'] for c in lista).items())]

    # qué hay en el segmento: máquinas distintas por rol (sin leer cada máquina de cada IP)
    maquinas = {m: (categoria or 'Sin categoría') + (' (VM)' if tipo == 'virtual' else '')
                for m, categoria, tipo in s.ips().filter(maquina__isnull=False).order_by()
                .values_list('maquina_id', 'maquina__categoria__nombre', 'maquina__tipo').distinct()}
    que_hay = sorted(Counter(maquinas.values()).items(), key=lambda x: (-x[1], x[0]))
    sin_equipo = sum(1 for o in ips if not o.maquina_id and o.estado != 'dhcp')

    return {
        # la ocupación (la barra de arriba), con las IPs y los rangos ya leídos
        'resumen': ocupacion._resumen(s, {int(o.direccion.ip): o.estado for o in ips},
                                      [(int(r.inicio.ip), int(r.fin.ip), r.uso) for r in rangos]),
        'escaner': escaner, 'pendientes': pendientes,
        'tramos': tramos[:12], 'n_tramos': len(tramos), 'n_libres': sum(t['n'] for t in tramos),
        'libres_calculadas': libres_calculadas, 'es_contenedor': s.es_contenedor,
        'dinamicos': dinamicos, 'n_reservas': len(reservas), 'reservas_nunca': reservas_nunca, 'reservas_otra': reservas_otra,
        'candidatas': lista[:15], 'n_candidatas': len(lista), 'grupos': grupos,
        'avisos': avisos[:15], 'n_avisos': len(avisos),
        'cambios': _cambios_escaner({'direccion__en_red': red}) if global_ else [],
        'que_hay': que_hay, 'sin_equipo': sin_equipo,
        'datos': {'red': str(red), 'mascara': str(red.netmask), 'broadcast': str(red.broadcast_address),
                  'total': red.num_addresses, 'utilizables': max(0, red.num_addresses - (2 if red.prefixlen < 31 else 0)),
                  'puerta': str(s.puerta_enlace.ip) if s.puerta_enlace else None},
    }


# ---------------------------------------------------------------------------------------------- IP
def ip(o):
    from escaner.conflictos import calcula
    from escaner.models import Avistamiento, IPEnConflicto

    ahora = timezone.now()
    plazos = Plazos()
    global_ = o.vrf_id is None          # con VRF, nada del escáner: lo que hay con su dirección es de la global
    direccion = str(o.direccion.ip)
    seg = o.segmento()
    escaner = escaner_de(seg, ahora, plazos) if seg else {'cubierto': False, 'solo_global': not global_,
                                                           'metodo': 'Sin segmento', 'desde': None}

    # equipo y sus MACs
    maquina = o.maquina
    macs_equipo = {mac_limpia(m) for m in maquina.direcciones_mac()} if maquina else set()
    vista = mac_limpia(o.mac_vista)
    if maquina is not None:
        from .models import DireccionIP
        equipo = {
            'obj': maquina, 'responsable': maquina.responsable,
            'macs': [bonita(m) for m in sorted(macs_equipo)],
            'otras_ips': list(DireccionIP.objects.filter(maquina=maquina).exclude(pk=o.pk).order_by('direccion')[:12]),
        }
    else:
        from maquinas.models import MAC
        from nucleo.campos import normaliza_mac
        m = MAC.objects.filter(direccion=normaliza_mac(vista), maquina__isnull=False).select_related('maquina').first() if vista else None
        equipo = {'obj': None, 'fabricante_vista': fabricante(vista) if vista else '',
                  'dueno_vista': m.maquina if m else None}
    coincide = (vista in macs_equipo) if (macs_equipo and vista) else None

    # DHCP: la reserva contra la MAC de su equipo o la que responde
    texto_res = o.reserva_dhcp
    mac_res = mac_limpia(o.reserva_mac)
    seg_dhcp = [r for r in seg.rangos() if r.uso == 'dhcp'] if seg else []
    en_dinamico = any(r.contiene(direccion) for r in seg_dhcp)
    if not texto_res:
        dhcp = {'estado': 'sin', 'texto': 'Sin reserva en el DHCP' + (' (está dentro del rango dinámico)' if en_dinamico else '')}
    elif macs_equipo and mac_res in macs_equipo:
        dhcp = {'estado': 'ok', 'texto': 'La reserva es para la MAC de su equipo'}
    elif not macs_equipo and mac_res and mac_res == vista:
        dhcp = {'estado': 'ok', 'texto': 'La reserva es para la MAC que responde'}
    elif mac_res:
        dhcp = {'estado': 'mal', 'texto': f'Reservada para otro equipo: {o.reserva_nombre or "sin nombre"} ({bonita(mac_res)})'
                + (f'; responde {bonita(vista)}' if vista else '')}
    else:
        dhcp = {'estado': 'sin', 'texto': 'La reserva no tiene MAC'}
    dhcp['reserva'] = texto_res

    en_conflicto = IPEnConflicto.objects.filter(ip=direccion).first() if global_ else None
    ultimo = _cambios_escaner({'pgh_obj_id': o.pk}, limite=1) if global_ else []
    return {
        'escaner': escaner, 'segmento': seg, 'equipo': equipo, 'coincide': coincide,
        'mac_vista': bonita(vista) if vista else None, 'dhcp': dhcp,
        'en_conflicto': en_conflicto,
        'anterior': dict(o._meta.get_field('estado').flatchoices).get(en_conflicto.estado_anterior, en_conflicto.estado_anterior) if en_conflicto else None,
        'ultimo': ultimo[0] if ultimo else None,
        'conflictos': calcula(dias=30, ips=[direccion], plazos=plazos) if global_ else [],
        'avisos': avisos_abiertos(ip=direccion) if global_ else [],
        'ultimas': list(Avistamiento.objects.filter(ip=direccion)[:5]) if global_ else [],
        'solo_global': not global_,
    }
