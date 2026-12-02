import json

from django.contrib.auth.decorators import login_required, permission_required
from django.core.serializers.json import DjangoJSONEncoder
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.html import format_html
from django.views.decorators.gzip import gzip_page

from nucleo import iconos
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
    valores, errores = m.MapaFiltro(request.GET or None).valores()
    filtros = request.GET.copy()
    filtros.pop('red', None)
    consulta = filtros.urlencode()
    return render(request, 'conexiones/mapa.html', {
        'titulo': 'Mapa de red', 'menu_clave': 'conexiones.mapa',
        'filtro': m.MapaFiltro(initial={c: v for c, v in valores.items() if v not in (None, False)}),
        'errores_filtro': errores, 'hay_filtros': any(valores.values()),
        'url_datos': reverse('conexiones:mapa_datos') + (f'?{consulta}' if consulta else ''),
        'refresco': m.REFRESCO, 'refresco_minutos': m.REFRESCO // 60, 'niveles': m.NIVELES,
        'url_ubicaciones_ocultas': reverse('ubicaciones:ubicacion_lista') + '?en_mapa=false'})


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
