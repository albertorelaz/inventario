"""
Pruebas de las MACs vistas y los enlaces: sus reglas (el puerto, del switch o del equipo; A y B al revés es el mismo
enlace; un puerto en un solo enlace), «Es enlace» calculado (switch–switch sí; switch–hipervisor y switch–teléfono
no), borrar un puerto sin perder su enlace ni sus MACs vistas y no pasarlo a otra máquina, los permisos de los
dos grupos, sus páginas y que sus listas no hacen una consulta por fila. Sus plantillas, en tests_plantillas.py.
"""
import csv
import io
from datetime import timedelta

import pghistory
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from maquinas.models import MAC, CategoriaMaquina, Maquina
from nucleo.historial import eventos
from nucleo.menu import MENU
from nucleo.pruebas import ConsultasFijas, PruebaWeb

from .formularios import EnlaceFormulario, PuertoRedFormulario
from .models import Enlace, MacVista, PuertoRed

PUERTOS = reverse('conexiones:puertored_lista')
VISTAS = reverse('conexiones:macvista_lista')
ENLACES = reverse('conexiones:enlace_lista')


class ConRed(PruebaWeb):
    """Dos switches, un teléfono IP y el hipervisor de los datos de las pruebas, con sus puertos."""

    def setUp(self):
        super().setUp()
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.core = Maquina.objects.create(nombre='sw-core', categoria=categoria['Switch'])
        self.planta = Maquina.objects.create(nombre='sw-planta1', categoria=categoria['Switch'])
        self.telefono = Maquina.objects.create(nombre='tel-0012', categoria=categoria['Teléfono IP'])
        self.core_48 = PuertoRed.objects.create(maquina=self.core, puerto='Gi1/0/48')
        self.core_47 = PuertoRed.objects.create(maquina=self.core, puerto='Gi1/0/47')
        self.core_10 = PuertoRed.objects.create(maquina=self.core, puerto='Gi1/0/10')
        self.planta_48 = PuertoRed.objects.create(maquina=self.planta, puerto='Gi1/0/48')
        self.planta_12 = PuertoRed.objects.create(maquina=self.planta, puerto='Gi1/0/12')
        self.planta_5 = PuertoRed.objects.create(maquina=self.planta, puerto='Gi1/0/5')
        self.telefono_lan = PuertoRed.objects.create(maquina=self.telefono, puerto='LAN')

    def enlaces(self, *puertos):
        """Los «Es enlace» calculados de esos puertos, como los da la lista (y su filtro, que tiene que coincidir)."""
        anotados = dict(PuertoRed.objects.filter(pk__in=[p.pk for p in puertos]).con_es_enlace()
                        .values_list('pk', 'es_enlace'))
        filtrados = set(PuertoRed.objects.enlaces().filter(pk__in=[p.pk for p in puertos]).values_list('pk', flat=True))
        self.assertEqual({pk for pk, es in anotados.items() if es}, filtrados)
        return [anotados[p.pk] for p in puertos]


