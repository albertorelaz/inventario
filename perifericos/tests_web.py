"""
La web de los periféricos: el formulario por grupos con la Sede auxiliar (que filtra las ubicaciones y no se guarda),
los filtros (Sede, «Sede del responsable», «Sin verificar en más de 1 año», Garantía...), las columnas de la lista,
«Marcar verificados» (desde la lista, con sus filtros, y desde la ficha), la ficha y su «Relacionado», y los datos de
ejemplo.
"""
import io
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from nucleo.historial import eventos
from nucleo.models import Ajustes, Proveedor
from nucleo.pruebas import PruebaWeb
from personas.models import Contacto, GrupoContactos
from ubicaciones.models import Sede, Ubicacion

from .models import Periferico, TipoPeriferico

LISTA = reverse('perifericos:periferico_lista')
MARCAR = reverse('perifericos:marcar_verificados')
UBICACIONES = reverse('perifericos:ubicaciones_de_la_sede')


class ConDosSedes(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.norte = Sede.objects.create(nombre='Oficina norte')
        cls.planta = Ubicacion.objects.create(sede=cls.norte, nombre='Planta baja')
        cls.vieja = Sede.objects.create(nombre='Sede cerrada', estado='retirada')
        cls.microfono = TipoPeriferico.objects.get(nombre='Micrófono')

    def lista(self, filtros=''):
        return set(self.abre(f'{LISTA}?{filtros}').context['filter'].qs)

    def datos(self, **cambios):
        """Lo que manda el formulario de un periférico nuevo."""
        return {'tipo': self.microfono.pk, 'estado': 'en_uso', **cambios}


class Formulario(ConDosSedes):
    def test_por_grupos(self):
        form = self.abre(reverse('perifericos:periferico_nuevo')).context['form']
        bloques = {b['titulo']: [c.name for c in b['campos']] for b in form.bloques()}
        self.assertEqual(list(bloques)[:5], ['Periférico', 'Quién lo tiene', 'Dónde está', 'Compra y garantía',
                                             'Etiquetas y comentarios'])
        self.assertEqual(bloques['Periférico'], ['tipo', 'modelo', 'num_inventario', 'num_serie', 'estado'])
        self.assertEqual(bloques['Quién lo tiene'], ['responsable', 'departamento', 'conectado_a'])
        self.assertEqual(bloques['Dónde está'], ['sede', 'ubicacion'])
        self.assertEqual(bloques['Compra y garantía'],
                         ['proveedor', 'fecha_compra', 'fin_garantia', 'ultima_verificacion', 'fecha_baja'])
        self.assertNotIn('Otros datos', bloques)

    def test_la_sede_de_su_ubicacion_y_solo_sus_ubicaciones(self):
        d = self.d
        form = self.abre(reverse('perifericos:periferico_editar', args=[d.camara.pk])).context['form']
        self.assertEqual(form.initial['sede'], d.sede.pk)          # la de su ubicación (el CPD)
        opciones = [str(texto) for valor, texto in form.fields['ubicacion'].widget.choices if valor]
        self.assertEqual(opciones, ['CPD'])                        # solo las de esa sede, por su ruta
        # sin las sedes retiradas
        self.assertNotIn(self.vieja, form.fields['sede'].queryset)
        # sin sede, todas, con la sede delante
        form = self.abre(reverse('perifericos:periferico_nuevo')).context['form']
        opciones = [str(texto) for valor, texto in form.fields['ubicacion'].widget.choices if valor]
        self.assertIn('Oficina norte · Planta baja', opciones)
        self.assertIn('Sede central · CPD', opciones)
        # la del filtro de la lista, al añadir (?sede=)
        form = self.abre(reverse('perifericos:periferico_nuevo') + f'?sede={self.norte.pk}').context['form']
        opciones = [str(texto) for valor, texto in form.fields['ubicacion'].widget.choices if valor]
        self.assertEqual(opciones, ['Planta baja'])
        # el desplegable de la sede pide a htmx el de las ubicaciones
        self.assertEqual(form.fields['sede'].widget.attrs['hx-get'], UBICACIONES)

    def test_la_sede_no_se_guarda_y_comprueba_la_ubicacion(self):
        r = self.client.post(reverse('perifericos:periferico_nuevo'),
                             self.datos(num_serie='MIC-1', sede=self.norte.pk, ubicacion=self.planta.pk))
        self.assertEqual(r.status_code, 302)
        p = Periferico.objects.get(num_serie='MIC-1')
        self.assertEqual(p.ubicacion, self.planta)
        self.assertFalse(hasattr(p, 'sede_id'))
        # una ubicación de otra sede que la elegida
        r = self.client.post(reverse('perifericos:periferico_nuevo'),
                             self.datos(num_serie='MIC-2', sede=self.norte.pk, ubicacion=self.d.cpd.pk))
        self.assertEqual(r.status_code, 200)
        self.assertIn('ubicacion', r.context['form'].errors)
        # sin sede, cualquiera
        r = self.client.post(reverse('perifericos:periferico_nuevo'), self.datos(num_serie='MIC-3', ubicacion=self.d.cpd.pk))
        self.assertEqual(r.status_code, 302)

    def test_la_vista_de_las_ubicaciones_de_una_sede(self):
        lectura = self.usuario_con_grupo('Solo lectura')
        self.client.force_login(lectura)
        r = self.abre(f'{UBICACIONES}?sede={self.norte.pk}')
        self.assertContains(r, 'Planta baja')
        self.assertNotContains(r, 'CPD')
        self.assertContains(r, 'name="ubicacion"')
        r = self.abre(UBICACIONES)
        self.assertContains(r, 'Oficina norte · Planta baja')
        self.assertContains(r, 'Sede central · CPD')
        # lo elegido sigue elegido
        r = self.abre(f'{UBICACIONES}?sede={self.d.sede.pk}&ubicacion={self.d.cpd.pk}')
        self.assertContains(r, f'value="{self.d.cpd.pk}" selected')
        # sin permiso para ver los periféricos, no
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user('nadie', '', None))
        self.assertEqual(self.client.get(UBICACIONES).status_code, 403)

    def test_con_el_prefijo_de_la_ventana(self):
        # en la ventana de crear al vuelo (nucleo/crear.py) los campos llevan «ventana-» delante; el que vuelve, también
        r = self.abre(f'{UBICACIONES}?prefijo=ventana&ventana-sede={self.norte.pk}')
        self.assertContains(r, 'name="ventana-ubicacion"')
        self.assertContains(r, 'Planta baja')

    def test_conectado_a_y_departamento(self):
        d = self.d
        form = self.abre(reverse('perifericos:periferico_nuevo')).context['form']
        maquinas = list(form.fields['conectado_a'].queryset)
        self.assertEqual(maquinas, sorted(maquinas, key=lambda m: m.nombre))
        dentro = GrupoContactos.objects.create(nombre='Sistemas', padre=d.grupo)
        dentro.refresh_from_db()
        form = self.abre(reverse('perifericos:periferico_nuevo')).context['form']
        self.assertIn('Unidad de Pruebas / Sistemas', [str(t) for v, t in form.fields['departamento'].choices if v])


