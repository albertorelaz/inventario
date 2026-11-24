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

Límite de filas: se comprueban y se importan dentro de la propia petición web (gunicorn corta a los 60 s), así que un
fichero no puede pasar de MAX_FILAS filas con datos entre todas sus hojas. La orden importa_global (fuera de la web,
grande=True) no tiene ese límite ni el de filas por hoja y admite un fichero más grande.
"""
import csv
import io
import zipfile
from dataclasses import dataclass, field

from openpyxl import load_workbook

from .plantillas import por_clave, todas
from .valores import clave, es_borrar, vacio

MAX_BYTES = 5 * 1024 * 1024              # el fichero subido
MAX_DESCOMPRIMIDO = 25 * 1024 * 1024     # todo lo que hay dentro
MAX_FILAS = 500                          # con datos, entre todas las hojas: unos 30 s entre comprobar e importar
MAX_BYTES_GRANDE = 50 * 1024 * 1024      # los de importa_global (fuera de la web)
MAX_DESCOMPRIMIDO_GRANDE = 500 * 1024 * 1024
MAX_FILAS_LEIDAS = 20000                 # por hoja, contando las vacías (la plantilla trae 1000 preparadas)
HOJAS_PROPIAS = {'leeme', 'listas'}      # las de la plantilla que no son datos


class FicheroInvalido(Exception):
    pass


@dataclass
class Fila:
    numero: int                 # fila en el Excel (la 1 es la cabecera)
    datos: dict                 # campo -> valor tal cual (las que dicen «(borrar)», vacías: van en borrar)
    valores: tuple              # la fila entera, para devolver las que fallan
    borrar: frozenset = frozenset()     # las columnas que dicen «(borrar)»: en «Altas y cambios» vacían el dato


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


def abre(contenido, grande=False):
    maximo, descomprimido = (MAX_BYTES_GRANDE, MAX_DESCOMPRIMIDO_GRANDE) if grande else (MAX_BYTES, MAX_DESCOMPRIMIDO)
    if len(contenido) > maximo:
        raise FicheroInvalido(f'El fichero ocupa más de {maximo // (1024 * 1024)} MB.')
    try:
        with zipfile.ZipFile(io.BytesIO(contenido)) as z:
            if sum(i.file_size for i in z.infolist()) > descomprimido:
                raise FicheroInvalido('El Excel es demasiado grande por dentro.')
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
        elif c is None and k in no_se_leen:
            hoja.no_se_leen.append(texto)
        else:
            hoja.sobran.append(texto)               # no es de la plantilla, o es la misma columna otra vez
    leidas = [c for c, _ in columnas.values()]
    hoja.faltan = [c.titulo for c in p.obligatorias if c not in leidas]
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
        borrar = frozenset(campo for campo, valor in datos.items() if es_borrar(valor))
        hoja.filas.append(Fila(numero, {campo: None if campo in borrar else valor for campo, valor in datos.items()},
                               valores, borrar))
    return hoja


def _texto_csv(contenido):
    if len(contenido) > MAX_BYTES:
        raise FicheroInvalido('El fichero ocupa más de 5 MB.')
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


def lee_csv(contenido, p):
    """[la hoja del CSV] con la plantilla p."""
    texto = _texto_csv(contenido)
    if '\x00' in texto:
        raise FicheroInvalido('No es un CSV (tiene caracteres binarios).')
    lector = csv.reader(io.StringIO(texto, newline=''), delimiter=separador(texto.split('\n', 1)[0]))
    try:
        cabeceras = next(lector, [])
        while cabeceras and vacio(cabeceras[-1]):
            cabeceras.pop()
        hoja = _filas(p.hoja, p, cabeceras, (tuple(_sin_apostrofo(v) for v in f[:max(1, len(cabeceras))]) for f in lector))
    except csv.Error as e:
        raise FicheroInvalido(f'No se puede leer el CSV: {e}') from None
    if not cabeceras:
        raise FicheroInvalido('El CSV está vacío: la primera fila tiene que llevar las cabeceras de la plantilla.')
    return hoja


def lee(contenido, plantilla='', grande=False, solo=()):
    """(hojas de plantilla, nombres de las demás hojas). Lanza FicheroInvalido si no se puede leer. Con plantilla
    (su clave), el fichero es un CSV de esa plantilla. grande: un Excel de importa_global (sin límite de filas). solo:
    las claves de las plantillas cuyas hojas se leen (las demás ni se abren)."""
    if plantilla:
        p = por_clave(plantilla)
        if p is None:
            raise FicheroInvalido(f'No hay ninguna plantilla «{plantilla}».')
        hojas = [lee_csv(contenido, p)]
        _cuenta(hojas)
        return hojas, []
    lista = todas()
    # el nombre de ahora de una hoja gana al que tuvo otra (Plantilla.antes)
    plantillas = {**{clave(nombre): p for p in lista for nombre in p.antes}, **{clave(p.hoja): p for p in lista}}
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
    total = sum(len(h.filas) for h in hojas)
    if total > MAX_FILAS:
        raise FicheroInvalido(f'Tiene {total} filas con datos y como mucho se pueden importar {MAX_FILAS} de una vez: '
                              'divídelo en varios ficheros.')
