"""
El software instalado de las máquinas que ya están, desde el fichero de una auditoría: lo sacan, fuera de la
aplicación, los scripts de auditoría de cada servidor (dpkg-query, rpm, el registro de Windows: la guía dice cómo). Es
para los servidores que no tienen agente SNMP; los que lo tienen se leen solos (escaner/snmp/software.py).

El fichero (el formato es el prometido al equipo de la auditoría: no se cambia):
- un CSV separado por «;», en UTF-8 (con BOM o sin él), con la cabecera «Máquina;Software;Versión» y una fila por
  programa, con su nombre y su versión ya separados y sin la arquitectura. Las columnas, en cualquier orden y sin
  mirar mayúsculas ni tildes; si la cabecera viene separada por «,» o por tabuladores, se lee igual (el separador es
  el que más sale en ella). La versión puede ir vacía;
- o lo mismo en un Excel .xlsx de una sola hoja (con los límites de siempre de lectura.abre: un .xlsx es un zip).
La máquina, por su nombre en el inventario, sin mirar mayúsculas, entre las que no están retiradas: una retirada, o
una que no está, no se toca y la revisión lo dice, con sus filas.

Cada programa casa con el catálogo igual que lo que lee el SNMP (software.planifica, con la fuente Auditoria): el del
catálogo escrito a mano que case; si no, el de su mismo nombre y versión; si no, se da de alta con alta automática
(así no sale en los desplegables, nunca hace de regla para casar y se quita sola del catálogo cuando ya no está en
ninguna máquina). Lo de «Programas que no se apuntan» de Ajustes no se apunta, y valen los topes de la lectura SNMP
(software.TOPE_SOFTWARE por máquina y fichero, software.TOPE_AUTOMATICOS apuntados por las auditorías en una máquina).

En cada máquina del fichero, el software de la auditoría se reemplaza por el del fichero:
- lo que no tenía se apunta con origen Auditoría, «Desde» el día de la auditoría y su «Última vez visto» (ese día, a
  las 12:00: un día sin hora);
- lo de una auditoría anterior que el fichero vuelve a traer solo cambia su «Última vez visto» (sin historial);
- lo de una auditoría anterior que el fichero ya no trae se quita, salvo lo que tiene algo de una persona
  (comentarios, campos personalizados o notas), como en la lectura SNMP;
- lo apuntado a mano, importado o por la lectura SNMP no se toca nunca, y si ya está así no se apunta otra vez.
Una máquina con alguna fila con errores en el fichero, o con más de TOPE_SOFTWARE programas, no pierde nada (como una
lectura SNMP que no se ha podido leer entera): se apunta lo que se puede y no se quita nada. Una fila con errores que no
se sabe de qué máquina es puede ser de cualquiera: entonces no se quita nada de ninguna. Son las que no traen la
máquina, las de un CSV con columnas de más y la máquina no en la primera columna (un «;» sin comillas la ha movido; en
un Excel las columnas no se mueven: es un error de su máquina) y las de un CSV que siguen en otra línea (una comilla
sin cerrar, como la de un fichero cortado a media fila, se lleva lo que viene detrás, que puede ser de otra máquina).
Las máquinas que no salen en el fichero no se tocan. Las filas repetidas (la misma máquina, el mismo nombre y la
misma versión, sin mirar mayúsculas) cuentan una vez. La lectura SNMP no toca lo de las auditorías: el de un servidor
que ya no se audita (ha pasado a leerse por SNMP, o se ha retirado) lo quita importa_auditoria --quitar
(quita_auditorias).

El fichero se lee una vez (lee()): la página guarda lo leído (guarda(), comprimido, en Importacion.contenido, no el
fichero), y su revisión, su descarga y la importación salen de ahí (revisa_guardado()), sin leerlo otra vez.
revisa() dice lo que se haría sin escribir nada (la página lo enseña antes de importar, vistas_auditoria.py, y lo
mismo dice importa_auditoria --simular); importa() lo hace todo en una transacción, con el candado de las
importaciones (proceso.bloquea), firmado con el motivo «Auditoría del dd/mm/aaaa», solo si sale lo mismo que se revisó
(su huella). Al acabar, como al acabar una ronda SNMP, se quita del catálogo lo que tenía alta automática y ya no está
en ninguna máquina (software.quita_huerfanos), con el mismo motivo y firmado «Limpieza automática», no por quien
importa (limpia_el_catalogo()).

Límites: en la web, el fichero de siempre (lectura.MAX_BYTES), como mucho MAX_FILAS_WEB filas con datos y el doble
leídas, contando las vacías (la revisión y la importación se hacen dentro de la petición, que gunicorn corta a los 60 s:
un fichero hecho para hacer daño tiene que seguir costando poco); la orden, hasta lectura.MAX_BYTES_GRANDE y sin máximo
de filas, leyéndolo fila a fila (con todo lo leído en memoria: la guía dice cuánta; de una máquina, como mucho
max_programas() programas, y de los demás, cuántos). Una línea de un CSV, como mucho LARGO_LINEA caracteres. De un
Excel se leen solo las columnas de la cabecera y una más, y no se abre si tiene escritas muchas más celdas que filas
(_comprueba_celdas()). El día de la auditoría, uno que ya ha llegado y no de antes de PRIMER_DIA.
"""
import csv
import hashlib
import io
import itertools
import json
import zipfile
import zlib
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, time

from django.db import transaction
from django.utils import timezone

from escaner.snmp import software
from escaner.snmp.software import LARGO_NOMBRE, LARGO_VERSION, Fuente, ProgramaPartido

from . import lectura
from .valores import clave, texto, vacio

CABECERAS = ('Máquina', 'Software', 'Versión')
CAMPOS = ('maquina', 'nombre', 'version')
LARGO_MAQUINA = 150                 # el de Maquina.nombre
MAX_FILAS_WEB = 20000               # filas con datos de un fichero subido por la página (medido: ver la guía)
MAX_MALAS = 1000                    # las filas con errores que se recuerdan (de las demás, cuántas)
HORA = time(12)                     # la «Última vez visto» de lo que trae: el día de la auditoría, a esta hora
PRIMER_DIA = date(2000, 1, 1)       # el día de una auditoría, no antes: uno de antes es un año mal escrito («0202»)
LARGO_LINEA = 10000                 # caracteres de una línea de un CSV, como mucho (una fila de verdad, menos de 600)
# celdas escritas en un Excel, como mucho: CELDAS_POR_FILA por fila (las tres columnas y alguna vacía con formato) y
# MARGEN_CELDAS más (una cabecera con formato hasta la columna Z en un fichero de pocas filas)
CELDAS_POR_FILA, MARGEN_CELDAS = 10, 100000
MAX_COMPARTIDOS = 200000            # los nombres y versiones distintos que se guardan una sola vez al leer el fichero
TROZO = 1 << 20                     # lo que se descomprime de una vez de cada parte de un Excel para contar sus celdas
# cómo empieza una celda (<c>) y una fila (<row>) en la hoja de un Excel, también con el prefijo de su espacio de
# nombres («<x:c »): «<» o «:», la etiqueta y un espacio, un «/» o un «>» (con prefijo, también cuenta la de cierre,
# «</x:c>»: salen de más, nunca de menos)
_CELDA = tuple(a + b'c' + b for a in (b'<', b':') for b in (b' ', b'\t', b'\n', b'\r', b'/', b'>'))
_FILA = tuple(a + b'row' + b for a in (b'<', b':') for b in (b' ', b'\t', b'\n', b'\r', b'/', b'>'))


