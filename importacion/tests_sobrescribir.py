"""
Pruebas de subir el Excel entero a una instalación que ya tiene datos: «Fusionar» (añadir y actualizar, con la revisión
de cada cambio, todo o nada) y «Sobrescribir» (solo un administrador, con una confirmación escrita, la copia cifrada
antes y el borrado y la importación en la misma transacción), en importa_global y en la página de importar; que un error
no borra ni cambia nada; la copia cifrada (copia.py, de verdad con pg_dump y gpg) y qué se vacía
(sobrescribir.que_se_borra).
"""
import atexit
import io
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import models
from django.test import TestCase, override_settings
from django.test.utils import isolate_apps
from django.urls import reverse
from openpyxl import load_workbook

from escaner.models import Aviso, EstadoSegmento
from licencias.models import Licencia
from maquinas.models import CategoriaMaquina, Fabricante, Maquina
from nucleo.historial import modelo_eventos
from nucleo.models import Ajustes, CampoPersonalizado, Nota
from nucleo.pruebas import Datos, PruebaWeb
from personas.models import Contacto
from red.models import VRF
from ubicaciones.models import Sede, TipoUbicacion

from . import copia, segundo_plano, sobrescribir
from . import tests as pruebas
from .models import Importacion
from .pruebas import PorLaCola
from .reglas import ReglaLicencia, ReglaMaquina
from .sobrescribir import CONFIRMACION
from .tests_global import IdaYVuelta, columna, cuenta, diferencias, volcado

CONTRASENA = 'Prueba de sobrescribir 77'
_LLAVE = []


def llave():
    """(llavero, clave pública): una clave de las copias para las pruebas, la misma en todo el proceso (crearla tarda
    unos segundos). En la carpeta temporal del sistema: el agente de gpg pone su socket en el llavero (108 caracteres
    como mucho). Su agente se para al acabar el proceso (pararlo entre una prueba y otra deja a la siguiente, a veces,
    con el que se está parando)."""
    if not _LLAVE:
        carpeta = Path(tempfile.mkdtemp(prefix='inv-sob-'))
        llavero = carpeta / 'llavero'
        atexit.register(shutil.rmtree, carpeta, True)
        atexit.register(subprocess.run, ['gpgconf', '--homedir', str(llavero), '--kill', 'all'], capture_output=True,
                        check=False)
        llavero.mkdir(mode=0o700)
        gpg = ['gpg', '--homedir', str(llavero), '--batch']
        subprocess.run([*gpg, '--pinentry-mode', 'loopback', '--passphrase-fd', '0', '--quick-gen-key',
                        'Copias del inventario', 'future-default', 'default', 'never'],
                       input=CONTRASENA.encode(), capture_output=True, check=True)
        publica = carpeta / 'clave-publica.asc'
        publica.write_bytes(subprocess.run([*gpg, '--armor', '--export', 'Copias del inventario'], capture_output=True,
                                           check=True).stdout)
        _LLAVE.extend([llavero, publica])
    return _LLAVE


def abre(fichero):
    """Lo que hay dentro de una copia cifrada (con la clave privada y su contraseña)."""
    llavero, _ = llave()
    r = subprocess.run(['gpg', '--homedir', str(llavero), '--batch', '--pinentry-mode', 'loopback', '--passphrase-fd',
                        '0', '--decrypt', str(fichero)], input=CONTRASENA.encode(), capture_output=True)
    if r.returncode:
        raise AssertionError(f'gpg no la abre: {r.stderr.decode(errors="replace")}')
    return r.stdout


def tablas_de(volcado_pg):
    """Las tablas de un pg_dump -Fc (pg_restore --list)."""
    r = subprocess.run(['pg_restore', '--list'], input=volcado_pg, capture_output=True, check=True)
    return set(re.findall(r'TABLE DATA public (\S+) ', r.stdout.decode()))


class ConCopias:
    """Cada prueba, con la clave de las copias y su propia carpeta para ellas (self.copias)."""

    def setUp(self):
        super().setUp()
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.copias = Path(carpeta.name)
        ajustes = override_settings(INVENTARIO_COPIAS_CLAVE_PUBLICA=str(llave()[1]), INVENTARIO_COPIAS_CARPETA=carpeta.name)
        ajustes.enable()
        self.addCleanup(ajustes.disable)

    def hechas(self):
        return sorted(self.copias.iterdir())


