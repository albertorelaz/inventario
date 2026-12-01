"""
Lo que cada app pone en Inicio sin tocar su vista ni su plantilla.

Para poner algo: en <app>/inicio.py,

    PENDIENTES = [descubiertos]     # descubiertos(peticion) -> {'texto', 'n', 'color', 'url'} o None
    TARJETAS = [se_van]             # se_van(peticion) -> {'plantilla': 'app/inc/x.html', ...} o None

- Una línea de PENDIENTES sale en la tarjeta «Pendientes», detrás de las de la red y de lo que hay que renovar: su
  texto, su número (en gris si es 0; si no, con su color: 'yellow', 'orange', 'red'...) y su enlace a la lista que
  lo enseña. Sale aunque sea 0, como las de las licencias: así se ve que no hay nada.
- Una de TARJETAS es una tarjeta entera detrás de la de Pendientes; su plantilla trae su columna (col-lg-6) y recibe
  lo que devuelve la función como `t`.
- La función devuelve None si la cuenta no puede ver lo que resume (o no hay nada que enseñar): no sale.
- Se buscan una vez por proceso, en el orden de INSTALLED_APPS (como las tarjetas de las fichas y los registros).
- Una función que falla no para Inicio, que es lo primero que se ve: va al log y su línea no sale.
"""
import functools
import logging
from datetime import timedelta

from django.apps import apps
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .registros import _modulo

log = logging.getLogger(__name__)


@functools.cache
def _modulos():
    """Los <app>.inicio de las apps que lo tienen. Uno que no se puede importar va al log y no está."""
    lista = []
    for app in apps.get_app_configs():
        try:
            modulo = _modulo(app, 'inicio')
        except Exception:       # noqa: BLE001 (un módulo roto no tapa los de las demás apps)
            log.exception('No se puede importar %s.inicio', app.name)
            continue
        if modulo is not None:
            lista.append(modulo)
    return tuple(lista)


def _de_todas(lista, peticion):
    """Lo que devuelven las funciones de la lista (PENDIENTES o TARJETAS) de cada app, sin los None ni las que
    fallan. Se lee la lista cada vez (las pruebas la cambian con mock.patch.object)."""
    salida = []
    for modulo in _modulos():
        for funcion in getattr(modulo, lista, ()):
            try:
                with transaction.atomic():      # un fallo en la base de datos tampoco deja la petición rota
                    datos = funcion(peticion)
            except Exception:   # noqa: BLE001
                log.exception('Inicio: falla %s.%s', modulo.__name__, getattr(funcion, '__name__', funcion))
                continue
            if datos is not None:
                salida.append(datos)
    return salida


def pendientes(peticion):
    """Las líneas de Pendientes de las apps: [{'texto', 'n', 'color', 'url'}]."""
    return _de_todas('PENDIENTES', peticion)


def tarjetas(peticion):
    """Las tarjetas de Inicio de las apps: [{'plantilla', ...}]."""
    return _de_todas('TARJETAS', peticion)


def caduca_pronto(campo, hoy=None):
    """El Q de lo que caduca (campo, una fecha) entre hoy y hoy + los días de aviso de Ajustes: «caduca pronto». Lo
    que ya caducó no entra."""
    from .caducidad import dias_aviso
    hoy = hoy or timezone.localdate()
    return Q(**{f'{campo}__range': (hoy, hoy + timedelta(days=dias_aviso()))})
