"""
Rendimiento de lo común: el menú (una opción por categoría y por segmento), la búsqueda, el registro de cambios y la
página de importar hacen las mismas consultas con N filas que con 3N; y lo que se lee una vez por petición
(peticion.py) se vuelve a leer si cambia y no se guarda fuera de una petición.
"""
import ipaddress

from django.test import RequestFactory, TestCase
from django.urls import reverse

from maquinas.models import CategoriaMaquina, Maquina
from red.models import DireccionIP, Segmento

from .ajustes import usa_vrf
from .models import Ajustes, CampoPersonalizado
from .peticion import PorPeticion, campos_personalizados, categorias
from .pruebas import ConsultasFijas


class Paginas(ConsultasFijas):
    def crea(self, desde, cuantas):
        """Categorías y segmentos (cada uno, una opción del menú), máquinas e IPs que encuentra la búsqueda y sus altas
        en el registro de cambios."""
        for i in range(desde, desde + cuantas):
            categoria = CategoriaMaquina.objects.create(nombre=f'Categoría {i}', tipo=('usuario', 'servidor')[i % 2])
            m = Maquina.objects.create(nombre=f'equipo-buscado-{i}', categoria=categoria, cluster=self.d.cluster)
            Segmento.objects.create(red=ipaddress.ip_network(f'10.50.{i}.0/24'), descripcion=f'Buscado {i}')
            DireccionIP.objects.create(direccion=ipaddress.ip_interface(f'10.50.{i}.10/24'), maquina=m,
                                       descripcion=f'IP buscada {i}')

    def test_menu_busqueda_y_registro(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        self.no_crecen([reverse('red:vrf_lista'), reverse('buscar') + '?q=buscad', reverse('buscar') + '?q=10.50',
                        reverse('nucleo:registro'), reverse('nucleo:registro') + '?tipo=maquinas.maquina',
                        reverse('importacion:inicio'), reverse('importacion:plantilla', args=['categoria-sobremesa'])],
                       self.crea)

    def test_campos_personalizados_en_la_lista(self):
        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre=f'Campo {i}', en_lista=True,
                                                  filtrable=True)
                Maquina.objects.create(nombre=f'equipo-{i}', campos_extra={f'campo_{i}': 'algo'})
        self.no_crecen([reverse('maquinas:maquina_lista'), reverse('maquinas:maquina_lista') + '?q=equipo'], crea)


class UnaVezPorPeticion(TestCase):
    """Lo que se lee una vez por petición: dentro de una, si se guarda, se vuelve a leer; fuera, siempre se lee."""

    def test_lo_que_cambia_en_la_misma_peticion_se_ve(self):
        def vista(request):
            antes = usa_vrf(), len(categorias()), len(campos_personalizados('maquinas.Maquina'))
            ajustes = Ajustes.actuales()
            ajustes.usa_vrf = not antes[0]
            ajustes.save()
            CategoriaMaquina.objects.create(nombre='Nueva', tipo='usuario')
            CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Nuevo')
            return antes, (usa_vrf(), len(categorias()), len(campos_personalizados('maquinas.Maquina')))
        antes, despues = PorPeticion(vista)(RequestFactory().get('/'))
        self.assertEqual(despues, (not antes[0], antes[1] + 1, antes[2] + 1))

    def test_dentro_de_una_peticion_se_lee_una_vez(self):
        def vista(request):
            usa_vrf()
            categorias()
            campos_personalizados()
            with self.assertNumQueries(0):
                usa_vrf()
                categorias()
                campos_personalizados()
                campos_personalizados()
        PorPeticion(vista)(RequestFactory().get('/'))

    def test_fuera_de_una_peticion_no_se_guarda(self):
        antes = usa_vrf()
        Ajustes.objects.filter(pk=1).update(usa_vrf=not antes)        # sin señales: no avisa a nadie
        self.assertEqual(usa_vrf(), not antes)
