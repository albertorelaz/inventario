"""
«Probar» un perfil de acceso: solo la administración; lee el equipo con el perfil y enseña nombre, fabricante,
modelo, nº de serie y cuántos puertos tiene, sin guardar nada. Solo se elige una de las máquinas del perfil
(Maquina.perfil_de_acceso), que se lee en su IP principal (o por su nombre) con la espera corta propia. Lo de cuando las
máquinas no tenían su perfil (el equipo se escribía, con su aviso si la página se cortaría antes de saber que no
responde) se sigue probando con probar.maquinas_del_perfil sin máquinas (escrito()).

Se lee con la fuente fija del cliente SNMP (escaner/snmp/cliente.FuenteFija, el switch de escaner/snmp/tests.py): ningún
equipo de verdad. La clave del servidor, con override_settings (nunca la del entorno).
"""
import asyncio
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from pghistory.models import Events

from escaner.snmp import lectura
from escaner.snmp.cliente import ErrorSNMP, FuenteFija
from escaner.snmp.tests import switch_qbridge
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from . import probar
from .models import PerfilAcceso

CLAVE = 'clave-del-servidor-para-las-pruebas-1'
COMUNIDAD = 'comunidad-de-prueba-1'
DE_AUTENTICACION = 'secreta-autenticacion-1'


def escrito():
    """probar.py, como cuando las máquinas no tenían su perfil de acceso: el equipo se escribe."""
    return mock.patch('descubrimiento.probar.maquinas_del_perfil', return_value=None)


