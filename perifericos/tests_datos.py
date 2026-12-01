"""
Pruebas de quién tiene cada periférico y de sus fechas:

- la migración que pasa el usuario a responsable, también en el historial, y saca de su historial la fecha de baja
  de los que ya están retirados (la del primer cambio de su última racha en Retirado; sin historial, vacía);
- la fecha de baja al retirarlo, al sacarlo de Retirado y al darlo de alta ya retirado (como con las personas);
- los retirados no se ofrecen para lo nuevo (Periferico.RETIRADOS), pero la lista de periféricos los sigue enseñando;
- lo que se borra: el proveedor no (PROTECT); el grupo y la máquina, sí (SET_NULL), con lo de antes en el historial;
- la hoja «Periféricos»: el responsable (también con la cabecera «Usuario» de antes), el departamento, la máquina a la
  que está conectado, el proveedor que se crea, las fechas, «Altas y cambios» de cada columna y lo que crea una hoja
  anterior del mismo fichero;
- la pestaña y el «Relacionado» de la persona, del grupo, de la máquina y del proveedor, los filtros con el nombre de
  cada campo y los enlaces de antes (?usuario=), la búsqueda y la comprobación de los proveedores que no usa nada.
Las máquinas se crean con el ORM (ninguna hoja de máquinas). Todo con datos inventados.
"""
import contextlib
import importlib.util
import unittest
from datetime import date, datetime, timezone as tz
from unittest import mock

from django import forms
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from importacion.automaticas import valores_de_lista
from importacion.tests_cambios import Cambios
from maquinas.models import Maquina
from nucleo.comprobaciones import proveedores_sin_uso
from nucleo.ficha import relacionados, url_de
from nucleo.formularios import FormularioBase
from nucleo.models import Proveedor
from nucleo.pruebas import PruebaWeb
from personas.models import Contacto, GrupoContactos

from .filtros import PerifericoFiltro
from .formularios import PerifericoFormulario
from .models import Periferico, PerifericoEvent, TipoPeriferico

HAY_REFERENCIAS = importlib.util.find_spec('importacion.referencias') is not None


def con_una_maquina_retirada():
    """(contexto, estado) para tener una máquina retirada: con b-maq, el estado Retirada; antes, Averiada haciendo de
    retirada (Maquina.RETIRADOS puesto solo en la prueba)."""
    if hasattr(Maquina, 'RETIRADOS'):
        return contextlib.nullcontext(), 'retirada'
    return mock.patch.object(Maquina, 'RETIRADOS', Q(estado='averiada'), create=True), 'averiada'


