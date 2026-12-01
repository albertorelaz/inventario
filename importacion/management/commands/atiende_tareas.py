"""
El proceso que atiende la cola de la importación en segundo plano: el contenedor «tareas»,
siempre en marcha, con la misma imagen que web. Revisa e importa lo que la página manda a la cola
(importacion/segundo_plano.py), una tarea cada vez y por orden de llegada, y lanza la limpieza diaria.

- Uno solo a la vez: toma el candado de sesión TRABAJADOR (pg_try_advisory_lock) en su conexión y, si lo tiene otro
  proceso, lo dice y lo vuelve a intentar cada REINTENTO segundos. Quien lo tiene sabe que las tareas que siguen «en
  marcha» son de uno que ya no está (se ha caído, o lo han reiniciado a mitad): al tomarlo, las recupera
  (segundo_plano.recupera) y borra las copias cifradas a medias de más de un día (los .parcial que deja copia.py si el
  proceso muere a media copia; las de menos pueden ser de un importa_global --sobrescribir en marcha).
- Cada tarea se hace en un hilo (segundo_plano.ejecuta), dentro de su transacción, y el hilo cierra sus conexiones al
  acabar. Mientras tanto, el hilo principal apunta en la tarea cada CADA segundos, por su propia conexión y sin
  transacción, por dónde va: la página lo ve al momento (nada bloquea la fila de la tarea). También mira si la página
  ha pedido pararla. Al acabar, apunta cómo ha acabado (segundo_plano.termina). El hilo principal no cierra su
  conexión entre tanto (perdería el candado).
- Al pararlo (SIGTERM o SIGINT: docker stop, actualizar.sh) para la tarea en marcha, que no guarda nada (una revisión
  vuelve a la cola; una importación se vuelve a lanzar desde su página, y la huella comprueba que se importa lo
  revisado), espera al hilo hasta ESPERA_AL_PARAR segundos y sale. La copia cifrada no se corta: si acaba a tiempo, la
  importación se guarda; si no, Docker lo mata (stop_grace_period), PostgreSQL lo deshace y, al volver a arrancar, la
  tarea queda «interrumpida».
- Si se pierde la base, pierde el candado: espera, se vuelve a conectar y lo vuelve a tomar, sin tocar la tarea que
  siga en su hilo.
- La limpieza diaria (manage.py limpieza_diaria), cada día a las 00:00 UTC, en su propio proceso y sin esperar a que
  acabe (su salida va al registro del contenedor); si la del día anterior sigue en marcha, no lanza otra. Va aquí
  porque tareas está siempre en marcha (el descubrimiento es opcional). Todas las limpiezas borran por antigüedad: si
  también la lanza otro proceso, la segunda no encuentra nada que borrar.

--una: atiende la cola, con su hilo y su avance, hasta vaciarla, y sale (en un PC, o para probarlo a mano). --cada:
cada cuántos segundos mira la cola y apunta el avance. Sale una línea por tarea al empezar y otra al acabar, con cómo
ha acabado y lo que ha tardado.
"""
import logging
import os
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import InterfaceError, OperationalError, connection, connections
from django.utils import timezone

from importacion import avance, copia, segundo_plano
from importacion.models import Importacion, Tarea

log = logging.getLogger(__name__)

CADA = 2                    # segundos entre dos miradas a la cola (y entre dos apuntes del avance)
REINTENTO = 30              # segundos entre dos intentos de tomar el candado (o de volver a la base)
ESPERA_AL_PARAR = 25        # lo que espera a la tarea en marcha al pararlo (Docker lo mata a los 30: stop_grace_period)
DIA = 86400                 # la limpieza diaria, en cada múltiplo: a las 00:00 UTC
COPIAS_A_MEDIAS = 'inventario_*.dump.gpg.parcial'     # las que deja copia.haz si el proceso muere a media copia
LIMPIEZA = ['limpieza_diaria']

SE_PARO_A_MITAD = ('El proceso de tareas se paró a mitad (un reinicio, una actualización o una caída del servidor): no '
                   'se ha guardado nada.')
SE_PARA = ('Se ha parado el proceso de tareas (al actualizar o reiniciar el servidor) a mitad: no se ha guardado '
           'nada.')
OTRO = 'Ya hay otro proceso de tareas en marcha: espero'
OTRO_UNA = 'Ya hay otro proceso de tareas en marcha: la cola la atiende ese.'

ACABA = {Tarea.Estado.HECHA: 'hecha', Tarea.Estado.FALLIDA: 'ha fallado', Tarea.Estado.PARADA: 'parada',
         Tarea.Estado.INTERRUMPIDA: 'interrumpida', Tarea.Estado.EN_COLA: 'vuelve a la cola'}


