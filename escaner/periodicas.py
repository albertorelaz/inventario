"""
Las tareas periódicas de los contenedores que las lanzan solas: el descubrimiento (manage.py descubrimiento: el
escáner, los puertos y la limpieza diaria) y las lecturas SNMP (manage.py lecturas_snmp: manage.py lee_snmp).

Cada tarea es una línea (nombre, orden de manage.py, cada cuántos segundos: un número o una función que lo lee, como
la que lee los minutos de Ajustes y recibe los de antes). Cada una va en su propio proceso, para que un fallo no tire
las demás, y en punto en el reloj UTC (siguiente(): con 5 min, :00, :05, :10…; las de un día, a las 00:00 UTC). Los
segundos de una función se vuelven a leer al lanzar cada pasada. Si una pasada aún no ha acabado, la siguiente espera
(nunca dos de la misma tarea a la vez); si falla, se dice («La pasada de snmp ha fallado (código 1)») y la siguiente
va a su hora.
"""
import subprocess
import time

DIA = 86400
ESPERA_AL_PARAR = 20        # lo que esperan al pararlas las pasadas en marcha (luego se matan)


def segundos(cada, antes=None):
    """Cada cuántos segundos va una tarea: el número de su línea o lo que lee su función (que recibe el de antes)."""
    return cada(antes) if callable(cada) else cada


def siguiente(cada, ahora=None):
    """Próximo instante múltiplo de `cada` segundos en el reloj (5 min → :00, :05, :10…; un día → las 00:00 UTC,
    porque la hora del sistema cuenta desde el 1 de enero de 1970 a las 00:00 UTC)."""
    ahora = time.time() if ahora is None else ahora
    return (int(ahora) // cada + 1) * cada


def texto_cada(cada):
    """«cada 5 min», «cada día»."""
    if cada % DIA == 0:
        dias = cada // DIA
        return 'cada día' if dias == 1 else f'cada {dias} días'
    return f'cada {cada // 60} min'


class Periodicas:
    """Las tareas de una lista, cada una a su hora. lanza(orden): lanza `manage.py orden` y devuelve su proceso
    (subprocess.Popen); escribe(texto): por donde dice lo que pasa (la salida de la orden). vuelta(ahora), en cada
    vuelta del bucle de la orden: recoge las pasadas que han acabado y lanza las que tocan."""

    def __init__(self, tareas, lanza, escribe):
        self.tareas, self.lanza, self.escribe = tareas, lanza, escribe
        self.intervalo = {nombre: segundos(cada) for nombre, _, cada in tareas}
        self.proxima = {nombre: siguiente(self.intervalo[nombre]) for nombre, _, _ in tareas}
        self.en_marcha = {}

    def texto(self):
        """«escáner cada 5 min, puertos cada 60 min, limpieza cada día»."""
        return ', '.join(f'{nombre} {texto_cada(self.intervalo[nombre])}' for nombre, _, _ in self.tareas)

    def vuelta(self, ahora):
        for nombre, orden, cada in self.tareas:
            proceso = self.en_marcha.get(nombre)
            if proceso is not None:
                if proceso.poll() is None:
                    continue
                if proceso.returncode:
                    self.escribe(f'La pasada de {nombre} ha fallado (código {proceso.returncode})')
                del self.en_marcha[nombre]
            if ahora >= self.proxima[nombre]:
                self.en_marcha[nombre] = self.lanza(orden)
                nuevo = segundos(cada, self.intervalo[nombre])
                if nuevo != self.intervalo[nombre]:
                    self.escribe(f'{nombre.capitalize()}: ahora {texto_cada(nuevo)} (Ajustes)')
                    self.intervalo[nombre] = nuevo
                self.proxima[nombre] = siguiente(nuevo, ahora)

    def procesos(self):
        return list(self.en_marcha.values())


def para(procesos, espera=ESPERA_AL_PARAR):
    """Para los procesos que siguen en marcha (SIGTERM) y mata los que no han acabado a los `espera` segundos."""
    procesos = [p for p in procesos if p is not None and p.poll() is None]
    for p in procesos:
        p.terminate()
    limite = time.time() + espera
    for p in procesos:
        try:
            p.wait(timeout=max(0.1, limite - time.time()))
        except subprocess.TimeoutExpired:
            p.kill()
