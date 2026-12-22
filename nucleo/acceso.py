"""
Entrada a la aplicación y "primer acceso".

Primer acceso: mientras no existe ninguna cuenta, la página de entrar ofrece crear la cuenta de administrador
desde el navegador (usuario y contraseña los elige quien la crea). Solo se puede desde las IPs de
INVENTARIO_PRIMER_ACCESO (el PC del administrador) y desaparece en cuanto existe la primera cuenta.

Entrar: quien prueba contraseñas queda bloqueado un rato (accesos/bloqueo.py) y cada entrada, buena o no, se apunta
(accesos/senales.py). Al entrar, cada uno ve cuándo fue su último acceso y cuántos intentos fallidos ha habido con su
usuario desde entonces (ENS op.acc.6).

Con el dominio activo (Ajustes → Dominio) también se entra con las cuentas del dominio (nucleo/entrada_ldap.py), detrás
de las locales. Esas cuentas no tienen contraseña del inventario: la página de entrar lo dice, avisa si el directorio no
responde, y la de cambiar mi contraseña las manda a Inicio (CambiarContrasena), porque la suya se cambia en el dominio.

Con el doble factor (accesos/doble_factor.py), la contraseña buena aún no deja entrar: falta el código del móvil, en
otra página (accesos/vistas.py). Vale igual para las cuentas del dominio. El admin de Django no tiene página de entrar
propia: /admin/login/ manda aquí (config/urls.py), para que nadie entre por ella solo con la contraseña.
"""
import logging

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.db import connection, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone

from .proxy import viene_del_proxy

# el candado de PostgreSQL del primer acceso: dos peticiones a la vez no crean dos cuentas
CANDADO_PRIMER_ACCESO = 7_314_001
registro_acceso = logging.getLogger('nucleo.acceso')


def ip_cliente(request):
    """IP real del navegador. Si la petición viene del proxy (nucleo/proxy.py), la última de X-Forwarded-For: la pone
    el proxy (las anteriores, si las hay, las puede inventar el cliente); si no, la de quien se conecta."""
    reenviada = request.META.get('HTTP_X_FORWARDED_FOR', '') if viene_del_proxy(request) else ''
    return reenviada.split(',')[-1].strip() if reenviada else request.META.get('REMOTE_ADDR', '')


def ips_primer_acceso():
    return getattr(settings, 'INVENTARIO_PRIMER_ACCESO', [])


def primer_acceso_posible(request):
    return not get_user_model().objects.exists() and ip_cliente(request) in ips_primer_acceso()


def solo_local(cuenta):
    """Las cuentas en las que nunca se entra con LDAP (nucleo/entrada_ldap.py): las que tienen contraseña del inventario
    y los superusuarios. Entran con su contraseña del inventario y LDAP nunca la recibe."""
    return cuenta.has_usable_password() or cuenta.is_superuser


def entra_con_ldap(cuenta):
    """True si la cuenta entra con la contraseña del dominio: las que no tienen contraseña del inventario y no son
    superusuario (sin contraseña del inventario no hay nada que cambiar aquí). Sin consultar la base ni el
    directorio."""
    return getattr(cuenta, 'is_authenticated', False) and not solo_local(cuenta)


class EntrarFormulario(AuthenticationForm):
    """El de Django; si quien entra está bloqueado, lo dice (y cuánto esperar) en vez de «usuario o contraseña»."""
    bloqueado = False

    def clean(self):
        from accesos import bloqueo
        try:
            return super().clean()
        except forms.ValidationError:
            if bloqueo.bloqueado(self.cleaned_data.get('username'), ip_cliente(self.request)):
                self.bloqueado = True
                raise forms.ValidationError(
                    f'Demasiados intentos fallidos: espera {bloqueo.minutos()} minutos y vuelve a probar (mientras, '
                    'tampoco vale la contraseña buena). Si no has sido tú, avisa a la administración.',
                    code='bloqueado') from None
            raise


class Entrar(LoginView):
    template_name = 'registration/login.html'
    authentication_form = EntrarFormulario

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['sin_cuentas'] = not get_user_model().objects.exists()
        ctx['primer_acceso'] = primer_acceso_posible(self.request)
        # con el dominio: el aviso de que se entra con la cuenta del dominio y, si el directorio no ha respondido al
        # entrar, el de que las cuentas locales sí pueden (la marca la pone nucleo.entrada_ldap.directorio_caido en la
        # petición, que AuthenticationForm pasa a authenticate; con una cuenta local y la contraseña mal también se
        # busca en el directorio, así que el aviso no depende del usuario). Nunca si el usuario existe ni en qué grupos
        # está
        from .dominio import activo
        ctx['ldap'] = activo()
        ctx['ldap_caido'] = getattr(self.request, 'ldap_caido', False)
        return ctx

    def form_valid(self, form):
        from accesos import doble_factor
        from accesos.bloqueo import desde_la_ultima
        # con el doble factor, la contraseña buena no basta: aún no entra, falta el código (accesos/vistas.py)
        if doble_factor.activo(form.get_user()):
            from accesos.vistas import espera_el_codigo
            return espera_el_codigo(self.request, form.get_user(), self.get_success_url())
        anterior, fallidos = desde_la_ultima(form.get_user().get_username(), timezone.now())
        respuesta = super().form_valid(form)
        avisa_del_ultimo_acceso(self.request, anterior, fallidos)
        return respuesta


