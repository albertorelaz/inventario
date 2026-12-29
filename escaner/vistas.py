"""
Páginas del escáner: "Escáner y avisos" (estado por segmento y avisos), "Conflictos de IP", "Lecturas SNMP" (cómo va
la lectura SNMP periódica de cada equipo; con el permiso de ver los perfiles de acceso; arriba, los destinos por
confirmar, que solo confirma quien puede cambiar los perfiles: confirmar_destino), y las pestañas que el
escáner añade a las fichas: Avisos, Conflictos de IP y Cambios del escáner en los segmentos; Histórico y Avisos
en las IPs. Marcar algo como revisado solo lo quita de pendientes: nunca cambia la IP. Cada una ofrece en «Exportar»
las descargas de lo suyo (exportar.py), con el aviso si se van a quedar cortas.

El escáner solo ve la tabla global: las pestañas de un segmento o una IP con VRF salen vacías y lo dicen (lo que hay
guardado con sus direcciones es de la global). Los plazos, los de Ajustes (parametros.py).
"""
import ipaddress
import logging
from collections import Counter
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import Http404, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from nucleo import descargas
from nucleo.filtros import un_id
from nucleo.historial import modelo_eventos
from nucleo.vistas import Ficha
from red import ocupacion
from red.general import avisos_abiertos, de_la_red
from red.models import DireccionIP, Segmento

from . import exportar
from .conflictos import calcula
from .models import Aviso, Avistamiento, ConflictoRevisado, EstadoSegmento, LecturaCluster, LecturaSNMP
from .parametros import Plazos

DIAS_CAMBIOS = (7, 30, 90, 365)
registro = logging.getLogger('nucleo.auditoria')
# lo que explica cada página, en el panel de ayuda de la derecha (nucleo/inc/ayuda.html)
AYUDA_AVISOS = {'clave': 'avisos', 'titulo': 'Avisos del escáner y estados de las IPs',
                'plantilla': 'escaner/inc/leyenda_avisos.html'}
AYUDA_CONFLICTOS = {'clave': 'conflictos', 'titulo': 'Conflictos de IP', 'plantilla': 'escaner/inc/leyenda_conflictos.html'}
AYUDA_CAMBIOS = {'clave': 'cambios', 'titulo': 'Cambios del escáner', 'plantilla': 'escaner/inc/leyenda_cambios.html'}
LECTURAS_EN_LA_PAGINA = 1000
LECTURAS = ['Equipo', 'Perfil de acceso', 'Última lectura', 'Última buena', 'Estado', 'Error', 'Qué corregir',
            'Segundos', 'Puertos', 'MACs', 'Vecinos', 'ARP', 'Software', 'Software leído', 'Cómo', 'Direcciones',
            'Puerta de enlace sin cambiar']
# cuántas direcciones propias de cada equipo enseña su fila de Lecturas SNMP (todas, en su ficha)
DIRECCIONES_EN_LA_FILA = 3
# los filtros de Lecturas SNMP por su estado (?error=1 y ?aviso=1): los errores (de la red, del equipo) y los avisos de
# configuración, aparte (los que hay que corregir)
CON_ERROR = Q(configuracion=False) & ~Q(error='')
CON_AVISO = Q(configuracion=True) & ~Q(error='')


def _volver(request, defecto):
    destino = request.POST.get('next') or request.GET.get('next')
    if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
        return destino
    return defecto


def _quien(request):
    return request.user.get_full_name() or request.user.username


# de lo que firma el escáner en el historial de las IPs, solo las altas y los cambios de estado (su motivo empieza con
# «Antes → Después»): no el nombre DNS que pone el escaneo de puertos («DNS inverso: antes …»)
ALTAS_Y_CAMBIOS_DE_ESTADO = Q(pgh_label='insert') | Q(pgh_context__metadata__motivo__icontains=' → ')
# lo que firma el escáner: el del servidor y el de los informes de cada sonda («Sonda <nombre>»: sondas/aplica.py)
DEL_ESCANER = Q(pgh_context__metadata__usuario='Escáner') | Q(pgh_context__metadata__usuario__startswith='Sonda ')


