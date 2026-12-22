"""
Pruebas del software instalado que da el SNMP (snmp/software.py y su paso en aplica.aplica_lectura): cómo se parte
cada texto leído en nombre y versión, «Programas que no se apuntan», qué casa con el catálogo escrito a mano, que lo
demás se da de alta en el catálogo y se apunta como Automático sin duplicar, que lo apuntado a mano o importado no se
toca, que lo automático que deja de verse se quita (solo con la tabla leída entera y sin nada de una persona) o pasa al
del catálogo escrito a mano que ahora casa, el tope de una máquina, los que se quedan sin máquina en el catálogo y lo
que se haría sin guardar nada. Sin red: las Lecturas se hacen a mano. Las máquinas son inventadas y
los programas, paquetes públicos o inventados.
"""
from datetime import date, timedelta
from unittest import mock

from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.models import ProtectedError
from django.db.models.functions import Lower
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from aplicaciones.models import Aplicacion, Despliegue, OrigenSoftware, Software, SoftwareInstalado
from licencias.models import Licencia
from maquinas.models import CategoriaMaquina, Fabricante, Maquina
from nucleo.historial import eventos
from nucleo.models import Ajustes, Etiqueta, Nota

from . import lectura as L
from . import software
from .aplica import aplica_lectura
from .software import (NoSeApuntan, Reglas, aplica_plan, casa, huerfanos, huerfanos_previstos,
                       lineas_que_no_se_apuntan, nombre_y_version, planifica, preparado, quita_huerfanos)

# lo leído -> (nombre, versión): paquetes de Debian y de RPM, programas de Windows y textos raros
TABLA = [
    ('openssh-server_1:9.2p1-2+deb12u3_amd64', 'openssh-server', '1:9.2p1-2+deb12u3'),
    ('tomcat9_9.0.70-2_all', 'tomcat9', '9.0.70-2'),
    ('libc6_2.36-9+deb12u4_amd64', 'libc6', '2.36-9+deb12u4'),
    ('libc6_2.36-9+deb12u4_i386', 'libc6', '2.36-9+deb12u4'),
    ('linux-image-6.1.0-17-amd64_6.1.69-1_amd64', 'linux-image-6.1.0-17-amd64', '6.1.69-1'),
    ('vim-tiny_2:9.0.1378-2_amd64', 'vim-tiny', '2:9.0.1378-2'),
    ('libstdc++6_12.2.0-14_amd64', 'libstdc++6', '12.2.0-14'),
    ('openssl_3.0.2-0ubuntu1.15_amd64', 'openssl', '3.0.2-0ubuntu1.15'),
    ('golang-1.19-go_1.19.8-2_amd64', 'golang-1.19-go', '1.19.8-2'),
    ('fonts-noto-core_20201225-1_all', 'fonts-noto-core', '20201225-1'),
    # cortado por el agente: entero, como nombre
    ('xserver-xorg-video-0-1_1:2.99.917+git20210115-1_am', 'xserver-xorg-video-0-1_1:2.99.917+git20210115-1_am', ''),
    ('some-package_1.2.3-4_amd6', 'some-package_1.2.3-4_amd6', ''),
    ('libreoffice-help-common-y-otro-nombre-de-ejemplo-muy-largo_4:7.4',
     'libreoffice-help-common-y-otro-nombre-de-ejemplo-muy-largo_4:7.4', ''),
    ('openssh-server-8.7p1-38.el9.x86_64', 'openssh-server', '8.7p1-38.el9'),
    ('kernel-core-5.14.0-362.8.1.el9_3.x86_64', 'kernel-core', '5.14.0-362.8.1.el9_3'),
    ('java-17-openjdk-headless-17.0.9.0.9-3.el9.x86_64', 'java-17-openjdk-headless', '17.0.9.0.9-3.el9'),
    ('python3-3.9.18-1.el9.x86_64', 'python3', '3.9.18-1.el9'),
    ('tzdata-2023c-1.el9.noarch', 'tzdata', '2023c-1.el9'),
    ('gcc-c++-11.4.1-2.1.el9.x86_64', 'gcc-c++', '11.4.1-2.1.el9'),
    ('bash-5.1.8-6.el9', 'bash', '5.1.8-6.el9'),
    ('openssh-8.4p1-150300.3.15.4.x86_64', 'openssh', '8.4p1-150300.3.15.4'),
    ('compat-openssl11-1.1.1k-4.el9_0.x86_64', 'compat-openssl11', '1.1.1k-4.el9_0'),
    ('xorg-x11-fonts-75dpi-7.5-33.el9.noarch', 'xorg-x11-fonts-75dpi', '7.5-33.el9'),
    ('gpg-pubkey-fd431d51-4ae0493b', 'gpg-pubkey-fd431d51-4ae0493b', ''),
    ('libc6:amd64', 'libc6:amd64', ''),
    ('postgresql-17_17.2-1', 'postgresql-17_17.2-1', ''),
    ('Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.38.33130',
     'Microsoft Visual C++ 2015-2022 Redistributable (x64)', '14.38.33130'),
    ('Oracle VM VirtualBox Guest Additions 7.0.12', 'Oracle VM VirtualBox Guest Additions', '7.0.12'),
    ('Apache Tomcat 7.0.11', 'Apache Tomcat', '7.0.11'),
    ('Herramientas de ejemplo 2.4', 'Herramientas de ejemplo', '2.4'),
    ('Herramientas de ejemplo v2.4', 'Herramientas de ejemplo', '2.4'),
    ('7-Zip 23.01 (x64)', '7-Zip 23.01 (x64)', ''),
    ('Python 3.12.1 (64-bit)', 'Python 3.12.1 (64-bit)', ''),
    ('Mozilla Firefox (x64 es-ES)', 'Mozilla Firefox (x64 es-ES)', ''),
    ('PostgreSQL 16', 'PostgreSQL 16', ''),
    ('2015 1.0', '2015 1.0', ''),
    ('editor-de-textos-ejemplo 2.4', 'editor-de-textos-ejemplo', '2.4'),
    ('servidor-web-ejemplo 1.25', 'servidor-web-ejemplo', '1.25'),
    ('paquete-sin-tipo 0.9', 'paquete-sin-tipo', '0.9'),
    ('Ñandú de ejemplo 2.1', 'Ñandú de ejemplo', '2.1'),
    ('Programa ١.٢', 'Programa ١.٢', ''),      # cifras arábigo-índicas: no son versión
    ('=1+1', '=1+1', ''),
]

