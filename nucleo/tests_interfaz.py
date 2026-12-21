"""
Pruebas de la revisión de la interfaz (todas las páginas recorridas con el navegador, en claro y oscuro, en
escritorio y móvil): que cada página se abre y lo que se arregló en las plantillas no vuelva.
"""
import re
from datetime import date
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import get_resolver, reverse

from conexiones.models import Enlace, MacVista
from descubrimiento.models import EquipoDescubierto, WebEncontrada
from maquinas.models import Acceso, Maquina
from prestamos.models import LineaMovil, Prestamo
from red.models import PuertoAbierto

from .ficha import url_de
from .historial import eventos
from .models import Ajustes, CampoPersonalizado, Etiqueta
from .pruebas import PruebaWeb
from .rutas import PAGINAS


class CadaPagina(PruebaWeb):
    def test_cada_lista_y_una_ficha_de_cada_modelo_con_sus_paginas(self):
        # los que no salen en los datos de las pruebas: así tienen ficha
        Acceso.objects.create(maquina=self.d.esxi, tipo='gestion', direccion='https://esxi01-gestion.example.org')
        PuertoAbierto.objects.create(ip=self.d.ip_pc, puerto=22, servicio='ssh')
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Planta', en_lista=True, filtrable=True)
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        MacVista.objects.create(switch=self.d.esxi, mac=self.d.mac_vm.direccion, vlan=10)
        Enlace.objects.create(equipo_a=self.d.esxi, puerto_a=self.d.puerto_esxi, equipo_b=self.d.pc, medio='cobre')
        EquipoDescubierto.objects.create(mac='00:00:5e:00:53:01', ip=self.d.ip_revisar, fuente='escaner')
        WebEncontrada.objects.create(puerto=PuertoAbierto.objects.create(ip=self.d.ip_pc, puerto=8080, servicio='http'),
                                     esquema='http', codigo=200, url='http://10.20.0.171:8080/', titulo='Panel')
        Prestamo.objects.create(maquina=self.d.pc, persona=self.d.lucia)
        LineaMovil.objects.create(numero='+447700900123', persona=self.d.lucia, dispositivo=self.d.pc)
        get_resolver().url_patterns         # PAGINAS se rellena al cargar las URLs
        self.assertGreater(len(PAGINAS), 20)
        for modelo in PAGINAS:
            with self.subTest(modelo=modelo.__name__):
                self.abre(url_de(modelo, 'lista'))
                if url_de(modelo, 'nuevo'):             # los puertos abiertos, los descubiertos y las apps
                                                        # encontradas no se añaden a mano
                    self.abre(url_de(modelo, 'nuevo'))
                obj = modelo.objects.order_by('pk').first()
                self.assertIsNotNone(obj, f'Sin {modelo.__name__} en los datos de las pruebas')
                for vista in ('', 'editar', 'borrar', 'historial'):
                    self.abre(url_de(modelo, vista, obj.pk))