def lee_de_mentira(fuente):
    """Lo que hace lee_ya(), pero con una fuente fija en vez de un equipo de verdad."""
    def lee_ya(equipo, credenciales, **partes):
        return asyncio.run(lectura.lee(fuente, **partes))
    return lee_ya


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class Probar(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            cls.perfil = PerfilAcceso(nombre='Routers', tipo='snmp_v2c', espera=2, reintentos=1)
            cls.perfil.pon('comunidad', COMUNIDAD)
            cls.perfil.save()
            cls.v3 = PerfilAcceso(nombre='Planta v3', tipo='snmp_v3', usuario='lector', autenticacion='SHA')
            cls.v3.pon('clave_autenticacion', DE_AUTENTICACION)
            cls.v3.save()
        # las máquinas que se leen con cada perfil: srv-web en su IP principal y esxi01 por su nombre (no tiene)
        d = cls.d
        Maquina.objects.filter(pk__in=[d.vm.pk, d.esxi.pk]).update(perfil_de_acceso=cls.perfil)
        for m in Maquina.objects.filter(pk__in=[d.vm.pk, d.esxi.pk]):
            probar.confirma_destino(m)      # como al ponérselo en su formulario (Maquina.save)
        cls.sw = Maquina.objects.create(nombre='sw-planta1.example.org', perfil_de_acceso=cls.v3)

    def url(self, perfil=None):
        return url_de(PerfilAcceso, 'probar', (perfil or self.perfil).pk)

    def prueba(self, datos, perfil=None, fuente=None, **lee):
        """POST a «Probar» con la fuente fija: (respuesta, el lee_ya() de mentira)."""
        lee.setdefault('side_effect', lee_de_mentira(fuente or switch_qbridge()))
        with mock.patch('descubrimiento.probar.lee_ya', **lee) as lee_ya:
            r = self.client.post(self.url(perfil), datos)
        self.assertEqual(r.status_code, 200)
        return r, lee_ya

    def test_lee_sin_guardar_nada(self):
        self.assertContains(self.abre(self.perfil.get_absolute_url()), f'href="{self.url()}"')
        antes = Events.objects.count()
        with CaptureQueriesContext(connection) as consultas:
            r, lee_ya = self.prueba({'maquina': self.d.vm.pk})
        resultado = r.context['resultado']
        self.assertEqual((resultado.error, resultado.nombre, resultado.fabricante, resultado.modelo,
                          resultado.num_serie, resultado.puertos), ('', 'sw-planta2', 'HP', 'EJ-2400', 'SN-EJ-0001', 4))
        for texto in ('sw-planta2', 'EJ-2400', 'SN-EJ-0001', 'No se ha guardado nada'):
            self.assertContains(r, texto)
        # en su IP principal, con las credenciales del perfil, descifradas, la espera corta propia y sin la tabla de
        # MACs, los vecinos ni la ARP
        equipo, credenciales = lee_ya.call_args.args
        self.assertEqual((equipo, credenciales.version, credenciales.comunidad, credenciales.espera,
                          credenciales.reintentos), ('10.20.0.145', '2c', COMUNIDAD, float(probar.ESPERA),
                                                     probar.REINTENTOS))
        self.assertEqual(lee_ya.call_args.kwargs, {'macs': False, 'vecinos': False, 'arp': False})
        # nada guardado ni en el historial, y la comunidad no sale en la página
        escrituras = [c['sql'] for c in consultas.captured_queries
                      if re.match(r'\s*(INSERT|UPDATE|DELETE)', c['sql'], re.I) and 'django_session' not in c['sql']]
        self.assertEqual(escrituras, [])
        self.assertEqual(Events.objects.count(), antes)
        self.assertNotContains(r, COMUNIDAD)

    def test_con_snmp_v3(self):
        _, lee_ya = self.prueba({'maquina': self.sw.pk}, perfil=self.v3)
        self.assertEqual(lee_ya.call_args.args[0], 'sw-planta1.example.org')       # sin IP: por su nombre
        credenciales = lee_ya.call_args.args[1]
        self.assertEqual((credenciales.version, credenciales.usuario, credenciales.auth, credenciales.auth_clave),
                         ('3', 'lector', 'SHA', DE_AUTENTICACION))

    def test_un_equipo_que_no_responde(self):
        r, _ = self.prueba({'maquina': self.d.vm.pk},
                           side_effect=ErrorSNMP('no responde: ¿la IP, el puerto, la comunidad o un firewall?'))
        self.assertEqual(r.context['resultado'].error,
                         '10.20.0.145: No responde: ¿la IP, el puerto, la comunidad o un firewall?')
        self.assertContains(r, 'No responde')
        r, _ = self.prueba({'maquina': self.d.vm.pk}, side_effect=OSError(101, 'Network is unreachable'))
        self.assertIn('no se llega desde el servidor (Network is unreachable)', r.context['resultado'].error)

    def test_un_fortigate_sin_entity_mib(self):
        """Su modelo, nº de serie, versión y memoria, de las MIBs de Fortinet (escaner/snmp/fabricantes.py)."""
        from escaner.snmp.tests_fabricantes_snmp import fortigate
        r, _ = self.prueba({'maquina': self.d.vm.pk}, fuente=fortigate())
        resultado = r.context['resultado']
        self.assertEqual((resultado.fabricante, resultado.modelo, resultado.num_serie, resultado.version,
                          resultado.memoria_mb), ('Fortinet', 'FortiGate 200F', 'FG200FTK00000001', '7.2.5 build1517',
                                                  7812))
        for texto in ('FortiGate 200F', 'FG200FTK00000001', '7.2.5 build1517', '7812 MB'):
            self.assertContains(r, texto)

    def test_un_equipo_sin_nada(self):
        """Uno que responde sin ENTITY-MIB ni interfaces: lo que haya."""
        r, _ = self.prueba({'maquina': self.d.esxi.pk}, fuente=FuenteFija({lectura.SYS_NAME: b'impresora'}))
        self.assertEqual((r.context['resultado'].nombre, r.context['resultado'].puertos), ('impresora', 0))

    @escrito()
    def test_equipo_mal_escrito(self, _):
        for malo in ('', 'dos palabras', 'sw;rm', '10.20.0.300 x', 'a' * 254):
            with self.subTest(malo=malo):
                r, lee_ya = self.prueba({'equipo': malo})
                self.assertTrue(r.context['form'].errors)
                self.assertNotIn('resultado', r.context)
                lee_ya.assert_not_called()
        for bueno in ('192.0.2.5', '2001:db8::5', 'sw-planta1', 'sw_planta1.example.org'):
            self.assertTrue(probar.es_equipo(bueno), bueno)

    def test_solo_la_administracion(self):
        for grupo in ('Uso diario', 'Solo lectura'):
            with self.subTest(grupo=grupo):
                self.client.force_login(self.usuario_con_grupo(grupo))
                self.assertNotContains(self.abre(self.perfil.get_absolute_url()), self.url())
                self.assertEqual(self.client.get(self.url()).status_code, 403)
                with mock.patch('descubrimiento.probar.lee_ya') as lee_ya:
                    self.assertEqual(self.client.post(self.url(), {'maquina': self.d.vm.pk}).status_code, 403)
                lee_ya.assert_not_called()
        self.client.force_login(self.admin)
        # al abrir la página no se lee nada: solo al enviarla
        with mock.patch('descubrimiento.probar.lee_ya') as lee_ya:
            self.abre(self.url())
        lee_ya.assert_not_called()

    def test_con_sus_maquinas_nunca_se_corta(self):
        """Con la espera corta propia, el «no responde» llega siempre antes de que se corte la página: no se avisa
        aunque la del perfil sea larga."""
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(espera=30, reintentos=1)
        self.assertNotIn('se corta', self.abre(self.url()).content.decode())

    @escrito()
    def test_avisa_si_la_pagina_se_cortaria(self, _):
        self.assertNotIn('se corta', self.abre(self.url()).content.decode())
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(espera=30, reintentos=1)
        r = self.abre(self.url())
        self.assertContains(r, 'Con una espera de 30 s y 1 reintento, un equipo que no responde tarda hasta 60 s en '
                               'decirlo, y esta página se corta a los 60 s')
        # se puede probar igual: uno que responde, responde antes
        r, _ = self.prueba({'equipo': '10.20.0.5'})
        self.assertEqual(r.context['resultado'].nombre, 'sw-planta2')

    def test_el_limite_es_el_del_servidor_web(self):
        conf = (Path(settings.BASE_DIR) / 'config' / 'gunicorn.conf.py').read_text(encoding='utf-8')
        self.assertEqual(int(re.search(r'^timeout\s*=\s*(\d+)', conf, re.M).group(1)), probar.LIMITE)

    def test_sin_la_clave_del_servidor_o_con_claves_que_no_se_leen(self):
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            r, lee_ya = self.prueba({'maquina': self.d.vm.pk})
        self.assertIn('Falta la clave de cifrado del servidor', r.context['resultado'].error)
        lee_ya.assert_not_called()
        with override_settings(INVENTARIO_CLAVE_CIFRADO='otra-clave-del-servidor-para-las-pruebas-2'):
            r, lee_ya = self.prueba({'maquina': self.d.vm.pk})
        self.assertIn('No se puede leer la comunidad', r.context['resultado'].error)
        lee_ya.assert_not_called()
        # un perfil al que le falta la comunidad
        sin = PerfilAcceso.objects.create(nombre='Sin comunidad', tipo='snmp_v2c')
        Maquina.objects.filter(pk=self.d.pc.pk).update(perfil_de_acceso=sin)
        probar.confirma_destino(Maquina.objects.get(pk=self.d.pc.pk))
        r, lee_ya = self.prueba({'maquina': self.d.pc.pk}, perfil=sin)
        self.assertEqual(r.context['resultado'].error, 'El perfil no vale para leer: Falta la comunidad. Corrígelo '
                                                       '(Editar).')
        lee_ya.assert_not_called()

    def test_con_las_maquinas_del_perfil(self):
        """Solo se elige una de las de ese perfil, se lee en su IP principal (o por su nombre) y con la espera corta
        propia, aunque la del perfil sea larga."""
        self.assertEqual(list(probar.maquinas_del_perfil(self.perfil)), [self.d.esxi, self.d.vm])
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(espera=60, reintentos=10)
        r = self.abre(self.url())
        self.assertEqual(list(r.context['form'].fields), ['maquina'])
        self.assertEqual(list(r.context['form'].fields['maquina'].queryset), [self.d.esxi, self.d.vm])
        self.assertNotContains(r, 'se corta')
        r, lee_ya = self.prueba({'maquina': self.d.pc.pk})                  # no es de este perfil
        self.assertIn('maquina', r.context['form'].errors)
        lee_ya.assert_not_called()
        r, lee_ya = self.prueba({'maquina': self.d.vm.pk})
        equipo, credenciales = lee_ya.call_args.args
        self.assertEqual((equipo, credenciales.espera, credenciales.reintentos),
                         ('10.20.0.145', float(probar.ESPERA), probar.REINTENTOS))
        r, lee_ya = self.prueba({'maquina': self.d.esxi.pk})                # sin IP principal: por su nombre
        self.assertEqual(lee_ya.call_args.args[0], 'esxi01')
        self.assertEqual(r.context['resultado'].nombre, 'sw-planta2')
        # un perfil sin máquinas: no hay nada que elegir
        r = self.abre(self.url(PerfilAcceso.objects.create(nombre='Sin máquinas', tipo='snmp_v2c')))
        self.assertContains(r, 'Ninguna máquina se lee todavía con este perfil.')


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class SoloEquiposDelInventario(PruebaWeb):
    """Mientras el equipo se escribe, las credenciales solo van a una IP de un segmento del inventario o a una IP
    registrada (nunca al propio servidor, de enlace local, multidifusión...), un nombre se lee en la IP que se resolvió
    al comprobarlo, y cada prueba se apunta en el registro de la aplicación."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            cls.perfil = PerfilAcceso(nombre='Routers', tipo='snmp_v2c')
            cls.perfil.pon('comunidad', COMUNIDAD)
            cls.perfil.save()

    def envia(self, equipo, **dns):
        with escrito(), \
                mock.patch('descubrimiento.probar.lee_ya', side_effect=lee_de_mentira(switch_qbridge())) as lee_ya, \
                mock.patch('descubrimiento.probar.socket.getaddrinfo', **dns):
            r = self.client.post(url_de(PerfilAcceso, 'probar', self.perfil.pk), {'equipo': equipo})
        self.assertEqual(r.status_code, 200)
        return r, lee_ya

    def test_fuera_del_inventario_no_se_manda_nada(self):
        for equipo in ('127.0.0.1', '::1', '169.254.169.254', '224.0.0.1', '0.0.0.0', '240.0.0.1', '203.0.113.10',
                       '192.0.2.5', '::ffff:127.0.0.1'):
            with self.subTest(equipo=equipo):
                r, lee_ya = self.envia(equipo)
                self.assertIn('equipo', r.context['form'].errors)
                self.assertNotIn('resultado', r.context)
                lee_ya.assert_not_called()
        # un nombre que resuelve fuera (o a la propia máquina), o que no existe
        for ip in ('203.0.113.10', '127.0.0.1'):
            with self.subTest(nombre_a=ip):
                r, lee_ya = self.envia('servidor-ajeno.example.com', return_value=[(2, 2, 17, '', (ip, 0))])
                self.assertIn('equipo', r.context['form'].errors)
                lee_ya.assert_not_called()
        r, lee_ya = self.envia('no-existe.example.org', side_effect=OSError(-2, 'Name or service not known'))
        self.assertIn('no se encuentra en el DNS', str(r.context['form'].errors))
        lee_ya.assert_not_called()

    def test_dentro_del_inventario_se_lee_y_se_apunta(self):
        with self.assertLogs('nucleo.auditoria', 'INFO') as registro:
            # de un segmento, registrada (10.20.0.145, de la VM) o por un nombre que resuelve a una de ellas
            for equipo, dns in (('10.20.1.77', {}), ('10.20.0.145', {}),
                                ('sw-planta1.example.org', {'return_value': [(2, 2, 17, '', ('10.20.0.8', 0))]})):
                with self.subTest(equipo=equipo):
                    r, lee_ya = self.envia(equipo, **dns)
                    self.assertEqual(r.context['resultado'].nombre, 'sw-planta2')
                    lee_ya.assert_called_once()
        self.assertEqual(len(registro.output), 3)
        self.assertIn(f"usuario={self.admin.username!r} perfil='Routers'", registro.output[0])
        self.assertIn("equipo='sw-planta1.example.org' ip=10.20.0.8 responde (sw-planta2)", registro.output[2])
        self.assertNotIn(COMUNIDAD, '\n'.join(registro.output))
