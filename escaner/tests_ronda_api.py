"""
Los cortafuegos de un perfil de la API (escaner/api_panos.py) en la lectura periódica (escaner/snmp/ronda.py): van en
la misma ronda que los de SNMP, con la clave de su perfil y en un hilo; su tabla ARP va a la cola de equipos
descubiertos como la de un router leído por SNMP (snmp/aplica.aplica_arp, con la fuente «API: tabla ARP» y sus propias
direcciones fuera), su sistema pone los datos [auto] de su máquina (firmados «API») y sus interfaces, sus puertos (sin
tocar su descripción) y las puertas de enlace y VLAN de los segmentos. Cada uno deja su LecturaSNMP con el método
«API». Sin red: el lector de la API devuelve lo que leería el cliente con las respuestas de tests_api_panos.

La clave del servidor, con override_settings (nunca la del entorno). IPs privadas o de documentación; MACs de
documentación (00:00:5E:00:53:xx) y 02:…; nombres inventados.
"""
import io
import ipaddress
import threading
import time
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from conexiones.models import PuertoRed
from descubrimiento.models import EquipoDescubierto, PerfilAcceso
from maquinas.models import MAC, CategoriaMaquina, Fabricante, Maquina, Modelo, SistemaOperativo
from nucleo.historial import eventos
from red.models import DireccionIP, Segmento

from . import api_panos
from .models import Aviso, LecturaSNMP
from .snmp import ronda
from .tests_api_panos import CLAVE, lectura_de_mentira
from .tests_ronda import Lector, una_lectura

CLAVE_SERVIDOR = 'clave-del-servidor-para-las-pruebas-1'
HUELLA = ':'.join(['AB'] * 32)


class LectorAPI:
    """Un lector de la API de mentira (como api_panos.lee_equipo): apunta con qué y en qué hilo se le llama."""

    def __init__(self, respuesta=None):
        self.respuesta = respuesta
        self.llamadas = []

    def __call__(self, host, acceso):
        self.llamadas.append((host, acceso, threading.current_thread()))
        if isinstance(self.respuesta, BaseException):
            raise self.respuesta
        if callable(self.respuesta):
            return self.respuesta()
        return self.respuesta if self.respuesta is not None else lectura_de_mentira(host, acceso)


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_SERVIDOR)
class ConCortafuegos(TestCase):
    @classmethod
    def setUpTestData(cls):
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_SERVIDOR):
            cls.perfil = PerfilAcceso(nombre='Cortafuegos', tipo='panos', puerto=443, espera=10, reintentos=1,
                                      huella_tls=HUELLA)
            cls.perfil.pon('clave_api', CLAVE)
            cls.perfil.save()
            cls.snmp = PerfilAcceso(nombre='Switches', tipo='snmp_v2c')
            cls.snmp.pon('comunidad', 'comunidad-de-prueba-1')
            cls.snmp.save()
        cls.fw = Maquina.objects.create(nombre='fw-sede', categoria=categoria['Firewall'], perfil_de_acceso=cls.perfil)
        cls.sw = Maquina.objects.create(nombre='sw-planta1', categoria=categoria['Switch'], perfil_de_acceso=cls.snmp)
        # su catálogo: el fabricante, el modelo y el sistema operativo
        palo = Fabricante.objects.create(nombre='Palo Alto Networks')
        cls.modelo = Modelo.objects.create(fabricante=palo, nombre='PA-3220')
        # la versión exacta que lee (11.1.3), escrita a mano: la máquina va con ella, no con «PAN-OS» a secas
        SistemaOperativo.objects.create(nombre='PAN-OS', familia='firmware')
        cls.panos = SistemaOperativo.objects.create(nombre='PAN-OS 11.1.3', familia='firmware')
        # lo que ya hay: los segmentos de dentro, un PC con su IP y su MAC, y un puerto con su descripción a mano
        cls.interior = Segmento.objects.create(red=ipaddress.ip_network('10.30.0.0/24'), descripcion='Interior')
        cls.invitados = Segmento.objects.create(red=ipaddress.ip_network('10.30.20.0/24'), descripcion='Invitados')
        cls.pc = Maquina.objects.create(nombre='pc-recepcion', categoria=categoria['Sobremesa'])
        MAC.objects.create(direccion='00:00:5e:00:53:21', maquina=cls.pc)
        DireccionIP.objects.create(direccion=ipaddress.ip_interface('10.30.0.21/24'), maquina=cls.pc,
                                   estado='asignada')
        PuertoRed.objects.create(maquina=cls.fw, puerto='ethernet1/1', descripcion='Salida a internet')

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def ronda(self, lector_api=None, respuestas=None, maquinas=None, **opciones):
        lector_api = lector_api or LectorAPI()
        r = ronda.Ronda(lector=Lector(respuestas or {}), lector_api=lector_api, **opciones)
        equipos = r.ejecuta(self.ahora, maquinas=maquinas)
        return r, lector_api, {e.maquina.nombre: e for e in equipos}


