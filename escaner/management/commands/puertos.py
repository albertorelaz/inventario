"""Escaneo de puertos y del nombre DNS (escaner/puertos.py), si toca según Ajustes (o siempre, con --ya); con
--amplio, el escaneo amplio (todos los puertos TCP, a su ritmo), si toca según Ajustes (o siempre, con --ya)."""
from django.core.management.base import BaseCommand

from escaner.puertos import EscaneoAmplio, EscaneoPuertos, toca, toca_amplio
from nucleo.models import Ajustes


class Command(BaseCommand):
    help = ('Busca los puertos abiertos (y el nombre DNS) de las IPs que se escanean, si toca según la frecuencia de '
            'Ajustes.')

    def add_arguments(self, parser):
        parser.add_argument('--ya', action='store_true', help='Escanear ahora, aunque no toque.')
        parser.add_argument('--amplio', action='store_true',
                            help='El escaneo amplio: todos los puertos TCP (o los de Ajustes), a su ritmo.')

    def handle(self, ya=False, amplio=False, **opciones):
        ajustes = Ajustes.actuales()
        if amplio:
            if ya or toca_amplio(ajustes):
                EscaneoAmplio(salida=self.stdout.write).ejecuta(ajustes)
            return
        if not (ya or toca(ajustes)):
            return
        EscaneoPuertos(salida=self.stdout.write).ejecuta(ajustes)
