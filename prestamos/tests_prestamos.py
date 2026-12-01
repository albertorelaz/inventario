"""
Pruebas de los préstamos: siempre una máquina o un periférico, solo lo que se
presta y no está retirado (y eso solo al crear el préstamo o cambiar lo prestado), las fechas, el estado calculado y
sus consultas, una misma cosa sin dos préstamos que se solapen, Devolver, que lo prestado no cambia de dueño, el
formulario, PROTECT, las páginas (lista, filtros, ficha, menú y Relacionado), lo que ve y cambia cada grupo y que las
consultas de la lista y de la ficha no crecen con los préstamos.

Lo de otras ramas se mira sin esperarlo: «Se presta» de las categorías y de los tipos de periférico,
con skipUnless del campo; una máquina retirada, con Maquina.RETIRADOS si ya está y, si no, con Averiada haciendo de
Retirada. Las máquinas y los periféricos se crean con el ORM (los periféricos, con el tipo de uno que ya hay).
"""
import contextlib
from datetime import timedelta
from unittest import mock, skipUnless

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, Q
from django.urls import reverse
from django.utils import timezone

from importacion.automaticas import tal_cual
from maquinas.models import CategoriaMaquina, Maquina
from nucleo.ficha import url_de
from nucleo.models import tal_cual as sin_comprobar
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from perifericos.models import Periferico
from personas.models import Contacto

from . import se_presta
from .formularios import PrestamoFormulario
from .models import Prestamo, PrestamoEvent

HOY = timezone.localdate()
LISTA = reverse('prestamos:prestamo_lista')


def dias(n):
    return HOY + timedelta(days=n)


def con_se_presta_en_las_categorias():
    return se_presta._tiene(CategoriaMaquina, 'se_presta')


def retirada():
    """(contexto, estado) de una máquina retirada: con el estado Retirada, si ya está; si no, el apaño del contrato:
    Averiada hace de Retirada."""
    if hasattr(Maquina, 'RETIRADOS'):
        return contextlib.nullcontext(), 'retirada'
    return mock.patch.object(Maquina, 'RETIRADOS', Q(estado='averiada'), create=True), 'averiada'


