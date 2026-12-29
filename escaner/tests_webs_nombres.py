"""
Pruebas de la lectura de las webs por su nombre (escaner/webs.py con escaner/nombres.py): un servidor con varias webs
en la misma IP, cada una con su certificado.
- de verdad, contra servidores de pruebas en 127.0.0.1 que eligen el certificado por el nombre del saludo TLS (SNI) y
  la página por la cabecera Host (los certificados se hacen aquí): el nombre va en el saludo y en Host, la conexión
  siempre a la IP (el nombre no se busca en el DNS), las redirecciones al mismo nombre se siguen y a otro no, un nombre
  que no vale no se pide, uno que sin nombre no saluda, y un certificado mal hecho no estropea la lectura;
- en el escaneo de puertos, de verdad: cada web por su nombre con su fila y enlazada con su certificado (apuntado una
  vez), y la que enseña lo mismo que la de la IP, sin fila;
- en el escaneo de puertos, con la lectura simulada: qué nombres se piden (los del inventario de esa máquina, los del
  certificado; el comodín no añade ninguno, ni los de las aplicaciones de otra máquina o de ninguna), cuáles no (los
  que no valen, de más: por puerto, con las descartadas sin ocupar sitio y el del inventario siempre; por IP; por
  pasada), en qué orden (los de las aplicaciones de ese puerto primero, los demás por turnos), cuándo (con la de la IP;
  la que ya tiene fila, con su tiempo), qué se apunta y qué no (sin nada distinto de la de la IP, también comparada con
  lo último que se leyó de ella en otra pasada; en otro puerto; sin respuesta), cuándo se ve la de un nombre (solo si
  enseña algo suyo, así que la que deja de tenerlo se acaba borrando) y con qué en el historial.
"""
import contextlib
import hashlib
import socket
import ssl
import tempfile
from collections import Counter
from datetime import timedelta
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import serialization
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from aplicaciones.models import Aplicacion, Despliegue
from certificados.models import Certificado
from descubrimiento.models import EstadoWeb, WebEncontrada
from nucleo.historial import modelo_eventos
from nucleo.models import Ajustes
from nucleo.pruebas import inet, red
from red.models import Segmento

from . import certificados, identificacion, nombres, sondas, webs
from .puertos import EscaneoPuertos
from .tests import equipo
from .tests_certificados import Pki
from .tests_webs import Servidor, cabeceras_de, pagina, redirige, respuesta, ruta_de


def contexto_de(carpeta, cert, k, nombre_):
    """Un contexto de servidor TLS con ese certificado."""
    pem, key = Path(carpeta, f'{nombre_}.pem'), Path(carpeta, f'{nombre_}.key')
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(pem, key)
    return contexto


def huella(der):
    return hashlib.sha256(der).hexdigest().upper()


class Sitios:
    """Un servidor con varias webs en 127.0.0.1, como un proxy inverso: cada nombre con su página (por la cabecera
    Host) y, en HTTPS, su certificado (por el nombre del saludo TLS); con cualquier otro nombre o sin él, los de por
    defecto. paginas = {nombre o '': respuesta, función(puerto) o {ruta: una de esas}}; certs = {nombre o '': (CN,
    otros nombres DNS)}: los certificados, de una CA de pruebas. sin_nombre_no_saluda: sin nombre en el saludo TLS, lo
    corta. self.der = {nombre: DER}; self.sni, los nombres de cada saludo (None: sin nombre)."""

    def __init__(self, prueba, paginas, certs=None, sin_nombre_no_saluda=False):
        self.paginas, self.sni, self.der = paginas, [], {}
        tls = None
        if certs is not None:
            pki = Pki()
            contextos = {}
            with tempfile.TemporaryDirectory() as carpeta:
                for i, (n, (cn, dns)) in enumerate(certs.items()):
                    der, cert, k = pki.servidor(cn, dns=dns)
                    self.der[n] = der
                    contextos[n] = contexto_de(carpeta, cert, k, f'c{i}')
            tls = contextos['']

            def elige(sock, nombre_, contexto):
                self.sni.append(nombre_)
                if nombre_ is None and sin_nombre_no_saluda:
                    return ssl.ALERT_DESCRIPTION_HANDSHAKE_FAILURE
                if nombre_ in contextos:
                    sock.context = contextos[nombre_]
                return None
        self.servidor = Servidor(prueba, self.responde, tls=tls)
        if tls is not None:
            tls.sni_callback = elige
        self.puerto = self.servidor.puerto

    def responde(self, peticion, servidor):
        host = cabeceras_de(peticion).get('host', '').rsplit(':', 1)[0]
        r = self.paginas.get(host, self.paginas[''])
        if isinstance(r, dict):
            r = r.get(ruta_de(peticion), respuesta(404))
        return r(servidor.puerto) if callable(r) else r

    def hosts(self):
        return [cabeceras_de(p)['host'] for p in self.servidor.peticiones]


def sin_resolver(prueba):
    """Que nada busque un nombre en el DNS: getaddrinfo, solo con IPs (create_connection lo llama con la de la
    petición). Devuelve el mock, para ver con qué se ha llamado."""
    real = socket.getaddrinfo

    def solo_ips(host, *args, **kwargs):
        prueba.assertEqual(host, '127.0.0.1', 'se ha buscado un nombre en el DNS')
        return real(host, *args, **kwargs)
    return mock.patch('socket.getaddrinfo', side_effect=solo_ips)


