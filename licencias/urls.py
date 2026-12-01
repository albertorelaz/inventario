from django.urls import path

from nucleo.rutas import rutas

from . import filtros, formularios, tablas
from .models import AsignacionLicencia, Licencia
from .vistas import Liberar, LiberarSusLicencias, LicenciaFicha, LicenciaLista

app_name = 'licencias'

urlpatterns = [
    # «Liberar sus licencias» de una persona que se va: el pk es el de la persona
    path('asignaciones/de-la-persona/<int:pk>/liberar/', LiberarSusLicencias.as_view(), name='liberar_sus_licencias'),
    *rutas(AsignacionLicencia, tablas.AsignacionLicenciaTabla, filtros.AsignacionLicenciaFiltro,
           formularios.AsignacionLicenciaFormulario, extra=[('liberar/', Liberar, 'liberar')]),
    # las licencias van en la raíz (/licencias/, /licencias/3/)
    *rutas(Licencia, tablas.LicenciaTabla, filtros.LicenciaFiltro, formularios.LicenciaFormulario,
           ficha=LicenciaFicha, lista=LicenciaLista),
]
