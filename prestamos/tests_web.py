"""
Pruebas de lo que los préstamos hacen en la web (con las asignaciones de licencias como modelo):
«Entregado por», que pone la cuenta que da de alta el préstamo y que nada cambia después; «Devolver», solo por POST y
con permiso, con su botón en la ficha y en la lista; la pestaña «Préstamos» de la máquina, el periférico y la persona,
y el registro de pestañas y filas de ficha que ponen otras apps (nucleo.ficha.PESTANAS_DE_FUERA y CAMPOS_DE_FUERA).

Lo de otras ramas se mira sin esperarlo: una máquina retirada, con Maquina.RETIRADOS si ya está y, si
no, con Averiada haciendo de Retirada; los periféricos, con el tipo de uno que ya hay.
"""
from django.apps import apps
from django.contrib.messages import get_messages
from django.urls import reverse

from conexiones.models import Enlace
from maquinas.models import Maquina
from nucleo import ficha
from nucleo.ficha import url_de
from nucleo.models import CampoPersonalizado
from perifericos.models import Periferico
from personas.models import Contacto

from . import fichas
from .models import Prestamo, PrestamoEvent
from .tests_prestamos import HOY, LISTA, ConPrestamos, dias, retirada


def devolver(prestamo):
    return reverse('prestamos:prestamo_devolver', args=[prestamo.pk])


def mensajes(respuesta):
    return [str(m) for m in get_messages(respuesta.wsgi_request)]


def datos(ficha_):
    return {c['etiqueta']: str(c['valor']) for c in ficha_.context['campos']}


class EntregadoPor(ConPrestamos):
    def formulario(self, **cambios):
        return {'maquina': self.otro_pc.pk, 'persona': self.d.inigo.pk, 'desde': f'{dias(-2):%Y-%m-%d}', **cambios}

    def test_lo_pone_la_cuenta_que_lo_da_de_alta_y_no_cambia(self):
        cuenta = self.usuario_con_grupo('Uso diario')
        Contacto.objects.filter(pk=self.d.lucia.pk).update(cuenta=cuenta)
        self.client.force_login(cuenta)
        # aunque el envío lo traiga, no se escribe: no está en el formulario
        r = self.client.post(url_de(Prestamo, 'nuevo'), self.formulario(entregado_por=self.admin.pk))
        p = Prestamo.objects.get()
        self.assertRedirects(r, p.get_absolute_url())
        self.assertEqual(p.entregado_por, cuenta)
        # ni editarlo ni devolverlo lo cambian, aunque lo haga otra cuenta
        self.client.force_login(self.admin)
        r = self.client.post(url_de(Prestamo, 'editar', p.pk),
                             self.formulario(notas='Con el cargador', entregado_por=self.admin.pk))
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        self.client.post(devolver(p))
        p.refresh_from_db()
        self.assertEqual((p.notas, p.devuelto_el, p.entregado_por), ('Con el cargador', HOY, cuenta))
        self.assertNotContains(self.abre(url_de(Prestamo, 'editar', p.pk)), 'name="entregado_por"')
        # la ficha enseña la persona de la cuenta, enlazada
        self.assertEqual(datos(self.abre(p.get_absolute_url()))['Entregado por'],
                         f'<a href="{self.d.lucia.get_absolute_url()}">lucia.pruebas · Lucía Pruebas</a>')

    def test_una_cuenta_sin_persona_por_su_usuario(self):
        self.client.post(url_de(Prestamo, 'nuevo'), self.formulario())
        p = Prestamo.objects.get()
        self.assertEqual(p.entregado_por, self.admin)
        self.assertEqual(datos(self.abre(p.get_absolute_url()))['Entregado por'], 'admin')


