from django.core.management.base import BaseCommand

from escaner.motor import Pasada


class Command(BaseCommand):
    help = ('Una pasada del escáner de IPs (la lanza manage.py descubrimiento, en el contenedor descubrimiento, cada '
            '«Minutos entre pasadas del escáner» de Ajustes: 5 si no se cambian).')

    def add_arguments(self, parser):
        parser.add_argument('--simular', action='store_true', help='Barre y calcula, pero no guarda nada.')
        parser.add_argument('--detalle', action='store_true', help='Informe por segmento y recuentos.')

    def handle(self, simular, detalle, **opciones):
        Pasada(simular=simular, salida=self.stdout.write, detalle=detalle).ejecuta()
