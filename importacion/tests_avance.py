"""
Pruebas de lo que necesita la importación en segundo plano por debajo de la cola: el avance de un trabajo largo
(avance.py) y lo que hace el motor con él (los ganchos de proceso.py y sobrescribir.py: sus fases en orden, cada una
con todas sus filas, y que pararlo no deja nada guardado), leer sin los topes de la petición pero con el máximo de
filas (segundo_plano, lectura.comprueba_maximo), contar las filas sin leer el fichero (lectura.cuenta), no esperar a
otra importación (espera=False: proceso.Ocupada), el máximo del .env (INVENTARIO_MAX_FILAS_IMPORTACION) y la cola en
la base (Tarea y los campos nuevos de Importacion, con su migración).
"""
import io
import os
import subprocess
import sys
import threading
import time
from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from maquinas.models import Maquina
from nucleo.pruebas import Datos
from ubicaciones.models import Sede, Ubicacion

from . import avance, lectura, proceso
from .models import Importacion, Tarea
from .tests import excel_con
from .tests_sobrescribir import ConCopias

SEDES = [['Nombre *', 'Código'], ['Sede norte', 'N'], ['Sede sur', 'S']]
UBICACIONES = [['Sede *', 'Nombre *'], ['Sede norte', 'Sala 1'], ['Sede sur', 'Sala 2']]
ETIQUETAS = [['Nombre *', 'Color'], ['Urgente', 'f44336'], ['Revisado', '4caf50']]
CATEGORIAS = [['Categoría *', 'Tipo *'], ['Kiosco de prueba', 'Dispositivo'], ['Mostrador de prueba', 'De usuario']]
CSV_SEDES = 'Nombre;Código\nSede norte;N\nSede sur;S\nSede este;E\n'


class ParaEn(avance.Avance):
    """Un Avance que se para al empezar la fila `fila` de la vez `vez` que empieza la fase `fase` (sin fase: de la que
    sea), como si lo pidiera la página mientras tanto."""

    def __init__(self, fila=2, fase=None, vez=1):
        super().__init__()
        self.en, self.n, self.vez, self.veces = fase, fila, vez, 0

    def fase(self, texto, total=0):
        super().fase(texto, total)
        if texto == self.en:
            self.veces += 1

    def fila(self, hoja=''):
        if (self.en is None or (self.texto == self.en and self.veces == self.vez)) and self.hechas + 1 >= self.n:
            self.parar('La para la prueba.')
        super().fila(hoja)


class Apunta(avance.Avance):
    """Un Avance que apunta cada fase que empieza: [(fase, total, filas hechas, hojas de sus filas)]."""

    def __init__(self):
        super().__init__()
        self.fases = []

    def fase(self, texto, total=0):
        super().fase(texto, total)
        self.fases.append([texto, self.total, 0, []])

    def fila(self, hoja=''):
        super().fila(hoja)
        self.fases[-1][2] += 1
        if hoja and hoja not in self.fases[-1][3]:
            self.fases[-1][3].append(hoja)

    def comprueba(self, prueba, esperadas):
        """Las fases, en este orden (con su total), y cada una con todas sus filas hechas."""
        prueba.assertEqual([(texto, total) for texto, total, _, _ in self.fases], esperadas)
        for texto, total, hechas, _ in self.fases:
            prueba.assertEqual(hechas, total, f'«{texto}»: {hechas} de {total}')


def importacion(contenido, plantilla='', modo=Importacion.Modo.ALTAS, **datos):
    return Importacion.objects.create(fichero='prueba.csv' if plantilla else 'prueba.xlsx', plantilla=plantilla,
                                      contenido=contenido, modo=modo, **datos)


def huella(i, usuario=None):
    """La huella de su revisión, la que manda la página al importarla."""
    return proceso.analiza(bytes(i.contenido), usuario, i.plantilla, i.modo, i.ignoradas, i.fijos).huella()


