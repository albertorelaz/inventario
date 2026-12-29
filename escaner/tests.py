"""
Pruebas del escáner, con la red simulada (no se barre nada de verdad):
- las reglas de estado de una pasada, el control de calidad y la cuenta de 45 días con cobertura;
- los conflictos de IP: cuándo son reales, el estado "Conflicto de IP" y la vuelta al estado de antes;
- la escucha pasiva de ARP, las sondas (arp-scan, fping, puertos), el proceso de descubrimiento y las órdenes;
- las páginas del escáner (avisos, conflictos, revisados).
"""
import io
import signal
import socket
import struct
import subprocess
import sys
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

import pghistory
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from maquinas.models import MAC, Maquina
from nucleo.historial import modelo_eventos
from nucleo.pruebas import PruebaWeb, inet, red
from nucleo.tests_id_en_la_direccion import RAROS
from red.models import DireccionIP, Rango, Segmento

from . import conflictos, identificacion, periodicas, sondas, webs
from .escucha import SONDA, USO, Escucha
from .management.commands import descubrimiento
from .models import Aviso, Avistamiento, ConflictoRevisado, EstadoSegmento, IPEnConflicto
from .motor import Pasada

# (interfaz, IP, red, MAC) de la tarjeta del servidor del escáner, como lo devolvería sondas.interfaz_local() (y, con
# ella sola, sondas.interfaces())
SERVIDOR = ('eth0', '10.20.0.20', red('10.20.0.0/23'), '020000000020')


def equipo(nombre, mac, ip, estado='asignada', **campos):
    """Una máquina con su MAC y su IP. Devuelve la IP."""
    m = Maquina.objects.create(nombre=nombre)
    MAC.objects.create(direccion=mac, maquina=m)
    return DireccionIP.objects.create(direccion=inet(ip), maquina=m, estado=estado, **campos)


def servidor():
    """El propio servidor del escáner, registrado (si no, cada pasada lo daría de alta en Revisar)."""
    return equipo('inventario', '02:00:00:00:00:20', '10.20.0.20/23')


@contextmanager
def red_simulada(arp=None, ping=(), puertos=None):
    """La red de mentira. arp = {red: [(ip, MAC limpia, fabricante)] o una excepción}; ping = IPs que contestan
    al ping; puertos = {ip: puerto abierto}. Devuelve las llamadas a puertos() para comprobarlas."""
    arp, puertos = arp or {}, puertos or {}
    llamadas = []

    def barre_arp(cidr, interfaz, ip_origen):
        respuesta = arp.get(cidr, [])
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    def prueba_puertos(objetivos):
        llamadas.append(objetivos)
        return {ip: puertos[ip] for ip in objetivos if ip in puertos}

    with mock.patch.object(sondas, 'interfaces', return_value=[SERVIDOR]), \
            mock.patch.object(sondas, 'arp', side_effect=barre_arp), \
            mock.patch.object(sondas, 'ping', side_effect=lambda ips: {ip for ip in ips if ip in ping}), \
            mock.patch.object(sondas, 'puertos', side_effect=prueba_puertos):
        yield llamadas


def pasada(simular=False, detalle=False, **simulacion):
    """Una pasada del escáner con la red simulada. La salida queda en p.salida y las llamadas a puertos en p.llamadas."""
    salida = []
    with red_simulada(**simulacion) as llamadas:
        p = Pasada(simular=simular, salida=salida.append, detalle=detalle).ejecuta()
    p.salida, p.llamadas = salida, llamadas
    return p


def estado(ip):
    return DireccionIP.objects.get(pk=ip.pk).estado


def eventos_de(ip):
    return modelo_eventos(DireccionIP).objects.filter(pgh_obj_id=ip.pk)