def miles(n):
    """Un número con el punto de los miles: 10000 → «10.000»."""
    return f'{n:,}'.replace(',', '.')


def motivo(fecha):
    """El del historial de todo lo que hace una auditoría (también lo que quita del catálogo al acabar)."""
    return f'Auditoría del {fecha:%d/%m/%Y}'


class Auditoria(Fuente):
    """La fuente del software de una auditoría (software.Fuente): origen Auditoría, firmado por quien importa (el
    contexto en el que se llama: la petición de la página, o el de la orden), con el mismo motivo en todos los pasos (en
    la web, todo lo de una petición va en el mismo contexto del historial y se queda con el último motivo), y lo que la
    auditoría ya no trae se quita en el momento."""
    origen = 'auditoria'            # OrigenSoftware.AUDITORIA
    reemplaza = True
    autor = ''
    quien_apunta = 'las auditorías'

    def __init__(self, fecha):
        self.fecha = fecha

    def motivo(self, paso, m, dias=None):
        return motivo(self.fecha)


def por_que_no_vale(fecha):
    """Por qué no vale ese día como el de una auditoría ('' si vale): uno que aún no ha llegado, o de antes de
    PRIMER_DIA (la página y la orden)."""
    if fecha > timezone.localdate():
        return 'Es un día que aún no ha llegado.'
    if fecha < PRIMER_DIA:
        return f'Es de antes de {PRIMER_DIA.year}: revisa el año.'
    return ''


def momento(fecha):
    """La «Última vez visto» de lo que trae una auditoría: su día, a las 12:00 en la hora de aquí (esa hora existe
    siempre, también los días de cambio de hora)."""
    return datetime.combine(fecha, HORA, tzinfo=timezone.get_current_timezone())


# ------------------------------------------------------------------------------------------------ leer el fichero
@dataclass
class Mala:
    """Una fila que no se apunta: su número (la 1 es la cabecera; en un CSV, la línea en la que empieza), su máquina y
    su programa tal cual, y por qué."""
    numero: int
    maquina: str
    programa: str
    motivo: str


@dataclass
class DeLaMaquina:
    """Lo que trae el fichero de una máquina: su nombre (como sale la primera vez), sus programas sin repetir (como
    mucho max_programas(); de los de después, cuántas filas: sin_guardar), en qué filas sale y cuántas tienen
    errores."""
    nombre: str
    primera: int
    # {software.ProgramaPartido: None}, en el orden del fichero: un dict, para ver si ya está sin otra copia de su clave
    vistos: dict = field(default_factory=dict)
    filas: int = 0
    errores: int = 0
    sin_guardar: int = 0

    @property
    def clave(self):
        return self.nombre.lower()

    @property
    def programas(self):
        return list(self.vistos)


@dataclass
class Leido:
    """Lo leído del fichero: cada máquina (DeLaMaquina, por su nombre sin mayúsculas), las filas con errores (como mucho
    MAX_MALAS; malas_total, todas; sin_maquina, las que no se sabe de qué máquina son), cuántas repetidas y cuántas
    filas con datos tiene."""
    maquinas: dict = field(default_factory=dict)
    malas: list = field(default_factory=list)
    malas_total: int = 0
    sin_maquina: int = 0
    repetidas_total: int = 0
    filas: int = 0

    def mala(self, numero, maquina, nombre, version, por, de_la_maquina=None):
        """Una fila con errores: cuenta en su máquina (de_la_maquina, DeLaMaquina) o, si no se sabe cuál es (sin la
        máquina, movida por columnas de más o con filas de otra dentro), en sin_maquina, que no deja quitar nada de
        ninguna."""
        self.malas_total += 1
        if len(self.malas) < MAX_MALAS:
            self.malas.append(Mala(numero, maquina, f'{nombre} {version}'.strip(), por))
        if de_la_maquina is None:
            self.sin_maquina += 1
        else:
            de_la_maquina.errores += 1


def max_programas():
    """Los programas que se guardan de una máquina al leer el fichero: el doble de los que se apuntan de una vez
    (software.TOPE_SOFTWARE, sin contar los de «Programas que no se apuntan»). Con más, la lista de la máquina está
    cortada (no se quita nada de ella) y lo de después no ocupa memoria: un fichero con un millón de filas de una misma
    máquina se lee con poco."""
    return 2 * software.TOPE_SOFTWARE


def _limpio(valor):
    """El texto de una celda: el de una fecha o un número de Excel como se escribe, sin caracteres de control ni
    espacios de más (como lo que lee el SNMP)."""
    return software._limpio(texto(valor))


def _columnas(cabecera):
    """{campo: posición} de la cabecera, o FicheroInvalido con lo que le falta o le sobra."""
    esperadas = {clave(t): campo for t, campo in zip(CABECERAS, CAMPOS)}
    posiciones, sobran = {}, []
    valores = list(cabecera or ())
    while valores and vacio(valores[-1]):
        valores.pop()
    for i, valor in enumerate(valores):
        campo = esperadas.get(clave(str(valor or '').replace('*', '')))
        if campo is None or campo in posiciones:
            sobran.append(str(valor or '').strip() or f'(la columna {i + 1}, sin título)')
        else:
            posiciones[campo] = i
    faltan = [t for t, campo in zip(CABECERAS, CAMPOS) if campo not in posiciones]
    if faltan or sobran:
        partes = ([f'le falta {", ".join(f"«{t}»" for t in faltan)}'] if faltan else []) + (
            [f'le sobra {", ".join(f"«{t}»" for t in sobran)}'] if sobran else [])
        raise lectura.FicheroInvalido(f'La primera fila tiene que ser la cabecera «{";".join(CABECERAS)}»: '
                                      f'{" y ".join(partes)}.')
    return posiciones


class _Junto(io.RawIOBase):
    """Lo que ya se ha leído del principio de un fichero y luego el resto, sin pasar de maximo bytes (si pasa,
    lectura.FicheroInvalido): para mirar cómo empieza sin volver atrás (la entrada de la orden no puede) y leerlo poco a
    poco, sin cargarlo entero."""

    def __init__(self, inicio, resto, maximo):
        self.inicio, self.resto, self.maximo, self.leidos = inicio, resto, maximo, 0

    def readable(self):
        return True

    def readinto(self, b):
        if self.inicio:
            n = min(len(b), len(self.inicio))
            b[:n], self.inicio = self.inicio[:n], self.inicio[n:]
        else:
            datos = self.resto.read(len(b))
            n = len(datos)
            b[:n] = datos
        self.leidos += n
        if self.leidos > self.maximo:
            raise lectura.FicheroInvalido(f'El fichero ocupa más de {lectura.en_mb(self.maximo)} MB.')
        return n


def _lineas(texto_):
    """Las líneas del CSV (texto_: el fichero en texto, con newline=''), de una en una y sin leer más de LARGO_LINEA
    caracteres de cada una: una línea más larga no es de una auditoría (lectura.FicheroInvalido), y leerla entera (20
    millones de «;» son 20 millones de celdas vacías) costaría cientos de MB."""
    for numero in itertools.count(1):
        linea = texto_.readline(LARGO_LINEA + 2)        # lo de la línea y su fin («\r\n», dos caracteres)
        if not linea:
            return
        if len(linea.rstrip('\r\n')) > LARGO_LINEA:      # el tope, sin contar el fin de línea
            raise lectura.FicheroInvalido(
                f'La línea {numero} pasa de {miles(LARGO_LINEA)} caracteres: no parece un fichero de la auditoría (una '
                'fila por programa).')
        yield linea


