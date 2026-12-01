"""
Las claves de una máquina:
- el nombre no se repite entre las que no están retiradas, aunque cambien las mayúsculas, y se guarda sin espacios a
  los lados; el de una retirada se puede volver a usar (una retirada y una activa, o dos retiradas, pueden llamarse
  igual), en la web, en la base y al importar;
- el nº de inventario no se repite, ni en otra máquina ni en un periférico (sin mayúsculas ni espacios), en la web y
  en la plantilla;
- exporta_global solo apaña el nombre entre las que no están retiradas, y el nº de inventario también frente a los
  periféricos (se lo queda el más antiguo); lo que deja, vuelve igual con importa_global;
- la migración 0009, desde 0008 con lo que dejaba escribir la web: hacia delante, atrás y otra vez.
Todo inventado.
"""
import io
import tempfile
from datetime import timedelta
from pathlib import Path

from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from importacion import exportar
from importacion.reglas import texto_id
from importacion.tests import excel_con
from importacion.tests_cambios import Cambios
from nucleo.ficha import url_de
from nucleo.historial import eventos
from nucleo.models import Ajustes
from nucleo.pruebas import PruebaWeb
from perifericos.models import Periferico

from .formularios import MaquinaFormulario
from .models import CategoriaMaquina, Maquina
from .pruebas import DesdeLaMigracion

PLANTILLA = 'maquinas'


def periferico(**campos):
    """Un periférico de su tipo de siempre, sea su tipo un texto o una tabla."""
    tipo = Periferico._meta.get_field('tipo')
    if tipo.is_relation:
        campos['tipo'] = tipo.related_model.objects.order_by('pk').first()
    return Periferico.objects.create(**campos)


def formulario(**datos):
    return MaquinaFormulario(data={'tipo': 'fisica', 'estado': 'activa', **datos})


