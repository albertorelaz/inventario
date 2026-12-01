from nucleo.rutas import rutas

from . import filtros, formularios, tablas
from .models import LineaMovil, Prestamo
from .vistas import Devolver, PrestamoLista, PrestamoNuevo

app_name = 'prestamos'

urlpatterns = [
    # los préstamos van en la raíz (/prestamos/, /prestamos/3/); Devolver, /prestamos/3/devolver/ (solo POST)
    *rutas(Prestamo, tablas.PrestamoTabla, filtros.PrestamoFiltro, formularios.PrestamoFormulario,
           lista=PrestamoLista, nuevo=PrestamoNuevo, extra=[('devolver/', Devolver, 'devolver')]),
    # las líneas móviles, en /prestamos/lineas-moviles/
    *rutas(LineaMovil, tablas.LineaMovilTabla, filtros.LineaMovilFiltro, formularios.LineaMovilFormulario),
]
