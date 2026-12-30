"""
Lo que se apunta de los informes de una sonda (sondas/aplica.py) es lo mismo que si el escáner del central hubiera
leído esa red: la misma red simulada (el barrido) o los mismos servidores de verdad en 127.0.0.1 (los puertos, sus
certificados y sus webs por nombre), leída una vez por el central y otra por la sonda (sondas/lectura.py, con su
configuración pedida a la API y su informe mandado a la API), deja la base igual: las IPs y sus estados, la cola de
equipos descubiertos, los avisos, el histórico, los puertos, los certificados, las webs y el historial; solo cambia
quién firma («Sonda <nombre>» en vez de «Escáner»). Lo hace con la cuenta del escáner (escaner/tests_cuenta.py la
vuelve a lanzar así). También lo que hay en cada puerto (escaner/servicios.py en la sonda, apuntado con
escaner/identificacion.py en el central): los mismos campos de cada puerto, los mismos avisos «S · Servicio expuesto»
y el mismo historial, preguntando lo mismo y cuando toca (los nuevos y reabiertos en el momento, los demás cada 20 h).

Además: el escáner del central no recorre los segmentos de una sonda (ni sus puertos, ni lo que hay en ellos, ni sus
certificados, ni sus webs, ni el escaneo amplio, ni sus conflictos) ni abre ninguna conexión a sus IPs, lo de una
sonda revocada o muy viejo se descarta, lo que ya no es de sus segmentos se quita al apuntar, y uno que falla no para
los demás.
"""
import asyncio
import io
import ipaddress
import socket
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest import mock

from django.core.management import call_command
from django.db import models, transaction
from django.db.models import F
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion, Despliegue
from certificados.models import Certificado
from descubrimiento.models import EquipoDescubierto, NombresProbados, WebEncontrada
from escaner import certificados as certificados_escaner
from escaner import servicios
from escaner import sondas as red_local
from escaner import tests as pruebas_escaner        # (sin importar sus clases: se lanzarían también aquí)
from escaner import webs
from escaner.models import Aviso, Avistamiento, EstadoSegmento, IPEnConflicto
from escaner.puertos import EscaneoAmplio, EscaneoPuertos
from escaner.servicios import Identificado
from escaner.tests import equipo, pasada, red_simulada
from escaner.tests_webs import pagina
from escaner.tests_webs_nombres import Sitios, sin_resolver
from maquinas.models import MAC, Acceso, Maquina
from nucleo.historial import modelos_eventos, seguido
from nucleo.models import Ajustes
from nucleo.pruebas import inet, red
from red.models import DireccionIP, PuertoAbierto, Segmento

from . import aplica, esquema, lectura, tokens
from .models import EstadoInforme, ReporteSonda, SegmentoDeSonda, Sonda

MODELOS = (DireccionIP, Maquina, MAC, Aviso, Avistamiento, EstadoSegmento, IPEnConflicto, EquipoDescubierto,
           PuertoAbierto, Acceso, WebEncontrada, Certificado, NombresProbados)
AUTORES = ('Escáner', 'Sonda Almacén')
QUIENES = ('El escáner', 'La sonda Almacén')


def normaliza(valor, desde):
    """Lo que no puede ser igual en las dos lecturas: la hora (la de cada una; también en milisegundos, la de los
    nombres probados) y quién firma."""
    if isinstance(valor, datetime) and valor >= desde:
        return 'AHORA'
    if type(valor) is int and int(desde.timestamp() * 1000) <= valor < 10 ** 14:
        return 'AHORA'
    if isinstance(valor, str):
        for quien in (*AUTORES, *QUIENES):
            valor = valor.replace(quien, 'QUIEN')
        return valor
    if isinstance(valor, dict):
        return {k: normaliza(v, desde) for k, v in sorted(valor.items())}
    if isinstance(valor, (list, tuple)):
        return [normaliza(v, desde) for v in valor]
    return valor


def fila(obj, desde, sin=()):
    datos = []
    for f in obj._meta.concrete_fields:
        if f.primary_key or f.name in sin:
            continue
        if f.is_relation:
            try:
                destino = getattr(obj, f.name)
            except models.ObjectDoesNotExist:
                destino = None
            datos.append((f.name, None if destino is None else normaliza(str(destino), desde)))
        else:
            datos.append((f.name, normaliza(getattr(obj, f.attname), desde)))
    return tuple(datos)