class PorSuNombreDeVerdad(SimpleTestCase):
    """lee_una por un nombre, contra servidores de pruebas en 127.0.0.1."""

    def sitios(self, **kwargs):
        return Sitios(self, {'': pagina('Por defecto'), 'intranet.example.org': pagina('Intranet'),
                             'wiki.example.org': pagina('Wiki')},
                      certs={'': ('web1.example.org', ('web1.example.org', 'intranet.example.org')),
                             'intranet.example.org': ('intranet.example.org', ()),
                             'wiki.example.org': ('wiki.example.org', ('wiki.example.org',))}, **kwargs)

    def test_cada_nombre_su_web_y_su_certificado(self):
        s = self.sitios()
        with sin_resolver(self):
            a_la_ip = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
            intranet = webs.lee_una('127.0.0.1', s.puerto, https_primero=True, nombre='intranet.example.org')
            wiki = webs.lee_una('127.0.0.1', s.puerto, https_primero=True, nombre='wiki.example.org')
            otro = webs.lee_una('127.0.0.1', s.puerto, https_primero=True, nombre='otro.example.org')
        self.assertEqual(s.sni, [None, 'intranet.example.org', 'wiki.example.org', 'otro.example.org'])
        self.assertEqual(s.hosts(), [f'127.0.0.1:{s.puerto}', f'intranet.example.org:{s.puerto}',
                                     f'wiki.example.org:{s.puerto}', f'otro.example.org:{s.puerto}'])
        self.assertEqual((a_la_ip.titulo, a_la_ip.url, a_la_ip.huella),
                         ('Por defecto', f'https://127.0.0.1:{s.puerto}/', huella(s.der[''])))
        # los nombres de su certificado, tal cual, para pedirla después por ellos
        self.assertEqual(a_la_ip.nombres_certificado, ('web1.example.org', 'web1.example.org', 'intranet.example.org'))
        self.assertEqual(a_la_ip.en_su_puerto, 'https')
        self.assertEqual((intranet.titulo, intranet.url, intranet.huella, intranet.error),
                         ('Intranet', f'https://intranet.example.org:{s.puerto}/',
                          huella(s.der['intranet.example.org']), ''))
        self.assertEqual((wiki.titulo, wiki.huella), ('Wiki', huella(s.der['wiki.example.org'])))
        # uno que no conoce: lo de por defecto
        self.assertEqual((otro.titulo, otro.huella), ('Por defecto', huella(s.der[''])))
        # y la sonda del certificado, con su nombre
        with sin_resolver(self):
            self.assertEqual(sondas.certificado('127.0.0.1', s.puerto, nombre='wiki.example.org', espera=5),
                             s.der['wiki.example.org'])

    def test_por_http_cada_nombre_su_web(self):
        s = Sitios(self, {'': pagina('Por defecto'), 'intranet.example.org': pagina('Intranet')})
        with sin_resolver(self):
            lectura = webs.lee_una('127.0.0.1', s.puerto, nombre='intranet.example.org')
        self.assertEqual((lectura.esquema, lectura.codigo, lectura.titulo, lectura.url, lectura.huella),
                         ('http', 200, 'Intranet', f'http://intranet.example.org:{s.puerto}/', ''))
        peticion = s.servidor.peticiones[0]
        # lo mismo que a la IP, con el nombre en Host: ni cookies ni credenciales ni nada más
        self.assertEqual(cabeceras_de(peticion), {
            'host': f'intranet.example.org:{s.puerto}', 'user-agent': webs.AGENTE,
            'accept': 'text/html,application/xhtml+xml,*/*;q=0.8', 'accept-encoding': 'identity',
            'connection': 'close'})
        self.assertEqual(s.servidor.conexiones, 1)

    def test_redirecciones_al_mismo_nombre_se_siguen_y_a_otro_no(self):
        s = Sitios(self, {
            '': pagina('Por defecto'),
            'intranet.example.org': {
                '/': lambda p: redirige(f'http://Intranet.Example.org:{p}/entrar?sesion=1'),
                '/entrar?sesion=1': redirige('/panel'),
                '/panel': pagina('Panel de la intranet')},
        })
        with sin_resolver(self), mock.patch('socket.create_connection',
                                            wraps=socket.create_connection) as conecta:
            lectura = webs.lee_una('127.0.0.1', s.puerto, nombre='intranet.example.org')
        self.assertEqual((lectura.codigo, lectura.titulo, lectura.url, lectura.redirige_a),
                         (200, 'Panel de la intranet', f'http://intranet.example.org:{s.puerto}/panel', ''))
        self.assertEqual(s.hosts(), [f'intranet.example.org:{s.puerto}'] * 3)
        self.assertEqual({c.args[0] for c in conecta.call_args_list}, {('127.0.0.1', s.puerto)})    # a la IP
        # a otro nombre (aunque sea de la misma IP): se apunta y no se sigue
        otro = Sitios(self, {'': lambda p: redirige(f'http://wiki.example.org:{p}/')})
        lectura = webs.lee_una('127.0.0.1', otro.puerto, nombre='intranet.example.org')
        self.assertEqual((lectura.codigo, lectura.redirige_a), (302, f'http://wiki.example.org:{otro.puerto}/'))
        self.assertEqual(otro.servidor.conexiones, 1)
        # al mismo nombre en otro puerto que no se ha visto abierto como web: se apunta, con el nombre
        cerrado = Sitios(self, {'': redirige('http://intranet.example.org:9100/')})
        lectura = webs.lee_una('127.0.0.1', cerrado.puerto, nombre='intranet.example.org')
        self.assertEqual((lectura.redirige_a, cerrado.servidor.conexiones), ('http://intranet.example.org:9100/', 1))
        # en bucle, también con el nombre
        bucle = Sitios(self, {'': lambda p: redirige(f'http://intranet.example.org:{p}/')})
        lectura = webs.lee_una('127.0.0.1', bucle.puerto, nombre='intranet.example.org')
        self.assertEqual((lectura.error, bucle.servidor.conexiones), ('Redirige en bucle.', 1))

    def test_un_nombre_que_no_vale_no_se_pide(self):
        s = Sitios(self, {'': pagina('Por defecto')})
        for nombre_ in ('Intranet.example.org', 'intranet.example.org.', 'a\u202eb.example.org', '192.0.2.10',
                        'x' * 300, 'intranet.example.org\r\nX-Inyectada: 1', 'localhost'):
            with self.subTest(repr(nombre_)[:40]):
                lectura = webs.lee_una('127.0.0.1', s.puerto, nombre=nombre_)
                self.assertEqual((lectura.codigo, lectura.error), (None, 'No se ha podido leer (ValueError).'))
        self.assertEqual(s.servidor.conexiones, 0)

    def test_un_certificado_mal_hecho_no_estropea_la_lectura(self):
        """Uno que cryptography no sabe leer entero (dos veces la misma extensión, un nombre x400Address): la web se
        lee igual, con su huella; de sus nombres, lo que se entiende (el CN). Un OpenSSL más estricto no deja servir
        el de la extensión repetida: entonces el servidor enseña uno bueno y la lectura recibe el mal hecho."""
        from .tests_certificados import firma, nombre
        from .tests_nombres import mal_hecho_con_clave
        for cual in ('duplicada', 'x400'):
            with self.subTest(cual), tempfile.TemporaryDirectory() as carpeta, contextlib.ExitStack() as pila:
                der, k = mal_hecho_con_clave(cual)
                pem, key = Path(carpeta, 'c.pem'), Path(carpeta, 'c.key')
                pem.write_text(ssl.DER_cert_to_PEM_cert(der))
                key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()))
                contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                try:
                    contexto.load_cert_chain(pem, key)
                except ssl.SSLError:
                    bueno, _ = firma(nombre('web1.example.org'), k, nombre('CA de pruebas'), k)
                    pem.write_text(ssl.DER_cert_to_PEM_cert(bueno))
                    contexto.load_cert_chain(pem, key)
                    original = ssl.SSLSocket.getpeercert
                    pila.enter_context(mock.patch.object(
                        ssl.SSLSocket, 'getpeercert', autospec=True,
                        side_effect=lambda sock, binary_form=False: der if binary_form else original(sock)))
                s = Servidor(self, {'/': pagina('Hola')}, tls=contexto)
                lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
                self.assertEqual((lectura.codigo, lectura.titulo, lectura.huella, lectura.error),
                                 (200, 'Hola', huella(der), ''))
                self.assertEqual(lectura.nombres_certificado, ('web1.example.org',))

    def test_el_que_sin_nombre_no_saluda(self):
        s = self.sitios(sin_nombre_no_saluda=True)
        a_la_ip = webs.lee_una('127.0.0.1', s.puerto, https_primero=True)
        self.assertEqual((a_la_ip.codigo, a_la_ip.fallo_tls), (None, True))
        self.assertTrue(a_la_ip.error)
        lectura = webs.lee_una('127.0.0.1', s.puerto, https_primero=True, nombre='wiki.example.org')
        self.assertEqual((lectura.codigo, lectura.titulo, lectura.huella),
                         (200, 'Wiki', huella(s.der['wiki.example.org'])))


