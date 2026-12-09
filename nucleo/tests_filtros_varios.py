"""
Los filtros de opciones de las listas, de varias a la vez (nucleo.filtros: a_varios y DesplegableVarios):
- un botón que dice lo marcado (sin nada, lo de su filtro: «Todos», «Sin las retiradas»...; una, esa; más, «la primera
  y N más») y abre una casilla por opción, sin cerrarse al marcar; con muchas opciones, una caja para buscar entre
  ellas, que no es un filtro;
- salen las filas con cualquiera de las marcadas, también «Sin …» con las demás, y con los filtros que tienen su propio
  método (el Estado, la Sede...);
- los de dos opciones, los de sí o no y los de UNA_SOLA se quedan de una (marcar las dos es no filtrar);
- «Añadir», la opción del menú y lo que fija «Importar» usan un filtro solo con una opción marcada;
- un enlace de antes con el filtro vacío («?estado=») vale como sin él, y una opción que no hay sale arriba, con su X.
Todo inventado.
"""
import re
from urllib.parse import urlencode

import django_filters as df
from django import forms
from django.db.models import Q
from django.http import QueryDict
from django.test import RequestFactory
from django.urls import reverse

from importacion.paginas import filtros_fijos
from importacion.plantillas import por_clave
from maquinas.models import MAC, CategoriaMaquina, EstadoMaquina, Maquina, Modelo
from maquinas.tablas import MaquinaTabla
from prestamos.filtros import LineaMovilFiltro

from .ficha import url_de
from .filtros import MIN_OPCIONES_BUSCAR, DesplegableVarios, _repite_filas, a_varios, resumen
from .menu import _encaje
from .models import Ajustes
from .pruebas import PruebaWeb
from .rutas import FILTROS

LISTA = reverse('maquinas:maquina_lista')


def nombres(r):
    return {m.nombre for m in r.context['table'].data}


def casillas(r, nombre):
    """[(valor, texto, marcada)] de las casillas de un filtro, en su orden."""
    html = str(r.context['filter'].form[nombre])
    patron = rf'<input type="checkbox" class="form-check-input" name="{nombre}" value="([^"]*)"([^>]*)><span>([^<]*)</span>'
    return [(valor, texto, ' checked' in resto) for valor, resto, texto in re.findall(patron, html)]


def lo_que_dice(html, nombre):
    """Lo que dice el botón de un filtro: lo marcado."""
    return re.search(rf'<span class="inv-varios-texto" id="id_{nombre}-marcadas">([^<]*)</span>', html).group(1)


def nombres_de(*condiciones):
    """Las máquinas no retiradas que cumplen alguna de las condiciones, por su nombre."""
    q = Q()
    for c in condiciones:
        q |= c
    return set(Maquina.objects.exclude(Maquina.RETIRADOS).filter(q).values_list('nombre', flat=True))


