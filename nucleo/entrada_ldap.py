"""
La entrada con las cuentas de la red (LDAP o Directorio Activo), con django-auth-ldap. Solo con INVENTARIO_LDAP=1:
entonces config/settings.py pone EntradaLDAP en AUTHENTICATION_BACKENDS, detrás de ModelBackend, con los ajustes de
config/ajustes_ldap.py (docs/guia/ldap.md).

Convive con las cuentas locales:
- Van primero, así que entran aunque el servidor LDAP no responda.
- LDAP nunca entra en una cuenta con contraseña del inventario ni en un superusuario, y nunca recibe su contraseña
  (nucleo.acceso.solo_local). Sin esa regla, un «admin» del directorio entraría en el «admin» local con la contraseña
  de la red (django-auth-ldap busca la cuenta por el usuario sin mirar mayúsculas) y una contraseña local mal escrita
  viajaría al servidor LDAP. Con la contraseña mal, esas cuentas solo se buscan en el directorio, sin su contraseña
  (busca_sin_entrar): así la página de entrar es la misma que con cualquier otro usuario, también si no responde.
- Mientras no exista ninguna cuenta, LDAP no deja entrar a nadie: así el primer acceso (o createsuperuser) no
  desaparece con la primera persona que entre por la red.
- Los permisos salen solo de ModelBackend y de los grupos del inventario: has_perm nunca habla con el servidor LDAP
  (lo que no ponen los ajustes, en config/ajustes_ldap.py, lo explica), ni en la web ni en el descubrimiento ni en el
  proceso de tareas.

Quien entra por primera vez tiene una cuenta nueva sin contraseña del inventario, que se enlaza sola con su persona por
el login (personas/cuentas.py). En cada entrada, la cuenta toma de la red el nombre, los apellidos y el correo, y
los grupos del inventario que nombra INVENTARIO_LDAP_GRUPOS (sincroniza_grupos). Una cuenta desactivada en
Administración no entra aunque la red diga que sí, y su sesión abierta se corta en la página siguiente.
"""
import logging

import ldap
from django.conf import settings
from django.contrib.auth.models import Group
from django.core.exceptions import MultipleObjectsReturned
from django_auth_ldap.backend import LDAPBackend, _LDAPUser, ldap_error
from django_auth_ldap.config import LDAPGroupQuery

from .acceso import solo_local

logger = logging.getLogger(__name__)


class EntradaLDAP(LDAPBackend):

    def __getstate__(self):
        estado = super().__getstate__()
        estado.pop('_peticion', None)
        return estado

    def authenticate(self, request, username=None, password=None, **kwargs):
        modelo = self.get_user_model()
        usuario = kwargs.get(modelo.USERNAME_FIELD, username)
        if usuario is None:
            return None
        # sin hablar con el servidor: mientras no hay ninguna cuenta, o si la de ese usuario es solo local
        if not modelo.objects.exists():
            return None
        if any(solo_local(cuenta) for cuenta in modelo.objects.filter(username__iexact=usuario.strip())):
            if password:
                self.busca_sin_entrar(request, usuario)
            return None
        self._peticion = request
        return super().authenticate(request, username=username, password=password, **kwargs)

    def busca_sin_entrar(self, request, usuario):
        """Una cuenta local (o un superusuario) con la contraseña mal: la busca en el directorio con la cuenta de
        búsqueda, como a cualquier otro usuario, pero sin su contraseña y sin entrar. Así la página de entrar no dice
        qué usuarios son cuentas locales: si el directorio no responde, sale el mismo aviso (y se tarda lo mismo) que
        con cualquier otro usuario. Solo lee; los errores van por la señal ldap_error, como los de la entrada."""
        _LDAPUser(self, username=usuario.strip(), request=request).dn

    def get_or_build_user(self, username, ldap_user):
        # la misma regla con la cuenta que encuentra, por si cambió entretanto
        try:
            cuenta, nueva = super().get_or_build_user(username, ldap_user)
        except MultipleObjectsReturned:
            raise ldap_user.AuthenticationFailed('hay varias cuentas con ese usuario (solo cambian en mayúsculas)')
        if nueva and not self.get_user_model().objects.exists():
            raise ldap_user.AuthenticationFailed('todavía no hay ninguna cuenta')
        if not nueva and solo_local(cuenta):
            raise ldap_user.AuthenticationFailed('la cuenta tiene contraseña del inventario o es superusuario')
        return cuenta, nueva

    def authenticate_ldap_user(self, ldap_user, password):
        cuenta = super().authenticate_ldap_user(ldap_user, password)
        if cuenta is None or not cuenta.is_active:
            return None
        try:
            grupos = sincroniza_grupos(cuenta, ldap_user)
        except ldap.LDAPError as error:
            # sin saber sus grupos no entra (como hace django-auth-ldap cuando copia los grupos)
            ldap_error.send(type(self), context='sincroniza_grupos', user=cuenta,
                            request=getattr(self, '_peticion', None), exception=error)
            return None
        logger.info('Entrada con LDAP: %s (%s)', cuenta.get_username(), ', '.join(grupos) or 'sin grupos de la lista')
        return cuenta

    def get_user(self, user_id):
        # LDAPBackend.get_user no lo mira: así una sesión abierta se corta al desactivar la cuenta, como con ModelBackend
        cuenta = super().get_user(user_id)
        return cuenta if cuenta is not None and cuenta.is_active else None

    # has_perm, get_all_permissions y get_group_permissions son los de LDAPBackend: sin FIND_GROUP_PERMS ni
    # AUTHORIZE_ALL_USERS dan vacío sin hablar con el servidor, y los permisos salen de ModelBackend


