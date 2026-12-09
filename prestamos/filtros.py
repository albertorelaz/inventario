from datetime import timedelta

import django_filters as df
from django.db.models import Q
from django.http import QueryDict
from django.utils import timezone
from django.utils.functional import lazy

from maquinas.models import Maquina
from nucleo.caducidad import dias_aviso
from nucleo.filtros import FiltroBase, alguna, ids_de, oculto
from nucleo.models import Proveedor
from perifericos.models import Periferico
from personas.models import Contacto

from .lineas import cifras_buscadas, condicion_cifras
from .models import CONDICION_ESTADO, EstadoLinea, LineaMovil, Prestamo

ESTADOS = [('por_devolver', 'Por devolver (en curso o vencido)'), ('en_curso', 'En curso'), ('vencido', 'Vencido'),
           ('devuelto', 'Devuelto')]


class PrestamoFiltro(FiltroBase):
    # lo prestado: la máquina (su nombre, sus números de serie y de inventario, sus IMEI y el número y el ICCID de sus
    # líneas móviles: en una subconsulta, no repiten préstamos) o el periférico (sus números y su modelo)
    BUSCAR_EN = ('maquina__nombre', 'maquina__num_serie', 'maquina__num_inventario', 'maquina__imei', 'maquina__imei_2',
                 'maquina__lineas_moviles__numero', 'maquina__lineas_moviles__iccid', 'periferico__num_inventario',
                 'periferico__num_serie', 'periferico__modelo__nombre', 'persona__nombre', 'persona__login',
                 'persona__codigo', 'persona__correo', 'notas')
    # los de la tarjeta «Relacionado» de una máquina, un periférico o una persona; con ellos, «Añadir» ya trae lo suyo
    OCULTOS = {'maquina': Maquina, 'periferico': Periferico, 'persona': Contacto}
    INICIALES = ('maquina', 'periferico', 'persona')

    estado = df.ChoiceFilter(label='Estado', choices=ESTADOS, method='por_estado', empty_label='Todos')
    maquina = oculto('maquina', 'Máquina')
    periferico = oculto('periferico', 'Periférico')
    persona = oculto('persona', 'Persona')

    class Meta:
        model = Prestamo
        fields = ['q', 'estado', 'maquina', 'periferico', 'persona']

    def por_estado(self, queryset, nombre, valores):
        """El estado calculado (Prestamo.estado), filtrado en la base sin leer las filas: los que están en alguno de los
        marcados."""
        return alguna(queryset, (CONDICION_ESTADO[v] for v in dict.fromkeys(valores) if v in CONDICION_ESTADO))


# el filtro Estado de las líneas: vacío, las que no están de baja
ESTADOS_LINEA = [*EstadoLinea.choices, ('todas', 'Todas')]


def _por_renovar():
    return f'Por renovar (fin de permanencia en {dias_aviso()} días o menos)'


# el texto se escribe al pintarlo: dice los días de aviso de ese momento (como nucleo.caducidad.situaciones)
_por_renovar_al_pintar = lazy(_por_renovar, str)


def _operadores(request):
    """Los proveedores que operan alguna línea y, si la lista viene filtrada por otros (el enlace de su «Relacionado»,
    aunque no tengan ninguna), también esos."""
    elegidos = ids_de(request.GET, 'operador') if request is not None else []
    condicion = Q(lineas_moviles__isnull=False)
    if elegidos:
        condicion |= Q(pk__in=elegidos)
    return Proveedor.objects.filter(condicion).distinct()


class LineaMovilFiltro(FiltroBase):
    # también el IMEI del dispositivo, el operador y sus etiquetas
    BUSCAR_EN = ('numero', 'iccid', 'extension', 'contrato', 'tarifa', 'persona__nombre', 'persona__login',
                 'dispositivo__nombre', 'dispositivo__imei', 'dispositivo__imei_2', 'operador__nombre',
                 'etiquetas__nombre')
    # los de la tarjeta «Relacionado» de una persona o de una máquina (el del operador es su desplegable); con ellos,
    # «Añadir» ya trae lo suyo
    OCULTOS = {'persona': Contacto, 'dispositivo': Maquina}
    INICIALES = ('persona', 'dispositivo', 'operador')
    # Permanencia tiene una sola opción («Por renovar»): un desplegable normal
    UNA_SOLA = ('situacion',)

    # por defecto, sin las de baja: con los años, llenarían la lista
    estado = df.ChoiceFilter(label='Estado', choices=ESTADOS_LINEA, method='por_estado',
                             empty_label='Sin las de baja')
    # las opciones, al pintar la página (no al cargar el módulo): su texto dice los días de aviso de ese momento
    situacion = df.ChoiceFilter(label='Permanencia', choices=lambda: [('renovar', _por_renovar_al_pintar())],
                                method='por_situacion', empty_label='Todas')
    operador = df.ModelChoiceFilter(label='Operador', queryset=_operadores, empty_label='Todos')
    persona = oculto('persona', 'Persona')
    dispositivo = oculto('dispositivo', 'Dispositivo')

    class Meta:
        model = LineaMovil
        fields = ['q', 'estado', 'situacion', 'tipo_sim', 'operador', 'etiquetas', 'persona', 'dispositivo']

    def __init__(self, data=None, *args, **kwargs):
        # sin nada en la dirección, también sin las de baja: un filtro sin datos no filtra nada (como ContactoFiltro)
        super().__init__(data if data is not None else QueryDict(), *args, **kwargs)

    @classmethod
    def palabras(cls, valor):
        # un número de teléfono o un ICCID con espacios se busca entero
        return [valor] if cifras_buscadas(valor) is not None else super().palabras(valor)

    @classmethod
    def busca_palabra(cls, palabra):
        """Lo de BUSCAR_EN y, si parece un número de teléfono o un ICCID (con espacios, guiones o con «+» o «00»
        delante), por sus cifras en el número y en el ICCID: se guardan sin espacios."""
        return condicion_cifras(palabra) | super().busca_palabra(palabra)

    def por_estado(self, queryset, nombre, valores):
        if 'todas' in valores:
            return queryset
        return queryset.filter(estado__in=valores)

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        # sin Estado (vacío), las que no están de baja: el método de un filtro no se llama con el valor vacío
        if not self.form.cleaned_data.get('estado'):
            queryset = queryset.exclude(LineaMovil.RETIRADOS)
        return queryset

    def por_situacion(self, queryset, nombre, valor):
        """«Por renovar»: las que no están de baja y cuyo fin de permanencia va de hoy a los días de aviso de Ajustes
        (LineaMovil.por_renovar)."""
        if valor != 'renovar':
            return queryset
        hoy = timezone.localdate()
        return queryset.exclude(LineaMovil.RETIRADOS).filter(
            fin_permanencia__gte=hoy, fin_permanencia__lte=hoy + timedelta(days=dias_aviso()))
