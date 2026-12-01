import django_tables2 as tables
from django.utils.html import format_html

from nucleo import iconos
from nucleo.tablas import ColumnaEstado, TablaBase

from .models import LineaMovil, Prestamo


def _fecha(value):
    return f'{value:%d/%m/%Y}'


class PrestamoTabla(TablaBase):
    lo_prestado = tables.Column(empty_values=(), verbose_name='Lo prestado',
                                order_by=('maquina__nombre', 'periferico__num_inventario', 'periferico__num_serie'))
    persona = tables.Column(linkify=True)
    desde = tables.Column()
    devolucion_prevista = tables.Column()
    devuelto_el = tables.Column()
    # calculado por la base en la lista (PrestamoLista: con_estado), para ordenar por él
    estado = ColumnaEstado(empty_values=(), order_by=('estado_calculado',))
    # Devolver (como Liberar): un botón en los que están por devolver, para quien puede cambiarlos
    devolver = tables.TemplateColumn(template_name='prestamos/inc/devolver.html', orderable=False, verbose_name='')
    ver = tables.TemplateColumn('<a href="{{ record.get_absolute_url }}">ver</a>', orderable=False, verbose_name='')

    class Meta(TablaBase.Meta):
        model = Prestamo
        fields = ('lo_prestado', 'persona', 'desde', 'devolucion_prevista', 'devuelto_el', 'estado', 'devolver', 'ver')

    def render_lo_prestado(self, record):
        """Lo prestado con su icono (el de su categoría o su tipo) y su enlace; lo que pintan, leído con la fila
        (Prestamo.RELACIONADOS)."""
        cosa = record.lo_prestado()
        if cosa is None:
            return '—'
        return format_html('<span class="text-nowrap">{}<a href="{}">{}</a></span>', iconos.de(cosa, 'me-2'),
                           cosa.get_absolute_url(), cosa)

    def render_desde(self, value):
        return _fecha(value)

    def render_devolucion_prevista(self, value):
        return _fecha(value)

    def render_devuelto_el(self, value):
        return _fecha(value)


class LineaMovilTabla(TablaBase):
    numero = tables.Column(linkify=True)
    estado = ColumnaEstado()
    persona = tables.Column(linkify=True)
    dispositivo = tables.Column()
    operador = tables.Column(linkify=True)
    tarifa = tables.Column()
    # con la moneda y el separador decimal de Ajustes (TablaBase, por IMPORTES)
    coste_mensual = tables.Column()
    fin_permanencia = tables.Column()

    class Meta(TablaBase.Meta):
        model = LineaMovil
        fields = ('numero', 'estado', 'persona', 'dispositivo', 'operador', 'tarifa', 'coste_mensual',
                  'fin_permanencia')

    def render_numero(self, value, record):
        """El número y, en gris, su extensión corta (el enlace a la ficha lo pone linkify)."""
        if not record.extension:
            return value
        return format_html('{} <span class="text-secondary small">· ext. {}</span>', value, record.extension)

    def render_dispositivo(self, value):
        """El móvil o el router con el icono de su categoría y su enlace (lo que pintan, leído con la fila:
        LineaMovil.RELACIONADOS)."""
        return format_html('<span class="text-nowrap">{}<a href="{}">{}</a></span>', iconos.de(value, 'me-2'),
                           value.get_absolute_url(), value)

    def render_fin_permanencia(self, record):
        """La fecha y lo que falta («faltan 20 días»), en naranja si está por renovar."""
        return record.html_fin_permanencia()
