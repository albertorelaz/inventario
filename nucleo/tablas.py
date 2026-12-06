import types
import weakref

import django_tables2 as tables
from django.core.exceptions import FieldDoesNotExist
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.html import format_html
from django_tables2 import utils as utils_tablas

from . import iconos
from .ficha import hace, html_mac, mac_bonita
from .formato import importe, importes


def _firma_una_vez(original):
    """django-tables2 mira en cada celda qué argumentos pide la función que la pinta o da su valor
    (utils.signature, con inspect.signature): con miles de filas («Exportar» → «Lo que ves»: nucleo/columnas.py
    exporta), casi la mitad del tiempo. La firma de una función no cambia: se mira una vez por función (la de un
    método, por la función de su clase y sin el self, la misma para todos sus objetos); lo demás (un objeto con
    __call__, un partial), cada vez, como siempre."""
    funciones, metodos = weakref.WeakKeyDictionary(), weakref.WeakKeyDictionary()

    def signature(fn):
        if isinstance(fn, types.MethodType) and isinstance(fn.__func__, types.FunctionType):
            vistas, clave = metodos, fn.__func__
        elif isinstance(fn, types.FunctionType):
            vistas, clave = funciones, fn
        else:
            return original(fn)
        firma = vistas.get(clave)
        if firma is None:
            vistas[clave] = firma = original(fn)
        return firma
    signature.original = original
    return signature


if not hasattr(utils_tablas.signature, 'original'):
    utils_tablas.signature = _firma_una_vez(utils_tablas.signature)


def _importe_html(value):
    """Un importe en una lista, sin partirlo entre dos líneas: «1.250,50 €»."""
    return format_html('<span class="text-nowrap">{}</span>', importe(value))


