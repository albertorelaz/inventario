from django.urls import path

from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import EquipoDescubierto, PerfilAcceso, WebEncontrada

app_name = 'descubrimiento'


def cambia(urls, modelo, formulario, **propias):
    """Las URLs de rutas() con algunas de sus vistas cambiadas por otras propias ({'nuevo': Vista, 'editar': Vista}),
    con las mismas direcciones y los mismos nombres."""
    salida = []
    for url in urls:
        accion = url.name.removeprefix(f'{modelo._meta.model_name}_')
        vista = propias.get(accion)
        if vista is not None:
            url = path(str(url.pattern), vista.as_view(model=modelo, form_class=formulario), name=url.name)
        salida.append(url)
    return salida


def sin(urls, *acciones):
    """Las URLs de rutas() sin las de esas acciones ('nuevo'...)."""
    return [u for u in urls if not any(u.name.endswith(f'_{a}') for a in acciones)]


urlpatterns = [
    *cambia(rutas(PerfilAcceso, tablas.PerfilAccesoTabla, filtros.PerfilAccesoFiltro,
                  formularios.PerfilAccesoFormulario, ficha=vistas.PerfilAccesoFicha, lista=vistas.PerfilAccesoLista),
            PerfilAcceso, formularios.PerfilAccesoFormulario,
            nuevo=vistas.PerfilAccesoNuevo, editar=vistas.PerfilAccesoEditar),
    # leer un equipo con el perfil, sin guardar nada
    path(f'{PerfilAcceso.URL}/<int:pk>/probar/', vistas.PerfilAccesoProbar.as_view(), name='perfilacceso_probar'),
    # pedir la clave de API al cortafuegos con el usuario y la contraseña de su cuenta (que no se guardan)
    path(f'{PerfilAcceso.URL}/<int:pk>/clave-api/', vistas.PerfilAccesoClaveAPI.as_view(),
         name='perfilacceso_clave_api'),
    # sin «Añadir»: la cola la llenan el descubrimiento y los resultados de escaneo
    *sin(rutas(EquipoDescubierto, tablas.EquipoDescubiertoTabla, filtros.EquipoDescubiertoFiltro,
               formularios.EquipoDescubiertoFormulario, ficha=vistas.EquipoDescubiertoFicha,
               lista=vistas.EquipoDescubiertoLista), 'nuevo'),
    # los botones de su ficha
    path(f'{EquipoDescubierto.URL}/<int:pk>/alta/', vistas.EquipoDescubiertoAlta.as_view(),
         name='equipodescubierto_alta'),
    path(f'{EquipoDescubierto.URL}/<int:pk>/asociar/', vistas.EquipoDescubiertoAsociar.as_view(),
         name='equipodescubierto_asociar'),
    path(f'{EquipoDescubierto.URL}/<int:pk>/ignorar/', vistas.EquipoDescubiertoIgnorar.as_view(),
         name='equipodescubierto_ignorar'),
    path(f'{EquipoDescubierto.URL}/<int:pk>/pendiente/', vistas.EquipoDescubiertoPendiente.as_view(),
         name='equipodescubierto_pendiente'),
    # las apps encontradas: sin «Añadir», las apunta la lectura de las webs del escáner
    *sin(rutas(WebEncontrada, tablas.WebEncontradaTabla, filtros.WebEncontradaFiltro,
               formularios.WebEncontradaFormulario, ficha=vistas.WebEncontradaFicha,
               lista=vistas.WebEncontradaLista), 'nuevo'),
    # los botones de su ficha
    path(f'{WebEncontrada.URL}/<int:pk>/alta/', vistas.WebEncontradaAlta.as_view(), name='webencontrada_alta'),
    path(f'{WebEncontrada.URL}/<int:pk>/descartar/', vistas.WebEncontradaDescartar.as_view(),
         name='webencontrada_descartar'),
    path(f'{WebEncontrada.URL}/<int:pk>/mostrar/', vistas.WebEncontradaMostrar.as_view(),
         name='webencontrada_mostrar'),
    # su gestión remota: asociarla a su máquina (o descartarla) y añadir su IP a la máquina
    path(f'{WebEncontrada.URL}/<int:pk>/gestion/', vistas.WebEncontradaGestion.as_view(),
         name='webencontrada_gestion'),
    # «Descartar las de este filtro», desde la lista
    path(f'{WebEncontrada.URL}/descartar-varias/', vistas.WebEncontradaDescartarVarias.as_view(),
         name='webencontrada_descartar_varias'),
    # la lectura por Redfish de la gestión remota de un servidor: su perfil, su destino, «Leer ahora» (la
    # administración) y lo que propone para su máquina (quien cambia las máquinas)
    path(f'{WebEncontrada.URL}/<int:pk>/redfish/', vistas.WebEncontradaRedfish.as_view(), name='webencontrada_redfish'),
    path(f'{WebEncontrada.URL}/redfish-varias/', vistas.WebEncontradaRedfishVarias.as_view(),
         name='webencontrada_redfish_varias'),
    path(f'{WebEncontrada.URL}/<int:pk>/redfish/propuesta/', vistas.WebEncontradaRedfishPropuesta.as_view(),
         name='webencontrada_redfish_propuesta'),
]
