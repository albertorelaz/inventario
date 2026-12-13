"""
«Elegir qué va a Nagios» (nucleo/nagios/eleccion.py y ventana.py): lo quitado en cada nivel (las máquinas, sus
puertos, las comprobaciones, las URL de las aplicaciones y los certificados) y lo que hace con la exportación; que los
nombres de los equipos no cambian al quitar otro; que nagios -v la da por buena con lo que se quite (padres,
anfitriones de virtuales, el servidor de Nagios, todos los puertos, todas las URL de una web, todo menos una máquina y
todo); la ventana (sus pestañas, la página de los puertos de cada máquina, lo que guarda, «Poner todas» y «Quitar
todas», los ids que no valen, los permisos, el token CSRF, el registro de auditoría, las consultas, que ningún
formulario pasa del tope de campos de Django y que sus cuentas son las del LEEME.txt) y la página de Exportar a Nagios
con el servidor guardado. Sin nada quitado sale igual que antes: tests_nagios_referencia.py.
"""
import io
import os
import unittest
from datetime import date, timedelta
from html.parser import HTMLParser

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from maquinas.models import CategoriaMaquina, Maquina
from red.models import DireccionIP, PuertoAbierto

from .models import Ajustes, CertificadoFueraDeNagios, MaquinaFueraDeNagios, PuertoFueraDeNagios, UrlFueraDeNagios
from .nagios import escribe, inventario
from .nagios.eleccion import TODO, Eleccion, puertos_de, url_visible
from .nagios.inventario import clase_de
from .nagios.ventana import POR_PAGINA_PUERTOS, cuentas
from .tests_nagios import CUANDO, crea_red_de_ejemplo, descomprime, inet, lee_cfg
from .tests_nagios_validar import BINARIO, DE_SERIE, RAIZ, SinErrores

VENTANA = reverse('nucleo:nagios_elegir')
EQUIPOS = reverse('nucleo:nagios_elegir_equipos')
TODAS = reverse('nucleo:nagios_elegir_todas')
COMPROBACIONES = reverse('nucleo:nagios_elegir_comprobaciones')
WEBS = reverse('nucleo:nagios_elegir_webs')
PAGINA = reverse('nucleo:nagios')
DESCARGA = reverse('nucleo:nagios_descargar')


def puertos_url(m):
    return reverse('nucleo:nagios_elegir_puertos', args=[m.pk])


def guardar_puertos_url(m):
    return reverse('nucleo:nagios_elegir_guardar_puertos', args=[m.pk])


class _Formulario(HTMLParser):
    """Lo que manda el navegador con el formulario de esa action: los campos ocultos y las casillas marcadas (no las
    desactivadas)."""
    def __init__(self, action):
        super().__init__()
        self.action, self.dentro, self.campos = action, False, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'form':
            self.dentro = a.get('action') == self.action
        elif tag == 'input' and self.dentro and a.get('name') and 'disabled' not in a:
            if a.get('type') != 'checkbox' or 'checked' in a:
                self.campos.append((a['name'], a.get('value', '')))

    def handle_endtag(self, tag):
        if tag == 'form':
            self.dentro = False


def lo_que_manda(respuesta, action):
    """{campo: [valores]} del formulario de esa action en la página, como lo manda el navegador."""
    f = _Formulario(action)
    f.feed(respuesta.content.decode())
    datos = {}
    for nombre, valor in f.campos:
        datos.setdefault(nombre, []).append(valor)
    return datos


def cuantos_campos(datos):
    return sum(len(v) for v in datos.values())


def nombres(x):
    """{pk de la máquina: nombre del equipo}."""
    return {e.maquina: e.nombre for e in x.equipos if e.maquina is not None}


def servicios(x, tipo=None):
    return {(s.equipo, s.descripcion) for s in x.servicios if tipo is None or s.tipo == tipo}