def foto(desde):
    """Lo que hay en la base de lo que apunta el escáner (sin las claves: las de lo nuevo no coinciden), con lo que ha
    cambiado desde «desde» en el historial."""
    salida = {}
    for modelo in MODELOS:
        salida[modelo._meta.label] = sorted(repr(fila(o, desde)) for o in modelo.objects.all())
    salida['certificados de cada máquina'] = sorted(
        (c.huella, sorted(str(m) for m in c.maquinas.all())) for c in Certificado.objects.all())
    for evento in modelos_eventos():
        if seguido(evento) in (Sonda,):
            continue
        filas = []
        for e in evento.objects.filter(pgh_created_at__gte=desde).select_related('pgh_context'):
            contexto = (e.pgh_context.metadata or {}) if e.pgh_context_id else {}
            filas.append(repr((e.pgh_label, fila(e, desde, sin=('pgh_obj', 'pgh_context', 'pgh_created_at', 'id')),
                               normaliza(contexto.get('usuario'), desde), normaliza(contexto.get('motivo'), desde))))
        if filas:
            salida[evento._meta.label] = sorted(filas)
    return salida


@contextmanager
def deshecho():
    """Lo de dentro, y después como si no hubiera pasado (las claves que ha gastado, sí)."""
    with transaction.atomic():
        yield
        transaction.set_rollback(True)


class ComoLaSonda:
    """Lo que hace una sonda de verdad, contra la API: su configuración, su lectura y su informe."""

    def sonda_de(self, *segmentos):
        self.sonda = Sonda.objects.create(nombre='Almacén')
        for s in segmentos:
            SegmentoDeSonda.objects.create(sonda=self.sonda, segmento=s)
        self.token = tokens.pon(self.sonda)
        self.cabeceras = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}

    def configuracion(self):
        Sonda.objects.filter(pk=self.sonda.pk).update(ultima_configuracion=None)
        r = self.client.get(reverse('sondas:api_configuracion'), **self.cabeceras)
        self.assertEqual(r.status_code, 200)
        return esquema.lee_json(esquema.descomprime(r.content, comprimido=esquema.MAXIMO_JSON))

    def manda(self, informe):
        r = self.client.generic('POST', reverse('sondas:api_informe'), esquema.comprime(informe),
                                content_type='application/json', HTTP_CONTENT_ENCODING='gzip', **self.cabeceras)
        self.assertEqual(r.status_code, 202, r.content)
        return ReporteSonda.objects.get(pk=r.json()['informe'])

    def apunta(self):
        salida = io.StringIO()
        call_command('informes_sondas', stdout=salida)
        return salida.getvalue()


@override_settings(SECURE_SSL_REDIRECT=False)
class ElBarrido(ComoLaSonda, TestCase):
    """La red de escaner/tests.Reglas (un poco de todo: altas en Revisar, cambios de estado, MACs, avisos, rangos DHCP,
    redes del mismo cable y enrutadas), leída por el central y por la sonda."""

    @classmethod
    def setUpTestData(cls):
        pruebas_escaner.Reglas.setUpTestData.__func__(cls)

    def lee(self, **simulacion):
        red_ = {**pruebas_escaner.Reglas.RED, **simulacion.pop('arp', {})}
        return dict(arp=red_, ping={'192.168.1.10', '172.16.5.1'}, puertos={'192.168.1.11': 443}, **simulacion)

    def test_lo_mismo_que_el_escaner_del_central(self):
        desde = timezone.now()
        with deshecho():
            p = pasada(**self.lee())
            del_central = foto(desde)
        self.assertTrue(p.cambios and p.altas and p.avisos)            # hay de todo

        desde = timezone.now()
        self.sonda_de(self.seg, self.seg_l2, self.seg_enrutado)
        with red_simulada(**self.lee()):
            config = self.configuracion()
            informe = lectura.barrido(config, salida=lambda _: None)
        r = self.manda(informe)
        self.assertEqual(r.descartados, 0)
        self.assertIn('apuntado', self.apunta())
        r.refresh_from_db()
        self.assertEqual((r.estado, r.errores), (EstadoInforme.APLICADO, ''))
        # lo de las máquinas (Visto por última vez, Apagada) lo pone al día la pasada del central, para todas: aquí,
        # sin nada que barrer (todos sus segmentos son de la sonda)
        p = pasada()
        self.assertEqual(p.vistos, {})
        de_la_sonda = foto(desde)
        self.assertEqual(de_la_sonda, del_central)
        # firmado por la sonda
        self.assertTrue(DireccionIP.pgh_event_model.objects.filter(pgh_context__metadata__usuario='Sonda Almacén')
                        .exists())
        self.assertFalse(DireccionIP.pgh_event_model.objects.filter(pgh_created_at__gte=desde,
                                                                    pgh_context__metadata__usuario='Escáner').exists())

    def test_un_segmento_que_no_se_ve_bien(self):
        """El barrido que falla: pasada mala, con su aviso E, como en el central (y dicho por la sonda)."""
        fallo = {'10.20.0.0/23': RuntimeError('arp-scan: no se puede abrir eth0')}
        desde = timezone.now()
        with deshecho():
            pasada(**self.lee(arp=fallo))
            del_central = foto(desde)
        desde = timezone.now()
        self.sonda_de(self.seg, self.seg_l2, self.seg_enrutado)
        with red_simulada(**self.lee(arp=fallo)):
            informe = lectura.barrido(self.configuracion(), salida=lambda _: None)
        self.manda(informe)
        self.apunta()
        pasada()
        self.assertEqual(foto(desde), del_central)
        aviso = Aviso.objects.get(tipo='E')
        self.assertTrue(aviso.texto.startswith('La sonda Almacén no ve bien la red 10.20.0.0/23.'), aviso.texto)

    def test_el_central_no_recorre_los_de_la_sonda(self):
        self.sonda_de(self.seg)
        p = pasada(**self.lee())
        barridos = [s.red for s, metodo, seg, *_ in p.segmentos if seg is not None]
        self.assertNotIn(self.seg.red, barridos)
        self.assertIn(self.seg_l2.red, barridos)
        self.assertFalse([ip for ip in p.vistos if ipaddress.ip_address(ip) in self.seg.red])
        self.assertFalse(EstadoSegmento.objects.filter(segmento=self.seg, ultimo_intento__isnull=False)
                         .exclude(ultimo_intento__lt=timezone.now() - timedelta(minutes=1)).exists())
        self.assertFalse(DireccionIP.objects.filter(direccion=inet('10.20.0.60/23')).exists())
        # tampoco si está revocada: sus segmentos siguen siendo suyos hasta que se le quiten
        tokens.revoca(self.sonda)
        p = pasada(**self.lee())
        self.assertFalse([ip for ip in p.vistos if ipaddress.ip_address(ip) in self.seg.red])
        # quitado, lo vuelve a recorrer el central
        SegmentoDeSonda.objects.all().delete()
        p = pasada(**self.lee())
        self.assertIn('10.20.0.60', p.vistos)

    def test_ni_sus_conflictos(self):
        """Los conflictos de IP de los segmentos de la sonda los lleva la pasada de sus informes, no la del central
        (así una no deshace lo de la otra): una IP en «Conflicto de IP» de su segmento sigue así tras la del central."""
        IPEnConflicto.objects.create(ip='10.20.0.50', estado_anterior='asignada', motivo='Dos MACs a la vez')
        DireccionIP.objects.filter(pk=self.a.pk).update(estado='conflicto')
        self.sonda_de(self.seg)
        pasada(**self.lee())
        self.assertTrue(IPEnConflicto.objects.filter(ip='10.20.0.50').exists())
        self.assertEqual(DireccionIP.objects.get(pk=self.a.pk).estado, 'conflicto')
        # sin la sonda, el central ve que ya no hay conflicto
        SegmentoDeSonda.objects.all().delete()
        pasada(**self.lee())
        self.assertFalse(IPEnConflicto.objects.filter(ip='10.20.0.50').exists())
        self.assertEqual(DireccionIP.objects.get(pk=self.a.pk).estado, 'asignada')


