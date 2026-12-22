"""
Lectura del fichero subido, Excel o CSV: qué hoja es de qué plantilla (en un Excel, por su nombre o uno que tuvo; un
CSV es una sola hoja de la plantilla que se elige al subirlo), qué columna es cada cabecera (sin mirar mayúsculas,
tildes ni el «*»; también por un título antiguo o por el nombre de su campo, Columna.alias) y los valores de cada
fila. Las cabeceras que no son de la plantilla no se leen y bloquean su hoja hasta marcarlas «ignorar» en la revisión
(no se pierden columnas en silencio); las que solo salen al exportar y la columna
«Errores» del Excel de errores se reconocen y no se leen. Un CSV puede ir separado por «;» (el de Excel en español), «,» o tabuladores, y en UTF-8
o en la codificación de Windows: se averigua sola. No se ejecutan fórmulas ni macros: solo se leen los
valores. Antes de abrirlo se comprueba que no sea enorme por dentro (un .xlsx es un zip: uno pequeño podría ocupar
gigas al descomprimirlo). Las dimensiones que dice tener cada hoja no se creen (un fichero de 5 KB puede decir que
llega a la columna XFD y a la fila 100.000): se leen solo las filas que hay y las columnas que tienen cabecera.

Límites: un fichero que se sube por la página no puede pasar de MAX_BYTES (20 MB: lo que deja pasar el proxy con el
resto del formulario) ni de MAX_FILAS filas con datos entre todas sus hojas (INVENTARIO_MAX_FILAS_IMPORTACION en el
.env; por defecto, 50.000), también el Excel global. Lo pequeño (hasta FILAS_AL_MOMENTO filas con datos y
MAX_BYTES_AL_MOMENTO) se revisa y se importa dentro de la propia petición web (gunicorn corta a los 60 s); lo demás, en
segundo plano (la cola de tareas: proceso.Analisis con segundo_plano), que lo lee sin los topes de la petición, pero
con el máximo de filas (comprueba_maximo). al_momento() dice si un fichero es de los pequeños con un trabajo acotado
(también con un fichero hecho para hacer daño), y cuenta() cuántas filas con datos tiene sin cargarlo entero en
memoria. La orden importa_global (fuera de la web, grande=True) no tiene el máximo de filas ni el de filas por hoja y
admite un fichero más grande.
"""
import csv
import html
import io
import re
import zipfile
from dataclasses import dataclass, field

from django.conf import settings
from openpyxl import load_workbook

from . import avance
from .plantillas import por_clave, todas
from .valores import clave, es_borrar, vacio

MB = 1024 * 1024
# el fichero subido: lo que cabe en el client_max_body_size 20m del proxy (docker/proxy/nginx.conf) junto con el resto
# del formulario
MAX_BYTES = 20 * MB - 64 * 1024
MAX_DESCOMPRIMIDO = 25 * MB              # todo lo que hay dentro, en lo que se lee al momento
# con datos, entre todas las hojas, en una importación desde la página (también la global): el del .env
MAX_FILAS = settings.INVENTARIO_MAX_FILAS_IMPORTACION
FILAS_AL_MOMENTO = 200                   # lo que se revisa e importa dentro de la petición (gunicorn corta a los 60 s)
MAX_BYTES_AL_MOMENTO = 5 * MB
MAX_BYTES_GRANDE = 50 * 1024 * 1024      # los de importa_global (fuera de la web)
MAX_DESCOMPRIMIDO_GRANDE = 500 * 1024 * 1024
MAX_FILAS_LEIDAS = 20000                 # por hoja, contando las vacías (la plantilla trae 1000 preparadas)
# de un Excel que se sube por la página y va a la cola: lo que openpyxl carga entero en memoria al abrirlo (todo menos
# las hojas, que lee fila a fila: los textos de sharedStrings.xml, los estilos...). En memoria ocupa unas 6 veces más
# (64 MB, unos 400 MB); 50.000 filas con diez textos distintos cada una son unos 20 MB
MAX_PARTES = 64 * MB
MAX_INDICE_DEL_LIBRO = 1 * MB             # xl/workbook.xml, de donde salen los nombres de las hojas al subirlo
HOJAS_PROPIAS = {'leeme', 'listas'}      # las de la plantilla que no son datos


class FicheroInvalido(Exception):
    pass


