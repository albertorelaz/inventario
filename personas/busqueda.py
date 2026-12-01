"""
Encontrar a una persona, como en las plantillas.

- busca(texto): la que nombra una celda (el responsable de algo, a quién se asigna...): lo escrito es su login; si no
  hay ninguna con ese login, su código, y si tampoco, su correo; sin mayúsculas ni espacios a los lados. Gana el primer
  paso que encuentra a alguien, aunque otro paso diera otra persona (lo escrito es el login de una y el correo de
  otra: es la del login). Si en un mismo paso salen varias (un correo que comparten dos), es ambigua y el error
  las nombra. También encuentra a las que se crean antes en el mismo libro (los Pendiente de importacion.reglas, por su
  login, su código o su correo: PENDIENTES), que cuentan como una más en su paso.
- identifica(login, codigo, correo): la persona de una fila de la plantilla Personas, por lo primero que tenga de
  login, código y correo (su clave: models.clave_de_la_persona): la que se reconoce por lo mismo y, si no hay, la única
  que tiene ese mismo dato. No se busca cada dato de la fila por separado: dos personas pueden compartir el código (dos
  externas del mismo proveedor) o el correo, y una fila con su propio login es otra persona aunque comparta los demás.
  En importa_global, solo por su clave: cada fila vuelve a entrar como la que es.

La plantilla Personas usa identifica(); las columnas de las demás plantillas que nombran a una persona, busca() a
través de importacion.referencias.persona (que antes mira su clave y después, «clave · nombre» y, sin login, su
nombre).
"""
from django.db.models import Value
from django.db.models.functions import Lower

from .models import RECONOCE, Contacto, clave_de_la_persona

# las que se nombran en el mensaje de una búsqueda ambigua
MAX_OPCIONES = 5
# el tipo de Pendiente (importacion.reglas.PENDIENTES) con el que se apunta, por cada paso, a las que se crean en el
# mismo libro: {clave del valor: {'nombre': el valor, 'textos': [cómo se dice en un mensaje cada una que lo tiene]}}
PENDIENTES = {'login': 'contacto', 'codigo': 'contacto-codigo', 'correo': 'contacto-correo'}


class NoEncontrada(ValueError):
    """No hay ninguna persona con ese login, código ni correo."""


class Ambigua(ValueError):
    """En el primer paso que encuentra a alguien salen varias: el mensaje las nombra y opciones las lleva."""

    def __init__(self, mensaje, opciones):
        super().__init__(mensaje)
        self.opciones = opciones


def clave(login='', codigo='', correo=''):
    """(campo, valor) con el que se reconoce a quien tiene estos datos: el primero que tenga de login, código y correo,
    sin espacios a los lados; (None, '') si no tiene ninguno. Como Contacto.clave()."""
    datos = {'login': login, 'codigo': codigo, 'correo': correo}
    return next(((campo, valor) for campo, valor in ((c, str(datos[c] or '').strip()) for c, _ in RECONOCE) if valor),
                (None, ''))


def identifica(login='', codigo='', correo='', consulta=None, solo_su_clave=False):
    """La persona de quien tiene estos datos (los de una fila de la plantilla Personas), por lo primero que tenga de
    login, código y correo (su clave), sin mayúsculas: la que se reconoce por lo mismo (su misma clave, que no se
    repite) o, si no hay, la única que tiene ese mismo dato (una fila con solo el código de alguien que además tiene
    login). Lo que viene después en la fila no se mira: una fila con login es otra persona si ese login no está, aunque
    comparta el código o el correo con alguien.
    None si no hay ninguna o no tiene ni login, ni código, ni correo; Ambigua si ese dato lo tienen varias (un correo
    que comparten dos). solo_su_clave: solo la que tiene su misma clave (importa_global: cada fila es una persona, y
    dos pueden compartir el código o el correo). consulta: entre qué personas se busca (todas, si no se dice)."""
    campo, valor = clave(login, codigo, correo)
    if not valor:
        return None
    consulta = Contacto.objects.all() if consulta is None else consulta
    la_suya = consulta.alias(clave=clave_de_la_persona()).filter(clave=Lower(Value(valor))).first()
    if la_suya is not None or solo_su_clave:
        return la_suya
    encontradas = list(consulta.filter(**{f'{campo}__iexact': valor}).order_by('pk')[:MAX_OPCIONES + 1])
    if len(encontradas) > 1:
        raise _ambigua(dict(RECONOCE)[campo], valor, [str(p) for p in encontradas])
    return encontradas[0] if encontradas else None


def _ambigua(que, texto, opciones):
    mas = ' y más' if len(opciones) > MAX_OPCIONES else ''
    return Ambigua(f'hay varias personas con {que} «{texto}»: '
                   + ', '.join(f'«{o}»' for o in opciones[:MAX_OPCIONES]) + mas, opciones[:MAX_OPCIONES])


def busca(texto, pendientes=None, consulta=None):
    """La persona que nombra el texto de una celda (su login, su código o su correo): el Contacto, un Pendiente si es
    una de las que se crean antes en el mismo libro, o None si no se escribió nada. NoEncontrada si no hay ninguna;
    Ambigua si en el primer paso que encuentra a alguien salen varias.
    pendientes: los de la importación (Analisis.pendientes) mientras lo nuevo aún no está guardado; importa_global, que
    guarda cada fila al revisarla, no los pasa (ya están en la base). consulta: entre qué personas se busca (todas, si
    no se dice)."""
    texto = str(texto or '').strip()
    if not texto:
        return None
    consulta = Contacto.objects.all() if consulta is None else consulta
    for campo, que in RECONOCE:
        encontradas = list(consulta.filter(**{f'{campo}__iexact': texto}).order_by('pk')[:MAX_OPCIONES + 1])
        nuevas = _del_libro(pendientes, campo, texto)
        if len(encontradas) + len(nuevas) == 1:
            return encontradas[0] if encontradas else nuevas[0][0]
        if encontradas or nuevas:
            raise _ambigua(que, texto, [str(p) for p in encontradas] + [t for _, t in nuevas])
    raise NoEncontrada(f'no hay ninguna persona con el login, el código o el correo «{texto}»')


def _del_libro(pendientes, campo, texto):
    """[(Pendiente, cómo se dice)] de las que se crean antes en el mismo libro con ese valor en ese campo."""
    if not pendientes:
        return []
    from importacion.reglas import Pendiente
    from importacion.valores import clave as sin_tildes
    tipo = PENDIENTES[campo]
    apuntada = pendientes.get(tipo, {}).get(sin_tildes(texto))
    if not apuntada:
        return []
    return [(Pendiente(tipo, apuntada['nombre']), t) for t in apuntada.get('textos') or [apuntada['nombre']]]
