"""
Las cabeceras que pone el proxy (X-Forwarded-For: la IP del navegador; X-Forwarded-Proto: que llegó por HTTPS) solo
valen si la petición viene del proxy. gunicorn también se alcanza sin pasar por él (desde el propio servidor o desde
otro contenedor), y quien llega así podría inventarlas: hacerse pasar por la IP de INVENTARIO_PRIMER_ACCESO o por otra
para saltarse el bloqueo de entradas (CWE-348).

El proxy es INVENTARIO_PROXIES: nombres (el del servicio de compose.yaml, «proxy», que el DNS de Docker resuelve en
su IP de la red de la instalación) o IPs. Se resuelven como mucho cada RESOLVER_CADA segundos; si un nombre no se
resuelve (fuera de Docker), no cuenta. SoloDelProxy quita esas cabeceras de lo que no viene de él, antes que nada.
"""
import ipaddress
import socket
import time

from django.conf import settings

RESOLVER_CADA = 30
CABECERAS = ('HTTP_X_FORWARDED_FOR', 'HTTP_X_FORWARDED_PROTO', 'HTTP_X_FORWARDED_HOST', 'HTTP_X_FORWARDED_PORT',
             'HTTP_X_REAL_IP', 'HTTP_FORWARDED')
_resueltas = {}


def _resuelve(nombre):
    try:
        return {str(ipaddress.ip_address(nombre))}
    except ValueError:
        pass
    try:
        return {info[4][0] for info in socket.getaddrinfo(nombre, None, proto=socket.IPPROTO_TCP)}
    except (OSError, UnicodeError):
        return set()


def ips_del_proxy():
    nombres = tuple(getattr(settings, 'INVENTARIO_PROXIES', ()))
    ahora = time.monotonic()
    guardadas = _resueltas.get(nombres)
    if guardadas is None or guardadas[0] < ahora:
        ips = frozenset(ip for nombre in nombres for ip in _resuelve(nombre))
        guardadas = _resueltas[nombres] = (ahora + RESOLVER_CADA, ips)
    return guardadas[1]


def viene_del_proxy(request):
    return request.META.get('REMOTE_ADDR', '') in ips_del_proxy()


class SoloDelProxy:
    """Middleware, el primero: lo que no viene del proxy llega sin sus cabeceras (ni IP ni HTTPS inventados)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not viene_del_proxy(request):
            for cabecera in CABECERAS:
                request.META.pop(cabecera, None)
        return self.get_response(request)
