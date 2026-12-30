"""
Pruebas de la lectura SNMP periódica (escaner/snmp/ronda.py, manage.py lee_snmp con su candado y manage.py
lecturas_snmp, el contenedor lecturas que la lanza: ya no el descubrimiento, que no lleva la clave de cifrado), de la tabla
LecturaSNMP (y de que sobrescribir el inventario la vacía), de la página «Lecturas SNMP» y de la limpieza de las MACs
vistas por SNMP que ya no se ven. Sin red: el lector es una corrutina de mentira que devuelve Lecturas (o las de
tests_aplica, leídas de tablas fijas) o lanza ErrorSNMP o TimeoutError. Los equipos y las MACs son inventados
(00:00:5E:00:53:xx).

Las pruebas de la ronda le pasan las máquinas y parchean ronda.perfil_de; las de que_leer, con el perfil de acceso de
verdad de las máquinas (Maquina.perfil_de_acceso).
"""
import asyncio
import io
import signal
import subprocess
import sys
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Software, SoftwareInstalado
from conexiones import limpiezas as limpiezas_conexiones
from conexiones.models import MacVista, PuertoRed
from descubrimiento.models import PerfilAcceso
from importacion import sobrescribir
from maquinas.models import CategoriaMaquina, Fabricante, Maquina, Modelo
from nucleo.models import Ajustes
from nucleo.pruebas import PruebaWeb
from nucleo.tests_id_en_la_direccion import RAROS

from . import parametros, periodicas
from .management.commands import descubrimiento, lecturas_snmp
from .models import LecturaSNMP
from .snmp import cliente, ronda
from .snmp import lectura as L
from .snmp.cliente import ErrorSNMP
from .snmp.tests_aplica import planta
from .tests import Proceso

CLAVE = 'clave-del-servidor-para-las-pruebas-1'
NO_RESPONDE = 'no responde: ¿la IP, el puerto, la comunidad o un firewall?'


def una_lectura(nombre='srv', software=('Programa de ejemplo',)):
    return L.Lectura(L.Sistema(nombre=nombre), software=[L.SoftwareLeido(s, 4) for s in software])


class Lector:
    """Un lector de mentira: {host: Lectura | excepción | corrutina}. Apunta lo que se le pide."""

    def __init__(self, respuestas):
        self.respuestas = respuestas
        self.pedidos = {}

    async def __call__(self, host, credenciales, **partes):
        self.pedidos[host] = partes
        r = self.respuestas[host]
        if isinstance(r, BaseException):
            raise r
        if callable(r):
            return await r(**partes)
        return r


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class ConEquipos(TestCase):
    @classmethod
    def setUpTestData(cls):
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        servidor = CategoriaMaquina.objects.filter(tipo='servidor').order_by('pk').first()
        cls.core = Maquina.objects.create(nombre='sw-core', categoria=categoria['Switch'])
        cls.planta = Maquina.objects.create(nombre='sw-planta1', categoria=categoria['Switch'])
        cls.srv = Maquina.objects.create(nombre='srv-ficheros', categoria=servidor)
        Software.objects.create(nombre='Programa de ejemplo')     # escrito a mano: lo leído casa con él
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            cls.perfil = PerfilAcceso(nombre='Switches de planta', tipo='snmp_v2c')
            cls.perfil.pon('comunidad', 'comunidad-de-prueba-1')
            cls.perfil.save()

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)
        parche = mock.patch.object(ronda, 'perfil_de', lambda m: self.perfil)
        parche.start()
        self.addCleanup(parche.stop)

    def ronda(self, respuestas, maquinas=None, ahora=None, **opciones):
        lector = Lector(respuestas)
        equipos = ronda.Ronda(lector=lector, **opciones).ejecuta(ahora or self.ahora, maquinas=maquinas)
        return lector, {e.maquina.nombre: e for e in equipos}


