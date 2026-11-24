from nucleo.rutas import rutas

from . import filtros, formularios, tablas
from .models import Periferico
from .vistas import PerifericoLista

app_name = 'perifericos'

# los periféricos van en la raíz (/perifericos/, /perifericos/3/); el menú filtra por tipo
urlpatterns = rutas(Periferico, tablas.PerifericoTabla, filtros.PerifericoFiltro, formularios.PerifericoFormulario,
                    lista=PerifericoLista)
