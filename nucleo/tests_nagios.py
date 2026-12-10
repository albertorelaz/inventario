"""
Pruebas de la exportación a Nagios (nucleo/nagios): el escapado de los nombres y los textos, y las tablas fijas.

Todo es inventado: IPs de documentación (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24 y 2001:db8::/32), MACs
00:00:5e:00:53:xx y dominios example.org y example.com.
"""
import re

from django.apps import apps
from django.test import SimpleTestCase

from nucleo.nagios import PERMISOS, escapa, tablas


class Escapa(SimpleTestCase):
    def test_nombre(self):
        self.assertEqual(escapa.nombre('Cámara IP 1'), 'camara-ip-1')
        self.assertEqual(escapa.nombre('  --Servidor_Ejemplo..ñ!! '), 'servidor_ejemplo.n')
        self.assertEqual(escapa.nombre('sw..planta--1'), 'sw.planta-1')
        self.assertEqual(escapa.nombre('a' * 70), 'a' * 60)
        self.assertEqual(escapa.nombre('x' * 59 + '-y'), 'x' * 59)          # sin el «-» que queda al cortar
        for vacio in ('', None, '¿?', '--..'):
            with self.subTest(vacio):
                self.assertEqual(escapa.nombre(vacio), 'sin-nombre')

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
                         'servidor-ejemplo ñ\\; {raro} # (x) y z w')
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
        self.assertEqual(escapa.argumento('/panel;a!b$c'), '/panel\\;a\\!b$$c')
        self.assertEqual(escapa.argumento(22), '22')
        self.assertEqual(escapa.argumento('2001:db8::10'), '2001:db8::10')
        for malo in ("a'b", 'a"b', 'a\\b', 'a`b', 'a b', 'a\nb', 'a\tb', ''):
            with self.subTest(malo), self.assertRaises(ValueError):
                escapa.argumento(malo)

    def test_macro_y_orden(self):
        self.assertEqual(escapa.orden('inv-ssh', escapa.macro('HOSTADDRESS'), 22), 'inv-ssh!$HOSTADDRESS$!22')
        self.assertEqual(escapa.orden('inv-snmp-v2c', 161, escapa.macro('USER201')), 'inv-snmp-v2c!161!$USER201$')
        # un texto que parece una macro no lo es: va escapado
        self.assertEqual(escapa.orden('inv-tcp', '$HOSTADDRESS$', 22), 'inv-tcp!$$HOSTADDRESS$$!22')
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
                         'https://web-ejemplo.example.org/a\\;b')
        self.assertEqual(escapa.url_de_nota(''), '')
        for malo in ('https://web-ejemplo.example.org/$HOSTNAME$', "https://web-ejemplo.example.org/'",
                     'https://web-ejemplo.example.org/ a', 'https://web-ejemplo.example.org/\\', 'https://a\n'):
            with self.subTest(malo), self.assertRaises(ValueError):
                escapa.url_de_nota(malo)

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
                                                      'inv-web-tls-ip', 'inv-certificado', 'inv-certificado-ip',
                                                      'inv-snmp-v2c', 'inv-snmp-v3', 'inv-snmp-v3-auth',
                                                      'inv-snmp-v3-priv')},
                         {'inv-ntp': 1, 'inv-ping': 0, 'inv-vivo-tcp': 0, 'inv-web': 3, 'inv-web-tls': 3,
                          'inv-web-tls-ip': 3, 'inv-certificado': 3, 'inv-certificado-ip': 2, 'inv-snmp-v2c': 2,
                          'inv-snmp-v3': 2, 'inv-snmp-v3-auth': 4, 'inv-snmp-v3-priv': 6})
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
