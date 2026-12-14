"""
Datos de ejemplo (solo en una base vacía de verdad y con el escáner coherente) y la tarjeta de primeros pasos para
un lector de pantalla. Todo inventado.
"""
import io
import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from escaner.models import EstadoSegmento
from maquinas.models import CategoriaMaquina, Maquina
from personas.models import Contacto
from red.models import Segmento
from ubicaciones.models import Sede

from .models import Ajustes
from .pruebas import PruebaWeb


def carga():
    call_command('datos_de_ejemplo', stdout=io.StringIO())


class DatosDeEjemploSoloEnUnaBaseVacia(TestCase):
    def test_con_personas_propias_no_mezcla_las_inventadas(self):
        Contacto.objects.create(nombre='Persona Propia', login='persona.propia')
        with self.assertRaisesMessage(CommandError, 'La base ya tiene datos (personas)'):
            carga()
        self.assertEqual(Contacto.objects.count(), 1)

    def test_con_una_sede_que_se_llama_igual_un_mensaje_y_no_una_traza(self):
        Sede.objects.create(nombre='Sede central')
        with self.assertRaisesMessage(CommandError, 'La base ya tiene datos (sedes)'):
            carga()
        self.assertFalse(Maquina.objects.exists())

    def test_una_categoria_cambiada_de_nombre(self):
        CategoriaMaquina.objects.filter(nombre='Hipervisor').update(nombre='Hipervisores')
        with self.assertRaisesMessage(CommandError, 'Faltan categorías de máquina de las que trae la instalación: '
                                                    'Hipervisor'):
            carga()
        self.assertFalse(Sede.objects.exists())

    def test_lo_que_ya_trae_la_instalacion_no_cuenta(self):
        # las categorías, los ajustes y las cuentas
        Ajustes.objects.update_or_create(pk=1, defaults={'nombre': 'Organización Propia'})
        get_user_model().objects.create_superuser('admin', '', None)
        carga()
        self.assertEqual(Ajustes.actuales().nombre, 'Organización Propia')
        self.assertTrue(Maquina.objects.exists())


class DatosDeEjemploConElEscanerCoherente(TestCase):
    @classmethod
    def setUpTestData(cls):
        carga()

    def test_los_segmentos_con_pasada_del_escaner_se_escanean(self):
        estados = EstadoSegmento.objects.select_related('segmento')
        self.assertEqual(len(estados), 5)
        self.assertTrue(all(e.segmento.escanear for e in estados))
        self.assertEqual(list(Segmento.objects.filter(escanear=False).exclude(estado_escaner__isnull=False)
                              .values_list('descripcion', flat=True)), ['Toda la sede central', 'Invitados (wifi)'])

    def test_responden_las_ips_que_se_han_visto(self):
        for e in EstadoSegmento.objects.select_related('segmento'):
            vistas = e.segmento.ips().filter(ultima_respuesta__gte=e.ultimo_ok - timedelta(hours=1)).count()
            with self.subTest(str(e.segmento)):
                self.assertGreater(e.respuestas, 0)
                self.assertEqual((e.respuestas, e.media), (vistas, vistas))
        puestos = EstadoSegmento.objects.get(segmento__descripcion='Puestos de trabajo')
        self.assertIn('10.10.20.77', [str(i.direccion.ip) for i in puestos.segmento.ips()
                                      .filter(ultima_respuesta__isnull=False)])     # la que no estaba registrada

    def test_la_pagina_del_escaner(self):
        self.client.force_login(get_user_model().objects.create_superuser('admin', '', None))
        r = self.client.get(reverse('escaner:escaner'), secure=True)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'ARP y ping', count=5)
        self.assertContains(r, 'sin escanear')


class PrimerosPasosParaUnLectorDePantalla(PruebaWeb):
    def test_lo_hecho_se_dice_con_texto_y_el_icono_no_se_lee(self):
        r = self.abre('/')
        hechos = [p for p in r.context['primeros_pasos']['pasos'] if p['hecho']]
        self.assertTrue(hechos)
        html = r.content.decode()
        tarjeta = html[html.index('Primeros pasos'):html.index('Direcciones IP por estado')]
        # los hechos van juntos en una línea, tras una sola etiqueta «Hecho» escrita (el icono no se lee)
        iconos = re.findall(r'<i class="ti ti-check"[^>]*>', tarjeta)
        self.assertEqual(iconos, ['<i class="ti ti-check" aria-hidden="true">'])
        self.assertIn('<i class="ti ti-check" aria-hidden="true"></i> Hecho</span>', tarjeta)
        linea = tarjeta[tarjeta.index('Hecho</span>'):]
        linea = linea[:linea.index('</div>')]
        for p in hechos:
            self.assertIn(f'<span class="text-decoration-line-through">{p["titulo"]}</span>', linea)
