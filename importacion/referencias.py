"""
Las referencias de las importaciones: cómo encuentra una celda lo que nombra de otra tabla y cómo lo escribe la
exportación, para que lo exportado vuelva a su sitio. Las reglas de las plantillas (importacion.reglas: Regla.contacto,
busca_contacto y busca_persona) y la exportación (exportar.Valores.persona) son las únicas que buscan y escriben
personas: las columnas de las demás plantillas las llaman.

Personas («¿Cómo se identifica a una persona?»):
- persona(texto): la persona que nombra una celda (el responsable de algo, a quién se asigna...). Por este orden:
  (a) la que tiene ese texto como clave: lo primero que tenga de login, código y correo, que no se repite. Así lo
      exportado vuelve a su sitio aunque otra persona con login comparta su código o su correo;
  (b) personas.busqueda.busca: su login; si no hay ninguna, su código, y si tampoco, su correo. Gana el primer
      paso que encuentra a alguien; varias en un mismo paso son ambiguas (el error las nombra). También las que crea
      una hoja anterior del mismo libro (pendientes);
  (c) «clave · nombre», como se ve en la web y como lo daban las listas desplegables de antes, si el nombre es el
      suyo;
  (d) sin login, su nombre, si es la única sin login que se llama así (las de una base sin login ni correo y los
      ficheros de antes). exporta_global renombra con « (2)» a las sin login que se llaman igual.
  None si la celda está vacía; personas.busqueda.NoEncontrada si no hay ninguna y Ambigua si hay varias.
- texto_persona(p): cómo la escribe la exportación (y como la vuelve a encontrar persona()): su clave o, si no tiene,
  su nombre.

Las plantillas automáticas (importacion.automaticas.ReglaFormulario.busca: el responsable de una sede, de una
ubicación o de un grupo...) buscan a las personas igual, y sus listas desplegables las dan por su clave.

Lo creado en el mismo libro se completa siempre: el responsable de una sede, de una
ubicación o de un grupo puede ser una persona que da de alta la hoja Personas del mismo fichero, que va detrás (las
personas nombran sus sedes, ubicaciones y grupos). personas_del_libro(hojas) dice qué personas da de alta el fichero
(por su login, su código y su correo y, sin login, por su nombre), leídas de las celdas antes de revisar nada; la
fila de una hoja de antes que nombra a una de ellas se crea sin ese responsable, que se pone al acabar
(proceso.Analisis._segundas_pasadas).

Grupos de personas: por su ruta («Informática / Sistemas») o solo por su nombre, que
no se repite en toda la base, con personas.grupos.busca; la exportación los escribe por su ruta (personas.grupos.texto).
Lo usan Regla.grupo (el Departamento de las licencias, «Usada por» de las aplicaciones), ReglaFormulario.busca y
exportar.Valores.texto.

Máquinas (su clave: el nombre, único entre las no retiradas, que permite reutilizar los hostnames): una celda que nombra una máquina la busca primero
entre las que no están retiradas, después entre las que crea el mismo libro, después entre las retiradas (con el aviso
«está retirada») y, por último, como «Nombre (retirada)» (Regla.busca_maquina y ReglaFormulario.busca). La exportación
escribe así (exportar.Valores.maquina) la retirada que se llama como otra en uso. retiradas(): cuáles son
(Maquina.RETIRADOS); sin él, ninguna, y todo sigue como si no hubiera retiradas.
"""
from django.db.models import Q, Value
from django.db.models.functions import Lower

from maquinas.models import Maquina
from personas import busqueda
from personas.models import Contacto, clave_de_la_persona

from .valores import clave as sin_tildes
from .valores import texto as texto_de_la_celda

# como se ve una persona en la web y en los desplegables: «ana.gil · Ana Gil» (Contacto.__str__)
CON_SU_NOMBRE = ' · '
# lo que añaden a su mensaje una persona que no está y una que no se sabe cuál es
DONDE_ESTAN = ' (Personas)'
CUAL_ES = ': escribe su login (o ponle un login o un código)'
# y un grupo de personas que no está (personas.grupos.NoEncontrado)
DONDE_ESTAN_LOS_GRUPOS = ' (Personas → Grupos de personas)'


def persona(texto, pendientes=None, consulta=None):
    """La persona que nombra el texto de una celda: el Contacto, un Pendiente (importacion.reglas) si es una de las que
    crea una hoja anterior del mismo libro, o None si no se escribió nada. NoEncontrada si no hay ninguna; Ambigua si
    hay varias. pendientes: los de la importación (Analisis.pendientes) mientras lo nuevo aún no está guardado (lo ya
    guardado se encuentra en la base: con ellos contaría dos veces). consulta: entre qué personas se busca (todas, si
    no se dice)."""
    texto = str(texto or '').strip()
    if not texto:
        return None
    consulta = Contacto.objects.all() if consulta is None else consulta
    la_suya = por_su_clave(texto, consulta)
    if la_suya is not None:
        return la_suya
    try:
        return busqueda.busca(texto, pendientes, consulta)
    except busqueda.Ambigua as e:
        raise busqueda.Ambigua(f'{e}{CUAL_ES}', e.opciones) from None
    except busqueda.NoEncontrada as e:
        no_esta = f'{e}{DONDE_ESTAN}'
    encontrada = _con_su_nombre(texto, consulta)
    if encontrada is None:
        encontrada = _sin_login(texto, consulta)
    if encontrada is None:
        raise busqueda.NoEncontrada(no_esta)
    return encontrada


