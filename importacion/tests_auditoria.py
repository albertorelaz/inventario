"""
Pruebas del software de una auditoría (auditoria.py, sus páginas y la orden importa_auditoria): cómo se lee el
fichero (CSV con BOM o sin él, Excel de una hoja, cabecera, filas con errores, repetidas, máquinas que no están o
están retiradas), que cada programa casa con el catálogo como lo que lee el SNMP (escrito a mano, el mismo nombre y
versión, o alta automática), que en cada máquina del fichero reemplaza a la auditoría anterior sin tocar lo apuntado a
mano, importado o por la lectura SNMP ni lo que tiene algo de una persona, los límites de la lectura SNMP, los
huérfanos del catálogo, que revisar y simular no guardan nada, el historial y quién puede hacerlo. Todo con datos
inventados: máquinas de ejemplo y programas públicos o inventados.
"""
import io
import os
import re
import shutil
import subprocess
import tempfile
import tracemalloc
import zipfile
import zlib
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from aplicaciones.models import OrigenSoftware, Software, SoftwareInstalado
from escaner.snmp import software
from escaner.snmp.software import aplica_plan, planifica
from maquinas.models import CategoriaMaquina, EstadoMaquina, Maquina
from nucleo import descargas
from nucleo.historial import eventos
from nucleo.models import Ajustes, Nota

from . import auditoria, lectura, proceso
from .models import Importacion

AUDITORIA, AUTOMATICO = OrigenSoftware.AUDITORIA, OrigenSoftware.AUTOMATICO
A_MANO, IMPORTACION = OrigenSoftware.A_MANO, OrigenSoftware.IMPORTACION
DIA1, DIA2 = date(2026, 11, 2), date(2026, 12, 1)


def csv_de(*filas, cabecera='Máquina;Software;Versión', bom=False):
    """El CSV de una auditoría (bytes), con esa cabecera y esas filas («máquina;nombre;versión»)."""
    texto = '\n'.join([cabecera, *filas]) + '\n'
    return (b'\xef\xbb\xbf' if bom else b'') + texto.encode('utf-8')


def excel_de(*filas, cabecera=('Máquina', 'Software', 'Versión'), hojas=1):
    libro = Workbook()
    ws = libro.active
    ws.append(list(cabecera))
    for fila in filas:
        ws.append(list(fila))
    for n in range(1, hojas):
        libro.create_sheet(f'Otra {n}')
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def lee(contenido, nombre='auditoria.csv', **kw):
    return auditoria.lee(io.BytesIO(contenido), nombre, **kw)


CABECERA_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet '
                'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1">'
                '<c r="A1" t="inlineStr"><is><t>Máquina</t></is></c>'
                '<c r="B1" t="inlineStr"><is><t>Software</t></is></c>'
                '<c r="C1" t="inlineStr"><is><t>Versión</t></is></c></row>').encode()


def excel_a_mano(*filas_xml):
    """Un .xlsx con la hoja escrita a mano (la cabecera y, debajo, el XML de cada fila tal cual), como uno hecho para
    hacer daño: lo demás, el de openpyxl."""
    salida = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(excel_de())) as libro, zipfile.ZipFile(salida, 'w', zipfile.ZIP_DEFLATED) as z:
        for parte in libro.infolist():
            if parte.filename == 'xl/worksheets/sheet1.xml':
                z.writestr(parte.filename, CABECERA_XML + b''.join(filas_xml) + b'</sheetData></worksheet>')
            else:
                z.writestr(parte, libro.read(parte.filename))
    return salida.getvalue()


def ocupa(funcion):
    """Lo más que ocupa en memoria lo que reserva Python mientras se hace funcion() (tracemalloc), en bytes."""
    tracemalloc.start()
    try:
        funcion()
    finally:
        pico = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    return pico


def importa(contenido, fecha=DIA1, nombre='auditoria.csv'):
    """Revisa e importa un fichero, como la orden: (Revision, Hecho)."""
    import pghistory
    revision = auditoria.revisa_fichero(io.BytesIO(contenido), nombre, fecha)
    with pghistory.context(motivo=auditoria.motivo(fecha)):
        hecho = auditoria.aplica(revision)
        auditoria.quita_del_catalogo(hecho)
    return revision, hecho


