"""
Pruebas de los periféricos: cómo se llaman, el tamaño y la resolución de los monitores (campos personalizados), las comprobaciones, el
menú por tipo y los filtros.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from nucleo.pruebas import PruebaWeb

from .models import Periferico, TipoPeriferico


class Perifericos(PruebaWeb):
    def test_textos(self):
        self.assertEqual(str(self.d.monitor), f'Monitor {self.d.modelo_monitor} · MON-0001')
        self.assertEqual(str(self.d.camara), 'Cámara · CAM-0077')                  # sin modelo: el nº de serie
        sin_nada = Periferico.objects.create(tipo=TipoPeriferico.objects.get(nombre='Micrófono'))
        self.assertEqual(str(sin_nada), f'Micrófono #{sin_nada.pk}')
        self.assertEqual(str(Periferico(tipo=TipoPeriferico.objects.get(nombre='Otro'))), 'Otro')
        self.assertEqual(str(Periferico()), 'Periférico')                         # aún sin tipo

    def test_pantalla_de_los_monitores(self):
        # las pulgadas y la resolución son campos personalizados de los monitores con «Columna en la lista»
        lista = reverse('perifericos:periferico_lista')
        r = self.abre(lista + f'?tipo={self.d.tipo_monitor.pk}')
        self.assertContains(r, 'Pulgadas')
        self.assertContains(r, '1920×1080')
        ficha = {f['etiqueta']: f['valor'] for f in self.abre(self.d.monitor.get_absolute_url()).context['campos']}
        self.assertEqual((ficha['Pulgadas'], ficha['Resolución'], ficha['Conexiones']),
                         ('24', '1920×1080', 'HDMI, DisplayPort'))

    def test_comprobaciones(self):
        p = Periferico(tipo=self.d.tipo_monitor, num_inventario='  MON-9 ', num_serie=' S1 ')
        p.clean()
        self.assertEqual((p.num_inventario, p.num_serie), ('MON-9', 'S1'))
        hoy = timezone.localdate()
        with self.assertRaisesMessage(ValidationError, 'La garantía acaba antes de la compra.'):
            Periferico(fecha_compra=hoy, fin_garantia=hoy - timedelta(days=1)).clean()

    def test_menu_por_tipo_y_filtros(self):
        url = reverse('perifericos:periferico_lista')
        self.assertEqual(self.abre(url + f'?tipo={self.d.tipo_camara.pk}').context['titulo'], 'Cámaras')
        self.assertEqual(self.abre(url).context['titulo'], 'Periféricos')
        self.assertEqual(set(self.abre(url + '?sin_responsable=true').context['filter'].qs), {self.d.camara})
        self.assertEqual(set(self.abre(url + f'?q={self.d.modelo_monitor.nombre.lower()}').context['filter'].qs), {self.d.monitor})   # por modelo
        r = self.abre(reverse('perifericos:periferico_nuevo')
                      + f'?tipo={self.d.tipo_monitor.pk}&responsable={self.d.lucia.pk}')
        self.assertEqual(r.context['form'].initial['responsable'], str(self.d.lucia.pk))
