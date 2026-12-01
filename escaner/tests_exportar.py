"""
Pruebas de las descargas del escáner (exportar.py y nucleo/descargas.py): el histórico de
respuestas (de una IP, de un segmento y de todas), los avisos (de «Avisos del escáner» con sus filtros, de un segmento
y de una IP), los conflictos revisados, las IPs en conflicto y la cobertura con su estado calculado. Cada una en CSV y
en Excel, con sus columnas, lo más reciente primero, el tope (bajado aquí) con su aviso en el fichero y en la página,
404 si la IP o el segmento no existe, la hora local, el permiso de las páginas del escáner y sin una consulta por
fila. También los avisos de un segmento que agrupa otros (los de un /16 llevan los de sus /24, y «marcar todos»
desde el /16 marca esos) y los tipos de aviso U y L.
"""
import csv
import io
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from nucleo.pruebas import PruebaWeb, red
from red.models import Segmento

from . import exportar, parametros
from .models import Aviso, Avistamiento, ConflictoRevisado, EstadoSegmento, IPEnConflicto

# las columnas de cada descarga
HISTORICO = ['IP', 'MAC', 'Fabricante', 'Fuente', 'Cómo', 'Desde', 'Hasta', 'Veces']
AVISOS = ['Tipo', 'IP', 'MAC', 'Red', 'Texto', 'Creado', 'Revisado', 'Revisado por', 'Equipo descubierto']
CONFLICTOS_REVISADOS = ['IP', 'MACs', 'Revisado', 'Revisado por']
IPS_EN_CONFLICTO = ['IP', 'Estado anterior', 'Motivo', 'Desde']
COBERTURA = ['Segmento', 'Método', 'Cobertura desde', 'Última pasada buena', 'Última pasada', 'Respuestas', 'Media',
             'Nota', 'Estado']
# una hora de verano: en Madrid son las 10:30
VERANO = datetime(2026, 7, 1, 8, 30, tzinfo=dt_timezone.utc)


def lee_csv(respuesta):
    texto = respuesta.content.decode('utf-8')
    assert texto.startswith('﻿'), 'el CSV va con BOM'
    return list(csv.reader(io.StringIO(texto[1:]), delimiter=';'))


def lee_xlsx(respuesta):
    hoja = load_workbook(io.BytesIO(respuesta.content)).active
    return [[c.value for c in fila] for fila in hoja.iter_rows()]


def como_dict(filas):
    """Las filas de datos de una descarga, cada una como {título: valor} (las columnas, por su título)."""
    cabecera, *datos = filas
    return [dict(zip(cabecera, fila)) for fila in datos]


def baja_el_tope(n):
    return mock.patch.object(exportar.descargas, 'TOPE_DESCARGAS', n)


@override_settings(TIME_ZONE='Europe/Madrid')
class Descargas(PruebaWeb):
    """Lo común: abrir una descarga en los dos formatos."""

    def descarga(self, url, formato='csv', codigo=200, **parametros):
        r = self.client.get(url, {'formato': formato, **parametros})
        self.assertEqual(r.status_code, codigo, url)
        if codigo != 200:
            return r
        if formato == 'csv':
            self.assertTrue(r['Content-Type'].startswith('text/csv'))
            self.assertIn('.csv', r['Content-Disposition'])
            return lee_csv(r)
        self.assertIn('spreadsheetml', r['Content-Type'])
        self.assertIn('.xlsx', r['Content-Disposition'])
        return lee_xlsx(r)

    def ambas(self, url, **parametros):
        """(filas del CSV, filas del Excel) de una descarga."""
        return self.descarga(url, 'csv', **parametros), self.descarga(url, 'xlsx', **parametros)


