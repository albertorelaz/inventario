"""
Pruebas del nº de inventario único de los periféricos, también frente a las máquinas, y de las pulgadas, la resolución y las conexiones como campos personalizados:

- la restricción: no se repite con otras mayúsculas ni con espacios a los lados; vacío, en todos los que quieran;
- frente a una máquina del inventario, en el formulario y en la plantilla, y frente a una fila de una hoja de máquinas
  del mismo fichero (sin subir una hoja de máquinas: la clave que deja ReglaMaquina, puesta en Analisis.vistos);
- la migración perifericos 0007 con su historial: los espacios fuera, quién se queda un nº de inventario repetido
  (entre periféricos y con una máquina más antigua, más nueva o creada a la vez), sin valores no crea campos, usa un
  campo que ya existía (o crea «… (de antes)»), lo que no es de un monitor va a los comentarios, y hacia atrás.
Las máquinas se crean con el ORM. Todo con datos inventados.
"""
from datetime import datetime, timezone as tz
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.urls import reverse

from importacion.reglas import ReglaPeriferico
from importacion.tests_cambios import Cambios
from maquinas.models import Maquina
from nucleo.comprobaciones import NOTA_MIGRACION
from nucleo.models import CampoPersonalizado
from nucleo.pruebas import PruebaWeb

from .models import Periferico, PerifericoEvent, TipoPeriferico

CABECERA = ['Tipo *', 'Nº de inventario', 'Nº de serie']


