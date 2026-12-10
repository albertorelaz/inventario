"""
Pruebas de la ruta de las ubicaciones («Edificio B / Planta 1»): guardada y al día al mover o renombrar; en la lista,
los desplegables y las etiquetas de los filtros (con su sede donde no se sabe); el «Dentro de» del formulario solo
con las de la sede elegida, también la vista que lo sirve; la plantilla «Ubicaciones» de ida y vuelta con dos
«Armario 1» y con «Sede · ruta»; la función que la busca (rutas.py) y que las páginas no hacen más consultas con más
ubicaciones.
"""
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from importacion import proceso
from importacion.automaticas import valores_de_lista
from importacion.models import Importacion
from importacion.plantillas import por_clave
from importacion.tests import excel_con
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import ConsultasFijas
from perifericos.models import Periferico

from . import rutas
from .formularios import UbicacionFormulario
from .models import Sede, Ubicacion, UbicacionEvent
from .tests_catalogo import ConCSV

CABECERAS = 'Sede *;Dentro de;Nombre *\r\n'


def opciones(formulario, campo='padre'):
    """Lo que enseña el desplegable (sin la opción vacía)."""
    return [str(texto) for valor, texto in formulario.fields[campo].widget.choices if valor != '']


class ConEdificios(ConCSV):
    """Sede central: Edificio A > Planta 1; Edificio B > Planta 1 > Armario 1 y Edificio B > Planta 2 (y su CPD de los
    datos de ejemplo). Sede norte: Edificio B > Planta 1 (la misma ruta en otra sede)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.norte = Sede.objects.create(nombre='Sede norte')
        cls.a = Ubicacion.objects.create(sede=d.sede, nombre='Edificio A')
        cls.a1 = Ubicacion.objects.create(sede=d.sede, padre=cls.a, nombre='Planta 1')
        cls.b = Ubicacion.objects.create(sede=d.sede, nombre='Edificio B')
        cls.b1 = Ubicacion.objects.create(sede=d.sede, padre=cls.b, nombre='Planta 1')
        cls.b2 = Ubicacion.objects.create(sede=d.sede, padre=cls.b, nombre='Planta 2')
        cls.armario = Ubicacion.objects.create(sede=d.sede, padre=cls.b1, nombre='Armario 1')
        cls.norte_b = Ubicacion.objects.create(sede=cls.norte, nombre='Edificio B')
        cls.norte_b1 = Ubicacion.objects.create(sede=cls.norte, padre=cls.norte_b, nombre='Planta 1')


class RutaGuardada(ConEdificios):
    def test_su_ruta_sin_la_sede_y_con_ella(self):
        armario = Ubicacion.objects.get(pk=self.armario.pk)
        self.assertEqual((armario.ruta, str(armario)), ('Edificio B / Planta 1 / Armario 1',) * 2)
        self.assertEqual(armario.texto_completo(), 'Sede central · Edificio B / Planta 1 / Armario 1')
        self.assertEqual(str(Ubicacion.objects.get(pk=self.d.cpd.pk)), 'CPD')

    def test_al_renombrar_o_mover_cambia_la_de_lo_que_tiene_dentro(self):
        eventos = UbicacionEvent.objects.count()
        b = Ubicacion.objects.get(pk=self.b.pk)
        b.nombre = 'Edificio Bis'
        b.save()
        self.assertEqual(Ubicacion.objects.get(pk=self.armario.pk).ruta, 'Edificio Bis / Planta 1 / Armario 1')
        self.assertEqual(Ubicacion.objects.get(pk=self.b2.pk).ruta, 'Edificio Bis / Planta 2')
        # en el historial, solo el cambio de nombre: la ruta de las de dentro se calcula, no es un cambio suyo
        self.assertEqual(UbicacionEvent.objects.count(), eventos + 1)
        # moverla desde la web, con lo que tiene dentro
        r = self.client.post(url_de(Ubicacion, 'editar', self.b1.pk), {
            'sede': self.d.sede.pk, 'padre': self.a.pk, 'nombre': 'Planta 3', 'estado': 'activa'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Ubicacion.objects.get(pk=self.b1.pk).ruta, 'Edificio A / Planta 3')
        self.assertEqual(Ubicacion.objects.get(pk=self.armario.pk).ruta, 'Edificio A / Planta 3 / Armario 1')
        # y a la sede directamente
        r = self.client.post(url_de(Ubicacion, 'editar', self.b1.pk), {
            'sede': self.d.sede.pk, 'nombre': 'Planta 3', 'estado': 'activa'})
        self.assertEqual(Ubicacion.objects.get(pk=self.armario.pk).ruta, 'Planta 3 / Armario 1')

    def test_en_la_lista_y_en_la_ficha(self):
        r = self.abre(url_de(Ubicacion, 'lista'))
        self.assertContains(r, f'<a href="{self.b1.get_absolute_url()}">Edificio B / Planta 1</a>', html=True)
        filas = list(r.context['table'].data)          # en orden de sede y ruta
        self.assertLess(filas.index(self.b1), filas.index(self.armario))
        self.assertLess(filas.index(self.armario), filas.index(self.b2))
        self.assertContains(self.abre(self.armario.get_absolute_url()), 'Edificio B / Planta 1 / Armario 1')
        # la búsqueda de arriba, con su sede al lado
        r = self.abre(reverse('buscar') + '?q=armario')
        fila = next(f for g in r.context['grupos'] for f in g['filas'] if f['url'] == self.armario.get_absolute_url())
        self.assertEqual((fila['texto'], fila['detalle']), ('Edificio B / Planta 1 / Armario 1', 'Sede central'))

    def test_en_maquinas_y_perifericos(self):
        # sus listas no tienen columna Sede: la ubicación lleva la suya delante (dos «Edificio B / Planta 1»)
        d = self.d
        Maquina.objects.filter(pk=d.pc.pk).update(ubicacion=self.b1)
        Periferico.objects.filter(pk=d.monitor.pk).update(ubicacion=self.norte_b1)
        r = self.abre(url_de(Maquina, 'lista'))
        self.assertContains(r, f'<a href="{self.b1.get_absolute_url()}">Sede central · Edificio B / Planta 1</a>',
                            html=True)
        r = self.abre(url_de(Periferico, 'lista'))
        self.assertContains(r, f'<a href="{self.norte_b1.get_absolute_url()}">Sede norte · Edificio B / Planta 1</a>',
                            html=True)

    def test_en_los_desplegables_con_su_sede(self):
        r = self.abre(url_de(Maquina, 'nuevo'))
        self.assertIn('Sede central · Edificio B / Planta 1', opciones(r.context['form'], 'ubicacion'))
        self.assertIn('Sede norte · Edificio B / Planta 1', opciones(r.context['form'], 'ubicacion'))
        r = self.abre(url_de(Periferico, 'nuevo'))
        self.assertIn('Sede norte · Edificio B / Planta 1', opciones(r.context['form'], 'ubicacion'))
        for url, campo in ((url_de(Ubicacion, 'lista'), 'padre'), (url_de(Maquina, 'lista'), 'ubicacion')):
            with self.subTest(url=url):
                r = self.abre(url)
                self.assertIn('Sede central · Edificio B / Planta 1 / Armario 1',
                              [t for _, t in r.context['filter'].form.fields[campo].choices])

    def test_en_las_etiquetas_de_los_filtros_activos(self):
        r = self.abre(url_de(Periferico, 'lista') + f'?ubicacion={self.norte_b1.pk}')
        self.assertIn('Ubicación: Sede norte · Edificio B / Planta 1', [c['texto'] for c in r.context['filter'].chips()])
        self.assertContains(r, 'Ubicación: Sede norte · Edificio B / Planta 1')


class DentroDeSoloLasDeSuSede(ConEdificios):
    def test_sin_sede_ninguna_y_con_sede_las_suyas(self):
        self.assertEqual(opciones(UbicacionFormulario()), [])
        self.assertEqual(opciones(UbicacionFormulario(initial={'sede': self.norte.pk})),
                         ['Edificio B', 'Edificio B / Planta 1'])
        r = self.abre(url_de(Ubicacion, 'nuevo') + f'?sede={self.d.sede.pk}')
        self.assertEqual(opciones(r.context['form']), ['CPD', 'Edificio A', 'Edificio A / Planta 1', 'Edificio B',
                                                      'Edificio B / Planta 1', 'Edificio B / Planta 1 / Armario 1',
                                                      'Edificio B / Planta 2'])
        # al añadir desde lo que hay dentro de una (la lista solo pasa el «Dentro de»), ya con su sede
        r = self.abre(url_de(Ubicacion, 'lista') + f'?padre={self.norte_b.pk}')
        r = self.abre(r.context['url_nuevo'])
        self.assertEqual(r.context['form']['sede'].value(), self.norte.pk)
        self.assertEqual(opciones(r.context['form']), ['Edificio B', 'Edificio B / Planta 1'])
        self.assertContains(r, f'<option value="{self.norte_b.pk}" selected>Edificio B</option>', html=True)

    def test_al_editar_sin_ella_ni_lo_que_tiene_dentro(self):
        r = self.abre(url_de(Ubicacion, 'editar', self.b.pk))
        self.assertEqual(opciones(r.context['form']), ['CPD', 'Edificio A', 'Edificio A / Planta 1'])
        r = self.abre(url_de(Ubicacion, 'editar', self.b1.pk))
        self.assertNotIn('Edificio B / Planta 1 / Armario 1', opciones(r.context['form']))
        self.assertIn('Edificio B / Planta 2', opciones(r.context['form']))

    def test_cambia_al_cambiar_la_sede(self):
        r = self.abre(url_de(Ubicacion, 'editar', self.b1.pk))
        sede = r.context['form']['sede']
        vista = reverse('ubicaciones:ubicacion_dentro_de')
        self.assertEqual({k: sede.field.widget.attrs.get(k) for k in ('hx-get', 'hx-target', 'hx-swap', 'hx-include')},
                         {'hx-get': vista, 'hx-target': '#id_padre', 'hx-swap': 'outerHTML',
                          'hx-include': '[name="padre"]'})
        self.assertEqual(sede.field.widget.attrs['hx-vals'], f'{{"ubicacion": {self.b1.pk}}}')
        self.assertContains(r, f'hx-get="{vista}"')
        # lo que devuelve la vista: el desplegable con las de esa sede, con lo elegido si es de ella
        r = self.abre(f'{vista}?sede={self.norte.pk}&padre={self.norte_b.pk}')
        self.assertContains(r, '<select name="padre"')
        self.assertContains(r, 'id="id_padre"')
        self.assertContains(r, f'<option value="{self.norte_b.pk}" selected>Edificio B</option>', html=True)
        self.assertContains(r, f'<option value="{self.norte_b1.pk}">Edificio B / Planta 1</option>', html=True)
        self.assertNotContains(r, 'Edificio A')
        # al editar, sin ella ni lo de dentro; sin sede, ninguna
        r = self.abre(f'{vista}?sede={self.d.sede.pk}&padre={self.b.pk}&ubicacion={self.b1.pk}')
        self.assertContains(r, f'<option value="{self.b.pk}" selected>Edificio B</option>', html=True)
        self.assertNotContains(r, 'Armario 1')
        self.assertNotContains(r, f'value="{self.b1.pk}"')
        r = self.abre(f'{vista}?sede=&padre={self.b.pk}')
        self.assertEqual(r.content.decode().count('<option'), 1)
        # quien solo ve el inventario también la pide (y quien no tiene grupo, no: nucleo/tests_seguridad.py)
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.abre(f'{vista}?sede={self.norte.pk}')

    def test_con_el_prefijo_de_la_ventana(self):
        # en la ventana de crear al vuelo (nucleo/crear.py) los campos llevan «ventana-» delante; el que vuelve, también
        vista = reverse('ubicaciones:ubicacion_dentro_de')
        r = self.abre(f'{vista}?prefijo=ventana&ventana-sede={self.norte.pk}&ventana-padre={self.norte_b.pk}')
        self.assertContains(r, '<select name="ventana-padre"')
        self.assertContains(r, 'id="id_ventana-padre"')
        self.assertContains(r, f'<option value="{self.norte_b.pk}" selected>Edificio B</option>', html=True)
        # otro prefijo no vale: sin prefijo, como siempre
        r = self.abre(f'{vista}?prefijo=otro&sede={self.norte.pk}')
        self.assertContains(r, '<select name="padre"')

    def test_lo_que_llega_lo_sigue_comprobando_el_modelo(self):
        r = self.client.post(url_de(Ubicacion, 'nuevo'), {'sede': self.norte.pk, 'padre': self.b1.pk,
                                                         'nombre': 'Sala', 'estado': 'activa'})
        self.assertContains(r, 'Tiene que estar en la misma sede.')
        # y el formulario que vuelve con el error enseña las de la sede enviada
        self.assertEqual(opciones(r.context['form']), ['Edificio B', 'Edificio B / Planta 1'])


class Funcion(ConEdificios):
    def test_busca_por_ruta_en_su_sede_o_con_su_sede(self):
        sede = self.d.sede
        self.assertEqual(rutas.busca('Edificio B / Planta 1', sede), self.b1)
        self.assertEqual(rutas.busca('Edificio B / Planta 1', self.norte), self.norte_b1)
        self.assertEqual(rutas.busca('  edificio b /planta 1 ', sede), self.b1)        # mayúsculas y espacios
        self.assertEqual(rutas.busca('Sede norte · Edificio B / Planta 1'), self.norte_b1)
        self.assertEqual(rutas.busca('sede central · edificio b / planta 1 / armario 1', sede), self.armario)
        self.assertEqual(rutas.busca('Edificio B / Planta 2'), self.b2)            # sin sede: solo hay una
        self.assertIsNone(rutas.busca('  '))

    def test_ambigua_inexistente_y_de_otra_sede(self):
        with self.assertRaises(rutas.Ambigua) as e:
            rutas.busca('Edificio B / Planta 1')
        self.assertEqual(e.exception.opciones, ['Sede central · Edificio B / Planta 1',
                                                'Sede norte · Edificio B / Planta 1'])
        self.assertIn('escribe cuál con su sede', str(e.exception))
        with self.assertRaisesMessage(rutas.NoEncontrada, '«Sede norte · Edificio B» es de otra sede: tiene que ser de '
                                                          '«Sede central»'):
            rutas.busca('Sede norte · Edificio B', self.d.sede)
        with self.assertRaisesMessage(rutas.NoEncontrada, 'no hay ninguna «CPD» en la sede «Sede norte» (hay una en '
                                                          '«Sede central», que es otra sede)'):
            rutas.busca('CPD', self.norte)
        with self.assertRaisesMessage(rutas.NoEncontrada, 'no hay ninguna sede «Sede sur»'):
            rutas.busca('Sede sur · CPD')
        with self.assertRaisesMessage(rutas.NoEncontrada, 'no hay ninguna ubicación «Sótano»'):
            rutas.busca('Sótano')
        # solo el nombre, o la «/» pegada: dice cómo se escribe
        with self.assertRaisesMessage(rutas.NoEncontrada, 'se escribe con la ruta desde la sede, una dentro de otra '
                                                          '(«Edificio B / Planta 1 / Armario 1»)'):
            rutas.busca('Armario 1', self.d.sede)
        with self.assertRaisesMessage(rutas.NoEncontrada, '(«Edificio A / Planta 1», «Edificio B / Planta 1»)'):
            rutas.busca('Planta 1', self.d.sede)
        with self.assertRaisesMessage(rutas.NoEncontrada, 'con espacios («Edificio B / Planta 2»)'):
            rutas.busca('Edificio B/Planta 2', self.d.sede)

    def test_como_se_escribe(self):
        self.assertEqual(rutas.texto(self.armario, self.d.sede), 'Edificio B / Planta 1 / Armario 1')
        self.assertEqual(rutas.texto(self.armario, self.d.sede.pk), 'Edificio B / Planta 1 / Armario 1')
        self.assertEqual(rutas.texto(self.armario, self.norte), 'Sede central · Edificio B / Planta 1 / Armario 1')
        self.assertEqual(rutas.texto(self.armario), 'Sede central · Edificio B / Planta 1 / Armario 1')
        for u in Ubicacion.objects.select_related('sede'):
            self.assertEqual(rutas.busca(rutas.texto(u)), u)            # lo escrito se vuelve a encontrar
            self.assertEqual(rutas.busca(rutas.texto(u, u.sede), u.sede), u)
        self.assertEqual(rutas.limpia('Edificio B/ Planta 1 /  Sala E/S'), 'Edificio B / Planta 1 / Sala E/S')

    def test_lo_que_la_web_deja_escribir_se_vuelve_a_encontrar(self):
        """Un nombre que la web admite no lleva nada que rutas.limpia lea como un separador: lo que tiene dentro se
        encuentra por su ruta. La «/» con un espacio a un solo lado es un separador para limpia: el nombre no la
        lleva (y la sede, el «·» entre espacios)."""
        for nombre in ('Sala 1 /B', 'Sala 1/ B', 'Sala 1\t/B', 'Sala 1 / B'):
            with self.subTest(nombre=nombre), self.assertRaisesMessage(ValidationError, 'Quita la «/» con un espacio'):
                Ubicacion(sede=self.norte, nombre=nombre).full_clean()
        for nombre in ('Sede · sur', 'Sede\t·\tsur'):
            with self.subTest(nombre=nombre), self.assertRaisesMessage(ValidationError, 'Quita el «·» entre espacios'):
                Sede(nombre=nombre).full_clean()
        sala = Ubicacion(sede=self.norte, nombre='Sala E/S')
        sala.full_clean()
        sala.save()
        rack = Ubicacion.objects.create(sede=self.norte, padre=sala, nombre='Rack')
        self.assertEqual(rutas.busca(rutas.texto(rack.padre, self.norte), self.norte), sala)
        self.assertEqual(rutas.busca(rutas.texto(rack, self.norte), self.norte), rack)
        self.assertEqual(rutas.busca(rutas.texto(Ubicacion.objects.select_related('sede').get(pk=rack.pk))), rack)


class Plantilla(ConEdificios):
    def test_ida_y_vuelta(self):
        texto = self.abre(url_de(Ubicacion, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.assertIn('Sede central;Edificio B / Planta 1;Armario 1', texto)
        self.assertIn('Sede norte;Edificio B;Planta 1', texto)
        filas, resultado = self.importa_csv(texto, 'ubicaciones')
        self.assertEqual({f.estado for f in filas}, {'existe'}, [f.errores for f in filas if f.errores])
        self.assertIn('Edificio B / Planta 1 / Armario 1', [f.texto for f in filas])       # cada una, con su ruta
        self.assertEqual(resultado['creadas'], 0)
        # «Dentro de» también con su sede (la lista desplegable de la plantilla lo ofrece así)
        filas, _ = self.importa_csv(CABECERAS + 'Sede central;Sede central · Edificio B / Planta 1;Armario 1\r\n',
                                    'ubicaciones')
        self.assertEqual(filas[0].estado, 'existe')

    def test_dos_armario_1_nuevos_en_plantas_distintas(self):
        texto = CABECERAS + ''.join(f'{s};{p};{n}\r\n' for s, p, n in (
            ('Sede central', '', 'Edificio C'), ('Sede central', 'Edificio C', 'Planta 1'),
            ('Sede central', '', 'Edificio D'), ('Sede central', 'Edificio D', 'Planta 1'),
            ('Sede central', 'Edificio C / Planta 1', 'Armario 1'), ('Sede central', 'edificio d /planta 1', 'Armario 1'),
            ('Sede central', 'Edificio B / Planta 2', 'Armario 1'), ('Sede central', 'Edificio B / Planta 1', 'Armario 2')))
        filas, resultado = self.importa_csv(texto, 'ubicaciones')
        self.assertEqual([f.estado for f in filas], ['nueva'] * 8, [f.errores for f in filas if f.errores])
        self.assertEqual([f.texto for f in filas][4:6], ['Edificio C / Planta 1 / Armario 1',
                                                         'Edificio D / Planta 1 / Armario 1'])
        self.assertEqual(resultado['creadas'], 8, resultado)
        self.assertEqual(sorted(Ubicacion.objects.filter(nombre='Armario 1').values_list('ruta', flat=True)),
                         ['Edificio B / Planta 1 / Armario 1', 'Edificio B / Planta 2 / Armario 1',
                          'Edificio C / Planta 1 / Armario 1', 'Edificio D / Planta 1 / Armario 1'])

    def test_repetida_en_el_fichero_y_errores(self):
        texto = CABECERAS + ''.join(f'{s};{p};{n}\r\n' for s, p, n in (
            ('Sede central', '', 'Edificio C'), ('Sede central', 'Edificio C', 'Planta 1'),
            ('Sede central', 'EDIFICIO C', 'planta 1'), ('Sede norte', 'Sede central · Edificio B', 'Sala'),
            ('Sede central', 'Planta 2', 'Sala'), ('Sede central', 'Edificio Z', 'Sala')))
        filas, _ = self.importa_csv(texto, 'ubicaciones')
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'error', 'error', 'error', 'error'])
        self.assertIn('Repetida en el fichero: la fila «Sede central · Edificio C / planta 1» ya está en la hoja',
                      ' '.join(filas[2].errores))
        self.assertIn('es de otra sede: tiene que ser de «Sede norte»', ' '.join(filas[3].errores))
        self.assertIn('se escribe con la ruta desde la sede, una dentro de otra («Edificio B / Planta 2»)',
                      ' '.join(filas[4].errores))
        self.assertIn('no hay ninguna «Edificio Z» en la sede «Sede central»', ' '.join(filas[5].errores))

    def test_la_que_entro_dentro_de_una_de_otra_sede(self):
        """Lo que entró tal cual con importa_global desde un Excel de inventario que ya lo traía así (un CPD de la sede
        norte dentro de una planta de la central) se reconoce sin su ID (al fusionar el Excel de inventario de otra
        instalación, sin sus ID):
        «Ya está» en los dos modos; si en «Altas y cambios» cambia algo, el error del formulario, como en la web. Lo
        nuevo dentro de una de otra sede sigue siendo un error."""
        cpd = Ubicacion.objects.create(sede=self.norte, nombre='CPD')
        Ubicacion.objects.filter(pk=cpd.pk).update(padre=self.b1)
        Ubicacion.rehace_rutas()

        def revisa(nombre, comentarios='', modo=Importacion.Modo.ALTAS):
            libro = excel_con({'Ubicaciones': [['Sede *', 'Dentro de', 'Nombre *', 'Comentarios'],
                                               ['Sede norte', 'Sede central · Edificio B / Planta 1', nombre,
                                                comentarios]]})
            fila = proceso.Analisis(libro, modo=modo).hojas[0].filas[0]
            return fila.estado, fila.errores

        for modo in Importacion.Modo.ALTAS, Importacion.Modo.CAMBIOS:
            with self.subTest(modo=modo):
                self.assertEqual(revisa('CPD', modo=modo), ('existe', []))
        self.assertEqual(revisa('cpd'), ('existe', []))             # sin mirar mayúsculas, como lo demás
        estado, errores = revisa('CPD', 'Con un cambio', Importacion.Modo.CAMBIOS)
        self.assertEqual(estado, 'error')
        self.assertIn('Tiene que estar en la misma sede.', ' '.join(errores))
        estado, errores = revisa('Sala nueva')
        self.assertEqual(estado, 'error')
        self.assertIn('es de otra sede: tiene que ser de «Sede norte»', ' '.join(errores))
        self.assertEqual(Ubicacion.objects.get(pk=cpd.pk).comentarios, '')

    def test_una_sede_nueva_con_sus_ubicaciones_en_el_mismo_libro(self):
        # en la sede nueva, un «Edificio B» como el de la central: no se confunden
        libro = excel_con({
            'Sedes': [['Nombre *'], ['Sede sur']],
            'Ubicaciones': [['Sede *', 'Dentro de', 'Nombre *'], ['Sede sur', '', 'Edificio B'],
                            ['Sede sur', 'Edificio B', 'Planta 1'],
                            ['Sede sur', 'Sede sur · Edificio B / Planta 1', 'Armario 1']]})
        r = self.client.post(reverse('importacion:subir'), {'fichero': SimpleUploadedFile('libro.xlsx', libro)})
        self.assertEqual(r.status_code, 302)
        respuesta = self.abre(r['Location'])
        filas = [f for h in respuesta.context['analisis'].hojas for f in h.filas]
        self.assertEqual([f.estado for f in filas], ['nueva'] * 4, [f.errores for f in filas if f.errores])
        importacion = Importacion.objects.order_by('-pk').first()
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': respuesta.context['huella']})
        importacion.refresh_from_db()
        self.assertEqual(importacion.resultado['creadas'], 4, importacion.resultado)
        sur = Sede.objects.get(nombre='Sede sur')
        self.assertEqual(sorted(sur.ubicaciones.values_list('ruta', flat=True)),
                         ['Edificio B', 'Edificio B / Planta 1', 'Edificio B / Planta 1 / Armario 1'])

    def test_la_plantilla_ofrece_las_rutas_con_su_sede(self):
        lista = valores_de_lista('objetos:ubicaciones.Ubicacion')
        self.assertIn('Sede central · Edificio B / Planta 1 / Armario 1', lista)
        self.assertIn('Sede norte · Edificio B / Planta 1', lista)
        columna = next(c for c in por_clave('ubicaciones').columnas if c.titulo == 'Dentro de')
        self.assertIn('su ruta dentro de la sede', columna.ayuda)


class ConsultasQueNoCrecen(ConsultasFijas):
    def crea(self, desde, cuantas):
        """Un edificio con una planta y un armario dentro, y en ellos una máquina y un periférico."""
        for i in range(desde, desde + cuantas):
            sede = Sede.objects.create(nombre=f'Sede {i}')
            planta = Ubicacion.objects.create(sede=sede, padre=Ubicacion.objects.create(sede=sede, nombre=f'Edificio {i}'),
                                              nombre='Planta 1')
            armario = Ubicacion.objects.create(sede=sede, padre=planta, nombre='Armario 1')
            Maquina.objects.create(nombre=f'equipo-{i}', tipo='fisica', sede=sede, ubicacion=armario)
            Periferico.objects.create(tipo=self.d.tipo_monitor, num_serie=f'MON-{i}', ubicacion=planta)

    def test_listas_formularios_y_plantilla(self):
        self.no_crecen([
            url_de(Ubicacion, 'lista'), url_de(Ubicacion, 'lista') + f'?sede={self.d.sede.pk}', url_de(Maquina, 'lista'),
            url_de(Periferico, 'lista'), url_de(Ubicacion, 'nuevo'), url_de(Ubicacion, 'nuevo') + f'?sede={self.d.sede.pk}',
            url_de(Maquina, 'nuevo'), url_de(Periferico, 'nuevo'), url_de(Ubicacion, 'exportar') + '?formato=csv',
            reverse('ubicaciones:ubicacion_dentro_de') + f'?sede={self.d.sede.pk}',
            reverse('importacion:plantilla', args=['ubicaciones']),
        ], self.crea)

    def test_etiqueta_del_filtro_y_edicion(self):
        self.crea(0, 1)
        armario = Ubicacion.objects.get(nombre='Armario 1')
        self.no_crecen([url_de(Periferico, 'lista') + f'?ubicacion={armario.pk}',
                        url_de(Ubicacion, 'editar', armario.pk)], lambda desde, cuantas: self.crea(desde + 1, cuantas))
