import django_tables2 as tables
from django.utils.html import format_html

from nucleo import iconos
from nucleo.tablas import ColumnaHace, ColumnaMAC, ColumnaSiNo, TablaBase

from .campos import rangos
from .models import Enlace, MacVista, PuertoRed


class PuertoRedTabla(TablaBase):
    maquina = tables.Column(linkify=True, order_by=('maquina__nombre', 'puerto'))
    puerto = tables.Column(linkify=True)
    estado = tables.Column()
    velocidad = tables.Column(verbose_name='Velocidad')
    # calculado (PuertosRed.con_es_enlace): la lista lo anota en su consulta
    es_enlace = ColumnaSiNo(verbose_name='Es enlace')
    vlan = tables.Column(accessor='vlan_acceso', empty_values=(), verbose_name='VLAN', order_by=('vlan_acceso',))

    class Meta(TablaBase.Meta):
        model = PuertoRed
        fields = ('maquina', 'puerto', 'descripcion', 'estado', 'velocidad', 'es_enlace', 'modo', 'vlan')

    def render_maquina(self, value):
        return format_html('<span class="text-nowrap">{}{}</span>', iconos.de(value, 'me-2'), value)

    def render_estado(self, record):
        return format_html('<span class="badge bg-{}-lt">{}</span>', record.color_estado(), record.get_estado_display())

    def render_velocidad(self, value):
        return velocidad(value)

    def render_vlan(self, record):
        """La de acceso y, en un troncal, las permitidas («1-3,10»)."""
        permitidas = rangos(record.vlans_permitidas)
        if not permitidas:
            return record.vlan_acceso or '—'
        if not record.vlan_acceso:
            return format_html('<span title="VLANs permitidas">{}</span>', permitidas)
        return format_html('{} <span class="text-secondary" title="VLANs permitidas">· {}</span>', record.vlan_acceso,
                           permitidas)


def con_icono(maquina):
    """La máquina con su icono delante y su enlace (sin partir el nombre)."""
    if maquina is None:
        return '—'
    return format_html('<a href="{}" class="text-nowrap">{}{}</a>', maquina.get_absolute_url(),
                       iconos.de(maquina, 'me-2'), maquina)


def de_puerto(puerto):
    return format_html('<a href="{}">{}</a>', puerto.get_absolute_url(), puerto.puerto) if puerto else '—'


class MacVistaTabla(TablaBase):
    switch = tables.Column(order_by=('switch__nombre', 'puerto__puerto'))
    puerto = tables.Column(order_by=('puerto__puerto',))
    # con su fabricante debajo; al exportar «Lo que ves», la MAC sola, como en las demás listas (no pegada a él)
    mac = ColumnaMAC(linkify=True, verbose_name='MAC')
    vlan = tables.Column(verbose_name='VLAN')
    # calculada: la dueña de la MAC (precarga, una consulta para la página; se ordena por MacsVistas.con_maquina)
    maquina = tables.Column(accessor='pk', empty_values=(), order_by=('maquina_nombre',), verbose_name='Máquina')
    primera_vez = ColumnaHace(verbose_name='Primera vez')
    ultima_vez = ColumnaHace(verbose_name='Última vez')

    class Meta(TablaBase.Meta):
        model = MacVista
        fields = ('switch', 'puerto', 'mac', 'vlan', 'maquina', 'primera_vez', 'ultima_vez', 'origen')

    def precarga(self, registros):
        from maquinas.models import MAC
        macs = MAC.objects.filter(direccion__in={r.mac for r in registros}, maquina__isnull=False).select_related(
            'maquina__categoria', 'maquina__cluster')
        self.maquinas = {m.direccion: m.maquina for m in macs}

    def render_switch(self, value):
        return con_icono(value)

    def render_puerto(self, value):
        return de_puerto(value)

    def render_maquina(self, record):
        return con_icono(getattr(self, 'maquinas', {}).get(record.mac))


class EnlaceTabla(TablaBase):
    equipo_a = tables.Column(order_by=('equipo_a__nombre', 'puerto_a__puerto'))
    puerto_a = tables.Column(order_by=('puerto_a__puerto',))
    equipo_b = tables.Column(order_by=('equipo_b__nombre', 'puerto_b__puerto'))
    puerto_b = tables.Column(order_by=('puerto_b__puerto',))
    ultima_vez = ColumnaHace(verbose_name='Última vez visto')
    ver = tables.TemplateColumn('<a href="{{ record.get_absolute_url }}">ver</a>', orderable=False, verbose_name='')

    class Meta(TablaBase.Meta):
        model = Enlace
        fields = ('equipo_a', 'puerto_a', 'equipo_b', 'puerto_b', 'medio', 'origen', 'ultima_vez', 'ver')

    def render_equipo_a(self, value):
        return con_icono(value)

    def render_equipo_b(self, value):
        return con_icono(value)

    def render_puerto_a(self, value):
        return de_puerto(value)

    def render_puerto_b(self, value):
        return de_puerto(value)


def velocidad(mbs):
    """1000 -> '1G', 10000 -> '10G', 2500 -> '2.5G', 100 -> '100M'."""
    if not mbs:
        return '—'
    if mbs >= 1000:
        return f'{mbs / 1000:g}G'
    return f'{mbs}M'
