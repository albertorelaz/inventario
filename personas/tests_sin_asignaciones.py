"""
Sin asignaciones de personas a máquinas ni roles de contacto (personas 0003):
las máquinas de una persona son las que tiene a su cargo (Maquina.responsable). La migración pasa a su máquina lo que
se escribió en cada asignación y borra las tablas sin tocar las personas ni las máquinas; las notas de un rol quedan
sin objeto y las descargas de notas del Registro las traen para la administración.
"""
import csv
import io
from urllib.parse import quote

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.db import connection
from django.urls import NoReverseMatch, reverse

from maquinas.models import Maquina
from maquinas.pruebas import DesdeLaMigracion
from nucleo import registro
from nucleo.historial import eventos
from nucleo.menu import secciones
from nucleo.models import Nota
from nucleo.pruebas import PruebaWeb

from .models import Contacto


def csv_de(respuesta):
    return list(csv.reader(io.StringIO(respuesta.content.decode('utf-8-sig')), delimiter=';'))


def tablas():
    return set(connection.introspection.table_names())


class SinAsignaciones(DesdeLaMigracion):
    """personas 0003: desde las iniciales de personas y maquinas 0013, con asignaciones y notas como las dejaba la web."""
    ANTES = [('maquinas', '0013_responsable_y_departamento'), ('personas', '0002_initial')]
    BORRADAS = {'personas_asignacion', 'personas_asignacionevent', 'personas_rolcontacto', 'personas_rolcontactoevent'}

    def crea(self, apps):
        """Lo de antes, con los modelos de entonces: dos PCs y un servidor, cuatro personas (una sin login), cuatro
        roles («usuario» en minúsculas) y una asignación de cada caso; comentarios y notas en algunas."""
        Maq, Persona = apps.get_model('maquinas', 'Maquina'), apps.get_model('personas', 'Contacto')
        Rol, Asig = apps.get_model('personas', 'RolContacto'), apps.get_model('personas', 'Asignacion')
        Nota_, Tipo = apps.get_model('nucleo', 'Nota'), apps.get_model('contenttypes', 'ContentType')
        p = {n: Persona.objects.create(nombre=n.replace('.', ' ').title(), login=n)
             for n in ('ana.uno', 'bea.dos', 'carla.tres')}
        p['sin login'] = Persona.objects.create(nombre='Persona Sin Login')
        # como lo dejó maquinas 0013: la de rol Usuario, ya su responsable
        m = {'pc-1': Maq.objects.create(nombre='pc-1', responsable=p['ana.uno'], comentarios='Puesto de la entrada'),
             'pc-2': Maq.objects.create(nombre='pc-2'), 'srv-1': Maq.objects.create(nombre='srv-1')}
        roles = {n: Rol.objects.create(nombre=n) for n in ('Usuario', 'Administrador', 'Técnico de soporte')}
        roles['usuario'] = Rol.objects.create(nombre=' usuario')
        asig = {
            'ana': Asig.objects.create(maquina=m['pc-1'], contacto=p['ana.uno'], rol=roles['Usuario'],
                                       prioridad='principal', comentarios='Teletrabaja los viernes'),
            'bea': Asig.objects.create(maquina=m['pc-1'], contacto=p['bea.dos'], rol=roles['usuario'],
                                       prioridad='inactiva'),
            'admin': Asig.objects.create(maquina=m['srv-1'], contacto=p['carla.tres'], rol=roles['Administrador'],
                                         comentarios='Tiene la llave del armario'),
            'admin2': Asig.objects.create(maquina=m['pc-2'], contacto=p['carla.tres'], rol=roles['Administrador']),
            'tecnico': Asig.objects.create(maquina=m['srv-1'], contacto=p['sin login'], rol=roles['Técnico de soporte']),
        }
        de_asignacion = Tipo.objects.get_or_create(app_label='personas', model='asignacion')[0]
        de_rol = Tipo.objects.get_or_create(app_label='personas', model='rolcontacto')[0]
        Nota_.objects.create(tipo_objeto=de_asignacion, id_objeto=asig['tecnico'].pk, texto='Viene los martes',
                             autor='Admin Pruebas')
        Nota_.objects.create(tipo_objeto=de_rol, id_objeto=roles['Administrador'].pk, texto='Rol de los de sistemas',
                             autor='Admin Pruebas')
        return m, asig

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        maquinas, _ = self.crea(antes)
        n_personas = antes.get_model('personas', 'Contacto').objects.count()

        _, salida = self.migra()
        salida = salida.getvalue()
        # las tablas, fuera; las personas y las máquinas, todas
        self.assertFalse(self.BORRADAS & tablas())
        self.assertEqual((Contacto.objects.count(), Maquina.objects.count()), (n_personas, 3))
        self.assertIn('se borran 5 (Administrador 2, Técnico de soporte 1, Usuario 1, usuario 1)', salida)
        self.assertIn('de las de rol Usuario, 1 ya son el Responsable de su máquina', salida)
        self.assertIn('Las personas y las máquinas se quedan', salida)
        # sus comentarios, en su máquina (con los que ya tenía), de la mano de «Migración»
        pc, srv, pc2 = (Maquina.objects.get(nombre=n) for n in ('pc-1', 'srv-1', 'pc-2'))
        self.assertEqual(pc.responsable.login, 'ana.uno')
        self.assertEqual(pc.comentarios, 'Puesto de la entrada\n\n(De la asignación de «ana.uno» como «Usuario») '
                                         'Teletrabaja los viernes')
        self.assertEqual(srv.comentarios, '(De la asignación de «carla.tres» como «Administrador») Tiene la llave del '
                                          'armario')
        self.assertEqual(pc2.comentarios, '')
        self.assertEqual((eventos(pc)[0]['quien'], [c[0] for c in eventos(pc)[0]['cambios']]),
                         ('Migración', ['Comentarios']))
        # la nota de una asignación, en su máquina, con su autor; la de un rol, sin objeto (su tipo sigue)
        nota = Nota.objects.get(texto__endswith='Viene los martes')
        self.assertEqual((nota.tipo_objeto.app_label, nota.tipo_objeto.model, nota.id_objeto, nota.autor),
                         ('maquinas', 'maquina', srv.pk, 'Admin Pruebas'))
        self.assertEqual(nota.texto, '(De la asignación de «Persona Sin Login» como «Técnico de soporte») Viene los '
                                     'martes')
        del_rol = Nota.objects.get(texto='Rol de los de sistemas')
        self.assertEqual((del_rol.tipo_objeto.model, del_rol.tipo_objeto.model_class()), ('rolcontacto', None))
        self.assertTrue(ContentType.objects.filter(app_label='personas', model='asignacion').exists())

        # hacia atrás: las tablas, vacías; lo pasado a las máquinas se queda
        antes, _ = self.migra(self.ANTES)
        self.assertEqual(antes.get_model('personas', 'Asignacion').objects.count(), 0)
        self.assertIn('Teletrabaja los viernes', antes.get_model('maquinas', 'Maquina').objects.get(nombre='pc-1')
                      .comentarios)
        # y otra vez, con la misma asignación: no repite los comentarios
        Asig, Rol = antes.get_model('personas', 'Asignacion'), antes.get_model('personas', 'RolContacto')
        Asig.objects.create(maquina_id=pc.pk, contacto_id=pc.responsable_id, rol=Rol.objects.create(nombre='Usuario'),
                            comentarios='Teletrabaja los viernes')
        self.migra()
        self.assertEqual(Maquina.objects.get(nombre='pc-1').comentarios, pc.comentarios)
        self.assertFalse(self.BORRADAS & tablas())

    def test_sin_asignaciones_no_dice_nada(self):
        self.migra(self.ANTES)
        _, salida = self.migra()
        self.assertNotIn('asignaciones', salida.getvalue())


