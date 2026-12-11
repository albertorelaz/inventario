import django_tables2 as tables
from django.db.models import Count
from django.urls import reverse
from django.utils.html import format_html, format_html_join

from nucleo.ficha import es_web
from nucleo.tablas import ColumnaEstado, ColumnaHace, TablaBase

from .models import Aplicacion, Despliegue, Software, SoftwareInstalado


class AplicacionTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    estado = ColumnaEstado()
    criticidad = tables.Column()
    alojamiento = tables.Column()
    responsable = tables.Column(linkify=True)
    servidores = tables.Column(empty_values=(), orderable=False, verbose_name='Desplegada en')
    url = tables.Column(verbose_name='URL')

    class Meta(TablaBase.Meta):
        model = Aplicacion
        fields = ('nombre', 'estado', 'criticidad', 'alojamiento', 'descripcion', 'responsable', 'servidores', 'url')

    def render_criticidad(self, value, record):
        return format_html('<span class="badge bg-{}-lt">{}</span>', record.color_criticidad(), record.get_criticidad_display())

    def render_alojamiento(self, value, record):
        if record.en_la_nube:
            return format_html('<span class="badge bg-azure-lt"><i class="ti ti-cloud" aria-hidden="true"></i> {}</span>',
                               value)
        return value

    def render_servidores(self, record):
        maquinas = sorted({d.maquina for d in record.despliegues.all()}, key=lambda m: m.nombre)
        return format_html_join(', ', '<a href="{}">{}</a>', ((m.get_absolute_url(), m) for m in maquinas)) or (
            'En la nube' if record.en_la_nube else '—')

    def render_url(self, value):
        if es_web(value):
            return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', value, value)
        return value


class DespliegueTabla(TablaBase):
    aplicacion = tables.Column(linkify=True)
    maquina = tables.Column(linkify=True)
    entorno = tables.Column()
    funcion = tables.Column()
    sobre = tables.Column(linkify=True)
    # calculado en la consulta de la lista (DespliegueLista: con_responde), no fila a fila
    responde = tables.Column(empty_values=(), verbose_name='¿Responde?')
    ver = tables.TemplateColumn('<a href="{{ record.get_absolute_url }}">ver</a>', orderable=False, verbose_name='')

    class Meta(TablaBase.Meta):
        model = Despliegue
        fields = ('aplicacion', 'maquina', 'entorno', 'funcion', 'sobre', 'puerto', 'responde', 'notas', 'ver')

    def render_funcion(self, value, record):
        return format_html('<span class="badge bg-{}-lt">{}</span>', record.color_funcion(), value)

    def render_responde(self, record):
        return format_html('<span class="badge bg-{}-lt">{}</span>', record.color_responde(), record.responde_texto)


class SoftwareTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    fabricante = tables.Column(linkify=True)
    licencia = tables.Column(linkify=True)
    maquinas = tables.Column(empty_values=(), orderable=False, verbose_name='Instalado en')

    class Meta(TablaBase.Meta):
        model = Software
        fields = ('nombre', 'version', 'fabricante', 'fin_soporte', 'licencia', 'maquinas')

    def precarga(self, registros):
        # en cuántas máquinas está cada uno, para todas las filas de la página a la vez
        self.cuantas = dict(SoftwareInstalado.objects.filter(software__in=registros).values('software')
                            .annotate(n=Count('id')).values_list('software', 'n'))

    def render_fin_soporte(self, value, record):
        if not value:
            return '—'
        texto = f'{value:%d/%m/%Y}'
        if record.sin_soporte:
            return format_html('<span class="badge bg-red-lt" title="Ya no tiene soporte">{}</span>', texto)
        return texto

    def render_maquinas(self, record):
        n = self.cuantas.get(record.pk, 0)
        if not n:
            return '—'
        url = reverse('aplicaciones:softwareinstalado_lista') + f'?software={record.pk}'
        return format_html('<a href="{}">{} máquina{}</a>', url, n, '' if n == 1 else 's')


class SoftwareInstaladoTabla(TablaBase):
    software = tables.Column(linkify=True, order_by=('software__nombre', 'software__version'))
    maquina = tables.Column(linkify=True)
    # lo que apuntó la lectura SNMP: cuándo lo vio por última vez (se quita pasados los días de Ajustes sin verlo)
    ultima_vez = ColumnaHace('Última vez visto')
    ver = tables.TemplateColumn('<a href="{{ record.get_absolute_url }}">ver</a>', orderable=False, verbose_name='')

    class Meta(TablaBase.Meta):
        model = SoftwareInstalado
        fields = ('software', 'maquina', 'origen', 'desde', 'ultima_vez', 'ver')