class EnLaRonda(ConCortafuegos):
    def test_se_lee_con_su_clave_en_un_hilo(self):
        self.assertIn(self.fw, list(ronda.que_leer()))
        _, lector_api, equipos = self.ronda(respuestas={'sw-planta1': una_lectura('sw-planta1', software=())})
        (host, acceso, hilo), = lector_api.llamadas
        self.assertEqual((host, acceso.clave, acceso.puerto, acceso.huella, acceso.espera, acceso.reintentos),
                         ('fw-sede', CLAVE, 443, HUELLA, 10.0, 1))
        # con su plazo, antes del LIMITE de la ronda: su hilo acaba aunque el cortafuegos responda a gotas
        self.assertEqual(acceso.plazo, float(ronda.PLAZO_API))
        self.assertLess(ronda.PLAZO_API, ronda.LIMITE)
        self.assertIsNot(hilo, threading.main_thread())
        # cada uno, con su método
        self.assertEqual(dict(LecturaSNMP.objects.values_list('maquina__nombre', 'metodo')),
                         {'fw-sede': 'api', 'sw-planta1': 'snmp'})
        lec = LecturaSNMP.objects.get(maquina=self.fw)
        self.assertEqual((lec.error, lec.ultima_buena, lec.perfil, lec.puertos, lec.arp, lec.macs, lec.vecinos),
                         ('', self.ahora, self.perfil, 4, 6, 0, 0))
        texto = equipos['fw-sede'].texto()
        self.assertIn('por la API: 4 puertos, 6 direcciones propias y 6 entradas ARP leídas.', texto)
        self.assertNotIn(CLAVE, texto)

    def test_su_tabla_arp_va_a_la_cola_como_la_de_un_router(self):
        self.ronda(maquinas=[self.fw])
        # la MAC desconocida con una IP del interior: a la cola y su IP en Revisar, sin «Última respuesta»
        nuevo = EquipoDescubierto.objects.get(mac='00:00:5e:00:53:20')
        self.assertEqual((str(nuevo.ip.direccion.ip), nuevo.fuente, nuevo.visto_por, nuevo.estado),
                         ('10.30.0.20', 'api_arp', self.fw, 'pendiente'))
        self.assertEqual(nuevo.get_fuente_display(), 'API: tabla ARP')
        ip = DireccionIP.objects.get(direccion__host_es='10.30.0.20')
        self.assertEqual((ip.estado, ip.ultima_respuesta), ('revisar', None))
        self.assertIn('API: tabla ARP de «fw-sede»', ip.descripcion)
        aviso = Aviso.objects.get(tipo='B', ip='10.30.0.20')
        self.assertIn('en la tabla ARP de «fw-sede»', aviso.texto)
        self.assertEqual(aviso.equipo_descubierto, nuevo)
        self.assertEqual(EquipoDescubierto.objects.get(mac='00:00:5e:00:53:50').ip.direccion.ip,
                         ipaddress.ip_address('10.30.20.50'))
        # la del PC ya está en el inventario; la del propio cortafuegos (una secundaria suya) y la de un móvil (MAC
        # aleatoria), no cuentan
        for mac in ('00:00:5e:00:53:21', '00:00:5e:00:53:05', '02:00:00:00:30:77'):
            self.assertFalse(EquipoDescubierto.objects.filter(mac=mac).exists(), mac)
        self.assertFalse(DireccionIP.objects.filter(direccion__host_es='10.30.5.1').exists())

    def test_los_datos_de_su_maquina_firmados_api(self):
        self.ronda(maquinas=[self.fw])
        self.fw.refresh_from_db()
        self.assertEqual((self.fw.num_serie, self.fw.modelo, self.fw.sistema_operativo),
                         ('SERIE-PRUEBA-0001', self.modelo, self.panos))
        cambio = eventos(self.fw)[0]
        self.assertEqual((cambio['quien'], cambio['motivo']), ('API', 'Leído por la API en «fw-sede»'))
        # una lectura igual no deja nada más en el historial
        antes = len(eventos(self.fw))
        self.ronda(maquinas=[self.fw])
        self.assertEqual(len(eventos(Maquina.objects.get(pk=self.fw.pk))), antes)

    def test_sus_puertos_sin_tocar_su_descripcion(self):
        self.ronda(maquinas=[self.fw])
        puertos = {p.puerto: p for p in PuertoRed.objects.filter(maquina=self.fw)}
        self.assertEqual(sorted(puertos), ['ae1', 'ethernet1/1', 'ethernet1/2', 'ethernet1/3'])
        self.assertEqual((puertos['ethernet1/1'].descripcion, puertos['ethernet1/1'].estado,
                          puertos['ethernet1/1'].velocidad), ('Salida a internet', 'conectado', 1000))
        self.assertEqual((puertos['ethernet1/2'].velocidad, puertos['ethernet1/3'].estado), (10000, 'desconectado'))
        cambio = eventos(puertos['ethernet1/2'])[0]
        self.assertEqual((cambio['quien'], cambio['motivo']), ('API', 'Leído por la API en «fw-sede»'))

    def test_la_puerta_de_enlace_y_la_vlan_de_los_segmentos(self):
        r, _, _ = self.ronda(respuestas={'sw-planta1': una_lectura('sw-planta1', software=())})
        self.interior.refresh_from_db()
        self.invitados.refresh_from_db()
        self.assertEqual(str(self.interior.puerta_enlace), '10.30.0.1/24')
        self.assertEqual((str(self.invitados.puerta_enlace), self.invitados.vlan), ('10.30.20.1/24', 20))
        self.assertIn('Puerta de enlace o VLAN leída en 2 segmentos', r.puertas.texto())


