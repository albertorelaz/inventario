"""
Pruebas de la importación desde Excel:
- las plantillas: cada una cuadra con su modelo y con su opción del menú, y el Excel que se descarga tiene sus
  hojas, cabeceras, listas desplegables y ayudas;
- la lectura de cada formato de celda;
- la comprobación y la importación de Excel subidos (nuevas, ya están, errores, todo con datos inventados).
Con INVENTARIO_GUARDAR_PLANTILLAS=<carpeta>, además deja los Excel en esa carpeta para revisarlos a mano (el pipeline
los publica como "artefacto" de la ejecución).
"""
import io
import os
import re
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock, skipUnless
from urllib.parse import parse_qsl

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import FieldDoesNotExist
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from licencias.models import Licencia
from maquinas.models import MAC, CategoriaMaquina, Fabricante, Maquina
from nucleo.ficha import url_de
from nucleo.historial import eventos
from nucleo.menu import secciones
from nucleo.models import Ajustes, Etiqueta
from nucleo.pruebas import PruebaWeb
from perifericos.models import Periferico
from personas.models import Contacto
from red.models import DireccionIP, Segmento
from ubicaciones.models import Sede, Ubicacion

from . import excel, lectura, proceso, segundo_plano, valores
from .models import Importacion
from .lectura import por_hoja
from .plantillas import PLANTILLAS, POR_CLAVE, por_clave, todas
from .valores import clave
from .vistas import TIPO_XLSX

# datos que no son un campo del modelo: al importar van a otra tabla (la MAC y la IP, a la máquina...)
EXTRAS = {
    'maquinas.Maquina': {'ip', 'vrf_ip', 'usuario', 'fabricante', 'acceso'},
    'perifericos.Periferico': {'fabricante', 'sede'},    # la sede no se guarda: dónde buscar su ubicación
    'red.DireccionIP': {'maquina', 'principal'},
    'red.PuertoAbierto': {'vrf'},                   # el de su IP
    'aplicaciones.SoftwareInstalado': {'version'},
    'licencias.AsignacionLicencia': {'licencia_contrato'},
    'licencias.Licencia': {'asignada_a_personas', 'asignada_a_maquinas'},
    'descubrimiento.EquipoDescubierto': {'vrf'},     # el de su IP
}
# las que pueden no llevar nada obligatorio: un periférico, como en la web; un resultado de escaneo lleva la IP o la MAC
SIN_OBLIGATORIAS = {'perifericos.Periferico', 'descubrimiento.EquipoDescubierto'}
FILTRO_A_FIJO = {'tipo': 'tipo', 'categoria_nombre': 'categoria'}


def opcion_del_menu(p):
    """(nombre de la URL, filtros) de la opción del menú de una plantilla, o None."""
    for seccion, _, opciones in secciones():
        if seccion == p.seccion:
            for texto, nombre, filtros, *_ in opciones:
                if texto == p.menu:
                    return nombre, dict(parse_qsl(filtros))
    return None


class Definiciones(TestCase):
    def test_claves_y_hojas(self):
        lista = todas()
        claves, hojas = [p.clave for p in lista], [p.hoja for p in lista]
        self.assertEqual((len(set(claves)), len(set(hojas))), (len(lista), len(lista)))
        # las de máquinas, en una sola hoja; las de antes, una por categoría, se siguen leyendo con la suya
        maquinas, = [p for p in lista if p.modelo == 'maquinas.Maquina']
        self.assertEqual((maquinas.hoja, maquinas.antes), ('Máquinas', ('Máquinas sin categoría',)))
        self.assertEqual(sorted(h.fijos['categoria'] for h in maquinas.antiguas),
                         sorted(CategoriaMaquina.objects.values_list('nombre', flat=True)))
        for p in lista:
            with self.subTest(p.hoja):
                self.assertLessEqual(len(p.hoja), 31)                       # límite de Excel
                self.assertIsNone(re.search(r'[\[\]:*?/\\]', p.hoja))      # caracteres que Excel no admite
                self.assertRegex(p.clave, r'^[a-z0-9-]+$')
                self.assertNotIn(p.hoja, ('Léeme', 'Listas'))

    def test_columnas_de_su_modelo(self):
        for p in PLANTILLAS:
            modelo = apps.get_model(p.modelo)
            campos, titulos = [c.campo for c in p.columnas], [c.titulo for c in p.columnas]
            with self.subTest(p.hoja):
                self.assertEqual(len(set(campos)), len(campos))
                self.assertEqual(len(set(titulos)), len(titulos))
                self.assertTrue(p.obligatorias or p.modelo in SIN_OBLIGATORIAS)
                for campo in set(campos) - EXTRAS.get(p.modelo, set()):
                    try:
                        modelo._meta.get_field(campo)
                    except FieldDoesNotExist:
                        self.fail(f'{p.hoja}: {modelo.__name__} no tiene el campo «{campo}»')

    def test_como_su_opcion_del_menu(self):
        """Cada plantilla con opción en el menú pone sola lo mismo que filtra esa opción (rol, clúster...). Las que
        ponen algo solas (máquinas, periféricos) tienen que tener su opción; las demás pueden no tenerla (las IPs)."""
        for p in todas():
            with self.subTest(p.hoja):
                if not p.menu:
                    self.assertEqual(p.fijos, {})
                    self.assertIn(p.seccion, [s for s, _, _ in secciones()])
                    continue
                opcion = opcion_del_menu(p)
                self.assertIsNotNone(opcion, f'no hay opción «{p.menu}» en la sección «{p.seccion}» del menú')
                nombre, filtros = opcion
                self.assertEqual(reverse(nombre), url_de(apps.get_model(p.modelo), 'lista'))
                filtrado = {FILTRO_A_FIJO.get(k, k): v for k, v in filtros.items()}
                for clave, valor in filtrado.items():
                    self.assertEqual(p.fijos.get(clave), valor)
                # nada más que el menú no filtre
                self.assertEqual({k: v for k, v in p.fijos.items() if k not in filtrado and k != 'tipo'}, {})

    def test_lo_que_se_pone_solo(self):
        self.assertEqual(por_hoja(todas())[clave('VDI')].pone_sola, 'categoría VDI')     # la hoja de antes «VDI»
        self.assertEqual(por_clave('maquinas').pone_sola, '')
        # los periféricos, en una sola hoja con su tipo en una columna; la de antes «Monitores» pone el suyo
        self.assertEqual(POR_CLAVE['perifericos'].pone_sola, '')
        self.assertEqual(por_hoja(todas())['monitores'].pone_sola, 'Monitor')
        self.assertEqual(POR_CLAVE['personas'].pone_sola, '')

    def test_hojas_de_antes_de_cada_categoria(self):
        # una categoría nueva tiene su hoja de antes; si se llama como otra hoja, lleva «(máquinas)»
        CategoriaMaquina.objects.create(nombre='Quiosco', tipo='usuario')
        CategoriaMaquina.objects.create(nombre='Licencias', tipo='dispositivo')
        hojas = {h.fijos['categoria']: h.nombre for h in por_clave('maquinas').antiguas}
        self.assertEqual((hojas['Quiosco'], hojas['Licencias']), ('Quiosco', 'Licencias (máquinas)'))