@override_settings(SECURE_SSL_REDIRECT=False)
class LosPuertos(ComoLaSonda, TestCase):
    """El escaneo de puertos con un servidor de varias webs de verdad en 127.0.0.1 (como
    escaner/tests_webs_nombres.DeVerdadEnElEscaneo), por el central y por la sonda."""
    maxDiff = None

    @classmethod
    def setUpTestData(cls):
        cls.segmento = Segmento.objects.create(red=red('127.0.0.0/8'), escanear=True)
        m = Maquina.objects.create(nombre='web1')
        MAC.objects.create(direccion='02:00:00:00:04:01', maquina=m)
        cls.web1 = DireccionIP.objects.create(direccion=inet('127.0.0.1/8'), maquina=m, estado='asignada',
                                              nombre_dns='web1.example.org')
        wiki = Aplicacion.objects.create(nombre='WIKI', url='https://wiki.example.org/')
        Despliegue.objects.create(aplicacion=wiki, maquina=m)
        Aplicacion.objects.create(nombre='TIENDA', url='https://tienda.example.org/')

    @contextmanager
    def red_de_verdad(self, sitios):
        puerto = sitios.puerto
        with mock.patch.object(red_local, 'abiertos', side_effect=lambda objetivos: {
                    ip: {puerto, 22} & set(p) for ip, p in objetivos.items() if ip == '127.0.0.1'}), \
                mock.patch.object(red_local, 'nombres_dns', return_value={'127.0.0.1': 'web1.example.org'}), \
                mock.patch.object(certificados_escaner, 'PUERTOS_TLS', certificados_escaner.PUERTOS_TLS | {puerto}), \
                mock.patch.object(webs, 'PUERTOS_WEB', webs.PUERTOS_WEB | {puerto}), \
                mock.patch.object(webs, 'HTTPS_PRIMERO', webs.HTTPS_PRIMERO | {puerto}), \
                sin_resolver(self):
            yield

    def sitios(self):
        return Sitios(self, {'': pagina('Inicio'), 'intranet.example.org': pagina('Intranet'),
                             'wiki.example.org': pagina('Wiki')},
                      certs={'': ('web1.example.org', ('web1.example.org', 'intranet.example.org', '*.example.org')),
                             'intranet.example.org': ('intranet.example.org', ()),
                             'wiki.example.org': ('wiki.example.org', ())})

    def test_lo_mismo_que_el_escaner_del_central(self):
        s = self.sitios()
        ajustes = Ajustes.actuales()
        ajustes.puertos_escaner = f'22,{s.puerto}'
        ajustes.save()
        desde = timezone.now()
        with deshecho():
            with self.red_de_verdad(s):
                e = EscaneoPuertos(salida=lambda _: None).ejecuta(Ajustes.actuales())
            del_central = foto(desde)
        self.assertEqual(len(e.nuevos), 2)
        self.assertEqual(e.servicios.preguntados, 2)          # lo que hay en cada puerto, de verdad
        self.assertEqual(WebEncontrada.objects.count(), 0)              # deshecho
        self.assertEqual(len(del_central['descubrimiento.WebEncontrada']), 3)
        sni = list(s.sni)

        desde = timezone.now()
        self.sonda_de(self.segmento)
        s.sni.clear()
        config = self.configuracion()
        self.assertEqual(config['puertos']['lista'], [22, s.puerto])
        with self.red_de_verdad(s):
            informe = lectura.puertos(config, salida=lambda _: None)
        self.assertEqual(sorted(s.sni, key=str), sorted(sni, key=str))    # lo mismo leído, con los mismos nombres
        r = self.manda(informe)
        with self.red_de_verdad(s):           # los puertos TLS y web de la prueba, también en el central
            self.apunta()
        r.refresh_from_db()
        self.assertEqual((r.estado, r.errores), (EstadoInforme.APLICADO, ''), r.resumen)
        de_la_sonda = foto(desde)
        self.assertEqual(de_la_sonda, del_central)
        self.assertEqual(WebEncontrada.objects.count(), 3)
        self.assertEqual(Certificado.objects.count(), 3)
        # el escaneo de puertos del central es el suyo: el de la sonda no lo cambia
        self.assertIsNone(Ajustes.actuales().ultimo_escaneo_puertos)

        # otra vez, más tarde: lo mismo, sin repetir nada (la sonda sabe lo que ya hay, por su configuración)
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=21))
        s.sni.clear()
        ReporteSonda.objects.update(recibido=timezone.now() - timedelta(days=1))
        config = self.configuracion()
        with self.red_de_verdad(s):
            informe = lectura.puertos(config, salida=lambda _: None)
        self.manda(informe)
        with self.red_de_verdad(s):
            self.apunta()
        self.assertEqual(Certificado.objects.count(), 3)
        self.assertEqual(WebEncontrada.objects.count(), 3)

    def test_el_central_no_mira_sus_puertos(self):
        self.sonda_de(self.segmento)
        llamadas = []
        with mock.patch.object(red_local, 'abiertos', side_effect=lambda o: llamadas.append(o) or {}), \
                mock.patch.object(red_local, 'nombres_dns', return_value={}):
            e = EscaneoPuertos(salida=lambda _: None).ejecuta(Ajustes.actuales())
        self.assertEqual(e.objetivos(), {})
        self.assertEqual(llamadas, [{}])