class LaRonda(ConEquipos):
    def test_uno_no_responde_y_el_otro_se_guarda(self):
        async def de_planta(**partes):
            return await L.lee(planta(), **partes)
        lector, equipos = self.ronda({'sw-core': ErrorSNMP(NO_RESPONDE), 'sw-planta1': de_planta},
                                     maquinas=[self.core, self.planta])
        # sw-core, con su error; sw-planta1, al inventario
        core = LecturaSNMP.objects.get(maquina=self.core)
        self.assertEqual((core.error, core.ultima, core.ultima_buena, core.perfil), (
            'No responde: ¿la IP, el puerto, la comunidad o un firewall?', self.ahora, None, self.perfil))
        buena = LecturaSNMP.objects.get(maquina=self.planta)
        self.assertEqual((buena.error, buena.ultima, buena.ultima_buena), ('', self.ahora, self.ahora))
        self.assertEqual((buena.puertos, buena.macs, buena.vecinos, buena.arp, buena.software), (5, 5, 1, 0, 0))
        self.assertTrue(PuertoRed.objects.filter(maquina=self.planta, puerto='Gi1/0/48').exists())
        self.assertTrue(MacVista.objects.filter(switch=self.planta, origen='snmp').exists())
        self.assertTrue(equipos['sw-planta1'].resumen.de_red)
        self.assertIn('5 puertos', equipos['sw-planta1'].texto())
        self.assertIn('No responde', equipos['sw-core'].texto())
        # a los de red, sus tablas; sin el software
        self.assertEqual(lector.pedidos['sw-planta1'], {'macs': True, 'vecinos': True, 'arp': True,
                                                        'direcciones': True, 'software': False})

    def test_una_parte_que_no_se_entiende_no_tira_el_equipo(self):
        # un valor raro hace fallar la tabla ARP (snmp/lectura.Lector._parte): sale vacía, con su aviso en la línea de
        # la orden, y lo demás se guarda como siempre
        async def de_planta(**partes):
            with mock.patch.object(L.Lector, 'arp', mock.AsyncMock(side_effect=TypeError('valor raro'))):
                return await L.lee(planta(), **partes)
        _, equipos = self.ronda({'sw-planta1': de_planta}, maquinas=[self.planta])
        buena = LecturaSNMP.objects.get(maquina=self.planta)
        self.assertEqual((buena.error, buena.ultima_buena, buena.puertos, buena.macs, buena.arp),
                         ('', self.ahora, 5, 5, 0))
        self.assertIn('5 puertos', equipos['sw-planta1'].texto())
        self.assertIn('No se ha podido leer la tabla ARP: el equipo da un valor que no se entiende (TypeError).',
                      equipos['sw-planta1'].texto())

    def test_un_error_despues_no_borra_lo_ultimo_bueno(self):
        self.ronda({'srv-ficheros': una_lectura()}, maquinas=[self.srv], ahora=self.ahora - timedelta(hours=1))
        self.ronda({'srv-ficheros': ErrorSNMP(NO_RESPONDE)}, maquinas=[self.srv])
        lec = LecturaSNMP.objects.get(maquina=self.srv)
        self.assertEqual((lec.ultima, lec.ultima_buena, lec.software), (self.ahora, self.ahora - timedelta(hours=1), 1))
        self.assertTrue(lec.error)
        # y la siguiente buena quita el error
        self.ronda({'srv-ficheros': una_lectura(software=())}, maquinas=[self.srv])
        lec.refresh_from_db()
        self.assertEqual((lec.error, lec.ultima_buena, lec.software), ('', self.ahora, 0))

    def test_guarda_sus_direcciones_y_un_error_no_las_borra(self):
        """Las direcciones del propio equipo, de la última lectura buena: para la puerta de enlace de los segmentos
        cuando no se puede leer (red/snmp.puertas_de_enlace)."""
        lec = L.Lectura(L.Sistema(nombre='sw-core'), direcciones=[L.DireccionPropia('10.0.10.2', 24, None),
                                                                 L.DireccionPropia('10.0.99.2')])
        self.ronda({'sw-core': lec}, maquinas=[self.core], ahora=self.ahora - timedelta(hours=1))
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.core).direcciones, ['10.0.10.2/24', '10.0.99.2'])
        _, equipos = self.ronda({'sw-core': ErrorSNMP(NO_RESPONDE)}, maquinas=[self.core])
        guardada = LecturaSNMP.objects.get(maquina=self.core)
        self.assertEqual((guardada.error, guardada.direcciones), ('No responde: ¿la IP, el puerto, la comunidad o un '
                                                                 'firewall?', ['10.0.10.2/24', '10.0.99.2']))
        self.assertFalse(equipos['sw-core'].configuracion)

    def test_a_un_servidor_solo_el_sistema_y_el_software(self):
        lector, equipos = self.ronda({'srv-ficheros': una_lectura()}, maquinas=[self.srv])
        self.assertEqual(lector.pedidos['srv-ficheros'], {'macs': False, 'vecinos': False, 'arp': False,
                                                          'direcciones': False, 'software': True})
        self.assertFalse(equipos['srv-ficheros'].resumen.de_red)
        self.assertFalse(PuertoRed.objects.filter(maquina=self.srv).exists())
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.srv).software, 1)

    def test_en_su_ip_principal_o_por_su_nombre(self):
        import ipaddress

        from red.models import DireccionIP
        ip = DireccionIP.objects.create(direccion=ipaddress.ip_interface('10.20.0.10/24'), maquina=self.srv,
                                        estado='asignada')
        Maquina.objects.filter(pk=self.srv.pk).update(ip_principal=ip)
        self.srv.refresh_from_db()
        lector, _ = self.ronda({'10.20.0.10': una_lectura(), 'sw-core': una_lectura()},
                               maquinas=[self.srv, self.core])
        self.assertEqual(set(lector.pedidos), {'10.20.0.10', 'sw-core'})

    def test_claves_que_no_se_leen(self):
        with override_settings(INVENTARIO_CLAVE_CIFRADO='otra-clave-del-servidor-para-las-pruebas-2'):
            lector, equipos = self.ronda({}, maquinas=[self.core])
        self.assertEqual(lector.pedidos, {})                # no se le manda nada
        error = LecturaSNMP.objects.get(maquina=self.core).error
        self.assertIn('No se puede leer la comunidad', error)
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            self.ronda({}, maquinas=[self.core])
        self.assertIn('Falta la clave de cifrado del servidor', LecturaSNMP.objects.get(maquina=self.core).error)

    def test_un_perfil_que_no_vale_para_leer(self):
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(comunidad='')
        self.perfil.refresh_from_db()
        lector, _ = self.ronda({}, maquinas=[self.core])
        self.assertEqual(lector.pedidos, {})
        self.assertIn('no vale para leer', LecturaSNMP.objects.get(maquina=self.core).error)

    def test_un_perfil_de_api_no_se_lee(self):
        api = PerfilAcceso.objects.create(nombre='vCenter', tipo='vcenter')
        with mock.patch.object(ronda, 'perfil_de', lambda m: api):
            lector, _ = self.ronda({}, maquinas=[self.core])
        self.assertEqual(lector.pedidos, {})
        self.assertIn('todavía no se puede usar', LecturaSNMP.objects.get(maquina=self.core).error)

    def test_el_tiempo_limite(self):
        async def lento(**partes):
            await asyncio.sleep(5)
        with mock.patch.object(ronda, 'LIMITE', 0.05):
            _, equipos = self.ronda({'sw-core': lento, 'srv-ficheros': una_lectura()}, maquinas=[self.core, self.srv])
        self.assertIn('No ha acabado de leerse en 0.05 s', equipos['sw-core'].error)
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.srv).error, '')
        # lanzado por el propio cliente, igual
        _, equipos = self.ronda({'sw-core': TimeoutError()}, maquinas=[self.core])
        self.assertIn('No ha acabado de leerse', equipos['sw-core'].error)

    def test_otros_fallos_sin_su_detalle(self):
        _, equipos = self.ronda({'sw-core': ValueError('comunidad-de-prueba-1'),
                                 'srv-ficheros': OSError(113, 'No route to host')}, maquinas=[self.core, self.srv])
        self.assertEqual(equipos['sw-core'].error, 'Ha fallado la lectura (ValueError).')
        self.assertEqual(equipos['srv-ficheros'].error, 'No se llega desde el servidor (No route to host).')

    def test_si_falla_al_guardar_los_demas_siguen(self):
        with mock.patch.object(ronda, 'aplica_lectura', side_effect=[RuntimeError('roto'), mock.DEFAULT]) as aplica:
            aplica.return_value = mock.Mock(de_red=False, programas=0, software=None)
            _, equipos = self.ronda({'sw-core': una_lectura(), 'srv-ficheros': una_lectura()},
                                    maquinas=[self.core, self.srv])
        self.assertIn('no se ha podido guardar lo leído (RuntimeError: roto)', equipos['sw-core'].error)
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.srv).error, '')
        self.assertIsNone(LecturaSNMP.objects.get(maquina=self.core).ultima_buena)

    def test_a_la_vez_como_mucho_los_concurrentes(self):
        a_la_vez, maximo = [0], [0]

        async def cuenta(**partes):
            a_la_vez[0] += 1
            maximo[0] = max(maximo[0], a_la_vez[0])
            await asyncio.sleep(0.02)
            a_la_vez[0] -= 1
            return una_lectura()
        with mock.patch.object(ronda, 'CONCURRENTES', 2):
            self.ronda({m.nombre: cuenta for m in (self.core, self.planta, self.srv)},
                       maquinas=[self.core, self.planta, self.srv])
        self.assertEqual(maximo[0], 2)

    def test_simular_no_escribe(self):
        async def de_planta(**partes):
            return await L.lee(planta(), **partes)
        _, equipos = self.ronda({'sw-planta1': de_planta}, maquinas=[self.planta], simular=True)
        self.assertEqual(equipos['sw-planta1'].numeros()['puertos'], 5)
        self.assertFalse(LecturaSNMP.objects.exists() or PuertoRed.objects.filter(maquina=self.planta).exists())

    def test_simular_dice_lo_que_cambiaria_y_lo_que_daria_de_alta(self):
        """Antes de la primera ronda: lo que cambiaría en cada máquina y lo que se daría de alta en los catálogos, sin
        guardar nada (aplica.simula_sistema)."""
        leido = L.Lectura(L.Sistema(nombre='sw-planta1', objeto='1.3.6.1.4.1.9.1.1208', fabricante='Cisco',
                                    modelo='WS-C2960X-48FPD-L', num_serie='FOC0000X0AA'))
        _, equipos = self.ronda({'sw-planta1': leido}, maquinas=[self.planta], simular=True)
        self.assertIn('Si se guardara, cambiaría en la máquina: modelo (vacío → «Cisco WS-C2960X-48FPD-L») y nº de '
                      'serie (vacío → «FOC0000X0AA»). Se daría de alta en los catálogos: el fabricante «Cisco» y el '
                      'modelo «Cisco WS-C2960X-48FPD-L».', equipos['sw-planta1'].texto())
        self.assertFalse(Fabricante.objects.exists() or Modelo.objects.exists() or LecturaSNMP.objects.exists())
        self.assertEqual((Maquina.objects.get(pk=self.planta.pk).modelo, Maquina.objects.get(pk=self.planta.pk)
                          .num_serie), (None, ''))

    def test_lo_viejo_se_borra_al_acabar_la_ronda_entera(self):
        LecturaSNMP.objects.create(maquina=self.planta, ultima=self.ahora - timedelta(days=2), error='Viejo')
        # con un equipo suelto, no
        self.ronda({'sw-core': una_lectura()}, maquinas=[self.core])
        self.assertEqual(LecturaSNMP.objects.count(), 2)
        # con la ronda entera (que_leer), sí
        with mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk=self.core.pk)):
            self.ronda({'sw-core': una_lectura()})
        self.assertEqual(list(LecturaSNMP.objects.values_list('maquina__nombre', flat=True)), ['sw-core'])
        # simulando, tampoco
        LecturaSNMP.objects.create(maquina=self.planta, ultima=self.ahora, error='Viejo')
        with mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk=self.core.pk)):
            self.ronda({'sw-core': una_lectura()}, simular=True)
        self.assertEqual(LecturaSNMP.objects.count(), 2)

    def test_se_borra_con_su_maquina_y_su_perfil_se_vacia(self):
        self.ronda({'sw-core': una_lectura(), 'srv-ficheros': una_lectura()}, maquinas=[self.core, self.srv])
        self.srv.delete()
        PerfilAcceso.objects.filter(pk=self.perfil.pk).delete()
        self.assertEqual(list(LecturaSNMP.objects.values_list('maquina__nombre', 'perfil')), [('sw-core', None)])