class Lee(TestCase):
    """Cómo se lee el fichero (sin escribir nada)."""

    def test_csv_con_bom_y_sin_el(self):
        for bom in (False, True):
            with self.subTest(bom=bom):
                leido = lee(csv_de('srv-ejemplo;openssl;3.0.15-1~deb12u1', 'srv-ejemplo;nginx;1.22.1-9', bom=bom))
                self.assertEqual(leido.filas, 2)
                m = leido.maquinas['srv-ejemplo']
                self.assertEqual([(p.nombre, p.version) for p in m.programas],
                                 [('openssl', '3.0.15-1~deb12u1'), ('nginx', '1.22.1-9')])

    def test_la_cabecera_sin_mayusculas_ni_tildes_y_en_cualquier_orden(self):
        leido = lee(csv_de('1.0;Programa de ejemplo;SRV-Ejemplo', cabecera='VERSION;software;maquina'))
        self.assertEqual([(p.nombre, p.version) for p in leido.maquinas['srv-ejemplo'].programas],
                         [('Programa de ejemplo', '1.0')])
        # con «,» o tabuladores, si la cabecera viene así
        leido = lee(csv_de('srv-ejemplo\tbash\t5.2.15-2+b7', cabecera='Máquina\tSoftware\tVersión'))
        self.assertEqual(leido.maquinas['srv-ejemplo'].programas[0].version, '5.2.15-2+b7')

    def test_la_cabecera_que_no_es(self):
        for cabecera, dice in (('Máquina;Software', 'le falta «Versión»'),
                               ('Máquina;Software;Versión;Arquitectura', 'le sobra «Arquitectura»'),
                               ('Equipo;Programa;Versión', 'le falta «Máquina», «Software»'),
                               ('Máquina;Software;Software;Versión', 'le sobra «Software»')):
            with self.subTest(cabecera), self.assertRaisesMessage(lectura.FicheroInvalido, dice):
                lee(csv_de('srv-ejemplo;bash;5.2', cabecera=cabecera))
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'Está vacío'):
            lee(b'')

    def test_codificaciones_que_no_valen(self):
        utf16 = csv_de('srv-ejemplo;bash;5.2').decode('utf-8').encode('utf-16')
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'UTF-16'):
            lee(utf16)
        latin1 = 'Máquina;Software;Versión\nsrv-ejemplo;Programa ñ;1.0\n'.encode('latin-1')
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'No está en UTF-8'):
            lee(latin1)

    def test_filas_con_errores_con_su_numero(self):
        leido = lee(csv_de(
            'srv-ejemplo;bash;5.2',                    # 2: vale
            'srv-ejemplo;;1.0',                         # 3: sin nombre
            ';bash;5.2',                                # 4: sin máquina
            f'srv-ejemplo;{"x" * 101};1.0',             # 5: nombre largo
            f'srv-ejemplo;programa-largo;{"1" * 51}',   # 6: versión larga
            'srv-ejemplo;---;1.0',                      # 7: sin letras ni cifras
            'srv-ejemplo;nombre;con;punto y coma;1.0',  # 8: más columnas
            '',                                          # 9: vacía (no cuenta)
            f'{"m" * 151};bash;5.2',                    # 10: máquina larga
            'srv-ejemplo;"nombre;con punto y coma";2.0',  # 11: entre comillas, vale
        ))
        self.assertEqual([(m.numero, m.motivo.split(':')[0].split(' pasa')[0]) for m in leido.malas], [
            (3, 'Falta el nombre del software.'), (4, 'Falta la máquina.'), (5, 'El nombre del software'),
            (6, 'La versión'), (7, 'El nombre del software no tiene ni letras ni cifras.'),
            (8, 'Tiene más columnas que la cabecera'), (10, 'El nombre de la máquina')])
        self.assertEqual(leido.malas_total, 7)
        self.assertEqual(leido.filas, 9)
        m = leido.maquinas['srv-ejemplo']
        self.assertEqual([p.nombre for p in m.programas], ['bash', 'nombre;con punto y coma'])
        self.assertEqual(m.errores, 5)      # las suyas: no se quitará nada de ella

    def test_repetidas_cuentan_una_vez(self):
        leido = lee(csv_de('srv-ejemplo;bash;5.2', 'SRV-EJEMPLO;BASH;5.2', 'srv-ejemplo;bash;5.3'))
        self.assertEqual([(p.nombre, p.version) for p in leido.maquinas['srv-ejemplo'].programas],
                         [('bash', '5.2'), ('bash', '5.3')])
        self.assertEqual(leido.repetidas_total, 1)

    def test_espacios_y_caracteres_de_control(self):
        leido = lee(csv_de('  srv-ejemplo ; Programa\x07  de   ejemplo ;  2.0 '))
        p = leido.maquinas['srv-ejemplo'].programas[0]
        self.assertEqual((p.nombre, p.version, p.texto), ('Programa de ejemplo', '2.0', 'Programa de ejemplo 2.0'))

    def test_excel_de_una_hoja(self):
        leido = lee(excel_de(('srv-ejemplo', 'openssl', '3.0.15'), ('srv-ejemplo', 'Programa', None),
                             (None, None, None), ('srv-ejemplo', 'Otro', 2)), 'auditoria.xlsx')
        self.assertEqual([(p.nombre, p.version) for p in leido.maquinas['srv-ejemplo'].programas],
                         [('openssl', '3.0.15'), ('Programa', ''), ('Otro', '2')])
        # por cómo empieza, aunque no lo diga su nombre
        self.assertEqual(lee(excel_de(('srv-ejemplo', 'bash', '5.2')), 'auditoria').filas, 1)
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'una sola hoja'):
            lee(excel_de(('srv-ejemplo', 'bash', '5.2'), hojas=2), 'auditoria.xlsx')
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'No es un Excel'):
            lee(b'no es un excel', 'auditoria.xlsx')

    def test_el_maximo_de_filas_y_de_bytes(self):
        contenido = csv_de(*(f'srv-ejemplo;programa-{n};1.0' for n in range(6)))
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'más de 5 filas'):
            lee(contenido, max_filas=5)
        self.assertEqual(lee(contenido, grande=True, max_filas=5).filas, 6)      # la orden, sin máximo
        with mock.patch.object(lectura, 'MAX_BYTES', 100), \
                self.assertRaisesMessage(lectura.FicheroInvalido, 'ocupa más de'):
            lee(contenido)

    def test_las_filas_vacias_tambien_cuentan_en_la_pagina(self):
        """Con máximo de filas con datos (la página), como mucho el doble leídas, contando las vacías: un fichero con
        miles de filas vacías (o un Excel con una celda en la fila 1.048.576) no se lee entero."""
        vacias = csv_de('srv-ejemplo;bash;5.2', *([''] * 9), 'srv-ejemplo;curl;7.88')     # la última, la 12
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'Llega más allá de la fila 11'):
            lee(vacias, max_filas=5)
        self.assertEqual(lee(vacias, max_filas=6).filas, 2)
        self.assertEqual(lee(vacias, grande=True, max_filas=5).filas, 2)                 # la orden, sin tope
        libro = Workbook()
        ws = libro.active
        ws.append(['Máquina', 'Software', 'Versión'])
        ws.append(['srv-ejemplo', 'bash', '5.2'])
        ws.cell(row=1048576, column=1, value=' ')
        salida = io.BytesIO()
        libro.save(salida)
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'Llega más allá de la fila 11'):
            lee(salida.getvalue(), 'auditoria.xlsx', max_filas=5)

    def test_de_un_excel_solo_las_columnas_de_la_cabecera_y_una_mas(self):
        """Una celda suelta en la última columna (XFD) no hace leer 16.384 valores por fila; una de más justo después de
        la cabecera sigue siendo un error de la fila."""
        libro = Workbook()
        ws = libro.active
        ws.append(['Máquina', 'Software', 'Versión'])
        ws.append(['srv-ejemplo', 'bash', '5.2'])
        ws.append(['srv-ejemplo', 'curl', '7.88', 'de más'])
        for fila in range(4, 54):
            ws.cell(row=fila, column=16384, value=' ')
        salida = io.BytesIO()
        libro.save(salida)
        filas = [valores for _, valores, _ in auditoria._filas_excel(salida.getvalue(), False, None)]
        self.assertEqual(len(filas), 53)
        self.assertEqual({len(f) for f in filas[1:]}, {4})
        leido = lee(salida.getvalue(), 'auditoria.xlsx')
        self.assertEqual((leido.filas, [m.numero for m in leido.malas]), (2, [3]))
        self.assertEqual(leido.malas[0].motivo, 'Tiene algo en una columna sin cabecera: bórralo.')

    def test_lo_leido_ocupa_poco(self):
        """De cada programa se guardan su nombre y su versión, sin __dict__, sin su texto ni su clave aparte (su clave,
        lo que ya va en minúsculas, sin otra copia), y los nombres y versiones que se repiten en varias máquinas, una
        vez."""
        leido = lee(csv_de('srv-ejemplo;openssl;3.0.15-1~deb12u1', 'srv-ejemplo2;openssl;3.0.15-1~deb12u1',
                           'srv-ejemplo;Bash;5.2', 'srv-ejemplo;BASH;5.2'))
        p, otro = leido.maquinas['srv-ejemplo'].programas[0], leido.maquinas['srv-ejemplo2'].programas[0]
        self.assertFalse(hasattr(p, '__dict__'))
        self.assertEqual(type(p).__slots__, ('nombre', 'version'))
        self.assertIs(p.clave[0], p.nombre)
        self.assertIs(p.clave[1], p.version)
        self.assertIs(otro.nombre, p.nombre)
        self.assertIs(otro.version, p.version)
        self.assertEqual((p.texto, str(p)), ('openssl 3.0.15-1~deb12u1', 'openssl 3.0.15-1~deb12u1'))
        self.assertEqual(leido.repetidas_total, 1)
        self.assertEqual(software.Programa('Bash', 'Bash', '5.2').clave, ('bash', '5.2'))
        self.assertEqual(software.ProgramaPartido('Bash', '5.2'), software.ProgramaPartido('BASH', '5.2'))

    def test_de_una_maquina_se_guardan_como_mucho_el_doble_de_los_que_se_apuntan(self):
        """Un fichero con un millón de filas de una máquina no las tiene todas en memoria: de una máquina se guardan
        como mucho max_programas() (el doble de software.TOPE_SOFTWARE); de las demás, cuántas."""
        with mock.patch.object(software, 'TOPE_SOFTWARE', 2):
            leido = lee(csv_de(*(f'srv-ejemplo;programa-{n};1.0' for n in range(7)), 'srv-ejemplo;programa-1;1.0',
                               'srv-ejemplo2;bash;5.2'))
        m = leido.maquinas['srv-ejemplo']
        self.assertEqual(([p.nombre for p in m.programas], m.sin_guardar, leido.repetidas_total),
                         ([f'programa-{n}' for n in range(4)], 3, 1))
        self.assertEqual(leido.maquinas['srv-ejemplo2'].sin_guardar, 0)

    def test_filas_con_errores_que_no_se_sabe_de_que_maquina_son(self):
        """Sin la máquina, o con columnas de más y la máquina que no es la primera columna: no cuentan en ninguna (la
        revisión no quita nada de ninguna máquina del fichero); con la máquina en la primera, en la suya."""
        leido = lee(csv_de('srv-ejemplo;bash;5.2', ';openssl;3.0', 'srv-ejemplo2;nombre;con;punto y coma;1.0'))
        self.assertEqual((leido.malas_total, leido.sin_maquina, leido.maquinas['srv-ejemplo'].errores,
                          leido.maquinas['srv-ejemplo2'].errores), (2, 1, 0, 1))
        leido = lee(csv_de('bash;5.2;srv-ejemplo', 'openssl;3.0;x;srv-ejemplo', cabecera='Software;Versión;Máquina'))
        self.assertEqual((leido.malas_total, leido.sin_maquina, list(leido.maquinas)), (1, 1, ['srv-ejemplo']))
        self.assertEqual(leido.maquinas['srv-ejemplo'].filas, 1)

    def test_en_un_excel_las_columnas_no_se_mueven(self):
        """En un Excel, algo en la columna de al lado de la cabecera es un error de la fila de su máquina, aunque la
        Máquina no sea la primera columna (no hay un «;» que la mueva): no deja a las demás sin quitar lo suyo."""
        leido = lee(excel_de(('bash', '5.2', 'srv-ejemplo'), ('openssl', '3.0', 'srv-ejemplo', 'una nota'),
                             ('bash', '5.2', 'srv-ejemplo2'), cabecera=('Software', 'Versión', 'Máquina')),
                    'auditoria.xlsx')
        self.assertEqual((leido.malas_total, leido.sin_maquina, leido.maquinas['srv-ejemplo'].errores,
                          leido.maquinas['srv-ejemplo2'].errores), (1, 0, 1, 0))
        self.assertEqual((leido.malas[0].numero, leido.malas[0].maquina, leido.malas[0].motivo),
                         (3, 'srv-ejemplo', 'Tiene algo en una columna sin cabecera: bórralo.'))

    def test_una_fila_que_sigue_en_otra_linea(self):
        """Una comilla que no se cierra en su línea se lleva lo que viene detrás (aquí, la fila de srv-ejemplo2): la
        fila ocupa dos líneas, no se sabe de qué máquina es lo que lleva y lo dice con las líneas; las de después siguen
        con su número de línea."""
        leido = lee(csv_de('srv-ejemplo;"Herramienta;1.0', 'srv-ejemplo2;Otra;2.0"', 'srv-ejemplo2;bash;5.2',
                           'srv-ejemplo;bash;5.2;de más'))
        self.assertEqual((leido.malas_total, leido.sin_maquina), (2, 1))
        cortada, de_mas = leido.malas
        self.assertEqual((cortada.numero, cortada.maquina), (2, 'srv-ejemplo'))
        self.assertIn('Ocupa las líneas 2 a 3: una comilla («"») sin cerrar', cortada.motivo)
        self.assertEqual(de_mas.numero, 5)
        self.assertEqual([p.nombre for p in leido.maquinas['srv-ejemplo2'].programas], ['bash'])
        self.assertEqual((leido.maquinas['srv-ejemplo2'].primera, leido.maquinas['srv-ejemplo'].errores), (4, 1))
        # una que no se cierra nunca: hasta el final del fichero, una sola fila
        leido = lee(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;"Herramienta', 'srv-ejemplo2;bash;5.2'))
        self.assertEqual((leido.sin_maquina, leido.malas[0].numero), (1, 3))
        self.assertIn('Ocupa las líneas 3 a 4', leido.malas[0].motivo)

    def test_una_linea_larguisima_no_se_lee_entera(self):
        """Una fila seguida de millones de «;» (en una línea) costaba cientos de MB: una línea de más de LARGO_LINEA
        caracteres no es de una auditoría, y se dice sin leerla entera."""
        larga = io.BytesIO(b'Maquina;Software;Version\nsrv-ejemplo;bash;5.2' + b';' * 5_000_000 + b'\nsrv;x;1\n')
        error = []

        def lee_la_larga():
            try:
                auditoria.lee(larga, 'auditoria.csv', grande=True)
            except lectura.FicheroInvalido as e:
                error.append(str(e))
        self.assertLess(ocupa(lee_la_larga), 1024 * 1024)
        self.assertEqual(error, [('La línea 2 pasa de 10.000 caracteres: no parece un fichero de la auditoría (una '
                                  'fila por programa).')])
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'La línea 1 pasa de 10.000 caracteres'):
            lee(b'Maquina;Software;Version' + b';' * auditoria.LARGO_LINEA)
        # una de menos, con columnas vacías de más, vale (como las que deja Excel)
        cabe = csv_de('srv-ejemplo;bash;5.2' + ';' * (auditoria.LARGO_LINEA - 30))
        self.assertEqual((lee(cabe).filas, lee(cabe).malas_total), (1, 0))
        # el tope es lo de la línea, sin contar su fin («\n» o «\r\n»): una de LARGO_LINEA justos vale
        justa = 'srv-ejemplo;bash;5.2'.ljust(auditoria.LARGO_LINEA, ';')
        for fin in ('\n', '\r\n'):
            with self.subTest(fin=fin):
                self.assertEqual(lee(fin.join(['Máquina;Software;Versión', justa, '']).encode()).filas, 1)
                with self.assertRaisesMessage(lectura.FicheroInvalido, 'La línea 2 pasa de 10.000 caracteres'):
                    lee(fin.join(['Máquina;Software;Versión', justa + ';', '']).encode())

    def test_un_excel_con_millones_de_celdas_no_se_abre(self):
        """openpyxl lee todas las celdas de una fila antes de quedarse con las primeras columnas: uno de 33 KB con
        seis millones de celdas vacías tardaba más de 20 s en cada lectura. Se cuentan antes, sin abrirlo."""
        relleno = b'<c/>' * 40000
        malo = excel_a_mano(*(b'<row r="%d">%s</row>' % (n, relleno) for n in range(2, 5)))
        self.assertLess(len(malo), 50000)
        with mock.patch.object(lectura, 'load_workbook', side_effect=AssertionError('no se abre')):
            for grande in (False, True):
                with self.subTest(grande=grande), self.assertRaisesMessage(
                        lectura.FicheroInvalido, 'El Excel tiene 120.003 celdas escritas en 4 filas: borra las '
                                                 'columnas que no son «Máquina», «Software», «Versión»'):
                    lee(malo, 'auditoria.xlsx', grande=grande)
        # también con un prefijo en las etiquetas y con espacios dentro
        con_prefijo = excel_a_mano(b'<x:row r="2">' + b'<x:c\n/>' * 120000 + b'</x:row>')
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'celdas escritas'):
            lee(con_prefijo, 'auditoria.xlsx')
        with zipfile.ZipFile(io.BytesIO(malo)) as z:
            self.assertEqual(auditoria._cuenta_etiquetas(z), (120003, 4))
        # contadas igual aunque una etiqueta quede partida entre dos trozos de lo que se descomprime
        poco = excel_a_mano(*(b'<row r="%d">%s</row>' % (n, b'<c r="A1"/><c>x</c>' * 10) for n in range(2, 12)))
        with zipfile.ZipFile(io.BytesIO(poco)) as z:
            for trozo in (3, 4, 5):
                with self.subTest(trozo=trozo), mock.patch.object(auditoria, 'TROZO', trozo):
                    self.assertEqual(auditoria._cuenta_etiquetas(z), (203, 11))
        # uno de verdad, con columnas vacías con formato, sí se lee
        libro = Workbook()
        ws = libro.active
        ws.append(['Máquina', 'Software', 'Versión'])
        for fila in range(2, 202):
            ws.append(['srv-ejemplo', f'programa-{fila}', '1.0'])
            for columna in range(4, 14):
                ws.cell(row=fila, column=columna).number_format = '@'
        salida = io.BytesIO()
        libro.save(salida)
        self.assertEqual(lee(salida.getvalue(), 'auditoria.xlsx').filas, 200)
        with mock.patch.object(auditoria, 'MARGEN_CELDAS', 0), \
                self.assertRaisesMessage(lectura.FicheroInvalido, 'celdas escritas en 201 filas'):
            lee(salida.getvalue(), 'auditoria.xlsx')