class ElNombre(PruebaWeb):
    def test_no_se_repite_entre_las_que_no_estan_retiradas(self):
        Maquina.objects.create(nombre='PC-1')
        f = formulario(nombre='pc-1')
        self.assertFalse(f.is_valid())
        self.assertEqual(f.errors['nombre'], ['Ya hay otra máquina sin retirar que se llama «PC-1» (las mayúsculas no '
                                              'cuentan): cambia el nombre de una de las dos.'])
        # por la web, igual; y en la base, tampoco
        r = self.client.post(url_de(Maquina, 'nuevo'), {'tipo': 'fisica', 'nombre': ' Pc-1 ', 'estado': 'apagada'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Ya hay otra máquina sin retirar', str(r.context['form'].errors['nombre']))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Maquina.objects.create(nombre='pc-1', estado='averiada')

    def test_el_de_una_retirada_se_puede_volver_a_usar(self):
        Maquina.objects.create(nombre='pc-viejo', estado='retirada')
        r = self.client.post(url_de(Maquina, 'nuevo'), {'tipo': 'fisica', 'nombre': 'PC-VIEJO', 'estado': 'activa'})
        self.assertEqual(r.status_code, 302)
        # y dos retiradas también (en la base, igual)
        r = self.client.post(url_de(Maquina, 'nuevo'), {'tipo': 'fisica', 'nombre': 'Pc-Viejo', 'estado': 'retirada'})
        self.assertEqual(r.status_code, 302)
        Maquina.objects.create(nombre='PC-viejo', estado='retirada')
        self.assertEqual(Maquina.objects.filter(nombre__iexact='pc-viejo').count(), 4)
        # la que vuelve de Retirada, no, si otra sin retirar ya se llama así: dice cuál
        vieja = Maquina.objects.filter(nombre='pc-viejo').get()
        f = MaquinaFormulario(data={'tipo': 'fisica', 'nombre': vieja.nombre, 'estado': 'averiada'}, instance=vieja)
        self.assertFalse(f.is_valid())
        self.assertIn('«PC-VIEJO»', f.errors['nombre'][0])

    def test_se_guarda_sin_espacios_a_los_lados(self):
        f = formulario(nombre='  srv-nuevo  ')
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(f.save().nombre, 'srv-nuevo')
        m = Maquina(nombre='  srv-otro ')
        m.full_clean()
        self.assertEqual(m.nombre, 'srv-otro')
        m = Maquina.objects.create(nombre=' srv-orm ', num_inventario=' INV-ORM ')
        self.assertEqual(Maquina.objects.filter(pk=m.pk).values_list('nombre', 'num_inventario').get(),
                         ('srv-orm', 'INV-ORM'))
        # y la ayuda lo dice
        self.assertIn('No se repite entre las que no están retiradas', Maquina._meta.get_field('nombre').help_text)


class ElInventario(PruebaWeb):
    def test_no_lo_tiene_otra_maquina(self):
        f = formulario(nombre='pc-nuevo', num_inventario=f' {self.d.pc.num_inventario.lower()} ')
        self.assertFalse(f.is_valid())
        self.assertEqual(f.errors['num_inventario'], [f'Ese nº de inventario es de la máquina «{self.d.pc}».'])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Maquina.objects.create(nombre='pc-nuevo', num_inventario=self.d.pc.num_inventario.lower())
        # la misma máquina, sí; y vacío, todas
        f = MaquinaFormulario(data={'tipo': 'fisica', 'estado': 'activa', 'nombre': self.d.pc.nombre,
                                    'num_inventario': self.d.pc.num_inventario}, instance=self.d.pc)
        self.assertTrue(f.is_valid(), f.errors)
        for nombre in ('pc-a', 'pc-b'):
            self.assertTrue(formulario(nombre=nombre, num_inventario='').is_valid())
            Maquina.objects.create(nombre=nombre)

    def test_ni_un_periferico(self):
        Periferico.objects.filter(pk=self.d.monitor.pk).update(num_inventario=' MON-0001 ')    # como lo dejaba la base
        r = self.client.post(url_de(Maquina, 'nuevo'), {'tipo': 'fisica', 'nombre': 'pc-nuevo', 'estado': 'activa',
                                                        'num_inventario': 'mon-0001'})
        self.assertEqual(r.status_code, 200)
        error, = r.context['form'].errors['num_inventario']
        self.assertTrue(error.startswith('Ese nº de inventario es del periférico «'), error)
        self.assertFalse(Maquina.objects.filter(nombre='pc-nuevo').exists())
        # sin espacios a los lados, se guarda
        f = formulario(nombre='pc-nuevo', num_inventario='  INV-9001 ')
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(f.save().num_inventario, 'INV-9001')


class AlImportar(Cambios):
    """La plantilla de las máquinas de hoy (una por categoría): el nombre identifica entre las que no están retiradas
    y el nº de inventario de otra máquina o de un periférico es un error de la fila."""
    CABECERA = 'Nombre *;Estado;Nº de inventario;Comentarios\r\n'

    def sube_csv(self, filas, cambios=True):
        importacion, analisis = self.sube(csv_=self.CABECERA + ''.join(f'{f}\r\n' for f in filas), plantilla=PLANTILLA,
                                          cambios=cambios)
        return importacion, self.filas(analisis)

    def test_el_nombre_con_otras_mayusculas_es_la_misma(self):
        _, (fila,) = self.sube_csv([f'{self.d.pc.nombre.lower()};;;Puesto de la entrada'])
        self.assertEqual((fila.estado, fila.existente), ('cambia', self.d.pc))
        # dos veces en el fichero, la segunda es un error; dos retiradas, no
        _, filas = self.sube_csv(['PC-NUEVO-1;;;', 'pc-nuevo-1;;;'], cambios=False)
        self.assertEqual([f.estado for f in filas], ['nueva', 'error'])
        _, filas = self.sube_csv(['PC-BAJA;Retirada;;', 'pc-baja;Retirada;;', 'PC-Baja;;;'], cambios=False)
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'nueva'])

    def test_el_de_una_retirada(self):
        vieja = Maquina.objects.create(nombre='PC-VIEJO', estado='retirada', categoria=self.d.categorias['Sobremesa'])
        # si solo se llama así una retirada, la fila que dice Retirada es esa
        _, (fila,) = self.sube_csv(['pc-viejo;Retirada;;Se tiró'])
        self.assertEqual((fila.estado, fila.existente), ('cambia', vieja))
        # y la que no lo dice es otra (el nombre se vuelve a usar), con aviso
        importacion, (fila,) = self.sube_csv(['pc-viejo;Activa;;El de ahora'])
        self.assertEqual(fila.estado, 'nueva')
        self.assertTrue(any('Ya hay una máquina retirada que se llama «PC-VIEJO»' in a for a in fila.avisos),
                        fila.avisos)
        self.importa(importacion)
        self.assertEqual(sorted(Maquina.objects.filter(nombre__iexact='pc-viejo').values_list('nombre', 'estado')),
                         [('PC-VIEJO', 'retirada'), ('pc-viejo', 'activa')])
        # con una que no está retirada, es esa, diga lo que diga la fila (en «Altas y cambios», la retira)
        nueva = Maquina.objects.get(nombre='pc-viejo')
        for escrita in ('PC-viejo;;;Otro comentario', 'pc-viejo;Retirada;;Se tiró'):
            _, (fila,) = self.sube_csv([escrita])
            self.assertEqual((fila.estado, fila.existente), ('cambia', nueva))
        # con dos retiradas que se llaman así, no se sabe cuál: hace falta su ID
        Maquina.objects.filter(pk=nueva.pk).update(estado='retirada')
        importacion, (fila,) = self.sube_csv(['pc-viejo;Retirada;;Se tiró'])
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any('hay 2 máquinas retiradas que se llaman así' in e for e in fila.errores), fila.errores)
        cabecera = 'ID;Nombre *;Estado;Comentarios\r\n'
        _, analisis = self.sube(csv_=cabecera + f'{texto_id(vieja, Ajustes.actuales().id_instalacion)};pc-viejo;'
                                                'Retirada;Se tiró\r\n', plantilla=PLANTILLA)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.existente, fila.errores), ('cambia', vieja, []))

    def test_el_inventario_de_otra_o_de_un_periferico(self):
        otra = Maquina.objects.create(nombre='PC-OTRA', categoria=self.d.categorias['Sobremesa'])
        cabecera = 'ID;Nombre *;Nº de inventario\r\n'
        _, analisis = self.sube(csv_=cabecera + f'{texto_id(otra, Ajustes.actuales().id_instalacion)};PC-OTRA;'
                                                f'{self.d.pc.num_inventario.lower()}\r\n', plantilla=PLANTILLA)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertIn(f'Nº de inventario: Ese nº de inventario es de la máquina «{self.d.pc}».', fila.errores)
        # el de un periférico, en una nueva y en una que ya está
        for escrita in (f'PC-NUEVO;;{self.d.monitor.num_inventario.lower()};',
                        f'PC-OTRA;;{self.d.monitor.num_inventario};'):
            with self.subTest(escrita):
                _, (fila,) = self.sube_csv([escrita])
                self.assertEqual(fila.estado, 'error')
                self.assertTrue(any(e.startswith('Nº de inventario: Ese nº de inventario es del periférico «')
                                    for e in fila.errores), fila.errores)
        self.assertFalse(Maquina.objects.filter(nombre='PC-NUEVO').exists())


