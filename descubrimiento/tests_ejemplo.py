"""
Los equipos descubiertos de los datos de ejemplo (descubrimiento/ejemplo.py, con manage.py datos_de_ejemplo): uno del
escáner con su IP en Revisar y su aviso B enlazado, uno de la tabla de MACs de sw-planta1 con su aviso U enlazado, un
vecino LLDP de sw-core y uno ignorado, todos con MACs de documentación; y lo que se ve de ellos en las páginas.
"""
import io

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from escaner.models import Aviso
from maquinas.models import Maquina
from nucleo.historial import modelo_eventos
from red.models import DireccionIP

from .models import EquipoDescubierto


class DatosDeEjemplo(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.salida = io.StringIO()
        call_command('datos_de_ejemplo', stdout=cls.salida)

    def test_la_cola_de_ejemplo(self):
        self.assertIn('Equipos descubiertos', self.salida.getvalue())
        filas = {e.fuente: e for e in EquipoDescubierto.objects.select_related('ip', 'visto_por')}
        self.assertEqual(set(filas), {'escaner', 'snmp_macs', 'snmp_vecino', 'resultado'})
        self.assertTrue(all(str(e.mac).startswith('00:00:5e:00:53:') for e in filas.values()))
        # el del escáner: su IP, dada de alta en Revisar, y su aviso B
        escaner = filas['escaner']
        self.assertEqual((escaner.estado, str(escaner.ip), escaner.ip.estado, escaner.ip.maquina),
                         ('pendiente', '10.10.20.78', 'revisar', None))
        self.assertEqual(list(escaner.avisos.values_list('tipo', 'ip')), [('B', '10.10.20.78')])
        # el de la tabla de MACs de sw-planta1, con su aviso U; el vecino LLDP de sw-core, sin aviso
        macs, vecino = filas['snmp_macs'], filas['snmp_vecino']
        self.assertEqual((macs.visto_por.nombre, macs.ip, list(macs.avisos.values_list('tipo', flat=True))),
                         ('sw-planta1', None, ['U']))
        self.assertIn('«sw-planta1 · 14» (VLAN 20)', macs.avisos.get().texto)
        self.assertEqual((vecino.visto_por.nombre, vecino.nombre, vecino.modelo_detectado, vecino.avisos.count()),
                         ('sw-core', 'telefono-recepcion', 'Teléfono IP 3000', 0))
        ignorado = filas['resultado']
        self.assertEqual((ignorado.estado, ignorado.motivo), ('ignorado', 'Portátil de una visita: no es del inventario.'))
        self.assertEqual(Aviso.objects.filter(equipo_descubierto__isnull=False).count(), 2)

    def test_todo_firmado_por_los_datos_de_ejemplo(self):
        # lo del SNMP no pisa el usuario ni el motivo del historial de los datos de ejemplo
        for modelo in (EquipoDescubierto, Maquina, DireccionIP):
            contextos = {(e.pgh_context.metadata.get('usuario'), e.pgh_context.metadata.get('motivo'))
                         for e in modelo_eventos(modelo).objects.select_related('pgh_context')}
            with self.subTest(modelo._meta.label):
                self.assertEqual(contextos, {('Datos de ejemplo', 'Datos de ejemplo')})

    def test_se_ve_en_las_paginas(self):
        self.client.force_login(get_user_model().objects.create_superuser('admin', '', None))
        escaner = EquipoDescubierto.objects.get(fuente='escaner')
        lista = self.client.get(reverse('descubrimiento:equipodescubierto_lista'), secure=True)
        self.assertEqual(lista.status_code, 200)
        self.assertContains(lista, 'impresora-sala-2')
        avisos = self.client.get(reverse('escaner:escaner'), secure=True)
        self.assertContains(avisos, f'<a href="{escaner.get_absolute_url()}">En la cola</a>', html=True)
        ficha = self.client.get(escaner.get_absolute_url(), secure=True)
        self.assertContains(ficha, 'Responde 10.10.20.78 (00:00:5E:00:53:E1, Acme Redes) y no estaba registrada.')