class DeVerdadEnElEscaneo(TestCase):
    """El escaneo de puertos con un servidor de varias webs de verdad en 127.0.0.1 (el certificado y la web, sin
    simular): una fila por cada web, enlazada con su certificado, y cada certificado una vez."""

    @classmethod
    def setUpTestData(cls):
        Segmento.objects.create(red=red('127.0.0.0/8'), escanear=True)
        cls.web1 = equipo('web1', '02:00:00:00:04:01', '127.0.0.1/8', nombre_dns='web1.example.org')
        # WIKI, desplegada en web1: su nombre se pide; TIENDA y PORTAL no son de ninguna máquina: los suyos no se
        # piden, aunque los cubra el comodín del certificado
        wiki = Aplicacion.objects.create(nombre='WIKI', url='https://wiki.example.org/')
        Despliegue.objects.create(aplicacion=wiki, maquina=cls.web1.maquina)
        Aplicacion.objects.create(nombre='TIENDA', url='https://tienda.example.org/')
        Aplicacion.objects.create(nombre='PORTAL', url='https://portal.example.com/')

    def escanea(self, sitios):
        salida = []
        puerto = sitios.puerto
        with mock.patch.object(sondas, 'abiertos', return_value={'127.0.0.1': {puerto}}), \
                mock.patch.object(sondas, 'nombres_dns', return_value={}), \
                mock.patch.object(certificados, 'PUERTOS_TLS', certificados.PUERTOS_TLS | {puerto}), \
                mock.patch.object(webs, 'PUERTOS_WEB', webs.PUERTOS_WEB | {puerto}), \
                mock.patch.object(webs, 'HTTPS_PRIMERO', webs.HTTPS_PRIMERO | {puerto}), \
                mock.patch.object(identificacion, 'lee', return_value=identificacion.Resultado()), \
                sin_resolver(self):
            e = EscaneoPuertos(salida=salida.append).ejecuta(Ajustes.actuales())
        return e, salida

    def test_cada_web_por_su_nombre_con_su_certificado(self):
        s = Sitios(self, {'': pagina('Inicio'), 'intranet.example.org': pagina('Intranet'),
                          'wiki.example.org': pagina('Wiki')},
                   certs={'': ('web1.example.org', ('web1.example.org', 'intranet.example.org', '*.example.org')),
                          'intranet.example.org': ('intranet.example.org', ()),
                          'wiki.example.org': ('wiki.example.org', ())})
        e, salida = self.escanea(s)
        # el certificado y la web: a la IP sin nombre y con los suyos (los del inventario de web1 y los del
        # certificado; el comodín no añade ninguno: ni tienda.example.org ni portal.example.com)
        self.assertEqual(Counter(s.sni), {None: 2, 'web1.example.org': 2, 'intranet.example.org': 2,
                                          'wiki.example.org': 2})
        certs = {c.huella: c for c in Certificado.objects.all()}
        self.assertEqual(set(certs), {huella(s.der[n]) for n in ('', 'intranet.example.org', 'wiki.example.org')})
        for c in certs.values():
            self.assertEqual(list(c.maquinas.all()), [self.web1.maquina])
        # las webs: la de la IP y las que enseñan otra cosa por su nombre (web1.example.org enseña lo de la IP)
        filas = {w.host: w for w in WebEncontrada.objects.select_related('certificado')}
        self.assertEqual(set(filas), {'', 'intranet.example.org', 'wiki.example.org'})
        p = s.puerto
        self.assertEqual({h: (w.titulo, w.url, w.certificado.huella) for h, w in filas.items()}, {
            '': ('Inicio', f'https://127.0.0.1:{p}/', huella(s.der[''])),
            'intranet.example.org': ('Intranet', f'https://intranet.example.org:{p}/',
                                     huella(s.der['intranet.example.org'])),
            'wiki.example.org': ('Wiki', f'https://wiki.example.org:{p}/', huella(s.der['wiki.example.org']))})
        self.assertIn('Webs: 1 puertos web, 1 leídos, 1 responden, 3 nuevas, 3 lecturas por nombre (1 sin nada '
                      'distinto de lo de su IP: no se apuntan)', salida)
        # otra vez, más tarde: lo mismo, sin repetir nada
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=21))
        self.escanea(s)
        self.assertEqual(Certificado.objects.count(), 3)
        self.assertEqual(WebEncontrada.objects.count(), 3)

    def test_el_que_sin_nombre_no_saluda(self):
        s = Sitios(self, {'': pagina('Inicio')}, certs={'': ('web1.example.org', ('web1.example.org',))},
                   sin_nombre_no_saluda=True)
        self.escanea(s)
        filas = {w.host: w for w in WebEncontrada.objects.select_related('certificado')}
        # (y la de WIKI, desplegada en web1: sin nada leído a la IP, no hay con qué compararlas)
        self.assertEqual(set(filas), {'', 'web1.example.org', 'wiki.example.org'})
        self.assertEqual((filas[''].codigo, filas['web1.example.org'].titulo), (None, 'Inicio'))
        self.assertEqual(filas['web1.example.org'].certificado.huella, huella(s.der['']))


