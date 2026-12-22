"""
Pruebas del escáner con las MACs de las máquinas, con la red simulada:
- una IP sin registrar que responde con la MAC de una sola máquina se da de alta Asignada y enlazada a ella, con su
  apunte en el historial y el aviso A; una en Revisar sin máquina se enlaza y pasa a Asignada, sin aviso. Con MACs de
  varias máquinas, una que no es de ninguna, la máquina excluida del descubrimiento o una IP del DHCP, en Revisar y
  sin máquina;
- la MAC de otra máquina en una IP asignada: solo el aviso A, sin cambiar la IP;
- la tarjeta «Avisos del escáner» de la ficha de la máquina: por sus IPs y por sus MACs, sin consultas que crezcan;
- lo que decide escaner/altas.py, que también usará el descubrimiento.
MACs inventadas, 02:...
"""
from datetime import timedelta
from unittest import mock

import pghistory
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone

from maquinas.models import MAC, Maquina
from nucleo.historial import modelo_eventos
from nucleo.pruebas import ConsultasFijas, PruebaWeb, inet, red
from red.models import VRF, DireccionIP, Rango, Segmento

from . import altas
from .models import Aviso, EstadoSegmento
from .motor import Pasada
from .tests import equipo, eventos_de, pasada, servidor

RED = '10.20.0.0/23'
TARJETA = 'Los sin revisar de sus IPs y de sus MACs'     # el pie de la tarjeta de la ficha de la máquina


def ip_de(direccion):
    return DireccionIP.objects.filter(direccion__host_es=direccion).select_related('maquina').first()


def motivos(ip):
    """Los motivos del historial de una IP firmados por el escáner, del más antiguo al más reciente."""
    return [e.pgh_context.metadata['motivo'] for e in modelo_eventos(DireccionIP).objects.filter(
        pgh_obj_id=ip.pk, pgh_context__metadata__usuario='Escáner').select_related('pgh_context').order_by('pgh_id')]


class ConLasMacs(TestCase):
    """pc-a (con su IP 10.20.0.50), pc-b (sin IP) y electro (excluida del descubrimiento), cada una con su MAC."""

    @classmethod
    def setUpTestData(cls):
        cls.seg = Segmento.objects.create(red=red(RED), escanear=True)
        # cobertura de un día: ninguna IP callada pasa a Candidata a liberar (no estorba en estas pruebas)
        EstadoSegmento.objects.create(segmento=cls.seg, metodo='arp', ultimo_ok=timezone.now() - timedelta(minutes=5),
                                      cobertura_desde=timezone.now() - timedelta(days=1))
        Rango.objects.create(inicio=inet('10.20.1.241/23'), fin=inet('10.20.1.254/23'), uso='dhcp')
        servidor()
        cls.ip_a = equipo('pc-a', '02:00:00:00:00:50', '10.20.0.50/23')
        cls.b = Maquina.objects.create(nombre='pc-b')
        MAC.objects.create(direccion='02:00:00:00:00:51', maquina=cls.b)
        cls.excluida = Maquina.objects.create(nombre='electro', excluir_descubrimiento=True)
        MAC.objects.create(direccion='02:00:00:00:00:52', maquina=cls.excluida)
        MAC.objects.create(direccion='02:00:00:00:00:53')              # una MAC suelta, sin máquina

    def responden(self, *filas):
        """Una pasada en la que responden por ARP (IP, MAC limpia), además del servidor."""
        return pasada(arp={RED: [(ip, mac, 'Fabricante Pruebas') for ip, mac in filas]})