class ElSoftware(ConEquipos):
    """El software de los servidores en la ronda (snmp/software.py): cuándo se leyó entera su tabla, lo que se quita
    del catálogo al acabar y lo que se haría, simulando."""

    def una_ronda(self, respuestas, maquinas=None, ahora=None, **opciones):
        la_ronda = ronda.Ronda(lector=Lector(respuestas), **opciones)
        equipos = la_ronda.ejecuta(ahora or self.ahora, maquinas=maquinas)
        return la_ronda, {e.maquina.nombre: e for e in equipos}

    def test_software_leido_solo_con_la_tabla_entera(self):
        antes = self.ahora - timedelta(hours=1)
        self.ronda({'srv-ficheros': una_lectura(software=('Programa de ejemplo', 'tomcat9_9.0.70-2_all'))},
                   maquinas=[self.srv], ahora=antes)
        lec = LecturaSNMP.objects.get(maquina=self.srv)
        self.assertEqual((lec.software, lec.software_leido), (2, antes))
        # una lectura buena sin nada que se entienda en su tabla: no la ha leído entera
        self.ronda({'srv-ficheros': una_lectura(software=('---',))}, maquinas=[self.srv])
        lec.refresh_from_db()
        self.assertEqual((lec.ultima_buena, lec.software, lec.software_leido), (self.ahora, 0, antes))
        # ni un error
        self.ronda({'srv-ficheros': ErrorSNMP(NO_RESPONDE)}, maquinas=[self.srv], ahora=self.ahora + timedelta(hours=1))
        lec.refresh_from_db()
        self.assertEqual(lec.software_leido, antes)
        # a un switch no se le apunta software: nunca
        self.ronda({'sw-core': una_lectura()}, maquinas=[self.core])
        self.assertIsNone(LecturaSNMP.objects.get(maquina=self.core).software_leido)

    def test_quita_del_catalogo_lo_que_ya_no_esta_en_ninguna_maquina(self):
        suelto = Software.objects.create(nombre='paquete-suelto', version='1.0', automatico=True)
        a_mano = Software.objects.create(nombre='Programa sin instalar', version='1.0')
        # también con un equipo suelto
        la_ronda, _ = self.una_ronda({'srv-ficheros': una_lectura(software=('tomcat9_9.0.70-2_all',))},
                                     maquinas=[self.srv], ahora=self.ahora - timedelta(days=8))
        self.assertEqual((la_ronda.catalogo.altas, la_ronda.catalogo.quitados), (1, 1))
        self.assertEqual(la_ronda.catalogo.texto(), 'Catálogo de software: 1 dados de alta y 1 quitados que ya no '
                                                    'estaban en ninguna máquina.')
        self.assertFalse(Software.objects.filter(pk=suelto.pk).exists())
        self.assertTrue(Software.objects.filter(pk=a_mano.pk).exists())
        # lo que se quita de su última máquina sale del catálogo en la misma ronda (la entera)
        with mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk=self.srv.pk)):
            la_ronda, _ = self.una_ronda({'srv-ficheros': una_lectura()})
        self.assertEqual(la_ronda.catalogo.quitados, 1)
        self.assertFalse(Software.objects.filter(nombre='tomcat9').exists())

    def test_simular(self):
        Software.objects.create(nombre='paquete-suelto', version='1.0', automatico=True)
        antes = (Software.objects.count(), Software.pgh_event_model.objects.count())
        la_ronda, equipos = self.una_ronda(
            {'srv-ficheros': una_lectura(software=('Programa de ejemplo', 'tomcat9_9.0.70-2_all'))},
            maquinas=[self.srv], simular=True)
        self.assertIn('Software: se apuntarían 2 y se pondrían al día 0; se darían de alta en el catálogo 1: '
                      '«tomcat9 9.0.70-2».', equipos['srv-ficheros'].texto())
        self.assertEqual(la_ronda.catalogo.texto(), 'Catálogo de software: se darían de alta 1 programas distintos y '
                                                    'se quitarían 1 que ya no estarían en ninguna máquina.')
        self.assertEqual((Software.objects.count(), Software.pgh_event_model.objects.count()), antes)
        self.assertFalse(SoftwareInstalado.objects.exists() or LecturaSNMP.objects.exists())
        # si falla, lo dice y sigue
        from .snmp import software
        with mock.patch.object(software, 'planifica', side_effect=RuntimeError('sin base')):
            _, equipos = self.una_ronda({'srv-ficheros': una_lectura()}, maquinas=[self.srv], simular=True)
        self.assertIn('No se ha podido simular el software (RuntimeError: sin base).', equipos['srv-ficheros'].texto())


