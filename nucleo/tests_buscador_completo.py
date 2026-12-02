"""
El buscador de arriba busca en cada tabla al menos lo que busca «Buscar» de su lista (el mismo FilterSet:
FiltroBase.busqueda), con lo suyo de más; las dos encuentran el texto junto, sin espacios, guiones, guiones bajos,
puntos ni barras («zentrogate» encuentra «Zentro Gate 200F» y «sw core», «SW-CORE»), con cada palabra en algún campo
y sin mirar nunca un secreto. Cada tabla, solo a quien puede verla, y con las mismas consultas aunque haya más filas.
Todo inventado: nombres con «qz», modelos de un fabricante imaginario, IPs privadas y MACs 02:...
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils import timezone
from django.utils.text import capfirst

from aplicaciones.models import Aplicacion, Despliegue, Software
from certificados.models import Certificado
from conexiones.models import MacVista, PuertoRed
from descubrimiento.models import EquipoDescubierto
from licencias.models import Licencia
from maquinas.models import MAC, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo, SistemaOperativo
from perifericos.models import Periferico, TipoPeriferico
from personas.models import Contacto, GrupoContactos
from prestamos.models import LineaMovil, Prestamo
from red.models import DireccionIP, Rango, Segmento
from ubicaciones.models import Sede, Ubicacion

from .ficha import url_de
from .filtros import FiltroBase, junto
from .models import Etiqueta, Proveedor
from .pruebas import ConsultasFijas, PruebaWeb, inet, red
from .rutas import FILTROS

# los campos que guardan un secreto o dicen dónde está: ninguna búsqueda los mira
SECRETOS = {'donde_clave', 'comunidad', 'clave_autenticacion', 'clave_cifrado', 'password', 'clave'}


def grupo_de(respuesta, modelo, titulo=None):
    """Las URLs de las filas del grupo de esa tabla en el buscador de arriba (vacío si no sale)."""
    titulo = titulo or capfirst(modelo._meta.verbose_name_plural)
    return {f['url'] for g in respuesta.context['grupos'] if g['titulo'] == titulo for f in g['filas']}


class ConDatos(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.etiqueta = Etiqueta.objects.create(nombre='Qzetiqueta')
        cls.sede = Sede.objects.create(nombre='Qzsede Norte', codigo='QZN', direccion='Calle Qzcalle 7')
        cls.edificio = Ubicacion.objects.create(sede=cls.sede, nombre='Qzedificio')
        cls.sala = Ubicacion.objects.create(sede=cls.sede, padre=cls.edificio, nombre='Qzsala')
        cls.direccion = GrupoContactos.objects.create(nombre='Qzdireccion')
        cls.departamento = GrupoContactos.objects.create(nombre='Qzdepartamento', padre=cls.direccion)
        cls.fabricante = Fabricante.objects.create(nombre='Qzfabricante', textos='Qztextofab')
        cls.sistema = SistemaOperativo.objects.create(nombre='Qzsistema', familia='linux', version='qzv31')
        cls.categoria = CategoriaMaquina.objects.create(nombre='Qzcategoria', tipo='dispositivo',
                                                        descripcion='Qzdescripcat')
        cls.proveedor = Proveedor.objects.create(nombre='Qzproveedor', web='https://qzweb.example.org')
        cls.responsable = Contacto.objects.create(
            nombre='Qzresponsable Ruiz', login='qzresplogin', correo='qzrespcorreo@example.org', codigo='QZC-881',
            telefono='+34 600 771 234', cargo='Qzcargo')
        cls.responsable.grupos.add(cls.departamento)
        cls.cluster = Cluster.objects.create(nombre='Qzcluster', plataforma='vmware')
        cls.cluster.etiquetas.add(cls.etiqueta)
        # una virtual alojada va en el clúster de su anfitrión
        cls.anfitrion = Maquina.objects.create(nombre='qzanfitrion', categoria=d.categorias['Hipervisor'],
                                               cluster=cls.cluster)
        cls.modelo = Modelo.objects.create(fabricante=cls.fabricante, nombre='Zentro Gate 200F',
                                           part_number='ZG-200F-QZ')
        cls.maquina = Maquina.objects.create(
            nombre='qz-maquina-uno', tipo='virtual', categoria=cls.categoria, sistema_operativo=cls.sistema,
            responsable=cls.responsable, proveedor=cls.proveedor, departamento=cls.departamento, ubicacion=cls.sala,
            cluster=cls.cluster, host=cls.anfitrion, modelo=cls.modelo, num_serie='QZSERIE-01')
        cls.maquina.etiquetas.add(cls.etiqueta)
        # sin separadores en el nombre del modelo: «zentro wall», «zentro-wall»... la encuentran
        cls.muro = Maquina.objects.create(
            nombre='qz-perimetro-b', categoria=d.categorias['Firewall'],
            modelo=Modelo.objects.create(fabricante=cls.fabricante, nombre='ZentroWall 400E'))
        cls.dos = Maquina.objects.create(nombre='qz-maquina-dos', categoria=cls.categoria, sede=cls.sede)
        cls.nucleo = Maquina.objects.create(nombre='SW-CORE', categoria=d.categorias['Firewall'])
        # un nº de serie con las cifras de un principio de IP: buscar la IP no lo encuentra «junto»
        cls.serie_ip = Maquina.objects.create(nombre='qz-serie-ip', num_serie='SN107730')
        cls.ip = DireccionIP.objects.create(direccion=inet('10.77.3.5/16'), maquina=cls.maquina, nombre_dns='qzdns',
                                            estado='asignada', mac_vista='02:77:66:55:44:33')
        cls.ip.etiquetas.add(cls.etiqueta)
        cls.mac = MAC.objects.create(direccion='02:77:66:55:44:33', maquina=cls.maquina, descripcion='Qztarjeta')
        cls.segmento = Segmento.objects.create(red=red('10.77.0.0/16'), vlan=3077, descripcion='Qzsegmento')
        cls.rango = Rango.objects.create(inicio=inet('10.77.9.1/16'), fin=inet('10.77.9.50/16'), uso='dhcp',
                                         servidor_dhcp=cls.maquina, descripcion='Qzrango')
        cls.aplicacion = Aplicacion.objects.create(nombre='Qzapp', proveedor=cls.proveedor)
        Despliegue.objects.create(aplicacion=cls.aplicacion, maquina=cls.maquina, funcion='Frontal')
        cls.software = Software.objects.create(nombre='Qzsoft', version='5.77-qzv', fabricante=cls.fabricante)
        cls.licencia = Licencia.objects.create(producto='Qzlicencia', fabricante=cls.fabricante,
                                               donde_clave='Qzsecreto en la caja', comentarios='qzcomentariolic')
        cls.certificado = Certificado.objects.create(
            nombre_comun='qzcert.example.org', otros_nombres=['qzsan.example.org'], emisor='Qzemisor',
            contrato='QZCONTRATO-9', donde_clave='Qzsecreto en el servidor',
            caducidad=timezone.localdate() + timedelta(days=100))
        cls.tipo = TipoPeriferico.objects.create(nombre='Qztipo', nombre_plural='Qztipos')
        cls.periferico = Periferico.objects.create(
            tipo=cls.tipo, num_serie='QZPER-1', responsable=cls.responsable, conectado_a=cls.maquina,
            ubicacion=cls.sala, departamento=cls.departamento,
            modelo=Modelo.objects.create(fabricante=cls.fabricante, nombre='Qzpantalla', part_number='QZP-24'))
        cls.movil = Maquina.objects.create(nombre='qz-movil', categoria=cls.categoria, imei='359000000000017')
        cls.linea = LineaMovil.objects.create(numero='+34600770001', iccid='8934000000000000017', dispositivo=cls.movil,
                                              persona=cls.responsable, tarifa='Qztarifa', operador=cls.proveedor)
        cls.prestamo = Prestamo.objects.create(maquina=cls.movil, persona=d.inigo)
        cls.acceso = Acceso.objects.create(maquina=cls.maquina, tipo='web', direccion='https://qzpanel.example.org:8443')
        cls.descubierto = EquipoDescubierto.objects.create(mac='02:77:00:00:00:99', fuente='escaner',
                                                           nombre='qzdescubierto', modelo_detectado='Qzdetectado X1')
        cls.puerto = PuertoRed.objects.create(maquina=cls.maquina, puerto='qzeth0/7', descripcion='Qzenlace planta')
        cls.vista = MacVista.objects.create(switch=cls.anfitrion, mac='02:77:66:55:44:33', vlan=3077)

    def busca(self, q, usuario=None):
        if usuario is not None:
            self.client.force_login(usuario)
        return self.abre(reverse('buscar'), data={'q': q})

    def arriba(self, q, modelo, titulo=None):
        return grupo_de(self.busca(q), modelo, titulo)

    def en_la_lista(self, q, modelo):
        """Lo que encuentra «Buscar» de la lista de esa tabla (todas: también las retiradas o las de baja)."""
        consulta = FILTROS[modelo].busqueda(modelo.objects.all(), q)
        return {o.get_absolute_url() for o in consulta}


class CadaCampo(ConDatos):
    def casos(self):
        """(tabla, fila, lo que se busca): cada fila se encuentra por cada uno de esos campos."""
        return [
            (Maquina, self.maquina, ['qzsistema', 'qzv31', 'qzresplogin', 'qzrespcorreo', 'QZC-881', 'qzresponsable',
                                     'qzcategoria', 'qzproveedor', 'qzdepartamento', 'qzsala', 'qzedificio', 'qzsede',
                                     'qzcluster', 'qzanfitrion', 'qzetiqueta', '10.77.3', '02:77:66:55', 'QZSERIE-01',
                                     'zentro gate', 'ZG-200F-QZ', 'qzfabricante']),
            (Maquina, self.dos, ['qzsede']),
            (DireccionIP, self.ip, ['qz-maquina-uno', 'qzdns', 'qzetiqueta', '10.77.3']),
            (Segmento, self.segmento, ['3077', '10.77.', '10.77.0.0/16', 'qzsegmento', '10.77.3.200']),
            (Contacto, self.responsable, ['qzdepartamento', 'qzcargo', 'QZC-881', '600 771 234', '600771234',
                                          'qzrespcorreo']),
            (GrupoContactos, self.departamento, ['qzdireccion', 'qzdepartamento']),
            (Ubicacion, self.sala, ['qzedificio', 'qzsala']),
            (Sede, self.sede, ['QZN', 'qzcalle']),
            (Aplicacion, self.aplicacion, ['qz-maquina-uno', 'qzproveedor']),
            (Software, self.software, ['5.77-qzv', 'qzfabricante']),
            (Licencia, self.licencia, ['qzfabricante', 'qzcomentariolic']),
            (Certificado, self.certificado, ['QZCONTRATO-9', 'qzsan', 'qzemisor']),
            (Periferico, self.periferico, ['qzfabricante', 'qztipo', 'qzresponsable', 'QZP-24', 'qz-maquina-uno',
                                           'qzsala', 'qzdepartamento']),
            (Prestamo, self.prestamo, ['359000000000017', '600770001', 'qz-movil']),
            (LineaMovil, self.linea, ['359000000000017', 'qzresponsable', 'qztarifa', 'qzproveedor']),
            (Proveedor, self.proveedor, ['qzweb']),
            (Acceso, self.acceso, ['qz-maquina-uno', 'qzpanel']),
            (EquipoDescubierto, self.descubierto, ['qzdescubierto', 'qzdetectado', '02:77:00:00']),
            (MAC, self.mac, ['qz-maquina-uno', 'qztarjeta', '02:77:66:55']),
            (MacVista, self.vista, ['qzanfitrion', '02-77-66-55']),
            (PuertoRed, self.puerto, ['qzeth0/7', 'qzenlace']),
            (Rango, self.rango, ['qz-maquina-uno', 'qzrango']),
            (Cluster, self.cluster, ['qzetiqueta']),
            (CategoriaMaquina, self.categoria, ['qzdescripcat']),
            (Fabricante, self.fabricante, ['qztextofab']),
            (Modelo, self.modelo, ['ZG-200F-QZ', 'qzfabricante']),
            (SistemaOperativo, self.sistema, ['qzv31']),
            (TipoPeriferico, self.tipo, ['qztipos']),
        ]

    def test_arriba_cada_tabla_por_cada_campo(self):
        for modelo, fila, busquedas in self.casos():
            for q in busquedas:
                with self.subTest(tabla=modelo.__name__, q=q):
                    self.assertIn(fila.get_absolute_url(), self.arriba(q, modelo))

    def test_arriba_al_menos_lo_de_la_lista(self):
        """Lo que encuentra «Buscar» de la lista, el buscador de arriba también (hasta su límite)."""
        for modelo, _fila, busquedas in self.casos():
            for q in busquedas:
                if modelo is Segmento and q == '10.77.3.200':
                    continue            # la red que contiene una IP: solo arriba
                with self.subTest(tabla=modelo.__name__, q=q):
                    self.assertLessEqual(self.en_la_lista(q, modelo), self.arriba(q, modelo))

    def test_las_ips_vistas_con_una_mac(self):
        self.assertEqual(self.arriba('02:77:66:55:44', DireccionIP, 'IPs vistas con esa MAC'),
                         {self.ip.get_absolute_url()})


class Separadores(ConDatos):
    def test_da_igual_como_se_separe_en_los_dos_sentidos(self):
        # guardado con espacio («Zentro Gate 200F»), buscado sin él o con otro separador; y al revés
        casos = {self.maquina: ('zentro gate', 'zentrogate', 'zentro-gate', 'Zentro_Gate', 'zentro.gate', 'ZENTRO/GATE',
                                'zentrogate200f', 'zéntro gate'),
                 self.muro: ('zentrowall', 'zentro wall', 'zentro-wall', 'Zentro_Wall', 'zentro.wall', 'zentrowall400e'),
                 self.nucleo: ('sw core', 'swcore', 'sw_core', 'Sw.Core', 'sw-core')}
        for maquina, busquedas in casos.items():
            for q in busquedas:
                with self.subTest(q=q):
                    self.assertIn(maquina.get_absolute_url(), self.arriba(q, Maquina))
                    self.assertIn(maquina.get_absolute_url(), self.en_la_lista(q, Maquina))
                    # y la página de la lista
                    r = self.abre(url_de(Maquina, 'lista'), data={'q': q})
                    self.assertIn(maquina.pk, [f.record.pk for f in r.context['table'].paginated_rows])
        # otras tablas: el modelo y el periférico por su part number, la persona por su código
        for modelo, fila, q in ((Modelo, self.modelo, 'zg200fqz'), (Periferico, self.periferico, 'qzp_24'),
                                (Contacto, self.responsable, 'qzc 881'), (PuertoRed, self.puerto, 'qzeth07')):
            with self.subTest(tabla=modelo.__name__, q=q):
                self.assertIn(fila.get_absolute_url(), self.arriba(q, modelo))
                self.assertIn(fila.get_absolute_url(), self.en_la_lista(q, modelo))

    def test_no_encuentra_otra_cosa(self):
        self.assertNotIn(self.maquina.get_absolute_url(), self.arriba('zentro gote', Maquina))
        self.assertNotIn(self.muro.get_absolute_url(), self.arriba('zentro-gate', Maquina))
        # menos de 4 letras o cifras juntas: nada «junto»
        self.assertEqual(junto('s-w'), 'sw')
        self.assertNotIn(self.nucleo.get_absolute_url(), self.arriba('s-w', Maquina))
        self.assertNotIn(self.nucleo.get_absolute_url(), self.en_la_lista('s-w', Maquina))
        # el principio de una IP no se busca junto: «10.77.30» no es el nº de serie SN107730
        self.assertNotIn(self.serie_ip.get_absolute_url(), self.arriba('10.77.30', Maquina))
        self.assertIn(self.serie_ip.get_absolute_url(), self.arriba('107730', Maquina))

    def test_junto(self):
        self.assertEqual(junto('Zéntro-Gate_200F/x.y z'), 'zentrogate200fxyz')

    def test_solo_los_campos_cortos(self):
        """Junto se miran los campos de texto corto, no una web, un correo, un texto largo ni lo de varias filas."""
        from maquinas.filtros import MaquinaFiltro
        from personas.filtros import ContactoFiltro
        campos = MaquinaFiltro.campos_junto()
        for campo in ('nombre', 'num_serie', 'num_inventario', 'imei', 'modelo__nombre', 'modelo__part_number',
                      'modelo__fabricante__nombre', 'host__nombre'):
            self.assertIn(campo, campos)
        for campo in ('ubicacion__ruta', 'etiquetas__nombre', 'responsable__correo'):
            self.assertNotIn(campo, campos)
        self.assertNotIn('correo', ContactoFiltro.campos_junto())


class VariasPalabras(ConDatos):
    def test_cada_palabra_en_algun_campo(self):
        # (arriba, las personas y las máquinas también por parecido en el nombre: «qzresponsable lucia» se parece a
        # «Qzresponsable Ruiz»)
        self.assertIn(self.maquina.get_absolute_url(), self.arriba('qzsistema qzcategoria', Maquina))
        self.assertNotIn(self.dos.get_absolute_url(), self.arriba('qzsistema qzcategoria', Maquina))
        self.assertIn(self.dos.get_absolute_url(), self.arriba('qzcategoria qzsede', Maquina))
        self.assertEqual(self.arriba('qzsistema qzinexistente', Maquina), set())
        self.assertEqual(self.arriba('qzresponsable qzcargo', Contacto), {self.responsable.get_absolute_url()})
        self.assertEqual(self.en_la_lista('qzresponsable lucia', Contacto), set())
        self.assertEqual(self.arriba('qztipo qzresponsable', Periferico), {self.periferico.get_absolute_url()})
        self.assertEqual(self.arriba('qztipo lucia', Periferico), set())
        # en cualquier orden y entre tablas: la máquina del modelo del fabricante
        self.assertIn(self.maquina.get_absolute_url(), self.arriba('200f qzfabricante', Maquina))

    def test_el_texto_entero_con_espacios(self):
        self.assertEqual(self.arriba('+34 600 771 234', Contacto), {self.responsable.get_absolute_url()})
        self.assertIn(self.linea.get_absolute_url(), self.arriba('+34 600 770 001', LineaMovil))
        self.assertIn(self.mac.get_absolute_url(), self.arriba('02 77 66 55', MAC))


class Secretos(ConDatos):
    def test_ninguna_lista_busca_en_un_secreto(self):
        for modelo, filtro in FILTROS.items():
            for ruta in filtro.BUSCAR_EN:
                with self.subTest(tabla=modelo.__name__, ruta=ruta):
                    self.assertNotIn(ruta.split('__')[-1], SECRETOS)
        self.assertTrue(issubclass(FILTROS[Licencia], FiltroBase))

    def test_ni_arriba_ni_en_la_lista(self):
        r = self.busca('qzsecreto')
        self.assertEqual(grupo_de(r, Licencia), set())
        self.assertEqual(grupo_de(r, Certificado), set())
        self.assertEqual(self.en_la_lista('qzsecreto', Licencia), set())
        self.assertEqual(self.en_la_lista('qzsecreto', Certificado), set())
        r = self.abre(url_de(Licencia, 'lista'), data={'q': 'caja'})
        self.assertNotIn(self.licencia.pk, [f.record.pk for f in r.context['table'].paginated_rows])


class Permisos(ConDatos):
    def usuario(self, *permisos):
        usuario = get_user_model().objects.create_user('qzpermisos', '', None)
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=permisos))
        return usuario

    def test_solo_las_tablas_que_puede_ver(self):
        r = self.busca('qz-maquina-uno', self.usuario('view_maquina'))
        self.assertEqual([g['titulo'] for g in r.context['grupos']], ['Máquinas'])

    def test_sin_permiso_no_sale_su_tabla(self):
        r = self.busca('qz-maquina-uno', self.usuario('view_direccionip', 'view_aplicacion'))
        titulos = [g['titulo'] for g in r.context['grupos']]
        self.assertNotIn('Máquinas', titulos)
        self.assertNotIn('MACs', titulos)
        self.assertIn(self.ip.get_absolute_url(), grupo_de(r, DireccionIP))
        self.assertIn(self.aplicacion.get_absolute_url(), grupo_de(r, Aplicacion))

    def test_sin_ningun_permiso_nada(self):
        r = self.busca('qz', self.usuario())
        self.assertEqual(r.context['grupos'], [])


class ConsultasDelBuscadorCompleto(ConsultasFijas):
    def test_no_crecen(self):
        d = self.d
        fabricante = Fabricante.objects.create(nombre='Qzfabricante')
        sede = Sede.objects.create(nombre='Qzsede')
        etiqueta = Etiqueta.objects.create(nombre='Qzetiqueta')
        hoy = timezone.localdate()

        def crea(desde, hasta):
            for i in range(desde, hasta):
                persona = Contacto.objects.create(nombre=f'Qzfila {i}', login=f'qzfila{i}')
                grupo = GrupoContactos.objects.create(nombre=f'Qzfila {i}')
                persona.grupos.add(grupo)
                modelo = Modelo.objects.create(fabricante=fabricante, nombre=f'Zentro Gate {i}')
                maquina = Maquina.objects.create(nombre=f'qzfila-{i}', categoria=d.categorias['Servidor'], sede=sede,
                                                 responsable=persona, modelo=modelo, imei=f'3590000000{i:05d}')
                maquina.etiquetas.add(etiqueta)
                ip = DireccionIP.objects.create(direccion=inet(f'10.78.{i}.1/16'), maquina=maquina,
                                                mac_vista=f'02:78:00:00:00:{i:02x}')
                maquina.ip_principal = ip
                maquina.save()
                MAC.objects.create(direccion=f'02:78:00:00:00:{i:02x}', maquina=maquina)
                Segmento.objects.create(red=red(f'10.{100 + i}.0.0/16'), descripcion=f'Qzfila {i}')
                Ubicacion.objects.create(sede=sede, nombre=f'Qzfila {i}')
                aplicacion = Aplicacion.objects.create(nombre=f'Qzfila {i}')
                aplicacion.etiquetas.add(etiqueta)
                Despliegue.objects.create(aplicacion=aplicacion, maquina=maquina)
                Software.objects.create(nombre=f'Qzfila {i}', fabricante=fabricante)
                Licencia.objects.create(producto=f'Qzfila {i}', fabricante=fabricante)
                Certificado.objects.create(nombre_comun=f'qzfila{i}.example.org', otros_nombres=['qzfila.example.org'],
                                           caducidad=hoy + timedelta(days=30))
                Periferico.objects.create(tipo=d.tipo_monitor, num_serie=f'QZFILA-{i}', responsable=persona,
                                          conectado_a=maquina)
                linea = LineaMovil.objects.create(numero=f'+3460078{i:04d}', dispositivo=maquina, persona=persona)
                linea.etiquetas.add(etiqueta)
                Prestamo.objects.create(maquina=maquina, persona=persona)
                Proveedor.objects.create(nombre=f'Qzfila {i}')
                Acceso.objects.create(maquina=maquina, tipo='web', direccion=f'https://qzfila{i}.example.org')
                EquipoDescubierto.objects.create(mac=f'02:78:00:00:01:{i:02x}', fuente='escaner', nombre=f'qzfila{i}')
                puerto = PuertoRed.objects.create(maquina=maquina, puerto=f'qzfila{i}')
                MacVista.objects.create(switch=maquina, puerto=puerto, mac=f'02:78:00:00:00:{i:02x}')
                Rango.objects.create(inicio=inet(f'10.78.{i}.10/16'), fin=inet(f'10.78.{i}.20/16'), uso='dhcp',
                                     servidor_dhcp=maquina)

        buscar = reverse('buscar')
        self.no_crecen([f'{buscar}?q=qzfila', f'{buscar}?q=qz+fila', f'{buscar}?q=qzetiqueta',
                        f'{buscar}?q=zentrogate', f'{buscar}?q=02:78:00', f'{buscar}?q=10.78.',
                        f'{buscar}?q=qzsede+zentro', url_de(Maquina, 'lista') + '?q=zentrogate',
                        url_de(Prestamo, 'lista') + '?q=qzfila', url_de(LineaMovil, 'lista') + '?q=qzfila'], crea)
