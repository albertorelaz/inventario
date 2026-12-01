"""
Pruebas de las máquinas entre las no retiradas, en todas las plantillas que nombran una máquina (importacion.referencias,
Regla.busca_maquina y maquina, real(), ReglaFormulario.busca y exportar.Valores.maquina; la clave de una
máquina es su nombre, único entre las no retiradas, que permite reutilizar los hostnames):
- una celda busca la máquina primero entre las que no están retiradas, después entre las que crea el mismo libro,
  después entre las retiradas (con el aviso «está retirada»; en las automáticas, lo nuevo lo rechaza su formulario,
  que no la ofrece) y, por último, como «Nombre (retirada)»; varias retiradas con el mismo nombre son un error;
- la exportación escribe «Nombre (retirada)» la retirada que se llama como otra en uso, y lo exportado vuelve «Ya
  está», cada fila en su máquina, también en el Excel global;
- sin el estado Retirada, todo como hasta ahora.
Hasta que llegue el estado Retirada (Maquina.RETIRADOS), las pruebas lo ponen con un parche que da por retiradas las
averiadas (con_retiradas()). Las máquinas, con el ORM. Datos inventados (IPs privadas, MACs 02:…).
"""
import contextlib
import csv
import io
import tempfile
from datetime import date
from pathlib import Path
from unittest import mock, skipIf

from django.core.management import call_command
from django.db import connection
from django.db.models import Q
from django.test import TestCase
from openpyxl import load_workbook

from aplicaciones.models import Aplicacion, Despliegue, Software, SoftwareInstalado
from licencias.models import AsignacionLicencia, Licencia
from maquinas.models import MAC, Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import ConsultasFijas, inet
from red.models import DireccionIP

from . import proceso, referencias
from . import valores as v
from .automaticas import ReglaFormulario
from .plantillas import por_clave
from .reglas import Pendiente, ReglaSoftwareInstalado, real
from .tests import excel_con
from .tests_cambios import Cambios


def con_retiradas():
    """(lo que pone las retiradas mientras dura, el estado de una máquina retirada): con el estado Retirada de verdad
    (Maquina.RETIRADOS), nada y 'retirada'; si no, el parche que da por retiradas las averiadas (un estado que hay antes
    y después del estado Retirada) y 'averiada'."""
    if hasattr(Maquina, 'RETIRADOS'):
        return contextlib.nullcontext(), 'retirada'
    return mock.patch.object(Maquina, 'RETIRADOS', Q(estado='averiada'), create=True), 'averiada'


RETIRADA = con_retiradas()[1]


def maquinas(cls):
    """Las máquinas de las pruebas (con el ORM): una «PC-01» retirada y otra en uso que se llama igual (se reutiliza el
    hostname), una retirada sin otra que se llame igual, dos retiradas que se llaman igual y unos switches."""
    crea = Maquina.objects.create
    cls.vieja = crea(nombre='PC-01', tipo='fisica', estado=RETIRADA, num_serie='S-VIEJA')
    cls.nueva = crea(nombre='PC-01', tipo='fisica', num_serie='S-NUEVA')
    cls.sola = crea(nombre='PC-VIEJO', tipo='fisica', estado=RETIRADA)
    cls.dobles = [crea(nombre='PC-DOBLE', tipo='fisica', estado=RETIRADA) for _ in range(2)]
    # el otro extremo de cada enlace (uno por fila: el mismo enlace dos veces se repite)
    cls.switches = [crea(nombre=f'SW-RETIRADAS-{n}', tipo='fisica') for n in range(1, 9)]


# (lo que dice la celda, la máquina que es, si avisa de que está retirada)
BUENAS = [('PC-01', 'nueva', False), ('pc-01', 'nueva', False), ('PC-VIEJO', 'sola', True),
          ('PC-01 (retirada)', 'vieja', True), ('pc-01  (Retirada)', 'vieja', True)]
# (lo que dice la celda, el error)
MALAS = [('PC-DOBLE', 'hay varias máquinas retiradas que se llaman «PC-DOBLE»: cámbiale el nombre a una en su ficha'),
         ('PC-DOBLE (retirada)', 'hay varias máquinas retiradas que se llaman «PC-DOBLE»: cámbiale el nombre a una en su '
                                 'ficha'),
         ('PC-VIEJO (retirada) (retirada)', 'no hay ninguna máquina que se llame «PC-VIEJO (retirada) (retirada)»')]


