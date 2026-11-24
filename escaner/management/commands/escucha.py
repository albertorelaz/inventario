import sys

from django.core.management.base import BaseCommand

from escaner.escucha import Escucha


class Command(BaseCommand):
    help = 'Escucha pasiva de ARP (la lanza manage.py descubrimiento y no termina).'

    def handle(self, **opciones):
        def salida(texto):
            print(texto, flush=True)
            sys.stdout.flush()
        Escucha(salida=salida).ejecuta()
