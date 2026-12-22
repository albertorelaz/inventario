"""
Pruebas de los enlaces sugeridos (conexiones/sugerencias.py): cada motivo (tabla de MACs, descripción del puerto,
varias máquinas en un puerto y misma ubicación), lo que no sale (retiradas, virtuales, ya enlazadas, puertos con
enlace, descartadas), la página con sus filtros y sus botones (crear, descartar, volver a sacarlas), la tarjeta de la
ficha, la línea de Inicio y que las consultas no crecen con las máquinas.
"""
from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from maquinas.models import MAC, CategoriaMaquina, Maquina
from nucleo.historial import modelo_eventos
from nucleo.pruebas import PruebaWeb
from ubicaciones.models import Ubicacion

from .models import Enlace, MacVista, OrigenEnlace, OrigenMacVista, PuertoRed, SugerenciaDescartada
from .sugerencias import ALTA, BAJA, MEDIA, de_maquina, sugerencias


def mac(n):
    return f'00:00:5e:00:53:{n:02x}'


class Base(PruebaWeb):
    def setUp(self):
        super().setUp()
        self.categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        self.planta = Ubicacion.objects.create(sede=self.d.sede, nombre='Planta 1')
        self.aula = Ubicacion.objects.create(sede=self.d.sede, padre=self.planta, nombre='Aula 3')
        self.gestionado = self.maquina('sw-planta1', 'Switch', self.planta)
        self.puertos = {n: PuertoRed.objects.create(maquina=self.gestionado, puerto=n)
                        for n in ('Gi1/0/1', 'Gi1/0/2', 'Gi1/0/3', 'Gi1/0/48')}
        # tiene tabla de MACs: algo suyo se ha visto (en el puerto hacia arriba)
        self.ve(self.gestionado, self.puertos['Gi1/0/48'], mac(0xf0))
        self.sin_gestion = self.maquina('sw-aula3', 'Switch', self.aula)
        self.n = 0

    def maquina(self, nombre, categoria='Sobremesa', ubicacion=None, macs=0, **campos):
        m = Maquina.objects.create(nombre=nombre, categoria=self.categoria[categoria], ubicacion=ubicacion,
                                   sede=self.d.sede, **campos)
        for _ in range(macs):
            self.n = getattr(self, 'n', 0) + 1
            MAC.objects.create(direccion=mac(self.n), maquina=m)
        return m

    def ve(self, switch, puerto, direccion, hace=timedelta(minutes=5), origen=OrigenMacVista.SNMP):
        cuando = timezone.now() - hace
        return MacVista.objects.create(switch=switch, puerto=puerto, mac=direccion, vlan=10, origen=origen,
                                       primera_vez=cuando, ultima_vez=cuando)

    def de(self, maquina):
        """Las de una máquina: (equipo, otro, puerto, confianza, motivos)."""
        return sorted((s.equipo.nombre, s.otro.nombre, s.puerto.puerto if s.puerto else None, s.confianza,
                       tuple(s.criterios)) for s in de_maquina(sugerencias(), maquina))


