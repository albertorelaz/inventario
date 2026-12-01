"""
Pruebas del software instalado que da el SNMP (snmp/software.py y su paso en aplica.aplica_lectura): qué casa con el
catálogo, que se apunta como Automático sin duplicar, que lo apuntado a mano no se toca, que lo que deja de verse se
queda y que un switch no apunta software. Sin red: las Lecturas se hacen a mano. Las máquinas y el software son
inventados.
"""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from aplicaciones.models import OrigenSoftware, Software, SoftwareInstalado
from maquinas.models import CategoriaMaquina, Maquina
from nucleo.historial import eventos

from . import lectura as L
from .aplica import aplica_lectura
from .software import apunta, casa, preparado


def leida(*nombres, nombre='srv-datos'):
    return L.Lectura(L.Sistema(nombre=nombre), software=[L.SoftwareLeido(n, 4) for n in nombres])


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


class Apunta(TestCase):
    @classmethod
    def setUpTestData(cls):
        servidor = CategoriaMaquina.objects.filter(tipo='servidor').order_by('pk').first()
        cls.srv = Maquina.objects.create(nombre='srv-datos', categoria=servidor)
        cls.switch = Maquina.objects.create(nombre='sw-planta1', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        cls.pg17 = Software.objects.create(nombre='PostgreSQL', version='17')
        cls.tomcat = Software.objects.create(nombre='Apache Tomcat', version='9.0')
        cls.agente = Software.objects.create(nombre='Agente de copias')

    def setUp(self):
        self.ahora = timezone.now().replace(microsecond=0)

    def instalados(self, maquina=None):
        return {(i.software_id, i.origen) for i in SoftwareInstalado.objects.filter(maquina=maquina or self.srv)}

    def test_lo_que_casa_se_apunta_como_automatico(self):
        resumen = aplica_lectura(self.srv, leida('postgresql-17_17.2-1', 'Apache Tomcat 9.0.85', 'libc6 2.36'),
                                 self.ahora)
        self.assertFalse(resumen.de_red)
        self.assertEqual((resumen.casan, resumen.software.nuevos, resumen.software.leidos), (2, 2, 3))
        self.assertEqual(self.instalados(), {(self.pg17.pk, OrigenSoftware.AUTOMATICO),
                                             (self.tomcat.pk, OrigenSoftware.AUTOMATICO)})
        pg = SoftwareInstalado.objects.get(maquina=self.srv, software=self.pg17)
        self.assertEqual((pg.desde, pg.ultima_vez), (timezone.localdate(self.ahora), self.ahora))
        alta, = eventos(pg)
        self.assertEqual((alta['accion'], alta['quien'], alta['motivo']),
                         ('Alta', 'SNMP', 'Leído por SNMP en «srv-datos»'))
        self.assertIn('2 del catálogo (2 apuntados', resumen.texto())

    def test_aplicar_dos_veces_no_duplica(self):
        aplica_lectura(self.srv, leida('PostgreSQL 17', 'postgresql-17_17.2-1'), self.ahora)
        pg = SoftwareInstalado.objects.get(maquina=self.srv, software=self.pg17)
        n_eventos = len(eventos(pg))
        luego = self.ahora + timedelta(hours=1)
        resumen = aplica_lectura(self.srv, leida('PostgreSQL 17'), luego)
        self.assertEqual((resumen.software.nuevos, resumen.software.al_dia, resumen.casan), (0, 1, 1))
        self.assertEqual(SoftwareInstalado.objects.filter(maquina=self.srv).count(), 1)
        pg.refresh_from_db()
        self.assertEqual((pg.ultima_vez, pg.desde), (luego, timezone.localdate(self.ahora)))
        # la última vez visto no cuenta como cambio
        self.assertEqual(len(eventos(pg)), n_eventos)

    def test_lo_apuntado_a_mano_sigue_a_mano(self):
        a_mano = SoftwareInstalado.objects.create(maquina=self.srv, software=self.pg17,
                                                  desde=timezone.localdate() - timedelta(days=30))
        importado = SoftwareInstalado.objects.create(maquina=self.srv, software=self.tomcat,
                                                     origen=OrigenSoftware.IMPORTACION)
        resumen = aplica_lectura(self.srv, leida('PostgreSQL 17', 'Apache Tomcat 9.0.85'), self.ahora)
        self.assertEqual((resumen.software.nuevos, resumen.software.al_dia, resumen.software.de_otro_origen),
                         (0, 0, 2))
        for instalado, origen in ((a_mano, OrigenSoftware.A_MANO), (importado, OrigenSoftware.IMPORTACION)):
            antes = instalado.desde
            instalado.refresh_from_db()
            self.assertEqual((instalado.origen, instalado.ultima_vez, instalado.desde), (origen, None, antes))
        self.assertIn('2 ya apuntados a mano o importados', resumen.texto())

    def test_lo_que_deja_de_verse_se_queda(self):
        aplica_lectura(self.srv, leida('PostgreSQL 17', 'Agente de copias 3'), self.ahora)
        luego = self.ahora + timedelta(days=1)
        aplica_lectura(self.srv, leida('PostgreSQL 17'), luego)
        agente = SoftwareInstalado.objects.get(maquina=self.srv, software=self.agente)
        self.assertEqual((agente.origen, agente.ultima_vez), (OrigenSoftware.AUTOMATICO, self.ahora))
        self.assertEqual(SoftwareInstalado.objects.get(maquina=self.srv, software=self.pg17).ultima_vez, luego)
        # y una lectura sin software no toca nada
        resumen = aplica_lectura(self.srv, leida(), luego + timedelta(days=1))
        self.assertIsNone(resumen.software)
        self.assertEqual(SoftwareInstalado.objects.filter(maquina=self.srv).count(), 2)

    def test_un_switch_no_apunta_software(self):
        resumen = aplica_lectura(self.switch, leida('PostgreSQL 17', nombre='sw-planta1'), self.ahora)
        self.assertTrue(resumen.de_red)
        self.assertIsNone(resumen.software)
        self.assertEqual(resumen.casan, 0)
        self.assertFalse(SoftwareInstalado.objects.filter(maquina=self.switch).exists())

    def test_nada_que_case(self):
        resumen = aplica_lectura(self.srv, leida('libc6 2.36', 'openssh-server'), self.ahora)
        self.assertEqual((resumen.casan, resumen.software.nuevos), (0, 0))
        self.assertFalse(SoftwareInstalado.objects.filter(maquina=self.srv).exists())

    def test_consultas_fijas(self):
        catalogo = preparado()
        aplica_lectura(self.srv, leida('PostgreSQL 17'), self.ahora, catalogo=catalogo)
        # con uno ya apuntado y dos nuevos: la búsqueda, el al día y el alta (con su historial), sin una por programa
        with self.assertNumQueries(3):
            apunta(self.srv, [L.SoftwareLeido(n) for n in ('PostgreSQL 17', 'Apache Tomcat 9.0', 'Agente de copias')],
                   self.ahora, catalogo)
