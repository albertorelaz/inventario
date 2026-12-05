"""
Campos con los tipos de red de PostgreSQL y sus búsquedas.

- InetField  -> inet     (dirección con máscara: 10.20.0.5/23). En Python, ipaddress.IPv4Interface.
- CidrField  -> cidr     (red: 10.20.0.0/23). En Python, ipaddress.IPv4Network.
- MacField   -> macaddr  (aa:bb:cc:dd:ee:ff, la escribas como la escribas). En Python, texto.

Búsquedas (las resuelve PostgreSQL con sus operadores de red):
    segmentos: red__dentro_de, red__dentro_de_estricto, red__contiene, red__contiene_estricto
    IPs:       direccion__en_red (la IP, sin mirar su máscara, cae en la red), direccion__en_alguna_red (en una de
               una lista de redes), direccion__host_es

Y uno que no es de red: VariasOpcionesField (uno o varios valores de una lista de opciones, en un array).
"""
import ipaddress
import re
import unicodedata

from django import forms
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.forms import SimpleArrayField
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Lookup

RE_NO_HEX = re.compile(r'[^0-9a-f]')


def normaliza_mac(valor):
    """'AA-BB-CC-00-11-22', 'aabb.cc00.1122'... -> 'aa:bb:cc:00:11:22'. ValueError si no es una MAC."""
    hexa = RE_NO_HEX.sub('', str(valor).lower())
    if len(hexa) != 12:
        raise ValueError(valor)
    return ':'.join(hexa[i:i + 2] for i in range(0, 12, 2))


class InetField(models.Field):
    description = 'Dirección IP con máscara'

    def db_type(self, connection):
        return 'inet'

    def from_db_value(self, value, expression, connection):
        return None if value is None else ipaddress.ip_interface(str(value))

    def to_python(self, value):
        if value is None or value == '':
            return None
        if isinstance(value, (ipaddress.IPv4Interface, ipaddress.IPv6Interface)):
            return value
        try:
            return ipaddress.ip_interface(str(value).strip())
        except ValueError:
            raise ValidationError('«%(valor)s» no es una dirección IP válida.', code='invalid', params={'valor': value})

    def get_prep_value(self, value):
        value = self.to_python(value)
        return None if value is None else str(value)

    def value_to_string(self, obj):
        valor = self.value_from_object(obj)
        return '' if valor is None else str(valor)

    def formfield(self, **kwargs):
        return super().formfield(**{'form_class': forms.CharField, **kwargs})