# ------------------------------------------------------------------ la copia cifrada (copia.py)
class CopiaCifrada(ConCopias, TestCase):

    def test_lo_que_falta(self):
        self.assertEqual(copia.falta(), '')
        malas = self.copias / 'no-esta'
        for ajustes, texto in (({'INVENTARIO_COPIAS_CLAVE_PUBLICA': ''}, 'falta INVENTARIO_COPIAS_CLAVE_PUBLICA en el .env'),
                               ({'INVENTARIO_COPIAS_CLAVE_PUBLICA': str(malas)},
                                f'no se puede leer la clave pública de las copias ({malas}'),
                               ({'INVENTARIO_COPIAS_CARPETA': ''}, 'falta INVENTARIO_COPIAS_CARPETA en el .env'),
                               ({'INVENTARIO_COPIAS_CARPETA': str(malas)},
                                f'no se puede escribir en la carpeta de las copias ({malas}')):
            with self.subTest(ajustes=ajustes), override_settings(**ajustes):
                self.assertIn(texto, copia.falta())
                with self.assertRaisesMessage(copia.SinCopia, texto):
                    copia.haz()
        sin = shutil.which
        with mock.patch('importacion.copia.shutil.which', lambda p: None if p == 'pg_dump' else sin(p)):
            self.assertEqual(copia.falta(), 'falta pg_dump en el servidor de la aplicación')
        self.assertEqual(self.hechas(), [])

    def test_se_abre_con_la_clave_y_su_contrasena(self):
        fichero = copia.haz()
        self.assertEqual(self.hechas(), [fichero])         # sin .parcial
        self.assertRegex(fichero.name, r'^inventario_antes_de_sobrescribir_\d{8}_\d{6}\.dump\.gpg$')
        self.assertEqual(fichero.stat().st_mode & 0o777, 0o600)
        self.assertFalse(fichero.read_bytes().startswith(b'PGDMP'))        # cifrada
        dentro = abre(fichero)
        self.assertTrue(dentro.startswith(b'PGDMP'))
        self.assertTrue({'maquinas_maquina', 'auth_user', 'nucleo_ajustes', 'maquinas_maquinaevent'} <= tablas_de(dentro))

    def test_dos_en_el_mismo_segundo(self):
        with mock.patch('importacion.copia.timezone.localtime', return_value=datetime(2026, 11, 23, 9, 30)):
            una, otra = copia.haz(), copia.haz()
        self.assertEqual((una.name, otra.name), ('inventario_antes_de_sobrescribir_20261123_093000.dump.gpg',
                                                 'inventario_antes_de_sobrescribir_20261123_093000_2.dump.gpg'))

    def test_si_falla_no_queda_nada(self):
        mala = copia._pg_dump()
        mala[0][mala[0].index('--dbname') + 1] = 'no_existe_esta_base'
        with mock.patch('importacion.copia._pg_dump', return_value=mala), \
                self.assertRaisesMessage(copia.SinCopia, 'pg_dump ha fallado o ha salido vacío: '):
            copia.haz()
        rota = self.copias / 'rota.asc'
        rota.write_text('no es una clave')
        with override_settings(INVENTARIO_COPIAS_CLAVE_PUBLICA=str(rota)), \
                self.assertRaisesMessage(copia.SinCopia, 'gpg no ha podido cifrar la copia'):
            copia.haz()
        self.assertEqual(self.hechas(), [rota])


# ------------------------------------------------------------------ qué se vacía (sobrescribir.que_se_borra)
class LoQueSeBorra(TestCase):

    def test_las_tablas_de_la_aplicacion(self):
        borrar, donde, anular = sobrescribir.que_se_borra()
        etiquetas = {m._meta.label for m in borrar}
        self.assertTrue({'maquinas.Maquina', 'ubicaciones.Sede', 'personas.Contacto', 'licencias.Licencia', 'red.VRF',
                         'nucleo.CampoPersonalizado', 'maquinas.Maquina_etiquetas', 'escaner.EstadoSegmento'}
                        <= etiquetas)
        self.assertTrue({'prestamos.Prestamo', 'prestamos.LineaMovil', 'prestamos.LineaMovil_etiquetas'} <= etiquetas)
        # lo que se queda: las cuentas, los Ajustes, las notas, las importaciones, el historial, lo de serie y lo del
        # escáner que no apunta al inventario
        self.assertFalse(etiquetas & {'auth.User', 'auth.Group', 'nucleo.Ajustes', 'nucleo.Nota',
                                      'importacion.Importacion', 'pghistory.Context', 'nucleo.MaquinaEvent',
                                      'maquinas.CategoriaMaquina', 'ubicaciones.TipoUbicacion', 'escaner.Aviso',
                                      'perifericos.TipoPeriferico'})
        self.assertEqual(donde, {})
        # lo que no va a Nagios se vacía con el inventario (apunta a sus filas)
        self.assertTrue({'nucleo.MaquinaFueraDeNagios', 'nucleo.PuertoFueraDeNagios', 'nucleo.UrlFueraDeNagios',
                         'nucleo.CertificadoFueraDeNagios'} <= etiquetas)
        # los avisos del escáner se quedan, sin su fila de la cola de equipos descubiertos (red-auto); los Ajustes,
        # sin el servidor de Nagios guardado
        self.assertEqual({m._meta.label: [f.name for f in c] for m, c in anular.items()},
                         {'escaner.Aviso': ['equipo_descubierto'], 'nucleo.Ajustes': ['nagios_servidor']})

    @isolate_apps('importacion')
    def test_lo_que_apunta_al_inventario(self):
        class Visto(models.Model):              # CASCADE y puede ir vacío: solo sus filas que apuntan
            maquina = models.ForeignKey(Maquina, models.CASCADE, null=True)

        class Apunte(models.Model):             # SET_NULL: se vacía el campo
            maquina = models.ForeignKey(Maquina, models.SET_NULL, null=True)

        class Obligado(models.Model):           # no puede ir vacío: entero
            maquina = models.ForeignKey(Maquina, models.PROTECT)

        class Parcial(models.Model):            # como Visto, pero algo le apunta: entero, y eso también
            maquina = models.ForeignKey(Maquina, models.CASCADE, null=True)

        class Hija(models.Model):
            parcial = models.ForeignKey(Parcial, models.CASCADE)

        class Queda(models.Model):              # como lo que se queda siempre (las cuentas, los Ajustes...)
            maquina = models.ForeignKey(Maquina, models.CASCADE, null=True)

        reales = [Maquina, Sede]
        with mock.patch.object(sobrescribir, 'QUEDAN', {*sobrescribir.QUEDAN, 'importacion.Queda'}):
            borrar, donde, anular = sobrescribir.que_se_borra([*reales, Visto, Apunte, Obligado, Parcial, Hija, Queda])
            self.assertTrue({Obligado, Parcial, Hija} <= borrar)
            self.assertFalse({Visto, Apunte, Queda} & borrar)
            self.assertEqual({m: [f.name for f in c] for m, c in donde.items()}, {Visto: ['maquina']})
            self.assertEqual({m: [f.name for f in c] for m, c in anular.items()}, {Apunte: ['maquina'], Queda: ['maquina']})

            class QuedaObligado(models.Model):
                maquina = models.ForeignKey(Maquina, models.CASCADE)
            with mock.patch.object(sobrescribir, 'QUEDAN', {*sobrescribir.QUEDAN, 'importacion.QuedaObligado'}), \
                    self.assertRaisesMessage(RuntimeError, 'importacion.QuedaObligado.maquina apunta al inventario'):
                sobrescribir.que_se_borra([*reales, QuedaObligado])

    def test_vacia_y_comprueba_las_restricciones(self):
        d = Datos()
        nota = Nota.objects.create(objeto=d.pc, texto='Se queda', autor='Pruebas')
        borradas = dict(sobrescribir.vacia())
        self.assertEqual((borradas['máquinas'], borradas['sedes']), (3, 1))
        self.assertFalse(Maquina.objects.exists() or Sede.objects.exists() or EstadoSegmento.objects.exists())
        self.assertTrue(Nota.objects.filter(pk=nota.pk).exists() and Aviso.objects.exists())
        self.assertTrue(CategoriaMaquina.objects.exists() and TipoUbicacion.objects.exists())
        # cada baja, en el historial
        self.assertTrue(modelo_eventos(Maquina).objects.filter(pgh_obj_id=d.pc.pk, pgh_label='delete').exists())


