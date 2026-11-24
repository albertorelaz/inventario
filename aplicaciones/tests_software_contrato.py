"""
Pruebas del software: la columna «Licencia» de su
plantilla («Producto» o «Producto · contrato»: con el producto solo y varias licencias, la que no tiene contrato, con
aviso; error con las opciones solo si ninguna está sin contrato; también con las licencias de la hoja Licencias del
mismo libro), su exportación y su lista desplegable; las reglas del catálogo y del software de cada máquina con el
contrato del motor (la fila que ya está deja sus datos); y el aviso del software sin soporte en la ficha de la
máquina, solo para quien puede ver el catálogo de software. Licencias y fabricantes inventados («Suite ofimática E3»,
«Acme») y software con su nombre real.
"""
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from django.utils import timezone

from importacion import excel
from importacion.plantillas import POR_CLAVE, todas
from importacion.reglas import LicenciaNueva, Nuevo, licencia_real
from importacion.tests import excel_con
from licencias.models import Licencia
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb
from ubicaciones.tests_sedes import sin_ids

from .filtros import SoftwareInstaladoFiltro
from .models import Software, SoftwareInstalado, sin_soporte_en
from .tests_software_importar import ConImportar


def titulo(plantilla, campo):
    """El título de una columna (las pruebas la buscan por él, no por su posición)."""
    return next(c.titulo for c in POR_CLAVE[plantilla].columnas if c.campo == campo)


def cabecera(plantilla, *campos):
    return [titulo(plantilla, c) for c in campos]


class ConLicencias(ConImportar):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        crea = Licencia.objects.create
        cls.suite = crea(producto='Suite ofimática E3')
        cls.suite_contrato = crea(producto='Suite ofimática E3', contrato='EXP-2026-0201')
        cls.antivirus_1 = crea(producto='Antivirus Acme', contrato='EXP-2026-0301')
        cls.antivirus_2 = crea(producto='Antivirus Acme', contrato='EXP-2026-0302')
        cls.copias = crea(producto='Copias Acme', contrato='EXP-2026-0401')

    def software(self, *filas):
        texto = ';'.join(cabecera('software', 'nombre', 'version', 'licencia')) + '\r\n'
        return self.csv(texto + ''.join(f'{f}\r\n' for f in filas), 'software')

    def libro(self, licencias, software):
        return self.revisa(excel_con({
            'Licencias': [cabecera('licencias', 'producto', 'contrato'), *licencias],
            'Software': [cabecera('software', 'nombre', 'version', 'licencia'), *software]}), nombre='inventario.xlsx')


