import re

import django_filters as df
from django import forms
from django.contrib.postgres.aggregates import ArrayAgg
from django.http import QueryDict
from django.db.models import CharField, Exists, F, Func, OuterRef, Q, Value
from django.db.models.functions import Cast, Collate, Replace

from aplicaciones.models import Software
from descubrimiento.models import PerfilAcceso
from nucleo.campos import RE_NO_HEX
from nucleo.fabricantes import condicion_fabricante
from nucleo.filtros import FiltroBase, ids_de, oculto, si_no
from nucleo.models import Proveedor
from personas.models import Contacto, GrupoContactos
from red.models import DireccionIP
from ubicaciones.models import Sede

from .models import (MAC, Acceso, CategoriaMaquina, Cluster, EstadoMaquina, Fabricante, Garantia, Maquina, Modelo,
                     SistemaOperativo, TipoCategoria, TipoMaquina, filtra_garantia)

# un trozo de MAC escrito de cualquier forma: «02:00:5e», «02-00-5E», «0200.5e01»
RE_TROZO_MAC = r'[0-9a-fA-F:.\-\s]+'
# un trozo de IP, por el principio: cifras con algún punto («10.0.1») o una IPv6 (con «:»)
RE_TROZO_IP = re.compile(r'[0-9.]*\.[0-9.]*|[0-9a-fA-F:]*:[0-9a-fA-F:]*')
# al buscar una máquina por un trozo de su MAC, al menos estas cifras y con un separador o, sin él,
# MIN_CIFRAS_MAC_SOLAS: si no, una palabra corta («100», «2024», «cafe») encontraría las máquinas con eso en cualquier
# sitio de su MAC
MIN_CIFRAS_MAC, MIN_CIFRAS_MAC_SOLAS = 4, 6


def trozo_de_mac_buscado(palabra):
    """Las cifras de la MAC que se busca con esta palabra, o None si no lo parece (ver MIN_CIFRAS_MAC)."""
    if not re.fullmatch(RE_TROZO_MAC, palabra):
        return None
    cifras = RE_NO_HEX.sub('', palabra.lower())
    separada = any(s in palabra for s in ':-.')
    return cifras if len(cifras) >= (MIN_CIFRAS_MAC if separada else MIN_CIFRAS_MAC_SOLAS) else None


def trozo_en_tabla_de_macs(palabra):
    """Lo mismo en una tabla de MACs (la de MACs, la de MACs vistas, los equipos descubiertos), donde la MAC es lo
    suyo: con MIN_CIFRAS_MAC basta, también sin separadores («dd01»), pero con menos («1f», «a») no se busca en la
    MAC (estaría en cualquiera)."""
    if not re.fullmatch(RE_TROZO_MAC, palabra):
        return None
    cifras = RE_NO_HEX.sub('', palabra.lower())
    return cifras if len(cifras) >= MIN_CIFRAS_MAC else None


# un IMEI escrito a trozos, con espacios, guiones o puntos («35 123456 789012 3», «123.456»): sus cifras, si son estas
# o más (se guarda solo con cifras)
MIN_CIFRAS_IMEI = 4


def cifras_de_imei(palabra):
    cifras = re.sub(r'[\s.\-]', '', palabra)
    return cifras if len(cifras) >= MIN_CIFRAS_IMEI and cifras.isascii() and cifras.isdigit() else None


def _sus_macs():
    """Las MACs de la máquina de fuera (OuterRef), con la dirección como texto sin separadores («texto_mac»)."""
    return (MAC.objects.annotate(texto_mac=Replace(Cast('direccion', CharField()), Value(':'), Value('')))
            .filter(maquina=OuterRef('pk')))


def con_mac_del_fabricante(palabra):
    """Las máquinas con una MAC de un fabricante en cuyo nombre (el de la lista de prefijos del IEEE) está la palabra:
    «globex» encuentra todas las de sus prefijos (nucleo.fabricantes.prefijos_de). Un Exists, en la misma consulta;
    None si la palabra no es de ningún fabricante (o es corta o de demasiados)."""
    condicion = condicion_fabricante(palabra, 'texto_mac')
    return None if condicion is None else Exists(_sus_macs().filter(condicion))


# el filtro Estado de la lista de máquinas: vacío, sin las retiradas; «Todas», también ellas
ESTADOS = (*EstadoMaquina.choices, ('todas', 'Todas'))


