"""
Pruebas de los certificados leídos en los puertos TLS (escaner/certificados.py), después del escaneo de puertos:
- uno nuevo sale con Origen Escáner y sus datos (CN, otros nombres, emisor, fechas, nº de serie, huella), instalado en
  la máquina de la IP y con su apunte en el historial firmado «Escáner»;
- el mismo en dos IPs es uno solo, con las dos máquinas;
- uno escrito a mano sin huella, con el mismo CN, caducidad y nº de serie, recibe la huella y la máquina y sigue A mano;
- la renovación retira el anterior de origen Escáner de esa máquina, y nunca uno escrito a mano;
- un autofirmado no se apunta, solo se cuenta; un puerto sin TLS no da nada;
- se lee el puerto de un despliegue que responde (8080), y no se lee nada de una máquina excluida del descubrimiento;
- con cada nombre del puerto en el saludo TLS (SNI): el de cada nombre se apunta y el mismo, una vez; también con los
  nombres de sus webs encontradas por nombre; los que no valen no se piden; los topes (por puerto, por IP y por pasada);
- uno mal hecho (que cryptography no sabe leer entero) no para el paso: se apunta sin sus otros nombres;
- uno con un nº de serie cero o negativo se lee entero (y sus nombres, lo que dice de qué es la web y su resumen), sin
  el aviso de cryptography (escaner/certificado_der.py);
- uno con caracteres de control en sus nombres (un NUL en el CN), de un servidor TLS de verdad en 127.0.0.1: se apunta
  sin ellos y el de otra IP (127.0.0.2), también; y uno que la base no admite se salta, sin parar el paso;
- los nombres nuevos de un puerto, por turnos (los de lo desplegado en él, primero);
- sondas.certificado, una vez de verdad, contra un servidor TLS en 127.0.0.1 (y contra uno sin TLS).
La CA, sus certificados y el autofirmado se generan aquí con cryptography; la sonda va simulada salvo en la última.
"""
import datetime
import hashlib
import ipaddress
import socket
import ssl
import tempfile
import threading
import warnings
from pathlib import Path
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.utils import CryptographyDeprecationWarning
from cryptography.x509.oid import NameOID
from django.db import DataError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from aplicaciones.models import Aplicacion, Despliegue
from certificados.models import Certificado, OrigenCertificado
from maquinas.models import Maquina
from nucleo.historial import modelo_eventos
from nucleo.models import Ajustes
from nucleo.pruebas import red
from red.models import Segmento

from . import certificado_der, certificados, huellas_web, identificacion, nombres, servicios, sondas, webs
from .puertos import EscaneoPuertos
from .tests import equipo

AHORA = timezone.now()


def clave():
    return ec.generate_private_key(ec.SECP256R1())


def nombre(cn=None, o=None):
    partes = []
    if cn:
        partes.append(x509.NameAttribute(NameOID.COMMON_NAME, cn))
    if o:
        partes.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, o))
    return x509.Name(partes)


def firma(sujeto, clave_sujeto, emisor, clave_emisor, dias=365, desde=-10, serie=None, dns=(), ips=(), ca=False):
    """Un certificado en DER (y el objeto), firmado por `clave_emisor`."""
    b = (x509.CertificateBuilder().subject_name(sujeto).issuer_name(emisor).public_key(clave_sujeto.public_key())
         .serial_number(serie or x509.random_serial_number())
         .not_valid_before(AHORA + datetime.timedelta(days=desde))
         .not_valid_after(AHORA + datetime.timedelta(days=dias)))
    if dns or ips:
        b = b.add_extension(x509.SubjectAlternativeName(
            [*(x509.DNSName(n) for n in dns), *(x509.IPAddress(ipaddress.ip_address(i)) for i in ips)]), critical=False)
    if ca:
        b = b.add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
    cert = b.sign(clave_emisor, hashes.SHA256())
    return cert.public_bytes(serialization.Encoding.DER), cert


class Pki:
    """Una CA de pruebas y lo que firma."""
    def __init__(self):
        self.clave_ca = clave()
        self.sujeto_ca = nombre('CA de pruebas', 'Ejemplo')
        self.ca, _ = firma(self.sujeto_ca, self.clave_ca, self.sujeto_ca, self.clave_ca, dias=3650, ca=True)

    def servidor(self, cn, dias=365, serie=None, dns=(), ips=()):
        k = clave()
        der, cert = firma(nombre(cn), k, self.sujeto_ca, self.clave_ca, dias=dias, serie=serie, dns=dns, ips=ips)
        return der, cert, k


def autofirmado(cn='switch.example.org'):
    k = clave()
    return firma(nombre(cn), k, nombre(cn), k)[0]


def local(momento):
    return timezone.localtime(momento).date()


