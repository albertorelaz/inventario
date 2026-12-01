"""
Pruebas de la ficha del proveedor (nucleo/fichas.py): lo que le compramos o nos soporta, sin lo retirado, con el
total del coste anual de sus licencias en la moneda y con el separador de Ajustes; lo que hay que renovar con
él, como en Inicio (lo que se renueva solo no sale mientras no caduca; caducado, sí, en rojo); sus máquinas y
periféricos; que la tarjeta Contactos sigue; los permisos, y que las consultas no crecen con
las filas.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import RequestFactory
from django.utils import timezone

from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from licencias.models import Licencia
from maquinas.models import Maquina
from perifericos.models import Periferico
from personas.models import Contacto
from ubicaciones.tests_fichas import retirada

from . import fichas
from .ficha import url_de
from .models import Ajustes, Proveedor
from .pruebas import ConsultasFijas, PruebaWeb
from .tarjetas import TOPE

def tarjeta(respuesta, nombre):
    """Los datos de una tarjeta de la ficha (la de nucleo/inc/<nombre>.html), o None si no sale."""
    return next((t for t in respuesta.context['tarjetas'] if t['plantilla'] == f'nucleo/inc/{nombre}.html'), None)


def compras(respuesta):
    t = tarjeta(respuesta, 'proveedor_compras')
    return {} if t is None else {p['clave']: p for p in t['partes']}


class ConCompras(PruebaWeb):
    """Al proveedor de los datos de ejemplo («Soporte Ejemplo S.L.»): la WIKI y una aplicación retirada; cinco
    licencias (mensual, anual que se renueva sola y caduca pronto, anual caducada que también se renueva sola,
    perpetua y una retirada) y cuatro certificados (en vigor, renovación automática que caduca pronto, manual que caduca
    pronto y uno retirado)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d, hoy = cls.d, timezone.localdate()
        p = cls.p = d.proveedor
        Aplicacion.objects.filter(pk=d.wiki.pk).update(proveedor=p)
        Aplicacion.objects.create(nombre='Aplicación jubilada', estado='retirada', proveedor=p)
        cls.mensual = Licencia.objects.create(producto='Suite ofimática E3', proveedor=p, importe_anual=Decimal('10.50'),
                                              periodicidad='mensual', caducidad=hoy + timedelta(days=400))
        cls.sola = Licencia.objects.create(producto='Antivirus Acme', proveedor=p, importe_anual=Decimal('1000'),
                                           periodicidad='anual', se_renueva_sola=True,
                                           caducidad=hoy + timedelta(days=20))
        cls.caducada = Licencia.objects.create(producto='Copias Acme', proveedor=p, importe_anual=Decimal('50'),
                                               se_renueva_sola=True, caducidad=hoy - timedelta(days=5))
        cls.perpetua = Licencia.objects.create(producto='Diseño Acme', tipo='perpetua', proveedor=p,
                                               importe_anual=Decimal('300'))
        Licencia.objects.create(producto='Licencia retirada Acme', proveedor=p, importe_anual=Decimal('5000'),
                                retirada=True, caducidad=hoy - timedelta(days=1))
        cls.vigente = Certificado.objects.create(nombre_comun='portal.example.org', proveedor=p,
                                                 caducidad=hoy + timedelta(days=700))
        cls.automatico = Certificado.objects.create(nombre_comun='auto.example.org', proveedor=p, renovacion='automatica',
                                                    caducidad=hoy + timedelta(days=10))
        cls.manual = Certificado.objects.create(nombre_comun='correo.example.org', proveedor=p,
                                                caducidad=hoy + timedelta(days=15))
        Certificado.objects.create(nombre_comun='viejo.example.org', proveedor=p, retirado=True,
                                   caducidad=hoy - timedelta(days=30))


