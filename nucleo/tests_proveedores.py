"""
Proveedores: el catálogo de quién vende, mantiene o da soporte. Sus páginas, su nombre (único sin mirar las
mayúsculas), sus tipos (uno o varios), su plantilla de importación y su exportación, la búsqueda y sus contactos.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.urls import reverse

from importacion.models import Importacion
from importacion.plantillas import por_clave
from personas.models import Contacto

from .ficha import url_de
from .menu import secciones
from .models import Ajustes, Etiqueta, Proveedor, tablas_con_etiquetas
from .pruebas import ConsultasFijas, PruebaWeb


class Paginas(PruebaWeb):
    def test_en_el_menu_de_catalogos(self):
        catalogos = dict((s, o) for s, _, o in secciones())['Catálogos']
        self.assertIn(('Proveedores', 'nucleo:proveedor_lista'), [(o[0], o[1]) for o in catalogos])
        r = self.abre(url_de(Proveedor, 'lista'))
        self.assertContains(r, 'Soporte Ejemplo S.L.')
        self.assertContains(r, 'Distribuidor, Soporte')
        self.assertContains(r, '<a href="https://soporte.example.org" target="_blank" rel="noopener">', html=False)

    def test_alta_con_sus_tipos(self):
        etiqueta = Etiqueta.objects.create(nombre='Crítico')
        r = self.client.post(url_de(Proveedor, 'nuevo'), {
            'nombre': 'Telefonía Ejemplo', 'tipo': ['operador', 'otro'], 'soporte': 'empresas@example.org',
            'etiquetas': [etiqueta.pk]})
        self.assertEqual(r.status_code, 302)
        nuevo = Proveedor.objects.get(nombre='Telefonía Ejemplo')
        self.assertEqual((nuevo.tipo, list(nuevo.etiquetas.all())), (['operador', 'otro'], [etiqueta]))
        ficha = self.abre(nuevo.get_absolute_url())
        datos = {c['etiqueta']: c['valor'] for c in ficha.context['campos']}
        self.assertEqual(datos['Tipo'], 'Operador, Otro')
        self.assertContains(ficha, 'Operador, Otro · soporte: empresas@example.org')

    def test_el_nombre_no_se_repite_aunque_cambien_las_mayusculas(self):
        r = self.client.post(url_de(Proveedor, 'nuevo'), {'nombre': 'SOPORTE EJEMPLO S.L.'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Ya hay un proveedor con ese nombre', r.context['form'].errors['nombre'][0])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Proveedor.objects.create(nombre='soporte ejemplo s.l.')

    def test_filtrar_por_tipo(self):
        Proveedor.objects.create(nombre='Operador Ejemplo', tipo=['operador'])
        url = url_de(Proveedor, 'lista')
        self.assertEqual([p.nombre for p in self.abre(url + '?tipo=soporte').context['table'].data],
                         ['Soporte Ejemplo S.L.'])
        self.assertEqual([p.nombre for p in self.abre(url + '?tipo=operador').context['table'].data],
                         ['Operador Ejemplo'])
        self.assertEqual(len(self.abre(url + '?q=cli-0045').context['table'].data), 1)     # por nº de cliente

    def test_el_historial_con_los_nombres_de_los_tipos(self):
        r = self.abre(url_de(Proveedor, 'historial', self.d.proveedor.pk))
        cambios = [c for e in r.context['eventos'] for c in e['cambios']]
        self.assertIn(('Tipo', None, 'Distribuidor, Soporte'), cambios)

    def test_la_busqueda(self):
        r = self.abre(reverse('buscar') + '?q=CLI-004512')
        grupos = {g['titulo']: g for g in r.context['grupos']}
        fila, = grupos['Proveedores']['filas']
        self.assertEqual((fila['texto'], fila['detalle']), ('Soporte Ejemplo S.L.', 'Distribuidor, Soporte · soporte@example.org'))

    def test_sus_etiquetas(self):
        self.assertIn(('nucleo.Proveedor', 'Proveedores'), tablas_con_etiquetas())
        Etiqueta.objects.create(nombre='Solo máquinas', se_usa_en=['maquinas.Maquina'])
        r = self.abre(url_de(Proveedor, 'nuevo'))
        self.assertEqual({t for v, t in r.context['form'].fields['etiquetas'].widget.choices if v}, {'Informática'})

    def test_solo_lectura_lo_ve_y_uso_diario_no_lo_cambia(self):
        # es un catálogo: lo cambia la administración, como los fabricantes
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.abre(self.d.proveedor.get_absolute_url())
        self.abre(url_de(Proveedor, 'nuevo'), 403)
        self.abre(url_de(Proveedor, 'editar', self.d.proveedor.pk), 403)


class Contactos(PruebaWeb):
    def test_con_la_empresa_en_personas_sale_la_tarjeta(self):
        # las personas tienen «Empresa»: la propiedad y la tarjeta salen solas (personas/tests_personas.py)
        self.assertEqual(list(self.d.proveedor.contactos), [])
        Contacto.objects.filter(pk=self.d.lucia.pk).update(empresa=self.d.proveedor)
        self.assertEqual(list(self.d.proveedor.contactos), [self.d.lucia])
        r = self.abre(self.d.proveedor.get_absolute_url())
        self.assertContains(r, '<h3 class="card-title">Contactos</h3>', html=True)
        self.assertContains(r, self.d.lucia.get_absolute_url())

    def test_con_la_empresa_la_tarjeta_los_enseña(self):
        de_la_empresa = property(lambda p: Contacto.objects.filter(pk=self.d.lucia.pk))
        with mock.patch.object(Proveedor, 'contactos', de_la_empresa):
            r = self.abre(self.d.proveedor.get_absolute_url())
            self.assertContains(r, '<h3 class="card-title">Contactos</h3>', html=True)
            self.assertContains(r, self.d.lucia.get_absolute_url())
            # quien no puede ver las personas no ve la tarjeta
            usuario = get_user_model().objects.create_user('solo.proveedores', '', None)
            usuario.user_permissions.add(Permission.objects.get(codename='view_proveedor'))
            self.client.force_login(usuario)
            r = self.abre(self.d.proveedor.get_absolute_url())
            self.assertIsNone(r.context['contactos'])
            self.assertNotContains(r, self.d.lucia.get_absolute_url())


class ImportarYExportar(PruebaWeb):
    def sube(self, texto):
        r = self.client.post(reverse('importacion:subir'), {'plantilla': 'proveedores', 'fichero': SimpleUploadedFile(
            'proveedores.csv', texto.encode('utf-8-sig'))})
        self.assertEqual(r.status_code, 302)
        return Importacion.objects.order_by('-pk').first(), self.abre(r['Location']).context['analisis'].hojas[0].filas

    def importa(self, importacion):
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})

    def test_la_plantilla(self):
        p = por_clave('proveedores')
        self.assertEqual((p.hoja, p.seccion, p.menu), ('Proveedores', 'Catálogos', 'Proveedores'))
        # la primera línea del docstring del modelo: una frase entera
        self.assertEqual(p.descripcion, 'Quién vende, mantiene o da soporte: distribuidores, empresas de soporte, '
                                        'operadores de telefonía.')
        columnas = {c.titulo: c for c in p.columnas}
        self.assertEqual(list(columnas), ['Nombre', 'Tipo', 'Web', 'Teléfono o correo de soporte', 'Nº de cliente',
                                          'Etiquetas', 'Comentarios'])
        self.assertTrue(columnas['Nombre'].obligatoria)
        self.assertEqual(columnas['Tipo'].formato, 'Lista separada por comas')
        self.assertIn('Distribuidor, Soporte, Operador u Otro', columnas['Tipo'].ayuda)
        self.assertEqual(columnas['Etiquetas'].formato, 'Nombres separados por comas')
        r = self.abre(reverse('importacion:plantilla_csv', args=['proveedores']))
        self.assertEqual(r.content.decode('utf-8-sig').strip(), 'ID;Nombre *;Tipo;Web;Teléfono o correo de soporte;'
                                                                'Nº de cliente;Etiquetas;Comentarios')

    def test_importar(self):
        importacion, filas = self.sube(
            'Nombre *;Tipo;Web;Teléfono o correo de soporte;Nº de cliente;Etiquetas;Comentarios\r\n'
            '"Distribuidora Ejemplo, S.A.";"distribuidor; Soporte";https://distribuidora.example.org;;CLI-9;Informática;\r\n'
            'soporte ejemplo s.l.;;;;;;\r\n'
            'Sin tipo;;;;;;\r\n'
            'Mal tipo;Fabricante;;;;;\r\n')
        self.assertEqual([f.estado for f in filas], ['nueva', 'existe', 'nueva', 'error'], [f.errores for f in filas])
        self.assertTrue(any('«Fabricante» no es ninguno de estos: Distribuidor, Soporte, Operador, Otro' in e
                            for e in filas[3].errores), filas[3].errores)
        self.importa(importacion)
        nuevo = Proveedor.objects.get(nombre='Distribuidora Ejemplo, S.A.')
        self.assertEqual((nuevo.tipo, nuevo.web, nuevo.num_cliente, list(nuevo.etiquetas.all())),
                         (['distribuidor', 'soporte'], 'https://distribuidora.example.org', 'CLI-9', [self.d.etiqueta]))
        self.assertEqual(Proveedor.objects.get(nombre='Sin tipo').tipo, [])

    def test_lo_exportado_se_vuelve_a_importar(self):
        self.d.proveedor.etiquetas.add(self.d.etiqueta)
        texto = self.abre(url_de(Proveedor, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        cabeceras, fila = texto.strip().split('\r\n')
        # el tipo, por el texto de sus opciones (como en la ficha), no por sus claves
        id_, *datos = fila.split(';')
        self.assertEqual(id_, f'proveedor-{self.d.proveedor.pk}@{Ajustes.actuales().id_instalacion}')
        self.assertEqual(datos[:6], ['Soporte Ejemplo S.L.', 'Distribuidor, Soporte', 'https://soporte.example.org',
                                     'soporte@example.org', 'CLI-004512', 'Informática'])
        _, (ya,) = self.sube(texto)
        self.assertEqual(ya.estado, 'existe')
        # otro nombre y sin el ID (con él, sería el mismo proveedor renombrado)
        importacion, (otra,) = self.sube(texto.replace('Soporte Ejemplo S.L.', 'Otro Ejemplo S.L.').replace(id_, ''))
        self.assertEqual(otra.estado, 'nueva', otra.errores)
        self.importa(importacion)
        copia = Proveedor.objects.get(nombre='Otro Ejemplo S.L.')
        self.assertEqual((copia.tipo, list(copia.etiquetas.all())), (['distribuidor', 'soporte'], [self.d.etiqueta]))


class Rendimiento(ConsultasFijas):
    def crea(self, desde, cuantas):
        """Proveedores con sus etiquetas, y etiquetas de unas tablas y de otras."""
        for i in range(desde, desde + cuantas):
            tabla = ('nucleo.Proveedor', 'maquinas.Maquina')[i % 2]
            etiqueta = Etiqueta.objects.create(nombre=f'Etiqueta {i}', se_usa_en=[tabla])
            proveedor = Proveedor.objects.create(nombre=f'Proveedor {i}', tipo=['soporte', 'otro'][:1 + i % 2])
            proveedor.etiquetas.add(etiqueta, self.d.etiqueta)
            self.d.pc.etiquetas.add(etiqueta)

    def test_las_listas_y_los_desplegables_de_etiquetas(self):
        from maquinas.models import Maquina
        self.no_crecen([url_de(Proveedor, 'lista'), url_de(Proveedor, 'lista') + '?tipo=soporte',
                        url_de(Proveedor, 'exportar') + '?formato=csv', url_de(Proveedor, 'nuevo'),
                        url_de(Etiqueta, 'lista'), url_de(Etiqueta, 'lista') + '?se_usa_en=maquinas.Maquina',
                        url_de(Maquina, 'lista'), url_de(Maquina, 'editar', self.d.pc.pk),
                        reverse('buscar') + '?q=proveedor'], self.crea)
