"""
Pruebas de las IPs, los segmentos y los rangos con VRF frente al escáner, que solo ve la tabla global:
- lo que el escáner guarda (histórico, avisos, conflictos, IP en conflicto, cambios) lleva la dirección sin VRF, así
  que la 10.20.0.171 de un VRF no enseña nada de la 10.20.0.171 global: pestañas a 0, tarjetas vacías y la nota «El
  escáner solo ve la tabla global» (la global, en las mismas páginas, sí lo enseña);
- un segmento de un VRF marcado «Escanear» sale «Sin escanear (el escáner solo ve la tabla global)», también en la
  página del escáner, y al marcarlo avisan el formulario y la importación (se guarda igual);
- la ocupación de un rango con VRF no cuenta lo que ha respondido en la global;
- sin «Usa VRF» en Ajustes, las páginas de VRF dan 404.
"""
from datetime import timedelta

import pghistory
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from escaner.models import Aviso, Avistamiento, IPEnConflicto
from escaner.puertos import avisa
from importacion.models import Importacion
from nucleo.ficha import url_de
from nucleo.models import Ajustes
from nucleo.pruebas import PruebaWeb, inet, red

from . import general, ocupacion
from . import tests_importar_ips as ips       # por el módulo: con su clase aquí, se volverían a pasar sus pruebas
from .formularios import AVISO_ESCANEAR_VRF
from .models import SIN_ESCANEAR_VRF, SOLO_GLOBAL, VRF, DireccionIP, EstadoPuerto, PuertoAbierto, Rango, Segmento


def con_vrf(si=True):
    Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': si})


