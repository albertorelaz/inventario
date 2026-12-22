"""
La lista de VLANs de un puerto (las permitidas en un troncal): en la base, un array de números de 1 a 4094; en la
página, en la plantilla y en el historial, con rangos («1-3,10»), como las enseña el comando snmp.
"""
import re

from django import forms
from django.core.exceptions import ValidationError
from django.db import models

from nucleo.campos import VariasOpcionesField

VLAN_MINIMA, VLAN_MAXIMA = 1, 4094
SEPARA = re.compile(r'[,;\s]+')
RANGO = re.compile(r'([0-9]+)(?:\s*-\s*([0-9]+))?')


def rangos(numeros):
    """[1, 2, 3, 10] -> '1-3,10'."""
    salida = []
    for n in sorted(set(numeros or ())):
        if salida and n == salida[-1][1] + 1:
            salida[-1][1] = n
        else:
            salida.append([n, n])
    return ','.join(str(a) if a == b else f'{a}-{b}' for a, b in salida)


def lee_rangos(texto):
    """'1-3, 10' -> [1, 2, 3, 10] (ordenadas y sin repetir). ValidationError si algo no es una VLAN."""
    numeros = set()
    # los rangos con espacios alrededor del guion («1 - 3») se juntan antes de separar por espacios
    for trozo in SEPARA.split(re.sub(r'\s*-\s*', '-', str(texto or '').strip())):
        if not trozo:
            continue
        encaje = RANGO.fullmatch(trozo)
        if not encaje:
            raise ValidationError('«%(trozo)s» no es una VLAN ni un rango de VLANs (por ejemplo 1-3,10).',
                                  code='invalid', params={'trozo': trozo})
        desde = int(encaje[1])
        hasta = int(encaje[2]) if encaje[2] else desde
        if desde > hasta:
            raise ValidationError('El rango «%(trozo)s» va al revés: escribe primero la VLAN más baja.',
                                  code='invalid', params={'trozo': trozo})
        if desde < VLAN_MINIMA or hasta > VLAN_MAXIMA:
            raise ValidationError('«%(trozo)s»: las VLANs van de %(min)s a %(max)s.', code='invalid',
                                  params={'trozo': trozo, 'min': VLAN_MINIMA, 'max': VLAN_MAXIMA})
        numeros.update(range(desde, hasta + 1))
    return sorted(numeros)


def comprueba(numeros):
    """La lista ya en números (la que llega sin formulario: el SNMP, una prueba), ordenada y sin repetir.
    ValidationError si alguna no es una VLAN."""
    fuera = [n for n in numeros or () if not isinstance(n, int) or not VLAN_MINIMA <= n <= VLAN_MAXIMA]
    if fuera:
        raise ValidationError('Las VLANs van de %(min)s a %(max)s (no vale %(fuera)s).', code='invalid',
                              params={'min': VLAN_MINIMA, 'max': VLAN_MAXIMA, 'fuera': fuera[0]})
    return sorted(set(numeros or ()))


class CampoVlans(forms.CharField):
    """En el formulario y en la plantilla: un texto con VLANs sueltas y rangos («1-3,10»)."""

    def __init__(self, **kwargs):
        kwargs.pop('max_length', None)
        super().__init__(**kwargs)
        self.widget.attrs.setdefault('placeholder', '1-3,10')

    def prepare_value(self, value):
        return rangos(value) if isinstance(value, (list, tuple)) else value

    def to_python(self, value):
        if isinstance(value, (list, tuple)):
            return comprueba(value)
        return lee_rangos(super().to_python(value))


class ListaVlanField(VariasOpcionesField):
    """
    Un array de VLANs (1-4094). Hereda de VariasOpcionesField solo para que la ficha, el historial, las listas y la
    exportación lo escriban con su texto() («1-3,10») sin tocar nada más; no tiene opciones.
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('base_field', models.PositiveSmallIntegerField())
        super().__init__(*args, **kwargs)

    def formfield(self, **kwargs):
        return models.Field.formfield(self, **{'form_class': CampoVlans, 'show_hidden_initial': False, **kwargs})

    def texto(self, valor):
        return rangos(valor)

    def validate(self, value, model_instance):
        super().validate(value, model_instance)
        comprueba(value)
