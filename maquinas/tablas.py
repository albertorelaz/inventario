import django_tables2 as tables
from django.db.models import F
from django.db.models.functions import Coalesce, Collate
from django.utils.functional import cached_property
from django.utils.html import format_html

from nucleo import iconos
from nucleo.fabricantes import fabricante
from nucleo.ficha import boton_copiar, mac_bonita
from nucleo.tablas import ColumnaConIcono, ColumnaEstado, ColumnaHace, ColumnaSiNo, TablaBase

from . import recursos
from .models import (MAC, SEDE_CALCULADA, Acceso, CategoriaMaquina, Cluster, EstadoMaquina, Fabricante, Maquina,
                     Modelo, SistemaOperativo, TipoCategoria, TipoMaquina, html_garantia)


# las del grupo «Equipo» del formulario: solo de los equipos físicos (no salen en la lista de virtuales)
DE_EQUIPO_FISICO = ('modelo', 'fabricante', 'num_serie', 'num_inventario', 'imei', 'proveedor', 'fecha_compra',
                    'fin_garantia')
# en todas las listas de máquinas, delante: el nombre, su IP y su MAC (en la pantalla de un portátil, sin desplazar la
# tabla de lado); detrás, las demás en el orden de la tabla (Meta.fields)
PRIMERAS = ('nombre', 'ip_principal', 'macs')
# en las listas de «Comunicaciones y seguridad» (un switch, un firewall...), por defecto, el inventario de firmware:
# su fabricante, su modelo, su nº de serie y su firmware a la vista, justo detrás de su IP y su MAC, y detrás su
# ubicación y cuándo se vio (con «Exportar → Lo que ves», esas columnas y nada más). Sin lo que no suele tener un
# equipo de red (responsable, clúster, anfitrión, CPU, memoria), la sede (va delante de su ubicación), el estado (sin
# filtros, salen los que no están retirados) ni la garantía: se marcan en «Columnas»
EN_LAS_DE_RED = ('fabricante', 'modelo', 'num_serie', 'sistema_operativo')
NO_EN_LAS_DE_RED = ('responsable', 'departamento', 'tipo', 'tipo_categoria', 'cluster', 'host', 'sede_calculada', 'cpu',
                    'memoria_mb', 'estado', 'fin_garantia')


class ColumnaMACs(tables.Column):
    """Las MACs de la máquina (leídas de una vez para toda la página: MaquinaTabla.PREFETCH_DE), como en su ficha: la
    primera en mayúsculas, con su botón de copiar, y «+N» si tiene más (todas al pasar por encima). Al exportar,
    todas."""
    def __init__(self, **kwargs):
        super().__init__(accessor='pk', empty_values=(), orderable=False, verbose_name='MAC', **kwargs)

    def render(self, record):
        macs = [mac_bonita(m.direccion) for m in record.macs.all()]
        if not macs:
            return '—'
        mas = (format_html(' <span class="badge bg-secondary-lt" title="{}">+{}</span>', ', '.join(macs), len(macs) - 1)
               if len(macs) > 1 else '')
        return format_html('<span class="inv-copiable"><span class="font-monospace">{}</span>{}{}</span>', macs[0], mas,
                           boton_copiar(macs[0]))

    def value(self, record):
        return ', '.join(mac_bonita(m.direccion) for m in record.macs.all())


class MaquinaTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    # el login (sin login, el nombre), con el nombre al pasar por encima
    responsable = tables.Column(linkify=True, order_by=('responsable__login', 'responsable__nombre'))
    departamento = tables.Column(linkify=True, order_by=('departamento__ruta',))
    estado = ColumnaEstado()
    categoria = tables.Column(linkify=True)
    # el de su categoría (se calcula; tables2 enseña el texto de la opción: «De usuario»)
    tipo_categoria = tables.Column(verbose_name='Tipo', accessor='categoria__tipo', order_by=('categoria__tipo',))
    ip_principal = tables.Column(linkify=True, verbose_name='IP principal', order_by=('ip_principal__direccion',))
    macs = ColumnaMACs()
    cluster = tables.Column(linkify=True)
    host = tables.Column(linkify=True)
    # la suya o, si está vacía, la de su ubicación, la de su anfitrión o la de la ubicación de su anfitrión
    # (Maquina.sede_y_origen: con RELACIONADOS, sin consultas)
    sede_calculada = tables.Column(verbose_name='Sede', empty_values=())
    ubicacion = tables.Column(linkify=True)
    # el de su modelo
    fabricante = tables.Column(accessor='modelo__fabricante', linkify=True, verbose_name='Fabricante',
                               order_by=('modelo__fabricante__nombre',))
    modelo = tables.Column(linkify=True, order_by=('modelo__fabricante__nombre', 'modelo__nombre'))
    num_serie = tables.Column(verbose_name='Nº de serie')
    num_inventario = tables.Column(verbose_name='Nº de inventario')
    # el del catálogo con su versión: «FortiOS 7.4.11» (en orden por ella: order_sistema_operativo)
    sistema_operativo = tables.Column(verbose_name='Sistema operativo / firmware',
                                      order_by=('sistema_operativo__nombre',))
    # en GB, como en el formulario y el Excel (se guarda en MB)
    memoria_mb = tables.Column(verbose_name='Memoria')
    disco_mb = tables.Column(verbose_name='Disco')
    # con el aviso «caduca pronto» (los días de aviso de Ajustes) o «vencida»
    fin_garantia = tables.Column(verbose_name='Garantía')
    # la anotación de Maquina.objects.con_visto(): el campo o la última respuesta de sus IPs
    visto = ColumnaHace(verbose_name='Visto por última vez')
    proveedor = tables.Column(linkify=True)
    fecha_compra = tables.Column(verbose_name='Fecha de compra')
    # solo su nombre (sus claves no salen de su ficha)
    perfil_de_acceso = tables.Column(linkify=True)

    # «Columnas» (nucleo/columnas.py): las que no salen si no se marcan (en las listas de físicas y de virtuales, y en
    # las de red, salen algunas más: columnas_por_defecto)
    OPCIONALES = ('usuario_admin', 'fabricante', 'modelo', 'num_serie', 'num_inventario', 'sistema_operativo',
                  'disco_mb', 'descripcion', 'criticidad', 'proveedor', 'fecha_compra', 'imei', 'perfil_de_acceso',
                  'origen_alta')
    # lo que lee cada columna de otras tablas (el nombre, con el icono de su categoría o de la plataforma de su clúster)
    RELACIONADOS_SIEMPRE = ('categoria', 'cluster')
    RELACIONADOS_DE = {'responsable': ('responsable',), 'departamento': ('departamento',),
                       'ip_principal': ('ip_principal',), 'host': ('host',),
                       'sede_calculada': ('sede', 'ubicacion__sede', 'host__sede', 'host__ubicacion__sede'),
                       'ubicacion': ('ubicacion__sede',), 'fabricante': ('modelo__fabricante',),
                       'modelo': ('modelo__fabricante',), 'sistema_operativo': ('sistema_operativo',),
                       'proveedor': ('proveedor',), 'perfil_de_acceso': ('perfil_de_acceso',)}
    PREFETCH_DE = {'macs': ('macs',)}

    class Meta(TablaBase.Meta):
        model = Maquina
        # el nombre, su IP y su MAC delante (PRIMERAS); lo que identifica el equipo (modelo, nº de serie, sistema),
        # junto
        fields = (*PRIMERAS, 'responsable', 'departamento', 'usuario_admin', 'tipo', 'estado', 'fecha_baja',
                  'categoria', 'tipo_categoria', 'cluster', 'host', 'fabricante', 'modelo', 'num_serie',
                  'num_inventario', 'imei', 'sistema_operativo', 'sede_calculada', 'ubicacion', 'cpu', 'memoria_mb',
                  'disco_mb', 'fin_garantia', 'visto', 'descripcion', 'criticidad', 'proveedor', 'fecha_compra',
                  'perfil_de_acceso', 'origen_alta')

    @classmethod
    def lista(cls, datos):
        """Cada opción del menú, su lista: la de una categoría (por su nombre, como el menú; solo una que existe), la de
        los equipos físicos, la de las virtuales o la de todas (de_la_lista)."""
        categoria, tipo = de_la_lista(datos)
        if categoria is not None:
            return f'maquinas.maquina:categoria:{categoria.nombre.lower()[:150]}'
        if tipo:
            return f'maquinas.maquina:{tipo}'
        return 'maquinas.maquina'

    @classmethod
    def primeras(cls, datos):
        """En la lista de una categoría de «Comunicaciones y seguridad», detrás del nombre, su IP y su MAC, lo que
        identifica el equipo (EN_LAS_DE_RED: el fabricante, el modelo, el nº de serie y el firmware); en las demás, el
        orden de la tabla (ya con PRIMERAS delante)."""
        categoria, _ = de_la_lista(datos)
        if categoria is not None and categoria.tipo == TipoCategoria.RED:
            return (*PRIMERAS, *EN_LAS_DE_RED)
        return ()

    @classmethod
    def no_aplican(cls, datos):
        """Las columnas que tienen sentido para físicas o virtuales; la fecha de baja, solo cuando salen las retiradas
        (el filtro Estado en Retirada o en Todas). En la lista de una categoría (la del menú), las de los campos
        personalizados de las demás categorías (las máquinas de la lista no los llevan, como los de los demás tipos en
        la de un tipo de periférico): los generales y los suyos, sí."""
        from nucleo.peticion import campos_personalizados
        tipo, fuera = datos.get('tipo'), []
        if tipo in TipoMaquina.values:
            fuera.append('tipo')
        if tipo == TipoMaquina.FISICA:
            fuera.append('host')
        elif tipo == TipoMaquina.VIRTUAL:
            fuera += ['ubicacion', *DE_EQUIPO_FISICO]
        if datos.get('estado') not in (EstadoMaquina.RETIRADA, 'todas'):
            fuera.append('fecha_baja')
        categoria = categoria_de_la_lista(datos)
        if categoria is not None:
            fuera += [c.nombre_campo for c in campos_personalizados(Maquina._meta.label)
                      if c.en_lista and c.categoria_id and c.categoria_id != categoria.pk]
        return fuera

    def columnas_por_defecto(self, datos, disponibles):
        """Las de siempre; en la de físicas, también su modelo y su sistema operativo; en la de virtuales, su usuario
        admin y su sistema operativo; en la de una categoría de «Comunicaciones y seguridad», el inventario de
        firmware (EN_LAS_DE_RED, la ubicación y cuándo se vio; sin NO_EN_LAS_DE_RED ni la categoría). Solo según la
        lista (de_la_lista), no según los demás filtros: lo que se guarda al marcar una casilla (todas las que se ven)
        es de esa lista y vale igual sin filtros."""
        salen = set(super().columnas_por_defecto(datos, disponibles))
        categoria, tipo = de_la_lista(datos)
        if tipo == TipoMaquina.FISICA:
            salen |= {'modelo', 'sistema_operativo'}
        elif tipo == TipoMaquina.VIRTUAL:
            salen |= {'usuario_admin', 'sistema_operativo'}
        if categoria is not None and categoria.tipo == TipoCategoria.RED:
            salen = (salen | set(EN_LAS_DE_RED)) - set(NO_EN_LAS_DE_RED) - {'categoria'}
        return [c for c in disponibles if c in salen]

    def order_visto(self, queryset, descendente):
        """Las vistas hace menos, primero; las que nunca se han visto, al final (y al revés, al principio)."""
        orden = F('visto').desc(nulls_last=True) if descendente else F('visto').asc(nulls_first=True)
        return queryset.order_by(orden, 'nombre'), True

    def order_sede_calculada(self, queryset, descendente):
        """Por el nombre de la sede calculada (las que no tienen ninguna, al final)."""
        nombre = Coalesce(*(f'{c}__nombre' for c in SEDE_CALCULADA))
        orden = nombre.desc(nulls_last=True) if descendente else nombre.asc(nulls_last=True)
        return queryset.order_by(orden, 'nombre'), True

    def order_sistema_operativo(self, queryset, descendente):
        """Por el nombre del sistema y su versión, con los números por su valor (FortiOS 7.4.8 antes que 7.4.11:
        ORDEN_NATURAL, como su desplegable de los filtros); las que no tienen ninguno, al final."""
        from conexiones.models import ORDEN_NATURAL
        claves = (Collate(f'sistema_operativo__{c}', ORDEN_NATURAL) for c in ('nombre', 'version'))
        orden = [c.desc(nulls_last=True) if descendente else c.asc(nulls_last=True) for c in claves]
        return queryset.order_by(*orden, 'nombre'), True

    def render_sede_calculada(self, record):
        sede, origen = record.sede_y_origen()
        if sede is None:
            return '—'
        if origen:          # no tiene sede propia: al pasar por encima, de dónde sale
            return format_html('<span title="No tiene sede propia: es {}">{}</span>', origen, sede)
        return str(sede)

    def render_responsable(self, value):
        return format_html('<span class="font-monospace" title="{}">{}</span>', value.nombre, value.login or value.nombre)

    def render_ubicacion(self, value):
        """Con su sede delante («Sede central · Edificio B / Planta 1»): la lista no tiene columna Sede."""
        return value.texto_completo()

    def render_ip_principal(self, value):
        return str(value.direccion.ip)

    @cached_property
    def _con_fabricante(self):
        return 'fabricante' in self.columns.names()

    def render_modelo(self, value):
        """El modelo con su fabricante delante («Fortinet FortiGate 60F») o, si la columna Fabricante se ve, sin
        repetirlo («FortiGate 60F»). Igual al exportar lo que se ve."""
        return value.nombre if self._con_fabricante else str(value)

    def render_sistema_operativo(self, value):
        """Con el logo de su marca y su versión detrás, si su nombre no la lleva ya («FortiOS 7.4.11»)."""
        return format_html('{}{}', iconos.html(*value.icono(), clase='me-1'), texto_sistema(value))

    def value_sistema_operativo(self, value):
        return texto_sistema(value)

    def render_cpu(self, value):
        from nucleo.formato import numero
        return numero(value.normalize())

    def value_cpu(self, value):
        """Al exportar lo que se ve, el número, sin decimales de más: 4, 2,5 (la memoria y el disco, con su unidad:
        «8 GB»)."""
        from decimal import Decimal
        return value.quantize(Decimal(1)) if value == value.to_integral_value() else value.normalize()

    def render_memoria_mb(self, value):
        return recursos.texto_gb(value)

    def render_disco_mb(self, value):
        return recursos.texto_gb(value)

    def render_fin_garantia(self, value):
        return html_garantia(value)

    def value_fin_garantia(self, value):
        """Al exportar lo que se ve, la fecha (sin «caduca pronto»)."""
        return value

    def render_fecha_compra(self, value):
        return f'{value:%d/%m/%Y}'

    def value_fecha_compra(self, value):
        return value


