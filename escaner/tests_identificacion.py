"""
Pruebas de lo que se apunta de la identificación de servicios (escaner/identificacion.py) y del escaneo amplio
(escaner/puertos.py, EscaneoAmplio), con la red simulada (la sonda de servicios.identifica y las de sondas, de
mentira):
- en el escaneo de puertos: lo que se apunta de cada puerto (con su historial firmado «Escáner»), el aviso «S ·
  Servicio expuesto» (uno por puerto, que no se repite, que se cierra solo cuando deja de estarlo o se cierra el
  puerto y que vuelve si se abre otra vez o cambia el riesgo), lo que se pregunta y cuándo (RELEER), lo que se queda si
  no se puede preguntar, el servicio de la lista (el de una persona se queda), que lo que habla TLS o HTTP se lee
  después (certificados y webs) y que, si falla, el escaneo sigue;
- el escaneo amplio: cuándo toca, todos los puertos a su ritmo, cuándo se apunta, que el de puertos vigila lo que
  encuentra y que no cierra lo que otro escaneo vio abierto después; la orden y su tarea;
- el ritmo de verdad (sondas.abiertos_a_ritmo, contra 127.0.0.1);
- las páginas: «Servicios expuestos» (quién la ve, sus filtros, exportar), la lista y la ficha de los puertos, la
  exportación y los ajustes del escaneo amplio.
"""
import csv
import io
import socket
import threading
import time
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db.models import F
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from nucleo.historial import modelo_eventos
from nucleo.models import URL_PROYECTO, Ajustes
from nucleo.pruebas import PruebaWeb, inet, red
from red.models import DireccionIP, EstadoPuerto, PuertoAbierto, Segmento

from . import certificados, identificacion, servicios, sondas, webs
from .management.commands import descubrimiento
from .models import Aviso
from .puertos import EscaneoAmplio, EscaneoPuertos, duracion_amplio, lista_amplia, toca_amplio
from .servicios import Identificado
from .tests import equipo

IP = '10.20.0.80'
REDIS = Identificado(servicio='redis', producto='Redis', version='7.2.4', riesgo='redis',
                     detalle='Contesta a PING sin pedir contraseña.')
CON_CLAVE = Identificado(servicio='redis', producto='Redis', detalle='Pide contraseña.')
SSH = Identificado(servicio='ssh', producto='OpenSSH', version='9.2p1', detalle='SSH-2.0-OpenSSH_9.2p1')
AJP = Identificado(servicio='ajp13', producto='AJP (Apache JServ Protocol)', riesgo='ajp',
                   detalle='Contesta al CPing de AJP con un CPong.')
NADA = Identificado(detalle='No contesta a ningún saludo conocido.')


class ConRed(TestCase):
    @classmethod
    def setUpTestData(cls):
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        cls.srv = equipo('srv-cache', '02:00:00:00:00:80', f'{IP}/23')

    def escanea(self, abiertos, vistos=None, clase=EscaneoPuertos, antes=None):
        """Un escaneo con la red de mentira: abiertos = {ip: {puertos}}; vistos = {puerto: Identificado} (lo que
        contesta cada uno; el que no está, NADA). Devuelve el escaneo, con lo que se ha preguntado (preguntas), lo
        que ha escrito (salida) y lo que ha pedido a sondas (objetivos)."""
        vistos = vistos or {}
        preguntas, salida, objetivos = [], [], []

        def sonda(ip, puerto):
            preguntas.append((ip, puerto))
            return vistos.get(puerto, NADA)

        def abre(o, **opciones):
            objetivos.append((o, opciones))
            return {ip: set(abiertos.get(ip, ())) & set(o[ip]) for ip in o}
        e = clase(salida=salida.append)
        if antes is not None:
            antes(e)
        with mock.patch.object(sondas, 'abiertos', side_effect=abre), \
                mock.patch.object(sondas, 'abiertos_a_ritmo', side_effect=abre), \
                mock.patch.object(sondas, 'nombres_dns', return_value={}) as dns, \
                mock.patch.object(sondas, 'certificado', return_value=None), \
                mock.patch.object(servicios, 'identifica', side_effect=sonda), \
                mock.patch.object(webs, 'lee', return_value=webs.Resultado()):
            e.ejecuta(Ajustes.actuales())
        e.preguntas, e.salida, e.objetivos, e.dns = sorted(preguntas), salida, objetivos, dns
        return e

    def puerto(self, numero):
        return PuertoAbierto.objects.get(ip=self.srv, puerto=numero)

    def expuestos(self, **filtros):
        return Aviso.objects.filter(tipo='S', ip=IP, **filtros)

    def hace(self, horas):
        """Lo identificado, como si fuera de hace `horas` (para que toque preguntar otra vez)."""
        PuertoAbierto.objects.filter(identificado__isnull=False).update(
            identificado=F('identificado') - timedelta(hours=horas))