# «Programas que no se apuntan»: (línea, nombre, ¿se salta?)
COMODINES = [
    ('lib*', 'libc6', True), ('lib*', 'LibreOffice', True), ('lib*', 'lib', True), ('lib*', 'glibc', False),
    ('*-doc', 'python3-doc', True), ('*-doc', 'docs', False), ('fonts-*', 'fonts-noto-core', True),
    ('a*b*c', 'abc', True), ('a*b*c', 'axxbyyc', True), ('a*b*c', 'acb', False), ('a*b*c', 'ab', False),
    ('*noto*', 'fonts-noto-core', True), ('*noto*', 'nota', False), ('Tomcat9', 'tomcat9', True),
    ('Tomcat9', 'tomcat9-admin', False), ('ab*ba', 'aba', False), ('ab*ba', 'abba', True),
]


def leida(*nombres, nombre='srv-ejemplo'):
    return L.Lectura(L.Sistema(nombre=nombre), software=[L.SoftwareLeido(n, 4) for n in nombres])


def pon_ajustes(**valores):
    Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(**valores)


class NombreYVersion(SimpleTestCase):
    def test_la_tabla(self):
        for texto, nombre, version in TABLA:
            with self.subTest(texto=texto):
                self.assertEqual(nombre_y_version(texto), (nombre, version))

    def test_lo_que_no_se_entiende(self):
        for texto in ('---', '', '   ', '\x00\x01', None, '¿?', '()'):
            with self.subTest(texto=texto):
                self.assertIsNone(nombre_y_version(texto))

    def test_caracteres_de_control_y_de_formato(self):
        # los de control, como espacios; los demás que no se ven (U+202E, U+200B), fuera; los espacios, juntos
        for texto in ('  Programa\tde‮ ejemplo\n 3.1 ', 'Programa​ de ejemplo 3.1'):
            with self.subTest(texto=texto):
                self.assertEqual(nombre_y_version(texto), ('Programa de ejemplo', '3.1'))
        nombre, version = nombre_y_version('\x1b[31mPrograma de ejemplo 1.2')
        self.assertEqual((nombre, version), ('[31mPrograma de ejemplo', '1.2'))

    def test_largos(self):
        self.assertEqual(nombre_y_version('x' * 300), ('x' * 100, ''))
        texto = 'Programa ' + 'y' * 120 + ' 1.2'
        self.assertEqual(nombre_y_version(texto), (texto[:100], ''))
        # una versión de más de 50: entero, como nombre
        paquete = 'paquete-de-ejemplo_1.' + '2' * 60 + '_amd64'
        self.assertEqual(nombre_y_version(paquete), (paquete[:100], ''))
        # se mira como mucho 255 caracteres
        self.assertEqual(nombre_y_version('Programa de ejemplo ' + 'z' * 400 + ' 1.0'),
                         (('Programa de ejemplo ' + 'z' * 400)[:100], ''))


class ListaQueNoSeApunta(SimpleTestCase):
    def test_limpia(self):
        self.assertEqual(lineas_que_no_se_apuntan('lib*\nLIB*\n\n  fonts-*  \n**-doc\r\n  Tomcat9 \t admin\nlib*'),
                         ['lib*', 'fonts-*', '*-doc', 'Tomcat9 admin'])
        self.assertEqual(lineas_que_no_se_apuntan(''), [])
        self.assertEqual(lineas_que_no_se_apuntan(None), [])

    def test_errores(self):
        for texto, error in (('*', 'La línea 1 es solo «*»: no se apuntaría ningún programa.'),
                             ('lib*\n ** * ', 'La línea 2 es solo «*»: no se apuntaría ningún programa.'),
                             ('lib*\n' + 'x' * 101, 'La línea 2 pasa de 100 caracteres.'),
                             ('\n'.join(f'p{i}' for i in range(201)), 'Como mucho 200 líneas (hay 201).')):
            with self.subTest(error=error), self.assertRaisesMessage(ValueError, error):
                lineas_que_no_se_apuntan(texto)
        # 200 sí, y las repetidas no cuentan
        self.assertEqual(len(lineas_que_no_se_apuntan('\n'.join(f'p{i % 200}' for i in range(300)))), 200)

    def test_sin_estricto_se_salta_lo_que_no_vale(self):
        self.assertEqual(lineas_que_no_se_apuntan('lib*\n*\n' + 'x' * 101 + '\nfonts-*', estricto=False),
                         ['lib*', 'fonts-*'])
        self.assertEqual(len(lineas_que_no_se_apuntan('\n'.join(f'p{i}' for i in range(250)), estricto=False)), 200)

    def test_comodines(self):
        for linea, nombre, salta in COMODINES:
            with self.subTest(linea=linea, nombre=nombre):
                self.assertIs(NoSeApuntan(lineas_que_no_se_apuntan(linea)).salta(nombre), salta)

    def test_vacia(self):
        self.assertFalse(NoSeApuntan())
        self.assertTrue(NoSeApuntan(['tomcat9']))
        self.assertFalse(NoSeApuntan(['lib*']).salta(None))