class LoQueLeCompramos(ConCompras):
    def test_lo_que_vende_sin_lo_retirado(self):
        d = self.d
        r = self.abre(self.p.get_absolute_url())
        partes = compras(r)
        self.assertEqual(list(partes), ['aplicaciones', 'licencias', 'certificados'])
        self.assertEqual([f['o'] for f in partes['aplicaciones']['filas']], [d.wiki])
        self.assertEqual({f['o'] for f in partes['licencias']['filas']},
                         {self.mensual, self.sola, self.caducada, self.perpetua})
        self.assertEqual({f['o'] for f in partes['certificados']['filas']}, {self.vigente, self.automatico, self.manual})
        for clave, modelo in (('aplicaciones', Aplicacion), ('licencias', Licencia), ('certificados', Certificado)):
            self.assertEqual(partes[clave]['url'], f'{url_de(modelo, "lista")}?proveedor={self.p.pk}')
            # la lista enlazada se abre filtrada por el proveedor
            self.assertEqual(set(self.abre(partes[clave]['url']).context['filter'].qs.values_list('proveedor',
                                                                                                    flat=True)),
                             {self.p.pk})
        self.assertNotContains(r, 'Aplicación jubilada')
        self.assertNotContains(r, 'Licencia retirada Acme')
        self.assertNotContains(r, 'viejo.example.org')

    def test_cada_licencia_con_su_coste_y_el_total_en_la_moneda_de_ajustes(self):
        # 10,50 al mes (126 al año) + 1.000 + 50: la perpetua (pago único) y la retirada no suman
        r = self.abre(self.p.get_absolute_url())
        licencias = compras(r)['licencias']
        self.assertEqual(licencias['total'], 'Coste anual en total: 1.176,00 €')
        mensual = next(f for f in licencias['filas'] if f['o'] == self.mensual)
        self.assertEqual(mensual['detalle'], '126,00 € al año')
        self.assertNotIn('detalle', next(f for f in licencias['filas'] if f['o'] == self.perpetua))
        self.assertContains(r, 'Coste anual en total: 1.176,00 €')
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(moneda='USD', separador_decimal='.')
        licencias = compras(self.abre(self.p.get_absolute_url()))['licencias']
        self.assertEqual(licencias['total'], 'Coste anual en total: 1,176.00 $')
        self.assertEqual(Licencia.objects.filter(proveedor=self.p, retirada=False).coste_anual_total(),
                         Decimal('1176.00'))

    def test_sin_importes_no_hay_total(self):
        Licencia.objects.filter(proveedor=self.p).update(importe_anual=None)
        self.assertEqual(compras(self.abre(self.p.get_absolute_url()))['licencias']['total'], '')

    def test_las_primeras_y_ver_las_demas(self):
        for i in range(TOPE):
            Certificado.objects.create(nombre_comun=f'web{i:02}.example.org', proveedor=self.p,
                                       caducidad=timezone.localdate() + timedelta(days=500 + i))
        r = self.abre(self.p.get_absolute_url())
        certificados = compras(r)['certificados']
        self.assertEqual((certificados['n'], len(certificados['filas']), certificados['mas']), (TOPE + 3, TOPE, 3))
        self.assertContains(r, f'Ver los {TOPE + 3}')
        self.assertEqual(self.abre(certificados['url']).context['filter'].qs.count(), TOPE + 3 + 1)   # y el retirado

    def test_un_proveedor_sin_nada_no_la_tiene(self):
        otro = Proveedor.objects.create(nombre='Acme Telecomunicaciones', tipo=['operador'])
        r = self.abre(otro.get_absolute_url())
        self.assertIsNone(tarjeta(r, 'proveedor_compras'))
        self.assertIsNone(tarjeta(r, 'proveedor_por_renovar'))

    def test_sus_maquinas_sin_las_retiradas(self):
        d = self.d
        Maquina.objects.filter(pk=d.esxi.pk).update(proveedor=self.p)
        vieja = Maquina.objects.create(nombre='esxi-viejo', categoria=d.categorias['Hipervisor'], proveedor=self.p)
        with retirada(vieja):
            maquinas = compras(self.abre(self.p.get_absolute_url()))['maquinas']
        self.assertEqual([f['o'] for f in maquinas['filas']], [d.esxi])
        self.assertEqual(maquinas['filas'][0]['detalle'], 'Hipervisor')
        self.assertEqual(maquinas['url'], f'{url_de(Maquina, "lista")}?proveedor={self.p.pk}')
        # la lista enlazada, sin las retiradas por defecto, tiene las mismas
        self.assertEqual(list(self.abre(maquinas['url']).context['filter'].qs), [d.esxi])

    def test_sus_perifericos_sin_los_retirados(self):
        d = self.d
        Periferico.objects.filter(pk=d.monitor.pk).update(proveedor=self.p)
        Periferico.objects.create(tipo=d.monitor.tipo, num_serie='MON-RET-7', estado='retirado', proveedor=self.p)
        perifericos = compras(self.abre(self.p.get_absolute_url()))['perifericos']
        self.assertEqual([f['o'] for f in perifericos['filas']], [d.monitor])
        self.assertEqual(perifericos['url'], f'{url_de(Periferico, "lista")}?proveedor={self.p.pk}')

    def test_sin_permiso_de_ver_maquinas_no_salen(self):
        Maquina.objects.filter(pk=self.d.esxi.pk).update(proveedor=self.p)
        peticion = RequestFactory().get('/')
        peticion.user = self.admin
        self.assertEqual(fichas._suyos('maquinas', Maquina, self.p, peticion)['n'], 1)
        peticion.user = get_user_model().objects.create_user('sin-permisos-prov')
        self.assertIsNone(fichas._suyos('maquinas', Maquina, self.p, peticion))