def cambios_escaner(filtro, dias):
    """Cambios de estado y altas del escáner (del historial de las IPs), del más reciente al más antiguo."""
    evento = modelo_eventos(DireccionIP)
    if evento is None:
        return []
    salida = []
    filas = (evento.objects.filter(ALTAS_Y_CAMBIOS_DE_ESTADO, DEL_ESCANER,
                                   pgh_created_at__gte=timezone.now() - timedelta(days=dias), **filtro)
             .select_related('pgh_context').order_by('-pgh_created_at')[:1000])
    nombres = dict(DireccionIP._meta.get_field('estado').flatchoices)
    for e in filas:
        motivo = (e.pgh_context.metadata or {}).get('motivo', '')
        antes, despues, texto = None, nombres.get(e.estado, e.estado), motivo
        if e.pgh_label == 'update' and ' → ' in motivo.split('. ', 1)[0]:
            transicion, _, texto = motivo.partition('. ')
            antes = transicion.split(' → ')[0]
        salida.append({'cuando': e.pgh_created_at, 'ip': e.direccion.ip, 'id': e.pgh_obj_id, 'alta': e.pgh_label == 'insert',
                       'antes': antes, 'despues': despues, 'estado': e.estado, 'motivo': texto})
    return salida


# ---------------------------------------------------------------------------------------------- páginas
@login_required
@permission_required('red.view_direccionip', raise_exception=True)
def escaner(request):
    tipo = request.GET.get('tipo', '')
    abiertos = Aviso.objects.filter(revisado__isnull=True)
    cuenta = Counter(abiertos.values_list('tipo', flat=True))
    if tipo:
        abiertos = abiertos.filter(tipo=tipo)
    # los de la tabla global, y los de un VRF marcados «Escanear» (para que se vea que no se escanean)
    segmentos = list(Segmento.objects.filter(Q(vrf__isnull=True) | Q(escanear=True))
                     .select_related('estado_escaner', 'vrf').order_by(F('vrf__nombre').asc(nulls_first=True), 'red'))
    ocupacion.marca_contenedores(segmentos)
    for s in segmentos:
        try:
            s.est = s.estado_escaner if s.vrf_id is None else None
        except EstadoSegmento.DoesNotExist:
            s.est = None
        s.metodo = ocupacion.metodo_escaneo(s)
    ultimo = EstadoSegmento.objects.exclude(ultimo_intento=None).order_by('-ultimo_intento').first()
    ahora = timezone.now()
    plazos = Plazos()
    de_tipo = f' de tipo {tipo}' if tipo else ''
    # si los de todos no se cortan, los sin revisar tampoco
    corta_todos = exportar.se_corta(exportar.avisos(revisados=True, tipo=tipo))
    exportaciones = [
        exportar.ofrece(f'Avisos sin revisar{de_tipo}', reverse('escaner:avisos_exportar'),
                        corta_todos and exportar.se_corta(exportar.avisos(tipo=tipo)), tipo=tipo),
        exportar.ofrece(f'Avisos{de_tipo}, también los revisados', reverse('escaner:avisos_exportar'), corta_todos,
                        tipo=tipo, revisados='1'),
        exportar.ofrece('Histórico de respuestas de todas las IPs', reverse('escaner:historico_exportar'),
                        exportar.se_corta(exportar.historico())),
        exportar.ofrece('Cómo ve el escáner cada segmento', reverse('escaner:cobertura_exportar'),
                        descargas.hay_mas(len(segmentos))),
    ]
    return render(request, 'escaner/escaner.html', {
        'titulo': 'Escáner y avisos', 'menu_clave': 'escaner.escaner', 'tipo': tipo,
        'avisos': list(abiertos[:300]), 'n_avisos': sum(cuenta.values()),
        'tipos': [(k, texto, Aviso.COLORES[k], cuenta.get(k, 0)) for k, texto in Aviso.Tipo.choices],
        'revisados': list(Aviso.objects.filter(revisado__isnull=False).order_by('-revisado')[:20]),
        'segmentos': segmentos, 'ultimo': ultimo.ultimo_intento if ultimo else None,
        'parado': not ultimo or ahora - ultimo.ultimo_intento > plazos.parado,
        'n_avistamientos': Avistamiento.objects.filter(hasta__gte=ahora - plazos.vivas).values('ip').distinct().count(),
        'plazos': plazos, 'exportaciones': exportaciones, 'ayuda': AYUDA_AVISOS,
    })


