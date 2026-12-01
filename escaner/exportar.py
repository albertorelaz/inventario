"""
Exportar las tablas del escáner en CSV o Excel (?formato=csv|xlsx; no se importan, se exportan fieles),
con nucleo/descargas.py:

- Histórico de respuestas (los avistamientos): el de todas las IPs (desde «Avisos del escáner»), el de un segmento
  (sus pestañas Avisos y Conflictos de IP) o el de una IP (su pestaña Histórico).
- Avisos: los de «Avisos del escáner», con su filtro de tipo; los de un segmento, con los de sus subsegmentos (como
  su pestaña); o los de una IP. Los sin revisar, o con ?revisados=1 también los revisados. Con su fila de la cola
  de equipos descubiertos, si la tiene (su MAC o, sin ella, su IP).
- Conflictos revisados e IPs en conflicto (desde «Conflictos de IP»).
- Cobertura: cómo ve el escáner cada segmento, con su estado calculado (desde «Avisos del escáner»).

En todas: lo más reciente primero; como mucho TOPE_DESCARGAS filas, con el aviso en el fichero y en la página que la
ofrece; una IP o un segmento que no existe da 404, nunca la tabla entera (van en la dirección, no en un
parámetro que se pueda perder); las fechas en la hora local; el permiso de las páginas del escáner
(red.view_direccionip); y una sola consulta para todas las filas. El escáner solo ve la tabla global: lo de una IP o
un segmento de un VRF sale vacío.
"""
import re
from datetime import datetime
from datetime import timezone as dt_timezone
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from nucleo import descargas
from red import ocupacion
from red.general import de_la_red
from red.models import DireccionIP, EstadoIP, Segmento

from .models import Aviso, Avistamiento, ConflictoRevisado, EstadoSegmento, Fuente, IPEnConflicto
from .parametros import Plazos
from .sondas import bonita, mac_limpia

HISTORICO = ['IP', 'MAC', 'Fabricante', 'Fuente', 'Cómo', 'Desde', 'Hasta', 'Veces']
AVISOS = ['Tipo', 'IP', 'MAC', 'Red', 'Texto', 'Creado', 'Revisado', 'Revisado por', 'Equipo descubierto']
CONFLICTOS_REVISADOS = ['IP', 'MACs', 'Revisado', 'Revisado por']
IPS_EN_CONFLICTO = ['IP', 'Estado anterior', 'Motivo', 'Desde']
COBERTURA = ['Segmento', 'Método', 'Cobertura desde', 'Última pasada buena', 'Última pasada', 'Respuestas', 'Media',
             'Nota', 'Estado']

# el estado calculado de la cobertura de un segmento
BUENA, DESCARTADA, RETRASADA, SIN_ESCANEAR = 'Buena', 'Descartada', 'Retrasada', 'Sin escanear'
_ANTES_DE_TODO = datetime.min.replace(tzinfo=dt_timezone.utc)


# ---------------------------------------------------------------------------------------------- lo que se exporta
def _recortadas(qs):
    """Como mucho una fila más que el tope (la que dice que se corta): la base no manda el resto."""
    return qs[:descargas.TOPE_DESCARGAS + 1]


def se_corta(qs):
    """¿La descarga de qs se quedaría corta? Para el aviso de la página, sin contarlas todas: basta con ver si hay una
    fila más allá del tope."""
    return qs.order_by()[descargas.TOPE_DESCARGAS:descargas.TOPE_DESCARGAS + 1].exists()


def _mac(valor):
    return str(valor).upper() if valor else ''


def _macs(texto):
    """Las MACs de un conflicto revisado (guardadas sin separadores y separadas por comas), escritas con «:»."""
    return ', '.join(bonita(m) if mac_limpia(m) else m for m in (texto or '').split(',') if m.strip())


def historico(ip=None, red=None):
    """Los avistamientos de una IP (texto), de una red o de todas, del más reciente al más antiguo."""
    qs = Avistamiento.objects.all()
    if ip is not None:
        qs = qs.filter(ip=ip)
    elif red is not None:
        qs = qs.filter(ip__gte=str(red.network_address), ip__lte=str(red.broadcast_address))
    return qs.order_by('-hasta', '-pk')


def filas_historico(qs):
    fuentes = dict(Fuente.choices)
    for ip, mac, fabricante, fuente, metodo, desde, hasta, veces in _recortadas(qs).values_list(
            'ip', 'mac', 'fabricante', 'fuente', 'metodo', 'desde', 'hasta', 'veces').iterator(chunk_size=2000):
        yield [ip, _mac(mac), fabricante, fuentes.get(fuente, fuente), metodo, desde, hasta, veces]


