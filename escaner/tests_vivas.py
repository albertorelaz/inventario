"""
Pruebas de Visto por última vez y de la Apagada automática de las máquinas (escaner/vivas.py): de qué sale el «visto»
(la IP, una MAC vista o la lectura SNMP), cuándo pasa una máquina a Apagada (solo con el descubrimiento mirando donde
se la veía) y cuándo vuelve a Activa, qué máquinas no se tocan nunca, el historial, las horas de Ajustes, las consultas
fijas y que la pasada del escáner y la ronda SNMP lo llaman. Sin red: las IPs y los estados del escáner se crean con el
ORM. Las MACs son inventadas (00:00:5E:00:53:xx).
"""
from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from conexiones.models import MacVista
from maquinas.models import MAC, CategoriaMaquina, Maquina
from nucleo.historial import modelo_eventos
from nucleo.models import Ajustes
from nucleo.pruebas import inet, red
from red.models import DireccionIP, Segmento

from . import vivas
from .models import EstadoSegmento, LecturaSNMP
from .motor import Pasada
from .snmp import ronda


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ahora = timezone.now().replace(microsecond=0)
        cls.seg = Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        cls.estado = EstadoSegmento.objects.create(segmento=cls.seg, metodo='arp',
                                                   ultimo_ok=cls.ahora - timedelta(minutes=5),
                                                   ultimo_intento=cls.ahora - timedelta(minutes=5),
                                                   cobertura_desde=cls.ahora - timedelta(days=10))
        cls.sin_escanear = Segmento.objects.create(red=red('192.168.50.0/24'), escanear=False)
        switch = CategoriaMaquina.objects.get(nombre='Switch')
        cls.sw = Maquina.objects.create(nombre='sw-planta1', categoria=switch)

    def maquina(self, nombre, ip=None, horas=None, estado='activa', mac=None, **campos):
        """Una máquina; con su IP, que respondió hace `horas` horas (None: nunca), y su MAC."""
        m = Maquina.objects.create(nombre=nombre, estado=estado, **campos)
        if ip:
            DireccionIP.objects.create(direccion=inet(ip), maquina=m, estado='asignada',
                                       ultima_respuesta=None if horas is None else self.ahora - timedelta(hours=horas))
        if mac:
            MAC.objects.create(direccion=mac, maquina=m)
        return m

    def vista(self, mac, horas, switch=None):
        return MacVista.objects.create(switch=switch or self.sw, mac=mac, origen='snmp',
                                       ultima_vez=self.ahora - timedelta(hours=horas))

    def leido(self, maquina, horas):
        return LecturaSNMP.objects.update_or_create(
            maquina=maquina, defaults={'ultima': self.ahora - timedelta(hours=horas),
                                       'ultima_buena': self.ahora - timedelta(hours=horas)})[0]

    def estado_de(self, m):
        return Maquina.objects.get(pk=m.pk).estado


class Visto(Base):
    def test_por_la_ip_por_una_mac_vista_y_por_la_lectura_snmp(self):
        por_ip = self.maquina('pc-ip', '10.20.0.30/23', horas=3)
        DireccionIP.objects.create(direccion=inet('10.20.0.31/23'), maquina=por_ip, estado='asignada',
                                   ultima_respuesta=self.ahora - timedelta(hours=1))
        por_mac = self.maquina('pc-mac', '10.20.0.32/23', horas=50, mac='00:00:5e:00:53:01')
        self.vista('00:00:5e:00:53:01', horas=2)
        self.vista('00:00:5e:00:53:01', horas=9, switch=Maquina.objects.create(nombre='sw-core'))
        por_snmp = self.maquina('srv-snmp')
        self.leido(por_snmp, horas=4)
        nunca = self.maquina('pc-nunca', '10.20.0.33/23')
        vistos = vivas.vistos(Maquina.objects.all())
        self.assertEqual(vistos[por_ip.pk], self.ahora - timedelta(hours=1))
        self.assertEqual(vistos[por_mac.pk], self.ahora - timedelta(hours=2))
        self.assertEqual(vistos[por_snmp.pk], self.ahora - timedelta(hours=4))
        self.assertNotIn(nunca.pk, vistos)
        self.assertNotIn(self.sw.pk, vistos)

    def test_una_lectura_que_falla_no_cuenta(self):
        m = self.maquina('srv-snmp')
        LecturaSNMP.objects.create(maquina=m, ultima=self.ahora, ultima_buena=None, error='no responde')
        self.assertEqual(vivas.vistos(Maquina.objects.all()), {})