class Reglas(TestCase):
    """Una pasada con un poco de todo: cada regla de estado acordada para el escáner."""

    RED = {'10.20.0.0/23': [
        ('10.20.0.50', '020000000050', 'Dell Inc.'),     # pc-a: con su MAC
        ('10.20.0.51', '020000000051', ''),              # pc-b: candidata con su MAC
        ('10.20.0.52', '060000000052', 'HP'),            # pc-c: con otra MAC
        ('10.20.0.56', '060000000056', ''),              # pc-g: reservada con otra MAC
        ('10.20.0.57', '0A0000000057', ''),              # candidata sin equipo
        ('10.20.0.60', '0A0000000060', 'Dell Inc.'),     # sin registrar
        ('10.20.0.61', '020000000050', 'Dell Inc.'),     # sin registrar, con la MAC de pc-a
        ('10.20.1.245', '0A0000000245', ''),             # rango DHCP: solo histórico
        ('10.20.0.0', '0A0000000000', ''),               # dirección de red: se ignora
    ]}

    @classmethod
    def setUpTestData(cls):
        ahora = timezone.now()
        cls.seg = Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        cls.seg_l2 = Segmento.objects.create(red=red('192.168.1.0/24'), escanear=True)        # mismo cable, otra red
        cls.seg_enrutado = Segmento.objects.create(red=red('172.16.5.0/24'), escanear=True)
        cls.seg_sin = Segmento.objects.create(red=red('192.168.50.0/24'), escanear=False)
        Rango.objects.create(inicio=inet('10.20.1.241/23'), fin=inet('10.20.1.254/23'), uso='dhcp')
        EstadoSegmento.objects.create(segmento=cls.seg, metodo='arp', ultimo_ok=ahora - timedelta(minutes=5),
                                      cobertura_desde=ahora - timedelta(days=60))
        servidor()
        cls.a = equipo('pc-a', '02:00:00:00:00:50', '10.20.0.50/23')
        cls.b = equipo('pc-b', '02:00:00:00:00:51', '10.20.0.51/23', estado='candidata')
        cls.c = equipo('pc-c', '02:00:00:00:00:52', '10.20.0.52/23')
        cls.d = equipo('pc-d', '02:00:00:00:00:53', '10.20.0.53/23', estado='reservada',
                       ultima_respuesta=ahora - timedelta(days=90))
        cls.e = equipo('pc-e', '02:00:00:00:00:54', '10.20.0.54/23', ultima_respuesta=ahora - timedelta(days=50))
        cls.f = equipo('pc-f', '02:00:00:00:00:55', '10.20.0.55/23', ultima_respuesta=ahora - timedelta(days=10))
        cls.g = equipo('pc-g', '02:00:00:00:00:56', '10.20.0.56/23', estado='reservada')
        cls.h = DireccionIP.objects.create(direccion=inet('10.20.0.57/23'), estado='candidata')
        cls.nas = equipo('nas', '02:00:00:00:01:10', '192.168.1.10/24')
        cls.switch = equipo('switch', '02:00:00:00:01:11', '192.168.1.11/24')
        cls.router = equipo('router', '02:00:00:00:05:09', '172.16.5.9/24')

    def una_pasada(self, **kwargs):
        return pasada(arp=self.RED, ping={'192.168.1.10', '172.16.5.1'}, puertos={'192.168.1.11': 443}, **kwargs)

    def test_cambios_de_estado(self):
        p = self.una_pasada()
        self.assertEqual(estado(self.a), 'asignada')     # responde con su MAC: sigue igual
        self.assertEqual(estado(self.b), 'asignada')     # candidata que responde con su MAC
        self.assertEqual(estado(self.c), 'revisar')      # asignada con otra MAC
        self.assertEqual(estado(self.d), 'reservada')    # reservada callada: no se toca nunca
        self.assertEqual(estado(self.e), 'candidata')    # 50 días callada con el segmento cubierto
        self.assertEqual(estado(self.f), 'asignada')     # 10 días: aún no
        self.assertEqual(estado(self.g), 'revisar')      # reservada que responde con otra MAC
        self.assertEqual(estado(self.h), 'revisar')      # candidata sin equipo: no se puede confirmar
        self.assertEqual(estado(self.router), 'asignada')
        self.assertEqual((len(p.cambios), len(p.altas), len(p.avisos)), (5, 3, 4))
        self.assertIn('aplicada', p.salida[0])

    def test_historial_firmado_por_el_escaner(self):
        self.una_pasada()
        cambio = eventos_de(self.b).select_related('pgh_context').order_by('-pgh_id').first()
        self.assertEqual(cambio.pgh_context.metadata['usuario'], 'Escáner')
        self.assertTrue(cambio.pgh_context.metadata['motivo'].startswith(
            'Candidata a liberar → Asignada. Responde (ARP) con la MAC prevista 02:00:00:00:00:51.'))

    def test_ultima_respuesta_sin_llenar_el_historial(self):
        antes = eventos_de(self.a).count()
        p = self.una_pasada()
        a = DireccionIP.objects.get(pk=self.a.pk)
        self.assertEqual((a.ultima_respuesta, a.visto_por, a.mac_vista), (p.ahora, 'arp', '02:00:00:00:00:50'))
        self.assertEqual(eventos_de(self.a).count(), antes)

    def test_altas_en_revisar(self):
        self.una_pasada()
        nueva = DireccionIP.objects.get(direccion__host_es='10.20.0.60')
        self.assertEqual((nueva.estado, str(nueva.direccion), nueva.descripcion, nueva.mac_vista),
                         ('revisar', '10.20.0.60/23', 'Detectada por el escáner · Dell Inc.', '0a:00:00:00:00:60'))
        por_ping = DireccionIP.objects.get(direccion__host_es='172.16.5.1')
        self.assertEqual((por_ping.estado, por_ping.visto_por, por_ping.mac_vista), ('revisar', 'ping', None))
        self.assertTrue(DireccionIP.objects.filter(direccion__host_es='10.20.0.61').exists())
        # ni lo que reparte el DHCP ni la dirección de red
        self.assertFalse(DireccionIP.objects.filter(direccion__host_es='10.20.1.245').exists())
        self.assertFalse(DireccionIP.objects.filter(direccion__host_es='10.20.0.0').exists())

    def test_avisos(self):
        self.una_pasada()
        self.assertEqual(set(Aviso.objects.values_list('tipo', 'ip', 'mac')), {
            ('D', '10.20.0.52', '06:00:00:00:00:52'),      # otra MAC en una asignada
            ('B', '10.20.0.60', '0a:00:00:00:00:60'),      # IP sin registrar
            ('A', '10.20.0.61', '02:00:00:00:00:50'),      # MAC conocida en otra IP
            ('B', '172.16.5.1', None),                     # sin registrar, por ping (sin MAC)
        })
        self.assertIn('de pc-a aparece en 10.20.0.61', Aviso.objects.get(tipo='A').texto)

    def test_redes_del_mismo_cable_con_ping_y_puertos(self):
        p = self.una_pasada()
        nas = DireccionIP.objects.get(pk=self.nas.pk)
        switch = DireccionIP.objects.get(pk=self.switch.pk)
        self.assertEqual((nas.estado, nas.visto_por, nas.ultima_respuesta), ('asignada', 'ping', p.ahora))
        self.assertEqual((switch.visto_por, switch.ultima_respuesta), ('puertos', p.ahora))
        # los puertos de siempre (los que tiene abiertos cada IP los busca el escaneo de puertos)
        self.assertIn({'192.168.1.11': list(sondas.PUERTOS_POR_DEFECTO)}, p.llamadas)
        self.assertIn({'172.16.5.9': list(sondas.PUERTOS_POR_DEFECTO)}, p.llamadas)
        self.assertEqual(Avistamiento.objects.get(ip='192.168.1.11').metodo, 'Puerto 443')

    def test_las_maquinas_excluidas_no_cambian_de_estado(self):
        # pc-e lleva 50 días callado: pasaría a Candidata; excluido del descubrimiento, no se toca
        Maquina.objects.filter(nombre='pc-e').update(excluir_descubrimiento=True)
        self.una_pasada()
        self.assertEqual(estado(self.e), 'asignada')

    def test_las_maquinas_excluidas_no_se_sondean(self):
        # el router de 172.16.5.0/24 (que no contesta al ARP): ni ping ni puertos
        Maquina.objects.filter(pk=self.router.maquina_id).update(excluir_descubrimiento=True)
        p = self.una_pasada()
        self.assertFalse(any('172.16.5.9' in llamada for llamada in p.llamadas))
        self.assertIsNone(DireccionIP.objects.get(pk=self.router.pk).ultima_respuesta)

    def test_el_metodo_se_averigua_solo(self):
        # 192.168.1.0/24 contesta al ARP (el mismo cable que el servidor, aunque no sea su red): ARP; 172.16.5.0/24 no
        respuestas = {**self.RED, '192.168.1.0/24': [('192.168.1.10', '020000000110', '')]}
        pasada(arp=respuestas, ping={'172.16.5.1'}, puertos={'192.168.1.11': 443})
        metodos = dict(EstadoSegmento.objects.values_list('segmento__red', 'metodo'))
        self.assertEqual((metodos[red('10.20.0.0/23')], metodos[red('192.168.1.0/24')], metodos[red('172.16.5.0/24')]),
                         ('arp', 'arp', 'ping'))
        self.assertNotIn(red('192.168.50.0/24'), metodos)                              # sin escanear
        self.assertEqual(Segmento.objects.get(red='192.168.1.0/24').metodo_escaneo, 'ARP y ping')
        nas = DireccionIP.objects.get(pk=self.nas.pk)
        self.assertEqual((nas.visto_por, nas.mac_vista), ('arp', '02:00:00:00:01:10'))

    def test_estado_de_cada_segmento(self):
        p = self.una_pasada()
        principal = EstadoSegmento.objects.get(segmento=self.seg)
        self.assertEqual((principal.ultimo_ok, principal.respuestas), (p.ahora, 10))     # 9 + el propio servidor
        self.assertLess(principal.cobertura_desde, p.ahora - timedelta(days=59))         # sin cortes: no se reinicia
        nuevo = EstadoSegmento.objects.get(segmento=self.seg_l2)
        # no contesta nadie al ARP: ping y puertos
        self.assertEqual((nuevo.cobertura_desde, nuevo.ultimo_ok, nuevo.metodo), (p.ahora, p.ahora, 'ping'))
        self.assertFalse(EstadoSegmento.objects.filter(segmento=self.seg_sin).exists())

    def test_segunda_pasada_no_repite_nada(self):
        self.una_pasada()
        p = self.una_pasada()
        self.assertEqual((len(p.cambios), len(p.altas), len(p.avisos)), (0, 0, 0))
        self.assertEqual(Aviso.objects.count(), 4)
        # el histórico alarga los periodos abiertos en lugar de abrir otros
        self.assertEqual(Avistamiento.objects.count(), 13)
        self.assertEqual(Avistamiento.objects.get(ip='10.20.0.50').veces, 2)

    def test_avisos_no_se_repiten_en_7_dias(self):
        self.una_pasada()
        aviso = Aviso.objects.get(tipo='D')
        aviso.revisado = timezone.now()
        aviso.save()
        DireccionIP.objects.filter(pk=self.c.pk).update(estado='asignada')
        self.una_pasada()
        self.assertEqual(estado(self.c), 'revisar')                       # vuelve a Revisar...
        self.assertEqual(Aviso.objects.filter(tipo='D').count(), 1)       # ...sin repetir el aviso
        Aviso.objects.filter(pk=aviso.pk).update(creado=timezone.now() - timedelta(days=8))
        DireccionIP.objects.filter(pk=self.c.pk).update(estado='asignada')
        self.una_pasada()
        self.assertEqual(Aviso.objects.filter(tipo='D').count(), 2)       # pasada la semana, sí

    def test_simular_no_guarda_nada(self):
        ips = DireccionIP.objects.count()
        p = self.una_pasada(simular=True)
        self.assertEqual((len(p.cambios), len(p.altas), len(p.avisos)), (5, 3, 4))
        self.assertEqual(DireccionIP.objects.count(), ips)
        self.assertEqual(estado(self.b), 'candidata')
        self.assertFalse(Aviso.objects.exists() or Avistamiento.objects.exists())
        self.assertEqual(EstadoSegmento.objects.count(), 1)
        texto = '\n'.join(p.salida)
        self.assertIn('SIMULACIÓN (no se ha guardado nada)', texto)
        self.assertIn('Sin cobertura', texto)                                     # el detalle por segmento
        self.assertIn('· Altas en Revisar: 2', texto)
        self.assertIn('· Altas en Asignada (enlazadas por la MAC): 1', texto)     # 10.20.0.61, con la MAC de pc-a
        self.assertIn('Candidata a liberar → Asignada', texto)
        self.assertIn('+ 10.20.0.60', texto)
        self.assertIn('! Aviso D', texto)

    def test_orden_escaner(self):
        salida = io.StringIO()
        with red_simulada(arp=self.RED):
            call_command('escaner', '--simular', stdout=salida)
        self.assertIn('SIMULACIÓN', salida.getvalue())
        self.assertFalse(Aviso.objects.exists())


