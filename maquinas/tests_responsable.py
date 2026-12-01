"""
El responsable y el departamento de una máquina:
- Responsable (una persona) y Departamento (un grupo de personas, por su ruta) en el formulario (sin las personas que
  ya no están), la ficha (con el departamento y la sede de la persona), la lista y los filtros (Sin responsable, Sede
  del usuario, y los ocultos responsable y departamento, que abren el «Relacionado» de la persona y del grupo);
- en la hoja «Máquinas», el responsable como en todas las columnas que nombran a una persona (Regla.contacto: hoy, el
  login o, sin login, el nombre; con importacion.referencias, también su código, su correo y su clave), también una
  de la hoja «Personas» del mismo libro, con «Usuario» como título de antes; el departamento, por su ruta o su nombre;
  la ubicación, por su ruta en su sede o «Sede · ruta»;
- la migración 0013, que pone de responsable la persona de la asignación de rol Usuario (la Principal; sin ella, la más
  antigua que no sea Inactiva), con las fotos de su historial, y deja las demás dichas en sus comentarios.
Ninguna prueba compara el texto del error de una persona que no existe (lo cambia otro paquete). Por la web, pocas
filas; todo inventado (example.org).
"""
import importlib.util
import unittest
from urllib.parse import urlencode

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from importacion.tests_cambios import Cambios
from nucleo.historial import eventos
from personas.models import Contacto, GrupoContactos
from ubicaciones.models import Sede, Ubicacion

from .formularios import MaquinaFormulario
from .models import Maquina
from .pruebas import DesdeLaMigracion

CON_REFERENCIAS = importlib.util.find_spec('importacion.referencias') is not None


