"""
Pruebas de «Lo creado en el mismo libro se completa siempre»: en un Excel de varias
hojas, la fila de una hoja posterior que es lo mismo que una fila nueva de una hoja anterior de la misma tabla lo
completa, también en «Solo altas» (sale «Completa»): rellena lo que aquella deja vacío, añade sus varios a varios y lo
que solo añade (la MAC de una máquina, con completa()). Si dice otra cosa que aquella, o es de otra categoría o de otro
tipo, es un error: serían dos cosas distintas con la misma clave. Todo con datos inventados (MACs 02:...).
"""
from django.urls import reverse

from maquinas.models import Maquina
from perifericos.models import Periferico

from . import proceso
from .tests import excel_con
from .tests_cambios import Cambios

SOBREMESA = ['Nombre *', 'Nº de serie']
SIN_CATEGORIA = ['Nombre *', 'Descripción', 'MAC', 'Etiquetas', 'Estado']


class LoCreadoEnElMismoLibro(Cambios):
    def libro(self, otra=None, serie='S-0201'):
        return {'Sobremesa': [SOBREMESA, ['PC-PLANTA2', serie]],
                'Máquinas sin categoría': [SIN_CATEGORIA, otra or [
                    'pc-planta2', 'Puesto de la planta 2', '02:aa:bb:cc:dd:61', 'Informática', 'Averiada']]}

    def test_en_solo_altas_se_completa(self):
        importacion, analisis = self.sube(self.libro(), cambios=False)
        nueva, = self.filas(analisis, 'Sobremesa')
        completa, = self.filas(analisis, 'Máquinas sin categoría')
        self.assertEqual(nueva.estado, 'nueva')
        self.assertEqual((completa.estado, completa.estado_texto, completa.color), ('completa', 'Completa', 'teal'))
        self.assertIs(completa.completa_a, nueva)
        self.assertEqual(completa.errores, [])
        self.assertEqual(self.cambios(completa), [
            'Descripción: (vacío) → Puesto de la planta 2', 'Etiquetas: (vacío) → Informática',
            'Estado: Activa → Averiada', 'MAC: (vacío) → 02:AA:BB:CC:DD:61'])
        self.assertEqual((analisis.nuevas, analisis.completan, analisis.existentes), (1, 1, 0))
        r = self.abre(importacion.get_absolute_url())
        self.assertContains(r, 'Importar 1 fila nueva y 1 que completa lo nuevo')
        self.assertContains(r, 'Lo crea la hoja «Sobremesa», fila 2: esta fila lo completa.')
        self.assertFalse(Maquina.objects.filter(nombre__iexact='pc-planta2').exists())      # revisar no guarda

        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['completadas'], resultado['errores']), (1, 1, 0))
        pc = Maquina.objects.get(nombre__iexact='pc-planta2')
        self.assertEqual((pc.nombre, pc.num_serie, pc.categoria.nombre, pc.descripcion, pc.estado),
                         ('PC-PLANTA2', 'S-0201', 'Sobremesa', 'Puesto de la planta 2', 'averiada'))
        self.assertEqual([str(m) for m in pc.macs.all()], ['02:AA:BB:CC:DD:61'])
        self.assertEqual([e.nombre for e in pc.etiquetas.all()], ['Informática'])
        hoja = next(h for h in resultado['hojas'] if h['hoja'] == 'Máquinas sin categoría')
        self.assertEqual(hoja['completadas'][0]['texto'], 'PC-PLANTA2')
        self.assertContains(self.abre(importacion.get_absolute_url()), 'Completa</span>PC-PLANTA2')

    def test_en_altas_y_cambios_tambien(self):
        importacion, analisis = self.sube(self.libro())
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['nueva', 'completa'])
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(nombre='PC-PLANTA2').descripcion, 'Puesto de la planta 2')

    def test_sin_nada_que_anadir_ya_esta(self):
        # las hojas van en el orden de reglas.orden(), no en el del fichero: «Sobremesa» antes que la sin categoría
        libro = {'Máquinas sin categoría': [['Nombre *'], ['PC-PLANTA3']], 'Sobremesa': [['Nombre *'], ['PC-PLANTA3']]}
        importacion, analisis = self.sube(libro, cambios=False)
        primera, segunda = (f for h in analisis.hojas for f in h.filas)
        self.assertEqual((primera.hoja, primera.estado), ('Sobremesa', 'nueva'))
        self.assertEqual((segunda.hoja, segunda.estado, segunda.por, segunda.cambios),
                         ('Máquinas sin categoría', 'existe', 'lo crea la hoja «Sobremesa», fila 2', []))
        self.assertEqual(self.importa(importacion)['creadas'], 1)
        self.assertEqual(Maquina.objects.get(nombre='PC-PLANTA3').categoria.nombre, 'Sobremesa')

    def test_si_dice_otra_cosa_es_un_error(self):
        _, analisis = self.sube(self.libro(otra=['PC-PLANTA2', '', '', '', '']) | {
            'Máquinas sin categoría': [['Nombre *', 'Nº de serie'], ['PC-PLANTA2', 'S-0299']]}, cambios=False)
        fila, = self.filas(analisis, 'Máquinas sin categoría')
        self.assertEqual(fila.estado, 'error')
        self.assertEqual(fila.errores, [
            'Repetida en el fichero: la máquina «PC-PLANTA2» ya está en la hoja «Sobremesa», fila 2.',
            'Nº de serie: dice «S-0299» y la hoja «Sobremesa», fila 2, que lo crea, dice «S-0201»'])

    def test_dos_categorias_son_dos_maquinas(self):
        _, analisis = self.sube({'Portátil': [['Nombre *'], ['PC-DOBLE']], 'Sobremesa': [['Nombre *'], ['PC-DOBLE']]},
                                cambios=False)
        portatil, = self.filas(analisis, 'Portátil')
        sobremesa, = self.filas(analisis, 'Sobremesa')
        self.assertEqual((portatil.estado, sobremesa.estado), ('nueva', 'error'))
        self.assertIn('Repetida en el fichero: la hoja «Portátil», fila 2, crea lo mismo con otra categoría '
                      '(«Portátil»)', ' '.join(sobremesa.errores))

    def test_dos_tipos_de_periferico_son_dos(self):
        # el mismo nº de serie en un monitor y en una cámara: no se juntan
        _, analisis = self.sube({'Monitores': [['Nº de serie'], ['SERIE-REPE']],
                                 'Cámaras': [['Nº de serie'], ['SERIE-REPE']]}, cambios=False)
        estados = {h.titulo: [f.estado for f in h.filas] for h in analisis.hojas}
        self.assertEqual(sorted(estados.values()), [['error'], ['nueva']])
        self.assertFalse(Periferico.objects.filter(num_serie='SERIE-REPE').exists())

    def test_si_la_que_lo_crea_tiene_errores(self):
        _, analisis = self.sube({'Sobremesa': [['Nombre *', 'Estado'], ['PC-PLANTA4', 'Rota del todo']],
                                 'Máquinas sin categoría': [['Nombre *', 'Descripción'], ['PC-PLANTA4', 'Otra']]},
                                cambios=False)
        mala, = self.filas(analisis, 'Sobremesa')
        repetida, = self.filas(analisis, 'Máquinas sin categoría')
        self.assertEqual((mala.estado, repetida.estado), ('error', 'error'))
        self.assertEqual(repetida.errores,
                         ['Repetida en el fichero: la máquina «PC-PLANTA4» ya está en la hoja «Sobremesa», fila 2.'])

    def test_en_la_misma_hoja_sigue_siendo_un_error(self):
        _, analisis = self.sube({'Sobremesa': [['Nombre *', 'Nº de serie'], ['PC-PLANTA5', ''], ['pc-planta5', 'S-1']]},
                                cambios=False)
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'error'])

    def test_lo_que_ya_esta_en_el_inventario_no_se_completa_asi(self):
        # el PC ya está: en «Solo altas», las dos filas «Ya está» (no se toca)
        _, analisis = self.sube({'Sobremesa': [['Nombre *'], ['OFICINAPC042']],
                                 'Máquinas sin categoría': [['Nombre *', 'Descripción'], ['OFICINAPC042', 'Otra']]},
                                cambios=False)
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['existe', 'existe'])
        self.assertEqual(Maquina.objects.get(pk=self.d.pc.pk).descripcion, '')

    def test_importa_global_no_completa(self):
        # allí cada fila es una fila de la base de la que viene: una repetida es un error (tests_global)
        contenido = excel_con(self.libro())
        analisis = proceso.Analisis(contenido, grande=True, solo=['categoria-sobremesa', 'sin-categoria'])
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['nueva', 'error'])
        self.assertFalse(any(f.completa_a for h in analisis.hojas for f in h.filas))

    def test_el_resultado_en_la_lista_de_importaciones(self):
        importacion, _ = self.sube(self.libro(), cambios=False)
        self.importa(importacion)
        self.assertContains(self.abre(reverse('importacion:inicio')), '1 completada')
