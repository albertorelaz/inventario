"""
La entrada con las cuentas del dominio (LDAP o Directorio Activo), con django-auth-ldap. config/settings.py pone
EntradaLDAP en AUTHENTICATION_BACKENDS, detrás de ConBloqueo (el ModelBackend de Django), y sus ajustes salen de lo
que la administración escribe en Ajustes → Dominio (nucleo.Dominio, nucleo/dominio.py; docs/guia/ldap.md). Con el
dominio desactivado no hace nada.

Convive con las cuentas locales:
- Van primero, así que entran aunque el directorio no responda.
- LDAP nunca entra en una cuenta con contraseña del inventario ni en un superusuario, y nunca recibe su contraseña
  (nucleo.acceso.solo_local). Sin esa regla, un «admin» del directorio entraría en el «admin» local con la contraseña
  del dominio (django-auth-ldap busca la cuenta por el usuario sin mirar mayúsculas) y una contraseña local mal escrita
  viajaría al directorio. Con la contraseña mal, esas cuentas solo se buscan en el directorio, sin su contraseña
  (busca_sin_entrar): así la página de entrar es la misma que con cualquier otro usuario, también si no responde.
- Mientras no exista ninguna cuenta, LDAP no deja entrar a nadie: así el primer acceso (o createsuperuser) no
  desaparece con la primera persona que entre con el dominio.
- Los permisos salen solo de ConBloqueo y de los grupos del inventario: has_perm nunca habla con el directorio ni lee
  los ajustes, ni en la web ni en el descubrimiento ni en el proceso de tareas.

Quien entra por primera vez tiene una cuenta nueva sin contraseña del inventario, en «Solo lectura», que se enlaza sola
con su persona por el login (personas/cuentas.py). El permiso de edición («Uso diario») se lo da la administración
(Ajustes → Dominio → Cuentas del dominio) y el dominio no lo toca después. En cada entrada, la cuenta toma del
directorio el nombre, los apellidos y el correo. Una cuenta desactivada en Administración no entra aunque el
directorio diga que sí, y su sesión abierta se corta en la página siguiente; desactivar el dominio corta las de todas.
"""
import logging

from django.core.exceptions import MultipleObjectsReturned, ValidationError
from django_auth_ldap.backend import LDAPBackend, _LDAPUser, ldap_error
from django_auth_ldap.config import LDAPSettings

from descubrimiento.cifrado import NoSeDescifra, SinClave

from . import dominio as configuracion
from .acceso import solo_local
from .models import Dominio

logger = logging.getLogger(__name__)


class EntradaLDAP(LDAPBackend):
    # ningún ajuste de Django se llama así: todos los de django-auth-ldap salen de Ajustes → Dominio (configura)
    settings_prefix = 'INVENTARIO_DOMINIO_NO_ESTA_EN_SETTINGS_'

    def __getstate__(self):
        estado = super().__getstate__()
        estado.pop('_peticion', None)
        return estado

    def configura(self, request):
        """Pone los ajustes de django-auth-ldap con lo que hay en Ajustes → Dominio. False si está desactivado o su
        configuración no se puede usar (la contraseña de la cuenta de búsqueda no se lee con la clave del servidor, o
        no se puede escribir el certificado de la CA en /tmp): entonces, como si el directorio no respondiera. Sin crear
        la fila si falta (entrar no escribe en la base)."""
        dominio = Dominio.objects.filter(pk=1, activo=True).first()
        if dominio is None:
            return False
        try:
            clave = dominio.lee_clave()
            self.settings = LDAPSettings(self.settings_prefix, configuracion.ajustes_ldap(dominio, clave))
        except (SinClave, NoSeDescifra, ValidationError, OSError) as error:
            logger.error('Dominio: no se puede usar su configuración (%s); revisa Ajustes → Dominio',
                         type(error).__name__)
            if request is not None:
                request.ldap_caido = True
            return False
        return True

    def authenticate(self, request, username=None, password=None, **kwargs):
        modelo = self.get_user_model()
        usuario = kwargs.get(modelo.USERNAME_FIELD, username)
        # sin contraseña, nunca: el directorio daría por buena una entrada sin contraseña
        if usuario is None or not password:
            return None
        # sin hablar con el servidor: mientras no hay ninguna cuenta, o con el dominio desactivado
        if not modelo.objects.exists() or not self.configura(request):
            return None
        if any(solo_local(cuenta) for cuenta in modelo.objects.filter(username__iexact=usuario.strip())):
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
        ldap_user.cuenta_nueva = nueva
        return cuenta, nueva

    def authenticate_ldap_user(self, ldap_user, password):
        cuenta = super().authenticate_ldap_user(ldap_user, password)
        if cuenta is None or not cuenta.is_active:
            return None
        nueva = getattr(ldap_user, 'cuenta_nueva', False)
        if nueva and not configuracion.da_solo_lectura(cuenta):
            logger.warning('Dominio: no existe el grupo «%s» (lo crea manage.py prepara_grupos): la cuenta nueva %s '
                           'entra sin permisos', configuracion.SOLO_LECTURA, cuenta.get_username())
        logger.info('Entrada con el dominio: %s%s', cuenta.get_username(), ' (cuenta nueva)' if nueva else '')
        return cuenta

    def get_user(self, user_id):
        # LDAPBackend.get_user no lo mira: así una sesión abierta se corta al desactivar la cuenta (como con
        # ModelBackend) o el dominio
        cuenta = super().get_user(user_id)
        if cuenta is None or not cuenta.is_active or not configuracion.activo():
            return None
        return cuenta

    # Los permisos salen solo de ConBloqueo (ModelBackend) y de los grupos del inventario: estos nunca hablan con el
    # directorio ni leen los ajustes, tampoco en el descubrimiento o en el proceso de tareas
    def has_perm(self, user, perm, obj=None):
        return False

    def has_module_perms(self, user, app_label):
        return False

    def get_all_permissions(self, user, obj=None):
        return set()

    def get_group_permissions(self, user, obj=None):
        return set()


def directorio_caido(sender, context=None, request=None, exception=None, **kwargs):
    """La señal ldap_error de django-auth-ldap: el servidor no responde o dio un error. Al registro, el momento y el tipo
    de error (nunca el usuario ni la contraseña), y la página de entrar lo avisa (request.ldap_caido)."""
    logger.warning('LDAP: error del servidor del directorio (%s): %s', context, type(exception).__name__)
    if request is not None:
        request.ldap_caido = True


ldap_error.connect(directorio_caido, dispatch_uid='nucleo.entrada_ldap.directorio_caido')
