"""
Pruebas de las ubicaciones: una ubicación dentro de otra (de la misma sede y sin dar la vuelta sobre sí misma) y
el nombre único entre sus hermanas (un «Armario 1» en cada planta).
"""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .models import Sede, Ubicacion


class Ubicaciones(PruebaWeb):
    def test_dentro_de_otra(self):
        d = self.d
        rack = Ubicacion.objects.create(sede=d.sede, padre=d.cpd, nombre='Rack 1')
        cpd = Ubicacion.objects.get(pk=d.cpd.pk)
        cpd.padre = rack                                   # el CPD dentro de su propio rack: no
        with self.assertRaisesMessage(ValidationError, 'dentro de sí misma'):
            cpd.clean()
        with self.assertRaisesMessage(ValidationError, 'misma sede'):
            Ubicacion(sede=Sede.objects.create(nombre='Otra sede'), padre=d.cpd, nombre='Sala').clean()
        Ubicacion(sede=d.sede, padre=d.cpd, nombre='Sala').clean()       # en la misma sede: bien

    def test_nombre_unico_entre_hermanas(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Ubicacion.objects.create(sede=self.d.sede, nombre='CPD')
        Ubicacion.objects.create(sede=Sede.objects.create(nombre='Otra sede'), nombre='CPD')   # en otra sede, sí
        # un «Armario 1» en cada planta de la misma sede, pero no dos en la misma
        plantas = [Ubicacion.objects.create(sede=self.d.sede, nombre=f'Planta {n}') for n in (1, 2)]
        for planta in plantas:
            Ubicacion.objects.create(sede=self.d.sede, padre=planta, nombre='Armario 1')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Ubicacion.objects.create(sede=self.d.sede, padre=plantas[0], nombre='Armario 1')

    def test_formulario_y_textos(self):
        r = self.client.post(url_de(Ubicacion, 'nuevo'), {'sede': self.d.sede.pk, 'nombre': 'CPD', 'estado': 'activa'})
        self.assertContains(r, 'Ya hay una ubicación con ese nombre dentro de «Sede central».')
        self.assertEqual((str(self.d.cpd), self.d.sede.color_estado()), ('CPD', 'green'))
