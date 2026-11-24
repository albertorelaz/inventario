"""
Las pestañas del escáner en un segmento (Conflictos de IP y Avisos) y la General piden a la base de datos solo lo de
su red, por su primera y su última dirección (antes leían todo el histórico, o pasaban sus miles de IPs una a una):
lo que leen no crece con lo que el escáner ha visto en otras redes, y siguen viendo lo mismo: lo de sus IPs,
registradas o no, y nada de las demás redes.
"""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from nucleo.pruebas import PruebaWeb, filas_leidas
from red import general

from .models import Aviso, Avistamiento


class PestanasDeUnSegmento(PruebaWeb):
    def test_no_leen_lo_de_otras_redes(self):
        # contar consultas no lo ve: antes leían en una sola consulta todo el histórico y filtraban después
        d = self.d
        urls = [d.segmento.get_absolute_url(), reverse('escaner:segmento_conflictos', args=[d.segmento.pk]),
                reverse('escaner:segmento_avisos', args=[d.segmento.pk])]

        def leidas():
            with filas_leidas('escaner_avistamiento', 'escaner_aviso') as filas:
                for url in urls:
                    self.abre(url)
            return filas
        antes = leidas()
        ahora = timezone.now()
        for i in range(30):
            ip = f'192.168.50.{10 + i}'
            for mac in (f'02:00:00:00:50:{i:02x}', f'02:00:00:00:51:{i:02x}'):       # dos MACs: un conflicto
                Avistamiento.objects.create(ip=ip, mac=mac, metodo='ARP', desde=ahora - timedelta(hours=1), hasta=ahora)
            Aviso.objects.create(tipo='B', ip=ip, texto='De otro segmento')
            Aviso.objects.create(tipo='B', ip=ip, texto='De otro segmento, revisado', revisado=ahora)
        self.assertEqual(leidas(), antes)

    def test_conflictos_de_sus_ips(self):
        d, ahora = self.d, timezone.now()

        def visto(ip, mac, dias):
            momento = ahora - timedelta(days=dias)
            Avistamiento.objects.create(ip=ip, mac=mac, metodo='ARP', desde=momento, hasta=momento)
        visto('10.20.0.171', '02:aa:bb:cc:dd:33', 9)        # la del PC (registrada): otro equipo la usó
        for mac in ('02:aa:bb:cc:dd:41', '02:aa:bb:cc:dd:42'):
            visto('10.20.0.99', mac, 3)                     # sin registrar, en el segmento
            visto('192.168.50.20', mac, 3)                  # en otro segmento
        visto('10.20.1.20', '02:aa:bb:cc:dd:43', 40)        # en el segmento, pero hace más de 30 días
        visto('10.20.1.20', '02:aa:bb:cc:dd:44', 41)

        pestana = self.abre(reverse('escaner:segmento_conflictos', args=[d.segmento.pk])).context['conflictos']
        self.assertEqual({c['ip'] for c in pestana}, {'10.20.0.171', '10.20.0.99'})
        # en la General, solo los de sus IPs registradas
        pendientes = {p['texto']: p['n'] for p in general.segmento(d.segmento)['pendientes']}
        self.assertEqual(pendientes['Conflictos de IP'] + pendientes['Conflictos puntuales'], 1)

    def test_avisos_revisados_de_su_red(self):
        d, ahora = self.d, timezone.now()
        Aviso.objects.create(tipo='B', ip='10.20.1.30', texto='De una IP suya', revisado=ahora)
        Aviso.objects.create(tipo='E', red=d.segmento.red, texto='Del segmento entero', revisado=ahora)
        Aviso.objects.create(tipo='B', ip='192.168.50.9', texto='De otro segmento', revisado=ahora)
        Aviso.objects.create(tipo='B', ip='10.20.1.31', texto='Revisado hace mucho', revisado=ahora - timedelta(days=40))
        Aviso.objects.create(tipo='B', ip='10.20.1.32', texto='Sin revisar')
        Aviso.objects.create(tipo='E', red=d.segmento.red, texto='Del segmento entero, sin revisar')
        Aviso.objects.create(tipo='B', ip='192.168.50.10', texto='De otro segmento, sin revisar')

        ctx = self.abre(reverse('escaner:segmento_avisos', args=[d.segmento.pk])).context
        self.assertEqual({a.texto for a in ctx['revisados']}, {'De una IP suya', 'Del segmento entero'})
        self.assertEqual({a.texto for a in ctx['avisos']}, {'Sin revisar', 'Del segmento entero, sin revisar',
                                                            'Responde 10.20.0.200 y no estaba registrada.'})
        # el número de la pestaña: los mismos que enseña
        self.assertEqual({p['clave']: p['n'] for p in ctx['pestanas']}['avisos'], 3)