def _filas_csv(binario):
    """(línea en la que empieza, valores, cuántas líneas ocupa) de cada fila del CSV (la cabecera, la primera), leído
    poco a poco: UTF-8, con BOM o sin él, y sin líneas de más de LARGO_LINEA caracteres. El separador, el que más sale
    en la cabecera (lectura.separador): «;» o, si la cabecera lo dice, «,» o el tabulador. Uno en UTF-16 (el de Out-File
    de PowerShell 5) no se lee: se dice cómo guardarlo. Una fila ocupa más de una línea si una comilla se abre y no se
    cierra en ella: el lector de CSV se lleva lo de las líneas siguientes (_lee no la apunta en ninguna máquina)."""
    texto_ = io.TextIOWrapper(io.BufferedReader(binario), encoding='utf-8-sig', newline='')
    lector, leidas = None, 0
    try:
        lineas = _lineas(texto_)
        primera = next(lineas, '')
        lector = csv.reader(itertools.chain([primera], lineas), delimiter=lectura.separador(primera))
        for valores in lector:
            yield leidas + 1, valores, lector.line_num - leidas
            leidas = lector.line_num
    except UnicodeDecodeError:
        raise lectura.FicheroInvalido('No está en UTF-8: guárdalo en UTF-8 (con BOM o sin él).') from None
    except csv.Error as e:
        raise lectura.FicheroInvalido(f'No se puede leer el CSV (la fila que empieza en la línea {leidas + 1}): {e}. '
                                      'Mira si tiene una comilla («"») sin cerrar.') from None


def _cuenta(datos, etiquetas):
    return sum(datos.count(e) for e in etiquetas)


def _cuenta_etiquetas(z):
    """(celdas, filas) escritas en las partes .xml de un Excel (z: su ZipFile): sus <c> y sus <row>, con su prefijo si
    lo llevan, contadas descomprimiéndolas poco a poco y buscando su principio como bytes, sin entender el XML (un
    millón de celdas se cuentan en unas centésimas: openpyxl tarda segundos)."""
    celdas = filas = 0
    for parte in z.infolist():
        if not parte.filename.lower().endswith('.xml'):
            continue
        with z.open(parte) as f:
            resto = b''                 # el final del trozo anterior: una etiqueta puede quedar partida entre dos
            while trozo := f.read(TROZO):
                junto = resto + trozo
                # sin contar otra vez las que ya estaban enteras en lo de antes
                celdas += _cuenta(junto, _CELDA) - _cuenta(resto, _CELDA)
                filas += _cuenta(junto, _FILA) - _cuenta(resto, _FILA)
                resto = junto[-5:]
    return celdas, filas


def _comprueba_celdas(tope):
    """La función que le pasa _filas_excel a lectura.abre para mirar el Excel (su ZipFile) antes de abrirlo con
    openpyxl: lanza lectura.FicheroInvalido si tiene escritas muchas más celdas que filas (como mucho CELDAS_POR_FILA
    por fila, sin pasar del tope de filas que se leen, o None, y MARGEN_CELDAS más). openpyxl lee todas las celdas de
    una fila antes de quedarse con las primeras columnas (y, si la hoja no dice su tamaño, la recorre entera ya al
    abrirla): uno de 33 KB con seis millones de celdas vacías tardaba más de 20 s en cada lectura."""
    def comprueba(z):
        try:
            celdas, filas = _cuenta_etiquetas(z)
        except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, zlib.error) as e:
            raise lectura.FicheroInvalido(f'No se puede leer el Excel: {e}') from None
        if celdas > CELDAS_POR_FILA * min(filas, tope or filas) + MARGEN_CELDAS:
            raise lectura.FicheroInvalido(
                f'El Excel tiene {miles(celdas)} celdas escritas en {miles(filas)} filas: borra las columnas que no '
                f'son {", ".join(f"«{c}»" for c in CABECERAS)} (también las vacías con formato) o guárdalo como CSV.')
    return comprueba


def _filas_excel(contenido, grande, tope):
    """(número, valores, 1) de cada fila de la única hoja del Excel (la cabecera, la primera), con los límites de
    lectura.abre y sin muchas más celdas que filas (_comprueba_celdas; tope: las filas que se leen como mucho, o None).
    De las de debajo, solo las columnas de la cabecera y una más (para ver si una fila trae de más), como lectura._hoja:
    una celda suelta en la columna XFD no hace leer 16.384 valores por fila."""
    libro = lectura.abre(contenido, grande, _comprueba_celdas(tope))
    try:
        hojas = libro.worksheets
        if len(hojas) != 1:
            nombres = ', '.join(f'«{h.title}»' for h in hojas)
            raise lectura.FicheroInvalido(f'El Excel tiene que tener una sola hoja, con las columnas '
                                          f'{", ".join(CABECERAS)} (tiene {len(hojas)}: {nombres}).')
        ws = hojas[0]
        ws.reset_dimensions()                       # no se cree el tamaño que dice tener la hoja
        cabecera = next(ws.iter_rows(max_row=1, values_only=True), None) or ()
        yield 1, cabecera, 1
        ancho = len(cabecera)
        while ancho and vacio(cabecera[ancho - 1]):
            ancho -= 1
        for numero, valores in enumerate(ws.iter_rows(min_row=2, max_col=ancho + 1, values_only=True), start=2):
            yield numero, valores, 1
    except lectura.FicheroInvalido:
        raise
    except Exception as e:      # noqa: BLE001  openpyxl lee la hoja al recorrerla: sus errores salen aquí
        raise lectura.FicheroInvalido(f'No se puede leer el Excel: {e}') from None
    finally:
        libro.close()


def lee(binario, nombre='', grande=False, max_filas=None):
    """Lo Leido de un fichero de auditoría (binario: abierto para leer, desde el principio; nombre: el suyo). Es un
    Excel si su nombre acaba en .xlsx o empieza como uno (un .xlsx es un zip: «PK»); si no, un CSV. grande: el de la
    orden (hasta lectura.MAX_BYTES_GRANDE, y sin máximo de filas); si no, hasta lectura.MAX_BYTES y max_filas filas con
    datos (sin decirlo, MAX_FILAS_WEB). Un CSV se lee poco a poco, sin cargarlo entero; un Excel, entero (openpyxl lo
    necesita). Lanza lectura.FicheroInvalido si no se puede leer, si su cabecera no es la de la auditoría o si pasa de
    un límite."""
    maximo = lectura.MAX_BYTES_GRANDE if grande else lectura.MAX_BYTES
    max_filas = None if grande else max_filas or MAX_FILAS_WEB
    # las filas que se leen, contando las vacías (un Excel puede llevar celdas vacías hasta la fila 1.048.576): con
    # máximo de filas con datos, como mucho el doble, para que leer uno hecho para hacer daño siga costando poco
    tope = None if max_filas is None else 2 * max_filas + 1
    inicio = binario.read(4)
    es_csv = not ((nombre or '').lower().endswith('.xlsx') or inicio[:2] == b'PK')
    if not es_csv:
        filas = _filas_excel(inicio + binario.read(maximo + 1 - len(inicio)), grande, tope)
    elif inicio[:2] in (b'\xff\xfe', b'\xfe\xff'):
        raise lectura.FicheroInvalido('Está en UTF-16: guárdalo en UTF-8 (en PowerShell, con -Encoding utf8).')
    else:
        filas = _filas_csv(_Junto(inicio, binario, maximo))
    try:
        return _lee(filas, max_filas, tope, es_csv)
    finally:
        filas.close()


