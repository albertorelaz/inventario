"""Pruebas de la revisión de la interfaz en Importar."""
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse

from nucleo.menu import MENU
from nucleo.pruebas import PruebaWeb

from . import automaticas, excel, plantillas


class PlantillasSinRepetir(PruebaWeb):
    def test_dos_peticiones_a_la_vez_no_repiten_las_plantillas(self):
        # con el servidor con hilos, dos peticiones a la vez llenaban la lista dos veces: cada plantilla salía dos
        # veces en Importar (con el mismo id) y el total era mayor. Se simula con una segunda petición que llega
        # mientras la primera aún calcula las automáticas.
        guardadas = list(plantillas._FIJAS)
        self.addCleanup(lambda: plantillas._FIJAS.__setitem__(slice(None), guardadas))
        plantillas._FIJAS.clear()
        original, dentro = automaticas.automaticas, []

        def con_otra_peticion(*args, **kwargs):
            if not dentro:
                dentro.append(True)
                plantillas.todas()
            return original(*args, **kwargs)

        with mock.patch.object(automaticas, 'automaticas', con_otra_peticion):
            claves = [p.clave for p in plantillas.todas()]
        self.assertEqual(len(claves), len(set(claves)))
        r = self.abre(reverse('importacion:inicio'))
        self.assertEqual(r.content.decode().count('id="plantilla-sedes"'), 1)


class SubirUnFichero(PruebaWeb):
    def test_las_plantillas_del_desplegable_agrupadas_por_seccion(self):
        # salían como «sección · hoja»: «Usuarios · Usuarios»
        html = self.abre(reverse('importacion:inicio')).content.decode()
        self.assertNotIn('Usuarios · Usuarios', html)
        self.assertIn('<optgroup label="Personas">', html)
        self.assertIn('<option value="personas">Personas</option>', html)


class InstruccionesDelExcel(SimpleTestCase):
    def test_mandan_a_la_opcion_del_menu_con_su_nombre(self):
        # decían «Administración → Importar desde Excel», y el menú dice «Importar CSV o Excel»
        seccion, texto = next((s, o[0]) for s, _, opciones in MENU if isinstance(opciones, list)
                              for o in opciones if o[1] == 'importacion:inicio')
        self.assertTrue(any(f'{seccion} → {texto}' in linea for linea in excel.INSTRUCCIONES))
