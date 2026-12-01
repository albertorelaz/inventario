import django_tables2 as tables
from django.utils.html import format_html

from nucleo.tablas import ColumnaConIcono, ColumnaEstado, ColumnaSiNo, TablaBase

from .models import Sede, TipoUbicacion, Ubicacion


class TipoUbicacionTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    icono_propio = tables.Column(empty_values=())

    class Meta(TablaBase.Meta):
        model = TipoUbicacion
        fields = ('nombre', 'icono_propio', 'comentarios')

    def render_icono_propio(self, value):
        return value or format_html('<span class="text-secondary">{}</span>', 'Según el nombre')


class SedeTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    estado = ColumnaEstado()
    responsable = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Sede
        fields = ('nombre', 'codigo', 'estado', 'direccion', 'zona_horaria', 'responsable')


class UbicacionTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    sede = tables.Column(linkify=True)
    padre = tables.Column(linkify=True)
    tipo = tables.Column(linkify=True)
    estado = ColumnaEstado()
    en_mapa = ColumnaSiNo()
    responsable = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Ubicacion
        fields = ('nombre', 'sede', 'padre', 'tipo', 'estado', 'en_mapa', 'responsable')