class AltaEnlazada(ConLasMacs):
    """Una IP sin registrar con la MAC de una sola máquina."""

    def test_se_da_de_alta_asignada_y_enlazada(self):
        self.responden(('10.20.0.61', '020000000051'))
        ip = ip_de('10.20.0.61')
        self.assertEqual((ip.estado, ip.maquina, ip.mac_vista, str(ip.direccion)),
                         ('asignada', self.b, '02:00:00:00:00:51', '10.20.0.61/23'))
        self.assertEqual(ip.descripcion, 'Detectada por el escáner · Fabricante Pruebas')
        self.assertEqual(motivos(ip), ['Alta automática en Asignada: respondió (ARP) y no estaba registrada. Enlazada a '
                                       'pc-b por su MAC 02:00:00:00:00:51 (Fabricante Pruebas).'])
        aviso = Aviso.objects.get(ip='10.20.0.61')
        self.assertEqual((aviso.tipo, aviso.mac), ('A', '02:00:00:00:00:51'))
        self.assertEqual(aviso.texto, 'La MAC 02:00:00:00:00:51 de pc-b aparece en 10.20.0.61, que no estaba '
                                      'registrada. Dada de alta en Asignada, en pc-b.')

    def test_otra_ip_de_una_maquina_que_ya_tiene_una(self):
        self.responden(('10.20.0.50', '020000000050'), ('10.20.0.62', '020000000050'))
        self.assertEqual(ip_de('10.20.0.62').maquina, self.ip_a.maquina)
        self.assertEqual(DireccionIP.objects.get(pk=self.ip_a.pk).estado, 'asignada')

    def test_macs_de_varias_maquinas_como_antes(self):
        pasada(arp={RED: [('10.20.0.63', '020000000050', ''), ('10.20.0.63', '020000000051', '')]})
        ip = ip_de('10.20.0.63')
        self.assertEqual((ip.estado, ip.maquina), ('revisar', None))
        self.assertIn('Dada de alta en Revisar', Aviso.objects.get(ip='10.20.0.63', tipo='A').texto)

    def test_una_mac_de_una_maquina_y_otra_que_no_es_de_ninguna(self):
        pasada(arp={RED: [('10.20.0.64', '020000000051', ''), ('10.20.0.64', '020000000064', '')]})
        self.assertEqual((ip_de('10.20.0.64').estado, ip_de('10.20.0.64').maquina), ('revisar', None))

    def test_maquina_excluida_como_antes(self):
        self.responden(('10.20.0.65', '020000000052'))
        ip = ip_de('10.20.0.65')
        self.assertEqual((ip.estado, ip.maquina), ('revisar', None))
        self.assertEqual(motivos(ip), ['Alta automática en Revisar: respondió (ARP) con la MAC 02:00:00:00:00:52 '
                                       '(Fabricante Pruebas) y no estaba registrada. Esa MAC es de electro: puede ser '
                                       'otra IP del mismo equipo.'])
        self.assertIn('Dada de alta en Revisar', Aviso.objects.get(ip='10.20.0.65', tipo='A').texto)

    def test_mac_suelta_como_antes(self):
        self.responden(('10.20.0.66', '020000000053'))
        self.assertEqual((ip_de('10.20.0.66').estado, ip_de('10.20.0.66').maquina), ('revisar', None))
        self.assertEqual(Aviso.objects.get(ip='10.20.0.66').tipo, 'B')

    def test_ip_del_dhcp_no_se_da_de_alta(self):
        p = self.responden(('10.20.1.245', '020000000051'))
        self.assertIsNone(ip_de('10.20.1.245'))
        self.assertFalse(Aviso.objects.filter(ip='10.20.1.245').exists())
        self.assertEqual(p.cuenta['IPs vivas en el rango DHCP (solo histórico)'], 1)

    def test_direccion_de_red_y_de_difusion(self):
        self.responden(('10.20.0.0', '020000000051'), ('10.20.1.255', '020000000051'))
        self.assertIsNone(ip_de('10.20.0.0'))
        self.assertIsNone(ip_de('10.20.1.255'))

    def test_la_cuenta_del_resultado(self):
        p = self.responden(('10.20.0.61', '020000000051'), ('10.20.0.66', '020000000053'))
        self.assertEqual((p.cuenta['Altas en Asignada (enlazadas por la MAC)'], p.cuenta['Altas en Revisar']), (1, 1))