class ConEscaneo(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.pki = Pki()
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        cls.web1 = equipo('web1', '02:00:00:00:01:01', '10.20.0.11/23', nombre_dns='web1.example.org')
        cls.web2 = equipo('web2', '02:00:00:00:01:02', '10.20.0.12/23')
        cls.excluida = equipo('rayos-x', '02:00:00:00:01:03', '10.20.0.13/23')
        Maquina.objects.filter(nombre='rayos-x').update(excluir_descubrimiento=True)
        cls.m1, cls.m2 = cls.web1.maquina, cls.web2.maquina

    def escanea(self, abiertos, certs):
        """abiertos = {ip: {puertos}}; certs = {(ip, puerto): DER} (el que enseña con cualquier nombre o sin él) o
        {(ip, puerto, nombre): DER} (el de ese nombre). Devuelve (escaneo, llamadas a la sonda, salida)."""
        llamadas, salida = [], []

        def sonda(ip, puerto, nombre=None, espera=5):
            llamadas.append((ip, puerto, nombre))
            return certs.get((ip, puerto, nombre), certs.get((ip, puerto)))
        with mock.patch.object(sondas, 'abiertos', side_effect=lambda o: {ip: set(abiertos.get(ip, ())) for ip in o}), \
                mock.patch.object(sondas, 'nombres_dns', return_value={}), \
                mock.patch.object(sondas, 'certificado', side_effect=sonda), \
                mock.patch.object(identificacion, 'lee', return_value=identificacion.Resultado()), \
                mock.patch.object(webs, 'lee', return_value=webs.Resultado()):       # sin leer las webs
            e = EscaneoPuertos(salida=salida.append).ejecuta(Ajustes.actuales())
        return e, sorted(llamadas, key=lambda ll: (ll[0], ll[1], ll[2] or '')), salida


class Lectura(ConEscaneo):
    def test_uno_nuevo_sale_con_origen_escaner_y_sus_datos(self):
        der, cert, _ = self.pki.servidor('Intranet.example.org', serie=0x0A1B2C3D,
                                          dns=('intranet.example.org', 'www.example.org'), ips=('10.20.0.11',))
        e, llamadas, salida = self.escanea({'10.20.0.11': {22, 443}}, {('10.20.0.11', 443): der})
        # a la IP sin nombre y después con los suyos: el de la IP (del inventario) y los del certificado; el 22, no
        self.assertEqual(llamadas, [('10.20.0.11', 443, None), ('10.20.0.11', 443, 'intranet.example.org'),
                                    ('10.20.0.11', 443, 'web1.example.org'), ('10.20.0.11', 443, 'www.example.org')])
        c = Certificado.objects.get()
        self.assertEqual((c.nombre_comun, c.otros_nombres, c.emisor), (
            'intranet.example.org', ['www.example.org', '10.20.0.11'], 'CA de pruebas'))
        self.assertEqual((c.inicio, c.caducidad), (local(cert.not_valid_before_utc), local(cert.not_valid_after_utc)))
        self.assertEqual((c.num_serie, c.huella), ('A1B2C3D', hashlib.sha256(der).hexdigest().upper()))
        self.assertEqual((c.origen, c.tipo, c.retirado, c.sustituye_a), (OrigenCertificado.ESCANER, 'servidor',
                                                                         False, None))
        self.assertEqual(list(c.maquinas.all()), [self.m1])
        eventos = modelo_eventos(Certificado).objects.filter(pgh_obj_id=c.pk).select_related('pgh_context')
        self.assertEqual({(ev.pgh_context.metadata['usuario'], ev.pgh_context.metadata['motivo']) for ev in eventos},
                         {('Escáner', 'Leído en https://10.20.0.11:443')})
        # el mismo con los cuatro: uno, apuntado una vez
        self.assertIn('Certificados: 1 puertos TLS, 1 leídos, 1 nuevos, 0 renovados, 0 autofirmados (no se apuntan), '
                      '3 lecturas por nombre', salida)
        self.assertEqual(len(e.certificados.nuevos), 1)
        # la segunda vez, nada cambia
        e, _, _ = self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443): der})
        self.assertEqual((Certificado.objects.count(), e.certificados.nuevos, e.certificados.al_dia), (1, [], []))

    def test_el_mismo_en_dos_ips_es_uno_con_las_dos_maquinas(self):
        der, _, _ = self.pki.servidor('*.example.org')
        e, _, _ = self.escanea({'10.20.0.11': {443}, '10.20.0.12': {8443}},
                               {('10.20.0.11', 443): der, ('10.20.0.12', 8443): der})
        c = Certificado.objects.get()
        self.assertEqual(set(c.maquinas.all()), {self.m1, self.m2})
        self.assertEqual((e.certificados.leidos, len(e.certificados.nuevos)), (1, 1))

    def test_el_escrito_a_mano_recibe_la_huella_y_la_maquina(self):
        der, cert, _ = self.pki.servidor('intranet.example.org', serie=0xBEEF)
        a_mano = Certificado.objects.create(nombre_comun='Intranet.example.org', num_serie='be:ef',
                                            caducidad=local(cert.not_valid_after_utc), emisor='Escrito a mano')
        e, _, _ = self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443): der})
        a_mano.refresh_from_db()
        self.assertEqual(Certificado.objects.count(), 1)
        self.assertEqual((a_mano.huella, a_mano.origen, a_mano.emisor, a_mano.inicio), (
            hashlib.sha256(der).hexdigest().upper(), OrigenCertificado.A_MANO, 'Escrito a mano', None))
        self.assertEqual(list(a_mano.maquinas.all()), [self.m1])
        self.assertEqual((e.certificados.nuevos, e.certificados.al_dia), ([], [a_mano]))

    def test_la_renovacion_retira_el_del_escaner_y_no_el_escrito_a_mano(self):
        viejo, _, _ = self.pki.servidor('intranet.example.org', dias=20)
        self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443): viejo})
        anterior = Certificado.objects.get()
        a_mano = Certificado.objects.create(nombre_comun='intranet.example.org', caducidad=timezone.localdate()
                                            + datetime.timedelta(days=30))
        a_mano.maquinas.add(self.m1)
        nuevo, _, _ = self.pki.servidor('intranet.example.org', dias=400)
        e, _, _ = self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443): nuevo})
        renovado = Certificado.objects.get(huella=hashlib.sha256(nuevo).hexdigest().upper())
        self.assertEqual((renovado.sustituye_a, renovado.origen), (anterior, OrigenCertificado.ESCANER))
        anterior.refresh_from_db()
        a_mano.refresh_from_db()
        self.assertEqual((anterior.retirado, a_mano.retirado), (True, False))
        self.assertEqual(e.certificados.renovados, [renovado])

    def test_la_renovacion_en_otra_maquina_no_retira(self):
        viejo, _, _ = self.pki.servidor('intranet.example.org', dias=20)
        self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443): viejo})
        nuevo, _, _ = self.pki.servidor('intranet.example.org', dias=400)
        self.escanea({'10.20.0.12': {443}}, {('10.20.0.12', 443): nuevo})
        self.assertFalse(Certificado.objects.filter(retirado=True).exists())
        self.assertIsNone(Certificado.objects.get(huella=hashlib.sha256(nuevo).hexdigest().upper()).sustituye_a)

    def test_el_autofirmado_no_se_apunta(self):
        e, _, salida = self.escanea({'10.20.0.11': {443}, '10.20.0.12': {443}},
                                    {('10.20.0.11', 443): autofirmado(), ('10.20.0.12', 443): autofirmado('otro')})
        self.assertFalse(Certificado.objects.exists())
        self.assertEqual((e.certificados.leidos, e.certificados.autofirmados), (2, 2))
        self.assertIn('2 autofirmados (no se apuntan)', salida[-1])

    def test_un_puerto_sin_tls_no_da_nada(self):
        e, llamadas, _ = self.escanea({'10.20.0.11': {443}}, {})
        # también con su nombre: hay servidores que sin nombre no saludan
        self.assertEqual(llamadas, [('10.20.0.11', 443, None), ('10.20.0.11', 443, 'web1.example.org')])
        self.assertFalse(Certificado.objects.exists())
        self.assertEqual((e.certificados.puertos, e.certificados.leidos), (1, 0))

    def test_el_puerto_de_un_despliegue_que_responde_se_lee(self):
        der, _, _ = self.pki.servidor('tomcat.example.org')
        Despliegue.objects.create(aplicacion=Aplicacion.objects.create(nombre='GESTION'), maquina=self.m1, puerto=8080)
        _, llamadas, _ = self.escanea({'10.20.0.11': {8080}, '10.20.0.12': {8080}},
                                      {('10.20.0.11', 8080): der, ('10.20.0.12', 8080): der})
        self.assertEqual(llamadas, [('10.20.0.11', 8080, None), ('10.20.0.11', 8080, 'tomcat.example.org'),
                                    ('10.20.0.11', 8080, 'web1.example.org')])     # el 8080 de web2, no
        self.assertEqual(list(Certificado.objects.get().maquinas.all()), [self.m1])

    def test_un_cerrado_o_que_no_se_ve_ahora_no_se_lee(self):
        self.escanea({'10.20.0.11': {443}}, {})
        _, llamadas, _ = self.escanea({'10.20.0.11': {22}}, {})
        self.assertEqual(llamadas, [])

    def test_la_maquina_excluida_no_se_lee(self):
        der, _, _ = self.pki.servidor('rayos-x.example.org')
        _, llamadas, _ = self.escanea({'10.20.0.13': {443}}, {('10.20.0.13', 443): der})
        self.assertEqual(llamadas, [])
        self.assertFalse(Certificado.objects.exists())

    def test_una_ip_sin_maquina_no_da_de_alta(self):
        from red.models import DireccionIP
        from nucleo.pruebas import inet
        DireccionIP.objects.create(direccion=inet('10.20.0.40/23'), estado='revisar')
        der, _, _ = self.pki.servidor('desconocido.example.org')
        e, llamadas, _ = self.escanea({'10.20.0.40': {443}}, {('10.20.0.40', 443): der})
        self.assertEqual(llamadas, [('10.20.0.40', 443, None), ('10.20.0.40', 443, 'desconocido.example.org')])
        self.assertFalse(Certificado.objects.exists())
        self.assertEqual(e.certificados.sin_maquina, 1)

    def test_uno_que_no_se_puede_apuntar_no_para_el_escaneo(self):
        der, cert, _ = self.pki.servidor('intranet.example.org', serie=0xABC)
        # ya hay otro con el mismo CN, caducidad y nº de serie, pero con otra huella: no se puede dar de alta
        Certificado.objects.create(nombre_comun='intranet.example.org', num_serie='ABC', huella='F' * 64,
                                   caducidad=local(cert.not_valid_after_utc))
        e, _, salida = self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443): der})
        self.assertEqual(Certificado.objects.count(), 1)
        self.assertEqual([d for d, _ in e.certificados.errores], ['https://10.20.0.11:443'])
        self.assertTrue(any(s.startswith('  !! https://10.20.0.11:443: ') for s in salida), salida)

    def test_uno_raro_no_para_los_demas(self):
        """Lo que falla con un certificado (uno que no se entiende, un error de la base al apuntarlo) sale con «!!» y
        se sigue con los demás: antes, el primero paraba los de todas las IPs de detrás, escaneo tras escaneo."""
        raro, _, _ = self.pki.servidor('raro.example.org')
        malo, _, _ = self.pki.servidor('malo.example.org')
        bueno, _, _ = self.pki.servidor('intranet.example.org')
        analiza, apunta = certificados.analiza, certificados.apunta

        def analiza_o_falla(der):
            if der == raro:
                raise x509.DuplicateExtension('Duplicate 2.5.29.17 extension found',
                                              x509.oid.ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            return analiza(der)

        def apunta_o_falla(datos, *args):
            if datos.nombre_comun == 'malo.example.org':
                raise DataError('PostgreSQL text fields cannot contain NUL (0x00) bytes')
            return apunta(datos, *args)
        with mock.patch.object(certificados, 'analiza', side_effect=analiza_o_falla), \
                mock.patch.object(certificados, 'apunta', side_effect=apunta_o_falla):
            _, _, salida = self.escanea({'10.20.0.11': {443, 8443}, '10.20.0.12': {443}}, {
                ('10.20.0.11', 443): raro, ('10.20.0.11', 8443): malo, ('10.20.0.12', 443): bueno})
        self.assertEqual(list(Certificado.objects.values_list('nombre_comun', flat=True)), ['intranet.example.org'])
        self.assertIn('  !! https://10.20.0.11:443: no se entiende el certificado: Duplicate 2.5.29.17 extension found',
                      salida)
        self.assertIn('  !! https://10.20.0.11:8443: PostgreSQL text fields cannot contain NUL (0x00) bytes', salida)
        # el raro, una vez: no otra por cada nombre con el que se ha pedido (el del inventario y los suyos)
        self.assertIn('Certificados: 3 puertos TLS, 2 leídos, 1 nuevos, 0 renovados, 0 autofirmados (no se apuntan), '
                      '5 lecturas por nombre, 2 con error', salida)
        self.assertEqual(len([s for s in salida if 'no se entiende el certificado' in s]), 1, salida)

    def test_sin_puertos_tls_no_dice_nada(self):
        e, llamadas, salida = self.escanea({'10.20.0.11': {22}}, {})
        self.assertEqual(llamadas, [])
        self.assertFalse(any(s.startswith('Certificados') for s in salida))


class PorNombre(ConEscaneo):
    """Con cada nombre del puerto en el saludo TLS (SNI): un servidor con varias webs enseña el certificado de cada una
    solo a quien la pide por su nombre."""

    def test_cada_nombre_su_certificado_y_el_mismo_una_vez(self):
        dns = ('web1.example.org', 'intranet.example.org', 'tienda.example.org')
        de_la_ip, _, _ = self.pki.servidor('web1.example.org', dns=dns)
        intranet, _, _ = self.pki.servidor('intranet.example.org')
        certs = {('10.20.0.11', 443): de_la_ip, ('10.20.0.11', 443, 'intranet.example.org'): intranet}
        e, llamadas, salida = self.escanea({'10.20.0.11': {443}}, certs)
        self.assertEqual([n for _, _, n in llamadas], [None, 'intranet.example.org', 'tienda.example.org',
                                                       'web1.example.org'])
        certs = {c.nombre_comun: c for c in Certificado.objects.all()}
        self.assertEqual(set(certs), {'web1.example.org', 'intranet.example.org'})      # el de la IP, una vez
        for c in certs.values():
            self.assertEqual(list(c.maquinas.all()), [self.m1])
        eventos = modelo_eventos(Certificado).objects.filter(pgh_obj_id=certs['intranet.example.org'].pk)
        self.assertEqual({ev.pgh_context.metadata['motivo'] for ev in eventos.select_related('pgh_context')},
                         {'Leído en https://10.20.0.11:443 (intranet.example.org)'})
        self.assertEqual((e.certificados.leidos, len(e.certificados.nuevos), e.certificados.por_nombre), (2, 2, 3))
        self.assertIn('Certificados: 1 puertos TLS, 2 leídos, 2 nuevos, 0 renovados, 0 autofirmados (no se apuntan), '
                      '3 lecturas por nombre', salida)
        # la segunda vez, nada nuevo
        e, _, _ = self.escanea({'10.20.0.11': {443}}, certs)
        self.assertEqual((Certificado.objects.count(), e.certificados.nuevos), (2, []))

    def test_los_de_sus_webs_encontradas_por_nombre(self):
        """Los nombres de las webs ya encontradas por su nombre en ese puerto también: cada una, con su certificado
        (aunque el nombre ya no salga en el inventario ni en el certificado de la IP)."""
        from descubrimiento.models import WebEncontrada
        from red.models import PuertoAbierto
        abierto = PuertoAbierto.objects.create(ip=self.web1, puerto=443, servicio='https')
        WebEncontrada.objects.create(puerto=abierto, host='tienda.example.org', primera_vez=AHORA, ultima_vez=AHORA)
        tienda, _, _ = self.pki.servidor('tienda.example.org')
        _, llamadas, _ = self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443, 'tienda.example.org'): tienda})
        self.assertEqual([n for _, _, n in llamadas], [None, 'tienda.example.org', 'web1.example.org'])
        self.assertEqual(Certificado.objects.get().nombre_comun, 'tienda.example.org')

    def test_los_nombres_que_no_valen_no_se_piden(self):
        hostiles = ('localhost', 'router', '10.20.0.11', 'a' * 64 + '.example.org', '-x.example.org',
                    'x_y.example.org', '*.org', 'a*.example.org', 'xn--zzzz.example.org', 'app.localhost')
        der, _, _ = self.pki.servidor('Intranet.Example.org.', dns=hostiles)
        with self.assertLogs('escaner.certificados', 'INFO') as log:
            e, llamadas, _ = self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443): der})
        self.assertEqual([n for _, _, n in llamadas], [None, 'intranet.example.org', 'web1.example.org'])
        self.assertEqual(e.certificados.no_valen, len(hostiles))
        self.assertIn(f'{len(hostiles)} nombres de los certificados no se piden porque no valen', log.output[0])

    def test_los_nombres_nuevos_se_turnan(self):
        """Con más nombres de los que caben en un puerto: primero los de las aplicaciones desplegadas en él (WIKI y ZZ
        en el 443, aunque las del 8080 vayan antes por orden), y los demás por turnos: en unas pocas pasadas se piden
        todos en el 443."""
        for i in range(10):
            a = Aplicacion.objects.create(nombre=f'A{i}', url=f'http://a{i}.example.org:8080/')
            Despliegue.objects.create(aplicacion=a, maquina=self.m1, puerto=8080)
        for nombre_ in ('WIKI', 'ZZ'):
            a = Aplicacion.objects.create(nombre=nombre_, url=f'https://{nombre_.lower()}.example.org/')
            Despliegue.objects.create(aplicacion=a, maquina=self.m1, puerto=443)
        der, _, _ = self.pki.servidor('web1.example.org')
        todos = {'web1.example.org', 'wiki.example.org', 'zz.example.org', *(f'a{i}.example.org' for i in range(10))}
        pedidos = []
        for _ in range(2):
            _, llamadas, _ = self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443): der})
            pedidos.append({n for _, _, n in llamadas if n})
        self.assertTrue({'wiki.example.org', 'zz.example.org'} <= pedidos[0])
        self.assertEqual(len(pedidos[0]), nombres.POR_PUERTO)
        self.assertEqual(pedidos[0] | pedidos[1], todos)

    def test_los_topes(self):
        muchos = [f'n{i:02d}.example.org' for i in range(15)]
        der, _, _ = self.pki.servidor('web1.example.org', dns=muchos)
        e, llamadas, salida = self.escanea({'10.20.0.11': {443, 8443}}, {('10.20.0.11', 443): der,
                                                                         ('10.20.0.11', 8443): der})
        self.assertEqual(len([n for _, p, n in llamadas if n and p == 443]), nombres.POR_PUERTO)
        self.assertEqual(e.certificados.sin_probar, 2 * (16 - nombres.POR_PUERTO))
        self.assertIn(f'{2 * (16 - nombres.POR_PUERTO)} nombres sin probar (más de {nombres.POR_PUERTO} por puerto, '
                      f'de {nombres.POR_IP_EN_RONDA} por IP o de {nombres.POR_RONDA} por pasada)', salida[-1])
        with mock.patch.object(nombres, 'POR_RONDA', 4):
            e, llamadas, _ = self.escanea({'10.20.0.11': {443, 8443}}, {('10.20.0.11', 443): der,
                                                                        ('10.20.0.11', 8443): der})
        self.assertEqual(len([n for _, _, n in llamadas if n]), 4)
        self.assertEqual(Certificado.objects.count(), 1)
        # y por IP: los demás puertos de esa IP se quedan sin probar; los de otra IP, no
        otro, _, _ = self.pki.servidor('web2.example.org', dns=['tienda.example.org'])
        with mock.patch.object(nombres, 'POR_IP_EN_RONDA', 12):
            e, llamadas, _ = self.escanea({'10.20.0.11': {443, 8443}, '10.20.0.12': {443}},
                                          {('10.20.0.11', 443): der, ('10.20.0.11', 8443): der,
                                           ('10.20.0.12', 443): otro})
        self.assertEqual(len([n for ip, _, n in llamadas if n and ip == '10.20.0.11']), 12)
        self.assertEqual([n for ip, _, n in llamadas if n and ip == '10.20.0.12'], ['tienda.example.org',
                                                                                    'web2.example.org'])
        self.assertEqual(e.certificados.sin_probar, 2 * (16 - nombres.POR_PUERTO) + 2 * nombres.POR_PUERTO - 12)


