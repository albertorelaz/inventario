"""
Crear al vuelo (nucleo/crear.py): el botón «+» junto a los desplegables de los formularios abre el alta de lo que se
elige en él en una ventana (nucleo/ventana.html, inventario.js) y, al guardar, lo deja elegido. Es el alta de siempre:
la misma vista, los mismos permisos y el mismo historial, con los campos con el prefijo «ventana-».
"""
import json
import re
from html import unescape
from urllib.parse import parse_qs, urlparse

from django import forms
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase
from django.urls import get_resolver, reverse
from django.utils import timezone

from certificados.models import Certificado
from descubrimiento.formularios import DarDeAltaFormulario
from maquinas.formularios import AccesoFormulario, CategoriaMaquinaFormulario, MaquinaFormulario
from maquinas.models import Acceso, CategoriaMaquina, Maquina
from perifericos.formularios import PerifericoFormulario
from prestamos.models import Prestamo
from red.models import DireccionIP
from ubicaciones.formularios import UbicacionFormulario
from ubicaciones.models import Ubicacion

from .crear import boton, no_vale
from .ficha import url_de
from .historial import eventos, modelo_eventos
from .models import Ajustes
from .pruebas import PruebaWeb
from .rutas import PAGINAS
from .templatetags.inventario import campo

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

    def test_lo_de_htmx_del_formulario_no_lo_heredan_sus_campos(self):
        # los desplegables de dentro que htmx vuelve a llenar llevan lo suyo: si heredaran el botón que se desactiva
        # al guardar, htmx no lo encontraría dentro de ellos y lo diría en la consola del navegador
        html = self.abre(f'{self.nueva}?ventana=1', **HX).content.decode()
        formulario = re.search(r'<form\b[^>]*>', html).group(0)
        propios = set(re.findall(r'\b(hx-[a-z-]+)=', formulario)) - {'hx-post', 'hx-disinherit'}
        self.assertIn('hx-disabled-elt', propios)
        no_heredados = re.search(r'\bhx-disinherit="([^"]*)"', formulario).group(1).split()
        self.assertEqual(set(no_heredados), propios)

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
            'id': str(u.pk), 'texto': u.texto_completo(), 'corto': str(u),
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


