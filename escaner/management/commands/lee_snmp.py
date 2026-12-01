"""
La lectura SNMP periódica (escaner/snmp/ronda.py): lee todos los equipos con un perfil de acceso de SNMP y guarda lo
leído (sus puertos, sus vecinos, su tabla de MACs...) y el estado de cada uno (la página «Lecturas SNMP»). La lanza el
descubrimiento cada «Minutos entre consultas SNMP» de Ajustes; también se puede lanzar a mano:

    docker compose exec descubrimiento python manage.py lee_snmp
    docker compose exec descubrimiento python manage.py lee_snmp --equipo sw-planta1 --simular

Dice lo leído de cada equipo y sus errores, y acaba con el código 1 si alguno ha fallado.
"""
from django.core.management.base import BaseCommand, CommandError

from escaner.snmp import ronda


class Command(BaseCommand):
    help = 'Lee por SNMP los equipos con perfil de acceso y guarda lo leído (solo lee: nunca escribe en los equipos).'

    def add_arguments(self, parser):
        parser.add_argument('--equipo', metavar='NOMBRE',
                            help='Solo esa máquina (por su nombre). No borra el estado de las demás.')
        parser.add_argument('--simular', action='store_true', help='Lee y no guarda nada.')

    def handle(self, equipo=None, simular=False, **opciones):
        maquinas = None
        if equipo:
            maquinas = list(ronda.que_leer().filter(nombre__iexact=equipo.strip()))
            if not maquinas:
                raise CommandError(f'«{equipo}» no se lee por SNMP: no hay una máquina con ese nombre que tenga un '
                                   'perfil de acceso de SNMP, no esté excluida del descubrimiento y no esté retirada.')
        elif not ronda.que_leer().exists():
            self.stdout.write('Ninguna máquina tiene un perfil de acceso de SNMP: no hay nada que leer.')
            ronda.Ronda(simular=simular).ejecuta()      # sin equipos: solo borra el estado de los que ya no se leen
            return
        la_ronda = ronda.Ronda(simular=simular)
        equipos = la_ronda.ejecuta(maquinas=maquinas)
        for e in equipos:
            linea = e.texto()
            self.stdout.write(self.style.ERROR(linea) if e.error else linea)
        if la_ronda.puertas is not None and la_ronda.puertas.texto():
            self.stdout.write(la_ronda.puertas.texto())
        if la_ronda.vivas is not None and la_ronda.vivas.texto():
            self.stdout.write(la_ronda.vivas.texto())
            for linea in la_ronda.vivas.lineas():
                self.stdout.write(linea)
        malos = sum(1 for e in equipos if e.error)
        cierre = f'{len(equipos)} equipo{"s" if len(equipos) != 1 else ""} leído{"s" if len(equipos) != 1 else ""}'
        cierre += f', {malos} con error' if malos else ', sin errores'
        cierre += ' (simulado: no se ha guardado nada).' if simular else '.'
        self.stdout.write(cierre)
        if malos:
            raise CommandError(f'{malos} equipo{"s" if malos != 1 else ""} con error: ver arriba.')
