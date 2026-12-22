import re

import django_filters as df
from django.db.models import CharField, F, Func, Q, Value
from django.db.models.functions import Cast, Replace

from aplicaciones.models import Aplicacion, Despliegue
from certificados.models import Certificado
from maquinas.filtros import trozo_en_tabla_de_macs
from maquinas.models import Maquina
from nucleo.fabricantes import condicion_fabricante
from nucleo.filtros import FiltroBase, alguna, oculto
from red.models import DireccionIP, PuertoAbierto, Segmento

from . import encontradas
from .models import DETECTADOS, EquipoDescubierto, PerfilAcceso, WebEncontrada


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


# ---------------------------------------------------------------------------------------------- apps encontradas
# el código HTTP de la última respuesta, por familias; o ninguno (nunca ha respondido como web)
CODIGOS = [('2xx', '2xx: responde bien'), ('3xx', '3xx: redirige'), ('4xx', '4xx: pide entrar o no está'),
           ('5xx', '5xx: error del servidor'), ('ninguno', 'Sin respuesta')]


def _con_webs():
    """Las máquinas con alguna app encontrada en sus IPs: las del desplegable."""
    return Maquina.objects.filter(pk__in=WebEncontrada.objects.values('puerto__ip__maquina'))


class WebEncontradaFiltro(FiltroBase):
    # lo leído, el nombre con el que se ha leído y los nombres de su IP y de su máquina; la IP (por el principio), en
    # busca_palabra
    BUSCAR_EN = ('titulo', 'url', 'host', 'servidor', 'redirige_a', 'puerto__ip__nombre_dns',
                 'puerto__ip__maquina__nombre')
    # los de la tarjeta «Relacionado» de un puerto abierto, un certificado, una aplicación y un despliegue
    OCULTOS = {'puerto': PuertoAbierto, 'certificado': Certificado, 'aplicacion': Aplicacion,
               'despliegue': Despliegue}

    # la situación (encontradas.Situacion): sin filtros, la lista abre las que hay que revisar
    estado = df.ChoiceFilter(label='Estado', choices=encontradas.Situacion.choices, method='filtra_estado',
                             empty_label='Todas')
    maquina = df.ModelChoiceFilter(field_name='puerto__ip__maquina', label='Máquina', queryset=_con_webs(),
                                   empty_label='Todas')
    codigo = df.ChoiceFilter(label='Código HTTP', choices=CODIGOS, method='filtra_codigo', empty_label='Todos')
    puerto = oculto('puerto', 'Puerto')
    certificado = oculto('certificado', 'Certificado')
    aplicacion = oculto('aplicacion', 'Aplicación')
    despliegue = oculto('despliegue', 'Despliegue')

    class Meta:
        model = WebEncontrada
        fields = ['q', 'estado', 'maquina', 'codigo', 'puerto', 'certificado', 'aplicacion', 'despliegue']

    @classmethod
    def busca_palabra(cls, palabra):
        return super().busca_palabra(palabra) | Q(texto_ip__startswith=palabra)

    @classmethod
    def prepara_busqueda(cls, queryset):
        return queryset.annotate(texto_ip=Func(F('puerto__ip__direccion'), function='host', output_field=CharField()))

    def filter_queryset(self, queryset):
        """Los filtros en su orden, menos el estado, que va el último: así si ya están en el inventario se calcula
        solo de las filas que dejan los demás (encontradas.con_situacion)."""
        datos = self.form.cleaned_data
        for nombre in [*(n for n in datos if n != 'estado'), *(['estado'] if 'estado' in datos else [])]:
            queryset = self.filters[nombre].filter(queryset, datos[nombre])
        return queryset

    def filtra_estado(self, queryset, nombre, situaciones):
        return encontradas.filtra(queryset, situaciones, encontradas.indice(self.request))

    def filtra_codigo(self, queryset, nombre, valores):
        """Las de esas familias de códigos (uno o varios), como la columna."""
        familias = {'2xx': 200, '3xx': 300, '4xx': 400, '5xx': 500}
        condiciones = [Q(codigo__gte=familias[v], codigo__lt=familias[v] + 100) for v in valores if v in familias]
        if 'ninguno' in valores:
            condiciones.append(Q(codigo__isnull=True))
        return alguna(queryset, condiciones)
