"""
Descargar en CSV o Excel una tabla que no es una plantilla de importación (las importaciones, las notas, el
historial...): descarga(nombre, columnas, filas, formato). Las de las listas del inventario las hace
importacion.exportar, con las columnas de su plantilla, para poder volver a importarlas.

- Como mucho TOPE_DESCARGAS filas: las filas llegan con lo más reciente primero y, si hay más, el fichero lo dice en
  su primera fila (AVISO_TOPE; el de una lista, que va en su orden, AVISO_TOPE_LISTA); la página que lo ofrece lo dice
  también (hay_mas()).
- El CSV, como el de las listas: «;», UTF-8 con BOM, los decimales con el separador de Ajustes y un apóstrofo delante
  de lo que Excel tomaría por una fórmula (también en las cabeceras: la de un campo personalizado es su nombre). El
  Excel, con el texto siempre como texto, los números como números y las fechas como fechas, y cada columna tan
  ancha como lo que lleva (ANCHO_MAX como mucho).
- Las fechas con hora, en la hora local.
- Lo que no cabe en un Excel (los caracteres de control: para_excel), fuera de sus celdas; en el CSV, tal cual. Y del
  nombre de la hoja, lo que Excel no admite en él (titulo_de_hoja).
"""
import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal
from itertools import islice

from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.utils.text import capfirst, slugify

TOPE_DESCARGAS = 100_000
AVISO_TOPE = 'Solo las 100.000 filas más recientes: filtra para descargar el resto.'
# el de una lista («Exportar» → «Lo que ves»: nucleo/columnas.py), que va en el orden de la lista
AVISO_TOPE_LISTA = 'Solo las 100.000 primeras filas, en el orden de la lista: filtra para descargar el resto.'
# lo que Excel tomaría por una fórmula al abrir un CSV (como importacion.exportar.PELIGROSOS)
PELIGROSOS = ('=', '+', '-', '@', '\t', '\r')
TIPO_XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
# lo que no cabe en un Excel (es XML): los caracteres de control, salvo el tabulador y los saltos de línea (los mismos
# que openpyxl.cell.cell.ILLEGAL_CHARACTERS_RE, con los que no escribe la celda). Llegan pegados de Word (su salto de
# línea manual es \x0b) o en un CSV
NO_CABEN_EN_EXCEL = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f]')
SALTOS = '\x0b\x0c'              # el salto de línea manual de Word y el de página: un salto de línea
# lo que no puede llevar el nombre de una hoja de Excel (openpyxl no la crea): llega con el nombre de un fichero subido,
# como «inventario[1].xlsx» (el de un adjunto abierto desde el correo). Ver titulo_de_hoja
NO_VALEN_EN_HOJA = re.compile(r'[\[\]:*?/\\]')
# el ancho de cada columna del Excel: lo que ocupa su título o lo más largo de sus primeras MUESTRA_ANCHO filas (una
# máquina con tres MACs, un nombre largo), entre ANCHO_MIN y ANCHO_MAX caracteres (lo más largo se lee en la celda)
ANCHO_MIN, ANCHO_MAX, MUESTRA_ANCHO = 12, 50, 200


def para_excel(texto, salto='\n'):
    """El texto sin lo que no cabe en un Excel (NO_CABEN_EN_EXCEL): el salto de línea de Word y el de página, como
    `salto`; los demás caracteres de control, fuera."""
    return NO_CABEN_EN_EXCEL.sub(lambda m: salto if m.group() in SALTOS else '', texto)


def hay_mas(cuantas):
    """¿Se quedarían filas fuera de la descarga? (para el aviso de la página)."""
    return cuantas > TOPE_DESCARGAS


def _local(valor):
    """Una fecha con hora, en la hora local, sin zona (Excel no las admite con ella) y al segundo (Excel no guarda
    bien las fracciones)."""
    return (timezone.localtime(valor) if timezone.is_aware(valor) else valor).replace(tzinfo=None, microsecond=0)


def _texto(valor):
    """Lo que va en una celda del CSV."""
    from .formato import numero
    if valor is None:
        return ''
    if isinstance(valor, bool):
        return 'Sí' if valor else 'No'
    if isinstance(valor, datetime):
        return f'{_local(valor):%d/%m/%Y %H:%M}'
    if isinstance(valor, date):
        return f'{valor:%d/%m/%Y}'
    if isinstance(valor, (Decimal, float)):
        return numero(valor)        # con el separador decimal de Ajustes
    if isinstance(valor, int):
        return str(valor)
    valor = str(valor)
    return "'" + valor if valor.startswith(PELIGROSOS) else valor


