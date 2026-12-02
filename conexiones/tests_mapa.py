"""
Pruebas del mapa de la red (conexiones/mapa.py y su página): qué sale (las ubicaciones «En el mapa», sus máquinas, las
virtuales dentro de su anfitrión, los grupos, los segmentos de cada IP y los enlaces), en qué nivel se ve cada cosa,
las redes (ocultas de entrada, en su franja y lo que resalta cada una), que lo retirado no sale, que los textos van
escapados, que las consultas no crecen con las máquinas, los permisos, los filtros, la página (Cytoscape.js de las
librerías web y ningún script en línea) y que la guía dice lo mismo que el código. Todo inventado: nombres, redes
privadas y MACs 02:...
"""
import json
import re
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.templatetags.static import static
from django.test import SimpleTestCase
from django.urls import reverse

from maquinas.models import CategoriaMaquina, Fabricante, Maquina, Modelo
from nucleo.menu import MENU
from nucleo.pruebas import ConsultasFijas, PruebaWeb, inet, red
from red.models import DireccionIP, Segmento
from ubicaciones.models import Sede, Ubicacion

from . import mapa
from .models import Enlace, PuertoRed

MAPA = reverse('conexiones:mapa')
DATOS = reverse('conexiones:mapa_datos')
GUIA = Path(settings.BASE_DIR) / 'docs' / 'guia'


