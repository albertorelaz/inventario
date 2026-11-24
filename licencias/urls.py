from nucleo.rutas import rutas

from . import filtros, formularios, tablas
from .models import AsignacionLicencia, Licencia
from .vistas import Liberar, LicenciaFicha, LicenciaLista

app_name = 'licencias'

urlpatterns = [
    *rutas(AsignacionLicencia, tablas.AsignacionLicenciaTabla, filtros.AsignacionLicenciaFiltro,
           formularios.AsignacionLicenciaFormulario, extra=[('liberar/', Liberar, 'liberar')]),
    # las licencias van en la raíz (/licencias/, /licencias/3/)
    *rutas(Licencia, tablas.LicenciaTabla, filtros.LicenciaFiltro, formularios.LicenciaFormulario,
           ficha=LicenciaFicha, lista=LicenciaLista),
]
