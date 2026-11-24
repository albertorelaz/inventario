"""
Pruebas de las plantillas de conexiones: «Puertos» (por la máquina y el puerto sin mirar mayúsculas; la marca «Es enlace
(a mano)», no la calculada), «Tabla de MACs de switch» (la Fecha; la que ya está pone al día cuándo se vio)
y «Enlaces» (A y B al revés es el mismo: «Ya está»): ida y vuelta de las tres, lo que crea una hoja anterior del
mismo fichero, sus errores y quién puede importarlas. Las columnas se buscan por su título.
"""
import io
from datetime import UTC, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from importacion import tests as pruebas_importar
from importacion.reglas import ReglaPuertoRed, dia_y_hora
from importacion.valores import Invalido
from maquinas.models import Maquina
from nucleo.historial import eventos
from nucleo.models import CampoPersonalizado

from . import tests_enlaces
from .models import Enlace, MacVista, PuertoRed

PUERTOS = reverse('conexiones:puertored_exportar')
VISTAS = reverse('conexiones:macvista_exportar')
ENLACES = reverse('conexiones:enlace_exportar')
CABECERA_MACS = ['Switch *', 'Puerto', 'MAC *', 'VLAN', 'Fecha']
CABECERA_ENLACES = ['Equipo A *', 'Puerto A', 'Equipo B *', 'Puerto B', 'Medio']


def local(*fecha):
    return timezone.make_aware(datetime(*fecha))


class ConPlantillas(tests_enlaces.ConRed):
    sube, comprueba, filas, importa = (pruebas_importar.Importar.sube, pruebas_importar.Importar.comprueba,
                                       pruebas_importar.Importar.filas, pruebas_importar.Importar.importa)
    huella = pruebas_importar.Importar.huella

    def exportado(self, url):
        """(hoja, filas) del Excel que exporta una lista."""
        hoja = load_workbook(io.BytesIO(self.abre(url + '?formato=xlsx').content)).active
        return hoja.title, [[c.value for c in fila] for fila in hoja.iter_rows()]

    @staticmethod
    def sin_ids(filas):
        """Las filas exportadas con la columna ID (la primera) vacía: en una base en la que ya no están, su ID sería el
        de algo borrado (un error de la fila); sin él, vuelven a darse de alta."""
        return [filas[0], *([None, *f[1:]] for f in filas[1:])]

    @staticmethod
    def columna(filas, titulo):
        """Los valores de una columna, por su título (con o sin el «*» de las obligatorias)."""
        n = [str(c).removesuffix(' *') for c in filas[0]].index(titulo)
        return [f[n] for f in filas[1:]]

    def estados(self, analisis, hoja):
        return [f.estado for f in self.filas(analisis, hoja)]

    def errores(self, analisis, hoja):
        return [' '.join(f.errores) for f in self.filas(analisis, hoja)]


