import re

import django_filters as df
from django import forms
from django.db.models import CharField, Q, Value
from django.db.models.functions import Cast, Replace

from maquinas.filtros import trozo_en_tabla_de_macs
from maquinas.models import MAC, Maquina
from nucleo.campos import RE_NO_HEX
from nucleo.fabricantes import condicion_fabricante
from nucleo.filtros import MAX_CIFRAS_ID, FiltroBase, contiene, entero, oculto, si_no

from .campos import VLAN_MAXIMA, VLAN_MINIMA
from .models import Enlace, MacVista, ModoPuerto, PuertoRed


NO_SE_SABE = 'no_se_sabe'           # el valor del filtro de los puertos sin modo


def es_vlan(valor):
    # primero el rango: int() de un número enorme tarda (nucleo.filtros.entero)
    return VLAN_MINIMA <= valor <= VLAN_MAXIMA and valor == int(valor)


def campo_vlan():
    return entero(len(str(VLAN_MAXIMA)), method='filtra_vlan', label='VLAN',
                  widget=forms.NumberInput(attrs={'min': VLAN_MINIMA, 'max': VLAN_MAXIMA}))


class PuertoRedFiltro(FiltroBase):
    BUSCAR_EN = ('puerto', 'descripcion', 'maquina__nombre', 'comentarios')
    # el nombre de su máquina, solo entre las que tienen puertos (los switches: pocas)
    SOLO_APUNTADAS = ('maquina',)
    OCULTOS = {'maquina': Maquina}
    INICIALES = ('maquina',)

    maquina = oculto('maquina', 'Máquina')
    es_enlace = si_no('Es enlace', method='filtra_es_enlace')
    # el modo, y los que no lo tienen (el equipo no lo dice, o da un PVID que no es una VLAN): «No se sabe»
    modo = df.ChoiceFilter(label='Modo', choices=[*ModoPuerto.choices, (NO_SE_SABE, 'No se sabe')],
                           method='filtra_modo')
    vlan = campo_vlan()

    class Meta:
        model = PuertoRed
        fields = ['q', 'estado', 'es_enlace', 'modo', 'vlan', 'maquina']

    def filtra_es_enlace(self, queryset, nombre, valor):
        return queryset if valor is None else queryset.enlaces(valor)

    def filtra_modo(self, queryset, nombre, valores):
        if not valores:
            return queryset
        return queryset.filter(modo__in=['' if v == NO_SE_SABE else v for v in valores])

    def filtra_vlan(self, queryset, nombre, valor):
        """Los puertos por los que va esa VLAN: la de acceso o una de las permitidas del troncal."""
        if valor is None:
            return queryset
        if not es_vlan(valor):
            return queryset.none()          # no es una VLAN (y no cabría en la columna: daría un error)
        return queryset.filter(Q(vlan_acceso=int(valor)) | Q(vlans_permitidas__contains=[int(valor)]))


def con_mac_en_texto(queryset, campo='mac'):
    """Con la MAC como texto sin separadores («texto_mac»), para buscar un trozo: «dd:01», «DD-01», «dd01»."""
    return queryset.annotate(texto_mac=Replace(Cast(campo, CharField()), Value(':'), Value('')))


def trozo_de_mac(valor):
    """Las cifras de una MAC escrita como sea, o None si no parece un trozo de MAC."""
    valor = (valor or '').strip()
    return RE_NO_HEX.sub('', valor.lower()) if re.fullmatch(r'[0-9a-fA-F:.\-\s]+', valor) else None