class ConRetiradas(Cambios):
    """Las retiradas, con el parche mientras dura cada prueba (con_retiradas())."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        maquinas(cls)

    def setUp(self):
        super().setUp()
        self.enterContext(con_retiradas()[0])


class EnLasPlantillasEscritas(ConRetiradas):
    """Cada columna que nombra una máquina, en su plantilla, por la web."""

    def hojas(self):
        """(hoja, cabecera, fila n con el texto, dónde deja la máquina en los datos de la fila, su columna)."""
        wiki, licencia = self.d.wiki, self.d.licencia_perpetua
        uno = lambda x: x                   # noqa: E731
        lista = lambda x: x[0]              # noqa: E731
        return [
            ('Direcciones IP', ['Dirección *', 'Máquina'], lambda n, t: [f'10.20.0.{60 + n}', t], 'maquina', uno,
             'Máquina'),
            ('Software instalado', ['Máquina *', 'Software *', 'Versión'], lambda n, t: [t, f'Programa {n}', '1'],
             'maquina', uno, 'Máquina'),
            ('Despliegues', ['Aplicación *', 'Máquina *', 'Función'], lambda n, t: [wiki.nombre, t, f'Función {n}'],
             'maquina', uno, 'Máquina'),
            ('Asignaciones de licencias', ['Licencia (producto) *', 'Máquina', 'Desde'],
             lambda n, t: [licencia.producto, t, date(2024, 1, n).strftime('%d/%m/%Y')], 'maquina', uno, 'Máquina'),
            ('Certificados', ['Nombre (CN) *', 'Caduca *', 'Instalado en'],
             lambda n, t: [f'maquina-{n}.example.org', '01/01/2030', t], 'maquinas', lista, 'Instalado en'),
            ('Aplicaciones', ['Nombre *', 'Desplegada en'], lambda n, t: [f'APP-MAQUINA-{n}', t], 'despliegues',
             lista, 'Desplegada en'),
            ('Licencias', ['Producto *', 'Asignada a máquinas'], lambda n, t: [f'Licencia de la máquina {n}', t],
             'asignada_a_maquinas', lista, 'Asignada a máquinas'),
            ('Puertos', ['Máquina *', 'Puerto *'], lambda n, t: [t, f'eth{n}'], 'maquina', uno, 'Máquina'),
            ('Tabla de MACs de switch', ['Switch *', 'MAC *'], lambda n, t: [t, f'02:00:5e:10:00:{n:02x}'], 'switch',
             uno, 'Switch'),
            ('Enlaces', ['Equipo A *', 'Equipo B *'], lambda n, t: [t, f'SW-RETIRADAS-{n}'], 'equipo_a', uno,
             'Equipo A'),
        ]

    def test_cada_columna(self):
        textos = [t for t, *_ in BUENAS + MALAS]
        for hoja, cabecera, fila, campo, cual, titulo in self.hojas():
            _, analisis = self.sube({hoja: [cabecera, *(fila(n, t) for n, t in enumerate(textos, start=1))]},
                                    cambios=False)
            filas = dict(zip(textos, self.filas(analisis)))
            for texto, quien, avisa in BUENAS:
                f = filas[texto]
                with self.subTest(hoja=hoja, texto=texto):
                    self.assertEqual(f.estado, 'nueva', f.errores)
                    self.assertEqual(cual(f.datos[campo]), getattr(self, quien))
                    retirada = [a for a in f.avisos if 'está retirada' in a]
                    self.assertEqual(retirada, [f'{titulo}: «{texto}» está retirada.'] if avisa else [])
            for texto, mensaje in MALAS:
                with self.subTest(hoja=hoja, texto=texto):
                    self.assertEqual(filas[texto].estado, 'error')
                    self.assertIn(f'{titulo}: {mensaje}', filas[texto].errores)

    def test_una_maquina_en_asignada_a_personas_es_un_error(self):
        """Retirada o no, una máquina en «Asignada a personas» es un error que dice cuál es su columna."""
        _, analisis = self.sube({'Licencias': [['Producto *', 'Asignada a personas'],
                                               ['Licencia de la retirada', 'PC-VIEJO'],
                                               ['Licencia de la que está en uso', 'PC-01']]}, cambios=False)
        for f, nombre in zip(self.filas(analisis), ('PC-VIEJO', 'PC-01')):
            with self.subTest(nombre):
                self.assertEqual(f.estado, 'error')
                self.assertIn(f'Asignada a personas: no hay ninguna persona con el login, el código o el correo '
                              f'«{nombre}» (Personas) (es el nombre de una máquina: va en «Asignada a máquinas»)', f.errores)

    def test_en_importa_global_no_avisa(self):
        analisis = proceso.Analisis(excel_con({'Software instalado': [['Máquina *', 'Software *', 'Versión'],
                                                                      ['PC-VIEJO', 'Programa de antes', '1']]}),
                                    grande=True, solo=['software-instalado'])
        f, = self.filas(analisis)
        self.assertEqual((f.estado, [a for a in f.avisos if 'retirada' in a]), ('nueva', []), f.errores)
        self.assertEqual(SoftwareInstalado.objects.get(software__nombre='Programa de antes').maquina, self.sola)

    def test_cambiar_a_la_retirada_avisa(self):
        """«Altas y cambios»: el software de la que está en uso, que la fila (por su ID) pasa a la retirada; sale el
        cambio con cómo se escribe cada una, y el aviso, porque esa columna cambia."""
        instalado = SoftwareInstalado.objects.create(maquina=self.nueva, software=self.d.tomcat)
        texto = self.abre(url_de(SoftwareInstalado, 'exportar') + f'?formato=csv&maquina={self.nueva.pk}'
                          ).content.decode('utf-8-sig').replace(';PC-01;', ';PC-01 (retirada);')
        _, analisis = self.sube(csv_=texto, plantilla='software-instalado')
        f, = self.filas(analisis)
        self.assertEqual((f.estado, self.cambios(f), f.avisos),
                         ('cambia', ['Máquina: PC-01 → PC-01 (retirada)'], ['Máquina: «PC-01 (retirada)» está retirada.']),
                         f.errores)
        self.assertEqual(f.existente, instalado)

    def test_las_automaticas_siguen_a_su_formulario(self):
        """Rangos de IPs (el Servidor DHCP), MACs y Accesos: primero entre las que no están retiradas; la retirada (por
        su nombre o como «Nombre (retirada)»), lo que diga su formulario: el de los rangos y el de las MACs no la ofrecen
        para lo nuevo (FormularioBase._sin_retirados)."""
        for hoja, cabecera, fila in (
                ('Rangos de IPs', ['Primera dirección *', 'Última dirección *', 'Uso *', 'Servidor DHCP'],
                 lambda n, t: [f'10.20.1.{10 * n}', f'10.20.1.{10 * n + 5}', 'Reservado', t]),
                ('MACs', ['Dirección MAC *', 'Máquina'], lambda n, t: [f'02:00:5e:20:00:{n:02x}', t]),
                ('Accesos', ['Máquina *', 'Tipo de acceso *', 'URL o dirección *'],
                 lambda n, t: [t, 'Web', f'https://acceso-{n}.example.org'])):
            campo = {'Rangos de IPs': 'servidor_dhcp'}.get(hoja, 'maquina')
            _, analisis = self.sube({hoja: [cabecera, *(fila(n, t) for n, t in enumerate(
                ('PC-01', 'PC-VIEJO', 'PC-01 (retirada)', 'PC-DOBLE'), start=1))]}, cambios=False)
            en_uso, sola, vieja, dobles = self.filas(analisis)
            with self.subTest(hoja=hoja):
                self.assertEqual(en_uso.estado, 'nueva', en_uso.errores)
                self.assertEqual(en_uso.datos['datos'][campo], str(self.nueva.pk))
                for f in (sola, vieja) if hoja != 'Accesos' else ():
                    self.assertEqual(f.estado, 'error')
                    self.assertTrue(any('no se puede elegir' in e for e in f.errores), f.errores)
                self.assertEqual(dobles.estado, 'error')
                self.assertTrue(any('hay varios «PC-DOBLE»' in e for e in dobles.errores), dobles.errores)

    def test_el_leeme_y_la_guia(self):
        from django.conf import settings

        from .excel import REGLAS
        self.assertTrue([r for r in REGLAS if 'entre las que no están retiradas' in r and '«Nombre (retirada)»' in r])
        guia = (Path(settings.BASE_DIR) / 'docs' / 'guia' / 'importar-y-exportar.md').read_text(encoding='utf-8')
        for texto in ('**«Nombre (retirada)»**', '«... está retirada»', 'hay varias máquinas retiradas que se llaman'):
            self.assertIn(texto, guia)

    def test_la_lista_desplegable_sin_las_retiradas(self):
        from .automaticas import valores_de_lista
        valores = valores_de_lista('objetos:maquinas.Maquina')
        self.assertIn('PC-01', valores)
        self.assertNotIn('PC-VIEJO', valores)
        self.assertNotIn('PC-DOBLE', valores)


class LoDelMismoLibro(ConRetiradas):
    """Lo que crea una hoja de máquinas del mismo libro gana a una retirada ya guardada que se llama igual: en la
    revisión de la web las máquinas aún no están guardadas cuando se revisan las hojas que las nombran (Pendiente)."""

    def analisis(self):
        analisis = proceso.Analisis(excel_con({'Software instalado': [['Máquina *', 'Software *'], ['X', 'Y']]}),
                                    solo=['software-instalado'])
        analisis.pendientes['maquina'][v.clave('PC-VIEJO')] = {'nombre': 'PC-VIEJO', 'tipo': 'fisica'}
        return analisis

    def test_en_las_escritas(self):
        regla = ReglaSoftwareInstalado(self.analisis(), por_clave('software-instalado'))
        self.assertEqual(regla.busca_maquina('pc-viejo'), Pendiente('maquina', 'PC-VIEJO'))
        self.assertEqual(regla.busca_maquina('PC-VIEJO', fisica=True), Pendiente('maquina', 'PC-VIEJO'))
        # la que está en uso, antes que la del libro (como hasta ahora); la retirada, como «Nombre (retirada)»
        self.assertEqual(regla.busca_maquina('PC-01'), self.nueva)
        self.assertEqual(regla.busca_maquina('PC-VIEJO (retirada)'), self.sola)
        # al crear, la nueva (no la retirada, que es más antigua)
        nueva = Maquina.objects.create(nombre='PC-VIEJO', tipo='fisica')
        self.assertEqual(real(Pendiente('maquina', 'PC-VIEJO')), nueva)
        Maquina.objects.filter(pk=nueva.pk).delete()
        self.assertEqual(real(Pendiente('maquina', 'PC-VIEJO')), self.sola)

    def test_en_las_automaticas(self):
        regla = ReglaFormulario(self.analisis(), por_clave('rangos-de-ips'))
        campo = regla.formulario.base_fields['servidor_dhcp']
        pendientes = {}
        self.assertEqual(regla.convierte('servidor_dhcp', campo, 'PC-VIEJO', pendientes), '')
        self.assertEqual(pendientes, {'servidor_dhcp': ('maquinas.Maquina', 'PC-VIEJO')})
        # sin la del libro, la retirada (que el formulario no deja poner en lo nuevo)
        self.assertEqual(regla.convierte('servidor_dhcp', campo, 'PC-01 (retirada)', {}), str(self.vieja.pk))
        nueva = Maquina.objects.create(nombre='PC-VIEJO', tipo='fisica')
        self.assertEqual(regla._con_lo_creado({}, pendientes)['servidor_dhcp'], str(nueva.pk))


class LoExportadoVuelve(ConRetiradas):
    """La exportación escribe «PC-01 (retirada)» la retirada que se llama como otra en uso, y lo exportado vuelve «Ya
    está» en los dos modos, cada fila en su máquina (también sin la columna ID: por su máquina y lo demás)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        office = {version: Software.objects.create(nombre='Suite de oficina', version=version)
                  for version in ('2016', '2021')}
        SoftwareInstalado.objects.create(maquina=cls.vieja, software=office['2016'])
        SoftwareInstalado.objects.create(maquina=cls.nueva, software=office['2021'])
        SoftwareInstalado.objects.create(maquina=cls.sola, software=office['2016'])
        # sin la 10.20.0.171 del VRF: sin «Usa VRF» se exporta sin su VRF y sería la misma que la de OFICINAPC042
        DireccionIP.objects.filter(pk=cls.d.ip_vrf.pk).delete()
        cls.licencia = Licencia.objects.create(producto='Licencia de las retiradas')
        AsignacionLicencia.objects.create(licencia=cls.licencia, maquina=cls.vieja, desde=date(2020, 1, 1),
                                          hasta=date(2023, 12, 31))
        AsignacionLicencia.objects.create(licencia=cls.licencia, maquina=cls.nueva, desde=date(2024, 1, 1))
        MAC.objects.create(direccion='02:00:5e:30:00:01', maquina=cls.vieja)
        MAC.objects.create(direccion='02:00:5e:30:00:02', maquina=cls.nueva)
        DireccionIP.objects.create(direccion=inet('10.20.0.81/23'), maquina=cls.vieja)
        DireccionIP.objects.create(direccion=inet('10.20.0.82/23'), maquina=cls.nueva)
        app = Aplicacion.objects.create(nombre='APP-DE-LAS-RETIRADAS')
        Despliegue.objects.create(aplicacion=app, maquina=cls.vieja, funcion='Antes')
        Despliegue.objects.create(aplicacion=app, maquina=cls.nueva, funcion='Ahora')

    # (lista, plantilla, columna de la máquina)
    LISTAS = [(SoftwareInstalado, 'software-instalado', 'Máquina *'),
              (AsignacionLicencia, 'asignaciones-de-licencias', 'Máquina'), (MAC, 'macs', 'Máquina'),
              (DireccionIP, 'direcciones-ip', 'Máquina'), (Despliegue, 'despliegues', 'Máquina *')]

    def exporta(self, modelo):
        texto = self.abre(url_de(modelo, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        return texto, list(csv.DictReader(io.StringIO(texto), delimiter=';'))

    def test_como_sale(self):
        _, filas = self.exporta(SoftwareInstalado)
        self.assertEqual(sorted((f['Máquina *'], f['Versión']) for f in filas if f['Software *'] == 'Suite de oficina'),
                         [('PC-01', '2021'), ('PC-01 (retirada)', '2016'), ('PC-VIEJO', '2016')])
        _, filas = self.exporta(AsignacionLicencia)
        self.assertEqual(sorted((f['Máquina'], f['Desde']) for f in filas
                                if f['Licencia (producto) *'] == 'Licencia de las retiradas'),
                         [('PC-01', '01/01/2024'), ('PC-01 (retirada)', '01/01/2020')])
        _, filas = self.exporta(Aplicacion)
        app = next(f for f in filas if f['Nombre *'] == 'APP-DE-LAS-RETIRADAS')
        self.assertEqual(app['Desplegada en'], 'PC-01, PC-01 (retirada)')
        # en la licencia, solo las vigentes
        _, filas = self.exporta(Licencia)
        licencia = next(f for f in filas if f['Producto *'] == 'Licencia de las retiradas')
        self.assertEqual(licencia['Asignada a máquinas'], 'PC-01')

    def test_vuelve_ya_esta(self):
        def sin_id(texto):
            return '\r\n'.join(linea.partition(';')[2] for linea in texto.split('\r\n'))
        for modelo, plantilla, columna in self.LISTAS:
            texto, exportadas = self.exporta(modelo)
            self.assertIn('PC-01 (retirada)', [f[columna] for f in exportadas], plantilla)
            for cambios in (False, True):
                for con_id in (True, False):
                    with self.subTest(plantilla=plantilla, cambios=cambios, con_id=con_id):
                        _, analisis = self.sube(csv_=texto if con_id else sin_id(texto), plantilla=plantilla,
                                                cambios=cambios)
                        filas = self.filas(analisis)
                        self.assertEqual(len(filas), len(exportadas))
                        self.assertEqual({f.estado for f in filas}, {'existe'},
                                         [(f.errores, [str(c) for c in f.cambios]) for f in filas])
                        self.assertEqual([a for f in filas for a in f.avisos if 'retirada' in a], [])
                        # cada fila, en su máquina
                        for f in filas:
                            if 'datos' in f.datos:          # la de una automática: los datos de su formulario
                                self.assertEqual(f.datos['datos'].get('maquina') or None,
                                                 f.existente.maquina_id and str(f.existente.maquina_id))
                            else:
                                self.assertEqual(f.datos['maquina'], f.existente.maquina)

    def test_desplegada_en_por_cual_es(self):
        """«Desplegada en» solo añade: la aplicación desplegada en la retirada no está en la que está en uso, aunque se
        llamen igual (se compara cuál es, no su nombre)."""
        app = Aplicacion.objects.create(nombre='APP-EN-LA-VIEJA')
        Despliegue.objects.create(aplicacion=app, maquina=self.vieja)
        importacion, analisis = self.sube({'Aplicaciones': [['Nombre *', 'Desplegada en'], ['APP-EN-LA-VIEJA', 'PC-01']]})
        f, = self.filas(analisis)
        self.assertEqual((f.estado, self.cambios(f)),
                         ('cambia', ['Desplegada en: PC-01 (retirada) → PC-01 (retirada), PC-01']), f.errores)
        self.importa(importacion)
        self.assertEqual(sorted(d.maquina_id for d in app.despliegues.all()), sorted([self.vieja.pk, self.nueva.pk]))


@skipIf(hasattr(Maquina, 'RETIRADOS'), 'con el estado Retirada, siempre hay retiradas')
class SinElEstadoRetirada(Cambios):
    """Sin Maquina.RETIRADOS (sin el parche), ninguna cuenta como retirada: todo como hasta ahora."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        maquinas(cls)
        SoftwareInstalado.objects.create(maquina=cls.vieja, software=cls.d.tomcat)

    def test_como_hasta_ahora(self):
        self.assertIsNone(referencias.retiradas())
        _, analisis = self.sube({'Software instalado': [['Máquina *', 'Software *', 'Versión'],
                                                        ['PC-01', 'Programa', '1'], ['PC-VIEJO', 'Programa', '1'],
                                                        ['PC-01 (retirada)', 'Programa', '1']]}, cambios=False)
        varias, sola, con_retirada = self.filas(analisis)
        self.assertEqual(varias.errores, ['Máquina: hay varias máquinas que se llaman «PC-01»'])
        self.assertEqual((sola.estado, sola.datos['maquina'], [a for a in sola.avisos if 'retirada' in a]),
                         ('nueva', self.sola, []))
        self.assertEqual(con_retirada.errores, ['Máquina: no hay ninguna máquina que se llame «PC-01 (retirada)»'])
        texto = self.abre(url_de(SoftwareInstalado, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.assertNotIn('(retirada)', texto)


class ExportarSinConsultasDeMas(ConsultasFijas):
    """Con retiradas que se llaman como otras en uso, lo exportado que nombra máquinas no hace más consultas con más
    filas (las retiradas que se llaman como otra salen con dos consultas por exportación)."""

    def setUp(self):
        super().setUp()
        self.enterContext(con_retiradas()[0])

    def crea(self, desde, cuantas):
        licencia = Licencia.objects.get_or_create(producto='Licencia de las pruebas')[0]
        for i in range(desde, desde + cuantas):
            vieja = Maquina.objects.create(nombre=f'PC-{i}', estado=RETIRADA)
            nueva = Maquina.objects.create(nombre=f'PC-{i}')
            software = Software.objects.create(nombre=f'Programa {i}', version='1')
            for m in (vieja, nueva):
                SoftwareInstalado.objects.create(maquina=m, software=software)
                AsignacionLicencia.objects.create(licencia=licencia, maquina=m)
                DireccionIP.objects.create(direccion=inet(f'10.40.{i}.{m.pk % 250 + 1}/16'), maquina=m)
                MAC.objects.create(direccion=f'02:00:5e:40:{i:02x}:{m.pk % 250:02x}', maquina=m)

    def test_exportar(self):
        urls = [url_de(m, 'exportar') + '?formato=csv'
                for m in (SoftwareInstalado, AsignacionLicencia, DireccionIP, MAC, Licencia)]
        self.no_crecen(urls, self.crea)
        for url in urls:
            self.assertIn('PC-0 (retirada)', self.abre(url).content.decode('utf-8-sig'), url)


def vacia(instalacion):
    """Borra lo que no venía con la instalación (las restricciones se comprueban al acabar), como en IdaYVuelta."""
    with connection.cursor() as cursor:
        cursor.execute('SET CONSTRAINTS ALL DEFERRED')
        for m, pks in instalacion.items():
            cursor.execute(f'DELETE FROM {m._meta.db_table} WHERE NOT ({m._meta.pk.column} = ANY(%s))', [pks])


def en_su_maquina(prueba, esperado):
    """Cada máquina con su software instalado (y la retirada, aún retirada) después de exporta_global e importa_global:
    {nº de serie: (nombre, retirada, [(software, versión)])}. El volcado de IdaYVuelta compara por el nombre y no las
    distingue. Hoy exporta_global renombra con « (2)» la segunda que se llama igual (REPETIDOS); si solo mira las que no
    están retiradas, se llaman igual y las demás hojas nombran la retirada «Nombre (retirada)»: vale en los dos casos."""
    for num_serie, (nombre, retirada, software) in esperado.items():
        maquina = Maquina.objects.get(num_serie=num_serie)
        prueba.assertIn(maquina.nombre, (nombre, f'{nombre} (2)'))
        prueba.assertEqual(Maquina.objects.filter(referencias.retiradas(), pk=maquina.pk).exists(), retirada, num_serie)
        prueba.assertEqual(sorted(SoftwareInstalado.objects.filter(maquina=maquina)
                                  .values_list('software__nombre', 'software__version')), sorted(software), num_serie)


# una retirada y otra en uso que se llaman igual (se reutiliza el hostname), cada una con su software instalado:
# {nº de serie: (nombre, retirada, [(software, versión)])}. También en IdaYVuelta, con el estado Retirada
REUSADO = 'Suite de las reusadas'
REUSADAS = {'S-REUSADO-ANTES': ('PC-HOSTNAME-REUSADO', True, [(REUSADO, '2016')]),
            'S-REUSADO-AHORA': ('PC-HOSTNAME-REUSADO', False, [(REUSADO, '2021')])}


class IdaYVueltaConRetiradas(TestCase):
    """exporta_global, la base vaciada (como recién instalada) e importa_global: una retirada y otra en uso que se
    llaman igual, cada una con su software instalado y su IP, vuelven cada una con lo suyo."""
    ESPERADO = REUSADAS
    IPS = {'S-REUSADO-ANTES': '10.20.0.91', 'S-REUSADO-AHORA': '10.20.0.92'}

    @classmethod
    def setUpTestData(cls):
        from .tests_global import tablas
        instalacion = {m: list(m._default_manager.values_list('pk', flat=True)) for m in tablas(todas=True)}
        for num_serie, (nombre, retirada, software) in cls.ESPERADO.items():
            maquina = Maquina.objects.create(nombre=nombre, tipo='fisica', num_serie=num_serie,
                                             **({'estado': RETIRADA} if retirada else {}))
            for nombre_software, version in software:
                SoftwareInstalado.objects.create(maquina=maquina, software=Software.objects.create(
                    nombre=nombre_software, version=version))
            DireccionIP.objects.create(direccion=inet(f'{cls.IPS[num_serie]}/23'), maquina=maquina)
        carpeta = tempfile.TemporaryDirectory()
        cls.addClassCleanup(carpeta.cleanup)
        cls.fichero = str(Path(carpeta.name) / 'todo.xlsx')
        with con_retiradas()[0]:
            call_command('exporta_global', cls.fichero, stdout=io.StringIO())
        vacia(instalacion)

    def test_cada_una_con_lo_suyo(self):
        # en la hoja del software instalado, cada una escrita de otra forma
        libro = load_workbook(self.fichero, read_only=True)
        filas = list(libro['Software instalado'].iter_rows(values_only=True))
        libro.close()
        self.assertEqual(len({f[filas[0].index('Máquina *')] for f in filas[1:]}), 2)
        with con_retiradas()[0]:
            call_command('importa_global', self.fichero, stdout=io.StringIO(), stderr=io.StringIO())
            en_su_maquina(self, self.ESPERADO)
        for num_serie, ip in self.IPS.items():
            self.assertEqual([str(i.direccion.ip) for i in DireccionIP.objects.filter(maquina__num_serie=num_serie)],
                             [ip])
