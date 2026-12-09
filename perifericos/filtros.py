from datetime import timedelta

import django_filters as df
from django.db.models import Q
from django.utils import timezone

from maquinas.models import Maquina, Modelo
from nucleo.filtros import FiltroBase, alguna, oculto, si_no
from nucleo.models import Proveedor
from personas.models import Contacto, GrupoContactos
from ubicaciones.models import Sede, Ubicacion

from .models import Periferico, TipoPeriferico


class TipoPerifericoFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'nombre_plural', 'comentarios')

    en_menu = si_no('En el menú')
    se_presta = si_no('Se presta')

    class Meta:
        model = TipoPeriferico
        fields = ['q', 'en_menu', 'se_presta']


# «Sin verificar en más de 1 año»: la última verificación vacía o de hace más de estos días
DIAS_SIN_VERIFICAR = 365

# el filtro Garantía, con los mismos valores y la misma regla que el de las máquinas: «Caduca pronto»
# es acabar entre hoy y hoy + los días de aviso de Ajustes (nucleo.caducidad.dias_aviso)
GARANTIA = [('pronto', 'Caduca pronto'), ('vencida', 'Vencida'), ('vigente', 'En garantía'), ('sin_fecha', 'Sin fecha')]


def sin_verificar():
    """Los que no se han visto en un recuento en más de un año (o nunca)."""
    limite = timezone.localdate() - timedelta(days=DIAS_SIN_VERIFICAR)
    return Q(ultima_verificacion__isnull=True) | Q(ultima_verificacion__lt=limite)


def por_garantia(queryset, valores, campo='fin_garantia'):
    """pronto | vencida | vigente | sin_fecha: uno o varios, en una lista (los que estén en alguno; otro valor no
    cuenta: sin ninguno que lo sea, todos)."""
    from nucleo.caducidad import dias_aviso
    hoy = timezone.localdate()
    limite = hoy + timedelta(days=dias_aviso())
    condiciones = {'pronto': Q(**{f'{campo}__gte': hoy, f'{campo}__lte': limite}),
                   'vencida': Q(**{f'{campo}__lt': hoy}),
                   'vigente': Q(**{f'{campo}__gt': limite}),
                   'sin_fecha': Q(**{f'{campo}__isnull': True})}
    valores = [valores] if isinstance(valores, str) else valores
    return alguna(queryset, (condiciones[v] for v in dict.fromkeys(valores) if v in condiciones))


class PerifericoFiltro(FiltroBase):
    BUSCAR_EN = ('num_inventario', 'num_serie', 'modelo__nombre', 'modelo__part_number', 'modelo__fabricante__nombre',
                 'tipo__nombre', 'tipo__nombre_plural', 'responsable__nombre', 'responsable__login',
                 'responsable__codigo', 'responsable__correo', 'comentarios', 'proveedor__nombre', 'conectado_a__nombre',
                 'departamento__nombre', 'ubicacion__ruta', 'ubicacion__sede__nombre', 'etiquetas__nombre')
    # la máquina a la que está conectado: el nombre, solo entre las que tienen alguno (pocas)
    SOLO_APUNTADAS = ('conectado_a',)
    # los del «Relacionado» de una persona, una máquina, una ubicación y un modelo (el de un grupo y el de un
    # proveedor van en su desplegable)
    OCULTOS = {'responsable': Contacto, 'conectado_a': Maquina, 'ubicacion': Ubicacion, 'modelo': Modelo}
    INICIALES = ('tipo', 'responsable', 'departamento', 'conectado_a', 'proveedor', 'ubicacion', 'modelo', 'sede',
                 'sede_responsable', 'sin_verificar', 'garantia')

    sin_responsable = si_no('Sin responsable', field_name='responsable', lookup_expr='isnull')
    departamento = df.ModelChoiceFilter(queryset=GrupoContactos.objects.all(), label='Departamento')
    proveedor = df.ModelChoiceFilter(queryset=Proveedor.objects.all(), label='Proveedor')
    # la de su ubicación (el periférico no tiene sede propia)
    sede = df.ModelChoiceFilter(field_name='ubicacion__sede', queryset=Sede.objects.all(), label='Sede')
    # la «sede del usuario»: como en Máquinas, la de la persona responsable
    sede_responsable = df.ModelChoiceFilter(field_name='responsable__sede', queryset=Sede.objects.all(),
                                            label='Sede del responsable')
    sin_verificar = si_no('Sin verificar en más de 1 año', method='filtra_sin_verificar')
    garantia = df.ChoiceFilter(choices=GARANTIA, label='Garantía', method='filtra_garantia')
    responsable = oculto('responsable', 'Responsable')
    conectado_a = oculto('conectado_a', 'Conectado a')
    ubicacion = oculto('ubicacion', 'Ubicación')
    modelo = oculto('modelo', 'Modelo')

    class Meta:
        model = Periferico
        fields = ['q', 'tipo', 'estado', 'sin_responsable', 'departamento', 'proveedor', 'sede', 'sede_responsable',
                  'sin_verificar', 'garantia', 'etiquetas', 'responsable', 'conectado_a', 'ubicacion', 'modelo']

    def filtra_sin_verificar(self, queryset, nombre, valor):
        if valor is None:
            return queryset
        return queryset.filter(sin_verificar()) if valor else queryset.exclude(sin_verificar())

    def filtra_garantia(self, queryset, nombre, valores):
        return por_garantia(queryset, valores)