class ColumnaLicencia(ConLicencias):
    def test_con_las_del_inventario(self):
        importacion, filas, r = self.software(
            'Office;2024;Suite ofimática E3',                    # dos, una sin contrato: esa, con aviso
            'Office;2021;suite ofimática e3 · exp-2026-0201',    # la del contrato (sin mayúsculas)
            'Windows Defender;1;Antivirus Acme',                # dos, las dos con contrato: error con las opciones
            'Windows Defender;2;Antivirus Acme · EXP-2026-0302',
            'Bacula;15;Copias Acme',                            # una sola, con contrato: por su producto
            'Bacula;13;Copias Acme · EXP-2026-0401',            # o con él
            'Veeam;12;Suite ofimática E3 ·',                    # el contrato vacío, escrito
            'Veeam;13;Antivirus Acme · EXP-2026-9999')          # ese contrato no es de ninguna
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'error', 'nueva', 'nueva', 'nueva', 'nueva',
                                                     'error'])
        self.assertEqual(filas[0].avisos, ['Hay más licencias «Suite ofimática E3»: se usa la que no tiene contrato.'])
        self.assertFalse(any(f.avisos for f in filas[1:]))
        self.assertEqual(filas[2].errores, ['Licencia: hay varias licencias «Antivirus Acme»: escribe «Antivirus Acme '
                                            '· EXP-2026-0301» o «Antivirus Acme · EXP-2026-0302»'])
        self.assertEqual(filas[7].errores, ['Licencia: no existe la licencia «Antivirus Acme · EXP-2026-9999» '
                                            '(Licencias)'])
        self.assertEqual(self.importa(importacion, r)['creadas'], 6)
        licencias = {str(s): s.licencia for s in Software.objects.filter(nombre__in=['Office', 'Windows Defender',
                                                                                     'Bacula', 'Veeam'])}
        self.assertEqual(licencias, {'Office 2024': self.suite, 'Office 2021': self.suite_contrato,
                                     'Windows Defender 2': self.antivirus_2, 'Bacula 15': self.copias,
                                     'Bacula 13': self.copias, 'Veeam 12': self.suite})

    def test_varias_sin_contrato_ya_no_puede_haber(self):
        """Dos del mismo producto sin contrato chocan con la clave de la licencia: la base no
        las deja, también si solo cambian las mayúsculas."""
        with transaction.atomic(), self.assertRaises(IntegrityError):
            Licencia.objects.create(producto='suite ofimática e3', puestos=5)

    def test_con_las_de_la_hoja_licencias_del_mismo_libro(self):
        licencias = [['Suite Acme Pro', 'EXP-1'], ['Suite Acme Pro', 'EXP-2'], ['Suite Acme Pro', ''],
                     ['Gestor Acme', 'EXP-3'], ['Gestor Acme', 'EXP-4'], ['Antivirus Acme', '']]
        software = [['Uno', '1', 'Suite Acme Pro'],             # tres en la hoja, una sin contrato
                    ['Dos', '1', 'suite acme pro · exp-2'],
                    ['Tres', '1', 'Gestor Acme'],               # dos en la hoja, con contrato
                    ['Cuatro', '1', 'Gestor Acme · EXP-4'],
                    ['Cinco', '1', 'Antivirus Acme']]           # dos en el inventario con contrato y una en la hoja
        _, filas, _ = self.libro(licencias, software)
        uno, dos, tres, cuatro, cinco = filas[len(licencias):]
        self.assertEqual([f.estado for f in filas], ['nueva'] * 8 + ['error', 'nueva', 'nueva'])
        self.assertEqual((uno.datos['licencia'], uno.avisos),
                         (LicenciaNueva('Suite Acme Pro'), ['Hay más licencias «Suite Acme Pro»: se usa la que no tiene '
                                                            'contrato.']))
        self.assertEqual((dos.datos['licencia'], dos.avisos), (LicenciaNueva('Suite Acme Pro', 'EXP-2'), []))
        self.assertEqual(tres.errores, ['Licencia: hay varias licencias «Gestor Acme»: escribe «Gestor Acme · EXP-3» o '
                                        '«Gestor Acme · EXP-4»'])
        self.assertEqual(cuatro.datos['licencia'], LicenciaNueva('Gestor Acme', 'EXP-4'))
        self.assertEqual((cinco.datos['licencia'], cinco.avisos),
                         (LicenciaNueva('Antivirus Acme'), ['Hay más licencias «Antivirus Acme»: se usa la que no '
                                                            'tiene contrato.']))
        # sin la fila con error (un Excel de varias hojas es todo o nada), se importa: cada software con la suya
        importacion, filas, r = self.libro(licencias, [f for f in software if f[0] != 'Tres'])
        self.assertEqual(self.importa(importacion, r)['creadas'], 10)
        self.assertEqual({s.nombre: (s.licencia.producto, s.licencia.contrato)
                          for s in Software.objects.filter(version='1').select_related('licencia')},
                         {'Uno': ('Suite Acme Pro', ''), 'Dos': ('Suite Acme Pro', 'EXP-2'),
                          'Cuatro': ('Gestor Acme', 'EXP-4'), 'Cinco': ('Antivirus Acme', '')})

    def test_la_de_la_hoja_que_no_se_crea(self):
        with self.assertRaisesMessage(Exception, 'No se ha creado la licencia «Suite Acme Pro · EXP-9», que venía en '
                                                 'este mismo Excel: mira su fila.'):
            licencia_real(LicenciaNueva('Suite Acme Pro', 'EXP-9'))
        self.assertEqual(licencia_real(LicenciaNueva('suite ofimática e3', 'exp-2026-0201')), self.suite_contrato)
        self.assertEqual(licencia_real(self.copias), self.copias)

    def test_exportacion_y_lista_desplegable(self):
        for nombre, licencia in (('Office', self.suite), ('Windows Defender', self.antivirus_2),
                                 ('Bacula', self.copias)):
            Software.objects.create(nombre=nombre, version='2026', licencia=licencia)
        texto = self.abre(url_de(Software, 'exportar') + '?formato=csv&q=2026').content.decode('utf-8-sig')
        columna = texto.splitlines()[0].split(';').index(titulo('software', 'licencia'))
        self.assertEqual(sorted(fila.split(';')[columna] for fila in texto.splitlines()[1:]),
                         ['Antivirus Acme · EXP-2026-0302', 'Copias Acme', 'Suite ofimática E3'])
        # se vuelve a importar tal cual (en «Solo altas», «Ya está» sin los avisos de lo que haría si fuera nueva), y sin
        # el ID (sin_ids), por su nombre y versión
        _, filas, _ = self.csv(sin_ids(texto), 'software')
        self.assertEqual(sorted((f.estado, f.errores, f.avisos) for f in filas),
                         [('existe', [], []), ('existe', [], []), ('existe', [], [])])
        self.assertEqual({f.existente.licencia for f in filas}, {self.suite, self.antivirus_2, self.copias})
        # la lista desplegable, igual (sin repetir: cada una se puede elegir)
        self.assertEqual(next(c for c in POR_CLAVE['software'].columnas if c.campo == 'licencia').lista, 'licencia')
        lista = excel.listas(todas())['licencia']
        for valor in ('Suite ofimática E3', 'Suite ofimática E3 · EXP-2026-0201', 'Antivirus Acme · EXP-2026-0301',
                      'Antivirus Acme · EXP-2026-0302', 'Copias Acme', 'Visio 2021'):
            self.assertIn(valor, lista)
        self.assertNotIn('Antivirus Acme', lista)
        self.assertEqual(len(lista), len(set(lista)))