class ConServidores(TestCase):
    @classmethod
    def setUpTestData(cls):
        servidor = CategoriaMaquina.objects.filter(tipo='servidor').order_by('pk').first()
        cls.srv = Maquina.objects.create(nombre='srv-ejemplo', categoria=servidor)
        cls.srv2 = Maquina.objects.create(nombre='srv-ejemplo2', categoria=servidor)
        cls.otro = Maquina.objects.create(nombre='srv-fuera', categoria=servidor)
        cls.tomcat = Software.objects.create(nombre='Apache Tomcat', version='9.0')

    def instalados(self, maquina=None):
        return {(i.software.nombre, i.software.version, i.origen)
                for i in SoftwareInstalado.objects.filter(maquina=maquina or self.srv).select_related('software')}

    def instalacion(self, nombre, version='', maquina=None):
        return SoftwareInstalado.objects.get(maquina=maquina or self.srv, software__nombre=nombre,
                                             software__version=version)


class Casa(ConServidores):
    def test_casa_como_el_snmp(self):
        ya = Software.objects.create(nombre='bash', version='5.2.15-2+b7', automatico=True)
        revision, hecho = importa(csv_de('srv-ejemplo;Apache Tomcat;9.0.85', 'srv-ejemplo;bash;5.2.15-2+b7',
                                         'srv-ejemplo;openssl;3.0.15-1~deb12u1'))
        self.assertEqual(self.instalados(), {('Apache Tomcat', '9.0', AUDITORIA), ('bash', '5.2.15-2+b7', AUDITORIA),
                                             ('openssl', '3.0.15-1~deb12u1', AUDITORIA)})
        nuevo = Software.objects.get(nombre='openssl')
        self.assertTrue(nuevo.automatico)
        self.assertEqual(Software.objects.filter(nombre='bash').get(), ya)          # el que ya estaba
        self.assertFalse(Software.objects.filter(nombre='Apache Tomcat', version='9.0.85').exists())
        self.assertEqual((hecho.altas, hecho.total('nuevos')), (1, 3))
        i = self.instalacion('openssl', '3.0.15-1~deb12u1')
        self.assertEqual(i.desde, DIA1)
        self.assertEqual(i.ultima_vez, auditoria.momento(DIA1))
        self.assertEqual(timezone.localtime(i.ultima_vez).time(), time(12))

    def test_lo_nuevo_en_dos_maquinas_se_da_de_alta_una_vez(self):
        revision, hecho = importa(csv_de('srv-ejemplo;curl;7.88', 'srv-ejemplo2;curl;7.88', 'srv-ejemplo2;bash;5.2'))
        self.assertEqual((revision.catalogo.altas, hecho.altas, hecho.catalogo.altas), (2, 2, 2))
        self.assertEqual(Software.objects.filter(nombre='curl').count(), 1)
        self.assertEqual(self.instalados(self.srv2), {('curl', '7.88', AUDITORIA), ('bash', '5.2', AUDITORIA)})

    def test_lo_dado_de_alta_por_una_auditoria_no_casa_como_escrito_a_mano(self):
        importa(csv_de('srv-ejemplo;Herramienta;'))
        importa(csv_de('srv-ejemplo2;Herramienta de ejemplo;2.0'))
        self.assertEqual(self.instalados(self.srv2), {('Herramienta de ejemplo', '2.0', AUDITORIA)})

    def test_programas_que_no_se_apuntan(self):
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(software_que_no_se_apunta='fonts-*')
        revision, _ = importa(csv_de('srv-ejemplo;fonts-noto-core;20201225-1', 'srv-ejemplo;bash;5.2'))
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA)})
        self.assertEqual(len(revision.maquinas[0].plan.saltados), 1)
        self.assertIn('«Programas que no se apuntan»', ' '.join(auditoria.avisos(revision.maquinas[0])))
        self.assertFalse(Software.objects.filter(nombre='fonts-noto-core').exists())


