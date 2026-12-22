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

from django.conf import settings
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase
from django.urls import reverse

from aplicaciones.models import Aplicacion, Despliegue, Software, SoftwareInstalado
from descubrimiento.models import WebEncontrada
from escaner.puertos import SERVICIOS
from maquinas.models import (CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo, Plataforma,
                             SistemaOperativo)
from nucleo import iconos
from nucleo.pruebas import ConsultasFijas, PruebaWeb, inet
from red.models import DireccionIP, EstadoPuerto, PuertoAbierto
from ubicaciones.models import Sede, Ubicacion

from . import simbolos
from .models import Enlace, PuertoRed

GUIA = Path(settings.BASE_DIR) / 'docs' / 'guia'
RAIZ = Path(settings.BASE_DIR)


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
        for texto in ('Proxmox VE', 'Hyper-V', 'TrueNAS SCALE', 'pfSense', 'Synology DSM'):
            self.assertTrue(patron.search(texto), texto)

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

    def de(self, *maquinas):
        leidas = Maquina.objects.select_related('categoria', 'modelo__fabricante', 'sistema_operativo', 'cluster')
        s = simbolos.de_maquinas(leidas.filter(pk__in=[m.pk for m in maquinas]))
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
        PuertoAbierto.objects.create(ip=pc.ip_principal, puerto=8006, servicio='proxmox')
        s = self.de(pc)
        self.assertEqual((s.grande, s.izquierda, s.derecha), ('si-proxmox', 'ti-devices-pc', 'si-dell'))
        self.assertEqual(s.texto_plataforma, 'Proxmox VE (puerto 8006 abierto)')
        self.assertEqual(s.figura, 'si-proxmox|ti-devices-pc|si-dell|')
        self.assertEqual(s.lineas(), ['Plataforma: Proxmox VE (puerto 8006 abierto)'])
        # un puerto cerrado ya no dice nada
        PuertoAbierto.objects.filter(ip=pc.ip_principal).update(estado=EstadoPuerto.CERRADO)
        self.assertIsNone(self.de(pc).plataforma)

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
            todos = simbolos.de_maquinas(leidas)
        self.assertEqual({s.grande for s in todos.values()}, {'si-proxmox'})
        with self.assertNumQueries(0):
            self.assertEqual(simbolos.de_maquinas([]), {})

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
                                        modelo=Modelo.objects.create(fabricante=dell, nombre='OptiPlex de prueba'))
        cls.pc.ip_principal = DireccionIP.objects.create(direccion=inet('192.0.2.80/24'), maquina=cls.pc)
        cls.pc.save()
        PuertoAbierto.objects.create(ip=cls.pc.ip_principal, puerto=8006, servicio='proxmox')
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
        self.assertIn('Proxmox VE (puerto 8006 abierto)', json.dumps(pc, ensure_ascii=False))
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
        self.assertIn('Plataforma: Proxmox VE (puerto 8006 abierto)', html)
        self.assertIn('id="leyenda-simbolos"', html)
        self.assertNotIn('<i>Globex', html)
        self.assertIn('&lt;i&gt;Globex&lt;/i&gt; &amp; Co', html)
        self.assertIn('class="inv-sim-letras">IGI</text>', html)
        self.assertNotIn('Fabricante: ', html)          # ya va en su modelo
        # los números de los dibujos, con punto (la plantilla pondría coma decimal)
        self.assertNotRegex(html, r'(?:width|height|x|y|viewBox)="[-\d. ]*,')
        self.assertEqual(simbolos._en_leyenda('si-vmware')['alto'], '10.99')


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
