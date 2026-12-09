"""
La entrada con las cuentas del dominio en AUTHENTICATION_BACKENDS (config/settings.py), detrás de las cuentas locales
(docs/guia/ldap.md). Con el dominio desactivado en Ajustes → Dominio no hace nada, y sin cargar python-ldap: ni al
entrar, ni en cada página, ni en los permisos. Con él activado, la entrada la hace EntradaLDAP (nucleo/entrada_ldap.py,
con django-auth-ldap), que solo se carga entonces.

Los permisos salen solo de ConBloqueo (el ModelBackend de Django) y de los grupos del inventario: esta entrada no da
ninguno (los de BaseBackend: ninguno) y nunca habla con el directorio, ni en la web ni en el descubrimiento ni en el
proceso de tareas.
"""
import logging

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import BaseBackend

from .dominio import activo

logger = logging.getLogger(__name__)


class EntradaDominio(BaseBackend):

    def authenticate(self, request, username=None, password=None, **kwargs):
        # sin contraseña, nunca (el directorio daría por buena una entrada sin contraseña); y sin cargar python-ldap ni
        # hablar con el directorio con el dominio desactivado, o mientras no exista ninguna cuenta (así el primer acceso
        # no desaparece con la primera persona que entre con el dominio)
        if username is None or not password or not activo() or not get_user_model().objects.exists():
            return None
        try:
            from .entrada_ldap import EntradaLDAP
        except ImportError:
            logger.error('Dominio: falta python-ldap (llega con django-auth-ldap): no se puede entrar con el dominio')
            if request is not None:
                request.ldap_caido = True
            return None
        return EntradaLDAP().authenticate(request, username=username, password=password, **kwargs)

    def get_user(self, user_id):
        """La cuenta de una sesión abierta con el dominio, sin hablar con el directorio: se corta en la página
        siguiente si se desactiva la cuenta (como con ModelBackend) o el dominio."""
        if not activo():
            return None
        cuenta = get_user_model()._default_manager.filter(pk=user_id).first()
        return cuenta if cuenta is not None and cuenta.is_active else None