class Apagada(Base):
    def test_a_las_24_horas_con_cobertura_y_con_su_historial(self):
        m = self.maquina('pc-01', '10.20.0.30/23', horas=30)
        reciente = self.maquina('pc-02', '10.20.0.31/23', horas=23)
        resultado = vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'apagada')
        self.assertEqual(self.estado_de(reciente), 'activa')
        self.assertEqual([x.pk for x, _ in resultado.apagadas], [m.pk])
        self.assertEqual(resultado.texto(), 'Máquinas: 1 a Apagada.')
        evento = modelo_eventos(Maquina).objects.filter(pgh_obj_id=m.pk).order_by('pgh_id').last()
        self.assertEqual(evento.estado, 'apagada')
        self.assertEqual(evento.pgh_context.metadata['usuario'], 'Escáner')
        visto = timezone.localtime(self.ahora - timedelta(hours=30))
        self.assertEqual(evento.pgh_context.metadata['motivo'],
                         f'Activa → Apagada: lleva 30 horas sin responder (visto por última vez: '
                         f'{visto:%d/%m/%Y %H:%M}).')
        # la siguiente vez no cambia nada
        self.assertEqual(vivas.al_dia(self.ahora).texto(), '')

    def test_sin_cobertura_no(self):
        m = self.maquina('pc-01', '10.20.0.30/23', horas=30)
        # el escáner parado: la última pasada buena, de hace una hora
        EstadoSegmento.objects.filter(pk=self.estado.pk).update(ultimo_ok=self.ahora - timedelta(hours=1))
        vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'activa')
        # el escáner ve el segmento desde hace poco (después del plazo): tampoco
        EstadoSegmento.objects.filter(pk=self.estado.pk).update(ultimo_ok=self.ahora - timedelta(minutes=5),
                                                                cobertura_desde=self.ahora - timedelta(hours=2))
        vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'activa')

    def test_en_un_segmento_sin_escanear_no(self):
        m = self.maquina('pc-01', '192.168.50.7/24', horas=30)
        fuera = self.maquina('pc-02', '172.31.0.7/24', horas=30)        # en ningún segmento
        vivas.al_dia(self.ahora)
        self.assertEqual((self.estado_de(m), self.estado_de(fuera)), ('activa', 'activa'))

    def test_por_la_mac_con_el_switch_leido_bien(self):
        m = self.maquina('pc-01', mac='00:00:5e:00:53:02')
        self.vista('00:00:5e:00:53:02', horas=30)
        self.leido(self.sw, horas=0.2)
        vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'apagada')

    def test_por_la_mac_con_el_switch_sin_leer_no(self):
        m = self.maquina('pc-01', mac='00:00:5e:00:53:02')
        self.vista('00:00:5e:00:53:02', horas=30)
        self.leido(self.sw, horas=26)               # el switch tampoco se lee bien desde antes del plazo
        sin_lectura = self.maquina('pc-02', mac='00:00:5e:00:53:03')
        self.vista('00:00:5e:00:53:03', horas=30)
        vivas.al_dia(self.ahora)
        self.assertEqual((self.estado_de(m), self.estado_de(sin_lectura)), ('activa', 'activa'))

    def test_cuenta_el_switch_donde_se_vio_por_ultima_vez(self):
        m = self.maquina('pc-01', mac='00:00:5e:00:53:02')
        otro = Maquina.objects.create(nombre='sw-core')
        self.vista('00:00:5e:00:53:02', horas=40, switch=otro)
        self.vista('00:00:5e:00:53:02', horas=30)              # la última, en sw-planta1, que no se lee
        self.leido(otro, horas=0.2)
        vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'activa')

    def test_horas_de_ajustes(self):
        ajustes = Ajustes.actuales()
        ajustes.horas_apagada = 1
        ajustes.save()
        m = self.maquina('pc-01', '10.20.0.30/23', horas=2)
        vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'apagada')
        evento = modelo_eventos(Maquina).objects.filter(pgh_obj_id=m.pk).order_by('pgh_id').last()
        self.assertIn('lleva 2 horas sin responder', evento.pgh_context.metadata['motivo'])

    def test_solo_si_sigue_activa(self):
        """La pasada y la ronda pueden coincidir: si otra ya la ha cambiado, no se cambia otra vez."""
        m = self.maquina('pc-01', '10.20.0.30/23', horas=30)
        original = vivas._cambia

        def antes_otro(Maq, maquina, antes, despues, motivo, ahora):
            Maquina.objects.filter(pk=maquina.pk).update(estado='averiada')
            return original(Maq, maquina, antes, despues, motivo, ahora)

        with mock.patch.object(vivas, '_cambia', antes_otro):
            resultado = vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'averiada')
        self.assertEqual(resultado.apagadas, [])


