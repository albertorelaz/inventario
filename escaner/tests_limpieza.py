"""
Pruebas de la limpieza del escáner (limpiezas.py): la limpieza diaria borra los avistamientos que
acabaron hace más de los «Días que se guardan los avistamientos» de Ajustes (365 si no se cambian); los que siguen
abiertos o acabaron después, y las demás tablas del escáner, se quedan. Con los días guardados en Ajustes, también
lanzada con `manage.py limpieza_diaria`.
"""
import io
from datetime import timedelta
from types import SimpleNamespace

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from nucleo.models import Ajustes
from nucleo.registros import titulo_y_explicacion

from . import limpiezas
from .models import Aviso, Avistamiento, ConflictoRevisado, IPEnConflicto


class Avistamientos(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ahora = timezone.now()

        def visto(ip, desde_dias, hasta_dias):
            return Avistamiento.objects.create(ip=ip, mac='02:aa:bb:cc:dd:01', metodo='ARP',
                                               desde=cls.ahora - timedelta(days=desde_dias),
                                               hasta=cls.ahora - timedelta(days=hasta_dias))
        cls.de_hace_400 = visto('10.20.0.10', 401, 400)
        cls.de_hace_366 = visto('10.20.0.11', 370, 366)
        cls.de_hace_364 = visto('10.20.0.12', 370, 364)
        cls.de_hace_40 = visto('10.20.0.13', 45, 40)
        cls.abierto = visto('10.20.0.14', 500, 0)           # empezó hace mucho, pero sigue respondiendo
        Aviso.objects.create(tipo='B', ip='10.20.0.10', texto='Un aviso antiguo', creado=cls.ahora - timedelta(days=500))
        ConflictoRevisado.objects.create(ip='10.20.0.10', macs='02AABBCCDD01,02AABBCCDD02',
                                         revisado=cls.ahora - timedelta(days=500))
        IPEnConflicto.objects.create(ip='10.20.0.10', estado_anterior='asignada', desde=cls.ahora - timedelta(days=500))

    def quedan(self):
        return set(Avistamiento.objects.values_list('pk', flat=True))

    def test_esta_en_las_limpiezas(self):
        self.assertEqual(limpiezas.LIMPIEZAS, [limpiezas.avistamientos_antiguos])
        for f in limpiezas.LIMPIEZAS:
            self.assertTrue(f.__doc__)

    def test_con_los_365_dias_de_siempre(self):
        self.assertEqual(Ajustes.actuales().dias_avistamientos, 365)
        self.assertEqual(limpiezas.avistamientos_antiguos(self.ahora), 2)
        self.assertEqual(self.quedan(), {self.de_hace_364.pk, self.de_hace_40.pk, self.abierto.pk})
        # lo demás del escáner no se toca
        self.assertEqual((Aviso.objects.count(), ConflictoRevisado.objects.count(), IPEnConflicto.objects.count()),
                         (1, 1, 1))
        # otra vez, nada
        self.assertEqual(limpiezas.avistamientos_antiguos(self.ahora), 0)

    def test_con_los_dias_de_ajustes(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'dias_avistamientos': 30})
        self.assertEqual(limpiezas.avistamientos_antiguos(self.ahora), 4)
        self.assertEqual(self.quedan(), {self.abierto.pk})
        Avistamiento.objects.all().delete()
        Ajustes.objects.update_or_create(pk=1, defaults={'dias_avistamientos': 730})
        visto = Avistamiento.objects.create(ip='10.20.0.15', metodo='Ping', desde=self.ahora - timedelta(days=500),
                                            hasta=self.ahora - timedelta(days=500))
        self.assertEqual(limpiezas.avistamientos_antiguos(self.ahora), 0)
        self.assertEqual(self.quedan(), {visto.pk})

    def test_la_limpieza_diaria_con_los_dias_guardados(self):
        """30 días guardados en Ajustes (sin simularlos): `manage.py limpieza_diaria` borra los que acabaron hace más."""
        Ajustes.objects.filter(pk=1).update(dias_avistamientos=30)
        salida = io.StringIO()
        call_command('limpieza_diaria', stdout=salida, no_color=True)
        self.assertEqual(self.quedan(), {self.abierto.pk})
        titulo, _ = titulo_y_explicacion(limpiezas.avistamientos_antiguos)
        self.assertIn(f'{titulo}: 4 filas\n', salida.getvalue())

    def test_cuenta_desde_el_momento_que_se_le_pasa(self):
        # la limpieza diaria le pasa su «ahora»: dentro de un año se borrarían los de hace 40 días
        self.assertEqual(limpiezas.avistamientos_antiguos(self.ahora + timedelta(days=330)), 4)
        self.assertEqual(self.quedan(), {self.abierto.pk})

    def test_un_valor_que_no_vale_es_el_de_siempre(self):
        for valor in (0, -3, None, '30', True):
            with self.subTest(valor=valor):
                self.assertEqual(limpiezas.dias_avistamientos(SimpleNamespace(dias_avistamientos=valor)), 365)
        self.assertEqual(limpiezas.dias_avistamientos(SimpleNamespace(dias_avistamientos=90)), 90)