class PorRenovar(ConCompras):
    def test_como_en_inicio_lo_que_se_renueva_solo_no_sale_y_caducado_si(self):
        r = self.abre(self.p.get_absolute_url())
        t = tarjeta(r, 'proveedor_por_renovar')
        # por fecha: la licencia caducada (aunque se renueva sola) y el certificado manual que caduca pronto; ni la
        # licencia ni el certificado que se renuevan solos y aún no han caducado, ni lo retirado
        self.assertEqual([f['o'] for f in t['filas']], [self.caducada, self.manual])
        self.assertEqual((t['n'], t['mas']), (2, 0))
        self.assertTrue(t['filas'][0]['rojo'])
        self.assertFalse(t['filas'][1]['rojo'])
        self.assertEqual(t['filas'][0]['tipo'], 'Licencia')
        self.assertContains(r, 'small text-nowrap text-danger">caduca ')
        self.assertContains(r, 'Caducada')
        html = r.content.decode()
        por_renovar = html[html.index('Por renovar con este proveedor'):]
        self.assertNotIn('Antivirus Acme', por_renovar)
        self.assertNotIn('auto.example.org', por_renovar)

    def test_enlaza_a_las_listas_por_renovar_donde_salen_con_su_marca(self):
        t = tarjeta(self.abre(self.p.get_absolute_url()), 'proveedor_por_renovar')
        urls = [e['url'] for e in t['enlaces']]
        self.assertEqual(urls, [f'{url_de(Licencia, "lista")}?proveedor={self.p.pk}&situacion=renovar',
                                f'{url_de(Certificado, "lista")}?proveedor={self.p.pk}&situacion=renovar'])
        licencias = self.abre(urls[0])
        self.assertEqual(set(licencias.context['filter'].qs), {self.sola, self.caducada})
        self.assertContains(licencias, '· se renueva sola')
        self.assertEqual(set(self.abre(urls[1]).context['filter'].qs), {self.automatico, self.manual})

    def test_los_primeros_por_fecha(self):
        hoy = timezone.localdate()
        for i in range(TOPE):
            Certificado.objects.create(nombre_comun=f'pronto{i:02}.example.org', proveedor=self.p,
                                       caducidad=hoy + timedelta(days=30 + i))
        t = tarjeta(self.abre(self.p.get_absolute_url()), 'proveedor_por_renovar')
        self.assertEqual((t['n'], len(t['filas']), t['mas']), (TOPE + 2, TOPE, 2))
        fechas = [f['o'].caducidad for f in t['filas']]
        self.assertEqual(fechas, sorted(fechas))
        self.assertEqual(t['filas'][0]['o'], self.caducada)