class ControlDeCalidad(TestCase):
    """Una pasada en la que no contestan la mitad de los equipos fijos se descarta (aviso E); un corte de más de
    un día reinicia la cuenta de los 45 días."""

    @classmethod
    def setUpTestData(cls):
        ahora = timezone.now()
        cls.seg = Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        cls.estado_seg = EstadoSegmento.objects.create(segmento=cls.seg, metodo='arp', ultimo_ok=ahora - timedelta(minutes=5),
                                                   cobertura_desde=ahora - timedelta(days=60))
        servidor()
        for n in range(1, 5):
            equipo(f'srv-{n}', f'02:00:00:00:01:0{n}', f'10.20.0.10{n}/23')
            # equipos fijos: llevan dos días respondiendo sin parar
            Avistamiento.objects.create(ip=f'10.20.0.10{n}', mac=f'02:00:00:00:01:0{n}', metodo='ARP',
                                        desde=ahora - timedelta(days=2), hasta=ahora - timedelta(minutes=1))
        cls.callada = equipo('pc-viejo', '02:00:00:00:01:50', '10.20.0.150/23', ultima_respuesta=ahora - timedelta(days=50))

    def contestan(self, cuantos):
        return {'10.20.0.0/23': [(f'10.20.0.10{n}', f'02000000010{n}', '') for n in range(1, cuantos + 1)]}

    def test_pasada_descartada_y_luego_buena(self):
        pasada(arp=self.contestan(1))
        aviso = Aviso.objects.get(tipo='E')
        self.assertEqual(aviso.red, self.seg.red)
        self.assertIn('Solo han contestado 1 de 4', aviso.texto)
        self.assertEqual(estado(self.callada), 'asignada')            # con la pasada descartada no se envejece nada
        est = EstadoSegmento.objects.get(pk=self.estado_seg.pk)
        self.assertEqual(est.ultimo_ok, self.estado_seg.ultimo_ok)
        self.assertIn('se descarta', est.nota)

        pasada(arp=self.contestan(4))
        aviso.refresh_from_db()
        self.assertIsNotNone(aviso.revisado)                          # vuelve a ver la red: el aviso E se cierra solo
        self.assertEqual(aviso.revisado_por, 'Escáner (vuelve a ver la red)')
        self.assertEqual(estado(self.callada), 'candidata')

    def test_error_del_barrido(self):
        pasada(arp={'10.20.0.0/23': RuntimeError('arp-scan 10.20.0.0/23: sin permiso')})
        self.assertIn('Error: arp-scan 10.20.0.0/23: sin permiso', Aviso.objects.get(tipo='E').texto)

    def test_pocos_equipos_fijos_no_hay_control(self):
        Avistamiento.objects.filter(ip__in=['10.20.0.101', '10.20.0.102']).delete()
        pasada(arp=self.contestan(0))
        self.assertFalse(Aviso.objects.filter(tipo='E').exists())

    def test_corte_de_mas_de_un_dia_reinicia_la_cuenta(self):
        EstadoSegmento.objects.filter(pk=self.estado_seg.pk).update(ultimo_ok=timezone.now() - timedelta(days=3))
        p = pasada(arp=self.contestan(4))
        self.assertEqual(EstadoSegmento.objects.get(pk=self.estado_seg.pk).cobertura_desde, p.ahora)
        self.assertEqual(estado(self.callada), 'asignada')            # los 45 días vuelven a contar desde ahora


