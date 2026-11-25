"""
El fabricante de una MAC (nucleo/fabricantes.py), sin internet, con una lista de mentira en el formato de la de arp-scan
(INVENTARIO_OUI), y dónde se enseña: listas de IPs y de MACs, fichas, formularios y exportaciones.

Las MACs son de las administradas localmente (02:...), las que no son de ningún fabricante; la lista de mentira les da
un nombre para probar.
"""
import os
import tempfile

from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import reverse

from . import fabricantes
from .ficha import html_mac
from .pruebas import PruebaWeb

LISTA = '''# ieee-oui.txt de mentira (el formato de arp-scan: prefijo en hexadecimal, tabulador, fabricante)
02F1E2\tFabricante de Prueba S.A.
02F1E2A\tBloque Mediano de Prueba
02F1E2AB3\tBloque Pequeño de Prueba
02CCDD\t  Con Espacios S.L.
línea sin tabulador
ZZZZZZ\tNo es hexadecimal
'''


def _fichero_oui():
    carpeta = tempfile.mkdtemp()
    ruta = os.path.join(carpeta, 'ieee-oui.txt')
    with open(ruta, 'w', encoding='utf-8') as f:
        f.write(LISTA)
    return ruta


OUI = _fichero_oui()


@override_settings(INVENTARIO_OUI=OUI)
class Fabricante(SimpleTestCase):
    def test_cualquier_forma_de_escribir_la_mac(self):
        for mac in ('02:f1:e2:00:00:01', '02-F1-E2-00-00-01', '02f1.e200.0001', '02F1E2000001', ' 02:F1:E2:00:00:01 '):
            with self.subTest(mac):
                self.assertEqual(fabricantes.fabricante(mac), 'Fabricante de Prueba S.A.')

    def test_manda_el_prefijo_mas_largo(self):
        # MA-L (6 cifras), MA-M (7) y MA-S (9), como los trae la lista de arp-scan
        self.assertEqual(fabricantes.fabricante('02:F1:E2:00:00:01'), 'Fabricante de Prueba S.A.')
        self.assertEqual(fabricantes.fabricante('02:F1:E2:A0:00:01'), 'Bloque Mediano de Prueba')
        self.assertEqual(fabricantes.fabricante('02:F1:E2:AB:30:01'), 'Bloque Pequeño de Prueba')
        self.assertEqual(fabricantes.fabricante('02:cc:dd:00:00:01'), 'Con Espacios S.L.')

    def test_la_local_o_aleatoria_lo_dice(self):
        # el bit «administrada localmente» (0x02 del primer byte): x2, x6, xA, xE
        for mac in ('02:99:00:00:00:01', '06:00:00:00:00:01', '0A:00:00:00:00:01', 'DE:AD:00:00:00:01'):
            with self.subTest(mac):
                self.assertTrue(fabricantes.es_local(mac))
                self.assertEqual(fabricantes.fabricante(mac), fabricantes.LOCAL)
                self.assertEqual(fabricantes.registrado(mac), '')
        self.assertFalse(fabricantes.es_local('nada'))

    def test_lo_que_no_es_una_mac(self):
        for valor in (None, '', 'nada', '02:F1:E2', '02:AA:BB:CC:DD:EE:FF'):
            with self.subTest(valor):
                self.assertEqual(fabricantes.fabricante(valor), '')

    def test_sin_fichero_no_falla(self):
        with self.settings(INVENTARIO_OUI=os.path.join(os.path.dirname(OUI), 'no-existe.txt')):
            self.assertEqual(fabricantes.registrado('02:F1:E2:00:00:01'), '')
            self.assertEqual(fabricantes.fabricante('02:F1:E2:00:00:01'), fabricantes.LOCAL)

    def test_se_lee_una_sola_vez(self):
        fabricantes.fabricante('02:F1:E2:00:00:01')
        antes = fabricantes._tabla.cache_info().hits
        for _ in range(5):
            fabricantes.fabricante('02:F1:E2:00:00:02')
        self.assertEqual(fabricantes._tabla.cache_info().hits, antes + 5)

    def test_html_de_la_mac(self):
        html = html_mac('02:f1:e2:00:00:01')
        self.assertIn('<span class="font-monospace">02:F1:E2:00:00:01</span>', html)
        self.assertIn('<span class="inv-fabricante">Fabricante de Prueba S.A.</span>', html)
        self.assertIn('data-inv-copiar="02:F1:E2:00:00:01"', html)
        self.assertNotIn('data-inv-copiar', html_mac('02:f1:e2:00:00:01', copiar=False))
        self.assertEqual(html_mac(None), '')

    def test_filtro_y_etiqueta_de_plantilla(self):
        t = Template('{% load inventario %}[{{ m|fabricante }}] {% mac_fabricante m %}')
        html = t.render(Context({'m': '02:f1:e2:ab:30:01'}))
        self.assertIn('[Bloque Pequeño de Prueba]', html)
        self.assertIn('inv-fabricante', html)


