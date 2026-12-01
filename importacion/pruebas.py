"""
Ayudas para las pruebas de las páginas de importar que mandan algo a la cola de tareas (segundo_plano.py): lo grande
(más de lectura.FILAS_AL_MOMENTO filas con datos o de MAX_BYTES_AL_MOMENTO), todo «Sobrescribir» y todo «Fusionar» de
un Excel de varias hojas. En las pruebas no hay un proceso que atienda la cola: lo hace atiende_pendientes(), en el
mismo hilo. Para probar una plantilla por la cola, se parchea lectura.FILAS_AL_MOMENTO.
"""
from . import segundo_plano


class PorLaCola:
    """Con PruebaWeb: abre() atiende antes la cola (lo que han pedido las páginas hasta ahora) y, si la página que abre
    la manda a la cola (una revisión en marcha: context['tarea']), la atiende y la vuelve a abrir. Así
    context['analisis'] es la revisión guardada, con los mismos nombres que la de al momento."""

    def abre(self, url, codigo=200, **extra):
        segundo_plano.atiende_pendientes()
        respuesta = super().abre(url, codigo, **extra)
        contexto = getattr(respuesta, 'context', None)
        if contexto is not None and contexto.get('tarea') is not None and segundo_plano.atiende_pendientes():
            respuesta = super().abre(url, codigo, **extra)
        return respuesta
