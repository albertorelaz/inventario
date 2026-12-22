"""
Pruebas del catálogo del software y del software instalado en cada máquina: nombre y versión sin repetir, una
máquina no tiene dos veces el mismo, lo que no se puede borrar mientras se usa, la ficha con sus máquinas y el aviso
del fin de soporte, las listas con sus filtros, quién puede cambiar cada cosa y el historial de lo que se quita.
"""
from datetime import timedelta

from django.db.models import ProtectedError
from django.urls import reverse
from django.utils import timezone

from maquinas.models import Fabricante, Maquina
from nucleo.ficha import url_de
from nucleo.historial import eventos
from nucleo.pruebas import ConsultasFijas, PruebaWeb

from .models import Software, SoftwareInstalado


class Catalogo(PruebaWeb):
    def test_nombre_y_version_sin_repetir_sin_distinguir_mayusculas(self):
        r = self.client.post(url_de(Software, 'nuevo'), {'nombre': 'tomcat', 'version': '9.0.85'})
        self.assertContains(r, 'Ese software ya está en el catálogo con esa versión.')
        for version in ('10.1.20', ''):                  # otra versión, o sin versión: es otro
            r = self.client.post(url_de(Software, 'nuevo'), {'nombre': 'Tomcat', 'version': version})
            self.assertEqual(r.status_code, 302)
        self.assertEqual(sorted(str(s) for s in Software.objects.filter(nombre='Tomcat')),
                         ['Tomcat', 'Tomcat 10.1.20', 'Tomcat 9.0.85'])

    def test_lo_que_no_se_borra_mientras_se_usa(self):
        apache = Fabricante.objects.create(nombre='Apache')
        tomcat = self.d.tomcat
        tomcat.fabricante = apache
        tomcat.save()
        with self.assertRaises(ProtectedError):
            apache.delete()
        with self.assertRaises(ProtectedError):
            tomcat.delete()                              # está instalado en srv-web
        r = self.client.post(url_de(Software, 'borrar', tomcat.pk), follow=True)
        self.assertContains(r, 'No se puede borrar: lo usan Software instalado «Tomcat 9.0.85 en srv-web».')
        # sin la licencia que lo cubre, sigue en el catálogo
        tomcat.licencia = self.d.licencia_perpetua
        tomcat.save()
        self.d.licencia_perpetua.delete()
        tomcat.refresh_from_db()
        self.assertIsNone(tomcat.licencia)

    def test_ficha_con_sus_maquinas_y_el_fin_de_soporte(self):
        tomcat = self.d.tomcat
        r = self.abre(tomcat.get_absolute_url())
        self.assertContains(r, 'Instalado en')
        self.assertContains(r, self.d.vm.get_absolute_url())
        self.assertNotContains(r, 'Sin soporte del fabricante')
        tomcat.fin_soporte = timezone.localdate() - timedelta(days=1)
        tomcat.save()
        r = self.abre(tomcat.get_absolute_url())
        self.assertContains(r, 'Sin soporte del fabricante desde el')
        self.assertContains(r, 'está en 1 máquina')
        # a quien solo ve el catálogo (un grupo hecho a mano), ni sus máquinas ni cuántas son
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Permission
        catalogo = get_user_model().objects.create_user('solo.catalogo', '', None)
        catalogo.user_permissions.add(Permission.objects.get(codename='view_software'))
        self.client.force_login(catalogo)
        r = self.abre(tomcat.get_absolute_url())
        self.assertContains(r, 'Sin soporte del fabricante desde el')
        for texto in ('Instalado en', 'está en 1 máquina', self.d.vm.nombre, self.d.vm.get_absolute_url()):
            self.assertNotContains(r, texto)
        catalogo.user_permissions.add(Permission.objects.get(codename='view_softwareinstalado'))
        catalogo = get_user_model().objects.get(pk=catalogo.pk)      # sin la caché de sus permisos
        self.client.force_login(catalogo)
        self.assertNotContains(self.abre(tomcat.get_absolute_url()), self.d.vm.get_absolute_url())
        catalogo.user_permissions.add(Permission.objects.get(codename='view_maquina'))
        self.client.force_login(get_user_model().objects.get(pk=catalogo.pk))
        self.assertContains(self.abre(tomcat.get_absolute_url()), self.d.vm.get_absolute_url())

    def test_lista_y_filtros(self):
        hoy = timezone.localdate()
        Software.objects.create(nombre='PostgreSQL', version='16', fin_soporte=hoy + timedelta(days=400))
        Software.objects.filter(pk=self.d.tomcat.pk).update(fin_soporte=hoy - timedelta(days=30))
        lista = url_de(Software, 'lista')
        r = self.abre(lista)
        self.assertEqual([str(s) for s in r.context['table'].data], ['PostgreSQL 16', 'Tomcat 9.0.85'])
        self.assertContains(r, '1 máquina')
        self.assertContains(r, 'bg-red-lt')                                  # el que ya no tiene soporte
        r = self.abre(lista + '?sin_soporte=true')
        self.assertEqual([str(s) for s in r.context['table'].data], ['Tomcat 9.0.85'])
        r = self.abre(lista + '?sin_soporte=false&q=postg')
        self.assertEqual([str(s) for s in r.context['table'].data], ['PostgreSQL 16'])
        menu = [e['texto'] for s in r.context['menu'] for e in s['entradas']]
        self.assertIn('Software', menu)


