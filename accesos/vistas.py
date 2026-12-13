"""
Las páginas del doble factor (accesos/doble_factor.py):

- Al entrar (segundo_factor): tras la contraseña buena, quien tiene el doble factor aún no ha entrado. La sesión
  guarda solo quién es, con qué forma de entrar, cuándo y adónde iba (espera_el_codigo, con una clave de sesión nueva)
  durante MINUTOS_PARA_EL_CODIGO, y la página pide el código. Con uno bueno, entra (login() de Django) y ve su último
  acceso, como siempre. Un código malo cuenta como un intento fallido de entrar: se apunta igual y lleva al mismo
  bloqueo (accesos/bloqueo.py).
- Mi doble factor (doble_factor, en el menú de cada uno): el alta con el código QR, los códigos de recuperación y
  quitarlo. Para cambiar algo, un código de ahora.
- ObligaDobleFactor: con el doble factor obligatorio (Ajustes → Seguridad), quien entra sin tenerlo solo puede
  activarlo o salir.
"""
import logging
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import load_backend, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.signals import user_login_failed
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from nucleo.acceso import avisa_del_ultimo_acceso, ip_cliente

from . import bloqueo, doble_factor, totp

registro = logging.getLogger('nucleo.acceso')

PENDIENTE = 'accesos_pendiente'
# la marca del alta a medias de esta sesión (doble_factor.secreto_del_alta): solo ella ve su secreto y lo confirma
ALTA = 'accesos_alta'
MINUTOS_PARA_EL_CODIGO = 5


# --- al entrar

def espera_el_codigo(request, usuario, siguiente):
    """La contraseña es buena y la cuenta tiene el doble factor: aún no entra. Guarda en la sesión (con una clave
    nueva) lo justo para entrar después del código y manda a la página del código. Si había otra cuenta dentro en
    este navegador, sale (como haría login() con otra cuenta)."""
    if request.user.is_authenticated:
        logout(request)
    request.session.cycle_key()
    request.session[PENDIENTE] = {'usuario': usuario.pk, 'backend': usuario.backend, 'hora': time.time(),
                                  'siguiente': siguiente}
    registro.info('Contraseña correcta, falta el código del doble factor: usuario=%r ip=%s', usuario.get_username(),
                  ip_cliente(request))
    return redirect('segundo_factor')


def _pendiente(request):
    """(lo guardado, la cuenta) si hay una entrada esperando el código y aún está a tiempo; si no, (None, None) y lo
    borra de la sesión. La cuenta, como la lee Django en cada página (load_backend): desactivada, no vale."""
    pendiente = request.session.get(PENDIENTE)
    if not isinstance(pendiente, dict):
        return None, None
    a_tiempo = time.time() - pendiente.get('hora', 0) <= MINUTOS_PARA_EL_CODIGO * 60
    usuario = None
    if a_tiempo and pendiente.get('backend') in settings.AUTHENTICATION_BACKENDS:
        usuario = load_backend(pendiente['backend']).get_user(pendiente.get('usuario'))
    if usuario is None:
        request.session.pop(PENDIENTE, None)
        return None, None
    return pendiente, usuario


def _falla(request, usuario, motivo):
    """Un código malo: un intento fallido de entrar, como una contraseña mala (lo apunta y lo cuenta
    accesos/senales.py, con la misma señal de Django)."""
    registro.warning('%s: usuario=%r ip=%s', motivo, usuario.get_username(), ip_cliente(request))
    user_login_failed.send(sender=__name__, credentials={'username': usuario.get_username()}, request=request)


def _bloqueado(request):
    request.session.pop(PENDIENTE, None)
    messages.error(request, f'Demasiados intentos fallidos: espera {bloqueo.minutos()} minutos y vuelve a probar. Si '
                            'no has sido tú, avisa a la administración.')
    return redirect('login')


def segundo_factor(request):
    """La página del código, después de la contraseña."""
    if request.user.is_authenticated:
        return redirect('inicio')
    pendiente, usuario = _pendiente(request)
    if pendiente is None:
        if request.method == 'POST':
            messages.warning(request, f'Han pasado más de {MINUTOS_PARA_EL_CODIGO} minutos: vuelve a entrar.')
        return redirect('login')
    error = ''
    if request.method == 'POST':
        nombre, ip = usuario.get_username(), ip_cliente(request)
        if bloqueo.bloqueado(nombre, ip):
            _falla(request, usuario, 'Código del doble factor rechazado (bloqueado)')
            return _bloqueado(request)
        tipo, quedan = doble_factor.comprueba(usuario, request.POST.get('codigo', ''))
        if tipo is not None:
            anterior, fallidos = bloqueo.desde_la_ultima(nombre, timezone.now())
            del request.session[PENDIENTE]
            login(request, usuario, backend=pendiente['backend'])
            avisa_del_ultimo_acceso(request, anterior, fallidos)
            if tipo == doble_factor.RECUPERACION:
                messages.warning(request, f'Has entrado con un código de recuperación (ya no vale). Te quedan {quedan}.'
                                          ' Si has perdido el móvil, quita el doble factor y vuelve a activarlo con '
                                          'el nuevo.')
            siguiente = pendiente.get('siguiente') or ''
            if not url_has_allowed_host_and_scheme(siguiente, {request.get_host()}, request.is_secure()):
                siguiente = reverse(settings.LOGIN_REDIRECT_URL)
            return redirect(siguiente)
        _falla(request, usuario, 'Código del doble factor incorrecto')
        if bloqueo.bloqueado(nombre, ip):
            return _bloqueado(request)
        error = 'Ese código no vale. Escribe el que sale ahora en el móvil (cada uno vale una sola vez).'
    return render(request, 'registration/segundo_factor.html',
                  {'error': error, 'minutos': MINUTOS_PARA_EL_CODIGO}, status=200)


