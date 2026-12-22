"""
Pruebas de los segmentos:
- «En el menú»: al importar, la celda vacía es Sí salvo que el segmento contenga otros, contando los de la base
  y los de todas las filas del fichero (el /16 antes o después de sus /24 da lo mismo); un Sí o un No escritos se
  respetan; en «Altas y cambios», lo que ya está con la celda vacía no cambia; en el alta de la web, Automático / Sí /
  No; al editar, la casilla;
- el Router de la ficha: la máquina de la IP registrada con la dirección de la puerta de enlace, en su VRF;
- el método de escaneo con varias tarjetas: el ARP va por la que tiene una dirección en el segmento (si ninguna, por
  la principal) y la escucha de ARP oye todas;
- lo que sale solo al exportar (Contenedor, Ocupación (%) y Método de escaneo), sin una consulta por fila.
Las columnas se buscan por su título y solo se suben las que hacen falta.
"""
import socket
import subprocess
from contextlib import contextmanager
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from escaner import sondas
from escaner import tests as escaner           # por el módulo: con sus clases aquí, se volverían a pasar sus pruebas
from escaner.escucha import USO, Escucha
from escaner.models import EstadoSegmento
from escaner.motor import Pasada
from importacion.plantillas import por_clave
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import inet, red

from . import ocupacion
from . import tests_importar_ips as ips       # por el módulo: con su clase aquí, se volverían a pasar sus pruebas
from .formularios import MENU_AUTOMATICO, SegmentoFormulario, SegmentoNuevoFormulario
from .models import VRF, DireccionIP, Segmento
from .tests_vrf import con_vrf

AVISO_MENU = 'En el menú: vacía y contiene otros segmentos, así que No.'


def en_menu(texto):
    return Segmento.objects.get(red=red(texto)).en_menu


