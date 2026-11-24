"""
Pruebas de la búsqueda de personas (personas/busqueda.py): por su login, luego su código y luego su correo, sin
mayúsculas; gana el primer paso que encuentra a alguien (el login de una y el correo de otra es la del login) y
varias en un mismo paso es ambiguo, con las opciones; también las que se crean antes en el mismo libro. Y la de una
fila de la plantilla Personas, por su clave.
"""
from django.core.exceptions import ValidationError
from django.test import TestCase

from importacion import proceso
from importacion.reglas import Pendiente, real
from importacion.tests import excel_con

from . import busqueda
from .models import Contacto


class Busca(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ana = Contacto.objects.create(nombre='Ana Gil', login='ana.gil', codigo='E-1', correo='ana.gil@example.org')
        cls.luis = Contacto.objects.create(nombre='Luis Ortega', codigo='E-2', correo='luis@example.org')
        cls.eva = Contacto.objects.create(nombre='Eva Sanz', correo='eva@example.org')
        # dos que comparten el correo y el código (los de su empresa)
        cls.uno = Contacto.objects.create(nombre='Técnico Uno', login='tecnico.uno', codigo='PRV-9',
                                          correo='soporte@example.org')
        cls.dos = Contacto.objects.create(nombre='Técnica Dos', login='tecnica.dos', codigo='PRV-9',
                                          correo='soporte@example.org')

    def test_por_login_codigo_y_correo_sin_mayusculas(self):
        self.assertEqual(busqueda.busca('  ANA.Gil '), self.ana)
        self.assertEqual(busqueda.busca('e-2'), self.luis)
        self.assertEqual(busqueda.busca('Eva@Example.org'), self.eva)
        self.assertEqual(busqueda.busca('E-1'), self.ana)                   # su código, aunque tenga login
        self.assertEqual(busqueda.busca('luis@example.org'), self.luis)     # y su correo, aunque tenga código
        self.assertIsNone(busqueda.busca(''))
        self.assertIsNone(busqueda.busca(None))

    def test_gana_el_primer_paso_que_encuentra_a_alguien(self):
        """Lo escrito es el login de una y el correo de otra: es la del login."""
        otra = Contacto.objects.create(nombre='Otra Persona', login='ana.gil@example.org')
        self.assertEqual(busqueda.busca('ana.gil@example.org'), otra)
        self.assertEqual(busqueda.busca('ana.gil'), self.ana)
        # y el código de una antes que el correo de otra
        Contacto.objects.create(nombre='Con correo raro', login='raro', correo='x-1@example.org')
        con_codigo = Contacto.objects.create(nombre='Con código raro', codigo='X-1@example.org')
        self.assertEqual(busqueda.busca('x-1@example.org'), con_codigo)

    def test_varias_en_el_mismo_paso_es_ambigua(self):
        with self.assertRaises(busqueda.Ambigua) as e:
            busqueda.busca('soporte@example.org')
        self.assertEqual(str(e.exception), 'hay varias personas con el correo «soporte@example.org»: '
                                           '«tecnico.uno · Técnico Uno», «tecnica.dos · Técnica Dos»')
        self.assertEqual(e.exception.opciones, ['tecnico.uno · Técnico Uno', 'tecnica.dos · Técnica Dos'])
        with self.assertRaisesMessage(busqueda.Ambigua, 'hay varias personas con el código «prv-9»'):
            busqueda.busca('prv-9')
        # solo entre las que se buscan
        self.assertEqual(busqueda.busca('PRV-9', consulta=Contacto.objects.exclude(pk=self.dos.pk)), self.uno)

    def test_no_encontrada(self):
        with self.assertRaisesMessage(busqueda.NoEncontrada,
                                      'no hay ninguna persona con el login, el código o el correo «nadie»'):
            busqueda.busca('nadie')
        with self.assertRaises(busqueda.NoEncontrada):
            busqueda.busca('Ana Gil')                           # por el nombre, no

    def test_muchas_opciones(self):
        for i in range(7):
            Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}', correo='todas@example.org')
        with self.assertRaises(busqueda.Ambigua) as e:
            busqueda.busca('todas@example.org')
        self.assertEqual(len(e.exception.opciones), busqueda.MAX_OPCIONES)
        self.assertTrue(str(e.exception).endswith(' y más'))


