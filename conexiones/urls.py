from django.urls import path

from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import Enlace, MacVista, PuertoRed

app_name = 'conexiones'

urlpatterns = [
    *rutas(PuertoRed, tablas.PuertoRedTabla, filtros.PuertoRedFiltro, formularios.PuertoRedFormulario,
           ficha=vistas.PuertoRedFicha, lista=vistas.PuertoRedLista),
    *rutas(MacVista, tablas.MacVistaTabla, filtros.MacVistaFiltro, formularios.MacVistaFormulario,
           ficha=vistas.MacVistaFicha, lista=vistas.MacVistaLista),
    *rutas(Enlace, tablas.EnlaceTabla, filtros.EnlaceFiltro, formularios.EnlaceFormulario, ficha=vistas.EnlaceFicha),
    path('diagrama/', vistas.diagrama, name='diagrama'),
    path('mapa/', vistas.mapa, name='mapa'),
    path('mapa/datos/', vistas.mapa_datos, name='mapa_datos'),
    path('mapa/buscar/', vistas.mapa_buscar, name='mapa_buscar'),
    path('sugerencias/', vistas.sugerencias, name='sugerencias'),
    path('sugerencias/crear/', vistas.sugerencias_crear, name='sugerencias_crear'),
    path('sugerencias/descartar/', vistas.sugerencias_descartar, name='sugerencias_descartar'),
    path('sugerencias/recuperar/', vistas.sugerencias_recuperar, name='sugerencias_recuperar'),
]
