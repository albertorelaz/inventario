"""
Pruebas de los plazos del escáner de Ajustes (escaner/parametros.py):
- sin los campos en Ajustes (o con un valor que no vale), los de siempre: 7 y 45 días y pasadas de 5 minutos, con los
  umbrales de siempre (15, 20 y 10 minutos y 300 s);
- con otros (Ajustes simulados en la única función que los lee), cambian la actividad de las IPs, su filtro y sus
  textos, los días para pasar a Candidata, los umbrales que se cuentan en pasadas (el escáner parado, la General
  retrasada, el hueco del histórico, lo que es «a la vez» en un conflicto, el margen del escaneo de puertos), la
  pasada del proceso de descubrimiento y los textos de las páginas;
- una pasada los lee una vez;
- guardados de verdad en Ajustes (sin simularlos), llegan igual a los plazos, a las páginas y a una pasada;
- el proceso de descubrimiento lanza la limpieza diaria a las 00:00 UTC, una sola vez al día y sin solaparse.
"""
import io
import signal
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from nucleo.models import Ajustes
from nucleo.pruebas import PruebaWeb, inet, red
from red import general
from red.models import DireccionIP, Segmento, actividades
from red.vistas import explicacion

from . import conflictos, parametros, periodicas
from .escucha import Escucha
from .management.commands import descubrimiento
from .models import Avistamiento, EstadoSegmento
from .parametros import Plazos
from .puertos import toca
from .tests import Proceso, equipo, estado, pasada, servidor

OTROS = {'dias_ip_reciente': 3, 'dias_candidata': 20, 'minutos_escaner': 10}


def con(**valores):
    """Ajustes con esos valores, en la única función que los lee (lo demás de Ajustes no cambia)."""
    return mock.patch.object(parametros, '_ajustes', return_value=SimpleNamespace(**valores))


class LosValores(SimpleTestCase):
    def test_los_de_siempre(self):
        with con():                     # Ajustes sin esos campos
            p = Plazos()
        self.assertEqual((p.dias_ip_reciente, p.dias_candidata, p.minutos_escaner), (7, 45, 5))
        self.assertEqual((p.reciente, p.candidata, p.pasada), (timedelta(days=7), timedelta(days=45), timedelta(minutes=5)))
        minutos = [int(x / timedelta(minutes=1)) for x in (p.parado, p.vivas, p.retrasado, p.hueco, p.simultaneo)]
        self.assertEqual(minutos, [15, 15, 20, 20, 10])
        self.assertEqual(p.margen_puertos, timedelta(seconds=300))
        self.assertEqual((p.texto_reciente, p.texto_candidata, p.texto_pasada, p.texto_parado, p.texto_retrasado,
                          p.texto_simultaneo), ('7 días', '45 días', '5 minutos', '15 minutos', '20 minutos', '10 minutos'))

    def test_otros(self):
        with con(**OTROS):
            p = Plazos()
            self.assertEqual((parametros.dias_ip_reciente(), parametros.dias_candidata(), parametros.minutos_escaner()),
                             (3, 20, 10))
        minutos = [int(x / timedelta(minutes=1)) for x in (p.parado, p.vivas, p.retrasado, p.hueco, p.simultaneo)]
        self.assertEqual(minutos, [30, 30, 40, 40, 20])
        self.assertEqual(p.margen_puertos, timedelta(minutes=10))
        self.assertEqual((p.texto_reciente, p.texto_candidata, p.texto_parado), ('3 días', '20 días', '30 minutos'))
        # el margen del escaneo de puertos, como mucho media hora (se mira cada hora)
        with con(minutos_escaner=60):
            self.assertEqual(Plazos().margen_puertos, timedelta(minutes=30))
        with con(dias_ip_reciente=1, minutos_escaner=1):
            p = Plazos()
        self.assertEqual((p.texto_reciente, p.texto_pasada), ('1 día', '1 minuto'))

    def test_los_que_no_valen(self):
        for malo in (0, -5, None, '10', True, 2.5):
            with self.subTest(malo=malo), con(dias_ip_reciente=malo, dias_candidata=malo, minutos_escaner=malo):
                p = Plazos()
                self.assertEqual((p.dias_ip_reciente, p.dias_candidata, p.minutos_escaner), (7, 45, 5))

    def test_de_un_objeto_ajustes(self):
        """Con los Ajustes que ya tiene quien llama (el escaneo de puertos), de ellos, sin volver a leerlos."""
        with mock.patch.object(parametros, '_ajustes', side_effect=AssertionError('no tenía que leerlos')):
            self.assertEqual(Plazos(SimpleNamespace(minutos_escaner=10)).minutos_escaner, 10)
            self.assertEqual(parametros.dias_candidata(SimpleNamespace()), 45)