class Descargas(PruebaWeb):
    def descarga(self, url):
        r = self.abre(url)
        self.assertEqual(r['Content-Type'], TIPO_XLSX)
        return r, load_workbook(io.BytesIO(r.content))

    def test_pagina(self):
        r = self.abre(reverse('importacion:inicio'))
        for p in todas():
            self.assertContains(r, reverse('importacion:plantilla', args=[p.clave]))
        self.assertContains(r, 'Pulgadas')                     # las columnas de cada plantilla, en la página
        self.assertEqual(r.context['menu_url_activa'], reverse('importacion:inicio'))

    def test_una_plantilla(self):
        p = por_clave('maquinas')
        r, wb = self.descarga(reverse('importacion:plantilla', args=['maquinas']))
        self.assertEqual(r['Content-Disposition'], 'attachment; filename="plantilla_maquinas.xlsx"')
        self.assertEqual(wb.sheetnames, ['Léeme', 'Máquinas', 'Listas'])
        self.assertEqual(wb['Listas'].sheet_state, 'hidden')
        self.assertEqual(wb.active.title, 'Máquinas')            # se abre por la hoja que hay que rellenar
        hoja = wb['Máquinas']
        self.assertEqual([c.value for c in hoja[1]], [c.titulo + (' *' if c.obligatoria else '') for c in p.en_fichero])
        self.assertEqual(hoja['A1'].value, 'ID')                  # la primera, la que pone la exportación
        self.assertIn('Ejemplo: OFICINAPC042', hoja['B1'].comment.text)
        self.assertEqual(hoja.freeze_panes, 'A2')
        validaciones = {str(v.sqref): v for v in hoja.data_validations.dataValidation}
        letra = {c.campo: get_column_letter(n) for n, c in enumerate(p.en_fichero, start=1)}
        nombre, estado, alojada = (validaciones[f'{letra[c]}2:{letra[c]}1001'] for c in ('nombre', 'estado', 'host'))
        self.assertIsNone(nombre.type)                            # sin lista: solo el mensaje de ayuda
        self.assertIn('Obligatoria.', nombre.prompt)
        self.assertEqual((estado.type, estado.errorStyle), ('list', 'stop'))         # Estado: solo los de la lista
        self.assertTrue(estado.formula1.startswith('Listas!'))
        self.assertEqual((alojada.type, alojada.errorStyle), ('list', 'warning'))    # Alojada en: admite otros

    def test_todas_en_un_excel(self):
        r, wb = self.descarga(reverse('importacion:plantillas'))
        self.assertEqual(r['Content-Disposition'], 'attachment; filename="plantillas_inventario.xlsx"')
        # en el orden en que se importan (la plantilla global: tests_global.PlantillaGlobal)
        from .reglas import orden
        self.assertEqual(wb.sheetnames, ['Léeme', *[por_clave(c).hoja for c in orden()], 'Listas'])
        self.assertEqual(wb.active.title, 'Léeme')
        texto = '\n'.join(str(c.value) for fila in wb['Léeme'].iter_rows() for c in fila if c.value)
        for p in todas():
            self.assertIn(f'Hoja «{p.hoja}»', texto)
        # todos los periféricos en una hoja, con su tipo en una columna
        self.assertIn('Tipo *', [c.value for c in wb['Periféricos'][1]])
        self.assertNotIn('Monitores', wb.sheetnames)
        caducidad = next(c.column_letter for c in wb['Licencias'][1] if c.value == 'Caducidad')
        self.assertEqual(wb['Licencias'][f'{caducidad}2'].number_format, 'DD/MM/YYYY')

    def test_listas_con_lo_que_hay_en_el_inventario(self):
        _, wb = self.descarga(reverse('importacion:plantilla', args=['maquinas']))
        valores = {c.value for fila in wb['Listas'].iter_rows(min_row=2) for c in fila if c.value}
        for valor in ('CPD', 'esxi01', self.d.dell.nombre, self.d.lenovo.nombre, 'VMware Pruebas',
                      'Unidad de Pruebas', 'Activa', 'Sí'):
            self.assertIn(valor, valores)
        self.assertNotIn('Conflicto de IP', valores)            # ese estado lo pone el escáner
        self.assertNotIn('Gestión', valores)                    # las VRF, solo con «Usa VRF» (Ajustes)
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        _, wb = self.descarga(reverse('importacion:plantilla', args=['segmentos']))
        self.assertIn('Gestión', {c.value for fila in wb['Listas'].iter_rows(min_row=2) for c in fila if c.value})

    def test_cada_lista_existe(self):
        for vrf in (False, True):
            Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': vrf})
            nombres = set(excel.listas(todas()))
            for p in todas():
                for c in p.en_fichero:
                    if c.lista:
                        self.assertIn(c.lista, nombres, f'{p.hoja} · {c.titulo}')

    def test_un_nombre_con_igual_no_es_una_formula(self):
        raro = '=HYPERLINK("https://example.org","x")'
        Fabricante.objects.create(nombre=raro)
        _, wb = self.descarga(reverse('importacion:plantilla', args=['perifericos']))
        celdas = [c for fila in wb['Listas'].iter_rows() for c in fila if c.value == raro]
        self.assertEqual([c.data_type for c in celdas], ['s'])

    def test_ubicaciones_repetidas_llevan_la_sede(self):
        otra = Sede.objects.create(nombre='Otra sede')
        Ubicacion.objects.create(sede=otra, nombre='CPD')
        self.assertEqual(excel.ubicaciones(), ['Otra sede · CPD', 'Sede central · CPD'])
        # por su ruta: la que solo se repite en el nombre de su último nivel no lleva la sede
        Ubicacion.objects.create(sede=otra, nombre='Rack 1', padre=Ubicacion.objects.get(sede=otra))
        Ubicacion.objects.create(sede=self.d.sede, nombre='Rack 1', padre=self.d.cpd)
        Ubicacion.objects.create(sede=otra, nombre='rack 1')
        self.assertEqual(excel.ubicaciones(), ['Otra sede · CPD', 'Otra sede · CPD / Rack 1', 'rack 1',
                                               'Sede central · CPD', 'Sede central · CPD / Rack 1'])

    def test_no_existe(self):
        self.abre(reverse('importacion:plantilla', args=['inventada']), 404)

    def test_quien_puede_dar_de_alta_alguna_tabla(self):
        # «Solo lectura» no da de alta nada: ni la página ni el menú
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.abre(reverse('importacion:inicio'), 403)
        self.abre(reverse('importacion:plantillas'), 403)
        menu = [e['texto'] for s in self.abre('/').context['menu'] for e in s['entradas']]
        self.assertNotIn('Importar CSV o Excel', menu)
        # «Uso diario» da de alta máquinas (sin la marca «Es staff»)
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.abre(reverse('importacion:inicio'))
        self.abre(reverse('importacion:plantillas'))
        menu = [e['texto'] for s in self.abre('/').context['menu'] for e in s['entradas']]
        self.assertIn('Importar CSV o Excel', menu)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('importacion:inicio')).status_code, 302)


@skipUnless(os.environ.get('INVENTARIO_GUARDAR_PLANTILLAS'), 'solo en el pipeline: deja los Excel para revisarlos')
class GuardarParaRevisar(PruebaWeb):
    def test_guardar(self):
        carpeta = Path(os.environ['INVENTARIO_GUARDAR_PLANTILLAS'])
        carpeta.mkdir(parents=True, exist_ok=True)
        (carpeta / excel.nombre_fichero(list(PLANTILLAS))).write_bytes(excel.libro(list(PLANTILLAS)))
        for p in PLANTILLAS:
            (carpeta / excel.nombre_fichero([p])).write_bytes(excel.libro([p]))
        self.assertEqual(len(list(carpeta.glob('*.xlsx'))), len(PLANTILLAS) + 1)


# ================================================================================================ importar
def excel_con(hojas):
    """Un .xlsx en memoria: {hoja: [cabeceras, fila, fila...]}."""
    wb = Workbook()
    wb.remove(wb.active)
    for nombre, filas in hojas.items():
        ws = wb.create_sheet(nombre)
        for fila in filas:
            ws.append(list(fila))
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def sin_las_malas(hojas, analisis):
    """Las hojas sin sus filas con errores: un Excel de varias hojas es todo o nada, así que para importar las buenas
    se vuelve a subir sin ellas."""
    malas = {(h.titulo, f.numero) for h in analisis.hojas for f in h.filas if f.estado == 'error'}
    return {t: [f for n, f in enumerate(filas, start=1) if (t, n) not in malas] for t, filas in hojas.items()}


class Valores(SimpleTestCase):
    # el separador decimal de Ajustes, la coma (con el punto: nucleo/tests_ajustes_formato.py)
    @mock.patch('importacion.valores.separador_decimal', return_value=',')
    def test_texto_y_numeros(self, _separador):
        self.assertEqual(valores.clave(' Nº de  Serie *'), 'no de serie *')
        self.assertEqual(valores.texto(1234.0), '1234')
        self.assertEqual(valores.texto('  hola '), 'hola')
        self.assertEqual((valores.entero('16'), valores.entero(16.0), valores.entero(None)), (16, 16, None))
        for malo in ('mucho', 1.5, -1, True):
            with self.subTest(malo=malo), self.assertRaises(valores.Invalido):
                valores.entero(malo)
        self.assertEqual(valores.decimal('1.250,50'), Decimal('1250.50'))
        # el punto de los miles, como se escribe en España; un punto con una o dos cifras detrás es de decimales
        self.assertEqual((valores.decimal('1.250'), valores.decimal('12.500.000')), (Decimal('1250'), Decimal('12500000')))
        self.assertEqual((valores.decimal('0.250'), valores.decimal('1.5')), (Decimal('0.250'), Decimal('1.5')))
        with self.assertRaisesMessage(valores.Invalido, 'demasiado largo'):
            valores.entero('9' * 5000)                  # Python no convierte números de más de 4300 cifras
        self.assertEqual(valores.decimal('23,8'), Decimal('23.8'))
        self.assertEqual(valores.decimal(24), Decimal('24'))
        for malo in ('abc', 'NaN', '-3'):
            with self.subTest(malo=malo), self.assertRaises(valores.Invalido):
                valores.decimal(malo)

    def test_fechas(self):
        self.assertEqual(valores.fecha(datetime(2026, 12, 31, 10, 0)), date(2026, 12, 31))
        for valor in ('31/12/2026', '31-12-2026', '2026-12-31', date(2026, 12, 31)):
            self.assertEqual(valores.fecha(valor), date(2026, 12, 31))
        self.assertEqual(valores.fecha(45000), date(2023, 3, 15))       # una fecha de Excel sin formato de fecha
        for malo in ('31/02/2027', 'mañana'):
            with self.subTest(malo=malo), self.assertRaises(valores.Invalido):
                valores.fecha(malo)

    def test_si_no_opciones_y_listas(self):
        for si in ('Sí', 'si', 'X', 1, True):
            self.assertTrue(valores.si_no(si))
        for no in ('No', '', None, 0):
            self.assertFalse(valores.si_no(no))
        with self.assertRaises(valores.Invalido):
            valores.si_no('quizá')
        opciones = [('fisica', 'Equipo físico'), ('virtual', 'Máquina virtual')]
        self.assertEqual(valores.opcion('Física', opciones), 'fisica')            # por su valor, sin tildes
        self.assertEqual(valores.opcion('máquina VIRTUAL', opciones), 'virtual')  # por su texto
        self.assertEqual(valores.opcion('', opciones, 'fisica'), 'fisica')
        with self.assertRaisesMessage(valores.Invalido, 'no es ninguno de estos: Equipo físico, Máquina virtual'):
            valores.opcion('Tablet', opciones)
        self.assertEqual(valores.nombres('a, b; A\nc,,'), ['a', 'b', 'c'])
        self.assertEqual(valores.puertos('22, 443'), [22, 443])
        with self.assertRaises(valores.Invalido):
            valores.puertos('22, 70000')
        self.assertEqual(valores.mac('02-AA-BB-CC-DD-01'), '02:aa:bb:cc:dd:01')
        self.assertEqual(str(valores.ip(' 10.20.0.5 ')), '10.20.0.5/32')
        for funcion, malo in ((valores.mac, 'xx'), (valores.ip, '10.20.300.1')):
            with self.subTest(malo=malo), self.assertRaises(valores.Invalido):
                funcion(malo)