def _lee(filas, max_filas, tope, es_csv):
    _, cabecera, _ = next(filas, (1, None, 1))
    if not cabecera or all(vacio(v) for v in cabecera):
        raise lectura.FicheroInvalido(f'Está vacío: la primera fila tiene que ser la cabecera «{";".join(CABECERAS)}».')
    columnas = _columnas(cabecera)
    ancho = max(columnas.values()) + 1
    leido, tope_programas = Leido(), max_programas()
    # los nombres y las versiones que se repiten (los mismos paquetes en muchos servidores), una vez en memoria
    compartidos = {}
    for numero, valores, lineas in filas:
        if tope is not None and numero > tope:
            raise lectura.FicheroInvalido(
                f'Llega más allá de la fila {tope}: borra las filas vacías (también las del final) o divídelo por '
                'máquinas.')
        if all(vacio(v) for v in valores):
            continue                                # las filas vacías (y las del final de un Excel)
        leido.filas += 1
        if max_filas is not None and leido.filas > max_filas:
            raise lectura.FicheroInvalido(
                f'Tiene más de {max_filas} filas con datos: en la página se importan como mucho {max_filas} de una '
                'vez. Divídelo por máquinas (cada máquina, entera en un fichero) o impórtalo en el servidor con la '
                'orden importa_auditoria.')
        maquina, nombre, version = (_limpio(valores[columnas[c]]) if columnas[c] < len(valores) else ''
                                    for c in CAMPOS)
        # las de un CSV son textos: juntas, sin mirarlas de una en una (una fila puede traer miles de «;» de más)
        de_mas = bool(''.join(valores[ancho:]).strip()) if es_csv else any(not vacio(v) for v in valores[ancho:])
        por = _por_que_no(maquina, nombre, version, de_mas, es_csv, numero, lineas)
        # de qué máquina es la fila: la de su columna, si la trae y cabe; salvo si en un CSV trae columnas de más y la
        # máquina no va en la primera (un «;» sin comillas antes de ella la ha movido: la que pone puede ser otra) o si
        # ocupa más de una línea (una comilla sin cerrar se ha llevado lo que venía detrás, de esta máquina o de otra).
        # En un Excel las columnas no se mueven
        movida = lineas > 1 or (es_csv and de_mas and columnas['maquina'] > 0)
        de_la_maquina = None
        if maquina and len(maquina) <= LARGO_MAQUINA and not movida:
            de_la_maquina = leido.maquinas.get(maquina.lower())
            if de_la_maquina is None:
                de_la_maquina = leido.maquinas[maquina.lower()] = DeLaMaquina(maquina, numero)
            de_la_maquina.filas += 1
        if por:
            leido.mala(numero, maquina, nombre, version, por, de_la_maquina)
            continue
        nombre, version = compartidos.get(nombre, nombre), compartidos.get(version, version)
        if len(compartidos) < MAX_COMPARTIDOS:
            compartidos.setdefault(nombre, nombre)
            compartidos.setdefault(version, version)
        p = ProgramaPartido(nombre, version)
        vistos = de_la_maquina.vistos
        if len(vistos) >= tope_programas:
            if p in vistos:
                leido.repetidas_total += 1
            else:
                de_la_maquina.sin_guardar += 1      # ya no se guarda: la lista de la máquina está cortada
            continue
        antes = len(vistos)
        vistos.setdefault(p)
        if len(vistos) == antes:
            leido.repetidas_total += 1
    return leido


def _por_que_no(maquina, nombre, version, de_mas, es_csv=True, numero=0, lineas=1):
    """Por qué no vale una fila ('' si vale): ocupa más de una línea del CSV (una comilla sin cerrar), trae más
    columnas que la cabecera (en un CSV, un «;» sin comillas dentro de un nombre), falta la máquina o el nombre, no
    caben, o el nombre no tiene ni una letra ni una cifra."""
    if lineas > 1:
        return (f'Ocupa las líneas {numero} a {numero + lineas - 1}: una comilla («"») sin cerrar (o un salto de línea '
                'dentro de una celda) se ha llevado lo que venía detrás, que puede ser de otra máquina.')
    if de_mas and es_csv:
        return 'Tiene más columnas que la cabecera: si el nombre lleva «;», tiene que ir entre comillas.'
    if de_mas:
        return 'Tiene algo en una columna sin cabecera: bórralo.'
    if not maquina:
        return 'Falta la máquina.'
    if len(maquina) > LARGO_MAQUINA:
        return f'El nombre de la máquina pasa de {LARGO_MAQUINA} caracteres.'
    if not nombre:
        return 'Falta el nombre del software.'
    if len(nombre) > LARGO_NOMBRE:
        return f'El nombre del software pasa de {LARGO_NOMBRE} caracteres.'
    if not any(c.isalnum() for c in nombre):
        return 'El nombre del software no tiene ni letras ni cifras.'
    if len(version) > LARGO_VERSION:
        return f'La versión pasa de {LARGO_VERSION} caracteres.'
    return ''


# ------------------------------------------------------------------------------------------------ revisarlo
def maquinas_por_nombre(nombres):
    """({nombre sin mayúsculas: Maquina} de las que no están retiradas, {lo mismo: Maquina} de las retiradas que se
    llaman así y no tienen otra en uso con su nombre), en una consulta: por Lower(nombre) (el índice del nombre único
    entre las que no están retiradas) y, los que Python y PostgreSQL pueden pasar distinto a minúsculas, también tal
    cual (como software._en_el_catalogo)."""
    from django.db.models import Q
    from django.db.models.functions import Lower

    from maquinas.models import EstadoMaquina, Maquina
    if not nombres:
        return {}, {}
    filtro = Q(n__in=sorted({n.lower() for n in nombres}))
    dudosos = sorted({n for n in nombres if any(not c.isascii() and c.lower() != c for c in n)})
    if dudosos:
        filtro |= Q(nombre__in=dudosos)
    en_uso, retiradas = {}, {}
    for m in Maquina.objects.annotate(n=Lower('nombre')).filter(filtro).order_by('pk'):
        (retiradas if m.estado == EstadoMaquina.RETIRADA else en_uso).setdefault(m.nombre.lower(), m)
    return en_uso, {k: m for k, m in retiradas.items() if k not in en_uso}


@dataclass
class DeUna:
    """Lo que se haría (o se ha hecho) en una máquina: lo que trae el fichero, su Plan (software.Plan), si ya tiene
    software de una auditoría de un día posterior, ese día (esta la reemplaza igual: lo avisa la revisión), y cuántos
    programas le ha apuntado la lectura SNMP (lo que las dos escriben de otra forma sale dos veces: también se
    avisa)."""
    leida: DeLaMaquina
    plan: object
    posterior: date = None
    del_snmp: int = 0

    @property
    def maquina(self):
        return self.plan.maquina


