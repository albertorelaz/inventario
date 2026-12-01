"""
Pruebas de la ficha del grupo de personas (personas/fichas.py): las personas que siguen y las que no, y las de los
grupos de dentro contadas una vez; sus grupos de dentro con su responsable y sus números; las aplicaciones que usa,
sin las retiradas; lo que está a nombre del grupo (las licencias, las máquinas y los periféricos de su
Departamento); los permisos, y que las consultas no crecen con las filas.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import RequestFactory
from django.utils.html import escape

from aplicaciones.models import Aplicacion
from licencias.models import Licencia
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from nucleo.tarjetas import TOPE
from perifericos.models import Periferico
from ubicaciones.tests_fichas import retirada

from . import fichas
from .models import Contacto, GrupoContactos

def tarjeta(respuesta, nombre):
    """Los datos de una tarjeta de la ficha (la de personas/inc/<nombre>.html), o None si no sale."""
    return next((t for t in respuesta.context['tarjetas'] if t['plantilla'] == f'personas/inc/{nombre}.html'), None)


def partes(respuesta, nombre):
    t = tarjeta(respuesta, nombre)
    return {} if t is None else {p['clave']: p for p in t['partes']}


class ConGrupos(PruebaWeb):
    """Informática (Ana, Bea y una que ya no está), con Sistemas dentro (Bea, Carlos y otra que ya no está), Redes
    dentro de Sistemas (Dani) y Desarrollo, vacío; e «Informática - Norte», que no está dentro de Informática (Eva)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.informatica = GrupoContactos.objects.create(nombre='Informática', responsable=d.lucia)
        cls.sistemas = GrupoContactos.objects.create(nombre='Sistemas', padre=cls.informatica, responsable=d.inigo)
        cls.redes = GrupoContactos.objects.create(nombre='Redes', padre=cls.sistemas)
        cls.desarrollo = GrupoContactos.objects.create(nombre='Desarrollo', padre=cls.informatica)
        cls.norte = GrupoContactos.objects.create(nombre='Informática - Norte')

        def persona(nombre, *grupos, **campos):
            p = Contacto.objects.create(nombre=nombre, login=nombre.lower().replace(' ', '.'), **campos)
            p.grupos.set(grupos)
            return p
        cls.ana = persona('Ana Ejemplo', cls.informatica, cargo='Técnica de sistemas')
        cls.bea = persona('Bea Ejemplo', cls.informatica, cls.sistemas)
        persona('Persona Que Se Fue', cls.informatica, activo=False)
        cls.carlos = persona('Carlos Ejemplo', cls.sistemas)
        persona('Otra Que Se Fue', cls.sistemas, activo=False)
        cls.dani = persona('Dani Ejemplo', cls.redes)
        persona('Eva Ejemplo', cls.norte)


