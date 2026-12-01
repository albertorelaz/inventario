"""
El máximo de filas de una importación desde la página (INVENTARIO_MAX_FILAS_IMPORTACION, lectura.MAX_FILAS) vale igual
para un CSV que para un Excel: en segundo plano, un CSV no se queda en las MAX_FILAS_LEIDAS filas de lo que se lee en
la petición (lo comprobó el contenedor tareas con uno de 20.000 sedes).
"""
from unittest import mock

from django.test import TestCase

from . import lectura, proceso


def csv_de_sedes(n):
    return ('Nombre *;Estado\n' + ''.join(f'Sede {i};Activa\n' for i in range(n))).encode('utf-8')


class UnCSVEnSegundoPlano(TestCase):
    def test_pasa_de_las_filas_que_se_leen_en_la_peticion(self):
        contenido = csv_de_sedes(30)
        with mock.patch.object(lectura, 'MAX_FILAS_LEIDAS', 10):
            # en la petición, como siempre: no se lee más allá
            with self.assertRaisesMessage(lectura.FicheroInvalido, 'llega más allá de la fila 10'):
                lectura.lee(contenido, 'sedes')
            # en segundo plano (y en importa_global), entero
            [hoja], otras = lectura.lee(contenido, 'sedes', grande=True)
        self.assertEqual(len(hoja.filas), 30)
        self.assertEqual(otras, [])

    def test_y_tiene_el_maximo_de_filas(self):
        with mock.patch.object(lectura, 'MAX_FILAS_LEIDAS', 10), mock.patch.object(lectura, 'MAX_FILAS', 20):
            with self.assertRaisesMessage(lectura.FicheroInvalido, 'INVENTARIO_MAX_FILAS_IMPORTACION'):
                lectura.lee(csv_de_sedes(21), 'sedes', grande=True)
            [hoja], _ = lectura.lee(csv_de_sedes(20), 'sedes', grande=True)
        self.assertEqual(len(hoja.filas), 20)


class LaRevisionEnSegundoPlano(TestCase):
    def test_lee_el_csv_entero(self):
        with mock.patch.object(lectura, 'MAX_FILAS_LEIDAS', 10):
            with self.assertRaises(lectura.FicheroInvalido):
                proceso.Analisis(csv_de_sedes(30), plantilla='sedes')
            a = proceso.Analisis(csv_de_sedes(30), plantilla='sedes', segundo_plano=True)
        [hoja] = a.hojas
        self.assertEqual((len(hoja.filas), hoja.nuevas, hoja.errores), (30, 30, 0))