@login_required
@permission_required('red.view_direccionip', raise_exception=True)
def conflictos(request):
    revisados = request.GET.get('revisados') == '1'
    lista = calcula(dias=30, revisados=revisados)
    return render(request, 'escaner/conflictos.html', {
        'titulo': 'Conflictos de IP', 'menu_clave': 'escaner.conflictos', 'conflictos': lista, 'revisados': revisados,
        'n_reales': sum(1 for c in lista if c['real']), 'ayuda': AYUDA_CONFLICTOS,
        'exportaciones': [
            exportar.ofrece('Conflictos revisados', reverse('escaner:conflictos_revisados_exportar'),
                            exportar.se_corta(exportar.conflictos_revisados())),
            exportar.ofrece('IPs en conflicto', reverse('escaner:ips_en_conflicto_exportar'),
                            exportar.se_corta(exportar.ips_en_conflicto())),
        ],
    })


def _lecturas(request):
    """Las LecturaSNMP del filtro de la página: ?error=1 (las que dan un error, sin los avisos de configuración),
    ?aviso=1 (las de un aviso de configuración) y ?perfil=<pk> (lo que no es un id, como «x» o «²», sin ese filtro:
    nucleo.filtros.un_id)."""
    qs = LecturaSNMP.objects.select_related('maquina', 'perfil').order_by('maquina__nombre', 'pk')
    if request.GET.get('error') == '1':
        qs = qs.filter(CON_ERROR)
    elif request.GET.get('aviso') == '1':
        qs = qs.filter(CON_AVISO)
    perfil = un_id(request.GET.get('perfil'))
    if perfil is not None:
        qs = qs.filter(perfil_id=perfil)
    return qs


@login_required
@permission_required('descubrimiento.view_perfilacceso', raise_exception=True)
def lecturas_snmp(request):
    from descubrimiento.models import PerfilAcceso
    from descubrimiento.probar import destino_por_confirmar

    from .snmp.ronda import que_leer
    qs = _lecturas(request)
    n = qs.count()
    perfil = un_id(request.GET.get('perfil'))
    con_error = request.GET.get('error') == '1'
    con_aviso = not con_error and request.GET.get('aviso') == '1'
    parametros = {'error': con_error and '1', 'aviso': con_aviso and '1',
                  'perfil': '' if perfil is None else str(perfil)}
    # las que dan error y las de un aviso de configuración, con el perfil elegido (sin mirar ?error ni ?aviso): una
    # consulta para las dos
    cuantas = LecturaSNMP.objects.filter(**({'perfil_id': perfil} if perfil is not None else {})).aggregate(
        errores=Count('pk', filter=CON_ERROR), avisos=Count('pk', filter=CON_AVISO))
    return render(request, 'escaner/lecturas_snmp.html', {
        'titulo': 'Lecturas SNMP', 'menu_clave': 'escaner.escaner',
        # con sus primeras direcciones, cada una con su segmento (una consulta para todas)
        'lecturas': LecturaSNMP.pon_segmentos(qs[:LECTURAS_EN_LA_PAGINA], tope=DIRECCIONES_EN_LA_FILA),
        'n': n, 'cortada': n > LECTURAS_EN_LA_PAGINA, 'tope': LECTURAS_EN_LA_PAGINA,
        'con_error': con_error, 'con_aviso': con_aviso,
        'n_con_error': cuantas['errores'], 'n_con_aviso': cuantas['avisos'],
        # las que se leen y cuyo destino ha cambiado sin que lo confirme quien puede cambiar los perfiles: hasta
        # entonces, la lectura no les manda nada (descubrimiento/probar.comprueba_destino)
        'por_confirmar': [(m, ahora) for m in que_leer() if (ahora := destino_por_confirmar(m)) is not None],
        'perfil': PerfilAcceso.objects.filter(pk=perfil).first() if perfil is not None else None,
        # los clústeres leídos por la API de su hipervisor (pocos: todos, sin filtros)
        'lecturas_clusteres': list(LecturaCluster.objects.select_related('cluster', 'perfil')
                                   .order_by('cluster__nombre', 'pk')),
        'exportaciones': [exportar.ofrece('Lecturas SNMP', reverse('escaner:lecturas_snmp_exportar'),
                                          descargas.hay_mas(n), **parametros)],
    })


