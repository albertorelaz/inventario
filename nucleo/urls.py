import re

import django_filters as df
import django_tables2 as tables
from django import forms
from django.db.models import Q
from django.urls import path
from django.utils.html import format_html

from maquinas.models import CategoriaMaquina
from perifericos.models import TipoPeriferico

from . import ajustes, ajustes_dominio, columnas, primeros_pasos, vistas
from .ficha import es_web, permiso
from .filtros import FiltroBase, alguna
from .formularios import FormularioBase
from .models import (COLOR_POR_DEFECTO, CampoPersonalizado, Etiqueta, Proveedor, TipoProveedor,
                     tablas_con_etiquetas)
from .nagios import ventana as ventana_nagios
from .nagios import vistas as vistas_nagios
from .rutas import rutas
from .tablas import ColumnaVariasOpciones, TablaBase

TODAS = 'En todas las tablas'


class EtiquetaTabla(TablaBase):
    nombre = tables.TemplateColumn('<a href="{{ record.get_absolute_url }}" class="badge inv-etiqueta" '
                                   'style="--c:#{{ record.color }}">{{ record.nombre }}</a>')
    se_usa_en = ColumnaVariasOpciones(vacio=TODAS)

    class Meta(TablaBase.Meta):
        model = Etiqueta
        fields = ('nombre', 'descripcion', 'se_usa_en')


class EtiquetaFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'descripcion')

    se_usa_en = df.ChoiceFilter(label='Se usa en', choices=tablas_con_etiquetas, method='filtra_tabla')

    class Meta:
        model = Etiqueta
        fields = ['q', 'se_usa_en']

    def filtra_tabla(self, queryset, nombre, tablas):
        """Las que salen en los desplegables de alguna de esas tablas (las de todas también)."""
        return alguna(queryset, (Q(pk__in=Etiqueta.de_la_tabla(t).values('pk')) for t in tablas))


class EtiquetaFormulario(FormularioBase):
    # con la almohadilla delante caben 7; vacío, el gris de siempre
    color = forms.CharField(label='color', max_length=7, required=False,
                            help_text=Etiqueta._meta.get_field('color').help_text)

    class Meta:
        model = Etiqueta
        fields = ['nombre', 'color', 'descripcion', 'se_usa_en', 'comentarios']

    def clean_color(self):
        color = (self.cleaned_data['color'] or '').strip().lower().removeprefix('#')
        if not color:
            return COLOR_POR_DEFECTO
        if not re.fullmatch(r'[0-9a-f]{6}', color):
            raise forms.ValidationError('Seis cifras hexadecimales, con o sin #: 2196f3.')
        return color


class EtiquetaFicha(vistas.Ficha):
    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        # el color, con su muestra y como se escribe en CSS: se guarda sin «#» y la ficha enseñaba solo «d63939»
        obj.html_color = lambda: format_html('<span class="inv-muestra me-1" style="background: #{}"></span>#{}',
                                             obj.color, obj.color)
        return obj

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # «Se usa en» vacío no es un dato que falte: sale en todas las tablas
        for c in ctx.get('campos', ()):
            if c.get('campo') == 'se_usa_en' and c['vacio']:
                c.update(valor=TODAS, vacio=False)
                ctx['vacios'] -= 1
        return ctx


class ProveedorTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    tipo = ColumnaVariasOpciones()

    class Meta(TablaBase.Meta):
        model = Proveedor
        fields = ('nombre', 'tipo', 'soporte', 'num_cliente', 'web')

    def render_web(self, value):
        if es_web(value):
            return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', value, value)
        return value


class ProveedorFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'soporte', 'num_cliente', 'web', 'etiquetas__nombre')

    tipo = df.ChoiceFilter(label='Tipo', choices=TipoProveedor.choices, method='filtra_tipo')

    class Meta:
        model = Proveedor
        fields = ['q', 'tipo', 'etiquetas']

    def filtra_tipo(self, queryset, nombre, tipos):
        """Los que son de alguno de esos tipos (entre otros: un distribuidor que además da soporte sale en los dos)."""
        return queryset.filter(tipo__overlap=list(tipos)) if tipos else queryset


class ProveedorFormulario(FormularioBase):
    class Meta:
        model = Proveedor
        fields = ['nombre', 'tipo', 'web', 'soporte', 'num_cliente', 'etiquetas', 'comentarios']


class ProveedorFicha(vistas.Ficha):
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # sus contactos (las personas de la empresa), si la tabla de personas ya tiene «Empresa» y se pueden ver
        contactos = self.object.contactos if self.pestana == 'general' else None
        puede = contactos is not None and self.request.user.has_perm(permiso(contactos.model, 'view'))
        ctx['contactos'] = contactos if puede else None
        return ctx


# la tabla se guarda por su clave (maquinas.Acceso): en las páginas, con su nombre
def nombre_tabla(clave):
    return dict(CampoPersonalizado.tablas()).get(clave, clave)


class CampoPersonalizadoTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    tabla = tables.Column(empty_values=(), verbose_name='Tabla')

    class Meta(TablaBase.Meta):
        model = CampoPersonalizado
        fields = ('nombre', 'tabla', 'categoria', 'tipo_periferico', 'tipo', 'obligatorio', 'en_lista', 'filtrable')

    def render_tabla(self, record):
        return nombre_tabla(record.tabla)


