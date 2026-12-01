import django_tables2 as tables
from django.db.models import F
from django.db.models.functions import Coalesce
from django.utils.html import format_html

from nucleo.fabricantes import fabricante
from nucleo.ficha import mac_bonita
from nucleo.tablas import ColumnaConIcono, ColumnaEstado, ColumnaHace, ColumnaSiNo, TablaBase

from . import recursos
from .models import (MAC, SEDE_CALCULADA, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo,
                     SistemaOperativo, html_garantia)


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
    cluster = tables.Column(linkify=True)
    host = tables.Column(linkify=True)
    # la suya o, si está vacía, la de su ubicación, la de su anfitrión o la de la ubicación de su anfitrión
    # (Maquina.sede_y_origen: con RELACIONADOS, sin consultas)
    sede_calculada = tables.Column(verbose_name='Sede', empty_values=())
    ubicacion = tables.Column(linkify=True)
    modelo = tables.Column(linkify=True)
    # en GB, como en el formulario y el Excel (se guarda en MB)
    memoria_mb = tables.Column(verbose_name='Memoria')
    # con el aviso «caduca pronto» (los días de aviso de Ajustes) o «vencida»
    fin_garantia = tables.Column(verbose_name='Garantía')
    # la anotación de Maquina.objects.con_visto(): el campo o la última respuesta de sus IPs
    visto = ColumnaHace(verbose_name='Visto por última vez')

    class Meta(TablaBase.Meta):
        model = Maquina
        fields = ('nombre', 'responsable', 'departamento', 'usuario_admin', 'tipo', 'estado', 'fecha_baja', 'categoria',
                  'tipo_categoria', 'ip_principal', 'cluster', 'host', 'sede_calculada', 'ubicacion', 'modelo',
                  'sistema_operativo', 'cpu', 'memoria_mb', 'fin_garantia', 'visto')

    def order_visto(self, queryset, descendente):
        """Las vistas hace menos, primero; las que nunca se han visto, al final (y al revés, al principio)."""
        orden = F('visto').desc(nulls_last=True) if descendente else F('visto').asc(nulls_first=True)
        return queryset.order_by(orden, 'nombre'), True

    def order_sede_calculada(self, queryset, descendente):
        """Por el nombre de la sede calculada (las que no tienen ninguna, al final)."""
        nombre = Coalesce(*(f'{c}__nombre' for c in SEDE_CALCULADA))
        orden = nombre.desc(nulls_last=True) if descendente else nombre.asc(nulls_last=True)
        return queryset.order_by(orden, 'nombre'), True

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

    def render_sistema_operativo(self, record):
        return record.html_sistema_operativo()

    def render_cpu(self, value):
        from nucleo.formato import numero
        return numero(value.normalize())

    def render_memoria_mb(self, value):
        return recursos.texto_gb(value)

    def render_fin_garantia(self, value):
        return html_garantia(value)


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
