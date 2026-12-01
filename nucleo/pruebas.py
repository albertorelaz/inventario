"""
Ayudas para las pruebas automáticas (`manage.py test`).

- Datos: unos datos de ejemplo pequeños pero completos: una red con su rango DHCP, un ESXi con una VM, un PC con
  su usuaria, aplicaciones, licencias, certificados, periféricos, un puerto de red, algo del escáner (un aviso,
  un avistamiento) y un perfil de acceso.
  Todo es inventado (nombres, MACs, IPs, dominios example.org): aquí no va ningún dato de verdad.
- PruebaWeb: clase base con esos datos y un superusuario ya dentro de la aplicación.
Las pruebas usan una base de datos propia que Django crea y borra (test_inventario): nunca tocan la de verdad.
"""
import io
import ipaddress
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta

import pghistory
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone


def red(texto):
    return ipaddress.ip_network(texto)


def inet(texto):
    return ipaddress.ip_interface(texto)


class Datos:
    """Crea los datos de ejemplo y los deja como atributos (self.pc, self.segmento, self.licencia_caducada...)."""

    def __init__(self):
        with pghistory.context(usuario='Pruebas', motivo='Datos de ejemplo'):
            self._ubicaciones()
            self._proveedores()
            self._maquinas()
            self._red()
            self._personas()
            self._aplicaciones()
            self._licencias()
            self._certificados()
            self._perifericos()
            self._conexiones()
            self._escaner()
            self._descubrimiento()

    def _ubicaciones(self):
        from nucleo.models import Etiqueta
        from ubicaciones.models import Sede, Ubicacion
        self.sede = Sede.objects.create(nombre='Sede central')
        self.cpd = Ubicacion.objects.create(sede=self.sede, nombre='CPD')
        self.etiqueta = Etiqueta.objects.create(nombre='Informática', color='2196f3')

    def _proveedores(self):
        from nucleo.models import Proveedor
        self.proveedor = Proveedor.objects.create(nombre='Soporte Ejemplo S.L.', tipo=['distribuidor', 'soporte'],
                                                  web='https://soporte.example.org', soporte='soporte@example.org',
                                                  num_cliente='CLI-004512')

    def _maquinas(self):
        from maquinas.models import CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo, SistemaOperativo
        # fabricantes y modelos inventados; los atributos conservan su nombre (d.dell, d.lenovo...)
        self.dell = Fabricante.objects.create(nombre='Globex')
        self.lenovo = Fabricante.objects.create(nombre='Initech')
        self.modelo_pc = Modelo.objects.create(fabricante=self.dell, nombre='Sobremesa GX-7010')
        self.modelo_monitor = Modelo.objects.create(fabricante=self.lenovo, nombre='Monitor IN-24')
        # el catálogo de sistemas operativos (con su nombre real)
        self.debian = SistemaOperativo.objects.create(nombre='Debian 13', familia='linux', version='13',
                                                      textos='Debian GNU/Linux 13')
        # las categorías por defecto las crea una migración
        self.categorias = {c.nombre: c for c in CategoriaMaquina.objects.filter(
            nombre__in=('Servidor', 'Hipervisor', 'Sobremesa', 'VDI', 'Surface', 'Firewall', 'Portátil'))}
        self.cluster = Cluster.objects.create(nombre='VMware Pruebas', plataforma='vmware', sede=self.sede)
        self.esxi = Maquina.objects.create(nombre='esxi01', tipo='fisica', categoria=self.categorias['Hipervisor'],
                                           cluster=self.cluster, sede=self.sede, ubicacion=self.cpd,
                                           modelo=self.modelo_pc, memoria_mb=256 * 1024, num_serie='SERIE-0001')
        self.vm = Maquina.objects.create(nombre='srv-web', tipo='virtual', categoria=self.categorias['Servidor'],
                                         cluster=self.cluster, host=self.esxi, cpu=4, memoria_mb=8192,
                                         usuario_admin='administrador', sistema_operativo=self.debian)
        self.pc = Maquina.objects.create(nombre='OFICINAPC042', tipo='fisica', categoria=self.categorias['Sobremesa'],
                                         sede=self.sede, modelo=self.modelo_pc, num_inventario='INV-0042')
        self.pc.etiquetas.add(self.etiqueta)

    def _red(self):
        from maquinas.models import MAC
        from red.models import VRF, DireccionIP, Rango, Segmento
        self.vrf = VRF.objects.create(nombre='Gestión', rd='65000:1')
        # contenedor: contiene otros segmentos (se calcula)
        self.contenedor = Segmento.objects.create(red=red('10.20.0.0/16'), descripcion='Toda la sede', en_menu=False)
        self.segmento = Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True, descripcion='Red principal',
                                                sede=self.sede, vlan=1)
        self.segmento_sin = Segmento.objects.create(red=red('192.168.50.0/24'), escanear=False,
                                                    descripcion='Sin cobertura del escáner')
        self.dhcp = Rango.objects.create(inicio=inet('10.20.1.241/23'), fin=inet('10.20.1.254/23'), uso='dhcp',
                                         descripcion='DHCP dinámico')

        self.mac_pc = MAC.objects.create(direccion='02:AA:BB:CC:DD:01', maquina=self.pc)
        self.ip_pc = DireccionIP.objects.create(direccion=inet('10.20.0.171/23'), maquina=self.pc,
                                                nombre_dns='oficinapc042', estado='asignada',
                                                ultima_respuesta=timezone.now() - timedelta(hours=1),
                                                mac_vista='02:aa:bb:cc:dd:01', visto_por='arp')

        self.mac_vm = MAC.objects.create(direccion='02:aa:bb:cc:dd:02', maquina=self.vm)
        self.ip_vm = DireccionIP.objects.create(direccion=inet('10.20.0.145/23'), maquina=self.vm,
                                                estado='asignada')
        self.vm.ip_principal = self.ip_vm
        self.vm.save()

        self.ip_revisar = DireccionIP.objects.create(direccion=inet('10.20.0.200/23'), estado='revisar',
                                                     descripcion='Detectada por el escáner')
        self.ip_candidata = DireccionIP.objects.create(direccion=inet('10.20.1.10/23'), estado='candidata',
                                                       reserva_nombre='IMPRESORA-01', reserva_mac='02:AA:BB:CC:DD:99')
        # la misma dirección que la del PC, pero en otro VRF: se permite
        self.ip_vrf = DireccionIP.objects.create(direccion=inet('10.20.0.171/23'), vrf=self.vrf, estado='reservada')

    def _personas(self):
        from personas.models import Contacto, GrupoContactos
        self.grupo = GrupoContactos.objects.create(nombre='Unidad de Pruebas')
        self.lucia = Contacto.objects.create(nombre='Lucía Pruebas', login='lucia.pruebas',
                                             correo='lucia.pruebas@example.org')
        self.lucia.grupos.add(self.grupo)
        self.inigo = Contacto.objects.create(nombre='Íñigo Ejemplo', login='inigo.ejemplo')
        # la responsable de su PC (la que era su usuaria)
        self.pc.responsable = self.lucia
        self.pc.save(update_fields=['responsable'])

    def _aplicaciones(self):
        from aplicaciones.models import Aplicacion, Despliegue
        self.wiki = Aplicacion.objects.create(nombre='WIKI', criticidad='media', url='https://wiki.example.org',
                                              responsable=self.lucia)
        self.portal = Aplicacion.objects.create(nombre='PORTAL', criticidad='alta')
        self.portal.depende_de.add(self.wiki)
        self.despliegue = Despliegue.objects.create(aplicacion=self.wiki, maquina=self.vm, funcion='Frontal web',
                                                    puerto=443)
        # el catálogo del software y lo instalado en la VM
        from aplicaciones.models import Software, SoftwareInstalado
        self.tomcat = Software.objects.create(nombre='Tomcat', version='9.0.85')
        self.software_vm = SoftwareInstalado.objects.create(maquina=self.vm, software=self.tomcat)

    def _licencias(self):
        from licencias.models import AsignacionLicencia, Licencia
        hoy = timezone.localdate()
        self.licencia_caducada = Licencia.objects.create(producto='FortiGuard UTP', puestos=1,
                                                         caducidad=hoy - timedelta(days=55), contrato='EXP-0001')
        self.licencia_pronto = Licencia.objects.create(producto='Ofimática Pruebas E3', puestos=1, fabricante=self.dell,
                                                       inicio=hoy - timedelta(days=300), caducidad=hoy + timedelta(days=30),
                                                       responsable=self.lucia)
        self.licencia_perpetua = Licencia.objects.create(producto='Visio 2021', tipo='perpetua')
        # dos asignaciones para un solo puesto: "pasada" (sale en rojo)
        self.asig_licencia = AsignacionLicencia.objects.create(licencia=self.licencia_pronto, contacto=self.lucia)
        AsignacionLicencia.objects.create(licencia=self.licencia_pronto, maquina=self.pc)
        AsignacionLicencia.objects.create(licencia=self.licencia_caducada, maquina=self.vm)

    def _certificados(self):
        from certificados.models import Certificado
        hoy = timezone.localdate()
        self.certificado = Certificado.objects.create(nombre_comun='web.example.org',
                                                      otros_nombres=['intranet-antigua.example.org', '10.20.0.145'],
                                                      emisor='CA de pruebas', caducidad=hoy + timedelta(days=3650))
        self.certificado.maquinas.add(self.vm)
        self.certificado.aplicaciones.add(self.wiki)
        self.certificado_pronto = Certificado.objects.create(nombre_comun='intranet.example.org', emisor='CA de pruebas',
                                                             caducidad=hoy + timedelta(days=10))

    def _perifericos(self):
        from perifericos import pantalla
        from perifericos.models import Periferico, TipoPeriferico
        # los tipos con los que empieza toda instalación (perifericos 0004)
        self.tipo_monitor = TipoPeriferico.objects.get(nombre='Monitor')
        self.tipo_camara = TipoPeriferico.objects.get(nombre='Cámara')
        # la pantalla y las conexiones, campos personalizados como los crea la migración (perifericos.pantalla)
        self.campos_pantalla = pantalla.campos(self.tipo_monitor)
        self.monitor = Periferico.objects.create(
            tipo=self.tipo_monitor, modelo=self.modelo_monitor, num_inventario='MON-0001', responsable=self.lucia,
            campos_extra=pantalla.valores(self.campos_pantalla, pulgadas='24', resolucion='1920×1080',
                                          conexiones='HDMI, DisplayPort'))
        self.camara = Periferico.objects.create(tipo=self.tipo_camara, estado='almacen', num_serie='CAM-0077',
                                                ubicacion=self.cpd)

    def _conexiones(self):
        from conexiones.models import PuertoRed
        # un puerto escrito a mano en el hipervisor (cualquier máquina puede tener puertos)
        self.puerto_esxi = PuertoRed.objects.create(maquina=self.esxi, puerto='vmnic0', estado='conectado',
                                                    velocidad=10000, modo='troncal', vlans_permitidas=[1, 10, 20])

    def _escaner(self):
        from escaner.models import Aviso, Avistamiento, EstadoSegmento
        from nucleo.models import Nota
        ahora = timezone.now()
        self.aviso = Aviso.objects.create(tipo='B', ip='10.20.0.200', mac='02:aa:bb:cc:dd:50',
                                          texto='Responde 10.20.0.200 y no estaba registrada.')
        self.avistamiento = Avistamiento.objects.create(ip='10.20.0.171', mac='02:aa:bb:cc:dd:01', metodo='ARP',
                                                        desde=ahora - timedelta(days=2), hasta=ahora)
        self.estado_segmento = EstadoSegmento.objects.create(segmento=self.segmento, metodo='arp', respuestas=400,
                                                             ultimo_ok=ahora, ultimo_intento=ahora,
                                                             cobertura_desde=ahora - timedelta(days=60))
        self.nota = Nota.objects.create(objeto=self.pc, texto='Cambiado el disco', autor='Pruebas')

    def _descubrimiento(self):
        from descubrimiento.models import PerfilAcceso
        # SNMP v3 sin autenticación: sin claves, que necesitarían la clave de cifrado del .env
        self.perfil = PerfilAcceso.objects.create(nombre='Switches de planta', tipo='snmp_v3', usuario='lector')