class ElAvance(SimpleTestCase):

    def test_sin_avance_no_hace_nada(self):
        self.assertIsNone(avance.actual())
        avance.fase('Revisando', 10)
        avance.fila('Sedes')
        un = avance.Avance()
        with avance.con(un):
            self.assertIs(avance.actual(), un)
            avance.fase('Revisando', 3)
            avance.fila('Sedes')
            avance.fila()
        self.assertIsNone(avance.actual())
        self.assertEqual(un.como_va(), {'fase': 'Revisando', 'hoja': 'Sedes', 'hechas': 2, 'total': 3})
        avance.fila()       # fuera, ya no cuenta
        self.assertEqual(un.hechas, 2)
        un.fase('Guardando', -1)
        self.assertEqual(un.como_va(), {'fase': 'Guardando', 'hoja': '', 'hechas': 0, 'total': 0})

    def test_se_para_desde_otro_hilo(self):
        un = avance.Avance()
        hilo = threading.Thread(target=un.parar, args=['Lo ha pedido la página.'])
        hilo.start()
        hilo.join()
        self.assertTrue(un.parado)
        with avance.con(un), self.assertRaises(avance.Parada) as parada:
            avance.fila()
        self.assertEqual(parada.exception.motivo, 'Lo ha pedido la página.')
        with self.assertRaises(avance.Parada):
            un.fase('Guardando')
        # no es un Exception: los «except Exception» del motor no la toman por el error de una fila
        self.assertFalse(issubclass(avance.Parada, Exception))


class Parar(ConCopias, TestCase):
    """Lo que se para a mitad no deja nada guardado: ni lo de antes de pararlo."""

    @classmethod
    def setUpTestData(cls):
        cls.d = Datos()
        cls.sedes = sorted(Sede.objects.values_list('nombre', flat=True))
        cls.maquinas = Maquina.objects.count()

    def para(self, i, avance_, donde):
        """La importa parándola donde dice avance_; donde: (fase, hoja, filas hechas) en ese momento."""
        revisada = huella(i)
        with avance.con(avance_), self.assertRaises(avance.Parada):
            proceso.importa(i, huella=revisada)
        self.assertEqual((avance_.texto, avance_.hoja, avance_.hechas), donde)
        i.refresh_from_db()
        self.assertEqual((i.estado, i.resultado), (Importacion.Estado.COMPROBADA, {}))
        self.assertEqual(sorted(Sede.objects.values_list('nombre', flat=True)), self.sedes)
        self.assertFalse(Ubicacion.objects.filter(nombre__in=['Sala 1', 'Sala 2']).exists())
        self.assertEqual(Maquina.objects.count(), self.maquinas)

    def test_un_csv(self):
        # cada fila en su punto de guardado: la primera ya creada, y se deshace con lo demás
        self.para(importacion(CSV_SEDES.encode(), 'sedes'), ParaEn(2, 'Guardando'), ('Guardando', 'Sedes', 1))

    def test_un_libro_de_varias_hojas(self):
        # las sedes ya guardadas (se guardan hoja a hoja) y la primera ubicación también
        self.para(importacion(excel_con({'Sedes': SEDES, 'Ubicaciones': UBICACIONES})), ParaEn(2, 'Guardando', vez=2),
                  ('Guardando', 'Ubicaciones', 1))

    def test_sobrescribir(self):
        # con el inventario ya vaciado y lo primero del Excel creado; sin la copia cifrada
        self.para(importacion(excel_con({'Sedes': SEDES, 'Ubicaciones': UBICACIONES}),
                              modo=Importacion.Modo.SOBRESCRIBIR), ParaEn(2, 'Revisando'), ('Revisando', 'Sedes', 1))
        self.assertEqual(self.hechas(), [])

    def test_analiza_no_la_toma_por_un_fichero_raro(self):
        for modo in (Importacion.Modo.ALTAS, Importacion.Modo.SOBRESCRIBIR):
            with self.subTest(modo=modo), avance.con(ParaEn(1)), self.assertRaises(avance.Parada):
                proceso.analiza(excel_con({'Sedes': SEDES, 'Ubicaciones': UBICACIONES}), modo=modo)
        self.assertEqual(sorted(Sede.objects.values_list('nombre', flat=True)), self.sedes)


