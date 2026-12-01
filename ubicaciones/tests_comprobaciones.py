"""
Pruebas de lo que la comprobación de datos lista de las sedes y las ubicaciones (ubicaciones/comprobaciones.py), que
nucleo encuentra solo (nucleo/registros.py): las sedes con « · » y las ubicaciones con « / » en el nombre, que las
plantillas no pueden citar.

Las filas se ponen con update(), sin pasar por clean(), como pueden estar en la base.
"""
import io

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from nucleo import registros
from nucleo.pruebas import PruebaWeb

from . import comprobaciones
from .models import Sede, Ubicacion


class Comun:
    """Lo que comprueban las dos: salen en el registro, en manage.py comprueba_datos y en la página, con su enlace, y
    cada una es una sola consulta (no una por fila)."""
    funcion = None
    titulo = ''

    def crea(self, n):
        raise NotImplementedError

    def test_la_encuentra_el_registro(self):
        self.assertIn(self.titulo, [r.titulo for r in registros.comprobaciones()])
        encontrada = next(r for r in registros.comprobaciones() if r.funcion is self.funcion)
        self.assertEqual((encontrada.app, encontrada.titulo),
                         (str(apps.get_app_config('ubicaciones').verbose_name), self.titulo))
        self.assertIn('guion', encontrada.explicacion)

    def test_sale_en_comprueba_datos_y_en_la_pagina(self):
        obj = self.crea(1)[0]
        texto = dict(self.funcion())[obj]
        salida = io.StringIO()
        call_command('comprueba_datos', stdout=salida, no_color=True)
        self.assertIn(f'{self.titulo}: 1', salida.getvalue())
        self.assertIn(f'({obj.get_absolute_url()}): {texto}', salida.getvalue())
        r = self.abre(reverse('nucleo:comprobacion'))
        self.assertIn(f'<a href="{obj.get_absolute_url()}">', r.content.decode())
        self.assertContains(r, texto)
        self.assertEqual({x['r'].titulo: x['r'].n for x in r.context['resultados']}[self.titulo], 1)

    def test_una_consulta_por_comprobacion(self):
        self.crea(3)
        with CaptureQueriesContext(connection) as tres:
            self.assertEqual(len(self.funcion()), 3)
        self.crea(6)
        with CaptureQueriesContext(connection) as nueve:
            self.assertEqual(len(self.funcion()), 9)
        self.assertEqual((len(tres), len(nueve)), (1, 1))


class SedesConPunto(Comun, PruebaWeb):
    funcion = staticmethod(comprobaciones.sedes_con_punto)
    titulo = 'Sedes con « · » en el nombre'

    def crea(self, n):
        primera = Sede.objects.count()
        creadas = [Sede.objects.create(nombre=f'Sede {primera + i}') for i in range(n)]
        for s in creadas:
            Sede.objects.filter(pk=s.pk).update(nombre=f'Norte · {s.nombre}')
            s.refresh_from_db()
        return creadas

    def test_con_su_texto(self):
        mal = Sede.objects.create(nombre='Sede norte')
        Sede.objects.filter(pk=mal.pk).update(nombre='Sede · Norte')
        pegado = Sede.objects.create(nombre='Sede·Sur')        # pegado a las dos palabras es parte del nombre
        textos = dict(self.funcion())
        self.assertEqual(textos, {mal: 'Su nombre «Sede · Norte» lleva «·» entre espacios, que en las plantillas separa '
                                       'la sede de la ruta de una ubicación («Sede central · Planta 1»): cámbialo por '
                                       'un guion.'})
        self.assertNotIn(pegado, textos)
        self.assertNotIn(self.d.sede, textos)
        # lo que sale es lo que Sede.clean no deja guardar
        mal.refresh_from_db()
        with self.assertRaises(ValidationError):
            mal.clean()
        pegado.clean()
        # corregido, deja de salir
        mal.nombre = 'Sede - Norte'
        mal.full_clean()
        mal.save()
        self.assertEqual(self.funcion(), [])


class UbicacionesConBarra(Comun, PruebaWeb):
    funcion = staticmethod(comprobaciones.ubicaciones_con_barra)
    titulo = 'Ubicaciones con « / » en el nombre'

    def crea(self, n):
        primera = Ubicacion.objects.count()
        creadas = [Ubicacion.objects.create(sede=self.d.sede, nombre=f'Sala {primera + i}') for i in range(n)]
        for u in creadas:
            Ubicacion.objects.filter(pk=u.pk).update(nombre=f'{u.nombre} / A')
            u.refresh_from_db()
        return creadas

    def test_con_su_texto(self):
        mal = Ubicacion.objects.create(sede=self.d.sede, nombre='Sala A')
        a_un_lado = Ubicacion.objects.create(sede=self.d.sede, padre=self.d.cpd, nombre='Sala B')
        Ubicacion.objects.filter(pk=mal.pk).update(nombre='Sala A / B')
        Ubicacion.objects.filter(pk=a_un_lado.pk).update(nombre='Sala /B')
        pegada = Ubicacion.objects.create(sede=self.d.sede, nombre='Sala E/S')     # pegada, es parte del nombre
        textos = dict(self.funcion())
        self.assertEqual(set(textos), {mal, a_un_lado})
        self.assertEqual(textos[mal], 'Su nombre «Sala A / B» (en Sede central) lleva «/», que en las plantillas '
                                      'separa cada nivel de la ruta («Edificio B / Planta 1»): cámbiala por un guion.')
        self.assertNotIn(pegada, textos)
        self.assertNotIn(self.d.cpd, textos)
        # lo que sale es lo que Ubicacion.clean no deja guardar
        for u in (mal, a_un_lado):
            u.refresh_from_db()
            with self.assertRaises(ValidationError):
                u.clean()
        pegada.clean()
        # corregida, deja de salir
        mal.nombre = 'Sala A - B'
        mal.full_clean()
        mal.save()
        self.assertEqual([u for u, _ in self.funcion()], [a_un_lado])