class EstadoConflicto(TestCase):
    """El estado "Conflicto de IP": entra con un conflicto real, vuelve si alguien lo quita a mano con el conflicto
    vivo y sale cuando se marca como revisado (al estado de antes, o a Revisar si responde otra MAC)."""

    RED = {'10.20.0.0/23': [('10.20.0.70', '020000000070', '')]}

    @classmethod
    def setUpTestData(cls):
        ahora = timezone.now()
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        servidor()
        cls.ip = equipo('pc-x', '02:00:00:00:00:70', '10.20.0.70/23')
        # su equipo, y otro que ha usado la misma IP a la vez durante media hora
        Avistamiento.objects.create(ip='10.20.0.70', mac='02:00:00:00:00:70', metodo='ARP',
                                    desde=ahora - timedelta(hours=3), hasta=ahora - timedelta(minutes=1))
        Avistamiento.objects.create(ip='10.20.0.70', mac='0e:00:00:00:00:01', fuente='escucha', metodo=USO,
                                    desde=ahora - timedelta(hours=1), hasta=ahora - timedelta(minutes=30))

    def revisado(self):
        ConflictoRevisado.objects.create(ip='10.20.0.70', macs='020000000070,0E0000000001')

    def test_entra_se_mantiene_y_sale(self):
        pasada(arp=self.RED)
        self.assertEqual(estado(self.ip), 'conflicto')
        guardada = IPEnConflicto.objects.get(ip='10.20.0.70')
        self.assertEqual(guardada.estado_anterior, 'asignada')
        self.assertIn('dos equipos responden a la vez', guardada.motivo)
        aviso = Aviso.objects.get(tipo='D')
        self.assertEqual((aviso.ip, aviso.mac), ('10.20.0.70', '0e:00:00:00:00:01'))   # la MAC que llegó después

        # alguien lo cambia a mano con el conflicto vivo: el escáner lo vuelve a poner, sin repetir el aviso
        DireccionIP.objects.filter(pk=self.ip.pk).update(estado='revisar')
        pasada(arp=self.RED)
        self.assertEqual(estado(self.ip), 'conflicto')
        self.assertEqual(IPEnConflicto.objects.get().estado_anterior, 'asignada')
        self.assertEqual(Aviso.objects.filter(tipo='D').count(), 1)

        # marcado como revisado: vuelve a su estado de antes
        self.revisado()
        pasada(arp=self.RED)
        self.assertEqual(estado(self.ip), 'asignada')
        self.assertFalse(IPEnConflicto.objects.exists())

    def test_de_candidata_a_conflicto_en_una_pasada(self):
        """Una candidata que vuelve con su MAC (→ Asignada) y además está en conflicto (→ Conflicto de IP): los dos
        cambios, cada uno con su estado en el historial, y sin «!!» (nadie la ha cambiado a mano)."""
        DireccionIP.objects.filter(pk=self.ip.pk).update(estado='candidata')
        p = pasada(arp=self.RED)
        self.assertEqual(estado(self.ip), 'conflicto')
        self.assertEqual([linea for linea in p.salida if '!!' in linea], [])
        eventos = (eventos_de(self.ip).filter(pgh_context__metadata__usuario='Escáner').select_related('pgh_context')
                   .order_by('pgh_id'))
        self.assertEqual([(e.estado, e.pgh_context.metadata['motivo'].split('. ')[0]) for e in eventos],
                         [('asignada', 'Candidata a liberar → Asignada'), ('conflicto', 'Asignada → Conflicto de IP')])
        self.assertEqual(IPEnConflicto.objects.get(ip='10.20.0.70').estado_anterior, 'asignada')

    def test_dos_cambios_y_alguien_la_cambia_a_mano_durante_la_pasada(self):
        """Con los dos cambios (Candidata → Asignada → Conflicto de IP) y el estado puesto a mano entretanto
        (Reservada): ninguno de los dos lo pisa, pero la última respuesta y la MAC vista de esta pasada sí se apuntan."""
        DireccionIP.objects.filter(pk=self.ip.pk).update(estado='candidata', ultima_respuesta=None, mac_vista=None)
        original = Pasada._guarda

        def guarda(p):
            with pghistory.context(usuario='admin'):
                DireccionIP.objects.filter(pk=self.ip.pk).update(estado='reservada')
            original(p)
        with mock.patch.object(Pasada, '_guarda', guarda):
            p = pasada(arp=self.RED)
        self.assertEqual([c[0].pk for c in p.cambios], [self.ip.pk, self.ip.pk])
        ip = DireccionIP.objects.get(pk=self.ip.pk)
        self.assertEqual((ip.estado, ip.mac_vista), ('reservada', '02:00:00:00:00:70'))
        self.assertIsNotNone(ip.ultima_respuesta)
        self.assertEqual([linea for linea in p.salida if '!!' in linea],
                         ['  !! 10.20.0.70/23 no pasa a Asignada: durante la pasada ha pasado a Reservada'])
        self.assertFalse(eventos_de(ip).filter(pgh_context__metadata__usuario='Escáner').exists())

    def test_sale_a_revisar_si_responde_otra_mac(self):
        pasada(arp=self.RED)
        self.revisado()
        pasada(arp={'10.20.0.0/23': [('10.20.0.70', '0E0000000001', '')]})
        self.assertEqual(estado(self.ip), 'revisar')


class CalculoDeConflictos(TestCase):
    """Qué se considera conflicto, de qué tipo y cuándo es "real" (escaner/conflictos.py)."""

    @classmethod
    def setUpTestData(cls):
        Rango.objects.create(inicio=inet('10.20.1.241/23'), fin=inet('10.20.1.254/23'), uso='dhcp')
        cls.ip = equipo('pc-80', '02:00:00:00:00:80', '10.20.0.80/23')

    def setUp(self):
        self.ahora = timezone.now()

    def vez(self, mac, desde, hasta, ip='10.20.0.80', metodo='ARP', fuente='escaner'):
        """Un avistamiento de `desde` a `hasta` horas atrás."""
        Avistamiento.objects.create(ip=ip, mac=mac, metodo=metodo, fuente=fuente,
                                    desde=self.ahora - timedelta(hours=desde), hasta=self.ahora - timedelta(hours=hasta))

    def conflicto(self, ip='10.20.0.80', **kwargs):
        return next((c for c in conflictos.calcula(**kwargs) if c['ip'] == ip), None)

    def test_una_sola_mac_no_es_conflicto(self):
        self.vez('02:00:00:00:00:80', 5, 0)
        self.assertEqual(conflictos.calcula(), [])

    def test_simultaneo(self):
        self.vez('02:00:00:00:00:80', 3, 0)
        self.vez('06:00:00:00:00:80', 1, 0.5, metodo=USO, fuente='escucha')
        c = self.conflicto()
        self.assertEqual((c['tipo'], c['real'], c['equipo'], c['macs_txt']),
                         ('simultaneo', True, self.ip.maquina, '020000000080,060000000080'))
        self.assertIn('dos equipos responden a la vez (30 min en total)', c['motivo'])
        suya, otra = c['macs']
        self.assertEqual((suya['es_suya'], suya['dueno'], otra['es_suya'], otra['dueno']),
                         (True, self.ip.maquina, False, None))

    def test_intento(self):
        self.vez('02:00:00:00:00:80', 10, 0)
        self.vez('0a:00:00:00:00:02', 5, 5, metodo=SONDA, fuente='escucha')
        self.vez('0a:00:00:00:00:02', 2, 2, metodo=SONDA, fuente='escucha')
        c = self.conflicto()
        self.assertEqual((c['tipo'], c['real']), ('intento', True))
        self.assertIn('0A:00:00:00:00:02 ha intentado cogerla 2 veces', c['motivo'])
        self.assertTrue(next(m for m in c['macs'] if m['mac'] == '0A0000000002')['solo_sonda'])

    def test_un_solo_intento_no_es_real(self):
        self.vez('02:00:00:00:00:80', 10, 0)
        self.vez('0a:00:00:00:00:02', 5, 5, metodo=SONDA, fuente='escucha')
        c = self.conflicto()
        self.assertEqual((c['tipo'], c['real'], c['motivo']), ('intento', False, ''))

    def test_macs_que_se_turnan(self):
        self.vez('02:00:00:00:00:80', 6, 5)
        self.vez('06:00:00:00:00:80', 4, 3)
        self.vez('02:00:00:00:00:80', 2, 1)
        c = self.conflicto()
        self.assertEqual((c['tipo'], c['real']), ('cambio', True))
        self.assertIn('las MACs se turnan (2 cambios de equipo)', c['motivo'])

    def test_un_cambio_de_equipo_no_es_real(self):
        self.vez('02:00:00:00:00:80', 6, 5)
        self.vez('06:00:00:00:00:80', 4, 1)
        c = self.conflicto()
        self.assertEqual((c['tipo'], c['real']), ('cambio', False))

    def test_en_el_rango_dhcp_solo_cuenta_el_simultaneo(self):
        self.vez('02:00:00:00:00:45', 6, 5, ip='10.20.1.245')
        self.vez('06:00:00:00:00:45', 4, 1, ip='10.20.1.245')
        self.vez('02:00:00:00:00:46', 3, 0, ip='10.20.1.246')
        self.vez('06:00:00:00:00:46', 1, 0.5, ip='10.20.1.246')
        self.assertIsNone(self.conflicto('10.20.1.245'))
        self.assertEqual(self.conflicto('10.20.1.246')['tipo'], 'simultaneo')

    def test_antiguo_no_es_real(self):
        # media hora a la vez, pero hace tres días: se enseña, pero no pone la IP en rojo
        self.vez('02:00:00:00:00:80', 80, 70)
        self.vez('06:00:00:00:00:80', 75, 74.5)
        c = self.conflicto()
        self.assertTrue(c['motivo'])
        self.assertFalse(c['real'])
        self.assertIsNone(self.conflicto(dias=1))

    def test_revisado(self):
        self.vez('02:00:00:00:00:80', 3, 0)
        self.vez('06:00:00:00:00:80', 1, 0.5)
        ConflictoRevisado.objects.create(ip='10.20.0.80', macs='020000000080,060000000080')
        self.assertIsNone(self.conflicto())
        self.assertTrue(self.conflicto(revisados=True)['revisado'])
        # aparece otra MAC: vuelve a salir
        self.vez('0a:00:00:00:00:80', 0.5, 0.2)
        self.assertIsNotNone(self.conflicto())

    def test_filtro_por_ips_y_orden(self):
        self.vez('02:00:00:00:00:80', 80, 70)        # antiguo (no real)
        self.vez('06:00:00:00:00:80', 75, 74.5)
        self.vez('02:00:00:00:00:90', 3, 0, ip='10.20.0.90')
        self.vez('06:00:00:00:00:90', 1, 0.5, ip='10.20.0.90')
        self.assertEqual([c['ip'] for c in conflictos.calcula()], ['10.20.0.90', '10.20.0.80'])   # los reales primero
        self.assertEqual([c['ip'] for c in conflictos.calcula(ips={'10.20.0.80'})], ['10.20.0.80'])

    def test_une_y_solapan(self):
        self.assertEqual(conflictos._une([(5, 8), (1, 3), (2, 4), (8, 9)]), [[1, 4], [5, 9]])
        a = [SimpleNamespace(desde=1, hasta=3)]
        self.assertTrue(conflictos._solapan(a, [SimpleNamespace(desde=3, hasta=5)]))
        self.assertFalse(conflictos._solapan(a, [SimpleNamespace(desde=4, hasta=5)]))


