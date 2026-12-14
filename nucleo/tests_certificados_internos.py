"""
Los certificados entre el proxy y la aplicación (nucleo/certificados_internos.py, manage.py certificados_internos) y
el TLS de gunicorn (config/gunicorn.conf.py): la cadena, los nombres y usos de cada certificado, sus vidas, los
permisos que deja, que se puede repetir sin cambiar nada y lo que renueva; y un saludo TLS de verdad contra el contexto
que hace gunicorn con su configuración: solo TLS 1.3 y solo con el certificado del proxy. Lo que solo se ve con Docker
(nginx, compose.yaml, actualizar.sh de verdad) lo comprueba quien cambia esos ficheros, y lo apunta en el commit.
"""
import datetime as dt
import io
import ipaddress
import os
import runpy
import shutil
import socket
import subprocess
import ssl
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID
from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase

from . import certificados_internos as ci

GUNICORN = Path(settings.BASE_DIR) / 'config' / 'gunicorn.conf.py'
FICHEROS = {'ca.crt', 'ca.key', 'web', 'web/web.crt', 'web/web.key', 'web/ca.crt', 'proxy', 'proxy/proxy.crt',
            'proxy/proxy.key', 'proxy/ca.crt'}
ES_ROOT = hasattr(os, 'geteuid') and os.geteuid() == 0


def carga(ruta):
    return x509.load_pem_x509_certificate(Path(ruta).read_bytes())


def extension(certificado, clase):
    return certificado.extensions.get_extension_for_class(clase)


class Base(SimpleTestCase):
    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp()) / 'certs-internos'
        self.addCleanup(shutil.rmtree, self.carpeta.parent, ignore_errors=True)

    def contenido(self):
        return {str(r.relative_to(self.carpeta)): (r.read_bytes() if r.is_file() else None)
                for r in self.carpeta.rglob('*')}


