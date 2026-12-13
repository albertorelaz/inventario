"""
Ajustes → Exportar a Nagios (nucleo/nagios/vistas.py): la tarjeta de Ajustes y la página, quién las ve, la descarga
del .zip (por POST: su nombre, sus cabeceras y lo que lleva), la línea del registro de auditoría y un servidor que no
vale. Lo que lleva cada fichero, en tests_nagios.py.
"""
import io
import zipfile

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion
from maquinas.models import CategoriaMaquina, Maquina
from red.models import DireccionIP

from .nagios import PERMISOS, escribe, inventario
from .pruebas import PruebaWeb, inet
from .templatetags.inventario import marca_menu

PAGINA = reverse('nucleo:nagios')
DESCARGA = reverse('nucleo:nagios_descargar')
NO_VALE = 'Esa máquina no es un servidor del inventario.'


def con_ip(nombre, categoria, ip, **campos):
    maquina = Maquina.objects.create(nombre=nombre, categoria=CategoriaMaquina.objects.get(nombre=categoria),
                                     **campos)
    maquina.ip_principal = DireccionIP.objects.create(direccion=inet(ip), maquina=maquina)
    maquina.save()
    return maquina


class ExportarANagios(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.servidor = con_ip('srv-nagios', 'Servidor', '192.0.2.5/24')
        cls.switch = con_ip('sw-planta-1', 'Switch', '192.0.2.4/24')
        cls.retirado = con_ip('servidor-ejemplo', 'Servidor', '192.0.2.10/24', estado='retirada')

    def descarga(self, **parametros):
        with self.assertLogs('nucleo.auditoria', 'INFO') as registro:
            r = self.client.post(DESCARGA, parametros)
        self.assertEqual(r.status_code, 200)
        return r, registro.output

    def test_la_tarjeta_y_la_pagina(self):
        r = self.abre(reverse('nucleo:ajustes'))
        self.assertContains(r, f'href="{PAGINA}"')
        self.assertContains(r, 'Exportar a Nagios')
        r = self.abre(PAGINA)
        self.assertContains(r, 'Descargar la configuración de Nagios')
        self.assertContains(r, 'guárdalo solo donde lo vea quien administra Nagios')
        self.assertContains(r, f'<form method="post" action="{DESCARGA}"')
        self.assertContains(r, 'name="csrfmiddlewaretoken"')
        # para elegir, los servidores que no están retirados
        opciones = [(str(valor), texto) for valor, texto in r.context['form'].fields['servidor'].choices]
        self.assertIn((str(self.servidor.pk), 'srv-nagios · 192.0.2.5'), opciones)
        self.assertEqual(opciones[0], ('', 'No está en el inventario'))
        nombres = [texto for _, texto in opciones]
        self.assertFalse(any(t.startswith(('sw-planta-1', 'servidor-ejemplo')) for t in nombres), nombres)
        # en el menú, Ajustes
        menu = marca_menu(r.context['menu'], r.context['menu_url_activa'], r.context['menu_clave'])
        marcadas = [e['texto'] for s in menu for e in s['entradas'] if e['activo']]
        self.assertEqual(marcadas, ['Ajustes'])

    def test_sin_permiso(self):
        for grupo in ('Solo lectura', 'Uso diario'):
            self.client.force_login(self.usuario_con_grupo(grupo))
            for url, pide in ((PAGINA, self.client.get), (DESCARGA, self.client.post)):
                with self.subTest(grupo=grupo, url=url), self.assertLogs('django.request', 'WARNING'):
                    self.assertEqual(pide(url).status_code, 403)

    def test_le_falta_un_permiso(self):
        """Con todos menos ver los perfiles de acceso: ni la página ni la tarjeta de Ajustes."""
        usuario = get_user_model().objects.create_user('casi.todo', '', None)
        for permiso in PERMISOS:
            if permiso != 'descubrimiento.view_perfilacceso':
                app, codigo = permiso.split('.')
                usuario.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=codigo))
        self.client.force_login(usuario)
        for url, pide in ((PAGINA, self.client.get), (DESCARGA, self.client.post)):
            with self.subTest(url=url), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(pide(url).status_code, 403)
        r = self.abre(reverse('nucleo:ajustes'))
        self.assertNotContains(r, PAGINA)
        self.assertNotContains(r, 'Exportar a Nagios')

    def test_la_descarga(self):
        r, registro = self.descarga()
        self.assertEqual(r['Content-Type'], 'application/zip')
        # con el día y la hora: dos descargas del mismo día no se llaman igual
        self.assertRegex(r['Content-Disposition'],
                         rf'^attachment; filename="nagios_{timezone.localdate():%Y%m%d}-[0-2][0-9][0-5][0-9]\.zip"$')
        self.assertIn('no-store', r['Cache-Control'])
        with zipfile.ZipFile(io.BytesIO(r.content)) as zip_:
            self.assertEqual(zip_.namelist(), [f'inventario/{n}' for n in (
                '', 'LEEME.txt', '00-plantillas.cfg', '01-comandos.cfg', '02-grupos-de-equipos.cfg', '03-equipos.cfg',
                '04-servicios.cfg', '05-grupos-de-servicios.cfg')])
            equipos = zip_.read('inventario/03-equipos.cfg').decode()
        # los enlaces a las fichas, con el nombre del servidor por el que se ha entrado
        ficha = reverse('maquinas:maquina', args=[self.servidor.pk])
        self.assertIn(f'    notes_url               http://testserver{ficha}\n', equipos)
        x = inventario.lee()
        self.assertEqual(registro, [f"INFO:nucleo.auditoria:Exportar a Nagios: usuario='admin' ip=127.0.0.1 "
                                    f"servidor='' equipos={x.cuantas_maquinas} webs={x.cuantas_webs} "
                                    f"servicios={len(x.servicios)}"])
        self.assertTrue(x.cuantas_maquinas and x.cuantas_webs and x.servicios)

    def test_con_el_servidor(self):
        r, registro = self.descarga(servidor=self.servidor.pk)
        x = inventario.lee(servidor=self.servidor)
        self.assertEqual(registro, [f"INFO:nucleo.auditoria:Exportar a Nagios: usuario='admin' ip=127.0.0.1 "
                                    f"servidor='srv-nagios' equipos={x.cuantas_maquinas} webs={x.cuantas_webs} "
                                    f"servicios={len(x.servicios)}"])
        # el servidor no está conectado a ningún switch del inventario: el LEEME.txt lo dice
        with zipfile.ZipFile(io.BytesIO(r.content)) as zip_:
            leeme = zip_.read(f'{escribe.CARPETA}/{escribe.LEEME}').decode()
        self.assertIn('No se sabe a qué equipo de red está conectado el servidor de Nagios (srv-nagios)', leeme)

    def test_una_url_que_no_puede_ir(self):
        """Una URL con una IPv6 con zona que lleva espacios y lo que interpreta la shell: la descarga sale igual, sin
        ella, y el LEEME.txt dice que no va."""
        Aplicacion.objects.create(nombre='Con zona', estado='produccion', url="https://[fe80::1%x y&'z]/")
        r, _ = self.descarga()
        with zipfile.ZipFile(io.BytesIO(r.content)) as zip_:
            textos = {n: zip_.read(n).decode() for n in zip_.namelist()}
        self.assertIn('  - Con zona: no se entiende la URL\n', textos[f'{escribe.CARPETA}/{escribe.LEEME}'])
        for nombre, texto in textos.items():
            if nombre.endswith('.cfg'):
                self.assertNotIn('fe80', texto, nombre)

    def test_un_servidor_que_no_vale(self):
        for valor in (self.switch.pk, self.retirado.pk, 'uno'):
            with self.subTest(valor=valor), self.assertNoLogs('nucleo.auditoria'):
                r = self.client.post(DESCARGA, {'servidor': valor})
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r['Content-Type'].startswith('text/html'))
                self.assertContains(r, NO_VALE)
                self.assertContains(r, 'Descargar la configuración de Nagios')

    def test_la_pagina_por_get_y_la_descarga_por_post(self):
        """La descarga, solo por POST y con el token CSRF: otra web no puede hacer que se descargue (ni que se
        apunte en el registro) con solo abrir un enlace."""
        for url, pide in ((PAGINA, self.client.post), (DESCARGA, self.client.get)):
            with self.subTest(url=url), self.assertLogs('django.request', 'WARNING'), \
                    self.assertNoLogs('nucleo.auditoria'):
                self.assertEqual(pide(url).status_code, 405)
        sin_token = Client(enforce_csrf_checks=True)
        sin_token.force_login(self.admin)
        with self.assertLogs('django.security.csrf', 'WARNING'), self.assertNoLogs('nucleo.auditoria'):
            self.assertEqual(sin_token.post(DESCARGA).status_code, 403)

    def test_sin_entrar(self):
        for url, pide in ((PAGINA, Client().get), (DESCARGA, Client().post)):
            with self.subTest(url=url):
                self.assertRedirects(pide(url), f"{reverse('login')}?next={url}", fetch_redirect_response=False)
