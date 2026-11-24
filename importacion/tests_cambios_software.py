"""
«Altas y cambios» (y «Solo altas») en las plantillas escritas del software y los contratos, con el motor de importar
(importacion/reglas.py): las aplicaciones («Desplegada en» solo añade; «Usada por», por la ruta de cada grupo), los
despliegues (por su ID), las licencias (el departamento por su ruta, la aplicación, la periodicidad, «Se renueva sola»,
un proveedor nuevo y «Asignada a personas», que solo añade), las asignaciones de licencias (su Hasta), los certificados
(«Sustituye a», que retira al anterior, y el nº de serie con separadores) y el catálogo del software (su licencia,
también la que crea la hoja «Licencias» del mismo fichero), en la web y en importa_global --fusionar; y los valores
fijos al importar desde la lista filtrada del software de una máquina y de las asignaciones de una licencia.
Con datos inventados.
"""
import io
import tempfile
from datetime import timedelta
from pathlib import Path

from django.core.management import call_command
from django.utils import timezone

from aplicaciones.models import Aplicacion, Despliegue, Entorno, Software, SoftwareInstalado
from certificados.models import Certificado
from licencias.models import AsignacionLicencia, Licencia
from nucleo.ajustes import leidos
from nucleo.models import Proveedor
from personas.models import GrupoContactos

from . import exportar
from .reglas import texto_id
from .tests import excel_con
from .tests_cambios import Cambios
from .tests_fijos import Fijos

HOY = timezone.localdate()


def fecha(dia):
    return f'{dia:%d/%m/%Y}'


