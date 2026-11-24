"""
«Altas y cambios» en las plantillas de conexiones («Puertos», «Tabla de MACs de switch» y «Enlaces»), con el motor de
importar (importacion/reglas.py), en la web y en importa_global --fusionar: la fila se reconoce por su columna ID; un
puerto con enlace o con MACs vistas no se pasa a otra máquina; la Fecha de una MAC vista solo la pone al día (la
última vez nunca va hacia atrás y la primera, nunca hacia delante), también en «Solo altas»; un enlace con A y B al
revés no cambia de lado; y un enlace o una MAC vista pasan a un puerto que crea la hoja «Puertos» del mismo fichero.
Con datos inventados.
"""
import io
import tempfile
from datetime import timedelta
from pathlib import Path

from django.core.management import call_command
from django.utils import timezone

from importacion.reglas import texto_id
from importacion.tests import excel_con
from importacion.tests_cambios import Cambios
from nucleo.ajustes import leidos

from .models import Enlace, MacVista
from .tests_enlaces import ConRed

CABECERA_PUERTOS = ['ID', 'Máquina *', 'Puerto *', 'Descripción']
CABECERA_MACS = ['ID', 'Switch *', 'Puerto', 'MAC *', 'VLAN', 'Fecha', 'Comentarios']
CABECERA_ENLACES = ['ID', 'Equipo A *', 'Puerto A', 'Equipo B *', 'Puerto B', 'Medio']
MACS = 'Tabla de MACs de switch'


def fecha(momento):
    """Como se escribe la Fecha en la hoja (la hora de aquí)."""
    return f'{timezone.localtime(momento):%d/%m/%Y %H:%M}'