class AlDescubrirla(TestCase):
    def test_se_propone_la_que_no_esta_retirada(self):
        """Un equipo descubierto que se llama como una retirada y como otra que no lo está: se propone esta."""
        from types import SimpleNamespace

        from descubrimiento.catalogo import por_nombre
        Maquina.objects.create(nombre='pc-reusado', estado='retirada')
        activa = Maquina.objects.create(nombre='PC-REUSADO')
        Maquina.objects.create(nombre='pc-solo-retirada', estado='retirada')
        equipos = [SimpleNamespace(pk=1, nombre='pc-reusado.example.org', maquina_id=None),
                   SimpleNamespace(pk=2, nombre='PC-SOLO-RETIRADA', maquina_id=None)]
        self.assertEqual({pk: m.pk for pk, m in por_nombre(equipos).items()},
                         {1: activa.pk, 2: Maquina.objects.get(nombre='pc-solo-retirada').pk})


class EnElExcelGlobal(TestCase):
    """exporta_global renombra lo que el Excel no distinguiría: el nombre de las que no están retiradas y, mientras lo
    que nombra a una máquina en otras hojas no escriba «(retirada)», también el de una retirada que se llama como otra
    (la que no lo está se queda el suyo); y quita el nº de inventario que tiene también un periférico más antiguo. Lo
    que deja vuelve igual. Y importa_global da de alta, cada una por su cuenta, retiradas que se llaman como otra.
    Los periféricos, de su tipo de siempre (periferico())."""

    def test_ida_y_vuelta(self):
        sobremesa = CategoriaMaquina.objects.get(nombre='Sobremesa')
        for estado, comentarios in (('retirada', 'El primero'), ('activa', 'El de ahora'), ('retirada', 'El segundo')):
            Maquina.objects.create(nombre='pc-reusado' if estado == 'retirada' else 'PC-REUSADO', categoria=sobremesa,
                                   estado=estado, comentarios=comentarios)
        Maquina.objects.create(nombre='PC-TILDE', categoria=sobremesa)
        Maquina.objects.create(nombre='pc-tílde', categoria=sobremesa)
        # el periférico, más antiguo: se lo queda; la máquina, más antigua (o igual): se lo queda ella
        antes = timezone.now() - timedelta(days=30)
        monitor = periferico(num_inventario='INV-1', num_serie='S-MON')
        pc = Maquina.objects.create(nombre='PC-INV-1')
        Maquina.objects.filter(pk=pc.pk).update(num_inventario='inv-1 ')        # como lo dejaba la base
        Periferico.objects.filter(pk=monitor.pk).update(creado=antes)
        srv = Maquina.objects.create(nombre='SRV-INV-2', num_inventario='INV-2', categoria=sobremesa)
        camara = periferico(num_inventario='inv-2', num_serie='S-CAM')
        Maquina.objects.filter(pk=srv.pk).update(creado=antes)
        Periferico.objects.filter(pk=camara.pk).update(creado=antes)
        with tempfile.TemporaryDirectory() as carpeta:
            fichero = str(Path(carpeta) / 'todo.xlsx')
            salida = io.StringIO()
            call_command('exporta_global', fichero, stdout=salida)
            exportado = salida.getvalue()
            self.assertIn('Máquina «pc-tílde» → «pc-tílde (2)»', exportado)
            self.assertNotIn('PC-REUSADO', exportado)
            self.assertIn('Máquina «PC-INV-1»: sin nº de inventario «inv-1 »', exportado)
            self.assertRegex(exportado, r'Periférico «[^»]*»: sin nº de inventario «inv-2» \(es el de «SRV-INV-2»\)')
            # en la base, nada cambia
            self.assertEqual(Maquina.objects.get(pk=pc.pk).num_inventario, 'inv-1 ')
            Maquina.objects.all().delete()
            Periferico.objects.all().delete()
            call_command('importa_global', fichero, stdout=io.StringIO(), stderr=io.StringIO())
        reusadas = Maquina.objects.filter(nombre__istartswith='pc-reusado').order_by('comentarios')
        self.assertEqual([(m.estado, m.comentarios.split('\n')[0]) for m in reusadas],
                         [('activa', 'El de ahora'), ('retirada', 'El primero'), ('retirada', 'El segundo')])
        self.assertEqual(reusadas[0].nombre, 'PC-REUSADO')
        renombradas = [m for m in reusadas[1:] if m.nombre != 'pc-reusado']
        self.assertEqual(len(renombradas), 1 if hasattr(exportar.Valores, 'maquina') else 2)
        for m in renombradas:
            self.assertRegex(m.nombre, r'^pc-reusado \(\d\)$')
            self.assertTrue(m.comentarios.endswith('Se llamaba «pc-reusado» (migración).'), m.comentarios)
        self.assertEqual(Maquina.objects.get(nombre='PC-INV-1').num_inventario, '')
        self.assertEqual(Periferico.objects.get(num_serie='S-MON').num_inventario, 'INV-1')
        self.assertEqual((Maquina.objects.get(nombre='SRV-INV-2').num_inventario,
                          Periferico.objects.get(num_serie='S-CAM').num_inventario), ('INV-2', ''))
        self.assertEqual(Maquina.objects.get(nombre='pc-tílde (2)').comentarios, 'Se llamaba «pc-tílde» (migración).')

    def test_retiradas_que_se_llaman_igual(self):
        """Un Excel hecho a mano: cada retirada es una máquina, aunque se llame como otra (que no la ha creado antes
        el mismo Excel); dos que no están retiradas, no."""
        fila = ['Nombre *', 'Estado', 'Comentarios']
        with tempfile.TemporaryDirectory() as carpeta:
            fichero = Path(carpeta) / 'maquinas.xlsx'
            fichero.write_bytes(excel_con({'Sobremesa': [fila, ['pc-baja', 'Retirada', 'El primero'],
                                                         ['PC-BAJA', 'Activa', 'El de ahora'],
                                                         ['Pc-Baja', 'Retirada', 'El segundo']]}))
            call_command('importa_global', str(fichero), stdout=io.StringIO(), stderr=io.StringIO())
            self.assertEqual(sorted(Maquina.objects.values_list('nombre', 'estado', 'comentarios')),
                             [('PC-BAJA', 'activa', 'El de ahora'), ('Pc-Baja', 'retirada', 'El segundo'),
                              ('pc-baja', 'retirada', 'El primero')])
            Maquina.objects.all().delete()
            fichero.write_bytes(excel_con({'Sobremesa': [fila, ['pc-baja', 'Activa', ''], ['PC-BAJA', '', '']]}))
            errores = io.StringIO()
            with self.assertRaisesMessage(CommandError, 'No se ha guardado nada.'):
                call_command('importa_global', str(fichero), stdout=io.StringIO(), stderr=errores)
            self.assertIn('Repetida en el fichero: la máquina «PC-BAJA» ya está en la hoja «Sobremesa», fila 2.',
                          errores.getvalue())