class ElDesplegable(PruebaWeb):
    def test_un_boton_con_una_casilla_por_opcion(self):
        r = self.abre(LISTA)
        html = r.content.decode()
        # la etiqueta del filtro es la del botón, que abre las casillas sin cerrarse al marcar
        self.assertIn('<label for="id_estado">Estado</label>', html)
        boton = re.search(r'<button type="button"[^>]*id="id_estado"[^>]*>', html).group(0)
        self.assertIn('class="inv-varios-boton form-select"', boton)
        self.assertIn('data-bs-toggle="dropdown"', boton)
        self.assertIn('data-bs-auto-close="outside"', boton)
        # lo marcado, como su descripción (el lector de pantalla dice «Estado» y lo marcado)
        self.assertIn('aria-describedby="id_estado-marcadas"', boton)
        self.assertEqual(lo_que_dice(html, 'estado'), 'Sin las retiradas')
        self.assertEqual(casillas(r, 'estado'), [('activa', 'Activa', False), ('apagada', 'Apagada', False),
                                                 ('averiada', 'Averiada', False), ('retirada', 'Retirada', False),
                                                 ('todas', 'Todas', False)])
        # detrás, invisible, el texto más largo: el botón no cambia de ancho al marcar
        self.assertIn('<span class="inv-varios-ancho" aria-hidden="true">Sin las retiradas</span>', html)
        # ya no es un <select> (que mandaba el valor vacío), y sin código en la página (Content-Security-Policy)
        self.assertNotIn('<select name="estado"', html)
        self.assertNotRegex(str(r.context['filter'].form['estado']), r'\son[a-z]+=|<script|style=')

    def test_el_boton_dice_lo_marcado(self):
        self.assertEqual(lo_que_dice(self.abre(f'{LISTA}?estado=apagada').content.decode(), 'estado'), 'Apagada')
        r = self.abre(f'{LISTA}?estado=apagada&estado=averiada&estado=retirada')
        self.assertEqual(lo_que_dice(r.content.decode(), 'estado'), 'Apagada y 2 más')
        self.assertEqual([v for v, _, marcada in casillas(r, 'estado') if marcada], ['apagada', 'averiada', 'retirada'])
        self.assertEqual(resumen([], 'Todos'), 'Todos')
        self.assertEqual(resumen(['Servidor'], 'Todos'), 'Servidor')
        self.assertEqual(resumen(['Servidor', 'VDI'], 'Todos'), 'Servidor y 1 más')

    def test_con_muchas_opciones_una_caja_para_buscar(self):
        for i in range(MIN_OPCIONES_BUSCAR + 1):
            CategoriaMaquina.objects.create(nombre=f'Categoría inventada {i}', tipo='usuario')
        r = self.abre(LISTA)
        for nombre in ('estado', 'categoria'):
            with self.subTest(nombre):
                muchas = len(casillas(r, nombre)) > MIN_OPCIONES_BUSCAR
                self.assertEqual('data-inv-varios-buscar' in str(r.context['filter'].form[nombre]), muchas)
                self.assertEqual(muchas, nombre == 'categoria')
        # no es del formulario (form= de uno que no hay) ni tiene nombre: ni filtra ni va en la dirección
        caja = re.search(r'<input type="search"[^>]*data-inv-varios-buscar>',
                         str(r.context['filter'].form['categoria'])).group(0)
        self.assertIn('form="inv-sin-formulario"', caja)
        self.assertNotIn('name=', caja)

    def test_los_de_dos_opciones_y_los_de_si_o_no_se_quedan_de_una(self):
        campos = self.abre(LISTA).context['filter'].form.fields
        for nombre in ('tipo', 'sin_ip', 'sin_responsable'):
            with self.subTest(nombre):
                self.assertIsInstance(campos[nombre].widget, forms.Select)
                self.assertNotIsInstance(campos[nombre].widget, DesplegableVarios)
        for nombre in ('estado', 'categoria', 'modelo', 'sede', 'etiquetas'):
            with self.subTest(nombre):
                self.assertIsInstance(campos[nombre].widget, DesplegableVarios)
        # la Permanencia de las líneas móviles tiene una sola opción (UNA_SOLA)
        campo = LineaMovilFiltro(QueryDict()).form.fields['situacion']
        self.assertNotIsInstance(campo.widget, DesplegableVarios)

    def test_por_una_relacion_de_muchos_sin_filas_repetidas(self):
        """Con dos opciones marcadas, una fila que tiene las dos (dos MACs) saldría dos veces: esos van con distinct."""
        self.assertTrue(_repite_filas(Maquina, 'macs'))
        self.assertTrue(_repite_filas(Maquina, 'etiquetas'))
        self.assertFalse(_repite_filas(Maquina, 'modelo__fabricante'))
        self.assertFalse(_repite_filas(Maquina, 'estado'))
        self.assertFalse(_repite_filas(Maquina, 'no_existe'))
        self.assertTrue(a_varios(df.ModelChoiceFilter(field_name='macs', queryset=MAC.objects.all()), Maquina).distinct)
        self.assertFalse(a_varios(df.ModelChoiceFilter(field_name='modelo', queryset=Modelo.objects.all()),
                                  Maquina).distinct)


