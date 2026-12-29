"""
Lo que se apunta de los informes de una sonda (sondas/aplica.py) es lo mismo que si el escáner del central hubiera
leído esa red: la misma red simulada (el barrido) o los mismos servidores de verdad en 127.0.0.1 (los puertos, sus
certificados y sus webs por nombre), leída una vez por el central y otra por la sonda (sondas/lectura.py, con su
configuración pedida a la API y su informe mandado a la API), deja la base igual: las IPs y sus estados, la cola de
equipos descubiertos, los avisos, el histórico, los puertos, los certificados, las webs y el historial; solo cambia
quién firma («Sonda <nombre>» en vez de «Escáner»). Lo hace con la cuenta del escáner (escaner/tests_cuenta.py la
vuelve a lanzar así).

Además: el escáner del central no recorre los segmentos de una sonda (ni sus puertos ni sus conflictos), lo de una
sonda revocada o muy viejo se descarta, lo que ya no es de sus segmentos se quita al apuntar, y uno que falla no para
los demás.
"""
import io
import ipaddress
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest import mock

from django.core.management import call_command
from django.db import models, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion, Despliegue
from certificados.models import Certificado
from descubrimiento.models import EquipoDescubierto, NombresProbados, WebEncontrada
from escaner import certificados as certificados_escaner
from escaner import sondas as red_local
from escaner import tests as pruebas_escaner        # (sin importar sus clases: se lanzarían también aquí)
from escaner import webs
from escaner.models import Aviso, Avistamiento, EstadoSegmento, IPEnConflicto
from escaner.puertos import EscaneoPuertos
from escaner.tests import pasada, red_simulada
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
            # sin la identificación de servicios: la sonda todavía no la hace
            with self.red_de_verdad(s), mock.patch.object(EscaneoPuertos, '_servicios'):
                e = EscaneoPuertos(salida=lambda _: None).ejecuta(Ajustes.actuales())
            del_central = foto(desde)
        self.assertEqual(len(e.nuevos), 2)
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

    def test_con_su_identificacion(self):
        """La identificación del servicio de cada puerto (IDENTIFICA, la de escaner/servicios.py cuando esté), en su
        informe; se guarda con él."""
        def identifica(ip, puerto):
            return {'producto': 'OpenSSH', 'version': '9.6'} if puerto == 22 else None

        s = self.sitios()
        ajustes = Ajustes.actuales()
        ajustes.puertos_escaner = f'22,{s.puerto}'
        ajustes.save()
        self.sonda_de(self.segmento)
        config = self.configuracion()
        with self.red_de_verdad(s), mock.patch.object(lectura, 'IDENTIFICA', identifica):
            informe = lectura.puertos(config, salida=lambda _: None)
        self.assertEqual(informe['puertos']['identificaciones'],
                         [{'ip': '127.0.0.1', 'puerto': 22, 'datos': {'producto': 'OpenSSH', 'version': '9.6'}}])
        r = self.manda(informe)
        guardado = esquema.lee_json(esquema.descomprime(bytes(r.contenido)))
        self.assertEqual(guardado['puertos']['identificaciones'], informe['puertos']['identificaciones'])
        self.apunta()
        r.refresh_from_db()
        self.assertEqual(r.estado, EstadoInforme.APLICADO)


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