def proxima(cada, ahora):
    """El próximo instante múltiplo de `cada` segundos en el reloj (cada día: las 00:00 UTC), como en el
    descubrimiento."""
    return (int(ahora) // cada + 1) * cada


def duracion(segundos):
    """Lo que ha tardado, para leerlo: «menos de 1 s», «12 s», «3 min 5 s», «2 h 10 min»."""
    s = int(round(segundos))
    if s < 1:
        return 'menos de 1 s'
    if s < 60:
        return f'{s} s'
    if s < 3600:
        return f'{s // 60} min' + (f' {s % 60} s' if s % 60 else '')
    return f'{s // 3600} h' + (f' {s % 3600 // 60} min' if s % 3600 // 60 else '')


def _primera_linea(error):
    return next((linea.strip() for linea in str(error).splitlines() if linea.strip()), type(error).__name__)


class Trabajador:
    """El que atiende la cola (atiende()), sin la orden: así se prueba. escribe(texto): por donde dice lo que hace (la
    salida de la orden). para(motivo): lo para (lo llaman el manejador de las señales y las pruebas, desde otro hilo
    también). reloj: la hora de la limpieza diaria (time.time)."""

    def __init__(self, escribe=None, cada=CADA, reintento=REINTENTO, espera_al_parar=ESPERA_AL_PARAR, reloj=None):
        self.escribe = escribe or (lambda texto: None)
        self.cada, self.reintento, self.espera_al_parar = cada, reintento, espera_al_parar
        self.reloj = reloj or time.time
        self.candado = False            # tiene TRABAJADOR (en la conexión de este hilo)
        self.motivo = ''                # por qué lo paran
        self._parar = threading.Event()
        self._dicho = False             # ya ha dicho que hay otro proceso (lo dice una vez cada vez que espera)
        # la tarea en marcha: su hilo, su avance, lo que ha devuelto ejecuta() y desde cuándo
        self.tarea = self.hilo = self.avance = self.resultado = None
        self.desde = 0.0
        self.hechas = 0
        self.limpiando = None           # el proceso de la limpieza diaria
        self.proxima_limpieza = proxima(DIA, self.reloj())

    # -------------------------------------------------------------- el candado
    def toma(self, dice=True):
        """Intenta tomar el candado TRABAJADOR. Si lo tiene otro proceso, lo dice (una vez) y devuelve False. Al
        tomarlo, recupera las tareas que se quedaron a mitad (salvo la que sigue en su hilo) y borra las copias
        cifradas a medias de más de un día."""
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [segundo_plano.TRABAJADOR])
            if not cursor.fetchone()[0]:
                if dice and not self._dicho:
                    self.escribe(OTRO)
                    self._dicho = True
                return False
        self.candado, self._dicho = True, False
        salvo = [self.tarea] if self.tarea is not None else []
        if n := segundo_plano.recupera(SE_PARO_A_MITAD, salvo=salvo):
            self.escribe(f'{n} tarea{"s" if n != 1 else ""} se había{"n" if n != 1 else ""} quedado a mitad: '
                         'las revisiones vuelven a la cola y las importaciones quedan «interrumpidas».')
        self.borra_copias_a_medias()
        return True

    def suelta(self):
        """Suelta el candado (al salir), si lo tiene."""
        if not self.candado:
            return
        self.candado = False
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(%s)', [segundo_plano.TRABAJADOR])
        except (OperationalError, InterfaceError):
            pass            # sin conexión, ya no lo tiene

    def borra_copias_a_medias(self):
        """Borra en INVENTARIO_COPIAS_CARPETA (si está puesta) las copias cifradas a medias de más de un día. Devuelve
        cuántas."""
        carpeta = getattr(settings, copia.CARPETA, '')
        if not carpeta:
            return 0
        limite, n = time.time() - DIA, 0
        try:
            ficheros = sorted(Path(carpeta).glob(COPIAS_A_MEDIAS))
        except OSError as e:
            self.escribe(f'No se puede mirar la carpeta de las copias ({carpeta}): {e}')
            return 0
        for fichero in ficheros:
            try:
                datos = fichero.lstat()
                if not stat.S_ISREG(datos.st_mode) or datos.st_mtime >= limite:
                    continue
                fichero.unlink()
            except OSError as e:
                self.escribe(f'No se puede borrar la copia a medias {fichero.name}: {e}')
                continue
            n += 1
            self.escribe(f'Borrada la copia cifrada a medias {fichero.name} (de hace más de un día).')
        return n

    # -------------------------------------------------------------- el bucle
    def para(self, motivo=SE_PARA):
        """Lo para: la tarea en marcha se corta (sin guardar nada; una revisión vuelve a la cola) y atiende() sale."""
        self.motivo = motivo
        self._parar.set()
        if self.avance is not None and not self.avance.parado:
            self.avance.parar(motivo, interrumpida=True)

    @property
    def parado(self):
        return self._parar.is_set()

    def _espera(self, segundos):
        self._parar.wait(segundos)

    def atiende(self, una=False):
        """Atiende la cola hasta que lo paran (para()) o, con una, hasta que está vacía; devuelve cuántas tareas ha
        hecho. Con una, si otro proceso tiene el candado, CommandError: la cola la atiende ese."""
        try:
            while not self.parado:
                try:
                    if not self.candado and not self.toma(dice=not una):
                        if una:
                            raise CommandError(OTRO_UNA)
                        self._espera(self.reintento)
                        continue
                    if self.hilo is not None:
                        if self.hilo.is_alive():
                            self.apunta()
                        else:
                            self.acaba()
                    if self.hilo is None and not self.parado:
                        if (tarea := segundo_plano.siguiente()) is not None:
                            self.empieza(tarea)
                        elif una:
                            break
                    if not una:
                        self.mira_la_limpieza()
                except (OperationalError, InterfaceError) as e:
                    self._sin_base(e)
                    self._espera(self.reintento)
                    continue
                if self.hilo is not None:
                    self.hilo.join(self.cada)
                else:
                    self._espera(self.cada)
            self._al_parar()
        finally:
            self.suelta()
        return self.hechas

    def _sin_base(self, error):
        """Se ha perdido la base: con ella, el candado. Se cierra la conexión (la siguiente consulta abre otra)."""
        self.candado = False
        self.escribe(f'Se ha perdido la conexión con la base ({_primera_linea(error)}): lo vuelvo a intentar en '
                     f'{duracion(self.reintento)}.')
        try:
            connection.close()
        except Exception:      # noqa: BLE001  ya estaba rota
            pass

    def empieza(self, tarea):
        """Hace la tarea (ya en marcha: segundo_plano.siguiente) en un hilo, con su avance."""
        fichero = Importacion.objects.filter(pk=tarea.importacion_id).values_list('fichero', flat=True).first()
        quien = (get_user_model().objects.filter(pk=tarea.pedida_por_id).values_list('username', flat=True).first()
                 if tarea.pedida_por_id else None)
        que = 'revisar' if tarea.tipo == Tarea.Tipo.REVISAR else 'importar'
        self.escribe(f'Tarea {tarea.pk}: empieza a {que} «{fichero or "?"}» (importación {tarea.importacion_id}, de '
                     f'{quien or "una cuenta que ya no está"}).')
        self.tarea, self.avance, self.resultado, self.desde = tarea, avance.Avance(), None, time.monotonic()
        self.hilo = threading.Thread(target=self._trabaja, args=(tarea, self.avance), name=f'tarea-{tarea.pk}',
                                     daemon=True)
        self.hilo.start()
        if self.parado:         # lo han parado mientras tanto
            self.avance.parar(self.motivo or SE_PARA, interrumpida=True)

    def _trabaja(self, tarea, avance_):
        """En el hilo de la tarea: la hace y cierra sus conexiones."""
        try:
            self.resultado = segundo_plano.ejecuta(tarea, avance_)
        except BaseException:      # noqa: BLE001  ejecuta() ya toma lo suyo; por si acaso, la tarea acaba igual
            log.exception('Ha fallado la tarea %s', tarea.pk)
            self.resultado = (Tarea.Estado.FALLIDA, segundo_plano.INESPERADO)
        finally:
            try:
                connections.close_all()
            except Exception:      # noqa: BLE001  una conexión rota ya está cerrada
                pass

    def apunta(self):
        """Apunta en la tarea por dónde va (y su latido), por la conexión de este hilo y sin transacción, y la para si
        la página lo ha pedido."""
        va = self.avance.como_va()
        Tarea.objects.filter(pk=self.tarea.pk).update(fase=va['fase'][:120], hoja=va['hoja'][:100],
                                                      hechas=va['hechas'], total=va['total'],
                                                      latido=timezone.now())
        if not self.avance.parado and Tarea.objects.filter(pk=self.tarea.pk, parar=True).exists():
            self.avance.parar(segundo_plano.PARADA_POR_QUIEN_LA_PIDIO)
            self.escribe(f'Tarea {self.tarea.pk}: la paran desde su página.')

    def acaba(self):
        """Apunta en la tarea cómo ha acabado su hilo (segundo_plano.termina) y lo dice."""
        estado, texto = self.resultado or (Tarea.Estado.FALLIDA, segundo_plano.INESPERADO)
        queda = segundo_plano.termina(self.tarea, estado, texto, self.avance)
        self.escribe(f'Tarea {self.tarea.pk}: {ACABA.get(queda, queda)} ({duracion(time.monotonic() - self.desde)}).'
                     + (f' {texto}' if texto else ''))
        self.tarea = self.hilo = self.avance = self.resultado = None
        self.hechas += 1

    def _al_parar(self):
        """Al salir: la tarea en marcha se corta y se espera a su hilo (hasta espera_al_parar); la limpieza diaria
        que siga en marcha, también se para."""
        if self.hilo is not None and self.hilo.is_alive():
            if not self.avance.parado:
                self.avance.parar(self.motivo or SE_PARA, interrumpida=True)
            self.hilo.join(self.espera_al_parar)
        if self.hilo is not None:
            if self.hilo.is_alive():
                self.escribe(f'Tarea {self.tarea.pk}: no ha acabado a tiempo (la copia cifrada no se corta): se queda '
                             'a mitad y, al volver a arrancar, «interrumpida».')
            elif self.candado:
                try:
                    self.acaba()
                except (OperationalError, InterfaceError) as e:
                    self.escribe(f'Tarea {self.tarea.pk}: no se ha podido apuntar cómo ha acabado '
                                 f'({_primera_linea(e)}): al volver a arrancar, se recupera.')
        if self.limpiando is not None and self.limpiando.poll() is None:
            self.limpiando.terminate()
            try:
                self.limpiando.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.limpiando.kill()

    # -------------------------------------------------------------- la limpieza diaria
    def lanza(self, orden):
        """Lanza esa orden de manage.py en su propio proceso, sin esperar (su salida va a la de este)."""
        return subprocess.Popen([sys.executable, str(Path(settings.BASE_DIR) / 'manage.py'), *orden])

    def mira_la_limpieza(self):
        """Si ya son las 00:00 UTC, lanza la limpieza diaria, salvo que la del día anterior siga en marcha."""
        if self.limpiando is not None and (codigo := self.limpiando.poll()) is not None:
            if codigo:
                self.escribe(f'La limpieza diaria ha fallado (código {codigo}): lo que dice está más arriba.')
            self.limpiando = None
        ahora = self.reloj()
        if ahora < self.proxima_limpieza:
            return
        self.proxima_limpieza = proxima(DIA, ahora)
        if self.limpiando is not None:
            self.escribe('La limpieza diaria del día anterior sigue en marcha: hoy no se lanza otra.')
            return
        self.escribe('Lanzo la limpieza diaria.')
        try:
            self.limpiando = self.lanza(LIMPIEZA)
        except OSError as e:
            self.escribe(f'No se puede lanzar la limpieza diaria: {e}')


class Command(BaseCommand):
    help = ('Atiende la cola de la importación en segundo plano (revisar e importar, una tarea cada vez) y lanza la '
            'limpieza diaria a las 00:00 UTC. Es el contenedor tareas.')

    def add_arguments(self, parser):
        parser.add_argument('--una', action='store_true',
                            help='Atiende la cola hasta vaciarla y sale (en un PC, o para probarlo a mano).')
        parser.add_argument('--cada', type=float, default=CADA,
                            help=f'Cada cuántos segundos mira la cola y apunta el avance (por defecto, {CADA}).')

    def handle(self, una=False, cada=CADA, **opciones):
        if not cada > 0:
            raise CommandError('--cada: tienen que ser más de 0 segundos.')
        trabajador = Trabajador(self.stdout.write, cada=cada)
        senales = {}
        if threading.current_thread() is threading.main_thread():       # signal solo se pone en el hilo principal
            for senal in (signal.SIGTERM, signal.SIGINT):
                senales[senal] = signal.signal(senal, lambda *_: trabajador.para())
        try:
            if una:
                hechas = trabajador.atiende(una=True)
                self.stdout.write(f'Cola vacía: {hechas} tarea{"s" if hechas != 1 else ""} atendida'
                                  f'{"s" if hechas != 1 else ""}.')
                return
            segundos = f'{cada:g}'.replace('.', ',')
            self.stdout.write(f'Proceso de tareas en marcha (pid {os.getpid()}): mira la cola cada {segundos} s y '
                              'lanza la limpieza diaria a las 00:00 UTC.')
            trabajador.atiende()
            self.stdout.write('Proceso de tareas parado.')
        finally:
            for senal, antes in senales.items():
                if antes is not None:       # None: no lo puso Python (no se puede volver a poner)
                    signal.signal(senal, antes)
