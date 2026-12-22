"""
Las apps encontradas leídas por un nombre (WebEncontrada.host: un servidor con varias webs en la misma IP) en la
aplicación: si ya están en el inventario (solo por la URL de acceso que va a su nombre, y solo si el inventario pone la
aplicación en su máquina: desplegada en ella o con uno de sus nombres; el despliegue y el puerto abierto no dicen cuál
de las webs del puerto es), y si no, por qué (le falta su despliegue: la de un proxy inverso, una copia en otra
máquina), la de la IP de su puerto (no es una de esas: tampoco después de dar una de alta; salvo la del nombre al que
manda), en la lista (el buscador, la columna «Nombre», la exportación), su ficha, el alta (la URL con su nombre),
descartarla y volver a mostrarla (sin tocar las demás del puerto), la tarjeta de la máquina, la limpieza y la migración
(las de antes, las de la IP). Lo que lee el escáner, en escaner/tests_webs_nombres.py.

IPs y nombres de los datos de las pruebas (10.20.x, example.org).
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion, Despliegue
from maquinas.pruebas import DesdeLaMigracion
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.models import PreferenciaLista
from nucleo.pruebas import PruebaWeb, inet
from red.models import PuertoAbierto

from . import encontradas
from .limpiezas import apps_encontradas_que_no_se_ven
from .models import EstadoWeb, WebEncontrada
from .tablas import WebEncontradaTabla
from .tests_encontradas import casan, en_la_consulta, web


def por_nombre(de_la_ip, host, url=None, **campos):
    """La leída por ese nombre en el mismo puerto que esa (la de la IP), como la apunta el escáner."""
    esquema = campos.pop('esquema', de_la_ip.esquema or 'http')
    return WebEncontrada.objects.create(puerto=de_la_ip.puerto, host=host, esquema=esquema,
                                        codigo=campos.pop('codigo', 200),
                                        url=f'{esquema}://{host}/' if url is None else url, **campos)


class YaEnElInventario(PruebaWeb):
    """En srv-web (10.20.0.145) está desplegada WIKI en el 443, y su URL es https://wiki.example.org."""

    def comprueba(self, w, esperado):
        self.assertEqual(casan(w), esperado)
        self.assertEqual(en_la_consulta(w), bool(esperado))

    def test_solo_por_la_url_a_su_nombre(self):
        d = self.d
        de_la_ip = web(d.ip_vm, 443, 'https', titulo='Inicio')
        # sola en su puerto, la de la IP, como siempre (por el despliegue de WIKI en su máquina y su puerto)
        self.comprueba(de_la_ip, [('WIKI', 'su despliegue en «srv-web»')])
        wiki = por_nombre(de_la_ip, 'wiki.example.org', titulo='Wiki')
        intranet = por_nombre(de_la_ip, 'intranet.example.org', titulo='Intranet')
        # la de wiki.example.org, por su URL; la de intranet, no: el despliegue no dice cuál de las tres es
        self.comprueba(wiki, [('WIKI', 'su URL de acceso')])
        self.comprueba(intranet, [])
        # y la de la IP ya no: WIKI es la que se lee por su nombre, otra web del puerto que la de la IP
        self.comprueba(de_la_ip, [])
        self.assertEqual(set(encontradas.por_revisar()), {de_la_ip, intranet})
        # una aplicación con la URL de intranet, sin desplegar en ninguna máquina: aún no (falta su despliegue)
        aplicacion = Aplicacion.objects.create(nombre='Intranet', url='https://Intranet.Example.org/inicio')
        self.comprueba(intranet, [])
        self.assertEqual(encontradas.sin_desplegar(intranet), [aplicacion])
        # desplegada en su máquina (en cualquier puerto), ya está
        Despliegue.objects.create(aplicacion=aplicacion, maquina=d.vm)
        self.comprueba(intranet, [('Intranet', 'su URL de acceso')])
        self.assertEqual(encontradas.sin_desplegar(intranet), [])
        self.comprueba(de_la_ip, [])
        # a otro puerto, no
        Aplicacion.objects.create(nombre='Otra', url='https://otra.example.org:8443/')
        self.comprueba(por_nombre(de_la_ip, 'otra.example.org'), [])

    def test_el_puerto_abierto_no_dice_cual_es(self):
        de_la_ip = web(self.d.ip_pc, 8080)
        PuertoAbierto.objects.filter(pk=de_la_ip.puerto_id).update(aplicacion=self.d.portal)
        self.comprueba(de_la_ip, [('PORTAL', 'su puerto abierto')])
        self.comprueba(por_nombre(de_la_ip, 'panel.example.org', url='http://panel.example.org:8080/'), [])

    def test_el_nombre_corto_por_el_largo_solo_si_es_de_su_maquina(self):
        """Un nombre corto vale por el largo (y al revés) solo si la aplicación es de su máquina (desplegada en ella, o
        el de la URL es uno de sus nombres): el de la web puede venir del certificado, y «tienda» no dice de qué dominio
        es."""
        d = self.d
        de_la_ip = web(d.ip_pc, 80)
        tienda = Aplicacion.objects.create(nombre='Tienda', url='http://tienda/')
        Despliegue.objects.create(aplicacion=tienda, maquina=d.vm)                  # en otra máquina
        foro = Aplicacion.objects.create(nombre='Foro', url='http://foro.example.org/')
        Despliegue.objects.create(aplicacion=foro, maquina=d.pc, puerto=80)
        Aplicacion.objects.create(nombre='Portada', url='http://oficinapc042/')       # el nombre DNS de su IP
        self.comprueba(por_nombre(de_la_ip, 'tienda.example.org'), [])
        self.comprueba(por_nombre(de_la_ip, 'tienda.otra.example.com'), [])
        self.comprueba(por_nombre(de_la_ip, 'foro'), [('Foro', 'su URL de acceso')])
        self.comprueba(por_nombre(de_la_ip, 'foro.example.org'), [('Foro', 'su URL de acceso')])
        self.comprueba(por_nombre(de_la_ip, 'oficinapc042.example.org'), [('Portada', 'su URL de acceso')])
        # en otra máquina, el nombre de esta no vale
        self.comprueba(por_nombre(web(d.ip_vm, 80), 'oficinapc042.example.org'), [])
        # uno que solo empieza igual, no
        self.comprueba(por_nombre(de_la_ip, 'tienda2.example.org'), [])

    def test_la_aplicacion_de_otra_maquina_no_vale(self):
        """El nombre de una web puede venir del certificado, que lo ha escrito cualquiera: la que se lee con el nombre
        de WIKI (desplegada en srv-web) en otra máquina no es WIKI (una copia, otra web), y queda por revisar."""
        d = self.d
        en_su_maquina = por_nombre(web(d.ip_vm, 443, 'https'), 'wiki.example.org')
        en_otra = por_nombre(web(d.ip_pc, 443, 'https'), 'wiki.example.org')
        self.comprueba(en_su_maquina, [('WIKI', 'su URL de acceso')])
        self.comprueba(en_otra, [])
        self.assertIn(en_otra, encontradas.por_revisar())
        self.assertEqual([a.nombre for a in encontradas.sin_desplegar(en_otra)], ['WIKI'])
        # tampoco si es el nombre de otra máquina (aunque la aplicación no esté desplegada en ninguna)
        Aplicacion.objects.create(nombre='Panel', url='https://srv-web.example.org/')
        self.comprueba(por_nombre(en_otra, 'srv-web.example.org'), [])
        self.comprueba(por_nombre(en_su_maquina, 'srv-web.example.org'), [('Panel', 'su URL de acceso')])

    def test_la_de_ninguna_maquina_no_vale_en_cualquiera(self):
        """Una aplicación con URL pero sin despliegue, y cuyo nombre no tiene ninguna máquina: la que se lee con ese
        nombre en una IP cualquiera no es esa aplicación (puede ser una copia), y queda por revisar con el aviso de que
        le falta su despliegue. Ni en una IP sin máquina."""
        d = self.d
        nominas = Aplicacion.objects.create(nombre='Nóminas', url='https://nominas.example.org/')
        en_un_pc = por_nombre(web(d.ip_pc, 443, 'https'), 'nominas.example.org', titulo='Nóminas')
        sin_maquina = por_nombre(web(d.ip_revisar, 443, 'https'), 'nominas.example.org', titulo='Nóminas')
        for w in (en_un_pc, sin_maquina):
            self.comprueba(w, [])
            self.assertIn(w, encontradas.por_revisar())
            self.assertEqual(encontradas.sin_desplegar(w), [nominas])
        # el aviso, en la ficha y en el alta
        r = self.abre(en_un_pc.get_absolute_url())
        self.assertContains(r, 'no está desplegada en «OFICINAPC042»')
        self.assertContains(r, 'añade su despliegue en esta')
        self.assertContains(self.abre(url_de(WebEncontrada, 'alta', en_un_pc.pk)), 'no está desplegada en')
        self.assertContains(self.abre(sin_maquina.get_absolute_url()), 'no es de ninguna máquina')
        self.assertNotContains(self.abre(web(d.ip_vm, 8080).get_absolute_url()), 'no está desplegada en')

    def test_la_de_un_proxy_inverso_con_su_despliegue_en_el_proxy(self):
        """La aplicación A, desplegada en el servidor que hay detrás (srv-web, 8080), y servida por el proxy inverso
        (OFICINAPC042) con el nombre de su URL: la leída por ese nombre en el proxy no casa (no está desplegada en él)
        hasta que se añade su despliegue en el proxy; la leída por ese nombre en otra máquina, nunca."""
        d = self.d
        a = Aplicacion.objects.create(nombre='A', url='https://a.example.org/')
        Despliegue.objects.create(aplicacion=a, maquina=d.vm, puerto=8080)
        en_el_proxy = por_nombre(web(d.ip_pc, 443, 'https'), 'a.example.org', titulo='A')
        self.comprueba(en_el_proxy, [])
        self.assertEqual(encontradas.sin_desplegar(en_el_proxy), [a])
        self.assertContains(self.abre(en_el_proxy.get_absolute_url()), 'como un proxy inverso')
        Despliegue.objects.create(aplicacion=a, maquina=d.pc, puerto=443)
        self.comprueba(en_el_proxy, [('A', 'su URL de acceso')])
        self.assertEqual(encontradas.sin_desplegar(en_el_proxy), [])
        self.assertNotIn(en_el_proxy, encontradas.por_revisar())
        # el mismo nombre en una tercera IP sin la aplicación: por revisar
        otra = por_nombre(web(d.ip_revisar, 443, 'https'), 'a.example.org')
        self.comprueba(otra, [])

    def test_la_de_la_ip_que_redirige_al_nombre_de_su_aplicacion(self):
        """La de la IP que solo redirige al nombre de la URL de acceso de su aplicación (WIKI, desplegada en srv-web en
        el 443), con la leída por ese nombre en el mismo puerto: ya está en el inventario, por el despliegue sola y por
        la del nombre al que redirige con ella."""
        d = self.d
        de_la_ip = web(d.ip_vm, 443, 'https', codigo=301, redirige_a='https://wiki.example.org/')
        self.comprueba(de_la_ip, [('WIKI', 'su despliegue en «srv-web»')])
        wiki = por_nombre(de_la_ip, 'wiki.example.org', titulo='Wiki')
        self.comprueba(wiki, [('WIKI', 'su URL de acceso')])
        self.comprueba(de_la_ip, [('WIKI', 'su despliegue en «srv-web»')])
        self.assertEqual(set(encontradas.por_revisar()), set())
        # si acaba en ese nombre (la redirección se ha seguido), igual
        WebEncontrada.objects.filter(pk=de_la_ip.pk).update(codigo=200, redirige_a='', url='https://wiki.example.org/')
        self.comprueba(de_la_ip, [('WIKI', 'su despliegue en «srv-web»')])
        # las demás leídas por un nombre del puerto siguen siendo otras webs: la de la IP no casa con sus aplicaciones
        intranet = Aplicacion.objects.create(nombre='Intranet', url='https://intranet.example.org/')
        Despliegue.objects.create(aplicacion=intranet, maquina=d.vm, puerto=443)
        por_nombre(de_la_ip, 'intranet.example.org', titulo='Intranet')
        self.comprueba(de_la_ip, [('WIKI', 'su despliegue en «srv-web»')])
        # y a un nombre que no se ha leído en ese puerto, como antes: no hereda nada
        WebEncontrada.objects.filter(pk=de_la_ip.pk).update(codigo=301, url='https://10.20.0.145/',
                                                            redirige_a='https://otra.example.org/')
        self.comprueba(de_la_ip, [])

    def test_hereda_las_de_la_del_nombre_al_que_redirige(self):
        """Si la de la IP redirige al nombre de una leída por un nombre de su puerto que casa por su URL (no por un
        despliegue en ese puerto), casa con esas («redirige a su URL de acceso»)."""
        d = self.d
        portal = Aplicacion.objects.create(nombre='Portal web', url='https://portal.example.org/')
        Despliegue.objects.create(aplicacion=portal, maquina=d.pc)          # sin puerto
        de_la_ip = web(d.ip_pc, 443, 'https', codigo=302, redirige_a='https://portal.example.org/entrar')
        self.comprueba(de_la_ip, [])
        por_nombre(de_la_ip, 'portal.example.org', titulo='Portal')
        self.comprueba(de_la_ip, [('Portal web', 'redirige a su URL de acceso')])

    def test_dar_de_alta_una_por_su_nombre_no_saca_de_revisar_la_de_la_ip(self):
        """Dar de alta la leída por un nombre crea su despliegue en la máquina y ese puerto: la de la IP (la web por
        defecto del servidor, otra) sigue por revisar."""
        d = self.d
        de_la_ip = web(d.ip_pc, 8443, 'https', titulo='Por defecto')
        b = por_nombre(de_la_ip, 'b.example.org', url='https://b.example.org:8443/', titulo='B')
        self.assertEqual(set(encontradas.por_revisar()), {de_la_ip, b})
        url = url_de(WebEncontrada, 'alta', b.pk)
        form = self.abre(url).context['form']
        datos = {k: v for k, v in ((n, form[n].value()) for n in form.fields) if v not in (None, '', [])}
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        self.assertTrue(Despliegue.objects.filter(aplicacion__nombre='B', maquina=d.pc, puerto=8443).exists())
        self.comprueba(de_la_ip, [])
        self.assertEqual(set(encontradas.por_revisar()), {de_la_ip})
        # y tampoco la que casa por su URL con una de esas (aunque vaya al nombre de su máquina)
        de_la_ip_443 = web(d.ip_pc, 443, 'https', titulo='Por defecto')
        Aplicacion.objects.create(nombre='Intranet', url='https://oficinapc042.example.org/')
        self.comprueba(de_la_ip_443, [('Intranet', 'su URL de acceso')])
        propia = por_nombre(de_la_ip_443, 'oficinapc042.example.org', titulo='Intranet')
        self.comprueba(propia, [('Intranet', 'su URL de acceso')])
        self.comprueba(de_la_ip_443, [])

    def test_la_que_redirige_a_su_nombre_en_otro_puerto(self):
        """Adónde redirige (lo que el escáner no ha seguido) a su mismo nombre en otro puerto: también vale ese."""
        de_la_ip = web(self.d.ip_pc, 80)
        portal = Aplicacion.objects.create(nombre='Portal externo', url='https://portal.example.org/')
        Despliegue.objects.create(aplicacion=portal, maquina=self.d.pc, puerto=443)
        w = por_nombre(de_la_ip, 'portal.example.org', codigo=301, redirige_a='https://portal.example.org/')
        self.comprueba(w, [('Portal externo', 'su URL de acceso')])
        self.assertEqual(encontradas.a_su_maquina([w]), {w.pk: 443})
        # la de la IP que manda a ese nombre, con la leída por él en su puerto: es la de esa, y casa con lo suyo
        WebEncontrada.objects.filter(pk=de_la_ip.pk).update(redirige_a='https://portal.example.org/')
        self.comprueba(de_la_ip, [('Portal externo', 'redirige a su URL de acceso')])
        # sin ella (no es un nombre de su máquina: no se sabe si es de esta IP), no
        w.delete()
        self.comprueba(de_la_ip, [])

    def test_la_consulta_y_python_dicen_lo_mismo_de_todas_a_la_vez(self):
        d = self.d
        de_la_ip = web(d.ip_vm, 443, 'https')
        filas = [de_la_ip, por_nombre(de_la_ip, 'wiki.example.org'), por_nombre(de_la_ip, 'intranet.example.org'),
                 por_nombre(de_la_ip, 'wiki', titulo='Corto')]
        otra = web(d.ip_vm, 8443, 'https')          # sola en su puerto: por la consulta
        Aplicacion.objects.create(nombre='Otra', url='https://10.20.0.145:8443/')
        filas.append(otra)
        consulta = {w.pk: w.en_inventario for w in encontradas.con_situacion(WebEncontrada.objects.all())}
        python = encontradas.en_el_inventario(WebEncontrada.objects.select_related('puerto__ip__maquina'))
        self.assertEqual(consulta, {w.pk: bool(python[w.pk]) for w in filas})
        # la de la IP, no (WIKI es la de wiki.example.org); el nombre corto, sí (WIKI está desplegada en su máquina)
        self.assertEqual(consulta, {filas[0].pk: False, filas[1].pk: True, filas[2].pk: False, filas[3].pk: True,
                                    otra.pk: True})