class NoSeTocan(Base):
    def test_ni_las_excluidas_ni_las_averiadas_ni_las_que_no_se_han_visto(self):
        excluida = self.maquina('pc-excluida', '10.20.0.30/23', horas=30, excluir_descubrimiento=True)
        averiada = self.maquina('pc-averiada', '10.20.0.31/23', horas=30, estado='averiada')
        averiada_viva = self.maquina('pc-averiada-2', '10.20.0.34/23', horas=1, estado='averiada')
        nunca = self.maquina('pc-nunca', '10.20.0.32/23')
        apagada_excluida = self.maquina('pc-apagada', '10.20.0.33/23', horas=1, estado='apagada',
                                        excluir_descubrimiento=True)
        self.assertEqual(vivas.al_dia(self.ahora).texto(), '')
        self.assertEqual([self.estado_de(m) for m in (excluida, averiada, averiada_viva, nunca, apagada_excluida)],
                         ['activa', 'averiada', 'averiada', 'activa', 'apagada'])

    def test_una_retirada_ni_se_apaga_ni_vuelve(self):
        retirada = self.maquina('pc-retirada', '10.20.0.30/23', horas=30, estado='retirada')
        vuelve = self.maquina('pc-retirada-2', '10.20.0.31/23', horas=1, estado='retirada')
        self.assertEqual(vivas.al_dia(self.ahora).texto(), '')
        self.assertEqual((self.estado_de(retirada), self.estado_de(vuelve)), ('retirada', 'retirada'))


