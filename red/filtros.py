import re

import django_filters as df
from django.db.models import CharField, F, Func, Q, Value
from django.db.models.functions import Cast, Replace
from django.utils import timezone

from aplicaciones.models import Aplicacion
from conexiones.campos import VLAN_MAXIMA, VLAN_MINIMA
from escaner.parametros import Plazos
from maquinas.filtros import trozo_de_mac_buscado
from maquinas.models import Maquina
from nucleo.fabricantes import condicion_fabricante
from nucleo.filtros import FiltroBase, alguna, entero, oculto, si_no

from .models import VRF, DireccionIP, PuertoAbierto, Rango, Segmento, actividades


class SegmentoFiltro(FiltroBase):
    # y la red (por el principio: «10.20.») y la VLAN (el número entero), en busca_palabra
    BUSCAR_EN = ('descripcion', 'etiquetas__nombre')
    escanear = si_no('Escanear')

    @classmethod
    def busca_palabra(cls, palabra):
        condicion = Q(texto__startswith=palabra) | super().busca_palabra(palabra)
        # solo un número corto de cifras de 0 a 9 («²» también es una cifra para isdigit, pero no para int)
        if re.fullmatch(r'[0-9]{1,4}', palabra) and VLAN_MINIMA <= int(palabra) <= VLAN_MAXIMA:
            condicion |= Q(vlan=int(palabra))
        return condicion

    @classmethod
    def prepara_busqueda(cls, queryset):
        return queryset.annotate(texto=Cast('red', CharField()))

    class Meta:
        model = Segmento
        fields = ['q', 'estado', 'vrf', 'escanear', 'sede', 'etiquetas']


class DireccionIPFiltro(FiltroBase):
    # también el nombre de su máquina (una sola por IP: no repite filas); la dirección (por el principio), la MAC vista
    # y la de su reserva DHCP (un trozo, escrito como sea) y el fabricante de la MAC vista, en busca_palabra
    BUSCAR_EN = ('nombre_dns', 'descripcion', 'reserva_nombre', 'maquina__nombre', 'etiquetas__nombre')
    # el nombre de su máquina, en la tabla de máquinas (aparte: hay más IPs que máquinas)
    APARTE = ('maquina',)
    OCULTOS = {'maquina': Maquina}
    INICIALES = ('maquina', 'vrf', 'estado')
    MENU_DE = {'segmento': Segmento}       # las IPs de un segmento marcan ese segmento en el menú

    segmento = df.ModelChoiceFilter(queryset=Segmento.objects.all(), method='filtra_segmento', label='Segmento')
    # las opciones dicen los días de Ajustes: se ponen al crear el filtro (__init__)
    actividad = df.ChoiceFilter(choices=[], method='filtra_actividad', label='Actividad')
    sin_maquina = si_no('Sin máquina', field_name='maquina', lookup_expr='isnull')
    maquina = oculto('maquina', 'Máquina')

    class Meta:
        model = DireccionIP
        fields = ['q', 'segmento', 'estado', 'actividad', 'vrf', 'sin_maquina', 'etiquetas', 'maquina']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.plazos = Plazos()
        filtro = self.filters['actividad']
        filtro.extra['choices'] = [(k, f'{v[0]} {v[2]}') for k, v in actividades(self.plazos).items()]
        filtro.__dict__.pop('_field', None)         # si ya se hubiera creado su campo, con las opciones de antes

    @classmethod
    def busca_palabra(cls, palabra):
        condicion = Q(texto__startswith=palabra) | super().busca_palabra(palabra)
        cifras = trozo_de_mac_buscado(palabra)
        if cifras:
            condicion |= Q(texto_mac_vista__contains=cifras) | Q(texto_reserva_mac__contains=cifras)
        # el fabricante de la MAC vista (nucleo.fabricantes.prefijos_de)
        de_fabricante = condicion_fabricante(palabra, 'texto_mac_vista')
        if de_fabricante is not None:
            condicion |= de_fabricante
        return condicion

    @classmethod
    def prepara_busqueda(cls, queryset):
        return queryset.annotate(
            texto=Func(F('direccion'), function='host', output_field=CharField()),
            texto_mac_vista=Replace(Cast('mac_vista', CharField()), Value(':'), Value('')),
            texto_reserva_mac=Replace(Cast('reserva_mac', CharField()), Value(':'), Value('')))

    def filtra_segmento(self, queryset, nombre, segmentos):
        """Las de dentro de alguno de esos segmentos (en su VRF)."""
        return alguna(queryset, (Q(direccion__en_red=s.red, vrf_id=s.vrf_id) for s in segmentos))

    def filtra_actividad(self, queryset, nombre, valores):
        """Las que respondieron hace poco, hace bastante o nunca / hace mucho (una o varias)."""
        ahora = timezone.now()
        reciente, vieja = ahora - self.plazos.reciente, ahora - self.plazos.candidata
        condiciones = {'reciente': Q(ultima_respuesta__gte=reciente),
                       'dudosa': Q(ultima_respuesta__lt=reciente, ultima_respuesta__gte=vieja),
                       'inactiva': Q(ultima_respuesta__isnull=True) | Q(ultima_respuesta__lt=vieja)}
        return alguna(queryset, (condiciones[v] for v in valores if v in condiciones))


