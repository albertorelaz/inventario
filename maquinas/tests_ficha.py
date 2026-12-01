"""
La ficha de la máquina:
- extiende nucleo/ficha.html con los bloques izquierda y derecha, sin tapar el bloque contenido: detrás de la derecha
  y antes de «Relacionado» irán las tarjetas de otros paquetes;
- el orden de sus tarjetas: a la izquierda Responsable, Datos (con el tipo, la sede calculada, el visto y la garantía)
  y Software; a la derecha, arriba los avisos del escáner y después Accesos, Aplicaciones, IPs, MACs y las alojadas,
  y «Relacionado» al final;
- las pestañas: General, IPs, MACs, Puertos abiertos, Licencias (y Certificados si tiene), las de conexiones en los
  equipos de red y el Historial al final;
- lo que cada tarjeta enseña según los permisos de quien la mira.
Todo inventado (example.org, IPs privadas).
"""
from datetime import timedelta
from pathlib import Path

from django.utils import timezone

from escaner.models import Aviso
from nucleo.ficha import pestanas
from nucleo.pruebas import PruebaWeb

from .models import Acceso, CategoriaMaquina, Maquina


def posiciones(html, textos):
    """Dónde sale cada texto en la página (-1 si no sale)."""
    return [html.find(t) for t in textos]


