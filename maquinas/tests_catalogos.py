"""
Los catálogos de fabricantes, modelos de equipo y sistemas operativos:
- los nombres, únicos sin mayúsculas (el del modelo, dentro de su fabricante), en la web, en la base y al importar;
- los «Textos que lo identifican», guardados limpios y sin identificar a otro;
- la URL de garantía (http o https, con {serie}) y la del nº de serie de un equipo, con caracteres especiales;
- casar lo escrito o detectado con el catálogo (maquinas/catalogo.py): exacto, sin la forma jurídica, el más largo,
  «HP» frente a «HPE», por la MAC (con los prefijos inyectados), el sistema operativo exacto y por el principio, y
  «Sin clasificar»;
- la familia obligatoria, las páginas, el menú y los permisos de «Uso diario».
Fabricantes de equipos inventados y sistemas operativos con su nombre real.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from descubrimiento import catalogo as del_descubrimiento
from importacion import tests as pruebas_importacion
from importacion.plantillas import por_clave
from nucleo.ficha import url_de
from nucleo.menu import secciones
from nucleo.pruebas import PruebaWeb
from ubicaciones.tests_catalogo import ConCSV

from . import catalogo
from .models import Fabricante, Maquina, Modelo, SistemaOperativo

MAC = '00:00:5e:00:53:01'


def errores(objeto):
    """Los errores de full_clean() de un objeto, por campo."""
    try:
        objeto.full_clean()
    except ValidationError as e:
        return e.message_dict
    return {}


class NombresSinMayusculas(ConCSV):
    def test_en_la_web(self):
        d = self.d
        casos = ((Fabricante, {'nombre': 'globex'}, 'Ya está el fabricante «Globex» (las mayúsculas no cuentan).'),
                 (Modelo, {'fabricante': d.dell.pk, 'nombre': ' sobremesa gx-7010 '},
                  'Globex ya tiene el modelo «Sobremesa GX-7010» (las mayúsculas no cuentan).'),
                 (SistemaOperativo, {'nombre': 'DEBIAN 13', 'familia': 'linux'},
                  'Ya está el sistema operativo «Debian 13» (las mayúsculas no cuentan).'))
        for modelo, datos, error in casos:
            with self.subTest(modelo.__name__):
                r = self.client.post(url_de(modelo, 'nuevo'), datos)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.context['form'].errors['nombre'], [error])
        # el mismo nombre en otro fabricante sí; y cambiar las mayúsculas del suyo, también
        r = self.client.post(url_de(Modelo, 'nuevo'), {'fabricante': d.lenovo.pk, 'nombre': 'Sobremesa GX-7010'})
        self.assertEqual(r.status_code, 302)
        r = self.client.post(url_de(Fabricante, 'editar', d.dell.pk), {'nombre': 'GLOBEX'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Fabricante.objects.get(pk=d.dell.pk).nombre, 'GLOBEX')

    def test_la_base_no_lo_deja(self):
        d = self.d
        for crea in (lambda: Fabricante.objects.create(nombre=d.lenovo.nombre.upper()),
                     lambda: Modelo.objects.create(fabricante=d.dell, nombre='sobremesa gx-7010'),
                     lambda: SistemaOperativo.objects.create(nombre='debian 13', familia='linux')):
            with self.subTest(), self.assertRaises(IntegrityError), transaction.atomic():
                crea()

    def test_al_importar(self):
        filas, resultado = self.importa_csv('Nombre *;Textos que lo identifican;Web de soporte\r\n'
                                            'GLOBEX;;\r\nNimbo;Nimbo Redes ,, NMB, nmb;https://soporte.example.org\r\n',
                                            'fabricantes')
        self.assertEqual([f.estado for f in filas], ['existe', 'nueva'])        # «GLOBEX» ya está (es Globex)
        nimbo = Fabricante.objects.get(nombre='Nimbo')
        self.assertEqual((nimbo.textos, nimbo.web_soporte), ('Nimbo Redes, NMB', 'https://soporte.example.org'))
        filas, _ = self.importa_csv('Fabricante *;Modelo *;Part number\r\nglobex;sobremesa gx-7010;\r\n'
                                    'Globex;Sobremesa GX-9020;OP-9020\r\n', 'modelos-de-equipo')
        self.assertEqual([f.estado for f in filas], ['existe', 'nueva'])
        self.assertEqual(Modelo.objects.get(nombre='Sobremesa GX-9020').part_number, 'OP-9020')
        # los sistemas operativos: por el nombre sin mayúsculas, con su familia (obligatoria) y su fabricante (si no
        # está, se crea, con aviso)
        filas, resultado = self.importa_csv(
            'Nombre *;Familia *;Fabricante;Versión;Fin de soporte;Textos que lo identifican;Comentarios\r\n'
            'debian 13;Linux;;;;;\r\n'
            'Windows 11 Pro;Windows;Nimbo Software;23H2;14/10/2031;Microsoft Windows 11 Pro, Win11;En los PCs\r\n'
            'Sin familia;;;;;;\r\n', 'sistemas-operativos')
        self.assertEqual([f.estado for f in filas], ['existe', 'nueva', 'error'])
        self.assertIn('Se creará el fabricante «Nimbo Software».', filas[1].avisos)
        self.assertTrue(any('Familia' in e for e in filas[2].errores), filas[2].errores)
        self.assertEqual(resultado['creadas'], 1)
        w11 = SistemaOperativo.objects.get(nombre='Windows 11 Pro')
        self.assertEqual((w11.familia, w11.fabricante.nombre, w11.version, f'{w11.fin_soporte:%d/%m/%Y}', w11.textos),
                         ('windows', 'Nimbo Software', '23H2', '14/10/2031', 'Microsoft Windows 11 Pro, Win11'))

    def test_las_columnas_de_su_plantilla(self):
        titulos = [c.titulo for c in por_clave('sistemas-operativos').columnas]
        self.assertEqual(titulos, ['Nombre', 'Familia', 'Fabricante', 'Versión', 'Fin de soporte',
                                   'Textos que lo identifican', 'Comentarios'])
        self.assertEqual([c.titulo for c in por_clave('sistemas-operativos').columnas if c.obligatoria],
                         ['Nombre', 'Familia'])
        self.assertEqual([c.titulo for c in por_clave('fabricantes').columnas],
                         ['Nombre', 'Textos que lo identifican', 'Web de soporte', 'URL de garantía', 'Comentarios'])


class TextosQueLoIdentifican(PruebaWeb):
    def test_se_guardan_limpios(self):
        nimbo = Fabricante(nombre='Nimbo', textos=' Nimbo Redes ,,  NMB,nmb , ')
        self.assertEqual(errores(nimbo), {})
        self.assertEqual(nimbo.textos, 'Nimbo Redes, NMB')
        self.assertEqual(catalogo.limpia(''), '')

    def test_no_identifican_a_otro(self):
        d = self.d
        Fabricante.objects.create(nombre='Nimbo', textos='NMB, Nimbo Redes')
        self.assertEqual(errores(Fabricante(nombre='Otro', textos='Algo, nmb ltd'))['textos'],
                         ['«nmb ltd» ya identifica a «Nimbo»: quítalo de uno de los dos.'])
        self.assertEqual(errores(Fabricante(nombre='Otro', textos='Globex Inc.'))['textos'],
                         ['«Globex Inc.» ya identifica a «Globex»: quítalo de uno de los dos.'])
        self.assertEqual(errores(Fabricante(nombre='NMB'))['nombre'],
                         ['«NMB» es uno de los textos que identifican a «Nimbo»: quítalo de allí antes.'])
        # el suyo propio, sí
        nimbo = Fabricante.objects.get(nombre='Nimbo')
        nimbo.textos = 'NMB, Nimbo Redes, Nimbo'
        self.assertEqual(errores(nimbo), {})
        self.assertEqual(errores(SistemaOperativo(nombre='Otro Debian', familia='linux',
                                                  textos='debian gnu/linux 13'))['textos'],
                         ['«debian gnu/linux 13» ya identifica a «Debian 13»: quítalo de uno de los dos.'])
        self.assertEqual(errores(SistemaOperativo(nombre='Debian 13 Bookworm', familia='linux', textos='Debian 13.0')),
                         {})
        self.assertEqual(d.debian.textos, 'Debian GNU/Linux 13')


class UrlDeGarantia(PruebaWeb):
    BUENA = 'https://garantia.example.org/consulta?serie={serie}&pais=es'

    def test_http_o_https_con_la_serie(self):
        for url in ('https://garantia.example.org/consulta', 'ftp://garantia.example.org/{serie}',
                    'javascript:alert(1)//{serie}', 'garantia.example.org/{serie}'):
            with self.subTest(url):
                self.assertEqual(errores(Fabricante(nombre='Acme', url_garantia=url))['url_garantia'],
                                 ['Tiene que empezar por http:// o https:// y llevar {serie} donde va el nº de serie.'])
        acme = Fabricante(nombre='Acme', url_garantia=f' {self.BUENA} ')
        self.assertEqual(errores(acme), {})
        self.assertEqual(acme.url_garantia, self.BUENA)
        # en el formulario, igual
        r = self.client.post(url_de(Fabricante, 'nuevo'), {'nombre': 'Acme',
                                                           'url_garantia': 'https://garantia.example.org/'})
        self.assertIn('url_garantia', r.context['form'].errors)

    def test_con_el_numero_de_serie(self):
        acme = Fabricante(nombre='Acme', url_garantia=self.BUENA)
        self.assertEqual(acme.url_de_garantia(' AB/12 #3?&=ñ '),
                         'https://garantia.example.org/consulta?serie=AB%2F12%20%233%3F%26%3D%C3%B1&pais=es')
        self.assertEqual(acme.url_de_garantia(''), '')
        self.assertEqual(Fabricante(nombre='Acme').url_de_garantia('SN-1'), '')
        # una que entró sin pasar las comprobaciones (importa_global, tal cual): no se usa
        self.assertEqual(Fabricante(nombre='Acme', url_garantia='javascript:alert({serie})').url_de_garantia('1'), '')


class Casar(PruebaWeb):
    """maquinas.catalogo: el fabricante y el sistema operativo de lo escrito o detectado."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        crea = Fabricante.objects.create
        cls.nimbo, cls.nimbo_redes = crea(nombre='Nimbo'), crea(nombre='Nimbo Redes')
        cls.hp, cls.hpe = crea(nombre='HP'), crea(nombre='HPE', textos='Hewlett Packard Enterprise')
        cls.acme = crea(nombre='Acme', textos='ACME Networks')
        crea_so = SistemaOperativo.objects.create
        cls.w11 = crea_so(nombre='Windows 11', familia='windows')
        cls.w11_pro = crea_so(nombre='Windows 11 Pro', familia='windows', textos='Microsoft Windows 11 Pro, Win11Pro')

    def test_el_fabricante(self):
        casos = (('nimbo', self.nimbo), ('NIMBO Inc.', self.nimbo), ('Nimbo Redes, S.L.', self.nimbo_redes),
                 # el más largo por el que empieza, palabra a palabra
                 ('Nimbo Redes Ibérica', self.nimbo_redes), ('Nimbo Cloud', self.nimbo), ('Nimbos', None),
                 # «HP» y «HPE» son empresas distintas
                 ('HPE', self.hpe), ('HP Inc.', self.hp), ('HPE ProLiant', self.hpe), ('HP EliteBook', self.hp),
                 ('HPEX', None),
                 # por sus textos
                 ('Hewlett Packard Enterprise Development LP', self.hpe), ('acme networks', self.acme),
                 ('Otra marca', None), ('', None), (None, None))
        for texto, esperado in casos:
            with self.subTest(texto):
                self.assertEqual(catalogo.fabricante(texto), esperado)
        # leído una vez para muchas filas
        fabricantes = catalogo.Fabricantes()
        with self.assertNumQueries(0):
            self.assertEqual([catalogo.fabricante(t, fabricantes) for t, _ in casos], [e for _, e in casos])

    def test_por_la_mac(self):
        prefijos = {'00005E': 'Acme Networks, Inc.'}
        self.assertEqual(catalogo.de_la_mac(MAC, prefijos), 'Acme Networks, Inc.')
        self.assertEqual(catalogo.fabricante(catalogo.de_la_mac(MAC, prefijos)), self.acme)
        self.assertEqual(catalogo.de_la_mac('02:00:00:00:00:01', prefijos), '')
        self.assertEqual(catalogo.de_la_mac('', prefijos), '')
        # y en el descubrimiento, si lo detectado no casa
        from descubrimiento.models import EquipoDescubierto
        e = EquipoDescubierto.objects.create(mac=MAC, fabricante_detectado='Desconocida', fuente='escaner')
        c = del_descubrimiento.calcula([e], prefijos=prefijos)[e.pk]
        self.assertEqual((c.fabricante, c.por, c.de_la_mac), (self.acme, 'MAC', 'Acme Networks, Inc.'))

    def test_el_sistema_operativo(self):
        debian = self.d.debian
        exactos = (('windows 11 pro', self.w11_pro), ('Microsoft Windows 11 Pro', self.w11_pro),
                   ('win11pro', self.w11_pro), ('Debian GNU/Linux 13', debian), ('DEBIAN 13', debian),
                   ('Microsoft Windows 11 Pro 23H2', None), ('Windows', None), ('', None))
        for texto, esperado in exactos:
            with self.subTest(texto):
                self.assertEqual(catalogo.sistema_operativo(texto, exacto=True), esperado)
        # sin exacto (lo detectado), además, el más largo por el que empieza, palabra a palabra; los puntos separan
        detectados = (('Microsoft Windows 11 Pro 23H2', self.w11_pro), ('Windows 11 Home', self.w11),
                      ('Debian 13.2', debian), ('Debian GNU/Linux 13 (trixie)', debian), ('Debian 130', None),
                      ('Linux 6.1', None))
        for texto, esperado in detectados:
            with self.subTest(texto):
                self.assertEqual(catalogo.sistema_operativo(texto), esperado)
        # palabra a palabra, también las cifras de una versión: «7.4.1» no es el principio de «7.4.12»
        rama = SistemaOperativo.objects.create(nombre='FortiOS 7.4', familia='firmware')
        corta = SistemaOperativo.objects.create(nombre='FortiOS 7.4.1', familia='firmware')
        larga = SistemaOperativo.objects.create(nombre='FortiOS 7.4.12', familia='firmware')
        for texto, esperado in (('FortiOS 7.4.12 build2900', larga), ('FortiOS 7.4.1 build2463', corta),
                                ('FortiOS 7.4.13 build2933', rama), ('FortiOS 7.4.1', corta),
                                ('FortiOS 7.4.12', larga)):
            with self.subTest(texto):
                self.assertEqual(catalogo.sistema_operativo(texto), esperado)
        self.assertIsNone(catalogo.sistema_operativo('FortiOS 7.4.13', exacto=True))
        # el descubrimiento enseña su nombre o «Sin clasificar»
        self.assertEqual(del_descubrimiento.sistema_operativo('Debian 13.2'), 'Debian 13')
        self.assertEqual(del_descubrimiento.sistema_operativo('Linux 6.1'), catalogo.SIN_CLASIFICAR)
        self.assertEqual(del_descubrimiento.sistema_operativo('  '), '')

    def test_el_descubrimiento_conserva_sus_nombres(self):
        for nombre in ('normaliza', 'FORMAS_JURIDICAS', 'SIN_CLASIFICAR', 'Catalogo', 'textos_de', 'de_la_mac',
                       'sistema_operativo', 'serie_util', 'calcula', 'CAMPO_TEXTOS'):
            self.assertTrue(hasattr(del_descubrimiento, nombre), nombre)
        self.assertEqual(del_descubrimiento.CAMPO_TEXTOS, 'textos')
        self.assertIs(del_descubrimiento.normaliza, catalogo.normaliza)
        self.assertEqual(del_descubrimiento.Catalogo().busca('HPE Inc'), self.hpe)