class EnElEscaneo(ConRed):
    def test_apunta_lo_que_dice_cada_puerto_y_avisa_una_vez(self):
        e = self.escanea({IP: {22, 6379}}, {22: SSH, 6379: REDIS})
        self.assertEqual(e.preguntas, [(IP, 22), (IP, 6379)])
        p = self.puerto(6379)
        self.assertEqual((p.servicio, p.servicio_visto, p.producto, p.version, p.riesgo, p.tls, p.http),
                         ('redis', 'redis', 'Redis', '7.2.4', 'redis', False, False))
        self.assertEqual((p.detalle, p.identificado), ('Contesta a PING sin pedir contraseña.', e.ahora))
        aviso, = self.expuestos()
        self.assertEqual(aviso.texto, f'Puerto 6379/tcp en {IP} (srv-cache): Redis sin contraseña (Redis 7.2.4). '
                                      f'{servicios.explicacion_riesgo("redis")}')
        self.assertEqual([x.pk for x in e.servicios.expuestos], [p.pk])
        self.assertIn('Servicios: 2 puertos abiertos, 2 preguntados, 2 reconocidos, 1 expuestos nuevos', e.salida)
        # en su historial, firmado «Escáner», con dónde se ha identificado
        evento = modelo_eventos(PuertoAbierto).objects.filter(pgh_obj_id=p.pk).select_related('pgh_context').last()
        self.assertEqual((evento.pgh_context.metadata['usuario'], evento.pgh_context.metadata['motivo']),
                         ('Escáner', f'Identificado en {IP}:6379'))
        eventos = modelo_eventos(PuertoAbierto).objects.filter(pgh_obj_id=p.pk).count()
        # el siguiente, al rato: no se le vuelve a preguntar, ni se repite el aviso
        e = self.escanea({IP: {22, 6379}}, {22: SSH, 6379: REDIS})
        self.assertEqual(e.preguntas, [])
        self.assertIn('Servicios: 2 puertos abiertos, 0 preguntados, 0 reconocidos, 0 expuestos nuevos, '
                      '2 identificados hace poco (no se les vuelve a preguntar)', e.salida)
        # pasado RELEER, sí; lo mismo, sin aviso nuevo ni cambio en el historial (cuándo, no cuenta)
        self.hace(21)
        e = self.escanea({IP: {22, 6379}}, {22: SSH, 6379: REDIS})
        self.assertEqual(e.preguntas, [(IP, 22), (IP, 6379)])
        self.assertEqual(self.expuestos().count(), 1)
        self.assertEqual(modelo_eventos(PuertoAbierto).objects.filter(pgh_obj_id=p.pk).count(), eventos)
        # revisado por una persona y el riesgo sigue: no vuelve a salir
        self.expuestos().update(revisado=timezone.now(), revisado_por='admin')
        self.hace(21)
        self.escanea({IP: {22, 6379}}, {22: SSH, 6379: REDIS})
        self.assertEqual(self.expuestos().count(), 1)

    def test_cuando_deja_de_estar_expuesto_y_cuando_cambia(self):
        self.escanea({IP: {6379}}, {6379: REDIS})
        self.hace(21)
        self.escanea({IP: {6379}}, {6379: CON_CLAVE})          # ya pide contraseña
        aviso, = self.expuestos()
        self.assertEqual(aviso.revisado_por, 'Escáner (ya no está expuesto)')
        self.assertEqual((self.puerto(6379).riesgo, self.puerto(6379).detalle), ('', 'Pide contraseña.'))
        self.hace(21)
        self.escanea({IP: {6379}}, {6379: REDIS})              # otra vez sin contraseña: otro aviso
        self.assertEqual(self.expuestos(revisado__isnull=True).count(), 1)
        self.hace(21)
        memcached = Identificado(servicio='memcached', producto='Memcached', riesgo='memcached')
        self.escanea({IP: {6379}}, {6379: memcached})          # ahora hay otra cosa: cambia el aviso
        abierto, = self.expuestos(revisado__isnull=True)
        self.assertIn('Memcached sin contraseña', abierto.texto)
        self.assertEqual(self.expuestos(revisado_por='Escáner (ha cambiado lo que hay en el puerto)').count(), 1)

    def test_al_cerrarse_el_puerto_y_al_abrirse_otra_vez(self):
        self.escanea({IP: {22, 8009}}, {22: SSH, 8009: AJP})
        self.assertEqual(self.expuestos(revisado__isnull=True).count(), 1)
        e = self.escanea({IP: {22}})                           # viva, sin el 8009: cerrado
        self.assertEqual([p.puerto for p in e.cerrados], [8009])
        self.assertEqual(self.expuestos(revisado__isnull=True).count(), 0)
        # se abre otra vez (identificado hace nada): se le pregunta igual, y otra vez el aviso
        e = self.escanea({IP: {22, 8009}}, {22: SSH, 8009: AJP})
        self.assertEqual(e.preguntas, [(IP, 8009)])
        self.assertEqual(self.expuestos(revisado__isnull=True).count(), 1)
        self.assertEqual(self.expuestos().count(), 2)
        self.assertTrue(Aviso.objects.filter(tipo='P', texto__startswith='Puerto 8009/tcp abierto otra vez').exists())
        # confirmarlo cierra su aviso de «puerto nuevo», no el de «servicio expuesto»
        p = self.puerto(8009)
        p.estado = EstadoPuerto.CONFIRMADO
        p.save()
        self.assertEqual(self.expuestos(revisado__isnull=True).count(), 1)

    def test_si_no_se_puede_preguntar_se_queda_lo_de_antes(self):
        self.escanea({IP: {6379}}, {6379: REDIS})
        self.hace(21)
        e = self.escanea({IP: {6379}}, {6379: Identificado(error='No responde en 3 s.')})
        p = self.puerto(6379)
        self.assertEqual((p.servicio_visto, p.producto, p.riesgo, p.identificado), ('redis', 'Redis', 'redis', e.ahora))
        self.assertEqual(self.expuestos(revisado__isnull=True).count(), 1)
        self.assertIn('0 reconocidos', e.salida[-1])
        # contesta, pero no se reconoce: se apunta lo que dice, sin servicio ni riesgo
        self.hace(21)
        self.escanea({IP: {6379}}, {6379: Identificado(detalle='Dice al conectar: hola')})
        p = self.puerto(6379)
        self.assertEqual((p.servicio_visto, p.producto, p.riesgo, p.detalle, p.servicio),
                         ('', '', '', 'Dice al conectar: hola', 'redis'))
        self.assertEqual(self.expuestos(revisado__isnull=True).count(), 0)

    def test_el_servicio_de_la_lista(self):
        para = identificacion.servicio_para_la_lista
        self.assertEqual(para('', '', 31337, 'redis'), 'redis')                 # vacío
        self.assertEqual(para('http-alt', '', 8080, 'jenkins'), 'jenkins')      # el que se suponía por el número
        self.assertEqual(para('jenkins', 'jenkins', 8080, 'docker'), 'docker')  # el que se reconoció antes
        self.assertEqual(para('ci', 'jenkins', 8080, 'docker'), 'ci')           # el de una persona
        self.assertEqual(para('https-alt', '', 9443, 'https'), 'https-alt')     # uno genérico no dice más
        self.assertEqual(para('smtp-envio', '', 587, 'smtp'), 'smtp-envio')
        self.assertEqual(para('ssh', '', 22, ''), 'ssh')
        jenkins = Identificado(servicio='jenkins', producto='Jenkins', version='2.426.1', http=True)
        self.escanea({IP: {8080}}, {8080: jenkins})
        self.assertEqual(self.puerto(8080).servicio, 'jenkins')
        PuertoAbierto.objects.filter(ip=self.srv, puerto=8080).update(servicio='integración continua')
        self.hace(21)
        self.escanea({IP: {8080}}, {8080: Identificado(servicio='grafana', producto='Grafana', http=True)})
        self.assertEqual((self.puerto(8080).servicio, self.puerto(8080).servicio_visto),
                         ('integración continua', 'grafana'))

    def test_lo_que_habla_tls_o_http_se_lee_despues(self):
        web = Identificado(servicio='http', producto='nginx', http=True)
        segura = Identificado(servicio='https', producto='nginx', tls=True, http=True)
        tls = Identificado(servicio='tls', tls=True, detalle='Pide un certificado de cliente.')
        for raro in (31337, 31338, 31339):          # los encontró el escaneo amplio
            PuertoAbierto.objects.create(ip=self.srv, puerto=raro)
        self.escanea({IP: {22, 8080, 31337, 31338, 31339}}, {22: SSH, 8080: SSH, 31337: web, 31338: segura,
                                                             31339: tls})
        ips = {IP: self.srv}
        self.assertEqual([(t.puerto, t.https) for t in webs.que_leer(ips)], [(31337, False), (31338, True)])
        self.assertEqual([p for _, p, _ in certificados.que_leer(ips)], [31338, 31339])

    def test_si_falla_la_identificacion_el_escaneo_sigue(self):
        with mock.patch.object(identificacion, 'lee', side_effect=RuntimeError('sin red')), \
                self.assertLogs('escaner.puertos', 'ERROR') as log:
            e = self.escanea({IP: {22}})
        self.assertIsNone(e.servicios)
        self.assertIn('  !! No se pudo identificar qué hay en los puertos: RuntimeError: sin red', e.salida)
        self.assertIn('RuntimeError: sin red', log.output[0])
        self.assertTrue(PuertoAbierto.objects.filter(ip=self.srv, puerto=22).exists())