class MacVistaFiltro(FiltroBase):
    # y la MAC (un trozo, escrito como sea, o el nombre de su fabricante) y la máquina dueña de la MAC, en busca_palabra
    BUSCAR_EN = ('switch__nombre', 'puerto__puerto', 'comentarios')
    # el nombre del switch, solo entre las máquinas que lo son (pocas)
    SOLO_APUNTADAS = ('switch',)
    OCULTOS = {'switch': Maquina, 'puerto': PuertoRed, 'maquina': Maquina}
    INICIALES = ('switch', 'puerto')

    switch = oculto('switch', 'Switch')
    puerto = oculto('puerto', 'Puerto')
    # la máquina calculada (la dueña de la MAC)
    maquina = entero(MAX_CIFRAS_ID, method='filtra_maquina', label='Máquina', widget=forms.HiddenInput)
    mac = df.CharFilter(method='filtra_mac', label='MAC',
                        widget=forms.TextInput(attrs={'placeholder': 'aa:bb:cc…', 'autocomplete': 'off'}))
    vlan = campo_vlan()
    sin_puerto = si_no('Sin puerto', field_name='puerto', lookup_expr='isnull')

    class Meta:
        model = MacVista
        fields = ['q', 'mac', 'vlan', 'origen', 'sin_puerto', 'switch', 'puerto', 'maquina']

    @classmethod
    def palabras(cls, valor):
        # una MAC escrita con espacios («aa bb cc») se busca entera
        return [valor] if trozo_de_mac(valor) else super().palabras(valor)

    @classmethod
    def busca_palabra(cls, palabra):
        de_maquinas = MAC.objects.filter(contiene('maquina__nombre', palabra)).values('direccion')
        condicion = super().busca_palabra(palabra) | Q(mac__in=de_maquinas)
        trozo = trozo_en_tabla_de_macs(palabra)
        if trozo:
            condicion |= Q(texto_mac__contains=trozo)
        # o el nombre de su fabricante (nucleo.fabricantes.prefijos_de)
        de_fabricante = condicion_fabricante(palabra, 'texto_mac')
        if de_fabricante is not None:
            condicion |= de_fabricante
        return condicion

    @classmethod
    def prepara_busqueda(cls, queryset):
        return con_mac_en_texto(queryset)

    def filtra_mac(self, queryset, nombre, valor):
        if not (valor or '').strip():
            return queryset
        trozo = trozo_de_mac(valor)
        return con_mac_en_texto(queryset).filter(texto_mac__contains=trozo) if trozo else queryset.none()

    def filtra_maquina(self, queryset, nombre, valor):
        if valor is None:
            return queryset
        return queryset.de_maquina(int(valor)) if valor == int(valor) else queryset.none()

    def filtra_vlan(self, queryset, nombre, valor):
        if valor is None:
            return queryset
        return queryset.filter(vlan=int(valor)) if es_vlan(valor) else queryset.none()


class EnlaceFiltro(FiltroBase):
    BUSCAR_EN = ('equipo_a__nombre', 'equipo_b__nombre', 'puerto_a__puerto', 'puerto_b__puerto', 'comentarios')
    OCULTOS = {'maquina': Maquina, 'equipo_a': Maquina, 'equipo_b': Maquina, 'puerto': PuertoRed,
               'puerto_a': PuertoRed, 'puerto_b': PuertoRed}
    INICIALES = ('equipo_a', 'equipo_b', 'puerto_a', 'puerto_b')

    # en cualquiera de los dos extremos
    maquina = entero(MAX_CIFRAS_ID, method='filtra_maquina', label='Máquina', widget=forms.HiddenInput)
    puerto = entero(MAX_CIFRAS_ID, method='filtra_puerto', label='Puerto', widget=forms.HiddenInput)
    # los de un lado (la tarjeta «Relacionado» de la máquina y del puerto)
    equipo_a = oculto('equipo_a', 'Equipo A')
    equipo_b = oculto('equipo_b', 'Equipo B')
    puerto_a = oculto('puerto_a', 'Puerto A')
    puerto_b = oculto('puerto_b', 'Puerto B')

    class Meta:
        model = Enlace
        fields = ['q', 'medio', 'origen', 'maquina', 'puerto', 'equipo_a', 'equipo_b', 'puerto_a', 'puerto_b']

    def filtra_maquina(self, queryset, nombre, valor):
        if valor is None:
            return queryset
        return queryset.de_maquina(int(valor)) if valor == int(valor) else queryset.none()

    def filtra_puerto(self, queryset, nombre, valor):
        if valor is None:
            return queryset
        return queryset.de_puerto(int(valor)) if valor == int(valor) else queryset.none()