class Formularios(PruebaWeb):
    def test_cada_formulario_de_alta_pinta_todos_sus_campos(self):
        # el de los contactos salía vacío: tiene un campo «grupos» y la plantilla pedía form.grupos (los bloques)
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        get_resolver().url_patterns         # PAGINAS se rellena al cargar las URLs
        for modelo in PAGINAS:
            if not url_de(modelo, 'nuevo'):
                continue                # sin alta a mano (los equipos descubiertos...): su formulario de edición lo
                                        # prueban sus propias pruebas
            with self.subTest(modelo=modelo.__name__):
                r = self.abre(url_de(modelo, 'nuevo'))
                html = r.content.decode()
                for campo in r.context['form'].visible_fields():
                    self.assertIn(f'name="{campo.html_name}"', html)

    def test_la_opcion_vacia_de_los_desplegables(self):
        # Django 6 la pone en inglés («- Select an option -»: su catálogo en castellano no la traduce): la de siempre
        # (nucleo/apps.py), en los desplegables de las claves ajenas y en los de opciones
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        get_resolver().url_patterns
        vacias = set()
        for modelo in PAGINAS:
            if not url_de(modelo, 'nuevo'):
                continue
            with self.subTest(modelo=modelo.__name__):
                html = self.abre(url_de(modelo, 'nuevo')).content.decode()
                self.assertNotIn('Select an option', html)
                vacias.update(re.findall(r'<option value=""[^>]*>([^<]*)</option>', html))
        self.assertIn('---------', vacias)
        formulario = self.abre(url_de(Maquina, 'nuevo')).context['form']
        self.assertEqual(formulario.fields['ip_principal'].empty_label, '---------')

    def test_cada_desplegable_se_ve_como_desplegable(self):
        # todos los <select> de los formularios de alta llevan form-select (Tabler: su caja y su flecha) y los campos
        # de texto, form-control (su caja)
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        get_resolver().url_patterns
        for modelo in PAGINAS:
            if not url_de(modelo, 'nuevo'):
                continue
            with self.subTest(modelo=modelo.__name__):
                formulario = self.abre(url_de(modelo, 'nuevo')).content.decode().split('class="inv-formulario"')[1]
                for etiqueta in re.findall(r'<select\b[^>]*>', formulario):
                    self.assertIn('form-select', etiqueta)
                for etiqueta in re.findall(r'<(?:input|textarea)\b[^>]*>', formulario):
                    if not re.search(r'type="(hidden|checkbox|radio)"', etiqueta):
                        self.assertIn('form-control', etiqueta)

    def test_compacto(self):
        # varios bloques: en dos columnas en una pantalla ancha (inv-bloques-varios); los campos, de dos en dos
        html = self.abre(reverse('red:direccionip_editar', args=[self.d.ip_pc.pk])).content.decode()
        self.assertIn('class="inv-bloques inv-bloques-varios"', html)
        self.assertIn('<small class="form-hint">', html)
        self.assertNotIn('col-xl-4', html)
        # un solo bloque: los campos, de tres en tres
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        html = self.abre(reverse('red:vrf_nuevo')).content.decode()
        self.assertIn('class="inv-bloques"', html)
        self.assertIn('col-sm-6 col-xl-4 inv-campo', html)
        css = (Path(settings.BASE_DIR) / 'nucleo/static/inventario/inventario.css').read_text(encoding='utf-8')
        self.assertIn('.inv-bloques-varios { column-count: 2;', css)
        # y el borde de los campos también en el tema oscuro
        self.assertIn('[data-bs-theme=dark] .form-control, [data-bs-theme=dark] .form-select', css)


class Plantillas(PruebaWeb):
    def test_cambiar_la_contrasena_con_el_aspecto_del_inventario(self):
        # la de Django salía con la cabecera «Administración de Django» y sin el menú
        r = self.abre(reverse('password_change'))
        self.assertTemplateUsed(r, 'nucleo/contrasena.html')
        self.assertContains(r, '<title>Cambiar mi contraseña ·')
        self.assertNotContains(r, 'Administración de Django')
        # contraseñas de usar y tirar, en variables (gitleaks toma por un secreto un texto suelto tras «password»)
        vieja, nueva = 'Prueba-de-antes-31', 'Prueba-de-ahora-47'
        self.admin.set_password(vieja)
        self.admin.save()
        self.client.force_login(self.admin)
        r = self.client.post(reverse('password_change'), {
            'old_password': vieja, 'new_password1': nueva, 'new_password2': nueva}, follow=True)
        self.assertTemplateUsed(r, 'nucleo/contrasena_hecha.html')
        self.assertContains(r, 'Tu contraseña ha cambiado')

    def test_los_filtros_vacios_dicen_todos(self):
        html = self.abre(reverse('maquinas:maquina_lista')).content.decode()
        self.assertNotIn('---------', html)
        self.assertIn('>Todos</option>', html)

    def test_lista_vacia_sin_filtros_no_habla_de_filtros(self):
        url = reverse('red:puertoabierto_lista')
        self.assertContains(self.abre(url), 'Todavía no hay nada aquí.')
        self.assertContains(self.abre(url + '?q=nada-parecido'), 'No hay nada con estos filtros.')

    def test_borrar_con_titulo_y_pregunta_naturales(self):
        r = self.abre(url_de(Maquina, 'borrar', self.d.pc.pk))
        self.assertContains(r, '¿Seguro que quieres borrar «OFICINAPC042»?')
        self.assertContains(r, '<title>Borrar máquina «OFICINAPC042» ·')      # salía «Inventario»

    def test_historial_con_fechas_como_en_la_ficha_y_sin_json_vacio(self):
        self.d.esxi.fecha_compra = date(2024, 5, 29)
        self.d.esxi.save()
        r = self.abre(url_de(Maquina, 'historial', self.d.esxi.pk))
        self.assertContains(r, '29/05/2024')
        self.assertNotContains(r, '2024-05-29')
        self.assertNotContains(r, 'Campos personalizados:')     # vacío, en el alta salía «{}»

    def test_historial_de_los_campos_personalizados_como_en_la_ficha(self):
        # salía el JSON entero antes y después: la clave, True y 2024-05-29, y todos aunque cambiara uno
        for nombre, tipo in (('Fin de garantía', 'fecha'), ('Activo contable', 'si_no'), ('Núcleos', 'numero')):
            CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre=nombre, tipo=tipo)
        esxi = self.d.esxi
        # «planta»: de un campo que ya se borró, sale con su clave
        esxi.campos_extra = {'nucleos': '8', 'fin_de_garantia': '2024-05-29', 'activo_contable': True, 'planta': '2'}
        esxi.save()
        esxi.campos_extra = {**esxi.campos_extra, 'nucleos': '16'}
        esxi.save()
        cambio, relleno = eventos(esxi)[:2]
        self.assertEqual(cambio['cambios'], [('Núcleos', '8', '16')])
        self.assertEqual(relleno['cambios'], [('Fin de garantía', '—', '29/05/2024'), ('Activo contable', '—', 'Sí'),
                                              ('Núcleos', '—', '8'), ('planta', '—', '2')])
        r = self.abre(url_de(Maquina, 'historial', esxi.pk))
        self.assertContains(r, 'Fin de garantía:')
        self.assertNotContains(r, '2024-05-29')
        self.assertNotContains(r, 'fin_de_garantia')
        self.assertNotContains(r, 'Campos personalizados:')


