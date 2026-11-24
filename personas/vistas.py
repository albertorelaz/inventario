from django.db.models import Prefetch

from nucleo.vistas import Editar, Ficha, Nuevo

from . import cuentas


class ContactoFicha(Ficha):
    def precarga(self):
        from perifericos.models import Periferico

        from .models import Asignacion
        # tarjetas "Máquinas" (con su icono, su categoría y el rol) y "Periféricos" (con su modelo)
        return ('grupos',
                Prefetch('asignaciones', Asignacion.objects.select_related('maquina__categoria', 'maquina__cluster', 'rol')),
                Prefetch('perifericos', Periferico.objects.select_related('modelo__fabricante')))

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # su cuenta en el inventario, enlazada a Administración para quien puede verla allí
        for campo in ctx.get('campos', ()):
            if campo.get('campo') == 'cuenta' and self.object.cuenta_id:
                campo['valor'] = cuentas.html(self.object.cuenta, self.request.user)
        return ctx


class ConQuienLoUsa:
    """El formulario de una persona sabe quién lo usa: la cuenta en el inventario solo la cambia quien gestiona las
    cuentas."""

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), 'usuario': self.request.user}


class ContactoNuevo(ConQuienLoUsa, Nuevo):
    pass


class ContactoEditar(ConQuienLoUsa, Editar):
    pass