class SiFalla(ConCortafuegos):
    def test_un_error_de_la_api_se_queda_en_su_lectura(self):
        error = api_panos.ErrorAPI(api_panos.CLAVE_NO_VALE)
        _, _, equipos = self.ronda(lector_api=LectorAPI(error), respuestas={'sw-planta1': una_lectura('sw-planta1')})
        lec = LecturaSNMP.objects.get(maquina=self.fw)
        self.assertEqual((lec.metodo, lec.ultima_buena), ('api', None))
        self.assertTrue(lec.error.startswith('Rechaza la clave de API'))
        self.assertIn('Rechaza la clave de API', equipos['fw-sede'].texto())
        # es de la configuración: un aviso en la orden
        self.assertTrue(equipos['fw-sede'].configuracion)
        # los demás se guardan igual
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.sw).error, '')

    def test_sin_clave_no_se_le_pide_nada(self):
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(clave_api='', clave_api_escrita=None)
        lector_api = LectorAPI()
        self.ronda(lector_api=lector_api, maquinas=[Maquina.objects.select_related('perfil_de_acceso').get(
            pk=self.fw.pk)])
        self.assertEqual(lector_api.llamadas, [])
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.fw).error,
                         'El perfil «Cortafuegos» no vale para leer: Falta la clave de API.')
        salida = io.StringIO()
        with mock.patch.object(ronda, 'que_leer', lambda: Maquina.objects.filter(pk=self.fw.pk)
                               .select_related('perfil_de_acceso')):
            call_command('lee_snmp', stdout=salida)
        self.assertIn('AVISO: fw-sede (fw-sede): El perfil «Cortafuegos» no vale para leer: Falta la clave de API.',
                      salida.getvalue())
        self.assertIn('1 equipo leído, 1 con un aviso de configuración.', salida.getvalue())

    def test_con_la_clave_del_servidor_cambiada_tampoco(self):
        lector_api = LectorAPI()
        with override_settings(INVENTARIO_CLAVE_CIFRADO='otra-clave-del-servidor-para-las-pruebas-2'):
            self.ronda(lector_api=lector_api, maquinas=[self.fw])
        self.assertEqual(lector_api.llamadas, [])
        self.assertIn('No se puede leer la clave de API con la clave de cifrado del servidor',
                      LecturaSNMP.objects.get(maquina=self.fw).error)

    def test_uno_que_no_acaba(self):
        def lento():
            time.sleep(0.5)
            return lectura_de_mentira()
        with mock.patch.object(ronda, 'LIMITE', 0.1):
            _, _, equipos = self.ronda(lector_api=LectorAPI(lento), maquinas=[self.fw])
        self.assertEqual(LecturaSNMP.objects.get(maquina=self.fw).error,
                         'No ha acabado de leerse en 0.1 s: se deja para la ronda siguiente.')
        self.assertFalse(equipos['fw-sede'].configuracion)       # un error, no un aviso


