"""
El filtro Fabricante de la lista de máquinas (en «Búsqueda avanzada», también en la de cada categoría): las máquinas
cuyo modelo es de ese fabricante; en el desplegable, los fabricantes que tienen algún modelo. Y al exportar, lo mismo.
Todo inventado.
"""
import csv
import io

from django.urls import reverse

from nucleo.pruebas import PruebaWeb

from .models import Fabricante, Maquina, Modelo

LISTA = reverse('maquinas:maquina_lista')
EXPORTAR = reverse('maquinas:maquina_exportar')
FIREWALL = f'{LISTA}?categoria_nombre=Firewall'


def nombres(r):
    return {m.nombre for m in r.context['table'].data}


class FiltroFabricante(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.redes = Fabricante.objects.create(nombre='Ejemplo Redes')
        Fabricante.objects.create(nombre='Sin Modelos')
        Maquina.objects.create(nombre='fw-fabricante', categoria=cls.d.categorias['Firewall'],
                               modelo=Modelo.objects.create(fabricante=cls.redes, nombre='FW-200E'))

    def test_solo_las_de_ese_fabricante(self):
        d = self.d
        self.assertEqual(nombres(self.abre(f'{LISTA}?fabricante={self.redes.pk}')), {'fw-fabricante'})
        self.assertEqual(nombres(self.abre(f'{LISTA}?fabricante={d.dell.pk}')), {'esxi01', d.pc.nombre})
        self.assertEqual(nombres(self.abre(f'{FIREWALL}&fabricante={self.redes.pk}')), {'fw-fabricante'})
        self.assertEqual(nombres(self.abre(f'{FIREWALL}&fabricante={d.dell.pk}')), set())

    def test_el_desplegable(self):
        d = self.d
        formulario = self.abre(LISTA).context['filter'].form
        self.assertEqual(formulario.fields['fabricante'].label, 'Fabricante')
        self.assertFalse(formulario['fabricante'].is_hidden)
        self.assertEqual(set(formulario.fields['fabricante'].queryset), {d.dell, d.lenovo, self.redes})
        # puesto, abre «Búsqueda avanzada» y cuenta como filtro
        r = self.abre(f'{LISTA}?fabricante={self.redes.pk}')
        self.assertTrue(r.context['hay_filtros'])
        self.assertContains(r, f'name="fabricante" value="{self.redes.pk}" checked><span>Ejemplo Redes</span>')

    def test_al_exportar(self):
        r = self.abre(f'{EXPORTAR}?fabricante={self.redes.pk}&formato=csv')
        filas = list(csv.reader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))
        self.assertEqual([f[filas[0].index('Nombre *')] for f in filas[1:]], ['fw-fabricante'])
