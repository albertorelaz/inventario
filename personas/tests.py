"""
Pruebas de las personas: el login (único, en minúsculas y sin espacios), la ficha con sus tarjetas y pestañas, y qué
pasa con lo suyo cuando se borra a alguien.
"""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from aplicaciones.models import Aplicacion
from licencias.models import AsignacionLicencia, Licencia
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb
from perifericos.models import Periferico

from .models import Contacto


class Contactos(PruebaWeb):
    def test_login(self):
        c = Contacto(nombre='Otra Persona', login='  Otra.Persona ')
        c.clean()
        self.assertEqual(c.login, 'otra.persona')
        with self.assertRaisesMessage(ValidationError, 'Quita los espacios'):
            Contacto(nombre='x', login='otra persona').clean()

    def test_login_unico_pero_opcional(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Contacto.objects.create(nombre='Repetida', login='lucia.pruebas')
        # sin login (las cuentas compartidas, por ejemplo) puede haber varios
        Contacto.objects.create(nombre='Cuenta compartida 1')
        Contacto.objects.create(nombre='Cuenta compartida 2')

    def test_textos_y_pestanas(self):
        self.assertEqual(str(self.d.lucia), 'lucia.pruebas · Lucía Pruebas')
        self.assertEqual(str(Contacto(nombre='Sin login')), 'Sin login')
        self.assertEqual({c: n for c, _, _, n in self.d.lucia.pestanas_extra()},
                         {'maquinas': 1, 'licencias': 1, 'perifericos': 1})

    def test_ficha(self):
        r = self.abre(self.d.lucia.get_absolute_url())
        self.assertContains(r, 'OFICINAPC042')        # tarjeta Máquinas
        self.assertContains(r, 'MON-0001')            # tarjeta Periféricos

    def test_alta_por_la_web(self):
        r = self.client.post(url_de(Contacto, 'nuevo'), {'nombre': 'Persona Nueva', 'login': 'Persona.Nueva',
                                                         'tipo': 'plantilla', 'activo': 'on'})
        nueva = Contacto.objects.get(nombre='Persona Nueva')
        self.assertRedirects(r, nueva.get_absolute_url())
        self.assertEqual(nueva.login, 'persona.nueva')
        # el mismo login escrito con mayúsculas también cuenta como repetido
        r = self.client.post(url_de(Contacto, 'nuevo'), {'nombre': 'Otra', 'login': 'PERSONA.NUEVA', 'tipo': 'plantilla',
                                                         'activo': 'on'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('login', r.context['form'].errors)

    def test_al_borrar_una_persona(self):
        d = self.d
        pk = d.lucia.pk
        # con licencias (aunque estén terminadas) no se borra: se perdería quién las tuvo (PROTECT)
        with self.assertRaises(ProtectedError):
            d.lucia.delete()
        AsignacionLicencia.objects.filter(contacto_id=pk).delete()
        d.lucia.delete()
        self.assertIsNone(Periferico.objects.get(pk=d.monitor.pk).responsable)        # el monitor, sin responsable
        self.assertIsNone(Maquina.objects.get(pk=d.pc.pk).responsable)              # su PC se queda sin responsable
        self.assertIsNone(Licencia.objects.get(pk=d.licencia_pronto.pk).responsable)  # y lo que tenía a su cargo, sin
        self.assertIsNone(Aplicacion.objects.get(pk=d.wiki.pk).responsable)           # responsable