class ReglasDeLasMacsVistas(ConRed):
    def test_el_puerto_es_de_ese_switch(self):
        vista = MacVista(switch=self.core, puerto=self.planta_12, mac='02:00:00:00:01:01')
        with self.assertRaisesMessage(ValidationError, 'Ese puerto es de «sw-planta1»: tiene que ser uno del switch '
                                                       '«sw-core».'):
            vista.full_clean()
        MacVista(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:01').full_clean()
        MacVista(switch=self.planta, mac='02:00:00:00:01:01').full_clean()        # sin puerto: un puerto interno

    def test_la_misma_vista_no_se_repite_tampoco_sin_puerto_ni_vlan(self):
        MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:01', vlan=10)
        MacVista.objects.create(switch=self.planta, mac='02:00:00:00:01:01')
        for puerto, vlan in ((self.planta_12, 10), (None, None)):
            with self.subTest(puerto=puerto, vlan=vlan):
                repetida = MacVista(switch=self.planta, puerto=puerto, mac='02-00-00-00-01-01', vlan=vlan)
                with self.assertRaisesMessage(ValidationError, 'Ese switch ya tiene esa MAC vista en ese puerto y esa '
                                                               'VLAN.'):
                    repetida.full_clean()
                with transaction.atomic(), self.assertRaises(IntegrityError):      # y la base tampoco lo deja
                    MacVista.objects.create(switch=self.planta, puerto=puerto, mac='02:00:00:00:01:01', vlan=vlan)
        # en otra VLAN o en otro puerto, es otra
        MacVista(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:01', vlan=20).full_clean()
        MacVista(switch=self.planta, puerto=self.planta_5, mac='02:00:00:00:01:01', vlan=10).full_clean()

    def test_a_mano_por_defecto_y_la_ultima_vez_no_cuenta_como_cambio(self):
        vista = MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:01')
        self.assertEqual((vista.origen, vista.get_origen_display()), ('a_mano', 'A mano'))
        self.assertLess(vista.ultima_vez - vista.primera_vez, timedelta(seconds=1))        # al darla de alta, ahora
        with pghistory.context(usuario='SNMP'):
            vista.ultima_vez = timezone.now()
            vista.save()
        self.assertEqual([e['accion'] for e in eventos(vista)], ['Alta'])
        vista.vlan = 30
        vista.save()
        self.assertEqual(eventos(vista)[0]['cambios'], [('VLAN', '—', '30')])

    def test_la_maquina_que_tiene_esa_mac(self):
        vista = MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac=self.d.mac_pc.direccion)
        self.assertEqual(vista.maquina, self.d.pc)
        self.assertIsNone(MacVista(switch=self.planta, mac='02:00:00:00:09:09').maquina)


class ReglasDeLosEnlaces(ConRed):
    def test_cada_puerto_de_su_equipo_y_dos_equipos_distintos(self):
        enlace = Enlace(equipo_a=self.core, puerto_a=self.planta_48, equipo_b=self.planta, puerto_b=self.core_48)
        with self.assertRaises(ValidationError) as error:
            enlace.full_clean()
        self.assertEqual(error.exception.message_dict, {
            'puerto_a': ['Ese puerto es de «sw-planta1»: tiene que ser uno del equipo A.'],
            'puerto_b': ['Ese puerto es de «sw-core»: tiene que ser uno del equipo B.']})
        consigo = Enlace(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.core, puerto_b=self.core_47)
        with self.assertRaisesMessage(ValidationError, 'Un enlace une dos equipos distintos.'):
            consigo.full_clean()
        with transaction.atomic(), self.assertRaises(IntegrityError):              # y la base tampoco lo deja
            Enlace.objects.create(equipo_a=self.core, equipo_b=self.core)
        Enlace(equipo_a=self.core, equipo_b=self.planta).full_clean()             # sin puertos, sí

    def test_un_puerto_en_un_solo_enlace(self):
        Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta, puerto_b=self.planta_48)
        # el mismo puerto, de B en otro enlace
        otro = Enlace(equipo_a=self.telefono, equipo_b=self.core, puerto_b=self.core_48)
        with self.assertRaisesMessage(ValidationError, 'Ese puerto ya está en otro enlace: «sw-core · Gi1/0/48 ↔ '
                                                       'sw-planta1 · Gi1/0/48».'):
            otro.full_clean()
        with transaction.atomic(), self.assertRaises(IntegrityError):
            Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.telefono)

    def test_a_y_b_al_reves_es_el_mismo(self):
        Enlace.objects.create(equipo_a=self.core, equipo_b=self.planta, medio='fibra')
        for a, b in ((self.planta, self.core), (self.core, self.planta)):
            with self.subTest(a=a.nombre), self.assertRaisesMessage(
                    ValidationError, 'Ya está ese enlace: «sw-core ↔ sw-planta1» (también cuenta con A y B al revés).'):
                Enlace(equipo_a=a, equipo_b=b).full_clean()
        # con un puerto que el otro no tiene, es otro cable entre los dos
        Enlace(equipo_a=self.planta, puerto_a=self.planta_48, equipo_b=self.core).full_clean()

    def test_formulario_con_los_puertos_de_cada_equipo(self):
        formulario = EnlaceFormulario(initial={'equipo_a': self.core.pk})
        html = str(formulario['puerto_a'])
        self.assertIn('data-inv-depende="equipo_a"', html)
        self.assertIn(f'value="{self.core_48.pk}" data-de="{self.core.pk}"', html)
        self.assertIn(f'value="{self.planta_48.pk}" data-de="{self.planta.pk}"', html)
        self.assertIn('data-inv-depende="equipo_b"', str(formulario['puerto_b']))
        # el de otro equipo, con el error que lo explica
        malo = EnlaceFormulario(data={'equipo_a': self.core.pk, 'puerto_a': self.planta_48.pk,
                                      'equipo_b': self.planta.pk, 'medio': 'fibra'})
        self.assertFalse(malo.is_valid())
        self.assertEqual(malo.errors['puerto_a'], ['Ese puerto es de «sw-planta1»: tiene que ser uno del equipo A.'])
        bueno = EnlaceFormulario(data={'equipo_a': self.core.pk, 'puerto_a': self.core_48.pk,
                                       'equipo_b': self.planta.pk, 'puerto_b': self.planta_48.pk, 'medio': 'fibra'})
        self.assertTrue(bueno.is_valid(), bueno.errors)
        enlace = bueno.save()
        self.assertEqual((enlace.origen, enlace.ultima_vez), ('a_mano', None))