class Reemplaza(ConServidores):
    def test_dos_auditorias(self):
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0', 'srv-ejemplo;nginx;1.22',
                       'srv-ejemplo2;bash;5.2'), DIA1)
        bash = self.instalacion('bash', '5.2')
        openssl = Software.objects.get(nombre='openssl')
        revision, hecho = importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;curl;7.88'), DIA2)
        # bash sigue (la misma fila, con su «Desde»), openssl y nginx se quitan, curl se apunta desde la segunda
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('curl', '7.88', AUDITORIA)})
        bash2 = self.instalacion('bash', '5.2')
        self.assertEqual((bash2.pk, bash2.desde, bash2.ultima_vez), (bash.pk, DIA1, auditoria.momento(DIA2)))
        self.assertEqual(self.instalacion('curl', '7.88').desde, DIA2)
        self.assertEqual((hecho.quitados, hecho.total('nuevos'), hecho.total('al_dia')), (2, 1, 1))
        # las máquinas que no vienen en el fichero no se tocan
        self.assertEqual(self.instalados(self.srv2), {('bash', '5.2', AUDITORIA)})
        # lo que ya no está en ninguna máquina se quita del catálogo (alta automática), con su historial
        self.assertFalse(Software.objects.filter(nombre__in=['openssl', 'nginx']).exists())
        self.assertEqual((hecho.catalogo.quitados, hecho.catalogo.error), (2, ''))
        baja = eventos(openssl)[0]
        self.assertEqual((baja['accion'], baja['quien'], baja['motivo']),
                         ('Baja', auditoria.AUTOR_LIMPIEZA, 'Auditoría del 01/12/2026'))

    def test_el_historial(self):
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0'), DIA1)
        openssl = self.instalacion('openssl', '3.0')
        alta = eventos(openssl)[0]
        self.assertEqual((alta['accion'], alta['quien'], alta['motivo']),
                         ('Alta', 'Sistema', 'Auditoría del 02/11/2026'))
        alta_catalogo = eventos(Software.objects.get(nombre='openssl'))[0]
        self.assertEqual((alta_catalogo['accion'], alta_catalogo['motivo']), ('Alta', 'Auditoría del 02/11/2026'))
        importa(csv_de('srv-ejemplo;bash;5.2'), DIA2)
        baja = eventos(openssl)[0]
        self.assertEqual((baja['accion'], baja['motivo']), ('Baja', 'Auditoría del 01/12/2026'))
        # poner al día su «Última vez visto» no es un cambio
        self.assertEqual(len(eventos(self.instalacion('bash', '5.2'))), 1)

    def test_no_toca_lo_de_otro_origen(self):
        a_mano = Software.objects.create(nombre='Cliente de ejemplo', version='2.0')
        importado = Software.objects.create(nombre='Agente de ejemplo', version='1.0')
        snmp = Software.objects.create(nombre='libc6', version='2.36', automatico=True)
        SoftwareInstalado.objects.create(maquina=self.srv, software=a_mano, origen=A_MANO)
        SoftwareInstalado.objects.create(maquina=self.srv, software=importado, origen=IMPORTACION)
        SoftwareInstalado.objects.create(maquina=self.srv, software=snmp, origen=AUTOMATICO,
                                         ultima_vez=timezone.now())
        # la auditoría trae el de la lectura SNMP y otro: el primero no se duplica; los demás no se quitan
        revision, hecho = importa(csv_de('srv-ejemplo;libc6;2.36', 'srv-ejemplo;bash;5.2'))
        self.assertEqual(self.instalados(), {('Cliente de ejemplo', '2.0', A_MANO),
                                             ('Agente de ejemplo', '1.0', IMPORTACION),
                                             ('libc6', '2.36', AUTOMATICO), ('bash', '5.2', AUDITORIA)})
        self.assertEqual(hecho.total('de_otro_origen'), 1)
        importa(csv_de('srv-ejemplo;openssl;3.0'), DIA2)
        self.assertEqual(self.instalados(), {('Cliente de ejemplo', '2.0', A_MANO),
                                             ('Agente de ejemplo', '1.0', IMPORTACION),
                                             ('libc6', '2.36', AUTOMATICO), ('openssl', '3.0', AUDITORIA)})

    def test_con_la_lectura_snmp(self):
        """La lectura SNMP no se duplica con lo de una auditoría ni lo quita al dejar de verlo, y al revés."""
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0'), DIA1)
        ahora = timezone.now()
        plan = planifica(self.srv, ['bash 5.2', 'libc6_2.36-9_amd64'], ahora + timedelta(days=30))
        self.assertEqual(len(plan.de_otro_origen), 1)       # bash: ya está, de la auditoría
        self.assertEqual(plan.viejos, [])                   # openssl no se ve, pero no es suyo
        aplica_plan(plan)
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('openssl', '3.0', AUDITORIA),
                                             ('libc6', '2.36-9', AUTOMATICO)})
        # la auditoría siguiente no quita lo de la lectura SNMP aunque no lo traiga
        importa(csv_de('srv-ejemplo;bash;5.2'), DIA2)
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('libc6', '2.36-9', AUTOMATICO)})
        # y el catálogo de la lectura (libc6) sigue: está en una máquina
        self.assertTrue(Software.objects.filter(nombre='libc6', automatico=True).exists())

    def test_avisa_si_la_lee_tambien_el_snmp(self):
        """En Windows, el SNMP solo da el nombre («7-Zip 23.01 (x64)», sin la versión aparte) y la auditoría trae el
        nombre y la versión: son dos del catálogo y la máquina los tiene los dos, uno de cada origen. La revisión lo
        avisa en las máquinas que tienen algo apuntado por la lectura SNMP."""
        aplica_plan(planifica(self.srv, ['7-Zip 23.01 (x64)', 'Microsoft Edge'], timezone.now()))
        revision, _ = importa(csv_de('srv-ejemplo;7-Zip 23.01 (x64);23.01', 'srv-ejemplo2;bash;5.2'))
        uno, otro = revision.maquinas
        self.assertEqual((uno.maquina, uno.del_snmp, otro.del_snmp), (self.srv, 2, 0))
        self.assertIn('La lee también el SNMP (2 programas apuntados por la lectura): lo que los dos escriben de otra '
                      'forma sale dos veces', ' '.join(auditoria.avisos(uno)))
        self.assertNotIn('SNMP', ' '.join(auditoria.avisos(otro)))
        self.assertEqual(self.instalados(), {('7-Zip 23.01 (x64)', '', AUTOMATICO), ('Microsoft Edge', '', AUTOMATICO),
                                             ('7-Zip 23.01 (x64)', '23.01', AUDITORIA)})

    def test_lo_que_tiene_algo_de_una_persona_no_se_quita(self):
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0', 'srv-ejemplo;nginx;1.22'), DIA1)
        SoftwareInstalado.objects.filter(pk=self.instalacion('openssl', '3.0').pk).update(comentarios='Lo usa la web')
        Nota.objects.create(objeto=self.instalacion('nginx', '1.22'), texto='Revisar la configuración')
        revision, hecho = importa(csv_de('srv-ejemplo;bash;5.2'), DIA2)
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('openssl', '3.0', AUDITORIA),
                                             ('nginx', '1.22', AUDITORIA)})
        self.assertEqual((len(revision.maquinas[0].plan.se_quedan), hecho.quitados), (2, 0))
        self.assertIn('no se quitan', ' '.join(auditoria.avisos(revision.maquinas[0])))

    def test_pasa_al_escrito_a_mano_que_ahora_casa(self):
        importa(csv_de('srv-ejemplo;PostgreSQL;17.2', 'srv-ejemplo;bash;5.2'), DIA1)
        antes = self.instalacion('PostgreSQL', '17.2')
        escrito = Software.objects.create(nombre='PostgreSQL', version='17')
        revision, hecho = importa(csv_de('srv-ejemplo;PostgreSQL;17.2', 'srv-ejemplo;bash;5.2'), DIA2)
        despues = SoftwareInstalado.objects.get(pk=antes.pk)
        self.assertEqual((despues.software, despues.origen, hecho.total('pasados')), (escrito, AUDITORIA, 1))
        self.assertFalse(Software.objects.filter(nombre='PostgreSQL', version='17.2').exists())     # huérfano

    def test_con_filas_con_errores_no_quita_nada(self):
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0'), DIA1)
        revision, hecho = importa(csv_de('srv-ejemplo;curl;7.88', 'srv-ejemplo;;3.0'), DIA2)
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('openssl', '3.0', AUDITORIA),
                                             ('curl', '7.88', AUDITORIA)})
        self.assertEqual(hecho.quitados, 0)
        self.assertIn('1 fila con errores: no se quita nada', ' '.join(auditoria.avisos(revision.maquinas[0])))

    def test_una_fila_con_errores_sin_maquina_segura_no_deja_quitar_nada(self):
        """Si no se sabe de qué máquina es una fila con errores, puede ser de cualquiera: no se quita nada de ninguna
        (sin la máquina, como un Excel que solo la pone en la primera fila de cada una; o movida por un «;» sin
        comillas, con la máquina en otra columna que la primera)."""
        for segundo in (csv_de('srv-ejemplo;bash;5.2', ';openssl;3.0', 'srv-ejemplo2;bash;5.2'),
                        csv_de('bash;5.2;srv-ejemplo', 'openssl;3.0;x;srv-ejemplo', 'bash;5.2;srv-ejemplo2',
                               cabecera='Software;Versión;Máquina')):
            with self.subTest(segundo.splitlines()[2]):
                SoftwareInstalado.objects.all().delete()
                importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0', 'srv-ejemplo2;bash;5.2',
                               'srv-ejemplo2;curl;7.88'), DIA1)
                revision, hecho = importa(segundo, DIA2)
                self.assertEqual(hecho.quitados, 0)
                self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('openssl', '3.0', AUDITORIA)})
                self.assertEqual(self.instalados(self.srv2), {('bash', '5.2', AUDITORIA), ('curl', '7.88', AUDITORIA)})
                self.assertEqual(revision.no_estan, [])         # ni sale como una máquina «x» que no está
                self.assertEqual(revision.sin_importar, 1)
                for d in revision.maquinas:
                    self.assertIn('Filas con errores que no se sabe de qué máquina son (sin la máquina, con columnas '
                                  'de más o que siguen en otra línea): 1. No se quita nada de ninguna máquina',
                                  ' '.join(auditoria.avisos(d)))
        # con la máquina en la primera columna, las columnas de más son de esa máquina: las demás quitan lo suyo
        SoftwareInstalado.objects.all().delete()
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0', 'srv-ejemplo2;bash;5.2',
                       'srv-ejemplo2;curl;7.88'), DIA1)
        revision, hecho = importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3;0', 'srv-ejemplo2;bash;5.2'),
                                  DIA2)
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('openssl', '3.0', AUDITORIA)})
        self.assertEqual(self.instalados(self.srv2), {('bash', '5.2', AUDITORIA)})
        self.assertEqual(hecho.quitados, 1)

    def test_un_fichero_cortado_no_se_come_la_fila_de_otra_maquina(self):
        """Un fichero de srv-ejemplo cortado a media fila, con una comilla sin cerrar, y después el de srv-ejemplo2: el
        lector de CSV se llevaba la primera fila de srv-ejemplo2 dentro de la cortada, que contaba como error de
        srv-ejemplo, y srv-ejemplo2 perdía ese programa como si ya no estuviera. Ahora la cortada ocupa dos líneas, no
        se sabe de qué máquina es lo que lleva y no se quita nada de ninguna."""
        importa(csv_de('"srv-ejemplo";"bash";"5.2"', '"srv-ejemplo2";"curl";"7.88"', '"srv-ejemplo2";"bash";"5.2"'),
                DIA1)
        cortado = csv_de('"srv-ejemplo";"bash";"5.2"', '"srv-ejemplo";"Notepad++ (64-bit x64',
                         '"srv-ejemplo2";"curl";"7.88"', '"srv-ejemplo2";"bash";"5.2"',
                         cabecera='"Máquina";"Software";"Versión"')
        revision, hecho = importa(cortado, DIA2)
        self.assertEqual(hecho.quitados, 0)
        self.assertEqual(self.instalados(self.srv2), {('curl', '7.88', AUDITORIA), ('bash', '5.2', AUDITORIA)})
        self.assertEqual([(m.numero, m.maquina) for m in revision.leido.malas], [(3, 'srv-ejemplo')])
        self.assertIn('Ocupa las líneas 3 a 4', revision.leido.malas[0].motivo)
        for d in revision.maquinas:
            self.assertIn('que siguen en otra línea): 1. No se quita nada de ninguna máquina',
                          ' '.join(auditoria.avisos(d)))

    def test_con_la_receta_de_la_guia_para_juntar_servidores(self):
        """La orden de la guía que junta los ficheros de cada servidor en uno, con el de srv-ejemplo cortado a media
        fila y sin el salto de línea del final (una exportación que no acabó): cada fichero sigue en su línea (con tail,
        la cortada se pegaba a la primera del siguiente en una sola línea, y srv-ejemplo2 perdía ese programa sin ningún
        error suyo); la cortada se lleva la siguiente y no se quita nada de ninguna máquina."""
        if not (shutil.which('sh') and shutil.which('awk')):
            self.skipTest('sin sh o awk')
        guia = (Path(__file__).resolve().parent.parent / 'docs' / 'guia' / 'importar-y-exportar.md').read_text('utf-8')
        receta = re.search(r"`(\{ echo 'Máquina;Software;Versión'; [^`]*srv-\*\.csv; \} > auditoria\.csv)`", guia)
        self.assertIsNotNone(receta, 'la orden para juntar los ficheros de cada servidor, en la guía')
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo2;curl;7.88', 'srv-ejemplo2;bash;5.2'), DIA1)
        carpeta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        cabecera = '"Máquina";"Software";"Versión"\r\n'
        (carpeta / 'srv-ejemplo.csv').write_bytes(
            ('\ufeff' + cabecera + '"srv-ejemplo";"bash";"5.2"\r\n"srv-ejemplo";"Notepad++ (64-bit x64').encode())
        (carpeta / 'srv-ejemplo2.csv').write_bytes(
            ('\ufeff' + cabecera + '"srv-ejemplo2";"curl";"7.88"\r\n"srv-ejemplo2";"bash";"5.2"\r\n').encode())
        subprocess.run(['sh', '-c', receta.group(1)], cwd=carpeta, check=True, timeout=30)
        junto = (carpeta / 'auditoria.csv').read_bytes()
        self.assertEqual(len(junto.splitlines()), 5)
        revision, hecho = importa(junto, DIA2)
        self.assertEqual(hecho.quitados, 0)
        self.assertEqual(self.instalados(self.srv2), {('curl', '7.88', AUDITORIA), ('bash', '5.2', AUDITORIA)})
        self.assertEqual((revision.leido.sin_maquina, revision.leido.malas[0].numero), (1, 3))
        # y con el fichero entero, se quita lo que ya no trae
        (carpeta / 'srv-ejemplo.csv').write_bytes((cabecera + '"srv-ejemplo";"bash";"5.2"').encode())
        (carpeta / 'srv-ejemplo2.csv').write_bytes((cabecera + '"srv-ejemplo2";"bash";"5.2"').encode())
        subprocess.run(['sh', '-c', receta.group(1)], cwd=carpeta, check=True, timeout=30)
        revision, hecho = importa((carpeta / 'auditoria.csv').read_bytes(), DIA2)
        self.assertEqual((hecho.quitados, revision.leido.malas_total), (1, 0))
        self.assertEqual(self.instalados(self.srv2), {('bash', '5.2', AUDITORIA)})

    def test_en_un_excel_una_nota_al_lado_no_deja_sin_quitar_a_las_demas(self):
        """Un Excel con la Máquina en la última columna y una nota en la de al lado: es un error de la fila de su
        máquina (no se quita nada de ella), no de una que no se sabe (antes, no se quitaba nada de ninguna)."""
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0', 'srv-ejemplo2;bash;5.2',
                       'srv-ejemplo2;curl;7.88'), DIA1)
        excel = excel_de(('bash', '5.2', 'srv-ejemplo'), ('curl', '7.88', 'srv-ejemplo', 'revisar'),
                         ('bash', '5.2', 'srv-ejemplo2'), cabecera=('Software', 'Versión', 'Máquina'))
        revision, hecho = importa(excel, DIA2, 'auditoria.xlsx')
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('openssl', '3.0', AUDITORIA)})
        self.assertEqual(self.instalados(self.srv2), {('bash', '5.2', AUDITORIA)})
        self.assertEqual((hecho.quitados, revision.leido.sin_maquina), (1, 0))

    def test_maquinas_que_no_estan_o_retiradas(self):
        Maquina.objects.filter(pk=self.srv2.pk).update(estado=EstadoMaquina.RETIRADA)
        revision, hecho = importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo2;bash;5.2', 'srv-nueva;bash;5.2',
                                         'srv-nueva;curl;7.88', 'SRV-EJEMPLO;curl;7.88'))
        self.assertEqual([d.maquina for d in revision.maquinas], [self.srv])
        self.assertEqual([(m.nombre, m.filas, m.primera) for m in revision.no_estan], [('srv-nueva', 2, 4)])
        self.assertEqual([(m.nombre, maquina) for m, maquina in revision.retiradas], [('srv-ejemplo2', self.srv2)])
        self.assertEqual(revision.sin_importar, 3)
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('curl', '7.88', AUDITORIA)})
        self.assertEqual(self.instalados(self.srv2), set())
        # una retirada con otra en uso con su nombre: la que está en uso
        Maquina.objects.create(nombre='SRV-ejemplo2', categoria=self.srv.categoria)
        revision = auditoria.revisa_fichero(io.BytesIO(csv_de('srv-ejemplo2;bash;5.2')), 'a.csv', DIA1)
        self.assertEqual(([d.maquina.nombre for d in revision.maquinas], revision.retiradas), (['SRV-ejemplo2'], []))

    def test_avisa_si_ya_tiene_una_posterior(self):
        importa(csv_de('srv-ejemplo;bash;5.2'), DIA2)
        revision = auditoria.revisa_fichero(io.BytesIO(csv_de('srv-ejemplo;bash;5.1')), 'a.csv', DIA1)
        self.assertEqual(revision.maquinas[0].posterior, DIA2)
        self.assertIn('Ya tiene software de la auditoría del 01/12/2026',
                      ' '.join(auditoria.avisos(revision.maquinas[0])))


