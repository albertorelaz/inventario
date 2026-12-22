"""
Los códigos de 6 cifras que cambian cada 30 segundos (TOTP, RFC 6238), los de las aplicaciones de autenticación del
móvil: SHA-1, 6 cifras y 30 segundos, lo que entienden todas. Solo con la librería estándar de Python.

- El secreto: 160 bits al azar (lo que pide el RFC 4226), en base32, como lo escribe el móvil a mano.
- Vale el código de ahora y el de antes o el de después (30 segundos de margen por si el reloj del móvil va algo
  adelantado o atrasado).
- Un código no vale dos veces: quien lo usa guarda su paso (ultimo) y solo valen los pasos posteriores. Así, quien ve
  un código por encima del hombro no puede usarlo después.
"""
import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from urllib.parse import quote, urlencode

PASO = 30
DIGITOS = 6
EMISOR = 'Inventario'


def hotp(clave, contador, digitos=DIGITOS):
    """El código del contador (RFC 4226): HMAC-SHA1 y el «truncado dinámico». La clave, en bytes."""
    mac = hmac.new(clave, struct.pack('>Q', contador), hashlib.sha1).digest()
    desde = mac[-1] & 0x0F
    numero = struct.unpack('>I', mac[desde:desde + 4])[0] & 0x7FFFFFFF
    return str(numero % 10 ** digitos).zfill(digitos)


def nuevo_secreto():
    """160 bits al azar, en base32 (32 letras y cifras, sin los = del final)."""
    return base64.b32encode(secrets.token_bytes(20)).decode('ascii').rstrip('=')


def clave(secreto):
    """Los bytes del secreto en base32 (sin mirar espacios ni mayúsculas, como lo escribe una persona)."""
    limpio = re.sub(r'\s', '', secreto).upper()
    return base64.b32decode(limpio + '=' * (-len(limpio) % 8))


def paso(ahora=None):
    """El paso de 30 segundos de ese momento (en segundos desde 1970; sin él, el de ahora)."""
    return int((time.time() if ahora is None else ahora) // PASO)


def codigo(secreto, paso_):
    return hotp(clave(secreto), paso_)


def paso_valido(secreto, texto, ultimo=None, ahora=None):
    """El paso del código si vale: el de ahora, el anterior o el siguiente, y después del último que se usó (ultimo).
    Si no vale, None. Compara sin dar pistas por el tiempo que tarda (compare_digest)."""
    texto = re.sub(r'\s', '', texto or '')
    if not re.fullmatch(rf'[0-9]{{{DIGITOS}}}', texto):
        return None
    bytes_clave = clave(secreto)
    actual = paso(ahora)
    for candidato in (actual - 1, actual, actual + 1):
        if (ultimo is None or candidato > ultimo) and hmac.compare_digest(hotp(bytes_clave, candidato), texto):
            return candidato
    return None


def uri(secreto, usuario, emisor=EMISOR):
    """Lo que lleva el código QR (otpauth://totp/...): el móvil apunta la cuenta como «Inventario (usuario)»."""
    etiqueta = quote(f'{emisor}:{usuario}', safe=':@')
    datos = urlencode({'secret': secreto, 'issuer': emisor, 'algorithm': 'SHA1', 'digits': DIGITOS, 'period': PASO})
    return f'otpauth://totp/{etiqueta}?{datos}'