class ConMapa(PruebaWeb):
    """Una sede con un CPD (y un rack dentro), un armario aparte, una ubicación que no sale (con otra dentro que sí
    está marcada, y otra dentro de esta) y sus máquinas: un hipervisor con tres virtuales, tres NAS sin cables, un
    switch con un cable al hipervisor y otro a una máquina que no sale, un cortafuegos en tres segmentos, un servidor
    con la puerta de enlace de uno (en el armario), otro sin ubicación en dos segmentos, una retirada, una con un
    nombre que parece HTML y, dentro de la que no sale, un servidor y un hipervisor con una virtual que dice estar en
    el CPD."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        cls.sede = Sede.objects.create(nombre='Sede del mapa')
        cls.cpd = Ubicacion.objects.create(sede=cls.sede, nombre='CPD del mapa')
        cls.rack = Ubicacion.objects.create(sede=cls.sede, nombre='Rack A', padre=cls.cpd)
        cls.oculta = Ubicacion.objects.create(sede=cls.sede, nombre='Sala oculta', en_mapa=False)
        cls.dentro = Ubicacion.objects.create(sede=cls.sede, nombre='Armario visible')
        # marcadas, pero dentro de la que no sale: tampoco salen
        cls.bajo = Ubicacion.objects.create(sede=cls.sede, nombre='Armario de la oculta', padre=cls.oculta)
        cls.balda = Ubicacion.objects.create(sede=cls.sede, nombre='Balda', padre=cls.bajo)
        modelo = Modelo.objects.create(fabricante=Fabricante.objects.create(nombre='Hooli'), nombre='HX-9')

        def m(nombre, categoria, ubicacion=None, **campos):
            return Maquina.objects.create(nombre=nombre, categoria=cat[categoria], sede=cls.sede, ubicacion=ubicacion,
                                          **campos)
        cls.hv = m('hv-mapa', 'Hipervisor', cls.rack, modelo=modelo)
        cls.vms = [Maquina.objects.create(nombre=f'vm-mapa-{n}', tipo='virtual', categoria=cat['Servidor'],
                                          host=cls.hv, ubicacion=cls.oculta if n == 1 else None) for n in (1, 2, 3)]
        cls.nas = [m(f'nas-mapa-{n}', 'NAS', cls.rack) for n in (1, 2, 3)]
        cls.sw = m('sw-mapa', 'Switch', cls.rack, modelo=modelo)
        cls.fw = m('fw-mapa', 'Firewall', cls.cpd)
        cls.en_oculta = m('srv-en-la-oculta', 'Servidor', cls.oculta)
        cls.en_dentro = m('srv-en-el-armario', 'Servidor', cls.dentro)
        cls.en_bajo = m('srv-bajo-la-oculta', 'Servidor', cls.bajo)
        cls.en_balda = m('srv-en-la-balda', 'Servidor', cls.balda)
        cls.hv_bajo = m('hv-bajo-la-oculta', 'Hipervisor', cls.bajo)
        cls.vm_bajo = Maquina.objects.create(nombre='vm-bajo-la-oculta', tipo='virtual', categoria=cat['Servidor'],
                                             host=cls.hv_bajo, ubicacion=cls.cpd)
        cls.retirada = m('srv-retirado', 'Servidor', cls.cpd, estado='retirada')
        cls.raro = m('<script>alert(1)</script>&x', 'Servidor', cls.cpd)
        cls.suelta = m('srv-sin-ubicacion', 'Servidor')
        # los segmentos: tres /24 dentro de un /16 (el contenedor), y una IP que solo está en el /16
        cls.contenedor = Segmento.objects.create(red=red('10.50.0.0/16'), descripcion='Todo el mapa')
        cls.segs = [Segmento.objects.create(red=red(f'10.50.{n}.0/24'), vlan=100 + n, descripcion=f'Red {n}',
                                            puerta_enlace=inet('10.50.3.51/24') if n == 3 else None)
                    for n in (1, 2, 3)]

        def ip(maquina, direccion, principal=False):
            d = DireccionIP.objects.create(direccion=inet(direccion), maquina=maquina)
            if principal:
                maquina.ip_principal = d
                maquina.save(update_fields=['ip_principal'])
            return d
        for n, s in enumerate(cls.segs, start=1):
            ip(cls.fw, f'10.50.{n}.1/24', principal=n == 1)
        ip(cls.hv, '10.50.1.10/24', principal=True)
        for n, vm in enumerate(cls.vms, start=1):
            ip(vm, f'10.50.2.{20 + n}/24', principal=True)
        for n, nas in enumerate(cls.nas, start=1):
            ip(nas, f'10.50.1.{30 + n}/24', principal=True)
        ip(cls.sw, '10.50.9.5/16', principal=True)              # solo en el contenedor
        ip(cls.retirada, '10.50.3.99/24')
        ip(cls.en_oculta, '10.50.3.50/24')
        ip(cls.en_dentro, '10.50.3.51/24')                     # la puerta de enlace del tercero
        ip(cls.suelta, '10.50.1.77/24')                         # en dos, pero no es un equipo de red
        ip(cls.suelta, '10.50.2.77/24')
        # el cable del switch al hipervisor, con sus puertos, y uno con la retirada
        pa = PuertoRed.objects.create(maquina=cls.sw, puerto='GigabitEthernet1/0/1', velocidad=10000)
        pb = PuertoRed.objects.create(maquina=cls.hv, puerto='eno1', velocidad=10000)
        cls.cable = Enlace.objects.create(equipo_a=cls.sw, puerto_a=pa, equipo_b=cls.hv, puerto_b=pb, medio='fibra')
        cls.cable_retirada = Enlace.objects.create(equipo_a=cls.sw, equipo_b=cls.retirada)
        cls.cable_fuera = Enlace.objects.create(
            equipo_a=cls.en_oculta, equipo_b=cls.sw,
            puerto_b=PuertoRed.objects.create(maquina=cls.sw, puerto='GigabitEthernet1/0/2'))

    def datos(self, consulta='', usuario=None):
        if usuario is not None:
            self.client.force_login(usuario)
        r = self.abre(DATOS + (f'?{consulta}' if consulta else ''))
        self.assertEqual(r['Content-Type'], 'application/json; charset=utf-8')
        return r, json.loads(r.content)

    @staticmethod
    def por_id(datos):
        return {e['data']['id']: e for e in datos['elementos']}

    def nodo(self, datos, maquina):
        return self.por_id(datos)[f'm{maquina.pk}']


class QueSale(ConMapa):
    def test_las_ubicaciones_que_salen_y_las_que_no(self):
        _, d = self.datos()
        e = self.por_id(d)
        self.assertIn(f'u{self.cpd.pk}', e)
        self.assertEqual(e[f'u{self.rack.pk}']['data']['parent'], f'u{self.cpd.pk}')
        self.assertNotIn(f'u{self.oculta.pk}', e)                   # «Mostrar en el mapa» sin marcar
        self.assertNotIn(f'm{self.en_oculta.pk}', e)                # ni lo que tiene
        # el armario aparte, directamente en la sede
        self.assertEqual(e[f'u{self.dentro.pk}']['data']['parent'], f's{self.sede.pk}')
        self.assertIn('arriba', e[f'u{self.dentro.pk}']['classes'])
        self.assertIn(f'm{self.en_dentro.pk}', e)
        self.assertEqual(d['cifras']['ocultas'], 3)                 # la oculta y las dos de dentro
        # de lejos, el resumen de cada ubicación de arriba
        resumen = e[f'r{self.cpd.pk}']['data']
        self.assertEqual(resumen['niveles'], 'l')
        self.assertIn('3 NAS', resumen['etiqueta'])
        self.assertIn('3 MV', resumen['etiqueta'])
        self.assertIn('1 hipervisor', resumen['etiqueta'])

    def test_lo_de_dentro_de_una_oculta_tampoco_sale(self):
        """Aunque las de dentro estén marcadas: ni ellas ni sus máquinas, ni la virtual de un anfitrión de dentro
        (aunque diga estar en el CPD, que sale). Sus marcas no cambian."""
        _, d = self.datos('sin_ubicacion=on')
        e = self.por_id(d)
        for u in (self.oculta, self.bajo, self.balda):
            self.assertNotIn(f'u{u.pk}', e)
        for m in (self.en_oculta, self.en_bajo, self.en_balda, self.hv_bajo, self.vm_bajo):
            self.assertNotIn(f'm{m.pk}', e)
        self.assertFalse([x for x in d['elementos'] if 'bajo-la-oculta' in json.dumps(x)])
        # ni en el resumen del CPD (la virtual que dice estar en él)
        self.assertIn('3 MV', e[f'r{self.cpd.pk}']['data']['etiqueta'])
        self.assertEqual(sorted(Ubicacion.objects.filter(pk__in=[self.bajo.pk, self.balda.pk])
                                .values_list('en_mapa', flat=True)), [True, True])

    def test_al_volver_a_marcar_la_de_arriba_cada_una_segun_la_suya(self):
        Ubicacion.objects.filter(pk=self.oculta.pk).update(en_mapa=True)
        Ubicacion.objects.filter(pk=self.balda.pk).update(en_mapa=False)
        _, d = self.datos()
        e = self.por_id(d)
        self.assertEqual(e[f'u{self.oculta.pk}']['data']['parent'], f's{self.sede.pk}')
        self.assertEqual(e[f'u{self.bajo.pk}']['data']['parent'], f'u{self.oculta.pk}')
        self.assertNotIn(f'u{self.balda.pk}', e)                    # la suya, sin marcar
        self.assertNotIn(f'm{self.en_balda.pk}', e)
        for m in (self.en_oculta, self.en_bajo, self.hv_bajo):
            self.assertIn(f'm{m.pk}', e)
        # la virtual, con su anfitrión
        self.assertEqual(e[f'm{self.vm_bajo.pk}']['data']['parent'], f'v{self.hv_bajo.pk}')
        self.assertEqual(d['cifras']['ocultas'], 1)

    def test_las_ocultas_sin_consultas(self):
        filas = [(1, None, True), (2, 1, False), (3, 2, True), (4, 3, False), (5, 4, True), (6, 1, True),
                 (7, 8, True), (8, 7, True), (9, 99, True)]          # 7 y 8, una dentro de otra (no debería)
        for orden in (filas, filas[::-1]):
            with self.subTest(orden=orden[0][0]):
                self.assertEqual(mapa.ocultas(orden), {2: 2, 3: 2, 4: 4, 5: 4})

    def test_las_virtuales_dentro_de_su_anfitrion(self):
        _, d = self.datos()
        e = self.por_id(d)
        hv = e[f'm{self.hv.pk}']['data']
        self.assertEqual(hv['niveles'], 'mn')
        self.assertEqual(hv['parent'], f'u{self.rack.pk}')
        self.assertEqual([v['nombre'] for v in hv['info']['mv']], ['vm-mapa-1', 'vm-mapa-2', 'vm-mapa-3'])
        for vm in self.vms:                 # también la que dice estar en la ubicación que no sale
            datos = e[f'm{vm.pk}']['data']
            self.assertEqual((datos['parent'], datos['niveles']), (f'v{self.hv.pk}', 'n'))
            self.assertIn('mv', e[f'm{vm.pk}']['classes'].split())
            self.assertEqual(datos['info']['host'], 'hv-mapa')
        # el recuadro de las virtuales, solo de cerca; en el medio, «+3 MV» debajo del anfitrión
        self.assertEqual((e[f'v{self.hv.pk}']['data']['parent'], e[f'v{self.hv.pk}']['data']['niveles']),
                         (f'u{self.rack.pk}', 'n'))
        insignia = e[f'b{self.hv.pk}']
        self.assertEqual((insignia['data']['etiqueta'], insignia['data']['niveles'], insignia['data']['parent']),
                         ('+3 MV', 'm', f'u{self.rack.pk}'))
        self.assertEqual(insignia['position']['x'], e[f'm{self.hv.pk}']['position']['x'])
        self.assertGreater(insignia['position']['y'], e[f'm{self.hv.pk}']['position']['y'])

    def test_las_de_la_misma_categoria_sin_cables_en_un_grupo(self):
        _, d = self.datos()
        e = self.por_id(d)
        grupos = [x for x in d['elementos'] if x['data']['tipo'] == 'grupo'
                  and x['data']['nombre'].startswith('NAS')]
        self.assertEqual(len(grupos), 1)
        grupo = grupos[0]['data']
        self.assertEqual((grupo['nombre'], grupo['niveles']), ('NAS ×3', 'm'))
        self.assertEqual([m['nombre'] for m in grupo['miembros']], ['nas-mapa-1', 'nas-mapa-2', 'nas-mapa-3'])
        for nas in self.nas:
            self.assertEqual(e[f'm{nas.pk}']['data']['niveles'], 'n')
            self.assertEqual(e[f'm{nas.pk}']['data']['parent'], grupo['parent'])
        # el switch (de red) y el hipervisor, cada uno en su nodo
        self.assertEqual(e[f'm{self.sw.pk}']['data']['niveles'], 'mn')
        self.assertIn('de-red', e[f'm{self.sw.pk}']['classes'])

    def test_lo_de_cada_maquina(self):
        _, d = self.datos()
        sw = self.nodo(d, self.sw)['data']
        self.assertEqual(sw['etiqueta'], 'sw-mapa\n10.50.9.5\nHooli HX-9')
        self.assertEqual((sw['info']['fabricante'], sw['info']['modelo'], sw['info']['categoria']),
                         ('Hooli', 'HX-9', 'Switch'))
        self.assertEqual(sw['info']['url'], self.sw.get_absolute_url())
        self.assertEqual(sw['info']['ubicacion'], 'Sede del mapa · CPD del mapa / Rack A')

    def test_de_lejos_las_pasarelas_y_los_hipervisores(self):
        _, d = self.datos('sin_ubicacion=on')
        e = self.por_id(d)
        lejanos = {x['data']['id']: x for x in d['elementos'] if x['data']['tipo'] == 'lejano'
                   and x['data']['parent'] in (f'u{self.cpd.pk}', f'u{self.dentro.pk}', mapa.SIN_UBICACION)}
        # en el recuadro de arriba (el CPD, aunque estén en su rack): el cortafuegos (un equipo de red en tres
        # segmentos) y el hipervisor; en el armario, el servidor con la puerta de enlace del tercero
        self.assertEqual(set(lejanos), {f'f{self.fw.pk}', f'f{self.hv.pk}', f'f{self.en_dentro.pk}'})
        fw = lejanos[f'f{self.fw.pk}']
        self.assertEqual((fw['data']['parent'], fw['data']['niveles'], fw['data']['de']),
                         (f'u{self.cpd.pk}', 'l', f'm{self.fw.pk}'))
        self.assertEqual(fw['data']['etiqueta'], 'fw-mapa\n10.50.1.1')
        self.assertEqual(set(fw['classes'].split()), {'lejano', 'de-red', 'pasarela'})
        self.assertEqual(set(lejanos[f'f{self.hv.pk}']['classes'].split()), {'lejano', 'hipervisor'})
        self.assertEqual(lejanos[f'f{self.en_dentro.pk}']['data']['parent'], f'u{self.dentro.pk}')
        # el sin ubicación en dos segmentos no es una pasarela: no es un equipo de red
        self.assertNotIn(f'f{self.suelta.pk}', e)
        self.assertNotIn('une', e[f'm{self.suelta.pk}']['data']['info'])
        self.assertEqual(e[f'm{self.fw.pk}']['data']['info']['une'], [str(s.red) for s in self.segs])
        # dentro de su recuadro, arriba; el resumen, debajo
        a, b = e[f'u{self.cpd.pk}-a']['position'], e[f'u{self.cpd.pk}-b']['position']
        resumen = e[f'r{self.cpd.pk}']['position']
        for x in lejanos.values():
            if x['data']['parent'] == f'u{self.cpd.pk}':
                p = x['position']
                self.assertTrue(a['x'] < p['x'] < b['x'] and a['y'] < p['y'] < resumen['y'], x['data']['id'])

    def test_de_lejos_muchos_hipervisores_en_uno(self):
        cat = CategoriaMaquina.objects.get(nombre='Hipervisor')
        sala = Ubicacion.objects.create(sede=self.sede, nombre='Sala de hipervisores')
        hvs = [Maquina.objects.create(nombre=f'hv-sala-{n}', categoria=cat, ubicacion=sala)
               for n in range(mapa.HIPERVISORES_LEJOS + 1)]
        for n, hv in enumerate(hvs):
            Maquina.objects.create(nombre=f'vm-sala-{n}', tipo='virtual', categoria=cat, host=hv)
        _, d = self.datos()
        lejanos = [x['data'] for x in d['elementos']
                   if x['data']['tipo'] == 'lejano' and x['data']['parent'] == f'u{sala.pk}']
        self.assertEqual(len(lejanos), 1)
        self.assertEqual(lejanos[0]['nombre'], f'{mapa.HIPERVISORES_LEJOS + 1} hipervisores')
        self.assertEqual([m['nombre'] for m in lejanos[0]['miembros']], [h.nombre for h in hvs])

    def test_los_cables_a_una_que_no_sale_en_su_panel(self):
        _, d = self.datos()
        e = self.por_id(d)
        self.assertNotIn(f'l2-{self.cable_fuera.pk}', e)
        self.assertEqual(d['cifras']['enlaces'], 1)
        self.assertEqual(e[f'm{self.sw.pk}']['data']['info']['fuera'], [
            {'nombre': 'srv-en-la-oculta', 'url': self.en_oculta.get_absolute_url(),
             'puertos': 'GigabitEthernet1/0/2 → ?'}])
        self.assertNotIn('fuera', e[f'm{self.hv.pk}']['data']['info'])
        # con un filtro que la deja fuera, también
        _, d = self.datos(f'ubicacion={self.cpd.pk}')
        self.assertEqual([f['nombre'] for f in self.nodo(d, self.sw)['data']['info']['fuera']], ['srv-en-la-oculta'])

    def test_lo_retirado_no_sale(self):
        _, d = self.datos()
        e = self.por_id(d)
        self.assertNotIn(f'm{self.retirada.pk}', e)
        self.assertNotIn(f'l2-{self.cable_retirada.pk}', e)
        self.assertFalse([x for x in d['elementos'] if 'srv-retirado' in json.dumps(x)])

    def test_sin_ubicacion_solo_con_su_filtro(self):
        _, d = self.datos()
        self.assertNotIn(f'm{self.suelta.pk}', self.por_id(d))
        self.assertGreaterEqual(d['cifras']['sin_ubicacion'], 1)
        _, d = self.datos('sin_ubicacion=on')
        e = self.por_id(d)
        self.assertEqual(e[f'm{self.suelta.pk}']['data']['parent'], mapa.SIN_UBICACION)
        self.assertEqual(e[mapa.SIN_UBICACION]['data']['parent'], 's-sin')

    def test_cada_elemento_en_su_sitio(self):
        """Los ids no se repiten, cada padre y cada extremo existe, y cada máquina está dentro de los dos nodos de
        las esquinas de su recuadro."""
        _, d = self.datos('sin_ubicacion=on')
        ids = [x['data']['id'] for x in d['elementos']]
        self.assertEqual(len(ids), len(set(ids)))
        e = self.por_id(d)
        for x in d['elementos']:
            datos = x['data']
            if 'parent' in datos:
                self.assertIn(datos['parent'], e, datos['id'])
            if x['group'] == 'edges':
                self.assertIn(datos['source'], e)
                self.assertIn(datos['target'], e)
            if datos['tipo'] == 'maquina':
                a, b = e[f'{datos["parent"]}-a']['position'], e[f'{datos["parent"]}-b']['position']
                p = x['position']
                self.assertTrue(a['x'] < p['x'] < b['x'] and a['y'] < p['y'] < b['y'], datos['id'])
            self.assertTrue(set(datos['niveles']) <= {'l', 'm', 'n'} and datos['niveles'], datos['id'])


class Lineas(ConMapa):
    def test_nivel_3_cada_maquina_con_el_segmento_de_cada_ip(self):
        _, d = self.datos()
        cerca = {(x['data']['source'], x['data']['target']) for x in d['elementos']
                 if x['data']['tipo'] == 'l3' and x['data']['niveles'] == 'n'}
        # el cortafuegos, en los tres segmentos; el switch, en el contenedor (su IP no está en ningún /24)
        self.assertEqual({t for s, t in cerca if s == f'm{self.fw.pk}'}, {f'red{s.pk}' for s in self.segs})
        self.assertEqual({t for s, t in cerca if s == f'm{self.sw.pk}'}, {f'red{self.contenedor.pk}'})
        segmentos = {x['data']['id']: x for x in d['elementos'] if x['data']['tipo'] == 'segmento'}
        self.assertLessEqual({f'red{s.pk}' for s in [*self.segs, self.contenedor]}, set(segmentos))
        # una píldora «Red ...» con, de cerca, su descripción y su VLAN; de lejos, solo «Red ...»
        red = segmentos[f'red{self.segs[0].pk}']['data']
        self.assertEqual((red['etiqueta'], red['nombre']), ('Red 10.50.1.0/24\nRed 1 · VLAN 101', 'Red 10.50.1.0/24'))
        self.assertEqual(red['niveles'], 'lmn')
        self.assertEqual(red['forma'], {'l': list(mapa.pildora(['Red 10.50.1.0/24'])),
                                        'n': list(mapa.pildora(['Red 10.50.1.0/24', 'Red 1 · VLAN 101']))})

    def test_nivel_3_en_medio_y_de_lejos_juntas(self):
        _, d = self.datos()
        medio = {(x['data']['source'], x['data']['target']): x['data'].get('n') for x in d['elementos']
                 if x['data']['tipo'] == 'l3' and x['data']['niveles'] == 'm'}
        # los equipos de red, cada uno la suya; lo demás, del recuadro de su ubicación: en el rack, el hipervisor y
        # los 3 NAS en el primero y las 3 virtuales en el segundo
        self.assertEqual({k: n for k, n in medio.items() if k[0] == f'm{self.fw.pk}'},
                         {(f'm{self.fw.pk}', f'red{s.pk}'): 1 for s in self.segs})
        self.assertEqual(medio[(f'm{self.sw.pk}', f'red{self.contenedor.pk}')], 1)
        self.assertEqual(medio[(f'u{self.rack.pk}', f'red{self.segs[0].pk}')], 4)
        self.assertEqual(medio[(f'u{self.rack.pk}', f'red{self.segs[1].pk}')], 3)
        self.assertFalse({s for s, _ in medio} & {f'm{self.hv.pk}', *(f'm{n.pk}' for n in self.nas)})
        self.assertFalse([s for s, _ in medio if s.startswith('g')])
        lejos = {(x['data']['source'], x['data']['target']): x for x in d['elementos']
                 if x['data']['tipo'] == 'l3' and x['data']['niveles'] == 'l'}
        # de cada pasarela, a sus segmentos (las suyas, gruesas)
        for s in self.segs:
            self.assertIn('pasarela', lejos[(f'f{self.fw.pk}', f'red{s.pk}')]['classes'])
        self.assertIn((f'f{self.en_dentro.pk}', f'red{self.segs[2].pk}'), lejos)
        # del CPD (con lo de su rack) a cada segmento, lo demás: el hipervisor y los 3 NAS en el primero
        self.assertEqual(lejos[(f'u{self.cpd.pk}', f'red{self.segs[0].pk}')]['data']['n'], 4)
        self.assertEqual(lejos[(f'u{self.cpd.pk}', f'red{self.segs[1].pk}')]['data']['n'], 3)
        self.assertNotIn((f'u{self.cpd.pk}', f'red{self.segs[2].pk}'), lejos)      # solo el cortafuegos
        self.assertNotIn((f'u{self.dentro.pk}', f'red{self.segs[2].pk}'), lejos)   # solo la pasarela

    def test_nivel_2_los_cables_de_cerca(self):
        _, d = self.datos()
        cable = self.por_id(d)[f'l2-{self.cable.pk}']['data']
        self.assertEqual((cable['source'], cable['target'], cable['niveles']),
                         (f'm{self.sw.pk}', f'm{self.hv.pk}', 'n'))
        self.assertEqual((cable['pa'], cable['pb'], cable['etiqueta']), ('Gi1/0/1', 'eno1', '10G'))
        self.assertEqual(self.por_id(d)[f'l2-{self.cable.pk}']['classes'], 'l2 fibra')
        self.assertEqual(cable['info']['puerto_a'], 'GigabitEthernet1/0/1')
        self.assertEqual(d['cifras']['enlaces'], 1)


class Redes(ConMapa):
    """Las redes no se dibujan de entrada (las enseña «Ver redes», en el navegador), pero los datos las llevan con su
    sitio, encima del mapa y sin pisarse; y el desplegable «Redes» resalta lo que tiene una IP en una, en cada nivel."""

    def test_encima_del_mapa_y_sin_pisarse(self):
        _, d = self.datos('sin_ubicacion=on')
        e = self.por_id(d)
        redes = [x for x in d['elementos'] if x['data']['tipo'] == 'segmento']
        self.assertEqual(len(redes), d['cifras']['segmentos'])
        # todas, en la franja de encima de las sedes (entre ellas, BANDA)
        arriba = min(x['position']['y'] for x in d['elementos']
                     if x['data']['tipo'] == 'ancla' and x['data']['id'].startswith('s'))
        for x in redes:
            self.assertLess(x['position']['y'], arriba - mapa.BANDA / 2, x['data']['id'])
        # dos de la misma fila no se pisan, de lejos ni de cerca, ni con la letra más grande que se les deja (tope)
        for a in redes:
            for b in redes:
                if a is b or a['position']['y'] != b['position']['y']:
                    continue
                for nivel in ('l', 'n'):
                    anchos = [x['data']['tope'][nivel] * x['data']['forma'][nivel][0] for x in (a, b)]
                    self.assertGreaterEqual(abs(a['position']['x'] - b['position']['x']), sum(anchos) / 2,
                                            (a['data']['id'], b['data']['id'], nivel))
        # y sus líneas de nivel 3, en los tres niveles (el navegador las oculta con ellas)
        niveles = {x['data']['niveles'] for x in d['elementos'] if x['data']['tipo'] == 'l3'}
        self.assertEqual(niveles, {'l', 'm', 'n'})
        self.assertIn(f'l3n-{self.fw.pk}-{self.segs[0].pk}', e)

    def test_lo_que_resalta_cada_red(self):
        _, d = self.datos()
        redes = {r['pk']: r for r in d['redes']}
        e = self.por_id(d)
        # en orden de dirección; el contenedor, por el switch (su IP no está en ningún /24)
        orden = [r['pk'] for r in d['redes']]
        self.assertLess(orden.index(self.contenedor.pk), orden.index(self.segs[0].pk))
        self.assertLess(orden.index(self.segs[0].pk), orden.index(self.segs[1].pk))
        uno, dos, tres = (redes[s.pk] for s in self.segs)
        self.assertEqual((uno['texto'], uno['red'], uno['descripcion'], uno['vlan']),
                         ('Red 10.50.1.0/24', '10.50.1.0/24', 'Red 1', 101))
        for r in d['redes']:
            self.assertEqual(r['color'], e[r['id']]['data']['color'])
            self.assertLessEqual(set(r['resalta']), set(e), r['texto'])
        self.assertEqual(len({r['color'] for r in (uno, dos, tres)}), 3)
        grupo = next(x['data']['id'] for x in d['elementos'] if x['data']['tipo'] == 'grupo'
                     and x['data']['nombre'].startswith('NAS'))
        # la primera: el cortafuegos, el hipervisor y los tres NAS (en el medio, su grupo); de lejos, sus símbolos
        # y el resumen del CPD; las ubicaciones en las que están
        self.assertEqual(uno['equipos'], 5)
        self.assertEqual(set(uno['resalta']), {
            f'm{self.fw.pk}', f'm{self.hv.pk}', *(f'm{n.pk}' for n in self.nas), grupo, f'f{self.fw.pk}',
            f'f{self.hv.pk}', f'u{self.cpd.pk}', f'u{self.rack.pk}', f'r{self.cpd.pk}'})
        # la segunda: las virtuales (en el medio, el «+3 MV» de su anfitrión, no él: no está en ella)
        self.assertEqual(dos['equipos'], 4)
        self.assertEqual(set(dos['resalta']), {
            f'm{self.fw.pk}', *(f'm{v.pk}' for v in self.vms), f'b{self.hv.pk}', f'f{self.fw.pk}', f'f{self.hv.pk}',
            f'u{self.cpd.pk}', f'u{self.rack.pk}', f'r{self.cpd.pk}'})
        # la tercera: el cortafuegos y el servidor del armario (la puerta de enlace); ni la de la oculta ni la retirada
        self.assertEqual(tres['equipos'], 2)
        self.assertEqual(set(tres['resalta']), {
            f'm{self.fw.pk}', f'f{self.fw.pk}', f'u{self.cpd.pk}', f'r{self.cpd.pk}', f'm{self.en_dentro.pk}',
            f'f{self.en_dentro.pk}', f'u{self.dentro.pk}', f'r{self.dentro.pk}'})
        # con las sin ubicación, la suelta (en dos) y su recuadro
        _, d = self.datos('sin_ubicacion=on')
        uno = next(r for r in d['redes'] if r['pk'] == self.segs[0].pk)
        self.assertEqual(uno['equipos'], 6)
        self.assertLessEqual({f'm{self.suelta.pk}', mapa.SIN_UBICACION, 'r-sin'}, set(uno['resalta']))
        # una red sin nada en el mapa no sale en el desplegable
        _, d = self.datos(f'ubicacion={self.dentro.pk}')
        self.assertEqual([r['pk'] for r in d['redes']], [self.segs[2].pk])

    def test_el_panel_de_una_maquina_enlaza_sus_redes(self):
        _, d = self.datos()
        ips = self.nodo(d, self.fw)['data']['info']['ips']
        self.assertEqual({(i['segmento'], i['red']) for i in ips}, {(str(s.red), s.pk) for s in self.segs})
        self.assertEqual(self.nodo(d, self.sw)['data']['info']['ips'],
                         [{'ip': '10.50.9.5', 'segmento': '10.50.0.0/16', 'red': self.contenedor.pk}])
        self.assertEqual(self.por_id(d)[f'red{self.segs[0].pk}']['data']['info']['pk'], self.segs[0].pk)

    def test_la_pagina_sin_redes_de_entrada(self):
        html = self.abre(MAPA).content.decode()
        # la casilla, sin marcar; lo de las redes en la leyenda, oculto; el desplegable, vacío (lo llena el script)
        casilla = re.search(r'<input[^>]*id="mapa-ver-redes"[^>]*>', html).group(0)
        self.assertNotIn('checked', casilla)
        self.assertIn('Ver redes (nivel 3)', html)
        leyenda = re.findall(r'<li data-mapa-con-redes[^>]*>', html)
        self.assertEqual(len(leyenda), 3)
        self.assertTrue(all(' hidden' in li for li in leyenda))
        self.assertRegex(html, r'<div class="dropdown-menu[^"]*" id="mapa-redes-menu"[^>]*></div>')
        self.assertRegex(html, r'id="mapa-resalte"[^>]*hidden')
        self.assertRegex(html, r'id="mapa-redes-aviso"[^>]*hidden')
        # la cifra de las redes, con esa palabra (como el desplegable)
        self.assertRegex(html, r'data-cifra="segmentos">—</div><div class="text-secondary">redes</div>')
        # el script: sin «Ver redes» guardado, ocultas (una clase que no se ve); lo guardado, siempre con try
        from django.contrib.staticfiles import finders
        with open(finders.find('conexiones/mapa.js'), encoding='utf-8') as f:
            codigo = f.read()
        self.assertIn('var verRedes = false', codigo)
        self.assertIn("toggleClass('sin-redes', !verRedes)", codigo)
        self.assertIn("{selector: '.oculto, .sin-redes, .otra-red', style: {display: 'none'}}", codigo)
        lineas = [li for li in codigo.splitlines() if 'localStorage' in li]
        self.assertTrue(lineas)
        self.assertTrue(all('try {' in li and 'catch (e)' in li for li in lineas), lineas)
        # atenuar y resaltar no se animan (con miles de elementos, cuesta): el fundido, solo en lo que aparece
        self.assertEqual(codigo.count("'transition-property'"), 1)
        self.assertIn("{selector: '.fundido', style: {'transition-property': 'opacity'", codigo)

    def test_de_lejos_se_leen_o_no_salen(self):
        # con pocas, de lejos, con todo el mapa en una pantalla normal, se leen
        datos = mapa.lee()
        m = mapa.Mapa(datos, self.admin)
        m.monta()
        self.assertTrue(m.redes_caben)
        self.assertGreaterEqual(m.letra_redes, mapa.LETRA_MINIMA)
        self.assertTrue(self.datos()[1]['redes_caben'])
        # con muchas (el cortafuegos en sesenta más), no se leerían: de lejos no salen, ni sus líneas de lejos; en el
        # medio y de cerca, sí
        for n in range(60):
            Segmento.objects.create(red=red(f'10.51.{n}.0/24'))
            DireccionIP.objects.create(direccion=inet(f'10.51.{n}.1/24'), maquina=self.fw)
        m = mapa.Mapa(mapa.lee(), self.admin)
        m.monta()
        self.assertFalse(m.redes_caben)
        self.assertLess(m.letra_redes, mapa.LETRA_MINIMA)
        _, d = self.datos()
        self.assertFalse(d['redes_caben'])
        redes = [x for x in d['elementos'] if x['data']['tipo'] == 'segmento']
        self.assertGreater(len(redes), 60)
        self.assertEqual({x['data']['niveles'] for x in redes}, {'mn'})
        niveles = {x['data']['niveles'] for x in d['elementos'] if x['data']['tipo'] == 'l3'}
        self.assertEqual(niveles, {'m', 'n'})
        # el desplegable, con todas
        self.assertEqual(len(d['redes']), len(redes))

    def test_cada_linea_dice_su_red(self):
        _, d = self.datos()
        lineas = [x for x in d['elementos'] if x['data']['tipo'] == 'l3']
        # en el medio y de cerca, el nombre de su red y su sitio entre las de lo mismo (de lejos, no: se ven las redes)
        for x in lineas:
            dato = x['data']
            if dato['niveles'] == 'l':
                self.assertNotIn('red', dato)
                continue
            self.assertEqual(dato['red'], self.por_id(d)[dato['target']]['data']['nombre'])
            self.assertEqual(dato['largo'], max(len(y['data']['red']) for y in lineas if y['data']['niveles'] ==
                                                dato['niveles'] and y['data']['source'] == dato['source']))
        del_fw = sorted((x['data']['orden'], x['data']['target']) for x in lineas
                        if x['data']['source'] == f'm{self.fw.pk}' and x['data']['niveles'] == 'n')
        self.assertEqual([o for o, _ in del_fw], [0, 1, 2])
        # en tres redes: con su nombre siempre; con más, solo al pulsarla (muchas)
        self.assertFalse([x for x in lineas if 'muchas' in x['classes']])
        DireccionIP.objects.create(direccion=inet('10.50.9.1/16'), maquina=self.fw)
        _, d = self.datos()
        del_fw = [x for x in d['elementos'] if x['data']['tipo'] == 'l3' and x['data']['source'] == f'm{self.fw.pk}']
        self.assertEqual(len(del_fw), 2 * (mapa.REDES_CON_NOMBRE + 1))       # en el medio y de cerca
        self.assertTrue(all('muchas' in x['classes'] for x in del_fw))

    def test_la_red_resaltada_va_en_la_direccion_pero_no_en_los_datos(self):
        r = self.abre(f'{MAPA}?sede={self.sede.pk}&red={self.segs[0].pk}')
        self.assertContains(r, f'data-datos="{DATOS}?sede={self.sede.pk}"')
        self.assertTrue(r.context['hay_filtros'])
        r = self.abre(f'{MAPA}?red={self.segs[0].pk}')
        self.assertContains(r, f'data-datos="{DATOS}"')
        self.assertFalse(r.context['hay_filtros'])


class Escapado(ConMapa):
    def test_los_textos_van_escapados(self):
        r, d = self.datos()
        crudo = r.content.decode()
        self.assertNotIn('<script>', crudo)
        self.assertNotIn('&x', crudo)
        self.assertIn('\\u003cscript\\u003e', crudo)
        self.assertEqual(self.nodo(d, self.raro)['data']['nombre'], '<script>alert(1)</script>&x')

    def test_el_panel_escribe_texto_y_no_html(self):
        from django.contrib.staticfiles import finders
        with open(finders.find('conexiones/mapa.js'), encoding='utf-8') as f:
            codigo = f.read()
        self.assertNotIn('innerHTML', codigo)
        self.assertNotIn('insertAdjacentHTML', codigo)
        self.assertIn('textContent', codigo)


class Permisos(ConMapa):
    def test_sin_entrar_y_sin_permiso(self):
        self.client.logout()
        for url in (MAPA, DATOS):
            with self.subTest(url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 302)
        nadie = get_user_model().objects.create_user('sin.permisos', '', None)
        self.client.force_login(nadie)
        for url in (MAPA, DATOS):
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_solo_con_ver_los_enlaces_sin_enlaces_a_las_fichas(self):
        usuario = get_user_model().objects.create_user('solo.cables', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_enlace'))
        _, d = self.datos(usuario=usuario)
        sw = self.nodo(d, self.sw)['data']
        self.assertIsNone(sw['info']['url'])
        self.assertIsNone(self.por_id(d)[f'u{self.cpd.pk}']['data']['info']['url'])
        self.assertIsNone(self.por_id(d)[f'red{self.segs[0].pk}']['data']['info']['url'])
        self.assertEqual(self.por_id(d)[f'l2-{self.cable.pk}']['data']['info']['url'], self.cable.get_absolute_url())
        self.assertEqual(self.client.get(MAPA).status_code, 200)

    def test_los_grupos_de_siempre(self):
        for grupo in ('Uso diario', 'Solo lectura'):
            with self.subTest(grupo):
                self.client.force_login(self.usuario_con_grupo(grupo))
                self.assertEqual(self.client.get(DATOS).status_code, 200)
                self.client.logout()


class Filtros(ConMapa):
    def test_sede_ubicacion_y_segmento(self):
        _, d = self.datos(f'sede={self.sede.pk}')
        sedes = {x['data']['id'] for x in d['elementos'] if x['data']['tipo'] == 'sede'}
        self.assertEqual(sedes, {f's{self.sede.pk}'})
        _, d = self.datos(f'ubicacion={self.rack.pk}')
        e = self.por_id(d)
        self.assertIn(f'm{self.sw.pk}', e)
        self.assertNotIn(f'm{self.fw.pk}', e)           # en el CPD, fuera del rack
        self.assertIn('arriba', e[f'u{self.rack.pk}']['classes'])
        # el segmento: las que tienen una IP en él, y el anfitrión de las virtuales que la tienen
        _, d = self.datos(f'segmento={self.segs[1].pk}')
        maquinas = {x['data']['nombre'] for x in d['elementos'] if x['data']['tipo'] == 'maquina'}
        self.assertEqual(maquinas, {'fw-mapa', 'hv-mapa', 'vm-mapa-1', 'vm-mapa-2', 'vm-mapa-3'})
        self.assertNotIn(f'u{self.dentro.pk}', self.por_id(d))     # sin nada de él

    def test_un_filtro_que_no_vale(self):
        _, d = self.datos('sede=999999&segmento=x')
        self.assertEqual(len(d['errores']), 2)
        self.assertTrue(all(e.endswith('El mapa sale sin ese filtro.') for e in d['errores']))
        self.assertIn(f'm{self.sw.pk}', self.por_id(d))
        r = self.abre(f'{MAPA}?sede=999999')
        self.assertContains(r, 'La sede pedida no existe o está retirada.')

    def test_la_ubicacion_solo_entre_las_que_salen(self):
        formulario = mapa.MapaFiltro()
        opciones = set(formulario.fields['ubicacion'].queryset)
        self.assertLessEqual({self.cpd, self.rack, self.dentro}, opciones)
        # ni la oculta ni las de dentro de ella, aunque estén marcadas
        self.assertFalse({self.oculta, self.bajo, self.balda} & opciones)
        html = self.abre(MAPA).content.decode()
        desplegable = re.search(r'<select name="ubicacion".*?</select>', html, re.S).group(0)    # no la del segmento
        self.assertIn(f'<option value="{self.rack.pk}">', desplegable)
        self.assertNotIn(f'<option value="{self.bajo.pk}">', desplegable)
        # pedida, no vale: el mapa sale sin ella
        _, d = self.datos(f'ubicacion={self.balda.pk}')
        self.assertEqual(d['errores'], ['La ubicación pedida no existe, está retirada o no sale en el mapa. El mapa '
                                        'sale sin ese filtro.'])
        self.assertIn(f'u{self.cpd.pk}', self.por_id(d))
        # al volver a marcar la de arriba, sí
        Ubicacion.objects.filter(pk=self.oculta.pk).update(en_mapa=True)
        self.assertLessEqual({self.oculta, self.bajo, self.balda}, set(mapa.MapaFiltro().fields['ubicacion'].queryset))
        _, d = self.datos(f'ubicacion={self.balda.pk}')
        self.assertEqual(d['errores'], [])
        self.assertIn(f'm{self.en_balda.pk}', self.por_id(d))


class LaPagina(ConMapa):
    def test_con_cytoscape_de_las_librerias_y_sin_scripts_en_linea(self):
        r = self.abre(MAPA)
        html = r.content.decode()
        self.assertEqual(r.context['titulo'], 'Mapa de red')
        self.assertIn(f'<script src="{static("vendor/cytoscape/cytoscape.min.js")}" defer></script>', html)
        self.assertIn(f'<script src="{static("conexiones/mapa.js")}" defer></script>', html)
        self.assertIn(f'<link rel="stylesheet" href="{static("conexiones/mapa.css")}">', html)
        self.assertIn(f'data-datos="{DATOS}"', html)

        def en_linea(texto):
            return re.findall(r'<script(?![^>]*\bsrc=)[^>]*>.*?</script>', texto, re.S)
        otra = self.abre(reverse('conexiones:enlace_lista')).content.decode()
        self.assertEqual(en_linea(html), en_linea(otra))
        self.assertNotRegex(html, r'\son[a-z]+="')
        self.assertIn("script-src 'self'", r['Content-Security-Policy'])
        # la vista de cables, enlazada
        self.assertIn(f'href="{reverse("conexiones:diagrama")}"', html)

    def test_los_filtros_pasan_a_los_datos(self):
        r = self.abre(f'{MAPA}?sede={self.sede.pk}&sin_ubicacion=on')
        self.assertContains(r, f'data-datos="{DATOS}?sede={self.sede.pk}&amp;sin_ubicacion=on"')
        self.assertTrue(r.context['hay_filtros'])

    def test_el_menu_y_la_vista_de_cables(self):
        conexiones = next(opciones for titulo, _, opciones in MENU if titulo == 'Conexiones')
        self.assertEqual(conexiones[-2:], [
            ('Mapa de red', 'conexiones:mapa', '', 'ti-map-2', 'conexiones.view_enlace', 'conexiones.mapa'),
            ('Vista de cables', 'conexiones:diagrama', '', 'ti-topology-complex', 'conexiones.view_enlace',
             'conexiones.diagrama')])
        self.assertEqual(self.abre(MAPA).context['menu_url_activa'], MAPA)
        cables = self.abre(reverse('conexiones:diagrama'))
        self.assertEqual(cables.context['titulo'], 'Vista de cables')
        self.assertContains(cables, f'href="{MAPA}"')

    def test_los_datos_van_comprimidos_si_se_aceptan(self):
        r = self.client.get(DATOS, HTTP_ACCEPT_ENCODING='gzip, deflate')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Encoding'], 'gzip')
        import gzip
        self.assertIn('elementos', json.loads(gzip.decompress(r.content)))
        self.assertNotIn('Content-Encoding', self.client.get(DATOS))

    def test_ver_en_el_mapa_desde_la_ficha_de_la_ubicacion_y_la_sede(self):
        enlace = f'href="{MAPA}?ubicacion={self.cpd.pk}"'
        r = self.abre(self.cpd.get_absolute_url())
        self.assertContains(r, enlace)
        self.assertContains(r, 'Ver en el mapa')
        r = self.abre(self.oculta.get_absolute_url())
        self.assertContains(r, 'No sale: «Mostrar en el mapa» está sin marcar')
        self.assertNotContains(r, f'{MAPA}?ubicacion=')
        # las de dentro, marcadas: por la de más abajo sin marcar de las que la contienen, enlazada
        for u in (self.bajo, self.balda):
            with self.subTest(u.nombre):
                r = self.abre(u.get_absolute_url())
                self.assertContains(r, f'No sale: está dentro de «<a href="{self.oculta.get_absolute_url()}">Sala '
                                       'oculta</a>», que tiene «Mostrar en el mapa» sin marcar', html=False)
                self.assertNotContains(r, f'{MAPA}?ubicacion=')
        Ubicacion.objects.filter(pk=self.bajo.pk).update(en_mapa=False)
        self.assertIn(f'«<a href="{self.bajo.get_absolute_url()}">Sala oculta / Armario de la oculta</a>»',
                      mapa.fila_ubicacion(Ubicacion.objects.get(pk=self.balda.pk))[1]['valor'])
        self.assertEqual(mapa.fila_ubicacion(Ubicacion.objects.get(pk=self.bajo.pk))[1]['valor'],
                         'No sale: «Mostrar en el mapa» está sin marcar')
        # al volver a marcar las de arriba, la suya
        Ubicacion.objects.filter(pk__in=[self.oculta.pk, self.bajo.pk]).update(en_mapa=True)
        self.assertContains(self.abre(self.balda.get_absolute_url()), f'href="{MAPA}?ubicacion={self.balda.pk}"')
        self.assertContains(self.abre(self.sede.get_absolute_url()), f'href="{MAPA}?sede={self.sede.pk}"')
        # la retirada, sin fila
        self.cpd.estado = 'retirada'
        self.assertIsNone(mapa.fila_ubicacion(self.cpd))

    def test_la_libreria_es_la_del_dockerfile(self):
        dockerfile = (Path(settings.BASE_DIR) / 'Dockerfile').read_text(encoding='utf-8')
        self.assertIn('"$cdn/cytoscape@3.35.0/dist/cytoscape.min.js"', dockerfile)


class CientosDeMaquinas(ConsultasFijas):
    """Las consultas de los datos del mapa (y de la ficha de una ubicación dentro de una oculta) no crecen con las
    máquinas ni con las ubicaciones: cada tanda, un rack con un hipervisor y sus virtuales, NAS, un switch con cables
    y sus IPs, y una ubicación oculta con otra dentro (marcada) con un hipervisor y una virtual que dice estar en el
    rack."""

    def setUp(self):
        super().setUp()
        self.cat = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.sede = Sede.objects.create(nombre='Sede grande')
        self.segmentos = [Segmento.objects.create(red=red(f'10.60.{n}.0/24')) for n in range(4)]
        self.sala = Ubicacion.objects.create(sede=self.sede, nombre='Sala fija')
        self.de_la_oculta = Ubicacion.objects.create(sede=self.sede, nombre='Dentro fija', padre=Ubicacion.objects
                                                     .create(sede=self.sede, nombre='Oculta fija', en_mapa=False))

    def crea(self, desde, hasta):
        for n in range(desde, hasta):
            rack = Ubicacion.objects.create(sede=self.sede, nombre=f'Rack {n}')
            hv = Maquina.objects.create(nombre=f'hv-{n}', categoria=self.cat['Hipervisor'], ubicacion=rack)
            sw = Maquina.objects.create(nombre=f'sw-{n}', categoria=self.cat['Switch'], ubicacion=rack)
            Enlace.objects.create(equipo_a=sw, equipo_b=hv, puerto_a=PuertoRed.objects.create(maquina=sw, puerto='1'))
            for k in range(3):
                vm = Maquina.objects.create(nombre=f'vm-{n}-{k}', tipo='virtual', categoria=self.cat['Servidor'],
                                            host=hv)
                nas = Maquina.objects.create(nombre=f'nas-{n}-{k}', categoria=self.cat['NAS'], ubicacion=rack)
                for i, maquina in enumerate((vm, nas)):
                    ip = DireccionIP.objects.create(direccion=inet(f'10.60.{k}.{n * 8 + i * 4 + 1}/24'),
                                                    maquina=maquina)
                    maquina.ip_principal = ip
                    maquina.save(update_fields=['ip_principal'])
            oculta = Ubicacion.objects.create(sede=self.sede, nombre=f'Oculta {n}', en_mapa=False)
            dentro = Ubicacion.objects.create(sede=self.sede, nombre=f'Dentro {n}', padre=oculta)
            hv_oculto = Maquina.objects.create(nombre=f'hv-oculto-{n}', categoria=self.cat['Hipervisor'],
                                               ubicacion=dentro)
            Maquina.objects.create(nombre=f'vm-oculta-{n}', tipo='virtual', categoria=self.cat['Servidor'],
                                   host=hv_oculto, ubicacion=rack)

    def test_las_consultas_no_crecen(self):
        self.no_crecen([DATOS, f'{DATOS}?sin_ubicacion=on', f'{DATOS}?segmento={self.segmentos_pk()}',
                        f'{DATOS}?ubicacion={self.sala.pk}', MAPA, self.de_la_oculta.get_absolute_url()], self.crea)

    def segmentos_pk(self):
        return self.segmentos[0].pk


class Textos(SimpleTestCase):
    def test_el_plural_de_las_categorias(self):
        casos = {('NAS', 7): '7 NAS', ('Hipervisor', 2): '2 hipervisores', ('Switch', 3): '3 switches',
                 ('Router', 2): '2 routers', ('Firewall', 1): '1 firewall', ('Punto de acceso wifi', 2):
                 '2 puntos de acceso wifi', ('Impresora', 4): '4 impresoras', ('Portátil', 2): '2 portátiles',
                 ('Cámara IP', 3): '3 cámaras IP', ('Servidor', 1): '1 servidor', ('SAI', 2): '2 SAI',
                 ('Teléfono IP', 2): '2 teléfonos IP', ('Sin categoría', 3): '3 sin categoría'}
        for (nombre, n), esperado in casos.items():
            with self.subTest(nombre):
                self.assertEqual(mapa.plural(nombre, n), esperado)

    def test_el_resumen(self):
        from collections import Counter
        self.assertEqual(mapa.resumen(Counter({'Hipervisor': 2, 'NAS': 7, 'Switch': 3}), 12),
                         '7 NAS · 3 switches · 2 hipervisores · 12 MV')
        muchas = Counter({f'Cat{n}': 1 for n in range(8)})
        self.assertTrue(mapa.resumen(muchas, 0).endswith('3 más'))
        self.assertEqual(mapa.resumen(Counter(), 0), 'Nada dentro')

    def test_el_segmento_de_cada_ip_el_mas_pequeno_de_su_vrf(self):
        class S:
            def __init__(self, pk, texto, vrf=None):
                self.pk, self.red, self.vrf_id = pk, red(texto), vrf
        indice = mapa.Segmentos({1: S(1, '10.0.0.0/8'), 2: S(2, '10.1.0.0/16'), 3: S(3, '10.1.2.0/24'),
                                 4: S(4, '10.1.2.0/24', vrf=9)})
        self.assertEqual(indice.de(inet('10.1.2.3/24'), None).pk, 3)
        self.assertEqual(indice.de(inet('10.1.9.3/16'), None).pk, 2)
        self.assertEqual(indice.de(inet('10.200.0.1/8'), None).pk, 1)
        self.assertEqual(indice.de(inet('10.1.2.3/24'), 9).pk, 4)
        self.assertIsNone(indice.de(inet('192.168.1.1/24'), None))
        self.assertIsNone(indice.de(inet('fd00::1/64'), None))


@skipUnless(GUIA.is_dir(), 'sin docs/guia')
class LaGuia(SimpleTestCase):
    """docs/guia/mapa-de-red.md dice lo mismo que el código."""

    def test_los_niveles_y_el_refresco(self):
        guia = (GUIA / 'mapa-de-red.md').read_text(encoding='utf-8')
        texto = lambda z: f'{z:.0%}'.replace('%', ' %')     # noqa: E731
        self.assertIn(f'por debajo del {texto(mapa.NIVELES["medio"])}', guia)
        self.assertIn(f'desde el {texto(mapa.NIVELES["cerca"])}', guia)
        self.assertIn(f'cada {mapa.REFRESCO // 60} minutos', guia)
        self.assertIn('Mostrar en el mapa', guia)
        # una sin marcar oculta lo de dentro, que guarda su marca
        self.assertIn('Las de dentro **guardan su marca**', guia)
        self.assertNotIn('las ubicaciones de dentro que sigan marcadas salen igual', guia)
        self.assertIn('](diagrama-de-red.md)', guia)
        # las redes: de entrada no se dibujan; «Redes» resalta (en la dirección) y «Ver redes» las dibuja
        for texto in ('**Ver redes (nivel 3)**', '**Redes**', '`?red=`', 'no se dibujan',
                      '**cada línea lleva el nombre de su red**', 'Con muchas redes, de lejos no se dibujan',
                      f'está en más de {["dos", "tres", "cuatro"][mapa.REDES_CON_NOMBRE - 2]} redes'):
            self.assertIn(texto, guia)
        indice = (GUIA / 'README.md').read_text(encoding='utf-8')
        self.assertIn('](mapa-de-red.md)', indice)