@override_settings(SECURE_SSL_REDIRECT=False)
class PruebaWeb(TestCase):
    """Datos de ejemplo + un superusuario dentro de la aplicación (sin contraseña: entra con force_login)."""

    @classmethod
    def setUpTestData(cls):
        cls.d = Datos()
        cls.admin = get_user_model().objects.create_superuser('admin', '', None, first_name='Admin')

    def setUp(self):
        self.client.force_login(self.admin)

    def abre(self, url, codigo=200, **extra):
        """GET de una página comprobando el código de respuesta."""
        respuesta = self.client.get(url, **extra)
        self.assertEqual(respuesta.status_code, codigo, f'{url} -> {respuesta.status_code}')
        return respuesta

    def usuario_con_grupo(self, grupo):
        """Un usuario normal en el grupo "Uso diario" o "Solo lectura" (los crea prepara_grupos)."""
        from django.contrib.auth.models import Group
        from django.core.management import call_command
        call_command('prepara_grupos', stdout=io.StringIO())
        usuario = get_user_model().objects.create_user(grupo.lower().replace(' ', '.'), '', None)
        usuario.groups.add(Group.objects.get(name=grupo))
        return usuario


class ConsultasFijas(PruebaWeb):
    """
    Base de las pruebas de rendimiento (tests_rendimiento.py de cada app): las consultas SQL de una página no crecen
    con las filas que enseña. Cada prueba crea N filas, cuenta las consultas de sus páginas, crea 2N más y vuelve a
    contar: tienen que salir las mismas. No mide tiempos (dependen de la máquina).
    """
    N = 4

    def consultas(self, url):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        self.abre(url)          # la primera vez se leen cosas que luego quedan en memoria (tipos de contenido...)
        with CaptureQueriesContext(connection) as capturadas:
            self.abre(url)
        return len(capturadas.captured_queries)

    def no_crecen(self, urls, crea, n=None):
        """crea(desde, cuantas) da de alta `cuantas` filas numeradas a partir de `desde` (para no repetir nombres)."""
        n = n or self.N
        crea(0, n)
        antes = {url: self.consultas(url) for url in urls}
        crea(n, 2 * n)
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.consultas(url), antes[url], f'{url}: las consultas crecen con las filas')


@contextmanager
def filas_leidas(*tablas):
    """Cuenta las filas que llegan de la base de datos de cada tabla ({tabla: filas}). Contar consultas no basta: una
    sola puede leer la tabla entera y filtrar después en Python."""
    from django.db import connection
    filas = Counter()

    def cuenta(execute, sql, params, many, context):
        resultado = execute(sql, params, many, context)
        for tabla in tablas:
            if f'FROM "{tabla}"' in sql:
                filas[tabla] += max(context['cursor'].rowcount, 0)
        return resultado
    with connection.execute_wrapper(cuenta):
        yield filas
