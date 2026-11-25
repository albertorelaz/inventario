"""
Ocupación de un segmento: cuántas direcciones hay en cada estado, cuáles quedan libres y el mapa de casillas.

Se calcula sin recorrer todas las direcciones (vale para redes grandes): utilizables − registradas − DHCP
dinámico sin registrar = libres. Solo el mapa recorre una a una, y por eso se limita a /22 (1024 direcciones).
"""
import ipaddress
from collections import Counter
from urllib.parse import urlencode

from django.urls import reverse
from django.utils import timezone

from nucleo.ficha import hace

# estado -> (color, texto)
COLORES = {
    'libre': ('#2fb344', 'Libre'),
    'asignada': ('#4299e1', 'Asignada'),
    'revisar': ('#f59f00', 'Revisar'),
    'candidata': ('#f76707', 'Candidata a liberar'),
    'reservada': ('#ae3ec9', 'Reservada'),
    'dhcp': ('#066fd1', 'DHCP dinámico'),
    'conflicto': ('#d63939', 'Conflicto de IP'),
}
ORDEN = ['asignada', 'revisar', 'candidata', 'reservada', 'conflicto', 'dhcp', 'libre']
SIMBOLOS = {'reciente': '●', 'dudosa': '◐', 'inactiva': '○'}
MAX_MAPA = 1024


def _limites(red):
    """Primera y última dirección utilizables (sin la de red ni la de difusión en IPv4)."""
    primera, ultima = int(red.network_address), int(red.broadcast_address)
    if red.version == 4 and red.prefixlen < 31:
        return primera + 1, ultima - 1
    return primera, ultima


def _url_ips(segmento, **filtros):
    """Las IPs del segmento, con unos filtros, en su pestaña «Direcciones IP» (sin salir de su ficha)."""
    return reverse('red:segmento_ips', args=[segmento.pk]) + ('?' + urlencode(filtros) if filtros else '')


def resumen(segmento, libres_max=0):
    """Recuento por estado (para la barra), total utilizable, % ocupado y las primeras `libres_max` libres."""
    registradas = {int(d.ip): e for d, e in segmento.ips().values_list('direccion', 'estado')}
    rangos = [(int(r.inicio.ip), int(r.fin.ip), r.uso) for r in segmento.rangos()]
    return _resumen(segmento, registradas, rangos, libres_max)


def resumenes(segmentos):
    """{pk: resumen()} de varios segmentos (Inicio, la lista de segmentos) con dos consultas para todos: sus IPs y
    sus rangos (resumen() hace dos por segmento). Como resumen(), cada uno cuenta también lo de sus subsegmentos."""
    segmentos = [s for s in segmentos if s.red is not None]
    registradas = {s.pk: {} for s in segmentos}
    rangos = {s.pk: [] for s in segmentos}
    if segmentos:
        por_red = _por_red(segmentos)
        for direccion, estado, vrf in _ips_de(segmentos).values_list('direccion', 'estado', 'vrf_id'):
            for s in _contienen(por_red, direccion.ip, vrf):
                registradas[s.pk][int(direccion.ip)] = estado
        for inicio, fin, uso, vrf in _rangos_de(segmentos).values_list('inicio', 'fin', 'uso', 'vrf_id'):
            for s in _contienen(por_red, inicio.ip, vrf):
                rangos[s.pk].append((int(inicio.ip), int(fin.ip), uso))
    return {s.pk: _resumen(s, registradas[s.pk], rangos[s.pk]) for s in segmentos}


def _por_red(segmentos):
    """{(VRF, versión, máscara): {número de la red: segmento}}, para saber en qué segmentos cae cada IP sin
    preguntar a la base de datos por cada una."""
    salida = {}
    for s in segmentos:
        salida.setdefault((s.vrf_id or 0, s.red.version, s.red.prefixlen), {})[int(s.red.network_address)] = s
    return salida


def _contienen(por_red, ip, vrf):
    """Los segmentos de por_red (los del mismo VRF) en los que cae la dirección ip."""
    n, bits = int(ip), ip.max_prefixlen
    for (v, version, largo), redes in por_red.items():
        if v == (vrf or 0) and version == ip.version:
            s = redes.get(n >> (bits - largo) << (bits - largo))
            if s is not None:
                yield s


# a partir de cuántos segmentos se leen todas las IPs y todos los rangos (Inicio pasa todos): comparar cada fila con
# cientos de redes en la base de datos tarda más que leerla y repartirla con _contienen()
MUCHOS_SEGMENTOS = 400


