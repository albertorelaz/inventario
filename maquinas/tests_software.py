"""
El software de una máquina, del catálogo:
- Maquina.software es el catálogo (aplicaciones.Software) a través de su software instalado (SoftwareInstalado): en el
  formulario, una selección múltiple; lo que se marca queda «A mano», desde hoy, y lo que se desmarca se quita (cada uno
  con su historial); lo que ya tenía se queda como estaba (su origen y desde cuándo). Lo que apuntó la lectura SNMP ni
  sale marcado ni se toca, y lo que dio de alta en el catálogo no se ofrece: con cientos, se sigue pudiendo guardar;
- la ficha lleva la tarjeta «Software» (origen y desde, primero lo que no tiene soporte), con el aviso de lo que está
  sin soporte dentro, solo para quien ve el catálogo de software; como mucho 20, con cuántos tiene y el enlace a la
  lista de su software instalado (con más, solo lo del catálogo escrito a mano, y el pie dice cuáles salen, sin
  achacarle a la lectura SNMP lo que no dio de alta ella); la de «Lectura periódica» dice los
  programas apuntados y cuándo se leyó entera su tabla de software;
- la columna «Software» de la hoja «Máquinas» («Tomcat 9.0.85», separados por comas): tiene que estar en el catálogo,
  el nombre que puede ser varios es un error con las opciones, y solo añade (también en lo creado en el mismo libro);
  se exporta igual y vuelve «Ya está»; en el Excel global va vacía (viaja en la hoja «Software instalado»);
- el «Relacionado» de la ficha de un software: sus máquinas (?software=);
- 0015: desde 0014, el texto de antes va a los comentarios de su máquina, con lo que decía antes su historial.
Por la web, pocas filas; todo inventado.
"""
import io
import tempfile
from datetime import date, timedelta
from pathlib import Path

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from aplicaciones.models import OrigenSoftware, Software, SoftwareInstalado
from escaner.models import LecturaSNMP
from importacion.tests_cambios import Cambios
from nucleo.comprobaciones import filas_con_nota_de_la_migracion
from nucleo.historial import eventos
from nucleo.pruebas import filas_leidas

from .models import Maquina
from .pruebas import DesdeLaMigracion

HOY = timezone.localdate
A_MANO, AUTOMATICO = OrigenSoftware.A_MANO, OrigenSoftware.AUTOMATICO


def automaticos(maquina, cuantos, desde=0):
    """Programas inventados que dio de alta la lectura SNMP, apuntados por ella en la máquina."""
    programas = Software.objects.bulk_create([Software(nombre=f'paquete-de-ejemplo-{n:04d}', version='1.0-1',
                                                       automatico=True) for n in range(desde, desde + cuantos)])
    SoftwareInstalado.objects.bulk_create([SoftwareInstalado(maquina=maquina, software=s, origen=AUTOMATICO)
                                           for s in programas])
    return programas