class Historico(Descargas):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Avistamiento.objects.all().delete()
        crea = Avistamiento.objects.create
        cls.viejo = crea(ip='10.20.0.171', mac='02:aa:bb:cc:dd:01', fabricante='Ejemplo S.A.', metodo='ARP',
                         desde=VERANO - timedelta(days=3), hasta=VERANO - timedelta(days=2), veces=40)
        cls.nuevo = crea(ip='10.20.0.171', mac='02:aa:bb:cc:dd:33', metodo='Escucha ARP', fuente='escucha',
                         desde=VERANO - timedelta(hours=1), hasta=VERANO, veces=3)
        cls.sin_mac = crea(ip='10.20.0.171', mac=None, metodo='Ping', desde=VERANO - timedelta(days=1),
                           hasta=VERANO - timedelta(days=1))
        # sin registrar, en el segmento; y en otro segmento
        cls.suelta = crea(ip='10.20.1.99', mac='02:aa:bb:cc:dd:44', metodo='ARP', desde=VERANO - timedelta(hours=12),
                          hasta=VERANO - timedelta(hours=12))
        cls.otra_red = crea(ip='192.168.50.20', mac='02:aa:bb:cc:dd:45', metodo='ARP', desde=VERANO, hasta=VERANO)

    def test_de_una_ip_con_sus_columnas_en_orden_y_en_hora_local(self):
        url = reverse('escaner:ip_historico_exportar', args=[self.d.ip_pc.pk])
        en_csv, en_xlsx = self.ambas(url)
        self.assertEqual(en_csv[0], HISTORICO)
        self.assertEqual(en_xlsx[0], HISTORICO)
        filas = como_dict(en_csv)
        # lo más reciente primero (por cuándo acabó), y solo los de esa IP
        self.assertEqual([f['Hasta'] for f in filas], ['01/07/2026 10:30', '30/06/2026 10:30', '29/06/2026 10:30'])
        self.assertEqual(filas[0], {'IP': '10.20.0.171', 'MAC': '02:AA:BB:CC:DD:33', 'Fabricante': '',
                                    'Fuente': 'Escucha pasiva de ARP', 'Cómo': 'Escucha ARP',
                                    'Desde': '01/07/2026 09:30', 'Hasta': '01/07/2026 10:30', 'Veces': '3'})
        self.assertEqual((filas[1]['MAC'], filas[1]['Fuente']), ('', 'Escáner'))
        self.assertEqual((filas[2]['Fabricante'], filas[2]['Veces']), ('Ejemplo S.A.', '40'))
        # en el Excel, las fechas son fechas (en la hora local, sin zona) y los números, números
        primera = como_dict(en_xlsx)[0]
        self.assertEqual((primera['Hasta'], primera['Veces']), (datetime(2026, 7, 1, 10, 30), 3))
        self.assertEqual(primera['Fabricante'], None)

    def test_de_un_segmento_lo_de_sus_direcciones_registradas_o_no(self):
        filas = como_dict(self.descarga(reverse('escaner:segmento_historico_exportar', args=[self.d.segmento.pk])))
        self.assertEqual([f['IP'] for f in filas], ['10.20.0.171', '10.20.1.99', '10.20.0.171', '10.20.0.171'])
        # el contenedor (el /16), también; otro segmento, solo lo suyo
        filas = como_dict(self.descarga(reverse('escaner:segmento_historico_exportar', args=[self.d.contenedor.pk])))
        self.assertEqual(len(filas), 4)
        filas = como_dict(self.descarga(reverse('escaner:segmento_historico_exportar', args=[self.d.segmento_sin.pk])))
        self.assertEqual([f['IP'] for f in filas], ['192.168.50.20'])

    def test_de_todas_desde_avisos_del_escaner(self):
        filas = como_dict(self.descarga(reverse('escaner:historico_exportar')))
        self.assertEqual(len(filas), 5)
        self.assertEqual(filas[-1]['Hasta'], '29/06/2026 10:30')

    def test_con_vrf_vacio(self):
        # el escáner solo ve la tabla global: la 10.20.0.171 de un VRF no tiene lo de la global
        self.assertEqual(self.descarga(reverse('escaner:ip_historico_exportar', args=[self.d.ip_vrf.pk])), [HISTORICO])
        seg_vrf = Segmento.objects.create(red=red('10.20.0.0/24'), vrf=self.d.vrf)
        self.assertEqual(self.descarga(reverse('escaner:segmento_historico_exportar', args=[seg_vrf.pk])), [HISTORICO])

    def test_una_ip_o_un_segmento_que_no_existe_da_404(self):
        # nunca la tabla entera
        for nombre in ('escaner:ip_historico_exportar', 'escaner:segmento_historico_exportar',
                       'escaner:ip_avisos_exportar', 'escaner:segmento_avisos_exportar'):
            with self.subTest(nombre=nombre):
                for formato in ('csv', 'xlsx'):
                    self.descarga(reverse(nombre, args=[999999]), formato, codigo=404)

    def test_la_pestana_ofrece_la_descarga(self):
        r = self.abre(reverse('escaner:ip_historico', args=[self.d.ip_pc.pk]))
        url = reverse('escaner:ip_historico_exportar', args=[self.d.ip_pc.pk])
        self.assertContains(r, f'href="{url}?formato=xlsx"')
        self.assertContains(r, f'href="{url}?formato=csv"')
        self.assertNotContains(r, exportar.descargas.AVISO_TOPE)
        # una IP de un VRF no tiene nada que descargar
        self.assertNotContains(self.abre(reverse('escaner:ip_historico', args=[self.d.ip_vrf.pk])), 'formato=csv')


