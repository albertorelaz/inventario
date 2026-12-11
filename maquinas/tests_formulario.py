"""
El formulario de la máquina: primero el tipo de su categoría, y el desplegable Categoría
solo con las de ese tipo (htmx lo vuelve a llenar al cambiarlo); ya filtrado al editar y al venir de «Añadir» en la
lista de una categoría o de un tipo; los grupos en su orden; lo que el descubrimiento pone se
puede cambiar a mano, salvo el clúster de una virtual alojada. Todo inventado.
"""
from django.urls import reverse

from nucleo.pruebas import PruebaWeb

from .formularios import MaquinaFormulario
from .models import CategoriaMaquina, Maquina

NUEVA = reverse('maquinas:maquina_nuevo')


def categorias(formulario):
    return set(formulario.fields['categoria'].queryset.values_list('tipo', flat=True))


class Formulario(PruebaWeb):
    def test_primero_el_tipo_y_los_grupos_en_su_orden(self):
        bloques = MaquinaFormulario().bloques()
        self.assertEqual([b['titulo'] for b in bloques],
                         ['Datos generales', 'Quién', 'Dónde', 'Equipo', 'Recursos', 'Virtualización', 'Software',
                          'Administración', 'Comentarios'])
        self.assertEqual([c.name for c in bloques[0]['campos']][:2], ['tipo_categoria', 'categoria'])
        por_grupo = {b['titulo']: [c.name for c in b['campos']] for b in bloques}
        self.assertEqual(por_grupo['Quién'], ['responsable', 'departamento'])
        self.assertEqual(por_grupo['Dónde'], ['sede', 'ubicacion'])
        self.assertEqual(por_grupo['Recursos'], ['cpu', 'memoria_gb', 'disco_gb', 'almacenamiento',
                                                 'sistema_operativo'])
        self.assertEqual(por_grupo['Virtualización'], ['cluster', 'host'])
        self.assertEqual(por_grupo['Administración'], ['usuario_admin', 'entrada_gestor', 'perfil_de_acceso',
                                                       'excluir_descubrimiento'])
        self.assertEqual({b['titulo']: b['tipo'] for b in bloques}['Equipo'], 'fisica')

    def test_la_categoria_solo_con_las_de_su_tipo(self):
        self.assertEqual(categorias(MaquinaFormulario()), {'usuario', 'servidor', 'red', 'dispositivo'})
        self.assertEqual(categorias(MaquinaFormulario(initial={'tipo_categoria': 'servidor'})), {'servidor'})
        # al editar, la de su categoría
        formulario = MaquinaFormulario(instance=self.d.pc)
        self.assertEqual((formulario.initial['tipo_categoria'], categorias(formulario)), ('usuario', {'usuario'}))
        # desde «Añadir» en la lista de una categoría (?categoria=) o con el filtro Tipo (?tipo_categoria=)
        r = self.abre(f'{NUEVA}?categoria={self.d.categorias["Servidor"].pk}')
        self.assertEqual(r.context['form'].initial['tipo_categoria'], 'servidor')
        self.assertEqual(categorias(r.context['form']), {'servidor'})
        r = self.abre(f'{NUEVA}?tipo_categoria=dispositivo')
        self.assertEqual(categorias(r.context['form']), {'dispositivo'})
        r = self.abre(f'{NUEVA}?tipo_categoria=red')
        self.assertEqual(categorias(r.context['form']), {'red'})

    def test_htmx_vuelve_a_llenar_la_categoria(self):
        formulario = MaquinaFormulario()
        vista = reverse('maquinas:maquina_categorias')
        attrs = formulario.fields['tipo_categoria'].widget.attrs
        self.assertEqual({k: attrs[k] for k in ('hx-get', 'hx-trigger', 'hx-target', 'hx-swap')},
                         {'hx-get': vista, 'hx-trigger': 'change', 'hx-target': '#id_categoria',
                          'hx-swap': 'outerHTML'})
        servidor, sobremesa = self.d.categorias['Servidor'], self.d.categorias['Sobremesa']
        r = self.abre(f'{vista}?tipo_categoria=servidor&categoria={servidor.pk}')
        html = r.content.decode()
        self.assertIn('id="id_categoria"', html)
        self.assertIn(f'value="{servidor.pk}" selected', html)
        self.assertNotIn(f'value="{sobremesa.pk}"', html)
        # la elegida, si no es del tipo nuevo, se cae
        html = self.abre(f'{vista}?tipo_categoria=usuario&categoria={servidor.pk}').content.decode()
        self.assertIn(f'value="{sobremesa.pk}"', html)
        self.assertNotIn(f'value="{servidor.pk}"', html)

    def test_con_el_prefijo_de_la_ventana(self):
        # en la ventana de crear al vuelo (nucleo/crear.py) los campos llevan «ventana-» delante; el que vuelve, también
        vista = reverse('maquinas:maquina_categorias')
        servidor, sobremesa = self.d.categorias['Servidor'], self.d.categorias['Sobremesa']
        html = self.abre(f'{vista}?prefijo=ventana&ventana-tipo_categoria=servidor&ventana-categoria={servidor.pk}'
                         ).content.decode()
        self.assertIn('id="id_ventana-categoria"', html)
        self.assertIn(f'value="{servidor.pk}" selected', html)
        self.assertNotIn(f'value="{sobremesa.pk}"', html)

    def test_una_categoria_de_otro_tipo_no_vale(self):
        datos = {'tipo_categoria': 'servidor', 'categoria': self.d.categorias['Sobremesa'].pk, 'nombre': 'pc-tipos',
                 'tipo': 'fisica', 'estado': 'activa'}
        formulario = MaquinaFormulario(data=datos)
        self.assertIn('categoria', formulario.errors)
        datos['tipo_categoria'] = ''
        formulario = MaquinaFormulario(data=datos)
        self.assertNotIn('categoria', formulario.errors)

    def test_lo_automatico_se_puede_cambiar_salvo_el_cluster_de_una_virtual_alojada(self):
        formulario = MaquinaFormulario(instance=self.d.esxi)
        for nombre in ('sistema_operativo', 'cluster', 'modelo', 'num_serie', 'cpu', 'memoria_gb', 'disco_gb',
                       'almacenamiento', 'ip_principal'):
            self.assertFalse(formulario.fields[nombre].disabled, nombre)
        self.assertTrue(MaquinaFormulario(instance=self.d.vm).fields['cluster'].disabled)

    def test_guardar_desde_la_web(self):
        categoria = CategoriaMaquina.objects.get(nombre='Firewall')
        r = self.client.post(NUEVA, {'tipo_categoria': 'red', 'categoria': categoria.pk,
                                     'nombre': 'fw-formulario', 'tipo': 'fisica', 'estado': 'activa'})
        self.assertEqual(r.status_code, 302, getattr(r, 'context', None) and r.context['form'].errors)
        self.assertEqual(Maquina.objects.get(nombre='fw-formulario').categoria, categoria)
