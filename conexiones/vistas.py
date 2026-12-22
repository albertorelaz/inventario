import json
import re

import pghistory
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, connection, transaction
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.gzip import gzip_page
from django.views.decorators.http import require_POST

from nucleo import iconos
from nucleo.filtros import un_id
from nucleo.vistas import Ficha, Lista


def con_calculado(campos, despues_de, clave, etiqueta, valor):
    """Los datos de la ficha con uno que se calcula (no es un campo del modelo), detrás de otro."""
    fila = {'campo': clave, 'etiqueta': etiqueta, 'valor': valor, 'vacio': valor is None}
    posicion = next((n + 1 for n, c in enumerate(campos) if c.get('campo') == despues_de), len(campos))
    return [*campos[:posicion], fila, *campos[posicion:]]


def maquina_html(maquina):
    return format_html('<a href="{}">{}{}</a>', maquina.get_absolute_url(), iconos.de(maquina, 'me-1'), maquina)


class PuertoRedLista(Lista):
    """La lista de puertos con «Es enlace» calculado en la misma consulta."""
    def get_queryset(self):
        return super().get_queryset().con_es_enlace()


class PuertoRedFicha(Ficha):
    """Con «Es enlace» calculado y su enlace, con el otro extremo."""
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.pestana != 'general':
            return ctx
        puerto, enlace = self.object, self.object.enlace()
        if puerto.es_enlace():
            es = 'Sí (marcado a mano)' if puerto.es_enlace_manual else 'Sí (su enlace une dos equipos de red)'
        else:
            es = None
        campos = con_calculado(ctx['campos'], 'es_enlace_manual', 'es_enlace', 'Es enlace', es)
        if enlace is not None:
            otro, suyo = ((enlace.equipo_b, enlace.puerto_b) if enlace.puerto_a_id == puerto.pk
                          else (enlace.equipo_a, enlace.puerto_a))
            valor = format_html('<a href="{}">{}</a>', enlace.get_absolute_url(),
                                f'{otro} · {suyo.puerto}' if suyo else str(otro))
        else:
            valor = None
        ctx['campos'] = con_calculado(campos, 'es_enlace', 'enlace', 'Enlace con', valor)
        ctx['vacios'] = sum(1 for c in ctx['campos'] if c['vacio'])
        return ctx


class MacVistaLista(Lista):
    """Con el nombre de la máquina de cada MAC en la misma consulta (para ordenar por la columna Máquina)."""
    def get_queryset(self):
        return super().get_queryset().con_maquina()


class MacVistaFicha(Ficha):
    """Con la máquina que tiene esa MAC (se calcula)."""
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.pestana == 'general':
            maquina = self.object.maquina
            ctx['campos'] = con_calculado(ctx['campos'], 'mac', 'maquina', 'Máquina (la que tiene esa MAC)',
                                          maquina_html(maquina) if maquina else None)
            ctx['vacios'] = sum(1 for c in ctx['campos'] if c['vacio'])
        return ctx


class EnlaceFicha(Ficha):
    """Con si marca «Es enlace» en sus puertos (solo si sus dos extremos son equipos de red)."""
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.pestana == 'general':
            if self.object.marca_es_enlace():
                marca = 'Sí: sus dos extremos son equipos de red'
            else:
                marca = 'No: uno de sus extremos no es un equipo de red (sus MACs dicen dónde está conectado)'
            ctx['campos'] = con_calculado(ctx['campos'], 'medio', 'marca', 'Marca sus puertos como enlace', marca)
            ctx['vacios'] = sum(1 for c in ctx['campos'] if c['vacio'])
        return ctx


@login_required
@permission_required('conexiones.view_enlace', raise_exception=True)
def diagrama(request):
    """El diagrama físico de la red (conexiones/diagrama.py): los equipos y los cables que los unen, por sede, con sus
    filtros (?sede=&ubicacion=&segmento=&maquina=&saltos=&retiradas=on)."""
    from . import diagrama as dibujo
    return render(request, 'conexiones/diagrama.html',
                  {'titulo': 'Vista de cables', 'menu_clave': 'conexiones.diagrama',
                   **dibujo.de_pagina(dibujo.DiagramaFiltro(request.GET), request.user)})


