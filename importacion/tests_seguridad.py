"""
Pruebas de seguridad de la importación:
- cada fichero subido solo lo ven (y revisan, importan, descartan o descargan con sus errores) quien lo subió y los
  superusuarios: lleva datos de tablas que otro administrador quizá no puede ver;
- lo que una fila crea o cambia aparte (el acceso de una máquina, la IP principal de una que ya estaba) pide su
  propio permiso, como en la web;
- ficheros hechos para hacer daño: XML con entidades (la bomba de «mil millones de risas» y la que lee un fichero
  del servidor), un zip que miente sobre lo que ocupa y uno que pasa del tamaño máximo;
- lo exportado no lleva fórmulas: ni en el CSV (apóstrofo delante) ni en el Excel (siempre texto).
"""
import csv
import io
import struct
import time
import zipfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse

from maquinas.models import Acceso, Maquina
from nucleo.pruebas import PruebaWeb

from . import exportar, lectura
from .models import Importacion
from .tests import excel_con
from .vistas import TIPO_XLSX


class Subidas(PruebaWeb):
    """Ayudas: subir un Excel como el usuario que está dentro y revisarlo."""

    def sube(self, hojas, nombre='prueba.xlsx'):
        r = self.client.post(reverse('importacion:subir'),
                             {'fichero': SimpleUploadedFile(nombre, excel_con(hojas), content_type=TIPO_XLSX)})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        return Importacion.objects.order_by('-pk').first()

    def administrador(self, nombre, grupo=None):
        """Una cuenta que no es superusuario ni tiene la marca «Es staff», con los permisos de su grupo (si se dice)."""
        usuario = get_user_model().objects.create_user(nombre, '', None)
        if grupo:
            call_command('prepara_grupos', stdout=io.StringIO())
            usuario.groups.add(Group.objects.get(name=grupo))
        return usuario


class ImportacionesDeOtros(Subidas):
    def test_solo_las_ve_quien_las_subio_y_un_superusuario(self):
        self.client.force_login(self.administrador('ana', 'Uso diario'))
        suya = self.sube({'VDI': [['Nombre *'], ['VDI-ANA']]}, 'personas_de_ana.xlsx')
        self.abre(suya.get_absolute_url())
        # otra persona que importa (da de alta fabricantes) sin permisos sobre esas tablas: ni la ve en la lista ni
        # la abre
        otro = self.administrador('otro')
        otro.user_permissions.add(Permission.objects.get(codename='add_fabricante'))
        self.client.force_login(otro)
        self.assertNotContains(self.abre(reverse('importacion:inicio')), 'personas_de_ana.xlsx')
        self.abre(suya.get_absolute_url(), 404)
        self.abre(reverse('importacion:errores', args=[suya.pk]), 404)
        self.assertEqual(self.client.post(reverse('importacion:importar', args=[suya.pk]), {'huella': 'x'}).status_code,
                         404)
        self.assertEqual(self.client.post(reverse('importacion:descartar', args=[suya.pk])).status_code, 404)
        suya.refresh_from_db()
        self.assertEqual(suya.estado, Importacion.Estado.COMPROBADA)
        self.assertFalse(Maquina.objects.filter(nombre='VDI-ANA').exists())
        # el superusuario las ve todas
        self.client.force_login(self.admin)
        self.assertContains(self.abre(reverse('importacion:inicio')), 'personas_de_ana.xlsx')
        self.abre(suya.get_absolute_url())