@dataclass
class Revision:
    """Lo que se haría con el fichero de una auditoría, sin haber escrito nada (revisa())."""
    fecha: date
    leido: Leido
    maquinas: list = field(default_factory=list)        # [DeUna], por el nombre de la máquina
    no_estan: list = field(default_factory=list)        # [DeLaMaquina] que no están en el inventario
    retiradas: list = field(default_factory=list)       # [(DeLaMaquina, Maquina)] solo retiradas: no se tocan
    catalogo: object = None                             # software.ResultadoCatalogo simulado

    @property
    def planes(self):
        return [d.plan for d in self.maquinas]

    @property
    def nuevos(self):
        return sum(p.nuevos for p in self.planes)

    @property
    def a_quitar(self):
        return sum(len(p.a_quitar()) for p in self.planes if p.buena)

    @property
    def al_dia(self):
        return sum(len(p.al_dia) for p in self.planes)

    @property
    def de_otro_origen(self):
        return sum(len(p.de_otro_origen) for p in self.planes)

    @property
    def sin_importar(self):
        """Las filas que no se importan: las que tienen errores y las de las máquinas que no están o están retiradas
        (sin contar las suyas con errores, que ya están entre aquellas)."""
        return self.leido.malas_total + sum(m.filas - m.errores for m in self.no_estan) + sum(
            m.filas - m.errores for m, _ in self.retiradas)

    def huella(self):
        """Lo que se haría, en un resumen corto: al importar, si no sale la misma que la de la revisión que se vio, el
        inventario ha cambiado entretanto (proceso.Cambiada) y se revisa otra vez."""
        def pks(filas):
            return sorted(f.pk for f in filas)
        maquinas = []
        for d in self.maquinas:
            p = d.plan
            maquinas.append([p.maquina.pk, sorted(p.instalar), sorted(list(a.clave) for a in p.altas),
                             sorted(p.al_dia), sorted(p.de_otro_origen), pks(p.viejos), pks(p.en_la_lista),
                             pks(p.reemplazados), sorted([f.pk, s.pk] for f, s in p.pasan), pks(p.se_quedan),
                             p.sin_hueco, p.cortada, p.con_errores, len(p.saltados)])
        datos = {'fecha': self.fecha.isoformat(), 'maquinas': maquinas, 'filas': self.leido.filas,
                 'no_estan': sorted(m.clave for m in self.no_estan),
                 'retiradas': sorted(m.clave for m, _ in self.retiradas)}
        return hashlib.sha256(json.dumps(datos, separators=(',', ':')).encode()).hexdigest()[:32]


def revisa(leido, fecha, reglas=None):
    """La Revision de lo Leido de una auditoría de ese día: el Plan de cada máquina que está en el inventario
    (software.planifica con la fuente Auditoria), las que no están y las retiradas, y lo que pasaría en el catálogo. No
    escribe nada: unas consultas por máquina (dos del plan) y cinco más. reglas: software.Reglas (sin ellas, las de
    ahora)."""
    from django.db.models import Count, Max

    from aplicaciones.models import OrigenSoftware, SoftwareInstalado
    reglas = reglas or software.Reglas.actuales()
    fuente, visto = Auditoria(fecha), momento(fecha)
    revision = Revision(fecha, leido)
    en_uso, retiradas = maquinas_por_nombre([m.nombre for m in leido.maquinas.values()])
    encontradas = []
    for leida in leido.maquinas.values():
        if leida.clave in en_uso:
            encontradas.append((leida, en_uso[leida.clave]))
        elif leida.clave in retiradas:
            revision.retiradas.append((leida, retiradas[leida.clave]))
        else:
            revision.no_estan.append(leida)
    # de cada máquina, el último día de lo suyo de las auditorías y cuántos programas le ha apuntado la lectura SNMP
    ultimas, del_snmp = {}, {}
    origenes = [OrigenSoftware.AUDITORIA, OrigenSoftware.AUTOMATICO]
    filas = (SoftwareInstalado.objects.filter(maquina__in=[m.pk for _, m in encontradas], origen__in=origenes)
             .order_by().values('maquina', 'origen').annotate(u=Max('ultima_vez'), n=Count('pk')))
    for pk, origen, u, n in filas.values_list('maquina', 'origen', 'u', 'n'):
        if origen == OrigenSoftware.AUDITORIA:
            ultimas[pk] = u
        else:
            del_snmp[pk] = n
    for leida, maquina in sorted(encontradas, key=lambda x: (x[1].nombre.lower(), x[1].pk)):
        # una fila con errores que no se sabe de qué máquina es puede ser de cualquiera: no se quita nada de ninguna
        plan = software.planifica(maquina, leida.vistos, visto, reglas, fuente,
                                  con_errores=leida.errores + leido.sin_maquina, sin_guardar=leida.sin_guardar)
        ultima = ultimas.get(maquina.pk)
        posterior = timezone.localdate(ultima) if ultima is not None and timezone.localdate(ultima) > fecha else None
        revision.maquinas.append(DeUna(leida, plan, posterior, del_snmp.get(maquina.pk, 0)))
    revision.catalogo = software.huerfanos_previstos(revision.planes)
    return revision


def revisa_fichero(binario, nombre, fecha, grande=False, max_filas=None):
    """lee() y revisa(): la Revision de un fichero de auditoría."""
    return revisa(lee(binario, nombre, grande, max_filas), fecha)


# ------------------------------------------------------------------------------------------------ guardarlo leído
# lo que guarda una Importacion de una auditoría en vez de su fichero: lo leído de él (guarda()), para no leerlo otra
# vez en cada visita a la revisión, en cada descarga ni al importarlo (con el candado de las importaciones)
GUARDADO = b'auditoria-leida 1\n'
NO_SE_LEE = 'Lo guardado de este fichero no se puede leer: descártalo y vuelve a subirlo.'


def guarda(leido):
    """Lo Leido de un fichero, en bytes (un JSON comprimido, tras GUARDADO): lo que se guarda al subirlo, una fracción
    de lo que ocupa el fichero. carga() lo devuelve igual."""
    datos = {
        'filas': leido.filas, 'malas_total': leido.malas_total, 'sin_maquina': leido.sin_maquina,
        'repetidas_total': leido.repetidas_total,
        'malas': [[m.numero, m.maquina, m.programa, m.motivo] for m in leido.malas],
        'maquinas': [[m.nombre, m.primera, m.filas, m.errores, m.sin_guardar,
                      [t for p in m.vistos for t in (p.nombre, p.version)]] for m in leido.maquinas.values()],
    }
    return GUARDADO + zlib.compress(json.dumps(datos, ensure_ascii=False, separators=(',', ':')).encode())


def carga(guardado):
    """Lo Leido que guardó guarda(). Lanza lectura.FicheroInvalido (NO_SE_LEE) si no es eso."""
    guardado = bytes(guardado or b'')
    if not guardado.startswith(GUARDADO):
        raise lectura.FicheroInvalido(NO_SE_LEE)
    try:
        datos = json.loads(zlib.decompress(guardado[len(GUARDADO):]))
        leido = Leido(filas=datos['filas'], malas_total=datos['malas_total'], sin_maquina=datos['sin_maquina'],
                      repetidas_total=datos['repetidas_total'], malas=[Mala(*m) for m in datos['malas']])
        for nombre, primera, filas, errores, sin_guardar, textos in datos['maquinas']:
            m = DeLaMaquina(nombre, primera, filas=filas, errores=errores, sin_guardar=sin_guardar)
            m.vistos = dict.fromkeys(ProgramaPartido(*textos[i:i + 2]) for i in range(0, len(textos), 2))
            leido.maquinas[m.clave] = m
    except (zlib.error, ValueError, KeyError, TypeError):
        raise lectura.FicheroInvalido(NO_SE_LEE) from None
    return leido


def revisa_guardado(importacion):
    """La Revision de lo que guarda una Importacion de una auditoría (lo leído de su fichero al subirlo, carga()), con
    el inventario de ahora: la página, su descarga y la importación."""
    return revisa(carga(importacion.contenido), importacion.fecha_auditoria)