class Importar(PruebaWeb):
    PC = ['Nombre *', 'Estado', 'Usuario', 'Fabricante', 'Modelo', 'Nº de serie', 'Nº de inventario', 'Sistema operativo',
          'RAM (GB)', 'Disco (GB)', 'Ubicación', 'MAC', 'IP', 'Etiquetas', 'Comentarios']

    def sube(self, contenido, nombre='prueba.xlsx'):
        return self.client.post(reverse('importacion:subir'),
                                {'fichero': SimpleUploadedFile(nombre, contenido, content_type=TIPO_XLSX)})

    def comprueba(self, hojas):
        """Sube un Excel con esas hojas y devuelve (importación, comprobación)."""
        r = self.sube(excel_con(hojas))
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        self.assertEqual(r['Location'], importacion.get_absolute_url())
        return importacion, self.abre(r['Location']).context['analisis']

    def filas(self, analisis, hoja):
        return next(h for h in analisis.hojas if h.titulo == hoja).filas

    def huella(self, importacion):
        """La huella de la revisión, como la manda el botón Importar de la página."""
        return self.abre(importacion.get_absolute_url()).context['huella']

    def importa(self, importacion):
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': self.huella(importacion)})
        self.assertRedirects(r, importacion.get_absolute_url())
        segundo_plano.atiende_pendientes()      # lo que se importa en la cola (Fusionar un libro, lo grande)
        importacion.refresh_from_db()
        return importacion.resultado

    def assertMensaje(self, fila, texto):
        mensajes = fila.errores + fila.avisos
        self.assertTrue(any(texto in m for m in mensajes), f'«{texto}» no está en {mensajes}')

    def test_maquinas(self):
        importacion, analisis = self.comprueba({'Sobremesa': [
            self.PC,
            ['PC-NUEVO-01', '', 'lucia.pruebas', 'HP', 'EliteDesk 800', 'SN-NUEVO-1', 'INV-9001', 'debian gnu/linux 13',
             16, 512,
             'CPD', '02-00-00-00-99-01', '10.20.0.90', 'Informática', 'Comprado en 2026'],
            ['oficinapc042'] + [''] * 14,                                       # ya está: el mismo nombre
            ['PC-OTRO'] + [''] * 10 + ['02:AA:BB:CC:DD:01', '', '', ''],        # la MAC es de otra: error
            ['PC-MALO', 'Rota', 'nadie.nunca', self.d.dell.nombre, '', '', '', '', 'mucha', '', 'Sótano', 'xx',
             '10.20.0.171', 'NoExiste', ''],
            ['PC-NUEVO-01'] + [''] * 14,                                        # repetida en el fichero
        ]})
        nueva, mismo_nombre, misma_mac, mala, repetida = self.filas(analisis, 'Sobremesa')
        self.assertEqual([f.estado for f in (nueva, mismo_nombre, misma_mac, mala, repetida)],
                         ['nueva', 'existe', 'error', 'error', 'error'])
        self.assertEqual(nueva.avisos, ['Se creará el modelo «HP EliteDesk 800» (y el fabricante «HP»).'])
        self.assertEqual((mismo_nombre.existente, mismo_nombre.por), (self.d.pc, 'el mismo nombre'))
        # la MAC no dice qué máquina es: la de otra es un error
        self.assertMensaje(misma_mac, 'MACs: la MAC 02:AA:BB:CC:DD:01 ya es de OFICINAPC042')
        # el responsable y la ubicación, solo su columna: sus mensajes son de quien busca personas y rutas
        for texto in ('Estado: «Rota» no es ninguno de estos', 'Responsable: ',
                      'Memoria (GB): «mucha» no es un número', 'Ubicación: ',
                      'MACs: «xx» no es una MAC', 'IP principal: la IP 10.20.0.171 ya es de OFICINAPC042',
                      'Etiquetas: no existe la etiqueta «NoExiste»', f'«{self.d.dell}» sin modelo'):
            self.assertMensaje(mala, texto)
        self.assertEqual(repetida.errores,
                         ['Repetida en el fichero: la máquina «PC-NUEVO-01» ya está en la hoja «Sobremesa», fila 2.'])
        self.assertEqual((analisis.nuevas, analisis.existentes, analisis.errores), (1, 1, 3))
        self.assertFalse(Maquina.objects.filter(nombre='PC-NUEVO-01').exists())      # comprobar no guarda nada

        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['existentes'], resultado['errores']), (1, 1, 3))
        m = Maquina.objects.get(nombre='PC-NUEVO-01')
        self.assertEqual((m.tipo, m.categoria.nombre, m.estado, m.memoria_mb, m.disco_mb),
                         ('fisica', 'Sobremesa', 'activa', 16 * 1024, 512 * 1024))
        self.assertEqual((m.modelo.fabricante.nombre, m.modelo.nombre), ('HP', 'EliteDesk 800'))
        self.assertEqual(m.sistema_operativo, self.d.debian)                    # por uno de sus textos
        self.assertEqual((m.ubicacion, m.sede), (self.d.cpd, self.d.sede))      # la sede sale de la ubicación
        self.assertEqual(list(m.etiquetas.all()), [self.d.etiqueta])
        self.assertEqual([x.direccion for x in m.macs.all()], ['02:00:00:00:99:01'])
        self.assertEqual((str(m.ip_principal.direccion), m.ip_principal.maquina), ('10.20.0.90/23', m))
        # su «Usuario» (el título de antes), su responsable
        self.assertEqual(m.responsable, self.d.lucia)
        cambio = eventos(m)[0]
        self.assertEqual((cambio['motivo'], cambio['quien']), ('Importación (prueba.xlsx)', 'Admin'))
        self.assertContains(self.abre(importacion.get_absolute_url()), m.get_absolute_url())
        # una segunda vez no importa nada
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), follow=True)
        self.assertContains(r, 'Este fichero ya se importó o se descartó.')
        self.assertEqual(Maquina.objects.filter(nombre='PC-NUEVO-01').count(), 1)

    def test_un_usuario_nuevo_y_su_pc_en_el_mismo_fichero(self):
        importacion, analisis = self.comprueba(hojas := {
            'Sobremesa': [['Nombre *', 'Usuario'], ['PC-DE-NUEVA', 'nueva.persona']],
            'Personas': [['Nombre *', 'Login', 'Correo', 'Grupos'],
                         ['Nueva Persona', 'Nueva.Persona', 'nueva@example.org', 'Unidad de Pruebas'],
                         ['Otra', 'lucia.pruebas', '', ''],
                         ['Sin login', '', '', 'Departamento X']],
        })
        self.assertEqual([h.titulo for h in analisis.hojas], ['Personas', 'Sobremesa'])   # primero las personas
        nueva, ya, mala = self.filas(analisis, 'Personas')
        self.assertEqual([nueva.estado, ya.estado, mala.estado], ['nueva', 'existe', 'error'])
        # el login no es obligatorio (personas/tests_plantilla.py): sin él ni código ni correo, se avisa
        self.assertMensaje(mala, 'Grupos: no hay ningún grupo de personas «Departamento X»')
        self.assertEqual(self.filas(analisis, 'Sobremesa')[0].estado, 'nueva')
        self.importa(self.comprueba(sin_las_malas(hojas, analisis))[0])
        persona = Contacto.objects.get(login='nueva.persona')
        self.assertEqual(list(persona.grupos.all()), [self.d.grupo])
        self.assertEqual(Maquina.objects.get(nombre='PC-DE-NUEVA').responsable, persona)

    def test_vdi(self):
        importacion, analisis = self.comprueba({'VDI': [
            ['Nombre *', 'Usuario', 'Alojada en', 'Clúster', 'vCPU', 'Memoria (MB)'],
            ['VDI-NUEVA', 'lucia.pruebas', 'esxi01', 'VMware Pruebas', '2', 4096],
            ['VDI-MALA', '', 'srv-web', 'Cluster X', 'dos', ''],
        ]})
        nueva, mala = self.filas(analisis, 'VDI')
        self.assertEqual((nueva.estado, mala.estado), ('nueva', 'error'))
        for texto in ('Alojada en: «srv-web» no es un equipo físico de una categoría de tipo Servidor',
                      'Clúster: no existe el clúster «Cluster X»', 'CPU: «dos» no es un número'):
            self.assertMensaje(mala, texto)
        self.importa(importacion)
        vdi = Maquina.objects.get(nombre='VDI-NUEVA')
        self.assertEqual((vdi.tipo, vdi.categoria.nombre, vdi.host, vdi.cluster, vdi.cpu, vdi.memoria_mb),
                         ('virtual', 'VDI', self.d.esxi, self.d.cluster, Decimal('2'), 4096))

    def test_la_url_es_un_acceso_y_el_origen_importacion(self):
        importacion, analisis = self.comprueba({'Servidor': [['Nombre *', 'URL de la aplicación'],
                                                             ['srv-nuevo', 'https://nuevo.example.org'],
                                                             ['srv-raro', 'nuevo.example.org']]})
        _, rara = self.filas(analisis, 'Servidor')
        self.assertMensaje(rara, 'no empieza por http')
        self.importa(importacion)
        nuevo = Maquina.objects.get(nombre='srv-nuevo')
        self.assertEqual(list(nuevo.accesos.values_list('tipo', 'direccion')), [('web', 'https://nuevo.example.org')])
        self.assertEqual(list(Maquina.objects.get(nombre='srv-raro').accesos.values_list('tipo', flat=True)), ['otro'])
        self.assertEqual(nuevo.origen_alta, 'importacion')

    def test_un_hipervisor_nuevo_y_su_vm_en_el_mismo_fichero(self):
        # dos hojas de antes (una por categoría) de la misma plantilla: van en el orden del fichero, y el host de una
        # anterior se encuentra (el de una de después, no: maquinas/tests_hoja.py)
        importacion, analisis = self.comprueba({
            'Hipervisor': [['Nombre *', 'Clúster'], ['hv-nuevo', 'VMware Pruebas']],
            'Servidor': [['Nombre *', 'Alojada en', 'Clúster'], ['vm-nueva', 'hv-nuevo', 'VMware Pruebas']],
        })
        self.assertEqual([h.titulo for h in analisis.hojas], ['Hipervisor', 'Servidor'])
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['nueva', 'nueva'])
        self.importa(importacion)
        vm = Maquina.objects.get(nombre='vm-nueva')
        self.assertEqual((vm.host, vm.tipo), (Maquina.objects.get(nombre='hv-nuevo'), 'virtual'))   # con «Alojada en»: virtual

    def test_lo_que_pone_la_plantilla_tiene_que_existir(self):
        _, analisis = self.comprueba({'Portátil': [['Nombre *'], ['PORTATIL-1']],
                                      'Hipervisor': [['Nombre *', 'Clúster'], ['hv-nuevo', 'No existe']]})
        self.assertEqual(self.filas(analisis, 'Portátil')[0].estado, 'nueva')
        self.assertEqual(self.filas(analisis, 'Hipervisor')[0].errores, ['Clúster: no existe el clúster «No existe»'])

    def test_una_ip_y_una_mac_sueltas_se_asignan(self):
        MAC.objects.create(direccion='02:00:00:00:77:77')
        importacion, analisis = self.comprueba({'Sobremesa': [['Nombre *', 'MAC', 'IP'],
                                                              ['PC-REUSA', '02-00-00-00-77-77', '10.20.0.200']]})
        fila = self.filas(analisis, 'Sobremesa')[0]
        self.assertEqual(fila.estado, 'nueva')
        self.assertMensaje(fila, 'La MAC 02:00:00:00:77:77 ya estaba registrada sin equipo: se le asigna.')
        self.assertMensaje(fila, 'La IP 10.20.0.200 ya estaba registrada sin equipo (estado Revisar): se le asigna.')
        macs = MAC.objects.count()
        self.importa(importacion)
        m = Maquina.objects.get(nombre='PC-REUSA')
        ip = DireccionIP.objects.get(pk=self.d.ip_revisar.pk)
        self.assertEqual((ip.maquina, ip.estado, m.ip_principal), (m, 'revisar', ip))
        self.assertEqual(MAC.objects.count(), macs)

    def test_monitores(self):
        importacion, analisis = self.comprueba({'Monitores': [
            ['Fabricante *', 'Modelo *', 'Nº de inventario', 'Nº de serie', 'Usuario', 'Pulgadas', 'Resolución', 'Conexiones',
             'Fecha de compra', 'Fin de garantía'],
            [self.d.lenovo.nombre, self.d.modelo_monitor.nombre, 'MON-0002', 'SN-M-2', 'lucia.pruebas', '23,8',
             '1920×1080', 'HDMI; USB-C', datetime(2026, 1, 15), '15/01/2029'],
            [self.d.lenovo.nombre, self.d.modelo_monitor.nombre, 'mon-0001', '', '', '', '', '', '', ''],
            ['Samsung', '', '', '', '', '', '', '', '', ''],
            ['LG', '27UL500', '', '', '', 27, '', '', datetime(2026, 5, 1), datetime(2026, 1, 1)],
        ]})
        nuevo, ya, sin_modelo, garantia = self.filas(analisis, 'Monitores')
        self.assertEqual([f.estado for f in (nuevo, ya, sin_modelo, garantia)], ['nueva', 'existe', 'nueva', 'error'])
        self.assertEqual((nuevo.avisos, ya.existente, ya.por), ([], self.d.monitor, 'el mismo nº de inventario'))
        self.assertMensaje(sin_modelo, '«Samsung» sin modelo: el fabricante no se guarda')     # como en la web
        self.assertMensaje(garantia, 'Fin de garantía: La garantía acaba antes de la compra.')
        self.assertMensaje(garantia, 'Se creará el modelo «LG 27UL500» (y el fabricante «LG»).')
        self.assertMensaje(garantia, 'Sin nº de serie ni de inventario')
        self.importa(importacion)
        p = Periferico.objects.get(num_inventario='MON-0002')
        self.assertEqual((p.tipo, p.modelo, p.responsable),
                         (self.d.tipo_monitor, self.d.modelo_monitor, self.d.lucia))
        # la pantalla y las conexiones, en sus campos personalizados
        self.assertEqual((p.fecha_compra, p.fin_garantia, p.campos_extra),
                         (date(2026, 1, 15), date(2029, 1, 15),
                          {'pulgadas': '23.8', 'resolucion': '1920×1080', 'conexiones': 'HDMI; USB-C'}))
        self.assertFalse(Fabricante.objects.filter(nombre='LG').exists())      # la fila con error no crea nada

    def test_aplicaciones_licencias_y_certificados(self):
        caduca = self.d.certificado.caducidad.strftime('%d/%m/%Y')
        importacion, analisis = self.comprueba(hojas := {
            'Certificados': [['Nombre (CN) *', 'Otros nombres (SAN)', 'Caduca *', 'Instalado en', 'Lo usan'],
                             ['Portal.Example.org', 'www.portal.example.org, , api.portal.example.org', '01/03/2027',
                              'srv-web', 'INTRANET'],
                             ['web.example.org', '', caduca, '', ''],
                             ['sin-fecha.example.org', '', '', '', '']],
            'Licencias': [['Producto *', 'Fabricante', 'Puestos', 'Nº de contrato o referencia', 'Caducidad',
                           'Asignada a personas', 'Asignada a máquinas'],
                          ['Office 2024', 'Microsoft', 1, 'EXP-9', '31/12/2027', 'lucia.pruebas', 'OFICINAPC042'],
                          ['FortiGuard UTP', '', '', 'EXP-0001', '', '', ''],
                          ['Visio', '', '', '', '31/02/2027', 'alguien, OFICINAPC042', '']],
            'Aplicaciones': [['Nombre *', 'Depende de', 'Desplegada en', 'Responsable técnico'],
                             ['INTRANET', 'API-INTERNA', 'srv-web', 'lucia.pruebas'],     # depende de una de más abajo
                             ['API-INTERNA', '', '', ''],
                             ['WIKI', '', '', ''],
                             ['MALA', 'NO-EXISTE', 'servidor-x', '']],
        })
        aplicaciones = self.filas(analisis, 'Aplicaciones')
        self.assertEqual([f.estado for f in aplicaciones], ['nueva', 'nueva', 'existe', 'error'])
        self.assertMensaje(aplicaciones[3], 'Depende de: no hay ninguna aplicación que se llame «NO-EXISTE»')
        self.assertMensaje(aplicaciones[3], 'Desplegada en: no hay ninguna máquina que se llame «servidor-x»')
        office, forti, visio = self.filas(analisis, 'Licencias')
        self.assertEqual([office.estado, forti.estado, visio.estado], ['nueva', 'existe', 'error'])
        self.assertMensaje(office, 'Se creará el fabricante «Microsoft».')
        self.assertMensaje(office, 'Asignada a 2 y tiene 1 puesto: saldrá en rojo.')
        self.assertMensaje(visio, 'Caducidad: «31/02/2027» no es una fecha')
        self.assertMensaje(visio, 'Asignada a personas: no hay ninguna persona con el login, el código o el correo '
                                  '«alguien»')
        # una máquina en la columna de las personas es un error que dice cuál es su columna
        self.assertMensaje(visio, 'Asignada a personas: no hay ninguna persona con el login, el código o el correo '
                                  '«OFICINAPC042» (Personas) (es el nombre de una máquina: va en «Asignada a '
                                  'máquinas»)')
        certificados = self.filas(analisis, 'Certificados')
        self.assertEqual([f.estado for f in certificados], ['nueva', 'existe', 'error'])
        self.assertMensaje(certificados[2], 'Caduca: falta (es obligatoria)')

        self.importa(self.comprueba(sin_las_malas(hojas, analisis))[0])
        intranet = Aplicacion.objects.get(nombre='INTRANET')
        self.assertEqual([a.nombre for a in intranet.depende_de.all()], ['API-INTERNA'])
        self.assertEqual((intranet.responsable, intranet.despliegues.get().maquina), (self.d.lucia, self.d.vm))
        office = Licencia.objects.get(producto='Office 2024')
        self.assertEqual((office.fabricante.nombre, office.caducidad, office.pasada()),
                         ('Microsoft', date(2027, 12, 31), True))
        self.assertEqual({(a.contacto, a.maquina) for a in office.asignaciones.all()},
                         {(self.d.lucia, None), (None, self.d.pc)})
        portal = Certificado.objects.get(nombre_comun='portal.example.org')
        self.assertEqual(portal.otros_nombres, ['www.portal.example.org', 'api.portal.example.org'])
        self.assertEqual((list(portal.maquinas.all()), list(portal.aplicaciones.all())), ([self.d.vm], [intranet]))

    def test_direcciones_ip(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})      # con la columna VRF
        importacion, analisis = self.comprueba({'Direcciones IP': [
            ['Dirección *', 'VRF', 'Estado', 'Máquina', 'Principal', 'Reserva DHCP: nombre', 'Reserva DHCP: MAC'],
            ['10.20.0.99', '', 'Reservada', 'OFICINAPC042', 'Sí', 'PC-42', '02-aa-bb-cc-dd-42'],
            ['10.20.0.145', '', '', '', '', '', ''],
            ['10.20.0.171', 'Gestión', '', '', '', '', ''],
            ['10.20.0.98', '', 'Conflicto de IP', '', '', '', ''],
            ['10.20.0.97', 'Inventado', '', 'no-existe', '', '', 'no es una MAC'],
            ['10.20.0.96', '', '', '', 'Sí', '', ''],
        ]})
        filas = self.filas(analisis, 'Direcciones IP')
        self.assertEqual([f.estado for f in filas], ['nueva', 'existe', 'existe', 'nueva', 'error', 'error'])
        self.assertEqual((filas[1].existente, filas[2].existente), (self.d.ip_vm, self.d.ip_vrf))
        # el escáner pone y quita el conflicto: se ignora (más en red/tests_importar_ips.py)
        self.assertMensaje(filas[3], '«Conflicto de IP» lo pone y lo quita el escáner: se ignora')
        for texto in ('VRF: no existe el VRF «Inventado»', 'Máquina: no hay ninguna máquina que se llame «no-existe»',
                      'Reserva DHCP: MAC: «no es una MAC» no es una MAC'):
            self.assertMensaje(filas[4], texto)
        self.assertMensaje(filas[5], 'Principal: para ser la principal tiene que tener máquina')
        self.importa(importacion)
        ip = DireccionIP.objects.get(direccion__host_es='10.20.0.99')
        self.assertEqual((str(ip.direccion), ip.estado, ip.maquina, ip.reserva_nombre, ip.reserva_mac),
                         ('10.20.0.99/23', 'reservada', self.d.pc, 'PC-42', '02:aa:bb:cc:dd:42'))
        self.d.pc.refresh_from_db()
        self.assertEqual(self.d.pc.ip_principal, ip)                        # no tenía: ahora es esta

    def test_la_plantilla_descargada_sirve_tal_cual(self):
        r = self.abre(reverse('importacion:plantilla', args=['perifericos']))
        wb = load_workbook(io.BytesIO(r.content))
        ws = wb['Periféricos']
        # la A es el ID: vacío en lo nuevo
        ws['B2'], ws['C2'], ws['D2'], ws['E2'] = 'Monitor', self.d.lenovo.nombre, self.d.modelo_monitor.nombre, 'MON-0099'
        salida = io.BytesIO()
        wb.save(salida)
        r = self.sube(salida.getvalue(), 'plantilla_perifericos.xlsx')
        analisis = self.abre(r['Location']).context['analisis']
        self.assertEqual(analisis.otras, [])                         # Léeme y Listas no cuentan
        self.assertEqual([(f.numero, f.estado) for f in self.filas(analisis, 'Periféricos')], [(2, 'nueva')])

    def test_ficheros_que_no_valen(self):
        casos = (
            (b'esto no es un excel', 'prueba.xlsx', 'No es un Excel .xlsx'),
            (excel_con({'VDI': [['Nombre *']]}), 'prueba.txt', 'Tiene que ser un Excel .xlsx o un CSV'),
            (b'Nombre *\r\nx\r\n', 'datos.csv', 'Elige de qué plantilla es el CSV'),
            (excel_con({'Hoja1': [['Nombre'], ['x']]}), 'prueba.xlsx',
             'Ninguna hoja se llama como una plantilla (tiene: Hoja1)'),
        )
        for contenido, nombre, error in casos:
            with self.subTest(error=error):
                self.assertContains(self.sube(contenido, nombre), error, status_code=400)
        with mock.patch.multiple(lectura, MAX_DESCOMPRIMIDO=50, MAX_DESCOMPRIMIDO_GRANDE=100):
            self.assertContains(self.sube(excel_con({'VDI': [['Nombre *']]})), 'demasiado grande por dentro',
                                status_code=400)
        with mock.patch.object(lectura, 'MAX_FILAS', 2):              # entre todas las hojas: al momento, al subirlo
            r = self.sube(excel_con({'VDI': [['Nombre *'], ['a'], ['b']], 'Portátil': [['Nombre *'], ['c']]}))
            self.assertContains(r, 'Tiene 3 filas con datos y como mucho se pueden importar 2', status_code=400)
        self.assertFalse(Importacion.objects.exists())
        # con más de FILAS_AL_MOMENTO, a la cola, y en ella el máximo
        with mock.patch.object(lectura, 'FILAS_AL_MOMENTO', 2), mock.patch.object(lectura, 'MAX_FILAS', 2):
            r = self.sube(excel_con({'VDI': [['Nombre *'], ['a'], ['b']], 'Portátil': [['Nombre *'], ['c']]}))
            importacion = Importacion.objects.get()
            self.assertTrue(importacion.en_segundo_plano)
            segundo_plano.atiende_pendientes()
            pagina = self.abre(r['Location'])
        self.assertContains(pagina, 'Tiene más de 2 filas con datos y como mucho se pueden importar 2')
        self.assertContains(pagina, reverse('importacion:descartar', args=[importacion.pk]))

    def test_columnas_y_hojas_que_no_son_de_la_plantilla(self):
        _, analisis = self.comprueba({'Personas': [['Login', 'Correo'], ['persona', 'p@example.org']],
                                      'VDI': [['Nombre *', 'Color favorito'], ['VDI-X', 'azul']],
                                      'Hoja1': [['algo']]})
        self.assertEqual(analisis.otras, ['Hoja1'])
        # le falta una obligatoria: su fila nueva da error (y la hoja lo dice); las que ya están, no
        self.assertEqual(self.filas(analisis, 'Personas')[0].errores,
                         ['Nombre: falta: la hoja no tiene esta columna, y es obligatoria en las filas nuevas'])
        self.assertEqual(next(h for h in analisis.hojas if h.titulo == 'Personas').hoja.faltan, ['Nombre'])
        # una cabecera que no es de la plantilla bloquea la hoja hasta marcarla «Ignorar» (tests_cabeceras.py)
        vdi = next(h for h in analisis.hojas if h.titulo == 'VDI')
        self.assertEqual((vdi.hoja.sobran, vdi.filas[0].estado), (['Color favorito'], 'error'))

    def test_excel_de_errores_y_descartar(self):
        importacion, _ = self.comprueba({'Sobremesa': [['Nombre *', 'Estado'], ['PC-MALO', 'Rota'], ['PC-BIEN', '']]})
        r = self.abre(reverse('importacion:errores', args=[importacion.pk]))
        self.assertEqual(r['Content-Disposition'], 'attachment; filename="errores_prueba.xlsx"')
        ws = load_workbook(io.BytesIO(r.content))['Sobremesa']
        self.assertEqual([c.value for c in ws[1]], ['Nombre *', 'Estado', 'Errores'])
        self.assertEqual(ws['A2'].value, 'PC-MALO')
        self.assertIn('Estado: «Rota»', ws['C2'].value)
        self.assertEqual(ws.max_row, 2)                                # solo la fila con errores
        r = self.client.post(reverse('importacion:descartar', args=[importacion.pk]), follow=True)
        self.assertContains(r, 'no se ha importado nada')
        importacion.refresh_from_db()
        self.assertEqual(importacion.estado, 'descartada')
        self.assertContains(self.abre(importacion.get_absolute_url()), 'Descartado: no se importó nada.')
        self.client.post(reverse('importacion:importar', args=[importacion.pk]))
        self.assertFalse(Maquina.objects.filter(nombre='PC-BIEN').exists())

    def test_quien_importa(self):
        importacion, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-X']]})
        # quien no da de alta nada no sube ni abre nada
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertEqual(self.sube(excel_con({'VDI': [['Nombre *'], ['VDI-Y']]})).status_code, 403)
        self.abre(importacion.get_absolute_url(), 403)
        self.assertEqual(self.client.post(reverse('importacion:importar', args=[importacion.pk])).status_code, 403)
        # «Uso diario» sube lo suyo, pero no ve la del administrador
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        suya, analisis = self.comprueba({'VDI': [['Nombre *'], ['VDI-Y']]})
        self.assertEqual(self.filas(analisis, 'VDI')[0].estado, 'nueva')
        self.abre(importacion.get_absolute_url(), 404)
        self.assertEqual(self.client.post(reverse('importacion:importar', args=[importacion.pk])).status_code, 404)
        self.importa(suya)
        self.assertEqual(list(Maquina.objects.filter(nombre__in=['VDI-X', 'VDI-Y']).values_list('nombre', flat=True)),
                         ['VDI-Y'])

    def test_un_fichero_con_corchetes_se_descarga_en_excel(self):
        """El nombre del fichero va en el de la hoja de la descarga del resultado: lo que una hoja de Excel no puede
        llevar ([ ] : * ? / \\, como en «inventario[1].xlsx», el de un adjunto abierto desde el correo) se cambia por un
        espacio (nucleo.descargas.titulo_de_hoja; sus casos, también en tests_auditoria)."""
        from nucleo.descargas import titulo_de_hoja
        self.assertEqual(titulo_de_hoja("'a:b*c?d/e\\f[g]'"), 'a b c d e f g')
        self.assertEqual(titulo_de_hoja('x' * 40), 'x' * 31)
        self.assertEqual(titulo_de_hoja("''"), 'Hoja')
        r = self.sube(excel_con({'VDI': [['Nombre *'], ['VDI-CORCHETES']]}), nombre='inventario[1].xlsx')
        self.assertEqual(r.status_code, 302)
        importacion = Importacion.objects.order_by('-pk').first()
        self.importa(importacion)
        r = self.abre(reverse('importacion:resultado_descargar', args=[importacion.pk]))
        self.assertEqual(load_workbook(io.BytesIO(r.content)).sheetnames, ['Resultado inventario 1'])

    def test_descartar_lo_que_se_acaba_de_importar_no_lo_descarta(self):
        """Descartar mientras se importa (en la misma petición, sin cola: su fila bloqueada hasta que acaba) no deja
        como descartada una importación hecha."""
        importacion, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-A-LA-VEZ']]})

        def acaba(i):          # la importación acaba justo entre lo que lee la vista y el descarte
            Importacion.objects.filter(pk=i.pk).update(estado=Importacion.Estado.HECHA)
            return False
        with mock.patch('importacion.vistas.segundo_plano.importando', side_effect=acaba):
            r = self.client.post(reverse('importacion:descartar', args=[importacion.pk]), follow=True)
        self.assertContains(r, 'Este fichero ya se importó o se descartó.')
        importacion.refresh_from_db()
        self.assertEqual(importacion.estado, Importacion.Estado.HECHA)
        self.assertTrue(importacion.contenido)
        # la que ha descartado otra petición mientras tanto (un doble clic): lo dice, sin decir que se ha importado
        doble, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-DOBLE']]})

        def descartada(i):
            Importacion.objects.filter(pk=i.pk).update(estado=Importacion.Estado.DESCARTADA, contenido=b'')
            return False
        with mock.patch('importacion.vistas.segundo_plano.importando', side_effect=descartada):
            r = self.client.post(reverse('importacion:descartar', args=[doble.pk]), follow=True)
        self.assertRedirects(r, reverse('importacion:inicio'))
        self.assertContains(r, '«prueba.xlsx» ya estaba descartado: no se ha importado nada.')
        self.assertNotContains(r, 'ya se ha importado')
        # la que sigue sin importar, sí
        otra, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-OTRA']]})
        r = self.client.post(reverse('importacion:descartar', args=[otra.pk]), follow=True)
        self.assertContains(r, 'Descartado «prueba.xlsx»: no se ha importado nada.')
        otra.refresh_from_db()
        self.assertEqual((otra.estado, bytes(otra.contenido)), (Importacion.Estado.DESCARTADA, b''))

    def test_ultimas_importaciones_en_la_pagina(self):
        importacion, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-X']]})
        self.importa(importacion)
        r = self.abre(reverse('importacion:inicio'))
        self.assertContains(r, importacion.get_absolute_url())
        self.assertContains(r, '1 alta')

    # ------------------------------------------------------------------ lo que encontró la revisión del código
    def test_permisos_de_quien_importa(self):
        # la página es de quien da de alta alguna tabla, pero cada fila mira además los permisos, como la web: quien
        # solo da de alta sedes no da de alta máquinas
        from django.contrib.auth.models import Permission
        hojas = {'Sobremesa': [['Nombre *', 'Fabricante', 'Modelo'], ['PC-P1', self.d.dell.nombre, self.d.modelo_pc.nombre],
                               ['PC-P2', 'MarcaNueva', 'X1']]}
        lectura_ = self.usuario_con_grupo('Solo lectura')
        lectura_.user_permissions.add(Permission.objects.get(codename='add_sede'))
        self.client.force_login(lectura_)
        importacion, analisis = self.comprueba(hojas)
        for fila in self.filas(analisis, 'Sobremesa'):
            self.assertEqual(fila.errores, ['No tienes permiso para dar de alta máquinas.'])
        self.importa(importacion)
        self.assertFalse(Maquina.objects.filter(nombre__in=['PC-P1', 'PC-P2']).exists())
        # quien da de alta máquinas pero no fabricantes ni modelos («Uso diario» sin ellos: el grupo los crea de pasada)
        from django.contrib.auth.models import Group
        diario = self.usuario_con_grupo('Uso diario')
        sin_catalogo = Group.objects.create(name='Uso diario sin catálogo')
        sin_catalogo.permissions.set(Group.objects.get(name='Uso diario').permissions.exclude(
            content_type__app_label='maquinas', codename__in=('add_fabricante', 'add_modelo')))
        diario.groups.set([sin_catalogo])
        self.client.force_login(diario)
        importacion, analisis = self.comprueba(hojas)
        bien, mal = self.filas(analisis, 'Sobremesa')
        self.assertEqual(bien.estado, 'nueva')
        self.assertEqual(mal.errores, ['No tienes permiso para crear el modelo «MarcaNueva X1».',
                                       'No tienes permiso para crear el fabricante «MarcaNueva».'])
        self.importa(importacion)
        self.assertEqual(list(Maquina.objects.filter(nombre__startswith='PC-P').values_list('nombre', flat=True)), ['PC-P1'])
        self.assertFalse(Fabricante.objects.filter(nombre='MarcaNueva').exists())

    def test_si_el_inventario_cambia_despues_de_revisar_no_importa(self):
        importacion, analisis = self.comprueba({'Sobremesa': [['Nombre *', 'Etiquetas'], ['PC-E1', 'Etiqueta-Nueva'],
                                                              ['PC-E2', '']]})
        self.assertEqual((analisis.nuevas, analisis.errores), (1, 1))
        huella = self.huella(importacion)
        Etiqueta.objects.create(nombre='Etiqueta-Nueva')            # ahora PC-E1 sería nueva: no es lo revisado
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella}, follow=True)
        self.assertContains(r, 'El inventario ha cambiado desde que revisaste este fichero')
        importacion.refresh_from_db()
        self.assertEqual(importacion.estado, 'comprobada')
        self.assertFalse(Maquina.objects.filter(nombre__startswith='PC-E').exists())
        self.assertEqual(self.importa(importacion)['creadas'], 2)      # revisado otra vez, ya se importa

    def test_una_aplicacion_no_se_crea_si_depende_de_una_fila_con_errores(self):
        importacion, analisis = self.comprueba({'Aplicaciones': [
            ['Nombre *', 'Depende de', 'Responsable técnico'],
            ['APP-A', 'APP-B', ''],
            ['APP-B', '', 'nadie.nunca'],                    # error: no se va a crear
            ['APP-C', 'APP-A', ''],                          # depende de A, que tampoco se crea
            ['APP-D', 'APP-E', ''],                          # E, más abajo y sin errores: sí
            ['APP-E', '', ''],
        ]})
        a, b, c, d, e = self.filas(analisis, 'Aplicaciones')
        self.assertEqual([f.estado for f in (a, b, c, d, e)], ['error', 'error', 'error', 'nueva', 'nueva'])
        self.assertMensaje(a, 'Depende de: «APP-B» tiene errores en esta hoja y no se creará')
        self.assertMensaje(c, 'Depende de: «APP-A» tiene errores en esta hoja y no se creará')
        self.importa(importacion)
        self.assertEqual(list(Aplicacion.objects.get(nombre='APP-D').depende_de.all()), [Aplicacion.objects.get(nombre='APP-E')])
        self.assertFalse(Aplicacion.objects.filter(nombre__in=['APP-A', 'APP-B', 'APP-C']).exists())

    def test_lo_que_se_crea_en_el_mismo_fichero_se_encuentra_aunque_cambien_las_tildes(self):
        importacion, analisis = self.comprueba({
            'Personas': [['Nombre *', 'Login'], ['José García', 'josé.garcía']],
            'Sobremesa': [['Nombre *', 'Usuario'], ['PC-JOSE', 'JOSE.GARCIA']],
        })
        self.assertEqual(self.filas(analisis, 'Sobremesa')[0].estado, 'nueva')
        self.assertEqual(self.importa(importacion)['creadas'], 2)
        self.assertEqual(Maquina.objects.get(nombre='PC-JOSE').responsable.login, 'josé.garcía')

    def test_nombres_demasiado_largos_para_lo_que_se_crea_aparte(self):
        _, analisis = self.comprueba({'Sobremesa': [['Nombre *', 'Fabricante', 'Modelo'], ['PC-LARGO-1', 'F' * 150, 'M'],
                                                   ['PC-LARGO-2', 'Acme', 'M' * 150]]})
        fabricante, modelo = self.filas(analisis, 'Sobremesa')
        self.assertMensaje(fabricante, 'Fabricante: «FFFF')
        self.assertMensaje(modelo, 'Modelo: «MMMM')
        for fila in (fabricante, modelo):
            self.assertMensaje(fila, 'es demasiado largo (como mucho 100 caracteres)')
        self.assertEqual(analisis.nuevas, 0)

    def test_excel_raros_no_dan_error_500(self):
        base = excel_con({'Sobremesa': [['Nombre *'], ['PC-X']]})

        def con_hoja(xml):
            original, salida = zipfile.ZipFile(io.BytesIO(base)), io.BytesIO()
            with zipfile.ZipFile(salida, 'w', zipfile.ZIP_DEFLATED) as z:
                for nombre in original.namelist():
                    z.writestr(nombre, xml.encode() if nombre == 'xl/worksheets/sheet1.xml' else original.read(nombre))
            return salida.getvalue()

        cabecera = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{}<sheetData>'
                    '<row r="1"><c r="A1" t="inlineStr"><is><t>Nombre</t></is></c></row>{}</sheetData></worksheet>')
        malos = {
            'texto compartido que no existe': cabecera.format('', '<row r="2"><c r="A2" t="s"><v>999</v></c></row>'),
            'número que no es número': cabecera.format('', '<row r="2"><c r="A2"><v>abc</v></c></row>'),
        }
        for caso, xml in malos.items():
            with self.subTest(caso):
                self.assertEqual(self.sube(con_hoja(xml)).status_code, 400)
        # datos más allá de la fila MAX_FILAS_LEIDAS: no se sigue leyendo en la petición, se lee en la cola
        r = self.sube(con_hoja(cabecera.format('', '<row r="100000"><c r="A100000" t="inlineStr"><is><t>x</t></is></c>'
                                                   '</row>')))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Importacion.objects.order_by('-pk').first().en_segundo_plano)
        # dice llegar a la columna XFD y a la fila 100000 (con openpyxl tardaba más de un minuto): solo hay una fila
        hojas, _ = lectura.lee(con_hoja(cabecera.format('<dimension ref="A1:XFD100000"/>',
                                                        '<row r="2"><c r="A2" t="inlineStr"><is><t>PC-Y</t></is></c></row>')))
        self.assertEqual([(f.numero, f.datos['nombre']) for f in hojas[0].filas], [(2, 'PC-Y')])
        # un número de 5000 cifras: error en su fila, no en la página
        _, analisis = self.comprueba({'Sobremesa': [['Nombre *', 'RAM (GB)'], ['PC-D', '9' * 5000]]})
        self.assertMensaje(self.filas(analisis, 'Sobremesa')[0], 'Memoria (GB): es un número demasiado grande')
        # y si algo inesperado falla al comprobar, la página lo explica y deja descartar
        importacion, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-Z']]})
        with mock.patch.object(proceso, 'Analisis', side_effect=RuntimeError('algo raro')):
            r = self.abre(importacion.get_absolute_url())
            self.assertContains(r, 'No se puede comprobar el Excel: algo raro')
            self.assertContains(r, reverse('importacion:descartar', args=[importacion.pk]))
            self.abre(reverse('importacion:errores', args=[importacion.pk]), 404)
            r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': 'x'}, follow=True)
            self.assertContains(r, 'No se ha importado nada.')

    def test_en_la_plantilla_las_columnas_de_texto_son_texto(self):
        def formatos(clave, hoja):
            # el de la celda o, si no tiene, el de su columna (el que Excel da a lo que se escribe en ella)
            ws = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantilla', args=[clave])).content))[hoja]
            return {ws.cell(1, n).value.rstrip(' *'): (ws.cell(2, n).number_format if ws.cell(2, n).has_style
                                                        else ws.column_dimensions[get_column_letter(n)].number_format)
                    for n in range(1, ws.max_column + 1)}
        pc, monitor = formatos('maquinas', 'Máquinas'), formatos('perifericos', 'Periféricos')
        self.assertEqual((pc['Nº de serie'], pc['MACs'], pc['Nombre'], pc['Memoria (GB)']), ('@', '@', '@', 'General'))
        self.assertEqual((monitor['Fecha de compra'], monitor['Pulgadas']), ('DD/MM/YYYY', 'General'))

    def test_el_fichero_subido_no_se_guarda_mas_de_lo_necesario(self):
        importada, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-1']]})
        descartada, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-2']]})
        antigua, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-3']]})
        reciente, _ = self.comprueba({'VDI': [['Nombre *'], ['VDI-4']]})
        with CaptureQueriesContext(connection) as consultas:
            self.importa(importada)
        self.assertTrue(any('advisory_xact_lock' in c['sql'] for c in consultas))      # una importación cada vez
        self.client.post(reverse('importacion:descartar', args=[descartada.pk]))
        Importacion.objects.filter(pk=antigua.pk).update(subida=timezone.now() - timedelta(days=31))
        self.abre(reverse('importacion:inicio'))                        # descarta las de más de 30 días
        estados = {i.pk: (i.estado, bytes(i.contenido) == b'') for i in Importacion.objects.all()}
        self.assertEqual(estados, {importada.pk: ('hecha', True), descartada.pk: ('descartada', True),
                                   antigua.pk: ('descartada', True), reciente.pk: ('comprobada', False)})