class TablaBase(tables.Table):
    """
    La tabla de una lista. Con sus columnas, elegibles en «Columnas» (nucleo/columnas.py): las que no aplican a la lista
    que se ve (no_aplican) no se ofrecen; de las demás salen por defecto todas menos OPCIONALES (o lo que diga
    columnas_por_defecto) y, si la cuenta ha elegido, lo suyo, siempre en el orden de la lista (Meta.fields, con las
    que diga primeras delante). La que lleva a la ficha (el nombre) sale siempre. Lo
    que no se ve no se pinta (exclude) ni se lee: la consulta lleva el prefetch (PREFETCH_DE) y, si la tabla lo dice
    (RELACIONADOS_DE), el select_related solo de las columnas que se ven.
    """
    MAX_POR_PAGINA = 500        # ?per_page= no puede pedir la tabla entera de golpe
    # las que se ofrecen en «Columnas» pero no salen si no se marcan
    OPCIONALES = ()
    # la que sale siempre (la que lleva a la ficha); sin decirla, _la_de_la_ficha()
    SIEMPRE = None
    # lo que lee cada columna de otras tablas: {columna: (camino de select_related, ...)}. Con él, la consulta lleva
    # solo RELACIONADOS_SIEMPRE y lo de las columnas que se ven (sin él, el RELACIONADOS del modelo, como siempre)
    RELACIONADOS_DE = None
    RELACIONADOS_SIEMPRE = ()
    # {columna: (prefetch, ...)}: lo que lee de una tabla de la que cuelgan varias filas, solo si se ve
    PREFETCH_DE = {}

    class Meta:
        # compacta: una línea por fila (inventario.css .inv-tabla-compacta)
        attrs = {'class': 'table table-sm table-vcenter card-table table-hover inv-tabla inv-tabla-compacta'}
        empty_text = 'No hay nada con estos filtros.'

    def paginate(self, *args, per_page=None, **kwargs):
        if per_page:
            per_page = max(1, min(int(per_page), self.MAX_POR_PAGINA))
        return super().paginate(*args, per_page=per_page, **kwargs)

    def __init__(self, *args, columnas=None, datos=None, **kwargs):
        """`columnas`: lo elegido en «Columnas» ({columna: se ve}; None, lo de su lista). `datos`: los filtros de la
        lista (los de la petición), con los que sabe qué columnas no aplican y cuáles salen por defecto."""
        from django.http import QueryDict
        datos = QueryDict() if datos is None else datos
        columnas = columnas if isinstance(columnas, dict) else None
        # los campos personalizados marcados «Columna en la lista»
        modelo = getattr(self._meta, 'model', None)
        if modelo is not None and hasattr(modelo, 'campos_extra'):
            from .peticion import campos_personalizados
            kwargs['extra_columns'] = [*kwargs.get('extra_columns', ()), *(
                (c.nombre_campo, ColumnaPersonalizada(c)) for c in campos_personalizados(modelo._meta.label)
                if c.en_lista)]
        fuera = {*(kwargs.pop('exclude', None) or self._meta.exclude or ()), *self.no_aplican(datos)}
        # el orden: las que la lista pone primero (primeras) y detrás las demás, en el de la tabla (Meta.fields). Lo
        # elegido en «Columnas» no lo cambia (solo dice si se ve cada una): es el mismo para todas las cuentas
        primeras = self.primeras(datos)
        if primeras and kwargs.get('sequence') is None:
            kwargs['sequence'] = (*primeras, '...')
        # sin VRF en Ajustes, su columna no sale (ni se ofrece)
        if 'vrf' in type(self).base_columns:
            from .ajustes import usa_vrf
            if not usa_vrf():
                fuera.add('vrf')
        # con la petición, se ordena y pagina al final (con la consulta ya como queda: _lee_solo_lo_que_se_ve)
        request = kwargs.pop('request', None)
        super().__init__(*args, exclude=tuple(fuera), **kwargs)
        # las que se pueden ver, en su orden; la que lleva a la ficha, siempre
        self.disponibles = [c.name for c in self.columns.iterall()]
        self.obligatoria = self._la_de_la_ficha()
        self.por_defecto = [c for c in self.columnas_por_defecto(datos, self.disponibles) if c in self.disponibles]
        self.elegidas = columnas
        visibles = [c for c in self.disponibles if c == self.obligatoria or (
            columnas.get(c, c in self.por_defecto) if columnas is not None else c in self.por_defecto)]
        self.exclude = (*fuera, *(c for c in self.disponibles if c not in visibles))
        self._lee_solo_lo_que_se_ve(visibles)
        if request is not None:
            tables.RequestConfig(request).configure(self)
        # los importes (IMPORTES del modelo), con la moneda y el separador de Ajustes, salvo los que la tabla
        # pinta a su manera (render_<campo>)
        for nombre in importes(modelo):
            if nombre in self.columns.names() and not hasattr(self, f'render_{nombre}'):
                self.columns[nombre].render = _importe_html

    def _la_de_la_ficha(self):
        """La columna que sale siempre: la que lleva a la ficha de la fila (SIEMPRE, si la tabla la dice): la primera
        con enlace que no es otra tabla (el nombre, la MAC de una MAC vista, el puerto de un puerto abierto) o, si
        no hay, «ver» (el enlace de las que no tienen nombre: un despliegue, un préstamo...) o la primera."""
        if self.SIEMPRE in self.disponibles:
            return self.SIEMPRE
        modelo = self._meta.model
        for nombre in self.disponibles:
            columna = self.columns.columns[nombre].column
            campo = str(columna.accessor or nombre).split('__')[0]
            try:       # (una tabla sin modelo: ninguna es de otra tabla)
                de_otra = modelo is not None and campo != 'pk' and modelo._meta.get_field(campo).is_relation
            except FieldDoesNotExist:
                de_otra = False
            if columna.link and not de_otra:
                return nombre
        return 'ver' if 'ver' in self.disponibles else next(iter(self.disponibles), None)

    @classmethod
    def lista(cls, datos):
        """La lista cuyas columnas se guardan juntas (PreferenciaLista.lista): la de su tabla (maquinas.maquina). Una
        tabla cuya lista cambia con la opción del menú (las categorías de máquina, los tipos de periférico) dice
        cuál."""
        return cls._meta.model._meta.label_lower

    @classmethod
    def no_aplican(cls, datos):
        """Las columnas que no tienen sentido en la lista que se ve (no se pintan ni se ofrecen)."""
        return ()

    @classmethod
    def primeras(cls, datos):
        """Las columnas que van delante en la lista que se ve, en su orden (las demás, detrás, en el de la tabla); ()
        si va todo en el de la tabla."""
        return ()

    def columnas_por_defecto(self, datos, disponibles):
        """Las que salen si la cuenta no ha elegido: todas menos OPCIONALES."""
        return [c for c in disponibles if c not in self.OPCIONALES]

    def _lee_solo_lo_que_se_ve(self, visibles):
        """La consulta, con el prefetch de las columnas que se ven y, si la tabla dice lo que lee cada una
        (RELACIONADOS_DE), con el select_related solo de esas (las demás no se leen)."""
        from django.db.models import QuerySet
        consulta = getattr(self.data, 'data', None)
        if not isinstance(consulta, QuerySet):
            return
        if self.RELACIONADOS_DE is not None:
            caminos = dict.fromkeys([*self.RELACIONADOS_SIEMPRE,
                                     *(r for c in visibles for r in self.RELACIONADOS_DE.get(c, ()))])
            consulta = consulta.select_related(None)
            if caminos:             # sin caminos, select_related() las seguiría todas
                consulta = consulta.select_related(*caminos)
        precargas = [p for c in visibles for p in self.PREFETCH_DE.get(c, ())]
        if precargas:
            consulta = consulta.prefetch_related(*precargas)
        self.data.data = consulta

    def before_render(self, request):
        super().before_render(request)
        # las filas de la página que se ve (la consulta de la página queda hecha: pintarlas no la repite)
        self.precarga([fila.record for fila in self.paginated_rows])

    def precarga(self, registros):
        """Lo que las columnas necesitan de otras tablas para las filas que se ven, leído de una vez para todas (las
        columnas no consultan nada fila a fila: el número de consultas no crece con las filas)."""


