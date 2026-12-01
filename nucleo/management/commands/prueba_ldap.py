"""
manage.py prueba_ldap [usuario]: comprueba la entrada con las cuentas de la red (LDAP o Directorio Activo) sin crear ni
cambiar nada (docs/guia/ldap.md).

- Sin usuario: el servidor (si conecta, con qué cifrado y si entra la cuenta de búsqueda) y los grupos de
  INVENTARIO_LDAP_GRUPOS: si su DN existe en el directorio, si está dentro de INVENTARIO_LDAP_BASE_GRUPOS y si existe
  el grupo del inventario.
- Con usuario: lo que pasaría si entrara: su DN, su nombre y su correo, sus grupos de la red, los grupos del inventario
  que le daría y si puede entrar o por qué no. Sale con 1 si no puede.

No pide ni recibe contraseñas y no crea ni cambia ninguna cuenta (nunca populate_user, que la crearía). En el directorio
solo lee, con la cuenta de búsqueda, como al entrar: busca y compara. Esa cuenta tiene que ser de solo lectura
(decisiones del dueño, «Solo lectura hacia los demás equipos»), y la orden lo recuerda al acabar.

Usa los atributos de solo lectura de django_auth_ldap.backend._LDAPUser (connection, dn, attrs y group_dns): son
privados, pero la versión está fijada en requirements.txt (<6) y nucleo/tests_ldap.py los prueba con un slapd.
"""
import sys

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from nucleo.acceso import solo_local

DESACTIVADO = 'LDAP no está activado (INVENTARIO_LDAP=1 en el .env; docs/guia/ldap.md)'
SOLO_LECTURA = ('La cuenta de búsqueda tiene que ser de solo lectura: sin permisos de escritura en el directorio '
                '(docs/guia/ldap.md)')

# qué revisar según el error del servidor (el nombre del error de python-ldap)
_SIN_PERMISO = ('el servidor no deja buscar así: revisa INVENTARIO_LDAP_CUENTA y que pueda leer las personas y los '
                'grupos')
QUE_REVISAR = {
    'SERVER_DOWN': 'No se puede conectar: revisa INVENTARIO_LDAP_SERVIDOR, que el cortafuegos deje salir hacia el '
                   'servidor y, con ldaps://, INVENTARIO_LDAP_CA',
    'CONNECT_ERROR': 'No se ha podido cifrar la conexión: revisa INVENTARIO_LDAP_CA (la CA que firma el certificado '
                     'del servidor) y que el nombre del servidor sea el de su certificado',
    'TIMEOUT': 'El servidor no ha contestado a tiempo',
    'INVALID_CREDENTIALS': 'La cuenta de búsqueda no entra: revisa INVENTARIO_LDAP_CUENTA e INVENTARIO_LDAP_CLAVE',
    'INAPPROPRIATE_AUTH': f'La cuenta de búsqueda no entra: {_SIN_PERMISO}',
    'INSUFFICIENT_ACCESS': _SIN_PERMISO.capitalize(),
    'STRONG_AUTH_REQUIRED': _SIN_PERMISO.capitalize(),
    'CONFIDENTIALITY_REQUIRED': _SIN_PERMISO.capitalize(),
    'UNWILLING_TO_PERFORM': _SIN_PERMISO.capitalize(),
}


def _partes(dn):
    """Un DN como lista de sus partes, sin mayúsculas, para compararlo con otro."""
    import ldap
    return [sorted((atributo.lower(), valor.lower()) for atributo, valor, _ in parte) for parte in ldap.dn.str2dn(dn)]


def dentro_de(dn, base):
    """Si el DN está dentro de la base (o es la base): sus últimas partes son las de la base."""
    dn, base = _partes(dn), _partes(base)
    return len(dn) >= len(base) and dn[len(dn) - len(base):] == base


