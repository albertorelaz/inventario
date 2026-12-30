"""
La limpieza diaria: hace todas las limpiezas apuntadas (nucleo/registros.py: las importaciones que nadie importó, lo
que el descubrimiento ya no ve...) y dice cuántas filas ha borrado o descartado cada una.

Se lanza sola una vez al día, a las 00:00 UTC, desde el contenedor tareas (manage.py atiende_tareas, que está siempre
en marcha); no desde el del descubrimiento, que entra con la cuenta del escáner y no puede borrar lo del inventario
(nucleo/cuentas_bd.py). También se puede lanzar a mano. Nunca corren dos a la vez: antes de empezar toma el candado
LIMPIEZA de la base (pg_try_advisory_lock) y, si otra ya lo tiene, lo dice y sale sin error (código 0). Si una acaba
antes de que empiece la otra, la segunda no encuentra nada que borrar. El candado se suelta al acabar, también si algo
falla; si el proceso muere, lo suelta la base al cerrarse su conexión.

Si alguna limpieza falla, se deshace solo lo suyo, las demás se hacen igual y la orden acaba con error (código 1).
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from nucleo.registros import limpia

# Los candados de la base (pg_advisory_lock), uno por número: BLOQUEO = 7203101 (importacion/proceso.py, una
# importación cada vez), TRABAJADOR = 7203102 (importacion/segundo_plano.py, un solo trabajador de las importaciones
# en segundo plano), este, CANDADO = 7203104 (escaner/snmp/ronda.py, una lectura SNMP que guarda cada vez),
# CANDADO_MACRO_NAGIOS = 7203105 (descubrimiento/models.py, un perfil SNMP recibe su macro de Nagios cada vez),
# CANDADO_ENLACE = 7203106 (conexiones/vistas.py, un enlace sugerido entre las mismas dos máquinas cada vez) y
# CANDADO = 7203107 (escaner/ronda_redfish.py, una lectura por Redfish cada vez).
LIMPIEZA = 7203103
YA_EN_MARCHA = 'La limpieza diaria ya está en marcha en otro proceso: no se lanza otra.'


class Command(BaseCommand):
    help = 'Borra lo que ya no hace falta guardar (las limpiezas de cada app: nucleo/registros.py).'

    def handle(self, **opciones):
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [LIMPIEZA])
            tomado = cursor.fetchone()[0]
        if not tomado:
            self.stdout.write(YA_EN_MARCHA)
            return
        try:
            resultados = limpia()
        finally:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(%s)', [LIMPIEZA])
        fallos = 0
        for r in resultados:
            if r.error:
                fallos += 1
                self.stdout.write(self.style.ERROR(f'{r.titulo}: ha fallado ({r.error})'))
            else:
                self.stdout.write(f'{r.titulo}: {r.n} fila{"s" if r.n != 1 else ""}')
        total, n = sum(r.n for r in resultados), len(resultados)
        self.stdout.write(f'Limpieza diaria: {total} fila{"s" if total != 1 else ""} en {n} '
                          f'limpieza{"s" if n != 1 else ""}.')
        if fallos:
            raise CommandError(f'{fallos} limpieza{"s han" if fallos != 1 else " ha"} fallado (más arriba).')