class Ganchos(ConCopias, TestCase):
    """Cada fase del motor, en su orden y con todas sus filas. Si al fusionar otra rama falta una línea de avance (en
    proceso.py o sobrescribir.py), falla aquí: hay que volver a ponerla."""

    def test_un_libro_de_dos_hojas(self):
        # las categorías de máquina (delante de los campos personalizados) y las sedes, cada una guardada nada más
        # revisarla (en la revisión, se deshace); después de los campos personalizados, el fichero se vuelve a leer
        i = importacion(excel_con({'Sedes': SEDES, 'Categorías de máquina': CATEGORIAS}))
        fases = [('Leyendo el fichero', 0), ('Revisando', 2), ('Guardando', 2), ('Leyendo el resto del fichero', 0),
                 ('Revisando', 2), ('Guardando', 2)]
        revision = Apunta()
        with avance.con(revision):
            huella = proceso.analiza(bytes(i.contenido)).huella()
        revision.comprueba(self, fases)
        self.assertEqual([h for _, _, _, h in revision.fases], [[], ['Categorías de máquina'],
                                                                ['Categorías de máquina'], [], ['Sedes'], ['Sedes']])
        importando = Apunta()
        with avance.con(importando):
            proceso.importa(i, huella=huella)
        importando.comprueba(self, fases)
        self.assertEqual(Sede.objects.count(), 2)

    def test_un_csv_en_altas_y_cambios(self):
        Sede.objects.create(nombre='Sede norte', codigo='VIEJO')
        Sede.objects.create(nombre='Sede sur', codigo='S')
        i = importacion(CSV_SEDES.encode(), 'sedes', Importacion.Modo.CAMBIOS)
        revisada, importando = huella(i), Apunta()
        with avance.con(importando):
            resultado = proceso.importa(i, huella=revisada)
        # se guardan la que cambia y la nueva; la que ya está, no
        importando.comprueba(self, [('Leyendo el fichero', 0), ('Revisando', 3), ('Guardando', 2)])
        self.assertEqual((resultado['creadas'], resultado['cambiadas'], resultado['existentes']), (1, 1, 1))

    def test_sobrescribir(self):
        Datos()
        i = importacion(excel_con({'Sedes': SEDES, 'Ubicaciones': UBICACIONES}), modo=Importacion.Modo.SOBRESCRIBIR)
        revisada, importando = huella(i), Apunta()
        with avance.con(importando):
            resultado = proceso.importa(i, huella=revisada)
        # se lee, se vacía, se leen las categorías y los campos personalizados (aquí no hay) y lo demás, cada fila
        # se crea nada más revisarla, y la copia cifrada al final
        importando.comprueba(self, [('Leyendo el fichero', 0), ('Vaciando el inventario', 0),
                                    ('Leyendo el fichero', 0), ('Leyendo el fichero', 0), ('Revisando', 4),
                                    ('Guardando', 4), ('Haciendo la copia cifrada', 0)])
        self.assertEqual(len(self.hechas()), 1)
        self.assertEqual(resultado['creadas'], 4)
        self.assertFalse(Maquina.objects.exists())


