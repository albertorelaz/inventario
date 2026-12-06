"""
Pruebas de lo que hará el SNMP con lo que lee de un switch (snmp.py), con datos inventados como los da el lector
(escaner/snmp/lectura.py): vecinos LLDP/CDP reconocidos por su nombre, por la MAC del chasis o por la IP de gestión
y los que no van a la cola; el enlace nuevo, el que solo dice menos (se rellena y conserva su origen), el que
choca con uno apuntado a mano (gana LLDP/CDP, con aviso 'L' e historial) y el cable cambiado de sitio; la tabla
de MACs; y el aviso 'U' de equipo desconocido con lo que es «a la vez». Las MACs que van a la cola de equipos
descubiertos son de documentación (00:00:5E:00:53:xx).
"""
import inspect
import ipaddress
from datetime import timedelta
from types import SimpleNamespace

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from descubrimiento.apuntar import apunta
from descubrimiento.models import DETECTADOS, FuenteDescubierto
from escaner.models import Aviso
from escaner.snmp.lectura import Interfaz, MacVista as Leida, Vecino
from maquinas.models import MAC, Maquina
from nucleo.historial import eventos
from nucleo.models import Ajustes
from red.models import DireccionIP

from . import snmp, tests_enlaces
from .models import Enlace, MacVista, PuertoRed

# lo que admite descubrimiento.apuntar.apunta(): fuente, ip, mac, visto_por, ahora, vrf y lo detectado
DE_APUNTA = {p for p in inspect.signature(apunta).parameters if p != 'detectado'} | set(DETECTADOS)


class ConSnmp(tests_enlaces.ConRed):
    def setUp(self):
        super().setUp()
        self.ahora = timezone.now().replace(microsecond=0)
        # lo que el lector da de las interfaces de sw-core: los puertos 3, 10, 47 y 48 y una VLAN (que no es un puerto)
        self.interfaces = {n: Interfaz(indice=n, nombre=f'Gi1/0/{n}', tipo=6) for n in (3, 10, 47, 48)}
        self.interfaces[100] = Interfaz(indice=100, nombre='Vlan10', tipo=53)

    def vecinos(self, *vecinos, ahora=None, switch=None):
        return snmp.aplica_vecinos(switch or self.core, list(vecinos), ahora or self.ahora, self.interfaces)

    @staticmethod
    def a_planta(interfaz=48, puerto='Gi1/0/48', **otros):
        """Lo que se ve en un puerto de sw-core por LLDP: sw-planta1 y su puerto."""
        return Vecino(interfaz=interfaz, protocolo=otros.pop('protocolo', 'LLDP'),
                      nombre=otros.pop('nombre', 'sw-planta1'), puerto=puerto, **otros)

    def lados(self, enlace):
        """(equipo, puerto) del switch y del otro extremo, sin mirar el orden A/B."""
        enlace.refresh_from_db()
        a, b = (enlace.equipo_a, enlace.puerto_a), (enlace.equipo_b, enlace.puerto_b)
        return (a, b) if enlace.equipo_a_id == self.core.pk else (b, a)

    def avisos(self, tipo):
        return list(Aviso.objects.filter(tipo=tipo).order_by('pk'))


