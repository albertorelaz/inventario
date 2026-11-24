"""Carga unos datos de ejemplo inventados (nucleo/ejemplo.py) para probar el inventario recién instalado."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = 'Carga una organización de ejemplo inventada (solo en una base vacía).'

    def handle(self, **opciones):
        from nucleo.ejemplo import Ejemplo, por_que_no
        motivo = por_que_no()
        if motivo:
            raise CommandError(motivo)
        with transaction.atomic():
            Ejemplo(salida=lambda texto: self.stdout.write(f'  {texto}')).crea()
        self.stdout.write(self.style.SUCCESS('Datos de ejemplo cargados.'))
