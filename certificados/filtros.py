import django_filters as df
from django.db.models import CharField, F, Func, Q, Value

from aplicaciones.models import Aplicacion
from maquinas.models import Maquina
from nucleo.caducidad import filtra_situacion, situaciones
from nucleo.filtros import FiltroBase, oculto
from nucleo.models import Proveedor
from personas.models import Contacto

from .models import Certificado, OrigenCertificado


class CertificadoFiltro(FiltroBase):
    # dónde está la clave privada, no: no se busca por lo que lleva a un secreto
    BUSCAR_EN = ('nombre_comun', 'emisor', 'num_serie', 'huella', 'proveedor__nombre', 'contrato', 'comentarios',
                 'etiquetas__nombre')
    # los del «Relacionado» de una persona, una máquina, una aplicación o del certificado que renuevan (el del proveedor
    # es su desplegable)
    OCULTOS = {'responsable': Contacto, 'maquinas': Maquina, 'aplicaciones': Aplicacion, 'sustituye_a': Certificado}
    INICIALES = ('responsable', 'proveedor', 'sustituye_a')

    # las opciones, al pintar la página (no al cargar el módulo): su texto dice los días de aviso de ese momento
    situacion = df.ChoiceFilter(label='Estado', choices=lambda: situaciones(Certificado), method='por_situacion',
                                empty_label='Todos')
    responsable = oculto('responsable', 'Responsable')
    maquinas = oculto('maquinas', 'Instalado en')
    aplicaciones = oculto('aplicaciones', 'Lo usa')
    proveedor = df.ModelChoiceFilter(label='Proveedor', queryset=Proveedor.objects.all(), empty_label='Todos')
    # A mano o leído por el escáner
    origen = df.ChoiceFilter(label='Origen', choices=OrigenCertificado.choices, empty_label='Todos')
    sustituye_a = oculto('sustituye_a', 'Sustituye a')

    class Meta:
        model = Certificado
        fields = ['q', 'situacion', 'tipo', 'renovacion', 'origen', 'proveedor', 'etiquetas', 'responsable', 'maquinas',
                  'aplicaciones', 'sustituye_a']

    @classmethod
    def busca_palabra(cls, palabra):
        # también en los otros nombres (SAN), que son una lista; el nº de serie y la huella, escritos con «:»,
        # espacios o guiones o sin ellos (se guardan sin separadores; con espacios, el texto entero también se busca)
        return Q(sans__icontains=palabra) | super().busca_palabra(palabra) | Certificado.por_serie_o_huella(palabra)

    @classmethod
    def prepara_busqueda(cls, queryset):
        return queryset.annotate(sans=Func(F('otros_nombres'), Value(' '), function='array_to_string',
                                           output_field=CharField()))

    def por_situacion(self, queryset, nombre, valores):
        return filtra_situacion(queryset, valores, Certificado.CAMPO_BAJA)
