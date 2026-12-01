"""
Pruebas del impacto (aplicaciones/impacto.py) y de sus tarjetas, «Si falla» en la ficha de la aplicación y «Si se
para» en la de la máquina (aplicaciones/fichas.py): la cadena de las que dejan de funcionar con su distancia y «a
través de», los círculos y el límite, los grupos de «Usada por» y las personas (las de los grupos de dentro, una vez,
sin las que ya no están), sin las retiradas, los permisos, lo de Producción de un hipervisor y sus virtuales frente a
lo de otros entornos, y que las consultas no crecen con las filas.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import RequestFactory, SimpleTestCase

from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from personas.models import Contacto, GrupoContactos
from ubicaciones.tests_fichas import retirada

from . import impacto
from .models import Aplicacion, Despliegue


def tarjeta(respuesta, nombre):
    """Los datos de una tarjeta de la ficha (la de aplicaciones/inc/<nombre>.html), o None si no sale."""
    return next((t for t in respuesta.context['tarjetas'] if t['plantilla'] == f'aplicaciones/inc/{nombre}.html'),
                None)


def como(filas):
    """{aplicación: (distancia, a través de)} de las filas de un Impacto."""
    return {app: (distancia, via) for app, distancia, via in filas}


class Afectadas(SimpleTestCase):
    """afectadas() con las aristas dadas: (a, b) es «a depende de b». Sin base de datos."""

    def test_la_cadena_con_su_distancia_y_a_traves_de(self):
        # 1 ← 2 ← 3 ← 4: si falla 1, 2 la necesita, 3 a través de 2 y 4 también a través de 2 (la primera)
        todas, cortado = impacto.afectadas([1], [(2, 1), (3, 2), (4, 3)])
        self.assertEqual(todas, {1: (0, None), 2: (1, 1), 3: (2, 2), 4: (3, 2)})
        self.assertFalse(cortado)

    def test_lo_que_necesita_no_se_resiente(self):
        # 1 necesita 2: si falla 1, 2 sigue
        self.assertEqual(impacto.afectadas([1], [(1, 2)]), ({1: (0, None)}, False))

    def test_un_circulo_no_se_repite(self):
        # 1 ← 2 ← 3 ← 1
        todas, cortado = impacto.afectadas([1], [(2, 1), (3, 2), (1, 3)])
        self.assertEqual(todas, {1: (0, None), 2: (1, 1), 3: (2, 2)})
        self.assertFalse(cortado)
        # y la que se necesita a sí misma
        self.assertEqual(impacto.afectadas([1], [(1, 1)]), ({1: (0, None)}, False))

    def test_el_limite_marca_cortado(self):
        aristas = [(i, 1) for i in range(2, 10)] + [(20, 9)]
        todas, cortado = impacto.afectadas([1], aristas, limite=3)
        self.assertEqual((len(todas), cortado), (4, True))
        self.assertEqual(set(todas), {1, 2, 3, 4})          # las más cercanas, en orden
        # justo en el límite no se corta
        self.assertEqual(impacto.afectadas([1], aristas, limite=9)[1], False)
        self.assertEqual(impacto.afectadas([1], aristas, limite=8)[1], True)

    def test_varias_que_fallan_a_la_vez(self):
        # lo de una máquina: fallan 1 y 5; 2 necesita 1, 3 necesita 5 y 2, y 6 necesita 3
        todas, _ = impacto.afectadas([5, 1], [(2, 1), (3, 5), (3, 2), (6, 3)])
        self.assertEqual(todas, {1: (0, None), 5: (0, None), 2: (1, 1), 3: (1, 5), 6: (2, 3)})


class ConCadena(PruebaWeb):
    """DATOS ← NOMINAS ← PORTAL-EMPLEADO (el portal necesita las nóminas y estas los datos). Grupos: Informática con
    Sistemas dentro y Redes dentro de Sistemas, RRHH y «Informática - Norte», que no está dentro de Informática.
    NOMINAS la usa RRHH; PORTAL-EMPLEADO, Sistemas."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.datos = Aplicacion.objects.create(nombre='DATOS', criticidad='baja')
        cls.nominas = Aplicacion.objects.create(nombre='NOMINAS', criticidad='media')
        cls.portal_empleado = Aplicacion.objects.create(nombre='PORTAL-EMPLEADO', criticidad='alta')
        cls.nominas.depende_de.add(cls.datos)
        cls.portal_empleado.depende_de.add(cls.nominas)
        cls.informatica = GrupoContactos.objects.create(nombre='Informática')
        cls.sistemas = GrupoContactos.objects.create(nombre='Sistemas', padre=cls.informatica)
        cls.redes = GrupoContactos.objects.create(nombre='Redes', padre=cls.sistemas)
        cls.rrhh = GrupoContactos.objects.create(nombre='RRHH')
        cls.norte = GrupoContactos.objects.create(nombre='Informática - Norte')
        cls.nominas.usada_por.add(cls.rrhh)
        cls.portal_empleado.usada_por.add(cls.sistemas)

        def persona(nombre, *grupos, **campos):
            p = Contacto.objects.create(nombre=nombre, login=nombre.lower().replace(' ', '.'), **campos)
            p.grupos.set(grupos)
            return p
        persona('Ana Ejemplo', cls.sistemas)
        persona('Bea Ejemplo', cls.redes)                          # en un grupo de dentro de Sistemas
        persona('Carlos Ejemplo', cls.rrhh, cls.sistemas)          # en dos: cuenta una vez
        persona('Dani Ejemplo', cls.rrhh, activo=False)            # ya no está
        persona('Eva Ejemplo', cls.norte)                          # en un grupo que no usa nada
        persona('Fran Ejemplo', cls.informatica)                   # en el de arriba de Sistemas: no cuenta

    def peticion(self, usuario=None):
        p = RequestFactory().get('/')
        p.user = usuario or self.admin
        return p

    def de(self, app, usuario=None):
        return impacto.de_aplicacion(app, self.peticion(usuario))


