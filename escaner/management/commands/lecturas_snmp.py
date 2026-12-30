"""
Las lecturas SNMP periódicas: el proceso del contenedor «lecturas», siempre en marcha (con el perfil «descubrimiento»
de COMPOSE_PROFILES, como el descubrimiento). Lanza manage.py lee_snmp (escaner/snmp/ronda.py) cada «Minutos entre
consultas SNMP» de Ajustes (60 si no se cambia), en punto (con 15: :00, :15, :30, :45) y con los minutos leídos de
nuevo cada vez, y manage.py lee_redfish (escaner/ronda_redfish.py: la gestión remota de los servidores que toca leer
por Redfish) cada 5 minutos, con las mismas tareas periódicas que el descubrimiento (escaner/periodicas.py): cada
lectura en su propio proceso, una sola a la vez (si una aún no ha acabado, la siguiente espera; lee_snmp y lee_redfish,
además, toman su candado, así que tampoco se cruzan con una lanzada a mano) y, si falla la propia ronda (sin base, un
error de la aplicación), se dice («La pasada de snmp ha fallado (código 1)», con la traza justo encima) y la siguiente
va a su hora. Los equipos que no se han podido leer no hacen fallar la pasada: lee_snmp dice cada uno con su error (o su
aviso, si es de la configuración) y deja su estado en la página «Lecturas SNMP». Todo sale por la salida estándar
(docker compose logs lecturas).

Va aparte del descubrimiento porque lee las credenciales de los perfiles de acceso, cifradas con la clave del
servidor (INVENTARIO_CLAVE_CIFRADO), y ese contenedor (root, con la red del servidor y NET_RAW) no la lleva. Este sí,
pero sin root, sin ningún permiso y en la red de los contenedores, como la web: sus consultas salen con la IP del
servidor, igual que las de «Probar». Con el bastionado, el cortafuegos solo le deja preguntar por SNMP a los equipos
de RANGOS_SNMP, por HTTPS a la API de los cortafuegos de RANGOS_API (los de un perfil de API, en la misma lectura; y
la gestión remota de los servidores que se lee por Redfish, si su red está en RANGOS_API) y al DNS de la organización
(para los equipos que se leen por su nombre).

Al pararlo (SIGTERM o SIGINT: docker stop, actualizar.sh), para la lectura en marcha: lo que ya se ha guardado de cada
equipo se queda, y la siguiente lectura vuelve a leerlos todos.
"""
import signal
import subprocess
import sys
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from descubrimiento import cifrado
from escaner import parametros, ronda_redfish
from escaner.periodicas import Periodicas, para


def cada_snmp(antes=None):
    """Los minutos entre consultas SNMP (Ajustes), en segundos. Si la base no responde, los de antes (al arrancar, los
    de siempre)."""
    try:
        close_old_connections()
        return parametros.minutos_snmp() * 60
    except Exception:  # noqa: BLE001  sin base, se sigue con lo de antes
        return antes or parametros.MINUTOS_SNMP * 60
    finally:
        close_old_connections()


TAREAS = [
    # la lectura SNMP periódica (escaner/snmp/ronda.py)
    ('snmp', ['lee_snmp'], cada_snmp),
    # la de la gestión remota de los servidores por Redfish (escaner/ronda_redfish.py): mira cada 5 minutos si alguna
    # toca (una vez al día cada una, o en cuanto se pide «Leer ahora»)
    ('redfish', ['lee_redfish'], ronda_redfish.CADA),
]


class Command(BaseCommand):
    help = ('Lanza la lectura SNMP de los equipos con perfil de acceso (manage.py lee_snmp) cada «Minutos entre '
            'consultas SNMP» de Ajustes, una cada vez, y la de la gestión remota de los servidores por Redfish '
            '(manage.py lee_redfish) cada 5 minutos.')

    def handle(self, **opciones):
        manage = str(Path(settings.BASE_DIR) / 'manage.py')
        lanza = lambda orden: subprocess.Popen([sys.executable, manage, *orden])  # noqa: E731
        parar = []
        signal.signal(signal.SIGTERM, lambda *_: parar.append(True))
        signal.signal(signal.SIGINT, lambda *_: parar.append(True))

        periodicas = Periodicas(TAREAS, lanza, self.stdout.write)
        self.stdout.write(f'Lecturas SNMP en marcha: {periodicas.texto()}')
        if problema := cifrado.problema():
            # no para: lee_snmp dejará el error en cada equipo (la página «Lecturas SNMP»), y en cuanto el .env tenga
            # la clave (y se vuelva a crear el contenedor: actualizar.sh) leerá
            self.stdout.write(f'AVISO: {problema}')
        while not parar:
            periodicas.vuelta(time.time())
            time.sleep(1)

        self.stdout.write('Parando las lecturas SNMP…')
        para(periodicas.procesos())