class ElFormulario(Cambios):
    def test_anade_y_quita_con_su_historial(self):
        java = Software.objects.create(nombre='Java', version='21')
        r = self.client.post(reverse('maquinas:maquina_nuevo'), {'tipo': 'fisica', 'nombre': 'SRV-CON-SOFTWARE',
                                                                 'estado': 'activa',
                                                                 'software': [self.d.tomcat.pk, java.pk]})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        srv = Maquina.objects.get(nombre='SRV-CON-SOFTWARE')
        self.assertEqual(sorted(srv.software_instalado.values_list('software__nombre', 'origen', 'desde')),
                         [('Java', OrigenSoftware.A_MANO, HOY()), ('Tomcat', OrigenSoftware.A_MANO, HOY())])
        # lo que ya tenía se queda como estaba; lo que se desmarca, se quita
        srv.software_instalado.filter(software=java).update(origen=OrigenSoftware.AUTOMATICO, desde=date(2025, 3, 1))
        r = self.client.post(reverse('maquinas:maquina_editar', args=[srv.pk]),
                             {'tipo': 'fisica', 'nombre': 'SRV-CON-SOFTWARE', 'estado': 'activa', 'software': [java.pk]})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        self.assertEqual(list(srv.software_instalado.values_list('software__nombre', 'origen', 'desde')),
                         [('Java', OrigenSoftware.AUTOMATICO, date(2025, 3, 1))])
        Evento = apps.get_model('aplicaciones', 'SoftwareInstaladoEvent')
        self.assertEqual(Evento.objects.filter(maquina_id=srv.pk, software_id=self.d.tomcat.pk)
                         .values_list('pgh_label', flat=True).order_by('pgh_id')[::1], ['insert', 'delete'])

    def test_cada_cosa_con_su_permiso(self):
        """Marcar y desmarcar software añade y quita software instalado: cada cosa pide su permiso, como su lista y la
        importación. Con un grupo hecho a mano que cambia las máquinas pero no el software instalado, el campo no se
        puede tocar (lo enviado no cuenta); con solo uno de los dos, solo se hace eso."""
        java = Software.objects.create(nombre='Java', version='21')
        url = reverse('maquinas:maquina_editar', args=[self.d.vm.pk])
        datos = {'tipo': 'virtual', 'nombre': self.d.vm.nombre, 'estado': 'activa', 'host': self.d.esxi.pk}

        def cuenta(*codenames):
            usuario = get_user_model().objects.create_user('_'.join(('maquinas', *codenames))[:150], '', None)
            usuario.user_permissions.add(*Permission.objects.filter(
                codename__in=('view_maquina', 'change_maquina', *codenames)))
            self.client.force_login(usuario)

        def guarda(software):
            r = self.client.post(url, {**datos, 'software': [s.pk for s in software]})
            self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
            return sorted(self.d.vm.software_instalado.values_list('software__nombre', flat=True))

        cuenta()
        self.assertTrue(self.abre(url).context['form'].fields['software'].disabled)
        self.assertEqual(guarda([java]), ['Tomcat'])        # ni quita Tomcat ni añade Java
        cuenta('add_softwareinstalado')
        self.assertFalse(self.abre(url).context['form'].fields['software'].disabled)
        self.assertEqual(guarda([java]), ['Java', 'Tomcat'])        # añade, no quita
        cuenta('delete_softwareinstalado')
        self.assertEqual(guarda([self.d.tomcat]), ['Tomcat'])       # quita, no añade
        self.assertEqual(guarda([java]), [])

    def test_lo_ofrece_con_su_version(self):
        r = self.abre(reverse('maquinas:maquina_editar', args=[self.d.vm.pk]))
        campo = r.context['form']['software']
        self.assertIn(str(self.d.tomcat), str(campo))
        self.assertEqual([getattr(s, 'pk', s) for s in campo.value()], [self.d.tomcat.pk])

    def test_lo_que_apunta_la_lectura_ni_sale_ni_se_toca(self):
        srv = Maquina.objects.create(nombre='srv-ejemplo', tipo='fisica', estado='activa')
        libc, = automaticos(srv, 1)
        # uno del catálogo escrito a mano que apuntó la lectura y uno de los suyos que apuntó una persona
        java = Software.objects.create(nombre='Java', version='21')
        SoftwareInstalado.objects.create(maquina=srv, software=java, origen=AUTOMATICO)
        ssl = Software.objects.create(nombre='libssl3', version='3.0.11-1', automatico=True)
        SoftwareInstalado.objects.create(maquina=srv, software=ssl)
        SoftwareInstalado.objects.create(maquina=srv, software=self.d.tomcat)
        url = reverse('maquinas:maquina_editar', args=[srv.pk])
        formulario = self.abre(url).context['form']
        opciones = set(formulario.fields['software'].queryset)
        self.assertNotIn(libc, opciones)
        self.assertLessEqual({java, ssl, self.d.tomcat}, opciones)
        self.assertEqual(sorted(getattr(s, 'pk', s) for s in formulario['software'].value()),
                         sorted([ssl.pk, self.d.tomcat.pk]))
        self.assertIn('Lo que apuntan la lectura SNMP y las auditorías no sale marcado ni se quita al guardar',
                      formulario.fields['software'].help_text)
        # sin marcar nada se quita lo que apuntó una persona; lo de la lectura se queda como estaba
        datos = {'tipo': 'fisica', 'nombre': 'srv-ejemplo', 'estado': 'activa'}
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        self.assertEqual(sorted(srv.software_instalado.values_list('software__nombre', 'origen')),
                         [('Java', AUTOMATICO), ('paquete-de-ejemplo-0000', AUTOMATICO)])
        # lo que dio de alta la lectura no se puede marcar
        r = self.client.post(url, {**datos, 'software': [libc.pk]})
        self.assertEqual(r.status_code, 200)
        self.assertIn('software', r.context['form'].errors)
        # marcar uno escrito a mano que ya apuntó la lectura lo deja como estaba
        self.assertEqual(self.client.post(url, {**datos, 'software': [java.pk, self.d.tomcat.pk]}).status_code, 302)
        self.assertEqual(sorted(srv.software_instalado.values_list('software__nombre', 'origen')),
                         [('Java', AUTOMATICO), ('Tomcat', A_MANO), ('paquete-de-ejemplo-0000', AUTOMATICO)])

    def test_con_cientos_de_la_lectura_se_puede_guardar(self):
        # si salieran marcados, el formulario mandaría más de 1000 campos y Django no lo deja (400)
        srv = Maquina.objects.create(nombre='srv-ejemplo', tipo='fisica', estado='activa')
        programas = automaticos(srv, 1100)
        SoftwareInstalado.objects.create(maquina=srv, software=self.d.tomcat)
        url = reverse('maquinas:maquina_editar', args=[srv.pk])
        marcados = [getattr(s, 'pk', s) for s in self.abre(url).context['form']['software'].value()]
        self.assertEqual(marcados, [self.d.tomcat.pk])
        datos = {'tipo': 'fisica', 'nombre': 'srv-ejemplo', 'estado': 'activa', 'descripcion': 'Servidor de ejemplo'}
        self.assertEqual(self.client.post(url, {**datos, 'software': marcados}).status_code, 302)
        self.assertEqual((srv.software_instalado.count(), Maquina.objects.get(pk=srv.pk).descripcion),
                         (1101, 'Servidor de ejemplo'))
        with self.assertLogs('django.security', 'ERROR'):
            r = self.client.post(url, {**datos, 'software': [s.pk for s in programas]})
        self.assertEqual(r.status_code, 400)


