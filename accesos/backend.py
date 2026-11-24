"""
La forma de entrar del inventario: la de Django (usuario y contraseña, con Argon2), pero sin probar la contraseña de
quien está bloqueado (bloqueo.py). Vale para la página de entrar y para la del admin de Django (/admin/login/).
PermissionDenied hace que django.contrib.auth.authenticate() no pruebe nada más y mande user_login_failed: el intento
también se apunta.
"""
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied

from nucleo.acceso import ip_cliente

from . import bloqueo


class ConBloqueo(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(get_user_model().USERNAME_FIELD)
        if username is not None and bloqueo.bloqueado(username, ip_cliente(request) if request else None):
            raise PermissionDenied
        return super().authenticate(request, username=username, password=password, **kwargs)
