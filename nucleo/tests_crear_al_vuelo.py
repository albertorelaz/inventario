"""
Crear al vuelo (nucleo/crear.py): el botón «+» junto a los desplegables de los formularios abre el alta de lo que se
elige en él en una ventana (nucleo/ventana.html, inventario.js) y, al guardar, lo deja elegido. Es el alta de siempre:
la misma vista, los mismos permisos y el mismo historial, con los campos con el prefijo «ventana-».
"""
import json
import re
from html import unescape

from django.urls import get_resolver, reverse

from maquinas.formularios import AccesoFormulario, CategoriaMaquinaFormulario, MaquinaFormulario
from maquinas.models import CategoriaMaquina, Maquina
from perifericos.formularios import PerifericoFormulario
from ubicaciones.formularios import UbicacionFormulario
from ubicaciones.models import Ubicacion

from .ficha import url_de
from .historial import eventos
from .models import Ajustes
from .pruebas import PruebaWeb
from .rutas import PAGINAS

# lo que manda htmx: sin esta cabecera, el alta es la página de siempre
HX = {'HTTP_HX_REQUEST': 'true'}


class ConPrefijo(PruebaWeb):
    """El formulario de la ventana lleva el prefijo «ventana-»: lee lo enviado con él, y los desplegables que htmx
    vuelve a llenar al cambiar otro mandan el prefijo a su vista."""

    def test_lo_enviado_con_el_prefijo(self):
        sede, categoria = self.d.sede.pk, self.d.categorias['Servidor'].pk
        self.assertEqual(UbicacionFormulario(data={'ventana-sede': str(sede)}, prefix='ventana').sede_elegida(), sede)
        self.assertEqual(UbicacionFormulario(data={'sede': str(sede)}).sede_elegida(), sede)
        # con prefijo, lo que llega sin él no es de este formulario
        self.assertIsNone(UbicacionFormulario(data={'sede': str(sede)}, prefix='ventana').sede_elegida())
        formulario = MaquinaFormulario(data={'ventana-categoria': str(categoria)}, prefix='ventana')
        self.assertEqual(formulario._valor_inicial('categoria'), str(categoria))

    def test_los_desplegables_que_se_vuelven_a_llenar(self):
        # sin prefijo, como siempre
        self.assertEqual(UbicacionFormulario().fields['sede'].widget.attrs['hx-vals'], '{}')
        self.assertNotIn('hx-vals', MaquinaFormulario().fields['tipo_categoria'].widget.attrs)
        # con el de la ventana: el desplegable que se llena es el suyo, y su vista sabe el prefijo
        casos = [(UbicacionFormulario, 'sede', '#id_ventana-padre'),
                 (MaquinaFormulario, 'tipo_categoria', '#id_ventana-categoria'),
                 (CategoriaMaquinaFormulario, 'tipo', '#id_ventana-se_presta'),
                 (PerifericoFormulario, 'sede', '#id_ventana-ubicacion'),
                 (AccesoFormulario, 'maquina', '#id_ventana-ip')]
        for formulario, campo, destino in casos:
            with self.subTest(formulario.__name__):
                attrs = formulario(prefix='ventana').fields[campo].widget.attrs
                self.assertEqual(attrs['hx-target'], destino)
                self.assertEqual(json.loads(attrs['hx-vals'])['prefijo'], 'ventana')