class Restriccion(PruebaWeb):
    def test_sin_mayusculas_ni_espacios_y_vacio_en_varios(self):
        otro = TipoPeriferico.objects.get(nombre='Otro')
        for numero in ('mon-0001', ' MON-0001 '):
            with self.subTest(numero):
                p = Periferico(tipo=otro, num_inventario=numero)
                with self.assertRaisesMessage(ValidationError, 'Ya hay un periférico con ese nº de inventario.'):
                    p.full_clean()
        with transaction.atomic(), self.assertRaises(IntegrityError):
            Periferico.objects.create(tipo=otro, num_inventario='Mon-0001')
        for n in range(3):
            Periferico(tipo=otro, num_serie=f'SIN-INV-{n}').full_clean()
            Periferico.objects.create(tipo=otro, num_serie=f'SIN-INV-{n}')
        # para quien lo tenga que mirar desde otra tabla
        self.assertEqual(list(Periferico.con_inventario(' mon-0001 ')), [self.d.monitor])
        self.assertEqual(list(Periferico.con_inventario('MON-0001', excluir=self.d.monitor)), [])
        self.assertEqual(list(Periferico.con_inventario('MON-0001', excluir=self.d.monitor.pk)), [])
        self.assertEqual(list(Periferico.con_inventario('')), [])

    def test_en_el_formulario(self):
        r = self.client.post(reverse('perifericos:periferico_nuevo'),
                             {'tipo': self.d.tipo_camara.pk, 'estado': 'en_uso', 'num_inventario': 'mon-0001'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Ya hay un periférico con ese nº de inventario.', r.context['form'].non_field_errors())


class FrenteAUnaMaquina(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.maquina = Maquina.objects.create(nombre='PC-INVENTARIO-1', num_inventario='INV-M-1')

    def test_en_el_modelo_y_en_el_formulario(self):
        p = Periferico(tipo=self.d.tipo_camara, num_inventario=' inv-m-1 ')
        with self.assertRaises(ValidationError) as e:
            p.full_clean()
        self.assertEqual(e.exception.message_dict['num_inventario'],
                         ['Ese nº de inventario es el de la máquina «PC-INVENTARIO-1».'])
        r = self.client.post(reverse('perifericos:periferico_nuevo'),
                             {'tipo': self.d.tipo_camara.pk, 'estado': 'en_uso', 'num_inventario': 'INV-M-1'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].errors['num_inventario'],
                         ['Ese nº de inventario es el de la máquina «PC-INVENTARIO-1».'])
        # el de un periférico que ya está, si se cambia a ese, tampoco
        r = self.client.post(reverse('perifericos:periferico_editar', args=[self.d.camara.pk]),
                             {'tipo': self.d.tipo_camara.pk, 'estado': 'almacen', 'num_serie': 'CAM-0077',
                              'num_inventario': 'inv-m-1'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('num_inventario', r.context['form'].errors)

    def test_en_la_plantilla(self):
        _, analisis = self.sube({'Periféricos': [CABECERA, ['Cámara', 'inv-m-1', 'CAM-INV-1'],
                                                 ['Cámara', 'INV-LIBRE', 'CAM-INV-2']]})
        con_la_maquina, libre = self.filas(analisis)
        self.assertEqual(con_la_maquina.estado, 'error')
        self.assertIn('Nº de inventario: Ese nº de inventario es el de la máquina «PC-INVENTARIO-1».',
                      con_la_maquina.errores)
        self.assertEqual((libre.estado, libre.errores), ('nueva', []))

    def test_con_una_fila_de_maquinas_del_mismo_fichero(self):
        # sin subir una hoja de máquinas: la clave que deja ReglaMaquina al ver su nº de inventario
        comprueba = ReglaPeriferico.comprueba

        def con_la_fila_de_la_maquina(regla, l):
            regla.a.vistos.setdefault(('inventario-maquina', 'inv-libro-1'), 'hoja «Máquinas», fila 2')
            return comprueba(regla, l)

        with mock.patch.object(ReglaPeriferico, 'comprueba', con_la_fila_de_la_maquina):
            _, analisis = self.sube({'Periféricos': [CABECERA, ['Cámara', ' INV-Libro-1', 'CAM-INV-3'],
                                                     ['Cámara', 'INV-LIBRO-2', 'CAM-INV-4']]})
        en_la_hoja, otro = self.filas(analisis)
        self.assertIn('Nº de inventario: es el de la máquina de la hoja «Máquinas», fila 2', en_la_hoja.errores)
        self.assertEqual(otro.estado, 'nueva')


class LaMigracion(TransactionTestCase):
    """perifericos 0007 sobre periféricos y máquinas con su historial: hacia delante, hacia atrás y otra vez hacia
    delante."""
    serialized_rollback = True      # empieza con lo que crean las migraciones (los cuatro tipos...)

    ANTES = [('perifericos', '0006_quien_lo_tiene_y_su_fecha_de_baja')]

    def antes(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.ANTES)
        return ejecutor.loader.project_state(self.ANTES).apps

    def despues(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())

    def test_el_inventario_y_la_pantalla_con_el_historial(self):
        viejas = self.antes()
        PerifericoAntes = viejas.get_model('perifericos', 'Periferico')
        EventoAntes = viejas.get_model('perifericos', 'PerifericoEvent')
        CampoAntes = viejas.get_model('nucleo', 'CampoPersonalizado')
        tipo = {t.nombre: t for t in viejas.get_model('perifericos', 'TipoPeriferico').objects.all()}
        dia = {n: datetime(2026, 1, n, 9, tzinfo=tz.utc) for n in range(1, 10)}

        def periferico(cuando, **datos):
            p = PerifericoAntes.objects.create(**{'tipo': tipo['Monitor'], **datos})
            PerifericoAntes.objects.filter(pk=p.pk).update(creado=cuando)
            return p

        def maquina(nombre, numero, cuando):
            m = Maquina.objects.create(nombre=nombre, num_inventario=numero)
            Maquina.objects.filter(pk=m.pk).update(creado=cuando)
            return m

        # repetidos entre periféricos: el más antiguo; si empatan, el de pk menor
        primero = periferico(dia[1], num_inventario='REP-1')
        segundo = periferico(dia[2], num_inventario=' rep-1 ', num_serie=' S-REP ')
        empate_a = periferico(dia[3], num_inventario='EMP-1')
        empate_b = periferico(dia[3], num_inventario='emp-1', comentarios='Ya tenía comentarios')
        # con una máquina más antigua (se le quita al periférico), más nueva (lo conserva) y creada a la vez (gana la
        # máquina); a las máquinas no se les toca
        maquina('PC-VIEJA', 'MAQ-1', dia[1])
        pierde = periferico(dia[5], num_inventario='maq-1')
        maquina('PC-NUEVA', 'MAQ-2', dia[9])
        conserva = periferico(dia[5], num_inventario='MAQ-2')
        maquina('PC-A-LA-VEZ', ' Maq-3', dia[4])
        a_la_vez = periferico(dia[4], num_inventario='MAQ-3')
        # la pantalla y las conexiones: un monitor, con un cambio en su historial, y una cámara
        monitor = periferico(dia[6], num_inventario='MON-MIG', pulgadas=Decimal('24.0'), resolucion=' 1920×1080 ',
                             conexiones=[' HDMI', 'hdmi', '', 'USB-C'])
        monitor.pulgadas = Decimal('23.8')
        monitor.save()
        camara = periferico(dia[6], tipo=tipo['Cámara'], num_serie='CAM-MIG', pulgadas=Decimal('2.5'),
                            resolucion='640×480', conexiones=['USB'])
        # ya había un campo «conexiones» de texto para todos (se usa) y uno «Pulgadas» que es de texto (no sirve)
        CampoAntes.objects.create(tabla='perifericos.Periferico', nombre='conexiones', clave='conex', tipo='texto')
        CampoAntes.objects.create(tabla='perifericos.Periferico', nombre='Pulgadas', clave='pulgadas', tipo='texto')
        eventos = EventoAntes.objects.count()
        historial_segundo = list(EventoAntes.objects.filter(pgh_obj_id=segundo.pk)
                                 .values_list('num_inventario', 'num_serie'))

        self.despues()
        p = {x.pk: x for x in Periferico.objects.all()}
        quitado = 'Nº de inventario «{}» quitado: lo tiene también «{}» (migración).'
        self.assertEqual((p[primero.pk].num_inventario, p[segundo.pk].num_inventario, p[segundo.pk].num_serie),
                         ('REP-1', '', 'S-REP'))
        self.assertEqual(p[segundo.pk].comentarios, quitado.format('rep-1', 'Monitor · REP-1'))
        self.assertEqual((p[empate_a.pk].num_inventario, p[empate_b.pk].num_inventario), ('EMP-1', ''))
        self.assertEqual(p[empate_b.pk].comentarios,
                         f'Ya tenía comentarios\n\n{quitado.format("emp-1", "Monitor · EMP-1")}')
        self.assertEqual((p[pierde.pk].num_inventario, p[pierde.pk].comentarios),
                         ('', quitado.format('maq-1', 'PC-VIEJA')))
        self.assertEqual((p[conserva.pk].num_inventario, p[conserva.pk].comentarios), ('MAQ-2', ''))
        self.assertEqual((p[a_la_vez.pk].num_inventario, p[a_la_vez.pk].comentarios),
                         ('', quitado.format('MAQ-3', 'PC-A-LA-VEZ')))
        # (los espacios de fuera del de una máquina los quita ya al guardarla: b-maq)
        self.assertEqual(sorted(Maquina.objects.values_list('num_inventario', flat=True)), ['MAQ-1', 'MAQ-2', 'Maq-3'])
        # la comprobación de datos los lista
        self.assertEqual(Periferico.objects.filter(comentarios__contains=NOTA_MIGRACION).count(), 5)
        # el historial, sin filas de más ni cambios en los nº
        self.assertEqual(PerifericoEvent.objects.count(), eventos)
        self.assertEqual(list(PerifericoEvent.objects.filter(pgh_obj_id=segundo.pk)
                              .values_list('num_inventario', 'num_serie')), historial_segundo)

        # los campos: Pulgadas (de antes), Resolución y el «conexiones» que ya había
        campos = {c.nombre: c for c in CampoPersonalizado.objects.filter(tabla='perifericos.Periferico')}
        self.assertEqual(sorted(campos), ['Pulgadas', 'Pulgadas (de antes)', 'Resolución', 'conexiones'])
        nuevo = campos['Pulgadas (de antes)']
        self.assertEqual((nuevo.clave, nuevo.tipo, nuevo.tipo_periferico.nombre, nuevo.en_lista),
                         ('pulgadas_de_antes', 'numero', 'Monitor', True))
        self.assertEqual((campos['Resolución'].tipo_periferico.nombre, campos['Resolución'].en_lista), ('Monitor', True))
        self.assertEqual(p[monitor.pk].campos_extra,
                         {'pulgadas_de_antes': '23.8', 'resolucion': '1920×1080', 'conex': 'HDMI, USB-C'})
        self.assertEqual(list(PerifericoEvent.objects.filter(pgh_obj_id=monitor.pk).order_by('pgh_id')
                              .values_list('campos_extra__pulgadas_de_antes', flat=True)), ['24', '23.8'])
        # lo de la cámara que solo es de los monitores, a sus comentarios (también en su historial)
        self.assertEqual(p[camara.pk].campos_extra, {'conex': 'USB'})
        notas = ('Pulgadas «2.5» (solo se guarda en los monitores) (migración).\n'
                 'Resolución «640×480» (solo se guarda en los monitores) (migración).')
        self.assertEqual(p[camara.pk].comentarios, notas)
        self.assertEqual(PerifericoEvent.objects.get(pgh_obj_id=camara.pk).comentarios, notas)

        # hacia atrás, los valores vuelven a los campos (también en el historial)
        viejas = self.antes()
        PerifericoAntes = viejas.get_model('perifericos', 'Periferico')
        m = PerifericoAntes.objects.get(pk=monitor.pk)
        self.assertEqual((m.pulgadas, m.resolucion, m.conexiones), (Decimal('23.8'), '1920×1080', ['HDMI', 'USB-C']))
        self.assertEqual(list(viejas.get_model('perifericos', 'PerifericoEvent').objects.filter(pgh_obj_id=monitor.pk)
                              .order_by('pgh_id').values_list('pulgadas', flat=True)), [Decimal('24.0'), Decimal('23.8')])
        self.assertEqual(PerifericoAntes.objects.get(pk=camara.pk).conexiones, ['USB'])
        # y otra vez hacia delante: los mismos campos, sin notas de más
        self.despues()
        self.assertEqual(CampoPersonalizado.objects.filter(tabla='perifericos.Periferico').count(), 4)
        self.assertEqual(Periferico.objects.get(pk=camara.pk).comentarios, notas)
        self.assertEqual(Periferico.objects.get(pk=monitor.pk).campos_extra,
                         {'pulgadas_de_antes': '23.8', 'resolucion': '1920×1080', 'conex': 'HDMI, USB-C'})

    def test_sin_valores_no_crea_campos(self):
        viejas = self.antes()
        PerifericoAntes = viejas.get_model('perifericos', 'Periferico')
        tipo = viejas.get_model('perifericos', 'TipoPeriferico').objects.get(nombre='Monitor')
        PerifericoAntes.objects.create(tipo=tipo, num_inventario='MON-VACIO', conexiones=['', ' '])
        self.despues()
        self.assertFalse(CampoPersonalizado.objects.filter(tabla='perifericos.Periferico').exists())
        self.assertEqual(Periferico.objects.get(num_inventario='MON-VACIO').campos_extra, {})
