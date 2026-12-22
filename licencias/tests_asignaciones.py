"""
Pruebas de las asignaciones de licencias con periodo: Hasta (vacía =
vigente), varios periodos de la misma persona o máquina sin solaparse, las vigentes en los puestos usados y en las
pestañas, el filtro «Vigencia», Liberar (Hasta = hoy, o su Desde si empieza más tarde), la ficha de la licencia («La
tuvieron antes»), «Persona» en lo que se ve, el desplegable de personas sin las que ya no están y la plantilla
escrita «Asignaciones de licencias» (la licencia por producto y contrato, una persona o una máquina, cuándo «ya
está»), con las 54 de los datos de ejemplo exportadas y vueltas a importar. Licencias y fabricantes inventados
(«Suite ofimática E3», «Acme»).
"""
import csv
import io
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aplicaciones.tests_software_importar import ConImportar
from importacion import excel, exportar
from importacion.plantillas import POR_CLAVE
from importacion.reglas import LicenciaNueva, Pendiente, orden
from importacion.tests import excel_con
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from personas.models import Contacto
from ubicaciones.tests_sedes import sin_ids

from .models import AsignacionLicencia, AsignacionLicenciaEvent, Licencia

HOY = timezone.localdate()
LISTA = reverse('licencias:asignacionlicencia_lista')


def dias(n):
    return HOY + timedelta(days=n)


def titulo(campo):
    """El título de una columna de la plantilla (las pruebas la buscan por él, no por su posición)."""
    return next(c.titulo for c in POR_CLAVE['asignaciones-de-licencias'].columnas if c.campo == campo)


def cabecera(*campos):
    return [titulo(c) for c in campos]


def de(plantilla, *campos):
    """Los títulos de esas columnas de otra plantilla."""
    return [next(c.titulo for c in plantilla.columnas if c.campo == campo) for campo in campos]