@login_required
@require_POST
@permission_required('descubrimiento.change_perfilacceso', raise_exception=True)
def confirmar_destino(request, pk):
    """«Confirmar» en «Destinos por confirmar» (Lecturas SNMP): quien puede cambiar los perfiles da por bueno el equipo
    en el que ahora se leería la máquina (su IP principal o, si no tiene, su nombre: descubrimiento/probar.donde), que
    cambió otro. Solo el que vio en la página (destino): si ha vuelto a cambiar, no se confirma nada. Queda en su
    historial y en el registro de la aplicación (logger «nucleo.auditoria»): quién, qué máquina y qué destino."""
    from descubrimiento.probar import confirma_destino, destino_por_confirmar
    from maquinas.models import Maquina
    with transaction.atomic():
        maquina = Maquina.objects.select_for_update().filter(pk=pk).first()
        if maquina is None:
            raise Http404('No existe esa máquina.')
        ahora, visto = destino_por_confirmar(maquina), request.POST.get('destino', '')
        if ahora is None:
            messages.info(request, f'El destino de «{maquina}» ya no está por confirmar.')
        elif ahora != visto:
            messages.error(request, f'El destino de «{maquina}» ha vuelto a cambiar: ahora es {ahora}. Míralo otra vez '
                                    'antes de confirmarlo.')
        else:
            confirma_destino(maquina)
            registro.info('Confirmar destino: usuario=%r maquina=%r (%s) destino=%r', request.user.get_username(),
                          str(maquina), maquina.pk, ahora)
            messages.success(request, f'Confirmado: «{maquina}» se lee en {ahora}. Se le mandarán las credenciales de '
                                      'su perfil en la próxima lectura.')
    return HttpResponseRedirect(reverse('escaner:lecturas_snmp'))


@login_required
@permission_required('descubrimiento.view_perfilacceso', raise_exception=True)
def lecturas_snmp_exportar(request):
    # qué corregir, como es ahora (LecturaSNMP.que_corregir); lo que no ha cambiado por él en la última ronda entera,
    # como en la lista: solo si su última lectura ha fallado (de uno leído bien después, suelto, junto a «Bien»
    # parecería de esa lectura)
    filas = ([str(lec.maquina), str(lec.perfil or ''), lec.ultima, lec.ultima_buena, lec.texto_estado(), lec.error,
              lec.que_corregir, lec.segundos, lec.puertos, lec.macs, lec.vecinos, lec.arp, lec.software,
              lec.software_leido, lec.get_metodo_display(), ', '.join(lec.lista_direcciones()),
              lec.texto_sin_cambiar() if lec.error else '']
             for lec in _lecturas(request).iterator())
    return descargas.descarga('lecturas SNMP', LECTURAS, filas, request.GET.get('formato', 'xlsx'))


@login_required
@require_POST
@permission_required('escaner.change_aviso', raise_exception=True)
def revisar_aviso(request, pk):
    a = get_object_or_404(Aviso, pk=pk)
    a.revisado, a.revisado_por = timezone.now(), _quien(request)
    a.save(update_fields=['revisado', 'revisado_por'])
    messages.success(request, f'Aviso {a.tipo} marcado como revisado.')
    return HttpResponseRedirect(_volver(request, reverse('escaner:escaner')))


@login_required
@require_POST
@permission_required('escaner.change_aviso', raise_exception=True)
def revisar_avisos(request):
    """Marca como revisados todos los avisos abiertos de un segmento (o todos, si no se indica)."""
    abiertos = Aviso.objects.filter(revisado__isnull=True)
    if request.POST.get('segmento'):
        segmento = un_id(request.POST['segmento'])     # «²» no es un id (nucleo.filtros.un_id)
        if segmento is None:
            return HttpResponseBadRequest('Segmento no válido.')
        s = get_object_or_404(Segmento, pk=segmento)
        # con VRF no tiene (los de sus direcciones son de la global)
        ids = [a.pk for a in avisos_abiertos(red=s.red)] if s.vrf_id is None else []
        abiertos = abiertos.filter(pk__in=ids)
    n = abiertos.update(revisado=timezone.now(), revisado_por=_quien(request))
    messages.success(request, f'{n} aviso{"s" if n != 1 else ""} marcado{"s" if n != 1 else ""} como revisado{"s" if n != 1 else ""}.')
    return HttpResponseRedirect(_volver(request, reverse('escaner:escaner')))


@login_required
@require_POST
@permission_required('escaner.add_conflictorevisado', raise_exception=True)
def revisar_conflicto(request):
    ip = request.POST.get('ip', '')
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        return HttpResponseBadRequest('IP no válida.')
    ConflictoRevisado.objects.create(ip=ip, macs=request.POST.get('macs', '')[:500], revisado_por=_quien(request))
    messages.success(request, f'Conflicto de {ip} marcado como revisado: no volverá a salir salvo que aparezca otra MAC. '
                              f'Si la IP estaba en «Conflicto de IP», vuelve a su estado anterior en la próxima pasada del escáner.')
    return HttpResponseRedirect(_volver(request, reverse('escaner:conflictos')))


