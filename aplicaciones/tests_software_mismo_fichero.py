"""
Pruebas del software que apunta a lo que se crea en el mismo Excel: la licencia que lo cubre (la hoja «Licencias» va
antes que la del software) y el software de cada máquina que crea la hoja «Software», aunque las dos filas lo
escriban con otras tildes o mayúsculas.
"""
from importacion.reglas import orden
from importacion.tests import excel_con
from licencias.models import Licencia

from .models import Software
from .tests_software_importar import ConImportar


class MismoFichero(ConImportar):
    def excel(self, hojas):
        return self.revisa(excel_con(hojas), nombre='inventario.xlsx')

    def test_orden_de_las_hojas(self):
        claves = orden()
        self.assertLess(claves.index('licencias'), claves.index('software'))
        self.assertLess(claves.index('software'), claves.index('software-instalado'))
        # el software de cada máquina, después de todas las máquinas
        self.assertTrue(all(claves.index(c) < claves.index('software-instalado') for c in claves
                            if c.startswith('categoria-')))

    def test_la_licencia_que_lo_cubre_viene_en_el_mismo_excel(self):
        importacion, filas, r = self.excel({
            'Software': [['Nombre *', 'Versión', 'Licencia'], ['Gestor Inventado', '3', 'producto inventado x']],
            'Licencias': [['Producto *', 'Nº de contrato o referencia'], ['Producto Inventado X', 'EXP-2026-0100']],
        })
        self.assertEqual([h.titulo for h in r.context['analisis'].hojas], ['Licencias', 'Software'])
        self.assertEqual([(f.estado, f.errores) for f in filas], [('nueva', []), ('nueva', [])])
        self.assertEqual(self.importa(importacion, r)['creadas'], 2)
        self.assertEqual(Software.objects.get(nombre='Gestor Inventado').licencia,
                         Licencia.objects.get(producto='Producto Inventado X'))

    def test_varias_licencias_con_ese_producto(self):
        # una en el inventario (sin contrato) y otra en el fichero: la que no tiene contrato, con aviso; dos en
        # el fichero, las dos con contrato: no se sabe cuál es
        _, filas, _ = self.excel({
            'Licencias': [['Producto *', 'Nº de contrato o referencia'], ['Visio 2021', 'EXP-2026-0101'],
                          ['Producto Doble', 'EXP-2026-0102'], ['Producto Doble', 'EXP-2026-0103']],
            'Software': [['Nombre *', 'Versión', 'Licencia'], ['Visio', '2021', 'Visio 2021'],
                         ['Doble', '1', 'Producto Doble']],
        })
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'nueva', 'nueva', 'error'])
        self.assertEqual(filas[3].avisos, ['Hay más licencias «Visio 2021»: se usa la que no tiene contrato.'])
        self.assertEqual(filas[3].datos['licencia'], self.d.licencia_perpetua)
        self.assertIn('Licencia: hay varias licencias «Producto Doble»: escribe «Producto Doble · EXP-2026-0102» o '
                      '«Producto Doble · EXP-2026-0103»', filas[4].errores)

    def test_una_licencia_del_fichero_con_errores_no_vale(self):
        _, filas, _ = self.excel({
            'Licencias': [['Producto *', 'Puestos'], ['Producto Roto', 'muchos']],
            'Software': [['Nombre *', 'Versión', 'Licencia'], ['Roto', '1', 'Producto Roto']],
        })
        self.assertEqual([f.estado for f in filas], ['error', 'error'])
        self.assertIn('Licencia: no existe la licencia «Producto Roto» (Licencias)', filas[1].errores)

    def test_el_software_de_la_otra_hoja_con_otras_tildes(self):
        importacion, filas, r = self.excel({
            'Software': [['Nombre *', 'Versión'], ['Café Server', '2RC'], ['Ñandú', '']],
            'Software instalado': [['Máquina *', 'Software *', 'Versión'], ['srv-web', 'cafe server', '2rc'],
                                   ['esxi01', 'NANDU', '']],
        })
        self.assertEqual([f.estado for f in filas], ['nueva'] * 4)
        self.assertFalse(any('Se creará el software' in a for f in filas for a in f.avisos))   # lo crea la otra hoja
        resultado = self.importa(importacion, r)
        self.assertEqual((resultado['creadas'], resultado['errores']), (4, 0))
        self.assertEqual(sorted(str(s) for s in Software.objects.filter(nombre__in=['Café Server', 'Ñandú'])),
                         ['Café Server 2RC', 'Ñandú'])
        self.assertEqual([i.maquina.nombre for i in Software.objects.get(nombre='Café Server').instalaciones.all()],
                         ['srv-web'])
        self.assertEqual([i.maquina.nombre for i in Software.objects.get(nombre='Ñandú').instalaciones.all()],
                         ['esxi01'])
        self.assertFalse(Software.objects.filter(nombre__iexact='cafe server').exists())