class EnLaAplicacion(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.de_la_ip = web(d.ip_vm, 443, 'https', titulo='Inicio')
        cls.intranet = por_nombre(cls.de_la_ip, 'intranet.example.org', titulo='Intranet')
        # la leída por su nombre que acabó en la IP (la web redirige a su IP): el nombre no está en la URL
        cls.consola = por_nombre(cls.de_la_ip, 'consola.example.org', url='https://10.20.0.145/', titulo='')
        cls.lista = url_de(WebEncontrada, 'lista')

    def filas(self, url):
        return set(self.abre(url).context['table'].data)

    def test_una_fila_por_nombre(self):
        self.assertEqual(self.filas(f'{self.lista}?estado='), {self.de_la_ip, self.intranet, self.consola})
        self.assertEqual(self.filas(self.lista), {self.intranet, self.consola})        # por revisar
        # se busca también por el nombre con el que se ha leído
        self.assertEqual(self.filas(f'{self.lista}?estado=&q=consola'), {self.consola})
        self.assertEqual(self.filas(f'{self.lista}?estado=&q=intranet.example'), {self.intranet})
        # y en el buscador de arriba
        r = self.abre(f'{reverse("buscar")}?q=consola.example.org')
        self.assertContains(r, self.consola.get_absolute_url())
        self.assertNotContains(r, self.intranet.get_absolute_url())

    def test_la_columna_nombre_y_la_exportacion(self):
        html = self.abre(f'{self.lista}?estado=').content.decode()
        self.assertNotIn('<th class="orderable">Nombre', html)          # opcional: no sale por defecto
        self.assertIn('href="https://intranet.example.org/"', html)      # la URL ya lleva el nombre
        PreferenciaLista.objects.create(usuario=self.admin, lista=WebEncontradaTabla.lista({}),
                                        columnas={'host': True})
        html = self.abre(f'{self.lista}?estado=').content.decode()
        self.assertIn('Nombre', html)
        self.assertIn('consola.example.org', html)
        r = self.abre(f'{url_de(WebEncontrada, "exportar")}?estado=&formato=csv')
        filas = [f.split(';') for f in r.content.decode('utf-8-sig').splitlines()]
        columnas = {titulo.rstrip(' *'): n for n, titulo in enumerate(filas[0])}
        self.assertEqual(sorted((f[columnas['IP']], f[columnas['Puerto']], f[columnas['Nombre']]) for f in filas[1:]),
                         [('10.20.0.145', '443', ''), ('10.20.0.145', '443', 'consola.example.org'),
                          ('10.20.0.145', '443', 'intranet.example.org')])

    def test_la_ficha(self):
        r = self.abre(self.consola.get_absolute_url())
        self.assertContains(r, 'leída por su nombre, <strong>consola.example.org</strong>, en 10.20.0.145, puerto 443')
        self.assertContains(r, 'Leída por su nombre: es una de las webs que puede haber en ese puerto')
        r = self.abre(self.de_la_ip.get_absolute_url())
        self.assertNotContains(r, 'leída por su nombre')

    def test_el_alta_propone_su_nombre(self):
        form = self.abre(url_de(WebEncontrada, 'alta', self.consola.pk)).context['form']
        # la URL, con el nombre con el que se ha leído (no el de la IP); sin título, el nombre de la web
        self.assertEqual({k: form.initial[k] for k in ('nombre', 'url', 'puerto')},
                         {'nombre': 'consola.example.org', 'url': 'https://consola.example.org/', 'puerto': 443})
        form = self.abre(url_de(WebEncontrada, 'alta', self.intranet.pk)).context['form']
        self.assertEqual((form.initial['nombre'], form.initial['url']), ('Intranet', 'https://intranet.example.org/'))
        datos = {k: v for k, v in ((n, form[n].value()) for n in form.fields) if v not in (None, '', [])}
        self.client.post(url_de(WebEncontrada, 'alta', self.intranet.pk), datos)
        aplicacion = Aplicacion.objects.get(nombre='Intranet')
        self.assertEqual(aplicacion.url, 'https://intranet.example.org/')
        evento = modelo_eventos(Aplicacion).objects.filter(pgh_obj_id=aplicacion.pk).select_related(
            'pgh_context').latest('pgh_id')
        self.assertEqual(evento.pgh_context.metadata.get('motivo'),
                         'Dada de alta desde «Apps encontradas» (intranet.example.org en 10.20.0.145:443)')
        # dada de alta, ya no está por revisar; la de la IP y las demás del puerto, como estaban
        self.assertEqual(set(encontradas.por_revisar()), {self.consola})
        self.de_la_ip.refresh_from_db()
        self.assertEqual(self.de_la_ip.estado, EstadoWeb.NUEVA)

    def test_descartar_y_volver_a_mostrar_solo_esa(self):
        self.client.post(url_de(WebEncontrada, 'descartar', self.intranet.pk))
        estados = dict(WebEncontrada.objects.values_list('host', 'estado'))
        self.assertEqual(estados, {'': EstadoWeb.NUEVA, 'intranet.example.org': EstadoWeb.DESCARTADA,
                                   'consola.example.org': EstadoWeb.NUEVA})
        self.client.post(url_de(WebEncontrada, 'mostrar', self.intranet.pk))
        self.assertEqual(set(WebEncontrada.objects.values_list('estado', flat=True)), {EstadoWeb.NUEVA})

    def test_la_tarjeta_de_la_maquina(self):
        tarjetas = self.abre(self.d.vm.get_absolute_url()).context['tarjetas']
        t = next(t for t in tarjetas if t['plantilla'] == 'descubrimiento/inc/maquina_webs.html')
        # las tres, la de la IP primero y las demás por su nombre; la lista a la que lleva, las mismas
        self.assertEqual(t['n'], 3)
        self.assertEqual([f['o'] for f in t['filas']], [self.de_la_ip, self.consola, self.intranet])
        self.assertEqual(self.filas(t['url']), {self.de_la_ip, self.consola, self.intranet})
        self.assertContains(self.abre(self.d.vm.get_absolute_url()), 'intranet.example.org · puerto 443')

    def test_la_limpieza_igual_para_todas(self):
        hace = timezone.now() - timedelta(days=31)
        WebEncontrada.objects.filter(pk=self.intranet.pk).update(ultima_vez=hace)
        self.assertEqual(apps_encontradas_que_no_se_ven(timezone.now()), 1)
        self.assertEqual(set(WebEncontrada.objects.all()), {self.de_la_ip, self.consola})

    def test_una_por_puerto_y_nombre(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            por_nombre(self.de_la_ip, 'intranet.example.org')
        with self.assertRaises(IntegrityError), transaction.atomic():
            WebEncontrada.objects.create(puerto=self.de_la_ip.puerto)
        self.assertEqual(self.intranet.donde, 'intranet.example.org en 10.20.0.145:443')
        self.assertEqual(self.de_la_ip.donde, '10.20.0.145:443')


class LaMigracion(DesdeLaMigracion):
    """0007: desde 0006 (una por puerto), las que había son las de la IP; hacia atrás, las de un nombre se borran."""
    ANTES = ('descubrimiento', '0006_webs_encontradas')

    def test_hacia_delante_y_atras(self):
        antes, _ = self.migra(self.ANTES)
        IP, Puerto = antes.get_model('red', 'DireccionIP'), antes.get_model('red', 'PuertoAbierto')
        Web = antes.get_model('descubrimiento', 'WebEncontrada')
        ip = IP.objects.create(direccion=inet('10.20.0.50/23'))
        puerto = Puerto.objects.create(ip=ip, puerto=443, protocolo='tcp', servicio='https')
        ahora = timezone.now()
        vieja = Web.objects.create(puerto=puerto, esquema='https', codigo=200, url='https://10.20.0.50/',
                                   titulo='Inicio', primera_vez=ahora, ultima_vez=ahora)
        self.migra()
        vieja = WebEncontrada.objects.get(pk=vieja.pk)
        self.assertEqual((vieja.host, vieja.titulo, vieja.donde), ('', 'Inicio', '10.20.0.50:443'))
        self.assertEqual(set(modelo_eventos(WebEncontrada).objects.filter(pgh_obj_id=vieja.pk)
                             .values_list('host', flat=True)), {''})
        # ahora caben las de cada nombre en el mismo puerto, una por nombre
        nueva = WebEncontrada.objects.create(puerto_id=puerto.pk, host='intranet.example.org', esquema='https',
                                             codigo=200, url='https://intranet.example.org/')
        self.assertEqual(modelo_eventos(WebEncontrada).objects.get(pgh_obj_id=nueva.pk).host, 'intranet.example.org')
        with self.assertRaises(IntegrityError), transaction.atomic():
            WebEncontrada.objects.create(puerto_id=puerto.pk, host='')
        # hacia atrás: la de la IP se queda; la del nombre no cabe
        antes, _ = self.migra(self.ANTES)
        self.assertEqual(list(antes.get_model('descubrimiento', 'WebEncontrada').objects.values_list('pk', flat=True)),
                         [vieja.pk])
        self.migra()