class LaMigracion(TransactionTestCase):
    """perifericos 0006 sobre periféricos con su historial: hacia delante, hacia atrás y otra vez hacia delante."""
    serialized_rollback = True      # empieza con lo que crean las migraciones (los cuatro tipos...)

    ANTES = [('perifericos', '0005_tipo_del_catalogo')]

    def test_el_usuario_pasa_a_responsable_y_la_fecha_de_baja_sale_del_historial(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.ANTES)
        viejas = ejecutor.loader.project_state(self.ANTES).apps
        PerifericoAntes = viejas.get_model('perifericos', 'Periferico')
        EventoAntes = viejas.get_model('perifericos', 'PerifericoEvent')
        monitor = viejas.get_model('perifericos', 'TipoPeriferico').objects.get(nombre='Monitor')
        ana = Contacto.objects.create(nombre='Ana Migración', login='ana.migracion')    # su tabla no cambia

        def cambia(p, cuando, **datos):
            """Un cambio de p (o su alta, sin datos), con su fila del historial en ese momento."""
            for campo, valor in datos.items():
                setattr(p, campo, valor)
            p.save()
            ultima = EventoAntes.objects.filter(pgh_obj_id=p.pk).order_by('-pgh_id').values_list('pgh_id', flat=True)[0]
            EventoAntes.objects.filter(pgh_id=ultima).update(pgh_created_at=cuando)

        enero = datetime(2026, 1, 10, 9, tzinfo=tz.utc)
        en_uso = PerifericoAntes(tipo=monitor, num_inventario='MIG-1', usuario_id=ana.pk)
        cambia(en_uso, enero)
        una_vez = PerifericoAntes(tipo=monitor, num_inventario='MIG-2', usuario_id=ana.pk)
        cambia(una_vez, enero)
        cambia(una_vez, datetime(2026, 3, 2, 10, tzinfo=tz.utc), estado='retirado')
        # retirado, sacado de Retirado y retirado otra vez (de noche: en la hora de aquí puede ser el día siguiente),
        # y otro cambio después, sin salir de Retirado
        dos_veces = PerifericoAntes(tipo=monitor, num_inventario='MIG-3', usuario_id=ana.pk)
        cambia(dos_veces, enero)
        cambia(dos_veces, datetime(2026, 4, 1, 10, tzinfo=tz.utc), estado='retirado')
        cambia(dos_veces, datetime(2026, 5, 1, 10, tzinfo=tz.utc), estado='en_uso')
        de_noche = datetime(2026, 11, 3, 23, 30, tzinfo=tz.utc)
        cambia(dos_veces, de_noche, estado='retirado')
        cambia(dos_veces, datetime(2026, 11, 10, 10, tzinfo=tz.utc), comentarios='En el almacén de bajas')
        sin_historial = PerifericoAntes.objects.create(tipo=monitor, num_inventario='MIG-4', estado='retirado')
        EventoAntes.objects.filter(pgh_obj_id=sin_historial.pk).delete()
        eventos = EventoAntes.objects.count()

        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        nuevos = {p.num_inventario: p for p in Periferico.objects.filter(num_inventario__startswith='MIG-')}
        self.assertEqual({k: p.fecha_baja for k, p in nuevos.items()},
                         {'MIG-1': None, 'MIG-2': date(2026, 3, 2), 'MIG-3': timezone.localtime(de_noche).date(),
                          'MIG-4': None})
        self.assertEqual({k: p.responsable_id for k, p in nuevos.items()},
                         {'MIG-1': ana.pk, 'MIG-2': ana.pk, 'MIG-3': ana.pk, 'MIG-4': None})
        # el historial: ninguna fila de más, cada una con su persona y, en Retirado, la fecha de su racha
        self.assertEqual(PerifericoEvent.objects.count(), eventos)
        self.assertEqual(set(PerifericoEvent.objects.filter(pgh_obj_id__in=[en_uso.pk, una_vez.pk, dos_veces.pk])
                             .values_list('responsable_id', flat=True)), {ana.pk})
        self.assertEqual(list(PerifericoEvent.objects.filter(pgh_obj_id=dos_veces.pk).order_by('pgh_created_at')
                              .values_list('estado', 'fecha_baja')),
                         [('en_uso', None), ('retirado', date(2026, 4, 1)), ('en_uso', None),
                          ('retirado', timezone.localtime(de_noche).date()),
                          ('retirado', timezone.localtime(de_noche).date())])
        # lo de después de la migración sigue la regla (sale de Retirado: se vacía, y el historial guarda la de antes)
        p = nuevos['MIG-2']
        p.estado = 'en_uso'
        p.save()
        self.assertEqual(list(p.events.order_by('pgh_id').values_list('fecha_baja', flat=True))[-2:],
                         [date(2026, 3, 2), None])

        # hacia atrás vuelve el usuario, también en el historial
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.ANTES)
        viejas = ejecutor.loader.project_state(self.ANTES).apps
        self.assertEqual(viejas.get_model('perifericos', 'Periferico').objects.get(num_inventario='MIG-3').usuario_id,
                         ana.pk)
        self.assertEqual(set(viejas.get_model('perifericos', 'PerifericoEvent').objects
                             .filter(pgh_obj_id=dos_veces.pk).values_list('usuario_id', flat=True)), {ana.pk})
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        self.assertEqual(Periferico.objects.get(num_inventario='MIG-3').fecha_baja, timezone.localtime(de_noche).date())


