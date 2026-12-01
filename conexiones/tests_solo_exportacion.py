"""
Lo que solo sale al exportar (SOLO_EXPORTACION) de los puertos de red (Visto por última vez), las MACs vistas (Primera
vez vista y Origen) y los enlaces (Origen y Última vez visto), con el motor de exportar de importacion
(exportar.filas): sus columnas en el Excel y en el CSV de cada lista, con su valor (las fechas, en la hora local,
como la Fecha de una MAC vista), sin una consulta por fila y, al volver a subir lo exportado, se leen como columnas
que solo salen al exportar (no bloquean la hoja) y todo «Ya está». Como red/tests_solo_exportacion.py. Con datos
inventados.
"""
import csv
import io
from datetime import datetime, timedelta, timezone as dt_timezone

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from openpyxl import load_workbook

from importacion import exportar
from importacion import tests as pruebas_importar
from importacion.plantillas import por_clave
from maquinas.models import CategoriaMaquina, Maquina
from nucleo.ficha import url_de

from .models import Enlace, MacVista, PuertoRed
from .tests_enlaces import ConRed

VISTO = datetime(2026, 7, 1, 10, 30, tzinfo=dt_timezone.utc)        # en verano, Madrid va dos horas por delante


def local(momento):
    """Como se escribe una fecha con su hora al exportar (la hora de aquí, sin los segundos)."""
    return timezone.localtime(momento).strftime('%d/%m/%Y %H:%M')