# <, > y & escritos como \u003c...: el JSON no lleva nada que un navegador pudiera tomar por HTML (los nombres son de
# quien los escribe); el navegador los lee igual
ESCAPES_JSON = {ord('<'): '\\u003c', ord('>'): '\\u003e', ord('&'): '\\u0026'}


@login_required
@permission_required('conexiones.view_enlace', raise_exception=True)
def mapa(request):
    """El mapa de la red (conexiones/mapa.py): la página con sus filtros (?sede=&ubicacion=&segmento=&sin_ubicacion=on),
    que pide los datos a mapa_datos y los dibuja con Cytoscape.js (static/conexiones/mapa.js). La red resaltada
    (?red=, el desplegable «Redes») la lee el script de la dirección: no cambia los datos."""
    from . import mapa as m
    from . import simbolos
    valores, errores = m.MapaFiltro(request.GET or None).valores()
    muestra = simbolos.muestra()
    filtros = request.GET.copy()
    filtros.pop('red', None)
    consulta = filtros.urlencode()
    return render(request, 'conexiones/mapa.html', {
        'titulo': 'Mapa de red', 'menu_clave': 'conexiones.mapa',
        'filtro': m.MapaFiltro(initial={c: v for c, v in valores.items() if v not in (None, False)}),
        'errores_filtro': errores, 'hay_filtros': any(valores.values()),
        'url_datos': reverse('conexiones:mapa_datos') + (f'?{consulta}' if consulta else ''),
        'refresco': m.REFRESCO, 'refresco_minutos': m.REFRESCO // 60, 'niveles': m.NIVELES,
        'url_ubicaciones_ocultas': reverse('ubicaciones:ubicacion_lista') + '?en_mapa=false',
        'muestra': muestra, 'sprite': simbolos.sprite(muestra['dibujos'])})


@login_required
@permission_required('conexiones.view_enlace', raise_exception=True)
@gzip_page
def mapa_datos(request):
    """Los datos del mapa en JSON (conexiones/mapa.py: datos), con los mismos filtros que la página. Comprimidos si el
    navegador lo acepta (con cientos de máquinas, medio mega cada pocos minutos en cada pestaña abierta; ni Django ni
    el proxy comprimen lo demás). No lleva nada secreto junto a algo que escriba quien pide (lo que hace falta para
    BREACH): solo el inventario y los mensajes fijos de los filtros."""
    from . import mapa as m
    texto = json.dumps(m.datos(request.GET, request.user), cls=DjangoJSONEncoder, ensure_ascii=False,
                       separators=(',', ':'))
    return HttpResponse(texto.translate(ESCAPES_JSON), content_type='application/json; charset=utf-8')


@login_required
@permission_required('conexiones.view_enlace', raise_exception=True)
def mapa_buscar(request):
    """Lo que coincide con lo buscado en el mapa (?q=, con los filtros de la página) y no sale en él: cuántas y las
    primeras, con su ficha y por qué (conexiones/mapa_buscar.py: fuera_del_mapa). Lo que sí sale lo busca el navegador
    en los datos que ya tiene (static/conexiones/mapa-buscar.js). En JSON, escapado como el de los datos."""
    from .mapa_buscar import fuera_del_mapa
    texto = json.dumps(fuera_del_mapa(request.GET, request.user), cls=DjangoJSONEncoder, ensure_ascii=False,
                       separators=(',', ':'))
    return HttpResponse(texto.translate(ESCAPES_JSON), content_type='application/json; charset=utf-8')


# ---------------------------------------------------------------------------------------------- enlaces sugeridos
# las que enseña la página como mucho (cada una con su casilla: lejos del tope de campos de un formulario de Django,
# 1000); con más, que se filtren
TOPE_SUGERENCIAS = 300
CLAVE_SUGERENCIA = re.compile(r'[0-9]{1,18}-[0-9]{1,18}-[0-9]{1,18}')