class ConLaRed(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.d = crea_red_de_ejemplo()

    def lee(self, **eleccion):
        return inventario.lee(servidor=self.d['srv-nagios'], raiz=RAIZ, eleccion=Eleccion(**eleccion))

    def todo(self):
        return inventario.lee(servidor=self.d['srv-nagios'], raiz=RAIZ, eleccion=TODO)


# ---------------------------------------------------------------------- lo quitado en la exportación
class LoQuitado(ConLaRed):

    def test_sin_nada_quitado_es_todo(self):
        # lo guardado, sin nada quitado, es lo mismo que TODO (y sale igual: tests_nagios_referencia.py)
        self.assertEqual(Eleccion.guardada(), TODO)
        x = inventario.lee(servidor=self.d['srv-nagios'], raiz=RAIZ)
        self.assertEqual(escribe.ficheros(x), escribe.ficheros(self.todo()))
        self.assertEqual(x.elegido, {})
        self.assertNotIn('Elegir qué va a Nagios', escribe.leeme(x, CUANDO))

    def test_lo_guardado_en_dos_consultas(self):
        servidor = self.d['servidor-ejemplo']
        MaquinaFueraDeNagios.objects.create(maquina=self.d['pc-ejemplo-02'])
        PuertoFueraDeNagios.objects.create(maquina=servidor, protocolo='tcp', puerto=5432)
        UrlFueraDeNagios.objects.create(aplicacion=self.d['Wiki'])
        CertificadoFueraDeNagios.objects.create(certificado=self.d['correo.example.org'])
        ajustes = Ajustes.actuales()
        ajustes.nagios_snmp = False
        ajustes.save()
        with self.assertNumQueries(2):
            e = Eleccion.guardada()
        with self.assertNumQueries(1):
            self.assertEqual(Eleccion.guardada(ajustes), e)
        self.assertEqual(e, Eleccion(
            sin_maquinas=frozenset({self.d['pc-ejemplo-02'].pk}), sin_puertos=frozenset({(servidor.pk, 'tcp', 5432)}),
            sin_urls=frozenset({self.d['Wiki'].pk}), sin_certificados=frozenset({self.d['correo.example.org'].pk}),
            snmp=False, comprobaciones_fuera=('SNMP',)))

    def test_una_maquina(self):
        todo, pc = self.todo(), self.d['pc-ejemplo-02']
        x = self.lee(sin_maquinas={pc.pk})
        self.assertNotIn(pc.pk, nombres(x))
        self.assertFalse({s for s in servicios(x) if s[0] == nombres(todo)[pc.pk]})
        self.assertEqual(len(x.equipos), len(todo.equipos) - 1)
        self.assertEqual(x.elegido, {'maquinas': 1})
        leeme = escribe.leeme(x, CUANDO)
        self.assertIn('Quitado en «Elegir qué va a Nagios» (Ajustes → Exportar a Nagios), para todas las descargas:\n'
                      '  - 1 máquina.', leeme)
        # solo cuántas, sin nombres
        self.assertNotIn(pc.nombre, leeme)
        lee_cfg(escribe.ficheros(x))

    def test_una_que_no_puede_ir_no_cuenta(self):
        x = self.lee(sin_maquinas={self.d['averiada-ejemplo'].pk, self.d['retirada-ejemplo'].pk})
        self.assertEqual(x.elegido, {})
        self.assertEqual(escribe.ficheros(x), escribe.ficheros(self.todo()))

    def test_los_nombres_no_cambian(self):
        """Los nombres con «-pk» cuentan todas las máquinas que no están retiradas: quitar una no cambia el de otra."""
        todo = nombres(self.todo())
        repetidas = [self.d['pc-ejemplo-01'], self.d['PC Ejemplo 01']]
        self.assertTrue(all(todo[m.pk].endswith(f'-{m.pk}') for m in repetidas), todo)
        for quitada in (*repetidas, self.d['servidor-ejemplo'], self.d['sw-cpd-1']):
            with self.subTest(quitada=quitada.nombre):
                x = nombres(self.lee(sin_maquinas={quitada.pk}))
                self.assertEqual(x, {pk: n for pk, n in todo.items() if pk != quitada.pk})

    def test_un_puerto(self):
        todo, servidor = self.todo(), self.d['servidor-ejemplo']
        x = self.lee(sin_puertos={(servidor.pk, 'tcp', 5432), (servidor.pk, 'tcp', 9)})
        quitados = servicios(todo) - servicios(x)
        self.assertEqual(len(quitados), 1)
        self.assertEqual({e for e, _ in quitados}, {nombres(todo)[servidor.pk]})
        self.assertIn('5432', next(iter(quitados))[1])
        self.assertFalse(servicios(x) - servicios(todo))
        # solo cuenta el que iría
        self.assertEqual(x.elegido, {'puertos': 1})
        self.assertIn('  - 1 puerto.', escribe.leeme(x, CUANDO))

    def test_el_dns_es_uno_solo(self):
        """El 53 va como un solo servicio (DNS 53), por TCP y por UDP: se quita con cualquiera de los dos y cuenta uno."""
        todo, dns = self.todo(), self.d['dns-ejemplo']
        self.assertIn((nombres(todo)[dns.pk], 'DNS 53'), servicios(todo))
        for quitados in ({'tcp'}, {'udp'}, {'tcp', 'udp'}):
            with self.subTest(quitados=quitados):
                x = self.lee(sin_puertos={(dns.pk, p, 53) for p in quitados})
                self.assertEqual(servicios(todo) - servicios(x), {(nombres(todo)[dns.pk], 'DNS 53')})
                self.assertEqual(x.elegido, {'puertos': 1})

    def test_una_maquina_sin_sus_certificados(self):
        """Los certificados de una máquina quitada (instalados en ella o con su nombre) no vuelven en una web nueva que
        apunta a ella, ni pasan a «Certificados que no se pueden comprobar»."""
        todo = self.todo()
        for nombre in ('ldap-ejemplo', 'servidor-ejemplo'):
            with self.subTest(nombre):
                m = self.d[nombre]
                x = self.lee(sin_maquinas={m.pk})
                antes = {e.nombre for e in todo.equipos}
                self.assertEqual([e.nombre for e in x.equipos if e.nombre not in antes], [])
                self.assertFalse(servicios(x) - servicios(todo))
                self.assertEqual(x.fuera.get('certificados'), todo.fuera.get('certificados'))
                self.assertEqual(x.elegido, {'maquinas': 1})
                # con sus certificados quitados también: cuenta solo la máquina (sus certificados no irían)
                instalados = set(m.certificados.values_list('pk', flat=True))
                self.assertTrue(instalados)
                self.assertEqual(self.lee(sin_maquinas={m.pk}, sin_certificados=instalados).elegido, {'maquinas': 1})
        # un certificado que no está instalado y lleva el nombre de una máquina se mira en ella; con ella quitada, no
        # va (tampoco en una web con su nombre)
        ldap = self.d['ldap-ejemplo']
        Certificado.objects.create(nombre_comun='192.0.2.89', caducidad=date.today() + timedelta(days=200))
        todo = self.todo()
        self.assertIn((nombres(todo)[ldap.pk], 'Certificado 192.0.2.89 636'), servicios(todo, 'certificado'))
        x = self.lee(sin_maquinas={ldap.pk})
        self.assertEqual([e.nombre for e in x.equipos if e.nombre not in {e.nombre for e in todo.equipos}], [])
        self.assertFalse(servicios(x) - servicios(todo))

    def test_lo_que_no_iria_no_cuenta(self):
        """Lo quitado que no iría de todos modos no cambia nada ni se cuenta en el LEEME.txt."""
        d, todo = self.d, escribe.ficheros(self.lee())
        servidor = d['servidor-ejemplo']
        for nombre, eleccion, elegido in (
                ('una URL ftp', {'sin_urls': {d['Ficheros'].pk}}, {}),
                ('una URL, con las URL quitadas', {'sin_urls': {d['Wiki'].pk}, 'urls': False,
                                                   'comprobaciones_fuera': ('URL de las aplicaciones',)},
                 {'comprobaciones': ['URL de las aplicaciones']}),
                ('un certificado, con los certificados quitados',
                 {'sin_certificados': {d['correo.example.org'].pk}, 'certificados': False,
                  'comprobaciones_fuera': ('caducidad de los certificados',)},
                 {'comprobaciones': ['caducidad de los certificados']}),
                ('un puerto, con los puertos quitados', {'sin_puertos': {(servidor.pk, 'tcp', 5432)}, 'puertos': False,
                                                        'comprobaciones_fuera': ('puertos abiertos',)},
                 {'comprobaciones': ['puertos abiertos']}),
                ('un puerto de una máquina quitada', {'sin_maquinas': {servidor.pk},
                                                      'sin_puertos': {(servidor.pk, 'tcp', 5432)}}, {'maquinas': 1})):
            with self.subTest(nombre):
                x = self.lee(**eleccion)
                self.assertEqual(x.elegido, elegido)
                # lo mismo que sin eso quitado
                sin = {k: v for k, v in eleccion.items() if not k.startswith('sin_') or k == 'sin_maquinas'}
                self.assertEqual(escribe.ficheros(x), escribe.ficheros(self.lee(**sin)))
        # la ftp sigue en «URL que no se vigilan», como sin quitarla
        self.assertEqual(escribe.ficheros(self.lee(sin_urls={d['Ficheros'].pk})), todo)

    def test_sin_snmp_lo_dice(self):
        """Sin SNMP en la ventana, no dice que no hay perfiles SNMP: dice que está quitado."""
        x = self.lee(snmp=False, comprobaciones_fuera=('SNMP',))
        comandos, leeme = escribe.ficheros(x)['01-comandos.cfg'], escribe.leeme(x, CUANDO)
        self.assertNotIn('ningún equipo tiene un perfil SNMP', comandos)
        self.assertIn('# No hace falta ninguna clave: SNMP está quitado en «Elegir qué va a Nagios».', comandos)
        self.assertNotIn('No hay ningún equipo con un perfil SNMP', leeme)
        self.assertIn('SNMP está quitado en «Elegir qué va a Nagios» (Ajustes → Exportar a Nagios): no hace falta '
                      'ninguna clave.', leeme)
        lee_cfg(escribe.ficheros(x))

    def test_el_puerto_de_un_despliegue(self):
        todo, pc = self.todo(), self.d['pc-ejemplo-01']
        x = self.lee(sin_puertos={(pc.pk, 'tcp', 3389)})
        self.assertEqual({e for e, _ in servicios(todo) - servicios(x)}, {nombres(todo)[pc.pk]})

    def test_las_comprobaciones(self):
        todo = self.todo()
        for campo, tipo, texto in (('puertos', 'puerto', 'puertos abiertos'), ('snmp', 'snmp', 'SNMP'),
                                   ('certificados', 'certificado', 'caducidad de los certificados'),
                                   ('urls', 'url', 'URL de las aplicaciones')):
            with self.subTest(campo=campo):
                self.assertTrue(servicios(todo, tipo))
                x = self.lee(**{campo: False}, comprobaciones_fuera=(texto,))
                self.assertFalse(servicios(x, tipo))
                # lo demás de las máquinas, igual (las webs pueden quedarse sin nada)
                self.assertEqual(nombres(x), nombres(todo))
                self.assertEqual(x.elegido, {'comprobaciones': [texto]})
                self.assertIn(f'  - Sin comprobar: {texto}.', escribe.leeme(x, CUANDO))
                lee_cfg(escribe.ficheros(x))
        # sin SNMP, ni macros ni perfiles en «Lo que no va»
        x = self.lee(snmp=False)
        self.assertEqual(x.macros, [])
        self.assertNotIn('perfiles', x.fuera)
        # sin puertos, cada equipo sigue con su comprobación (el ping o un puerto TCP)
        x = self.lee(puertos=False)
        self.assertEqual([(e.nombre, e.vivo_tcp) for e in x.equipos if e.maquina],
                         [(e.nombre, e.vivo_tcp) for e in todo.equipos if e.maquina])

    def test_una_url(self):
        todo, wiki = self.todo(), self.d['Wiki']
        x = self.lee(sin_urls={wiki.pk, self.d['Vieja'].pk})
        quitados = servicios(todo) - servicios(x)
        self.assertTrue(quitados)
        self.assertTrue(all('web-ejemplo.example.org' in e for e, _ in quitados), quitados)
        # su web se queda sin la URL (y sin su certificado en ella); el certificado del inventario va solo
        self.assertFalse({s for s in servicios(x, 'url') if 'web-ejemplo' in s[0]})
        self.assertTrue({s for s in servicios(x, 'certificado') if 'web-ejemplo' in s[0]})
        self.assertEqual(x.elegido, {'urls': 1})
        self.assertIn('  - 1 URL de una aplicación.', escribe.leeme(x, CUANDO))

    def test_un_certificado(self):
        todo = self.todo()
        correo = self.d['correo.example.org']
        x = self.lee(sin_certificados={correo.pk})
        quitados = servicios(todo) - servicios(x)
        self.assertEqual(len(quitados), 1)
        self.assertIn('correo.example.org', str(quitados))
        self.assertEqual(x.elegido, {'certificados': 1})
        # el que cubre una URL: ni su caducidad en esa URL
        lan = self.d['*.lan.example.org']
        x = self.lee(sin_certificados={lan.pk})
        self.assertLess(len(servicios(x, 'certificado')), len(servicios(todo, 'certificado')))
        self.assertEqual(servicios(x, 'url'), servicios(todo, 'url'))

    def test_el_servidor_de_nagios(self):
        todo, srv = self.todo(), self.d['srv-nagios']
        x = self.lee(sin_maquinas={srv.pk})
        self.assertNotIn(srv.pk, nombres(x))
        self.assertEqual(x.elegido, {'maquinas': 1, 'servidor': True})
        # los padres salen igual desde él (sin él)
        padres_todo = {e.nombre: e.padres for e in todo.equipos}
        for e in x.equipos:
            self.assertNotIn(nombres(todo)[srv.pk], e.padres)
            self.assertLessEqual(set(e.padres), set(padres_todo[e.nombre]) | set(nombres(x).values()))
        self.assertIn('El servidor de Nagios no va como equipo', escribe.leeme(x, CUANDO))

    def test_un_padre_y_un_anfitrion(self):
        todo = self.todo()
        n = nombres(todo)
        sw, hv, vm = self.d['sw-cpd-1'], self.d['hv-ejemplo'], self.d['vm-ejemplo']
        self.assertIn(n[hv.pk], next(e for e in todo.equipos if e.maquina == vm.pk).padres)
        x = self.lee(sin_maquinas={sw.pk, hv.pk})
        for e in x.equipos:
            self.assertFalse({n[sw.pk], n[hv.pk]} & set(e.padres), e)
        lee_cfg(escribe.ficheros(x))

    def test_todas_las_maquinas(self):
        todas = set(Maquina.objects.values_list('pk', flat=True))
        x = self.lee(sin_maquinas=todas)
        self.assertEqual(nombres(x), {})
        # quedan las webs
        self.assertTrue(x.equipos)
        self.assertTrue(all(e.padres == [] for e in x.equipos))
        lee_cfg(escribe.ficheros(x))

    def test_todo(self):
        x = self.lee(sin_maquinas=set(Maquina.objects.values_list('pk', flat=True)), urls=False, certificados=False)
        self.assertEqual((x.equipos, x.servicios, x.grupos_de_equipos, x.grupos_de_servicios), ([], [], [], []))
        self.assertIn('Lo que no va', escribe.leeme(x, CUANDO))
        escribe.comprimido(x, CUANDO)


@unittest.skipUnless(BINARIO, 'Nagios no está instalado')
class ConNagios(SinErrores, ConLaRed):
    """nagios -v sin errores ni avisos con lo que se quite."""

    def test_mezclas(self):
        d = self.d
        servidor = d['servidor-ejemplo']
        todos_los_puertos = {(pk, p['protocolo'], p['puerto'])
                             for pk, lista in puertos_de(list(Maquina.objects.select_related('categoria')),
                                                         lambda m: clase_de(m, ())).items() for p in lista}
        self.assertTrue(todos_los_puertos)
        de_la_web = {a.pk for a in Aplicacion.objects.all() if 'web-ejemplo.example.org' in a.url}
        una = d['servidor-ejemplo'].pk
        for nombre, eleccion in (
                ('un padre', {'sin_maquinas': {d['sw-cpd-1'].pk, d['sw-planta-1'].pk}}),
                ('el anfitrión de una virtual', {'sin_maquinas': {d['hv-ejemplo'].pk}}),
                ('el servidor de Nagios', {'sin_maquinas': {d['srv-nagios'].pk}}),
                ('todos los puertos', {'sin_puertos': todos_los_puertos}),
                ('los puertos, de una vez', {'puertos': False}),
                ('todas las URL de una web', {'sin_urls': de_la_web}),
                ('el certificado de una URL', {'sin_certificados': {d['*.lan.example.org'].pk}}),
                ('la máquina de las webs', {'sin_maquinas': {servidor.pk}}),
                ('todo menos una máquina',
                 {'sin_maquinas': set(Maquina.objects.exclude(pk=una).values_list('pk', flat=True))}),
                ('todas las máquinas', {'sin_maquinas': set(Maquina.objects.values_list('pk', flat=True))}),
                ('sin SNMP ni certificados', {'snmp': False, 'certificados': False})):
            with self.subTest(nombre):
                self.sin_errores(self.lee(**eleccion))

    @unittest.skipUnless(os.access(DE_SERIE, os.R_OK), 'sin la configuración de serie de Nagios')
    def test_todo_con_la_de_serie(self):
        # sin ningún equipo de los del inventario: con los de la configuración de serie
        x = self.lee(sin_maquinas=set(Maquina.objects.values_list('pk', flat=True)), urls=False, certificados=False)
        self.sin_errores(x, con_la_de_serie=True)


# ---------------------------------------------------------------------- la ventana
@override_settings(SECURE_SSL_REDIRECT=False)
class Ventana(ConLaRed):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.admin = get_user_model().objects.create_superuser('admin', '', None)

    def setUp(self):
        self.client.force_login(self.admin)

    def guarda(self, url, datos, codigo=302):
        with self.assertLogs('nucleo.auditoria', 'INFO') as registro:
            r = self.client.post(url, datos)
        self.assertEqual(r.status_code, codigo)
        return r, registro.output

    def test_desde_la_pagina_de_nagios(self):
        r = self.client.get(PAGINA)
        self.assertContains(r, f'href="{VENTANA}"')
        self.assertContains(r, 'Elegir qué va a Nagios')

    def test_las_pestanas(self):
        d = self.d
        MaquinaFueraDeNagios.objects.create(maquina=d['pc-ejemplo-02'])
        r = self.client.get(VENTANA)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['pestana'], 'equipos')
        self.assertContains(r, 'La próxima descarga')
        cuentas = r.context['cuentas']
        pueden = Maquina.objects.filter(estado__in=('activa', 'apagada'), excluir_descubrimiento=False,
                                        ip_principal__isnull=False).count()
        self.assertEqual(cuentas['maquinas'], {'van': pueden - 1, 'quitadas': 1, 'nunca': 5})
        self.assertContains(r, f'van {pueden - 1} · no van 1 · no pueden ir 5')
        # la retirada no sale; las que no pueden ir, en gris y con el porqué
        self.assertNotContains(r, 'retirada-ejemplo')
        for nombre, porque in (('averiada-ejemplo', 'averiada'), ('sin-ip-ejemplo', 'sin IP principal'),
                               ('excluida-ejemplo', 'marcada como «Excluir del descubrimiento»')):
            m = d[nombre]
            self.assertContains(r, f'id="va-{m.pk}" disabled')
            self.assertContains(r, f'No puede ir: {porque}')
        # la quitada, sin marcar; las demás, marcadas; con un enlace a sus puertos (en su página)
        self.assertContains(r, f'name="va" value="{d["pc-ejemplo-02"].pk}" id="va-{d["pc-ejemplo-02"].pk}">')
        self.assertContains(r, f'name="va" value="{d["servidor-ejemplo"].pk}" id="va-{d["servidor-ejemplo"].pk}" checked>')
        self.assertContains(r, f'href="{puertos_url(d["servidor-ejemplo"])}?volver=')
        self.assertNotContains(r, 'name="puerto_va"')
        r = self.client.get(puertos_url(d['servidor-ejemplo']))
        self.assertContains(r, 'value="tcp/5432" checked')
        # los puestos de usuario, sin los puertos del escáner (como en la exportación)
        r = self.client.get(puertos_url(d['pc-ejemplo-01']))
        self.assertEqual([p['puerto'] for p in r.context['pagina']], [3389])
        self.assertContains(r, 'value="tcp/3389" checked')
        # las otras dos
        r = self.client.get(VENTANA, {'pestana': 'comprobaciones'})
        self.assertContains(r, 'name="nagios_snmp" value="si" id="nagios_snmp" checked')
        self.assertContains(r, 'id="comprobacion-equipo" checked disabled')
        r = self.client.get(VENTANA, {'pestana': 'webs'})
        self.assertContains(r, f'name="url_va" value="{d["Wiki"].pk}" checked')
        # sin usuario, contraseña ni consulta
        self.assertContains(r, 'https://web-ejemplo.example.org/wiki/')
        self.assertNotContains(r, 'clave-de-prueba')
        self.assertNotContains(r, f'name="url_va" value="{d["Vieja"].pk}"')
        self.assertNotContains(r, f'name="url_va" value="{d["Escritorio remoto"].pk}"')
        self.assertContains(r, f'name="cert_va" value="{d["correo.example.org"].pk}" checked')
        self.assertNotContains(r, f'name="cert_va" value="{d["firma.example.org"].pk}"')
        self.assertNotContains(r, f'name="cert_va" value="{d["retirado.example.org"].pk}"')
        # una pestaña que no existe: Equipos
        self.assertEqual(self.client.get(VENTANA, {'pestana': 'otra'}).context['pestana'], 'equipos')

    def test_los_filtros(self):
        d = self.d
        MaquinaFueraDeNagios.objects.create(maquina=d['pc-ejemplo-02'])

        def vistas(**filtros):
            r = self.client.get(VENTANA, filtros)
            self.assertEqual(r.status_code, 200)
            return {m.nombre for m in r.context['filas']}

        self.assertEqual(vistas(va='no'), {'pc-ejemplo-02'})
        self.assertEqual(vistas(va='nunca'), {'averiada-ejemplo', 'excluida-ejemplo', 'sin-principal-ejemplo',
                                               'sin-ip-ejemplo', 'sw-sin-ip'})
        self.assertEqual(vistas(va=['no', 'nunca'], q='pc'), {'pc-ejemplo-02'})
        # por IP, como en la lista de máquinas
        self.assertEqual(vistas(q='192.0.2.2'), {'sw-cpd-1', 'hv-ejemplo', 'vm-ejemplo'})
        self.assertEqual(vistas(estado='averiada'), {'averiada-ejemplo'})
        self.assertEqual(vistas(tipo_categoria='red', va='si'),
                         {'fw-ejemplo', 'sw-cpd-1', 'sw-cpd-2', 'sw-cpd-3', 'sw-planta-1', 'ap-ejemplo'})
        self.assertEqual(vistas(sede=d['norte'].pk, q='sw'), {'sw-planta-1', 'sw-sin-ip'})
        self.assertEqual(vistas(criticidad='alta'), {'fw-ejemplo', 'servidor-ejemplo'})
        # los de la lista de máquinas que aquí no están, no filtran
        self.assertIn('srv-nagios', vistas(fabricante=999))

    def test_paginas_y_consultas(self):
        """De 50 en 50, y las mismas consultas con más máquinas (y sus puertos)."""
        def cuenta():
            self.client.get(VENTANA)
            with CaptureQueriesContext(connection) as capturadas:
                r = self.client.get(VENTANA)
            return len(capturadas), r

        antes, _ = cuenta()
        servidor = CategoriaMaquina.objects.get(nombre='Servidor')
        for n in range(60):
            m = Maquina.objects.create(nombre=f'srv-mas-{n:02}', categoria=servidor)
            m.ip_principal = DireccionIP.objects.create(direccion=inet(f'203.0.113.{n + 100}/24'), maquina=m)
            m.save()
            PuertoAbierto.objects.create(ip=m.ip_principal, puerto=22, protocolo='tcp', estado='confirmado')
            if n % 2:
                MaquinaFueraDeNagios.objects.create(maquina=m)
        despues, r = cuenta()
        self.assertEqual(antes, despues)
        self.assertEqual(len(r.context['filas']), 50)
        self.assertContains(r, '1 de 2')
        r = self.client.get(VENTANA, {'page': 2, 'q': 'srv-mas'})
        self.assertEqual(len(r.context['filas']), 10)
        self.assertContains(r, 'q=srv-mas&amp;page=1')
        for pestana in ('comprobaciones', 'webs'):
            self.client.get(VENTANA, {'pestana': pestana})
            with CaptureQueriesContext(connection) as capturadas:
                self.client.get(VENTANA, {'pestana': pestana})
            self.assertLess(len(capturadas), antes, pestana)

    def test_guardar_equipos(self):
        d = self.d
        servidor, pc, sw = d['servidor-ejemplo'], d['pc-ejemplo-02'], d['sw-cpd-1']
        volver = f'{VENTANA}?pestana=equipos&q=ejemplo&page=1'
        r, registro = self.guarda(EQUIPOS, {
            'en_pagina': [servidor.pk, pc.pk, sw.pk], 'va': [servidor.pk, sw.pk], 'volver': volver})
        self.assertRedirects(r, volver, fetch_redirect_response=False)
        self.assertEqual(list(MaquinaFueraDeNagios.objects.values_list('maquina', flat=True)), [pc.pk])
        # en el registro: quién, desde dónde y cuántos (sin nombres)
        self.assertEqual(len(registro), 1)
        self.assertIn("usuario='admin' ip=127.0.0.1 maquinas=3 quitadas=1 puestas=0", registro[0])
        self.assertNotIn('pc-ejemplo', registro[0])
        # los puertos, en su página: vuelve a la lista de donde se llegó
        r, registro = self.guarda(guardar_puertos_url(servidor), {
            'puerto_en_pagina': ['tcp/22', 'tcp/5432'], 'puerto_va': ['tcp/22'], 'volver': volver})
        self.assertRedirects(r, volver, fetch_redirect_response=False)
        self.assertEqual(list(PuertoFueraDeNagios.objects.values_list('maquina', 'protocolo', 'puerto')),
                         [(servidor.pk, 'tcp', 5432)])
        self.assertIn("usuario='admin' ip=127.0.0.1 puertos=2 quitados=1 puestos=0", registro[0])
        # y lo vuelve a poner
        self.guarda(EQUIPOS, {'en_pagina': [pc.pk, servidor.pk], 'va': [pc.pk, servidor.pk]})
        self.guarda(guardar_puertos_url(servidor), {'puerto_en_pagina': ['tcp/5432'], 'puerto_va': ['tcp/5432']})
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())
        self.assertFalse(PuertoFueraDeNagios.objects.exists())
        # con historial y su motivo
        eventos = apps.get_model('nucleo', 'MaquinaFueraDeNagiosEvent').objects.order_by('pgh_id')
        self.assertEqual([e.pgh_label for e in eventos], ['insert', 'delete'])
        self.assertEqual(eventos[0].pgh_context.metadata['motivo'], 'Elegir qué va a Nagios')
        self.assertEqual(apps.get_model('nucleo', 'PuertoFueraDeNagiosEvent').objects.count(), 2)

    def test_lo_que_no_vale(self):
        d = self.d
        servidor = d['servidor-ejemplo']
        for datos in ({'en_pagina': 'x'}, {'en_pagina': '-1'}, {'va': '1e3'}, {'en_pagina': '1' * 10}):
            with self.subTest(datos=datos), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.post(EQUIPOS, datos).status_code, 400)
        for datos in ({'puerto_en_pagina': 'tcp/70000'}, {'puerto_va': 'icmp/1'}, {'puerto_en_pagina': 'tcp/0'},
                      {'puerto_en_pagina': f'{servidor.pk}/tcp/22'}, {'puerto_va': 'tcp/22 '}):
            with self.subTest(datos=datos), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.post(guardar_puertos_url(servidor), datos).status_code, 400)
        for datos in ({'url_en_pagina': 'x'}, {'cert_va': '1;2'}):
            with self.subTest(datos=datos), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.post(WEBS, datos).status_code, 400)
        with self.assertLogs('django.request', 'WARNING'):
            self.assertEqual(self.client.post(TODAS, {'que': 'borrar', 'confirmado': 'si'}).status_code, 400)
        # las que no pueden ir, las que no existen y un puerto que no iría: no se tocan
        averiada, retirada = d['averiada-ejemplo'], d['retirada-ejemplo']
        r, _ = self.guarda(EQUIPOS, {'en_pagina': [averiada.pk, retirada.pk, 999999, servidor.pk], 'va': [servidor.pk]})
        mensajes = [str(m) for m in r.wsgi_request._messages]
        self.assertIn('3 máquinas ya no se pueden elegir: no se han tocado.', mensajes)
        r, _ = self.guarda(guardar_puertos_url(servidor), {'puerto_en_pagina': ['tcp/8080', 'udp/53']})
        self.assertIn('2 puertos ya no se pueden elegir: no se han tocado.', [str(m) for m in r.wsgi_request._messages])
        # los puertos de una máquina que no puede ir (o que no existe): no se tocan
        for m in (averiada, retirada):
            r = self.client.post(guardar_puertos_url(m), {'puerto_en_pagina': ['tcp/22']})
            self.assertEqual(r.status_code, 302)
            self.assertIn('Esa máquina ya no se puede elegir: no se ha tocado.',
                          [str(x) for x in r.wsgi_request._messages])
        self.assertEqual(self.client.post(reverse('nucleo:nagios_elegir_guardar_puertos', args=[999999]),
                                          {'puerto_en_pagina': ['tcp/22']}).status_code, 302)
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())
        self.assertFalse(PuertoFueraDeNagios.objects.exists())
        # la página de los puertos: la retirada, no existe; la que no puede ir, sin casillas y con el porqué
        with self.assertLogs('django.request', 'WARNING'):
            self.assertEqual(self.client.get(puertos_url(retirada)).status_code, 404)
        r = self.client.get(puertos_url(averiada))
        self.assertContains(r, 'Esta máquina no puede ir a Nagios: averiada.')
        self.assertNotContains(r, 'name="puerto_va"')
        # «volver» que no es de la ventana (o con un salto de línea): a la pestaña Equipos
        for volver in ('//otra-web.example.com/', f'{VENTANA}?pestana=equipos\r\nX-Otra: 1', 'https://example.com/'):
            r = self.client.get(puertos_url(servidor), {'volver': volver})
            self.assertEqual(r.context['volver'], f'{VENTANA}?pestana=equipos')
            r, _ = self.guarda(guardar_puertos_url(servidor), {'puerto_en_pagina': ['tcp/22'], 'puerto_va': ['tcp/22'],
                                                               'volver': volver})
            self.assertRedirects(r, f'{VENTANA}?pestana=equipos', fetch_redirect_response=False)
        # «va» sin estar en la página: no se toca
        MaquinaFueraDeNagios.objects.create(maquina=d['pc-ejemplo-02'])
        self.guarda(EQUIPOS, {'en_pagina': [servidor.pk], 'va': [servidor.pk, d['pc-ejemplo-02'].pk]})
        self.assertTrue(MaquinaFueraDeNagios.objects.filter(maquina=d['pc-ejemplo-02']).exists())
        # «volver» a otra web: a la ventana
        r, _ = self.guarda(EQUIPOS, {'en_pagina': [servidor.pk], 'va': [servidor.pk],
                                     'volver': '//otra-web.example.com/'})
        self.assertRedirects(r, f'{VENTANA}?pestana=equipos', fetch_redirect_response=False)
        # una aplicación retirada o sin URL y un certificado de cliente o retirado: no se tocan
        self.guarda(WEBS, {'url_en_pagina': [d['Vieja'].pk, d['Escritorio remoto'].pk],
                           'cert_en_pagina': [d['firma.example.org'].pk, d['retirado.example.org'].pk]})
        self.assertFalse(UrlFueraDeNagios.objects.exists())
        self.assertFalse(CertificadoFueraDeNagios.objects.exists())

    def test_los_puertos_de_una_maquina(self):
        d = self.d
        dns, servidor = d['dns-ejemplo'], d['servidor-ejemplo']
        # el DNS, una sola casilla (por TCP y UDP); quitarlo quita el servicio DNS 53 de la descarga
        r = self.client.get(puertos_url(dns))
        self.assertEqual([p['etiqueta'] for p in r.context['pagina'] if p['puerto'] == 53], ['53/tcp y udp'])
        self.assertContains(r, 'value="tcp/53" checked')
        self.assertNotContains(r, 'value="udp/53"')
        self.guarda(guardar_puertos_url(dns), {'puerto_en_pagina': ['tcp/53', 'udp/123'], 'puerto_va': ['udp/123']})
        self.assertEqual(list(PuertoFueraDeNagios.objects.values_list('protocolo', 'puerto')), [('tcp', 53)])
        x = inventario.lee(servidor=d['srv-nagios'])
        self.assertNotIn('DNS 53', {s for _, s in servicios(x) if _ == nombres(x)[dns.pk]})
        self.assertEqual(x.elegido, {'puertos': 1})
        self.assertEqual(cuentas()['puertos'], 1)
        # ponerlo borra las dos filas (también una de UDP que se guardó antes)
        PuertoFueraDeNagios.objects.create(maquina=dns, protocolo='udp', puerto=53)
        self.guarda(guardar_puertos_url(dns), {'puerto_en_pagina': ['tcp/53'], 'puerto_va': ['tcp/53']})
        self.assertFalse(PuertoFueraDeNagios.objects.exists())
        # un quitado que el escáner ya no ve: sale (para volver a ponerlo), pero no cuenta
        PuertoFueraDeNagios.objects.create(maquina=servidor, protocolo='tcp', puerto=5432)
        PuertoAbierto.objects.filter(ip__maquina=servidor, puerto=5432).delete()
        r = self.client.get(puertos_url(servidor))
        quitado = next(p for p in r.context['pagina'] if p['puerto'] == 5432)
        self.assertEqual((quitado['va'], quitado['visto']), (False, False))
        self.assertContains(r, 'El escáner ya no lo ve')
        self.assertEqual((r.context['no_van'], r.context['ya_no_se_ven']), (0, 1))
        self.assertEqual(cuentas()['puertos'], 0)
        self.assertEqual(inventario.lee().elegido, {})
        fila = next(m for m in self.client.get(VENTANA, {'q': 'servidor-ejemplo'}).context['filas']
                    if m.pk == servidor.pk)
        self.assertEqual((fila.puertos_fuera, fila.ya_no_se_ven), (0, 1))
        self.guarda(guardar_puertos_url(servidor), {'puerto_en_pagina': ['tcp/5432'], 'puerto_va': ['tcp/5432']})
        self.assertFalse(PuertoFueraDeNagios.objects.exists())
        # de una máquina quitada, o con los puertos quitados de una vez: se puede elegir, y lo dice
        MaquinaFueraDeNagios.objects.create(maquina=servidor)
        Ajustes.objects.update(nagios_puertos=False)
        r = self.client.get(puertos_url(servidor))
        self.assertContains(r, 'La máquina está quitada en «Equipos»')
        self.assertContains(r, 'La comprobación de los puertos está quitada')
        self.assertContains(r, 'name="puerto_va"')

    def test_la_pagina_de_los_puertos_en_pocas_consultas(self):
        servidor = self.d['servidor-ejemplo']
        self.client.get(puertos_url(servidor))
        with CaptureQueriesContext(connection) as antes:
            self.client.get(puertos_url(servidor))
        for n in range(1, 40):
            PuertoAbierto.objects.create(ip=servidor.ip_principal, puerto=20000 + n, protocolo='tcp',
                                         estado='confirmado')
            if n % 3 == 0:
                PuertoFueraDeNagios.objects.create(maquina=servidor, protocolo='tcp', puerto=20000 + n)
        with CaptureQueriesContext(connection) as despues:
            r = self.client.get(puertos_url(servidor))
        self.assertEqual(len(antes), len(despues))
        self.assertEqual(r.context['no_van'], 13)

    def test_las_cuentas_son_las_del_leeme(self):
        """«La próxima descarga» y la página de Nagios cuentan lo mismo que el LEEME.txt: lo quitado que, si no,
        iría."""
        d = self.d
        servidor, ldap = d['servidor-ejemplo'], d['ldap-ejemplo']

        def igual():
            c = cuentas()
            x = inventario.lee(servidor=d['srv-nagios'])
            self.assertEqual({'maquinas': c['maquinas']['quitadas'], 'puertos': c['puertos'],
                              'urls': c['urls']['quitadas'], 'certificados': c['certificados']['quitadas']},
                             {k: x.elegido.get(k, 0) for k in ('maquinas', 'puertos', 'urls', 'certificados')})
            return c

        # una máquina quitada con un puerto suyo quitado: cuenta la máquina, no el puerto
        MaquinaFueraDeNagios.objects.create(maquina=servidor)
        PuertoFueraDeNagios.objects.create(maquina=servidor, protocolo='tcp', puerto=5432)
        self.assertEqual(igual()['puertos'], 0)
        # una máquina quitada con su certificado quitado: no cuenta el certificado (no va, como ella)
        MaquinaFueraDeNagios.objects.create(maquina=ldap)
        CertificadoFueraDeNagios.objects.create(certificado=d['ldaps.example.org'])
        self.assertEqual(igual()['certificados']['quitadas'], 0)
        r = self.client.get(VENTANA, {'pestana': 'webs', 'qw': 'ldaps'})
        self.assertContains(r, 'no va: está en una máquina quitada')
        # una URL ftp: ni va ni se puede quitar (en gris, sin casilla); quitada a mano, no cuenta
        ftp = d['Ficheros']
        UrlFueraDeNagios.objects.create(aplicacion=ftp)
        c = igual()
        self.assertEqual(c['urls']['quitadas'], 0)
        r = self.client.get(VENTANA, {'pestana': 'webs', 'qw': 'Ficheros'})
        self.assertContains(r, 'No va nunca: solo se vigilan las URL http y https')
        self.assertNotContains(r, f'name="url_va" value="{ftp.pk}"')
        _, registro = self.guarda(WEBS, {'url_en_pagina': [ftp.pk]})
        self.assertIn('urls=0', registro[0])
        # y en la página de Nagios, lo mismo
        r = self.client.get(PAGINA)
        self.assertEqual(r.context['cuentas'], cuentas())

    def test_poner_y_quitar_todas(self):
        d = self.d
        # la confirmación dice cuántas (solo las que pueden ir y ahora van)
        r = self.client.post(TODAS, {'que': 'desmarcar', 'filtros': 'q=sw'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['n'], 4)
        self.assertContains(r, '¿Quitar de Nagios 4 máquinas?')
        self.assertContains(r, 'name="filtros" value="q=sw"')
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())
        r, registro = self.guarda(TODAS, {'que': 'desmarcar', 'filtros': 'q=sw', 'confirmado': 'si'})
        self.assertRedirects(r, f'{VENTANA}?pestana=equipos&q=sw', fetch_redirect_response=False)
        self.assertEqual(set(MaquinaFueraDeNagios.objects.values_list('maquina__nombre', flat=True)),
                         {'sw-cpd-1', 'sw-cpd-2', 'sw-cpd-3', 'sw-planta-1'})
        self.assertIn("que=desmarcar maquinas=4", registro[0])
        # otra vez: ninguna más
        self.assertEqual(self.client.post(TODAS, {'que': 'desmarcar', 'filtros': 'q=sw'}).context['n'], 0)
        # las de otro filtro (página, pestaña y lo que no es un filtro no cuentan): vuelven solo esas
        r = self.client.post(TODAS, {'que': 'marcar', 'filtros': f'q=sw&sede={d["norte"].pk}&page=3&pestana=webs'})
        self.assertEqual(r.context['n'], 1)
        self.guarda(TODAS, {'que': 'marcar', 'filtros': f'q=sw&sede={d["norte"].pk}', 'confirmado': 'si'})
        self.assertEqual(MaquinaFueraDeNagios.objects.count(), 3)
        # sin filtros: todas las que pueden ir
        self.guarda(TODAS, {'que': 'desmarcar', 'filtros': '', 'confirmado': 'si'})
        self.assertEqual(set(MaquinaFueraDeNagios.objects.values_list('maquina', flat=True)),
                         set(Maquina.objects.filter(estado__in=('activa', 'apagada'), excluir_descubrimiento=False,
                                                    ip_principal__isnull=False).values_list('pk', flat=True)))
        x = inventario.lee()
        self.assertEqual(nombres(x), {})
        self.guarda(TODAS, {'que': 'marcar', 'filtros': '', 'confirmado': 'si'})
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())

    def test_poner_y_quitar_todas_en_pocas_consultas(self):
        servidor = CategoriaMaquina.objects.get(nombre='Servidor')
        for n in range(30):
            m = Maquina.objects.create(nombre=f'srv-mas-{n:02}', categoria=servidor)
            m.ip_principal = DireccionIP.objects.create(direccion=inet(f'203.0.113.{n + 100}/24'), maquina=m)
            m.save()
        with CaptureQueriesContext(connection) as capturadas, self.assertLogs('nucleo.auditoria', 'INFO'):
            self.client.post(TODAS, {'que': 'desmarcar', 'filtros': 'q=srv-mas', 'confirmado': 'si'})
        self.assertEqual(MaquinaFueraDeNagios.objects.count(), 30)
        self.assertLess(len(capturadas), 20)

    def test_las_comprobaciones(self):
        r, registro = self.guarda(COMPROBACIONES, {'nagios_puertos': 'si', 'nagios_urls': 'si',
                                                   'nagios_certificados': 'no'})
        ajustes = Ajustes.actuales()
        self.assertEqual((ajustes.nagios_puertos, ajustes.nagios_snmp, ajustes.nagios_certificados,
                          ajustes.nagios_urls), (True, False, False, True))
        self.assertIn('cambian=2 no_van=2', registro[0])
        e = Eleccion.guardada()
        self.assertEqual(e.comprobaciones_fuera, ('SNMP', 'caducidad de los certificados'))
        x = inventario.lee()
        self.assertFalse(servicios(x, 'snmp') | servicios(x, 'certificado'))
        r = self.client.get(VENTANA)
        self.assertContains(r, 'ninguno va: la comprobación de la caducidad está quitada')

    def test_guardar_webs(self):
        d = self.d
        wiki, portal, correo = d['Wiki'], d['Portal'], d['correo.example.org']
        _, registro = self.guarda(WEBS, {'url_en_pagina': [wiki.pk, portal.pk], 'url_va': [portal.pk],
                                         'cert_en_pagina': [correo.pk]})
        self.assertEqual(list(UrlFueraDeNagios.objects.values_list('aplicacion', flat=True)), [wiki.pk])
        self.assertEqual(list(CertificadoFueraDeNagios.objects.values_list('certificado', flat=True)), [correo.pk])
        self.assertIn('urls=2 urls_quitadas=1 urls_puestas=0 certificados=1 certificados_quitados=1', registro[0])
        x = inventario.lee()
        self.assertEqual(x.elegido, {'urls': 1, 'certificados': 1})
        self.guarda(WEBS, {'url_en_pagina': [wiki.pk], 'url_va': [wiki.pk], 'cert_en_pagina': [correo.pk],
                           'cert_va': [correo.pk]})
        self.assertFalse(UrlFueraDeNagios.objects.exists() or CertificadoFueraDeNagios.objects.exists())
        # la búsqueda de la pestaña
        r = self.client.get(VENTANA, {'pestana': 'webs', 'qw': 'portal'})
        self.assertEqual([a.nombre for a in r.context['pagina_urls']], ['Portal'])
        self.assertEqual([c.nombre_comun for c in r.context['pagina_certs']], ['portal.example.org'])

    def test_lo_quitado_se_borra_con_lo_suyo(self):
        d = self.d
        MaquinaFueraDeNagios.objects.create(maquina=d['pc-ejemplo-02'])
        PuertoFueraDeNagios.objects.create(maquina=d['pc-ejemplo-02'], protocolo='tcp', puerto=22)
        UrlFueraDeNagios.objects.create(aplicacion=d['Wiki'])
        CertificadoFueraDeNagios.objects.create(certificado=d['correo.example.org'])
        d['pc-ejemplo-02'].delete()
        d['Wiki'].delete()
        d['correo.example.org'].delete()
        for modelo in (MaquinaFueraDeNagios, PuertoFueraDeNagios, UrlFueraDeNagios, CertificadoFueraDeNagios):
            self.assertFalse(modelo.objects.exists(), modelo)

    def test_el_servidor_se_queda(self):
        srv = self.d['srv-nagios']
        self.assertIsNone(self.client.get(PAGINA).context['form'].initial.get('servidor'))
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(DESCARGA, {'servidor': srv.pk})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Ajustes.actuales().nagios_servidor, srv)
        r = self.client.get(PAGINA)
        self.assertContains(r, f'<option value="{srv.pk}" selected>')
        # se puede cambiar: sin servidor
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            self.client.post(DESCARGA, {'servidor': ''})
        self.assertIsNone(Ajustes.actuales().nagios_servidor)
        # si se borra la máquina, se queda sin él
        Ajustes.objects.update(nagios_servidor=srv)
        srv.delete()
        self.assertIsNone(Ajustes.actuales().nagios_servidor)

    def test_la_descarga_con_lo_quitado(self):
        d = self.d
        MaquinaFueraDeNagios.objects.create(maquina=d['pc-ejemplo-02'])
        UrlFueraDeNagios.objects.create(aplicacion=d['Wiki'])
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(DESCARGA, {'servidor': d['srv-nagios'].pk})
        from .tests_nagios import descomprime
        leeme = descomprime(r.content)[escribe.LEEME]
        self.assertIn('  - 1 máquina.\n  - 1 URL de una aplicación.', leeme)
        r = self.client.get(PAGINA)
        self.assertContains(r, '1 quitada en «Elegir qué va a Nagios»')

    def test_url_visible(self):
        for url, visible in (('https://usuario:clave@web.example.org:8443/a/?b=1#c', 'https://web.example.org:8443/a/'),
                             ('portal.example.org/x?y', 'portal.example.org/x'),
                             ('https://[2001:db8::1]/', 'https://[2001:db8::1]/'),
                             ('https://web ejemplo/', 'https://web ejemplo/')):
            with self.subTest(url=url):
                self.assertEqual(url_visible(url), visible)