def trama(op, mac, origen, destino, protocolo=0x0800):
    """Trama Ethernet con un paquete ARP (op 1 = petición, 2 = respuesta). mac en hexadecimal sin separadores."""
    m = bytes.fromhex(mac)
    return (b'\xff' * 6 + m + b'\x08\x06' + struct.pack('!HHBBH', 1, protocolo, 6, 4, op)
            + m + socket.inet_aton(origen) + b'\x00' * 6 + socket.inet_aton(destino))


class EscuchaARP(TestCase):
    @classmethod
    def setUpTestData(cls):
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        Segmento.objects.create(red=red('192.168.50.0/24'), escanear=False)

    def setUp(self):
        # close_old_connections cerraría la conexión de la prueba (va dentro de una transacción)
        parche = mock.patch('escaner.escucha.close_old_connections')
        parche.start()
        self.addCleanup(parche.stop)
        self.salida = []
        with mock.patch.object(sondas, 'interfaces', return_value=[SERVIDOR]):
            self.escucha = Escucha(salida=self.salida.append)
        self.escucha._carga_redes()

    def test_redes(self):
        self.assertEqual(self.escucha.redes, [red('10.20.0.0/23')])
        self.assertEqual(self.salida, ['Redes escuchadas: 10.20.0.0/23'])
        self.escucha._carga_redes()          # sin cambios no lo vuelve a decir
        self.assertEqual(len(self.salida), 1)

    def test_lo_que_se_apunta_y_lo_que_no(self):
        e = self.escucha
        e._anota(trama(1, '020000000050', '10.20.0.50', '10.20.0.1'))      # petición: la .50 la usa este equipo
        e._anota(trama(1, '020000000050', '10.20.0.50', '10.20.0.2'))      # otra vez el mismo
        e._anota(trama(1, '0a0000000099', '0.0.0.0', '10.20.0.50'))        # sonda: otro quiere la .50
        e._anota(trama(2, '020000000051', '10.20.0.51', '10.20.0.20'))     # respuesta a un barrido del escáner
        e._anota(trama(1, '020000000020', '10.20.0.20', '10.20.0.1'))      # el propio servidor
        e._anota(trama(1, '020000000052', '192.168.50.5', '192.168.50.1'))  # red que no se escucha
        e._anota(trama(2, '0a0000000099', '0.0.0.0', '10.20.0.50'))        # origen 0.0.0.0 que no es una petición
        e._anota(trama(1, '000000000000', '10.20.0.53', '10.20.0.1'))      # MAC vacía
        e._anota(trama(1, '020000000054', '10.20.0.54', '10.20.0.1', protocolo=0x86DD))   # no es IPv4
        e._anota(trama(1, '020000000055', '10.20.0.55', '10.20.0.1')[:41])  # trama corta
        self.assertEqual(set(e.pendientes), {('10.20.0.50', '020000000050', USO), ('10.20.0.50', '0A0000000099', SONDA)})
        self.assertEqual(e.pendientes[('10.20.0.50', '020000000050', USO)][2], 2)

    def test_vuelca_y_alarga(self):
        e = self.escucha
        e._anota(trama(1, '020000000050', '10.20.0.50', '10.20.0.1'))
        e._anota(trama(1, '0a0000000099', '0.0.0.0', '10.20.0.50'))
        e._vuelca()
        self.assertEqual(e.pendientes, {})
        sonda = Avistamiento.objects.get(metodo=SONDA)
        self.assertEqual((sonda.ip, sonda.mac, sonda.fuente, sonda.es_sonda), ('10.20.0.50', '0a:00:00:00:00:99', 'escucha', True))
        # al minuto siguiente el mismo equipo alarga su periodo en lugar de abrir otro
        e._anota(trama(1, '020000000050', '10.20.0.50', '10.20.0.1'))
        e._anota(trama(1, '020000000050', '10.20.0.50', '10.20.0.1'))
        e._vuelca()
        self.assertEqual(Avistamiento.objects.count(), 2)
        self.assertEqual(Avistamiento.objects.get(metodo=USO).veces, 3)
        e._vuelca()                          # sin nada pendiente no hace nada
        self.assertEqual(Avistamiento.objects.count(), 2)

    def test_si_falla_la_base_se_pierde_ese_minuto(self):
        self.escucha._anota(trama(1, '020000000050', '10.20.0.50', '10.20.0.1'))
        with mock.patch.object(Avistamiento.objects, 'bulk_create', side_effect=RuntimeError('sin base')):
            self.escucha._vuelca()
        self.assertIn('No se pudo guardar lo escuchado (1 entradas): sin base', self.salida[-1])
        self.assertEqual(self.escucha.pendientes, {})

    def test_si_no_puede_leer_los_segmentos_sigue_con_los_de_antes(self):
        with mock.patch.object(Segmento, 'objects') as objetos:
            objetos.filter.side_effect = RuntimeError('sin base')
            self.escucha._carga_redes()
        self.assertIn('No se pudo leer la lista de segmentos', self.salida[-1])
        self.assertEqual(self.escucha.redes, [red('10.20.0.0/23')])

    def test_bucle(self):
        """ejecuta(): escucha hasta que la paran y entonces guarda lo pendiente."""
        e = self.escucha

        class Enchufe:
            """Socket de mentira: da sus tramas y luego para la escucha."""
            tramas = [(trama(1, '020000000050', '10.20.0.50', '10.20.0.1'), ('eth0', 0x0806, socket.PACKET_HOST)),
                      (trama(1, '020000000051', '10.20.0.51', '10.20.0.1'), ('eth0', 0x0806, socket.PACKET_OUTGOING))]

            def bind(self, direccion):
                self.direccion = direccion

            def settimeout(self, segundos):
                pass

            def recvfrom(self, tamano):
                if not self.tramas:
                    e.parar = True
                    raise socket.timeout
                return self.tramas.pop(0)

        with mock.patch.object(socket, 'socket', return_value=Enchufe()), mock.patch.object(signal, 'signal'):
            e.ejecuta()
        self.assertEqual(list(Avistamiento.objects.values_list('ip', flat=True)), ['10.20.0.50'])   # la saliente no
        self.assertIn('Escuchando ARP en eth0', self.salida)
        self.assertEqual(self.salida[-1], 'Escucha detenida')

    def test_orden_escucha(self):
        with mock.patch('escaner.management.commands.escucha.Escucha') as clase, \
                mock.patch('sys.stdout', new=io.StringIO()) as pantalla:
            call_command('escucha')
            clase.call_args.kwargs['salida']('hola')
        clase.return_value.ejecuta.assert_called_once_with()
        self.assertEqual(pantalla.getvalue(), 'hola\n')