class Instalado(PruebaWeb):
    def test_una_maquina_no_lo_tiene_dos_veces(self):
        r = self.client.post(url_de(SoftwareInstalado, 'nuevo'),
                             {'maquina': self.d.vm.pk, 'software': self.d.tomcat.pk, 'desde': '2026-01-01'})
        self.assertContains(r, 'Esa máquina ya tiene ese software.')
        r = self.client.post(url_de(SoftwareInstalado, 'nuevo') + f'?volver={self.d.tomcat.get_absolute_url()}',
                             {'maquina': self.d.esxi.pk, 'software': self.d.tomcat.pk, 'desde': '2026-01-01',
                              'volver': self.d.tomcat.get_absolute_url()})
        self.assertRedirects(r, self.d.tomcat.get_absolute_url())
        nuevo = SoftwareInstalado.objects.get(maquina=self.d.esxi)
        self.assertEqual((nuevo.origen, nuevo.get_origen_display(), str(nuevo)),
                         ('a_mano', 'A mano', 'Tomcat 9.0.85 en esxi01'))

    def test_desde_hoy_si_no_se_dice(self):
        self.assertEqual(self.d.software_vm.desde, timezone.localdate())
        self.assertEqual(self.abre(url_de(SoftwareInstalado, 'nuevo')).context['form']['desde'].value(),
                         timezone.localdate())

    def test_lista_por_maquina_y_por_software(self):
        lista = url_de(SoftwareInstalado, 'lista')
        r = self.abre(lista + f'?maquina={self.d.vm.pk}')
        self.assertEqual([str(i) for i in r.context['table'].data], ['Tomcat 9.0.85 en srv-web'])
        self.assertEqual(r.context['url_nuevo'], url_de(SoftwareInstalado, 'nuevo') + f'?maquina={self.d.vm.pk}')
        self.assertEqual(list(self.abre(lista + f'?maquina={self.d.pc.pk}').context['table'].data), [])
        self.assertEqual(len(self.abre(lista + f'?software={self.d.tomcat.pk}&origen=a_mano').context['table'].data), 1)
        # en la ficha de la máquina, en «Relacionado»
        r = self.abre(self.d.vm.get_absolute_url())
        relacionado = {x['texto']: x for x in r.context['relacionados']}
        self.assertEqual(relacionado['Software instalado']['n'], 1)
        self.assertEqual(relacionado['Software instalado']['url'], lista + f'?maquina={self.d.vm.pk}')

    def test_lo_que_se_quita_queda_en_el_historial(self):
        instalado = self.d.software_vm
        r = self.client.post(url_de(SoftwareInstalado, 'borrar', instalado.pk))
        self.assertEqual(r.status_code, 302)
        self.assertEqual([e['accion'] for e in eventos(instalado)], ['Baja', 'Alta'])
        # y al borrar la máquina se va con ella
        SoftwareInstalado.objects.create(maquina=self.d.pc, software=self.d.tomcat)
        Maquina.objects.filter(pk=self.d.pc.pk).delete()
        self.assertFalse(SoftwareInstalado.objects.filter(software=self.d.tomcat).exists())

    def test_la_ultima_vez_visto_no_cuenta_como_cambio(self):
        instalado = self.d.software_vm
        instalado.ultima_vez = timezone.now()
        instalado.save()
        self.assertEqual([e['accion'] for e in eventos(instalado)], ['Alta'])

    def test_quien_puede_cambiar_cada_cosa(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.abre(url_de(SoftwareInstalado, 'nuevo'))                    # lo de cada máquina, sí
        self.abre(url_de(Software, 'lista'))
        self.abre(url_de(Software, 'nuevo'), 403)                         # el catálogo, no
        from ubicaciones.models import TipoUbicacion
        self.abre(url_de(TipoUbicacion, 'lista'))
        self.abre(url_de(TipoUbicacion, 'nuevo'), 403)


class Rendimiento(ConsultasFijas):
    def crea(self, desde, cuantas):
        """Software instalado en varias máquinas cada uno."""
        for i in range(desde, desde + cuantas):
            s = Software.objects.create(nombre=f'Programa {i}', version='1.0', licencia=self.d.licencia_perpetua)
            for maquina in (self.d.vm, self.d.esxi):
                SoftwareInstalado.objects.create(maquina=maquina, software=s)

    def test_listas_y_ficha(self):
        self.no_crecen([reverse('aplicaciones:software_lista'), reverse('aplicaciones:softwareinstalado_lista'),
                        reverse('aplicaciones:software_exportar') + '?formato=csv',
                        reverse('aplicaciones:softwareinstalado_exportar') + '?formato=csv'], self.crea)

    def test_ficha_de_un_software_en_muchas_maquinas(self):
        tomcat = self.d.tomcat

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                m = Maquina.objects.create(nombre=f'srv-{i}', tipo='virtual', categoria=self.d.categorias['Servidor'])
                SoftwareInstalado.objects.create(maquina=m, software=tomcat)
        self.no_crecen([tomcat.get_absolute_url()], crea)
