"""
Lo que hace maquinas 0005 con los fabricantes y los modelos de una base con datos, sin perder nada: los que repiten el
nombre de otro más antiguo con otras mayúsculas o con espacios a los lados (estos, dentro de su fabricante) llevan
« (2)», « (3)»..., con el de antes en sus comentarios; ninguno se pierde y los demás no cambian. Parte de las migraciones
iniciales, con lo que dejaba escribir la web entonces; va hacia delante, hacia atrás y otra vez. Todo inventado.
"""
from nucleo.historial import eventos

from .pruebas import DesdeLaMigracion


class FabricantesYModelosSinRepetir(DesdeLaMigracion):
    """0005: desde las iniciales (el nombre del fabricante, único con mayúsculas; el del modelo, dentro de su
    fabricante, igual)."""
    ANTES = ('maquinas', '0004_datos_iniciales')

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Fab, Mod = antes.get_model('maquinas', 'Fabricante'), antes.get_model('maquinas', 'Modelo')
        hp = Fab.objects.create(nombre='HP', comentarios='El de los portátiles')
        hp_2 = Fab.objects.create(nombre='hp')
        Fab.objects.create(nombre='hp (2)')                     # ya ocupa el que le tocaría
        acme = Fab.objects.create(nombre=' Acme ')
        acme_2 = Fab.objects.create(nombre='ACME')
        hpe = Fab.objects.create(nombre='HPE')                  # otra empresa: no se toca
        elite = Mod.objects.create(fabricante=hp, nombre='EliteDesk 800', part_number='EL-800')
        elite_2 = Mod.objects.create(fabricante=hp, nombre='elitedesk 800', comentarios='Comprado en 2024')
        probook = Mod.objects.create(fabricante=hp, nombre='ProBook 450')
        probook_2 = Mod.objects.create(fabricante=hp, nombre='ProBook 450 ')
        de_otro = Mod.objects.create(fabricante=hp_2, nombre='EliteDesk 800')        # de otro fabricante: no se toca

        _, salida = self.migra()
        from .models import Fabricante, Modelo
        nombres = {f.pk: (f.nombre, f.comentarios) for f in Fabricante.objects.all()}
        self.assertEqual(nombres[hp.pk], ('HP', 'El de los portátiles'))
        self.assertEqual(nombres[hp_2.pk], ('hp (3)', 'Se llamaba «hp»: otro fabricante tenía el mismo nombre con '
                                                      'otras mayúsculas o espacios (migración).'))
        self.assertEqual(nombres[acme.pk][0], ' Acme ')                         # el más antiguo, como estaba
        self.assertEqual(nombres[acme_2.pk][0], 'ACME (2)')                    # con sus mayúsculas
        self.assertEqual(nombres[hpe.pk][0], 'HPE')
        modelos = {m.pk: (m.nombre, m.comentarios, m.part_number) for m in Modelo.objects.all()}
        self.assertEqual(modelos[elite.pk], ('EliteDesk 800', '', 'EL-800'))
        self.assertEqual(modelos[elite_2.pk], ('elitedesk 800 (2)', 'Comprado en 2024\n\nSe llamaba «elitedesk 800»: '
                                               'otro modelo del mismo fabricante tenía el mismo nombre con otras '
                                               'mayúsculas o espacios (migración).', ''))
        self.assertEqual(modelos[probook.pk][0], 'ProBook 450')
        self.assertEqual(modelos[probook_2.pk][0], 'ProBook 450 (2)')
        self.assertEqual(modelos[de_otro.pk][0], 'EliteDesk 800')
        self.assertIn('Fabricantes renombrados (2): «hp» → «hp (3)», «ACME» → «ACME (2)»', salida.getvalue())
        self.assertIn('Modelos de equipo renombrados (2): «elitedesk 800» → «elitedesk 800 (2)», «ProBook 450 » → '
                      '«ProBook 450 (2)»', salida.getvalue())
        # el cambio, en su historial, de la mano de «Migración»
        historial = eventos(Fabricante.objects.get(pk=hp_2.pk))
        self.assertEqual((historial[0]['quien'], historial[0]['accion']), ('Migración', 'Cambio'))
        self.assertIn(('Nombre', 'hp', 'hp (3)'), historial[0]['cambios'])
        # hacia atrás no deshace nada (los nombres valen también con la regla de antes), y otra vez, nada más cambia
        self.migra(self.ANTES)
        _, salida = self.migra()
        self.assertNotIn('renombrados', salida.getvalue())
        self.assertEqual({f.pk: (f.nombre, f.comentarios) for f in Fabricante.objects.all()}, nombres)
        self.assertEqual({m.pk: (m.nombre, m.comentarios, m.part_number) for m in Modelo.objects.all()}, modelos)
