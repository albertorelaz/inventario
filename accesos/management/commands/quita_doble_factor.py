"""
manage.py quita_doble_factor <usuario>: quita el doble factor de una cuenta desde el servidor, para cuando nadie con
permiso puede entrar en la aplicación (el único superusuario ha perdido el móvil y sus códigos de recuperación). Al
entrar, esa cuenta ya solo pide la contraseña (y, si es obligatorio, activarlo otra vez). Va al registro de la
aplicación. En el servidor:

    docker compose exec web python manage.py quita_doble_factor <usuario>
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accesos.doble_factor import quita


class Command(BaseCommand):
    help = 'Quita el doble factor de una cuenta (quien ha perdido el móvil y sus códigos de recuperación).'

    def add_arguments(self, parser):
        parser.add_argument('usuario', help='El usuario de la cuenta, como se escribe al entrar.')

    def handle(self, *args, usuario, **opciones):
        cuenta = get_user_model().objects.filter(username__iexact=usuario.strip()).first()
        if cuenta is None:
            raise CommandError(f'No hay ninguna cuenta «{usuario}».')
        if quita(cuenta, quien='manage.py quita_doble_factor (en el servidor)'):
            self.stdout.write(f'Doble factor quitado de «{cuenta.get_username()}»: ya entra solo con la contraseña.')
        else:
            self.stdout.write(f'«{cuenta.get_username()}» no tenía el doble factor activado.')
