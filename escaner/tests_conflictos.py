"""
Pruebas de una IP en «Conflicto de IP» que el escáner no apuntó (sin su IPEnConflicto): la trae el Excel entero de
otra instalación (importa_global la deja tal cual y el Excel no lleva lo del escáner). En la primera pasada buena de
su segmento sin ningún conflicto real en ella pasa a Revisar, con su apunte en el historial; con un conflicto real se
queda hasta que deja de verse; fuera de los segmentos que recorre el escáner, o en una máquina excluida del
descubrimiento, no cambia. Con la red simulada y MACs inventadas, 02:...
"""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from maquinas.models import Maquina
from nucleo.pruebas import red
from red.models import DireccionIP, Segmento

from .escucha import USO
from .models import Avistamiento, ConflictoRevisado, IPEnConflicto
from .tests import equipo, estado, pasada, servidor
from .tests_mac import motivos

RED = '10.20.0.0/23'
TEXTO = ('Estaba en «Conflicto de IP» sin que lo apuntara el escáner (por ejemplo, venía así de otra '
         'instalación) y no ve ningún conflicto en ella: revisar.')


class ConflictoQueNoApuntoElEscaner(TestCase):
    @classmethod
    def setUpTestData(cls):
        Segmento.objects.create(red=red(RED), escanear=True)
        Segmento.objects.create(red=red('10.40.0.0/24'))                    # no se escanea
        servidor()
        cls.ip = equipo('pc-c1', '02:00:00:00:00:c1', '10.20.0.71/23', estado='conflicto')
        cls.sin_escanear = DireccionIP.objects.create(direccion='10.40.0.9/24', estado='conflicto')
        cls.excluida = equipo('pc-c2', '02:00:00:00:00:c2', '10.20.0.72/23', estado='conflicto')
        Maquina.objects.filter(pk=cls.excluida.maquina_id).update(excluir_descubrimiento=True)

    def test_sin_conflicto_real_pasa_a_revisar(self):
        pasada(arp={RED: [('10.20.0.71', '0200000000C1', '')]})
        self.assertEqual(estado(self.ip), 'revisar')
        self.assertEqual(motivos(self.ip), [f'Conflicto de IP → Revisar. {TEXTO}'])
        self.assertFalse(IPEnConflicto.objects.exists())
        # fuera de lo que recorre el escáner, o de una máquina excluida, no cambia
        self.assertEqual((estado(self.sin_escanear), estado(self.excluida)), ('conflicto', 'conflicto'))

    def test_aunque_no_responda(self):
        pasada(arp={RED: []})
        self.assertEqual(estado(self.ip), 'revisar')

    def test_con_la_pasada_descartada_no_cambia(self):
        pasada(arp={RED: RuntimeError('sin red')})
        self.assertEqual(estado(self.ip), 'conflicto')

    def test_con_un_conflicto_real_se_queda_hasta_que_deja_de_verse(self):
        ahora = timezone.now()
        Avistamiento.objects.create(ip='10.20.0.71', mac='02:00:00:00:00:c1', metodo='ARP',
                                    desde=ahora - timedelta(hours=3), hasta=ahora - timedelta(minutes=1))
        Avistamiento.objects.create(ip='10.20.0.71', mac='02:00:00:00:00:e1', fuente='escucha', metodo=USO,
                                    desde=ahora - timedelta(hours=1), hasta=ahora - timedelta(minutes=30))
        pasada(arp={RED: [('10.20.0.71', '0200000000C1', '')]})
        self.assertEqual(estado(self.ip), 'conflicto')
        ConflictoRevisado.objects.create(ip='10.20.0.71', macs='0200000000C1,0200000000E1')
        pasada(arp={RED: [('10.20.0.71', '0200000000C1', '')]})
        self.assertEqual(estado(self.ip), 'revisar')

    def test_la_que_apunto_el_escaner_vuelve_a_su_estado_anterior(self):
        IPEnConflicto.objects.create(ip='10.20.0.71', estado_anterior='asignada', motivo='Dos MACs a la vez')
        pasada(arp={RED: [('10.20.0.71', '0200000000C1', '')]})
        self.assertEqual(estado(self.ip), 'asignada')
