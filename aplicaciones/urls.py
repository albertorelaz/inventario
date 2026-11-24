from django.urls import path

from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import Aplicacion, Despliegue, Software, SoftwareInstalado

app_name = 'aplicaciones'

urlpatterns = [
    *rutas(Despliegue, tablas.DespliegueTabla, filtros.DespliegueFiltro, formularios.DespliegueFormulario,
           lista=vistas.DespliegueLista),
    *rutas(Software, tablas.SoftwareTabla, filtros.SoftwareFiltro, formularios.SoftwareFormulario,
           ficha=vistas.SoftwareFicha),
    *rutas(SoftwareInstalado, tablas.SoftwareInstaladoTabla, filtros.SoftwareInstaladoFiltro,
           formularios.SoftwareInstaladoFormulario),
    # las aplicaciones van en la raíz (/aplicaciones/, /aplicaciones/3/)
    *rutas(Aplicacion, tablas.AplicacionTabla, filtros.AplicacionFiltro, formularios.AplicacionFormulario,
           ficha=vistas.AplicacionFicha),
    path('mapa/', vistas.mapa, name='mapa'),
]