class Vecinos(ConSnmp):
    def test_vecino_nuevo(self):
        r = self.vecinos(self.a_planta())
        enlace, = Enlace.objects.all()
        self.assertEqual(self.lados(enlace), ((self.core, self.core_48), (self.planta, self.planta_48)))
        self.assertEqual((enlace.origen, enlace.ultima_vez, enlace.medio), ('lldp', self.ahora, ''))
        self.assertEqual((r.creados, r.cambiados, r.cola, r.avisos), (1, 0, [], []))
        alta, = eventos(enlace)
        self.assertEqual((alta['accion'], alta['quien'], alta['motivo']),
                         ('Alta', 'SNMP', 'Lo ha visto LLDP/CDP desde «sw-core»'))
        # entre dos switches, los dos puertos son enlace
        self.assertEqual(self.enlaces(self.core_48, self.planta_48), [True, True])

        # en la lectura siguiente: el mismo, con la última vez de ahora y sin nada en el historial
        luego = self.ahora + timedelta(hours=1)
        r = self.vecinos(self.a_planta(), ahora=luego)
        self.assertEqual((r.creados, r.cambiados), (0, 1))
        enlace.refresh_from_db()
        self.assertEqual((Enlace.objects.count(), enlace.ultima_vez), (1, luego))
        self.assertEqual(len(eventos(enlace)), 1)

    def test_por_su_nombre_corto_y_el_puerto_largo_de_cdp(self):
        self.vecinos(self.a_planta(interfaz=10, nombre='SW-PLANTA1.example.org', puerto='GigabitEthernet1/0/12',
                                 protocolo='CDP'))
        enlace, = Enlace.objects.all()
        self.assertEqual(self.lados(enlace), ((self.core, self.core_10), (self.planta, self.planta_12)))
        # y al revés: la máquina se llama con su dominio y el vecino da el nombre corto
        Maquina.objects.filter(pk=self.telefono.pk).update(nombre='tel-0012.example.org')
        self.vecinos(Vecino(interfaz=47, protocolo='LLDP', nombre='tel-0012', puerto='lan'))
        self.assertTrue(Enlace.objects.filter(puerto_a=self.core_47, equipo_b=self.telefono,
                                              puerto_b=self.telefono_lan).exists())

    def test_el_puerto_del_otro_si_no_lo_tiene_apuntado_va_sin_el(self):
        self.vecinos(self.a_planta(puerto='ge-0/0/1', descripcion_puerto='Subida al core'))
        enlace, = Enlace.objects.all()
        self.assertEqual(self.lados(enlace), ((self.core, self.core_48), (self.planta, None)))
        self.assertEqual(PuertoRed.objects.filter(maquina=self.planta).count(), 3)      # no se crea en el otro

    def test_el_puerto_del_switch_que_no_estaba_apuntado(self):
        r = self.vecinos(self.a_planta(interfaz=3))
        nuevo = PuertoRed.objects.get(maquina=self.core, puerto='Gi1/0/3')
        self.assertEqual((nuevo.visto_por_ultima_vez, r.puertos), (self.ahora, 1))
        self.assertEqual(eventos(nuevo)[0]['quien'], 'SNMP')
        self.assertTrue(Enlace.objects.filter(puerto_a=nuevo, puerto_b=self.planta_48).exists())
        # una interfaz que no es un puerto (una VLAN) o que no se sabe cuál es: el enlace va sin su puerto
        Enlace.objects.all().delete()
        self.vecinos(self.a_planta(interfaz=100))
        self.vecinos(Vecino(interfaz=None, protocolo='CDP', nombre='tel-0012', puerto='LAN'))
        self.assertEqual(set(Enlace.objects.values_list('puerto_a', 'puerto_b')),
                         {(None, self.planta_48.pk), (None, self.telefono_lan.pk)})
        self.assertFalse(PuertoRed.objects.filter(puerto='Vlan10').exists())

    def test_el_mismo_vecino_por_lldp_y_por_cdp_es_uno(self):
        cdp = self.a_planta(nombre='sw-planta1.example.org', puerto='GigabitEthernet1/0/48', protocolo='CDP')
        r = self.vecinos(self.a_planta(), cdp)
        self.assertEqual((Enlace.objects.count(), r.creados), (1, 1))

    def test_dos_cables_entre_los_mismos_dos_equipos(self):
        """Dos cables entre los mismos switches (un agregado): cada uno, su enlace; el que ya estaba no se mueve."""
        a_mano = Enlace.objects.create(equipo_a=self.planta, puerto_a=self.planta_48, equipo_b=self.core,
                                       puerto_b=self.core_48, medio='fibra')
        r = self.vecinos(self.a_planta(interfaz=47, puerto='Gi1/0/12'), self.a_planta())
        self.assertEqual((r.creados, r.cambiados, r.avisos), (1, 1, []))
        a_mano.refresh_from_db()
        self.assertEqual((a_mano.puerto_a, a_mano.puerto_b, a_mano.origen, a_mano.ultima_vez),
                         (self.planta_48, self.core_48, 'a_mano', self.ahora))
        self.assertTrue(Enlace.objects.filter(puerto_a=self.core_47, puerto_b=self.planta_12, origen='lldp').exists())

    def test_dos_vecinos_en_el_mismo_puerto(self):
        """Un puerto va en un solo enlace: el segundo (detrás de un switch sin gestión, por ejemplo) va sin él."""
        r = self.vecinos(Vecino(interfaz=10, protocolo='LLDP', nombre='tel-0012', puerto='LAN'),
                         self.a_planta(interfaz=10))
        self.assertEqual(r.creados, 2)
        self.assertEqual(set(Enlace.objects.values_list('puerto_a', 'equipo_b', 'puerto_b')),
                         {(self.core_10.pk, self.telefono.pk, self.telefono_lan.pk),
                          (None, self.planta.pk, self.planta_48.pk)})

    def test_se_ve_a_si_mismo(self):
        r = self.vecinos(Vecino(interfaz=47, protocolo='LLDP', nombre='sw-core', puerto='Gi1/0/48'))
        self.assertEqual((Enlace.objects.count(), r.cola), (0, []))


