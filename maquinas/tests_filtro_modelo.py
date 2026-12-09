"""
Los filtros Modelo y Sistema operativo / firmware de la lista de máquinas (en «Búsqueda avanzada», junto al
Fabricante; también en la de cada categoría):
- en sus desplegables (de casillas: se marcan varios), los modelos y los sistemas que tiene alguna máquina (y los
  marcados; en la lista de una categoría, alguna suya, y el Fabricante también), el modelo con su fabricante delante y
  el sistema con su versión (en orden por ella, como la columna); cada opción dice de qué fabricantes son sus máquinas
  (data-de: con fabricantes marcados, la página enseña solo los suyos); «Sin modelo» y «Sin sistema operativo» («Sin
  firmware» en las listas de red);
- se combinan con el Fabricante, «Buscar», los demás filtros y lo que repinta htmx; cuentan en «Búsqueda avanzada»;
  van en las dos exportaciones (la plantilla y «Lo que ves», con las columnas elegidas) y pasan a «Añadir» y a
  «Importar» (salvo «Sin …»);
- las consultas no crecen con las filas ni con los modelos y sistemas del desplegable.
Todo inventado.
"""
import csv
import io
import re
from urllib.parse import parse_qs, urlparse

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from nucleo.pruebas import ConsultasFijas, PruebaWeb

from .models import MAC, CategoriaMaquina, Fabricante, Maquina, Modelo, SistemaOperativo

LISTA = reverse('maquinas:maquina_lista')
EXPORTAR = reverse('maquinas:maquina_exportar')
GUARDAR = reverse('nucleo:columnas')
FIREWALL = f'{LISTA}?categoria_nombre=Firewall'


def nombres(r):
    return {m.nombre for m in r.context['table'].data}


def csv_de(r):
    return list(csv.reader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))


def opciones(r, campo):
    """{texto: atributos} de las casillas de un desplegable de los filtros (su value, su data-de, checked)."""
    html = str(r.context['filter'].form[campo])
    patron = rf'<input type="checkbox" class="form-check-input" name="{campo}" (value="[^"]*"[^>]*)><span>([^<]*)</span>'
    return {texto.strip(): atributos for atributos, texto in re.findall(patron, html)}


def marcada(html, campo, valor, texto=None):
    """Si en la página está marcada la casilla de ese valor (y con ese texto) en el desplegable de un filtro."""
    patron = rf'<input type="checkbox" class="form-check-input" name="{campo}" value="{valor}"[^>]*\bchecked\b[^>]*>'
    return re.search(patron + (f'<span>{re.escape(texto)}</span>' if texto else ''), html) is not None


def lo_que_dice(html, campo):
    """Lo que dice el botón del desplegable de un filtro: lo marcado o, sin nada marcado, «Todos»."""
    return re.search(rf'<span class="inv-varios-texto" id="id_{campo}-marcadas">([^<]*)</span>', html).group(1)


def de(atributos):
    """Los fabricantes (sus pk) de data-de, en los atributos de una opción."""
    return {int(pk) for pk in re.search(r'data-de="([^"]*)"', atributos).group(1).split()}