class ElBoton(PruebaWeb):
    """El «+» junto a los desplegables de algo que tiene alta y que quien mira puede crear; con lo que su alta toma
    de otros campos (CREAR_CON) o lleva siempre (CREAR_FIJO)."""

    def test_en_el_formulario_de_una_maquina(self):
        r = self.abre(url_de(Maquina, 'nuevo'))
        ubicacion = url_de(Ubicacion, 'nuevo')
        self.assertContains(r, f'<button type="button" class="btn btn-icon inv-crear" '
                               f'data-inv-crear="{ubicacion}?ventana=1&amp;para=maquinas.maquina.ubicacion" '
                               f'data-inv-crear-con="sede=sede" aria-haspopup="dialog" title="Crear ubicación" '
                               f'aria-label="Crear ubicación"><i class="ti ti-plus" aria-hidden="true"></i></button>')
        # el anfitrión nuevo, un servidor físico; la categoría nueva, del tipo elegido
        self.assertContains(r, f'data-inv-crear="{url_de(Maquina, "nuevo")}?ventana=1&amp;tipo=fisica&amp;'
                               f'seccion=servidor&amp;para=maquinas.maquina.host" data-inv-crear-con="" '
                               f'aria-haspopup="dialog" title="Crear máquina"')
        self.assertContains(r, 'data-inv-crear-con="tipo=tipo_categoria" aria-haspopup="dialog" '
                               'title="Crear categoría de máquina"')
        con = set(re.findall(r'<div class="inv-con-crear" data-inv-con-crear><select name="([^"]+)"',
                             r.content.decode()))
        self.assertLessEqual({'ubicacion', 'host', 'categoria', 'responsable', 'departamento', 'modelo'}, con)
        self.assertNotIn('ip_principal', con)          # las IPs de la máquina se añaden desde su ficha

    def test_cada_boton_es_el_de_su_campo(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        get_resolver().url_patterns         # PAGINAS se rellena al cargar las URLs
        con_boton = re.compile(r'<div class="inv-con-crear" data-inv-con-crear><select name="([^"]+)"[^>]*>.*?'
                               r'</select>(<button .*?</button>)</div>', re.S)
        for modelo in PAGINAS:
            url = url_de(modelo, 'nuevo')
            if not url:
                continue
            with self.subTest(modelo=modelo.__name__):
                r = self.abre(url)
                formulario = r.context['form']
                pintados = dict(con_boton.findall(r.content.decode()))
                for nombre, html in pintados.items():
                    self.assertEqual(html, str(boton(formulario[nombre], self.admin)), nombre)
                # y al revés: cada campo que lo lleva, con él
                self.assertEqual(set(pintados), {c.name for c in formulario.visible_fields() if boton(c, self.admin)})

    def test_solo_a_quien_puede_crearlo(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        r = self.abre(url_de(Maquina, 'nuevo'))
        for texto in ('Crear persona', 'Crear grupo de personas', 'Crear modelo de equipo', 'Crear máquina'):
            self.assertContains(r, f'title="{texto}"')
        for texto in ('Crear ubicación', 'Crear sede', 'Crear categoría de máquina', 'Crear etiqueta',
                      'Crear proveedor', 'Crear software', 'Crear perfil de acceso', 'Crear sistema operativo',
                      'Crear clúster'):
            self.assertNotContains(r, f'title="{texto}"')

    def test_donde_no_sale(self):
        # la VRF, solo con «Usa VRF» (sin él va oculta)
        ip_nueva = url_de(DireccionIP, 'nuevo')
        self.assertNotContains(self.abre(ip_nueva), 'title="Crear VRF"')
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        self.assertContains(self.abre(ip_nueva), 'title="Crear VRF"')
        # el clúster de una virtual alojada: es el de su anfitrión
        html = self.abre(url_de(Maquina, 'editar', self.d.vm.pk)).content.decode()
        self.assertNotIn('data-inv-con-crear><select name="cluster"', html)
        # «Sustituye a» de un certificado: el que este renueva ya existe
        html = self.abre(url_de(Certificado, 'nuevo')).content.decode()
        self.assertNotIn('data-inv-con-crear><select name="sustituye_a"', html)
        # el modelo, al dar de alta un equipo descubierto: ya están «Fabricante nuevo» y «Modelo nuevo»
        alta = DarDeAltaFormulario(usuario=self.admin)
        self.assertEqual(boton(alta['modelo'], self.admin), '')
        self.assertNotEqual(boton(alta['categoria'], self.admin), '')

        # ni en un formulario que no es el de una tabla
        class Suelto(forms.Form):
            maquina = forms.ModelChoiceField(Maquina.objects.all())

        self.assertEqual(boton(Suelto()['maquina'], self.admin), '')

    def test_las_declaraciones_valen(self):
        # lo que dice cada formulario son campos suyos, y lo que pasa al alta, campos de ese alta
        get_resolver().url_patterns
        for formulario in {*PAGINAS.values(), DarDeAltaFormulario}:
            campos = formulario.base_fields
            with self.subTest(formulario.__name__):
                for nombre in (*formulario.SIN_CREAR, *formulario.CREAR_CON, *formulario.CREAR_FIJO):
                    self.assertIn(nombre, campos)
                for nombre in formulario.CREAR_SOLO:
                    self.assertIsInstance(campos.get(nombre), forms.ModelChoiceField, nombre)
                for nombre, con in formulario.CREAR_CON.items():
                    del_alta = PAGINAS[campos[nombre].queryset.model].base_fields
                    for param, otro in con.items():
                        self.assertIn(otro, campos)
                        self.assertIn(param, del_alta)
                for nombre, fijo in formulario.CREAR_FIJO.items():
                    del_alta = PAGINAS[campos[nombre].queryset.model].base_fields
                    for param in fijo:
                        self.assertTrue(param in del_alta or param == 'seccion', param)     # seccion: ConSeccion

    def test_en_la_ventana_no_hay_desplegables_que_dependen(self):
        # inventario.js prepara los desplegables que dependen de otro (nucleo.filtros.SelectQueDepende) al abrir la
        # página, no en lo que llega por htmx: ningún alta que se abre en la ventana los lleva
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        get_resolver().url_patterns
        destinos = {c.queryset.model for f in {*PAGINAS.values(), DarDeAltaFormulario} for c in f.base_fields.values()
                    if isinstance(c, forms.ModelChoiceField)}
        destinos = [m for m in destinos if m in PAGINAS and url_de(m, 'nuevo')]
        self.assertIn(Ubicacion, destinos)
        for modelo in destinos:
            with self.subTest(modelo=modelo.__name__):
                self.assertNotContains(self.abre(url_de(modelo, 'nuevo') + '?ventana=1', **HX), 'data-inv-depende')

    def test_la_ventana_va_fuera_de_los_formularios(self):
        html = self.abre(url_de(Maquina, 'nuevo')).content.decode()
        self.assertLess(html.rindex('</form>'), html.index('id="inv-ventana"'))
        self.assertIn('data-bs-backdrop="static"', html)
        self.assertIn('aria-labelledby="inv-ventana-titulo"', html)


class LoQueValeEnLaPagina(PruebaWeb):
    """Lo creado en la ventana tiene que poderse elegir en el desplegable desde el que se abrió (?para=, del «+»): si
    no (un anfitrión sin categoría de servidor, una máquina que no se presta), no se guarda, ni en el historial, y la
    ventana dice por qué. Lo que vale se guarda, y la página con ello también."""

    def url_del_boton(self, pagina, nombre):
        """Lo que pide el «+» del desplegable `nombre` del formulario de `pagina` (sin lo que toma de la página)."""
        html = self.abre(pagina).content.decode()
        hallado = re.search(rf'<select name="{nombre}"[^>]*>.*?</select><button [^>]*data-inv-crear="([^"]+)"', html,
                            re.S)
        self.assertIsNotNone(hallado, nombre)
        return unescape(hallado.group(1))

    def guarda(self, url, codigo, **datos):
        r = self.client.post(url, {f'ventana-{k}': v for k, v in datos.items()}, **HX)
        self.assertEqual(r.status_code, codigo)
        return r

    def no_se_guarda(self, r, texto):
        self.assertTemplateUsed(r, 'nucleo/ventana.html')
        self.assertNotIn('HX-Trigger', r)
        self.assertEqual(r.context['form'].non_field_errors(), [texto])
        self.assertContains(r, f'<div>{texto}</div>')

    def test_un_anfitrion_que_no_es_de_servidor_no_se_guarda(self):
        url = self.url_del_boton(url_de(Maquina, 'nuevo'), 'host')
        self.assertIn('para=maquinas.maquina.host', url)
        antes = Maquina.objects.count()
        r = self.guarda(url, 200, nombre='host-pruebas-01', tipo='fisica', estado='activa')
        self.no_se_guarda(r, 'En «Alojada en» solo se puede elegir un equipo físico de una categoría de tipo Servidor.')
        self.assertContains(r, 'value="host-pruebas-01"')          # lo escrito sigue ahí
        self.assertEqual(Maquina.objects.count(), antes)
        self.assertFalse(modelo_eventos(Maquina).objects.filter(nombre='host-pruebas-01').exists())
        # de servidor pero retirada: como lo dice la página
        r = self.guarda(url, 200, tipo_categoria='servidor', categoria=self.d.categorias['Hipervisor'].pk,
                        nombre='host-pruebas-01', tipo='fisica', estado='retirada')
        self.no_se_guarda(r, 'En «Alojada en» esa opción no se puede elegir: retirada.')
        self.assertEqual(Maquina.objects.count(), antes)

    def test_un_anfitrion_de_servidor_se_guarda_y_la_virtual_con_el(self):
        servidor = self.d.categorias['Servidor']
        url = self.url_del_boton(url_de(Maquina, 'nuevo'), 'host')
        self.guarda(url, 204, tipo_categoria='servidor', categoria=self.d.categorias['Hipervisor'].pk,
                    nombre='host-pruebas-02', tipo='fisica', estado='activa')
        host = Maquina.objects.get(nombre='host-pruebas-02')
        r = self.client.post(url_de(Maquina, 'nuevo'), {'tipo_categoria': 'servidor', 'categoria': servidor.pk,
                                                         'nombre': 'vm-pruebas-03', 'tipo': 'virtual',
                                                         'estado': 'activa', 'host': host.pk})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Maquina.objects.get(nombre='vm-pruebas-03').host, host)

    def test_lo_prestado_tiene_que_ser_de_lo_que_se_presta(self):
        pagina = url_de(Prestamo, 'nuevo')
        url = self.url_del_boton(pagina, 'maquina')
        no_se_presta = CategoriaMaquina.objects.create(nombre='Categoría de pruebas', tipo='usuario', se_presta=False)
        for categoria in ({}, {'tipo_categoria': 'usuario', 'categoria': no_se_presta.pk}):
            with self.subTest(categoria=bool(categoria)):
                r = self.guarda(url, 200, nombre='portatil-pruebas-01', tipo='fisica', estado='activa', **categoria)
                self.no_se_guarda(r, 'En «Máquina» solo se puede elegir una máquina de una categoría que se presta.')
                self.assertFalse(Maquina.objects.filter(nombre='portatil-pruebas-01').exists())
        self.guarda(url, 204, tipo_categoria='usuario', categoria=self.d.categorias['Portátil'].pk,
                    nombre='portatil-pruebas-01', tipo='fisica', estado='activa')
        maquina = Maquina.objects.get(nombre='portatil-pruebas-01')
        r = self.client.post(pagina, {'maquina': maquina.pk, 'persona': self.d.inigo.pk,
                                      'desde': f'{timezone.localdate():%Y-%m-%d}'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Prestamo.objects.filter(maquina=maquina).exists())

    def test_la_ip_de_un_acceso_tiene_que_ser_de_una_maquina(self):
        url = self.url_del_boton(url_de(Acceso, 'nuevo'), 'ip')
        antes = DireccionIP.objects.count()
        r = self.guarda(url, 200, direccion='192.0.2.20/24', estado='asignada')
        self.no_se_guarda(r, 'En «IP» solo se puede elegir una IP de una máquina (la del acceso).')
        self.assertEqual(DireccionIP.objects.count(), antes)
        # con la máquina elegida en la página (el «+» la pasa: data-inv-crear-con), sí
        self.guarda(f'{url}&maquina={self.d.pc.pk}', 204, direccion='192.0.2.20/24', estado='asignada',
                    maquina=self.d.pc.pk)
        self.assertEqual(DireccionIP.objects.count(), antes + 1)

    def test_sin_para_o_con_uno_que_no_es_no_se_mira(self):
        url = url_de(Maquina, 'nuevo')
        for n, para in enumerate(('', 'nada', 'maquinas.nada.host', 'maquinas.maquina.nombre', 'a.b.c.d',
                                  'prestamos.prestamo.persona', 'maquinas.maquina.')):
            with self.subTest(para=para):
                self.guarda(f'{url}?ventana=1&para={para}', 204, nombre=f'host-pruebas-1{n}', tipo='fisica',
                            estado='activa')

    def test_lo_que_ya_se_puede_elegir_vale(self):
        # cada «+» dice para qué desplegable es, y lo que ese desplegable ya ofrece vale (no_vale lo mira en el mismo)
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        get_resolver().url_patterns
        mirados = 0
        for modelo in PAGINAS:
            url = url_de(modelo, 'nuevo')
            if not url:
                continue
            formulario = self.abre(url).context['form']
            for c in formulario.visible_fields():
                html = boton(c, self.admin)
                if not html:
                    continue
                para = parse_qs(urlparse(unescape(re.search(r'data-inv-crear="([^"]+)"', html).group(1))).query)
                with self.subTest(modelo=modelo.__name__, campo=c.name):
                    self.assertEqual(para['para'], [f'{modelo._meta.label_lower}.{c.name}'])
                    obj = c.field.queryset.first()
                    if obj is not None:
                        self.assertEqual(no_vale(obj, para['para'][0]), '')
                        mirados += 1
        self.assertGreater(mirados, 50)

    def test_el_texto_corto_donde_el_desplegable_lo_ensena_asi(self):
        sede = self.d.sede.pk
        # «Dentro de» (con la sede al lado) y la ubicación de un periférico con su sede elegida: la ruta sola
        self.assertIn('data-inv-corto', campo(UbicacionFormulario(initial={'sede': sede})['padre']))
        self.assertIn('data-inv-corto', campo(PerifericoFormulario(initial={'sede': sede})['ubicacion']))
        self.assertContains(self.abre(f'{reverse("perifericos:ubicaciones_de_la_sede")}?sede={sede}'),
                            'data-inv-corto')
        # sin sede, o la de una máquina: «Sede · ruta», como lo creado
        self.assertNotIn('data-inv-corto', campo(PerifericoFormulario()['ubicacion']))
        self.assertNotIn('data-inv-corto', campo(MaquinaFormulario()['ubicacion']))
        self.assertNotIn('data-inv-corto', campo(MaquinaFormulario()['responsable']))


class ElJavaScript(SimpleTestCase):
    def test_sin_html_ni_codigo_que_llega(self):
        with open(finders.find('inventario/inventario.js'), encoding='utf-8') as f:
            js = f.read()
        for texto in ("'[data-inv-crear]'", "'inv-creado'", "'hidden.bs.modal'", 'data-inv-ventana-formulario',
                      "document.body.classList.contains('modal-open')", "ev.key !== 'Escape'", 'form.inv-formulario',
                      # no se pinta lo que llega para un «+» que ya no es el último; lo nuevo, con el texto corto
                      'detalle.requestConfig.elt === crear.boton', "'data-inv-corto'"):
            self.assertIn(texto, js)
        # lo que llega del servidor se pone como texto: solo htmx pinta HTML (el del formulario)
        for prohibido in (r'\.innerHTML\b', r'\.outerHTML\b', r'insertAdjacentHTML', r'\beval\(', r'new Function',
                          r'document\.write'):
            self.assertIsNone(re.search(prohibido, js), prohibido)
        with open(finders.find('inventario/inventario.css'), encoding='utf-8') as f:
            self.assertIn('.inv-con-crear {', f.read())
