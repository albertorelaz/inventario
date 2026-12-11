"""
Pruebas de manage.py snmp --software (escaner/management/commands/snmp.py): lo leído, comparado con el catálogo de
software y con la máquina del inventario, sin guardar nada; --maquina y sus errores, antes de preguntar la comunidad.
Sin red: lee_ya y getpass son de mentira. Las máquinas son inventadas (IPs de documentación) y los programas, paquetes
públicos o inventados.
"""
import io
import ipaddress
from datetime import timedelta
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from aplicaciones.models import OrigenSoftware, Software, SoftwareInstalado
from maquinas.models import CategoriaMaquina, Maquina
from nucleo.models import Ajustes
from red.models import DireccionIP

from .snmp import lectura as L

LEIDOS = ('Apache Tomcat 9.0.85', 'tomcat9_9.0.70-2_all', 'libc6_2.36-9+deb12u4_amd64', 'fonts-noto-core_20201225-1_all',
          '---')


def leida(*programas, nombre='srv-ejemplo'):
    return L.Lectura(L.Sistema(nombre=nombre), software=[L.SoftwareLeido(p, 4) for p in programas or LEIDOS])


class SnmpSoftware(TestCase):
    @classmethod
    def setUpTestData(cls):
        servidor = CategoriaMaquina.objects.filter(tipo='servidor').order_by('pk').first()
        cls.srv = Maquina.objects.create(nombre='srv-ejemplo', categoria=servidor)
        cls.switch = Maquina.objects.create(nombre='sw-ejemplo', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        cls.tomcat = Software.objects.create(nombre='Apache Tomcat', version='9.0')
        cls.libc6 = Software.objects.create(nombre='libc6', version='2.36-9+deb12u4', automatico=True)
        cls.viejo = Software.objects.create(nombre='libssl1.1', version='1.1.1w-0+deb11u1', automatico=True)
        hace = timezone.now() - timedelta(days=10)
        cls.instalado_viejo = SoftwareInstalado.objects.create(maquina=cls.srv, software=cls.viejo,
                                                               origen=OrigenSoftware.AUTOMATICO, ultima_vez=hace)
        SoftwareInstalado.objects.create(maquina=cls.srv, software=cls.libc6, origen=OrigenSoftware.AUTOMATICO,
                                         ultima_vez=hace)
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(software_que_no_se_apunta='fonts-*')

    def lanza(self, *argumentos, host='192.0.2.10', lectura=None):
        salida = io.StringIO()
        with mock.patch('escaner.management.commands.snmp.getpass', return_value='publica') as getpass, \
                mock.patch('escaner.management.commands.snmp.lee_ya', return_value=lectura or leida()):
            try:
                call_command('snmp', host, *argumentos, stdout=salida)
            except CommandError as e:
                return str(e), getpass
        return salida.getvalue(), getpass

    def con_ip(self, maquina, ip='192.0.2.10/24'):
        direccion = DireccionIP.objects.create(direccion=ipaddress.ip_interface(ip), maquina=maquina,
                                               estado='asignada')
        Maquina.objects.filter(pk=maquina.pk).update(ip_principal=direccion)

    def test_los_errores_de_maquina_antes_de_preguntar(self):
        retirada = Maquina.objects.create(nombre='srv-retirado', categoria=self.srv.categoria, estado='retirada')
        for argumentos, error in (
                (('--maquina', 'srv-ejemplo'), '--maquina va con --software.'),
                (('--software', '--json', '--maquina', 'srv-ejemplo'),
                 '--maquina no va con --json: el JSON es lo leído, sin compararlo con el inventario.'),
                (('--software', '--maquina', 'no-esta'), 'No hay ninguna máquina «no-esta» sin retirar en el inventario.'),
                (('--software', '--maquina', retirada.nombre),
                 'No hay ninguna máquina «srv-retirado» sin retirar en el inventario.'),
                (('--software', '--maquina', 'SW-EJEMPLO'), 'A «sw-ejemplo» no se le apunta software: es un equipo de '
                                                           'red (o ya tiene puertos de red apuntados).')):
            with self.subTest(argumentos=argumentos):
                texto, getpass = self.lanza(*argumentos)
                self.assertEqual(texto, error)
                getpass.assert_not_called()

    def test_con_la_de_maquina(self):
        texto, getpass = self.lanza('--software', '--maquina', 'srv-ejemplo')
        getpass.assert_called_once()
        self.assertIn('Software instalado: 5', texto)
        for linea in ('Se darían de alta en el catálogo (1):', '  tomcat9 9.0.70-2  (leído «tomcat9_9.0.70-2_all»)',
                      'Casan con uno del catálogo escrito a mano (1):', '  Apache Tomcat 9.0 ← «Apache Tomcat 9.0.85»',
                      'Ya en el catálogo tal cual (1):', '  libc6 2.36-9+deb12u4',
                      'No se apuntan, por «Programas que no se apuntan» de Ajustes (1):', '  fonts-noto-core 20201225-1',
                      '1 textos sin letras ni cifras no se apuntan.',
                      'En «srv-ejemplo»: se apuntarían 2 y se pondrían al día 1.',
                      'Se quitarían de «srv-ejemplo» (1):'):
            self.assertIn(f'{linea}\n', texto)
        visto = timezone.localtime(self.instalado_viejo.ultima_vez).strftime('%d/%m/%Y')
        self.assertIn(f'  libssl1.1 1.1.1w-0+deb11u1: no se ve desde hace más de 7 días (visto por última vez el '
                      f'{visto}).', texto)
        self.assertIn('Se quitarían del catálogo 1 que ya no estarían en ninguna máquina.', texto)

    def test_lo_que_pasa_a_otro_y_lo_que_se_queda(self):
        leido = Software.objects.create(nombre='Apache Tomcat', version='9.0.85', automatico=True)
        SoftwareInstalado.objects.create(maquina=self.srv, software=leido, origen=OrigenSoftware.AUTOMATICO,
                                         ultima_vez=timezone.now())
        SoftwareInstalado.objects.filter(pk=self.instalado_viejo.pk).update(comentarios='Lo usa la web de ejemplo')
        texto, _ = self.lanza('--software', '--maquina', 'srv-ejemplo')
        for linea in ('En «srv-ejemplo»: se apuntarían 1 y se pondrían al día 1.',
                      'Pasarían a uno del catálogo escrito a mano en «srv-ejemplo» (1):',
                      '  Apache Tomcat 9.0.85: a «Apache Tomcat 9.0».',
                      'No se quitarían de «srv-ejemplo» (1): tienen comentarios, campos personalizados o notas de una '
                      'persona.', '  libssl1.1 1.1.1w-0+deb11u1.'):
            self.assertIn(f'{linea}\n', texto)
        self.assertNotIn('Se quitarían de «srv-ejemplo»', texto)

    def test_por_su_ip_principal(self):
        self.con_ip(self.srv)
        texto, _ = self.lanza('--software')
        self.assertIn('En «srv-ejemplo»: se apuntarían 2 y se pondrían al día 1.', texto)
        # por la IP y por el nombre a la vez: varias
        Maquina.objects.create(nombre='192.0.2.10', categoria=self.srv.categoria)
        texto, getpass = self.lanza('--software')
        self.assertEqual(texto, 'Hay varias máquinas con esa IP principal o ese nombre (192.0.2.10, srv-ejemplo): di '
                                'cuál con --maquina.')
        getpass.assert_not_called()

    def test_por_su_nombre(self):
        SoftwareInstalado.objects.create(maquina=self.srv, software=self.tomcat)
        texto, _ = self.lanza('--software', host='SRV-EJEMPLO')
        self.assertIn('En «srv-ejemplo»: se apuntarían 1 y se pondrían al día 1; 1 ya están apuntados a mano o '
                      'importados.', texto)

    def test_sin_maquina_o_de_red_solo_el_catalogo(self):
        texto, _ = self.lanza('--software', host='192.0.2.99')
        self.assertIn('Ninguna máquina sin retirar tiene esa IP principal o ese nombre: solo se enseña lo del '
                      'catálogo (con --maquina se elige una).', texto)
        self.assertIn('Se darían de alta en el catálogo (1):', texto)
        self.assertNotIn('Se quitarían de', texto)
        texto, _ = self.lanza('--software', host='sw-ejemplo')
        self.assertIn('A «sw-ejemplo» no se le apunta software: es un equipo de red (o ya tiene puertos de red '
                      'apuntados). Solo se enseña lo del catálogo.', texto)
        self.assertNotIn('En «sw-ejemplo»', texto)
        # un nombre que no es una IP no se busca como IP
        texto, _ = self.lanza('--software', host='srv-no-esta.example.org')
        self.assertIn('Ninguna máquina sin retirar', texto)

    def test_no_se_quita_nada_sin_la_tabla_entera(self):
        texto, _ = self.lanza('--software', '--maquina', 'srv-ejemplo', lectura=leida('---'))
        self.assertIn('No se quitaría nada de «srv-ejemplo»: la lectura no trae ningún programa que se entienda.', texto)
        with mock.patch('escaner.snmp.software.TOPE_SOFTWARE', 2):
            texto, _ = self.lanza('--software', '--maquina', 'srv-ejemplo', lectura=leida('uno 1.0', 'dos 1.0', 'tres 1.0'))
            self.assertIn('No se quitaría nada de «srv-ejemplo»: da más de 2 programas.', texto)

    def test_no_guarda_nada(self):
        antes = (Software.objects.count(), SoftwareInstalado.objects.count(),
                 Software.pgh_event_model.objects.count(), SoftwareInstalado.pgh_event_model.objects.count(),
                 list(SoftwareInstalado.objects.values_list('pk', 'ultima_vez').order_by('pk')))
        self.lanza('--software', '--maquina', 'srv-ejemplo')
        self.assertEqual(antes, (Software.objects.count(), SoftwareInstalado.objects.count(),
                                 Software.pgh_event_model.objects.count(),
                                 SoftwareInstalado.pgh_event_model.objects.count(),
                                 list(SoftwareInstalado.objects.values_list('pk', 'ultima_vez').order_by('pk'))))

    def test_caracteres_de_control(self):
        # en lo leído, fuera (snmp/software._limpio); en lo escrito al lanzarla, como en Python
        texto, _ = self.lanza('--software', '--maquina', 'srv-ejemplo', lectura=leida('paquete\x1b[31m 1.0'))
        self.assertNotIn('\x1b', texto)
        self.assertIn('  paquete [31m 1.0\n', texto)
        texto, _ = self.lanza('--software', '--maquina', 'no-esta\x1b[2J')
        self.assertEqual(texto, 'No hay ninguna máquina «no-esta\\x1b[2J» sin retirar en el inventario.')
