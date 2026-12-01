"""
Pruebas de las tarjetas que una app pone en la ficha de un modelo de otra (nucleo/tarjetas.py): salen
en la ficha de su modelo y solo en ella (también en las fichas con plantilla propia), no salen si sus datos son None,
van por su orden, la pestaña Historial no las calcula, un fichas.py sin TARJETAS no falla, y las ayudas sin_retirados
y campo_hacia.
"""
from types import SimpleNamespace
from unittest import mock

from django.db.models import Q
from django.template import Template
from django.test import SimpleTestCase, TestCase

from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from licencias.models import Licencia
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import Datos, PruebaWeb
from perifericos.models import Periferico
from personas.models import Contacto, GrupoContactos
from ubicaciones.models import Sede, Ubicacion

from . import tarjetas
from .tarjetas import TOPE, Tarjeta, campo_hacia, parte, sin_retirados, ver_las


def plantilla(texto):
    """Una plantilla ya compilada: el include de nucleo/inc/tarjetas.html la pinta igual que una por su nombre."""
    return Template(f'<div class="card">{texto}</div>')


def con(*lista):
    """Las tarjetas de todas las apps cambiadas por estas mientras dura la prueba."""
    return mock.patch('nucleo.tarjetas.todas', return_value=tuple(lista))


class EnLaFicha(PruebaWeb):
    def test_sale_en_la_ficha_de_su_modelo_y_no_en_las_demas(self):
        d = self.d
        t = Tarjeta('ubicaciones.Sede', plantilla('TARJETA-SEDE {{ t.dice }} de {{ object }}'),
                    lambda obj, peticion: {'dice': f'hola {peticion.user.username}'})
        with con(t):
            self.assertContains(self.abre(d.sede.get_absolute_url()), 'TARJETA-SEDE hola admin de Sede central')
            self.assertNotContains(self.abre(d.cpd.get_absolute_url()), 'TARJETA-SEDE')
            self.assertNotContains(self.abre(d.pc.get_absolute_url()), 'TARJETA-SEDE')

    def test_va_entre_el_bloque_derecha_y_relacionado(self):
        t = Tarjeta('ubicaciones.Sede', plantilla('TARJETA-SEDE'), lambda obj, peticion: {})
        with con(t):
            html = self.abre(self.d.sede.get_absolute_url()).content.decode()
        self.assertLess(html.index('TARJETA-SEDE'), html.index('<h3 class="card-title">Relacionado</h3>'))

    def test_tambien_en_las_fichas_con_plantilla_propia(self):
        # la de la máquina, la de la persona, la de la aplicación (con block.super) y la del proveedor no tapan el bloque
        # contenido: la tarjeta sale sin tocarlas
        d = self.d
        for obj in (d.pc, d.lucia, d.wiki, d.proveedor, d.licencia_pronto, d.certificado):
            etiqueta = obj._meta.label
            with self.subTest(etiqueta), con(Tarjeta(etiqueta, plantilla('TARJETA-DE-FUERA'), lambda o, p: {})):
                self.assertContains(self.abre(obj.get_absolute_url()), 'TARJETA-DE-FUERA')

    def test_con_datos_none_no_sale(self):
        t = Tarjeta('ubicaciones.Sede', plantilla('TARJETA-SEDE'), lambda obj, peticion: None)
        with con(t):
            r = self.abre(self.d.sede.get_absolute_url())
        self.assertNotContains(r, 'TARJETA-SEDE')
        self.assertEqual(r.context['tarjetas'], [])

    def test_salen_en_el_orden_de_todas(self):
        primera = Tarjeta('ubicaciones.Sede', plantilla('TARJETA-PRIMERA'), lambda o, p: {}, orden=10)
        segunda = Tarjeta('ubicaciones.Sede', plantilla('TARJETA-SEGUNDA'), lambda o, p: {}, orden=20)
        with con(primera, segunda):
            html = self.abre(self.d.sede.get_absolute_url()).content.decode()
        self.assertLess(html.index('TARJETA-PRIMERA'), html.index('TARJETA-SEGUNDA'))

    def test_la_pestana_historial_no_las_calcula(self):
        datos = mock.Mock(return_value={})
        with con(Tarjeta('ubicaciones.Sede', plantilla('TARJETA-SEDE'), datos)):
            r = self.abre(url_de(Sede, 'historial', self.d.sede.pk))
            self.assertNotContains(r, 'TARJETA-SEDE')
            datos.assert_not_called()
            self.abre(self.d.sede.get_absolute_url())
        datos.assert_called_once()
        self.assertEqual(datos.call_args.args[0], self.d.sede)

    def test_una_que_falla_no_se_tapa(self):
        def falla(obj, peticion):
            raise ZeroDivisionError('a propósito')
        with con(Tarjeta('ubicaciones.Sede', plantilla('x'), falla)), self.assertRaises(ZeroDivisionError), \
                self.assertLogs('django.request', 'ERROR'):
            self.client.get(self.d.sede.get_absolute_url())

    def test_el_nombre_del_modelo_sin_mayusculas(self):
        with con(Tarjeta('UBICACIONES.sede', plantilla('TARJETA-SEDE'), lambda o, p: {})):
            self.assertContains(self.abre(self.d.sede.get_absolute_url()), 'TARJETA-SEDE')