class Filtros(ConDosSedes):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        hoy = timezone.localdate()
        cls.norte_persona = Contacto.objects.create(nombre='Noa Muestra', login='noa.muestra', sede=cls.norte)
        cls.compartido = Periferico.objects.create(tipo=cls.microfono, num_serie='MIC-9', departamento=d.grupo,
                                                   proveedor=d.proveedor, ubicacion=cls.planta,
                                                   ultima_verificacion=hoy - timedelta(days=10))
        cls.del_norte = Periferico.objects.create(tipo=cls.microfono, num_serie='MIC-10', responsable=cls.norte_persona,
                                                  ultima_verificacion=hoy - timedelta(days=366))

    def test_tipo_estado_responsable_departamento_y_proveedor(self):
        d = self.d
        self.assertEqual(self.lista(f'tipo={self.microfono.pk}'), {self.compartido, self.del_norte})
        self.assertEqual(self.lista('estado=almacen'), {d.camara})
        self.assertEqual(self.lista('sin_responsable=true'), {d.camara, self.compartido})
        self.assertEqual(self.lista(f'departamento={d.grupo.pk}'), {self.compartido})
        self.assertEqual(self.lista(f'proveedor={d.proveedor.pk}'), {self.compartido})
        self.assertEqual(self.lista(f'responsable={d.lucia.pk}'), {d.monitor})

    def test_sede_de_su_ubicacion_y_sede_del_responsable(self):
        d = self.d
        d.lucia.sede = d.sede
        d.lucia.save()
        self.assertEqual(self.lista(f'sede={self.norte.pk}'), {self.compartido})
        self.assertEqual(self.lista(f'sede={d.sede.pk}'), {d.camara})
        self.assertEqual(self.lista(f'sede_responsable={self.norte.pk}'), {self.del_norte})
        self.assertEqual(self.lista(f'sede_responsable={d.sede.pk}'), {d.monitor})
        etiquetas = {c.name: c.label for c in self.abre(LISTA).context['filter'].form}
        self.assertEqual(etiquetas['sede_responsable'], 'Sede del responsable')

    def test_sin_verificar_en_mas_de_un_ano(self):
        d = self.d
        # el monitor y la cámara no se han verificado nunca; MIC-10, hace 366 días
        self.assertEqual(self.lista('sin_verificar=true'), {d.monitor, d.camara, self.del_norte})
        self.assertEqual(self.lista('sin_verificar=false'), {self.compartido})
        # justo un año: todavía no
        self.del_norte.ultima_verificacion = timezone.localdate() - timedelta(days=365)
        self.del_norte.save()
        self.assertNotIn(self.del_norte, self.lista('sin_verificar=true'))

    def test_garantia_con_los_dias_de_aviso_de_ajustes(self):
        d = self.d
        Ajustes.objects.update_or_create(pk=1, defaults={'dias_aviso': 30})
        hoy = timezone.localdate()
        for p, fin in ((d.monitor, hoy + timedelta(days=30)), (d.camara, hoy - timedelta(days=1)),
                       (self.compartido, hoy + timedelta(days=31)), (self.del_norte, None)):
            p.fin_garantia = fin
            p.save()
        self.assertEqual(self.lista('garantia=pronto'), {d.monitor})
        self.assertEqual(self.lista('garantia=vencida'), {d.camara})
        self.assertEqual(self.lista('garantia=vigente'), {self.compartido})
        self.assertEqual(self.lista('garantia=sin_fecha'), {self.del_norte})
        # con más días de aviso, el de dentro de 31 días ya caduca pronto
        Ajustes.objects.filter(pk=1).update(dias_aviso=60)
        self.assertEqual(self.lista('garantia=pronto'), {d.monitor, self.compartido})
        # hoy mismo caduca pronto (no está vencida)
        d.camara.fin_garantia = hoy
        d.camara.save()
        self.assertIn(d.camara, self.lista('garantia=pronto'))

    def test_buscar_por_la_persona_y_el_tipo(self):
        d = self.d
        Contacto.objects.filter(pk=d.lucia.pk).update(codigo='E-0042', correo='lucia@example.org')
        for texto in ('lucia.pruebas', 'e-0042', 'lucia@example', 'Lucía'):
            with self.subTest(texto):
                self.assertEqual(self.lista(f'q={texto}'), {d.monitor})
        self.assertEqual(self.lista('q=microfonos'), {self.compartido, self.del_norte})     # su plural, sin tildes
        self.assertEqual(self.lista('q=camara'), {d.camara})

    def test_los_filtros_pasan_al_boton_anadir(self):
        r = self.abre(f'{LISTA}?sede={self.norte.pk}&departamento={self.d.grupo.pk}&sin_verificar=true')
        self.assertIn(f'sede={self.norte.pk}', r.context['url_nuevo'])
        self.assertIn(f'departamento={self.d.grupo.pk}', r.context['url_nuevo'])
        form = self.abre(r.context['url_nuevo']).context['form']
        self.assertEqual(str(form.initial['departamento']), str(self.d.grupo.pk))
        self.assertEqual(str(form.initial['sede']), str(self.norte.pk))