IP_SONDA = '10.20.0.80'
SSH = Identificado(servicio='ssh', producto='OpenSSH', version='9.2p1', detalle='SSH-2.0-OpenSSH_9.2p1')
REDIS = Identificado(servicio='redis', producto='Redis', version='7.2.4', riesgo='redis',
                     detalle='Contesta a PING sin pedir contraseña.')
CON_CLAVE = Identificado(servicio='redis', producto='Redis', detalle='Pide contraseña.')
AJP = Identificado(servicio='ajp13', producto='AJP (Apache JServ Protocol)', riesgo='ajp',
                   detalle='Contesta al CPing de AJP con un CPong.')
PANEL = Identificado(servicio='http', producto='nginx', version='1.26.2', http=True, detalle='HTTP/1.1 200 OK')
NO_CONECTA = Identificado(error='No acepta la conexión.')


@override_settings(SECURE_SSL_REDIRECT=False)
class LaIdentificacion(ComoLaSonda, TestCase):
    """Lo que hay en cada puerto, con la red de mentira (servicios.identifica y lo de escaner/sondas.py): leído por el
    central y por la sonda desde el mismo punto, varias veces seguidas (nuevos, al rato, pasadas 20 h con cambios,
    reabiertos), deja lo mismo en los puertos, los avisos (también los «S · Servicio expuesto») y el historial. La sonda
    pregunta lo mismo que el central y cuando toca, y el central, al apuntarlo, no pregunta nada."""
    maxDiff = None

    @classmethod
    def setUpTestData(cls):
        cls.segmento = Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        cls.srv = equipo('srv-cache', '02:00:00:00:00:80', f'{IP_SONDA}/23')
        ajustes = Ajustes.actuales()
        ajustes.puertos_escaner = '22,6379,8009,8080'
        ajustes.save()

    @contextmanager
    def red(self, abiertos, vistos, preguntas):
        """La red de mentira: abiertos = {puertos} de IP_SONDA; vistos = {puerto: Identificado}. En preguntas, lo que
        se ha preguntado (ip, puerto)."""
        def identifica(ip, puerto, **_):
            preguntas.append((ip, puerto))
            return vistos.get(puerto, NO_CONECTA)

        def lee_una(ip, puerto, **opciones):
            return webs.Lectura(esquema='http', codigo=200, url=f'http://{ip}:{puerto}/', titulo=f'Panel {puerto}',
                                servidor='nginx')
        with mock.patch.object(red_local, 'abiertos', side_effect=lambda o: {
                    ip: set(abiertos) & set(p) for ip, p in o.items() if ip == IP_SONDA}), \
                mock.patch.object(red_local, 'nombres_dns', return_value={}), \
                mock.patch.object(red_local, 'certificado', return_value=None), \
                mock.patch.object(servicios, 'identifica', side_effect=identifica), \
                mock.patch.object(webs, 'lee_una', side_effect=lee_una):
            yield

    def por_el_central(self, abiertos, vistos):
        """(lo que deja el escaneo de puertos del central, lo que ha preguntado): sin la sonda y deshecho después."""
        desde = timezone.now()
        preguntas = []
        with deshecho():
            SegmentoDeSonda.objects.all().delete()
            with self.red(abiertos, vistos, preguntas):
                EscaneoPuertos(salida=lambda _: None).ejecuta(Ajustes.actuales())
            return foto(desde), sorted(preguntas)

    def por_la_sonda(self, abiertos, vistos):
        """(lo que deja el informe de la sonda, lo que ha preguntado ella, su informe). Al apuntarlo, el central no
        pregunta nada."""
        desde = timezone.now()
        preguntas = []
        config = self.configuracion()
        with self.red(abiertos, vistos, preguntas):
            informe = lectura.puertos(config, salida=lambda _: None)
        r = self.manda(informe)
        self.assertEqual(r.descartados, 0)
        with mock.patch.object(servicios, 'identifica', side_effect=AssertionError('el central no pregunta')), \
                mock.patch.object(webs, 'lee_una', side_effect=AssertionError('el central no lee webs')), \
                mock.patch.object(red_local, 'certificado', side_effect=AssertionError('ni certificados')):
            self.apunta()
        r.refresh_from_db()
        self.assertEqual((r.estado, r.errores), (EstadoInforme.APLICADO, ''), r.resumen)
        return foto(desde), sorted(preguntas), informe

    def lo_mismo(self, abiertos, vistos):
        del_central, al_central = self.por_el_central(abiertos, vistos)
        de_la_sonda, a_la_sonda, informe = self.por_la_sonda(abiertos, vistos)
        self.assertEqual(a_la_sonda, al_central)
        self.assertEqual(de_la_sonda, del_central)
        return a_la_sonda, informe

    def puerto(self, numero):
        return PuertoAbierto.objects.get(ip=self.srv, puerto=numero)

    def expuestos(self, **filtros):
        return Aviso.objects.filter(tipo='S', ip=IP_SONDA, **filtros)

    def test_lo_mismo_que_el_central_y_cuando_toca(self):
        self.sonda_de(self.segmento)
        # 1 · todo nuevo: se pregunta a todos; Redis sin contraseña da su aviso; el 9999 habla HTTP (una web en un
        # puerto que no es de webs) y en el 8080 hay un SSH (no es una web, aunque el puerto suela serlo)
        vistos = {22: SSH, 6379: REDIS, 8080: SSH, 9999: PANEL}
        preguntas, informe = self.lo_mismo({22, 6379, 8080, 9999}, vistos)
        self.assertEqual(preguntas, [(IP_SONDA, 22), (IP_SONDA, 6379), (IP_SONDA, 8080)])   # el 9999 no se mira
        self.assertEqual(len(informe['puertos']['identificaciones']), 3)
        p = self.puerto(6379)
        self.assertEqual((p.servicio, p.servicio_visto, p.producto, p.version, p.riesgo, p.tls, p.http),
                         ('redis', 'redis', 'Redis', '7.2.4', 'redis', False, False))
        self.assertEqual(self.puerto(8080).servicio, 'ssh')
        aviso, = self.expuestos()
        self.assertTrue(aviso.texto.startswith(f'Puerto 6379/tcp en {IP_SONDA} (srv-cache): Redis sin contraseña'))
        evento = (PuertoAbierto.pgh_event_model.objects.filter(pgh_obj_id=p.pk, pgh_context__metadata__motivo=(
            f'Identificado en {IP_SONDA}:6379')).select_related('pgh_context').get())
        self.assertEqual(evento.pgh_context.metadata['usuario'], 'Sonda Almacén')
        self.assertFalse(WebEncontrada.objects.exists())        # el SSH del 8080 no es una web

        # 2 · un puerto que ya se conoce abierto y no es de la lista (lo trajo un escaneo importado): se prueba también;
        # está abierto, habla HTTP y es nuevo para la identificación (no se le ha preguntado nunca)
        PuertoAbierto.objects.create(ip=self.srv, puerto=9999, primera=timezone.now(), ultima=timezone.now())
        preguntas, informe = self.lo_mismo({22, 6379, 8080, 9999}, vistos)
        self.assertEqual(preguntas, [(IP_SONDA, 9999)])     # los demás, identificados hace poco
        self.assertEqual(informe['puertos']['ips'][0]['conocidos'], [9999])
        self.assertTrue(self.puerto(9999).http)
        self.assertEqual(WebEncontrada.objects.get().puerto.puerto, 9999)     # en cualquier puerto que hable HTTP

        # 3 · pasadas 20 h: se pregunta otra vez a todos. Redis ya pide contraseña (su aviso se cierra), el 22 se ha
        # cerrado y en el 8009 hay un AJP abierto (nuevo, con su aviso)
        PuertoAbierto.objects.update(identificado=F('identificado') - timedelta(hours=21))
        vistos = {22: SSH, 6379: CON_CLAVE, 8009: AJP, 8080: SSH, 9999: PANEL}
        preguntas, _ = self.lo_mismo({6379, 8009, 8080, 9999}, vistos)
        self.assertEqual(preguntas, [(IP_SONDA, 6379), (IP_SONDA, 8009), (IP_SONDA, 8080), (IP_SONDA, 9999)])
        self.assertEqual(self.expuestos(revisado__isnull=False).get().revisado_por,
                         'Sonda Almacén (ya no está expuesto)')
        self.assertEqual(self.expuestos(revisado__isnull=True).get().texto.split(':')[0],
                         f'Puerto 8009/tcp en {IP_SONDA} (srv-cache)')
        self.assertEqual(self.puerto(22).estado, 'cerrado')

        # 4 · al rato, el 22 se abre otra vez: a él se le pregunta en el momento (y no contesta: se queda lo de antes);
        # a los demás, no
        preguntas, _ = self.lo_mismo({22, 6379, 8009, 8080, 9999}, {**vistos, 22: NO_CONECTA})
        self.assertEqual(preguntas, [(IP_SONDA, 22)])
        self.assertEqual((self.puerto(22).servicio_visto, self.puerto(22).producto), ('ssh', 'OpenSSH'))

    def test_lo_de_windows_que_habla_http_no_se_lee_como_web(self):
        """WSD y WinRM (escaner/webs.NO_SON_WEB) hablan HTTP y se identifican, pero ni la sonda ni el central los leen
        como web: solo el 9999."""
        self.sonda_de(self.segmento)
        ajustes = Ajustes.actuales()
        ajustes.puertos_escaner = '5357,5985,9999'
        ajustes.save()
        wsd = Identificado(servicio='wsd', producto='Web Services for Devices (WSD)', version='2.0', http=True,
                           detalle='HTTP/1.1 503 Service Unavailable')
        winrm = Identificado(servicio='winrm', producto='Windows Remote Management (WinRM)', version='2.0', http=True,
                             detalle='HTTP/1.1 404 Not Found')
        preguntas, _ = self.lo_mismo({5357, 5985, 9999}, {5357: wsd, 5985: winrm, 9999: PANEL})
        self.assertEqual(preguntas, [(IP_SONDA, 5357), (IP_SONDA, 5985), (IP_SONDA, 9999)])
        self.assertEqual([(self.puerto(n).servicio, self.puerto(n).http) for n in (5357, 5985)],
                         [('wsd', True), ('winrm', True)])
        self.assertEqual(list(WebEncontrada.objects.values_list('puerto__puerto', flat=True)), [9999])