class Topes(ConServidores):
    def test_el_tope_de_una_maquina(self):
        with mock.patch.object(software, 'TOPE_AUTOMATICOS', 2):
            revision, hecho = importa(csv_de('srv-ejemplo;a;1', 'srv-ejemplo;b;1', 'srv-ejemplo;c;1'))
        self.assertEqual(len(self.instalados()), 2)
        self.assertEqual(revision.maquinas[0].plan.sin_hueco, 1)
        self.assertIn('las auditorías', ' '.join(auditoria.avisos(revision.maquinas[0])))

    def test_el_tope_de_programas(self):
        importa(csv_de('srv-ejemplo;viejo;1'), DIA1)
        with mock.patch.object(software, 'TOPE_SOFTWARE', 2):
            revision, hecho = importa(csv_de('srv-ejemplo;a;1', 'srv-ejemplo;b;1', 'srv-ejemplo;c;1'), DIA2)
        self.assertEqual(revision.maquinas[0].plan.cortada, 3)
        # se apuntan los primeros y no se quita nada
        self.assertEqual(self.instalados(), {('viejo', '1', AUDITORIA), ('a', '1', AUDITORIA), ('b', '1', AUDITORIA)})


    def test_mas_de_los_que_se_guardan_de_una_maquina(self):
        """De una máquina con más programas de los que se guardan al leer el fichero (max_programas()), la lista está
        cortada: se apuntan los primeros y no se quita nada."""
        importa(csv_de('srv-ejemplo;viejo;1'), DIA1)
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(software_que_no_se_apunta='programa-0')
        with mock.patch.object(software, 'TOPE_SOFTWARE', 2):
            revision, hecho = importa(csv_de(*(f'srv-ejemplo;programa-{n};1' for n in range(6))), DIA2)
            d = revision.maquinas[0]
            self.assertIn('Trae más de 4 programas: se apuntan los 2 primeros y no se quita nada.',
                          ' '.join(auditoria.avisos(d)))
        self.assertEqual((d.leida.sin_guardar, d.plan.cortada, len(d.plan.saltados), hecho.quitados), (2, 5, 1, 0))
        self.assertEqual(self.instalados(), {('viejo', '1', AUDITORIA), ('programa-1', '1', AUDITORIA),
                                             ('programa-2', '1', AUDITORIA)})


