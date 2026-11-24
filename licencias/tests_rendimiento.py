"""
Rendimiento de las licencias: la lista (con sus puestos usados), la de asignaciones y la ficha de una licencia hacen
las mismas consultas con N filas que con 3N.
"""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from maquinas.models import Maquina
from nucleo.pruebas import ConsultasFijas
from personas.models import Contacto

from .models import AsignacionLicencia, Licencia


class Paginas(ConsultasFijas):
    def crea(self, desde, cuantas, licencia=None):
        """Licencias asignadas a una persona y a una máquina (o esas asignaciones de `licencia`)."""
        d = self.d
        for i in range(desde, desde + cuantas):
            lic = licencia or Licencia.objects.create(producto=f'Producto {i}', fabricante=d.dell, responsable=d.lucia,
                                                      puestos=1, caducidad=timezone.localdate() + timedelta(days=i))
            persona = Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}')
            AsignacionLicencia.objects.create(licencia=lic, contacto=persona)
            maquina = Maquina.objects.create(nombre=f'PC-{i}', categoria=d.categorias['Sobremesa'])
            AsignacionLicencia.objects.create(licencia=lic, maquina=maquina)

    def test_listas(self):
        self.no_crecen([reverse('licencias:licencia_lista'), reverse('licencias:licencia_lista') + '?situacion=renovar',
                        reverse('licencias:licencia_lista') + '?sort=puestos',
                        reverse('licencias:asignacionlicencia_lista'),
                        reverse('licencias:asignacionlicencia_lista') + '?sort=destino'], self.crea)

    def test_exportar(self):
        self.no_crecen([reverse('licencias:licencia_exportar') + '?formato=csv',
                        reverse('licencias:licencia_exportar') + '?formato=xlsx',
                        reverse('licencias:asignacionlicencia_exportar') + '?formato=csv'], self.crea)

    def test_ficha_de_una_licencia_muy_asignada(self):
        lic = self.d.licencia_perpetua
        self.no_crecen([lic.get_absolute_url(), reverse('licencias:asignacionlicencia_lista') + f'?licencia={lic.pk}'],
                       lambda desde, cuantas: self.crea(desde, cuantas, licencia=lic))
