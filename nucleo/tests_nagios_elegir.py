"""
«Elegir qué va a Nagios» (nucleo/nagios/eleccion.py y ventana.py): lo quitado en cada nivel (las máquinas, sus
puertos, las comprobaciones, las URL de las aplicaciones y los certificados) y lo que hace con la exportación; que los
nombres de los equipos no cambian al quitar otro; que nagios -v la da por buena con lo que se quite (padres,
anfitriones de virtuales, el servidor de Nagios, todos los puertos, todas las URL de una web, todo menos una máquina y
todo); la ventana (sus pestañas, lo que guarda, «Poner todas» y «Quitar todas», los ids que no valen, los permisos,
el token CSRF, el registro de auditoría y las consultas) y la página de Exportar a Nagios con el servidor guardado.
Sin nada quitado sale igual que antes: tests_nagios_referencia.py.
"""
import io
import os
import unittest
from datetime import date, timedelta

from django.apps import apps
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
from .tests_nagios import CUANDO, crea_red_de_ejemplo, inet, lee_cfg
from .tests_nagios_validar import BINARIO, DE_SERIE, RAIZ, SinErrores

VENTANA = reverse('nucleo:nagios_elegir')
EQUIPOS = reverse('nucleo:nagios_elegir_equipos')
TODAS = reverse('nucleo:nagios_elegir_todas')
COMPROBACIONES = reverse('nucleo:nagios_elegir_comprobaciones')
WEBS = reverse('nucleo:nagios_elegir_webs')
PAGINA = reverse('nucleo:nagios')
DESCARGA = reverse('nucleo:nagios_descargar')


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
        # la quitada, sin marcar; las demás, marcadas; con sus puertos dentro
        self.assertContains(r, f'name="va" value="{d["pc-ejemplo-02"].pk}" id="va-{d["pc-ejemplo-02"].pk}">')
        self.assertContains(r, f'name="va" value="{d["servidor-ejemplo"].pk}" id="va-{d["servidor-ejemplo"].pk}" checked>')
        self.assertContains(r, f'value="{d["servidor-ejemplo"].pk}/tcp/5432" checked')
        self.assertContains(r, f'value="{d["pc-ejemplo-01"].pk}/tcp/3389" checked')
        self.assertContains(r, '<details')
        # los puestos de usuario, sin los puertos del escáner (como en la exportación)
        self.assertEqual([p['puerto'] for p in next(m for m in r.context['filas']
                                                     if m.pk == d['pc-ejemplo-01'].pk).puertos], [3389])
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
            'en_pagina': [servidor.pk, pc.pk, sw.pk], 'va': [servidor.pk, sw.pk],
            'puerto_en_pagina': [f'{servidor.pk}/tcp/22', f'{servidor.pk}/tcp/5432'],
            'puerto_va': [f'{servidor.pk}/tcp/22'], 'volver': volver})
        self.assertRedirects(r, volver, fetch_redirect_response=False)
        self.assertEqual(list(MaquinaFueraDeNagios.objects.values_list('maquina', flat=True)), [pc.pk])
        self.assertEqual(list(PuertoFueraDeNagios.objects.values_list('maquina', 'protocolo', 'puerto')),
                         [(servidor.pk, 'tcp', 5432)])
        # en el registro: quién, desde dónde y cuántos (sin nombres)
        self.assertEqual(len(registro), 1)
        self.assertIn("usuario='admin' ip=127.0.0.1 maquinas=3 quitadas=1 puestas=0 puertos_quitados=1 "
                      "puertos_puestos=0", registro[0])
        self.assertNotIn('pc-ejemplo', registro[0])
        # y lo vuelve a poner
        self.guarda(EQUIPOS, {'en_pagina': [pc.pk, servidor.pk], 'va': [pc.pk, servidor.pk],
                              'puerto_en_pagina': [f'{servidor.pk}/tcp/5432'], 'puerto_va': [f'{servidor.pk}/tcp/5432']})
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
        for datos in ({'en_pagina': 'x'}, {'en_pagina': '-1'}, {'va': '1e3'}, {'en_pagina': '1' * 10},
                      {'puerto_en_pagina': f'{servidor.pk}/tcp/70000'}, {'puerto_va': f'{servidor.pk}/icmp/1'},
                      {'puerto_en_pagina': f'{servidor.pk}/tcp/0'}, {'puerto_en_pagina': 'tcp/22'}):
            with self.subTest(datos=datos), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.post(EQUIPOS, datos).status_code, 400)
        for datos in ({'url_en_pagina': 'x'}, {'cert_va': '1;2'}):
            with self.subTest(datos=datos), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.post(WEBS, datos).status_code, 400)
        with self.assertLogs('django.request', 'WARNING'):
            self.assertEqual(self.client.post(TODAS, {'que': 'borrar', 'confirmado': 'si'}).status_code, 400)
        # las que no pueden ir, las que no existen, un puerto que no iría y uno de otra máquina: no se tocan
        averiada, retirada = d['averiada-ejemplo'], d['retirada-ejemplo']
        r, _ = self.guarda(EQUIPOS, {
            'en_pagina': [averiada.pk, retirada.pk, 999999, servidor.pk], 'va': [servidor.pk],
            'puerto_en_pagina': [f'{servidor.pk}/tcp/8080', f'{servidor.pk}/udp/53', f'{d["sw-cpd-1"].pk}/tcp/22',
                                 f'{averiada.pk}/tcp/22']})
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())
        self.assertFalse(PuertoFueraDeNagios.objects.exists())
        mensajes = [str(m) for m in r.wsgi_request._messages]
        self.assertIn('3 máquinas ya no se pueden elegir: no se han tocado.', mensajes)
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
                              (COMPROBACIONES, self.client.post), (WEBS, self.client.post)):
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
        for url in (EQUIPOS, TODAS, COMPROBACIONES, WEBS):
            with self.subTest(url=url), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.get(url).status_code, 405)
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(admin)
        for url in (EQUIPOS, TODAS, COMPROBACIONES, WEBS):
            with self.subTest(url=url), self.assertLogs('django.security.csrf', 'WARNING'):
                self.assertEqual(cliente.post(url, {'en_pagina': self.maquina.pk, 'que': 'desmarcar',
                                                    'confirmado': 'si'}).status_code, 403)
        self.assertFalse(MaquinaFueraDeNagios.objects.exists())
        # la ventana, con el token en cada formulario
        r = self.client.get(VENTANA)
        self.assertGreaterEqual(r.content.decode().count('name="csrfmiddlewaretoken"'), 3)
        self.assertNotIn(b'<script>', r.content)
        self.assertNotIn(b'onclick', r.content)