class ConLaBase(TestCase):
    def test_ajustes_de_verdad(self):
        # los de la base: los de siempre (con o sin los campos en Ajustes)
        p = Plazos()
        self.assertEqual((p.dias_ip_reciente, p.dias_candidata, p.minutos_escaner), (7, 45, 5))

    def test_cuando_toca_el_escaneo_de_puertos(self):
        ahora = timezone.now()
        ajustes = SimpleNamespace(frecuencia_puertos=3, ultimo_escaneo_puertos=ahora - timedelta(hours=2, minutes=52))
        self.assertFalse(toca(ajustes, ahora))              # 5 minutos de margen: aún no
        ajustes.ultimo_escaneo_puertos = ahora - timedelta(hours=2, minutes=56)
        self.assertTrue(toca(ajustes, ahora))
        ajustes = SimpleNamespace(**OTROS, frecuencia_puertos=3, ultimo_escaneo_puertos=ahora - timedelta(hours=2, minutes=52))
        self.assertTrue(toca(ajustes, ahora))               # 10 minutos de margen
        ajustes.ultimo_escaneo_puertos = ahora - timedelta(hours=2, minutes=45)
        self.assertFalse(toca(ajustes, ahora))
        self.assertTrue(toca(Ajustes.actuales(), ahora))    # nunca se ha escaneado


class ConLosAjustesGuardados(PruebaWeb):
    """Los valores guardados en Ajustes (los campos de nucleo), sin simularlos: llegan a los plazos, a la actividad
    de las IPs y a las páginas."""

    def test_los_plazos_y_las_paginas(self):
        Ajustes.objects.update_or_create(pk=1, defaults=OTROS)
        p = Plazos()
        self.assertEqual((p.dias_ip_reciente, p.dias_candidata, p.minutos_escaner), (3, 20, 10))
        self.assertEqual(int(p.parado / timedelta(minutes=1)), 30)
        self.assertEqual(actividades()['reciente'][2], 'Ha respondido en los últimos 3 días')
        r = self.abre(reverse('escaner:escaner'))
        self.assertContains(r, 'Lo hace el escáner solo, cada 10 minutos')
        self.assertContains(r, 'los 20 días para pasar a Candidata')
        r = self.abre(reverse('red:segmento_ocupacion', args=[self.d.segmento.pk]))
        self.assertContains(r, 'Actividad: ● menos de 3 días · ◐ 3–20 días · ○ más de 20 días o nunca')