def _ips_de(segmentos):
    """Las IPs que caen en alguno de los segmentos (cada una en su VRF), en una consulta. Con muchos segmentos son
    todas: quien las usa las reparte con _contienen(), y las que no caen en ninguno se quedan fuera."""
    from .models import DireccionIP
    return _de(DireccionIP, 'direccion', segmentos)


def _rangos_de(segmentos):
    from .models import Rango
    return _de(Rango, 'inicio', segmentos)


def _de(modelo, campo, segmentos):
    from django.db.models import Q
    if not segmentos:
        return modelo.objects.none()        # un Q() vacío serían todas
    if len(segmentos) >= MUCHOS_SEGMENTOS:
        return modelo.objects.order_by()
    redes = {}
    for s in segmentos:
        redes.setdefault(s.vrf_id, []).append(s.red)
    condicion = Q()
    for vrf, de_vrf in redes.items():           # una condición por VRF, con todas sus redes
        condicion |= Q(**{f'{campo}__en_alguna_red': de_vrf, 'vrf_id': vrf})
    return modelo.objects.filter(condicion).order_by()


def marca_contenedores(segmentos):
    """Deja calculado en cada segmento si es contenedor (Segmento.es_contenedor), con una consulta para todos: las
    listas, Inicio y el escáner lo miran en cada fila, y cada vez sería una consulta."""
    from django.db.models import BigIntegerField, Exists, OuterRef, Value
    from django.db.models.functions import Coalesce

    from .models import Segmento

    def vrf():
        # la tabla global (sin VRF) cuenta como un VRF más: "el mismo VRF" también vale para ella
        return Coalesce('vrf_id', Value(0), output_field=BigIntegerField())

    pendientes = [s for s in segmentos if not hasattr(s, '_es_contenedor')]
    if pendientes:
        hijos = Segmento.objects.annotate(v=vrf()).filter(red__dentro_de_estricto=OuterRef('red'), v=OuterRef('v'))
        contenedores = set(Segmento.objects.filter(pk__in=[s.pk for s in pendientes]).annotate(v=vrf())
                           .filter(Exists(hijos)).values_list('pk', flat=True))
        for s in pendientes:
            s._es_contenedor = s.red is not None and s.pk in contenedores
    return segmentos


def metodo_escaneo(segmento):
    """Lo mismo que Segmento.metodo_escaneo, sin consultas si el segmento viene con select_related('estado_escaner')
    y pasado por marca_contenedores() (Inicio y el escáner lo enseñan para todos los segmentos)."""
    from django.core.exceptions import ObjectDoesNotExist

    from .models import SIN_ESCANEAR_VRF
    if not segmento.escanear:
        return 'Sin escanear'
    if segmento.vrf_id is not None:
        return SIN_ESCANEAR_VRF
    if segmento.es_contenedor:
        return 'Sus subsegmentos'
    try:
        metodo = segmento.estado_escaner.metodo
    except ObjectDoesNotExist:
        metodo = None
    return {'arp': 'ARP y ping', 'ping': 'Ping y puertos'}.get(metodo, 'Pendiente de la primera pasada')