class Paginas(PruebaWeb):
    def test_lista_filtros_y_ficha_de_los_sistemas(self):
        d = self.d
        nimbo = Fabricante.objects.create(nombre='Nimbo')
        viejo = SistemaOperativo.objects.create(nombre='Firmware Nimbo 2', familia='firmware', fabricante=nimbo,
                                                fin_soporte=timezone.localdate() - timedelta(days=1))
        lista = url_de(SistemaOperativo, 'lista')
        r = self.abre(lista)
        self.assertEqual({o.pk for o in r.context['table'].data}, {d.debian.pk, viejo.pk})
        self.assertContains(r, 'ti-brand-debian')                   # el logo de su marca
        self.assertContains(r, 'ti-cpu-2')                          # el de su familia
        self.assertContains(r, 'title="Sin soporte del fabricante"')
        for filtro, esperado in (('familia=linux', {d.debian.pk}), (f'fabricante={nimbo.pk}', {viejo.pk}),
                                 ('q=gnu', {d.debian.pk})):
            with self.subTest(filtro):
                self.assertEqual({o.pk for o in self.abre(f'{lista}?{filtro}').context['table'].data}, esperado)
        self.assertTrue(viejo.sin_soporte)
        self.assertFalse(d.debian.sin_soporte)
        self.abre(viejo.get_absolute_url())
        # en la ficha del fabricante, sus sistemas operativos en «Relacionado»
        relacionados = {r['texto']: (r['n'], r['url']) for r in self.abre(nimbo.get_absolute_url()).context['relacionados']}
        self.assertEqual(relacionados['Sistemas operativos'], (1, f'{lista}?fabricante={nimbo.pk}'))
        # «Añadir» desde esa lista trae su fabricante
        self.assertContains(self.abre(f'{lista}?fabricante={nimbo.pk}'), f'nuevo/?fabricante={nimbo.pk}')

    def test_el_fabricante_con_lo_nuevo(self):
        r = self.client.post(url_de(Fabricante, 'nuevo'), {
            'nombre': 'Nimbo', 'textos': 'Nimbo Redes,NMB', 'web_soporte': 'https://soporte.example.org',
            'url_garantia': 'https://garantia.example.org/?sn={serie}'})
        self.assertEqual(r.status_code, 302)
        nimbo = Fabricante.objects.get(nombre='Nimbo')
        self.assertEqual(nimbo.textos, 'Nimbo Redes, NMB')
        html = self.abre(nimbo.get_absolute_url()).content.decode()
        self.assertIn('href="https://soporte.example.org" target="_blank" rel="noopener"', html)
        r = self.abre(url_de(Fabricante, 'lista') + '?q=nmb')
        self.assertEqual([o.nombre for o in r.context['table'].data], ['Nimbo'])

    def test_en_el_menu_y_en_ajustes(self):
        catalogos = [e[0] for seccion, _, entradas in secciones() if seccion == 'Catálogos' for e in entradas]
        self.assertEqual(catalogos[catalogos.index('Modelos de equipo') + 1], 'Sistemas operativos')
        r = self.abre(reverse('nucleo:ajustes'))
        self.assertIn(('Sistemas operativos', url_de(SistemaOperativo, 'lista')),
                      [(c['nombre'], c['url']) for c in r.context['catalogos']])

    def test_la_familia_es_obligatoria(self):
        r = self.client.post(url_de(SistemaOperativo, 'nuevo'), {'nombre': 'Rocky Linux 9'})
        self.assertIn('familia', r.context['form'].errors)
        r = self.client.post(url_de(SistemaOperativo, 'nuevo'), {'nombre': 'Rocky Linux 9', 'familia': 'linux'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(SistemaOperativo.objects.get(nombre='Rocky Linux 9').icono(), ('ti-terminal-2', None))


class PermisosDeUsoDiario(PruebaWeb):
    sube, comprueba, huella, filas, importa = (pruebas_importacion.Importar.sube, pruebas_importacion.Importar.comprueba,
                                               pruebas_importacion.Importar.huella, pruebas_importacion.Importar.filas,
                                               pruebas_importacion.Importar.importa)

    def test_crea_fabricantes_y_modelos_sin_cambiarlos(self):
        diario = self.usuario_con_grupo('Uso diario')
        self.assertTrue(diario.has_perms(['maquinas.add_fabricante', 'maquinas.add_modelo']))
        for permiso in ('change_fabricante', 'delete_fabricante', 'change_modelo', 'delete_modelo',
                        'add_sistemaoperativo', 'change_sistemaoperativo'):
            self.assertFalse(diario.has_perm(f'maquinas.{permiso}'), permiso)
        self.assertTrue(diario.has_perm('maquinas.view_sistemaoperativo'))
        lectura = self.usuario_con_grupo('Solo lectura')
        self.assertTrue(lectura.has_perm('maquinas.view_sistemaoperativo'))
        self.assertFalse(lectura.has_perm('maquinas.add_fabricante'))

    def test_la_hoja_de_maquinas_los_crea_de_pasada(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        importacion, analisis = self.comprueba({'Sobremesa': [['Nombre *', 'Fabricante', 'Modelo'],
                                                              ['PC-UD-01', 'Vértice', 'Serie 5']]})
        fila, = self.filas(analisis, 'Sobremesa')
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))
        self.importa(importacion)
        self.assertEqual(str(Maquina.objects.get(nombre='PC-UD-01').modelo), 'Vértice Serie 5')