class Reconocer(ConSnmp):
    """Por el nombre; si casa con varias, por la MAC del chasis y luego por la IP de gestión; si no, a la cola."""

    def setUp(self):
        super().setUp()
        # otra máquina que se llama igual (la que se retiró, por ejemplo)
        self.otra = Maquina.objects.create(nombre='SW-Planta1', estado='retirada')

    def test_ambiguo_por_el_chasis(self):
        MAC.objects.create(direccion='02:00:00:00:50:01', maquina=self.planta)
        self.vecinos(self.a_planta(chasis='02:00:00:00:50:01', ip='10.20.0.250'))
        self.assertEqual(Enlace.objects.get().equipo_b, self.planta)

    def test_ambiguo_por_la_ip_de_gestion(self):
        DireccionIP.objects.create(direccion=ipaddress.ip_interface('10.20.0.250/23'), maquina=self.planta)
        # un chasis que no es de nadie (o que no es una MAC: un nombre) no decide
        self.vecinos(self.a_planta(chasis='02:00:00:00:50:99', ip='10.20.0.250'))
        self.assertEqual(Enlace.objects.get().equipo_b, self.planta)
        Enlace.objects.all().delete()
        self.vecinos(self.a_planta(chasis='sw-planta1', ip='10.20.0.250'))
        self.assertEqual(Enlace.objects.get().equipo_b, self.planta)

    def test_sin_nombre_por_la_mac_del_chasis(self):
        """El que se asoció desde la cola se reconoce desde entonces por su MAC, aunque su nombre no case."""
        MAC.objects.create(direccion='02:00:00:00:50:01', maquina=self.telefono)
        self.vecinos(Vecino(interfaz=10, protocolo='LLDP', nombre='SEP020000005001', puerto='Port 1',
                            chasis='02:00:00:00:50:01'))
        self.assertEqual(Enlace.objects.get().equipo_b, self.telefono)

    def test_si_ningun_camino_da_una_sola_va_a_la_cola(self):
        r = self.vecinos(self.a_planta(chasis='00:00:5E:00:53:01', ip='192.0.2.10', protocolo='CDP',
                                     plataforma='Switch de pruebas X1'))
        self.assertFalse(Enlace.objects.exists())
        cola, = r.cola
        self.assertEqual(cola.argumentos(), {
            'fuente': 'snmp_vecino', 'visto_por': self.core, 'ahora': self.ahora, 'mac': '00:00:5e:00:53:01',
            'ip': '192.0.2.10', 'nombre': 'sw-planta1', 'modelo_detectado': 'Switch de pruebas X1'})
        self.assertLessEqual(set(cola.argumentos()), DE_APUNTA)
        self.assertEqual(cola.motivo, 'Vecino CDP de «sw-core»: su nombre casa con 2 máquinas («sw-planta1», '
                                      '«SW-Planta1»): no se sabe cuál es.')

    def test_el_que_no_es_ninguna_maquina_va_a_la_cola(self):
        r = self.vecinos(Vecino(interfaz=10, protocolo='LLDP', nombre='ap-pasillo', puerto='eth0',
                                chasis='00:00:5e:00:53:02'),
                         Vecino(interfaz=47, protocolo='LLDP', chasis='un-chasis-que-no-es-una-mac'))
        self.assertEqual([(c.mac, c.ip, c.nombre, c.visto_por) for c in r.cola],
                         [('00:00:5e:00:53:02', None, 'ap-pasillo', self.core), (None, None, '', self.core)])
        self.assertEqual(r.cola[0].motivo, 'Vecino LLDP de «sw-core»: no es ninguna máquina del inventario.')
        self.assertLessEqual(set(r.cola[1].argumentos()), DE_APUNTA)
        self.assertFalse(Enlace.objects.exists())

    def test_lo_de_la_cola_entra_en_la_de_equipos_descubiertos(self):
        """snmp.py no importa el descubrimiento: sus fuentes son las de FuenteDescubierto y lo que da para la cola
        entra tal cual en descubrimiento.apuntar.apunta()."""
        self.assertEqual((snmp.FUENTE_VECINO, snmp.FUENTE_TABLA_MACS),
                         (FuenteDescubierto.SNMP_VECINO, FuenteDescubierto.SNMP_MACS))
        r = self.vecinos(Vecino(interfaz=10, protocolo='LLDP', nombre='ap-pasillo', puerto='eth0',
                                chasis='00:00:5e:00:53:02'))
        cola, = r.cola
        e = apunta(**cola.argumentos()).equipo
        self.assertEqual((e.mac, e.fuente, e.visto_por, e.nombre, e.estado),
                         ('00:00:5e:00:53:02', 'snmp_vecino', self.core, 'ap-pasillo', 'pendiente'))


