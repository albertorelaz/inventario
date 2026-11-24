"""
Rendimiento de los certificados: la lista (con sus máquinas) y la ficha de un certificado instalado en muchas
máquinas hacen las mismas consultas con N filas que con 3N.
"""
import ipaddress
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion
from maquinas.models import Maquina
from nucleo.pruebas import ConsultasFijas
from red.models import DireccionIP

from .models import Certificado


class Paginas(ConsultasFijas):
    def crea(self, desde, cuantas, certificado=None):
        """Certificados instalados en una máquina (con su IP principal) y usados por una aplicación."""
        d = self.d
        for i in range(desde, desde + cuantas):
            c = certificado or Certificado.objects.create(nombre_comun=f'web{i}.example.org', responsable=d.lucia,
                                                          caducidad=timezone.localdate() + timedelta(days=30 + i))
            m = Maquina.objects.create(nombre=f'srv-{i}', tipo='virtual', categoria=d.categorias['Servidor'])
            m.ip_principal = DireccionIP.objects.create(direccion=ipaddress.ip_interface(f'10.20.0.{20 + i}/23'), maquina=m)
            m.save()
            c.maquinas.add(m)
            c.aplicaciones.add(Aplicacion.objects.create(nombre=f'APP{i}'))
            c.etiquetas.add(d.etiqueta)

    def test_lista(self):
        lista = reverse('certificados:certificado_lista')
        self.no_crecen([lista, f'{lista}?situacion=renovar', f'{lista}?sort=-caducidad'], self.crea)

    def test_exportar(self):
        exportar = reverse('certificados:certificado_exportar')
        self.no_crecen([f'{exportar}?formato=csv', f'{exportar}?formato=xlsx'], self.crea)

    def test_ficha_de_un_certificado_en_muchas_maquinas(self):
        c = self.d.certificado
        self.no_crecen([c.get_absolute_url(), reverse('certificados:certificado_historial', args=[c.pk])],
                       lambda desde, cuantas: self.crea(desde, cuantas, certificado=c))
