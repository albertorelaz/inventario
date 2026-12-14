"""
Pruebas del software que da de alta en el catálogo la lectura SNMP (Software.automatico, escaner/snmp/software.py):
que el código de antes, que no conoce la columna, sigue creando software con la base ya migrada; y en la web, la
ficha de un programa en cientos de servidores (20 y el enlace a todos), la columna «Última vez visto» del software
instalado, el filtro «Alta automática», el nombre y la versión que no se cambian en el formulario, los desplegables de
software sin lo que dio de alta la lectura y la máquina y el software de lo que apuntó, que tampoco se cambian. El
software y las máquinas son inventados.
"""
from datetime import timedelta

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from maquinas.models import Maquina
from nucleo.ficha import hace
from nucleo.pruebas import PruebaWeb

from .models import OrigenSoftware, Software, SoftwareInstalado


class ConElCodigoDeAntes(TestCase):
    """actualizar.sh pasa las migraciones con los contenedores de antes en marcha: su código crea software sin la
    columna automatico (migración 0004), y la base le pone No (db_default). Sin él, no lo dejaría guardar."""

    def test_crea_software_sin_la_columna_que_no_conoce(self):
        campos = [f for f in Software._meta.concrete_fields if not f.primary_key and f.name != 'automatico']
        # como lo guarda Model.save() del código de antes: un INSERT con sus campos, sin el nuevo
        Software.objects._insert([Software(nombre='Programa de ejemplo', version='1.0')], fields=campos)
        self.assertIs(Software.objects.get(nombre='Programa de ejemplo').automatico, False)


