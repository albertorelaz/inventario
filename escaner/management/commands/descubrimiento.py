"""
Descubrimiento: todas las herramientas que mantienen el inventario al día, en un solo proceso (el contenedor
"descubrimiento", con la red del servidor y el permiso NET_RAW).

- La escucha pasiva de ARP, siempre en marcha: si se para, se vuelve a lanzar al cabo de RELANZAR segundos.
- Las tareas periódicas (escaner/periodicas.py), cada una en su propio proceso para que un fallo no tire las demás:
  - el escáner, cada «Minutos entre pasadas del escáner» de Ajustes (5 si no se cambia), en punto (con 5: :00, :05,
    :10…); los minutos se vuelven a leer al programar cada pasada;
  - el escaneo de puertos, que cada hora mira si le toca (según la frecuencia de Ajustes);
  - el escaneo amplio (todos los puertos TCP, a su ritmo), que también mira cada hora si le toca: solo si en Ajustes
    se le ha dado frecuencia. Va en su propio proceso porque tarda horas, y el de puertos sigue a su hora mientras.
  - los informes de las sondas, cada minuto: los apunta como si los hubiera leído el escáner (sondas/aplica.py).
  Si una pasada aún no ha acabado, la siguiente espera; si falla, se dice («La pasada de puertos ha fallado (código
  1)») y la siguiente va a su hora.

La limpieza diaria (manage.py limpieza_diaria) no va aquí: la lanza el contenedor tareas, que está siempre en marcha
(este es opcional). Este entra en la base con la cuenta del escáner (escaner), que solo puede escribir lo que apunta
el escáner (nucleo/cuentas_bd.py): la limpieza borra de todo el inventario.

La lectura SNMP periódica (manage.py lee_snmp) no va aquí: necesita la clave de cifrado de las credenciales de los
perfiles, y este contenedor (root, con la red del servidor y NET_RAW) no la lleva. La lanza el contenedor lecturas
(manage.py lecturas_snmp), sin root y sin permisos.

Para añadir una herramienta de descubrimiento: una línea en TAREAS (nombre, orden de manage.py, cada cuántos
segundos: un número o una función que lo lee, como cada_escaner). Las de un número van en punto en el reloj UTC
(periodicas.siguiente()): las de un día, a las 00:00 UTC.
"""
import signal
import subprocess
import sys
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from escaner import parametros
from escaner.periodicas import Periodicas, para


def cada_escaner(antes=None):
    """Los minutos entre pasadas del escáner (Ajustes), en segundos. Si la base no responde, los de antes (al arrancar,
    los de siempre)."""
    try:
        close_old_connections()
        return parametros.minutos_escaner() * 60
    except Exception:  # noqa: BLE001  sin base, se sigue con lo de antes
        return antes or parametros.MINUTOS_ESCANER * 60
    finally:
        close_old_connections()


TAREAS = [
    ('escáner', ['escaner'], cada_escaner),
    # cada hora mira si toca, según la frecuencia de Ajustes (cada 3 horas por defecto)
    ('puertos', ['puertos'], 3600),
    # y el amplio (todos los puertos, a su ritmo), si en Ajustes tiene frecuencia: va aparte, porque tarda horas
    ('puertos amplio', ['puertos', '--amplio'], 3600),
    # lo que han mandado las sondas, con el mismo código que el escáner (sondas/aplica.py)
    ('sondas', ['informes_sondas'], 60),
]
ESCUCHA = ['escucha']
RELANZAR = 30


class Command(BaseCommand):
    help = 'Escucha de ARP siempre en marcha y escáner (y demás tareas de descubrimiento) a su hora.'

    def handle(self, **opciones):
        manage = str(Path(settings.BASE_DIR) / 'manage.py')
        lanza = lambda orden: subprocess.Popen([sys.executable, manage, *orden])  # noqa: E731
        parar = []
        signal.signal(signal.SIGTERM, lambda *_: parar.append(True))
        signal.signal(signal.SIGINT, lambda *_: parar.append(True))

        escucha, escucha_desde = None, 0.0
        periodicas = Periodicas(TAREAS, lanza, self.stdout.write)
        self.stdout.write(f'Descubrimiento en marcha: escucha de ARP y {periodicas.texto()}')
        while not parar:
            ahora = time.time()
            # la escucha, siempre viva
            if escucha is None or escucha.poll() is not None:
                if escucha is not None and not escucha_desde:
                    self.stdout.write(f'La escucha se ha parado (código {escucha.returncode}); '
                                      f'se vuelve a lanzar en {RELANZAR} s')
                    escucha_desde = ahora + RELANZAR
                if escucha is None or ahora >= escucha_desde:
                    escucha, escucha_desde = lanza(ESCUCHA), 0.0
            # las tareas periódicas, sin solaparse consigo mismas
            periodicas.vuelta(ahora)
            time.sleep(1)

        self.stdout.write('Parando el descubrimiento…')
        para([escucha, *periodicas.procesos()])