class Puertos(ConPlantillas):
    def test_ida_y_vuelta(self):
        """Exporta la marca a mano (no lo calculado) y las VLANs con rangos; lo exportado ya está y, en una base sin
        ellos, vuelve igual (cuándo lo vio el SNMP, no: solo se exporta)."""
        CampoPersonalizado.objects.create(tabla='conexiones.PuertoRed', nombre='Roseta')
        Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta, puerto_b=self.planta_48)
        PuertoRed.objects.filter(pk=self.core_48.pk).update(
            descripcion='Hacia la planta 1', estado='conectado', velocidad=10000, modo='troncal',
            vlans_permitidas=[1, 2, 3, 10, 4094], visto_por_ultima_vez=timezone.now(), comentarios='Fibra',
            campos_extra={'roseta': 'R-48'})
        PuertoRed.objects.filter(pk=self.core_47.pk).update(es_enlace_manual=True, estado='deshabilitado')
        PuertoRed.objects.filter(pk=self.planta_12.pk).update(modo='acceso', vlan_acceso=10)
        self.assertEqual(self.enlaces(self.core_48, self.core_47), [True, True])
        titulo, filas = self.exportado(PUERTOS)
        self.assertEqual(titulo, 'Puertos')
        por_puerto = dict(zip(zip(self.columna(filas, 'Máquina'), self.columna(filas, 'Puerto')),
                              zip(self.columna(filas, 'Es enlace (a mano)'), self.columna(filas, 'VLANs permitidas'))))
        self.assertEqual(por_puerto[('sw-core', 'Gi1/0/48')], ('No', '1-3,10,4094'))     # enlace calculado: no va
        self.assertEqual(por_puerto[('sw-core', 'Gi1/0/47')], ('Sí', None))
        self.assertEqual(self.columna(filas, 'Roseta')[self.columna(filas, 'Puerto').index('Gi1/0/48')], 'R-48')
        _, analisis = self.comprueba({titulo: filas})
        self.assertEqual(self.estados(analisis, titulo), ['existe'] * PuertoRed.objects.count())

        campos = ['maquina__nombre', 'puerto', 'descripcion', 'estado', 'velocidad', 'es_enlace_manual', 'modo',
                  'vlan_acceso', 'vlans_permitidas', 'comentarios', 'campos_extra']
        antes = sorted(PuertoRed.objects.values_list(*campos), key=str)
        PuertoRed.objects.all().delete()
        importacion, analisis = self.comprueba({titulo: self.sin_ids(filas)})
        self.assertEqual(set(self.estados(analisis, titulo)), {'nueva'})
        self.importa(importacion)
        self.assertEqual(sorted(PuertoRed.objects.values_list(*campos), key=str), antes)
        self.assertEqual(PuertoRed.objects.exclude(visto_por_ultima_vez=None).count(), 0)

    def test_importar(self):
        hoja = 'Puertos'                # esxi01 ya tiene el vmnic0 (los datos de las pruebas)
        importacion, analisis = self.comprueba({hoja: [
            ['Máquina *', 'Puerto *', 'Estado', 'Velocidad (Mb/s)', 'Es enlace (a mano)', 'Modo', 'VLAN de acceso',
             'VLANs permitidas'],
            ['ESXI01', 'VMNIC0', '', '', '', '', '', ''],                         # ya está: sin mirar mayúsculas
            ['esxi01', 'vmnic1', 'Conectado', '10000', 'Sí', 'Troncal', '', '1-3, 10'],
            ['esxi01', 'vmnic2', '', '', '', '', '', '1-5000'],
            ['esxi01', 'vmnic3', '', '', '', '', 5000, ''],
            ['esxi-que-no-esta', 'vmnic0', '', '', '', '', '', ''],
            ['esxi01', 'vmnic1', '', '', '', '', '', ''],                         # dos veces en el fichero
            ['esxi01', 'vmnic4', 'Roto', '', '', '', '', ''],
        ]})
        self.assertEqual(self.estados(analisis, hoja), ['existe', 'nueva', 'error', 'error', 'error', 'error', 'error'])
        _, _, vlans, acceso, maquina, repetida, estado = self.errores(analisis, hoja)
        self.assertIn('VLANs permitidas: «1-5000»: las VLANs van de 1 a 4094.', vlans)
        self.assertIn('VLAN de acceso', acceso)
        self.assertIn('no hay ninguna máquina que se llame «esxi-que-no-esta»', maquina)
        self.assertIn('Repetida en el fichero: el puerto «esxi01 · vmnic1»', repetida)
        self.assertIn('«Roto» no es ninguno de estos', estado)
        self.importa(importacion)
        nuevo = PuertoRed.objects.get(maquina=self.d.esxi, puerto='vmnic1')
        self.assertEqual((nuevo.estado, nuevo.velocidad, nuevo.es_enlace_manual, nuevo.modo, nuevo.vlans_permitidas,
                          nuevo.visto_por_ultima_vez), ('conectado', 10000, True, 'troncal', [1, 2, 3, 10], None))
        self.assertEqual(eventos(nuevo)[0]['motivo'], f'Importación ({importacion.fichero})')

    def test_lo_que_crea_una_hoja_anterior_del_mismo_fichero(self):
        """El switch nuevo de su hoja, sus puertos de la hoja «Puertos» y, con ellos, su tabla de MACs y sus enlaces
        (aunque cada hoja los escriba con otras mayúsculas)."""
        hojas = {
            'Enlaces': [CABECERA_ENLACES,
                        ['sw-core', 'Gi1/0/1', 'sw-nuevo', 'GI1/0/1', 'Fibra'],
                        ['sw-nuevo', '', 'SW-NUEVO', '', '']],
            'Tabla de MACs de switch': [CABECERA_MACS,
                                        ['sw-nuevo', 'gi1/0/2', '02:00:00:00:13:01', 10, '01/11/2026 10:00'],
                                        ['sw-nuevo', 'Gi1/0/9', '02:00:00:00:13:02', '', '']],
            'Puertos': [['Máquina *', 'Puerto *', 'Modo'],
                        ['SW-NUEVO', 'Gi1/0/1', 'Troncal'], ['sw-nuevo', 'Gi1/0/2', ''], ['sw-core', 'Gi1/0/1', '']],
            'Switch': [['Nombre *'], ['sw-nuevo']],
        }
        _, analisis = self.comprueba(hojas)
        self.assertEqual([h.titulo for h in analisis.hojas], ['Switch', 'Puertos', 'Tabla de MACs de switch', 'Enlaces'])
        self.assertEqual(self.estados(analisis, 'Puertos'), ['nueva'] * 3)
        self.assertEqual(self.estados(analisis, 'Tabla de MACs de switch'), ['nueva', 'error'])
        self.assertIn('Puerto: «sw-nuevo» no tiene el puerto «Gi1/0/9»',
                      self.errores(analisis, 'Tabla de MACs de switch')[1])
        self.assertEqual(self.estados(analisis, 'Enlaces'), ['nueva', 'error'])
        self.assertIn('un enlace une dos equipos distintos', self.errores(analisis, 'Enlaces')[1])
        importacion, analisis = self.comprueba(pruebas_importar.sin_las_malas(hojas, analisis))
        resultado = self.importa(importacion)
        self.assertEqual(resultado['errores'], 0)
        nuevo = Maquina.objects.get(nombre='sw-nuevo')
        vista = MacVista.objects.get(mac='02:00:00:00:13:01')
        self.assertEqual((vista.switch, vista.puerto.puerto, vista.origen), (nuevo, 'Gi1/0/2', 'plantilla'))
        enlace = Enlace.objects.get(equipo_b=nuevo)
        self.assertEqual((enlace.puerto_a.maquina, enlace.puerto_a.puerto, enlace.puerto_b.puerto, enlace.medio),
                         (self.core, 'Gi1/0/1', 'Gi1/0/1', 'fibra'))
        self.assertEqual(self.enlaces(enlace.puerto_a), [True])        # entre dos switches: es enlace