class Automaticas(PruebaWeb):
    """Las plantillas que salen solas del formulario de cada página, el CSV y el botón «Importar» de cada lista."""

    def sube_csv(self, texto, plantilla='', nombre='datos.csv', codificacion='utf-8-sig'):
        datos = {'fichero': SimpleUploadedFile(nombre, texto.encode(codificacion), content_type='text/csv')}
        if plantilla:
            datos['plantilla'] = plantilla
        return self.client.post(reverse('importacion:subir'), datos)

    def comprueba_csv(self, texto, plantilla, **extra):
        r = self.sube_csv(texto, plantilla, **extra)
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        return importacion, self.abre(r['Location']).context['analisis']

    def importa(self, importacion):
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        importacion.refresh_from_db()
        return importacion.resultado

    def test_cada_pagina_tiene_su_plantilla(self):
        from nucleo.rutas import PAGINAS
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})      # sin él, la VRF no tiene plantilla
        con_plantilla = {p.modelo for p in todas()}
        for modelo in PAGINAS:
            with self.subTest(modelo=modelo._meta.label):
                # salvo las que dicen NO_SE_IMPORTA (los perfiles de acceso: sus claves no van en un Excel)
                if getattr(modelo, 'NO_SE_IMPORTA', False):
                    self.assertNotIn(modelo._meta.label, con_plantilla)
                else:
                    self.assertIn(modelo._meta.label, con_plantilla)
        claves, hojas = [p.clave for p in todas()], [p.hoja for p in todas()]
        self.assertEqual((len(set(claves)), len(set(hojas))), (len(claves), len(hojas)))
        for p in todas():
            with self.subTest(p.hoja):
                self.assertLessEqual(len(p.hoja), 31)
                self.assertRegex(p.clave, r'^[a-z0-9-]+$')

    def test_columnas_de_una_automatica(self):
        segmentos = por_clave('segmentos')
        columnas = {c.campo: c for c in segmentos.columnas}
        self.assertTrue(columnas['red'].obligatoria)
        self.assertEqual((columnas['estado'].formato, columnas['estado'].lista), ('Lista', 'opciones:red.Segmento.estado'))
        self.assertEqual(columnas['vrf'].lista, 'objetos:red.VRF')
        self.assertEqual(columnas['sede'].lista, 'objetos:ubicaciones.Sede')
        self.assertFalse(columnas['estado'].obligatoria)                          # tiene valor por defecto
        self.assertEqual((segmentos.seccion, segmentos.menu), ('IPs', 'Segmentos'))

    def test_plantilla_csv(self):
        r = self.abre(reverse('importacion:plantilla_csv', args=['sedes']))
        self.assertEqual(r['Content-Type'], 'text/csv; charset=utf-8')
        self.assertEqual(r['Content-Disposition'], 'attachment; filename="plantilla_sedes.csv"')
        self.assertTrue(r.content.startswith('\ufeff'.encode()))                 # con BOM: Excel lo abre bien
        self.assertEqual(r.content.decode('utf-8-sig').strip().split(';')[:2], ['ID', 'Nombre *'])

    def test_excel_de_una_automatica_con_sus_listas(self):
        r = self.abre(reverse('importacion:plantilla', args=['ubicaciones']))
        wb = load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ['Léeme', 'Ubicaciones', 'Listas'])
        listas = {c.value: n for n, c in enumerate(wb['Listas'][1], start=1)}
        columna = [fila[0] for fila in wb['Listas'].iter_rows(min_row=2, min_col=listas['objetos:ubicaciones.Sede'],
                                                               max_col=listas['objetos:ubicaciones.Sede'], values_only=True)]
        self.assertIn('Sede central', columna)

    def test_csv_con_punto_y_coma_y_una_sede_y_su_ubicacion(self):
        importacion, analisis = self.comprueba_csv('Nombre *;Estado;Comentarios\r\nSede norte;;Nueva\r\nSede central;;\r\n',
                                                   'sedes')
        nueva, ya = analisis.hojas[0].filas
        self.assertEqual((nueva.estado, ya.estado, ya.por), ('nueva', 'existe', 'la misma nombre'))
        self.importa(importacion)
        self.assertTrue(Sede.objects.filter(nombre='Sede norte', comentarios='Nueva').exists())

    def test_csv_con_comas_en_windows_y_el_nombre_de_la_plantilla(self):
        texto = 'Nombre *,Comentarios\r\nFábrica Ñ,Proveedor de cámaras\r\n'
        importacion, analisis = self.comprueba_csv(texto, '', nombre='plantilla_fabricantes (1).csv', codificacion='cp1252')
        self.assertEqual(importacion.plantilla, 'fabricantes')
        fila, = analisis.hojas[0].filas
        self.assertEqual((fila.estado, fila.texto), ('nueva', 'Fábrica Ñ'))
        self.importa(importacion)
        self.assertTrue(Fabricante.objects.filter(nombre='Fábrica Ñ').exists())

    def test_excel_con_hojas_que_dependen_una_de_otra(self):
        # la ubicación de una sede nueva, en la hoja de al lado: la de sedes se importa antes
        def sube(hojas):
            r = self.client.post(reverse('importacion:subir'), {'fichero': SimpleUploadedFile(
                'x.xlsx', excel_con(hojas), content_type=TIPO_XLSX)})
            return Importacion.objects.order_by('-pk').first(), self.abre(r['Location']).context['analisis']
        importacion, analisis = sube(hojas := {
            'Ubicaciones': [['Sede *', 'Nombre *'], ['Sede sur', 'Almacén'], ['Sede que no está', 'Sala']],
            'Sedes': [['Nombre *'], ['Sede sur']],
        })
        self.assertEqual([h.titulo for h in analisis.hojas], ['Sedes', 'Ubicaciones'])
        buena, mala = analisis.hojas[1].filas
        self.assertEqual((buena.estado, mala.estado), ('nueva', 'error'))
        self.assertIn('Sede: no existe «Sede que no está» (sedes)', mala.errores)
        resultado = self.importa(sube(sin_las_malas(hojas, analisis))[0])
        self.assertEqual(resultado['creadas'], 2)
        self.assertEqual(Ubicacion.objects.get(nombre='Almacén').sede.nombre, 'Sede sur')

    def test_errores_del_formulario_y_opciones_por_su_texto(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        importacion, analisis = self.comprueba_csv(
            'Red *;Estado;VRF;Sede;VLAN\r\n'
            '10.30.0.0/24;Reservado;Gestión;Sede central;30\r\n'
            '10.30.1.5/24;;;;\r\n'                     # no es una red
            '10.31.0.0/24;Inventado;VRF X;Ninguna;muchas\r\n'
            '10.20.0.0/23;;;;\r\n', 'segmentos')            # ya está
        buena, mala, peor, ya = analisis.hojas[0].filas
        self.assertEqual([buena.estado, mala.estado, peor.estado, ya.estado], ['nueva', 'error', 'error', 'existe'])
        for texto in ('Estado: «Inventado» no es ninguno de estos', 'VRF: no existe «VRF X»',
                      'Sede: no existe «Ninguna»', 'VLAN: «muchas» no es un número entero'):
            self.assertTrue(any(texto in e for e in peor.errores), (texto, peor.errores))
        self.assertTrue(mala.errores)
        self.importa(importacion)
        nuevo = Segmento.objects.get(red='10.30.0.0/24')
        self.assertEqual((nuevo.estado, nuevo.vrf, nuevo.vlan, nuevo.sede), ('reservado', self.d.vrf, 30, self.d.sede))

    def test_varios_separados_por_comas(self):
        from django import forms as f

        from .automaticas import ReglaFormulario, plantilla_de

        class ConEtiquetas(f.ModelForm):
            class Meta:
                model = Segmento
                fields = ['red', 'etiquetas']
        p = plantilla_de(Segmento, ConEtiquetas)
        analisis = proceso.Analisis.__new__(proceso.Analisis)
        analisis.grande = False
        regla = ReglaFormulario(analisis, p)
        campo = ConEtiquetas.base_fields['etiquetas']
        self.assertEqual(regla.convierte('etiquetas', campo, 'informática; ', {}), [str(self.d.etiqueta.pk)])
        with self.assertRaisesMessage(valores.Invalido, 'no existe «Otra»'):
            regla.convierte('etiquetas', campo, 'Informática, Otra', {})

    def test_repetida_en_el_fichero(self):
        _, analisis = self.comprueba_csv('Nombre *\r\nNueva\r\nnueva\r\n', 'etiquetas')
        primera, segunda = analisis.hojas[0].filas
        self.assertEqual((primera.estado, segunda.estado), ('nueva', 'error'))

    def test_boton_importar_en_cada_lista(self):
        casos = (
            (reverse('ubicaciones:sede_lista'), 'sedes'),
            (reverse('maquinas:maquina_lista') + '?categoria_nombre=Port%C3%A1til', 'maquinas'),
            (reverse('maquinas:maquina_lista') + '?tipo=fisica&categoria_nombre=Port%C3%A1til&q=pc', 'maquinas'),
            (reverse('maquinas:maquina_lista'), 'maquinas'),         # todas las máquinas: la misma hoja
        )
        for url, clave in casos:
            with self.subTest(url=url):
                r = self.abre(url)
                self.assertTrue(r.context['puede_importar'])
                self.assertEqual(getattr(r.context['importar'], 'clave', None), clave)
                if clave:
                    self.assertContains(r, reverse('importacion:plantilla_csv', args=[clave]))
        # «Uso diario» no da de alta sedes, pero sí máquinas (sin la marca «Es staff»)
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        r = self.abre(reverse('ubicaciones:sede_lista'))
        self.assertNotIn('puede_importar', r.context)
        self.assertNotContains(r, reverse('importacion:plantilla_csv', args=['sedes']))
        r = self.abre(reverse('maquinas:maquina_lista') + '?categoria_nombre=Port%C3%A1til')
        self.assertTrue(r.context['puede_importar'])
        self.assertContains(r, reverse('importacion:plantilla_csv', args=['maquinas']))

    def test_pagina_de_importar_con_su_plantilla_elegida(self):
        r = self.abre(reverse('importacion:inicio') + '?plantilla=sedes')
        self.assertEqual(r.context['elegida'].clave, 'sedes')
        self.assertContains(r, '<option value="sedes" selected>')


class Exportar(PruebaWeb):
    """Exportar una lista con sus filtros: las columnas y la hoja de su plantilla, para poder volver a importarla."""

    def test_excel_de_una_categoria_con_sus_filtros(self):
        r = self.abre(reverse('maquinas:maquina_lista') + '?categoria_nombre=Sobremesa')
        self.assertContains(r, 'categoria_nombre=Sobremesa&amp;formato=xlsx')
        r = self.abre(reverse('maquinas:maquina_exportar') + '?categoria_nombre=Sobremesa&formato=xlsx')
        self.assertTrue(r['Content-Disposition'].startswith('attachment; filename="maquinas_'))
        wb = load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ['Máquinas'])                           # la hoja de su plantilla
        hoja = wb['Máquinas']
        cabeceras = [c.value for c in hoja[1]]
        fila = dict(zip(cabeceras, [c.value for c in hoja[2]]))
        self.assertEqual(hoja.max_row, 2)                                       # solo el PC
        self.assertEqual((fila['Nombre *'], fila['Categoría'], fila['Responsable'], fila['Fabricante'], fila['Modelo'],
                          fila['MACs'], fila['Nº de inventario']),
                         ('OFICINAPC042', 'Sobremesa', 'lucia.pruebas', self.d.dell.nombre, self.d.modelo_pc.nombre, '02:aa:bb:cc:dd:01',
                          'INV-0042'))

    def test_lo_exportado_se_vuelve_a_importar(self):
        r = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=csv')
        texto = r.content.decode('utf-8-sig')
        self.assertTrue(texto.startswith('ID;Nombre *;'))
        texto += ';Sede exportada;;;;\r\n'
        subida = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('sedes.csv', texto.encode('utf-8-sig')), 'plantilla': 'sedes'})
        analisis = self.abre(subida['Location']).context['analisis']
        self.assertEqual([f.estado for f in analisis.hojas[0].filas], ['existe', 'nueva'])

    def test_csv_sin_formulas(self):
        Sede.objects.create(nombre='=HYPERLINK("https://example.org")')
        r = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=csv')
        self.assertIn('\'=HYPERLINK', r.content.decode('utf-8-sig'))                # con apóstrofo delante
        self.assertEqual(lectura._sin_apostrofo("'=SUMA(1)"), '=SUMA(1)')           # y la importación se lo quita
        self.assertEqual(lectura._sin_apostrofo("'normal"), "'normal")

    def test_sin_formulas_tampoco_en_la_cabecera(self):
        """El título de un campo personalizado es su nombre (lo pone la administración): en la cabecera del CSV, con
        el apóstrofo delante como en las celdas, y la importación lo reconoce igual."""
        import csv

        from nucleo.models import CampoPersonalizado

        from .exportar import PELIGROSOS
        CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='=HYPERLINK("http://ejemplo.example")')
        plantilla = self.abre(reverse('importacion:plantilla_csv', args=['sedes'])).content.decode('utf-8-sig')
        self.assertIn('\'=HYPERLINK("http://ejemplo.example")', next(csv.reader(io.StringIO(plantilla), delimiter=';')))
        texto = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=csv').content.decode('utf-8-sig')
        cabecera = next(csv.reader(io.StringIO(texto), delimiter=';'))
        self.assertIn('\'=HYPERLINK("http://ejemplo.example")', cabecera)
        self.assertFalse([c for c in cabecera if c.startswith(PELIGROSOS)])
        subida = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('sedes.csv', texto.encode('utf-8-sig')), 'plantilla': 'sedes'})
        hoja = self.abre(subida['Location']).context['analisis'].hojas[0]
        self.assertEqual((hoja.hoja.sobran, hoja.bloquean), ([], []))
        self.assertEqual({f.estado for f in hoja.filas}, {'existe'})

    def test_lo_pegado_de_word_cabe_en_el_excel(self):
        """Un salto de línea pegado de Word (\\x0b) u otro carácter de control, que un Excel no admite (con ellos,
        openpyxl no escribe la celda y la descarga daba error): en el Excel, el salto como un salto de línea y los
        demás fuera; en el CSV, tal cual."""
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

        from nucleo.descargas import NO_CABEN_EN_EXCEL
        self.assertEqual([c for c in range(0x80) if NO_CABEN_EN_EXCEL.match(chr(c))],
                         [c for c in range(0x80) if ILLEGAL_CHARACTERS_RE.match(chr(c))])       # los de openpyxl
        Sede.objects.filter(pk=self.d.sede.pk).update(comentarios='Pegado de Word\x0bsegunda línea\x01')
        r = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=xlsx')
        hoja = load_workbook(io.BytesIO(r.content)).active
        cabeceras = [c.value for c in hoja[1]]
        comentarios = {f[cabeceras.index('Nombre *')]: f[cabeceras.index('Comentarios')]
                       for f in hoja.iter_rows(min_row=2, values_only=True)}
        self.assertEqual(comentarios[self.d.sede.nombre], 'Pegado de Word\nsegunda línea')
        r = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=csv')
        self.assertIn('Pegado de Word\x0bsegunda línea\x01', r.content.decode('utf-8-sig'))

    def test_sin_permiso_no_exporta(self):
        self.client.force_login(get_user_model().objects.create_user('nadie', '', None))
        self.abre(reverse('ubicaciones:sede_exportar'), 403)