class PorSuNombreEnElEscaneo(TestCase):
    """La lectura por nombre en el escaneo de puertos, con lee_una simulada."""

    @classmethod
    def setUpTestData(cls):
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        cls.web1 = equipo('web1', '02:00:00:00:05:01', '10.20.0.31/23', nombre_dns='web1.example.org')
        wiki = Aplicacion.objects.create(nombre='WIKI', url='https://wiki.example.org/')
        Despliegue.objects.create(aplicacion=wiki, maquina=cls.web1.maquina, puerto=443)
        cls.cert_ip = Certificado.objects.create(nombre_comun='web1.example.org', huella='A' * 64,
                                                 caducidad=timezone.localdate() + timedelta(days=200))
        cls.cert_intranet = Certificado.objects.create(nombre_comun='intranet.example.org', huella='B' * 64,
                                                       caducidad=timezone.localdate() + timedelta(days=200))

    ABIERTOS = {'10.20.0.31': {80, 443}}

    @staticmethod
    def https(host, titulo, huella_='A' * 64, nombres_certificado=(), **campos):
        return webs.Lectura(esquema='https', codigo=200, url=f'https://{host}/', titulo=titulo, servidor='Pruebas',
                            tipo='text/html', huella=huella_, nombres_certificado=nombres_certificado,
                            en_su_puerto='https', **campos)

    def lecturas(self):
        return {
            # el 80 manda al 443 de su IP (se sigue)
            ('10.20.0.31', 80): webs.Lectura(esquema='https', codigo=200, url='https://10.20.0.31/', titulo='Inicio',
                                             servidor='Pruebas', tipo='text/html', huella='A' * 64,
                                             en_su_puerto='http'),
            ('10.20.0.31', 443): self.https('10.20.0.31', 'Inicio', nombres_certificado=(
                'web1.example.org', 'intranet.example.org')),
            # por su nombre: el de la IP enseña lo mismo; intranet, otra web con otro certificado; wiki, otra web con
            # el mismo certificado
            ('10.20.0.31', 443, 'web1.example.org'): self.https('web1.example.org', 'Inicio'),
            ('10.20.0.31', 443, 'intranet.example.org'): self.https('intranet.example.org', 'Intranet', 'B' * 64),
            ('10.20.0.31', 443, 'wiki.example.org'): self.https('wiki.example.org', 'Wiki'),
            # del 80 al 443, también por su nombre: es la web del 443
            ('10.20.0.31', 80, 'wiki.example.org'): self.https('wiki.example.org', 'Wiki'),
        }

    def escanea(self, lecturas=None, abiertos=None):
        abiertos = self.ABIERTOS if abiertos is None else abiertos
        lecturas = self.lecturas() if lecturas is None else lecturas
        llamadas, salida = [], []

        def lector(ip, puerto, https_primero=False, puertos_web=frozenset(), nombre=''):
            llamadas.append((ip, puerto, https_primero, nombre))
            clave_ = (ip, puerto, nombre) if nombre else (ip, puerto)
            return lecturas.get(clave_, webs.Lectura(error='Lo que responde no es HTTP.'))
        with mock.patch.object(sondas, 'abiertos', side_effect=lambda o: {ip: set(abiertos.get(ip, ())) for ip in o}), \
                mock.patch.object(sondas, 'nombres_dns', return_value={}), \
                mock.patch.object(sondas, 'certificado', return_value=None), \
                mock.patch.object(identificacion, 'lee', return_value=identificacion.Resultado()), \
                mock.patch.object(webs, 'lee_una', side_effect=lector):
            e = EscaneoPuertos(salida=salida.append).ejecuta(Ajustes.actuales())
        return e, sorted(llamadas), salida

    def web(self, puerto, host=''):
        return WebEncontrada.objects.get(puerto__ip__direccion=inet('10.20.0.31/23'), puerto__puerto=puerto, host=host)

    def test_una_fila_por_cada_nombre_que_ensena_otra_web(self):
        e, llamadas, salida = self.escanea()
        # a la IP, y por sus nombres: el DNS de la IP, el de la aplicación desplegada y, en el 443, los de su
        # certificado; cada uno por el esquema con el que ha respondido su puerto
        self.assertEqual(llamadas, [
            ('10.20.0.31', 80, False, ''), ('10.20.0.31', 80, False, 'web1.example.org'),
            ('10.20.0.31', 80, False, 'wiki.example.org'),
            ('10.20.0.31', 443, True, ''), ('10.20.0.31', 443, True, 'intranet.example.org'),
            ('10.20.0.31', 443, True, 'web1.example.org'), ('10.20.0.31', 443, True, 'wiki.example.org')])
        self.assertEqual(sorted(WebEncontrada.objects.values_list('puerto__puerto', 'host')),
                         [(80, ''), (443, ''), (443, 'intranet.example.org'), (443, 'wiki.example.org')])
        intranet, wiki = self.web(443, 'intranet.example.org'), self.web(443, 'wiki.example.org')
        self.assertEqual((intranet.titulo, intranet.url, intranet.certificado, intranet.primera_vez),
                         ('Intranet', 'https://intranet.example.org/', self.cert_intranet, e.ahora))
        self.assertEqual((wiki.titulo, wiki.certificado), ('Wiki', self.cert_ip))
        self.assertEqual(self.web(443).certificado, self.cert_ip)
        eventos = modelo_eventos(WebEncontrada).objects.filter(pgh_obj_id=intranet.pk).select_related('pgh_context')
        self.assertEqual({(ev.pgh_context.metadata['usuario'], ev.pgh_context.metadata['motivo']) for ev in eventos},
                         {('Escáner', 'Leída en https://intranet.example.org (IP 10.20.0.31)')})
        self.assertIn('Webs: 2 puertos web, 2 leídos, 2 responden, 4 nuevas, 5 lecturas por nombre (3 sin nada '
                      'distinto de lo de su IP: no se apuntan)', salida)
        self.assertEqual({str(w) for w in e.webs.nuevas}, {
            'Inicio', 'Intranet', 'Wiki'})

    def test_sin_nada_propio(self):
        """La de un nombre nuevo no se apunta si enseña lo mismo que la de su IP (también si solo cambia el nombre en
        la URL o en adónde redirige), si ha acabado en otro puerto o si no responde como web."""
        ip = webs.Objetivo('10.20.0.31', 443, None, True)
        de_la_ip = webs.Lectura(esquema='https', codigo=302, url='https://10.20.0.31/', redirige_a='https://10.20.0.31'
                                ':8443/entrar', huella='A' * 64)
        igual = webs.Lectura(esquema='https', codigo=302, url='https://intranet.example.org/',
                             redirige_a='https://intranet.example.org:8443/entrar', huella='A' * 64)
        self.assertTrue(webs.sin_nada_propio(igual, de_la_ip, ip, 'intranet.example.org'))
        for cambia in ({'huella': 'B' * 64}, {'codigo': 200}, {'url': 'https://intranet.example.org/otra'},
                       {'redirige_a': 'https://sso.example.org/'}, {'titulo': 'Otra'}):
            with self.subTest(cambia):
                otra = webs.Lectura(**{**igual.__dict__, **cambia})
                self.assertFalse(webs.sin_nada_propio(otra, de_la_ip, ip, 'intranet.example.org'))
        # en otro puerto (tras una redirección) o sin respuesta: no
        self.assertTrue(webs.sin_nada_propio(webs.Lectura(esquema='https', codigo=200,
                                                          url='https://intranet.example.org:8443/'),
                                             de_la_ip, ip, 'intranet.example.org'))
        self.assertTrue(webs.sin_nada_propio(webs.Lectura(error='No responde en 5 s.'), de_la_ip, ip, 'x.example.org'))
        # sin la de la IP de esta pasada, la que responde en su puerto se apunta
        self.assertFalse(webs.sin_nada_propio(igual, None, ip, 'intranet.example.org'))

    def test_sin_respuesta_a_la_ip_no_se_piden_nombres_salvo_si_no_saluda(self):
        lecturas = {('10.20.0.31', 443): webs.Lectura(error='Rechaza la conexión.')}
        _, llamadas, _ = self.escanea(lecturas, abiertos={'10.20.0.31': {443}})
        self.assertEqual(llamadas, [('10.20.0.31', 443, True, '')])
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=3))
        lecturas = {('10.20.0.31', 443): webs.Lectura(error='El saludo TLS no sale.', fallo_tls=True),
                    ('10.20.0.31', 443, 'web1.example.org'): self.https('web1.example.org', 'Inicio')}
        _, llamadas, _ = self.escanea(lecturas, abiertos={'10.20.0.31': {443}})
        self.assertEqual([ll[3] for ll in llamadas], ['', 'web1.example.org', 'wiki.example.org'])
        self.assertEqual(self.web(443, 'web1.example.org').titulo, 'Inicio')

    def test_las_de_nombre_se_releen_con_su_tiempo(self):
        primera, _, _ = self.escanea()
        _, llamadas, _ = self.escanea()
        self.assertEqual(llamadas, [])          # nada toca
        # solo la de intranet toca: se relee ella sola (sin la de su IP, no se prueban nombres nuevos), aunque su
        # nombre ya no salga en ningún sitio
        WebEncontrada.objects.filter(host='intranet.example.org').update(
            leida=timezone.now() - timedelta(hours=21))
        lecturas = self.lecturas()
        nueva = self.https('intranet.example.org', 'Intranet nueva', 'B' * 64)
        lecturas[('10.20.0.31', 443, 'intranet.example.org')] = nueva
        releida, llamadas, _ = self.escanea(lecturas)
        self.assertEqual(llamadas, [('10.20.0.31', 443, True, 'intranet.example.org')])
        self.assertEqual(self.web(443, 'intranet.example.org').titulo, 'Intranet nueva')
        # si falla, se queda lo de antes, con el error
        WebEncontrada.objects.filter(host='intranet.example.org').update(
            leida=timezone.now() - timedelta(hours=21))
        del lecturas[('10.20.0.31', 443, 'intranet.example.org')]
        e, _, _ = self.escanea(lecturas)
        intranet = self.web(443, 'intranet.example.org')
        self.assertEqual((intranet.titulo, intranet.certificado, intranet.error),
                         ('Intranet nueva', self.cert_intranet, 'Lo que responde no es HTTP.'))
        # la de la IP se ha visto ahora (su puerto está abierto); las de un nombre, solo cuando se leen y enseñan algo
        # suyo: intranet, la vez de antes; wiki, la primera
        self.assertEqual(self.web(443).ultima_vez, e.ahora)
        self.assertEqual(intranet.ultima_vez, releida.ahora)
        self.assertEqual(self.web(443, 'wiki.example.org').ultima_vez, primera.ahora)

    def test_la_de_un_nombre_sin_nada_suyo_deja_de_verse(self):
        """Una que ya tiene su fila y ahora enseña lo mismo que la de la IP (el servidor ya no tiene esa web y enseña
        la de por defecto): se queda lo de antes, con el porqué en su error, y no se ha visto (su puerto sí). Así,
        pasados 30 días sin nada suyo, la limpieza la borra."""
        primera, _, _ = self.escanea()
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=21))
        lecturas = self.lecturas()
        lecturas[('10.20.0.31', 443, 'intranet.example.org')] = self.https('intranet.example.org', 'Inicio')
        e, _, _ = self.escanea(lecturas)
        intranet = self.web(443, 'intranet.example.org')
        self.assertEqual((intranet.titulo, intranet.certificado, intranet.error, intranet.leida, intranet.ultima_vez),
                         ('Intranet', self.cert_intranet, 'Por este nombre enseña lo mismo que la IP.', e.ahora,
                          primera.ahora))
        # wiki sigue enseñando lo suyo, y la de la IP se ve: vistas ahora
        self.assertEqual({w.host for w in WebEncontrada.objects.filter(ultima_vez=e.ahora)}, {'', 'wiki.example.org'})
        # si vuelve a enseñar lo suyo, vuelve a verse
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=21))
        e, _, _ = self.escanea()
        intranet = self.web(443, 'intranet.example.org')
        self.assertEqual((intranet.error, intranet.ultima_vez), ('', e.ahora))

    def test_la_de_un_nombre_se_compara_con_lo_ultimo_de_su_ip(self):
        """La de un nombre se relee con su tiempo, aunque la de su IP no toque en esa pasada: si ahora enseña lo mismo
        que lo último que se leyó de la IP (el servidor ya no tiene esa web y enseña la de por defecto), se queda lo de
        antes, con el porqué en su error, y no se ha visto: no se pisa con la web por defecto. Leída bien, se relee como
        las leídas bien (RELEER, no REINTENTAR), y sin verse la limpieza la acaba borrando."""
        from descubrimiento.limpiezas import apps_encontradas_que_no_se_ven
        primera, _, _ = self.escanea()
        lecturas = self.lecturas()
        lecturas[('10.20.0.31', 443, 'intranet.example.org')] = self.https('intranet.example.org', 'Inicio')
        for _ in range(2):
            # solo la de intranet toca (la de su IP se leyó hace poco)
            WebEncontrada.objects.filter(host='intranet.example.org').update(
                leida=timezone.now() - timedelta(hours=21))
            e, llamadas, _ = self.escanea(lecturas)
            self.assertEqual(llamadas, [('10.20.0.31', 443, True, 'intranet.example.org')])
            intranet = self.web(443, 'intranet.example.org')
            self.assertEqual((intranet.titulo, intranet.certificado, intranet.error, intranet.leida,
                              intranet.ultima_vez),
                             ('Intranet', self.cert_intranet, webs.LO_MISMO_QUE_LA_IP, e.ahora, primera.ahora))
        # a las 3 horas no toca (se leyó bien); la de wiki, cuya lectura falló, sí
        WebEncontrada.objects.filter(host='wiki.example.org').update(error='No responde en 5 s.')
        WebEncontrada.objects.exclude(host='').update(leida=timezone.now() - timedelta(hours=3))
        _, llamadas, _ = self.escanea(lecturas)
        self.assertEqual(llamadas, [('10.20.0.31', 443, True, 'wiki.example.org')])
        # sin verse en 30 días, la limpieza la borra; las que se ven, no
        dentro_de = timezone.now() + timedelta(days=31)
        WebEncontrada.objects.exclude(host='intranet.example.org').update(ultima_vez=dentro_de)
        self.assertEqual(apps_encontradas_que_no_se_ven(dentro_de), 1)
        self.assertFalse(WebEncontrada.objects.filter(host='intranet.example.org').exists())

    def test_con_lo_ultimo_de_su_ip_aunque_ahora_no_responda(self):
        """Si la de la IP no responde en esta pasada, la de un nombre se compara con lo último que se leyó bien de
        ella."""
        self.escanea(abiertos={'10.20.0.31': {443}})
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=21))
        lecturas = self.lecturas()
        lecturas[('10.20.0.31', 443)] = webs.Lectura(error='El saludo TLS no sale.', fallo_tls=True)
        lecturas[('10.20.0.31', 443, 'intranet.example.org')] = self.https('intranet.example.org', 'Inicio')
        lecturas[('10.20.0.31', 443, 'nueva.example.org')] = self.https('nueva.example.org', 'Inicio')
        nueva = Aplicacion.objects.create(nombre='NUEVA', url='https://nueva.example.org/')
        Despliegue.objects.create(aplicacion=nueva, maquina=self.web1.maquina, puerto=443)
        e, llamadas, _ = self.escanea(lecturas, abiertos={'10.20.0.31': {443}})
        self.assertIn(('10.20.0.31', 443, True, 'nueva.example.org'), llamadas)
        self.assertEqual(self.web(443, 'intranet.example.org').error, webs.LO_MISMO_QUE_LA_IP)
        # la nueva enseña lo mismo que la IP: no se apunta
        self.assertFalse(WebEncontrada.objects.filter(host='nueva.example.org').exists())
        self.assertEqual(self.web(443).titulo, 'Inicio')            # la de la IP, con lo de antes y su error

    def test_los_nombres_nuevos_se_turnan(self):
        """Con más nombres de los que caben en un puerto, los de las aplicaciones desplegadas en él van primero (WIKI y
        ZZ, en el 443, aunque las del 8080 vayan antes por orden) y los demás se turnan: en unas pocas lecturas se
        piden todos, también los del certificado. En los certificados, igual."""
        for i in range(10):
            a = Aplicacion.objects.create(nombre=f'A{i}', url=f'http://a{i}.example.org:8080/')
            Despliegue.objects.create(aplicacion=a, maquina=self.web1.maquina, puerto=8080)
        zz = Aplicacion.objects.create(nombre='ZZ', url='https://zz.example.org/')
        Despliegue.objects.create(aplicacion=zz, maquina=self.web1.maquina, puerto=443)
        lecturas = self.lecturas()
        lecturas[('10.20.0.31', 443, 'zz.example.org')] = self.https('zz.example.org', 'ZZ')
        todos = {'web1.example.org', 'wiki.example.org', 'zz.example.org', 'intranet.example.org',
                 *(f'a{i}.example.org' for i in range(10))}
        pedidos = []
        for _ in range(3):
            WebEncontrada.objects.filter(host='').update(leida=timezone.now() - timedelta(hours=21))
            e, llamadas, _ = self.escanea(lecturas, abiertos={'10.20.0.31': {443}})
            pedidos.append({ll[3] for ll in llamadas if ll[3]})
        self.assertTrue({'wiki.example.org', 'zz.example.org'} <= pedidos[0])
        self.assertEqual(len(pedidos[0]), nombres.POR_PUERTO)
        self.assertEqual(pedidos[0] | pedidos[1], todos)
        self.assertEqual({w.host for w in WebEncontrada.objects.all()}, {'', 'wiki.example.org', 'zz.example.org',
                                                                         'intranet.example.org'})
        # cuándo se pidió cada uno, por puerto y paso: los que tienen fila ya no se turnan (se releen siempre)
        from descubrimiento.models import NombresProbados
        probados = NombresProbados.objects.get(puerto=self.web(443).puerto, paso='webs').probados
        self.assertEqual(set(probados), todos - {'wiki.example.org', 'zz.example.org', 'intranet.example.org'})

    def test_el_comodin_no_anade_nombres(self):
        """A un equipo que enseña un comodín no se le mandan más nombres que los suyos: ni los de las aplicaciones de
        ninguna máquina (PORTAL) ni los de otra (TIENDA)."""
        Aplicacion.objects.create(nombre='PORTAL', url='http://portal.example.org/')       # de ninguna máquina
        Aplicacion.objects.create(nombre='OTRA', url='http://a.b.example.org/')
        # la URL que va al nombre de otra máquina del inventario: a esta IP no se le manda
        equipo('tienda', '02:00:00:00:05:02', '10.20.0.32/23', nombre_dns='tienda.example.org')
        Aplicacion.objects.create(nombre='TIENDA', url='https://tienda.example.org/')
        comodines = ('*.example.org', '*.example.com')
        lecturas = {('10.20.0.31', 443): self.https('10.20.0.31', 'Inicio', nombres_certificado=comodines)}
        _, llamadas, _ = self.escanea(lecturas, abiertos={'10.20.0.31': {443}})
        self.assertEqual([ll[3] for ll in llamadas], ['', 'web1.example.org', 'wiki.example.org'])

    def test_los_nombres_que_no_valen_no_se_piden(self):
        hostiles = ('localhost', 'router', '10.20.0.31', '10.20.0.31.', 'a' * 64 + '.example.org',
                    '.'.join(['a' * 63] * 4), 'wiki..example.org', '-x.example.org', 'x_y.example.org', '*.org',
                    'a*.example.org', 'wi\u200bki.example.org', '\u202egro.elpmaxe.ikiw', 'xn--zzzz.example.org',
                    'intranet.example.org\r\nX-Inyectada: 1', 'Intranet.Example.org.')
        lecturas = {('10.20.0.31', 443): self.https('10.20.0.31', 'Inicio', nombres_certificado=hostiles)}
        with self.assertLogs('escaner.webs', 'INFO') as log:
            e, llamadas, _ = self.escanea(lecturas, abiertos={'10.20.0.31': {443}})
        # el último vale (en minúsculas y sin el punto); los demás no se piden
        self.assertEqual([ll[3] for ll in llamadas], ['', 'intranet.example.org', 'web1.example.org',
                                                      'wiki.example.org'])
        self.assertEqual(e.webs.no_valen, len(hostiles) - 1)
        self.assertIn(f'{len(hostiles) - 1} nombres de los certificados no se piden porque no valen', log.output[0])
        self.assertNotIn('\u202e', log.output[0])
        self.assertNotIn('\r', log.output[0])

    def test_los_topes(self):
        muchos = tuple(f'n{i:02d}.example.org' for i in range(20))
        lecturas = {('10.20.0.31', 443): self.https('10.20.0.31', 'Inicio', nombres_certificado=muchos),
                    ('10.20.0.31', 80): self.https('10.20.0.31', 'Inicio', nombres_certificado=muchos)}
        e, llamadas, salida = self.escanea(lecturas)
        por_puerto = {p: [ll[3] for ll in llamadas if ll[1] == p and ll[3]] for p in (80, 443)}
        self.assertEqual(por_puerto[443], sorted(['web1.example.org', 'wiki.example.org', *muchos[:8]]))
        self.assertEqual(e.webs.sin_probar, 2 * 12)
        self.assertIn(f'Webs: 2 puertos web, 2 leídos, 2 responden, 2 nuevas, 20 lecturas por nombre (20 sin nada '
                      f'distinto de lo de su IP: no se apuntan), 24 nombres sin probar (más de '
                      f'{nombres.POR_PUERTO} por puerto, de {nombres.POR_IP_EN_RONDA} por IP o de {nombres.POR_RONDA} '
                      f'por pasada)', salida)
        # y por pasada
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=21))
        with mock.patch.object(nombres, 'POR_RONDA', 3):
            e, llamadas, _ = self.escanea(lecturas)
        self.assertEqual((len([ll for ll in llamadas if ll[3]]), e.webs.sin_probar), (3, 2 * 12 + 17))
        # y por IP, primero las que ya tienen su fila (aquí, una en el 443)
        abierto = self.web(443).puerto
        ahora = timezone.now()
        WebEncontrada.objects.create(puerto=abierto, host='n19.example.org', esquema='https', codigo=200,
                                     url='https://n19.example.org/', primera_vez=ahora, ultima_vez=ahora)
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=21))
        with mock.patch.object(nombres, 'POR_IP_EN_RONDA', 5):
            e, llamadas, _ = self.escanea(lecturas)
        por_nombre = [ll for ll in llamadas if ll[3]]
        self.assertEqual(len(por_nombre), 5)
        self.assertIn(('10.20.0.31', 443, True, 'n19.example.org'), por_nombre)
        self.assertEqual(e.webs.sin_probar, 2 * 12 + 20 - 5)

    def test_un_puerto_con_muchas_filas(self):
        """Un puerto con POR_PUERTO filas por nombre no deja sitio a los nombres nuevos de su certificado; las
        descartadas no lo ocupan, y el que se apunta en el inventario (una aplicación desplegada en esa máquina) se
        prueba siempre."""
        abiertos = {'10.20.0.31': {443}}
        self.escanea(abiertos=abiertos)             # intranet y wiki, por su nombre
        abierto, ahora = self.web(443).puerto, timezone.now()
        for i in range(8):
            WebEncontrada.objects.create(puerto=abierto, host=f'n{i}.example.org', esquema='https', codigo=200,
                                         url=f'https://n{i}.example.org/', estado=EstadoWeb.DESCARTADA,
                                         primera_vez=ahora, ultima_vez=ahora)
        nueva = Aplicacion.objects.create(nombre='NUEVA', url='https://nueva.example.org/')
        Despliegue.objects.create(aplicacion=nueva, maquina=self.web1.maquina, puerto=443)
        lecturas = self.lecturas()
        lecturas[('10.20.0.31', 443)] = self.https('10.20.0.31', 'Inicio', nombres_certificado=(
            'web1.example.org', 'intranet.example.org', 'tienda.example.org'))

        def nuevos():
            """Los nombres que se piden y no tienen fila."""
            tienen = set(WebEncontrada.objects.values_list('host', flat=True))
            WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=21))
            e, llamadas, _ = self.escanea(lecturas, abiertos=abiertos)
            return sorted({ll[3] for ll in llamadas} - tienen), e
        # 10 filas, 8 descartadas: caben los del inventario (web1 y nueva) y el nuevo del certificado (tienda)
        pedidos, e = nuevos()
        self.assertEqual((pedidos, e.webs.sin_probar), (['nueva.example.org', 'tienda.example.org',
                                                          'web1.example.org'], 0))
        # sin descartar: solo los del inventario
        WebEncontrada.objects.filter(estado=EstadoWeb.DESCARTADA).update(estado=EstadoWeb.NUEVA)
        pedidos, e = nuevos()
        self.assertEqual((pedidos, e.webs.sin_probar), (['nueva.example.org', 'web1.example.org'], 1))

    def test_si_no_se_puede_apuntar_lo_dice_con_su_nombre(self):
        from django.db import DatabaseError
        apunta = webs.apunta

        def falla_por_nombre(objetivo, lectura, web, certificado_id, ahora, resultado, nombre='', sin_nada=''):
            if nombre:
                raise DatabaseError('sin permiso')
            return apunta(objetivo, lectura, web, certificado_id, ahora, resultado, nombre, sin_nada)
        with mock.patch.object(webs, 'apunta', side_effect=falla_por_nombre):
            e, _, salida = self.escanea(abiertos={'10.20.0.31': {443}})
        self.assertEqual(sorted(e.webs.errores), [
            ('https://intranet.example.org (IP 10.20.0.31)', 'sin permiso'),
            ('https://wiki.example.org (IP 10.20.0.31)', 'sin permiso')])
        self.assertEqual(WebEncontrada.objects.count(), 1)