class EnElMenuAlImportar(ips.ConImportar):
    def hoja(self, *filas, cabecera=('Red *', 'En el menú')):
        return {'Segmentos': [list(cabecera), *[list(f) for f in filas]]}

    def test_el_contenedor_antes_o_despues_de_sus_subsegmentos(self):
        for nombre, filas in (('antes', [('10.98.0.0/16', ''), ('10.98.1.0/24', ''), ('10.98.2.0/24', '')]),
                              ('después', [('10.97.1.0/24', ''), ('10.97.2.0/24', ''), ('10.97.0.0/16', '')])):
            with self.subTest(nombre):
                importacion, analisis = self.comprueba(self.hoja(*filas))
                filas_revisadas = self.filas(analisis, 'Segmentos')
                self.assertEqual([f.estado for f in filas_revisadas], ['nueva'] * 3)
                contenedor = next(f for f in filas_revisadas if f.valores[0].endswith('/16'))
                self.assertEqual(contenedor.avisos, [AVISO_MENU])
                self.assertEqual([f.avisos for f in filas_revisadas if f is not contenedor], [[], []])
                self.assertEqual(self.importa(importacion)['creadas'], 3)
                prefijo = '10.98' if nombre == 'antes' else '10.97'
                self.assertEqual([en_menu(f'{prefijo}.0.0/16'), en_menu(f'{prefijo}.1.0/24'),
                                  en_menu(f'{prefijo}.2.0/24')], [False, True, True])

    def test_sin_la_columna_es_como_vacia(self):
        importacion, _ = self.comprueba(self.hoja(('10.96.0.0/16',), ('10.96.4.0/24',), cabecera=('Red *',)))
        self.importa(importacion)
        self.assertEqual((en_menu('10.96.0.0/16'), en_menu('10.96.4.0/24')), (False, True))

    def test_un_si_o_un_no_escritos_se_respetan(self):
        importacion, analisis = self.comprueba(self.hoja(('10.95.0.0/16', 'Sí'), ('10.95.1.0/24', 'No'),
                                                         ('10.95.2.0/24', '')))
        self.assertEqual([f.avisos for f in self.filas(analisis, 'Segmentos')], [[], [], []])
        self.importa(importacion)
        self.assertEqual([en_menu('10.95.0.0/16'), en_menu('10.95.1.0/24'), en_menu('10.95.2.0/24')],
                         [True, False, True])

    def test_cuenta_los_que_ya_estan_en_la_base(self):
        # la /20 contiene la 10.20.0.0/23 de los datos de prueba (y está dentro de la /16, que ya es contenedor)
        importacion, analisis = self.comprueba(self.hoja(('10.20.0.0/20', ''), ('10.20.64.0/24', '')))
        self.assertEqual([f.avisos for f in self.filas(analisis, 'Segmentos')], [[AVISO_MENU], []])
        self.importa(importacion)
        self.assertEqual((en_menu('10.20.0.0/20'), en_menu('10.20.64.0/24')), (False, True))

    def test_no_cuenta_un_subsegmento_con_errores(self):
        # una hoja sola no es todo o nada: la /24 con errores no se crea, y la /16 no contiene nada
        importacion, analisis = self.comprueba(self.hoja(('10.94.0.0/16', '', ''), ('10.94.1.0/24', '', 'Inventado'),
                                                         cabecera=('Red *', 'En el menú', 'Estado')))
        contenedor, mala = self.filas(analisis, 'Segmentos')
        self.assertEqual((contenedor.estado, contenedor.avisos, mala.estado), ('nueva', [], 'error'))
        self.assertEqual(self.importa(importacion)['creadas'], 1)
        self.assertTrue(en_menu('10.94.0.0/16'))

    def test_solo_cuentan_los_de_su_vrf(self):
        con_vrf()
        # en Gestión no hay nada dentro de 10.20.0.0/20 (la /23 es de la global), ni en el fichero (la /24 es global)
        importacion, analisis = self.comprueba(self.hoja(('10.20.0.0/20', 'Gestión', ''), ('10.20.2.0/24', '', ''),
                                                         ('10.20.0.0/20', 'gestión', ''),
                                                         cabecera=('Red *', 'VRF', 'En el menú')))
        filas = self.filas(analisis, 'Segmentos')
        self.assertEqual(filas[2].estado, 'error')        # la misma, escrita dos veces (sin mirar mayúsculas)
        self.assertEqual([f.avisos for f in filas[:2]], [[], []])
        # y un VRF que se crea en el mismo libro: lo suyo, con lo suyo
        importacion2, analisis2 = self.comprueba({
            'VRF': [['Nombre *'], ['Invitados']],
            **self.hoja(('172.30.0.0/16', 'Invitados', ''), ('172.30.1.0/24', 'invitados', ''),
                        ('172.30.2.0/24', '', ''), cabecera=('Red *', 'VRF', 'En el menú'))})
        self.assertEqual([f.avisos for f in self.filas(analisis2, 'Segmentos')], [[AVISO_MENU], [], []])
        self.importa(importacion2)
        vrf = VRF.objects.get(nombre='Invitados')
        self.assertFalse(Segmento.objects.get(red=red('172.30.0.0/16'), vrf=vrf).en_menu)
        self.assertTrue(Segmento.objects.get(red=red('172.30.1.0/24'), vrf=vrf).en_menu)

    def test_en_altas_y_cambios(self):
        """En «Altas y cambios», lo nuevo sigue la misma regla (la /16 nueva con su /24 nueva, No); lo que ya está,
        con la celda vacía, no cambia aunque ahora contenga otros; un No escrito, sí."""
        Segmento.objects.create(red=red('10.92.0.0/16'), en_menu=True, descripcion='Ya estaba')
        Segmento.objects.create(red=red('10.90.0.0/16'), en_menu=True, descripcion='Ya estaba también')
        importacion, analisis = self.comprueba(self.hoja(
            ('10.92.0.0/16', ''), ('10.92.1.0/24', ''), ('10.91.0.0/16', ''), ('10.91.3.0/24', ''),
            ('10.90.0.0/16', 'No')), cambios=True)
        filas = self.filas(analisis, 'Segmentos')
        self.assertEqual([(f.estado, f.avisos) for f in filas], [
            ('existe', []), ('nueva', []), ('nueva', [AVISO_MENU]), ('nueva', []), ('cambia', [])])
        self.assertEqual([str(c) for c in filas[4].cambios], ['En el menú: Sí → No'])
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas']), (3, 1))
        self.assertEqual([en_menu(r) for r in ('10.92.0.0/16', '10.92.1.0/24', '10.91.0.0/16', '10.91.3.0/24',
                                               '10.90.0.0/16')], [True, True, False, True, False])

    def test_lo_dice_la_plantilla(self):
        columna = next(c for c in por_clave('segmentos').columnas if c.campo == 'en_menu')
        self.assertIn('Vacía: Sí, o No si contiene otros segmentos (de la base o del mismo fichero).', columna.ayuda)