class Identifica(TestCase):
    """La de una fila de la plantilla Personas: la que tiene su misma clave (el primero que tenga de login, código y
    correo)."""

    @classmethod
    def setUpTestData(cls):
        cls.ana = Contacto.objects.create(nombre='Ana Gil', login='ana.gil', codigo='PRV-9', correo='ana@example.org')
        cls.sin_login = Contacto.objects.create(nombre='Sin login', codigo='PRV-9')
        cls.solo_correo = Contacto.objects.create(nombre='Solo correo', correo='solo@example.org')

    def test_por_su_clave(self):
        self.assertEqual(busqueda.identifica(login='ANA.GIL'), self.ana)
        self.assertEqual(busqueda.identifica(login='ana.gil', codigo='otro', correo='otro@example.org'), self.ana)
        self.assertEqual(busqueda.identifica(codigo='prv-9'), self.sin_login)       # la que se reconoce por él
        self.assertEqual(busqueda.identifica(correo='Solo@Example.org'), self.solo_correo)
        self.assertEqual(busqueda.clave(' ', ' PRV-9 ', 'x@example.org'), ('codigo', 'PRV-9'))
        self.assertEqual(busqueda.clave(), (None, ''))

    def test_lo_de_despues_en_la_fila_no_se_mira(self):
        """Una fila con su propio login (o código) es otra persona aunque comparta el código o el correo con alguien
        (dos de la misma empresa)."""
        self.assertIsNone(busqueda.identifica(login='luis.gil', codigo='PRV-9'))
        self.assertIsNone(busqueda.identifica(codigo='E-77', correo='ana@example.org'))
        self.assertIsNone(busqueda.identifica())
        # lo que es la clave de otra, aunque sea en otro campo, es ella (no se podría dar de alta: es la misma clave)
        self.assertEqual(busqueda.identifica(login='solo@example.org'), self.solo_correo)

    def test_si_no_es_la_clave_de_nadie_la_unica_que_lo_tiene(self):
        """Una fila con solo el código (o el correo) de alguien que además tiene login es ella; si lo tienen varias, no
        se sabe cuál."""
        self.assertEqual(busqueda.identifica(correo='ANA@example.org'), self.ana)
        Contacto.objects.create(nombre='Luis Gil', login='luis.gil', codigo='E-5')
        self.assertEqual(busqueda.identifica(codigo='e-5').login, 'luis.gil')
        Contacto.objects.create(nombre='Eva Gil', login='eva.gil', codigo='E-5')
        with self.assertRaisesMessage(busqueda.Ambigua, 'hay varias personas con el código «e-5»: «luis.gil · Luis '
                                                        'Gil», «eva.gil · Eva Gil»'):
            busqueda.identifica(codigo='e-5')
        # importa_global: solo por su clave (cada fila es una persona distinta)
        self.assertIsNone(busqueda.identifica(codigo='E-5', solo_su_clave=True))
        self.assertIsNone(busqueda.identifica(correo='ana@example.org', solo_su_clave=True))
        self.assertEqual(busqueda.identifica(codigo='PRV-9', solo_su_clave=True), self.sin_login)


class LasDelMismoLibro(TestCase):
    """Las que crea la hoja Personas de un mismo fichero se encuentran antes de crearlas (Pendiente) por su login, su
    código o su correo, y real() da la de verdad al crearlas."""

    def analisis(self):
        return proceso.Analisis(excel_con({'Personas': [
            ['Nombre *', 'Login', 'Nº de empleado o código', 'Correo'],
            ['Nueva Uno', 'nueva.uno', '', ''],
            ['Nueva Dos', '', 'E-90', ''],
            ['Nueva Tres', '', '', 'Tres@Example.org'],
            ['Nueva Cuatro', 'nueva.cuatro', 'E-91', 'comun@example.org'],
            ['Nueva Cinco', 'nueva.cinco', '', 'comun@example.org'],
        ]}))

    def test_se_encuentran_antes_de_crearlas(self):
        analisis = self.analisis()
        self.assertEqual(analisis.errores, 0, [f.errores for h in analisis.hojas for f in h.filas])
        pendientes = analisis.pendientes
        self.assertEqual(busqueda.busca('NUEVA.UNO', pendientes), Pendiente('contacto', 'nueva.uno'))
        self.assertEqual(busqueda.busca('e-90', pendientes), Pendiente('contacto-codigo', 'E-90'))
        self.assertEqual(busqueda.busca('tres@example.org', pendientes), Pendiente('contacto-correo', 'tres@example.org'))
        with self.assertRaises(busqueda.Ambigua) as e:
            busqueda.busca('comun@example.org', pendientes)
        self.assertEqual(e.exception.opciones, ['nueva.cuatro · Nueva Cuatro (hoja «Personas», fila 5)',
                                                'nueva.cinco · Nueva Cinco (hoja «Personas», fila 6)'])
        with self.assertRaises(busqueda.NoEncontrada):
            busqueda.busca('e-90')                              # sin los del libro, no está
        # con una que ya está en el inventario con el mismo código: ambigua
        Contacto.objects.create(nombre='Ya estaba', login='ya.estaba', codigo='E-91')
        with self.assertRaisesMessage(busqueda.Ambigua, '«ya.estaba · Ya estaba», «nueva.cuatro · Nueva Cuatro (hoja '
                                                        '«Personas», fila 5)»'):
            busqueda.busca('E-91', pendientes)

    def test_real_da_la_de_verdad_al_crearlas(self):
        analisis = self.analisis()
        uno, dos = busqueda.busca('nueva.uno', analisis.pendientes), busqueda.busca('E-90', analisis.pendientes)
        tres = busqueda.busca('TRES@example.org', analisis.pendientes)
        with self.assertRaisesMessage(ValidationError, 'No se ha creado la persona «E-90»'):
            real(dos)
        proceso._crea(analisis.hojas, analisis.resultado)
        self.assertEqual(analisis.resultado['creadas'], 5)
        self.assertEqual(real(dos), Contacto.objects.get(nombre='Nueva Dos'))
        self.assertEqual(real(tres), Contacto.objects.get(nombre='Nueva Tres'))
        self.assertEqual(real(uno).nombre, 'Nueva Uno')
