import re

import django_filters as df
from django.db.models import CharField, F, Func, Q, Value
from django.db.models.functions import Cast, Replace

from aplicaciones.models import Aplicacion, Despliegue
from certificados.models import Certificado
from maquinas.filtros import trozo_en_tabla_de_macs
from maquinas.models import Maquina
from nucleo.fabricantes import condicion_fabricante
from escaner.huellas_web import GESTION, SIN_CLASIFICAR
from nucleo.filtros import FiltroBase, alguna, oculto, si_no
from red.models import DireccionIP, PuertoAbierto, Segmento

from . import encontradas
from .models import CATEGORIAS_WEB, DETECTADOS, EquipoDescubierto, PerfilAcceso, WebEncontrada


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


# la categoría (escaner/huellas_web.py): «Sin clasificar» también son las que aún no se han clasificado
CATEGORIAS = [(c, t) for c, t in CATEGORIAS_WEB]
# cómo va su gestión remota: asociada a su máquina (por el escáner o por una persona) o sin asociar
GESTIONES = [('asociada', 'Asociada a su máquina'), ('automatica', 'Asociada por el escáner'),
             ('redfish', 'Asociada por su Redfish'), ('confirmada', 'Confirmada por una persona'),
             ('sin_asociar', 'Sin asociar')]
# cómo va su lectura por Redfish (GestionRedfish): sin perfil, por confirmar (o con un certificado que ha cambiado),
# confirmada y aún sin leer, leída bien o con error
REDFISH = [('sin_perfil', 'Sin perfil'), ('por_confirmar', 'Destino por confirmar'), ('sin_leer', 'Aún sin leer'),
           ('leida', 'Leída bien'), ('con_error', 'Con error')]
CONDICIONES_REDFISH = {
    'sin_perfil': Q(categoria=GESTION, redfish__isnull=True),
    'por_confirmar': Q(redfish__isnull=False) & (Q(redfish__destino_confirmado='') | ~Q(redfish__huella_vista='')),
    'sin_leer': (Q(redfish__isnull=False) & ~Q(redfish__destino_confirmado='') & Q(redfish__huella_vista='')
                 & Q(redfish__ultima__isnull=True)),
    'leida': Q(redfish__ultima_buena__isnull=False, redfish__error=''),
    'con_error': Q(redfish__isnull=False) & ~Q(redfish__error=''),
}


def _productos():
    """Los productos que hay (los del desplegable), en orden."""
    return [(p, p) for p in WebEncontrada.objects.exclude(producto='').order_by('producto')
            .values_list('producto', flat=True).distinct()]


class WebEncontradaFiltro(FiltroBase):
    # lo leído, el nombre con el que se ha leído y los nombres de su IP y de su máquina; la IP (por el principio), en
    # busca_palabra
    BUSCAR_EN = ('titulo', 'url', 'host', 'servidor', 'redirige_a', 'producto', 'puerto__ip__nombre_dns',
                 'puerto__ip__maquina__nombre', 'maquina_gestionada__nombre')
    # los de la tarjeta «Relacionado» de un puerto abierto, un certificado, una aplicación, un despliegue y la máquina
    # que gestiona (su gestión remota)
    OCULTOS = {'puerto': PuertoAbierto, 'certificado': Certificado, 'aplicacion': Aplicacion,
               'despliegue': Despliegue, 'maquina_gestionada': Maquina}

    # la situación (encontradas.Situacion): sin filtros, la lista abre las que hay que revisar
    estado = df.ChoiceFilter(label='Estado', choices=encontradas.Situacion.choices, method='filtra_estado',
                             empty_label='Todas')
    maquina = df.ModelChoiceFilter(field_name='puerto__ip__maquina', label='Máquina', queryset=_con_webs(),
                                   empty_label='Todas')
    codigo = df.ChoiceFilter(label='Código HTTP', choices=CODIGOS, method='filtra_codigo', empty_label='Todos')
    categoria = df.ChoiceFilter(label='Categoría', choices=CATEGORIAS, method='filtra_categoria', empty_label='Todas')
    producto = df.ChoiceFilter(label='Producto', choices=_productos, empty_label='Todos')
    gestion = df.ChoiceFilter(label='Gestión remota', choices=GESTIONES, method='filtra_gestion', empty_label='Todas')
    redfish = df.ChoiceFilter(label='Redfish', choices=REDFISH, method='filtra_redfish', empty_label='Todas')
    cifrado_debil = si_no('Cifrado débil', method='filtra_cifrado')
    puerto = oculto('puerto', 'Puerto')
    certificado = oculto('certificado', 'Certificado')
    aplicacion = oculto('aplicacion', 'Aplicación')
    despliegue = oculto('despliegue', 'Despliegue')
    maquina_gestionada = oculto('maquina_gestionada', 'Gestiona a')

    class Meta:
        model = WebEncontrada
        fields = ['q', 'estado', 'maquina', 'codigo', 'categoria', 'producto', 'gestion', 'redfish', 'cifrado_debil',
                  'puerto', 'certificado', 'aplicacion', 'despliegue', 'maquina_gestionada']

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

    def filtra_categoria(self, queryset, nombre, valores):
        """Las de esas categorías; «Sin clasificar», también las que aún no se han clasificado."""
        valores = list(valores)
        if SIN_CLASIFICAR in valores:
            valores.append('')
        return queryset.filter(categoria__in=valores) if valores else queryset

    def filtra_gestion(self, queryset, nombre, valores):
        """Las gestiones remotas asociadas a su máquina (de una forma u otra) o sin asociar."""
        condiciones = {'asociada': Q(maquina_gestionada__isnull=False), 'automatica': Q(gestion='automatica'),
                       'redfish': Q(gestion='redfish'), 'confirmada': Q(gestion='confirmada'),
                       'sin_asociar': Q(categoria=GESTION, maquina_gestionada__isnull=True)}
        return alguna(queryset, (condiciones[v] for v in valores if v in condiciones))

    def filtra_redfish(self, queryset, nombre, valores):
        """Cómo va su lectura por Redfish (CONDICIONES_REDFISH)."""
        return alguna(queryset, (CONDICIONES_REDFISH[v] for v in valores if v in CONDICIONES_REDFISH))

    def filtra_cifrado(self, queryset, nombre, valor):
        if valor is None:
            return queryset
        return queryset.exclude(cifrado_debil='') if valor else queryset.filter(cifrado_debil='')

    def filtra_codigo(self, queryset, nombre, valores):
        """Las de esas familias de códigos (uno o varios), como la columna."""
        familias = {'2xx': 200, '3xx': 300, '4xx': 400, '5xx': 500}
        condiciones = [Q(codigo__gte=familias[v], codigo__lt=familias[v] + 100) for v in valores if v in familias]
        if 'ninguno' in valores:
            condiciones.append(Q(codigo__isnull=True))
        return alguna(queryset, condiciones)