def de_rangos(rangos, ahora=None):
    """{pk: (segmento, % de ocupación)} de varios rangos, lo mismo que Rango.segmento() y Rango.ocupacion() con tres
    consultas para todos (la lista de rangos; cada rango haría tres o cuatro)."""
    from django.db.models import Q

    from escaner.models import Avistamiento
    from escaner.parametros import Plazos

    from .models import Segmento, _es_ip
    rangos = [r for r in rangos if _es_ip(r.inicio) and _es_ip(r.fin)]
    if not rangos:
        return {}
    ahora = ahora or timezone.now()
    # el segmento de cada rango: el más pequeño de su VRF que lo contiene entero
    condicion = Q()
    for r in rangos:
        condicion |= Q(red__contiene=str(r.inicio.ip), vrf_id=r.vrf_id)
    candidatos = list(Segmento.objects.filter(condicion).order_by())
    segmento = {}
    for r in rangos:
        dentro = [s for s in candidatos if s.vrf_id == r.vrf_id and s.red.version == r.inicio.version
                  and r.inicio.ip in s.red and r.fin.ip in s.red]
        segmento[r.pk] = max(dentro, key=lambda s: s.red.prefixlen, default=None)
    # registradas (salvo candidatas a liberar) de esos segmentos, y lo que ha respondido en los últimos días
    con_segmento = list({s.pk: s for s in segmento.values() if s is not None}.values())
    usadas = {pk: set() for pk in segmento}
    if con_segmento:
        por_red = _por_red(con_segmento)
        ips = {s.pk: [] for s in con_segmento}
        for direccion, vrf in _ips_de(con_segmento).exclude(estado='candidata').values_list('direccion', 'vrf_id'):
            for s in _contienen(por_red, direccion.ip, vrf):
                ips[s.pk].append(int(direccion.ip))
        for r in rangos:
            if segmento[r.pk] is not None:
                a, b = int(r.inicio.ip), int(r.fin.ip)
                usadas[r.pk] = {n for n in ips[segmento[r.pk].pk] if a <= n <= b}
    # lo que ha respondido, solo para los de la tabla global (el escáner no ve las VRF)
    globales = [r for r in rangos if r.vrf_id is None]
    condicion = Q()
    for r in globales:
        condicion |= Q(ip__gte=str(r.inicio.ip), ip__lte=str(r.fin.ip))
    recientes = (Avistamiento.objects.filter(condicion, hasta__gte=ahora - Plazos().reciente)
                 .values_list('ip', flat=True).distinct().order_by() if globales else ())
    vistas = [int(ipaddress.ip_address(ip)) for ip in recientes]
    salida = {}
    for r in rangos:
        a, b = int(r.inicio.ip), int(r.fin.ip)
        if r.vrf_id is None:
            usadas[r.pk] |= {n for n in vistas if a <= n <= b}
        salida[r.pk] = (segmento[r.pk], round(100 * len(usadas[r.pk]) / r.tamano) if r.tamano else 0)
    return salida


def _resumen(segmento, registradas, rangos, libres_max=0):
    """resumen() con las IPs ({número: estado}) y los rangos ([(primera, última, uso)]) del segmento ya leídos."""
    red = segmento.red
    primera, ultima = _limites(red)
    total = max(0, ultima - primera + 1)
    dentro = {n: e for n, e in registradas.items() if primera <= n <= ultima}
    rangos = [(max(a, primera), min(b, ultima), uso) for a, b, uso in rangos]
    rangos = [(a, b, uso) for a, b, uso in rangos if a <= b]
    dhcp = [(a, b) for a, b, uso in rangos if uso == 'dhcp']
    apartadas = [(a, b) for a, b, _ in rangos]            # DHCP y reservados: nunca se proponen como libres

    cuenta = Counter(dentro.values())
    sin_registrar = {uso: sum((b - a + 1) - sum(1 for n in dentro if a <= n <= b) for a, b, u in rangos if u == uso)
                     for uso in ('dhcp', 'reservado')}
    cuenta['dhcp'] += sin_registrar['dhcp']
    if sin_registrar['reservado']:
        cuenta['reservada'] += sin_registrar['reservado']     # lo de un rango reservado cuenta como reservado
    cuenta['libre'] = max(0, total - len(dentro) - sin_registrar['dhcp'] - sin_registrar['reservado'])

    barra = []
    for e in ORDEN:
        if cuenta.get(e):
            url = (f'{segmento.get_absolute_url()}#libres' if e == 'libre'
                   else reverse('red:rango_lista') + '?uso=dhcp' if e == 'dhcp'
                   else _url_ips(segmento, estado=e))
            barra.append({'clave': e, 'texto': COLORES[e][1], 'color': COLORES[e][0], 'n': cuenta[e],
                          'pct_css': f'{100 * cuenta[e] / total:.3f}' if total else '0', 'url': url})

    libres = []
    if libres_max:
        n = primera
        while n <= ultima and len(libres) < libres_max:
            if n not in registradas and not any(a <= n <= b for a, b in apartadas):
                libres.append(ipaddress.ip_address(n))
            n += 1
    ocupadas = total - cuenta['libre']
    return {
        'total': total,
        'cuenta': cuenta,
        'barra': barra,
        'libres': libres,
        'n_libres': cuenta['libre'],
        'libres_mas': max(0, cuenta['libre'] - len(libres)) if libres_max else 0,
        'pct_ocupado': round(100 * ocupadas / total) if total else 0,
        'pendientes': cuenta.get('revisar', 0) + cuenta.get('candidata', 0) + cuenta.get('conflicto', 0),
    }


