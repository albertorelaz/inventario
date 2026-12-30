"""
La gestión remota leída por Redfish en la web: el perfil (solo la administración), asignarlo a una o a muchas desde
«Apps encontradas», confirmar su destino (con la IP, el producto y la huella que se ven) y «Leer ahora»; la asociación
a su máquina por lo que dice (gestion.asocia_por_redfish: automática con una MAC o un nº de serie de una sola máquina,
sugerida por el nombre o con varias); y lo que propone para su máquina (su nº de serie y su modelo, si los tiene
vacíos), que pone o descarta una persona en la ficha de la máquina. La lectura, en escaner/tests_redfish.py.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse

from escaner import huellas_web
from maquinas.models import MAC, Fabricante, Maquina, Modelo, TipoMaquina
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.pruebas import PruebaWeb, inet, red
from red.models import DireccionIP, Segmento

from . import gestion
from .models import (EstadoWeb, GestionDescartada, GestionRedfish, GestionWeb, PerfilAcceso, TipoPerfil,
                     WebEncontrada)
from .tests_encontradas import web

CLAVE = 'clave-del-servidor-' + 'para-las-pruebas-rf'
USUARIO = 'lectura-' + 'inventario'
CONTRASENA = 'clave-' + 'de-prueba-' + 'redfish'
HUELLA = 'AB' * 32
HUELLA_PUNTOS = ':'.join(['AB'] * 32)


def bmc(ip, puerto=443, esquema='https', **campos):
    return web(ip, puerto, esquema, titulo='iDRAC9', categoria=huellas_web.GESTION, producto='iDRAC 9',
               confianza=huellas_web.ALTA, huella=HUELLA, **campos)


def sistema(serie='SRV0001', sku='', modelo='PowerEdge R650', fabricante='Dell Inc.', nombre='', macs=()):
    return {'ruta': '/redfish/v1/Systems/1', 'num_serie': serie, 'sku': sku, 'modelo': modelo,
            'fabricante': fabricante, 'nombre': nombre, 'uuid': '', 'macs': list(macs)}


def leida(g, *sistemas):
    """Como si la ronda la hubiera leído (con lo que dicen esos sistemas)."""
    from django.utils import timezone
    g.leido = gestion.indice({'version': '1.11.0', 'producto': 'iDRAC', 'fabricante': 'Dell',
                              'sistemas': list(sistemas), 'gestores': [], 'avisos': [], 'peticiones': 9})
    g.ultima = g.ultima_buena = timezone.now()
    g.save()
    return g


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class ConRedfish(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            cls.perfil = PerfilAcceso(nombre='iDRAC de solo lectura', tipo=TipoPerfil.REDFISH, puerto=443, espera=10,
                                      reintentos=1, usuario=USUARIO)
            cls.perfil.pon('contrasena', CONTRASENA)
            cls.perfil.save()
        cls.srv = Maquina.objects.create(nombre='srv-rf01')
        MAC.objects.create(maquina=cls.srv, direccion='02:00:5e:00:53:10')
        cls.ip_bmc = DireccionIP.objects.create(direccion=inet('10.20.0.41/23'))
        cls.w = bmc(cls.ip_bmc)

    def gestion_de(self, w=None, confirmada=True):
        w = w or self.w
        datos = {'destino_confirmado': f'{w.ip_texto}:{w.numero}', 'huella_confirmada': HUELLA_PUNTOS}
        return GestionRedfish.objects.create(web=w, perfil=self.perfil, **(datos if confirmada else {}))

    def url(self, w=None):
        return reverse('descubrimiento:webencontrada_redfish', args=[(w or self.w).pk])

    def evento(self, modelo, pk):
        return (modelo_eventos(modelo).objects.filter(pgh_obj_id=pk).select_related('pgh_context')
                .latest('pgh_id'))


class LaAsociacion(ConRedfish):
    def test_por_la_mac_de_su_servidor(self):
        g = leida(self.gestion_de(), sistema(macs=['02:00:5e:00:53:10']))
        self.assertEqual(gestion.asocia_por_redfish(g), self.srv)
        self.w.refresh_from_db()
        self.assertEqual((self.w.maquina_gestionada, self.w.gestion), (self.srv, GestionWeb.REDFISH))
        self.assertIn('02:00:5e:00:53:10', self.w.gestion_motivo.lower())
        contexto = self.evento(WebEncontrada, self.w.pk).pgh_context.metadata
        self.assertEqual(contexto.get('usuario'), 'Gestión remota (Redfish)')
        # otra vez, nada que cambiar
        self.assertIsNone(gestion.asocia_por_redfish(g))

    def test_por_la_mac_vista_en_una_ip(self):
        otra = Maquina.objects.create(nombre='srv-rf02')
        DireccionIP.objects.create(direccion=inet('10.20.0.80/23'), maquina=otra, mac_vista='02:00:5e:00:53:20')
        g = leida(self.gestion_de(), sistema(macs=['02:00:5e:00:53:20']))
        self.assertEqual(gestion.asocia_por_redfish(g), otra)

    def test_por_la_etiqueta_de_servicio_de_un_dell(self):
        otra = Maquina.objects.create(nombre='srv-rf03', num_serie='ETQ0003')
        g = leida(self.gestion_de(), sistema(serie='CN0000000000000001', sku='ETQ0003'))
        self.assertEqual(gestion.asocia_por_redfish(g), otra)
        self.assertIn('etiqueta de servicio', WebEncontrada.objects.get(pk=self.w.pk).gestion_motivo)

    def test_por_el_numero_de_serie(self):
        otra = Maquina.objects.create(nombre='srv-rf04', num_serie='CZ00000004')
        g = leida(self.gestion_de(), sistema(serie='CZ00000004', fabricante='HPE', modelo='ProLiant DL380 Gen10'))
        self.assertEqual(gestion.asocia_por_redfish(g), otra)

    def test_con_varias_solo_se_sugiere(self):
        otra = Maquina.objects.create(nombre='srv-rf05', num_serie='SRV0001')
        g = leida(self.gestion_de(), sistema(serie='SRV0001', macs=['02:00:5e:00:53:10']))
        self.assertIsNone(gestion.asocia_por_redfish(g))
        self.w.refresh_from_db()
        self.assertIsNone(self.w.maquina_gestionada)
        sugeridas = {s.maquina: s.motivo for s in gestion.sugerencias_de([self.w])[self.w.pk]}
        self.assertEqual(set(sugeridas), {self.srv, otra})
        self.assertTrue(all('Su Redfish dice' in m for m in sugeridas.values()), sugeridas)

    def test_por_el_nombre_solo_se_sugiere(self):
        g = leida(self.gestion_de(), sistema(serie='', nombre='SRV-RF01.example.org'))
        self.assertIsNone(gestion.asocia_por_redfish(g))
        (s,) = gestion.sugerencias_de([self.w])[self.w.pk]
        self.assertEqual(s.maquina, self.srv)
        self.assertIn('por Redfish', s.motivo)
        # y en la ficha de la máquina, como sugerida
        self.assertEqual([w for w, _ in gestion.sugeridas_para(self.srv)], [self.w])

    def test_una_virtual_no_vale(self):
        virtual = Maquina.objects.create(nombre='vm-rf01', tipo=TipoMaquina.VIRTUAL)
        MAC.objects.create(maquina=virtual, direccion='02:00:5e:00:53:30')
        g = leida(self.gestion_de(), sistema(macs=['02:00:5e:00:53:30']))
        self.assertIsNone(gestion.asocia_por_redfish(g))

    def test_lo_que_confirmo_una_persona_no_se_toca(self):
        otra = Maquina.objects.create(nombre='srv-rf06')
        WebEncontrada.objects.filter(pk=self.w.pk).update(maquina_gestionada=otra, gestion=GestionWeb.CONFIRMADA)
        g = leida(self.gestion_de(), sistema(macs=['02:00:5e:00:53:10']))
        self.assertIsNone(gestion.asocia_por_redfish(g))
        self.w.refresh_from_db()
        self.assertEqual((self.w.maquina_gestionada, self.w.gestion), (otra, GestionWeb.CONFIRMADA))

    def test_lo_que_descarto_una_persona_tampoco(self):
        GestionDescartada.objects.create(web=self.w, maquina=self.srv, por=self.admin)
        g = leida(self.gestion_de(), sistema(macs=['02:00:5e:00:53:10']))
        self.assertIsNone(gestion.asocia_por_redfish(g))

    def test_el_escaner_no_deshace_lo_de_redfish(self):
        g = leida(self.gestion_de(), sistema(macs=['02:00:5e:00:53:10']))
        gestion.asocia_por_redfish(g)
        otra = Maquina.objects.create(nombre='srv-rf07', num_serie='OTRA0007')
        WebEncontrada.objects.filter(pk=self.w.pk).update(identificadores={'num_serie': 'OTRA0007'})
        self.assertIsNone(gestion.asocia(WebEncontrada.objects.get(pk=self.w.pk)))
        self.w.refresh_from_db()
        self.assertEqual((self.w.maquina_gestionada, self.w.gestion), (self.srv, GestionWeb.REDFISH))
        self.assertNotEqual(self.w.maquina_gestionada, otra)


class LoQuePropone(ConRedfish):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.dell, _ = Fabricante.objects.get_or_create(nombre='Dell')

    def asociada(self, *sistemas):
        g = leida(self.gestion_de(), *sistemas)
        gestion.asocia_por_redfish(g)
        return g

    def url_propuesta(self):
        return reverse('descubrimiento:webencontrada_redfish_propuesta', args=[self.w.pk])

    def test_propone_lo_que_falta_y_lo_pone_una_persona(self):
        self.asociada(sistema(serie='CN0000000000000001', sku='ETQ0001', macs=['02:00:5e:00:53:10']))
        propuestas = {p.campo: p for p in gestion.propuestas_para(self.srv)}
        self.assertEqual(propuestas['num_serie'].valor, 'ETQ0001')       # en un Dell, su etiqueta de servicio
        self.assertEqual(propuestas['modelo'].valor, 'PowerEdge R650')
        self.assertTrue(propuestas['modelo'].nuevo)
        # nada se pone solo
        self.srv.refresh_from_db()
        self.assertEqual((self.srv.num_serie, self.srv.modelo_id), ('', None))
        r = self.abre(self.srv.get_absolute_url())
        self.assertContains(r, 'ETQ0001')
        self.assertContains(r, 'Poner')
        self.assertContains(r, 'Redfish: Leída')
        r = self.client.post(self.url_propuesta(), {'accion': 'aceptar', 'campo': 'num_serie', 'valor': 'ETQ0001'})
        self.assertRedirects(r, f'{self.srv.get_absolute_url()}#accesos', fetch_redirect_response=False)
        self.client.post(self.url_propuesta(), {'accion': 'aceptar', 'campo': 'modelo', 'valor': 'PowerEdge R650'})
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.num_serie, 'ETQ0001')
        self.assertEqual((self.srv.modelo.fabricante, self.srv.modelo.nombre), (self.dell, 'PowerEdge R650'))
        evento = self.evento(Maquina, self.srv.pk)
        self.assertIn('Redfish', evento.pgh_context.metadata.get('motivo'))
        self.assertEqual(gestion.propuestas_para(self.srv), [])

    def test_nunca_pisa_lo_que_ya_tiene(self):
        modelo = Modelo.objects.create(fabricante=self.dell, nombre='PowerEdge R750')
        Maquina.objects.filter(pk=self.srv.pk).update(num_serie='ETQ9999', modelo=modelo)
        self.asociada(sistema(sku='ETQ0001', macs=['02:00:5e:00:53:10']))
        self.srv.refresh_from_db()
        self.assertEqual(gestion.propuestas_para(self.srv), [])
        r = self.client.post(self.url_propuesta(), {'accion': 'aceptar', 'campo': 'num_serie', 'valor': 'ETQ0001'},
                             follow=True)
        self.assertContains(r, 'Esa propuesta ya no está')
        self.srv.refresh_from_db()
        self.assertEqual((self.srv.num_serie, self.srv.modelo), ('ETQ9999', modelo))

    def test_no_se_vuelve_a_proponer_lo_descartado(self):
        self.asociada(sistema(sku='ETQ0001', macs=['02:00:5e:00:53:10']))
        self.client.post(self.url_propuesta(), {'accion': 'descartar', 'campo': 'num_serie', 'valor': 'ETQ0001'})
        self.assertEqual([p.campo for p in gestion.propuestas_para(self.srv)], ['modelo'])
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.num_serie, '')

    def test_el_de_otra_maquina_no_se_pone(self):
        Maquina.objects.create(nombre='srv-rf08', num_serie='ETQ0001')
        g = leida(self.gestion_de(), sistema(sku='ETQ0001', macs=['02:00:5e:00:53:10']))
        # dos candidatas (la MAC y el nº de serie): una persona la asocia a la suya
        gestion.confirma(self.w, self.srv, self.admin)
        del g
        (p,) = [p for p in gestion.propuestas_para(self.srv) if p.campo == 'num_serie']
        self.assertIn('Ya lo tiene «srv-rf08»', p.aviso)
        r = self.client.post(self.url_propuesta(), {'accion': 'aceptar', 'campo': 'num_serie', 'valor': 'ETQ0001'},
                             follow=True)
        self.assertContains(r, 'Ya lo tiene')
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.num_serie, '')

    def test_los_permisos(self):
        self.asociada(sistema(sku='ETQ0001', macs=['02:00:5e:00:53:10']))
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(self.srv.get_absolute_url())
        self.assertContains(r, 'ETQ0001')
        self.assertNotContains(r, 'Poner')
        r = self.client.post(self.url_propuesta(), {'accion': 'aceptar', 'campo': 'num_serie', 'valor': 'ETQ0001'})
        self.assertEqual(r.status_code, 403)
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.num_serie, '')
        # «Uso diario» cambia máquinas: pone el nº de serie
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.client.post(self.url_propuesta(), {'accion': 'aceptar', 'campo': 'num_serie', 'valor': 'ETQ0001'})
        self.srv.refresh_from_db()
        self.assertEqual(self.srv.num_serie, 'ETQ0001')


class LaFicha(ConRedfish):
    def test_asignar_confirmar_leer_y_quitar(self):
        r = self.abre(self.w.get_absolute_url())
        self.assertContains(r, 'id="redfish"')
        self.assertContains(r, 'No se lee por Redfish.')
        self.assertContains(r, 'Leer con este perfil')
        self.client.post(self.url(), {'accion': 'asignar', 'perfil': self.perfil.pk})
        g = GestionRedfish.objects.get(web=self.w)
        self.assertFalse(g.confirmada)
        r = self.abre(self.w.get_absolute_url())
        self.assertContains(r, 'Destino por confirmar')
        self.assertContains(r, '10.20.0.41:443')
        self.assertContains(r, HUELLA_PUNTOS)
        self.assertContains(r, 'Confirmar este destino')
        self.assertNotContains(r, CONTRASENA)
        # lo que no es lo que se vio, no se confirma
        for destino, huella in (('10.20.0.41:443', ':'.join(['CD'] * 32)), ('10.20.0.42:443', HUELLA_PUNTOS)):
            r = self.client.post(self.url(), {'accion': 'confirmar', 'destino': destino, 'huella': huella},
                                 follow=True)
            self.assertContains(r, 'Ha cambiado desde que lo viste')
        g.refresh_from_db()
        self.assertFalse(g.confirmada)
        # «Leer ahora», sin confirmar, tampoco
        r = self.client.post(self.url(), {'accion': 'leer'}, follow=True)
        self.assertContains(r, 'está por confirmar')
        r = self.client.post(self.url(), {'accion': 'confirmar', 'destino': '10.20.0.41:443', 'huella': HUELLA_PUNTOS})
        self.assertRedirects(r, f'{self.w.get_absolute_url()}#redfish', fetch_redirect_response=False)
        g.refresh_from_db()
        self.assertTrue(g.confirmada)
        self.assertEqual((g.huella_confirmada, g.confirmado_por), (HUELLA_PUNTOS, self.admin))
        self.assertIsNotNone(g.pedida)
        antes = g.pedida
        self.client.post(self.url(), {'accion': 'leer'})
        g.refresh_from_db()
        self.assertGreater(g.pedida, antes)
        # otro perfil: hay que volver a confirmar
        otro = PerfilAcceso.objects.create(nombre='XCC de solo lectura', tipo=TipoPerfil.REDFISH, puerto=443,
                                           espera=10, reintentos=1, usuario=USUARIO)
        self.client.post(self.url(), {'accion': 'asignar', 'perfil': otro.pk})
        g.refresh_from_db()
        self.assertEqual((g.perfil, g.confirmada), (otro, False))
        self.client.post(self.url(), {'accion': 'quitar'})
        self.assertFalse(GestionRedfish.objects.filter(web=self.w).exists())

    def test_sin_huella_no_se_confirma(self):
        WebEncontrada.objects.filter(pk=self.w.pk).update(huella='')
        self.gestion_de(confirmada=False)
        r = self.abre(self.w.get_absolute_url())
        self.assertContains(r, 'Aún no se sabe la huella de su certificado')
        self.assertNotContains(r, 'Confirmar este destino')
        r = self.client.post(self.url(), {'accion': 'confirmar', 'destino': '10.20.0.41:443', 'huella': ''},
                             follow=True)
        self.assertContains(r, 'Aún no se sabe la huella')
        self.assertFalse(GestionRedfish.objects.get(web=self.w).confirmada)

    def test_las_que_no_se_leen_lo_dicen(self):
        from sondas.models import SegmentoDeSonda, Sonda
        por_http = bmc(DireccionIP.objects.create(direccion=inet('10.20.0.43/23')), 80, 'http')
        r = self.abre(por_http.get_absolute_url())
        self.assertContains(r, 'por HTTP no se le mandan credenciales')
        self.assertNotContains(r, 'Leer con este perfil')
        r = self.client.post(self.url(por_http), {'accion': 'asignar', 'perfil': self.perfil.pk}, follow=True)
        self.assertContains(r, 'por HTTP no se le mandan credenciales')
        self.assertFalse(GestionRedfish.objects.filter(web=por_http).exists())
        sonda = Sonda.objects.create(nombre='sonda-rf')
        SegmentoDeSonda.objects.create(sonda=sonda, segmento=Segmento.objects.create(red=red('10.20.4.0/24')))
        en_sonda = bmc(DireccionIP.objects.create(direccion=inet('10.20.4.10/24')))
        r = self.abre(en_sonda.get_absolute_url())
        self.assertContains(r, 'las sondas no llevan credenciales')
        viejo = bmc(DireccionIP.objects.create(direccion=inet('10.20.0.44/23')), cifrado_debil='TLSv1 · AES128-SHA')
        r = self.client.post(self.url(viejo), {'accion': 'asignar', 'perfil': self.perfil.pk}, follow=True)
        self.assertContains(r, 'Solo saluda con TLS de antes')

    def test_lo_que_dijo(self):
        leida(self.gestion_de(), sistema(sku='ETQ0001', nombre='srv-rf01', macs=['02:00:5e:00:53:10']))
        r = self.abre(self.w.get_absolute_url())
        for texto in ('Lo que dice de su servidor', 'ETQ0001', 'PowerEdge R650', '02:00:5e:00:53:10', 'Destino '
                      'confirmado', 'Leer ahora'):
            self.assertContains(r, texto)
        self.assertNotContains(r, CONTRASENA)
        self.assertNotContains(r, USUARIO)          # el usuario del perfil tampoco sale en la ficha de la web

    def test_solo_la_administracion(self):
        g = self.gestion_de(confirmada=False)
        for grupo in ('Uso diario', 'Solo lectura'):
            with self.subTest(grupo):
                self.client.force_login(self.usuario_con_grupo(grupo))
                r = self.abre(self.w.get_absolute_url())
                self.assertNotContains(r, 'Confirmar este destino')
                self.assertNotContains(r, 'Leer con este perfil')
                for datos in ({'accion': 'asignar', 'perfil': self.perfil.pk}, {'accion': 'leer'},
                              {'accion': 'quitar'}, {'accion': 'confirmar', 'destino': '10.20.0.41:443',
                                                     'huella': HUELLA_PUNTOS}):
                    self.assertEqual(self.client.post(self.url(), datos).status_code, 403)
                self.assertEqual(self.client.post(reverse('descubrimiento:webencontrada_redfish_varias'),
                                                  {'filtros': ''}).status_code, 403)
                get_user_model().objects.filter(username=grupo.lower().replace(' ', '.')).delete()
        g.refresh_from_db()
        self.assertFalse(g.confirmada)
        # el permiso de los perfiles de acceso, sí
        admin = get_user_model().objects.create_user('perfiles', '', None)
        admin.user_permissions.add(*Permission.objects.filter(codename__in=(
            'view_webencontrada', 'view_perfilacceso', 'change_perfilacceso')))
        self.client.force_login(admin)
        self.client.post(self.url(), {'accion': 'confirmar', 'destino': '10.20.0.41:443', 'huella': HUELLA_PUNTOS})
        g.refresh_from_db()
        self.assertTrue(g.confirmada)


class EnLaLista(ConRedfish):
    def test_leer_por_redfish_las_de_un_filtro(self):
        from sondas.models import SegmentoDeSonda, Sonda
        otra = bmc(DireccionIP.objects.create(direccion=inet('10.20.0.45/23')))
        por_http = bmc(DireccionIP.objects.create(direccion=inet('10.20.0.46/23')), 80, 'http')
        sonda = Sonda.objects.create(nombre='sonda-rf')
        SegmentoDeSonda.objects.create(sonda=sonda, segmento=Segmento.objects.create(red=red('10.20.4.0/24')))
        en_sonda = bmc(DireccionIP.objects.create(direccion=inet('10.20.4.10/24')))
        web(DireccionIP.objects.create(direccion=inet('10.20.0.47/23')), 8080, titulo='Wiki', categoria='panel')
        r = self.abre(reverse('descubrimiento:webencontrada_lista') + '?categoria=gestion')
        self.assertContains(r, 'Leer por Redfish…')
        url = reverse('descubrimiento:webencontrada_redfish_varias')
        r = self.client.post(url, {'filtros': f'categoria={huellas_web.GESTION}'})
        self.assertEqual(r.status_code, 200)
        filas = dict(r.context['filas'])
        self.assertEqual(set(filas), {self.w, otra, por_http, en_sonda})
        self.assertEqual((filas[self.w], filas[otra]), ('', ''))
        self.assertIn('HTTP', filas[por_http])
        self.assertIn('sonda', filas[en_sonda])
        self.assertContains(r, 'las sondas no llevan credenciales')
        r = self.client.post(url, {'filtros': f'categoria={huellas_web.GESTION}', 'confirmado': 'si',
                                   'perfil': self.perfil.pk}, follow=True)
        self.assertContains(r, '2 gestiones remotas con el perfil')
        self.assertEqual(set(GestionRedfish.objects.values_list('web', flat=True)), {self.w.pk, otra.pk})
        self.assertFalse(GestionRedfish.objects.exclude(destino_confirmado='').exists())    # nadie las ha confirmado
        # las cuentas y el filtro
        r = self.abre(reverse('descubrimiento:webencontrada_lista') + '?estado=por_revisar&redfish=por_confirmar')
        self.assertEqual({w.pk for w in r.context['table'].data}, {self.w.pk, otra.pk})
        self.assertContains(r, 'Destino por confirmar · 2')
        self.assertContains(r, 'Sin perfil · 2')

    def test_sin_perfiles_lo_dice(self):
        PerfilAcceso.objects.filter(tipo=TipoPerfil.REDFISH).delete()
        r = self.client.post(reverse('descubrimiento:webencontrada_redfish_varias'), {'filtros': ''})
        self.assertContains(r, 'Aún no hay ningún perfil de Redfish')


class ElPerfil(ConRedfish):
    def test_alta_con_su_usuario_y_su_contrasena(self):
        datos = {'nombre': 'XCC', 'tipo': 'redfish', 'puerto': '443', 'espera': '10', 'reintentos': '1',
                 'usuario_redfish': USUARIO, 'nueva_contrasena_redfish': CONTRASENA}
        r = self.client.post(url_de(PerfilAcceso, 'nuevo'), datos)
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        p = PerfilAcceso.objects.get(nombre='XCC')
        self.assertEqual((p.tipo, p.usuario, p.puerto, p.servidor, p.huella_tls), ('redfish', USUARIO, 443, '', ''))
        self.assertEqual(p.lee('contrasena'), CONTRASENA)
        self.assertNotIn(CONTRASENA, p.contrasena)          # cifrada
        r = self.abre(p.get_absolute_url())
        self.assertNotContains(r, CONTRASENA)
        self.assertNotContains(r, '> Probar')               # la web no la lee: no hay «Probar»
        self.assertContains(r, 'Gestiones remotas que se leen con este perfil (0)')
        # sin contraseña, o con un usuario que no puede ir en la autenticación básica, no
        for cambio, campo in (({'nueva_contrasena_redfish': ''}, 'nueva_contrasena_redfish'),
                              ({'usuario_redfish': 'con:dos'}, 'usuario_redfish'),
                              ({'usuario_redfish': ''}, 'usuario_redfish')):
            r = self.client.post(url_de(PerfilAcceso, 'nuevo'), {**datos, 'nombre': 'Otro', **cambio})
            self.assertIn(campo, r.context['form'].errors)
            self.assertNotContains(r, CONTRASENA)

    def test_su_ficha_dice_sus_gestiones(self):
        leida(self.gestion_de(), sistema())
        r = self.abre(self.perfil.get_absolute_url())
        self.assertContains(r, 'Gestiones remotas que se leen con este perfil (1)')
        self.assertContains(r, '10.20.0.41:443')
        self.assertNotContains(r, CONTRASENA)

    def test_no_va_en_una_maquina_ni_en_un_cluster(self):
        from django.core.exceptions import ValidationError
        self.srv.perfil_de_acceso = self.perfil
        with self.assertRaises(ValidationError) as e:
            self.srv.full_clean()
        self.assertIn('perfil_de_acceso', e.exception.message_dict)
        self.assertIn('es de Redfish', e.exception.message_dict['perfil_de_acceso'][0])

    def test_en_uso_no_cambia_de_tipo(self):
        from django.core.exceptions import ValidationError
        self.gestion_de()
        self.perfil.tipo = TipoPerfil.VCENTER
        self.perfil.servidor = 'vcenter.example.org'
        with self.assertRaises(ValidationError):
            self.perfil.full_clean()

    def test_no_queda_en_lo_exportado_ni_en_el_historial(self):
        r = self.client.get(reverse('descubrimiento:perfilacceso_exportar') + '?formato=csv')
        self.assertNotIn(CONTRASENA, r.content.decode('utf-8', 'replace'))
        for e in modelo_eventos(PerfilAcceso).objects.all():
            self.assertNotIn(CONTRASENA, str(e.__dict__))
        self.assertEqual(EstadoWeb.NUEVA, self.w.estado)