class DeOtroSitio(ConRed):
    """apunta() con lo que manda otro programa (una sonda en otro segmento): su como_dict(), que se limpia otra vez."""

    def test_lo_de_una_sonda(self):
        p = PuertoAbierto.objects.create(ip=self.srv, puerto=6379, servicio='redis')
        self.assertTrue(identificacion.apunta(p, {**REDIS.como_dict(), 'producto': 'Redis\x00\u202e', 'riesgo': 'x'}))
        p.refresh_from_db()
        self.assertEqual((p.producto, p.riesgo), ('Redis', ''))
        self.assertTrue(identificacion.apunta(p, REDIS.como_dict(), recien=True))
        self.assertEqual(self.expuestos().count(), 1)

    def test_un_puerto_que_ya_no_esta_o_de_un_vrf(self):
        from red.models import VRF
        p = PuertoAbierto.objects.create(ip=self.srv, puerto=6379)
        PuertoAbierto.objects.filter(pk=p.pk).delete()
        self.assertFalse(identificacion.apunta(p, REDIS))
        vrf = VRF.objects.create(nombre='Gestión', rd='65000:1')
        o = DireccionIP.objects.create(direccion=inet(f'{IP}/23'), vrf=vrf)
        p = PuertoAbierto.objects.create(ip=o, puerto=6379)
        identificacion.apunta(p, REDIS, recien=True)
        self.assertEqual(PuertoAbierto.objects.get(pk=p.pk).riesgo, 'redis')
        self.assertEqual(self.expuestos().count(), 0)         # el aviso lleva la IP sin VRF: no se da

    def test_de_una_misma_ip_pocas_a_la_vez(self):
        dentro, maximo, cerrojo = {}, {}, threading.Lock()

        def sonda(ip, puerto):
            with cerrojo:
                dentro[ip] = dentro.get(ip, 0) + 1
                maximo[ip] = max(maximo.get(ip, 0), dentro[ip])
            time.sleep(0.02)
            with cerrojo:
                dentro[ip] -= 1
            return NADA
        objetivos = [(ip, SimpleNamespace(puerto=n)) for ip in ('192.0.2.1', '192.0.2.2') for n in range(12)]
        hechos = identificacion.a_la_vez(objetivos, sonda, simultaneas=8, por_ip=2)
        self.assertEqual(len(hechos), 24)
        self.assertEqual(maximo, {'192.0.2.1': 2, '192.0.2.2': 2})
        # turnándose: la primera de cada IP, luego la segunda...
        self.assertEqual([t[0] for t, _ in hechos[:4]], ['192.0.2.1', '192.0.2.2', '192.0.2.1', '192.0.2.2'])