class QueLeer(TestCase):
    def test_ni_las_excluidas_ni_las_retiradas(self):
        a = Maquina.objects.create(nombre='sw-a')
        Maquina.objects.create(nombre='sw-excluida', excluir_descubrimiento=True)
        Maquina.objects.create(nombre='sw-retirada', estado='retirada')
        self.assertEqual(list(ronda.leibles(Maquina.objects.all())), [a])

    @override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
    def test_con_el_perfil_de_acceso_de_verdad(self):
        snmp = PerfilAcceso.objects.create(nombre='SNMP', tipo='snmp_v3', usuario='lector')
        api = PerfilAcceso.objects.create(nombre='vCenter', tipo='vcenter')
        buena = Maquina.objects.create(nombre='sw-a', perfil_de_acceso=snmp)
        apagada = Maquina.objects.create(nombre='sw-apagada', perfil_de_acceso=snmp, estado='apagada')
        Maquina.objects.create(nombre='sw-sin-perfil')
        Maquina.objects.create(nombre='esxi-api', perfil_de_acceso=api)
        Maquina.objects.create(nombre='sw-excluida', perfil_de_acceso=snmp, excluir_descubrimiento=True)
        Maquina.objects.create(nombre='sw-retirada', perfil_de_acceso=snmp, estado='retirada')
        self.assertEqual(list(ronda.que_leer()), [buena, apagada])
        self.assertEqual(ronda.perfil_de(ronda.que_leer()[0]), snmp)

    @override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
    def test_la_ronda_con_la_fk_de_verdad(self):
        """Sin parchear nada: la ronda lee las máquinas de que_leer() con las credenciales de su perfil, y una
        retirada ni se lee ni se apaga."""
        perfil = PerfilAcceso(nombre='Switches', tipo='snmp_v2c')
        perfil.pon('comunidad', 'comunidad-de-prueba-2')
        perfil.save()
        switch = CategoriaMaquina.objects.get(nombre='Switch')
        sw = Maquina.objects.create(nombre='sw-a', categoria=switch, perfil_de_acceso=perfil)
        retirada = Maquina.objects.create(nombre='sw-retirada', categoria=switch, perfil_de_acceso=perfil,
                                          estado='retirada')
        LecturaSNMP.objects.create(maquina=retirada, ultima=timezone.now() - timedelta(days=3),
                                   ultima_buena=timezone.now() - timedelta(days=3))
        lector = Lector({'sw-a': una_lectura()})
        la_ronda = ronda.Ronda(lector=lector)
        equipos = la_ronda.ejecuta()
        self.assertEqual([e.maquina for e in equipos], [sw])
        self.assertEqual(list(lector.pedidos), ['sw-a'])
        self.assertEqual(equipos[0].credenciales.comunidad, 'comunidad-de-prueba-2')
        self.assertEqual(list(LecturaSNMP.objects.values_list('maquina__nombre', 'perfil', 'error')),
                         [('sw-a', perfil.pk, '')])
        self.assertEqual(Maquina.objects.get(pk=retirada.pk).estado, 'retirada')


