"""
Pruebas de la cuenta en el inventario de cada persona: se enlaza sola por el login, sin mayúsculas, al dar de
alta la persona o cambiarle el login y al crear una cuenta o cambiarle el usuario (no al cargar datos tal cual); un
desenlace a mano se respeta; con dos candidatas no se enlaza ninguna; solo la cambia quien gestiona las cuentas, y se ve
en la ficha y en el historial.
"""
import io

from django.contrib.auth import get_user_model
from django.core import serializers
from django.core.management import call_command
from django.urls import reverse

from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .formularios import ContactoFormulario
from .models import Contacto
from .tests_personas import datos

Cuenta = get_user_model()


def edita(persona, **cambios):
    """Lo que manda el formulario de una persona que ya está, con sus datos y los cambios."""
    valores = {'nombre': persona.nombre, 'login': persona.login or '', 'codigo': persona.codigo,
               'correo': persona.correo, 'tipo': persona.tipo, 'cuenta': persona.cuenta_id or ''}
    if persona.activo:
        valores['activo'] = 'on'
    valores.update(cambios)
    return {k: v for k, v in valores.items() if v is not None}


class SeEnlazaSola(PruebaWeb):
    def test_al_dar_de_alta_la_persona(self):
        cuenta = Cuenta.objects.create_user('Ana.Prueba', '', None)
        ana = Contacto.objects.create(nombre='Ana Prueba', login='ana.prueba')
        self.assertEqual(ana.cuenta, cuenta)                            # sin mayúsculas
        r = self.client.post(url_de(Contacto, 'nuevo'), datos(nombre='Luis Ortega', login='luis.ortega'))
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(Contacto.objects.get(login='luis.ortega').cuenta)     # no tiene cuenta
        self.assertIsNone(Contacto.objects.create(nombre='Sin login').cuenta)

    def test_al_cambiarle_el_login(self):
        cuenta = Cuenta.objects.create_user('ana.gil', '', None)
        ana = Contacto.objects.create(nombre='Ana Gil', login='ana.g')
        self.assertIsNone(ana.cuenta)
        ana.cargo = 'Técnica'
        ana.save()
        self.assertIsNone(ana.cuenta)                                   # si no cambia el login, no se mira
        r = self.client.post(url_de(Contacto, 'editar', ana.pk), edita(ana, login='ana.gil'))
        self.assertEqual(r.status_code, 302)
        ana.refresh_from_db()
        self.assertEqual(ana.cuenta, cuenta)

    def test_al_crear_la_cuenta_o_cambiarle_el_usuario(self):
        luis = Contacto.objects.create(nombre='Luis Ortega', login='luis.ortega')
        otra = Contacto.objects.create(nombre='Eva Sanz', login='eva.sanz')
        cuenta = Cuenta.objects.create_user('Luis.Ortega', '', None)
        luis.refresh_from_db()
        self.assertEqual(luis.cuenta, cuenta)
        cuenta_eva = Cuenta.objects.create_user('eva', '', None)
        otra.refresh_from_db()
        self.assertIsNone(otra.cuenta)
        cuenta_eva.first_name = 'Eva'
        cuenta_eva.save()
        otra.refresh_from_db()
        self.assertIsNone(otra.cuenta)                                  # el usuario no ha cambiado
        cuenta_eva.username = 'eva.sanz'
        cuenta_eva.save()
        otra.refresh_from_db()
        self.assertEqual(otra.cuenta, cuenta_eva)
        # y una cuenta que ya tiene persona no se le pasa a otra al cambiarle el usuario
        cuenta.username = 'otro.login'
        cuenta.save()
        Contacto.objects.create(nombre='Otro', login='otro.login')
        self.assertEqual(Contacto.objects.get(cuenta=cuenta), luis)

    def test_entrar_no_la_toca(self):
        """Al entrar se guarda la fecha del último acceso (solo ese campo): ni se lee el usuario de antes."""
        cuenta = Cuenta.objects.create_user('sin.persona', '', None)
        Contacto.objects.create(nombre='Sin Persona', login='sin.persona')
        Contacto.objects.filter(login='sin.persona').update(cuenta=None)         # desenlazada a mano
        with self.assertNumQueries(1):
            cuenta.save(update_fields=['last_login'])
        self.assertIsNone(Contacto.objects.get(login='sin.persona').cuenta)

    def test_al_borrar_la_cuenta_la_persona_se_queda(self):
        cuenta = Cuenta.objects.create_user('lucia.pruebas', '', None)
        self.d.lucia.refresh_from_db()
        self.assertEqual(self.d.lucia.cuenta, cuenta)
        cuenta.delete()
        self.d.lucia.refresh_from_db()
        self.assertIsNone(self.d.lucia.cuenta)

    def test_no_al_cargar_datos_tal_cual(self):
        """loaddata (raw) no enlaza: ni la persona ni la cuenta que se cargan."""
        persona = Contacto.objects.create(nombre='Raw Uno', login='raw.uno')
        cuenta = Cuenta.objects.create_user('raw.dos', '', None)
        guardadas = serializers.serialize('json', [persona, cuenta])
        persona.delete()
        cuenta.delete()
        Cuenta.objects.create_user('raw.uno', '', None)                 # la cuenta de la persona que se carga
        Contacto.objects.create(nombre='Raw Dos', login='raw.dos')     # y la persona de la cuenta que se carga
        for objeto in serializers.deserialize('json', guardadas):
            objeto.save()
        self.assertIsNone(Contacto.objects.get(login='raw.uno').cuenta)
        self.assertIsNone(Contacto.objects.get(login='raw.dos').cuenta)


