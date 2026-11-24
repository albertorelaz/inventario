"""
Tope de horas de una sesión (OWASP ASVS V3.3; ENS op.acc.6). La sesión caduca tras INVENTARIO_MINUTOS_SESION sin
usarse (SESSION_COOKIE_AGE con SESSION_SAVE_EVERY_REQUEST, en config/settings.py) y al cerrar el navegador; además,
aunque se use sin parar, a las TOPE_HORAS de haber entrado hay que volver a entrar. La hora de entrada la guarda en la
sesión senales.entrada; una sesión sin la hora de entrada empieza a contar ahora.
"""
from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.utils import timezone

from .senales import ENTRADA


def tope_horas():
    return getattr(settings, 'INVENTARIO_HORAS_SESION', 12)


class TopeDeSesion:
    """Middleware, después de AuthenticationMiddleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            ahora = timezone.now().timestamp()
            entrada = request.session.get(ENTRADA)
            if entrada is None:
                request.session[ENTRADA] = ahora
            elif ahora - entrada > tope_horas() * 3600:
                logout(request)
                return redirect_to_login(request.get_full_path())
        return self.get_response(request)
