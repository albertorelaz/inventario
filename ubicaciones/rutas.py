"""
Las ubicaciones por su ruta, como se escriben en las plantillas: «Edificio B / Planta 1» dentro de la sede de la fila
y «Sede central · Edificio B / Planta 1» donde no se sabe la sede (o es otra). busca() encuentra la ubicación escrita
así y texto() la escribe; las dos dicen lo mismo, así que lo exportado se vuelve a importar.

Se compara sin mayúsculas, sin tildes y sin mirar los espacios de más; la «/» que separa los niveles lleva al menos un
espacio a un lado («Edificio B /Planta 1» es «Edificio B / Planta 1»): pegada a las dos palabras es parte del nombre
(«Sala E/S»). Dentro de una sede la ruta es única (el nombre no se repite entre hermanas y no lleva « / »), así que
solo es ambigua sin la sede, cuando está en varias.

Hoy la usa la plantilla de Ubicaciones para su «Dentro de» (importar.py); la columna Ubicación de las demás plantillas
(máquinas, periféricos, personas) y su lista desplegable, más adelante.
"""
import re

from django.db.models import F, Func, TextField, Value
from django.db.models.functions import Lower

from .models import SEPARA_NIVELES, SEPARA_SEDE, Sede, Ubicacion

# las que se nombran en un mensaje (las de una ruta ambigua, las que tienen el nombre buscado)
MAX_OPCIONES = 5


class NoEncontrada(ValueError):
    """No hay ninguna ubicación escrita así (o es de otra sede)."""


class Ambigua(ValueError):
    """Hay varias: el mensaje las nombra (con su sede) y opciones las lleva."""

    def __init__(self, mensaje, opciones):
        super().__init__(mensaje)
        self.opciones = opciones


def limpia(texto):
    """El texto sin espacios de más y con la «/» de los niveles escrita « / »: «Edificio B /Planta 1» ->
    «Edificio B / Planta 1» («Sala E/S» se queda igual)."""
    texto = ' '.join(str(texto or '').split())
    return re.sub(r' /\s*|\s*/ ', SEPARA_NIVELES, texto)


def separa(texto):
    """(nombre de la sede, ruta) si se escribió «Sede · ruta»; ('', ruta) si no. Una sede no lleva « · » en su
    nombre, así que separa el primero."""
    texto = limpia(texto)
    sede, separador, ruta = texto.partition(SEPARA_SEDE)
    return (sede.strip(), ruta.strip()) if separador else ('', texto)


def _sin_mayusculas_ni_tildes(expresion):
    """Para comparar en la base de datos: sin mayúsculas, sin tildes y con los espacios seguidos como uno solo."""
    sin_tildes = Func(expresion, function='unaccent', output_field=TextField())
    return Lower(Func(sin_tildes, Value(r'\s+'), Value(' '), Value('g'), function='regexp_replace',
                      output_field=TextField()))


def con_ruta(consulta, ruta):
    """Las de la consulta con esa ruta (su campo ruta), sin mayúsculas, sin tildes y sin mirar los espacios de más.
    También para los grupos de personas (personas.grupos), que guardan su ruta igual."""
    return consulta.annotate(ruta_sin_tildes=_sin_mayusculas_ni_tildes(F('ruta'))).filter(
        ruta_sin_tildes=_sin_mayusculas_ni_tildes(Value(ruta)))


def sede_llamada(nombre):
    """La sede con ese nombre (sin mayúsculas; si no hay, sin tildes, si solo hay una), o None."""
    sede = Sede.objects.filter(nombre__iexact=nombre).first()
    if sede is None:
        parecidas = list(Sede.objects.filter(nombre__unaccent__iexact=nombre)[:2])
        sede = parecidas[0] if len(parecidas) == 1 else None
    return sede


