"""
Revisar un equipo descubierto: los botones de su ficha (revision.py).

- «Dar de alta»: el formulario de máquina sale relleno con lo detectado; el fabricante y el modelo que no existen
  se crean al guardar (con su permiso); la MAC y la IP se le añaden; si lo vio un hipervisor, virtual alojada en él;
  Origen del alta = Descubrimiento; todo o nada.
- «Asociar»: la IP es la principal solo si la máquina no tenía; una IP en conflicto se queda así, pero volverá a
  Asignada; si la MAC o la IP ya son de otra máquina, no se cambia nada; una MAC suelta pasa a la máquina; se
  propone la máquina por su nº de serie o por su nombre.
- «Ignorar» pide el motivo; «Volver a pendientes»; un ignorado se puede dar de alta o asociar.
- Los permisos de «Uso diario» y «Solo lectura»; el formulario de lo detectado.

MACs de documentación (00:00:5E:00:53:xx) y fabricantes inventados.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse

from escaner.models import IPEnConflicto
from maquinas.models import MAC, Fabricante, Maquina, Modelo, SistemaOperativo
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.pruebas import PruebaWeb, inet
from red.models import DireccionIP

from . import revision
from .apuntar import apunta
from .formularios import LO_RELLENA
from .models import DETECTADOS, EquipoDescubierto

MAC_1, MAC_2 = '00:00:5e:00:53:01', '00:00:5e:00:53:02'


class Revisar(PruebaWeb):
    def setUp(self):
        super().setUp()
        self.equipo = apunta(fuente='escaner', mac=MAC_1, ip='10.20.0.200', nombre='impresora-planta2',
                             sistema_detectado='Firmware 4.2', fabricante_detectado='Acme Redes, S.L.',
                             modelo_detectado='Impresora 9000', num_serie='ACM-77001').equipo

    def url(self, accion, equipo=None):
        return url_de(EquipoDescubierto, accion, (equipo or self.equipo).pk)

    def mensajes(self, respuesta):
        return [str(m) for m in respuesta.context['messages']]

    def datos(self, respuesta, **cambios):
        """Lo que enviaría el navegador con el formulario tal como sale (y los cambios)."""
        form = respuesta.context['form']
        datos = {}
        for campo in form:
            valor = campo.value()
            if valor in (None, '', False, []):
                continue
            datos[campo.html_name] = [getattr(v, 'pk', v) for v in valor] if isinstance(valor, list) else valor
        datos.update(cambios)
        return {k: v for k, v in datos.items() if v is not None}

    def recarga(self):
        self.equipo.refresh_from_db()
        return self.equipo


class DarDeAlta(Revisar):
    def test_el_formulario_sale_relleno_y_crea_el_fabricante_y_el_modelo(self):
        # el sistema operativo, el del catálogo que casa con lo detectado («Firmware 4.2» empieza por su texto)
        firmware = SistemaOperativo.objects.create(nombre='Firmware Acme', familia='firmware', textos='Firmware 4')
        r = self.abre(self.url('alta'))
        form = r.context['form']
        self.assertEqual({n: form[n].value() for n in ('tipo', 'nombre', 'num_serie', 'sistema_operativo',
                                                         'fabricante_nuevo', 'modelo_nuevo')},
                         {'tipo': 'fisica', 'nombre': 'impresora-planta2', 'num_serie': 'ACM-77001',
                          'sistema_operativo': firmware.pk, 'fabricante_nuevo': 'Acme Redes, S.L.',
                          'modelo_nuevo': 'Impresora 9000'})
        self.assertIsNone(form['modelo'].value())
        for texto in ('Se le añade la MAC 00:00:5E:00:53:01.', 'La IP 10.20.0.200 pasa a ser suya, en Asignada.',
                      'La IP 10.20.0.200 es su IP principal.', 'name="fabricante_nuevo"', 'name="modelo_nuevo"'):
            self.assertContains(r, texto)
        r = self.client.post(self.url('alta'), self.datos(r), follow=True)
        maquina = Maquina.objects.get(nombre='impresora-planta2')
        self.assertRedirects(r, maquina.get_absolute_url())
        self.assertEqual((maquina.modelo.fabricante.nombre, maquina.modelo.nombre, maquina.origen_alta, maquina.tipo,
                          maquina.num_serie, maquina.sistema_operativo),
                         ('Acme Redes, S.L.', 'Impresora 9000', 'descubrimiento', 'fisica', 'ACM-77001',
                          firmware))
        mensajes = self.mensajes(r)
        for texto in ('Se ha dado de alta «impresora-planta2» desde el descubrimiento.',
                      'Se ha creado el fabricante «Acme Redes, S.L.».',
                      'Se ha creado el modelo «Acme Redes, S.L. Impresora 9000».',
                      'Se le ha añadido la MAC 00:00:5E:00:53:01.', 'La IP 10.20.0.200 es su IP principal.'):
            self.assertIn(texto, mensajes)
        # la MAC y la IP, suyas; la IP, en Asignada y su principal
        self.assertEqual(MAC.objects.get(direccion=MAC_1).maquina, maquina)
        ip = DireccionIP.objects.get(pk=self.d.ip_revisar.pk)
        self.assertEqual((ip.maquina, ip.estado, maquina.ip_principal), (maquina, 'asignada', ip))
        e = self.recarga()
        self.assertEqual((e.estado, e.maquina, e.revisado_por, e.motivo), ('dado_de_alta', maquina, self.admin, ''))
        self.assertIsNotNone(e.revisado)
        # ya no tiene botones, y volver a darlo de alta lo dice
        ficha = self.abre(e.get_absolute_url())
        self.assertNotContains(ficha, self.url('alta'))
        self.assertNotContains(ficha, self.url('asociar'))
        r = self.client.post(self.url('alta'), {'nombre': 'otra', 'tipo': 'fisica', 'estado': 'activa'}, follow=True)
        self.assertIn('«impresora-planta2» ya está dado de alta: no hay nada que revisar. Si su máquina deja de '
                      'tenerlo, vuelve solo a pendiente.', self.mensajes(r))
        self.assertEqual(Maquina.objects.filter(nombre='otra').count(), 0)
        # el historial de la máquina dice de dónde salió
        evento = modelo_eventos(Maquina).objects.filter(pgh_obj_id=maquina.pk, pgh_label='insert').get()
        self.assertEqual(evento.pgh_context.metadata['motivo'],
                         'Dado de alta desde el descubrimiento («impresora-planta2»)')

    def test_el_modelo_que_ya_esta_en_el_catalogo(self):
        nimbo = Fabricante.objects.create(nombre='Nimbo')
        modelo = Modelo.objects.create(fabricante=nimbo, nombre='NX-200')
        e = apunta(fuente='escaner', mac=MAC_2, nombre='sw-planta3', fabricante_detectado='NIMBO Inc.',
                   modelo_detectado='nx-200', num_serie='To be filled by O.E.M.').equipo
        r = self.abre(self.url('alta', e))
        form = r.context['form']
        # el modelo, el del catálogo; el nº de serie de relleno no se propone
        self.assertEqual((form['modelo'].value(), form['modelo_nuevo'].value(), form['num_serie'].value()),
                         (modelo.pk, None, None))
        # el fabricante que ya está y un modelo que no: solo se crea el modelo
        r = self.client.post(self.url('alta', e), self.datos(r, modelo='', fabricante_nuevo='nimbo',
                                                             modelo_nuevo='NX-300'), follow=True)
        self.assertEqual(Fabricante.objects.filter(nombre__iexact='nimbo').count(), 1)
        maquina = Maquina.objects.get(nombre='sw-planta3')
        self.assertEqual((maquina.modelo.fabricante, maquina.modelo.nombre), (nimbo, 'NX-300'))
        self.assertIn('Se ha creado el modelo «Nimbo NX-300».', self.mensajes(r))
        self.assertFalse(any('fabricante' in m for m in self.mensajes(r)))

    def test_el_modelo_va_con_su_fabricante(self):
        r = self.abre(self.url('alta'))
        r = self.client.post(self.url('alta'), self.datos(r, fabricante_nuevo=''))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].errors['fabricante_nuevo'], ['Falta: el modelo va con su fabricante.'])
        self.assertFalse(Maquina.objects.filter(nombre='impresora-planta2').exists())

    def sin_catalogo(self):
        """Una cuenta que da de alta máquinas (y revisa los equipos descubiertos), pero no crea fabricantes ni
        modelos: «Uso diario» sin esos dos permisos."""
        from django.contrib.auth.models import Group
        diario = self.usuario_con_grupo('Uso diario')
        grupo = Group.objects.create(name='Uso diario sin catálogo')
        grupo.permissions.set(Group.objects.get(name='Uso diario').permissions.exclude(
            content_type__app_label='maquinas', codename__in=('add_fabricante', 'add_modelo')))
        diario.groups.set([grupo])
        return diario

    def test_uso_diario_crea_el_fabricante_y_el_modelo(self):
        """«Uso diario» los crea de pasada, como en la hoja de máquinas; cambiarlos o borrarlos, no."""
        diario = self.usuario_con_grupo('Uso diario')
        self.assertTrue(diario.has_perms(['maquinas.add_fabricante', 'maquinas.add_modelo']))
        self.assertFalse(diario.has_perm('maquinas.change_fabricante') or diario.has_perm('maquinas.delete_modelo'))
        self.client.force_login(diario)
        r = self.abre(self.url('alta'))
        r = self.client.post(self.url('alta'), self.datos(r), follow=True)
        maquina = Maquina.objects.get(nombre='impresora-planta2')
        self.assertEqual(str(maquina.modelo), 'Acme Redes, S.L. Impresora 9000')
        self.assertIn('Se ha creado el fabricante «Acme Redes, S.L.».', self.mensajes(r))

    def test_sin_permiso_para_crear_el_fabricante_y_el_modelo(self):
        """Quien da de alta máquinas pero no puede crear fabricantes ni modelos: sin el modelo nuevo."""
        self.client.force_login(self.sin_catalogo())
        r = self.abre(self.url('alta'))
        r = self.client.post(self.url('alta'), self.datos(r))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].errors['modelo_nuevo'],
                         ['No tienes permiso para crear el modelo «Acme Redes, S.L. Impresora 9000»: elige uno del '
                          'catálogo o déjalo vacío.'])
        self.assertFalse(Maquina.objects.filter(nombre='impresora-planta2').exists())
        self.assertFalse(Fabricante.objects.filter(nombre__icontains='acme').exists())
        self.assertEqual(self.recarga().estado, 'pendiente')
        # sin el modelo nuevo, sí
        r = self.client.post(self.url('alta'), self.datos(r, fabricante_nuevo='', modelo_nuevo=''))
        maquina = Maquina.objects.get(nombre='impresora-planta2')
        self.assertRedirects(r, maquina.get_absolute_url(), fetch_redirect_response=False)
        self.assertIsNone(maquina.modelo)
        self.assertEqual(self.recarga().revisado_por.username, 'uso.diario')

    def test_lo_vio_un_hipervisor(self):
        e = apunta(fuente='snmp_arp', mac=MAC_2, visto_por=self.d.esxi, nombre='vm-nueva',
                   modelo_detectado='Virtual Platform', fabricante_detectado='Acme Redes').equipo
        r = self.abre(self.url('alta', e))
        form = r.context['form']
        self.assertEqual((form['tipo'].value(), form['host'].value(), form['cluster'].value()),
                         ('virtual', self.d.esxi.pk, self.d.cluster.pk))
        self.assertIsNone(form['modelo_nuevo'].value())
        # aunque se escriba un modelo nuevo, en una virtual no se crea
        r = self.client.post(self.url('alta', e), self.datos(r, fabricante_nuevo='Acme Redes', modelo_nuevo='VP'))
        maquina = Maquina.objects.get(nombre='vm-nueva')
        self.assertEqual((maquina.tipo, maquina.host, maquina.cluster, maquina.modelo),
                         ('virtual', self.d.esxi, self.d.cluster, None))
        self.assertFalse(Fabricante.objects.filter(nombre='Acme Redes').exists())
        self.assertEqual(MAC.objects.get(direccion=MAC_2).maquina, maquina)
        # un switch no es un hipervisor: física
        e = apunta(fuente='snmp_macs', mac='00:00:5e:00:53:03', visto_por=self.d.pc).equipo
        self.assertEqual(self.abre(self.url('alta', e)).context['form']['tipo'].value(), 'fisica')

    def test_uno_que_falla_no_deja_nada(self):
        r = self.abre(self.url('alta'))
        datos = self.datos(r)
        antes = (Maquina.objects.count(), Fabricante.objects.count(), Modelo.objects.count(), MAC.objects.count())
        # algo falla después de crear el fabricante, el modelo y la máquina
        with mock.patch.object(revision, '_marca', side_effect=revision.NoSePuede('Se ha cortado.')):
            r = self.client.post(self.url('alta'), datos)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].non_field_errors(), ['Se ha cortado.'])
        self.assertEqual((Maquina.objects.count(), Fabricante.objects.count(), Modelo.objects.count(),
                          MAC.objects.count()), antes)
        ip = DireccionIP.objects.get(pk=self.d.ip_revisar.pk)
        self.assertEqual((ip.maquina, ip.estado), (None, 'revisar'))
        self.assertEqual(self.recarga().estado, 'pendiente')
        # su MAC pasa a ser de otra máquina entre que se abre el formulario y se guarda: no se crea nada
        MAC.objects.create(direccion=MAC_1, maquina=self.d.vm)
        r = self.client.post(self.url('alta'), datos)
        self.assertEqual(r.context['form'].non_field_errors(),
                         ['La MAC 00:00:5E:00:53:01 ya es de «srv-web»: no se cambia nada. Si es de esa máquina, '
                          'asócialo a ella.'])
        self.assertEqual((Maquina.objects.count(), Fabricante.objects.count(), Modelo.objects.count()), antes[:3])
        # y la página ya no se abre: lo dice en la ficha
        r = self.client.get(self.url('alta'), follow=True)
        self.assertRedirects(r, self.equipo.get_absolute_url())
        self.assertIn('La MAC 00:00:5E:00:53:01 ya es de «srv-web»: no se cambia nada. Si es de esa máquina, '
                      'asócialo a ella.', self.mensajes(r))

    def test_volver_a_verlo_y_que_su_maquina_desaparezca(self):
        """Con una máquina dada de alta desde aquí: al borrarla, vuelve a pendiente al verlo otra vez."""
        r = self.abre(self.url('alta'))
        self.client.post(self.url('alta'), self.datos(r, fabricante_nuevo='', modelo_nuevo=''))
        maquina = Maquina.objects.get(nombre='impresora-planta2')
        self.assertFalse(apunta(fuente='escaner', mac=MAC_1, ip='10.20.0.200').nuevo)
        self.assertEqual(self.recarga().estado, 'dado_de_alta')
        maquina.delete()
        apunta(fuente='escaner', mac=MAC_1)
        e = self.recarga()
        self.assertEqual(e.estado, 'pendiente')
        self.assertContains(self.abre(e.get_absolute_url()), '«impresora-planta2», que ya no existe,')


class Asociar(Revisar):
    def asocia(self, maquina, equipo=None, **extra):
        return self.client.post(self.url('asociar', equipo), {'maquina': maquina.pk, **extra}, follow=True)

    def test_la_ip_pasa_a_principal_si_no_tenia(self):
        pc = self.d.pc
        self.assertIsNone(pc.ip_principal)
        r = self.asocia(pc)
        self.assertRedirects(r, self.equipo.get_absolute_url())
        self.assertIn('«impresora-planta2» asociado a «OFICINAPC042».', self.mensajes(r))
        pc.refresh_from_db()
        ip = DireccionIP.objects.get(pk=self.d.ip_revisar.pk)
        self.assertEqual((ip.maquina, ip.estado, pc.ip_principal), (pc, 'asignada', ip))
        self.assertEqual(MAC.objects.get(direccion=MAC_1).maquina, pc)
        e = self.recarga()
        self.assertEqual((e.estado, e.maquina, e.revisado_por), ('asociado', pc, self.admin))
        # el historial de la IP dice por qué cambió
        evento = modelo_eventos(DireccionIP).objects.filter(pgh_obj_id=ip.pk).order_by('-pgh_id').first()
        self.assertEqual(evento.pgh_context.metadata['motivo'],
                         'Asociado desde el descubrimiento («impresora-planta2»)')

    def test_no_pisa_la_principal_que_ya_tiene(self):
        vm = self.d.vm
        r = self.asocia(vm)
        self.assertIn('Su IP principal sigue siendo 10.20.0.145: la IP 10.20.0.200 es una más.', self.mensajes(r))
        vm.refresh_from_db()
        self.assertEqual(vm.ip_principal, self.d.ip_vm)
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_revisar.pk).maquina, vm)

    def test_una_ip_en_conflicto_se_queda_en_conflicto(self):
        DireccionIP.objects.filter(pk=self.d.ip_revisar.pk).update(estado='conflicto')
        IPEnConflicto.objects.create(ip='10.20.0.200', estado_anterior='revisar', motivo='Dos MACs a la vez')
        r = self.abre(self.url('asociar'))
        self.assertContains(r, 'se queda en «Conflicto de IP» mientras el escáner lo vea')
        r = self.asocia(self.d.pc)
        self.assertIn('La IP 10.20.0.200 es suya, pero se queda en «Conflicto de IP» mientras el escáner lo vea; al '
                      'acabar el conflicto, pasa a Asignada.', self.mensajes(r))
        ip = DireccionIP.objects.get(pk=self.d.ip_revisar.pk)
        self.assertEqual((ip.maquina, ip.estado), (self.d.pc, 'conflicto'))
        self.assertEqual(IPEnConflicto.objects.get(ip='10.20.0.200').estado_anterior, 'asignada')

    def test_la_mac_o_la_ip_de_otra_maquina(self):
        MAC.objects.create(direccion=MAC_1, maquina=self.d.vm)
        r = self.asocia(self.d.pc)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].non_field_errors(),
                         ['La MAC 00:00:5E:00:53:01 ya es de «srv-web»: no se cambia nada. Si es de esa máquina, '
                          'asócialo a ella.'])
        self.assertEqual((self.recarga().estado, DireccionIP.objects.get(pk=self.d.ip_revisar.pk).maquina),
                         ('pendiente', None))
        # a la suya, sí
        self.asocia(self.d.vm)
        self.assertEqual(self.recarga().maquina, self.d.vm)
        # la IP de otra máquina (un equipo con otra MAC en la IP del PC)
        e = apunta(fuente='escaner', mac=MAC_2, ip='10.20.0.171').equipo
        self.assertEqual(e.ip, self.d.ip_pc)
        r = self.asocia(self.d.vm, e)
        self.assertEqual(r.context['form'].non_field_errors(),
                         ['La IP 10.20.0.171 ya es de «OFICINAPC042»: no se cambia nada.'])
        self.assertFalse(MAC.objects.filter(direccion=MAC_2).exists())
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_pc.pk).maquina, self.d.pc)

    def test_una_mac_suelta_pasa_a_la_maquina(self):
        suelta = MAC.objects.create(direccion=MAC_1, descripcion='Vista en el switch')
        self.assertContains(self.abre(self.url('asociar')),
                            'La MAC 00:00:5E:00:53:01, que estaba registrada sin máquina, pasa a ser suya.')
        r = self.asocia(self.d.pc)
        self.assertIn('La MAC 00:00:5E:00:53:01, que estaba registrada sin máquina, ahora es suya.', self.mensajes(r))
        suelta.refresh_from_db()
        self.assertEqual((suelta.maquina, suelta.descripcion), (self.d.pc, 'Vista en el switch'))
        self.assertEqual(MAC.objects.filter(direccion=MAC_1).count(), 1)

    def test_propone_la_maquina_por_su_nº_de_serie_o_por_su_nombre(self):
        por_serie = apunta(fuente='escaner', mac=MAC_2, nombre='oficinapc042', num_serie='serie-0001').equipo
        r = self.abre(self.url('asociar', por_serie))
        self.assertEqual(r.context['form']['maquina'].value(), self.d.esxi.pk)
        self.assertContains(r, '(su nº de serie)')
        # sin nº de serie que sirva, por el nombre (sin mayúsculas, y con o sin el dominio)
        for nombre, maquina in (('OFICINAPC042', self.d.pc), ('oficinapc042.example.org', self.d.pc),
                                ('srv-web.example.org', self.d.vm)):
            with self.subTest(nombre):
                EquipoDescubierto.objects.filter(pk=por_serie.pk).update(nombre=nombre, num_serie='Default string')
                r = self.abre(self.url('asociar', por_serie))
                self.assertEqual(r.context['form']['maquina'].value(), maquina.pk)
                self.assertContains(r, '(su nombre)')
        # dos que se llaman igual (sin el dominio): no propone ninguna
        Maquina.objects.create(nombre='SRV-WEB.example.net', tipo='fisica')
        self.assertIsNone(self.abre(self.url('asociar', por_serie)).context['form']['maquina'].value())
        # y en la lista y la ficha
        EquipoDescubierto.objects.filter(pk=por_serie.pk).update(nombre='OFICINAPC042.example.org')
        self.assertContains(self.abre(url_de(EquipoDescubierto, 'lista')), '(su nombre)')
        self.assertContains(self.abre(por_serie.get_absolute_url()), 'Se propone asociarlo a')
        # su MAC ya es de una máquina: solo se puede asociar a ella, y es la que se propone, antes que las demás
        EquipoDescubierto.objects.filter(pk=por_serie.pk).update(num_serie='serie-0001')
        MAC.objects.create(direccion=MAC_2, maquina=self.d.vm)
        r = self.abre(self.url('asociar', por_serie))
        self.assertEqual(r.context['form']['maquina'].value(), self.d.vm.pk)
        self.assertContains(r, '(su MAC)')
        self.assertContains(r, 'La MAC 00:00:5E:00:53:02 ya es de «srv-web»: solo se puede asociar a ella.')
        self.assertContains(self.abre(url_de(EquipoDescubierto, 'lista')), '(su MAC)')

    def test_un_nombre_que_es_una_ip_no_se_corta(self):
        """Sin nombre, alguna herramienta da la IP: «10.20.0.5» no es «10» (y no propone la máquina «10.20.0.9»)."""
        from .catalogo import calcula, corto
        self.assertEqual((corto('PC01.example.org'), corto('10.20.0.5'), corto('2001:db8::5')),
                         ('pc01', '10.20.0.5', '2001:db8::5'))
        Maquina.objects.create(nombre='10.20.0.9', tipo='fisica')
        EquipoDescubierto.objects.filter(pk=self.equipo.pk).update(nombre='10.20.0.5', num_serie='')
        self.assertIsNone(calcula([self.recarga()])[self.equipo.pk].propuesta)

    def test_un_ignorado_se_asocia_directamente(self):
        revision.ignora(self.equipo, 'Parecía de una visita', self.admin)
        self.assertContains(self.abre(self.equipo.get_absolute_url()), self.url('asociar'))
        self.asocia(self.d.pc)
        e = self.recarga()
        self.assertEqual((e.estado, e.maquina, e.motivo), ('asociado', self.d.pc, ''))


class Ignorar(Revisar):
    def test_ignorar_pide_el_motivo(self):
        r = self.client.post(self.url('ignorar'), {'motivo': '   '})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].errors['motivo'],
                         ['Di por qué se ignora: es lo que verá quien lo revise después.'])
        self.assertEqual(self.recarga().estado, 'pendiente')
        with self.assertRaises(revision.NoSePuede):
            revision.ignora(self.equipo, '', self.admin)
        r = self.client.post(self.url('ignorar'), {'motivo': 'Móvil de un invitado'}, follow=True)
        self.assertRedirects(r, self.equipo.get_absolute_url())
        e = self.recarga()
        self.assertEqual((e.estado, e.motivo, e.revisado_por, e.maquina), ('ignorado', 'Móvil de un invitado',
                                                                           self.admin, None))
        # nada del inventario cambia
        self.assertFalse(MAC.objects.filter(direccion=MAC_1).exists())
        self.assertIsNone(DireccionIP.objects.get(pk=self.d.ip_revisar.pk).maquina)
        ficha = self.abre(e.get_absolute_url())
        self.assertContains(ficha, 'Ignorado: Móvil de un invitado')
        self.assertContains(ficha, 'Volver a pendientes')
        self.assertNotContains(ficha, self.url('ignorar'))
        # otra vez: ya está ignorado
        r = self.client.post(self.url('ignorar'), {'motivo': 'Otra vez'}, follow=True)
        self.assertIn('«impresora-planta2» ya está ignorado: solo se ignora uno pendiente.', self.mensajes(r))
        self.assertEqual(self.recarga().motivo, 'Móvil de un invitado')
        # el historial dice por qué
        evento = modelo_eventos(EquipoDescubierto).objects.filter(pgh_obj_id=e.pk).order_by('-pgh_id').first()
        self.assertEqual(evento.pgh_context.metadata['motivo'], 'Ignorado: Móvil de un invitado')

    def test_volver_a_pendientes(self):
        revision.ignora(self.equipo, 'Equipo de pruebas del proveedor', self.admin)
        self.assertEqual(self.client.get(self.url('pendiente')).status_code, 405)
        r = self.client.post(self.url('pendiente'), follow=True)
        self.assertIn('«impresora-planta2» vuelve a pendientes.', self.mensajes(r))
        e = self.recarga()
        self.assertEqual((e.estado, e.motivo, e.revisado_por, e.revisado), ('pendiente', '', None, None))
        self.assertFalse(e.volvio())        # no dice que se revisó con una máquina
        r = self.client.post(self.url('pendiente'), follow=True)
        self.assertIn('«impresora-planta2» no está ignorado: no hay nada que deshacer.', self.mensajes(r))
        # y un ignorado se puede dar de alta directamente
        revision.ignora(self.equipo, 'Me equivoqué', self.admin)
        r = self.abre(self.url('alta'))
        self.client.post(self.url('alta'), self.datos(r))
        self.assertEqual(self.recarga().estado, 'dado_de_alta')


class Permisos(Revisar):
    def test_uso_diario_revisa(self):
        diario = self.usuario_con_grupo('Uso diario')
        self.client.force_login(diario)
        ficha = self.abre(self.equipo.get_absolute_url())
        for accion in ('alta', 'asociar', 'ignorar'):
            self.assertContains(ficha, self.url(accion))
            self.abre(self.url(accion))
        self.client.post(self.url('asociar'), {'maquina': self.d.pc.pk})
        self.assertEqual((self.recarga().estado, self.equipo.revisado_por), ('asociado', diario))

    def test_solo_lectura_no(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        ficha = self.abre(self.equipo.get_absolute_url())
        for accion in ('alta', 'asociar', 'ignorar', 'pendiente'):
            self.assertNotContains(ficha, self.url(accion))
            with self.subTest(accion):
                if accion != 'pendiente':
                    self.abre(self.url(accion), 403)
                datos = {'maquina': self.d.pc.pk, 'motivo': 'x', 'nombre': 'x', 'tipo': 'fisica', 'estado': 'activa'}
                self.assertEqual(self.client.post(self.url(accion), datos).status_code, 403)
        e = self.recarga()
        self.assertEqual((e.estado, e.maquina, e.motivo), ('pendiente', None, ''))
        self.assertFalse(Maquina.objects.filter(nombre='x').exists())

    def test_cada_boton_pide_lo_suyo(self):
        """Revisar sin poder crear máquinas: ignora, pero no da de alta; sin poder añadir MACs, no asocia."""
        usuario = get_user_model().objects.create_user('revisora', '', None)
        usuario.user_permissions.add(*Permission.objects.filter(
            codename__in=['view_equipodescubierto', 'change_equipodescubierto', 'view_maquina', 'change_maquina',
                          'change_direccionip']))
        self.client.force_login(usuario)
        ficha = self.abre(self.equipo.get_absolute_url())
        self.assertNotContains(ficha, self.url('alta'))
        self.assertContains(ficha, self.url('asociar'))
        self.abre(self.url('alta'), 403)
        r = self.client.post(self.url('asociar'), {'maquina': self.d.pc.pk})
        self.assertEqual(r.context['form'].non_field_errors(),
                         ['No tienes permiso para añadir MACs: no se cambia nada.'])
        self.assertEqual(self.recarga().estado, 'pendiente')
        # sin poder cambiar máquinas, tampoco asocia (ni sale el botón)
        usuario.user_permissions.remove(Permission.objects.get(codename='change_maquina'))
        usuario = get_user_model().objects.get(pk=usuario.pk)
        self.client.force_login(usuario)
        self.assertNotContains(self.abre(self.equipo.get_absolute_url()), self.url('asociar'))
        self.abre(self.url('asociar'), 403)
        self.client.post(self.url('ignorar'), {'motivo': 'No es nuestro'})
        self.assertEqual(self.recarga().estado, 'ignorado')
        # dar de alta, con las MACs pero sin poder cambiar direcciones IP: lo dice antes de rellenar el formulario
        self.client.force_login(self.admin)
        datos = self.datos(self.abre(self.url('alta')), fabricante_nuevo='', modelo_nuevo='')
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=['add_maquina', 'add_mac']))
        usuario.user_permissions.remove(Permission.objects.get(codename='change_direccionip'))
        self.client.force_login(get_user_model().objects.get(pk=usuario.pk))
        r = self.client.get(self.url('alta'), follow=True)
        self.assertRedirects(r, self.equipo.get_absolute_url())
        self.assertIn('No tienes permiso para cambiar direcciones IP: no se cambia nada.', self.mensajes(r))
        # y al guardar (el formulario se abrió antes de perder el permiso), no se crea nada
        r = self.client.post(self.url('alta'), datos)
        self.assertEqual(r.context['form'].non_field_errors(),
                         ['No tienes permiso para cambiar direcciones IP: no se cambia nada.'])
        self.assertFalse(Maquina.objects.filter(nombre='impresora-planta2').exists())


class Formulario(Revisar):
    def test_lo_detectado_se_corrige_y_la_ip_solo_sin_maquina(self):
        r = self.abre(url_de(EquipoDescubierto, 'editar', self.equipo.pk))
        form = r.context['form']
        self.assertEqual(set(form.fields), {'mac', 'ip', *DETECTADOS, 'comentarios'})
        for nombre in ('mac', 'ip', *DETECTADOS):
            self.assertIn(LO_RELLENA, form.fields[nombre].help_text)
        self.assertIn('Hostname, DNS o NetBIOS. Lo rellena el descubrimiento.', form.fields['nombre'].help_text)
        ips = set(form.fields['ip'].queryset)
        self.assertIn(self.d.ip_revisar, ips)
        self.assertIn(self.d.ip_candidata, ips)
        self.assertNotIn(self.d.ip_pc, ips)
        self.assertNotIn(self.d.ip_vm, ips)
        datos = {'mac': MAC_1, 'ip': self.d.ip_pc.pk, 'nombre': 'corregido', 'comentarios': ''}
        r = self.client.post(url_de(EquipoDescubierto, 'editar', self.equipo.pk), datos)
        self.assertEqual(r.context['form'].errors['ip'],
                         ['Esa IP no se puede elegir: es de una máquina (asócialo a ella) o no existe.'])
        # la que ya tiene sí se ofrece, aunque ahora sea de una máquina (asociado: la IP es de esa máquina)
        self.client.post(self.url('asociar'), {'maquina': self.d.pc.pk})
        r = self.abre(url_de(EquipoDescubierto, 'editar', self.equipo.pk))
        self.assertIn(self.d.ip_revisar, set(r.context['form'].fields['ip'].queryset))
        datos.update(ip=self.d.ip_revisar.pk)
        r = self.client.post(url_de(EquipoDescubierto, 'editar', self.equipo.pk), datos)
        self.assertEqual(r.status_code, 302)
        e = self.recarga()
        self.assertEqual((e.nombre, e.estado, e.maquina), ('corregido', 'asociado', self.d.pc))

    def test_la_ip_con_vrf_en_conflicto_no_toca_la_de_la_tabla_global(self):
        """El escáner solo ve la tabla global: una IP de una VRF no cambia el conflicto de la global."""
        ip = DireccionIP.objects.create(direccion=inet('10.20.0.200/23'), vrf=self.d.vrf, estado='conflicto')
        IPEnConflicto.objects.create(ip='10.20.0.200', estado_anterior='revisar')
        e = apunta(fuente='escaner', mac=MAC_2, ip=ip).equipo
        self.client.post(self.url('asociar', e), {'maquina': self.d.pc.pk})
        ip.refresh_from_db()
        self.assertEqual((ip.maquina, ip.estado), (self.d.pc, 'conflicto'))
        self.assertEqual(IPEnConflicto.objects.get(ip='10.20.0.200').estado_anterior, 'revisar')
        self.assertEqual(reverse('descubrimiento:equipodescubierto_asociar', args=[e.pk]), self.url('asociar', e))
