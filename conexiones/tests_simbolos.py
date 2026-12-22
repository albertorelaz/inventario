"""
Pruebas de los símbolos de las máquinas en los mapas (conexiones/simbolos.py): qué icono sale (el de su categoría, el de
máquina virtual), la plataforma y por qué (y el orden de las señales: clúster, sistema operativo, despliegue, software,
puerto y web), el logo del sistema operativo, el del fabricante o sus iniciales, que no se repite un logo, los grupos,
que las consultas no crecen con las máquinas, que los dibujos están en el repositorio tal cual (con sus huellas y la
nota de sus licencias, y sin nada más que trazos), los colores en los dos temas, las dos páginas y la guía. Todo
inventado: nombres, fabricantes sin logo y redes de documentación (192.0.2.0/24). Los nombres de marcas y productos
solo están para ver que se reconocen.
"""
import hashlib
import json
import re
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase
from django.urls import reverse

from aplicaciones.models import Aplicacion, Despliegue, EstadoAplicacion, Software, SoftwareInstalado
from descubrimiento.models import EstadoWeb, WebEncontrada
from escaner.puertos import SERVICIOS
from maquinas.models import (CategoriaMaquina, Cluster, EstadoCluster, Fabricante, Maquina, Modelo, Plataforma,
                             SistemaOperativo)
from nucleo import iconos
from nucleo.pruebas import ConsultasFijas, PruebaWeb, inet
from red.models import DireccionIP, EstadoPuerto, PuertoAbierto
from ubicaciones.models import Sede, Ubicacion

from . import simbolos
from .models import Enlace, PuertoRed

GUIA = Path(settings.BASE_DIR) / 'docs' / 'guia'
RAIZ = Path(settings.BASE_DIR)


def usuario(*permisos):
    """Una cuenta sin grupo con solo esos permisos (su codename: view_enlace...)."""
    modelo = get_user_model()
    u = modelo.objects.create_user(f'solo-{modelo.objects.count()}-' + '.'.join(p.split('_')[-1] for p in permisos),
                                   '', None)
    u.user_permissions.add(*Permission.objects.filter(codename__in=permisos))
    return u