def texto(ubicacion, sede=None):
    """Cómo se escribe: su ruta si es de `sede` (la de la fila: una Sede o su id), «Sede · ruta» si no se sabe o es
    otra (lee su sede: pídela con select_related)."""
    sede_id = getattr(sede, 'pk', sede)
    if sede_id is not None and ubicacion.sede_id == sede_id:
        return str(ubicacion)
    return ubicacion.texto_completo()


def busca(escrita, sede=None, consulta=None):
    """La ubicación escrita así (None si no se escribió nada): su ruta dentro de `sede` (la de la fila, una Sede, si
    se sabe) o «Sede · ruta». Sin sede, la ruta sola vale si solo hay una en todas las sedes. NoEncontrada si no hay
    ninguna o es de otra sede; Ambigua si hay varias. consulta = entre cuáles se busca (todas, si no se dice)."""
    consulta = Ubicacion.objects.all() if consulta is None else consulta
    nombre_sede, ruta = separa(escrita)
    if not ruta:
        return None
    escrita_sede = sede_llamada(nombre_sede) if nombre_sede else None
    if nombre_sede and escrita_sede is None:
        ruta = limpia(escrita)          # no empieza por una sede: el « · » es parte de un nombre
    elif escrita_sede is not None:
        if sede is not None and escrita_sede.pk != sede.pk:
            raise NoEncontrada(f'«{limpia(escrita)}» es de otra sede: tiene que ser de «{sede}»')
        sede, nombre_sede = escrita_sede, ''
    donde = consulta.filter(sede=sede) if sede is not None else consulta
    encontradas = list(con_ruta(donde, ruta).select_related('sede')[:MAX_OPCIONES + 1])
    if len(encontradas) == 1:
        return encontradas[0]
    if encontradas:
        opciones = [u.texto_completo() for u in encontradas[:MAX_OPCIONES]]
        mas = ' y más' if len(encontradas) > MAX_OPCIONES else ''
        raise Ambigua(f'hay varias «{ruta}»: escribe cuál con su sede ('
                      + ', '.join(f'«{o}»' for o in opciones) + f'{mas})', opciones)
    if nombre_sede:
        raise NoEncontrada(f'no hay ninguna sede «{nombre_sede}» (ni ninguna ubicación «{ruta}»)')
    raise NoEncontrada(_no_hay(consulta, sede, ruta))


def _no_hay(consulta, sede, ruta):
    """Por qué no se encuentra: no hay ninguna, está en otra sede o se ha escrito solo su nombre (y no su ruta)."""
    if sede is None:
        mensaje = f'no hay ninguna ubicación «{ruta}»'
    else:
        mensaje = f'no hay ninguna «{ruta}» en la sede «{sede}»'
        fuera = con_ruta(consulta.exclude(sede=sede), ruta).select_related('sede').first()
        if fuera is not None:
            return f'{mensaje} (hay una en «{fuera.sede}», que es otra sede)'
    con_nombre = consulta.filter(sede=sede) if sede is not None else consulta
    # «CPD/Rack 1» por «CPD / Rack 1» (la «/» pegada es parte de un nombre)
    con_espacios = re.sub(r'\s*/\s*', SEPARA_NIVELES, ruta)
    if con_espacios != ruta and con_ruta(con_nombre, con_espacios).exists():
        return f'{mensaje}: los niveles se separan con « / », con espacios («{con_espacios}»)'
    # «Planta 1» por «Edificio B / Planta 1»: se dice cuál es
    nombre = ruta.rpartition(SEPARA_NIVELES)[2]
    con_nombre = list(con_nombre.filter(nombre__unaccent__iexact=nombre).select_related('sede')[:MAX_OPCIONES + 1])
    if con_nombre:
        rutas = [texto(u, sede) for u in con_nombre[:MAX_OPCIONES]]
        mas = ' y más' if len(con_nombre) > MAX_OPCIONES else ''
        return (f'{mensaje}: se escribe con la ruta desde la sede, una dentro de otra ('
                + ', '.join(f'«{r}»' for r in rutas) + f'{mas})')
    return mensaje
