import django_tables2 as tables
from django.utils import timezone
from django.utils.html import format_html

from nucleo import iconos
from nucleo.tablas import ColumnaEstado, TablaBase

from .models import Periferico


class PerifericoTabla(TablaBase):
    periferico = tables.Column(accessor='pk', linkify=True, verbose_name='Periférico',
                               order_by=('tipo', 'modelo__nombre', 'num_inventario'))
    estado = ColumnaEstado()
    usuario = tables.Column(linkify=True)
    caracteristicas = tables.Column(empty_values=(), orderable=False, verbose_name='Pantalla')
    ubicacion = tables.Column(linkify=True)
    fin_garantia = tables.Column(verbose_name='Garantía')

    class Meta(TablaBase.Meta):
        model = Periferico
        fields = ('periferico', 'estado', 'usuario', 'num_serie', 'caracteristicas', 'ubicacion', 'fin_garantia')

    def render_periferico(self, record):
        return format_html('{}{}', iconos.de(record, 'me-2'), record)

    def render_ubicacion(self, value):
        """Con su sede delante («Sede central · Edificio B / Planta 1»): la lista no tiene columna Sede."""
        return value.texto_completo()

    def render_caracteristicas(self, record):
        return record.caracteristicas() or '—'

    def render_fin_garantia(self, value):
        if value < timezone.localdate():
            return format_html('<span class="text-secondary" title="Fuera de garantía">{} · vencida</span>', f'{value:%d/%m/%Y}')
        return f'{value:%d/%m/%Y}'
