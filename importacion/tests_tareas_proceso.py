"""
Pruebas del proceso que atiende la cola de la importación en segundo plano (manage.py atiende_tareas, su Trabajador) con
la base de verdad: el Trabajador va en un hilo de la prueba (como el contenedor tareas), cada tarea en su propio hilo y
en su transacción, y el hilo principal apunta por dónde va por su propia conexión. Lo que apunta se ve mientras el
trabajo sigue a mitad; pararlo desde la página o al parar el proceso no guarda nada; nunca hay dos procesos; y si se
corta la conexión del trabajo o la del proceso, no queda nada a medias. Con datos mínimos inventados: un Excel con una
hoja Sedes de 3 filas.
"""
import io
import threading
import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import OperationalError, connection, connections, transaction
from django.test import TransactionTestCase

from ubicaciones.models import Sede

from . import avance, proceso, segundo_plano
from .management.commands.atiende_tareas import OTRO, OTRO_UNA, SE_PARA, SE_PARO_A_MITAD, Trabajador
from .models import Importacion, Tarea
from .segundo_plano import encola
from .tests import excel_con
from .tests_avance import CSV_SEDES, huella, importacion

REVISAR, IMPORTAR = Tarea.Tipo.REVISAR, Tarea.Tipo.IMPORTAR
EN_MARCHA = Tarea.Estado.EN_MARCHA
SEDES = [['Nombre *', 'Código'], ['Sede norte', 'N'], ['Sede sur', 'S'], ['Sede este', 'E']]
NOMBRES = [fila[0] for fila in SEDES[1:]]
EN_EL_GANCHO = 'En el gancho de la prueba'
PLAZO = 30          # segundos que se espera, como mucho, a que pase algo (la máquina la comparten varios)


def espera_a(condicion, plazo=PLAZO):
    """Espera a que condicion() sea verdad; si no lo es en el plazo, la prueba falla."""
    hasta = time.monotonic() + plazo
    while time.monotonic() < hasta:
        if valor := condicion():
            return valor
        time.sleep(0.02)
    raise AssertionError(f'No ha pasado en {plazo} s: {condicion}')


def corta(pid):
    """Corta la conexión de ese proceso de PostgreSQL (con el mismo rol: no hace falta ser superusuario)."""
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_terminate_backend(%s)', [pid])
        return cursor.fetchone()[0]


