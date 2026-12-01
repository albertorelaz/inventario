"""
Lo que una misma página lee varias veces de la base de datos (los Ajustes, el menú, las categorías de máquina, los
tipos de periférico, los campos personalizados, las plantillas de importación) se calcula una sola vez por petición.

El middleware PorPeticion abre un almacén vacío al empezar cada petición y lo tira al acabar. Fuera de una petición
(el escáner, los scripts, una prueba que llama a una función suelta) no hay almacén y todo se calcula cada vez, como
siempre, salvo dentro de almacen(): el trabajo de la cola de tareas de la importación (importacion/segundo_plano.py)
lee así lo mismo una sola vez, como una página. Guardar o borrar algo de lo que se guarda aquí vacía el almacén (ver
NucleoConfig.ready() y, los tipos de periférico, PerifericosConfig.ready()): lo que se pinte después en la misma
petición ya lo ve.
"""
from contextlib import contextmanager
from contextvars import ContextVar

_almacen = ContextVar('inventario_peticion', default=None)


def una_vez(clave, calcula):
    """El valor de `clave` en esta petición: lo calcula la primera vez y luego lo repite."""
    almacen = _almacen.get()
    if almacen is None:
        return calcula()
    if clave not in almacen:
        almacen[clave] = calcula()
    return almacen[clave]


def olvida(*args, **kwargs):
    """Vacía el almacén de la petición (vale como receptor de señales: post_save, post_delete...)."""
    almacen = _almacen.get()
    if almacen:
        almacen.clear()


@contextmanager
def almacen():
    """Lo de dentro (en este hilo) tiene un almacén nuevo, el mismo que tiene una página: fuera de la web (la cola de
    tareas, un script), los catálogos y los campos personalizados se leen una vez y no en cada fila. Al salir se tira
    (y vuelve el de antes, si lo había)."""
    marca = _almacen.set({})
    try:
        yield
    finally:
        _almacen.reset(marca)


class PorPeticion:
    """Middleware: un almacén nuevo en cada petición."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with almacen():
            return self.get_response(request)


def categorias():
    """Todas las categorías de máquina, por nombre: las piden el menú (tres veces: una por sección) y las plantillas
    de importación."""
    from maquinas.models import CategoriaMaquina
    return una_vez('categorias', lambda: list(CategoriaMaquina.objects.order_by('nombre')))


def tipos_de_periferico():
    """Todos los tipos de periférico, en el orden del menú: los piden el menú, el título de la lista y su ficha."""
    from perifericos.models import TipoPeriferico
    return una_vez('tipos_de_periferico', lambda: list(TipoPeriferico.objects.order_by('orden', 'nombre')))


def campos_personalizados(tabla=None):
    """Los campos personalizados (de una tabla: 'app.Modelo'), en el orden en que se crearon y con su categoría o su
    tipo de periférico ya leídos: los piden la tabla, los filtros, las plantillas y la exportación de una misma
    página."""
    from .models import CampoPersonalizado
    todos = una_vez('campos_personalizados',
                    lambda: list(CampoPersonalizado.objects.select_related('categoria', 'tipo_periferico')))
    return list(todos) if tabla is None else [c for c in todos if c.tabla == tabla]


def campos_de(modelo, categoria_id=None, tipo_periferico_id=None):
    """Los campos personalizados que lleva una fila de esa tabla: los generales y los de su categoría (máquinas) o su
    tipo (periféricos), por su id, de los ya leídos en la petición: al importar, el formulario de cada fila los
    volvería a pedir."""
    tabla = modelo if isinstance(modelo, str) else modelo._meta.label
    return [c for c in campos_personalizados(tabla)
            if (not c.categoria_id or c.categoria_id == categoria_id)
            and (not c.tipo_periferico_id or c.tipo_periferico_id == tipo_periferico_id)]
