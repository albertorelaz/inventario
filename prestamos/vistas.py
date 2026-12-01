from django.contrib import messages
from django.http import HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import generic

from nucleo.vistas import Comun, Lista, Nuevo


class PrestamoLista(Lista):
    """La lista de préstamos, con el estado calculado en la misma consulta (para ordenar por él)."""

    def get_queryset(self):
        return super().get_queryset().con_estado()


class PrestamoNuevo(Nuevo):
    """El alta de un préstamo: «Entregado por» es la cuenta que lo registra. No sale en el formulario, y ni
    editarlo ni devolverlo lo cambian."""

    def form_valid(self, form):
        form.instance.entregado_por = self.request.user
        return super().form_valid(form)


class Devolver(Comun, generic.detail.SingleObjectMixin, generic.View):
    """Devolver un préstamo (como Liberar una asignación de licencia): Devuelto el = hoy, o su Desde si empieza
    más tarde, sin preguntar fecha (si hace falta otra, se edita). No lo borra: queda en la lista con el estado
    Devuelto. Solo por POST, con el permiso de cambiar préstamos; vuelve a donde estaba (volver, si es de esta web) o
    a la ficha del préstamo."""
    accion = 'change'
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        prestamo = self.get_object()
        if prestamo.devuelve():
            messages.success(request, f'Devuelto: «{prestamo.persona}» ya no tiene «{prestamo.lo_prestado()}» '
                                      f'(el {prestamo.devuelto_el:%d/%m/%Y}).')
        else:
            messages.info(request, f'«{prestamo}» ya estaba devuelto (el {prestamo.devuelto_el:%d/%m/%Y}).')
        destino = request.POST.get('volver')
        if not (destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()})):
            destino = prestamo.get_absolute_url()
        return HttpResponseRedirect(destino)
