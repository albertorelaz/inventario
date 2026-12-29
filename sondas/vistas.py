"""
Administración → Sondas (solo la administración: ningún grupo tiene sus permisos, nucleo/management/commands/
prepara_grupos.py). La lista con cómo está cada una, su alta (con el token, que se enseña una sola vez, y la orden de
instalación), su ficha con sus últimos informes, la edición de sus segmentos, cambiar su token, revocarla y borrarla.
Lo que cambia algo va por POST, con su token CSRF.
"""
import logging
import os
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import IntegrityError
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import tokens
from .formularios import SondaFormulario
from .models import EstadoInforme, ReporteSonda, Sonda

registro = logging.getLogger('nucleo.auditoria')

DIAS = 7                    # los informes que cuentan en la lista: los de los últimos días
SIN_NOTICIAS = timedelta(minutes=30)
MENU = 'sondas'


def _imagen():
    """La imagen del central (la de su .env): la que tiene que llevar cada sonda."""
    return os.environ.get('INVENTARIO_IMAGEN', '').strip(), os.environ.get('INVENTARIO_IMAGEN_ID', '').strip()


def estado_de(sonda, ahora, pendientes=0, errores=0):
    """(texto, color) de cómo está una sonda, para la lista y su ficha."""
    if sonda.revocada:
        return 'Revocada', 'red'
    if not sonda.ultima_conexion:
        return 'Aún no se ha conectado', 'secondary'
    if ahora - sonda.ultima_conexion > SIN_NOTICIAS:
        return 'Sin noticias', 'orange'
    if errores:
        return 'Con errores', 'orange'
    if pendientes:
        return 'Informes por apuntar', 'azure'
    return 'Al día', 'green'


def al_dia(version):
    """¿Lleva la sonda la misma imagen que el central? None si no se sabe (el central no la tiene en su .env)."""
    nombre, ident = _imagen()
    if not (nombre or ident) or not version:
        return None
    return version in {nombre, ident} - {''}


@login_required
@permission_required('sondas.view_sonda', raise_exception=True)
def lista(request):
    ahora = timezone.now()
    desde = ahora - timedelta(days=DIAS)
    sondas = (Sonda.objects.prefetch_related('asignados__segmento')
              .annotate(pendientes=Count('informes', filter=Q(informes__estado=EstadoInforme.PENDIENTE)),
                        errores=Count('informes', filter=Q(informes__estado=EstadoInforme.ERROR,
                                                           informes__recibido__gte=desde)),
                        descartados_dias=Sum('informes__descartados', filter=Q(informes__recibido__gte=desde))))
    filas = []
    for s in sondas:
        texto, color = estado_de(s, ahora, s.pendientes, s.errores)
        filas.append({'s': s, 'estado': texto, 'color': color, 'al_dia': al_dia(s.version),
                      'segmentos': [a.segmento for a in s.asignados.all()]})
    return render(request, 'sondas/lista.html', {
        'titulo': 'Sondas', 'menu_clave': MENU, 'filas': filas, 'dias': DIAS,
        'puede_anadir': request.user.has_perm('sondas.add_sonda')})


def _instalar(request, sonda, token):
    """La página del token (una sola vez) y la orden de instalación."""
    nombre, ident = _imagen()
    respuesta = render(request, 'sondas/token.html', {
        'titulo': f'Token de la sonda {sonda.nombre}', 'menu_clave': MENU, 'sonda': sonda, 'token': token,
        'servidor': f'https://{request.get_host()}', 'imagen': nombre, 'imagen_id': ident})
    respuesta['Cache-Control'] = 'no-store'
    return respuesta


def _guarda(request, formulario):
    try:
        return formulario.save()
    except IntegrityError:
        formulario.add_error('segmentos', 'Alguno de esos segmentos acaba de asignarse a otra sonda: vuelve a elegir.')
        return None


@never_cache
@login_required
@permission_required('sondas.add_sonda', raise_exception=True)
def alta(request):
    formulario = SondaFormulario(request.POST or None)
    if request.method == 'POST' and formulario.is_valid():
        sonda = _guarda(request, formulario)
        if sonda is not None:
            token = tokens.pon(sonda)
            registro.info('%s da de alta la sonda %s (%s)', request.user.get_username(), sonda.nombre,
                          ', '.join(str(a.segmento) for a in sonda.asignados.all()) or 'sin segmentos')
            return _instalar(request, sonda, token)
    return render(request, 'sondas/formulario.html', {
        'titulo': 'Dar de alta una sonda', 'menu_clave': MENU, 'form': formulario, 'sonda': None})