class ElAmplio(ConRed):
    def test_cuando_toca(self):
        ahora = timezone.now()
        self.assertFalse(toca_amplio(Ajustes.actuales(), ahora))            # sin frecuencia: nunca
        ajustes = SimpleNamespace(frecuencia_amplio=168, ultimo_escaneo_amplio=None)
        self.assertTrue(toca_amplio(ajustes, ahora))
        ajustes.ultimo_escaneo_amplio = ahora - timedelta(hours=167, minutes=40)
        self.assertTrue(toca_amplio(ajustes, ahora))                        # con su margen
        ajustes.ultimo_escaneo_amplio = ahora - timedelta(days=6, hours=20)
        self.assertFalse(toca_amplio(ajustes, ahora))

    def test_los_puertos(self):
        self.assertEqual(lista_amplia(''), list(range(1, 65536)))
        self.assertEqual(lista_amplia('80; 1-3, 30000-30001'), [1, 2, 3, 80, 30000, 30001])
        for malo in ('abc', '0-10', '70000', '5-1'):
            with self.subTest(malo), self.assertRaises(ValueError):
                lista_amplia(malo)
        self.assertEqual(duracion_amplio(50, 65535, 300), 50 * 65535 / 300)

    def test_todos_los_puertos_a_su_ritmo(self):
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(frecuencia_amplio=168, ritmo_amplio=500)
        e = self.escanea({IP: {22, 31337}}, {22: SSH, 31337: REDIS}, clase=EscaneoAmplio)
        (objetivos, opciones), = e.objetivos
        self.assertEqual((list(objetivos), len(objetivos[IP]), opciones['ritmo']), ([IP], 65535, 500))
        e.dns.assert_not_called()                                          # sin DNS inverso
        p = self.puerto(31337)
        self.assertEqual((p.estado, p.riesgo), (EstadoPuerto.NUEVO, 'redis'))
        self.assertTrue(Aviso.objects.filter(tipo='P', texto__startswith='Puerto 31337/tcp nuevo').exists())
        self.assertEqual(self.expuestos().count(), 1)
        self.assertEqual(Ajustes.actuales().ultimo_escaneo_amplio, e.ahora)
        self.assertIn(f'Escaneo amplio: 1 IPs, 65535 puertos a 500 por segundo (unos 2 min)', e.salida)
        evento = modelo_eventos(PuertoAbierto).objects.filter(pgh_obj_id=p.pk).select_related('pgh_context').first()
        self.assertEqual(evento.pgh_context.metadata['motivo'], 'Escaneo amplio')
        # el de puertos lo vigila después: lo prueba en esa IP aunque no sea de los comunes, y lo cierra si no está
        e = self.escanea({IP: {22}})
        (objetivos, _), = e.objetivos
        self.assertIn(31337, objetivos[IP])
        self.assertEqual([p.puerto for p in e.cerrados], [31337])
        self.assertEqual(self.expuestos(revisado__isnull=True).count(), 0)

    def test_apunta_cuando_empieza(self):
        """Tarda horas: si se para a medias, no vuelve a empezar en la hora siguiente."""
        with mock.patch.object(sondas, 'abiertos_a_ritmo', side_effect=RuntimeError('parado')), \
                self.assertRaises(RuntimeError):
            EscaneoAmplio(salida=lambda *_: None).ejecuta(Ajustes.actuales())
        self.assertIsNotNone(Ajustes.actuales().ultimo_escaneo_amplio)

    def test_no_cierra_lo_que_otro_vio_abierto_despues(self):
        """Mientras va el amplio (horas), el de puertos ve el 22 abierto: el amplio, que no lo vio, no lo cierra."""
        self.escanea({IP: {22, 80}})

        def de_antes(e):
            e.ahora = timezone.now() - timedelta(hours=2)
        e = self.escanea({IP: {80}}, clase=EscaneoAmplio, antes=de_antes)
        self.assertEqual(e.cerrados, [])
        self.assertEqual(self.puerto(22).estado, EstadoPuerto.NUEVO)
        self.assertGreater(self.puerto(80).ultima, e.ahora)        # ni se le pone una fecha de antes

    def test_la_orden_y_su_tarea(self):
        self.assertIn(('puertos amplio', ['puertos', '--amplio'], 3600), descubrimiento.TAREAS)
        with mock.patch.object(EscaneoAmplio, 'ejecuta') as amplio, \
                mock.patch.object(EscaneoPuertos, 'ejecuta') as normal:
            call_command('puertos', '--amplio', stdout=io.StringIO())
            amplio.assert_not_called()                              # sin frecuencia en Ajustes, no toca
            call_command('puertos', '--amplio', '--ya', stdout=io.StringIO())
            amplio.assert_called_once()
            normal.assert_not_called()


