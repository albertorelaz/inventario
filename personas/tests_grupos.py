"""
Pruebas de los grupos de personas: el nombre, único en toda la base sin distinguir mayúsculas («Secretaría» no puede
estar dentro de dos grupos) y sin comas, puntos y comas ni « / »; sin dar la vuelta; su ruta («Informática /
Sistemas»), guardada y al día, en las listas, los desplegables y las etiquetas de los filtros; el responsable y las
etiquetas; la plantilla «Grupos de personas» de ida y vuelta, con lo creado en el mismo fichero citado por su ruta o su
nombre; la columna Grupos de la plantilla Personas por ruta; la función que los busca (grupos.py); qué impide borrar uno
y que las páginas no hacen más consultas con más grupos.
"""
import io
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.http import QueryDict
from django.urls import reverse
from openpyxl import load_workbook

from importacion import excel
from importacion.automaticas import valores_de_lista
from importacion.plantillas import por_clave, todas
from importacion.reglas import Pendiente, real
from importacion.valores import clave
from nucleo.ficha import url_de
from nucleo.filtros import FiltroBase, oculto
from nucleo.models import Etiqueta, tablas_con_etiquetas
from nucleo.pruebas import ConsultasFijas
from ubicaciones.tests_sedes import sin_ids

from . import grupos
from .formularios import ContactoFormulario, GrupoContactosFormulario
from .models import Contacto, GrupoContactos, GrupoContactosEvent
from .tests_plantilla import ConExcel

CABECERAS = 'Nombre *;Dentro de;Responsable;Descripción\r\n'


def opciones(campo):
    """Lo que enseña un desplegable (sin la opción vacía)."""
    return [str(texto) for valor, texto in campo.widget.choices if valor != '']