# --- mi doble factor

def qr(texto, borde=4):
    """El código QR del texto, para dibujarlo en la página con un <svg> (sin JavaScript ni imágenes aparte):
    (lado, trazo). El trazo es el «d» de un <path>: un rectángulo por cada tramo de módulos negros de una fila. Solo
    lleva números y letras, y la plantilla lo escapa igual."""
    import segno
    codigo = segno.make(texto, error='m')
    trazo = []
    for y, fila in enumerate(codigo.matrix_iter(scale=1, border=borde)):
        x = 0
        fila = list(fila)
        while x < len(fila):
            if fila[x]:
                largo = 1
                while x + largo < len(fila) and fila[x + largo]:
                    largo += 1
                trazo.append(f'M{x} {y}h{largo}v1h-{largo}z')
                x += largo
            else:
                x += 1
    return codigo.symbol_size(scale=1, border=borde)[0], ''.join(trazo)


def _pagina(request, **contexto):
    usuario = request.user
    doble = doble_factor.del_usuario(usuario)
    contexto.update({'titulo': 'Doble factor', 'doble': doble, 'obligatorio': doble_factor.obligatorio_para(usuario)})
    if doble is None:
        contexto['sin_clave'] = doble_factor.problema()
        if not contexto['sin_clave']:
            secreto, request.session[ALTA] = doble_factor.secreto_del_alta(usuario, request.session.get(ALTA, ''))
            uri = totp.uri(secreto, usuario.get_username())
            contexto['lado'], contexto['trazo'] = qr(uri)
            contexto['secreto'] = ' '.join(secreto[i:i + 4] for i in range(0, len(secreto), 4))
    return render(request, 'accesos/doble_factor.html', contexto)


@login_required
def mi_doble_factor(request):
    return _pagina(request)


def _codigos(request, codigos, titulo):
    """Los códigos de recuperación, una sola vez (la página no se guarda en el navegador: SinCacheConSesion)."""
    return render(request, 'accesos/codigos.html', {'titulo': titulo, 'codigos': codigos})


@require_POST
@login_required
def activar(request):
    if doble_factor.activo(request.user):
        return redirect('doble_factor')
    codigos = doble_factor.activa(request.user, request.POST.get('codigo', ''), request.session.get(ALTA, ''))
    if codigos is None:
        return _pagina(request, error='Ese código no vale. Escribe el que sale ahora en el móvil (si el código QR ha '
                                      'cambiado, vuelve a escanearlo).')
    request.session.pop(ALTA, None)
    return _codigos(request, codigos, 'Doble factor activado')


def _bloqueado_dentro(request):
    """Para cambiar algo con un código, dentro: ¿está bloqueada la cuenta (desde esta IP o desde todas)? Si lo está,
    no se mira el código y se apunta como otro intento fallido. Así, con una sesión robada (sin la contraseña),
    tampoco se pueden probar códigos sin fin: cuentan para el mismo bloqueo que al entrar."""
    usuario = request.user
    if not bloqueo.bloqueado(usuario.get_username(), ip_cliente(request)):
        return False
    _falla(request, usuario, 'Código del doble factor rechazado (bloqueado)')
    messages.error(request, f'Demasiados intentos fallidos: espera {bloqueo.minutos()} minutos y vuelve a probar.')
    return True


@require_POST
@login_required
def otros_codigos(request):
    if not doble_factor.activo(request.user):
        return redirect('doble_factor')
    if _bloqueado_dentro(request):
        return redirect('doble_factor')
    codigos = doble_factor.nuevos_codigos(request.user, request.POST.get('codigo', ''))
    if codigos is None:
        _falla(request, request.user, 'Código del doble factor incorrecto al pedir códigos de recuperación')
        messages.error(request, 'Ese código no vale: no se han cambiado los códigos de recuperación.')
        return redirect('doble_factor')
    return _codigos(request, codigos, 'Códigos de recuperación nuevos')


@require_POST
@login_required
def quitar(request):
    # también si es obligatorio: así se cambia de móvil (ObligaDobleFactor no deja seguir sin activarlo otra vez)
    usuario = request.user
    if _bloqueado_dentro(request):
        return redirect('doble_factor')
    tipo, _ = doble_factor.comprueba(usuario, request.POST.get('codigo', ''))
    if tipo is None:
        _falla(request, usuario, 'Código del doble factor incorrecto al quitarlo')
        messages.error(request, 'Ese código no vale: el doble factor sigue activado.')
        return redirect('doble_factor')
    doble_factor.quita(usuario)
    if doble_factor.obligatorio_para(usuario):
        messages.success(request, 'Doble factor quitado. Es obligatorio para tu cuenta: actívalo otra vez, con el '
                                  'móvil nuevo, para seguir.')
    else:
        messages.success(request, 'Doble factor quitado: ya entras solo con la contraseña.')
    return redirect('doble_factor')


# --- obligatorio

class ObligaDobleFactor:
    """Middleware, después de AuthenticationMiddleware: con el doble factor obligatorio para la cuenta y sin
    activarlo, solo se puede ir a activarlo (y al logo de la cabecera) o salir. Los estáticos los sirve WhiteNoise
    antes."""

    LIBRES = ('doble_factor', 'doble_factor_activar', 'logout', 'nucleo:logo')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        usuario = getattr(request, 'user', None)
        if usuario is not None and usuario.is_authenticated and doble_factor.obligatorio_para(usuario) \
                and request.path not in {reverse(nombre) for nombre in self.LIBRES} \
                and not doble_factor.activo(usuario):
            return redirect('doble_factor')
        return self.get_response(request)

