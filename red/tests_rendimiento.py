"""
Rendimiento de la red: las listas de segmentos (con su ocupación), rangos, IPs y puertos, Inicio, la página del
escáner y la ficha de un segmento hacen las mismas consultas con N filas que con 3N. Y lo que se calcula de una vez
para todas las filas (ocupacion.resumenes, de_rangos, marca_contenedores, metodo_escaneo) da lo mismo que fila a fila.
"""
from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from escaner.models import Aviso, Avistamiento, EstadoSegmento
from nucleo.pruebas import ConsultasFijas, PruebaWeb, inet, red

from . import general, ocupacion
from .models import DireccionIP, PuertoAbierto, Rango, Segmento


def crea_segmentos(desde, cuantas):
    """Segmentos 10.30.<i>.0/24 con IPs en varios estados, una dentro de su DHCP, un rango DHCP con algo visto por
    el escáner y un puerto abierto."""
    ahora = timezone.now()
    for i in range(desde, desde + cuantas):
        s = Segmento.objects.create(red=red(f'10.30.{i}.0/24'), descripcion=f'Planta {i}', escanear=i % 2 == 0)
        if i % 3 == 0:
            EstadoSegmento.objects.create(segmento=s, metodo='arp', ultimo_ok=ahora)
        Rango.objects.create(inicio=inet(f'10.30.{i}.200/24'), fin=inet(f'10.30.{i}.250/24'), uso='dhcp')
        for n, estado in ((10, 'asignada'), (11, 'revisar'), (12, 'candidata'), (210, 'dhcp')):
            ip = DireccionIP.objects.create(direccion=inet(f'10.30.{i}.{n}/24'), estado=estado)
        PuertoAbierto.objects.create(ip=ip, puerto=443)
        Avistamiento.objects.create(ip=f'10.30.{i}.220', metodo='ARP', desde=ahora - timedelta(hours=1), hasta=ahora)


class Paginas(ConsultasFijas):
    def test_listas(self):
        self.no_crecen([reverse('red:segmento_lista'), reverse('red:segmento_lista') + '?escanear=true',
                        reverse('red:rango_lista'), reverse('red:rango_lista') + '?uso=dhcp&sort=-rango',
                        reverse('red:direccionip_lista'), reverse('red:direccionip_lista') + '?estado=revisar',
                        reverse('red:puertoabierto_lista'), reverse('red:puertoabierto_lista') + '?sort=ip'],
                       crea_segmentos)

    def test_inicio_y_escaner(self):
        self.no_crecen([reverse('inicio'), reverse('escaner:escaner'), reverse('escaner:conflictos')], crea_segmentos)

    def test_exportar(self):
        self.no_crecen([reverse(f'red:{lista}_exportar') + '?formato=csv'
                        for lista in ('segmento', 'rango', 'direccionip', 'puertoabierto')], crea_segmentos)

    def test_ficha_de_un_segmento_con_muchas_ips(self):
        s = Segmento.objects.create(red=red('10.40.0.0/22'), escanear=True)
        Rango.objects.create(inicio=inet('10.40.3.100/22'), fin=inet('10.40.3.200/22'), uso='dhcp')

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                DireccionIP.objects.create(direccion=inet(f'10.40.{i // 200}.{1 + i % 200}/22'),
                                           estado=('asignada', 'candidata', 'reservada')[i % 3],
                                           reserva_mac=f'02:00:00:00:01:{i:02x}' if i % 2 else None,
                                           maquina=self.d.pc if i % 4 == 0 else None)
        urls = [s.get_absolute_url(), reverse('red:segmento_ocupacion', args=[s.pk]),
                reverse('escaner:segmento_conflictos', args=[s.pk]), reverse('escaner:segmento_avisos', args=[s.pk])]
        self.no_crecen(urls, crea, n=20)


