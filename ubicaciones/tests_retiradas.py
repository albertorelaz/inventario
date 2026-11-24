"""
Pruebas de las sedes y ubicaciones retiradas: no salen en los desplegables de lo nuevo (máquinas, clústeres,
segmentos, periféricos, ubicaciones), lo que ya está en ellas las sigue enseñando con un aviso, y los filtros de las
listas sí las enseñan (para encontrar lo que queda en ellas).
"""
from maquinas.formularios import ClusterFormulario, MaquinaFormulario
from maquinas.models import Maquina
from nucleo.ficha import url_de
from perifericos.formularios import PerifericoFormulario
from red.formularios import SegmentoFormulario

from .formularios import UbicacionFormulario
from .models import Sede, Ubicacion
from .tests_catalogo import ConCSV


class Retiradas(ConCSV):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.vieja = Sede.objects.create(nombre='Sede vieja', estado='retirada')
        cls.almacen = Ubicacion.objects.create(sede=cls.vieja, nombre='Almacén')         # activa, pero su sede no
        cls.sotano = Ubicacion.objects.create(sede=cls.d.sede, nombre='Sótano', estado='retirada')
        cls.planificada = Sede.objects.create(nombre='Sede futura', estado='planificada')

    def opciones(self, formulario, campo):
        return {str(o) for o in formulario.fields[campo].queryset}

    def test_no_salen_en_lo_nuevo(self):
        for formulario, campo in ((MaquinaFormulario(), 'sede'), (ClusterFormulario(), 'sede'),
                                  (SegmentoFormulario(), 'sede'), (UbicacionFormulario(), 'sede')):
            with self.subTest(formulario=type(formulario).__name__):
                self.assertEqual(self.opciones(formulario, campo), {'Sede central', 'Sede futura'})
        for formulario, campo in ((MaquinaFormulario(), 'ubicacion'), (PerifericoFormulario(), 'ubicacion'),
                                  (UbicacionFormulario(), 'padre')):
            with self.subTest(formulario=type(formulario).__name__):
                self.assertEqual(self.opciones(formulario, campo), {'CPD'})
        r = self.abre(url_de(Maquina, 'nuevo'))
        self.assertNotContains(r, 'Sede vieja')
        self.assertNotContains(r, 'Sótano')

    def test_lo_que_ya_esta_en_ellas_las_sigue_ensenando_con_aviso(self):
        esxi = self.d.esxi
        Maquina.objects.filter(pk=esxi.pk).update(sede=self.vieja, ubicacion=self.almacen)
        esxi.refresh_from_db()
        formulario = MaquinaFormulario(instance=esxi)
        self.assertEqual(self.opciones(formulario, 'sede'), {'Sede central', 'Sede futura', 'Sede vieja'})
        self.assertEqual(self.opciones(formulario, 'ubicacion'), {'CPD', 'Almacén'})
        self.assertIn('«Sede vieja» está retirada', formulario.fields['sede'].help_text)
        self.assertIn('«Almacén» está retirada', formulario.fields['ubicacion'].help_text)
        self.assertNotIn('retirada', MaquinaFormulario(instance=self.d.pc).fields['sede'].help_text)
        r = self.abre(url_de(Maquina, 'editar', esxi.pk))
        self.assertContains(r, 'Sede vieja')
        self.assertContains(r, 'para lo nuevo ya no se ofrece')
        # y la propia ubicación retirada se puede seguir editando sin moverla
        r = self.client.post(url_de(Ubicacion, 'editar', self.almacen.pk),
                             {'sede': self.vieja.pk, 'nombre': 'Almacén', 'estado': 'activa', 'comentarios': 'Vacío'})
        self.assertEqual(r.status_code, 302)

    def test_no_se_pueden_elegir_a_mano(self):
        r = self.client.post(url_de(Ubicacion, 'nuevo'), {'sede': self.vieja.pk, 'nombre': 'Sala', 'estado': 'activa'})
        self.assertContains(r, 'Esa opción no se puede elegir: está retirada o no existe.')
        self.assertFalse(Ubicacion.objects.filter(nombre='Sala').exists())
        filas, resultado = self.importa_csv('Sede *;Nombre *\r\nSede vieja;Sala\r\nSede central;Sala\r\n', 'ubicaciones')
        self.assertEqual([f.estado for f in filas], ['error', 'nueva'])
        self.assertIn('está retirada', ' '.join(filas[0].errores))
        self.assertEqual(resultado['creadas'], 1)

    def test_lo_exportado_de_una_retirada_se_reimporta_como_ya_esta(self):
        texto = self.abre(url_de(Ubicacion, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.assertIn('Sede vieja', texto)
        filas, resultado = self.importa_csv(texto, 'ubicaciones')
        self.assertEqual({f.texto: f.estado for f in filas}, {'CPD': 'existe', 'Sótano': 'existe', 'Almacén': 'existe'})
        self.assertEqual(resultado['creadas'], 0)

    def test_los_filtros_de_las_listas_si_las_ensenan(self):
        r = self.abre(url_de(Ubicacion, 'lista'))
        self.assertIn(self.vieja, r.context['filter'].form.fields['sede'].queryset)
        r = self.abre(url_de(Ubicacion, 'lista') + f'?sede={self.vieja.pk}')
        self.assertEqual([u.nombre for u in r.context['table'].data], ['Almacén'])