class EsEnlace(ConRed):
    """Solo marca el puerto el enlace cuyos dos extremos son equipos de red."""

    def test_entre_dos_switches(self):
        Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta, puerto_b=self.planta_48)
        self.assertEqual(self.enlaces(self.core_48, self.planta_48, self.planta_12), [True, True, False])

    def test_con_un_hipervisor_o_un_telefono_no(self):
        Enlace.objects.create(equipo_a=self.planta, puerto_a=self.planta_12, equipo_b=self.d.esxi,
                              puerto_b=self.d.puerto_esxi)
        Enlace.objects.create(equipo_a=self.telefono, puerto_a=self.telefono_lan, equipo_b=self.planta,
                              puerto_b=self.planta_5)
        self.assertEqual(self.enlaces(self.planta_12, self.d.puerto_esxi, self.planta_5, self.telefono_lan),
                         [False, False, False, False])

    def test_la_marca_a_mano_siempre(self):
        self.planta_5.es_enlace_manual = True
        self.planta_5.save()
        self.assertEqual(self.enlaces(self.planta_5), [True])

    def test_se_quita_al_quitar_el_enlace_o_mover_el_cable(self):
        enlace = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                       puerto_b=self.planta_48)
        enlace.puerto_a = self.core_47          # el cable, a otro puerto
        enlace.save()
        self.assertEqual(self.enlaces(self.core_48, self.core_47), [False, True])
        enlace.delete()
        self.assertEqual(self.enlaces(self.core_47, self.planta_48), [False, False])

    def test_sin_equipos_de_red_ninguno(self):
        # un «Switch» en Dispositivos con el icono de una impresora (en Comunicaciones y seguridad sería de red)
        CategoriaMaquina.objects.filter(nombre='Switch').update(icono_propio='ti-printer', tipo='dispositivo')
        Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta, puerto_b=self.planta_48)
        self.assertEqual(self.enlaces(self.core_48, self.planta_48), [False, False])

    def test_en_la_lista_el_filtro_y_la_ficha(self):
        enlace = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                       puerto_b=self.planta_48)
        Enlace.objects.create(equipo_a=self.planta, puerto_a=self.planta_5, equipo_b=self.telefono)
        r = self.abre(f'{PUERTOS}?maquina={self.planta.pk}&es_enlace=true')
        self.assertEqual([f.record for f in r.context['table'].rows], [self.planta_48])
        datos = {c['etiqueta']: c['valor'] for c in self.abre(self.planta_48.get_absolute_url()).context['campos']}
        self.assertEqual(datos['Es enlace'], 'Sí (su enlace une dos equipos de red)')
        self.assertIn('sw-core · Gi1/0/48', datos['Enlace con'])
        self.assertIn(enlace.get_absolute_url(), datos['Enlace con'])
        datos = {c['etiqueta']: c['valor'] for c in self.abre(self.planta_5.get_absolute_url()).context['campos']}
        self.assertIsNone(datos['Es enlace'])
        self.assertIn('tel-0012', datos['Enlace con'])
        marca = {c['etiqueta']: c['valor'] for c in self.abre(enlace.get_absolute_url()).context['campos']}
        self.assertEqual(marca['Marca sus puertos como enlace'], 'Sí: sus dos extremos son equipos de red')


