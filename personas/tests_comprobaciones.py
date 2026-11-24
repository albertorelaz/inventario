"""
Pruebas de lo que la comprobación de datos lista de las personas (personas/comprobaciones.py): los logins que la
web no admite, que nucleo encuentra solo (nucleo/registros.py), y el proveedor que es la empresa de una persona, que ya
no sale entre los que no usa nada.
"""
from django.apps import apps
from django.core.exceptions import ValidationError

from nucleo import comprobaciones as nucleo_comprobaciones
from nucleo import registros
from nucleo.models import Proveedor
from nucleo.pruebas import PruebaWeb

from . import comprobaciones
from .models import Contacto


class LoginsQueLaWebNoAdmite(PruebaWeb):
    def test_los_que_llegan_con_el_excel(self):
        # como los carga importa_global: la web no los deja escribir
        espacio = Contacto.objects.create(nombre='Con Espacio', login='con espacio')
        comas = Contacto.objects.create(nombre='Con Comas', login='con,comas;y')
        filas = comprobaciones.logins_que_la_web_no_admite()
        self.assertEqual(filas, [(comas, 'Su login «con,comas;y» lleva las comas y los puntos y comas: quítalos en su '
                                         'ficha.'),
                                 (espacio, 'Su login «con espacio» lleva los espacios: quítalos en su ficha.')])
        with self.assertRaises(ValidationError):
            espacio.full_clean()
        # corregido, deja de salir
        espacio.login = 'con.espacio'
        espacio.full_clean()
        espacio.save()
        self.assertEqual([p for p, _ in comprobaciones.logins_que_la_web_no_admite()], [comas])

    def test_la_encuentra_el_registro(self):
        encontrada = next(r for r in registros.comprobaciones()
                          if r.funcion is comprobaciones.logins_que_la_web_no_admite)
        self.assertEqual((encontrada.app, encontrada.titulo),
                         (str(apps.get_app_config('personas').verbose_name),
                          'Personas con un login que la web no admite'))
        self.assertIn('no se puede volver a guardar desde la web', encontrada.explicacion)


class EmpresaDeUnaPersona(PruebaWeb):
    def test_no_sale_entre_los_proveedores_sin_uso(self):
        empresa = Proveedor.objects.create(nombre='Externa Ejemplo S.L.')
        self.assertIn(empresa, [p for p, _ in nucleo_comprobaciones.proveedores_sin_uso()])
        Contacto.objects.create(nombre='Técnica Externa', tipo='externa', empresa=empresa)
        self.assertNotIn(empresa, [p for p, _ in nucleo_comprobaciones.proveedores_sin_uso()])