# ------------------------------------------------------------------ importa_global con datos
class ConImportaGlobal(ConCopias, TestCase):
    """Los datos de ejemplo de IdaYVuelta, ya importados en la instalación (con datos): importa_global pide elegir;
    sobrescribir con el mismo Excel deja la base como el Excel, campo a campo; fusionar cambia solo lo que cambia."""

    @classmethod
    def setUpTestData(cls):
        IdaYVuelta.setUpTestData.__func__(cls)
        call_command('importa_global', cls.fichero, stdout=io.StringIO(), stderr=io.StringIO())
        cls.lleno = cuenta()
        cls.cuenta_de_la_app = get_user_model().objects.create_user('cuenta.de.prueba')
        Ajustes.objects.filter(pk=1).update(moneda='USD')

    def importa(self, fichero=None, **opciones):
        salida = io.StringIO()
        call_command('importa_global', fichero or self.fichero, stdout=salida, stderr=io.StringIO(), **opciones)
        return salida.getvalue()

    def cambia(self, cambio, fichero=None):
        """El Excel (el de la instalación de antes o el que se dice), con un cambio hecho en él: cambio(libro)."""
        libro = load_workbook(fichero or self.fichero)
        cambio(libro)
        malo = str(self.copias / 'cambiado.xlsx')
        libro.save(malo)
        return malo

    def exporta(self):
        """El Excel global de esta instalación (con sus ID)."""
        fichero = str(self.copias / 'de_aqui.xlsx')
        call_command('exporta_global', fichero, stdout=io.StringIO())
        return fichero

    def deriva(self):
        """Lo que ha cambiado aquí desde que se importó: una máquina más (con su nota) y una sede renombrada."""
        sobra = Maquina.objects.create(nombre='SOBRA-01')
        Nota.objects.create(objeto=sobra, texto='Nota de la que sobra', autor='Pruebas')
        Sede.objects.filter(pk=Sede.objects.order_by('pk').first().pk).update(nombre='Sede renombrada aquí')
        return sobra

    def test_hay_que_elegir(self):
        with self.assertRaisesMessage(CommandError, 'Esta instalación ya tiene datos (') as error:
            self.importa()
        self.assertIn('--fusionar', str(error.exception))
        self.assertIn('--sobrescribir', str(error.exception))
        self.assertEqual(cuenta(), self.lleno)

    def test_sobrescribir(self):
        sobra = self.deriva()
        eventos = modelo_eventos(Maquina).objects
        antes = set(eventos.values_list('pk', flat=True))
        salida = self.importa(sobrescribir=True, confirmacion='sobrescribir ')
        self.assertEqual(diferencias(self.esperado, volcado()), [])           # como el Excel, campo a campo
        from prestamos.models import Prestamo       # c-pre: el mismo Entregado por (la cuenta se queda)
        self.assertEqual(Prestamo.objects.filter(entregado_por__username='entrega.ejemplo').count(), 1)
        self.assertFalse(Maquina.objects.filter(nombre='SOBRA-01').exists())
        self.assertFalse(Sede.objects.filter(nombre='Sede renombrada aquí').exists())
        # se quedan las cuentas, los Ajustes, el historial y las notas (sin su objeto)
        self.assertTrue(get_user_model().objects.filter(pk=self.cuenta_de_la_app.pk).exists())
        self.assertEqual(Ajustes.actuales().moneda, 'USD')
        self.assertTrue(antes <= set(eventos.values_list('pk', flat=True)))
        baja = eventos.get(pgh_obj_id=sobra.pk, pgh_label='delete')
        self.assertEqual(baja.pgh_context.metadata['motivo'], 'Sobrescribir (todo.xlsx)')
        self.assertTrue(Nota.objects.filter(texto='Nota de la que sobra').exists())
        # lo que dice, y la copia
        self.assertRegex(salida, r'Borradas \d+ filas: \d+ ')
        [hecha] = self.hechas()
        self.assertIn(f'Copia cifrada de antes de sobrescribir: {hecha}', salida)
        self.assertRegex(salida, r'Creadas \d+ filas \(\d+ ya estaban\)\.')
        dentro = abre(hecha)
        self.assertTrue(dentro.startswith(b'PGDMP'))

    def test_un_error_no_borra_nada(self):
        self.deriva()
        hay = cuenta()
        def sin_nombre(libro):
            hoja = libro['Máquinas']
            categorias = next(hoja.iter_cols(min_col=columna(hoja, 'Categoría'), max_col=columna(hoja, 'Categoría')))
            fila = next(c.row for c in categorias if c.value == 'Sobremesa')        # un PC, con su IP y su licencia
            hoja.cell(fila, columna(hoja, 'Nombre'), '')
        malo = self.cambia(sin_nombre)
        with self.assertRaisesRegex(CommandError, r'Todo o nada: 6 filas con errores; la \d+ de la hoja «Máquinas»'):
            self.importa(malo, sobrescribir=True, confirmacion=CONFIRMACION)
        with (mock.patch.object(ReglaLicencia, 'crea', side_effect=ValidationError('No se puede.')),
              self.assertRaisesMessage(CommandError, 'No se ha guardado nada.')):
            self.importa(sobrescribir=True, confirmacion=CONFIRMACION)
        malo = self.cambia(lambda libro: libro.create_sheet('Hoja1'))
        with self.assertRaisesMessage(CommandError, 'hay hojas o columnas que no se leen (1); la hoja «Hoja1»'):
            self.importa(malo, sobrescribir=True, confirmacion=CONFIRMACION)
        self.assertEqual(cuenta(), hay)
        self.assertTrue(Maquina.objects.filter(nombre='SOBRA-01').exists())
        self.assertEqual(self.hechas(), [Path(malo)])              # ninguna copia: no se ha llegado a guardar

    def test_sin_copia_no_sigue(self):
        self.deriva()
        hay = cuenta()
        with (override_settings(INVENTARIO_COPIAS_CLAVE_PUBLICA=''),
              self.assertRaisesMessage(CommandError, 'No se ha podido hacer la copia cifrada de antes de sobrescribir: '
                                                     'falta INVENTARIO_COPIAS_CLAVE_PUBLICA en el .env')):
            self.importa(sobrescribir=True, confirmacion=CONFIRMACION)
        self.assertEqual(cuenta(), hay)
        self.assertTrue(Maquina.objects.filter(nombre='SOBRA-01').exists())

    def test_la_confirmacion(self):
        hay = cuenta()
        with (mock.patch('sys.stdin.isatty', return_value=False),
              self.assertRaisesMessage(CommandError, 'hace falta confirmarlo: --confirmacion SOBRESCRIBIR')):
            self.importa(sobrescribir=True)
        with self.assertRaisesMessage(CommandError, 'No se ha confirmado (hay que escribir SOBRESCRIBIR)'):
            self.importa(sobrescribir=True, confirmacion='sí')
        with (mock.patch('sys.stdin.isatty', return_value=True), mock.patch('builtins.input', return_value='no') as pide,
              self.assertRaisesMessage(CommandError, 'No se ha confirmado')):
            self.importa(sobrescribir=True)
        pide.assert_called_once_with('Escribe SOBRESCRIBIR para seguir: ')
        # simulado no pregunta ni hace copia
        salida = self.importa(sobrescribir=True, simular=True)
        self.assertIn('Se borrarían ', salida)
        self.assertIn('Simulado: no se ha guardado nada (ni copia).', salida)
        self.assertEqual(cuenta(), hay)
        self.assertEqual(self.hechas(), [])

    def test_en_una_vacia_da_igual(self):
        sobrescribir.vacia()
        salida = self.importa(sobrescribir=True)
        self.assertIn('La instalación no tiene datos: se importa sin más.', salida)
        self.assertEqual(diferencias(self.esperado, volcado()), [])
        self.assertEqual(self.hechas(), [])

    def test_fusionar_lo_de_aqui_no_cambia_nada(self):
        salida = self.importa(self.exporta(), fusionar=True)
        self.assertIn('Creadas 0 filas y cambiadas 0;', salida)
        self.assertEqual(diferencias(self.esperado, volcado()), [])

    def test_fusionar(self):
        # lo que cambia se valida como en la web: con «Código postal», obligatorio desde después (IdaYVuelta)
        def cambio(libro):
            sedes = libro['Sedes']
            fila = next(c.row for c in sedes['B'] if c.value == 'Sede retirada')
            sedes.cell(fila, columna(sedes, 'Dirección postal'), 'Calle Fusionada 5')
            sedes.cell(fila, columna(sedes, 'Código postal'), '28001')
            sedes.append({columna(sedes, 'Nombre'): 'Sede fusionada', columna(sedes, 'Código postal'): '28002'})
        fichero = self.cambia(cambio, self.exporta())
        salida = self.importa(fichero, fusionar=True, simular=True)
        self.assertIn('Sedes: 1 alta, 1 cambio', salida)
        self.assertRegex(salida, r'  Alta, fila \d+: Sede fusionada')
        self.assertRegex(salida, r'  Cambio, fila \d+: Sede retirada: Dirección postal: .* → Calle Fusionada 5; '
                                 r'Código postal: .* → 28001')
        self.assertIn('Se crearían 1 filas y se cambiarían 1;', salida)
        self.assertEqual(cuenta(), self.lleno)
        salida = self.importa(fichero, fusionar=True)
        self.assertIn('Creadas 1 filas y cambiadas 1;', salida)
        retirada = Sede.objects.get(nombre='Sede retirada')
        self.assertEqual((retirada.direccion, retirada.campos_extra['codigo_postal']), ('Calle Fusionada 5', '28001'))
        self.assertTrue(Sede.objects.filter(nombre='Sede fusionada').exists())
        self.assertEqual(cuenta()['maquinas.Maquina'], self.lleno['maquinas.Maquina'])
        self.assertEqual(self.hechas()[0].name, 'cambiado.xlsx')       # fusionar no hace copia

    def test_fusionar_los_campos_personalizados_de_los_catalogos(self):
        """Un Excel con campos personalizados de los catálogos que aquí no hay (el de las categorías de máquina, cuya
        hoja va delante de la de los campos personalizados, y el de los fabricantes, con IdaYVuelta): se crean y sus
        valores se ponen en lo que ya estaba (antes, sus columnas no se leían y no se fusionaba nada)."""
        def sin_id(libro):                  # los campos se borran aquí: sus ID ya no serían de nada
            hoja = libro['Campos personalizados']
            for fila in range(2, hoja.max_row + 1):
                hoja.cell(fila, 1).value = None
        fichero = self.cambia(sin_id, self.exporta())
        CampoPersonalizado.objects.filter(tabla__in=['maquinas.CategoriaMaquina', 'maquinas.Fabricante']).delete()
        for modelo in (CategoriaMaquina, Fabricante):
            modelo.objects.update(campos_extra={})
        salida = self.importa(fichero, fusionar=True)
        self.assertIn('Campos personalizados: 2 altas, 0 cambios', salida)
        self.assertIn('Categorías de máquina: 0 altas, 2 cambios', salida)
        self.assertRegex(salida, r'  Cambio, fila \d+: Kiosco: Responsable de compras: .*Compras TI')
        self.assertIn('Fabricantes: 0 altas, 1 cambio', salida)
        self.assertEqual(diferencias(self.esperado, volcado()), [])

    def test_fusionar_con_un_error_no_cambia_nada(self):
        def cambio(libro):
            sedes, ubicaciones = libro['Sedes'], libro['Ubicaciones']
            fila = next(c.row for c in sedes['B'] if c.value == 'Sede retirada')
            sedes.cell(fila, columna(sedes, 'Dirección postal'), 'Calle Fusionada 5')
            sedes.cell(fila, columna(sedes, 'Código postal'), '28001')
            ubicaciones.append({columna(ubicaciones, 'Sede'): 'Sede que no está', columna(ubicaciones, 'Nombre'): 'Sala'})
        with self.assertRaisesMessage(CommandError, 'Todo o nada: 1 fila con errores; la '):
            self.importa(self.cambia(cambio, self.exporta()), fusionar=True)
        self.assertNotEqual(Sede.objects.get(nombre='Sede retirada').direccion, 'Calle Fusionada 5')
        self.assertEqual(cuenta(), self.lleno)
        malo = self.cambia(lambda libro: libro.create_sheet('Hoja1'), self.exporta())
        with self.assertRaisesMessage(CommandError, 'hay hojas o columnas que no se leen (1); la hoja «Hoja1»'):
            self.importa(malo, fusionar=True)