class LaOrden(ConEquipos):
    def setUp(self):
        super().setUp()
        for parche in (mock.patch.object(ronda, 'que_leer',
                                         lambda: Maquina.objects.filter(pk__in=[self.core.pk, self.srv.pk])
                                         .order_by('nombre')),):
            parche.start()
            self.addCleanup(parche.stop)

    def orden(self, respuestas, *args):
        salida = io.StringIO()
        with mock.patch.object(cliente, 'lee_equipo', Lector(respuestas)):
            try:
                call_command('lee_snmp', *args, stdout=salida)
            except CommandError as e:
                return salida.getvalue(), e
        return salida.getvalue(), None

    def test_lee_y_acaba_bien_aunque_alguno_falle(self):
        """Los equipos que fallan salen con su error, pero no hacen fallar la orden (ni la pasada de lecturas_snmp)."""
        texto, error = self.orden({'sw-core': ErrorSNMP(NO_RESPONDE), 'srv-ficheros': una_lectura()})
        self.assertIsNone(error)
        self.assertIn('sw-core (sw-core): No responde', texto)
        self.assertNotIn('AVISO', texto)
        self.assertIn('srv-ficheros (srv-ficheros)', texto)
        self.assertIn('2 equipos leídos, 1 con error.', texto)
        self.assertEqual(LecturaSNMP.objects.count(), 2)
        texto, error = self.orden({'sw-core': una_lectura(), 'srv-ficheros': una_lectura()})
        self.assertIsNone(error)
        self.assertIn('2 equipos leídos, sin errores.', texto)

    def test_los_de_la_configuracion_son_avisos(self):
        """Unas credenciales de SNMP v3 que el equipo no acepta o un equipo sin perfil: avisos, no errores."""
        clave_mala = ErrorSNMP(cliente.ERRORES['Wrong SNMP PDU digest'])
        texto, error = self.orden({'sw-core': clave_mala, 'srv-ficheros': ErrorSNMP(NO_RESPONDE)})
        self.assertIsNone(error)
        self.assertIn('AVISO: sw-core (sw-core): La clave de autenticación no es esa.', texto)
        self.assertNotIn('AVISO: srv-ficheros', texto)
        self.assertIn('2 equipos leídos, 1 con error y 1 con un aviso de configuración.', texto)
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.core).error, 'La clave de autenticación no es esa.')
        # con los errores de verdad de pysnmp (los objetos de errind, como llegan; también los informes del equipo:
        # usmStatsDecryptionErrors es errind.decryptionError, cuyo texto no es «Decryption error»)
        from pysnmp.proto import errind

        def de_pysnmp(indicacion):
            with self.assertRaises(ErrorSNMP) as error:
                cliente.Cliente._comprueba(indicacion, None, None)
            return error.exception

        for indicacion, traducido in ((errind.wrongDigest, 'la clave de autenticación no es esa'),
                                      (errind.unknownUserName, 'el equipo no conoce ese usuario'),
                                      (errind.unsupportedSecurityLevel, 'el equipo no admite ese nivel de seguridad'),
                                      (errind.decryptionError, 'la clave de cifrado no es esa')):
            with self.subTest(indicacion=str(indicacion)):
                error = de_pysnmp(indicacion)
                self.assertTrue(str(error).startswith(traducido))
                self.assertTrue(ronda.de_configuracion(error))
        self.assertFalse(ronda.de_configuracion(de_pysnmp(errind.requestTimedOut)))
        self.assertFalse(ronda.de_configuracion(ErrorSNMP(NO_RESPONDE)))
        with mock.patch.object(ronda, 'perfil_de', lambda m: None):
            texto, error = self.orden({})
        self.assertIsNone(error)
        self.assertIn('AVISO: sw-core (sw-core): No tiene perfil de acceso.', texto)
        self.assertIn('2 equipos leídos, 2 con un aviso de configuración.', texto)

    def test_solo_acaba_con_error_si_falla_la_ronda(self):
        """Un fallo de la propia ronda sí sale de la orden (manage.py acaba con el código 1)."""
        with mock.patch.object(ronda.Ronda, 'ejecuta', side_effect=RuntimeError('sin base')), \
                self.assertRaisesMessage(RuntimeError, 'sin base'):
            self.orden({})

    def test_un_equipo_suelto_y_simular(self):
        from .management.commands.lee_snmp import SIN_PUERTAS
        texto, error = self.orden({'srv-ficheros': una_lectura()}, '--equipo', 'SRV-FICHEROS', '--simular')
        self.assertIsNone(error)
        self.assertIn('1 equipo leído, sin errores (simulado: no se ha guardado nada).', texto)
        # las puertas de enlace son de la ronda entera: con un equipo suelto, se dice cómo verlas
        self.assertIn(SIN_PUERTAS, texto)
        self.assertFalse(LecturaSNMP.objects.exists())
        _, error = self.orden({}, '--equipo', 'sw-planta1')
        self.assertIn('«sw-planta1» no se lee por SNMP', str(error))

    def test_simular_dice_la_version_exacta(self):
        """lee_snmp --simular de un FortiGate: su máquina iría con su versión exacta, que se daría de alta con el fin
        de soporte de su rama; la rama, nunca (escaner/snmp/catalogo.py)."""
        import datetime

        from maquinas.models import SistemaOperativo
        fortinet = Fabricante.objects.create(nombre='Fortinet')
        rama = SistemaOperativo.objects.create(nombre='FortiOS 7.4', familia='firmware', fabricante=fortinet,
                                               fin_soporte=datetime.date(2028, 3, 31))
        Maquina.objects.filter(pk=self.core.pk).update(sistema_operativo=rama)
        fortigate = L.Lectura(L.Sistema(nombre='sw-core', objeto='1.3.6.1.4.1.12356.101.1.2011',
                                        version='7.4.11 build2878'))
        texto, error = self.orden({'sw-core': fortigate, 'srv-ficheros': una_lectura()}, '--simular')
        self.assertIsNone(error)
        self.assertIn('Si se guardara, cambiaría en la máquina: sistema operativo («FortiOS 7.4» → «FortiOS '
                      '7.4.11»). Se daría de alta en los catálogos: el sistema operativo «FortiOS 7.4.11» (con el fin '
                      'de soporte de «FortiOS 7.4», 31/03/2028).', texto)
        # de la ronda entera, también las puertas de enlace que cambiarían (aquí, ninguna: nadie enruta)
        self.assertIn('Puertas de enlace (simulado, no se guarda nada): no cambiaría la puerta de enlace ni la VLAN '
                      'de ningún segmento.', texto)
        self.assertEqual((SistemaOperativo.objects.count(), Maquina.objects.get(pk=self.core.pk).sistema_operativo),
                         (1, rama))

    def test_la_linea_del_catalogo_de_software(self):
        Software.objects.create(nombre='paquete-suelto', version='1.0', automatico=True)
        respuestas = {'sw-core': una_lectura(), 'srv-ficheros': una_lectura(software=('tomcat9_9.0.70-2_all',))}
        texto, _ = self.orden(respuestas)
        self.assertIn('Catálogo de software: 1 dados de alta y 1 quitados que ya no estaban en ninguna máquina.',
                      texto)
        # simulando, lo que se haría
        otro = Software.objects.create(nombre='otro-suelto', version='1.0', automatico=True)
        texto, _ = self.orden(respuestas, '--simular')
        self.assertIn('Catálogo de software: se quitarían 1 que ya no estarían en ninguna máquina.', texto)
        self.assertTrue(Software.objects.filter(pk=otro.pk).exists())
        # y sin máquinas que leer
        with mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.none()):
            texto, _ = self.orden({})
        self.assertIn('Catálogo de software: 1 quitados que ya no estaban en ninguna máquina.', texto)
        self.assertFalse(Software.objects.filter(pk=otro.pk).exists())

    def test_sin_equipos_que_leer_borra_lo_viejo(self):
        LecturaSNMP.objects.create(maquina=self.planta, ultima=self.ahora, error='Viejo')
        with mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.none()):
            texto, error = self.orden({})
        self.assertIn('Ninguna máquina tiene un perfil de acceso de SNMP', texto)
        self.assertFalse(LecturaSNMP.objects.exists())


class LaLineaDeCadaEquipo(SimpleTestCase):
    """La línea de cada equipo de lee_snmp (docker compose logs lecturas) es siempre una, aunque lleve texto del equipo
    con saltos de línea u otros caracteres de control (en un aviso de la lectura o en el mensaje de un error): van
    escritos como en Python (ronda.Equipo.texto). Si no, un equipo hostil o una respuesta de SNMP v2c falsa colaría en
    la salida líneas que parecerían de la orden o de otro equipo."""
    FALSA = '\nfw-borde (192.0.2.254), 0.3 s, por la API: 12 puertos.\r\u2028\x85\x00\tLa pasada de snmp ha fallado'
    # como sale en la línea
    ESCRITA = r'\nfw-borde (192.0.2.254), 0.3 s, por la API: 12 puertos.\r\u2028\x85\x00\tLa pasada de snmp ha fallado'

    def una(self, equipo):
        texto = equipo.texto()
        self.assertEqual(texto.splitlines(), [texto])
        self.assertIsNone(ronda.CONTROL.search(texto))
        return texto

    def equipo(self, **datos):
        return ronda.Equipo(SimpleNamespace(nombre='sw-core'), None, donde='192.0.2.20', de_red=True, **datos)

    def test_por_snmp(self):
        lectura = L.Lectura(L.Sistema(nombre='sw-core'), avisos=[f'un aviso{self.FALSA}'])
        self.assertIn(f'leídos. Un aviso{self.ESCRITA}.', self.una(self.equipo(lectura=lectura)))

    def test_por_la_api(self):
        lectura = L.Lectura(L.Sistema(nombre='fw'), avisos=[f'Un aviso{self.FALSA}'])
        self.assertIn(f'entradas ARP leídas. Un aviso{self.ESCRITA}',
                      self.una(self.equipo(lectura=lectura, metodo='api')))

    def test_con_un_error(self):
        # el de una excepción al guardar lo leído (las de PostgreSQL traen su DETAIL en otra línea)
        error = ('Se ha leído, pero no se ha podido guardar lo leído (IntegrityError: duplicate key value\nDETAIL:  '
                 f'Key (puerto)=(1/1{self.FALSA}) already exists.).')
        self.assertEqual(self.una(self.equipo(error=error)),
                         'sw-core (192.0.2.20): Se ha leído, pero no se ha podido guardar lo leído (IntegrityError: '
                         rf'duplicate key value\nDETAIL:  Key (puerto)=(1/1{self.ESCRITA}) already exists.).')