class Catalogo(SimpleTestCase):
    """Los dibujos: todos los que se usan están, tal cual vienen (con su huella), con la nota de sus licencias, y solo
    con trazos."""

    def test_estan_todos_los_que_se_usan_y_ninguno_mas(self):
        tabler, simple = simbolos.necesarios()
        esperados = {simbolos.fichero(n) for n in (*tabler, *simple)}
        hay = {str(p.relative_to(simbolos.CARPETA)) for p in simbolos.CARPETA.rglob('*.svg')}
        self.assertEqual(hay, esperados)
        for nombre in (*tabler, *simple):
            with self.subTest(nombre=nombre):
                self.assertIsNotNone(simbolos.dibujo(nombre))
        # las categorías de la instalación (y los iconos por tipo) van dibujadas
        for valor in (*iconos.POR_CATEGORIA.values(), *iconos.POR_TIPO.values(), iconos.VIRTUAL):
            for icono in (valor.values() if isinstance(valor, dict) else (valor,)):
                self.assertIn(icono, tabler)
        self.assertIn('ti-devices-pc', tabler)        # el de un PC de sobremesa
        self.assertIn('si-proxmox', simple)

    def test_las_huellas_son_las_de_los_ficheros(self):
        lineas = (simbolos.CARPETA / 'huellas.sha256').read_text(encoding='utf-8').splitlines()
        huellas = dict(reversed(linea.split('  ', 1)) for linea in lineas)
        ficheros = {str(p.relative_to(simbolos.CARPETA)) for p in simbolos.CARPETA.rglob('*')
                    if p.is_file() and p.name not in ('huellas.sha256', 'LICENCIAS.md')}
        self.assertEqual(set(huellas), ficheros)
        for ruta, huella in huellas.items():
            with self.subTest(ruta=ruta):
                self.assertEqual(hashlib.sha256((simbolos.CARPETA / ruta).read_bytes()).hexdigest(), huella)

    def test_la_nota_de_las_licencias(self):
        nota = (simbolos.CARPETA / 'LICENCIAS.md').read_text(encoding='utf-8')
        for texto in ('Tabler Icons', simbolos.VERSION_TABLER, 'MIT', 'tabler/LICENSE', 'Simple Icons',
                      simbolos.VERSION_SIMPLE_ICONS, 'CC0', 'iniciales', 'no quieren decir'):
            self.assertIn(texto, nota)
        self.assertIn('MIT License', (simbolos.CARPETA / 'tabler' / 'LICENSE').read_text(encoding='utf-8'))
        # la versión de los dibujos de Tabler es la de su fuente de iconos (Dockerfile)
        self.assertIn(f'@tabler/icons-webfont@{simbolos.VERSION_TABLER}/',
                      (RAIZ / 'Dockerfile').read_text(encoding='utf-8'))
        # y el script que los baja comprueba los paquetes con su huella
        script = (RAIZ / 'docker' / 'vendor' / 'iconos.py').read_text(encoding='utf-8')
        self.assertIn('sha512-', script)
        self.assertIn("'license'", script)          # los de Simple Icons con otra licencia, no

    def test_solo_trazos(self):
        for ruta in simbolos.CARPETA.rglob('*.svg'):
            texto = ruta.read_text(encoding='utf-8')
            with self.subTest(ruta=ruta.name):
                self.assertTrue(simbolos.lee_svg(texto))
                self.assertNotRegex(texto.lower(),
                                    r'<script|<style|style=|href|\bon\w+\s*=|url\(|<image|<foreignobject')
        for malo in ('<svg><script>alert(1)</script></svg>', '<svg><path d="M0 0" onload="x()"/></svg>',
                     '<svg><path d="url(#x)"/></svg>', '<svg><image href="x.png"/></svg>', '<svg></svg>',
                     '<svg><path d="M0 0z"/></svg><b>',
                     # en el <svg>, solo lo suyo (ATRIBUTOS_SVG); y nada que no se pueda comprobar: comillas simples,
                     # sin comillas o con un espacio antes del «=»
                     '<svg onload="alert(1)"><path d="M0 0h1"/></svg>',
                     '<svg style="background:url(https://example.org/x)"><path d="M0 0h1"/></svg>',
                     '<svg fill="url(#a)"><path d="M0 0h1"/></svg>',
                     '<svg xmlns:xlink="http://www.w3.org/1999/xlink"><path d="M0 0h1"/></svg>',
                     "<svg><path d=\"M0 0h1\" onclick='alert(1)'/></svg>",
                     '<svg><path d="M0 0h1" onmouseover=alert(1) /></svg>',
                     '<svg><path d="M0 0h1" onload ="x()"/></svg>', "<svg><path d='M0 0h1'/></svg>",
                     '<svg><path d="M0 0h1" d="M1 1"/></svg>', '<svg><path d="M0 0h1"></svg>',
                     '<svg><svg><path d="M0 0h1"/></svg></svg>', '<svg><path d="M0 0h1"/><!-- x --></svg>',
                     '<svg><title a="b">x</title><path d="M0 0h1"/></svg>', 'x<svg><path d="M0 0h1"/></svg>',
                     '<SVG><path d="M0 0h1"/></SVG>'):
            with self.subTest(malo=malo), self.assertRaises(simbolos.DibujoNoValido):
                simbolos.lee_svg(malo)
        self.assertEqual(simbolos.lee_svg('<svg viewBox="0 0 24 24" role="img"><title>A &amp; B</title>\n'
                                          '<path d="M0 0h1"></path><path d="M1 1h2" /></svg>\n'), ('M0 0h1', 'M1 1h2'))
        self.assertIsNone(simbolos.dibujo('../../settings'))
        self.assertIsNone(simbolos.dibujo('si-no-existe'))
        self.assertIsNone(simbolos.dibujo('ti-tool'))     # uno de Tabler que no se usa: sale con la fuente

    def test_los_ficheros_se_sirven_desde_la_aplicacion(self):
        for ruta in ('conexiones/simbolos.css', 'conexiones/iconos/simple-icons/proxmox.svg',
                     'conexiones/iconos/tabler/devices-pc.svg', 'conexiones/iconos/LICENCIAS.md'):
            self.assertTrue(finders.find(ruta), ruta)
        sprite = simbolos.sprite([*simbolos.necesarios()[0], *simbolos.necesarios()[1]])
        self.assertNotIn('http', sprite.replace('http://www.w3.org/2000/svg', ''))
        self.assertNotIn('<script', sprite)
        self.assertEqual(sprite.count('<symbol '), sum(map(len, simbolos.necesarios())))

    def test_los_colores_se_ven_en_los_dos_temas(self):
        for logo in (*simbolos.PLATAFORMAS, *simbolos.SISTEMAS, *simbolos.MARCAS):
            if not logo.color:
                continue
            claro, oscuro = simbolos.colores(logo.color)
            with self.subTest(logo=logo.clave):
                self.assertGreaterEqual(simbolos.contraste(claro, simbolos.FONDO_CLARO), simbolos.CONTRASTE)
                self.assertGreaterEqual(simbolos.contraste(oscuro, simbolos.FONDO_OSCURO), simbolos.CONTRASTE)
        self.assertEqual(simbolos.colores('E57000')[0], 'e57000')      # el de Proxmox ya se ve: no cambia
        self.assertNotEqual(simbolos.colores('000000')[1], '000000')   # el negro de Apple, claro en el oscuro
        self.assertEqual(simbolos.colores(''), ('', ''))
        self.assertEqual(simbolos.estilo('ti-server'), '')
        self.assertRegex(simbolos.estilo('si-dell'), r'^--m:#[0-9a-f]{6};--mo:#[0-9a-f]{6}$')

    def test_los_servicios_y_los_clusteres_son_los_que_hay(self):
        self.assertLessEqual(set(simbolos.POR_SERVICIO), set(SERVICIOS.values()))
        self.assertEqual(SERVICIOS[8006], 'proxmox')
        self.assertLessEqual(set(simbolos.POR_CLUSTER), set(Plataforma.values))
        self.assertEqual(simbolos.FUENTES, ('cluster', 'sistema', 'despliegue', 'software', 'puerto', 'web'))
        self.assertEqual(set(simbolos.PERMISOS), set(simbolos.FUENTES))
        self.assertLessEqual(simbolos.HIPERVISORES, {p.clave for p in simbolos.PLATAFORMAS})
        self.assertEqual(simbolos.fuentes_de(None), frozenset())

    def test_reconoce(self):
        r = simbolos.reconoce
        self.assertEqual(r('Microsoft Windows 11 Pro', simbolos.SISTEMAS).clave, 'windows')
        self.assertEqual(r('Windows Server 2022 Datacenter', simbolos.SISTEMAS).clave, 'windows-server')
        self.assertEqual(r('Cisco IOS XE 17', simbolos.SISTEMAS).clave, 'cisco')
        self.assertEqual(r('iOS 18', simbolos.SISTEMAS).clave, 'ios')
        self.assertIsNone(r('BIOS 2.1', simbolos.SISTEMAS))            # «ios» al principio de una palabra
        self.assertEqual(r('Proxmox Backup Server 3', simbolos.PLATAFORMAS).clave, 'proxmox-backup')
        self.assertEqual(r('pve-manager', simbolos.PLATAFORMAS).clave, 'proxmox')
        self.assertEqual(r('VMware ESXi 8.0', simbolos.PLATAFORMAS).clave, 'esxi')
        self.assertEqual(r('Hewlett Packard Enterprise', simbolos.MARCAS).clave, 'hpe')
        self.assertEqual(r('HP Inc.', simbolos.MARCAS).clave, 'hp')
        self.assertEqual(r('HPE ProLiant', simbolos.MARCAS).clave, 'hpe')
        self.assertIsNone(r('Globex', simbolos.MARCAS))
        self.assertIsNone(r('', simbolos.MARCAS))
        # la expresión para la base de datos: más amplia, nunca menos
        patron = re.compile(simbolos._regex_bd(simbolos.PLATAFORMAS), re.I)
        for texto in ('Proxmox VE', 'Hyper-V', 'TrueNAS SCALE', 'pfSense', 'Synology DSM', 'pve-api-daemon/3.0',
                      'pve1 - Proxmox Virtual Environment', 'proxmox-backup-server', 'Login | OPNsense'):
            self.assertTrue(patron.search(texto), texto)

    def test_lo_que_es_la_plataforma_y_lo_que_solo_la_nombra(self):
        """De un software o una aplicación, la plataforma que es (su nombre empieza por ella), no la que solo nombra:
        los agentes y herramientas de las virtuales, los clientes y los programas de escritorio no son ella."""
        def es(texto):
            x = simbolos.es_el_producto(texto)
            return x.clave if x else None
        for texto, clave in (('Proxmox VE 8.2', 'proxmox'), ('proxmox-ve', 'proxmox'), ('pve-manager', 'proxmox'),
                             ('Proxmox', 'proxmox'), ('Proxmox Virtual Environment', 'proxmox'),
                             ('proxmox-backup-server', 'proxmox-backup'), ('Proxmox Backup Server 3', 'proxmox-backup'),
                             ('proxmox-backup', 'proxmox-backup'), ('Proxmox Backup 3', 'proxmox-backup'),
                             ('PVE 8', 'proxmox'), ('VMware ESXi 8.0 Update 2', 'esxi'),
                             ('VMware vCenter Server 8', 'vmware'), ('VMware', 'vmware'),
                             ('Hyper-V Server 2019', 'hyperv'),
                             ('Microsoft-Hyper-V-All', 'hyperv'), ('Hyper-V', 'hyperv'), ('TrueNAS SCALE', 'truenas'),
                             ('Unraid OS', 'unraid'), ('OPNsense de pruebas', 'opnsense'),
                             ('Synology DSM 7.2', 'synology'), ('Synology NAS', 'synology'),
                             ('QTS 5.1', 'qnap'), ('k3s', 'kubernetes')):
            with self.subTest(texto=texto):
                self.assertEqual(es(texto), clave)
        for texto in ('VMware Tools', 'open-vm-tools', 'VMware Horizon Client', 'VMware Remote Console',
                      'VMware Workstation 17 Pro', 'VMware Player', 'VMware vSphere Client', 'VMware PowerCLI',
                      'hyperv-daemons', 'hypervkvpd', 'hyperv-tools', 'Microsoft-Hyper-V-Management-Clients',
                      'Hyper-V Manager', 'Synology Drive Client', 'Synology Assistant', 'Synology Active Backup for '
                      'Business Agent', 'proxmox-backup-client', 'Proxmox Mail Gateway', 'QNAP Qfinder Pro',
                      'Nutanix Guest Tools', 'Documentación de Proxmox VE', 'kubernetes-client', 'Copias', '',
                      # los paquetes de Proxmox que van en más de uno de sus productos: los de Proxmox Backup Server
                      # que instala todo Proxmox VE, y los de Proxmox VE que instalan los otros dos
                      'proxmox-backup-file-restore', 'proxmox-backup-restore-image', 'pve-xtermjs', 'pve-firmware',
                      'pve-kernel-6.8', 'libpve-common-perl', 'proxmox-kernel-6.8',
                      # una aplicación también tiene que empezar por ella: «Copias de VMware» no es un VMware, y
                      # «Cortafuegos pfSense» tampoco cuenta (la guía lo dice: el nombre, o el software sobre el que va)
                      'Cortafuegos pfSense', 'Copias de VMware'):
            with self.subTest(texto=texto):
                self.assertIsNone(es(texto))

    def test_la_plataforma_de_una_web(self):
        """De una web, la que es un trozo de su título o su cabecera Server, no la de un título que solo la nombra."""
        def web(texto, cabecera=False):
            x = simbolos.de_la_web(texto, cabecera)
            return x.clave if x else None
        for texto, clave in (('pve1 - Proxmox Virtual Environment', 'proxmox'), ('TrueNAS - nas-01', 'truenas'),
                             ('pfSense - Login', 'pfsense'), ('Login | OPNsense', 'opnsense'),
                             ('nas01 - Synology DiskStation', 'synology'), ('VMware ESXi', 'esxi'),
                             ('OpenWrt - LuCI', 'openwrt'),
                             # el de DSM 7 («NAS01&nbsp;-&nbsp;Synology&nbsp;NAS», como lo guarda escaner.webs)
                             ('NAS01 - Synology NAS', 'synology'), ('NAS01\xa0-\xa0Synology\xa0NAS', 'synology'),
                             # una palabra de NO_ES_EL_PRODUCTO en el nombre de la máquina no quita lo que es el
                             # otro trozo
                             ('NAS-CLIENTES - Synology DiskStation', 'synology'), ('TrueNAS - nas-docs', 'truenas'),
                             ('fw-remote.example.org - Login | OPNsense', 'opnsense'),
                             ('backup-agent - Proxmox Backup Server', 'proxmox-backup'),
                             ('pve-clientes - Proxmox Virtual Environment', 'proxmox')):
            with self.subTest(texto=texto):
                self.assertEqual(web(texto), clave)
        self.assertEqual(web('pve-api-daemon/3.0', cabecera=True), 'proxmox')
        for texto in ('Wiki interna - Guía de Proxmox', 'Panel de inicio: enlaces a Proxmox y TrueNAS',
                      'Proxmox VE Helper-Scripts', 'Wiki - Proxmox VE', 'Proxmox VE - Admin Guide',
                      'Monitorización de VMware', 'Synology Drive - nas01', 'router-01 - Synology Router', 'nginx', ''):
            with self.subTest(texto=texto):
                self.assertIsNone(web(texto))
        self.assertIsNone(web('nginx/1.26', cabecera=True))

    def test_una_web_que_habla_de_ella_aunque_vaya_pegada_a_un_signo(self):
        """La palabra de una página que habla de la plataforma cuenta suelta en cualquier trozo del título, también
        pegada a un separador sin espacios o con su extensión («Wiki.js», el título de cada página de esa wiki); la de
        un nombre de máquina, no."""
        def web(texto):
            x = simbolos.de_la_web(texto)
            return x.clave if x else None
        for texto in ('Wiki:Proxmox VE', 'Wiki/Proxmox VE', 'Docs|Proxmox VE', 'Proxmox VE | Wiki.js',
                      'Proxmox VE|Wiki.js', 'Proxmox VE - wiki.JS', 'Proxmox VE·Docs', 'Proxmox VE (Wiki)',
                      'Proxmox VE, manual', 'Guía:Proxmox VE', 'Proxmox VE » Documentación', 'Proxmox VE – Foro',
                      'Wiki\xa0-\xa0Proxmox VE', 'Wiki–Proxmox VE', 'TrueNAS - Docs.'):
            with self.subTest(texto=texto):
                self.assertIsNone(web(texto))
        # pegadas a otras con un guion, un punto o un guion bajo: el nombre de una máquina, no veta
        for texto, clave in (('TrueNAS - nas-docs', 'truenas'), ('pve-clientes - Proxmox VE', 'proxmox'),
                             ('docs.example.org - Proxmox VE', 'proxmox'), ('Proxmox VE - wiki-01', 'proxmox'),
                             ('wiki_01 | Proxmox VE', 'proxmox'), ('Proxmox VE - wiki.example.org', 'proxmox'),
                             ('nas-docs:TrueNAS', 'truenas'), ('pve-wiki/Proxmox VE', 'proxmox')):
            with self.subTest(texto=texto):
                self.assertEqual(web(texto), clave)

    def test_iniciales(self):
        self.assertEqual(simbolos.iniciales('APC'), 'APC')
        self.assertEqual(simbolos.iniciales('Globex Corporation'), 'G')
        self.assertEqual(simbolos.iniciales('Umbrella Robotics'), 'UR')
        self.assertEqual(simbolos.iniciales('Initech Systems Inc.'), 'I')
        self.assertEqual(simbolos.iniciales('Western Digital Technologies'), 'WD')
        self.assertEqual(simbolos.iniciales('<b>Acme</b>'), 'BAB')       # solo letras y números
        self.assertEqual(simbolos.iniciales(''), '')

    def test_rotulos_y_lo_que_ocupa_un_dibujo(self):
        self.assertEqual(list(simbolos._puntos('M2 2h20v4H2z')), [(2, 2), (22, 2), (22, 6), (2, 6)])
        self.assertEqual(list(simbolos._puntos('m1 1 2 0a1 1 0 011 1')), [(1, 1), (3, 1), (4, 2)])
        self.assertIsNotNone(simbolos.rotulo('si-vmware'))        # «vmware»: un rótulo, va en una píldora
        self.assertIsNotNone(simbolos.rotulo('si-lenovo'))
        self.assertIsNone(simbolos.rotulo('si-proxmox'))
        self.assertIsNone(simbolos.rotulo('ti-server'))
        x, y, ancho, alto = simbolos.caja('si-vmware')
        self.assertGreater(ancho / alto, simbolos.ANCHO)
        with self.assertRaises(simbolos.DibujoNoValido):
            list(simbolos._puntos('M1 1 L'))