class RevisaNoGuarda(ConServidores):
    def test_revisar_no_escribe(self):
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0'), DIA1)
        antes = (Software.objects.count(), SoftwareInstalado.objects.count())
        revision = auditoria.revisa_fichero(io.BytesIO(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;curl;7.88')),
                                            'a.csv', DIA2)
        self.assertEqual((revision.nuevos, revision.a_quitar, revision.al_dia), (1, 1, 1))
        self.assertEqual((revision.catalogo.altas, revision.catalogo.quitados), (1, 1))
        self.assertEqual(auditoria.resumen(revision),
                         'En 1 máquina: se apuntarían 1, se quitarían 1 y se quedan como están 1. En el catálogo de '
                         'software: se darían de alta 1 (altas automáticas) y se quitarían 1 que ya no estarían en '
                         'ninguna máquina.')
        detalle = list(auditoria.detalle(revision))
        self.assertIn(('srv-ejemplo', 'Se apunta', 'curl 7.88', 'Se da de alta en el catálogo'), detalle)
        self.assertIn(('srv-ejemplo', 'Se quita', 'openssl 3.0', 'Ya no está en la auditoría'), detalle)
        self.assertEqual((Software.objects.count(), SoftwareInstalado.objects.count()), antes)

    def test_la_orden_simulando(self):
        salida = io.StringIO()
        ruta = self.fichero(csv_de('srv-ejemplo;bash;5.2', 'srv-nueva;bash;5.2', 'srv-ejemplo;;1'))
        call_command('importa_auditoria', ruta, '--simular', '--fecha', '02/11/2026', stdout=salida)
        texto = salida.getvalue()
        self.assertIn('En 1 máquina: se apuntarían 1', texto)
        self.assertIn('No están en el inventario (1)', texto)
        self.assertIn('Fila 4 (srv-ejemplo): Falta el nombre del software.', texto)
        self.assertIn('Simulado: no se ha guardado nada.', texto)
        self.assertFalse(SoftwareInstalado.objects.exists())
        self.assertFalse(Software.objects.filter(automatico=True).exists())

    def test_la_orden_importa(self):
        ruta = self.fichero(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0', bom=True))
        salida = io.StringIO()
        call_command('importa_auditoria', ruta, '--fecha', '2026-11-02', stdout=salida)
        self.assertIn('Importada la auditoría del 02/11/2026 en 1 máquina: 2 apuntados, 0 quitados y 0 ya estaban.',
                      salida.getvalue())
        self.assertEqual(self.instalacion('bash', '5.2').desde, DIA1)
        self.assertEqual(eventos(self.instalacion('bash', '5.2'))[0]['motivo'], 'Auditoría del 02/11/2026')
        manana = (timezone.localdate() + timedelta(days=1)).strftime('%d/%m/%Y')
        for mal, dice in ((['--fecha', '31/02/2026'], 'no es un día'), (['--fecha', manana], 'aún no ha llegado'),
                          (['--fecha', '01/01/0001'], 'Es de antes de 2000: revisa el año.'),
                          (['--fecha', '0202-12-01'], 'revisa el año')):
            with self.subTest(mal), self.assertRaisesMessage(CommandError, dice):
                call_command('importa_auditoria', ruta, *mal, stdout=io.StringIO())
        with self.assertRaisesMessage(CommandError, 'le falta «Versión»'):
            call_command('importa_auditoria', self.fichero(b'Maquina;Software\n'), stdout=io.StringIO())
        with self.assertRaisesMessage(CommandError, 'Falta el fichero de la auditoría'):
            call_command('importa_auditoria', stdout=io.StringIO())

    def test_la_orden_quita_lo_de_las_auditorias_de_una_maquina(self):
        """--quitar: un servidor que ya no se audita (lo lee el SNMP, que no toca lo de las auditorías) se queda sin lo
        de las auditorías, salvo lo que tiene algo de una persona; lo demás de la máquina y las otras máquinas,
        igual."""
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0', 'srv-ejemplo;nginx;1.22',
                       'srv-ejemplo2;bash;5.2'), DIA1)
        aplica_plan(planifica(self.srv, ['bash 5.3'], timezone.now()))
        SoftwareInstalado.objects.filter(pk=self.instalacion('nginx', '1.22').pk).update(comentarios='La usa la web')
        openssl = self.instalacion('openssl', '3.0')
        salida = io.StringIO()
        call_command('importa_auditoria', '--quitar', 'SRV-EJEMPLO', '--simular', stdout=salida)
        self.assertIn('«srv-ejemplo»: se quitarían 2 del software de las auditorías; 1 no se quita: tienen '
                      'comentarios', salida.getvalue())
        self.assertIn('Catálogo de software: se quitarían 1 que ya no estarían en ninguna máquina.', salida.getvalue())
        self.assertEqual(len(self.instalados()), 4)
        salida = io.StringIO()
        call_command('importa_auditoria', '--quitar', 'srv-ejemplo', stdout=salida)
        self.assertIn('«srv-ejemplo»: quitados 2 del software de las auditorías; 1 no se quita', salida.getvalue())
        self.assertEqual(self.instalados(), {('nginx', '1.22', AUDITORIA), ('bash', '5.3', AUTOMATICO)})
        self.assertEqual(self.instalados(self.srv2), {('bash', '5.2', AUDITORIA)})
        self.assertEqual(eventos(openssl)[0]['motivo'], auditoria.SIN_AUDITORIAS)
        self.assertFalse(Software.objects.filter(nombre='openssl').exists())        # ya en ninguna: del catálogo
        for mal, dice in ((['--quitar', 'srv-nueva'], 'No están en el inventario: «srv-nueva». No se ha quitado nada.'),
                          ([self.fichero(csv_de('srv-ejemplo;bash;5.2')), '--quitar', 'srv-ejemplo'],
                           'O el fichero de una auditoría o --quitar'),
                          # --fecha no se ignoraba en silencio: con --quitar no se usa
                          (['--quitar', 'srv-ejemplo2', '--fecha', '01/12/2026'],
                           '--fecha es el día de la auditoría de un fichero: con --quitar no se usa')):
            with self.subTest(mal), self.assertRaisesMessage(CommandError, dice):
                call_command('importa_auditoria', *mal, stdout=io.StringIO())
        self.assertEqual(self.instalados(self.srv2), {('bash', '5.2', AUDITORIA)})
        # lo del catálogo lo firma la limpieza automática, no quien lanza la orden
        self.assertEqual(eventos(Software(pk=openssl.software_id))[0]['quien'], auditoria.AUTOR_LIMPIEZA)

    def test_la_orden_quita_lo_de_las_auditorias_de_una_retirada(self):
        """Una máquina retirada sigue en el inventario, con su historial: --quitar también le quita lo de las
        auditorías (la auditoría ya no la toca); si hay otra en uso con su nombre, la de uso."""
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo2;bash;5.2', 'srv-ejemplo2;curl;7.88'), DIA1)
        Maquina.objects.filter(pk=self.srv2.pk).update(estado=EstadoMaquina.RETIRADA)
        salida = io.StringIO()
        call_command('importa_auditoria', '--quitar', 'SRV-ejemplo2', stdout=salida)
        self.assertIn('«srv-ejemplo2»: quitados 2 del software de las auditorías.', salida.getvalue())
        self.assertEqual(self.instalados(self.srv2), set())
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA)})
        self.assertFalse(Software.objects.filter(nombre='curl').exists())
        Maquina.objects.filter(pk=self.srv.pk).update(estado=EstadoMaquina.RETIRADA)
        en_uso = Maquina.objects.create(nombre='SRV-EJEMPLO', categoria=self.srv.categoria)
        call_command('importa_auditoria', '--quitar', 'srv-ejemplo', '--simular', stdout=(salida := io.StringIO()))
        self.assertIn('«SRV-EJEMPLO»: se quitarían 0', salida.getvalue())
        self.assertNotEqual(en_uso.pk, self.srv.pk)

    def fichero(self, contenido):
        carpeta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        ruta = os.path.join(carpeta, 'auditoria.csv')
        with open(ruta, 'wb') as f:
            f.write(contenido)
        return ruta