def pid_del_candado():
    """El proceso de PostgreSQL (la conexión) que tiene el candado del proceso de tareas, o None."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND granted "
                       'AND database = (SELECT oid FROM pg_database WHERE datname = current_database()) '
                       'AND classid = %s AND objid = %s AND objsubid = 1',
                       [segundo_plano.TRABAJADOR >> 32, segundo_plano.TRABAJADOR & 0xFFFFFFFF])
        fila = cursor.fetchone()
    return fila[0] if fila else None


class Gancho:
    """Para el trabajo justo después de `nombre` de `objetivo` (proceso._crea: dentro de la transacción de la
    importación, con las sedes ya creadas; Analisis._revisa, en una revisión): apunta una fase con 2 de las 3 filas de
    la hoja Sedes hechas, avisa (dentro), apunta la conexión del trabajo (pid) y espera a que la prueba lo suelte
    (soltar) o a que lo paren."""

    def __init__(self, objetivo, nombre):
        self.dentro, self.soltar, self.pid = threading.Event(), threading.Event(), None
        original = getattr(objetivo, nombre)

        def envuelta(*args, **kwargs):
            hecho = original(*args, **kwargs)
            self.para_aqui()
            return hecho
        self.parche = mock.patch.object(objetivo, nombre, envuelta)

    def para_aqui(self):
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_backend_pid()')
            self.pid = cursor.fetchone()[0]
        avance.fase(EN_EL_GANCHO, 3)
        avance.fila('Sedes')
        avance.fila('Sedes')
        self.dentro.set()
        while not self.soltar.is_set():
            avance.espera(0.02)     # si lo paran, Parada

    def __enter__(self):
        self.parche.start()
        return self

    def __exit__(self, *_):
        self.soltar.set()
        self.parche.stop()


class EnMarcha:
    """Un Trabajador atendiendo la cola en un hilo de la prueba, como el contenedor tareas (sin las señales: para() es
    lo que hace su manejador). Al salir, lo para y espera a que acabe."""

    def __init__(self, **opciones):
        self.salida = []
        self.t = Trabajador(self.salida.append, **{'cada': 0.05, 'reintento': 0.2, 'espera_al_parar': 10, **opciones})
        self.hilo = threading.Thread(target=self._atiende, daemon=True)

    def _atiende(self):
        try:
            self.t.atiende()
        finally:
            connections.close_all()

    def dice(self, texto):
        return any(texto in linea for linea in self.salida)

    def __enter__(self):
        self.hilo.start()
        return self

    def __exit__(self, *_):
        self.t.para('Fin de la prueba.')
        self.hilo.join(PLAZO)


class ElProcesoDeTareas(TransactionTestCase):
    serialized_rollback = True      # empieza con lo que crean las migraciones (y lo deja así al acabar)

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('admin.tareas', '', None)
        self.libro = excel_con({'Sedes': SEDES})

    def nueva(self, tipo):
        i = importacion(self.libro, usuario=self.admin)
        datos = {'huella': huella(i, self.admin)} if tipo == IMPORTAR else {}
        return i, encola(i, tipo, self.admin, **datos)

    def tarea(self, t):
        return Tarea.objects.get(pk=t.pk)

    def acabada(self, t):
        espera_a(lambda: self.tarea(t).estado != EN_MARCHA)
        t.refresh_from_db()
        return t

    def nada_guardado(self, i):
        i.refresh_from_db()
        self.assertEqual((i.estado, i.resultado, i.revision), (Importacion.Estado.COMPROBADA, {}, {}))
        self.assertTrue(bytes(i.contenido))
        self.assertFalse(Sede.objects.filter(nombre__in=NOMBRES).exists())

    def test_lo_que_apunta_se_ve_mientras_tanto(self):
        i, t = self.nueva(IMPORTAR)
        with Gancho(proceso, '_crea') as gancho, EnMarcha() as m:
            espera_a(gancho.dentro.is_set)
            espera_a(lambda: self.tarea(t).fase == EN_EL_GANCHO)
            va = self.tarea(t)
            self.assertEqual((va.estado, va.hoja, va.hechas, va.total, va.porcentaje), (EN_MARCHA, 'Sedes', 2, 3, 66))
            espera_a(lambda: self.tarea(t).latido > va.latido)     # y lo sigue apuntando
            # mientras, el trabajo sigue dentro de su transacción: lo creado aún no se ve y la importación está
            # bloqueada; la fila de la tarea, no (por eso se ve su avance)
            self.assertFalse(Sede.objects.filter(nombre__in=NOMBRES).exists())
            with self.assertRaises(OperationalError), transaction.atomic():
                list(Importacion.objects.select_for_update(nowait=True).filter(pk=i.pk))
            with transaction.atomic():
                self.assertEqual(Tarea.objects.select_for_update(nowait=True).get(pk=t.pk), t)
            gancho.soltar.set()
            t = self.acabada(t)
        self.assertEqual((t.estado, t.error), (Tarea.Estado.HECHA, ''))
        self.assertIsNotNone(t.terminada)
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.HECHA)
        self.assertEqual(sorted(Sede.objects.filter(nombre__in=NOMBRES).values_list('nombre', flat=True)),
                         sorted(NOMBRES))
        self.assertEqual(m.salida[0], f'Tarea {t.pk}: empieza a importar «prueba.xlsx» (importación {i.pk}, de '
                                      'admin.tareas).')
        self.assertRegex(m.salida[1], rf'^Tarea {t.pk}: hecha \((menos de 1 s|\d+ s)\)\.$')
        self.assertFalse(segundo_plano.trabajador_en_marcha())     # al salir, suelta el candado

    def test_parada_desde_su_pagina(self):
        i, t = self.nueva(IMPORTAR)
        with Gancho(proceso, '_crea') as gancho, EnMarcha() as m:
            espera_a(gancho.dentro.is_set)
            Tarea.objects.filter(pk=t.pk).update(parar=True)        # lo que hace Parar en la página
            t = self.acabada(t)
        self.assertEqual((t.estado, t.error), (Tarea.Estado.PARADA, segundo_plano.PARADA_POR_QUIEN_LA_PIDIO))
        self.assertIsNotNone(t.terminada)
        self.nada_guardado(i)
        self.assertTrue(m.dice(f'Tarea {t.pk}: la paran desde su página.'))

    def test_al_parar_el_proceso(self):
        # SIGTERM (docker stop, actualizar.sh): la revisión vuelve a la cola sin contar como intento
        i, t = self.nueva(REVISAR)
        with Gancho(proceso.Analisis, '_revisa') as gancho, EnMarcha() as m:
            espera_a(gancho.dentro.is_set)
            m.t.para(SE_PARA)           # lo que hace su manejador
            m.hilo.join(PLAZO)
            self.assertFalse(m.hilo.is_alive())
        t.refresh_from_db()
        self.assertEqual((t.estado, t.intentos, t.error, t.terminada), (Tarea.Estado.EN_COLA, 0, SE_PARA, None))
        self.nada_guardado(i)
        self.assertIsNone(i.revisada)
        self.assertTrue(m.dice(f'Tarea {t.pk}: vuelve a la cola ('))
        self.assertFalse(segundo_plano.trabajador_en_marcha())
        # la importación queda «interrumpida», sin nada guardado: se vuelve a lanzar desde su página
        Tarea.objects.filter(pk=t.pk).update(estado=Tarea.Estado.PARADA)
        i, t = self.nueva(IMPORTAR)
        with Gancho(proceso, '_crea') as gancho, EnMarcha() as m:
            espera_a(gancho.dentro.is_set)
            m.t.para(SE_PARA)
            m.hilo.join(PLAZO)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.error), (Tarea.Estado.INTERRUMPIDA, SE_PARA))
        self.assertIsNotNone(t.terminada)
        self.nada_guardado(i)

    def test_un_segundo_proceso_no_toma_el_candado(self):
        with EnMarcha() as m:
            espera_a(lambda: m.t.candado)
            self.assertTrue(segundo_plano.trabajador_en_marcha())
            salida = []
            otro = Trabajador(salida.append)
            self.assertFalse(otro.toma())
            self.assertFalse(otro.toma())
            self.assertEqual(salida, [OTRO])       # lo dice una vez mientras espera
            with self.assertRaisesMessage(CommandError, OTRO_UNA):
                call_command('atiende_tareas', una=True, stdout=io.StringIO())
        self.assertFalse(m.hilo.is_alive())
        self.assertFalse(segundo_plano.trabajador_en_marcha())

    def test_la_conexion_del_trabajo_cortada(self):
        i, t = self.nueva(IMPORTAR)
        with self.assertLogs('importacion.segundo_plano', 'ERROR'), Gancho(proceso, '_crea') as gancho, EnMarcha():
            espera_a(gancho.dentro.is_set)
            self.assertTrue(corta(gancho.pid))
            gancho.soltar.set()
            t = self.acabada(t)
        self.assertEqual((t.estado, t.error), (Tarea.Estado.FALLIDA, segundo_plano.INESPERADO))
        self.nada_guardado(i)

    def test_se_cae_a_mitad_y_vuelve_a_arrancar(self):
        # se cae el proceso entero (sus dos conexiones): la tarea se queda «en marcha» hasta que vuelve a arrancar
        i, t = self.nueva(IMPORTAR)
        with Gancho(proceso, '_crea') as gancho, EnMarcha(reintento=60) as caido:
            espera_a(gancho.dentro.is_set)
            self.assertTrue(corta(gancho.pid))
            self.assertTrue(corta(pid_del_candado()))
            espera_a(lambda: not segundo_plano.trabajador_en_marcha())
            # el caído ya no está (espera a la base): lo que dejó, «en marcha»
            espera_a(lambda: caido.dice('Se ha perdido la conexión con la base'))
            self.assertEqual(self.tarea(t).estado, EN_MARCHA)
            with EnMarcha() as nuevo:
                espera_a(lambda: nuevo.t.candado)
                t = self.acabada(t)
            self.assertEqual((t.estado, t.error), (Tarea.Estado.INTERRUMPIDA, SE_PARO_A_MITAD))
            self.assertTrue(nuevo.dice('1 tarea se había quedado a mitad'))
        t.refresh_from_db()
        self.assertEqual(t.estado, Tarea.Estado.INTERRUMPIDA)       # el caído ya no la toca
        self.nada_guardado(i)

    def test_la_conexion_del_proceso_cortada(self):
        i, t = self.nueva(IMPORTAR)
        with Gancho(proceso, '_crea') as gancho, EnMarcha() as m:
            espera_a(gancho.dentro.is_set)
            antes = espera_a(pid_del_candado)
            self.assertTrue(corta(antes))
            # vuelve a tomar el candado, con otra conexión, y no toca la tarea que sigue en su hilo
            espera_a(lambda: (pid := pid_del_candado()) is not None and pid != antes)
            self.assertTrue(m.dice('Se ha perdido la conexión con la base'))
            va = self.tarea(t)
            self.assertEqual((va.estado, va.error), (EN_MARCHA, ''))
            espera_a(lambda: self.tarea(t).latido > va.latido)     # y sigue apuntando su avance
            self.assertFalse(m.dice('se había quedado a mitad'))
            gancho.soltar.set()
            t = self.acabada(t)
        self.assertEqual((t.estado, t.error), (Tarea.Estado.HECHA, ''))
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.HECHA)
        self.assertEqual(Sede.objects.filter(nombre__in=NOMBRES).count(), 3)

    def test_una_con_su_hilo(self):
        # manage.py atiende_tareas --una: con el Trabajador, su hilo y su avance, hasta vaciar la cola
        revisada = importacion(CSV_SEDES.encode(), 'sedes', usuario=self.admin)
        revisar = encola(revisada, REVISAR, self.admin)
        i, importar = self.nueva(IMPORTAR)
        salida = io.StringIO()
        call_command('atiende_tareas', una=True, cada=0.05, stdout=salida)
        lineas = salida.getvalue().splitlines()
        self.assertEqual(len(lineas), 5, lineas)
        self.assertEqual(lineas[0], f'Tarea {revisar.pk}: empieza a revisar «prueba.csv» (importación {revisada.pk}, '
                                    'de admin.tareas).')
        self.assertRegex(lineas[1], rf'^Tarea {revisar.pk}: hecha \(')
        self.assertEqual(lineas[2], f'Tarea {importar.pk}: empieza a importar «prueba.xlsx» (importación {i.pk}, de '
                                    'admin.tareas).')
        self.assertRegex(lineas[3], rf'^Tarea {importar.pk}: hecha \(')
        self.assertEqual(lineas[4], 'Cola vacía: 2 tareas atendidas.')
        revisada.refresh_from_db()
        self.assertEqual((revisada.revision['nuevas'], revisada.revision['errores']), (3, 0))
        i.refresh_from_db()
        self.assertEqual(i.estado, Importacion.Estado.HECHA)
        self.assertFalse(segundo_plano.trabajador_en_marcha())
