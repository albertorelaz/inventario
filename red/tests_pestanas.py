"""
Las pestañas con la lista de otra tabla dentro de la ficha (nucleo.vistas.PestanaLista): las IPs de un segmento, los
puertos de una IP y las IPs, MACs y puertos de una máquina. Se ven con la cabecera y las pestañas de la ficha, con la
misma tabla, filtros, orden, páginas y exportación que la lista; la dirección de la lista filtrada sigue valiendo.
"""
import re
from urllib.parse import parse_qs, urlparse

from django.urls import reverse

from nucleo.pruebas import PruebaWeb, inet
from red.models import DireccionIP


class PestanaIPsDelSegmento(PruebaWeb):
    def url(self, consulta=''):
        return reverse('red:segmento_ips', args=[self.d.segmento.pk]) + consulta

    def ips(self, r):
        return [str(f.record) for f in r.context['table'].paginated_rows]

    def test_la_pestana_va_a_la_ficha_y_no_a_la_lista(self):
        pestanas = {p['clave']: p for p in self.abre(self.d.segmento.get_absolute_url()).context['pestanas']}
        self.assertEqual(pestanas['ips']['url'], self.url())
        self.assertEqual(pestanas['ips']['n'], self.d.segmento.ips().count())

    def test_con_la_cabecera_y_las_pestanas_del_segmento(self):
        r = self.abre(self.url())
        html = r.content.decode()
        self.assertTemplateUsed(r, 'nucleo/pestana_lista.html')
        # la cabecera del segmento (su red, Editar) y sus pestañas, con «Direcciones IP» marcada
        self.assertIn('10.20.0.0/23', html)
        self.assertIn(reverse('red:segmento_editar', args=[self.d.segmento.pk]), html)
        self.assertIn('aria-label="Pestañas de la ficha"', html)
        activa = [p['clave'] for p in r.context['pestanas'] if p['activa']]
        self.assertEqual(activa, ['ips'])
        self.assertEqual(r.context['menu_clave'], self.d.segmento.clave_menu())

    def test_solo_las_ips_del_segmento(self):
        ips = self.ips(self.abre(self.url()))
        self.assertIn('10.20.0.171', ips)
        self.assertIn('10.20.1.10', ips)
        DireccionIP.objects.create(direccion=inet('192.168.50.20/24'), estado='asignada')
        self.assertNotIn('192.168.50.20', self.ips(self.abre(self.url())))
        # la del otro VRF (10.20.0.171 en «Gestión») no es de este segmento: una sola vez
        self.assertEqual(self.ips(self.abre(self.url())).count('10.20.0.171'), 1)

    def test_filtros_orden_y_paginas(self):
        self.assertEqual(self.ips(self.abre(self.url('?estado=candidata'))), ['10.20.1.10'])
        ordenadas = self.ips(self.abre(self.url('?sort=-direccion')))
        self.assertEqual(ordenadas, sorted(ordenadas, key=lambda t: tuple(int(x) for x in t.split('.')), reverse=True))
        r = self.abre(self.url('?per_page=1&page=2'))
        self.assertEqual(len(self.ips(r)), 1)
        self.assertEqual(r.context['table'].page.number, 2)
        # los enlaces de ordenar y de las páginas se quedan en la pestaña
        tabla = r.content.decode().split('id="tabla"')[1]
        self.assertRegex(tabla, r'href="\?[^"]*page=1')
        self.assertNotIn(f'{reverse("red:direccionip_lista")}?', tabla)

    def test_el_segmento_no_se_pinta_como_filtro_ni_se_puede_quitar(self):
        r = self.abre(self.url('?estado=asignada'))
        html = r.content.decode()
        formulario = html.split('class="inv-lista-filtros"')[1].split('</form>')[0]
        self.assertNotIn('name="segmento"', formulario)
        self.assertIn('name="estado"', formulario)
        self.assertIn(f'hx-get="{self.url()}"', html)
        self.assertTrue(r.context['hay_filtros'])
        self.assertFalse(self.abre(self.url()).context['hay_filtros'])

    def test_al_filtrar_htmx_pide_solo_la_tabla(self):
        r = self.abre(self.url('?estado=candidata'), HTTP_HX_REQUEST='true')
        html = r.content.decode()
        self.assertTrue(html.lstrip().startswith('<div id="tabla">'))
        self.assertNotIn('Pestañas de la ficha', html)
        self.assertIn('10.20.1.10', html)

    def test_exportar_lo_que_se_ve(self):
        r = self.abre(self.url('?estado=candidata'))
        consulta = parse_qs(urlparse(r.context['url_exportar']).query)
        self.assertEqual(consulta['segmento'], [str(self.d.segmento.pk)])
        self.assertEqual(consulta['estado'], ['candidata'])
        self.assertTrue(r.context['url_exportar'].startswith(reverse('red:direccionip_exportar')))
        texto = self.abre(r.context['url_exportar'] + 'formato=csv').content.decode('utf-8-sig')
        self.assertIn('10.20.1.10', texto)
        self.assertNotIn('10.20.0.171', texto)

    def test_anadir_e_importar(self):
        html = self.abre(self.url()).content.decode()
        self.assertIn(f'href="{reverse("red:direccionip_nuevo")}"', html)
        self.assertIn('Importar', html)

    def test_la_direccion_de_antes_sigue_valiendo(self):
        r = self.abre(reverse('red:direccionip_lista') + f'?segmento={self.d.segmento.pk}')
        self.assertTemplateUsed(r, 'nucleo/lista.html')
        self.assertIn('10.20.0.171', [str(f.record) for f in r.context['table'].page.object_list])

    def test_los_enlaces_de_la_ficha_van_a_la_pestana(self):
        html = self.abre(self.d.segmento.get_absolute_url()).content.decode()
        self.assertNotIn(f'{reverse("red:direccionip_lista")}?segmento=', html)
        self.assertIn(self.url('?estado=candidata'), html.replace('&amp;', '&'))

    def test_sin_permiso_para_ver_ips(self):
        # quien ve el segmento pero no las IPs no las ve tampoco en su pestaña (como en la lista: 403)
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Permission
        u = get_user_model().objects.create_user('solo.segmentos', '', None)
        u.user_permissions.add(Permission.objects.get(codename='view_segmento'))
        self.client.force_login(u)
        self.abre(self.d.segmento.get_absolute_url())
        self.abre(self.url(), codigo=403)
        self.abre(reverse('red:direccionip_lista') + f'?segmento={self.d.segmento.pk}', codigo=403)
        u.user_permissions.add(Permission.objects.get(codename='view_direccionip'))
        r = self.abre(self.url())
        # sin permiso para dar de alta IPs, sin «Añadir»
        self.assertNotIn(f'href="{reverse("red:direccionip_nuevo")}"', r.content.decode())

    def test_un_filtro_que_no_vale(self):
        r = self.abre(self.url('?estado=no-existe'))
        self.assertEqual(self.ips(r), [])