class LoQueYaEstaba(ConSnmp):
    """Rellenar lo que falta (conserva su origen), ganar a lo apuntado a mano (con aviso) y mover el cable."""

    def test_rellena_los_puertos_que_faltan_y_conserva_su_origen(self):
        a_mano = Enlace.objects.create(equipo_a=self.planta, equipo_b=self.core, medio='fibra',
                                       comentarios='Por la bandeja 2')
        plantilla = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_10, equipo_b=self.telefono,
                                          origen='plantilla')
        r = self.vecinos(self.a_planta(), Vecino(interfaz=10, protocolo='LLDP', nombre='tel-0012', puerto='LAN'))
        self.assertEqual((r.creados, r.cambiados, r.avisos), (0, 2, []))
        self.assertEqual(self.lados(a_mano), ((self.core, self.core_48), (self.planta, self.planta_48)))
        self.assertEqual(self.lados(plantilla), ((self.core, self.core_10), (self.telefono, self.telefono_lan)))
        a_mano.refresh_from_db()
        plantilla.refresh_from_db()
        self.assertEqual((a_mano.origen, a_mano.medio, a_mano.comentarios, a_mano.ultima_vez),
                         ('a_mano', 'fibra', 'Por la bandeja 2', self.ahora))
        self.assertEqual(plantilla.origen, 'plantilla')
        cambio = eventos(a_mano)[0]
        self.assertEqual((cambio['accion'], cambio['quien']), ('Cambio', 'SNMP'))
        self.assertEqual(cambio['motivo'], 'LLDP/CDP ve «sw-core · Gi1/0/48» conectado a «sw-planta1 · Gi1/0/48»: se '
                                           'rellenan los puertos que faltaban')
        self.assertFalse(Aviso.objects.filter(tipo='L').exists())

    def test_choca_con_uno_a_mano_y_gana_lldp(self):
        a_mano = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.telefono,
                                       puerto_b=self.telefono_lan, comentarios='Apuntado en la visita de marzo')
        r = self.vecinos(self.a_planta())
        self.assertEqual((Enlace.objects.count(), r.creados, r.cambiados), (1, 0, 1))
        a_mano.refresh_from_db()
        self.assertEqual(self.lados(a_mano), ((self.core, self.core_48), (self.planta, self.planta_48)))
        self.assertEqual((a_mano.origen, a_mano.comentarios), ('lldp', 'Apuntado en la visita de marzo'))
        aviso, = self.avisos('L')
        self.assertEqual(r.avisos, [aviso])
        self.assertEqual(aviso.texto, 'LLDP/CDP ve «sw-core · Gi1/0/48» conectado a «sw-planta1 · Gi1/0/48»: el enlace '
                                      'apuntado a mano «sw-core · Gi1/0/48 ↔ tel-0012 · LAN» pasa a ser «sw-core · '
                                      'Gi1/0/48 ↔ sw-planta1 · Gi1/0/48», con origen LLDP/CDP.')
        self.assertIsNone(aviso.revisado)
        cambio = eventos(a_mano)[0]
        self.assertEqual((cambio['accion'], cambio['quien']), ('Cambio', 'SNMP'))
        self.assertIn('gana LLDP/CDP sobre lo apuntado a mano', cambio['motivo'])
        self.assertIn(('Equipo B', 'tel-0012', 'sw-planta1'), cambio['cambios'])
        self.assertIn(('Origen', 'A mano', 'LLDP/CDP'), cambio['cambios'])
        # el puerto deja de dar al teléfono y pasa a ser enlace
        self.assertEqual(self.enlaces(self.core_48), [True])
        # ya es de LLDP/CDP: en la lectura siguiente no hay otro aviso
        self.vecinos(self.a_planta(), ahora=self.ahora + timedelta(hours=1))
        self.assertEqual(len(self.avisos('L')), 1)

    def test_choca_por_un_puerto_con_uno_de_plantilla(self):
        plantilla = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                          puerto_b=self.planta_12, origen='plantilla')
        r = self.vecinos(self.a_planta())
        self.assertEqual(self.lados(plantilla), ((self.core, self.core_48), (self.planta, self.planta_48)))
        plantilla.refresh_from_db()
        self.assertEqual(plantilla.origen, 'lldp')
        aviso, = r.avisos
        self.assertIn('el enlace apuntado por plantilla «sw-core · Gi1/0/48 ↔ sw-planta1 · Gi1/0/12»', aviso.texto)

    def test_cable_cambiado_de_sitio_en_el_switch(self):
        """El puerto ya estaba en un enlace de LLDP/CDP con otro equipo: el enlace se mueve (sin aviso)."""
        lldp = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.telefono,
                                     puerto_b=self.telefono_lan, origen='lldp',
                                     ultima_vez=self.ahora - timedelta(days=2))
        r = self.vecinos(self.a_planta())
        self.assertEqual((Enlace.objects.count(), r.creados, r.avisos), (1, 0, []))
        self.assertEqual(self.lados(lldp), ((self.core, self.core_48), (self.planta, self.planta_48)))
        lldp.refresh_from_db()
        self.assertEqual((lldp.origen, lldp.ultima_vez), ('lldp', self.ahora))
        cambio = eventos(lldp)[0]
        self.assertEqual(cambio['motivo'], 'LLDP/CDP ve «sw-core · Gi1/0/48» conectado a «sw-planta1 · Gi1/0/48»: el '
                                           'cable ha cambiado de sitio (antes, «sw-core · Gi1/0/48 ↔ tel-0012 · LAN»)')

    def test_el_vecino_sale_en_otro_puerto(self):
        lldp = Enlace.objects.create(equipo_a=self.planta, puerto_a=self.planta_48, equipo_b=self.core,
                                     puerto_b=self.core_47, origen='lldp')
        self.vecinos(self.a_planta())
        self.assertEqual(Enlace.objects.count(), 1)
        self.assertEqual(self.lados(lldp), ((self.core, self.core_48), (self.planta, self.planta_48)))
        self.assertIn(('Puerto B', 'sw-core · Gi1/0/47', 'sw-core · Gi1/0/48'), eventos(lldp)[0]['cambios'])
        self.assertFalse(self.avisos('L'))

    def test_el_puerto_estaba_en_otro_enlace(self):
        """Ya estaba apuntado el cable entre los dos (sin puertos) y el puerto del switch, en otro: el de los dos se
        rellena y el otro se queda sin el puerto (con aviso si no era de LLDP/CDP)."""
        a_mano = Enlace.objects.create(equipo_a=self.core, equipo_b=self.planta)
        telefono = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.telefono,
                                         puerto_b=self.telefono_lan)
        r = self.vecinos(self.a_planta())
        self.assertEqual(self.lados(a_mano), ((self.core, self.core_48), (self.planta, self.planta_48)))
        self.assertEqual(self.lados(telefono), ((self.core, None), (self.telefono, self.telefono_lan)))
        a_mano.refresh_from_db()
        self.assertEqual(a_mano.origen, 'a_mano')
        aviso, = r.avisos
        self.assertEqual(aviso.texto, 'LLDP/CDP ve «sw-core · Gi1/0/48» conectado a «sw-planta1 · Gi1/0/48»: el enlace '
                                      'apuntado a mano «sw-core · Gi1/0/48 ↔ tel-0012 · LAN» se queda sin ese puerto.')
        self.assertEqual(eventos(telefono)[0]['quien'], 'SNMP')

    def test_el_aviso_no_se_repite(self):
        """Si alguien lo vuelve a apuntar a mano igual, el aviso igual sin revisar (o de esta semana) no se repite."""
        a_mano = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.telefono,
                                       puerto_b=self.telefono_lan)
        self.vecinos(self.a_planta())
        Enlace.objects.filter(pk=a_mano.pk).update(equipo_b=self.telefono, puerto_b=self.telefono_lan, origen='a_mano')
        r = self.vecinos(self.a_planta(), ahora=self.ahora + timedelta(hours=1))
        self.assertEqual((r.cambiados, r.avisos, len(self.avisos('L'))), (1, [], 1))
        Aviso.objects.filter(tipo='L').update(revisado=self.ahora)
        Enlace.objects.filter(pk=a_mano.pk).update(equipo_b=self.telefono, puerto_b=self.telefono_lan, origen='a_mano')
        # el aviso va con la IP principal del switch (los avisos del escáner salen en su ficha y en su segmento)
        ip = DireccionIP.objects.create(direccion=ipaddress.ip_interface('10.20.0.251/23'), maquina=self.core)
        Maquina.objects.filter(pk=self.core.pk).update(ip_principal=ip)
        self.core.refresh_from_db()
        r = self.vecinos(self.a_planta(), ahora=self.ahora + timedelta(days=8))
        aviso, = r.avisos
        self.assertEqual((aviso.ip, aviso.mac), ('10.20.0.251', None))
        self.assertIsNone(self.avisos('L')[0].ip)