@override_settings(TIME_ZONE='Europe/Madrid')
class SoloAlExportar(ConRed):
    def setUp(self):
        super().setUp()
        PuertoRed.objects.filter(pk=self.core_48.pk).update(visto_por_ultima_vez=VISTO, estado='conectado')
        self.del_snmp = MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:31:01',
                                                vlan=10, origen='snmp', primera_vez=VISTO,
                                                ultima_vez=VISTO + timedelta(days=3, seconds=45))
        self.de_plantilla = MacVista.objects.create(switch=self.core, mac='02:00:00:00:31:02', origen='plantilla',
                                                    primera_vez=VISTO, ultima_vez=VISTO)
        self.de_lldp = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                             puerto_b=self.planta_48, medio='fibra', origen='lldp', ultima_vez=VISTO)
        self.a_mano = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_10, equipo_b=self.telefono,
                                            puerto_b=self.telefono_lan)

    def xlsx(self, modelo):
        """([{título: valor}] de cada fila, contenido) de la exportación en Excel de la lista."""
        r = self.abre(url_de(modelo, 'exportar') + '?formato=xlsx')
        filas = list(load_workbook(io.BytesIO(r.content)).active.iter_rows(values_only=True))
        return [dict(zip(filas[0], f)) for f in filas[1:]], r.content

    def csv(self, modelo):
        r = self.abre(url_de(modelo, 'exportar') + '?formato=csv')
        filas = list(csv.reader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))
        return [dict(zip(filas[0], f)) for f in filas[1:]]

    @staticmethod
    def una(filas, **donde):
        """La fila cuyas columnas tienen esos valores (por su título, sin el «*» de las obligatorias)."""
        fila, = [f for f in filas if all(f.get(t, f.get(f'{t} *')) == v for t, v in donde.items())]
        return fila

    def test_puertos(self):
        self.assertNotEqual(local(VISTO), VISTO.strftime('%d/%m/%Y %H:%M'))      # la hora de Madrid, no la UTC
        excel, contenido = self.xlsx(PuertoRed)
        self.assertEqual(self.una(excel, Máquina='sw-core', Puerto='Gi1/0/48')['Visto por última vez'], local(VISTO))
        self.assertIsNone(self.una(excel, Máquina='sw-core', Puerto='Gi1/0/47')['Visto por última vez'])
        texto = self.csv(PuertoRed)
        self.assertEqual(self.una(texto, Máquina='sw-core', Puerto='Gi1/0/48')['Visto por última vez'], local(VISTO))
        self.assertEqual(self.una(texto, Máquina='sw-core', Puerto='Gi1/0/47')['Visto por última vez'], '')
        self.ya_esta(contenido, 'Puertos', PuertoRed)

    def test_macs_vistas(self):
        excel, contenido = self.xlsx(MacVista)
        texto = self.csv(MacVista)
        for filas, sin in ((excel, None), (texto, '')):
            with self.subTest('csv' if sin == '' else 'xlsx'):
                fila = self.una(filas, MAC='02:00:00:00:31:01')
                self.assertEqual((fila['Primera vez vista'], fila['Origen'], fila['Fecha']),
                                 (local(VISTO), 'SNMP', local(self.del_snmp.ultima_vez)))
                fila = self.una(filas, MAC='02:00:00:00:31:02')
                self.assertEqual((fila['Primera vez vista'], fila['Origen'], fila['Puerto']),
                                 (local(VISTO), 'Plantilla', sin))
        # la Fecha, sin los segundos: al volver no pone al día cuándo se vio (ni avisa)
        self.ya_esta(contenido, 'Tabla de MACs de switch', MacVista)
        self.del_snmp.refresh_from_db()
        self.assertEqual((self.del_snmp.primera_vez, self.del_snmp.ultima_vez.second), (VISTO, 45))

    def test_enlaces(self):
        excel, contenido = self.xlsx(Enlace)
        texto = self.csv(Enlace)
        for filas, sin in ((excel, None), (texto, '')):
            with self.subTest('csv' if sin == '' else 'xlsx'):
                fila = self.una(filas, **{'Equipo B': 'sw-planta1'})
                self.assertEqual((fila['Origen'], fila['Última vez visto']), ('LLDP/CDP', local(VISTO)))
                fila = self.una(filas, **{'Equipo B': 'tel-0012'})
                self.assertEqual((fila['Origen'], fila['Última vez visto']), ('A mano', sin))
        self.ya_esta(contenido, 'Enlaces', Enlace)

    def ya_esta(self, contenido, hoja, modelo):
        """Lo exportado, otra vez subido: las columnas que solo salen al exportar no bloquean la hoja y todo «Ya
        está», sin avisos."""
        r = pruebas_importar.Importar.sube(self, contenido)
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        analisis = self.abre(r['Location']).context['analisis']
        revisada = next(h for h in analisis.hojas if h.titulo == hoja)
        self.assertEqual(revisada.hoja.sobran, [])
        self.assertEqual({(f.estado, tuple(f.errores), tuple(f.avisos)) for f in revisada.filas},
                         {('existe', (), ())})
        self.assertEqual(len(revisada.filas), modelo.objects.count())

    def test_sin_una_consulta_por_fila(self):
        claves = (('puertos', PuertoRed), ('tabla-de-macs', MacVista), ('enlaces', Enlace))

        def consultas(clave, modelo):
            with CaptureQueriesContext(connection) as c:
                list(exportar.filas(por_clave(clave), modelo.objects.all()))
            return len(c)

        antes = {clave: consultas(clave, modelo) for clave, modelo in claves}
        switch = CategoriaMaquina.objects.get(nombre='Switch')
        for n in range(3, 13):
            otro = Maquina.objects.create(nombre=f'sw-acceso-{n}', categoria=switch)
            suyo = PuertoRed.objects.create(maquina=self.core, puerto=f'Gi2/0/{n}', visto_por_ultima_vez=VISTO)
            del_otro = PuertoRed.objects.create(maquina=otro, puerto='Gi1/0/48')
            Enlace.objects.create(equipo_a=self.core, puerto_a=suyo, equipo_b=otro, puerto_b=del_otro, origen='lldp',
                                  ultima_vez=VISTO)
            MacVista.objects.create(switch=otro, puerto=del_otro, mac=f'02:00:00:00:32:{n:02x}', vlan=10,
                                    origen='snmp', primera_vez=VISTO, ultima_vez=VISTO)
        self.assertEqual({clave: consultas(clave, modelo) for clave, modelo in claves}, antes)
