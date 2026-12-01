"""
Lo de los números de las líneas móviles: cómo se guarda un número «en formato
internacional», cómo se busca aunque se escriba con espacios y el dígito de control de un ICCID (para los datos de
ejemplo y las pruebas: al guardar no se exige, solo las 19 o 20 cifras).

- normaliza_numero: «+» y de 8 a 15 cifras (E.164), sin espacios. Se quitan espacios, puntos, guiones, barras y
  paréntesis (y el «(0)» que algunos escriben detrás del prefijo del país: +44 (0)7700… es +44 7700…), y un «00»
  delante pasa a «+». Sin prefijo del país es un error, con un ejemplo. Lo usan el modelo (clean), el formulario
  (clean_numero), la búsqueda y la plantilla.
- condicion_cifras: lo que parece un número de teléfono o un ICCID (con espacios, guiones, con «+» o «00» delante) se
  busca por sus cifras en los números y en los ICCID guardados.
"""
import re

from django.db.models import Q

EJEMPLO = '+44 7700 900123'
ERROR_NUMERO = f'Escribe el número en formato internacional, con el prefijo del país: {EJEMPLO}'

# lo que se quita al escribir un número: espacios, puntos, guiones (también los de un procesador de textos), barras y
# paréntesis
SEPARADORES = re.compile(r'[\s.\-‐-―/()]')
# «+», el prefijo del país (no empieza por 0) y el resto: de 8 a 15 cifras en total (E.164)
E164 = re.compile(r'\+[1-9][0-9]{7,14}')
# lo que parece un número de teléfono o un ICCID escrito a mano (para buscar por sus cifras)
PARECE_NUMERO = re.compile(r'\+?[0-9\s.\-‐-―/()]+')
MIN_CIFRAS_BUSCADAS = 3


def _sin_separadores(texto):
    # «+44 (0)7700 900123»: el (0) es el 0 que se marca desde dentro del país; en el formato internacional no va
    return SEPARADORES.sub('', (texto or '').replace('(0)', ''))


def normaliza_numero(texto):
    """'+<cifras>': el número en formato internacional, sin espacios. ValueError si no lo es."""
    numero = _sin_separadores(texto)
    if numero.startswith('00'):
        numero = '+' + numero[2:]
    if not E164.fullmatch(numero):
        raise ValueError(ERROR_NUMERO)
    return numero


def cifras_buscadas(texto):
    """Las cifras de lo que parece un número de teléfono o un ICCID (sin el «00» del prefijo internacional), o None si
    no lo parece o tiene menos de MIN_CIFRAS_BUSCADAS cifras."""
    texto = (texto or '').strip()
    if not PARECE_NUMERO.fullmatch(texto):
        return None
    cifras = _sin_separadores(texto).lstrip('+')
    if texto.startswith('00'):
        cifras = cifras[2:]
    return cifras if len(cifras) >= MIN_CIFRAS_BUSCADAS else None


def condicion_cifras(texto, numero='numero', iccid='iccid'):
    """La condición de las líneas cuyo número o ICCID contiene las cifras de lo buscado (Q() vacía que no encuentra
    nada si lo buscado no parece un número). Los números se guardan como «+» y cifras, y los ICCID, solo con cifras:
    «7700 900123», «0044 7700 900123» y «447700900123» encuentran +447700900123."""
    cifras = cifras_buscadas(texto)
    if cifras is None:
        return Q(pk__in=[])
    return Q(**{f'{numero}__contains': cifras}) | Q(**{f'{iccid}__contains': cifras})


def digito_de_control(cifras):
    """El dígito de control (Luhn) que va al final de un ICCID: el de las cifras que lleva delante."""
    total = 0
    for posicion, cifra in enumerate(reversed(cifras)):
        n = int(cifra) * (2 if posicion % 2 == 0 else 1)
        total += n - 9 if n > 9 else n
    return str(-total % 10)


def con_digito_de_control(cifras):
    """Un ICCID con su dígito de control: las 18 o 19 cifras de delante y el de Luhn (los de ejemplo y de prueba)."""
    return f'{cifras}{digito_de_control(cifras)}'
