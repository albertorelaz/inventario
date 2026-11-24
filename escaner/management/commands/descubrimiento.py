"""
Descubrimiento: todas las herramientas que mantienen el inventario al día, en un solo proceso (el contenedor
"descubrimiento", con la red del servidor y el permiso NET_RAW).

- La escucha pasiva de ARP, siempre en marcha: si se para, se vuelve a lanzar al cabo de RELANZAR segundos.
- Las tareas periódicas, cada una en su propio proceso para que un fallo no tire las demás: el escáner cada
  5 minutos en punto (:00, :05, :10…; los minutos son los de Ajustes, que se vuelven a leer al programar cada
  pasada) y el escaneo de puertos, que cada hora mira si le toca. Si una pasada aún no ha acabado, la siguiente
  espera.

Para añadir una herramienta de descubrimiento: una línea en TAREAS (nombre, orden de manage.py, cada cuántos
segundos: un número o una función que lo lee, como cada_escaner).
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
]
ESCUCHA = ['escucha']
RELANZAR = 30


def segundos(cada, antes=None):
    """Cada cuántos segundos va una tarea: el número de TAREAS o lo que lee su función (que recibe el de antes)."""
    return cada(antes) if callable(cada) else cada


def siguiente(cada, ahora=None):
    """Próximo instante múltiplo de `cada` segundos en el reloj (5 min → :00, :05, :10…)."""
    ahora = time.time() if ahora is None else ahora
    return (int(ahora) // cada + 1) * cada


class Command(BaseCommand):
    help = 'Escucha de ARP siempre en marcha y escáner (y demás tareas de descubrimiento) a su hora.'

    def handle(self, **opciones):
        manage = str(Path(settings.BASE_DIR) / 'manage.py')
        lanza = lambda orden: subprocess.Popen([sys.executable, manage, *orden])  # noqa: E731
        parar = []
        signal.signal(signal.SIGTERM, lambda *_: parar.append(True))
        signal.signal(signal.SIGINT, lambda *_: parar.append(True))

        escucha, escucha_desde = None, 0.0
        intervalo = {nombre: segundos(cada) for nombre, _, cada in TAREAS}
        proxima = {nombre: siguiente(intervalo[nombre]) for nombre, _, _ in TAREAS}
        en_marcha = {}
        self.stdout.write('Descubrimiento en marcha: escucha de ARP y ' +
                          ', '.join(f'{n} cada {intervalo[n] // 60} min' for n, _, _ in TAREAS))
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
            for nombre, orden, cada in TAREAS:
                proceso = en_marcha.get(nombre)
                if proceso is not None:
                    if proceso.poll() is None:
                        continue
                    if proceso.returncode:
                        self.stdout.write(f'La pasada de {nombre} ha fallado (código {proceso.returncode})')
                    del en_marcha[nombre]
                if ahora >= proxima[nombre]:
                    en_marcha[nombre] = lanza(orden)
                    nuevo = segundos(cada, intervalo[nombre])
                    if nuevo != intervalo[nombre]:
                        self.stdout.write(f'{nombre.capitalize()}: ahora cada {nuevo // 60} min (Ajustes)')
                        intervalo[nombre] = nuevo
                    proxima[nombre] = siguiente(nuevo, ahora)
            time.sleep(1)

        self.stdout.write('Parando el descubrimiento…')
        procesos = [p for p in (escucha, *en_marcha.values()) if p is not None and p.poll() is None]
        for p in procesos:
            p.terminate()
        limite = time.time() + 20
        for p in procesos:
            try:
                p.wait(timeout=max(0.1, limite - time.time()))
            except subprocess.TimeoutExpired:
                p.kill()