class Personas(ConGrupos):
    def test_las_que_siguen_y_las_que_no(self):
        r = self.abre(self.informatica.get_absolute_url())
        t = tarjeta(r, 'grupo_personas')
        self.assertEqual(t['primeras'], [self.ana, self.bea])
        self.assertEqual((t['n'], t['mas'], t['no_estan']), (2, 0, 1))
        lista = url_de(Contacto, 'lista')
        self.assertEqual(t['url'], f'{lista}?grupos={self.informatica.pk}')
        self.assertEqual(t['url_no_estan'], f'{lista}?grupos={self.informatica.pk}&activo=no')
        self.assertContains(r, 'Técnica de sistemas')                 # su cargo
        self.assertContains(r, f'href="{escape(t["url_no_estan"])}">1 ya no está</a>', html=False)
        # cada número es el de su lista enlazada
        self.assertEqual(self.abre(t['url']).context['filter'].qs.count(), t['n'])
        self.assertEqual(self.abre(t['url_no_estan']).context['filter'].qs.count(), t['no_estan'])

    def test_las_de_los_grupos_de_dentro_una_vez(self):
        # Carlos (Sistemas) y Dani (Redes, dentro de Sistemas): Bea ya está en Informática, la que se fue no cuenta, y
        # Eva está en «Informática - Norte», que no está dentro
        t = tarjeta(self.abre(self.informatica.get_absolute_url()), 'grupo_personas')
        self.assertEqual(t['de_dentro'], 2)
        # una persona en dos grupos de dentro cuenta una vez
        self.dani.grupos.add(self.sistemas)
        r = self.abre(self.informatica.get_absolute_url())
        self.assertEqual(tarjeta(r, 'grupo_personas')['de_dentro'], 2)
        self.assertContains(r, 'y 2 más en los grupos de dentro')
        self.assertEqual(tarjeta(self.abre(self.redes.get_absolute_url()), 'grupo_personas')['de_dentro'], 0)

    def test_las_primeras_y_ver_las_demas(self):
        for i in range(TOPE + 2):
            Contacto.objects.create(nombre=f'Persona {i:02}', login=f'persona.{i:02}').grupos.add(self.desarrollo)
        r = self.abre(self.desarrollo.get_absolute_url())
        t = tarjeta(r, 'grupo_personas')
        self.assertEqual((t['n'], len(t['primeras']), t['mas']), (TOPE + 2, TOPE, 2))
        self.assertContains(r, f'href="{t["url"]}" class="list-group-item list-group-item-action py-2 small">'
                               f'Ver las {TOPE + 2}</a>', html=False)

    def test_un_grupo_sin_personas(self):
        r = self.abre(self.desarrollo.get_absolute_url())
        t = tarjeta(r, 'grupo_personas')
        self.assertEqual((t['n'], t['no_estan'], t['de_dentro']), (0, 0, 0))
        self.assertContains(r, 'Ninguna que siga directamente en el grupo.')


class GruposDeDentro(ConGrupos):
    def test_sus_hijos_con_su_responsable_y_sus_numeros(self):
        r = self.abre(self.informatica.get_absolute_url())
        t = tarjeta(r, 'grupo_dentro')
        self.assertEqual([f['g'] for f in t['filas']], [self.desarrollo, self.sistemas])
        sistemas = t['filas'][1]
        # Bea y Carlos (la que se fue no cuenta; Dani está en Redes, uno de sus grupos de dentro)
        self.assertEqual((sistemas['responsable'], sistemas['n_personas'], sistemas['n_grupos']), (self.d.inigo, 2, 1))
        self.assertEqual((t['filas'][0]['n_personas'], t['filas'][0]['n_grupos']), (0, 0))
        self.assertEqual(t['url'], f'{url_de(GrupoContactos, "lista")}?padre={self.informatica.pk}')
        self.assertEqual(self.abre(sistemas['url_personas']).context['filter'].qs.count(), 2)
        self.assertContains(r, f'{url_de(GrupoContactos, "nuevo")}?padre={self.informatica.pk}')
        # sin grupos dentro, no sale
        self.assertIsNone(tarjeta(self.abre(self.redes.get_absolute_url()), 'grupo_dentro'))

    def test_los_primeros_y_ver_los_demas(self):
        for i in range(TOPE + 1):
            GrupoContactos.objects.create(nombre=f'Equipo {i:02}', padre=self.desarrollo)
        r = self.abre(self.desarrollo.get_absolute_url())
        t = tarjeta(r, 'grupo_dentro')
        self.assertEqual((t['n'], len(t['filas']), t['mas']), (TOPE + 1, TOPE, 1))
        self.assertContains(r, f'Ver los {TOPE + 1}')