class ConFirewalls(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.redes = Fabricante.objects.create(nombre='Ejemplo Redes')
        cls.otra = Fabricante.objects.create(nombre='Otra Marca')
        cls.fw200 = Modelo.objects.create(fabricante=cls.redes, nombre='FW-200E')
        cls.fw400 = Modelo.objects.create(fabricante=cls.redes, nombre='FW-400E')
        cls.fw900 = Modelo.objects.create(fabricante=cls.redes, nombre='FW-900E')
        cls.sin_maquinas = Modelo.objects.create(fabricante=cls.redes, nombre='FW-SIN-MAQUINAS')
        cls.om10 = Modelo.objects.create(fabricante=cls.otra, nombre='OM-10')
        cls.os_nuevo = SistemaOperativo.objects.create(nombre='EjemploOS 7.4.11', familia='firmware',
                                                       version='7.4.11')
        cls.os_viejo = SistemaOperativo.objects.create(nombre='EjemploOS', familia='firmware', version='7.2.8')
        cls.os_otro = SistemaOperativo.objects.create(nombre='OtroOS 1.0', familia='firmware', version='1.0')
        cls.os_sin_maquinas = SistemaOperativo.objects.create(nombre='NadieOS', familia='firmware', version='3')
        fw, sw = d.categorias['Firewall'], CategoriaMaquina.objects.get(nombre='Switch')
        cls.fw_a = Maquina.objects.create(nombre='fw-modelo-a', categoria=fw, modelo=cls.fw200,
                                          sistema_operativo=cls.os_nuevo, num_serie='EJ-FW-0001')
        MAC.objects.create(direccion='02:00:5e:00:53:a1', maquina=cls.fw_a)
        Maquina.objects.create(nombre='fw-modelo-b', categoria=fw, modelo=cls.fw400, sistema_operativo=cls.os_viejo)
        Maquina.objects.create(nombre='fw-modelo-c', categoria=fw, modelo=cls.fw200)
        Maquina.objects.create(nombre='fw-modelo-d', categoria=fw, sistema_operativo=cls.os_viejo)
        Maquina.objects.create(nombre='fw-modelo-retirado', categoria=fw, modelo=cls.fw900, estado='retirada')
        Maquina.objects.create(nombre='om-modelo', categoria=sw, modelo=cls.om10, sistema_operativo=cls.os_otro)


class Desplegables(ConFirewalls):
    def test_los_que_tiene_alguna_maquina_con_su_fabricante(self):
        d = self.d
        r = self.abre(LISTA)
        formulario = r.context['filter'].form
        self.assertEqual(formulario.fields['modelo'].label, 'Modelo')
        self.assertEqual(formulario.fields['sistema_operativo'].label, 'Sistema operativo / firmware')
        self.assertFalse(formulario['modelo'].is_hidden)
        # también el de una retirada (lo cuenta su «Relacionado»); no los que no tiene ninguna
        self.assertEqual(set(formulario.fields['modelo'].queryset),
                         {self.fw200, self.fw400, self.fw900, self.om10, d.modelo_pc})
        self.assertEqual(set(formulario.fields['sistema_operativo'].queryset),
                         {self.os_nuevo, self.os_viejo, self.os_otro, d.debian})
        # cada uno con su fabricante delante; el sistema, con su versión, y los dos «Sin …» los primeros; sin nada
        # marcado, el botón dice «Todos»
        html = r.content.decode()
        self.assertEqual((lo_que_dice(html, 'modelo'), lo_que_dice(html, 'sistema_operativo')), ('Todos', 'Todos'))
        modelos = opciones(r, 'modelo')
        self.assertEqual(list(modelos)[0], 'Sin modelo')
        self.assertIn(f'data-de="{self.redes.pk}"', modelos['Ejemplo Redes FW-200E'])
        self.assertIn(f'data-de="{self.otra.pk}"', modelos['Otra Marca OM-10'])
        self.assertNotIn('data-de', modelos['Sin modelo'])
        self.assertNotIn('Ejemplo Redes FW-SIN-MAQUINAS', modelos)
        sistemas = opciones(r, 'sistema_operativo')
        self.assertEqual(list(sistemas)[0], 'Sin sistema operativo')
        self.assertIn(f'data-de="{self.redes.pk}"', sistemas['EjemploOS 7.4.11'])
        self.assertIn(f'data-de="{self.redes.pk}"', sistemas['EjemploOS 7.2.8'])
        self.assertIn(f'data-de="{self.otra.pk}"', sistemas['OtroOS 1.0'])
        # el de una virtual (sin modelo): de ningún fabricante
        self.assertIn('data-de=""', sistemas['Debian 13'])
        # dependen del Fabricante (inventario.js), y sin él, todos
        for campo in ('modelo', 'sistema_operativo'):
            desplegable = re.search(rf'<div class="dropdown inv-varios"([^>]*)>\s*<button type="button"[^>]*\bid="id_{campo}"',
                                    html).group(1)
            self.assertIn('data-inv-depende="fabricante"', desplegable)
            self.assertIn('data-inv-depende-todas', desplegable)
        # en las de red, el firmware
        self.assertEqual(list(opciones(self.abre(FIREWALL), 'sistema_operativo'))[0], 'Sin firmware')

    def test_en_la_de_una_categoria_lo_de_sus_maquinas(self):
        """En la de firewalls, solo los fabricantes, modelos y sistemas de sus firewalls (no los de los sobremesas ni
        los del switch), cada sistema con los fabricantes de sus firewalls; el elegido de otra, también (un enlace)."""
        d = self.d
        # un sobremesa de Otra Marca con el firmware de los firewalls
        Maquina.objects.create(nombre='pc-otro-os', categoria=CategoriaMaquina.objects.get(nombre='Sobremesa'),
                               modelo=self.om10, sistema_operativo=self.os_viejo)
        formulario = self.abre(FIREWALL).context['filter'].form
        self.assertEqual(set(formulario.fields['fabricante'].queryset), {self.redes})
        self.assertEqual(set(formulario.fields['modelo'].queryset), {self.fw200, self.fw400, self.fw900})
        self.assertEqual(set(formulario.fields['sistema_operativo'].queryset), {self.os_nuevo, self.os_viejo})
        self.assertEqual(de(opciones(self.abre(FIREWALL), 'sistema_operativo')['EjemploOS 7.2.8']), {self.redes.pk})
        switch = f'{LISTA}?categoria_nombre=Switch'
        formulario = self.abre(switch).context['filter'].form
        self.assertEqual(set(formulario.fields['fabricante'].queryset), {self.otra})
        self.assertEqual(set(formulario.fields['modelo'].queryset), {self.om10})
        self.assertEqual(set(formulario.fields['sistema_operativo'].queryset), {self.os_otro})
        # en la de todas (también con el filtro Categoría), todos; el sistema, con los fabricantes de todas
        formulario = self.abre(f'{LISTA}?categoria={d.categorias["Firewall"].pk}').context['filter'].form
        self.assertEqual(set(formulario.fields['modelo'].queryset), {self.fw200, self.fw400, self.fw900, self.om10,
                                                                     d.modelo_pc})
        self.assertIn(self.otra, set(formulario.fields['fabricante'].queryset))
        self.assertEqual(de(opciones(self.abre(LISTA), 'sistema_operativo')['EjemploOS 7.2.8']),
                         {self.redes.pk, self.otra.pk})
        # el marcado de otra categoría (o de otro fabricante): sale marcado, vale y no hay ninguna
        for filtro, objeto in (('modelo', self.om10), ('sistema_operativo', self.os_otro), ('fabricante', d.dell)):
            with self.subTest(filtro=filtro):
                r = self.abre(f'{FIREWALL}&{filtro}={objeto.pk}')
                self.assertTrue(r.context['filter'].is_valid())
                self.assertEqual(nombres(r), set())
                self.assertTrue(marcada(r.content.decode(), filtro, objeto.pk))

    def test_el_firmware_en_orden_por_su_version(self):
        """7.4.8 antes que 7.4.11 (y 7.10.1 detrás), en el desplegable y al ordenar la tabla por esa columna; las que no
        tienen, al final (también al revés)."""
        fw = self.d.categorias['Firewall']
        for version in ('7.4.11', '7.10.1', '7.4.8', '7.2.10'):
            Maquina.objects.create(nombre=f'fw-orden-{version}', categoria=fw, sistema_operativo=(
                SistemaOperativo.objects.create(nombre=f'OrdenOS {version}', familia='firmware', version=version)))
        Maquina.objects.create(nombre='fw-orden-sin', categoria=fw)
        orden = ['7.2.10', '7.4.8', '7.4.11', '7.10.1']
        r = self.abre(f'{FIREWALL}&q=fw-orden')
        self.assertEqual([t for t in opciones(r, 'sistema_operativo') if t.startswith('OrdenOS')],
                         [f'OrdenOS {v}' for v in orden])
        self.guarda_columnas('sistema_operativo')
        filas = csv_de(self.abre(f'{FIREWALL}&q=fw-orden&sort=sistema_operativo&exportar=csv'))
        self.assertEqual([f[0] for f in filas[1:]], [*(f'fw-orden-{v}' for v in orden), 'fw-orden-sin'])
        filas = csv_de(self.abre(f'{FIREWALL}&q=fw-orden&sort=-sistema_operativo&exportar=csv'))
        self.assertEqual([f[0] for f in filas[1:]], [*(f'fw-orden-{v}' for v in reversed(orden)), 'fw-orden-sin'])
        tabla = self.abre(f'{FIREWALL}&q=fw-orden&sort=-sistema_operativo').context['table']
        self.assertEqual([fila.record.nombre for fila in tabla.paginated_rows],
                         [*(f'fw-orden-{v}' for v in reversed(orden)), 'fw-orden-sin'])

    def guarda_columnas(self, *marcadas):
        self.client.post(GUARDAR, {'columnas_tabla': 'maquinas.maquina', 'columnas_volver': LISTA,
                                   'filtros': 'categoria_nombre=Firewall', 'columna': list(marcadas)})

    def test_el_de_un_enlace_sin_maquinas(self):
        """El «Relacionado» de la ficha de un modelo o de un sistema sin máquinas (?modelo=…&estado=todas): vale,
        sale marcado y no hay ninguna."""
        for filtro, objeto in (('modelo', self.sin_maquinas), ('sistema_operativo', self.os_sin_maquinas)):
            with self.subTest(filtro=filtro):
                r = self.abre(f'{LISTA}?{filtro}={objeto.pk}&estado=todas')
                self.assertTrue(r.context['filter'].is_valid())
                self.assertEqual(nombres(r), set())
                self.assertTrue(marcada(r.content.decode(), filtro, objeto.pk))
        # uno que no existe no es ninguno (ni un número enorme)
        for valor in ('999999', '9' * 30, 'x'):
            with self.subTest(valor=valor):
                r = self.abre(f'{LISTA}?modelo={valor}')
                self.assertFalse(r.context['filter'].is_valid())
                self.assertEqual(nombres(r), set())

    def test_el_de_un_enlace_a_uno_que_ya_no_existe(self):
        """Un enlace guardado al «Relacionado» de un modelo, un sistema o un fabricante que ya se borró: ninguna
        máquina, pero se dice por qué. Encima de la tabla, «Modelo: <su id> (no existe)», con su X, que lo quita y deja
        los demás filtros; también al repintar la tabla con htmx. Antes, la lista vacía con el desplegable en rojo y
        «Todos» en él, sin decir nada."""
        borrados = {}
        for filtro, objeto in (('modelo', Modelo.objects.create(fabricante=self.otra, nombre='OM-BORRADO')),
                               ('sistema_operativo', SistemaOperativo.objects.create(nombre='BorradoOS',
                                                                                     familia='firmware', version='1')),
                               ('fabricante', Fabricante.objects.create(nombre='Marca Borrada'))):
            borrados[filtro] = objeto.pk
            objeto.delete()
        etiquetas = {'modelo': 'Modelo', 'sistema_operativo': 'Sistema operativo / firmware',
                     'fabricante': 'Fabricante'}
        for filtro, pk in borrados.items():
            with self.subTest(filtro=filtro):
                r = self.abre(f'{FIREWALL}&{filtro}={pk}&q=fw')
                self.assertFalse(r.context['filter'].is_valid())
                self.assertEqual(nombres(r), set())
                chips = r.context['filter'].chips()
                self.assertEqual([c['texto'] for c in chips],
                                 ['Categoría: Firewall', f'{etiquetas[filtro]}: {pk} (no existe)'])
                self.assertEqual(parse_qs(urlparse(chips[1]['url']).query),
                                 {'categoria_nombre': ['Firewall'], 'q': ['fw']})
                self.assertIn(f'{etiquetas[filtro]}: {pk} (no existe)', r.content.decode())
                r = self.abre(f'{LISTA}?{filtro}={pk}', HTTP_HX_REQUEST='true')
                self.assertTemplateUsed(r, 'nucleo/inc/tabla.html')
                self.assertIn(f'{etiquetas[filtro]}: {pk} (no existe)', r.content.decode())
        # uno que no es un id, igual; los que valen, sin chip (van elegidos en su desplegable)
        self.assertEqual([c['texto'] for c in self.abre(f'{LISTA}?modelo=x').context['filter'].chips()],
                         ['Modelo: x (no existe)'])
        self.assertEqual(self.abre(f'{LISTA}?modelo={self.fw200.pk}&sistema_operativo=null').context['filter'].chips(),
                         [])

    def test_un_id_con_ceros_delante(self):
        """Escrito a mano con ceros delante (?modelo=0012): es el 12, y sale marcado en su desplegable. Si no, este no
        marcaba ninguna (no tiene una casilla «0012») y al cambiar otro filtro se perdía."""
        for filtro, objeto, esperadas in (('modelo', self.fw200, {'fw-modelo-a', 'fw-modelo-c'}),
                                          ('sistema_operativo', self.os_viejo, {'fw-modelo-b', 'fw-modelo-d'}),
                                          ('fabricante', self.otra, {'om-modelo'})):
            with self.subTest(filtro=filtro):
                r = self.abre(f'{LISTA}?{filtro}=000{objeto.pk}')
                self.assertEqual(nombres(r), esperadas)
                self.assertTrue(marcada(r.content.decode(), filtro, objeto.pk))


class Filtrar(ConFirewalls):
    def test_por_modelo_y_por_firmware(self):
        casos = {f'modelo={self.fw200.pk}': {'fw-modelo-a', 'fw-modelo-c'},
                 f'modelo={self.fw900.pk}': set(),
                 f'modelo={self.fw900.pk}&estado=todas': {'fw-modelo-retirado'},
                 f'sistema_operativo={self.os_nuevo.pk}': {'fw-modelo-a'},
                 f'sistema_operativo={self.os_viejo.pk}': {'fw-modelo-b', 'fw-modelo-d'},
                 f'modelo={self.fw200.pk}&sistema_operativo={self.os_nuevo.pk}': {'fw-modelo-a'}}
        for filtro, esperadas in casos.items():
            with self.subTest(filtro):
                self.assertEqual(nombres(self.abre(f'{FIREWALL}&{filtro}')), esperadas)

    def test_sin_modelo_y_sin_firmware(self):
        self.assertEqual(nombres(self.abre(f'{FIREWALL}&modelo=null')), {'fw-modelo-d'})
        self.assertEqual(nombres(self.abre(f'{FIREWALL}&sistema_operativo=null')), {'fw-modelo-c'})
        # en todas las máquinas, también las demás que no tienen (la virtual no tiene modelo)
        self.assertIn(self.d.vm.nombre, nombres(self.abre(f'{LISTA}?modelo=null')))
        self.assertNotIn(self.d.vm.nombre, nombres(self.abre(f'{LISTA}?sistema_operativo=null')))
        self.assertIn(self.d.pc.nombre, nombres(self.abre(f'{LISTA}?sistema_operativo=null')))

    def test_con_el_fabricante_buscar_y_los_demas(self):
        # los FW de Ejemplo Redes sin firmware; los de otro fabricante con un modelo de Ejemplo Redes, ninguno
        self.assertEqual(nombres(self.abre(f'{LISTA}?fabricante={self.redes.pk}&sistema_operativo=null')),
                         {'fw-modelo-c'})
        self.assertEqual(nombres(self.abre(f'{LISTA}?fabricante={self.otra.pk}&modelo={self.fw200.pk}')), set())
        self.assertEqual(nombres(self.abre(f'{LISTA}?fabricante={self.redes.pk}&modelo=null')), set())
        # con «Buscar» (también por la MAC) y otro filtro
        self.assertEqual(nombres(self.abre(f'{LISTA}?q=02:00:5e:00:53:a1&modelo={self.fw200.pk}')), {'fw-modelo-a'})
        self.assertEqual(nombres(self.abre(f'{LISTA}?q=fw-modelo&modelo={self.fw200.pk}&tipo=fisica')),
                         {'fw-modelo-a', 'fw-modelo-c'})
        self.assertEqual(nombres(self.abre(f'{FIREWALL}&q=EJ-FW-0001&sistema_operativo={self.os_nuevo.pk}')),
                         {'fw-modelo-a'})

    def test_cuentan_en_busqueda_avanzada_sin_chips(self):
        r = self.abre(f'{FIREWALL}&modelo={self.fw200.pk}&sistema_operativo=null')
        html = r.content.decode()
        self.assertTrue(r.context['hay_filtros'])
        self.assertRegex(html, r'<span[^>]*data-inv-filtros-activos[^>]*>2</span>')
        self.assertIn('class="collapse show" id="inv-mas-filtros"', html)
        self.assertTrue(marcada(html, 'modelo', self.fw200.pk, 'Ejemplo Redes FW-200E'))
        self.assertTrue(marcada(html, 'sistema_operativo', 'null', 'Sin firmware'))
        self.assertEqual((lo_que_dice(html, 'modelo'), lo_que_dice(html, 'sistema_operativo')),
                         ('Ejemplo Redes FW-200E', 'Sin firmware'))
        # van marcados en su desplegable: sin chip (el de la categoría del menú, sí)
        self.assertEqual([c['texto'] for c in r.context['filter'].chips()], ['Categoría: Firewall'])

    def test_con_htmx(self):
        """Al filtrar, htmx pide solo la tabla: con lo filtrado y sin leer las opciones de los desplegables (no se
        repintan; lo marcado se comprueba, como en todos, leyendo solo esas filas: … AND id IN (…))."""
        def opciones_leidas(url, **cabeceras):
            with CaptureQueriesContext(connection) as capturadas:
                r = self.abre(url, **cabeceras)
            # las de sus opciones: de su tabla (antes del WHERE), con las que tiene alguna máquina (EXISTS), sin
            # quedarse solo con las marcadas
            return r, [q['sql'] for q in capturadas.captured_queries if 'EXISTS' in q['sql']
                       and not re.search(r'AND "maquinas_(modelo|sistemaoperativo)"\."id" IN \(', q['sql'])
                       and any(f'FROM "maquinas_{t}"' in q['sql'].split(' WHERE ')[0]
                               for t in ('modelo', 'sistemaoperativo'))]
        url = f'{FIREWALL}&modelo={self.fw200.pk}&sistema_operativo={self.os_nuevo.pk}'
        r, leidas = opciones_leidas(url, HTTP_HX_REQUEST='true')
        self.assertTemplateUsed(r, 'nucleo/inc/tabla.html')
        self.assertEqual(nombres(r), {'fw-modelo-a'})
        self.assertEqual(leidas, [])
        # la página entera: una consulta por desplegable
        r, leidas = opciones_leidas(url)
        self.assertEqual(len(leidas), 2)


class Exportar(ConFirewalls):
    def test_la_plantilla_y_lo_que_ves(self):
        # la plantilla (para volver a importar), con los filtros
        filas = csv_de(self.abre(f'{EXPORTAR}?categoria_nombre=Firewall&modelo={self.fw200.pk}&formato=csv'))
        self.assertEqual(sorted(f[filas[0].index('Nombre *')] for f in filas[1:]), ['fw-modelo-a', 'fw-modelo-c'])
        filas = csv_de(self.abre(f'{EXPORTAR}?categoria_nombre=Firewall&sistema_operativo=null&formato=csv'))
        self.assertEqual([f[filas[0].index('Nombre *')] for f in filas[1:]], ['fw-modelo-c'])
        # lo que ves: con las columnas elegidas, los filtros y el orden de la lista
        self.client.post(GUARDAR, {'columnas_tabla': 'maquinas.maquina', 'columnas_volver': LISTA,
                                   'filtros': 'categoria_nombre=Firewall', 'columna': ['sistema_operativo', 'macs']})
        filas = csv_de(self.abre(f'{FIREWALL}&modelo={self.fw200.pk}&sort=-nombre&exportar=csv'))
        self.assertEqual(filas, [['Nombre', 'MAC', 'Sistema operativo / firmware'],
                                 ['fw-modelo-c', '', ''],
                                 ['fw-modelo-a', '02:00:5E:00:53:A1', 'EjemploOS 7.4.11']])
        from openpyxl import load_workbook
        hoja = load_workbook(io.BytesIO(self.abre(
            f'{FIREWALL}&fabricante={self.redes.pk}&sistema_operativo={self.os_viejo.pk}&exportar=xlsx').content)).active
        # (la que no tiene modelo no es de ningún fabricante)
        self.assertEqual([fila[0].value for fila in hoja.iter_rows(min_row=2)], ['fw-modelo-b'])

    def test_anadir_e_importar_con_el_modelo_pero_no_sin_el(self):
        r = self.abre(f'{FIREWALL}&modelo={self.fw200.pk}&sistema_operativo={self.os_nuevo.pk}')
        self.assertEqual(parse_qs(urlparse(r.context['url_nuevo']).query)['modelo'], [str(self.fw200.pk)])
        self.assertEqual(parse_qs(urlparse(r.context['url_subir']).query)['modelo'], [str(self.fw200.pk)])
        r = self.abre(f'{FIREWALL}&modelo=null&sistema_operativo=null')
        for url in (r.context['url_nuevo'], r.context['url_subir']):
            consulta = parse_qs(urlparse(url).query)
            self.assertNotIn('modelo', consulta)
            self.assertNotIn('sistema_operativo', consulta)
        # el alta, con el modelo ya elegido
        alta = self.abre(self.abre(f'{FIREWALL}&modelo={self.fw200.pk}').context['url_nuevo'])
        self.assertEqual(str(alta.context['form']['modelo'].value()), str(self.fw200.pk))


class ConsultasConModelos(ConsultasFijas):
    """Con más máquinas, y más modelos y sistemas en los desplegables, las mismas consultas."""

    def test_las_listas_y_las_exportaciones(self):
        redes = Fabricante.objects.create(nombre='Ejemplo Redes')
        fijo = Modelo.objects.create(fabricante=redes, nombre='FW-FIJO')
        firmware = SistemaOperativo.objects.create(nombre='EjemploOS 1.0', familia='firmware', version='1.0')

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                fabricante = Fabricante.objects.create(nombre=f'Fabricante {i}')
                fw = Maquina.objects.create(
                    nombre=f'fw-consultas-{i:03d}', categoria=self.d.categorias['Firewall'],
                    modelo=fijo if i % 2 else Modelo.objects.create(fabricante=fabricante, nombre=f'FW-{i}'),
                    sistema_operativo=(firmware if i % 3 else SistemaOperativo.objects.create(
                        nombre=f'EjemploOS 7.{i}', familia='firmware', version=f'7.{i}')))
                MAC.objects.create(direccion=f'02:00:5e:10:{i // 256:02x}:{i % 256:02x}', maquina=fw)
                Maquina.objects.create(nombre=f'fw-sin-modelo-{i:03d}', categoria=self.d.categorias['Firewall'])
        self.no_crecen([FIREWALL, f'{FIREWALL}&modelo={fijo.pk}', f'{FIREWALL}&sistema_operativo={firmware.pk}',
                        f'{LISTA}?modelo=null&sistema_operativo=null', f'{LISTA}?fabricante={redes.pk}&modelo={fijo.pk}',
                        f'{FIREWALL}&modelo={fijo.pk}&exportar=csv', f'{EXPORTAR}?modelo=null&formato=csv'], crea)
