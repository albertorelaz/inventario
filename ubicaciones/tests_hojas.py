"""
Pruebas de las hojas de sedes y ubicaciones en un Excel de varias hojas (el global): van delante de las personas (su
responsable es una persona, que en importa_global se pone al acabar: importacion/orden.py), de lo que está en una
sede (clústeres, segmentos) y de las máquinas, y el «Dentro de» de una ubicación dentro de una de otra sede (lo que
entró así con un Excel de inventario: importa_global lo carga tal cual) se exporta con la sede de la otra delante.
"""
from django.test import TestCase

from importacion import exportar
from importacion.plantillas import por_clave
from importacion.reglas import orden
from nucleo.models import Ajustes

from .models import Sede, Ubicacion


class Orden(TestCase):
    def test_delante_de_las_personas_y_de_lo_que_esta_en_ellas(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})     # sin él, los VRF no tienen plantilla
        claves = orden()
        posicion = {c: claves.index(c) for c in ('sedes', 'ubicaciones', 'grupos-de-personas', 'personas', 'clusteres',
                                                  'segmentos', 'categoria-servidor', 'monitores', 'direcciones-ip')}
        self.assertEqual(sorted(posicion, key=posicion.get), list(posicion))
        self.assertLess(claves.index('etiquetas'), posicion['sedes'])
        self.assertLess(claves.index('vrf'), posicion['segmentos'])


class DentroDeOtraSede(TestCase):
    def test_se_exporta_con_su_sede(self):
        central, norte = Sede.objects.create(nombre='Sede central'), Sede.objects.create(nombre='Sede norte')
        planta = Ubicacion.objects.create(sede=central, padre=Ubicacion.objects.create(sede=central, nombre='Edificio B'),
                                          nombre='Planta 1')
        Ubicacion.objects.create(sede=central, padre=planta, nombre='Sala')
        Ubicacion.objects.create(sede=norte, padre=planta, nombre='Hueco')      # la web ya no lo deja
        p = por_clave('ubicaciones')
        titulos = [c.titulo for c in p.en_fichero]          # con la columna ID delante
        dentro = titulos.index('Dentro de')
        filas = {f[titulos.index('Nombre')]: f[dentro]
                 for f in exportar.filas(p, Ubicacion.objects.order_by('pk'))}
        self.assertEqual(filas, {'Edificio B': '', 'Planta 1': 'Edificio B', 'Sala': 'Edificio B / Planta 1',
                                 'Hueco': 'Sede central · Edificio B / Planta 1'})