class ConPrestamos(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.sobremesa = cls.d.categorias['Sobremesa']
        cls.otro_pc = Maquina.objects.create(nombre='OFICINAPC043', categoria=cls.sobremesa)

    def presta(self, cosa=None, persona=None, **datos):
        """Un préstamo guardado como desde la web (con sus comprobaciones)."""
        cosa = cosa or self.d.pc
        campo = 'maquina' if isinstance(cosa, Maquina) else 'periferico'
        p = Prestamo(**{campo: cosa}, persona=persona or self.d.lucia, **datos)
        p.full_clean()
        p.save()
        return p

    def error(self, prestamo):
        """Los errores de full_clean() de un préstamo sin guardar ({} si no tiene)."""
        try:
            prestamo.full_clean()
        except ValidationError as e:
            return e.message_dict
        return {}

    def periferico(self, **datos):
        return Periferico.objects.create(tipo=self.d.monitor.tipo, **datos)


class UnoDeLosDos(ConPrestamos):
    def test_en_clean_con_el_mensaje_en_su_campo(self):
        self.assertEqual(self.error(Prestamo(persona=self.d.lucia)),
                         {'maquina': ['Elige una máquina o un periférico: uno de los dos.']})
        self.assertEqual(self.error(Prestamo(maquina=self.d.pc, periferico=self.d.monitor, persona=self.d.lucia)),
                         {'periferico': ['Elige una máquina o un periférico: uno de los dos.']})
        self.assertEqual(self.error(Prestamo(periferico=self.d.monitor, persona=self.d.lucia)), {})

    def test_en_la_base(self):
        for datos in ({}, {'maquina': self.d.pc, 'periferico': self.d.monitor}):
            with self.subTest(datos=datos), self.assertRaises(IntegrityError), transaction.atomic():
                Prestamo.objects.create(persona=self.d.lucia, **datos)

    def test_lo_prestado_y_su_nombre(self):
        p = self.presta()
        self.assertEqual(p.lo_prestado(), self.d.pc)
        self.assertEqual(str(p), 'OFICINAPC042 → lucia.pruebas · Lucía Pruebas')
        self.assertEqual(self.presta(self.d.monitor, self.d.inigo).lo_prestado(), self.d.monitor)
        self.assertEqual(p.desde, HOY)          # vacío al crear = hoy


class SePresta(ConPrestamos):
    def test_sobremesa_si_hipervisor_y_servidor_no(self):
        self.assertTrue(se_presta.se_presta(self.d.pc))
        self.assertEqual(se_presta.por_que_no(self.d.esxi),
                         'La categoría «Hipervisor» no se presta: se cambia en Catálogos → Categorías de máquina.')
        self.assertFalse(se_presta.se_presta(self.d.vm))
        self.assertEqual(self.error(Prestamo(maquina=self.d.esxi, persona=self.d.lucia)),
                         {'maquina': [se_presta.por_que_no(self.d.esxi)]})

    def test_sin_categoria_no(self):
        suelta = Maquina.objects.create(nombre='SIN-CATEGORIA-01')
        self.assertEqual(se_presta.por_que_no(suelta),
                         'No tiene categoría: solo se prestan las máquinas de una categoría que se presta.')
        self.assertNotIn(suelta, se_presta.maquinas_que_se_prestan(Maquina.objects.all()))

    def test_los_perifericos_si_salvo_los_retirados(self):
        retirado = self.periferico(num_inventario='MON-0099', estado='retirado')
        self.assertTrue(se_presta.se_presta(self.d.monitor))
        self.assertTrue(se_presta.se_presta(self.d.camara))          # en el almacén
        self.assertEqual(se_presta.por_que_no(retirado), 'Está retirado.')
        self.assertEqual(list(se_presta.perifericos_que_se_prestan(Periferico.objects.order_by('pk'))),
                         [self.d.monitor, self.d.camara])
        self.assertEqual(self.error(Prestamo(periferico=retirado, persona=self.d.lucia)),
                         {'periferico': ['Está retirado.']})

    def test_una_maquina_retirada_no(self):
        contexto, estado = retirada()
        with contexto:
            vieja = Maquina.objects.create(nombre='OFICINAPC001', categoria=self.sobremesa, estado=estado)
            self.assertEqual(se_presta.por_que_no(vieja), 'Está retirada.')
            self.assertNotIn(vieja, se_presta.maquinas_que_se_prestan(Maquina.objects.all()))
            self.assertIn(self.d.pc, se_presta.maquinas_que_se_prestan(Maquina.objects.all()))
            self.assertEqual(self.error(Prestamo(maquina=vieja, persona=self.d.lucia)), {'maquina': ['Está retirada.']})

    def test_una_averiada_si(self):
        # la especificación no lo impide (sin el estado Retirada, Averiada no hace aquí de retirada)
        averiada = Maquina.objects.create(nombre='OFICINAPC044', categoria=self.sobremesa, estado='averiada')
        self.assertTrue(se_presta.se_presta(averiada))

    @skipUnless(con_se_presta_en_las_categorias(), 'sin «Se presta» en las categorías de máquina (b-maq)')
    def test_con_el_campo_de_las_categorias(self):
        sala = CategoriaMaquina.objects.create(nombre='Portátil de sala', tipo='usuario', se_presta=False)
        proyector = CategoriaMaquina.objects.create(nombre='Proyector de pruebas', tipo='dispositivo', se_presta=True)
        portatil = Maquina.objects.create(nombre='SALA-PORTATIL-01', categoria=sala)
        de_sala = Maquina.objects.create(nombre='SALA-PROYECTOR-01', categoria=proyector)
        self.assertEqual(se_presta.por_que_no(portatil), 'La categoría «Portátil de sala» no se presta: se cambia en '
                                                         'Catálogos → Categorías de máquina.')
        self.assertTrue(se_presta.se_presta(de_sala))
        prestables = se_presta.maquinas_que_se_prestan(Maquina.objects.all())
        self.assertNotIn(portatil, prestables)
        self.assertIn(de_sala, prestables)
        # vacío en la base: el de su tipo (De usuario sí, Dispositivo no)
        CategoriaMaquina.objects.filter(pk__in=[sala.pk, proyector.pk]).update(se_presta=None)
        portatil.refresh_from_db()
        de_sala.refresh_from_db()
        self.assertTrue(se_presta.se_presta(portatil))
        self.assertFalse(se_presta.se_presta(de_sala))
        prestables = se_presta.maquinas_que_se_prestan(Maquina.objects.all())
        self.assertIn(portatil, prestables)
        self.assertNotIn(de_sala, prestables)

    @skipUnless(se_presta._tipo_es_un_enlace(), 'el tipo de periférico aún es un texto (b-per)')
    def test_con_el_campo_de_los_tipos_de_periferico(self):
        tipo = self.d.monitor.tipo
        tipo.se_presta = False
        tipo.save()
        self.d.monitor.refresh_from_db()
        self.assertEqual(se_presta.por_que_no(self.d.monitor),
                         f'Los periféricos de tipo «{tipo}» no se prestan: se cambia en su tipo de periférico.')
        self.assertNotIn(self.d.monitor, se_presta.perifericos_que_se_prestan(Periferico.objects.all()))
        self.assertIn(self.d.camara, se_presta.perifericos_que_se_prestan(Periferico.objects.all()))


class Fechas(ConPrestamos):
    def test_no_antes_de_desde(self):
        p = Prestamo(maquina=self.d.pc, persona=self.d.lucia, desde=dias(-5), devolucion_prevista=dias(-6))
        self.assertEqual(list(self.error(p)), ['devolucion_prevista'])
        p = Prestamo(maquina=self.d.pc, persona=self.d.lucia, desde=dias(-5), devuelto_el=dias(-6))
        self.assertEqual(list(self.error(p)), ['devuelto_el'])
        p = Prestamo(maquina=self.d.pc, persona=self.d.lucia, desde=dias(-5), devolucion_prevista=dias(-5),
                     devuelto_el=dias(-5))
        self.assertEqual(self.error(p), {})


class Estados(ConPrestamos):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.sin_fecha = Prestamo.objects.create(maquina=d.pc, persona=d.lucia, desde=dias(-3))
        cls.hasta_hoy = Prestamo.objects.create(maquina=cls.otro_pc, persona=d.inigo, desde=dias(-3),
                                                devolucion_prevista=HOY)
        cls.vencido = Prestamo.objects.create(periferico=d.monitor, persona=d.inigo, desde=dias(-10),
                                              devolucion_prevista=dias(-1))
        cls.devuelto = Prestamo.objects.create(periferico=d.camara, persona=d.lucia, desde=dias(-10),
                                               devolucion_prevista=dias(-5), devuelto_el=dias(-2))

    def test_el_estado_se_calcula(self):
        for p, estado, texto, color in ((self.sin_fecha, 'en_curso', 'En curso', 'azure'),
                                        (self.hasta_hoy, 'en_curso', 'En curso', 'azure'),
                                        (self.vencido, 'vencido', 'Vencido', 'red'),
                                        (self.devuelto, 'devuelto', 'Devuelto', 'secondary')):
            with self.subTest(p=str(p)):
                self.assertEqual((p.estado, p.get_estado_display(), p.color_estado()), (estado, texto, color))
                self.assertEqual(Prestamo.objects.con_estado().get(pk=p.pk).estado_calculado, estado)

    def test_las_consultas(self):
        todos = Prestamo.objects.all()
        self.assertEqual(set(todos.por_devolver()), {self.sin_fecha, self.hasta_hoy, self.vencido})
        self.assertEqual(set(todos.vencidos()), {self.vencido})
        self.assertEqual(set(todos.en_curso()), {self.sin_fecha, self.hasta_hoy})
        self.assertEqual(set(todos.devueltos()), {self.devuelto})
        self.assertEqual(set(todos.de(self.d.lucia)), {self.sin_fecha, self.devuelto})
        self.assertEqual(set(todos.de(self.d.pc)), {self.sin_fecha})
        self.assertEqual(set(todos.de(self.d.monitor)), {self.vencido})
        with self.assertRaises(ValueError):
            todos.de(self.d.sede)

    def test_el_filtro_estado(self):
        for valor, esperado in (('', {self.sin_fecha, self.hasta_hoy, self.vencido, self.devuelto}),
                                ('por_devolver', {self.sin_fecha, self.hasta_hoy, self.vencido}),
                                ('en_curso', {self.sin_fecha, self.hasta_hoy}), ('vencido', {self.vencido}),
                                ('devuelto', {self.devuelto})):
            with self.subTest(valor=valor):
                self.assertEqual(set(self.abre(f'{LISTA}?estado={valor}').context['table'].data), esperado)

    def test_la_columna_estado_se_ordena(self):
        filas = list(self.abre(f'{LISTA}?sort=estado').context['table'].data)
        self.assertEqual([p.estado for p in filas], ['devuelto', 'en_curso', 'en_curso', 'vencido'])
        self.abre(f'{LISTA}?sort=-lo_prestado')

    def test_ficha_con_el_estado_en_el_subtitulo(self):
        r = self.abre(self.vencido.get_absolute_url())
        self.assertContains(r, '<span class="badge bg-red-lt">Vencido</span>', html=True)
        self.assertContains(r, f'la devolución estaba prevista el {dias(-1):%d/%m/%Y}')
        r = self.abre(self.devuelto.get_absolute_url())
        self.assertContains(r, f'Del {dias(-10):%d/%m/%Y} al {dias(-2):%d/%m/%Y}')


class SinSolapes(ConPrestamos):
    def test_dos_sin_devolver_de_la_misma_cosa(self):
        self.presta(desde=dias(-5))
        otro = Prestamo(maquina=self.d.pc, persona=self.d.inigo)
        errores = self.error(otro)
        self.assertEqual(list(errores), ['maquina'])
        self.assertIn(f'a «lucia.pruebas · Lucía Pruebas» desde el {dias(-5):%d/%m/%Y}, sin devolver',
                      errores['maquina'][0])
        # y la base no lo deja aunque no pase por las comprobaciones
        with self.assertRaises(IntegrityError), transaction.atomic():
            Prestamo.objects.create(maquina=self.d.pc, persona=self.d.inigo)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Prestamo.objects.create(periferico=self.presta(self.d.monitor).periferico, persona=self.d.inigo)

    def test_periodos_que_se_solapan(self):
        self.presta(desde=dias(-30), devuelto_el=dias(-10))
        for desde, devuelto, solapa in ((dias(-20), None, True), (dias(-10), None, False),
                                        (dias(-40), dias(-30), False), (dias(-40), dias(-29), True),
                                        (dias(-40), None, True), (dias(-25), dias(-15), True),
                                        (dias(-20), dias(-20), False)):     # devuelto el mismo día: vacío
            with self.subTest(desde=desde, devuelto=devuelto):
                p = Prestamo(maquina=self.d.pc, persona=self.d.inigo, desde=desde, devuelto_el=devuelto)
                errores = self.error(p)
                self.assertEqual('maquina' in errores, solapa, errores)
                if solapa:
                    self.assertIn(f'del {dias(-30):%d/%m/%Y} al {dias(-10):%d/%m/%Y}', errores['maquina'][0])

    def test_la_misma_persona_el_mismo_dia(self):
        self.presta(desde=dias(-3), devuelto_el=dias(-3))      # devuelto el mismo día
        errores = self.error(Prestamo(maquina=self.d.pc, persona=self.d.lucia, desde=dias(-3)))
        self.assertEqual(errores, {'__all__': ['Esa persona ya tiene un préstamo de esa máquina que empieza el mismo '
                                               'día: cámbialo o bórralo.']})
        self.assertEqual(self.error(Prestamo(maquina=self.d.pc, persona=self.d.inigo, desde=dias(-3))), {})

    def test_otra_cosa_no_cuenta(self):
        self.presta()
        self.assertEqual(self.error(Prestamo(maquina=self.otro_pc, persona=self.d.lucia)), {})


class LoPrestadoNoCambia(ConPrestamos):
    def test_su_dueno_sigue_siendo_su_dueno(self):
        """Ni el responsable ni el usuario de lo prestado cambian: la fila de la máquina y la del
        periférico quedan igual al prestarlos y al devolverlos."""
        cosas = [(Maquina, self.d.pc), (Periferico, self.d.monitor)]
        antes = [m.objects.filter(pk=o.pk).values().get() for m, o in cosas]
        for _, cosa in cosas:
            self.presta(cosa, self.d.inigo, desde=dias(-2)).devuelve()
        self.assertEqual([m.objects.filter(pk=o.pk).values().get() for m, o in cosas], antes)


class LoQueDejaDePrestarse(ConPrestamos):
    def test_se_edita_y_se_devuelve_igual(self):
        p = self.presta(desde=dias(-3))
        self.d.pc.categoria = self.d.categorias['Hipervisor']
        self.d.pc.save()
        p.refresh_from_db()
        p.notas = 'Con el cargador'
        self.assertEqual(self.error(p), {})
        # por la web, con lo que ya tiene en el desplegable (y su aviso)
        r = self.abre(url_de(Prestamo, 'editar', p.pk))
        campo = r.context['form'].fields['maquina']
        self.assertIn(self.d.pc, campo.queryset)
        self.assertIn('«OFICINAPC042» ya no se presta', campo.help_text)
        r = self.client.post(url_de(Prestamo, 'editar', p.pk), {
            'maquina': self.d.pc.pk, 'persona': self.d.lucia.pk, 'desde': f'{dias(-3):%Y-%m-%d}',
            'notas': 'Con el cargador'})
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        self.assertTrue(p.devuelve())
        # pero cambiar lo prestado por algo que no se presta, no
        p.maquina = self.d.esxi
        self.assertEqual(list(self.error(p)), ['maquina'])

    def test_retirada_despues_tambien(self):
        p = self.presta(desde=dias(-3))
        contexto, estado = retirada()
        with contexto:
            Maquina.objects.filter(pk=self.d.pc.pk).update(estado=estado)
            p.refresh_from_db()
            self.assertEqual(self.error(p), {})
            self.assertIn(self.d.pc, self.abre(url_de(Prestamo, 'editar', p.pk)).context['form']
                          .fields['maquina'].queryset)
            self.assertTrue(p.devuelve())


class Devolver(ConPrestamos):
    def test_hoy(self):
        p = self.presta(desde=dias(-3), devolucion_prevista=dias(-1))
        self.assertTrue(p.devuelve())
        p.refresh_from_db()
        self.assertEqual((p.devuelto_el, p.estado), (HOY, 'devuelto'))

    def test_si_empieza_mas_adelante_su_desde(self):
        p = self.presta(desde=dias(5))
        self.assertTrue(p.devuelve())
        self.assertEqual(Prestamo.objects.get(pk=p.pk).devuelto_el, dias(5))

    def test_ya_devuelto_no_cambia(self):
        p = self.presta(desde=dias(-10), devuelto_el=dias(-4))
        self.assertFalse(p.devuelve())
        self.assertEqual(Prestamo.objects.get(pk=p.pk).devuelto_el, dias(-4))


class Formulario(ConPrestamos):
    def test_los_desplegables_solo_con_lo_que_se_presta(self):
        retirado = self.periferico(num_serie='MON-RET-01', estado='retirado')
        suelta = Maquina.objects.create(nombre='SIN-CATEGORIA-02')
        se_fue = Contacto.objects.create(nombre='Persona que se fue', login='se.fue', activo=False)
        form = self.abre(url_de(Prestamo, 'nuevo')).context['form']
        maquinas = set(form.fields['maquina'].queryset)
        self.assertIn(self.d.pc, maquinas)
        self.assertIn(self.otro_pc, maquinas)
        self.assertFalse({self.d.esxi, self.d.vm, suelta} & maquinas)
        self.assertEqual(set(form.fields['periferico'].queryset), {self.d.monitor, self.d.camara})
        self.assertNotIn(retirado, form.fields['periferico'].queryset)
        self.assertNotIn(se_fue, form.fields['persona'].queryset)
        r = self.client.post(url_de(Prestamo, 'nuevo'), {'maquina': self.d.esxi.pk, 'persona': self.d.lucia.pk,
                                                          'desde': f'{HOY:%Y-%m-%d}'})
        self.assertEqual(r.context['form'].errors['maquina'],
                         ['Esa opción no se puede elegir: no se presta, está retirada o no existe.'])
        self.assertFalse(Prestamo.objects.exists())

    def test_sin_las_retiradas(self):
        contexto, estado = retirada()
        with contexto:
            vieja = Maquina.objects.create(nombre='OFICINAPC002', categoria=self.sobremesa, estado=estado)
            self.assertNotIn(vieja, PrestamoFormulario().fields['maquina'].queryset)
            self.assertIn(self.d.pc, PrestamoFormulario().fields['maquina'].queryset)

    def test_se_presta_desde_la_web(self):
        r = self.client.post(url_de(Prestamo, 'nuevo'), {
            'periferico': self.d.camara.pk, 'persona': self.d.inigo.pk, 'desde': f'{dias(-1):%Y-%m-%d}',
            'devolucion_prevista': f'{dias(6):%Y-%m-%d}', 'notas': 'Para la reunión de los jueves'})
        p = Prestamo.objects.get()
        self.assertRedirects(r, p.get_absolute_url())
        self.assertEqual((p.periferico, p.persona, p.desde, p.devolucion_prevista, p.estado),
                         (self.d.camara, self.d.inigo, dias(-1), dias(6), 'en_curso'))
        # sin ninguno de los dos, el error en su campo
        r = self.client.post(url_de(Prestamo, 'nuevo'), {'persona': self.d.inigo.pk, 'desde': f'{HOY:%Y-%m-%d}'})
        self.assertEqual(r.context['form'].errors['maquina'], ['Elige una máquina o un periférico: uno de los dos.'])

    def test_tal_cual_entra_aunque_no_se_preste(self):
        """importa_global carga lo que ya estaba en la base, aunque hoy no se pudiera prestar."""
        datos = {'maquina': self.d.esxi.pk, 'persona': self.d.lucia.pk, 'desde': f'{dias(-30):%Y-%m-%d}',
                 'devuelto_el': f'{dias(-20):%Y-%m-%d}'}
        self.assertFalse(PrestamoFormulario(data=datos).is_valid())
        form = tal_cual(PrestamoFormulario)(data=datos)
        with sin_comprobar():
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
        self.assertEqual(Prestamo.objects.get().maquina, self.d.esxi)


class Borrar(ConPrestamos):
    def test_no_se_borra_lo_que_tiene_prestamos(self):
        self.presta(desde=dias(-10), devuelto_el=dias(-5))
        prestamo = self.presta(self.d.monitor, self.d.inigo)
        for obj in (self.d.pc, self.d.monitor, self.d.lucia, self.d.inigo):
            with self.subTest(obj=str(obj)), self.assertRaises(ProtectedError), transaction.atomic():
                obj.delete()
        r = self.client.post(url_de(Maquina, 'borrar', self.d.pc.pk), follow=True)
        self.assertContains(r, 'No se puede borrar: lo usan ')
        self.assertContains(r, 'Préstamo «OFICINAPC042 → lucia.pruebas · Lucía Pruebas»')
        self.assertTrue(Maquina.objects.filter(pk=self.d.pc.pk).exists())
        # el préstamo sí, y lo que prestaba se queda
        self.client.post(url_de(Prestamo, 'borrar', prestamo.pk))
        self.assertFalse(Prestamo.objects.filter(pk=prestamo.pk).exists())
        self.assertTrue(Periferico.objects.filter(pk=self.d.monitor.pk).exists())

    def test_la_cuenta_que_lo_entrego_si(self):
        cuenta = get_user_model().objects.create_user('entrega', '', None)
        p = self.presta(entregado_por=cuenta)
        cuenta.delete()
        p.refresh_from_db()
        self.assertIsNone(p.entregado_por)


class Paginas(ConPrestamos):
    def test_lista_filtros_y_busqueda(self):
        d = self.d
        Contacto.objects.filter(pk=d.inigo.pk).update(codigo='EMP-0007')
        del_pc = self.presta(desde=dias(-3), notas='Con su funda')
        de_la_camara = self.presta(d.camara, d.inigo)
        r = self.abre(LISTA)
        self.assertContains(r, 'OFICINAPC042')
        self.assertContains(r, d.camara.get_absolute_url())
        for consulta, esperado in ((f'maquina={d.pc.pk}', {del_pc}), (f'periferico={d.camara.pk}', {de_la_camara}),
                                   (f'persona={d.inigo.pk}', {de_la_camara}), ('q=funda', {del_pc}),
                                   ('q=CAM-0077', {de_la_camara}), ('q=lucia.pruebas@example', {del_pc}),
                                   ('q=emp-0007', {de_la_camara}), ('q=Inigo', {de_la_camara})):
            with self.subTest(consulta=consulta):
                self.assertEqual(set(self.abre(f'{LISTA}?{consulta}').context['table'].data), esperado)
        r = self.abre(f'{LISTA}?persona={d.inigo.pk}')
        self.assertEqual(r.context['filter'].chips()[0]['texto'], 'Persona: inigo.ejemplo · Íñigo Ejemplo')
        self.assertIn(f'persona={d.inigo.pk}', r.context['url_nuevo'])     # «Añadir» ya la trae
        self.assertEqual(self.abre(r.context['url_nuevo']).context['form'].initial['persona'], str(d.inigo.pk))

    def test_ficha_e_historial(self):
        p = self.presta(desde=dias(-3), notas='Con su funda')
        p.notas = 'Con su funda y el cargador'
        p.save()
        self.assertEqual(PrestamoEvent.objects.filter(pgh_obj_id=p.pk).count(), 2)
        r = self.abre(p.get_absolute_url())
        datos = {c['etiqueta']: c['valor'] for c in r.context['campos']}
        self.assertIn(self.d.pc.get_absolute_url(), datos['Máquina'])
        self.assertIn(self.d.lucia.get_absolute_url(), datos['Persona'])
        self.assertEqual(datos['Desde'], f'{dias(-3):%d/%m/%Y}')
        self.assertContains(r, '<span class="badge bg-azure-lt">En curso</span>', html=True)
        self.assertContains(self.abre(url_de(Prestamo, 'historial', p.pk)), 'Con su funda y el cargador')

    def test_entregado_por_con_su_persona(self):
        """La ficha enseña la persona de la cuenta que lo entregó; si la cuenta no tiene persona, su usuario."""
        cuenta = get_user_model().objects.create_user('inigo.ejemplo', '', None)
        Contacto.objects.filter(pk=self.d.inigo.pk).update(cuenta=cuenta)
        sin_persona = get_user_model().objects.create_user('becario', '', None)
        for quien, esperado in ((cuenta, f'<a href="{self.d.inigo.get_absolute_url()}">inigo.ejemplo · Íñigo '
                                         'Ejemplo</a>'), (sin_persona, 'becario')):
            with self.subTest(quien=quien.username):
                Prestamo.objects.all().delete()
                p = self.presta(entregado_por=quien)
                datos = {c['etiqueta']: c['valor'] for c in self.abre(p.get_absolute_url()).context['campos']}
                self.assertEqual(str(datos['Entregado por']), esperado)
        # es una columna de la plantilla (base_fields), pero en la web no se ve ni se cambia
        self.assertNotIn('entregado_por', PrestamoFormulario().fields)

    def test_relacionado_de_la_maquina_el_periferico_y_la_persona(self):
        self.presta(desde=dias(-10), devuelto_el=dias(-5))
        self.presta(desde=dias(-3))
        self.presta(self.d.monitor, self.d.inigo)
        for obj, campo, n in ((self.d.pc, 'maquina', 2), (self.d.monitor, 'periferico', 1),
                              (self.d.lucia, 'persona', 2)):
            with self.subTest(obj=str(obj)):
                tarjeta = next(t for t in self.abre(obj.get_absolute_url()).context['relacionados']
                               if t['url'] and t['url'].startswith(LISTA))
                self.assertEqual((tarjeta['texto'], tarjeta['n'], tarjeta['url']),
                                 ('Préstamos', n, f'{LISTA}?{campo}={obj.pk}'))
                self.assertEqual(len(self.abre(tarjeta['url']).context['table'].data), n)

    def test_el_menu(self):
        r = self.abre(f'{LISTA}?estado=vencido')
        personas = next(s for s in r.context['menu'] if s['titulo'] == 'Personas')
        entradas = {e['texto']: e['url'] for e in personas['entradas']}
        self.assertEqual([entradas[t] for t in ('Préstamos', 'Por devolver', 'Vencidos')],
                         [LISTA, f'{LISTA}?estado=por_devolver', f'{LISTA}?estado=vencido'])
        self.assertEqual(r.context['menu_url_activa'], f'{LISTA}?estado=vencido')


class Permisos(ConPrestamos):
    def test_lo_ven_los_dos_y_solo_uso_diario_lo_cambia(self):
        p = self.presta(desde=dias(-3))
        datos = {'maquina': self.otro_pc.pk, 'persona': self.d.inigo.pk, 'desde': f'{HOY:%Y-%m-%d}'}
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        for url in (LISTA, p.get_absolute_url(), url_de(Prestamo, 'historial', p.pk)):
            self.abre(url)
        for url in (url_de(Prestamo, 'nuevo'), url_de(Prestamo, 'editar', p.pk), url_de(Prestamo, 'borrar', p.pk)):
            self.abre(url, codigo=403)
            self.assertEqual(self.client.post(url, datos).status_code, 403)
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.assertEqual(self.client.post(url_de(Prestamo, 'nuevo'), datos).status_code, 302)
        nuevo = Prestamo.objects.get(maquina=self.otro_pc)
        self.assertEqual(self.client.post(url_de(Prestamo, 'editar', nuevo.pk), {**datos, 'notas': 'x'}).status_code,
                         302)
        self.assertEqual(self.client.post(url_de(Prestamo, 'borrar', nuevo.pk)).status_code, 302)
        self.assertEqual(list(Prestamo.objects.all()), [p])


class Rendimiento(ConsultasFijas):
    def crea(self, desde, cuantas):
        """Préstamos de máquinas y de periféricos, en curso, vencidos y devueltos, a personas distintas."""
        d = self.d
        cuenta = get_user_model().objects.get(username='admin')
        for i in range(desde, desde + cuantas):
            persona = Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}')
            if i % 2:
                cosa = {'periferico': Periferico.objects.create(tipo=d.monitor.tipo, modelo=d.modelo_monitor,
                                                                num_inventario=f'MON-P{i:04}')}
            else:
                cosa = {'maquina': Maquina.objects.create(nombre=f'PRESTAMO-PC-{i:04}',
                                                          categoria=d.categorias['Sobremesa'])}
            Prestamo.objects.create(**cosa, persona=persona, desde=dias(-10), devolucion_prevista=dias(i % 3 - 1),
                                    devuelto_el=dias(-1) if i % 3 == 0 else None, entregado_por=cuenta)
            Prestamo.objects.create(maquina=d.pc, persona=persona, desde=dias(-100 - 2 * i),
                                    devuelto_el=dias(-99 - 2 * i))

    def test_con_1_y_con_20(self):
        primero = None

        def crea(desde, cuantas):
            nonlocal primero
            self.crea(desde, cuantas)
            primero = primero or Prestamo.objects.order_by('pk').first()

        urls = [LISTA, f'{LISTA}?estado=vencido', f'{LISTA}?sort=estado', f'{LISTA}?sort=lo_prestado',
                f'{LISTA}?q=persona', f'{LISTA}?maquina={self.d.pc.pk}']
        crea(0, 1)
        antes = {url: self.consultas(url) for url in urls}
        ficha = self.consultas(primero.get_absolute_url())
        pc = self.consultas(self.d.pc.get_absolute_url())
        crea(1, 19)
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.consultas(url), antes[url], f'{url}: las consultas crecen con las filas')
        self.assertEqual(self.consultas(primero.get_absolute_url()), ficha)
        self.assertEqual(self.consultas(self.d.pc.get_absolute_url()), pc)