class EnTareas(SimpleTestCase):
    """La lanza el contenedor lecturas (manage.py lecturas_snmp), que lleva la clave de cifrado de los perfiles; ya no
    el descubrimiento, que no la lleva (compose.yaml: INVENTARIO_CLAVE_CIFRADO vacía): desde él, cada lectura fallaba
    en todos los equipos con «Falta la clave de cifrado del servidor». cada_snmp cierra las conexiones viejas (como
    cada_escaner): sin base, con los minutos parcheados."""

    def test_no_esta_en_el_descubrimiento(self):
        self.assertFalse([t for t in descubrimiento.TAREAS if 'lee_snmp' in t[1]])
        self.assertFalse(hasattr(descubrimiento, 'cada_snmp'))

    def test_esta_en_lecturas_snmp(self):
        # con la de Redfish (escaner/ronda_redfish.py), que también lee credenciales de los perfiles
        from escaner import ronda_redfish
        self.assertEqual(lecturas_snmp.TAREAS, [('snmp', ['lee_snmp'], lecturas_snmp.cada_snmp),
                                                ('redfish', ['lee_redfish'], ronda_redfish.CADA)])

    def test_cada_minutos_snmp(self):
        with mock.patch.object(parametros, 'minutos_snmp', return_value=15):
            self.assertEqual(periodicas.segundos(lecturas_snmp.cada_snmp), 900)
            self.assertEqual(periodicas.texto_cada(lecturas_snmp.cada_snmp()), 'cada 15 min')
        # en punto: con 15, a las :00, :15, :30, :45
        self.assertEqual(periodicas.siguiente(900, ahora=1000), 1800)
        # sin base, los de antes (o los de siempre)
        with mock.patch.object(parametros, 'minutos_snmp', side_effect=RuntimeError('sin base')):
            self.assertEqual(lecturas_snmp.cada_snmp(900), 900)
            self.assertEqual(lecturas_snmp.cada_snmp(), 3600)

    def bucle(self, orden, plan, vueltas):
        """La orden con el reloj de mentira (empieza en t=960, 60 s por vuelta), 15 minutos entre consultas SNMP (5
        entre pasadas del escáner) y Popen simulado: cada proceso lanzado sigue el siguiente de plan[su orden] (los
        argumentos de Proceso), o acaba enseguida. Para con SIGTERM a las `vueltas`. Devuelve (la salida, [(cuándo,
        proceso)])."""
        lanzados, manejadores, reloj = [], {}, {'t': 960.0, 'vueltas': 0}

        def lanza(orden_):
            lista = plan.get(orden_[-1]) or []
            proceso = Proceso(orden_, **(lista.pop(0) if lista else {'vivo': 0}))
            lanzados.append((reloj['t'], proceso))
            return proceso

        def duerme(segundos):
            reloj['t'] += 60
            reloj['vueltas'] += 1
            if reloj['vueltas'] == vueltas:
                manejadores[signal.SIGTERM]()

        salida = io.StringIO()
        with mock.patch.object(signal, 'signal', side_effect=lambda s, h: manejadores.__setitem__(s, h)), \
                mock.patch.object(subprocess, 'Popen', side_effect=lanza), \
                mock.patch.object(periodicas.time, 'time', side_effect=lambda: reloj['t']), \
                mock.patch.object(periodicas.time, 'sleep', side_effect=duerme), \
                mock.patch.object(parametros, 'minutos_snmp', return_value=15), \
                mock.patch.object(parametros, 'minutos_escaner', return_value=5):
            call_command(orden, stdout=salida)
        return salida.getvalue(), lanzados

    def test_el_descubrimiento_no_la_lanza(self):
        texto, lanzados = self.bucle('descubrimiento', {'escucha': [{'vivo': None}]}, vueltas=3 * 60)
        self.assertNotIn('lee_snmp', [p.orden[-1] for _, p in lanzados])
        self.assertIn('escaner', [p.orden[-1] for _, p in lanzados])
        self.assertNotIn('snmp', texto.splitlines()[0])

    @override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
    def test_lecturas_snmp_la_lanza_cada_minutos_snmp_una_cada_vez(self):
        """Con 15 minutos: la primera a las :15 en punto (t=1800); la segunda dura 20 minutos y falla, así que la
        tercera espera a que acabe y va en la vuelta siguiente (nunca dos a la vez); las demás, otra vez en punto. Al
        parar, la que está en marcha se para."""
        plan = {'lee_snmp': [{'vivo': 0}, {'vivo': 20, 'codigo': 1}, {'vivo': 0}, {'vivo': 0}, {'vivo': None}]}
        texto, todos = self.bucle('lecturas_snmp', plan, vueltas=80)
        self.assertEqual({p.orden[-1] for _, p in todos}, {'lee_snmp', 'lee_redfish'})
        # la de Redfish, cada 5 minutos en punto, por su lado
        self.assertEqual([t for t, p in todos if p.orden[-1] == 'lee_redfish'][:3], [1200.0, 1500.0, 1800.0])
        lanzados = [(t, p) for t, p in todos if p.orden[-1] == 'lee_snmp']
        cuando = [t for t, _ in lanzados]
        self.assertEqual(lanzados[0][1].orden[0], sys.executable)
        self.assertTrue(lanzados[0][1].orden[1].endswith('manage.py'))
        self.assertEqual(cuando[:2], [1800.0, 2700.0])
        self.assertEqual(cuando[2], 2700.0 + 21 * 60)          # en la vuelta en que acaba la segunda
        self.assertEqual(cuando[3:5], [4500.0, 5400.0])
        self.assertEqual(len(cuando), 5)
        self.assertEqual(texto.splitlines()[0], 'Lecturas SNMP en marcha: snmp cada 15 min, redfish cada 5 min')
        self.assertNotIn('AVISO', texto)
        self.assertIn('La pasada de snmp ha fallado (código 1)', texto)
        self.assertIn('Parando las lecturas SNMP', texto)
        self.assertTrue(lanzados[-1][1].terminado)

    @override_settings(INVENTARIO_CLAVE_CIFRADO='')
    def test_lecturas_snmp_sin_la_clave_avisa_y_sigue(self):
        texto, lanzados = self.bucle('lecturas_snmp', {}, vueltas=20)
        self.assertIn('AVISO: Falta la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO', texto)
        self.assertEqual([t for t, p in lanzados if p.orden[-1] == 'lee_snmp'], [1800.0])