class LaFicha(Cambios):
    def setUp(self):
        super().setUp()
        self.d.tomcat.fin_soporte = HOY() - timedelta(days=30)
        self.d.tomcat.save()
        SoftwareInstalado.objects.create(maquina=self.d.vm, software=Software.objects.create(nombre='Agente', version='3'),
                                         origen=OrigenSoftware.AUTOMATICO, desde=date(2026, 2, 1))

    def test_la_tarjeta_con_el_aviso(self):
        r = self.abre(self.d.vm.get_absolute_url())
        self.assertEqual([str(i.software) for i in r.context['software_instalado']], ['Tomcat 9.0.85', 'Agente 3'])
        self.assertContains(r, 'Software sin soporte del fabricante')
        self.assertContains(r, 'automático · desde 01/02/2026')
        self.assertContains(r, self.d.tomcat.get_absolute_url())

    def test_el_aviso_solo_para_quien_ve_el_catalogo(self):
        usuario = get_user_model().objects.create_user('ve.maquinas', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_maquina', content_type__app_label='maquinas'))
        self.client.force_login(usuario)
        r = self.client.get(self.d.vm.get_absolute_url())
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Tomcat 9.0.85')               # lo que tiene instalado, sí
        self.assertNotContains(r, 'Software sin soporte del fabricante')
        self.assertNotContains(r, 'sin soporte</span>')
        self.assertNotContains(r, self.d.tomcat.get_absolute_url())

    def test_el_relacionado_del_software(self):
        self.d.vm.estado = 'retirada'
        self.d.vm.save()
        maquinas = next(x for x in self.abre(self.d.tomcat.get_absolute_url()).context['relacionados']
                        if x['texto'] == 'Máquinas')
        url = reverse('maquinas:maquina_lista') + f'?software={self.d.tomcat.pk}&estado=todas'
        self.assertEqual((maquinas['n'], maquinas['url']), (1, url))
        self.assertEqual(list(self.abre(url).context['filter'].qs), [self.d.vm])


class ConMuchos(Cambios):
    """Un servidor que lee la lectura SNMP: su tarjeta «Software» enseña como mucho 20, cuántos tiene y el enlace a la
    lista de su software instalado."""

    def setUp(self):
        super().setUp()
        self.srv = Maquina.objects.create(nombre='srv-ejemplo', tipo='fisica', estado='activa')
        self.url = self.srv.get_absolute_url()
        self.lista = reverse('aplicaciones:softwareinstalado_lista') + f'?maquina={self.srv.pk}'

    def importados(self, cuantos):
        """Programas inventados del catálogo escrito a mano, importados en la máquina (como los de los scripts)."""
        programas = Software.objects.bulk_create([Software(nombre=f'Programa de ejemplo {n:02d}', version='1')
                                                  for n in range(cuantos)])
        SoftwareInstalado.objects.bulk_create([SoftwareInstalado(maquina=self.srv, software=s,
                                                                 origen=OrigenSoftware.IMPORTACION)
                                               for s in programas])

    def test_con_mas_de_20_solo_lo_escrito_a_mano(self):
        automaticos(self.srv, 21)
        SoftwareInstalado.objects.create(maquina=self.srv, software=self.d.tomcat)
        r = self.abre(self.url)
        self.assertEqual([str(i.software) for i in r.context['software_instalado']], ['Tomcat 9.0.85'])
        self.assertEqual(r.context['n_software'], 22)
        self.assertContains(r, '22 programas en total. Aquí solo salen los del catálogo escritos a mano: las altas '
                               'automáticas (de la lectura SNMP o de una auditoría) están en la lista.')
        self.assertContains(r, f'<a href="{self.lista}">Ver la lista</a>', html=True)
        # sin ninguno escrito a mano, que todos los dio de alta la lectura, en lugar de «Sin software del catálogo»
        self.srv.software_instalado.filter(software=self.d.tomcat).delete()
        r = self.abre(self.url)
        self.assertEqual((r.context['software_instalado'], r.context['n_software']), ([], 21))
        self.assertContains(r, '21 programas en total. Todos son altas automáticas del catálogo (de la lectura SNMP o '
                               'de una auditoría): están en la lista.')
        self.assertNotContains(r, 'Sin software del catálogo')
        # el enlace, solo para quien ve el software instalado
        usuario = get_user_model().objects.create_user('ve.maquinas', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_maquina', content_type__app_label='maquinas'))
        self.client.force_login(usuario)
        r = self.client.get(self.url)
        self.assertContains(r, '21 programas en total.')
        self.assertNotContains(r, 'Ver la lista')

    def test_sin_lectura_snmp_no_se_la_achaca(self):
        """Un PC sin lectura SNMP con 25 programas importados: salen 20 y el pie lo dice, sin hablar de la lectura."""
        self.importados(25)
        r = self.abre(self.url)
        filas = [str(i.software) for i in r.context['software_instalado']]
        self.assertEqual((len(filas), filas[0], filas[-1], r.context['n_software']),
                         (20, 'Programa de ejemplo 00 1', 'Programa de ejemplo 19 1', 25))
        self.assertEqual(r.context['software_pie'], '25 programas en total. Aquí salen los 20 primeros.')
        self.assertContains(r, '25 programas en total. Aquí salen los 20 primeros.')
        self.assertContains(r, f'<a href="{self.lista}">Ver la lista</a>', html=True)

    def test_mas_de_20_escritos_a_mano_y_los_de_la_lectura(self):
        self.importados(25)
        automaticos(self.srv, 5)
        r = self.abre(self.url)
        self.assertEqual((len(r.context['software_instalado']), r.context['n_software']), (20, 30))
        self.assertTrue(all(not i.software.automatico for i in r.context['software_instalado']))
        self.assertContains(r, '30 programas en total. Aquí salen los 20 primeros del catálogo escrito a mano.')

    def test_con_20_salen_todos(self):
        automaticos(self.srv, 19)
        SoftwareInstalado.objects.create(maquina=self.srv, software=self.d.tomcat)
        r = self.abre(self.url)
        filas = [str(i.software) for i in r.context['software_instalado']]
        self.assertEqual((len(filas), filas[0], filas[-1]), (20, 'paquete-de-ejemplo-0000 1.0-1', 'Tomcat 9.0.85'))
        self.assertEqual((r.context['n_software'], r.context['software_pie']), (20, ''))
        self.assertNotContains(r, 'programas en total')
        # primero lo que no tiene soporte
        Software.objects.filter(pk=self.d.tomcat.pk).update(fin_soporte=HOY() - timedelta(days=1))
        self.assertEqual(str(self.abre(self.url).context['software_instalado'][0].software), 'Tomcat 9.0.85')

    def test_lee_pocas_filas(self):
        automaticos(self.srv, 300)
        with filas_leidas('aplicaciones_softwareinstalado') as filas:
            self.abre(self.url)
        self.assertLessEqual(filas['aplicaciones_softwareinstalado'], 25)

    def test_las_consultas_no_crecen(self):
        def consultas():
            self.abre(self.url)
            with CaptureQueriesContext(connection) as capturadas:
                self.abre(self.url)
            return len(capturadas.captured_queries)

        def a_mano(desde, hasta):
            for n in range(desde, hasta):
                SoftwareInstalado.objects.create(maquina=self.srv, software=Software.objects.create(
                    nombre=f'Programa de ejemplo {n}', version='1', fin_soporte=HOY() - timedelta(days=n % 2)))

        automaticos(self.srv, 30)
        a_mano(0, 3)
        antes = consultas()
        automaticos(self.srv, 270, desde=30)
        a_mano(3, 30)
        self.assertEqual(consultas(), antes)


class LaLecturaPeriodica(Cambios):
    """La tarjeta «Lectura periódica» de un servidor: los programas apuntados y cuándo se leyó entera su tabla."""

    def test_cuando_se_leyo_entero_su_software(self):
        srv = Maquina.objects.create(nombre='srv-ejemplo', tipo='fisica', estado='activa')
        ahora = timezone.now()
        leido = ahora - timedelta(minutes=5)
        lectura = LecturaSNMP.objects.create(maquina=srv, ultima=ahora, ultima_buena=ahora, software=843,
                                             software_leido=leido)
        r = self.abre(srv.get_absolute_url())
        self.assertContains(r, ' y 843 programas apuntados, en la última buena.')
        cuando = f'{timezone.localtime(leido):%d/%m/%Y %H:%M}'
        self.assertContains(r, f'Su software se leyó entero por última vez <span title="{cuando}">hace 5 min</span>.')
        LecturaSNMP.objects.filter(pk=lectura.pk).update(software=1, software_leido=None)
        r = self.abre(srv.get_absolute_url())
        self.assertContains(r, ' y 1 programa apuntado, en la última buena.')
        self.assertContains(r, 'Su software aún no se ha leído entero: no se quita nada de lo que apuntó la lectura.')
        LecturaSNMP.objects.filter(pk=lectura.pk).update(software=0)
        self.assertNotContains(self.abre(srv.get_absolute_url()), 'Su software')
        # por la API de un cortafuegos no se lee software
        LecturaSNMP.objects.filter(pk=lectura.pk).update(metodo='api', software=5, software_leido=leido)
        r = self.abre(srv.get_absolute_url())
        self.assertNotContains(r, 'Su software')
        self.assertNotContains(r, 'programas apuntados')


class LaPlantilla(Cambios):
    def setUp(self):
        super().setUp()
        self.java = Software.objects.create(nombre='Java', version='21')

    def test_solo_anade(self):
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Software'], [self.d.vm.nombre, 'java 21']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, self.cambios(fila)), ('cambia', ['Software: Tomcat 9.0.85 → Tomcat 9.0.85, Java 21']))
        self.importa(importacion)
        self.assertEqual(sorted(self.d.vm.software_instalado.values_list('software__nombre', 'origen')),
                         [('Java', OrigenSoftware.IMPORTACION), ('Tomcat', OrigenSoftware.A_MANO)])
        # otra vez, o lo que ya tiene: ya está; y «(borrar)» no vale (se quita en su ficha)
        for celda in ('Java 21', 'Tomcat 9.0.85, Java 21'):
            _, analisis = self.sube({'Máquinas': [['Nombre *', 'Software'], [self.d.vm.nombre, celda]]})
            self.assertEqual(self.filas(analisis)[0].estado, 'existe', celda)
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Software'], [self.d.vm.nombre, '(borrar)']]})
        self.assertEqual(self.filas(analisis)[0].estado, 'error')
        self.assertEqual(self.d.vm.software.count(), 2)

    def test_una_nueva_con_su_software(self):
        con_coma = Software.objects.create(nombre='Redistribuible 2015, 2017 y 2019', version='14')
        importacion, analisis = self.sube({'Máquinas': [
            ['Nombre *', 'Software'],
            ['SRV-NUEVO', f'Tomcat 9.0.85, Java, {con_coma}, Tomcat 9.0.85']]}, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))
        self.importa(importacion)
        srv = Maquina.objects.get(nombre='SRV-NUEVO')
        self.assertEqual(sorted(srv.software_instalado.values_list('software__nombre', 'origen', 'desde')),
                         [('Java', 'importacion', HOY()), ('Redistribuible 2015, 2017 y 2019', 'importacion', HOY()),
                          ('Tomcat', 'importacion', HOY())])

    def test_tiene_que_estar_en_el_catalogo_y_no_ser_varios(self):
        Software.objects.create(nombre='Tomcat', version='10.1')
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Software'], ['SRV-A', 'Inventado 1'], ['SRV-B', 'tomcat'],
                                              ['SRV-C', 'Tomcat 10.1']]}, cambios=False)
        inventado, varios, bien = self.filas(analisis)
        self.assertEqual((inventado.estado, varios.estado, bien.estado), ('error', 'error', 'nueva'))
        self.assertTrue(any(e.startswith('Software: ') and '«Inventado 1»' in e for e in inventado.errores),
                        inventado.errores)
        error, = [e for e in varios.errores if e.startswith('Software: ')]
        self.assertIn('«Tomcat» versión «9.0.85»', error)
        self.assertIn('«Tomcat» versión «10.1»', error)

    def test_lo_creado_en_el_mismo_libro(self):
        importacion, analisis = self.sube({
            'Máquinas': [['Nombre *', 'Categoría', 'Software'], ['SRV-COMPLETO', 'Servidor', 'Java 21']],
            'Servidor': [['Nombre *', 'Software'], ['srv-completo', 'Java 21, Tomcat 9.0.85']]}, cambios=False)
        nueva, = self.filas(analisis, 'Máquinas')
        completa, = self.filas(analisis, 'Servidor')
        self.assertEqual((nueva.estado, completa.estado), ('nueva', 'completa'))
        self.assertEqual(self.cambios(completa), ['Software: Java 21 → Java 21, Tomcat 9.0.85'])
        self.importa(importacion)
        self.assertEqual(sorted(Maquina.objects.get(nombre='SRV-COMPLETO').software.values_list('nombre', flat=True)),
                         ['Java', 'Tomcat'])

    def test_pide_su_permiso(self):
        usuario = self.usuario_con_grupo('Uso diario')
        usuario.groups.first().permissions.remove(
            Permission.objects.get(codename='add_softwareinstalado', content_type__app_label='aplicaciones'))
        self.client.force_login(get_user_model().objects.get(pk=usuario.pk))
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Software'], [self.d.vm.nombre, 'Java 21']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertIn('No tienes permiso para añadir software a las máquinas.', fila.errores)


