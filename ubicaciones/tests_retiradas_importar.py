"""
Pruebas de las sedes y ubicaciones retiradas al importar con las plantillas escritas a mano (máquinas y periféricos)
y en las listas desplegables de las plantillas: no se pueden elegir para lo nuevo, como en el formulario, pero lo
que ya está en ellas sigue saliendo como «ya está», sin errores.
"""
from importacion import excel
from importacion.automaticas import valores_de_lista
from maquinas.models import Maquina
from perifericos.models import Periferico

from .models import Sede, Ubicacion
from .tests_catalogo import ConCSV


class RetiradasAlImportar(ConCSV):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.vieja = Sede.objects.create(nombre='Sede vieja', estado='retirada')
        cls.armario = Ubicacion.objects.create(sede=cls.vieja, nombre='Armario 1')      # activa, pero su sede no
        cls.cpd_viejo = Ubicacion.objects.create(sede=cls.vieja, nombre='CPD')          # como el de la sede central
        cls.sotano = Ubicacion.objects.create(sede=cls.d.sede, nombre='Sótano', estado='retirada')
        Sede.objects.create(nombre='Sede futura', estado='planificada')

    def test_maquinas(self):
        filas, resultado = self.importa_csv(
            'Nombre *;Ubicación\r\n'
            'srv-ret01;Sede vieja · Armario 1\r\n'
            'srv-ret02;Sótano\r\n'
            'srv-ret03;CPD\r\n'                 # hay otro en la sede retirada: es el de la central, sin «varias»
            'srv-ret04;Armario 9\r\n', 'maquinas')
        self.assertEqual([f.estado for f in filas], ['error', 'error', 'nueva', 'error'])
        self.assertIn('Ubicación: «Armario 1» está retirada o es de una sede retirada: para lo nuevo ya no se ofrece',
                      filas[0].errores)
        self.assertIn('Ubicación: «Sótano» está retirada o es de una sede retirada: para lo nuevo ya no se ofrece',
                      filas[1].errores)
        self.assertEqual(filas[2].errores, [])
        # por su ruta: el mensaje es el de ubicaciones.rutas
        self.assertTrue(any(e.startswith('Ubicación: ') and '«Armario 9»' in e for e in filas[3].errores),
                        filas[3].errores)
        self.assertEqual(resultado['creadas'], 1)
        self.assertEqual(Maquina.objects.get(nombre='srv-ret03').ubicacion, self.d.cpd)

    def test_perifericos(self):
        filas, resultado = self.importa_csv(
            'Tipo *;Fabricante;Modelo;Nº de serie;Ubicación\r\n'
            f'Monitor;{self.d.lenovo};{self.d.modelo_monitor.nombre};SERIE-RET-1;Sede vieja · CPD\r\n'
            f'Monitor;{self.d.lenovo};{self.d.modelo_monitor.nombre};SERIE-RET-2;Sede central · CPD\r\n', 'perifericos')
        self.assertEqual([f.estado for f in filas], ['error', 'nueva'])
        self.assertIn('está retirada o es de una sede retirada', ' '.join(filas[0].errores))
        self.assertEqual(resultado['creadas'], 1)
        self.assertEqual(Periferico.objects.get(num_serie='SERIE-RET-2').ubicacion, self.d.cpd)

    def test_lo_que_ya_esta_en_una_sigue_saliendo_como_ya_esta(self):
        Maquina.objects.filter(pk=self.d.esxi.pk).update(sede=self.vieja, ubicacion=self.armario)
        filas, resultado = self.importa_csv('Nombre *;Ubicación\r\nesxi01;Sede vieja · Armario 1\r\n',
                                            'maquinas')
        self.assertEqual([(f.estado, f.errores) for f in filas], [('existe', [])])
        self.assertEqual(resultado['creadas'], 0)

    def test_listas_de_las_plantillas(self):
        # con la de la sede retirada fuera, el CPD de la central ya no se repite: va sin la sede
        self.assertEqual(excel.ubicaciones(), ['CPD'])
        self.assertEqual(valores_de_lista('objetos:ubicaciones.Sede'), ['Sede central', 'Sede futura'])
        # en la de la plantilla automática («Dentro de» de Ubicaciones), con su sede, como en los desplegables de la web
        self.assertEqual(valores_de_lista('objetos:ubicaciones.Ubicacion'), ['Sede central · CPD'])
