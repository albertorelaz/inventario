"""
El botón «Conectar» de la ficha de una máquina (maquinas/conectar.py):
- la dirección de un acceso de RDP o SSH solo vale si es un equipo (con su puerto y su usuario): nada de espacios,
  saltos de línea, rutas ni otros protocolos, para que nada se cuele en el fichero .rdp ni en el enlace;
- el .rdp lleva solo el equipo (y el usuario del acceso), ni contraseña ni nada más, y se baja con el nombre de la
  máquina;
- sin un acceso, por la IP principal: escritorio remoto a un Windows o a un equipo de usuario, SSH a un Linux o a uno de
  red, su web si tiene el 443 o el 80 abiertos; nada a una impresora sin puertos abiertos ni a una retirada;
- los permisos: ver la máquina para su .rdp y ver los accesos para el de un acceso.
Todo inventado, con IPs de documentación (192.0.2.0/24, 2001:db8::/32).
"""
from django.urls import reverse

from nucleo.pruebas import PruebaWeb, inet
from red.models import DireccionIP, PuertoAbierto

from . import conectar
from .conectar import Destino, destino
from .models import Acceso, CategoriaMaquina, Maquina, SistemaOperativo


class Direcciones(PruebaWeb):
    def test_las_que_valen(self):
        casos = {
            ('192.0.2.10', 'rdp'): Destino('192.0.2.10'),
            ('rdp://192.0.2.10:3390', 'rdp'): Destino('192.0.2.10', 3390),
            ('RDP://srv-web.ejemplo.local/', 'rdp'): Destino('srv-web.ejemplo.local'),
            ('EJEMPLO\\admin@192.0.2.10', 'rdp'): Destino('192.0.2.10', None, 'EJEMPLO\\admin'),
            ('ssh://admin@srv-web:2222', 'ssh'): Destino('srv-web', 2222, 'admin'),
            ('[2001:db8::1]:22', 'ssh'): Destino('2001:db8::1', 22),
            ('2001:db8::1', 'ssh'): Destino('2001:db8::1'),
            ('  192.0.2.10  ', 'ssh'): Destino('192.0.2.10'),
        }
        for (texto, esquema), esperado in casos.items():
            with self.subTest(texto):
                self.assertEqual(destino(texto, esquema), esperado)

    def test_las_que_no(self):
        for texto, esquema in [
            ('192.0.2.10\r\nusername:s:otro', 'rdp'),     # una línea más en el .rdp
            ('192.0.2.10\nalternate shell:s:cmd', 'rdp'),
            ('mstsc /v:192.0.2.10', 'rdp'),                # con espacios
            ('https://192.0.2.10', 'rdp'),                 # otro protocolo (eso es un enlace web)
            ('ssh://192.0.2.10', 'rdp'),
            ('rdp://192.0.2.10/ruta', 'rdp'),
            ('192.0.2.10:0', 'rdp'), ('192.0.2.10:70000', 'rdp'), ('192.0.2.10:3x', 'rdp'),
            ('a\\b\\c@192.0.2.10', 'rdp'),
            ('EJEMPLO\\admin@srv-web', 'ssh'),             # en SSH, sin dominio
            ('-oProxyCommand=algo', 'ssh'),                # una opción, no un equipo
            ('srv_web', 'ssh'), ('srv-web..local', 'ssh'), ('[2001:db8::1', 'ssh'), ('[srv-web]:22', 'ssh'),
            ('fe80::1%eth0', 'ssh'), ('sérvidor', 'ssh'), ('', 'ssh'), (None, 'ssh'), ('x' * 301, 'ssh'),
        ]:
            with self.subTest(texto):
                self.assertIsNone(destino(texto, esquema))

    def test_el_fichero_rdp_y_los_comandos(self):
        self.assertEqual(conectar.fichero_rdp(Destino('192.0.2.10')), b'full address:s:192.0.2.10\r\n')
        self.assertEqual(conectar.fichero_rdp(Destino('192.0.2.10', 3389, 'EJEMPLO\\admin')),
                         b'full address:s:192.0.2.10\r\nusername:s:EJEMPLO\\admin\r\n')
        self.assertEqual(conectar.fichero_rdp(Destino('2001:db8::1', 3390)), b'full address:s:[2001:db8::1]:3390\r\n')
        self.assertEqual(conectar.comando_rdp(Destino('192.0.2.10', 3390)), 'mstsc /v:192.0.2.10:3390')
        self.assertEqual(conectar.enlace_ssh(Destino('srv-web', 22, 'admin')), 'ssh://admin@srv-web')
        self.assertEqual(conectar.comando_ssh(Destino('srv-web', 2222, 'admin')), 'ssh -p 2222 admin@srv-web')
        self.assertEqual(conectar.nombre_de_fichero('PC de Oficina/42'), 'PC_de_Oficina_42.rdp')
        self.assertEqual(conectar.nombre_de_fichero('ññ'), 'maquina.rdp')


