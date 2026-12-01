"""
Pruebas de los diagramas de virtualización: la tarjeta de la ficha de un clúster (sus hosts y, bajo cada uno, sus
virtuales, del color de su estado y con enlace a su ficha) y la página Virtualización (todos los clústeres, los
hosts sin clúster y las virtuales sin host ni clúster), con sus permisos y sin consultas de más.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from nucleo.pruebas import PruebaWeb

from . import virtualizacion
from .models import Cluster, Maquina


class Virtualizacion(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        servidor, hipervisor = d.categorias['Servidor'], d.categorias['Hipervisor']
        cls.proxmox = Cluster.objects.create(nombre='Proxmox Pruebas', plataforma='proxmox')
        cls.esxi2 = Maquina.objects.create(nombre='esxi02', tipo='fisica', categoria=hipervisor, cluster=d.cluster,
                                           memoria_mb=128 * 1024)
        cls.apagada = Maquina.objects.create(nombre='srv-apagada', tipo='virtual', categoria=servidor,
                                             cluster=d.cluster, host=cls.esxi2, estado='apagada', cpu=Decimal('2.5'),
                                             memoria_mb=2048)
        # dice otro clúster, o ninguno, pero está alojada en un host de este: sale bajo su host, con el clúster de su
        # host (Maquina.save() lo copia), sin aviso
        cls.despistada = Maquina.objects.create(nombre='srv-despistada', tipo='virtual', cluster=cls.proxmox,
                                                host=cls.esxi2)
        cls.sin_cluster = Maquina.objects.create(nombre='srv-sin-cluster', tipo='virtual', host=cls.esxi2)
        cls.sin_host = Maquina.objects.create(nombre='srv-sin-host', tipo='virtual', cluster=d.cluster)
        cls.suelto = Maquina.objects.create(nombre='hv-suelto', tipo='fisica', categoria=hipervisor)
        cls.del_suelto = Maquina.objects.create(nombre='vm-del-suelto', tipo='virtual', host=cls.suelto)
        cls.perdida = Maquina.objects.create(nombre='vm-perdida', tipo='virtual', estado='averiada')

    def url_ficha(self, cluster):
        return cluster.get_absolute_url()

    def test_ficha_del_cluster(self):
        d = self.d
        r = self.abre(self.url_ficha(d.cluster))
        dg = r.context['virtualizacion']
        hosts = {h['m'].nombre: [(v['m'].nombre, bool(v['aviso'])) for v in h['vms']] for h in dg['hosts']}
        self.assertEqual(hosts, {
            'esxi01': [('srv-web', False)],
            'esxi02': [('srv-apagada', False), ('srv-despistada', False), ('srv-sin-cluster', False)],
        })
        self.assertEqual({self.despistada.cluster, self.sin_cluster.cluster}, {d.cluster})
        self.assertEqual([v['m'] for v in dg['sin_host']], [self.sin_host])
        self.assertEqual((dg['n_hosts'], dg['n_vms'], dg['n_avisos'], dg['fuera']), (2, 5, 0, []))
        html = r.content.decode()
        # cada máquina enlaza a su ficha, con el color de su estado y el estado escrito si no está activa
        for m in (d.esxi, self.esxi2, d.vm, self.apagada, self.despistada, self.sin_cluster, self.sin_host):
            self.assertIn(f'href="{m.get_absolute_url()}"', html)
        self.assertInHTML('<span class="inv-nodo-estado">Apagada</span>', html)
        self.assertIn('style="--c: var(--tblr-secondary)"', html)
        self.assertNotIn('Su ficha', html)
        # accesible: la caja se puede recorrer con el teclado y dice qué es
        self.assertIn('role="region" tabindex="0" aria-label="Diagrama. Clúster VMware Pruebas: 2 hosts y 5 máquinas '
                      'virtuales"', html)
        self.assertIn('<span class="visually-hidden">(activa)</span>', html)
        # el clúster de la ficha no se enlaza a sí mismo
        self.assertIn('<span aria-current="page" class="inv-nodo inv-nodo-raiz"', html)
        self.assertEqual([l['clave'] for l in r.context['leyenda']], ['activa', 'apagada'])

    def test_recursos_de_cada_host(self):
        dg = virtualizacion.de_cluster(self.d.cluster)
        recursos = {h['m'].nombre: h['recursos'] for h in dg['hosts']}
        # esxi01 aloja srv-web (4 vCPU, 8 GB) y su RAM es 256 GB; esxi02, 2,5 vCPU y 2 GB de 128
        self.assertEqual(recursos, {'esxi01': '1 virtual · 4 vCPU · 8 de 256 GB',
                                    'esxi02': '3 virtuales · 2,5 vCPU · 2 de 128 GB'})
        self.assertEqual((virtualizacion._numero(Decimal('4.00')), virtualizacion._numero(1.5)), ('4', '1,5'))

    def test_virtual_del_cluster_en_un_host_de_fuera(self):
        """Lo que hubiera de antes (Maquina.save() ya no lo deja): una virtual de este clúster en un host de otro."""
        Maquina.objects.filter(pk=self.despistada.pk).update(host=self.d.esxi, cluster=self.proxmox)
        r = self.abre(self.url_ficha(self.proxmox))
        dg = r.context['virtualizacion']
        self.assertEqual((dg['hosts'], [v['m'] for v in dg['fuera']], dg['sin_host']), ([], [self.despistada], []))
        self.assertContains(r, 'En hosts de fuera')
        self.assertContains(r, '<span class="inv-nodo-detalle">en esxi01</span>', html=True)

    def test_cluster_vacio(self):
        vacio = Cluster.objects.create(nombre='Nube vacía', plataforma='azure')
        r = self.abre(self.url_ficha(vacio))
        self.assertEqual(r.context['virtualizacion']['n_vms'], 0)
        self.assertContains(r, 'inv-raiz inv-raiz-sola')
        self.assertContains(r, 'Todavía no tiene hosts ni máquinas virtuales')
        self.assertNotContains(r, 'inv-ramas')

    def test_muchos_hosts_en_rejilla(self):
        self.assertFalse(virtualizacion.de_cluster(self.d.cluster)['rejilla'])     # 2 hosts y «sin host»
        for n in range(3):
            Maquina.objects.create(nombre=f'esxi1{n}', tipo='fisica', cluster=self.d.cluster)
        self.assertTrue(virtualizacion.de_cluster(self.d.cluster)['rejilla'])
        self.assertContains(self.abre(self.url_ficha(self.d.cluster)), 'inv-ramas inv-ramas-rejilla')

    def test_pagina_virtualizacion(self):
        # lo que hubiera de antes (Maquina.save() ya no lo deja): una virtual con otro clúster que su host
        Maquina.objects.filter(pk=self.despistada.pk).update(cluster=self.proxmox)
        url = reverse('maquinas:virtualizacion')
        r = self.abre(url)
        c = r.context
        self.assertEqual([dg['cluster'] for dg in c['diagramas']], [self.proxmox, self.d.cluster])
        self.assertEqual([h['m'] for h in c['sin_cluster']['hosts']], [self.suelto])
        self.assertEqual([v['m'] for v in c['sin_cluster']['hosts'][0]['vms']], [self.del_suelto])
        self.assertEqual(c['perdidas'], [self.perdida])
        self.assertEqual((c['n_clusteres'], c['n_hosts'], c['n_virtuales'], c['n_sin_host'], c['n_sin_cluster']),
                         (2, 2, 7, 2, 2))
        self.assertFalse(c['hay_avisos'])
        # la leyenda cuenta cada máquina una vez: srv-despistada sale bajo esxi02 y en «En hosts de fuera» de Proxmox
        self.assertEqual([v['m'] for v in c['diagramas'][0]['fuera']], [self.despistada])
        dibujadas = {m.pk for dg in [*c['diagramas'], c['sin_cluster']] for m in dg['maquinas']} | {self.perdida.pk}
        self.assertEqual(len(dibujadas), 10)        # 3 hosts y las 7 virtuales
        self.assertEqual({l['clave']: l['n'] for l in c['leyenda']}, {'activa': 8, 'apagada': 1, 'averiada': 1})
        for m in (self.del_suelto, self.perdida, self.suelto, self.d.vm):
            self.assertContains(r, f'href="{m.get_absolute_url()}"')
        self.assertContains(r, 'Virtuales sin host ni clúster')
        self.assertContains(r, 'Hosts sin clúster')
        # en el menú, en «Todo el inventario», y marcada
        self.assertEqual(c['menu_url_activa'], url)
        todo = next(s for s in c['menu'] if s['titulo'] == 'Todo el inventario')
        self.assertIn('Virtualización', [e['texto'] for e in todo['entradas']])

    def test_clusteres_retirados_al_final(self):
        Cluster.objects.filter(pk=self.proxmox.pk).update(estado='retirado')
        nombres = [dg['cluster'].nombre for dg in virtualizacion.todo()['diagramas']]
        self.assertEqual(nombres, ['VMware Pruebas', 'Proxmox Pruebas'])

    def test_sin_consultas_de_mas(self):
        """Las consultas de la página no crecen con las máquinas (nada de una consulta por host o por virtual)."""
        url = reverse('maquinas:virtualizacion')
        self.abre(url)
        with CaptureQueriesContext(connection) as antes:
            self.abre(url)
        otro = Cluster.objects.create(nombre='Otro más', plataforma='kvm')
        for n in range(4):
            host = Maquina.objects.create(nombre=f'kvm{n}', tipo='fisica', cluster=otro,
                                          categoria=self.d.categorias['Hipervisor'])
            for v in range(5):
                Maquina.objects.create(nombre=f'kvm{n}-vm{v}', tipo='virtual', cluster=otro, host=host,
                                       categoria=self.d.categorias['Servidor'])
        with CaptureQueriesContext(connection) as despues:
            self.abre(url)
        self.assertEqual(len(despues), len(antes))
        with CaptureQueriesContext(connection) as ficha:
            virtualizacion.de_cluster(otro)
        self.assertLessEqual(len(ficha), 2)

    def test_permisos(self):
        url = reverse('maquinas:virtualizacion')
        # solo con permiso para ver clústeres: la ficha se abre, pero sin el diagrama de las máquinas
        usuario = get_user_model().objects.create_user('solo.clusteres', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_cluster'))
        self.client.force_login(usuario)
        r = self.abre(self.url_ficha(self.d.cluster))
        self.assertNotIn('virtualizacion', r.context)
        self.assertNotContains(r, 'Hosts y máquinas virtuales')
        self.abre(url, 403)
        self.assertNotIn('Virtualización', [e['texto'] for s in r.context['menu'] for e in s['entradas']])
        # «Solo lectura» lo ve todo
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertContains(self.abre(url), 'srv-despistada')
        self.assertIn('virtualizacion', self.abre(self.url_ficha(self.d.cluster)).context)

    def test_sin_permiso_para_ver_clusteres(self):
        """Sin ver clústeres, la página global los nombra sin enlace, pero ninguno es «la página actual»."""
        usuario = get_user_model().objects.create_user('solo.maquinas', '', None)
        usuario.user_permissions.add(Permission.objects.get(codename='view_maquina'))
        self.client.force_login(usuario)
        r = self.abre(reverse('maquinas:virtualizacion'))
        self.assertNotContains(r, 'aria-current="page" class="inv-nodo')
        self.assertContains(r, '<span class="inv-nodo inv-nodo-raiz"', count=2)
        for cluster in (self.proxmox, self.d.cluster):
            self.assertNotContains(r, f'href="{cluster.get_absolute_url()}"')
        # con permiso, enlazan a su ficha; y en la ficha, el suyo es la página actual (test_ficha_del_cluster)
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(reverse('maquinas:virtualizacion'))
        self.assertContains(r, f'<a href="{self.proxmox.get_absolute_url()}" class="inv-nodo inv-nodo-raiz"')
        self.assertNotContains(r, 'aria-current="page" class="inv-nodo')

    def test_nombres_escapados(self):
        Maquina.objects.create(nombre='<script>alert(1)</script>', tipo='virtual', host=self.esxi2)
        r = self.abre(self.url_ficha(self.d.cluster))
        self.assertNotContains(r, '<script>alert(1)</script>')
        self.assertContains(r, '&lt;script&gt;alert(1)&lt;/script&gt;')