@override_settings(SECURE_SSL_REDIRECT=False)
class ElCentralNoSeConecta(ComoLaSonda, TestCase):
    """El central no abre ninguna conexión a las IPs de los segmentos de una sonda: ni el escaneo de puertos (tampoco a
    los puertos que ya se les conocen), ni la identificación, ni los certificados, ni las webs, ni el escaneo amplio,
    ni al apuntar el informe de la sonda (con lo identificado, los certificados y las webs que trae). Se mira en los
    sockets y en asyncio: lo que se intenta se apunta y se rechaza."""

    @classmethod
    def setUpTestData(cls):
        cls.de_la_sonda = Segmento.objects.create(red=red('10.20.0.0/24'), escanear=True)
        cls.del_central = Segmento.objects.create(red=red('10.20.5.0/24'), escanear=True)
        cls.lejos = equipo('srv-lejos', '02:00:00:00:00:81', '10.20.0.81/24')
        cls.cerca = equipo('srv-cerca', '02:00:00:00:00:82', '10.20.5.82/24')
        hace = timezone.now() - timedelta(days=3)
        for o in (cls.lejos, cls.cerca):
            # uno de la lista y otro que ya se le conoce (lo encontró un escaneo amplio), identificados hace días
            for numero in (443, 8009):
                PuertoAbierto.objects.create(ip=o, puerto=numero, primera=hace, ultima=hace, identificado=hace)
        ajustes = Ajustes.actuales()
        ajustes.puertos_escaner = '22,443'
        ajustes.frecuencia_amplio = 24
        ajustes.puertos_amplio = '20-25,440-445,8000-8010'
        ajustes.ritmo_amplio = 5000
        ajustes.save()

    @contextmanager
    def conexiones(self):
        """Lo de dentro, con cada conexión que se intenta (IP) apuntada y rechazada."""
        intentos = []

        def apunta(destino):
            ip = destino[0] if isinstance(destino, tuple) else destino
            intentos.append(str(ip))
            raise ConnectionRefusedError('rechazada en la prueba')

        async def abre(host, port, *args, **kwargs):
            apunta((host, port))

        def inverso(ip):
            intentos.append(str(ip))
            raise socket.herror('sin DNS en la prueba')
        with mock.patch.object(socket.socket, 'connect', autospec=True, side_effect=lambda s, d: apunta(d)), \
                mock.patch.object(socket.socket, 'connect_ex', autospec=True, side_effect=lambda s, d: apunta(d)), \
                mock.patch.object(socket, 'create_connection', side_effect=lambda d, *a, **k: apunta(d)), \
                mock.patch.object(socket, 'gethostbyaddr', side_effect=inverso), \
                mock.patch.object(asyncio, 'open_connection', side_effect=abre):
            yield intentos

    def test_ninguna_conexion_a_sus_ips(self):
        self.sonda_de(self.de_la_sonda)
        Maquina.objects.filter(nombre='srv-lejos').update(num_serie='ABC1234')
        # lo que manda la sonda (lo lee en su red: aquí, de mentira), con lo identificado, un certificado y una web: la
        # gestión remota de un servidor, con lo que ha dicho sin entrar (lo lee la sonda) y su cifrado débil
        config = self.configuracion()
        self.assertEqual([x['ip'] for x in config['ips']], ['10.20.0.81'])
        ajp = Identificado(servicio='ajp13', producto='AJP (Apache JServ Protocol)', riesgo='ajp', detalle='CPong.')
        https = Identificado(servicio='https', producto='nginx', tls=True, http=True, detalle='HTTP/1.1 200 OK')
        vistos = {443: https, 8009: ajp}
        with mock.patch.object(red_local, 'abiertos', return_value={'10.20.0.81': {443, 8009}}) as abiertos, \
                mock.patch.object(red_local, 'nombres_dns', return_value={}), \
                mock.patch.object(red_local, 'certificado', return_value=None), \
                mock.patch.object(servicios, 'identifica', side_effect=lambda ip, puerto, **_: vistos[puerto]), \
                mock.patch.object(webs, 'lee_una', return_value=webs.Lectura(
                    esquema='https', codigo=200, url='https://10.20.0.81/', titulo='iDRAC9', pistas=('idrac',),
                    sujeto='CN=idrac-ABC1234,OU=Remote Access Group,O=Dell Inc.', emisor='CN=idrac-ABC1234',
                    cifrado_debil='TLSv1 · ECDHE-RSA-AES256-SHA',
                    gestion={'num_serie': 'ABC1234', 'fabricante': 'Dell', 'fuentes': {'num_serie': 'redfish'}})):
            informe = lectura.puertos(config, salida=lambda _: None)
        # el que ya se le conoce, también
        self.assertEqual(abiertos.call_args.args[0], {'10.20.0.81': [22, 443, 8009]})
        self.assertEqual(len(informe['puertos']['identificaciones']), 2)
        self.assertTrue(informe['puertos']['certificados'] and informe['puertos']['webs'])
        self.manda(informe)

        with self.conexiones() as intentos:
            self.apunta()
            EscaneoPuertos(salida=lambda _: None).ejecuta(Ajustes.actuales())
            EscaneoAmplio(salida=lambda _: None).ejecuta(Ajustes.actuales())
        lejos = [ip for ip in intentos if ipaddress.ip_address(ip) in self.de_la_sonda.red]
        self.assertEqual(lejos, [])
        # (y se ha intentado: el central sí lee lo suyo)
        self.assertIn('10.20.5.82', intentos)
        # lo de la sonda, apuntado sin conectarse: lo identificado (con su aviso), el certificado pedido y su web
        p = PuertoAbierto.objects.get(ip=self.lejos, puerto=8009)
        self.assertEqual((p.servicio_visto, p.riesgo), ('ajp13', 'ajp'))
        self.assertTrue(Aviso.objects.filter(tipo='S', ip='10.20.0.81', revisado__isnull=True).exists())
        self.assertTrue(WebEncontrada.objects.filter(puerto__ip=self.lejos, puerto__puerto=443).exists())
        self.assertTrue(PuertoAbierto.objects.get(ip=self.lejos, puerto=443).tls)
        # qué es, con lo que leyó la sonda: la gestión remota de su máquina (por su nº de serie), con su cifrado débil
        # y su aviso
        w = WebEncontrada.objects.get(puerto__ip=self.lejos, puerto__puerto=443, host='')
        self.assertEqual((w.categoria, w.producto, w.identificadores['num_serie'], w.maquina_gestionada.nombre,
                          w.gestion, w.cifrado_debil, w.pistas),
                         ('gestion_remota', 'iDRAC 9', 'ABC1234', 'srv-lejos', 'automatica',
                          'TLSv1 · ECDHE-RSA-AES256-SHA', ['idrac']))
        self.assertEqual(w.lectura_gestion['fuentes'], {'num_serie': 'redfish'})
        self.assertTrue(Aviso.objects.filter(tipo='C', ip='10.20.0.81', revisado__isnull=True).exists())