def por_su_clave(texto, consulta=None):
    """La persona cuya clave (lo primero que tenga de login, código y correo) es ese texto, sin mayúsculas; None si no
    hay (la clave no se repite: restricción persona_clave_unica)."""
    consulta = Contacto.objects.all() if consulta is None else consulta
    return consulta.alias(clave=clave_de_la_persona()).filter(clave=Lower(Value(texto.strip()))).first()


def _con_su_nombre(texto, consulta):
    """«clave · nombre» (como se ve en la web): la persona de lo de delante (por su clave o por su login, su código o su correo), si se llama como lo de
    detrás (sin mirar mayúsculas, tildes ni espacios de más); None si no. Ambigua si lo de delante lo es."""
    delante, separa, detras = (x.strip() for x in texto.partition(CON_SU_NOMBRE))
    if not (separa and delante and detras):
        return None
    encontrada = por_su_clave(delante, consulta)
    if encontrada is None:
        try:
            encontrada = busqueda.busca(delante, consulta=consulta)
        except busqueda.NoEncontrada:
            return None
        except busqueda.Ambigua as e:
            raise busqueda.Ambigua(f'{e}{CUAL_ES}', e.opciones) from None
    return encontrada if sin_tildes(encontrada.nombre) == sin_tildes(detras) else None


def _sin_login(texto, consulta):
    """La persona sin login que se llama así, si es la única (sin mirar mayúsculas); None si no hay ninguna. Ambigua si
    hay varias: se nombran con su código o su correo, si lo tienen."""
    encontradas = list(consulta.filter(Q(login=None) | Q(login=''), nombre__iexact=texto)
                       .order_by('pk')[:busqueda.MAX_OPCIONES + 1])
    if len(encontradas) == 1:
        return encontradas[0]
    if not encontradas:
        return None
    opciones = [f'{p.nombre} ({p.clave()[1]})' if p.clave()[1] else p.nombre for p in encontradas]
    mas = ' y más' if len(opciones) > busqueda.MAX_OPCIONES else ''
    opciones = opciones[:busqueda.MAX_OPCIONES]
    raise busqueda.Ambigua(f'hay varias personas sin login que se llaman «{texto}»: '
                           + ', '.join(f'«{o}»' for o in opciones) + mas
                           + ': escribe su código o su correo (o ponle un login o un código)', opciones)


def texto_persona(p):
    """Cómo se escribe una persona en una celda (la exportación, y como la encuentra persona()): su clave (lo primero
    que tenga de login, código y correo, que no se repite) o, si no tiene, su nombre. '' si no hay persona."""
    if p is None:
        return ''
    return p.clave()[1] or p.nombre


# ------------------------------------------------------------------------------------------------ máquinas
# lo que lleva detrás la que está retirada y se llama como otra en uso («PC-01 (retirada)»)
RETIRADA = ' (retirada)'


def retiradas():
    """Las máquinas retiradas (la condición Maquina.RETIRADOS), o None si no hay estado Retirada: entonces ninguna
    cuenta como retirada."""
    return getattr(Maquina, 'RETIRADOS', None)


def sin_retirada(texto):
    """El nombre de delante de «Nombre (retirada)» (sin mirar mayúsculas ni espacios de más), o None si el texto no
    acaba así."""
    texto = ' '.join(str(texto or '').split())
    if texto.lower().endswith(RETIRADA.lower()) and len(texto) > len(RETIRADA):
        return texto[:-len(RETIRADA)].strip()
    return None


def con_retirada(nombre):
    """Cómo se escribe la máquina retirada que se llama como otra en uso: «Nombre (retirada)»."""
    return f'{nombre}{RETIRADA}'


# ------------------------------------------------------------------------------------------------ lo del mismo libro
class EnElLibro(str):
    """Dónde da de alta el fichero a una persona: «hoja «Personas», fila 3», con la hoja (su título), el número de la
    fila y la clave de su plantilla (para saber si su hoja va detrás de la que la nombra)."""

    def __new__(cls, hoja, fila, plantilla):
        texto = super().__new__(cls, f'hoja «{hoja}», fila {fila}')
        texto.hoja, texto.fila, texto.plantilla = hoja, fila, plantilla
        return texto


def personas_del_libro(hojas):
    """{texto sin mayúsculas, tildes ni espacios de más (valores.clave): EnElLibro} de las personas que dan de alta las
    hojas de personas.Contacto de un fichero (la de hoy, «Personas», o con su nombre de antes): su login, su código y
    su correo y, en las filas sin login, su nombre. Se lee de las celdas (fila.datos), antes de revisar nada: dice
    quién estará al acabar, si su fila no tiene errores. Lo que tienen dos filas (un correo compartido), el de la fila
    en la que es su clave (lo primero que tiene de login, código y correo) y, si no, el de la primera."""
    salida, otras = {}, {}
    for hoja in hojas:
        if hoja.plantilla.modelo != Contacto._meta.label:
            continue
        for fila in hoja.filas:
            donde = EnElLibro(hoja.titulo, fila.numero, hoja.plantilla.clave)
            textos = [texto_de_la_celda(fila.datos.get(c)) for c in ('login', 'codigo', 'correo')]
            if not textos[0]:
                textos.append(texto_de_la_celda(fila.datos.get('nombre')))
            textos = [t for t in textos if t]
            if textos:
                salida.setdefault(sin_tildes(textos[0]), donde)
            for texto in textos[1:]:
                otras.setdefault(sin_tildes(texto), donde)
    return {**otras, **salida}