class VuelveAActiva(Base):
    def test_vuelve_a_responder(self):
        m = self.maquina('pc-01', '10.20.0.30/23', horas=30)
        vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'apagada')
        # responde después de pasar a Apagada (la foto del cambio lleva la hora de la base de datos)
        DireccionIP.objects.filter(maquina=m).update(ultima_respuesta=timezone.now())
        resultado = vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'activa')
        self.assertEqual(resultado.texto(), 'Máquinas: 1 a Activa.')
        evento = modelo_eventos(Maquina).objects.filter(pgh_obj_id=m.pk).order_by('pgh_id').last()
        self.assertEqual((evento.estado, evento.pgh_context.metadata['usuario'], evento.pgh_context.metadata['motivo']),
                         ('activa', 'Escáner', 'Apagada → Activa: vuelve a responder.'))

    def test_tambien_la_apagada_a_mano(self):
        m = self.maquina('pc-01', '10.20.0.30/23', horas=0, estado='apagada')
        por_snmp = self.maquina('srv-01', estado='apagada')
        self.leido(por_snmp, horas=0.5)
        sigue = self.maquina('pc-02', '10.20.0.31/23', horas=30, estado='apagada')
        nunca = self.maquina('pc-03', '10.20.0.32/23', estado='apagada')
        for x in (m, por_snmp):
            self.cambios(x, ('apagada', 2))          # puestas Apagadas hace dos horas: han respondido después
        vivas.al_dia(self.ahora)
        self.assertEqual([self.estado_de(x) for x in (m, por_snmp, sigue, nunca)],
                         ['activa', 'activa', 'apagada', 'apagada'])


    def cambios(self, m, *estados):
        """El historial de la máquina con esos (estado, hace cuántas horas), en orden: sustituye al que tenga."""
        Evento = modelo_eventos(Maquina)
        Evento.objects.filter(pgh_obj_id=m.pk).delete()
        for i, (estado, horas) in enumerate(estados):
            # con la descripción cambiada, cada paso deja su foto aunque el estado sea el mismo
            Maquina.objects.filter(pk=m.pk).update(estado=estado, descripcion=f'paso {i}')
            ultimo = Evento.objects.filter(pgh_obj_id=m.pk).order_by('-pgh_id').first()
            Evento.objects.filter(pk=ultimo.pk).update(pgh_created_at=self.ahora - timedelta(hours=horas))

    def test_la_apagada_a_mano_despues_de_su_ultima_respuesta_no_vuelve(self):
        """Se apaga y se pone Apagada a mano media hora después de su última respuesta: no ha vuelto a responder, así
        que sigue Apagada (y no salta de Apagada a Activa y otra vez a Apagada). Cuando responde, vuelve."""
        m = self.maquina('pc-01', '10.20.0.30/23', horas=1)
        self.cambios(m, ('activa', 240), ('apagada', 0.5))
        self.assertEqual(vivas.al_dia(self.ahora).texto(), '')
        self.assertEqual(self.estado_de(m), 'apagada')
        DireccionIP.objects.filter(maquina=m).update(ultima_respuesta=self.ahora - timedelta(minutes=10))
        self.assertEqual(vivas.al_dia(self.ahora).texto(), 'Máquinas: 1 a Activa.')
        self.assertEqual(self.estado_de(m), 'activa')

    def test_cuenta_la_ultima_vez_que_paso_a_apagada(self):
        m = self.maquina('pc-01', '10.20.0.30/23', horas=1)
        # Apagada hace diez días, Activa hace cinco y otra vez Apagada hace media hora: lo de hace una hora no vale
        self.cambios(m, ('apagada', 240), ('activa', 120), ('apagada', 0.5))
        vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'apagada')
        # y las fotos en las que solo cambia otra cosa no mueven desde cuándo está Apagada
        self.cambios(m, ('activa', 240), ('apagada', 2), ('apagada', 0.2))
        vivas.al_dia(self.ahora)
        self.assertEqual(self.estado_de(m), 'activa')


class Consultas(Base):
    def cuantas(self):
        with CaptureQueriesContext(connection) as c:
            resultado = vivas.al_dia(self.ahora)
        self.assertEqual(resultado.texto(), '')
        return len(c.captured_queries)

    def test_fijas_con_1_y_con_30_maquinas(self):
        for i in range(1):
            self.maquina(f'pc-{i}', f'10.20.0.{100 + i}/23', horas=1, mac=f'00:00:5e:00:53:{i:02x}')
        una = self.cuantas()
        for i in range(1, 30):
            m = self.maquina(f'pc-{i}', f'10.20.0.{100 + i}/23', horas=1, mac=f'00:00:5e:00:53:{i:02x}')
            self.vista(f'00:00:5e:00:53:{i:02x}', horas=2)
            self.leido(m, horas=3)
        self.assertEqual(self.cuantas(), una)

    def test_un_cambio_mas_cuesta_una_consulta(self):
        self.maquina('pc-0', '10.20.0.100/23', horas=30)
        with CaptureQueriesContext(connection) as c:
            self.assertEqual(len(vivas.al_dia(self.ahora).apagadas), 1)
        con_uno = len(c.captured_queries)
        for i in range(1, 30):
            self.maquina(f'pc-{i}', f'10.20.0.{100 + i}/23', horas=30)
        Maquina.objects.filter(nombre__startswith='pc-').update(estado='activa')
        with CaptureQueriesContext(connection) as c:
            self.assertEqual(len(vivas.al_dia(self.ahora).apagadas), 30)
        self.assertEqual(len(c.captured_queries), con_uno + 29)


