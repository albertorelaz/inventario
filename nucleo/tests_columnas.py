"""
«Columnas» en todas las listas (nucleo/columnas.py), y lo que pide a la página que lo guarda:
- cada lista con rutas() lo tiene, también la pestaña de una ficha con la lista de otra tabla (comparte lo elegido con
  la lista de esa tabla); las IPs con la MAC vista y los periféricos con su modelo y su fabricante, para elegirlos;
- solo POST, de quien ha entrado, con el token CSRF y si puede ver esa lista; se guarda siempre para la cuenta que ha
  entrado y vuelve solo a una página de esta web;
- sin código en la página (Content-Security-Policy);
- lo elegido no es del inventario: no se borra al sobrescribirlo;
- «Lo que ves»: lo que pide cada función que da una celda se mira una vez, no en cada celda (nucleo/tablas.py).
Todo inventado.
"""
import inspect
import io
import json
import re
from datetime import date, datetime
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client, SimpleTestCase
from django.urls import reverse

from perifericos.models import Periferico

from .models import PreferenciaLista
from .pruebas import PruebaWeb
from .tests_seguridad_cabeceras import MANEJADOR, SCRIPT_EN_LINEA

GUARDAR = reverse('nucleo:columnas')
IPS = reverse('red:direccionip_lista')
PERIFERICOS = reverse('perifericos:periferico_lista')


def columnas(r):
    return [c.name for c in r.context['table'].columns]


