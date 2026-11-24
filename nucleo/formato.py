"""
Cómo se escriben los números con decimales y los importes: con el separador decimal y la moneda de
Ajustes, igual en las fichas y las listas que en los CSV que se descargan (lo que se ve coincide con lo que sale en
los ficheros). El Excel lleva números: el separador lo pone Excel. Cómo se leen al importar:
importacion.valores.decimal.

Los importes son los campos que cada modelo nombra en IMPORTES = ('campo',).
"""
from decimal import ROUND_HALF_UP, Decimal

# las monedas que salen con su símbolo; las demás, con su código (1.250,50 CHF)
SIMBOLOS = {'EUR': '€', 'USD': '$', 'GBP': '£', 'JPY': '¥'}
CENTIMOS = Decimal('0.01')


def _ajustes():
    from .ajustes import leidos
    return leidos()


def simbolo(moneda):
    """El símbolo de la moneda (EUR, USD, GBP y JPY) o, si no tiene, su código."""
    return SIMBOLOS.get(moneda, moneda)


def importes(modelo):
    """Los campos de importes de un modelo (su IMPORTES)."""
    return tuple(getattr(modelo, 'IMPORTES', ()) or ())


def _decimal(valor):
    return valor if isinstance(valor, Decimal) else Decimal(str(valor))


def numero(valor, separador=None):
    """Un número para un CSV: sin separador de miles, con el decimal de Ajustes y sin exponente («1250,5»)."""
    return format(_decimal(valor), 'f').replace('.', separador or _ajustes().separador_decimal)


def importe(valor, moneda=None, separador=None):
    """Un importe con dos decimales, los miles separados y la moneda detrás: «1.250,50 €» con la coma,
    «1,250.50 $» con el punto, y con su código las monedas sin símbolo: «1.250,50 CHF». Vacío, ''."""
    if valor is None or valor == '':
        return ''
    if moneda is None or separador is None:
        ajustes = _ajustes()
        moneda, separador = moneda or ajustes.moneda, separador or ajustes.separador_decimal
    texto = format(_decimal(valor).quantize(CENTIMOS, rounding=ROUND_HALF_UP), ',.2f')    # 1,250.50
    if separador == ',':
        texto = texto.translate(str.maketrans(',.', '.,'))
    return f'{texto} {simbolo(moneda)}'
