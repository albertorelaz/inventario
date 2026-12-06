import django_tables2 as tables
from django.utils.html import format_html

from nucleo.tablas import ColumnaEstado, ColumnaHace, TablaBase

from . import catalogo
from .models import EquipoDescubierto, PerfilAcceso


class PerfilAccesoTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    # si están guardadas y se pueden leer, nunca su valor
    claves = tables.Column(empty_values=(), orderable=False, verbose_name='Claves')

    class Meta(TablaBase.Meta):
        model = PerfilAcceso
        fields = ('nombre', 'tipo', 'usuario', 'puerto', 'espera', 'reintentos', 'claves')

    def render_claves(self, record):
        texto, color = record.estado_claves()
        return format_html('<span class="badge bg-{}-lt">{}</span>', color, texto)


def html_fabricante(c):
    """El fabricante calculado (catalogo.Calculado): el del catálogo, con de dónde sale; si no está, lo que dice la
    lista de la MAC, en gris."""
    if c.fabricante is not None:
        por = format_html(' <span class="text-secondary small">{}</span>', '· por la MAC') if c.por == 'MAC' else ''
        return format_html('<a href="{}">{}</a>{}', c.fabricante.get_absolute_url(), c.fabricante, por)
    if c.de_la_mac:
        return format_html('<span class="text-secondary" title="No está en el catálogo de fabricantes">{} (por la '
                           'MAC)</span>', c.de_la_mac)
    return '—'


class EquipoDescubiertoTabla(TablaBase):
    # accessor='pk' en lo que se calcula: si no, la tabla lo buscaría fila a fila
    equipo = tables.Column(accessor='pk', linkify=lambda record: record.get_absolute_url(), verbose_name='Equipo',
                           order_by=('nombre', 'mac'))
    mac = tables.Column(verbose_name='MAC')
    ip = tables.Column(linkify=True, verbose_name='IP', order_by=('ip__direccion',))
    fabricante_calculado = tables.Column(accessor='pk', empty_values=(), orderable=False, verbose_name='Fabricante')
    sistema = tables.Column(accessor='pk', empty_values=(), orderable=False, verbose_name='Sistema operativo')
    segmento = tables.Column(accessor='pk', empty_values=(), orderable=False, verbose_name='Segmento')
    visto_por = tables.Column(linkify=True)
    ultima_vez = ColumnaHace(verbose_name='Última vez visto')
    estado = ColumnaEstado()
    maquina = tables.Column(accessor='pk', empty_values=(), verbose_name='Máquina', order_by=('maquina__nombre',))

    class Meta(TablaBase.Meta):
        model = EquipoDescubierto
        fields = ('equipo', 'mac', 'ip', 'fabricante_calculado', 'sistema', 'segmento', 'fuente', 'visto_por',
                  'ultima_vez', 'estado', 'maquina')

    def precarga(self, registros):
        self.calculados = catalogo.calcula(registros)

    def render_equipo(self, record):
        return str(record)

    def render_mac(self, value):
        return str(value).upper()

    def render_ip(self, value):
        return str(value)

    def render_fabricante_calculado(self, record):
        return html_fabricante(self.calculados[record.pk])

    def render_sistema(self, record):
        return self.calculados[record.pk].sistema or '—'

    def render_segmento(self, record):
        s = self.calculados[record.pk].segmento
        return format_html('<a href="{}">{}</a>', s.get_absolute_url(), s) if s else '—'

    def render_maquina(self, record):
        if record.maquina_id:
            return format_html('<a href="{}">{}</a>', record.maquina.get_absolute_url(), record.maquina)
        c = self.calculados[record.pk]
        if c.propuesta is not None:
            return format_html('<span class="text-secondary">¿<a href="{}">{}</a>? (su {})</span>',
                               c.propuesta.get_absolute_url(), c.propuesta, c.propuesta_por)
        return '—'
