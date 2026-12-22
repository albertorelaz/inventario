"""
Cómo se lee cada celda del Excel según el formato de su columna. Cada función devuelve el valor listo para el
inventario o lanza Invalido con una explicación para quien rellenó el Excel. Son tolerantes con lo que hace Excel
(números que llegan como 16.0, fechas como fecha o como texto, MACs con o sin separadores).
"""
import ipaddress
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from openpyxl.utils.datetime import from_excel

from nucleo.campos import normaliza_mac


class Invalido(ValueError):
    pass


def clave(texto):
    """Para comparar sin mayúsculas, tildes ni espacios de más: ' Ubicación ' -> 'ubicacion', 'Nº' -> 'no'."""
    texto = unicodedata.normalize('NFKD', str(texto)).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', texto).strip().lower()


def vacio(valor):
    return valor is None or (isinstance(valor, str) and not valor.strip())


BORRAR = '(borrar)'     # en «Altas y cambios», lo que vacía un dato (una celda vacía lo deja como está)


def es_borrar(valor):
    return isinstance(valor, str) and clave(valor) == BORRAR


def texto(valor):
    if vacio(valor):
        return ''
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)              # un nº de serie numérico llega como 1234.0
    if isinstance(valor, datetime):
        valor = valor.strftime('%d/%m/%Y')
    return str(valor).strip()


def entero(valor, minimo=0, maximo=None):
    if vacio(valor):
        return None
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    if isinstance(valor, str) and re.fullmatch(r'[0-9]+', valor.strip().replace(' ', '')):
        try:
            valor = int(valor.strip().replace(' ', ''))
        except ValueError:              # más de 4300 cifras: Python no lo convierte
            raise Invalido('es un número demasiado largo') from None
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise Invalido(f'«{valor}» no es un número entero')
    if valor < minimo or (maximo is not None and valor > maximo):
        raise Invalido(f'tiene que estar entre {minimo} y {maximo}' if maximo is not None else f'no puede ser menor que {minimo}')
    return valor


# con la coma de separador decimal, el punto separa los miles (1.250 o 12.500.000, no 0.250 ni 1.5); con el punto,
# la coma (1,250 o 12,500,000)
MILES = {',': re.compile(r'[1-9][0-9]{0,2}(\.[0-9]{3})+'), '.': re.compile(r'[1-9][0-9]{0,2}(,[0-9]{3})+')}
# la moneda de un importe que se escribió con ella (como lo escriben las fichas y los CSV): 1.250,50 €, 1,250.50 $,
# 1.250,50 CHF o CHF 1.250,50
MONEDA = re.compile(r'^(?:[€$£¥]|[A-Za-z]{3}(?![A-Za-z]))|(?:[€$£¥]|(?<![A-Za-z])[A-Za-z]{3})$')


def separador_decimal():
    """El separador decimal de Ajustes: ',' o '.'."""
    from nucleo.ajustes import leidos
    return leidos().separador_decimal


def decimal(valor, separador=None):
    """Un número con decimales. Si llega como texto, con el separador decimal de Ajustes (o `separador`): con la coma,
    «1.250,50» y «1.250» son mil doscientos cincuenta (como se escribe en España); con el punto, «1,250.50» lo es y
    «1.250» es uno con veinticinco. El otro signo, solo, también vale de separador decimal si no separa miles («1.5»
    con la coma, «1,5» con el punto). La moneda delante o detrás (la de las fichas y los CSV) no estorba."""
    if vacio(valor):
        return None
    if isinstance(valor, bool):
        raise Invalido(f'«{valor}» no es un número')
    if isinstance(valor, (int, float)):
        numero = Decimal(str(valor))
    else:
        separador = separador or separador_decimal()
        miles = '.' if separador == ',' else ','
        t = MONEDA.sub('', str(valor).replace(' ', ' ').strip().replace(' ', ''))
        if separador in t or MILES[separador].fullmatch(t):
            t = t.replace(miles, '').replace(separador, '.')
        else:
            t = t.replace(miles, '.')
        try:
            numero = Decimal(t)
        except InvalidOperation:
            raise Invalido(f'«{valor}» no es un número') from None
        except ValueError:      # más de 4300 cifras con el decimal de Python puro (un Python sin libmpdec): lo lee
            raise Invalido('es un número demasiado grande') from None   # con int(), que no pasa de ahí
    if not numero.is_finite() or numero < 0:
        raise Invalido(f'«{valor}» no es un número válido')
    return numero


def fecha(valor):
    if vacio(valor):
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if isinstance(valor, (int, float)) and not isinstance(valor, bool) and 20000 < valor < 80000:
        return from_excel(valor).date()     # una fecha de Excel sin formato de fecha (días desde 1900)
    t = str(valor).strip()
    for formato in ('%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y', '%Y-%m-%d', '%d/%m/%y'):
        try:
            return datetime.strptime(t, formato).date()
        except ValueError:
            pass
    raise Invalido(f'«{t}» no es una fecha (dd/mm/aaaa)')


SI = {'si', 's', 'x', 'yes', 'y', 'true', 'verdadero', '1'}
NO = {'', 'no', 'n', 'false', 'falso', '0'}


def si_no(valor):
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)) and valor in (0, 1):
        return bool(valor)
    k = clave('' if valor is None else valor)
    if k in SI:
        return True
    if k in NO:
        return False
    raise Invalido(f'«{valor}» no es Sí ni No')


def opcion(valor, opciones, defecto=None):
    """Una de las opciones de un campo [(valor, texto)]: vale el texto o el valor, sin mayúsculas ni tildes."""
    if vacio(valor):
        return defecto
    k = clave(valor)
    for interno, visible in opciones:
        if k in (clave(interno), clave(visible)):
            return interno
    raise Invalido(f'«{valor}» no es ninguno de estos: {", ".join(str(v) for _, v in opciones)}')


def mac(valor):
    if vacio(valor):
        return ''
    try:
        return normaliza_mac(valor)
    except ValueError:
        raise Invalido(f'«{valor}» no es una MAC (escríbela con sus 12 cifras, por ejemplo 02-AA-BB-CC-DD-01)') from None


def ip(valor):
    if vacio(valor):
        return None
    try:
        return ipaddress.ip_interface(str(valor).strip())
    except ValueError:
        raise Invalido(f'«{valor}» no es una dirección IP') from None


def nombres(valor):
    """Lista separada por comas (o punto y coma, o una por línea), sin repetidos y en su orden."""
    if vacio(valor):
        return []
    salida = []
    for trozo in re.split(r'[,;\n]', texto(valor)):
        trozo = trozo.strip()
        if trozo and clave(trozo) not in {clave(s) for s in salida}:
            salida.append(trozo)
    return salida


def puertos(valor):
    return [entero(p, 1, 65535) for p in nombres(valor)]
