import django_tables2 as tables
from django.utils.html import format_html, format_html_join

from nucleo.tablas import ColumnaEstado, ColumnaHace, ColumnaMAC, ColumnaSiNo, TablaBase

from . import ocupacion
from .models import VRF, DireccionIP, PuertoAbierto, Rango, Segmento, actividades


class SegmentoTabla(TablaBase):
    red = tables.Column(linkify=True)
    vrf = tables.Column(linkify=True)
    estado = ColumnaEstado()
    sede = tables.Column(linkify=True)
    ocupacion = tables.Column(empty_values=(), orderable=False, verbose_name='Ocupación')

    class Meta(TablaBase.Meta):
        model = Segmento
        fields = ('red', 'vrf', 'estado', 'descripcion', 'vlan', 'escanear', 'sede', 'ocupacion')

    escanear = ColumnaSiNo()

    def precarga(self, registros):
        ocupacion.marca_contenedores(registros)
        self.resumenes = ocupacion.resumenes([s for s in registros if not s.es_contenedor])

    def render_ocupacion(self, record):
        if record.es_contenedor:
            return format_html('<span class="text-secondary small">{}</span>', 'Contenedor')
        r = self.resumenes[record.pk]
        barras = format_html_join(
            '', '<div class="progress-bar" style="width:{}%;background:{}" title="{}: {}"></div>',
            ((b['pct_css'], b['color'], b['texto'], b['n']) for b in r['barra']))
        return format_html('<div class="inv-mini"><div class="progress progress-separated progress-sm">{}</div>'
                           '<span class="text-secondary small">{} % ocupado · {} libres</span></div>',
                           barras, r['pct_ocupado'], r['n_libres'])


class DireccionIPTabla(TablaBase):
    direccion = tables.Column(linkify=True, verbose_name='Dirección')
    estado = ColumnaEstado()
    actividad = tables.Column(empty_values=(), orderable=False, verbose_name='Act.')
    maquina = tables.Column(linkify=True)
    # la que respondió la última vez, con su fabricante debajo
    mac_vista = ColumnaMAC(verbose_name='MAC vista')
    ultima_respuesta = ColumnaHace(verbose_name='Última respuesta')
    vrf = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = DireccionIP
        fields = ('direccion', 'estado', 'actividad', 'maquina', 'nombre_dns', 'mac_vista', 'descripcion',
                  'ultima_respuesta', 'vrf')

    def render_direccion(self, value):
        return str(value)

    def render_actividad(self, record):
        simbolo, color, texto = actividades()[record.actividad]
        return format_html('<span class="inv-actividad text-{}" title="{}">{}</span>', color, texto, simbolo)


class RangoTabla(TablaBase):
    rango = tables.Column(accessor='inicio', linkify=lambda record: record.get_absolute_url(), verbose_name='Rango',
                          order_by=('inicio',))
    tamano = tables.Column(empty_values=(), orderable=False, verbose_name='Direcciones')
    uso = tables.Column(empty_values=(), order_by=('uso',), verbose_name='Uso')
    # accessor='pk': sin él, la tabla llamaría a Rango.segmento() y Rango.ocupacion() (consultas) en cada fila
    segmento = tables.Column(accessor='pk', empty_values=(), orderable=False, verbose_name='Segmento')
    ocupacion = tables.Column(accessor='pk', empty_values=(), orderable=False, verbose_name='Ocupación')
    servidor_dhcp = tables.Column(linkify=True, order_by=('servidor_dhcp__nombre',))
    vrf = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Rango
        fields = ('rango', 'tamano', 'uso', 'segmento', 'ocupacion', 'servidor_dhcp', 'descripcion', 'vrf')

    def precarga(self, registros):
        # el segmento y la ocupación de cada rango, para todas las filas a la vez
        self.calculados = ocupacion.de_rangos(registros)

    def render_uso(self, record):
        return format_html('<span class="badge bg-{}-lt">{}</span>', record.color_estado(), record.get_uso_display())

    def render_segmento(self, record):
        s = self.calculados.get(record.pk, (None, 0))[0]
        return format_html('<a href="{}">{}</a>', s.get_absolute_url(), s) if s else '—'

    def render_ocupacion(self, record):
        return f'{self.calculados.get(record.pk, (None, 0))[1]} %'

    def render_rango(self, record):
        return str(record)

    def render_tamano(self, record):
        return record.tamano


class VRFTabla(TablaBase):
    nombre = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = VRF
        fields = ('nombre', 'rd', 'descripcion')


class ColumnaRiesgo(tables.Column):
    """El riesgo de un puerto abierto (escaner/servicios.py), en rojo, con lo que pasa al pasar el ratón."""
    def render(self, value, record):
        from escaner.servicios import explicacion_riesgo
        return format_html('<span class="badge bg-red-lt" title="{}">{}</span>', explicacion_riesgo(record.riesgo),
                           record.get_riesgo_display())

    def value(self, record):
        return record.get_riesgo_display()


class PuertoAbiertoTabla(TablaBase):
    puerto = tables.Column(linkify=True)
    ip = tables.Column(linkify=True, verbose_name='IP', order_by=('ip__direccion',))
    # la de su IP (se calcula): se ordena por su nombre
    maquina = tables.Column(accessor='ip__maquina', linkify=True, verbose_name='Máquina',
                            order_by=('ip__maquina__nombre',))
    estado = ColumnaEstado()
    # lo que ha identificado el escáner (escaner/identificacion.py): el producto con su versión
    producto = tables.Column(verbose_name='Producto', order_by=('producto', 'version'))
    riesgo = ColumnaRiesgo()
    tls = ColumnaSiNo(verbose_name='TLS')
    http = ColumnaSiNo(verbose_name='HTTP')
    identificado = ColumnaHace(verbose_name='Identificado')
    aplicacion = tables.Column(linkify=True)
    primera = ColumnaHace(verbose_name='Primera vez')
    ultima = ColumnaHace(verbose_name='Última vez')

    # lo de la identificación que no sale si no se marca en «Columnas»
    OPCIONALES = ('servicio_visto', 'detalle', 'tls', 'http', 'identificado')

    class Meta(TablaBase.Meta):
        model = PuertoAbierto
        fields = ('ip', 'puerto', 'protocolo', 'servicio', 'estado', 'maquina', 'producto', 'riesgo',
                  'servicio_visto', 'detalle', 'tls', 'http', 'identificado', 'descripcion', 'aplicacion', 'primera',
                  'ultima')

    def render_puerto(self, record):
        return f'{record.puerto}/{record.protocolo}'

    def render_producto(self, record):
        return ' '.join(x for x in (record.producto, record.version) if x)

    def value_producto(self, record):
        return self.render_producto(record)

    def render_detalle(self, value):
        return format_html('<span class="text-break">{}</span>', value)


class ServicioExpuestoTabla(PuertoAbiertoTabla):
    """La de «Servicios expuestos»: los puertos con riesgo, con el riesgo delante y lo que contesta a la vista."""
    OPCIONALES = ('servicio_visto', 'tls', 'http', 'descripcion', 'aplicacion', 'primera')

    class Meta(PuertoAbiertoTabla.Meta):
        fields = ('riesgo', 'ip', 'puerto', 'maquina', 'servicio', 'producto', 'detalle', 'estado', 'servicio_visto',
                  'tls', 'http', 'identificado', 'descripcion', 'aplicacion', 'primera', 'ultima')
        exclude = ('protocolo',)
        empty_text = 'Ningún puerto abierto tiene nada peligroso a la vista (con estos filtros).'

    @classmethod
    def lista(cls, datos):
        return 'red.servicioexpuesto'