class TablaDeMacs(ConPlantillas):
    HOY = local(2026, 11, 22, 10, 15)           # antes de mediodía

    def test_la_fecha(self):
        """Vacía, ahora; con solo el día, a las 12:00, y si es hoy, la hora de la importación (nunca en el futuro); con
        la hora, esa. Una fecha de Excel sin hora es solo el día."""
        hoja = 'Tabla de MACs de switch'
        filas = [CABECERA_MACS,
                 ['sw-planta1', 'Gi1/0/12', '02:00:00:00:12:01', 10, ''],
                 ['sw-planta1', 'Gi1/0/12', '02:00:00:00:12:02', 10, '21/11/2026'],
                 ['sw-planta1', 'Gi1/0/12', '02:00:00:00:12:03', 10, '22/11/2026'],
                 ['sw-planta1', 'Gi1/0/5', '02:00:00:00:12:04', 10, '20/11/2026 08:05'],
                 ['sw-planta1', '', '02:00:00:00:12:05', '', datetime(2026, 11, 19)],
                 ['sw-planta1', '', '02:00:00:00:12:06', '', datetime(2026, 11, 18, 7, 45)],
                 ['sw-planta1', '', '02:00:00:00:12:07', '', '23/11/2026'],
                 ['sw-planta1', '', '02:00:00:00:12:08', '', '22/11/2026 18:00'],
                 ['sw-planta1', '', '02:00:00:00:12:09', '', 'ayer']]
        with mock.patch('django.utils.timezone.now', return_value=self.HOY):
            importacion, analisis = self.comprueba({hoja: filas})
            self.assertEqual(self.estados(analisis, hoja), ['nueva'] * 6 + ['error'] * 3)
            futuro, futuro_hoy, mala = self.errores(analisis, hoja)[6:]
            self.assertIn('Fecha: 23/11/2026 12:00 está en el futuro', futuro)
            self.assertIn('Fecha: 22/11/2026 18:00 está en el futuro', futuro_hoy)
            self.assertIn('Fecha: «ayer» no es una fecha', mala)
            self.importa(importacion)
        esperado = {'01': self.HOY, '02': local(2026, 11, 21, 12), '03': self.HOY, '04': local(2026, 11, 20, 8, 5),
                    '05': local(2026, 11, 19, 12), '06': local(2026, 11, 18, 7, 45)}
        vistas = {v.mac[-2:]: v for v in MacVista.objects.filter(mac__startswith='02:00:00:00:12')}
        self.assertEqual({mac: v.ultima_vez for mac, v in vistas.items()}, esperado)
        self.assertEqual({mac: v.primera_vez for mac, v in vistas.items()}, esperado)
        self.assertEqual({v.origen for v in vistas.values()}, {'plantilla'})
        self.assertEqual((vistas['04'].puerto, vistas['05'].puerto, vistas['05'].vlan), (self.planta_5, None, None))

    def test_hoy_por_la_tarde_tambien_la_hora_de_la_importacion(self):
        tarde = local(2026, 11, 22, 17, 40)
        with mock.patch('django.utils.timezone.now', return_value=tarde):
            importacion, _ = self.comprueba({'Tabla de MACs de switch': [
                CABECERA_MACS, ['sw-planta1', '', '02:00:00:00:12:01', '', '22/11/2026']]})
            self.importa(importacion)
        self.assertEqual(MacVista.objects.get(mac='02:00:00:00:12:01').ultima_vez, tarde)

    def test_la_fecha_con_su_desfase(self):
        """La Fecha, también con su desfase (así se exporta la hora que se repite al volver al horario de invierno):
        el instante exacto. Sin desfase, la hora que se salta al pasar al de verano es un error."""
        madrid = ZoneInfo('Europe/Madrid')
        with self.settings(TIME_ZONE='Europe/Madrid'), timezone.override(madrid):
            importacion, analisis = self.comprueba({'Tabla de MACs de switch': [
                CABECERA_MACS, ['sw-planta1', '', '02:00:00:00:12:07', '', '25/10/2026 02:30 +01:00'],
                ['sw-planta1', '', '02:00:00:00:12:08', '', '29/03/2026 02:30']]})
            buena, mala = self.filas(analisis, 'Tabla de MACs de switch')
            self.assertEqual(mala.errores, ['Fecha: 29/03/2026 02:30 no existe en la hora de aquí: es la hora que se '
                                            'salta al pasar al horario de verano'])
            self.assertEqual(buena.datos['objeto'].ultima_vez, datetime(2026, 10, 25, 1, 30, tzinfo=UTC))

    def test_dia_y_hora(self):
        self.assertEqual(dia_y_hora('21/11/2026 9:30'), (datetime(2026, 11, 21).date(), datetime(1, 1, 1, 9, 30).time()))
        self.assertEqual(dia_y_hora('2026-11-21'), (datetime(2026, 11, 21).date(), None))
        self.assertEqual(dia_y_hora(datetime(2026, 11, 21, 9, 29, 59, 999000))[1], datetime(1, 1, 1, 9, 30).time())
        self.assertEqual(dia_y_hora('21/11/2026 00:00')[1], datetime(1, 1, 1).time())     # escrita, es esa hora
        self.assertEqual(dia_y_hora(46347.5), (datetime(2026, 11, 21).date(), datetime(1, 1, 1, 12).time()))
        with self.assertRaises(Invalido):
            dia_y_hora('32/11/2026')

    def test_la_que_ya_esta_pone_al_dia_cuando_se_vio(self):
        def vista(mac, **extra):
            return MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac=mac, vlan=10, origen='snmp',
                                           primera_vez=local(2026, 11, 10, 9), ultima_vez=local(2026, 11, 15, 9),
                                           **extra)
        despues, antes, entre = vista('02:00:00:00:12:01'), vista('02:00:00:00:12:02'), vista('02:00:00:00:12:03')
        hoja = 'Tabla de MACs de switch'
        importacion, analisis = self.comprueba({hoja: [
            CABECERA_MACS,
            ['sw-planta1', 'Gi1/0/12', '02-00-00-00-12-01', 10, '20/11/2026 09:00'],     # más reciente
            ['sw-planta1', 'gi1/0/12', '0200.0000.1202', 10, '01/11/2026 10:00'],         # más antigua
            ['sw-planta1', 'Gi1/0/12', '02:00:00:00:12:03', 10, '12/11/2026 10:00'],      # entre las dos
            ['sw-planta1', 'Gi1/0/12', '02:00:00:00:12:01', 20, '20/11/2026 09:00'],      # en otra VLAN: otra
            ['sw-planta1', '', '02:00:00:00:12:01', 10, '20/11/2026 09:00'],              # sin puerto: otra
        ]})
        self.assertEqual(self.estados(analisis, hoja), ['existe'] * 3 + ['nueva'] * 2)
        reciente, antigua, sin_cambio = self.filas(analisis, hoja)[:3]
        self.assertEqual(reciente.avisos, ['Ya estaba vista: se pone al día cuándo se vio (20/11/2026 09:00).'])
        self.assertEqual(antigua.avisos, ['Ya estaba vista: se pone al día cuándo se vio (01/11/2026 10:00).'])
        self.assertEqual(sin_cambio.avisos, [])
        self.importa(importacion)
        for v in (despues, antes, entre):
            v.refresh_from_db()
        self.assertEqual((despues.primera_vez, despues.ultima_vez), (local(2026, 11, 10, 9), local(2026, 11, 20, 9)))
        self.assertEqual((antes.primera_vez, antes.ultima_vez), (local(2026, 11, 1, 10), local(2026, 11, 15, 9)))
        self.assertEqual((entre.primera_vez, entre.ultima_vez), (local(2026, 11, 10, 9), local(2026, 11, 15, 9)))
        self.assertEqual({v.origen for v in (despues, antes, entre)}, {'snmp'})           # el origen se queda
        self.assertEqual(MacVista.objects.filter(mac='02:00:00:00:12:01').count(), 3)
        # la última vez no cuenta como cambio en el historial; la primera, sí
        self.assertEqual([e['accion'] for e in eventos(despues)], ['Alta'])
        self.assertEqual(eventos(antes)[0]['motivo'], f'Importación ({importacion.fichero})')

    def test_ida_y_vuelta(self):
        """Lo exportado ya está; en una base sin ellas vuelve igual. La primera vez y de dónde llegó solo se exportan;
        la Fecha, test_ida_y_vuelta_la_fecha_al_minuto."""
        MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:01', vlan=10,
                                comentarios='Puesto 12', primera_vez=local(2026, 11, 1, 9),
                                ultima_vez=local(2026, 11, 20, 10, 30, 45))
        MacVista.objects.create(switch=self.planta, mac='02:00:00:00:01:01', primera_vez=local(2026, 11, 1, 9),
                                ultima_vez=local(2026, 11, 2, 9), origen='snmp')
        titulo, filas = self.exportado(VISTAS)
        self.assertEqual(titulo, 'Tabla de MACs de switch')
        self.assertEqual(sorted(self.columna(filas, 'Puerto'), key=str), ['Gi1/0/12', None])     # sin su switch
        _, analisis = self.comprueba({titulo: filas})
        self.assertEqual(self.estados(analisis, titulo), ['existe', 'existe'])
        campos = ['switch__nombre', 'puerto__puerto', 'mac', 'vlan', 'comentarios']
        antes = sorted(MacVista.objects.values_list(*campos), key=str)
        MacVista.objects.all().delete()
        importacion, _ = self.comprueba({titulo: self.sin_ids(filas)})
        self.importa(importacion)
        self.assertEqual(sorted(MacVista.objects.values_list(*campos), key=str), antes)
        self.assertEqual({v.origen for v in MacVista.objects.all()}, {'plantilla'})

    # la exportación escribe las fechas en la hora de aquí (importacion/exportar.py, Valores.texto) y la Fecha se
    # lee en la hora de aquí: vuelve igual, sin los segundos (también en importacion/tests_global.py, IdaYVuelta, que
    # compara conexiones.MacVista.ultima_vez al minuto). Con la zona fijada: en UTC pasaría también sin la hora de aquí.
    @override_settings(TIME_ZONE='Europe/Madrid')
    def test_ida_y_vuelta_la_fecha_al_minuto(self):
        """La Fecha exportada vuelve como la última vez vista, igual salvo los segundos."""
        cuando = {'02:00:00:00:01:01': local(2026, 11, 20, 10, 30, 45), '02:00:00:00:01:02': local(2026, 7, 2, 9, 5)}
        for mac, ultima in cuando.items():
            MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac=mac, vlan=10,
                                    primera_vez=local(2026, 6, 1, 9), ultima_vez=ultima)
        titulo, filas = self.exportado(VISTAS)
        MacVista.objects.all().delete()
        importacion, _ = self.comprueba({titulo: self.sin_ids(filas)})
        self.importa(importacion)
        self.assertEqual(dict(MacVista.objects.values_list('mac', 'ultima_vez')),
                         {mac: ultima.replace(second=0) for mac, ultima in cuando.items()})

    def test_solo_la_tabla_de_macs_pone_al_dia_lo_que_ya_esta(self):
        """En «Solo altas», una fila que ya está solo la toca la regla cuya fila lo pide (datos['completa']: la tabla
        de MACs); el completa() de las demás es lo que añade una fila que cambia («Altas y cambios»)."""
        PuertoRed.objects.filter(pk=self.planta_12.pk).update(descripcion='La de antes')
        with mock.patch.object(ReglaPuertoRed, 'completa', create=True) as otra:
            importacion, analisis = self.comprueba({'Puertos': [['Máquina *', 'Puerto *', 'Descripción'],
                                                                ['sw-planta1', 'gi1/0/12', 'Otra']]})
            self.assertEqual(self.estados(analisis, 'Puertos'), ['existe'])
            self.importa(importacion)
        otra.assert_not_called()
        self.assertEqual(PuertoRed.objects.get(pk=self.planta_12.pk).descripcion, 'La de antes')

    def test_errores(self):
        hoja = 'Tabla de MACs de switch'
        _, analisis = self.comprueba({hoja: [
            CABECERA_MACS,
            ['sw-planta1', 'Gi1/0/47', '02:00:00:00:12:01', 10, ''],          # ese puerto es del otro switch
            ['sw-planta1', 'sw-planta1 · Gi1/0/12', '02:00:00:00:12:01', 10, ''],       # como sale en la web
            ['sw-que-no-esta', '', '02:00:00:00:12:01', '', ''],
            ['sw-planta1', '', 'no-es-una-mac', '', ''],
            ['sw-planta1', '', '02:00:00:00:12:02', 5000, ''],
            ['sw-planta1', 'Gi1/0/12', '02:00:00:00:12:01', 10, ''],          # dos veces en el fichero
        ]})
        self.assertEqual(self.estados(analisis, hoja), ['error', 'nueva', 'error', 'error', 'error', 'error'])
        otro, _, switch, mac, vlan, repetida = self.errores(analisis, hoja)
        self.assertIn('Puerto: «sw-planta1» no tiene el puerto «Gi1/0/47»', otro)
        self.assertIn('no hay ninguna máquina que se llame «sw-que-no-esta»', switch)
        self.assertIn('no es una MAC', mac)
        self.assertIn('VLAN', vlan)
        self.assertIn('Repetida en el fichero: la MAC vista', repetida)