def _volver(request, defecto):
    destino = request.POST.get('next', '')
    if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
        return destino
    return defecto


def _quien(request):
    return request.user.get_full_name() or request.user.username


@login_required
@permission_required('conexiones.view_enlace', raise_exception=True)
def sugerencias(request):
    """Conexiones → Enlaces sugeridos (conexiones/sugerencias.py), con sus filtros: ?confianza=&criterio=&maquina=&q=."""
    from . import sugerencias as s
    from .models import SugerenciaDescartada
    confianza = request.GET.get('confianza', '')
    criterio = request.GET.get('criterio', '')
    confianza = confianza if confianza in s.CONFIANZAS else ''
    criterio = criterio if criterio in s.CRITERIOS else ''
    maquina = un_id(request.GET.get('maquina', ''))
    q = request.GET.get('q', '')[:100]
    todas = s.sugerencias()
    vistas = s.filtra(todas, confianza, criterio, maquina, q)
    de_maquina = None
    if maquina is not None:
        from maquinas.models import Maquina
        de_maquina = Maquina.objects.filter(pk=maquina).first()
    return render(request, 'conexiones/sugerencias.html', {
        'titulo': 'Enlaces sugeridos', 'menu_clave': 'conexiones.sugerencias',
        'sugerencias': vistas[:TOPE_SUGERENCIAS], 'n': len(vistas), 'total': len(todas),
        'cortadas': len(vistas) > TOPE_SUGERENCIAS, 'tope': TOPE_SUGERENCIAS,
        'confianzas': [(c, texto) for c, (texto, _) in s.CONFIANZAS.items()], 'criterios': list(s.CRITERIOS.items()),
        'confianza': confianza, 'criterio': criterio, 'maquina': de_maquina, 'q': q,
        'hay_filtros': bool(confianza or criterio or maquina is not None or q.strip()),
        'resumen': [(texto, color, sum(1 for x in todas if x.confianza == c))
                    for c, (texto, color) in s.CONFIANZAS.items()],
        'descartadas': SugerenciaDescartada.objects.count()})


def _claves(request):
    """Las sugerencias que llegan: la del botón de una fila («una») o las marcadas («s»). None si alguna no es una
    clave (un 400)."""
    claves = [request.POST['una']] if request.POST.get('una') else request.POST.getlist('s')
    if not all(CLAVE_SUGERENCIA.fullmatch(c) for c in claves):
        return None
    return list(dict.fromkeys(claves))


def _las_que_siguen(claves):
    """De esas claves, las sugerencias que siguen saliendo hoy (se vuelven a calcular: otra persona ha podido crear el
    enlace o descartarla), y cuántas ya no."""
    from .sugerencias import sugerencias as todas
    por_clave = {s.clave: s for s in todas()}
    siguen = [por_clave[c] for c in claves if c in por_clave]
    return siguen, len(claves) - len(siguen)


def _ya_no(n):
    return (f'{n} ya no {"salía" if n == 1 else "salían"}: alguien ha creado ese enlace, o lo ha descartado, o han '
            f'cambiado los datos.')


# pg_advisory_xact_lock(CANDADO_ENLACE, hashtext('<id menor>-<id mayor>')): un enlace sugerido entre las mismas dos
# máquinas cada vez (los demás candados de la base, en nucleo/management/commands/limpieza_diaria.py)
CANDADO_ENLACE = 7203106


