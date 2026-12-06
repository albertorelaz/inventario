"""
Un id escrito a mano en la dirección de una lista (?modelo=, ?host=, ?tipo=, ?segmento=... y al importar desde una
lista filtrada) con cifras que no son del 0 al 9 («²», «①», «١»), muy largo o con signo: no es de ningún objeto, y la
página sale (vacía o sin ese filtro), nunca un error 500. str.isdigit() da por cifras «²» y «①», que int() no lee
(nucleo.filtros.un_id). Todo inventado.
"""
from django.test import SimpleTestCase
from django.urls import reverse

from nucleo.filtros import MAX_CIFRAS_ID, un_id
from nucleo.models import CampoPersonalizado
from nucleo.pruebas import PruebaWeb
from perifericos.models import TipoPeriferico

# lo que no es un id: cifras de otras escrituras, demasiadas cifras, con signo, con decimales o con espacios
RAROS = ('²', '①', '١', '12²', '9' * 30, '-1', '1.0', ' 1')


class UnId(SimpleTestCase):
    def test_solo_cifras_del_0_al_9(self):
        self.assertEqual(un_id('12'), 12)
        self.assertEqual(un_id(12), 12)
        self.assertEqual(un_id('007'), 7)
        self.assertEqual(un_id('9' * MAX_CIFRAS_ID), int('9' * MAX_CIFRAS_ID))
        for valor in (None, '', 'x', 'null', '9' * (MAX_CIFRAS_ID + 1), *RAROS):
            with self.subTest(valor=valor):
                self.assertIsNone(un_id(valor))


class EnLasListas(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # un campo de un tipo, «Columna en la lista»: con un tipo elegido, la lista de periféricos mira su id
        CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Pulgadas (prueba)', en_lista=True,
                                          tipo_periferico=TipoPeriferico.objects.get(nombre='Monitor'))

    def test_ninguna_pagina_da_error(self):
        maquinas, macs = reverse('maquinas:maquina_lista'), reverse('maquinas:mac_lista')
        perifericos, ips = reverse('perifericos:periferico_lista'), reverse('red:direccionip_lista')
        importar = reverse('importacion:inicio')
        paginas = [
            # los desplegables Modelo y Sistema operativo / firmware (su elegido), en la lista, sus exportaciones y la
            # de una categoría
            *((maquinas, {f: None}) for f in ('modelo', 'sistema_operativo')),
            *((maquinas, {f: None, 'exportar': 'csv'}) for f in ('modelo', 'sistema_operativo')),
            *((reverse('maquinas:maquina_exportar'), {f: None, 'formato': 'csv'}) for f in ('modelo',
                                                                                          'sistema_operativo')),
            (maquinas, {'categoria_nombre': 'Firewall', 'modelo': None, 'sistema_operativo': None}),
            # los filtros ocultos, con su chip
            *((maquinas, {f: None}) for f in ('host', 'responsable', 'software', 'perfil_de_acceso')),
            (macs, {'maquina': None}),
            # el tipo de periférico (con un campo de un tipo en la lista)
            (perifericos, {'tipo': None}), (perifericos, {'tipo': None, 'exportar': 'csv'}),
            # el segmento de las IPs (marca su sitio en el menú)
            (ips, {'segmento': None}),
            # importar desde una lista filtrada (lo que fija en cada fila)
            *((importar, {'plantilla': 'maquinas', f: None}) for f in ('modelo', 'host', 'categoria')),
            (importar, {'plantilla': 'perifericos', 'tipo': None}),
        ]
        for valor in RAROS:
            for url, filtros in paginas:
                datos = {k: valor if v is None else v for k, v in filtros.items()}
                with self.subTest(url=url, datos=datos):
                    # (un tipo de periférico que no son cifras, «-1», es el de un enlace de antes: lleva a la lista)
                    self.assertIn(self.client.get(url, datos).status_code, (200, 302))

    def test_no_es_de_ningun_objeto(self):
        """Con el id de verdad se ve; con «²» delante o detrás, no es él."""
        maquinas = reverse('maquinas:maquina_lista')
        pc = self.d.pc
        r = self.abre(maquinas, data={'host': f'{pc.pk}²'})
        self.assertEqual(len(r.context['table'].data), 0)
        self.assertEqual([c['texto'] for c in r.context['filter'].chips()], [f'Alojada en: {pc.pk}² (no existe)'])
        r = self.abre(maquinas, data={'modelo': f'{pc.modelo_id}²'})
        self.assertFalse(r.context['filter'].is_valid())
        self.assertEqual(len(r.context['table'].data), 0)
        self.assertEqual([c['texto'] for c in r.context['filter'].chips()],
                         [f'Modelo: {pc.modelo_id}² (no existe)'])
        self.assertEqual(self.abre(maquinas, data={'host': pc.pk}).context['filter'].chips()[0]['texto'],
                         f'Alojada en: {pc.nombre}')