class SinLosTopesDeLaPeticion(TestCase):
    """En segundo plano se lee sin los topes de la petición (de filas leídas por hoja, de lo que ocupa el fichero y de
    objetos que se miran para encontrar uno por su nombre), pero con el máximo de filas de una importación."""
    CINCO = {'Sedes': [['Nombre *'], *[[f'Sede {n}'] for n in range(5)]], 'Etiquetas': ETIQUETAS[:2]}

    def test_filas_leidas_y_bytes(self):
        libro = excel_con(self.CINCO)
        for tope in ({'MAX_FILAS_LEIDAS': 3}, {'MAX_BYTES': 100}):
            with self.subTest(tope=tope), mock.patch.multiple(lectura, **tope):
                with self.assertRaises(lectura.FicheroInvalido):
                    proceso.analiza(libro)
                self.assertEqual(proceso.analiza(libro, segundo_plano=True).nuevas, 6)

    def test_objetos_que_se_miran(self):
        Sede.objects.create(nombre='Alfa')
        Sede.objects.create(nombre='Bétula')
        csv = 'Sede;Nombre\nbetula;Sala 1\n'.encode()     # sin la tilde: se busca en el índice (como sale en la web)
        with mock.patch('importacion.automaticas.MAX_INDICE', 1):
            self.assertEqual(proceso.analiza(csv, plantilla='ubicaciones').errores, 1)
            self.assertEqual(proceso.analiza(csv, plantilla='ubicaciones', segundo_plano=True).nuevas, 1)

    def test_el_maximo_de_filas(self):
        libro = excel_con(self.CINCO)
        with mock.patch.object(lectura, 'MAX_FILAS', 5):
            for modo in (Importacion.Modo.CAMBIOS, Importacion.Modo.SOBRESCRIBIR):
                with self.subTest(modo=modo), self.assertRaisesMessage(
                        lectura.FicheroInvalido, 'Tiene 6 filas con datos y como mucho se pueden importar 5 de una vez '
                                                 '(INVENTARIO_MAX_FILAS_IMPORTACION en el .env del servidor): divídelo '
                                                 'en varios ficheros.'):
                    proceso.analiza(libro, modo=modo, segundo_plano=True)
        with mock.patch.object(lectura, 'MAX_FILAS', 6):
            self.assertEqual(proceso.analiza(libro, segundo_plano=True).nuevas, 6)
        self.assertFalse(Sede.objects.exists())
        # se mira al llamarla: el de ahora
        hojas, _ = lectura.lee(libro, grande=True)
        lectura.comprueba_maximo(hojas)
        with mock.patch.object(lectura, 'MAX_FILAS', 1), self.assertRaises(lectura.FicheroInvalido):
            lectura.comprueba_maximo(hojas)

    def test_todo_o_nada_solo_con_varias_hojas(self):
        # como en la web: un CSV salta sus filas con errores (la que no tiene nombre) y se importa lo demás
        i = importacion('Nombre;Código\nSede norte;N\n;S\n'.encode(), 'sedes', en_segundo_plano=True)
        self.assertFalse(proceso.analiza(bytes(i.contenido), plantilla='sedes', segundo_plano=True).todo_o_nada)
        resultado = proceso.importa(i)
        self.assertEqual((resultado['creadas'], resultado['errores']), (1, 1))
        libro = excel_con({'Sedes': SEDES, 'Etiquetas': ETIQUETAS})
        self.assertTrue(proceso.analiza(libro, segundo_plano=True).todo_o_nada)


class Cuenta(TestCase):
    """lectura.cuenta: las filas con datos que leería lee(), sin leerlas."""

    def iguales(self, contenido, plantilla=''):
        hojas, otras = lectura.lee(contenido, plantilla, grande=True)
        cuantas, plantillas, otras_ = lectura.cuenta(contenido, plantilla)
        self.assertEqual((cuantas, plantillas, otras_), (sum(len(h.filas) for h in hojas),
                                                         [h.plantilla for h in hojas], otras))
        return cuantas

    def test_como_lee(self):
        # un CSV: con las vacías, una que solo tiene algo fuera de las columnas de la cabecera y lo que lleva un
        # apóstrofo delante al exportar
        self.assertEqual(self.iguales('Nombre;Código;;\nSede norte;N\n;;\n  ;\n;;fuera\n\'\t;\nSede sur;\n'.encode(),
                                      'sedes'), 2)
        # un Excel de varias hojas, con una que no es de ninguna plantilla y el Léeme
        self.assertEqual(self.iguales(excel_con({'Léeme': [['Lo que sea']], 'Sedes': SEDES, 'Notas': [['Algo']],
                                                 'Ubicaciones': UBICACIONES})), 4)
        # con filas vacías, columnas sin cabecera y cabeceras vacías al final
        libro = excel_con({'Sedes': [['Nombre *', 'Código', None, None], ['Sede 1', None], [None, None, 'fuera'],
                                     [None, None], ['  ', None], [None, 'C'], ['Sede 2', 'X', 'fuera'],
                                     *[[None]] * 5, ['Sede 3']]})
        self.assertEqual(self.iguales(libro), 4)

    def test_hasta_y_parar(self):
        libro = excel_con({'Sedes': SEDES, 'Ubicaciones': UBICACIONES, 'Etiquetas': ETIQUETAS})
        cuantas, plantillas, _ = lectura.cuenta(libro, hasta=3)
        self.assertEqual(cuantas, 3)
        self.assertEqual([p.clave for p in plantillas], ['sedes', 'ubicaciones', 'etiquetas'])     # todas sus hojas
        self.assertEqual(lectura.cuenta(CSV_SEDES.encode(), 'sedes', hasta=2)[0], 2)
        un = avance.Avance()
        with avance.con(un):
            self.assertEqual(lectura.cuenta(libro)[0], 6)
        self.assertEqual((un.hechas, un.hoja), (6, 'Etiquetas'))
        for contenido, plantilla in ((libro, ''), (CSV_SEDES.encode(), 'sedes')):
            with self.subTest(plantilla=plantilla), avance.con(ParaEn(2)), self.assertRaises(avance.Parada):
                lectura.cuenta(contenido, plantilla)

    def test_lo_que_no_se_puede_leer(self):
        for contenido, plantilla in ((b'no es un excel', ''), (b'a;b\x00', 'sedes'), (b'x', 'no-existe')):
            with self.subTest(contenido=contenido), self.assertRaises(lectura.FicheroInvalido):
                lectura.cuenta(contenido, plantilla)


