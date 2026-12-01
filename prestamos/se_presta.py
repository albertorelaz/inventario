"""
Qué se puede prestar: una máquina de una categoría que se presta
y un periférico de un tipo que se presta, y nada retirado.

«Se presta» es un campo de la categoría de máquina y del tipo de periférico. Mientras no están (las ramas que los
traen se unen después), vale su valor por defecto: se prestan las máquinas de las categorías De usuario
y todos los periféricos. Cada función mira en cada llamada si el campo existe, no al cargar el módulo:
así vale igual antes y después de tenerlo. Lo retirado sale de RETIRADOS de cada modelo, si lo tiene (el de las
máquinas llega con su estado Retirada; sin él, no se quita ninguna).

Solo se mira al crear el préstamo o al cambiar lo prestado (Prestamo.clean): un préstamo de algo que después deja de
prestarse se sigue editando y devolviendo.
"""
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Q


def _tiene(modelo, campo):
    try:
        modelo._meta.get_field(campo)
    except FieldDoesNotExist:
        return False
    return True


def _retirados_maquinas():
    from maquinas.models import Maquina
    return getattr(Maquina, 'RETIRADOS', None)


def _retirados_perifericos():
    from perifericos.models import Periferico
    return getattr(Periferico, 'RETIRADOS', Q(estado='retirado'))


def _tipo_es_un_enlace():
    """¿El tipo del periférico es un enlace a un tipo con «Se presta»? (hoy es un texto de una lista fija)."""
    from perifericos.models import Periferico
    campo = Periferico._meta.get_field('tipo')
    return campo.is_relation and _tiene(campo.related_model, 'se_presta')


def condicion_maquinas():
    """La condición de las máquinas que se pueden prestar: de una categoría que se presta (vacía en la base, la de su
    tipo: De usuario sí) y sin las retiradas. Una máquina sin categoría no se presta."""
    from maquinas.models import CategoriaMaquina
    if _tiene(CategoriaMaquina, 'se_presta'):
        condicion = Q(categoria__se_presta=True) | Q(categoria__se_presta__isnull=True, categoria__tipo='usuario')
    else:
        condicion = Q(categoria__tipo='usuario')
    retiradas = _retirados_maquinas()
    return condicion if retiradas is None else condicion & ~retiradas


def condicion_perifericos():
    """La de los periféricos: de un tipo que se presta (hoy, todos) y sin los retirados."""
    condicion = ~_retirados_perifericos()
    return Q(tipo__se_presta=True) & condicion if _tipo_es_un_enlace() else condicion


def maquinas_que_se_prestan(qs):
    return qs.filter(condicion_maquinas())


def perifericos_que_se_prestan(qs):
    return qs.filter(condicion_perifericos())


def categoria_se_presta(categoria):
    """¿Se prestan las máquinas de esa categoría? Con el campo, su valor (vacío, el de su tipo); sin él, las De usuario."""
    if categoria is None:
        return False
    valor = getattr(categoria, 'se_presta', None)
    return valor if valor is not None else categoria.tipo == 'usuario'


def tipo_se_presta(periferico):
    """¿Se prestan los periféricos de su tipo? Hoy el tipo es un texto: todos (el valor por defecto)."""
    return getattr(periferico.tipo, 'se_presta', True) is not False


def _texto_tipo(periferico):
    if hasattr(periferico, 'get_tipo_display'):
        return periferico.get_tipo_display()
    return str(periferico.tipo)


def _esta_retirado(cosa, retirados):
    """¿Cumple la condición de lo retirado de su tabla? Mira la fila guardada (lo prestado ya está en la base)."""
    return (retirados is not None and cosa.pk is not None
            and type(cosa)._default_manager.filter(retirados, pk=cosa.pk).exists())


def por_que_no(cosa):
    """None si se puede prestar; si no, por qué, y dónde se cambia."""
    etiqueta = cosa._meta.concrete_model._meta.label
    if etiqueta == 'maquinas.Maquina':
        if _esta_retirado(cosa, _retirados_maquinas()):
            return 'Está retirada.'
        if not cosa.categoria_id:
            return 'No tiene categoría: solo se prestan las máquinas de una categoría que se presta.'
        if not categoria_se_presta(cosa.categoria):
            return (f'La categoría «{cosa.categoria}» no se presta: se cambia en Catálogos → Categorías de '
                    'máquina.')
        return None
    if etiqueta == 'perifericos.Periferico':
        if _esta_retirado(cosa, _retirados_perifericos()):
            return 'Está retirado.'
        if not tipo_se_presta(cosa):
            return f'Los periféricos de tipo «{_texto_tipo(cosa)}» no se prestan: se cambia en su tipo de periférico.'
        return None
    return 'Solo se prestan máquinas y periféricos.'


def se_presta(cosa):
    return por_que_no(cosa) is None
