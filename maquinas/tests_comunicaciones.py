"""
El tipo de categoría «Comunicaciones y seguridad» (red) y su sección del menú:
- la migración 0017, desde 0016 con categorías como las dejaba la web: pasan solo las de red que seguían en
  Dispositivo (sin mirar mayúsculas ni tildes), se crea la WAF si no hay, queda en el historial, y hacia atrás vuelven
  todas a Dispositivo; otra vez hacia delante, lo mismo;
- el menú, con la sección y sus categorías junto a Dispositivos; la lista y el filtro de las máquinas, y el
  formulario;
- un switch de la sección nueva sigue siendo un equipo de red (sus enlaces, el SNMP, el diagrama), y también una
  categoría nueva de ese tipo, aunque no lleve icono de red;
- el Excel: la columna Tipo de la plantilla de las categorías lee y escribe «Comunicaciones y seguridad», y un Excel
  de antes con «Dispositivo» en una de red (en la plantilla o en importa_global) no la devuelve a Dispositivos.
Todo inventado.
"""
import io
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from conexiones.equipos import categorias_de_red, de_red, es_de_red
from conexiones.models import Enlace, PuertoRed
from escaner.snmp.aplica import es_para_apuntar
from importacion.excel import listas
from importacion.plantillas import por_clave
from importacion.tests import excel_con
from importacion.tests_cambios import Cambios
from nucleo.ficha import url_de
from nucleo.historial import eventos
from nucleo.menu import secciones
from nucleo.pruebas import PruebaWeb

from .models import SECCIONES, CategoriaMaquina, Maquina, TipoCategoria
from .pruebas import DesdeLaMigracion

DE_RED = ['Firewall', 'Punto de acceso wifi', 'Router', 'Switch', 'WAF']
PLANTILLA = 'categorias-de-maquina'
CABECERA = 'Categoría *;Tipo *;Se presta\r\n'