class EnLaWeb(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.norte = Sede.objects.create(nombre='Oficina norte')
        cls.ana = Contacto.objects.create(nombre='Ana Ejemplo', login='ana.ejemplo', codigo='E-0042',
                                          correo='ana@example.org', sede=cls.norte)
        cls.se_fue = Contacto.objects.create(nombre='Persona Que Se Fue', login='se.fue', activo=False)
        cls.informatica = GrupoContactos.objects.create(nombre='Informática')
        cls.sistemas = GrupoContactos.objects.create(nombre='Sistemas', padre=cls.informatica)
        cls.ana.grupos.add(cls.sistemas)
        d.lucia.sede = d.sede
        d.lucia.save()
        d.esxi.responsable, d.esxi.departamento = cls.ana, cls.sistemas
        d.esxi.save()

    def test_el_formulario(self):
        formulario = MaquinaFormulario()
        # las personas que ya no están no se ofrecen para lo nuevo; los grupos, por su ruta
        self.assertIn(self.ana, formulario.fields['responsable'].queryset)
        self.assertNotIn(self.se_fue, formulario.fields['responsable'].queryset)
        self.assertIn('Informática / Sistemas', [str(g) for g in formulario.fields['departamento'].queryset])
        # «Añadir» desde la pestaña de una persona: con ella puesta
        r = self.abre(reverse('maquinas:maquina_nuevo') + f'?responsable={self.ana.pk}')
        self.assertEqual(str(r.context['form'].initial['responsable']), str(self.ana.pk))
        r = self.client.post(reverse('maquinas:maquina_editar', args=[self.d.vm.pk]), {
            'tipo': 'virtual', 'nombre': self.d.vm.nombre, 'estado': 'activa', 'categoria': self.d.vm.categoria_id,
            'host': self.d.esxi.pk, 'responsable': self.ana.pk, 'departamento': self.informatica.pk})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000] if r.status_code != 302 else '')
        self.d.vm.refresh_from_db()
        self.assertEqual((self.d.vm.responsable, self.d.vm.departamento), (self.ana, self.informatica))
        # el cambio de responsable queda en el historial
        self.assertIn('Responsable', {c[0] for c in eventos(self.d.vm)[0]['cambios']})

    def test_la_ficha(self):
        r = self.abre(self.d.esxi.get_absolute_url())
        self.assertEqual(r.context['grupos_del_responsable'], [self.sistemas])
        html = r.content.decode()
        for texto in ('ana.ejemplo', 'Ana Ejemplo', 'ana@example.org', 'trabaja en Oficina norte',
                      'Informática / Sistemas'):
            self.assertIn(texto, html)
        # sin responsable, la tarjeta lo dice
        self.assertContains(self.abre(self.d.vm.get_absolute_url()), 'sin responsable')
        # en «Datos» no se repiten
        campos = {c.get('campo') for c in r.context['campos']}
        self.assertFalse({'responsable', 'departamento'} & campos)

    def test_la_lista_y_sus_filtros(self):
        d = self.d

        def filtra(**filtros):
            r = self.abre(reverse('maquinas:maquina_lista') + '?' + urlencode(filtros))
            return set(r.context['filter'].qs)

        self.assertEqual(filtra(sin_responsable='true'), {d.vm})
        self.assertEqual(filtra(sin_responsable='false'), {d.pc, d.esxi})
        # la sede del usuario: dónde trabaja su responsable, no dónde está la máquina
        self.assertEqual(filtra(sede_responsable=self.norte.pk), {d.esxi})
        self.assertEqual(filtra(sede_responsable=d.sede.pk), {d.pc})
        self.assertEqual(filtra(responsable=self.ana.pk), {d.esxi})
        self.assertEqual(filtra(departamento=self.sistemas.pk), {d.esxi})
        # «Buscar», por el login, el código, el correo y el nombre del responsable
        for q in ('ana.ejemplo', 'E-0042', 'ana@example.org', 'Ana Ejem'):
            self.assertEqual(filtra(q=q), {d.esxi}, q)
        r = self.abre(reverse('maquinas:maquina_lista') + f'?responsable={self.ana.pk}')
        self.assertEqual(r.context['filter'].filters['sede_responsable'].label, 'Sede del usuario')
        self.assertIn('Responsable: ana.ejemplo · Ana Ejemplo', [c['texto'] for c in r.context['filter'].chips()])
        self.assertIn(f'responsable={self.ana.pk}', r.context['url_nuevo'])        # «Añadir», con ella
        # la columna, con su login y su nombre al pasar por encima
        self.assertContains(r, 'title="Ana Ejemplo">ana.ejemplo<')

    def test_el_relacionado_de_la_persona_y_del_grupo(self):
        for objeto, texto in ((self.ana, 'Máquinas (a su cargo)'), (self.sistemas, 'Máquinas (del departamento)')):
            relacionado = next(x for x in self.abre(objeto.get_absolute_url()).context['relacionados']
                               if x['texto'] == texto)
            campo = 'responsable' if isinstance(objeto, Contacto) else 'departamento'
            self.assertEqual((relacionado['n'], relacionado['url']),
                             (1, reverse('maquinas:maquina_lista') + f'?{campo}={objeto.pk}&estado=todas'))

    def test_sin_consultas_que_crezcan(self):
        url = reverse('maquinas:maquina_lista')
        self.abre(url)
        consultas = self._consultas(url)
        for n in range(5):
            Maquina.objects.create(nombre=f'PC-MAS-{n}', responsable=self.ana, departamento=self.sistemas)
        with self.assertNumQueries(consultas):
            self.abre(url)

    def _consultas(self, url):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as c:
            self.abre(url)
        return len(c.captured_queries)


