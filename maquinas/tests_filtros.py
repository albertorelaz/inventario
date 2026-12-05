"""
Los filtros de la lista de máquinas: los visibles en su orden
(Tipo, Física o virtual, Estado sin las retiradas por defecto, Categoría, Fabricante, Modelo, Sistema operativo /
firmware, Sede calculada, Sede del usuario, Sin responsable, Departamento, Proveedor, Criticidad, Garantía, Clúster,
Etiquetas, Sin IP) y los ocultos que abren las demás fichas, que pasan al botón «Añadir» como valor inicial
(INICIALES). El Modelo y el Sistema operativo / firmware, en tests_filtro_modelo.py. Todo inventado.
"""
from urllib.parse import parse_qs, urlparse

from django.urls import reverse

from nucleo.models import Proveedor
from nucleo.pruebas import PruebaWeb
from personas.models import GrupoContactos

from .filtros import MaquinaFiltro
from .models import Maquina

LISTA = reverse('maquinas:maquina_lista')

VISIBLES = ['q', 'tipo_categoria', 'tipo', 'estado', 'categoria', 'fabricante', 'modelo', 'sistema_operativo', 'sede',
            'sede_responsable', 'sin_responsable', 'departamento', 'proveedor', 'criticidad', 'garantia', 'cluster',
            'etiquetas', 'sin_ip']
OCULTOS = ['responsable', 'departamento', 'proveedor', 'sistema_operativo', 'perfil_de_acceso', 'host', 'modelo',
           'cluster', 'sede', 'ubicacion', 'sede_responsable']


def nombres(r):
    return {m.nombre for m in r.context['table'].data}


class Filtros(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.compras = GrupoContactos.objects.create(nombre='Compras')
        cls.vendedor = Proveedor.objects.create(nombre='Vendedor de Filtros')
        cls.vieja = Maquina.objects.create(nombre='pc-filtro-retirada', categoria=d.categorias['Sobremesa'],
                                           estado='retirada', departamento=cls.compras, criticidad='alta')
        cls.compartida = Maquina.objects.create(nombre='pc-filtro-compartida', categoria=d.categorias['Sobremesa'],
                                                departamento=cls.compras, proveedor=cls.vendedor, criticidad='alta',
                                                sistema_operativo=d.debian)

    def test_los_visibles_en_su_orden(self):
        formulario = self.abre(LISTA).context['filter'].form
        visibles = [c.name for c in formulario.visible_fields()]
        self.assertEqual([n for n in visibles if n in VISIBLES], VISIBLES)
        self.assertEqual(formulario.fields['tipo_categoria'].label, 'Tipo')
        self.assertEqual(formulario.fields['tipo'].label, 'Física o virtual')
        self.assertEqual(formulario.fields['sede_responsable'].label, 'Sede del usuario')
        # los que abren otras fichas, sin desplegable (con su etiqueta y una X); el modelo, con el suyo
        self.assertFalse(formulario['modelo'].is_hidden)
        for nombre in ('host', 'responsable', 'software', 'perfil_de_acceso'):
            self.assertTrue(formulario[nombre].is_hidden, nombre)

    def test_los_ocultos_del_contrato_pasan_a_anadir(self):
        for nombre in OCULTOS:
            self.assertIn(nombre, MaquinaFiltro.INICIALES)
            self.assertIn(nombre, MaquinaFiltro.base_filters)
        url = self.abre(f'{LISTA}?tipo_categoria=usuario&departamento={self.compras.pk}').context['url_nuevo']
        self.assertEqual(parse_qs(urlparse(url).query),
                         {'tipo_categoria': ['usuario'], 'departamento': [str(self.compras.pk)]})

    def test_sin_las_retiradas_por_defecto(self):
        self.assertNotIn('pc-filtro-retirada', nombres(self.abre(LISTA)))
        self.assertIn('pc-filtro-retirada', nombres(self.abre(f'{LISTA}?estado=todas')))

    def test_departamento_sistema_operativo_proveedor_y_criticidad(self):
        d = self.d
        casos = {f'departamento={self.compras.pk}': {'pc-filtro-compartida'},
                 f'departamento={self.compras.pk}&estado=todas': {'pc-filtro-compartida', 'pc-filtro-retirada'},
                 f'sistema_operativo={d.debian.pk}': {'pc-filtro-compartida', 'srv-web'},
                 f'proveedor={self.vendedor.pk}': {'pc-filtro-compartida'},
                 'criticidad=alta&estado=todas': {'pc-filtro-compartida', 'pc-filtro-retirada'}}
        for filtro, esperadas in casos.items():
            with self.subTest(filtro):
                self.assertEqual(nombres(self.abre(f'{LISTA}?{filtro}')), esperadas)
        # el departamento y el sistema operativo, desplegables (el departamento, con su ruta)
        formulario = self.abre(LISTA).context['filter'].form
        self.assertIn(self.compras, formulario.fields['departamento'].queryset)
        self.assertIn(d.debian, formulario.fields['sistema_operativo'].queryset)

    def test_tipo_de_categoria_y_ubicacion(self):
        d = self.d
        self.assertEqual(nombres(self.abre(f'{LISTA}?tipo_categoria=servidor')), {'esxi01', 'srv-web'})
        r = self.abre(f'{LISTA}?ubicacion={d.cpd.pk}')
        self.assertEqual(nombres(r), set(Maquina.objects.filter(ubicacion=d.cpd).exclude(Maquina.RETIRADOS)
                                         .values_list('nombre', flat=True)))

    def test_sin_ip_sin_responsable_y_sede_del_usuario(self):
        d = self.d
        sin_ip = nombres(self.abre(f'{LISTA}?sin_ip=true'))
        self.assertIn('pc-filtro-compartida', sin_ip)
        self.assertNotIn(d.vm.nombre, sin_ip)
        self.assertIsNotNone(d.vm.ip_principal_id)
        sin_responsable = nombres(self.abre(f'{LISTA}?sin_responsable=true'))
        self.assertIn('pc-filtro-compartida', sin_responsable)
        self.assertNotIn(d.pc.nombre, sin_responsable)
        d.lucia.sede = d.sede
        d.lucia.save()
        self.assertEqual(nombres(self.abre(f'{LISTA}?sede_responsable={d.sede.pk}')), {d.pc.nombre})
