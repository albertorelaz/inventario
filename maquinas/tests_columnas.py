"""
La lista de máquinas con «Columnas» (el filtro Fabricante, en tests_filtro_fabricante.py):
- las columnas que se ofrecen y las que salen por defecto en cada opción del menú (en las de «Comunicaciones y
  seguridad», el inventario de firmware: la IP, las MACs, el fabricante, el modelo, el nº de serie, el firmware, la
  ubicación y cuándo se vio, también al exportar lo que se ve); la MAC (la primera y «+N») y el sistema operativo con
  su versión;
- lo elegido se guarda por cuenta y por lista, y se aplica en el servidor: lo que no se ve no se pinta ni se lee (las
  consultas no crecen con las filas, con todas las columnas o con pocas);
- «Exportar»: lo de siempre (la plantilla, para volver a importar) no cambia; «Lo que ves», solo las columnas que se
  ven, con los filtros y el orden de la lista.
Todo inventado.
"""
import csv
import inspect
import io
import ipaddress
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest import mock
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from nucleo import descargas
from nucleo.models import PreferenciaLista
from nucleo.pruebas import ConsultasFijas, PruebaWeb, filas_leidas
from nucleo.rutas import TABLAS
from red.models import DireccionIP, Segmento

from .models import MAC, CategoriaMaquina, Fabricante, Maquina, Modelo, SistemaOperativo
from .tests_rendimiento import crea_maquinas

LISTA = reverse('maquinas:maquina_lista')
EXPORTAR = reverse('maquinas:maquina_exportar')
GUARDAR = reverse('nucleo:columnas')
FIREWALL = f'{LISTA}?categoria_nombre=Firewall'


def columnas(r):
    return [c.name for c in r.context['table'].columns]


def csv_de(r):
    return list(csv.reader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))


def la_tabla(consultas):
    """La consulta de las filas de la página (la de las máquinas con LIMIT), de las capturadas (no las de los
    desplegables de los filtros, que miran las máquinas en un EXISTS)."""
    return next(q['sql'] for q in consultas if q['sql'].startswith('SELECT "maquinas_maquina".')
                and 'LIMIT' in q['sql'] and 'COUNT(' not in q['sql'])