@override_settings(SECURE_SSL_REDIRECT=False)
class AlApuntar(ComoLaSonda, TestCase):
    @classmethod
    def setUpTestData(cls):
        pruebas_escaner.Reglas.setUpTestData.__func__(cls)

    def informe(self):
        with red_simulada(arp=pruebas_escaner.Reglas.RED, ping={'192.168.1.10'}):
            return self.manda(lectura.barrido(self.configuracion(), salida=lambda _: None))

    def test_revocada_o_muy_viejo_se_descarta(self):
        self.sonda_de(self.seg)
        r = self.informe()
        tokens.revoca(self.sonda)
        self.apunta()
        r.refresh_from_db()
        self.assertEqual(r.estado, EstadoInforme.DESCARTADO)
        self.assertIn('revocada', r.errores)
        self.assertFalse(DireccionIP.objects.filter(direccion=inet('10.20.0.60/23')).exists())
        # viejo
        self.token = tokens.pon(self.sonda)
        self.cabeceras = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        r = self.informe()
        ReporteSonda.objects.filter(pk=r.pk).update(recibido=timezone.now() - aplica.MAXIMO_EDAD - timedelta(1))
        self.apunta()
        r.refresh_from_db()
        self.assertEqual(r.estado, EstadoInforme.DESCARTADO)
        self.assertFalse(DireccionIP.objects.filter(direccion=inet('10.20.0.60/23')).exists())

    def test_lo_que_ya_no_es_suyo_se_quita(self):
        """Un segmento que se le quita entre el informe y el apunte: lo suyo no se apunta (se cuenta)."""
        self.sonda_de(self.seg, self.seg_l2)
        r = self.informe()
        self.assertEqual(r.descartados, 0)
        SegmentoDeSonda.objects.filter(segmento=self.seg).delete()
        self.apunta()
        r.refresh_from_db()
        self.assertEqual(r.estado, EstadoInforme.APLICADO)
        self.assertGreater(r.descartados, 5)
        self.assertFalse(DireccionIP.objects.filter(direccion=inet('10.20.0.60/23')).exists())
        self.assertFalse(EstadoSegmento.objects.filter(segmento=self.seg, ultimo_intento__gte=r.recibido).exists())
        self.assertTrue(EstadoSegmento.objects.filter(segmento=self.seg_l2, ultimo_intento=r.recibido).exists())

    def test_uno_que_falla_no_para_los_demas(self):
        self.sonda_de(self.seg)
        malo = self.informe()
        bueno = self.informe()
        real = aplica.PasadaDeSonda.ejecuta

        def falla_el_primero(pasada_):
            if pasada_.ahora == malo.recibido:
                raise RuntimeError('sin base')
            return real(pasada_)
        with mock.patch.object(aplica.PasadaDeSonda, 'ejecuta', falla_el_primero), \
                self.assertLogs('sondas', 'ERROR'):
            self.apunta()
        malo.refresh_from_db()
        bueno.refresh_from_db()
        self.assertEqual((malo.estado, malo.errores), (EstadoInforme.ERROR, 'RuntimeError: sin base'))
        self.assertEqual(bueno.estado, EstadoInforme.APLICADO)
        self.assertIn('Pasada', bueno.resumen)
        # y ya no se vuelve a intentar
        self.assertEqual(aplica.apunta_pendientes(salida=lambda _: None), 0)

    def test_por_orden_de_llegada(self):
        self.sonda_de(self.seg)
        primero, segundo = self.informe(), self.informe()
        ReporteSonda.objects.filter(pk=primero.pk).update(recibido=segundo.recibido - timedelta(minutes=5))
        vistos = []
        real = aplica.apunta
        with mock.patch.object(aplica, 'apunta', side_effect=lambda i, a=None: vistos.append(i.pk) or real(i, a)):
            aplica.apunta_pendientes(salida=lambda _: None)
        self.assertEqual(vistos, [primero.pk, segundo.pk])
