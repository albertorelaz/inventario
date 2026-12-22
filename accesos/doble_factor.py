"""
Doble factor al entrar (ENS op.acc.6): además de la contraseña (la del inventario o la del dominio), un código de 6
cifras de una aplicación de autenticación del móvil (TOTP, accesos/totp.py), o uno de los códigos de recuperación.

- Cada uno lo activa en su menú → Doble factor (accesos/vistas.py): escanea el código QR, escribe un código del móvil y
  recibe 10 códigos de recuperación, que solo se enseñan esa vez. Con un código puede hacer otros nuevos o quitarlo.
- La administración puede hacerlo obligatorio (Ajustes → Seguridad, Ajustes.doble_factor) para los superusuarios o
  para todos: quien aún no lo tiene, al entrar solo puede activarlo (vistas.ObligaDobleFactor).
- El secreto se guarda cifrado con la clave del servidor (INVENTARIO_CLAVE_CIFRADO, descubrimiento/cifrado.py): sin
  ella no se puede activar ni hacer obligatorio. Si la clave cambia, el móvil ya no vale y se entra con un código de
  recuperación (no dependen de la clave), y se vuelve a activar.
- De los códigos de recuperación solo se guarda la huella: SHA-256 con una sal de la cuenta. Llevan 12 letras y
  cifras al azar (unos 59 bits): con tanto azar, una huella rápida basta (no son contraseñas que alguien elige).
- Un superusuario lo quita a quien pierde el móvil: Administración → Usuarios y permisos → Doble factor, o
  «manage.py quita_doble_factor <usuario>» en el servidor si no puede entrar nadie.
Cada cosa que pasa va al registro de la aplicación (el logger «nucleo.acceso», como las entradas).
"""
import hashlib
import hmac
import logging
import re
import secrets

from django.db import transaction
from django.utils import timezone

from . import totp
from .models import DobleFactor

registro = logging.getLogger('nucleo.acceso')

CODIGOS = 10
LARGO_CODIGO = 12
# sin 0, o, 1, l ni i, que se confunden al copiarlos a mano
ALFABETO = '23456789abcdefghjkmnpqrstuvwxyz'

MOVIL = 'movil'
RECUPERACION = 'recuperacion'


def problema():
    """Por qué no se puede activar el doble factor ahora ('' si se puede): falta la clave de cifrado del servidor o
    es muy corta."""
    from descubrimiento import cifrado
    if not cifrado.problema():
        return ''
    return ('Falta la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO, en el .env), o es demasiado corta: sin '
            'ella no se puede activar el doble factor, porque la clave de cada móvil se guarda cifrada con ella. La '
            'pone actualizar.sh si falta: quien administra el servidor tiene que ejecutarlo.')


def del_usuario(usuario):
    """El DobleFactor activo de la cuenta, o None."""
    if not getattr(usuario, 'pk', None):
        return None
    return DobleFactor.objects.filter(usuario=usuario, activo=True).first()


def activo(usuario):
    return del_usuario(usuario) is not None


def obligatorio_para(usuario):
    """¿Tiene que entrar con el doble factor, según Ajustes → Seguridad?"""
    from nucleo.ajustes import leidos
    quien = leidos().doble_factor
    return quien == 'todos' or (quien == 'superusuarios' and usuario.is_superuser)


# --- el alta

def _de_esta_sesion(alta, marca):
    """¿Empezó el alta la sesión que lleva esta marca? Se compara su huella, la que guarda la fila."""
    return bool(marca and alta.marca) and hmac.compare_digest(alta.marca, hashlib.sha256(marca.encode()).hexdigest())


def secreto_del_alta(usuario, marca):
    """El secreto del alta a medias de la cuenta (para el código QR) y la marca de la sesión que la empezó: (secreto,
    marca). `marca` es la que esta sesión ya tenía (o ''). Si el alta es de esta sesión y el secreto aún se puede
    leer, el mismo (el móvil ya lo puede tener escaneado); si no, uno nuevo con otra marca, y el de antes deja de
    valer. Así nadie ve el secreto de un alta que empezó otro: quien supiera la contraseña antes de que el dueño lo
    active no se lo puede apuntar para entrar después. SinClave si falta la clave de cifrado. Nunca toca un doble
    factor ya activo."""
    from descubrimiento import cifrado
    alta = DobleFactor.objects.filter(usuario=usuario, activo=False).first()
    if alta is not None and _de_esta_sesion(alta, marca):
        try:
            return cifrado.descifra(alta.secreto), marca
        except cifrado.NoSeDescifra:
            pass
    secreto, marca = totp.nuevo_secreto(), secrets.token_urlsafe(32)
    DobleFactor.objects.update_or_create(usuario=usuario, activo=False,
                                         defaults={'secreto': cifrado.cifra(secreto), 'ultimo_paso': None,
                                                   'marca': hashlib.sha256(marca.encode()).hexdigest()})
    return secreto, marca


