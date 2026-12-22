"""
Pruebas del nombre DNS por DNS inverso, que lee el escaneo de puertos en las IPs que escanea:
- si da otro nombre, sustituye al que había (también al escrito a mano), con su apunte en el historial firmado
  «Escáner» («DNS inverso: antes X»); si no da ninguno, se deja el que había; lo cuenta la línea del resultado;
- la consulta (sondas.nombres_dns) tiene tiempo máximo y pocas a la vez: con el resolvedor simulado que tarda, la que
  pasa de su tiempo cuenta como sin nombre y no se espera a que acabe.
No se pregunta a ningún DNS de verdad.
"""
import socket
import threading
import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.models import Ajustes
from nucleo.pruebas import red
from red.models import DireccionIP, Segmento

from . import sondas
from .puertos import EscaneoPuertos
from .tests import equipo


def motivos(ip):
    """Los motivos del historial de una IP firmados por el escáner, del más antiguo al más reciente."""
    return [e.pgh_context.metadata['motivo'] for e in modelo_eventos(DireccionIP).objects.filter(
        pgh_obj_id=ip.pk, pgh_context__metadata__usuario='Escáner').select_related('pgh_context').order_by('pgh_id')]


class EnElEscaneoDePuertos(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ajustes = Ajustes.actuales()
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        Segmento.objects.create(red=red('192.168.50.0/24'), escanear=False)
        cls.srv = equipo('srv', '02:00:00:00:00:70', '10.20.0.70/23', nombre_dns='escrito-a-mano')
        cls.pc = equipo('pc', '02:00:00:00:00:71', '10.20.0.71/23', nombre_dns='pc.example.org')
        cls.sin_nombre = equipo('impresora', '02:00:00:00:00:72', '10.20.0.72/23')
        cls.fuera = equipo('otra-red', '02:00:00:00:00:73', '192.168.50.73/24', nombre_dns='otra')
        cls.delicado = equipo('rayos-x', '02:00:00:00:00:74', '10.20.0.74/23', nombre_dns='rayos-x')
        Maquina.objects.filter(nombre='rayos-x').update(excluir_descubrimiento=True)

    def escanea(self, nombres):
        salida, preguntadas = [], []

        def simula(ips):
            preguntadas.extend(ips)
            return {ip: nombres[ip] for ip in ips if ip in nombres}
        with mock.patch.object(sondas, 'abiertos', side_effect=lambda objetivos: {ip: set() for ip in objetivos}), \
                mock.patch.object(sondas, 'nombres_dns', side_effect=simula):
            e = EscaneoPuertos(salida=salida.append).ejecuta(self.ajustes)
        e.salida, e.preguntadas = salida, preguntadas
        return e

    def nombre(self, ip):
        return DireccionIP.objects.get(pk=ip.pk).nombre_dns

    def test_sustituye_tambien_el_escrito_a_mano(self):
        e = self.escanea({'10.20.0.70': 'srv.example.org', '10.20.0.72': 'impresora.example.org'})
        self.assertEqual((self.nombre(self.srv), self.nombre(self.sin_nombre)),
                         ('srv.example.org', 'impresora.example.org'))
        self.assertEqual(motivos(self.srv), ['DNS inverso: antes escrito-a-mano.'])
        self.assertEqual(motivos(self.sin_nombre), ['DNS inverso: antes no tenía nombre.'])
        self.assertEqual(sorted(e.dns), [('10.20.0.70', 'escrito-a-mano', 'srv.example.org'),
                                         ('10.20.0.72', '', 'impresora.example.org')])
        self.assertTrue(e.salida[-1].endswith(', 2 nombres DNS cambiados'), e.salida)
        # la segunda vez, nada que cambiar
        e = self.escanea({'10.20.0.70': 'srv.example.org', '10.20.0.72': 'impresora.example.org'})
        self.assertEqual(e.dns, [])
        self.assertEqual(len(motivos(self.srv)), 1)

    def test_sin_nombre_no_borra(self):
        e = self.escanea({})
        self.assertEqual((self.nombre(self.srv), self.nombre(self.pc)), ('escrito-a-mano', 'pc.example.org'))
        self.assertEqual((e.dns, motivos(self.pc)), ([], []))
        self.assertTrue(e.salida[-1].endswith(', 0 nombres DNS cambiados'))

    def test_las_mayusculas_no_son_otro_nombre(self):
        e = self.escanea({'10.20.0.71': 'PC.Example.org'})
        self.assertEqual((self.nombre(self.pc), e.dns), ('pc.example.org', []))

    def test_solo_las_ips_que_escanea(self):
        e = self.escanea({'192.168.50.73': 'otra.example.org', '10.20.0.74': 'rayos-x.example.org'})
        self.assertEqual(sorted(e.preguntadas), ['10.20.0.70', '10.20.0.71', '10.20.0.72'])
        self.assertEqual((self.nombre(self.fuera), self.nombre(self.delicado)), ('otra', 'rayos-x'))

    def test_no_sale_en_los_cambios_del_escaner(self):
        """«Cambios del escáner» (la pestaña del segmento, su General y el de la IP) son las altas y los cambios de
        estado: el nombre DNS no cambia el estado y no sale (antes salía como un cambio a su estado de siempre, y
        contaba para el tope de filas)."""
        import pghistory

        from red.general import _cambios_escaner

        from .vistas import cambios_escaner
        self.escanea({'10.20.0.70': 'srv.example.org'})
        self.assertEqual(cambios_escaner({'pgh_obj_id': self.srv.pk}, 30), [])
        self.assertEqual(_cambios_escaner({'pgh_obj_id': self.srv.pk}), [])
        with pghistory.context(usuario='Escáner', motivo='Asignada → Candidata a liberar. Sin responder 45 días.'):
            DireccionIP.objects.filter(pk=self.srv.pk).update(estado='candidata')
        self.assertEqual([(c['antes'], c['despues'], c['motivo']) for c in cambios_escaner({'pgh_obj_id': self.srv.pk}, 30)],
                         [('Asignada', 'Candidata a liberar', 'Sin responder 45 días.')])
        self.assertEqual(len(_cambios_escaner({'pgh_obj_id': self.srv.pk})), 1)

    def test_un_nombre_demasiado_largo_se_corta(self):
        largo = 'a' * 300 + '.example.org'
        self.escanea({'10.20.0.72': largo})
        self.assertEqual(self.nombre(self.sin_nombre), largo[:255])

    @override_settings(SECURE_SSL_REDIRECT=False)       # sin DEBUG, la web manda a https (como PruebaWeb)
    def test_lo_dice_el_historial_de_la_ficha(self):
        self.escanea({'10.20.0.70': 'srv.example.org'})
        self.client.force_login(get_user_model().objects.create_superuser('admin', '', None))
        r = self.client.get(url_de(DireccionIP, 'historial', self.srv.pk))
        self.assertContains(r, 'DNS inverso: antes escrito-a-mano.')
        self.assertContains(r, 'Escáner')


class LaConsulta(SimpleTestCase):
    """sondas.inverso y sondas.nombres_dns, con socket.gethostbyaddr simulado."""

    def test_inverso(self):
        respuestas = {'192.0.2.1': ('srv.example.org.', [], ['192.0.2.1']), '192.0.2.2': ('192.0.2.2', [], [])}

        def resuelve(ip):
            if ip not in respuestas:
                raise socket.herror(1, 'Unknown host')
            return respuestas[ip]
        with mock.patch.object(sondas.socket, 'gethostbyaddr', side_effect=resuelve):
            self.assertEqual(sondas.inverso('192.0.2.1'), 'srv.example.org')     # sin el punto final
            self.assertEqual(sondas.inverso('192.0.2.2'), '')                    # la IP no es un nombre
            self.assertEqual(sondas.inverso('192.0.2.3'), '')                    # sin nombre
        with mock.patch.object(sondas.socket, 'gethostbyaddr', side_effect=socket.gaierror(-3, 'Temporary failure')):
            self.assertEqual(sondas.inverso('192.0.2.1'), '')                    # el DNS no contesta

    def test_la_que_tarda_cuenta_como_sin_nombre(self):
        suelta = threading.Event()

        def resuelve(ip):
            if ip == '192.0.2.9':
                suelta.wait(5)                  # colgada hasta que acabe la prueba
            return f'equipo-{ip.rsplit(".", 1)[1]}.example.org'
        try:
            with mock.patch.object(sondas, 'inverso', side_effect=resuelve):
                antes = time.monotonic()
                nombres = sondas.nombres_dns(['192.0.2.1', '192.0.2.9', '192.0.2.2'], espera=1)
                tardo = time.monotonic() - antes
        finally:
            suelta.set()
        self.assertEqual(nombres, {'192.0.2.1': 'equipo-1.example.org', '192.0.2.2': 'equipo-2.example.org'})
        self.assertLess(tardo, 3)                   # no espera a la colgada (5 s)

    def test_pocas_a_la_vez(self):
        a_la_vez, cerrojo, maximo = [0], threading.Lock(), [0]

        def resuelve(ip):
            with cerrojo:
                a_la_vez[0] += 1
                maximo[0] = max(maximo[0], a_la_vez[0])
            time.sleep(0.02)
            with cerrojo:
                a_la_vez[0] -= 1
            return 'x.example.org'
        ips = [f'192.0.2.{n}' for n in range(1, 31)]
        with mock.patch.object(sondas, 'inverso', side_effect=resuelve):
            nombres = sondas.nombres_dns(ips, espera=2, simultaneas=3)
        self.assertEqual(len(nombres), 30)
        self.assertLessEqual(maximo[0], 3)

    def test_tiempo_maximo_de_todas(self):
        # todas colgadas: al acabar el tiempo, las que no han empezado se quedan sin preguntar
        suelta, preguntadas = threading.Event(), []

        def resuelve(ip):
            preguntadas.append(ip)
            suelta.wait(5)
            return 'x.example.org'
        try:
            with mock.patch.object(sondas, 'inverso', side_effect=resuelve):
                antes = time.monotonic()
                nombres = sondas.nombres_dns([f'192.0.2.{n}' for n in range(1, 11)], espera=0.2, simultaneas=2,
                                             tiempo_max=0.3)
                tardo = time.monotonic() - antes
        finally:
            suelta.set()
        self.assertEqual(nombres, {})
        self.assertEqual(len(preguntadas), 2)
        self.assertLess(tardo, 2)

    def test_sin_ips(self):
        self.assertEqual(sondas.nombres_dns([]), {})
