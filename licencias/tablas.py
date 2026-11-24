import django_tables2 as tables
from django.utils.html import format_html

from nucleo.caducidad import caducidad_html
from nucleo.tablas import ColumnaEstado, TablaBase

from .models import AsignacionLicencia, Licencia, importe_texto


def suma_coste_anual(table):
    """Al pie de la columna: la suma del coste anual de todo lo filtrado (no solo de la página), en una consulta."""
    total = table.data.data.coste_anual_total() if hasattr(table.data.data, 'coste_anual_total') else None
    return format_html('<span class="text-secondary small">Suma</span> {}', importe_texto(total or 0))


class LicenciaTabla(TablaBase):
    producto = tables.Column(linkify=True)
    estado = ColumnaEstado(order_by=('caducidad',))
    fabricante = tables.Column(linkify=True)
    puestos = tables.Column(empty_values=(), verbose_name='Puestos usados')
    caducidad = tables.Column(empty_values=())
    # calculado por la base en la lista (LicenciaLista: con_coste_anual), para ordenar por él y sumarlo
    coste_anual = tables.Column(empty_values=(), verbose_name='Coste anual', order_by=('coste_calculado',),
                                attrs={'td': {'class': 'text-end text-nowrap'}, 'th': {'class': 'text-end'},
                                       'tf': {'class': 'text-end text-nowrap'}}, footer=suma_coste_anual)
    responsable = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Licencia
        fields = ('producto', 'estado', 'fabricante', 'tipo', 'puestos', 'caducidad', 'coste_anual', 'responsable')

    def render_coste_anual(self, record):
        if record.coste_anual is None:
            return format_html('<span class="text-secondary">{}</span>', '—')
        return record.coste_anual_texto()

    def render_puestos(self, record):
        usados = record.usados()
        if record.puestos is None:
            return format_html('{} <span class="text-secondary small">· sin límite</span>', usados)
        if usados > record.puestos:
            return format_html('<span class="badge bg-red-lt" title="Más asignaciones que puestos comprados">{} de {}</span>',
                               usados, record.puestos)
        return f'{usados} de {record.puestos}'

    def render_caducidad(self, record):
        return caducidad_html(record)


class AsignacionLicenciaTabla(TablaBase):
    licencia = tables.Column(linkify=True)
    destino = tables.Column(empty_values=(), verbose_name='Asignada a', order_by=('contacto__nombre', 'maquina__nombre'))
    desde = tables.Column()
    hasta = tables.Column(empty_values=())
    # Liberar: un botón en las vigentes, para quien puede cambiarlas
    liberar = tables.TemplateColumn(template_name='licencias/inc/liberar.html', orderable=False, verbose_name='')
    ver = tables.TemplateColumn('<a href="{{ record.get_absolute_url }}">ver</a>', orderable=False, verbose_name='')

    class Meta(TablaBase.Meta):
        model = AsignacionLicencia
        fields = ('licencia', 'destino', 'desde', 'hasta', 'notas', 'liberar', 'ver')

    def render_destino(self, record):
        if record.contacto_id:
            return format_html('<i class="ti ti-user text-secondary" aria-hidden="true"></i> <a href="{}">{}</a>',
                               record.contacto.get_absolute_url(), record.contacto)
        m = record.maquina
        detalle = ' · '.join(x for x in (m.get_tipo_display(), str(m.categoria or '')) if x)
        return format_html('<i class="ti ti-device-desktop text-secondary" aria-hidden="true"></i> <a href="{}">{}</a> '
                           '<span class="text-secondary small">{}</span>', m.get_absolute_url(), m, detalle)

    def render_desde(self, value):
        return f'{value:%d/%m/%Y}'

    def render_hasta(self, record):
        """La fecha de fin (si tiene) con «Vigente» o «Terminada»."""
        fecha = f'{record.hasta:%d/%m/%Y} ' if record.hasta else ''
        if record.vigente:
            return format_html('{}<span class="badge bg-green-lt">Vigente</span>', fecha)
        return format_html('{}<span class="badge bg-secondary-lt">Terminada</span>', fecha)
