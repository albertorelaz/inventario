"""
Pruebas de la exportación a Nagios (nucleo/nagios): el escapado de los nombres y los textos; las tablas fijas; qué se
exporta de cada cosa (equipos, grupos, puertos, webs, certificados y SNMP) con una red de ejemplo; los padres; y los
ficheros que salen, que lee_cfg() lee como Nagios, pero más estricto. La comprobación con el propio Nagios (nagios -v)
está en tests_nagios_validar.py y la página, en tests_nagios_web.py.

crea_red_de_ejemplo(), lee_cfg() y descomprime() las usan también esas pruebas. Todo es inventado: IPs de
documentación (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24 y 2001:db8::/32), MACs 00:00:5e:00:53:xx y dominios
example.org y example.com. Las claves de SNMP son textos de prueba.
"""
import io
import ipaddress
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock, skipUnless

from django.apps import apps
from django.core.management import call_command
from django.db import connection
from django.conf import settings
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from nucleo.nagios import PERMISOS, eleccion, escapa, escribe, inventario, padres, tablas

CLAVE = 'clave-del-servidor-para-las-pruebas-1'
COMUNIDAD = 'comunidad-de-prueba-1'
USUARIO_V3 = 'usuario-de-prueba-1'
DE_AUTENTICACION = 'secreta-autenticacion-1'
DE_CIFRADO = 'secreta-cifrado-1'


# la fecha de las exportaciones de las pruebas (en un .zip, los segundos van de dos en dos)
CUANDO = timezone.make_aware(datetime(2026, 12, 10, 9, 30, 14))

# un nombre con todo lo que no puede ir tal cual en la configuración de Nagios
RARO = 'servidor-ejemplo ñ; {raro} # $(x) `y` "z" \\ <w>'


def inet(texto):
    return ipaddress.ip_interface(texto)


def crea_red_de_ejemplo():
    """La red de ejemplo de la exportación: dos sedes, un cortafuegos, cuatro switches, servidores, un hipervisor con
    una virtual, una impresora, una cámara, un punto de acceso, PCs, aplicaciones con sus URL, certificados, perfiles
    SNMP y lo que no se exporta. Un dict con lo creado, por su nombre."""
    from aplicaciones.models import Aplicacion, Despliegue
    from certificados.models import Certificado
    from conexiones.models import Enlace, MacVista, PuertoRed
    from descubrimiento.models import PerfilAcceso
    from escaner.models import LecturaSNMP
    from maquinas.models import MAC, CategoriaMaquina, Maquina, SistemaOperativo
    from red.models import VRF, DireccionIP, PuertoAbierto
    from ubicaciones.models import Sede, Ubicacion

    categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
    d = {'linux': SistemaOperativo.objects.create(nombre='Linux de ejemplo', familia='linux'),
         'windows': SistemaOperativo.objects.create(nombre='Windows de ejemplo', familia='windows'),
         'central': Sede.objects.create(nombre='Sede central', codigo='CEN'),
         'norte': Sede.objects.create(nombre='Oficina norte'),
         'gestion': VRF.objects.create(nombre='gestion')}
    d['cpd'] = Ubicacion.objects.create(sede=d['central'], nombre='CPD')

    def maquina(nombre, de=None, ip=None, ip_extra=None, **campos):
        m = Maquina.objects.create(nombre=nombre, categoria=categoria[de] if de else None, **campos)
        if ip:
            m.ip_principal = DireccionIP.objects.create(direccion=inet(ip), maquina=m, **(ip_extra or {}))
            m.save()
        d[nombre] = m
        return m

    def puertos(m, *lista, ip=None, estado='confirmado'):
        for puerto in lista:
            numero, _, protocolo = str(puerto).partition('/')
            PuertoAbierto.objects.create(ip=ip or m.ip_principal, puerto=int(numero), protocolo=protocolo or 'tcp',
                                         estado=estado)

    cpd = {'ubicacion': d['cpd']}
    norte = {'sede': d['norte']}
    maquina('fw-ejemplo', 'Firewall', '192.0.2.1/24', criticidad='alta', **cpd)
    for nombre, ip in (('sw-cpd-1', '192.0.2.2/24'), ('sw-cpd-2', '192.0.2.3/24'), ('sw-cpd-3', '192.0.2.6/24')):
        maquina(nombre, 'Switch', ip, **cpd)
    maquina('sw-planta-1', 'Switch', '192.0.2.4/24', **norte)
    maquina('sw-sin-ip', 'Switch', **norte)
    maquina('srv-nagios', 'Servidor', '192.0.2.5/24', sistema_operativo=d['linux'], **cpd)
    servidor = maquina('servidor-ejemplo', 'Servidor', '192.0.2.10/24',
                       ip_extra={'nombre_dns': 'servidor-ejemplo.lan.example.org'}, sistema_operativo=d['linux'],
                       criticidad='alta', sede=d['central'], ubicacion=d['cpd'])
    maquina('gestion-ejemplo', 'Servidor', '192.0.2.10/24', ip_extra={'vrf': d['gestion']})
    hv = maquina('hv-ejemplo', 'Hipervisor', '192.0.2.20/24', tipo='fisica', **cpd)
    maquina('vm-ejemplo', 'Servidor', '192.0.2.21/24', tipo='virtual', host=hv)
    maquina('impresora-ejemplo', 'Impresora', '192.0.2.30/24', **norte)
    maquina('camara-ejemplo', 'Cámara IP', '192.0.2.70/24', **norte)
    maquina('ap-ejemplo', 'Punto de acceso wifi', '192.0.2.40/24', **norte)
    maquina('pc-ejemplo-01', 'Sobremesa', '192.0.2.100/24', sistema_operativo=d['windows'],
            ip_extra={'estado': 'dhcp', 'nombre_dns': 'pc-ejemplo-01.example.org'}, **norte)
    maquina('PC Ejemplo 01', 'Sobremesa', '192.0.2.102/24')
    maquina('pc-ejemplo-02', 'Sobremesa', '192.0.2.101/24', ip_extra={'estado': 'dhcp'})
    maquina('dns-ejemplo', 'Servidor', '192.0.2.53/24', ip_extra={'nombre_dns': 'dns-ejemplo.example.org'})
    maquina('ldap-ejemplo', 'Servidor', '192.0.2.89/24', ip_extra={'visto_por': 'puertos'})
    maquina(RARO, 'Servidor', '192.0.2.11/24')
    maquina('averiada-ejemplo', None, '192.0.2.50/24', estado='averiada')
    maquina('retirada-ejemplo', None, estado='retirada')
    maquina('excluida-ejemplo', None, '192.0.2.51/24', excluir_descubrimiento=True)
    sin_principal = maquina('sin-principal-ejemplo')
    DireccionIP.objects.create(direccion=inet('192.0.2.60/24'), maquina=sin_principal)
    maquina('sin-ip-ejemplo')

    # los puertos que ha visto el escáner (y dos cerrados, que no cuentan)
    puertos(servidor, 22, 443, 5432, 12345)
    for ip in ('198.51.100.11/24', '2001:db8::10/64'):
        puertos(servidor, 22, ip=DireccionIP.objects.create(direccion=inet(ip), maquina=servidor))
    puertos(servidor, 8080, estado='cerrado')
    puertos(d['impresora-ejemplo'], 9100)
    puertos(d['impresora-ejemplo'], 80, estado='cerrado')
    puertos(d['pc-ejemplo-01'], 3389)
    puertos(d['dns-ejemplo'], '53/tcp', '53/udp', '123/udp', '161/udp', '5353/udp')
    puertos(d['ldap-ejemplo'], 389, 636)

    # los cables y las MACs vistas
    puerto = {(m, n): PuertoRed.objects.create(maquina=d[m], puerto=n) for m, n in (
        ('sw-cpd-1', 'Gi1/0/48'), ('sw-cpd-2', 'Gi1/0/48'), ('sw-cpd-2', 'Gi1/0/5'), ('sw-planta-1', 'Gi1/0/7'),
        ('sw-sin-ip', 'port3'), ('fw-ejemplo', 'port1'))}
    for a, b in (('srv-nagios', 'sw-cpd-1'), ('fw-ejemplo', 'sw-cpd-1'), ('sw-cpd-1', 'sw-cpd-3'),
                 ('sw-cpd-2', 'sw-planta-1'), ('sw-cpd-3', 'sw-planta-1'), ('sw-planta-1', 'sw-sin-ip'),
                 ('sw-planta-1', 'ap-ejemplo'), ('hv-ejemplo', 'sw-cpd-3')):
        Enlace.objects.create(equipo_a=d[a], equipo_b=d[b])
    Enlace.objects.create(equipo_a=d['sw-cpd-1'], puerto_a=puerto['sw-cpd-1', 'Gi1/0/48'], equipo_b=d['sw-cpd-2'],
                          puerto_b=puerto['sw-cpd-2', 'Gi1/0/48'])
    ahora = timezone.now()
    for m, mac, donde, minutos, origen in (
            ('servidor-ejemplo', '00:00:5e:00:53:10', ('sw-cpd-2', 'Gi1/0/5'), 30, 'snmp'),
            ('servidor-ejemplo', None, ('sw-cpd-1', 'Gi1/0/48'), 1, 'snmp'),       # en el uplink: no cuenta
            ('impresora-ejemplo', '00:00:5e:00:53:30', ('sw-planta-1', 'Gi1/0/7'), 5, 'snmp'),
            ('camara-ejemplo', '00:00:5e:00:53:70', ('sw-sin-ip', 'port3'), 5, 'snmp'),
            ('pc-ejemplo-01', '00:00:5e:00:53:a0', ('fw-ejemplo', 'port1'), 5, 'arp')):     # solo la tabla ARP
        if mac:
            MAC.objects.create(direccion=mac, maquina=d[m])
        mac = mac or MAC.objects.filter(maquina=d[m]).values_list('direccion', flat=True).first()
        cuando = ahora - timedelta(minutes=minutos)
        MacVista.objects.create(switch=d[donde[0]], puerto=puerto[donde], mac=mac, primera_vez=cuando,
                                ultima_vez=cuando, origen=origen)

    # las aplicaciones
    for nombre, estado, url in (
            ('Wiki', 'produccion',
             'https://usuario-de-prueba:clave-de-prueba@web-ejemplo.example.org/wiki/?x=1#arriba'),
            ('Intranet', 'produccion', 'http://servidor-ejemplo.lan.example.org:8080/intranet'),
            ('Portal', 'pruebas', 'portal.example.org/'),
            ('Por IP', 'produccion', 'https://203.0.113.10:8443/panel;a!b$c'),
            ('Ficheros', 'produccion', 'ftp://ficheros.example.org/'),
            ('Rara', 'produccion', 'https://web ejemplo/'),
            ('Vieja', 'retirada', 'https://vieja.example.org/'),
            ('Escritorio remoto', 'produccion', '')):
        d[nombre] = Aplicacion.objects.create(nombre=nombre, estado=estado, url=url)
    Despliegue.objects.create(aplicacion=d['Wiki'], maquina=servidor, entorno='produccion', puerto=443)
    Despliegue.objects.create(aplicacion=d['Portal'], maquina=d['vm-ejemplo'], entorno='pruebas', puerto=8443)
    Despliegue.objects.create(aplicacion=d['Escritorio remoto'], maquina=d['pc-ejemplo-01'], entorno='produccion',
                              puerto=3389)

    # los certificados
    caduca = date.today() + timedelta(days=200)
    for nombre, campos, en in (
            ('web-ejemplo.example.org', {}, ()),
            ('portal.example.org', {'renovacion': 'automatica'}, ()),
            ('intranet.example.org', {}, ('servidor-ejemplo',)),
            ('ldaps.example.org', {}, ('ldap-ejemplo',)),
            ('*.lan.example.org', {}, ('servidor-ejemplo',)),
            ('correo.example.org', {}, ()),
            ('*.example.com', {}, ()),
            ('firma.example.org', {'tipo': 'cliente'}, ()),
            ('retirado.example.org', {'retirado': True}, ())):
        d[nombre] = Certificado.objects.create(nombre_comun=nombre, caducidad=caduca, **campos)
        d[nombre].maquinas.set([d[m] for m in en])

    # los perfiles de acceso (con sus claves cifradas) y la última lectura SNMP de un switch, que falló
    with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
        d['proxmox'] = PerfilAcceso.objects.create(nombre='Perfil de ejemplo de API', tipo='proxmox')
        v2c = PerfilAcceso(nombre='Perfil de ejemplo v2c', tipo='snmp_v2c')
        v2c.pon('comunidad', COMUNIDAD)
        v2c.save()
        v3 = PerfilAcceso(nombre='Perfil de ejemplo v3', tipo='snmp_v3', usuario=USUARIO_V3, autenticacion='SHA256',
                          cifrado='AES256')
        v3.pon('clave_autenticacion', DE_AUTENTICACION)
        v3.pon('clave_cifrado', DE_CIFRADO)
        v3.save()
        triple = PerfilAcceso(nombre='Perfil de ejemplo 3DES', tipo='snmp_v3', usuario=USUARIO_V3,
                              autenticacion='SHA', cifrado='3DES')
        triple.pon('clave_autenticacion', DE_AUTENTICACION)
        triple.pon('clave_cifrado', DE_CIFRADO)
        triple.save()
    d.update({'v2c': v2c, 'v3': v3, '3des': triple})
    for nombre, perfil in (('fw-ejemplo', v2c), ('sw-cpd-1', v2c), ('sw-cpd-3', v2c), ('impresora-ejemplo', v2c),
                           ('sw-cpd-2', v3), ('sw-planta-1', triple), ('hv-ejemplo', d['proxmox'])):
        d[nombre].perfil_de_acceso = perfil
        d[nombre].save()
    LecturaSNMP.objects.create(maquina=d['sw-cpd-3'], perfil=v2c, ultima=ahora, error='Sin respuesta de prueba')
    return d


# lo que Nagios no admite en los nombres de los objetos (illegal_object_name_chars de su nagios.cfg de serie); en los
# nombres, tampoco espacios
NO_EN_UN_NOMBRE = "`~!$%^&*|'\"<>?,()="
DIRECTIVA = re.compile(r'    (\S+)\s+(.+)')
# el nombre de cada tipo de objeto y las directivas que nombran a otro objeto (de qué tipo)
NOMBRE_DE = {'host': 'host_name', 'hostgroup': 'hostgroup_name', 'servicegroup': 'servicegroup_name',
             'command': 'command_name', 'timeperiod': 'timeperiod_name', 'contactgroup': 'contactgroup_name'}
REFERENCIAS = {'parents': 'host', 'hostgroups': 'hostgroup', 'hostgroup_members': 'hostgroup',
               'servicegroups': 'servicegroup', 'contact_groups': 'contactgroup', 'check_period': 'timeperiod',
               'notification_period': 'timeperiod'}