@dataclass
class Fila:
    numero: int                 # fila en el Excel (la 1 es la cabecera)
    datos: dict                 # campo -> valor tal cual (las que dicen «(borrar)», vacías: van en borrar)
    valores: tuple              # la fila entera, para devolver las que fallan
    borrar: frozenset = frozenset()     # las columnas que dicen «(borrar)»: en «Altas y cambios» vacían el dato
    # la misma columna en dos unidades («RAM (GB)» y «Memoria (MB)» de las hojas de antes) que dicen cosas distintas:
    # {campo: [(cabecera, valor ya en la unidad de la columna, convertido)]}; en datos va la primera (_filas)
    distintas: dict = field(default_factory=dict)


@dataclass
class Hoja:
    plantilla: object
    titulo: str
    cabeceras: list             # las del Excel, tal cual
    filas: list = field(default_factory=list)
    faltan: list = field(default_factory=list)     # columnas obligatorias que no están
    # cabeceras que no son de la plantilla (o repetidas): no se leen, y la hoja no se importa hasta marcarlas
    # «ignorar» en la revisión (Importacion.ignoradas)
    sobran: list = field(default_factory=list)
    alias: list = field(default_factory=list)      # [(cabecera, título de la columna)] leídas por otro nombre
    no_se_leen: list = field(default_factory=list)     # las que se reconocen y no se leen (solo exportación, Errores)
    # las de sobran que se apartan en la primera lectura de la hoja de las categorías (las de un campo personalizado
    # que crea el mismo fichero): no bloquean, y la hoja se vuelve a leer después (proceso.junta)
    apartadas: list = field(default_factory=list)

    @property
    def antigua(self):
        """¿La hoja lleva un nombre que tuvo su plantilla («Usuarios», «Monitores»)? Se lee como la de hoy (por_hoja)."""
        return clave(self.titulo) != clave(self.plantilla.hoja)

    @property
    def lo_que_pone(self):
        """[(columna, valor)] de lo que pone la plantilla en todas sus filas (en la hoja de antes «Monitores», Tipo
        «Monitor»), para la revisión."""
        titulos = {c.campo: c.titulo for c in self.plantilla.columnas}
        return [(titulos.get(campo, campo), valor) for campo, valor in self.plantilla.fijos.items()]


# lo que añade el Excel de las filas con errores (excel.errores): se reconoce y no se lee
ERRORES = 'Errores'


def solo_exportacion(p):
    """Los títulos de las columnas que solo salen al exportar (SOLO_EXPORTACION del modelo de la plantilla)."""
    from django.apps import apps
    return [titulo for titulo, _ in getattr(apps.get_model(p.modelo), 'SOLO_EXPORTACION', ()) or ()]


def _por_titulo(p):
    """{cabecera sin mayúsculas ni tildes: (columna, conversión, alias)} de las columnas del fichero: su título y, si
    no es el de otra columna, cada título antiguo (Columna.alias) y el nombre de su campo (memoria_mb)."""
    columnas = p.en_fichero
    salida = {}
    for c in columnas:
        for a in reversed(c.otros_nombres):        # los títulos antiguos ganan al nombre del campo
            k = clave(a.titulo)
            if k != clave(c.titulo) and (k not in salida or salida[k][0] is c):
                salida[k] = (c, a.convierte, a.titulo)
    for c in columnas:
        salida[clave(c.titulo)] = (c, None, '')
    return salida