class Avisos(Descargas):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        Aviso.objects.all().delete()
        crea = Aviso.objects.create
        cls.b = crea(tipo='B', ip='10.20.0.200', mac='02:aa:bb:cc:dd:50', texto='Responde 10.20.0.200.',
                     creado=VERANO - timedelta(days=1))
        cls.e = crea(tipo='E', red=d.segmento.red, texto='Pasada descartada.', creado=VERANO)
        cls.revisado = crea(tipo='A', ip='10.20.0.171', mac='02:aa:bb:cc:dd:02', texto='MAC de la VM en el PC.',
                            creado=VERANO - timedelta(days=5), revisado=VERANO - timedelta(days=4),
                            revisado_por='Lucía Pruebas')
        cls.otra_red = crea(tipo='B', ip='192.168.50.9', texto='De otro segmento.', creado=VERANO - timedelta(days=2))
        cls.del_pc = crea(tipo='D', ip='10.20.0.171', texto='Otra MAC en el PC.', creado=VERANO - timedelta(days=3))

    def test_de_avisos_del_escaner_sin_revisar_con_sus_columnas(self):
        en_csv, en_xlsx = self.ambas(reverse('escaner:avisos_exportar'))
        self.assertEqual(en_csv[0], AVISOS)
        self.assertEqual(en_xlsx[0], AVISOS)
        filas = como_dict(en_csv)
        self.assertEqual([f['Texto'] for f in filas], ['Pasada descartada.', 'Responde 10.20.0.200.',
                                                       'De otro segmento.', 'Otra MAC en el PC.'])
        self.assertEqual(filas[0], {'Tipo': 'E · Escáner sin visibilidad', 'IP': '', 'MAC': '', 'Red': '10.20.0.0/23',
                                    'Texto': 'Pasada descartada.', 'Creado': '01/07/2026 10:30', 'Revisado': '',
                                    'Revisado por': '', 'Equipo descubierto': ''})
        self.assertEqual((filas[1]['Tipo'], filas[1]['IP'], filas[1]['MAC']),
                         ('B · IP sin registrar que responde', '10.20.0.200', '02:AA:BB:CC:DD:50'))
        self.assertEqual(como_dict(en_xlsx)[0]['Creado'], datetime(2026, 7, 1, 10, 30))

    def test_con_sus_filtros_de_tipo_y_de_revisados(self):
        url = reverse('escaner:avisos_exportar')
        self.assertEqual([f['Texto'] for f in como_dict(self.descarga(url, tipo='B'))],
                         ['Responde 10.20.0.200.', 'De otro segmento.'])
        todos = como_dict(self.descarga(url, revisados='1'))
        self.assertEqual(len(todos), 5)
        revisado = todos[-1]
        self.assertEqual((revisado['Tipo'], revisado['Revisado'], revisado['Revisado por']),
                         ('A · MAC conocida en otra IP', '27/06/2026 10:30', 'Lucía Pruebas'))
        self.assertEqual([f['Texto'] for f in como_dict(self.descarga(url, tipo='A', revisados='1'))],
                         ['MAC de la VM en el PC.'])
        # la página las ofrece con el filtro que tiene puesto
        r = self.abre(reverse('escaner:escaner') + '?tipo=B')
        self.assertContains(r, f'href="{url}?tipo=B&amp;formato=csv"')
        self.assertContains(r, f'href="{url}?tipo=B&amp;revisados=1&amp;formato=xlsx"')
        self.assertContains(r, f'href="{reverse("escaner:historico_exportar")}?formato=csv"')
        self.assertContains(r, f'href="{reverse("escaner:cobertura_exportar")}?formato=xlsx"')

    def test_de_un_segmento_y_de_una_ip(self):
        d = self.d
        url = reverse('escaner:segmento_avisos_exportar', args=[d.segmento.pk])
        self.assertEqual([f['Texto'] for f in como_dict(self.descarga(url))],
                         ['Pasada descartada.', 'Responde 10.20.0.200.', 'Otra MAC en el PC.'])
        self.assertEqual(len(como_dict(self.descarga(url, revisados='1'))), 4)
        url = reverse('escaner:ip_avisos_exportar', args=[d.ip_pc.pk])
        self.assertEqual([f['Texto'] for f in como_dict(self.descarga(url))], ['Otra MAC en el PC.'])
        self.assertEqual([f['Texto'] for f in como_dict(self.descarga(url, 'xlsx', revisados='1'))],
                         ['Otra MAC en el PC.', 'MAC de la VM en el PC.'])
        # las pestañas las ofrecen; las de un VRF, no (y su descarga sale vacía)
        for pestana, args in (('escaner:segmento_avisos', [d.segmento.pk]), ('escaner:ip_avisos', [d.ip_pc.pk])):
            self.assertContains(self.abre(reverse(pestana, args=args)), 'revisados=1&amp;formato=csv')
        self.assertNotContains(self.abre(reverse('escaner:ip_avisos', args=[d.ip_vrf.pk])), 'formato=csv')
        self.assertEqual(self.descarga(reverse('escaner:ip_avisos_exportar', args=[d.ip_vrf.pk]), revisados='1'),
                         [AVISOS])

    def test_lo_que_parece_una_formula_no_lo_es(self):
        Aviso.objects.create(tipo='B', ip='10.20.0.201', texto='=HIPERVINCULO("http://example.org")', creado=VERANO)
        en_csv, en_xlsx = self.ambas(reverse('escaner:avisos_exportar'))
        self.assertEqual(como_dict(en_csv)[0]['Texto'], '\'=HIPERVINCULO("http://example.org")')
        self.assertEqual(como_dict(en_xlsx)[0]['Texto'], '=HIPERVINCULO("http://example.org")')     # como texto


