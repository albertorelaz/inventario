"""
Pruebas del software que apunta la lectura SNMP en el Excel:
- en la web, «Alta automática», «Origen» y «Última vez visto» solo se exportan: se reconocen y no se leen (lo
  importado es como lo escrito a mano: Importación, sin última vez), y lo exportado vuelve «Ya está» sin cambiar;
- importa_global (y al sobrescribir) los lee, y lo que no vale se guarda como en la web, con su aviso;
- la columna «Software» de la hoja «Máquinas» sale sin lo que dio de alta la lectura (está entero en la hoja
  «Software instalado»);
- un nombre leído que parece una fórmula sale como texto en el Excel y con su apóstrofo delante en el CSV;
- exporta_global renombra lo que dio de alta la lectura sin la nota «Se llamaba…»: así se sigue quitando solo.
Todo con datos inventados.
"""
import csv
import io
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from django.db import transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from aplicaciones.models import OrigenSoftware, Software, SoftwareInstalado
from escaner.snmp.software import huerfanos
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from . import exportar, proceso
from .management.commands.exporta_global import _apana
from .tests import excel_con
from .tests_cambios import Cambios

A_MANO, IMPORTACION, AUTOMATICO = OrigenSoftware.A_MANO, OrigenSoftware.IMPORTACION, OrigenSoftware.AUTOMATICO
CATALOGO = ['Nombre *', 'Versión', 'Alta automática']
INSTALADO = ['Máquina *', 'Software *', 'Versión', 'Origen', 'Última vez visto']


def csv_de(texto):
    """Las filas de un CSV exportado (con «;»)."""
    return list(csv.reader(io.StringIO(texto, newline=''), delimiter=';'))