class BorrarYMoverUnPuerto(ConRed):
    """Borrar un puerto sin perder su enlace ni sus MACs vistas, y no pasar a otra máquina uno que los tiene."""

    def test_su_enlace_se_queda_sin_el(self):
        enlace = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                       puerto_b=self.planta_48, medio='fibra')
        self.client.post(reverse('conexiones:puertored_borrar', args=[self.core_48.pk]))
        enlace.refresh_from_db()
        self.assertEqual((enlace.equipo_a, enlace.puerto_a, enlace.puerto_b, enlace.medio),
                         (self.core, None, self.planta_48, 'fibra'))

    def test_y_si_queda_igual_que_otro_se_unen(self):
        antiguo = Enlace.objects.create(equipo_a=self.planta, equipo_b=self.core, medio='', origen='lldp',
                                        ultima_vez=timezone.now() - timedelta(days=3), comentarios='Por la bandeja 2')
        nuevo = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                      medio='fibra', origen='plantilla', comentarios='Latiguillo azul')
        self.core_48.delete()
        self.assertFalse(Enlace.objects.filter(pk=nuevo.pk).exists())
        antiguo.refresh_from_db()
        self.assertEqual((antiguo.medio, antiguo.origen), ('fibra', 'plantilla'))     # el que no borra la limpieza
        self.assertTrue(antiguo.comentarios.startswith('Por la bandeja 2\n\nUnido con otro enlace igual'))
        self.assertIn('al borrar el puerto «sw-core · Gi1/0/48»', antiguo.comentarios)
        self.assertIn('Sus comentarios: Latiguillo azul', antiguo.comentarios)
        self.assertEqual(Enlace.objects.de_maquina(self.core).count(), 1)

    def test_sus_macs_vistas_se_quedan_sin_puerto(self):
        ayer, hoy = timezone.now() - timedelta(days=1), timezone.now()
        suelta = MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:01', vlan=10)
        # la misma MAC ya vista sin puerto en ese switch y esa VLAN: es la misma vista
        MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:02', vlan=10,
                                primera_vez=ayer, ultima_vez=hoy)
        sin_puerto = MacVista.objects.create(switch=self.planta, mac='02:00:00:00:01:02', vlan=10,
                                             primera_vez=hoy, ultima_vez=hoy - timedelta(hours=2))
        self.planta_12.delete()
        suelta.refresh_from_db()
        self.assertIsNone(suelta.puerto)
        sin_puerto.refresh_from_db()
        self.assertEqual((sin_puerto.primera_vez, sin_puerto.ultima_vez), (ayer, hoy))
        self.assertEqual(MacVista.objects.filter(switch=self.planta).count(), 2)

    def test_varios_a_la_vez_y_con_su_maquina(self):
        for puerto in (self.planta_12, self.planta_5):          # la misma MAC, que se movió de un puerto a otro
            MacVista.objects.create(switch=self.planta, puerto=puerto, mac='02:00:00:00:01:01', vlan=10)
        uplink = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                       puerto_b=self.planta_48)
        PuertoRed.objects.filter(pk__in=[self.planta_12.pk, self.planta_5.pk, self.planta_48.pk]).delete()
        self.assertEqual(list(MacVista.objects.filter(switch=self.planta).values_list('puerto', 'vlan')), [(None, 10)])
        uplink.refresh_from_db()
        self.assertEqual((uplink.puerto_a, uplink.puerto_b), (self.core_48, None))
        # con su máquina se va todo lo suyo, aunque sus MACs vistas chocarían al quedarse sin puerto
        for nombre in ('Gi1/0/1', 'Gi1/0/2'):
            puerto = PuertoRed.objects.create(maquina=self.planta, puerto=nombre)
            MacVista.objects.create(switch=self.planta, puerto=puerto, mac='02:00:00:00:01:01', vlan=10)
        Enlace.objects.create(equipo_a=self.planta, puerto_a=puerto, equipo_b=self.telefono, puerto_b=self.telefono_lan)
        planta = self.planta.pk
        self.planta.delete()
        self.assertFalse(MacVista.objects.filter(switch=planta).exists())
        self.assertFalse(Enlace.objects.filter(pk=uplink.pk).exists())
        self.assertFalse(Enlace.objects.de_maquina(self.telefono).exists())
        self.assertTrue(PuertoRed.objects.filter(pk=self.telefono_lan.pk).exists())

    def test_no_se_pasa_a_otra_maquina_con_enlace_o_macs_vistas(self):
        datos = {'maquina': self.core.pk, 'puerto': 'Gi1/0/99'}
        MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:01')
        MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:02')
        Enlace.objects.create(equipo_a=self.planta, puerto_a=self.planta_12, equipo_b=self.telefono)
        formulario = PuertoRedFormulario(data=datos, instance=self.planta_12)
        self.assertFalse(formulario.is_valid())
        self.assertEqual(formulario.errors['maquina'], [
            'No se puede pasar a otra máquina: tiene un enlace y 2 MACs vistas de «sw-planta1». Da de alta el puerto '
            'en la otra máquina.'])
        # el mismo puerto, en su máquina, se puede cambiar; y uno sin nada, se puede pasar
        self.assertTrue(PuertoRedFormulario(data={**datos, 'maquina': self.planta.pk}, instance=self.planta_12)
                        .is_valid())
        mover = PuertoRedFormulario(data=datos, instance=self.planta_5)
        self.assertTrue(mover.is_valid(), mover.errors)