class ConSuite(PruebaWeb):
    """Una licencia inventada de 2 puestos sin asignar, para no depender de las de nucleo.pruebas."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.suite = Licencia.objects.create(producto='Suite ofimática E3', puestos=2, contrato='EXP-2026-0201')

    def asigna(self, desde=None, hasta=None, **destino):
        return AsignacionLicencia.objects.create(licencia=self.suite, desde=desde or HOY, hasta=hasta,
                                                 **(destino or {'contacto': self.d.lucia}))


class Periodos(ConSuite):
    def test_hasta_vacia_es_vigente(self):
        a = self.asigna()
        self.assertIsNone(a.hasta)
        self.assertTrue(a.vigente)
        self.assertEqual(a.periodo(), f'desde el {HOY:%d/%m/%Y}')

    def test_dos_periodos_de_la_misma_persona(self):
        antes = self.asigna(desde=dias(-400), hasta=dias(-300))
        antes.full_clean()
        ahora = self.asigna(desde=dias(-10))
        ahora.full_clean()
        self.assertEqual(list(self.suite.asignaciones.vigentes()), [ahora])
        self.assertEqual(list(self.suite.asignaciones.terminadas()), [antes])
        # el que acaba un día y el que empieza ese mismo día no se solapan (Hasta es el día en que deja de tenerla)
        AsignacionLicencia(licencia=self.suite, contacto=self.d.lucia, desde=dias(-300), hasta=dias(-10)).full_clean()

    def test_no_se_solapan(self):
        d = self.d
        self.asigna(desde=dias(-400), hasta=dias(-300))
        self.asigna(desde=dias(-100), maquina=d.pc)
        casos = {
            'dentro de una terminada': (dias(-350), dias(-320), {'contacto': d.lucia},
                                        f'Esa persona ya tiene esta licencia del {dias(-400):%d/%m/%Y} al '
                                        f'{dias(-300):%d/%m/%Y}: los periodos no se pueden solapar.'),
            'sin fin, empezando antes de que acabe la otra': (dias(-310), None, {'contacto': d.lucia},
                                                              'Esa persona ya tiene esta licencia del'),
            'terminada que pisa la que no tiene fin': (dias(-200), dias(-50), {'maquina': d.pc},
                                                       f'Esa máquina ya tiene esta licencia desde el '
                                                       f'{dias(-100):%d/%m/%Y}: los periodos'),
        }
        for caso, (desde, hasta, destino, mensaje) in casos.items():
            with self.subTest(caso), self.assertRaisesMessage(ValidationError, mensaje):
                AsignacionLicencia(licencia=self.suite, desde=desde, hasta=hasta, **destino).full_clean()
        # otra persona, u otra licencia, sí
        AsignacionLicencia(licencia=self.suite, contacto=d.inigo, desde=dias(-350), hasta=dias(-320)).full_clean()
        AsignacionLicencia(licencia=d.licencia_perpetua, contacto=d.lucia, desde=dias(-350)).full_clean()

    def test_dos_sin_fin_y_las_fechas(self):
        self.asigna()
        with self.assertRaisesMessage(ValidationError, 'Esa persona ya tiene esta licencia.'):
            AsignacionLicencia(licencia=self.suite, contacto=self.d.lucia, desde=dias(-5)).full_clean()
        with self.assertRaisesMessage(ValidationError, 'Termina antes de empezar.'):
            AsignacionLicencia(licencia=self.suite, maquina=self.d.pc, desde=HOY, hasta=dias(-1)).full_clean()
        AsignacionLicencia(licencia=self.suite, maquina=self.d.pc, desde=HOY, hasta=HOY).full_clean()

    def test_no_empiezan_el_mismo_dia(self):
        """Al importar, una asignación se reconoce por su licencia, su persona o máquina y su Desde: ni un periodo
        vacío (liberada antes de empezar) comparte Desde con otro de la misma licencia y el mismo destino (antes,
        exportados, no se podían volver a importar: «Repetida en el fichero»)."""
        d = self.d
        vacia = self.asigna(desde=dias(10))
        vacia.libera()
        self.assertEqual((vacia.desde, vacia.hasta), (dias(10), dias(10)))
        mensaje = (f'Esa persona ya tiene esta licencia del {dias(10):%d/%m/%Y} al {dias(10):%d/%m/%Y}: dos periodos '
                   'no pueden empezar el mismo día (si ese fue un error, cámbialo o bórralo).')
        for hasta in (dias(10), None, dias(40)):
            with self.subTest(hasta=hasta), self.assertRaisesMessage(ValidationError, mensaje):
                AsignacionLicencia(licencia=self.suite, contacto=d.lucia, desde=dias(10), hasta=hasta).full_clean()
        # y al revés: uno vacío el día en que empieza otro
        self.asigna(desde=dias(-30), maquina=d.pc)
        with self.assertRaisesMessage(ValidationError, f'Esa máquina ya tiene esta licencia desde el '
                                                       f'{dias(-30):%d/%m/%Y}: dos periodos no pueden empezar'):
            AsignacionLicencia(licencia=self.suite, maquina=d.pc, desde=dias(-30), hasta=dias(-30)).full_clean()
        # otro día, sí; y la misma, al editarla
        AsignacionLicencia(licencia=self.suite, contacto=d.lucia, desde=dias(11)).full_clean()
        vacia.full_clean()

    def test_formulario(self):
        d = self.d
        self.asigna(desde=dias(-400), hasta=dias(-300))
        url = url_de(AsignacionLicencia, 'nuevo')
        r = self.client.post(url, {'licencia': self.suite.pk, 'desde': f'{dias(-350):%Y-%m-%d}', 'contacto': d.lucia.pk})
        self.assertContains(r, 'los periodos no se pueden solapar')
        r = self.client.post(url, {'licencia': self.suite.pk, 'desde': f'{dias(-30):%Y-%m-%d}',
                                   'hasta': f'{dias(-31):%Y-%m-%d}', 'contacto': d.lucia.pk})
        self.assertContains(r, 'Termina antes de empezar.')
        r = self.client.post(url, {'licencia': self.suite.pk, 'desde': f'{dias(-30):%Y-%m-%d}', 'contacto': d.lucia.pk})
        self.assertEqual(r.status_code, 302)
        r = self.abre(url)
        self.assertEqual([c.name for g in r.context['form'].bloques() for c in g['campos']][:5],
                         ['licencia', 'desde', 'hasta', 'contacto', 'maquina'])
        self.assertEqual(r.context['form'].fields['contacto'].label, 'Persona')
        self.assertContains(r, 'Asignada a (una persona o una máquina)')

    def test_el_desplegable_no_ofrece_a_quien_ya_no_esta(self):
        d = self.d
        con_inigo = self.asigna(contacto=d.inigo)
        Contacto.objects.filter(pk=d.inigo.pk).update(activo=False)        # se ha ido (Contacto.RETIRADOS)
        campo = self.abre(url_de(AsignacionLicencia, 'nuevo')).context['form'].fields['contacto']
        self.assertNotIn(d.inigo, campo.queryset)
        self.assertIn(d.lucia, campo.queryset)
        self.assertEqual(list(campo.queryset), sorted(campo.queryset, key=lambda c: (c.login or '', c.nombre)))
        # en la que ya lo tiene, se sigue ofreciendo
        campo = self.abre(url_de(AsignacionLicencia, 'editar', con_inigo.pk)).context['form'].fields['contacto']
        self.assertIn(d.inigo, campo.queryset)


class Vigentes(ConSuite):
    def test_que_cuenta_como_vigente(self):
        d = self.d
        casos = {'sin hasta': (None, True), 'hasta mañana': (dias(1), True), 'hasta hoy': (HOY, False),
                 'hasta ayer': (dias(-1), False)}
        for caso, (hasta, vigente) in casos.items():
            with self.subTest(caso):
                a = self.asigna(desde=dias(-30), hasta=hasta, maquina=Maquina.objects.create(nombre=f'PC {caso}'))
                self.assertEqual(a.vigente, vigente)
                self.assertEqual(AsignacionLicencia.objects.vigentes().filter(pk=a.pk).exists(), vigente)
                self.assertEqual(AsignacionLicencia.objects.terminadas().filter(pk=a.pk).exists(), not vigente)
        # la que empieza más adelante ya ocupa su puesto; liberada antes de empezar (Hasta = Desde), ya no
        futura = self.asigna(desde=dias(10), contacto=d.inigo)
        self.assertTrue(futura.vigente)
        self.assertIn(futura, AsignacionLicencia.objects.vigentes())
        futura.hasta = futura.desde
        futura.save()
        self.assertFalse(futura.vigente)
        self.assertIn(futura, AsignacionLicencia.objects.terminadas())
        self.assertNotIn(futura, AsignacionLicencia.objects.vigentes())

    def test_puestos_usados(self):
        d = self.d
        self.asigna(desde=dias(-400), hasta=dias(-300))
        self.asigna(desde=dias(-400), hasta=dias(-300), maquina=d.pc)
        self.asigna(desde=dias(-200), hasta=dias(-100), maquina=d.pc)
        self.assertEqual((self.suite.usados(), self.suite.pasada()), (0, False))
        self.asigna(maquina=d.pc)
        self.asigna(contacto=d.inigo)
        self.asigna(maquina=d.vm, hasta=dias(5))
        suite = Licencia.objects.get(pk=self.suite.pk)
        self.assertEqual((suite.usados(), suite.pasada()), (3, True))           # 3 vigentes para 2 puestos
        # en la lista, con las vigentes ya leídas (el PREFETCH)
        r = self.abre(url_de(Licencia, 'lista') + '?q=suite')
        fila = next(x for x in r.context['table'].data if x.pk == self.suite.pk)
        self.assertEqual(len(fila.vigentes), 3)
        self.assertContains(r, '3 de 2')

    def test_pestanas(self):
        d = self.d
        self.asigna(desde=dias(-400), hasta=dias(-300))
        self.asigna(desde=dias(-400), hasta=dias(-300), maquina=d.pc)
        pestanas = {p[0]: p for p in d.lucia.pestanas_extra()}
        # Lucía: la licencia_pronto de nucleo.pruebas (vigente) y la terminada de la suite, que no cuenta
        self.assertEqual(pestanas['licencias'][2:], (f'{LISTA}?contacto={d.lucia.pk}&vigencia=vigentes', 1))
        pestanas = {p[0]: p for p in d.pc.pestanas_extra()}
        self.assertEqual(pestanas['licencias'][2:], (f'{LISTA}?maquina={d.pc.pk}&vigencia=vigentes', 1))
        pestanas = {p[0]: p for p in self.suite.pestanas_extra()}
        self.assertEqual(pestanas['asignaciones'][2:], (f'{LISTA}?licencia={self.suite.pk}&vigencia=vigentes', 0))
        # y enlazan a la lista de las vigentes
        r = self.abre(f'{LISTA}?contacto={d.lucia.pk}&vigencia=vigentes')
        self.assertEqual(list(r.context['table'].data), [d.asig_licencia])

    def test_filtro_vigencia(self):
        d = self.d
        terminada = self.asigna(desde=dias(-400), hasta=dias(-300))
        vigente = self.asigna(maquina=d.pc, hasta=dias(30))

        def filtra(filtro):
            return set(self.abre(f'{LISTA}?licencia={self.suite.pk}{filtro}').context['filter'].qs)
        self.assertEqual(filtra('&vigencia=vigentes'), {vigente})
        self.assertEqual(filtra('&vigencia=terminadas'), {terminada})
        self.assertEqual(filtra(''), {vigente, terminada})
        r = self.abre(f'{LISTA}?licencia={self.suite.pk}')
        self.assertEqual(r.context['filter'].form.fields['vigencia'].label, 'Vigencia')
        self.assertContains(r, 'Terminada')
        self.assertContains(r, 'Vigente')
        # y el filtro sirve para exportar lo que se ve
        r = self.client.get(reverse('licencias:asignacionlicencia_exportar')
                            + f'?licencia={self.suite.pk}&vigencia=terminadas&formato=csv')
        filas = list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))
        self.assertEqual([f['Hasta'] for f in filas], [f'{dias(-300):%d/%m/%Y}'])

    def test_persona_en_lo_que_se_ve(self):
        d = self.d
        r = self.abre(f'{LISTA}?contacto={d.lucia.pk}')
        self.assertEqual([c['texto'] for c in r.context['filter'].chips()], [f'Persona: {d.lucia}'])
        opciones = dict(r.context['filter'].form.fields['destino'].choices)
        self.assertEqual((opciones['usuario'], opciones['']), ('Personas', 'Personas y máquinas'))
        self.assertEqual(AsignacionLicencia._meta.get_field('contacto').verbose_name, 'persona')


class Liberar(ConSuite):
    def libera(self, asignacion, volver=None, codigo=302):
        datos = {'volver': volver} if volver else {}
        r = self.client.post(reverse('licencias:asignacionlicencia_liberar', args=[asignacion.pk]), datos)
        self.assertEqual(r.status_code, codigo)
        asignacion.refresh_from_db()
        return r

    def test_pone_hasta_hoy_y_no_la_borra(self):
        a = self.asigna(desde=dias(-30))
        fotos = AsignacionLicenciaEvent.objects.filter(pgh_obj_id=a.pk).count()
        r = self.libera(a)
        self.assertRedirects(r, self.suite.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual((a.hasta, a.vigente), (HOY, False))
        self.assertEqual(self.suite.usados(), 0)
        # es un cambio, no un borrado: queda en su historial
        self.assertEqual(AsignacionLicenciaEvent.objects.filter(pgh_obj_id=a.pk).count(), fotos + 1)
        self.assertContains(self.client.get(r['Location']), 'ya no tiene')
        # otra vez: ya estaba terminada, no cambia
        self.libera(a)
        self.assertEqual(a.hasta, HOY)

    def test_la_que_empieza_mas_adelante(self):
        a = self.asigna(desde=dias(10))
        self.libera(a, volver=LISTA)
        self.assertEqual(a.hasta, dias(10))
        self.assertFalse(a.vigente)
        # otra desde ese mismo día, no: se cambia esa, o se borra si fue un error
        r = self.client.post(url_de(AsignacionLicencia, 'nuevo'), {'licencia': self.suite.pk, 'contacto': self.d.lucia.pk,
                                                                  'desde': f'{dias(10):%Y-%m-%d}'})
        self.assertContains(r, 'dos periodos no pueden empezar el mismo día')
        self.assertEqual(self.suite.asignaciones.count(), 1)

    def test_la_que_acababa_mas_adelante(self):
        a = self.asigna(desde=dias(-30), hasta=dias(30))
        r = self.libera(a, volver=f'{LISTA}?licencia={self.suite.pk}')
        self.assertEqual(r['Location'], f'{LISTA}?licencia={self.suite.pk}')
        self.assertEqual(a.hasta, HOY)

    def test_solo_por_post_con_permiso_y_a_sitios_de_aqui(self):
        a = self.asigna(desde=dias(-30))
        url = reverse('licencias:asignacionlicencia_liberar', args=[a.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        r = self.libera(a, volver='https://otro.example.org/')
        self.assertEqual(r['Location'], self.suite.get_absolute_url())
        b = self.asigna(contacto=self.d.inigo)
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.libera(b, codigo=403)
        self.assertIsNone(b.hasta)
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.libera(b)
        self.assertEqual(b.hasta, HOY)

    def test_en_la_lista(self):
        vigente = self.asigna()
        terminada = self.asigna(desde=dias(-400), hasta=dias(-300))
        accion = reverse('licencias:asignacionlicencia_liberar', args=[vigente.pk])
        r = self.abre(f'{LISTA}?licencia={self.suite.pk}')
        self.assertContains(r, f'action="{accion}"')
        self.assertNotContains(r, reverse('licencias:asignacionlicencia_liberar', args=[terminada.pk]))
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertNotContains(self.abre(f'{LISTA}?licencia={self.suite.pk}'), accion)

    def test_borrar_sigue_para_corregir_errores(self):
        a = self.asigna()
        r = self.client.post(url_de(AsignacionLicencia, 'borrar', a.pk))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(AsignacionLicencia.objects.filter(pk=a.pk).exists())

    def test_una_persona_con_licencias_no_se_borra(self):
        """Ni con una terminada: borrarla se llevaba su histórico de licencias sin decir nada (PROTECT, como sus
        préstamos). La página dice cuál lo impide."""
        persona = Contacto.objects.create(nombre='Persona Que Se Va', login='persona.se.va')
        terminada = self.asigna(desde=dias(-400), hasta=dias(-300), contacto=persona)
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        r = self.client.post(url_de(Contacto, 'borrar', persona.pk), follow=True)
        self.assertContains(r, f'No se puede borrar: lo usan Asignación de licencia «{terminada}».')
        self.assertTrue(Contacto.objects.filter(pk=persona.pk).exists())
        self.assertTrue(AsignacionLicencia.objects.filter(pk=terminada.pk).exists())
        # sin ella, sí
        terminada.delete()
        r = self.client.post(url_de(Contacto, 'borrar', persona.pk), follow=True)
        self.assertContains(r, f'Se ha borrado «{persona}».')


class FichaDeLaLicencia(ConSuite):
    def test_asignada_a_y_la_tuvieron_antes(self):
        d = self.d
        vigente = self.asigna(desde=dias(-30), maquina=d.pc)
        antes = self.asigna(desde=dias(-400), hasta=dias(-300), contacto=d.inigo)
        r = self.abre(self.suite.get_absolute_url())
        self.assertEqual(list(r.context['object'].asignadas()), [vigente])
        self.assertEqual(list(r.context['object'].la_tuvieron_antes()), [antes])
        self.assertContains(r, '1 de 2 puestos')
        self.assertContains(r, 'La tuvieron antes')
        self.assertContains(r, f'del {dias(-400):%d/%m/%Y} al {dias(-300):%d/%m/%Y}')
        # Liberar sustituye al botón que borraba
        self.assertContains(r, reverse('licencias:asignacionlicencia_liberar', args=[vigente.pk]))
        self.assertNotContains(r, url_de(AsignacionLicencia, 'borrar', vigente.pk))
        self.assertNotContains(r, reverse('licencias:asignacionlicencia_liberar', args=[antes.pk]))

    def test_sin_terminadas_no_sale_la_tarjeta(self):
        self.asigna()
        r = self.abre(self.suite.get_absolute_url())
        self.assertNotContains(r, 'La tuvieron antes')
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertNotContains(self.abre(self.suite.get_absolute_url()), 'asignacionlicencia_liberar')


class Rendimiento(ConsultasFijas):
    def crea(self, desde, cuantas):
        lic = self.d.licencia_perpetua
        for i in range(desde, desde + cuantas):
            persona = Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}')
            AsignacionLicencia.objects.create(licencia=lic, contacto=persona, desde=dias(-400), hasta=dias(-300))
            AsignacionLicencia.objects.create(licencia=lic, contacto=persona)

    def test_listas_y_ficha(self):
        lic = self.d.licencia_perpetua
        self.no_crecen([f'{LISTA}?vigencia=vigentes', f'{LISTA}?vigencia=terminadas', f'{LISTA}?sort=hasta',
                        lic.get_absolute_url(), url_de(Licencia, 'lista')], self.crea)


class Plantilla(ConImportar):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        crea = Licencia.objects.create
        cls.suite = crea(producto='Suite ofimática E3', puestos=1)
        cls.suite_contrato = crea(producto='Suite ofimática E3', contrato='EXP-2026-0201')
        cls.antivirus_1 = crea(producto='Antivirus Acme', contrato='EXP-2026-0301')
        cls.antivirus_2 = crea(producto='Antivirus Acme', contrato='EXP-2026-0302')
        cls.copias = crea(producto='Copias Acme', contrato='EXP-2026-0401')

    def asignaciones(self, campos, *filas):
        texto = ';'.join(cabecera(*campos)) + '\r\n' + ''.join(';'.join(f) + '\r\n' for f in filas)
        return self.csv(texto, 'asignaciones-de-licencias')

    def test_columnas_y_sitio(self):
        p = POR_CLAVE['asignaciones-de-licencias']
        self.assertEqual((p.hoja, p.seccion, p.menu, p.modelo),
                         ('Asignaciones de licencias', 'Licencias', 'Asignaciones', 'licencias.AsignacionLicencia'))
        self.assertEqual([(c.titulo, c.obligatoria) for c in p.columnas],
                         [('Licencia (producto)', True), ('Licencia (nº de contrato o referencia)', False),
                          ('Persona', False), ('Máquina', False), ('Desde', False), ('Hasta', False),
                          ('Notas', False), ('Comentarios', False)])
        self.assertEqual(self.abre(LISTA).context['importar'].clave, 'asignaciones-de-licencias')
        # después de las licencias, de las personas y de todas las máquinas
        claves = orden()
        posicion = claves.index('asignaciones-de-licencias')
        maquinas = [x.clave for x in POR_CLAVE.values() if x.modelo == 'maquinas.Maquina']
        self.assertTrue(all(claves.index(c) < posicion for c in ('licencias', 'personas', *maquinas)))
        # la lista desplegable de productos, cada uno una vez
        self.assertEqual(excel.listas()['producto_licencia'].count('Suite ofimática E3'), 1)

    def test_la_licencia_por_producto_y_contrato(self):
        campos = ('licencia', 'licencia_contrato', 'contacto')
        importacion, filas, r = self.asignaciones(
            campos,
            ['Suite ofimática E3', '', 'lucia.pruebas'],                # dos, una sin contrato: esa, con aviso
            ['suite ofimática e3', 'exp-2026-0201', 'lucia.pruebas'],   # la del contrato (sin mayúsculas)
            ['Antivirus Acme', '', 'lucia.pruebas'],                    # dos, las dos con contrato: error
            ['Antivirus Acme', 'EXP-2026-0302', 'lucia.pruebas'],
            ['Copias Acme', '', 'lucia.pruebas'],                       # una sola, con contrato: por su producto
            ['Antivirus Acme', 'EXP-2026-9999', 'inigo.ejemplo'],       # ese contrato no es de ninguna
            ['Producto que no está', '', 'inigo.ejemplo'])
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'error', 'nueva', 'nueva', 'error', 'error'])
        self.assertEqual(filas[0].avisos, ['Hay más licencias «Suite ofimática E3»: se usa la que no tiene contrato.'])
        self.assertEqual(filas[2].errores, ['Licencia (producto): hay varias licencias «Antivirus Acme»: escribe en '
                                            '«Licencia (nº de contrato o referencia)» «EXP-2026-0301» o «EXP-2026-0302»'])
        self.assertEqual(filas[5].errores, ['Licencia (producto): no existe la licencia «Antivirus Acme · '
                                            'EXP-2026-9999» (Licencias)'])
        self.assertEqual(filas[6].errores, ['Licencia (producto): no existe la licencia «Producto que no está» '
                                            '(Licencias)'])
        self.assertEqual(self.importa(importacion, r)['creadas'], 4)
        self.assertEqual(set(AsignacionLicencia.objects.filter(contacto=self.d.lucia).values_list('licencia', flat=True)),
                         {self.d.licencia_pronto.pk, self.suite.pk, self.suite_contrato.pk, self.antivirus_2.pk,
                          self.copias.pk})

    def test_una_persona_o_una_maquina(self):
        campos = ('licencia', 'contacto', 'maquina')
        _, filas, _ = self.asignaciones(campos, ['Copias Acme', 'lucia.pruebas', 'OFICINAPC042'],
                                        ['Copias Acme', '', ''], ['Copias Acme', '', 'OFICINAPC042'],
                                        ['Copias Acme', 'quien.no.esta', ''])
        self.assertEqual([f.estado for f in filas], ['error', 'error', 'nueva', 'error'])
        self.assertEqual(filas[0].errores, ['Máquina: una persona o una máquina, no las dos'])
        self.assertEqual(filas[1].errores, ['Persona: falta (una persona o una máquina)'])
        self.assertEqual(filas[3].errores, ['Persona: no hay ninguna persona con el login, el código o el correo '
                                            '«quien.no.esta» (Personas)'])

    def test_cuando_ya_esta(self):
        """Una vigente, si esa persona o máquina la tiene ahora (aunque empezara otro día); una terminada, si hay
        una de esa licencia y ese destino con el mismo Desde."""
        d = self.d
        AsignacionLicencia.objects.create(licencia=self.copias, contacto=d.lucia, desde=dias(-400), hasta=dias(-300))
        AsignacionLicencia.objects.create(licencia=self.copias, maquina=d.pc, desde=dias(-50))
        campos = ('licencia', 'contacto', 'maquina', 'desde', 'hasta')
        _, filas, _ = self.asignaciones(
            campos,
            ['Copias Acme', '', 'OFICINAPC042', f'{dias(-10):%d/%m/%Y}', ''],       # la tiene ahora: ya está
            ['Copias Acme', 'lucia.pruebas', '', f'{dias(-400):%d/%m/%Y}', f'{dias(-300):%d/%m/%Y}'],   # mismo Desde
            ['Copias Acme', 'lucia.pruebas', '', f'{dias(-400):%d/%m/%Y}', f'{dias(-350):%d/%m/%Y}'],   # mismo Desde
            ['Copias Acme', 'lucia.pruebas', '', f'{dias(-600):%d/%m/%Y}', f'{dias(-500):%d/%m/%Y}'],   # otro periodo
            ['Copias Acme', 'lucia.pruebas', '', f'{dias(-350):%d/%m/%Y}', f'{dias(-320):%d/%m/%Y}'],   # se solapa
            ['Copias Acme', 'lucia.pruebas', '', '', ''])                                # vigente: no la tiene ahora
        self.assertEqual([f.estado for f in filas], ['existe', 'existe', 'existe', 'nueva', 'error', 'nueva'])
        self.assertEqual([f.por for f in filas[:3]], ['esa máquina ya la tiene', 'la misma licencia, persona y Desde',
                                                      'la misma licencia, persona y Desde'])
        self.assertIn('los periodos no se pueden solapar', filas[4].errores[0])
        # la fila que ya está deja sus datos (el contrato del motor)
        self.assertEqual((filas[0].datos['maquina'], filas[0].datos['objeto'].desde), (d.pc, dias(-10)))
        self.assertEqual(filas[5].datos['objeto'].desde, HOY)                   # Desde vacía: hoy

    def test_repetida_en_el_fichero_y_los_puestos(self):
        campos = ('licencia', 'licencia_contrato', 'contacto', 'maquina')
        _, filas, _ = self.asignaciones(campos, ['Suite ofimática E3', '', 'inigo.ejemplo', ''],
                                        ['Suite ofimática E3', '', 'inigo.ejemplo', ''],
                                        ['Suite ofimática E3', '', '', 'OFICINAPC042'])
        self.assertEqual([f.estado for f in filas], ['nueva', 'error', 'nueva'])
        self.assertIn('Repetida en el fichero: la asignación (licencia, persona o máquina y Desde)', filas[1].errores[0])
        # 1 puesto: la segunda que entra se pasa
        self.assertEqual(filas[0].avisos, ['Hay más licencias «Suite ofimática E3»: se usa la que no tiene contrato.'])
        self.assertEqual(filas[2].avisos[-1], '«Suite ofimática E3» tiene 1 puesto y quedará asignada a 2: saldrá en rojo.')

    def test_lo_que_crean_otras_hojas_del_mismo_libro(self):
        licencias, usuarios = POR_CLAVE['licencias'], POR_CLAVE['personas']
        importacion, filas, r = self.revisa(excel_con({
            licencias.hoja: [de(licencias, 'producto', 'contrato', 'puestos'), ['Gestor Acme', 'EXP-1', '5'],
                             ['Gestor Acme', 'EXP-2', '1']],
            usuarios.hoja: [de(usuarios, 'nombre', 'login'), ['Persona Nueva', 'persona.nueva']],
            'Sobremesa': [['Nombre *'], ['PC-NUEVO-ASIG']],
            'Asignaciones de licencias': [cabecera('licencia', 'licencia_contrato', 'contacto', 'maquina'),
                                          ['Gestor Acme', 'exp-1', 'persona.nueva', ''],
                                          ['Gestor Acme', 'EXP-2', '', 'PC-NUEVO-ASIG'],
                                          ['Gestor Acme', 'EXP-2', '', 'OFICINAPC042']]}), nombre='libro.xlsx')
        asignaciones = filas[-3:]
        self.assertEqual([f.estado for f in filas], ['nueva'] * 7)
        # la hoja de las personas va en la primera parte de la importación global en la web (importacion/orden.py):
        # se guarda al revisarla (en la revisión, y se deshace al acabarla), antes que las licencias (LicenciaNueva)
        persona = asignaciones[0].datos['contacto']
        self.assertEqual((asignaciones[0].datos['licencia'], type(persona), persona.login),
                         (LicenciaNueva('Gestor Acme', 'EXP-1'), Contacto, 'persona.nueva'))
        self.assertEqual(asignaciones[1].datos['maquina'], Pendiente('maquina', 'PC-NUEVO-ASIG'))
        # la de 1 puesto, a la segunda se pasa
        self.assertEqual(asignaciones[2].avisos, ['«Gestor Acme · EXP-2» tiene 1 puesto y quedará asignada a 2: '
                                                  'saldrá en rojo.'])
        self.assertEqual(self.importa(importacion, r)['creadas'], 7)
        self.assertEqual(sorted((a.licencia.contrato, str(a.destino())) for a in
                                AsignacionLicencia.objects.filter(licencia__producto='Gestor Acme')),
                         [('EXP-1', 'persona.nueva · Persona Nueva'), ('EXP-2', 'OFICINAPC042'),
                          ('EXP-2', 'PC-NUEVO-ASIG')])

    def test_exportar_y_volver_a_importar(self):
        d = self.d
        AsignacionLicencia.objects.create(licencia=self.antivirus_1, contacto=d.inigo, desde=dias(-400),
                                          hasta=dias(-300), notas='Antes')
        AsignacionLicencia.objects.create(licencia=self.antivirus_1, contacto=d.inigo, desde=dias(-100))
        AsignacionLicencia.objects.create(licencia=self.suite, maquina=d.esxi, desde=dias(-5))
        sin_login = Contacto.objects.create(nombre='Persona Sin Login')
        AsignacionLicencia.objects.create(licencia=self.copias, contacto=sin_login)
        # dos vigentes de la misma máquina (la de ahora y la que empieza cuando acaba) y una liberada antes de empezar:
        # cada una, por su Desde (antes, la segunda vigente salía «Repetida en el fichero»)
        AsignacionLicencia.objects.create(licencia=self.copias, maquina=d.pc, desde=dias(-5), hasta=dias(30))
        AsignacionLicencia.objects.create(licencia=self.copias, maquina=d.pc, desde=dias(30))
        AsignacionLicencia.objects.create(licencia=self.copias, contacto=d.inigo, desde=dias(10), hasta=dias(10))
        r = self.client.get(reverse('licencias:asignacionlicencia_exportar') + '?formato=csv')
        filas = {(f[titulo('licencia') + ' *'], f[titulo('contacto')] or f[titulo('maquina')], f['Desde']): f
                 for f in csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';')}
        antes = filas['Antivirus Acme', 'inigo.ejemplo', f'{dias(-400):%d/%m/%Y}']
        self.assertEqual((antes[titulo('licencia_contrato')], antes['Hasta'], antes['Notas']),
                         ('EXP-2026-0301', f'{dias(-300):%d/%m/%Y}', 'Antes'))
        self.assertEqual(filas['Suite ofimática E3', d.esxi.nombre, f'{dias(-5):%d/%m/%Y}'][titulo('licencia_contrato')],
                         '')
        self.assertIn(('Copias Acme', 'Persona Sin Login', f'{HOY:%d/%m/%Y}'), filas)
        importacion, revisadas, _ = self.revisa(r.content, plantilla='asignaciones-de-licencias')
        self.assertEqual(len(revisadas), AsignacionLicencia.objects.count())
        self.assertEqual({f.estado for f in revisadas}, {'existe'})
        self.assertEqual({e for f in revisadas for e in f.errores}, set())
        # la que empieza más adelante es ella, no la de ahora
        futura = next(f for f in revisadas if f.datos['objeto'].desde == dias(30))
        self.assertEqual(futura.existente.desde, dias(30))


@override_settings(SECURE_SSL_REDIRECT=False)
class LosDeEjemploExportadosYReimportados(TestCase):
    """Las 54 asignaciones de los datos de ejemplo, exportadas y vueltas a importar: todas «Ya está», sin errores
    (antes, con la plantilla automática, daban error: «Ese usuario ya tiene esta licencia»)."""

    @classmethod
    def setUpTestData(cls):
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        cls.admin = get_user_model().objects.create_superuser('admin', '', None)

    def test_ya_estan(self):
        self.client.force_login(self.admin)
        self.assertEqual(AsignacionLicencia.objects.count(), 54)
        for formato, nombre, tipo in (('csv', 'asignaciones.csv', 'text/csv'),
                                      ('xlsx', 'asignaciones.xlsx', 'application/octet-stream')):
            with self.subTest(formato):
                r = self.client.get(reverse('licencias:asignacionlicencia_exportar') + f'?formato={formato}')
                subida = self.client.post(reverse('importacion:subir'), {
                    'fichero': SimpleUploadedFile(nombre, r.content, content_type=tipo),
                    'plantilla': 'asignaciones-de-licencias'})
                filas = self.client.get(subida['Location']).context['analisis'].hojas[0].filas
                self.assertEqual(len(filas), 54)
                self.assertEqual({f.estado for f in filas}, {'existe'})
                self.assertEqual([m for f in filas for m in f.errores + f.avisos], [])
                # la exportación lleva la columna ID: por ella
                self.assertEqual({f.por for f in filas}, {'el mismo ID'})
        # sin ella, por su licencia, su persona o máquina y su Desde
        r = self.client.get(reverse('licencias:asignacionlicencia_exportar') + '?formato=csv')
        subida = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('asignaciones.csv', sin_ids(r.content.decode('utf-8-sig')).encode('utf-8-sig')),
            'plantilla': 'asignaciones-de-licencias'})
        filas = self.client.get(subida['Location']).context['analisis'].hojas[0].filas
        self.assertEqual(({f.estado for f in filas}, [m for f in filas for m in f.errores + f.avisos]), ({'existe'}, []))
        self.assertEqual({f.por for f in filas}, {'esa persona ya la tiene', 'esa máquina ya la tiene'})

    def test_lo_que_escribe_cada_columna(self):
        plantilla = POR_CLAVE['asignaciones-de-licencias']
        a = AsignacionLicencia.objects.filter(contacto__isnull=False).select_related('licencia', 'contacto').first()
        fila = dict(zip([c.campo for c in plantilla.en_fichero],
                        next(exportar.filas(plantilla, AsignacionLicencia.objects.filter(pk=a.pk)))))
        self.assertTrue(fila.pop('id').startswith(f'asignacionlicencia-{a.pk}@'))      # delante, su ID
        self.assertEqual(fila, {'licencia': a.licencia.producto, 'licencia_contrato': a.licencia.contrato,
                                'contacto': a.contacto.login, 'maquina': '', 'desde': f'{a.desde:%d/%m/%Y}',
                                'hasta': '', 'notas': '', 'comentarios': ''})