class Generador(Base):
    def test_la_primera_vez_hace_la_autoridad_y_los_dos(self):
        ahora = dt.datetime.now(dt.UTC)
        salida = ci.prepara(self.carpeta)
        self.assertEqual({nombre: nuevo for nombre, (nuevo, _) in salida.items()},
                         {'autoridad': True, 'web': True, 'proxy': True})
        # solo lo suyo: ni temporales a medias ni otros ficheros
        self.assertEqual(set(self.contenido()), FICHEROS)
        ca = carga(self.carpeta / 'ca.crt')
        # la autoridad: P-256, solo firma certificados (no otras autoridades), unos 10 años
        self.assertIsInstance(ca.public_key().curve, ec.SECP256R1)
        self.assertEqual(extension(ca, x509.BasicConstraints).value, x509.BasicConstraints(ca=True, path_length=0))
        self.assertTrue(extension(ca, x509.BasicConstraints).critical)
        uso = extension(ca, x509.KeyUsage).value
        self.assertTrue(uso.key_cert_sign and uso.crl_sign and not uso.digital_signature)
        self.assertEqual((ca.not_valid_after_utc - ahora).days, ci.CA_DIAS - 1)
        self.assertEqual(salida['autoridad'][1], ca.not_valid_after_utc)
        # las dos copias de la autoridad, iguales a la de la carpeta
        for nombre in ('web', 'proxy'):
            self.assertEqual((self.carpeta / nombre / 'ca.crt').read_bytes(), (self.carpeta / 'ca.crt').read_bytes())
        usos = {'web': [ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH],
                'proxy': [ExtendedKeyUsageOID.CLIENT_AUTH]}
        nombres = {'web': [x509.DNSName('web'), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))],
                   'proxy': [x509.DNSName('proxy')]}
        for nombre in ('web', 'proxy'):
            with self.subTest(nombre):
                certificado = carga(self.carpeta / nombre / f'{nombre}.crt')
                certificado.verify_directly_issued_by(ca)
                self.assertIsInstance(certificado.public_key().curve, ec.SECP256R1)
                self.assertEqual(list(extension(certificado, x509.ExtendedKeyUsage).value), usos[nombre])
                self.assertEqual(list(extension(certificado, x509.SubjectAlternativeName).value), nombres[nombre])
                self.assertEqual(extension(certificado, x509.BasicConstraints).value.ca, False)
                uso = extension(certificado, x509.KeyUsage)
                self.assertTrue(uso.critical and uso.value.digital_signature and not uso.value.key_cert_sign)
                # lo que pide la comprobación estricta de Python (VERIFY_X509_STRICT, la de gunicorn): de qué clave
                self.assertEqual(extension(certificado, x509.AuthorityKeyIdentifier).value.key_identifier,
                                 extension(ca, x509.SubjectKeyIdentifier).value.digest)
                self.assertEqual((certificado.not_valid_after_utc - ahora).days, ci.HOJA_DIAS - 1)
                self.assertLess(certificado.not_valid_before_utc, ahora)
                self.assertEqual(salida[nombre][1], certificado.not_valid_after_utc)
                # su clave es la suya
                clave = ci._lee_clave(self.carpeta / nombre / f'{nombre}.key')
                self.assertEqual(clave.public_key(), certificado.public_key())

    def test_los_permisos(self):
        """La clave de la autoridad, solo para root; la de web, solo para su usuario (10001); la del proxy, para el
        grupo de nginx (101), como certs/. Los certificados, para leer. Y cada vez: también si alguien los cambió."""
        ci.prepara(self.carpeta)
        (self.carpeta / 'web' / 'web.key').chmod(0o644)
        (self.carpeta / 'ca.key').chmod(0o644)
        ci.prepara(self.carpeta)
        modos = {'.': 0o700, 'ca.key': 0o600, 'ca.crt': 0o644, 'web': 0o755, 'web/web.key': 0o400,
                 'web/web.crt': 0o644, 'web/ca.crt': 0o644, 'proxy': 0o755, 'proxy/proxy.key': 0o440,
                 'proxy/proxy.crt': 0o644, 'proxy/ca.crt': 0o644}
        for ruta, modo in modos.items():
            with self.subTest(ruta):
                self.assertEqual((self.carpeta / ruta).stat().st_mode & 0o777, modo)
        if ES_ROOT:
            dueños = {ruta: ((self.carpeta / ruta).stat().st_uid, (self.carpeta / ruta).stat().st_gid)
                      for ruta in modos}
            self.assertEqual(dueños.pop('web/web.key'), (ci.USUARIO_WEB, 0))
            self.assertEqual(dueños.pop('proxy/proxy.key'), (0, ci.GRUPO_PROXY))
            self.assertEqual(set(dueños.values()), {(0, 0)})

    @unittest.skipUnless(ES_ROOT, 'solo como root se cambian los dueños')
    def test_como_root_sin_permiso_de_cambiar_dueños_falla(self):
        """En el servidor va como root con CHOWN: si no pudiera, mejor fallar que dejar la clave de web sin leer."""
        sin_chown = PermissionError('sin CHOWN')
        with mock.patch('os.chown', side_effect=sin_chown), mock.patch('os.fchown', side_effect=sin_chown), \
                self.assertRaises(PermissionError):
            ci.prepara(self.carpeta)
        # y no deja temporales
        self.assertFalse([r for r in self.carpeta.rglob('.*')])

    def test_cada_fichero_llega_con_su_dueño_y_sus_permisos(self):
        """Cada fichero sustituye al de antes ya con su dueño y sus permisos: la web y el proxy, en marcha, pueden
        leerlo desde el primer momento. Si se corta entre la clave y el certificado (un disco lleno), la clave nueva la
        sigue leyendo la web (no queda solo para root), y la vez siguiente se rehace la pareja."""
        modos = {'ca.key': (0o600, 0, 0), 'ca.crt': (0o644, 0, 0), 'web.key': (0o400, ci.USUARIO_WEB, 0),
                 'proxy.key': (0o440, 0, ci.GRUPO_PROXY), 'web.crt': (0o644, 0, 0), 'proxy.crt': (0o644, 0, 0)}
        sustituye, vistos = os.replace, []

        def mira(origen, destino):
            estado = os.stat(origen)
            vistos.append((Path(destino).name, (estado.st_mode & 0o777, estado.st_uid, estado.st_gid)))
            return sustituye(origen, destino)

        with mock.patch('os.replace', side_effect=mira):
            ci.prepara(self.carpeta)
        self.assertEqual({nombre for nombre, _ in vistos}, set(modos))
        for nombre, (modo, usuario, grupo) in vistos:
            with self.subTest(nombre):
                self.assertEqual(modo, modos[nombre][0])
                if ES_ROOT:
                    self.assertEqual((usuario, grupo), modos[nombre][1:])
        # cortado entre la clave de web y su certificado
        (self.carpeta / 'web' / 'web.key').unlink()
        escribe = ci._escribe

        def sin_sitio_para_el_certificado(ruta, *args):
            if ruta.name == 'web.crt':
                raise OSError(28, 'No queda espacio en el dispositivo')
            return escribe(ruta, *args)

        with mock.patch.object(ci, '_escribe', side_effect=sin_sitio_para_el_certificado), \
                self.assertRaises(OSError):
            ci.prepara(self.carpeta)
        clave = (self.carpeta / 'web' / 'web.key').stat()
        self.assertEqual(clave.st_mode & 0o777, 0o400)
        if ES_ROOT:
            self.assertEqual((clave.st_uid, clave.st_gid), (ci.USUARIO_WEB, 0))
        salida = ci.prepara(self.carpeta)
        self.assertEqual({n for n, (nuevo, _) in salida.items() if nuevo}, {'web'})
        certificado = carga(self.carpeta / 'web' / 'web.crt')
        self.assertTrue(ci.hoja_vale('web', certificado, ci._lee_clave(self.carpeta / 'web' / 'web.key'),
                                     carga(self.carpeta / 'ca.crt')))

    def test_se_puede_repetir_sin_cambiar_nada(self):
        primera = ci.prepara(self.carpeta)
        antes = self.contenido()
        salida = io.StringIO()
        call_command('certificados_internos', str(self.carpeta), stdout=salida)
        self.assertEqual(self.contenido(), antes)
        fecha = {nombre: f'{caduca:%d/%m/%Y}' for nombre, (_, caduca) in primera.items()}
        self.assertEqual(salida.getvalue().splitlines(), [
            f'   autoridad: se deja, caduca el {fecha["autoridad"]}', f'   web: se deja, caduca el {fecha["web"]}',
            f'   proxy: se deja, caduca el {fecha["proxy"]}'])

    def test_renueva_los_que_caducan_pronto(self):
        """A menos de MARGEN_DIAS de caducar, web y el proxy se hacen de nuevo con la misma autoridad; un día antes,
        no."""
        ci.prepara(self.carpeta)
        antes = self.contenido()
        dentro = dt.datetime.now(dt.UTC) + dt.timedelta(days=ci.HOJA_DIAS - ci.MARGEN_DIAS - 2)
        salida = ci.prepara(self.carpeta, ahora=dentro)
        self.assertEqual({n: nuevo for n, (nuevo, _) in salida.items()},
                         {'autoridad': False, 'web': False, 'proxy': False})
        self.assertEqual(self.contenido(), antes)
        dentro += dt.timedelta(days=2)
        salida = ci.prepara(self.carpeta, ahora=dentro)
        self.assertEqual({n: nuevo for n, (nuevo, _) in salida.items()},
                         {'autoridad': False, 'web': True, 'proxy': True})
        despues = self.contenido()
        self.assertEqual(despues['ca.key'], antes['ca.key'])
        self.assertEqual(despues['ca.crt'], antes['ca.crt'])
        for fichero in ('web/web.key', 'web/web.crt', 'proxy/proxy.key', 'proxy/proxy.crt'):
            self.assertNotEqual(despues[fichero], antes[fichero], fichero)
        ca = carga(self.carpeta / 'ca.crt')
        for nombre in ('web', 'proxy'):
            carga(self.carpeta / nombre / f'{nombre}.crt').verify_directly_issued_by(ca)

    def test_la_autoridad_que_caduca_se_hace_de_nuevo_y_los_dos_con_ella(self):
        """Con menos de HOJA_DIAS de vida, otra autoridad (un certificado nuevo cabe entero en la suya), y los dos
        certificados, que ya no son de ella, también."""
        ci.prepara(self.carpeta)
        antes = self.contenido()
        dentro = dt.datetime.now(dt.UTC) + dt.timedelta(days=ci.CA_DIAS - ci.HOJA_DIAS)
        salida = ci.prepara(self.carpeta, ahora=dentro)
        self.assertEqual({n: nuevo for n, (nuevo, _) in salida.items()},
                         {'autoridad': True, 'web': True, 'proxy': True})
        despues = self.contenido()
        for fichero in FICHEROS - {'web', 'proxy'}:
            self.assertNotEqual(despues[fichero], antes[fichero], fichero)
        ca = carga(self.carpeta / 'ca.crt')
        for nombre in ('web', 'proxy'):
            carga(self.carpeta / nombre / f'{nombre}.crt').verify_directly_issued_by(ca)
            self.assertEqual((self.carpeta / nombre / 'ca.crt').read_bytes(), despues['ca.crt'])

    def test_con_otra_autoridad_o_sin_ella(self):
        """Si la autoridad de la carpeta cambia (o falta, o no se puede leer), web y el proxy se hacen de nuevo con
        ella."""
        for estropea in ('otra', 'sin clave', 'sin certificado', 'ilegible'):
            with self.subTest(estropea):
                ci.prepara(self.carpeta)
                antes = self.contenido()
                if estropea == 'otra':
                    ca, clave = ci.nueva_ca()
                    (self.carpeta / 'ca.crt').write_bytes(ci._pem(ca))
                    (self.carpeta / 'ca.key').write_bytes(ci._pem_clave(clave))
                elif estropea == 'sin clave':
                    (self.carpeta / 'ca.key').unlink()
                elif estropea == 'sin certificado':
                    (self.carpeta / 'ca.crt').unlink()
                else:
                    (self.carpeta / 'ca.crt').write_text('no es un certificado\n')
                salida = ci.prepara(self.carpeta)
                self.assertEqual(salida['web'][0], True)
                self.assertEqual(salida['proxy'][0], True)
                self.assertEqual(salida['autoridad'][0], estropea != 'otra')
                ca = carga(self.carpeta / 'ca.crt')
                for nombre in ('web', 'proxy'):
                    carga(self.carpeta / nombre / f'{nombre}.crt').verify_directly_issued_by(ca)
                    self.assertNotEqual(self.contenido()[f'{nombre}/{nombre}.crt'], antes[f'{nombre}/{nombre}.crt'])
                shutil.rmtree(self.carpeta)

    def test_el_que_no_esta_bien_se_hace_de_nuevo(self):
        """Solo ese: una clave que no es la del certificado (una renovación cortada a medias), un fichero que falta o
        que no se lee, otros nombres o usos (si el código pide otros) o una copia de la autoridad cambiada."""
        otro, _ = ci.nueva_hoja('proxy', *ci.nueva_ca())
        casos = {
            'clave de otro': ('web/web.key', lambda r: r.write_bytes(ci._pem_clave(ec.generate_private_key(
                ec.SECP256R1())))),
            'sin clave': ('proxy/proxy.key', Path.unlink),
            'ilegible': ('web/web.crt', lambda r: r.write_text('roto\n')),
            'de otra autoridad': ('proxy/proxy.crt', lambda r: r.write_bytes(ci._pem(otro))),
            'otros nombres': ('web/web.crt', None),
            'copia cambiada': ('proxy/ca.crt', lambda r: r.write_text('otra cosa\n')),
        }
        for caso, (fichero, estropea) in casos.items():
            with self.subTest(caso):
                ci.prepara(self.carpeta)
                antes = self.contenido()
                ruta = self.carpeta / fichero
                ruta.chmod(0o600)
                if estropea:
                    estropea(ruta)
                else:
                    with mock.patch.dict(ci.HOJAS, web=([x509.DNSName('web')], ci.HOJAS['web'][1])):
                        ci.prepara(self.carpeta)
                nombre = fichero.split('/')[0]
                salida = ci.prepara(self.carpeta)
                self.assertEqual({n for n, (nuevo, _) in salida.items() if nuevo}, {nombre})
                despues = self.contenido()
                otro_nombre = 'proxy' if nombre == 'web' else 'web'
                for igual in ('ca.crt', 'ca.key', f'{otro_nombre}/{otro_nombre}.crt'):
                    self.assertEqual(despues[igual], antes[igual], igual)
                certificado = carga(self.carpeta / nombre / f'{nombre}.crt')
                certificado.verify_directly_issued_by(carga(self.carpeta / 'ca.crt'))
                self.assertTrue(ci.hoja_vale(nombre, certificado, ci._lee_clave(
                    self.carpeta / nombre / f'{nombre}.key'), carga(self.carpeta / 'ca.crt')))
                shutil.rmtree(self.carpeta)

    def test_un_corte_al_escribir_deja_el_de_antes(self):
        ci.prepara(self.carpeta)
        antes = self.contenido()
        with mock.patch('os.replace', side_effect=OSError('disco lleno')), self.assertRaises(OSError):
            ci._escribe(self.carpeta / 'web' / 'web.crt', b'a medias', 0o644)
        self.assertEqual(self.contenido(), antes)


