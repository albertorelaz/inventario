import re

import django_filters as df
from django import forms
from django.db.models import CharField, Q, Value
from django.db.models.functions import Cast, Replace

from nucleo.campos import RE_NO_HEX
from nucleo.filtros import FiltroBase, oculto, si_no
from red.models import DireccionIP

from .models import MAC, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo


class MaquinaFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'descripcion', 'num_serie', 'num_inventario', 'usuario_admin', 'sistema_operativo',
                 'asignaciones__contacto__login', 'asignaciones__contacto__nombre')
    OCULTOS = {'host': Maquina, 'modelo': Modelo}
    INICIALES = ('tipo', 'categoria', 'cluster', 'host', 'sede', 'ubicacion', 'modelo')

    OCULTOS_TEXTO = ('categoria_nombre',)

    sin_ip = si_no('Sin IP principal', field_name='ip_principal', lookup_expr='isnull')
    sin_usuario = si_no('Sin usuario', method='filtra_sin_usuario')
    host = oculto('host', 'Alojada en')
    modelo = oculto('modelo', 'Modelo')
    # lo usa el menú (una opción por categoría): por nombre, para no depender de identificadores
    categoria_nombre = df.CharFilter(field_name='categoria__nombre', lookup_expr='iexact', label='Categoría',
                                     widget=forms.HiddenInput)

    class Meta:
        model = Maquina
        fields = ['q', 'tipo', 'estado', 'categoria', 'cluster', 'sede', 'ubicacion', 'etiquetas', 'sin_ip', 'sin_usuario',
                  'host', 'modelo', 'categoria_nombre']

    def filtra_sin_usuario(self, queryset, nombre, valor):
        if valor is None:
            return queryset
        con_usuario = queryset.filter(asignaciones__rol__nombre='Usuario').values('pk')
        return queryset.exclude(pk__in=con_usuario) if valor else queryset.filter(pk__in=con_usuario)


class MACFiltro(FiltroBase):
    OCULTOS = {'maquina': Maquina}
    INICIALES = ('maquina',)

    sin_maquina = si_no('Sin máquina', field_name='maquina', lookup_expr='isnull')
    maquina = oculto('maquina', 'Máquina')

    class Meta:
        model = MAC
        fields = ['q', 'sin_maquina', 'maquina']

    def buscar(self, queryset, nombre, valor):
        valor = (valor or '').strip()
        if not valor:
            return queryset
        condicion = Q(descripcion__unaccent__icontains=valor) | Q(maquina__nombre__unaccent__icontains=valor)
        if re.fullmatch(r'[0-9a-fA-F:.\-\s]+', valor):
            condicion |= Q(texto__contains=RE_NO_HEX.sub('', valor.lower()))
        return (queryset.annotate(texto=Replace(Cast('direccion', CharField()), Value(':'), Value('')))
                .filter(condicion))


class ClusterFiltro(FiltroBase):
    class Meta:
        model = Cluster
        fields = ['q', 'plataforma', 'estado', 'sede']


class CategoriaMaquinaFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'descripcion')

    class Meta:
        model = CategoriaMaquina
        fields = ['q', 'tipo']


class FabricanteFiltro(FiltroBase):
    class Meta:
        model = Fabricante
        fields = ['q']


class ModeloFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'part_number', 'fabricante__nombre')
    INICIALES = ('fabricante',)

    class Meta:
        model = Modelo
        fields = ['q', 'fabricante']




class AccesoFiltro(FiltroBase):
    OCULTOS = {'maquina': Maquina, 'ip': DireccionIP}      # ip: el «Relacionado» de la ficha de una IP
    INICIALES = ('maquina',)
    BUSCAR_EN = ('direccion', 'descripcion', 'maquina__nombre')
    maquina = oculto('maquina', 'Máquina')
    ip = oculto('ip', 'IP')

    class Meta:
        model = Acceso
        fields = ['q', 'tipo', 'maquina', 'ip']