class Enlaces(ConPlantillas):
    def test_importar_al_reves_ya_esta(self):
        Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta, puerto_b=self.planta_48,
                              medio='fibra', origen='lldp')
        hoja = 'Enlaces'
        importacion, analisis = self.comprueba({hoja: [
            CABECERA_ENLACES,
            ['sw-planta1', 'Gi1/0/48', 'sw-core', 'gi1/0/48', ''],          # ya está, con A y B al revés
            ['sw-core', 'Gi1/0/10', 'tel-0012', 'LAN', 'Cobre'],
            ['tel-0012', 'lan', 'sw-core', 'Gi1/0/10', ''],                  # la misma, al revés, en el fichero
            ['sw-core', 'Gi1/0/47', 'sw-planta1', 'Gi1/0/12', ''],
            ['sw-core', 'Gi1/0/47', 'tel-0012', '', ''],                     # el mismo puerto en otro enlace del fichero
            ['sw-planta1', 'Gi1/0/48', 'tel-0012', '', ''],                  # ese puerto ya está en otro enlace
            ['sw-core', '', 'sw-core', '', ''],
            ['sw-core', 'Gi1/0/12', 'sw-planta1', '', ''],                   # ese puerto es del otro equipo
            ['sw-core', '', 'fw-que-no-esta', '', ''],
            ['sw-core', '', 'sw-planta1', '', 'Satélite'],
        ]})
        self.assertEqual(self.estados(analisis, hoja), ['existe', 'nueva', 'error', 'nueva', *['error'] * 6])
        ya_esta = self.filas(analisis, hoja)[0]
        self.assertEqual(ya_esta.por, 'los mismos equipos y puertos')
        _, _, al_reves, _, puerto_dos_veces, ocupado, el_mismo, otro_equipo, no_esta, medio = self.errores(analisis, hoja)
        self.assertIn('Repetida en el fichero: el enlace', al_reves)
        self.assertIn('Repetida en el fichero: el puerto «sw-core · Gi1/0/47»', puerto_dos_veces)
        self.assertIn('Ese puerto ya está en otro enlace', ocupado)
        self.assertIn('Un enlace une dos equipos distintos.', el_mismo)
        self.assertIn('Puerto A: «sw-core» no tiene el puerto «Gi1/0/12»', otro_equipo)
        self.assertIn('no hay ninguna máquina que se llame «fw-que-no-esta»', no_esta)
        self.assertIn('«Satélite» no es ninguno de estos', medio)
        self.importa(importacion)
        nuevos = Enlace.objects.filter(origen='plantilla')
        self.assertEqual(sorted((e.puerto_a.puerto, e.puerto_b.puerto, e.medio) for e in nuevos),
                         [('Gi1/0/10', 'LAN', 'cobre'), ('Gi1/0/47', 'Gi1/0/12', '')])
        self.assertEqual(Enlace.objects.get(puerto_a=self.core_48).origen, 'lldp')     # el que estaba, igual

    def test_ida_y_vuelta(self):
        """Lo exportado ya está; en una base sin ellos vuelve igual, con origen «Plantilla» (de dónde llegó y cuándo se vio
        solo se exportan)."""
        Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta, puerto_b=self.planta_48,
                              medio='fibra', origen='lldp', ultima_vez=timezone.now() - timedelta(days=1))
        Enlace.objects.create(equipo_a=self.telefono, equipo_b=self.core, puerto_b=self.core_10,
                              comentarios='Detrás, el PC del puesto 12')
        Enlace.objects.create(equipo_a=self.d.esxi, equipo_b=self.planta, medio='cobre')
        titulo, filas = self.exportado(ENLACES)
        self.assertEqual(titulo, 'Enlaces')
        self.assertIn('Gi1/0/48', self.columna(filas, 'Puerto A'))           # el puerto, sin su equipo
        _, analisis = self.comprueba({titulo: filas})
        self.assertEqual(self.estados(analisis, titulo), ['existe'] * 3)
        campos = ['equipo_a__nombre', 'puerto_a__puerto', 'equipo_b__nombre', 'puerto_b__puerto', 'medio', 'comentarios']
        antes = sorted(Enlace.objects.values_list(*campos), key=str)
        Enlace.objects.all().delete()
        importacion, _ = self.comprueba({titulo: self.sin_ids(filas)})
        self.importa(importacion)
        self.assertEqual(sorted(Enlace.objects.values_list(*campos), key=str), antes)
        self.assertEqual(set(Enlace.objects.values_list('origen', 'ultima_vez')), {('plantilla', None)})