class Lista(ConDosSedes):
    def test_sus_columnas(self):
        d = self.d
        d.monitor.departamento, d.monitor.conectado_a, d.monitor.ubicacion = d.grupo, d.pc, d.cpd
        d.monitor.ultima_verificacion = timezone.localdate() - timedelta(days=400)
        d.monitor.save()
        r = self.abre(LISTA)
        tabla = r.context['table']
        self.assertEqual([c.name for c in tabla.columns][:9],
                         ['periferico', 'estado', 'responsable', 'departamento', 'conectado_a', 'num_serie', 'ubicacion',
                          'ultima_verificacion', 'fin_garantia'])
        self.assertEqual([str(c.header) for c in tabla.columns][:9],
                         ['Periférico', 'Estado', 'Responsable', 'Departamento', 'Conectado a', 'Nº de serie',
                          'Ubicación', 'Última verificación', 'Garantía'])
        self.assertContains(r, 'ti-device-desktop')                     # el icono de su tipo
        self.assertContains(r, 'Sede central · CPD')
        self.assertContains(r, d.pc.nombre)
        self.assertContains(r, 'hace más de 1 año')
        self.assertContains(r, 'Nunca')                                 # la cámara

    def test_con_un_tipo_sin_las_columnas_de_los_demas(self):
        r = self.abre(f'{LISTA}?tipo={self.d.tipo_camara.pk}')
        self.assertNotContains(r, '>Pulgadas<')
        r = self.abre(f'{LISTA}?tipo={self.d.tipo_monitor.pk}')
        self.assertContains(r, 'Pulgadas')
        self.assertContains(self.abre(LISTA), 'Pulgadas')

    def test_los_retirados_siguen_en_la_lista(self):
        retirado = Periferico.objects.create(tipo=self.microfono, num_serie='MIC-VIEJO', estado='retirado')
        self.assertIn(retirado, self.lista())