class PorUbicacion(Base):
    def test_un_pc_y_un_switch_sin_gestion_en_el_mismo_aula(self):
        pc = self.maquina('pc-aula3-01', ubicacion=self.aula)
        self.assertEqual(self.de(pc), [('pc-aula3-01', 'sw-aula3', None, MEDIA, ('ubicacion',))])
        s, = de_maquina(sugerencias(), pc)
        self.assertIn('Aula 3', s.motivos[0])
        self.assertIn('es el único switch sin tabla de MACs', s.motivos[0])

    def test_varios_switches_sin_gestion_baja(self):
        pc = self.maquina('pc-aula3-01', ubicacion=self.aula)
        self.maquina('sw-aula3-b', 'Switch', self.aula)
        self.assertEqual(self.de(pc), [('pc-aula3-01', 'sw-aula3', None, BAJA, ('ubicacion',)),
                                       ('pc-aula3-01', 'sw-aula3-b', None, BAJA, ('ubicacion',))])

    def test_el_switch_en_la_ubicacion_de_encima_baja(self):
        otra = Ubicacion.objects.create(sede=self.d.sede, padre=self.planta, nombre='Despacho 2')
        pc = self.maquina('pc-despacho', ubicacion=otra)
        self.assertEqual(self.de(pc), [])           # en la de encima solo está el gestionado (tiene tabla de MACs)
        self.maquina('sw-pasillo', 'Switch', self.planta)
        self.assertEqual(self.de(pc), [('pc-despacho', 'sw-pasillo', None, BAJA, ('ubicacion',))])

    def test_un_switch_con_tabla_de_macs_no(self):
        """Si estuviera en un switch que se lee, se vería: no se sugiere."""
        pc = self.maquina('pc-planta', ubicacion=self.planta)
        self.assertEqual(self.de(pc), [])

    def test_lo_que_no_sale(self):
        retirada = self.maquina('pc-viejo', ubicacion=self.aula, estado='retirada')
        virtual = self.maquina('vm-aula', 'Servidor', ubicacion=self.aula, tipo='virtual')
        con_enlace = self.maquina('pc-con-cable', ubicacion=self.aula)
        Enlace.objects.create(equipo_a=con_enlace, equipo_b=self.gestionado, puerto_b=self.puertos['Gi1/0/3'])
        otro_switch = self.maquina('sw-aula3-c', 'Switch', self.aula)
        for m in (retirada, virtual, con_enlace, otro_switch):
            self.assertEqual([x for x in self.de(m) if x[0] == m.nombre], [], m)

    def test_se_ve_en_un_puerto_entonces_no_por_ubicacion(self):
        pc = self.maquina('pc-aula3-02', ubicacion=self.aula, macs=1)
        self.ve(self.gestionado, self.puertos['Gi1/0/1'], pc.macs.get().direccion)
        self.assertEqual(self.de(pc), [('pc-aula3-02', 'sw-planta1', 'Gi1/0/1', ALTA, ('macs',))])

    def test_solo_en_un_uplink_o_por_arp_si_sale_por_ubicacion(self):
        pc = self.maquina('pc-aula3-03', ubicacion=self.aula, macs=1)
        self.puertos['Gi1/0/48'].es_enlace_manual = True
        self.puertos['Gi1/0/48'].save()
        self.ve(self.gestionado, self.puertos['Gi1/0/48'], pc.macs.get().direccion)
        router = self.maquina('rt-sede', 'Router', self.planta)
        rp = PuertoRed.objects.create(maquina=router, puerto='ge-0/0/1')
        self.ve(router, rp, pc.macs.get().direccion, origen=OrigenMacVista.ARP)
        self.assertEqual(self.de(pc), [('pc-aula3-03', 'sw-aula3', None, MEDIA, ('ubicacion',))])


class PorMacs(Base):
    def test_sola_en_un_puerto_alta_y_con_ajenas_media(self):
        pc = self.maquina('pc-planta-01', ubicacion=self.planta, macs=1)
        self.ve(self.gestionado, self.puertos['Gi1/0/2'], pc.macs.get().direccion)
        self.assertEqual(self.de(pc), [('pc-planta-01', 'sw-planta1', 'Gi1/0/2', ALTA, ('macs',))])
        s, = de_maquina(sugerencias(), pc)
        self.assertIn('00:00:5E:00:53:01', s.motivos[0])
        self.ve(self.gestionado, self.puertos['Gi1/0/2'], mac(0x99))       # de nadie
        self.assertEqual(self.de(pc), [('pc-planta-01', 'sw-planta1', 'Gi1/0/2', MEDIA, ('macs',))])

    def test_cuenta_la_vista_mas_reciente(self):
        pc = self.maquina('pc-planta-02', ubicacion=self.planta, macs=1)
        direccion = pc.macs.get().direccion
        self.ve(self.gestionado, self.puertos['Gi1/0/1'], direccion, hace=timedelta(days=3))
        self.ve(self.gestionado, self.puertos['Gi1/0/2'], direccion)
        self.assertEqual(self.de(pc), [('pc-planta-02', 'sw-planta1', 'Gi1/0/2', ALTA, ('macs',))])

    def test_ya_enlazados_o_puerto_con_enlace_no(self):
        pc = self.maquina('pc-planta-03', ubicacion=self.planta, macs=1)
        otro = self.maquina('pc-planta-04', ubicacion=self.planta)
        self.ve(self.gestionado, self.puertos['Gi1/0/2'], pc.macs.get().direccion)
        e = Enlace.objects.create(equipo_a=otro, equipo_b=self.gestionado, puerto_b=self.puertos['Gi1/0/2'])
        self.assertEqual(self.de(pc), [])
        e.delete()
        Enlace.objects.create(equipo_a=pc, equipo_b=self.gestionado)
        self.assertEqual(self.de(pc), [])

    def test_una_virtual_no_cuenta_en_el_puerto_de_su_anfitrion(self):
        host = self.maquina('esx-planta', 'Hipervisor', self.planta, macs=1)
        vm = self.maquina('vm-planta', 'Servidor', self.planta, macs=1, tipo='virtual', host=host)
        self.ve(self.gestionado, self.puertos['Gi1/0/3'], host.macs.get().direccion)
        self.ve(self.gestionado, self.puertos['Gi1/0/3'], vm.macs.get().direccion)
        self.assertEqual(self.de(host), [('esx-planta', 'sw-planta1', 'Gi1/0/3', ALTA, ('macs',))])


