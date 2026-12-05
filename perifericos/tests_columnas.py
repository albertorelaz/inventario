"""
«Columnas» en los periféricos (nucleo/columnas.py, PerifericoTabla.lista): cada tipo del catálogo (su opción del menú,
?tipo=N) es una lista con lo suyo, como cada categoría de máquina; la de todos los periféricos, otra. Solo con un tipo
que existe: un ?tipo= inventado es la de todos (no se guardan listas inventadas). Lo elegido antes, cuando todas eran
una (perifericos 0008), pasa a cada tipo. Todo inventado.
"""
import csv
import io

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from nucleo.models import PreferenciaLista
from nucleo.pruebas import ConsultasFijas, PruebaWeb

from .models import Periferico, TipoPeriferico

GUARDAR = reverse('nucleo:columnas')
LISTA = reverse('perifericos:periferico_lista')
TODOS = 'perifericos.periferico'


def columnas(r):
    return [c.name for c in r.context['table'].columns]


class CadaTipo(PruebaWeb):
    def setUp(self):
        super().setUp()
        self.monitores = f'{LISTA}?tipo={self.d.tipo_monitor.pk}'
        self.camaras = f'{LISTA}?tipo={self.d.tipo_camara.pk}'

    def guarda(self, filtros, *marcadas, cabeceras=None, **extra):
        datos = {'columnas_tabla': TODOS, 'columnas_volver': LISTA, 'filtros': filtros, 'columna': list(marcadas),
                 **extra}
        return self.client.post(GUARDAR, datos, **(cabeceras or {}))

    def test_cada_tipo_lo_suyo(self):
        monitor = self.d.tipo_monitor
        r = self.guarda(f'tipo={monitor.pk}&q=mon', 'modelo', 'num_serie')
        self.assertRedirects(r, f'{self.monitores}&q=mon', fetch_redirect_response=False)
        self.assertEqual(PreferenciaLista.objects.get().lista, f'perifericos.periferico:tipo:{monitor.pk}')
        self.assertEqual(columnas(self.abre(self.monitores)), ['periferico', 'modelo', 'num_serie'])
        # con otros filtros, el orden y la página, la misma lista
        self.assertEqual(columnas(self.abre(f'{self.monitores}&estado=en_uso&sort=-num_serie&page=1')),
                         ['periferico', 'modelo', 'num_serie'])
        # las cámaras y todos los periféricos, como estaban
        por_defecto = columnas(self.abre(LISTA))
        self.assertIn('responsable', por_defecto)
        self.assertNotIn('modelo', por_defecto)
        self.assertIn('responsable', columnas(self.abre(self.camaras)))
        # cada una con lo suyo, sin tocar las demás
        self.guarda(f'tipo={self.d.tipo_camara.pk}', 'estado')
        self.guarda('', 'fabricante')
        self.assertEqual(columnas(self.abre(self.camaras)), ['periferico', 'estado'])
        self.assertEqual(columnas(self.abre(LISTA)), ['periferico', 'fabricante'])
        self.assertEqual(columnas(self.abre(self.monitores)), ['periferico', 'modelo', 'num_serie'])
        self.assertEqual(PreferenciaLista.objects.count(), 3)
        # «Restablecer» en los monitores: las de su lista otra vez; las demás se quedan
        self.guarda(f'tipo={monitor.pk}', columnas_restablecer='1')
        self.assertIn('responsable', columnas(self.abre(self.monitores)))
        self.assertEqual(sorted(PreferenciaLista.objects.values_list('lista', flat=True)),
                         [TODOS, f'perifericos.periferico:tipo:{self.d.tipo_camara.pk}'])
        # y cada cuenta, lo suyo
        otra = self.usuario_con_grupo('Solo lectura')
        self.client.force_login(otra)
        self.assertIn('responsable', columnas(self.abre(self.camaras)))

    def test_solo_tipos_que_existen(self):
        """Un tipo que no existe (o no es un número) no es otra lista: lo elegido va a la de todos."""
        self.guarda(f'tipo={self.d.tipo_monitor.pk}', 'num_serie')
        for inventado in ('987654321', 'monitor', '-1', ' ', '1e3', '٣'):
            with self.subTest(tipo=inventado):
                self.guarda(f'tipo={inventado}', 'estado')
        self.assertEqual(sorted(PreferenciaLista.objects.values_list('lista', flat=True)),
                         [TODOS, f'perifericos.periferico:tipo:{self.d.tipo_monitor.pk}'])
        self.assertEqual(columnas(self.abre(f'{LISTA}?tipo=987654321')), ['periferico', 'estado'])
        # un tipo nuevo del catálogo empieza con las de la lista
        nuevo = TipoPeriferico.objects.create(nombre='Lector de tarjetas', orden=99)
        self.assertIn('responsable', columnas(self.abre(f'{LISTA}?tipo={nuevo.pk}')))
        self.guarda(f'tipo={nuevo.pk}', 'estado')
        self.assertTrue(PreferenciaLista.objects.filter(lista=f'perifericos.periferico:tipo:{nuevo.pk}').exists())

    def test_con_htmx(self):
        monitor = self.d.tipo_monitor
        # al marcar una casilla: la lista es la de la dirección de la página (la de ahora, con su tipo)
        r = self.guarda('', 'num_serie', cabeceras={'HTTP_HX_REQUEST': 'true',
                                                    'HTTP_HX_CURRENT_URL': f'http://testserver{self.monitores}&q=x'})
        self.assertRedirects(r, f'{self.monitores}&q=x', fetch_redirect_response=False)
        self.assertEqual(PreferenciaLista.objects.get().lista, f'perifericos.periferico:tipo:{monitor.pk}')
        # al elegir el tipo en los filtros (htmx repinta la tabla): las columnas y las casillas de ese tipo
        r = self.abre(self.monitores, HTTP_HX_REQUEST='true')
        self.assertTemplateUsed(r, 'nucleo/inc/tabla.html')
        self.assertEqual(columnas(r), ['periferico', 'num_serie'])
        self.assertContains(r, 'id="inv-columnas-opciones" hx-swap-oob="innerHTML"')
        self.assertTrue(r.context['columnas']['elegidas'])
        r = self.abre(self.camaras, HTTP_HX_REQUEST='true')
        self.assertIn('responsable', columnas(r))
        self.assertFalse(r.context['columnas']['elegidas'])
        self.assertEqual(r.context['columnas']['filtros'], f'tipo={self.d.tipo_camara.pk}')

    def test_el_modelo_sin_repetir_el_fabricante(self):
        """Con la columna Fabricante a la vista, el modelo sin él delante, como en las máquinas (en la página y al
        exportar lo que se ve); sin ella, con él."""
        fabricante, modelo = self.d.modelo_monitor.fabricante.nombre, self.d.modelo_monitor.nombre
        self.guarda(f'tipo={self.d.tipo_monitor.pk}', 'fabricante', 'modelo')
        # (la tabla sola, como la pide htmx: el desplegable Modelo de los filtros lo lleva delante)
        r = self.abre(self.monitores, HTTP_HX_REQUEST='true')
        self.assertContains(r, f'>{modelo}</a>')
        self.assertNotContains(r, f'>{fabricante} {modelo}</a>')
        filas = list(csv.reader(io.StringIO(self.abre(f'{self.monitores}&exportar=csv').content.decode('utf-8-sig')),
                                delimiter=';'))
        self.assertEqual(filas[0], ['Periférico', 'Fabricante', 'Modelo'])
        self.assertIn([fabricante, modelo], [f[1:] for f in filas[1:]])
        self.guarda(f'tipo={self.d.tipo_monitor.pk}', 'modelo')
        self.assertContains(self.abre(self.monitores, HTTP_HX_REQUEST='true'), f'>{fabricante} {modelo}</a>')

    def test_lo_que_ves_y_las_pestanas(self):
        from openpyxl import load_workbook
        self.guarda(f'tipo={self.d.tipo_monitor.pk}', 'num_serie', 'modelo')
        hoja = load_workbook(io.BytesIO(self.abre(f'{self.monitores}&exportar=xlsx').content)).active
        self.assertEqual([c.value for c in hoja[1]], ['Periférico', 'Modelo', 'Nº de serie'])
        self.assertEqual(hoja.max_row, 1 + Periferico.objects.filter(tipo=self.d.tipo_monitor).count())
        # la de todos no cambia
        hoja = load_workbook(io.BytesIO(self.abre(f'{LISTA}?exportar=xlsx').content)).active
        self.assertIn('Responsable', [c.value for c in hoja[1]])

    def test_sin_entrar_nada(self):
        r = Client().post(GUARDAR, {'columnas_tabla': TODOS, 'filtros': f'tipo={self.d.tipo_monitor.pk}',
                                    'columna': ['estado']})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(PreferenciaLista.objects.exists())


