"""
La documentación técnica (docs/tecnica/): que el README la enlace, que su índice enlace todos los apartados, que
ningún enlace lleve a un fichero o a un título que no existe, que cada apartado tenga sus esquemas y que sus
ejemplos solo usen direcciones reservadas para documentación. Los textos que no pueden salir en ningún fichero los
comprueba tests_generico, también aquí.
"""
import ipaddress
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from .tests_guia import ENLACE, anclas, sin_codigo

RAIZ = Path(settings.BASE_DIR)
TECNICA = RAIZ / 'docs' / 'tecnica'

# una IPv4 suelta, con su prefijo si lo lleva; no un trozo de un OID (1.3.6.1.4.1...) ni de un número de versión
IPV4 = re.compile(r'(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?:/\d{1,2})?(?!\.?\d)')
MAC = re.compile(r'(?<![0-9a-f:-])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![0-9a-f:-])', re.I)
# las de documentación (RFC 5737), la de bucle local, y el rango que el propio README propone para las redes de Docker
IPS_QUE_VALEN = [ipaddress.ip_network(r) for r in ('192.0.2.0/24', '198.51.100.0/24', '203.0.113.0/24',
                                                    '127.0.0.0/8', '10.254.0.0/16')]
MACS_QUE_VALEN = '00:00:5e:00:53:'        # las de documentación (RFC 7042)


def apartados():
    return sorted(TECNICA.glob('*.md'))


class DocumentacionTecnica(SimpleTestCase):
    def test_el_readme_enlaza_la_documentacion_tecnica(self):
        self.assertIn('(docs/tecnica/README.md)', (RAIZ / 'README.md').read_text(encoding='utf-8'))

    def test_el_indice_enlaza_todos_los_apartados(self):
        indice = (TECNICA / 'README.md').read_text(encoding='utf-8')
        self.assertGreaterEqual(len(apartados()), 11)
        for pagina in apartados():
            if pagina.name != 'README.md':
                self.assertIn(f']({pagina.name})', indice, pagina.name)

    def test_los_enlaces_llevan_a_algo_que_existe(self):
        for pagina in apartados():
            for destino in ENLACE.findall(sin_codigo(pagina.read_text(encoding='utf-8'))):
                if destino.startswith(('http://', 'https://', 'mailto:')):
                    continue
                fichero, _, ancla = destino.partition('#')
                ruta = (pagina.parent / fichero).resolve() if fichero else pagina
                with self.subTest(pagina=pagina.name, destino=destino):
                    self.assertTrue(ruta.exists(), f'{pagina.name}: no existe {fichero}')
                    if ancla:
                        self.assertIn(ancla, anclas(ruta.read_text(encoding='utf-8')),
                                      f'{pagina.name}: {ruta.name} no tiene el título #{ancla}')

    def test_cada_apartado_tiene_sus_esquemas(self):
        for pagina in apartados():
            with self.subTest(pagina=pagina.name):
                self.assertIn('```mermaid\n', pagina.read_text(encoding='utf-8'))

    def test_solo_direcciones_de_ejemplo(self):
        for pagina in apartados():
            contenido = pagina.read_text(encoding='utf-8')
            for ip in IPV4.findall(contenido):
                with self.subTest(pagina=pagina.name, ip=ip):
                    self.assertTrue(any(ipaddress.ip_address(ip) in red for red in IPS_QUE_VALEN),
                                    f'{pagina.name}: {ip} no es de las reservadas para documentación')
            for mac in MAC.findall(contenido):
                with self.subTest(pagina=pagina.name, mac=mac):
                    self.assertTrue(mac.lower().replace('-', ':').startswith(MACS_QUE_VALEN),
                                    f'{pagina.name}: {mac} no es de las reservadas para documentación')

    def test_las_expresiones_encuentran_lo_que_buscan(self):
        self.assertEqual(IPV4.findall('la 192.0.2.25. Y 10.1.2.3/24, no 1.3.6.1.4.1.9 ni la 6.1.4'),
                         ['192.0.2.25', '10.1.2.3'])
        self.assertEqual(MAC.findall('00:00:5e:00:53:2a y AA-BB-CC-DD-EE-FF'),
                         ['00:00:5e:00:53:2a', 'AA-BB-CC-DD-EE-FF'])