class PorDescripcion(Base):
    def test_el_puerto_la_nombra(self):
        pc = self.maquina('PC-AULA3-01.example.org', ubicacion=self.planta)
        self.puertos['Gi1/0/1'].descripcion = 'pc-aula3-01 (profesor)'
        self.puertos['Gi1/0/1'].save()
        self.assertEqual(self.de(pc), [('PC-AULA3-01.example.org', 'sw-planta1', 'Gi1/0/1', ALTA, ('descripcion',))])
        s, = de_maquina(sugerencias(), pc)
        self.assertIn('«pc-aula3-01 (profesor)»', s.motivos[0])

    def test_nombres_repetidos_o_cortos_no_y_varias_media(self):
        self.maquina('pc-1', ubicacion=self.planta)
        self.maquina('pc-1.example.org', ubicacion=self.aula)
        corto = self.maquina('ab', ubicacion=self.planta)
        self.puertos['Gi1/0/1'].descripcion = 'pc-1 ab'
        self.puertos['Gi1/0/1'].save()
        self.assertEqual([s for s in sugerencias() if 'descripcion' in s.criterios], [])
        self.assertEqual(self.de(corto), [])
        uno = self.maquina('impresora-02', 'Impresora', self.planta)
        dos = self.maquina('impresora-03', 'Impresora', self.planta)
        self.puertos['Gi1/0/2'].descripcion = 'impresora-02/impresora-03'
        self.puertos['Gi1/0/2'].save()
        self.assertEqual(self.de(uno), [('impresora-02', 'sw-planta1', 'Gi1/0/2', MEDIA, ('descripcion',))])
        self.assertEqual(self.de(dos), [('impresora-03', 'sw-planta1', 'Gi1/0/2', MEDIA, ('descripcion',))])

    def test_dos_motivos_una_sugerencia(self):
        pc = self.maquina('pc-planta-09', ubicacion=self.planta, macs=1)
        self.ve(self.gestionado, self.puertos['Gi1/0/3'], pc.macs.get().direccion)
        self.ve(self.gestionado, self.puertos['Gi1/0/3'], mac(0x98))
        self.puertos['Gi1/0/3'].descripcion = 'pc-planta-09'
        self.puertos['Gi1/0/3'].save()
        self.assertEqual(self.de(pc), [('pc-planta-09', 'sw-planta1', 'Gi1/0/3', ALTA, ('macs', 'descripcion'))])
        s, = de_maquina(sugerencias(), pc)
        self.assertEqual(len(s.motivos), 2)