class EnTodasLasListas(PruebaWeb):
    def test_las_listas_y_las_pestanas(self):
        from .rutas import PAGINAS, TABLAS
        from .ficha import url_de
        for modelo in PAGINAS:
            url = url_de(modelo, 'lista')
            if url is None or modelo._meta.label_lower not in TABLAS:
                continue
            with self.subTest(url=url):
                r = self.client.get(url)
                if r.status_code == 404:        # VRF, sin «Usa VRF»
                    continue
                self.assertEqual(r.status_code, 200)
                self.assertContains(r, 'id="inv-columnas"')
                self.assertEqual(r.context['columnas']['tabla'], modelo._meta.label_lower)
        r = self.abre(reverse('maquinas:maquina_ips', args=[self.d.pc.pk]))
        self.assertEqual(r.context['columnas']['tabla'], 'red.direccionip')
        self.assertEqual(r.context['columnas']['fijos'], f'maquina={self.d.pc.pk}')

    def test_la_que_lleva_a_la_ficha_sale_siempre(self):
        """La del nombre o, si la primera es de otra tabla, la que lleva a la ficha de la fila."""
        from .rutas import TABLAS
        for lista, columna in {'maquinas.maquina': 'nombre', 'maquinas.modelo': 'nombre', 'red.puertoabierto': 'puerto',
                               'conexiones.macvista': 'mac', 'aplicaciones.despliegue': 'ver',
                               'perifericos.periferico': 'periferico'}.items():
            with self.subTest(lista=lista):
                tabla_class = TABLAS[lista]
                self.assertEqual(tabla_class(tabla_class._meta.model.objects.none()).obligatoria, columna)
        modelos = reverse('maquinas:modelo_lista')
        self.client.post(GUARDAR, {'columnas_tabla': 'maquinas.modelo', 'columnas_volver': modelos,
                                   'columna': ['part_number']})
        self.assertEqual(columnas(self.abre(modelos)), ['nombre', 'part_number'])

    def test_la_pestana_comparte_lo_de_su_tabla(self):
        r = self.client.post(GUARDAR, {'columnas_tabla': 'red.direccionip', 'columnas_volver': IPS, 'filtros': '',
                                       'columna': ['estado', 'mac_vista']})
        self.assertRedirects(r, IPS, fetch_redirect_response=False)
        self.assertEqual(columnas(self.abre(IPS)), ['direccion', 'estado', 'mac_vista'])
        pestana = self.abre(reverse('maquinas:maquina_ips', args=[self.d.pc.pk]))
        self.assertEqual(columnas(pestana), ['direccion', 'estado', 'mac_vista'])
        self.assertContains(pestana, '02:AA:BB:CC:DD:01')                     # la MAC vista
        # desde la pestaña (htmx: su dirección), lo mismo
        pestana_url = reverse('red:segmento_ips', args=[self.d.segmento.pk])
        r = self.client.post(GUARDAR, {'columnas_tabla': 'red.direccionip', 'columna': ['nombre_dns'],
                                       'columnas_fijos': f'segmento={self.d.segmento.pk}'},
                             HTTP_HX_REQUEST='true', HTTP_HX_CURRENT_URL=f'http://testserver{pestana_url}?q=10.20')
        self.assertRedirects(r, f'{pestana_url}?q=10.20', fetch_redirect_response=False)
        self.assertEqual(columnas(self.abre(IPS)), ['direccion', 'nombre_dns'])
        r = self.abre(f'{pestana_url}?q=10.20', HTTP_HX_REQUEST='true', HTTP_HX_TRIGGER='inv-columnas')
        self.assertEqual(columnas(r), ['direccion', 'nombre_dns'])

    def test_los_perifericos(self):
        d = self.d
        tabla = self.abre(PERIFERICOS).context['table']
        self.assertTrue({'modelo', 'fabricante', 'num_inventario', 'proveedor', 'fecha_compra'}
                        <= set(tabla.disponibles))
        self.assertFalse({'modelo', 'fabricante'} & set(tabla.columns.names()))
        self.client.post(GUARDAR, {'columnas_tabla': 'perifericos.periferico', 'columnas_volver': PERIFERICOS,
                                   'columna': ['fabricante', 'modelo', 'num_serie']})
        r = self.abre(PERIFERICOS)
        self.assertEqual(columnas(r), ['periferico', 'fabricante', 'modelo', 'num_serie'])
        self.assertContains(r, d.modelo_monitor.fabricante.nombre)
        # con un tipo, las columnas de los campos personalizados de los demás tipos ni se ofrecen
        pulgadas = d.campos_pantalla['pulgadas'].nombre_campo
        self.assertIn(pulgadas, self.abre(f'{PERIFERICOS}?tipo={d.tipo_monitor.pk}').context['table'].disponibles)
        self.assertNotIn(pulgadas, self.abre(f'{PERIFERICOS}?tipo={d.tipo_camara.pk}').context['table'].disponibles)
        # al exportar lo que se ve, las fechas como fechas (sin «vencida» ni «hace más de 1 año»), o «Nunca»
        from openpyxl import load_workbook
        Periferico.objects.filter(pk=d.monitor.pk).update(ultima_verificacion=date(2020, 1, 1),
                                                          fin_garantia=date(2021, 1, 1), fecha_compra=date(2019, 1, 1))
        Periferico.objects.filter(pk=d.camara.pk).update(ultima_verificacion=None)
        self.client.post(GUARDAR, {'columnas_tabla': 'perifericos.periferico', 'columnas_volver': PERIFERICOS,
                                   'columna': ['num_serie', 'ultima_verificacion', 'fin_garantia', 'fecha_compra']})
        hoja = load_workbook(io.BytesIO(self.abre(f'{PERIFERICOS}?exportar=xlsx').content)).active
        filas = [dict(zip([c.value for c in hoja[1]], [c.value for c in fila])) for fila in hoja.iter_rows(min_row=2)]
        monitor = next(f for f in filas if f['Periférico'] == str(d.monitor))
        self.assertEqual((monitor['Última verificación'], monitor['Garantía'], monitor['Fecha de compra']),
                         (datetime(2020, 1, 1), datetime(2021, 1, 1), datetime(2019, 1, 1)))
        camara = next(f for f in filas if f['Periférico'] == str(d.camara))
        self.assertEqual(camara['Última verificación'], 'Nunca')

    def test_sin_entradas_repetidas_en_el_historial(self):
        # al marcar una casilla o «Restablecer», la dirección no cambia: el panel no hereda el hx-push-url del
        # formulario de los filtros (cada casilla era otro «Atrás» a la misma página, que se pedía otra vez)
        html = self.abre(IPS).content.decode()
        formulario = re.search(r'<form [^>]*class="inv-lista-filtros"[^>]*>', html).group()
        panel = re.search(r'<div [^>]*id="inv-columnas"[^>]*>', html).group()
        self.assertIn('hx-push-url="true"', formulario)
        self.assertIn('hx-push-url="false"', panel)
        # Intro en «Buscar» también por htmx (submit): sin él, el navegador cargaba la página entera, con otra entrada
        self.assertIn('hx-trigger="input delay:400ms, change, submit"', formulario)
        self.assertIn('id="inv-columnas-restablecer"', html[html.index(panel):html.index('id="inv-form-columnas"')])
        # y si un filtro deja la dirección que ya se ve («Buscar» al salir del campo, tras filtrar al escribir), htmx
        # la pone en la misma entrada (inventario.js), no en otra igual
        with open(finders.find('inventario/inventario.js'), encoding='utf-8') as f:
            js = f.read()
        inicio = js.index("document.addEventListener('htmx:beforeHistoryUpdate', function (ev) {")
        manejador = js[inicio:js.index('\n  });\n', inicio)]
        self.assertIn("cambio.type === 'push' && cambio.path === location.pathname + location.search + location.hash",
                      manejador)
        self.assertIn("cambio.type = 'replace';", manejador)

    def test_sin_codigo_en_la_pagina(self):
        r = self.abre(IPS)
        self.assertIn("script-src 'self'", r['Content-Security-Policy'])
        html = r.content.decode()
        panel = html[html.index('<div class="dropdown inv-columnas">'):html.index('id="inv-form-columnas"')]
        self.assertEqual(SCRIPT_EN_LINEA.findall(html), [])
        self.assertEqual(MANEJADOR.findall(panel), [])
        self.assertNotIn('style=', panel)
        self.assertNotIn('hx-on', panel)