class LoQueUsa(ConGrupos):
    def test_las_aplicaciones_sin_las_retiradas_las_mas_criticas_primero(self):
        d = self.d
        vieja = Aplicacion.objects.create(nombre='Aplicación jubilada', criticidad='alta', estado='retirada')
        sin_criticidad = Aplicacion.objects.create(nombre='AGENDA', estado='pruebas')
        for a in (d.wiki, d.portal, vieja, sin_criticidad):
            a.usada_por.add(self.informatica)
        r = self.abre(self.informatica.get_absolute_url())
        p = partes(r, 'grupo_usa')['aplicaciones']
        self.assertEqual([f['o'] for f in p['filas']], [d.portal, d.wiki, sin_criticidad])
        self.assertEqual(p['n'], 3)
        self.assertEqual(p['url'], f'{url_de(Aplicacion, "lista")}?usada_por={self.informatica.pk}')
        self.assertEqual(p['filas'][0]['insignias'], [{'color': 'red', 'texto': 'Criticidad alta'}])
        self.assertNotIn('insignias', p['filas'][2])
        self.assertNotContains(r, 'Aplicación jubilada')
        self.assertContains(r, 'Criticidad media')
        self.assertContains(r, '>Pruebas</span>')                   # su estado

    def test_sin_aplicaciones_no_sale(self):
        self.assertIsNone(tarjeta(self.abre(self.informatica.get_absolute_url()), 'grupo_usa'))


class ANombreDelGrupo(ConGrupos):
    def test_las_licencias_de_su_departamento_sin_las_retiradas(self):
        d = self.d
        Licencia.objects.filter(pk=d.licencia_pronto.pk).update(departamento=self.informatica)
        Licencia.objects.create(producto='Suite ofimática E3', contrato='RET-1', retirada=True,
                                departamento=self.informatica)
        r = self.abre(self.informatica.get_absolute_url())
        p = partes(r, 'grupo_a_su_nombre')['licencias']
        self.assertEqual([f['o'] for f in p['filas']], [d.licencia_pronto])
        self.assertEqual(p['url'], f'{url_de(Licencia, "lista")}?departamento={self.informatica.pk}')
        self.assertEqual(p['filas'][0]['detalle'], d.licencia_pronto.falta())
        self.assertContains(r, 'Caduca pronto')                     # su situación
        self.assertNotContains(r, 'Suite ofimática E3')
        # sin nada a su nombre, no sale
        self.assertIsNone(tarjeta(self.abre(self.sistemas.get_absolute_url()), 'grupo_a_su_nombre'))

    def test_las_maquinas_de_su_departamento_sin_las_retiradas(self):
        d = self.d
        Maquina.objects.filter(pk=d.pc.pk).update(departamento=self.informatica)
        vieja = Maquina.objects.create(nombre='PC-VIEJO', categoria=d.categorias['Sobremesa'],
                                       departamento=self.informatica)
        with retirada(vieja):
            r = self.abre(self.informatica.get_absolute_url())
        p = partes(r, 'grupo_a_su_nombre')['maquinas']
        self.assertEqual([f['o'] for f in p['filas']], [d.pc])
        self.assertEqual(p['filas'][0]['detalle'], 'Sobremesa')
        self.assertEqual(p['url'], f'{url_de(Maquina, "lista")}?departamento={self.informatica.pk}')
        # la lista enlazada, sin las retiradas por defecto, tiene las mismas
        self.assertEqual(list(self.abre(p['url']).context['filter'].qs), [d.pc])

    def test_los_perifericos_de_su_departamento_sin_los_retirados(self):
        d = self.d
        Periferico.objects.filter(pk=d.camara.pk).update(departamento=self.informatica)
        Periferico.objects.create(tipo=d.monitor.tipo, num_serie='MON-RET-9', estado='retirado',
                                  departamento=self.informatica)
        p = partes(self.abre(self.informatica.get_absolute_url()), 'grupo_a_su_nombre')['perifericos']
        self.assertEqual([f['o'] for f in p['filas']], [d.camara])
        self.assertEqual(p['url'], f'{url_de(Periferico, "lista")}?departamento={self.informatica.pk}')
        self.assertIn(d.camara, self.abre(p['url']).context['filter'].qs)

    def test_sin_permiso_de_ver_maquinas_no_salen(self):
        Maquina.objects.filter(pk=self.d.pc.pk).update(departamento=self.informatica)
        peticion = RequestFactory().get('/')
        peticion.user = self.admin
        self.assertEqual(fichas._de_su_departamento('maquinas', Maquina, self.informatica, peticion)['n'], 1)
        peticion.user = get_user_model().objects.create_user('sin-permisos')
        self.assertIsNone(fichas._de_su_departamento('maquinas', Maquina, self.informatica, peticion))