class OtraImportacionLoTiene:
    """BLOQUEO tomado en otra conexión (otra importación en marcha: importa_global, la página...)."""

    def __enter__(self):
        import psycopg
        b = connection.settings_dict
        self.conexion = psycopg.connect(dbname=b['NAME'], host=b['HOST'], port=b['PORT'], user=b['USER'],
                                        password=b['PASSWORD'], autocommit=True)
        self.conexion.execute('SELECT pg_advisory_lock(%s)', [proceso.BLOQUEO])
        return self

    def suelta(self):
        self.conexion.execute('SELECT pg_advisory_unlock(%s)', [proceso.BLOQUEO])

    def __exit__(self, *_):
        self.conexion.close()       # y con ella, el candado


class SinEsperar(ConCopias, TestCase):
    """espera=False: si otra importación tiene BLOQUEO, Ocupada en vez de esperar a que acabe (y no se hace nada)."""

    @classmethod
    def setUpTestData(cls):
        cls.d = Datos()
        cls.libro = excel_con({'Sedes': SEDES, 'Ubicaciones': UBICACIONES})

    def nada_cambiado(self):
        self.assertEqual(list(Sede.objects.values_list('nombre', flat=True)), ['Sede central'])
        self.assertTrue(Maquina.objects.exists())

    def test_ocupada(self):
        i = importacion(CSV_SEDES.encode(), 'sedes')
        with OtraImportacionLoTiene():
            with self.assertRaises(proceso.Ocupada):
                proceso.analiza(self.libro, espera=False)
            with self.assertRaises(proceso.Ocupada):
                proceso.analiza(self.libro, modo=Importacion.Modo.SOBRESCRIBIR, espera=False)
            with self.assertRaises(proceso.Ocupada):
                proceso.importa(i, espera=False)
            # un CSV se revisa sin el candado (no guarda nada): como siempre
            self.assertEqual(proceso.analiza(CSV_SEDES.encode(), plantilla='sedes', espera=False).nuevas, 3)
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.COMPROBADA)
        self.nada_cambiado()
        self.assertEqual(self.hechas(), [])
        # sin nadie con el candado, lo de siempre
        self.assertEqual(proceso.analiza(self.libro, espera=False).nuevas, 4)
        self.assertEqual(proceso.importa(i, espera=False)['creadas'], 3)

    def test_con_espera_espera(self):
        i = importacion(CSV_SEDES.encode(), 'sedes')
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '30s'")     # si algo fallara, que la prueba no se quede colgada
        try:
            with OtraImportacionLoTiene() as otra:
                threading.Timer(0.5, otra.suelta).start()
                antes = time.monotonic()
                resultado = proceso.importa(i)
                self.assertGreaterEqual(time.monotonic() - antes, 0.4)
        finally:
            with connection.cursor() as cursor:
                cursor.execute('RESET lock_timeout')
        self.assertEqual(resultado['creadas'], 3)