class LoQueSeCreaAparte(Subidas):
    def test_el_acceso_de_una_maquina_pide_su_permiso(self):
        # «Uso diario» da de alta máquinas, pero en la web no puede añadir accesos: al importar, tampoco
        self.client.force_login(self.administrador('diario', 'Uso diario'))
        importacion = self.sube({'Servidor': [['Nombre *', 'URL de la aplicación'],
                                              ['srv-con-acceso', 'https://nuevo.example.org'], ['srv-sin-acceso', '']]})
        analisis = self.abre(importacion.get_absolute_url()).context['analisis']
        con, sin = next(h for h in analisis.hojas if h.titulo == 'Servidor').filas
        self.assertIn('No tienes permiso para añadir accesos («Acceso»).', con.errores)
        self.assertEqual(sin.estado, 'nueva')
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': analisis.huella()})
        self.assertRedirects(r, importacion.get_absolute_url())
        self.assertEqual(list(Maquina.objects.filter(nombre__startswith='srv-').filter(nombre__endswith='acceso')
                              .values_list('nombre', flat=True)), ['srv-sin-acceso'])
        self.assertFalse(Acceso.objects.filter(direccion='https://nuevo.example.org').exists())

    def test_la_ip_principal_de_una_maquina_pide_poder_cambiarla(self):
        # quien da de alta IPs pero no cambia máquinas no puede hacerla la principal de una que ya estaba
        ana = self.administrador('ana')
        ana.user_permissions.add(*Permission.objects.filter(codename__in=('add_direccionip', 'view_direccionip')))
        self.client.force_login(ana)
        importacion = self.sube({'Direcciones IP': [['Dirección *', 'Máquina', 'Principal'],
                                                    ['10.20.0.99', 'OFICINAPC042', 'Sí'],
                                                    ['10.20.0.98', 'OFICINAPC042', '']]})
        analisis = self.abre(importacion.get_absolute_url()).context['analisis']
        principal, otra = next(h for h in analisis.hojas if h.titulo == 'Direcciones IP').filas
        self.assertIn('No tienes permiso para cambiar la IP principal de OFICINAPC042.', principal.errores)
        self.assertEqual(otra.estado, 'nueva')


def con_parte(contenido, nombre, xml):
    """El mismo .xlsx con una de sus partes (xl/worksheets/sheet1.xml...) cambiada."""
    original, salida = zipfile.ZipFile(io.BytesIO(contenido)), io.BytesIO()
    with zipfile.ZipFile(salida, 'w', zipfile.ZIP_DEFLATED) as z:
        for parte in original.namelist():
            z.writestr(parte, xml.encode() if parte == nombre else original.read(parte))
    return salida.getvalue()


def miente_su_tamano(contenido, nombre, tamano):
    """El .xlsx diciendo que esa parte ocupa `tamano` bytes descomprimida (en sus dos cabeceras del zip): así es
    una bomba zip, que pasa por pequeña y ocupa mucho más al descomprimirla."""
    datos = bytearray(contenido)
    for firma, desplazamiento in ((b'PK\x03\x04', 22), (b'PK\x01\x02', 24)):
        posicion = datos.find(firma)
        while posicion >= 0:
            largo_nombre = struct.unpack_from('<H', datos, posicion + (26 if firma == b'PK\x03\x04' else 28))[0]
            inicio = posicion + (30 if firma == b'PK\x03\x04' else 46)
            if datos[inicio:inicio + largo_nombre] == nombre.encode():
                struct.pack_into('<I', datos, posicion + desplazamiento, tamano)
            posicion = datos.find(firma, posicion + 4)
    return bytes(datos)


HOJA = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="inlineStr"><is><t>Nombre</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>{}</t></is></c></row></sheetData></worksheet>')
RISAS = ('<!DOCTYPE hoja [<!ENTITY a "jajajajajajajajajaja">'
         + ''.join(f'<!ENTITY {chr(98 + n)} "{("&" + chr(97 + n) + ";") * 10}">' for n in range(8)) + ']>')


