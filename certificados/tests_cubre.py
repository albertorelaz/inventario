"""
Pruebas de lo que cubre un certificado y del certificado de la URL de una aplicación: el CN y los otros nombres
(SAN), sin mayúsculas ni el punto del final; el comodín, que vale por una sola parte
del nombre; las IPs, solo si el certificado las lleva; la máquina de la URL de acceso; de los que la cubren, el no
retirado que caduca más tarde; y la ficha de la aplicación, con sus certificados y los avisos (caduca pronto, en azul
si se renueva solo, y caducado, en rojo), sin consultas de más. Nombres inventados (example.org) e IPs de
documentación.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import SimpleTestCase
from django.utils import timezone

from aplicaciones.models import Aplicacion, nombre_de_la_url
from nucleo.pruebas import ConsultasFijas, PruebaWeb

from .models import Certificado, Renovacion

HOY = timezone.localdate()


def dias(n):
    return HOY + timedelta(days=n)


class Cubre(SimpleTestCase):
    """Como en los navegadores (sin guardar nada: Certificado.cubre solo mira sus nombres)."""

    def cert(self, cn, *san):
        return Certificado(nombre_comun=cn, otros_nombres=list(san), caducidad=HOY)

    def test_el_nombre_y_los_otros_nombres(self):
        c = self.cert('intranet.example.org', 'www.intranet.example.org', ' Portal.Example.NET ')
        for nombre in ('intranet.example.org', 'INTRANET.example.org', ' intranet.example.org. ',
                       'www.intranet.example.org', 'portal.example.net'):
            with self.subTest(nombre):
                self.assertTrue(c.cubre(nombre))
        for nombre in ('example.org', 'intranet.example.net', 'otra.intranet.example.org', '', None, '   '):
            with self.subTest(nombre):
                self.assertFalse(c.cubre(nombre))
        # un nombre sin dominio, si es el suyo
        self.assertTrue(self.cert('intranet').cubre('Intranet'))

    def test_el_comodin_vale_por_una_sola_parte(self):
        c = self.cert('*.example.org')
        self.assertTrue(c.cubre('intranet.example.org'))
        self.assertTrue(c.cubre('WIKI.example.org'))
        for nombre in ('example.org', 'a.intranet.example.org', 'intranet.example.net', 'example', '.example.org'):
            with self.subTest(nombre):
                self.assertFalse(c.cubre(nombre))
        # también en los otros nombres, y el dominio sin nada delante solo si va aparte
        c = self.cert('example.org', '*.example.org')
        self.assertTrue(c.cubre('example.org'))
        self.assertTrue(c.cubre('correo.example.org'))
        self.assertFalse(c.cubre('a.b.example.org'))
        # un asterisco que no es toda la primera parte no es un comodín
        self.assertFalse(self.cert('w*.example.org').cubre('www.example.org'))

    def test_una_ip_solo_si_la_lleva(self):
        c = self.cert('10.10.1.20', '2001:db8:10::20', '*.example.org')
        self.assertTrue(c.cubre('10.10.1.20'))
        self.assertTrue(c.cubre('2001:DB8:10:0:0:0:0:20'))       # la misma IPv6, escrita de otra forma
        self.assertTrue(c.cubre('[2001:db8:10::20]'))
        self.assertFalse(c.cubre('10.10.1.21'))
        self.assertFalse(self.cert('*.10.1.20').cubre('10.10.1.20'))          # un comodín, nunca
        self.assertFalse(self.cert('intranet.example.org').cubre('192.0.2.10'))
        self.assertTrue(self.cert('intranet.example.org', '192.0.2.10').cubre('192.0.2.10'))

    def test_la_maquina_de_la_url(self):
        for url, nombre in (('https://intranet.example.org', 'intranet.example.org'),
                            ('HTTPS://Intranet.Example.org:8443/wiki?x=1#a', 'intranet.example.org'),
                            ('intranet.example.org/wiki', 'intranet.example.org'),
                            ('https://usuario@intranet.example.org/', 'intranet.example.org'),
                            ('https://intranet.example.org./', 'intranet.example.org'),
                            ('http://10.10.1.20:8080/', '10.10.1.20'),
                            ('https://[2001:db8::10]/', '2001:db8::10'),
                            ('srv-web', 'srv-web'),
                            ('', ''), (None, ''), ('Cliente instalado en cada PC', ''),
                            ('\\\\servidor\\carpeta', ''), ('https://[2001:db8::10/', '')):
            with self.subTest(url):
                self.assertEqual(nombre_de_la_url(url), nombre)


class CertificadoDeSuUrl(PruebaWeb):
    """De los que cubren la máquina de su URL, el no retirado que caduca más tarde, aunque la aplicación no lo
    tenga en «Lo usan»; la ficha lo enseña con los suyos y avisa si caduca pronto o ya caducó."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.app = Aplicacion.objects.create(nombre='Portal del empleado', url='https://portal.example.org/inicio')
        # el comodín caduca antes que el suyo; el retirado, más tarde que los dos (no cuenta)
        cls.comodin = Certificado.objects.create(nombre_comun='*.example.org', caducidad=dias(200))
        cls.suyo = Certificado.objects.create(nombre_comun='portal.example.org', otros_nombres=['empleado.example.org'],
                                              caducidad=dias(300))
        Certificado.objects.create(nombre_comun='portal.example.org', caducidad=dias(900), retirado=True,
                                   num_serie='01')
        Certificado.objects.create(nombre_comun='otro.example.org', caducidad=dias(1000))

    def test_el_que_caduca_mas_tarde_y_no_esta_retirado(self):
        self.assertEqual(self.app.certificado_de_su_url(), self.suyo)
        Certificado.objects.filter(pk=self.suyo.pk).update(retirado=True)
        self.assertEqual(self.app.certificado_de_su_url(), self.comodin)
        Certificado.objects.filter(pk=self.comodin.pk).update(caducidad=dias(-10))        # caducado también cuenta
        self.assertEqual(self.app.certificado_de_su_url(), self.comodin)
        Certificado.objects.filter(pk=self.comodin.pk).update(retirado=True)
        self.assertIsNone(self.app.certificado_de_su_url())
        # sin URL, o con una que no es de ninguna máquina, no hay
        for url in ('', 'Cliente instalado en cada PC'):
            with self.subTest(url):
                self.assertIsNone(Aplicacion(nombre='X', url=url).certificado_de_su_url())
        # el de un subdominio de más no la cubre
        self.assertIsNone(Aplicacion(nombre='X', url='https://a.portal.example.org').certificado_de_su_url())
        # una IP, solo el que la lleva
        ip = Certificado.objects.create(nombre_comun='portal-interno', otros_nombres=['192.0.2.10'], caducidad=dias(5))
        self.assertEqual(Aplicacion(nombre='X', url='https://192.0.2.10:8443/').certificado_de_su_url(), ip)

    def test_la_ficha_ensena_sus_certificados(self):
        d = self.d
        self.suyo.aplicaciones.add(self.app)
        d.certificado.aplicaciones.add(self.app)        # uno que usa y no es el de su URL
        r = self.abre(self.app.get_absolute_url())
        self.assertEqual(r.context['certificado_url'], self.suyo)
        self.assertEqual(r.context['certificados'], [self.suyo, d.certificado])
        self.assertContains(r, 'el de su URL', count=1)
        # el de su URL aunque nadie lo haya marcado en «Lo usan»
        self.suyo.aplicaciones.clear()
        r = self.abre(self.app.get_absolute_url())
        self.assertEqual(r.context['certificados'], [self.suyo, d.certificado])
        self.assertContains(r, f'href="{self.suyo.get_absolute_url()}"')
        # en vigor: ningún aviso
        self.assertNotContains(r, 'El certificado de su URL')
        # sin certificados ni URL, la tarjeta no sale
        r = self.abre(d.portal.get_absolute_url())
        self.assertEqual((r.context['certificado_url'], r.context['certificados']), (None, []))
        self.assertNotContains(r, '<h3 class="card-title">Certificados</h3>', html=True)

    def avisos(self, **cambios):
        Certificado.objects.filter(pk=self.suyo.pk).update(**cambios)
        return self.abre(self.app.get_absolute_url()).content.decode()

    def test_avisa_si_caduca_pronto_o_ya_caduco(self):
        Certificado.objects.filter(pk=self.comodin.pk).update(retirado=True)
        texto = self.avisos(caducidad=dias(20))
        self.assertIn('alert alert-warning', texto)
        self.assertIn(f'El certificado de su URL, <a href="{self.suyo.get_absolute_url()}">portal.example.org</a>, '
                      f'caduca el {dias(20):%d/%m/%Y} (faltan 20 días).', texto)
        # si se renueva solo, un aviso suave (en azul)
        texto = self.avisos(renovacion=Renovacion.AUTOMATICA)
        self.assertIn('alert alert-info', texto)
        self.assertIn(f'caduca el {dias(20):%d/%m/%Y} (faltan 20 días): se renueva solo.', texto)
        self.assertNotIn('alert alert-warning', texto)
        # caducado, en rojo (aunque se renueve solo: la renovación no se ha hecho)
        texto = self.avisos(caducidad=dias(-3))
        self.assertIn('alert alert-danger', texto)
        self.assertIn(f'portal.example.org</a>, caducó el {dias(-3):%d/%m/%Y} (caducó hace 3 días).', texto)

    def test_sin_permiso_para_ver_certificados_no_sale(self):
        usuario = get_user_model().objects.create_user('solo.aplicaciones', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_aplicacion'))
        self.client.force_login(usuario)
        Certificado.objects.filter(pk=self.suyo.pk).update(caducidad=dias(-3))
        r = self.abre(self.app.get_absolute_url())
        self.assertNotIn('certificados', r.context)
        self.assertNotContains(r, 'El certificado de su URL')
        self.assertNotContains(r, self.suyo.get_absolute_url())


class SinConsultasDeMas(ConsultasFijas):
    def test_la_ficha_de_la_aplicacion(self):
        """Con N certificados que la usan y N que no: las mismas consultas (todos los no retirados, en una)."""
        app = Aplicacion.objects.create(nombre='Portal del empleado', url='https://portal.example.org')

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                Certificado.objects.create(nombre_comun=f'web{i}.example.org', caducidad=dias(30 + i)).aplicaciones.add(app)
                Certificado.objects.create(nombre_comun='*.example.org', caducidad=dias(30 + i), num_serie=f'{i:02X}')
        self.no_crecen([app.get_absolute_url()], crea)