class Contactos(ConCompras):
    def test_la_tarjeta_contactos_sigue_y_va_antes(self):
        externa = Contacto.objects.create(nombre='Técnica Externa', login='tecnica.externa', tipo='externa',
                                          empresa=self.p)
        r = self.abre(self.p.get_absolute_url())
        self.assertEqual(list(r.context['contactos']), [externa])
        html = r.content.decode()
        self.assertIn('tecnica.externa · Técnica Externa', html)
        self.assertLess(html.index('<h3 class="card-title">Contactos</h3>'),
                        html.index('<h3 class="card-title">Lo que le compramos o nos soporta</h3>'))


class Permisos(ConCompras):
    def entra_con(self, *permisos):
        usuario = get_user_model().objects.create_user(f'con.{"-".join(permisos)}', '', None)
        usuario.user_permissions.set(Permission.objects.filter(codename__in=permisos))
        self.client.force_login(usuario)

    def test_solo_lectura_lo_ve_todo(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(self.p.get_absolute_url())
        self.assertEqual(list(compras(r)), ['aplicaciones', 'licencias', 'certificados'])
        self.assertEqual(tarjeta(r, 'proveedor_por_renovar')['n'], 2)

    def test_cada_parte_con_su_permiso(self):
        self.entra_con('view_proveedor', 'view_certificado')
        r = self.abre(self.p.get_absolute_url())
        self.assertEqual(list(compras(r)), ['certificados'])
        t = tarjeta(r, 'proveedor_por_renovar')
        self.assertEqual([f['o'] for f in t['filas']], [self.manual])
        self.assertEqual(len(t['enlaces']), 1)
        self.assertNotContains(r, 'Coste anual')
        self.entra_con('view_proveedor')
        r = self.abre(self.p.get_absolute_url())
        self.assertIsNone(tarjeta(r, 'proveedor_compras'))
        self.assertIsNone(tarjeta(r, 'proveedor_por_renovar'))


class Rendimiento(ConsultasFijas):
    """La ficha del proveedor hace las mismas consultas con más aplicaciones, licencias, certificados y contactos."""

    def test_no_crecen(self):
        d, hoy = self.d, timezone.localdate()
        p = d.proveedor

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                Aplicacion.objects.create(nombre=f'APP-{i}', criticidad='media', proveedor=p, responsable=d.lucia)
                for dias, sola in ((-3, False), (20, True), (40, False), (400, False)):
                    Licencia.objects.create(producto=f'Suite ofimática E3 {i} {dias}', proveedor=p, fabricante=d.dell,
                                            importe_anual=Decimal('12.30'), periodicidad='mensual',
                                            se_renueva_sola=sola, caducidad=hoy + timedelta(days=dias),
                                            responsable=d.lucia, departamento=d.grupo)
                    Certificado.objects.create(nombre_comun=f'c{i}-{dias}.example.org', proveedor=p,
                                               caducidad=hoy + timedelta(days=dias), responsable=d.lucia,
                                               renovacion='automatica' if sola else 'manual')
                Contacto.objects.create(nombre=f'Externa {i}', login=f'externa.{i}', tipo='externa', empresa=p)
                Maquina.objects.create(nombre=f'srv-prov-{i}', categoria=d.categorias['Servidor'], proveedor=p)
                Periferico.objects.create(tipo=d.monitor.tipo, modelo=d.modelo_monitor, num_serie=f'PROV-{i}',
                                          proveedor=p)
        self.no_crecen([p.get_absolute_url()], crea)
