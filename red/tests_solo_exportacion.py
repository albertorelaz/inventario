"""
Lo que solo sale al exportar (SOLO_EXPORTACION) de segmentos (Contenedor, Ocupación (%), Método de escaneo), rangos
(Direcciones, Segmento, Ocupación (%)) y puertos abiertos (Máquina, Primera y Última vez visto), con el motor de
exportar de importacion (exportar.filas): sus columnas en el Excel y en el CSV de cada lista, con su valor (las fechas
de los puertos, en la hora local), sin una consulta por fila (para_exportar después de con_lo_que_leen) y, al
volver a subir lo exportado, se leen como columnas que solo salen al exportar (no bloquean la hoja) y todo «Ya está».
Con datos inventados.
"""
import csv
import io
from datetime import datetime, timezone as dt_timezone

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from openpyxl import load_workbook

from escaner.models import EstadoSegmento
from importacion import exportar
from red import ocupacion
from importacion.plantillas import por_clave
from nucleo.ficha import url_de
from nucleo.pruebas import inet, red

from . import tests_importar_ips as ips       # por el módulo: con su clase aquí, se volverían a pasar sus pruebas
from .models import DireccionIP, PuertoAbierto, Rango, Segmento

VISTO = datetime(2026, 7, 1, 10, 30, tzinfo=dt_timezone.utc)        # en verano, Madrid va dos horas por delante


class SoloAlExportar(ips.ConImportar):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contenedor = Segmento.objects.create(red=red('10.30.0.0/16'), escanear=True)
        cls.escaneado = Segmento.objects.create(red=red('10.30.1.0/28'), escanear=True)
        EstadoSegmento.objects.create(segmento=cls.escaneado, metodo='arp')
        DireccionIP.objects.create(direccion=inet('10.30.1.10/28'))
        cls.rango = Rango.objects.create(inicio=inet('10.30.1.2/28'), fin=inet('10.30.1.5/28'), uso='reservado')
        DireccionIP.objects.create(direccion=inet('10.30.1.3/28'))
        cls.puerto = PuertoAbierto.objects.create(ip=cls.d.ip_vm, puerto=443, servicio='https', primera=VISTO,
                                                  ultima=VISTO)

    def xlsx(self, modelo, hoja):
        """{primera columna: {título: valor}} de la exportación en Excel de la lista."""
        r = self.abre(url_de(modelo, 'exportar') + '?formato=xlsx')
        filas = list(load_workbook(io.BytesIO(r.content))[hoja].iter_rows(values_only=True))
        return {f[1]: dict(zip(filas[0], f)) for f in filas[1:]}, r.content

    def csv(self, modelo):
        r = self.abre(url_de(modelo, 'exportar') + '?formato=csv')
        filas = list(csv.reader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))
        return {f[1]: dict(zip(filas[0], f)) for f in filas[1:]}

    def test_segmentos(self):
        excel, contenido = self.xlsx(Segmento, 'Segmentos')
        texto = self.csv(Segmento)
        # la /28, con dos IPs y el rango reservado; el contenedor, sin ocupación
        pct = ocupacion.resumen(self.escaneado)['pct_ocupado']
        self.assertGreater(pct, 0)
        for clave, columnas in (('10.30.0.0/16', ('Sí', None, 'Sus subsegmentos')),
                                ('10.30.1.0/28', ('No', pct, 'ARP y ping'))):
            with self.subTest(clave):
                fila = excel[clave]
                self.assertEqual((fila['Contenedor'], fila['Ocupación (%)'], fila['Método de escaneo']), columnas)
                fila = texto[clave]
                self.assertEqual((fila['Contenedor'], fila['Ocupación (%)'], fila['Método de escaneo']),
                                 tuple('' if x is None else str(x) for x in columnas))
        self.ya_esta(contenido, 'Segmentos', Segmento)

    def test_rangos(self):
        excel, contenido = self.xlsx(Rango, 'Rangos de IPs')
        fila, = [f for clave, f in excel.items() if str(clave).startswith('10.30.1.2')]
        self.assertEqual((fila['Direcciones'], fila['Segmento'], fila['Ocupación (%)']), (4, '10.30.1.0/28', 25))
        fila, = [f for clave, f in self.csv(Rango).items() if clave.startswith('10.30.1.2')]
        self.assertEqual((fila['Direcciones'], fila['Segmento'], fila['Ocupación (%)']), ('4', '10.30.1.0/28', '25'))
        self.ya_esta(contenido, 'Rangos de IPs', Rango)

    def test_puertos_en_la_hora_local(self):
        local = timezone.localtime(VISTO).strftime('%d/%m/%Y %H:%M')
        self.assertNotEqual(local, VISTO.strftime('%d/%m/%Y %H:%M'))        # la hora de Madrid, no la UTC
        excel, contenido = self.xlsx(PuertoAbierto, 'Puertos abiertos')
        fila, = [f for f in excel.values() if f['Dirección IP *'] == '10.20.0.145' and f['Puerto *'] == 443]
        self.assertEqual((fila['Máquina'], fila['Primera vez visto'], fila['Última vez visto']), ('srv-web', local, local))
        fila, = [f for f in self.csv(PuertoAbierto).values() if f['Dirección IP *'] == '10.20.0.145']
        self.assertEqual((fila['Máquina'], fila['Primera vez visto'], fila['Última vez visto']), ('srv-web', local, local))
        self.ya_esta(contenido, 'Puertos abiertos', PuertoAbierto)

    def ya_esta(self, contenido, hoja, modelo):
        """Lo exportado, otra vez subido: las columnas que solo salen al exportar no bloquean la hoja y todo «Ya
        está»."""
        _, analisis = self.comprueba(contenido=contenido)
        revisada = next(h for h in analisis.hojas if h.titulo == hoja)
        self.assertEqual(revisada.hoja.sobran, [])
        self.assertEqual({(f.estado, tuple(f.errores)) for f in revisada.filas}, {('existe', ())})
        self.assertEqual(len(revisada.filas), modelo.objects.count())

    def test_sin_una_consulta_por_fila(self):
        def consultas(clave, modelo):
            with CaptureQueriesContext(connection) as c:
                list(exportar.filas(por_clave(clave), modelo.objects.all()))
            return len(c)

        antes = {clave: consultas(clave, modelo) for clave, modelo in (
            ('segmentos', Segmento), ('rangos-de-ips', Rango), ('puertos-abiertos', PuertoAbierto))}
        for n in range(3, 13):
            Segmento.objects.create(red=red(f'10.31.{n}.0/24'), escanear=n % 2 == 0)
            Rango.objects.create(inicio=inet(f'10.31.{n}.10/24'), fin=inet(f'10.31.{n}.20/24'), uso='dhcp')
            ip = DireccionIP.objects.create(direccion=inet(f'10.31.{n}.5/24'), maquina=self.d.pc)
            PuertoAbierto.objects.create(ip=ip, puerto=22, primera=VISTO, ultima=VISTO)
        self.assertEqual({clave: consultas(clave, modelo) for clave, modelo in (
            ('segmentos', Segmento), ('rangos-de-ips', Rango), ('puertos-abiertos', PuertoAbierto))}, antes)