class Conflictos(Descargas):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        ConflictoRevisado.objects.create(ip='10.20.0.171', macs='02AABBCCDD01,02AABBCCDD33', revisado_por='Admin',
                                         revisado=VERANO - timedelta(days=1))
        ConflictoRevisado.objects.create(ip='10.20.0.145', macs='02AABBCCDD02,02AABBCCDD34,02AABBCCDD35',
                                         revisado=VERANO)
        IPEnConflicto.objects.create(ip='10.20.0.171', estado_anterior='asignada', motivo='Dos MACs a la vez',
                                     desde=VERANO - timedelta(hours=2))
        IPEnConflicto.objects.create(ip='10.20.1.10', estado_anterior='candidata', motivo='Otro equipo intentó usarla',
                                     desde=VERANO)

    def test_conflictos_revisados(self):
        en_csv, en_xlsx = self.ambas(reverse('escaner:conflictos_revisados_exportar'))
        self.assertEqual(en_csv[0], CONFLICTOS_REVISADOS)
        self.assertEqual(como_dict(en_csv), [
            {'IP': '10.20.0.145', 'MACs': '02:AA:BB:CC:DD:02, 02:AA:BB:CC:DD:34, 02:AA:BB:CC:DD:35',
             'Revisado': '01/07/2026 10:30', 'Revisado por': ''},
            {'IP': '10.20.0.171', 'MACs': '02:AA:BB:CC:DD:01, 02:AA:BB:CC:DD:33', 'Revisado': '30/06/2026 10:30',
             'Revisado por': 'Admin'}])
        self.assertEqual(como_dict(en_xlsx)[1]['Revisado'], datetime(2026, 6, 30, 10, 30))

    def test_ips_en_conflicto_con_el_estado_anterior_por_su_nombre(self):
        en_csv, en_xlsx = self.ambas(reverse('escaner:ips_en_conflicto_exportar'))
        self.assertEqual(en_csv[0], IPS_EN_CONFLICTO)
        self.assertEqual(como_dict(en_csv), [
            {'IP': '10.20.1.10', 'Estado anterior': 'Candidata a liberar', 'Motivo': 'Otro equipo intentó usarla',
             'Desde': '01/07/2026 10:30'},
            {'IP': '10.20.0.171', 'Estado anterior': 'Asignada', 'Motivo': 'Dos MACs a la vez',
             'Desde': '01/07/2026 08:30'}])
        self.assertEqual(como_dict(en_xlsx)[0]['Desde'], datetime(2026, 7, 1, 10, 30))

    def test_la_pagina_las_ofrece(self):
        r = self.abre(reverse('escaner:conflictos'))
        for nombre in ('escaner:conflictos_revisados_exportar', 'escaner:ips_en_conflicto_exportar'):
            for formato in ('csv', 'xlsx'):
                self.assertContains(r, f'href="{reverse(nombre)}?formato={formato}"')