class RangoFiltro(FiltroBase):
    # los que reparte una máquina: el «Relacionado» de su ficha lleva a ?servidor_dhcp=<id>
    OCULTOS = {'servidor_dhcp': Maquina}
    INICIALES = ('servidor_dhcp',)
    BUSCAR_EN = ('descripcion', 'servidor_dhcp__nombre')
    servidor_dhcp = oculto('servidor_dhcp', 'Servidor DHCP')

    class Meta:
        model = Rango
        fields = ['q', 'uso', 'vrf', 'servidor_dhcp']


class VRFFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'rd', 'descripcion')

    class Meta:
        model = VRF
        fields = ['q']


class PuertoAbiertoFiltro(FiltroBase):
    # la máquina se calcula (la de su IP): su pestaña en la ficha de la máquina lleva a ?maquina=<id>
    OCULTOS = {'ip': DireccionIP, 'maquina': Maquina, 'aplicacion': Aplicacion}
    INICIALES = ('ip',)
    BUSCAR_EN = ('servicio', 'servicio_visto', 'producto', 'descripcion', 'ip__maquina__nombre')
    ip = oculto('ip', 'IP')
    maquina = oculto('ip__maquina', 'Máquina')
    aplicacion = oculto('aplicacion', 'Aplicación')
    segmento = df.ModelChoiceFilter(queryset=Segmento.objects.all(), method='filtra_segmento', label='Segmento')
    # con tope de cifras (nucleo.filtros.entero), no el NumberFilter que pondría django-filter: «-1e1500000» tardaría
    # minutos en pasarse a int()
    puerto = entero(5, label='Puerto')
    # los de «Servicios expuestos»: con algún riesgo (escaner/identificacion.py)
    expuesto = si_no('Expuesto', method='filtra_expuesto')
    tls = si_no('Habla TLS')
    http = si_no('Habla HTTP')

    class Meta:
        model = PuertoAbierto
        fields = ['q', 'estado', 'segmento', 'puerto', 'riesgo', 'expuesto', 'tls', 'http', 'ip', 'maquina',
                  'aplicacion']

    def filtra_expuesto(self, queryset, nombre, valor):
        if valor is None:
            return queryset
        return queryset.exclude(riesgo='') if valor else queryset.filter(riesgo='')

    def filtra_segmento(self, queryset, nombre, segmentos):
        """Los de una IP de dentro de alguno de esos segmentos (en su VRF)."""
        return alguna(queryset, (Q(ip__direccion__en_red=s.red, ip__vrf_id=s.vrf_id) for s in segmentos))


class ServicioExpuestoFiltro(PuertoAbiertoFiltro):
    """Los de «Servicios expuestos» (red.vistas.ServiciosExpuestos): los de los puertos abiertos que tienen sentido en
    una lista que ya es la de los expuestos."""
    class Meta(PuertoAbiertoFiltro.Meta):
        fields = ['q', 'riesgo', 'estado', 'segmento', 'puerto', 'ip', 'maquina', 'aplicacion']