class ElCandado(TestCase):
    """Una lectura que guarda cada vez (ronda.CANDADO): la periódica y una a mano no se cruzan. La otra conexión es como
    la de otro proceso (nucleo/tests_limpieza_candado.py)."""

    def setUp(self):
        from nucleo.tests_limpieza_candado import otra_conexion
        self.otra = otra_conexion()
        self.addCleanup(self.otra.close)

    def toma(self):
        return self.otra.execute('SELECT pg_try_advisory_lock(%s)', [ronda.CANDADO]).fetchone()[0]

    def lanza(self, *args):
        salida = io.StringIO()
        with mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.none()), \
                mock.patch.object(ronda.Ronda, 'ejecuta', return_value=[]) as ejecuta:
            call_command('lee_snmp', *args, stdout=salida)
        return salida.getvalue(), ejecuta

    def test_con_otra_en_marcha_no_lee(self):
        from .management.commands.lee_snmp import YA_EN_MARCHA
        from nucleo.management.commands.limpieza_diaria import LIMPIEZA
        self.assertNotIn(ronda.CANDADO, (7203101, 7203102, LIMPIEZA))
        self.assertTrue(self.toma())
        texto, ejecuta = self.lanza()            # sin CommandError: sale con 0
        self.assertEqual(texto, YA_EN_MARCHA + '\n')
        ejecuta.assert_not_called()
        # --simular no guarda: no lo necesita
        texto, ejecuta = self.lanza('--simular')
        self.assertIn('no hay nada que leer', texto)
        ejecuta.assert_called_once()
        # cuando la otra acaba, ya se puede; y al acabar lo suelta
        self.otra.execute('SELECT pg_advisory_unlock(%s)', [ronda.CANDADO])
        texto, ejecuta = self.lanza()
        self.assertIn('no hay nada que leer', texto)
        ejecuta.assert_called_once()
        self.assertTrue(self.toma())
        self.otra.execute('SELECT pg_advisory_unlock(%s)', [ronda.CANDADO])

    def test_si_falla_la_ronda_tambien_lo_suelta(self):
        with mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.none()), \
                mock.patch.object(ronda.Ronda, 'ejecuta', side_effect=RuntimeError('sin base')), \
                self.assertRaisesMessage(RuntimeError, 'sin base'):
            call_command('lee_snmp', stdout=io.StringIO())
        self.assertTrue(self.toma())
        self.otra.execute('SELECT pg_advisory_unlock(%s)', [ronda.CANDADO])

    def test_lo_suelta_tambien_si_falla(self):
        with mock.patch.object(ronda, 'que_leer', side_effect=RuntimeError('se rompe')):
            with self.assertRaises(RuntimeError):
                call_command('lee_snmp', stdout=io.StringIO())
        self.assertTrue(self.toma())
        self.otra.execute('SELECT pg_advisory_unlock(%s)', [ronda.CANDADO])


class LosMinutosDeAjustes(TestCase):
    def test_minutos_snmp(self):
        self.assertEqual(parametros.minutos_snmp(), 60)
        Ajustes.objects.update_or_create(pk=1, defaults={'minutos_snmp': 15})
        self.assertEqual(parametros.minutos_snmp(), 15)
        from types import SimpleNamespace
        self.assertEqual(parametros.minutos_snmp(SimpleNamespace(minutos_snmp=0)), 60)


class AlSobrescribir(TestCase):
    def test_se_vacia_con_las_maquinas(self):
        borrar, donde, anular = sobrescribir.que_se_borra()
        self.assertIn(LecturaSNMP, borrar)
        m = Maquina.objects.create(nombre='sw-core')
        LecturaSNMP.objects.create(maquina=m, ultima=timezone.now())
        sobrescribir.vacia()
        self.assertFalse(LecturaSNMP.objects.exists())


class MacsVistasViejas(TestCase):
    def test_las_de_snmp_a_los_365_dias(self):
        ahora = timezone.now()
        switch = Maquina.objects.create(nombre='sw-core')
        hace = {}
        for mac, origen, dias in (('00:00:5e:00:53:a1', 'snmp', 366), ('00:00:5e:00:53:a2', 'snmp', 364),
                                  ('00:00:5e:00:53:a3', 'a_mano', 900), ('00:00:5e:00:53:a4', 'plantilla', 900)):
            v = MacVista.objects.create(switch=switch, mac=mac, origen=origen)
            MacVista.objects.filter(pk=v.pk).update(ultima_vez=ahora - timedelta(days=dias))
            hace[mac] = v
        self.assertIn(limpiezas_conexiones.macs_vistas_que_ya_no_se_ven, limpiezas_conexiones.LIMPIEZAS)
        self.assertEqual(limpiezas_conexiones.macs_vistas_que_ya_no_se_ven(ahora), 1)
        self.assertEqual(sorted(MacVista.objects.values_list('mac', flat=True)),
                         ['00:00:5e:00:53:a2', '00:00:5e:00:53:a3', '00:00:5e:00:53:a4'])
        from nucleo.historial import modelo_eventos
        evento = modelo_eventos(MacVista)
        if evento is not None:
            baja = evento.objects.get(pgh_obj_id=hace['00:00:5e:00:53:a1'].pk, pgh_label='delete')
            self.assertEqual(baja.pgh_context.metadata['motivo'], 'El SNMP no la ve desde hace más de 365 días')