class RevisarQueSeEnlaza(ConLasMacs):
    """Una IP en Revisar sin máquina con la MAC de una sola máquina."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.revisar = DireccionIP.objects.create(direccion=inet('10.20.0.70/23'), estado='revisar',
                                                 descripcion='Detectada por el escáner')

    def test_pasa_a_asignada_en_su_maquina_sin_aviso(self):
        p = self.responden(('10.20.0.70', '020000000051'))
        ip = DireccionIP.objects.get(pk=self.revisar.pk)
        self.assertEqual((ip.estado, ip.maquina, ip.mac_vista), ('asignada', self.b, '02:00:00:00:00:51'))
        self.assertEqual(motivos(ip), ['Revisar → Asignada. Enlazada a pc-b por su MAC 02:00:00:00:00:51.'])
        self.assertFalse(Aviso.objects.filter(ip='10.20.0.70').exists())       # el aviso, solo en la IP nueva
        self.assertEqual(p.cuenta['IPs enlazadas a su máquina por la MAC'], 1)
        # la siguiente pasada ya no cambia nada
        p = self.responden(('10.20.0.70', '020000000051'))
        self.assertEqual((len(p.cambios), len(p.avisos)), (0, 0))

    def test_macs_de_varias_maquinas(self):
        pasada(arp={RED: [('10.20.0.70', '020000000050', ''), ('10.20.0.70', '020000000051', '')]})
        ip = DireccionIP.objects.get(pk=self.revisar.pk)
        self.assertEqual((ip.estado, ip.maquina), ('revisar', None))

    def test_maquina_excluida(self):
        self.responden(('10.20.0.70', '020000000052'))
        ip = DireccionIP.objects.get(pk=self.revisar.pk)
        self.assertEqual((ip.estado, ip.maquina), ('revisar', None))

    def test_en_revisar_con_maquina_no_se_toca(self):
        DireccionIP.objects.filter(pk=self.revisar.pk).update(maquina=self.ip_a.maquina)
        p = self.responden(('10.20.0.70', '020000000051'))
        ip = DireccionIP.objects.get(pk=self.revisar.pk)
        self.assertEqual((ip.estado, ip.maquina), ('revisar', self.ip_a.maquina))
        self.assertEqual(p.cambios, [])

    def test_simular_no_la_enlaza(self):
        p = pasada(simular=True, arp={RED: [('10.20.0.70', '020000000051', '')]})
        self.assertEqual(len(p.cambios), 1)
        ip = DireccionIP.objects.get(pk=self.revisar.pk)
        self.assertEqual((ip.estado, ip.maquina), ('revisar', None))


class MacDeOtraMaquina(ConLasMacs):
    """«Ya resueltas» y el aviso A: en la IP asignada de pc-a responde solo la MAC de pc-b."""

    def test_solo_el_aviso_sin_cambiar_la_ip(self):
        p = self.responden(('10.20.0.50', '020000000051'))
        ip = DireccionIP.objects.get(pk=self.ip_a.pk)
        self.assertEqual((ip.estado, ip.maquina, ip.mac_vista), ('asignada', self.ip_a.maquina, '02:00:00:00:00:51'))
        self.assertEqual(p.cambios, [])
        aviso = Aviso.objects.get(ip='10.20.0.50')
        self.assertEqual((aviso.tipo, aviso.mac), ('A', '02:00:00:00:00:51'))
        self.assertEqual(aviso.texto, 'La MAC 02:00:00:00:00:51 de pc-b responde en 10.20.0.50, que es de pc-a. '
                                      'No se cambia nada: mira cuál de las dos tiene la IP mal puesta.')
        # no se repite en la pasada siguiente
        self.assertEqual(len(self.responden(('10.20.0.50', '020000000051')).avisos), 0)

    def test_tambien_la_de_una_maquina_excluida(self):
        self.responden(('10.20.0.50', '020000000052'))
        self.assertEqual(DireccionIP.objects.get(pk=self.ip_a.pk).estado, 'asignada')
        self.assertEqual(Aviso.objects.get(ip='10.20.0.50').tipo, 'A')

    def test_una_mac_que_no_es_de_ninguna_como_antes(self):
        self.responden(('10.20.0.50', '020000000053'))
        self.assertEqual(DireccionIP.objects.get(pk=self.ip_a.pk).estado, 'revisar')
        self.assertEqual(Aviso.objects.get(ip='10.20.0.50').tipo, 'D')

    def test_macs_de_dos_maquinas_que_no_son_la_suya_como_antes(self):
        pasada(arp={RED: [('10.20.0.50', '020000000051', ''), ('10.20.0.50', '020000000052', '')]})
        self.assertEqual(DireccionIP.objects.get(pk=self.ip_a.pk).estado, 'revisar')
        self.assertEqual(Aviso.objects.get(ip='10.20.0.50').tipo, 'D')


class SinPisarLoQueSeCambiaAMano(ConLasMacs):
    """La máquina de una IP solo la escribe el escáner cuando la enlaza: un cambio de estado no pisa la máquina que
    alguien ponga a mano mientras dura la pasada."""

    def test_cambio_de_estado_durante_la_pasada(self):
        original = Pasada._guarda

        def guarda(p):
            DireccionIP.objects.filter(pk=self.ip_a.pk).update(maquina=self.b)     # alguien la cambia entretanto
            original(p)
        with mock.patch.object(Pasada, '_guarda', guarda):
            self.responden(('10.20.0.50', '020000000053'))       # una MAC que no es de nadie: pasa a Revisar
        ip = DireccionIP.objects.get(pk=self.ip_a.pk)
        self.assertEqual((ip.estado, ip.maquina), ('revisar', self.b))

    def test_el_estado_que_se_pone_a_mano_durante_la_pasada(self):
        """La pasada lee las IPs al empezar y guarda al final: el estado que alguien pone entretanto (Reservada) no lo
        pisa el que decidió con lo que leyó (Revisar). Se dice con «!!»; la última respuesta sí se apunta."""
        original = Pasada._guarda

        def guarda(p):
            with pghistory.context(usuario='admin'):
                DireccionIP.objects.filter(pk=self.ip_a.pk).update(estado='reservada')
            original(p)
        with mock.patch.object(Pasada, '_guarda', guarda):
            p = self.responden(('10.20.0.50', '020000000053'))       # una MAC que no es de nadie: pasaría a Revisar
        ip = DireccionIP.objects.get(pk=self.ip_a.pk)
        self.assertEqual((ip.estado, ip.mac_vista), ('reservada', '02:00:00:00:00:53'))
        self.assertIsNotNone(ip.ultima_respuesta)
        self.assertIn('  !! 10.20.0.50/23 no pasa a Revisar: durante la pasada ha pasado a Reservada', p.salida)
        self.assertFalse(eventos_de(ip).filter(pgh_context__metadata__usuario='Escáner').exists())


class Decisiones(TestCase):
    """escaner/altas.py, sin pasada (como lo usará el descubrimiento)."""

    @classmethod
    def setUpTestData(cls):
        cls.seg = Segmento.objects.create(red=red('10.30.0.0/24'))
        Rango.objects.create(inicio=inet('10.30.0.200/24'), fin=inet('10.30.0.250/24'), uso='dhcp')
        cls.vrf = VRF.objects.create(nombre='Laboratorio')
        cls.seg_vrf = Segmento.objects.create(red=red('10.30.0.0/24'), vrf=cls.vrf)
        cls.pc = Maquina.objects.create(nombre='pc-c')
        MAC.objects.create(direccion='02:00:00:00:00:c1', maquina=cls.pc)

    def test_se_registra(self):
        self.assertTrue(altas.se_registra('10.30.0.10', self.seg))
        self.assertFalse(altas.se_registra('10.30.0.210', self.seg))             # en el DHCP (de la global)
        self.assertTrue(altas.se_registra('10.30.0.210', self.seg_vrf))          # en la VRF no hay DHCP
        self.assertFalse(altas.se_registra('10.30.0.0', self.seg))
        self.assertFalse(altas.se_registra('10.30.0.255', red('10.30.0.0/24'), dhcp=[]))
        self.assertTrue(altas.se_registra('10.30.0.0', red('10.30.0.0/31'), dhcp=[]))   # en un /31 valen las dos
        self.assertTrue(altas.se_registra('10.30.0.1', red('10.30.0.0/31'), dhcp=[]))

    def test_enlace_por_mac_con_cualquier_forma_de_escribirla(self):
        for mac in ('02:00:00:00:00:C1', '0200.0000.00c1', '0200000000c1', '02-00-00-00-00-c1'):
            with self.subTest(mac=mac):
                enlace = altas.enlace_por_mac([mac])
                self.assertEqual((enlace.id, enlace.nombre, enlace.mac), (self.pc.pk, 'pc-c', '0200000000C1'))
                self.assertEqual(enlace.texto, 'Enlazada a pc-c por su MAC 02:00:00:00:00:C1.')
        self.assertIsNone(altas.enlace_por_mac([]))
        self.assertIsNone(altas.enlace_por_mac(['', 'no es una MAC']))
        self.assertIsNone(altas.enlace_por_mac(['02:00:00:00:00:c9']))

    def test_alta_de_ip(self):
        ahora = timezone.now()
        o, texto = altas.alta_de_ip('10.30.0.20', self.seg, {'02:00:00:00:00:c1': 'Fabricante Pruebas'}, ahora, 'Ping')
        self.assertIsNone(o.pk)                                                   # sin guardar
        self.assertEqual((str(o.direccion), o.estado, o.maquina_id, o.mac_vista, o.ultima_respuesta, o.visto_por),
                         ('10.30.0.20/24', 'asignada', self.pc.pk, '02:00:00:00:00:c1', ahora, 'ping'))
        self.assertIn('Enlazada a pc-c por su MAC 02:00:00:00:00:C1 (Fabricante Pruebas).', texto)
        o, texto = altas.alta_de_ip('10.30.0.21', self.seg_vrf, ['02:00:00:00:00:21'], ahora)
        self.assertEqual((o.estado, o.maquina_id, o.vrf_id, o.visto_por), ('revisar', None, self.vrf.pk, ''))
        self.assertEqual(texto, 'Alta automática en Revisar: respondió con la MAC 02:00:00:00:00:21 y no estaba '
                                'registrada.')
        o.full_clean()
        o.save()

    def test_una_consulta_si_no_se_dan_las_conocidas(self):
        with self.assertNumQueries(1):
            altas.alta_de_ip('10.30.0.22', red('10.30.0.0/24'), ['02:00:00:00:00:c1'], timezone.now())
        with self.assertNumQueries(0):
            altas.alta_de_ip('10.30.0.22', red('10.30.0.0/24'), [], timezone.now())


class FichaDeLaMaquina(PruebaWeb):
    """La tarjeta «Avisos del escáner» con los sin revisar de sus IPs y de sus MACs. El PC de los datos de ejemplo
    tiene la IP 10.20.0.171 y la MAC 02:aa:bb:cc:dd:01; la VM srv-web, la 10.20.0.145 y la 02:aa:bb:cc:dd:02."""

    def ficha(self, maquina, usuario=None):
        if usuario is not None:
            self.client.force_login(usuario)
        return self.abre(maquina.get_absolute_url())

    def test_la_mac_de_otra_maquina_sale_en_las_dos_fichas(self):
        # en la IP del PC responde solo la MAC de la VM
        pasada(arp={RED: [('10.20.0.171', '02AABBCCDD02', ''), ('10.20.0.20', '020000000020', '')]})
        aviso = Aviso.objects.get(tipo='A', ip='10.20.0.171')
        for maquina in (self.d.pc, self.d.vm):
            with self.subTest(maquina=maquina):
                r = self.ficha(maquina)
                self.assertIn(aviso, r.context['avisos_escaner'])
                self.assertContains(r, TARJETA)
                self.assertContains(r, 'responde en 10.20.0.171, que es de OFICINAPC042')

    def test_por_ip_y_por_mac_solo_los_sin_revisar(self):
        por_ip = Aviso.objects.create(tipo='D', ip='10.20.0.171', texto='Otra MAC en la IP del PC.')
        por_mac = Aviso.objects.create(tipo='A', ip='10.20.0.99', mac='02:aa:bb:cc:dd:01', texto='La MAC del PC en otra IP.')
        Aviso.objects.create(tipo='D', ip='10.20.0.171', texto='Ya revisado.', revisado=timezone.now())
        Aviso.objects.create(tipo='B', ip='10.20.0.172', mac='02:aa:bb:cc:dd:72', texto='De otra.')
        self.assertEqual(self.ficha(self.d.pc).context['avisos_escaner'], [por_mac, por_ip])   # el más reciente antes

    def test_las_ips_con_vrf_no_cuentan(self):
        # el escáner solo ve la tabla global: el aviso de la 10.20.0.171 global no es de la de la VRF
        DireccionIP.objects.filter(pk=self.d.ip_vrf.pk).update(maquina=self.d.vm)
        Aviso.objects.create(tipo='D', ip='10.20.0.171', texto='Otra MAC en la IP del PC.')
        r = self.ficha(self.d.vm)
        self.assertEqual(r.context['avisos_escaner'], [])
        self.assertNotContains(r, TARJETA)

    def test_sin_avisos_no_sale_la_tarjeta(self):
        self.assertNotContains(self.ficha(self.d.esxi), TARJETA)

    def test_sin_permiso_para_ver_las_ips_no_sale(self):
        Aviso.objects.create(tipo='D', ip='10.20.0.171', texto='Otra MAC en la IP del PC.')
        usuario = get_user_model().objects.create_user('solo.maquinas', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_maquina', content_type__app_label='maquinas'))
        r = self.ficha(self.d.pc, usuario)
        self.assertNotContains(r, TARJETA)
        self.assertNotIn('avisos_escaner', r.context)

    def test_con_muchos_solo_los_mas_recientes(self):
        from . import fichas
        Aviso.objects.bulk_create([Aviso(tipo='D', ip='10.20.0.171', texto=f'Aviso {n}',
                                         creado=timezone.now() - timedelta(minutes=n)) for n in range(fichas.TOPE_AVISOS + 1)])
        r = self.ficha(self.d.pc)
        self.assertEqual(len(r.context['avisos_escaner']), fichas.TOPE_AVISOS)
        self.assertEqual(r.context['avisos_escaner'][0].texto, 'Aviso 0')
        self.assertContains(r, 'Solo los más recientes')


class FichaSinConsultasQueCrezcan(ConsultasFijas):
    def test_avisos_de_la_maquina(self):
        def crea(desde, hasta):
            for n in range(desde, hasta):
                ip = DireccionIP.objects.create(direccion=inet(f'10.20.0.{30 + n}/23'), maquina=self.d.pc)
                MAC.objects.create(direccion=f'02:00:00:00:0c:{n:02x}', maquina=self.d.pc)
                Aviso.objects.create(tipo='D', ip=str(ip.direccion.ip), texto=f'Otra MAC {n}')
                Aviso.objects.create(tipo='A', ip='10.20.0.99', mac=f'02:00:00:00:0c:{n:02x}', texto=f'MAC {n}')
        self.no_crecen([self.d.pc.get_absolute_url()], crea)