class ReglasConElContrato(ConLicencias):
    """La fila que ya está deja sus datos con el objeto entero (lo que cambiará «Altas y cambios», del motor)."""

    def test_el_software_que_ya_esta(self):
        texto = ';'.join(cabecera('software', 'nombre', 'version', 'fabricante', 'fin_soporte', 'licencia',
                                  'etiquetas', 'comentarios'))
        _, filas, _ = self.csv(f'{texto}\r\ntomcat;9.0.85;Acme;31/03/2027;Suite ofimática E3 · EXP-2026-0201;'
                               f'Informática;Del servidor web\r\n', 'software')
        fila, = filas
        self.assertEqual((fila.estado, fila.existente, fila.por), ('existe', self.d.tomcat, 'el mismo nombre y versión'))
        objeto = fila.datos['objeto']
        self.assertIsNone(objeto.pk)
        self.assertEqual((objeto.nombre, objeto.version, objeto.fin_soporte, objeto.licencia, objeto.comentarios),
                         ('tomcat', '9.0.85', date(2027, 3, 31), self.suite_contrato, 'Del servidor web'))
        self.assertEqual((fila.datos['fabricante'], fila.datos['licencia'], fila.datos['etiquetas']),
                         (Nuevo('Acme'), self.suite_contrato, [self.d.etiqueta]))
        self.d.tomcat.refresh_from_db()
        self.assertIsNone(self.d.tomcat.fin_soporte)                     # lo que ya está no se toca (todavía)

    def test_el_software_de_una_maquina_que_ya_esta(self):
        texto = ';'.join(cabecera('software-instalado', 'maquina', 'software', 'version', 'desde', 'comentarios'))
        _, filas, _ = self.csv(f'{texto}\r\nSRV-WEB;Tomcat;9.0.85;01/02/2026;Lo puso el script\r\n',
                               'software-instalado')
        fila, = filas
        self.assertEqual((fila.estado, fila.existente), ('existe', self.d.software_vm))
        objeto = fila.datos['objeto']
        self.assertEqual((objeto.pk, objeto.maquina, objeto.software, objeto.desde, objeto.comentarios, objeto.origen),
                         (None, self.d.vm, self.d.tomcat, date(2026, 2, 1), 'Lo puso el script', 'importacion'))
        self.assertEqual((fila.datos['maquina'], fila.datos['software']), (self.d.vm, self.d.tomcat))

    def test_software_y_maquina_como_valores_fijos_de_su_lista(self):
        self.assertEqual(SoftwareInstaladoFiltro.INICIALES, ('software', 'maquina'))
        self.assertEqual(set(SoftwareInstaladoFiltro.OCULTOS), {'software', 'maquina'})
        lista = url_de(SoftwareInstalado, 'lista')
        r = self.abre(f'{lista}?software={self.d.tomcat.pk}&maquina={self.d.vm.pk}')
        self.assertEqual([i.pk for i in r.context['table'].data], [self.d.software_vm.pk])
        self.assertIn(f'software={self.d.tomcat.pk}', r.context['url_nuevo'])
        self.assertIn(f'maquina={self.d.vm.pk}', r.context['url_nuevo'])


