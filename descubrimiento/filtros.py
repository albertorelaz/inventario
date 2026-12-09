import re

import django_filters as df
from django.db.models import CharField, F, Func, Q, Value
from django.db.models.functions import Cast, Replace

from maquinas.filtros import trozo_en_tabla_de_macs
from maquinas.models import Maquina
from nucleo.fabricantes import condicion_fabricante
from nucleo.filtros import FiltroBase, alguna, oculto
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
    # lo detectado; la IP (por el principio) y la MAC (escrita de cualquier forma, o el nombre de su fabricante), en
    # busca_palabra
    BUSCAR_EN = DETECTADOS
    # la máquina con la que se revisó y la IP, desde la tarjeta «Relacionado» de sus fichas
    OCULTOS = {'maquina': Maquina, 'ip': DireccionIP}

    segmento = df.ModelChoiceFilter(queryset=Segmento.objects.all(), method='filtra_segmento', label='Segmento')
    visto_por = df.ModelChoiceFilter(queryset=_han_visto_algo(), label='Visto por')
    maquina = oculto('maquina', 'Máquina')
    ip = oculto('ip', 'IP')

    class Meta:
        model = EquipoDescubierto
        fields = ['q', 'estado', 'fuente', 'segmento', 'visto_por', 'maquina', 'ip']

    @classmethod
    def palabras(cls, valor):
        # una MAC escrita con espacios («aa bb cc») se busca entera
        return [valor] if re.fullmatch(r'[0-9a-fA-F:.\-\s]+', valor) else super().palabras(valor)

    @classmethod
    def busca_palabra(cls, palabra):
        """Por lo detectado, por la MAC (escrita de cualquier forma, o el nombre de su fabricante) o por el principio de
        su IP."""
        condicion = super().busca_palabra(palabra) | Q(texto_ip__startswith=palabra)
        cifras = trozo_en_tabla_de_macs(palabra)
        if cifras:
            condicion |= Q(texto_mac__contains=cifras)
        # o el nombre del fabricante de la MAC (nucleo.fabricantes.prefijos_de)
        de_fabricante = condicion_fabricante(palabra, 'texto_mac')
        if de_fabricante is not None:
            condicion |= de_fabricante
        return condicion

    @classmethod
    def prepara_busqueda(cls, queryset):
        return queryset.annotate(texto_ip=Func(F('ip__direccion'), function='host', output_field=CharField()),
                                 texto_mac=Replace(Cast('mac', CharField()), Value(':'), Value('')))

    def filtra_segmento(self, queryset, nombre, segmentos):
        """Los de una IP dentro de alguno de esos segmentos (en su VRF)."""
        return alguna(queryset, (Q(ip__direccion__en_red=s.red, ip__vrf_id=s.vrf_id) for s in segmentos))