class Cobertura(Descargas):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d

        def segmento(texto, **campos):
            return Segmento.objects.create(red=red(texto), escanear=True, **campos)

        def estado(s, hace_pasada, hace_buena, **campos):
            return EstadoSegmento.objects.create(
                segmento=s, metodo='arp', ultimo_intento=cls.ahora - hace_pasada,
                ultimo_ok=None if hace_buena is None else cls.ahora - hace_buena, **campos)
        cls.ahora = timezone.now()
        Segmento.objects.filter(pk=d.contenedor.pk).update(escanear=True)      # un contenedor: no se recorre él
        EstadoSegmento.objects.filter(segmento=d.segmento).update(ultimo_intento=cls.ahora - timedelta(minutes=2),
                                                                  ultimo_ok=cls.ahora - timedelta(minutes=2),
                                                                  media=12.5, nota='')
        cls.descartada = segmento('10.30.1.0/24', descripcion='Descartada')
        estado(cls.descartada, timedelta(minutes=1), timedelta(hours=3), respuestas=2, media=40,
               nota='Solo han contestado 2 de 30 equipos que siempre están encendidos: se descarta la pasada')
        cls.retrasada = segmento('10.30.2.0/24', descripcion='Retrasada')
        estado(cls.retrasada, timedelta(minutes=30), timedelta(minutes=30), respuestas=7, media=7.5,
               cobertura_desde=VERANO)
        cls.pendiente = segmento('10.30.3.0/24', descripcion='Sin pasar todavía')
        cls.de_vrf = segmento('10.20.0.0/24', vrf=d.vrf, descripcion='En un VRF')
        cls.ipv6 = segmento('2001:db8::/64', descripcion='IPv6')

    def cobertura(self, formato='csv'):
        return {f['Segmento']: f for f in como_dict(self.descarga(reverse('escaner:cobertura_exportar'), formato))}

    def test_columnas_y_el_estado_calculado(self):
        en_csv = self.descarga(reverse('escaner:cobertura_exportar'))
        self.assertEqual(en_csv[0], COBERTURA)
        filas = self.cobertura()
        estados = {s: f['Estado'] for s, f in filas.items()}
        self.assertEqual(estados, {
            '10.20.0.0/23': 'Buena', '10.30.1.0/24': 'Descartada', '10.30.2.0/24': 'Retrasada',
            '10.30.3.0/24': 'Sin escanear', '10.20.0.0/24 (VRF Gestión)': 'Sin escanear',
            '2001:db8::/64': 'Sin escanear',
            '10.20.0.0/16': 'Sin escanear',         # el contenedor: se recorren sus subsegmentos
            '192.168.50.0/24': 'Sin escanear'})     # sin «Escanear»
        self.assertEqual(filas['10.20.0.0/23']['Método'], 'ARP y ping')
        self.assertEqual(filas['10.20.0.0/23']['Media'], '12,5')
        self.assertEqual(filas['10.20.0.0/24 (VRF Gestión)']['Método'], 'Sin escanear (el escáner solo ve la tabla global)')
        self.assertEqual(filas['10.20.0.0/16']['Método'], 'Sus subsegmentos')
        self.assertEqual(filas['10.30.3.0/24']['Método'], 'Pendiente de la primera pasada')
        descartada = filas['10.30.1.0/24']
        self.assertEqual((descartada['Respuestas'], descartada['Media']), ('2', '40,0'))
        self.assertIn('se descarta la pasada', descartada['Nota'])
        self.assertEqual(filas['10.30.2.0/24']['Cobertura desde'], '01/07/2026 10:30')
        self.assertEqual(filas['10.30.3.0/24']['Última pasada'], '')
        # en el Excel, la media y las respuestas son números y las fechas, fechas
        en_xlsx = self.cobertura('xlsx')
        self.assertEqual((en_xlsx['10.20.0.0/23']['Media'], en_xlsx['10.30.1.0/24']['Respuestas']), (12.5, 2))
        self.assertEqual(en_xlsx['10.30.2.0/24']['Cobertura desde'], datetime(2026, 7, 1, 10, 30))

    def test_lo_mas_reciente_primero(self):
        orden = [f['Segmento'] for f in como_dict(self.descarga(reverse('escaner:cobertura_exportar')))]
        self.assertEqual(orden[:3], ['10.30.1.0/24', '10.20.0.0/23', '10.30.2.0/24'])
        self.assertEqual(set(orden[3:]), {'10.30.3.0/24', '10.20.0.0/24 (VRF Gestión)', '2001:db8::/64',
                                          '10.20.0.0/16', '192.168.50.0/24'})

    def test_retrasada_con_los_minutos_de_ajustes(self):
        # «retrasada» = 4 pasadas sin pasar: 20 minutos con las de 5; con pasadas de 10, 40 minutos
        with mock.patch.object(parametros, '_ajustes', return_value=SimpleNamespace(minutos_escaner=10)):
            self.assertEqual(self.cobertura()['10.30.2.0/24']['Estado'], 'Buena')
        with mock.patch.object(parametros, '_ajustes', return_value=SimpleNamespace(minutos_escaner=5)):
            self.assertEqual(self.cobertura()['10.30.2.0/24']['Estado'], 'Retrasada')

    def test_estado_cobertura(self):
        plazos = parametros.Plazos(SimpleNamespace())
        s = SimpleNamespace(escaneado=True, es_contenedor=False, red=red('10.40.0.0/24'))
        ahora = timezone.now()

        def est(pasada, buena):
            return SimpleNamespace(ultimo_intento=pasada, ultimo_ok=buena)
        casos = ((est(ahora, ahora), 'Buena'), (est(ahora, None), 'Descartada'),
                 (est(ahora, ahora - timedelta(minutes=5)), 'Descartada'),
                 (est(ahora - timedelta(minutes=21), ahora - timedelta(minutes=21)), 'Retrasada'),
                 (est(ahora - timedelta(minutes=19), ahora - timedelta(minutes=19)), 'Buena'),
                 (est(None, None), 'Sin escanear'), (None, 'Sin escanear'))
        for e, esperado in casos:
            with self.subTest(esperado=esperado):
                self.assertEqual(exportar.estado_cobertura(s, e, ahora, plazos), esperado)
        for cambio in ({'escaneado': False}, {'es_contenedor': True}, {'red': red('2001:db8::/64')}):
            with self.subTest(cambio=cambio):
                self.assertEqual(exportar.estado_cobertura(SimpleNamespace(**{**vars(s), **cambio}), est(ahora, ahora),
                                                           ahora, plazos), 'Sin escanear')