@override_settings(INVENTARIO_OUI=OUI)
class DondeSeVe(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from maquinas.models import MAC
        cls.d.mac_pc.direccion = '02:f1:e2:00:00:42'
        cls.d.mac_pc.save()
        cls.d.ip_pc.mac_vista = '02:f1:e2:00:00:42'
        cls.d.ip_pc.save()
        cls.mac_suelta = MAC.objects.create(direccion='02:cc:dd:00:00:07', descripcion='Suelta')

    def test_lista_de_ips(self):
        html = self.abre(reverse('red:direccionip_lista')).content.decode()
        self.assertIn('MAC vista', html)
        self.assertIn('02:F1:E2:00:00:42', html)
        self.assertIn('<span class="inv-fabricante">Fabricante de Prueba S.A.</span>', html)

    def test_lista_de_macs_con_su_columna(self):
        html = self.abre(reverse('maquinas:mac_lista')).content.decode()
        self.assertIn('Fabricante', html)
        self.assertIn('Fabricante de Prueba S.A.', html)
        self.assertIn('Con Espacios S.L.', html)
        # la de la VM (02:aa:bb:cc:dd:02) no está en la lista: es de las administradas localmente
        self.assertIn(fabricantes.LOCAL, html)

    def test_ficha_de_la_mac_de_la_ip_y_de_la_maquina(self):
        for url in (self.d.mac_pc.get_absolute_url(), self.d.ip_pc.get_absolute_url(), self.d.pc.get_absolute_url()):
            with self.subTest(url):
                self.assertContains(self.abre(url), 'Fabricante de Prueba S.A.')

    def test_formulario_de_edicion(self):
        r = self.abre(reverse('maquinas:mac_editar', args=[self.d.mac_pc.pk]))
        self.assertContains(r, 'Fabricante: Fabricante de Prueba S.A.')
        # sin MAC puesta, nada
        r = self.abre(reverse('red:direccionip_editar', args=[self.d.ip_pc.pk]))
        self.assertNotContains(r, 'Fabricante:')
        r = self.abre(reverse('red:direccionip_editar', args=[self.d.ip_candidata.pk]))
        self.assertContains(r, f'Fabricante: {fabricantes.LOCAL}.')

    def test_exportaciones(self):
        from importacion.exportar import cabeceras, filas, plantilla_de
        from maquinas.models import MAC
        from red.models import DireccionIP
        for modelo, titulo, objeto, esperado in (
                (MAC, 'Fabricante', self.d.mac_pc, 'Fabricante de Prueba S.A.'),
                (DireccionIP, 'Fabricante de la MAC vista', self.d.ip_pc, 'Fabricante de Prueba S.A.'),
                (DireccionIP, 'Fabricante de la MAC de la reserva', self.d.ip_candidata, fabricantes.LOCAL)):
            with self.subTest(titulo):
                p = plantilla_de(modelo, RequestFactory().get('/'))
                titulos = [t for t, _, _ in cabeceras(p, modelo)]
                fila = next(iter(filas(p, modelo.objects.filter(pk=objeto.pk))))
                self.assertEqual(fila[titulos.index(titulo)], esperado)
        self.assertEqual(self.d.ip_pc.mac_vista_texto, '02:F1:E2:00:00:42')

    def test_la_descarga_de_la_lista_lleva_el_fabricante(self):
        r = self.abre(reverse('maquinas:mac_exportar') + '?formato=csv')
        texto = r.content.decode('utf-8-sig')
        self.assertIn('Fabricante', texto.splitlines()[0])
        self.assertIn('Fabricante de Prueba S.A.', texto)
