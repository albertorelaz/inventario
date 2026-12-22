"""
Las apps encontradas (WebEncontrada) en la aplicación: si ya están en el inventario (encontradas.py), la lista «Apps
encontradas» con sus filtros, su ficha, darlas de alta como aplicación (con su despliegue), descartarlas y volver a
mostrarlas, con sus permisos; lo que pasa al borrar la aplicación; la limpieza; la tarjeta de la máquina; y que lo que
ha escrito la web sale siempre como texto. Lo que lee el escáner, en escaner/tests_webs.py; las leídas por un nombre,
en tests_por_nombre.py.

IPs y nombres de los datos de las pruebas (10.20.x, example.org).
"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import IntegrityError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion, Despliegue
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from red.models import PuertoAbierto

from . import encontradas
from .encontradas import Situacion
from .formularios import AltaWebFormulario
from .limpiezas import apps_encontradas_que_no_se_ven
from .models import EstadoWeb, WebEncontrada

DE_SIEMPRE = {'http': 80, 'https': 443}


def web(ip, puerto, esquema='http', codigo=200, url=None, estado=EstadoWeb.NUEVA, **campos):
    """Una app encontrada en ese puerto de la IP, como la apunta el escáner (esquema vacío: nunca respondió como web)."""
    abierto = PuertoAbierto.objects.create(ip=ip, puerto=puerto, servicio=esquema or 'http')
    if url is None and esquema:
        host = str(ip.direccion.ip)
        url = f'{esquema}://{host if puerto == DE_SIEMPRE[esquema] else f"{host}:{puerto}"}/'
    return WebEncontrada.objects.create(puerto=abierto, esquema=esquema, codigo=codigo if esquema else None,
                                        url=url or '', estado=estado, **campos)


def casan(w):
    """[(nombre de la aplicación, por qué)] de una web: con qué del inventario casa."""
    w = WebEncontrada.objects.select_related('puerto__ip__maquina').get(pk=w.pk)
    return [(a.nombre, por_que) for a, por_que in encontradas.en_el_inventario([w]).get(w.pk, [])]


def en_la_consulta(w):
    """Lo que dice la consulta (con_situacion) de una web: ¿en el inventario?"""
    return encontradas.con_situacion(WebEncontrada.objects.filter(pk=w.pk)).get().en_inventario


class YaEnElInventario(PruebaWeb):
    def comprueba(self, w, esperado):
        """Casa con esas aplicaciones, y la consulta dice lo mismo."""
        self.assertEqual(casan(w), esperado)
        self.assertEqual(en_la_consulta(w), bool(esperado))

    def test_por_su_despliegue(self):
        # WIKI está desplegada en srv-web, en el 443
        self.comprueba(web(self.d.ip_vm, 443, 'https'), [('WIKI', 'su despliegue en «srv-web»')])
        self.comprueba(web(self.d.ip_vm, 8443, 'https'), [])
        # en otra máquina, el mismo puerto no es suyo
        self.comprueba(web(self.d.ip_pc, 443, 'https'), [])

    def test_por_su_puerto_abierto(self):
        w = web(self.d.ip_pc, 8080)
        PuertoAbierto.objects.filter(pk=w.puerto_id).update(aplicacion=self.d.portal)
        self.comprueba(w, [('PORTAL', 'su puerto abierto')])

    def test_por_la_url_a_su_ip(self):
        Aplicacion.objects.create(nombre='Panel', url='http://10.20.0.171:8080/inicio')
        self.comprueba(web(self.d.ip_pc, 8080), [('Panel', 'su URL de acceso')])
        self.comprueba(web(self.d.ip_pc, 8081), [])
        # sin puerto, el de siempre del esquema
        Aplicacion.objects.create(nombre='Otra', url='https://10.20.0.145')
        self.comprueba(web(self.d.ip_vm, 443, 'https'),
                       [('Otra', 'su URL de acceso'), ('WIKI', 'su despliegue en «srv-web»')])

    def test_por_los_nombres_de_su_maquina(self):
        d = self.d
        # el nombre DNS de su IP (corto) y la URL con el largo, en mayúsculas
        Aplicacion.objects.create(nombre='Intranet', url='HTTPS://OficinaPC042.example.org/')
        self.comprueba(web(d.ip_pc, 443, 'https'), [('Intranet', 'su URL de acceso')])
        # el nombre de la máquina (su IP no tiene nombre DNS), sin esquema y con su puerto
        Aplicacion.objects.create(nombre='Consola', url='srv-web.example.org:9090')
        self.comprueba(web(d.ip_vm, 9090), [('Consola', 'su URL de acceso')])
        # sin esquema ni puerto: el 80 o el 443
        Aplicacion.objects.create(nombre='Portada', url='oficinapc042')
        self.comprueba(web(d.ip_pc, 80), [('Portada', 'su URL de acceso')])
        # otro nombre no es el suyo (aunque empiece igual)
        Aplicacion.objects.create(nombre='Parecida', url='http://srv-web2.example.org:9091/')
        self.comprueba(web(d.ip_vm, 9091), [])

    def test_ip_sin_maquina_por_su_nombre(self):
        ip = self.d.ip_revisar
        ip.nombre_dns = 'impresora-03.example.org'
        ip.save()
        Aplicacion.objects.create(nombre='Cola de impresión', url='http://impresora-03/')
        self.comprueba(web(ip, 80), [('Cola de impresión', 'su URL de acceso')])
        self.comprueba(web(ip, 8080), [])

    def test_la_que_redirige_a_otro_puerto_de_su_ip(self):
        # pide http://10.20.0.145/ y acaba en https://10.20.0.145/: la web de WIKI, en el 443
        self.comprueba(web(self.d.ip_vm, 80, url='https://10.20.0.145/'), [('WIKI', 'su despliegue en «srv-web»')])

    def test_la_que_redirige_a_su_misma_maquina(self):
        """Adónde redirige (lo que el escáner no sigue) va a su máquina: también vale su puerto."""
        d = self.d
        # pide http://10.20.0.145/ y manda a https://srv-web.example.org/, el nombre de su máquina, donde está la
        # aplicación (y WIKI, desplegada en el 443): no hay nada que revisar
        Aplicacion.objects.create(nombre='Portal nuevo', url='https://srv-web.example.org/')
        las_dos = [('Portal nuevo', 'su URL de acceso'), ('WIKI', 'su despliegue en «srv-web»')]
        a_su_nombre = web(d.ip_vm, 80, redirige_a='https://srv-web.example.org/')
        self.comprueba(a_su_nombre, las_dos)
        self.assertNotIn(a_su_nombre, encontradas.por_revisar())
        # con el nombre corto, y a su IP (a un puerto que el escáner no ha seguido)
        al_corto = web(d.ip_vm, 81, redirige_a='https://srv-web/entrar')
        a_su_ip = web(d.ip_vm, 82, redirige_a='https://10.20.0.145/')
        self.comprueba(al_corto, las_dos)
        self.comprueba(a_su_ip, las_dos)
        # a otra máquina, a otra IP o a un nombre que solo empieza igual: no
        for puerto, redirige_a in ((83, 'https://oficinapc042.example.org/'), (84, 'https://10.20.0.171/'),
                                   (85, 'https://srv-web2.example.org/')):
            with self.subTest(redirige_a=redirige_a):
                self.comprueba(web(d.ip_vm, puerto, redirige_a=redirige_a), [])
        # una IP sin máquina, a su nombre DNS
        ip = d.ip_revisar
        ip.nombre_dns = 'impresora-03.example.org'
        ip.save()
        Aplicacion.objects.create(nombre='Cola de impresión', url='https://impresora-03/')
        a_la_impresora = web(ip, 80, redirige_a='https://impresora-03.example.org/cola')
        self.comprueba(a_la_impresora, [('Cola de impresión', 'su URL de acceso')])
        # todas de una vez: una consulta, con cualquier número de webs
        webs = list(WebEncontrada.objects.exclude(redirige_a='').select_related('puerto__ip'))
        with self.assertNumQueries(1):
            self.assertEqual(encontradas.a_su_maquina(webs), {w.pk: 443 for w in (a_su_nombre, al_corto, a_su_ip,
                                                                                    a_la_impresora)})

    def test_lo_que_no_es_una_web_no_casa(self):
        Aplicacion.objects.create(nombre='Ficheros', url='ftp://10.20.0.171:2121/')
        Aplicacion.objects.create(nombre='Cliente', url='Cliente instalado en cada PC')
        self.comprueba(web(self.d.ip_pc, 2121), [])
        self.assertEqual(encontradas.de_la_url('ftp://10.20.0.171:2121/'), ('', ()))
        self.assertEqual(encontradas.de_la_url('https://intranet.example.org:99999/'), ('', ()))
        self.assertEqual(encontradas.de_la_url('intranet.example.org'), ('intranet.example.org', (80, 443)))
        self.assertEqual(encontradas.de_la_url('http://[2001:db8::10]:8080/'), ('2001:db8::10', (8080,)))

    def test_mismo_nombre(self):
        for a, b, igual in (('srv-web', 'srv-web.example.org', True), ('srv-web.example.org', 'srv-web', True),
                            ('srv-web', 'srv-web', True), ('srv-web', 'srv-web2.example.org', False),
                            ('srv-web.example.org', 'srv-web.example.net', False)):
            with self.subTest(a=a, b=b):
                self.assertEqual(encontradas.mismo_nombre(a, b), igual)

    def test_la_situacion(self):
        d = self.d
        casos = {Situacion.POR_REVISAR: web(d.ip_pc, 8080), Situacion.EN_EL_INVENTARIO: web(d.ip_vm, 443, 'https'),
                 Situacion.SIN_WEB: web(d.ip_pc, 8443, esquema=''),
                 Situacion.DESCARTADA: web(d.ip_pc, 8081, estado=EstadoWeb.DESCARTADA),
                 # dada de alta, aunque ya case con algo del inventario
                 Situacion.DADA_DE_ALTA: web(d.ip_vm, 80, url='https://10.20.0.145/', estado=EstadoWeb.DADA_DE_ALTA)}
        for situacion, w in casos.items():
            with self.subTest(situacion=situacion):
                self.assertEqual(encontradas.situacion(w, bool(casan(w))), situacion)
                self.assertEqual(list(encontradas.filtra(WebEncontrada.objects.all(), [situacion])), [w])
                self.assertEqual(w.situacion_texto(), situacion.label)
        self.assertEqual(list(encontradas.por_revisar()), [casos[Situacion.POR_REVISAR]])


class Lista(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.por_revisar = web(d.ip_pc, 8080, titulo='Panel de impresión', servidor='http://servidor.example.org')
        cls.en_inventario = web(d.ip_vm, 443, 'https', titulo='Wiki', certificado=d.certificado)
        cls.sin_web = web(d.ip_pc, 8443, esquema='', error='No responde en 5 s')
        cls.descartada = web(d.ip_vm, 8081, codigo=404, estado=EstadoWeb.DESCARTADA)
        cls.dada_de_alta = web(d.ip_vm, 8082, codigo=500, estado=EstadoWeb.DADA_DE_ALTA, aplicacion=d.portal)
        cls.lista = url_de(WebEncontrada, 'lista')

    def filas(self, url):
        return set(self.abre(url).context['table'].data)

    def test_abre_las_por_revisar(self):
        r = self.abre(self.lista)
        self.assertEqual(set(r.context['table'].data), {self.por_revisar})
        self.assertContains(r, 'name="estado" value="por_revisar" checked><span>Por revisar</span>')
        self.assertEqual(r.context['url_exportar'], f'{self.lista}exportar/?estado=por_revisar&')
        self.assertEqual(r.context['menu_url_activa'], self.lista)
        self.assertNotContains(r, 'Añadir')
        self.assertIsNone(url_de(WebEncontrada, 'nuevo'))
        # sin ninguna por revisar, lo dice
        WebEncontrada.objects.filter(pk=self.por_revisar.pk).update(estado=EstadoWeb.DESCARTADA)
        self.assertContains(self.abre(self.lista), 'No hay ninguna app encontrada por revisar.')

    def test_filtro_estado(self):
        todas = {self.por_revisar, self.en_inventario, self.sin_web, self.descartada, self.dada_de_alta}
        for filtro, esperado in (('estado=en_el_inventario', {self.en_inventario}), ('estado=sin_web', {self.sin_web}),
                                 ('estado=descartada', {self.descartada}), ('estado=dada_de_alta', {self.dada_de_alta}),
                                 ('estado=por_revisar&estado=descartada', {self.por_revisar, self.descartada}),
                                 ('estado=', todas), ('q=', todas)):
            with self.subTest(filtro=filtro):
                self.assertEqual(self.filas(f'{self.lista}?{filtro}'), esperado)

    def test_los_demas_filtros(self):
        d = self.d
        for filtro, esperado in ((f'codigo=2xx', {self.por_revisar, self.en_inventario}),
                                 ('codigo=4xx&codigo=5xx', {self.descartada, self.dada_de_alta}),
                                 ('codigo=ninguno', {self.sin_web}),
                                 (f'maquina={d.vm.pk}', {self.en_inventario, self.descartada, self.dada_de_alta}),
                                 ('q=impresión', {self.por_revisar}), ('q=10.20.0.145', {self.en_inventario,
                                                                                         self.descartada,
                                                                                         self.dada_de_alta}),
                                 ('q=oficinapc042', {self.por_revisar, self.sin_web}),
                                 ('q=srv-web', {self.en_inventario, self.descartada, self.dada_de_alta}),
                                 # los de la tarjeta «Relacionado»
                                 (f'aplicacion={d.portal.pk}', {self.dada_de_alta}),
                                 (f'puerto={self.descartada.puerto_id}', {self.descartada}),
                                 (f'certificado={d.certificado.pk}', {self.en_inventario})):
            with self.subTest(filtro=filtro):
                self.assertEqual(self.filas(f'{self.lista}?{filtro}'), esperado)

    def test_las_columnas(self):
        html = self.abre(f'{self.lista}?estado=').content.decode()
        # la URL, a la web en otra pestaña que no sabe de dónde viene; la máquina y el puerto, a sus fichas
        self.assertIn('<a href="http://10.20.0.171:8080/" target="_blank" rel="noopener noreferrer">', html)
        self.assertIn(f'href="{self.d.pc.get_absolute_url()}"', html)
        self.assertIn(f'href="{self.por_revisar.puerto.get_absolute_url()}"', html)
        # la situación, con las aplicaciones con las que casa
        self.assertIn('Ya en el inventario</span> <a href="{}">WIKI</a>'.format(self.d.wiki.get_absolute_url()), html)
        self.assertIn('Dada de alta</span> <a href="{}">PORTAL</a>'.format(self.d.portal.get_absolute_url()), html)
        # el certificado, con su caducidad; sin título, lo dice
        self.assertIn(f'{self.d.certificado.caducidad:%d/%m/%Y}', html)
        self.assertIn('Sin título', html)
        # lo que dice la web no es un enlace, aunque lo parezca
        self.assertNotIn('href="http://servidor.example.org', html)

    def test_lo_leido_de_la_red_va_como_texto(self):
        malo = '<script>alert(1)</script>'
        WebEncontrada.objects.filter(pk=self.por_revisar.pk).update(
            titulo=malo, servidor=malo, url='javascript:alert(1)', redirige_a='javascript:alert(2)')
        for url in (self.lista, self.por_revisar.get_absolute_url()):
            with self.subTest(url=url):
                html = self.abre(url).content.decode()
                self.assertNotIn(malo, html)
                self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)
                self.assertNotIn('href="javascript:', html)

    def test_exportar(self):
        r = self.abre(f'{url_de(WebEncontrada, "exportar")}?estado=&formato=csv')
        filas = [f.split(';') for f in r.content.decode('utf-8-sig').splitlines()]
        columnas = {titulo.rstrip(' *'): n for n, titulo in enumerate(filas[0])}
        estados = {(f[columnas['IP']], f[columnas['Puerto']]): f[columnas['Estado']] for f in filas[1:]}
        self.assertEqual(estados, {('10.20.0.171', '8080'): 'Por revisar', ('10.20.0.145', '443'): 'Ya en el inventario',
                                   ('10.20.0.171', '8443'): 'Sin web', ('10.20.0.145', '8081'): 'Descartada',
                                   ('10.20.0.145', '8082'): 'Dada de alta'})
        # con el filtro que trae de la lista (la situación se calcula al filtrar y otra vez al exportar)
        r = self.abre(f'{url_de(WebEncontrada, "exportar")}?estado=por_revisar&estado=en_el_inventario&formato=csv')
        self.assertEqual(len(r.content.decode('utf-8-sig').splitlines()), 3)
        # «Lo que ves», con la situación y las aplicaciones
        r = self.abre(f'{self.lista}?estado=en_el_inventario&exportar=csv')
        self.assertIn('Ya en el inventario, WIKI', r.content.decode('utf-8-sig'))

    def test_relacionado_en_la_ficha_de_la_aplicacion(self):
        textos = {r['texto']: r for r in self.abre(self.d.portal.get_absolute_url()).context['relacionados']}
        relacionado = textos['Apps encontradas (dadas de alta como ella)']
        self.assertEqual(relacionado['n'], 1)
        self.assertEqual(self.filas(relacionado['url']), {self.dada_de_alta})


class Ficha(PruebaWeb):
    def test_dice_si_ya_esta_en_el_inventario(self):
        w = web(self.d.ip_vm, 443, 'https', titulo='Wiki')
        r = self.abre(w.get_absolute_url())
        self.assertEqual(r.context['situacion']['valor'], Situacion.EN_EL_INVENTARIO)
        self.assertContains(r, f'<a href="{self.d.wiki.get_absolute_url()}">WIKI</a> '
                               '<span class="text-secondary">(su despliegue en «srv-web»)</span>', html=False)
        # el estado ya sale arriba, con la situación
        self.assertNotIn('Estado', [c['etiqueta'] for c in r.context['campos']])

    def test_los_botones(self):
        w = web(self.d.ip_pc, 8080)
        alta, descartar = url_de(WebEncontrada, 'alta', w.pk), url_de(WebEncontrada, 'descartar', w.pk)
        r = self.abre(w.get_absolute_url())
        self.assertContains(r, f'href="{alta}"')
        self.assertContains(r, f'action="{descartar}"')
        self.assertNotContains(r, 'Volver a mostrar')
        # quien solo ve no tiene botones
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(w.get_absolute_url())
        self.assertNotContains(r, f'href="{alta}"')
        self.assertNotContains(r, f'action="{descartar}"')
        # una descartada se vuelve a mostrar (y se puede dar de alta); una dada de alta, nada
        self.client.force_login(self.admin)
        WebEncontrada.objects.filter(pk=w.pk).update(estado=EstadoWeb.DESCARTADA)
        r = self.abre(w.get_absolute_url())
        self.assertContains(r, 'Volver a mostrar')
        self.assertContains(r, f'href="{alta}"')
        WebEncontrada.objects.filter(pk=w.pk).update(estado=EstadoWeb.DADA_DE_ALTA, aplicacion=self.d.portal)
        r = self.abre(w.get_absolute_url())
        for texto in ('Volver a mostrar', f'href="{alta}"', f'action="{descartar}"'):
            self.assertNotContains(r, texto)
        self.assertContains(r, 'Dada de alta')
        # la que nunca ha respondido como web no se da de alta ni se descarta
        sin_web = web(self.d.ip_pc, 8443, esquema='')
        r = self.abre(sin_web.get_absolute_url())
        self.assertNotContains(r, 'Dar de alta como aplicación')
        self.assertNotContains(r, f'action="{url_de(WebEncontrada, "descartar", sin_web.pk)}"')


class Alta(PruebaWeb):
    def formulario(self, w):
        return self.abre(url_de(WebEncontrada, 'alta', w.pk)).context['form']

    def datos(self, w, **cambios):
        """Lo que manda el formulario tal como sale relleno, con esos cambios."""
        form = self.formulario(w)
        datos = {nombre: form[nombre].value() for nombre in form.fields}
        datos = {nombre: valor for nombre, valor in datos.items() if valor not in (None, '', [])}
        datos.update(cambios)
        return datos

    def test_lo_que_propone(self):
        w = web(self.d.ip_pc, 8080, titulo='Panel de impresión')
        form = self.formulario(w)
        self.assertIsInstance(form, AltaWebFormulario)
        # el nombre, el título; la URL, con el nombre DNS de la IP; su despliegue en la máquina de la IP
        self.assertEqual({k: form.initial[k] for k in ('nombre', 'url', 'entorno', 'funcion', 'puerto')},
                         {'nombre': 'Panel de impresión', 'url': 'http://oficinapc042:8080/', 'entorno': 'produccion',
                          'funcion': 'Frontal web', 'puerto': 8080})
        self.assertIn(('Su despliegue en OFICINAPC042', ['entorno', 'funcion', 'puerto']), form.GRUPOS)

    def test_sin_titulo_o_con_el_nombre_de_otra(self):
        sin_titulo = web(self.d.ip_pc, 8080)
        self.assertEqual(self.formulario(sin_titulo).initial['nombre'], 'oficinapc042:8080')
        # ya hay una que se llama así: con el host detrás
        repetida = web(self.d.ip_pc, 8081, titulo='wiki')
        self.assertEqual(self.formulario(repetida).initial['nombre'], 'wiki (oficinapc042:8081)')

    def test_la_url_y_el_puerto_de_adonde_va(self):
        def propone(w):
            form = self.formulario(w)
            return form.initial['url'], form.initial['puerto']
        # redirige a otro nombre de su misma máquina: esa URL, y su puerto
        w = web(self.d.ip_pc, 80, redirige_a='https://oficinapc042.example.org/inicio')
        self.assertEqual(propone(w), ('https://oficinapc042.example.org/inicio', 443))
        # a su IP, a un puerto que el escáner no ha seguido: esa, con el nombre DNS de la IP
        w = web(self.d.ip_pc, 82, redirige_a='https://10.20.0.171:8444/inicio')
        self.assertEqual(propone(w), ('https://oficinapc042:8444/inicio', 8444))
        # a otra máquina: la suya
        w = web(self.d.ip_pc, 81, redirige_a='https://sso.example.org/entrar')
        self.assertEqual(propone(w), ('http://oficinapc042:81/', 81))
        # de http a https en su misma IP: la URL y el puerto, los del final
        w = web(self.d.ip_vm, 80, url='https://10.20.0.145:8443/')
        form = self.formulario(w)
        self.assertEqual((form.initial['url'], form.initial['puerto']), ('https://10.20.0.145:8443/', 8443))

    def test_da_de_alta_con_su_despliegue(self):
        w = web(self.d.ip_pc, 8080, titulo='Panel de impresión')
        r = self.client.post(url_de(WebEncontrada, 'alta', w.pk), self.datos(w, funcion='Panel'), follow=True)
        aplicacion = Aplicacion.objects.get(nombre='Panel de impresión')
        self.assertRedirects(r, aplicacion.get_absolute_url())
        self.assertContains(r, 'con su despliegue en «OFICINAPC042» (puerto 8080)')
        self.assertEqual(aplicacion.url, 'http://oficinapc042:8080/')
        despliegue = Despliegue.objects.get(aplicacion=aplicacion)
        self.assertEqual((despliegue.maquina, despliegue.entorno, despliegue.funcion, despliegue.puerto),
                         (self.d.pc, 'produccion', 'Panel', 8080))
        w.refresh_from_db()
        self.assertEqual((w.estado, w.aplicacion, w.despliegue, w.revisada_por), (EstadoWeb.DADA_DE_ALTA, aplicacion,
                                                                                  despliegue, self.admin))
        self.assertIsNotNone(w.revisada)
        # el historial dice de dónde salió
        motivo = 'Dada de alta desde «Apps encontradas» (10.20.0.171:8080)'
        for modelo, pk in ((Aplicacion, aplicacion.pk), (Despliegue, despliegue.pk), (WebEncontrada, w.pk)):
            evento = modelo_eventos(modelo).objects.filter(pgh_obj_id=pk).select_related('pgh_context').latest('pgh_id')
            self.assertEqual(evento.pgh_context.metadata.get('motivo'), motivo, modelo)
        # ya no está por revisar, y lo dice
        self.assertNotIn(w, set(self.abre(url_de(WebEncontrada, 'lista')).context['table'].data))
        self.assertContains(self.abre(w.get_absolute_url()), 'Dada de alta')

    def test_sin_maquina_solo_la_aplicacion(self):
        w = web(self.d.ip_revisar, 8080, titulo='Panel suelto')
        form = self.formulario(w)
        self.assertNotIn('puerto', form.fields)
        r = self.client.post(url_de(WebEncontrada, 'alta', w.pk), self.datos(w), follow=True)
        aplicacion = Aplicacion.objects.get(nombre='Panel suelto')
        self.assertContains(r, 'sin despliegue')
        self.assertFalse(aplicacion.despliegues.exists())
        w.refresh_from_db()
        self.assertEqual((w.estado, w.aplicacion, w.despliegue), (EstadoWeb.DADA_DE_ALTA, aplicacion, None))

    def test_un_nombre_que_ya_existe_no(self):
        w = web(self.d.ip_pc, 8080)
        antes = Aplicacion.objects.count()
        r = self.client.post(url_de(WebEncontrada, 'alta', w.pk), self.datos(w, nombre='wiki'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Ya hay una aplicación con ese nombre')
        self.assertEqual(Aplicacion.objects.count(), antes)
        w.refresh_from_db()
        self.assertEqual(w.estado, EstadoWeb.NUEVA)

    def test_si_otra_se_lleva_el_nombre_a_la_vez(self):
        w = web(self.d.ip_pc, 8080, titulo='Panel')
        datos = self.datos(w)
        with mock.patch.object(AltaWebFormulario, 'save', side_effect=IntegrityError):
            r = self.client.post(url_de(WebEncontrada, 'alta', w.pk), datos)
        self.assertContains(r, 'Ya hay una aplicación con ese nombre (aunque cambien las mayúsculas).')
        w.refresh_from_db()
        self.assertEqual(w.estado, EstadoWeb.NUEVA)

    def test_todo_o_nada(self):
        w = web(self.d.ip_pc, 8080, titulo='Panel')
        datos = self.datos(w)
        cliente = Client(raise_request_exception=False)
        cliente.force_login(self.admin)
        with mock.patch.object(encontradas, '_marca', side_effect=RuntimeError('falla')):
            self.assertEqual(cliente.post(url_de(WebEncontrada, 'alta', w.pk), datos).status_code, 500)
        self.assertFalse(Aplicacion.objects.filter(nombre='Panel').exists())
        self.assertFalse(Despliegue.objects.filter(maquina=self.d.pc).exists())

    def test_la_que_no_se_da_de_alta(self):
        dada = web(self.d.ip_pc, 8080, estado=EstadoWeb.DADA_DE_ALTA, aplicacion=self.d.portal)
        sin_web = web(self.d.ip_pc, 8443, esquema='')
        for w, texto in ((dada, 'ya está dada de alta'), (sin_web, 'nunca ha respondido como web')):
            with self.subTest(texto=texto):
                url = url_de(WebEncontrada, 'alta', w.pk)
                for r in (self.client.get(url, follow=True), self.client.post(url, {'nombre': 'Otra'}, follow=True)):
                    self.assertRedirects(r, w.get_absolute_url())
                    self.assertContains(r, texto)
        self.assertFalse(Aplicacion.objects.filter(nombre='Otra').exists())

    def test_una_descartada_tambien(self):
        w = web(self.d.ip_pc, 8080, titulo='Panel', estado=EstadoWeb.DESCARTADA)
        self.client.post(url_de(WebEncontrada, 'alta', w.pk), self.datos(w))
        w.refresh_from_db()
        self.assertEqual((w.estado, w.aplicacion.nombre), (EstadoWeb.DADA_DE_ALTA, 'Panel'))


class Revision(PruebaWeb):
    def test_descartar_y_volver_a_mostrar(self):
        w = web(self.d.ip_pc, 8080, titulo='Panel')
        lista = url_de(WebEncontrada, 'lista')
        r = self.client.post(url_de(WebEncontrada, 'descartar', w.pk), follow=True)
        self.assertRedirects(r, w.get_absolute_url())
        self.assertContains(r, '«Panel» descartada.')
        w.refresh_from_db()
        self.assertEqual((w.estado, w.revisada_por), (EstadoWeb.DESCARTADA, self.admin))
        self.assertNotIn(w, set(self.abre(lista).context['table'].data))
        self.assertIn(w, set(self.abre(f'{lista}?estado=descartada').context['table'].data))
        evento = modelo_eventos(WebEncontrada).objects.filter(pgh_obj_id=w.pk).select_related('pgh_context').latest(
            'pgh_id')
        self.assertEqual(evento.pgh_context.metadata.get('motivo'), 'Descartada en «Apps encontradas»')
        # descartarla otra vez no hace nada
        r = self.client.post(url_de(WebEncontrada, 'descartar', w.pk), follow=True)
        self.assertContains(r, 'solo se descarta una nueva')
        # vuelve, sin su revisión
        r = self.client.post(url_de(WebEncontrada, 'mostrar', w.pk), follow=True)
        self.assertContains(r, '«Panel» vuelve a la lista.')
        w.refresh_from_db()
        self.assertEqual((w.estado, w.revisada_por, w.revisada), (EstadoWeb.NUEVA, None, None))
        self.assertIn(w, set(self.abre(lista).context['table'].data))
        r = self.client.post(url_de(WebEncontrada, 'mostrar', w.pk), follow=True)
        self.assertContains(r, 'no está descartada')

    def test_una_sin_web_no_se_descarta(self):
        # nunca ha respondido como web: no hay nada que revisar (ni sale en la lista por revisar ni en la tarjeta de
        # su máquina; descartada, saldría)
        sin_web = web(self.d.ip_vm, 8443, esquema='')
        r = self.client.post(url_de(WebEncontrada, 'descartar', sin_web.pk), follow=True)
        self.assertRedirects(r, sin_web.get_absolute_url())
        self.assertContains(r, '«10.20.0.145:8443» nunca ha respondido como web: no hay nada que descartar.')
        sin_web.refresh_from_db()
        self.assertEqual((sin_web.estado, sin_web.revisada_por, sin_web.revisada), (EstadoWeb.NUEVA, None, None))
        self.assertFalse(encontradas.se_descarta(sin_web))

    def test_solo_por_post_y_con_el_token(self):
        w = web(self.d.ip_pc, 8080)
        for accion in ('descartar', 'mostrar'):
            self.assertEqual(self.client.get(url_de(WebEncontrada, accion, w.pk)).status_code, 405)
        con_token = Client(enforce_csrf_checks=True)
        con_token.force_login(self.admin)
        self.assertEqual(con_token.post(url_de(WebEncontrada, 'descartar', w.pk)).status_code, 403)
        self.assertEqual(con_token.post(url_de(WebEncontrada, 'alta', w.pk), {'nombre': 'Panel'}).status_code, 403)
        w.refresh_from_db()
        self.assertEqual(w.estado, EstadoWeb.NUEVA)
        self.assertFalse(Aplicacion.objects.filter(nombre='Panel').exists())

    def test_permisos(self):
        w = web(self.d.ip_pc, 8080, titulo='Panel')
        alta, descartar = url_de(WebEncontrada, 'alta', w.pk), url_de(WebEncontrada, 'descartar', w.pk)
        # sin entrar, a entrar
        self.client.logout()
        for r in (self.client.get(alta), self.client.post(descartar)):
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r['Location'].startswith(reverse('login')))

        def cuenta(*codenames):
            usuario = get_user_model().objects.create_user('_'.join(codenames) or 'sin_permisos', '', None)
            usuario.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
            self.client.force_login(usuario)

        # solo ver: nada
        cuenta('view_webencontrada')
        self.assertEqual(self.client.get(w.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(alta).status_code, 403)
        self.assertEqual(self.client.post(descartar).status_code, 403)
        # revisar sin poder crear aplicaciones: descarta, pero no da de alta (ni sale el botón)
        cuenta('view_webencontrada', 'change_webencontrada')
        self.assertNotContains(self.abre(w.get_absolute_url()), 'Dar de alta como aplicación')
        self.assertEqual(self.client.get(alta).status_code, 403)
        self.assertEqual(self.client.post(descartar).status_code, 302)
        WebEncontrada.objects.filter(pk=w.pk).update(estado=EstadoWeb.NUEVA)
        # con los de crear la aplicación y su despliegue, también da de alta
        cuenta('view_webencontrada', 'change_webencontrada', 'add_aplicacion', 'add_despliegue')
        self.assertEqual(self.client.get(alta).status_code, 200)
        # «Uso diario» revisa y da de alta, sin borrarlas
        diario = self.usuario_con_grupo('Uso diario')
        self.assertTrue(all(diario.has_perm(p) for p in (encontradas.PERMISO_REVISAR, *encontradas.PERMISOS_ALTA)))
        self.assertFalse(diario.has_perm('descubrimiento.delete_webencontrada'))
        self.assertFalse(diario.has_perm('descubrimiento.add_webencontrada'))


class AlBorrarLaAplicacion(PruebaWeb):
    def test_la_web_vuelve_a_estar_por_revisar(self):
        w = web(self.d.ip_pc, 8080, titulo='Panel')
        form = AltaWebFormulario({'nombre': 'Panel', 'estado': 'produccion', 'alojamiento': 'propia',
                                  'entorno': 'produccion', 'funcion': 'Frontal web', 'puerto': 8080}, maquina=self.d.pc)
        self.assertTrue(form.is_valid(), form.errors)
        aplicacion, despliegue = encontradas.da_de_alta(w, form, self.admin)
        aplicacion.delete()
        w.refresh_from_db()
        self.assertEqual((w.estado, w.aplicacion, w.despliegue, w.revisada_por), (EstadoWeb.NUEVA, None, None,
                                                                                  self.admin))
        self.assertIn(w, set(self.abre(url_de(WebEncontrada, 'lista')).context['table'].data))
        self.assertContains(self.abre(w.get_absolute_url()), 'como una aplicación que luego se borró')


class Limpieza(PruebaWeb):
    def test_las_que_ya_no_se_ven(self):
        ahora = timezone.now()

        def vista_hace(puerto, estado, dias):
            return web(self.d.ip_pc, puerto, estado=estado, ultima_vez=ahora - timedelta(days=dias))
        se_van = [vista_hace(8001, EstadoWeb.NUEVA, 31), vista_hace(8002, EstadoWeb.DESCARTADA, 181)]
        se_quedan = [vista_hace(8003, EstadoWeb.NUEVA, 29), vista_hace(8004, EstadoWeb.DESCARTADA, 179),
                     vista_hace(8005, EstadoWeb.DADA_DE_ALTA, 1000)]
        self.assertEqual(apps_encontradas_que_no_se_ven(ahora), 2)
        self.assertEqual(set(WebEncontrada.objects.all()), set(se_quedan))
        self.assertFalse(WebEncontrada.objects.filter(pk__in=[w.pk for w in se_van]).exists())
        # su puerto abierto se queda (es del escaneo de puertos)
        self.assertEqual(PuertoAbierto.objects.filter(puerto__in=(8001, 8002)).count(), 2)
        self.assertEqual(apps_encontradas_que_no_se_ven(ahora), 0)


class TarjetaDeLaMaquina(PruebaWeb):
    def tarjeta(self, maquina):
        tarjetas = self.abre(maquina.get_absolute_url()).context['tarjetas']
        return next((t for t in tarjetas if t['plantilla'] == 'descubrimiento/inc/maquina_webs.html'), None)

    def test_sus_webs_con_su_situacion(self):
        d = self.d
        self.assertIsNone(self.tarjeta(d.vm))                   # sin ninguna, no sale
        en_inventario = web(d.ip_vm, 443, 'https', titulo='Wiki')
        por_revisar = web(d.ip_vm, 8080, titulo='Consola <b>')
        web(d.ip_vm, 8443, esquema='')                         # nunca respondió: no cuenta
        web(d.ip_pc, 8081)                                     # de otra máquina
        t = self.tarjeta(d.vm)
        self.assertEqual(t['n'], 2)
        self.assertEqual([(f['o'], f['situacion']) for f in t['filas']],
                         [(en_inventario, 'Ya en el inventario'), (por_revisar, 'Por revisar')])
        self.assertEqual(set(self.abre(t['url']).context['table'].data), {en_inventario, por_revisar})
        html = self.abre(d.vm.get_absolute_url()).content.decode()
        self.assertIn('Consola &lt;b&gt;', html)
        # a quien no puede ver las apps encontradas, no le sale
        usuario = get_user_model().objects.create_user('solo_maquinas', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_maquina'))
        self.client.force_login(usuario)
        self.assertIsNone(self.tarjeta(d.vm))

    def test_cuenta_las_mismas_que_salen_en_la_lista(self):
        """«Ver las N» abre una lista con esas N filas: cuenta con la misma condición, todas menos las «Sin web» (las
        nuevas que nunca han respondido como web)."""
        d = self.d
        por_revisar = web(d.ip_vm, 8080)
        descartada = web(d.ip_vm, 8443, esquema='', estado=EstadoWeb.DESCARTADA)
        web(d.ip_vm, 8444, esquema='')                         # sin web: ni sale ni cuenta
        t = self.tarjeta(d.vm)
        self.assertEqual(t['n'], 2)
        self.assertEqual({f['o'] for f in t['filas']}, {por_revisar, descartada})
        self.assertEqual(set(self.abre(t['url']).context['table'].data), {por_revisar, descartada})


class Rendimiento(ConsultasFijas):
    def test_las_consultas_no_crecen(self):
        d = self.d

        def crea(desde, hasta):
            for i in range(desde, hasta):
                # una por revisar, una que va a la URL de una aplicación (por la IP y por el nombre), una de un
                # despliegue, una descartada y una que manda a un nombre de su máquina, el de la URL de una aplicación
                # (en los primeros puertos: sale en la tarjeta de su máquina)
                web(d.ip_pc, 9000 + i, titulo=f'Panel {i}')
                Aplicacion.objects.create(nombre=f'Adonde {i}', url=f'https://srv-web.example.org:{8800 + i}/')
                web(d.ip_vm, 8000 + i, redirige_a=f'https://srv-web.example.org:{8800 + i}/')
                Aplicacion.objects.create(nombre=f'App {i}', url=f'http://10.20.0.145:{9100 + i}/')
                de_la_ip = web(d.ip_vm, 9100 + i)
                # y en ese puerto, dos leídas por su nombre: una va a la URL de una aplicación desplegada en su
                # máquina, la otra por revisar
                sitio = Aplicacion.objects.create(nombre=f'Sitio {i}', url=f'http://sitio{i}.example.org:{9100 + i}/')
                Despliegue.objects.create(aplicacion=sitio, maquina=d.vm)
                for nombre_ in (f'sitio{i}.example.org', f'otro{i}.example.org'):
                    WebEncontrada.objects.create(puerto=de_la_ip.puerto, host=nombre_, esquema='http', codigo=200,
                                                 url=f'http://{nombre_}:{9100 + i}/')
                Aplicacion.objects.create(nombre=f'Por nombre {i}', url=f'https://oficinapc042.example.org:{9200 + i}/')
                web(d.ip_pc, 9200 + i, 'https')
                Despliegue.objects.create(aplicacion=d.portal, maquina=d.vm, puerto=9300 + i, funcion=f'Parte {i}')
                web(d.ip_vm, 9300 + i, certificado=d.certificado)
                web(d.ip_pc, 9400 + i, estado=EstadoWeb.DESCARTADA)
        lista = url_de(WebEncontrada, 'lista')
        self.no_crecen([lista, f'{lista}?estado=', f'{lista}?estado=en_el_inventario&q=10.20',
                        f'{lista}?estado=&exportar=csv', f'{url_de(WebEncontrada, "exportar")}?estado=&formato=csv',
                        d.vm.get_absolute_url()], crea)
        self.assertEqual(encontradas.por_revisar().count(), 4 * self.N)       # 2 por vuelta de crea, en 2 vueltas
