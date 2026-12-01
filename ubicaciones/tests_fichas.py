"""
Pruebas de las fichas de la sede y de la ubicación (ubicaciones/fichas.py): el árbol de la sede con su sangría y lo
que hay en cada una, las máquinas por categoría contadas por su sede calculada (también las virtuales sin sede, por la
de su anfitrión o la de la ubicación de su anfitrión), los periféricos por la sede de su ubicación, sin lo retirado;
en la ubicación, su ruta enlazada, lo que hay en ella y lo de dentro; los permisos, y que las consultas no crecen con
las filas.
"""
from contextlib import contextmanager
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission

from maquinas.models import CategoriaMaquina, Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from nucleo.tarjetas import TOPE
from perifericos.models import Periferico
from personas.models import Contacto

from .models import Sede, TipoUbicacion, Ubicacion


def tarjeta(respuesta, nombre):
    """Los datos de una tarjeta de la ficha (la de la plantilla ubicaciones/inc/<nombre>.html), o None si no sale."""
    return next((t for t in respuesta.context['tarjetas'] if t['plantilla'] == f'ubicaciones/inc/{nombre}.html'), None)


@contextmanager
def retirada(maquina):
    """La máquina, retirada (estado Retirada: Maquina.RETIRADOS) dentro del bloque y después."""
    Maquina.objects.filter(pk=maquina.pk).update(estado='retirada')
    yield


