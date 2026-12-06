"""
Una ronda entera (manage.py lee_snmp) con un equipo que da un error de SNMP solo en una tabla que afina lo leído
(ifStackTable, rcMltTable: lectura.Lector._opcional): lo leído se guarda, sin error, y el aviso va en su línea.
fw-norte, un FortiGate, es el único router de 198.51.100.0/24 y su agente falla en ifStackTable (un genErr, un OID que
no avanza): si saliera entero en error, la ronda no guardaría su tabla ARP ni pondría la puerta de enlace del segmento.
Los equipos y las IPs (RFC 5737) son inventados; la MAC, de las de documentación (RFC 7042: una 02: no cuenta como un
equipo en la tabla ARP).
"""
import io
import ipaddress
import re
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings

from conexiones.models import MacVista
from descubrimiento.models import EquipoDescubierto, FuenteDescubierto, PerfilAcceso
from maquinas.models import CategoriaMaquina, Maquina
from red.models import Segmento

from .models import LecturaSNMP
from .snmp import cliente
from .snmp import lectura as L
from .snmp.tests import GEN_ERR, falla_en
from .snmp.tests_arp_vlan import grabacion
from .tests_ronda import CLAVE

# ipAddrTable: 198.51.100.1/24 en vlan20 (ifIndex 10); y enruta (ipForwarding 1): solo cuentan para la puerta de
# enlace de los segmentos las direcciones de los que enrutan (red/snmp.py)
SU_DIRECCION = [f'{L.IP_ADDR}.1.198.51.100.1|64|198.51.100.1', f'{L.IP_ADDR}.2.198.51.100.1|2|10',
                f'{L.IP_ADDR}.3.198.51.100.1|64|255.255.255.0', f'{L.IP_FORWARDING}|2|1']
MAC = '00:00:5e:00:53:20'
AVISO = (f'No se ha podido leer ifStackTable ({GEN_ERR}): las entradas ARP de las VLANs van sin el puerto de '
         'debajo.')


def fortigate():
    """fw-norte: vlan20 (ifIndex 10) sobre port2 y, en su tabla ARP, 198.51.100.20 por vlan20."""
    return grabacion(pila=[(10, 2, 1)], arp=[(10, '198.51.100.20', MAC.replace(':', ''))], mas=SU_DIRECCION)


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class UnaTablaQueSoloAfina(TestCase):
    @classmethod
    def setUpTestData(cls):
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            perfil = PerfilAcceso(nombre='Cortafuegos', tipo='snmp_v2c')
            perfil.pon('comunidad', 'comunidad-de-prueba-1')
            perfil.save()
        cls.fw = Maquina.objects.create(nombre='fw-norte', categoria=CategoriaMaquina.objects.get(nombre='Firewall'),
                                        perfil_de_acceso=perfil)
        cls.red = Segmento.objects.create(red=ipaddress.ip_network('198.51.100.0/24'))

    def ronda(self, *falla):
        """La salida de lee_snmp, con el agente de fw-norte fallando al recorrer esas tablas."""
        async def lee_equipo(host, credenciales, **partes):
            return await L.lee(falla_en(fortigate(), *falla), **partes)

        salida = io.StringIO()
        with mock.patch.object(cliente, 'lee_equipo', lee_equipo):
            call_command('lee_snmp', stdout=salida)
        self.red.refresh_from_db()
        return salida.getvalue()

    def test_falla_solo_en_ifstacktable(self):
        texto = self.ronda(L.IF_STACK)
        # en Lecturas SNMP: bien, con lo leído (su tabla ARP y sus direcciones)
        lec = LecturaSNMP.objects.get(maquina=self.fw)
        self.assertEqual((lec.estado, lec.error, lec.arp, lec.direcciones), (LecturaSNMP.BIEN, '', 1,
                                                                           ['198.51.100.1/24']))
        self.assertIsNotNone(lec.ultima_buena)
        # en la salida de lee_snmp (docker compose logs lecturas), su línea, la de lo leído, con el aviso; la ronda
        # acaba sin errores
        lineas = [t for t in texto.splitlines() if t.startswith('fw-norte (fw-norte)')]
        self.assertEqual(len(lineas), 1, texto)
        self.assertIn(', 1 entradas ARP y 0 programas leídos. ', lineas[0])
        # detrás de lo guardado (si la línea es larga, lo que importa va antes: ronda.TOPE_AVISOS)
        self.assertRegex(lineas[0], r' 0 programas leídos\. \d+ puertos nuevos .*\. ' + re.escape(AVISO) + '$')
        self.assertIn('1 equipo leído, sin errores.', texto)
        # su tabla ARP, guardada: la IP, a la cola de equipos descubiertos, vista por fw-norte; sin el puerto de
        # debajo, no va en las MACs vistas de ningún puerto (como antes de leer ifStackTable)
        fila = EquipoDescubierto.objects.get(mac=MAC)
        self.assertEqual((str(fila.ip.direccion.ip), fila.visto_por, fila.fuente),
                         ('198.51.100.20', self.fw, FuenteDescubierto.SNMP_ARP))
        self.assertFalse(MacVista.objects.filter(switch=self.fw).exists())
        # y la puerta de enlace de su segmento, puesta: es su único router
        self.assertEqual((str(self.red.puerta_enlace), self.red.vlan), ('198.51.100.1/24', 20))

    def test_sin_el_error_como_siempre(self):
        texto = self.ronda()
        self.assertNotIn('ifStackTable', texto)
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.fw).error, '')
        # con la pila, la MAC va en las MACs vistas de port2, con su VLAN
        self.assertEqual([(v.puerto.puerto, v.mac, v.vlan) for v in MacVista.objects.filter(switch=self.fw)],
                         [('port2', MAC, 20)])
        self.assertEqual(str(self.red.puerta_enlace), '198.51.100.1/24')