class EnLaHoja(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.ana = Contacto.objects.create(nombre='Ana Ejemplo', login='ana.ejemplo', codigo='E-0042',
                                          correo='ana@example.org')
        cls.sin_login = Contacto.objects.create(nombre='Persona Sin Login', correo='sin.login@example.org')
        cls.informatica = GrupoContactos.objects.create(nombre='Informática')
        cls.sistemas = GrupoContactos.objects.create(nombre='Sistemas', padre=cls.informatica)

    def nueva(self, **columnas):
        """La fila de una máquina nueva con esas columnas, revisada."""
        _, analisis = self.sube({'Máquinas': [['Nombre *', *columnas], ['PC-HOJA', *columnas.values()]]}, cambios=False)
        fila, = self.filas(analisis)
        return fila

    def test_por_el_login_o_sin_login_por_el_nombre(self):
        for escrito, persona in (('ANA.EJEMPLO', self.ana), ('persona sin login', self.sin_login)):
            with self.subTest(escrito):
                fila = self.nueva(Responsable=escrito)
                self.assertEqual((fila.estado, fila.datos['objeto'].responsable), ('nueva', persona))

    def test_una_persona_que_no_existe_es_un_error_de_su_celda(self):
        fila = self.nueva(Responsable='nadie.inventado')
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(fila.errores and all(e.startswith('Responsable') for e in fila.errores), fila.errores)

    def test_usuario_es_el_titulo_de_antes(self):
        fila = self.nueva(Usuario='ana.ejemplo')
        self.assertEqual((fila.estado, fila.datos['objeto'].responsable), ('nueva', self.ana))

    @unittest.skipUnless(CON_REFERENCIAS, 'importacion.referencias (b-ref) aún no está')
    def test_por_su_codigo_su_correo_y_su_clave(self):
        # Lo que es el login de una persona y el correo de otra es la del login (su clave)
        otra = Contacto.objects.create(nombre='Otra Ejemplo', login='otra.ejemplo', correo='ana.ejemplo@example.org')
        Contacto.objects.create(nombre='Con Ese Login', login='ana.ejemplo@example.org')
        for escrito, persona in (('E-0042', self.ana), ('ana@example.org', self.ana),
                                 ('ana.ejemplo@example.org', Contacto.objects.get(login='ana.ejemplo@example.org')),
                                 ('otra.ejemplo · Otra Ejemplo', otra)):
            with self.subTest(escrito):
                fila = self.nueva(Responsable=escrito)
                self.assertEqual((fila.estado, fila.datos['objeto'].responsable), ('nueva', persona))

    def test_una_persona_de_la_hoja_personas_del_mismo_libro(self):
        importacion, analisis = self.sube({
            'Personas': [['Nombre *', 'Login'], ['Persona Nueva', 'persona.nueva']],
            'Máquinas': [['Nombre *', 'Responsable'], ['PC-DE-LA-NUEVA', 'persona.nueva']]}, cambios=False)
        fila, = self.filas(analisis, 'Máquinas')
        self.assertEqual(fila.estado, 'nueva', fila.errores)
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(nombre='PC-DE-LA-NUEVA').responsable.login, 'persona.nueva')

    def test_el_departamento_por_su_ruta_o_por_su_nombre(self):
        for escrito in ('Informática / Sistemas', 'sistemas'):
            with self.subTest(escrito):
                fila = self.nueva(Departamento=escrito)
                self.assertEqual((fila.estado, fila.datos['objeto'].departamento), ('nueva', self.sistemas))
        fila = self.nueva(Departamento='Inventado')
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(all(e.startswith('Departamento') for e in fila.errores), fila.errores)
        # uno de la hoja de los grupos del mismo libro
        importacion, analisis = self.sube({
            'Grupos de personas': [['Nombre *', 'Dentro de'], ['Aulas', 'Informática']],
            'Máquinas': [['Nombre *', 'Departamento'], ['PC-AULA-1', 'Informática / Aulas']]}, cambios=False)
        fila, = self.filas(analisis, 'Máquinas')
        self.assertEqual(fila.estado, 'nueva', fila.errores)
        self.importa(importacion)
        self.assertEqual(str(Maquina.objects.get(nombre='PC-AULA-1').departamento), 'Informática / Aulas')

    def test_cambiar_el_de_una_que_ya_esta(self):
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Responsable', 'Departamento'],
                                                        [self.d.pc.nombre, 'ana.ejemplo', 'Informática / Sistemas']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'cambia', fila.errores)
        self.assertEqual({c.campo for c in fila.cambios}, {'responsable', 'departamento'})
        self.importa(importacion)
        self.d.pc.refresh_from_db()
        self.assertEqual((self.d.pc.responsable, self.d.pc.departamento), (self.ana, self.sistemas))

    def test_la_ubicacion_por_su_ruta(self):
        sede = self.d.sede
        planta = Ubicacion.objects.create(sede=sede, nombre='Planta 1')
        despacho = Ubicacion.objects.create(sede=sede, nombre='Despacho', padre=planta)
        otra = Sede.objects.create(nombre='Oficina norte')
        Ubicacion.objects.create(sede=otra, nombre='Despacho', padre=Ubicacion.objects.create(sede=otra, nombre='Planta 1'))
        # dentro de la sede de la fila, y como «Sede · ruta» sin ella
        for columnas in ({'Sede': sede.nombre, 'Ubicación': 'Planta 1 / Despacho'},
                         {'Ubicación': f'{sede.nombre} · Planta 1 / Despacho'}):
            with self.subTest(columnas):
                fila = self.nueva(**columnas)
                self.assertEqual((fila.estado, fila.datos['objeto'].ubicacion), ('nueva', despacho), fila.errores)
        # sin sede, la ruta que está en dos sedes no se sabe cuál es
        fila = self.nueva(**{'Ubicación': 'Planta 1 / Despacho'})
        self.assertEqual(fila.estado, 'error')
        # se exporta por su ruta y vuelve como ya está
        self.d.pc.ubicacion = despacho
        self.d.pc.save()
        r = self.abre(reverse('maquinas:maquina_exportar') + f'?q={self.d.pc.nombre}&formato=xlsx')
        analisis = self.abre(self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('pc.xlsx', r.content), 'cambios': 'on'})['Location']).context['analisis']
        fila, = self.filas(analisis, 'Máquinas')
        self.assertEqual((fila.estado, fila.errores), ('existe', []))

    def test_exportar_y_volver(self):
        self.d.pc.responsable, self.d.pc.departamento = self.sin_login, self.sistemas
        self.d.pc.save()
        r = self.abre(reverse('maquinas:maquina_exportar') + '?estado=todas&formato=xlsx')
        analisis = self.abre(self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('todas.xlsx', r.content), 'cambios': 'on'})['Location']).context['analisis']
        filas = self.filas(analisis, 'Máquinas')
        self.assertEqual([(f.texto, f.estado, f.errores) for f in filas if f.estado != 'existe'], [])


