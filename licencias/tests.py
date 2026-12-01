"""
Pruebas de las licencias: a quién se asignan (a una persona o a una máquina, nunca a las dos ni a ninguna, y sin
repetir la que no tiene fin), los puestos usados y cuándo se pasa de los comprados, las fechas, los filtros y la
ficha. Los periodos, liberar y la plantilla de las asignaciones, en tests_asignaciones.py.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .models import AsignacionLicencia, Licencia


class Asignaciones(PruebaWeb):
    def test_lo_que_impide_la_base_de_datos(self):
        d = self.d
        casos = {
            'persona y máquina a la vez': {'licencia': d.licencia_perpetua, 'contacto': d.lucia, 'maquina': d.pc},
            'ni persona ni máquina': {'licencia': d.licencia_perpetua},
            'la misma persona dos veces sin fin': {'licencia': d.licencia_pronto, 'contacto': d.lucia},
            'la misma máquina dos veces sin fin': {'licencia': d.licencia_pronto, 'maquina': d.pc},
        }
        for caso, datos in casos.items():
            with self.subTest(caso), self.assertRaises(IntegrityError), transaction.atomic():
                AsignacionLicencia.objects.create(**datos)
        # una segunda, ya terminada, sí cabe (varios periodos; que no se solapen lo mira el modelo)
        hoy = timezone.localdate()
        for destino in ({'contacto': d.lucia}, {'maquina': d.pc}):
            AsignacionLicencia.objects.create(licencia=d.licencia_pronto, desde=hoy - timedelta(days=400),
                                              hasta=hoy - timedelta(days=300), **destino)

    def test_formulario(self):
        d = self.d
        url = url_de(AsignacionLicencia, 'nuevo')
        r = self.client.post(url, {'licencia': d.licencia_perpetua.pk, 'desde': '2026-10-15',
                                   'contacto': d.lucia.pk, 'maquina': d.pc.pk})
        self.assertContains(r, 'Elige una persona o una máquina: una de las dos.')
        r = self.client.post(url, {'licencia': d.licencia_pronto.pk, 'desde': '2026-10-15', 'contacto': d.lucia.pk})
        self.assertContains(r, 'Esa persona ya tiene esta licencia.')
        # a cualquier máquina, también a un servidor físico
        r = self.client.post(url, {'licencia': d.licencia_perpetua.pk, 'desde': '2026-10-15', 'maquina': d.esxi.pk})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(AsignacionLicencia.objects.filter(licencia=d.licencia_perpetua, maquina=d.esxi).exists())

    def test_textos(self):
        self.assertEqual(str(self.d.asig_licencia), f'{self.d.licencia_pronto.producto} → lucia.pruebas · Lucía Pruebas')
        self.assertEqual(str(AsignacionLicencia(licencia=self.d.licencia_pronto)), f'{self.d.licencia_pronto.producto} → ?')


class Licencias(PruebaWeb):
    def test_puestos(self):
        d = self.d
        self.assertEqual((d.licencia_pronto.usados(), d.licencia_pronto.pasada()), (2, True))    # 2 para 1 puesto
        self.assertEqual((d.licencia_caducada.usados(), d.licencia_caducada.pasada()), (1, False))
        self.assertFalse(d.licencia_perpetua.pasada())                                           # sin límite
        # primero las personas y luego las máquinas
        self.assertEqual([a.destino() for a in d.licencia_pronto.asignadas()], [d.lucia, d.pc])

    def test_fechas(self):
        hoy = timezone.localdate()
        with self.assertRaisesMessage(ValidationError, 'Caduca antes de empezar.'):
            Licencia(producto='x', inicio=hoy, caducidad=hoy - timedelta(days=1)).clean()
        Licencia(producto='x', inicio=hoy, caducidad=hoy).clean()
        self.assertEqual(self.d.licencia_caducada.get_estado_display(), 'Caducada')
        self.assertEqual(self.d.licencia_pronto.color_estado(), 'orange')

    def test_ficha(self):
        r = self.abre(self.d.licencia_pronto.get_absolute_url())
        self.assertContains(r, '2 de 1 puestos')
        self.assertContains(r, 'Está asignada a más personas o máquinas de los puestos comprados.')
        self.assertContains(self.abre(self.d.licencia_perpetua.get_absolute_url()), 'sin límite de puestos')

    def test_listas(self):
        d = self.d

        def filtra(url):
            return set(self.abre(url).context['filter'].qs)
        asignaciones = reverse('licencias:asignacionlicencia_lista')
        self.assertEqual(filtra(asignaciones + '?destino=usuario'), {d.asig_licencia})
        self.assertEqual(len(filtra(asignaciones + '?destino=maquina')), 2)
        self.assertEqual(filtra(asignaciones + '?q=oficinapc'), set(AsignacionLicencia.objects.filter(maquina=d.pc)))
        licencias = reverse('licencias:licencia_lista')
        self.assertEqual(filtra(licencias + '?situacion=renovar'), {d.licencia_caducada, d.licencia_pronto})
        self.assertEqual(filtra(licencias + '?q=exp-0001'), {d.licencia_caducada})      # por el nº de contrato
        r = self.abre(licencias)
        self.assertContains(r, 'Más asignaciones que puestos comprados')                  # en rojo en la lista
