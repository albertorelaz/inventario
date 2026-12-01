import django_tables2 as tables
from django.utils import timezone
from django.utils.html import format_html

from . import iconos
from .ficha import hace, html_mac
from .formato import importe, importes


def _importe_html(value):
    """Un importe en una lista, sin partirlo entre dos líneas: «1.250,50 €»."""
    return format_html('<span class="text-nowrap">{}</span>', importe(value))


class TablaBase(tables.Table):
    MAX_POR_PAGINA = 500        # ?per_page= no puede pedir la tabla entera de golpe

    class Meta:
        # compacta: una línea por fila (inventario.css .inv-tabla-compacta)
        attrs = {'class': 'table table-sm table-vcenter card-table table-hover inv-tabla inv-tabla-compacta'}
        empty_text = 'No hay nada con estos filtros.'

    def paginate(self, *args, per_page=None, **kwargs):
        if per_page:
            per_page = max(1, min(int(per_page), self.MAX_POR_PAGINA))
        return super().paginate(*args, per_page=per_page, **kwargs)

    def __init__(self, *args, **kwargs):
        # los campos personalizados marcados «Columna en la lista»
        modelo = getattr(self._meta, 'model', None)
        if modelo is not None and hasattr(modelo, 'campos_extra'):
            from .peticion import campos_personalizados
            kwargs['extra_columns'] = [*kwargs.get('extra_columns', ()), *(
                (c.nombre_campo, ColumnaPersonalizada(c)) for c in campos_personalizados(modelo._meta.label)
                if c.en_lista)]
        super().__init__(*args, **kwargs)
        # sin VRF en Ajustes, su columna no sale
        if 'vrf' in self.base_columns:
            from .ajustes import usa_vrf
            if not usa_vrf():
                self.columns.hide('vrf')
        # los importes (IMPORTES del modelo), con la moneda y el separador de Ajustes, salvo los que la tabla
        # pinta a su manera (render_<campo>)
        for nombre in importes(modelo):
            if nombre in self.columns.names() and not hasattr(self, f'render_{nombre}'):
                self.columns[nombre].render = _importe_html

    def before_render(self, request):
        super().before_render(request)
        # las filas de la página que se ve (la consulta de la página queda hecha: pintarlas no la repite)
        self.precarga([fila.record for fila in self.paginated_rows])

    def precarga(self, registros):
        """Lo que las columnas necesitan de otras tablas para las filas que se ven, leído de una vez para todas (las
        columnas no consultan nada fila a fila: el número de consultas no crece con las filas)."""


class ColumnaEstado(tables.Column):
    """Estado con la etiqueta de su color."""
    def render(self, value, record):
        return format_html('<span class="badge bg-{}-lt">{}</span>', record.color_estado(), record.get_estado_display())


class ColumnaConIcono(tables.Column):
    """El nombre con el icono propio del objeto delante: el de su rol, su tipo o su plataforma (nucleo/iconos.py)."""
    def render(self, value, record):
        # sin partir: los nombres de máquina (PC-0001, srv-bd01) se cortaban por el guion
        return format_html('<span class="text-nowrap">{}{}</span>', iconos.de(record, 'me-2'), value)


class ColumnaHace(tables.Column):
    """Fecha como 'hace 3 min' / 'hoy 10:36', con la fecha completa al pasar el ratón."""
    def render(self, value):
        return format_html('<span title="{}">{}</span>', f'{timezone.localtime(value):%d/%m/%Y %H:%M}', hace(value))


class ColumnaMAC(tables.Column):
    """Una MAC en mayúsculas con su fabricante debajo, en gris (nucleo/fabricantes.py). Con el botón de copiar si la
    columna no es un enlace (un botón no puede ir dentro de un enlace)."""
    def render(self, value):
        return html_mac(value, copiar=self.link is None)


class ColumnaSiNo(tables.BooleanColumn):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault('yesno', ('Sí', '—'))
        super().__init__(*args, **kwargs)


class ColumnaVariasOpciones(tables.Column):
    """Un campo de varias opciones (nucleo.campos.VariasOpcionesField), con el texto de cada una. `vacio` = lo que
    sale si no tiene ninguna."""
    def __init__(self, *args, vacio='—', **kwargs):
        self.vacio = vacio
        kwargs.setdefault('empty_values', ())
        kwargs.setdefault('orderable', False)
        super().__init__(*args, **kwargs)

    def render(self, value, record, bound_column):
        return record._meta.get_field(str(bound_column.accessor)).texto(value) or self.vacio


class ColumnaPersonalizada(tables.Column):
    """Un campo personalizado como columna (su valor está en campos_extra)."""
    def __init__(self, campo, **kwargs):
        self.campo = campo
        super().__init__(accessor='campos_extra', verbose_name=campo.nombre, orderable=False, empty_values=(), **kwargs)

    def render(self, value):
        return self.campo.visible((value or {}).get(self.campo.clave)) or '—'