# ------------------------------------------------------------------ en la página de importar
class EnLaWeb(ConCopias, PorLaCola, PruebaWeb):
    """Un Excel de varias hojas en una instalación con datos (los de nucleo.pruebas.Datos). Fusionar y Sobrescribir se
    revisan y se importan en la cola (PorLaCola e importar())."""
    sube, huella = pruebas.Importar.sube, pruebas.Importar.huella
    LIBRO = {'Sedes': [['Nombre *', 'Dirección postal'], ['Sede central', 'Calle Nueva 1'], ['Sede web', '']],
             'Ubicaciones': [['Sede *', 'Nombre *'], ['Sede web', 'Sala web']],
             'Sobremesa': [['Nombre *', 'Ubicación'], ['PC-WEB-01', 'Sede web · Sala web']]}

    def libro(self, **cambios):
        return pruebas.excel_con({**self.LIBRO, **cambios})

    def sube_libro(self, contenido=None):
        r = self.sube(contenido or self.libro())
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000] if r.status_code != 302 else '')
        return Importacion.objects.order_by('-pk').first()

    def elige(self, importacion, modo, codigo=302):
        r = self.client.post(reverse('importacion:modo', args=[importacion.pk]), {'modo': modo})
        self.assertEqual(r.status_code, codigo)
        importacion.refresh_from_db()
        return importacion

    def importar(self, importacion, **datos):
        """Pulsa Importar y, como se importa en la cola, la atiende y vuelve a la página."""
        self.client.post(reverse('importacion:importar', args=[importacion.pk]),
                         {'huella': self.huella(importacion), **datos})
        segundo_plano.atiende_pendientes()
        r = self.client.get(importacion.get_absolute_url())
        importacion.refresh_from_db()
        return r

    def nada_cambiado(self):
        self.assertEqual(sorted(Maquina.objects.values_list('nombre', flat=True)), ['OFICINAPC042', 'esxi01', 'srv-web'])
        self.assertEqual(list(Sede.objects.values_list('nombre', 'direccion')), [('Sede central', '')])
        self.assertTrue(Contacto.objects.exists() and Licencia.objects.exists())

    def test_la_eleccion(self):
        importacion = self.sube_libro()
        pagina = self.abre(importacion.get_absolute_url())
        self.assertContains(pagina, 'La instalación ya tiene datos: ¿fusionar o sobrescribir?')
        self.assertContains(pagina, 'Ahora: <strong>Solo altas</strong>')
        self.assertContains(pagina, '<input type="hidden" name="modo" value="sobrescribir">', html=True)
        self.assertContains(pagina, '<input type="hidden" name="modo" value="cambios">', html=True)
        self.assertEqual(self.elige(importacion, 'otro', 400).modo, Importacion.Modo.ALTAS)
        # un CSV, o un Excel de una sola hoja: nada que elegir (ni se puede sobrescribir)
        r = self.sube(pruebas.excel_con({'Sedes': self.LIBRO['Sedes']}))
        una = Importacion.objects.get(pk=r['Location'].strip('/').split('/')[-1])
        self.assertNotContains(self.abre(una.get_absolute_url()), '¿fusionar o sobrescribir?')
        self.assertEqual(self.elige(una, 'sobrescribir', 403).modo, Importacion.Modo.ALTAS)
        # quien no es administrador puede fusionar, no sobrescribir
        diario = self.usuario_con_grupo('Uso diario')
        self.client.force_login(diario)
        suya = self.sube_libro()
        self.assertContains(self.abre(suya.get_absolute_url()), 'Solo lo puede hacer un administrador.')
        self.assertEqual(self.elige(suya, 'sobrescribir', 403).modo, Importacion.Modo.ALTAS)
        self.assertEqual(self.elige(suya, 'cambios').modo, Importacion.Modo.CAMBIOS)
        # y aunque un administrador se la ponga en «Sobrescribir», no la importa; ni la revisa: la revisión de
        # «Sobrescribir» vacía el inventario (y lo deshace) y, mientras tanto, bloquea todas sus filas
        self.client.force_login(self.admin)
        self.elige(suya, 'sobrescribir')
        self.client.force_login(diario)
        segundo_plano.atiende_pendientes()      # la revisión que ha pedido el administrador
        with mock.patch.object(sobrescribir, 'Sobrescritura') as simulada:
            pagina = self.abre(suya.get_absolute_url())
            self.assertContains(pagina, 'Este Excel está en «Sobrescribir», y eso solo lo puede revisar e importar un '
                                        'administrador')
            self.assertNotIn('analisis', pagina.context)
            self.assertContains(pagina, '<input type="hidden" name="modo" value="cambios">', html=True)
            with self.assertLogs('django.request', 'WARNING'):
                self.abre(reverse('importacion:errores', args=[suya.pk]), 403)
                r = self.client.post(reverse('importacion:importar', args=[suya.pk]), {'confirmacion': CONFIRMACION})
            self.assertEqual(r.status_code, 403)
        simulada.assert_not_called()
        self.nada_cambiado()
        # con «Fusionar», otra vez la revisa él
        self.assertEqual(self.elige(suya, 'cambios').modo, Importacion.Modo.CAMBIOS)
        self.assertIn('analisis', self.abre(suya.get_absolute_url()).context)

    def test_fusionar(self):
        importacion = self.elige(self.sube_libro(), 'cambios')
        pagina = self.abre(importacion.get_absolute_url())
        self.assertContains(pagina, '<span class="badge bg-azure">Elegido</span>', html=True)
        analisis = pagina.context['analisis']
        self.assertEqual([(f.texto, f.estado) for h in analisis.hojas for f in h.filas],
                         [('Sede central', 'cambia'), ('Sede web', 'nueva'), ('Sala web', 'nueva'),
                          ('PC-WEB-01', 'nueva')])
        self.assertEqual([str(c) for c in analisis.hojas[0].filas[0].cambios], ['Dirección postal: (vacío) → Calle Nueva 1'])
        self.assertContains(pagina, 'Importar 3 filas nuevas y 1 cambio')
        self.assertContains(self.importar(importacion), 'Importado: 3 altas y 1 cambio.')
        self.assertEqual(Sede.objects.get(nombre='Sede central').direccion, 'Calle Nueva 1')
        self.assertEqual(Maquina.objects.get(nombre='PC-WEB-01').ubicacion.nombre, 'Sala web')
        self.assertTrue(Maquina.objects.filter(nombre='OFICINAPC042').exists())     # lo que no viene, no se toca
        self.assertEqual(self.hechas(), [])

    def test_fusionar_con_un_error_no_cambia_nada(self):
        mal = self.libro(Ubicaciones=[*self.LIBRO['Ubicaciones'], ['Sede que no está', 'Sala']])
        importacion = self.elige(self.sube_libro(mal), 'cambios')
        self.assertContains(self.abre(importacion.get_absolute_url()), 'No se puede importar: con varias hojas es todo o '
                                                                       'nada y hay 1 fila con errores')
        self.assertContains(self.importar(importacion), 'Todo o nada: 1 fila con errores')
        self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.nada_cambiado()

    def test_sobrescribir_la_revision(self):
        importacion = self.elige(self.sube_libro(), 'sobrescribir')
        maquinas = Maquina.objects.count()
        pagina = self.abre(importacion.get_absolute_url())
        self.assertContains(pagina, 'Sobrescribir: se borra todo el inventario')
        self.assertContains(pagina, '<span class="badge bg-red">Elegido</span>', html=True)
        analisis = pagina.context['analisis']
        borradas = dict(analisis.borradas)
        self.assertEqual((borradas['máquinas'], borradas['sedes'], borradas['personas']),
                         (maquinas, 1, Contacto.objects.count()))
        self.assertIn('licencias', analisis.sin_hoja)
        self.assertIn('máquinas de la categoría Servidor (1)', analisis.sin_hoja)
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['nueva'] * 4)   # Sede central, también
        self.assertContains(pagina, 'Se quedan vacías, porque el Excel no trae su hoja:')
        self.assertContains(pagina, 'name="confirmacion"')
        self.assertContains(pagina, 'Sobrescribir: borrar el inventario e importar 4 filas nuevas')
        # la revisión no ha borrado nada, ni ha hecho copia
        self.nada_cambiado()
        self.assertEqual(self.hechas(), [])

    def test_sobrescribir(self):
        d = self.d
        Ajustes.objects.filter(pk=1).update(moneda='USD')
        eventos = modelo_eventos(Maquina).objects
        antes = set(eventos.values_list('pk', flat=True))
        importacion = self.elige(self.sube_libro(), 'sobrescribir')
        r = self.importar(importacion, confirmacion='Sobrescribir')
        [hecha] = self.hechas()
        self.assertContains(r, f'Sobrescrito: se han borrado {importacion.borradas} filas del inventario y se han '
                               f'importado 4 altas. La copia cifrada de antes: {hecha}.')
        self.assertEqual(importacion.estado, Importacion.Estado.HECHA)
        self.assertEqual(sorted(Maquina.objects.values_list('nombre', flat=True)), ['PC-WEB-01'])
        self.assertEqual(sorted(Sede.objects.values_list('nombre', 'direccion')),
                         [('Sede central', 'Calle Nueva 1'), ('Sede web', '')])
        self.assertFalse(Contacto.objects.exists() or Licencia.objects.exists() or EstadoSegmento.objects.exists())
        # se quedan las cuentas, los Ajustes, el historial, las notas, lo del escáner que no apunta y lo de serie
        self.assertTrue(get_user_model().objects.filter(pk=self.admin.pk).exists())
        self.assertEqual(Ajustes.actuales().moneda, 'USD')
        self.assertTrue(antes <= set(eventos.values_list('pk', flat=True)))
        self.assertTrue(Nota.objects.filter(pk=d.nota.pk).exists() and Aviso.objects.filter(pk=d.aviso.pk).exists())
        self.assertTrue(CategoriaMaquina.objects.filter(nombre='Sobremesa').exists())
        baja = eventos.get(pgh_obj_id=d.pc.pk, pgh_label='delete')
        self.assertEqual((baja.pgh_context.metadata['motivo'], baja.pgh_context.metadata['importacion']),
                         ('Sobrescribir (prueba.xlsx)', importacion.pk))
        # el resultado, con lo borrado y la copia; la copia, con lo de antes
        self.assertEqual(importacion.resultado['copia'], str(hecha))
        self.assertIn(['máquinas', 3], importacion.resultado['borradas'])
        self.assertTrue(importacion.resumen.startswith(f'{importacion.borradas} borradas · 4 altas'))
        pagina = self.abre(importacion.get_absolute_url())
        self.assertContains(pagina, 'Sobrescrito: antes se borró el inventario (')
        self.assertContains(pagina, 'con el motivo «Sobrescribir (prueba.xlsx)»')
        self.assertTrue(abre(hecha).startswith(b'PGDMP'))
        # en la lista de importaciones y su exportación
        from .lista import COLUMNAS
        libro = load_workbook(io.BytesIO(self.abre(reverse('importacion:exportar') + '?formato=xlsx').content))
        fila = dict(zip(COLUMNAS, list(libro['Importaciones'].iter_rows(values_only=True))[1]))
        self.assertEqual((fila['Modo'], fila['Borradas'], fila['Copia cifrada']),
                         ('Sobrescribir', importacion.borradas, str(hecha)))

    def test_sobrescribir_sin_confirmacion(self):
        importacion = self.elige(self.sube_libro(), 'sobrescribir')
        for texto in ('', 'sí'):
            with self.subTest(texto=texto):
                r = self.importar(importacion, confirmacion=texto)
                self.assertContains(r, 'Para sobrescribir, escribe SOBRESCRIBIR en la casilla de la confirmación. No se '
                                       'ha borrado ni importado nada.')
                self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.nada_cambiado()
        self.assertEqual(self.hechas(), [])

    def test_sobrescribir_sin_copia(self):
        importacion = self.elige(self.sube_libro(), 'sobrescribir')
        with override_settings(INVENTARIO_COPIAS_CARPETA=''):
            pagina = self.abre(importacion.get_absolute_url())
            self.assertContains(pagina, 'En este servidor la aplicación no puede hacer la copia cifrada (falta '
                                        'INVENTARIO_COPIAS_CARPETA en el .env')
            self.assertContains(pagina, 'No se puede sobrescribir: en este servidor no se puede hacer la copia cifrada')
            r = self.importar(importacion, confirmacion=CONFIRMACION)       # aunque se mande
        self.assertContains(r, 'No se ha podido hacer la copia cifrada de antes de sobrescribir (falta '
                               'INVENTARIO_COPIAS_CARPETA en el .env')
        self.assertContains(r, 'no se ha borrado ni importado nada.')
        # y si pg_dump falla al hacerla
        mala = copia._pg_dump()
        mala[0][mala[0].index('--dbname') + 1] = 'no_existe_esta_base'
        with mock.patch('importacion.copia._pg_dump', return_value=mala):
            r = self.importar(importacion, confirmacion=CONFIRMACION)
        self.assertContains(r, 'No se ha podido hacer la copia cifrada de antes de sobrescribir (pg_dump ha fallado')
        self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.nada_cambiado()
        self.assertEqual(self.hechas(), [])

    def test_sobrescribir_con_un_error_no_borra_nada(self):
        mal = self.libro(Ubicaciones=[*self.LIBRO['Ubicaciones'], ['Sede que no está', 'Sala']])
        importacion = self.elige(self.sube_libro(mal), 'sobrescribir')
        self.assertContains(self.abre(importacion.get_absolute_url()), 'No se puede sobrescribir: hay 1 fila con errores')
        self.assertContains(self.importar(importacion, confirmacion=CONFIRMACION), 'Todo o nada: 1 fila con errores')
        # lo que falla al crearse sale ya en la revisión (se crea al revisar, y se deshace)
        importacion = self.elige(self.sube_libro(), 'sobrescribir')
        with mock.patch.object(ReglaMaquina, 'crea', side_effect=ValidationError('No se puede.')):
            analisis = self.abre(importacion.get_absolute_url()).context['analisis']
            self.assertEqual(analisis.hojas[-1].filas[0].errores, ['No se puede.'])
            self.assertContains(self.importar(importacion, confirmacion=CONFIRMACION),
                                'la 2 de la hoja «Sobremesa»: No se puede.')
        self.assertEqual(importacion.estado, Importacion.Estado.COMPROBADA)
        self.nada_cambiado()
        self.assertEqual(self.hechas(), [])

    def test_sobrescribir_lo_que_no_se_lee(self):
        importacion = self.elige(self.sube_libro(self.libro(Hoja1=[['Algo'], ['1']])), 'sobrescribir')
        pagina = self.abre(importacion.get_absolute_url())
        self.assertContains(pagina, 'la hoja «Hoja1»: no es de ninguna plantilla. Para sobrescribir no puede quedar '
                                    'nada sin leer')
        self.assertContains(pagina, '¿fusionar o sobrescribir?')        # se puede elegir otra cosa
        self.nada_cambiado()

    def test_con_vrf(self):
        """El Excel trae VRFs y «Usa VRF» está sin marcar: al sobrescribir se marca (como en importa_global)."""
        importacion = self.elige(self.sube_libro(self.libro(VRF=[['Nombre *', 'RD'], ['Gestión web', '65000:7']])),
                                 'sobrescribir')
        self.assertTrue(self.abre(importacion.get_absolute_url()).context['analisis'].marca_vrf)
        self.assertFalse(Ajustes.actuales().usa_vrf)
        self.importar(importacion, confirmacion=CONFIRMACION)
        self.assertTrue(Ajustes.actuales().usa_vrf)
        self.assertEqual(list(VRF.objects.values_list('nombre', flat=True)), ['Gestión web'])
        self.assertTrue(importacion.resultado['usa_vrf'])