class SoftwareYContratos(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.sistemas = GrupoContactos.objects.create(nombre='Sistemas de pruebas', padre=cls.d.grupo)

    def id_de(self, objeto):
        return texto_id(objeto, leidos().id_instalacion)

    def test_licencia_que_ya_esta(self):
        d = self.d
        licencia = d.licencia_caducada
        cabecera = ['ID', 'Producto *', 'Departamento', 'Para la aplicación', 'Periodicidad del pago', 'Se renueva sola',
                    'Proveedor']
        importacion, analisis = self.sube({'Licencias': [cabecera, [
            self.id_de(licencia), licencia.producto, 'Unidad de Pruebas / Sistemas de pruebas', 'wiki', 'Mensual', 'Sí',
            'Proveedor Nuevo de Licencias']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('cambia', []))
        self.assertEqual(sorted(self.cambios(fila)), [
            'Departamento: (vacío) → Unidad de Pruebas / Sistemas de pruebas',
            'Para la aplicación: (vacío) → WIKI', 'Periodicidad del pago: Anual → Mensual',
            'Proveedor: (vacío) → Proveedor Nuevo de Licencias (se crea al importar)', 'Se renueva sola: No → Sí'])
        self.assertIn('Se creará el proveedor «Proveedor Nuevo de Licencias».', fila.avisos)
        resultado = self.importa(importacion)
        self.assertEqual((resultado['cambiadas'], resultado['errores']), (1, 0), resultado)
        licencia.refresh_from_db()
        self.assertEqual((licencia.departamento, licencia.para_la_aplicacion, licencia.periodicidad,
                          licencia.se_renueva_sola, licencia.proveedor.nombre),
                         (self.sistemas, d.wiki, 'mensual', True, 'Proveedor Nuevo de Licencias'))

    def test_en_solo_altas_la_licencia_no_cambia(self):
        licencia = self.d.licencia_caducada
        importacion, analisis = self.sube({'Licencias': [['ID', 'Producto *', 'Periodicidad del pago'], [
            self.id_de(licencia), licencia.producto, 'Mensual']]}, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.cambios), ('existe', []))
        self.importa(importacion)
        licencia.refresh_from_db()
        self.assertEqual(licencia.periodicidad, 'anual')

    def test_asignada_a_personas_y_sus_puestos(self):
        # la que caduca pronto tiene 1 puesto y ya está asignada a dos (una persona y una máquina)
        licencia = self.d.licencia_pronto
        _, analisis = self.sube({'Licencias': [['ID', 'Asignada a personas', 'Asignada a máquinas'], [
            self.id_de(licencia), 'lucia.pruebas, inigo.ejemplo', 'OFICINAPC042, srv-web']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'cambia')
        self.assertEqual(self.cambios(fila), ['Asignada a personas: lucia.pruebas → lucia.pruebas, inigo.ejemplo',
                                              'Asignada a máquinas: OFICINAPC042 → OFICINAPC042, srv-web'])
        self.assertIn('Asignada a 4 y tiene 1 puesto: saldrá en rojo.', fila.avisos)

    def test_aplicacion_desplegada_en_y_usada_por(self):
        d = self.d
        cabecera = ['Nombre *', 'Desplegada en', 'Usada por']
        importacion, analisis = self.sube({'Aplicaciones': [cabecera, [
            'WIKI', 'srv-web, OFICINAPC042', 'Unidad de Pruebas / Sistemas de pruebas']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'cambia', fila.errores)
        self.assertEqual(self.cambios(fila), ['Usada por: (vacío) → Unidad de Pruebas / Sistemas de pruebas',
                                              'Desplegada en: srv-web → srv-web, OFICINAPC042'])
        self.importa(importacion)
        self.assertEqual(list(d.wiki.usada_por.all()), [self.sistemas])
        nuevo = Despliegue.objects.get(aplicacion=d.wiki, maquina=d.pc)
        self.assertEqual((nuevo.entorno, nuevo.funcion), (Entorno.PRODUCCION, ''))
        d.despliegue.refresh_from_db()
        self.assertEqual((d.despliegue.funcion, d.despliegue.puerto), ('Frontal web', 443))     # el que había, igual
        # se exporta por su ruta, como se lee
        valores = exportar.Valores(Aplicacion.objects.filter(pk=d.wiki.pk))
        self.assertEqual(valores.de(d.wiki, 'usada_por'), 'Unidad de Pruebas / Sistemas de pruebas')
        # «(borrar)» no vale: solo añade
        _, analisis = self.sube({'Aplicaciones': [cabecera, ['WIKI', '(borrar)', '']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertIn('Desplegada en: «(borrar)» no vale: esta columna solo añade', ' '.join(fila.errores))

    def test_despliegue_por_su_id(self):
        d = self.d
        importacion, analisis = self.sube({'Despliegues': [['ID', 'Aplicación *', 'Máquina *', 'Función', 'Puerto'], [
            self.id_de(d.despliegue), 'WIKI', 'srv-web', 'Servidor web', '8443']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.por), ('cambia', 'el mismo ID'))
        self.assertEqual(sorted(self.cambios(fila)), ['Función: Frontal web → Servidor web', 'Puerto: 443 → 8443'])
        self.importa(importacion)
        d.despliegue.refresh_from_db()
        self.assertEqual((d.despliegue.funcion, d.despliegue.puerto), ('Servidor web', 8443))

    def test_asignacion_que_termina(self):
        d = self.d
        hasta = HOY + timedelta(days=5)
        importacion, analisis = self.sube({'Asignaciones de licencias': [
            ['Licencia (producto) *', 'Persona', 'Hasta'], [d.licencia_pronto.producto, 'lucia.pruebas', fecha(hasta)]]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.por, fila.existente), ('cambia', 'esa persona ya la tiene', d.asig_licencia))
        self.assertEqual(self.cambios(fila), [f'Hasta: (vacío) → {fecha(hasta)}'])
        self.importa(importacion)
        d.asig_licencia.refresh_from_db()
        self.assertEqual(d.asig_licencia.hasta, hasta)

    def test_certificado_sustituye_a_y_su_numero_de_serie(self):
        d = self.d
        renovacion = Certificado.objects.create(nombre_comun='intranet.example.org', caducidad=HOY + timedelta(days=375))
        anterior = f'intranet.example.org (caduca {fecha(d.certificado_pronto.caducidad)})'
        importacion, analisis = self.sube({'Certificados': [['ID', 'Nº de serie', 'Sustituye a'], [
            self.id_de(renovacion), '0a:1b-2c 3d', anterior]]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('cambia', []))
        self.assertEqual(self.cambios(fila), ['Nº de serie: (vacío) → 0A1B2C3D', f'Sustituye a: (vacío) → {anterior}'])
        self.assertIn(f'Al importarlo, «{anterior}» pasa a Retirado: lo sustituye.', fila.avisos)
        self.importa(importacion)
        renovacion.refresh_from_db()
        d.certificado_pronto.refresh_from_db()
        self.assertEqual((renovacion.num_serie, renovacion.sustituye_a, d.certificado_pronto.retirado),
                         ('0A1B2C3D', d.certificado_pronto, True))

    def test_certificado_sustituye_a_otra_fila_de_la_hoja(self):
        """El «Sustituye a» de una fila que ya está puede ser una fila nueva de más arriba de su hoja."""
        renovacion = Certificado.objects.create(nombre_comun='portal.example.org', caducidad=HOY + timedelta(days=400))
        cabecera = ['ID', 'Nombre (CN) *', 'Caduca *', 'Sustituye a']
        caduca = HOY + timedelta(days=30)
        importacion, analisis = self.sube({'Certificados': [
            cabecera, ['', 'portal.example.org', fecha(caduca), ''],
            [self.id_de(renovacion), '', '', f'portal.example.org (caduca {fecha(caduca)})']]})
        nueva, cambia = self.filas(analisis)
        self.assertEqual((nueva.estado, cambia.estado), ('nueva', 'cambia'), cambia.errores)
        self.assertEqual(self.cambios(cambia),
                         [f'Sustituye a: (vacío) → portal.example.org (caduca {fecha(caduca)}) (se crea al importar)'])
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas'], resultado['errores']), (1, 1, 0), resultado)
        renovacion.refresh_from_db()
        self.assertEqual((renovacion.sustituye_a.caducidad, renovacion.sustituye_a.retirado), (caduca, True))

    def test_software_con_su_licencia(self):
        d = self.d
        dos = [Licencia.objects.create(producto='Suite de pruebas', contrato=c) for c in ('C-1', 'C-2')]
        importacion, analisis = self.sube({'Software': [['Nombre *', 'Versión', 'Licencia'],
                                                        ['Tomcat', '9.0.85', 'Suite de pruebas · C-2']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'cambia', fila.errores)
        self.assertEqual(len(fila.cambios), 1)
        self.assertTrue(self.cambios(fila)[0].startswith('Licencia: (vacío) → Suite de pruebas'), self.cambios(fila))
        self.importa(importacion)
        d.tomcat.refresh_from_db()
        self.assertEqual(d.tomcat.licencia, dos[1])
        # con el producto solo, la que no tiene contrato, con su aviso, también en lo que ya está
        sin_contrato = Licencia.objects.create(producto='Suite de pruebas')
        importacion, analisis = self.sube({'Software': [['Nombre *', 'Versión', 'Licencia'],
                                                        ['Tomcat', '9.0.85', 'Suite de pruebas']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'cambia')
        self.assertIn('Hay más licencias «Suite de pruebas»: se usa la que no tiene contrato.', fila.avisos)
        self.importa(importacion)
        d.tomcat.refresh_from_db()
        self.assertEqual(d.tomcat.licencia, sin_contrato)

    def test_software_con_la_licencia_de_la_hoja_licencias(self):
        d = self.d
        importacion, analisis = self.sube({
            'Licencias': [['Producto *', 'Nº de contrato o referencia'], ['Licencia de la hoja', 'LH-1']],
            'Software': [['Nombre *', 'Versión', 'Licencia'], ['Tomcat', '9.0.85', 'Licencia de la hoja']]})
        fila, = self.filas(analisis, 'Software')
        self.assertEqual(fila.estado, 'cambia', fila.errores)
        self.assertEqual(self.cambios(fila), ['Licencia: (vacío) → Licencia de la hoja · LH-1 (se crea al importar)'])
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas'], resultado['errores']), (1, 1, 0), resultado)
        d.tomcat.refresh_from_db()
        self.assertEqual((d.tomcat.licencia.producto, d.tomcat.licencia.contrato), ('Licencia de la hoja', 'LH-1'))

    def test_fusionar_con_importa_global(self):
        """importa_global --fusionar: lo mismo, todo o nada y sin los límites de la página."""
        d = self.d
        libro = excel_con({
            'Licencias': [['ID', 'Producto *', 'Departamento', 'Proveedor'],
                          [self.id_de(d.licencia_caducada), d.licencia_caducada.producto, 'Sistemas de pruebas',
                           'Proveedor de la fusión']],
            'Software': [['Nombre *', 'Versión', 'Licencia'], ['Tomcat', '9.0.85', d.licencia_perpetua.producto]]})
        with tempfile.TemporaryDirectory() as carpeta:
            fichero = Path(carpeta) / 'fusionar.xlsx'
            fichero.write_bytes(libro)
            salida = io.StringIO()
            call_command('importa_global', str(fichero), fusionar=True, stdout=salida, stderr=io.StringIO())
        self.assertIn('cambiadas 2', salida.getvalue())
        d.licencia_caducada.refresh_from_db()
        d.tomcat.refresh_from_db()
        self.assertEqual((d.licencia_caducada.departamento, d.licencia_caducada.proveedor.nombre, d.tomcat.licencia),
                         (self.sistemas, 'Proveedor de la fusión', d.licencia_perpetua))
        self.assertTrue(Proveedor.objects.filter(nombre='Proveedor de la fusión').exists())
        self.assertFalse(Software.objects.filter(nombre='Tomcat').exclude(pk=d.tomcat.pk).exists())


class DesdeLasListasDelSoftware(Fijos):
    """Lo que fija la lista filtrada en las plantillas escritas del software y de las licencias."""

    def test_el_software_de_una_maquina(self):
        d = self.d
        importacion, analisis = self.sube_desde('software-instalado', f'maquina={d.vm.pk}', csv_=(
            'Software *;Versión\r\nTomcat;9.0.85\r\nJava;21\r\n'), plantilla='software-instalado')
        self.assertEqual(importacion.fijos, {'software-instalado': {'maquina': 'srv-web'}})
        ya, nuevo = self.filas(analisis)
        self.assertEqual((ya.estado, ya.existente, nuevo.estado), ('existe', d.software_vm, 'nueva'))
        self.importa(importacion)
        self.assertTrue(SoftwareInstalado.objects.filter(maquina=d.vm, software__nombre='Java',
                                                         software__version='21').exists())

    def test_las_asignaciones_de_una_licencia(self):
        d = self.d
        importacion, analisis = self.sube_desde('asignaciones-de-licencias', f'licencia={d.licencia_perpetua.pk}',
                                                csv_='Persona\r\ninigo.ejemplo\r\n',
                                                plantilla='asignaciones-de-licencias')
        self.assertEqual(importacion.fijos, {'asignaciones-de-licencias': {'licencia': 'Visio 2021'}})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'nueva', fila.errores)
        self.importa(importacion)
        self.assertTrue(AsignacionLicencia.objects.filter(licencia=d.licencia_perpetua, contacto=d.inigo).exists())
