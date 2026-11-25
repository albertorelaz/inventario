import django_tables2 as tables
from django.utils.html import format_html, format_html_join

from nucleo.fabricantes import fabricante
from nucleo.ficha import mac_bonita
from nucleo.tablas import ColumnaConIcono, ColumnaEstado, ColumnaSiNo, TablaBase

from .models import MAC, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo


class MaquinaTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    usuario = tables.Column(empty_values=(), orderable=False, verbose_name='Usuario')
    estado = ColumnaEstado()
    categoria = tables.Column(linkify=True)
    ip_principal = tables.Column(linkify=True, verbose_name='IP principal', order_by=('ip_principal__direccion',))
    cluster = tables.Column(linkify=True)
    host = tables.Column(linkify=True)
    ubicacion = tables.Column(linkify=True)
    modelo = tables.Column(linkify=True)
    memoria_mb = tables.Column(verbose_name='Memoria')

    class Meta(TablaBase.Meta):
        model = Maquina
        fields = ('nombre', 'usuario', 'usuario_admin', 'tipo', 'estado', 'categoria', 'ip_principal', 'cluster', 'host',
                  'ubicacion', 'modelo', 'sistema_operativo', 'vcpus', 'memoria_mb')

    def render_usuario(self, record):
        usuarios = record.usuarios()
        if not usuarios:
            return '—'
        return format_html_join(', ', '<a href="{}" class="font-monospace" title="{}">{}</a>',
                                ((c.get_absolute_url(), c.nombre, c.login or c.nombre) for c in usuarios))

    def render_ubicacion(self, value):
        """Con su sede delante («Sede central · Edificio B / Planta 1»): la lista no tiene columna Sede."""
        return value.texto_completo()

    def render_ip_principal(self, value):
        return str(value.direccion.ip)

    def render_sistema_operativo(self, record):
        return record.html_sistema_operativo()

    def render_vcpus(self, value):
        return f'{value:g}'

    def render_memoria_mb(self, value):
        return f'{value / 1024:g} GB' if value >= 1024 else f'{value} MB'


class MACTabla(TablaBase):
    direccion = tables.Column(linkify=True)
    # por los primeros dígitos de la MAC (nucleo/fabricantes.py): se calcula, no se ordena
    fabricante = tables.Column(accessor='direccion', empty_values=(), orderable=False, verbose_name='Fabricante')
    maquina = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = MAC
        fields = ('direccion', 'fabricante', 'maquina', 'descripcion')

    def render_direccion(self, value):
        return format_html('<span class="font-monospace">{}</span>', mac_bonita(value))

    def render_fabricante(self, value):
        return fabricante(value) or '—'


class ClusterTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    estado = ColumnaEstado()
    sede = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Cluster
        fields = ('nombre', 'plataforma', 'estado', 'sede')


class CategoriaMaquinaTabla(TablaBase):
    nombre = ColumnaConIcono(linkify=True)
    maquinas = tables.Column(empty_values=(), orderable=False, verbose_name='Máquinas')

    class Meta(TablaBase.Meta):
        model = CategoriaMaquina
        fields = ('nombre', 'tipo', 'descripcion', 'maquinas')

    def precarga(self, registros):
        from django.db.models import Count
        self.n_maquinas = dict(Maquina.objects.filter(categoria__in=registros).order_by().values('categoria')
                               .annotate(n=Count('pk')).values_list('categoria', 'n'))

    def render_maquinas(self, record):
        return self.n_maquinas.get(record.pk, 0)


class FabricanteTabla(TablaBase):
    nombre = tables.Column(linkify=True)

    class Meta(TablaBase.Meta):
        model = Fabricante
        fields = ('nombre',)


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
