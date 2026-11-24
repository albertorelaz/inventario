import django_tables2 as tables
from django.utils.html import format_html_join

from nucleo.caducidad import caducidad_html
from nucleo.tablas import ColumnaEstado, TablaBase

from .models import Certificado


class CertificadoTabla(TablaBase):
    nombre_comun = tables.Column(linkify=True, verbose_name='Certificado')
    estado = ColumnaEstado(order_by=('caducidad',))
    caducidad = tables.Column()
    instalado = tables.Column(empty_values=(), orderable=False, verbose_name='Instalado en')
    responsable = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Certificado
        fields = ('nombre_comun', 'estado', 'caducidad', 'emisor', 'instalado', 'renovacion', 'responsable')

    def render_caducidad(self, record):
        return caducidad_html(record)

    def render_instalado(self, record):
        maquinas = sorted(record.maquinas.all(), key=lambda m: m.nombre)
        return format_html_join(', ', '<a href="{}">{}</a>', ((m.get_absolute_url(), m) for m in maquinas)) or '—'
