import django_tables2 as tables
from django.utils.html import format_html, format_html_join

from maquinas.models import EstadoMaquina
from nucleo.tablas import TablaBase

from .models import Contacto, GrupoContactos


class ContactoTabla(TablaBase):
    login = tables.Column(linkify=True, attrs={'td': {'class': 'font-monospace'}})
    nombre = tables.Column(linkify=True)
    sede = tables.Column(linkify=True)
    grupos = tables.Column(empty_values=(), orderable=False, verbose_name='Grupos')
    maquinas = tables.Column(empty_values=(), orderable=False, verbose_name='Máquinas')

    class Meta(TablaBase.Meta):
        model = Contacto
        fields = ('login', 'nombre', 'codigo', 'tipo', 'sede', 'grupos', 'cargo', 'correo', 'maquinas')

    def render_nombre(self, value, record):
        # las que ya no están solo salen con el filtro Activo: con la marca
        if record.activo:
            return value
        return format_html('{} <span class="badge bg-secondary-lt ms-1">Ya no está</span>', value)

    def render_grupos(self, record):
        # cada uno por su ruta, ya leída con la fila (Contacto.PREFETCH)
        return format_html_join(', ', '<a href="{}">{}</a>', ((g.get_absolute_url(), g) for g in record.grupos.all())) or '—'

    def _ve_maquinas(self):
        """¿Puede la cuenta ver las máquinas? Si no, la columna Máquinas no sale (en la página) o sale vacía (al
        exportar lo que se ve): no ve sus nombres en otra lista. Sin petición (desde el código), sí."""
        request = getattr(self, 'request', None)
        return request is None or request.user.has_perm('maquinas.view_maquina')

    def before_render(self, request):
        super().before_render(request)
        if not self._ve_maquinas() and 'maquinas' in self.columns.names():
            self.columns.hide('maquinas')

    def render_maquinas(self, record):
        if not self._ve_maquinas():
            return '—'
        # las que tiene a su cargo, sin las retiradas (ya leídas con la fila: Contacto.PREFETCH)
        maquinas = [m for m in record.maquinas.all() if m.estado != EstadoMaquina.RETIRADA]
        return format_html_join(', ', '<a href="{}">{}</a>', ((m.get_absolute_url(), m) for m in maquinas)) or '—'


class GrupoContactosTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    padre = tables.Column(linkify=True)         # por su ruta: se ve dónde está cada uno
    responsable = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = GrupoContactos
        fields = ('nombre', 'padre', 'responsable', 'descripcion')