class OtrasPestanasConLista(PruebaWeb):
    def test_puertos_de_la_ip(self):
        from red.models import PuertoAbierto
        PuertoAbierto.objects.create(ip=self.d.ip_pc, puerto=3389, protocolo='tcp', estado='abierto')
        url = reverse('red:direccionip_puertos', args=[self.d.ip_pc.pk])
        pestanas = {p['clave']: p for p in self.abre(self.d.ip_pc.get_absolute_url()).context['pestanas']}
        self.assertEqual(pestanas['puertos']['url'], url)
        r = self.abre(url)
        self.assertEqual([p['clave'] for p in r.context['pestanas'] if p['activa']], ['puertos'])
        self.assertIn('3389/tcp', r.content.decode())
        # los puertos no se dan de alta a mano: sin «Añadir»
        self.assertIsNone(r.context['url_nuevo'])

    def test_ips_macs_y_puertos_de_la_maquina(self):
        pestanas = {p['clave']: p for p in self.abre(self.d.pc.get_absolute_url()).context['pestanas']}
        for clave, esperado in (('ips', '10.20.0.171'), ('macs', '02:AA:BB:CC:DD:01'), ('puertos', None)):
            with self.subTest(clave):
                url = reverse(f'maquinas:maquina_{clave}', args=[self.d.pc.pk])
                self.assertEqual(pestanas[clave]['url'], url)
                r = self.abre(url)
                html = r.content.decode()
                self.assertEqual([p['clave'] for p in r.context['pestanas'] if p['activa']], [clave])
                # la máquina la fija la pestaña: sin la etiqueta «Máquina: …» para quitarla
                self.assertNotIn('Quitar este filtro', html)
                if esperado:
                    self.assertIn(esperado, html)
                self.assertNotIn('srv-web', re.sub(r'<aside.*?</aside>', '', html, flags=re.S).split('id="tabla"')[1])
        # «Añadir» una MAC desde la pestaña la da de alta en esta máquina
        r = self.abre(reverse('maquinas:maquina_macs', args=[self.d.pc.pk]))
        self.assertEqual(r.context['url_nuevo'], reverse('maquinas:mac_nuevo') + f'?maquina={self.d.pc.pk}')
