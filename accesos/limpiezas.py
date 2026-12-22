"""
Lo que la limpieza diaria hace con las cuentas (nucleo/registros.py las encuentra en LIMPIEZAS: cada una, f(ahora),
devuelve cuántas filas ha borrado):

- las sesiones caducadas se borran de la base: Django no lo hace solo, y cada una (las de las entradas de cada día, y
  las que se quedaron a medias en el segundo factor) se copiaría en cada copia de seguridad para siempre.
"""
from django.contrib.sessions.models import Session


def sesiones_caducadas(ahora):
    """Sesiones caducadas (se borran: ya no sirven para entrar)"""
    return Session.objects.filter(expire_date__lt=ahora).delete()


LIMPIEZAS = [sesiones_caducadas]