class Eleccion(PruebaWeb):
    """Qué sale de cada máquina."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        cls.sede = Sede.objects.create(nombre='Sede de los símbolos')
        cls.sala = Ubicacion.objects.create(sede=cls.sede, nombre='Sala de los símbolos')
        cls.n = 0

    def maquina(self, nombre, categoria='Sobremesa', fabricante=None, so=None, familia='linux', **campos):
        modelo = None
        if fabricante:
            f, _ = Fabricante.objects.get_or_create(nombre=fabricante)
            modelo = Modelo.objects.create(fabricante=f, nombre=f'Modelo {nombre}')
        sistema = SistemaOperativo.objects.get_or_create(nombre=so, defaults={'familia': familia})[0] if so else None
        m = Maquina.objects.create(nombre=nombre, categoria=self.cat[categoria] if categoria else None, sede=self.sede,
                                   ubicacion=self.sala, modelo=modelo, sistema_operativo=sistema, **campos)
        type(self).n += 1
        m.ip_principal = DireccionIP.objects.create(direccion=inet(f'192.0.2.{self.n + 10}/24'), maquina=m)
        m.save()
        return m

    def de(self, *maquinas, usuario=None):
        """Sus símbolos, como los ve el usuario (sin usuario, un superusuario: todo)."""
        leidas = Maquina.objects.select_related('categoria', 'modelo__fabricante', 'sistema_operativo', 'cluster')
        s = simbolos.de_maquinas(leidas.filter(pk__in=[m.pk for m in maquinas]),
                                 simbolos.fuentes_de(usuario or self.admin))
        return s[maquinas[0].pk] if len(maquinas) == 1 else [s[m.pk] for m in maquinas]

    def test_un_pc_de_sobremesa(self):
        s = self.de(self.maquina('pc-uno', fabricante='Dell Inc.', so='Windows 11 Pro', familia='windows'))
        self.assertEqual((s.grande, s.izquierda, s.derecha, s.letras),
                         ('ti-devices-pc', 'ti-brand-windows', 'si-dell', ''))
        self.assertEqual(s.tipo, 'usuario')
        self.assertIsNone(s.plataforma)
        self.assertEqual(s.lineas(), ['Sistema operativo: Windows 11 Pro'])

    def test_un_pc_de_sobremesa_con_proxmox(self):
        pc = self.maquina('pc-pve', fabricante='Dell Inc.')
        SoftwareInstalado.objects.create(maquina=pc, software=Software.objects.create(nombre='proxmox-ve'))
        s = self.de(pc)
        self.assertEqual((s.grande, s.izquierda, s.derecha), ('si-proxmox', 'ti-devices-pc', 'si-dell'))
        self.assertEqual(s.texto_plataforma, 'Proxmox VE (software instalado «proxmox-ve»)')
        self.assertEqual(s.figura, 'si-proxmox|ti-devices-pc|si-dell|')
        self.assertEqual(s.lineas(), ['Plataforma: Proxmox VE (software instalado «proxmox-ve»)'])

    def test_un_puerto_solo_de_un_servidor_fisico(self):
        """Un puerto abierto solo dice la plataforma de una física de servidores (o aún sin categoría), como el
        clúster: un PC con VMware Workstation abre el 902, y una virtual con el 8006 (un Proxmox Mail Gateway) no es un
        Proxmox VE."""
        srv = self.maquina('srv-pve', 'Servidor')
        PuertoAbierto.objects.create(ip=srv.ip_principal, puerto=8006, servicio='proxmox')
        self.assertEqual(self.de(srv).texto_plataforma, 'Proxmox VE (puerto 8006 abierto)')
        sin = self.maquina('sin-categoria-pve', categoria=None)
        PuertoAbierto.objects.create(ip=sin.ip_principal, puerto=8006, servicio='proxmox')
        self.assertEqual(self.de(sin).plataforma.clave, 'proxmox')
        pc = self.maquina('pc-workstation', so='Windows 11 Pro', familia='windows')
        PuertoAbierto.objects.create(ip=pc.ip_principal, puerto=902, servicio='vmware-auth')
        s = self.de(pc)
        self.assertIsNone(s.plataforma)
        self.assertEqual(s.figura, 'ti-devices-pc|ti-brand-windows||')
        mv = self.maquina('mv-pmg', 'Servidor', so='Debian 12', tipo='virtual')
        PuertoAbierto.objects.create(ip=mv.ip_principal, puerto=8006, servicio='proxmox')
        self.assertEqual(self.de(mv).figura, 'ti-box|ti-brand-debian||')
        # un puerto cerrado ya no dice nada
        PuertoAbierto.objects.filter(ip=srv.ip_principal).update(estado=EstadoPuerto.CERRADO)
        self.assertIsNone(self.de(srv).plataforma)

    def test_un_agente_o_un_cliente_no_es_la_plataforma(self):
        """El software de una plataforma que no es ella (el agente de una virtual, un cliente) no la pone en medio ni
        le quita su sistema operativo."""
        def con(nombre, programa, *args, **campos):
            m = self.maquina(nombre, *args, **campos)
            SoftwareInstalado.objects.create(maquina=m, software=Software.objects.get_or_create(nombre=programa)[0])
            return self.de(m)
        s = con('mv-windows', 'VMware Tools', 'Servidor', so='Windows Server 2022', familia='windows', tipo='virtual')
        self.assertEqual((s.figura, s.plataforma), ('ti-box|ti-brand-windows||', None))
        s = con('mv-rocky', 'hyperv-daemons', 'Servidor', so='Rocky Linux 9', tipo='virtual')
        self.assertEqual((s.figura, s.plataforma), ('ti-box|si-linux||', None))
        s = con('mv-debian', 'hypervkvpd', 'Servidor', so='Debian 12', tipo='virtual')
        self.assertEqual((s.figura, s.plataforma), ('ti-box|ti-brand-debian||', None))
        s = con('pc-drive', 'Synology Drive Client', fabricante='Dell Inc.', so='Windows 11 Pro', familia='windows')
        self.assertEqual((s.figura, s.plataforma), ('ti-devices-pc|ti-brand-windows|si-dell|', None))
        for i, programa in enumerate(('VMware Horizon Client', 'VMware Workstation 17 Pro', 'VMware Remote Console')):
            s = con(f'pc-cliente-{i}', programa, so='Windows 11 Pro', familia='windows')
            self.assertIsNone(s.plataforma, programa)
        s = con('srv-cliente-pbs', 'proxmox-backup-client', 'Servidor', so='Debian 12')
        self.assertEqual((s.figura, s.plataforma), ('ti-server|ti-brand-debian||', None))
        # lo que sí es ella, aunque sea una virtual: un TrueNAS o un Proxmox Backup Server virtuales
        s = con('mv-pbs', 'proxmox-backup-server', 'Servidor', so='Debian 12', tipo='virtual')
        self.assertEqual(s.texto_plataforma, 'Proxmox Backup Server (software instalado «proxmox-backup-server»)')
        # un hipervisor, en una virtual, solo si lo dice su sistema operativo (anidado): su software es del anfitrión
        s = con('mv-pve', 'proxmox-ve', 'Servidor', tipo='virtual')
        self.assertIsNone(s.plataforma)
        s = con('mv-pve-anidado', 'proxmox-ve', 'Servidor', so='Proxmox VE 8.2', familia='hipervisor',
                tipo='virtual')
        self.assertEqual(s.texto_plataforma, 'Proxmox VE (sistema operativo «Proxmox VE 8.2»)')

    def test_los_paquetes_de_proxmox(self):
        """Lo que lee SNMP de un Proxmox VE (por orden alfabético, el del primero que se apunta) trae paquetes de
        Proxmox Backup Server, y un Proxmox Mail Gateway, paquetes de Proxmox VE: cada uno, por el suyo."""
        def con(nombre, *programas):
            m = self.maquina(nombre, 'Hipervisor')
            for programa in programas:
                SoftwareInstalado.objects.create(maquina=m, software=Software.objects.get_or_create(nombre=programa)[0])
            return self.de(m)
        s = con('pve-paquetes', 'libpve-common-perl', 'proxmox-backup-client', 'proxmox-backup-file-restore',
                'proxmox-backup-restore-image', 'proxmox-ve', 'pve-manager', 'pve-xtermjs')
        self.assertEqual(s.texto_plataforma, 'Proxmox VE (software instalado «proxmox-ve»)')
        s = con('pmg-paquetes', 'proxmox-mailgateway', 'pve-firmware', 'pve-xtermjs')
        self.assertIsNone(s.plataforma)
        s = con('pbs-paquetes', 'proxmox-backup-client', 'proxmox-backup-server', 'pve-xtermjs')
        self.assertEqual(s.texto_plataforma, 'Proxmox Backup Server (software instalado «proxmox-backup-server»)')

    def test_las_webs(self):
        """De una web cuenta la que es la plataforma (un trozo de su título, su cabecera Server), no un título que solo
        la nombra; y una descartada en «Apps encontradas», nada."""
        m = self.maquina('srv-wiki', 'Servidor', so='Debian 12')
        p = PuertoAbierto.objects.create(ip=m.ip_principal, puerto=443, servicio='https')
        web = WebEncontrada.objects.create(puerto=p, titulo='Wiki interna - Guía de Proxmox', servidor='nginx')
        self.assertEqual((self.de(m).figura, self.de(m).plataforma), ('ti-server|ti-brand-debian||', None))
        web.titulo = 'pve1 - Proxmox Virtual Environment'
        web.save()
        self.assertEqual(self.de(m).texto_plataforma,
                         'Proxmox VE (web «pve1 - Proxmox Virtual Environment» en el puerto 443)')
        web.estado = EstadoWeb.DESCARTADA
        web.save()
        self.assertIsNone(self.de(m).plataforma)
        # un NAS de Synology con DSM 7: su título es la única señal que pone el escáner
        nas = self.maquina('nas-dsm7', 'NAS', fabricante='Synology Inc.')
        p5001 = PuertoAbierto.objects.create(ip=nas.ip_principal, puerto=5001, servicio='https')
        WebEncontrada.objects.create(puerto=p5001, titulo='NAS01 - Synology NAS')
        s = self.de(nas)
        self.assertEqual(s.texto_plataforma, 'Synology DSM (web «NAS01 - Synology NAS» en el puerto 5001)')
        self.assertEqual(s.grande, 'si-synology')
        p8006 = PuertoAbierto.objects.create(ip=m.ip_principal, puerto=8007, servicio='https')
        WebEncontrada.objects.create(puerto=p8006, titulo='', servidor='pve-api-daemon/3.0')
        self.assertEqual(self.de(m).texto_plataforma, 'Proxmox VE (web «pve-api-daemon/3.0» en el puerto 8007)')

    def test_lo_retirado_no_cuenta(self):
        """Un clúster retirado y el despliegue de una aplicación retirada no dicen la plataforma."""
        viejo = Cluster.objects.create(nombre='cl-viejo', plataforma=Plataforma.VMWARE, estado=EstadoCluster.RETIRADO)
        host = self.maquina('host-reinstalado', 'Hipervisor', so='Proxmox VE 8', familia='hipervisor', cluster=viejo)
        self.assertEqual(self.de(host).texto_plataforma, 'Proxmox VE (sistema operativo «Proxmox VE 8»)')
        srv = self.maquina('srv-migrado', 'Servidor')
        Despliegue.objects.create(maquina=srv, aplicacion=Aplicacion.objects.create(
            nombre='Proxmox VE', estado=EstadoAplicacion.RETIRADA))
        PuertoAbierto.objects.create(ip=srv.ip_principal, puerto=902, servicio='vmware-auth')
        self.assertEqual(self.de(srv).texto_plataforma, 'VMware (puerto 902 abierto)')

    def test_solo_lo_que_puede_ver_quien_mira(self):
        """Cada fuente, solo a quien puede ver su tabla (PERMISOS); el sistema operativo, a quien puede ver las
        máquinas. Sin poder ver nada de eso, su icono y su fabricante."""
        cl = Cluster.objects.create(nombre='cl-secreto', plataforma=Plataforma.PROXMOX)
        host = self.maquina('pve-permisos', 'Hipervisor', fabricante='Dell Inc.', so='Debian 12', cluster=cl)
        srv = self.maquina('srv-permisos', 'Servidor', so='Windows Server 2022', familia='windows')
        SoftwareInstalado.objects.create(maquina=srv, software=Software.objects.create(nombre='TrueNAS de prueba'))
        solo = usuario('view_enlace')
        s_host, s_srv = self.de(host, srv, usuario=solo)
        self.assertEqual((s_host.figura, s_host.lineas()), ('ti-server-2||si-dell|', []))
        self.assertEqual((s_srv.figura, s_srv.lineas()), ('ti-server|||', []))
        s_host, s_srv = self.de(host, srv, usuario=usuario('view_enlace', 'view_maquina'))
        self.assertEqual((s_host.figura, s_host.sistema_texto), ('ti-server-2|ti-brand-debian|si-dell|', 'Debian 12'))
        self.assertIsNone(s_srv.plataforma)
        s_host, s_srv = self.de(host, srv, usuario=usuario('view_enlace', 'view_cluster', 'view_softwareinstalado'))
        self.assertEqual(s_host.texto_plataforma, 'Proxmox VE (clúster «cl-secreto»)')
        self.assertEqual(s_srv.texto_plataforma, 'TrueNAS (software instalado «TrueNAS de prueba»)')
        self.assertEqual(s_srv.sistema_texto, '')

    def test_el_orden_de_las_senales(self):
        m = self.maquina('srv-orden', 'Servidor')
        p = PuertoAbierto.objects.create(ip=m.ip_principal, puerto=443, servicio='https')
        WebEncontrada.objects.create(puerto=p, titulo='TrueNAS - consola de prueba')
        self.assertEqual(self.de(m).texto_plataforma, 'TrueNAS (web «TrueNAS - consola de prueba» en el puerto 443)')
        PuertoAbierto.objects.create(ip=m.ip_principal, puerto=902, servicio='vmware-auth')
        self.assertEqual(self.de(m).texto_plataforma, 'VMware (puerto 902 abierto)')
        SoftwareInstalado.objects.create(maquina=m, software=Software.objects.create(nombre='Unraid OS'))
        self.assertEqual(self.de(m).texto_plataforma, 'Unraid (software instalado «Unraid OS»)')
        Despliegue.objects.create(maquina=m, aplicacion=Aplicacion.objects.create(nombre='OPNsense de pruebas'))
        self.assertEqual(self.de(m).texto_plataforma, 'OPNsense (aplicación desplegada «OPNsense de pruebas»)')
        m.sistema_operativo = SistemaOperativo.objects.create(nombre='pfSense 2.7', familia='unix')
        m.save()
        self.assertEqual(self.de(m).texto_plataforma, 'pfSense (sistema operativo «pfSense 2.7»)')
        m.cluster = Cluster.objects.create(nombre='cl-orden', plataforma=Plataforma.PROXMOX)
        m.save()
        s = self.de(m)
        self.assertEqual(s.texto_plataforma, 'Proxmox VE (clúster «cl-orden»)')
        self.assertEqual((s.grande, s.izquierda), ('si-proxmox', 'ti-server'))
        # el software sobre el que va un despliegue también cuenta
        otra = self.maquina('srv-sobre', 'Servidor')
        Despliegue.objects.create(maquina=otra, aplicacion=Aplicacion.objects.create(nombre='Copias'),
                                  sobre=Software.objects.create(nombre='Proxmox Backup Server'))
        self.assertEqual(self.de(otra).texto_plataforma,
                         'Proxmox Backup Server (aplicación desplegada «Proxmox Backup Server»)')

    def test_el_cluster_solo_de_una_fisica(self):
        cl = Cluster.objects.create(nombre='cl-virtual', plataforma=Plataforma.VMWARE)
        host = self.maquina('esx-prueba', 'Hipervisor', cluster=cl)
        mv = self.maquina('mv-prueba', 'Servidor', so='Ubuntu 24.04 LTS', tipo='virtual', host=host, cluster=cl)
        s_host, s_mv = self.de(host, mv)
        self.assertEqual(s_host.grande, 'si-vmware')
        self.assertEqual((s_mv.grande, s_mv.izquierda, s_mv.tipo, s_mv.plataforma), ('ti-box', 'si-ubuntu', 'virtual',
                                                                                    None))

    def test_el_sistema_por_su_familia_y_sin_logo(self):
        s = self.de(self.maquina('pc-familia', so='Distribución de la casa', familia='linux'))
        self.assertEqual((s.izquierda, s.sistema_texto), ('si-linux', 'Distribución de la casa'))
        s = self.de(self.maquina('pc-otro', so='Sistema raro', familia='unix'))
        self.assertEqual(s.izquierda, '')
        self.assertEqual(s.lineas(), ['Sistema operativo: Sistema raro'])

    def test_el_fabricante_sin_logo_con_iniciales(self):
        s = self.de(self.maquina('sai-prueba', 'SAI', fabricante='Globex Corporation'))
        self.assertEqual((s.derecha, s.letras, s.figura), ('', 'G', 'ti-battery-charging|||G'))
        s = self.de(self.maquina('srv-hpe', 'Servidor', fabricante='Hewlett Packard Enterprise'))
        self.assertEqual((s.derecha, s.letras), ('', 'HPE'))           # no es HP: sin su logo
        s = self.de(self.maquina('pc-sin', categoria=None))
        self.assertEqual((s.grande, s.derecha, s.letras, s.tipo), ('ti-device-unknown', '', '', 'otro'))

    def test_un_logo_no_se_repite(self):
        nas = self.maquina('nas-prueba', 'NAS', fabricante='Synology Inc.', so='Synology DSM 7.2', familia='firmware')
        sw = self.maquina('sw-prueba', 'Switch', fabricante='Cisco Systems', so='Cisco IOS XE 17', familia='firmware')
        s_nas, s_sw = self.de(nas, sw)
        self.assertEqual((s_nas.grande, s_nas.izquierda, s_nas.derecha), ('si-synology', 'ti-database', ''))
        self.assertEqual((s_sw.grande, s_sw.izquierda, s_sw.derecha), ('ti-topology-star-3', '', 'si-cisco'))

    def test_los_grupos(self):
        a = self.maquina('nas-a', 'NAS', fabricante='QNAP Systems', so='QTS 5.1', familia='firmware')
        b = self.maquina('nas-b', 'NAS', fabricante='Globex', so='QTS 5.2', familia='firmware')
        s = simbolos.comun(self.de(a, b))
        self.assertEqual(s.plataforma.clave, 'qnap')
        self.assertEqual(s.motivo, '')                  # motivos distintos: solo el nombre
        self.assertEqual((s.marca, s.fabricante, s.letras), (None, '', ''))

    def test_motivos_cortos(self):
        m = self.maquina('srv-largo', 'Servidor')
        SoftwareInstalado.objects.create(maquina=m, software=Software.objects.create(nombre='TrueNAS ' + 'x' * 90))
        self.assertLessEqual(len(self.de(m).motivo), simbolos.LETRAS_MOTIVO + len('software instalado «»'))

    def test_cuatro_consultas_sean_cuantas_sean(self):
        maquinas = []
        for i in range(6):
            m = self.maquina(f'pc-n{i}', fabricante='Lenovo')
            PuertoAbierto.objects.create(ip=m.ip_principal, puerto=8006, servicio='proxmox')
            SoftwareInstalado.objects.create(maquina=m, software=Software.objects.create(nombre=f'Proxmox VE {i}'))
            maquinas.append(m)
        leidas = list(Maquina.objects.select_related('categoria', 'modelo__fabricante', 'sistema_operativo',
                                                     'cluster').filter(pk__in=[m.pk for m in maquinas]))
        with self.assertNumQueries(4):
            todos = simbolos.de_maquinas(leidas, simbolos.fuentes_de(self.admin))
        self.assertEqual({s.grande for s in todos.values()}, {'si-proxmox'})
        with self.assertNumQueries(0):
            self.assertEqual(simbolos.de_maquinas([], simbolos.FUENTES), {})
        # lo que no puede ver quien mira, ni se lee
        with self.assertNumQueries(1):
            simbolos.de_maquinas(leidas, frozenset({'software'}))
        with self.assertNumQueries(0):
            simbolos.de_maquinas(leidas, frozenset())

    def test_la_leyenda(self):
        pcs = [self.maquina(f'pc-l{i}', fabricante='Dell Inc.', so='Windows 11 Pro', familia='windows')
               for i in range(3)]
        sai = self.maquina('sai-l', 'SAI', fabricante='Globex')
        esx = self.maquina('esx-l', 'Hipervisor', fabricante='Lenovo', so='VMware ESXi 8.0', familia='hipervisor')
        todos = self.de(*pcs, sai, esx)
        grupos = {g['clave']: g for g in simbolos.leyenda((s, m.categoria.nombre)
                                                          for s, m in zip(todos, [*pcs, sai, esx]))}
        self.assertEqual([g['clave'] for g in grupos.values()], ['tipos', 'plataformas', 'sistemas', 'marcas'])
        tipos = grupos['tipos']['filas']
        self.assertEqual((tipos[0]['nombre'], tipos[0]['n'], tipos[0]['dibujo']), ('Sobremesa', 3, 'ti-devices-pc'))
        self.assertEqual([f['nombre'] for f in grupos['plataformas']['filas']], ['VMware ESXi'])
        self.assertEqual(grupos['plataformas']['filas'][0]['ancho'], 56)          # un rótulo: más ancho
        self.assertEqual([f['nombre'] for f in grupos['sistemas']['filas']], ['Windows'])
        marcas = {f['nombre']: f for f in grupos['marcas']['filas']}
        self.assertEqual(marcas['Dell']['n'], 3)
        self.assertEqual((marcas['Globex']['dibujo'], marcas['Globex']['letras']), ('', 'G'))
        self.assertTrue(marcas['Dell']['estilo'].startswith('--m:#'))


class LasPaginas(PruebaWeb):
    """Los dos mapas con sus símbolos: el de un PC con Proxmox (y por qué), los dibujos una vez, la leyenda y lo que
    viene de los datos, escapado."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        sede = Sede.objects.create(nombre='Sede de las páginas')
        sala = Ubicacion.objects.create(sede=sede, nombre='Sala de las páginas')
        dell = Fabricante.objects.create(nombre='Dell Inc.')
        raro = Fabricante.objects.create(nombre='<i>Globex</i> & Co')
        cls.sw = Maquina.objects.create(nombre='sw-paginas', categoria=cat['Switch'], sede=sede, ubicacion=sala,
                                        modelo=Modelo.objects.create(fabricante=raro, nombre='GX-1'))
        cls.pc = Maquina.objects.create(nombre='pc-paginas', categoria=cat['Sobremesa'], sede=sede, ubicacion=sala,
                                        modelo=Modelo.objects.create(fabricante=dell, nombre='OptiPlex de prueba'),
                                        sistema_operativo=SistemaOperativo.objects.create(
                                            nombre='Debian de las páginas', familia='linux'))
        cls.pc.ip_principal = DireccionIP.objects.create(direccion=inet('192.0.2.80/24'), maquina=cls.pc)
        cls.pc.save()
        SoftwareInstalado.objects.create(maquina=cls.pc, software=Software.objects.create(nombre='proxmox-ve'))
        a = PuertoRed.objects.create(maquina=cls.sw, puerto='1', velocidad=1000)
        b = PuertoRed.objects.create(maquina=cls.pc, puerto='eth0', velocidad=1000)
        Enlace.objects.create(equipo_a=cls.sw, puerto_a=a, equipo_b=cls.pc, puerto_b=b)

    def test_el_mapa(self):
        html = self.abre(reverse('conexiones:mapa')).content.decode()
        self.assertIn("conexiones/simbolos.css", html)
        self.assertIn('<symbol id="inv-d-si-proxmox"', html)               # el ejemplo de la leyenda
        self.assertIn('id="mapa-leyenda-simbolos"', html)
        self.assertIn('Un PC de sobremesa con Proxmox VE, de Dell', html)
        datos = json.loads(self.abre(reverse('conexiones:mapa_datos')).content)
        nodos = {e['data'].get('nombre') or e['data'].get('label'): e['data'] for e in datos['elementos']
                 if e['data'].get('tipo') == 'maquina'}
        pc = next(d for n, d in nodos.items() if n and 'pc-paginas' in n)
        self.assertEqual(pc['figura'], 'si-proxmox|ti-devices-pc|si-dell|')
        self.assertEqual((pc['info']['plataforma'], pc['info']['sistema']),
                         ('Proxmox VE (software instalado «proxmox-ve»)', 'Debian de las páginas'))
        sw = next(d for n, d in nodos.items() if n and 'sw-paginas' in n)
        self.assertEqual(sw['figura'], 'ti-topology-star-3|||IGI')      # solo letras: «i», «Globex», «i»
        self.assertLessEqual({'si-proxmox', 'ti-devices-pc', 'si-dell', 'ti-topology-star-3'}, set(datos['dibujos']))
        self.assertEqual(datos['dibujos']['si-dell']['r'], 1)
        self.assertEqual(datos['dibujos']['ti-devices-pc']['r'], 0)
        marcas = next(g for g in datos['leyenda'] if g['clave'] == 'marcas')['filas']
        self.assertIn('<i>Globex</i> & Co', [f['nombre'] for f in marcas])      # tal cual: el script usa textContent
        js = (RAIZ / 'conexiones' / 'static' / 'conexiones' / 'mapa.js').read_text(encoding='utf-8')
        cuerpo = js[js.index('function leyenda(grupos)'):js.index('function pon(datos')]
        self.assertNotIn('innerHTML', cuerpo)
        self.assertIn('textContent', cuerpo)

    def test_la_vista_de_cables(self):
        html = self.abre(reverse('conexiones:diagrama')).content.decode()
        self.assertIn("conexiones/simbolos.css", html)
        self.assertEqual(html.count('<symbol id="inv-d-si-proxmox"'), 1)
        self.assertRegex(html, r'<use href="#inv-f\d+" x="[\d.]+" y="[\d.]+"/>')
        self.assertIn('Plataforma: Proxmox VE (software instalado «proxmox-ve»)\n'
                      'Sistema operativo: Debian de las páginas', html)
        self.assertIn('id="leyenda-simbolos"', html)
        self.assertNotIn('<i>Globex', html)
        self.assertIn('&lt;i&gt;Globex&lt;/i&gt; &amp; Co', html)
        # las iniciales, más pequeñas cuantas más letras (simbolos.css): caben en su insignia
        self.assertIn('<text x="31" y="3" class="inv-sim-letras inv-sim-letras-3">IGI</text>', html)
        css = (RAIZ / 'conexiones' / 'static' / 'conexiones' / 'simbolos.css').read_text(encoding='utf-8')
        self.assertIn('.inv-sim-letras-3 { font-size: 6.25px; }', css)
        self.assertIn('.inv-sim-letras-4 { font-size: 5px; }', css)
        self.assertNotIn('Fabricante: ', html)          # ya va en su modelo
        # los números de los dibujos, con punto (la plantilla pondría coma decimal)
        self.assertNotRegex(html, r'(?:width|height|x|y|viewBox)="[-\d. ]*,')
        self.assertEqual(simbolos._en_leyenda('si-vmware')['alto'], '10.99')

    def test_lo_que_no_puede_ver_no_sale(self):
        """Quien solo puede ver los enlaces no ve en el mapa (sus datos y el panel) ni en la vista de cables la
        plataforma que sale de lo que no puede ver (el software instalado: ni su logo ni su nombre) ni el sistema
        operativo de las máquinas; con los permisos, sí."""
        def mira(quien):
            self.client.force_login(quien)
            datos = json.loads(self.abre(reverse('conexiones:mapa_datos')).content)
            pc = next(e['data'] for e in datos['elementos'] if e['data'].get('nombre') == 'pc-paginas')
            return pc, datos, self.abre(reverse('conexiones:diagrama')).content.decode()
        pc, datos, html = mira(usuario('view_enlace'))
        self.assertEqual((pc['figura'], pc['info']['plataforma'], pc['info']['sistema']),
                         ('ti-devices-pc||si-dell|', '', ''))
        self.assertNotIn('si-proxmox', datos['dibujos'])
        for texto in ('proxmox-ve', 'Debian de las páginas'):
            self.assertNotIn(texto, json.dumps(datos, ensure_ascii=False))
            self.assertNotIn(texto, html)
        self.assertNotIn('\nPlataforma: ', html)             # en el title de su caja (el ejemplo de la leyenda, sí)
        self.assertNotIn('\nSistema operativo: ', html)
        pc, datos, html = mira(usuario('view_enlace', 'view_softwareinstalado', 'view_maquina'))
        self.assertEqual((pc['figura'], pc['info']['sistema']), ('si-proxmox|ti-devices-pc|si-dell|',
                                                                  'Debian de las páginas'))
        self.assertIn('Plataforma: Proxmox VE (software instalado «proxmox-ve»)', html)

    def test_el_buscador_no_lee_los_simbolos(self):
        """Lo que no sale en el mapa (mapa_buscar.fuera_del_mapa) lee el mapa sin dibujarlo: sin las consultas de los
        símbolos."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from .mapa_buscar import fuera_del_mapa
        with CaptureQueriesContext(connection) as consultas:
            fuera_del_mapa({'q': 'pc-paginas'}, self.admin)
        sql = ' '.join(c['sql'] for c in consultas.captured_queries)
        for tabla in ('aplicaciones_despliegue', 'aplicaciones_softwareinstalado', 'red_puertoabierto',
                      'descubrimiento_webencontrada'):
            self.assertNotIn(tabla, sql)


class LaVistaDeCables(PruebaWeb):
    """Lo dibujado en la vista de cables y su leyenda: lo mismo (un icono propio que no va dibujado, con el de su
    tipo; en las filas de un racimo, solo lo de en medio y sin rótulos), y nada de lo que no se dibuja."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        pantalla = CategoriaMaquina.objects.create(nombre='Pantalla', tipo='usuario', icono_propio='ti-device-tv')
        sede = Sede.objects.create(nombre='Sede de la vista de cables')
        sala = Ubicacion.objects.create(sede=sede, nombre='Sala de la vista de cables')
        sw = Maquina.objects.create(nombre='sw-cables', categoria=cat['Switch'], sede=sede, ubicacion=sala)
        dsm = SistemaOperativo.objects.create(nombre='Synology DSM 7.2', familia='firmware')
        synology = Fabricante.objects.create(nombre='Synology Inc.')
        maquinas = [Maquina.objects.create(nombre=f'nas-cables-{i}', categoria=cat['NAS'], sede=sede, ubicacion=sala,
                                           sistema_operativo=dsm,
                                           modelo=Modelo.objects.create(fabricante=synology, nombre=f'DS-{i}'))
                    for i in range(3)]
        maquinas += [Maquina.objects.create(nombre=f'pantalla-{i}', categoria=pantalla, sede=sede, ubicacion=sala)
                     for i in range(2)]
        for i, m in enumerate(maquinas):
            Enlace.objects.create(equipo_a=sw, puerto_a=PuertoRed.objects.create(maquina=sw, puerto=str(i)),
                                  equipo_b=m, puerto_b=PuertoRed.objects.create(maquina=m, puerto='eth0'))

    def test_lo_dibujado_y_su_leyenda(self):
        html = self.abre(reverse('conexiones:diagrama')).content.decode()
        figuras = dict(re.findall(r'<g id="(inv-f\d+)" class="inv-t-\w+">(.*?)</g>', html))
        # los NAS, en las filas de un racimo: el icono del NAS, no el rótulo de Synology (no se leería)
        filas = re.findall(r'<use href="#(inv-f\d+)" x="[\d.]+" y="[\d.]+"/>\s*<text[^>]*>nas-cables-0<', html)
        self.assertTrue(filas)
        self.assertEqual(figuras[filas[0]], '<use href="#inv-d-ti-database" x="0" y="0" width="18" height="18"/>')
        self.assertIn('Plataforma: Synology DSM (sistema operativo «Synology DSM 7.2»)', html)
        # la pantalla (un icono propio que no va dibujado): en su fila y en la leyenda, el de su tipo (el menú sí
        # lleva el suyo, con la fuente de iconos)
        leyenda = html[html.index('id="leyenda-simbolos"'):]
        self.assertNotIn('ti-device-tv', leyenda)
        self.assertNotIn('ti-device-tv', html[html.index('<svg class="inv-sprite"'):html.index('</defs></svg>')])
        self.assertRegex(leyenda, r'<use href="#inv-d-ti-device-desktop" width="24" height="24"/></svg>Pantalla ')
        # lo que no se dibuja en una fila (las insignias), tampoco en la leyenda; lo de en medio, sí
        self.assertNotIn('Synology DSM <span', leyenda)
        self.assertRegex(leyenda, r'</svg>NAS <span class="text-secondary">\(3\)</span>')
        self.assertNotIn('Fabricantes', leyenda)

    def test_sin_nada_dibujado_sin_leyenda(self):
        """Una sección con demasiados equipos no dibuja nada: ni sus figuras van en la página ni sale la leyenda."""
        with patch('conexiones.diagrama.TOPE_NODOS', 2):
            html = self.abre(reverse('conexiones:diagrama')).content.decode()
        self.assertIn('demasiados para dibujarlos', html)
        self.assertNotIn('<g id="inv-f', html)
        self.assertNotIn('id="leyenda-simbolos"', html)
        self.assertNotIn('<symbol id="inv-d-', html)


