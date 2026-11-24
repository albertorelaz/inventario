"""
Pruebas de las aplicaciones: las dependencias (en un solo sentido y nunca de sí misma), los colores y textos, y
desplegar una aplicación desde la ficha de una máquina.
"""
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .models import Aplicacion, Despliegue


class Aplicaciones(PruebaWeb):
    def test_dependencias_en_un_sentido(self):
        d = self.d
        self.assertEqual(list(d.portal.depende_de.all()), [d.wiki])
        self.assertEqual(list(d.wiki.necesitada_por.all()), [d.portal])
        self.assertFalse(d.wiki.depende_de.exists())

    def test_no_puede_depender_de_si_misma(self):
        r = self.abre(url_de(Aplicacion, 'editar', self.d.wiki.pk))
        opciones = r.context['form'].fields['depende_de'].queryset
        self.assertNotIn(self.d.wiki, opciones)
        self.assertIn(self.d.portal, opciones)

    def test_colores_y_textos(self):
        d = self.d
        self.assertEqual((d.portal.color_criticidad(), d.wiki.color_criticidad()), ('red', 'orange'))
        self.assertEqual(Aplicacion(nombre='x').color_criticidad(), 'secondary')
        self.assertEqual((d.despliegue.color_funcion(), str(d.despliegue)), ('blue', 'WIKI en srv-web'))
        self.assertEqual({c: n for c, _, _, n in d.wiki.pestanas_extra()}, {'despliegues': 1})

    def test_desplegar_desde_la_ficha_de_la_maquina(self):
        esxi = self.d.esxi
        url = url_de(Despliegue, 'nuevo') + f'?maquina={esxi.pk}&volver={esxi.get_absolute_url()}'
        r = self.client.post(url, {'aplicacion': self.d.portal.pk, 'maquina': esxi.pk, 'entorno': 'produccion',
                                   'funcion': 'Backend', 'puerto': 8080})
        self.assertRedirects(r, esxi.get_absolute_url())
        self.assertEqual(list(Despliegue.objects.filter(maquina=esxi).values_list('funcion', 'puerto')),
                         [('Backend', 8080)])
