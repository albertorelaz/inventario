"""
manage.py prueba_ldap [usuario]: el «Probar conexión» de Ajustes → Dominio desde el servidor, con lo guardado
(docs/guia/ldap.md). Cada servidor (si conecta, con qué cifrado, si su certificado vale y si entra la cuenta de
búsqueda), si existe dónde se buscan las personas y si encuentra a alguien con el filtro; con un usuario, si está en el
directorio y qué pasaría al entrar. Sale con 1 si algo no va.

No pide ni recibe contraseñas (la de la cuenta de búsqueda es la guardada) y no crea ni cambia nada: en el directorio
solo lee, con la cuenta de búsqueda (nucleo/dominio.prueba, lo mismo que la página). Esa cuenta tiene que ser de solo
lectura (decisiones del dueño, «Solo lectura hacia los demás equipos»), y la orden lo recuerda al acabar.
"""
import sys

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from descubrimiento.cifrado import NoSeDescifra, SinClave
from nucleo import dominio as configuracion
from nucleo.models import Dominio

SIN_CONFIGURAR = 'El dominio no está configurado: se configura en Ajustes → Dominio (docs/guia/ldap.md)'
SOLO_LECTURA = ('La cuenta de búsqueda tiene que ser de solo lectura: sin permisos de escritura en el directorio '
                '(docs/guia/ldap.md)')
MARCAS = {'bien': 'BIEN', 'mal': 'MAL ', 'dato': '    '}


class Command(BaseCommand):
    help = ('Prueba la conexión con el dominio guardado en Ajustes → Dominio y, con un usuario, qué pasaría al entrar. '
            'Solo lee del directorio.')

    def add_arguments(self, parser):
        parser.add_argument(
            'usuario', nargs='?', default='',
            help='un usuario del dominio, sin el dominio (nombre.apellido, no DOMINIO\\nombre.apellido)')

    def handle(self, *args, usuario='', **opciones):
        dominio = Dominio.objects.filter(pk=1).first()
        if dominio is None or not dominio.servidores or not dominio.base:
            raise CommandError(SIN_CONFIGURAR)
        try:
            clave = dominio.lee_clave()
        except SinClave:
            raise CommandError(configuracion.sin_clave_de_cifrado()) from None
        except NoSeDescifra:
            raise CommandError('La contraseña guardada de la cuenta de búsqueda no se puede leer con la clave de '
                               'cifrado del servidor (INVENTARIO_CLAVE_CIFRADO): vuelve a escribirla en Ajustes → '
                               'Dominio.') from None
        if not dominio.activo:
            self.stdout.write('El dominio está desactivado: se prueba lo guardado, pero nadie entra con él hasta '
                              'que se active en Ajustes → Dominio.')
        try:
            resultado = configuracion.prueba(dominio, clave, usuario=usuario.strip())
        except ValidationError as error:
            raise CommandError(f'Lo guardado en Ajustes → Dominio no vale: {" ".join(error.messages)}') from None
        for paso in resultado.pasos:
            self.stdout.write(f'{MARCAS[paso.estado]} {paso.texto}')
        self.stdout.write('Todo bien.' if resultado.bien else 'Algo no va: revisa lo marcado con MAL.')
        self.stdout.write(SOLO_LECTURA)
        if not resultado.bien:
            sys.exit(1)