class SiFalla(ConCadena):
    def test_la_cadena(self):
        i = self.de(self.datos)
        # PORTAL-EMPLEADO, más crítica, primero
        self.assertEqual([a for a, _, _ in i.aplicaciones], [self.portal_empleado, self.nominas])
        self.assertEqual(como(i.aplicaciones), {self.nominas: (1, self.datos),
                                                self.portal_empleado: (2, self.nominas)})
        self.assertFalse(i.cortado)
        # lo que necesita no se resiente: si falla NOMINAS, DATOS sigue
        self.assertEqual(como(self.de(self.nominas).aplicaciones), {self.portal_empleado: (1, self.nominas)})

    def test_en_la_ficha(self):
        r = self.abre(self.datos.get_absolute_url())
        t = tarjeta(r, 'impacto_aplicacion')
        self.assertEqual([(f['o'], f['detalle']) for f in t['filas']],
                         [(self.portal_empleado, 'a través de NOMINAS'), (self.nominas, 'la necesita')])
        self.assertContains(r, 'Si falla')
        self.assertContains(r, 'a través de NOMINAS')
        self.assertContains(r, 'Criticidad alta')
        # cada grupo, por su ruta y enlazado a su ficha
        self.assertContains(r, f'href="{self.sistemas.get_absolute_url()}" '
                               f'class="list-group-item list-group-item-action ps-5 py-2">Informática / Sistemas</a>',
                            html=False)
        # DATOS no dice quién la usa
        self.assertTrue(t['ella_sin_usada_por'])
        self.assertContains(r, 'Nadie ha apuntado quién la usa (Usada por).')

    def test_un_circulo_no_se_repite(self):
        self.datos.depende_de.add(self.portal_empleado)
        i = self.de(self.datos)
        self.assertEqual(como(i.aplicaciones), {self.nominas: (1, self.datos),
                                                self.portal_empleado: (2, self.nominas)})
        self.abre(self.datos.get_absolute_url())

    def test_el_limite_marca_cortado(self):
        with mock.patch.object(impacto, 'LIMITE', 1):
            i = self.de(self.datos)
            r = self.abre(self.datos.get_absolute_url())
        self.assertEqual(como(i.aplicaciones), {self.nominas: (1, self.datos)})
        self.assertTrue(i.cortado)
        self.assertTrue(tarjeta(r, 'impacto_aplicacion')['cortado'])
        self.assertContains(r, 'Hay más: se cuentan las 1 más cercanas.')

    def test_los_grupos_de_usada_por_de_todas(self):
        self.datos.usada_por.add(self.norte)
        i = self.de(self.datos)
        # los de NOMINAS y PORTAL-EMPLEADO y el suyo, por su ruta
        # (cada uno debajo del que lo contiene: «Informática / Sistemas» antes que «Informática - Norte»)
        self.assertEqual(i.grupos, [self.sistemas, self.norte, self.rrhh])
        self.assertEqual([str(g) for g in i.grupos], ['Informática / Sistemas', 'Informática - Norte', 'RRHH'])
        self.assertEqual(i.sin_usada_por, [])
        self.assertFalse(tarjeta(self.abre(self.datos.get_absolute_url()), 'impacto_aplicacion')['ella_sin_usada_por'])

    def test_las_personas_una_vez_con_las_de_los_grupos_de_dentro(self):
        # Ana y Bea (Redes está dentro de Sistemas) y Carlos (en RRHH y en Sistemas), una vez; Dani ya no está, Eva
        # está en un grupo que no la usa y Fran en el de arriba de Sistemas
        i = self.de(self.datos)
        self.assertEqual(i.personas, 3)
        self.assertEqual(impacto.personas_de_grupos([self.sistemas.pk, self.rrhh.pk]), 3)
        self.assertEqual(impacto.personas_de_grupos([self.rrhh.pk]), 1)
        # Informática lleva dentro Sistemas y Redes; con Sistemas también, nadie cuenta dos veces
        self.assertEqual(impacto.personas_de_grupos([self.informatica.pk]), 4)
        self.assertEqual(impacto.personas_de_grupos([self.informatica.pk, self.sistemas.pk, self.redes.pk]), 4)
        self.assertEqual(impacto.personas_de_grupos([]), 0)

    def test_n_personas_abre_su_lista_si_es_un_grupo(self):
        # NOMINAS: la usa RRHH
        r = self.abre(self.nominas.get_absolute_url())
        t = tarjeta(r, 'impacto_aplicacion')
        self.assertEqual((t['personas'], t['filas'][0]['o']), (3, self.portal_empleado))
        # PORTAL-EMPLEADO (Sistemas, con Redes dentro) y NOMINAS (RRHH): son dos grupos, sin enlace
        self.assertIsNone(t['url_personas'])
        self.assertContains(r, '<span>3 personas</span>', html=False)
        # PORTAL-EMPLEADO: solo Sistemas; el enlace lleva Redes, que está dentro, y su lista cuadra con el número
        t = tarjeta(self.abre(self.portal_empleado.get_absolute_url()), 'impacto_aplicacion')
        self.assertEqual(t['personas'], 3)
        lista = url_de(Contacto, 'lista')
        self.assertEqual(t['url_personas'], f'{lista}?grupos={self.sistemas.pk}&grupos={self.redes.pk}')
        self.assertEqual(self.abre(t['url_personas']).context['filter'].qs.count(), 3)

    def test_sin_nada(self):
        # PORTAL, de los datos de ejemplo: nada la necesita y nadie ha dicho quién la usa
        r = self.abre(self.d.portal.get_absolute_url())
        t = tarjeta(r, 'impacto_aplicacion')
        self.assertEqual((t['filas'], t['grupos'], t['personas']), ([], [], 0))
        self.assertContains(r, 'No consta que nada dependa de ella.')
        self.assertContains(r, 'Nadie ha apuntado quién la usa (Usada por).')

    def test_las_retiradas_quedan_fuera(self):
        # NOMINAS, retirada: ni sale ni lleva el fallo a PORTAL-EMPLEADO, ni cuentan sus grupos
        Aplicacion.objects.filter(pk=self.nominas.pk).update(estado='retirada')
        i = self.de(self.datos)
        self.assertEqual((i.aplicaciones, i.grupos, i.personas), ([], [], 0))
        # si PORTAL-EMPLEADO necesita también DATOS, la tumba directamente
        self.portal_empleado.depende_de.add(self.datos)
        i = self.de(self.datos)
        self.assertEqual(como(i.aplicaciones), {self.portal_empleado: (1, self.datos)})
        self.assertEqual(i.grupos, [self.sistemas])
        # (la tarjeta «Dependencias» y el diagrama la siguen enseñando: son de lo que dice su «Depende de»)
        t = tarjeta(self.abre(self.datos.get_absolute_url()), 'impacto_aplicacion')
        self.assertEqual([f['o'] for f in t['filas']], [self.portal_empleado])

    def test_las_que_no_dicen_quien_las_usa(self):
        otra = Aplicacion.objects.create(nombre='INFORMES')
        otra.depende_de.add(self.nominas)
        i = self.de(self.datos)
        self.assertEqual(set(i.sin_usada_por), {self.datos, otra})
        r = self.abre(self.datos.get_absolute_url())
        t = tarjeta(r, 'impacto_aplicacion')
        self.assertEqual([f['o'] for f in t['filas'] if f['sin_usada_por']], [otra])
        self.assertEqual(t['otras_sin_usada_por'], 1)
        self.assertContains(r, 'a través de NOMINAS · sin «Usada por»')
        self.assertContains(r, '1 de las que dejan de funcionar no dice quién las usa.')