class ErroresDeLaRevision(PruebaWeb):
    """Los fallos que encontró la revisión independiente (15/11/2026): que no vuelvan."""

    def sube(self, hojas=None, csv=None, plantilla=''):
        fichero = (SimpleUploadedFile('x.xlsx', excel_con(hojas), content_type=TIPO_XLSX) if hojas
                   else SimpleUploadedFile('d.csv', csv.encode('utf-8-sig'), content_type='text/csv'))
        r = self.client.post(reverse('importacion:subir'), {'fichero': fichero, 'plantilla': plantilla})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        importacion = Importacion.objects.order_by('-pk').first()
        return importacion, self.abre(r['Location']).context['analisis']

    def importa(self, importacion):
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        importacion.refresh_from_db()
        return importacion.resultado

    def estados(self, analisis):
        return {h.titulo: [(f.estado, f.errores) for f in h.filas] for h in analisis.hojas}

    def test_lo_que_crea_una_hoja_escrita_a_mano_se_encuentra_en_una_automatica(self):
        importacion, analisis = self.sube({
            'Servidor': [['Nombre *'], ['srv-nuevo']],
            # con otras mayúsculas
            'Accesos': [['Máquina *', 'Tipo de acceso *', 'URL o dirección *'], ['SRV-NUEVO', 'Web', 'https://srv-nuevo']],
        })
        self.assertEqual({h: [e for e, _ in filas] for h, filas in self.estados(analisis).items()},
                         {'Servidor': ['nueva'], 'Accesos': ['nueva']})
        self.assertEqual(self.importa(importacion)['creadas'], 2)
        nuevo = Maquina.objects.get(nombre='srv-nuevo')
        self.assertEqual(nuevo.accesos.count(), 1)

    def test_con_otras_tildes_y_dos_hijos_con_el_mismo_nombre(self):
        importacion, analisis = self.sube({
            'Sedes': [['Nombre *'], ['Sede Almacén'], ['Sede Norte']],
            'Ubicaciones': [['Sede *', 'Nombre *'], ['Sede Almacen', 'Planta 1'], ['sede norte', 'Planta 1']],
        })
        self.assertEqual([e for e, _ in self.estados(analisis)['Ubicaciones']], ['nueva', 'nueva'])
        self.assertEqual(self.importa(importacion)['creadas'], 4)
        self.assertEqual(sorted(Ubicacion.objects.filter(nombre='Planta 1').values_list('sede__nombre', flat=True)),
                         ['Sede Almacén', 'Sede Norte'])

    def test_un_segmento_de_un_vrf_nuevo_no_ya_esta(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        importacion, analisis = self.sube({'VRF': [['Nombre *'], ['VRF-X']],
                                           'Segmentos': [['Red *', 'VRF'], ['10.20.0.0/23', 'VRF-X']]})
        self.assertEqual(self.estados(analisis)['Segmentos'], [('nueva', [])])
        self.importa(importacion)
        self.assertTrue(Segmento.objects.filter(red='10.20.0.0/23', vrf__nombre='VRF-X').exists())

    def test_ya_esta_aunque_se_escriba_distinto(self):
        MAC.objects.create(direccion='02:AA:BB:CC:DD:77')
        _, analisis = self.sube(csv='Dirección MAC *\r\n02-AA-BB-CC-DD-77\r\n', plantilla='macs')
        self.assertEqual(analisis.hojas[0].filas[0].estado, 'existe')
        _, analisis = self.sube(csv='Primera dirección *;Última dirección *;Uso *\r\n10.20.1.241;10.20.1.254;DHCP dinámico\r\n',
                                plantilla='rangos-de-ips')
        self.assertEqual(analisis.hojas[0].filas[0].estado, 'existe')

    def test_dentro_de_una_ubicacion_de_su_sede(self):
        Ubicacion.objects.create(sede=Sede.objects.create(nombre='Sede B'), nombre='CPD')
        _, analisis = self.sube(csv='Sede *;Dentro de;Nombre *\r\nSede central;CPD;Rack 1\r\nSede central;Sede central · CPD;Rack 2\r\n',
                                plantilla='ubicaciones')
        self.assertEqual([f.estado for f in analisis.hojas[0].filas], ['nueva', 'nueva'])


class CamposPersonalizadosRevision(PruebaWeb):
    def test_numeros_enteros_y_cambiar_el_nombre(self):
        from importacion.automaticas import paginas
        from nucleo.ficha import campos_personalizados
        from nucleo.models import CampoPersonalizado
        campo = CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Puestos', tipo='numero')
        formulario = paginas()[Sede](data={'nombre': 'Sede X', 'estado': 'activa', 'zona_horaria': 'Europe/Madrid',
                                           'extra_puestos': '100'})
        self.assertTrue(formulario.is_valid(), formulario.errors)
        sede = formulario.save()
        self.assertEqual(sede.campos_extra, {'puestos': '100'})                     # no «1E+2»
        campo.nombre = 'Puestos de trabajo'
        campo.save()
        campo.refresh_from_db()
        self.assertEqual(campo.clave, 'puestos')                                     # la clave no cambia
        self.assertIn({'etiqueta': 'Puestos de trabajo', 'valor': '100', 'vacio': False}, campos_personalizados(sede))
        otro = CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Puestos')   # el nombre quedó libre
        self.assertEqual(otro.clave, 'puestos_2')