class MaquinaFiltro(FiltroBase):
    # también su sistema (y su versión), su responsable, su modelo, su fabricante, su categoría, su proveedor, su
    # departamento, dónde está (la sede, la ruta de su ubicación y la sede de esa ubicación), su clúster y su anfitrión
    # (una fila de cada uno: no repiten máquinas); sus etiquetas (en una subconsulta); sus IPs y sus MACs, en
    # busca_palabra. Los comentarios no: son texto largo
    BUSCAR_EN = ('nombre', 'descripcion', 'num_serie', 'num_inventario', 'imei', 'imei_2', 'usuario_admin',
                 'sistema_operativo__nombre', 'sistema_operativo__version', 'responsable__login', 'responsable__codigo',
                 'responsable__correo', 'responsable__nombre', 'modelo__nombre', 'modelo__part_number',
                 'modelo__fabricante__nombre', 'categoria__nombre', 'proveedor__nombre', 'departamento__nombre',
                 'sede__nombre', 'ubicacion__ruta', 'ubicacion__sede__nombre', 'cluster__nombre', 'host__nombre',
                 'etiquetas__nombre')
    # los anfitriones: el nombre, solo entre las máquinas que lo son (pocas)
    SOLO_APUNTADAS = ('host',)
    # por un objeto concreto, sin desplegable (los enlaces de otras fichas: «Relacionado», la pestaña de la persona)
    OCULTOS = {'host': Maquina, 'responsable': Contacto, 'software': Software, 'perfil_de_acceso': PerfilAcceso}
    # los que pasan al botón «Añadir» como valor inicial
    INICIALES = ('tipo', 'tipo_categoria', 'categoria', 'cluster', 'host', 'sede', 'ubicacion', 'modelo',
                 'sistema_operativo', 'responsable', 'departamento', 'sede_responsable', 'proveedor', 'garantia',
                 'perfil_de_acceso')

    # la Sede filtra por la calculada (la de su anfitrión o su ubicación si no tiene): da el valor inicial de «Añadir»,
    # pero al importar desde la lista filtrada no fija la columna Sede (copiaría la calculada en la suya)
    NO_FIJAN = ('sede',)

    OCULTOS_TEXTO = ('categoria_nombre',)
    # desde la lista de una categoría (el menú: ?categoria_nombre=Portátil), al importar, la Categoría va fija
    FIJOS_DE_TEXTO = {'categoria_nombre': 'categoria'}

    # por defecto, sin las retiradas: con los años llenarían la lista; el enlace de la tarjeta «Relacionado» de otra
    # ficha las cuenta todas y abre la lista con «Todas» (Maquina.LISTA_COMPLETA)
    estado = df.ChoiceFilter(label='Estado', choices=ESTADOS, empty_label='Sin las retiradas', method='filtra_estado')
    # el de su categoría: de usuario, servidor, comunicaciones y seguridad o dispositivo (se calcula)
    tipo_categoria = df.ChoiceFilter(field_name='categoria__tipo', label='Tipo', choices=TipoCategoria.choices,
                                     empty_label='Todos')
    # la sede calculada (Maquina.objects.con_sede()): la suya o, si está vacía, la de su ubicación, la de su anfitrión
    # o la de la ubicación de su anfitrión (las virtuales salen en la sede de su anfitrión)
    sede = df.ModelChoiceFilter(label='Sede', queryset=Sede.objects.all(), method='filtra_sede')
    tipo = df.ChoiceFilter(label='Física o virtual', choices=TipoMaquina.choices, empty_label='Todas')
    sin_ip = si_no('Sin IP principal', field_name='ip_principal', lookup_expr='isnull')
    sin_responsable = si_no('Sin responsable', field_name='responsable', lookup_expr='isnull')
    # dónde trabaja su responsable (la sede de la persona), aunque la máquina esté en otra
    sede_responsable = df.ModelChoiceFilter(field_name='responsable__sede', label='Sede del usuario',
                                            queryset=Sede.objects.all())
    # quién la vendió o la mantiene (también el «Relacionado» de la ficha de un proveedor: ?proveedor=<pk>)
    proveedor = df.ModelChoiceFilter(label='Proveedor', queryset=Proveedor.objects.all(), empty_label='Todos')
    # pronto: un fin de garantía entre hoy y hoy + los días de aviso de Ajustes (lo enlaza el Inicio)
    garantia = df.ChoiceFilter(label='Garantía', choices=Garantia.choices, empty_label='Todas',
                               method='filtra_garantia')
    # de uso compartido: el grupo de personas (con su ruta; también el «Relacionado» de la ficha de un grupo)
    departamento = df.ModelChoiceFilter(label='Departamento', queryset=GrupoContactos.objects.all(),
                                        empty_label='Todos')
    # el de su modelo (en el desplegable, los fabricantes que tienen algún modelo; en la lista de una categoría, los
    # de sus máquinas: _modelos_y_sistemas)
    fabricante = df.ModelChoiceFilter(field_name='modelo__fabricante', label='Fabricante', empty_label='Todos',
                                      queryset=Fabricante.objects.filter(
                                          Exists(Modelo.objects.filter(fabricante=OuterRef('pk')))))
    # el modelo y el sistema operativo (o el firmware: «FortiOS 7.4.11»), del catálogo: en el desplegable, los que
    # tiene alguna máquina (en la lista de una categoría, alguna suya) y, con fabricantes marcados, solo los de las
    # suyas (_modelos_y_sistemas); «Sin modelo» y «Sin sistema operativo» (en las listas de red, «Sin firmware»:
    # SIN_NINGUNO), las que no tienen, también junto con otros. También el «Relacionado» de sus fichas
    modelo = df.ModelChoiceFilter(label='Modelo', empty_label='Todos', null_label='Sin modelo',
                                  queryset=Modelo.objects.all())
    sistema_operativo = df.ModelChoiceFilter(label='Sistema operativo / firmware', empty_label='Todos',
                                             null_label='Sin sistema operativo',
                                             queryset=SistemaOperativo.objects.all())
    host = oculto('host', 'Alojada en')
    # la pestaña Máquinas y el «Relacionado» de la ficha de una persona y de un grupo de personas
    responsable = oculto('responsable', 'Responsable')
    # el «Relacionado» de la ficha de un software (las máquinas que lo tienen instalado)
    software = oculto('software', 'Software')
    # el «Relacionado» de la ficha de un perfil de acceso
    perfil_de_acceso = oculto('perfil_de_acceso', 'Perfil de acceso')
    # lo usa el menú (una opción por categoría): por nombre, para no depender de identificadores
    categoria_nombre = df.CharFilter(field_name='categoria__nombre', lookup_expr='iexact', label='Categoría',
                                     widget=forms.HiddenInput)

    class Meta:
        model = Maquina
        # los visibles en su orden; detrás, los ocultos
        fields = ['q', 'tipo_categoria', 'tipo', 'estado', 'categoria', 'fabricante', 'modelo', 'sistema_operativo',
                  'sede', 'sede_responsable', 'sin_responsable', 'departamento', 'proveedor', 'criticidad', 'garantia',
                  'cluster', 'etiquetas', 'sin_ip', 'ubicacion', 'host', 'responsable', 'software', 'perfil_de_acceso',
                  'categoria_nombre']

    def __init__(self, data=None, *args, **kwargs):
        # sin nada en la dirección también filtra (sin datos, django-filter no llama a filter_queryset)
        super().__init__(QueryDict() if data is None else data, *args, **kwargs)
        self._modelos_y_sistemas()

    def _modelos_y_sistemas(self):
        """Los desplegables Fabricante, Modelo y Sistema operativo / firmware de la lista de una categoría (la del
        menú), solo con lo de sus máquinas, y los dos últimos en todas: los que tiene alguna máquina (también retirada,
        como cuenta su «Relacionado») y los marcados, cada uno con los fabricantes de los modelos de sus máquinas
        (data-de): con fabricantes marcados, la página enseña solo los suyos (DesplegableVarios.depende_de). El
        modelo, con su fabricante delante («Fortinet FortiGate 60F»); el sistema, con su versión («FortiOS 7.4.11») y
        en orden por ella (7.4.8 antes que 7.4.11: ORDEN_NATURAL). Cada uno se lee en una consulta al pintar el panel
        (no al repintar la tabla con htmx ni al exportar). La categoría de la lista no cambia sin volver a pintarlo (es
        la de la opción del menú); con los filtros Categoría y Física o virtual, que repintan solo la tabla, sí: esos
        no los acotan."""
        from conexiones.models import ORDEN_NATURAL

        from .tablas import de_la_lista, texto_sistema
        categoria, _ = de_la_lista(self.data)
        suyas = Maquina.objects.filter(categoria=categoria) if categoria is not None else Maquina.objects.all()
        if categoria is not None:
            fabricante = self.filters['fabricante'].field
            fabricante.queryset = Fabricante.objects.filter(Q(Exists(suyas.filter(modelo__fabricante=OuterRef('pk'))))
                                                            | Q(pk__in=ids_de(self.data, 'fabricante')))
        modelo = self.filters['modelo'].field
        modelo.widget.depende_de('fabricante', de=lambda m: [m.fabricante_id], todas=True)
        modelo.queryset = (Modelo.objects.select_related('fabricante')
                           .filter(Q(Exists(suyas.filter(modelo=OuterRef('pk'))))
                                   | Q(pk__in=ids_de(self.data, 'modelo'))))
        sistema = self.filters['sistema_operativo'].field
        sistema.widget.depende_de('fabricante', de=lambda so: so.fabricantes or (), todas=True)
        de_la_categoria = Q(maquinas__categoria=categoria) if categoria is not None else Q()
        sistema.queryset = (SistemaOperativo.objects
                            .filter(Q(Exists(suyas.filter(sistema_operativo=OuterRef('pk'))))
                                    | Q(pk__in=ids_de(self.data, 'sistema_operativo')))
                            .annotate(fabricantes=ArrayAgg('maquinas__modelo__fabricante', distinct=True,
                                                           filter=Q(maquinas__modelo__isnull=False) & de_la_categoria))
                            .order_by(Collate('nombre', ORDEN_NATURAL), Collate('version', ORDEN_NATURAL), 'pk'))
        sistema.label_from_instance = texto_sistema
        # en la de una categoría de red, su firmware
        if categoria is not None and categoria.tipo == TipoCategoria.RED:
            sistema.null_label = 'Sin firmware'

    def filter_queryset(self, queryset):
        if not self.form.cleaned_data.get('estado'):
            queryset = queryset.exclude(Maquina.RETIRADOS)
        return super().filter_queryset(queryset)

    @classmethod
    def busca_palabra(cls, palabra):
        """Lo de BUSCAR_EN, sus IMEI escritos a trozos (cifras_de_imei), sus IPs (por el principio: «10.0.1») y sus
        MACs (un trozo, escrito como sea, o el nombre de su fabricante: con_mac_del_fabricante). Las IPs y las MACs,
        con Exists: una máquina con varias no sale repetida y no hace falta distinct()."""
        condicion = super().busca_palabra(palabra)
        imei = cifras_de_imei(palabra)
        if imei:
            condicion |= Q(imei__contains=imei) | Q(imei_2__contains=imei)
        if RE_TROZO_IP.fullmatch(palabra):
            texto_ip = Func(F('direccion'), function='host', output_field=CharField())
            ips = DireccionIP.objects.annotate(texto_ip=texto_ip).filter(maquina=OuterRef('pk'),
                                                                         texto_ip__startswith=palabra)
            condicion |= Exists(ips)
        cifras = trozo_de_mac_buscado(palabra)
        if cifras:
            condicion |= Exists(_sus_macs().filter(texto_mac__contains=cifras))
        de_fabricante = con_mac_del_fabricante(palabra)
        if de_fabricante is not None:
            condicion |= de_fabricante
        return condicion

    def filtra_estado(self, queryset, nombre, estados):
        # las de esos estados (también la retirada, si está marcada); con «Todas», todas
        return queryset if 'todas' in estados else queryset.filter(estado__in=estados)

    def filtra_garantia(self, queryset, nombre, valores):
        return filtra_garantia(queryset, valores)

    def filtra_sede(self, queryset, nombre, sedes):
        return queryset.con_sede().filter(sede_calculada__in=[s.pk for s in sedes])