def texto_sistema(so):
    """El sistema operativo (o el firmware) con su versión, si su nombre no la lleva ya: «FortiOS» y 7.4.11 →
    «FortiOS 7.4.11»; «Debian 13» y 13 → «Debian 13»."""
    version = (so.version or '').strip()
    return f'{so.nombre} {version}' if version and version.lower() not in so.nombre.lower() else so.nombre


def categoria_de_la_lista(datos):
    """La categoría de la lista (la del menú, ?categoria_nombre=, sin mirar mayúsculas), o None: de la lista de
    categorías de la petición, sin consultas."""
    from nucleo.peticion import categorias
    nombre = (datos.get('categoria_nombre') or '').strip().lower()
    return next((c for c in categorias() if c.nombre.lower() == nombre), None) if nombre else None


def de_la_lista(datos):
    """(categoría, tipo) de la lista que se ve, lo único que la distingue de otra (MaquinaTabla.lista) y de lo que
    dependen sus columnas por defecto: la categoría del menú (una que existe; con ella, tipo '') o, si no es la de
    una categoría, la de físicas o la de virtuales (el filtro Física o virtual; '' si no es ninguna). Los demás
    filtros (el Tipo de la categoría, entre ellos) no cambian de lista."""
    categoria = categoria_de_la_lista(datos)
    if categoria is not None:
        return categoria, ''
    tipo = datos.get('tipo')
    return None, tipo if tipo in TipoMaquina.values else ''


