"""
Encontrar un grupo de personas como se escribe en las plantillas: por su ruta, desde el que no está dentro de ninguno
(«Informática / Sistemas»), o por su nombre, que no se repite en toda la base («Sistemas»). busca() encuentra el grupo
escrito así y texto() lo escribe (su ruta); las dos dicen lo mismo, así que lo exportado se vuelve a importar.

Se compara sin mayúsculas, sin tildes y sin mirar los espacios de más; la «/» que separa los niveles lleva al menos un
espacio a un lado, como en las ubicaciones (ubicaciones.rutas.limpia): pegada a las dos palabras es parte del nombre.

La usan la plantilla «Grupos de personas» para su «Dentro de» (importar.py), la columna Grupos de la plantilla
Personas (importacion.reglas.ReglaContacto) y las demás columnas que nombran un grupo (importacion.reglas.Regla.grupo:
el departamento de una licencia, «Usada por» de una aplicación...; las de las plantillas automáticas, con
importacion.automaticas.ReglaFormulario.busca).
"""
import re

from ubicaciones.rutas import con_ruta, limpia

from .models import SEPARA_NIVELES, GrupoContactos

# los que se nombran en un mensaje (los de una ruta o un nombre ambiguos)
MAX_OPCIONES = 5
# como se apuntan los que crea una hoja anterior del mismo fichero (importacion.automaticas.tipo_pendiente), por su
# nombre y por su ruta: {clave: {'nombre': su nombre, 'ruta': su ruta}}
TIPO = 'personas.GrupoContactos'


class NoEncontrado(ValueError):
    """No hay ningún grupo con esa ruta ni con ese nombre."""


class Ambiguo(ValueError):
    """Hay varios (solo pasa con lo que solo cambia en tildes): el mensaje los nombra por su ruta y opciones los
    lleva."""

    def __init__(self, mensaje, opciones):
        super().__init__(mensaje)
        self.opciones = opciones


def texto(grupo):
    """Cómo se escribe: su ruta («Informática / Sistemas»)."""
    return str(grupo)


def busca(escrito, pendientes=None, consulta=None):
    """El grupo escrito en una celda (None si no se escribió nada): el de esa ruta o, si no hay, el que se llama así
    (también el de un nombre con « / » que entró con un Excel de inventario: importa_global lo carga tal cual). Un
    Pendiente (importacion.reglas) si es uno que crea una hoja anterior del mismo libro, por su ruta o por su nombre.
    NoEncontrado si no hay ninguno; Ambiguo si hay varios. pendientes: los de la importación (Analisis.pendientes)
    mientras lo nuevo aún no está guardado; importa_global, que guarda cada fila al revisarla, no los necesita.
    consulta: entre cuáles se busca (todos, si no se dice)."""
    escrito = limpia(escrito)
    if not escrito:
        return None
    consulta = GrupoContactos.objects.all() if consulta is None else consulta
    encontrados = list(con_ruta(consulta, escrito)[:MAX_OPCIONES + 1]) or list(
        consulta.filter(nombre__unaccent__iexact=escrito)[:MAX_OPCIONES + 1])
    if len(encontrados) > 1:
        # lo que solo cambia en tildes: el que está escrito igual, si es uno
        iguales = [g for g in encontrados if escrito.lower() in (' '.join(str(g).split()).lower(), g.nombre.lower())]
        encontrados = iguales if len(iguales) == 1 else encontrados
    if len(encontrados) == 1:
        return encontrados[0]
    if encontrados:
        opciones = [str(g) for g in encontrados[:MAX_OPCIONES]]
        mas = ' y más' if len(encontrados) > MAX_OPCIONES else ''
        raise Ambiguo(f'hay varios grupos de personas «{escrito}»: escribe cuál con su ruta ('
                      + ', '.join(f'«{o}»' for o in opciones) + f'{mas})', opciones)
    apuntado = del_libro(pendientes, escrito)
    if apuntado is not None:
        return apuntado
    raise NoEncontrado(_no_hay(consulta, escrito))


def del_libro(pendientes, escrito):
    """El Pendiente del grupo que crea una hoja anterior del mismo libro con esa ruta o ese nombre, o None."""
    if not pendientes:
        return None
    from importacion.reglas import Pendiente
    from importacion.valores import clave
    apuntado = pendientes.get(TIPO, {}).get(clave(escrito))
    return Pendiente(TIPO, apuntado['nombre']) if apuntado else None


def _no_hay(consulta, escrito):
    """Por qué no se encuentra: no hay ninguno, la «/» va pegada o la ruta no es la suya (está en otro sitio)."""
    mensaje = f'no hay ningún grupo de personas «{escrito}»'
    # «Informática/Sistemas» por «Informática / Sistemas» (la «/» pegada es parte de un nombre)
    con_espacios = re.sub(r'\s*/\s*', SEPARA_NIVELES, escrito)
    if con_espacios != escrito and con_ruta(consulta, con_espacios).exists():
        return f'{mensaje}: los niveles se separan con « / », con espacios («{con_espacios}»)'
    # «Dirección / Sistemas» cuando «Sistemas» está en otro sitio: se dice dónde
    nombre = escrito.rpartition(SEPARA_NIVELES)[2]
    if nombre != escrito:
        otros = [str(g) for g in consulta.filter(nombre__unaccent__iexact=nombre)[:MAX_OPCIONES]]
        if otros:
            return (f'{mensaje}: «{nombre}» está en ' + ', '.join(f'«{o}»' for o in otros) + ' (se escribe con su ruta '
                    'desde el de más arriba, o solo con su nombre)')
    return mensaje