class Saludo:
    """Un saludo TLS de verdad, por un par de sockets, entre el contexto del servidor y el de un cliente: True si el
    cliente llega a leer lo que le manda el servidor después del saludo (en TLS 1.3, el servidor rechaza el
    certificado del cliente después de que el cliente da el saludo por bueno: hay que leer)."""

    def __init__(self, servidor, cliente, nombre='web'):
        self.servidor, self.cliente, self.nombre = servidor, cliente, nombre
        self.version = self.suyo = None

    def __call__(self):
        a, b = socket.socketpair()
        for s in (a, b):
            s.settimeout(10)
        resultado = {}

        def atiende():
            try:
                with self.servidor.wrap_socket(a, server_side=True) as s:
                    resultado['version'] = s.version()
                    s.sendall(b'hola')
            except (ssl.SSLError, OSError) as error:
                resultado['error'] = error
                a.close()

        hilo = threading.Thread(target=atiende)
        hilo.start()
        try:
            with self.cliente.wrap_socket(b, server_hostname=self.nombre) as s:
                self.suyo = s.getpeercert(binary_form=True)
                leido = s.recv(4)
        except (ssl.SSLError, OSError):
            leido = b''
        finally:
            b.close()
            hilo.join(10)
        self.version = resultado.get('version')
        return leido == b'hola'