class Filtrar(PruebaWeb):
    def test_las_de_cualquiera_de_las_marcadas(self):
        servidor, sobremesa = self.d.categorias['Servidor'], self.d.categorias['Sobremesa']
        esperadas = nombres_de(Q(categoria=servidor), Q(categoria=sobremesa))
        self.assertTrue({'srv-web', 'OFICINAPC042'} <= esperadas)
        self.assertEqual(nombres(self.abre(f'{LISTA}?categoria={servidor.pk}&categoria={sobremesa.pk}')), esperadas)
        self.assertEqual(nombres(self.abre(f'{LISTA}?categoria={servidor.pk}')), nombres_de(Q(categoria=servidor)))

    def test_sin_modelo_con_los_demas(self):
        modelo = self.d.modelo_pc
        r = self.abre(f'{LISTA}?modelo={modelo.pk}&modelo=null')
        esperadas = nombres_de(Q(modelo=modelo), Q(modelo__isnull=True))
        self.assertTrue({'esxi01', 'OFICINAPC042', 'srv-web'} <= esperadas)
        self.assertEqual(nombres(r), esperadas)
        self.assertEqual(lo_que_dice(r.content.decode(), 'modelo'), 'Sin modelo y 1 más')

    def test_el_estado_con_varios_y_con_todas(self):
        sobremesa = self.d.categorias['Sobremesa']
        Maquina.objects.create(nombre='pc-retirado', categoria=sobremesa, estado=EstadoMaquina.RETIRADA)
        Maquina.objects.create(nombre='pc-averiado', categoria=sobremesa, estado=EstadoMaquina.AVERIADA)
        self.assertEqual(nombres(self.abre(f'{LISTA}?estado=retirada&estado=averiada')), {'pc-retirado', 'pc-averiado'})
        self.assertEqual(nombres(self.abre(f'{LISTA}?estado=averiada&estado=todas')),
                         set(Maquina.objects.values_list('nombre', flat=True)))
        self.assertNotIn('pc-retirado', nombres(self.abre(LISTA)))
        # la fecha de baja, como columna, con Retirada o Todas entre las marcadas
        self.assertIn('fecha_baja', MaquinaTabla.no_aplican(QueryDict('estado=activa&estado=averiada')))
        self.assertNotIn('fecha_baja', MaquinaTabla.no_aplican(QueryDict('estado=activa&estado=retirada')))
        self.assertNotIn('fecha_baja', MaquinaTabla.no_aplican(QueryDict('estado=todas')))

    def test_la_sede_sin_marcar_no_filtra(self):
        """La Sede tiene su método (la sede calculada): sin nada marcado no se llama. Django da entonces una consulta
        vacía, que django-filter no tiene por «nada»: la lista salía sin ninguna."""
        self.assertEqual(nombres(self.abre(LISTA)), nombres_de(Q()))
        self.assertEqual(nombres(self.abre(f'{LISTA}?sede={self.d.sede.pk}')),
                         {m.nombre for m in Maquina.objects.con_sede().exclude(Maquina.RETIRADOS)
                          .filter(sede_calculada=self.d.sede.pk)})

    def test_un_enlace_de_antes_con_el_filtro_vacio(self):
        todas = nombres(self.abre(LISTA))
        for consulta in ('estado=', 'categoria=', 'modelo=', 'estado=&categoria=&sede='):
            with self.subTest(consulta):
                r = self.abre(f'{LISTA}?{consulta}')
                self.assertEqual(r.context['filter'].form.errors, {})
                self.assertEqual(nombres(r), todas)

    def test_una_opcion_que_no_hay(self):
        servidor = self.d.categorias['Servidor'].pk
        r = self.abre(f'{LISTA}?categoria=999999&categoria={servidor}')
        self.assertEqual(nombres(r), set())
        self.assertIn(f'Categoría: 999999, {servidor} (no existe)', [c['texto'] for c in r.context['filter'].chips()])
        r = self.abre(f'{LISTA}?categoria=abc')
        self.assertIn('Categoría: abc (no existe)', [c['texto'] for c in r.context['filter'].chips()])


class ConUnaSola(PruebaWeb):
    def test_anadir_lleva_el_filtro_con_una_opcion(self):
        servidor, sobremesa = self.d.categorias['Servidor'].pk, self.d.categorias['Sobremesa'].pk
        self.assertTrue(self.abre(f'{LISTA}?categoria={servidor}').context['url_nuevo'].endswith(f'?categoria={servidor}'))
        url = self.abre(f'{LISTA}?categoria={servidor}&categoria={sobremesa}').context['url_nuevo']
        self.assertNotIn('categoria=', url)
        # la misma dos veces es una
        self.assertTrue(self.abre(f'{LISTA}?categoria={servidor}&categoria={servidor}').context['url_nuevo']
                        .endswith(f'?categoria={servidor}'))

    def test_lo_que_fija_importar(self):
        plantilla = por_clave('maquinas')
        servidor, sobremesa = self.d.categorias['Servidor'].pk, self.d.categorias['Sobremesa'].pk
        self.assertEqual(filtros_fijos(plantilla, QueryDict(f'categoria={servidor}')), {'categoria': str(servidor)})
        self.assertEqual(filtros_fijos(plantilla, QueryDict(f'categoria={servidor}&categoria={sobremesa}')), {})

    def test_la_opcion_del_menu(self):
        peticiones = RequestFactory()
        una = peticiones.get(LISTA, {'tipo_categoria': 'red'})
        dos = peticiones.get(LISTA, {'tipo_categoria': ['red', 'servidor']})
        self.assertEqual(_encaje(LISTA, [('tipo_categoria', 'red')], una), 1)
        self.assertEqual(_encaje(LISTA, [('tipo_categoria', 'red')], dos), -1)


class TodasLasListas(PruebaWeb):
    def test_con_dos_opciones_marcadas_en_cada_filtro(self):
        """Cada filtro de varias opciones de cada lista, con las dos primeras de su desplegable marcadas, filtra sin
        errores: un método que esperara un valor suelto fallaría aquí."""
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})     # también la de los VRF (sin él, no hay)
        probados = 0
        for modelo in FILTROS:
            url = url_de(modelo, 'lista')
            if url is None:
                continue
            campos = self.abre(url).context['filter'].form.fields
            for nombre, campo in campos.items():
                if not isinstance(campo.widget, DesplegableVarios):
                    continue
                marcadas = [str(valor) for valor, _ in list(campo.choices)[:2]]
                if not marcadas:
                    continue
                with self.subTest(lista=url, filtro=nombre, marcadas=marcadas):
                    r = self.abre(f'{url}?{urlencode([(nombre, v) for v in marcadas])}')
                    self.assertEqual(r.context['filter'].form.errors, {})
                    self.assertEqual([v for v, _, marcada in casillas(r, nombre) if marcada], marcadas)
                    probados += 1
        self.assertGreater(probados, 40)