class CampoPersonalizadoFicha(vistas.Ficha):
    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        # la ficha pinta con html_<campo> lo que el modelo sabe enseñar mejor (nucleo/ficha.py)
        obj.html_tabla = lambda: nombre_tabla(obj.tabla)
        return obj


def _tablas():
    """Las tablas que pueden llevar campos personalizados, con su nombre («Máquinas»): en el desplegable del formulario
    y del filtro, y en la lista de la plantilla, que la lee de base_fields (Django lo pide al usarlo, cuando ya están
    todas las páginas)."""
    return [('', '---------'), *CampoPersonalizado.tablas()]


class CampoPersonalizadoFiltro(FiltroBase):
    BUSCAR_EN = ('nombre',)

    tabla = df.ChoiceFilter(choices=CampoPersonalizado.tablas, label='Tabla')
    categoria = df.ModelChoiceFilter(queryset=CategoriaMaquina.objects.all(), label='Solo para la categoría')
    tipo_periferico = df.ModelChoiceFilter(queryset=TipoPeriferico.objects.all(),
                                           label='Solo para el tipo de periférico')

    class Meta:
        model = CampoPersonalizado
        fields = ['q', 'tabla', 'categoria', 'tipo_periferico', 'tipo']


class CampoPersonalizadoFormulario(FormularioBase):
    # la tabla se guarda por su clave (maquinas.Maquina) y se elige, se importa y se exporta por su nombre: declarada
    # aquí, la plantilla la saca como lista con los nombres y al importar vale el nombre o la clave (valores.opcion)
    tabla = forms.ChoiceField(label='tabla', choices=_tablas, help_text='En qué tabla va.')

    class Meta:
        model = CampoPersonalizado
        fields = ['tabla', 'categoria', 'tipo_periferico', 'nombre', 'tipo', 'valores', 'obligatorio', 'en_lista',
                  'filtrable', 'comentarios']
        widgets = {'valores': forms.Textarea(attrs={'rows': 4})}


app_name = 'nucleo'

urlpatterns = [
    *rutas(Etiqueta, EtiquetaTabla, EtiquetaFiltro, EtiquetaFormulario, ficha=EtiquetaFicha),
    *rutas(Proveedor, ProveedorTabla, ProveedorFiltro, ProveedorFormulario, ficha=ProveedorFicha),
    *rutas(CampoPersonalizado, CampoPersonalizadoTabla, CampoPersonalizadoFiltro, CampoPersonalizadoFormulario,
           ficha=CampoPersonalizadoFicha),
    path('cambios/', vistas.registro, name='registro'),
    path('cambios/exportar/', vistas.registro_exportar, name='registro_exportar'),
    path('cambios/notas/', vistas.registro_notas, name='registro_notas'),
    path('comprobacion/', vistas.comprobacion, name='comprobacion'),
    path('notas/nueva/', vistas.nota_nueva, name='nota_nueva'),
    # «Columnas» de una lista: lo que elige la cuenta que ha entrado (solo POST)
    path('columnas/', columnas.guardar, name='columnas'),
    path('ajustes/', ajustes.ajustes, name='ajustes'),
    path('ajustes/logo/', ajustes.logo, name='logo'),
    path('ajustes/configuracion/', ajustes.descargar_configuracion, name='descargar_configuracion'),
    path('ajustes/configuracion/cargar/', ajustes.cargar_configuracion, name='cargar_configuracion'),
    # Ajustes → Dominio: entrar con las cuentas del dominio, «Probar conexión» y el permiso de cada cuenta
    path('ajustes/dominio/', ajustes_dominio.dominio, name='dominio'),
    path('ajustes/dominio/probar/', ajustes_dominio.probar, name='dominio_probar'),
    path('ajustes/dominio/cuentas/', ajustes_dominio.cuentas, name='dominio_cuentas'),
    # Ajustes → Exportar a Nagios: la página y el .zip con la configuración
    path('ajustes/nagios/', vistas_nagios.nagios, name='nagios'),
    path('ajustes/nagios/descargar/', vistas_nagios.descargar, name='nagios_descargar'),
    # «Elegir qué va a Nagios»: la ventana (GET) y lo que guarda (POST)
    path('ajustes/nagios/elegir/', ventana_nagios.elegir, name='nagios_elegir'),
    path('ajustes/nagios/elegir/equipos/', ventana_nagios.guardar_equipos, name='nagios_elegir_equipos'),
    path('ajustes/nagios/elegir/maquina/<int:pk>/', ventana_nagios.puertos, name='nagios_elegir_puertos'),
    path('ajustes/nagios/elegir/maquina/<int:pk>/guardar/', ventana_nagios.guardar_puertos,
         name='nagios_elegir_guardar_puertos'),
    path('ajustes/nagios/elegir/todas/', ventana_nagios.todas, name='nagios_elegir_todas'),
    path('ajustes/nagios/elegir/comprobaciones/', ventana_nagios.guardar_comprobaciones,
         name='nagios_elegir_comprobaciones'),
    path('ajustes/nagios/elegir/webs/', ventana_nagios.guardar_webs, name='nagios_elegir_webs'),
    path('primeros-pasos/ocultar/', primeros_pasos.ocultar, name='ocultar_primeros_pasos'),
]