class LaMigracion(DesdeLaMigracion):
    """0017: desde 0016 (el tipo, de usuario, servidor o dispositivo), con lo que dejaba escribir la web."""
    ANTES = ('maquinas', '0016_virtuales_perfiles_y_etiquetas')

    def tipos(self):
        return dict(CategoriaMaquina.objects.values_list('pk', 'tipo'))

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Cat, Maq = antes.get_model('maquinas', 'CategoriaMaquina'), antes.get_model('maquinas', 'Maquina')
        # como en una instalación de antes: sin la WAF, todas las de red en Dispositivo
        Cat.objects.filter(nombre='WAF').delete()
        self.assertEqual(set(Cat.objects.values_list('tipo', flat=True)), {'usuario', 'servidor', 'dispositivo'})
        cat = {c.nombre: c for c in Cat.objects.all()}
        # con otras mayúsculas, tildes y espacios a los lados, también pasan
        Cat.objects.filter(pk=cat['Switch'].pk).update(nombre='Swítch')
        Cat.objects.filter(pk=cat['Punto de acceso wifi'].pk).update(nombre=' Punto de Acceso WiFi ')
        # el Firewall que alguien puso en Servidores se queda ahí; las demás, también donde estaban
        Cat.objects.filter(pk=cat['Firewall'].pk).update(tipo='servidor')
        vpn = Cat.objects.create(nombre='VPN', tipo='dispositivo', icono_propio='ti-lock-access', se_presta=False)
        laboratorio = Cat.objects.create(nombre='Switch de laboratorio', tipo='dispositivo', se_presta=True)
        sw = Maq.objects.create(nombre='sw-planta1', tipo='fisica', categoria_id=cat['Switch'].pk)
        imp = Maq.objects.create(nombre='imp-planta1', tipo='fisica', categoria_id=cat['Impresora'].pk)
        antes_de_migrar = dict(Cat.objects.values_list('pk', 'tipo'))
        n_maquinas = Maq.objects.count()

        _, salida = self.migra()
        tipos = self.tipos()
        movidas = {cat[n].pk for n in ('Switch', 'Router', 'Punto de acceso wifi')}
        self.assertEqual({pk for pk, tipo in tipos.items() if tipo == 'red'} - movidas,
                         {CategoriaMaquina.objects.get(nombre='WAF').pk})
        # solo esas: lo demás, como estaba
        self.assertEqual({pk: t for pk, t in tipos.items() if pk in antes_de_migrar and pk not in movidas},
                         {pk: t for pk, t in antes_de_migrar.items() if pk not in movidas})
        self.assertEqual((tipos[cat['Firewall'].pk], tipos[vpn.pk], tipos[laboratorio.pk], tipos[cat['Impresora'].pk]),
                         ('servidor', 'dispositivo', 'dispositivo', 'dispositivo'))
        self.assertIn('Categorías que pasan a «Comunicaciones y seguridad» (3):', salida.getvalue())
        for nombre in ('Swítch', 'Router', 'Punto de Acceso WiFi'):
            self.assertIn(nombre, salida.getvalue())
        # la WAF, nueva, en el tipo nuevo, con su icono; y «Se presta», el de su tipo
        waf = CategoriaMaquina.objects.get(nombre='WAF')
        self.assertEqual((waf.tipo, waf.icono_propio, waf.se_presta, waf.descripcion),
                         ('red', 'ti-shield-check', False, 'Cortafuegos de aplicaciones web.'))
        self.assertIn('Categoría creada: WAF (Comunicaciones y seguridad)', salida.getvalue())
        # nada más cambia: ni los nombres, ni «Se presta», ni las máquinas, que siguen en su categoría
        self.assertEqual(CategoriaMaquina.objects.get(pk=cat['Switch'].pk).nombre, 'Swítch')
        self.assertIs(CategoriaMaquina.objects.get(pk=laboratorio.pk).se_presta, True)
        self.assertEqual(Maquina.objects.count(), n_maquinas)
        sw, imp = Maquina.objects.get(pk=sw.pk), Maquina.objects.get(pk=imp.pk)
        self.assertEqual((sw.categoria_id, sw.tipo_categoria, imp.tipo_categoria), (cat['Switch'].pk, 'red', 'dispositivo'))
        # el switch sigue siendo de red (y la VPN, en Dispositivos, por su icono); la impresora, no
        self.assertEqual((es_de_red(sw), es_de_red(imp), CategoriaMaquina.objects.get(pk=vpn.pk).es_de_red),
                         (True, False, True))
        # el cambio, en su historial, de la mano de «Migración»
        cambio = eventos(CategoriaMaquina.objects.get(pk=cat['Switch'].pk))[0]
        self.assertEqual((cambio['quien'], cambio['accion']), ('Migración', 'Cambio'))
        self.assertIn(('Tipo', 'Dispositivo', 'Comunicaciones y seguridad'), cambio['cambios'])

        # hacia atrás: todas las de red, también las creadas después, vuelven a Dispositivo; la WAF se queda
        balanceador = CategoriaMaquina.objects.create(nombre='Balanceador', tipo='red')
        _, salida = self.migra(self.ANTES)
        self.assertIn('Categorías que vuelven a «Dispositivos» (5)', salida.getvalue())
        tipos = self.tipos()
        self.assertEqual({tipos[pk] for pk in (*movidas, waf.pk, balanceador.pk)}, {'dispositivo'})
        self.assertEqual({pk: t for pk, t in tipos.items() if pk in antes_de_migrar}, antes_de_migrar)
        self.assertNotIn('red', tipos.values())

        # y otra vez: las mismas (la WAF ya está, y pasa con ellas; el balanceador no se llama como ninguna)
        _, salida = self.migra()
        self.assertNotIn('Categoría creada', salida.getvalue())
        self.assertIn('Categorías que pasan a «Comunicaciones y seguridad» (4)', salida.getvalue())
        tipos = self.tipos()
        self.assertEqual({pk for pk, tipo in tipos.items() if tipo == 'red'}, {*movidas, waf.pk})
        self.assertEqual(tipos[balanceador.pk], 'dispositivo')
        self.assertEqual(CategoriaMaquina.objects.filter(nombre__iexact='waf').count(), 1)

    def test_la_waf_solo_si_no_hay_ninguna_que_se_llame_asi(self):
        antes, _ = self.migra(self.ANTES)
        Cat = antes.get_model('maquinas', 'CategoriaMaquina')
        Cat.objects.filter(nombre='WAF').delete()
        propia = Cat.objects.create(nombre='waf', tipo='servidor', comentarios='La nuestra', se_presta=False)
        _, salida = self.migra()
        waf, = CategoriaMaquina.objects.filter(nombre__iexact='waf')
        self.assertEqual((waf.pk, waf.tipo, waf.comentarios), (propia.pk, 'servidor', 'La nuestra'))
        self.assertNotIn('Categoría creada', salida.getvalue())