def activa(usuario, codigo, marca, ahora=None):
    """Confirma el alta con un código del móvil. `marca`: la de esta sesión; solo vale el alta que empezó ella.
    Devuelve los códigos de recuperación (en claro, para enseñarlos una vez) o None si el código no vale o no hay
    alta a medias de esta sesión."""
    from descubrimiento import cifrado
    with transaction.atomic():
        alta = DobleFactor.objects.select_for_update().filter(usuario=usuario, activo=False).first()
        if alta is None or not _de_esta_sesion(alta, marca):
            return None
        try:
            paso = totp.paso_valido(cifrado.descifra(alta.secreto), codigo, None, ahora)
        except (cifrado.SinClave, cifrado.NoSeDescifra):
            return None
        if paso is None:
            return None
        alta.activo, alta.activado, alta.ultimo_paso, alta.marca = True, timezone.now(), paso, ''
        codigos = _nuevos_codigos(alta)
        alta.save()
    registro.info('Doble factor activado: usuario=%r', usuario.get_username())
    return codigos


# --- los códigos de recuperación

def normaliza(texto):
    """Sin espacios ni guiones y en minúsculas: así se compara lo que escribe cada uno."""
    return re.sub(r'[\s-]', '', texto or '').lower()


def huella(sal, codigo):
    return hashlib.sha256(bytes.fromhex(sal) + normaliza(codigo).encode('utf-8')).hexdigest()


def en_grupos(codigo):
    """abcd-efgh-jkmn: más fácil de copiar."""
    return '-'.join(codigo[i:i + 4] for i in range(0, len(codigo), 4))


def _nuevos_codigos(doble):
    """Pone en `doble` (sin guardarlo) CODIGOS códigos nuevos con una sal nueva y los devuelve, en claro y en grupos.
    Los de antes dejan de valer."""
    codigos = [''.join(secrets.choice(ALFABETO) for _ in range(LARGO_CODIGO)) for _ in range(CODIGOS)]
    doble.sal = secrets.token_hex(16)
    doble.codigos = [huella(doble.sal, c) for c in codigos]
    return [en_grupos(c) for c in codigos]


def nuevos_codigos(usuario, codigo, ahora=None):
    """Otros CODIGOS códigos de recuperación, con un código de ahora (del móvil o de recuperación). Devuelve los
    nuevos en claro o None si el código no vale."""
    with transaction.atomic():
        tipo, _ = comprueba(usuario, codigo, ahora)
        if tipo is None:
            return None
        doble = DobleFactor.objects.select_for_update().get(usuario=usuario, activo=True)
        codigos = _nuevos_codigos(doble)
        doble.save(update_fields=['sal', 'codigos'])
    registro.info('Códigos de recuperación nuevos: usuario=%r', usuario.get_username())
    return codigos


# --- al entrar y para cambiar algo

def comprueba(usuario, texto, ahora=None):
    """(MOVIL o RECUPERACION si el código vale, si no None; códigos de recuperación que le quedan). Un código del
    móvil usado no vuelve a valer (se guarda su paso) y uno de recuperación usado sale de la lista. La fila, bloqueada
    mientras: dos peticiones a la vez no usan el mismo código."""
    from descubrimiento import cifrado
    limpio = normaliza(texto)
    with transaction.atomic():
        doble = DobleFactor.objects.select_for_update().filter(usuario=usuario, activo=True).first()
        if doble is None or not limpio:
            return None, 0
        if re.fullmatch(rf'[0-9]{{{totp.DIGITOS}}}', limpio):
            try:
                secreto = cifrado.descifra(doble.secreto)
            except (cifrado.SinClave, cifrado.NoSeDescifra):
                # sin la clave del servidor no hay código del móvil que valga; los de recuperación, sí
                registro.error('Doble factor: no se puede leer el secreto de %r con la clave de cifrado del servidor '
                               '(INVENTARIO_CLAVE_CIFRADO); solo valen sus códigos de recuperación',
                               usuario.get_username())
                return None, len(doble.codigos)
            paso = totp.paso_valido(secreto, limpio, doble.ultimo_paso, ahora)
            if paso is None:
                return None, len(doble.codigos)
            doble.ultimo_paso = paso
            doble.save(update_fields=['ultimo_paso'])
            return MOVIL, len(doble.codigos)
        buscada = huella(doble.sal, limpio) if doble.sal else ''
        for guardada in doble.codigos:
            if buscada and hmac.compare_digest(guardada, buscada):
                doble.codigos.remove(guardada)
                doble.save(update_fields=['codigos'])
                registro.warning('Código de recuperación usado: usuario=%r, le quedan %s', usuario.get_username(),
                                 len(doble.codigos))
                return RECUPERACION, len(doble.codigos)
        return None, len(doble.codigos)


def quita(usuario, quien=''):
    """Quita el doble factor de la cuenta (también un alta a medias). `quien`: quién lo quita, para el registro, si
    no es la propia cuenta. True si tenía uno activo."""
    tenia = DobleFactor.objects.filter(usuario=usuario, activo=True).exists()
    DobleFactor.objects.filter(usuario=usuario).delete()
    if tenia:
        if quien:
            registro.warning('Doble factor quitado: usuario=%r, por %s', usuario.get_username(), quien)
        else:
            registro.info('Doble factor quitado: usuario=%r (lo quita la propia cuenta)', usuario.get_username())
    return tenia