class AltasYCambios(ConRed, Cambios):
    def setUp(self):
        super().setUp()
        self.ahora = timezone.now().replace(second=0, microsecond=0)

    def id_de(self, objeto):
        return texto_id(objeto, leidos().id_instalacion)

    def hace(self, dias):
        return self.ahora - timedelta(days=dias)

    def vista(self, mac, puerto=None):
        """Una MAC vista por el SNMP hace entre 10 y 5 días."""
        return MacVista.objects.create(switch=self.planta, puerto=puerto or self.planta_12, mac=mac, vlan=10,
                                       origen='snmp', primera_vez=self.hace(10), ultima_vez=self.hace(5))

    def test_un_puerto_con_enlace_o_macs_vistas_no_se_pasa_a_otra_maquina(self):
        MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:01')
        Enlace.objects.create(equipo_a=self.planta, puerto_a=self.planta_48, equipo_b=self.core)
        importacion, analisis = self.sube({'Puertos': [
            CABECERA_PUERTOS,
            [self.id_de(self.planta_5), 'sw-core', 'Gi1/0/5', 'Movido'],
            [self.id_de(self.planta_12), 'sw-core', 'Gi1/0/12', ''],
            [self.id_de(self.planta_48), 'sw-core', 'Gi1/0/49', ''],
            [self.id_de(self.planta_48), 'sw-planta1', 'Gi1/0/48', 'Uplink'],    # repetida: la segunda, error
        ]})
        movido, con_vistas, con_enlace, repetida = self.filas(analisis)
        self.assertEqual(movido.estado, 'cambia', movido.errores)
        self.assertEqual(sorted(self.cambios(movido)), ['Descripción: (vacío) → Movido', 'Máquina: sw-planta1 → sw-core'])
        self.assertEqual(con_vistas.estado, 'error')
        self.assertIn('Máquina: no se puede pasar a otra máquina: tiene 1 MAC vista de «sw-planta1»',
                      ' '.join(con_vistas.errores))
        self.assertEqual(con_enlace.estado, 'error')
        self.assertIn('tiene un enlace de «sw-planta1»', ' '.join(con_enlace.errores))
        self.assertEqual(repetida.estado, 'error')
        resultado = self.importa(importacion)
        self.assertEqual(resultado['cambiadas'], 1, resultado)
        for puerto in (self.planta_5, self.planta_12, self.planta_48):
            puerto.refresh_from_db()
        self.assertEqual((self.planta_5.maquina, self.planta_5.descripcion), (self.core, 'Movido'))
        self.assertEqual((self.planta_12.maquina, self.planta_48.maquina, self.planta_48.puerto),
                         (self.planta, self.planta, 'Gi1/0/48'))

    def test_la_fecha_de_una_mac_vista_solo_la_pone_al_dia(self):
        """Una Fecha más antigua no hace retroceder la última vez (sí adelanta la primera) y una más reciente la pone al
        día; no sale como cambio de la fila (se avisa) y lo demás de la fila cambia como en cualquier hoja."""
        antigua, reciente = self.vista('02:00:00:00:12:01'), self.vista('02:00:00:00:12:02')
        importacion, analisis = self.sube({MACS: [
            CABECERA_MACS,
            [self.id_de(antigua), 'sw-planta1', 'Gi1/0/12', '02:00:00:00:12:01', 10, fecha(self.hace(20)),
             'Vista en la consola'],
            ['', 'sw-planta1', 'Gi1/0/12', '02-00-00-00-12-02', 10, fecha(self.hace(1)), ''],     # por su clave
        ]})
        a, r = self.filas(analisis)
        self.assertEqual((a.estado, self.cambios(a)), ('cambia', ['Comentarios: (vacío) → Vista en la consola']))
        self.assertEqual((r.estado, r.existente), ('existe', reciente))
        self.assertIn(f'Ya estaba vista: se pone al día cuándo se vio ({fecha(self.hace(20))}).', a.avisos)
        self.assertIn(f'Ya estaba vista: se pone al día cuándo se vio ({fecha(self.hace(1))}).', r.avisos)
        resultado = self.importa(importacion)
        self.assertEqual((resultado['cambiadas'], resultado['errores']), (1, 0), resultado)
        antigua.refresh_from_db()
        reciente.refresh_from_db()
        self.assertEqual((antigua.primera_vez, antigua.ultima_vez, antigua.comentarios, antigua.origen),
                         (self.hace(20), self.hace(5), 'Vista en la consola', 'snmp'))
        self.assertEqual((reciente.primera_vez, reciente.ultima_vez, reciente.origen),
                         (self.hace(10), self.hace(1), 'snmp'))

    def test_en_solo_altas_tambien_pone_al_dia_cuando_se_vio(self):
        vista = self.vista('02:00:00:00:12:01')
        importacion, analisis = self.sube({MACS: [
            CABECERA_MACS, [self.id_de(vista), 'sw-planta1', 'Gi1/0/12', '02:00:00:00:12:01', 10, fecha(self.hace(1)),
                            'No se pone: Solo altas']]}, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.cambios), ('existe', []))
        self.assertEqual(fila.avisos, [f'Ya estaba vista: se pone al día cuándo se vio ({fecha(self.hace(1))}).'])
        self.importa(importacion)
        vista.refresh_from_db()
        self.assertEqual((vista.ultima_vez, vista.comentarios), (self.hace(1), ''))

    def test_un_enlace_al_reves_no_cambia_de_lado(self):
        uplink = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                       puerto_b=self.planta_48, medio='fibra')
        telefono = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_10, equipo_b=self.telefono)
        importacion, analisis = self.sube({'Enlaces': [
            CABECERA_ENLACES,
            ['', 'sw-planta1', 'Gi1/0/48', 'sw-core', 'gi1/0/48', 'Cobre'],          # por su clave, al revés
            [self.id_de(telefono), 'tel-0012', 'LAN', 'sw-core', '', ''],            # por su ID, al revés
        ]})
        por_clave, por_id = self.filas(analisis)
        self.assertEqual((por_clave.estado, por_clave.existente), ('cambia', uplink))
        self.assertEqual(self.cambios(por_clave), ['Medio: Fibra → Cobre'])
        self.assertEqual(por_id.estado, 'cambia', por_id.errores)
        self.assertEqual(self.cambios(por_id), ['Puerto B: (vacío) → tel-0012 · LAN'])
        resultado = self.importa(importacion)
        self.assertEqual((resultado['cambiadas'], resultado['errores']), (2, 0), resultado)
        uplink.refresh_from_db()
        telefono.refresh_from_db()
        self.assertEqual((uplink.equipo_a, uplink.puerto_a, uplink.equipo_b, uplink.puerto_b, uplink.medio),
                         (self.core, self.core_48, self.planta, self.planta_48, 'cobre'))
        self.assertEqual((telefono.equipo_a, telefono.puerto_a, telefono.equipo_b, telefono.puerto_b),
                         (self.core, self.core_10, self.telefono, self.telefono_lan))

    def test_a_un_puerto_que_crea_la_hoja_puertos(self):
        """Por su ID, un enlace y una MAC vista pasan a un puerto que crea la hoja «Puertos» del mismo fichero: se
        busca en su equipo al guardar."""
        uplink = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                       puerto_b=self.planta_48)
        vista = self.vista('02:00:00:00:12:01')
        importacion, analisis = self.sube({
            'Puertos': [['Máquina *', 'Puerto *'], ['sw-planta1', 'Gi1/0/49']],
            MACS: [CABECERA_MACS, [self.id_de(vista), 'sw-planta1', 'Gi1/0/49', '02:00:00:00:12:01', 10, '', '']],
            'Enlaces': [CABECERA_ENLACES, [self.id_de(uplink), 'sw-core', 'Gi1/0/48', 'sw-planta1', 'Gi1/0/49', '']]})
        enlace, = self.filas(analisis, 'Enlaces')
        self.assertEqual(enlace.estado, 'cambia', enlace.errores)
        self.assertEqual(self.cambios(enlace), ['Puerto B: sw-planta1 · Gi1/0/48 → Gi1/0/49 (se crea al importar)'])
        movida, = self.filas(analisis, MACS)
        self.assertEqual(movida.estado, 'cambia', movida.errores)
        self.assertEqual(self.cambios(movida), ['Puerto: sw-planta1 · Gi1/0/12 → Gi1/0/49 (se crea al importar)'])
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas'], resultado['errores']), (1, 2, 0), resultado)
        uplink.refresh_from_db()
        vista.refresh_from_db()
        self.assertEqual((uplink.puerto_b.maquina, uplink.puerto_b.puerto), (self.planta, 'Gi1/0/49'))
        self.assertEqual(vista.puerto, uplink.puerto_b)

    def test_fusionar_con_importa_global(self):
        """importa_global --fusionar: lo mismo, todo o nada (el enlace, al revés y a un puerto nuevo; la MAC vista, con
        una Fecha más antigua)."""
        uplink = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                       puerto_b=self.planta_48)
        vista = self.vista('02:00:00:00:12:01')
        libro = excel_con({
            'Puertos': [['Máquina *', 'Puerto *'], ['sw-planta1', 'Gi1/0/49']],
            MACS: [CABECERA_MACS, [self.id_de(vista), 'sw-planta1', 'Gi1/0/49', '02:00:00:00:12:01', 10,
                                   fecha(self.hace(20)), '']],
            'Enlaces': [CABECERA_ENLACES, [self.id_de(uplink), 'sw-planta1', 'Gi1/0/49', 'sw-core', 'Gi1/0/48', '']]})
        with tempfile.TemporaryDirectory() as carpeta:
            fichero = Path(carpeta) / 'fusionar.xlsx'
            fichero.write_bytes(libro)
            salida = io.StringIO()
            call_command('importa_global', str(fichero), fusionar=True, stdout=salida, stderr=io.StringIO())
        self.assertIn('cambiadas 2', salida.getvalue())
        uplink.refresh_from_db()
        vista.refresh_from_db()
        self.assertEqual((uplink.equipo_a, uplink.puerto_a, uplink.equipo_b, uplink.puerto_b.puerto),
                         (self.core, self.core_48, self.planta, 'Gi1/0/49'))
        self.assertEqual((vista.puerto, vista.primera_vez, vista.ultima_vez), (uplink.puerto_b, self.hace(20),
                                                                                self.hace(5)))