class ElRitmo(SimpleTestCase):
    def test_de_verdad_contra_un_puerto_abierto(self):
        abierto = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(abierto.close)
        puerto = abierto.getsockname()[1]
        lista = sorted({*range(puerto - 150, puerto + 150)} & set(range(1, 65536)))
        avances = []
        antes = time.monotonic()
        salida = sondas.abiertos_a_ritmo({'127.0.0.1': lista}, ritmo=600, espera=0.5,
                                         al_avanzar=lambda *a: avances.append(a))
        tarda = time.monotonic() - antes
        self.assertIn(puerto, salida['127.0.0.1'])
        self.assertGreaterEqual(tarda, (len(lista) - 1) / 600)           # no más deprisa que su ritmo
        self.assertEqual(avances, [])                                   # (cada 10.000)
        self.assertEqual(sondas.abiertos_a_ritmo({}), {})

    def test_puerto_a_puerto(self):
        self.assertEqual(list(sondas.en_orden({'a': [1, 2, 3], 'b': [7]})), [('a', 1), ('b', 7), ('a', 2), ('a', 3)])


class LasPaginas(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        o = cls.d.ip_vm
        cls.redis = PuertoAbierto.objects.create(ip=o, puerto=6379, servicio='redis', servicio_visto='redis',
                                                 producto='Redis', version='7.2.4', riesgo='redis',
                                                 detalle='<script>alert(1)</script> sin contraseña',
                                                 identificado=timezone.now())
        cls.cerrado = PuertoAbierto.objects.create(ip=o, puerto=8009, servicio='ajp13', riesgo='ajp',
                                                   estado=EstadoPuerto.CERRADO)
        cls.ssh = PuertoAbierto.objects.create(ip=o, puerto=22, servicio='ssh', producto='OpenSSH', tls=False)

    def test_servicios_expuestos(self):
        r = self.abre(reverse('red:servicios_expuestos'))
        self.assertEqual(r.context['titulo'], 'Servicios expuestos')
        self.assertEqual([p.pk for p in r.context['table'].data], [self.redis.pk])     # ni el cerrado ni el ssh
        self.assertContains(r, 'Redis sin contraseña')
        self.assertContains(r, '&lt;script&gt;')
        self.assertNotContains(r, '<script>alert(1)')
        self.assertIn('expuesto=true', r.context['url_exportar'])
        self.assertIn(reverse('red:servicios_expuestos'), r.content.decode())          # en el menú
        r = self.abre(reverse('red:servicios_expuestos') + '?riesgo=ajp')
        self.assertEqual(list(r.context['table'].data), [])

    def test_quien_la_ve(self):
        url = reverse('red:servicios_expuestos')
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user('sin.permisos', '', None))
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_la_lista_y_la_ficha_de_los_puertos(self):
        r = self.abre(reverse('red:puertoabierto_lista'))
        self.assertContains(r, 'Redis 7.2.4')
        self.assertContains(r, 'Redis sin contraseña')
        r = self.abre(self.redis.get_absolute_url())
        self.assertContains(r, 'Lo que contesta')
        self.assertContains(r, '&lt;script&gt;alert(1)&lt;/script&gt; sin contraseña')
        self.assertNotContains(r, '<script>alert(1)')
        self.assertContains(r, servicios.explicacion_riesgo('redis'))
        # filtros: expuesto y riesgo
        r = self.abre(reverse('red:puertoabierto_lista') + '?expuesto=true')
        self.assertEqual({p.pk for p in r.context['table'].data}, {self.redis.pk, self.cerrado.pk})
        r = self.abre(reverse('red:puertoabierto_lista') + '?riesgo=redis&riesgo=ajp&estado=nuevo')
        self.assertEqual({p.pk for p in r.context['table'].data}, {self.redis.pk})

    def test_exportar(self):
        r = self.abre(reverse('red:puertoabierto_exportar') + '?formato=csv&expuesto=true&estado=nuevo')
        filas = list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))
        fila, = filas
        self.assertEqual((fila['Puerto *'], fila['Servicio identificado'], fila['Producto'], fila['Versión'],
                          fila['Riesgo'], fila['Habla TLS'], fila['Habla HTTP']),
                         ('6379', 'redis', 'Redis', '7.2.4', 'Redis sin contraseña', 'No', 'No'))
        self.assertIn('sin contraseña', fila['Lo que contesta'])

    def test_los_ajustes_del_escaneo_amplio(self):
        base = {'nombre': '', 'subtitulo': 'Red e inventario', 'pie': '', 'enlace_codigo': 'on',
                'url_codigo': URL_PROYECTO, 'frecuencia_puertos': '3', 'puertos_escaner': ''}
        r = self.client.post(reverse('nucleo:ajustes'), base)                    # sin decir nada: lo de siempre
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        a = Ajustes.actuales()
        self.assertEqual((a.frecuencia_amplio, a.puertos_amplio, a.ritmo_amplio), (0, '', 300))
        r = self.client.post(reverse('nucleo:ajustes'), {**base, 'frecuencia_amplio': '168',
                                                         'puertos_amplio': '1-40000', 'ritmo_amplio': '100'})
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        a = Ajustes.actuales()
        self.assertEqual((a.frecuencia_amplio, a.puertos_amplio, a.ritmo_amplio), (168, '1-40000', 100))
        for campo, malo in (('puertos_amplio', '1-70000'), ('ritmo_amplio', '5'), ('ritmo_amplio', '9000'),
                            ('frecuencia_amplio', '3')):
            with self.subTest(campo=campo, malo=malo):
                r = self.client.post(reverse('nucleo:ajustes'), {**base, campo: malo})
                self.assertIn(campo, r.context['form'].errors)
        self.assertContains(self.abre(reverse('nucleo:ajustes')), 'Escaneo amplio')