class Devolver(ConPrestamos):
    def test_con_permiso(self):
        p = self.presta(desde=dias(-3), devolucion_prevista=dias(-1))
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        r = self.client.post(devolver(p), {'volver': f'{LISTA}?estado=vencido'})
        self.assertRedirects(r, f'{LISTA}?estado=vencido', fetch_redirect_response=False)
        self.assertEqual(mensajes(r), [f'Devuelto: «lucia.pruebas · Lucía Pruebas» ya no tiene «OFICINAPC042» (el '
                                       f'{HOY:%d/%m/%Y}).'])
        p.refresh_from_db()
        self.assertEqual((p.devuelto_el, p.estado), (HOY, 'devuelto'))
        # no se borra: queda con su persona, y el cambio en su historial
        self.assertEqual(p.persona, self.d.lucia)
        self.assertEqual(list(PrestamoEvent.objects.filter(pgh_obj_id=p.pk).order_by('pgh_id')
                              .values_list('pgh_label', 'devuelto_el')), [('insert', None), ('update', HOY)])

    def test_sin_volver_a_su_ficha_y_si_empieza_mas_adelante_su_desde(self):
        p = self.presta(self.d.monitor, self.d.inigo, desde=dias(5))
        r = self.client.post(devolver(p))
        self.assertRedirects(r, p.get_absolute_url())
        self.assertEqual(mensajes(r), [f'Devuelto: «inigo.ejemplo · Íñigo Ejemplo» ya no tiene «{self.d.monitor}» (el '
                                       f'{dias(5):%d/%m/%Y}).'])
        self.assertEqual(Prestamo.objects.get(pk=p.pk).devuelto_el, dias(5))

    def test_sin_permiso_403(self):
        p = self.presta(desde=dias(-3))
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertEqual(self.client.post(devolver(p)).status_code, 403)
        self.assertEqual(self.client.get(devolver(p)).status_code, 403)
        self.assertIsNone(Prestamo.objects.get(pk=p.pk).devuelto_el)

    def test_por_get_no(self):
        p = self.presta(desde=dias(-3))
        self.assertEqual(self.client.get(devolver(p)).status_code, 405)
        self.assertIsNone(Prestamo.objects.get(pk=p.pk).devuelto_el)

    def test_uno_ya_devuelto_no_cambia(self):
        p = self.presta(desde=dias(-10), devuelto_el=dias(-4))
        r = self.client.post(devolver(p))
        self.assertRedirects(r, p.get_absolute_url())
        self.assertEqual(mensajes(r), [f'«OFICINAPC042 → lucia.pruebas · Lucía Pruebas» ya estaba devuelto (el '
                                       f'{dias(-4):%d/%m/%Y}).'])
        self.assertEqual(Prestamo.objects.get(pk=p.pk).devuelto_el, dias(-4))

    def test_un_volver_de_otra_web_no_se_sigue(self):
        for volver in ('https://example.org/prestamos/', '//example.org/', 'javascript:alert(1)'):
            with self.subTest(volver=volver):
                Prestamo.objects.all().delete()
                p = self.presta(desde=dias(-3))
                self.assertRedirects(self.client.post(devolver(p), {'volver': volver}), p.get_absolute_url())

    def test_no_existe_404(self):
        self.assertEqual(self.client.post(reverse('prestamos:prestamo_devolver', args=[999999])).status_code, 404)


class ElBoton(ConPrestamos):
    def test_solo_en_los_por_devolver_y_para_quien_puede(self):
        por_devolver = self.presta(desde=dias(-3))
        vencido = self.presta(self.d.camara, self.d.inigo, desde=dias(-9), devolucion_prevista=dias(-2))
        devuelto = self.presta(self.d.monitor, desde=dias(-10), devuelto_el=dias(-2))
        r = self.abre(f'{LISTA}?sort=desde')
        for p in (por_devolver, vencido):
            self.assertContains(r, f'action="{devolver(p)}"', count=1)
        self.assertNotContains(r, devolver(devuelto))
        # vuelve a la lista, con sus filtros
        self.assertContains(r, 'name="volver" value="/prestamos/?sort=desde"', count=2)
        # en la ficha, con los demás botones, y vuelve a ella
        ficha_ = self.abre(por_devolver.get_absolute_url())
        self.assertContains(ficha_, f'action="{devolver(por_devolver)}"', count=1)
        self.assertContains(ficha_, f'name="volver" value="{por_devolver.get_absolute_url()}"')
        self.assertNotContains(self.abre(devuelto.get_absolute_url()), devolver(devuelto))
        # quien no puede cambiar préstamos no lo ve
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertNotContains(self.abre(LISTA), devolver(por_devolver))
        self.assertNotContains(self.abre(por_devolver.get_absolute_url()), devolver(por_devolver))