class TablaDeMacs(ConSnmp):
    def test_crea_y_pone_al_dia(self):
        a_mano = MacVista.objects.create(switch=self.core, puerto=self.core_10, mac='02:00:00:00:12:01', vlan=10,
                                         primera_vez=self.ahora - timedelta(days=3),
                                         ultima_vez=self.ahora - timedelta(days=3))
        filas = [Leida('02:00:00:00:12:01', 10, 10), Leida('02:00:00:00:12:02', 10, 10),
                 Leida('02:00:00:00:12:02', 10, 10),        # repetida
                 Leida('02-00-00-00-12-03', 48, 4095),      # VLAN que no vale: sin VLAN
                 Leida('02:00:00:00:12:04', None, 20),      # en un puerto interno, sin interfaz
                 Leida('02:00:00:00:12:05', 100, 10),       # en la interfaz de una VLAN: sin puerto
                 Leida('02:00:00:00:12:06', 3, 10),         # en un puerto que no estaba apuntado
                 Leida('no-es-una-mac', 10, 10)]
        r = snmp.aplica_tabla_macs(self.core, filas, self.ahora, self.interfaces)
        self.assertEqual((r.creados, r.cambiados, r.puertos), (5, 1, 1))
        nuevo = PuertoRed.objects.get(maquina=self.core, puerto='Gi1/0/3')
        vistas = {(v.puerto_id, v.mac, v.vlan): v for v in MacVista.objects.filter(switch=self.core)}
        self.assertEqual(set(vistas), {
            (self.core_10.pk, '02:00:00:00:12:01', 10), (self.core_10.pk, '02:00:00:00:12:02', 10),
            (self.core_48.pk, '02:00:00:00:12:03', None), (None, '02:00:00:00:12:04', 20),
            (None, '02:00:00:00:12:05', 10), (nuevo.pk, '02:00:00:00:12:06', 10)})
        nueva = vistas[(self.core_10.pk, '02:00:00:00:12:02', 10)]
        self.assertEqual((nueva.origen, nueva.primera_vez, nueva.ultima_vez), ('snmp', self.ahora, self.ahora))
        self.assertEqual(eventos(nueva)[0]['quien'], 'SNMP')
        # la que ya estaba: su última vez, la de ahora, y conserva su origen (a mano)
        a_mano.refresh_from_db()
        self.assertEqual((a_mano.origen, a_mano.primera_vez, a_mano.ultima_vez),
                         ('a_mano', self.ahora - timedelta(days=3), self.ahora))
        self.assertEqual(len(eventos(a_mano)), 1)          # la última vez no cuenta en el historial
        # el «visto por última vez» de los puertos donde se ven
        vistos = PuertoRed.objects.filter(maquina=self.core).values_list('puerto', 'visto_por_ultima_vez')
        self.assertEqual(dict(vistos),
                         {'Gi1/0/3': self.ahora, 'Gi1/0/10': self.ahora, 'Gi1/0/48': self.ahora, 'Gi1/0/47': None})

        # la lectura siguiente pone al día las que se siguen viendo (una lectura vieja no las cambia)
        luego = self.ahora + timedelta(hours=1)
        r = snmp.aplica_tabla_macs(self.core, filas[:2], luego, self.interfaces)
        self.assertEqual((r.creados, r.cambiados), (0, 2))
        nueva.refresh_from_db()
        self.assertEqual((nueva.primera_vez, nueva.ultima_vez), (self.ahora, luego))
        r = snmp.aplica_tabla_macs(self.core, filas[:2], self.ahora, self.interfaces)
        self.assertEqual(r.cambiados, 0)
        self.assertEqual(PuertoRed.objects.get(pk=self.core_10.pk).visto_por_ultima_vez, luego)

    def test_sin_una_consulta_por_mac(self):
        def consultas(n, desde):
            filas = [Leida(f'02:00:00:00:{(desde + i) // 256:02x}:{(desde + i) % 256:02x}', 10 + (i % 2) * 38, 10)
                     for i in range(n)]
            with CaptureQueriesContext(connection) as c:
                snmp.aplica_tabla_macs(self.core, filas, self.ahora, self.interfaces)
            return len(c)
        self.assertEqual(consultas(5, 0), consultas(40, 100))


