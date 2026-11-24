"""
Lo que se apunta de cada entrada y salida (ENS op.exp.8, registro de la actividad): una línea en el registro de la
aplicación (logger «nucleo.acceso», que sale con los de nucleo por la consola del contenedor y Docker guarda) y una fila
en Acceso. Cada línea lleva el usuario escrito, la IP real del navegador (ip_cliente: la que pone el proxy) y el
navegador, recortados y con repr() (un salto de línea en el usuario no puede inventar otra línea del registro). Los
fallos van como WARNING y un bloqueo, como ERROR. La contraseña nunca: Django ya la quita de `credentials`.
"""
import logging

from django.utils import timezone

from nucleo.acceso import ip_cliente

from . import bloqueo

registro = logging.getLogger('nucleo.acceso')
# la hora de entrada, en la sesión: el tope de horas de una sesión (sesion.py) cuenta desde ella
ENTRADA = 'accesos_entrada'


def _de(request):
    if request is None:
        return '', ''
    return ip_cliente(request), request.META.get('HTTP_USER_AGENT', '')[:120]


def _de_verdad(request):
    """¿Viene de una conexión de verdad? Las entradas y salidas hechas desde el propio código (force_login y logout
    de las pruebas, sin petición o con una sin dirección) no son accesos y no se apuntan."""
    return request is not None and request.META.get('REMOTE_ADDR', '') != ''


def entrada_fallida(sender, credentials, request=None, **kwargs):
    usuario = bloqueo.limpio(credentials.get('username', ''))
    ip, navegador = _de(request)
    ya_estaba = bloqueo.bloqueado(usuario, ip)
    bloqueo.apunta(usuario, ip, False, navegador)
    if ya_estaba:
        registro.warning('Entrada rechazada (bloqueado): usuario=%r ip=%s navegador=%r', usuario, ip, navegador)
    elif bloqueo.bloqueado(usuario, ip):
        registro.error('Bloqueado %s minutos tras varios intentos fallidos: usuario=%r ip=%s navegador=%r',
                       bloqueo.minutos(), usuario, ip, navegador)
    else:
        registro.warning('Entrada fallida: usuario=%r ip=%s navegador=%r', usuario, ip, navegador)


def entrada(sender, request, user, **kwargs):
    if request is not None and hasattr(request, 'session'):
        request.session[ENTRADA] = timezone.now().timestamp()
    if not _de_verdad(request):
        return
    ip, navegador = _de(request)
    bloqueo.apunta(user.get_username(), ip, True, navegador)
    registro.info('Entrada: usuario=%r ip=%s navegador=%r', user.get_username(), ip, navegador)


def salida(sender, request, user, **kwargs):
    if not _de_verdad(request):
        return
    ip, _ = _de(request)
    registro.info('Salida: usuario=%r ip=%s', user.get_username() if user else '', ip)
