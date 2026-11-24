"""Escaneo de puertos y del nombre DNS (escaner/puertos.py), si toca según Ajustes (o siempre, con --ya)."""
from django.core.management.base import BaseCommand

from escaner.puertos import EscaneoPuertos, toca
from nucleo.models import Ajustes


class Command(BaseCommand):
    help = ('Busca los puertos abiertos (y el nombre DNS) de las IPs que se escanean, si toca según la frecuencia de '
            'Ajustes.')

    def add_arguments(self, parser):
        parser.add_argument('--ya', action='store_true', help='Escanear ahora, aunque no toque.')

    def handle(self, ya=False, **opciones):
        ajustes = Ajustes.actuales()
        if not (ya or toca(ajustes)):
            return
        EscaneoPuertos(salida=self.stdout.write).ejecuta(ajustes)