def avisos(revisados=False, tipo='', ip=None, red=None):
    """Los avisos (sin revisar o, con revisados, todos) de una IP (texto), de una red (con los de sus subsegmentos)
    o de todas, con su tipo si se da; del más reciente al más antiguo."""
    qs = Aviso.objects.all() if revisados else Aviso.objects.filter(revisado__isnull=True)
    if tipo:
        qs = qs.filter(tipo=tipo)
    if ip is not None:
        qs = qs.filter(ip=ip)
    elif red is not None:
        qs = de_la_red(qs, red)
    return qs.order_by('-creado', '-pk')


def _equipo_descubierto(mac, ip):
    """Su fila de la cola de equipos descubiertos: su MAC o, sin ella, su IP ('' si no tiene)."""
    if mac:
        return _mac(mac)
    return str(ip.ip) if ip is not None else ''


def filas_avisos(qs):
    tipos = dict(Aviso.Tipo.choices)
    for tipo, ip, mac, red, texto, creado, revisado, revisado_por, mac_cola, ip_cola in _recortadas(qs).values_list(
            'tipo', 'ip', 'mac', 'red', 'texto', 'creado', 'revisado', 'revisado_por', 'equipo_descubierto__mac',
            'equipo_descubierto__ip__direccion').iterator(chunk_size=2000):
        yield [f'{tipo} · {tipos[tipo]}' if tipo in tipos else tipo, ip, _mac(mac), str(red) if red else '', texto,
               creado, revisado, revisado_por, _equipo_descubierto(mac_cola, ip_cola)]


def conflictos_revisados():
    return ConflictoRevisado.objects.order_by('-revisado', '-pk')


def filas_conflictos_revisados(qs):
    for ip, macs, revisado, revisado_por in _recortadas(qs).values_list('ip', 'macs', 'revisado', 'revisado_por'):
        yield [ip, _macs(macs), revisado, revisado_por]


def ips_en_conflicto():
    return IPEnConflicto.objects.order_by('-desde', '-pk')


def filas_ips_en_conflicto(qs):
    estados = dict(EstadoIP.choices)
    for ip, anterior, motivo, desde in _recortadas(qs).values_list('ip', 'estado_anterior', 'motivo', 'desde'):
        yield [ip, estados.get(anterior, anterior), motivo, desde]


def segmentos_de_la_cobertura():
    """Los segmentos de «Cómo ve el escáner cada segmento»: los de la tabla global, y los de un VRF marcados
    «Escanear» (para que se vea que no se escanean)."""
    return (Segmento.objects.filter(Q(vrf__isnull=True) | Q(escanear=True)).select_related('estado_escaner', 'vrf')
            .order_by(F('vrf__nombre').asc(nulls_first=True), 'red'))


def estado_de(segmento):
    """El EstadoSegmento de un segmento (con select_related), o None: con VRF no vale (el escáner no lo recorre)."""
    if segmento.vrf_id is not None:
        return None
    try:
        return segmento.estado_escaner
    except EstadoSegmento.DoesNotExist:
        return None


def estado_cobertura(segmento, est, ahora, plazos):
    """
    Cómo le va al escáner en un segmento (segmento pasado por ocupacion.marca_contenedores):
    - Sin escanear: no lo recorre (sin «Escanear», de un VRF, un contenedor, que se recorre por sus subsegmentos, o de
      IPv6) o aún no ha pasado por él;
    - Retrasada: la última pasada es de hace más de los minutos de «retrasado» (4 pasadas: 20 minutos con los de
      siempre);
    - Descartada: la última pasada no contó (contestaron muy pocos de sus equipos fijos, o falló el barrido);
    - Buena: la última pasada, reciente y buena.
    """
    if (not segmento.escaneado or segmento.es_contenedor or segmento.red is None or segmento.red.version != 4
            or est is None or est.ultimo_intento is None):
        return SIN_ESCANEAR
    if ahora - est.ultimo_intento > plazos.retrasado:
        return RETRASADA
    if est.ultimo_ok != est.ultimo_intento:
        return DESCARTADA
    return BUENA


