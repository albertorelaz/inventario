"""
Pruebas de los periféricos: cómo se llaman, el tamaño y la resolución de los monitores, las comprobaciones, el
menú por tipo y los filtros.
"""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from nucleo.pruebas import PruebaWeb

from .models import Periferico


class Perifericos(PruebaWeb):
    def test_textos(self):
        self.assertEqual(str(self.d.monitor), 'Monitor Lenovo ThinkVision T24 · MON-0001')
        self.assertEqual(str(self.d.camara), 'Cámara · CAM-0077')                  # sin modelo: el nº de serie
        sin_nada = Periferico.objects.create(tipo='microfono')
        self.assertEqual(str(sin_nada), f'Micrófono #{sin_nada.pk}')
        self.assertEqual(str(Periferico(tipo='otro')), 'Otro')

    def test_pantalla_de_los_monitores(self):
        monitor = Periferico.objects.get(pk=self.d.monitor.pk)      # de la base llega pulgadas = Decimal('24.0')
        self.assertEqual(monitor.caracteristicas(), '24″ · 1920×1080')
        self.assertEqual(Periferico(pulgadas=Decimal('27.5')).caracteristicas(), '27.5″')
        self.assertEqual(self.d.camara.caracteristicas(), '')
        self.assertContains(self.abre(reverse('perifericos:periferico_lista') + '?tipo=monitor'), '24″ · 1920×1080')

    def test_comprobaciones(self):
        p = Periferico(tipo='monitor', num_inventario='  MON-9 ', num_serie=' S1 ', conexiones=[' HDMI ', '', 'VGA'])
        p.clean()
        self.assertEqual((p.num_inventario, p.num_serie, p.conexiones), ('MON-9', 'S1', ['HDMI', 'VGA']))
        hoy = timezone.localdate()
        with self.assertRaisesMessage(ValidationError, 'La garantía acaba antes de la compra.'):
            Periferico(fecha_compra=hoy, fin_garantia=hoy - timedelta(days=1)).clean()

    def test_menu_por_tipo_y_filtros(self):
        url = reverse('perifericos:periferico_lista')
        self.assertEqual(self.abre(url + '?tipo=camara').context['titulo'], 'Cámaras')
        self.assertEqual(self.abre(url).context['titulo'], 'Periféricos')
        self.assertEqual(set(self.abre(url + '?sin_usuario=true').context['filter'].qs), {self.d.camara})
        self.assertEqual(set(self.abre(url + '?q=thinkvision').context['filter'].qs), {self.d.monitor})   # por modelo
        r = self.abre(reverse('perifericos:periferico_nuevo') + f'?tipo=monitor&usuario={self.d.lucia.pk}')
        self.assertEqual(r.context['form'].initial['usuario'], str(self.d.lucia.pk))
