"""
El buscador de arriba encuentra las máquinas también por su modelo: el nombre del modelo, su part number y su
fabricante (como «Buscar» de la lista de máquinas).
"""
from django.urls import reverse

from maquinas.models import Fabricante, Maquina, Modelo

from .pruebas import ConsultasFijas, PruebaWeb


def maquina_con_modelo(d, nombre, fabricante, modelo, part_number=''):
    f, _ = Fabricante.objects.get_or_create(nombre=fabricante)
    m, _ = Modelo.objects.get_or_create(fabricante=f, nombre=modelo, defaults={'part_number': part_number})
    return Maquina.objects.create(nombre=nombre, categoria=d.categorias['Firewall'], sede=d.sede, modelo=m)


class BuscadorDeArribaPorModelo(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        maquina_con_modelo(cls.d, 'perimetro-norte', 'Zentrova Redes', 'Zéntrogate 200F', 'ZG-200F-EU')
        maquina_con_modelo(cls.d, 'perimetro-sur', 'Zentrova Redes', 'Zéntroweb 400E')
        maquina_con_modelo(cls.d, 'otro-cortafuegos', 'Quimerix', 'QX-10')

    def encontradas(self, q):
        return self.abre(reverse('buscar'), data={'q': q})

    def test_por_el_nombre_del_modelo_sin_tildes_ni_mayusculas(self):
        for q in ('zentrogate', 'ZÉNTROGATE 200F', '200f'):
            with self.subTest(q=q):
                r = self.encontradas(q)
                self.assertContains(r, 'perimetro-norte')
                self.assertNotContains(r, 'perimetro-sur')
                self.assertNotContains(r, 'otro-cortafuegos')

    def test_por_el_fabricante_del_modelo(self):
        r = self.encontradas('zentrova')
        self.assertContains(r, 'perimetro-norte')
        self.assertContains(r, 'perimetro-sur')
        self.assertNotContains(r, 'otro-cortafuegos')

    def test_por_el_part_number(self):
        r = self.encontradas('ZG-200F')
        self.assertContains(r, 'perimetro-norte')
        self.assertNotContains(r, 'perimetro-sur')


class ConsultasDelBuscadorPorModelo(ConsultasFijas):
    def test_no_crecen(self):
        def crea(desde, hasta):
            for i in range(desde, hasta):
                maquina_con_modelo(self.d, f'zg-{i}', 'Zentrova Redes', f'Zéntrogate {i}')
        self.no_crecen([reverse('buscar') + '?q=zentrova', reverse('buscar') + '?q=zentrogate'], crea)