def lee_cfg(textos):
    """Lee los .cfg de la exportación ({nombre: texto}) como Nagios, pero más estricto: falla (AssertionError, con el
    fichero y la línea) con una línea de un define que no es «    directiva valor», un «;» sin escapar (Nagios lo
    toma por un comentario), un valor que acaba en «\\» (se junta con la línea siguiente), un nombre sin «inv-» o con
    lo que Nagios no admite, una descripción de servicio con eso mismo, un equipo o un servicio repetido, un objeto
    que no está (en use, host_name, parents, los grupos, check_command, contact_groups y los periodos), una orden con
    más o menos argumentos de los que usa y un ciclo en los padres. Los objetos, {tipo: [{directiva: valor}]}."""
    objetos = defaultdict(list)
    for fichero, texto in textos.items():
        tipo, objeto = None, None
        for n, linea in enumerate(texto.split('\n'), 1):
            donde = f'{fichero}, línea {n}: {linea}'
            if objeto is None:
                if linea and not linea.startswith('#'):
                    m = re.fullmatch(r'define (\w+) \{', linea)
                    assert m, donde
                    tipo, objeto = m.group(1), {}
            elif linea == '}':
                objetos[tipo].append(objeto)
                objeto = None
            else:
                m = DIRECTIVA.fullmatch(linea)
                assert m, donde
                directiva, valor = m.groups()
                assert not re.search(r'(?<!\\);', valor), donde
                assert not valor.endswith('\\'), donde
                assert directiva not in objeto, donde
                objeto[directiva] = valor
        assert objeto is None, f'{fichero}: un define sin cerrar'

    nombres, plantillas = defaultdict(set), defaultdict(set)
    for tipo, lista in objetos.items():
        for o in lista:
            if o.get('register') == '0':
                nombre = o['name']
                assert nombre not in plantillas[tipo], f'{tipo} repetido: {nombre}'
                plantillas[tipo].add(nombre)
            elif tipo == 'service':
                nombre = o['service_description']
                assert not set(nombre) & set(NO_EN_UN_NOMBRE + ';\\'), nombre
                assert (o['host_name'], nombre) not in nombres[tipo], f'servicio repetido: {o["host_name"]}, {nombre}'
                nombres[tipo].add((o['host_name'], nombre))
                continue
            else:
                nombre = o[NOMBRE_DE[tipo]]
                assert nombre not in nombres[tipo], f'{tipo} repetido: {nombre}'
                nombres[tipo].add(nombre)
            assert nombre.startswith(tablas.PREFIJO), nombre
            assert not set(nombre) & set(NO_EN_UN_NOMBRE) and not re.search(r'\s', nombre), nombre

    comandos = {o['command_name']: o['command_line'] for o in objetos['command']}
    for tipo, lista in objetos.items():
        for o in lista:
            donde = f'{tipo} {o.get("name") or o.get(NOMBRE_DE.get(tipo, "host_name"))}'
            assert 'use' not in o or o['use'] in plantillas[tipo], f'{donde}: use {o["use"]}'
            referencias = {**REFERENCIAS, **({'host_name': 'host'} if tipo == 'service' else {})}
            for directiva, de in referencias.items():
                for nombre in o[directiva].split(',') if directiva in o else ():
                    assert nombre in nombres[de], f'{donde}: {directiva} {nombre}'
            if 'check_command' in o:
                partes = re.split(r'(?<!\\)!', o['check_command'])
                assert partes[0] in comandos, f'{donde}: {o["check_command"]}'
                usa = max(map(int, re.findall(r'\$ARG(\d+)\$', comandos[partes[0]])), default=0)
                assert len(partes) - 1 == usa, f'{donde}: {o["check_command"]}'

    # sin ciclos en los padres: se van quitando los equipos cuyos padres ya están quitados; si quedan, hay un ciclo
    quedan = {o['host_name']: set(o['parents'].split(',')) if 'parents' in o else set()
              for o in objetos['host'] if o.get('register') != '0'}
    while True:
        sueltos = [h for h, ps in quedan.items() if not ps & set(quedan)]
        if not sueltos:
            break
        for h in sueltos:
            del quedan[h]
    assert not quedan, f'padres en un ciclo: {sorted(quedan)}'
    return objetos


def descomprime(datos):
    """{nombre del fichero: texto} de un .zip de la exportación (todos van en la carpeta «inventario»)."""
    with zipfile.ZipFile(io.BytesIO(datos)) as z:
        return {i.filename.removeprefix(f'{escribe.CARPETA}/'): z.read(i).decode('utf-8') for i in z.infolist()
                if not i.is_dir()}


def de_tipo(objetos, tipo, nombre):
    """El objeto de ese tipo con ese nombre, de lo que devuelve lee_cfg()."""
    return next(o for o in objetos[tipo] if o.get(NOMBRE_DE[tipo]) == nombre)


def equipo(exportacion, nombre):
    return next(e for e in exportacion.equipos if e.nombre == nombre)


def servicios(exportacion, nombre):
    """{descripción: servicio} de un equipo."""
    return {s.descripcion: s for s in exportacion.servicios if s.equipo == nombre}


def ordenes(exportacion, nombre, tipo=None):
    """{descripción: orden} de los servicios de un equipo (de un tipo: puerto, url, certificado o snmp)."""
    return {s.descripcion: s.orden for s in exportacion.servicios if s.equipo == nombre and tipo in (None, s.tipo)}


class Escapa(SimpleTestCase):
    def test_nombre(self):
        self.assertEqual(escapa.nombre('Cámara IP 1'), 'camara-ip-1')
        self.assertEqual(escapa.nombre('  --Servidor_Ejemplo..ñ!! '), 'servidor_ejemplo.n')
        self.assertEqual(escapa.nombre('sw..planta--1'), 'sw.planta-1')
        self.assertEqual(escapa.nombre('a' * 70), 'a' * 60)
        self.assertEqual(escapa.nombre('x' * 59 + '-y'), 'x' * 59)          # sin el «-» que queda al cortar
        for vacio in ('', None, '¿?', '--..', '_', '$$$', 'Сервер'):
            with self.subTest(vacio):
                self.assertEqual(escapa.nombre(vacio), 'sin-nombre')
                self.assertEqual(escapa.nombre(vacio, vacio=''), '')

    def test_descripcion(self):
        self.assertEqual(escapa.descripcion('SSH 22 en 2001:db8::10'), 'SSH 22 en 2001:db8::10')
        self.assertEqual(escapa.descripcion('HTTPS 8443 /panel;a!b%24c'), 'HTTPS 8443 /panel-a-b-24c')
        self.assertEqual(escapa.descripcion('Certificado  ñandú.example.org'), 'Certificado nandu.example.org')
        sucio = escapa.descripcion('Puerto (raro)? $x `y` "z" \\ <w> ' + 'x' * 100)
        self.assertLessEqual(len(sucio), 80)
        self.assertFalse(set(sucio) & set('`~!$%^&*|\'"<>?,()=;\\'), sucio)
        self.assertEqual(escapa.descripcion('¿?'), 'Servicio')

    def test_texto(self):
        self.assertEqual(escapa.texto('servidor-ejemplo ñ; {raro} # $(x) `y` "z" \\ <w>', 150),
                         'servidor-ejemplo ñ raro x y z w')
        # lo que se lee: letras y cifras de cualquier idioma y unos pocos signos
        self.assertEqual(escapa.texto('Cámara ñandú · CPD / Rack 1, 2ª planta «norte» a@b.example.org +34=x_y-z', 150),
                         'Cámara ñandú · CPD / Rack 1, 2ª planta «norte» a@b.example.org +34=x_y-z')
        self.assertEqual(escapa.texto('a|b&c;d(e)f{g}#h~i*j?k[l]m!n%o^p', 50), 'a b c d e f g h i j k l m n o p')
        # los caracteres de control, los saltos de línea y de párrafo de Unicode, como espacios
        self.assertEqual(escapa.texto('a\x00b c\td\r\ne​f', 50), 'a b c d e f')
        self.assertEqual(escapa.texto('acaba en barra \\', 50), 'acaba en barra')
        self.assertEqual(escapa.texto('abcdef ghij', 7), 'abcdef')
        self.assertEqual(escapa.texto('$`"\'\\<>', 50), '')
        self.assertEqual(escapa.texto(None, 50), '')

    def test_plano(self):
        self.assertEqual(escapa.plano('Sede\n«norte»;  $1'), 'Sede «norte»; $1')
        self.assertEqual(escapa.plano('abcdef ghij', 7), 'abcdef')

    def test_argumento(self):
        # sin comillas en la orden: solo letras sin tildes, cifras, «.», «_», «:» y «-»
        for bueno in ('22', '2001:db8::10', 'servidor-ejemplo.lan.example.org', 'SHA-256'):
            self.assertEqual(escapa.argumento(bueno), bueno)
        self.assertEqual(escapa.argumento(22), '22')
        for malo in ('fe80::1%x&y', 'a;b', 'a|b', 'a&b', 'a$b', 'a!b', '$(x)', '/a', 'ñ', "a'b", 'a b', 'a\nb', ''):
            with self.subTest(malo), self.assertRaises(ValueError):
                escapa.argumento(malo)
        # entre comillas: con «;», «!» y «$» escapados, y sin comillas, «\\», espacios ni saltos
        self.assertEqual(escapa.argumento('/panel;a!b$c&d', entre_comillas=True), '/panel\\;a\\!b$$c&d')
        for malo in ("a'b", 'a"b', 'a\\b', 'a`b', 'a b', 'a\nb', 'a\tb', ''):
            with self.subTest(malo), self.assertRaises(ValueError):
                escapa.argumento(malo, entre_comillas=True)

    def test_macro_y_orden(self):
        self.assertEqual(escapa.orden('inv-ssh', escapa.macro('HOSTADDRESS'), 22), 'inv-ssh!$HOSTADDRESS$!22')
        self.assertEqual(escapa.orden('inv-snmp-v2c', escapa.macro('HOSTADDRESS'), 161, escapa.macro('USER201')),
                         'inv-snmp-v2c!$HOSTADDRESS$!161!$USER201$')
        # un texto que parece una macro no lo es: entre comillas, va escapado; sin ellas, no vale
        self.assertEqual(escapa.orden('inv-web', 'web-ejemplo.example.org', 80, '/$HOSTADDRESS$'),
                         'inv-web!web-ejemplo.example.org!80!/$$HOSTADDRESS$$')
        with self.assertRaises(ValueError):
            escapa.orden('inv-tcp', '$HOSTADDRESS$', 22)
        self.assertEqual(escapa.orden('inv-ping'), 'inv-ping')
        for malo in ('hostaddress', 'HOST ADDRESS', '1A', 'A$', ''):
            with self.subTest(malo), self.assertRaises(ValueError):
                escapa.macro(malo)

    def test_ruta_de_url(self):
        self.assertEqual(escapa.ruta_de_url("/a'b"), '/a%27b')
        self.assertEqual(escapa.ruta_de_url('/a$b'), '/a%24b')
        self.assertEqual(escapa.ruta_de_url('/100%'), '/100%25')
        self.assertEqual(escapa.ruta_de_url('/%41'), '/%41')
        self.assertEqual(escapa.ruta_de_url('/a€'), '/a%E2%82%AC')
        self.assertEqual(escapa.ruta_de_url('/a b"c`d\\e'), '/a%20b%22c%60d%5Ce')
        self.assertEqual(escapa.ruta_de_url('/panel;a!b'), '/panel;a!b')
        self.assertEqual(escapa.ruta_de_url(''), '/')

    def test_url_de_nota(self):
        self.assertEqual(escapa.url_de_nota('https://inventario.example.org/maquinas/1/'),
                         'https://inventario.example.org/maquinas/1/')
        self.assertEqual(escapa.url_de_nota('https://web-ejemplo.example.org/a;b'),
                         'https://web-ejemplo.example.org/a%3Bb')
        # nada que la shell interprete; los corchetes de una IPv6 y los «%» que ya lleva, tal cual
        self.assertEqual(escapa.url_de_nota("https://[2001:db8::10]:8443/a&b(c)!d*e~f%41#g?h"),
                         'https://[2001:db8::10]:8443/a%26b%28c%29%21d%2Ae%7Ef%41%23g%3Fh')
        self.assertEqual(escapa.url_de_nota(''), '')
        for malo in ('https://web-ejemplo.example.org/$HOSTNAME$', "https://web-ejemplo.example.org/'",
                     'https://web-ejemplo.example.org/ a', 'https://web-ejemplo.example.org/\\', 'https://a\n'):
            with self.subTest(malo), self.assertRaises(ValueError):
                escapa.url_de_nota(malo)

    def test_direccion(self):
        for buena in ('192.0.2.10', '2001:db8::10', 'pc-ejemplo-01.example.org'):
            self.assertEqual(escapa.direccion(buena), buena)
        for mala in ('fe80::1%x&y', 'a b', 'a;b', '$(x)', '', None):
            with self.subTest(mala), self.assertRaises(ValueError):
                escapa.direccion(mala)

    def test_linea(self):
        self.assertEqual(escapa.linea('host_name', 'inv-sw-planta-1'), '    host_name' + ' ' * 15 + 'inv-sw-planta-1')
        self.assertEqual(escapa.linea('notification_interval', 60), '    notification_interval   60')
        for malo in ('', 'a\nb', 'a\rb', 'acaba en barra\\'):
            with self.subTest(malo), self.assertRaises(ValueError):
                escapa.linea('notes', malo)


class Tablas(SimpleTestCase):
    def test_todos_los_puertos_del_escaner(self):
        from escaner.puertos import SERVICIOS
        self.assertEqual(set(SERVICIOS) - set(tablas.PUERTOS_TCP), set())

    def test_los_puertos_con_tls(self):
        from escaner.certificados import PUERTOS_TLS, SERVICIOS_TLS
        from escaner.puertos import SERVICIOS
        self.assertLessEqual(PUERTOS_TLS, tablas.PUERTOS_CON_TLS)
        self.assertLessEqual({p for p, s in SERVICIOS.items() if s in SERVICIOS_TLS}, tablas.PUERTOS_CON_TLS)
        self.assertTrue({636, 993, 995, 465, 5986} <= tablas.PUERTOS_CON_TLS)
        self.assertFalse({80, 389, 22} & tablas.PUERTOS_CON_TLS)
        # LDAPS, solo la conexión TLS: check_ldap -S no vale con el certificado de una CA interna
        self.assertEqual((tablas.PUERTOS_TCP[636], tablas.PUERTOS_TCP[3269]), (('LDAPS', 'inv-tcp-tls'),) * 2)

    def test_con_sni(self):
        """Cada orden con TLS de los puertos tiene su variante con el nombre para la conexión TLS (SNI): el mismo
        plugin, con --sni y un argumento más."""
        comandos = dict(tablas.COMANDOS)
        self.assertEqual(set(tablas.CON_SNI), tablas.ORDENES_CON_TLS)
        for orden, con_sni in tablas.CON_SNI.items():
            with self.subTest(orden):
                self.assertEqual(comandos[con_sni].split()[0], comandos[orden].split()[0])
                self.assertIn('--sni', comandos[con_sni])
                self.assertEqual(max(map(int, re.findall(r'\$ARG(\d+)\$', comandos[con_sni]))), 3)

    def test_los_que_suelen_ir_por_udp(self):
        self.assertLessEqual(set(tablas.PUERTOS_UDP) - {53}, tablas.SUELEN_SER_UDP)
        self.assertLessEqual(tablas.UDP_CON_OTRO_SERVICIO, tablas.SUELEN_SER_UDP)
        self.assertFalse({22, 53, 80, 443} & tablas.SUELEN_SER_UDP)

    def test_cada_orden_existe_con_sus_argumentos(self):
        comandos = dict(tablas.COMANDOS)
        self.assertEqual(len(comandos), len(tablas.COMANDOS))
        argumentos = {n: max(map(int, re.findall(r'\$ARG(\d+)\$', linea)), default=0) for n, linea in comandos.items()}
        de_los_puertos = {o for _, o in [*tablas.PUERTOS_TCP.values(), *tablas.PUERTOS_UDP.values()]}
        self.assertLessEqual(de_los_puertos | {'inv-tcp', 'inv-tcp-tls'}, set(comandos))
        # los de los puertos: la IP y el puerto (inv-dns: el servidor y el nombre); inv-ntp, solo la IP
        for orden in de_los_puertos - {'inv-ntp'}:
            self.assertEqual(argumentos[orden], 2, orden)
        self.assertEqual({o: argumentos[o] for o in ('inv-ntp', 'inv-ping', 'inv-vivo-tcp', 'inv-web', 'inv-web-tls',
                                                      'inv-web-tls-ip', 'inv-web-usuario', 'inv-web-tls-usuario',
                                                      'inv-web-tls-ip-usuario', 'inv-certificado', 'inv-certificado-ip',
                                                      'inv-snmp-v2c', 'inv-snmp-v3', 'inv-snmp-v3-auth',
                                                      'inv-snmp-v3-priv')},
                         {'inv-ntp': 1, 'inv-ping': 0, 'inv-vivo-tcp': 0, 'inv-web': 3, 'inv-web-tls': 3,
                          'inv-web-tls-ip': 3, 'inv-web-usuario': 3, 'inv-web-tls-usuario': 3,
                          'inv-web-tls-ip-usuario': 3, 'inv-certificado': 3, 'inv-certificado-ip': 2, 'inv-snmp-v2c': 3,
                          'inv-snmp-v3': 3, 'inv-snmp-v3-auth': 5, 'inv-snmp-v3-priv': 7})
        # solo los plugins de serie (monitoring-plugins)
        de_serie = r'^\$USER1\$/check_(ping|tcp|ssh|ftp|smtp|pop|imap|dns|ldap|ntp_time|http|snmp) '
        for nombre, linea in comandos.items():
            with self.subTest(nombre):
                self.assertRegex(linea, de_serie)
        # las plantillas usan órdenes que están
        for _, directivas in tablas.PLANTILLAS:
            for directiva, valor in directivas:
                if directiva == 'check_command':
                    self.assertIn(valor, comandos)

    def test_los_certificados_con_check_tcp(self):
        """Los certificados, con check_tcp (solo la conexión TLS: vale en cualquier puerto). El sed del LEEME.txt que
        cambia check_http por check_curl no los toca."""
        comandos = dict(tablas.COMANDOS)
        for nombre in ('inv-certificado', 'inv-certificado-ip'):
            self.assertRegex(comandos[nombre],
                             r'^\$USER1\$/check_tcp .* -S .*-D \$_SERVICECERT_AVISO\$,\$_SERVICECERT_CRITICO\$$')
        self.assertEqual([n for n, linea in comandos.items() if 'check_http' in linea and ' -C ' in linea], [])

    def test_los_equipos_no_avisan_de_inalcanzable(self):
        """De lo que queda detrás de un padre caído avisa el padre: los equipos, solo de caído y de recuperado."""
        plantillas = {dict(d).get('name'): dict(d) for t, d in tablas.PLANTILLAS if t == 'host'}
        self.assertEqual(plantillas[tablas.PLANTILLA_EQUIPO]['notification_options'], 'd,r')
        otras = [p for n, p in plantillas.items() if n != tablas.PLANTILLA_EQUIPO]
        self.assertFalse(any('notification_options' in p for p in otras))

    def test_las_claves_de_snmp(self):
        from descubrimiento.models import AUTENTICACIONES, CIFRADOS
        self.assertEqual(set(tablas.AUTENTICACION), {v for v, _ in AUTENTICACIONES if v})
        self.assertEqual(set(tablas.CIFRADO), {v for v, _ in CIFRADOS if v} - {'3DES'})
        # Nagios llega a la $USER256$
        self.assertLessEqual(tablas.PRIMERA_MACRO + tablas.MACROS_POR_PERFIL * tablas.MAX_PERFILES - 1, 256)

    def test_las_clases(self):
        from conexiones.equipos import ICONOS_DE_RED
        from nucleo import iconos
        self.assertLessEqual(set(tablas.ICONO_A_CLASE.values()) | set(tablas.TIPO_A_CLASE.values()), set(tablas.CLASES))
        self.assertLessEqual(tablas.DE_RED, set(tablas.CLASES))
        # los iconos de las categorías de la instalación y los de cada tipo tienen su clase
        for nombre, icono in [*iconos.POR_CATEGORIA.items(), *iconos.POR_TIPO.items()]:
            icono = icono['fisica'] if isinstance(icono, dict) else icono
            with self.subTest(nombre):
                self.assertIn(icono, tablas.ICONO_A_CLASE)
        self.assertLessEqual({tablas.ICONO_A_CLASE[i] for i in ICONOS_DE_RED}, tablas.DE_RED)

    def test_todo_empieza_por_inv(self):
        nombres = [n for n, _ in tablas.COMANDOS] + [c.grupo for c in tablas.CLASES.values()]
        nombres += [g[0] for g in (tablas.GRUPO_DE_RED, tablas.GRUPO_VIRTUALES, tablas.GRUPO_WEBS, tablas.GRUPO_PUERTOS,
                                   tablas.GRUPO_URLS, tablas.GRUPO_CERTIFICADOS, tablas.GRUPO_SNMP)]
        nombres += [tablas.GRUPO_SEDE, tablas.GRUPO_SO, tablas.GRUPO_CRITICIDAD, tablas.GRUPO_VRF,
                    tablas.GRUPO_APLICACION]
        nombres += [v for _, directivas in tablas.PLANTILLAS for d, v in directivas
                    if d in ('name', 'use', 'timeperiod_name', 'contactgroup_name', 'check_period', 'contact_groups')]
        for nombre in nombres:
            with self.subTest(nombre):
                self.assertTrue(nombre.startswith(tablas.PREFIJO))
                self.assertRegex(nombre, r'^[a-z0-9._-]+$')

    def test_los_permisos_existen(self):
        self.assertIn('nucleo.change_ajustes', PERMISOS)
        for permiso in PERMISOS:
            app, codigo = permiso.split('.')
            accion, modelo = codigo.split('_', 1)
            with self.subTest(permiso):
                self.assertIn(accion, apps.get_model(app, modelo)._meta.default_permissions)