class MarcarVerificados(ConDosSedes):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.otro = Periferico.objects.create(tipo=cls.microfono, num_serie='MIC-1', ubicacion=cls.planta)

    def test_el_boton_lleva_los_filtros(self):
        r = self.abre(f'{LISTA}?sede={self.norte.pk}&page=1')
        self.assertContains(r, MARCAR)
        self.assertEqual(r.context['filtros_actuales'], f'sede={self.norte.pk}')

    def test_con_filtros_solo_los_que_se_ven_y_tras_confirmar(self):
        hoy = timezone.localdate()
        filtros = f'sede={self.norte.pk}'
        # primero, la confirmación: dice cuántos son y no cambia nada
        r = self.client.post(MARCAR, {'filtros': filtros})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['n'], 1)
        self.assertContains(r, '1 periférico')
        self.otro.refresh_from_db()
        self.assertIsNone(self.otro.ultima_verificacion)
        antes = self.otro.modificado
        r = self.client.post(MARCAR, {'filtros': filtros, 'confirmado': 'si'}, follow=True)
        self.assertRedirects(r, f'{LISTA}?{filtros}')
        self.assertContains(r, '1 periférico verificado hoy.')
        self.otro.refresh_from_db()
        self.assertEqual(self.otro.ultima_verificacion, hoy)
        self.assertGreater(self.otro.modificado, antes)
        for p in (self.d.monitor, self.d.camara):
            p.refresh_from_db()
            self.assertIsNone(p.ultima_verificacion)
        # en su historial, con el motivo y quién lo hizo
        cambio = eventos(self.otro, 10)[0]
        self.assertEqual(cambio['motivo'], 'Marcar verificados')
        self.assertIn('admin', str(cambio['quien']).lower())

    def test_todos_en_todas_sus_paginas(self):
        for i in range(60):
            Periferico.objects.create(tipo=self.microfono, num_serie=f'MIC-X{i}')
        r = self.client.post(MARCAR, {'filtros': f'tipo={self.microfono.pk}&page=2'})
        self.assertEqual(r.context['n'], 61)
        r = self.client.post(MARCAR, {'filtros': f'tipo={self.microfono.pk}&page=2', 'confirmado': 'si'}, follow=True)
        self.assertContains(r, '61 periféricos verificados hoy.')
        self.assertEqual(Periferico.objects.filter(ultima_verificacion=timezone.localdate()).count(), 61)

    def test_permisos_y_solo_por_post(self):
        self.assertEqual(self.client.get(MARCAR).status_code, 405)
        lectura = self.usuario_con_grupo('Solo lectura')
        self.client.force_login(lectura)
        self.assertNotContains(self.abre(LISTA), MARCAR)
        self.assertEqual(self.client.post(MARCAR, {'filtros': '', 'confirmado': 'si'}).status_code, 403)
        self.assertEqual(self.client.post(MARCAR, {'periferico': self.otro.pk}).status_code, 403)
        self.assertFalse(Periferico.objects.exclude(ultima_verificacion=None).exists())
        # «Uso diario» cambia los periféricos: puede
        from django.contrib.auth.models import Group
        lectura.groups.set([Group.objects.get(name='Uso diario')])
        self.client.force_login(lectura)
        self.assertContains(self.abre(LISTA), MARCAR)
        self.client.post(MARCAR, {'filtros': '', 'confirmado': 'si'})
        self.assertEqual(Periferico.objects.filter(ultima_verificacion=timezone.localdate()).count(), 3)

    def test_desde_la_ficha_uno_solo(self):
        ficha = self.otro.get_absolute_url()
        self.assertContains(self.abre(ficha), 'Verificado hoy')
        r = self.client.post(MARCAR, {'periferico': self.otro.pk}, follow=True)
        self.assertRedirects(r, ficha)
        self.assertContains(r, '1 periférico verificado hoy.')
        self.otro.refresh_from_db()
        self.assertEqual(self.otro.ultima_verificacion, timezone.localdate())
        self.d.monitor.refresh_from_db()
        self.assertIsNone(self.d.monitor.ultima_verificacion)
        historial = self.abre(reverse('perifericos:periferico_historial', args=[self.otro.pk]))
        self.assertContains(historial, 'Marcar verificados')
        self.assertEqual(self.client.post(MARCAR, {'periferico': 999999}).status_code, 404)