def avisa_del_ultimo_acceso(request, anterior, fallidos):
    """Al entrar: cuándo fue su último acceso y cuántos intentos fallidos ha habido desde entonces (los da
    accesos.bloqueo.desde_la_ultima, antes de entrar)."""
    if anterior:
        texto = f'Tu último acceso fue el {timezone.localtime(anterior):%d/%m/%Y a las %H:%M}.'
        if fallidos:
            texto += (f' Desde entonces ha habido {fallidos} intento{"s" if fallidos != 1 else ""} fallido'
                      f'{"s" if fallidos != 1 else ""} de entrar con tu usuario: si no has sido tú, avisa a la '
                      'administración.')
        (messages.warning if fallidos else messages.info)(request, texto)


class CambiarContrasena(PasswordChangeView):
    """Cambiar mi contraseña. Las cuentas del dominio (entra_con_ldap) no tienen contraseña del inventario: la suya se
    cambia en el dominio, así que van a Inicio con un aviso. Las demás, como la de Django, pero la contraseña actual
    mala es un intento fallido de entrar: se apunta y cuenta para el mismo bloqueo (accesos/senales.py), y con la cuenta
    bloqueada no se mira. Así, con una sesión abierta ajena (sin la contraseña), tampoco se pueden probar contraseñas
    sin fin; el proxy, además, limita esta página como la de entrar (docker/proxy/nginx.conf)."""

    def dispatch(self, request, *args, **kwargs):
        # primero is_authenticated: AnonymousUser no tiene has_usable_password (y va a la página de entrar)
        if request.user.is_authenticated and entra_con_ldap(request.user):
            messages.info(request, 'Tu cuenta entra con tu usuario del dominio: la contraseña se cambia en el dominio, '
                                   'no aquí.')
            return redirect('inicio')
        return super().dispatch(request, *args, **kwargs)

    def _falla(self, motivo):
        from django.contrib.auth.signals import user_login_failed
        usuario = self.request.user.get_username()
        registro_acceso.warning('%s: usuario=%r ip=%s', motivo, usuario, ip_cliente(self.request))
        user_login_failed.send(sender=__name__, credentials={'username': usuario}, request=self.request)

    def post(self, request, *args, **kwargs):
        from accesos import bloqueo
        if bloqueo.bloqueado(request.user.get_username(), ip_cliente(request)):
            self._falla('Cambio de contraseña rechazado (bloqueado)')
            messages.error(request, f'Demasiados intentos fallidos: espera {bloqueo.minutos()} minutos y vuelve a '
                                    'probar.')
            return redirect('password_change')
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        if form.has_error('old_password', 'password_incorrect'):
            self._falla('Contraseña actual mala al cambiarla')
        return super().form_invalid(form)


class PrimerAccesoFormulario(forms.Form):
    usuario = forms.CharField(label='Usuario', max_length=150, help_text='Por ejemplo nombre.apellido')
    nombre = forms.CharField(label='Nombre', max_length=150, required=False)
    clave1 = forms.CharField(label='Contraseña', widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
                             help_text='Al menos 10 caracteres; ni solo números ni una contraseña muy común.')
    clave2 = forms.CharField(label='Repite la contraseña', widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def clean(self):
        datos = super().clean()
        if datos.get('clave1') and datos.get('clave1') != datos.get('clave2'):
            raise forms.ValidationError('Las dos contraseñas no coinciden.')
        if datos.get('clave1'):
            usuario = get_user_model()(username=datos.get('usuario', ''), first_name=datos.get('nombre', ''))
            password_validation.validate_password(datos['clave1'], usuario)
        return datos


def primer_acceso(request):
    if get_user_model().objects.exists():
        return redirect('login')
    if ip_cliente(request) not in ips_primer_acceso():
        return HttpResponseForbidden('El primer acceso solo se puede hacer desde el PC del administrador.')
    formulario = PrimerAccesoFormulario(request.POST or None)
    if request.method == 'POST' and formulario.is_valid():
        datos = formulario.cleaned_data
        with transaction.atomic():
            # dos a la vez: la segunda espera aquí a que acabe la primera y ya ve su cuenta
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_xact_lock(%s)', [CANDADO_PRIMER_ACCESO])
            if get_user_model().objects.exists():
                return redirect('login')
            usuario = get_user_model().objects.create_superuser(
                username=datos['usuario'].strip(), email='', password=datos['clave1'],
                first_name=datos.get('nombre', '').strip())
        # con dos maneras de entrar (las cuentas locales y el dominio), login() pide cuál: la de las locales, la de
        # esta cuenta (si no, ValueError y la página daba un error)
        login(request, usuario, backend='accesos.backend.ConBloqueo')
        messages.success(request, f'Cuenta «{usuario.username}» creada. Ya estás dentro; los demás usuarios se crean '
                                  f'en Administración → Usuarios y permisos.')
        return redirect('inicio')
    return render(request, 'registration/primer_acceso.html', {'form': formulario})