class SusMaquinas(PruebaWeb):
    """La persona, con las máquinas que tiene a su cargo."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.retirada = Maquina.objects.create(nombre='PC-VIEJO-LUCIA', categoria=cls.d.categorias['Sobremesa'],
                                              responsable=cls.d.lucia, estado='retirada')

    def test_la_ficha(self):
        r = self.abre(self.d.lucia.get_absolute_url())
        # la tarjeta Máquinas: las suyas, sin las retiradas, y «Añadir máquina» con ella de responsable
        maquinas = next(t for t in r.context['lo_que_tiene'] if t['clave'] == 'maquinas')
        self.assertEqual(maquinas['filas'], [self.d.pc])
        self.assertContains(r, self.d.pc.nombre)
        self.assertNotContains(r, self.retirada.nombre)
        volver = quote(self.d.lucia.get_absolute_url())
        self.assertContains(r, f'{reverse("maquinas:maquina_nuevo")}?responsable={self.d.lucia.pk}&amp;volver={volver}')
        # la pestaña: todas las suyas, también las retiradas
        url = reverse('maquinas:maquina_lista') + f'?responsable={self.d.lucia.pk}&estado=todas'
        self.assertIn(('maquinas', 'Máquinas', url, 2), self.d.lucia.pestanas_extra())
        self.assertEqual(set(self.abre(url).context['filter'].qs), {self.d.pc, self.retirada})
        # «Añadir máquina» abre el alta con la persona puesta
        alta = self.abre(f'{reverse("maquinas:maquina_nuevo")}?responsable={self.d.lucia.pk}')
        self.assertEqual(str(alta.context['form']['responsable'].value()), str(self.d.lucia.pk))

    def test_sin_permiso_de_dar_de_alta_maquinas(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(self.d.lucia.get_absolute_url())
        self.assertContains(r, self.d.pc.nombre)
        self.assertNotContains(r, 'Añadir máquina')

    def test_la_lista(self):
        r = self.abre(reverse('personas:contacto_lista') + '?q=lucia')
        fila = next(f for f in r.context['table'].rows if f.record == self.d.lucia)
        self.assertIn(self.d.pc.nombre, fila.get_cell('maquinas'))
        self.assertNotIn(self.retirada.nombre, fila.get_cell('maquinas'))

    def test_sin_paginas_de_asignaciones_ni_roles(self):
        for nombre in ('personas:asignacion_lista', 'personas:rolcontacto_lista'):
            with self.assertRaises(NoReverseMatch):
                reverse(nombre)
        self.abre('/personas/asignaciones/', 404)
        self.abre('/personas/roles/', 404)
        textos = {o[0] for _, _, opciones in secciones() for o in opciones}
        self.assertFalse({'Asignaciones a máquinas', 'Roles de contacto'} & textos)
        self.assertIn('Grupos de personas', textos)


class LoQueQuedaDeLasTablasBorradas(PruebaWeb):
    """Los tipos de objeto de las tablas borradas siguen (las notas apuntan a ellos): ni los permisos ni el Registro
    fallan con ellos."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # como los deja personas 0003 en una instalación que ya los tenía
        cls.de_rol = ContentType.objects.create(app_label='personas', model='rolcontacto')
        cls.de_asignacion = ContentType.objects.create(app_label='personas', model='asignacion')
        for tipo in (cls.de_rol, cls.de_asignacion):
            for accion in ('view', 'add', 'change', 'delete'):
                Permission.objects.create(content_type=tipo, codename=f'{accion}_{tipo.model}', name=accion)
        cls.nota = Nota.objects.create(tipo_objeto=cls.de_rol, id_objeto=7, texto='Rol de los de sistemas',
                                       autor='Admin Pruebas')
        Nota.objects.create(objeto=cls.d.pc, texto='Cambiado el teclado', autor='Admin Pruebas')

    def test_prepara_grupos_no_los_da(self):
        call_command('prepara_grupos', stdout=io.StringIO())
        for grupo in ('Uso diario', 'Solo lectura'):
            permisos = Group.objects.get(name=grupo).permissions
            self.assertFalse(permisos.filter(content_type__in=[self.de_rol, self.de_asignacion]).exists(), grupo)
        self.assertTrue(Group.objects.get(name='Uso diario').permissions.filter(codename='change_maquina').exists())

    def test_el_registro_y_sus_descargas(self):
        self.abre(reverse('nucleo:registro') + '?dias=3650')
        self.abre(reverse('nucleo:registro_exportar') + '?dias=3650&formato=csv')
        notas = csv_de(self.abre(reverse('nucleo:registro_notas') + '?dias=3650&formato=csv'))
        self.assertEqual(notas[0], registro.COLUMNAS_NOTAS)
        filas = {f[3]: f[4:] for f in notas[1:]}
        self.assertEqual(filas['Rol de los de sistemas'], ['personas.rolcontacto', '7', registro.SIN_TABLA])
        self.assertEqual(filas['Cambiado el teclado'][0], 'Máquina')
        # con una tabla elegida, solo las suyas
        notas = csv_de(self.abre(reverse('nucleo:registro_notas') + '?dias=3650&tipo=maquinas.maquina&formato=csv'))
        self.assertIn('Cambiado el teclado', [f[3] for f in notas[1:]])
        self.assertNotIn('Rol de los de sistemas', [f[3] for f in notas[1:]])
        self.abre(reverse('nucleo:registro_notas') + '?dias=3650&formato=xlsx')

    def test_quien_no_es_de_la_administracion_no_las_ve(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        notas = csv_de(self.abre(reverse('nucleo:registro_notas') + '?dias=3650&formato=csv'))
        self.assertIn('Cambiado el teclado', [f[3] for f in notas[1:]])
        self.assertNotIn('Rol de los de sistemas', [f[3] for f in notas[1:]])

    def test_no_se_les_anade_una_nota(self):
        r = self.client.post(reverse('nucleo:nota_nueva'), {'tipo_objeto': self.de_rol.pk, 'id_objeto': 7,
                                                            'texto': 'Otra'})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Nota.objects.filter(tipo_objeto=self.de_rol).count(), 1)