def _csv(columnas, filas, aviso):
    salida = io.StringIO(newline='')
    escritor = csv.writer(salida, delimiter=';', lineterminator='\r\n')
    if aviso:
        escritor.writerow([aviso])
    escritor.writerow([_texto(c) for c in columnas])       # el nombre de un campo personalizado, como una celda
    for fila in filas:
        escritor.writerow([_texto(v) for v in fila])
    return ('﻿' + salida.getvalue()).encode('utf-8')


def titulo_de_hoja(titulo):
    """El nombre de una hoja de Excel: sin lo que no admite (NO_VALEN_EN_HOJA, que openpyxl rechaza, ni caracteres de
    control), como mucho 31 caracteres y sin apóstrofo al principio ni al final. El nombre de una descarga puede llevar
    el de un fichero subido («servidores [dic].csv», «inventario[1].xlsx»); vacío, «Hoja»."""
    limpio = ' '.join(NO_VALEN_EN_HOJA.sub(' ', para_excel(titulo, ' ')).split())
    return limpio[:31].strip("' ") or 'Hoja'


def _xlsx(titulo, columnas, filas, aviso):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook(write_only=True)
    hoja = wb.create_sheet(titulo_de_hoja(titulo))
    hoja.freeze_panes = 'A3' if aviso else 'A2'
    muestra = filas[:MUESTRA_ANCHO]
    for n, columna in enumerate(columnas):
        largo = max([len(columna) + 4, *(_largo(fila[n]) + 2 for fila in muestra if n < len(fila))])
        hoja.column_dimensions[get_column_letter(n + 1)].width = max(ANCHO_MIN, min(ANCHO_MAX, largo))
    if aviso:
        hoja.append([_celda(hoja, aviso, Font(bold=True, color='D63939'))])
    hoja.append([_celda(hoja, c, Font(bold=True), PatternFill('solid', fgColor='DCE7F7')) for c in columnas])
    for fila in filas:
        hoja.append([_celda(hoja, v) for v in fila])
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def _largo(valor):
    """Los caracteres que ocupa un valor en su celda del Excel: un texto, su línea más larga; una fecha, como se ve
    (DD/MM/YYYY y la hora)."""
    if valor is None or valor == '':
        return 0
    if isinstance(valor, bool):
        return 2
    if isinstance(valor, datetime):
        return 16
    if isinstance(valor, date):
        return 10
    return max(map(len, str(valor).splitlines() or ['']))


def _celda(hoja, valor, fuente=None, relleno=None):
    from openpyxl.cell import WriteOnlyCell
    celda = WriteOnlyCell(hoja)
    if isinstance(valor, bool):
        celda.value = 'Sí' if valor else 'No'
    elif isinstance(valor, datetime):
        celda.value, celda.number_format = _local(valor), 'DD/MM/YYYY HH:MM'
    elif isinstance(valor, date):
        celda.value, celda.number_format = valor, 'DD/MM/YYYY'
    elif isinstance(valor, (int, float, Decimal)):
        celda.value = valor
    elif valor not in (None, ''):
        celda.value = para_excel(str(valor))
        celda.data_type = 's'           # el texto, siempre como texto: lo que empieza por = no es una fórmula
    if fuente is not None:
        celda.font = fuente
    if relleno is not None:
        celda.fill = relleno
    return celda


def descarga(nombre, columnas, filas, formato='xlsx', aviso_tope=AVISO_TOPE):
    """La descarga (HttpResponse) de una tabla: nombre (el de la hoja y, con la fecha, el del fichero: «importaciones»
    → importaciones_20261122.xlsx), columnas (sus títulos), filas (listas de valores, lo más reciente primero: se leen
    como mucho TOPE_DESCARGAS) y formato ('csv' o 'xlsx'). aviso_tope: lo que dice su primera fila si hay más."""
    filas = list(islice(filas, TOPE_DESCARGAS + 1))
    aviso = aviso_tope if len(filas) > TOPE_DESCARGAS else ''
    filas = filas[:TOPE_DESCARGAS]
    fichero = f'{slugify(nombre) or "descarga"}_{timezone.localdate():%Y%m%d}'
    if formato == 'csv':
        respuesta = HttpResponse(_csv(columnas, filas, aviso), content_type='text/csv; charset=utf-8')
        fichero += '.csv'
    else:
        respuesta = HttpResponse(_xlsx(capfirst(nombre), columnas, filas, aviso), content_type=TIPO_XLSX)
        fichero += '.xlsx'
    respuesta['Content-Disposition'] = content_disposition_header(True, fichero)
    return respuesta