class SinSoporte(PruebaWeb):
    """En la ficha de la máquina, el software instalado sin soporte, el que lleva más tiempo sin él primero."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        hoy, d = timezone.localdate(), cls.d
        cls.viejo = Software.objects.create(nombre='Windows Server', version='2012 R2', fin_soporte=hoy - timedelta(900))
        cls.tomcat8 = Software.objects.create(nombre='Tomcat', version='8.5', fin_soporte=hoy - timedelta(200))
        for s in (cls.viejo, cls.tomcat8,
                  Software.objects.create(nombre='PostgreSQL', version='17', fin_soporte=hoy + timedelta(1000)),
                  Software.objects.create(nombre='Nginx', version='1.26')):
            SoftwareInstalado.objects.create(maquina=d.vm, software=s)
        Software.objects.filter(pk=d.tomcat.pk).update(fin_soporte=hoy)          # hoy aún lo tiene
        SoftwareInstalado.objects.create(maquina=d.esxi, software=cls.tomcat8)

    def test_lo_ve_quien_puede_ver_el_catalogo(self):
        self.assertEqual([i.software for i in sin_soporte_en(self.d.vm)], [self.viejo, self.tomcat8])
        r = self.abre(self.d.vm.get_absolute_url())
        self.assertEqual([i.software for i in r.context['sin_soporte']], [self.viejo, self.tomcat8])
        texto = r.content.decode()
        self.assertIn('Software sin soporte del fabricante:', texto)
        self.assertLess(texto.index('Windows Server 2012 R2</a>'), texto.index('Tomcat 8.5</a>'))
        self.assertNotIn('PostgreSQL 17</a>', texto)
        self.assertIn(f'href="{self.viejo.get_absolute_url()}"', texto)

    def test_sin_ese_permiso_no_sale(self):
        usuario = get_user_model().objects.create_user('solo.maquinas', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_maquina'))
        self.client.force_login(usuario)
        r = self.abre(self.d.vm.get_absolute_url())
        self.assertEqual(r.context['sin_soporte'], [])
        self.assertNotContains(r, 'Software sin soporte')
        usuario.user_permissions.add(Permission.objects.get(codename='view_software'))
        self.client.force_login(get_user_model().objects.get(pk=usuario.pk))
        self.assertContains(self.abre(self.d.vm.get_absolute_url()), 'Software sin soporte del fabricante:')

    def test_sin_software_sin_soporte_no_sale(self):
        r = self.abre(self.d.pc.get_absolute_url())
        self.assertEqual(r.context['sin_soporte'], [])
        self.assertNotContains(r, 'Software sin soporte')
        self.assertContains(self.abre(self.d.esxi.get_absolute_url()), 'Tomcat 8.5</a> (desde el')