class FusionarLoQueEntroTalCual(PorLaCola, PruebaWeb):
    """«Altas y cambios» sobre lo exportado de aquí con lo que entró tal cual (importa_global) aunque hoy la web no lo
    dejaría escribir: si la fila no cambia nada, «Ya está» (ni error ni cambio); lo que la web solo corrige al validar
    (un color en mayúsculas, el gris de uno vacío) no es un cambio; si la fila cambia otra cosa, lo que no vale es un
    error, como en la web; y lo nuevo que no vale, también."""
    sube, huella = pruebas.Importar.sube, pruebas.Importar.huella

    def setUp(self):
        super().setUp()
        from nucleo.models import Etiqueta
        from red.models import Segmento
        Etiqueta.objects.filter(pk=self.d.etiqueta.pk).update(color='abc')           # no vale hoy
        Etiqueta.objects.create(nombre='Mayúsculas', color='D63939')
        Etiqueta.objects.create(nombre='Sin color', color='')
        Segmento.objects.filter(pk=self.d.segmento.pk).update(vlan=0)
        retirada = Sede.objects.create(nombre='Sede retirada', estado='retirada')
        Maquina.objects.filter(pk=self.d.pc.pk).update(sede=retirada)

    def libro(self, cambio=None):
        from nucleo.models import Etiqueta
        from red.models import Segmento

        from . import exportar
        from .plantillas import por_clave
        hojas = [(por_clave('etiquetas'), Etiqueta.objects.all()), (por_clave('segmentos'), Segmento.objects.all()),
                 (por_clave('maquinas'), Maquina.objects.filter(categoria__nombre='Sobremesa'))]
        libro = load_workbook(io.BytesIO(exportar.libro(hojas)))
        if cambio:
            cambio(libro)
        salida = io.BytesIO()
        libro.save(salida)
        return salida.getvalue()

    def revisa(self, contenido):
        r = self.sube(contenido)
        importacion = Importacion.objects.order_by('-pk').first()
        importacion.modo = Importacion.Modo.CAMBIOS
        importacion.save(update_fields=['modo'])
        return self.abre(r['Location']).context['analisis']

    def filas(self, analisis):
        """{lo que ya está (cómo se ve): (estado, cambios, errores)}."""
        return {str(f.existente): (f.estado, [str(c) for c in f.cambios], f.errores)
                for h in analisis.hojas for f in h.filas}

    def test_lo_exportado_ya_esta(self):
        filas = self.filas(self.revisa(self.libro()))
        self.assertTrue({'Informática', 'Mayúsculas', 'Sin color', str(self.d.segmento), 'OFICINAPC042'} <= set(filas))
        self.assertEqual({t: e for t, (e, _, _) in filas.items() if e != 'existe'}, {})

    def test_si_cambia_otra_cosa_lo_que_no_vale_es_un_error(self):
        def cambio(libro):
            etiquetas, sobremesa = libro['Etiquetas'], libro['Máquinas']
            etiquetas.cell(2, columna(etiquetas, 'Nombre'), 'Informática y sistemas')       # renombrada por su ID
            sobremesa.cell(2, columna(sobremesa, 'Nº de serie'), 'SERIE-NUEVA')
        filas = self.filas(self.revisa(self.libro(cambio)))
        estado, _, errores = filas['Informática']
        self.assertEqual(estado, 'error')
        self.assertTrue(any(e.startswith('Color: ') for e in errores), errores)
        self.assertEqual(filas['OFICINAPC042'][0], 'error')
        self.assertIn('Sede: no existe la sede «Sede retirada» (o está retirada)', filas['OFICINAPC042'][2])

    def test_lo_nuevo_que_no_vale_y_lo_que_lo_arregla(self):
        def cambio(libro):
            etiquetas = libro['Etiquetas']
            filas = {c.value: c.row for c in etiquetas['B']}
            etiquetas.cell(filas['Informática'], columna(etiquetas, 'Color'), 'zz')        # otro que tampoco vale
            etiquetas.cell(filas['Mayúsculas'], columna(etiquetas, 'Color'), '112233')     # uno que vale
        filas = self.filas(self.revisa(self.libro(cambio)))
        self.assertEqual(filas['Informática'][0], 'error')
        self.assertEqual(filas['Mayúsculas'][:2], ('cambia', ['Color: D63939 → 112233']))
        self.assertEqual(filas['Sin color'][0], 'existe')