class EnElMenuEnElFormulario(ips.ConImportar):
    def alta(self, **datos):
        r = self.client.post(url_de(Segmento, 'nuevo'), {'estado': 'activo', **datos})
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000])
        return Segmento.objects.get(red=red(datos['red']))

    def test_el_alta_ofrece_automatico_si_y_no(self):
        r = self.abre(url_de(Segmento, 'nuevo'))
        campo = r.context['form'].fields['en_menu']
        self.assertEqual(list(campo.choices), [('', MENU_AUTOMATICO), ('si', 'Sí'), ('no', 'No')])
        self.assertContains(r, MENU_AUTOMATICO)
        self.assertIsInstance(r.context['form'], SegmentoNuevoFormulario)

    def test_automatico(self):
        # la /18 contiene la 10.20.0.0/23 de los datos de prueba; la 10.61.0.0/24 no contiene nada
        self.assertFalse(self.alta(red='10.20.0.0/18', en_menu='').en_menu)
        self.assertTrue(self.alta(red='10.61.0.0/24', en_menu='').en_menu)
        # sin el campo en el POST, también automático
        self.assertFalse(self.alta(red='10.20.0.0/19').en_menu)
        # en otro VRF no cuenta lo de la global
        con_vrf()
        self.assertTrue(self.alta(red='10.20.0.0/17', vrf=self.d.vrf.pk, en_menu='').en_menu)

    def test_lo_que_no_es_una_red_es_un_error_del_formulario(self):
        """Automático busca los segmentos de dentro con la red escrita: una que no lo es («²», «abc») no llega a la
        base (daba un error de la aplicación), lo dice el campo."""
        for texto in ('²', '１２', '٣', 'abc', '10.20.0.1/23'):
            with self.subTest(texto):
                r = self.client.post(url_de(Segmento, 'nuevo'), {'estado': 'activo', 'red': texto, 'en_menu': ''})
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.context['form'].errors['red'])

    def test_si_y_no_escritos(self):
        self.assertTrue(self.alta(red='10.20.0.0/21', en_menu='si').en_menu)
        self.assertFalse(self.alta(red='10.62.0.0/24', en_menu='no').en_menu)

    def test_al_editar_la_casilla(self):
        r = self.abre(url_de(Segmento, 'editar', self.d.contenedor.pk))
        self.assertNotIsInstance(r.context['form'], SegmentoNuevoFormulario)
        self.assertIsInstance(r.context['form'], SegmentoFormulario)
        self.assertEqual(type(r.context['form'].fields['en_menu']).__name__, 'BooleanField')
        r = self.client.post(url_de(Segmento, 'editar', self.d.contenedor.pk),
                             {'red': '10.20.0.0/16', 'estado': 'activo', 'en_menu': 'on'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(en_menu('10.20.0.0/16'))


class Router(ips.ConImportar):
    def setUp(self):
        super().setUp()
        self.segmento = self.d.segmento
        self.segmento.puerta_enlace = inet('10.20.0.1/23')
        self.segmento.save()
        self.router = Maquina.objects.create(nombre='fw-pruebas', categoria=self.d.categorias['Firewall'])

    def ficha(self, segmento=None):
        return self.abre((segmento or self.segmento).get_absolute_url())

    def test_la_maquina_de_la_ip_de_la_puerta_de_enlace(self):
        DireccionIP.objects.create(direccion=inet('10.20.0.1/23'), maquina=self.router)
        # la misma dirección en otro VRF, con otra máquina: no es la de la tabla global
        DireccionIP.objects.create(direccion=inet('10.20.0.1/23'), vrf=self.d.vrf, maquina=self.d.esxi)
        self.assertEqual(self.segmento.router(), self.router)
        r = self.ficha()
        self.assertEqual(r.context['router'], self.router)
        fila = next(c for c in r.context['campos'] if c['etiqueta'] == 'Router')
        anterior = r.context['campos'][r.context['campos'].index(fila) - 1]
        self.assertEqual(anterior['campo'], 'puerta_enlace')            # junto a la puerta de enlace
        self.assertIn(self.router.get_absolute_url(), str(fila['valor']))
        self.assertContains(r, f'<a href="{self.router.get_absolute_url()}">fw-pruebas</a>', count=2)
        # y la del VRF, en un segmento del VRF
        con_vrf()
        del_vrf = Segmento.objects.create(red=red('10.20.0.0/23'), vrf=self.d.vrf, puerta_enlace=inet('10.20.0.1/23'))
        self.assertEqual(del_vrf.router(), self.d.esxi)

    def test_sin_ip_o_sin_maquina(self):
        self.assertIsNone(self.segmento.router())
        r = self.ficha()
        self.assertIsNone(r.context['router'])
        fila = next(c for c in r.context['campos'] if c['etiqueta'] == 'Router')
        self.assertTrue(fila['vacio'])
        self.assertContains(r, 'La IP de la puerta de enlace no está registrada o no tiene máquina')
        DireccionIP.objects.create(direccion=inet('10.20.0.1/23'))
        self.assertIsNone(self.segmento.router())

    def test_sin_puerta_de_enlace(self):
        DireccionIP.objects.create(direccion=inet('10.20.0.1/23'), maquina=self.router)
        self.segmento.puerta_enlace = None
        self.segmento.save()
        self.assertIsNone(self.segmento.router())
        self.assertNotContains(self.ficha(), 'fw-pruebas')


# dos tarjetas: la principal (la de la ruta por defecto) y otra en 192.168.50.0/24
PRINCIPAL = ('ens18', '10.20.0.20', red('10.20.0.0/23'), '020000000020')
OTRA = ('ens19', '192.168.50.2', red('192.168.50.0/24'), '020000000002')
IP_ADDR = ('1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever\n'
           '2: ens18    inet 10.20.0.20/23 brd 10.20.1.255 scope global ens18\\       valid_lft forever\n'
           '3: ens19    inet 192.168.50.2/24 brd 192.168.50.255 scope global ens19\\       valid_lft forever\n')
MACS = {'ens18': '02:00:00:00:00:20\n', 'ens19': '02:00:00:00:00:02\n'}


@contextmanager
def servidor_con(ruta='default via 10.20.0.1 dev ens18 proto static\n'):
    """El servidor con las dos tarjetas (lo que contestan `ip` y /sys/class/net)."""
    def run(orden, **kwargs):
        if 'route' in orden:
            return subprocess.CompletedProcess(orden, 0, ruta, '')
        if 'dev' in orden:
            linea = next(x for x in IP_ADDR.splitlines() if f' {orden[-1]} ' in x)
            return subprocess.CompletedProcess(orden, 0, linea + '\n', '')
        return subprocess.CompletedProcess(orden, 0, IP_ADDR, '')

    def abre(ruta, *args, **kwargs):
        return mock.mock_open(read_data=MACS[ruta.split('/')[4]])()

    with mock.patch.object(subprocess, 'run', side_effect=run), mock.patch('builtins.open', side_effect=abre):
        yield


class MetodoDeEscaneo(TestCase):
    def test_las_tarjetas_del_servidor(self):
        with servidor_con():
            self.assertEqual(sondas.interfaces(), [PRINCIPAL, OTRA])
        # la principal es la de la ruta por defecto, aunque salga después
        with servidor_con(ruta='default via 192.168.50.1 dev ens19\n'):
            self.assertEqual(sondas.interfaces(), [OTRA, PRINCIPAL])
        # sin ruta por defecto, la primera
        with servidor_con(ruta=''):
            self.assertEqual(sondas.interfaces(), [PRINCIPAL, OTRA])

    def test_por_que_tarjeta_va_el_arp(self):
        tarjetas = [PRINCIPAL, OTRA]
        self.assertEqual(sondas.tarjeta_de(red('192.168.50.0/24'), tarjetas), OTRA)        # tiene una dirección
        self.assertEqual(sondas.tarjeta_de(red('192.168.50.0/25'), tarjetas), OTRA)
        self.assertEqual(sondas.tarjeta_de(red('10.20.1.0/24'), tarjetas), PRINCIPAL)      # su red lo toca
        self.assertEqual(sondas.tarjeta_de(red('172.16.9.0/24'), tarjetas), PRINCIPAL)     # ninguna: la principal
        self.assertEqual(sondas.tarjeta_de(red('172.16.9.0/24'), [OTRA, PRINCIPAL]), OTRA)

    def pasada(self, arp):
        """Una pasada con las dos tarjetas: arp = {red: [(ip, MAC limpia, fabricante)]}. Devuelve (pasada, llamadas
        al ARP como (red, tarjeta, IP de origen), llamadas a puertos())."""
        llamadas_arp, llamadas_puertos = [], []

        def barre(cidr, interfaz, ip_origen):
            llamadas_arp.append((cidr, interfaz, ip_origen))
            return arp.get(cidr, [])

        def prueba_puertos(objetivos):
            llamadas_puertos.append(objetivos)
            return {}

        with mock.patch.object(sondas, 'interfaces', return_value=[PRINCIPAL, OTRA]), \
                mock.patch.object(sondas, 'arp', side_effect=barre), \
                mock.patch.object(sondas, 'ping', return_value=set()), \
                mock.patch.object(sondas, 'puertos', side_effect=prueba_puertos):
            p = Pasada(salida=lambda *_: None).ejecuta()
        return p, llamadas_arp, llamadas_puertos

    def test_una_pasada_con_dos_tarjetas(self):
        principal = Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        otra = Segmento.objects.create(red=red('192.168.50.0/24'), escanear=True)
        lejos = Segmento.objects.create(red=red('172.16.9.0/24'), escanear=True)
        escaner.equipo('inventario', '02:00:00:00:00:20', '10.20.0.20/23')
        escaner.equipo('inventario-2', '02:00:00:00:00:02', '192.168.50.2/24')
        # una registrada que no contesta al ARP en la red de la segunda tarjeta: no se prueba con ping ni puertos
        callada = escaner.equipo('impresora', '02:00:00:00:50:09', '192.168.50.9/24')
        _, llamadas, puertos = self.pasada({'10.20.0.0/23': [('10.20.0.50', '020000000050', '')],
                                            '192.168.50.0/24': [('192.168.50.5', '020000000505', '')]})
        self.assertEqual(sorted(llamadas), [('10.20.0.0/23', 'ens18', '10.20.0.20'),
                                            ('172.16.9.0/24', 'ens18', '10.20.0.20'),
                                            ('192.168.50.0/24', 'ens19', '192.168.50.2')])
        metodos = dict(EstadoSegmento.objects.values_list('segmento__red', 'metodo'))
        self.assertEqual(metodos, {principal.red: 'arp', otra.red: 'arp', lejos.red: 'ping'})
        self.assertEqual(Segmento.objects.get(pk=otra.pk).metodo_escaneo, 'ARP y ping')
        self.assertEqual(Segmento.objects.get(pk=lejos.pk).metodo_escaneo, 'Ping y puertos')
        # el propio servidor, por sus dos tarjetas, y lo que contestó
        vistas = dict(DireccionIP.objects.filter(ultima_respuesta__isnull=False)
                      .values_list('direccion', 'visto_por'))
        self.assertIn(inet('192.168.50.2/24'), vistas)
        self.assertIn(inet('10.20.0.20/23'), vistas)
        self.assertNotIn(str(callada.direccion.ip), {ip for objetivos in puertos for ip in objetivos})

    def test_la_escucha_oye_todas_las_tarjetas(self):
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        Segmento.objects.create(red=red('192.168.50.0/24'), escanear=True)
        tramas = [
            (escaner.trama(1, '020000000505', '192.168.50.5', '192.168.50.1'), ('ens19', 0, 0)),   # se apunta
            (escaner.trama(1, '020000000050', '10.20.0.50', '10.20.0.1'), ('ens18', 0, 0)),        # se apunta
            (escaner.trama(1, '020000000051', '10.20.0.51', '10.20.0.1'), ('docker0', 0, 0)),      # otra tarjeta
            (escaner.trama(1, '020000000002', '192.168.50.2', '192.168.50.1'), ('ens19', 0, 0)),   # el servidor
            (escaner.trama(2, '020000000506', '192.168.50.6', '192.168.50.2'), ('ens19', 0, 0)),   # su barrido
            (escaner.trama(1, '020000000507', '192.168.50.7', '192.168.50.1'),
             ('ens19', 0, socket.PACKET_OUTGOING)),                                                  # sale de él
        ]

        class Enchufe:
            def __init__(self, *args):
                self.atado = None

            def bind(self, direccion):
                self.atado = direccion

            def settimeout(self, segundos):
                pass

            def recvfrom(self, _):
                if not tramas:
                    escucha.parar = True
                    raise socket.timeout
                return tramas.pop(0)

        salida = []
        with mock.patch('escaner.escucha.close_old_connections'), \
                mock.patch.object(sondas, 'interfaces', return_value=[PRINCIPAL, OTRA]):
            escucha = Escucha(salida=salida.append)
        enchufe = Enchufe()
        with mock.patch('escaner.escucha.close_old_connections'), mock.patch('escaner.escucha.signal.signal'), \
                mock.patch('escaner.escucha.socket.socket', return_value=enchufe), \
                mock.patch.object(Escucha, '_vuelca'):
            escucha.ejecuta()
        self.assertIsNone(enchufe.atado)            # sin atarse a una: todas
        self.assertIn('Escuchando ARP en ens18, ens19', salida)
        self.assertEqual(set(escucha.pendientes), {('192.168.50.5', '020000000505', USO),
                                                   ('10.20.0.50', '020000000050', USO)})


class Exportar(TestCase):
    """Contenedor, Ocupación (%) y Método de escaneo solo salen al exportar (SOLO_EXPORTACION): para_exportar los
    calcula para todos a la vez."""

    @classmethod
    def setUpTestData(cls):
        cls.contenedor = Segmento.objects.create(red=red('10.30.0.0/16'), escanear=True)
        cls.escaneado = Segmento.objects.create(red=red('10.30.1.0/28'), escanear=True)
        EstadoSegmento.objects.create(segmento=cls.escaneado, metodo='arp')
        cls.otro = Segmento.objects.create(red=red('10.30.2.0/29'))
        DireccionIP.objects.create(direccion=inet('10.30.1.10/28'))
        DireccionIP.objects.create(direccion=inet('10.30.2.3/29'), estado='reservada')

    def leidos(self, objetos):
        return [(s.red, s.es_contenedor, s.ocupacion_pct, s.metodo_escaneo) for s in objetos]

    def test_las_columnas(self):
        self.assertEqual([t for t, _ in Segmento.SOLO_EXPORTACION], ['Contenedor', 'Ocupación (%)', 'Método de escaneo'])
        # 1 de las 14 direcciones utilizables de la /28 y 1 de las 6 de la /29; el contenedor, sin ocupación
        esperado = [(red('10.30.0.0/16'), True, None, 'Sus subsegmentos'),
                    (red('10.30.1.0/28'), False, 7, 'ARP y ping'),
                    (red('10.30.2.0/29'), False, 17, 'Sin escanear')]
        self.assertEqual([ocupacion.resumen(s)['pct_ocupado'] for s in (self.escaneado, self.otro)], [7, 17])
        todos = Segmento.objects.filter(red__dentro_de=red('10.30.0.0/16')).order_by('red')
        self.assertEqual(self.leidos(Segmento.para_exportar(todos)), esperado)
        # lo mismo fila a fila (sin para_exportar, o con iterator())
        self.assertEqual(self.leidos(todos), esperado)
        self.assertEqual(self.leidos(Segmento.para_exportar(todos).iterator()), esperado)

    def test_sin_una_consulta_por_fila(self):
        def consultas():
            objetos = Segmento.para_exportar(Segmento.objects.all()).select_related('vrf', 'sede')
            with CaptureQueriesContext(connection) as c:
                self.leidos(objetos)
            return len(c)

        pocas = consultas()
        for n in range(3, 23):
            Segmento.objects.create(red=red(f'10.31.{n}.0/24'), escanear=n % 2 == 0)
        self.assertEqual(consultas(), pocas)
        self.assertLessEqual(pocas, 4)          # los segmentos, los contenedores, sus IPs y sus rangos