class ConUnFirewall(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.redes = Fabricante.objects.create(nombre='Ejemplo Redes')
        Fabricante.objects.create(nombre='Sin Modelos')
        cls.firmware = SistemaOperativo.objects.create(nombre='EjemploOS', familia='firmware', version='7.4.11')
        cls.fw = Maquina.objects.create(nombre='fw-columnas', categoria=d.categorias['Firewall'], sede=d.sede,
                                        modelo=Modelo.objects.create(fabricante=cls.redes, nombre='FW-200E'),
                                        num_serie='SERIE-FW-0001', sistema_operativo=cls.firmware,
                                        perfil_de_acceso=d.perfil)
        for i in range(3):
            MAC.objects.create(direccion=f'02:00:5e:00:53:0{i + 1}', maquina=cls.fw)

    def guarda(self, filtros, *marcadas, cabeceras=None, **extra):
        """Lo que envía «Columnas» (sin JS, o con htmx: cabeceras); extra, de más en lo enviado."""
        return self.client.post(GUARDAR, {'columnas_tabla': 'maquinas.maquina', 'columnas_volver': LISTA,
                                          'filtros': filtros, 'columna': list(marcadas), **extra}, **(cabeceras or {}))


class PorDefecto(ConUnFirewall):
    def test_las_de_cada_opcion_del_menu(self):
        general = columnas(self.abre(LISTA))
        self.assertIn('macs', general)
        for fuera in ('num_serie', 'modelo', 'fabricante', 'sistema_operativo', 'perfil_de_acceso', 'fecha_baja'):
            self.assertNotIn(fuera, general)
        firewall = columnas(self.abre(FIREWALL))
        self.assertEqual(firewall[0], 'nombre')
        for dentro in ('modelo', 'num_serie', 'sistema_operativo', 'macs', 'ip_principal', 'visto'):
            self.assertIn(dentro, firewall)
        # sin lo que no suele tener un equipo de red, ni la categoría en la lista de una sola
        for fuera in ('responsable', 'departamento', 'cluster', 'host', 'cpu', 'memoria_mb', 'categoria',
                      'tipo_categoria', 'sede_calculada'):
            self.assertNotIn(fuera, firewall)
        # el nombre, su IP y su MAC delante, justo detrás lo que lo identifica, y dónde está y cuándo se vio: el
        # inventario de firmware (sin el estado ni la garantía, que se marcan en «Columnas»)
        self.assertEqual(firewall, ['nombre', 'ip_principal', 'macs', 'fabricante', 'modelo', 'num_serie',
                                    'sistema_operativo', 'ubicacion', 'visto'])
        self.assertIn('categoria', columnas(self.abre(f'{LISTA}?tipo_categoria=red')))
        fisicas = columnas(self.abre(f'{LISTA}?tipo=fisica'))
        self.assertTrue({'modelo', 'sistema_operativo', 'macs'} <= set(fisicas))
        self.assertFalse({'tipo', 'host'} & set(fisicas))
        virtuales = self.abre(f'{LISTA}?tipo=virtual').context['table']
        self.assertTrue({'usuario_admin', 'sistema_operativo'} <= set(virtuales.columns.names()))
        # en las virtuales no se ofrece lo de un equipo físico
        self.assertFalse({'modelo', 'fabricante', 'num_serie', 'ubicacion', 'fin_garantia'}
                         & set(virtuales.disponibles))
        # las demás, para elegirlas
        self.assertTrue({'num_serie', 'num_inventario', 'fabricante', 'modelo', 'sistema_operativo', 'macs',
                         'memoria_mb', 'visto', 'perfil_de_acceso', 'proveedor', 'criticidad', 'disco_mb'}
                        <= set(self.abre(LISTA).context['table'].disponibles))

    def test_los_filtros_no_cambian_lo_de_la_lista(self):
        """Lo que sale por defecto depende solo de la lista (lo que la distingue: la categoría del menú, o físicas o
        virtuales), no de los demás filtros: al marcar una casilla se guardan todas las que se ven, y valen igual sin
        filtros."""
        general = columnas(self.abre(LISTA))
        # en todas las máquinas, el filtro Tipo en «Comunicaciones y seguridad»: siguen las de todas
        red = columnas(self.abre(f'{LISTA}?tipo_categoria=red'))
        self.assertEqual(red, general)
        self.assertIn('responsable', red)
        # en la de una categoría, el filtro Física o virtual tampoco cambia las suyas
        self.assertEqual(columnas(self.abre(f'{FIREWALL}&tipo=fisica')), columnas(self.abre(FIREWALL)))
        # el panel como está, más una casilla: lo de todas las máquinas, que sin filtros sale igual
        self.guarda('tipo_categoria=red', *red, 'num_inventario')
        self.assertEqual(PreferenciaLista.objects.get().lista, 'maquinas.maquina')
        tabla = self.abre(LISTA).context['table']
        self.assertEqual(columnas(self.abre(LISTA)),
                         [c for c in tabla.disponibles if c in {*general, 'num_inventario'}])
        self.assertIn('responsable', columnas(self.abre(LISTA)))

    def test_la_mac_y_el_firmware(self):
        r = self.abre(FIREWALL)
        self.assertContains(r, '02:00:5E:00:53:01')
        self.assertContains(r, 'title="02:00:5E:00:53:01, 02:00:5E:00:53:02, 02:00:5E:00:53:03">+2</span>')
        self.assertNotContains(r, '>02:00:5E:00:53:02<')
        self.assertContains(r, 'EjemploOS 7.4.11')
        self.assertEqual(self.abre(FIREWALL).context['table'].columns['sistema_operativo'].header,
                         'Sistema operativo / firmware')
        # la versión no se repite si ya va en el nombre
        self.assertContains(self.abre(f'{LISTA}?tipo=virtual'), 'Debian 13</td>')


class ElOrden(ConUnFirewall):
    """El nombre, la IP principal y la MAC, delante en todas las listas de máquinas (a 1280 px, la MAC sin desplazar la
    tabla de lado); en las de «Comunicaciones y seguridad», detrás, el fabricante, el modelo, el nº de serie y el
    firmware. Lo elegido en «Columnas» dice qué se ve, no en qué orden: el orden es el de la lista, el mismo para
    todas las cuentas."""

    def test_delante_en_todas_las_listas(self):
        for url in (LISTA, f'{LISTA}?tipo=fisica', f'{LISTA}?tipo=virtual', f'{LISTA}?categoria_nombre=Sobremesa',
                    f'{LISTA}?estado=todas&sort=-nombre'):
            with self.subTest(url=url):
                r = self.abre(url)
                self.assertEqual(columnas(r)[:3], ['nombre', 'ip_principal', 'macs'])
                self.assertEqual(r.context['table'].disponibles[:3], ['nombre', 'ip_principal', 'macs'])
                # detrás, las de siempre en su orden: el responsable delante del estado
                if 'responsable' in columnas(r):
                    self.assertLess(columnas(r).index('responsable'), columnas(r).index('estado'))
        for categoria in ('Firewall', 'Switch', 'Router', 'Punto de acceso wifi', 'WAF'):
            with self.subTest(categoria=categoria):
                r = self.abre(f'{LISTA}?categoria_nombre={categoria}')
                self.assertEqual(columnas(r)[:7], ['nombre', 'ip_principal', 'macs', 'fabricante', 'modelo',
                                                   'num_serie', 'sistema_operativo'])
                # el panel de «Columnas», en el mismo orden
                opciones = [o['nombre'] for o in r.context['columnas']['opciones']]
                self.assertEqual(opciones[:7], ['nombre', 'ip_principal', 'macs', 'fabricante', 'modelo', 'num_serie',
                                                'sistema_operativo'])
                self.assertEqual([o for o in opciones if o in columnas(r)], columnas(r))
        # con un filtro que no cambia de lista (el Tipo en «Comunicaciones y seguridad»), el orden de todas
        self.assertEqual(columnas(self.abre(f'{LISTA}?tipo_categoria=red'))[:4],
                         ['nombre', 'ip_principal', 'macs', 'responsable'])

    def test_lo_elegido_sigue_valiendo_con_el_orden_de_la_lista(self):
        """Lo guardado es {columna: se ve}, sin orden (y el JSON de PostgreSQL no guarda el de sus claves): lo
        elegido antes de cambiar el orden sale igual, con el de ahora."""
        guardadas = {'visto': True, 'estado': True, 'sistema_operativo': True, 'num_serie': True, 'macs': True,
                     'ip_principal': True, 'nombre': True, 'ubicacion': False, 'modelo': False,
                     'fin_garantia': False}
        PreferenciaLista.objects.create(usuario=self.admin, lista='maquinas.maquina:categoria:firewall',
                                        columnas=guardadas)
        otra = self.usuario_con_grupo('Solo lectura')
        PreferenciaLista.objects.create(usuario=otra, lista='maquinas.maquina:categoria:firewall',
                                        columnas=dict(reversed(guardadas.items())))
        PreferenciaLista.objects.create(usuario=self.admin, lista='maquinas.maquina',
                                        columnas={'estado': True, 'macs': True, 'responsable': True, 'nombre': True,
                                                  'ip_principal': False})
        # (las que no dice, como diga la lista: el fabricante)
        esperadas = ['nombre', 'ip_principal', 'macs', 'fabricante', 'num_serie', 'sistema_operativo', 'estado',
                     'visto']
        self.assertEqual(columnas(self.abre(FIREWALL)), esperadas)
        general = columnas(self.abre(LISTA))
        self.assertEqual(general[:3], ['nombre', 'macs', 'responsable'])
        self.assertNotIn('ip_principal', general)
        self.assertLess(general.index('responsable'), general.index('estado'))
        # «Lo que ves», en el mismo orden
        self.assertEqual(csv_de(self.abre(f'{FIREWALL}&exportar=csv'))[0],
                         ['Nombre', 'IP principal', 'MAC', 'Fabricante', 'Nº de serie', 'Sistema operativo / firmware',
                          'Estado', 'Visto por última vez'])
        self.client.force_login(otra)
        self.assertEqual(columnas(self.abre(FIREWALL)), esperadas)
        # al marcar una casilla, se guarda lo que se ve, sin orden, y sale en el de la lista
        self.client.force_login(self.admin)
        self.guarda('categoria_nombre=Firewall', 'visto', 'modelo', 'macs')
        self.assertEqual(columnas(self.abre(FIREWALL)), ['nombre', 'macs', 'modelo', 'visto'])


class Elegir(ConUnFirewall):
    def test_se_guarda_por_cuenta_y_por_lista(self):
        r = self.guarda('categoria_nombre=Firewall&q=fw', 'fabricante', 'num_serie', 'perfil_de_acceso')
        self.assertRedirects(r, f'{LISTA}?categoria_nombre=Firewall&q=fw', fetch_redirect_response=False)
        preferencia = PreferenciaLista.objects.get(usuario=self.admin)
        self.assertEqual(preferencia.lista, 'maquinas.maquina:categoria:firewall')
        self.assertEqual({c for c, ve in preferencia.columnas.items() if ve},
                         {'nombre', 'fabricante', 'num_serie', 'perfil_de_acceso'})
        r = self.abre(FIREWALL)
        self.assertEqual(columnas(r), ['nombre', 'fabricante', 'num_serie', 'perfil_de_acceso'])
        self.assertContains(r, self.d.perfil.nombre)
        self.assertNotContains(r, '?sort=ubicacion"')
        # con los filtros y el orden de ahora, también
        self.assertEqual(columnas(self.abre(f'{FIREWALL}&sort=-num_serie&page=1')),
                         ['nombre', 'fabricante', 'num_serie', 'perfil_de_acceso'])
        # las demás listas, como estaban
        self.assertIn('ubicacion', columnas(self.abre(f'{LISTA}?categoria_nombre=Switch')))
        self.assertIn('responsable', columnas(self.abre(LISTA)))
        # y las demás cuentas, también
        otra = self.usuario_con_grupo('Solo lectura')
        self.client.force_login(otra)
        self.assertIn('ubicacion', columnas(self.abre(FIREWALL)))
        # que eligen lo suyo (también «Solo lectura»: no cambia el inventario) sin tocar lo de los demás
        self.guarda('categoria_nombre=Firewall', 'estado')
        self.assertEqual(columnas(self.abre(FIREWALL)), ['nombre', 'estado'])
        self.client.force_login(self.admin)
        self.assertEqual(columnas(self.abre(FIREWALL)), ['nombre', 'fabricante', 'num_serie', 'perfil_de_acceso'])
        self.assertEqual(PreferenciaLista.objects.count(), 2)
        # «Restablecer»: las de la lista otra vez (las de la otra cuenta se quedan)
        self.guarda('categoria_nombre=Firewall', columnas_restablecer='1')
        self.assertIn('ubicacion', columnas(self.abre(FIREWALL)))
        self.assertEqual(list(PreferenciaLista.objects.values_list('usuario', flat=True)), [otra.pk])

    def test_el_nombre_siempre_y_solo_columnas_de_la_lista(self):
        self.guarda('categoria_nombre=Firewall', 'no_existe', 'estado', 'macs')
        self.assertEqual(columnas(self.abre(FIREWALL)), ['nombre', 'macs', 'estado'])
        guardadas = PreferenciaLista.objects.get().columnas
        self.assertNotIn('no_existe', guardadas)
        self.assertTrue(guardadas['nombre'])
        # en la de virtuales, no se guarda lo que no se ofrece
        self.guarda('tipo=virtual', 'modelo', 'host')
        self.assertEqual(columnas(self.abre(f'{LISTA}?tipo=virtual')), ['nombre', 'host'])
        self.assertNotIn('modelo', PreferenciaLista.objects.get(lista='maquinas.maquina:virtual').columnas)

    def test_la_lista_de_una_categoria_que_existe(self):
        """Sin mirar mayúsculas (como el menú); una que no existe no es otra lista (no se guardan listas inventadas)."""
        self.guarda('categoria_nombre=FIREWALL', 'estado')
        self.guarda('categoria_nombre=No existe', 'estado')
        self.guarda('categoria_nombre=Otra inventada&tipo=virtual', 'estado')
        self.assertEqual(sorted(PreferenciaLista.objects.values_list('lista', flat=True)),
                         ['maquinas.maquina', 'maquinas.maquina:categoria:firewall', 'maquinas.maquina:virtual'])
        self.assertEqual(columnas(self.abre(FIREWALL)), ['nombre', 'estado'])

    def test_una_columna_nueva_sale_como_diga_su_lista(self):
        from nucleo.models import CampoPersonalizado
        self.guarda('categoria_nombre=Firewall', 'estado')
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Rack', en_lista=True)
        self.assertEqual(columnas(self.abre(FIREWALL)), ['nombre', 'estado', 'extra_rack'])

    def test_con_htmx(self):
        # al marcar una casilla: vuelve a la dirección de la página (la de ahora, con sus filtros) y su tabla
        r = self.guarda('', 'estado', cabeceras={'HTTP_HX_REQUEST': 'true',
                                                 'HTTP_HX_CURRENT_URL': f'http://testserver{FIREWALL}&q=fw-col'})
        self.assertRedirects(r, f'{FIREWALL}&q=fw-col', fetch_redirect_response=False)
        self.assertEqual(PreferenciaLista.objects.get().lista, 'maquinas.maquina:categoria:firewall')
        # la tabla, sin volver a pintar el panel que la ha pedido (pisaría la casilla recién marcada)
        r = self.abre(f'{FIREWALL}&q=fw-col', HTTP_HX_REQUEST='true', HTTP_HX_TRIGGER='inv-columnas')
        self.assertTemplateUsed(r, 'nucleo/inc/tabla.html')
        self.assertNotContains(r, 'hx-swap-oob')
        self.assertEqual(columnas(r), ['nombre', 'estado'])
        # al filtrar (otra lista: la de virtuales), con las casillas de esa lista
        r = self.abre(f'{LISTA}?tipo=virtual', HTTP_HX_REQUEST='true')
        self.assertContains(r, 'id="inv-columnas-opciones" hx-swap-oob="innerHTML"')
        self.assertContains(r, 'id="inv-columna-usuario_admin"')
        self.assertNotContains(r, 'id="inv-columna-modelo"')

    def test_al_filtrar_las_casillas_solo_si_cambian(self):
        """Al filtrar (el formulario, sin HX-Trigger), las casillas van con la tabla solo si con los filtros nuevos el
        panel ofrece otra cosa que en la página desde la que se pide (HX-Current-URL): si no, una casilla marcada
        mientras llega la tabla se desmarcaría y su cambio, que sale detrás (hx-sync), se perdería."""
        def repinta(pagina, pedida, **cabeceras):
            r = self.abre(pedida, HTTP_HX_REQUEST='true', HTTP_HX_CURRENT_URL=f'http://testserver{pagina}',
                          **cabeceras)
            self.assertTemplateUsed(r, 'nucleo/inc/tabla.html')
            return 'hx-swap-oob' in r.content.decode()
        # «Buscar» o un filtro que no cambia la lista ni lo que se ofrece: sin las casillas
        self.assertFalse(repinta(FIREWALL, f'{FIREWALL}&q=fw-col'))
        self.assertFalse(repinta(f'{LISTA}?tipo=virtual', f'{LISTA}?tipo=virtual&q=vm'))
        self.assertFalse(repinta(f'{LISTA}?q=a', f'{LISTA}?q=ab&sede={self.d.sede.pk}'))
        # otra lista (físicas → virtuales, otra categoría) u otras columnas que se ofrecen (la fecha de baja, al pedir
        # las retiradas): con ellas
        self.assertTrue(repinta(f'{LISTA}?tipo=fisica', f'{LISTA}?tipo=virtual'))
        self.assertTrue(repinta(FIREWALL, f'{LISTA}?categoria_nombre=Switch'))
        self.assertTrue(repinta(LISTA, f'{LISTA}?estado=retirada'))
        # sin la página de la que viene (u otra), con ellas, como siempre; «Restablecer», con ellas; el panel, sin ellas
        self.assertTrue(self.abre(f'{FIREWALL}&q=fw', HTTP_HX_REQUEST='true').context['columnas']['oob'])
        self.assertTrue(repinta(reverse('maquinas:maquina_exportar'), f'{FIREWALL}&q=fw'))
        self.assertTrue(repinta(FIREWALL, FIREWALL, HTTP_HX_TRIGGER='inv-columnas-restablecer'))
        self.assertFalse(repinta(FIREWALL, FIREWALL, HTTP_HX_TRIGGER='inv-columnas'))

    def test_otra_web_no(self):
        r = self.guarda('categoria_nombre=Firewall', 'estado', cabeceras={
            'HTTP_HX_REQUEST': 'true', 'HTTP_HX_CURRENT_URL': 'https://otra-web.example.com/maquinas/?tipo=virtual'})
        self.assertRedirects(r, f'{LISTA}?categoria_nombre=Firewall', fetch_redirect_response=False)
        self.assertEqual(PreferenciaLista.objects.get().lista, 'maquinas.maquina:categoria:firewall')
        # una dirección de esta web cuya ruta el navegador lee como otra web («//otra-web...», «/\\otra-web...»)
        for mala in ('http://testserver//otra-web.example.com/maquinas/?a=1',
                     'http://testserver/\\otra-web.example.com/maquinas/?a=1',
                     'http://testserver/\t/otra-web.example.com/maquinas/?a=1'):
            with self.subTest(pagina=mala):
                r = self.guarda('categoria_nombre=Firewall', 'estado', cabeceras={
                    'HTTP_HX_REQUEST': 'true', 'HTTP_HX_CURRENT_URL': mala})
                self.assertRedirects(r, f'{LISTA}?categoria_nombre=Firewall', fetch_redirect_response=False)
        for malo in ('https://otra-web.example.com/', '//otra-web.example.com/', 'javascript:alert(1)',
                     '//testserver//otra-web.example.com/x', '/\\otra-web.example.com/x'):
            with self.subTest(volver=malo):
                r = self.guarda('', 'estado', columnas_volver=malo)
                self.assertRedirects(r, LISTA, fetch_redirect_response=False)

    def test_el_panel(self):
        r = self.abre(FIREWALL)
        panel = r.context['columnas']
        self.assertEqual(panel['tabla'], 'maquinas.maquina')
        self.assertEqual(panel['filtros'], 'categoria_nombre=Firewall')
        opciones = {o['nombre']: o for o in panel['opciones']}
        self.assertTrue(opciones['nombre']['obligatoria'] and opciones['nombre']['visible'])
        self.assertTrue(opciones['num_serie']['visible'])
        self.assertFalse(opciones['cluster']['visible'])
        self.assertEqual([o['nombre'] for o in panel['opciones']], r.context['table'].disponibles)
        self.assertContains(r, 'id="inv-columna-nombre" name="columna" value="nombre"')
        self.assertContains(r, 'id="inv-form-columnas"')
        self.assertFalse(panel['elegidas'])
        self.guarda('categoria_nombre=Firewall', 'estado')
        self.assertTrue(self.abre(FIREWALL).context['columnas']['elegidas'])


class LoQueNoSeVeNoSeLee(ConUnFirewall):
    def test_ni_sus_macs_ni_sus_relacionados(self):
        def consultas(url):
            with CaptureQueriesContext(connection) as capturadas:
                self.abre(url)
            return capturadas.captured_queries
        con = consultas(FIREWALL)
        self.assertEqual(sum('FROM "maquinas_mac"' in q['sql'] for q in con), 1)       # una, para toda la página
        self.assertIn('"maquinas_sistemaoperativo"', la_tabla(con))
        self.assertNotIn('"descubrimiento_perfilacceso"', la_tabla(con))
        self.guarda('categoria_nombre=Firewall', 'estado', 'perfil_de_acceso')
        sin = consultas(FIREWALL)
        self.assertEqual(sum('FROM "maquinas_mac"' in q['sql'] for q in sin), 0)
        for tabla in ('"maquinas_sistemaoperativo"', '"maquinas_modelo"', '"personas_contacto"', '"ubicaciones_sede"'):
            self.assertNotIn(tabla, la_tabla(sin))
        self.assertIn('"descubrimiento_perfilacceso"', la_tabla(sin))


class ConsultasConColumnas(ConsultasFijas):
    """Con todas las columnas a la vista o con pocas, las consultas no crecen con las filas."""

    def test_todas_y_pocas(self):
        listas = {'maquinas.maquina': LISTA, 'maquinas.maquina:fisica': f'{LISTA}?tipo=fisica',
                  'maquinas.maquina:categoria:sobremesa': f'{LISTA}?categoria_nombre=Sobremesa&sort=-nombre'}
        for lista in listas:
            tabla = self.abre(LISTA).context['table']
            PreferenciaLista.objects.create(usuario=self.admin, lista=lista,
                                            columnas=dict.fromkeys(tabla.base_columns, True))
        PreferenciaLista.objects.create(usuario=self.admin, lista='maquinas.maquina:virtual',
                                        columnas={'macs': True, 'responsable': False, 'estado': False})
        urls = [*listas.values(), f'{LISTA}?tipo=virtual', f'{LISTA}?estado=todas&exportar=csv',
                f'{LISTA}?tipo=fisica&exportar=xlsx']
        self.no_crecen(urls, lambda desde, cuantas: crea_maquinas(self.d, desde, cuantas))
        self.assertEqual(len(self.abre(LISTA).context['table'].columns.names()),
                         len(self.abre(LISTA).context['table'].disponibles))


class Exportar(ConUnFirewall):
    def test_la_plantilla_no_cambia_y_lo_que_ves_si(self):
        self.guarda('categoria_nombre=Firewall', 'macs', 'sistema_operativo', 'visto')
        # la de siempre: las columnas de su plantilla (para volver a importar), lo elija quien lo elija
        plantilla = csv_de(self.abre(f'{EXPORTAR}?categoria_nombre=Firewall&formato=csv'))
        self.assertIn('Nombre *', plantilla[0])
        self.assertIn('Responsable', plantilla[0])
        # lo que ves: esas columnas, con su texto (todas las MACs; el firmware con su versión)
        r = self.abre(f'{FIREWALL}&exportar=csv')
        self.assertEqual(r['Content-Type'], 'text/csv; charset=utf-8')
        self.assertTrue(r['Content-Disposition'].startswith('attachment; filename="maquinas_'))
        filas = csv_de(r)
        self.assertEqual(filas[0], ['Nombre', 'MAC', 'Sistema operativo / firmware', 'Visto por última vez'])
        self.assertEqual(filas[1], ['fw-columnas', '02:00:5E:00:53:01, 02:00:5E:00:53:02, 02:00:5E:00:53:03',
                                    'EjemploOS 7.4.11', ''])
        # con el filtro Fabricante (y los demás) y el orden de la lista, todas las páginas
        filas = csv_de(self.abre(f'{LISTA}?fabricante={self.d.dell.pk}&exportar=csv'))
        self.assertEqual(sorted(f[0] for f in filas[1:]), sorted(['esxi01', self.d.pc.nombre]))
        Maquina.objects.create(nombre='fw-columnas-2', categoria=self.d.categorias['Firewall'])
        filas = csv_de(self.abre(f'{FIREWALL}&q=fw-col&sort=-nombre&per_page=1&exportar=csv'))
        self.assertEqual([f[0] for f in filas[1:]], ['fw-columnas-2', 'fw-columnas'])
        # en Excel
        from openpyxl import load_workbook
        r = self.abre(f'{FIREWALL}&exportar=xlsx')
        hoja = load_workbook(io.BytesIO(r.content)).active
        self.assertEqual([c.value for c in hoja[1]], ['Nombre', 'MAC', 'Sistema operativo / firmware',
                                                       'Visto por última vez'])
        # las fechas, como fechas (sin «caduca pronto»), y la CPU, como número
        Maquina.objects.filter(pk=self.fw.pk).update(fecha_compra=date(2024, 1, 1), fin_garantia=date(2027, 1, 1),
                                                     cpu=Decimal('4'),
                                                     visto_por_ultima_vez=datetime(2026, 11, 30, 10, 0, tzinfo=UTC))
        self.guarda('categoria_nombre=Firewall', 'fecha_compra', 'fin_garantia', 'cpu', 'visto')
        hoja = load_workbook(io.BytesIO(self.abre(f'{FIREWALL}&q=fw-columnas&exportar=xlsx').content)).active
        fila = dict(zip([c.value for c in hoja[1]], [c.value for c in hoja[2]]))
        self.assertEqual(fila['Fecha de compra'], datetime(2024, 1, 1))
        self.assertEqual(fila['Garantía'], datetime(2027, 1, 1))
        self.assertEqual(fila['CPU'], 4)
        self.assertIsInstance(fila['Visto por última vez'], datetime)
        filas = csv_de(self.abre(f'{FIREWALL}&q=fw-columnas&exportar=csv'))
        fila = dict(zip(filas[0], filas[1]))
        self.assertEqual((fila['Fecha de compra'], fila['Garantía'], fila['CPU']), ('01/01/2024', '01/01/2027', '4'))
        # el botón, en la línea de los filtros
        r = self.abre(FIREWALL)
        self.assertContains(r, 'data-inv-exportar-como="exportar"')
        self.assertEqual(r.context['url_exportar_vistas'], f'{LISTA}?categoria_nombre=Firewall&')

    def test_sin_formulas_en_la_cabecera(self):
        # la cabecera de un campo personalizado es su nombre: con un apóstrofo delante si Excel lo tomaría por una
        # fórmula, como las celdas
        from nucleo.models import CampoPersonalizado
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='=HYPERLINK("http://ejemplo.example")',
                                          en_lista=True)
        filas = csv_de(self.abre(f'{FIREWALL}&exportar=csv'))
        self.assertEqual(filas[0][-1], '\'=HYPERLINK("http://ejemplo.example")')

    def test_como_mucho_las_primeras_del_tope(self):
        # con más filas de las que caben, se leen las del tope y una más (para saber que hay más), no todas: las
        # primeras en el orden de la lista, y el fichero lo dice en su primera fila
        for i in range(4):
            Maquina.objects.create(nombre=f'fw-tope-{i}', categoria=self.d.categorias['Firewall'])
        from openpyxl import load_workbook
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 2):
            with filas_leidas('maquinas_maquina') as leidas:
                filas = csv_de(self.abre(f'{FIREWALL}&sort=-nombre&exportar=csv'))
            self.assertLessEqual(leidas['maquinas_maquina'], 3)
            self.assertEqual(filas[0], [descargas.AVISO_TOPE_LISTA])
            self.assertEqual(filas[1][0], 'Nombre')
            self.assertEqual([f[0] for f in filas[2:]], ['fw-tope-3', 'fw-tope-2'])
            hoja = load_workbook(io.BytesIO(self.abre(f'{FIREWALL}&sort=nombre&exportar=xlsx').content)).active
            self.assertEqual([[c.value for c in fila][0] for fila in hoja.iter_rows()],
                             [descargas.AVISO_TOPE_LISTA, 'Nombre', 'fw-columnas', 'fw-tope-0'])
        # si caben todas, todas y sin aviso
        with mock.patch.object(descargas, 'TOPE_DESCARGAS', 5):
            filas = csv_de(self.abre(f'{FIREWALL}&sort=nombre&exportar=csv'))
        self.assertEqual([f[0] for f in filas], ['Nombre', 'fw-columnas', *(f'fw-tope-{i}' for i in range(4))])

    def test_lo_que_pide_cada_funcion_no_se_mira_en_cada_celda(self):
        # cada celda sale de una función (render_…, value_…, las de las columnas): lo que pide cada una se mira una
        # vez (nucleo/tablas.py), no en cada celda; con todas las columnas, las veces no crecen con las filas
        self.guarda('estado=todas', *TABLAS['maquinas.maquina'].base_columns)
        url = f'{LISTA}?estado=todas&exportar=csv'

        def miradas():
            with mock.patch.object(inspect, 'signature', wraps=inspect.signature) as mirada:
                filas = csv_de(self.abre(url))
            return mirada.call_count, len(filas)
        crea_maquinas(self.d, 0, 3)
        antes, filas_antes = miradas()
        crea_maquinas(self.d, 3, 6)
        despues, filas_despues = miradas()
        self.assertEqual(filas_despues, filas_antes + 12)
        self.assertLessEqual(despues, antes)