class ClaseDeCadaCategoria(TestCase):
    """La clase de cada máquina sale del icono de su categoría (o de su tipo): de ella, su grupo y su plantilla."""

    def clase(self, categoria=None, **campos):
        from maquinas.models import Maquina
        return inventario.clase_de(Maquina(nombre='maquina-ejemplo', categoria=categoria, **campos), set())

    def test_las_categorias_de_la_instalacion(self):
        from maquinas.models import CategoriaMaquina
        esperado = {'Sobremesa': 'puesto', 'Portátil': 'puesto', 'Tablet': 'puesto', 'VDI': 'puesto',
                    'SharedPC': 'puesto', 'Surface': 'puesto', 'Móvil': 'puesto', 'Servidor': 'servidor',
                    'Hipervisor': 'hipervisor', 'Switch': 'switch', 'Router': 'router', 'Firewall': 'cortafuegos',
                    'Punto de acceso wifi': 'wifi', 'WAF': 'waf', 'Impresora': 'impresora', 'NAS': 'almacenamiento',
                    'SAI': 'sai', 'Cámara IP': 'camara', 'Teléfono IP': 'telefono'}
        categorias = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.assertLessEqual(set(esperado), set(categorias))
        for nombre, clase in esperado.items():
            with self.subTest(nombre):
                self.assertEqual(self.clase(categorias[nombre]), clase)

    def test_hipervisor_por_su_cluster_o_sus_virtuales(self):
        from maquinas.models import CategoriaMaquina, Cluster, Maquina
        servidor = CategoriaMaquina.objects.get(nombre='Servidor')
        cluster = Cluster.objects.create(nombre='Clúster de ejemplo')
        self.assertEqual(self.clase(servidor, tipo='fisica', cluster=cluster), 'hipervisor')
        anfitrion = Maquina.objects.create(nombre='servidor-ejemplo', categoria=servidor)
        self.assertEqual(inventario.clase_de(anfitrion, set()), 'servidor')
        self.assertEqual(inventario.clase_de(anfitrion, {anfitrion.pk}), 'hipervisor')
        # una virtual no es hipervisor
        self.assertEqual(self.clase(servidor, tipo='virtual', cluster=cluster), 'servidor')

    def test_las_que_crea_el_administrador(self):
        from maquinas.models import CategoriaMaquina
        nube = CategoriaMaquina.objects.create(nombre='Enrutador en la nube', tipo='red', icono_propio='ti-cloud')
        self.assertEqual(self.clase(nube), 'otros-de-red')
        # una categoría de red con el icono de otra cosa: otros equipos de red
        rara = CategoriaMaquina.objects.create(nombre='Impresora de red', tipo='red', icono_propio='ti-printer')
        self.assertEqual(self.clase(rara), 'otros-de-red')
        # el icono manda sobre el tipo
        wifi = CategoriaMaquina.objects.create(nombre='Repetidor', tipo='dispositivo', icono_propio='ti-wifi')
        self.assertEqual(self.clase(wifi), 'wifi')
        sin_icono = CategoriaMaquina.objects.create(nombre='Sensor', tipo='dispositivo')
        self.assertEqual(self.clase(sin_icono), 'otro-dispositivo')
        self.assertEqual(self.clase(None), 'sin-categoria')

    def test_una_virtual_la_de_su_categoria_y_virtuales(self):
        from maquinas.models import CategoriaMaquina, Maquina
        from red.models import DireccionIP
        fw = Maquina.objects.create(nombre='fw-virtual-ejemplo', tipo='virtual',
                                    categoria=CategoriaMaquina.objects.get(nombre='Firewall'))
        fw.ip_principal = DireccionIP.objects.create(direccion=inet('192.0.2.1/24'), maquina=fw)
        fw.save()
        e = equipo(inventario.lee(), 'inv-fw-virtual-ejemplo')
        self.assertEqual(e.clase, 'cortafuegos')
        self.assertEqual(e.grupos, ['inv-cortafuegos', 'inv-virtuales'])