class ResponsableDeLasAsignaciones(DesdeLaMigracion):
    """0013: desde maquinas 0012 y las iniciales de personas, con asignaciones como las creaba la web; hasta maquinas 0013, con
    las asignaciones aún puestas (las quita personas 0003: personas/tests_sin_asignaciones.py)."""
    ANTES = [('maquinas', '0012_sistema_operativo_del_catalogo'), ('personas', '0002_initial')]
    DESPUES = [('maquinas', '0013_responsable_y_departamento'), ('personas', '0002_initial')]

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Maq = antes.get_model('maquinas', 'Maquina')
        Persona = antes.get_model('personas', 'Contacto')
        Rol = antes.get_model('personas', 'RolContacto')
        Asig = antes.get_model('personas', 'Asignacion')
        usuario, minusculas = Rol.objects.create(nombre='Usuario'), Rol.objects.create(nombre=' usuario')
        admin = Rol.objects.create(nombre='Administrador')
        p = {n: Persona.objects.create(nombre=n.replace('.', ' ').title(), login=n)
             for n in ('ana.uno', 'bea.dos', 'carla.tres', 'dani.cuatro', 'eva.cinco')}
        p['sin login'] = Persona.objects.create(nombre='Persona Sin Login')
        m = {n: Maq.objects.create(nombre=n) for n in ('pc-dos-principales', 'pc-sin-principal', 'pc-solo-inactiva',
                                                         'pc-minusculas', 'srv-otro-rol', 'pc-sin-prioridad')}

        def asigna(maquina, persona, prioridad, rol=usuario):
            Asig.objects.create(maquina=m[maquina], contacto=p[persona], rol=rol, prioridad=prioridad)
        asigna('pc-dos-principales', 'ana.uno', 'principal')
        asigna('pc-dos-principales', 'bea.dos', 'principal')
        asigna('pc-sin-principal', 'sin login', 'inactiva')
        asigna('pc-sin-principal', 'carla.tres', 'terciaria')
        asigna('pc-sin-principal', 'dani.cuatro', 'secundaria')
        asigna('pc-solo-inactiva', 'eva.cinco', 'inactiva')
        asigna('pc-minusculas', 'bea.dos', 'principal', minusculas)
        asigna('srv-otro-rol', 'ana.uno', 'principal', admin)
        asigna('pc-sin-prioridad', 'carla.tres', '')
        # una foto más en el historial (la web la cambió después)
        cambiada = m['pc-dos-principales']
        cambiada.descripcion = 'Puesto de la entrada'
        cambiada.save()
        n_asignaciones = Asig.objects.count()

        # con los modelos de 0013 (los de hoy tienen ya los campos de las migraciones siguientes)
        despues, salida = self.migra(self.DESPUES)
        Maquina = despues.get_model('maquinas', 'Maquina')
        maquinas = {x.nombre: x for x in Maquina.objects.select_related('responsable')}
        responsable = {n: x.responsable.login if x.responsable else None for n, x in maquinas.items()}
        self.assertEqual(responsable, {'pc-dos-principales': 'ana.uno', 'pc-sin-principal': 'carla.tres',
                                       'pc-solo-inactiva': None, 'pc-minusculas': 'bea.dos', 'srv-otro-rol': None,
                                       'pc-sin-prioridad': 'carla.tres'})
        self.assertFalse(Maquina.objects.exclude(departamento=None).exists())
        # las demás con el rol Usuario, en sus comentarios (sin «(migración)»: son datos, no un aviso)
        self.assertEqual(maquinas['pc-dos-principales'].comentarios, 'Otras personas con el rol Usuario: bea.dos '
                                                                     '(Principal).')
        self.assertEqual(maquinas['pc-sin-principal'].comentarios, 'Otras personas con el rol Usuario: Persona Sin '
                                                                   'Login (Inactiva), dani.cuatro (Secundaria).')
        self.assertEqual(maquinas['pc-solo-inactiva'].comentarios, 'Otras personas con el rol Usuario: eva.cinco '
                                                                   '(Inactiva).')
        self.assertEqual((maquinas['pc-minusculas'].comentarios, maquinas['srv-otro-rol'].comentarios), ('', ''))
        self.assertIn('4 con responsable; 1 sin él por tener solo asignaciones Inactivas; 3 con otras personas',
                      salida.getvalue())
        # el historial: todas las fotos con su responsable (ningún cambio que nadie hizo) y la nota de «Migración»
        fotos = list(despues.get_model('maquinas', 'MaquinaEvent').objects.filter(pgh_obj_id=cambiada.pk)
                     .order_by('pgh_id').values_list('responsable__login', flat=True))
        self.assertEqual(fotos, ['ana.uno'] * 3)
        # las asignaciones, las personas y las máquinas siguen todas
        self.assertEqual((Asig.objects.count(), despues.get_model('personas', 'Contacto').objects.count(),
                          Maquina.objects.count()), (n_asignaciones, 6, 6))

        # hacia atrás y otra vez: lo mismo, sin repetir las notas
        self.migra(self.ANTES)
        self.migra(self.DESPUES)
        self.assertEqual({x.nombre: x.responsable.login if x.responsable else None
                          for x in Maquina.objects.select_related('responsable')}, responsable)
        self.assertEqual({x.nombre: x.comentarios for x in Maquina.objects.all()},
                         {n: x.comentarios for n, x in maquinas.items()})
        self.migra()
        # el historial, con los modelos de hoy (las migraciones siguientes no tocan estas máquinas): la nota, de la
        # mano de «Migración», una sola vez
        from maquinas.models import Maquina as MaquinaDeHoy
        historial = eventos(MaquinaDeHoy.objects.get(nombre='pc-dos-principales'))
        self.assertEqual((historial[0]['quien'], [c[0] for c in historial[0]['cambios']]),
                         ('Migración', ['Comentarios']))
        self.assertEqual(len(eventos(MaquinaDeHoy.objects.get(nombre='pc-sin-prioridad'))), 1)      # solo el alta
