"""Pruebas de la revisión de la interfaz en las páginas del escáner."""
from django.test import SimpleTestCase
from django.urls import reverse

from nucleo.pruebas import PruebaWeb



class Leyendas(PruebaWeb):
    def test_leyendas_genericas_y_con_todos_los_tipos_de_aviso(self):
        # las leyendas hablaban de las redes de una instalación concreta y no explicaban el aviso P
        for url in (reverse('escaner:escaner'), reverse('escaner:conflictos')):
            with self.subTest(url=url):
                r = self.abre(url)
                self.assertNotContains(r, 'detrás del')       # ninguna red de una instalación concreta
        html = self.abre(reverse('escaner:escaner')).content.decode()
        # en el panel de ayuda de la derecha (nucleo/inc/ayuda.html), no arriba de la página (nucleo/tests_ayuda.py)
        panel = html[html.index('id="ayuda-avisos"'):html.index('class="page-body"')]
        self.assertIn('P · Puerto nuevo abierto', panel)


class SinLasDeDocker(SimpleTestCase):
    """El escáner y la escucha de ARP no usan los puentes de Docker (sus redes son las de los contenedores)."""

    def test_interfaces_sin_puentes_de_docker(self):
        from unittest import mock
        from escaner import sondas
        addr = (
            '1: lo    inet 127.0.0.1/8 scope host lo\n'
            '2: eth0    inet 192.0.2.10/24 brd 192.0.2.255 scope global eth0\n'
            '3: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\n'
            '4: br-1a2b3c4d5e6f    inet 172.18.0.1/16 brd 172.18.255.255 scope global br-1a2b3c4d5e6f\n'
            '5: eth1    inet 198.51.100.5/24 brd 198.51.100.255 scope global eth1\n')

        def corre(orden, **_):
            salida = addr if orden[:4] == ['ip', '-o', '-4', 'addr'] and len(orden) == 5 else ''
            if orden[:5] == ['ip', '-o', '-4', 'route', 'show']:
                salida = 'default via 192.0.2.1 dev eth0'
            if orden[:6] == ['ip', '-o', '-4', 'addr', 'show', 'dev']:
                salida = '2: eth0    inet 192.0.2.10/24 brd 192.0.2.255 scope global eth0'
            return mock.Mock(stdout=salida)
        with mock.patch('escaner.sondas.subprocess.run', side_effect=corre), \
                mock.patch('escaner.sondas._mac_de', return_value='02:00:00:00:00:01'):
            nombres = [t[0] for t in sondas.interfaces()]
        self.assertEqual(nombres, ['eth0', 'eth1'])
        for nombre in ('docker0', 'br-1a2b3c4d5e6f', 'veth12ab34'):
            self.assertTrue(sondas.interfaz_de_docker(nombre), nombre)
        for nombre in ('eth0', 'ens18', 'enp3s0', 'bond0', 'br0', 'vlan10'):
            self.assertFalse(sondas.interfaz_de_docker(nombre), nombre)