class TopeConSuAviso(Descargas):
    """Con el tope bajado a 2, cada descarga trae las 2 más recientes y lo dice, en el fichero y en la página."""
    TOPE = 2

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        Avistamiento.objects.all().delete()
        Aviso.objects.all().delete()
        for i in range(3):
            momento = VERANO - timedelta(days=i)
            Avistamiento.objects.create(ip='10.20.0.171', mac=f'02:aa:bb:cc:dd:6{i}', metodo='ARP', desde=momento,
                                        hasta=momento)
            Aviso.objects.create(tipo='B', ip='10.20.0.171', texto=f'Aviso {i}', creado=momento)
            ConflictoRevisado.objects.create(ip=f'10.20.0.{20 + i}', macs='02AABBCCDD01,02AABBCCDD02', revisado=momento)
            IPEnConflicto.objects.create(ip=f'10.20.0.{20 + i}', estado_anterior='asignada', desde=momento)
            s = Segmento.objects.create(red=red(f'10.31.{i}.0/24'), escanear=True)
            EstadoSegmento.objects.create(segmento=s, metodo='arp', ultimo_intento=momento, ultimo_ok=momento)
        # (descarga, la columna que dice cuál es la más reciente, su valor)
        cls.casos = (
            (reverse('escaner:historico_exportar'), 'MAC', '02:AA:BB:CC:DD:60'),
            (reverse('escaner:segmento_historico_exportar', args=[d.segmento.pk]), 'MAC', '02:AA:BB:CC:DD:60'),
            (reverse('escaner:ip_historico_exportar', args=[d.ip_pc.pk]), 'MAC', '02:AA:BB:CC:DD:60'),
            (reverse('escaner:avisos_exportar'), 'Texto', 'Aviso 0'),
            (reverse('escaner:segmento_avisos_exportar', args=[d.segmento.pk]), 'Texto', 'Aviso 0'),
            (reverse('escaner:ip_avisos_exportar', args=[d.ip_pc.pk]), 'Texto', 'Aviso 0'),
            (reverse('escaner:conflictos_revisados_exportar'), 'IP', '10.20.0.20'),
            (reverse('escaner:ips_en_conflicto_exportar'), 'IP', '10.20.0.20'),
            (reverse('escaner:cobertura_exportar'), 'Segmento', '10.20.0.0/23'),     # la de los datos, de ahora
        )

    def test_cada_descarga_se_corta_y_lo_dice(self):
        aviso = exportar.descargas.AVISO_TOPE
        for url, columna, primera in self.casos:
            with self.subTest(url=url):
                with baja_el_tope(self.TOPE):
                    en_csv, en_xlsx = self.ambas(url)
                for filas in (en_csv, en_xlsx):
                    self.assertEqual(filas[0][0], aviso)
                    self.assertEqual(len(filas), 2 + self.TOPE)         # el aviso, las cabeceras y las del tope
                    self.assertEqual(como_dict(filas[1:])[0][columna], primera)
                # sin cortar, ni el aviso
                en_csv = self.descarga(url)
                self.assertNotEqual(en_csv[0][0], aviso)
                self.assertGreater(len(en_csv), 1 + self.TOPE)

    def test_las_paginas_lo_dicen(self):
        aviso = exportar.descargas.AVISO_TOPE
        d = self.d
        paginas = (reverse('escaner:escaner'), reverse('escaner:conflictos'),
                   reverse('escaner:segmento_avisos', args=[d.segmento.pk]),
                   reverse('escaner:segmento_conflictos', args=[d.segmento.pk]),
                   reverse('escaner:ip_historico', args=[d.ip_pc.pk]), reverse('escaner:ip_avisos', args=[d.ip_pc.pk]))
        for url in paginas:
            with self.subTest(url=url):
                self.assertNotContains(self.abre(url), aviso)
                with baja_el_tope(self.TOPE):
                    self.assertContains(self.abre(url), aviso)
        # y dicen cuál: en la IP, el de su histórico, no el de sus avisos sin revisar si esos caben
        with baja_el_tope(self.TOPE):
            r = self.abre(reverse('escaner:ip_historico', args=[d.ip_pc.pk]))
        self.assertContains(r, f'Exportar «Histórico de respuestas de esta IP»: {aviso}')
        Aviso.objects.filter(texto='Aviso 0').update(revisado=VERANO)
        with baja_el_tope(self.TOPE):
            r = self.abre(reverse('escaner:ip_avisos', args=[d.ip_pc.pk]))
        self.assertContains(r, f'Exportar «Avisos, también los revisados»: {aviso}')
        self.assertNotContains(r, f'Exportar «Avisos sin revisar»: {aviso}')


