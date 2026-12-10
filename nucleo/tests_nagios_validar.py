"""
La exportación a Nagios, comprobada con el propio Nagios: «nagios -v» lee los ficheros del .zip y no da ni un error
ni un aviso. Con la red de ejemplo de tests_nagios.py, sola (con un contacto de prueba) y junto a la configuración de
serie del paquete de Debian (/etc/nagios4, que no se toca: se copia), y con los datos de ejemplo de la instalación.
Sin Nagios en el PC (en Debian o Ubuntu, `sudo apt-get install nagios4-core`), se saltan.
"""
import grp
import io
import os
import pwd
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from maquinas.models import Maquina

from .nagios import escribe, inventario
from .tests_nagios import CUANDO, crea_red_de_ejemplo, descomprime

BINARIO = next((shutil.which(b) for b in ('nagios4', 'nagios') if shutil.which(b)), None)
DE_SERIE = Path('/etc/nagios4/nagios.cfg')
RAIZ = 'https://inventario.example.org'
# lo que no admite el nagios.cfg de serie en los nombres de los objetos y en la salida de las comprobaciones
NO_EN_NOMBRES = "`~!$%^&*|'\"<>?,()="
NO_EN_SALIDAS = "`~$&|'\"<>"
# Nagios no arranca sin un contacto: uno de prueba en el grupo de los avisos, que no avisa a nadie
CONTACTO = """define command {
    command_name                    avisar-de-prueba
    command_line                    /bin/true
}

define contact {
    contact_name                    contacto-de-prueba
    alias                           Contacto de prueba
    contactgroups                   inv-avisos
    host_notification_period        inv-24x7
    service_notification_period     inv-24x7
    host_notification_options       d,u,r
    service_notification_options    w,u,c,r
    host_notification_commands      avisar-de-prueba
    service_notification_commands   avisar-de-prueba
}
"""


def valida(ficheros, con_la_de_serie=False):
    """(código, salida) de «nagios -v» con los ficheros ({nombre: texto}) en una carpeta «inventario»: sola o en
    una copia del nagios.cfg de serie. Todo lo que escribe Nagios va a una carpeta temporal y corre como quien lanza
    las pruebas (-v deja los permisos de root si los tiene)."""
    with tempfile.TemporaryDirectory() as temporal:
        d = Path(temporal)
        carpeta = d / escribe.CARPETA
        carpeta.mkdir()
        for nombre, texto in ficheros.items():
            (carpeta / nombre).write_text(texto, encoding='utf-8')
        (d / 'resultados').mkdir()
        (d / 'resource.cfg').write_text('$USER1$=/usr/lib/nagios/plugins\n', encoding='utf-8')
        propios = {'object_cache_file': d / 'objects.cache', 'precached_object_file': d / 'objects.precache',
                   'nagios_user': pwd.getpwuid(os.getuid()).pw_name,
                   'nagios_group': grp.getgrgid(os.getgid()).gr_name,
                   # los de serie solo los pueden leer root y nagios
                   'resource_file': d / 'resource.cfg', 'check_result_path': d / 'resultados'}
        if con_la_de_serie:
            lineas = []
            for linea in DE_SERIE.read_text(encoding='utf-8').splitlines():
                clave = linea.partition('=')[0]
                lineas.append(f'{clave}={propios[clave]}' if clave in propios else linea)
        else:
            (d / 'contacto.cfg').write_text(CONTACTO, encoding='utf-8')
            lineas = [f'{clave}={valor}' for clave, valor in (
                *propios.items(), ('log_file', d / 'nagios.log'), ('cfg_file', d / 'contacto.cfg'),
                ('status_file', d / 'status.dat'), ('temp_file', d / 'nagios.tmp'), ('temp_path', d),
                ('lock_file', d / 'nagios.lock'), ('command_file', d / 'nagios.cmd'),
                ('state_retention_file', d / 'retention.dat'), ('illegal_object_name_chars', NO_EN_NOMBRES),
                ('illegal_macro_output_chars', NO_EN_SALIDAS))]
        lineas.append(f'cfg_dir={carpeta}')
        cfg = d / 'nagios.cfg'
        cfg.write_text('\n'.join(lineas) + '\n', encoding='utf-8')
        r = subprocess.run([BINARIO, '-v', str(cfg)], capture_output=True, text=True, timeout=120, check=False)
    return r.returncode, r.stdout + r.stderr


class SinErrores:
    def sin_errores(self, exportacion, con_la_de_serie=False):
        codigo, salida = valida(descomprime(escribe.comprimido(exportacion, CUANDO)), con_la_de_serie)
        self.assertRegex(salida, r'Total Warnings:\s+0\b', salida)
        self.assertRegex(salida, r'Total Errors:\s+0\b', salida)
        self.assertEqual(codigo, 0, salida)
        if not con_la_de_serie:
            # ha leído todos los equipos y todos los servicios
            self.assertIn(f'Checked {len(exportacion.equipos)} hosts.', salida)
            self.assertIn(f'Checked {len(exportacion.servicios)} services.', salida)
        return salida


@unittest.skipUnless(BINARIO, 'Nagios no está instalado')
class ConNagios(SinErrores, TestCase):
    """Con la red de ejemplo (nombres raros, padres, SNMP v2c y v3, webs por nombre y por IP...)."""

    @classmethod
    def setUpTestData(cls):
        cls.d = crea_red_de_ejemplo()

    def test_sola(self):
        self.sin_errores(inventario.lee(servidor=self.d['srv-nagios'], raiz=RAIZ))

    def test_sin_servidor_y_sin_enlaces(self):
        self.sin_errores(inventario.lee())

    @unittest.skipUnless(os.access(DE_SERIE, os.R_OK), 'sin la configuración de serie de Nagios')
    def test_con_la_de_serie(self):
        self.sin_errores(inventario.lee(servidor=self.d['srv-nagios'], raiz=RAIZ), con_la_de_serie=True)


@unittest.skipUnless(BINARIO, 'Nagios no está instalado')
class ConNagiosYLosDatosDeEjemplo(SinErrores, TestCase):
    """Con los datos de ejemplo de la instalación (manage.py datos_de_ejemplo)."""

    @classmethod
    def setUpTestData(cls):
        call_command('datos_de_ejemplo', stdout=io.StringIO())

    def test_sola(self):
        servidor = Maquina.objects.filter(categoria__tipo='servidor').order_by('pk').first()
        self.sin_errores(inventario.lee(servidor=servidor, raiz=RAIZ))