class SeccionDelMenu(PruebaWeb):
    def setUp(self):
        super().setUp()
        cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.switch = Maquina.objects.create(nombre='sw-core', categoria=cat['Switch'], sede=self.d.sede)
        self.router = Maquina.objects.create(nombre='rt-sede', categoria=cat['Router'])
        self.impresora = Maquina.objects.create(nombre='imp-planta1', categoria=cat['Impresora'])

    def test_lo_trae_la_instalacion(self):
        self.assertEqual(sorted(CategoriaMaquina.objects.filter(tipo='red').values_list('nombre', flat=True)), DE_RED)
        self.assertEqual((TipoCategoria.RED.value, TipoCategoria.RED.label), ('red', 'Comunicaciones y seguridad'))
        self.assertEqual(list(SECCIONES), ['usuario', 'servidor', 'red', 'dispositivo'])
        self.assertIs(CategoriaMaquina.se_presta_de('red'), False)
        self.assertIs(CategoriaMaquina.objects.create(nombre='Balanceador', tipo='red').se_presta, False)

    def test_el_menu(self):
        r = self.abre('/')
        menu = {s['titulo']: [e['texto'] for e in s['entradas']] for s in r.context['menu']}
        titulos = list(menu)
        # junto a Dispositivos, que se queda con lo demás
        self.assertEqual(titulos[titulos.index('Comunicaciones y seguridad') + 1], 'Dispositivos')
        self.assertEqual(menu['Comunicaciones y seguridad'], DE_RED)
        self.assertEqual(menu['Dispositivos'], ['Cámara IP', 'Impresora', 'NAS', 'SAI', 'Teléfono IP'])
        html = r.content.decode()
        self.assertInHTML('<span class="nav-link-title">Comunicaciones y seguridad</span>', html)
        self.assertIn('<i class="ti ti-router" aria-hidden="true"></i>', html)          # el de la sección
        self.assertIn('<i class="ti ti-shield-check dropdown-item-icon"', html)         # la WAF, con el suyo
        # una categoría nueva de ese tipo sale sola; cada opción lleva a la lista de su categoría
        CategoriaMaquina.objects.create(nombre='Balanceador', tipo='red')
        opciones = dict((t, f) for s, _, e in secciones() if s == 'Comunicaciones y seguridad' for t, _, f, *_ in e)
        self.assertEqual(opciones['Balanceador'], 'categoria_nombre=Balanceador')
        # quien solo ve el inventario también la ve
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertIn('Comunicaciones y seguridad', [s['titulo'] for s in self.abre('/').context['menu']])

    def test_la_lista_y_sus_filtros(self):
        lista = reverse('maquinas:maquina_lista')
        r = self.abre(f'{lista}?tipo_categoria=red')
        self.assertEqual({m.nombre for m in r.context['table'].data}, {'sw-core', 'rt-sede'})
        r = self.abre(f'{lista}?categoria_nombre=switch')
        self.assertEqual([m.nombre for m in r.context['table'].data], ['sw-core'])
        r = self.abre(f'{lista}?tipo_categoria=dispositivo')
        self.assertEqual({m.nombre for m in r.context['table'].data}, {'imp-planta1'})
        # el filtro Tipo ofrece el nuevo, y la columna y la ficha dicen su nombre
        self.assertIn(('red', 'Comunicaciones y seguridad'), list(r.context['filter'].form.fields['tipo_categoria'].choices))
        self.assertEqual(self.switch.texto_tipo_categoria(), 'Comunicaciones y seguridad')
        self.assertContains(self.abre(self.switch.get_absolute_url()), 'Comunicaciones y seguridad')
        # «Añadir» desde la lista de una categoría de la sección: el formulario, con las de la sección
        url = self.abre(f'{lista}?categoria_nombre=Switch').context['url_nuevo']
        r = self.abre(url)
        formulario = r.context['form']
        self.assertEqual(formulario.initial['tipo_categoria'], 'red')
        self.assertEqual(sorted(c.nombre for c in formulario.fields['categoria'].queryset), DE_RED)
        self.assertContains(r, 'Las de «Comunicaciones y seguridad».')
        self.assertContains(r, 'Ver todas las categorías')
        # al guardar, una de otra sección no vale
        datos = {'tipo': 'fisica', 'nombre': 'equipo-nuevo', 'estado': 'activa', 'tipo_categoria': 'red'}
        r = self.client.post(reverse('maquinas:maquina_nuevo'),
                             {**datos, 'categoria': CategoriaMaquina.objects.get(nombre='Impresora').pk})
        self.assertContains(r, 'Esa categoría no es de «Comunicaciones y seguridad».')
        r = self.client.post(reverse('maquinas:maquina_nuevo'),
                             {**datos, 'categoria': CategoriaMaquina.objects.get(nombre='WAF').pk})
        self.assertEqual(r.status_code, 302)

    def test_la_busqueda_y_la_ficha_de_la_sede(self):
        r = self.abre(reverse('buscar') + '?q=sw-core', follow=True)
        self.assertContains(r, 'sw-core')
        r = self.abre(self.d.sede.get_absolute_url())
        self.assertIn('Switch', r.content.decode())