def en_mb(n):
    """Esos bytes en MB, redondeando hacia arriba (MAX_BYTES, con su margen para el formulario, son «20 MB»)."""
    return -(-n // MB)


def abre(contenido, grande=False, antes=None):
    """El libro de un Excel (openpyxl, de solo lectura), si no ocupa demasiado, ni el fichero ni lo que lleva dentro
    descomprimido. antes: una función que mira el zip (su ZipFile) antes de abrirlo con openpyxl y lanza
    FicheroInvalido si no vale (la del software de una auditoría cuenta sus celdas: auditoria._comprueba_celdas)."""
    maximo, descomprimido = (MAX_BYTES_GRANDE, MAX_DESCOMPRIMIDO_GRANDE) if grande else (MAX_BYTES, MAX_DESCOMPRIMIDO)
    if len(contenido) > maximo:
        raise FicheroInvalido(f'El fichero ocupa más de {en_mb(maximo)} MB.')
    try:
        with zipfile.ZipFile(io.BytesIO(contenido)) as z:
            if sum(i.file_size for i in z.infolist()) > descomprimido:
                raise FicheroInvalido('El Excel es demasiado grande por dentro.')
            if antes is not None:
                antes(z)
    except zipfile.BadZipFile:
        raise FicheroInvalido('No es un Excel .xlsx. Si es un .xls antiguo, ábrelo en Excel y guárdalo como .xlsx.') from None
    try:
        return load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    except Exception as e:      # noqa: BLE001  openpyxl lanza de todo con ficheros raros
        raise FicheroInvalido(f'No se puede leer el Excel: {e}') from None


def _hoja(ws, p, tope):
    ws.reset_dimensions()                           # no se cree el tamaño que dice tener la hoja
    cabeceras = list(next(ws.iter_rows(max_row=1, values_only=True), None) or ())
    while cabeceras and vacio(cabeceras[-1]):
        cabeceras.pop()
    return _filas(ws.title, p, cabeceras, ws.iter_rows(min_row=2, max_col=max(1, len(cabeceras)), values_only=True),
                  tope)


def _filas(titulo, p, cabeceras, filas, tope=MAX_FILAS_LEIDAS):
    """La hoja de una plantilla: sus cabeceras y las filas con datos (filas = las de debajo de la cabecera). Cada
    cabecera es una columna del fichero (por su título, uno antiguo o el nombre de su campo), una que se reconoce y no
    se lee (las que solo salen al exportar y la de «Errores») o una que sobra (Hoja.sobran: bloquea la hoja). tope: la
    última fila que se lee (None: todas, las de importa_global, que ya tienen el límite de lo que ocupa el Excel)."""
    por_titulo = _por_titulo(p)
    no_se_leen = {clave(t) for t in (*solo_exportacion(p), ERRORES)}
    columnas = {}                                   # posición -> (columna de la plantilla, conversión)
    # posición -> (columna, conversión, cabecera): la misma columna otra vez, en otra unidad (Alias con conversión:
    # «Memoria (MB)» junto a «RAM (GB)»); en cada fila se lee si la primera no dice nada
    otra_unidad = {}
    hoja = Hoja(p, titulo, [('' if v is None else str(v)) for v in cabeceras])
    for i, valor in enumerate(cabeceras):
        if vacio(valor):
            continue
        texto = str(valor).strip()
        k = clave(texto.replace('*', ''))
        c, convierte, alias = por_titulo.get(k, (None, None, ''))
        if c is not None and all(c is not ya for ya, _ in columnas.values()):
            columnas[i] = (c, convierte)
            if alias:
                hoja.alias.append((texto, c.titulo))
        elif c is not None and (convierte is not None or any(ya is c and conv is not None
                                                             for ya, conv in columnas.values())) and all(
                c is not ya for ya, _, _ in otra_unidad.values()):
            otra_unidad[i] = (c, convierte, texto)
            hoja.alias.append((texto, c.titulo))
        elif c is None and k in no_se_leen:
            hoja.no_se_leen.append(texto)
        else:
            hoja.sobran.append(texto)               # no es de la plantilla, o es la misma columna otra vez
    leidas = [c for c, _ in columnas.values()]
    # lo que pone la plantilla (el tipo de la hoja de antes «Monitores») no falta aunque la hoja no lo traiga
    hoja.faltan = [c.titulo for c in p.obligatorias if c not in leidas and c.campo not in p.fijos]
    for numero, valores in enumerate(filas, start=2):
        if tope and numero > tope:
            raise FicheroInvalido(f'La hoja «{titulo}» llega más allá de la fila {tope}: '
                                  'borra las filas vacías del final o divídela en varios ficheros.')
        valores = tuple(valores or ())
        if all(vacio(v) for v in valores):
            continue                                # las filas vacías (la plantilla trae 1000 preparadas)
        datos = {}
        for i, (c, convierte) in columnas.items():
            valor = valores[i] if i < len(valores) else None
            if convierte is not None and not vacio(valor) and not es_borrar(valor):
                valor = convierte(valor)            # la cabecera antigua, en la unidad de la de ahora
            datos[c.campo] = valor
        distintas = {}
        for i, (c, convierte, cabecera) in otra_unidad.items():
            valor = valores[i] if i < len(valores) else None
            if vacio(valor):
                continue
            if convierte is not None and not es_borrar(valor):
                valor = convierte(valor)
            primera = datos.get(c.campo)
            if vacio(primera):
                datos[c.campo] = valor
            elif clave(str(primera)) != clave(str(valor)):
                suya = next((j, conv) for j, (ya, conv) in columnas.items() if ya is c)
                distintas[c.campo] = [(hoja.cabeceras[suya[0]], primera, suya[1] is not None),
                                      (cabecera, valor, convierte is not None)]
        borrar = frozenset(campo for campo, valor in datos.items() if es_borrar(valor))
        hoja.filas.append(Fila(numero, {campo: None if campo in borrar else valor for campo, valor in datos.items()},
                               valores, borrar, distintas))
    return hoja


def _texto_csv(contenido):
    if len(contenido) > MAX_BYTES:
        raise FicheroInvalido(f'El fichero ocupa más de {en_mb(MAX_BYTES)} MB.')
    if contenido[:2] == b'PK':
        raise FicheroInvalido('Es un Excel, no un CSV: súbelo sin elegir plantilla (o guárdalo como CSV).')
    for codificacion in ('utf-8-sig', 'cp1252'):
        try:
            return contenido.decode(codificacion)
        except UnicodeDecodeError:
            pass
    raise FicheroInvalido('No se puede leer el CSV: guárdalo en UTF-8.')     # cp1252 casi nunca falla


def separador(primera_linea):
    """El separador del CSV: el que más aparece en la cabecera (Excel en español usa «;»)."""
    return max((';', ',', '\t'), key=primera_linea.count)


def _sin_apostrofo(valor):
    """El apóstrofo que lleva delante, al exportar, lo que Excel tomaría por una fórmula (=, +, -, @, tabulador o
    retorno de carro: exportar.PELIGROSOS)."""
    return valor[1:] if len(valor) > 1 and valor[0] == "'" and valor[1] in '=+-@\t\r' else valor


def lee_csv(contenido, p, tope=MAX_FILAS_LEIDAS):
    """[la hoja del CSV] con la plantilla p. tope: como en _filas (None: en segundo plano, sin él)."""
    texto = _texto_csv(contenido)
    if '\x00' in texto:
        raise FicheroInvalido('No es un CSV (tiene caracteres binarios).')
    lector = csv.reader(io.StringIO(texto, newline=''), delimiter=separador(texto.split('\n', 1)[0]))
    try:
        cabeceras = [_sin_apostrofo(v) for v in next(lector, [])]       # también la cabecera (exportar.sin_formula)
        while cabeceras and vacio(cabeceras[-1]):
            cabeceras.pop()
        hoja = _filas(p.hoja, p, cabeceras, (tuple(_sin_apostrofo(v) for v in f[:max(1, len(cabeceras))]) for f in lector),
                      tope)
    except csv.Error as e:
        raise FicheroInvalido(f'No se puede leer el CSV: {e}') from None
    if not cabeceras:
        raise FicheroInvalido('El CSV está vacío: la primera fila tiene que llevar las cabeceras de la plantilla.')
    return hoja


def por_hoja(lista):
    """{nombre de una hoja (sin mayúsculas ni tildes): su plantilla}, de las plantillas de la lista (las de todas(), de
    cada petición: también las que salen de un catálogo). Primero los nombres que tuvo su hoja (Plantilla.antes),
    después las hojas de antes que ponían algo en todas sus filas (Plantilla.antiguas: «Monitores» es la de los
    periféricos con el tipo Monitor fijo) y por último el nombre de hoy, que gana a los otros dos."""
    from dataclasses import replace
    salida = {clave(nombre): p for p in lista for nombre in p.antes}
    salida.update({clave(h.nombre): replace(p, fijos={**p.fijos, **h.fijos}) for p in lista for h in p.antiguas})
    salida.update({clave(p.hoja): p for p in lista})
    return salida


def lee(contenido, plantilla='', grande=False, solo=()):
    """(hojas de plantilla, nombres de las demás hojas). Lanza FicheroInvalido si no se puede leer. Con plantilla
    (su clave), el fichero es un CSV de esa plantilla. grande: un Excel de importa_global (sin límite de filas). solo:
    las claves de las plantillas cuyas hojas se leen (las demás ni se abren)."""
    if plantilla:
        p = por_clave(plantilla)
        if p is None:
            raise FicheroInvalido(f'No hay ninguna plantilla «{plantilla}».')
        hojas = [lee_csv(contenido, p, None if grande else MAX_FILAS_LEIDAS)]
        _cuenta(hojas)
        return hojas, []
    plantillas = por_hoja(todas())
    libro = abre(contenido, grande)
    hojas, otras = [], []
    try:
        for ws in libro.worksheets:
            k = clave(ws.title)
            if k in HOJAS_PROPIAS:
                continue
            if k in plantillas:
                if not solo or plantillas[k].clave in solo:
                    hojas.append(_hoja(ws, plantillas[k], None if grande else MAX_FILAS_LEIDAS))
            else:
                otras.append(ws.title)
    except FicheroInvalido:
        raise
    except Exception as e:      # noqa: BLE001  openpyxl lee cada hoja al recorrerla: sus errores salen aquí
        raise FicheroInvalido(f'No se puede leer el Excel: {e}') from None
    finally:
        libro.close()
    if not grande:
        _cuenta(hojas)
    return hojas, otras


def _cuenta(hojas):
    comprueba_maximo(hojas)


# ------------------------------------------------------------------ en segundo plano
def maximo_superado(filas, mas=False):
    """El porqué de un fichero con más filas con datos que el máximo (MAX_FILAS): las que tiene (mas: más de esas,
    si se dejaron de contar al pasarlo)."""
    tiene = f'más de {filas}' if mas else filas
    return (f'Tiene {tiene} filas con datos y como mucho se pueden importar {MAX_FILAS} de una vez '
            '(INVENTARIO_MAX_FILAS_IMPORTACION en el .env del servidor): divídelo en varios ficheros.')


def comprueba_maximo(hojas):
    """Lanza FicheroInvalido si esas hojas (las de lee()) tienen entre todas más filas con datos que el máximo de una
    importación (MAX_FILAS, el de ahora)."""
    total = sum(len(h.filas) for h in hojas)
    if total > MAX_FILAS:
        raise FicheroInvalido(maximo_superado(total))


class _Larga(Exception):
    """Una hoja que pasa de las filas leídas que se dicen (cuenta con tope)."""


def _con_datos(titulo, cabeceras, filas, hasta=None, tope=None):
    """Cuántas de esas filas tienen algún dato hasta el ancho de su cabecera (sin las vacías del final), como las lee
    _filas, sin pasar de hasta. Cada una es un avance.fila(). tope: la última fila que se lee, como en _filas (la 1 es la
    cabecera): si hay más, _Larga."""
    cabeceras = list(cabeceras or ())
    while cabeceras and vacio(cabeceras[-1]):
        cabeceras.pop()
    ancho, n = max(1, len(cabeceras)), 0
    for numero, valores in enumerate(filas, start=2):
        if hasta is not None and n >= hasta:
            break
        if tope and numero > tope:
            raise _Larga(titulo)
        if all(vacio(v) for v in tuple(valores or ())[:ancho]):
            continue
        n += 1
        avance.fila(titulo)
    return n


def cuenta(contenido, plantilla='', hasta=None, grande=False, tope=None):
    """(filas con datos, plantillas de sus hojas, otras): las filas con datos del fichero entre todas sus hojas de
    plantilla, contadas como las lee lee() (hasta el ancho de su cabecera y sin las vacías), pero sin convertir nada ni
    quedarse con ellas: un fichero enorme no llega a estar entero en memoria. Se deja de contar al llegar a hasta (si se
    dice). plantillas: las de sus hojas, por orden; otras: los nombres de las hojas que no son de ninguna (sin el Léeme
    ni las Listas). Con plantilla (su clave), el fichero es un CSV de esa plantilla. grande: sin los límites de lo que
    ocupa el fichero de la web (los de importa_global). tope: las filas que se leen como mucho de cada hoja (la de la
    cabecera, la 1): si una tiene más, _Larga (lo usa al_momento()). Cada fila con datos es un avance.fila(): se puede
    parar. Lanza FicheroInvalido si no se puede leer."""
    if plantilla:
        p = _plantilla_del_csv(plantilla)
        texto = _texto_csv(contenido)
        if '\x00' in texto:
            raise FicheroInvalido('No es un CSV (tiene caracteres binarios).')
        lector = csv.reader(io.StringIO(texto, newline=''), delimiter=separador(texto.split('\n', 1)[0]))
        try:
            filas = (tuple(_sin_apostrofo(v) for v in f) for f in lector)      # como lee_csv
            return _con_datos(p.hoja, [_sin_apostrofo(v) for v in next(lector, [])], filas, hasta, tope), [p], []
        except csv.Error as e:
            raise FicheroInvalido(f'No se puede leer el CSV: {e}') from None
    plantillas = por_hoja(todas())
    libro = abre(contenido, grande)
    n, de_sus_hojas, otras = 0, [], []
    try:
        for ws in libro.worksheets:
            k = clave(ws.title)
            if k in HOJAS_PROPIAS:
                continue
            if k not in plantillas:
                otras.append(ws.title)
                continue
            de_sus_hojas.append(plantillas[k])
            if hasta is not None and n >= hasta:
                continue                            # ya no se cuenta: solo de qué es cada hoja
            ws.reset_dimensions()                   # no se cree el tamaño que dice tener la hoja
            cabeceras = list(next(ws.iter_rows(max_row=1, values_only=True), None) or ())
            while cabeceras and vacio(cabeceras[-1]):
                cabeceras.pop()
            filas = ws.iter_rows(min_row=2, max_col=max(1, len(cabeceras)), values_only=True)
            n += _con_datos(ws.title, cabeceras, filas, None if hasta is None else hasta - n, tope)
    except (FicheroInvalido, _Larga):
        raise
    except Exception as e:      # noqa: BLE001  openpyxl lee cada hoja al recorrerla: sus errores salen aquí
        raise FicheroInvalido(f'No se puede leer el Excel: {e}') from None
    finally:
        libro.close()
    return n, de_sus_hojas, otras


def _plantilla_del_csv(plantilla):
    p = por_clave(plantilla)
    if p is None:
        raise FicheroInvalido(f'No hay ninguna plantilla «{plantilla}».')
    return p


def _hojas_de(contenido):
    """(plantillas de sus hojas, otras) de un Excel, sin leer sus filas ni abrirlo con openpyxl (nombres_de_hojas)."""
    plantillas = por_hoja(todas())
    nombres = [n for n in nombres_de_hojas(contenido) if clave(n) not in HOJAS_PROPIAS]
    return [plantillas[clave(n)] for n in nombres if clave(n) in plantillas], [n for n in nombres
                                                                             if clave(n) not in plantillas]


_HOJA_DEL_INDICE = re.compile(r'<(?:[\w.-]+:)?sheet\s[^>]*>')
_RELACION = re.compile(r'<(?:[\w.-]+:)?Relationship\s[^>]*>')


def _atributo(etiqueta, nombre):
    """El valor de ese atributo de una etiqueta XML (<sheet name="..." ...>), con sus entidades (&amp;...), o None."""
    m = re.search(rf'\s{nombre}\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', etiqueta)
    return None if m is None else html.unescape(m.group(1) if m.group(1) is not None else m.group(2))


def nombres_de_hojas(contenido):
    """Los nombres de las hojas de un Excel, por orden, leídos del índice del libro (xl/workbook.xml) sin abrirlo con
    openpyxl, que carga entero lo que no son las hojas (los textos, los estilos...): es lo que se mira dentro de la
    petición de un fichero que va a la cola por grande, con un trabajo acotado también con uno hecho para hacer daño
    (solo se descomprime ese índice). Lanza FicheroInvalido si no es un Excel o si es demasiado grande por dentro
    para la cola: lo que ocupa todo (MAX_DESCOMPRIMIDO_GRANDE) y lo que openpyxl cargaría entero (MAX_PARTES)."""
    if len(contenido) > MAX_BYTES:
        raise FicheroInvalido(f'El fichero ocupa más de {en_mb(MAX_BYTES)} MB.')
    try:
        z = zipfile.ZipFile(io.BytesIO(contenido))
    except zipfile.BadZipFile:
        raise FicheroInvalido('No es un Excel .xlsx. Si es un .xls antiguo, ábrelo en Excel y guárdalo como .xlsx.') from None
    with z:
        partes = {i.filename: i for i in z.infolist()}
        enteras = sum(i.file_size for n, i in partes.items()
                      if n.lower().endswith(('.xml', '.rels')) and not n.lower().startswith('xl/worksheets/'))
        if sum(i.file_size for i in partes.values()) > MAX_DESCOMPRIMIDO_GRANDE or enteras > MAX_PARTES:
            raise FicheroInvalido('El Excel es demasiado grande por dentro.')

        def lee_parte(nombre):
            parte = partes.get(nombre)
            if parte is None:
                return None
            if parte.file_size > MAX_INDICE_DEL_LIBRO:
                raise FicheroInvalido('El Excel es demasiado grande por dentro.')
            with z.open(parte) as f:
                return f.read(MAX_INDICE_DEL_LIBRO + 1).decode('utf-8')

        try:
            indice = lee_parte('xl/workbook.xml')
            if indice is None:      # en otro sitio: el que dice _rels/.rels, como lo busca openpyxl
                rutas = [_atributo(r, 'Target') for r in _RELACION.findall(lee_parte('_rels/.rels') or '')
                         if (_atributo(r, 'Type') or '').endswith('/officeDocument')]
                indice = lee_parte(rutas[0].lstrip('/')) if rutas and rutas[0] else None
        except FicheroInvalido:
            raise
        except Exception as e:      # noqa: BLE001  una parte rota (zipfile, zlib) o que no es texto
            raise FicheroInvalido(f'No se puede leer el Excel: {e}') from None
    if indice is None:
        raise FicheroInvalido('No se puede leer el Excel: no tiene el índice de sus hojas.')
    return [n for n in (_atributo(h, 'name') for h in _HOJA_DEL_INDICE.findall(indice)) if n is not None]


def pequeno(contenido, plantilla=''):
    """¿Ocupa poco, como para mirarlo dentro de la petición con los límites de siempre de la página? Hasta
    MAX_BYTES_AL_MOMENTO y, un Excel (sin plantilla), también descomprimido: hasta MAX_DESCOMPRIMIDO. Lanza
    FicheroInvalido si un Excel no es un zip."""
    if len(contenido) > MAX_BYTES_AL_MOMENTO:
        return False
    return bool(plantilla) or _descomprimido(contenido) <= MAX_DESCOMPRIMIDO


def _descomprimido(contenido):
    """Lo que dice ocupar un .xlsx descomprimido (un zip): el error de siempre si no es un Excel."""
    try:
        with zipfile.ZipFile(io.BytesIO(contenido)) as z:
            return sum(i.file_size for i in z.infolist())
    except zipfile.BadZipFile:
        raise FicheroInvalido('No es un Excel .xlsx. Si es un .xls antiguo, ábrelo en Excel y guárdalo como .xlsx.') from None


def al_momento(contenido, plantilla=''):
    """(sí o no, plantillas de sus hojas, otras): ¿se revisa e importa dentro de la petición? Sí, si ocupa hasta
    MAX_BYTES_AL_MOMENTO (un Excel, también descomprimido: hasta MAX_DESCOMPRIMIDO), tiene hasta FILAS_AL_MOMENTO filas
    con datos y ninguna hoja pasa de MAX_FILAS_LEIDAS filas leídas; si no, va a la cola (segundo_plano.va_a_la_cola).
    plantillas y otras, las de cuenta(); de uno grande, sin mirar sus filas. Con plantilla (su clave), el fichero es un
    CSV de esa plantilla. El trabajo está acotado también con un fichero hecho para hacer daño: uno pequeño (pequeno())
    se abre con los límites de siempre de la página y se deja de contar al pasar de FILAS_AL_MOMENTO filas con datos o
    de MAX_FILAS_LEIDAS leídas; de uno más grande solo se lee el índice de sus hojas (nombres_de_hojas), y uno que
    ocupa por dentro más de lo que admite la cola es el error de siempre. Lanza FicheroInvalido si no se puede leer."""
    if plantilla:
        p = _plantilla_del_csv(plantilla)
        if not pequeno(contenido, plantilla):
            if contenido[:2] == b'PK' or len(contenido) > MAX_BYTES:
                _texto_csv(contenido)               # el error de siempre
            return False, [p], []
    elif not pequeno(contenido):
        return False, *_hojas_de(contenido)
    try:
        n, plantillas, otras = cuenta(contenido, plantilla, hasta=FILAS_AL_MOMENTO + 1, tope=MAX_FILAS_LEIDAS)
    except _Larga:
        return False, *(([p], []) if plantilla else _hojas_de(contenido))
    return n <= FILAS_AL_MOMENTO, plantillas, otras
