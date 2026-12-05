from datetime import timedelta

import django_tables2 as tables
from django.utils import timezone
from django.utils.html import format_html

from nucleo import iconos
from nucleo.tablas import ColumnaConIcono, ColumnaEstado, ColumnaSiNo, ModeloSinRepetirFabricante, TablaBase

from .models import Periferico, TipoPeriferico


class TipoPerifericoTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    nombre_plural = tables.Column(empty_values=(), verbose_name='En plural')
    en_menu = ColumnaSiNo()
    se_presta = ColumnaSiNo()

    class Meta(TablaBase.Meta):
        model = TipoPeriferico
        fields = ('nombre', 'nombre_plural', 'orden', 'en_menu', 'se_presta')

    def render_nombre_plural(self, record):
        """El suyo o, si va vacío, el nombre (en gris: es el que sale en el menú)."""
        if record.nombre_plural:
            return record.nombre_plural
        return format_html('<span class="text-secondary">{}</span>', record.plural())


class PerifericoTabla(ModeloSinRepetirFabricante, TablaBase):
    periferico = tables.Column(accessor='pk', linkify=True, verbose_name='Periférico',
                               order_by=('tipo__orden', 'tipo__nombre', 'modelo__nombre', 'num_inventario'))
    estado = ColumnaEstado()
    responsable = tables.Column(linkify=True)
    departamento = tables.Column(linkify=True)
    conectado_a = tables.Column(linkify=True)
    ubicacion = tables.Column(linkify=True)
    ultima_verificacion = tables.Column(verbose_name='Última verificación', empty_values=())
    fin_garantia = tables.Column(verbose_name='Garantía')
    # el modelo y su fabricante, del catálogo (los lee RELACIONADOS); el modelo, sin repetir el fabricante si se ve
    modelo = tables.Column(linkify=True, order_by=('modelo__fabricante__nombre', 'modelo__nombre'))
    fabricante = tables.Column(accessor='modelo__fabricante', linkify=True, verbose_name='Fabricante',
                               order_by=('modelo__fabricante__nombre',))
    proveedor = tables.Column(linkify=True)
    fecha_compra = tables.Column(verbose_name='Fecha de compra')

    # «Columnas» (nucleo/columnas.py): las que no salen si no se marcan
    OPCIONALES = ('modelo', 'fabricante', 'num_inventario', 'proveedor', 'fecha_compra')

    class Meta(TablaBase.Meta):
        model = Periferico
        fields = ('periferico', 'estado', 'responsable', 'departamento', 'conectado_a', 'fabricante', 'modelo',
                  'num_serie', 'num_inventario', 'ubicacion', 'ultima_verificacion', 'proveedor', 'fecha_compra',
                  'fin_garantia')

    @classmethod
    def lista(cls, datos):
        """Cada tipo, su lista (la de su opción del menú, ?tipo=N; solo un tipo que existe: no se guardan listas
        inventadas), y la de todos los periféricos (sin tipo, o uno que no existe)."""
        tipo = tipo_de_la_lista(datos)
        return f'perifericos.periferico:tipo:{tipo.pk}' if tipo is not None else 'perifericos.periferico'

    @classmethod
    def no_aplican(cls, datos):
        """Con un tipo elegido, las columnas de los campos personalizados de los demás tipos."""
        from nucleo.filtros import un_id
        from nucleo.peticion import campos_personalizados
        tipo = un_id(datos.get('tipo'))
        if tipo is None:
            return ()
        return [c.nombre_campo for c in campos_personalizados(Periferico._meta.label)
                if c.en_lista and c.tipo_periferico_id and c.tipo_periferico_id != tipo]

    def render_periferico(self, record):
        return format_html('{}{}', iconos.de(record, 'me-2'), record)

    def render_ubicacion(self, value):
        """Con su sede delante («Sede central · Edificio B / Planta 1»): la lista no tiene columna Sede."""
        return value.texto_completo()

    def render_ultima_verificacion(self, value):
        """Marcada si no se ha verificado nunca o hace más de un año («Sin verificar en más de 1 año»)."""
        from .filtros import DIAS_SIN_VERIFICAR
        if value is None:
            return format_html('<span class="text-warning" title="{}">{}</span>', 'Sin verificar nunca', 'Nunca')
        if value < timezone.localdate() - timedelta(days=DIAS_SIN_VERIFICAR):
            return format_html('<span class="text-warning" title="{}">{} · hace más de 1 año</span>',
                               'Sin verificar en más de 1 año', f'{value:%d/%m/%Y}')
        return f'{value:%d/%m/%Y}'

    def value_ultima_verificacion(self, value):
        """Al exportar lo que se ve, la fecha (sin «hace más de 1 año»), o «Nunca»."""
        return value if value is not None else 'Nunca'

    def render_fecha_compra(self, value):
        return f'{value:%d/%m/%Y}'

    def value_fecha_compra(self, value):
        return value

    def render_fin_garantia(self, value):
        if value < timezone.localdate():
            return format_html('<span class="text-secondary" title="Fuera de garantía">{} · vencida</span>', f'{value:%d/%m/%Y}')
        return f'{value:%d/%m/%Y}'

    def value_fin_garantia(self, value):
        """Al exportar lo que se ve, la fecha (sin «vencida»)."""
        return value


def tipo_de_la_lista(datos):
    """El tipo de la lista (?tipo=, el pk de uno del catálogo: el de la opción del menú o el del filtro Tipo), o None:
    de los tipos de la petición, sin consultas."""
    from nucleo.filtros import un_id
    from nucleo.peticion import tipos_de_periferico
    pk = un_id(str((datos or {}).get('tipo') or '').strip())
    return next((t for t in tipos_de_periferico() if t.pk == pk), None) if pk is not None else None