class Gunicorn(Base):
    def configuracion(self, carpeta):
        """Lo que lee gunicorn de config/gunicorn.conf.py con INVENTARIO_CERTS_INTERNOS (como en la imagen)."""
        with mock.patch.dict(os.environ, {'INVENTARIO_CERTS_INTERNOS': str(carpeta)}):
            return runpy.run_path(str(GUNICORN))

    def gunicorn(self, carpeta):
        """La configuración de gunicorn con esos ajustes."""
        from gunicorn.config import Config
        conf = Config()
        for nombre, valor in self.configuracion(carpeta).items():
            if nombre in conf.settings:
                conf.set(nombre, valor)
        self.assertTrue(conf.is_ssl)
        return conf

    def contexto(self, carpeta):
        """El contexto TLS que hace gunicorn con esa configuración (gunicorn.sock.ssl_context, el de cada conexión)."""
        from gunicorn.sock import ssl_context
        return ssl_context(self.gunicorn(carpeta))

    def cliente(self, certificado=None, clave=None, ca=None, maximo=None):
        contexto = ssl.create_default_context(cafile=str(ca or self.carpeta / 'proxy' / 'ca.crt'))
        if certificado:
            contexto.load_cert_chain(str(certificado), str(clave))
        if maximo:
            contexto.maximum_version = maximo
        return contexto

    def test_sin_la_variable_sin_tls(self):
        """Fuera de la imagen (gunicorn a mano), como antes."""
        with mock.patch.dict(os.environ):
            os.environ.pop('INVENTARIO_CERTS_INTERNOS', None)
            ajustes = runpy.run_path(str(GUNICORN))
        self.assertEqual(ajustes['bind'], '0.0.0.0:8000')
        self.assertFalse({'certfile', 'keyfile', 'ca_certs', 'cert_reqs', 'ssl_context'} & set(ajustes))

    def test_sin_los_ficheros_no_arranca(self):
        """Mejor que atender sin cifrar: con la variable y sin los certificados, gunicorn no llega a arrancar."""
        ci.prepara(self.carpeta)
        for falta in ('web.crt', 'web.key', 'ca.crt'):
            with self.subTest(falta):
                copia = self.carpeta.parent / 'copia'
                shutil.copytree(self.carpeta / 'web', copia)
                (copia / falta).unlink()
                with self.assertRaisesRegex(SystemExit, rf'Faltan los certificados internos \(.*{falta}\)'):
                    self.configuracion(copia)
                shutil.rmtree(copia)
        self.assertEqual(self.configuracion(self.carpeta / 'web')['cert_reqs'], ssl.CERT_REQUIRED)

    def test_solo_tls_13_y_solo_con_el_certificado_del_proxy(self):
        ci.prepara(self.carpeta)
        servidor = self.contexto(self.carpeta / 'web')
        self.assertEqual(servidor.minimum_version, ssl.TLSVersion.TLSv1_3)
        self.assertEqual(servidor.verify_mode, ssl.CERT_REQUIRED)
        proxy = (self.carpeta / 'proxy' / 'proxy.crt', self.carpeta / 'proxy' / 'proxy.key')
        # el proxy (como nginx: comprueba el de web con la autoridad y el nombre web, y enseña el suyo)
        saludo = Saludo(servidor, self.cliente(*proxy))
        self.assertTrue(saludo())
        self.assertEqual(saludo.version, 'TLSv1.3')
        # la comprobación de salud de compose.yaml: desde el propio contenedor, a 127.0.0.1 y con el de web
        salud = self.cliente(self.carpeta / 'web' / 'web.crt', self.carpeta / 'web' / 'web.key',
                             ca=self.carpeta / 'web' / 'ca.crt')
        self.assertTrue(Saludo(servidor, salud, nombre='127.0.0.1')())
        # sin certificado (cualquiera que llegue al puerto 8000: el servidor, otro contenedor), no
        self.assertFalse(Saludo(servidor, self.cliente())())
        # con TLS 1.2, tampoco
        self.assertFalse(Saludo(servidor, self.cliente(*proxy, maximo=ssl.TLSVersion.TLSv1_2))())
        # ni con uno de otra autoridad, aunque se llame proxy
        otra = self.carpeta.parent / 'otra'
        ci.prepara(otra)
        self.assertFalse(Saludo(servidor, self.cliente(otra / 'proxy' / 'proxy.crt', otra / 'proxy' / 'proxy.key'))())
        # y el proxy no se fía de un web de otra autoridad
        self.assertFalse(Saludo(self.contexto(otra / 'web'), self.cliente(*proxy))())
        # ni de un certificado que no es para el nombre web (el del proxy, como servidor)
        self.assertFalse(Saludo(servidor, self.cliente(*proxy), nombre='proxy')())

    def test_un_certificado_renovado_vale_sin_reiniciar(self):
        """gunicorn hace el contexto en cada conexión (lee los ficheros cada vez): lo que renueva actualizar.sh vale
        sin reiniciar web."""
        from gunicorn.sock import ssl_context
        ci.prepara(self.carpeta)
        conf = self.gunicorn(self.carpeta / 'web')
        proxy = self.cliente(self.carpeta / 'proxy' / 'proxy.crt', self.carpeta / 'proxy' / 'proxy.key')
        saludo = Saludo(ssl_context(conf), proxy)
        self.assertTrue(saludo())
        antes = saludo.suyo
        (self.carpeta / 'web' / 'web.key').unlink()
        self.assertEqual(ci.prepara(self.carpeta)['web'][0], True)
        saludo = Saludo(ssl_context(conf), proxy)
        self.assertTrue(saludo())
        self.assertNotEqual(saludo.suyo, antes)
        self.assertEqual(x509.load_der_x509_certificate(saludo.suyo), carga(self.carpeta / 'web' / 'web.crt'))


