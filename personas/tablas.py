import django_tables2 as tables
from django.utils.html import format_html, format_html_join

from nucleo.tablas import TablaBase

from .models import Asignacion, Contacto, GrupoContactos, RolContacto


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

    def render_maquinas(self, record):
        maquinas = [a.maquina for a in record.asignaciones.all()]
        return format_html_join(', ', '<a href="{}">{}</a>', ((m.get_absolute_url(), m) for m in maquinas)) or '—'


class GrupoContactosTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    padre = tables.Column(linkify=True)         # por su ruta: se ve dónde está cada uno
    responsable = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = GrupoContactos
        fields = ('nombre', 'padre', 'responsable', 'descripcion')


class RolContactoTabla(TablaBase):
    nombre = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = RolContacto
        fields = ('nombre', 'descripcion')


class AsignacionTabla(TablaBase):
    maquina = tables.Column(linkify=True)
    contacto = tables.Column(linkify=True)
    rol = tables.Column(linkify=True)
    editar = tables.TemplateColumn('<a href="{{ record.get_absolute_url }}">ver</a>', orderable=False, verbose_name='')

    class Meta(TablaBase.Meta):
        model = Asignacion
        fields = ('maquina', 'contacto', 'rol', 'prioridad', 'editar')