class Ficha(ConDosSedes):
    def test_los_datos_en_su_orden_con_los_grupos_del_responsable(self):
        d = self.d
        m = d.monitor
        m.departamento, m.conectado_a, m.ubicacion, m.proveedor = d.grupo, d.pc, d.cpd, d.proveedor
        m.ultima_verificacion, m.estado = timezone.localdate(), 'retirado'
        m.save()
        r = self.abre(m.get_absolute_url())
        campos = [c['campo'] for c in r.context['campos'] if 'campo' in c]
        self.assertEqual(campos[:14], ['tipo', 'modelo', 'num_inventario', 'num_serie', 'estado', 'responsable',
                                       'departamento', 'conectado_a', 'ubicacion', 'proveedor', 'fecha_compra',
                                       'fin_garantia', 'ultima_verificacion', 'fecha_baja'])
        valores = {c['campo']: str(c['valor']) for c in r.context['campos'] if 'campo' in c}
        # junto a la persona, sus grupos (su departamento sale de ella)
        self.assertIn(d.lucia.login, valores['responsable'])
        self.assertIn('Unidad de Pruebas', valores['responsable'])
        self.assertIn('Sede central · CPD', valores['ubicacion'])
        # una persona sin grupos, sin nada al lado
        m.responsable = d.inigo
        m.save()
        valores = {c['campo']: str(c['valor']) for c in self.abre(m.get_absolute_url()).context['campos'] if 'campo' in c}
        self.assertNotIn('text-secondary', valores['responsable'])

    def test_relacionado(self):
        d = self.d
        d.monitor.departamento, d.monitor.conectado_a, d.monitor.proveedor = d.grupo, d.pc, d.proveedor
        d.monitor.save()
        casos = ((d.lucia, 'Periféricos (a su cargo)', f'responsable={d.lucia.pk}'),
                 (d.grupo, 'Periféricos (del departamento)', f'departamento={d.grupo.pk}'),
                 (d.pc, 'Periféricos (conectados a ella)', f'conectado_a={d.pc.pk}'),
                 (d.proveedor, 'Periféricos', f'proveedor={d.proveedor.pk}'),
                 (d.tipo_monitor, 'Periféricos', f'tipo={d.tipo_monitor.pk}'))
        for obj, texto, filtro in casos:
            with self.subTest(obj=str(obj)):
                tarjetas = self.abre(obj.get_absolute_url()).context['relacionados']
                tarjeta = next(t for t in tarjetas if t['texto'] == texto)
                self.assertEqual(tarjeta['n'], 1)
                self.assertIn(filtro, tarjeta['url'])
                # y la lista enlazada enseña ese
                self.assertEqual(set(self.abre(tarjeta['url']).context['filter'].qs), {d.monitor})


class DatosDeEjemplo(TestCase):
    def test_con_los_campos_nuevos(self):
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        monitores = Periferico.objects.filter(tipo__nombre='Monitor', estado='en_uso')
        self.assertTrue(monitores)
        for m in monitores:
            with self.subTest(m.num_inventario):
                self.assertEqual(m.conectado_a.nombre, f'PC-{m.num_inventario.removeprefix("MON-")}')
                self.assertEqual(m.ubicacion, m.conectado_a.ubicacion)
                self.assertEqual(m.proveedor, Proveedor.objects.get(nombre='Proveedor de ejemplo'))
                self.assertIsNotNone(m.responsable)
        compartido = Periferico.objects.get(departamento__isnull=False)
        self.assertIsNone(compartido.responsable)
        self.assertEqual(compartido.departamento.nombre, 'Atención al público')
        retirado = Periferico.objects.get(estado='retirado')
        self.assertIsNotNone(retirado.fecha_baja)
        # «Sin verificar en más de 1 año» enseña unos y no otros
        from .filtros import sin_verificar
        self.assertTrue(Periferico.objects.filter(sin_verificar()).exists())
        self.assertTrue(Periferico.objects.exclude(sin_verificar()).exists())
        # el proveedor del ejemplo es el mismo que usan las licencias (no se crea otro)
        self.assertEqual(Proveedor.objects.filter(nombre='Proveedor de ejemplo').count(), 1)
        self.assertTrue(Proveedor.objects.get(nombre='Proveedor de ejemplo').licencias.exists())