# ------------------------------------------------------------------------------------------------ importarlo
@dataclass
class Hecho:
    """Lo que ha hecho una auditoría: lo de cada máquina ([(DeUna, software.Apuntado)]) y en el catálogo."""
    revision: Revision
    apuntados: list = field(default_factory=list)
    catalogo: object = None                             # software.ResultadoCatalogo

    def total(self, que):
        return sum(getattr(a, que) for _, a in self.apuntados)

    @property
    def quitados(self):
        return sum(sum(a.quitados.values()) for _, a in self.apuntados)

    @property
    def altas(self):
        """Los dados de alta en el catálogo, sin repetir: todas las máquinas se revisan antes de guardar nada, así que
        lo nuevo que traen dos sale en las dos (en la segunda ya está, y se usa ese)."""
        return len({p.clave for d, _ in self.apuntados for p in d.plan.altas}
                   - {p.clave for _, a in self.apuntados for p in a.sin_apuntar})


def aplica(revision):
    """Lo que dice la Revision, máquina a máquina (software.aplica_plan), en una transacción: un Hecho, sin lo del
    catálogo (quita_del_catalogo(), al acabar, fuera de ella). Lo firma el contexto del historial en el que se llama."""
    hecho = Hecho(revision)
    with transaction.atomic():
        for d in revision.maquinas:
            hecho.apuntados.append((d, software.aplica_plan(d.plan)))
    return hecho


def quita_del_catalogo(hecho, importacion=None):
    """Ya guardada la auditoría, como al acabar una ronda SNMP: quita del catálogo lo que tenía alta automática y ya no
    está en ninguna máquina, con el motivo de la auditoría (limpia_el_catalogo(): firmado «Limpieza automática», no por
    quien importa; si falla, no se quita nada y se intenta la próxima vez). importacion: su pk, para el historial."""
    fecha = hecho.revision.fecha
    hecho.catalogo = limpia_el_catalogo(motivo(fecha), hecho.altas, importacion)
    return hecho.catalogo


# quién firma en el historial lo que se quita del catálogo al acabar una auditoría (o importa_auditoria --quitar)
AUTOR_LIMPIEZA = 'Limpieza automática'


class _Limpieza(Fuente):
    autor = AUTOR_LIMPIEZA


@contextmanager
def _contexto_propio(**datos):
    """Un contexto del historial solo para lo de dentro, aunque ya haya otro (el de la petición web, con quien importa):
    pghistory junta los anidados en uno solo, y lo de dentro pisaría lo de fuera también en lo de antes (como dice
    descubrimiento/apuntar.con_motivo), o lo de fuera firmaría lo de dentro. pghistory no da otra forma: se cambia el
    suyo (runtime._tracker) mientras dura, y su gancho de las consultas, que ya está puesto, lee el que haya."""
    import uuid

    import pghistory
    from pghistory.runtime import Context, _tracker
    fuera = getattr(_tracker, 'value', None)
    if fuera is None:
        with pghistory.context(**datos):
            yield
        return
    _tracker.value = Context(id=uuid.uuid4(), metadata=dict(datos))
    try:
        yield
    finally:
        _tracker.value = fuera


def limpia_el_catalogo(motivo_, altas=0, importacion=None):
    """Quita del catálogo lo que tenía alta automática y ya no está en ninguna máquina (software.quita_huerfanos), como
    lo hace la lectura SNMP al acabar una ronda (firmado «SNMP»): firmado «Limpieza automática» (AUTOR_LIMPIEZA), en su
    propio contexto del historial, con ese motivo y, si se dice, la importación. No lo firma quien importa: no lo ha
    quitado él (lo que se queda huérfano puede ser de cualquier máquina, también de la lectura SNMP), y puede no tener
    permiso para quitar nada del catálogo («Uso diario»). altas: las dadas de alta, para el resultado."""
    with _contexto_propio(**({'importacion': importacion} if importacion else {})):
        return software.quita_huerfanos(altas, _Limpieza(), motivo_)


SIN_ALTAS = 'Para importarlo hace falta poder dar de alta software en el catálogo: trae programas que no están en él.'


def importa(importacion, huella=None, espera=True, puede_dar_de_alta=True):
    """Importa el fichero de una auditoría guardado en importacion (Importacion con entidad AUDITORIA): lo revisa otra
    vez con el candado de las importaciones y, si sale lo mismo que se vio (huella; si no, proceso.Cambiada y no se
    guarda nada), lo hace todo en una transacción, con el motivo «Auditoría del dd/mm/aaaa» y la importación en el
    historial, y la marca como hecha (sin su fichero, que lleva datos de las máquinas). Al acabar, lo del catálogo
    (quita_del_catalogo). Devuelve el Hecho, o None si ya estaba importada o descartada. Sin espera, si otra
    importación tiene el candado, proceso.Ocupada (y no se hace nada). Sin puede_dar_de_alta (quien importa no puede
    dar de alta software en el catálogo, como en una importación con plantilla), si hay que dar de alta alguno,
    PermissionDenied (y no se hace nada)."""
    import pghistory
    from django.core.exceptions import PermissionDenied

    from .models import Importacion
    from .proceso import Cambiada, bloquea
    with transaction.atomic():
        bloquea(espera)
        importacion = Importacion.objects.select_for_update().get(pk=importacion.pk)
        if importacion.estado != Importacion.Estado.COMPROBADA or not importacion.es_auditoria:
            return None
        fecha = importacion.fecha_auditoria
        with pghistory.context(motivo=motivo(fecha), importacion=importacion.pk):
            # lo leído del fichero al subirlo (sin leerlo otra vez), con el inventario de ahora: lo mismo que se revisó
            revision = revisa_guardado(importacion)
            if huella is not None and revision.huella() != huella:
                raise Cambiada
            if not puede_dar_de_alta and any(p.altas for p in revision.planes):
                raise PermissionDenied(SIN_ALTAS)
            hecho = aplica(revision)
        importacion.estado = Importacion.Estado.HECHA
        importacion.importada = timezone.now()
        importacion.resultado = resultado(hecho)
        importacion.contenido = b''         # lleva los nombres de las máquinas y su software: no se guarda más
        importacion.save()
    # fuera de la transacción de la auditoría: si no se puede (algo lo protege a la vez), la auditoría ya está guardada
    catalogo = quita_del_catalogo(hecho, importacion.pk)
    importacion.resultado['auditoria']['catalogo'] = {'altas': catalogo.altas, 'quitados': catalogo.quitados,
                                                     'error': catalogo.error}
    type(importacion).objects.filter(pk=importacion.pk).update(resultado=importacion.resultado)
    return hecho


# ------------------------------------------------------------------------------------------------ dejar de auditarla
# el motivo de lo que quita importa_auditoria --quitar (también del catálogo, al acabar)
SIN_AUDITORIAS = 'Ya no se audita: se quita lo de las auditorías (importa_auditoria --quitar)'


def lo_de_las_auditorias(maquinas):
    """[(Maquina, [pk de lo de las auditorías que se quitaría], cuántos se quedan)] de esas máquinas: se quedan los que
    tienen algo de una persona (comentarios, campos personalizados o notas), como en la lectura SNMP. Sin escribir
    nada: una consulta por máquina."""
    from django.db.models import BooleanField, ExpressionWrapper

    from aplicaciones.models import OrigenSoftware, SoftwareInstalado
    salida = []
    for m in maquinas:
        filas = list(SoftwareInstalado.objects.filter(maquina=m, origen=OrigenSoftware.AUDITORIA).annotate(
            de_una_persona=ExpressionWrapper(software._de_una_persona(), output_field=BooleanField()))
            .values_list('pk', 'de_una_persona'))
        salida.append((m, [pk for pk, persona in filas if not persona], sum(persona for _, persona in filas)))
    return salida