class Sondas(SimpleTestCase):
    def test_macs(self):
        self.assertEqual(sondas.mac_limpia('aa:bb:cc:Dd:ee:FF'), 'AABBCCDDEEFF')
        self.assertEqual(sondas.mac_limpia('aa:bb:cc'), '')
        self.assertEqual(sondas.mac_limpia(None), '')
        self.assertEqual(sondas.bonita('aabbccddeeff'), 'AA:BB:CC:DD:EE:FF')
        self.assertEqual(sondas.bonita(''), '—')

    def test_arp(self):
        salida = ('10.20.0.1\t02:00:00:00:00:01\tFabricante Uno S.A.\n'
                  '10.20.0.5\t02:00:00:00:00:05\t(Unknown)\n'
                  '10.20.0.6\t02:00:00:00:00:06\t(Unknown: locally administered)\n'
                  '10.20.0.7\t02:00:00:00:00:07\tDell Inc. (DUP: 2)\n'
                  '10.20.0.8\t02:00:00:00:00:08\n'
                  '\n3 packets received by filter, 0 packets dropped by kernel\n')
        with mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, salida, '')) as run:
            vistos = sondas.arp('10.20.0.0/23', 'eth0', '10.20.0.20')
        self.assertEqual(vistos, [('10.20.0.1', '020000000001', 'Fabricante Uno S.A.'), ('10.20.0.5', '020000000005', ''),
                                  ('10.20.0.6', '020000000006', ''), ('10.20.0.7', '020000000007', 'Dell Inc.'),
                                  ('10.20.0.8', '020000000008', '')])
        orden = run.call_args.args[0]
        self.assertEqual((orden[0], orden[-2], orden[-1]), (sondas.ARP_SCAN, '--arpspa=10.20.0.20', '10.20.0.0/23'))

    def test_arp_falla(self):
        fallo = subprocess.CompletedProcess([], 1, '', 'You need to be root to run arp-scan.\n')
        with mock.patch.object(subprocess, 'run', return_value=fallo), \
                self.assertRaisesMessage(RuntimeError, 'arp-scan 10.20.0.0/23: You need to be root'):
            sondas.arp('10.20.0.0/23', 'eth0', '10.20.0.20')

    def test_ping(self):
        self.assertEqual(sondas.ping([]), set())
        respuesta = subprocess.CompletedProcess([], 1, '10.20.0.1\n\n10.20.0.5\n', '')
        with mock.patch.object(subprocess, 'run', return_value=respuesta) as run:
            self.assertEqual(sondas.ping(['10.20.0.1', '10.20.0.2', '10.20.0.5']), {'10.20.0.1', '10.20.0.5'})
        self.assertEqual(run.call_args.kwargs['input'], '10.20.0.1\n10.20.0.2\n10.20.0.5')

    def test_puertos(self):
        abierto = socket.socket()
        abierto.bind(('127.0.0.1', 0))
        abierto.listen()
        self.addCleanup(abierto.close)
        cerrado = socket.socket()
        cerrado.bind(('127.0.0.1', 0))       # reservado pero sin escuchar: rechaza la conexión
        self.addCleanup(cerrado.close)
        p_abierto, p_cerrado = abierto.getsockname()[1], cerrado.getsockname()[1]
        self.assertEqual(sondas.puertos({'127.0.0.1': [p_cerrado, p_abierto]}, espera=2), {'127.0.0.1': p_abierto})
        self.assertEqual(sondas.puertos({'127.0.0.1': [p_cerrado]}, espera=2), {})
        self.assertEqual(sondas.puertos({}), {})

    def test_interfaz_local(self):
        def run(orden, **kwargs):
            if 'route' in orden:
                return subprocess.CompletedProcess(orden, 0, 'default via 10.20.0.1 dev ens18 proto static onlink\n', '')
            return subprocess.CompletedProcess(
                orden, 0, '2: ens18    inet 10.20.0.20/23 brd 10.20.1.255 scope global ens18\\  valid_lft forever\n', '')

        with mock.patch.object(subprocess, 'run', side_effect=run), \
                mock.patch('builtins.open', mock.mock_open(read_data='02:00:00:00:00:20\n')) as abre:
            datos = sondas.interfaz_local()
        self.assertEqual(datos, ('ens18', '10.20.0.20', red('10.20.0.0/23'), '020000000020'))
        abre.assert_called_once_with('/sys/class/net/ens18/address')

    def test_fabricante(self):
        # la lista del IEEE que trae arp-scan (nucleo/fabricantes.py), sin «MAC aleatoria o local»: lo que se guarda
        # es lo que dice la lista
        lista = '020000\tFabricante Uno S.A.\n0A0000\tFabricante Dos\nlinea rara\n'
        with mock.patch('nucleo.fabricantes.open', mock.mock_open(read_data=lista), create=True), \
                self.settings(INVENTARIO_OUI='/no/existe/uno.txt'):
            self.assertEqual(sondas.fabricante('02:00:00:12:34:56'), 'Fabricante Uno S.A.')
            self.assertEqual(sondas.fabricante('0a-00-00-00-00-01'), 'Fabricante Dos')
            self.assertEqual(sondas.fabricante('06:00:00:00:00:01'), '')
        with self.settings(INVENTARIO_OUI='/no/existe/dos.txt'):
            self.assertEqual(sondas.fabricante('02:00:00:12:34:56'), '')