class CidrField(models.Field):
    description = 'Red (dirección y máscara)'

    def db_type(self, connection):
        return 'cidr'

    def from_db_value(self, value, expression, connection):
        return None if value is None else ipaddress.ip_network(str(value))

    def to_python(self, value):
        if value is None or value == '':
            return None
        if isinstance(value, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
            return value
        texto = str(value).strip()
        try:
            return ipaddress.ip_network(texto)
        except ValueError:
            try:
                correcta = ipaddress.ip_network(texto, strict=False)
            except ValueError:
                raise ValidationError('«%(valor)s» no es una red válida (por ejemplo 10.20.0.0/23).',
                                      code='invalid', params={'valor': value})
            raise ValidationError('«%(valor)s» tiene bits de equipo: ¿querías decir %(correcta)s?',
                                  code='invalid', params={'valor': value, 'correcta': correcta})

    def get_prep_value(self, value):
        value = self.to_python(value)
        return None if value is None else str(value)

    def value_to_string(self, obj):
        valor = self.value_from_object(obj)
        return '' if valor is None else str(valor)

    def formfield(self, **kwargs):
        return super().formfield(**{'form_class': forms.CharField, **kwargs})


class MacField(models.Field):
    description = 'Dirección MAC'

    def db_type(self, connection):
        return 'macaddr'

    def from_db_value(self, value, expression, connection):
        return None if value is None else str(value)

    def to_python(self, value):
        if value is None or value == '':
            return None
        try:
            return normaliza_mac(value)
        except ValueError:
            raise ValidationError('«%(valor)s» no es una dirección MAC válida.', code='invalid', params={'valor': value})

    def get_prep_value(self, value):
        return self.to_python(value)

    def formfield(self, **kwargs):
        # vacía, None si puede ir vacía (como CharField con null): con '', las restricciones de la tabla que miran si
        # está vacía (la MAC o la IP de un equipo descubierto) se comprobarían como si tuviera una, y la base, que
        # guarda NULL, rechazaría lo que el formulario dio por bueno
        if self.null:
            kwargs.setdefault('empty_value', None)
        return super().formfield(**{'form_class': forms.CharField, **kwargs})


def _sin_tildes(texto):
    """Para comparar una opción sin mayúsculas, tildes ni espacios de más: ' Máquinas ' -> 'maquinas'."""
    texto = unicodedata.normalize('NFKD', str(texto)).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', texto).strip().lower()


class VariasOpciones(SimpleArrayField):
    """
    Uno o varios de una lista de opciones. En la página, un desplegable de varios. Al importar (es una
    SimpleArrayField: las plantillas automáticas la leen como una lista separada por comas), cada uno se escribe por
    su texto o por su clave, sin mirar mayúsculas ni tildes. Queda en el orden de las opciones y sin repetidos.
    """
    hidden_widget = forms.MultipleHiddenInput

    def __init__(self, *, choices=(), base_field=None, **kwargs):
        self.opciones = choices         # las del campo base (pueden ser una función: se leen cada vez)
        kwargs.setdefault('widget', forms.SelectMultiple)
        super().__init__(base_field or forms.CharField(), **kwargs)
        self.widget.choices = choices

    def to_python(self, value):
        trozos = value if isinstance(value, (list, tuple)) else [value]
        # «[]»: lo que pone una plantilla automática con la celda vacía (el valor por defecto, una lista, como texto)
        trozos = [t for v in trozos if v for t in str(v).split(self.delimiter) if t.strip() not in ('', '[]')]
        opciones = [(str(clave), str(texto)) for clave, texto in self.opciones]
        elegidas = set()
        for trozo in trozos:
            buscado = _sin_tildes(trozo)
            clave = next((c for c, t in opciones if buscado in (_sin_tildes(c), _sin_tildes(t))), None)
            if clave is None:
                raise ValidationError('«%(valor)s» no es ninguno de estos: %(opciones)s.', code='invalid_choice',
                                      params={'valor': trozo.strip(), 'opciones': ', '.join(t for _, t in opciones)})
            elegidas.add(clave)
        return [c for c, _ in opciones if c in elegidas]

    def prepare_value(self, value):
        # el desplegable quiere la lista (SimpleArrayField la junta con comas para un campo de texto)
        return list(value) if isinstance(value, (list, tuple)) else value


class VariasOpcionesField(ArrayField):
    """
    Uno o varios valores de las opciones de su campo base (choices), en un array de PostgreSQL: los tipos de un
    proveedor (distribuidor y soporte), las tablas en las que se usa una etiqueta. En el formulario, VariasOpciones;
    en la ficha, las listas y el historial, con el texto de cada opción (texto()).
    """

    def formfield(self, **kwargs):
        return super().formfield(**{'form_class': VariasOpciones, 'choices': self.base_field.choices,
                                    'show_hidden_initial': False, **kwargs})

    def texto(self, valor):
        """'distribuidor', 'soporte' -> 'Distribuidor, Soporte' (lo que ya no es una opción, tal cual)."""
        textos = dict(self.base_field.flatchoices)
        return ', '.join(str(textos.get(v, v)) for v in valor or ())


class _OperadorRed(Lookup):
    """Búsqueda que se traduce a un operador de red de PostgreSQL. El lado derecho va como texto y se convierte a inet."""
    prepare_rhs = False
    plantilla = None

    def get_db_prep_lookup(self, value, connection):
        return '%s', [str(value)]

    def as_sql(self, compiler, connection):
        lhs, lhs_params = self.process_lhs(compiler, connection)
        rhs, rhs_params = self.process_rhs(compiler, connection)
        return self.plantilla.format(lhs=lhs, rhs=rhs), [*lhs_params, *rhs_params]


@CidrField.register_lookup
class DentroDe(_OperadorRed):
    lookup_name = 'dentro_de'
    plantilla = '{lhs} <<= CAST({rhs} AS inet)'


@CidrField.register_lookup
class DentroDeEstricto(_OperadorRed):
    lookup_name = 'dentro_de_estricto'
    plantilla = '{lhs} << CAST({rhs} AS inet)'


@CidrField.register_lookup
class Contiene(_OperadorRed):
    lookup_name = 'contiene'
    plantilla = '{lhs} >>= CAST({rhs} AS inet)'


@CidrField.register_lookup
class ContieneEstricto(_OperadorRed):
    lookup_name = 'contiene_estricto'
    plantilla = '{lhs} >> CAST({rhs} AS inet)'


@CidrField.register_lookup
class ContieneAlguna(_OperadorRed):
    """contiene con una lista de IPs: las redes que contienen alguna (en una consulta, sin un OR por cada una)."""
    lookup_name = 'contiene_alguna'
    plantilla = '{lhs} >>= ANY(CAST({rhs} AS inet[]))'

    def get_db_prep_lookup(self, value, connection):
        return '%s', [[str(ip) for ip in value]]


@InetField.register_lookup
class EnRed(_OperadorRed):
    lookup_name = 'en_red'
    plantilla = 'CAST(HOST({lhs}) AS inet) <<= CAST({rhs} AS inet)'


@InetField.register_lookup
class EnAlgunaRed(_OperadorRed):
    """en_red con una lista de redes. Un OR de en_red convierte cada fila una vez por red (con cientos de segmentos
    es lo que más tarda de la consulta); así, una vez por fila."""
    lookup_name = 'en_alguna_red'
    plantilla = 'CAST(HOST({lhs}) AS inet) <<= ANY(CAST({rhs} AS inet[]))'

    def get_db_prep_lookup(self, value, connection):
        return '%s', [[str(r) for r in value]]


@InetField.register_lookup
class HostEs(_OperadorRed):
    lookup_name = 'host_es'
    plantilla = 'HOST({lhs}) = HOST(CAST({rhs} AS inet))'