class LaActividad(PruebaWeb):
    """Una IP que respondió hace 5 días y otra hace 30: con 7 y 45 días, ● y ◐; con 3 y 20, ◐ y ○."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        ahora = timezone.now()
        cls.hace5 = DireccionIP.objects.create(direccion=inet('10.20.0.31/23'), ultima_respuesta=ahora - timedelta(days=5))
        cls.hace30 = DireccionIP.objects.create(direccion=inet('10.20.0.32/23'), ultima_respuesta=ahora - timedelta(days=30))

    def filtradas(self, actividad):
        r = self.abre(reverse('red:direccionip_lista') + f'?actividad={actividad}&q=10.20.0.3')
        return {str(o) for o in r.context['table'].data}

    def test_con_los_de_siempre(self):
        self.assertEqual((self.hace5.actividad, self.hace30.actividad), ('reciente', 'dudosa'))
        self.assertEqual(self.filtradas('reciente'), {'10.20.0.31'})
        self.assertEqual(self.filtradas('dudosa'), {'10.20.0.32'})
        self.assertEqual(actividades()['dudosa'][2], 'Respondió por última vez hace entre 7 y 45 días')
        self.assertEqual(actividades()['reciente'][2], 'Ha respondido en los últimos 7 días')

    def test_con_otros_dias(self):
        with con(**OTROS):
            self.assertEqual((self.hace5.actividad, self.hace30.actividad), ('dudosa', 'inactiva'))
            self.assertEqual(self.filtradas('reciente'), set())
            self.assertEqual(self.filtradas('dudosa'), {'10.20.0.31'})
            self.assertEqual(self.filtradas('inactiva'), {'10.20.0.32'})
            textos = actividades()
            self.assertEqual(textos['reciente'][2], 'Ha respondido en los últimos 3 días')
            self.assertEqual(textos['dudosa'][2], 'Respondió por última vez hace entre 3 y 20 días')
            self.assertEqual(textos['inactiva'][2], 'No responde desde hace más de 20 días, o nunca ha respondido')
            # las opciones del filtro, la tabla, la ficha y la leyenda del mapa
            r = self.abre(reverse('red:direccionip_lista'))
            opciones = dict(r.context['filter'].form.fields['actividad'].choices)
            self.assertEqual(opciones['dudosa'], '◐ Respondió por última vez hace entre 3 y 20 días')
            self.assertContains(r, 'title="Respondió por última vez hace entre 3 y 20 días"')
            r = self.abre(self.hace5.get_absolute_url())
            self.assertContains(r, 'Respondió por última vez hace entre 3 y 20 días')
            r = self.abre(self.d.ip_pc.get_absolute_url())
            self.assertContains(r, 'Si pasa 20 días sin responder')
            r = self.abre(reverse('red:segmento_ocupacion', args=[self.d.segmento.pk]))
            self.assertContains(r, 'Actividad: ● menos de 3 días · ◐ 3–20 días · ○ más de 20 días o nunca')
        self.assertIn('Lleva 20 días o más sin responder', explicacion('candidata', Plazos(SimpleNamespace(**OTROS))))
        self.assertIn('Lleva 45 días o más sin responder', explicacion('candidata'))


class LasPaginas(PruebaWeb):
    def test_pagina_del_escaner(self):
        hace = timezone.now() - timedelta(minutes=25)
        EstadoSegmento.objects.filter(pk=self.d.estado_segmento.pk).update(ultimo_intento=hace, ultimo_ok=hace)
        Avistamiento.objects.create(ip='10.20.0.33', metodo='Ping', desde=hace, hasta=hace)
        r = self.abre(reverse('escaner:escaner'))
        self.assertTrue(r.context['parado'])                # 25 minutos: más de 15
        self.assertContains(r, 'El escáner no ha pasado en los últimos 15 minutos')
        self.assertContains(r, 'los 45 días para pasar a Candidata')
        self.assertContains(r, 'Lo hace el escáner solo, cada 5 minutos')
        n = r.context['n_avistamientos']
        with con(**OTROS):
            r = self.abre(reverse('escaner:escaner'))
            self.assertFalse(r.context['parado'])           # con pasadas de 10 minutos, hasta 30
            self.assertEqual(r.context['n_avistamientos'], n + 1)
            self.assertContains(r, 'IPs vistas en los últimos 30 minutos')
            self.assertContains(r, 'los 20 días para pasar a Candidata')
            self.assertContains(r, 'Lo hace el escáner solo, cada 10 minutos')
            self.assertContains(r, '20 días sin responder (contados con el escáner funcionando)')
            r = self.abre(reverse('escaner:conflictos'))
            self.assertContains(r, 'si coinciden 20 minutos o más')
            self.assertContains(r, 'el escáner pregunta cada 10 minutos')
            r = self.abre(reverse('escaner:segmento_cambios', args=[self.d.segmento.pk]))
            self.assertContains(r, 'Lleva 20 días sin responder')
            r = self.abre(reverse('escaner:ip_historico', args=[self.d.ip_pc.pk]))
            self.assertContains(r, 'según el escáner (cada 10 minutos)')

    def test_general_del_segmento(self):
        ahora = timezone.now()
        EstadoSegmento.objects.filter(pk=self.d.estado_segmento.pk).update(ultimo_ok=ahora - timedelta(minutes=25))
        s = Segmento.objects.get(pk=self.d.segmento.pk)
        g = general.escaner_de(s, ahora)
        self.assertTrue(g['retrasado'])
        self.assertEqual(g['candidatas_desde'], s.estado_escaner.cobertura_desde + timedelta(days=45))
        self.assertContains(self.abre(s.get_absolute_url()), 'lleva más de 20 minutos sin pasar')
        with con(**OTROS):
            g = general.escaner_de(s, ahora)
            self.assertFalse(g['retrasado'])                # 25 minutos: menos de 40
            self.assertEqual(g['candidatas_desde'], s.estado_escaner.cobertura_desde + timedelta(days=20))
            EstadoSegmento.objects.filter(pk=s.estado_escaner.pk).update(ultimo_ok=ahora - timedelta(minutes=45))
            self.assertContains(self.abre(s.get_absolute_url()), 'lleva más de 40 minutos sin pasar')


class LaPasada(TestCase):
    """Los días de candidata y el hueco del histórico, en una pasada de verdad (con la red simulada)."""

    RED = {'10.20.0.0/23': [('10.20.0.60', '020000000060', '')]}

    @classmethod
    def setUpTestData(cls):
        ahora = timezone.now()
        cls.seg = Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        EstadoSegmento.objects.create(segmento=cls.seg, metodo='arp', ultimo_ok=ahora - timedelta(minutes=5),
                                      cobertura_desde=ahora - timedelta(days=60))
        servidor()
        cls.viva = equipo('pc-viva', '02:00:00:00:00:60', '10.20.0.60/23')
        cls.callada = equipo('pc-callada', '02:00:00:00:00:61', '10.20.0.61/23', ultima_respuesta=ahora - timedelta(days=25))
        # la viva respondió por última vez hace 30 minutos
        Avistamiento.objects.create(ip='10.20.0.60', mac='02:00:00:00:00:60', metodo='ARP',
                                    desde=ahora - timedelta(hours=2), hasta=ahora - timedelta(minutes=30))

    def test_con_los_de_siempre(self):
        pasada(arp=self.RED)
        self.assertEqual(estado(self.callada), 'asignada')            # 25 días: menos de 45
        # 30 minutos sin verse: más de 20, otro periodo
        self.assertEqual(Avistamiento.objects.filter(ip='10.20.0.60').count(), 2)

    def test_con_otros(self):
        with con(**OTROS):
            p = pasada(arp=self.RED)
        self.assertEqual(estado(self.callada), 'candidata')           # 25 días: más de 20
        self.assertIn('Lleva 20 días sin responder', next(t for o, _, _, t in p.cambios if o.pk == self.callada.pk))
        # con pasadas de 10 minutos el hueco es de 40: sigue el mismo periodo
        self.assertEqual(Avistamiento.objects.filter(ip='10.20.0.60').count(), 1)
        self.assertEqual(Avistamiento.objects.get(ip='10.20.0.60').hasta, p.ahora)

    def test_con_los_guardados_en_ajustes(self):
        Ajustes.objects.update_or_create(pk=1, defaults=OTROS)
        p = pasada(arp=self.RED)
        self.assertEqual(estado(self.callada), 'candidata')           # 25 días: más de 20
        self.assertEqual(p.plazos.minutos_escaner, 10)
        self.assertEqual(Avistamiento.objects.filter(ip='10.20.0.60').count(), 1)      # el hueco, de 40 minutos

    def test_los_lee_una_vez_por_pasada(self):
        with mock.patch.object(parametros, '_ajustes', return_value=SimpleNamespace(**OTROS)) as lee:
            pasada(arp=self.RED)
        self.assertEqual(lee.call_count, 1)


class LosConflictos(TestCase):
    """Dos MACs a la vez durante 15 minutos: con pasadas de 5 (10 minutos) es real; con pasadas de 10 (20), puntual."""

    @classmethod
    def setUpTestData(cls):
        ahora = timezone.now()
        for mac in ('02:00:00:00:00:80', '02:00:00:00:00:81'):
            Avistamiento.objects.create(ip='10.20.0.80', mac=mac, metodo='ARP', desde=ahora - timedelta(minutes=15),
                                        hasta=ahora)

    def test_a_la_vez(self):
        self.assertTrue(conflictos.calcula()[0]['real'])
        with con(**OTROS):
            self.assertFalse(conflictos.calcula()[0]['real'])
        self.assertTrue(conflictos.calcula(plazos=Plazos(SimpleNamespace(minutos_escaner=5)))[0]['real'])


class ElDescubrimiento(SimpleTestCase):
    def test_cada_cuanto_pasa_el_escaner(self):
        with mock.patch.object(parametros, 'minutos_escaner', return_value=10):
            self.assertEqual(descubrimiento.cada_escaner(), 600)
        # si la base no responde, lo de antes (al arrancar, lo de siempre)
        with mock.patch.object(parametros, 'minutos_escaner', side_effect=RuntimeError('sin base')):
            self.assertEqual(descubrimiento.cada_escaner(), 300)
            self.assertEqual(descubrimiento.cada_escaner(600), 600)
        self.assertEqual(periodicas.segundos(3600), 3600)

    def test_el_bucle_con_otros_minutos(self):
        """Arranca con 10 minutos y, al programar la siguiente, lee los nuevos (15)."""
        minutos = iter([10, 10, 15, 15, 15, 15, 15])
        lanzados, manejadores, reloj = [], {}, {'t': 1000.0, 'vueltas': 0}

        def lanza(orden):
            proceso = Proceso(orden, vivo=None if orden[-1] == 'escucha' else 0)
            lanzados.append((reloj['t'], proceso))
            return proceso

        def duerme(segundos):
            reloj['t'] += 10
            reloj['vueltas'] += 1
            if reloj['vueltas'] == 400:
                manejadores[signal.SIGTERM]()

        salida = io.StringIO()
        with mock.patch.object(signal, 'signal', side_effect=lambda s, h: manejadores.__setitem__(s, h)), \
                mock.patch.object(subprocess, 'Popen', side_effect=lanza), \
                mock.patch.object(descubrimiento.time, 'time', side_effect=lambda: reloj['t']), \
                mock.patch.object(descubrimiento.time, 'sleep', side_effect=duerme), \
                mock.patch.object(parametros, 'minutos_escaner', side_effect=lambda: next(minutos)):
            call_command('descubrimiento', stdout=salida)
        texto = salida.getvalue()
        self.assertIn('escáner cada 10 min', texto)
        self.assertIn('Escáner: ahora cada 15 min (Ajustes)', texto)
        # la primera a los 10 minutos en punto (1200 s), la segunda 10 minutos después y luego cada 15
        cuando = [t for t, p in lanzados if p.orden[-1] == 'escaner']
        self.assertEqual(cuando[:3], [1200.0, 1800.0, 2700.0])


MEDIANOCHE = datetime(2026, 11, 23, tzinfo=UTC).timestamp()


def utc(t):
    return datetime.fromtimestamp(t, UTC)


class UnaTareaDiaria(SimpleTestCase):
    """Una tarea de cada día en el descubrimiento (escaner/periodicas.py): a las 00:00 UTC, una sola vez y sin
    solaparse. Hoy no hay ninguna (la limpieza diaria la lanza el contenedor tareas: el descubrimiento entra en la base
    con la cuenta del escáner, que no puede borrar lo del inventario); aquí, con la limpieza puesta de mentira."""

    def bucle(self, horas, limpiezas, desde=MEDIANOCHE - 3 * 3600 + 17, paso=60):
        """El bucle del descubrimiento con el reloj de mentira (empieza a las 21:00:17 UTC, `paso` segundos por vuelta)
        y Popen simulado, durante esas horas. Cada limpieza dura las vueltas que dice `limpiezas` y acaba con su
        código. Devuelve (la salida, [(cuándo, proceso)] de las limpiezas)."""
        limpiezas = list(limpiezas)
        lanzados, manejadores, reloj = [], {}, {'t': desde, 'vueltas': 0}

        def lanza(orden):
            if orden[-1] == 'limpieza_diaria':
                vivas = [p for _, p in lanzados if p.orden[-1] == 'limpieza_diaria' and p.returncode is None]
                self.assertEqual(vivas, [], f'Dos limpiezas a la vez, a las {utc(reloj["t"])}')
                vivo, codigo = limpiezas.pop(0)
                proceso = Proceso(orden, vivo=vivo, codigo=codigo)
            else:
                proceso = Proceso(orden, vivo=None if orden[-1] == 'escucha' else 0)
            lanzados.append((reloj['t'], proceso))
            return proceso

        def duerme(segundos):
            reloj['t'] += paso
            reloj['vueltas'] += 1
            if reloj['vueltas'] == horas * 3600 // paso:
                manejadores[signal.SIGTERM]()

        salida = io.StringIO()
        with mock.patch.object(signal, 'signal', side_effect=lambda s, h: manejadores.__setitem__(s, h)), \
                mock.patch.object(subprocess, 'Popen', side_effect=lanza), \
                mock.patch.object(descubrimiento.time, 'time', side_effect=lambda: reloj['t']), \
                mock.patch.object(descubrimiento.time, 'sleep', side_effect=duerme), \
                mock.patch.object(parametros, 'minutos_escaner', return_value=5), \
                mock.patch.object(descubrimiento, 'TAREAS',
                                  [*descubrimiento.TAREAS, ('limpieza', ['limpieza_diaria'], periodicas.DIA)]):
            call_command('descubrimiento', stdout=salida)
        return salida.getvalue(), [(t, p) for t, p in lanzados if p.orden[-1] == 'limpieza_diaria']

    def test_la_limpieza_no_esta_en_el_descubrimiento(self):
        """La lanza el contenedor tareas (importacion/tests_segundo_plano.py)."""
        self.assertFalse([t for t in descubrimiento.TAREAS if 'limpieza_diaria' in t[1]])

    def test_a_las_00_utc(self):
        self.assertEqual(utc(periodicas.siguiente(86400, MEDIANOCHE - 1)), utc(MEDIANOCHE))
        self.assertEqual(utc(periodicas.siguiente(86400, MEDIANOCHE)), utc(MEDIANOCHE + 86400))
        self.assertEqual((periodicas.texto_cada(86400), periodicas.texto_cada(300)), ('cada día', 'cada 5 min'))

    def test_a_las_00_utc_una_vez_al_dia(self):
        """Arranca a las 21:00 UTC: no la lanza al arrancar, sino a las 00:00 UTC de cada uno de los tres días."""
        texto, lanzadas = self.bucle(3 * 24 + 2, [(2, 0)] * 3)
        self.assertIn('Descubrimiento en marcha: escucha de ARP y escáner cada 5 min, puertos cada 60 min, '
                      'puertos amplio cada 60 min, sondas cada 1 min, limpieza cada día', texto)
        self.assertEqual([utc(t) for t, _ in lanzadas],
                         [utc(MEDIANOCHE + dia * 86400 + 17) for dia in range(3)])     # en la primera vuelta del día
        self.assertTrue(all(p.orden[-1] == 'limpieza_diaria' and p.orden[1].endswith('manage.py') for _, p in lanzadas))
        self.assertNotIn('ha fallado', texto)

    def test_sin_solaparse(self):
        """La del primer día falla a las 2 horas; la del segundo dura 25 horas: la del tercero espera a que acabe y
        va justo después (nunca dos a la vez: lo comprueba bucle()); la del cuarto, otra vez a las 00:00 UTC."""
        texto, lanzadas = self.bucle(4 * 24 + 2, [(120, 1), (1500, 0), (2, 0), (2, 0)])
        self.assertIn('La pasada de limpieza ha fallado (código 1)', texto)
        cuando = [t for t, _ in lanzadas]
        self.assertEqual(cuando[:2], [MEDIANOCHE + 17, MEDIANOCHE + 86400 + 17])
        self.assertEqual(cuando[2], cuando[1] + 1501 * 60)     # en la vuelta en que acaba la segunda
        self.assertEqual(utc(cuando[2]).strftime('%d %H:%M'), '25 01:01')
        self.assertEqual(cuando[3], MEDIANOCHE + 3 * 86400 + 17)
        self.assertEqual(len(cuando), 4)


class LaEscucha(TestCase):
    def test_el_hueco_sale_de_los_minutos_del_escaner(self):
        with mock.patch('escaner.escucha.close_old_connections'), \
                mock.patch('escaner.sondas.interfaces',
                           return_value=[('eth0', '10.20.0.20', red('10.20.0.0/23'), '020000000020')]):
            e = Escucha(salida=lambda *_: None)
            self.assertEqual(e.hueco, timedelta(minutes=20))
            with con(**OTROS):
                e._carga_redes()
            self.assertEqual(e.hueco, timedelta(minutes=40))
