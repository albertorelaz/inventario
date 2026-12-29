from functools import wraps

from django.http import Http404
from django.urls import path

from nucleo.ajustes import usa_vrf
from nucleo.rutas import rutas

from . import filtros, formularios, tablas, vistas
from .models import VRF, DireccionIP, PuertoAbierto, Rango, Segmento

app_name = 'red'


def _solo_con_vrf(vista):
    """Sin «Usa VRF» en Ajustes, las VRF no existen en la aplicación: sus páginas dan 404 aunque se escriba su
    dirección. Antes, como en todas, entrar (quien no ha entrado va a la página de entrar)."""
    @wraps(vista)
    def envuelta(request, *args, **kwargs):
        if request.user.is_authenticated and not usa_vrf():
            raise Http404('Sin «Usa VRF» en Ajustes no hay VRF.')
        return vista(request, *args, **kwargs)
    return envuelta


def _con(urls, **vistas_propias):
    """Las de rutas() con alguna vista cambiada ({nombre de la URL: vista})."""
    return [path(str(u.pattern), vistas_propias[u.name], name=u.name) if u.name in vistas_propias else u for u in urls]


urlpatterns = [
    # las pestañas «Direcciones IP» del segmento y «Puertos abiertos» de la IP: su lista dentro de la ficha
    # (nucleo.vistas.PestanaLista)
    # al guardar un segmento de un VRF marcado «Escanear», el aviso de que no se escanea; el alta, con «En el menú»
    # Automático / Sí / No (la importación sigue con el formulario de rutas(), con su casilla)
    *_con(rutas(Segmento, tablas.SegmentoTabla, filtros.SegmentoFiltro, formularios.SegmentoFormulario,
                ficha=vistas.SegmentoFicha,
                extra=[('ocupacion/', vistas.SegmentoOcupacion, 'ocupacion'), ('ips/', vistas.SegmentoIPs, 'ips')]),
          segmento_nuevo=vistas.SegmentoNuevo.as_view(model=Segmento, form_class=formularios.SegmentoNuevoFormulario),
          segmento_editar=vistas.SegmentoEditar.as_view(model=Segmento, form_class=formularios.SegmentoFormulario)),
    *rutas(DireccionIP, tablas.DireccionIPTabla, filtros.DireccionIPFiltro, formularios.DireccionIPFormulario,
           ficha=vistas.DireccionIPFicha, extra=[('puertos/', vistas.DireccionIPPuertos, 'puertos')]),
    *rutas(Rango, tablas.RangoTabla, filtros.RangoFiltro, formularios.RangoFormulario),
    *[path(str(u.pattern), _solo_con_vrf(u.callback), name=u.name)
      for u in rutas(VRF, tablas.VRFTabla, filtros.VRFFiltro, formularios.VRFFormulario)],
    # los puertos abiertos con algo peligroso a la vista (Descubrimiento → Servicios expuestos)
    path('puertos-abiertos/expuestos/', vistas.ServiciosExpuestos.as_view(), name='servicios_expuestos'),
    # los puertos abiertos no se dan de alta a mano (los rellena el escáner o un CSV de escaneo): sin su página de alta,
    # la lista no enseña «Añadir»
    *[u for u in rutas(PuertoAbierto, tablas.PuertoAbiertoTabla, filtros.PuertoAbiertoFiltro,
                       formularios.PuertoAbiertoFormulario) if u.name != 'puertoabierto_nuevo'],
]
