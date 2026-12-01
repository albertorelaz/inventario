"""
Pruebas de las plantillas «Préstamos» y «Líneas móviles»: las
automáticas, con su regla (prestamos/importar.py). Sus columnas, la ida y vuelta de cada hoja en «Solo altas» y en
«Altas y cambios», lo que nombra cada celda (las personas, las máquinas y los periféricos, como en cualquier
plantilla automática), lo que no se presta, dos préstamos sin devolver de una misma cosa, cómo se reconoce una línea
(por su número, con su fecha de baja si es de baja), el operador que se crea si falta, el coste con la moneda y el
separador de Ajustes, «Entregado por» (en una hoja suelta, quien importa; en el Excel entero, la cuenta de la
celda si existe), lo fijo desde una lista filtrada, un CSV, la exportación y los datos de ejemplo.

Lo de otras ramas no se espera: la búsqueda de personas y máquinas de b-ref y la de periféricos de
b-per, con skipUnless; las máquinas retiradas, con Averiada en lugar de Retirada si no está. No se suben hojas de
máquinas ni de periféricos, y no se compara el texto de un mensaje de otro paquete. Datos inventados: números
+44 7700 900xxx, ICCID con su dígito de control y example.org.
"""
import importlib.util
import inspect
import io
from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from importacion import automaticas, proceso
from importacion.models import Importacion
from importacion.plantillas import por_clave
from importacion.reglas import REGLAS
from importacion.tests import excel_con
from importacion.tests_fijos import Fijos
from importacion.vistas import TIPO_XLSX
from maquinas.models import Maquina
from nucleo.caducidad import dias_aviso
from nucleo.models import Ajustes, CampoPersonalizado, Etiqueta, Proveedor, tal_cual
from nucleo.pruebas import ConsultasFijas
from perifericos.models import Periferico
from personas.models import Contacto

from .importar import ReglaLineaMovil, ReglaPrestamo
from .lineas import con_digito_de_control
from .models import LineaMovil, Prestamo
from .tests_prestamos import HOY, ConPrestamos, dias, retirada

PRESTAMOS = ['Máquina', 'Periférico', 'Persona *', 'Desde', 'Devolución prevista', 'Devuelto el', 'Notas',
             'Entregado por']
LINEAS = ['Número *', 'ICCID', 'Tipo de SIM', 'Operador', 'Tarifa', 'Estado', 'Dispositivo', 'Persona',
          'Fecha de baja', 'Coste mensual']
CON_REFERENCIAS = importlib.util.find_spec('importacion.referencias') is not None


def fecha(d):
    return d.strftime('%d/%m/%Y')


def iccid(n):
    return con_digito_de_control(f'8944{n:014}')


def numero(n):
    return f'+447700900{n:03}'