class MalHecho(ConEscaneo):
    def test_uno_mal_hecho_no_para_el_paso(self):
        """Uno con dos veces la extensión de los otros nombres (o con un nombre x400Address) en un puerto: se apunta
        sin sus otros nombres, y el de los demás puertos y nombres, como siempre."""
        from .tests_nombres import mal_hecho
        bueno, _, _ = self.pki.servidor('web2.example.org')
        certs = {('10.20.0.11', 443): mal_hecho('duplicada', cn='web1.example.org'),
                 ('10.20.0.11', 8443): mal_hecho('x400', cn='consola.example.org'), ('10.20.0.12', 443): bueno}
        e, llamadas, salida = self.escanea({'10.20.0.11': {443, 8443}, '10.20.0.12': {443}}, certs)
        self.assertEqual({c.nombre_comun: c.otros_nombres for c in Certificado.objects.all()}, {
            'web1.example.org': [], 'consola.example.org': [], 'web2.example.org': []})
        self.assertEqual(e.certificados.errores, [])
        self.assertNotIn('No se pudieron leer los certificados', ' '.join(salida))
        # con su nombre (el del inventario) también se ha pedido
        self.assertIn(('10.20.0.11', 443, 'web1.example.org'), llamadas)


class ConCaracteresDeControl(ConEscaneo):
    """Un certificado lo escribe cualquiera: uno con un NUL (o con otros caracteres de control) en sus nombres no se
    puede guardar tal cual, y uno que la base no admite no para el paso de los certificados de las demás IPs."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Segmento.objects.create(red=red('127.0.0.0/8'), escanear=True)
        cls.local1 = equipo('local1', '02:00:00:00:01:11', '127.0.0.1/8')
        cls.local2 = equipo('local2', '02:00:00:00:01:12', '127.0.0.2/8')

    def servidor(self, der, k, ip):
        """Un servidor TLS de verdad en esa IP (de 127.0.0.0/8) que enseña ese certificado."""
        from .tests_webs import Servidor
        with tempfile.TemporaryDirectory() as carpeta:
            pem, key = Path(carpeta, 'c.pem'), Path(carpeta, 'c.key')
            pem.write_text(ssl.DER_cert_to_PEM_cert(der))
            key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption()))
            contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            contexto.load_cert_chain(pem, key)
        return Servidor(self, {'/': b'HTTP/1.1 204 No Content\r\nContent-Length: 0\r\n\r\n'}, tls=contexto, ip=ip)

    def escanea_de_verdad(self, servidores):
        """El escaneo de puertos con la sonda de verdad contra esos servidores ({ip: Servidor}); las webs, sin leer."""
        salida = []
        abiertos = {ip: {s.puerto} for ip, s in servidores.items()}
        with mock.patch.object(sondas, 'abiertos', side_effect=lambda o: {ip: abiertos.get(ip, set()) for ip in o}), \
                mock.patch.object(sondas, 'nombres_dns', return_value={}), \
                mock.patch.object(certificados, 'PUERTOS_TLS',
                                  certificados.PUERTOS_TLS | {s.puerto for s in servidores.values()}), \
                mock.patch.object(identificacion, 'lee', return_value=identificacion.Resultado()), \
                mock.patch.object(webs, 'lee', return_value=webs.Resultado()):
            e = EscaneoPuertos(salida=salida.append).ejecuta(Ajustes.actuales())
        return e, salida

    def test_un_nul_en_el_cn_no_para_el_paso(self):
        k = clave()
        malo, _ = firma(nombre('web1\x00.example.org'), k, self.pki.sujeto_ca, self.pki.clave_ca,
                        dns=('a\x00b.example.org', 'otro\x1b.example.org'))
        k2 = clave()
        bueno, _ = firma(nombre('local2.example.org'), k2, self.pki.sujeto_ca, self.pki.clave_ca)
        servidores = {'127.0.0.1': self.servidor(malo, k, '127.0.0.1'),
                      '127.0.0.2': self.servidor(bueno, k2, '127.0.0.2')}
        e, salida = self.escanea_de_verdad(servidores)
        self.assertNotIn('No se pudieron leer los certificados', ' '.join(salida))
        self.assertEqual(e.certificados.errores, [])
        # los dos, el malo sin los caracteres de control (y en su máquina), y el bueno de la otra IP
        apuntados = {c.nombre_comun: c for c in Certificado.objects.prefetch_related('maquinas')}
        self.assertEqual(set(apuntados), {'web1.example.org', 'local2.example.org'})
        self.assertEqual(apuntados['web1.example.org'].otros_nombres, ['ab.example.org', 'otro.example.org'])
        self.assertEqual([m.nombre for m in apuntados['web1.example.org'].maquinas.all()], ['local1'])
        self.assertEqual([m.nombre for m in apuntados['local2.example.org'].maquinas.all()], ['local2'])
        self.assertEqual(apuntados['local2.example.org'].huella, hashlib.sha256(bueno).hexdigest().upper())

    def test_uno_que_la_base_no_admite_se_salta(self):
        """Si apuntar uno falla en la base (DataError, o cualquier DatabaseError), se cuenta en los errores de su IP y
        los demás se apuntan: cada uno en lo suyo (un savepoint), sin dejar la conexión a medias."""
        from django.db import DataError
        bueno1, _, _ = self.pki.servidor('web1.example.org')
        bueno2, _, _ = self.pki.servidor('web2.example.org')
        apunta = certificados.apunta

        def falla_en_web1(datos, *args, **kwargs):
            apunta(datos, *args, **kwargs)
            if datos.nombre_comun == 'web1.example.org':
                raise DataError('PostgreSQL text fields cannot contain NUL (0x00) bytes')
        with mock.patch.object(certificados, 'apunta', side_effect=falla_en_web1):
            e, _, salida = self.escanea({'10.20.0.11': {443}, '10.20.0.12': {443}},
                                        {('10.20.0.11', 443): bueno1, ('10.20.0.12', 443): bueno2})
        self.assertNotIn('No se pudieron leer los certificados', ' '.join(salida))
        self.assertEqual(list(Certificado.objects.values_list('nombre_comun', flat=True)), ['web2.example.org'])
        self.assertIn(('https://10.20.0.11:443', 'PostgreSQL text fields cannot contain NUL (0x00) bytes'),
                      e.certificados.errores)
        # el deshecho no se cuenta: ni nuevo ni puesto al día
        self.assertEqual([c.nombre_comun for c in e.certificados.nuevos], ['web2.example.org'])
        self.assertIn('2 leídos, 1 nuevos, 0 renovados', e.certificados.texto())

    def test_uno_puesto_al_dia_y_deshecho_no_se_cuenta(self):
        """El escrito a mano que recibe la huella y la máquina, si después falla su savepoint, no se cuenta como
        puesto al día: se ha deshecho."""
        from django.db import DataError
        der, cert, _ = self.pki.servidor('web1.example.org', serie=0xBEEF)
        a_mano = Certificado.objects.create(nombre_comun='web1.example.org', num_serie='be:ef',
                                            caducidad=local(cert.not_valid_after_utc), emisor='Escrito a mano')
        apunta = certificados.apunta

        def y_falla(datos, *args, **kwargs):
            apunta(datos, *args, **kwargs)
            raise DataError('PostgreSQL text fields cannot contain NUL (0x00) bytes')
        with mock.patch.object(certificados, 'apunta', side_effect=y_falla):
            e, _, _ = self.escanea({'10.20.0.11': {443}}, {('10.20.0.11', 443): der})
        a_mano.refresh_from_db()
        self.assertEqual((a_mano.huella, list(a_mano.maquinas.all())), ('', []))
        self.assertEqual((e.certificados.nuevos, e.certificados.al_dia), ([], []))
        self.assertNotIn('puestos al día', e.certificados.texto())


class Analiza(SimpleTestCase):
    def test_sin_caracteres_de_control(self):
        """Los nombres y el emisor, sin caracteres de control ni invisibles (un NUL no se puede guardar) y recortados;
        uno que se queda en nada no cuenta."""
        k, kca = clave(), clave()
        der, _ = firma(nombre('  web1\x00.example.org\r\n'), k, nombre('CA\x07 de\u200b pruebas'), kca,
                       dns=('a\x00b.example.org', '\x00', 'c\x1b.example.org'))
        datos = certificados.analiza(der)
        self.assertEqual((datos.nombre_comun, datos.otros_nombres, datos.emisor),
                         ('web1.example.org', ['ab.example.org', 'c.example.org'], 'CA de pruebas'))

    def test_uno_mal_hecho(self):
        """Lo que cryptography no sabe leer (sus extensiones, o ni cargarlo) no lanza: sin otros nombres, o None."""
        from .tests_nombres import mal_hecho
        for cual in ('duplicada', 'x400'):
            with self.subTest(cual):
                datos = certificados.analiza(mal_hecho(cual))
                self.assertEqual((datos.nombre_comun, datos.otros_nombres, datos.emisor, datos.autofirmado),
                                 ('web1.example.org', [], 'CA de pruebas', False))
        der = mal_hecho('duplicada').replace(bytes.fromhex('a003020102'), bytes.fromhex('a003020107'), 1)
        self.assertIsNone(certificados.analiza(der))

    def test_sin_cn_el_primer_nombre_dns_y_el_emisor_por_su_organizacion(self):
        k, kca = clave(), clave()
        der, _ = firma(x509.Name([]), k, nombre(o='CA Sin Nombre'), kca, dns=('Portal.example.org', 'otro.example.org'))
        datos = certificados.analiza(der)
        self.assertEqual((datos.nombre_comun, datos.otros_nombres, datos.emisor, datos.autofirmado),
                         ('portal.example.org', ['otro.example.org'], 'CA Sin Nombre', False))

    def test_uno_que_no_caduca_y_nombres_con_caracteres_de_control(self):
        """El 31/12/9999 a las 23:59:59 UTC («no caduca», RFC 5280) ya es del año 10000 en Madrid: no cabe en un
        datetime y la lectura se paraba. Se queda con la fecha de UTC. Un NUL en un nombre no cabe en la base: fuera."""
        k, kca = clave(), clave()
        b = (x509.CertificateBuilder().subject_name(nombre('web\x00.example.org'))
             .issuer_name(nombre('CA\x07 de pruebas')).public_key(k.public_key()).serial_number(5)
             .not_valid_before(datetime.datetime(2020, 1, 1, tzinfo=datetime.UTC))
             .not_valid_after(datetime.datetime(9999, 12, 31, 23, 59, 59, tzinfo=datetime.UTC))
             .add_extension(x509.SubjectAlternativeName([x509.DNSName('otro\x00.example.org')]), critical=False))
        der = b.sign(kca, hashes.SHA256()).public_bytes(serialization.Encoding.DER)
        datos = certificados.analiza(der)
        self.assertEqual((datos.nombre_comun, datos.otros_nombres, datos.emisor, datos.caducidad),
                         ('web.example.org', ['otro.example.org'], 'CA de pruebas', datetime.date(9999, 12, 31)))

    def test_sin_ningun_nombre_o_que_no_es_un_certificado(self):
        k = clave()
        der, _ = firma(x509.Name([]), k, nombre(o='X'), k)
        self.assertIsNone(certificados.analiza(der))
        self.assertIsNone(certificados.analiza(b'no es un certificado'))


def con_serie(der, suyo, otro):
    """El mismo certificado (en DER) con otro nº de serie: `otro`, los bytes del entero, del mismo largo que `suyo`
    (como un equipo que lo lleva cero o negativo). Su firma ya no casa: nadie la comprueba."""
    antes = bytes.fromhex('a003020102') + bytes([0x02, len(suyo)]) + suyo        # la versión (v3) y el nº de serie
    assert der.count(antes) == 1 and len(otro) == len(suyo)
    return der.replace(antes, antes[:-len(suyo)] + otro)


class NumeroDeSerieQueNoEsPositivo(SimpleTestCase):
    """Un certificado con un nº de serie cero o negativo (lo prohíbe el RFC 5280, pero se ve en la red): cryptography
    avisa al cargarlo (CryptographyDeprecationWarning) y dice que dejará de cargarlo. Se lee entero sin ese aviso, aquí
    convertido en error, como cuando deje de cargarlo (escaner/certificado_der.py): sus nombres, su emisor, su sujeto,
    su nº de serie de verdad y la huella del que ha llegado."""

    def setUp(self):
        k, kca = clave(), clave()
        self.der, _ = firma(nombre('web.example.org', 'Ejemplo'), k, nombre('CA de pruebas'), kca, serie=0x7A,
                            dns=('web.example.org', 'otra.example.org'))
        self.largo, _ = firma(nombre('web.example.org', 'Ejemplo'), k, nombre('CA de pruebas'), kca, serie=0x7A7B,
                              dns=('web.example.org', 'otra.example.org'))

    def casos(self):
        return ((con_serie(self.der, b'\x7a', b'\x00'), 0, '00'), (con_serie(self.der, b'\x7a', b'\xff'), -1, 'FF'),
                (con_serie(self.largo, b'\x7a\x7b', b'\xff\x10'), -240, 'FF10'))

    def test_cargado_tal_cual_cryptography_se_queja(self):
        """Lo que se arregla: avisa (o, en una versión de cryptography que ya no lo carga, falla)."""
        for der, _, texto in self.casos():
            with self.subTest(texto), warnings.catch_warnings():
                warnings.simplefilter('error')
                with self.assertRaises((CryptographyDeprecationWarning, ValueError)):
                    x509.load_der_x509_certificate(der)

    def test_se_lee_sin_avisos(self):
        for der, n, texto in self.casos():
            with self.subTest(texto), warnings.catch_warnings():
                warnings.simplefilter('error')
                self.assertEqual((certificado_der.serie(der), certificado_der.serie_hex(der)), (n, texto))
                datos = certificados.analiza(der)
                self.assertEqual((datos.nombre_comun, datos.otros_nombres, datos.emisor, datos.num_serie,
                                  datos.huella, datos.autofirmado),
                                 ('web.example.org', ['otra.example.org'], 'CA de pruebas', texto,
                                  hashlib.sha256(der).hexdigest().upper(), False))
                self.assertEqual(nombres.del_certificado(der), ['web.example.org', 'web.example.org',
                                                                'otra.example.org'])
                self.assertEqual(huellas_web.del_certificado(der), ('O=Ejemplo,CN=web.example.org', 'CN=CA de pruebas'))
                self.assertRegex(servicios.resumen_certificado(der),
                                 r'^Certificado de web\.example\.org \(lo emite CA de pruebas\), caduca el ')

    def test_uno_positivo_como_siempre(self):
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            self.assertEqual(certificado_der.carga(self.der).serial_number, 0x7A)
            self.assertEqual((certificado_der.serie(self.largo), certificados.analiza(self.largo).num_serie),
                             (0x7A7B, '7A7B'))

    def test_lo_que_no_es_un_certificado(self):
        for malo in (b'', b'no es un certificado', b'\x30\x82\xff', b'\x30\x03\x30\x01\x02', self.der[:20]):
            with self.subTest(malo=malo[:10]):
                self.assertEqual((certificado_der.serie(malo), certificado_der.serie_hex(malo)), (None, ''))
                with self.assertRaises(ValueError):
                    certificado_der.carga(malo)
                self.assertIsNone(certificados.analiza(malo))


class SondaDeVerdad(SimpleTestCase):
    """sondas.certificado contra un servidor TLS en 127.0.0.1 (sin red de fuera)."""
    def servidor(self, contexto=None):
        escucha = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(escucha.close)
        sni = []

        def atiende():
            try:
                conexion, _ = escucha.accept()
            except OSError:
                return
            with conexion:
                if contexto is None:
                    conexion.sendall(b'SSH-2.0-pruebas\r\n')
                    return
                try:
                    with contexto.wrap_socket(conexion, server_side=True) as tls:
                        tls.recv(1)
                except (OSError, ssl.SSLError):
                    pass
        if contexto is not None:
            contexto.sni_callback = lambda s, nombre, c: sni.append(nombre)
        hilo = threading.Thread(target=atiende, daemon=True)
        hilo.start()
        self.addCleanup(hilo.join, 5)
        return escucha.getsockname()[1], sni

    def test_lee_el_certificado_y_manda_el_sni(self):
        pki = Pki()
        der, cert, k = pki.servidor('localhost.example.org', ips=('127.0.0.1',))
        with tempfile.TemporaryDirectory() as carpeta:
            pem, key = Path(carpeta, 'c.pem'), Path(carpeta, 'k.pem')
            pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
            key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption()))
            contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            contexto.load_cert_chain(pem, key)
        puerto, sni = self.servidor(contexto)
        self.assertEqual(sondas.certificado('127.0.0.1', puerto, nombre='web1.example.org', espera=5), der)
        self.assertEqual(sni, ['web1.example.org'])

    def test_sin_tls_o_cerrado_da_none(self):
        puerto, _ = self.servidor()
        self.assertIsNone(sondas.certificado('127.0.0.1', puerto, espera=2))
        libre = socket.create_server(('127.0.0.1', 0))
        cerrado = libre.getsockname()[1]
        libre.close()
        self.assertIsNone(sondas.certificado('127.0.0.1', cerrado, espera=2))
        self.assertIsNone(sondas.certificado('127.0.0.1', 'no es un puerto', espera=1))