class CamposPersonalizados(PruebaWeb):
    def test_la_tabla_y_el_tipo_de_periferico_con_su_nombre(self):
        # la tabla se guarda por su clave: la ficha enseñaba «maquinas.Acceso». El tipo de periférico es uno del
        # catálogo: con su nombre y su enlace (antes, en minúsculas: «monitor»)
        acceso = CampoPersonalizado.objects.create(tabla='maquinas.Acceso', nombre='Puerto de gestión')
        pulgadas = CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Pulgadas medidas',
                                                     tipo_periferico=self.d.tipo_monitor)
        r = self.abre(url_de(CampoPersonalizado, '', acceso.pk))
        self.assertContains(r, '<div class="datagrid-content">Accesos</div>', html=True)
        self.assertNotContains(r, 'maquinas.Acceso')
        r = self.abre(url_de(CampoPersonalizado, '', pulgadas.pk))
        self.assertContains(r, '<div class="datagrid-content">Periféricos</div>', html=True)
        self.assertContains(r, f'<div class="datagrid-content"><a href="{self.d.tipo_monitor.get_absolute_url()}">'
                               'Monitor</a></div>', html=True)
        lista = self.abre(url_de(CampoPersonalizado, 'lista')).content.decode()
        self.assertIn('>Monitor<', lista)
        self.assertNotIn('>monitor<', lista)


class FichaDeEtiqueta(PruebaWeb):
    def test_el_color_con_su_muestra(self):
        # se guarda sin «#» y la ficha enseñaba solo «2196f3»
        r = self.abre(self.d.etiqueta.get_absolute_url())
        self.assertContains(r, '<span class="inv-muestra me-1" style="background: #2196f3"></span>#2196f3', html=True)

class Mensajes(PruebaWeb):
    def test_guardar_y_borrar_sin_el_tipo_delante(self):
        # decía «Etiqueta «Informática» guardado»: el participio no concordaba con los femeninos
        etiqueta = self.d.etiqueta
        r = self.client.post(url_de(Etiqueta, 'editar', etiqueta.pk), {'nombre': 'Informática', 'color': '2196f3'},
                             follow=True)
        self.assertContains(r, 'Se ha guardado «Informática».')
        r = self.client.post(url_de(Etiqueta, 'borrar', etiqueta.pk), follow=True)
        self.assertContains(r, 'Se ha borrado «Informática».')

class Textos(SimpleTestCase):
    def test_las_comillas_de_los_textos_son_las_latinas(self):
        # como en el resto de la aplicación («Revisado»); las leyendas del escáner tenían "Revisado"
        raiz = Path(settings.BASE_DIR)
        malos = []
        for plantilla in sorted(raiz.glob('*/templates/**/*.html')):
            html = re.sub(r'\{%.*?%\}|\{\{.*?\}\}|\{#.*?#\}', '', plantilla.read_text(), flags=re.S)
            html = re.sub(r'<script.*?</script>|<style.*?</style>', '', html, flags=re.S)
            malos += [f'{plantilla.relative_to(raiz)}: {t.strip()[:60]}' for t in re.findall(r'>([^<>]*)<', html)
                      if re.search(r'"[^"\n]+"', t)]
        self.assertEqual(malos, [])


class RegistroDeCambios(PruebaWeb):
    def test_las_macs_en_mayusculas_como_en_el_resto(self):
        # salían como las guarda la base de datos (02:aa:bb:...); la ficha, la lista y el historial las ponen en mayúsculas
        r = self.abre(reverse('nucleo:registro') + '?tipo=maquinas.mac&dias=1')
        nombres = {f['nombre'] for f in r.context['filas']}
        self.assertIn('02:AA:BB:CC:DD:02', nombres)
        self.assertEqual(nombres, {n.upper() for n in nombres})
