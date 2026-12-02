"""
La lectura SNMP periódica (escaner/snmp/ronda.py): lee todos los equipos con un perfil de acceso de SNMP (y los
cortafuegos con uno de su API) y guarda lo leído (sus puertos, sus vecinos, su tabla de MACs, su tabla ARP...) y el
estado de cada uno (la página «Lecturas SNMP»). La lanza el contenedor lecturas cada «Minutos entre consultas SNMP» de
Ajustes (manage.py lecturas_snmp); también se puede lanzar a mano, en ese contenedor o en el de la web (los dos llevan
la clave de cifrado de las credenciales de los perfiles; el descubrimiento, no):

    docker compose exec lecturas python manage.py lee_snmp
    docker compose exec lecturas python manage.py lee_snmp --equipo sw-planta1 --simular

Dice lo leído de cada equipo y sus errores, y acaba con el código 1 si alguno ha fallado. Una lectura que guarda cada
vez: antes de empezar toma el candado ronda.CANDADO de la base (pg_try_advisory_lock) y, si otra ya lo tiene (la
periódica, o una a mano), lo dice y sale sin error (código 0), sin leer nada. Con --simular no guarda nada: no lo
toma. Simulando, de cada equipo dice lo que cambiaría en su máquina (sistema operativo, modelo, nº de serie y
memoria, con lo de antes y lo de después) y lo que se daría de alta en los catálogos: para verlo antes de la primera
ronda.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from escaner.snmp import ronda

YA_EN_MARCHA = 'Ya hay una lectura SNMP en marcha en otro proceso: no se lanza otra.'


class Command(BaseCommand):
    help = ('Lee por SNMP (o por la API de un cortafuegos) los equipos con perfil de acceso y guarda lo leído (solo '
            'lee: nunca escribe en los equipos).')

    def add_arguments(self, parser):
        parser.add_argument('--equipo', metavar='NOMBRE',
                            help='Solo esa máquina (por su nombre). No borra el estado de las demás.')
        parser.add_argument('--simular', action='store_true',
                            help='Lee y no guarda nada: dice lo que cambiaría en cada máquina y lo que se daría de '
                                 'alta en los catálogos.')

    def handle(self, equipo=None, simular=False, **opciones):
        if simular:
            self.lee(equipo, simular)
            return
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [ronda.CANDADO])
            tomado = cursor.fetchone()[0]
        if not tomado:
            self.stdout.write(YA_EN_MARCHA)
            return
        try:
            self.lee(equipo, simular)
        finally:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(%s)', [ronda.CANDADO])

    def lee(self, equipo, simular):
        maquinas = None
        if equipo:
            maquinas = list(ronda.que_leer().filter(nombre__iexact=equipo.strip()))
            if not maquinas:
                raise CommandError(f'«{equipo}» no se lee por SNMP ni por API: no hay una máquina con ese nombre que '
                                   'tenga un perfil de acceso de SNMP o de API, no esté excluida del descubrimiento y '
                                   'no esté retirada.')
        elif not ronda.que_leer().exists():
            self.stdout.write('Ninguna máquina tiene un perfil de acceso de SNMP ni de API: no hay nada que leer.')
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
