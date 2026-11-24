"""
Los registros de comprobaciones y de limpiezas: cada app apunta lo suyo y nucleo lo encuentra solo.

- Comprobaciones: lo que alguien tiene que mirar a mano (las filas con una nota «(migración)» en sus Comentarios, los
  proveedores que no usa nada...). Cada una es una función sin argumentos que devuelve [(objeto o None, texto)]; su
  título es la primera línea de su docstring y lo demás, su explicación. Las listan `manage.py comprueba_datos` y la
  página Administración → Comprobación de datos.
- Limpiezas: lo que se borra solo una vez al día (las importaciones que nadie importó, lo que el descubrimiento ya no
  ve...). Cada una es una función f(ahora) que devuelve cuántas filas ha borrado (o descartado). Las hace
  `manage.py limpieza_diaria`.

Para apuntar una: en <app>/comprobaciones.py, COMPROBACIONES = [f, ...]; en <app>/limpiezas.py, LIMPIEZAS = [f, ...].
También vale el decorador @comprobacion o @limpieza en cualquier módulo que se importe (los de esos dos ficheros se
importan solos). Salen en el orden de INSTALLED_APPS y, dentro de cada app, en el de su lista.

Una que falla no para las demás: su error se apunta en el log y sale en su sitio, con lo que dijo.
"""
import logging
from dataclasses import dataclass, field
from importlib import import_module

import pghistory
from django.apps import apps
from django.db import transaction
from django.urls import NoReverseMatch
from django.utils import timezone
from django.utils.text import capfirst

log = logging.getLogger(__name__)

# las apuntadas con los decoradores (en el orden en que se importaron)
DECORADAS = {'comprobaciones': [], 'limpiezas': []}
AUTOR_LIMPIEZA = 'Limpieza diaria'


def _decorador(tipo):
    def apunta(funcion=None):
        if funcion is None:             # @comprobacion() también vale
            return apunta
        if funcion not in DECORADAS[tipo]:
            DECORADAS[tipo].append(funcion)
        return funcion
    return apunta


comprobacion = _decorador('comprobaciones')
limpieza = _decorador('limpiezas')


@dataclass
class Registrada:
    """Una comprobación o limpieza encontrada: su función (None si su módulo no se pudo importar), su título, su
    explicación y la app en la que está."""
    funcion: object
    titulo: str
    explicacion: str = ''
    app: str = ''
    error: str = ''             # su módulo no se pudo importar


@dataclass
class Fila:
    objeto: object
    texto: str
    url: str | None = None
    tipo: str = ''              # el tipo del objeto, como se ve («Sede»)


@dataclass
class Comprobada:
    registrada: Registrada
    filas: list = field(default_factory=list)
    error: str = ''

    @property
    def titulo(self):
        return self.registrada.titulo

    @property
    def explicacion(self):
        return self.registrada.explicacion

    @property
    def app(self):
        return self.registrada.app

    @property
    def n(self):
        return len(self.filas)


@dataclass
class Limpiada:
    registrada: Registrada
    n: int = 0
    error: str = ''

    @property
    def titulo(self):
        return self.registrada.titulo


def titulo_y_explicacion(funcion):
    """(la 1.ª línea del docstring, lo demás). Sin docstring, el nombre de la función: «proveedores sin uso»."""
    lineas = (getattr(funcion, '__doc__', None) or '').strip().splitlines()
    if not lineas:
        return capfirst(getattr(funcion, '__name__', str(funcion)).replace('_', ' ').strip()), ''
    resto = ' '.join(linea.strip() for linea in lineas[1:] if linea.strip())
    return lineas[0].strip(), resto


def _app_de(funcion):
    return apps.get_containing_app_config(getattr(funcion, '__module__', '') or '')


def _texto_error(e):
    return f'{type(e).__name__}: {e}' if str(e) else type(e).__name__


def _modulo(app, nombre):
    """El módulo <app>.<nombre>, None si no lo tiene; si no se puede importar, la excepción."""
    ruta = f'{app.name}.{nombre}'
    try:
        return import_module(ruta)
    except ModuleNotFoundError as e:
        if e.name == ruta:              # no lo tiene (si falta otra cosa que importa, es un fallo suyo)
            return None
        raise