class FechaDeBaja(PruebaWeb):
    def test_al_retirarlo_al_sacarlo_y_al_darlo_de_alta_ya_retirado(self):
        hoy = timezone.localdate()
        p = Periferico.objects.get(pk=self.d.camara.pk)
        p.estado = 'retirado'
        p.save()
        self.assertEqual(Periferico.objects.get(pk=p.pk).fecha_baja, hoy)
        # al sacarlo de Retirado se vacía (el historial guarda la de antes)
        p.estado = 'almacen'
        p.save()
        self.assertIsNone(Periferico.objects.get(pk=p.pk).fecha_baja)
        self.assertEqual(list(p.events.order_by('pgh_id').values_list('estado', 'fecha_baja'))[-2:],
                         [('retirado', hoy), ('almacen', None)])
        # la que se escribe al retirarlo se queda; y también con update_fields
        p.estado, p.fecha_baja = 'retirado', date(2026, 1, 31)
        p.save(update_fields=['estado', 'fecha_baja'])
        self.assertEqual(Periferico.objects.get(pk=p.pk).fecha_baja, date(2026, 1, 31))
        p.estado = 'en_uso'
        p.save(update_fields=['estado'])
        self.assertIsNone(Periferico.objects.get(pk=p.pk).fecha_baja)
        # otro cambio, sin tocar el estado, no la toca
        Periferico.objects.filter(pk=p.pk).update(estado='retirado', fecha_baja=date(2025, 5, 5))
        p = Periferico.objects.get(pk=p.pk)
        p.comentarios = 'Sin cable'
        p.save()
        self.assertEqual(Periferico.objects.get(pk=p.pk).fecha_baja, date(2025, 5, 5))
        # lo que se da de alta ya retirado entra como viene: no se inventa una fecha
        sin = Periferico.objects.create(tipo=self.d.tipo_camara, num_serie='CAM-BAJA-1', estado='retirado')
        con = Periferico.objects.create(tipo=self.d.tipo_camara, num_serie='CAM-BAJA-2', estado='retirado',
                                        fecha_baja=date(2024, 12, 1))
        self.assertEqual((Periferico.objects.get(pk=sin.pk).fecha_baja, Periferico.objects.get(pk=con.pk).fecha_baja),
                         (None, date(2024, 12, 1)))

    def test_en_la_web(self):
        datos = {'tipo': self.d.tipo_camara.pk, 'num_serie': 'CAM-0077', 'estado': 'retirado',
                 'ubicacion': self.d.cpd.pk, 'fecha_baja': ''}
        r = self.client.post(url_de(Periferico, 'editar', self.d.camara.pk), datos)
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        self.assertEqual(Periferico.objects.get(pk=self.d.camara.pk).fecha_baja, timezone.localdate())


class ConUnPeriferico(FormularioBase):
    """Un formulario cualquiera con un desplegable de periféricos (como el de un préstamo)."""
    periferico = forms.ModelChoiceField(Periferico.objects.all(), required=False)

    class Meta:
        model = TipoPeriferico
        fields = ['nombre']