class LaPagina(PruebaWeb):
    def setUp(self):
        super().setUp()
        ahora = timezone.now()
        LecturaSNMP.objects.create(maquina=self.d.esxi, perfil=self.d.perfil, ultima=ahora, ultima_buena=ahora,
                                   segundos=1.5, puertos=4, macs=12, vecinos=1, arp=3, software=0)
        LecturaSNMP.objects.create(maquina=self.d.pc, ultima=ahora, error='No responde: ¿la IP, el puerto, la '
                                   'comunidad o un firewall?')

    def test_la_lista_y_su_filtro(self):
        r = self.abre(reverse('escaner:lecturas_snmp'))
        self.assertContains(r, self.d.esxi.get_absolute_url())
        self.assertContains(r, 'No responde: ¿la IP')
        self.assertContains(r, 'Con error <b class="ms-1">1</b>', html=False)
        self.assertEqual(r.context['n'], 2)
        r = self.abre(reverse('escaner:lecturas_snmp') + '?error=1')
        self.assertEqual([lec.maquina for lec in r.context['lecturas']], [self.d.pc])
        r = self.abre(reverse('escaner:lecturas_snmp') + f'?perfil={self.d.perfil.pk}')
        self.assertEqual([lec.maquina for lec in r.context['lecturas']], [self.d.esxi])
        self.assertContains(r, self.d.perfil.get_absolute_url())
        self.assertEqual(r.context['n_con_error'], 0)      # las que dan error, solo las de ese perfil
        r = self.abre(reverse('escaner:lecturas_snmp') + '?perfil=x')          # lo que no vale, sin filtro
        self.assertEqual(r.context['n'], 2)

    def test_un_perfil_que_no_es_un_id(self):
        # escrito a mano con cifras que no son del 0 al 9 («²», «①», «١»), muy largo o con signo: no es de ningún
        # perfil (nucleo.filtros.un_id), y la lista y su descarga salen sin ese filtro, como con «x»: nunca un error 500
        for valor in RAROS:
            with self.subTest(valor=valor):
                r = self.abre(reverse('escaner:lecturas_snmp'), data={'perfil': valor})
                self.assertEqual((r.context['n'], r.context['perfil'], r.context['n_con_error']), (2, None, 1))
                self.assertContains(r, reverse('escaner:lecturas_snmp_exportar') + '?formato=csv')
                r = self.abre(reverse('escaner:lecturas_snmp_exportar'), data={'perfil': valor, 'formato': 'csv'})
                self.assertEqual(len(r.content.decode('utf-8-sig').splitlines()), 3)
        # con un id, el suyo, también el de un perfil que no existe (ninguna)
        r = self.abre(reverse('escaner:lecturas_snmp'), data={'perfil': f'0{self.d.perfil.pk}'})
        self.assertEqual(([lec.maquina for lec in r.context['lecturas']], r.context['perfil']),
                         ([self.d.esxi], self.d.perfil))
        r = self.abre(reverse('escaner:lecturas_snmp'), data={'perfil': '0'})
        self.assertEqual((r.context['n'], r.context['perfil']), (0, None))
        self.assertContains(r, reverse('escaner:lecturas_snmp_exportar') + '?perfil=0&amp;formato=csv')

    def test_la_descarga(self):
        r = self.abre(reverse('escaner:lecturas_snmp_exportar') + '?formato=csv&error=1')
        texto = r.content.decode('utf-8-sig').splitlines()
        self.assertEqual(texto[0], 'Equipo;Perfil de acceso;Última lectura;Última buena;Estado;Error;Qué corregir;'
                                   'Segundos;Puertos;MACs;Vecinos;ARP;Software;Software leído;Cómo;Direcciones;'
                                   'Puerta de enlace sin cambiar')
        self.assertEqual(len(texto), 2)
        self.assertTrue(texto[1].startswith(f'{self.d.pc};;'))
        r = self.abre(reverse('escaner:lecturas_snmp_exportar') + '?formato=xlsx')
        self.assertTrue(r['Content-Disposition'].endswith('.xlsx"'))
        # la página la ofrece, con su filtro
        r = self.abre(reverse('escaner:lecturas_snmp') + '?error=1')
        self.assertContains(r, reverse('escaner:lecturas_snmp_exportar') + '?error=1&amp;formato=csv')

    def test_quien_la_ve(self):
        for grupo in ('Solo lectura', 'Uso diario'):
            self.client.force_login(self.usuario_con_grupo(grupo))
            self.abre(reverse('escaner:lecturas_snmp'))
            r = self.abre(reverse('escaner:escaner'))
            self.assertContains(r, reverse('escaner:lecturas_snmp'))
        from django.contrib.auth import get_user_model
        nadie = get_user_model().objects.create_user('nadie', '', None)
        self.client.force_login(nadie)
        self.abre(reverse('escaner:lecturas_snmp'), 403)
        self.abre(reverse('escaner:lecturas_snmp_exportar'), 403)

    def test_desde_la_ficha_del_perfil(self):
        r = self.abre(self.d.perfil.get_absolute_url())
        self.assertContains(r, 'Equipos que se leen con este perfil')
        self.assertContains(r, reverse('escaner:lecturas_snmp') + f'?perfil={self.d.perfil.pk}')
        self.assertNotContains(r, 'Las máquinas todavía no tienen su perfil de acceso')

    def test_la_ficha_del_perfil_con_sus_equipos(self):
        Maquina.objects.filter(pk__in=[self.d.esxi.pk, self.d.pc.pk]).update(perfil_de_acceso=self.d.perfil)
        r = self.abre(self.d.perfil.get_absolute_url())
        self.assertContains(r, 'Equipos que se leen con este perfil (2)')
        self.assertContains(r, 'No responde: ¿la IP')
        # el error, con de cuándo es la lectura (y la última buena, si la hubo)
        self.assertContains(r, 'Lectura de hace 0 min</span>.')
        self.assertNotContains(r, 'la última buena')
        self.assertNotContains(r, 'este error es de una lectura sin ella')

    def test_la_ficha_del_perfil_con_un_error_de_antes_sin_la_clave(self):
        """La lectura periódica iba en el descubrimiento, que no lleva la clave de cifrado: cada equipo se quedaba con
        «Falta la clave de cifrado del servidor». Con la clave ya en el servidor (la web la tiene), la ficha dice que el
        error es de una lectura sin ella, de cuándo es y cuándo llega la siguiente, que pone lo que haya de verdad."""
        from descubrimiento import cifrado
        Maquina.objects.filter(pk__in=[self.d.esxi.pk, self.d.pc.pk]).update(perfil_de_acceso=self.d.perfil)
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            sin_clave = cifrado.problema()
        self.assertTrue(sin_clave.startswith(cifrado.FALTA_LA_CLAVE))
        antes = timezone.now() - timedelta(minutes=30)
        LecturaSNMP.objects.filter(maquina=self.d.esxi).update(error=sin_clave, ultima=antes)
        Ajustes.objects.update_or_create(pk=1, defaults={'minutos_snmp': 15})
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            r = self.abre(self.d.perfil.get_absolute_url())
            self.assertContains(r, 'Lectura de hace 30 min</span>; la última buena, <span')
            self.assertContains(r, 'El servidor ya tiene la clave: este error es de una lectura sin ella, y la '
                                   'siguiente (cada 15 min) dirá cómo va.', count=1)
            # la siguiente lectura (ya con la clave) pone lo que haya: aquí, que va bien
            LecturaSNMP.objects.filter(maquina=self.d.esxi).update(error='', ultima=timezone.now())
            r = self.abre(self.d.perfil.get_absolute_url())
            self.assertNotContains(r, 'Falta la clave de cifrado')
            self.assertNotContains(r, 'este error es de una lectura sin ella')
        # sin la clave en el servidor, el aviso de arriba lo dice (y no se dice que es de antes)
        LecturaSNMP.objects.filter(maquina=self.d.esxi).update(error=sin_clave, ultima=antes)
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            r = self.abre(self.d.perfil.get_absolute_url())
            self.assertNotContains(r, 'este error es de una lectura sin ella')