class Permisos(ConPlantillas):
    def test_uso_diario_importa_puertos_y_enlaces_pero_no_la_tabla_de_macs(self):
        """Como en la web. (La página de importar aún es de la administración: aquí, con is_staff.)"""
        diario = self.usuario_con_grupo('Uso diario')
        diario.is_staff = True
        diario.save()
        self.client.force_login(diario)
        for hoja, filas in (('Puertos', [['Máquina *', 'Puerto *'], ['sw-core', 'Gi1/0/1']]),
                            ('Enlaces', [CABECERA_ENLACES, ['sw-core', '', 'tel-0012', '', '']]),
                            ('Tabla de MACs de switch', [CABECERA_MACS, ['sw-core', '', '02:00:00:00:12:01', '', '']])):
            with self.subTest(hoja):
                _, analisis = self.comprueba({hoja: filas})
                fila, = self.filas(analisis, hoja)
                if hoja == 'Tabla de MACs de switch':
                    self.assertEqual(fila.errores, ['No tienes permiso para dar de alta MACs vistas.'])
                else:
                    self.assertEqual((fila.estado, fila.errores), ('nueva', []))


class Descarga(ConPlantillas):
    def test_plantillas(self):
        for clave, hoja in (('puertos', 'Puertos'), ('tabla-de-macs', 'Tabla de MACs de switch'), ('enlaces', 'Enlaces')):
            with self.subTest(clave):
                wb = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantilla', args=[clave])).content))
                self.assertEqual(wb.sheetnames, ['Léeme', hoja, 'Listas'])
        hoja = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantilla', args=['tabla-de-macs'])).content))[
            'Tabla de MACs de switch']
        titulos = [c.value for c in hoja[1]]
        self.assertIn('Fecha', titulos)
        # la Fecha y las VLANs, como texto: Excel no las convierte (un «1-3» no se vuelve una fecha)
        letra = hoja.cell(1, titulos.index('Fecha') + 1).column_letter
        self.assertEqual(hoja.column_dimensions[letra].number_format, '@')