class QuienArrancaLaPila(SimpleTestCase):
    """Todo lo que arranca web y el proxy hace antes los certificados internos con la misma orden (sin ellos, ni
    gunicorn ni nginx arrancan): actualizar.sh (nucleo/tests_servidor.py, Actualizar), docker/local/arrancar.sh en el
    PC y el examen de ZAP (docker/seguridad/examenes.sh, que lanzan los dos pipelines)."""

    def test_arrancar_en_el_pc(self):
        from .tests_servidor import DOCKER, FALSO
        carpeta = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        local = carpeta / 'inventario-local'
        (local / 'certs').mkdir(parents=True)
        for nombre in ('inventario.crt', 'inventario.key'):
            (local / 'certs' / nombre).write_text('inventado\n')
        (carpeta / 'bin').mkdir()
        for nombre in ('docker', 'chgrp', 'chown'):
            texto = FALSO
            if nombre == 'docker':
                texto = FALSO.replace('case "$(basename "$0") $*" in', 'case "$*" in\n'
                                      '  *certificados_internos*) printf "%s\\n" "$SALIDA_INTERNOS" ;;\nesac\n'
                                      'case "$(basename "$0") $*" in', 1)
            (carpeta / 'bin' / nombre).write_text(texto)
            (carpeta / 'bin' / nombre).chmod(0o755)
        # con docker run, como actualizar.sh: docker compose run crearía el volumen de la base antes de que
        # cambia_postgres.sh lo mire (y en la primera instalación no seguiría)
        internos = ('docker run --rm --network none --read-only --user 0 --cap-drop ALL --cap-add CHOWN --cap-add '
                    'DAC_OVERRIDE --cap-add FOWNER --security-opt no-new-privileges -e '
                    f'INVENTARIO_SECRET_KEY=solo-para-los-certificados -v {local}/certs-internos:/genera inventario:local '
                    'python manage.py certificados_internos /genera')
        # el proxy vuelve a leer los suyos después de arrancar siempre, aunque esta vez no hayan cambiado: up no lo
        # recrea si no cambia, y una vez anterior pudo cortarse entre que se hicieron y se arrancó
        for proxy in ('nuevo', 'se deja'):
            with self.subTest(proxy=proxy):
                registro = carpeta / 'registro'
                registro.unlink(missing_ok=True)
                r = subprocess.run(['bash', str(DOCKER / 'local' / 'arrancar.sh')], capture_output=True, text=True,
                                   cwd=carpeta, env={**os.environ, 'PATH': f'{carpeta / "bin"}:{os.environ["PATH"]}',
                                                     'REGISTRO': str(registro), 'INVENTARIO_LOCAL': str(local),
                                                     'ACTIVOS': '', 'SALIDA_INTERNOS': f'   proxy: {proxy}, caduca'})
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                llamadas = [linea.split(' | ', 1)[1] for linea in registro.read_text().splitlines()]
                construye = max(i for i, c in enumerate(llamadas) if c.startswith('docker build'))
                self.assertEqual(llamadas[construye + 1], internos)
                migra = 'docker compose run --rm --no-deps web python manage.py migrate --noinput'
                self.assertLess(llamadas.index(internos), llamadas.index(migra))
                self.assertFalse([c for c in llamadas[:llamadas.index(internos)] if c.startswith('docker compose')])
                arranque = llamadas.index('docker compose up -d --remove-orphans --wait')
                self.assertEqual(llamadas[arranque + 1], 'docker compose kill -s HUP proxy')
                self.assertEqual(llamadas.count('docker compose kill -s HUP proxy'), 1)
                self.assertNotIn('docker compose restart proxy', llamadas)
                self.assertNotIn('no se ha podido recargar el proxy', r.stdout)
                self.assertEqual((local / 'certs-internos').stat().st_mode & 0o777, 0o700)

    def test_el_examen_de_zap(self):
        """La pila pequeña del examen: los certificados, con la imagen de la aplicación que se examina (como el
        usuario que lo lanza, para poder borrarlos al acabar; sus claves, para todos: son de usar y tirar), y cada
        contenedor con su parte, como en compose.yaml."""
        from .tests_servidor import DOCKER
        examenes = (DOCKER / 'seguridad' / 'examenes.sh').read_text(encoding='utf-8')
        zap = examenes.split('\nzap() {', 1)[1].split('\n}\n', 1)[0]
        orden = ('docker run --rm --user "$USUARIO" --read-only --cap-drop ALL --cap-add CHOWN --cap-add DAC_OVERRIDE '
                 '\\\n      --cap-add FOWNER --security-opt no-new-privileges -e INVENTARIO_SECRET_KEY="$clave$clave" '
                 '\\\n      -v "$certs/internos:/genera" "$app" python manage.py certificados_internos /genera &&')
        self.assertIn(orden, zap)
        self.assertIn('chmod 644 "$certs/internos/web/web.key" "$certs/internos/proxy/proxy.key" &&', zap)
        self.assertIn('-v "$certs/internos/web:/certs-internos:ro" "$app"', zap)
        self.assertIn('-v "$certs/internos/proxy:/etc/nginx/certs-internos:ro" "$proxy"', zap)
        # antes de arrancar web y el proxy, y se borran con lo demás al acabar
        self.assertLess(zap.index('certificados_internos'), zap.index('--name "$red-web"'))
        self.assertIn('rm -rf "$certs"', zap)
