from django.urls import path

from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import Sede, TipoUbicacion, Ubicacion

app_name = 'ubicaciones'

urlpatterns = [
    *rutas(TipoUbicacion, tablas.TipoUbicacionTabla, filtros.TipoUbicacionFiltro, formularios.TipoUbicacionFormulario),
    *rutas(Sede, tablas.SedeTabla, filtros.SedeFiltro, formularios.SedeFormulario),
    *rutas(Ubicacion, tablas.UbicacionTabla, filtros.UbicacionFiltro, formularios.UbicacionFormulario),
    # el «Dentro de» del formulario de una ubicación, con las de la sede elegida (lo pide htmx al cambiarla)
    path('dentro-de/', vistas.dentro_de, name='ubicacion_dentro_de'),
]
