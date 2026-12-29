"""Apunta los informes de las sondas que han llegado (sondas/aplica.py). Lo lanza el descubrimiento cada minuto, con la
cuenta del escáner (escaner/management/commands/descubrimiento.py: TAREAS)."""
from django.core.management.base import BaseCommand

from sondas.aplica import POR_VUELTA, apunta_pendientes


class Command(BaseCommand):
    help = 'Apunta los informes de las sondas que han llegado, por orden de llegada (como mucho 20 cada vez).'

    def add_arguments(self, parser):
        parser.add_argument('--maximo', type=int, default=POR_VUELTA, help='Informes que se apuntan, como mucho.')

    def handle(self, maximo=POR_VUELTA, **opciones):
        apunta_pendientes(salida=self.stdout.write, maximo=max(1, maximo))