@override_settings(SECURE_SSL_REDIRECT=False)
class LoElegidoAntes(TransactionTestCase):
    """perifericos 0008: lo que cada cuenta tenía elegido en «Columnas» de los periféricos (antes, una sola lista para
    todos los tipos) pasa a cada tipo en el que no tiene nada elegido, y lo sigue viendo igual; la de todos se queda
    con lo suyo. Hacia atrás no quita nada, y otra vez hacia delante no lo repite."""
    serialized_rollback = True      # empieza con lo que crean las migraciones (los tipos del catálogo...)

    ANTES = [('perifericos', '0007_inventario_unico_y_pantalla_en_campos')]

    def test_ida_y_vuelta(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.ANTES)
        # (la tabla de PreferenciaLista es la misma: la 0008 solo copia filas)
        ana = get_user_model().objects.create_superuser('ana.ejemplo', '', None)
        beto, carla = (get_user_model().objects.create_user(n, '', None) for n in ('beto.prueba', 'carla.demo'))
        monitor = TipoPeriferico.objects.get(nombre='Monitor')
        # como las guarda «Columnas»: todas las que ofrece la lista, si se ven o no
        elegidas = {'periferico': True, 'estado': False, 'responsable': False, 'departamento': False,
                    'conectado_a': False, 'fabricante': True, 'modelo': True, 'num_serie': True,
                    'num_inventario': False, 'ubicacion': True, 'ultima_verificacion': False, 'proveedor': False,
                    'fecha_compra': False, 'fin_garantia': False}
        PreferenciaLista.objects.create(usuario=ana, lista=TODOS, columnas=elegidas)
        # beto, también en los monitores (no se pisa); carla, solo en las máquinas
        PreferenciaLista.objects.create(usuario=beto, lista=TODOS, columnas={'periferico': True, 'proveedor': True})
        PreferenciaLista.objects.create(usuario=beto, lista=f'{TODOS}:tipo:{monitor.pk}', columnas={'estado': True})
        PreferenciaLista.objects.create(usuario=carla, lista='maquinas.maquina', columnas={'nombre': True})

        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        tipos = [f'{TODOS}:tipo:{pk}' for pk in TipoPeriferico.objects.values_list('pk', flat=True)]
        self.assertGreaterEqual(len(tipos), 4)

        def de(usuario):
            return dict(PreferenciaLista.objects.filter(usuario=usuario).values_list('lista', 'columnas'))
        self.assertEqual(de(ana), {TODOS: elegidas, **dict.fromkeys(tipos, elegidas)})
        self.assertEqual(de(beto), {TODOS: {'periferico': True, 'proveedor': True},
                                    **dict.fromkeys(tipos, {'periferico': True, 'proveedor': True}),
                                    f'{TODOS}:tipo:{monitor.pk}': {'estado': True}})
        self.assertEqual(de(carla), {'maquinas.maquina': {'nombre': True}})
        # en la lista de cada tipo (la de PerifericoTabla.lista), lo que eligió antes
        cliente = Client()
        cliente.force_login(ana)
        vistas = ['periferico', 'fabricante', 'modelo', 'num_serie', 'ubicacion']
        for tipo in TipoPeriferico.objects.all():
            with self.subTest(tipo=tipo.nombre):
                self.assertEqual(columnas(cliente.get(f'{LISTA}?tipo={tipo.pk}')), vistas)
        self.assertEqual(columnas(cliente.get(LISTA)), vistas)

        # hacia atrás no quita nada; otra vez hacia delante, nada repetido
        cuantas = PreferenciaLista.objects.count()
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.ANTES)
        self.assertEqual(PreferenciaLista.objects.count(), cuantas)
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        self.assertEqual(PreferenciaLista.objects.count(), cuantas)


class ConsultasPorTipo(ConsultasFijas):
    """Con lo elegido en la lista de un tipo, las mismas consultas con N filas que con 3N (el tipo de la lista sale de
    los tipos de la petición, que ya lee el menú)."""
    def crea(self, desde, cuantas):
        d = self.d
        for i in range(desde, desde + cuantas):
            Periferico.objects.create(tipo=(d.tipo_monitor, d.tipo_camara)[i % 2], modelo=d.modelo_monitor,
                                      num_serie=f'S-{i}', responsable=d.lucia)

    def test_listas(self):
        for tipo in (self.d.tipo_monitor, self.d.tipo_camara):
            PreferenciaLista.objects.create(usuario=self.admin, lista=f'perifericos.periferico:tipo:{tipo.pk}',
                                            columnas={'periferico': True, 'modelo': True, 'fabricante': True,
                                                      'responsable': False})
        self.no_crecen([f'{LISTA}?tipo={self.d.tipo_monitor.pk}', f'{LISTA}?tipo={self.d.tipo_camara.pk}&sort=modelo',
                        f'{LISTA}?tipo={self.d.tipo_monitor.pk}&exportar=csv'], self.crea)