class Proceso:
    """Proceso de mentira: sigue vivo `vivo` comprobaciones (None = siempre) y luego acaba con `codigo`."""

    def __init__(self, orden, vivo=None, codigo=0, se_resiste=False):
        self.orden, self.vivo, self.codigo, self.se_resiste = orden, vivo, codigo, se_resiste
        self.returncode = None
        self.terminado = self.matado = False

    def poll(self):
        if self.vivo is None or self.vivo > 0:
            if self.vivo:
                self.vivo -= 1
            return None
        self.returncode = self.codigo
        return self.codigo

    def terminate(self):
        self.terminado = True

    def wait(self, timeout=None):
        if self.se_resiste:
            raise subprocess.TimeoutExpired(self.orden, timeout)
        return self.codigo

    def kill(self):
        self.matado = True


class Descubrimiento(SimpleTestCase):
    def test_siguiente(self):
        self.assertEqual(periodicas.siguiente(300, ahora=1000), 1200)
        self.assertEqual(periodicas.siguiente(300, ahora=1199.9), 1200)
        self.assertEqual(periodicas.siguiente(300, ahora=1200), 1500)

    def test_bucle(self):
        """Lanza la escucha y el escáner a su hora, relanza la escucha si se para y al final los para a todos (y, cada
        minuto, lo que han mandado las sondas). El reloj es de mentira: cada vuelta del bucle son 10 segundos."""
        plan = {'escucha': [{'vivo': 2, 'codigo': 1}, {'se_resiste': True}],
                'escaner': [{'vivo': 1}, {'vivo': 0, 'codigo': 2}]}
        lanzados, sondas_, manejadores, reloj = [], [], {}, {'t': 1000.0, 'vueltas': 0}

        def lanza(orden):
            if orden[-1] == 'informes_sondas':
                proceso = Proceso(orden, vivo=0)
                sondas_.append(proceso)
                return proceso
            proceso = Proceso(orden, **plan[orden[-1]].pop(0))
            lanzados.append(proceso)
            return proceso

        def duerme(segundos):
            reloj['t'] += 10
            reloj['vueltas'] += 1
            if reloj['vueltas'] == 60:
                manejadores[signal.SIGTERM]()

        salida = io.StringIO()
        with mock.patch.object(signal, 'signal', side_effect=lambda s, h: manejadores.__setitem__(s, h)), \
                mock.patch.object(subprocess, 'Popen', side_effect=lanza), \
                mock.patch.object(descubrimiento.time, 'time', side_effect=lambda: reloj['t']), \
                mock.patch.object(descubrimiento.time, 'sleep', side_effect=duerme):
            call_command('descubrimiento', stdout=salida)

        self.assertEqual([p.orden[-1] for p in lanzados], ['escucha', 'escucha', 'escaner', 'escaner'])
        self.assertEqual(lanzados[0].orden[:2], [sys.executable, str(descubrimiento.Path(descubrimiento.settings.BASE_DIR) / 'manage.py')])
        texto = salida.getvalue()
        self.assertIn('Descubrimiento en marcha: escucha de ARP y escáner cada 5 min', texto)
        self.assertIn('La escucha se ha parado (código 1); se vuelve a lanzar en 30 s', texto)
        self.assertIn('La pasada de escáner ha fallado (código 2)', texto)
        self.assertIn('Parando el descubrimiento', texto)
        # al parar, la escucha que no se cierra a las buenas se mata
        self.assertTrue(lanzados[1].terminado and lanzados[1].matado)
        # los informes de las sondas, en cada minuto de los 10
        self.assertEqual(len(sondas_), 10)
        self.assertIn('sondas cada 1 min', texto)


