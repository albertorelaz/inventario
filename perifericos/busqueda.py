"""
Un periférico escrito en una celda de una plantilla (la columna Periférico de los préstamos, por ejemplo): no tiene
nombre, así que se escribe por su nº de inventario o, si no tiene, por su nº de serie (texto), y busca() lo vuelve a
encontrar igual, sin mirar mayúsculas ni los espacios de los lados. Es la misma regla con la que su propia plantilla
sabe si ya está (importacion.reglas.ReglaPeriferico): primero el nº de inventario y después el nº de serie de los que
no tienen nº de inventario.
"""
from .models import Periferico


class NoEncontrado(ValueError):
    """No hay ningún periférico con ese nº de inventario ni ese nº de serie."""


class Ambiguo(ValueError):
    """Hay varios con ese nº (de inventario, o de serie sin nº de inventario): el mensaje dice cómo escribir cuál."""


def busca(texto, consulta=None):
    """El periférico escrito así (None si no se ha escrito nada), entre los de `consulta` (todos, si no se dice): el
    que tiene ese nº de inventario o, si no hay ninguno, el que tiene ese nº de serie (primero entre los que no tienen
    nº de inventario, y si no, entre todos). NoEncontrado si no hay ninguno; Ambiguo si hay varios."""
    escrito = str(texto or '').strip()               # como lo guarda Periferico.clean: los espacios de dentro cuentan
    if not escrito:
        return None
    consulta = Periferico.objects.all() if consulta is None else consulta
    por_inventario = list(consulta.filter(num_inventario__iexact=escrito)[:2])
    if len(por_inventario) > 1:
        raise Ambiguo(f'hay varios periféricos con el nº de inventario «{escrito}»')
    if por_inventario:
        return por_inventario[0]
    for donde, cuales in ((consulta.filter(num_inventario=''), 'sin nº de inventario'), (consulta, '')):
        por_serie = list(donde.filter(num_serie__iexact=escrito)[:2])
        if len(por_serie) > 1:
            raise Ambiguo(f'hay varios periféricos {cuales + " " if cuales else ""}con el nº de serie «{escrito}»: '
                          'escribe su nº de inventario')
        if por_serie:
            return por_serie[0]
    raise NoEncontrado(f'no hay ningún periférico con el nº de inventario ni el nº de serie «{escrito}»')


def texto(periferico):
    """Cómo se escribe en una celda, para que busca() lo vuelva a encontrar: su nº de inventario o, si no tiene, su nº
    de serie. Vacío si no tiene ninguno de los dos (no se puede escribir en una celda: se reconoce en su ficha)."""
    return periferico.num_inventario or periferico.num_serie