def grupo_del_inventario(nombre):
    """El grupo del inventario con ese nombre, sin mirar mayúsculas (si hay varios, el que se escribe igual); None si no
    hay ninguno. También lo usa manage.py prueba_ldap."""
    candidatos = list(Group.objects.filter(name__iexact=nombre))
    return next((g for g in candidatos if g.name == nombre), candidatos[0] if len(candidatos) == 1 else None)


def en_la_red(ldap_user, dns):
    """Si la persona está en alguno de esos grupos de la red (con los anidados, según el tipo de grupos). Pregunta al
    directorio, solo para leer. También lo usa manage.py prueba_ldap."""
    return any(LDAPGroupQuery(dn).resolve(ldap_user) for dn in dns)


def sincroniza_grupos(cuenta, ldap_user):
    """Pone y quita a la cuenta los grupos del inventario que nombra INVENTARIO_LDAP_GRUPOS, según esté o no la persona
    en alguno de sus grupos de la red (con los anidados, según el tipo de grupos). Los grupos que la lista no nombra no
    se tocan, los que nombra y no existen en el inventario no se crean (aviso en el registro), y LDAP nunca toca «Es
    staff» ni «Es superusuario». Devuelve los nombres de los grupos de la lista que tiene ahora."""
    poner, quitar = [], []
    for nombre, dns in getattr(settings, 'INVENTARIO_LDAP_GRUPOS', {}).items():
        grupo = grupo_del_inventario(nombre)
        if grupo is None:
            logger.warning('LDAP: el grupo «%s» de INVENTARIO_LDAP_GRUPOS no existe en el inventario (o hay varios que '
                           'solo cambian en mayúsculas); no se crea: se crea en Administración', nombre)
            continue
        (poner if en_la_red(ldap_user, dns) else quitar).append(grupo)
    if poner:
        cuenta.groups.add(*poner)
    if quitar:
        cuenta.groups.remove(*quitar)
    return sorted(g.name for g in poner)


def directorio_caido(sender, context=None, request=None, exception=None, **kwargs):
    """La señal ldap_error de django-auth-ldap: el servidor no responde o dio un error. Al registro, el momento y el tipo
    de error (nunca el usuario ni la contraseña), y la página de entrar lo avisa (request.ldap_caido)."""
    logger.warning('LDAP: error del servidor del directorio (%s): %s', context, type(exception).__name__)
    if request is not None:
        request.ldap_caido = True


ldap_error.connect(directorio_caido, dispatch_uid='nucleo.entrada_ldap.directorio_caido')