def _cuando(ip, segmento, ahora):
    if ip.ultima_respuesta:
        return f'Última respuesta: {hace(ip.ultima_respuesta, ahora)}' + (
            f' por {ip.get_visto_por_display()}' if ip.visto_por else '')
    if segmento.vrf_id is not None:
        return 'Sin datos de respuesta (el escáner solo ve la tabla global)'
    if not segmento.escanear:
        return 'Sin datos de respuesta (el escáner no ve esta red)'
    return 'No ha respondido nunca'


def construye(segmento):
    """Datos del mapa de casillas de un segmento, o None si es IPv6 o mayor de /22."""
    red = segmento.red
    if red.version != 4 or red.num_addresses > MAX_MAPA:
        return None

    ips = {int(o.direccion.ip): o for o in segmento.ips().select_related('maquina')}
    rangos = [(int(r.inicio.ip), int(r.fin.ip), r) for r in segmento.rangos()]
    url_alta = reverse('red:direccionip_nuevo')
    ahora = timezone.now()
    cuenta = Counter()
    bloques = {}

    for n in range(int(red.network_address), int(red.broadcast_address) + 1):
        direccion = ipaddress.ip_address(n)
        ip = ips.get(n)
        url, simbolo = None, ''
        if ip:
            estado = ip.estado if ip.estado in COLORES else 'asignada'
            partes = [f'{direccion} · {ip.get_estado_display()}', str(ip.maquina or ''), ip.nombre_dns, ip.descripcion,
                      _cuando(ip, segmento, ahora),
                      f'Reserva DHCP: {ip.reserva_dhcp}' if ip.reserva_dhcp
                      else ('Sin reserva DHCP' if ip.estado in ('candidata', 'reservada') else '')]
            titulo = '\n'.join(p for p in partes if p)
            simbolo = SIMBOLOS.get(ip.actividad, '') if segmento.escaneado or ip.ultima_respuesta else ''
            url = ip.get_absolute_url()
        elif red.prefixlen < 31 and n in (int(red.network_address), int(red.broadcast_address)):
            estado = 'red'
            titulo = f'{direccion} · {"Dirección de red" if n == int(red.network_address) else "Difusión (broadcast)"}'
        else:
            rango = next((r for (a, b, r) in rangos if a <= n <= b), None)
            if rango and rango.uso == 'dhcp':
                estado = 'dhcp'
                titulo = f'{direccion} · DHCP dinámico' + (f'\n{rango.descripcion}' if rango.descripcion else '')
                url = rango.get_absolute_url()
            elif rango:
                estado = 'reservada'
                titulo = f'{direccion} · Rango reservado' + (f'\n{rango.descripcion}' if rango.descripcion else '')
                url = rango.get_absolute_url()
            else:
                estado = 'libre'
                titulo = f'{direccion} · Libre\nClic para registrarla'
                url = f'{url_alta}?' + urlencode({'direccion': f'{direccion}/{red.prefixlen}', 'estado': 'asignada',
                                                  'vrf': segmento.vrf_id or ''})
        cuenta[estado] += 1
        color = COLORES.get(estado, ('', ''))[0]
        bloque = ipaddress.ip_network(f'{direccion}/24', strict=False).network_address if red.prefixlen < 24 else red.network_address
        bloques.setdefault(str(bloque), []).append({
            'texto': str(direccion).split('.')[-1], 'simbolo': simbolo, 'titulo': titulo, 'url': url,
            'fondo': color, 'estado': estado,
        })

    leyenda = []
    for e in ORDEN:
        if cuenta[e]:
            url = (f'{segmento.get_absolute_url()}#libres' if e == 'libre'
                   else reverse('red:rango_lista') + '?uso=dhcp' if e == 'dhcp' else _url_ips(segmento, estado=e))
            leyenda.append({'clave': e, 'texto': COLORES[e][1], 'color': COLORES[e][0], 'n': cuenta[e], 'url': url})
    return {
        'red': str(red),
        'total': red.num_addresses,
        'libres': cuenta['libre'],
        'leyenda': leyenda,
        'cubierto': segmento.escaneado,
        'solo_global': segmento.vrf_id is not None,
        'escaneo': segmento.metodo_escaneo,
        'bloques': [{'titulo': f'{b} – {b.rsplit(".", 1)[0]}.255', 'celdas': c} for b, c in bloques.items()],
    }
