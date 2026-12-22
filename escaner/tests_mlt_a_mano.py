"""
Lo que dice la guía de switches (Extreme VOSS, «Si el MLT va a otro switch»): los puertos de un MLT que va a otro
switch, creados a mano en Puertos con «Es enlace (a mano)» antes de ponerle el perfil al VOSS. La primera ronda
(manage.py lee_snmp) los encuentra por su nombre (no crea otros) y no les quita la marca: las MACs que se ven por el
MLT van al primero, sin avisos de equipo desconocido (U) y sin ser «Conectada a» de nadie. Sin crearlos antes, la
primera ronda crea los puertos sin la marca y da esos avisos. El switch, su MLT y las MACs (02:) son inventados.
"""
import io
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings

from conexiones.conectada import conectada_a
from conexiones.models import MacVista, PuertoRed
from descubrimiento.models import PerfilAcceso
from maquinas.models import MAC, CategoriaMaquina, Maquina

from .models import Aviso
from .snmp import cliente
from .snmp import lectura as L
from .snmp.cliente import FuenteFija
from .snmp.tests import mac_indice
from .tests_ronda import CLAVE

# una MAC en el 1/3 y dos por el MLT (de lo que hay detrás del otro switch): una, de pc-detras
SUELTA, DEL_PC, SIN_DUENO = '02:40:00:00:00:01', '02:40:00:00:00:04', '02:40:00:00:00:05'
AVISO = 'MLT 1 (ifIndex 6144) no es un puerto del switch: sus 2 MACs van en «1/1»'


def voss():
    """sw-voss: los puertos 1/1, 1/2 y 1/3 (ifIndex 192, 196 y 200), conectados, y el MLT 1 (ifIndex 6144, que no es
    una de sus interfaces) con el 1/1 y el 1/2."""
    d = {L.SYS_NAME: b'sw-voss', L.SYS_OBJECT: '1.3.6.1.4.1.2272.212', L.SYS_DESCR: b'VSP-8608 (6.2.0.2)'}
    for i, nombre in ((192, '1/1'), (196, '1/2'), (200, '1/3')):
        d.update({f'{L.IF_NAME}.{i}': nombre.encode(), f'{L.IF_TYPE}.{i}': 6, f'{L.IF_OPER}.{i}': 1,
                  f'{L.PUERTO_A_IF}.{i}': 0})
    for mac, puerto in ((SUELTA, 200), (DEL_PC, 6144), (SIN_DUENO, 6144)):
        d.update({f'{L.QFDB_PUERTO}.10.{mac_indice(mac)}': puerto, f'{L.QFDB_ESTADO}.10.{mac_indice(mac)}': 3})
    miembros = bytearray(88)
    for i in (192, 196):
        miembros[i // 8] |= 0x80 >> (i % 8)
    d.update({f'{L.RC_MLT_INDICE}.1': 6144, f'{L.RC_MLT_PUERTOS}.1': bytes(miembros)})
    return FuenteFija(d)


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class LosPuertosDelMltCreadosAMano(TestCase):
    @classmethod
    def setUpTestData(cls):
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            cls.perfil = PerfilAcceso(nombre='Switches', tipo='snmp_v2c')
            cls.perfil.pon('comunidad', 'comunidad-de-prueba-1')
            cls.perfil.save()
        cls.sw = Maquina.objects.create(nombre='sw-voss', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        cls.pc = Maquina.objects.create(nombre='pc-detras')
        MAC.objects.create(direccion=DEL_PC, maquina=cls.pc)

    def primera_ronda(self):
        """Le pone el perfil a sw-voss y lo lee la ronda: la salida de lee_snmp."""
        self.sw.perfil_de_acceso = self.perfil
        self.sw.save()      # con su destino confirmado (Maquina.save)

        async def lee_equipo(host, credenciales, **partes):
            return await L.lee(voss(), **partes)

        salida = io.StringIO()
        with mock.patch.object(cliente, 'lee_equipo', lee_equipo):
            call_command('lee_snmp', stdout=salida)
        return salida.getvalue()

    def avisos_u(self):
        return sorted(str(m) for m in Aviso.objects.filter(tipo='U').values_list('mac', flat=True))

    def vistas(self):
        return sorted((str(v.mac), v.puerto.puerto) for v in MacVista.objects.filter(switch=self.sw))

    def test_creados_antes_con_la_marca(self):
        for nombre in ('1/1', '1/2'):
            PuertoRed.objects.create(maquina=self.sw, puerto=nombre, es_enlace_manual=True)
        self.assertIn(AVISO, self.primera_ronda())
        # los mismos (y el 1/3, nuevo), leídos y con la marca
        puertos = PuertoRed.objects.filter(maquina=self.sw).order_by('puerto')
        self.assertEqual([(p.puerto, p.es_enlace_manual, p.visto_por_ultima_vez is not None) for p in puertos],
                         [('1/1', True, True), ('1/2', True, True), ('1/3', False, True)])
        # las MACs del MLT, en el 1/1, sin aviso U (la del 1/3 sí lo da); y pc-detras no está «conectada a» él
        self.assertEqual(self.vistas(), [(SUELTA, '1/3'), (DEL_PC, '1/1'), (SIN_DUENO, '1/1')])
        self.assertEqual(self.avisos_u(), [SUELTA])
        self.assertIsNone(conectada_a(self.pc))

    def test_sin_crearlos_antes(self):
        # la primera ronda los crea sin la marca: avisos U en el 1/1 y pc-detras «conectada a» él; al marcarlos,
        # «Conectada a» cambia en seguida, y los avisos ya dados se quedan hasta que se revisen
        self.assertIn(AVISO, self.primera_ronda())
        self.assertEqual(self.vistas(), [(SUELTA, '1/3'), (DEL_PC, '1/1'), (SIN_DUENO, '1/1')])
        self.assertEqual(self.avisos_u(), [SUELTA, SIN_DUENO])
        conexion = conectada_a(self.pc)
        self.assertEqual((conexion.switch, conexion.puerto.puerto), (self.sw, '1/1'))
        PuertoRed.objects.filter(maquina=self.sw, puerto__in=['1/1', '1/2']).update(es_enlace_manual=True)
        self.assertIsNone(conectada_a(self.pc))
        self.assertEqual(self.avisos_u(), [SUELTA, SIN_DUENO])