class EnLaWeb(PruebaWeb):
    def setUp(self):
        super().setUp()
        self.tomcat9 = Software.objects.create(nombre='tomcat9', version='9.0.70-2', automatico=True)

    def en_servidores(self, desde, hasta, software=None, ultima_vez=None):
        """El software (tomcat9), apuntado por la lectura SNMP en los servidores srv-web-ejemplo-<desde..hasta>."""
        for n in range(desde, hasta):
            m = Maquina.objects.create(nombre=f'srv-web-ejemplo-{n:02d}', tipo='virtual')
            SoftwareInstalado.objects.create(maquina=m, software=software or self.tomcat9,
                                             origen=OrigenSoftware.AUTOMATICO, ultima_vez=ultima_vez or timezone.now())

    def test_la_ficha_ensena_20_y_el_enlace_a_todas(self):
        self.en_servidores(0, 21)
        Software.objects.filter(pk=self.tomcat9.pk).update(fin_soporte=timezone.localdate() - timedelta(days=1))
        r = self.abre(self.tomcat9.get_absolute_url())
        self.assertEqual((len(r.context['instalaciones']), r.context['n_instalaciones']), (20, 21))
        self.assertEqual(r.context['instalaciones'][0].maquina.nombre, 'srv-web-ejemplo-00')
        lista = reverse('aplicaciones:softwareinstalado_lista') + f'?software={self.tomcat9.pk}'
        self.assertContains(r, f'<a href="{lista}">Ver las 21</a>', html=True)
        self.assertContains(r, ': está en 21 máquinas.')
        self.assertContains(r, '<span class="badge bg-secondary-lt ms-2">21</span>', html=True)
        campos = {c['etiqueta']: c['valor'] for c in r.context['campos']}
        self.assertEqual(campos['Alta automática'], 'Sí')
        # con 20, todas y sin el enlace
        SoftwareInstalado.objects.filter(maquina__nombre='srv-web-ejemplo-20').delete()
        r = self.abre(self.tomcat9.get_absolute_url())
        self.assertEqual((len(r.context['instalaciones']), r.context['n_instalaciones']), (20, 20))
        self.assertNotContains(r, 'Ver las')

    def test_con_demasiadas_filas_no_se_exporta_y_pide_filtrar(self):
        """Con más de TOPE_EXPORTAR filas, «Exportar» con las columnas de la plantilla no monta el libro (entero en la
        memoria del servidor): vuelve a la lista, con sus filtros, y un aviso para filtrarla. «Lo que ves» no tiene
        este tope (escribe según lee y corta en 100.000)."""
        from unittest import mock
        self.en_servidores(0, 3)
        lista = reverse('aplicaciones:softwareinstalado_lista')
        exportar = reverse('aplicaciones:softwareinstalado_exportar')
        filtro = f'software={self.tomcat9.pk}'
        todas = [True, True, True]
        with mock.patch('nucleo.vistas.TOPE_EXPORTAR', 2):
            for formato in ('xlsx', 'csv'):
                with self.subTest(formato):
                    r = self.client.get(f'{exportar}?{filtro}&formato={formato}', follow=True)
                    self.assertRedirects(r, f'{lista}?{filtro}')
                    self.assertContains(r, 'Son 3 filas y se exportan como mucho 2 de una vez: filtra la lista (por '
                                           'ejemplo, por máquina) y vuelve a exportar.')
            texto = self.abre(f'{lista}?{filtro}&exportar=csv').content.decode('utf-8-sig')
            self.assertEqual([f'srv-web-ejemplo-{n:02d}' in texto for n in range(3)], todas)
            # con 2, el fichero
            SoftwareInstalado.objects.filter(maquina__nombre='srv-web-ejemplo-02').delete()
            texto = self.abre(f'{exportar}?{filtro}&formato=csv').content.decode('utf-8-sig')
            self.assertEqual([f'srv-web-ejemplo-{n:02d}' in texto for n in range(3)], [True, True, False])

    def test_las_consultas_de_la_ficha_no_crecen(self):
        url = self.tomcat9.get_absolute_url()

        def consultas():
            self.abre(url)
            with CaptureQueriesContext(connection) as capturadas:
                self.abre(url)
            return len(capturadas.captured_queries)

        self.en_servidores(0, 3)
        antes = consultas()
        self.en_servidores(3, 30)
        self.assertEqual(consultas(), antes)

    def test_la_lista_dice_cuando_se_vio_por_ultima_vez(self):
        visto = timezone.now() - timedelta(days=2)
        self.en_servidores(0, 1, ultima_vez=visto)
        otro = Software.objects.create(nombre='tomcat9', version='9.0.43-1', automatico=True)
        self.en_servidores(1, 2, software=otro)
        url = reverse('aplicaciones:softwareinstalado_lista')
        r = self.abre(url + '?q=tomcat9')
        self.assertEqual([c.name for c in r.context['table'].columns],
                         ['software', 'maquina', 'origen', 'desde', 'ultima_vez', 'ver'])
        self.assertContains(r, 'Última vez visto')
        self.assertContains(r, f'<span title="{timezone.localtime(visto):%d/%m/%Y %H:%M}">{hace(visto)}</span>',
                            html=True)
        # lo escrito a mano no tiene: «—»
        self.assertEqual(self.abre(url + f'?software={self.d.tomcat.pk}').context['table'].rows[0]
                         .get_cell('ultima_vez'), '—')
        # por el software: su nombre y su versión
        filas = self.abre(url + '?q=tomcat9&sort=software').context['table'].rows
        self.assertEqual([str(f.record.software) for f in filas], ['tomcat9 9.0.43-1', 'tomcat9 9.0.70-2'])

    def test_el_filtro_alta_automatica(self):
        url = reverse('aplicaciones:software_lista')
        self.assertEqual(list(self.abre(url + '?automatico=true').context['filter'].qs), [self.tomcat9])
        escritos = list(self.abre(url + '?automatico=false').context['filter'].qs)
        self.assertIn(self.d.tomcat, escritos)
        self.assertNotIn(self.tomcat9, escritos)

    def test_su_nombre_y_su_version_no_se_cambian(self):
        url = reverse('aplicaciones:software_editar', args=[self.tomcat9.pk])
        formulario = self.abre(url).context['form']
        self.assertTrue(formulario.fields['nombre'].disabled and formulario.fields['version'].disabled)
        self.assertIn('Lo dio de alta la lectura SNMP', formulario.fields['nombre'].help_text)
        r = self.client.post(url, {'nombre': 'Apache Tomcat', 'version': '9', 'comentarios': 'El de la intranet'})
        self.assertEqual(r.status_code, 302)
        self.tomcat9.refresh_from_db()
        self.assertEqual((self.tomcat9.nombre, self.tomcat9.version, self.tomcat9.comentarios, self.tomcat9.automatico),
                         ('tomcat9', '9.0.70-2', 'El de la intranet', True))
        # lo escrito a mano, sí; y lo nuevo, siempre escrito a mano
        formulario = self.abre(reverse('aplicaciones:software_editar', args=[self.d.tomcat.pk])).context['form']
        self.assertFalse(formulario.fields['nombre'].disabled or formulario.fields['version'].disabled)
        self.assertEqual(self.client.post(reverse('aplicaciones:software_nuevo'),
                                          {'nombre': 'tomcat9', 'version': '9.0.85'}).status_code, 302)
        self.assertIs(Software.objects.get(nombre='tomcat9', version='9.0.85').automatico, False)

    def test_los_desplegables_sin_lo_de_la_lectura(self):
        """Los desplegables de software (el del software instalado y el «Sobre» de un despliegue) enseñan el catálogo
        escrito a mano y el que ya tienen o trae la URL: lo que da de alta la lectura son miles. Se guarda igual."""
        def opciones(url, campo):
            return {str(valor) for valor, _ in self.abre(url).context['form'].fields[campo].widget.choices} - {''}

        nuevo = reverse('aplicaciones:softwareinstalado_nuevo')
        self.assertIn(str(self.d.tomcat.pk), opciones(nuevo, 'software'))
        self.assertNotIn(str(self.tomcat9.pk), opciones(nuevo, 'software'))
        self.assertNotIn(str(self.tomcat9.pk), opciones(reverse('aplicaciones:despliegue_nuevo'), 'sobre'))
        # desde la ficha del programa (+ Máquina), el suyo
        self.assertIn(str(self.tomcat9.pk), opciones(f'{nuevo}?software={self.tomcat9.pk}', 'software'))
        r = self.client.post(nuevo, {'maquina': self.d.pc.pk, 'software': self.tomcat9.pk, 'desde': '2026-12-01'})
        self.assertEqual(r.status_code, 302)
        instalado = SoftwareInstalado.objects.get(maquina=self.d.pc, software=self.tomcat9)
        self.assertEqual(instalado.origen, OrigenSoftware.A_MANO)
        # y al editarlo, el que tiene
        editar = reverse('aplicaciones:softwareinstalado_editar', args=[instalado.pk])
        self.assertIn(str(self.tomcat9.pk), opciones(editar, 'software'))
        self.assertFalse(self.abre(editar).context['form'].fields['software'].disabled)

    def test_lo_que_apunto_la_lectura_no_cambia_de_maquina_ni_de_software(self):
        """Lo que apuntó la lectura es lo que lee en esa máquina: no se cambia de máquina ni de software (luego se
        quitaría con un motivo falso); lo demás, sí."""
        self.en_servidores(0, 1)
        instalado = SoftwareInstalado.objects.get(software=self.tomcat9)
        url = reverse('aplicaciones:softwareinstalado_editar', args=[instalado.pk])
        formulario = self.abre(url).context['form']
        self.assertTrue(formulario.fields['maquina'].disabled and formulario.fields['software'].disabled)
        self.assertIn('Lo apuntó la lectura SNMP', formulario.fields['software'].help_text)
        r = self.client.post(url, {'maquina': self.d.pc.pk, 'software': self.d.tomcat.pk, 'desde': '2026-12-01',
                                   'comentarios': 'El de la intranet'})
        self.assertEqual(r.status_code, 302)
        instalado.refresh_from_db()
        self.assertEqual((instalado.maquina.nombre, instalado.software, instalado.origen, instalado.comentarios),
                         ('srv-web-ejemplo-00', self.tomcat9, OrigenSoftware.AUTOMATICO, 'El de la intranet'))
