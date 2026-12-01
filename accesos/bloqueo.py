"""
Bloqueo de quien prueba contraseñas (ENS op.acc.6: limitar los intentos de acceso). Se cuenta en la base de datos, no
en una caché de cada proceso: los tres procesos de gunicorn ven los mismos intentos.

- Por usuario y por IP: INTENTOS fallidos seguidos (desde la última entrada buena de ese usuario desde esa IP) en los
  últimos MINUTOS bloquean ese usuario desde esa IP durante esos MINUTOS.
- Por usuario, desde cualquier IP: INTENTOS_USUARIO fallidos (un tope más alto) lo bloquean también. Para un ataque
  repartido entre muchos equipos de la red, contra una sola cuenta.
Mientras dura, ni la contraseña buena entra (y cada intento cuenta: quien insiste, sigue bloqueado). Se bloquea igual
exista o no la cuenta: el bloqueo no dice qué usuarios existen. Se cuenta sin mirar mayúsculas, como el directorio
(LDAP encuentra la misma cuenta con «ana.gil» y con «Ana.Gil»): cambiarlas no da más intentos contra una cuenta. Se
guarda el usuario tal como se escribió. El limit_req de nginx (10 por minuto y por IP) sigue
delante.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Max
from django.utils import timezone

from .models import DIAS_QUE_SE_GUARDA, Acceso


def intentos():
    return getattr(settings, 'INVENTARIO_ENTRADA_INTENTOS', 5)


def intentos_usuario():
    return getattr(settings, 'INVENTARIO_ENTRADA_INTENTOS_USUARIO', 20)


def minutos():
    return getattr(settings, 'INVENTARIO_ENTRADA_MINUTOS', 15)


def limpio(usuario):
    """El usuario tal como se compara y se guarda: sin espacios a los lados y como mucho 150 caracteres."""
    return (usuario or '').strip()[:150]


def _fallidos(filtro):
    """Los intentos fallidos de las filas de `filtro` en la ventana, después de su última entrada buena. Las dos
    consultas, solo en la ventana (por la fecha, con su índice)."""
    desde = timezone.now() - timedelta(minutes=minutos())
    ultima_buena = Acceso.objects.filter(correcto=True, fecha__gt=desde, **filtro).aggregate(m=Max('fecha'))['m']
    if ultima_buena:
        desde = ultima_buena
    return Acceso.objects.filter(correcto=False, fecha__gt=desde, **filtro).count()


def bloqueado(usuario, ip):
    """¿Están bloqueados ese usuario desde esa IP (o ese usuario desde cualquiera)? Sin mirar mayúsculas."""
    usuario = limpio(usuario)
    if not usuario:
        return False
    if ip and _fallidos({'usuario__iexact': usuario, 'ip': ip}) >= intentos():
        return True
    return _fallidos({'usuario__iexact': usuario}) >= intentos_usuario()


def apunta(usuario, ip, correcto, navegador=''):
    """Guarda un intento (y borra los que ya han cumplido DIAS_QUE_SE_GUARDA)."""
    Acceso.objects.filter(fecha__lt=timezone.now() - timedelta(days=DIAS_QUE_SE_GUARDA)).delete()
    return Acceso.objects.create(usuario=limpio(usuario), ip=ip or None, correcto=correcto,
                                 navegador=(navegador or '')[:200])


def desde_la_ultima(usuario, antes_de):
    """(fecha de la entrada buena anterior a `antes_de` o None, intentos fallidos con ese usuario desde ella). Sin
    mirar mayúsculas, como el bloqueo."""
    usuario = limpio(usuario)
    anterior = (Acceso.objects.filter(usuario__iexact=usuario, correcto=True, fecha__lt=antes_de)
                .aggregate(m=Max('fecha'))['m'])
    fallidos = Acceso.objects.filter(usuario__iexact=usuario, correcto=False, fecha__lt=antes_de)
    if anterior:
        fallidos = fallidos.filter(fecha__gt=anterior)
    return anterior, fallidos.count()