@override_settings(SECURE_SSL_REDIRECT=False)
class NingunFormularioPasaDelTope(TestCase):
    """Cada formulario de la ventana manda menos campos de los que deja Django (DATA_UPLOAD_MAX_NUMBER_FIELDS): una
    página de 50 servidores con 15 puertos cada uno se guarda entera (antes mandaba un campo por puerto y daba 400), y
    la de una máquina con muchos puertos va de 200 en 200."""
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser('admin', '', None)
        servidor = CategoriaMaquina.objects.get(nombre='Servidor')
        cls.maquinas = []
        for n in range(50):
            m = Maquina.objects.create(nombre=f'srv-puertos-{n:02}', categoria=servidor)
            m.ip_principal = DireccionIP.objects.create(direccion=inet(f'203.0.113.{n + 1}/24'), maquina=m)
            m.save()
            PuertoAbierto.objects.bulk_create([PuertoAbierto(ip=m.ip_principal, puerto=p, protocolo='tcp',
                                                             estado='confirmado')
                                               for p in (22, 25, 80, 110, 143, 443, 993, 3306, 5432, 8080, 8443,
                                                         9100, 10050, 3389, 5985)])
            cls.maquinas.append(m)
        cls.muchos = Maquina.objects.create(nombre='srv-muchos-puertos', categoria=servidor)
        cls.muchos.ip_principal = DireccionIP.objects.create(direccion=inet('198.51.100.7/24'), maquina=cls.muchos)
        cls.muchos.save()
        PuertoAbierto.objects.bulk_create([PuertoAbierto(ip=cls.muchos.ip_principal, puerto=30000 + n, protocolo='tcp',
                                                         estado='confirmado') for n in range(250)])
        Aplicacion.objects.bulk_create([Aplicacion(nombre=f'Aplicación {n:02}', url=f'https://app-{n:02}.example.org/',
                                                   estado='produccion') for n in range(60)])
        Certificado.objects.bulk_create([Certificado(nombre_comun=f'app-{n:02}.example.org',
                                                     caducidad=date.today() + timedelta(days=200))
                                         for n in range(60)])

    def setUp(self):
        self.client.force_login(self.admin)
        self.tope = settings.DATA_UPLOAD_MAX_NUMBER_FIELDS

    def test_la_pagina_de_equipos_entera(self):
        r = self.client.get(VENTANA, {'q': 'srv-puertos'})
        self.assertEqual(len(r.context['filas']), 50)
        datos = lo_que_manda(r, EQUIPOS)
        self.assertLess(cuantos_campos(datos), 150)
        # desmarcar la primera, como en el navegador
        primera = datos['va'].pop(0)
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(EQUIPOS, datos)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(list(MaquinaFueraDeNagios.objects.values_list('maquina', flat=True)), [int(primera)])

    def test_los_puertos_de_una_maquina_con_muchos(self):
        r = self.client.get(puertos_url(self.muchos))
        self.assertEqual(len(r.context['pagina']), POR_PAGINA_PUERTOS)
        self.assertContains(r, '1 de 2')
        for pagina, quitado in ((1, 'tcp/30000'), (2, 'tcp/30249')):
            r = self.client.get(puertos_url(self.muchos), {'pagina_puerto': pagina})
            datos = lo_que_manda(r, guardar_puertos_url(self.muchos))
            self.assertLess(cuantos_campos(datos), self.tope)
            datos['puerto_va'].remove(quitado)
            with self.assertLogs('nucleo.auditoria', 'INFO'):
                self.assertEqual(self.client.post(guardar_puertos_url(self.muchos), datos).status_code, 302)
        self.assertEqual(sorted(PuertoFueraDeNagios.objects.values_list('puerto', flat=True)), [30000, 30249])

    def test_la_de_webs(self):
        r = self.client.get(VENTANA, {'pestana': 'webs'})
        datos = lo_que_manda(r, WEBS)
        self.assertLess(cuantos_campos(datos), self.tope)
        datos['url_va'].pop(0)
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            self.assertEqual(self.client.post(WEBS, datos).status_code, 302)
        self.assertEqual(UrlFueraDeNagios.objects.count(), 1)

    def test_el_tope(self):
        """Lo más que puede mandar cada formulario, con las páginas llenas, frente al tope de Django."""
        from .nagios.ventana import POR_PAGINA
        equipos = 2 * POR_PAGINA + 2                # en_pagina y va por máquina, el token y volver
        puertos = 2 * POR_PAGINA_PUERTOS + 2        # puerto_en_pagina y puerto_va por puerto
        webs = 4 * POR_PAGINA + 2                   # dos por URL y dos por certificado
        self.assertLess(max(equipos, puertos, webs), self.tope // 2)


@override_settings(SECURE_SSL_REDIRECT=False)
class SinPermiso(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('prepara_grupos', stdout=io.StringIO())
        cls.maquina = Maquina.objects.create(nombre='srv-ejemplo')
        cls.maquina.ip_principal = DireccionIP.objects.create(direccion=inet('192.0.2.5/24'), maquina=cls.maquina)
        cls.maquina.save()

    def test_solo_quien_puede_exportar(self):
        for grupo in ('Solo lectura', 'Uso diario'):
            usuario = get_user_model().objects.create_user(grupo.lower().replace(' ', '.'), '', None)
            usuario.groups.add(Group.objects.get(name=grupo))
            self.client.force_login(usuario)
            for url, pide in ((VENTANA, self.client.get), (EQUIPOS, self.client.post), (TODAS, self.client.post),
                              (COMPROBACIONES, self.client.post), (WEBS, self.client.post),
                              (puertos_url(self.maquina), self.client.get),
                              (guardar_puertos_url(self.maquina), self.client.post)):
                with self.subTest(grupo=grupo, url=url), self.assertLogs('django.request', 'WARNING'):
                    self.assertEqual(pide(url, {'en_pagina': self.maquina.pk, 'que': 'desmarcar',
                                                'confirmado': 'si'}).status_code, 403)
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())
        self.assertTrue(Ajustes.actuales().nagios_puertos)

    def test_sin_entrar(self):
        r = self.client.get(VENTANA)
        self.assertEqual(r.status_code, 302)

    def test_por_post_y_con_el_token(self):
        admin = get_user_model().objects.create_superuser('admin', '', None)
        self.client.force_login(admin)
        for url in (EQUIPOS, TODAS, COMPROBACIONES, WEBS, guardar_puertos_url(self.maquina)):
            with self.subTest(url=url), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.get(url).status_code, 405)
        with self.assertLogs('django.request', 'WARNING'):
            self.assertEqual(self.client.post(puertos_url(self.maquina)).status_code, 405)
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(admin)
        for url in (EQUIPOS, TODAS, COMPROBACIONES, WEBS, guardar_puertos_url(self.maquina)):
            with self.subTest(url=url), self.assertLogs('django.security.csrf', 'WARNING'):
                self.assertEqual(cliente.post(url, {'en_pagina': self.maquina.pk, 'que': 'desmarcar',
                                                    'confirmado': 'si', 'puerto_en_pagina': 'tcp/22'}).status_code,
                                 403)
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())
        self.assertFalse(PuertoFueraDeNagios.objects.exists())
        # la ventana, con el token en cada formulario
        r = self.client.get(VENTANA)
        self.assertGreaterEqual(r.content.decode().count('name="csrfmiddlewaretoken"'), 3)
        self.assertNotIn(b'<script>', r.content)
        self.assertNotIn(b'onclick', r.content)
