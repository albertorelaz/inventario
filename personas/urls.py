from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import Asignacion, Contacto, GrupoContactos, RolContacto

app_name = 'personas'

urlpatterns = [
    *rutas(GrupoContactos, tablas.GrupoContactosTabla, filtros.GrupoContactosFiltro, formularios.GrupoContactosFormulario),
    *rutas(RolContacto, tablas.RolContactoTabla, filtros.RolContactoFiltro, formularios.RolContactoFormulario),
    *rutas(Asignacion, tablas.AsignacionTabla, filtros.AsignacionFiltro, formularios.AsignacionFormulario),
    # los contactos van en la raíz (/personas/, /personas/12/)
    *rutas(Contacto, tablas.ContactoTabla, filtros.ContactoFiltro, formularios.ContactoFormulario,
           ficha=vistas.ContactoFicha, nuevo=vistas.ContactoNuevo, editar=vistas.ContactoEditar),
]
