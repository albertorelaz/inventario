"""
Pruebas de lo que se hace dentro de la petición al subir un fichero que va a la cola: no se abre con openpyxl (que
carga entero lo que no son las hojas, como los textos de sharedStrings.xml), sino que solo se leen los nombres de sus
hojas del índice del libro (lectura.nombres_de_hojas), con los límites de lo que admite la cola (MAX_PARTES y
MAX_DESCOMPRIMIDO_GRANDE); la hoja de los VRF, por su nombre. Y de la página de una importación en la cola: enseña la
tarea en marcha antes que la que espera detrás, Parar las para todas, y el Excel de los errores de lo revisado al
momento no espera a otra importación. Con datos inventados.
"""
import io
import time
import zipfile
from unittest import mock

from django.contrib.messages import get_messages
from django.test import SimpleTestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from nucleo.models import Ajustes

from . import lectura, segundo_plano, vistas
from .models import Importacion, Tarea
from .tests import excel_con
from .tests_avance import OtraImportacionLoTiene
from .tests_segundo_plano_web import AL_MOMENTO, LIBRO, EnLaPagina

MB = 1024 * 1024


def con_textos(contenido, tamano):
    """El mismo .xlsx con unos textos (xl/sharedStrings.xml) que ocupan descomprimidos unos `tamano` bytes (y casi
    nada comprimidos)."""
    original, salida = zipfile.ZipFile(io.BytesIO(contenido)), io.BytesIO()
    textos = ('<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="1" uniqueCount="1">'
              f'<si><t>{"a" * tamano}</t></si></sst>').encode()
    with zipfile.ZipFile(salida, 'w', zipfile.ZIP_DEFLATED) as z:
        for parte in original.namelist():
            if parte != 'xl/sharedStrings.xml':
                z.writestr(parte, original.read(parte))
        z.writestr('xl/sharedStrings.xml', textos)
    return salida.getvalue()


class LosNombresDeLasHojas(SimpleTestCase):
    def test_como_los_lee_openpyxl(self):
        libro = Workbook()
        libro.active.title = 'Sedes'
        for nombre in ('A & B <c> "d"', "Ñandú 'x'", 'Oculta'):
            libro.create_sheet(nombre)
        libro['Oculta'].sheet_state = 'hidden'
        salida = io.BytesIO()
        libro.save(salida)
        contenido = salida.getvalue()
        self.assertEqual(lectura.nombres_de_hojas(contenido), load_workbook(io.BytesIO(contenido)).sheetnames)

    def test_lo_que_no_es_un_excel(self):
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'No es un Excel .xlsx'):
            lectura.nombres_de_hojas(b'no es un excel')
        sin_indice = io.BytesIO()
        with zipfile.ZipFile(sin_indice, 'w') as z:
            z.writestr('algo.txt', 'nada')
        with self.assertRaisesMessage(lectura.FicheroInvalido, 'No se puede leer el Excel'):
            lectura.nombres_de_hojas(sin_indice.getvalue())


class AlSubirloNoSeAbre(EnLaPagina):
    """Un .xlsx pequeño con unos textos enormes por dentro (más que MAX_DESCOMPRIMIDO): va a la cola sin que la
    petición lo abra con openpyxl; con más de lo que admite la cola, el error de siempre, también sin abrirlo."""

    def setUp(self):
        super().setUp()
        self.grande = con_textos(excel_con({'Sedes': [['Nombre *'], ['Sede del zip']]}), 30 * MB)
        self.assertLess(len(self.grande), MB)
        self.assertGreater(sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(self.grande)).infolist()),
                           lectura.MAX_DESCOMPRIMIDO)

    def test_va_a_la_cola_sin_abrirlo(self):
        inicio = time.monotonic()
        with mock.patch.object(lectura, 'load_workbook', wraps=lectura.load_workbook) as abre:
            i = self.sube(self.grande)
            self.abre(i.get_absolute_url())
        self.assertLess(time.monotonic() - inicio, 10)
        abre.assert_not_called()
        self.assertTrue(i.en_segundo_plano)
        self.assertEqual(i.entidad, 'sedes')
        t = Tarea.objects.get(importacion=i)
        self.assertEqual((t.tipo, t.datos['porque']), (Tarea.Tipo.REVISAR, segundo_plano.GRANDE))

    def test_con_mas_de_lo_que_admite_la_cola(self):
        for limite in ({'MAX_PARTES': 20 * MB}, {'MAX_DESCOMPRIMIDO_GRANDE': 20 * MB}):
            with self.subTest(limite), mock.patch.multiple(lectura, **limite), \
                    mock.patch.object(lectura, 'load_workbook', wraps=lectura.load_workbook) as abre:
                inicio = time.monotonic()
                r = self.sube(self.grande, codigo=400)
                self.assertLess(time.monotonic() - inicio, 10)
                self.assertContains(r, 'demasiado grande por dentro', status_code=400)
                abre.assert_not_called()
        self.assertFalse(Importacion.objects.exists())

    def test_la_hoja_de_los_vrf_por_su_nombre(self):
        """Sin «Usa VRF», quien puede marcarlo sube un fichero grande con solo la hoja de los VRF: se reconoce por su
        nombre, sin abrirlo, y va a la cola."""
        from red.models import VRF

        from .automaticas import paginas, plantilla_de
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(usa_vrf=False)
        hoja = plantilla_de(VRF, paginas()[VRF]).hoja
        contenido = excel_con({hoja: [['Nombre *'], ['VRF-A']]})
        with mock.patch.object(lectura, 'MAX_BYTES_AL_MOMENTO', 100), \
                mock.patch.object(lectura, 'load_workbook', wraps=lectura.load_workbook) as abre:
            i = self.sube(contenido)
        abre.assert_not_called()
        self.assertTrue(i.en_segundo_plano)
        self.assertFalse(Ajustes.actuales().usa_vrf)    # no se marca hasta importarlo