class ConHtmx(PruebaWeb):
    """Volver atrás y marcar una columna mientras se filtra: htmx sin copias de las páginas, la página entera cuando
    vuelve atrás a una que no tiene y lo de la tarjeta de uno en uno (nucleo/htmx.py, columnas._repinta)."""

    def test_sin_copias_de_las_paginas_en_el_navegador(self):
        # al volver atrás, la página entera como está ahora: ni la tabla ni las casillas de antes (con una casilla
        # marcada en la copia vieja, la siguiente desharía lo guardado después)
        html = self.abre(IPS).content.decode()
        meta = re.search(r'<meta name="htmx-config" content=\'([^\']*)\'>', html)
        self.assertEqual(json.loads(meta.group(1)), {'historyCacheSize': 0, 'refreshOnHistoryMiss': True})
        self.assertLess(meta.start(), html.index('</head>'))

    def test_al_volver_atras_la_pagina_entera(self):
        # htmx que aún la pide (HX-History-Restore-Request): la página, con el menú y los filtros, y las casillas una vez
        pestana = reverse('maquinas:maquina_ips', args=[self.d.pc.pk])
        for url in (f'{IPS}?q=10', f'{pestana}?q=10', f'{reverse("importacion:lista")}?q=a'):
            with self.subTest(url=url):
                r = self.abre(url, HTTP_HX_REQUEST='true', HTTP_HX_HISTORY_RESTORE_REQUEST='true',
                              HTTP_HX_CURRENT_URL=f'http://testserver{url}')
                html = r.content.decode()
                self.assertIn('<html', html)
                self.assertIn('class="inv-lista-filtros"', html)
                self.assertNotIn('hx-swap-oob', html)
                self.assertLessEqual(html.count('id="inv-columnas-opciones"'), 1)
                # al filtrar, solo la tabla, como siempre
                r = self.abre(url, HTTP_HX_REQUEST='true')
                self.assertNotIn('<html', r.content.decode())

    def test_lo_de_la_tarjeta_de_uno_en_uno(self):
        html = self.abre(IPS).content.decode()
        filtros = re.search(r'<form [^>]*class="inv-lista-filtros"[^>]*>', html).group(0)
        panel = re.search(r'<div [^>]*id="inv-columnas"[^>]*>', html).group(0)
        # filtrar y marcar una columna van por la misma cola (la tarjeta): lo de después sale cuando llega lo de antes
        for elemento in (filtros, panel):
            self.assertIn('hx-sync="closest .inv-lista:queue last"', elemento)
        self.assertIn('<div class="card inv-lista">', html)
        # marcar una columna no deja otra entrada en el historial (la misma dirección)
        self.assertIn('hx-push-url="true"', filtros)
        self.assertIn('hx-push-url="false"', panel)