class PorDetras(Base):
    def test_varias_maquinas_en_un_puerto_y_un_switch_sin_gestion_en_su_aula(self):
        pcs = [self.maquina(f'pc-aula3-1{i}', ubicacion=self.aula, macs=1) for i in range(3)]
        for pc in pcs:
            self.ve(self.gestionado, self.puertos['Gi1/0/1'], pc.macs.get().direccion)
        self.assertEqual(self.de(self.sin_gestion), [
            *[(pc.nombre, 'sw-aula3', None, MEDIA, ('detras',)) for pc in pcs],
            ('sw-aula3', 'sw-planta1', 'Gi1/0/1', MEDIA, ('detras',))])
        # con su cable hacia arriba ya apuntado a otro sitio, ninguna
        otro = self.maquina('sw-planta1-b', 'Switch', self.planta)
        Enlace.objects.create(equipo_a=self.sin_gestion, equipo_b=otro)
        self.assertEqual(self.de(self.sin_gestion), [])

    def test_si_una_es_un_switch_ese_va_al_puerto(self):
        detras = self.maquina('sw-aula3-gestion', 'Switch', self.aula, macs=1)
        pc = self.maquina('pc-aula3-20', ubicacion=self.aula, macs=1)
        self.ve(self.gestionado, self.puertos['Gi1/0/2'], detras.macs.get().direccion)
        self.ve(self.gestionado, self.puertos['Gi1/0/2'], pc.macs.get().direccion)
        self.assertEqual(self.de(detras), [('pc-aula3-20', 'sw-aula3-gestion', None, MEDIA, ('detras',)),
                                           ('sw-aula3-gestion', 'sw-planta1', 'Gi1/0/2', MEDIA, ('detras',))])
        # con su cable a este switch ya apuntado (sin puerto), el PC sigue yendo detrás de él
        e = Enlace.objects.create(equipo_a=detras, equipo_b=self.gestionado)
        self.assertEqual(self.de(detras), [('pc-aula3-20', 'sw-aula3-gestion', None, MEDIA, ('detras',))])
        # y a otro sitio, ninguna
        e.delete()
        Enlace.objects.create(equipo_a=detras, equipo_b=self.maquina('sw-planta1-b', 'Switch', self.planta))
        self.assertEqual(self.de(detras), [])
        Enlace.objects.all().delete()
        # si ese switch tiene tabla de MACs, ella dirá dónde va el PC
        self.ve(detras, PuertoRed.objects.create(maquina=detras, puerto='1'), mac(0x97))
        self.assertEqual(self.de(detras), [('sw-aula3-gestion', 'sw-planta1', 'Gi1/0/2', MEDIA, ('detras',))])