class Paginas(PruebaWeb):
    def test_revisar_un_aviso(self):
        url = reverse('escaner:aviso_revisar', args=[self.d.aviso.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        r = self.client.post(url, {'next': 'https://otra-web.example.com/'})
        self.assertRedirects(r, reverse('escaner:escaner'))          # a otra web, no
        aviso = Aviso.objects.get(pk=self.d.aviso.pk)
        self.assertEqual(aviso.revisado_por, 'Admin')
        self.assertIsNotNone(aviso.revisado)
        r = self.client.post(url, {'next': self.d.segmento.get_absolute_url()})
        self.assertRedirects(r, self.d.segmento.get_absolute_url())

    def test_revisar_los_avisos_de_un_segmento(self):
        fuera = Aviso.objects.create(tipo='B', ip='192.168.50.5', texto='En otro segmento')
        Aviso.objects.create(tipo='E', red=self.d.segmento.red, texto='El escáner no ve bien la red')
        r = self.client.post(reverse('escaner:avisos_revisar'), {'segmento': self.d.segmento.pk})
        self.assertRedirects(r, reverse('escaner:escaner'))
        self.assertEqual(list(Aviso.objects.filter(revisado__isnull=True)), [fuera])
        self.assertEqual(self.client.post(reverse('escaner:avisos_revisar'), {'segmento': 'x'}).status_code, 400)
        # ni con cifras que no son del 0 al 9 («²», «①», «١»), muy largo o con signo (nucleo.filtros.un_id): ni un
        # error 500 ni otro segmento
        Aviso.objects.create(tipo='E', red=self.d.segmento.red, texto='Otra vez')
        for valor in RAROS:
            with self.subTest(valor=valor):
                r = self.client.post(reverse('escaner:avisos_revisar'), {'segmento': valor})
                self.assertEqual(r.status_code, 400)
        self.assertEqual(Aviso.objects.filter(revisado__isnull=True).count(), 2)
        self.client.post(reverse('escaner:avisos_revisar'))           # sin segmento: todos
        self.assertFalse(Aviso.objects.filter(revisado__isnull=True).exists())

    def test_revisar_un_conflicto(self):
        url = reverse('escaner:conflicto_revisar')
        r = self.client.post(url, {'ip': '10.20.0.171', 'macs': '02AABBCCDD01,0E0000000001'})
        self.assertRedirects(r, reverse('escaner:conflictos'))
        revisado = ConflictoRevisado.objects.get()
        self.assertEqual((revisado.ip, revisado.macs, revisado.revisado_por), ('10.20.0.171', '02AABBCCDD01,0E0000000001', 'Admin'))
        self.assertEqual(self.client.post(url, {'ip': 'no-es-una-ip'}).status_code, 400)

    def test_pagina_del_escaner(self):
        r = self.abre(reverse('escaner:escaner'))
        self.assertFalse(r.context['parado'])
        self.assertEqual((r.context['n_avisos'], r.context['n_avistamientos']), (1, 1))
        self.assertEqual(self.abre(reverse('escaner:escaner') + '?tipo=D').context['avisos'], [])
        # sin pasadas desde hace una hora: se avisa de que el escáner está parado
        EstadoSegmento.objects.update(ultimo_intento=timezone.now() - timedelta(hours=1))
        self.assertTrue(self.abre(reverse('escaner:escaner')).context['parado'])

    def test_conflictos(self):
        ahora = timezone.now()
        Avistamiento.objects.create(ip='10.20.0.171', mac='0e:00:00:00:00:01', fuente='escucha', metodo=USO,
                                    desde=ahora - timedelta(hours=1), hasta=ahora - timedelta(minutes=30))
        r = self.abre(reverse('escaner:conflictos'))
        self.assertEqual(r.context['n_reales'], 1)
        c = r.context['conflictos'][0]
        self.assertEqual((c['ip'], c['equipo']), ('10.20.0.171', self.d.pc))
        r = self.abre(reverse('escaner:segmento_conflictos', args=[self.d.segmento.pk]))
        self.assertEqual(len(r.context['conflictos']), 1)
        self.abre(self.d.ip_pc.get_absolute_url())                  # la ficha de la IP con el conflicto

    def test_cambios_del_escaner(self):
        with pghistory.context(usuario='Escáner', motivo='Asignada → Revisar. Responde con otra MAC: 0E:00:00:00:00:01.'):
            DireccionIP.objects.filter(pk=self.d.ip_pc.pk).update(estado='revisar')
        r = self.abre(reverse('escaner:segmento_cambios', args=[self.d.segmento.pk]))
        cambio = r.context['cambios'][0]
        self.assertEqual((cambio['antes'], cambio['despues'], cambio['motivo']),
                         ('Asignada', 'Revisar', 'Responde con otra MAC: 0E:00:00:00:00:01.'))
        self.abre(self.d.segmento.get_absolute_url())               # la pestaña General también los enseña

    def test_historico_de_una_ip(self):
        r = self.abre(reverse('escaner:ip_historico', args=[self.d.ip_pc.pk]))
        self.assertEqual(r.context['n_total'], 1)
        self.assertEqual(r.context['esperadas'], {'02:aa:bb:cc:dd:01'})

    def test_textos(self):
        self.assertEqual(self.d.aviso.color, 'yellow')
        self.assertIn('10.20.0.200', str(self.d.aviso))
        self.assertIn('10.20.0.171', str(self.d.avistamiento))
        self.assertFalse(self.d.avistamiento.es_sonda)


class EscaneoDePuertos(TestCase):
    """El escaneo de puertos: nuevos con aviso, confirmados, cerrados (solo si la IP sigue viva), reabiertos, los
    accesos que crea y cuándo toca."""

    @classmethod
    def setUpTestData(cls):
        from nucleo.models import Ajustes
        cls.ajustes = Ajustes.actuales()
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        Segmento.objects.create(red=red('192.168.50.0/24'), escanear=False)
        cls.srv = equipo('srv', '02:00:00:00:00:70', '10.20.0.70/23')
        cls.sin_escanear = equipo('otra-red', '02:00:00:00:00:71', '192.168.50.71/24')
        cls.delicado = equipo('rayos-x', '02:00:00:00:00:72', '10.20.0.72/23')
        Maquina.objects.filter(nombre='rayos-x').update(excluir_descubrimiento=True)

    def escanea(self, abiertos):
        from .puertos import EscaneoPuertos
        llamadas = []

        def simula(objetivos):
            llamadas.append(objetivos)
            return {ip: set(abiertos.get(ip, ())) for ip in objetivos}
        # sin DNS inverso ni las webs (sus pruebas, en tests_dns.py y tests_webs.py)
        with mock.patch.object(sondas, 'abiertos', side_effect=simula), \
                mock.patch.object(sondas, 'nombres_dns', return_value={}), \
                mock.patch.object(sondas, 'certificado', return_value=None), \
                mock.patch.object(identificacion, 'lee', return_value=identificacion.Resultado()), \
                mock.patch.object(webs, 'lee', return_value=webs.Resultado()):
            e = EscaneoPuertos(salida=lambda *_: None).ejecuta(self.ajustes)
        e.llamadas = llamadas
        return e

    def test_que_ips_y_que_puertos(self):
        e = self.escanea({})
        self.assertEqual(set(e.llamadas[0]), {'10.20.0.70'})      # ni la de otra red sin escanear ni la excluida
        self.ajustes.puertos_escaner = '22, 8000-8002'
        e = self.escanea({})
        self.assertEqual(e.llamadas[0]['10.20.0.70'], [22, 8000, 8001, 8002])

    def test_nuevo_con_aviso_y_su_acceso(self):
        from maquinas.models import Acceso
        from red.models import PuertoAbierto
        e = self.escanea({'10.20.0.70': {22, 5432}})
        self.assertEqual(len(e.nuevos), 2)
        ssh = PuertoAbierto.objects.get(ip=self.srv, puerto=22)
        self.assertEqual((ssh.estado, ssh.servicio, ssh.protocolo), ('nuevo', 'ssh', 'tcp'))
        self.assertEqual(Aviso.objects.filter(tipo='P', ip='10.20.0.70', revisado__isnull=True).count(), 2)
        self.assertEqual(list(Acceso.objects.filter(maquina__nombre='srv').values_list('tipo', 'direccion')),
                         [('ssh', 'ssh://10.20.0.70')])
        # confirmarlo cierra su aviso
        ssh.estado = 'confirmado'
        ssh.save()
        self.assertEqual(Aviso.objects.filter(tipo='P', revisado__isnull=True).count(), 1)
        # la segunda vez no repite nada
        e = self.escanea({'10.20.0.70': {22, 5432}})
        self.assertEqual((len(e.nuevos), len(e.accesos)), (0, 0))

    def test_cerrado_solo_si_la_ip_sigue_viva_y_reabierto(self):
        from red.models import PuertoAbierto
        self.escanea({'10.20.0.70': {22, 443}})
        e = self.escanea({})                                     # no contesta nada y no ha respondido: apagada
        self.assertEqual(e.cerrados, [])
        e = self.escanea({'10.20.0.70': {22}})                   # viva, pero sin el 443
        self.assertEqual([p.puerto for p in e.cerrados], [443])
        self.assertEqual(PuertoAbierto.objects.get(ip=self.srv, puerto=443).estado, 'cerrado')
        e = self.escanea({'10.20.0.70': {22, 443}})              # vuelve a abrirse: nuevo otra vez, con aviso
        self.assertEqual([p.puerto for p in e.reabiertos], [443])
        self.assertTrue(Aviso.objects.filter(texto__startswith='Puerto 443/tcp abierto otra vez').exists())

    def test_cuando_toca(self):
        from .puertos import toca
        self.ajustes.ultimo_escaneo_puertos = None
        self.assertTrue(toca(self.ajustes))
        self.ajustes.ultimo_escaneo_puertos = timezone.now() - timedelta(hours=1)
        self.assertFalse(toca(self.ajustes))                    # por defecto, cada 3 horas
        self.ajustes.frecuencia_puertos = 1
        self.assertTrue(toca(self.ajustes))

    def test_lista_de_puertos(self):
        from .puertos import PUERTOS_COMUNES, lista_de_puertos
        self.assertEqual(lista_de_puertos(''), PUERTOS_COMUNES)
        self.assertEqual(lista_de_puertos('80; 1-3'), [1, 2, 3, 80])
        for malo in ('abc', '0-10', '70000', '1-30000'):
            with self.subTest(malo), self.assertRaises(ValueError):
                lista_de_puertos(malo)