class LaPestana(ConPrestamos):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.del_pc = Prestamo.objects.create(maquina=d.pc, persona=d.lucia, desde=dias(-3))
        cls.devuelto = Prestamo.objects.create(maquina=d.pc, persona=d.inigo, desde=dias(-30), devuelto_el=dias(-20))
        cls.vencido = Prestamo.objects.create(periferico=d.monitor, persona=d.lucia, desde=dias(-10),
                                              devolucion_prevista=dias(-1))

    def pestanas(self, obj, vista=None):
        r = self.abre(url_de(type(obj), vista, obj.pk) if vista else obj.get_absolute_url())
        return r, r.context['pestanas']

    def pestana(self, obj):
        return next((p for p in self.pestanas(obj)[1] if p['clave'] == 'prestamos'), None)

    def test_en_las_tres_fichas_con_los_por_devolver(self):
        d = self.d
        for obj, campo, n, esperados in ((d.pc, 'maquina', 1, {self.del_pc}),
                                         (d.monitor, 'periferico', 1, {self.vencido}),
                                         (d.lucia, 'persona', 2, {self.del_pc, self.vencido}),
                                         (d.inigo, 'persona', 0, set())):
            with self.subTest(obj=str(obj)):
                r, pestanas = self.pestanas(obj)
                p = next(p for p in pestanas if p['clave'] == 'prestamos')
                url = f'{LISTA}?{campo}={obj.pk}&estado=por_devolver'
                self.assertEqual((p['texto'], p['n'], p['url'], p['activa']), ('Préstamos', n, url, False))
                self.assertContains(r, f'href="{url.replace("&", "&amp;")}"')
                self.assertContains(r, f'Préstamos <span class="badge bg-secondary-lt ms-1">{n}</span>')
                # el enlace lleva a esos, y solo a esos
                self.assertEqual(set(self.abre(url).context['table'].data), esperados)

    def test_no_en_lo_que_no_se_presta_ni_tiene_prestamos(self):
        d = self.d
        self.assertIsNone(self.pestana(d.esxi))         # un hipervisor: su categoría no se presta
        self.assertIsNone(self.pestana(d.vm))
        # lo que se presta sí, aunque no tenga ninguno
        self.assertEqual(self.pestana(d.camara)['n'], 0)
        self.assertEqual(self.pestana(self.otro_pc)['n'], 0)
        # y lo que no se presta, si ya tiene alguno (de antes, o cargado con el Excel tal cual)
        Prestamo.objects.create(maquina=d.esxi, persona=d.inigo, desde=dias(-60), devuelto_el=dias(-50))
        self.assertEqual(self.pestana(d.esxi)['n'], 0)

    def test_una_maquina_sin_categoria_con_prestamos(self):
        suelta = Maquina.objects.create(nombre='SIN-CATEGORIA-03')
        self.assertIsNone(self.pestana(suelta))
        Prestamo.objects.create(maquina=suelta, persona=self.d.inigo)
        self.assertEqual(self.pestana(suelta)['n'], 1)

    def test_lo_retirado_solo_si_tiene_prestamos(self):
        contexto, estado = retirada()
        with contexto:
            vieja = Maquina.objects.create(nombre='OFICINAPC003', categoria=self.sobremesa, estado=estado)
            viejo = Periferico.objects.create(tipo=self.d.monitor.tipo, num_inventario='MON-0098', estado='retirado')
            for obj in (vieja, viejo):
                with self.subTest(obj=str(obj)):
                    self.assertIsNone(self.pestana(obj))
                    campo = 'maquina' if obj is vieja else 'periferico'
                    Prestamo.objects.create(**{campo: obj}, persona=self.d.inigo, desde=dias(-60),
                                            devuelto_el=dias(-50))
                    self.assertEqual(self.pestana(obj)['n'], 0)

    def test_detras_de_las_suyas_y_de_las_de_conexiones_y_delante_de_historial(self):
        d = self.d
        Enlace.objects.create(equipo_a=d.esxi, puerto_a=d.puerto_esxi, equipo_b=d.pc, medio='cobre')
        for obj in (d.pc, d.monitor, d.lucia):
            for vista in (None, 'historial'):
                with self.subTest(obj=str(obj), vista=vista):
                    claves = [p['clave'] for p in self.pestanas(obj, vista)[1]]
                    suyas = [p[0] for p in obj.pestanas_extra()]
                    self.assertEqual(claves[:len(suyas) + 1], ['general', *suyas])
                    self.assertIn('prestamos', claves[len(suyas) + 1:-1])
                    self.assertEqual(claves[-1], 'historial')
        self.assertIn('enlaces', [p[0] for p in d.pc.pestanas_extra()])        # la de conexiones, delante

    def test_la_ficha_de_la_persona_con_su_plantilla(self):
        r = self.abre(self.d.lucia.get_absolute_url())
        self.assertTemplateUsed(r, 'personas/contacto_ficha.html')
        self.assertContains(r, f'href="{LISTA}?persona={self.d.lucia.pk}&amp;estado=por_devolver"')

    def test_una_consulta(self):
        d = self.d
        for obj in (d.pc, d.esxi, d.monitor, d.camara, d.lucia, d.inigo):
            with self.subTest(obj=str(obj)), self.assertNumQueries(1):
                fichas.pestana_prestamos(obj)

    def test_relacionado_cuenta_todos(self):
        """La tarjeta «Relacionado» cuenta todos sus préstamos (también los devueltos) y la pestaña, los por
        devolver."""
        tarjeta = next(t for t in self.abre(self.d.pc.get_absolute_url()).context['relacionados']
                       if t['texto'] == 'Préstamos')
        self.assertEqual((tarjeta['n'], tarjeta['url']), (2, f'{LISTA}?maquina={self.d.pc.pk}'))
        self.assertEqual(self.pestana(self.d.pc)['n'], 1)

    def test_la_registra_ready_una_vez(self):
        apps.get_app_config('prestamos').ready()
        for etiqueta in fichas.CON_PESTANA:
            self.assertEqual(ficha.PESTANAS_DE_FUERA[etiqueta].count(fichas.pestana_prestamos), 1, etiqueta)
        self.assertIsNone(fichas.pestana_prestamos(self.d.sede))         # en otra tabla no pone nada


