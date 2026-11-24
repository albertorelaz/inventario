"""
Etiquetas: el nombre, único sin mirar las mayúsculas y sin los separadores de las plantillas; el color, con o sin #
(vacío, gris), y «Se usa en», con los desplegables de cada tabla.
"""

from django.core.exceptions import ValidationError
from django.urls import reverse

from .ficha import url_de
from .models import COLOR_POR_DEFECTO, Etiqueta, tablas_con_etiquetas
from .pruebas import PruebaWeb
from .urls import EtiquetaFormulario


class NombreYColor(PruebaWeb):
    def guarda(self, **datos):
        return self.client.post(url_de(Etiqueta, 'nuevo'), {'nombre': 'Nueva', 'color': '', **datos})

    def test_el_nombre_no_se_repite_aunque_cambien_las_mayusculas(self):
        r = self.guarda(nombre='INFORMÁTICA')
        self.assertEqual(r.status_code, 200)
        self.assertIn('Ya hay una etiqueta con ese nombre', r.context['form'].errors['nombre'][0])
        self.assertEqual(Etiqueta.objects.filter(nombre__iexact='informática').count(), 1)
        # al editarla, la misma
        r = self.client.post(url_de(Etiqueta, 'editar', self.d.etiqueta.pk), {'nombre': 'informática', 'color': '2196f3'})
        self.assertEqual(r.status_code, 302)

    def test_sin_los_separadores_de_las_plantillas(self):
        for nombre in ('Red, comunicaciones', 'Uno; dos', 'Dos\nlíneas'):
            with self.subTest(nombre=nombre):
                r = self.guarda(nombre=nombre)
                self.assertEqual(r.status_code, 200)
                self.assertIn('Sin comas', r.context['form'].errors['nombre'][0])
        self.assertFalse(Etiqueta.objects.exclude(pk=self.d.etiqueta.pk).exists())

    def test_el_color_con_almohadilla_y_vacio_gris(self):
        self.assertEqual(self.guarda(nombre='Con', color='#E53935').status_code, 302)
        self.assertEqual(self.guarda(nombre='Sin').status_code, 302)
        self.assertEqual(Etiqueta.objects.get(nombre='Con').color, 'e53935')
        self.assertEqual(Etiqueta.objects.get(nombre='Sin').color, COLOR_POR_DEFECTO)
        self.assertIn('color', self.guarda(nombre='Mala', color='#12345').context['form'].errors)

    def test_importar_una_que_ya_esta_con_otras_mayusculas(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.client.post(reverse('importacion:subir'), {'plantilla': 'etiquetas', 'fichero': SimpleUploadedFile(
            'etiquetas.csv', 'Nombre *;Color\r\nINFORMÁTICA;\r\nRedes;#43A047\r\n'.encode('utf-8-sig'))})
        filas = self.abre(r['Location']).context['analisis'].hojas[0].filas
        self.assertEqual([f.estado for f in filas], ['existe', 'nueva'], [f.errores for f in filas])


class SeUsaEn(PruebaWeb):
    """«Se usa en»: en qué tablas sale cada etiqueta (vacío = en todas). Cada desplegable enseña solo las suyas."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.de_personas = Etiqueta.objects.create(nombre='Teletrabajo', se_usa_en=['personas.Contacto'])
        cls.de_maquinas = Etiqueta.objects.create(nombre='Préstamo', se_usa_en=['maquinas.Maquina', 'red.Segmento'])

    def opciones(self, campo):
        return {texto for valor, texto in campo.widget.choices if valor}

    def test_las_opciones_son_las_tablas_con_etiquetas(self):
        tablas = dict(tablas_con_etiquetas())
        for tabla in ('maquinas.Maquina', 'red.Segmento', 'red.DireccionIP', 'aplicaciones.Aplicacion'):
            self.assertIn(tabla, tablas)
        self.assertEqual(tablas['maquinas.Maquina'], 'Máquinas')
        self.assertNotIn('nucleo.Nota', tablas)

    def test_se_escribe_por_su_nombre_o_su_clave(self):
        r = self.client.post(url_de(Etiqueta, 'nuevo'), {'nombre': 'Aula', 'se_usa_en': ['maquinas.Maquina']})
        self.assertEqual(r.status_code, 302)
        campo = EtiquetaFormulario.base_fields['se_usa_en']
        self.assertEqual(campo.clean('segmentos, MAQUINAS; '.replace(';', ',')), ['maquinas.Maquina', 'red.Segmento'])
        self.assertEqual(campo.clean(['red.Segmento', 'Máquinas', 'segmentos']), ['maquinas.Maquina', 'red.Segmento'])
        with self.assertRaisesMessage(ValidationError, '«Cocinas» no es ninguno de estos: Aplicaciones'):
            campo.clean('Máquinas, Cocinas')
        self.assertEqual(campo.clean(''), [])

    def test_la_ficha_la_lista_y_el_historial_con_los_nombres(self):
        r = self.abre(self.de_maquinas.get_absolute_url())
        campos = {c['etiqueta']: c['valor'] for c in r.context['campos']}
        self.assertEqual(campos['Se usa en'], 'Máquinas, Segmentos')
        r = self.abre(self.d.etiqueta.get_absolute_url())
        campos = {c['etiqueta']: c for c in r.context['campos']}
        self.assertEqual((campos['Se usa en']['valor'], campos['Se usa en']['vacio']), ('En todas las tablas', False))
        lista = self.abre(url_de(Etiqueta, 'lista')).content.decode()
        self.assertIn('Máquinas, Segmentos', lista)
        self.assertIn('En todas las tablas', lista)
        r = self.abre(url_de(Etiqueta, 'historial', self.de_maquinas.pk))
        cambios = [c for e in r.context['eventos'] for c in e['cambios']]
        self.assertIn(('Se usa en', None, 'Máquinas, Segmentos'), cambios)

    def test_filtrar_las_de_una_tabla(self):
        r = self.abre(url_de(Etiqueta, 'lista') + '?se_usa_en=maquinas.Maquina')
        self.assertEqual({e.nombre for e in r.context['table'].data}, {'Informática', 'Préstamo'})

    def test_cada_desplegable_solo_las_suyas(self):
        from maquinas.formularios import MaquinaFormulario
        from personas.models import Contacto
        from red.formularios import SegmentoFormulario
        self.assertEqual(self.opciones(MaquinaFormulario().fields['etiquetas']), {'Informática', 'Préstamo'})
        self.assertEqual(self.opciones(SegmentoFormulario().fields['etiquetas']), {'Informática', 'Préstamo'})
        r = self.abre(url_de(Contacto, 'nuevo'))
        self.assertEqual(self.opciones(r.context['form'].fields['etiquetas']), {'Informática', 'Teletrabajo'})

    def test_la_que_ya_tiene_la_fila_sigue_saliendo(self):
        from maquinas.formularios import MaquinaFormulario
        self.d.pc.etiquetas.add(self.de_personas)
        r = self.abre(url_de(type(self.d.pc), 'editar', self.d.pc.pk))
        self.assertIn('Teletrabajo', self.opciones(r.context['form'].fields['etiquetas']))
        self.assertNotIn('Teletrabajo', self.opciones(MaquinaFormulario(instance=self.d.vm).fields['etiquetas']))

    def test_solo_el_desplegable_lo_que_llega_puede_traer_cualquiera(self):
        # una importación no tiene desplegable: vale cualquier etiqueta que exista
        from red.formularios import SegmentoFormulario
        formulario = SegmentoFormulario(data={'red': '10.40.0.0/24', 'estado': 'activo', 'etiquetas': [self.de_personas.pk]})
        self.assertTrue(formulario.is_valid(), formulario.errors)

    def test_el_filtro_de_la_lista_solo_las_suyas_y_las_que_llevan_sus_filas(self):
        from maquinas.models import Maquina
        url = url_de(Maquina, 'lista')
        self.assertEqual(self.opciones(self.abre(url).context['filter'].form.fields['etiquetas']),
                         {'Informática', 'Préstamo'})
        self.d.pc.etiquetas.add(self.de_personas)
        r = self.abre(url + f'?etiquetas={self.de_personas.pk}')
        self.assertIn('Teletrabajo', self.opciones(r.context['filter'].form.fields['etiquetas']))
        self.assertEqual(list(r.context['table'].data), [self.d.pc])

    def sube(self, texto):
        """(importación, filas de su revisión) de un CSV con la plantilla de etiquetas."""
        from django.core.files.uploadedfile import SimpleUploadedFile

        from importacion.models import Importacion
        r = self.client.post(reverse('importacion:subir'), {'plantilla': 'etiquetas', 'fichero': SimpleUploadedFile(
            'etiquetas.csv', texto.encode('utf-8-sig'))})
        return Importacion.objects.order_by('-pk').first(), self.abre(r['Location']).context['analisis'].hojas[0].filas

    def test_importar(self):
        importacion, (buena, vacia, mala) = self.sube('Nombre *;Se usa en\r\nAula;Máquinas, segmentos\r\nLibre;\r\n'
                                                      'Mala;Cocinas\r\n')
        self.assertEqual((buena.estado, vacia.estado, mala.estado), ('nueva', 'nueva', 'error'))
        self.assertTrue(any('«Cocinas» no es ninguno de estos' in e for e in mala.errores), mala.errores)
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        self.assertEqual(Etiqueta.objects.get(nombre='Aula').se_usa_en, ['maquinas.Maquina', 'red.Segmento'])
        self.assertEqual(Etiqueta.objects.get(nombre='Libre').se_usa_en, [])

    def test_lo_exportado_se_vuelve_a_importar(self):
        texto = self.abre(url_de(Etiqueta, 'exportar') + '?formato=csv&q=Préstamo').content.decode('utf-8-sig')
        cabeceras, fila = texto.strip().split('\r\n')
        # por el nombre de cada tabla, como en el menú y en la ficha; no 'maquinas.Maquina, red.Segmento'
        self.assertEqual(dict(zip(cabeceras.split(';'), fila.split(';')))['Se usa en'], 'Máquinas, Segmentos')
        _, (ya,) = self.sube(texto)
        self.assertEqual(ya.estado, 'existe')
        # otro nombre y sin el ID (con él, sería la misma etiqueta renombrada)
        importacion, (otra,) = self.sube(texto.replace('Préstamo', 'Préstamo 2').replace(fila.split(';')[0], ''))
        self.assertEqual(otra.estado, 'nueva', otra.errores)
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        self.assertEqual(Etiqueta.objects.get(nombre='Préstamo 2').se_usa_en, ['maquinas.Maquina', 'red.Segmento'])