class Tarjetas(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        Acceso.objects.create(maquina=d.vm, tipo='ssh', direccion='ssh://srv-web.example.org')
        Aviso.objects.create(tipo='B', ip=str(d.vm.ip_principal.direccion.ip), texto='Un aviso de prueba de la ficha.')

    def test_extiende_la_ficha_comun_sin_tapar_su_contenido(self):
        fuente = (Path(__file__).parent / 'templates' / 'maquinas' / 'maquina_ficha.html').read_text()
        self.assertIn("{% extends 'nucleo/ficha.html' %}", fuente)
        self.assertNotIn('{% block contenido', fuente)
        for bloque in ('{% block izquierda %}', '{% block derecha %}', '{{ block.super }}'):
            self.assertIn(bloque, fuente)

    def test_el_orden_de_las_tarjetas(self):
        html = self.abre(self.d.vm.get_absolute_url()).content.decode()
        izquierda = posiciones(html, ['<h3 class="card-title">Responsable</h3>', '<h3 class="card-title">Datos</h3>',
                                      '<h3 class="card-title">Software</h3>'])
        derecha = posiciones(html, ['<h3 class="card-title">Avisos del escáner', '<h3 class="card-title">Accesos</h3>',
                                    '<h3 class="card-title">Aplicaciones desplegadas aquí</h3>',
                                    '<h3 class="card-title">IPs</h3>', '<h3 class="card-title">MACs</h3>',
                                    '<h3 class="card-title">Relacionado</h3>'])
        self.assertNotIn(-1, izquierda + derecha)
        self.assertEqual(izquierda, sorted(izquierda))
        self.assertEqual(derecha, sorted(derecha))
        self.assertLess(izquierda[-1], derecha[0])            # primero la columna izquierda entera

    def test_las_alojadas_detras_de_las_macs(self):
        html = self.abre(self.d.esxi.get_absolute_url()).content.decode()
        macs, alojadas, relacionado = posiciones(html, ['<h3 class="card-title">MACs</h3>', 'Máquinas alojadas (',
                                                        '<h3 class="card-title">Relacionado</h3>'])
        self.assertTrue(-1 < macs < alojadas < relacionado)

    def test_el_subtitulo(self):
        r = self.abre(self.d.vm.get_absolute_url())
        self.assertContains(r, 'alojada en <a href="{}">esxi01</a>'.format(self.d.esxi.get_absolute_url()), html=False)
        self.assertContains(r, str(self.d.vm.ip_principal.direccion.ip))

    def test_datos_con_el_tipo_la_sede_el_visto_y_la_garantia(self):
        d = self.d
        d.vm.visto_por_ultima_vez = timezone.now() - timedelta(minutes=5)
        d.vm.save()
        campos = {c['campo']: c for c in self.abre(d.vm.get_absolute_url()).context['campos']}
        self.assertEqual(campos['tipo_categoria']['valor'], 'Servidor')
        self.assertIn('la de su anfitrión', str(campos['sede']['valor']))
        self.assertIn('hace', str(campos['visto_por_ultima_vez']['valor']))
        d.pc.fin_garantia = timezone.localdate() + timedelta(days=3)
        d.pc.save()
        campos = {c['campo']: c for c in self.abre(d.pc.get_absolute_url()).context['campos']}
        self.assertIn('caduca pronto', str(campos['fin_garantia']['valor']))


class Pestanas(PruebaWeb):
    def test_en_su_orden_y_el_historial_al_final(self):
        claves = [p['clave'] for p in pestanas(self.d.vm, 'general')]
        self.assertEqual(claves, ['general', 'ips', 'macs', 'puertos', 'licencias', 'certificados', 'historial'])
        # la de los préstamos (c-pre, nucleo.ficha.PESTANAS_DE_FUERA) va detrás de las suyas y delante del historial,
        # en las que se prestan
        self.assertEqual([p['clave'] for p in pestanas(self.d.pc, 'general')],
                         ['general', 'ips', 'macs', 'puertos', 'licencias', 'prestamos', 'historial'])
        # sin pestaña de líneas: van en Relacionado
        self.assertNotIn('lineas', claves)

    def test_las_de_conexiones_detras_de_las_suyas(self):
        switch = Maquina.objects.create(nombre='sw-ficha', categoria=CategoriaMaquina.objects.create(
            nombre='Switch de la ficha', tipo='dispositivo', icono_propio='ti-topology-star-3'))
        claves = [p['clave'] for p in pestanas(switch, 'general')]
        self.assertEqual(claves[:5], ['general', 'ips', 'macs', 'puertos', 'licencias'])
        self.assertEqual(claves[-1], 'historial')
        de_conexiones = claves[5:-1]
        self.assertTrue(de_conexiones, claves)
        self.assertNotIn('puertos', de_conexiones)
        # en la página, en ese mismo orden
        html = self.abre(switch.get_absolute_url()).content.decode()
        textos = [p['url'] for p in pestanas(switch, 'general')[1:]]
        sitios = posiciones(html, [f'href="{t}"'.replace('&', '&amp;') for t in textos])
        self.assertNotIn(-1, sitios)
        self.assertEqual(sitios, sorted(sitios))


class Permisos(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Aviso.objects.create(tipo='B', ip=str(cls.d.vm.ip_principal.direccion.ip), texto='Aviso para los permisos.')

    def test_solo_lectura_ve_las_tarjetas_sin_botones(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(self.d.vm.get_absolute_url())
        for titulo in ('Responsable', 'Software', 'Accesos', 'IPs', 'MACs'):
            self.assertContains(r, f'<h3 class="card-title">{titulo}</h3>', html=False)
        self.assertContains(r, 'Avisos del escáner')
        for boton in ('Poner responsable', '</i> Acceso</a>', '</i> IP</a>', '</i> MAC</a>', '</i> Software</a>',
                      '</i> Aplicación</a>', 'Quitarlo de esta máquina'):
            self.assertNotContains(r, boton)

    def test_uso_diario_ve_los_botones(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        r = self.abre(self.d.vm.get_absolute_url())
        for boton in ('Poner responsable', '</i> IP</a>', '</i> MAC</a>', '</i> Software</a>'):
            self.assertContains(r, boton)
        self.assertNotContains(r, '</i> Acceso</a>')                # los accesos, la administración

    def test_sin_ver_las_ips_no_hay_avisos(self):
        from django.contrib.auth.models import Permission, User
        solo = User.objects.create_user('solo-maquinas')
        solo.user_permissions.add(Permission.objects.get(codename='view_maquina'))
        self.client.force_login(solo)
        r = self.abre(self.d.vm.get_absolute_url())
        self.assertNotContains(r, 'Avisos del escáner')
        self.assertNotIn('conectada', r.context)                  # «Conectada a», con permiso de ver las MACs vistas