class FicherosMaliciosos(Subidas):
    def sube_bytes(self, contenido, nombre='prueba.xlsx'):
        return self.client.post(reverse('importacion:subir'),
                                {'fichero': SimpleUploadedFile(nombre, contenido, content_type=TIPO_XLSX)})

    def test_xml_con_entidades(self):
        base = excel_con({'VDI': [['Nombre *'], ['VDI-X']]})
        casos = {
            # mil millones de risas: diez entidades que se multiplican por diez cada una
            'bomba en la hoja': ('xl/worksheets/sheet1.xml', RISAS + HOJA.format('&i;')),
            'bomba en el libro': ('xl/workbook.xml', RISAS + zipfile.ZipFile(io.BytesIO(base)).read(
                'xl/workbook.xml').decode().split('?>', 1)[-1]),
            # una entidad externa que leería un fichero del servidor
            'fichero del servidor': ('xl/worksheets/sheet1.xml',
                                     '<!DOCTYPE hoja [<!ENTITY f SYSTEM "file:///etc/passwd">]>' + HOJA.format('&f;')),
        }
        for caso, (parte, xml) in casos.items():
            with self.subTest(caso):
                inicio = time.monotonic()
                r = self.sube_bytes(con_parte(base, parte, xml))
                self.assertContains(r, 'No se puede leer el Excel', status_code=400)
                self.assertNotIn('root:', r.content.decode())
                self.assertLess(time.monotonic() - inicio, 10)
        self.assertFalse(Importacion.objects.exists())

    def test_bomba_zip(self):
        # una hoja de 40 MB (comprimida, unos 40 KB) que dice ocupar 2 KB: no se descomprime más de lo que dice
        base = excel_con({'VDI': [['Nombre *'], ['VDI-X']]})
        grande = con_parte(base, 'xl/worksheets/sheet1.xml', HOJA.format(' ' * (40 * 1024 * 1024)))
        self.assertLess(len(grande), lectura.MAX_BYTES)
        inicio = time.monotonic()
        r = self.sube_bytes(miente_su_tamano(grande, 'xl/worksheets/sheet1.xml', 2048))
        self.assertContains(r, 'No se puede leer el Excel', status_code=400)
        self.assertLess(time.monotonic() - inicio, 10)
        # y si dice la verdad, no se cuenta al subirlo (va a la cola) y no pasa de los límites de la cola
        self.assertFalse(lectura.al_momento(grande)[0])
        with mock.patch.object(lectura, 'MAX_DESCOMPRIMIDO_GRANDE', 30 * 1024 * 1024):
            self.assertContains(self.sube_bytes(grande), 'demasiado grande por dentro', status_code=400)
        self.assertFalse(Importacion.objects.exists())

    def test_tamano_maximo(self):
        r = self.sube_bytes(b'x' * (lectura.MAX_BYTES + 1), 'enorme.csv')
        self.assertContains(r, 'Ocupa más de 20 MB', status_code=400)
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'más de 20 MB'):
            lectura.lee(b'PK' + b'x' * lectura.MAX_BYTES)


