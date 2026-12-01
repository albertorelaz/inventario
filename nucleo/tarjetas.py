"""
Las tarjetas que una app pone en la ficha de un modelo de otra sin tocar su plantilla ni su vista.

Para poner una: en <app>/fichas.py,

    TARJETAS = [Tarjeta('ubicaciones.Sede', 'ubicaciones/inc/sede_ubicaciones.html', ubicaciones_de_la_sede, orden=10)]

- datos(obj, peticion) devuelve un dict con lo que pinta su plantilla, o None si la tarjeta no sale (sin permiso para
  verlo o sin nada que enseñar). La plantilla lo recibe como `t` (t.filas, t.n...) y también `object`, la ficha.
- Salen en la pestaña General de toda ficha (Ficha.get_context_data, en ctx['tarjetas']), entre el bloque derecha de
  nucleo/ficha.html y «Relacionado»: también en las fichas con plantilla propia que no tapan el bloque contenido.
- Se buscan una vez por proceso, en el orden de INSTALLED_APPS; luego van por su `orden` (de menor a mayor; si
  empatan, por el de las apps).
- Una tarjeta que falla no se tapa: el error sale en la página y en las pruebas.

Solo tarjetas: las pestañas y las filas de Datos que pone otra app van por nucleo.ficha (PESTANAS_DE_FUERA y
CAMPOS_DE_FUERA).

Y unas ayudas para escribirlas: sin_retirados(qs), campo_hacia(modelo, destino, nombres), TOPE, parte(...) (una
lista con sus primeras filas, para nucleo/inc/partes.html), puede_ver(peticion, modelo), ver_las(modelo, n) y
cuenta(qs).
"""
import functools
from collections.abc import Callable
from dataclasses import dataclass

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist
from django.db.models import F, Func, IntegerField, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils.text import capfirst

from .registros import _modulo

# las filas que enseña cada lista de una tarjeta; el resto, con «Ver las N» a la lista filtrada
TOPE = 10

# los modelos de nombre masculino: «Ver los 12» (los demás, «Ver las 12»)
MASCULINOS = {'perifericos.periferico', 'certificados.certificado', 'personas.grupocontactos', 'nucleo.proveedor',
              'aplicaciones.despliegue', 'aplicaciones.software'}

# lo que cuenta como retirado en los modelos que no tienen RETIRADOS ni CAMPO_BAJA: la aplicación Retirada
APANOS_RETIRADOS = {
    'aplicaciones.aplicacion': Q(estado='retirada'),
}


@dataclass(frozen=True)
class Tarjeta:
    modelo: str                 # 'app.Modelo': la ficha en la que sale
    plantilla: str              # 'app/inc/x.html'
    datos: Callable             # datos(obj, peticion) -> dict | None
    orden: int = 50


@functools.cache
def todas():
    """Las tarjetas de todas las apps (las TARJETAS de sus fichas.py), por su orden. Una vez por proceso."""
    lista = []
    for app in apps.get_app_configs():
        modulo = _modulo(app, 'fichas')
        if modulo is not None:
            lista.extend(getattr(modulo, 'TARJETAS', []))
    return tuple(sorted(lista, key=lambda t: t.orden))


def de(obj, peticion):
    """Las tarjetas de la ficha de obj que salen: [{'plantilla': ..., **datos}]."""
    modelo = obj._meta.label_lower
    salida = []
    for tarjeta in todas():
        if tarjeta.modelo.lower() != modelo:
            continue
        datos = tarjeta.datos(obj, peticion)
        if datos is not None:
            salida.append({'plantilla': tarjeta.plantilla, **datos})
    return salida


def retirados(modelo):
    """El Q de lo retirado de un modelo, o None si no tiene: su RETIRADOS; si no, su casilla de baja
    (CAMPO_BAJA: licencias y certificados); si no, el apaño de APANOS_RETIRADOS. Se lee cada vez (las pruebas lo
    cambian con mock.patch.object)."""
    q = getattr(modelo, 'RETIRADOS', None)
    if q is not None:
        return q
    campo = getattr(modelo, 'CAMPO_BAJA', None)
    if campo:
        return Q(**{campo: True})
    return APANOS_RETIRADOS.get(modelo._meta.label_lower)


def sin_retirados(qs):
    """El queryset sin lo retirado (ver retirados())."""
    q = retirados(qs.model)
    return qs if q is None else qs.exclude(q)


def campo_hacia(modelo, destino, nombres):
    """El primero de `nombres` que es un campo de modelo que apunta a destino (un modelo o 'app.Modelo'), o None: para
    una tarjeta que vale con más de un modelo o con un campo que puede no estar, campo_hacia(Maquina, Sede, 'sede')."""
    if isinstance(destino, str):
        destino = apps.get_model(destino)
    for nombre in (nombres,) if isinstance(nombres, str) else nombres:
        try:
            campo = modelo._meta.get_field(nombre)
        except FieldDoesNotExist:
            continue
        if (campo.many_to_one or campo.one_to_one) and campo.concrete and campo.related_model is destino:
            return nombre
    return None


def puede_ver(peticion, modelo):
    """¿La cuenta de la petición puede ver la tabla de modelo? Cada parte de una tarjeta, solo a quien puede."""
    return peticion.user.has_perm(f'{modelo._meta.app_label}.view_{modelo._meta.model_name}')


def ver_las(modelo, n):
    """«Ver las 12» o, si el nombre del modelo es masculino, «Ver los 12»: el enlace a la lista entera."""
    return f'Ver {"los" if modelo._meta.label_lower in MASCULINOS else "las"} {n}'


def cuenta(qs):
    """Cuántas filas tiene qs, como subconsulta de una fila (COUNT sin agrupar), para anotarlo en otra consulta: qs
    lleva su OuterRef."""
    return Coalesce(Subquery(qs.order_by().annotate(n=Func(F('pk'), function='COUNT', output_field=IntegerField()))
                             .values('n')[:1]), 0)


def parte(clave, qs, url=None, fila=None, titulo=None):
    """Una parte de una tarjeta que enseña una lista (nucleo/inc/partes.html): cuántas hay en qs, las TOPE primeras
    en su orden y «Ver las N» a url, su lista ya filtrada (None si la lista no tiene ese filtro: sale «y N más», sin
    enlace). qs ya va sin lo retirado. fila(obj) da lo que la plantilla pinta al lado de cada una: {'detalle': texto
    en gris, 'insignias': [{'color', 'texto'}], 'rojo': True}. Dos consultas (una si no hay ninguna)."""
    modelo = qs.model
    n = qs.count()
    primeras = list(qs.select_related(*modelo.RELACIONADOS)[:TOPE]) if n else []
    return {'clave': clave, 'titulo': titulo or capfirst(modelo._meta.verbose_name_plural), 'icono': modelo.ICONO,
            'n': n, 'filas': [{'o': o, **(fila(o) if fila else {})} for o in primeras], 'mas': max(0, n - TOPE),
            'url': url, 'ver': ver_las(modelo, n)}
