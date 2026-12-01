import pghistory
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponseRedirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import generic

from nucleo.vistas import Comun, Ficha, Lista
from personas.models import Contacto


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


class LiberarSusLicencias(Comun, generic.DetailView):
    """«Liberar sus licencias» de una persona que se va: termina de una vez todas las
    asignaciones de licencias que sigue teniendo, como el Liberar de cada una, con Hasta = su fecha de baja si la
    tiene y, si no, hoy; nunca antes del Desde de cada una ni después del Hasta que ya tuviera. Solo de una persona que
    ya no está o tiene fecha de baja. El GET enseña lo que va a pasar y pide confirmarlo; el POST libera, todas en una
    transacción y con el motivo en el historial. Pide cambiar asignaciones de licencias y ver personas."""
    model = Contacto
    template_name = 'licencias/liberar_sus_licencias.html'
    permisos = ('licencias.change_asignacionlicencia', 'personas.view_contacto')

    def get_permission_required(self):
        return self.permisos

    @staticmethod
    def el_dia(persona):
        return persona.fecha_baja or timezone.localdate()

    def no_se_va(self, persona):
        """La vuelta a su ficha, con un aviso, si la persona no se va (sigue y no tiene fecha de baja); si no, None."""
        if persona.activo and not persona.fecha_baja:
            messages.info(self.request, f'«{persona}» sigue y no tiene fecha de baja: sus licencias se liberan cuando '
                                        'se va (Activo = No o una fecha de baja).')
            return HttpResponseRedirect(persona.get_absolute_url())
        return None

    def get(self, request, *args, **kwargs):
        self.object = persona = self.get_object()
        return self.no_se_va(persona) or self.render_to_response(self.get_context_data(object=persona))

    def get_context_data(self, **kwargs):
        from personas.lo_suyo import licencias_que_sigue
        ctx = super().get_context_data(**kwargs)
        dia = self.el_dia(self.object)
        ctx['dia'] = dia
        ctx['filas'] = [{'a': a, 'hasta': max(a.desde, dia)}
                        for a in licencias_que_sigue(self.object).select_related('licencia')
                        .order_by('licencia__producto', 'desde', 'pk')]
        return ctx

    def post(self, request, *args, **kwargs):
        from personas.lo_suyo import licencias_que_sigue
        persona = self.get_object()
        vuelta = self.no_se_va(persona)
        if vuelta:
            return vuelta
        dia = self.el_dia(persona)
        with transaction.atomic(), pghistory.context(motivo=f'Liberar sus licencias: se va «{persona}»'[:500]):
            n = sum(a.libera(dia) for a in licencias_que_sigue(persona).order_by('pk').select_for_update(of=('self',)))
        if n:
            messages.success(request, f'Liberada{"s" if n != 1 else ""} {n} licencia{"s" if n != 1 else ""} de '
                                      f'«{persona}» (hasta el {dia:%d/%m/%Y}, o su Desde si empezaba más tarde).')
        else:
            messages.info(request, f'«{persona}» no tenía licencias que liberar.')
        return HttpResponseRedirect(persona.get_absolute_url())