class Permisos(ConRed):
    """«Uso diario» apunta enlaces; las MACs vistas, solo la administración."""

    def test_uso_diario_crea_cambia_y_borra_enlaces(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        r = self.client.post(reverse('conexiones:enlace_nuevo'), {
            'equipo_a': self.core.pk, 'puerto_a': self.core_10.pk, 'equipo_b': self.d.esxi.pk, 'medio': 'cobre'})
        self.assertEqual(r.status_code, 302)
        enlace = Enlace.objects.get(puerto_a=self.core_10)
        r = self.client.post(reverse('conexiones:enlace_editar', args=[enlace.pk]), {
            'equipo_a': self.core.pk, 'puerto_a': self.core_10.pk, 'equipo_b': self.d.esxi.pk,
            'puerto_b': self.d.puerto_esxi.pk, 'medio': 'cobre'})
        self.assertEqual(r.status_code, 302)
        enlace.refresh_from_db()
        self.assertEqual(enlace.puerto_b, self.d.puerto_esxi)
        self.client.post(reverse('conexiones:enlace_borrar', args=[enlace.pk]))
        self.assertFalse(Enlace.objects.filter(pk=enlace.pk).exists())

    def test_las_macs_vistas_solo_las_ve(self):
        vista = MacVista.objects.create(switch=self.planta, puerto=self.planta_12, mac='02:00:00:00:01:01')
        for grupo in ('Uso diario', 'Solo lectura'):
            with self.subTest(grupo):
                self.client.force_login(self.usuario_con_grupo(grupo))
                for url in (VISTAS, vista.get_absolute_url(),
                            reverse('conexiones:macvista_historial', args=[vista.pk])):
                    self.abre(url)
                for url in (reverse('conexiones:macvista_nuevo'),
                            reverse('conexiones:macvista_editar', args=[vista.pk]),
                            reverse('conexiones:macvista_borrar', args=[vista.pk])):
                    self.abre(url, 403)
                self.assertEqual(self.client.post(reverse('conexiones:macvista_borrar', args=[vista.pk])).status_code,
                                 403)
        self.assertTrue(MacVista.objects.filter(pk=vista.pk).exists())

    def test_solo_lectura_ve_los_enlaces(self):
        enlace = Enlace.objects.create(equipo_a=self.core, equipo_b=self.planta)
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        for url in (ENLACES, enlace.get_absolute_url()):
            self.abre(url)
        self.abre(reverse('conexiones:enlace_nuevo'), 403)
        self.assertEqual(self.client.post(reverse('conexiones:enlace_borrar', args=[enlace.pk])).status_code, 403)

    def test_la_administracion_apunta_una_mac_a_mano(self):
        r = self.client.post(reverse('conexiones:macvista_nuevo'), {
            'switch': self.planta.pk, 'puerto': self.planta_12.pk, 'mac': '02-00-00-00-0A-0B', 'vlan': 10})
        self.assertEqual(r.status_code, 302)
        vista = MacVista.objects.get(mac='02:00:00:00:0a:0b')
        self.assertEqual((vista.puerto, vista.origen), (self.planta_12, 'a_mano'))
        r = self.client.post(reverse('conexiones:macvista_nuevo'), {
            'switch': self.core.pk, 'puerto': self.planta_12.pk, 'mac': '02:00:00:00:0a:0c'})
        self.assertContains(r, 'Ese puerto es de «sw-planta1»: tiene que ser uno del switch «sw-core».')


class Paginas(ConRed):
    def setUp(self):
        super().setUp()
        self.uplink = Enlace.objects.create(equipo_a=self.core, puerto_a=self.core_48, equipo_b=self.planta,
                                            puerto_b=self.planta_48, medio='fibra', origen='lldp',
                                            ultima_vez=timezone.now())
        self.al_telefono = Enlace.objects.create(equipo_a=self.planta, puerto_a=self.planta_5, equipo_b=self.telefono,
                                                 puerto_b=self.telefono_lan, medio='cobre')
        self.del_pc = MacVista.objects.create(switch=self.planta, puerto=self.planta_5, mac=self.d.mac_pc.direccion,
                                              vlan=10, origen='snmp')
        self.del_telefono = MacVista.objects.create(switch=self.planta, puerto=self.planta_5, mac='02:00:00:00:12:12',
                                                    vlan=20, origen='plantilla')
        self.sin_puerto = MacVista.objects.create(switch=self.core, mac=self.d.mac_vm.direccion, vlan=10)

    def filtra(self, lista, filtros):
        return set(self.abre(f'{lista}?{filtros}').context['filter'].qs)

    def test_lista_de_macs_vistas(self):
        r = self.abre(f'{VISTAS}?switch={self.planta.pk}&sort=maquina')
        self.assertEqual([c.header for c in r.context['table'].columns],
                         ['Switch', 'Puerto', 'MAC', 'VLAN', 'Máquina', 'Primera vez', 'Última vez', 'Origen'])
        self.assertEqual([f.record for f in r.context['table'].rows], [self.del_pc, self.del_telefono])
        html = r.content.decode()
        for texto in ('02:AA:BB:CC:DD:01', 'OFICINAPC042', 'Gi1/0/5', 'SNMP', 'Plantilla'):
            self.assertIn(texto, html)
        self.assertEqual(r.context['filter'].chips()[0]['texto'], 'Switch: sw-planta1')

    def test_lo_que_se_ve_lleva_la_mac_sola(self):
        """En la página, la MAC con su fabricante debajo; en «Exportar → Lo que ves», la MAC sola (no pegada a él)."""
        html = self.abre(f'{VISTAS}?switch={self.planta.pk}').content.decode()
        self.assertIn('inv-fabricante', html)
        texto = self.abre(f'{VISTAS}?switch={self.planta.pk}&exportar=csv').content.decode('utf-8-sig')
        filas = list(csv.reader(io.StringIO(texto), delimiter=';'))
        columna = filas[0].index('MAC')
        self.assertEqual(sorted(f[columna] for f in filas[1:]), ['02:00:00:00:12:12', '02:AA:BB:CC:DD:01'])

    def test_filtros_de_las_macs_vistas(self):
        self.assertEqual(self.filtra(VISTAS, f'puerto={self.planta_5.pk}'), {self.del_pc, self.del_telefono})
        self.assertEqual(self.filtra(VISTAS, f'maquina={self.d.pc.pk}'), {self.del_pc})       # la calculada
        self.assertEqual(self.filtra(VISTAS, f'maquina={self.d.vm.pk}'), {self.sin_puerto})
        self.assertEqual(self.filtra(VISTAS, 'mac=DD-01'), {self.del_pc})
        self.assertEqual(self.filtra(VISTAS, 'mac=zz'), set())
        self.assertEqual(self.filtra(VISTAS, 'vlan=10'), {self.del_pc, self.sin_puerto})
        # no es una VLAN: la lista, vacía (sin error)
        self.assertEqual(list(self.abre(f'{VISTAS}?vlan=99999').context['table'].rows), [])
        self.assertEqual(self.filtra(VISTAS, 'origen=plantilla'), {self.del_telefono})
        self.assertEqual(self.filtra(VISTAS, 'sin_puerto=true'), {self.sin_puerto})
        self.assertEqual(self.filtra(VISTAS, 'q=oficinapc'), {self.del_pc})                   # por su máquina
        self.assertEqual(self.filtra(VISTAS, 'q=12:12'), {self.del_telefono})
        self.assertEqual(self.filtra(VISTAS, 'q=sw-core'), {self.sin_puerto})

    def test_lista_y_filtros_de_los_enlaces(self):
        r = self.abre(ENLACES)
        self.assertEqual([c.header for c in r.context['table'].columns],
                         ['Equipo A', 'Puerto A', 'Equipo B', 'Puerto B', 'Medio', 'Origen', 'Última vez visto', ''])
        html = r.content.decode()
        for texto in ('Fibra', 'LLDP/CDP', 'A mano', 'tel-0012'):
            self.assertIn(texto, html)
        # por máquina, en cualquiera de los dos extremos
        self.assertEqual(self.filtra(ENLACES, f'maquina={self.planta.pk}'), {self.uplink, self.al_telefono})
        self.assertEqual(self.filtra(ENLACES, f'maquina={self.telefono.pk}'), {self.al_telefono})
        self.assertEqual(self.filtra(ENLACES, f'puerto={self.planta_48.pk}'), {self.uplink})
        self.assertEqual(self.filtra(ENLACES, 'medio=cobre'), {self.al_telefono})
        self.assertEqual(self.filtra(ENLACES, 'origen=lldp'), {self.uplink})
        self.assertEqual(self.filtra(ENLACES, 'q=tel-00'), {self.al_telefono})
        self.assertEqual(self.abre(f'{ENLACES}?maquina={self.telefono.pk}').context['filter'].chips()[0]['texto'],
                         'Máquina: tel-0012')

    def test_relacionado_enlaza_a_lo_suyo(self):
        """Cada tarjeta «Relacionado» lleva a la lista filtrada por ese campo (con un filtro de ese nombre)."""
        for obj in (self.planta, self.planta_5, self.telefono):
            for r in self.abre(obj.get_absolute_url()).context['relacionados']:
                if not r['url'] or not r['url'].startswith('/conexiones/'):
                    continue
                with self.subTest(obj=str(obj), texto=r['texto']):
                    self.assertEqual(len(self.abre(r['url']).context['filter'].qs), r['n'])

    def test_fichas(self):
        datos = {c['etiqueta']: c['valor'] for c in self.abre(self.del_pc.get_absolute_url()).context['campos']}
        self.assertIn('OFICINAPC042', datos['Máquina (la que tiene esa MAC)'])
        # la MAC, con su botón de copiar y su fabricante (nucleo/fabricantes.py)
        self.assertIn('<span class="font-monospace">02:AA:BB:CC:DD:01</span>', datos['MAC'])
        self.assertEqual(datos['Origen'], 'SNMP')
        datos = {c['etiqueta']: c['valor'] for c in self.abre(self.al_telefono.get_absolute_url()).context['campos']}
        self.assertTrue(datos['Marca sus puertos como enlace'].startswith('No: uno de sus extremos no es un equipo'))
        self.assertIsNone(datos['Última vez visto'])
        for vista in ('conexiones:macvista_historial', 'conexiones:enlace_historial'):
            self.abre(reverse(vista, args=[self.del_pc.pk if 'mac' in vista else self.uplink.pk]))

    def test_anadir_desde_la_pestana_lleva_su_switch(self):
        r = self.abre(f'{VISTAS}?switch={self.planta.pk}')
        self.assertIn(f'switch={self.planta.pk}', r.context['url_nuevo'])
        self.assertEqual(self.abre(r.context['url_nuevo']).context['form'].initial['switch'], str(self.planta.pk))

    def test_menu(self):
        conexiones = next(opciones for titulo, _, opciones in MENU if titulo == 'Conexiones')
        self.assertEqual([o[0] for o in conexiones], ['Puertos de red', 'MACs vistas', 'Enlaces',
                                                      'Enlaces sugeridos', 'Mapa de red', 'Vista de cables'])
        for lista in (VISTAS, ENLACES):
            self.assertEqual(self.abre(lista).context['menu_url_activa'], lista)


class Rendimiento(ConsultasFijas):
    def setUp(self):
        super().setUp()
        self.switch = Maquina.objects.create(nombre='sw-lista', categoria=CategoriaMaquina.objects.get(nombre='Switch'))

    def crea(self, desde, cuantas):
        switch = CategoriaMaquina.objects.get(nombre='Switch')
        for i in range(desde, desde + cuantas):
            otro = Maquina.objects.create(nombre=f'sw-{i}', categoria=switch)
            suyo = PuertoRed.objects.create(maquina=self.switch, puerto=f'Gi1/0/{i + 1}')
            del_otro = PuertoRed.objects.create(maquina=otro, puerto='Gi1/0/48')
            Enlace.objects.create(equipo_a=self.switch, puerto_a=suyo, equipo_b=otro, puerto_b=del_otro, medio='fibra')
            pc = Maquina.objects.create(nombre=f'pc-{i}', cluster=self.d.cluster)
            mac = MAC.objects.create(direccion=f'02:00:00:00:{i // 256:02x}:{i % 256:02x}', maquina=pc)
            MacVista.objects.create(switch=self.switch, puerto=suyo, mac=mac.direccion, vlan=10)

    def test_listas_y_exportar(self):
        self.no_crecen([VISTAS, f'{VISTAS}?sort=maquina', f'{VISTAS}?q=pc-', f'{VISTAS}?maquina={self.d.pc.pk}',
                        f'{ENLACES}', f'{ENLACES}?maquina={self.switch.pk}', f'{PUERTOS}?es_enlace=true',
                        f'{PUERTOS}?sort=-es_enlace', reverse('conexiones:macvista_exportar') + '?formato=csv',
                        reverse('conexiones:enlace_exportar') + '?formato=xlsx'], self.crea)

    def test_ficha_y_pestanas_del_switch(self):
        self.no_crecen([self.switch.get_absolute_url(), reverse('conexiones:enlace_nuevo')], self.crea)
