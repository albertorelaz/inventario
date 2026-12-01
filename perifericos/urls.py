from django.urls import path

from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import Periferico, TipoPeriferico

app_name = 'perifericos'

# los periféricos van en la raíz (/perifericos/, /perifericos/3/); el menú filtra por tipo. Su catálogo de tipos, en
# /perifericos/tipos/ (la ficha de un periférico es un número: no chocan)
urlpatterns = [
    *rutas(TipoPeriferico, tablas.TipoPerifericoTabla, filtros.TipoPerifericoFiltro,
           formularios.TipoPerifericoFormulario),
    *rutas(Periferico, tablas.PerifericoTabla, filtros.PerifericoFiltro, formularios.PerifericoFormulario,
           lista=vistas.PerifericoLista, ficha=vistas.PerifericoFicha),
    # «Marcar verificados» (lo que se ve en la lista, o uno desde su ficha), solo por POST
    path('marcar-verificados/', vistas.marcar_verificados, name='marcar_verificados'),
    # la Ubicación del formulario, con las de la sede elegida (lo pide htmx al cambiarla)
    path('ubicaciones-de-la-sede/', vistas.ubicaciones_de_la_sede, name='ubicaciones_de_la_sede'),
]
