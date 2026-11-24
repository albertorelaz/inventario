"""
Rendimiento de las aplicaciones: la lista (con sus servidores), la de despliegues y la ficha de una aplicación
desplegada en muchas máquinas hacen las mismas consultas con N filas que con 3N.
"""
import ipaddress

from django.urls import reverse

from maquinas.models import Maquina
from nucleo.pruebas import ConsultasFijas
from red.models import DireccionIP

from .models import Aplicacion, Despliegue


class Paginas(ConsultasFijas):
    def crea(self, desde, cuantas, aplicacion=None):
        """Aplicaciones desplegadas en un servidor con su IP principal (o esos despliegues de `aplicacion`)."""
        d = self.d
        for i in range(desde, desde + cuantas):
            app = aplicacion or Aplicacion.objects.create(nombre=f'APP{i}', criticidad='alta', responsable=d.lucia)
            if aplicacion is None:
                app.depende_de.add(d.wiki)
            m = Maquina.objects.create(nombre=f'srv-{i}', tipo='virtual', categoria=d.categorias['Servidor'])
            m.ip_principal = DireccionIP.objects.create(direccion=ipaddress.ip_interface(f'10.20.0.{20 + i}/23'), maquina=m)
            m.save()
            Despliegue.objects.create(aplicacion=app, maquina=m, funcion='Backend', puerto=8000 + i)

    def test_listas(self):
        self.no_crecen([reverse('aplicaciones:aplicacion_lista'), reverse('aplicaciones:aplicacion_lista') + '?criticidad=alta',
                        reverse('aplicaciones:despliegue_lista'), reverse('aplicaciones:despliegue_lista') + '?sort=maquina'],
                       self.crea)

    def test_exportar(self):
        self.no_crecen([reverse('aplicaciones:aplicacion_exportar') + '?formato=csv',
                        reverse('aplicaciones:despliegue_exportar') + '?formato=csv'], self.crea)

    def test_ficha_de_una_aplicacion_en_muchos_servidores(self):
        wiki = self.d.wiki
        self.no_crecen([wiki.get_absolute_url(), reverse('aplicaciones:despliegue_lista') + f'?aplicacion={wiki.pk}'],
                       lambda desde, cuantas: self.crea(desde, cuantas, aplicacion=wiki))