class SigueSiendoDeRed(PruebaWeb):
    def setUp(self):
        super().setUp()
        cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.switch = Maquina.objects.create(nombre='sw-core', categoria=cat['Switch'])
        self.waf = Maquina.objects.create(nombre='waf01', categoria=cat['WAF'])
        # una nueva de la sección, con un icono que no es de red, también lo es (por su tipo)
        self.balanceador = CategoriaMaquina.objects.create(nombre='Balanceador', tipo='red', icono_propio='ti-scale')
        self.lb = Maquina.objects.create(nombre='lb01', categoria=self.balanceador)
        self.impresora = Maquina.objects.create(nombre='imp01', categoria=cat['Impresora'])

    def test_por_su_tipo(self):
        for maquina in (self.switch, self.waf, self.lb):
            with self.subTest(maquina.nombre):
                self.assertTrue(es_de_red(maquina))
                self.assertTrue(maquina.categoria.es_de_red)
                self.assertTrue(es_para_apuntar(maquina))           # el SNMP le apunta puertos, MACs y vecinos
        self.assertFalse(es_de_red(self.impresora))
        self.assertFalse(es_para_apuntar(self.impresora))
        self.assertLessEqual({self.switch.categoria_id, self.waf.categoria_id, self.balanceador.pk},
                             set(categorias_de_red()))
        self.assertEqual(set(Maquina.objects.filter(de_red())), {self.switch, self.waf, self.lb})

    def test_sus_enlaces_y_el_diagrama(self):
        puertos = {m: PuertoRed.objects.create(maquina=m, puerto='Gi1/0/1') for m in (self.switch, self.lb,
                                                                                       self.impresora)}
        entre_red = Enlace.objects.create(equipo_a=self.switch, puerto_a=puertos[self.switch], equipo_b=self.lb,
                                          puerto_b=puertos[self.lb])
        self.assertTrue(entre_red.marca_es_enlace())
        con_impresora = Enlace(equipo_a=self.switch, equipo_b=self.impresora)
        self.assertFalse(con_impresora.marca_es_enlace())
        es_enlace = dict(PuertoRed.objects.filter(pk__in=[p.pk for p in puertos.values()]).con_es_enlace()
                         .values_list('maquina__nombre', 'es_enlace'))
        self.assertEqual(es_enlace, {'sw-core': True, 'lb01': True, 'imp01': False})
        # el WAF, sin enlaces, sale entre los equipos de red sin enlaces del diagrama
        r = self.abre(reverse('conexiones:diagrama'))
        self.assertEqual([m['nombre'] for m in r.context['sin_enlaces']], ['waf01'])
        # y su ficha lleva las pestañas de conexiones
        self.assertIn('puertos_red', {clave for clave, *_ in self.waf.pestanas_extra()})