class ConArbol(PruebaWeb):
    """Sede central: CPD (con el ESXi y la cámara de los datos de ejemplo), Edificio B / Planta 1 / Aula 2 (con un
    portátil sin sede, un monitor, una persona que sigue y otra que ya no está) y Edificio B - Norte, que no está
    dentro del Edificio B."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        tipo = {t.nombre: t for t in TipoUbicacion.objects.all()}
        cls.edificio = Ubicacion.objects.create(sede=d.sede, nombre='Edificio B', tipo=tipo['Edificio'])
        cls.planta = Ubicacion.objects.create(sede=d.sede, padre=cls.edificio, nombre='Planta 1', tipo=tipo['Planta'])
        cls.aula = Ubicacion.objects.create(sede=d.sede, padre=cls.planta, nombre='Aula 2', tipo=tipo['Aula'],
                                            estado='planificada')
        cls.norte = Ubicacion.objects.create(sede=d.sede, nombre='Edificio B - Norte')
        # sin sede: cuenta en la de su ubicación
        cls.portatil = Maquina.objects.create(nombre='PORTATIL-07', categoria=d.categorias['Portátil'],
                                              ubicacion=cls.aula)
        cls.monitor_aula = Periferico.objects.create(tipo=d.monitor.tipo, num_serie='MON-AULA-1', ubicacion=cls.aula)
        cls.ana = Contacto.objects.create(nombre='Ana Ejemplo', login='ana.ejemplo', ubicacion=cls.aula)
        Contacto.objects.create(nombre='Persona Que Se Fue', login='se.fue', ubicacion=cls.aula, activo=False)


class FichaDeLaSede(ConArbol):
    def test_el_arbol_con_su_sangria_y_sus_numeros(self):
        r = self.abre(self.d.sede.get_absolute_url())
        t = tarjeta(r, 'sede_ubicaciones')
        # cada una debajo de la que la contiene: «Edificio B - Norte» no se mete entre el Edificio B y lo de dentro
        self.assertEqual([(f['u'].nombre, f['nivel']) for f in t['filas']],
                         [('CPD', 0), ('Edificio B', 0), ('Planta 1', 1), ('Aula 2', 2), ('Edificio B - Norte', 0)])
        numeros = {f['u'].nombre: {n['texto'] for n in f['numeros']} for f in t['filas']}
        self.assertEqual(numeros['CPD'], {'1 máquina', '1 periférico'})
        # directamente en ella: la que ya no está no cuenta, y en la planta y el edificio no hay nada
        self.assertEqual(numeros['Aula 2'], {'1 máquina', '1 periférico', '1 persona'})
        self.assertEqual(numeros['Edificio B'], set())
        self.assertEqual(numeros['Planta 1'], set())
        self.assertEqual(t['n'], 5)
        self.assertEqual(t['mas'], 0)
        aula = next(f for f in t['filas'] if f['u'] == self.aula)
        self.assertIn(f'{url_de(Maquina, "lista")}?ubicacion={self.aula.pk}', {n['url'] for n in aula['numeros']})
        self.assertIn(f'{url_de(Contacto, "lista")}?ubicacion={self.aula.pk}', {n['url'] for n in aula['numeros']})
        self.assertContains(r, 'padding-left: calc(1rem + 2 * 1.25rem)')
        self.assertContains(r, 'Planificada')             # su estado, porque no está activa
        self.assertContains(r, 'ti-school')               # el icono de su tipo

    def test_como_mucho_las_del_tope(self):
        with mock.patch('ubicaciones.fichas.MAX_ARBOL', 3):
            r = self.abre(self.d.sede.get_absolute_url())
        t = tarjeta(r, 'sede_ubicaciones')
        self.assertEqual(len(t['filas']), 3)
        self.assertEqual((t['n'], t['mas']), (5, 2))
        self.assertContains(r, f'href="{url_de(Ubicacion, "lista")}?sede={self.d.sede.pk}">Ver las 5</a>', html=False)

    def test_una_sede_sin_ubicaciones(self):
        vacia = Sede.objects.create(nombre='Sede vacía')
        r = self.abre(vacia.get_absolute_url())
        self.assertEqual(tarjeta(r, 'sede_ubicaciones')['filas'], [])
        self.assertContains(r, 'Todavía no tiene ubicaciones.')

    def test_las_maquinas_por_categoria(self):
        d = self.d
        sin_categoria = Maquina.objects.create(nombre='sin-categoria', sede=d.sede)
        r = self.abre(d.sede.get_absolute_url())
        que = tarjeta(r, 'sede_que_hay')['maquinas']
        # el ESXi, la VM (por su anfitrión), el PC, el portátil (por su ubicación) y la de sin categoría
        self.assertEqual({(c['categoria'].nombre if c['categoria'] else None): c['n'] for c in que['categorias']},
                         {'Hipervisor': 1, 'Servidor': 1, 'Sobremesa': 1, 'Portátil': 1, None: 1})
        self.assertEqual(que['n'], 5)
        lista = f'{url_de(Maquina, "lista")}?sede={d.sede.pk}'
        self.assertEqual(que['url'], lista)
        portatil = next(c for c in que['categorias'] if c['categoria'] == d.categorias['Portátil'])
        self.assertEqual(portatil['url'], f'{lista}&categoria={d.categorias["Portátil"].pk}')
        # como en el menú: por tipo y nombre, y las de sin categoría al final, sin enlace
        tipos = [c['categoria'].tipo for c in que['categorias'] if c['categoria']]
        self.assertEqual(tipos, sorted(tipos, key=('usuario', 'servidor', 'red', 'dispositivo').index))
        self.assertIsNone(que['categorias'][-1]['categoria'])
        self.assertIsNone(que['categorias'][-1]['url'])
        self.assertContains(r, 'Sin categoría')
        sin_categoria.delete()

    def test_una_virtual_sin_sede_cuenta_en_la_de_su_anfitrion_o_en_la_de_su_ubicacion(self):
        d = self.d
        otra = Sede.objects.create(nombre='Sede norte')
        sala = Ubicacion.objects.create(sede=otra, nombre='Sala técnica')
        # un anfitrión sin sede en una ubicación de la otra sede, con una virtual sin sede ni ubicación
        anfitrion = Maquina.objects.create(nombre='esxi-norte', categoria=d.categorias['Hipervisor'], ubicacion=sala)
        Maquina.objects.create(nombre='vm-norte', tipo='virtual', categoria=d.categorias['Servidor'], host=anfitrion)
        que = tarjeta(self.abre(otra.get_absolute_url()), 'sede_que_hay')['maquinas']
        self.assertEqual({c['categoria'].nombre: c['n'] for c in que['categorias']}, {'Hipervisor': 1, 'Servidor': 1})
        # y la VM de los datos de ejemplo, en la del ESXi (que no es esta)
        central = tarjeta(self.abre(d.sede.get_absolute_url()), 'sede_que_hay')['maquinas']
        self.assertEqual({c['categoria'].nombre: c['n'] for c in central['categorias']}['Servidor'], 1)

    def test_una_maquina_retirada_no_cuenta(self):
        with retirada(self.portatil):
            que = tarjeta(self.abre(self.d.sede.get_absolute_url()), 'sede_que_hay')['maquinas']
            arbol = tarjeta(self.abre(self.d.sede.get_absolute_url()), 'sede_ubicaciones')
        self.assertNotIn('Portátil', {c['categoria'].nombre for c in que['categorias']})
        self.assertEqual(que['n'], 3)
        aula = next(f for f in arbol['filas'] if f['u'] == self.aula)
        self.assertEqual({n['texto'] for n in aula['numeros']}, {'1 periférico', '1 persona'})

    def test_los_perifericos_por_la_sede_de_su_ubicacion(self):
        d = self.d
        # la cámara del CPD y el monitor del aula; el monitor sin ubicación y el retirado no cuentan
        Periferico.objects.create(tipo=d.monitor.tipo, num_serie='MON-RET-1', ubicacion=d.cpd, estado='retirado')
        r = self.abre(d.sede.get_absolute_url())
        que = tarjeta(r, 'sede_que_hay')['perifericos']
        self.assertEqual(que['n'], 2)
        # su enlace, a la lista de periféricos filtrada por la sede (la de su ubicación), que también enseña el
        # retirado
        self.assertEqual(que['url'], f'{url_de(Periferico, "lista")}?sede={d.sede.pk}')
        self.assertEqual(self.abre(que['url']).context['filter'].qs.count(), 3)

    def test_cada_numero_es_el_de_su_lista_enlazada(self):
        d = self.d
        Maquina.objects.create(nombre='VDI-01', tipo='virtual', categoria=d.categorias['VDI'], host=d.esxi)
        retirar = Maquina.objects.create(nombre='VDI-02', tipo='virtual', categoria=d.categorias['VDI'], host=d.esxi)
        with retirada(retirar):
            que = tarjeta(self.abre(d.sede.get_absolute_url()), 'sede_que_hay')['maquinas']
            for fila in [que, *que['categorias']]:
                if fila.get('url'):
                    with self.subTest(fila['url']):
                        self.assertEqual(self.abre(fila['url']).context['filter'].qs.count(), fila['n'])


class FichaDeLaUbicacion(ConArbol):
    def test_donde_esta_con_su_ruta_enlazada(self):
        r = self.abre(self.aula.get_absolute_url())
        t = tarjeta(r, 'donde_esta')
        self.assertEqual(t['sede'], self.d.sede)
        self.assertEqual([a['u'] for a in t['arriba']], [self.edificio, self.planta])
        self.assertEqual(t['nivel'], 3)
        for objeto in (self.d.sede, self.edificio, self.planta):
            self.assertContains(r, f'href="{objeto.get_absolute_url()}"')
        # una que está directamente en la sede: solo la sede
        self.assertEqual(tarjeta(self.abre(self.d.cpd.get_absolute_url()), 'donde_esta')['arriba'], [])

    def test_que_hay_aqui_y_lo_de_dentro(self):
        partes = {p['clave']: p for p in tarjeta(self.abre(self.aula.get_absolute_url()), 'que_hay_aqui')['partes']}
        self.assertEqual(list(partes), ['maquinas', 'perifericos', 'personas'])
        self.assertEqual(partes['maquinas']['primeras'], [self.portatil])
        self.assertEqual(partes['perifericos']['primeras'], [self.monitor_aula])
        self.assertEqual(partes['personas']['primeras'], [self.ana])         # la que ya no está, no
        self.assertEqual(partes['personas']['url'], f'{url_de(Contacto, "lista")}?ubicacion={self.aula.pk}')
        # en el edificio no hay nada directamente, pero sí dentro (y el «Edificio B - Norte» no está dentro)
        Maquina.objects.create(nombre='pc-norte', categoria=self.d.categorias['Sobremesa'], ubicacion=self.norte)
        r = self.abre(self.edificio.get_absolute_url())
        partes = {p['clave']: p for p in tarjeta(r, 'que_hay_aqui')['partes']}
        self.assertEqual({c: (p['n'], p['con_dentro']) for c, p in partes.items()},
                         {'maquinas': (0, 1), 'perifericos': (0, 1), 'personas': (0, 1)})
        self.assertContains(r, '1 contando lo de dentro')

    def test_dentro_sus_hijas_con_lo_que_tienen(self):
        t = tarjeta(self.abre(self.edificio.get_absolute_url()), 'dentro')
        self.assertEqual([f['u'] for f in t['filas']], [self.planta])
        # la planta, con lo del aula que tiene dentro
        self.assertEqual({n['texto'] for n in t['filas'][0]['numeros']}, {'1 máquina', '1 periférico', '1 persona'})
        self.assertEqual(t['url_lista'], f'{url_de(Ubicacion, "lista")}?padre={self.edificio.pk}')
        # sin hijas, no sale
        self.assertIsNone(tarjeta(self.abre(self.aula.get_absolute_url()), 'dentro'))

    def test_las_primeras_y_ver_las_demas(self):
        d = self.d
        for i in range(TOPE + 2):
            Maquina.objects.create(nombre=f'PC-PLANTA-{i:02}', categoria=d.categorias['Sobremesa'], ubicacion=self.planta)
        r = self.abre(self.planta.get_absolute_url())
        maquinas = tarjeta(r, 'que_hay_aqui')['partes'][0]
        self.assertEqual((maquinas['n'], len(maquinas['primeras']), maquinas['mas']), (TOPE + 2, TOPE, 2))
        self.assertEqual(maquinas['con_dentro'], TOPE + 3)
        self.assertContains(r, f'href="{url_de(Maquina, "lista")}?ubicacion={self.planta.pk}"')
        self.assertContains(r, f'Ver las {TOPE + 2}')

    def test_una_maquina_retirada_no_esta(self):
        with retirada(self.portatil):
            partes = tarjeta(self.abre(self.aula.get_absolute_url()), 'que_hay_aqui')['partes']
        self.assertEqual(partes[0]['primeras'], [])
        self.assertEqual((partes[0]['n'], partes[0]['con_dentro']), (0, 0))


class Permisos(ConArbol):
    def entra_con(self, *permisos):
        usuario = get_user_model().objects.create_user(f'con.{len(permisos)}.permisos', '', None)
        usuario.user_permissions.set(Permission.objects.filter(codename__in=permisos))
        self.client.force_login(usuario)

    def test_solo_lectura_las_ve(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(self.d.sede.get_absolute_url())
        self.assertEqual(set(tarjeta(r, 'sede_que_hay')), {'maquinas', 'perifericos', 'plantilla'})
        self.assertEqual(len(tarjeta(r, 'sede_ubicaciones')['filas']), 5)
        self.assertNotContains(r, f'{url_de(Ubicacion, "nuevo")}?sede=')     # sin el botón de añadir
        r = self.abre(self.edificio.get_absolute_url())
        for nombre in ('donde_esta', 'que_hay_aqui', 'dentro'):
            self.assertIsNotNone(tarjeta(r, nombre), nombre)

    def test_sin_ver_las_maquinas_no_salen_las_maquinas(self):
        self.entra_con('view_sede', 'view_ubicacion', 'view_periferico', 'view_contacto')
        r = self.abre(self.d.sede.get_absolute_url())
        self.assertEqual(set(tarjeta(r, 'sede_que_hay')), {'perifericos', 'plantilla'})
        aula = next(f for f in tarjeta(r, 'sede_ubicaciones')['filas'] if f['u'] == self.aula)
        self.assertEqual({n['texto'] for n in aula['numeros']}, {'1 periférico', '1 persona'})
        r = self.abre(self.aula.get_absolute_url())
        self.assertEqual([p['clave'] for p in tarjeta(r, 'que_hay_aqui')['partes']], ['perifericos', 'personas'])
        self.assertNotContains(r, 'PORTATIL-07')
        dentro = tarjeta(self.abre(self.edificio.get_absolute_url()), 'dentro')
        self.assertEqual({n['texto'] for n in dentro['filas'][0]['numeros']}, {'1 periférico', '1 persona'})

    def test_sin_ver_nada_de_lo_que_hay(self):
        self.entra_con('view_sede', 'view_ubicacion')
        r = self.abre(self.d.sede.get_absolute_url())
        self.assertIsNone(tarjeta(r, 'sede_que_hay'))
        self.assertTrue(all(f['numeros'] == [] for f in tarjeta(r, 'sede_ubicaciones')['filas']))
        self.assertIsNone(tarjeta(self.abre(self.aula.get_absolute_url()), 'que_hay_aqui'))
        # sin ver las ubicaciones, la sede no enseña su árbol
        self.entra_con('view_sede')
        self.assertIsNone(tarjeta(self.abre(self.d.sede.get_absolute_url()), 'sede_ubicaciones'))

    def test_sin_ver_las_sedes_la_sede_va_sin_enlace(self):
        self.entra_con('view_ubicacion')
        r = self.abre(self.aula.get_absolute_url())
        self.assertFalse(tarjeta(r, 'donde_esta')['ver_sede'])
        self.assertContains(r, '<i class="ti ti-building" aria-hidden="true"></i>Sede central</div>')


class Rendimiento(ConsultasFijas):
    """Las fichas de la sede y de la ubicación hacen las mismas consultas con más ubicaciones, máquinas, periféricos y
    personas."""

    def test_no_crecen(self):
        d = self.d
        planta = Ubicacion.objects.create(sede=d.sede, nombre='Planta 0')

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                aula = Ubicacion.objects.create(sede=d.sede, padre=planta, nombre=f'Aula {i}', estado='planificada',
                                                tipo=TipoUbicacion.objects.get(nombre='Aula'))
                for donde in (aula, planta):
                    Maquina.objects.create(nombre=f'pc-{donde.pk}-{i}', categoria=d.categorias['Sobremesa'],
                                           ubicacion=donde, cluster=d.cluster)
                    Periferico.objects.create(tipo=d.monitor.tipo, modelo=d.modelo_monitor,
                                              num_serie=f'S-{donde.pk}-{i}', ubicacion=donde)
                    Contacto.objects.create(nombre=f'Persona {donde.pk} {i}', login=f'persona.{donde.pk}.{i}',
                                            ubicacion=donde)
                CategoriaMaquina.objects.create(nombre=f'Categoría {i}', tipo='dispositivo')
                Maquina.objects.create(nombre=f'disp-{i}', categoria=CategoriaMaquina.objects.get(nombre=f'Categoría {i}'),
                                       sede=d.sede)
        self.no_crecen([d.sede.get_absolute_url(), planta.get_absolute_url()], crea)
