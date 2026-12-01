"""
Pruebas de «Liberar sus licencias» de una persona que se va (licencias:liberar_sus_licencias sobre el Liberar de
la licencia): Hasta = su fecha de baja o, sin ella, hoy; nunca antes del Desde ni después de un Hasta que ya tuviera; solo las
vigentes; el GET no cambia nada; los permisos; una persona que sigue no se libera; el motivo en el historial; y que
las liberadas con una fecha de baja futura ya no cuentan como cosas que tiene (personas/lo_suyo.py).
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from nucleo.historial import modelo_eventos
from nucleo.pruebas import PruebaWeb
from personas import lo_suyo
from personas.models import Contacto

from .models import AsignacionLicencia, Licencia


def dias(n):
    return timezone.localdate() + timedelta(days=n)


class LiberarSusLicencias(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.marta = Contacto.objects.create(nombre='Marta Ejemplo', login='marta.ejemplo', fecha_baja=dias(20))
        cls.suite = Licencia.objects.create(producto='Suite ofimática E3', puestos=5)
        cls.diseno = Licencia.objects.create(producto='Acme Diseño', puestos=2)
        cls.planos = Licencia.objects.create(producto='Acme Planos', puestos=2)
        nueva = AsignacionLicencia.objects.create
        cls.abierta = nueva(licencia=cls.suite, contacto=cls.marta, desde=dias(-100))
        cls.despues = nueva(licencia=cls.diseno, contacto=cls.marta, desde=dias(40))     # empieza tras su baja
        cls.acaba_antes = nueva(licencia=cls.planos, contacto=cls.marta, desde=dias(-200), hasta=dias(10))
        cls.terminada = nueva(licencia=cls.suite, contacto=cls.marta, desde=dias(-400), hasta=dias(-150))
        cls.url = reverse('licencias:liberar_sus_licencias', args=[cls.marta.pk])

    def hasta(self, asignacion):
        asignacion.refresh_from_db()
        return asignacion.hasta

    def peticion(self, usuario=None):
        peticion = RequestFactory().get('/')
        peticion.user = usuario or self.admin
        return peticion

    def test_hasta_su_fecha_de_baja_y_nunca_antes_del_desde(self):
        respuesta = self.client.post(self.url)
        self.assertRedirects(respuesta, self.marta.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(self.hasta(self.abierta), dias(20))
        self.assertEqual(self.hasta(self.despues), dias(40))       # su Desde: un periodo vacío
        # la que ya acababa antes de su baja y la ya terminada no cambian
        self.assertEqual(self.hasta(self.acaba_antes), dias(10))
        self.assertEqual(self.hasta(self.terminada), dias(-150))

    def test_sin_fecha_de_baja_hasta_hoy(self):
        sin_fecha = Contacto.objects.create(nombre='Pablo Ejemplo', login='pablo.ejemplo', activo=False)
        self.assertIsNone(sin_fecha.fecha_baja)
        a = AsignacionLicencia.objects.create(licencia=self.suite, contacto=sin_fecha, desde=dias(-30))
        self.client.post(reverse('licencias:liberar_sus_licencias', args=[sin_fecha.pk]))
        self.assertEqual(self.hasta(a), timezone.localdate())
        self.assertFalse(AsignacionLicencia.objects.filter(pk=a.pk).vigentes().exists())

    def test_el_get_confirma_sin_cambiar_nada(self):
        respuesta = self.abre(self.url)
        filas = {f['a'].pk: f['hasta'] for f in respuesta.context['filas']}
        self.assertEqual(filas, {self.abierta.pk: dias(20), self.despues.pk: dias(40)})
        self.assertContains(respuesta, 'Liberar sus licencias')
        self.assertIsNone(self.hasta(self.abierta))
        self.assertIsNone(self.hasta(self.despues))

    def test_sin_permiso_403(self):
        usuarios = get_user_model().objects
        for nombre, permisos in (('solo_ver', ('view_contacto', 'view_asignacionlicencia')),
                                 ('sin_ver_personas', ('change_asignacionlicencia', 'view_asignacionlicencia'))):
            usuario = usuarios.create_user(nombre, '', None)
            usuario.user_permissions.add(*Permission.objects.filter(codename__in=permisos))
            self.client.force_login(usuario)
            with self.subTest(usuario=nombre):
                self.assertEqual(self.client.get(self.url).status_code, 403)
                self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertIsNone(self.hasta(self.abierta))
        # con los dos permisos, sí
        usuario = usuarios.create_user('puede', '', None)
        usuario.user_permissions.add(*Permission.objects.filter(
            codename__in=('change_asignacionlicencia', 'view_contacto')))
        self.client.force_login(usuario)
        self.assertEqual(self.client.post(self.url).status_code, 302)
        self.assertEqual(self.hasta(self.abierta), dias(20))

    def test_uso_diario_puede(self):
        import io

        from django.contrib.auth.models import Group
        from django.core.management import call_command
        call_command('prepara_grupos', stdout=io.StringIO())
        usuario = get_user_model().objects.create_user('diario', '', None)
        usuario.groups.add(Group.objects.get(name='Uso diario'))
        self.client.force_login(usuario)
        self.abre(self.url)
        self.client.post(self.url)
        self.assertEqual(self.hasta(self.abierta), dias(20))

    def test_una_persona_que_sigue_no_se_libera(self):
        sigue = Contacto.objects.create(nombre='Nora Ejemplo', login='nora.ejemplo')
        a = AsignacionLicencia.objects.create(licencia=self.suite, contacto=sigue, desde=dias(-30))
        url = reverse('licencias:liberar_sus_licencias', args=[sigue.pk])
        for respuesta in (self.client.get(url), self.client.post(url)):
            self.assertRedirects(respuesta, sigue.get_absolute_url(), fetch_redirect_response=False)
        self.assertIsNone(self.hasta(a))

    def test_el_historial_guarda_el_motivo(self):
        eventos = modelo_eventos(AsignacionLicencia).objects
        sin_cambios = eventos.filter(pgh_obj_id=self.acaba_antes.pk).count()
        self.client.post(self.url)
        evento = modelo_eventos(AsignacionLicencia).objects.filter(pgh_obj_id=self.abierta.pk).latest('pgh_id')
        self.assertEqual(evento.hasta, dias(20))
        self.assertIn('Liberar sus licencias', evento.pgh_context.metadata['motivo'])
        self.assertIn(str(self.marta), evento.pgh_context.metadata['motivo'])
        # las que no cambian no tienen evento nuevo
        self.assertEqual(eventos.filter(pgh_obj_id=self.acaba_antes.pk).count(), sin_cambios)

    def test_liberadas_con_fecha_futura_ya_no_cuentan_como_cosas(self):
        antes = {c.clave: c.n for c in lo_suyo.de(self.marta, self.peticion())}
        self.assertEqual(antes.get('licencias'), 2)
        self.client.post(self.url)
        # siguen vigentes hasta su fecha de baja, pero ya no hay que recogerlas
        self.assertTrue(AsignacionLicencia.objects.filter(pk=self.abierta.pk).vigentes().exists())
        self.assertNotIn('licencias', {c.clave for c in lo_suyo.de(self.marta, self.peticion())})
        self.assertFalse(lo_suyo.licencias_que_sigue(self.marta).exists())
        # y volver a liberar no cambia nada
        self.client.post(self.url)
        self.assertEqual(self.hasta(self.abierta), dias(20))

    def test_libera_sin_dia_hace_lo_de_hoy(self):
        a = AsignacionLicencia.objects.create(licencia=self.diseno, contacto=self.d.inigo, desde=dias(-5))
        self.assertTrue(a.libera())
        self.assertEqual(self.hasta(a), timezone.localdate())
        self.assertFalse(a.libera())
        # nunca alarga un Hasta que ya tenía
        b = AsignacionLicencia.objects.create(licencia=self.planos, contacto=self.d.inigo, desde=dias(-5),
                                              hasta=dias(5))
        self.assertFalse(b.libera(dias(30)))
        self.assertEqual(self.hasta(b), dias(5))