class LaOrden(ConCortafuegos):
    def test_lee_snmp_con_un_cortafuegos(self):
        salida = io.StringIO()
        with mock.patch.object(api_panos, 'lee_equipo', LectorAPI()), \
                mock.patch.object(ronda.cliente, 'lee_equipo', Lector({'sw-planta1': una_lectura('sw-planta1')})):
            call_command('lee_snmp', '--equipo', 'fw-sede', stdout=salida)
        texto = salida.getvalue()
        self.assertIn('fw-sede (fw-sede), ', texto)
        self.assertIn('por la API: 4 puertos, 6 direcciones propias y 6 entradas ARP leídas.', texto)
        self.assertIn('1 equipo leído, sin errores.', texto)
        self.assertNotIn(CLAVE, texto)


class EnLaFichaDeLaMaquina(ConCortafuegos):
    """La ficha de la máquina dice cuándo se leyó por última vez (tarjeta «Lectura periódica»), por la API o por SNMP,
    con su error; solo a quien ve los perfiles de acceso (como la página «Lecturas SNMP»)."""

    def ficha(self, maquina, usuario):
        self.client.force_login(usuario)
        r = self.client.get(maquina.get_absolute_url(), secure=True)       # sin DEBUG, http manda a https
        self.assertEqual(r.status_code, 200)
        return r

    def test_cuando_se_leyo(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Permission
        admin = get_user_model().objects.create_superuser('admin', '', None)
        r = self.ficha(self.fw, admin)
        self.assertNotContains(r, 'Lectura periódica')          # todavía no se ha leído
        self.ronda(respuestas={'sw-planta1': una_lectura('sw-planta1', software=())})
        r = self.ficha(self.fw, admin)
        self.assertContains(r, 'Lectura periódica')
        self.assertContains(r, 'por la API')
        self.assertContains(r, '4 puertos y 6 entradas ARP, en la última buena.')
        self.assertContains(r, f'?perfil={self.perfil.pk}')
        self.assertNotContains(r, CLAVE)
        self.assertContains(self.ficha(self.sw, admin), 'por SNMP')
        # con error: el error y que la última buena es la de antes
        LecturaSNMP.objects.filter(maquina=self.fw).update(error='Rechaza la clave de API: no vale.')
        r = self.ficha(self.fw, admin)
        self.assertContains(r, 'Rechaza la clave de API: no vale.')
        self.assertContains(r, 'la última buena, ')
        # quien no ve los perfiles de acceso, no la ve
        solo_maquinas = get_user_model().objects.create_user('solo.maquinas', '', None)
        solo_maquinas.user_permissions.add(Permission.objects.get(codename='view_maquina'))
        self.assertNotContains(self.ficha(self.fw, solo_maquinas), 'Lectura periódica')