class Command(BaseCommand):
    help = ('Comprueba la entrada con LDAP (el servidor, la cuenta de búsqueda y los grupos) o, con un usuario, lo que '
            'pasaría si entrara. No pide contraseñas, no crea cuentas y no escribe en el directorio.')

    def add_arguments(self, parser):
        parser.add_argument('usuario', nargs='?', default='',
                            help='El usuario con el que entraría, sin el dominio. Sin él, se comprueban el servidor y '
                                 'los grupos.')

    def handle(self, *args, usuario='', **opciones):
        if not getattr(settings, 'INVENTARIO_LDAP', False):
            raise CommandError(DESACTIVADO)
        import ldap
        from django_auth_ldap.backend import _LDAPUser, ldap_error

        from nucleo.entrada_ldap import EntradaLDAP

        usuario = (usuario or '').strip()
        self.errores = []
        # django-auth-ldap no lanza los errores de la búsqueda de la persona: los manda con la señal ldap_error
        ldap_error.connect(self.apunta, weak=False, dispatch_uid='nucleo.prueba_ldap')
        try:
            persona = _LDAPUser(EntradaLDAP(), username=usuario)
            self.servidor(persona)
            puede = self.persona(persona, usuario) if usuario else self.grupos(persona)
        except ldap.LDAPError as error:
            raise CommandError(self.explica(error)) from None
        finally:
            ldap_error.disconnect(dispatch_uid='nucleo.prueba_ldap')
        self.stdout.write(SOLO_LECTURA)
        if not puede and usuario:
            sys.exit(1)

    def apunta(self, sender, context=None, exception=None, **kwargs):
        self.errores.append(exception)

    def sin_errores(self):
        if self.errores:
            raise self.errores[0]

    def explica(self, error):
        """El error del servidor: su tipo, lo que dice y qué revisar, nunca la clave de la cuenta de búsqueda."""
        datos = error.args[0] if error.args and isinstance(error.args[0], dict) else {}
        detalle = '; '.join(str(datos[clave]) for clave in ('desc', 'info') if datos.get(clave))
        tipo = type(error).__name__
        texto = f'El servidor LDAP ha dado un error: {tipo}' + (f' ({detalle})' if detalle else '') + '.'
        if tipo in QUE_REVISAR:
            texto += f' {QUE_REVISAR[tipo]}.'
        texto += ' (docs/guia/ldap.md)'
        clave = getattr(settings, 'AUTH_LDAP_BIND_PASSWORD', '')
        return texto.replace(clave, '…') if clave else texto

    def servidor(self, persona):
        import ldap
        ajustes = persona.settings
        self.stdout.write(f'Servidor: {ajustes.SERVER_URI}')
        # conecta, cifra (comprobando el certificado) y entra con la cuenta de búsqueda, o sin cuenta
        conexion = persona.connection
        try:
            cifrado = f' ({conexion.get_option(ldap.OPT_X_TLS_VERSION)}, {conexion.get_option(ldap.OPT_X_TLS_CIPHER)})'
        except (ValueError, ldap.LDAPError):
            cifrado = ''
        ca = ajustes.CONNECTION_OPTIONS.get(ldap.OPT_X_TLS_CACERTFILE, '')
        self.stdout.write(f'- Conecta con {"StartTLS" if ajustes.START_TLS else "LDAPS"}{cifrado} y el certificado del '
                          f'servidor vale (comprobado con {ca}).')
        if ajustes.BIND_DN:
            self.stdout.write(f'- La cuenta de búsqueda {ajustes.BIND_DN} entra.')
        else:
            self.stdout.write('- Sin cuenta de búsqueda (INVENTARIO_LDAP_CUENTA vacía): se busca sin entrar, y el '
                              'servidor lo deja.')

    def grupos(self, persona):
        """Los grupos de INVENTARIO_LDAP_GRUPOS. Devuelve si está todo en orden."""
        import ldap

        from nucleo.entrada_ldap import grupo_del_inventario
        ajustes = persona.settings
        conexion = persona.connection
        base, filtro = ajustes.GROUP_SEARCH.base_dn, ajustes.GROUP_SEARCH.filterstr
        revisar = 0
        self.stdout.write(f'Grupos de INVENTARIO_LDAP_GRUPOS (INVENTARIO_LDAP_BASE_GRUPOS: {base}):')
        for nombre, dns in settings.INVENTARIO_LDAP_GRUPOS.items():
            if grupo_del_inventario(nombre) is None:
                revisar += 1
                self.stdout.write(self.style.WARNING(
                    f'- «{nombre}»: no existe en el inventario (o hay varios que solo cambian en mayúsculas). Créalo '
                    f'en Administración (LDAP no lo crea) o quítalo de INVENTARIO_LDAP_GRUPOS.'))
            else:
                self.stdout.write(f'- «{nombre}»: existe en el inventario.')
            for dn in dns:
                problemas = []
                try:
                    existe = [e for e in conexion.search_s(dn, ldap.SCOPE_BASE, '(objectClass=*)', ['1.1']) if e[0]]
                except (ldap.NO_SUCH_OBJECT, ldap.REFERRAL):
                    existe = []
                if not existe:
                    problemas.append('no existe en el directorio (o la cuenta de búsqueda no lo ve)')
                elif not [e for e in conexion.search_s(dn, ldap.SCOPE_BASE, filtro, ['1.1']) if e[0]]:
                    problemas.append(f'existe en el directorio, pero no es del tipo de INVENTARIO_LDAP_TIPO_GRUPOS '
                                     f'(no cumple {filtro})')
                if not dentro_de(dn, base):
                    problemas.append('está fuera de INVENTARIO_LDAP_BASE_GRUPOS, donde se buscan los grupos')
                if problemas:
                    revisar += 1
                    self.stdout.write(self.style.WARNING(f'  · {dn}: {"; ".join(problemas)}.'))
                else:
                    self.stdout.write(f'  · {dn}: existe en el directorio y está dentro de '
                                      f'INVENTARIO_LDAP_BASE_GRUPOS.')
        self.stdout.write('Todo en orden.' if not revisar else
                          self.style.WARNING(f'Hay {revisar} {"cosa" if revisar == 1 else "cosas"} que revisar.'))
        return not revisar

    def persona(self, persona, usuario):
        """Lo que pasaría si entrara ese usuario. Devuelve si puede entrar."""
        from nucleo.entrada_ldap import en_la_red, grupo_del_inventario
        ajustes = persona.settings
        dn = persona.dn
        self.sin_errores()
        datos = []
        porque_no = []
        if dn is None:
            busqueda = ajustes.USER_SEARCH
            datos.append(f'- En el directorio: no está con el filtro {busqueda.filterstr} debajo de '
                         f'{busqueda.base_dn}.')
            porque_no.append('no está en el directorio con ese filtro (INVENTARIO_LDAP_FILTRO, debajo de '
                             'INVENTARIO_LDAP_BASE), o el filtro da más de una entrada')
        else:
            atributos = persona.attrs or {}
            mapa = ajustes.USER_ATTR_MAP

            def valor(campo):
                valores = atributos.get(mapa.get(campo, ''), [])
                return valores[0] if valores else ''

            nombre = ' '.join(v for v in (valor('first_name'), valor('last_name')) if v)
            red = sorted(persona.group_dns)
            cumple = ajustes.REQUIRE_GROUP.resolve(persona)
            daria, no_existen = [], []
            for grupo, dns in settings.INVENTARIO_LDAP_GRUPOS.items():
                if en_la_red(persona, dns):
                    (daria if grupo_del_inventario(grupo) is not None else no_existen).append(grupo)
            self.sin_errores()
            datos += [f'- En el directorio: {dn}',
                      f'- Nombre: {nombre or "(sin nombre)"}',
                      f'- Correo: {valor("email") or "(sin correo)"}',
                      f'- Grupos de la red: {"; ".join(red) or "ninguno"}',
                      f'- Grupos del inventario que le daría LDAP: {", ".join(daria) or "ninguno"}']
            if no_existen:
                datos.append(f'- No se le darían porque no existen en el inventario: {", ".join(no_existen)}')
            if not cumple:
                porque_no.append('no está en ningún grupo de la red de INVENTARIO_LDAP_GRUPOS')

        modelo = get_user_model()
        cuentas = list(modelo.objects.filter(username__iexact=usuario).order_by('pk'))
        datos.append(f'- Cuenta en el inventario: {self.cuentas(usuario, cuentas)}')
        if not modelo.objects.exists():
            porque_no.append('todavía no hay ninguna cuenta en el inventario: LDAP no deja entrar a nadie hasta que '
                             'exista la primera (la de administrador)')
        if any(solo_local(cuenta) for cuenta in cuentas):
            porque_no.append('hay una cuenta local con contraseña del inventario o un superusuario con ese usuario: '
                             'entra con la contraseña del inventario, nunca con la de la red')
        elif len(cuentas) > 1:
            porque_no.append('hay varias cuentas con ese usuario que solo cambian en mayúsculas')
        elif cuentas and not cuentas[0].is_active:
            porque_no.append('su cuenta está desactivada en Administración')

        self.stdout.write(f'Persona «{usuario}»:')
        for linea in datos:
            self.stdout.write(linea)
        if porque_no:
            self.stdout.write(self.style.WARNING('Puede entrar: no'))
            for motivo in porque_no:
                self.stdout.write(f'- {motivo}')
        else:
            self.stdout.write(self.style.SUCCESS('Puede entrar: sí'))
        return not porque_no

    def cuentas(self, usuario, cuentas):
        """Las cuentas del inventario con ese usuario (sin mirar mayúsculas) y su persona, o lo que pasaría al
        entrar."""
        from personas.models import Contacto
        if not cuentas:
            persona = Contacto.objects.filter(login__iexact=usuario, cuenta=None).first()
            return ('ninguna: se crearía al entrar, sin contraseña del inventario'
                    + (f', y se enlazaría con la persona «{persona}»' if persona else ''))
        textos = []
        for cuenta in cuentas:
            como = ('superusuario' if cuenta.is_superuser else
                    'local, con contraseña del inventario' if cuenta.has_usable_password() else
                    'de la red, sin contraseña del inventario')
            persona = Contacto.objects.filter(cuenta=cuenta).first()
            textos.append(f'{cuenta.get_username()} ({como}{"" if cuenta.is_active else ", desactivada"}'
                          f'{f", de la persona «{persona}»" if persona else ""})')
        return '; '.join(textos)
