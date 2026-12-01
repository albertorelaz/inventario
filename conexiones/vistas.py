from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import render
from django.utils.html import format_html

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
                  {'titulo': 'Diagrama de la red', 'menu_clave': 'conexiones.diagrama',
                   **dibujo.de_pagina(dibujo.DiagramaFiltro(request.GET), request.user)})