class ElCampo(Base):
    def visto(self, m):
        return Maquina.objects.get(pk=m.pk).visto_por_ultima_vez

    def test_solo_hacia_delante_y_sin_historial(self):
        m = self.maquina('pc-01', '10.20.0.30/23', horas=2)
        eventos = modelo_eventos(Maquina).objects.filter(pgh_obj_id=m.pk)
        antes = eventos.count()
        self.assertEqual(vivas.al_dia(self.ahora).vistos, 1)
        self.assertEqual(self.visto(m), self.ahora - timedelta(hours=2))
        # responde otra vez: avanza
        DireccionIP.objects.filter(maquina=m).update(ultima_respuesta=self.ahora - timedelta(hours=1))
        self.assertEqual(vivas.al_dia(self.ahora).vistos, 1)
        self.assertEqual(self.visto(m), self.ahora - timedelta(hours=1))
        # algo más nuevo que lo visto (lo puso antes otra cosa): no vuelve atrás
        Maquina.objects.filter(pk=m.pk).update(visto_por_ultima_vez=self.ahora)
        self.assertEqual(vivas.al_dia(self.ahora).vistos, 0)
        self.assertEqual(self.visto(m), self.ahora)
        self.assertEqual(eventos.count(), antes)

    def test_por_la_mac_vista_y_la_lectura_snmp_y_nunca_vacio(self):
        por_mac = self.maquina('pc-mac', mac='00:00:5e:00:53:05')
        self.vista('00:00:5e:00:53:05', horas=3)
        por_snmp = self.maquina('srv-snmp')
        self.leido(por_snmp, horas=0.5)
        nunca = self.maquina('pc-nunca', '10.20.0.33/23')
        self.assertEqual(vivas.al_dia(self.ahora).vistos, 2)
        self.assertEqual((self.visto(por_mac), self.visto(por_snmp), self.visto(nunca)),
                         (self.ahora - timedelta(hours=3), self.ahora - timedelta(minutes=30), None))

    def test_tambien_el_de_las_que_no_toca_el_escaner(self):
        """El Visto por última vez se pone en todas: lo que no se toca en las excluidas y retiradas es su estado."""
        retirada = self.maquina('pc-retirada', '10.20.0.30/23', horas=2, estado='retirada')
        vivas.al_dia(self.ahora)
        self.assertEqual(self.visto(retirada), self.ahora - timedelta(hours=2))
        self.assertEqual(self.estado_de(retirada), 'retirada')


class LoLlaman(Base):
    def test_la_pasada_del_escaner(self):
        pasos = {n: mock.DEFAULT for n in ('_carga', '_barre', '_analiza', '_guarda', '_informe')}
        with mock.patch.multiple(Pasada, **pasos), mock.patch.object(vivas, 'al_dia') as al_dia:
            p = Pasada(salida=lambda *a: None).ejecuta()
            al_dia.assert_called_once_with(p.ahora, p.plazos)
            Pasada(simular=True, salida=lambda *a: None).ejecuta()
            al_dia.assert_called_once()

    def test_la_pasada_sigue_si_falla(self):
        salida = []
        pasos = {n: mock.DEFAULT for n in ('_carga', '_barre', '_analiza', '_guarda', '_informe')}
        with mock.patch.multiple(Pasada, **pasos), mock.patch.object(vivas, 'al_dia', side_effect=RuntimeError('x')):
            p = Pasada(salida=salida.append).ejecuta()
        self.assertIsNone(p.vivas)
        self.assertEqual(salida, ['  !! No se pudo poner al día el estado de las máquinas: x'])

    def test_el_informe_de_la_pasada(self):
        m = self.maquina('pc-01', '10.20.0.30/23', horas=30)
        salida = []
        pasos = {n: mock.DEFAULT for n in ('_carga', '_barre', '_analiza', '_guarda')}
        with mock.patch.multiple(Pasada, **pasos):
            p = Pasada(salida=salida.append)
            p.ahora = self.ahora
            p.vistos = {}
            p.ejecuta()
        self.assertEqual(self.estado_de(m), 'apagada')
        self.assertIn('Máquinas: 1 a Apagada.', salida)
        self.assertTrue(any(s.startswith('  ~ pc-01: Activa → Apagada: lleva 30 horas') for s in salida))

    def test_la_ronda_snmp(self):
        with mock.patch.object(vivas, 'al_dia') as al_dia:
            r = ronda.Ronda()
            r.ejecuta(self.ahora, maquinas=[])
            al_dia.assert_called_once_with(self.ahora)
            self.assertIs(r.vivas, al_dia.return_value)
            ronda.Ronda(simular=True).ejecuta(self.ahora, maquinas=[])
            al_dia.assert_called_once()