# las peticiones, por http: sin DEBUG (como en el CI) la web mandaría a https (SECURE_SSL_REDIRECT)
@override_settings(SECURE_SSL_REDIRECT=False)
class EnLaWeb(ConServidores):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.admin = get_user_model().objects.create_superuser('admin', '', None)
        call_command('prepara_grupos', stdout=io.StringIO())
        cls.diario = get_user_model().objects.create_user('uso.diario', '', None)
        cls.diario.groups.add(Group.objects.get(name='Uso diario'))
        cls.lectura = get_user_model().objects.create_user('solo.lectura', '', None)
        cls.lectura.groups.add(Group.objects.get(name='Solo lectura'))

    def setUp(self):
        self.client.force_login(self.admin)

    def sube(self, contenido, nombre='auditoria.csv', fecha=DIA1, codigo=302):
        r = self.client.post(reverse('importacion:auditoria'),
                             {'fichero': SimpleUploadedFile(nombre, contenido), 'fecha': fecha.isoformat()})
        self.assertEqual(r.status_code, codigo, getattr(r, 'content', b'')[:2000])
        return r

    def test_subir_revisar_e_importar(self):
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0'), DIA1)
        r = self.client.get(reverse('importacion:auditoria'))
        self.assertContains(r, 'Máquina;Software;Versión')
        self.assertEqual(r.context['formulario']['fecha'].value(), timezone.localdate())
        self.sube(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;curl;7.88', 'srv-ejemplo;Apache Tomcat;9.0.85',
                         'srv-nueva;bash;5.2', 'srv-ejemplo2;;1'), fecha=DIA2)
        i = Importacion.objects.get()
        self.assertEqual((i.entidad, i.modo, i.fecha_auditoria, i.estado),
                         (Importacion.AUDITORIA, Importacion.Modo.REEMPLAZAR, DIA2, Importacion.Estado.COMPROBADA))
        r = self.client.get(i.get_absolute_url())
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'se apuntarían 2, se quitarían 1 y se quedan como están 1')
        self.assertContains(r, 'curl 7.88')                    # se apunta (y se da de alta)
        self.assertContains(r, 'Apache Tomcat 9.0')            # casa con el escrito a mano
        self.assertContains(r, 'openssl 3.0')                  # se quita
        self.assertContains(r, 'srv-nueva')                    # no está
        self.assertContains(r, '<td>6</td>', html=True)        # la fila con errores, por su número
        self.assertEqual(SoftwareInstalado.objects.count(), 2)             # nada guardado aún
        # el enlace del historial (la revisión de siempre) lleva aquí; las demás de las plantillas, no
        self.assertRedirects(self.client.get(reverse('importacion:revision', args=[i.pk])), i.get_absolute_url())
        self.assertEqual(self.client.get(reverse('importacion:errores', args=[i.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('importacion:importar', args=[i.pk])).status_code, 404)
        # el detalle, descargado
        d = self.client.get(reverse('importacion:auditoria_descargar', args=[i.pk]) + '?formato=csv')
        texto = d.content.decode('utf-8-sig')
        self.assertIn('srv-ejemplo;Se quita;openssl 3.0;Ya no está en la auditoría', texto)
        self.assertIn('srv-ejemplo2;Fila 6 con errores', texto)
        # importar
        r = self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': r.context['huella']},
                             follow=True)
        # srv-ejemplo2, con una fila con errores: cuenta, pero no se hace nada en ella
        self.assertContains(r, 'Importada la auditoría del 01/12/2026 en 2 máquinas: 2 apuntados, 1 quitados y 1 ya '
                               'estaban. En el catálogo de software: 1 dados de alta y 1 quitados que ya no estaban en '
                               'ninguna máquina. 2 filas no se han importado (están abajo).')
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('curl', '7.88', AUDITORIA),
                                             ('Apache Tomcat', '9.0', AUDITORIA)})
        i.refresh_from_db()
        self.assertEqual((i.estado, bytes(i.contenido)), (Importacion.Estado.HECHA, b''))
        self.assertEqual(i.resumen, '2 altas · 1 quitada · 1 ya estaba · 2 con errores')
        # el historial: quién, el motivo y el enlace a la importación
        alta = eventos(self.instalacion('curl', '7.88'))[0]
        self.assertEqual((alta['quien'], alta['motivo']), ('admin', 'Auditoría del 01/12/2026'))
        self.assertEqual(alta['importacion'], i.pk)
        # importada: su página y su descarga dicen lo que se hizo
        r = self.client.get(i.get_absolute_url())
        self.assertContains(r, 'srv-nueva')
        d = self.client.get(reverse('importacion:auditoria_descargar', args=[i.pk]) + '?formato=csv')
        self.assertIn('srv-ejemplo;Importada;;2 apuntados, 1 quitados y 1 ya estaban.', d.content.decode('utf-8-sig'))
        # dos veces no
        r = self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': 'x'}, follow=True)
        self.assertContains(r, 'Este fichero ya se importó o se descartó.')

    def test_si_cambia_entretanto_no_guarda_nada(self):
        self.sube(csv_de('srv-ejemplo;bash;5.2'))
        i = Importacion.objects.get()
        huella = self.client.get(i.get_absolute_url()).context['huella']
        bash = Software.objects.create(nombre='bash', version='5.2')
        SoftwareInstalado.objects.create(maquina=self.srv, software=bash)
        r = self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': huella}, follow=True)
        self.assertContains(r, 'El inventario ha cambiado desde que revisaste')
        self.assertEqual(self.instalados(), {('bash', '5.2', A_MANO)})
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.COMPROBADA)

    def test_todo_o_nada(self):
        self.sube(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo2;bash;5.2'))
        i = Importacion.objects.get()
        huella = self.client.get(i.get_absolute_url()).context['huella']
        original = software.aplica_plan
        llamadas = []

        def falla_la_segunda(plan):
            llamadas.append(plan)
            if len(llamadas) == 2:
                raise OperationalError('deadlock detected')
            return original(plan)
        with mock.patch.object(software, 'aplica_plan', falla_la_segunda), \
                self.assertLogs('importacion.vistas_auditoria', 'WARNING'):
            r = self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': huella},
                                 follow=True)
        self.assertContains(r, 'No se ha importado nada: vuelve a intentarlo.')
        self.assertFalse(SoftwareInstalado.objects.exists())
        self.assertFalse(Software.objects.filter(nombre='bash').exists())
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.COMPROBADA)

    def test_otra_importacion_en_marcha(self):
        self.sube(csv_de('srv-ejemplo;bash;5.2'))
        i = Importacion.objects.get()
        with mock.patch.object(proceso, 'bloquea', side_effect=proceso.Ocupada):
            r = self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': ''}, follow=True)
        self.assertContains(r, 'Hay otra importación en marcha')
        self.assertFalse(SoftwareInstalado.objects.exists())

    def test_subidas_que_no_valen(self):
        r = self.sube(csv_de('srv-ejemplo;bash', cabecera='Máquina;Software'), codigo=400)
        self.assertContains(r, 'le falta «Versión»', status_code=400)
        r = self.sube(csv_de('srv-ejemplo;bash;5.2'), fecha=timezone.localdate() + timedelta(days=1), codigo=400)
        self.assertContains(r, 'aún no ha llegado', status_code=400)
        # un año mal escrito: antes, la revisión fallaba siempre (la fecha se salía de lo que cabe al restarle días)
        for fecha in (date(1, 1, 1), date(202, 12, 1), date(1999, 12, 31)):
            with self.subTest(fecha):
                r = self.sube(csv_de('srv-ejemplo;bash;5.2'), fecha=fecha, codigo=400)
                self.assertContains(r, 'Es de antes de 2000: revisa el año.', status_code=400)
        r = self.sube(csv_de('srv-ejemplo;bash;5.2'), nombre='auditoria.txt', codigo=400)
        self.assertContains(r, 'Tiene que ser un CSV o un Excel .xlsx.', status_code=400)
        with mock.patch.object(auditoria, 'MAX_FILAS_WEB', 1):
            r = self.sube(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;curl;7.88'), codigo=400)
        self.assertContains(r, 'importa_auditoria', status_code=400)
        self.assertFalse(Importacion.objects.exists())

    def test_un_excel(self):
        self.sube(excel_de(('srv-ejemplo', 'bash', '5.2')), 'auditoria.xlsx')
        i = Importacion.objects.get()
        r = self.client.get(i.get_absolute_url())
        self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': r.context['huella']})
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA)})

    def test_descartar(self):
        self.sube(csv_de('srv-ejemplo;bash;5.2'))
        i = Importacion.objects.get()
        r = self.client.post(reverse('importacion:descartar', args=[i.pk]))
        self.assertRedirects(r, reverse('importacion:auditoria'))
        i.refresh_from_db()
        self.assertEqual((i.estado, bytes(i.contenido)), (Importacion.Estado.DESCARTADA, b''))

    def test_descartar_mientras_se_importa_no_la_descarta(self):
        """Se importa en la petición, con su fila bloqueada: el descarte que llega a la vez espera y, ya importada, no
        la toca (antes la dejaba «Descartada» con el software ya guardado)."""
        self.sube(csv_de('srv-ejemplo;bash;5.2'))
        i = Importacion.objects.get()
        huella = self.client.get(i.get_absolute_url()).context['huella']

        def se_importa_entretanto(importacion):
            # lo que ve el descarte al acabar de esperar: la importación ya guardada
            auditoria.importa(Importacion.objects.get(pk=importacion.pk), huella)
            return False
        with mock.patch('importacion.vistas.segundo_plano.importando', side_effect=se_importa_entretanto):
            r = self.client.post(reverse('importacion:descartar', args=[i.pk]), follow=True)
        self.assertContains(r, 'Este fichero ya se importó o se descartó.')
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.HECHA)
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA)})
        # y el de una ya descartada, tampoco
        i = Importacion.objects.create(fichero='otra.csv', contenido=b'x', usuario=self.admin,
                                       entidad=Importacion.AUDITORIA, modo=Importacion.Modo.REEMPLAZAR,
                                       fecha_auditoria=DIA1)
        self.assertTrue(i.descarta())
        self.assertFalse(Importacion.objects.get(pk=i.pk).descarta())

    def test_descargar_con_un_nombre_que_no_cabe_en_una_hoja(self):
        """El nombre de la hoja sale del fichero subido: lo que Excel no admite en él ([]:*?/\\) se quita."""
        self.sube(csv_de('srv-ejemplo;bash;5.2'), nombre="'servidores [dic]: *?.csv")
        i = Importacion.objects.get()
        d = self.client.get(reverse('importacion:auditoria_descargar', args=[i.pk]))
        self.assertEqual(d.status_code, 200)
        self.assertEqual(load_workbook(io.BytesIO(d.content)).sheetnames, ["Auditoria 'servidores dic"])
        self.assertEqual(descargas.titulo_de_hoja("'Hoja [1]/2'"), 'Hoja 1 2')
        self.assertEqual(descargas.titulo_de_hoja('x' * 40), 'x' * 31)
        self.assertEqual(descargas.titulo_de_hoja('[]\x07'), 'Hoja')

    def test_el_fichero_se_lee_una_sola_vez(self):
        """Se lee al subirlo y se guarda lo leído (no el fichero): la revisión, su descarga y la importación no lo leen
        otra vez (uno hecho para hacer daño costaría cada vez), y se importa lo mismo que se revisó."""
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0'), DIA1)
        fichero = csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;curl;7.88', 'srv-nueva;bash;5.2', 'srv-ejemplo2;;1')
        self.sube(fichero, fecha=DIA2)
        i = Importacion.objects.get()
        guardado = bytes(i.contenido)
        self.assertTrue(guardado.startswith(auditoria.GUARDADO))
        self.assertNotIn(b'srv-ejemplo;curl', guardado)
        leido = auditoria.carga(guardado)
        self.assertEqual((leido.filas, leido.malas_total, [m.numero for m in leido.malas], sorted(leido.maquinas)),
                         (4, 1, [5], ['srv-ejemplo', 'srv-ejemplo2', 'srv-nueva']))
        self.assertEqual([str(p) for p in leido.maquinas['srv-ejemplo'].programas], ['bash 5.2', 'curl 7.88'])
        with mock.patch.object(auditoria, '_lee', side_effect=AssertionError('se lee otra vez')):
            r = self.client.get(i.get_absolute_url())
            self.assertContains(r, 'se apuntarían 1, se quitarían 1 y se quedan como están 1')
            d = self.client.get(reverse('importacion:auditoria_descargar', args=[i.pk]) + '?formato=csv')
            self.assertIn('srv-ejemplo;Se quita;openssl 3.0;Ya no está en la auditoría', d.content.decode('utf-8-sig'))
            importar = reverse('importacion:auditoria_importar', args=[i.pk])
            r = self.client.post(importar, {'huella': r.context['huella']}, follow=True)
        self.assertContains(r, 'Importada la auditoría del 01/12/2026')
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA), ('curl', '7.88', AUDITORIA)})

    def test_lo_guardado_que_no_se_puede_leer(self):
        self.sube(csv_de('srv-ejemplo;bash;5.2'))
        i = Importacion.objects.get()
        Importacion.objects.filter(pk=i.pk).update(contenido=csv_de('srv-ejemplo;bash;5.2'))
        r = self.client.get(i.get_absolute_url())
        self.assertContains(r, auditoria.NO_SE_LEE)
        r = self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': ''}, follow=True)
        self.assertContains(r, auditoria.NO_SE_LEE)
        self.assertFalse(SoftwareInstalado.objects.exists())
        for roto in (auditoria.GUARDADO + b'no es zlib', auditoria.GUARDADO + zlib.compress(b'[1]')):
            with self.subTest(roto), self.assertRaisesMessage(lectura.FicheroInvalido, auditoria.NO_SE_LEE):
                auditoria.carga(roto)

    def test_la_limpieza_del_catalogo_no_la_firma_quien_importa(self):
        """Lo que se queda huérfano en el catálogo al acabar lo quita la limpieza automática, como la lectura SNMP al
        acabar una ronda: «Uso diario» no puede quitar nada del catálogo, y lo huérfano puede venir de cualquier
        máquina. Lo de las máquinas sí lo firma quien importa."""
        importa(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;openssl;3.0'), DIA1)
        openssl = self.instalacion('openssl', '3.0')
        self.client.force_login(self.diario)
        self.assertFalse(self.diario.has_perm('aplicaciones.delete_software'))
        self.sube(csv_de('srv-ejemplo;bash;5.2'), fecha=DIA2)
        i = Importacion.objects.get()
        r = self.client.get(i.get_absolute_url())
        self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': r.context['huella']})
        self.assertFalse(Software.objects.filter(nombre='openssl').exists())
        de_la_maquina = eventos(openssl)[0]
        self.assertEqual((de_la_maquina['accion'], de_la_maquina['quien'], de_la_maquina['motivo']),
                         ('Baja', 'uso.diario', 'Auditoría del 01/12/2026'))
        del_catalogo = eventos(Software(pk=openssl.software_id))[0]
        self.assertEqual((del_catalogo['accion'], del_catalogo['quien'], del_catalogo['motivo'],
                          del_catalogo['importacion']),
                         ('Baja', auditoria.AUTOR_LIMPIEZA, 'Auditoría del 01/12/2026', i.pk))
        # y el alta de bash en la máquina, de antes, sigue firmada como estaba
        self.assertEqual(eventos(self.instalacion('bash', '5.2'))[-1]['quien'], 'Sistema')

    def test_quien_puede(self):
        url = reverse('importacion:auditoria')
        self.client.force_login(self.lectura)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertNotContains(self.client.get(reverse('inicio')), url)
        # «Uso diario» puede (apunta y quita software instalado), pero no dar de alta en el catálogo
        self.client.force_login(self.diario)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertContains(self.client.get(reverse('inicio')), url)
        Software.objects.create(nombre='bash', version='5.2')
        self.sube(csv_de('srv-ejemplo;bash;5.2', 'srv-ejemplo;curl;7.88'))
        i = Importacion.objects.get()
        r = self.client.get(i.get_absolute_url())
        self.assertTrue(r.context['sin_permiso'])
        self.assertContains(r, auditoria.SIN_ALTAS)
        r = self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': r.context['huella']},
                             follow=True)
        self.assertContains(r, auditoria.SIN_ALTAS)
        self.assertFalse(SoftwareInstalado.objects.exists())
        # sin nada que dar de alta, sí
        self.sube(csv_de('srv-ejemplo;bash;5.2'))
        i = Importacion.objects.latest('pk')
        r = self.client.get(i.get_absolute_url())
        self.assertFalse(r.context['sin_permiso'])
        self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': r.context['huella']})
        self.assertEqual(self.instalados(), {('bash', '5.2', AUDITORIA)})
        # y solo ve las suyas
        otra = Importacion.objects.create(fichero='otra.csv', contenido=csv_de('srv-ejemplo;bash;5.2'),
                                          usuario=self.admin, entidad=Importacion.AUDITORIA,
                                          modo=Importacion.Modo.REEMPLAZAR, fecha_auditoria=DIA1)
        self.assertEqual(self.client.get(otra.get_absolute_url()).status_code, 404)

    def test_en_la_lista_de_importaciones(self):
        importa(csv_de('srv-ejemplo;bash;5.2'), DIA1)
        self.sube(csv_de('srv-ejemplo;curl;7.88'), fecha=DIA2)
        i = Importacion.objects.get()
        r = self.client.get(i.get_absolute_url())
        self.client.post(reverse('importacion:auditoria_importar', args=[i.pk]), {'huella': r.context['huella']})
        r = self.client.get(reverse('importacion:lista'))
        self.assertContains(r, 'Software de la auditoría')
        self.assertContains(r, '1 alta · 1 quitada')
        r = self.client.get(reverse('importacion:inicio'))
        self.assertContains(r, reverse('importacion:auditoria'))


class Momento(TestCase):
    def test_a_las_doce_tambien_al_cambiar_la_hora(self):
        for dia in (date(2026, 3, 29), date(2026, 10, 25)):
            with self.subTest(dia):
                m = timezone.localtime(auditoria.momento(dia))
                self.assertEqual((m.date(), m.time()), (dia, time(12)))
        self.assertEqual(auditoria.motivo(date(2026, 1, 5)), 'Auditoría del 05/01/2026')
        self.assertIsInstance(auditoria.momento(DIA1), datetime)