class EnSegundoPlano(Subidas):
    """Lo de la cola (segundo_plano.py) solo lo ven quien lo subió y un superusuario, y la revisión guardada de un
    «Sobrescribir», solo un administrador."""

    def test_otra_cuenta_no_ve_ni_para_lo_ajeno(self):
        from . import segundo_plano
        self.client.force_login(self.administrador('ana', 'Uso diario'))
        with mock.patch.object(lectura, 'FILAS_AL_MOMENTO', 1):
            suya = self.sube({'VDI': [['Nombre *'], ['VDI-ANA'], ['VDI-ANA-2']]})
        self.assertTrue(suya.en_segundo_plano)
        self.abre(reverse('importacion:progreso', args=[suya.pk]))
        otro = self.administrador('otro')
        otro.user_permissions.add(Permission.objects.get(codename='add_fabricante'))
        self.client.force_login(otro)
        for nombre in ('progreso', 'revision_descargar'):
            self.abre(reverse(f'importacion:{nombre}', args=[suya.pk]), 404)
        for nombre in ('parar', 'revisar'):
            self.assertEqual(self.client.post(reverse(f'importacion:{nombre}', args=[suya.pk])).status_code, 404)
        tarea = suya.tareas.get()
        self.assertEqual((tarea.estado, tarea.parar), ('en_cola', False))
        segundo_plano.atiende_pendientes()
        self.abre(reverse('importacion:revision_descargar', args=[suya.pk]), 404)
        self.abre(reverse('importacion:errores', args=[suya.pk]), 404)

    def test_la_revision_guardada_de_sobrescribir_solo_la_ve_un_administrador(self):
        from . import segundo_plano
        diario = self.administrador('diario', 'Uso diario')
        self.client.force_login(diario)
        suya = self.sube({'Sedes': [['Nombre *'], ['Sede web']], 'Etiquetas': [['Nombre *'], ['Web']]})
        self.client.force_login(self.admin)
        self.client.post(reverse('importacion:modo', args=[suya.pk]), {'modo': 'sobrescribir'})
        segundo_plano.atiende_pendientes()
        suya.refresh_from_db()
        self.assertTrue(suya.revision)
        self.assertIn('analisis', self.abre(suya.get_absolute_url()).context)
        self.client.force_login(diario)
        pagina = self.abre(suya.get_absolute_url())
        self.assertNotIn('analisis', pagina.context)
        self.assertContains(pagina, 'solo lo puede revisar e importar un administrador')
        with self.assertLogs('django.request', 'WARNING'):
            for nombre in ('revision_descargar', 'errores', 'progreso'):
                self.abre(reverse(f'importacion:{nombre}', args=[suya.pk]), 403)
            self.assertEqual(self.client.post(reverse('importacion:revisar', args=[suya.pk])).status_code, 403)

    def test_un_zip_que_miente_no_llega_a_contarse(self):
        base = excel_con({'VDI': [['Nombre *'], ['VDI-X']]})
        grande = con_parte(base, 'xl/worksheets/sheet1.xml', HOJA.format(' ' * (40 * 1024 * 1024)))
        inicio = time.monotonic()
        with mock.patch.object(lectura, 'cuenta', wraps=lectura.cuenta) as cuenta, \
                self.assertRaisesMessage(lectura.FicheroInvalido, 'No se puede leer el Excel'):
            lectura.al_momento(miente_su_tamano(grande, 'xl/worksheets/sheet1.xml', 2048))
        self.assertLess(time.monotonic() - inicio, 10)
        self.assertEqual(cuenta.call_count, 1)          # empieza a contar y se corta en cuanto lo ve


class ExportarSinFormulas(PruebaWeb):
    def test_csv(self):
        from ubicaciones.models import Sede
        for n, nombre in enumerate(('=1+1', '+1', '-1+1', '@SUMA(1)', '\t=1+1', '\r=1+1')):
            Sede.objects.create(nombre=nombre, direccion=f'Calle del Ejemplo {n}')
        texto = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=csv').content.decode('utf-8-sig')
        celdas = [c for linea in csv.reader(io.StringIO(texto, newline=''), delimiter=';') for c in linea]
        for celda in celdas:
            self.assertFalse(celda.startswith(exportar.PELIGROSOS), repr(celda))
        self.assertIn("'\t=1+1", celdas)
        # y al volver a importarlo se le quita el apóstrofo
        self.assertEqual(lectura._sin_apostrofo("'\t=1+1"), '\t=1+1')
        self.assertEqual(lectura._sin_apostrofo("'\r=1+1"), '\r=1+1')

    def test_excel(self):
        from openpyxl import load_workbook

        from ubicaciones.models import Sede
        Sede.objects.create(nombre='=HYPERLINK("https://example.org","pincha")')
        r = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=xlsx')
        hoja = load_workbook(io.BytesIO(r.content)).active
        celdas = [c for fila in hoja.iter_rows() for c in fila if c.value and str(c.value).startswith('=')]
        self.assertEqual([c.data_type for c in celdas], ['s'])            # texto, no una fórmula
