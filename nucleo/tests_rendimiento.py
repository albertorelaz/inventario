"""
Rendimiento de lo común: el menú (una opción por categoría y por segmento), la búsqueda, el registro de cambios, la
página de importar y la descarga de Exportar a Nagios hacen las mismas consultas con N filas que con 3N; y lo que se
lee una vez por petición (peticion.py) se vuelve a leer si cambia y no se guarda fuera de una petición.
"""
import ipaddress
from datetime import timedelta

from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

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
                        reverse('importacion:inicio'), reverse('importacion:plantilla', args=['maquinas'])],
                       self.crea)

    def test_campos_personalizados_en_la_lista(self):
        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre=f'Campo {i}', en_lista=True,
                                                  filtrable=True)
                Maquina.objects.create(nombre=f'equipo-{i}', campos_extra={f'campo_{i}': 'algo'})
        self.no_crecen([reverse('maquinas:maquina_lista'), reverse('maquinas:maquina_lista') + '?q=equipo'], crea)

    def test_exportar_a_nagios(self):
        """El .zip de Exportar a Nagios: las mismas consultas con N switches, servidores, webs y certificados que con
        3N."""
        from aplicaciones.models import Aplicacion, Despliegue
        from certificados.models import Certificado
        from conexiones.models import Enlace, MacVista, PuertoRed
        from descubrimiento.models import PerfilAcceso
        from maquinas.models import MAC
        from red.models import PuertoAbierto
        switch, servidor = (CategoriaMaquina.objects.get(nombre=n) for n in ('Switch', 'Servidor'))

        def con_ip(nombre, categoria, ip):
            m = Maquina.objects.create(nombre=nombre, categoria=categoria)
            m.ip_principal = DireccionIP.objects.create(direccion=ipaddress.ip_interface(ip), maquina=m)
            m.save()
            return m

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                sw = con_ip(f'sw-planta-{i}', switch, f'192.0.2.{10 + i}/24')
                srv = con_ip(f'servidor-ejemplo-{i}', servidor, f'198.51.100.{10 + i}/24')
                for puerto in (22, 443):
                    PuertoAbierto.objects.create(ip=srv.ip_principal, puerto=puerto, estado='confirmado')
                mac = MAC.objects.create(direccion=f'00:00:5e:00:53:{i:02x}', maquina=srv)
                MacVista.objects.create(switch=sw, puerto=PuertoRed.objects.create(maquina=sw, puerto='Gi1/0/1'),
                                        mac=mac.direccion, origen='snmp')
                Enlace.objects.create(equipo_a=sw, equipo_b=srv)
                web = Aplicacion.objects.create(nombre=f'Web de ejemplo {i}',
                                                url=f'https://web-ejemplo-{i}.example.org/')
                Despliegue.objects.create(aplicacion=web, maquina=srv, puerto=8443)
                certificado = Certificado.objects.create(nombre_comun=f'web-ejemplo-{i}.example.org',
                                                         caducidad=timezone.localdate() + timedelta(days=200))
                certificado.maquinas.add(srv)
                sw.perfil_de_acceso = PerfilAcceso.objects.create(nombre=f'Perfil de ejemplo {i}', tipo='snmp_v2c')
                sw.save()
        def consultas():
            # la descarga va por POST; la primera vez se leen cosas que luego quedan en memoria
            self.client.post(reverse('nucleo:nagios_descargar'))
            with CaptureQueriesContext(connection) as capturadas:
                self.assertEqual(self.client.post(reverse('nucleo:nagios_descargar')).status_code, 200)
            return len(capturadas.captured_queries)

        with self.assertLogs('nucleo.auditoria', 'INFO'):     # cada descarga, una línea
            crea(0, self.N)
            antes = consultas()
            crea(self.N, 2 * self.N)
            self.assertEqual(consultas(), antes, 'Exportar a Nagios: las consultas crecen con las filas')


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