class MaximoDelEnv(SimpleTestCase):
    """INVENTARIO_MAX_FILAS_IMPORTACION, del .env: sin ella, 50.000; si no es un entero de 1 o más, no arranca."""

    def con(self, valor, *orden):
        entorno = {k: v for k, v in os.environ.items() if k != 'INVENTARIO_MAX_FILAS_IMPORTACION'}
        if valor is not None:
            entorno['INVENTARIO_MAX_FILAS_IMPORTACION'] = valor
        return subprocess.run([sys.executable, *orden], cwd=settings.BASE_DIR, text=True, capture_output=True,
                              env=entorno)

    def test_el_valor(self):
        lee = ['-c', 'from config import settings; print(settings.INVENTARIO_MAX_FILAS_IMPORTACION)']
        for valor, sale in ((None, '50000'), ('', '50000'), (' 1234 ', '1234'), ('1', '1')):
            with self.subTest(valor=valor):
                r = self.con(valor, *lee)
                self.assertEqual((r.returncode, r.stdout.strip()), (0, sale), r.stderr)

    def test_lo_que_no_vale(self):
        for valor in ('abc', '0', '50.000', '-5', '1e5'):
            with self.subTest(valor=valor):
                r = self.con(valor, 'manage.py', 'check')
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(f'INVENTARIO_MAX_FILAS_IMPORTACION tiene que ser un número entero de filas, 1 o más y '
                              f'sin puntos: «{valor}» no vale', r.stderr)


class LaCola(TestCase):
    """La cola en la base (Tarea) y lo que guarda la importación de ella: al descartarla o importarla se vacía, y lo
    suyo que estaba en la cola se para."""

    def test_tarea(self):
        i = importacion(CSV_SEDES.encode(), 'sedes', en_segundo_plano=True)
        t = Tarea.objects.create(importacion=i, tipo=Tarea.Tipo.REVISAR)
        self.assertEqual((t.estado, t.activa, t.porcentaje, t.intentos, t.datos), ('en_cola', True, 0, 0, {}))
        t.estado, t.hechas, t.total = Tarea.Estado.EN_MARCHA, 1, 3
        self.assertEqual((t.activa, t.porcentaje), (True, 33))
        t.hechas, t.estado = 5, Tarea.Estado.HECHA
        self.assertEqual((t.activa, t.porcentaje), (False, 100))
        self.assertEqual(str(t), 'Revisar (hecha)')
        self.assertEqual(set(Tarea.ACTIVAS), {'en_cola', 'en_marcha'})
        self.assertEqual(list(i.tareas.all()), [t])

    def test_descartar(self):
        i = importacion(CSV_SEDES.encode(), 'sedes', en_segundo_plano=True, revision={'hojas': []},
                        errores_excel=b'xlsx')
        en_cola = Tarea.objects.create(importacion=i, tipo=Tarea.Tipo.IMPORTAR)
        hecha = Tarea.objects.create(importacion=i, tipo=Tarea.Tipo.REVISAR, estado=Tarea.Estado.HECHA)
        i.descarta()
        i.refresh_from_db()
        self.assertEqual((i.estado, bytes(i.contenido), i.revision, bytes(i.errores_excel)),
                         (Importacion.Estado.DESCARTADA, b'', {}, b''))
        en_cola.refresh_from_db()
        hecha.refresh_from_db()
        self.assertEqual((en_cola.estado, en_cola.error), (Tarea.Estado.PARADA, 'Se ha descartado la importación.'))
        self.assertIsNotNone(en_cola.terminada)
        self.assertEqual(hecha.estado, Tarea.Estado.HECHA)

    def test_descartar_las_antiguas(self):
        hace = timezone.now() - timedelta(days=Importacion.DIAS_SIN_IMPORTAR + 1)
        vieja = importacion(b'x', 'sedes', subida=hace, revision={'hojas': []}, errores_excel=b'xlsx')
        en_cola = Tarea.objects.create(importacion=vieja, tipo=Tarea.Tipo.REVISAR)
        # la que se está importando ahora: su fila está bloqueada, y no se espera a que acabe
        importandose = importacion(b'y', 'sedes', subida=hace)
        Tarea.objects.create(importacion=importandose, tipo=Tarea.Tipo.IMPORTAR, estado=Tarea.Estado.EN_MARCHA)
        reciente = importacion(b'z', 'sedes')
        self.assertEqual(Importacion.descarta_antiguas(), 1)
        estados = dict(Importacion.objects.values_list('pk', 'estado'))
        self.assertEqual([estados[vieja.pk], estados[importandose.pk], estados[reciente.pk]],
                         ['descartada', 'comprobada', 'comprobada'])
        vieja.refresh_from_db()
        self.assertEqual((bytes(vieja.contenido), vieja.revision, bytes(vieja.errores_excel)), (b'', {}, b''))
        en_cola.refresh_from_db()
        self.assertEqual(en_cola.estado, Tarea.Estado.PARADA)

    def test_al_importar_se_vacia(self):
        i = importacion(CSV_SEDES.encode(), 'sedes', revision={'hojas': []}, errores_excel=b'xlsx',
                        revisada=timezone.now())
        self.assertEqual(proceso.importa(i)['creadas'], 3)
        i.refresh_from_db()
        self.assertEqual((i.estado, bytes(i.contenido), i.revision, bytes(i.errores_excel)),
                         (Importacion.Estado.HECHA, b'', {}, b''))

    def test_sobrescribir_no_las_borra(self):
        from .sobrescribir import que_se_borra
        borrar, donde, anular = que_se_borra()
        self.assertFalse({Tarea, Importacion} & (set(borrar) | set(donde) | set(anular)))