class Permisos(ConGrupos):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.d.wiki.usada_por.add(cls.informatica)
        Licencia.objects.filter(pk=cls.d.licencia_pronto.pk).update(departamento=cls.informatica)

    def entra_con(self, *permisos):
        usuario = get_user_model().objects.create_user(f'con.{"-".join(permisos)}', '', None)
        usuario.user_permissions.set(Permission.objects.filter(codename__in=permisos))
        self.client.force_login(usuario)

    def test_solo_lectura_lo_ve_todo(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(self.informatica.get_absolute_url())
        for nombre in ('grupo_personas', 'grupo_dentro', 'grupo_usa', 'grupo_a_su_nombre'):
            self.assertIsNotNone(tarjeta(r, nombre), nombre)
        self.assertEqual(tarjeta(r, 'grupo_dentro')['filas'][1]['n_personas'], 2)
        self.assertNotContains(r, f'{url_de(GrupoContactos, "nuevo")}?padre=')     # sin el botón de añadir

    def test_sin_ver_las_personas(self):
        self.entra_con('view_grupocontactos', 'view_aplicacion', 'view_licencia')
        r = self.abre(self.informatica.get_absolute_url())
        self.assertIsNone(tarjeta(r, 'grupo_personas'))
        # sus grupos de dentro, sin el responsable ni cuántas personas tienen
        sistemas = tarjeta(r, 'grupo_dentro')['filas'][1]
        self.assertEqual((sistemas['responsable'], sistemas['n_personas'], sistemas['url_personas']),
                         (None, None, None))
        self.assertNotContains(r, 'Ana Ejemplo')
        self.assertIsNotNone(tarjeta(r, 'grupo_usa'))
        self.assertEqual(set(partes(r, 'grupo_a_su_nombre')), {'licencias'})

    def test_sin_ver_las_aplicaciones_ni_las_licencias(self):
        self.entra_con('view_grupocontactos', 'view_contacto')
        r = self.abre(self.informatica.get_absolute_url())
        self.assertIsNotNone(tarjeta(r, 'grupo_personas'))
        self.assertIsNone(tarjeta(r, 'grupo_usa'))
        self.assertIsNone(tarjeta(r, 'grupo_a_su_nombre'))
        self.assertNotContains(r, 'WIKI')


class Rendimiento(ConsultasFijas):
    """La ficha del grupo hace las mismas consultas con más personas, grupos de dentro, aplicaciones y licencias."""

    def test_no_crecen(self):
        d = self.d
        grupo = GrupoContactos.objects.create(nombre='Departamento grande', responsable=d.lucia)

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                hijo = GrupoContactos.objects.create(nombre=f'Equipo {i}', padre=grupo, responsable=d.inigo)
                GrupoContactos.objects.create(nombre=f'Subequipo {i}', padre=hijo)
                for donde, activo in ((grupo, True), (hijo, True), (grupo, False)):
                    Contacto.objects.create(nombre=f'Persona {donde.pk} {i} {activo}',
                                            login=f'p.{donde.pk}.{i}.{activo}', cargo='Técnico',
                                            activo=activo).grupos.add(donde)
                Aplicacion.objects.create(nombre=f'APP-{i}', criticidad='alta', responsable=d.lucia,
                                          proveedor=d.proveedor).usada_por.add(grupo)
                Licencia.objects.create(producto=f'Suite ofimática E3 {i}', departamento=grupo, proveedor=d.proveedor,
                                        fabricante=d.dell, responsable=d.lucia, caducidad=d.licencia_pronto.caducidad)
                Maquina.objects.create(nombre=f'pc-dep-{i}', categoria=d.categorias['Sobremesa'], departamento=grupo)
                Periferico.objects.create(tipo=d.monitor.tipo, modelo=d.modelo_monitor, num_serie=f'DEP-{i}',
                                          departamento=grupo)
        self.no_crecen([grupo.get_absolute_url()], crea)