class LoQueNoSeEnlaza(PruebaWeb):
    def test_con_dos_candidatas_ninguna(self):
        Cuenta.objects.create_user('Mar.Gil', '', None)
        Cuenta.objects.create_user('mar.gil', '', None)
        mar = Contacto.objects.create(nombre='Mar Gil', login='mar.gil')
        self.assertIsNone(mar.cuenta)
        # y una tercera cuenta que se crea después tampoco: ya son tres
        Cuenta.objects.create_user('MAR.GIL', '', None)
        mar.refresh_from_db()
        self.assertIsNone(mar.cuenta)

    def test_una_cuenta_de_otra_persona(self):
        cuenta = Cuenta.objects.create_user('pepa', '', None)
        Contacto.objects.filter(pk=self.d.inigo.pk).update(cuenta=cuenta)       # a mano, a otra
        pepa = Contacto.objects.create(nombre='Pepa', login='pepa')
        self.assertIsNone(pepa.cuenta)
        self.d.inigo.refresh_from_db()
        self.assertEqual(self.d.inigo.cuenta, cuenta)

    def test_el_desenlace_a_mano_se_respeta(self):
        cuenta = Cuenta.objects.create_user('ana.prueba', '', None)
        ana = Contacto.objects.create(nombre='Ana Prueba', login='ana.prueba')
        self.assertEqual(ana.cuenta, cuenta)
        r = self.client.post(url_de(Contacto, 'editar', ana.pk), edita(ana, cuenta=''))
        self.assertEqual(r.status_code, 302)
        ana.refresh_from_db()
        self.assertIsNone(ana.cuenta)
        # ni al volver a guardarla, ni al guardar la cuenta, ni al quitarle la cuenta y cambiarle el login a la vez
        self.client.post(url_de(Contacto, 'editar', ana.pk), edita(ana, cargo='Técnica'))
        cuenta.first_name = 'Ana'
        cuenta.save()
        ana.refresh_from_db()
        self.assertEqual((ana.cargo, ana.cuenta), ('Técnica', None))
        ana.cuenta = cuenta
        ana.save()
        Cuenta.objects.create_user('ana.p', '', None)
        r = self.client.post(url_de(Contacto, 'editar', ana.pk), edita(ana, cuenta='', login='ana.p'))
        self.assertEqual(r.status_code, 302)
        ana.refresh_from_db()
        self.assertEqual((ana.login, ana.cuenta), ('ana.p', None))