class UnNombreQueNoCabe(ConSnmp):
    """Un puerto con un nombre de más de lo que cabe (hay equipos con más de 100 caracteres) o con espacios de más se
    guarda cortado y con un espacio entre palabras, y se busca igual (snmp.nombre_de_puerto). Antes la tabla de MACs o
    un vecino en él no lo encontraban, lo volvían a crear y chocaban con el que ya estaba (el nombre es único en su
    máquina): no se guardaba nada de lo leído del equipo; la tabla ARP, en ningún puerto."""

    def test_sus_macs_su_vecino_y_su_tabla_arp(self):
        largo = 'eth-0' + '.' * 115
        self.interfaces[20] = Interfaz(indice=20, nombre=largo, tipo=6)
        self.interfaces[21] = Interfaz(indice=21, nombre=' Puerto   de  subida ', tipo=6)
        r = snmp.aplica_interfaces(self.core, self.interfaces, self.ahora)
        self.assertEqual(r.puertos, 3)      # los dos y Gi1/0/3
        cortado = PuertoRed.objects.get(maquina=self.core, puerto=largo[:100])
        subida = PuertoRed.objects.get(maquina=self.core, puerto='Puerto de subida')

        r = snmp.aplica_tabla_macs(self.core, [Leida('02:00:00:00:13:01', 20, 10), Leida('02:00:00:00:13:02', 21, 10)],
                                   self.ahora, self.interfaces)
        self.assertEqual((r.creados, r.puertos), (2, 0))
        self.assertEqual(set(MacVista.objects.filter(switch=self.core).values_list('mac', 'puerto')),
                         {('02:00:00:00:13:01', cortado.pk), ('02:00:00:00:13:02', subida.pk)})

        r = self.vecinos(self.a_planta(interfaz=20))
        self.assertEqual((r.creados, r.puertos), (1, 0))
        enlace, = Enlace.objects.all()
        self.assertEqual(self.lados(enlace), ((self.core, cortado), (self.planta, self.planta_48)))

        # la entrada ARP que dice su puerto físico con el nombre entero (por la API, o el de debajo de una VLAN)
        from escaner.snmp.lectura import EntradaArp
        snmp.aplica_tabla_arp(self.core, [EntradaArp('192.0.2.5', '02:00:00:00:13:05', puerto=largo)], self.ahora,
                              interfaces=self.interfaces)
        self.assertEqual(list(MacVista.objects.filter(switch=self.core, origen='arp').values_list('mac', 'puerto')),
                         [('02:00:00:00:13:05', cortado.pk)])
        self.assertEqual(PuertoRed.objects.filter(maquina=self.core).count(), 6)     # ninguno más

    def test_la_lectura_lo_corta_igual(self):
        # el aviso del MLT de un VOSS (escaner/snmp/lectura.py, sin Django) da sus puertos como se guardan, para que se
        # puedan buscar tal cual en Puertos: lectura.como_se_guarda tiene que dar lo mismo que snmp.nombre_de_puerto
        from escaner.snmp import lectura
        self.assertEqual(lectura.LARGO_PUERTO, PuertoRed._meta.get_field('puerto').max_length)
        for nombre in ('eth-0' + '.' * 115, ' Puerto   de  subida ', 'a' * 99 + ' b', '1/1\n\tx\u2028y\r',
                       'Gi1/0/1', '', None):
            with self.subTest(nombre=nombre):
                self.assertEqual(lectura.como_se_guarda(nombre), snmp.nombre_de_puerto(nombre))