class ConGrupos(ConExcel):
    """Informática > Sistemas (de Íñigo) > Microinformática y Dirección > Secretaría, además de la «Unidad de Pruebas»
    de los datos de prueba (con Lucía)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        crea = GrupoContactos.objects.create
        cls.informatica = crea(nombre='Informática')
        cls.sistemas = crea(nombre='Sistemas', padre=cls.informatica, responsable=cls.d.inigo,
                            descripcion='Servidores y red')
        cls.micro = crea(nombre='Microinformática', padre=cls.sistemas)
        cls.direccion = crea(nombre='Dirección')
        cls.secretaria = crea(nombre='Secretaría', padre=cls.direccion)

    def recarga(self, grupo):
        return GrupoContactos.objects.get(pk=grupo.pk)


class Nombre(ConGrupos):
    def test_secretaria_no_puede_estar_dentro_de_dos(self):
        """El nombre no se repite en toda la base, sin distinguir mayúsculas."""
        for nombre in ('Secretaría', 'secretaría', ' SECRETARÍA '):
            with self.subTest(nombre=nombre), self.assertRaisesMessage(
                    ValidationError, 'Ya hay un grupo de personas que se llama así (aunque cambien las mayúsculas): '
                                     '«Dirección / Secretaría». El nombre no se repite en toda la base'):
                GrupoContactos(nombre=nombre, padre=self.informatica).full_clean()
        r = self.client.post(url_de(GrupoContactos, 'nuevo'), {'nombre': 'secretaría', 'padre': self.informatica.pk})
        self.assertContains(r, '«Dirección / Secretaría»')
        # la base de datos tampoco lo deja
        with self.assertRaises(IntegrityError), transaction.atomic():
            GrupoContactos.objects.create(nombre='SECRETARÍA', padre=self.informatica)
        # el mismo, al guardarlo otra vez, no choca consigo mismo
        self.recarga(self.secretaria).full_clean()

    def test_propone_un_nombre_compuesto(self):
        """Si se llamaría como otro de otro sitio, el error propone uno compuesto con el del grupo que lo contiene
        (espec., «Detalles»: «la revisión propone un nombre compuesto»), que no sea de otro."""
        propuesta = 'si es otro, ponle uno compuesto con el del grupo que lo contiene, como «Informática - Secretaría»'
        with self.assertRaisesMessage(ValidationError, propuesta):
            GrupoContactos(nombre=' Secretaría ', padre=self.informatica).full_clean()
        r = self.client.post(url_de(GrupoContactos, 'nuevo'), {'nombre': 'Secretaría', 'padre': self.informatica.pk})
        self.assertContains(r, propuesta)
        GrupoContactos(nombre='Informática - Secretaría', padre=self.informatica).full_clean()      # y vale
        # si ese también es de otro, con « (2)»; sin uno que lo contenga, o en el mismo sitio, no propone ninguno
        GrupoContactos.objects.create(nombre='Informática - Secretaría')
        with self.assertRaisesMessage(ValidationError, 'como «Informática - Secretaría (2)»'):
            GrupoContactos(nombre='Secretaría', padre=self.informatica).full_clean()
        for padre in (None, self.direccion):
            with self.subTest(padre=str(padre)), self.assertRaises(ValidationError) as e:
                GrupoContactos(nombre='Secretaría', padre=padre).full_clean()
            self.assertNotIn('compuesto', str(e.exception))

    def test_sin_comas_puntos_y_comas_ni_la_barra_de_la_ruta(self):
        for nombre, quita in (('Compras, Contratos', 'las comas'), ('Comunicación; Prensa', 'los puntos y comas'),
                              ('I+D / Innovación', 'la «/» entre espacios'), ('I+D /Innovación', 'la «/» entre espacios'),
                              ('A, B; C', 'las comas y los puntos y comas')):
            with self.subTest(nombre=nombre), self.assertRaisesMessage(ValidationError, f'Quita {quita} (pon un guion)'):
                GrupoContactos(nombre=nombre).full_clean()
        GrupoContactos(nombre='Entrada/Salida').full_clean()            # pegada a las palabras, es parte del nombre
        r = self.client.post(url_de(GrupoContactos, 'nuevo'), {'nombre': 'Compras, Contratos'})
        self.assertContains(r, 'Quita las comas (pon un guion): las comas y los puntos y comas separan los grupos de una '
                               'persona en las plantillas')

    def test_sin_dar_la_vuelta(self):
        for padre in (self.micro, self.informatica):
            informatica = self.recarga(self.informatica)
            informatica.padre = padre
            with self.subTest(padre=str(padre)), self.assertRaisesMessage(
                    ValidationError, 'Un grupo no puede estar dentro de sí mismo ni de uno de los que tiene dentro.'):
                informatica.full_clean()
        r = self.client.post(url_de(GrupoContactos, 'editar', self.sistemas.pk), {'nombre': 'Sistemas',
                                                                                 'padre': self.micro.pk})
        self.assertContains(r, 'Un grupo no puede estar dentro de sí mismo')
        # y el formulario no los ofrece: ni él ni lo que tiene dentro (sin límite de niveles)
        dentro = opciones(GrupoContactosFormulario(instance=self.recarga(self.sistemas)).fields['padre'])
        self.assertEqual(dentro, ['Dirección', 'Dirección / Secretaría', 'Informática', 'Unidad de Pruebas'])
        self.assertIn('Informática / Sistemas / Microinformática',
                      opciones(GrupoContactosFormulario().fields['padre']))


class Ruta(ConGrupos):
    def test_guardada_y_al_dia_al_renombrar_o_mover(self):
        self.assertEqual((self.recarga(self.micro).ruta, str(self.micro)),
                         ('Informática / Sistemas / Microinformática',) * 2)
        eventos = GrupoContactosEvent.objects.count()
        informatica = self.recarga(self.informatica)
        informatica.nombre = 'TIC'
        informatica.save()
        self.assertEqual(self.recarga(self.micro).ruta, 'TIC / Sistemas / Microinformática')
        # en el historial, solo el cambio de nombre: la ruta de los de dentro se calcula, no es un cambio suyo
        self.assertEqual(GrupoContactosEvent.objects.count(), eventos + 1)
        # moverlo desde la web, con lo que tiene dentro, y sacarlo de todos
        r = self.client.post(url_de(GrupoContactos, 'editar', self.sistemas.pk), {'nombre': 'Sistemas',
                                                                                 'padre': self.direccion.pk})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.recarga(self.micro).ruta, 'Dirección / Sistemas / Microinformática')
        self.client.post(url_de(GrupoContactos, 'editar', self.sistemas.pk), {'nombre': 'Sistemas'})
        self.assertEqual(self.recarga(self.micro).ruta, 'Sistemas / Microinformática')
        # lo que cambia sin save() (un script), con rehace_rutas()
        GrupoContactos.objects.filter(pk=self.sistemas.pk).update(nombre='Sistemas y red')
        GrupoContactos.rehace_rutas()
        self.assertEqual(self.recarga(self.micro).ruta, 'Sistemas y red / Microinformática')

    def test_en_las_listas_y_en_las_fichas(self):
        self.d.lucia.grupos.add(self.micro)
        r = self.abre(url_de(GrupoContactos, 'lista'))
        self.assertContains(r, f'<a href="{self.sistemas.get_absolute_url()}">Informática / Sistemas</a>', html=True)
        filas = list(r.context['table'].data)               # en el orden de su ruta
        self.assertEqual([str(g) for g in filas], ['Dirección', 'Dirección / Secretaría', 'Informática',
                                                   'Informática / Sistemas', 'Informática / Sistemas / Microinformática',
                                                   'Unidad de Pruebas'])
        r = self.abre(url_de(Contacto, 'lista'))
        self.assertContains(r, f'<a href="{self.micro.get_absolute_url()}">Informática / Sistemas / Microinformática</a>',
                            html=True)
        self.assertContains(self.abre(self.d.lucia.get_absolute_url()), 'Informática / Sistemas / Microinformática')
        r = self.abre(self.micro.get_absolute_url())
        self.assertContains(r, 'Informática / Sistemas / Microinformática')            # su título
        self.assertNotIn('ruta', [c.get('campo') for c in r.context['campos']])
        self.assertContains(r, f'<a href="{self.sistemas.get_absolute_url()}">Informática / Sistemas</a>', html=True)

    def test_en_los_desplegables(self):
        self.assertIn('Informática / Sistemas / Microinformática', opciones(ContactoFormulario().fields['grupos']))
        r = self.abre(url_de(Contacto, 'nuevo'))
        self.assertIn('Informática / Sistemas / Microinformática', opciones(r.context['form'].fields['grupos']))
        for url, campo in ((url_de(Contacto, 'lista'), 'grupos'), (url_de(GrupoContactos, 'lista'), 'padre')):
            with self.subTest(url=url):
                r = self.abre(url)
                self.assertIn('Informática / Sistemas / Microinformática',
                              [str(t) for _, t in r.context['filter'].form.fields[campo].choices])
        # y las listas de las plantillas (la de la columna Grupos de Personas y la del «Dentro de» de los grupos)
        self.assertIn('Informática / Sistemas / Microinformática', excel.listas(todas())['departamento'])
        self.assertIn('Informática / Sistemas / Microinformática', valores_de_lista('objetos:personas.GrupoContactos'))

    def test_en_las_etiquetas_de_los_filtros_activos(self):
        class PorDepartamento(FiltroBase):
            """Como harán los filtros ocultos de un departamento (el de una máquina, un periférico...)."""
            OCULTOS = {'grupos': GrupoContactos}
            grupos = oculto('grupos', 'Departamento')

            class Meta:
                model = Contacto
                fields = ['q', 'grupos']

        filtro = PorDepartamento(QueryDict(f'grupos={self.micro.pk}'), queryset=Contacto.objects.all())
        self.assertEqual([c['texto'] for c in filtro.chips()],
                         ['Departamento: Informática / Sistemas / Microinformática'])
        r = self.abre(url_de(GrupoContactos, 'lista') + f'?responsable={self.d.inigo.pk}')
        self.assertEqual([c['texto'] for c in r.context['filter'].chips()], [f'Responsable: {self.d.inigo}'])


class ResponsableYEtiquetas(ConGrupos):
    def test_responsable(self):
        r = self.abre(url_de(GrupoContactos, 'lista'))
        self.assertContains(r, f'<a href="{self.d.inigo.get_absolute_url()}">{self.d.inigo}</a>', html=True)
        r = self.abre(self.sistemas.get_absolute_url())
        self.assertContains(r, f'<a href="{self.d.inigo.get_absolute_url()}">{self.d.inigo}</a>', html=True)
        # su tarjeta «Relacionado» en la ficha de la persona, con la lista filtrada por él
        r = self.abre(self.d.inigo.get_absolute_url())
        tarjeta = next(t for t in r.context['relacionados'] if t['texto'] == 'Grupos de personas (a su cargo)')
        self.assertEqual(tarjeta['n'], 1)
        self.assertEqual(list(self.abre(tarjeta['url']).context['table'].data), [self.sistemas])
        # el formulario: solo las personas que siguen; al añadir desde la lista filtrada, ya puesto
        Contacto.objects.filter(pk=self.d.lucia.pk).update(activo=False)
        r = self.abre(url_de(GrupoContactos, 'lista') + f'?responsable={self.d.inigo.pk}')
        r = self.abre(r.context['url_nuevo'])
        self.assertEqual(str(r.context['form']['responsable'].value()), str(self.d.inigo.pk))
        self.assertNotIn(str(self.d.lucia), opciones(r.context['form'].fields['responsable']))

    def test_si_se_borra_la_persona_se_queda_sin_responsable(self):
        persona = Contacto.objects.create(nombre='Jefa Temporal', login='jefa.temporal')
        GrupoContactos.objects.filter(pk=self.micro.pk).update(responsable=persona)
        persona.delete()
        self.assertIsNone(self.recarga(self.micro).responsable)
        # su historial lo guarda (también el responsable que tenía)
        self.assertIn(persona.pk, GrupoContactosEvent.objects.filter(pgh_obj_id=self.micro.pk)
                      .values_list('responsable_id', flat=True))
        self.abre(url_de(GrupoContactos, 'historial', self.micro.pk))

    def test_etiquetas(self):
        etiqueta = Etiqueta.objects.create(nombre='Atención presencial', se_usa_en=['personas.GrupoContactos'])
        r = self.client.post(url_de(GrupoContactos, 'nuevo'), {
            'nombre': 'Ventanilla', 'padre': self.secretaria.pk, 'responsable': self.d.lucia.pk,
            'descripcion': 'Atiende al público', 'etiquetas': [etiqueta.pk]})
        self.assertEqual(r.status_code, 302)
        ventanilla = GrupoContactos.objects.get(nombre='Ventanilla')
        self.assertEqual((ventanilla.ruta, ventanilla.responsable, list(ventanilla.etiquetas.all())),
                         ('Dirección / Secretaría / Ventanilla', self.d.lucia, [etiqueta]))
        self.assertContains(self.abre(ventanilla.get_absolute_url()), 'Atención presencial')
        self.assertEqual(list(self.abre(url_de(GrupoContactos, 'lista') + f'?etiquetas={etiqueta.pk}')
                              .context['table'].data), [ventanilla])
        # «Se usa en» la ofrece sola, y la ficha de la etiqueta los cuenta
        self.assertIn(('personas.GrupoContactos', 'Grupos de personas'), tablas_con_etiquetas())
        tarjeta = next(t for t in self.abre(etiqueta.get_absolute_url()).context['relacionados']
                       if t['texto'] == 'Grupos de personas')
        self.assertEqual(tarjeta['n'], 1)
        self.assertIn(etiqueta.pk, opciones_pk(self.abre(url_de(GrupoContactos, 'nuevo')).context['form'], 'etiquetas'))


def opciones_pk(formulario, campo):
    return [int(str(valor)) for valor, _ in formulario.fields[campo].widget.choices if valor != '']


class Funcion(ConGrupos):
    def test_por_ruta_o_por_nombre(self):
        self.assertEqual(grupos.busca('Informática / Sistemas / Microinformática'), self.micro)
        self.assertEqual(grupos.busca('  informatica /sistemas/ microinformatica '), self.micro)   # sin tildes ni espacios
        self.assertEqual(grupos.busca('Microinformática'), self.micro)                  # por su nombre, que no se repite
        self.assertEqual(grupos.busca('DIRECCIÓN'), self.direccion)
        self.assertIsNone(grupos.busca('  '))
        self.assertEqual(grupos.texto(self.micro), 'Informática / Sistemas / Microinformática')
        for g in GrupoContactos.objects.all():
            self.assertEqual(grupos.busca(grupos.texto(g)), g)          # lo escrito se vuelve a encontrar
        # un nombre con « / » de un Excel de inventario (importa_global lo carga tal cual; la web no lo deja escribir)
        GrupoContactos.objects.filter(pk=self.secretaria.pk).update(nombre='Secretaría / Registro')
        self.assertEqual(grupos.busca('Secretaría / Registro'), self.secretaria)

    def test_no_encontrado_dice_por_que(self):
        with self.assertRaisesMessage(grupos.NoEncontrado, 'no hay ningún grupo de personas «Calidad»'):
            grupos.busca('Calidad')
        with self.assertRaisesMessage(grupos.NoEncontrado, 'no hay ningún grupo de personas «Dirección / Sistemas»: '
                                                           '«Sistemas» está en «Informática / Sistemas»'):
            grupos.busca('Dirección / Sistemas')
        with self.assertRaisesMessage(grupos.NoEncontrado, 'con espacios («Informática / Sistemas»)'):
            grupos.busca('Informática/Sistemas')

    def test_lo_que_solo_cambia_en_tildes(self):
        """La base de datos deja dos que solo cambian en tildes (exporta_global los apaña): el que está escrito igual
        y, si no es ninguno, los dos."""
        formacion = GrupoContactos.objects.create(nombre='Formación')
        sin_tilde = GrupoContactos.objects.create(nombre='Formacion')
        self.assertEqual(grupos.busca('formación'), formacion)
        self.assertEqual(grupos.busca('FORMACION'), sin_tilde)
        with self.assertRaises(grupos.Ambiguo) as e:
            grupos.busca('formacíon')
        self.assertEqual(e.exception.opciones, ['Formacion', 'Formación'])
        self.assertIn('escribe cuál con su ruta', str(e.exception))
        GrupoContactos.objects.create(nombre='Cursos', padre=sin_tilde)
        self.assertEqual(grupos.busca('Formacion / Cursos').padre, sin_tilde)

    def test_los_que_crea_una_hoja_anterior(self):
        apuntado = {'nombre': 'Ventanilla', 'ruta': 'Dirección / Ventanilla'}
        pendientes = {grupos.TIPO: {clave('Ventanilla'): apuntado, clave('Dirección / Ventanilla'): apuntado}}
        for escrito in ('dirección / ventanilla', 'VENTANILLA'):
            self.assertEqual(grupos.busca(escrito, pendientes), Pendiente(grupos.TIPO, 'Ventanilla'))
        with self.assertRaises(grupos.NoEncontrado):
            grupos.busca('Ventanilla')                              # sin los de la importación, no está
        ventanilla = GrupoContactos.objects.create(nombre='Ventanilla', padre=self.direccion)
        self.assertEqual(real(grupos.busca('Ventanilla', pendientes)), ventanilla)      # ya creado, el de verdad
        self.assertEqual(real(Pendiente(grupos.TIPO, 'ventanilla')), ventanilla)


class Plantilla(ConGrupos):
    def test_hoja_y_columnas(self):
        p = por_clave('grupos-de-personas')
        self.assertEqual((p.hoja, p.seccion, p.menu), ('Grupos de personas', 'Personas', 'Grupos de personas'))
        titulos = {c.titulo: c for c in p.columnas}
        for titulo in ('Nombre', 'Dentro de', 'Responsable', 'Descripción', 'Etiquetas', 'Comentarios'):
            self.assertIn(titulo, titulos)
        self.assertEqual([c.titulo for c in p.obligatorias], ['Nombre'])
        self.assertIn('En las plantillas va su ruta: «Informática / Sistemas»', titulos['Dentro de'].ayuda)
        self.assertEqual(p.antes, ())
        libro = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantilla', args=['grupos-de-personas'])).content))
        self.assertIn('Grupos de personas', libro.sheetnames)

    def test_ida_y_vuelta_con_las_rutas(self):
        etiqueta = Etiqueta.objects.create(nombre='Departamental')
        self.sistemas.etiquetas.add(etiqueta)
        texto = self.abre(url_de(GrupoContactos, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.assertIn('Microinformática;Informática / Sistemas;', texto)
        self.assertIn(f'Sistemas;Informática;{self.d.inigo.login};Servidores y red;Departamental', texto)
        filas, resultado = self.importa_csv(texto, 'grupos-de-personas')
        self.assertEqual({f.estado for f in filas}, {'existe'}, [f.errores for f in filas if f.errores])
        self.assertIn('Informática / Sistemas / Microinformática', [f.texto for f in filas])   # cada uno, con su ruta
        self.assertEqual(resultado['creadas'], 0)

        def como_estan():
            return sorted((g.nombre, g.ruta, g.descripcion, g.responsable_id, tuple(e.pk for e in g.etiquetas.all()))
                          for g in GrupoContactos.objects.all())
        antes = como_estan()
        while GrupoContactos.objects.exists():                  # vacía (los de dentro, antes que los de fuera)
            GrupoContactos.objects.filter(hijos=None).delete()
        # sin su ID (sería el de una fila borrada)
        filas, resultado = self.importa_csv(sin_ids(texto), 'grupos-de-personas')
        self.assertEqual({f.estado for f in filas}, {'nueva'}, [f.errores for f in filas if f.errores])
        self.assertEqual(resultado['creadas'], len(antes))
        self.assertEqual(como_estan(), antes)

    def test_lo_creado_en_el_fichero_se_cita_por_su_ruta_o_su_nombre(self):
        texto = CABECERAS + ''.join(f'{n};{d};;\r\n' for n, d in (
            ('Atención', ''), ('Presencial', 'Atención'), ('Ventanilla 1', 'atencion / presencial'),
            ('Ventanilla 2', 'PRESENCIAL'), ('Telefónica', 'Informática / Sistemas'), ('Guardias', 'Microinformática')))
        filas, resultado = self.importa_csv(texto, 'grupos-de-personas')
        self.assertEqual([f.estado for f in filas], ['nueva'] * 6, [f.errores for f in filas if f.errores])
        self.assertEqual([f.texto for f in filas][2:4], ['Atención / Presencial / Ventanilla 1',
                                                         'Atención / Presencial / Ventanilla 2'])
        self.assertEqual(resultado['creadas'], 6, resultado)
        self.assertEqual(sorted(GrupoContactos.objects.filter(nombre__startswith='Ventanilla').values_list('ruta', flat=True)),
                         ['Atención / Presencial / Ventanilla 1', 'Atención / Presencial / Ventanilla 2'])
        self.assertEqual(GrupoContactos.objects.get(nombre='Guardias').ruta,
                         'Informática / Sistemas / Microinformática / Guardias')

    def test_errores_y_repetidos(self):
        texto = CABECERAS + ''.join(f'{n};{d};;\r\n' for n, d in (
            ('Secretaría', 'Informática'), ('Calidad', ''), ('Formación', ''), ('Tutorías', 'Calidad'),
            ('Tutorías', 'Formación'), ('Nuevo', 'Dirección / Sistemas'), ('Otro', 'Que no está'), ('Con, coma', ''),
            ('Sistemas', 'Informática')))
        filas, _ = self.importa_csv(texto, 'grupos-de-personas')
        self.assertEqual([f.estado for f in filas],
                         ['error', 'nueva', 'nueva', 'nueva', 'error', 'error', 'error', 'error', 'existe'])
        errores = [' '.join(f.errores) for f in filas]
        # otro que se llama igual en otro sitio, aunque sea en el mismo fichero: el nombre no se repite
        self.assertIn('«Dirección / Secretaría»', errores[0])
        self.assertIn('como «Informática - Secretaría»', errores[0])             # un nombre compuesto
        self.assertIn('Repetida en el fichero: el nombre «Tutorías» ya está en la hoja', errores[4])
        self.assertIn('en otro sitio', errores[4])
        self.assertIn('si es otro grupo, ponle uno compuesto, como «Formación - Tutorías»', errores[4])
        self.assertIn('«Sistemas» está en «Informática / Sistemas»', errores[5])
        self.assertIn('no hay ningún grupo de personas «Que no está» (ni lo crea una fila de más arriba)', errores[6])
        self.assertIn('Quita las comas', errores[7])


class ColumnaGruposDePersonas(ConGrupos):
    def test_por_ruta_o_por_nombre(self):
        filas, resultado = self.importa_excel({'Personas': [
            ['Nombre *', 'Login', 'Grupos'],
            ['Ana Nueva', 'ana.nueva', 'Informática / Sistemas / Microinformática, Dirección'],
            ['Beto Nuevo', 'beto.nuevo', 'microinformatica'],
            ['Carla Mal', 'carla.mal', 'Dirección / Sistemas'],
            ['Dani Mal', 'dani.mal', 'Grupo que no está']]})
        self.assertEqual([f.estado for f in filas['Personas']], ['nueva', 'nueva', 'error', 'error'])
        errores = [' '.join(f.errores) for f in filas['Personas']]
        self.assertIn('Grupos: no hay ningún grupo de personas «Dirección / Sistemas»: «Sistemas» está en «Informática '
                      '/ Sistemas»', errores[2])
        self.assertIn('no hay ningún grupo de personas «Grupo que no está» (Personas → Grupos de personas)', errores[3])
        self.assertEqual(resultado['creadas'], 2, resultado)           # una sola hoja: las buenas
        self.assertEqual([str(g) for g in Contacto.objects.get(login='ana.nueva').grupos.all()],
                         ['Dirección', 'Informática / Sistemas / Microinformática'])
        self.assertEqual(list(Contacto.objects.get(login='beto.nuevo').grupos.all()), [self.micro])

    def test_la_exportacion_escribe_la_ruta(self):
        self.d.lucia.grupos.set([self.micro, self.secretaria])
        texto = self.abre(url_de(Contacto, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.assertIn('Dirección / Secretaría, Informática / Sistemas / Microinformática', texto)
        filas, _ = self.importa_csv(texto, 'personas')
        self.assertEqual({f.estado for f in filas}, {'existe'}, [f.errores for f in filas if f.errores])

    def test_los_grupos_de_una_hoja_anterior_del_mismo_libro(self):
        """Con el orden de las hojas que declara el motor de importación (los grupos antes que las personas), una
        persona cita por su ruta o su nombre los grupos que crea la hoja «Grupos de personas» del mismo libro. Hoy
        reglas.orden() pone esa hoja detrás (tiene responsable): se prueba con el orden del motor."""
        from importacion import reglas
        de_hoy = reglas.orden()
        antes = ['grupos-de-personas', *(c for c in de_hoy if c != 'grupos-de-personas')]
        with mock.patch('importacion.proceso.orden', return_value=antes):
            filas, resultado = self.importa_excel({
                'Grupos de personas': [['Nombre *', 'Dentro de'], ['Atención', 'Dirección'], ['Ventanilla', 'Atención']],
                'Personas': [['Nombre *', 'Login', 'Grupos'], ['Eva Nueva', 'eva.nueva', 'Dirección / Atención / Ventanilla'],
                             ['Fran Nuevo', 'fran.nuevo', 'atención']]})
        self.assertEqual([f.estado for h in filas.values() for f in h], ['nueva'] * 4,
                         [f.errores for h in filas.values() for f in h if f.errores])
        self.assertEqual(resultado['creadas'], 4, resultado)
        self.assertEqual([str(g) for g in Contacto.objects.get(login='eva.nueva').grupos.all()],
                         ['Dirección / Atención / Ventanilla'])
        self.assertEqual([str(g) for g in Contacto.objects.get(login='fran.nuevo').grupos.all()],
                         ['Dirección / Atención'])


class Borrar(ConGrupos):
    def test_lo_impiden_los_de_dentro_y_no_sus_personas(self):
        """Lo que tiene dentro impide borrarlo (PROTECT); sus personas, no (se quedan sin él), ni las licencias
        de las que es el departamento (SET_NULL) ni las aplicaciones que lo usan. El «Departamento» de las máquinas y
        de los periféricos lo pone cada una de esas apps."""
        r = self.client.post(url_de(GrupoContactos, 'borrar', self.informatica.pk), follow=True)
        self.assertContains(r, 'No se puede borrar: lo usan Grupo de personas «Informática / Sistemas».')
        self.assertTrue(GrupoContactos.objects.filter(pk=self.informatica.pk).exists())
        self.d.lucia.grupos.add(self.micro)
        r = self.client.post(url_de(GrupoContactos, 'borrar', self.micro.pk), follow=True)
        self.assertContains(r, 'Se ha borrado «Informática / Sistemas / Microinformática».')
        self.assertEqual(list(Contacto.objects.get(pk=self.d.lucia.pk).grupos.all()), [self.d.grupo])
        self.assertTrue(GrupoContactosEvent.objects.filter(pgh_obj_id=self.micro.pk, pgh_label='delete').exists())
        # lo que apunta a un grupo de personas hoy
        apuntan = sorted((r.related_model._meta.label, r.field.name, getattr(r, 'on_delete', None))
                         for r in GrupoContactos._meta.related_objects if not r.related_model.__name__.endswith('Event'))
        self.assertEqual(apuntan, [('aplicaciones.Aplicacion', 'usada_por', None),
                                   ('licencias.Licencia', 'departamento', models.SET_NULL),
                                   ('maquinas.Maquina', 'departamento', models.SET_NULL),
                                   ('perifericos.Periferico', 'departamento', models.SET_NULL),
                                   ('personas.Contacto', 'grupos', None),
                                   ('personas.GrupoContactos', 'padre', models.PROTECT)])


class ConsultasQueNoCrecen(ConsultasFijas):
    def crea(self, desde, cuantas):
        """Un área con un servicio dentro, cada una con su responsable y sus etiquetas, y una persona en el servicio."""
        etiqueta = Etiqueta.objects.get_or_create(nombre='Departamental')[0]
        for i in range(desde, desde + cuantas):
            jefa = Contacto.objects.create(nombre=f'Jefa {i}', login=f'jefa.{i}')
            area = GrupoContactos.objects.create(nombre=f'Área {i}', responsable=jefa)
            servicio = GrupoContactos.objects.create(nombre=f'Servicio {i}', padre=area, responsable=jefa)
            area.etiquetas.add(etiqueta)
            servicio.etiquetas.add(etiqueta)
            Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}').grupos.set([servicio, area])

    def test_listas_formularios_y_plantillas(self):
        self.crea(100, 1)
        uno = GrupoContactos.objects.get(nombre='Servicio 100')
        self.no_crecen([
            url_de(GrupoContactos, 'lista'), url_de(GrupoContactos, 'lista') + f'?padre={uno.padre_id}',
            url_de(Contacto, 'lista'), url_de(GrupoContactos, 'nuevo'), url_de(GrupoContactos, 'editar', uno.pk),
            url_de(Contacto, 'nuevo'), url_de(GrupoContactos, 'exportar') + '?formato=csv',
            url_de(Contacto, 'exportar') + '?formato=csv', url_de(GrupoContactos, 'lista') + f'?responsable={uno.responsable_id}',
            reverse('importacion:plantilla', args=['grupos-de-personas']),
            reverse('importacion:plantilla', args=['personas']),
        ], self.crea)