class PermisoYConsultas(Descargas):
    def urls(self):
        d = self.d
        return [reverse('escaner:historico_exportar'), reverse('escaner:segmento_historico_exportar', args=[d.segmento.pk]),
                reverse('escaner:ip_historico_exportar', args=[d.ip_pc.pk]), reverse('escaner:avisos_exportar'),
                reverse('escaner:segmento_avisos_exportar', args=[d.segmento.pk]),
                reverse('escaner:ip_avisos_exportar', args=[d.ip_pc.pk]),
                reverse('escaner:conflictos_revisados_exportar'), reverse('escaner:ips_en_conflicto_exportar'),
                reverse('escaner:cobertura_exportar')]

    def test_el_permiso_de_las_paginas_del_escaner(self):
        usuarios = get_user_model().objects
        sin = usuarios.create_user('sin.permisos', '', None)
        con = usuarios.create_user('ve.las.ips', '', None)
        con.user_permissions.add(Permission.objects.get(codename='view_direccionip'))
        for url in self.urls():
            with self.subTest(url=url):
                self.client.logout()
                r = self.client.get(url)
                self.assertEqual(r.status_code, 302)
                self.assertTrue(r['Location'].startswith(reverse('login')))
                self.client.force_login(sin)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.client.force_login(con)
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_sin_una_consulta_por_fila(self):
        d = self.d

        def crea(desde, hasta):
            ahora = timezone.now()
            for i in range(desde, hasta):
                ip = f'10.20.0.{10 + i}'
                Avistamiento.objects.create(ip=ip, mac=f'02:aa:bb:cc:ee:{i:02x}', metodo='ARP', desde=ahora, hasta=ahora)
                Aviso.objects.create(tipo='B', ip=ip, texto=f'Aviso {i}')
                Aviso.objects.create(tipo='B', ip='10.20.0.171', texto=f'Del PC {i}')
                ConflictoRevisado.objects.create(ip=ip, macs='02AABBCCDD01,02AABBCCDD02')
                IPEnConflicto.objects.create(ip=ip, estado_anterior='asignada')
                s = Segmento.objects.create(red=red(f'10.32.{i}.0/24'), escanear=True)
                EstadoSegmento.objects.create(segmento=s, metodo='arp', ultimo_intento=ahora, ultimo_ok=ahora,
                                              media=i + 0.5)

        def consultas(url):
            self.client.get(url, {'formato': 'csv'})
            with CaptureQueriesContext(connection) as capturadas:
                self.client.get(url, {'formato': 'csv'})
            return len(capturadas.captured_queries)
        crea(0, 4)
        antes = {url: consultas(url) for url in self.urls()}
        crea(4, 12)
        for url in self.urls():
            with self.subTest(url=url):
                self.assertEqual(consultas(url), antes[url])
        self.assertEqual(len(lee_csv(self.client.get(reverse('escaner:ip_avisos_exportar', args=[d.ip_pc.pk]),
                                                     {'formato': 'csv'}))), 1 + 12)


