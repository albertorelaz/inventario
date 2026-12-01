"""
El botón de copiar (nucleo/ficha.py boton_copiar, inventario.js) junto a lo que se copia a menudo para pegarlo en otro
sitio (IPs, MACs, nombres DNS, nº de serie y de inventario...), y que lo que es un enlace en una ficha se pueda
seleccionar con el ratón: en la ficha de la máquina, las IPs y las MACs eran filas enteras enlazadas y no se podían
seleccionar (arrastrar sobre un enlace arrastra el enlace).
"""
import re

from django.template import Context, Template
from django.test import SimpleTestCase

from .ficha import boton_copiar
from .pruebas import PruebaWeb


class Copiar(SimpleTestCase):
    def test_boton(self):
        html = boton_copiar('srv-web.example.org')
        self.assertIn('<button type="button" class="inv-copiar" data-inv-copiar="srv-web.example.org"', html)
        self.assertIn('aria-label="Copiar"', html)
        self.assertIn('<i class="ti ti-copy" aria-hidden="true"></i>', html)

    def test_escapa_el_valor(self):
        html = boton_copiar('"><script>alert(1)</script>')
        self.assertNotIn('<script>', html)
        self.assertIn('data-inv-copiar="&quot;&gt;&lt;script&gt;alert(1)&lt;/script&gt;"', html)

    def test_nada_que_copiar(self):
        for valor in (None, '', '   '):
            self.assertEqual(boton_copiar(valor), '')

    def test_etiqueta_de_plantilla(self):
        html = Template('{% load inventario %}{% copiar v %}').render(Context({'v': 'SERIE<1>'}))
        self.assertIn('data-inv-copiar="SERIE&lt;1&gt;"', html)
        self.assertEqual(Template('{% load inventario %}{% copiar v %}').render(Context({'v': ''})), '')

    def test_sin_codigo_en_la_pagina(self):
        # la Content-Security-Policy no deja ejecutar código escrito en la página: el botón no lleva onclick
        self.assertNotIn('onclick', boton_copiar('x'))


class BotonesDeCopiar(PruebaWeb):
    def copiables(self, url):
        return set(re.findall(r'data-inv-copiar="([^"]*)"', self.abre(url).content.decode()))

    def test_ficha_de_la_maquina(self):
        copiables = self.copiables(self.d.pc.get_absolute_url())
        # su nombre, su IP, su MAC, su nº de inventario
        for valor in ('OFICINAPC042', '10.20.0.171', '02:AA:BB:CC:DD:01', 'INV-0042'):
            self.assertIn(valor, copiables)
        self.assertIn('SERIE-0001', self.copiables(self.d.esxi.get_absolute_url()))
        # la IP principal de la VM (un enlace a su ficha) y su usuario admin
        self.assertTrue({'10.20.0.145', 'administrador'} <= self.copiables(self.d.vm.get_absolute_url()))

    def test_ficha_de_la_ip_y_del_segmento(self):
        self.assertTrue({'10.20.0.171', 'oficinapc042', '02:AA:BB:CC:DD:01'}
                        <= self.copiables(self.d.ip_pc.get_absolute_url()))
        self.assertIn('10.20.0.0/23', self.copiables(self.d.segmento.get_absolute_url()))

    def test_lo_nuevo_de_la_maquina_y_la_linea_movil(self):
        # el responsable (su login), los IMEI y la entrada en el gestor de contraseñas; el número y el ICCID de una línea
        from maquinas.models import Maquina
        from prestamos.lineas import con_digito_de_control
        from prestamos.models import LineaMovil
        movil = Maquina.objects.create(nombre='MOVIL-COPIAR', imei='350000000000014', imei_2='350000000000022',
                                       entrada_gestor='Móviles / MOVIL-COPIAR', responsable=self.d.lucia)
        self.assertTrue({'MOVIL-COPIAR', '350000000000014', '350000000000022', 'Móviles / MOVIL-COPIAR',
                         self.d.lucia.login} <= self.copiables(movil.get_absolute_url()))
        linea = LineaMovil.objects.create(numero='+447700900301', iccid=con_digito_de_control('894477000000030100'))
        self.assertTrue({'+447700900301', linea.iccid} <= self.copiables(linea.get_absolute_url()))

    def test_las_ips_y_macs_de_la_maquina_se_pueden_seleccionar(self):
        # antes, cada fila era un enlace entero (y arrastrar sobre un enlace no selecciona): ahora el valor es texto y
        # la ficha va en la flecha de la derecha
        html = self.abre(self.d.pc.get_absolute_url()).content.decode()
        self.assertNotIn(f'<a href="{self.d.ip_pc.get_absolute_url()}" class="list-group-item', html)
        self.assertNotIn(f'<a href="{self.d.mac_pc.get_absolute_url()}" class="list-group-item', html)
        self.assertIn(f'aria-label="Ficha de la IP {self.d.ip_pc}"', html)

    def test_el_javascript_y_los_estilos(self):
        from django.contrib.staticfiles import finders
        with open(finders.find('inventario/inventario.js'), encoding='utf-8') as f:
            js = f.read()
        self.assertIn('[data-inv-copiar]', js)
        self.assertIn('navigator.clipboard', js)
        self.assertIn("'Copiado'", js)
        with open(finders.find('inventario/inventario.css'), encoding='utf-8') as f:
            css = f.read()
        self.assertIn('.inv-copiar:focus-visible', css)
        self.assertIn('user-select: text', css)