class ConPlantillas(ConPrestamos, Fijos):
    """Ayudas: subir un Excel o un CSV (Fijos: también desde una lista filtrada), exportar una lista y leer lo que dice
    cada fila de la revisión."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.operador = Proveedor.objects.create(nombre='Operador Ejemplo', tipo=['operador'])
        cls.movil = Maquina.objects.create(nombre='MOVIL-0001')

    def presta_hoja(self, *filas, cambios=False, titulos=PRESTAMOS):
        return self.sube({'Préstamos': [titulos, *filas]}, cambios=cambios)

    def lineas_hoja(self, *filas, cambios=False, titulos=LINEAS):
        return self.sube({'Líneas móviles': [titulos, *filas]}, cambios=cambios)

    def fila(self, analisis, hoja=None):
        fila, = self.filas(analisis, hoja)
        return fila

    def exporta(self, lista, **filtros):
        """El Excel de una lista (con sus filtros), como lo descarga el botón Exportar."""
        r = self.abre(reverse(f'prestamos:{lista}_exportar'), data={'formato': 'xlsx', **filtros})
        return r.content

    def sube_fichero(self, contenido, cambios=False, nombre='exportado.xlsx'):
        datos = {'fichero': SimpleUploadedFile(nombre, contenido, content_type=TIPO_XLSX), 'plantilla': ''}
        if cambios:
            datos['cambios'] = 'on'
        r = self.client.post(reverse('importacion:subir'), datos)
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        return importacion, self.abre(r['Location']).context['analisis']

    def linea(self, n=123, **datos):
        linea = LineaMovil(numero=datos.pop('numero', numero(n)), **datos)
        linea.full_clean()
        linea.save()
        return linea


# ================================================================================================ las plantillas
class LasPlantillas(ConPlantillas):
    def test_las_columnas_y_las_obligatorias(self):
        prestamos, lineas = por_clave('prestamos'), por_clave('lineas-moviles')
        self.assertEqual((prestamos.hoja, prestamos.modelo), ('Préstamos', 'prestamos.Prestamo'))
        self.assertEqual((lineas.hoja, lineas.modelo), ('Líneas móviles', 'prestamos.LineaMovil'))
        self.assertEqual([c.titulo for c in prestamos.en_fichero],
                         ['ID', 'Máquina', 'Periférico', 'Persona', 'Desde', 'Devolución prevista', 'Devuelto el',
                          'Notas', 'Entregado por', 'Comentarios'])
        self.assertEqual([c.titulo for c in lineas.en_fichero],
                         ['ID', 'Número', 'ICCID', 'Tipo de SIM', 'Operador', 'Tarifa', 'Estado', 'Dispositivo',
                          'Persona', 'Extensión corta', 'Fecha de alta', 'Fecha de baja', 'Fin de permanencia',
                          'Coste mensual', 'Contrato', 'Etiquetas', 'Comentarios'])
        self.assertEqual([c.titulo for c in prestamos.obligatorias], ['Persona'])
        self.assertEqual([c.titulo for c in lineas.obligatorias], ['Número'])
        columnas = {c.titulo: c for c in prestamos.columnas}
        # «Entregado por», de texto y sin lista desplegable: la plantilla no publica las cuentas
        self.assertEqual((columnas['Entregado por'].lista, columnas['Entregado por'].formato), ('', 'Texto'))
        self.assertIn('Vacía: hoy', columnas['Desde'].ayuda)
        columnas = {c.titulo: c for c in lineas.columnas}
        self.assertIn('Vacía: Física', columnas['Tipo de SIM'].ayuda)
        self.assertIn('Vacía: Activa', columnas['Estado'].ayuda)
        self.assertEqual(columnas['Coste mensual'].formato, 'Número con decimales')

    def test_sus_reglas_y_su_orden(self):
        self.assertIs(REGLAS['prestamos.Prestamo'], ReglaPrestamo)
        self.assertIs(REGLAS['prestamos.LineaMovil'], ReglaLineaMovil)
        from importacion.orden import capa, ordena
        from importacion.plantillas import todas
        self.assertEqual((capa('lineas-moviles'), capa('prestamos')), ('Líneas móviles', 'Préstamos'))
        claves = [p.clave for p in ordena(todas())]
        self.assertLess(claves.index('lineas-moviles'), claves.index('prestamos'))
        self.assertLess(claves.index('personas'), claves.index('prestamos'))

    def test_los_campos_personalizados(self):
        CampoPersonalizado.objects.create(tabla='prestamos.Prestamo', nombre='Motivo')
        CampoPersonalizado.objects.create(tabla='prestamos.LineaMovil', nombre='Centro de coste')
        self.assertIn('Motivo', [c.titulo for c in por_clave('prestamos').columnas])
        self.assertIn('Centro de coste', [c.titulo for c in por_clave('lineas-moviles').columnas])
        importacion, analisis = self.lineas_hoja([numero(301), '', '', '', '', '', '', '', '', '', 'CC-12'],
                                                 titulos=[*LINEAS, 'Centro de coste'])
        self.assertEqual(self.fila(analisis).estado, 'nueva')
        self.importa(importacion)
        self.assertEqual(LineaMovil.objects.get(numero=numero(301)).campos_extra, {'centro_de_coste': 'CC-12'})

    def test_estado_solo_se_exporta(self):
        self.presta(desde=dias(-20), devolucion_prevista=dias(-1))
        hoja = load_workbook(io.BytesIO(self.exporta('prestamo'))).active
        titulos = [c.value for c in hoja[1]]
        self.assertEqual(titulos[-1], 'Estado')
        self.assertEqual(hoja.cell(2, len(titulos)).value, 'Vencido')
        # al importar no se lee (ni sobra)
        importacion, analisis = self.sube_fichero(self.exporta('prestamo'))
        fila = self.fila(analisis)
        self.assertEqual((fila.estado, fila.errores), ('existe', []))


# ================================================================================================ ida y vuelta
class IdaYVueltaDeCadaHoja(ConPlantillas):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.etiqueta = Etiqueta.objects.create(nombre='Móviles')
        cls.camara = Periferico.objects.get(num_serie='CAM-0077')

    def setUp(self):
        super().setUp()
        self.vencido = self.presta(desde=dias(-20), devolucion_prevista=dias(-2), notas='Para una formación')
        self.devuelto = self.presta(self.otro_pc, self.d.inigo, desde=dias(-60), devuelto_el=dias(-50))
        self.de_la_camara = self.presta(self.camara, self.d.inigo, desde=dias(-1))
        self.viva = self.linea(101, iccid=iccid(101), operador=self.operador, dispositivo=self.movil,
                               persona=self.d.lucia, tarifa='Voz y datos', coste_mensual=Decimal('12.50'),
                               fin_permanencia=dias(100))
        self.viva.etiquetas.add(self.etiqueta)
        self.de_baja = self.linea(101, estado='baja', fecha_baja=dias(-400), iccid=iccid(102))
        self.esim = self.linea(102, tipo_sim='esim', estado='suspendida')

    def test_lo_exportado_ya_esta_en_los_dos_modos(self):
        for lista, cuantas in (('prestamo', 3), ('lineamovil', 3)):
            contenido = self.exporta(lista, estado='todas') if lista == 'lineamovil' else self.exporta(lista)
            for cambios in (False, True):
                with self.subTest(lista=lista, cambios=cambios):
                    _, analisis = self.sube_fichero(contenido, cambios=cambios)
                    filas = self.filas(analisis)
                    self.assertEqual(len(filas), cuantas)
                    self.assertEqual({f.estado for f in filas}, {'existe'}, [f.errores for f in filas])

    def test_sin_la_columna_id_tambien(self):
        """Sin ID, el préstamo por lo prestado, la persona y Desde; la línea viva por su número y la de baja por su
        número y su fecha de baja."""
        libro = load_workbook(io.BytesIO(self.exporta('prestamo')))
        libro.active.delete_cols(1)
        salida = io.BytesIO()
        libro.save(salida)
        _, analisis = self.sube_fichero(salida.getvalue())
        self.assertEqual({f.estado for f in self.filas(analisis)}, {'existe'})
        libro = load_workbook(io.BytesIO(self.exporta('lineamovil', estado='todas')))
        libro.active.delete_cols(1)
        salida = io.BytesIO()
        libro.save(salida)
        _, analisis = self.sube_fichero(salida.getvalue())
        self.assertEqual({f.existente for f in self.filas(analisis)}, {self.viva, self.de_baja, self.esim})

    def test_altas_y_cambios_de_un_prestamo(self):
        persona = str(self.d.lucia)
        importacion, analisis = self.presta_hoja(
            [self.d.pc.nombre, '', persona, fecha(dias(-20)), fecha(dias(5)), '', '', ''],          # cambia la prevista
            [self.otro_pc.nombre, '', str(self.d.inigo), fecha(dias(-60)), '', '', '', ''],         # vacías: nada
            ['', self.camara.en_celda(), str(self.d.inigo), fecha(dias(-1)), '', fecha(HOY), '(borrar)', ''],    # devuelto
            cambios=True)
        vencido, devuelto, camara = self.filas(analisis)
        self.assertEqual(vencido.estado, 'cambia')
        self.assertEqual(self.cambios(vencido), [f'Devolución prevista: {fecha(dias(-2))} → {fecha(dias(5))}'])
        self.assertEqual(devuelto.estado, 'existe')
        self.assertEqual(camara.estado, 'cambia')
        self.assertEqual(len(camara.cambios), 1)
        self.importa(importacion)
        self.vencido.refresh_from_db()
        self.assertEqual((self.vencido.devolucion_prevista, self.vencido.estado), (dias(5), 'en_curso'))
        self.assertEqual(self.vencido.notas, 'Para una formación')        # la celda vacía no cambia nada
        self.de_la_camara.refresh_from_db()
        self.assertEqual((self.de_la_camara.devuelto_el, self.de_la_camara.estado), (HOY, 'devuelto'))
        self.devuelto.refresh_from_db()
        self.assertEqual(self.devuelto.devuelto_el, dias(-50))

    def test_altas_y_cambios_de_una_linea(self):
        importacion, analisis = self.lineas_hoja(
            ['+44 7700 900101', '', '', '', '(borrar)', 'Suspendida', '', '', '', ''],
            [numero(102), '', '', '', '', '', '', '', '', ''],
            cambios=True)
        viva, esim = self.filas(analisis)
        self.assertEqual((viva.estado, viva.existente), ('cambia', self.viva))
        self.assertEqual(sorted(self.cambios(viva)), ['Estado: Activa → Suspendida', 'Tarifa: Voz y datos → (vacío)'])
        self.assertEqual((esim.estado, esim.existente), ('existe', self.esim))
        self.importa(importacion)
        self.viva.refresh_from_db()
        self.assertEqual((self.viva.estado, self.viva.tarifa, self.viva.coste_mensual), ('suspendida', '',
                                                                                        Decimal('12.50')))
        self.assertEqual(list(self.viva.etiquetas.all()), [self.etiqueta])
        self.assertEqual(self.viva.persona, self.d.lucia)

    def test_dar_de_baja_con_el_id(self):
        libro = load_workbook(io.BytesIO(self.exporta('lineamovil')))
        hoja = libro.active
        columnas = {c.value.rstrip(' *'): c.column for c in hoja[1]}
        fila = next(f[0].row for f in hoja.iter_rows(min_row=2) if f[columnas['Número'] - 1].value == numero(101))
        hoja.cell(fila, columnas['Estado'], 'Baja')
        salida = io.BytesIO()
        libro.save(salida)
        importacion, analisis = self.sube_fichero(salida.getvalue(), cambios=True)
        cambia = [f for f in self.filas(analisis) if f.estado == 'cambia']
        self.assertEqual([f.existente for f in cambia], [self.viva])
        self.importa(importacion)
        self.viva.refresh_from_db()
        self.assertEqual((self.viva.estado, self.viva.fecha_baja), ('baja', HOY))         # la fecha, sola


# ================================================================================================ lo que nombra cada celda
class LaPersona(ConPlantillas):
    def test_por_su_login_y_como_sale_en_la_lista(self):
        importacion, analisis = self.presta_hoja(
            [self.d.pc.nombre, '', 'lucia.pruebas', '', '', '', '', ''],
            [self.otro_pc.nombre, '', str(self.d.inigo), '', '', '', '', ''])
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'nueva'])
        self.importa(importacion)
        self.assertEqual(Prestamo.objects.get(maquina=self.d.pc).persona, self.d.lucia)
        self.assertEqual(Prestamo.objects.get(maquina=self.otro_pc).persona, self.d.inigo)
        self.assertEqual(Prestamo.objects.get(maquina=self.d.pc).desde, HOY)            # Desde vacía: hoy

    def test_creada_en_la_hoja_personas_del_mismo_libro(self):
        importacion, analisis = self.sube({
            'Personas': [['Nombre *', 'Login'], ['Eva Nueva', 'eva.nueva']],
            'Préstamos': [PRESTAMOS, [self.d.pc.nombre, '', 'eva.nueva', '', '', '', '', '']],
            'Líneas móviles': [LINEAS, [numero(401), '', '', '', '', '', '', 'eva.nueva', '', '']]})
        self.assertEqual([f.estado for f in self.filas(analisis, 'Préstamos')], ['nueva'])
        self.assertEqual([f.estado for f in self.filas(analisis, 'Líneas móviles')], ['nueva'])
        self.importa(importacion)
        eva = Contacto.objects.get(login='eva.nueva')
        self.assertEqual(Prestamo.objects.get(maquina=self.d.pc).persona, eva)
        self.assertEqual(LineaMovil.objects.get(numero=numero(401)).persona, eva)

    def test_una_que_no_existe(self):
        _, analisis = self.presta_hoja([self.d.pc.nombre, '', 'nadie.inventado', '', '', '', '', ''])
        fila = self.fila(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any(e.startswith('Persona:') for e in fila.errores))

    @skipUnless(CON_REFERENCIAS, 'la búsqueda de personas de b-ref')
    def test_por_codigo_y_por_correo(self):
        Contacto.objects.filter(pk=self.d.inigo.pk).update(codigo='E-0042', correo='inigo@example.org')
        sin_login = Contacto.objects.create(nombre='Ana Sin Login', correo='ana@example.org')
        _, analisis = self.presta_hoja([self.d.pc.nombre, '', 'E-0042', '', '', '', '', ''],
                                       [self.otro_pc.nombre, '', 'ana@example.org', '', '', '', '', ''])
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'nueva'])
        self.assertEqual(self.filas(analisis)[1].datos['objeto'].persona, sin_login)

    @skipUnless(CON_REFERENCIAS, 'la búsqueda de personas de b-ref')
    def test_el_login_de_una_y_el_correo_de_otra_gana_el_login(self):
        Contacto.objects.create(nombre='Otra', login='otra', correo='lucia.pruebas')
        _, analisis = self.presta_hoja([self.d.pc.nombre, '', 'lucia.pruebas', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).datos['objeto'].persona, self.d.lucia)

    @skipUnless(CON_REFERENCIAS, 'la búsqueda de personas de b-ref')
    def test_la_ambigua(self):
        Contacto.objects.create(nombre='Pepe Repe')
        Contacto.objects.create(nombre='Pepe Repe')
        _, analisis = self.presta_hoja([self.d.pc.nombre, '', 'Pepe Repe', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'error')


class LaMaquina(ConPlantillas):
    def test_una_que_se_presta(self):
        importacion, analisis = self.presta_hoja([self.otro_pc.nombre, '', 'lucia.pruebas', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'nueva')
        self.importa(importacion)
        self.assertTrue(Prestamo.objects.filter(maquina=self.otro_pc, persona=self.d.lucia).exists())

    def test_una_que_no_se_presta(self):
        # un hipervisor: el formulario la rechaza en su celda
        _, analisis = self.presta_hoja([self.d.esxi.nombre, '', 'lucia.pruebas', '', '', '', '', ''])
        fila = self.fila(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any(e.startswith('Máquina:') and 'no se presta' in e for e in fila.errores), fila.errores)

    def test_una_retirada_no(self):
        contexto, estado = retirada()
        with contexto:
            Maquina.objects.filter(pk=self.otro_pc.pk).update(estado=estado)
            _, analisis = self.presta_hoja([self.otro_pc.nombre, '', 'lucia.pruebas', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'error')

    @skipUnless(CON_REFERENCIAS, 'la búsqueda de máquinas de b-ref')
    def test_una_retirada_con_el_nombre_de_una_activa(self):
        contexto, estado = retirada()
        with contexto:
            vieja = Maquina.objects.create(nombre='OFICINAPC042-V', categoria=self.sobremesa)
            prestamo = self.presta(vieja, desde=dias(-90), devuelto_el=dias(-80))
            Maquina.objects.filter(pk=vieja.pk).update(nombre=self.d.pc.nombre, estado=estado)
            contenido = self.exporta('prestamo')
            importacion, analisis = self.sube_fichero(contenido)
        self.assertEqual([f.existente for f in self.filas(analisis)], [prestamo])


class ElPeriferico(ConPlantillas):
    def test_por_como_se_ve(self):
        importacion, analisis = self.presta_hoja(['', self.d.monitor.en_celda(), 'inigo.ejemplo', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'nueva')
        self.importa(importacion)
        self.assertEqual(Prestamo.objects.get(periferico=self.d.monitor).persona, self.d.inigo)

    def test_la_maquina_y_el_periferico_a_la_vez_no(self):
        _, analisis = self.presta_hoja([self.otro_pc.nombre, self.d.monitor.en_celda(), 'inigo.ejemplo',
                                        '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'error')

    def test_ni_uno_ni_otro_no(self):
        _, analisis = self.presta_hoja(['', '', 'inigo.ejemplo', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'error')

    # los ganchos de b-per los usa ReglaFormulario.busca de b-ref: con los dos
    @skipUnless(hasattr(Periferico, 'de_celda') and 'de_celda' in inspect.getsource(automaticas),
                'los ganchos de b-per, en ReglaFormulario.busca de b-ref')
    def test_por_su_inventario_su_serie_y_ambiguo(self):
        otro = self.periferico(num_serie='MON-0001')
        _, analisis = self.presta_hoja(['', 'mon-0001', 'inigo.ejemplo', '', '', '', '', ''],
                                       ['', 'CAM-0077', 'lucia.pruebas', '', '', '', '', ''])
        inventario, serie = self.filas(analisis)
        self.assertEqual((inventario.estado, inventario.datos['objeto'].periferico), ('nueva', self.d.monitor))
        self.assertEqual(serie.datos['objeto'].periferico.num_serie, 'CAM-0077')
        Periferico.objects.filter(pk=otro.pk).update(num_serie='', num_inventario='')
        self.periferico(num_serie='SERIE-REPE')
        self.periferico(num_serie='SERIE-REPE')
        _, analisis = self.presta_hoja(['', 'SERIE-REPE', 'inigo.ejemplo', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'error')


# ================================================================================================ errores de la fila
class DosSinDevolver(ConPlantillas):
    def test_con_uno_de_la_base(self):
        self.presta(desde=dias(-5))
        _, analisis = self.presta_hoja([self.d.pc.nombre, '', 'inigo.ejemplo', fecha(dias(-1)), '', '', '', ''])
        fila = self.fila(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any(e.startswith('Máquina:') for e in fila.errores), fila.errores)

    def test_en_el_mismo_fichero(self):
        _, analisis = self.presta_hoja([self.d.pc.nombre, '', 'inigo.ejemplo', fecha(dias(-10)), '', '', '', ''],
                                       [self.d.pc.nombre, '', 'lucia.pruebas', fecha(dias(-3)), '', '', '', ''])
        primera, segunda = self.filas(analisis)
        self.assertEqual((primera.estado, segunda.estado), ('nueva', 'error'))
        self.assertTrue(any('fila 2' in e for e in segunda.errores), segunda.errores)

    def test_uno_que_acaba_el_dia_que_empieza_el_otro_no_se_solapa(self):
        importacion, analisis = self.presta_hoja(
            [self.d.pc.nombre, '', 'inigo.ejemplo', fecha(dias(-10)), '', fecha(dias(-3)), '', ''],
            [self.d.pc.nombre, '', 'lucia.pruebas', fecha(dias(-3)), '', '', '', ''])
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'nueva'])
        self.importa(importacion)
        self.assertEqual(Prestamo.objects.filter(maquina=self.d.pc).count(), 2)

    def test_la_misma_fila_dos_veces(self):
        _, analisis = self.presta_hoja([self.d.pc.nombre, '', 'inigo.ejemplo', fecha(dias(-10)), '', '', '', ''],
                                       [self.d.pc.nombre, '', 'inigo.ejemplo', fecha(dias(-10)), '', '', '', ''])
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'error'])


# ================================================================================================ las líneas
class Lineas(ConPlantillas):
    def test_viva_y_de_baja_con_el_mismo_numero(self):
        importacion, analisis = self.lineas_hoja(
            [numero(201), iccid(201), '', '', '', '', '', '', '', ''],
            [numero(201), iccid(202), '', '', '', 'Baja', '', '', fecha(dias(-30)), ''])
        viva, baja = self.filas(analisis)
        self.assertEqual((viva.estado, baja.estado), ('nueva', 'nueva'), [viva.errores, baja.errores])
        self.importa(importacion)
        self.assertEqual(sorted(LineaMovil.objects.filter(numero=numero(201)).values_list('estado', flat=True)),
                         ['activa', 'baja'])
        # otra vez: las dos ya están (la de baja, por su número y su fecha de baja)
        _, analisis = self.lineas_hoja(
            [numero(201), '', '', '', '', '', '', '', '', ''],
            [numero(201), '', '', '', '', 'Baja', '', '', fecha(dias(-30)), ''])
        self.assertEqual([f.estado for f in self.filas(analisis)], ['existe', 'existe'])
        # una de baja con otra fecha es otra, que ya entra de baja (con aviso: la viva no se da de baja así)
        _, analisis = self.lineas_hoja([numero(201), '', '', '', '', 'Baja', '', '', fecha(dias(-10)), ''])
        fila = self.fila(analisis)
        self.assertEqual(fila.estado, 'nueva')
        self.assertTrue(any('ID' in a for a in fila.avisos), fila.avisos)

    def test_repetida_en_el_fichero(self):
        _, analisis = self.lineas_hoja([numero(202), '', '', '', '', '', '', '', '', ''],
                                       ['+44 7700 900202', '', '', '', '', '', '', '', '', ''])
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'error'])

    def test_dos_de_baja_iguales_en_una_hoja_son_repetidas(self):
        _, analisis = self.lineas_hoja([numero(206), '', '', '', '', 'Baja', '', '', '', ''],
                                       [numero(206), '', '', '', '', 'Baja', '', '', '', ''])
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'error'])

    def test_dos_de_baja_iguales_con_importa_global_son_dos(self):
        # una que se da de alta ya de baja no tiene fecha de baja, y dos dadas de baja el mismo día tienen la misma:
        # el Excel entero las trae y vuelven todas (antes, «Repetida en el fichero» y no se guardaba nada)
        contenido = excel_con({'Líneas móviles': [LINEAS, *(
            [numero(n), '', '', '', '', 'Baja', '', '', baja, ''] for n, baja in (
                (207, ''), (207, ''), (208, fecha(dias(-40))), (208, fecha(dias(-40)))))]})
        with tal_cual():            # como importa_global
            analisis = proceso.Analisis(contenido, grande=True, solo=['lineas-moviles'])
        filas = analisis.hojas[0].filas
        self.assertEqual([f.estado for f in filas], ['nueva'] * 4, [f.errores for f in filas])
        self.assertEqual(LineaMovil.objects.filter(numero=numero(207), estado='baja', fecha_baja=None).count(), 2)
        self.assertEqual(LineaMovil.objects.filter(numero=numero(208), estado='baja', fecha_baja=dias(-40)).count(), 2)

    def test_dos_de_baja_iguales_en_un_libro_entero_cada_fila_la_suya(self):
        una, otra = (self.linea(209, estado='baja', fecha_baja=dias(-40), tarifa=t) for t in ('Una', 'Otra'))
        libro = excel_con({
            'Préstamos': [PRESTAMOS, [self.d.pc.nombre, '', 'lucia.pruebas', '', '', '', '', '']],
            'Líneas móviles': [LINEAS, *(
                [numero(209), '', '', '', '', 'Baja', '', '', fecha(dias(-40)), ''] for _ in range(3))]})
        analisis = proceso.Analisis(libro, self.admin, modo=Importacion.Modo.CAMBIOS)
        self.assertTrue(analisis.todo_o_nada)
        filas = self.filas(analisis, 'Líneas móviles')
        self.assertEqual([f.estado for f in filas], ['existe', 'existe', 'nueva'], [f.errores for f in filas])
        self.assertEqual([f.existente for f in filas[:2]], [una, otra])

    def test_un_numero_con_espacios_es_el_mismo(self):
        linea = self.linea(203)
        for escrito in ('+44 7700 900203', '0044 7700-900-203', '+44 (0) 7700 900203'):
            with self.subTest(escrito=escrito):
                _, analisis = self.lineas_hoja([escrito, '', '', '', '', '', '', '', '', ''])
                self.assertEqual((self.fila(analisis).estado, self.fila(analisis).existente), ('existe', linea))
        importacion, analisis = self.lineas_hoja(['0044 7700 900204', '', '', '', '', '', '', '', '', ''])
        self.importa(importacion)
        self.assertTrue(LineaMovil.objects.filter(numero=numero(204)).exists())

    def test_un_numero_sin_prefijo(self):
        _, analisis = self.lineas_hoja(['7700 900205', '', '', '', '', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'error')

    def test_un_operador_nuevo_se_crea(self):
        importacion, analisis = self.lineas_hoja([numero(206), '', '', 'Telefonía Nueva S.A.', '', '', '', '', '', ''])
        fila = self.fila(analisis)
        self.assertEqual(fila.estado, 'nueva')
        self.assertTrue(any('Telefonía Nueva S.A.' in a for a in fila.avisos), fila.avisos)
        self.importa(importacion)
        self.assertEqual(LineaMovil.objects.get(numero=numero(206)).operador.nombre, 'Telefonía Nueva S.A.')

    def test_uso_diario_crea_lineas_pero_no_operadores(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        importacion, analisis = self.lineas_hoja([numero(207), '', '', self.operador.nombre, '', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'nueva')
        self.importa(importacion)
        self.assertEqual(LineaMovil.objects.get(numero=numero(207)).operador, self.operador)
        _, analisis = self.lineas_hoja([numero(208), '', '', 'Telefonía Nueva S.A.', '', '', '', '', '', ''])
        self.assertEqual(self.fila(analisis).estado, 'error')
        self.assertFalse(Proveedor.objects.filter(nombre='Telefonía Nueva S.A.').exists())

    def test_el_coste_con_la_moneda_y_el_separador_de_ajustes(self):
        importacion, analisis = self.lineas_hoja([numero(209), '', '', '', '', '', '', '', '', '12,50 €'],
                                                 [numero(210), '', '', '', '', '', '', '', '', '1.250,5'])
        self.importa(importacion)
        self.assertEqual(LineaMovil.objects.get(numero=numero(209)).coste_mensual, Decimal('12.50'))
        self.assertEqual(LineaMovil.objects.get(numero=numero(210)).coste_mensual, Decimal('1250.50'))
        Ajustes.objects.filter(pk=1).update(separador_decimal='.', moneda='USD')
        importacion, analisis = self.lineas_hoja([numero(211), '', '', '', '', '', '', '', '', '$ 9.95'])
        self.importa(importacion)
        self.assertEqual(LineaMovil.objects.get(numero=numero(211)).coste_mensual, Decimal('9.95'))

    def test_el_dispositivo_y_su_persona(self):
        importacion, analisis = self.lineas_hoja([numero(212), '', '', '', '', '', self.movil.nombre, '', '', ''])
        self.importa(importacion)
        linea = LineaMovil.objects.get(numero=numero(212))
        self.assertEqual(linea.dispositivo, self.movil)
        # la persona por defecto, la responsable del móvil (b-maq): sin ella, vacía
        self.assertEqual(linea.persona, getattr(self.movil, 'responsable', None))


# ================================================================================================ «Entregado por»
class EntregadoPor(ConPlantillas):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.otra_cuenta = get_user_model().objects.create_user('otra.cuenta', '', None)

    def test_en_una_hoja_por_la_web_es_quien_importa(self):
        importacion, analisis = self.presta_hoja([self.d.pc.nombre, '', 'lucia.pruebas', '', '', '', '', 'otra.cuenta'])
        fila = self.fila(analisis)
        self.assertEqual(fila.estado, 'nueva')
        self.assertFalse(fila.avisos)
        self.importa(importacion)
        self.assertEqual(Prestamo.objects.get(maquina=self.d.pc).entregado_por, self.admin)

    def test_un_csv_tambien(self):
        importacion, analisis = self.sube(csv_=f'Máquina;Persona *;Entregado por\r\n{self.d.pc.nombre};lucia.pruebas;'
                                               'otra.cuenta\r\n', plantilla='prestamos')
        self.assertEqual(self.fila(analisis).estado, 'nueva')
        self.importa(importacion)
        self.assertEqual(Prestamo.objects.get(maquina=self.d.pc).entregado_por, self.admin)

    def test_con_importa_global_la_de_la_celda_si_existe(self):
        contenido = excel_con({'Préstamos': [PRESTAMOS,
                                             [self.d.pc.nombre, '', 'lucia.pruebas', '', '', '', '', 'otra.cuenta'],
                                             [self.otro_pc.nombre, '', 'lucia.pruebas', '', '', '', '', 'no.existe'],
                                             ['', self.d.monitor.en_celda(), 'lucia.pruebas', '', '', '', '', '']]})
        with tal_cual():            # como importa_global
            analisis = proceso.Analisis(contenido, grande=True, solo=['prestamos'])
        con, sin, vacia = analisis.hojas[0].filas
        self.assertFalse(con.avisos)
        self.assertEqual(sin.avisos, ['La cuenta «no.existe» no existe: «Entregado por» queda vacío.'])
        self.assertFalse(vacia.avisos)
        self.assertEqual(Prestamo.objects.get(maquina=self.d.pc).entregado_por, self.otra_cuenta)
        self.assertIsNone(Prestamo.objects.get(maquina=self.otro_pc).entregado_por)
        self.assertIsNone(Prestamo.objects.get(periferico=self.d.monitor).entregado_por)
        self.assertEqual(Prestamo.objects.get(periferico=self.d.monitor).desde, HOY)      # vacía, también hoy

    def libro(self):
        return excel_con({
            'Préstamos': [PRESTAMOS, [self.d.pc.nombre, '', 'lucia.pruebas', '', '', '', '', 'otra.cuenta']],
            'Líneas móviles': [LINEAS, [numero(501), '', '', '', '', '', '', '', '', '']]})

    def test_en_un_libro_entero_lo_lee_un_administrador(self):
        analisis = proceso.Analisis(self.libro(), self.admin, modo=Importacion.Modo.CAMBIOS)
        self.assertTrue(analisis.todo_o_nada)
        importacion = Importacion.objects.create(fichero='libro.xlsx', contenido=self.libro(),
                                                 modo=Importacion.Modo.CAMBIOS, usuario=self.admin,
                                                 estado=Importacion.Estado.COMPROBADA)
        proceso.importa(importacion, self.admin)
        self.assertEqual(Prestamo.objects.get(maquina=self.d.pc).entregado_por, self.otra_cuenta)

    def test_en_un_libro_entero_otra_cuenta_no(self):
        diario = self.usuario_con_grupo('Uso diario')
        importacion = Importacion.objects.create(fichero='libro.xlsx', contenido=self.libro(),
                                                 modo=Importacion.Modo.CAMBIOS, usuario=diario,
                                                 estado=Importacion.Estado.COMPROBADA)
        proceso.importa(importacion, diario)
        self.assertEqual(Prestamo.objects.get(maquina=self.d.pc).entregado_por, diario)

    def test_lo_que_ya_esta_no_cambia_de_entregado_por(self):
        prestamo = self.presta(entregado_por=self.otra_cuenta)
        importacion, analisis = self.presta_hoja(
            [self.d.pc.nombre, '', 'lucia.pruebas', fecha(HOY), fecha(dias(3)), '', '', 'admin'], cambios=True)
        fila = self.fila(analisis)
        self.assertEqual(fila.estado, 'cambia')
        self.assertEqual([c.titulo for c in fila.cambios], ['Devolución prevista'])
        self.importa(importacion)
        analisis = proceso.Analisis(self.libro(), self.admin, modo=Importacion.Modo.CAMBIOS)
        prestamo.refresh_from_db()
        self.assertEqual(prestamo.entregado_por, self.otra_cuenta)
        self.assertEqual(self.filas(analisis, 'Préstamos')[0].estado, 'existe')

    def test_se_exporta_su_usuario(self):
        self.presta(entregado_por=self.otra_cuenta)
        hoja = load_workbook(io.BytesIO(self.exporta('prestamo'))).active
        columna = next(c.column for c in hoja[1] if c.value == 'Entregado por')
        self.assertEqual(hoja.cell(2, columna).value, 'otra.cuenta')


# ================================================================================================ lo fijo, un CSV
class DesdeUnaListaFiltrada(ConPlantillas):
    def test_desde_la_pestana_prestamos_de_una_maquina(self):
        r = self.abre(LISTA_PRESTAMOS + f'?maquina={self.otro_pc.pk}&estado=por_devolver')
        self.assertIn(f'maquina={self.otro_pc.pk}', r.context['url_subir'])
        importacion, analisis = self.sube_desde('prestamos', f'maquina={self.otro_pc.pk}',
                                                csv_='Persona *\r\nlucia.pruebas\r\n', plantilla='prestamos')
        self.assertEqual(self.fila(analisis).estado, 'nueva')
        self.importa(importacion)
        self.assertEqual(Prestamo.objects.get(persona=self.d.lucia).maquina, self.otro_pc)

    def test_desde_las_lineas_de_un_dispositivo(self):
        r = self.abre(LISTA_LINEAS + f'?dispositivo={self.movil.pk}')
        self.assertIn(f'dispositivo={self.movil.pk}', r.context['url_subir'])
        importacion, analisis = self.sube_desde('lineas-moviles', f'dispositivo={self.movil.pk}',
                                                csv_=f'Número *\r\n{numero(601)}\r\n', plantilla='lineas-moviles')
        self.assertEqual(self.fila(analisis).estado, 'nueva')
        self.importa(importacion)
        self.assertEqual(LineaMovil.objects.get(numero=numero(601)).dispositivo, self.movil)

    def test_un_csv_de_lineas(self):
        importacion, analisis = self.sube(
            csv_=f'Número *;Tipo de SIM;Operador;Coste mensual\r\n+44 7700 900602;eSIM;{self.operador.nombre};8,25\r\n',
            plantilla='lineas-moviles')
        self.assertEqual(self.fila(analisis).estado, 'nueva')
        self.importa(importacion)
        linea = LineaMovil.objects.get(numero=numero(602))
        self.assertEqual((linea.tipo_sim, linea.operador, linea.coste_mensual), ('esim', self.operador,
                                                                                 Decimal('8.25')))

    def test_el_csv_exportado_vuelve(self):
        self.linea(603, coste_mensual=Decimal('1250.50'), operador=self.operador)
        contenido = self.abre(reverse('prestamos:lineamovil_exportar'), data={'formato': 'csv'}).content
        self.assertIn('1.250,50 €', contenido.decode('utf-8-sig'))
        importacion, analisis = self.sube(csv_=contenido.decode('utf-8-sig'), plantilla='lineas-moviles')
        self.assertEqual(self.fila(analisis).estado, 'existe')


LISTA_PRESTAMOS = reverse('prestamos:prestamo_lista')
LISTA_LINEAS = reverse('prestamos:lineamovil_lista')


# ================================================================================================ la exportación
class Exportacion(ConsultasFijas):
    def test_sin_consultas_que_crezcan_con_las_filas(self):
        operador = Proveedor.objects.create(nombre='Operador Ejemplo', tipo=['operador'])
        etiqueta = Etiqueta.objects.create(nombre='Móviles')
        cuenta = get_user_model().objects.create_user('entrega.ejemplo', '', None)

        def crea(desde, hasta):
            for n in range(desde, hasta):
                persona = Contacto.objects.create(nombre=f'Persona {n}', login=f'persona.{n}')
                periferico = Periferico.objects.create(tipo=self.d.monitor.tipo, num_inventario=f'MON-9{n:03}')
                Prestamo.objects.create(periferico=periferico, persona=persona, desde=dias(-n - 1),
                                        entregado_por=cuenta)
                maquina = Maquina.objects.create(nombre=f'MOVIL-9{n:03}')
                linea = LineaMovil.objects.create(numero=numero(700 + n), operador=operador, dispositivo=maquina,
                                                  persona=persona)
                linea.etiquetas.add(etiqueta)

        urls = [reverse('prestamos:prestamo_exportar') + f'?formato={f}' for f in ('xlsx', 'csv')]
        urls += [reverse('prestamos:lineamovil_exportar') + f'?formato={f}' for f in ('xlsx', 'csv')]
        self.no_crecen(urls, crea)


# ================================================================================================ los datos de ejemplo
class DatosDeEjemplo(TestCase):
    def test_prestamos_y_lineas(self):
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        self.assertTrue(Prestamo.objects.vencidos().exists())
        self.assertTrue(Prestamo.objects.en_curso().exists())
        self.assertTrue(Prestamo.objects.devueltos().exists())
        self.assertFalse(Prestamo.objects.exclude(entregado_por=None).exists())
        self.assertTrue(LineaMovil.por_renovar().exists())
        self.assertTrue(LineaMovil.objects.filter(estado='baja').exists())
        self.assertTrue(LineaMovil.objects.filter(dispositivo__nombre='fw01', persona=None).exists())
        self.assertLessEqual(LineaMovil.por_renovar().get().fin_permanencia, HOY + timedelta(days=dias_aviso()))
        for linea in LineaMovil.objects.all():
            self.assertTrue(linea.numero.startswith('+447700900'))
        admin = get_user_model().objects.create_superuser('admin', '', None)
        self.client.force_login(admin)
        urls = [LISTA_PRESTAMOS, LISTA_PRESTAMOS + '?estado=vencido', LISTA_LINEAS,
                LISTA_LINEAS + '?situacion=renovar', Prestamo.objects.vencidos().first().get_absolute_url(),
                LineaMovil.objects.first().get_absolute_url()]
        for url in urls:
            self.assertEqual(self.client.get(url, secure=True).status_code, 200, url)