class DeUnaVez(ConsultasFijas):
    """Lo que las listas calculan para todas sus filas a la vez es lo mismo que calcula cada modelo por su cuenta."""

    def setUp(self):
        super().setUp()
        crea_segmentos(0, 6)
        Segmento.objects.create(red=red('10.30.0.0/16'), descripcion='Contenedor de las plantas', escanear=True)

    def test_ocupacion_de_varios_segmentos(self):
        segmentos = list(Segmento.objects.all())
        resumenes = ocupacion.resumenes(segmentos)
        for s in segmentos:
            with self.subTest(segmento=str(s.red)):
                self.assertEqual(resumenes[s.pk], ocupacion.resumen(s))
        planta = Segmento.objects.get(red='10.30.0.0/24')
        self.assertEqual(resumenes[planta.pk]['cuenta']['dhcp'], 51)       # el rango DHCP entero, registrada o no

    def test_ocupacion_de_muchos_segmentos(self):
        # con muchos segmentos (Inicio pasa todos) lee todas las IPs y todos los rangos, sin condición, y los reparte
        # en Python; con pocos, se los pide a la base de datos. Tiene que salir lo mismo, VRF a VRF y en IPv6
        en_vrf = Segmento.objects.create(red=self.d.segmento.red, vrf=self.d.vrf)        # su 10.20.0.171, reservada
        v6 = Segmento.objects.create(red=red('2001:db8:10::/64'))
        DireccionIP.objects.create(direccion=inet('2001:db8:10::5/64'), estado='asignada')
        DireccionIP.objects.create(direccion=inet('172.31.0.5/24'), estado='asignada')       # fuera de todos
        segmentos = list(Segmento.objects.all())
        pocos = ocupacion.resumenes(segmentos)
        with mock.patch.object(ocupacion, 'MUCHOS_SEGMENTOS', 1), CaptureQueriesContext(connection) as consultas:
            muchos = ocupacion.resumenes(segmentos)
        self.assertFalse([q['sql'] for q in consultas.captured_queries if 'WHERE' in q['sql']])
        self.assertEqual(muchos, pocos)
        for s in segmentos:
            with self.subTest(segmento=str(s.red)):
                self.assertEqual(pocos[s.pk], ocupacion.resumen(s))
        self.assertEqual(dict(pocos[en_vrf.pk]['cuenta']), {'reservada': 1, 'dhcp': 0, 'libre': 509})
        self.assertEqual(pocos[v6.pk]['cuenta']['asignada'], 1)

    def test_contenedores_y_metodo_de_escaneo(self):
        segmentos = ocupacion.marca_contenedores(list(Segmento.objects.select_related('estado_escaner')))
        for s in segmentos:
            fresco = Segmento.objects.get(pk=s.pk)
            with self.subTest(segmento=str(s.red)):
                self.assertEqual(s.es_contenedor, fresco.es_contenedor)
                self.assertEqual(ocupacion.metodo_escaneo(s), fresco.metodo_escaneo)
        self.assertEqual({ocupacion.metodo_escaneo(s) for s in segmentos},
                         {'Sin escanear', 'Sus subsegmentos', 'ARP y ping', 'Pendiente de la primera pasada'})

    def test_segmento_y_ocupacion_de_varios_rangos(self):
        # uno en otro VRF (sin segmento en él) y uno con una IP registrada dentro
        Rango.objects.create(inicio=inet('10.30.0.200/24'), fin=inet('10.30.0.210/24'), uso='reservado', vrf=self.d.vrf)
        DireccionIP.objects.create(direccion=inet('10.30.1.201/24'), estado='asignada')
        rangos = list(Rango.objects.all())
        calculados = ocupacion.de_rangos(rangos)
        for r in rangos:
            with self.subTest(rango=str(r)):
                self.assertEqual(calculados[r.pk], (r.segmento(), r.ocupacion()))
        self.assertTrue(any(pct for _, pct in calculados.values()))
        self.assertTrue(any(s is None for s, _ in calculados.values()))


class PestanaGeneral(PruebaWeb):
    """La pestaña General de un segmento, ahora que del histórico del escáner solo lee lo de sus IPs y sus MACs, sigue
    viendo lo mismo (que no lee lo de otras redes lo comprueba escaner/tests_rendimiento.py)."""

    def test_lo_que_ha_visto_el_escaner(self):
        d, ahora = self.d, timezone.now()

        def visto(ip, mac=None, hace=timedelta(minutes=5)):
            Avistamiento.objects.create(ip=ip, mac=mac, metodo='ARP', desde=ahora - hace, hasta=ahora - hace)
        visto('192.168.50.7', '02:aa:bb:cc:dd:99')         # el equipo de la reserva de la candidata, en otra red
        visto('10.20.1.250')                               # dentro del DHCP dinámico
        visto('10.20.0.50')                                # fuera del DHCP: no cuenta como en uso
        visto('10.20.1.251', hace=timedelta(hours=2))      # en el DHCP, pero hace rato
        d.ip_pc.reserva_mac = '02:aa:bb:cc:dd:77'          # reservada para otra MAC, la usa el propio PC
        d.ip_pc.save()
        Aviso.objects.create(tipo='E', red=d.segmento.red, texto='Escáner sin visibilidad')
        Aviso.objects.create(tipo='B', ip='192.168.50.9', texto='De otro segmento')
        Aviso.objects.create(tipo='B', ip='10.20.1.99', texto='Ya revisado', revisado=ahora)

        g = general.segmento(d.segmento)
        self.assertEqual([(c['ip'], c['grupo']) for c in g['candidatas']], [(d.ip_candidata, 1)])
        self.assertIn('192.168.50.7', g['candidatas'][0]['motivo'])
        self.assertEqual([r['ip'] for r in g['reservas_nunca']], [d.ip_pc])     # la de la candidata ya se ha visto
        self.assertEqual([(r['ip'], r['quien']) for r in g['reservas_otra']], [(d.ip_pc, 'OFICINAPC042')])
        self.assertEqual([x['en_uso'] for x in g['dinamicos']], [1])
        self.assertEqual({a.texto for a in g['avisos']},
                         {'Escáner sin visibilidad', 'Responde 10.20.0.200 y no estaba registrada.'})
        self.assertEqual(g['resumen'], ocupacion.resumen(d.segmento))