class ConLaRedDeEjemplo(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.d = crea_red_de_ejemplo()
        cls.x = inventario.lee(servidor=cls.d['srv-nagios'], raiz='http://testserver')
        # se llama igual que «PC Ejemplo 01»: las dos llevan su número
        cls.pc = f'inv-pc-ejemplo-01-{cls.d["pc-ejemplo-01"].pk}'

    def de(self, nombre):
        """El nombre del equipo de una máquina."""
        return equipo(self.x, f'inv-{nombre}').nombre


class QueSeExporta(ConLaRedDeEjemplo):
    def test_las_activas_y_las_apagadas_con_ip_principal(self):
        from maquinas.models import Maquina
        maquinas = {e.maquina for e in self.x.equipos if e.maquina is not None}
        self.assertEqual(maquinas, set(Maquina.objects.filter(Maquina.LOS_TOCA_EL_ESCANER, ip_principal__isnull=False)
                                       .values_list('pk', flat=True)))
        self.assertEqual(self.x.cuantas_maquinas, 19)
        nombres = {e.visible for e in self.x.equipos}
        self.assertFalse({'averiada-ejemplo', 'excluida-ejemplo', 'retirada-ejemplo', 'sin-principal-ejemplo',
                          'sin-ip-ejemplo', 'sw-sin-ip'} & nombres)

    def test_lo_que_no_va(self):
        self.assertEqual(self.x.fuera['averiadas'], ['averiada-ejemplo'])
        self.assertEqual(self.x.fuera['excluidas'], ['excluida-ejemplo'])
        self.assertEqual(self.x.fuera['sin_principal'], ['sin-principal-ejemplo'])
        # sin ninguna IP: solo se cuentan (sw-sin-ip y sin-ip-ejemplo); las retiradas, ni eso
        self.assertEqual(self.x.cuentas['sin_ip'], 2)
        self.assertNotIn('retirada-ejemplo', str(self.x))

    def test_una_lista_larga_se_corta(self):
        from maquinas.models import Maquina
        Maquina.objects.bulk_create(Maquina(nombre=f'averiada-{i:03}', estado='averiada') for i in range(204))
        leeme = escribe.leeme(inventario.lee(), CUANDO)
        lista = leeme.split('Máquinas averiadas (205):\n')[1].split('\n\n')[0].splitlines()
        self.assertEqual((len(lista), lista[0], lista[-1]), (201, '  - averiada-000', '  … y 5 más'))

    def test_una_apagada_va_y_se_revisa(self):
        from maquinas.models import Maquina
        Maquina.objects.filter(pk=self.d['dns-ejemplo'].pk).update(estado='apagada')
        x = inventario.lee()
        self.assertIn('inv-dns-ejemplo', {e.nombre for e in x.equipos})
        self.assertEqual(x.revisa['apagadas'], ['dns-ejemplo'])
        self.assertNotIn('apagadas', self.x.revisa)


class LosEquipos(ConLaRedDeEjemplo):
    def test_el_nombre_repetido_lleva_su_pk(self):
        """Los dos que se llaman igual llevan su número: un nombre nunca pasa de una máquina a otra."""
        self.assertEqual(equipo(self.x, self.pc).visible, 'pc-ejemplo-01')
        otro = equipo(self.x, f'inv-pc-ejemplo-01-{self.d["PC Ejemplo 01"].pk}')
        self.assertEqual((otro.visible, otro.direccion), ('PC Ejemplo 01', '192.0.2.102'))
        self.assertNotIn('inv-pc-ejemplo-01', {e.nombre for e in self.x.equipos})

    def test_un_nombre_no_pasa_de_una_maquina_a_otra(self):
        """Ni al dejar de exportarse la de pk más baja (averiada, retirada) ni al volver a exportarse."""
        from maquinas.models import Maquina
        antes = {e.nombre: e.direccion for e in self.x.equipos}
        primera = self.d['pc-ejemplo-01']
        for cambio in ({'estado': 'averiada'}, {'estado': 'activa'}, {'excluir_descubrimiento': True}):
            with self.subTest(cambio):
                Maquina.objects.filter(pk=primera.pk).update(**cambio)
                despues = {e.nombre: e.direccion for e in inventario.lee().equipos}
                self.assertLessEqual(set(despues), set(antes))
                self.assertEqual(despues, {n: antes[n] for n in despues})
        # retirada no cuenta: la otra se queda con el nombre sin número (cambia de nombre, pero no se lo da a otra)
        Maquina.objects.filter(pk=primera.pk).update(estado='retirada', excluir_descubrimiento=False)
        despues = {e.nombre: e.direccion for e in inventario.lee().equipos}
        self.assertEqual(despues['inv-pc-ejemplo-01'], '192.0.2.102')
        self.assertNotIn('inv-pc-ejemplo-01', antes)

    def test_sin_repetir(self):
        self.assertEqual(inventario._sin_repetir({118: 'inv-a', 119: 'inv-a', 120: 'inv-a', 7: 'inv-b'}, set()),
                         {118: 'inv-a-118', 119: 'inv-a-119', 120: 'inv-a-120', 7: 'inv-b'})
        self.assertEqual(inventario._sin_repetir({119: 'inv-a', 120: 'inv-a'}, set()),
                         {119: 'inv-a-119', 120: 'inv-a-120'})
        # el que se repite no le quita el suyo a otro que ya se llama así
        self.assertEqual(inventario._sin_repetir({5: 'inv-x', 7: 'inv-x', 9: 'inv-x-5'}, set()),
                         {5: 'inv-x-5-2', 7: 'inv-x-7', 9: 'inv-x-5'})

    def test_un_nombre_sin_letras_ni_cifras(self):
        from maquinas.models import Maquina
        Maquina.objects.filter(pk=self.d['camara-ejemplo'].pk).update(nombre='$$$')
        e = next(e for e in inventario.lee().equipos if e.maquina == self.d['camara-ejemplo'].pk)
        ip = str(self.d['camara-ejemplo'].ip_principal)
        self.assertEqual((e.nombre, e.visible), (f'inv-{ip}', ip))
        self.assertTrue(e.alias.startswith(f'{ip} · '), e.alias)

    def test_un_nombre_raro(self):
        e = equipo(self.x, 'inv-servidor-ejemplo-n-raro-x-y-z-w')
        self.assertEqual(e.visible, RARO)
        self.assertEqual(escapa.texto(e.visible, tablas.LARGO_VISIBLE), 'servidor-ejemplo ñ raro x y z w')

    def test_alias_notas_y_enlace(self):
        e = equipo(self.x, 'inv-servidor-ejemplo')
        self.assertEqual((e.direccion, e.alias, e.notas),
                         ('192.0.2.10', 'servidor-ejemplo · Servidor · Sede central · CPD',
                          'Linux de ejemplo · criticidad alta'))
        self.assertEqual(e.url_notas,
                         'http://testserver' + reverse('maquinas:maquina', args=[self.d['servidor-ejemplo'].pk]))
        self.assertEqual((e.plantilla, e.clase, e.avisa, e.vivo_tcp), ('inv-plantilla-equipo', 'servidor', True, None))
        # la sede de su ubicación; la de la virtual, la de su anfitrión
        self.assertEqual(equipo(self.x, 'inv-sw-cpd-1').alias, 'sw-cpd-1 · Switch · Sede central · CPD')
        vm = equipo(self.x, 'inv-vm-ejemplo')
        self.assertEqual((vm.alias, vm.notas), ('vm-ejemplo · Servidor · Sede central', 'máquina virtual'))
        self.assertEqual(equipo(self.x, f'inv-pc-ejemplo-01-{self.d["PC Ejemplo 01"].pk}').alias,
                         'PC Ejemplo 01 · Sobremesa')
        # sin raíz, sin enlaces a las fichas
        self.assertEqual({e.url_notas for e in inventario.lee().equipos if e.maquina}, {''})

    def test_una_sede_con_un_codigo_sin_letras(self):
        from ubicaciones.models import Sede
        Sede.objects.filter(nombre='Sede central').update(codigo='!!!')
        self.assertIn('inv-sede-sede-central', {g.nombre for g in inventario.lee().grupos_de_equipos})

    def test_los_puestos_no_avisan(self):
        pc = equipo(self.x, self.pc)
        self.assertEqual((pc.plantilla, pc.avisa, pc.clase), ('inv-plantilla-puesto', False, 'puesto'))

    def test_ip_dinamica(self):
        pc = equipo(self.x, self.pc)
        self.assertEqual((pc.direccion, pc.notas), ('pc-ejemplo-01.example.org', 'Windows de ejemplo · IP dinámica'))
        self.assertEqual(equipo(self.x, 'inv-pc-ejemplo-02').direccion, '192.0.2.101')
        self.assertEqual(self.x.revisa['dhcp_sin_nombre'], ['pc-ejemplo-02: 192.0.2.101'])

    def test_la_que_solo_responde_a_puertos(self):
        from red.models import PuertoAbierto
        ldap = self.d['ldap-ejemplo']
        self.assertEqual(equipo(self.x, 'inv-ldap-ejemplo').vivo_tcp, 389)
        PuertoAbierto.objects.create(ip=ldap.ip_principal, puerto=443, estado='confirmado')
        self.assertEqual(equipo(inventario.lee(), 'inv-ldap-ejemplo').vivo_tcp, 443)
        # sin puertos abiertos: con ping, y se revisa
        PuertoAbierto.objects.filter(ip=ldap.ip_principal).update(estado='cerrado')
        x = inventario.lee()
        self.assertIsNone(equipo(x, 'inv-ldap-ejemplo').vivo_tcp)
        self.assertEqual(x.revisa['tcp_sin_puerto'], ['ldap-ejemplo'])

    def test_la_que_no_se_ha_visto_por_ping(self):
        """Por ARP (o por la escucha ARP) no se le hace ping: con uno de sus puertos TCP, si se sabe alguno; si no, con
        ping, sin revisarla. La vista por ping, con ping."""
        from red.models import DireccionIP
        vistas = {'servidor-ejemplo': 'arp', 'dns-ejemplo': 'escucha', 'camara-ejemplo': 'arp',
                  'impresora-ejemplo': 'ping'}
        for nombre, visto_por in vistas.items():
            DireccionIP.objects.filter(pk=self.d[nombre].ip_principal_id).update(visto_por=visto_por)
        x = inventario.lee()
        self.assertEqual({n: equipo(x, f'inv-{n}').vivo_tcp for n in vistas},
                         {'servidor-ejemplo': 22, 'dns-ejemplo': 53, 'camara-ejemplo': None, 'impresora-ejemplo': None})
        self.assertNotIn('tcp_sin_puerto', x.revisa)
        servidor = de_tipo(lee_cfg(escribe.ficheros(x)), 'host', 'inv-servidor-ejemplo')
        self.assertEqual((servidor['check_command'], servidor['_PUERTO']), ('inv-vivo-tcp', '22'))

    def test_vrf_e_ip_repetida(self):
        self.assertIn('inv-vrf-gestion', equipo(self.x, 'inv-gestion-ejemplo').grupos)
        self.assertNotIn('inv-vrf-gestion', equipo(self.x, 'inv-servidor-ejemplo').grupos)
        self.assertEqual(self.x.revisa['ip_repetida'], ['192.0.2.10: gestion-ejemplo, servidor-ejemplo'])

    def test_ip_principal_rara(self):
        from red.models import DireccionIP
        DireccionIP.objects.filter(pk=self.d['dns-ejemplo'].ip_principal_id).update(estado='conflicto')
        self.assertEqual(inventario.lee().revisa['ip_principal_rara'], ['dns-ejemplo: 192.0.2.53 (Conflicto de IP)'])


class LosGrupos(ConLaRedDeEjemplo):
    def grupos(self):
        return {g.nombre: g for g in self.x.grupos_de_equipos}

    def test_los_de_cada_clase_y_los_de_red(self):
        grupos = self.grupos()
        self.assertEqual(grupos['inv-switches'].alias, 'Switches')
        self.assertEqual({e.nombre for e in self.x.equipos if 'inv-switches' in e.grupos},
                         {'inv-sw-cpd-1', 'inv-sw-cpd-2', 'inv-sw-cpd-3', 'inv-sw-planta-1'})
        self.assertEqual(grupos['inv-equipos-de-red'].miembros_grupos,
                         ['inv-cortafuegos', 'inv-puntos-de-acceso', 'inv-switches'])
        self.assertFalse(any('inv-equipos-de-red' in e.grupos for e in self.x.equipos))
        # solo los que tienen algo
        self.assertFalse({'inv-routers', 'inv-sai', 'inv-telefonos', 'inv-sin-categoria'} & set(grupos))

    def test_sede_sistema_criticidad_vrf_virtuales_y_webs(self):
        grupos = self.grupos()
        self.assertEqual({n: grupos[n].alias for n in ('inv-sede-cen', 'inv-sede-oficina-norte', 'inv-so-linux',
                                                         'inv-so-windows', 'inv-criticidad-alta', 'inv-vrf-gestion',
                                                         'inv-virtuales', 'inv-webs')},
                         {'inv-sede-cen': 'Sede central', 'inv-sede-oficina-norte': 'Oficina norte',
                          'inv-so-linux': 'Sistema operativo: Linux', 'inv-so-windows': 'Sistema operativo: Windows',
                          'inv-criticidad-alta': 'Criticidad alta', 'inv-vrf-gestion': 'VRF gestion',
                          'inv-virtuales': 'Máquinas virtuales', 'inv-webs': 'Webs de las aplicaciones y certificados'})
        self.assertEqual(equipo(self.x, 'inv-servidor-ejemplo').grupos,
                         ['inv-criticidad-alta', 'inv-sede-cen', 'inv-servidores', 'inv-so-linux'])
        self.assertEqual(equipo(self.x, 'inv-vm-ejemplo').grupos, ['inv-sede-cen', 'inv-servidores', 'inv-virtuales'])
        self.assertEqual(equipo(self.x, 'inv-web-web-ejemplo.example.org').grupos, ['inv-webs'])

    def test_los_de_servicios(self):
        self.assertEqual({g.nombre: g.alias for g in self.x.grupos_de_servicios},
                         {'inv-puertos': 'Puertos abiertos y de los despliegues', 'inv-urls': 'URL de las aplicaciones',
                          'inv-certificados': 'Caducidad de los certificados', 'inv-snmp': 'SNMP',
                          'inv-app-wiki': 'Aplicación Wiki', 'inv-app-intranet': 'Aplicación Intranet',
                          'inv-app-portal': 'Aplicación Portal', 'inv-app-por-ip': 'Aplicación Por IP',
                          'inv-app-escritorio-remoto': 'Aplicación Escritorio remoto'})


class LosPuertos(ConLaRedDeEjemplo):
    def test_cada_uno_con_su_comprobacion(self):
        o = ordenes(self.x, 'inv-servidor-ejemplo')
        # los que llevan TLS, con el nombre de su certificado (SNI): el comodín no vale
        self.assertEqual({d: o[d] for d in ('SSH 22', 'HTTPS 443', 'PostgreSQL 5432', 'TCP 12345')},
                         {'SSH 22': 'inv-ssh!$HOSTADDRESS$!22',
                          'HTTPS 443': 'inv-https-sni!$HOSTADDRESS$!443!intranet.example.org',
                          'PostgreSQL 5432': 'inv-tcp!$HOSTADDRESS$!5432', 'TCP 12345': 'inv-tcp!$HOSTADDRESS$!12345'})
        self.assertEqual(ordenes(self.x, 'inv-ldap-ejemplo', 'puerto'),
                         {'LDAP 389': 'inv-ldap!$HOSTADDRESS$!389',
                          'LDAPS 636': 'inv-tcp-tls-sni!$HOSTADDRESS$!636!ldaps.example.org'})
        self.assertEqual(ordenes(self.x, 'inv-impresora-ejemplo'), {'Impresora 9100': 'inv-tcp!$HOSTADDRESS$!9100',
                                                                    'SNMP': 'inv-snmp-v2c!$HOSTADDRESS$!161!$USER201$'})
        # los cerrados, no
        self.assertNotIn('HTTP 8080', o)

    def test_en_las_otras_ips(self):
        o = ordenes(self.x, 'inv-servidor-ejemplo')
        self.assertEqual(o['SSH 22 en 198.51.100.11'], 'inv-ssh!198.51.100.11!22')
        self.assertEqual(o['SSH 22 en 2001:db8::10'], 'inv-ssh!2001:db8::10!22')

    def test_los_puestos_solo_los_de_sus_despliegues(self):
        s = servicios(self.x, self.pc)
        self.assertEqual(list(s), ['RDP 3389'])
        self.assertEqual((s['RDP 3389'].orden, s['RDP 3389'].grupos, s['RDP 3389'].avisa),
                         ('inv-tcp!$HOSTADDRESS$!3389', ['inv-app-escritorio-remoto', 'inv-puertos'], False))

    def test_dns_ntp_y_udp(self):
        self.assertEqual(ordenes(self.x, 'inv-dns-ejemplo'),
                         {'DNS 53': 'inv-dns!$HOSTADDRESS$!dns-ejemplo.example.org',
                          'NTP 123/udp': 'inv-ntp!$HOSTADDRESS$'})
        # el 161 tiene su SNMP; el 5353 no se puede vigilar: se cuenta
        self.assertEqual(self.x.cuentas['udp'], 1)

    def test_dns_sin_nombre(self):
        """Sin un nombre que preguntarle, solo por UDP no se puede vigilar: se revisa (no es un UDP cualquiera)."""
        from red.models import PuertoAbierto
        ip = self.d['gestion-ejemplo'].ip_principal
        PuertoAbierto.objects.create(ip=ip, puerto=53, protocolo='udp', estado='confirmado')
        x = inventario.lee()
        self.assertNotIn('DNS 53', ordenes(x, 'inv-gestion-ejemplo'))
        self.assertEqual((x.revisa['dns_sin_nombre'], x.cuentas['udp']), (['gestion-ejemplo'], 1))
        self.assertIn('Servidores DNS sin un nombre que preguntarles (1): su 53 va solo por UDP y no se vigila sin '
                      'él.\n  - gestion-ejemplo\n', escribe.leeme(x, CUANDO))
        PuertoAbierto.objects.create(ip=ip, puerto=53, protocolo='tcp', estado='confirmado')
        x = inventario.lee()
        self.assertEqual(ordenes(x, 'inv-gestion-ejemplo')['DNS 53'], 'inv-tcp!$HOSTADDRESS$!53')
        self.assertNotIn('dns_sin_nombre', x.revisa)

    def test_los_despliegues_que_suelen_ir_por_udp(self):
        """Un despliegue no dice el protocolo: en un puerto que suele ir por UDP, por TCP solo si el escáner lo ha
        visto abierto por TCP en esa máquina; si no, el 123 con check_ntp_time, el 161 con el SNMP de la máquina (si lo
        tiene) y los demás, en «Lo que no va»."""
        from aplicaciones.models import Despliegue
        from red.models import PuertoAbierto
        for m, puerto in (('servidor-ejemplo', 1812), ('servidor-ejemplo', 123), ('servidor-ejemplo', 161),
                          ('fw-ejemplo', 161)):
            Despliegue.objects.create(aplicacion=self.d['Wiki'], maquina=self.d[m], entorno='produccion', puerto=puerto,
                                      funcion=f'puerto {puerto}')
        x = inventario.lee()
        o = ordenes(x, 'inv-servidor-ejemplo', 'puerto')
        self.assertEqual(o['NTP 123/udp'], 'inv-ntp!$HOSTADDRESS$')
        self.assertFalse([d for d in o if d.endswith((' 1812', ' 161', ' 123'))])
        self.assertEqual(ordenes(x, 'inv-fw-ejemplo', 'puerto'), {})
        self.assertEqual(x.fuera['despliegues_udp'], ['servidor-ejemplo: 161 (Wiki)', 'servidor-ejemplo: 1812 (Wiki)'])
        # el escáner lo ha visto abierto por TCP: por TCP
        PuertoAbierto.objects.create(ip=self.d['servidor-ejemplo'].ip_principal, puerto=1812, estado='confirmado')
        x = inventario.lee()
        self.assertEqual(ordenes(x, 'inv-servidor-ejemplo')['TCP 1812'], 'inv-tcp!$HOSTADDRESS$!1812')
        self.assertEqual(x.fuera['despliegues_udp'], ['servidor-ejemplo: 161 (Wiki)'])
        self.assertIn('Puertos de despliegues que suelen ir por UDP (1): no se vigilan hasta que el escáner los vea '
                      'abiertos por TCP.\n  - servidor-ejemplo: 161 (Wiki)\n', escribe.leeme(x, CUANDO))

    def test_el_nombre_para_la_conexion_tls(self):
        """El SNI: un nombre del certificado instalado en la máquina que caduca más tarde (sin comodines ni IPs) o, si
        no tiene, su nombre DNS; sin ninguno de los dos, sin SNI."""
        from certificados.models import Certificado
        from red.models import DireccionIP
        vm = self.d['vm-ejemplo']
        self.assertEqual(ordenes(self.x, 'inv-vm-ejemplo')['HTTPS 8443'], 'inv-tcp-tls!$HOSTADDRESS$!8443')
        DireccionIP.objects.filter(pk=vm.ip_principal_id).update(nombre_dns='vm-ejemplo.example.org')
        self.assertEqual(ordenes(inventario.lee(), 'inv-vm-ejemplo')['HTTPS 8443'],
                         'inv-tcp-tls-sni!$HOSTADDRESS$!8443!vm-ejemplo.example.org')
        for nombre, dias in (('panel.example.org', 300), ('viejo.example.org', 100)):
            c = Certificado.objects.create(nombre_comun='*.example.org', otros_nombres=['192.0.2.21', nombre],
                                           caducidad=date.today() + timedelta(days=dias))
            c.maquinas.set([vm])
        self.assertEqual(ordenes(inventario.lee(), 'inv-vm-ejemplo')['HTTPS 8443'],
                         'inv-tcp-tls-sni!$HOSTADDRESS$!8443!panel.example.org')

    def test_el_del_escaner_y_el_del_despliegue_son_uno(self):
        s = servicios(self.x, 'inv-servidor-ejemplo')
        self.assertEqual([d for d in s if d.startswith('HTTPS')], ['HTTPS 443'])
        self.assertEqual(s['HTTPS 443'].grupos, ['inv-app-wiki', 'inv-puertos'])

    def test_cuando_avisan(self):
        s = servicios(self.x, 'inv-servidor-ejemplo')
        # del escáner y sin aplicación: avisa
        self.assertTrue(s['SSH 22'].avisa)
        # el de un despliegue de pruebas, no
        vm = servicios(self.x, 'inv-vm-ejemplo')
        self.assertEqual((vm['HTTPS 8443'].orden, vm['HTTPS 8443'].avisa, vm['HTTPS 8443'].grupos),
                         ('inv-tcp-tls!$HOSTADDRESS$!8443', False, ['inv-app-portal', 'inv-puertos']))
        # del escáner, de una aplicación que no está en producción: no; de una retirada: sí
        from red.models import PuertoAbierto
        PuertoAbierto.objects.filter(ip=self.d['servidor-ejemplo'].ip_principal, puerto=5432).update(
            aplicacion=self.d['Portal'])
        PuertoAbierto.objects.filter(ip=self.d['servidor-ejemplo'].ip_principal, puerto=12345).update(
            aplicacion=self.d['Vieja'])
        s = servicios(inventario.lee(), 'inv-servidor-ejemplo')
        self.assertEqual((s['PostgreSQL 5432'].avisa, s['PostgreSQL 5432'].grupos), (False, ['inv-app-portal',
                                                                                              'inv-puertos']))
        self.assertEqual((s['TCP 12345'].avisa, s['TCP 12345'].grupos), (True, ['inv-puertos']))


class LasWebs(ConLaRedDeEjemplo):
    def test_una_web_https(self):
        web = equipo(self.x, 'inv-web-web-ejemplo.example.org')
        self.assertEqual((web.direccion, web.plantilla, web.vivo_tcp, web.padres, web.avisa),
                         ('web-ejemplo.example.org', 'inv-plantilla-web', 443, [], True))
        self.assertEqual((web.alias, web.notas, web.url_accion),
                         ('web-ejemplo.example.org · web de Wiki', 'Aplicaciones: Wiki en producción',
                          'https://web-ejemplo.example.org/wiki/'))
        self.assertEqual(web.url_notas, 'http://testserver' + reverse('aplicaciones:aplicacion',
                                                                      args=[self.d['Wiki'].pk]))
        s = servicios(self.x, web.nombre)
        self.assertEqual({d: (v.orden, v.grupos, v.plantilla) for d, v in s.items()},
                         {'HTTPS /wiki/': ('inv-web-tls-usuario!web-ejemplo.example.org!443!/wiki/',
                                           ['inv-app-wiki', 'inv-urls'], 'inv-plantilla-servicio'),
                          'Certificado': ('inv-certificado!web-ejemplo.example.org!$HOSTADDRESS$!443',
                                          ['inv-app-wiki', 'inv-certificados'], 'inv-plantilla-certificado')})
        self.assertEqual(s['Certificado'].url_notas, 'http://testserver' + reverse(
            'certificados:certificado', args=[self.d['web-ejemplo.example.org'].pk]))

    def test_sin_usuario_ni_consulta(self):
        texto = str(self.x)
        for no in ('usuario-de-prueba', 'clave-de-prueba', 'x=1', 'arriba'):
            self.assertNotIn(no, texto)
        for e in self.x.equipos:
            self.assertNotRegex(e.url_accion, r'[?#@]')

    def test_su_padre_es_la_maquina_que_la_sirve(self):
        web = equipo(self.x, 'inv-web-servidor-ejemplo.lan.example.org')
        self.assertEqual((web.padres, web.vivo_tcp), (['inv-servidor-ejemplo'], 8080))
        self.assertEqual(ordenes(self.x, web.nombre),
                         {'HTTP 8080 /intranet': 'inv-web!servidor-ejemplo.lan.example.org!8080!/intranet'})

    def test_sin_esquema_con_su_certificado(self):
        """Sin «https://», pero con un certificado que la cubre: https. Es de pruebas: sin avisos."""
        web = equipo(self.x, 'inv-web-portal.example.org')
        self.assertEqual((web.avisa, web.notas), (False, 'Aplicaciones: Portal en pruebas'))
        s = servicios(self.x, web.nombre)
        self.assertEqual((s['HTTPS /'].orden, s['HTTPS /'].avisa), ('inv-web-tls!portal.example.org!443!/', False))
        self.assertEqual((s['Certificado'].plantilla, s['Certificado'].avisa),
                         ('inv-plantilla-certificado-auto', False))

    def test_por_ip(self):
        web = equipo(self.x, 'inv-web-203.0.113.10')
        self.assertEqual((web.direccion, web.vivo_tcp, web.url_accion),
                         ('203.0.113.10', 8443, 'https://203.0.113.10:8443/panel;a!b%24c'))
        self.assertEqual(ordenes(self.x, web.nombre),
                         {'HTTPS 8443 /panel-a-b-24c': 'inv-web-tls-ip!203.0.113.10!8443!/panel\\;a\\!b%24c',
                          'Certificado 8443': 'inv-certificado-ip!$HOSTADDRESS$!8443'})

    def test_las_que_no_van(self):
        self.assertEqual(self.x.fuera['urls'], ['Ficheros: ftp://ficheros.example.org/ (solo se vigilan http y https)',
                                                'Rara: no se entiende la URL'])
        self.assertNotIn('vieja', str(self.x.equipos) + str(self.x.servicios))
        self.assertEqual(self.x.cuantas_webs, 5)

    def test_una_ipv6_con_zona(self):
        """Una IPv6 con zona («%…») solo vale en la máquina que la usa, y la zona puede llevar lo que la shell
        interpreta: ni en una URL ni en un certificado (aunque esté instalado en una máquina)."""
        from aplicaciones.models import Aplicacion
        from certificados.models import Certificado
        Aplicacion.objects.create(nombre='Con zona', estado='produccion', url='https://[fe80::1%x&y]/')
        caduca = date.today() + timedelta(days=100)
        Certificado.objects.create(nombre_comun='fe80::2%x&y', caducidad=caduca).maquinas.set([self.d['dns-ejemplo']])
        Certificado.objects.create(nombre_comun='fe80::3%x;y', otros_nombres=['*.zona.example.org'], caducidad=caduca)
        x = inventario.lee()
        self.assertIn('Con zona: no se entiende la URL', x.fuera['urls'])
        self.assertLessEqual({'fe80::2%x&y: sin un nombre de máquina ni una IP que se puedan comprobar',
                              'fe80::3%x;y: comodín sin ningún equipo ni web donde mirarlo'},
                             set(x.fuera['certificados']))
        cfg = '\n'.join(escribe.ficheros(x).values())
        for no in ('fe80', 'x&y', 'x;y'):
            self.assertNotIn(no, cfg)

    def test_la_que_pide_entrar(self):
        """Una URL con usuario es de una web que pide entrar: sin él (no sale del inventario) contesta 401, que
        también vale. La misma URL en otra aplicación, antes y sin usuario, igual."""
        from aplicaciones.models import Aplicacion
        for nombre, url in (('Panel', 'http://panel.example.org/'),
                            ('Panel con usuario', 'http://usuario-de-prueba:clave-de-prueba@panel.example.org/'),
                            ('Consola', 'https://usuario-de-prueba@203.0.113.20/')):
            Aplicacion.objects.create(nombre=nombre, estado='produccion', url=url)
        x = inventario.lee()
        self.assertEqual(ordenes(x, 'inv-web-panel.example.org', 'url'),
                         {'HTTP /': 'inv-web-usuario!panel.example.org!80!/'})
        self.assertEqual(ordenes(x, 'inv-web-203.0.113.20', 'url'),
                         {'HTTPS /': 'inv-web-tls-ip-usuario!203.0.113.20!443!/'})
        self.assertNotIn('usuario-de-prueba', str(x))

    def test_la_misma_url_en_dos_aplicaciones(self):
        from aplicaciones.models import Aplicacion
        Aplicacion.objects.create(nombre='Wiki de pruebas', estado='pruebas',
                                  url='https://web-ejemplo.example.org/wiki/')
        x = inventario.lee()
        s = servicios(x, 'inv-web-web-ejemplo.example.org')
        self.assertEqual(list(s), ['Certificado', 'HTTPS /wiki/'])
        self.assertEqual(s['HTTPS /wiki/'].grupos, ['inv-app-wiki', 'inv-app-wiki-de-pruebas', 'inv-urls'])
        self.assertTrue(s['HTTPS /wiki/'].avisa)
        # la de Wiki lleva usuario: la web pide entrar, también para la otra
        self.assertEqual(s['HTTPS /wiki/'].orden, 'inv-web-tls-usuario!web-ejemplo.example.org!443!/wiki/')
        self.assertEqual(equipo(x, 'inv-web-web-ejemplo.example.org').alias,
                         'web-ejemplo.example.org · web de Wiki, Wiki de pruebas')


class LosCertificados(ConLaRedDeEjemplo):
    def certificados(self, x=None):
        return {(s.equipo, s.descripcion): s for s in (x or self.x).servicios if s.tipo == 'certificado'}

    def test_los_de_cada_sitio(self):
        c = self.certificados()
        self.assertEqual({k: s.orden for k, s in c.items()}, {
            # el de la web de la URL (y no otra vez el del inventario)
            ('inv-web-web-ejemplo.example.org', 'Certificado'):
                'inv-certificado!web-ejemplo.example.org!$HOSTADDRESS$!443',
            ('inv-web-portal.example.org', 'Certificado'): 'inv-certificado!portal.example.org!$HOSTADDRESS$!443',
            ('inv-web-203.0.113.10', 'Certificado 8443'): 'inv-certificado-ip!$HOSTADDRESS$!8443',
            # instalados en una máquina: en el 443 o en el que tiene con TLS
            ('inv-servidor-ejemplo', 'Certificado intranet.example.org'):
                'inv-certificado!intranet.example.org!$HOSTADDRESS$!443',
            ('inv-ldap-ejemplo', 'Certificado ldaps.example.org 636'):
                'inv-certificado!ldaps.example.org!$HOSTADDRESS$!636',
            # un comodín, con el nombre de la máquina
            ('inv-servidor-ejemplo', 'Certificado servidor-ejemplo.lan.example.org'):
                'inv-certificado!servidor-ejemplo.lan.example.org!$HOSTADDRESS$!443',
            # en ninguna máquina ni URL: su propia web
            ('inv-web-correo.example.org', 'Certificado'): 'inv-certificado!correo.example.org!$HOSTADDRESS$!443'})
        for s in c.values():
            self.assertIn('inv-certificados', s.grupos)

    def test_la_web_de_un_certificado(self):
        web = equipo(self.x, 'inv-web-correo.example.org')
        caduca = self.d['correo.example.org'].caducidad
        self.assertEqual((web.alias, web.notas, web.url_accion, web.vivo_tcp, web.avisa),
                         ('correo.example.org · certificado',
                          f'Certificado correo.example.org, caduca el {caduca:%d/%m/%Y}', 'https://correo.example.org/',
                          443, True))

    def test_los_que_no_van(self):
        self.assertEqual(self.x.fuera['certificados'],
                         ['*.example.com: comodín sin ningún equipo ni web donde mirarlo'])
        self.assertEqual(self.x.cuentas['certificados_otros'], 1)
        self.assertNotIn('retirado.example.org', str(self.x))
        self.assertNotIn('firma.example.org', str(self.x))

    def test_el_puerto_en_una_maquina(self):
        from certificados.models import Certificado
        caduca = date.today() + timedelta(days=100)
        sin_puertos = Certificado.objects.create(nombre_comun='gestion.example.org', caducidad=caduca)
        sin_puertos.maquinas.set([self.d['gestion-ejemplo']])
        sin_tls = Certificado.objects.create(nombre_comun='impresora.example.org', caducidad=caduca)
        sin_tls.maquinas.set([self.d['impresora-ejemplo']])
        comodin = Certificado.objects.create(nombre_comun='*.otra.example.org', caducidad=caduca)
        comodin.maquinas.set([self.d['dns-ejemplo']])
        x = inventario.lee()
        self.assertEqual(self.certificados(x)['inv-gestion-ejemplo', 'Certificado gestion.example.org'].orden,
                         'inv-certificado!gestion.example.org!$HOSTADDRESS$!443')
        self.assertEqual(x.fuera['certificados'], [
            '*.example.com: comodín sin ningún equipo ni web donde mirarlo',
            '*.otra.example.org: comodín sin un nombre que comprobar en dns-ejemplo',
            'impresora.example.org: instalado en impresora-ejemplo, pero no se le ve ningún puerto con TLS'])

    def test_por_ip_en_una_maquina(self):
        from certificados.models import Certificado
        caduca = date.today() + timedelta(days=100)
        Certificado.objects.create(nombre_comun='192.0.2.89', caducidad=caduca).maquinas.set([self.d['ldap-ejemplo']])
        Certificado.objects.create(nombre_comun='198.51.100.11', caducidad=caduca).maquinas.set(
            [self.d['servidor-ejemplo']])
        c = self.certificados(inventario.lee())
        self.assertEqual(c['inv-ldap-ejemplo', 'Certificado 192.0.2.89 636'].orden,
                         'inv-certificado-ip!$HOSTADDRESS$!636')
        self.assertEqual(c['inv-servidor-ejemplo', 'Certificado 198.51.100.11'].orden,
                         'inv-certificado-ip!198.51.100.11!443')

    def test_instalado_con_un_nombre_y_una_ip(self):
        """Uno instalado que lleva una IP y un nombre: se mira con el nombre (la IP puede ser de otro equipo)."""
        from certificados.models import Certificado
        caduca = date.today() + timedelta(days=100)
        Certificado.objects.create(nombre_comun='*.example.org', otros_nombres=['2001:db8::10', 'web.example.org'],
                                   caducidad=caduca).maquinas.set([self.d['servidor-ejemplo']])
        c = self.certificados(inventario.lee())
        self.assertEqual(c['inv-servidor-ejemplo', 'Certificado web.example.org'].orden,
                         'inv-certificado!web.example.org!$HOSTADDRESS$!443')
        self.assertNotIn(('inv-servidor-ejemplo', 'Certificado 2001:db8::10'), c)

    def test_muchos_certificados_y_muchas_urls(self):
        """Cada certificado no se compara con cada URL: con miles de los dos, la descarga no acabaría."""
        from aplicaciones.models import Aplicacion
        from certificados.models import Certificado
        caduca = date.today() + timedelta(days=100)
        n = 200
        Certificado.objects.bulk_create(Certificado(nombre_comun=f'c{i}.otra.example.org', caducidad=caduca)
                                        for i in range(n))
        Aplicacion.objects.bulk_create(Aplicacion(nombre=f'Web {i}', estado='produccion',
                                                  url=f'https://w{i}.example.org/') for i in range(n))
        with mock.patch.object(Certificado, 'cubre', autospec=True, side_effect=Certificado.cubre) as cubre:
            x = inventario.lee()
        self.assertLessEqual(cubre.call_count, 3 * (2 * n + 50))
        self.assertGreaterEqual(len([s for s in x.servicios if s.descripcion == 'HTTPS /']), n)

    def test_el_de_una_url_y_el_de_sus_maquinas(self):
        """El que cubre la URL de una aplicación se sigue mirando en las máquinas donde está instalado (la URL puede
        ser de pruebas, sin avisos). Solo no se repite en la máquina que sirve una URL de producción que ya lo mira en
        el mismo puerto."""
        from aplicaciones.models import Aplicacion
        lan = ('inv-servidor-ejemplo', 'Certificado servidor-ejemplo.lan.example.org')
        Aplicacion.objects.create(nombre='Pruebas lan', estado='pruebas', url='https://pruebas.lan.example.org/')
        c = self.certificados(inventario.lee())
        self.assertTrue(c[lan].avisa)
        self.assertFalse(c['inv-web-pruebas.lan.example.org', 'Certificado'].avisa)
        Aplicacion.objects.create(nombre='Panel lan', estado='produccion',
                                  url='https://servidor-ejemplo.lan.example.org/panel/')
        c = self.certificados(inventario.lee())
        self.assertNotIn(lan, c)
        self.assertTrue(c['inv-web-servidor-ejemplo.lan.example.org', 'Certificado'].avisa)
        # el otro que tiene instalado, con otro nombre, sigue
        self.assertIn(('inv-servidor-ejemplo', 'Certificado intranet.example.org'), c)

    def test_el_que_lleva_el_nombre_de_una_maquina(self):
        """Uno que no está instalado en ninguna, con el nombre de una máquina que se exporta: en ella, en su puerto
        con TLS (y no en una web en el 443, que no tiene)."""
        from maquinas.models import CategoriaMaquina, Maquina
        from red.models import DireccionIP, PuertoAbierto
        m = Maquina.objects.create(nombre='correo-ejemplo', categoria=CategoriaMaquina.objects.get(nombre='Servidor'))
        m.ip_principal = DireccionIP.objects.create(direccion=inet('192.0.2.25/24'), maquina=m,
                                                    nombre_dns='correo.example.org')
        m.save()
        for puerto in (25, 993):
            PuertoAbierto.objects.create(ip=m.ip_principal, puerto=puerto, estado='confirmado')
        x = inventario.lee()
        self.assertEqual(self.certificados(x)['inv-correo-ejemplo', 'Certificado correo.example.org 993'].orden,
                         'inv-certificado!correo.example.org!$HOSTADDRESS$!993')
        self.assertNotIn('inv-web-correo.example.org', {e.nombre for e in x.equipos})
        # sin ningún puerto con TLS: en «Lo que no va»
        PuertoAbierto.objects.filter(ip=m.ip_principal, puerto=993).delete()
        self.assertIn('correo.example.org: es el nombre de correo-ejemplo, pero no se le ve ningún puerto con TLS',
                      inventario.lee().fuera['certificados'])

    def test_un_nombre_con_tildes(self):
        """Los nombres con tildes o eñes van en punycode, como los buscan el DNS y los plugins: la URL, el
        certificado que la cubre y uno que solo tiene un nombre así (que no es un comodín)."""
        from aplicaciones.models import Aplicacion
        from certificados.models import Certificado
        caduca = date.today() + timedelta(days=100)
        compania = Certificado.objects.create(nombre_comun='Compañía.example.org', caducidad=caduca)
        Certificado.objects.create(nombre_comun='ñandú.example.org', caducidad=caduca)
        Aplicacion.objects.create(nombre='Compañía', estado='produccion', url='https://compañía.example.org/intranet/')
        x = inventario.lee(raiz='http://testserver')
        web = {e.direccion: e for e in x.equipos}
        s = servicios(x, web['xn--compaa-7va5a.example.org'].nombre)
        self.assertEqual(s['HTTPS /intranet/'].orden, 'inv-web-tls!xn--compaa-7va5a.example.org!443!/intranet/')
        self.assertEqual(s['Certificado'].url_notas,
                         'http://testserver' + reverse('certificados:certificado', args=[compania.pk]))
        self.assertEqual(ordenes(x, web['xn--and-6ma2c.example.org'].nombre),
                         {'Certificado': 'inv-certificado!xn--and-6ma2c.example.org!$HOSTADDRESS$!443'})
        self.assertNotIn('Compañía: no se entiende la URL', x.fuera['urls'])
        self.assertEqual(x.fuera['certificados'], ['*.example.com: comodín sin ningún equipo ni web donde mirarlo'])

    def test_el_que_se_renueva_solo_y_el_que_lo_sustituye(self):
        from certificados.models import Certificado
        nuevo = Certificado.objects.create(nombre_comun='correo.example.org', renovacion='automatica',
                                           caducidad=date.today() + timedelta(days=300))
        x = inventario.lee(raiz='http://testserver')
        s = self.certificados(x)['inv-web-correo.example.org', 'Certificado']
        self.assertEqual(s.plantilla, 'inv-plantilla-certificado-auto')
        self.assertEqual(s.url_notas, 'http://testserver' + reverse('certificados:certificado', args=[nuevo.pk]))


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class SNMP(ConLaRedDeEjemplo):
    def test_las_ordenes_con_sus_macros(self):
        self.assertEqual({s.equipo: s.orden for s in self.x.servicios if s.tipo == 'snmp'}, {
            'inv-fw-ejemplo': 'inv-snmp-v2c!$HOSTADDRESS$!161!$USER201$',
            'inv-sw-cpd-1': 'inv-snmp-v2c!$HOSTADDRESS$!161!$USER201$',
            'inv-sw-cpd-3': 'inv-snmp-v2c!$HOSTADDRESS$!161!$USER201$',
            'inv-impresora-ejemplo': 'inv-snmp-v2c!$HOSTADDRESS$!161!$USER201$',
            'inv-sw-cpd-2': 'inv-snmp-v3-priv!$HOSTADDRESS$!161!$USER204$!SHA-256!$USER205$!AES-256-C!$USER206$'})
        self.assertEqual([(m.numero, m.que) for m in self.x.macros], [
            (201, 'la comunidad del perfil «Perfil de ejemplo v2c» (SNMP v2c)'),
            (204, 'el usuario del perfil «Perfil de ejemplo v3» (SNMP v3)'),
            (205, 'la clave de autenticación del perfil «Perfil de ejemplo v3» (SNMP v3, SHA-256)'),
            (206, 'la clave de cifrado del perfil «Perfil de ejemplo v3» (SNMP v3, AES-256-C)')])
        s = servicios(self.x, 'inv-sw-cpd-2')['SNMP']
        self.assertEqual((s.plantilla, s.grupos), ('inv-plantilla-snmp', ['inv-snmp']))

    def test_sin_autenticacion_y_sin_cifrado(self):
        from descubrimiento.models import PerfilAcceso
        sin_nada = PerfilAcceso.objects.create(nombre='Perfil sin autenticación', tipo='snmp_v3', usuario=USUARIO_V3,
                                               puerto=1161)
        solo_md5 = PerfilAcceso(nombre='Perfil solo con MD5', tipo='snmp_v3', usuario=USUARIO_V3, autenticacion='MD5')
        solo_md5.pon('clave_autenticacion', DE_AUTENTICACION)
        solo_md5.save()
        for nombre, perfil in (('gestion-ejemplo', sin_nada), ('dns-ejemplo', solo_md5)):
            self.d[nombre].perfil_de_acceso = perfil
            self.d[nombre].save()
        x = inventario.lee()
        self.assertEqual(ordenes(x, 'inv-gestion-ejemplo')['SNMP'], 'inv-snmp-v3!$HOSTADDRESS$!1161!$USER210$')
        self.assertEqual(ordenes(x, 'inv-dns-ejemplo')['SNMP'],
                         'inv-snmp-v3-auth!$HOSTADDRESS$!161!$USER213$!MD5!$USER214$')
        self.assertEqual([m.numero for m in x.macros], [201, 204, 205, 206, 210, 213, 214])

    def test_una_ipv6(self):
        """check_snmp le pone el puerto detrás de la IP: una IPv6, entre corchetes («[2001:db8::50]:161»; sin ellos,
        «2001:db8::50:161» es otra IPv6)."""
        from red.models import DireccionIP
        m = self.d['gestion-ejemplo']
        DireccionIP.objects.filter(pk=m.ip_principal_id).update(direccion=inet('2001:db8::50/64'))
        m.refresh_from_db()         # su perfil, en la IP de ahora: su destino confirmado (si no, Nagios no la lee)
        m.perfil_de_acceso = self.d['v2c']
        m.save()
        x = inventario.lee()
        self.assertEqual(equipo(x, 'inv-gestion-ejemplo').direccion, '2001:db8::50')
        self.assertEqual(ordenes(x, 'inv-gestion-ejemplo')['SNMP'], 'inv-snmp-v2c![$HOSTADDRESS$]!161!$USER201$')
        self.assertIn("/check_snmp -H '$ARG1$' -p $ARG2$ ", dict(tablas.COMANDOS)['inv-snmp-v2c'])
        lee_cfg(escribe.ficheros(x))

    def test_los_que_no_se_pueden_usar(self):
        from descubrimiento.models import PerfilAcceso
        sin_autenticacion = PerfilAcceso.objects.create(nombre='Perfil con cifrado y sin autenticación', tipo='snmp_v3',
                                                        usuario=USUARIO_V3, cifrado='AES')
        self.d['gestion-ejemplo'].perfil_de_acceso = sin_autenticacion
        self.d['gestion-ejemplo'].save()
        sobran = [PerfilAcceso.objects.create(nombre=f'Perfil de ejemplo {i}', tipo='snmp_v2c') for i in range(15)]
        self.d['dns-ejemplo'].perfil_de_acceso = sobran[-1]         # el 19º
        self.d['dns-ejemplo'].save()
        x = inventario.lee()
        self.assertEqual(x.fuera['perfiles'], ['Perfil con cifrado y sin autenticación: cifrado sin autenticación',
                                               'Perfil de ejemplo 14: no caben más de 18 perfiles SNMP (cuentan '
                                               'todos, también los que no usa ninguna máquina): borra los que no uses '
                                               'y vuelve a guardar este para que reciba sus macros',
                                               'Perfil de ejemplo 3DES: cifrado 3DES, que check_snmp no admite'])
        self.assertFalse({'inv-sw-planta-1', 'inv-gestion-ejemplo', 'inv-dns-ejemplo'}
                         & {s.equipo for s in x.servicios if s.tipo == 'snmp'})

    def test_cuando_queda_un_sitio_libre(self):
        """Con dos perfiles en uso sin macros y un sitio libre (se borró otro): uno puede recibirlas al guardarlo y el
        otro no cabe."""
        from descubrimiento.models import PerfilAcceso
        nuevos = []
        while sum(p.macro_nagios is None for p in nuevos) < 2:
            nuevos.append(PerfilAcceso.objects.create(nombre=f'Perfil lleno {len(nuevos)}', tipo='snmp_v2c'))
        sin = nuevos[-2:]
        for maquina, perfil in (('dns-ejemplo', sin[0]), ('ldap-ejemplo', sin[1])):
            self.d[maquina].perfil_de_acceso = perfil
            self.d[maquina].save()
        nuevos[0].delete()
        perfiles = inventario.lee().fuera['perfiles']
        self.assertIn(f'{sin[0].nombre}: sin sus macros de Nagios: vuelve a guardar el perfil para que las reciba',
                      perfiles)
        self.assertIn(f'{sin[1].nombre}: no caben más de 18 perfiles SNMP (cuentan todos, también los que no usa '
                      'ninguna máquina): borra los que no uses y vuelve a guardar este para que reciba sus macros',
                      perfiles)

    def test_borrar_o_cambiar_un_perfil_no_mueve_las_macros_de_los_demas(self):
        """Cada perfil SNMP guarda su primera macro (PerfilAcceso.macro_nagios): pasar uno a la API o borrarlo no
        cambia las de los demás (si no, la clave de un perfil iría a los equipos de otro), y uno nuevo recibe una sin
        estrenar antes que las que dejaron libres los otros."""
        from descubrimiento.models import PerfilAcceso
        nuevo = PerfilAcceso.objects.create(nombre='Perfil de ejemplo nuevo', tipo='snmp_v2c')
        self.assertEqual(nuevo.macro_nagios, 210)
        self.d['gestion-ejemplo'].perfil_de_acceso = nuevo
        self.d['gestion-ejemplo'].save()
        v3 = PerfilAcceso.objects.get(pk=self.d['v3'].pk)
        v3.tipo = 'panos'
        v3.save()
        self.assertIsNone(PerfilAcceso.objects.get(pk=v3.pk).macro_nagios)
        PerfilAcceso.objects.filter(pk=self.d['3des'].pk).delete()
        x = inventario.lee()
        self.assertEqual(ordenes(x, 'inv-gestion-ejemplo')['SNMP'], 'inv-snmp-v2c!$HOSTADDRESS$!161!$USER210$')
        self.assertEqual(ordenes(x, 'inv-fw-ejemplo')['SNMP'], 'inv-snmp-v2c!$HOSTADDRESS$!161!$USER201$')
        self.assertEqual([m.numero for m in x.macros], [201, 210])
        otro = PerfilAcceso.objects.create(nombre='Perfil de ejemplo otro', tipo='snmp_v3', usuario=USUARIO_V3)
        self.assertEqual(otro.macro_nagios, 213)
        # de v3 a v2c sigue siendo SNMP: la conserva
        otro.tipo = 'snmp_v2c'
        otro.save()
        self.assertEqual(PerfilAcceso.objects.get(pk=otro.pk).macro_nagios, 213)

    def test_sin_macros_sin_estrenar_recibe_una_libre(self):
        from descubrimiento.models import PerfilAcceso
        # la 201, la 204 y la 207 son de los tres perfiles SNMP del ejemplo: estos llegan hasta la 252 (18 perfiles)
        resto = [PerfilAcceso.objects.create(nombre=f'Perfil de ejemplo {i}', tipo='snmp_v2c') for i in range(15)]
        self.assertEqual(resto[-1].macro_nagios, 252)
        resto[0].delete()       # deja libre la 210
        self.assertEqual(PerfilAcceso.objects.create(nombre='Perfil de ejemplo nuevo', tipo='snmp_v2c').macro_nagios,
                         210)
        self.assertIsNone(PerfilAcceso.objects.create(nombre='Perfil de ejemplo que sobra',
                                                      tipo='snmp_v2c').macro_nagios)

    def test_un_perfil_que_se_guardo_sin_sus_macros(self):
        """El que se guardó sin ella (con los contenedores sin actualizar, mientras se migraba la base) no se exporta:
        dice cómo arreglarlo."""
        from descubrimiento.models import PerfilAcceso
        PerfilAcceso.objects.filter(pk=self.d['v3'].pk).update(macro_nagios=None)
        x = inventario.lee()
        self.assertIn('Perfil de ejemplo v3: sin sus macros de Nagios: vuelve a guardar el perfil para que las reciba',
                      x.fuera['perfiles'])
        self.assertNotIn('inv-sw-cpd-2', {s.equipo for s in x.servicios if s.tipo == 'snmp'})

    def test_la_migracion_da_a_los_perfiles_las_macros_de_siempre(self):
        """La migración que añade PerfilAcceso.macro_nagios da a los perfiles SNMP que ya hay el número que les daba
        la exportación (por el orden en que se crearon), con las mismas constantes."""
        import importlib
        from descubrimiento.models import PerfilAcceso
        migracion = importlib.import_module('descubrimiento.migrations.0005_perfil_macro_nagios')
        PerfilAcceso.objects.update(macro_nagios=None)
        migracion.da_las_macros(apps, None)
        self.assertEqual(dict(PerfilAcceso.objects.values_list('nombre', 'macro_nagios')), {
            'Perfil de ejemplo de API': None, 'Perfil de ejemplo v2c': 201, 'Perfil de ejemplo v3': 204,
            'Perfil de ejemplo 3DES': 207})
        self.assertEqual((migracion.PRIMERA, migracion.POR_PERFIL, migracion.MAXIMO),
                         (tablas.PRIMERA_MACRO, tablas.MACROS_POR_PERFIL, tablas.MAX_PERFILES))

    def test_la_lectura_que_falla_se_revisa(self):
        self.assertEqual(self.x.revisa['snmp_falla'], ['sw-cpd-3'])
        self.assertNotIn('Sin respuesta de prueba', str(self.x))

    def test_sin_snmp_si_su_destino_esta_por_confirmar(self):
        """Si su IP principal ha cambiado sin la administración (descubrimiento/probar.destino_por_confirmar), Nagios
        tampoco le manda la comunidad ni las claves: sale en «Revisa» hasta que se confirme."""
        from red.models import DireccionIP
        m = self.d['sw-cpd-1']
        self.assertEqual(self.x.revisa.get('snmp_por_confirmar', []), [])
        self.assertIn('SNMP', ordenes(self.x, 'inv-sw-cpd-1'))
        DireccionIP.objects.filter(pk=m.ip_principal_id).update(direccion=inet('192.0.2.99/24'))
        x = inventario.lee()
        self.assertNotIn('SNMP', ordenes(x, 'inv-sw-cpd-1'))
        self.assertEqual(x.revisa['snmp_por_confirmar'], ['sw-cpd-1'])
        self.assertIn('Sin SNMP porque ha cambiado adónde se leen y no lo ha confirmado la administración (1): se '
                      'confirma en Lecturas SNMP, «Destinos por confirmar».\n  - sw-cpd-1',
                      escribe.leeme(x, CUANDO))

    def test_sin_snmp_si_con_ip_dinamica_nagios_la_mira_por_un_nombre(self):
        """Con su IP principal dinámica, Nagios la mira por un nombre (el DNS de la IP o el de la máquina) que cambia
        quien edita la máquina o la IP, y que no es el destino confirmado (su IP): sin SNMP, y en «Revisa». La IP
        sigue siendo la misma (destino_por_confirmar no ve nada)."""
        from descubrimiento.probar import destino_por_confirmar
        from maquinas.models import Maquina
        from red.models import DireccionIP
        m = self.d['sw-cpd-1']
        self.assertIn('SNMP', ordenes(self.x, 'inv-sw-cpd-1'))
        for nombre_dns, nombre in (('atacante.example.org', 'sw-cpd-1'), ('', 'atacante.example.org')):
            with self.subTest(nombre_dns=nombre_dns, nombre=nombre):
                DireccionIP.objects.filter(pk=m.ip_principal_id).update(estado='dhcp', nombre_dns=nombre_dns)
                Maquina.objects.filter(pk=m.pk).update(nombre=nombre)
                self.assertIsNone(destino_por_confirmar(Maquina.objects.get(pk=m.pk)))
                x = inventario.lee()
                e = next(e for e in x.equipos if e.maquina == m.pk)
                self.assertEqual(e.direccion, 'atacante.example.org')
                self.assertEqual(ordenes(x, e.nombre, 'snmp'), {})
                self.assertEqual(x.revisa['snmp_por_confirmar'],
                                 [f'{nombre} (con IP dinámica, Nagios la mira por atacante.example.org)'])
                self.assertIn(f'«Destinos por confirmar».\n  - {nombre} (con IP dinámica, Nagios la mira por '
                              'atacante.example.org)', escribe.leeme(x, CUANDO))
                # las demás, con su destino confirmado, siguen con su SNMP
                self.assertIn('SNMP', ordenes(x, 'inv-sw-cpd-3'))
        # dinámica sin nombre: Nagios la mira por la IP, la confirmada, y lleva su SNMP
        DireccionIP.objects.filter(pk=m.ip_principal_id).update(estado='dhcp', nombre_dns='')
        Maquina.objects.filter(pk=m.pk).update(nombre='sw-cpd-1')
        x = inventario.lee()
        self.assertEqual(equipo(x, 'inv-sw-cpd-1').direccion, '192.0.2.2')
        self.assertEqual(ordenes(x, 'inv-sw-cpd-1', 'snmp'), {'SNMP': 'inv-snmp-v2c!$HOSTADDRESS$!161!$USER201$'})
        self.assertEqual(x.revisa.get('snmp_por_confirmar', []), [])

    def test_sin_leer_las_claves(self):
        from descubrimiento.models import PerfilAcceso
        with mock.patch.object(PerfilAcceso, 'lee', side_effect=AssertionError), \
                CaptureQueriesContext(connection) as consultas:
            x = inventario.lee(servidor=self.d['srv-nagios'])
            datos = escribe.comprimido(x, CUANDO)
        sql = '\n'.join(c['sql'] for c in consultas.captured_queries)
        for columna in ('comunidad', 'clave_autenticacion', 'clave_cifrado', 'clave_api', 'usuario'):
            self.assertNotRegex(sql, rf'"descubrimiento_perfilacceso"\."{columna}"')
        # ni las claves ni como están guardadas (cifradas)
        cifradas = [c for fila in PerfilAcceso.objects.values_list('comunidad', 'clave_autenticacion', 'clave_cifrado')
                    for c in fila if c]
        self.assertEqual(len(cifradas), 5)
        todo = str(x) + '\n'.join(descomprime(datos).values())
        for secreto in (COMUNIDAD, USUARIO_V3, DE_AUTENTICACION, DE_CIFRADO, *cifradas):
            self.assertNotIn(secreto, todo)

    def test_las_macros_en_el_leeme_y_en_las_ordenes(self):
        textos = escribe.ficheros(self.x)
        leeme = escribe.leeme(self.x, CUANDO)
        for n, que in ((201, 'la comunidad del perfil «Perfil de ejemplo v2c» (SNMP v2c)'),
                       (206, 'la clave de cifrado del perfil «Perfil de ejemplo v3» (SNMP v3, AES-256-C)')):
            self.assertIn(f'\n#   $USER{n}$: {que}\n', textos['01-comandos.cfg'])
            self.assertIn(f'\n  $USER{n}$  {que}\n', leeme)
        self.assertIn('Perfiles SNMP que no se pueden usar (1):\n'
                      '  - Perfil de ejemplo 3DES: cifrado 3DES, que check_snmp no admite\n', leeme)


def red(nodos, transito=(), wifi=(), anfitrion=None, enlaces=(), visto_en=None):
    return padres.Red(nodos=set(nodos), transito=set(transito), wifi=set(wifi), anfitrion=anfitrion or {},
                      enlaces=list(enlaces), visto_en=visto_en or {})


class LosPadres(SimpleTestCase):
    """padres.py, con pk inventadas: 1-9 de tránsito (switches, routers...), 20-29 puntos de acceso, el resto, otras."""

    def test_de_quien_cuelga_cada_una(self):
        r = red(range(1, 60), transito=range(1, 10), wifi=[20, 21], anfitrion={41: 40},
                enlaces=[(40, 3), (40, 2), (21, 5), (42, 20)], visto_en={40: 7, 43: 8, 44: 50, 20: 6, 21: 20})
        self.assertEqual(padres.candidatos(r, 41), [40])           # la virtual, de su anfitrión
        self.assertEqual(padres.candidatos(r, 40), [2, 3])         # sus enlaces con equipos de red, antes que su MAC
        self.assertEqual(padres.candidatos(r, 43), [8])            # el switch que ve su MAC
        self.assertEqual(padres.candidatos(r, 44), [])             # su MAC la ve uno que no es de red
        self.assertEqual(padres.candidatos(r, 42), [20])           # un punto de acceso sí es de red
        # pero un punto de acceso solo cuelga de uno de tránsito (no del otro punto de acceso que ve su MAC)
        self.assertEqual(padres.candidatos(r, 20), [6])
        self.assertEqual(padres.candidatos(r, 21), [5])

    def test_un_radioenlace(self):
        """Dos puntos de acceso enlazados entre sí (un puente entre dos edificios) son de tránsito: desde el servidor
        (50), 2 -> AP 20 -> AP 21 -> 3, y lo que cuelga del switch del otro lado (40) o del AP (41), detrás."""
        enlaces = [(50, 2), (2, 20), (20, 21), (21, 3), (40, 3), (41, 21)]
        r = red(range(1, 60), transito=[2, 3], wifi=[20, 21, 22], enlaces=enlaces)
        self.assertEqual((r.transito, r.wifi), ({2, 3, 20, 21}, {22}))
        crudos, estado, sin_camino = padres.calcula(r, 50)
        self.assertEqual((estado, sin_camino), ('con-servidor', set()))
        self.assertEqual({n: crudos[n] for n in (2, 20, 21, 3, 40, 41)},
                         {2: [], 20: [2], 21: [20], 3: [21], 40: [3], 41: [21]})
        # sin servidor no se sabe por qué lado entra el tráfico: los del radioenlace, como los switches, sin padres
        crudos, estado, _ = padres.calcula(red(range(1, 60), transito=[2, 3], wifi=[20, 21], enlaces=enlaces), None)
        self.assertEqual((estado, {n: crudos[n] for n in (2, 20, 21, 3, 40, 41)}),
                         ('sin-servidor', {2: [], 20: [], 21: [], 3: [], 40: [3], 41: [21]}))

    def test_un_cortafuegos_virtual(self):
        """Uno de tránsito virtual (4, en el hipervisor 30) sin camino hasta el servidor, o sin servidor, cuelga de
        su anfitrión."""
        r = red(range(1, 60), transito=[2, 4], anfitrion={4: 30}, enlaces=[(50, 2), (30, 2)])
        crudos, estado, sin_camino = padres.calcula(r, 50)
        self.assertEqual((estado, crudos[4], crudos[30], sin_camino), ('con-servidor', [30], [2], set()))
        crudos, estado, sin_camino = padres.calcula(r, None)
        self.assertEqual((estado, crudos[4], crudos[30], sin_camino), ('sin-servidor', [30], [2], set()))
        crudos, estado, _ = padres.calcula(r, 55)
        self.assertEqual((estado, crudos[4]), ('no-conectado', [30]))
        # con un camino, el de siempre (no el anfitrión)
        r = red(range(1, 60), transito=[2, 4], anfitrion={4: 30}, enlaces=[(50, 2), (30, 2), (2, 4)])
        self.assertEqual(padres.calcula(r, 50)[0][4], [2])

    def test_desde_el_servidor(self):
        # 50 (el servidor) -> 1 -> 2 y 3 -> 4 (por los dos) -> 5; 6 suelto
        r = red(range(1, 60), transito=range(1, 7), enlaces=[(50, 1), (1, 2), (1, 3), (2, 4), (3, 4), (4, 5)],
                visto_en={51: 4})
        crudos, estado, sin_camino = padres.calcula(r, 50)
        self.assertEqual(estado, 'con-servidor')
        self.assertEqual({n: crudos[n] for n in range(1, 7)}, {1: [], 2: [1], 3: [1], 4: [2, 3], 5: [4], 6: []})
        self.assertEqual((crudos[50], crudos[51], sin_camino), ([], [4], {6}))

    def test_el_servidor_es_de_red_o_una_virtual(self):
        r = red(range(1, 60), transito=range(1, 7), enlaces=[(1, 2), (2, 3), (3, 1)])
        crudos, estado, _ = padres.calcula(r, 1)
        self.assertEqual((estado, crudos[1], crudos[2], crudos[3]), ('con-servidor', [], [], []))
        # una virtual en un anfitrión enchufado al 2: se sube hasta él
        r = red(range(1, 60), transito=range(1, 7), anfitrion={51: 50}, enlaces=[(50, 2), (2, 3), (3, 4)])
        crudos, estado, _ = padres.calcula(r, 51)
        self.assertEqual((estado, crudos[2], crudos[3], crudos[4], crudos[51]), ('con-servidor', [], [2], [3], []))

    def test_sin_servidor_o_sin_saber_donde_esta(self):
        r = red(range(1, 60), transito=range(1, 7), enlaces=[(1, 2), (2, 3), (40, 2)])
        crudos, estado, _ = padres.calcula(r, None)
        self.assertEqual((estado, crudos[2], crudos[3], crudos[40]), ('sin-servidor', [], [], [2]))
        crudos, estado, _ = padres.calcula(r, 55)
        self.assertEqual((estado, crudos[2], crudos[3], crudos[40], crudos[55]), ('no-conectado', [], [], [2], []))

    def test_los_que_no_se_exportan(self):
        # 3 no se exporta: sus hijos cuelgan de sus padres; 7 y 8 se cuelgan el uno del otro
        crudos = {1: [], 2: [1], 3: [2], 4: [3], 5: [3, 2], 6: [6], 7: [8], 8: [7], 9: [8]}
        self.assertEqual(padres.resuelve(crudos, {1, 2, 4, 5, 6, 9}),
                         {1: [], 2: [1], 4: [2], 5: [2], 6: [], 9: []})

    def test_sin_ciclos(self):
        de_cada_uno, quitados = padres.sin_ciclos({'inv-vm-a': ['inv-vm-b'], 'inv-vm-b': ['inv-vm-a'],
                                                   'inv-sw-1': [], 'inv-pc': ['inv-sw-1', 'inv-vm-a']})
        self.assertEqual(de_cada_uno, {'inv-vm-a': ['inv-vm-b'], 'inv-vm-b': [], 'inv-sw-1': [],
                                       'inv-pc': ['inv-sw-1', 'inv-vm-a']})
        self.assertEqual(quitados, [('inv-vm-b', 'inv-vm-a')])


class LosPadresConLaBase(ConLaRedDeEjemplo):
    def padres(self, x=None):
        return {e.nombre: e.padres for e in (x or self.x).equipos}

    def test_desde_el_servidor_de_nagios(self):
        p = self.padres()
        self.assertEqual(self.x.padres_de_red, 'con-servidor')
        self.assertEqual({n: p[f'inv-{n}'] for n in (
            'srv-nagios', 'sw-cpd-1', 'sw-cpd-2', 'sw-cpd-3', 'fw-ejemplo', 'sw-planta-1', 'servidor-ejemplo',
            'vm-ejemplo', 'hv-ejemplo', 'camara-ejemplo', 'impresora-ejemplo', 'ap-ejemplo')} | {
            'pc-ejemplo-01': p[self.pc]}, {
            'srv-nagios': [], 'sw-cpd-1': [], 'sw-cpd-2': ['inv-sw-cpd-1'], 'sw-cpd-3': ['inv-sw-cpd-1'],
            'fw-ejemplo': ['inv-sw-cpd-1'], 'sw-planta-1': ['inv-sw-cpd-2', 'inv-sw-cpd-3'],
            # su MAC en un puerto del sw-cpd-2 (no en el uplink del sw-cpd-1, que es más reciente)
            'servidor-ejemplo': ['inv-sw-cpd-2'],
            'vm-ejemplo': ['inv-hv-ejemplo'], 'hv-ejemplo': ['inv-sw-cpd-3'],
            # la ve sw-sin-ip, que no se exporta: cuelga del padre de este
            'camara-ejemplo': ['inv-sw-planta-1'], 'impresora-ejemplo': ['inv-sw-planta-1'],
            'ap-ejemplo': ['inv-sw-planta-1'],
            # solo la tabla ARP del cortafuegos: no
            'pc-ejemplo-01': []})
        self.assertEqual(self.x.cuentas['red_sin_camino'], 0)

    def test_sin_servidor(self):
        x = inventario.lee()
        p = self.padres(x)
        self.assertEqual(x.padres_de_red, 'sin-servidor')
        self.assertEqual({n: p[f'inv-{n}'] for n in ('sw-cpd-2', 'sw-planta-1', 'fw-ejemplo', 'servidor-ejemplo')},
                         {'sw-cpd-2': [], 'sw-planta-1': [], 'fw-ejemplo': [], 'servidor-ejemplo': ['inv-sw-cpd-2']})

    def test_un_servidor_que_no_esta_conectado(self):
        x = inventario.lee(servidor=self.d['dns-ejemplo'])
        self.assertEqual((x.padres_de_red, self.padres(x)['inv-sw-cpd-2']), ('no-conectado', []))

    def test_dos_virtuales_que_se_alojan_la_una_a_la_otra(self):
        from maquinas.models import Maquina
        a, b = self.d['vm-ejemplo'], self.d['dns-ejemplo']
        Maquina.objects.filter(pk=b.pk).update(tipo='virtual', host=a)
        Maquina.objects.filter(pk=a.pk).update(host=b)
        x = inventario.lee(servidor=self.d['srv-nagios'])
        p = self.padres(x)
        self.assertEqual((p['inv-dns-ejemplo'], p['inv-vm-ejemplo']), (['inv-vm-ejemplo'], []))
        self.assertEqual(x.revisa['ciclos'], ['inv-vm-ejemplo ya no cuelga de inv-dns-ejemplo'])

    def test_cada_padre_es_un_equipo_que_se_exporta(self):
        maquinas = {e.nombre for e in self.x.equipos if e.maquina is not None}
        for e in self.x.equipos:
            self.assertLessEqual(set(e.padres), maquinas, e.nombre)


class LaSalida(ConLaRedDeEjemplo):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.datos = escribe.comprimido(cls.x, CUANDO)
        cls.textos = descomprime(cls.datos)
        cls.cfg = {n: t for n, t in cls.textos.items() if n.endswith('.cfg')}

    def test_el_zip(self):
        with zipfile.ZipFile(io.BytesIO(self.datos)) as z:
            carpeta, *ficheros = z.infolist()
        # la carpeta, con sus permisos: si no, unzip la crea con la umask de quien lo descomprime
        self.assertEqual((carpeta.filename, carpeta.is_dir(), carpeta.external_attr >> 16, carpeta.date_time),
                         ('inventario/', True, 0o40755, (2026, 12, 10, 9, 30, 14)))
        self.assertEqual([f.filename for f in ficheros],
                         ['inventario/LEEME.txt', 'inventario/00-plantillas.cfg', 'inventario/01-comandos.cfg',
                          'inventario/02-grupos-de-equipos.cfg', 'inventario/03-equipos.cfg',
                          'inventario/04-servicios.cfg', 'inventario/05-grupos-de-servicios.cfg'])
        for f in ficheros:
            self.assertEqual((f.date_time, f.external_attr >> 16, f.compress_type),
                             ((2026, 12, 10, 9, 30, 14), 0o644, zipfile.ZIP_DEFLATED))
        self.assertEqual(escribe.nombre_del_zip(CUANDO), 'nagios_20261210-0930.zip')

    @skipUnless(shutil.which('unzip'), 'sin unzip')
    def test_con_una_umask_estricta_se_puede_leer(self):
        """Descomprimido por root con umask 027 (o 077), la carpeta y los ficheros los puede leer Nagios, que no corre
        como root."""
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'n.zip').write_bytes(self.datos)
            for umask in ('027', '077'):
                with self.subTest(umask):
                    subprocess.run(['sh', '-c', f'umask {umask} && unzip -qo n.zip -d {umask}'], cwd=d, check=True)
                    carpeta = Path(d, umask, escribe.CARPETA)
                    self.assertEqual(stat.S_IMODE(carpeta.stat().st_mode), 0o755)
                    for f in carpeta.iterdir():
                        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o644, f.name)

    def test_texto_de_unix(self):
        for nombre, texto in self.textos.items():
            with self.subTest(nombre):
                self.assertNotIn('\r', texto)
                self.assertTrue(texto.endswith('\n') and not texto.endswith('\n\n'))
                self.assertNotRegex(texto, re.compile(r' $', re.M))

    def test_las_cabeceras(self):
        for nombre, que in escribe.FICHEROS:
            self.assertTrue(self.textos[nombre].startswith(
                f'# Generado por el inventario: {que}.\n'
                '# No lo cambies a mano: cada exportación lo sustituye entero.\n\n'), nombre)

    def test_dos_exportaciones_dan_lo_mismo(self):
        otra = inventario.lee(servidor=self.d['srv-nagios'], raiz='http://testserver')
        self.assertEqual(escribe.comprimido(otra, CUANDO), self.datos)

    def test_nagios_lo_puede_leer(self):
        o = lee_cfg(self.cfg)
        self.assertEqual({tipo: len(lista) for tipo, lista in o.items()},
                         {'timeperiod': 1, 'contactgroup': 1, 'host': 27, 'service': 33, 'command': 32,
                          'hostgroup': 17, 'servicegroup': 9})
        self.assertEqual([c['command_name'] for c in o['command']], [n for n, _ in tablas.COMANDOS])
        raro = de_tipo(o, 'host', 'inv-servidor-ejemplo-n-raro-x-y-z-w')
        self.assertEqual(raro['display_name'], 'servidor-ejemplo ñ raro x y z w')
        ldap = de_tipo(o, 'host', 'inv-ldap-ejemplo')
        self.assertEqual((ldap['check_command'], ldap['_PUERTO']), ('inv-vivo-tcp', '389'))
        # un puesto: sin avisos por su plantilla, sin nada más
        pc = de_tipo(o, 'host', self.pc)
        self.assertEqual((pc['use'], 'notifications_enabled' in pc), ('inv-plantilla-puesto', False))
        self.assertEqual(de_tipo(o, 'hostgroup', 'inv-equipos-de-red'),
                         {'hostgroup_name': 'inv-equipos-de-red', 'alias': 'Equipos de red',
                          'hostgroup_members': 'inv-cortafuegos,inv-puntos-de-acceso,inv-switches'})
        self.assertEqual(de_tipo(o, 'host', 'inv-web-203.0.113.10')['action_url'],
                         'https://203.0.113.10:8443/panel%3Ba%21b%24c')

    def test_cada_objeto_como_va(self):
        maquina = reverse('maquinas:maquina', args=[self.d['sw-planta-1'].pk])
        self.assertIn(f'''
define host {{
    use                     inv-plantilla-equipo
    host_name               inv-sw-planta-1
    display_name            sw-planta-1
    alias                   sw-planta-1 · Switch · Oficina norte
    address                 192.0.2.4
    parents                 inv-sw-cpd-2,inv-sw-cpd-3
    hostgroups              inv-sede-oficina-norte,inv-switches
    notes_url               http://testserver{maquina}
}}
''', self.textos['03-equipos.cfg'])
        aplicacion = reverse('aplicaciones:aplicacion', args=[self.d['Portal'].pk])
        self.assertIn(f'''
define host {{
    use                     inv-plantilla-web
    host_name               inv-web-portal.example.org
    display_name            portal.example.org
    alias                   portal.example.org · web de Portal
    address                 portal.example.org
    hostgroups              inv-webs
    notifications_enabled   0
    notes                   Aplicaciones: Portal en pruebas
    notes_url               http://testserver{aplicacion}
    action_url              https://portal.example.org/
    _PUERTO                 443
}}
''', self.textos['03-equipos.cfg'])
        self.assertIn(f'''
define service {{
    use                     inv-plantilla-servicio
    host_name               inv-web-portal.example.org
    service_description     HTTPS /
    check_command           inv-web-tls!portal.example.org!443!/
    servicegroups           inv-app-portal,inv-urls
    notifications_enabled   0
    notes_url               http://testserver{aplicacion}
}}
''', self.textos['04-servicios.cfg'])
        self.assertIn('''
define servicegroup {
    servicegroup_name       inv-app-portal
    alias                   Aplicación Portal
}
''', self.textos['05-grupos-de-servicios.cfg'])
        self.assertIn('''
define host {
    name                    inv-plantilla-puesto
    use                     inv-plantilla-equipo
    check_interval          15
    notifications_enabled   0
    register                0
}
''', self.textos['00-plantillas.cfg'])

    def test_los_argumentos_sin_comillas(self):
        """Lo que va sin comillas en la línea de una orden (y la address de cada equipo) no lleva nada que la shell
        interprete: solo letras sin tildes, cifras, «.», «_», «:» y «-», o $HOSTADDRESS$."""
        o = lee_cfg(self.cfg)
        comandos = {c['command_name']: c['command_line'] for c in o['command']}
        for s in o['service']:
            if s.get('register') == '0':
                continue
            comando, *args = re.split(r'(?<!\\)!', s['check_command'])
            for n, a in enumerate(args, 1):
                if f"'$ARG{n}$'" not in comandos[comando]:
                    with self.subTest(orden=s['check_command'], argumento=n):
                        self.assertRegex(a, r'^([A-Za-z0-9._:-]+|\$HOSTADDRESS\$)$')
        for h in o['host']:
            if h.get('register') != '0':
                self.assertRegex(h['address'], r'^[A-Za-z0-9._:-]+$')

    def test_sin_usuario_ni_consulta(self):
        for nombre, texto in self.textos.items():
            for no in ('usuario-de-prueba', 'clave-de-prueba', 'x=1', 'arriba'):
                self.assertNotIn(no, texto, nombre)
        for nombre, texto in self.cfg.items():
            self.assertNotIn('?', texto, nombre)

    def test_el_leeme(self):
        leeme = self.textos['LEEME.txt']
        self.assertEqual(re.findall(r'^(.+)\n[-=]+$', leeme, re.M),
                         ['Configuración de Nagios del inventario', 'Qué lleva', 'Ficheros', 'Instalarlo',
                          'Las claves (resource.cfg)', 'Cómo se vigila cada cosa', 'Padres', 'Lo que no va', 'Revisa',
                          'Actualizarlo', 'check_http y check_curl'])
        for trozo in (
                'Exportada el 10/12/2026 a las 09:30 desde http://testserver.\n',
                '($HOSTALIAS$, $HOSTNOTES$, $HOSTACTIONURL$...), ponlos entre comillas dobles.\n',
                '- 24 equipos: 19 máquinas y 5 webs.\n- 29 servicios: 13 puertos, 4 URL, 7 certificados y 5 SNMP.\n'
                '- 17 grupos de equipos y 9 grupos de servicios.\n',
                '- 03-equipos.cfg: los equipos (hosts): las máquinas y las webs.\n',
                '     sudo unzip nagios_20261210-0930.zip -d /etc/nagios4/\n',
                '     sudo apt install monitoring-plugins-basic monitoring-plugins-standard snmp bind9-dnsutils\n',
                '     sudo -u nagios nagios4 -v /etc/nagios4/nagios.cfg\n',
                '    sudo chown root:naemon /etc/naemon/resource.cfg && sudo chmod 640 /etc/naemon/resource.cfg\n',
                '  /proc montado con hidepid=invisible.\n',
                'Si tu navegador le cambió el nombre al .zip al bajarlo, usa el que tenga',
                '  $USER201$  la comunidad del perfil «Perfil de ejemplo v2c» (SNMP v2c)\n',
                '    22 SSH: check_ssh\n',
                'Si la URL lleva usuario (la web pide entrar), bien\n  también con 401, y crítico con cualquier otra '
                'respuesta.',
                '  Avisan de caído y de recuperado, no de inalcanzable (lo que queda detrás de un equipo caído: ver '
                '«Padres»).\n',
                '    80 HTTP: check_http (que conteste por HTTP: vale cualquier respuesta; lo que responde cada web lo '
                'miran sus URL)\n',
                '    443 HTTPS: check_http con TLS (igual, con TLS)\n',
                '    53 DNS: check_dns (si se sabe el nombre del equipo; si no, check_tcp si está abierto por TCP)\n',
                '    465, 636, 2376, 3269, 4443, 5061, 5671, 5986, 6443, 7443, 8006, 8443, 8883, 9443, 10250 y 10443: '
                'check_tcp con TLS\n',
                '  Los que llevan TLS piden el nombre de la máquina (SNI) si se sabe: el de su certificado o su nombre '
                'DNS.\n',
                '    123/udp NTP: check_ntp_time (aviso con 0,5 s de diferencia y crítico con 1 s)\n',
                'aviso si el equipo o su agente SNMP se ha reiniciado en la\n',
                'desde el servidor de Nagios\n(srv-nagios): ',
                'Máquinas averiadas (1):\n  - averiada-ejemplo\n',
                'Máquinas con IPs pero sin IP principal (1): ponle una en su ficha.\n  - sin-principal-ejemplo\n',
                '\nMáquinas sin ninguna IP: 2.\n',
                'URL que no se vigilan (2):\n'
                '  - Ficheros: ftp://ficheros.example.org/ (solo se vigilan http y https)\n'
                '  - Rara: no se entiende la URL\n',
                '\nPuertos UDP que no se vigilan (los que no son ni DNS ni NTP): 1.\n',
                '\nCertificados de cliente, de firma y otros (no los sirve ningún equipo): 1.\n',
                'Con IP dinámica y sin nombre (1): se usa la IP, que puede cambiar.\n  - pc-ejemplo-02: 192.0.2.101\n',
                'La misma IP en más de un equipo (1): en VRF distintas.\n'
                '  - 192.0.2.10: gestion-ejemplo, servidor-ejemplo\n',
                'La última lectura SNMP del inventario falló (1):\n  - sw-cpd-3\n',
                '     d=$(sudo mktemp -d) && sudo unzip -q nagios_20261210-0930.zip -d "$d"\n',
                '     sudo diff -r -x LEEME.txt /etc/nagios4/inventario "$d/inventario"\n',
                '- Los certificados van con check_tcp: el cambio no les afecta.\n'):
            with self.subTest(trozo):
                self.assertIn(trozo, leeme)

    def test_actualizarlo(self):
        """Los pasos para actualizar: en una carpeta nueva solo de root (no en una fija de /tmp, que podría ser de
        otro), sin el LEEME.txt en el diff (lleva la fecha) y comprobando la carpeta nueva antes de tirar la que
        funciona."""
        pasos = self.textos['LEEME.txt'].split('\nActualizarlo\n')[1].split('\n\n\n')[0]
        self.assertNotIn('/tmp/', pasos)
        self.assertIn('d=$(sudo mktemp -d) && sudo unzip ', pasos)
        comprueba = pasos.index('sudo -u nagios nagios4 -v /etc/nagios4/nagios.cfg')
        self.assertLess(pasos.index('diff -r -x LEEME.txt '), comprueba)
        self.assertLess(comprueba, pasos.index('sudo systemctl reload nagios4'))
        self.assertLess(comprueba, pasos.index('sudo rm -r'))
        self.assertIn('sudo mv "$d/la-que-funciona" /etc/nagios4/inventario', pasos)
        # las claves: también si cambia lo que va en un número, que nagios4 -v no comprueba
        self.assertLess(pasos.index('o si has cambiado una clave en el inventario, cambia resource.cfg antes de '
                                    'seguir'), comprueba)
        self.assertIn('nagios4 -v\n   no lo comprueba.', pasos)
        # check_curl, otra vez antes de comprobarlo; lo tuyo, fuera de la carpeta; los nombres que cambian
        self.assertLess(pasos.index('Si usas check_curl'), pasos.index('sudo systemctl reload nagios4'))
        self.assertIn('fuera de esta carpeta (por ejemplo en /etc/nagios4/conf.d)', pasos)
        self.assertIn('Un nombre con número es siempre de la misma máquina.', pasos)

    def test_el_leeme_sin_nada_que_decir(self):
        vacia = inventario.Exportacion(
            equipos=[], servicios=[], grupos_de_equipos=[], grupos_de_servicios=[], macros=[], fuera={}, revisa={},
            cuentas={'sin_ip': 0, 'udp': 0, 'certificados_otros': 0, 'red_sin_camino': 0}, servidor='',
            padres_de_red='sin-servidor', raiz='')
        leeme = escribe.leeme(vacia, CUANDO)
        titulos = re.findall(r'^(.+)\n[-=]+$', leeme, re.M)
        self.assertNotIn('Lo que no va', titulos)
        self.assertNotIn('Revisa', titulos)
        self.assertIn('Exportada el 10/12/2026 a las 09:30.\n', leeme)
        self.assertIn('No hay ningún equipo con un perfil SNMP: no hace falta ninguna clave.', leeme)
        self.assertIn('No se eligió el servidor de Nagios al exportar', leeme)
        self.assertIn('\n# No hace falta ninguna clave: ningún equipo tiene un perfil SNMP.\n',
                      escribe.ficheros(vacia)['01-comandos.cfg'])

    def test_los_padres_en_el_leeme(self):
        from maquinas.models import CategoriaMaquina, Maquina
        from red.models import DireccionIP
        suelto = Maquina.objects.create(nombre='sw-suelto', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        suelto.ip_principal = DireccionIP.objects.create(direccion=inet('192.0.2.7/24'), maquina=suelto)
        suelto.save()
        leeme = escribe.leeme(inventario.lee(servidor=self.d['srv-nagios']), CUANDO)
        self.assertIn('1 equipo de red sin un camino conocido hasta el servidor de Nagios: va sin padres (o del '
                      'anfitrión, si es virtual).', leeme)
        leeme = escribe.leeme(inventario.lee(servidor=self.d['dns-ejemplo']), CUANDO)
        self.assertIn('No se sabe a qué equipo de red está conectado el servidor de Nagios (dns-ejemplo)', leeme)

    def test_consultas(self):
        # y lo elegido en la ventana: lo quitado (las cuatro tablas en una consulta) y las comprobaciones (los Ajustes)
        with self.assertNumQueries(14):
            inventario.lee()
        with self.assertNumQueries(14):
            inventario.lee(servidor=self.d['srv-nagios'], raiz='http://testserver')
        with self.assertNumQueries(12):
            inventario.lee(eleccion=eleccion.TODO)


class DosPerfilesALaVez(TransactionTestCase):
    """Dos perfiles SNMP nuevos que se guardan a la vez (dos peticiones): el candado de PerfilAcceso.save hace que el
    segundo espere y reciba otras macros. Sin él, los dos leerían las mismas libres y tendrían la misma."""
    serialized_rollback = True

    def test_cada_uno_las_suyas(self):
        from descubrimiento.models import PerfilAcceso
        original = PerfilAcceso.macro_libre

        def despacio(perfil):
            # entre leer las libres y guardar: el otro tiene tiempo de leerlas también si nada lo para
            macro = original(perfil)
            time.sleep(0.5)
            return macro

        barrera, errores = threading.Barrier(2), []

        def guarda(n):
            try:
                barrera.wait(timeout=10)
                PerfilAcceso.objects.create(nombre=f'Perfil a la vez {n}', tipo='snmp_v2c')
            except Exception as e:      # noqa: BLE001 (se comprueba abajo)
                errores.append(e)
            finally:
                connection.close()

        with mock.patch.object(PerfilAcceso, 'macro_libre', autospec=True, side_effect=despacio):
            hilos = [threading.Thread(target=guarda, args=(n,)) for n in range(2)]
            for h in hilos:
                h.start()
            for h in hilos:
                h.join(timeout=30)
        self.assertEqual(errores, [])
        macros = sorted(PerfilAcceso.objects.filter(nombre__startswith='Perfil a la vez')
                        .values_list('macro_nagios', flat=True))
        self.assertEqual(len(macros), 2)
        self.assertNotIn(None, macros)
        self.assertEqual(macros[1] - macros[0], tablas.MACROS_POR_PERFIL)


class LaGuiaYElLeeme(SimpleTestCase):
    """docs/guia/nagios.md y el LEEME.txt dicen lo que hacen las plantillas y las órdenes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guia = (Path(settings.BASE_DIR) / 'docs' / 'guia' / 'nagios.md').read_text(encoding='utf-8')
        cls.leeme = ' '.join(escribe.leeme(inventario.Exportacion(
            equipos=[], servicios=[], grupos_de_equipos=[], grupos_de_servicios=[], macros=[], fuera={}, revisa={},
            cuentas={}, servidor='', padres_de_red='sin-servidor', raiz=''), CUANDO).split())

    def test_cada_cuanto(self):
        de = escribe.de_plantilla
        intentos = de(tablas.PLANTILLA_EQUIPO, 'max_check_attempts')
        for texto in (f'Un ping {escribe._cada(de(tablas.PLANTILLA_EQUIPO, "check_interval"))}; caída tras {intentos} '
                      'fallos seguidos',
                      f'{escribe._cada(de(tablas.PLANTILLA_PUESTO, "check_interval"))} y sin avisos'.capitalize(),
                      f'{escribe._cada(de(tablas.PLANTILLA_CERTIFICADO, "check_interval"))}, con `check_tcp`',
                      f'Que responda, {escribe._cada(de(tablas.PLANTILLA_SNMP, "check_interval"))}',
                      f'{escribe._cada(de(tablas.PLANTILLA_SERVICIO, "check_interval"))} y crítico tras '
                      f'{de(tablas.PLANTILLA_SERVICIO, "max_check_attempts")} fallos seguidos'):
            with self.subTest(texto):
                self.assertIn(texto, self.guia)
        self.assertEqual(escribe._cada('720'), 'cada 12 horas')
        self.assertIn('crítico a 15 (20 y 10 si se renueva solo)', self.guia)
        self.assertEqual((tablas.AVISO_CERTIFICADO, tablas.AVISO_CERTIFICADO_AUTO), ((30, 15), (20, 10)))
        for texto in ('un ping cada 5 minutos; caído tras 3 fallos seguidos', 'cada 15 minutos y sin avisos',
                      'cada 12 horas, con check_tcp', 'que responda, cada 10 minutos',
                      'cada 5 minutos; crítico tras 3 fallos seguidos'):
            with self.subTest(texto):
                self.assertIn(texto, self.leeme)
        # el NTP, con los umbrales de su orden
        self.assertIn('-w 0.5 -c 1', dict(tablas.COMANDOS)['inv-ntp'])
        self.assertIn('aviso con 0,5 s de diferencia y crítico con 1 s', self.guia)

    def test_los_puertos_de_la_guia(self):
        """La tabla de puertos de la guía: cada puerto con el plugin de su orden, y están todos los que tienen un
        plugin propio (no solo check_tcp)."""
        tabla = self.guia.split('Los puertos más comunes')[1].split('\n## ')[0]
        vistos = set()
        for fila in re.findall(r'^\| (.+) \| (.+) \|$', tabla, re.M):
            if fila[0] in ('Puerto', '---'):
                continue
            plugin = re.search(r'`(check_\w+)`', fila[1]).group(1)
            for puerto, udp in re.findall(r'\b(\d+)(/udp)?\b', fila[0]):
                comando = (tablas.PUERTOS_UDP if udp else tablas.PUERTOS_TCP)[int(puerto)][1]
                with self.subTest(puerto=puerto):
                    self.assertEqual(escribe._plugin(comando).removesuffix(' con TLS'), plugin)
                    if comando in tablas.ORDENES_CON_TLS:
                        self.assertIn('con TLS', fila[1])
                vistos.add(int(puerto))
        propios = {p for p, (_, comando) in tablas.PUERTOS_TCP.items() if comando != 'inv-tcp'}
        self.assertLessEqual(propios, vistos)


class ConLosDatosDeEjemplo(TestCase):
    """Con los datos de ejemplo de la instalación (manage.py datos_de_ejemplo)."""

    @classmethod
    def setUpTestData(cls):
        call_command('datos_de_ejemplo', stdout=io.StringIO())

    def test_nagios_lo_puede_leer(self):
        from maquinas.models import Maquina
        servidor = Maquina.objects.filter(categoria__tipo='servidor').order_by('pk').first()
        x = inventario.lee(servidor=servidor, raiz='http://testserver')
        o = lee_cfg(escribe.ficheros(x))
        en = defaultdict(int)
        for h in o['host']:
            for grupo in h.get('hostgroups', '').split(','):
                en[grupo] += 1
        for grupo in ('inv-switches', 'inv-servidores', 'inv-puestos'):
            self.assertTrue(en[grupo], grupo)
        self.assertTrue(any(s.tipo == 'url' for s in x.servicios))