class Retirados(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.retirado = Periferico.objects.create(tipo=cls.d.tipo_monitor, num_inventario='MON-RET-1',
                                                 estado='retirado')

    def test_no_se_ofrecen_para_lo_nuevo(self):
        self.assertEqual(Periferico.RETIRADO_COMO, 'está retirado')
        opciones = list(ConUnPeriferico().fields['periferico'].queryset)
        self.assertIn(self.d.monitor, opciones)
        self.assertNotIn(self.retirado, opciones)
        formulario = ConUnPeriferico(data={'nombre': 'Base de prueba', 'periferico': self.retirado.pk})
        self.assertFalse(formulario.is_valid())
        self.assertEqual(formulario.errors['periferico'], ['Esa opción no se puede elegir: está retirado o no existe.'])
        # ni en la lista de las plantillas que apuntan a un periférico
        lista = valores_de_lista('objetos:perifericos.Periferico')
        self.assertIn(self.d.monitor.en_celda(), lista)
        self.assertNotIn(self.retirado.en_celda(), lista)

    def test_la_lista_de_perifericos_los_sigue_ensenando(self):
        r = self.abre(reverse('perifericos:periferico_lista'))
        self.assertIn(self.retirado, r.context['filter'].qs)
        r = self.abre(reverse('perifericos:periferico_lista') + '?estado=retirado')
        self.assertEqual(list(r.context['filter'].qs), [self.retirado])

    def test_conectado_a_sin_las_maquinas_retiradas(self):
        parche, estado = con_una_maquina_retirada()
        retirada = Maquina.objects.create(nombre='PC-RETIRADO-1', estado=estado)
        with parche:
            opciones = list(PerifericoFormulario().fields['conectado_a'].queryset)
            self.assertIn(self.d.pc, opciones)
            self.assertNotIn(retirada, opciones)
            # lo que ya está conectado a ella la sigue teniendo, con un aviso
            p = Periferico.objects.create(tipo=self.d.tipo_monitor, num_inventario='MON-RET-2', conectado_a=retirada)
            formulario = PerifericoFormulario(instance=p)
            self.assertIn(retirada, formulario.fields['conectado_a'].queryset)
            self.assertIn('para lo nuevo ya no se ofrece', formulario.fields['conectado_a'].help_text)


class LoQueSeBorra(PruebaWeb):
    def test_el_proveedor_no_mientras_lo_tenga_un_periferico(self):
        solo = Proveedor.objects.create(nombre='Proveedor de cámaras')
        Periferico.objects.filter(pk=self.d.camara.pk).update(proveedor=solo)
        with self.assertRaises(ProtectedError):
            Proveedor.objects.get(pk=solo.pk).delete()
        r = self.client.post(url_de(Proveedor, 'borrar', solo.pk), follow=True)
        self.assertContains(r, 'No se puede borrar')
        self.assertTrue(Proveedor.objects.filter(pk=solo.pk).exists())

    def test_el_grupo_y_la_maquina_si_y_el_historial_guarda_lo_de_antes(self):
        grupo = GrupoContactos.objects.create(nombre='Aula de formación')
        carro = Maquina.objects.create(nombre='CARRO-PORTATILES-1')
        p = Periferico.objects.get(pk=self.d.monitor.pk)
        p.departamento, p.conectado_a = grupo, carro
        p.save()
        pk_grupo, pk_carro = grupo.pk, carro.pk
        grupo.delete()
        carro.delete()
        p = Periferico.objects.get(pk=p.pk)
        self.assertEqual((p.departamento, p.conectado_a, p.responsable), (None, None, self.d.lucia))
        eventos = p.events.order_by('pgh_id')
        self.assertTrue(eventos.filter(departamento_id=pk_grupo, conectado_a_id=pk_carro).exists())
        self.assertEqual((eventos.last().departamento_id, eventos.last().conectado_a_id), (None, None))


class ConLaHoja(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.aula = GrupoContactos.objects.create(nombre='Aula 3', padre=cls.d.grupo)
        cls.sin_login = Contacto.objects.create(nombre='Persona Sin Login')

    def estados(self, filas):
        return [f.estado for f in filas]

    def de_la_celda(self, fila, titulo):
        """Los errores de la fila que son de esa columna (sin comparar su texto, que puede cambiar)."""
        return [e for e in fila.errores if e.startswith(f'{titulo}:')]


class ElResponsable(ConLaHoja):
    def test_por_su_login_o_su_nombre_tambien_con_la_cabecera_de_antes(self):
        hojas = {
            'Periféricos': [['Tipo *', 'Nº de serie', 'Usuario'],          # la cabecera de antes
                            ['Cámara', 'CAM-R-1', 'LUCIA.PRUEBAS'], ['Cámara', 'CAM-R-2', 'Persona Sin Login'],
                            ['Cámara', 'CAM-R-4', ''], ['Cámara', 'CAM-R-3', 'nadie.nunca']],
            'Cámaras': [['Nº de serie', 'Responsable'], ['CAM-R-5', 'inigo.ejemplo']],
        }
        _, analisis = self.sube(hojas, cambios=False)
        login, nombre, vacio, nadie = self.filas(analisis, 'Periféricos')
        self.assertEqual(self.estados([login, nombre, vacio, nadie]), ['nueva', 'nueva', 'nueva', 'error'])
        self.assertTrue(self.de_la_celda(nadie, 'Responsable'), nadie.errores)
        self.assertEqual(self.estados(self.filas(analisis, 'Cámaras')), ['nueva'])
        # el libro de varias hojas es todo o nada: sin la fila mala
        hojas['Periféricos'].pop()
        importacion, _ = self.sube(hojas, cambios=False)
        self.importa(importacion)
        self.assertEqual({p.num_serie: p.responsable for p in Periferico.objects.filter(num_serie__startswith='CAM-R-')},
                         {'CAM-R-1': self.d.lucia, 'CAM-R-2': self.sin_login, 'CAM-R-4': None,
                          'CAM-R-5': self.d.inigo})

    @unittest.skipUnless(HAY_REFERENCIAS, 'la búsqueda de personas por su código, su correo y su clave es de b-ref')
    def test_por_su_codigo_su_correo_o_su_clave(self):
        codigo = Contacto.objects.create(nombre='Carmen Código', codigo='E-0042')
        correo = Contacto.objects.create(nombre='Darío Correo', correo='dario.correo@example.org')
        importacion, analisis = self.sube({'Periféricos': [
            ['Tipo *', 'Nº de serie', 'Responsable'], ['Cámara', 'CAM-C-1', 'E-0042'],
            ['Cámara', 'CAM-C-2', 'dario.correo@example.org'], ['Cámara', 'CAM-C-3', 'lucia.pruebas · Lucía Pruebas']]},
            cambios=False)
        self.assertEqual(self.estados(self.filas(analisis)), ['nueva'] * 3, [f.errores for f in self.filas(analisis)])
        self.importa(importacion)
        self.assertEqual({p.num_serie: p.responsable for p in Periferico.objects.filter(num_serie__startswith='CAM-C-')},
                         {'CAM-C-1': codigo, 'CAM-C-2': correo, 'CAM-C-3': self.d.lucia})


class ElDepartamentoLaMaquinaYElProveedor(ConLaHoja):
    def test_el_departamento_por_su_ruta_o_su_nombre(self):
        GrupoContactos.objects.create(nombre='Formación')
        GrupoContactos.objects.create(nombre='Formacion')      # solo cambia en tildes (lo deja la base)
        importacion, analisis = self.sube({'Periféricos': [
            ['Tipo *', 'Nº de serie', 'Departamento'], ['Micrófono', 'MIC-D-1', 'Unidad de Pruebas / Aula 3'],
            ['Micrófono', 'MIC-D-2', 'aula 3'], ['Micrófono', 'MIC-D-3', 'formacíon'],
            ['Micrófono', 'MIC-D-4', 'Departamento que no existe']]}, cambios=False)
        ruta, nombre, ambiguo, no_existe = self.filas(analisis)
        self.assertEqual(self.estados([ruta, nombre, ambiguo, no_existe]), ['nueva', 'nueva', 'error', 'error'])
        self.assertIn('escribe cuál con su ruta', ambiguo.errores[0])
        self.assertTrue(no_existe.errores[0].startswith('Departamento: '))
        self.assertTrue(no_existe.errores[0].endswith('(Personas → Grupos de personas)'))
        self.importa(importacion)
        self.assertEqual({p.num_serie: p.departamento for p in Periferico.objects.filter(num_serie__startswith='MIC-D-')},
                         {'MIC-D-1': self.aula, 'MIC-D-2': self.aula})

    def test_conectado_a_por_el_nombre_de_la_maquina(self):
        parche, estado = con_una_maquina_retirada()
        # dos retiradas con el mismo nombre en otras mayúsculas (entre las que no están retiradas, el nombre no se
        # repite: b-maq)
        Maquina.objects.create(nombre='CARRO-01', estado=estado)
        Maquina.objects.create(nombre='carro-01', estado=estado)
        retirada = Maquina.objects.create(nombre='PC-RETIRADO-2', estado=estado)
        with parche:
            importacion, analisis = self.sube({'Periféricos': [
                ['Tipo *', 'Nº de serie', 'Conectado a'], ['Monitor', 'MON-C-1', 'oficinapc042'],
                ['Monitor', 'MON-C-2', 'CARRO-01'], ['Monitor', 'MON-C-3', 'NO-EXISTE-01'],
                ['Monitor', 'MON-C-4', 'PC-RETIRADO-2']]}, cambios=False)
            pc, varias, no_existe, en_la_retirada = self.filas(analisis)
            self.assertEqual(self.estados([pc, varias, no_existe]), ['nueva', 'error', 'error'])
            self.assertTrue(self.de_la_celda(varias, 'Conectado a'), varias.errores)
            self.assertTrue(self.de_la_celda(no_existe, 'Conectado a'), no_existe.errores)
            # la única que se llama así, aunque esté retirada, se encuentra
            self.assertEqual(en_la_retirada.errores, [])
            self.importa(importacion)
        self.assertEqual({p.num_serie: p.conectado_a for p in Periferico.objects.filter(num_serie__startswith='MON-C-')},
                         {'MON-C-1': self.d.pc, 'MON-C-4': retirada})

    def test_el_proveedor_que_no_existe_se_crea_con_permiso(self):
        hojas = {'Periféricos': [['Tipo *', 'Nº de serie', 'Proveedor'], ['Otro', 'OTR-P-1', 'Pantallas Nuevas S.L.'],
                                 ['Otro', 'OTR-P-2', 'soporte ejemplo s.l.']]}
        self.client.force_login(self.usuario_con_grupo('Uso diario'))       # crea periféricos, no proveedores
        _, analisis = self.sube(hojas, cambios=False)
        nuevo, existe = self.filas(analisis)
        self.assertEqual((nuevo.estado, existe.estado), ('error', 'nueva'))
        self.assertIn('No tienes permiso para crear el proveedor «Pantallas Nuevas S.L.».', nuevo.errores)
        self.client.force_login(self.admin)
        importacion, analisis = self.sube(hojas, cambios=False)
        nuevo, existe = self.filas(analisis)
        self.assertEqual((nuevo.estado, existe.estado), ('nueva', 'nueva'))
        self.assertIn('Se creará el proveedor «Pantallas Nuevas S.L.».', nuevo.avisos)
        self.importa(importacion)
        self.assertEqual(Periferico.objects.get(num_serie='OTR-P-1').proveedor.nombre, 'Pantallas Nuevas S.L.')
        self.assertEqual(Periferico.objects.get(num_serie='OTR-P-2').proveedor, self.d.proveedor)

    def test_las_fechas(self):
        importacion, analisis = self.sube({'Periféricos': [
            ['Tipo *', 'Nº de serie', 'Estado', 'Fecha de baja', 'Última verificación'],
            ['Otro', 'OTR-F-1', 'Retirado', '02/03/2026', datetime(2026, 6, 15)],
            ['Otro', 'OTR-F-2', 'Retirado', '', ''],                   # ya retirado al darlo de alta: como viene
            ['Otro', 'OTR-F-3', '', '', 'el martes']]}, cambios=False)
        fechas, vacias, mala = self.filas(analisis)
        self.assertEqual(self.estados([fechas, vacias, mala]), ['nueva', 'nueva', 'error'])
        self.assertTrue(self.de_la_celda(mala, 'Última verificación'), mala.errores)
        self.importa(importacion)
        p = Periferico.objects.get(num_serie='OTR-F-1')
        self.assertEqual((p.estado, p.fecha_baja, p.ultima_verificacion), ('retirado', date(2026, 3, 2), date(2026, 6, 15)))
        self.assertIsNone(Periferico.objects.get(num_serie='OTR-F-2').fecha_baja)


class AltasYCambios(ConLaHoja):
    CABECERA = ['Tipo *', 'Nº de inventario', 'Estado', 'Fecha de baja', 'Responsable', 'Departamento', 'Conectado a',
                'Proveedor', 'Última verificación']

    def test_cada_columna(self):
        importacion, analisis = self.sube({'Periféricos': [
            self.CABECERA,
            ['Monitor', 'MON-0001', 'Retirado', '', 'inigo.ejemplo', 'Unidad de Pruebas / Aula 3', 'OFICINAPC042',
             'Soporte Ejemplo S.L.', '15/06/2026']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.existente), ('cambia', self.d.monitor))
        self.assertCountEqual(self.cambios(fila), [
            'Estado: En uso → Retirado', 'Responsable: lucia.pruebas · Lucía Pruebas → inigo.ejemplo · Íñigo Ejemplo',
            'Departamento: (vacío) → Unidad de Pruebas / Aula 3', 'Conectado a: (vacío) → OFICINAPC042',
            'Proveedor: (vacío) → Soporte Ejemplo S.L.', 'Última verificación: (vacío) → 15/06/2026'])
        self.importa(importacion)
        p = Periferico.objects.get(pk=self.d.monitor.pk)
        self.assertEqual((p.estado, p.responsable, p.departamento, p.conectado_a, p.proveedor, p.ultima_verificacion),
                         ('retirado', self.d.inigo, self.aula, self.d.pc, self.d.proveedor, date(2026, 6, 15)))
        self.assertEqual(p.fecha_baja, timezone.localdate())        # al retirarlo, la de hoy (como en la web)

        # «(borrar)» en cada una, y al sacarlo de Retirado se vacía la fecha de baja
        importacion, analisis = self.sube({'Periféricos': [
            self.CABECERA, ['', 'MON-0001', 'En uso', '', *['(borrar)'] * 5]]})
        fila, = self.filas(analisis)
        self.assertCountEqual(self.cambios(fila), [
            'Estado: Retirado → En uso', 'Responsable: inigo.ejemplo · Íñigo Ejemplo → (vacío)',
            'Departamento: Unidad de Pruebas / Aula 3 → (vacío)', 'Conectado a: OFICINAPC042 → (vacío)',
            'Proveedor: Soporte Ejemplo S.L. → (vacío)', 'Última verificación: 15/06/2026 → (vacío)'])
        self.importa(importacion)
        p = Periferico.objects.get(pk=self.d.monitor.pk)
        self.assertEqual((p.estado, p.responsable, p.departamento, p.conectado_a, p.proveedor, p.ultima_verificacion,
                          p.fecha_baja), ('en_uso', None, None, None, None, None, None))

    def test_la_fecha_de_baja_y_un_proveedor_que_se_crea(self):
        importacion, analisis = self.sube({'Periféricos': [
            ['Tipo *', 'Nº de serie', 'Fecha de baja', 'Proveedor'], ['', 'CAM-0077', '01/02/2026', 'Cámaras Nuevas S.L.']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['Fecha de baja: (vacío) → 01/02/2026',
                                              'Proveedor: (vacío) → Cámaras Nuevas S.L. (se crea al importar)'])
        self.importa(importacion)
        p = Periferico.objects.get(pk=self.d.camara.pk)
        self.assertEqual((p.fecha_baja, p.proveedor.nombre), (date(2026, 2, 1), 'Cámaras Nuevas S.L.'))


class LoQueCreaUnaHojaAnterior(ConLaHoja):
    def test_la_persona_el_grupo_y_el_proveedor(self):
        importacion, analisis = self.sube({
            'Proveedores': [['Nombre *'], ['Monitores del Sur S.L.']],
            'Grupos de personas': [['Nombre *', 'Dentro de'], ['Préstamos', 'Unidad de Pruebas']],
            'Personas': [['Nombre *', 'Login'], ['Rosa Nueva', 'rosa.nueva']],
            'Periféricos': [['Tipo *', 'Nº de serie', 'Responsable', 'Departamento', 'Proveedor'],
                            ['Micrófono', 'MIC-L-1', 'ROSA.NUEVA', 'Unidad de Pruebas / Préstamos',
                             'monitores del sur s.l.'],
                            ['', 'CAM-0077', 'rosa.nueva', 'préstamos', '']],
        })
        nueva, ya = self.filas(analisis, 'Periféricos')
        self.assertEqual((nueva.estado, ya.estado), ('nueva', 'cambia'), [nueva.errores, ya.errores])
        self.assertEqual(nueva.avisos, [])                  # el proveedor lo crea su hoja: sin aviso
        # el libro entero: lo de antes de las máquinas ya se ha guardado al revisar su hoja
        self.assertEqual(self.cambios(ya), ['Responsable: (vacío) → rosa.nueva · Rosa Nueva',
                                            'Departamento: (vacío) → Unidad de Pruebas / Préstamos'])
        self.importa(importacion)
        rosa, prestamos = Contacto.objects.get(login='rosa.nueva'), GrupoContactos.objects.get(nombre='Préstamos')
        p = Periferico.objects.get(num_serie='MIC-L-1')
        self.assertEqual((p.responsable, p.departamento, p.proveedor.nombre),
                         (rosa, prestamos, 'Monitores del Sur S.L.'))
        self.assertEqual(Proveedor.objects.filter(nombre__iexact='monitores del sur s.l.').count(), 1)
        camara = Periferico.objects.get(pk=self.d.camara.pk)
        self.assertEqual((camara.responsable, camara.departamento), (rosa, prestamos))


class DondeSeVe(PruebaWeb):
    def test_la_pestana_y_el_boton_de_la_persona(self):
        lucia = self.d.lucia
        pestana = next(p for p in lucia.pestanas_extra() if p[0] == 'perifericos')
        self.assertEqual(pestana[2:], (reverse('perifericos:periferico_lista') + f'?responsable={lucia.pk}', 1))
        self.assertEqual(list(self.abre(pestana[2]).context['filter'].qs), [self.d.monitor])
        self.assertContains(self.abre(lucia.get_absolute_url()),
                            f'{reverse("perifericos:periferico_nuevo")}?responsable={lucia.pk}')
        r = self.abre(reverse('perifericos:periferico_nuevo') + f'?responsable={lucia.pk}')
        self.assertEqual(r.context['form'].initial['responsable'], str(lucia.pk))

    def test_relacionado_y_los_filtros_de_cada_campo(self):
        grupo = GrupoContactos.objects.create(nombre='Sala de juntas')
        p = Periferico.objects.get(pk=self.d.monitor.pk)
        p.departamento, p.conectado_a, p.proveedor = grupo, self.d.pc, self.d.proveedor
        p.save()
        lista = reverse('perifericos:periferico_lista')
        for obj, campo, texto in ((self.d.lucia, 'responsable', 'Periféricos (a su cargo)'),
                                  (grupo, 'departamento', 'Periféricos (del departamento)'),
                                  (self.d.pc, 'conectado_a', 'Periféricos (conectados a ella)'),
                                  (self.d.proveedor, 'proveedor', 'Periféricos')):
            with self.subTest(campo=campo):
                suyo = next(r for r in relacionados(obj, self.admin) if r['url'] and r['url'].startswith(lista))
                self.assertEqual((suyo['texto'], suyo['n'], suyo['url']), (texto, 1, f'{lista}?{campo}={obj.pk}'))
                self.assertEqual(list(self.abre(suyo['url']).context['filter'].qs), [self.d.monitor])
                self.assertIn(campo, PerifericoFiltro.INICIALES)        # y el botón «Añadir» lo lleva ya puesto
        self.assertEqual(set(self.abre(lista + '?sin_responsable=true').context['filter'].qs), {self.d.camara})
        self.assertEqual(set(self.abre(lista + '?q=lucia.pruebas').context['filter'].qs), {self.d.monitor})

    def test_los_enlaces_de_antes_con_el_usuario(self):
        lista = reverse('perifericos:periferico_lista')
        r = self.client.get(lista + f'?tipo={self.d.tipo_monitor.pk}&usuario={self.d.lucia.pk}')
        self.assertRedirects(r, f'{lista}?tipo={self.d.tipo_monitor.pk}&responsable={self.d.lucia.pk}',
                             fetch_redirect_response=False)
        r = self.client.get(lista + '?sin_usuario=true')
        self.assertRedirects(r, f'{lista}?sin_responsable=true', fetch_redirect_response=False)

    def test_la_busqueda_dice_su_responsable(self):
        r = self.abre(reverse('buscar') + '?q=MON-0001')
        self.assertContains(r, 'Lucía Pruebas')
        self.assertContains(self.abre(reverse('buscar') + '?q=CAM-0077'), 'Sin responsable')

    def test_un_proveedor_que_solo_usa_un_periferico_se_usa(self):
        solo = Proveedor.objects.create(nombre='Solo de un periférico')
        self.assertIn(solo, [p for p, _ in proveedores_sin_uso()])
        Periferico.objects.filter(pk=self.d.camara.pk).update(proveedor=solo)
        self.assertNotIn(solo, [p for p, _ in proveedores_sin_uso()])

    def test_las_columnas_nuevas_al_exportar(self):
        Periferico.objects.filter(pk=self.d.monitor.pk).update(
            departamento=self.d.grupo, conectado_a=self.d.pc, proveedor=self.d.proveedor,
            ultima_verificacion=date(2026, 6, 15))
        r = self.abre(reverse('perifericos:periferico_exportar') + '?formato=csv')
        lineas = r.content.decode('utf-8-sig').splitlines()
        cabecera = lineas[0].split(';')
        fila = dict(zip(cabecera, next(l for l in lineas if 'MON-0001' in l).split(';')))
        self.assertEqual([fila[c] for c in ('Responsable', 'Departamento', 'Conectado a', 'Proveedor',
                                            'Última verificación', 'Fecha de baja')],
                         ['lucia.pruebas', 'Unidad de Pruebas', 'OFICINAPC042', 'Soporte Ejemplo S.L.', '15/06/2026',
                          ''])