class MigracionDeLasTareas(TestCase):
    """importacion 0002 (la cola: Tarea y lo que guarda cada importación de ella), en una base vacía y con los datos de
    ejemplo: las importaciones que ya había se quedan como estaban, al momento, sin revisión guardada ni tareas."""

    def migra(self, destino=None):
        """Hasta esa migración de importacion (sin decirla: hasta la última, la tabla del modelo de hoy)."""
        from django.db.migrations.executor import MigrationExecutor
        ejecutor = MigrationExecutor(connection)
        ejecutor.loader.build_graph()
        destino = destino or ejecutor.loader.graph.leaf_nodes('importacion')[0][1]
        ejecutor.migrate([('importacion', destino)])
        return ejecutor.loader.project_state([('importacion', destino)]).apps

    def de_antes(self):
        Vieja = self.migra('0001_initial').get_model('importacion', 'Importacion')
        hecha = Vieja.objects.create(fichero='hecha.xlsx', contenido=b'', estado='hecha', modo='cambios',
                                     entidad='sedes', importada=timezone.now(), resultado={'creadas': 2, 'hojas': []})
        sin_importar = Vieja.objects.create(fichero='sin_importar.csv', plantilla='sedes', contenido=CSV_SEDES.encode(),
                                            ignoradas={'Sedes': ['Otra']}, fijos={'sedes': {'estado': 'activa'}})
        campos = ('fichero', 'plantilla', 'estado', 'modo', 'entidad', 'es_global', 'importada', 'resultado',
                  'ignoradas', 'fijos', 'usuario_id', 'subida')
        antes = {o.pk: ([getattr(o, c) for c in campos], bytes(o.contenido)) for o in (hecha, sin_importar)}
        with connection.cursor() as cursor:     # sin eventos pendientes en lo que se va a cambiar
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        self.migra()            # esta y las de después: la tabla del modelo de hoy
        for pk, (valores, contenido) in antes.items():
            nueva = Importacion.objects.get(pk=pk)
            self.assertEqual(([getattr(nueva, c) for c in campos], bytes(nueva.contenido)), (valores, contenido))
            self.assertEqual((nueva.en_segundo_plano, nueva.revision, nueva.revisada, bytes(nueva.errores_excel)),
                             (False, {}, None, b''))
        self.assertFalse(Tarea.objects.exists())
        # y la cola, ya en marcha
        t = Tarea.objects.create(importacion_id=sin_importar.pk, tipo=Tarea.Tipo.REVISAR)
        self.assertEqual(Tarea.objects.get(pk=t.pk).estado, Tarea.Estado.EN_COLA)

    def test_en_una_base_vacia(self):
        self.de_antes()

    def test_con_los_datos_de_ejemplo(self):
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        self.de_antes()
        self.assertTrue(Maquina.objects.exists())
