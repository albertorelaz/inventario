from nucleo.vistas import Editar, Ficha, Nuevo

from . import cuentas


class ContactoFicha(Ficha):
    """La ficha de la persona, que es su página de usuario: lo que tiene, de lo que es responsable y lo que tuvo
    (personas.fichas.pagina_de_usuario), cada tarjeta con una consulta de sus primeras filas (y su número solo si hay
    más), sin consultas por fila."""

    def precarga(self):
        # los grupos de Datos (por su ruta); las tarjetas traen lo suyo
        return ('grupos',)

    def get_context_data(self, **kwargs):
        from .fichas import pagina_de_usuario
        ctx = super().get_context_data(**kwargs)
        # su cuenta en el inventario, enlazada a Administración para quien puede verla allí
        for campo in ctx.get('campos', ()):
            if campo.get('campo') == 'cuenta' and self.object.cuenta_id:
                campo['valor'] = cuentas.html(self.object.cuenta, self.request.user)
        if self.pestana == 'general':
            ctx.update(pagina_de_usuario(self.object, self.request))
            # en la cabecera, el móvil de la fila «Móvil» de Datos (la pone prestamos: CAMPOS_DE_FUERA), tal cual
            ctx['movil'] = next((c['valor'] for c in ctx['campos'] if c.get('campo') == 'movil'), None)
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