class ModeloSinRepetirFabricante:
    """En una tabla con las columnas Modelo y Fabricante (el de su modelo, del catálogo), delante de TablaBase: el
    modelo con su fabricante delante («Fortinet FortiGate 60F») o, si la columna Fabricante se ve, sin repetirlo
    («FortiGate 60F»). Igual al exportar lo que se ve."""

    @cached_property
    def _con_fabricante(self):
        return 'fabricante' in self.columns.names()

    def render_modelo(self, value):
        return value.nombre if self._con_fabricante else str(value)


class ColumnaEstado(tables.Column):
    """Estado con la etiqueta de su color."""
    def render(self, value, record):
        return format_html('<span class="badge bg-{}-lt">{}</span>', record.color_estado(), record.get_estado_display())

    def value(self, record):
        return record.get_estado_display()


class ColumnaConIcono(tables.Column):
    """El nombre con el icono propio del objeto delante: el de su rol, su tipo o su plataforma (nucleo/iconos.py)."""
    def render(self, value, record):
        # sin partir: los nombres de máquina (PC-0001, srv-bd01) se cortaban por el guion
        return format_html('<span class="text-nowrap">{}{}</span>', iconos.de(record, 'me-2'), value)

    def value(self, value):
        return str(value)


class ColumnaHace(tables.Column):
    """Fecha como 'hace 3 min' / 'hoy 10:36', con la fecha completa al pasar el ratón."""
    def render(self, value):
        return format_html('<span title="{}">{}</span>', f'{timezone.localtime(value):%d/%m/%Y %H:%M}', hace(value))

    def value(self, value):
        """Al exportar lo que se ve, la fecha con su hora (no «hace 3 min»)."""
        return value


class ColumnaMAC(tables.Column):
    """Una MAC en mayúsculas con su fabricante debajo, en gris (nucleo/fabricantes.py). Con el botón de copiar si la
    columna no es un enlace (un botón no puede ir dentro de un enlace)."""
    def render(self, value):
        return html_mac(value, copiar=self.link is None)

    def value(self, value):
        return mac_bonita(value)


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
