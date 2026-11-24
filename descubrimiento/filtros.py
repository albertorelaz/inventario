import re

import django_filters as df
from django.db.models import CharField, F, Func, Q, Value
from django.db.models.functions import Cast, Replace

from maquinas.models import Maquina
from nucleo.campos import RE_NO_HEX
from nucleo.filtros import FiltroBase, oculto
from red.models import DireccionIP, Segmento

from .models import DETECTADOS, EquipoDescubierto, PerfilAcceso


class PerfilAccesoFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'usuario')

    class Meta:
        model = PerfilAcceso
        fields = ['q', 'tipo']


def _han_visto_algo():
    """Las máquinas de cuyas tablas sale algún equipo descubierto (los switches y routers): las del desplegable."""
    return Maquina.objects.filter(pk__in=EquipoDescubierto.objects.exclude(visto_por=None).values('visto_por'))


class EquipoDescubiertoFiltro(FiltroBase):
    # la máquina con la que se revisó y la IP, desde la tarjeta «Relacionado» de sus fichas
    OCULTOS = {'maquina': Maquina, 'ip': DireccionIP}

    segmento = df.ModelChoiceFilter(queryset=Segmento.objects.all(), method='filtra_segmento', label='Segmento')
    visto_por = df.ModelChoiceFilter(queryset=_han_visto_algo(), label='Visto por')
    maquina = oculto('maquina', 'Máquina')
    ip = oculto('ip', 'IP')

    class Meta:
        model = EquipoDescubierto
        fields = ['q', 'estado', 'fuente', 'segmento', 'visto_por', 'maquina', 'ip']

    def buscar(self, queryset, nombre, valor):
        """Por lo detectado, por la MAC (escrita de cualquier forma) o por el principio de su IP."""
        valor = (valor or '').strip()
        if not valor:
            return queryset
        condicion = Q()
        for campo in DETECTADOS:
            condicion |= Q(**{f'{campo}__unaccent__icontains': valor})
        condicion |= Q(texto_ip__startswith=valor)
        if re.fullmatch(r'[0-9a-fA-F:.\-\s]+', valor):
            condicion |= Q(texto_mac__contains=RE_NO_HEX.sub('', valor.lower()))
        return (queryset.annotate(texto_ip=Func(F('ip__direccion'), function='host', output_field=CharField()),
                                  texto_mac=Replace(Cast('mac', CharField()), Value(':'), Value('')))
                .filter(condicion))

    def filtra_segmento(self, queryset, nombre, segmento):
        if not segmento:
            return queryset
        return queryset.filter(ip__direccion__en_red=segmento.red, ip__vrf_id=segmento.vrf_id)