def filas_cobertura(segmentos, ahora=None):
    """Una fila por segmento, de la pasada más reciente a la más antigua (los que nunca ha recorrido, al final)."""
    ahora = ahora or timezone.now()
    plazos = Plazos()
    segmentos = ocupacion.marca_contenedores(list(segmentos))
    filas = []
    for s in segmentos:
        est = estado_de(s)
        nombre = f'{s.red} (VRF {s.vrf})' if s.vrf_id else str(s.red)
        filas.append([nombre, ocupacion.metodo_escaneo(s), est and est.cobertura_desde, est and est.ultimo_ok,
                      est and est.ultimo_intento, est.respuestas if est else None, est.media if est else None,
                      est.nota if est else '', estado_cobertura(s, est, ahora, plazos)])
    # sorted es estable: a igual pasada, el orden de la página
    return sorted(filas, key=lambda f: f[4] or _ANTES_DE_TODO, reverse=True)


# ---------------------------------------------------------------------------------------------- lo que se ofrece
def ofrece(titulo, url, cortada=False, **parametros):
    """Una descarga de una página (escaner/inc/descargas.html): su título, su dirección (lista para añadirle
    formato=xlsx o formato=csv) y, si se quedaría corta, el aviso que lo dice en la página."""
    parametros = {k: v for k, v in parametros.items() if v}
    return {'titulo': titulo, 'url': url + '?' + (urlencode(parametros) + '&' if parametros else ''),
            'aviso': descargas.AVISO_TOPE if cortada else ''}


# ---------------------------------------------------------------------------------------------- las descargas
def _formato(request):
    return request.GET.get('formato', 'xlsx')


def _ip_global(pk):
    """La IP (404 si no existe) y su dirección; None si es de un VRF (el escáner solo ve la tabla global)."""
    o = get_object_or_404(DireccionIP, pk=pk)
    return o, (str(o.direccion.ip) if o.vrf_id is None else None)


def _segmento(pk):
    return get_object_or_404(Segmento, pk=pk)


def _nombre(que, objeto):
    """El nombre de la descarga de una IP o un segmento: «histórico 10-20-0-0-23» (el de la hoja y, con la fecha, el
    del fichero; en una hoja de Excel no caben «/» ni «:», y el nombre del fichero perdería los puntos)."""
    return f'{que} {re.sub(r"[^0-9A-Za-z]+", "-", str(objeto)).strip("-")}'


def _vista(funcion):
    return login_required(permission_required('red.view_direccionip', raise_exception=True)(funcion))


@_vista
def historico_todo(request):
    return descargas.descarga('histórico de respuestas', HISTORICO, filas_historico(historico()), _formato(request))


@_vista
def historico_segmento(request, pk):
    s = _segmento(pk)
    qs = historico(red=s.red) if s.vrf_id is None else Avistamiento.objects.none()
    return descargas.descarga(_nombre('histórico', s), HISTORICO, filas_historico(qs), _formato(request))


@_vista
def historico_ip(request, pk):
    o, ip = _ip_global(pk)
    qs = historico(ip=ip) if ip else Avistamiento.objects.none()
    return descargas.descarga(_nombre('histórico', o), HISTORICO, filas_historico(qs), _formato(request))


@_vista
def avisos_todos(request):
    qs = avisos(revisados=request.GET.get('revisados') == '1', tipo=request.GET.get('tipo', ''))
    return descargas.descarga('avisos del escáner', AVISOS, filas_avisos(qs), _formato(request))


@_vista
def avisos_segmento(request, pk):
    s = _segmento(pk)
    revisados = request.GET.get('revisados') == '1'
    qs = avisos(revisados=revisados, red=s.red) if s.vrf_id is None else Aviso.objects.none()
    return descargas.descarga(_nombre('avisos', s), AVISOS, filas_avisos(qs), _formato(request))


@_vista
def avisos_ip(request, pk):
    o, ip = _ip_global(pk)
    qs = avisos(revisados=request.GET.get('revisados') == '1', ip=ip) if ip else Aviso.objects.none()
    return descargas.descarga(_nombre('avisos', o), AVISOS, filas_avisos(qs), _formato(request))


@_vista
def conflictos_revisados_todos(request):
    return descargas.descarga('conflictos revisados', CONFLICTOS_REVISADOS,
                              filas_conflictos_revisados(conflictos_revisados()), _formato(request))


@_vista
def ips_en_conflicto_todas(request):
    return descargas.descarga('IPs en conflicto', IPS_EN_CONFLICTO, filas_ips_en_conflicto(ips_en_conflicto()),
                              _formato(request))


@_vista
def cobertura(request):
    return descargas.descarga('cobertura del escáner', COBERTURA, filas_cobertura(segmentos_de_la_cobertura()),
                              _formato(request))