class AvisosDeUnContenedor(PruebaWeb):
    """La pestaña Avisos de un segmento que agrupa otros (el /16) enseña también los de sus
    subsegmentos (el /23), también los que son de todo el /23 («sin visibilidad»), y «marcar todos» desde el /16 marca
    exactamente esos. Su número, su descarga y su General cuentan lo mismo."""

    def test_el_16_con_los_de_su_23(self):
        d = self.d
        Aviso.objects.all().delete()
        crea = Aviso.objects.create
        de_ip = crea(tipo='B', ip='10.20.1.50', texto='De una IP del /23')
        de_red = crea(tipo='E', red=d.segmento.red, texto='De todo el /23')
        del_16 = crea(tipo='E', red=d.contenedor.red, texto='De todo el /16')
        fuera = crea(tipo='B', ip='10.21.0.5', texto='Fuera del /16')
        otra = crea(tipo='E', red=red('192.168.50.0/24'), texto='De otro segmento')
        suyos = {de_ip.pk, de_red.pk, del_16.pk}

        ctx = self.abre(reverse('escaner:segmento_avisos', args=[d.contenedor.pk])).context
        self.assertEqual({a.pk for a in ctx['avisos']}, suyos)
        self.assertEqual({p['clave']: p['n'] for p in ctx['pestanas']}['avisos'], 3)
        filas = lee_csv(self.client.get(reverse('escaner:segmento_avisos_exportar', args=[d.contenedor.pk]),
                                        {'formato': 'csv'}))
        self.assertEqual({f[AVISOS.index('Texto')] for f in filas[1:]}, {'De una IP del /23', 'De todo el /23',
                                                                         'De todo el /16'})
        # el /23, los suyos (no el del /16 que lo contiene)
        ctx = self.abre(reverse('escaner:segmento_avisos', args=[d.segmento.pk])).context
        self.assertEqual({a.pk for a in ctx['avisos']}, {de_ip.pk, de_red.pk})

        # «marcar todos» desde el /16 marca los que enseña, ni uno más
        self.client.post(reverse('escaner:avisos_revisar'), {'segmento': d.contenedor.pk})
        self.assertEqual(set(Aviso.objects.filter(revisado__isnull=False).values_list('pk', flat=True)), suyos)
        self.assertEqual(set(Aviso.objects.filter(revisado__isnull=True).values_list('pk', flat=True)),
                         {fuera.pk, otra.pk})


class TiposNuevos(PruebaWeb):
    """Los avisos U (equipo desconocido en un puerto) y L (enlace distinto del apuntado): los crea el SNMP
    de conexiones; aquí, su nombre, su color, su sitio en la leyenda y en el filtro, y su descarga."""

    def test_en_la_leyenda_el_filtro_y_la_descarga(self):
        self.assertEqual(dict(Aviso.Tipo.choices)['U'], 'Equipo desconocido en un puerto')
        self.assertEqual(dict(Aviso.Tipo.choices)['L'], 'Enlace distinto del apuntado (LLDP/CDP)')
        u = Aviso.objects.create(tipo='U', mac='00:00:5e:00:53:10',
                                 texto='Equipo desconocido en «sw-planta2 · Gi1/0/7»: la MAC 00:00:5E:00:53:10 no es '
                                       'de ninguna máquina del inventario.')
        lldp = Aviso.objects.create(tipo='L', texto='LLDP/CDP ha cambiado el enlace apuntado a mano de sw-planta2.')
        self.assertEqual((u.color, lldp.color), ('yellow', 'cyan'))
        for url in (reverse('escaner:escaner'), reverse('escaner:segmento_avisos', args=[self.d.segmento.pk])):
            with self.subTest(url=url):
                r = self.abre(url)
                self.assertContains(r, 'U · Equipo desconocido en un puerto')
                self.assertContains(r, 'L · Enlace distinto del apuntado (LLDP/CDP)')
        r = self.abre(reverse('escaner:escaner') + '?tipo=U')
        self.assertContains(r, 'href="?tipo=L"')
        self.assertEqual([a.pk for a in r.context['avisos']], [u.pk])
        self.assertIn(('U', 'Equipo desconocido en un puerto', 'yellow', 1), r.context['tipos'])
        filas = como_dict(lee_csv(self.client.get(reverse('escaner:avisos_exportar'), {'formato': 'csv'})))
        self.assertEqual({f['Tipo'] for f in filas} >= {'U · Equipo desconocido en un puerto',
                                                        'L · Enlace distinto del apuntado (LLDP/CDP)'}, True)
        self.assertIn('00:00:5E:00:53:10', {f['MAC'] for f in filas})
