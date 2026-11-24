"""
Lo que la comprobación de datos lista de nucleo (nucleo/registros.py las encuentra en COMPROBACIONES: cada una devuelve
[(objeto, texto)]; su título, la primera línea de su docstring):

- las filas de cualquier tabla del inventario cuyos Comentarios llevan una nota de la migración («Se llamaba «X»
  (migración).», «Tenía nº de serie «…», el de «…» (migración).»). Siguen en la lista hasta que alguien borra la
  nota de sus Comentarios (lo de antes sigue en el historial);
- los proveedores a los que no apunta nada. Lo que apunta a un proveedor se mira por _meta.related_objects: los
  enlaces que pongan otras apps (máquinas, licencias, personas...) cuentan solos.
"""
import pghistory.models
from django.apps import apps
from django.db.models import Exists, OuterRef

from .models import Base, Proveedor

NOTA_MIGRACION = '(migración)'
LARGO_NOTA = 300


def tablas_del_inventario():
    """Los modelos con Comentarios (los de Base), en el orden de INSTALLED_APPS."""
    return [m for m in apps.get_models() if issubclass(m, Base) and not m._meta.proxy]


def notas_de_migracion(comentarios):
    """Las líneas de unos comentarios que son una nota de la migración, juntas en un texto."""
    notas = [linea.strip() for linea in (comentarios or '').splitlines() if NOTA_MIGRACION in linea]
    texto = ' '.join(notas)
    return texto if len(texto) <= LARGO_NOTA else f'{texto[:LARGO_NOTA - 1].rstrip()}…'


def filas_con_nota_de_la_migracion():
    """Filas con una nota de la migración en sus Comentarios

    Lo que no podía quedarse igual al exportar o al poner al día los datos (un nombre repetido, un login o un nº de
    serie que ya tenía otra fila) se renombró o se quitó, y la fila lo dice en sus Comentarios. Mira sus comentarios,
    arregla lo que haga falta y borra la nota: entonces deja de salir aquí.
    """
    salida = []
    for modelo in tablas_del_inventario():
        # con sus RELACIONADOS: el nombre de un despliegue o de una asignación sale de sus claves ajenas (una consulta
        # por tabla, no por fila)
        filas = (modelo._default_manager.filter(comentarios__contains=NOTA_MIGRACION)
                 .select_related(*getattr(modelo, 'RELACIONADOS', ())).order_by('pk'))
        for obj in filas:
            salida.append((obj, f'{notas_de_migracion(obj.comentarios)} Mira sus comentarios.'))
    return salida


def enlaces(modelo):
    """Lo que apunta a las filas de un modelo desde otras tablas (o desde la suya): sus relaciones inversas, sin las
    tablas del historial."""
    return [r for r in modelo._meta.related_objects
            if (r.one_to_many or r.one_to_one or r.many_to_many)
            and not issubclass(r.related_model, pghistory.models.Event)]


def sin_usar(modelo):
    """Las filas de un modelo a las que no apunta nada (QuerySet)."""
    filas = modelo._default_manager.all()
    for r in enlaces(modelo):
        usan = r.related_model._base_manager.filter(**{f'{r.field.name}__pk': OuterRef('pk')})
        filas = filas.filter(~Exists(usan))
    return filas


def proveedores_sin_uso():
    """Proveedores que no usa nada

    No apunta a ellos nada del inventario (ninguna máquina, licencia, certificado, aplicación, persona...). Si no hacen
    falta, se pueden borrar desde su ficha.
    """
    return [(p, 'No lo usa nada; si no hace falta, se puede borrar.') for p in sin_usar(Proveedor).order_by('nombre')]


COMPROBACIONES = [filas_con_nota_de_la_migracion, proveedores_sin_uso]