class LaTareaDeLaPagina(EnLaPagina):
    def test_la_que_esta_en_marcha_y_parar_las_para_todas(self):
        with mock.patch(AL_MOMENTO, 0):
            i = self.sube(excel_con({'Sedes': [['Nombre *'], ['Sede uno']]}))
        en_marcha = Tarea.objects.get(importacion=i)
        Tarea.objects.filter(pk=en_marcha.pk).update(estado=Tarea.Estado.EN_MARCHA, fase='Revisando')
        detras = segundo_plano.encola(i, Tarea.Tipo.REVISAR, self.admin)       # «Volver a revisar»: va detrás
        self.assertNotEqual(detras.pk, en_marcha.pk)
        self.assertEqual(vistas.ultima_tarea(i).pk, en_marcha.pk)
        self.assertEqual(self.abre(i.get_absolute_url()).context['tarea'].pk, en_marcha.pk)
        r = self.client.post(reverse('importacion:parar', args=[i.pk]))
        self.assertRedirects(r, i.get_absolute_url(), fetch_redirect_response=False)
        en_marcha.refresh_from_db()
        detras.refresh_from_db()
        self.assertEqual((en_marcha.estado, en_marcha.parar), (Tarea.Estado.EN_MARCHA, True))
        self.assertEqual((detras.estado, detras.error), (Tarea.Estado.PARADA, segundo_plano.PARADA_ANTES))
        self.assertIn('Se está parando: no se guardará nada de lo que llevaba.', [str(m) for m in get_messages(r.wsgi_request)])
        # el panel sigue con la que se está parando, sin el botón
        panel = self.abre(reverse('importacion:progreso', args=[i.pk]))
        self.assertContains(panel, 'Parándose')
        self.assertNotContains(panel, reverse('importacion:parar', args=[i.pk]))
        # acabada, la última
        Tarea.objects.filter(pk=en_marcha.pk).update(estado=Tarea.Estado.PARADA)
        self.assertEqual(vistas.ultima_tarea(i).pk, detras.pk)

    def test_el_panel_de_sobrescribir_avisa(self):
        i = self.sube(excel_con(LIBRO))
        Importacion.objects.filter(pk=i.pk).update(modo=Importacion.Modo.SOBRESCRIBIR)
        Tarea.objects.create(importacion=i, tipo=Tarea.Tipo.REVISAR, estado=Tarea.Estado.EN_MARCHA,
                             pedida_por=self.admin)
        self.assertContains(self.abre(reverse('importacion:progreso', args=[i.pk])),
                            'no se puede guardar casi nada en el inventario')

    def test_el_excel_de_los_errores_no_espera(self):
        """Lo revisado al momento (un Excel de varias hojas en «Solo altas»: todo o nada) con otra importación en
        marcha: el Excel de los errores no espera a que acabe (se cortaría a los 60 s)."""
        i = self.sube(excel_con(LIBRO))
        self.assertFalse(i.en_segundo_plano)
        with OtraImportacionLoTiene():
            inicio = time.monotonic()
            r = self.client.get(reverse('importacion:errores', args=[i.pk]))
            self.assertLess(time.monotonic() - inicio, 10)
        self.assertRedirects(r, i.get_absolute_url(), fetch_redirect_response=False)
        self.assertIn(vistas.ERRORES_OCUPADA, [str(m) for m in get_messages(r.wsgi_request)])
        self.assertEqual(self.client.get(reverse('importacion:errores', args=[i.pk])).status_code, 200)
