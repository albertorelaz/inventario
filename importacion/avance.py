"""
El avance de un trabajo largo: en qué fase va, en qué hoja, cuántas filas lleva de cuántas, y la forma de pararlo.

Lo usa la importación en segundo plano: el proceso que atiende la cola apunta el avance en su tarea
(importacion.models.Tarea) y la página de la importación lo enseña. El motor de importación (proceso.py,
sobrescribir.py, lectura.cuenta) dice por dónde va con las funciones de este módulo, fase(texto, total) y fila(hoja),
una línea en cada bucle largo; cualquier otro bucle largo puede hacer lo mismo. Sin un Avance puesto (con(avance)), no
hacen nada: la página de importar al momento e importa_global siguen igual.

Parar (Avance.parar(motivo), desde otro hilo): la siguiente fase() o fila() lanza Parada. Es una BaseException a
propósito: los «except Exception» del motor (el error de una fila, un fichero que no se puede leer) no la toman por lo
suyo, y la transacción en la que va el trabajo (transaction.atomic) lo deshace todo: no queda nada a medias. Con
interrumpida, no lo ha pedido nadie: lo ha cortado el proceso que lo atiende (al pararse él), y se puede volver a
hacer. Lo que espera entre dos intentos (espera(segundos)) también se corta al pararlo.
"""
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

from django.utils import timezone

_actual = ContextVar('inventario_avance', default=None)


class Parada(BaseException):
    """Han parado el trabajo (Avance.parar): motivo dice por qué; interrumpida, si no lo ha pedido nadie (lo ha cortado
    el proceso que lo atiende, al pararse)."""

    def __init__(self, motivo='', interrumpida=False):
        super().__init__(motivo)
        self.motivo, self.interrumpida = motivo, interrumpida


class Avance:
    """Por dónde va un trabajo: el texto de su fase («Revisando»), la hoja, las filas hechas de total en esta fase
    (total 0: no se sabe) y cuándo empezó la fase (empezada). Lo cambia el hilo del trabajo (fase() y fila()) y lo lee
    otro (como_va(): lo que se apunta en la tarea), que también lo puede parar (parar(motivo))."""

    def __init__(self):
        self._candado = threading.Lock()
        self._parar = threading.Event()
        self.motivo, self.interrumpida = '', False
        self.texto, self.hoja, self.hechas, self.total = '', '', 0, 0
        self.empezada = timezone.now()

    def parar(self, motivo, interrumpida=False):
        """Pide que se pare: la siguiente fase() o fila() del trabajo lanza Parada(motivo). interrumpida: no lo pide
        nadie, lo corta el proceso que lo atiende (al pararse él)."""
        self.motivo, self.interrumpida = motivo, interrumpida
        self._parar.set()

    @property
    def parado(self):
        return self._parar.is_set()

    def sigue(self):
        """Lanza Parada si lo han parado."""
        if self._parar.is_set():
            raise Parada(self.motivo, self.interrumpida)

    def espera(self, segundos):
        """Espera esos segundos o, si lo paran antes, lanza Parada en cuanto lo paran."""
        self._parar.wait(max(0, segundos))
        self.sigue()

    def fase(self, texto, total=0):
        """Empieza una fase: su texto, las filas que tiene (0 si no se sabe) y ninguna hecha."""
        self.sigue()
        with self._candado:
            self.texto, self.hoja, self.hechas, self.total = texto, '', 0, max(0, int(total))
            self.empezada = timezone.now()

    def fila(self, hoja=''):
        """Una fila más hecha en esta fase (de esa hoja, si se dice)."""
        self.sigue()
        with self._candado:
            self.hechas += 1
            if hoja:
                self.hoja = hoja

    def como_va(self):
        """{fase, hoja, hechas, total}: lo que se apunta en la tarea (con los nombres de sus campos)."""
        with self._candado:
            return {'fase': self.texto, 'hoja': self.hoja, 'hechas': self.hechas, 'total': self.total}


@contextmanager
def con(avance):
    """Lo de dentro (en este hilo) da su avance a `avance` (None: a ninguno)."""
    marca = _actual.set(avance)
    try:
        yield avance
    finally:
        _actual.reset(marca)


def actual():
    """El Avance puesto en este hilo (con()), o None."""
    return _actual.get()


def fase(texto, total=0):
    """Empieza una fase del trabajo en marcha, si lo hay (Avance.fase). Lanza Parada si lo han parado."""
    if (avance := _actual.get()) is not None:
        avance.fase(texto, total)


def fila(hoja=''):
    """Una fila más hecha del trabajo en marcha, si lo hay (Avance.fila). Lanza Parada si lo han parado."""
    if (avance := _actual.get()) is not None:
        avance.fila(hoja)


def espera(segundos):
    """Espera esos segundos (entre dos intentos); con un trabajo en marcha, si lo paran mientras tanto, lanza Parada
    en cuanto lo paran (Avance.espera)."""
    if (avance := _actual.get()) is not None:
        avance.espera(segundos)
    else:
        time.sleep(segundos)