class Permisos(ConCadena):
    def usuario(self, *permisos):
        u = get_user_model().objects.create_user(f'con.{"-".join(permisos)}', '', None)
        u.user_permissions.set(Permission.objects.filter(codename__in=permisos))
        return get_user_model().objects.get(pk=u.pk)        # sin la caché de permisos

    def test_sin_ver_los_grupos_no_salen_ni_grupos_ni_personas(self):
        u = self.usuario('view_aplicacion', 'view_contacto')
        i = self.de(self.datos, u)
        self.assertEqual(len(i.aplicaciones), 2)
        self.assertEqual((i.grupos, i.personas), (None, None))
        self.client.force_login(u)
        r = self.abre(self.datos.get_absolute_url())
        t = tarjeta(r, 'impacto_aplicacion')
        self.assertEqual((t['grupos'], t['personas']), (None, None))
        self.assertNotContains(r, 'Informática / Sistemas')
        self.assertNotContains(r, '<b>Afecta a</b>', html=False)

    def test_sin_ver_las_personas(self):
        u = self.usuario('view_aplicacion', 'view_grupocontactos')
        i = self.de(self.datos, u)
        self.assertEqual((i.grupos, i.personas), ([self.sistemas, self.rrhh], None))

    def test_sin_ver_las_aplicaciones(self):
        i = self.de(self.datos, self.usuario('view_grupocontactos', 'view_contacto'))
        self.assertEqual((i.aplicaciones, i.sin_usada_por, i.personas), (None, None, 3))
        self.assertIsNone(impacto.de_maquina(self.d.esxi, self.peticion(self.usuario('view_maquina'))).despliegues)

    def test_solo_lectura_lo_ve_todo(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        t = tarjeta(self.abre(self.datos.get_absolute_url()), 'impacto_aplicacion')
        self.assertEqual((len(t['filas']), len(t['grupos']), t['personas']), (2, 2, 3))
        self.assertIsNotNone(tarjeta(self.abre(self.d.esxi.get_absolute_url()), 'impacto_maquina'))


class SiSePara(ConCadena):
    """El hipervisor de los datos de ejemplo (esxi01) aloja srv-web, con WIKI en Producción (y PORTAL la necesita).
    Se le añade srv-pruebas, con NOMINAS en Pruebas."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.srv_pruebas = Maquina.objects.create(nombre='srv-pruebas', tipo='virtual', host=d.esxi,
                                                 categoria=d.categorias['Servidor'])
        cls.despliegue_pruebas = Despliegue.objects.create(aplicacion=cls.nominas, maquina=cls.srv_pruebas,
                                                           entorno='pruebas', funcion='Backend')
        cls.usuarios_wiki = GrupoContactos.objects.create(nombre='Usuarios de la wiki')
        d.wiki.usada_por.add(cls.usuarios_wiki)
        Contacto.objects.create(nombre='Gil Ejemplo', login='gil.ejemplo').grupos.add(cls.usuarios_wiki)

    def test_solo_cuenta_lo_de_produccion(self):
        d = self.d
        i = impacto.de_maquina(d.esxi, self.peticion())
        self.assertEqual(i.virtuales, 2)
        self.assertEqual(i.despliegues, [self.despliegue_pruebas, d.despliegue])       # por su máquina
        # WIKI (en srv-web, Producción) y PORTAL, que la necesita; NOMINAS (Pruebas) no tumba nada
        self.assertEqual(como(i.aplicaciones), {d.wiki: (0, None), d.portal: (1, d.wiki)})
        self.assertEqual(i.otros_entornos, [self.despliegue_pruebas])
        # ni RRHH (de NOMINAS) ni Sistemas (de PORTAL-EMPLEADO, que necesita NOMINAS) cuentan
        self.assertEqual((i.grupos, i.personas), ([self.usuarios_wiki], 1))
        self.assertEqual(i.sin_usada_por, [d.portal])

    def test_en_la_ficha_del_hipervisor(self):
        d = self.d
        r = self.abre(d.esxi.get_absolute_url())
        t = tarjeta(r, 'impacto_maquina')
        self.assertEqual([(f['o'], f['detalle']) for f in t['filas']],
                         [(d.portal, 'necesita WIKI'), (d.wiki, 'desplegada en srv-web')])
        self.assertContains(r, 'Si se para')
        self.assertContains(r, 'Se paran también las <b>2</b> máquinas alojadas en ella', html=False)
        # «Ver las 2» abre las alojadas, y su lista cuadra con el número
        self.assertEqual(t['url_virtuales'], f'{url_de(Maquina, "lista")}?host={d.esxi.pk}')
        self.assertContains(r, f'href="{t["url_virtuales"]}" class="ms-auto small text-nowrap">Ver las 2</a>',
                            html=False)
        self.assertEqual(self.abre(t['url_virtuales']).context['filter'].qs.count(), 2)
        # lo de Pruebas, aparte
        self.assertContains(r, 'En otros entornos')
        self.assertContains(r, 'Backend · en srv-pruebas')
        self.assertContains(r, '<span class="badge bg-secondary-lt ms-auto">Pruebas</span>', html=False)
        # un solo grupo: «1 persona» abre su lista
        self.assertEqual(self.abre(t['url_personas']).context['filter'].qs.count(), t['personas'])

    def test_en_la_ficha_de_la_virtual(self):
        # srv-web: WIKI desplegada en ella misma; no aloja nada
        d = self.d
        t = tarjeta(self.abre(d.vm.get_absolute_url()), 'impacto_maquina')
        self.assertEqual(t['virtuales'], 0)
        self.assertEqual([(f['o'], f['detalle']) for f in t['filas']],
                         [(d.portal, 'necesita WIKI'), (d.wiki, 'desplegada aquí')])
        # en ella y en una alojada en ella
        Despliegue.objects.create(aplicacion=d.wiki, maquina=d.esxi, funcion='Base de datos')
        t = tarjeta(self.abre(d.esxi.get_absolute_url()), 'impacto_maquina')
        self.assertIn((d.wiki, 'desplegada aquí y en srv-web'), [(f['o'], f['detalle']) for f in t['filas']])

    def test_lo_de_otro_entorno_de_lo_que_ya_esta_en_produccion(self):
        # WIKI también en Pruebas en srv-pruebas: ya cuenta por la de Producción, no sale aparte
        d = self.d
        Despliegue.objects.create(aplicacion=d.wiki, maquina=self.srv_pruebas, entorno='pruebas')
        self.assertEqual(impacto.de_maquina(d.esxi, self.peticion()).otros_entornos, [self.despliegue_pruebas])

    def test_solo_de_otros_entornos(self):
        t = tarjeta(self.abre(self.srv_pruebas.get_absolute_url()), 'impacto_maquina')
        self.assertEqual((t['filas'], [d for d in t['otros']]), ([], [self.despliegue_pruebas]))
        self.assertNotContains(self.abre(self.srv_pruebas.get_absolute_url()), '<b>Afecta a</b>', html=False)

    def test_un_pc_sin_nada_no_la_lleva(self):
        r = self.abre(self.d.pc.get_absolute_url())
        self.assertIsNone(tarjeta(r, 'impacto_maquina'))
        self.assertNotContains(r, 'Si se para')

    def test_una_alojada_retirada_no_cuenta(self):
        d = self.d
        with retirada(self.srv_pruebas):
            i = impacto.de_maquina(d.esxi, self.peticion())
        self.assertEqual((i.virtuales, i.otros_entornos), (1, []))

    def test_las_aplicaciones_retiradas_no_cuentan(self):
        d = self.d
        Aplicacion.objects.filter(pk__in=[d.wiki.pk, self.nominas.pk]).update(estado='retirada')
        i = impacto.de_maquina(d.esxi, self.peticion())
        self.assertEqual((i.despliegues, i.aplicaciones, i.grupos), ([], [], []))
        # le quedan sus alojadas: la tarjeta sale, sin nada desplegado
        r = self.abre(d.esxi.get_absolute_url())
        self.assertEqual(tarjeta(r, 'impacto_maquina')['virtuales'], 2)
        self.assertContains(r, 'No consta nada desplegado en ella ni en las alojadas en ella.')
        self.assertIsNone(tarjeta(self.abre(d.vm.get_absolute_url()), 'impacto_maquina'))


class Rendimiento(ConsultasFijas):
    """Las fichas de una aplicación y de un hipervisor hacen las mismas consultas con más aplicaciones que la
    necesitan, grupos, personas y máquinas alojadas."""

    def test_no_crecen(self):
        d = self.d
        base = Aplicacion.objects.create(nombre='BASE', criticidad='alta')
        Despliegue.objects.create(aplicacion=base, maquina=d.esxi, funcion='Base de datos')
        departamento = GrupoContactos.objects.create(nombre='Departamento grande')

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                grupo = GrupoContactos.objects.create(nombre=f'Equipo {i}', padre=departamento)
                for activo in (True, False):
                    Contacto.objects.create(nombre=f'Persona {i} {activo}', login=f'p.{i}.{activo}',
                                            activo=activo).grupos.add(grupo, departamento)
                # una que la necesita directamente y otra a través de ella, cada una con su grupo
                directa = Aplicacion.objects.create(nombre=f'DIRECTA-{i}', criticidad='media')
                directa.depende_de.add(base)
                directa.usada_por.add(grupo)
                lejana = Aplicacion.objects.create(nombre=f'LEJANA-{i}')
                lejana.depende_de.add(directa)
                lejana.usada_por.add(grupo, departamento)
                # una virtual con lo suyo en Producción y en Pruebas
                vm = Maquina.objects.create(nombre=f'vm-{i}', tipo='virtual', host=d.esxi,
                                            categoria=d.categorias['Servidor'])
                Despliegue.objects.create(aplicacion=Aplicacion.objects.create(nombre=f'EN-VM-{i}'), maquina=vm)
                Despliegue.objects.create(aplicacion=Aplicacion.objects.create(nombre=f'PRUEBAS-{i}'), maquina=vm,
                                          entorno='pruebas')
        self.no_crecen([base.get_absolute_url(), d.esxi.get_absolute_url()], crea)