class BotonConectar(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.filter(
            nombre__in=('Sobremesa', 'Servidor', 'Switch', 'Impresora'))}
        cls.windows = SistemaOperativo.objects.create(nombre='Windows 11', familia='windows', version='11')
        cls.pc = cls._con_ip('PC-PRUEBA-01', categoria['Sobremesa'], '192.0.2.21', sistema_operativo=cls.windows)
        cls.linux = cls._con_ip('srv-prueba', categoria['Servidor'], '192.0.2.22', sistema_operativo=cls.d.debian)
        cls.switch = cls._con_ip('sw-prueba', categoria['Switch'], '192.0.2.23')
        cls.impresora = cls._con_ip('imp-prueba', categoria['Impresora'], '192.0.2.24')

    @classmethod
    def _con_ip(cls, nombre, categoria, ip, **campos):
        m = Maquina.objects.create(nombre=nombre, categoria=categoria, sede=cls.d.sede, **campos)
        m.ip_principal = DireccionIP.objects.create(direccion=inet(f'{ip}/24'), maquina=m)
        m.save()
        return m

    def principal(self, maquina):
        return self.abre(maquina.get_absolute_url()).context['conectar'].principal

    def test_un_windows_por_escritorio_remoto(self):
        r = self.abre(self.pc.get_absolute_url())
        p = r.context['conectar'].principal
        self.assertEqual((p.tipo, p.donde, p.comando), ('rdp', '192.0.2.21', 'mstsc /v:192.0.2.21'))
        url = reverse('maquinas:maquina_rdp', args=[self.pc.pk])
        self.assertEqual(p.url, url)
        self.assertContains(r, f'href="{url}"')
        self.assertContains(r, 'data-inv-copiar="mstsc /v:192.0.2.21"')
        fichero = self.abre(url)
        self.assertEqual(fichero['Content-Type'], 'application/x-rdp')
        self.assertEqual(fichero['Content-Disposition'], 'attachment; filename="PC-PRUEBA-01.rdp"')
        self.assertEqual(fichero.content, b'full address:s:192.0.2.21\r\n')

    def test_un_linux_y_un_switch_por_ssh_y_una_impresora_por_su_web(self):
        for maquina, ip in ((self.linux, '192.0.2.22'), (self.switch, '192.0.2.23')):
            with self.subTest(maquina.nombre):
                p = self.principal(maquina)
                self.assertEqual((p.tipo, p.url, p.comando), ('ssh', f'ssh://{ip}', f'ssh {ip}'))
        self.assertIsNone(self.principal(self.impresora))
        self.assertNotContains(self.abre(self.impresora.get_absolute_url()), 'data-inv-conectar')
        PuertoAbierto.objects.create(ip=self.impresora.ip_principal, puerto=443)
        p = self.principal(self.impresora)
        self.assertEqual((p.tipo, p.url, p.nueva_pestana), ('web', 'https://192.0.2.24/', True))
        # un puerto que dejó de verse no cuenta
        PuertoAbierto.objects.filter(ip=self.impresora.ip_principal).update(estado='cerrado')
        self.assertIsNone(self.principal(self.impresora))

    def test_los_puertos_abiertos_dicen_lo_que_hay(self):
        PuertoAbierto.objects.create(ip=self.switch.ip_principal, puerto=3389)
        tipos = [o.tipo for o in self.abre(self.switch.get_absolute_url()).context['conectar'].opciones]
        self.assertEqual(tipos, ['rdp', 'ssh'])

    def test_sin_ip_principal_o_retirada_no_hay_boton(self):
        # una retirada, ni por su IP principal ni por sus accesos (pueden ser ya de otro equipo), ni su .rdp
        rdp = Acceso.objects.create(maquina=self.pc, tipo='rdp', direccion='192.0.2.21')
        ssh = Acceso.objects.create(maquina=self.pc, tipo='ssh', direccion='admin@192.0.2.21')
        self.abre(reverse('maquinas:acceso_rdp', args=[rdp.pk]))
        self.pc.estado = 'retirada'
        self.pc.save()
        self.assertIsNone(self.principal(self.pc))
        r = self.abre(self.pc.get_absolute_url())
        self.assertEqual(r.context['conectar'].opciones, [])
        self.assertNotContains(r, reverse('maquinas:acceso_rdp', args=[rdp.pk]))
        self.assertNotContains(r, f'href="ssh://{ssh.direccion}"')
        self.abre(reverse('maquinas:acceso_rdp', args=[rdp.pk]), 404)
        self.abre(reverse('maquinas:maquina_rdp', args=[self.pc.pk]), 404)
        sin_ip = Maquina.objects.create(nombre='PC-SIN-IP', categoria=self.pc.categoria, sede=self.d.sede)
        self.assertIsNone(self.principal(sin_ip))
        self.abre(reverse('maquinas:maquina_rdp', args=[sin_ip.pk]), 404)

    def test_los_accesos_van_primero_y_se_enlazan(self):
        rdp = Acceso.objects.create(maquina=self.linux, tipo='rdp', direccion='EJEMPLO\\admin@192.0.2.22:3390')
        ssh = Acceso.objects.create(maquina=self.linux, tipo='ssh', direccion='ssh://root@192.0.2.22')
        roto = Acceso.objects.create(maquina=self.linux, tipo='rdp', direccion='192.0.2.22\r\nalternate shell:s:x')
        web = Acceso.objects.create(maquina=self.linux, tipo='gestion', direccion='https://192.0.2.122')
        r = self.abre(self.linux.get_absolute_url())
        opciones = r.context['conectar'].opciones
        self.assertEqual([(o.tipo, o.origen) for o in opciones],
                         [('rdp', 'acceso'), ('ssh', 'acceso'), ('web', 'acceso')])
        url_rdp = reverse('maquinas:acceso_rdp', args=[rdp.pk])
        self.assertEqual(opciones[0].url, url_rdp)
        self.assertEqual(opciones[1].url, 'ssh://root@192.0.2.22')
        self.assertEqual(opciones[2].url, web.direccion)
        self.assertContains(r, f'href="{url_rdp}"')
        self.assertContains(r, 'href="ssh://root@192.0.2.22"')
        fichero = self.abre(url_rdp)
        self.assertEqual(fichero.content, b'full address:s:192.0.2.22:3390\r\nusername:s:EJEMPLO\\admin\r\n')
        self.assertEqual(fichero['Content-Disposition'], 'attachment; filename="srv-prueba.rdp"')
        # el que no es solo un equipo no se ofrece ni se baja
        self.abre(reverse('maquinas:acceso_rdp', args=[roto.pk]), 404)
        self.abre(reverse('maquinas:acceso_rdp', args=[ssh.pk]), 404)

    def test_sin_sistema_el_acceso_dice_como_se_entra(self):
        servidor = Maquina.objects.create(nombre='srv-sin-sistema', categoria=self.linux.categoria, sede=self.d.sede)
        servidor.ip_principal = DireccionIP.objects.create(direccion=inet('192.0.2.25/24'), maquina=servidor)
        servidor.save()
        # sin sistema ni accesos, un servidor puede ser cualquiera de los dos
        self.assertEqual([o.tipo for o in self.abre(servidor.get_absolute_url()).context['conectar'].opciones],
                         ['rdp', 'ssh'])
        # con un acceso SSH apuntado, no se adivina el escritorio remoto
        Acceso.objects.create(maquina=servidor, tipo='ssh', direccion='admin@192.0.2.25')
        opciones = self.abre(servidor.get_absolute_url()).context['conectar'].opciones
        self.assertEqual([(o.tipo, o.url) for o in opciones], [('ssh', 'ssh://admin@192.0.2.25')])
        # salvo que lo diga su sistema o el escáner vea el 3389 abierto
        PuertoAbierto.objects.create(ip=servidor.ip_principal, puerto=3389)
        self.assertEqual([o.tipo for o in self.abre(servidor.get_absolute_url()).context['conectar'].opciones],
                         ['rdp', 'ssh'])

    def test_permisos(self):
        acceso = Acceso.objects.create(maquina=self.pc, tipo='rdp', direccion='192.0.2.21')
        urls = (reverse('maquinas:maquina_rdp', args=[self.pc.pk]), reverse('maquinas:acceso_rdp', args=[acceso.pk]))
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        for url in urls:
            self.abre(url)
        self.client.logout()
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user('sin.permisos', '', None))
        for url in urls:
            self.abre(url, 403)