class ConVRF(PruebaWeb):
    """La 10.20.0.171 de los datos de prueba en la tabla global (con su histórico, un aviso, un conflicto y un cambio
    del escáner) y la misma dirección en el VRF «Gestión», con su segmento (marcado «Escanear») y un rango."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        ahora = timezone.now()
        cls.seg_vrf = Segmento.objects.create(red=red('10.20.0.0/23'), vrf=d.vrf, escanear=True, descripcion='Gestión')
        cls.rango_vrf = Rango.objects.create(inicio=inet('10.20.0.170/23'), fin=inet('10.20.0.180/23'), vrf=d.vrf,
                                             uso='reservado')
        cls.rango_global = Rango.objects.create(inicio=inet('10.20.0.170/23'), fin=inet('10.20.0.180/23'),
                                                uso='reservado')
        # en la global: otra MAC a la vez que la del PC (un conflicto), un aviso sin revisar, la IP en conflicto, una
        # IP sin registrar que ha respondido dentro del rango y un cambio del escáner
        Avistamiento.objects.create(ip='10.20.0.171', mac='02:aa:bb:cc:dd:77', metodo='ARP',
                                    desde=ahora - timedelta(hours=1), hasta=ahora)
        Avistamiento.objects.create(ip='10.20.0.175', mac='02:aa:bb:cc:dd:75', metodo='ARP',
                                    desde=ahora - timedelta(hours=1), hasta=ahora)
        cls.aviso = Aviso.objects.create(tipo='D', ip='10.20.0.171', mac='02:aa:bb:cc:dd:77',
                                         texto='10.20.0.171 responde con otra MAC.')
        IPEnConflicto.objects.create(ip='10.20.0.171', estado_anterior='asignada', motivo='dos equipos a la vez')
        with pghistory.context(usuario='Escáner', motivo='Asignada → Revisar. Responde con otra MAC.'):
            d.ip_pc.estado = 'revisar'
            d.ip_pc.save()
            d.ip_pc.estado = 'asignada'
            d.ip_pc.save()

    def setUp(self):
        super().setUp()
        con_vrf()


class IPConVRF(ConVRF):
    def test_pestanas_a_cero(self):
        cuenta = {clave: n for clave, _, _, n in self.d.ip_vrf.pestanas_extra()}
        self.assertEqual((cuenta['historico'], cuenta['avisos']), (0, 0))
        en_la_global = {clave: n for clave, _, _, n in self.d.ip_pc.pestanas_extra()}
        self.assertGreater(en_la_global['historico'], 0)
        self.assertGreater(en_la_global['avisos'], 0)

    def test_general_sin_datos_de_la_global(self):
        g = general.ip(self.d.ip_vrf)
        self.assertEqual((g['en_conflicto'], g['ultimo'], g['conflictos'], g['avisos'], g['ultimas']),
                         (None, None, [], [], []))
        self.assertTrue(g['solo_global'])
        self.assertEqual(g['escaner']['metodo'], SIN_ESCANEAR_VRF)
        self.assertFalse(g['escaner']['cubierto'])
        # la global sí lo tiene
        g = general.ip(self.d.ip_pc)
        self.assertIsNotNone(g['en_conflicto'])
        self.assertTrue(g['conflictos'] and g['avisos'] and g['ultimas'] and g['ultimo'])
        self.assertFalse(g['solo_global'])

    def test_ficha(self):
        r = self.abre(self.d.ip_vrf.get_absolute_url())
        self.assertContains(r, SOLO_GLOBAL)
        self.assertNotContains(r, 'En conflicto desde')
        self.assertNotContains(r, 'Último cambio del escáner')
        r = self.abre(self.d.ip_pc.get_absolute_url())
        self.assertContains(r, 'En conflicto desde')
        self.assertNotContains(r, SOLO_GLOBAL)

    def test_historico_y_avisos(self):
        for nombre in ('escaner:ip_historico', 'escaner:ip_avisos'):
            with self.subTest(nombre):
                r = self.abre(reverse(nombre, args=[self.d.ip_vrf.pk]))
                self.assertContains(r, SOLO_GLOBAL)
                self.assertNotContains(r, '02:AA:BB:CC:DD:77')
                self.assertNotContains(r, 'responde con otra MAC')
                r = self.abre(reverse(nombre, args=[self.d.ip_pc.pk]))
                self.assertNotContains(r, SOLO_GLOBAL)
        self.assertEqual(self.abre(reverse('escaner:ip_historico', args=[self.d.ip_vrf.pk])).context['n_total'], 0)
        self.assertEqual(self.abre(reverse('escaner:ip_avisos', args=[self.d.ip_vrf.pk])).context['avisos'], [])


class SegmentoConVRF(ConVRF):
    def test_metodo(self):
        self.assertEqual(self.seg_vrf.metodo_escaneo, SIN_ESCANEAR_VRF)
        self.assertFalse(self.seg_vrf.escaneado)
        self.assertEqual(ocupacion.metodo_escaneo(Segmento.objects.select_related('estado_escaner').get(pk=self.seg_vrf.pk)),
                         SIN_ESCANEAR_VRF)
        Segmento.objects.filter(pk=self.seg_vrf.pk).update(escanear=False)
        self.assertEqual(Segmento.objects.get(pk=self.seg_vrf.pk).metodo_escaneo, 'Sin escanear')
        self.assertTrue(self.d.segmento.escaneado)

    def test_general_sin_datos_de_la_global(self):
        g = general.segmento(self.seg_vrf)
        self.assertEqual((g['avisos'], g['cambios'], g['reservas_nunca']), ([], [], []))
        self.assertEqual([p['n'] for p in g['pendientes'] if 'onflicto' in p['texto']], [0, 0])
        self.assertTrue(g['escaner']['solo_global'])
        self.assertFalse(g['escaner']['cubierto'])
        self.assertEqual(g['escaner']['metodo'], SIN_ESCANEAR_VRF)
        # la global, con lo mismo
        g = general.segmento(self.d.segmento)
        self.assertTrue(g['avisos'] and g['cambios'])
        self.assertFalse(g['escaner']['solo_global'])

    def test_pestanas(self):
        avisos = {clave: n for clave, _, _, n in self.seg_vrf.pestanas_extra()}['avisos']
        self.assertEqual(avisos, 0)
        self.assertGreater({clave: n for clave, _, _, n in self.d.segmento.pestanas_extra()}['avisos'], 0)
        for nombre, vacia in (('escaner:segmento_avisos', 'avisos'), ('escaner:segmento_conflictos', 'conflictos'),
                              ('escaner:segmento_cambios', 'cambios')):
            with self.subTest(nombre):
                r = self.abre(reverse(nombre, args=[self.seg_vrf.pk]))
                self.assertContains(r, SOLO_GLOBAL)
                self.assertEqual(list(r.context[vacia]), [])
                r = self.abre(reverse(nombre, args=[self.d.segmento.pk]))
                self.assertNotContains(r, SOLO_GLOBAL)

    def test_ficha_y_mapa(self):
        r = self.abre(self.seg_vrf.get_absolute_url())
        self.assertContains(r, 'El escáner solo ve la tabla global: en este VRF las direcciones libres')
        self.assertContains(r, SIN_ESCANEAR_VRF)
        mapa = ocupacion.construye(self.seg_vrf)
        self.assertEqual((mapa['cubierto'], mapa['solo_global'], mapa['escaneo']), (False, True, SIN_ESCANEAR_VRF))
        celda = next(c for b in mapa['bloques'] for c in b['celdas'] if c['titulo'].startswith('10.20.0.171 '))
        self.assertIn('el escáner solo ve la tabla global', celda['titulo'])
        r = self.abre(reverse('red:segmento_ocupacion', args=[self.seg_vrf.pk]))
        self.assertContains(r, 'El escáner solo ve la tabla global: las direcciones de este VRF')

    def test_marcar_revisados_los_de_un_segmento_con_vrf_no_toca_los_de_la_global(self):
        self.client.post(reverse('escaner:avisos_revisar'), {'segmento': self.seg_vrf.pk})
        self.assertTrue(Aviso.objects.filter(pk=self.aviso.pk, revisado__isnull=True).exists())
        self.client.post(reverse('escaner:avisos_revisar'), {'segmento': self.d.segmento.pk})
        self.assertFalse(Aviso.objects.filter(pk=self.aviso.pk, revisado__isnull=True).exists())

    def test_en_la_pagina_del_escaner(self):
        r = self.abre(reverse('escaner:escaner'))
        filas = {(str(s.red), s.vrf_id): s.metodo for s in r.context['segmentos']}
        self.assertEqual(filas[('10.20.0.0/23', self.d.vrf.pk)], SIN_ESCANEAR_VRF)
        self.assertEqual(filas[('10.20.0.0/23', None)], 'ARP y ping')
        self.assertEqual(r.context['segmentos'][0].vrf_id, None)          # primero los de la tabla global
        self.assertContains(r, 'VRF Gestión')
        # los de un VRF sin «Escanear» no salen
        Segmento.objects.filter(pk=self.seg_vrf.pk).update(escanear=False)
        r = self.abre(reverse('escaner:escaner'))
        self.assertNotIn(self.seg_vrf.pk, [s.pk for s in r.context['segmentos']])


class RangoConVRF(ConVRF):
    def test_ocupacion_sin_lo_que_responde_en_la_global(self):
        # 11 direcciones: en la global, la 171 (registrada) y la 175 (ha respondido); en el VRF, solo su 171
        self.assertEqual(self.rango_global.ocupacion(), round(100 * 2 / 11))
        self.assertEqual(self.rango_vrf.ocupacion(), round(100 * 1 / 11))
        calculados = ocupacion.de_rangos([self.rango_global, self.rango_vrf])
        self.assertEqual(calculados[self.rango_global.pk], (self.d.segmento, round(100 * 2 / 11)))
        self.assertEqual(calculados[self.rango_vrf.pk], (self.seg_vrf, round(100 * 1 / 11)))
        r = self.abre(url_de(Rango, 'lista') + '?vrf=' + str(self.d.vrf.pk))
        self.assertContains(r, f'{round(100 * 1 / 11)} %')


class PuertosConVRF(ips.ConImportar):
    """El aviso P de un puerto lleva la dirección sin VRF: un puerto de una IP de un VRF no lo crea (saldría en la IP
    global con esa dirección) y confirmarlo no da por visto el de la global."""

    def setUp(self):
        super().setUp()
        con_vrf()

    def abiertos(self):
        return list(Aviso.objects.filter(tipo='P', revisado__isnull=True).values_list('texto', flat=True))

    def test_importar_un_puerto_de_un_vrf_no_avisa(self):
        importacion, analisis = self.comprueba({'Puertos abiertos': [
            ['Dirección IP *', 'VRF', 'Puerto *'], ['10.20.0.171', '', 8443], ['10.20.0.171', 'Gestión', 8443]]})
        self.assertEqual([f.estado for f in self.filas(analisis, 'Puertos abiertos')], ['nueva', 'nueva'])
        self.importa(importacion)
        self.assertEqual(PuertoAbierto.objects.filter(puerto=8443, estado=EstadoPuerto.NUEVO).count(), 2)
        avisos = [t for t in self.abiertos() if t.startswith('Puerto 8443/')]
        self.assertEqual(len(avisos), 1)                    # el de la global
        r = self.abre(reverse('escaner:ip_avisos', args=[self.d.ip_pc.pk]))
        self.assertEqual(len([a for a in r.context['avisos'] if a.texto.startswith('Puerto 8443/')]), 1)

    def test_confirmar_el_de_un_vrf_no_cierra_el_de_la_global(self):
        global_ = PuertoAbierto.objects.create(ip=self.d.ip_pc, puerto=8443)
        self.assertIsNotNone(avisa(global_, 'nuevo'))
        del_vrf = PuertoAbierto.objects.create(ip=self.d.ip_vrf, puerto=8443)
        self.assertIsNone(avisa(del_vrf, 'nuevo'))
        del_vrf.estado = EstadoPuerto.CONFIRMADO
        del_vrf.save()
        self.assertEqual(len([t for t in self.abiertos() if t.startswith('Puerto 8443/')]), 1)
        global_.estado = EstadoPuerto.CONFIRMADO
        global_.save()
        self.assertEqual([t for t in self.abiertos() if t.startswith('Puerto 8443/')], [])


class EscanearEnUnVRF(PruebaWeb):
    """Marcar «Escanear» en un segmento de un VRF se guarda, con un aviso en el formulario y en la importación."""

    def setUp(self):
        super().setUp()
        con_vrf()

    def comprueba_csv(self, texto, plantilla):
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('segmentos.csv', texto.encode('utf-8-sig'), content_type='text/csv'),
            'plantilla': plantilla})
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        return Importacion.objects.order_by('-pk').first(), self.abre(r['Location']).context['analisis']

    def importa(self, importacion):
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        importacion.refresh_from_db()
        return importacion.resultado

    def mensajes(self, r):
        return [str(m) for m in get_messages(r.wsgi_request)]

    def test_formulario(self):
        # al dar de alta, «En el menú» es un desplegable (Automático / Sí / No); al editar, la casilla
        datos = {'red': '10.40.0.0/24', 'vrf': self.d.vrf.pk, 'estado': 'activo', 'escanear': 'on', 'en_menu': 'si'}
        r = self.client.post(url_de(Segmento, 'nuevo'), datos, follow=True)
        s = Segmento.objects.get(red='10.40.0.0/24')
        self.assertTrue(s.escanear)
        self.assertIn(AVISO_ESCANEAR_VRF, self.mensajes(r))
        # sin VRF, o sin marcar, no avisa
        r = self.client.post(url_de(Segmento, 'nuevo'), {**datos, 'red': '10.41.0.0/24', 'vrf': ''}, follow=True)
        self.assertNotIn(AVISO_ESCANEAR_VRF, self.mensajes(r))
        datos['en_menu'] = 'on'
        r = self.client.post(url_de(Segmento, 'editar', s.pk), {**datos, 'escanear': ''}, follow=True)
        self.assertNotIn(AVISO_ESCANEAR_VRF, self.mensajes(r))
        r = self.client.post(url_de(Segmento, 'editar', s.pk), datos, follow=True)
        self.assertIn(AVISO_ESCANEAR_VRF, self.mensajes(r))

    def test_la_ayuda_del_formulario(self):
        r = self.abre(url_de(Segmento, 'nuevo'))
        self.assertIn('Con VRF no se escanea', r.context['form'].fields['escanear'].help_text)
        con_vrf(False)
        r = self.abre(url_de(Segmento, 'nuevo'))
        self.assertNotIn('Con VRF no se escanea', r.context['form'].fields['escanear'].help_text)

    def test_importacion(self):
        importacion, analisis = self.comprueba_csv(
            'Red *;VRF;Escanear\r\n'
            '10.42.0.0/24;Gestión;Sí\r\n'
            '10.43.0.0/24;;Sí\r\n'
            '10.44.0.0/24;Gestión;No\r\n', 'segmentos')
        con_vrf_si, global_, con_vrf_no = analisis.hojas[0].filas
        self.assertEqual([f.estado for f in (con_vrf_si, global_, con_vrf_no)], ['nueva'] * 3)
        self.assertEqual(con_vrf_si.avisos, [AVISO_ESCANEAR_VRF])
        self.assertEqual((global_.avisos, con_vrf_no.avisos), ([], []))
        self.assertEqual(self.importa(importacion)['creadas'], 3)
        self.assertTrue(Segmento.objects.get(red='10.42.0.0/24', vrf=self.d.vrf).escanear)


class SinUsaVRF(PruebaWeb):
    """Sin «Usa VRF», las VRF no existen en la aplicación: sus páginas dan 404 aunque se escriba la dirección."""

    def paginas(self):
        vrf = self.d.vrf
        return [url_de(VRF, 'lista'), url_de(VRF, 'exportar'), url_de(VRF, 'nuevo'), vrf.get_absolute_url(),
                url_de(VRF, 'editar', vrf.pk), url_de(VRF, 'borrar', vrf.pk), url_de(VRF, 'historial', vrf.pk)]

    def test_404(self):
        con_vrf(False)
        for url in self.paginas():
            with self.subTest(url=url):
                self.abre(url, 404)
        # tampoco por POST
        self.assertEqual(self.client.post(url_de(VRF, 'nuevo'), {'nombre': 'Otra'}).status_code, 404)
        self.assertEqual(self.client.post(url_de(VRF, 'borrar', self.d.vrf.pk)).status_code, 404)
        self.assertTrue(VRF.objects.filter(pk=self.d.vrf.pk).exists())
        self.assertFalse(VRF.objects.filter(nombre='Otra').exists())

    def test_sin_entrar_primero_entrar(self):
        con_vrf(False)
        self.client.logout()
        r = self.client.get(url_de(VRF, 'lista'))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith(reverse('login')))

    def test_con_usa_vrf(self):
        con_vrf()
        for url in self.paginas():
            with self.subTest(url=url):
                self.abre(url)

    def test_la_busqueda_no_las_encuentra(self):
        con_vrf(False)
        r = self.abre(reverse('buscar') + '?q=Gestión')
        self.assertNotContains(r, self.d.vrf.get_absolute_url())
        con_vrf()
        r = self.abre(reverse('buscar') + '?q=Gestión')
        self.assertContains(r, self.d.vrf.get_absolute_url())

    def test_lo_demas_no_cambia(self):
        # las IPs de un VRF siguen abriéndose (sin la VRF a la vista)
        con_vrf(False)
        self.abre(self.d.ip_vrf.get_absolute_url())
        self.abre(url_de(DireccionIP, 'lista'))
