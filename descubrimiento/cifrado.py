"""
Cifrado de las credenciales de los perfiles de acceso (la comunidad de SNMP v2c y las claves de SNMP v3) con la clave
de cifrado del servidor: INVENTARIO_CLAVE_CIFRADO, en el .env.

- Fernet (AES con su firma, de cryptography) con una clave derivada de la del .env (HKDF-SHA256): la del .env puede
  ser cualquier texto largo (actualizar.sh pone 64 cifras hexadecimales).
- Sin ella (o con una de menos de MINIMO caracteres) no se guarda ningún perfil, y la aplicación lo dice.
- La copia de la base no lleva la clave: si se pierde o cambia, lo cifrado ya no se puede leer y hay que volver a
  escribir las comunidades y las claves (la ficha del perfil lo dice y la comprobación de datos lo lista). El resto
  del inventario no se pierde.
- Lo que sale de aquí nunca lleva el texto en claro en un error.
"""
import base64
from functools import lru_cache

from django.conf import settings

MINIMO = 32
CONTEXTO = b'inventario: credenciales de los perfiles de acceso'


class SinClave(Exception):
    """Falta la clave de cifrado del .env, o no vale."""


class NoSeDescifra(Exception):
    """Lo guardado no se puede leer con la clave del .env (se cifró con otra, o está estropeado)."""


def _clave():
    return (getattr(settings, 'INVENTARIO_CLAVE_CIFRADO', '') or '').strip()


# cómo empieza lo que dice problema() sin la clave (también el error que deja en un equipo la lectura SNMP sin ella)
FALTA_LA_CLAVE = 'Falta la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO'


def problema():
    """Por qué no se pueden guardar perfiles ahora ('' si se puede): falta la clave del .env o es muy corta."""
    clave = _clave()
    if not clave:
        return (f'{FALTA_LA_CLAVE}, en el .env): sin ella no se pueden '
                'guardar perfiles de acceso, porque sus comunidades y claves se guardan cifradas con ella. La pone '
                'actualizar.sh si falta: quien administra el servidor tiene que ejecutarlo (o escribirla en el .env, '
                'por ejemplo la que da «openssl rand -hex 32», y reiniciar la aplicación).')
    if len(clave) < MINIMO:
        return (f'La clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO, en el .env) es demasiado corta: tiene '
                f'que tener al menos {MINIMO} caracteres (por ejemplo, la que da «openssl rand -hex 32»). Mientras, no '
                f'se pueden guardar perfiles de acceso.')
    return ''


@lru_cache(maxsize=4)
def _fernet(clave):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    derivada = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=CONTEXTO).derive(clave.encode('utf-8'))
    return Fernet(base64.urlsafe_b64encode(derivada))


def _activa():
    motivo = problema()
    if motivo:
        raise SinClave(motivo)
    return _fernet(_clave())


def cifra(texto):
    """El texto, cifrado (para guardarlo). Vacío = vacío. SinClave si no hay clave."""
    if not texto:
        return ''
    return _activa().encrypt(texto.encode('utf-8')).decode('ascii')


def descifra(guardado):
    """El texto en claro de lo guardado. Vacío = vacío. SinClave si no hay clave; NoSeDescifra si no es de esta."""
    if not guardado:
        return ''
    from cryptography.fernet import InvalidToken
    fernet = _activa()
    try:
        return fernet.decrypt(guardado.encode('ascii')).decode('utf-8')
    except (InvalidToken, UnicodeError, ValueError):
        raise NoSeDescifra('No se puede leer con la clave de cifrado del servidor: hay que volver a '
                           'escribirla.') from None


def se_lee(guardado):
    """Lo guardado se puede leer con la clave de ahora (lo vacío, siempre)."""
    try:
        descifra(guardado)
    except (SinClave, NoSeDescifra):
        return False
    return True
