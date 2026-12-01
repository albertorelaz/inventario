from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import Contacto, GrupoContactos

app_name = 'personas'

urlpatterns = [
    *rutas(GrupoContactos, tablas.GrupoContactosTabla, filtros.GrupoContactosFiltro, formularios.GrupoContactosFormulario),
    # los contactos van en la raíz (/personas/, /personas/12/)
    *rutas(Contacto, tablas.ContactoTabla, filtros.ContactoFiltro, formularios.ContactoFormulario,
           ficha=vistas.ContactoFicha, nuevo=vistas.ContactoNuevo, editar=vistas.ContactoEditar),
]