@login_required
@permission_required('sondas.view_sonda', raise_exception=True)
def ficha(request, pk):
    sonda = get_object_or_404(Sonda, pk=pk)
    ahora = timezone.now()
    desde = ahora - timedelta(days=DIAS)
    informes = list(sonda.informes.defer('contenido')[:25])
    pendientes = sonda.informes.filter(estado=EstadoInforme.PENDIENTE).count()
    errores = sonda.informes.filter(estado=EstadoInforme.ERROR, recibido__gte=desde).count()
    descartados = sonda.informes.filter(recibido__gte=desde).aggregate(n=Sum('descartados'))['n'] or 0
    texto, color = estado_de(sonda, ahora, pendientes, errores)
    segmentos = [a.segmento for a in sonda.asignados.select_related('segmento')]
    return render(request, 'sondas/ficha.html', {
        'titulo': f'Sonda {sonda.nombre}', 'menu_clave': MENU, 'sonda': sonda, 'estado': texto, 'color': color,
        'informes': informes, 'pendientes': pendientes, 'errores': errores, 'descartados': descartados, 'dias': DIAS,
        'segmentos': segmentos, 'al_dia': al_dia(sonda.version), 'imagen': _imagen(),
        'puede_cambiar': request.user.has_perm('sondas.change_sonda'),
        'puede_borrar': request.user.has_perm('sondas.delete_sonda')})


@never_cache
@login_required
@permission_required('sondas.change_sonda', raise_exception=True)
def editar(request, pk):
    sonda = get_object_or_404(Sonda, pk=pk)
    formulario = SondaFormulario(request.POST or None, instance=sonda)
    if request.method == 'POST' and formulario.is_valid():
        if _guarda(request, formulario) is not None:
            registro.info('%s cambia la sonda %s (%s)', request.user.get_username(), sonda.nombre,
                          ', '.join(str(a.segmento) for a in sonda.asignados.all()) or 'sin segmentos')
            messages.success(request, 'Sonda guardada.')
            return redirect(sonda)
    return render(request, 'sondas/formulario.html', {
        'titulo': f'Editar la sonda {sonda.nombre}', 'menu_clave': MENU, 'form': formulario, 'sonda': sonda})


@never_cache
@require_POST
@login_required
@permission_required('sondas.change_sonda', raise_exception=True)
def cambiar_token(request, pk):
    sonda = get_object_or_404(Sonda, pk=pk)
    token = tokens.pon(sonda)
    registro.info('%s cambia el token de la sonda %s', request.user.get_username(), sonda.nombre)
    return _instalar(request, sonda, token)


@require_POST
@login_required
@permission_required('sondas.change_sonda', raise_exception=True)
def revocar(request, pk):
    sonda = get_object_or_404(Sonda, pk=pk)
    if sonda.revocada is None:
        tokens.revoca(sonda)
        registro.info('%s revoca la sonda %s', request.user.get_username(), sonda.nombre)
        messages.success(request, f'Sonda {sonda.nombre} revocada: su token ya no vale y lo que tenga por apuntar se '
                                  'descarta. Sus segmentos siguen siendo suyos (el escáner del central no los recorre) '
                                  'hasta que se los quites o la borres.')
    return redirect(sonda)


@never_cache
@login_required
@permission_required('sondas.delete_sonda', raise_exception=True)
def borrar(request, pk):
    sonda = get_object_or_404(Sonda, pk=pk)
    if request.method == 'POST':
        nombre = sonda.nombre
        sonda.delete()
        registro.info('%s borra la sonda %s', request.user.get_username(), nombre)
        messages.success(request, f'Sonda {nombre} borrada. Sus segmentos los vuelve a recorrer el escáner del central.')
        return redirect('sondas:lista')
    return render(request, 'sondas/borrar.html', {
        'titulo': f'Borrar la sonda {sonda.nombre}', 'menu_clave': MENU, 'sonda': sonda,
        'segmentos': [a.segmento for a in sonda.asignados.select_related('segmento')],
        'informes': ReporteSonda.objects.filter(sonda=sonda).count()})
