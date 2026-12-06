"""
Pruebas de seguridad del escáner:
- los parámetros de sus páginas no tiran la página (un número de días enorme);
- el comando snmp nunca repite la comunidad ni las claves de SNMP v3: ni en lo que enseña, ni en el JSON, ni en un
  error (se preguntan sin eco y no salen de las credenciales);
- solo lectura hacia los demás equipos: ningún código del repositorio manda un SET de
  SNMP ni llama a snmpset, y el cliente solo lee.
"""
import io
import os
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase
from django.urls import reverse

from nucleo.pruebas import PruebaWeb

from .snmp import cliente
from .snmp.cliente import ErrorSNMP
from .snmp.tests import lee, switch_qbridge

SECRETOS = ('comunidad-secreta-1', 'clave-auth-secreta-2', 'clave-priv-secreta-3')


class Parametros(PruebaWeb):
    def test_dias_fuera_de_lo_normal(self):
        url = reverse('escaner:segmento_cambios', args=[self.d.segmento.pk])
        for dias in ('99999999999', '-5', '0', 'mucho', '9' * 5000):
            with self.subTest(dias=dias[:20]):
                r = self.abre(f'{url}?dias={dias}')
                self.assertTrue(1 <= r.context['dias'] <= 365)


class ComandoSNMP(SimpleTestCase):
    def lanza(self, *argumentos, lectura=None, error=None):
        """Lanza el comando contestando a getpass con los secretos; devuelve (lo que escribió, el error)."""
        salida, errores = io.StringIO(), io.StringIO()
        respuestas = iter(SECRETOS)
        lee_ya = mock.Mock(return_value=lectura, side_effect=error)
        fallo = None
        with mock.patch('escaner.management.commands.snmp.getpass', side_effect=lambda _: next(respuestas)), \
                mock.patch('escaner.management.commands.snmp.lee_ya', lee_ya):
            try:
                call_command('snmp', '192.0.2.5', *argumentos, stdout=salida, stderr=errores)
            except CommandError as e:
                fallo = str(e)
        return salida.getvalue() + errores.getvalue(), fallo, lee_ya

    def assertSinSecretos(self, *textos):
        for texto in textos:
            for secreto in SECRETOS:
                self.assertNotIn(secreto, texto or '')

    def test_no_repite_la_comunidad_ni_las_claves(self):
        v3 = ('--v3', '--usuario', 'lector', '--auth', 'SHA', '--priv', 'AES')
        for argumentos in ((), ('--json',), v3, (*v3, '--json')):
            with self.subTest(argumentos=argumentos):
                texto, fallo, lee_ya = self.lanza(*argumentos, lectura=lee(switch_qbridge()))
                self.assertIsNone(fallo)
                self.assertIn('sw-planta2', texto)
                self.assertSinSecretos(texto)
                # las credenciales llegan a la lectura, pero ni su repr las enseña
                credenciales = lee_ya.call_args.args[1]
                self.assertIn(credenciales.comunidad or credenciales.auth_clave, SECRETOS)
                self.assertSinSecretos(repr(credenciales), str(lee_ya.call_args))
        for argumentos in ((), v3):
            with self.subTest(error=argumentos):
                texto, fallo, _ = self.lanza(*argumentos, error=ErrorSNMP('la clave de autenticación no es esa'))
                self.assertIn('la clave de autenticación no es esa', fallo)
                self.assertSinSecretos(texto, fallo)


class SoloLectura(SimpleTestCase):
    """Ni la aplicación ni su servidor cambian nada en los demás equipos: en SNMP, solo GET, GETNEXT y GETBULK.
    Ningún fichero de código del repositorio (Python, scripts, plantillas, la configuración del servidor y del
    pipeline) escribe un SET: ni el de pysnmp (set_cmd, setCmd, SetCommandGenerator, SetRequestPDU) ni las
    herramientas snmpset y snmpbulkset de net-snmp. Esta prueba no cuenta (los nombra)."""
    ESCRIBEN = re.compile(r'\b(?:set_?cmd|set_?command\w*|snmp_?(?:bulk_?)?set|set_?request\w*)\b', re.IGNORECASE)
    # lo que lee el cliente: los comandos de lectura de pysnmp
    LEEN = {'get_cmd', 'next_cmd', 'bulk_cmd', 'walk_cmd', 'bulk_walk_cmd'}
    CODIGO = {'.py', '.sh', '.html', '.js', '.yml', '.yaml', '.toml', '.cfg', '.ini', '.conf', '.service', '.timer',
              '.txt', '.properties'}
    SIN_MIRAR = {'.git', '__pycache__', 'node_modules', 'venv', '.venv'}

    def ficheros(self):
        raiz = Path(settings.BASE_DIR)
        esta = Path(__file__).resolve()
        for carpeta, subcarpetas, nombres in os.walk(raiz):
            subcarpetas[:] = [c for c in subcarpetas if c not in self.SIN_MIRAR]
            for nombre in nombres:
                ruta = Path(carpeta) / nombre
                if (ruta.suffix in self.CODIGO or nombre.startswith('Dockerfile')) and ruta.resolve() != esta:
                    yield ruta

    def test_ningun_set_de_snmp(self):
        raiz = Path(settings.BASE_DIR)
        ficheros = list(self.ficheros())
        self.assertIn(raiz / 'escaner' / 'snmp' / 'cliente.py', ficheros)          # mira de verdad el repositorio
        self.assertIn(raiz / 'Dockerfile', ficheros)
        escriben = [f'{ruta.relative_to(raiz)}:{n}: {linea.strip()}' for ruta in ficheros
                    for n, linea in enumerate(ruta.read_text(errors='replace').splitlines(), start=1)
                    if self.ESCRIBEN.search(linea)]
        self.assertEqual(escriben, [])
        # y la expresión encuentra lo que tiene que encontrar
        for escribe in ('h.set_cmd(motor', 'setCmd(', 'SetCommandGenerator()', 'snmpset -v2c', 'snmpbulkset -v2c',
                        'v2c.SetRequestPDU()'):
            self.assertRegex(escribe, self.ESCRIBEN)
        for lee in ('h.get_cmd(', 'bulk_walk_cmd', 'reset_cmd', 'offset_command'):
            self.assertNotRegex(lee, self.ESCRIBEN)

    def test_la_imagen_no_lleva_las_herramientas_de_net_snmp(self):
        """El SNMP lo lee pysnmp: la imagen no instala el paquete snmp de Debian (ni libsnmp-base o snmp-mibs), que
        traería snmpset ya listo junto a las comunidades que la aplicación sabe descifrar."""
        dockerfile = (Path(settings.BASE_DIR) / 'Dockerfile').read_text()
        instala = ' '.join(re.findall(r'apt-get install ([^&]*)', dockerfile.replace('\\\n', ' ')))
        self.assertIn('arp-scan', instala)                  # lee de verdad lo que se instala
        self.assertEqual([p for p in instala.split() if p == 'snmp' or p.startswith(('snmp-', 'libsnmp'))], [])

    def test_el_cliente_solo_lee(self):
        usados = set(re.findall(r'\b(\w+_cmd)\b', Path(cliente.__file__).read_text()))
        self.assertIn('get_cmd', usados)
        self.assertLessEqual(usados, self.LEEN)         # get_cmd, bulk_walk_cmd y next_cmd: nada que escriba