class QuienLaCambia(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cuenta = Cuenta.objects.create_user('cuenta.libre', '', None, first_name='Cuenta', last_name='Libre')
        cls.de_otra = Cuenta.objects.create_user('de.otra', '', None)
        Contacto.objects.filter(pk=cls.d.inigo.pk).update(cuenta=cls.de_otra)

    def test_quien_gestiona_las_cuentas(self):
        r = self.abre(url_de(Contacto, 'editar', self.d.lucia.pk))
        opciones = [texto for valor, texto in r.context['form'].fields['cuenta'].choices if valor]
        self.assertIn('cuenta.libre (Cuenta Libre)', opciones)
        self.assertNotIn('de.otra', opciones)                           # ya es de otra persona
        self.assertContains(r, 'Cuenta en el inventario')
        r = self.client.post(url_de(Contacto, 'editar', self.d.lucia.pk), edita(self.d.lucia, cuenta=self.cuenta.pk))
        self.assertEqual(r.status_code, 302)
        self.d.lucia.refresh_from_db()
        self.assertEqual(self.d.lucia.cuenta, self.cuenta)
        # la de otra persona no se puede elegir
        r = self.client.post(url_de(Contacto, 'editar', self.d.lucia.pk), edita(self.d.lucia, cuenta=self.de_otra.pk))
        self.assertEqual(r.status_code, 200)
        self.assertIn('cuenta', r.context['form'].errors)
        # en la ficha, enlazada a su página de Administración
        r = self.abre(self.d.lucia.get_absolute_url())
        self.assertContains(r, f'<a href="{reverse("admin:auth_user_change", args=[self.cuenta.pk])}">'
                               'cuenta.libre (Cuenta Libre)</a>', html=True)
        # y en el historial
        self.assertContains(self.abre(url_de(Contacto, 'historial', self.d.lucia.pk)), 'Cuenta en el inventario')

    def test_los_demas_no_la_ven_en_el_formulario_y_si_en_la_ficha(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        r = self.abre(url_de(Contacto, 'editar', self.d.inigo.pk))
        self.assertNotIn('cuenta', r.context['form'].fields)
        self.assertNotContains(r, 'name="cuenta"')
        # lo que mande no la cambia
        r = self.client.post(url_de(Contacto, 'editar', self.d.inigo.pk), edita(self.d.inigo, cuenta=self.cuenta.pk))
        self.assertEqual(r.status_code, 302)
        self.d.inigo.refresh_from_db()
        self.assertEqual(self.d.inigo.cuenta, self.de_otra)
        r = self.abre(self.d.inigo.get_absolute_url())
        self.assertContains(r, 'de.otra')
        self.assertNotContains(r, reverse('admin:auth_user_change', args=[self.de_otra.pk]))
        # al dar de alta, tampoco
        r = self.client.post(url_de(Contacto, 'nuevo'), datos(login='cuenta.otra', cuenta=self.cuenta.pk))
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(Contacto.objects.get(login='cuenta.otra').cuenta)

    def test_fuera_de_la_web_no_sale(self):
        self.assertNotIn('cuenta', ContactoFormulario().fields)
        self.assertIn('cuenta', ContactoFormulario(usuario=self.admin).fields)

    def test_no_va_en_la_plantilla_ni_en_los_grupos(self):
        from importacion.plantillas import por_clave
        self.assertNotIn('cuenta', [c.campo for c in por_clave('personas').columnas])
        call_command('prepara_grupos', stdout=io.StringIO())
        from django.contrib.auth.models import Group
        for grupo in Group.objects.filter(name__in=['Uso diario', 'Solo lectura']):
            self.assertFalse(grupo.permissions.filter(codename='change_user').exists(), grupo.name)
