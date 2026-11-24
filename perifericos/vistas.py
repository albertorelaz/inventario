from nucleo.vistas import Lista

TITULOS = {'monitor': 'Monitores', 'camara': 'Cámaras', 'microfono': 'Micrófonos', 'otro': 'Otros periféricos'}


class PerifericoLista(Lista):
    """Una sola tabla de periféricos; el título dice qué tipo se está viendo."""
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = TITULOS.get(self.request.GET.get('tipo'), ctx['titulo'])
        return ctx