def quita_auditorias(maquinas):
    """Quita de esas máquinas lo apuntado por las auditorías (lo_de_las_auditorias()): para un servidor que ya no se
    audita, porque ha pasado a leerse por SNMP (la lectura no toca lo de las auditorías, que se quedaría como estaba
    el día de la última). Lo firma el contexto del historial en el que se llama. [(Maquina, quitados, se quedan)]."""
    from aplicaciones.models import OrigenSoftware, SoftwareInstalado
    salida = []
    for m, pks, quedan in lo_de_las_auditorias(maquinas):
        # otra vez de las auditorías, de esta máquina y sin nada de una persona: lo que alguien ha cambiado a la vez se
        # queda
        _, por_tabla = SoftwareInstalado.objects.filter(pk__in=pks, maquina=m, origen=OrigenSoftware.AUDITORIA).exclude(
            software._de_una_persona()).delete()
        salida.append((m, por_tabla.get('aplicaciones.SoftwareInstalado', 0), quedan))
    return salida


# ------------------------------------------------------------------------------------------------ contarlo
EN_EL_RESULTADO = 200       # las filas con errores y las máquinas que no están que se guardan en el resultado


def resultado(hecho):
    """Lo que se guarda de una auditoría importada (Importacion.resultado): los totales que leen la lista de
    importaciones y su exportación (creadas: lo apuntado; cambiadas: lo que pasa a uno escrito a mano; existentes: lo
    que ya estaba; borradas: lo quitado de las máquinas; errores: las filas que no se importan) y, en «auditoria», lo de
    cada máquina, lo que no se ha podido importar y lo del catálogo (lo pone importa() al acabar)."""
    r = hecho.revision
    maquinas = []
    for d, a in hecho.apuntados:
        p = d.plan
        maquinas.append({'pk': p.maquina.pk, 'nombre': p.maquina.nombre, 'nuevos': a.nuevos, 'al_dia': a.al_dia,
                         'de_otro_origen': a.de_otro_origen, 'pasados': a.pasados, 'quitados': sum(a.quitados.values()),
                         'se_quedan': len(p.se_quedan), 'altas': len(p.altas) - len(a.sin_apuntar),
                         'saltados': len(p.saltados),
                         'sin_apuntar': len(a.sin_apuntar) + p.sin_hueco, 'cortada': p.cortada,
                         'con_errores': p.con_errores})
    quitados = hecho.quitados
    return {
        'creadas': hecho.total('nuevos'), 'cambiadas': hecho.total('pasados'),
        'existentes': hecho.total('al_dia') + hecho.total('de_otro_origen'), 'errores': r.sin_importar,
        'borradas': [['Software instalado', quitados]] if quitados else [],
        'auditoria': {
            'fecha': r.fecha.isoformat(), 'filas': r.leido.filas, 'maquinas': maquinas,
            'no_estan': [{'nombre': m.nombre, 'filas': m.filas, 'primera': m.primera}
                         for m in r.no_estan[:EN_EL_RESULTADO]], 'no_estan_total': len(r.no_estan),
            'retiradas': [{'nombre': m.nombre, 'filas': m.filas, 'primera': m.primera, 'pk': maquina.pk}
                          for m, maquina in r.retiradas[:EN_EL_RESULTADO]], 'retiradas_total': len(r.retiradas),
            'malas': [{'fila': m.numero, 'maquina': m.maquina, 'programa': m.programa, 'motivo': m.motivo}
                      for m in r.leido.malas[:EN_EL_RESULTADO]], 'malas_total': r.leido.malas_total,
            'repetidas': r.leido.repetidas_total,
            'catalogo': {'altas': hecho.altas, 'quitados': 0, 'error': ''},
        },
    }


def _y(partes):
    return f'{", ".join(partes[:-1])} y {partes[-1]}' if len(partes) > 1 else ''.join(partes)


def lineas_de(d, hecho=None):
    """Lo de una máquina, en frases cortas (la orden y la descarga de la revisión): lo que se apunta (o se ha
    apuntado), lo que se quita, lo que ya estaba y por qué no se quita algo."""
    p = d.plan
    if hecho is None:
        partes = [f'se apuntarían {p.nuevos}', f'se quitarían {len(p.a_quitar()) if p.buena else 0}',
                  f'ya están {len(p.al_dia)}']
    else:
        partes = [f'{hecho.nuevos} apuntados', f'{sum(hecho.quitados.values())} quitados',
                  f'{hecho.al_dia} ya estaban']
    if p.de_otro_origen:
        partes.append(f'{len(p.de_otro_origen)} {software.DE_OTRO_ORIGEN}')
    lineas = [f'{_y(partes)}.']
    altas = len(p.altas) - (len(hecho.sin_apuntar) if hecho is not None else 0)
    if altas:
        lineas.append(f'{altas} no estaba{"n" if altas != 1 else ""} en el catálogo: alta automática.')
    pasan = len(p.pasan) if hecho is None else hecho.pasados
    if pasan:
        lineas.append(f'{"Pasarían" if hecho is None else "Pasados"} a uno del catálogo escrito a mano: {pasan}.')
    lineas.extend(avisos(d))
    if hecho is not None and hecho.sin_apuntar:
        lineas.append(f'{len(hecho.sin_apuntar)} sin apuntar: chocan en el catálogo con otro que solo cambia en '
                      'mayúsculas.')
    return lineas


def avisos(d):
    """Lo que hay que saber de una máquina antes de importar: por qué no se quita nada, lo que no se apunta, si ya
    tiene una auditoría posterior y si la lee también el SNMP."""
    p, salida = d.plan, []
    suyas, sin_maquina = d.leida.errores, p.con_errores - d.leida.errores
    if suyas:
        salida.append(f'{suyas} fila{"s" if suyas != 1 else ""} con errores: no se quita nada de la máquina hasta que '
                      'el fichero la traiga entera y sin errores.')
    if sin_maquina:
        salida.append(f'Filas con errores que no se sabe de qué máquina son (sin la máquina, con columnas de más o que '
                      f'siguen en otra línea): {sin_maquina}. No se quita nada de ninguna máquina del fichero hasta '
                      'que venga sin ellas.')
    if p.cortada:
        # de más allá de los que se guardan al leerlo no se sabe si alguno se repite: más de esos
        trae = f'más de {miles(max_programas())}' if d.leida.sin_guardar else p.cortada
        salida.append(f'Trae {trae} programas: se apuntan los {software.TOPE_SOFTWARE} primeros y no se quita nada.')
    if p.se_quedan:
        salida.append(f'{len(p.se_quedan)} no se quita{"n" if len(p.se_quedan) != 1 else ""}: '
                      f'{software.QUEDAN}.')
    if p.saltados:
        salida.append(f'{len(p.saltados)} no se apunta{"n" if len(p.saltados) != 1 else ""}: están en «Programas que '
                      'no se apuntan» de Ajustes.')
    if p.sin_hueco:
        salida.append(f'{p.sin_hueco} sin apuntar: {software.motivo_sin_hueco(p.fuente)}.')
    if d.posterior:
        salida.append(f'Ya tiene software de la auditoría del {d.posterior:%d/%m/%Y}, posterior a esta: lo de aquella '
                      'que esta no traiga se quita.')
    if d.del_snmp:
        salida.append(f'La lee también el SNMP ({d.del_snmp} programas apuntados por la lectura): lo que los dos '
                      'escriben de otra forma sale dos veces, uno de cada origen (en Windows, casi todo: el SNMP no da '
                      'la versión aparte). Si el SNMP la lee entera, no hace falta auditarla.')
    return salida