class EnLaWeb(Cambios):
    def test_solo_se_exportan(self):
        """Lo importado en la web es como lo escrito a mano, diga lo que diga «Alta automática», y su instalación,
        Importación y sin última vez: esas columnas se reconocen y no se leen."""
        importacion, analisis = self.sube({
            'Software': [CATALOGO, ['paquete-de-ejemplo', '1.2-3', 'Sí']],
            'Software instalado': [INSTALADO, [self.d.vm.nombre, 'paquete-de-ejemplo', '1.2-3', 'Automático',
                                               '30/11/2026 10:15']]}, cambios=False)
        self.assertEqual({h.titulo: (h.hoja.sobran, h.hoja.no_se_leen) for h in analisis.hojas},
                         {'Software': ([], ['Alta automática']),
                          'Software instalado': ([], ['Origen', 'Última vez visto'])})
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['nueva', 'nueva'])
        self.assertFalse([a for h in analisis.hojas for f in h.filas for a in f.avisos
                          if a.startswith(('Alta automática', 'Origen', 'Última vez visto'))])
        self.importa(importacion)
        instalado = SoftwareInstalado.objects.get(software__nombre='paquete-de-ejemplo')
        self.assertEqual((instalado.software.automatico, instalado.origen, instalado.ultima_vez),
                         (False, IMPORTACION, None))

    def test_lo_exportado_ya_esta(self):
        """El catálogo y el software instalado de una máquina, exportados y vueltos a importar en «Altas y cambios»:
        «Ya está», y lo que dio de alta y apuntó la lectura sigue como estaba (sus columnas no cambian nada)."""
        paquete = Software.objects.create(nombre='paquete-de-ejemplo', version='1.2-3', automatico=True)
        visto = timezone.now().replace(second=0, microsecond=0)
        fila = SoftwareInstalado.objects.create(maquina=self.d.vm, software=paquete, origen=AUTOMATICO,
                                                ultima_vez=visto)
        catalogo = self.abre(url_de(Software, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        filas = csv_de(catalogo)
        alta = {f[1]: f[filas[0].index('Alta automática')] for f in filas[1:]}
        self.assertEqual((alta['paquete-de-ejemplo'], alta['Tomcat']), ('Sí', 'No'))
        instalado = self.abre(url_de(SoftwareInstalado, 'exportar') + f'?formato=csv&maquina={self.d.vm.pk}'
                              ).content.decode('utf-8-sig')
        filas = csv_de(instalado)
        self.assertEqual(filas[0][-2:], ['Origen', 'Última vez visto'])
        self.assertEqual(sorted((f[2], *f[-2:]) for f in filas[1:]),
                         [('Tomcat', 'A mano', ''),
                          ('paquete-de-ejemplo', 'Automático', f'{timezone.localtime(visto):%d/%m/%Y %H:%M}')])
        for texto, plantilla in ((catalogo, 'software'), (instalado, 'software-instalado')):
            with self.subTest(plantilla):
                importacion, analisis = self.sube(csv_=texto, plantilla=plantilla)
                self.assertEqual({f.estado for f in self.filas(analisis)}, {'existe'})
                self.importa(importacion)
        fila.refresh_from_db()
        self.assertEqual((fila.software.automatico, fila.origen, fila.ultima_vez), (True, AUTOMATICO, visto))


class EnImportaGlobal(Cambios):
    def test_los_lee(self):
        """importa_global guarda lo que dicen: «Alta automática» (vacía, No), el Origen (por su texto o su valor) y la
        última vez visto como la exporta, con su desfase o con solo el día (a las 12:00)."""
        madrid = ZoneInfo('Europe/Madrid')
        with self.settings(TIME_ZONE='Europe/Madrid'), timezone.override(madrid):
            proceso.Analisis(excel_con({
                'Software': [CATALOGO, ['paquete-de-ejemplo', '1.2-3', 'Sí'], ['Herramienta de ejemplo', '2', '']],
                'Software instalado': [
                    INSTALADO,
                    [self.d.vm.nombre, 'paquete-de-ejemplo', '1.2-3', 'Automático', '30/11/2026 10:15'],
                    [self.d.vm.nombre, 'Herramienta de ejemplo', '2', 'A mano', ''],
                    [self.d.pc.nombre, 'paquete-de-ejemplo', '1.2-3', 'automatico', '2026-11-30T09:15:00Z'],
                    [self.d.esxi.nombre, 'paquete-de-ejemplo', '1.2-3', 'Automático', '30/11/2026']]}),
                grande=True).sin_errores()
            self.assertEqual(dict(Software.objects.filter(nombre__in=['paquete-de-ejemplo', 'Herramienta de ejemplo'])
                                  .values_list('nombre', 'automatico')),
                             {'paquete-de-ejemplo': True, 'Herramienta de ejemplo': False})
            filas = {(i.maquina_id, i.software.nombre): (i.origen, i.ultima_vez)
                     for i in SoftwareInstalado.objects.exclude(software=self.d.tomcat).select_related('software')}
            self.assertEqual(filas, {
                (self.d.vm.pk, 'paquete-de-ejemplo'): (AUTOMATICO, datetime(2026, 11, 30, 10, 15, tzinfo=madrid)),
                (self.d.vm.pk, 'Herramienta de ejemplo'): (A_MANO, None),
                (self.d.pc.pk, 'paquete-de-ejemplo'): (AUTOMATICO, datetime(2026, 11, 30, 9, 15, tzinfo=UTC)),
                (self.d.esxi.pk, 'paquete-de-ejemplo'): (AUTOMATICO, datetime(2026, 11, 30, 12, 0, tzinfo=madrid))})

    def test_lo_que_no_vale_avisa(self):
        """Lo que no vale no para la fila: se guarda como en la web (No, Importación, sin última vez), con su aviso.
        También la hora que se salta al pasar al horario de verano."""
        madrid = ZoneInfo('Europe/Madrid')
        with self.settings(TIME_ZONE='Europe/Madrid'), timezone.override(madrid):
            analisis = proceso.Analisis(excel_con({
                'Software': [CATALOGO, ['paquete-de-ejemplo', '1.2-3', 'Quizá']],
                'Software instalado': [INSTALADO,
                                       [self.d.vm.nombre, 'paquete-de-ejemplo', '1.2-3', 'Inventado', 'ayer'],
                                       [self.d.pc.nombre, 'paquete-de-ejemplo', '1.2-3', '', '29/03/2026 02:30']]}),
                grande=True)
            analisis.sin_errores()
        catalogo, = (f for h in analisis.hojas if h.titulo == 'Software' for f in h.filas)
        self.assertIn('Alta automática: «Quizá» no es Sí ni No; se guarda No.', catalogo.avisos)
        en_la_vm, en_el_pc = (f for h in analisis.hojas if h.titulo == 'Software instalado' for f in h.filas)
        self.assertIn('Origen: «Inventado» no es ninguno de estos: A mano, Importación, Automático, Auditoría; se '
                      'guarda Importación.', en_la_vm.avisos)
        self.assertIn('Última vez visto: «ayer» no es una fecha (dd/mm/aaaa, con la hora si se sabe: dd/mm/aaaa '
                      'hh:mm); se guarda vacía.', en_la_vm.avisos)
        self.assertIn('Última vez visto: 29/03/2026 02:30 no existe en la hora de aquí: es la hora que se salta al '
                      'pasar al horario de verano; se guarda vacía.', en_el_pc.avisos)
        self.assertFalse(Software.objects.get(nombre='paquete-de-ejemplo').automatico)
        self.assertEqual(sorted(SoftwareInstalado.objects.filter(software__nombre='paquete-de-ejemplo')
                                .values_list('origen', 'ultima_vez')), [(IMPORTACION, None), (IMPORTACION, None)])


class LaHojaMaquinas(PruebaWeb):
    def test_sin_lo_que_dio_de_alta_la_lectura(self):
        """La columna «Software» de la hoja «Máquinas» sale sin lo que dio de alta la lectura (en un servidor son
        cientos y no cabrían en una celda); lo del catálogo escrito a mano sale, lo apuntara quien lo apuntara."""
        paquetes = Software.objects.bulk_create([Software(nombre=f'paquete-de-ejemplo-{n}', version='1.0-1',
                                                          automatico=True) for n in range(3)])
        SoftwareInstalado.objects.bulk_create([SoftwareInstalado(maquina=self.d.vm, software=s, origen=AUTOMATICO)
                                               for s in paquetes])
        java = Software.objects.create(nombre='Java', version='21')
        SoftwareInstalado.objects.create(maquina=self.d.vm, software=java, origen=AUTOMATICO)
        filas = csv_de(self.abre(reverse('maquinas:maquina_exportar') + '?formato=csv').content.decode('utf-8-sig'))
        nombre, software = filas[0].index('Nombre *'), filas[0].index('Software')
        self.assertEqual({f[nombre]: f[software] for f in filas[1:]}[self.d.vm.nombre], 'Java 21, Tomcat 9.0.85')
        # sin pedirlo antes (una sola máquina), igual
        suelta = Maquina.objects.get(pk=self.d.vm.pk)
        self.assertEqual(exportar.Valores(None)._software(suelta), 'Java 21, Tomcat 9.0.85')
        # en su hoja, todo
        self.assertEqual(SoftwareInstalado.objects.filter(maquina=self.d.vm).count(), 5)


class SinFormulas(PruebaWeb):
    def test_un_nombre_leido_que_parece_una_formula(self):
        """Lo que da de alta la lectura viene de la máquina: un nombre que empieza por «=» o una versión por «-» salen
        como texto en el Excel (las hojas «Software» y «Software instalado») y con su apóstrofo delante en el CSV."""
        formula = Software.objects.create(nombre='=1+1', version='-1', automatico=True)
        SoftwareInstalado.objects.create(maquina=self.d.vm, software=formula, origen=AUTOMATICO,
                                         desde=date(2026, 11, 2), ultima_vez=timezone.now())
        for modelo in (Software, SoftwareInstalado):
            with self.subTest(modelo._meta.verbose_name):
                r = self.abre(url_de(modelo, 'exportar') + '?formato=xlsx')
                hoja = load_workbook(io.BytesIO(r.content)).active
                celdas = [c for fila in hoja.iter_rows() for c in fila if str(c.value or '').startswith(('=', '-'))]
                self.assertEqual(sorted((c.value, c.data_type) for c in celdas), [('-1', 's'), ('=1+1', 's')])
                filas = csv_de(self.abre(url_de(modelo, 'exportar') + '?formato=csv').content.decode('utf-8-sig'))
                celdas = [c for fila in filas for c in fila]
                self.assertIn("'=1+1", celdas)
                self.assertIn("'-1", celdas)
                self.assertFalse([c for c in celdas if c.startswith(exportar.PELIGROSOS)])


class AlMigrar(TestCase):
    def test_renombrado_sin_nota(self):
        """exporta_global renombra lo que la importación no distinguiría (« (2)», con la nota «Se llamaba…»); lo que
        dio de alta la lectura, sin la nota: con comentarios ya no se quitaría solo del catálogo (huerfanos())."""
        Software.objects.create(nombre='Programa de ejemplo', version='1.0', automatico=True)
        leido = Software.objects.create(nombre='Programa de éjemplo', version='1.0', automatico=True)
        Software.objects.create(nombre='Herramienta de ejemplo', version='2')
        escrito = Software.objects.create(nombre='Herramienta de éjemplo', version='2')
        with transaction.atomic():
            _apana(lambda linea: None)
            leido.refresh_from_db()
            escrito.refresh_from_db()
            self.assertEqual((leido.nombre, leido.comentarios), ('Programa de éjemplo (2)', ''))
            self.assertIn(leido, huerfanos())
            self.assertEqual((escrito.nombre, escrito.comentarios),
                             ('Herramienta de éjemplo (2)', 'Se llamaba «Herramienta de éjemplo» (migración).'))
            transaction.set_rollback(True)