class InventarioDeFirmware(PruebaWeb):
    """En cada lista de «Comunicaciones y seguridad», «Exportar → Lo que ves» con las columnas por defecto es el
    inventario de firmware, en un clic: el nombre, la IP, todas sus MACs, el fabricante, el modelo (sin repetir el
    fabricante), el nº de serie, la versión exacta del firmware, la ubicación y cuándo se vio. Equipos inventados
    (192.0.2.0/24, MACs 02:...)."""
    CATEGORIAS = ('Firewall', 'Switch', 'Router', 'Punto de acceso wifi', 'WAF')
    COLUMNAS = ['nombre', 'ip_principal', 'macs', 'fabricante', 'modelo', 'num_serie', 'sistema_operativo',
                'ubicacion', 'visto']
    CABECERAS = ['Nombre', 'IP principal', 'MAC', 'Fabricante', 'Modelo', 'Nº de serie', 'Sistema operativo / firmware',
                 'Ubicación', 'Visto por última vez']

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Segmento.objects.create(red=ipaddress.ip_network('192.0.2.0/24'), descripcion='Gestión de equipos de red')
        marca = Fabricante.objects.create(nombre='Ejemplo Redes')
        cls.equipos = {}
        for i, categoria in enumerate(cls.CATEGORIAS, start=1):
            equipo = Maquina.objects.create(
                nombre=f'red-ejemplo-{i}', categoria=CategoriaMaquina.objects.get(nombre=categoria),
                modelo=Modelo.objects.create(fabricante=marca, nombre=f'EJ-{i}00'), num_serie=f'EJ-SERIE-{i:04d}',
                sistema_operativo=SistemaOperativo.objects.create(nombre=f'EjemploOS 7.{i}.11', familia='firmware',
                                                                  version=f'7.{i}.11'),
                ubicacion=cls.d.cpd, visto_por_ultima_vez=datetime(2026, 11, 30, 10, i, tzinfo=UTC))
            for j in (1, 2):
                MAC.objects.create(direccion=f'02:00:5e:00:5{i}:0{j}', maquina=equipo)
            equipo.ip_principal = DireccionIP.objects.create(direccion=ipaddress.ip_interface(f'192.0.2.{i}/24'),
                                                             maquina=equipo)
            equipo.save()
            cls.equipos[categoria] = equipo
        # uno sin nada más que su nombre: sus celdas, vacías
        Maquina.objects.create(nombre='red-ejemplo-vacio', categoria=CategoriaMaquina.objects.get(nombre='Firewall'))

    def test_en_cada_lista_de_red(self):
        from openpyxl import load_workbook
        for i, categoria in enumerate(self.CATEGORIAS, start=1):
            with self.subTest(categoria=categoria):
                url = f'{LISTA}?{urlencode({"categoria_nombre": categoria})}'
                self.assertEqual(columnas(self.abre(url)), self.COLUMNAS)
                hoja = load_workbook(io.BytesIO(self.abre(f'{url}&exportar=xlsx').content)).active
                filas = [[c.value for c in fila] for fila in hoja.iter_rows()]
                self.assertEqual(filas[0], self.CABECERAS)
                fila = next(f for f in filas[1:] if f[0] == f'red-ejemplo-{i}')
                # cada columna, tan ancha como lo que lleva (el nombre, sus dos MACs)
                self.assertGreater(hoja.column_dimensions['A'].width, len(fila[0]))
                self.assertGreater(hoja.column_dimensions['C'].width, len(fila[2]))
                self.assertEqual(fila[:8], [f'red-ejemplo-{i}', f'192.0.2.{i}',
                                            f'02:00:5E:00:5{i}:01, 02:00:5E:00:5{i}:02', 'Ejemplo Redes',
                                            f'EJ-{i}00', f'EJ-SERIE-{i:04d}', f'EjemploOS 7.{i}.11',
                                            self.d.cpd.texto_completo()])
                self.assertIsInstance(fila[8], datetime)
                # en CSV, lo mismo (la fecha, como se escribe)
                cabeceras, *resto = csv_de(self.abre(f'{url}&exportar=csv'))
                self.assertEqual(cabeceras, self.CABECERAS)
                self.assertEqual(next(f for f in resto if f[0] == f'red-ejemplo-{i}')[:8], fila[:8])
        filas = csv_de(self.abre(f'{FIREWALL}&exportar=csv'))
        self.assertEqual(next(f for f in filas if f[0] == 'red-ejemplo-vacio'), ['red-ejemplo-vacio', *[''] * 8])

    def test_el_modelo_sin_repetir_el_fabricante(self):
        # (la tabla sola, como la pide htmx: el desplegable Modelo de los filtros sí lo lleva delante)
        r = self.abre(FIREWALL, HTTP_HX_REQUEST='true')
        self.assertContains(r, '>EJ-100</a>')
        self.assertNotContains(r, 'Ejemplo Redes EJ-100')
        # sin la columna Fabricante, el modelo lo lleva delante (en la página y al exportar)
        self.guarda_en_firewall('modelo', 'num_serie')
        self.assertContains(self.abre(FIREWALL, HTTP_HX_REQUEST='true'), '>Ejemplo Redes EJ-100</a>')
        filas = csv_de(self.abre(f'{FIREWALL}&exportar=csv'))
        self.assertEqual(filas[0], ['Nombre', 'Modelo', 'Nº de serie'])
        self.assertIn(['red-ejemplo-1', 'Ejemplo Redes EJ-100', 'EJ-SERIE-0001'], filas)

    def guarda_en_firewall(self, *marcadas):
        self.client.post(GUARDAR, {'columnas_tabla': 'maquinas.maquina', 'columnas_volver': LISTA,
                                   'filtros': 'categoria_nombre=Firewall', 'columna': list(marcadas)})

    def test_sin_los_campos_de_otras_categorias(self):
        """Los campos personalizados con «Columna en la lista» de otra categoría (uno de los sobremesas) no salen en
        la de firewalls, ni en «Lo que ves», ni se ofrecen en «Columnas»: los generales y los suyos, sí (detrás)."""
        from nucleo.models import CampoPersonalizado
        campos = {nombre: CampoPersonalizado.objects.create(
            tabla='maquinas.Maquina', nombre=nombre, en_lista=True,
            categoria=CategoriaMaquina.objects.get(nombre=categoria) if categoria else None).nombre_campo
            for nombre, categoria in (('Puesto (prueba)', 'Sobremesa'), ('Rack (prueba)', None),
                                      ('Consola (prueba)', 'Firewall'))}
        sobremesa, rack, consola = campos.values()
        r = self.abre(FIREWALL)
        self.assertEqual(columnas(r), [*self.COLUMNAS, rack, consola])
        self.assertNotIn(sobremesa, r.context['table'].disponibles)
        self.assertNotContains(r, 'Puesto (prueba)')
        self.assertEqual(csv_de(self.abre(f'{FIREWALL}&exportar=csv'))[0],
                         [*self.CABECERAS, 'Rack (prueba)', 'Consola (prueba)'])
        # en la de sobremesas, el suyo y el general; en la de un switch, solo el general
        url = f'{LISTA}?{urlencode({"categoria_nombre": "Sobremesa"})}'
        self.assertEqual([c for c in columnas(self.abre(url)) if c.startswith('extra_')], [sobremesa, rack])
        url = f'{LISTA}?{urlencode({"categoria_nombre": "switch"})}'
        self.assertEqual(columnas(self.abre(url)), [*self.COLUMNAS, rack])
        # en la de todas las máquinas (también con el filtro Categoría o Tipo), todos
        for url in (LISTA, f'{LISTA}?categoria={CategoriaMaquina.objects.get(nombre="Firewall").pk}',
                    f'{LISTA}?tipo_categoria=red'):
            with self.subTest(url=url):
                self.assertEqual([c for c in columnas(self.abre(url)) if c.startswith('extra_')],
                                 [sobremesa, rack, consola])


class Usuarios(PruebaWeb):
    def test_lo_de_una_cuenta_se_va_con_ella(self):
        otra = get_user_model().objects.create_user('pasajera', '', None)
        PreferenciaLista.objects.create(usuario=otra, lista='maquinas.maquina', columnas={'estado': False})
        otra.delete()
        self.assertFalse(PreferenciaLista.objects.exists())