class EnElExcel(Cambios):
    def test_la_plantilla_de_las_categorias(self):
        columna = next(c for c in por_clave(PLANTILLA).columnas if c.campo == 'tipo')
        self.assertIn('Comunicaciones y seguridad', listas([por_clave(PLANTILLA)])[columna.lista])
        importacion, analisis = self.sube(csv_=CABECERA + 'Balanceador;Comunicaciones y seguridad;\r\n'
                                          'Pasarela de correo;red;\r\nLector de tarjetas;Dispositivo;\r\n',
                                          plantilla=PLANTILLA, cambios=False)
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva'] * 3)
        self.importa(importacion)
        self.assertEqual(dict(CategoriaMaquina.objects.filter(
            nombre__in=['Balanceador', 'Pasarela de correo', 'Lector de tarjetas']).values_list('nombre', 'tipo')),
            {'Balanceador': 'red', 'Pasarela de correo': 'red', 'Lector de tarjetas': 'dispositivo'})
        self.assertIs(CategoriaMaquina.objects.get(nombre='Balanceador').se_presta, False)

    def test_un_excel_de_antes_no_la_devuelve_a_dispositivos(self):
        # «Dispositivo» en el Switch (así se exportaba antes): en los dos modos, se queda en Comunicaciones y seguridad
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                importacion, analisis = self.sube(csv_=CABECERA + 'Switch;Dispositivo;\r\nImpresora;Dispositivo;\r\n',
                                                  plantilla=PLANTILLA, cambios=cambios)
                switch, impresora = self.filas(analisis)
                self.assertEqual((switch.estado, impresora.estado), ('existe', 'existe'))
                if cambios:
                    self.assertTrue(any('se queda ahí' in a for a in switch.avisos), switch.avisos)
                self.importa(importacion)
                self.assertEqual(CategoriaMaquina.objects.get(nombre='Switch').tipo, 'red')
        # para pasarla a Dispositivos, en la web
        switch = CategoriaMaquina.objects.get(nombre='Switch')
        r = self.client.post(url_de(CategoriaMaquina, 'editar', switch.pk),
                             {'nombre': 'Switch', 'tipo': 'dispositivo', 'icono_propio': switch.icono_propio})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(CategoriaMaquina.objects.get(pk=switch.pk).tipo, 'dispositivo')


class ExcelGlobal(TestCase):
    """exporta_global escribe «Comunicaciones y seguridad»; importa_global, en una instalación nueva, lee también un
    Excel de antes con «Dispositivo» en el switch."""

    def test_de_ida_y_de_antes(self):
        switch = CategoriaMaquina.objects.get(nombre='Switch')
        Maquina.objects.create(nombre='sw-01', categoria=switch)
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        fichero = str(Path(carpeta.name) / 'todo.xlsx')
        call_command('exporta_global', fichero, stdout=io.StringIO())
        libro = load_workbook(fichero)
        hoja = libro[por_clave(PLANTILLA).hoja]
        cabecera = [c.value for c in hoja[1]]
        nombre, tipo = cabecera.index('Categoría *'), cabecera.index('Tipo *')
        filas = {fila[nombre].value: fila[tipo] for fila in hoja.iter_rows(min_row=2)}
        self.assertEqual({n: filas[n].value for n in DE_RED}, dict.fromkeys(DE_RED, 'Comunicaciones y seguridad'))
        self.assertEqual(filas['Impresora'].value, 'Dispositivo')
        # como el de antes: los de red, «Dispositivo»
        for n in DE_RED:
            filas[n].value = 'Dispositivo'
        libro.save(fichero)
        Maquina.objects.all().delete()          # la instalación nueva, vacía
        call_command('importa_global', fichero, stdout=io.StringIO(), stderr=io.StringIO())
        sw = Maquina.objects.get(nombre='sw-01')
        self.assertEqual((sw.categoria, sw.tipo_categoria), (switch, 'red'))
        self.assertTrue(es_de_red(sw))
        self.assertEqual(set(CategoriaMaquina.objects.filter(tipo='red').values_list('nombre', flat=True)), set(DE_RED))

    def test_una_categoria_nueva_del_excel_de_antes_entra_como_viene(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        fichero = Path(carpeta.name) / 'antes.xlsx'
        fichero.write_bytes(excel_con({por_clave(PLANTILLA).hoja: [['Categoría *', 'Tipo *'],
                                                                     ['Conmutador de planta', 'Dispositivo'],
                                                                     ['Router', 'Dispositivo']]}))
        call_command('importa_global', str(fichero), stdout=io.StringIO(), stderr=io.StringIO())
        self.assertEqual(CategoriaMaquina.objects.get(nombre='Conmutador de planta').tipo, 'dispositivo')
        self.assertEqual(CategoriaMaquina.objects.get(nombre='Router').tipo, 'red')
