"""
La memoria y el disco de una máquina, en una sola forma: en la base, MB enteros (memoria_mb y disco_mb,
para físicas y virtuales); en el formulario, la ficha, la lista y el Excel, GB con decimales. Al pasar de GB a MB se
multiplica por 1024 y se redondea al MB; al revés, la división es exacta (n / 1024 siempre tiene decimales finitos),
así que lo que se exporta vuelve igual.
"""
from decimal import ROUND_HALF_UP, Decimal, localcontext

MB_POR_GB = 1024
# lo más que cabe en la base (PositiveBigIntegerField)
MAX_MB = 2 ** 63 - 1
# lo que no es imposible pero sí raro (seguramente otra unidad): se avisa al importar, y se guarda igual. En GB
IMPROBABLE = {
    'memoria_mb': (Decimal('0.5'), 64 * 1024),              # menos de 512 MB o más de 64 TB
    'disco_mb': (Decimal(1), 100 * 1024 * 1024),            # menos de 1 GB o más de 100 PB
}


def a_mb(gb):
    """GB (Decimal) -> MB enteros, redondeando al MB (la mitad, hacia arriba). None si está vacío."""
    if gb is None:
        return None
    with localcontext() as c:
        c.prec = 60
        return int((Decimal(gb) * MB_POR_GB).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def en_gb(mb):
    """MB -> GB, exacto y sin ceros de sobra: 12800 -> 12.5, 16384 -> 16 (un entero si no tiene decimales)."""
    if mb is None:
        return None
    with localcontext() as c:
        c.prec = 60
        gb = Decimal(mb) / MB_POR_GB
    return int(gb) if gb == gb.to_integral_value() else gb.normalize()


def texto_gb(mb):
    """Para leer (la ficha, la lista): «12,5 GB», con el separador decimal de Ajustes y dos decimales como mucho."""
    from nucleo.formato import numero
    if mb is None:
        return ''
    gb = Decimal(en_gb(mb)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP).normalize()
    return f'{numero(gb)} GB'


def avisos(campo, gb, mb):
    """Lo que avisa la importación de un valor en GB: que no da un número exacto de MB (se redondea) o que
    es improbable (seguramente estaba en otra unidad). [textos]; no son errores."""
    from nucleo.formato import numero
    salida = []
    if gb is None:
        return salida
    gb = Decimal(gb)
    if gb * MB_POR_GB != mb:
        salida.append(f'{numero(gb.normalize())} GB no son un número exacto de MB: se guarda {mb} MB '
                      f'({numero(Decimal(en_gb(mb)))} GB).')
    minimo, maximo = IMPROBABLE[campo]
    if gb < minimo or gb > maximo:
        salida.append(f'{numero(gb.normalize())} GB es poco probable (¿estaba en otra unidad?): se guarda igual.')
    return salida
