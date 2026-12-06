"""
«Columnas» en todas las listas (nucleo/columnas.py), y lo que pide a la página que lo guarda:
- cada lista con rutas() lo tiene, también la pestaña de una ficha con la lista de otra tabla (comparte lo elegido con
  la lista de esa tabla); las IPs con la MAC vista y los periféricos con su modelo y su fabricante, para elegirlos;
- solo POST, de quien ha entrado, con el token CSRF y si puede ver esa lista; se guarda siempre para la cuenta que ha
  entrado y vuelve solo a una página de esta web;
- sin código en la página (Content-Security-Policy);
- lo elegido no es del inventario: no se borra al sobrescribirlo.
Todo inventado.
"""
import io
import re
from datetime import date, datetime

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client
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