class DeOtrasApps(ConPrestamos):
    """El registro de nucleo.ficha, con funciones de prueba que se registran y se quitan aquí."""

    def registra(self, registro, etiqueta, funcion):
        registro[etiqueta].append(funcion)
        self.addCleanup(registro[etiqueta].remove, funcion)

    def test_una_pestana_de_otra_app(self):
        self.registra(ficha.PESTANAS_DE_FUERA, 'perifericos.Periferico',
                      lambda p: ('prueba', 'De prueba', '/prueba/', None) if p.num_serie else None)
        claves = [p['clave'] for p in self.abre(self.d.camara.get_absolute_url()).context['pestanas']]
        self.assertEqual(claves[-3:], ['prestamos', 'prueba', 'historial'])
        claves = [p['clave'] for p in self.abre(self.d.monitor.get_absolute_url()).context['pestanas']]
        self.assertNotIn('prueba', claves)          # None: en esa ficha no pone nada

    def test_una_fila_en_los_datos_detras_de_su_campo(self):
        d = self.d
        CampoPersonalizado.objects.create(tabla='personas.Contacto', nombre='Despacho')

        def fila(etiqueta, valor):
            return {'campo': etiqueta.lower(), 'etiqueta': etiqueta, 'valor': valor, 'vacio': valor is None}

        self.registra(ficha.CAMPOS_DE_FUERA, 'personas.Contacto',
                      lambda c: ('telefono', fila('Primera', '+44 7700 900123')) if c.pk == d.lucia.pk else None)
        self.registra(ficha.CAMPOS_DE_FUERA, 'personas.Contacto', lambda c: ('telefono', fila('Segunda', 'B')))
        self.registra(ficha.CAMPOS_DE_FUERA, 'personas.Contacto', lambda c: ('no_existe', fila('Al final', None)))
        r = self.abre(d.lucia.get_absolute_url())
        etiquetas = [c['etiqueta'] for c in r.context['campos']]
        sitio = etiquetas.index('Teléfono')
        # detrás de las que ya se pusieron detrás de él: la fila «Móvil» de las líneas, registrada en ready()
        self.assertEqual(etiquetas[sitio + 1:sitio + 4], ['Móvil', 'Primera', 'Segunda'])
        # sin su campo, al final de los datos y delante de los campos personalizados
        self.assertEqual(etiquetas[-2:], ['Al final', 'Despacho'])
        self.assertEqual(r.context['vacios'], sum(1 for c in r.context['campos'] if c['vacio']))
        self.assertContains(r, '+44 7700 900123')
        # en otra persona, la función que da None no pone nada
        etiquetas = [c['etiqueta'] for c in self.abre(d.inigo.get_absolute_url()).context['campos']]
        self.assertNotIn('Primera', etiquetas)
        self.assertEqual(etiquetas[etiquetas.index('Teléfono') + 1:][:2], ['Móvil', 'Segunda'])
        # y en la ficha de otra tabla, tampoco
        self.assertNotIn('Segunda', [c['etiqueta'] for c in self.abre(d.pc.get_absolute_url()).context['campos']])