class Desconocidos(ConSnmp):
    """MACs sin máquina en un puerto que no es enlace con «MACs por puerto sin avisar» o menos a la vez."""

    def ve(self, puerto, *macs, hace=0, switch=None):
        for mac in macs:
            MacVista.objects.create(switch=switch or self.core, puerto=puerto, mac=mac, vlan=10, origen='snmp',
                                    primera_vez=self.ahora - timedelta(days=1),
                                    ultima_vez=self.ahora - timedelta(minutes=hace))

    def desconocidos(self, minutos_snmp=60, ahora=None):
        Ajustes.objects.filter(pk=1).update(minutos_snmp=minutos_snmp)          # guardados en la base
        return snmp.desconocidos(self.core, ahora or self.ahora)

    def test_aviso_y_cola(self):
        # el PC de los datos de las pruebas (una MAC conocida) y un equipo que no es de ninguna máquina
        self.ve(self.core_10, '02:aa:bb:cc:dd:01', '00:00:5e:00:53:10')
        r = self.desconocidos()
        aviso, = r.avisos
        self.assertEqual((aviso.tipo, aviso.mac, aviso.ip, aviso.creado), ('U', '00:00:5e:00:53:10', None, self.ahora))
        self.assertEqual(aviso.texto, 'Equipo desconocido en «sw-core · Gi1/0/10» (VLAN 10): la MAC 00:00:5E:00:53:10 '
                                      'no es de ninguna máquina del inventario.')
        cola, = r.cola
        self.assertEqual(cola.argumentos(), {'fuente': 'snmp_macs', 'visto_por': self.core, 'ahora': self.ahora,
                                             'mac': '00:00:5e:00:53:10', 'ip': None})
        self.assertLessEqual(set(cola.argumentos()), DE_APUNTA)
        # una MAC suelta (sin máquina) también es desconocida
        MAC.objects.create(direccion='00:00:5e:00:53:11')
        self.ve(self.core_47, '00:00:5e:00:53:11')
        r = self.desconocidos(ahora=self.ahora + timedelta(minutes=5))
        # el de antes no se repite (sin revisar), pero sigue yendo a la cola
        self.assertEqual([a.mac for a in r.avisos], ['00:00:5e:00:53:11'])
        self.assertEqual({c.mac for c in r.cola}, {'00:00:5e:00:53:10', '00:00:5e:00:53:11'})

    def test_no_se_repite_en_7_dias(self):
        self.ve(self.core_10, '00:00:5e:00:53:10')
        self.desconocidos()
        Aviso.objects.filter(tipo='U').update(revisado=self.ahora)
        self.assertEqual(self.desconocidos(ahora=self.ahora + timedelta(days=6)).avisos, [])
        self.assertEqual(len(self.desconocidos(ahora=self.ahora + timedelta(days=8)).avisos), 1)

    def test_con_mas_macs_que_el_limite_no_avisa(self):
        self.assertEqual(Ajustes.actuales().macs_por_puerto, 5)
        self.ve(self.core_10, *[f'00:00:5e:00:53:{n:02x}' for n in range(1, 7)])          # 6: un punto de acceso
        self.ve(self.core_47, *[f'00:00:5e:00:53:{n:02x}' for n in range(0x21, 0x26)])    # 5: avisa
        r = self.desconocidos()
        self.assertEqual(sorted(a.mac for a in r.avisos), [f'00:00:5e:00:53:{n:02x}' for n in range(0x21, 0x26)])
        self.assertEqual(len(r.cola), 5)
        # con el límite en 6, también el primero
        Ajustes.objects.filter(pk=1).update(macs_por_puerto=6)
        self.assertEqual(len(self.desconocidos(ahora=self.ahora + timedelta(minutes=1)).avisos), 6)

    def test_ni_en_un_enlace_ni_sin_puerto(self):
        Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta, puerto_b=self.planta_48)
        self.ve(self.core_48, '00:00:5e:00:53:10')          # detrás del uplink: lo de todo el otro switch
        self.ve(None, '00:00:5e:00:53:11')                  # en un puerto interno
        # marcado a mano como enlace, tampoco
        PuertoRed.objects.filter(pk=self.core_47.pk).update(es_enlace_manual=True)
        self.ve(self.core_47, '00:00:5e:00:53:12')
        # el enlace con un teléfono no es un uplink: el PC de detrás, sí
        Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_10, equipo_b=self.telefono,
                              puerto_b=self.telefono_lan)
        self.ve(self.core_10, '00:00:5e:00:53:13')
        r = self.desconocidos()
        self.assertEqual([a.mac for a in r.avisos], ['00:00:5e:00:53:13'])

    def test_a_la_vez_con_60_minutos(self):
        """Lo visto en la última lectura del switch (con 60 minutos, lo de la hora anterior a lo más reciente)."""
        self.ve(self.core_10, *[f'00:00:5e:00:53:{n:02x}' for n in range(1, 6)])
        self.ve(self.core_10, '02:00:00:00:13:01', hace=50)     # hace 50 minutos: a la vez → 6, no avisa
        self.assertEqual(self.desconocidos(60).avisos, [])
        # la ventana se cuenta desde lo más reciente del switch, no desde ahora (la lectura puede ser de hace un rato)
        self.assertEqual(self.desconocidos(60, ahora=self.ahora + timedelta(hours=3)).avisos, [])

    def test_a_la_vez_con_15_minutos(self):
        self.ve(self.core_10, *[f'00:00:5e:00:53:{n:02x}' for n in range(1, 6)])
        self.ve(self.core_10, '00:00:5e:00:53:30', hace=50)     # de una lectura anterior: no cuenta, ni avisa
        self.ve(self.core_47, '00:00:5e:00:53:31', hace=10)     # de esta lectura
        r = self.desconocidos(15)
        self.assertEqual(sorted(a.mac for a in r.avisos),
                         [f'00:00:5e:00:53:{n:02x}' for n in range(1, 6)] + ['00:00:5e:00:53:31'])

    def test_el_margen_es_como_mucho_una_hora(self):
        self.assertEqual(snmp.margen_a_la_vez(), timedelta(hours=1))        # con los 60 minutos de siempre
        self.ve(self.core_10, *[f'00:00:5e:00:53:{n:02x}' for n in range(1, 6)])
        self.ve(self.core_10, '02:00:00:00:13:01', hace=70)
        self.assertEqual(len(self.desconocidos(90).avisos), 5)

    def test_con_los_ajustes_guardados(self):
        """Los de la base, sin simularlos: 15 minutos entre consultas SNMP y 3 MACs por puerto sin avisar."""
        Ajustes.objects.filter(pk=1).update(minutos_snmp=15, macs_por_puerto=3)
        self.assertEqual((snmp.margen_a_la_vez(), snmp.macs_por_puerto()), (timedelta(minutes=15), 3))
        self.ve(self.core_10, *[f'00:00:5e:00:53:{n:02x}' for n in range(1, 5)])          # 4: más de 3, no avisa
        self.ve(self.core_47, '00:00:5e:00:53:21', '00:00:5e:00:53:22')                   # 2: avisa
        self.ve(self.core_47, '00:00:5e:00:53:23', hace=20)     # de una lectura anterior (más de 15 minutos): no cuenta
        r = snmp.desconocidos(self.core, self.ahora)
        self.assertEqual(sorted(a.mac for a in r.avisos), ['00:00:5e:00:53:21', '00:00:5e:00:53:22'])
        self.assertEqual(sorted(c.mac for c in r.cola), ['00:00:5e:00:53:21', '00:00:5e:00:53:22'])

    def test_un_ajuste_que_no_vale_es_el_de_siempre(self):
        for malo in (0, -5, None, '15', True):
            with self.subTest(malo=malo):
                ajustes = SimpleNamespace(minutos_snmp=malo, macs_por_puerto=malo)
                self.assertEqual((snmp.margen_a_la_vez(ajustes), snmp.macs_por_puerto(ajustes)), (timedelta(hours=1), 5))
        ajustes = SimpleNamespace(minutos_snmp=90, macs_por_puerto=8)
        self.assertEqual((snmp.margen_a_la_vez(ajustes), snmp.macs_por_puerto(ajustes)), (timedelta(hours=1), 8))

    def test_solo_las_de_ese_switch(self):
        self.ve(self.planta_12, '00:00:5e:00:53:10', switch=self.planta)
        self.assertEqual(self.desconocidos().cola, [])
        r = snmp.desconocidos(self.d.esxi, self.ahora)          # sin tabla de MACs
        self.assertEqual((r.avisos, r.cola), ([], []))