class Casa(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.pg = Software.objects.create(nombre='PostgreSQL')
        cls.pg17 = Software.objects.create(nombre='PostgreSQL', version='17')
        cls.pg172 = Software.objects.create(nombre='PostgreSQL', version='17.2')
        cls.tomcat = Software.objects.create(nombre='Apache Tomcat', version='9.0')
        cls.cliente = Software.objects.create(nombre='Cliente Ofimático')

    def test_con_version(self):
        self.assertEqual(casa(['PostgreSQL 17'])['PostgreSQL 17'], self.pg17)
        # las palabras de la versión, después del nombre y seguidas (aunque haya algo en medio)
        self.assertEqual(casa(['postgresql-17_17.2-1'])['postgresql-17_17.2-1'], self.pg172)
        self.assertEqual(casa(['Apache Tomcat 9.0.85'])['Apache Tomcat 9.0.85'], self.tomcat)
        # otra versión: solo el que no tiene versión
        self.assertEqual(casa(['PostgreSQL 16.4']), {'PostgreSQL 16.4': self.pg})
        # 9.0 no es 90
        self.assertEqual(casa(['Apache Tomcat 90']), {})

    def test_sin_version(self):
        self.assertEqual(casa(['Cliente Ofimático 2024 (64 bits)']), {'Cliente Ofimático 2024 (64 bits)': self.cliente})
        self.assertEqual(casa(['PostgreSQL']), {'PostgreSQL': self.pg})

    def test_el_nombre_empieza_el_texto_por_palabras(self):
        self.assertEqual(casa(['postgresqlx 17', 'Herramientas de PostgreSQL 17', 'Apache 9.0']), {})

    def test_mayusculas_y_tildes(self):
        self.assertEqual(casa(['CLIENTE OFIMATICO', 'cliente-ofimático']),
                         {'CLIENTE OFIMATICO': self.cliente, 'cliente-ofimático': self.cliente})
        self.assertEqual(casa(['POSTGRESQL 17'])['POSTGRESQL 17'], self.pg17)

    def test_gana_el_de_nombre_mas_largo(self):
        client = Software.objects.create(nombre='PostgreSQL Client')
        self.assertEqual(casa(['PostgreSQL Client 17']), {'PostgreSQL Client 17': client})

    def test_si_empatan_ninguno(self):
        # el mismo nombre y versión sin tildes: no se sabe cuál
        Software.objects.create(nombre='Cliente Ofimatico', version='')
        self.assertEqual(casa(['Cliente Ofimático 2024']), {})
        # «PostgreSQL 17» y «PostgreSQL 17.2» casan los dos con lo más largo: gana la versión más larga
        self.assertEqual(casa(['PostgreSQL 17.2'])['PostgreSQL 17.2'], self.pg172)

    def test_nunca_crea_software(self):
        antes = Software.objects.count()
        self.assertEqual(casa(['Programa que no está 3.4', '', '   ']), {})
        self.assertEqual(Software.objects.count(), antes)

    def test_catalogo_dado_o_preparado(self):
        self.assertEqual(casa(['PostgreSQL 17'], [self.pg, self.pg17]), {'PostgreSQL 17': self.pg17})
        hecho = preparado([self.pg])
        with self.assertNumQueries(0):
            self.assertEqual(casa(['PostgreSQL 17'], hecho), {'PostgreSQL 17': self.pg})

    def test_sin_las_automaticas(self):
        # lo que dio de alta la lectura solo casa con su nombre y su versión tal cual, nunca así
        herramienta = Software.objects.create(nombre='Herramienta', automatico=True)
        self.assertEqual(casa(['Herramienta de ejemplo 2.0']), {})
        self.assertEqual(casa(['Herramienta de ejemplo 2.0'], [herramienta]), {})
        self.assertIsNone(Reglas.actuales().del_catalogo('Herramienta de ejemplo 2.0'))


class ConServidor(TestCase):
    @classmethod
    def setUpTestData(cls):
        servidor = CategoriaMaquina.objects.filter(tipo='servidor').order_by('pk').first()
        cls.srv = Maquina.objects.create(nombre='srv-ejemplo', categoria=servidor)
        cls.switch = Maquina.objects.create(nombre='sw-ejemplo', categoria=CategoriaMaquina.objects.get(nombre='Switch'))

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def instalados(self, maquina=None):
        return {(i.software.nombre, i.software.version, i.origen)
                for i in SoftwareInstalado.objects.filter(maquina=maquina or self.srv).select_related('software')}

    def instalacion(self, nombre, version=''):
        return SoftwareInstalado.objects.get(maquina=self.srv, software__nombre=nombre, software__version=version)


class Apunta(ConServidor):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.pg17 = Software.objects.create(nombre='PostgreSQL', version='17')
        cls.tomcat = Software.objects.create(nombre='Apache Tomcat', version='9.0')

    def test_lo_que_casa_y_lo_que_se_da_de_alta(self):
        resumen = aplica_lectura(self.srv, leida('postgresql-17_17.2-1', 'Apache Tomcat 9.0.85',
                                                 'libc6_2.36-9+deb12u4_amd64'), self.ahora)
        self.assertFalse(resumen.de_red)
        self.assertEqual((resumen.programas, resumen.software.nuevos, resumen.software.altas, resumen.software.leidos),
                         (3, 3, 1, 3))
        A = OrigenSoftware.AUTOMATICO
        self.assertEqual(self.instalados(), {('PostgreSQL', '17', A), ('Apache Tomcat', '9.0', A),
                                             ('libc6', '2.36-9+deb12u4', A)})
        libc6 = Software.objects.get(nombre='libc6')
        self.assertEqual((libc6.version, libc6.automatico), ('2.36-9+deb12u4', True))
        self.assertFalse(Software.objects.filter(pk__in=[self.pg17.pk, self.tomcat.pk], automatico=True).exists())
        alta, = eventos(libc6)
        self.assertEqual((alta['accion'], alta['quien'], alta['motivo']),
                         ('Alta', 'SNMP', 'Leído por SNMP en «srv-ejemplo»: no estaba en el catálogo'))
        pg = self.instalacion('PostgreSQL', '17')
        self.assertEqual((pg.desde, pg.ultima_vez), (timezone.localdate(self.ahora), self.ahora))
        alta, = eventos(pg)
        self.assertEqual((alta['accion'], alta['quien'], alta['motivo']),
                         ('Alta', 'SNMP', 'Leído por SNMP en «srv-ejemplo»'))
        self.assertIn('Software: 3 apuntados y 0 puestos al día; 1 dados de alta en el catálogo.', resumen.texto())

    def test_dos_lecturas_seguidas(self):
        aplica_lectura(self.srv, leida('PostgreSQL 17', 'tomcat9_9.0.70-2_all'), self.ahora)
        pg = self.instalacion('PostgreSQL', '17')
        n_eventos = (len(eventos(pg)), len(eventos(Software.objects.get(nombre='tomcat9'))))
        luego = self.ahora + timedelta(hours=1)
        resumen = aplica_lectura(self.srv, leida('PostgreSQL 17', 'tomcat9_9.0.70-2_all'), luego)
        self.assertEqual((resumen.software.nuevos, resumen.software.al_dia, resumen.software.altas, resumen.programas),
                         (0, 2, 0, 2))
        self.assertEqual(SoftwareInstalado.objects.filter(maquina=self.srv).count(), 2)
        self.assertEqual(Software.objects.filter(nombre='tomcat9').count(), 1)
        pg.refresh_from_db()
        self.assertEqual((pg.ultima_vez, pg.desde), (luego, timezone.localdate(self.ahora)))
        # la última vez visto no cuenta como cambio
        self.assertEqual((len(eventos(pg)), len(eventos(Software.objects.get(nombre='tomcat9')))), n_eventos)
        self.assertIn('Software: 0 apuntados y 2 puestos al día.', resumen.texto())

    def test_lo_apuntado_a_mano_sigue_a_mano(self):
        a_mano = SoftwareInstalado.objects.create(maquina=self.srv, software=self.pg17,
                                                  desde=timezone.localdate() - timedelta(days=30))
        importado = SoftwareInstalado.objects.create(maquina=self.srv, software=self.tomcat,
                                                     origen=OrigenSoftware.IMPORTACION)
        resumen = aplica_lectura(self.srv, leida('PostgreSQL 17', 'Apache Tomcat 9.0.85'), self.ahora)
        self.assertEqual((resumen.software.nuevos, resumen.software.al_dia, resumen.software.de_otro_origen,
                          resumen.programas), (0, 0, 2, 2))
        for instalado, origen in ((a_mano, OrigenSoftware.A_MANO), (importado, OrigenSoftware.IMPORTACION)):
            antes = instalado.desde
            instalado.refresh_from_db()
            self.assertEqual((instalado.origen, instalado.ultima_vez, instalado.desde), (origen, None, antes))
        self.assertIn('2 ya apuntados con otro origen', resumen.texto())

    def test_lo_que_deja_de_verse(self):
        aplica_lectura(self.srv, leida('PostgreSQL 17', 'tomcat9_9.0.70-2_all'), self.ahora)
        tomcat9 = self.instalacion('tomcat9', '9.0.70-2')
        # al día siguiente sigue: no han pasado los 7 días
        resumen = aplica_lectura(self.srv, leida('PostgreSQL 17'), self.ahora + timedelta(days=1))
        self.assertEqual(resumen.software.quitados['viejos'], 0)
        tomcat9.refresh_from_db()
        self.assertEqual(tomcat9.ultima_vez, self.ahora)
        # una lectura sin software (o de la que no se ha podido leer la tabla) no quita nada
        resumen = aplica_lectura(self.srv, leida(), self.ahora + timedelta(days=30))
        self.assertIsNone(resumen.software)
        self.assertTrue(SoftwareInstalado.objects.filter(pk=tomcat9.pk).exists())
        # a los 8 días, en una lectura buena que no lo trae, se quita
        resumen = aplica_lectura(self.srv, leida('PostgreSQL 17'), self.ahora + timedelta(days=8))
        self.assertEqual(resumen.software.quitados['viejos'], 1)
        self.assertFalse(SoftwareInstalado.objects.filter(pk=tomcat9.pk).exists())
        baja = eventos(tomcat9)[0]
        self.assertEqual((baja['accion'], baja['quien'], baja['motivo']),
                         ('Baja', 'SNMP', 'El SNMP no lo ve en «srv-ejemplo» desde hace más de 7 días'))
        self.assertIn('Quitados de la máquina: 1 que no se ven desde hace más de 7 días.', resumen.texto())
        # el del catálogo se queda (lo quita la ronda al acabar, si ya no está en ninguna máquina)
        self.assertTrue(Software.objects.filter(nombre='tomcat9').exists())

    def test_un_switch_no_apunta_software(self):
        resumen = aplica_lectura(self.switch, leida('PostgreSQL 17', 'tomcat9_9.0.70-2_all', nombre='sw-ejemplo'),
                                 self.ahora)
        self.assertTrue(resumen.de_red)
        self.assertIsNone(resumen.software)
        self.assertEqual(resumen.programas, 0)
        self.assertFalse(SoftwareInstalado.objects.filter(maquina=self.switch).exists())
        self.assertFalse(Software.objects.filter(nombre='tomcat9').exists())

    def test_las_consultas_no_crecen(self):
        reglas = Reglas.actuales()
        ContentType.objects.get_for_models(Software, SoftwareInstalado)    # la caché de las notas, al borrar
        visto_hace_tiempo = Software.objects.create(nombre='paquete-visto-hace-tiempo', version='1.0', automatico=True)

        def consultas(nombre, n):
            # con uno que se pone al día, uno que se quita, uno que casa con el catálogo y n que se dan de alta
            maquina = Maquina.objects.create(nombre=nombre, categoria=self.srv.categoria)
            SoftwareInstalado.objects.create(maquina=maquina, software=self.pg17, origen=OrigenSoftware.AUTOMATICO,
                                             ultima_vez=self.ahora)
            SoftwareInstalado.objects.create(maquina=maquina, software=visto_hace_tiempo,
                                             origen=OrigenSoftware.AUTOMATICO, ultima_vez=self.ahora - timedelta(days=30))
            textos = [f'paquete-de-{nombre}-{i}_1.{i}-1_amd64' for i in range(n)] + ['PostgreSQL 17',
                                                                                    'Apache Tomcat 9.0.85']
            with CaptureQueriesContext(connection) as hechas:
                apuntado = aplica_plan(planifica(maquina, textos, self.ahora, reglas))
            self.assertEqual((apuntado.altas, apuntado.al_dia, apuntado.nuevos, apuntado.quitados['viejos']),
                             (n, 1, n + 1, 1))
            return len(hechas)

        self.assertEqual(consultas('srv-web-ejemplo-1', 10), consultas('srv-web-ejemplo-2', 200))


class AltaEnElCatalogo(ConServidor):
    def test_gana_el_escrito_a_mano(self):
        tomcat = Software.objects.create(nombre='Apache Tomcat', version='9.0')
        resumen = aplica_lectura(self.srv, leida('Apache Tomcat 9.0.85', 'Apache Tomcat 7.0.11'), self.ahora)
        self.assertEqual((resumen.software.nuevos, resumen.software.altas), (2, 1))
        nuevo = Software.objects.get(nombre='Apache Tomcat', version='7.0.11')
        self.assertTrue(nuevo.automatico)
        self.assertEqual(set(SoftwareInstalado.objects.filter(maquina=self.srv).values_list('software', flat=True)),
                         {tomcat.pk, nuevo.pk})
        self.assertFalse(Software.objects.filter(version='9.0.85').exists())

    def test_las_automaticas_solo_tal_cual(self):
        libc6 = Software.objects.create(nombre='libc6', version='2.36-9+deb12u4', automatico=True)
        resumen = aplica_lectura(self.srv, leida('libc6_2.36-9+deb12u4_amd64', 'libc6-dev_2.36-9+deb12u4_amd64',
                                                 'libc6_2.36-9+deb12u5_amd64'), self.ahora)
        self.assertEqual((resumen.software.nuevos, resumen.software.altas), (3, 2))
        self.assertEqual(Software.objects.filter(nombre__startswith='libc6').count(), 3)
        self.assertTrue(SoftwareInstalado.objects.filter(maquina=self.srv, software=libc6).exists())

    def test_dos_arquitecturas_un_programa(self):
        resumen = aplica_lectura(self.srv, leida('libc6_2.36-9+deb12u4_amd64', 'libc6_2.36-9+deb12u4_i386'),
                                 self.ahora)
        self.assertEqual((resumen.software.leidos, resumen.software.altas, resumen.programas), (2, 1, 1))
        self.assertEqual(self.instalados(), {('libc6', '2.36-9+deb12u4', OrigenSoftware.AUTOMATICO)})

    def test_sin_mirar_mayusculas(self):
        openssh = Software.objects.create(nombre='OpenSSH-Server', version='1:9.2P1-2', automatico=True)
        herramientas = Software.objects.create(nombre='Herramientas De Ejemplo', version='2.4', automatico=True)
        resumen = aplica_lectura(self.srv, leida('openssh-server_1:9.2p1-2_amd64', 'HERRAMIENTAS de ejemplo 2.4',
                                                 'herramientas de ejemplo 2.4'), self.ahora)
        self.assertEqual((resumen.software.leidos, resumen.software.altas, resumen.programas), (3, 0, 2))
        self.assertEqual(Software.objects.count(), 2)
        self.assertEqual(set(SoftwareInstalado.objects.filter(maquina=self.srv).values_list('software', flat=True)),
                         {openssh.pk, herramientas.pk})

    def test_a_la_vez_lo_da_de_alta_una_persona(self):
        plan = planifica(self.srv, ['Herramientas de ejemplo 2.4'], self.ahora, Reglas.actuales())
        self.assertEqual([str(p) for p in plan.altas], ['Herramientas de ejemplo 2.4'])
        # mientras, una persona lo escribe en el catálogo (con otras mayúsculas)
        a_mano = Software.objects.create(nombre='HERRAMIENTAS de ejemplo', version='2.4')
        apuntado = aplica_plan(plan)
        self.assertEqual((apuntado.altas, apuntado.nuevos, apuntado.sin_apuntar), (0, 1, []))
        self.assertEqual(Software.objects.filter(nombre__iexact='herramientas de ejemplo').count(), 1)
        self.assertTrue(SoftwareInstalado.objects.filter(maquina=self.srv, software=a_mano).exists())
        a_mano.refresh_from_db()
        self.assertFalse(a_mano.automatico)

    def test_a_la_vez_lo_apunta_una_persona(self):
        tomcat = Software.objects.create(nombre='Apache Tomcat', version='9.0')
        plan = planifica(self.srv, ['Apache Tomcat 9.0.85'], self.ahora, Reglas.actuales())
        self.assertEqual(plan.instalar, [tomcat.pk])
        a_mano = SoftwareInstalado.objects.create(maquina=self.srv, software=tomcat)
        aplica_plan(plan)
        a_mano.refresh_from_db()
        self.assertEqual((a_mano.origen, a_mano.ultima_vez), (OrigenSoftware.A_MANO, None))
        self.assertEqual(SoftwareInstalado.objects.filter(maquina=self.srv).count(), 1)

    def test_nombres_largos(self):
        largo = 'Programa ' + 'y' * 120 + ' 1.2'
        aplica_lectura(self.srv, leida(largo, 'x' * 300), self.ahora)
        self.assertEqual(set(Software.objects.values_list('nombre', 'version')),
                         {(largo[:100], ''), ('x' * 100, '')})

    def test_sin_apuntar_si_choca_en_el_catalogo(self):
        plan = planifica(self.srv, ['Herramientas de ejemplo 2.4', 'tomcat9_9.0.70-2_all'], self.ahora,
                         Reglas.actuales())
        # como si PostgreSQL pasara a minúsculas distinto que Python: al volver a leerlo, no está
        vacio = Software.objects.annotate(n=Lower('nombre')).none()
        with mock.patch.object(Software.objects, 'annotate', return_value=vacio):
            apuntado = aplica_plan(plan)
        self.assertEqual((apuntado.altas, apuntado.nuevos, [str(p) for p in apuntado.sin_apuntar]),
                         (0, 0, ['Herramientas de ejemplo 2.4', 'tomcat9 9.0.70-2']))
        self.assertIn(' 2 sin apuntar: chocan en el catálogo con otro que solo cambia en mayúsculas '
                      '(«Herramientas de ejemplo 2.4» y «tomcat9 9.0.70-2»).', apuntado.texto())
        self.assertFalse(SoftwareInstalado.objects.filter(maquina=self.srv).exists())

    def test_como_mucho_5000(self):
        viejo = Software.objects.create(nombre='Programa visto hace tiempo', version='1.0', automatico=True)
        instalado = SoftwareInstalado.objects.create(maquina=self.srv, software=viejo,
                                                     origen=OrigenSoftware.AUTOMATICO,
                                                     ultima_vez=self.ahora - timedelta(days=30))
        textos = [f'paquete-{i}_1.0-{i}_amd64' for i in range(5001)]
        resumen = aplica_lectura(self.srv, leida(*textos), self.ahora)
        self.assertEqual((resumen.software.plan.cortada, resumen.software.altas, resumen.programas),
                         (5001, 5000, 5000))
        self.assertFalse(resumen.software.buena)
        self.assertFalse(Software.objects.filter(nombre='paquete-5000').exists())
        # con más de 5000 no se quita nada
        self.assertTrue(SoftwareInstalado.objects.filter(pk=instalado.pk).exists())
        self.assertIn('La máquina da 5001 programas: se apuntan los 5000 primeros y no se quita ninguno.',
                      resumen.texto())

    def test_como_mucho_los_automaticos_de_una_maquina(self):
        # un agente que da cada vez programas distintos no llena la máquina ni el catálogo: lo que no cabe no se
        # apunta, primero lo que se daría de alta en el catálogo
        Software.objects.create(nombre='paquete-del-catalogo', version='1.0', automatico=True)
        aplica_lectura(self.srv, leida('paquete-visto 1.0'), self.ahora)
        textos = ['paquete-visto 1.0', 'paquete-del-catalogo 1.0'] + [f'paquete-nuevo-{i} 1.0' for i in range(4)]
        with mock.patch.object(software, 'TOPE_AUTOMATICOS', 4):
            resumen = aplica_lectura(self.srv, leida(*textos), self.ahora + timedelta(hours=1))
            self.assertIn(' 2 sin apuntar: como mucho 4 programas apuntados por la lectura en una máquina (se apuntan '
                          'cuando se quiten los que ya no se ven).', resumen.texto())
        self.assertEqual((resumen.software.plan.sin_hueco, resumen.software.nuevos, resumen.software.altas), (2, 3, 2))
        self.assertEqual({n for n, _, _ in self.instalados()},
                         {'paquete-visto', 'paquete-del-catalogo', 'paquete-nuevo-0', 'paquete-nuevo-1'})
        self.assertFalse(Software.objects.filter(nombre__in=['paquete-nuevo-2', 'paquete-nuevo-3']).exists())

    def test_minusculas_de_python_y_de_postgresql(self):
        # «İ» en minúsculas: Python da «i̇» (con el punto aparte) y PostgreSQL, según su configuración, «i». Se apunta
        # igual, no se queda sin máquina en el catálogo y en la lectura siguiente se pone al día
        apuntado = software.apunta(self.srv, ['İnstalador de ejemplo 1.0'], self.ahora)
        self.assertEqual((apuntado.altas, apuntado.nuevos, apuntado.sin_apuntar), (1, 1, []))
        self.assertEqual(quita_huerfanos().quitados, 0)
        apuntado = software.apunta(self.srv, ['İnstalador de ejemplo 1.0'], self.ahora + timedelta(hours=1))
        self.assertEqual((apuntado.altas, apuntado.nuevos, apuntado.al_dia), (0, 0, 1))
        self.assertEqual(self.instalados(), {('İnstalador de ejemplo', '1.0', OrigenSoftware.AUTOMATICO)})

    def test_si_empatan_dos_escritos_a_mano(self):
        # no se usa ninguno de los dos: se apunta como si no casara con ninguno
        Software.objects.create(nombre='Cliente Ofimático')
        Software.objects.create(nombre='Cliente Ofimatico')
        aplica_lectura(self.srv, leida('Cliente Ofimático 2024'), self.ahora)
        self.assertEqual(self.instalados(), {('Cliente Ofimático 2024', '', OrigenSoftware.AUTOMATICO)})
        self.assertTrue(Software.objects.get(nombre='Cliente Ofimático 2024').automatico)


class Quita(ConServidor):
    """Lo automático que deja de verse, solo en una lectura que lee entera la tabla de software de la máquina."""

    def viejo(self, nombre='paquete-de-ejemplo', origen=OrigenSoftware.AUTOMATICO, dias=8, ultima_vez=True):
        s = Software.objects.create(nombre=nombre, version='1.0', automatico=origen == OrigenSoftware.AUTOMATICO)
        hace = self.ahora - timedelta(days=dias)
        i = SoftwareInstalado.objects.create(maquina=self.srv, software=s, origen=origen,
                                             ultima_vez=hace if ultima_vez else None)
        SoftwareInstalado.objects.filter(pk=i.pk).update(creado=hace)
        return i

    def sigue(self, instalado):
        return SoftwareInstalado.objects.filter(pk=instalado.pk).exists()

    def test_los_dias_de_ajustes(self):
        pon_ajustes(dias_software_sin_ver=3)
        cuatro, dos = self.viejo('paquete-uno', dias=4), self.viejo('paquete-dos', dias=2)
        resumen = aplica_lectura(self.srv, leida('openssh-server_1:9.2p1-2_amd64'), self.ahora)
        self.assertEqual((self.sigue(cuatro), self.sigue(dos)), (False, True))
        self.assertEqual(eventos(cuatro)[0]['motivo'], 'El SNMP no lo ve en «srv-ejemplo» desde hace más de 3 días')
        self.assertIn('Quitados de la máquina: 1 que no se ven desde hace más de 3 días.', resumen.texto())
        pon_ajustes(dias_software_sin_ver=1)
        resumen = aplica_lectura(self.srv, leida('openssh-server_1:9.2p1-2_amd64'), self.ahora)
        self.assertFalse(self.sigue(dos))
        self.assertEqual(eventos(dos)[0]['motivo'], 'El SNMP no lo ve en «srv-ejemplo» desde hace más de 1 día')
        self.assertIn('Quitados de la máquina: 1 que no se ven desde hace más de 1 día.', resumen.texto())

    def test_solo_con_la_tabla_entera(self):
        viejo = self.viejo()
        # cortada (más del tope)
        with mock.patch.object(software, 'TOPE_SOFTWARE', 2):
            resumen = aplica_lectura(self.srv, leida('uno 1.0', 'dos 1.0', 'tres 1.0'), self.ahora)
            self.assertIn('La máquina da 3 programas: se apuntan los 2 primeros y no se quita ninguno.',
                          resumen.texto())
        # vacía
        self.assertIsNone(aplica_lectura(self.srv, leida(), self.ahora).software)
        # sin nada que se entienda
        resumen = aplica_lectura(self.srv, leida('---', '***'), self.ahora)
        self.assertEqual((resumen.software.leidos, resumen.software.plan.no_se_entienden, resumen.software.buena),
                         (2, 2, False))
        self.assertTrue(self.sigue(viejo))
        # y con una buena, sí
        aplica_lectura(self.srv, leida('uno 1.0'), self.ahora)
        self.assertFalse(self.sigue(viejo))

    def test_nunca_lo_apuntado_a_mano_o_importado(self):
        a_mano = self.viejo('paquete-a-mano', origen=OrigenSoftware.A_MANO, dias=30, ultima_vez=False)
        importado = self.viejo('paquete-importado', origen=OrigenSoftware.IMPORTACION, dias=30, ultima_vez=False)
        resumen = aplica_lectura(self.srv, leida('openssh-server_1:9.2p1-2_amd64'), self.ahora)
        self.assertEqual((self.sigue(a_mano), self.sigue(importado)), (True, True))
        self.assertEqual(resumen.software.quitados, {'viejos': 0, 'en_la_lista': 0, 'reemplazados': 0})

    def test_sin_ultima_vez_cuenta_el_alta(self):
        sin_ver = self.viejo(ultima_vez=False)
        reciente = self.viejo('paquete-reciente', dias=1, ultima_vez=False)
        aplica_lectura(self.srv, leida('openssh-server_1:9.2p1-2_amd64'), self.ahora)
        self.assertEqual((self.sigue(sin_ver), self.sigue(reciente)), (False, True))

    def test_programas_que_no_se_apuntan(self):
        libreoffice = Software.objects.create(nombre='LibreOffice')
        libejemplo = Software.objects.create(nombre='libejemplo')
        a_mano = SoftwareInstalado.objects.create(maquina=self.srv, software=libejemplo)
        aplica_lectura(self.srv, leida('libc6_2.36-9+deb12u4_amd64', 'openssh-server_1:9.2p1-2_amd64'), self.ahora)
        libc6 = self.instalacion('libc6', '2.36-9+deb12u4')
        pon_ajustes(software_que_no_se_apunta='lib*')
        resumen = aplica_lectura(self.srv, leida('libc6_2.36-9+deb12u4_amd64', 'LibreOffice 7.4',
                                                 'openssh-server_1:9.2p1-2_amd64'), self.ahora + timedelta(hours=1))
        self.assertEqual(resumen.software.quitados['en_la_lista'], 1)
        self.assertFalse(self.sigue(libc6))
        self.assertEqual(eventos(libc6)[0]['motivo'],
                         'Está en «Programas que no se apuntan» de Ajustes (leído por SNMP en «srv-ejemplo»)')
        # el escrito a mano que casa tampoco se apunta; lo apuntado a mano se queda
        self.assertFalse(SoftwareInstalado.objects.filter(maquina=self.srv, software=libreoffice).exists())
        self.assertTrue(self.sigue(a_mano))
        texto = resumen.texto()
        self.assertIn('2 no se apuntan (en «Programas que no se apuntan» de Ajustes).', texto)
        self.assertIn('Quitados de la máquina: 1 de «Programas que no se apuntan».', texto)
        self.assertEqual(resumen.programas, 1)

    def test_el_escrito_a_mano_de_la_lista(self):
        # lo leído no está en la lista, pero casa con uno del catálogo escrito a mano que sí
        Software.objects.create(nombre='LibreOffice')
        pon_ajustes(software_que_no_se_apunta='LibreOffice')
        resumen = aplica_lectura(self.srv, leida('LibreOffice 7.4.7.2 (x64)', 'openssh-server_1:9.2p1-2_amd64'),
                                 self.ahora)
        self.assertEqual([str(p) for p in resumen.software.plan.saltados], ['LibreOffice 7.4.7.2 (x64)'])
        self.assertEqual(self.instalados(), {('openssh-server', '1:9.2p1-2', OrigenSoftware.AUTOMATICO)})

    def test_ahora_casa_con_uno_escrito_a_mano(self):
        # pasa a ese en la misma fila: con su «Desde», sus comentarios y sus notas
        aplica_lectura(self.srv, leida('Apache Tomcat 9.0.85'), self.ahora - timedelta(days=30))
        automatico = self.instalacion('Apache Tomcat', '9.0.85')
        SoftwareInstalado.objects.filter(pk=automatico.pk).update(comentarios='Lo usa la web de ejemplo')
        nota = Nota.objects.create(tipo_objeto=ContentType.objects.get_for_model(SoftwareInstalado),
                                   id_objeto=automatico.pk, texto='Nota de ejemplo')
        tomcat = Software.objects.create(nombre='Apache Tomcat', version='9.0')
        resumen = aplica_lectura(self.srv, leida('Apache Tomcat 9.0.85'), self.ahora)
        pasado = SoftwareInstalado.objects.get(pk=automatico.pk)
        self.assertEqual((pasado.software, pasado.origen, pasado.desde, pasado.ultima_vez, pasado.comentarios),
                         (tomcat, OrigenSoftware.AUTOMATICO, automatico.desde, self.ahora, 'Lo usa la web de ejemplo'))
        self.assertTrue(Nota.objects.filter(pk=nota.pk).exists())
        cambio = eventos(pasado)[0]
        self.assertEqual((cambio['accion'], cambio['quien'], cambio['motivo']),
                         ('Cambio', 'SNMP',
                          'Leído por SNMP en «srv-ejemplo»: ahora casa con uno del catálogo escrito a mano'))
        self.assertEqual(self.instalados(), {('Apache Tomcat', '9.0', OrigenSoftware.AUTOMATICO)})
        self.assertEqual((resumen.software.pasados, resumen.software.nuevos, resumen.programas), (1, 0, 1))
        self.assertIn('Pasados a uno del catálogo escrito a mano: 1.', resumen.texto())
        # el que dio de alta la lectura ya no está en ninguna máquina: al acabar la ronda, fuera del catálogo
        self.assertEqual(quita_huerfanos().quitados, 1)
        self.assertFalse(Software.objects.filter(nombre='Apache Tomcat', version='9.0.85').exists())

    def test_pasa_al_de_la_version(self):
        # «PostgreSQL» sin versión y después «PostgreSQL» 17: pasa al de la versión, sin otra fila ni quitarse luego
        pg = Software.objects.create(nombre='PostgreSQL')
        aplica_lectura(self.srv, leida('postgresql-17_17.2-1'), self.ahora - timedelta(days=30))
        instalado = self.instalacion('PostgreSQL')
        pg17 = Software.objects.create(nombre='PostgreSQL', version='17')
        resumen = aplica_lectura(self.srv, leida('postgresql-17_17.2-1'), self.ahora)
        self.assertEqual((resumen.software.pasados, resumen.software.nuevos), (1, 0))
        self.assertEqual(SoftwareInstalado.objects.get(pk=instalado.pk).software, pg17)
        self.assertEqual(self.instalados(), {('PostgreSQL', '17', OrigenSoftware.AUTOMATICO)})
        resumen = aplica_lectura(self.srv, leida('postgresql-17_17.2-1'), self.ahora + timedelta(days=10))
        self.assertEqual((resumen.software.al_dia, resumen.software.quitados['viejos']), (1, 0))
        self.assertFalse(pg.instalaciones.exists())

    def test_si_la_maquina_ya_lo_tiene_se_quita(self):
        aplica_lectura(self.srv, leida('Apache Tomcat 9.0.85'), self.ahora)
        automatico = self.instalacion('Apache Tomcat', '9.0.85')
        tomcat = Software.objects.create(nombre='Apache Tomcat', version='9.0')
        a_mano = SoftwareInstalado.objects.create(maquina=self.srv, software=tomcat)
        resumen = aplica_lectura(self.srv, leida('Apache Tomcat 9.0.85'), self.ahora + timedelta(hours=1))
        self.assertFalse(self.sigue(automatico))
        self.assertEqual(eventos(automatico)[0]['motivo'],
                         'Leído por SNMP en «srv-ejemplo»: ahora casa con uno del catálogo escrito a mano')
        self.assertEqual(self.instalados(), {('Apache Tomcat', '9.0', OrigenSoftware.A_MANO)})
        self.assertTrue(self.sigue(a_mano))
        self.assertIn('Quitados de la máquina: 1 que ahora casan con uno del catálogo escrito a mano.',
                      resumen.texto())

    def test_lo_de_una_persona_no_se_quita(self):
        tipo = ContentType.objects.get_for_model(SoftwareInstalado)
        casos = {
            'comentarios': lambda i: SoftwareInstalado.objects.filter(pk=i.pk).update(comentarios='Lo usa la web'),
            'campos_extra': lambda i: SoftwareInstalado.objects.filter(pk=i.pk).update(campos_extra={'clave': 'x'}),
            'nota': lambda i: Nota.objects.create(tipo_objeto=tipo, id_objeto=i.pk, texto='Nota de ejemplo'),
        }
        for que, pon in casos.items():
            with self.subTest(que=que):
                viejo = self.viejo(f'paquete-con-{que}')
                pon(viejo)
                resumen = aplica_lectura(self.srv, leida('openssh-server_1:9.2p1-2_amd64'), self.ahora)
                self.assertTrue(self.sigue(viejo))
                self.assertEqual(([f.pk for f in resumen.software.plan.se_quedan], resumen.software.quitados['viejos']),
                                 ([viejo.pk], 0))
                self.assertIn(' 1 no se quitan: tienen comentarios, campos personalizados o notas de una persona.',
                              resumen.texto())
                SoftwareInstalado.objects.filter(pk=viejo.pk).delete()
        # y lo que una persona le pone mientras se lee, tampoco
        viejo = self.viejo('paquete-con-nota-a-la-vez')
        plan = planifica(self.srv, ['openssh-server_1:9.2p1-2_amd64'], self.ahora, Reglas.actuales())
        self.assertEqual([f.pk for f in plan.viejos], [viejo.pk])
        Nota.objects.create(tipo_objeto=tipo, id_objeto=viejo.pk, texto='Nota de ejemplo')
        self.assertEqual(aplica_plan(plan).quitados['viejos'], 0)
        self.assertTrue(self.sigue(viejo))


class Huerfanos(ConServidor):
    """Lo que dio de alta la lectura y ya no está en ninguna máquina, fuera del catálogo al acabar cada ronda."""

    def automatico(self, nombre='paquete-de-ejemplo', **datos):
        return Software.objects.create(nombre=nombre, version='1.0', automatico=True, **datos)

    def test_se_quita_con_su_historial(self):
        sw = self.automatico()
        r = quita_huerfanos(altas=2)
        self.assertEqual((r.altas, r.quitados, r.error), (2, 1, ''))
        self.assertFalse(Software.objects.filter(pk=sw.pk).exists())
        baja = eventos(sw)[0]
        self.assertEqual((baja['accion'], baja['quien'], baja['motivo']),
                         ('Baja', 'SNMP',
                          'Ya no está instalado en ninguna máquina (lo dio de alta la lectura SNMP o una auditoría)'))
        self.assertEqual(r.texto(),
                         'Catálogo de software: 2 dados de alta y 1 quitados que ya no estaban en ninguna máquina.')
        self.assertEqual(quita_huerfanos().texto(), '')

    def test_lo_de_una_persona_lo_deja(self):
        aplicacion = Aplicacion.objects.create(nombre='Aplicación de ejemplo')
        casos = {
            'licencia': lambda s: Software.objects.filter(pk=s.pk).update(
                licencia=Licencia.objects.create(producto='Licencia de ejemplo', puestos=1)),
            'fabricante': lambda s: Software.objects.filter(pk=s.pk).update(
                fabricante=Fabricante.objects.create(nombre='Fabricante de ejemplo')),
            'fin_soporte': lambda s: Software.objects.filter(pk=s.pk).update(fin_soporte=date(2030, 1, 1)),
            'comentarios': lambda s: Software.objects.filter(pk=s.pk).update(comentarios='Lo usa la web de ejemplo'),
            'campos_extra': lambda s: Software.objects.filter(pk=s.pk).update(campos_extra={'clave': 'valor'}),
            'etiqueta': lambda s: s.etiquetas.add(Etiqueta.objects.create(nombre=f'Etiqueta de {s.nombre}')),
            'nota': lambda s: Nota.objects.create(tipo_objeto=ContentType.objects.get_for_model(Software),
                                                  id_objeto=s.pk, texto='Nota de ejemplo'),
            'despliegue': lambda s: Despliegue.objects.create(aplicacion=aplicacion, maquina=self.srv, sobre=s),
            'instalación': lambda s: SoftwareInstalado.objects.create(maquina=self.srv, software=s,
                                                                      origen=OrigenSoftware.AUTOMATICO),
        }
        for que, pon in casos.items():
            with self.subTest(que=que):
                sw = self.automatico(f'paquete-con-{que}')
                pon(sw)
                self.assertNotIn(sw, huerfanos())
                quita_huerfanos()
                self.assertTrue(Software.objects.filter(pk=sw.pk).exists())

    def test_lo_escrito_a_mano_nunca(self):
        a_mano = Software.objects.create(nombre='Programa de ejemplo', version='1.0')
        self.assertEqual(quita_huerfanos().quitados, 0)
        self.assertTrue(Software.objects.filter(pk=a_mano.pk).exists())

    def test_consultas_fijas(self):
        ContentType.objects.get_for_model(Software)     # la caché de las notas, al borrar

        def consultas(n):
            Software.objects.bulk_create([Software(nombre=f'paquete-{n}-{i}', version='1.0', automatico=True)
                                          for i in range(n)])
            with CaptureQueriesContext(connection) as hechas:
                self.assertEqual(quita_huerfanos().quitados, n)
            return len(hechas)

        self.assertEqual(consultas(3), consultas(30))

    def test_previstos_en_una_consulta(self):
        suelto, quitado, apuntado = self.automatico('suelto'), self.automatico('quitado'), self.automatico('apuntado')
        instalado = SoftwareInstalado.objects.create(maquina=self.srv, software=quitado,
                                                     origen=OrigenSoftware.AUTOMATICO,
                                                     ultima_vez=self.ahora - timedelta(days=30))
        plan = planifica(self.srv, ['apuntado 1.0', 'nuevo-1 1.0', 'nuevo-2 1.0'], self.ahora, Reglas.actuales())
        self.assertEqual(([f.pk for f in plan.viejos], plan.instalar), ([instalado.pk], [apuntado.pk]))
        otro = planifica(None, ['nuevo-1 1.0'], self.ahora, Reglas.actuales())
        with self.assertNumQueries(1):
            r = huerfanos_previstos([plan, otro])
        # suelto y quitado (sin la máquina de la que se quitaría); apuntado se queda
        self.assertEqual((r.altas, r.quitados, r.simulado), (2, 2, True))
        self.assertEqual(r.texto(), 'Catálogo de software: se darían de alta 2 programas distintos y se quitarían 2 '
                                    'que ya no estarían en ninguna máquina.')
        self.assertTrue(Software.objects.filter(pk=suelto.pk).exists())

    def test_si_falla_no_para_la_ronda(self):
        self.automatico()
        fallo = mock.Mock(**{'delete.side_effect': ProtectedError('protegido', set())})
        with mock.patch.object(software, 'huerfanos', return_value=fallo):
            r = quita_huerfanos(altas=1)
        self.assertEqual((r.quitados, r.error), (0, 'ProtectedError'))
        self.assertEqual(r.texto(), 'Catálogo de software: 1 dados de alta. No se han podido quitar los que ya no '
                                    'están en ninguna máquina (ProtectedError); se intenta en la ronda siguiente.')
        r.altas = 0
        self.assertEqual(r.texto(), 'Catálogo de software: no se han podido quitar los que ya no están en ninguna '
                                    'máquina (ProtectedError); se intenta en la ronda siguiente.')


class Simulado(ConServidor):
    def test_sin_escribir_y_en_dos_consultas(self):
        Software.objects.create(nombre='Apache Tomcat', version='9.0')
        aplica_lectura(self.srv, leida('tomcat9_9.0.70-2_all'), self.ahora - timedelta(days=10))
        reglas = Reglas.actuales()
        textos = [f'paquete-{i}_1.0-1_amd64' for i in range(12)] + ['Apache Tomcat 9.0.85']
        antes = (Software.objects.count(), SoftwareInstalado.objects.count(),
                 Software.pgh_event_model.objects.count(), SoftwareInstalado.pgh_event_model.objects.count())
        with self.assertNumQueries(2):
            plan = planifica(self.srv, textos, self.ahora, reglas)
        self.assertEqual(antes, (Software.objects.count(), SoftwareInstalado.objects.count(),
                                 Software.pgh_event_model.objects.count(),
                                 SoftwareInstalado.pgh_event_model.objects.count()))
        self.assertEqual((len(plan.altas), plan.nuevos, len(plan.viejos)), (12, 13, 1))
        prevision = plan.prevision()
        self.assertTrue(prevision.startswith('Software: se apuntarían 13 y se pondrían al día 0; se darían de alta en '
                                             'el catálogo 12: «paquete-0 1.0-1», «paquete-1 1.0-1»'), prevision)
        self.assertIn('«paquete-9 1.0-1» y 2 más.', prevision)
        self.assertNotIn('paquete-10', prevision)
        self.assertIn('Se quitarían de la máquina 1: 1 que no se ven desde hace más de 7 días.', prevision)

    def test_nada_leido(self):
        self.assertEqual(planifica(self.srv, [], self.ahora, Reglas.actuales()).prevision(), '')