class LoQuePideCadaFuncion(SimpleTestCase):
    """django-tables2 mira qué argumentos pide la función de cada celda (utils.signature): se mira una vez por
    función, con lo mismo que miraría él cada vez (nucleo/tablas.py)."""

    def test_una_vez_por_funcion(self):
        from django_tables2 import utils

        from . import tablas  # noqa: F401 (lo deja puesto)

        def valor(record, value, *posicionales, **resto):
            return value

        class Tabla:
            def render_estado(self, value, record):
                return value

        class Llamable:
            def __call__(self, value):
                return value
        with mock.patch.object(inspect, 'signature', wraps=inspect.signature) as mirada:
            for _ in range(3):
                self.assertEqual(utils.signature(valor), (('record', 'value'), 'resto'))
                # la de un método, sin el self y la misma para todos los objetos de su clase
                self.assertEqual(utils.signature(Tabla().render_estado), (('value', 'record'), None))
            self.assertEqual(mirada.call_count, 2)
            # la función sola (sin objeto), con el self
            self.assertEqual(utils.signature(Tabla.render_estado), (('self', 'value', 'record'), None))
            self.assertEqual(mirada.call_count, 3)
            # lo demás (un objeto que se llama), cada vez, como siempre
            for _ in range(2):
                self.assertEqual(utils.signature(Llamable()), (('value',), None))
            self.assertEqual(mirada.call_count, 5)


class Seguridad(PruebaWeb):
    def datos(self, **extra):
        return {'columnas_tabla': 'red.direccionip', 'columnas_volver': IPS, 'columna': ['estado'], **extra}

    def test_solo_post_de_quien_ha_entrado_y_puede_ver_la_lista(self):
        self.assertEqual(self.client.get(GUARDAR).status_code, 405)
        self.client.logout()
        r = self.client.post(GUARDAR, self.datos())
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith(reverse('login')))
        nadie = get_user_model().objects.create_user('sin-grupo', '', None)
        self.client.force_login(nadie)
        self.assertEqual(self.client.post(GUARDAR, self.datos()).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(GUARDAR, self.datos(columnas_tabla='auth.user')).status_code, 400)
        self.assertEqual(self.client.post(GUARDAR, self.datos(columnas_tabla='')).status_code, 400)
        self.assertFalse(PreferenciaLista.objects.exists())
        # sin el token CSRF, nada
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.admin)
        self.assertEqual(cliente.post(GUARDAR, self.datos()).status_code, 403)
        self.assertFalse(PreferenciaLista.objects.exists())

    def test_cada_cuenta_lo_suyo(self):
        """No hay forma de decir de qué cuenta: siempre la que ha entrado (lo que llegue de más no cuenta)."""
        otra = self.usuario_con_grupo('Solo lectura')
        self.client.post(GUARDAR, self.datos(usuario=otra.pk, usuario_id=otra.pk))
        self.assertEqual(list(PreferenciaLista.objects.values_list('usuario', flat=True)), [self.admin.pk])
        self.client.force_login(otra)
        self.assertIn('nombre_dns', columnas(self.abre(IPS)))
        self.client.post(GUARDAR, self.datos(columna=['nombre_dns']))
        self.assertEqual(columnas(self.abre(IPS)), ['direccion', 'nombre_dns'])
        self.client.force_login(self.admin)
        self.assertEqual(columnas(self.abre(IPS)), ['direccion', 'estado'])

    def test_no_es_del_inventario(self):
        from importacion import sobrescribir
        borrar, donde, anular = sobrescribir.que_se_borra()
        self.assertNotIn(PreferenciaLista, borrar)
        self.assertNotIn(PreferenciaLista, donde)
        self.assertNotIn(PreferenciaLista, anular)