class Descubrimiento(SimpleTestCase):
    def tearDown(self):
        tarjetas.todas.cache_clear()            # la siguiente prueba vuelve a buscar las de verdad

    def test_por_su_orden_y_si_empatan_por_el_de_las_apps(self):
        def datos(obj, peticion):
            return {}
        de_maquinas = Tarjeta('x.Y', 'maquinas', datos)
        de_ubicaciones = Tarjeta('x.Y', 'ubicaciones', datos)
        primera = Tarjeta('x.Y', 'primera', datos, orden=5)
        ultima = Tarjeta('x.Y', 'ultima', datos, orden=90)
        modulos = {'maquinas': SimpleNamespace(TARJETAS=[ultima, de_maquinas]),
                   'ubicaciones': SimpleNamespace(TARJETAS=[de_ubicaciones]),
                   'red': SimpleNamespace(TARJETAS=[primera])}
        tarjetas.todas.cache_clear()
        with mock.patch('nucleo.tarjetas._modulo', lambda app, nombre: modulos.get(app.label)):
            # ubicaciones va antes que maquinas en INSTALLED_APPS
            self.assertEqual(tarjetas.todas(), (primera, de_ubicaciones, de_maquinas, ultima))

    def test_un_fichas_sin_tarjetas_no_falla(self):
        tarjetas.todas.cache_clear()
        with mock.patch('nucleo.tarjetas._modulo', lambda app, nombre: SimpleNamespace() if app.label == 'red'
                        else None):
            self.assertEqual(tarjetas.todas(), ())
        # y las de verdad: escaner/fichas.py y red/fichas.py no tienen TARJETAS
        tarjetas.todas.cache_clear()
        todas = tarjetas.todas()
        self.assertTrue(todas and all(isinstance(t, Tarjeta) for t in todas))
        self.assertIn('ubicaciones.sede', {t.modelo.lower() for t in todas})

    def test_una_vez_por_proceso(self):
        tarjetas.todas.cache_clear()
        with mock.patch('nucleo.tarjetas._modulo', return_value=None) as modulo:
            tarjetas.todas()
            veces = modulo.call_count
            tarjetas.todas()
        self.assertEqual(modulo.call_count, veces)