class LaVentana(PruebaWeb):
    """El alta de siempre pedida para la ventana (?ventana=1 y por htmx): solo el formulario, con el prefijo
    «ventana-»; al guardar, sin página (204) y lo creado en la cabecera HX-Trigger."""

    def setUp(self):
        super().setUp()
        self.nueva = url_de(Ubicacion, 'nuevo')

    def datos(self, **cambios):
        """Lo que manda la ventana al guardar una ubicación nueva."""
        datos = {'sede': self.d.sede.pk, 'nombre': 'Almacén de pruebas', 'estado': 'activa', **cambios}
        return {f'ventana-{k}': v for k, v in datos.items()}

    def test_el_alta_sin_la_pagina(self):
        sede = self.d.sede.pk
        r = self.abre(f'{self.nueva}?ventana=1&sede={sede}', **HX)
        self.assertTemplateUsed(r, 'nucleo/ventana.html')
        self.assertTemplateNotUsed(r, 'base.html')
        self.assertContains(r, 'data-inv-ventana-formulario')
        self.assertContains(r, 'name="ventana-nombre"')
        self.assertContains(r, 'id="id_ventana-sede"')
        self.assertContains(r, f'<option value="{sede}" selected>Sede central</option>', html=True)
        self.assertContains(r, 'csrfmiddlewaretoken')
        self.assertContains(r, '<h2 class="modal-title" id="inv-ventana-titulo">Añadir ubicación</h2>')
        self.assertContains(r, f'hx-post="{self.nueva}?ventana=1&amp;sede={sede}"')
        self.assertEqual(r.context['form'].prefix, 'ventana')

    def test_sin_htmx_la_pagina_de_siempre(self):
        for url, extra in ((f'{self.nueva}?ventana=1', {}), (f'{self.nueva}?ventana=0', HX)):
            with self.subTest(url):
                r = self.abre(url, **extra)
                self.assertTemplateUsed(r, 'nucleo/formulario.html')
                self.assertIsNone(r.context['form'].prefix)
                self.assertIs(r.context['ventana'], False)

    def test_al_guardar_dice_que_ha_creado(self):
        r = self.client.post(f'{self.nueva}?ventana=1', self.datos(), **HX)
        self.assertEqual(r.status_code, 204)
        self.assertEqual(r.content, b'')
        u = Ubicacion.objects.get(nombre='Almacén de pruebas')
        self.assertTrue(r['HX-Trigger'].isascii())
        self.assertEqual(json.loads(r['HX-Trigger']), {'inv-creado': {
            'id': str(u.pk), 'texto': u.texto_completo(),
            'avisos': [{'nivel': 'success', 'texto': f'Se ha guardado «{u}».'}]}})
        # lo que dice va en la respuesta, no en los mensajes de la página siguiente
        self.assertNotContains(self.abre('/'), 'Se ha guardado')

    def test_el_historial_como_en_la_pagina(self):
        self.client.post(f'{self.nueva}?ventana=1', self.datos(nombre='Sala por la ventana'), **HX)
        self.client.post(self.nueva, {'sede': self.d.sede.pk, 'nombre': 'Sala por la página', 'estado': 'activa'})
        en_la_ventana = eventos(Ubicacion.objects.get(nombre='Sala por la ventana'))[0]
        en_la_pagina = eventos(Ubicacion.objects.get(nombre='Sala por la página'))[0]
        self.assertEqual(en_la_ventana['quien'], en_la_pagina['quien'])
        self.assertEqual((en_la_ventana['pagina'], en_la_pagina['pagina']), (self.nueva, self.nueva))

    def test_con_errores_otra_vez_el_formulario(self):
        antes = Ubicacion.objects.count()
        r = self.client.post(f'{self.nueva}?ventana=1', self.datos(nombre=''), **HX)
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'nucleo/ventana.html')
        self.assertContains(r, 'is-invalid')
        self.assertNotIn('HX-Trigger', r)
        self.assertEqual(Ubicacion.objects.count(), antes)

    def test_sin_permiso_no(self):
        # «Uso diario» no crea ubicaciones: ni la ventana ni guardar desde ella
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        antes = Ubicacion.objects.count()
        self.assertEqual(self.client.get(f'{self.nueva}?ventana=1', **HX).status_code, 403)
        self.assertEqual(self.client.post(f'{self.nueva}?ventana=1', self.datos(), **HX).status_code, 403)
        self.assertEqual(Ubicacion.objects.count(), antes)
        # sin entrar, a la página de entrar (inventario.js no la pinta en la ventana)
        self.client.logout()
        r = self.client.get(f'{self.nueva}?ventana=1', **HX)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith(reverse('login')))

    def test_los_avisos_tambien(self):
        # una física en una categoría con tres virtuales: se guarda, con su aviso
        categoria = CategoriaMaquina.objects.create(nombre='Categoría de pruebas', tipo='usuario')
        for n in range(3):
            Maquina.objects.create(nombre=f'vdi-pruebas-{n}', tipo='virtual', categoria=categoria)
        datos = {'tipo_categoria': 'usuario', 'categoria': categoria.pk, 'nombre': 'pc-pruebas-fisico',
                 'tipo': 'fisica', 'estado': 'activa'}
        r = self.client.post(url_de(Maquina, 'nuevo') + '?ventana=1', {f'ventana-{k}': v for k, v in datos.items()},
                             **HX)
        self.assertEqual(r.status_code, 204)
        avisos = json.loads(r['HX-Trigger'])['inv-creado']['avisos']
        self.assertEqual([a['nivel'] for a in avisos], ['success', 'warning'])

    def test_sin_ver_todas_las_categorias_en_la_ventana(self):
        # el enlace llevaría a otra página: en la ventana, el Tipo vacío las enseña todas
        url = url_de(Maquina, 'nuevo')
        self.assertNotContains(self.abre(f'{url}?ventana=1&seccion=servidor', **HX), 'Ver todas las categorías')
        self.assertContains(self.abre(f'{url}?seccion=servidor'), 'Ver todas las categorías')

    def test_cada_alta_se_abre_en_la_ventana(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        get_resolver().url_patterns         # PAGINAS se rellena al cargar las URLs
        for modelo in PAGINAS:
            url = url_de(modelo, 'nuevo')
            if not url:
                continue                    # sin alta a mano (los puertos abiertos, los equipos descubiertos)
            with self.subTest(modelo=modelo.__name__):
                r = self.abre(f'{url}?ventana=1', **HX)
                self.assertTemplateUsed(r, 'nucleo/ventana.html')
                html = r.content.decode()
                self.assertNotIn('data-inv-crear', html)
                # todos sus campos con el prefijo: no se confunden con los del formulario de la página
                nombres = re.findall(r'<(?:input|select|textarea)\b[^>]*?\bname="([^"]+)"', html)
                self.assertTrue(nombres)
                self.assertEqual([n for n in nombres if n != 'csrfmiddlewaretoken' and not n.startswith('ventana-')],
                                 [])
                # y los desplegables que se vuelven a llenar mandan el prefijo a su vista
                for etiqueta in re.findall(r'<[a-z]+\b[^>]*\bhx-get="[^"]*"[^>]*>', html):
                    valores = re.search(r'\bhx-vals="([^"]*)"', etiqueta)
                    self.assertIsNotNone(valores, etiqueta)
                    self.assertEqual(json.loads(unescape(valores.group(1))).get('prefijo'), 'ventana', etiqueta)