class MACFiltro(FiltroBase):
    # y la MAC (un trozo, escrito como sea) o el nombre de su fabricante, en busca_palabra
    BUSCAR_EN = ('descripcion', 'maquina__nombre')
    APARTE = ('maquina',)
    OCULTOS = {'maquina': Maquina}
    INICIALES = ('maquina',)

    sin_maquina = si_no('Sin máquina', field_name='maquina', lookup_expr='isnull')
    maquina = oculto('maquina', 'Máquina')

    class Meta:
        model = MAC
        fields = ['q', 'sin_maquina', 'maquina']

    @classmethod
    def palabras(cls, valor):
        # una MAC escrita con espacios («aa bb cc») se busca entera
        return [valor] if re.fullmatch(RE_TROZO_MAC, valor) else super().palabras(valor)

    @classmethod
    def busca_palabra(cls, palabra):
        condicion = super().busca_palabra(palabra)
        cifras = trozo_en_tabla_de_macs(palabra)
        if cifras:
            condicion |= Q(texto__contains=cifras)
        # o el nombre de su fabricante (nucleo.fabricantes.prefijos_de)
        de_fabricante = condicion_fabricante(palabra, 'texto')
        if de_fabricante is not None:
            condicion |= de_fabricante
        return condicion

    @classmethod
    def prepara_busqueda(cls, queryset):
        return queryset.annotate(texto=Replace(Cast('direccion', CharField()), Value(':'), Value('')))


class ClusterFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'etiquetas__nombre')
    OCULTOS = {'perfil_de_acceso': PerfilAcceso}
    INICIALES = ('perfil_de_acceso',)

    # el «Relacionado» de la ficha de un perfil de acceso
    perfil_de_acceso = oculto('perfil_de_acceso', 'Perfil de acceso')

    class Meta:
        model = Cluster
        fields = ['q', 'plataforma', 'estado', 'sede', 'etiquetas', 'perfil_de_acceso']


class CategoriaMaquinaFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'descripcion')

    se_presta = si_no('Se presta')

    class Meta:
        model = CategoriaMaquina
        fields = ['q', 'tipo', 'se_presta']


class FabricanteFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'textos')

    class Meta:
        model = Fabricante
        fields = ['q']


class SistemaOperativoFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'textos', 'version')
    INICIALES = ('familia', 'fabricante')

    class Meta:
        model = SistemaOperativo
        fields = ['q', 'familia', 'fabricante']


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