class ExportarYVolver(Cambios):
    def test_se_exporta_como_se_ve_y_vuelve(self):
        self.d.vm.software.add(Software.objects.create(nombre='Java', version='21'))
        r = self.abre(reverse('maquinas:maquina_exportar') + '?estado=todas&formato=xlsx')
        hoja = load_workbook(io.BytesIO(r.content), read_only=True)['Máquinas']
        filas = list(hoja.iter_rows(values_only=True))
        cabecera = [str(c).rstrip(' *') for c in filas[0]]
        vm = next(f for f in filas[1:] if f[cabecera.index('Nombre')] == self.d.vm.nombre)
        self.assertEqual(vm[cabecera.index('Software')], 'Java 21, Tomcat 9.0.85')
        from django.core.files.uploadedfile import SimpleUploadedFile
        datos = {'fichero': SimpleUploadedFile('todas.xlsx', r.content), 'cambios': 'on'}
        analisis = self.abre(self.client.post(reverse('importacion:subir'), datos)['Location']).context['analisis']
        self.assertEqual([(f.texto, f.estado, f.errores) for f in self.filas(analisis, 'Máquinas') if f.estado != 'existe'],
                         [])

    def test_en_el_global_viaja_en_su_hoja(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = str(Path(carpeta) / 'todo.xlsx')
            call_command('exporta_global', ruta, stdout=io.StringIO())
            libro = load_workbook(ruta, read_only=True)
            maquinas = list(libro['Máquinas'].iter_rows(values_only=True))
            instalado = list(libro['Software instalado'].iter_rows(values_only=True))
        cabecera = [str(c).rstrip(' *') for c in maquinas[0]]
        self.assertEqual({f[cabecera.index('Software')] for f in maquinas[1:]}, {None})
        cabecera = [str(c).rstrip(' *') for c in instalado[0]]
        self.assertIn((self.d.vm.nombre, 'Tomcat', '9.0.85'),
                      [(f[cabecera.index('Máquina')], f[cabecera.index('Software')], f[cabecera.index('Versión')])
                       for f in instalado[1:]])


class SoftwareDelCatalogo(DesdeLaMigracion):
    """0015: desde 0014 (con el software apuntado como texto, como lo escribía la web)."""
    ANTES = ('maquinas', '0014_proveedor_imei_y_gestor')
    NOTA = 'Software apuntado como texto, que ya no existe (pásalo al catálogo de software): {} (migración).'
    LARGO = '\n'.join(f'Paquete inventado {i:03}, versión {i}.0' for i in range(45))     # varias líneas, comas, largo

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Maq = antes.get_model('maquinas', 'Maquina')
        iis = Maq.objects.create(nombre='srv-iis', software='IIS 10, .NET Framework 4.8', comentarios='En el CPD')
        largo = Maq.objects.create(nombre='srv-largo', software=self.LARGO)
        cambiado = Maq.objects.create(nombre='srv-cambiado', software='Apache 2.2')
        cambiado.software = 'Apache 2.4'
        cambiado.save()
        vaciado = Maq.objects.create(nombre='pc-vaciado', software='Navegador 1')
        vaciado.software = ''
        vaciado.save()
        nada = Maq.objects.create(nombre='pc-sin-software', comentarios='Nada')
        # lo que ya estaba en su software instalado se queda (ahora es su software del catálogo)
        Sw = antes.get_model('aplicaciones', 'Software')
        antes.get_model('aplicaciones', 'SoftwareInstalado').objects.create(
            maquina=iis, software=Sw.objects.create(nombre='Agente', version='3'))
        self.assertGreater(len(self.LARGO), 1500)

        _, salida = self.migra()
        maquinas = {m.pk: m for m in Maquina.objects.all()}
        self.assertEqual(maquinas[iis.pk].comentarios,
                         f'En el CPD\n\n{self.NOTA.format("IIS 10, .NET Framework 4.8")}')
        self.assertEqual(maquinas[largo.pk].comentarios, self.NOTA.format(self.LARGO))
        self.assertEqual(maquinas[cambiado.pk].comentarios,
                         f'{self.NOTA.format("Apache 2.4")}\n\nAntes, ese texto había dicho: «Apache 2.2» (migración).')
        self.assertEqual(maquinas[vaciado.pk].comentarios, 'Antes, ese texto había dicho: «Navegador 1» (migración).')
        self.assertEqual(maquinas[nada.pk].comentarios, 'Nada')
        self.assertIn('3 máquinas tenían su software apuntado como texto', salida.getvalue())
        self.assertEqual([str(s) for s in maquinas[iis.pk].software.all()], ['Agente 3'])
        self.assertFalse(Software.objects.exclude(nombre='Agente').exists())         # no se inventa nada del catálogo
        # el cambio, en su historial, de la mano de «Migración»; la comprobación de datos las lista
        historial = eventos(maquinas[iis.pk])
        self.assertEqual((historial[0]['quien'], [str(c[0]) for c in historial[0]['cambios']]),
                         ('Migración', ['Comentarios']))
        self.assertEqual(len(eventos(maquinas[nada.pk])), 1)                  # solo el alta
        self.assertEqual({o.pk for o, _ in filas_con_nota_de_la_migracion() if isinstance(o, Maquina)},
                         {iis.pk, largo.pk, cambiado.pk, vaciado.pk})

        # hacia atrás vuelve el texto (sacado de la nota), y otra vez, sin repetir las notas
        atras, _ = self.migra(self.ANTES)
        self.assertEqual(dict(atras.get_model('maquinas', 'Maquina').objects.values_list('pk', 'software')),
                         {iis.pk: 'IIS 10, .NET Framework 4.8', largo.pk: self.LARGO, cambiado.pk: 'Apache 2.4',
                          vaciado.pk: '', nada.pk: ''})
        self.migra()
        self.assertEqual({m.pk: m.comentarios for m in Maquina.objects.all()},
                         {pk: m.comentarios for pk, m in maquinas.items()})
