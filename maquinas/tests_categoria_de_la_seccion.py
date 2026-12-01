"""
La categoría en el alta y la edición de una máquina (MaquinaFormulario, maquinas.vistas.ConSeccion): su Tipo es la
sección del menú (Máquinas de usuario, Servidores, Dispositivos). Desde la lista de una categoría, solo las de esa
sección, con la de la lista ya puesta y un enlace a todas; al editar, las de la sección de la suya; sin sección, todas
agrupadas por sección. Al guardar se comprueba la sección (no se fía del navegador) y una máquina que se edita conserva
su categoría. Y el aviso si el tipo (física o virtual) no casa con el de todas las demás máquinas de su categoría.
"""
import re

from django.contrib.messages import get_messages
from django.urls import reverse

from nucleo.pruebas import PruebaWeb

from .models import CategoriaMaquina, Maquina


class CategoriaSegunLaSeccion(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}

    def desplegable(self, url):
        html = self.abre(url).content.decode()
        return html, re.search(r'<select name="categoria".*?</select>', html, re.S).group(0)

    def opciones(self, select):
        return re.findall(r'<option value="\d+"[^>]*>([^<]*)</option>', select)

    def alta(self, consulta='', **datos):
        datos = {'tipo': 'fisica', 'nombre': 'equipo-nuevo', 'estado': 'activa', **datos}
        return self.client.post(reverse('maquinas:maquina_nuevo') + consulta, datos)

    def test_anadir_desde_la_lista_de_una_categoria(self):
        # el «Añadir» de la lista de «Hipervisor» (Servidores) lleva la categoría
        r = self.abre(reverse('maquinas:maquina_lista') + '?categoria_nombre=Hipervisor')
        url = r.context['url_nuevo']
        self.assertIn(f'categoria={self.cat["Hipervisor"].pk}', url)
        html, select = self.desplegable(url)
        servidores = sorted(c.nombre for c in self.cat.values() if c.tipo == 'servidor')
        self.assertEqual(self.opciones(select), servidores)
        self.assertNotIn('Switch', select)
        self.assertNotIn('<optgroup', select)
        self.assertRegex(select, rf'<option value="{self.cat["Hipervisor"].pk}" selected>Hipervisor</option>')
        # la sección es el Tipo del formulario, y el enlace para ver todas
        self.assertRegex(html, r'(?s)<select name="tipo_categoria"[^>]*>.*?<option value="servidor" selected>')
        enlace = re.search(r'<a href="([^"]*)">Ver todas las categorías</a>', html).group(1).replace('&amp;', '&')
        self.assertIn('todas=1', enlace)
        self.assertIn(f'categoria={self.cat["Hipervisor"].pk}', enlace)
        self.assertIn('Las de «Servidores».', html)

    def test_ver_todas_las_categorias(self):
        url = reverse('maquinas:maquina_nuevo') + f'?categoria={self.cat["Hipervisor"].pk}&todas=1'
        html, select = self.desplegable(url)
        self.assertIn('Switch', select)
        self.assertNotRegex(html, r'<option value="servidor" selected>')
        self.assertRegex(select, rf'<option value="{self.cat["Hipervisor"].pk}" selected>Hipervisor</option>')

    def test_con_la_seccion_en_la_direccion(self):
        _, select = self.desplegable(reverse('maquinas:maquina_nuevo') + '?seccion=dispositivo')
        self.assertIn('Impresora', self.opciones(select))
        self.assertNotIn('Sobremesa', self.opciones(select))
        self.assertNotIn('Switch', self.opciones(select))       # es de Comunicaciones y seguridad
        _, select = self.desplegable(reverse('maquinas:maquina_nuevo') + '?seccion=red')
        self.assertEqual(self.opciones(select), ['Firewall', 'Punto de acceso wifi', 'Router', 'Switch', 'WAF'])
        # una sección que no existe es como ninguna
        _, select = self.desplegable(reverse('maquinas:maquina_nuevo') + '?seccion=otra')
        self.assertIn('<optgroup', select)

    def test_sin_seccion_todas_agrupadas_por_seccion_y_por_nombre(self):
        editar = reverse('maquinas:maquina_editar', args=[self.d.pc.pk])
        for url in (reverse('maquinas:maquina_nuevo'), reverse('maquinas:maquina_nuevo') + '?tipo=virtual',
                    f'{editar}?todas=1'):
            with self.subTest(url=url):
                html, select = self.desplegable(url)
                grupos = re.findall(r'<optgroup label="([^"]*)">(.*?)</optgroup>', select, re.S)
                self.assertEqual([g for g, _ in grupos], ['Máquinas de usuario', 'Servidores',
                                                          'Comunicaciones y seguridad', 'Dispositivos'])
                tipos = {'Máquinas de usuario': 'usuario', 'Servidores': 'servidor',
                         'Comunicaciones y seguridad': 'red', 'Dispositivos': 'dispositivo'}
                for grupo, opciones in grupos:
                    nombres = self.opciones(opciones)
                    self.assertEqual(nombres, sorted(c.nombre for c in self.cat.values() if c.tipo == tipos[grupo]))
                self.assertNotIn('Ver todas las categorías', html)
        # al editar, la suya puesta, con las de su sección y el enlace a todas
        html, select = self.desplegable(editar)
        self.assertRegex(select, rf'<option value="{self.cat["Sobremesa"].pk}" selected>Sobremesa</option>')
        self.assertNotIn('Switch', select)
        self.assertIn('Ver todas las categorías', html)

    def test_al_guardar_no_vale_una_de_otra_seccion(self):
        r = self.alta(tipo_categoria='servidor', categoria=self.cat['Switch'].pk)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Esa categoría no es de «Servidores».')
        self.assertFalse(Maquina.objects.filter(nombre='equipo-nuevo').exists())
        # aunque la dirección diga otra cosa: manda lo que se envía
        r = self.alta(f'?categoria={self.cat["Switch"].pk}', tipo_categoria='servidor', categoria=self.cat['Switch'].pk)
        self.assertContains(r, 'Esa categoría no es de «Servidores».')
        # la de su sección, sí
        r = self.alta(tipo_categoria='servidor', categoria=self.cat['Hipervisor'].pk)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Maquina.objects.get(nombre='equipo-nuevo').categoria, self.cat['Hipervisor'])

    def test_sin_seccion_vale_cualquiera(self):
        self.assertEqual(self.alta(categoria=self.cat['Switch'].pk).status_code, 302)
        self.assertEqual(self.alta(nombre='otro', categoria=self.cat['VDI'].pk).status_code, 302)

    def test_al_editar_conserva_la_suya_aunque_sea_de_otra_seccion(self):
        url = reverse('maquinas:maquina_editar', args=[self.d.pc.pk]) + '?seccion=servidor'
        _, select = self.desplegable(url)
        self.assertIn('Sobremesa', self.opciones(select))          # la suya, aunque sea de usuario
        self.assertNotIn('Portátil', self.opciones(select))
        datos = {'tipo': 'fisica', 'nombre': 'OFICINAPC042', 'estado': 'activa', 'tipo_categoria': 'servidor',
                 'categoria': self.cat['Sobremesa'].pk, 'sede': self.d.sede.pk, 'modelo': self.d.modelo_pc.pk,
                 'num_inventario': 'INV-0042', 'etiquetas': [self.d.etiqueta.pk]}
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        datos['categoria'] = self.cat['Portátil'].pk
        self.assertContains(self.client.post(url, datos), 'Esa categoría no es de «Servidores».')

    def test_aviso_si_el_tipo_no_casa_con_la_categoria(self):
        vdi = self.cat['VDI']
        for n in range(3):
            Maquina.objects.create(nombre=f'vdi-{n}', tipo='virtual', categoria=vdi)

        def avisos(r):
            return [str(m) for m in get_messages(r.wsgi_request) if m.level_tag == 'warning']

        r = self.alta(categoria=vdi.pk)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(avisos(r), ['Las otras 3 máquinas de la categoría «VDI» son máquinas virtuales y esta es '
                                     'equipo físico: comprueba el tipo o la categoría.'])
        # se guarda igual: solo avisa
        self.assertTrue(Maquina.objects.filter(nombre='equipo-nuevo', categoria=vdi).exists())
        self.abre('/')                  # enseña el aviso (y se gasta)
        # del mismo tipo que las demás, nada
        self.assertEqual(avisos(self.alta(tipo='virtual', nombre='vdi-nueva', categoria=vdi.pk)), [])

    def test_sin_aviso_con_pocas_o_de_los_dos_tipos(self):
        def avisos(r):
            return [str(m) for m in get_messages(r.wsgi_request) if m.level_tag == 'warning']

        # «Servidor» tiene físicas y virtuales: nada
        Maquina.objects.create(nombre='srv-fisico', tipo='fisica', categoria=self.cat['Servidor'])
        Maquina.objects.create(nombre='srv-fisico-2', tipo='fisica', categoria=self.cat['Servidor'])
        Maquina.objects.create(nombre='srv-fisico-3', tipo='fisica', categoria=self.cat['Servidor'])
        self.assertEqual(avisos(self.alta(tipo='virtual', categoria=self.cat['Servidor'].pk)), [])
        # con solo dos del otro tipo, tampoco
        Maquina.objects.create(nombre='nas-1', tipo='fisica', categoria=self.cat['NAS'])
        Maquina.objects.create(nombre='nas-2', tipo='fisica', categoria=self.cat['NAS'])
        self.assertEqual(avisos(self.alta(tipo='virtual', nombre='nas-virtual', categoria=self.cat['NAS'].pk)), [])
