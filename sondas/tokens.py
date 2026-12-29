"""
El token de cada sonda: 256 bits al azar (secrets), que se enseñan una sola vez (al darla de alta o cambiarlo) y que la
administración escribe en la sonda al instalarla. En la base solo está su huella SHA-256 (TokenSonda): con ella no se
puede sacar el token, y un token tan largo y al azar no se puede adivinar probando huellas, así que no hace falta un
hash lento como el de las contraseñas. Se busca por la huella (en su índice único) y se compara otra vez en tiempo
constante (hmac.compare_digest).

El que no vale, el de una sonda revocada y el que no llega dan lo mismo (quien() devuelve None): la API contesta igual
en los tres casos (sondas/api.py).
"""
import hashlib
import hmac
import re
import secrets

from django.db import transaction
from django.utils import timezone

PREFIJO = 'sonda-'
_FORMA = re.compile(r'sonda-[A-Za-z0-9_-]{43}')


def nuevo():
    """Un token nuevo (texto): «sonda-» y 43 caracteres de base64 para URL (256 bits)."""
    return PREFIJO + secrets.token_urlsafe(32)


def huella(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def es_uno(texto):
    """¿Tiene la forma de un token? (antes de buscarlo: lo que no la tiene ni se busca)."""
    return isinstance(texto, str) and bool(_FORMA.fullmatch(texto))


def pon(sonda, ahora=None):
    """Le da a la sonda un token nuevo (el de antes deja de valer en el acto) y lo devuelve: es la única vez que se ve.
    También vuelve a valer una sonda revocada."""
    from .models import Sonda, TokenSonda
    ahora = ahora or timezone.now()
    token = nuevo()
    with transaction.atomic():
        TokenSonda.objects.update_or_create(sonda=sonda, defaults={'huella': huella(token), 'creado': ahora})
        sonda.token_creado, sonda.revocada = ahora, None
        Sonda.objects.filter(pk=sonda.pk).update(token_creado=ahora, revocada=None)
    return token


def revoca(sonda, ahora=None):
    """Su token deja de valer, y no vuelve a valer (para usarla otra vez, otro token: pon)."""
    from .models import Sonda, TokenSonda
    ahora = ahora or timezone.now()
    with transaction.atomic():
        TokenSonda.objects.filter(sonda=sonda).delete()
        sonda.revocada = ahora
        Sonda.objects.filter(pk=sonda.pk).update(revocada=ahora)


def quien(cabecera):
    """La Sonda del token de una cabecera «Authorization: Bearer <token>», o None si no hay, no vale o está revocada."""
    from .models import TokenSonda
    if not isinstance(cabecera, str) or not cabecera.startswith('Bearer '):
        return None
    token = cabecera[len('Bearer '):].strip()
    if not es_uno(token):
        return None
    calculada = huella(token)
    fila = TokenSonda.objects.select_related('sonda').filter(huella=calculada).first()
    if fila is None or not hmac.compare_digest(fila.huella, calculada) or fila.sonda.revocada is not None:
        return None
    return fila.sonda
