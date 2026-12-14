"""
Los certificados entre el proxy y la aplicación (nucleo/certificados_internos.py), en la carpeta que se diga. Lo lanza
actualizar.sh (y docker/local/arrancar.sh) con la imagen de la aplicación, como root dentro del contenedor y solo con
los permisos de cambiar dueños y leer lo que no es suyo: así deja cada clave a nombre de quien la usa. Se puede repetir:
solo hace lo que falta o caduca pronto, y lo dice.
"""
from django.core.management.base import BaseCommand

from nucleo.certificados_internos import prepara


class Command(BaseCommand):
    help = 'Crea o renueva los certificados con los que hablan el proxy y la aplicación (TLS 1.3, los dos se enseñan).'
    # no necesita la base: se lanza antes de migrar
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('carpeta', help='la carpeta certs-internos/ del servidor, montada en el contenedor')

    def handle(self, *args, carpeta, **opciones):
        for nombre, (nuevo, caduca) in prepara(carpeta).items():
            self.stdout.write(f'   {nombre}: {"nuevo" if nuevo else "se deja"}, caduca el {caduca:%d/%m/%Y}')