def detalle(revision):
    """[(máquina, qué, software, detalle)] de lo que se haría en cada máquina, una fila por programa: lo que la página
    no enseña entero (la descarga de la revisión)."""
    for d in revision.maquinas:
        p, m = d.plan, d.maquina.nombre
        nombres = _nombres_instalar(p)
        for pk in p.instalar:
            yield m, 'Se apunta', nombres.get(pk, ''), ''
        for a in p.altas:
            yield m, 'Se apunta', str(a), 'Se da de alta en el catálogo'
        for f, s in p.pasan:
            yield m, 'Pasa a uno escrito a mano', _fila(f), f'A «{s}»'
        if p.buena:
            for f, por in ([(f, 'Ya no está en la auditoría') for f in p.viejos]
                           + [(f, 'Está en «Programas que no se apuntan» de Ajustes') for f in p.en_la_lista]
                           + [(f, 'Ahora casa con uno del catálogo escrito a mano') for f in p.reemplazados]):
                yield m, 'Se quita', _fila(f), por
            for f in p.se_quedan:
                yield m, 'Se queda', _fila(f), f'No se quita: {software.QUEDAN}'
        for s in p.saltados:
            yield m, 'No se apunta', str(s), 'Está en «Programas que no se apuntan» de Ajustes'
        for aviso in avisos(d):
            yield m, 'Aviso', '', aviso
    for leida in revision.no_estan:
        yield leida.nombre, 'No está en el inventario', '', f'{leida.filas} filas, desde la {leida.primera}'
    for leida, _ in revision.retiradas:
        yield leida.nombre, 'Está retirada: no se toca', '', f'{leida.filas} filas, desde la {leida.primera}'
    for mala in revision.leido.malas:
        yield mala.maquina, f'Fila {mala.numero} con errores', mala.programa, mala.motivo


def lo_hecho(resultado):
    """Lo que ha hecho una auditoría, en una frase (lo que dice la página al acabar), de su resultado."""
    a = resultado.get('auditoria', {})
    n, quitados = len(a.get('maquinas', ())), sum(q for _, q in resultado.get('borradas', ()))
    partes = [f'{resultado.get("creadas", 0)} apuntados', f'{quitados} quitados',
              f'{resultado.get("existentes", 0)} ya estaban']
    if resultado.get('cambiadas'):
        partes.append(f'{resultado["cambiadas"]} pasados a uno del catálogo escrito a mano')
    fecha = date.fromisoformat(a['fecha']) if a.get('fecha') else None
    texto_ = (f'Importada la auditoría{f" del {fecha:%d/%m/%Y}" if fecha else ""} en {n} '
              f'máquina{"s" if n != 1 else ""}: {_y(partes)}.')
    c = a.get('catalogo') or {}
    if c.get('altas') or c.get('quitados'):
        texto_ += (f' En el catálogo de software: {c.get("altas", 0)} dados de alta y {c.get("quitados", 0)} quitados '
                   'que ya no estaban en ninguna máquina.')
    if c.get('error'):
        texto_ += (f' No se ha podido quitar del catálogo lo que ya no está en ninguna máquina ({c["error"]}): se '
                   'intentará la próxima vez.')
    if resultado.get('errores'):
        texto_ += f' {resultado["errores"]} filas no se han importado (están abajo).'
    return texto_


def detalle_hecho(resultado):
    """[(máquina, qué, software, detalle)] de una auditoría importada: lo de cada máquina y lo que no se importó (lo que
    guarda su resultado)."""
    a = resultado.get('auditoria', {})
    for m in a.get('maquinas', ()):
        partes = [f'{m["nuevos"]} apuntados', f'{m["quitados"]} quitados', f'{m["al_dia"]} ya estaban']
        if m.get('de_otro_origen'):
            partes.append(f'{m["de_otro_origen"]} {software.DE_OTRO_ORIGEN}')
        if m.get('pasados'):
            partes.append(f'{m["pasados"]} pasados a uno escrito a mano')
        yield m['nombre'], 'Importada', '', f'{_y(partes)}.'
    for m in a.get('no_estan', ()):
        yield m['nombre'], 'No está en el inventario', '', f'{m["filas"]} filas, desde la {m["primera"]}'
    for m in a.get('retiradas', ()):
        yield m['nombre'], 'Está retirada: no se toca', '', f'{m["filas"]} filas, desde la {m["primera"]}'
    for m in a.get('malas', ()):
        yield m['maquina'], f'Fila {m["fila"]} con errores', m['programa'], m['motivo']


def _fila(f):
    return f'{f.nombre} {f.version}'.strip()


def _nombres_instalar(plan):
    """{pk de Software: «nombre versión»} de lo que se apunta y ya está en el catálogo (de lo que se ha casado)."""
    salida = {s.pk: str(s) for _, s in plan.capturados.values()}
    salida.update({pk: f'{nombre} {version}'.strip() for _, pk, nombre, version in plan.exactos.values()})
    return salida


def por_maquina(revision, en_la_pagina=20):
    """Lo de cada máquina para la página de la revisión: su plan con, de cada cosa, como mucho en_la_pagina nombres
    (los demás, en la descarga)."""
    salida = []
    for d in revision.maquinas:
        p = d.plan
        nombres = _nombres_instalar(p)
        apuntar = [nombres.get(pk, '') for pk in p.instalar] + [str(a) for a in p.altas]
        quitar = [(_fila(f), por) for f, por in (
            [(f, 'ya no está en la auditoría') for f in p.viejos]
            + [(f, 'en «Programas que no se apuntan»') for f in p.en_la_lista]
            + [(f, 'casa con uno escrito a mano') for f in p.reemplazados])] if p.buena else []
        salida.append({
            'd': d, 'plan': p, 'avisos': avisos(d),
            'apuntar': sorted(apuntar, key=str.lower)[:en_la_pagina], 'n_apuntar': len(apuntar),
            'mas_apuntar': max(0, len(apuntar) - en_la_pagina),
            'quitar': sorted(quitar, key=lambda x: x[0].lower())[:en_la_pagina], 'n_quitar': len(quitar),
            'mas_quitar': max(0, len(quitar) - en_la_pagina),
            'altas': sorted((str(a) for a in p.altas), key=str.lower)[:en_la_pagina], 'n_altas': len(p.altas),
            'pasan': [(_fila(f), str(s)) for f, s in p.pasan][:en_la_pagina], 'n_pasan': len(p.pasan),
        })
    return salida


def resumen(revision):
    """Lo que se haría, en una frase (la de arriba de la revisión y la de la orden)."""
    n = len(revision.maquinas)
    partes = [f'se apuntarían {revision.nuevos}', f'se quitarían {revision.a_quitar}',
              f'se quedan como están {revision.al_dia}']
    texto_ = f'En {n} máquina{"s" if n != 1 else ""}: {_y(partes)}'
    if revision.de_otro_origen:
        texto_ += f'; {revision.de_otro_origen} {software.DE_OTRO_ORIGEN}'
    texto_ += '.'
    c = revision.catalogo
    if c is not None and (c.altas or c.quitados):
        cat = ([f'se darían de alta {c.altas} (altas automáticas)'] if c.altas else []) + (
            [f'se quitarían {c.quitados} que ya no estarían en ninguna máquina'] if c.quitados else [])
        texto_ += f' En el catálogo de software: {" y ".join(cat)}.'
    return texto_


def contadas(lista):
    """[(texto, veces)] de los motivos de una lista de Mala, el que más sale primero."""
    return Counter(m.motivo for m in lista).most_common()