class MACTabla(TablaBase):
    direccion = tables.Column(linkify=True)
    # por los primeros dígitos de la MAC (nucleo/fabricantes.py): se calcula, no se ordena
    fabricante = tables.Column(accessor='direccion', empty_values=(), orderable=False, verbose_name='Fabricante')
    maquina = tables.Column(linkify=True)
    # el del catálogo que casa con él (el catálogo de fabricantes y la lista de arp-scan se leen una vez)
    tarjeta = tables.Column(verbose_name='Fabricante de la tarjeta', empty_values=(), orderable=False)

    class Meta(TablaBase.Meta):
        model = MAC
        fields = ('direccion', 'fabricante', 'maquina', 'tarjeta', 'descripcion')

    def render_direccion(self, value):
        return format_html('<span class="font-monospace">{}</span>', mac_bonita(value))

    def render_fabricante(self, value):
        return fabricante(value) or '—'

    def render_tarjeta(self, record):
        fabricante = record.fabricante_de_la_tarjeta()
        if not fabricante:
            return '—'
        if hasattr(fabricante, 'get_absolute_url'):
            return format_html('<a href="{}">{}</a>', fabricante.get_absolute_url(), fabricante)
        return fabricante


class ClusterTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    estado = ColumnaEstado()
    sede = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Cluster
        fields = ('nombre', 'plataforma', 'estado', 'sede')


class CategoriaMaquinaTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    se_presta = ColumnaSiNo()
    maquinas = tables.Column(empty_values=(), orderable=False, verbose_name='Máquinas')

    class Meta(TablaBase.Meta):
        model = CategoriaMaquina
        fields = ('nombre', 'tipo', 'se_presta', 'descripcion', 'maquinas')

    def precarga(self, registros):
        from django.db.models import Count
        self.n_maquinas = dict(Maquina.objects.filter(categoria__in=registros).order_by().values('categoria')
                               .annotate(n=Count('pk')).values_list('categoria', 'n'))

    def render_maquinas(self, record):
        return self.n_maquinas.get(record.pk, 0)


def _enlace_web(value):
    """Una web, como enlace solo si es http o https (nucleo.ficha.es_web)."""
    from nucleo.ficha import es_web
    if es_web(value):
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', value, value)
    return value


class FabricanteTabla(TablaBase):
    nombre = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Fabricante
        fields = ('nombre', 'textos', 'web_soporte')

    def render_web_soporte(self, value):
        return _enlace_web(value)


class SistemaOperativoTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    fabricante = tables.Column(linkify=True)
    maquinas = tables.Column(empty_values=(), orderable=False, verbose_name='Máquinas')

    class Meta(TablaBase.Meta):
        model = SistemaOperativo
        fields = ('nombre', 'familia', 'fabricante', 'version', 'fin_soporte', 'textos', 'maquinas')

    def precarga(self, registros):
        """Cuántas máquinas lo tienen, todas las de la página en una consulta (también las retiradas, como su
        «Relacionado»)."""
        from django.db.models import Count
        self.n_maquinas = dict(Maquina.objects.filter(sistema_operativo__in=registros).order_by()
                               .values('sistema_operativo').annotate(n=Count('pk'))
                               .values_list('sistema_operativo', 'n'))

    def render_maquinas(self, record):
        return self.n_maquinas.get(record.pk, 0)

    def render_fin_soporte(self, value, record):
        """En rojo, si ya no tiene soporte."""
        if not value:
            return '—'
        fecha = f'{value:%d/%m/%Y}'
        if record.sin_soporte:
            return format_html('<span class="text-danger" title="Sin soporte del fabricante">{}</span>', fecha)
        return fecha


class ModeloTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    fabricante = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Modelo
        fields = ('fabricante', 'nombre', 'part_number')




class AccesoTabla(TablaBase):
    direccion = tables.Column(linkify=True)
    maquina = ColumnaConIcono(linkify=True, accessor='maquina')
    ip = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Acceso
        fields = ('direccion', 'tipo', 'maquina', 'ip', 'descripcion')