# ---------------------------------------------------------------------------------------------- pestañas
def _historico_del_segmento(segmento):
    return exportar.ofrece('Histórico de respuestas del segmento',
                           reverse('escaner:segmento_historico_exportar', args=[segmento.pk]),
                           exportar.se_corta(exportar.historico(red=segmento.red)))


def _avisos_de(url, **donde):
    """Las dos descargas de los avisos de un segmento o una IP: los sin revisar y todos."""
    corta_todos = exportar.se_corta(exportar.avisos(revisados=True, **donde))
    return [exportar.ofrece('Avisos sin revisar', url, corta_todos and exportar.se_corta(exportar.avisos(**donde))),
            exportar.ofrece('Avisos, también los revisados', url, corta_todos, revisados='1')]


class SegmentoAvisos(Ficha):
    pestana = 'avisos'
    template_name = 'escaner/segmento_avisos.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['ayuda'] = AYUDA_AVISOS
        red = self.object.red
        if self.object.vrf_id is not None:
            ctx.update({'avisos': [], 'revisados': [], 'solo_global': True})
            return ctx
        recientes = de_la_red(Aviso.objects.filter(revisado__gte=timezone.now() - timedelta(days=30)), red)
        ctx.update({'avisos': avisos_abiertos(red=red), 'revisados': list(recientes[:30]), 'exportaciones': [
            *_avisos_de(reverse('escaner:segmento_avisos_exportar', args=[self.object.pk]), red=red),
            _historico_del_segmento(self.object)]})
        return ctx


class SegmentoConflictos(Ficha):
    pestana = 'conflictos'
    template_name = 'escaner/segmento_conflictos.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['ayuda'] = AYUDA_CONFLICTOS
        # todas las IPs del segmento, registradas o no (las que no tienen histórico no tienen conflictos); con VRF,
        # ninguna
        revisados = self.request.GET.get('revisados') == '1'
        ctx['solo_global'] = self.object.vrf_id is not None
        ctx['conflictos'] = [] if ctx['solo_global'] else calcula(dias=30, red=self.object.red, revisados=revisados)
        ctx['revisados'] = revisados
        ctx['exportaciones'] = [] if ctx['solo_global'] else [_historico_del_segmento(self.object)]
        return ctx


class SegmentoCambios(Ficha):
    pestana = 'cambios'
    template_name = 'escaner/segmento_cambios.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['ayuda'] = AYUDA_CAMBIOS
        try:
            # entre 1 día y el más largo de la lista: con ?dias=99999999999 la fecha de inicio no existe (error 500)
            dias = max(1, min(DIAS_CAMBIOS[-1], int(self.request.GET.get('dias') or 30)))
        except ValueError:
            dias = 30
        solo_global = self.object.vrf_id is not None
        ctx.update({'dias': dias, 'opciones': DIAS_CAMBIOS, 'solo_global': solo_global,
                    'cambios': [] if solo_global else cambios_escaner({'direccion__en_red': self.object.red}, dias)})
        return ctx


class IPHistorico(Ficha):
    pestana = 'historico'
    template_name = 'escaner/ip_historico.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ip = str(self.object.direccion.ip)
        if self.object.vrf_id is not None:
            ctx.update({'filas': [], 'esperadas': set(), 'n_total': 0, 'solo_global': True})
            return ctx
        filas = list(Avistamiento.objects.filter(ip=ip)[:500])
        esperadas = {m for m in self.object.macs_esperadas()}
        n_total = Avistamiento.objects.filter(ip=ip).count()
        ctx.update({'filas': filas, 'esperadas': esperadas, 'n_total': n_total, 'exportaciones': [
            exportar.ofrece('Histórico de respuestas de esta IP',
                            reverse('escaner:ip_historico_exportar', args=[self.object.pk]),
                            descargas.hay_mas(n_total))]})
        return ctx


class IPAvisos(Ficha):
    pestana = 'avisos'
    template_name = 'escaner/ip_avisos.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ip = str(self.object.direccion.ip)
        if self.object.vrf_id is not None:
            ctx.update({'avisos': [], 'revisados': [], 'solo_global': True})
            return ctx
        ctx.update({'avisos': list(Aviso.objects.filter(ip=ip, revisado__isnull=True)),
                    'revisados': list(Aviso.objects.filter(ip=ip, revisado__isnull=False)[:30]),
                    'exportaciones': _avisos_de(reverse('escaner:ip_avisos_exportar', args=[self.object.pk]), ip=ip)})
        return ctx