class NoCrecen(ConsultasFijas):
    """Las consultas de los dos mapas no crecen con las máquinas con señales de plataforma."""

    def test_los_dos_mapas(self):
        cat = CategoriaMaquina.objects.get(nombre='Sobremesa')
        sede = Sede.objects.create(nombre='Sede de las consultas')
        sala = Ubicacion.objects.create(sede=sede, nombre='Sala de las consultas')
        sw = Maquina.objects.create(nombre='sw-consultas', categoria=CategoriaMaquina.objects.get(nombre='Switch'),
                                    sede=sede, ubicacion=sala)

        def crea(desde, hasta):
            for i in range(desde, hasta):
                f = Fabricante.objects.create(nombre=f'Fabricante {i}')
                m = Maquina.objects.create(nombre=f'pc-consultas-{i}', categoria=cat, sede=sede, ubicacion=sala,
                                           modelo=Modelo.objects.create(fabricante=f, nombre=f'M{i}'),
                                           sistema_operativo=SistemaOperativo.objects.create(
                                               nombre=f'Ubuntu {i}', familia='linux'))
                ip = DireccionIP.objects.create(direccion=inet(f'192.0.2.{100 + i}/24'), maquina=m)
                p = PuertoAbierto.objects.create(ip=ip, puerto=8006, servicio='proxmox')
                WebEncontrada.objects.create(puerto=p, titulo=f'Proxmox VE {i}')
                SoftwareInstalado.objects.create(maquina=m, software=Software.objects.create(nombre=f'pfSense {i}'))
                a = PuertoRed.objects.create(maquina=sw, puerto=str(i))
                b = PuertoRed.objects.create(maquina=m, puerto='eth0')
                Enlace.objects.create(equipo_a=sw, puerto_a=a, equipo_b=m, puerto_b=b)
        self.no_crecen([reverse('conexiones:mapa_datos'), reverse('conexiones:diagrama')], crea)


class LaGuia(SimpleTestCase):
    """La guía de los dos mapas cuenta los iconos y el orden de las señales como el código."""

    def test_la_guia(self):
        for pagina in ('mapa-de-red.md', 'diagrama-de-red.md'):
            texto = (GUIA / pagina).read_text(encoding='utf-8')
            with self.subTest(pagina=pagina):
                for frase in ('Proxmox', '8006', 'iniciales', 'sistema operativo', 'clúster'):
                    self.assertIn(frase, texto)
                orden = texto[texto.index('su clúster'):]
                orden = [orden.find(x) for x in ('su clúster', 'su sistema operativo', 'una aplicación desplegada',
                                                 'su software instalado', 'un puerto abierto', 'una web')]
                self.assertNotIn(-1, orden)
                self.assertEqual(orden, sorted(orden))
