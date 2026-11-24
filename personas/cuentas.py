"""
La cuenta en el inventario de cada persona: la cuenta de la aplicación con la que entra, para saber qué persona
es quien entrega un préstamo o cambia algo.

Se enlaza sola cuando el usuario de la cuenta es su login (sin mayúsculas), y solo en estos momentos: al dar de alta la
persona o cambiarle el login (Contacto.save) y al crear una cuenta o cambiarle el usuario (las señales de abajo). Nunca
al cargar datos tal cual (loaddata: raw). Lo ya enlazado no se toca: si se quita a mano, no se vuelve a enlazar sola
hasta que cambie el login o el usuario. Con dos candidatas (dos cuentas cuyo usuario solo cambia en mayúsculas) no se
enlaza ninguna, y una cuenta que ya es de otra persona no se le da a esta.

Solo la cambia a mano quien gestiona las cuentas (PERMISO): a los demás no les sale en el formulario y la ven en la
ficha.
"""
from django.contrib.auth import get_user_model
from django.urls import NoReverseMatch, reverse
from django.utils.html import format_html

PERMISO = 'auth.change_user'


def puede_cambiarla(usuario):
    return usuario is not None and usuario.has_perm(PERMISO)


def texto(cuenta):
    """Cómo se ve una cuenta: su usuario y, si lo tiene, su nombre («lucia.pruebas (Lucía Pruebas)»)."""
    nombre = cuenta.get_full_name()
    return f'{cuenta.get_username()} ({nombre})' if nombre else cuenta.get_username()


def html(cuenta, usuario):
    """En la ficha: enlazada a su página de Administración para quien puede verla allí; para los demás, su texto."""
    if usuario is not None and usuario.is_staff and (usuario.has_perm('auth.view_user') or usuario.has_perm(PERMISO)):
        try:
            return format_html('<a href="{}">{}</a>', reverse('admin:auth_user_change', args=[cuenta.pk]), texto(cuenta))
        except NoReverseMatch:
            pass
    return texto(cuenta)


def libres(persona):
    """Las cuentas que se le pueden dar a una persona: las que no son de otra (y la suya, si la tiene)."""
    from .models import Contacto
    otras = Contacto.objects.exclude(cuenta=None)
    if persona.pk:
        otras = otras.exclude(pk=persona.pk)
    return get_user_model().objects.exclude(pk__in=otras.values('cuenta')).order_by('username')


def cuenta_de(login, persona=None):
    """La cuenta que le toca a una persona con ese login: la única cuyo usuario es ese login, sin mayúsculas, si no es
    ya de otra persona. None si no hay ninguna, si hay dos o si ya es de otra."""
    from .models import Contacto
    if not login:
        return None
    candidatas = list(get_user_model().objects.filter(username__iexact=login.strip())[:2])
    if len(candidatas) != 1:
        return None
    otras = Contacto.objects.filter(cuenta=candidatas[0])
    if persona is not None and persona.pk:
        otras = otras.exclude(pk=persona.pk)
    return None if otras.exists() else candidatas[0]


def persona_de(cuenta):
    """La persona que le toca a una cuenta: la que tiene por login su usuario, sin mayúsculas, y aún no tiene cuenta.
    None si no hay ninguna, si la cuenta ya es de alguien o si hay otra cuenta con el mismo usuario (dos candidatas)."""
    from .models import Contacto
    usuario = cuenta.get_username()
    if not usuario or Contacto.objects.filter(cuenta=cuenta).exists():
        return None
    if get_user_model().objects.filter(username__iexact=usuario).exclude(pk=cuenta.pk).exists():
        return None
    return Contacto.objects.filter(login__iexact=usuario, cuenta=None).first()


def antes_de_guardar(sender, instance, raw=False, update_fields=None, **kwargs):
    """pre_save de las cuentas: el usuario que tenía (para saber si cambia). Lo que no toca el usuario (la fecha del
    último acceso, que se guarda en cada entrada) no lo lee."""
    instance._usuario_antes = None
    if raw or not instance.pk or (update_fields is not None and 'username' not in update_fields):
        return
    instance._usuario_antes = (sender._default_manager.filter(pk=instance.pk)
                               .values_list('username', flat=True).first())


def al_guardar(sender, instance, created=False, raw=False, **kwargs):
    """post_save de las cuentas: al crear una o cambiarle el usuario, se enlaza con su persona (persona_de)."""
    if raw:
        return
    antes = getattr(instance, '_usuario_antes', None)
    if not created and (antes is None or antes.lower() == (instance.get_username() or '').lower()):
        return
    persona = persona_de(instance)
    if persona is not None:
        persona.cuenta = instance
        persona.save(update_fields=['cuenta', 'modificado'])