@login_required
@require_POST
@permission_required('conexiones.add_enlace', raise_exception=True)
def sugerencias_crear(request):
    """Crea los enlaces sugeridos que llegan (con origen «Sugerencia aceptada»), cada uno comprobado como en su
    formulario: uno que ya no vale (su puerto ya está en otro enlace) no se crea y se dice por qué. Cada uno, con el
    candado de sus dos máquinas (CANDADO_ENLACE) mientras se comprueba y se guarda: un doble clic (dos peticiones a la
    vez) no lo crea dos veces (los enlaces sin puerto, de «Misma ubicación», no tienen una restricción en la base que lo
    pare) ni da un error de la aplicación (los de un puerto, sí: la segunda choca con ella y dice que ya está). Un
    candado propio, no las filas de las máquinas: así no espera a quien las está cambiando (una importación larga) ni
    choca con él."""
    from .models import Enlace, OrigenEnlace
    claves = _claves(request)
    if claves is None:
        return HttpResponseBadRequest('Sugerencia no válida.')
    volver = _volver(request, reverse('conexiones:sugerencias'))
    if not claves:
        messages.warning(request, 'No has marcado ninguna.')
        return HttpResponseRedirect(volver)
    siguen, ya_no = _las_que_siguen(claves)
    creados, errores = [], []
    for s in siguen:
        enlace = Enlace(equipo_a=s.equipo, equipo_b=s.otro, puerto_b=s.puerto, origen=OrigenEnlace.SUGERENCIA)
        motivo = f'Enlace sugerido aceptado ({", ".join(s.criterios_texto).lower()})'
        try:
            with transaction.atomic(), pghistory.context(motivo=motivo):
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_advisory_xact_lock(%s::integer, hashtext(%s))',
                                   [CANDADO_ENLACE, '-'.join(str(pk) for pk in sorted((s.equipo.pk, s.otro.pk)))])
                enlace.full_clean()
                enlace.save()
        except ValidationError as e:
            errores.append(f'«{enlace}»: {" ".join(e.messages)}')
        except IntegrityError:
            errores.append(f'«{enlace}»: ya está (lo acaba de crear otra petición).')
        else:
            creados.append(enlace)
    if creados:
        if len(creados) == 1:
            messages.success(request, format_html('Enlace creado: <a href="{}">{}</a>.', creados[0].get_absolute_url(),
                                                  creados[0]))
        else:
            messages.success(request, f'{len(creados)} enlaces creados.')
    for error in errores:
        messages.error(request, f'No se ha creado {error}')
    if ya_no:
        messages.warning(request, _ya_no(ya_no))
    return HttpResponseRedirect(volver)


@login_required
@require_POST
@permission_required('conexiones.add_enlace', raise_exception=True)
def sugerencias_descartar(request):
    """Descarta las sugerencias que llegan: cada una, por cada uno de sus motivos (si luego sale por otro, vuelve)."""
    from .models import SugerenciaDescartada
    claves = _claves(request)
    if claves is None:
        return HttpResponseBadRequest('Sugerencia no válida.')
    volver = _volver(request, reverse('conexiones:sugerencias'))
    if not claves:
        messages.warning(request, 'No has marcado ninguna.')
        return HttpResponseRedirect(volver)
    siguen, ya_no = _las_que_siguen(claves)
    quien = _quien(request)
    for s in siguen:
        for criterio in s.criterios:
            SugerenciaDescartada.objects.get_or_create(equipo=s.equipo, otro=s.otro, puerto=s.puerto,
                                                       criterio=criterio, defaults={'por': quien})
    if siguen:
        n = len(siguen)
        messages.success(request, f'{n} sugerencia{"s" if n != 1 else ""} descartada{"s" if n != 1 else ""}: no '
                                  f'{"volverá" if n == 1 else "volverán"} a salir por el mismo motivo.')
    if ya_no:
        messages.warning(request, _ya_no(ya_no))
    return HttpResponseRedirect(volver)


@login_required
@require_POST
@permission_required('conexiones.add_enlace', raise_exception=True)
def sugerencias_recuperar(request):
    """Vuelve a sacar todas las descartadas."""
    from .models import SugerenciaDescartada
    n, _ = SugerenciaDescartada.objects.all().delete()
    messages.success(request, f'{n} descartada{"s" if n != 1 else ""} vuelve{"n" if n != 1 else ""} a salir (las que '
                              f'sigan valiendo).')
    return HttpResponseRedirect(_volver(request, reverse('conexiones:sugerencias')))