class MaquinasSinRepetir(DesdeLaMigracion):
    """0009 (y las restricciones de 0010): desde 0008 (ni el nombre ni el nº de inventario eran únicos), con lo que
    dejaba escribir la web: nombres con otras mayúsculas o con espacios, retiradas que se llaman igual, números
    repetidos entre máquinas y frente a periféricos más antiguos, más nuevos o del mismo momento."""
    # y los periféricos antes de su 0007, que no deja repetir sus nº de inventario: las dos corren hacia
    # delante, en cualquier orden, con la misma regla
    ANTES = [('maquinas', '0008_estados_fecha_de_baja_y_visto'),
             ('perifericos', '0006_quien_lo_tiene_y_su_fecha_de_baja')]

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Maq, Per = antes.get_model('maquinas', 'Maquina'), antes.get_model('perifericos', 'Periferico')
        Fab, Mod = antes.get_model('maquinas', 'Fabricante'), antes.get_model('maquinas', 'Modelo')
        hace = timezone.now() - timedelta(days=100)

        def crea(nombre, dias, **campos):
            """Una máquina dada de alta hace 100 días menos `dias` (las de menos días, antes)."""
            m = Maq.objects.create(nombre=nombre, **campos)
            Maq.objects.filter(pk=m.pk).update(creado=hace + timedelta(days=dias))
            return m

        def periferico(numero, dias, **campos):
            """Un periférico de su tipo de siempre (texto o tabla: la migración de los periféricos puede ir antes)."""
            tipo = Per._meta.get_field('tipo')
            if tipo.is_relation:
                campos['tipo'] = tipo.related_model.objects.order_by('pk').first()
            p = Per.objects.create(num_inventario=numero, **campos)
            Per.objects.filter(pk=p.pk).update(creado=hace + timedelta(days=dias))
            return p
        pc_1 = crea('PC-1', 1, comentarios='El de la entrada')
        pc_1_bis = crea('pc-1', 2, comentarios='El del almacén')
        crea('pc-1 (2)', 0, estado='retirada')                  # ya ocupa el que le tocaría
        nuevo_primero = crea('PC-2', 5)
        viejo = crea('pc-2', 3, estado='retirada')              # una retirada no cuenta: ninguna cambia
        crea('PC-2', 4, estado='retirada')
        espacios = crea('  srv-web ', 6, num_inventario=' INV-9 ')
        espacios_bis = crea('SRV-WEB', 7)
        inv_1 = crea('pc-inv-1', 8, num_inventario='INV-1')
        inv_1_bis = crea('pc-inv-1b', 9, num_inventario='inv-1', comentarios='Comprado en 2024')
        inv_1_retirada = crea('pc-inv-1c', 10, num_inventario='Inv-1 ', estado='retirada')
        # frente a un periférico: más antiguo que la máquina, más nuevo y del mismo momento
        acme = Fab.objects.create(nombre='Acme')
        mas_antiguo = periferico('INV-2', 10, modelo=Mod.objects.create(fabricante=acme, nombre='Pantalla 24'))
        periferico('inv-2', 30)
        pierde = crea('pc-inv-2', 11, num_inventario='inv-2')
        gana = crea('pc-inv-3', 12, num_inventario='INV-3')
        periferico('INV-3', 13)
        empate = crea('pc-inv-4', 14, num_inventario='INV-4')
        Per.objects.filter(pk=periferico('inv-4', 0).pk).update(
            creado=Maq.objects.filter(pk=empate.pk).values_list('creado', flat=True).get())
        quedan = {crea(f'equipo-{n}', 20 + n, num_inventario=f'INV-10{n}').pk for n in range(3)}

        _, salida = self.migra()
        maquinas = {m.pk: m for m in Maquina.objects.all()}

        def es(m):
            return maquinas[m.pk].nombre, maquinas[m.pk].num_inventario, maquinas[m.pk].comentarios
        nota = 'otra máquina sin retirar tenía el mismo nombre, aunque fuera con otras mayúsculas (migración).'
        self.assertEqual(es(pc_1), ('PC-1', '', 'El de la entrada'))
        self.assertEqual(es(pc_1_bis), ('pc-1 (3)', '', f'El del almacén\n\nSe llamaba «pc-1»: {nota}'))
        # entre las que no están retiradas, la más antigua (por su alta) se queda el suyo
        self.assertEqual(es(nuevo_primero)[0], 'PC-2')
        self.assertEqual(sorted(m.nombre for m in maquinas.values() if m.nombre.lower() == 'pc-2'), ['PC-2', 'PC-2',
                                                                                                    'pc-2'])
        self.assertEqual(es(viejo), ('pc-2', '', ''))
        self.assertEqual(es(espacios), ('srv-web', 'INV-9', ''))
        self.assertEqual(es(espacios_bis), ('SRV-WEB (2)', '', f'Se llamaba «SRV-WEB»: {nota}'))
        # el nº de inventario repetido entre máquinas (también una retirada), se lo queda la más antigua
        self.assertEqual(es(inv_1)[1:], ('INV-1', ''))
        self.assertEqual(es(inv_1_bis)[1:], ('', 'Comprado en 2024\n\nNº de inventario «inv-1» quitado: lo tiene '
                                                 'también «pc-inv-1» (migración).'))
        self.assertEqual(es(inv_1_retirada)[1:], ('', 'Nº de inventario «Inv-1» quitado: lo tiene también «pc-inv-1» '
                                                      '(migración).'))
        # frente a un periférico: el más antiguo de los dos; si empatan, la máquina (0009 no toca al periférico: se lo
        # quita su 0007, con la misma regla)
        self.assertEqual(es(pierde)[1], '')
        self.assertRegex(es(pierde)[2], r'^Nº de inventario «inv-2» quitado: lo tiene también «[^«»]* Acme Pantalla 24 '
                                        r'· INV-2» \(migración\)\.$')
        self.assertEqual(es(gana)[1:], ('INV-3', ''))
        self.assertEqual(es(empate)[1:], ('INV-4', ''))
        # perifericos 0007: el «inv-2» más nuevo que el otro periférico, el «INV-3» más nuevo que la máquina y el
        # «inv-4» que empata con ella se quedan sin el suyo
        self.assertEqual(sorted(Periferico.objects.values_list('num_inventario', flat=True)), ['', '', '', 'INV-2'])
        self.assertEqual(Periferico.objects.get(pk=mas_antiguo.pk).num_inventario, 'INV-2')
        self.assertEqual({pk: (maquinas[pk].num_inventario, maquinas[pk].comentarios) for pk in quedan},
                         {pk: (f'INV-10{n}', '') for n, pk in enumerate(sorted(quedan))})
        texto = salida.getvalue()
        self.assertIn('Máquinas sin espacios a los lados del nombre o del nº de inventario (2): srv-web, pc-inv-1c',
                      texto)
        self.assertIn('Máquinas renombradas (2): «pc-1» → «pc-1 (3)», «SRV-WEB» → «SRV-WEB (2)»', texto)
        self.assertIn('Máquinas sin su nº de inventario, que tiene otra más antigua o un periférico (3): «pc-inv-1b» '
                      '(inv-1), «pc-inv-1c» (Inv-1), «pc-inv-2» (inv-2)', texto)
        # el cambio, en su historial, de la mano de «Migración»
        historial = eventos(maquinas[pc_1_bis.pk])
        self.assertEqual((historial[0]['quien'], historial[0]['accion']), ('Migración', 'Cambio'))
        self.assertIn(('Nombre', 'pc-1', 'pc-1 (3)'), [tuple(map(str, c)) for c in historial[0]['cambios']])
        # y ya no se puede repetir: entre las que no están retiradas, ni el nº de inventario
        with self.assertRaises(IntegrityError), transaction.atomic():
            Maquina.objects.create(nombre='pc-1')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Maquina.objects.create(nombre='otra', num_inventario='inv-3')
        Maquina.objects.create(nombre='pc-1', estado='retirada')
        # hacia atrás no deshace nada, y otra vez, nada más cambia
        fotos = {m.pk: (m.nombre, m.num_inventario, m.comentarios) for m in Maquina.objects.all()}
        self.migra(self.ANTES)
        _, salida = self.migra()
        # lo único que vuelve a decir algo es 0017 (las categorías de red, que al volver atrás eran Dispositivo)
        self.assertEqual([l for l in salida.getvalue().strip().splitlines()
                          if not l.strip().startswith('Categorías que pasan a «Comunicaciones y seguridad»')], [])
        self.assertEqual({m.pk: (m.nombre, m.num_inventario, m.comentarios) for m in Maquina.objects.all()}, fotos)