class Pagina(Base):
    def setUp(self):
        super().setUp()
        self.pc = self.maquina('pc-aula3-01', ubicacion=self.aula)
        self.url = reverse('conexiones:sugerencias')

    def clave(self, maquina):
        s, = de_maquina(sugerencias(), maquina)
        return s.clave

    def test_la_pagina_con_sus_filtros(self):
        r = self.abre(self.url)
        self.assertContains(r, 'pc-aula3-01')
        self.assertContains(r, 'Misma ubicación')
        self.assertContains(r, f'value="{self.clave(self.pc)}"')
        self.assertNotContains(self.abre(self.url + '?confianza=alta'), 'pc-aula3-01')
        self.assertContains(self.abre(self.url + '?criterio=ubicacion&q=AULA3'), 'pc-aula3-01')
        self.assertContains(self.abre(self.url + f'?maquina={self.pc.pk}'), 'Solo las de')
        # lo que no vale no rompe
        self.abre(self.url + '?confianza=x&criterio=y&maquina=%C2%B2&q=' + 'a' * 500)
        self.assertContains(self.abre(reverse('inicio')), 'Enlaces sugeridos por revisar')
        # la tarjeta de la ficha, en las dos máquinas, con sus botones
        for maquina, texto in ((self.pc, 'a <a href="' + self.sin_gestion.get_absolute_url()),
                               (self.sin_gestion, '<a href="' + self.pc.get_absolute_url())):
            r = self.abre(maquina.get_absolute_url())
            self.assertContains(r, 'Enlaces sugeridos <span class="badge bg-azure-lt ms-1">1</span>')
            self.assertContains(r, texto)
            self.assertContains(r, f'name="una" value="{self.clave(self.pc)}"', count=2)
        # sin ninguna, no sale
        self.assertNotContains(self.abre(self.gestionado.get_absolute_url()), 'Enlaces sugeridos <span class="badge')

    def test_crear(self):
        clave = self.clave(self.pc)
        r = self.client.post(reverse('conexiones:sugerencias_crear'), {'una': clave, 'next': self.url})
        self.assertRedirects(r, self.url, fetch_redirect_response=False)
        e = Enlace.objects.get(equipo_a=self.pc)
        self.assertEqual((e.equipo_b, e.puerto_b, e.origen), (self.sin_gestion, None, OrigenEnlace.SUGERENCIA))
        self.assertEqual(e.get_origen_display(), 'Sugerencia aceptada')
        alta = modelo_eventos(Enlace).objects.get(pgh_obj_id=e.pk, pgh_label='insert')
        self.assertEqual(alta.pgh_context.metadata['motivo'], 'Enlace sugerido aceptado (misma ubicación)')
        self.assertEqual(de_maquina(sugerencias(), self.pc), [])
        # otra vez: ya no sale
        r = self.client.post(reverse('conexiones:sugerencias_crear'), {'una': clave}, follow=True)
        self.assertContains(r, '1 ya no salía')
        self.assertEqual(Enlace.objects.filter(equipo_a=self.pc).count(), 1)

    def test_crear_las_marcadas_y_una_que_choca(self):
        pc2 = self.maquina('pc-planta-31', ubicacion=self.planta, macs=1)
        pc3 = self.maquina('pc-planta-32', ubicacion=self.planta)
        self.ve(self.gestionado, self.puertos['Gi1/0/2'], pc2.macs.get().direccion)
        self.puertos['Gi1/0/2'].descripcion = 'pc-planta-32'
        self.puertos['Gi1/0/2'].save()
        claves = [self.clave(self.pc), self.clave(pc2), self.clave(pc3)]
        r = self.client.post(reverse('conexiones:sugerencias_crear'), {'s': claves}, follow=True)
        self.assertContains(r, '2 enlaces creados.')
        self.assertContains(r, 'Ese puerto ya está en otro enlace')
        self.assertTrue(Enlace.objects.filter(equipo_a=pc2, puerto_b=self.puertos['Gi1/0/2']).exists())
        self.assertFalse(Enlace.objects.filter(equipo_a=pc3).exists())

    def test_dos_clics_a_la_vez(self):
        """Las dos peticiones de un doble clic: cada enlace se comprueba y se guarda con el candado de sus dos máquinas,
        así la segunda espera a la primera y ve su enlace (aquí, ya creado después de calcular las sugerencias); si aun
        así choca con la base, dice que ya está, sin un error de la aplicación. Un candado propio, no las filas de las
        máquinas (esperaría a quien las cambia, como una importación larga, o chocaría con él)."""
        from unittest import mock

        from . import vistas
        pc2 = self.maquina('pc-planta-31', ubicacion=self.planta, macs=1)
        self.ve(self.gestionado, self.puertos['Gi1/0/2'], pc2.macs.get().direccion)
        claves = [self.clave(self.pc), self.clave(pc2)]
        sin_puerto, con_puerto = vistas._las_que_siguen(claves)[0]
        # la otra petición ya los ha creado
        Enlace.objects.create(equipo_a=self.pc, equipo_b=self.sin_gestion, origen=OrigenEnlace.SUGERENCIA)
        Enlace.objects.create(equipo_a=pc2, equipo_b=self.gestionado, puerto_b=self.puertos['Gi1/0/2'],
                              origen=OrigenEnlace.SUGERENCIA)
        url = reverse('conexiones:sugerencias_crear')
        with mock.patch.object(vistas, '_las_que_siguen', return_value=([sin_puerto], 0)), \
                CaptureQueriesContext(connection) as consultas:
            r = self.client.post(url, {'una': claves[0]}, follow=True)
        a, b = sorted((self.pc.pk, self.sin_gestion.pk))
        self.assertIn(f"SELECT pg_advisory_xact_lock({vistas.CANDADO_ENLACE}::integer, hashtext('{a}-{b}'))",
                      [c['sql'] for c in consultas.captured_queries])
        self.assertFalse([c['sql'] for c in consultas.captured_queries
                          if ' FOR ' in c['sql'] and '"maquinas_maquina"' in c['sql']])
        self.assertContains(r, 'No se ha creado')
        self.assertEqual(Enlace.objects.filter(equipo_a=self.pc).count(), 1)
        # el del puerto, aunque la comprobación no lo viera: la restricción de la base lo para
        with mock.patch.object(vistas, '_las_que_siguen', return_value=([con_puerto], 0)), \
                mock.patch.object(Enlace, 'full_clean'):
            r = self.client.post(url, {'una': claves[1]}, follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'ya está (lo acaba de crear otra petición)')
        self.assertEqual(Enlace.objects.filter(equipo_a=pc2).count(), 1)

    def test_descartar_y_volver_a_sacarlas(self):
        clave = self.clave(self.pc)
        r = self.client.post(reverse('conexiones:sugerencias_descartar'), {'una': clave}, follow=True)
        self.assertContains(r, '1 sugerencia descartada')
        d = SugerenciaDescartada.objects.get()
        self.assertEqual((d.equipo, d.otro, d.puerto, d.criterio, d.por), (self.pc, self.sin_gestion, None,
                                                                         'ubicacion', 'Admin'))
        self.assertEqual(de_maquina(sugerencias(), self.pc), [])
        # por otro motivo, sí vuelve
        PuertoRed.objects.create(maquina=self.sin_gestion, puerto='5', descripcion='pc-aula3-01')
        self.assertEqual(self.de(self.pc), [('pc-aula3-01', 'sw-aula3', '5', ALTA, ('descripcion',))])
        self.client.post(reverse('conexiones:sugerencias_recuperar'))
        self.assertFalse(SugerenciaDescartada.objects.exists())

    def test_lo_que_llega_mal_y_sin_permiso(self):
        for datos in ({'una': 'x'}, {'s': ['1-2-3', '1-2\x00']}, {'una': '1-2-' + '9' * 40}):
            for nombre in ('sugerencias_crear', 'sugerencias_descartar'):
                self.assertEqual(self.client.post(reverse(f'conexiones:{nombre}'), datos).status_code, 400)
        r = self.client.post(reverse('conexiones:sugerencias_crear'), {'s': []}, follow=True)
        self.assertContains(r, 'No has marcado ninguna.')
        # a otro sitio no vuelve
        r = self.client.post(reverse('conexiones:sugerencias_descartar'),
                             {'una': '1-2-0', 'next': 'https://ejemplo.invalid/'})
        self.assertRedirects(r, self.url, fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('conexiones:sugerencias_crear')).status_code, 405)
        # solo lectura: ve la página sin botones y no puede crear
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(self.url)
        self.assertContains(r, 'pc-aula3-01')
        self.assertNotContains(r, 'Crear los marcados')
        for nombre in ('sugerencias_crear', 'sugerencias_descartar', 'sugerencias_recuperar'):
            self.assertEqual(self.client.post(reverse(f'conexiones:{nombre}'), {'una': self.clave(self.pc)})
                             .status_code, 403)
        self.assertFalse(Enlace.objects.filter(equipo_a=self.pc).exists())
        # uso diario: sí
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.assertContains(self.abre(self.url), 'Crear los marcados')
        self.client.post(reverse('conexiones:sugerencias_crear'), {'una': self.clave(self.pc)})
        self.assertTrue(Enlace.objects.filter(equipo_a=self.pc).exists())


class Consultas(Base):
    def test_no_crecen_con_las_maquinas(self):
        def cuantas(n):
            for i in range(n):
                pc = self.maquina(f'pc-c{self.n}-{i}', ubicacion=self.aula if i % 2 else self.planta, macs=1)
                if i % 3 == 0:
                    puerto = PuertoRed.objects.create(maquina=self.gestionado, puerto=f'Fa0/{self.n}',
                                                      descripcion=pc.nombre)
                    self.ve(self.gestionado, puerto, pc.macs.get().direccion)
            with CaptureQueriesContext(connection) as capturadas:
                lista = sugerencias()
            return len(capturadas.captured_queries), len(lista)
        pocas, n1 = cuantas(3)
        muchas, n2 = cuantas(9)
        self.assertGreater(n2, n1)
        self.assertEqual(pocas, muchas)
