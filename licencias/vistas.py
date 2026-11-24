from django.contrib import messages
from django.http import HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import generic

from nucleo.vistas import Comun, Ficha, Lista


class LicenciaLista(Lista):
    """La lista de licencias, con el coste anual calculado en la misma consulta (para ordenar por él y sumarlo)."""

    def get_queryset(self):
        return super().get_queryset().con_coste_anual()


class LicenciaFicha(Ficha):
    """La ficha de la licencia, con el coste anual en «Datos», detrás de la periodicidad del pago."""

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        campos = ctx.get('campos')
        if campos is not None:
            coste = self.object.coste_anual
            sitio = next((i + 1 for i, c in enumerate(campos) if c.get('campo') == 'periodicidad'), len(campos))
            campos.insert(sitio, {'campo': 'coste_anual', 'etiqueta': 'Coste anual',
                                  'valor': self.object.coste_anual_texto() if coste is not None else None,
                                  'vacio': coste is None})
            ctx['vacios'] = sum(1 for c in campos if c['vacio'])
        return ctx


class Liberar(Comun, generic.detail.SingleObjectMixin, generic.View):
    """Liberar una asignación de licencia: Hasta = hoy, o su Desde si empieza más tarde, sin preguntar fecha
    (si hace falta otra, se edita). No la borra: queda en el histórico («La tuvieron antes»). Solo por POST, con el
    permiso de cambiar asignaciones; vuelve a donde estaba (volver) o a la ficha de su licencia."""
    accion = 'change'
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        asignacion = self.get_object()
        if asignacion.libera():
            messages.success(request, f'Liberada: «{asignacion.destino()}» ya no tiene «{asignacion.licencia}» '
                                      f'(hasta el {asignacion.hasta:%d/%m/%Y}).')
        else:
            messages.info(request, f'«{asignacion}» ya estaba terminada.')
        destino = request.POST.get('volver')
        if not (destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()})):
            destino = asignacion.licencia.get_absolute_url()
        return HttpResponseRedirect(destino)