def _encuentra(tipo, lista):
    """Las registradas de un tipo ('comprobaciones' o 'limpiezas'; lista = 'COMPROBACIONES' o 'LIMPIEZAS')."""
    salida, vistas = [], set()

    def anade(funcion, app):
        if funcion in vistas:
            return
        vistas.add(funcion)
        titulo, explicacion = titulo_y_explicacion(funcion)
        salida.append(Registrada(funcion, titulo, explicacion, str(app.verbose_name) if app else ''))

    # primero se importan los módulos de todas las apps (así se apuntan también sus decoradas)
    configs, listas, rotos = list(apps.get_app_configs()), {}, {}
    for app in configs:
        try:
            modulo = _modulo(app, tipo)
        except Exception as e:      # noqa: BLE001 (un módulo roto no tapa los de las demás apps)
            log.exception('No se puede importar %s.%s', app.name, tipo)
            rotos[app] = f'No se puede importar: {_texto_error(e)}'
            continue
        listas[app] = list(getattr(modulo, lista, ())) if modulo is not None else []
    # una decorada que está también en la lista de un módulo va con la app de ese módulo
    en_listas = {f for funciones in listas.values() for f in funciones}
    decoradas = [f for f in DECORADAS[tipo] if f not in en_listas]
    for app in configs:
        if app in rotos:
            salida.append(Registrada(None, f'{app.name}.{tipo}', app=str(app.verbose_name), error=rotos[app]))
        for funcion in listas.get(app, ()):
            anade(funcion, app)
        for funcion in decoradas:
            if _app_de(funcion) is app:
                anade(funcion, app)
    for funcion in decoradas:               # las de fuera de las apps, al final
        anade(funcion, _app_de(funcion))
    return salida


def comprobaciones():
    """Todas las comprobaciones apuntadas: [Registrada]."""
    return _encuentra('comprobaciones', 'COMPROBACIONES')


def limpiezas():
    """Todas las limpiezas apuntadas: [Registrada]."""
    return _encuentra('limpiezas', 'LIMPIEZAS')


def url_de_objeto(obj):
    """La ficha de un objeto, o None si no tiene."""
    try:
        return obj.get_absolute_url() if obj is not None and hasattr(obj, 'get_absolute_url') else None
    except NoReverseMatch:
        return None


def _filas(resultado):
    filas = []
    for elemento in resultado or ():
        objeto, texto = elemento if isinstance(elemento, (tuple, list)) else (None, elemento)
        tipo = capfirst(objeto._meta.verbose_name) if hasattr(objeto, '_meta') else ''
        filas.append(Fila(objeto, str(texto), url_de_objeto(objeto), tipo))
    return filas


def comprueba(registradas=None):
    """Pasa las comprobaciones: [Comprobada] con sus filas o su error. Cada una va en su propio punto de guardado: si
    falla en la base de datos, las demás siguen."""
    salida = []
    for r in comprobaciones() if registradas is None else registradas:
        if r.funcion is None:
            salida.append(Comprobada(r, error=r.error))
            continue
        try:
            with transaction.atomic():
                filas = _filas(r.funcion())
        except Exception as e:      # noqa: BLE001 (una que falla no para las demás)
            log.exception('La comprobación «%s» ha fallado', r.titulo)
            salida.append(Comprobada(r, error=_texto_error(e)))
            continue
        salida.append(Comprobada(r, filas))
    return salida


def _numero(resultado):
    """Lo que devuelve una limpieza, en filas: un número, lo que da QuerySet.delete() (n, {...}) o nada."""
    if isinstance(resultado, (tuple, list)):
        resultado = resultado[0] if resultado else 0
    return int(resultado or 0)


def limpia(ahora=None, registradas=None):
    """Hace las limpiezas: [Limpiada] con cuántas filas borró cada una o su error. Cada una en su transacción (si falla,
    no se queda a medias) y con «Limpieza diaria» de autor en el historial (si no pone ella otro)."""
    ahora = ahora or timezone.now()
    salida = []
    for r in limpiezas() if registradas is None else registradas:
        if r.funcion is None:
            salida.append(Limpiada(r, error=r.error))
            continue
        try:
            with transaction.atomic(), pghistory.context(usuario=AUTOR_LIMPIEZA, motivo=r.titulo):
                n = _numero(r.funcion(ahora))
        except Exception as e:      # noqa: BLE001 (una que falla no para las demás)
            log.exception('La limpieza «%s» ha fallado', r.titulo)
            salida.append(Limpiada(r, error=_texto_error(e)))
            continue
        salida.append(Limpiada(r, n))
    return salida