class SinRetirados(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.d = Datos()

    def test_con_retirados(self):
        d = self.d
        se_fue = Contacto.objects.create(nombre='Persona Que Se Fue', login='se.fue', activo=False)
        quedan = sin_retirados(Contacto.objects.all())
        self.assertIn(d.lucia, quedan)
        self.assertNotIn(se_fue, quedan)
        # la de una sede retirada tampoco (Ubicacion.RETIRADOS mira también su sede)
        cerrada = Sede.objects.create(nombre='Sede cerrada', estado='retirada')
        dentro = Ubicacion.objects.create(sede=cerrada, nombre='Almacén')
        self.assertNotIn(dentro, sin_retirados(Ubicacion.objects.all()))
        self.assertIn(d.cpd, sin_retirados(Ubicacion.objects.all()))

    def test_con_su_casilla_de_baja(self):
        retirada = Licencia.objects.create(producto='Suite ofimática E3', retirada=True)
        quedan = sin_retirados(Licencia.objects.all())
        self.assertNotIn(retirada, quedan)
        self.assertIn(self.d.licencia_pronto, quedan)

    def test_con_retirados_de_su_modelo_o_con_el_apano(self):
        d = self.d
        # el periférico, por su Periferico.RETIRADOS; la máquina, por Maquina.RETIRADOS
        retirado = Periferico.objects.create(tipo=d.monitor.tipo, num_serie='RET-0001', estado='retirado')
        self.assertNotIn(retirado, sin_retirados(Periferico.objects.all()))
        self.assertIn(d.camara, sin_retirados(Periferico.objects.all()))
        Maquina.objects.filter(pk=d.pc.pk).update(estado='retirada')
        self.assertNotIn(d.pc, sin_retirados(Maquina.objects.all()))
        self.assertIn(d.vm, sin_retirados(Maquina.objects.all()))
        # la aplicación no tiene RETIRADOS: el apaño de APANOS_RETIRADOS
        vieja = Aplicacion.objects.create(nombre='Aplicación jubilada', estado='retirada')
        self.assertNotIn(vieja, sin_retirados(Aplicacion.objects.all()))
        self.assertIn(d.wiki, sin_retirados(Aplicacion.objects.all()))

    def test_lee_retirados_en_cada_llamada(self):
        Maquina.objects.filter(pk=self.d.pc.pk).update(estado='averiada')
        self.assertIn(self.d.pc, sin_retirados(Maquina.objects.all()))
        with mock.patch.object(Maquina, 'RETIRADOS', Q(estado='averiada')):
            self.assertNotIn(self.d.pc, sin_retirados(Maquina.objects.all()))
            self.assertIn(self.d.vm, sin_retirados(Maquina.objects.all()))


class CampoHacia(SimpleTestCase):
    def test_el_primero_que_apunta_al_destino(self):
        self.assertEqual(campo_hacia(Maquina, Sede, ('sede',)), 'sede')
        self.assertEqual(campo_hacia(Maquina, 'ubicaciones.Sede', 'sede'), 'sede')
        self.assertEqual(campo_hacia(Periferico, Contacto, ('usuario', 'responsable')), 'responsable')

    def test_none_si_no_hay(self):
        self.assertIsNone(campo_hacia(Maquina, Contacto, ('campo_que_no_existe',)))
        # existe, pero apunta a otra tabla
        self.assertIsNone(campo_hacia(Maquina, GrupoContactos, ('sede',)))
        # un varios a varios no vale
        self.assertIsNone(campo_hacia(Contacto, GrupoContactos, ('grupos',)))


class Parte(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.d = Datos()

    def test_cuantas_las_primeras_y_ver_las_demas(self):
        for i in range(TOPE):
            Licencia.objects.create(producto=f'Suite ofimática E3 {i:02}')
        qs = Licencia.objects.order_by('producto')
        p = parte('licencias', qs, '/licencias/?x=1', lambda licencia: {'detalle': licencia.producto.upper()})
        self.assertEqual((p['clave'], p['titulo'], p['icono'], p['n'], p['mas']),
                         ('licencias', 'Licencias', Licencia.ICONO, TOPE + 3, 3))
        self.assertEqual([f['o'] for f in p['filas']], list(qs[:TOPE]))
        self.assertEqual(p['filas'][0]['detalle'], p['filas'][0]['o'].producto.upper())
        self.assertEqual((p['url'], p['ver']), ('/licencias/?x=1', f'Ver las {TOPE + 3}'))

    def test_sin_ninguna_una_consulta(self):
        with self.assertNumQueries(1):
            p = parte('licencias', Licencia.objects.none() | Licencia.objects.filter(producto='Ninguna'), titulo='Otras')
        self.assertEqual((p['n'], p['filas'], p['mas'], p['url'], p['titulo']), (0, [], 0, None, 'Otras'))

    def test_ver_las_y_ver_los(self):
        self.assertEqual(ver_las(Licencia, 12), 'Ver las 12')
        self.assertEqual(ver_las(Contacto, 2), 'Ver las 2')
        self.assertEqual(ver_las(Certificado, 3), 'Ver los 3')
        self.assertEqual(ver_las(Periferico, 4), 'Ver los 4')
        self.assertEqual(ver_las(GrupoContactos, 5), 'Ver los 5')
