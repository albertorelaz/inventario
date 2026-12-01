"""
Pruebas de la página de usuario: la ficha de la persona (personas/fichas.py, pagina_de_usuario; ContactoFicha y
contacto_ficha.html). Cada tarjeta de «Lo que tiene» (máquinas, periféricos, préstamos con Vencido y Devolver, líneas
móviles y licencias vigentes con Liberar), «De lo que es responsable» y «Lo que tuvo»; la fila «Móvil» y la pestaña
«Préstamos» que pone prestamos (nucleo.ficha) siguen; los botones según la cuenta; «Se va» arriba y una sola vez; y
que las consultas no crecen con las filas.
"""
from datetime import timedelta
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from licencias.models import AsignacionLicencia, Licencia
from maquinas.models import Maquina
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from nucleo.tarjetas import TOPE
from perifericos.models import Periferico
from prestamos.lineas import con_digito_de_control
from prestamos.models import LineaMovil, Prestamo
from ubicaciones.models import Sede

from .models import Contacto


def dias(n):
    return timezone.localdate() + timedelta(days=n)


def numero(n):
    """Un número de los reservados para la ficción: +44 7700 900000 a 900999."""
    return f'+447700900{n:03}'


def iccid(n):
    """Un ICCID inventado de 19 cifras, con su dígito de control."""
    return con_digito_de_control(f'8944{n:014}')


def tarjetas(respuesta):
    return {t['clave']: t for t in respuesta.context['lo_que_tiene']}


class ConPablo(PruebaWeb):
    """Pablo tiene una máquina, un periférico, un préstamo vencido, una línea, una licencia vigente y otra terminada;
    es responsable técnico de una aplicación y funcional de otra, de un certificado y de una sede."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.pablo = p = Contacto.objects.create(nombre='Pablo Ejemplo', login='pablo.ejemplo', telefono='+44 7700 900100',
                                                correo='pablo.ejemplo@example.org', cargo='Técnico')
        cls.portatil = Maquina.objects.create(nombre='PORTATIL-PABLO', categoria=d.categorias['Portátil'],
                                              responsable=p)
        cls.retirada = Maquina.objects.create(nombre='PC-VIEJO-PABLO', categoria=d.categorias['Sobremesa'],
                                              responsable=p, estado='retirada')
        cls.monitor = Periferico.objects.create(tipo=d.monitor.tipo, num_inventario='MON-7001', responsable=p)
        cls.prestamo = Prestamo.objects.create(periferico=d.camara, persona=p, desde=dias(-30),
                                               devolucion_prevista=dias(-3))
        cls.devuelto = Prestamo.objects.create(maquina=d.pc, persona=p, desde=dias(-90), devuelto_el=dias(-60))
        cls.linea = LineaMovil.objects.create(numero=numero(101), iccid=iccid(101), persona=p, dispositivo=cls.portatil)
        cls.licencia = Licencia.objects.create(producto='Suite ofimática E3', puestos=5)
        cls.vigente = AsignacionLicencia.objects.create(licencia=cls.licencia, contacto=p, desde=dias(-10))
        cls.terminada = AsignacionLicencia.objects.create(licencia=d.licencia_perpetua, contacto=p, desde=dias(-100),
                                                          hasta=dias(-50))
        cls.tecnica = Aplicacion.objects.create(nombre='NOMINAS', responsable=p)
        cls.funcional = Aplicacion.objects.create(nombre='AGENDA', responsable_funcional=p)
        Certificado.objects.filter(pk=d.certificado.pk).update(responsable=p)
        cls.sede = Sede.objects.create(nombre='Sede norte', responsable=p)

    def usuario(self, *codenames):
        usuario = get_user_model().objects.create_user('_'.join(codenames)[:150], '', None)
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        return usuario


class LoQueTiene(ConPablo):
    def test_sale_cada_tarjeta(self):
        d = self.d
        r = self.abre(self.pablo.get_absolute_url())
        t = tarjetas(r)
        self.assertEqual(list(t), ['maquinas', 'perifericos', 'prestamos', 'lineas_moviles', 'licencias'])
        # las máquinas, sin la retirada; su enlace abre la misma lista
        self.assertEqual((t['maquinas']['filas'], t['maquinas']['n']), ([self.portatil], 1))
        self.assertEqual(list(self.abre(t['maquinas']['url']).context['filter'].qs), [self.portatil])
        self.assertNotContains(r, self.retirada.nombre)
        self.assertEqual(t['perifericos']['filas'], [self.monitor])
        self.assertEqual(t['prestamos']['filas'], [self.prestamo])
        self.assertContains(r, 'Vencido')
        self.assertEqual(t['lineas_moviles']['filas'], [self.linea])
        self.assertEqual(t['licencias']['filas'], [self.vigente])
        # «De lo que es responsable», con sus secciones
        a_cargo = {c.clave: c.primeras for c in r.context['a_cargo']}
        self.assertEqual(a_cargo['aplicaciones'], [self.tecnica])
        self.assertEqual(a_cargo['aplicaciones_funcional'], [self.funcional])
        self.assertEqual(a_cargo['certificados_a_cargo'], [d.certificado])
        self.assertEqual(a_cargo['sedes_a_cargo'], [self.sede])
        # «Lo que tuvo»: solo los números, con su enlace
        tuvo = {f['texto']: f for f in r.context['lo_que_tuvo']}
        self.assertEqual({k: f['n'] for k, f in tuvo.items()},
                         {'Préstamos devueltos': 1, 'Licencias terminadas': 1})
        self.assertEqual(list(self.abre(tuvo['Préstamos devueltos']['url']).context['table'].data), [self.devuelto])
        self.assertEqual(list(self.abre(tuvo['Licencias terminadas']['url']).context['table'].data), [self.terminada])
        # la máquina con su categoría y la línea con su dispositivo
        self.assertContains(r, 'Portátil')
        self.assertContains(r, self.linea.numero)
        # no hay «Se va»: sigue
        self.assertIsNone(r.context['se_va'])

    def test_ver_las_n_con_mas_de_tope(self):
        for i in range(TOPE + 2):
            Periferico.objects.create(tipo=self.d.monitor.tipo, num_inventario=f'MON-8{i:03}', responsable=self.pablo)
        t = tarjetas(self.abre(self.pablo.get_absolute_url()))['perifericos']
        self.assertEqual((len(t['filas']), t['n'], t['mas']), (TOPE, TOPE + 3, 3))
        self.assertEqual(t['url'], f'/perifericos/?responsable={self.pablo.pk}')
        self.assertEqual(t['ver'], f'Ver los {TOPE + 3}')

    def test_la_fila_movil_y_la_pestana_prestamos_siguen(self):
        r = self.abre(self.pablo.get_absolute_url())
        movil = next(c for c in r.context['campos'] if c.get('campo') == 'movil')
        self.assertIn(self.linea.numero, movil['valor'])
        # en la cabecera, ese mismo valor, con el teléfono fijo
        self.assertEqual(r.context['movil'], movil['valor'])
        self.assertContains(r, '+44 7700 900100')
        pestana = next(p for p in r.context['pestanas'] if p['clave'] == 'prestamos')
        self.assertEqual(pestana['n'], 1)

    def test_una_persona_sin_nada(self):
        r = self.abre(self.d.inigo.get_absolute_url())
        # el administrador puede añadir: las tarjetas salen vacías, con su botón
        t = tarjetas(r)
        self.assertTrue(all(x['n'] == 0 and x['anadir'] for x in t.values()))
        self.assertEqual(r.context['a_cargo'], [])
        self.assertEqual(r.context['lo_que_tuvo'], [])
        self.assertNotContains(r, 'De lo que es responsable')
        self.assertNotContains(r, 'Lo que tuvo')
        # y quien solo ve, sin nada que ver, no tiene ninguna
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertEqual(self.abre(self.d.inigo.get_absolute_url()).context['lo_que_tiene'], [])


class Botones(ConPablo):
    def test_solo_lectura_sin_botones(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(self.pablo.get_absolute_url())
        self.assertEqual(len(tarjetas(r)), 5)
        self.assertTrue(all(t['anadir'] is None for t in tarjetas(r).values()))
        self.assertNotContains(r, reverse('prestamos:prestamo_devolver', args=[self.prestamo.pk]))
        self.assertNotContains(r, reverse('licencias:asignacionlicencia_liberar', args=[self.vigente.pk]))
        self.assertNotContains(r, 'ti-plus')

    def test_uso_diario_con_liberar_y_devolver(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        url = self.pablo.get_absolute_url()
        r = self.abre(url)
        self.assertContains(r, reverse('prestamos:prestamo_devolver', args=[self.prestamo.pk]))
        self.assertContains(r, reverse('licencias:asignacionlicencia_liberar', args=[self.vigente.pk]))
        self.assertContains(r, f'name="volver" value="{url}"')
        # añadir, con la persona puesta y volviendo aquí
        t = tarjetas(r)
        volver = quote(url)
        self.assertEqual(t['perifericos']['anadir'],
                         f'{reverse("perifericos:periferico_nuevo")}?responsable={self.pablo.pk}&volver={volver}')
        self.assertEqual(t['prestamos']['anadir'],
                         f'{reverse("prestamos:prestamo_nuevo")}?persona={self.pablo.pk}&volver={volver}')
        # el formulario de préstamo la trae elegida
        self.assertEqual(str(self.abre(t['prestamos']['anadir']).context['form']['persona'].value()),
                         str(self.pablo.pk))
        # Devolver vuelve a la ficha
        respuesta = self.client.post(reverse('prestamos:prestamo_devolver', args=[self.prestamo.pk]), {'volver': url})
        self.assertRedirects(respuesta, url, fetch_redirect_response=False)
        self.prestamo.refresh_from_db()
        self.assertIsNotNone(self.prestamo.devuelto_el)
        # su tarjeta se queda vacía, con su botón de añadir
        self.assertEqual(tarjetas(self.abre(url))['prestamos']['filas'], [])

    def test_sin_view_licencia_no_sale_la_de_licencias(self):
        self.client.force_login(self.usuario('view_contacto', 'view_maquina', 'view_periferico', 'view_prestamo',
                                             'view_lineamovil'))
        r = self.abre(self.pablo.get_absolute_url())
        self.assertEqual(list(tarjetas(r)), ['maquinas', 'perifericos', 'prestamos', 'lineas_moviles'])
        self.assertNotContains(r, self.licencia.producto)
        self.assertEqual(r.context['lo_que_tuvo'], [{'texto': 'Préstamos devueltos', 'icono': Prestamo.ICONO, 'n': 1,
                                                     'url': f'/prestamos/?persona={self.pablo.pk}&estado=devuelto'}])
        # ni de lo que es responsable, sin ver aplicaciones, certificados ni sedes
        self.assertEqual(r.context['a_cargo'], [])


class SeVa(ConPablo):
    def test_arriba_y_una_sola_vez(self):
        Contacto.objects.filter(pk=self.pablo.pk).update(fecha_baja=dias(5))
        r = self.abre(self.pablo.get_absolute_url())
        self.assertEqual(r.context['se_va']['cuando'], f'Se va el {dias(5):%d/%m/%Y}')
        # no va también entre las tarjetas de otras apps
        self.assertNotIn('personas/inc/se_va.html', [t['plantilla'] for t in r.context['tarjetas']])
        html = r.content.decode()
        self.assertEqual(html.count('ti-door-exit'), 1)
        # arriba: antes de Datos y de «Lo que tiene»
        self.assertLess(html.index('ti-door-exit'), html.index('id="tiene-maquinas"'))
        self.assertLess(html.index('ti-door-exit'), html.index('id="datos"'))
        self.assertContains(r, reverse('licencias:liberar_sus_licencias', args=[self.pablo.pk]))


class Rendimiento(ConsultasFijas):
    def test_no_crecen(self):
        d = self.d
        lucia = d.lucia
        def crea(desde, hasta):
            for i in range(desde, hasta):
                licencia = Licencia.objects.create(producto=f'Suite ofimática E3 {i:03}', puestos=5)
                m = Maquina.objects.create(nombre=f'PC-LUCIA-{i:03}', categoria=d.categorias['Sobremesa'],
                                           responsable=lucia)
                p = Periferico.objects.create(tipo=d.monitor.tipo, num_inventario=f'MON-6{i:03}', responsable=lucia)
                Prestamo.objects.create(periferico=p, persona=lucia, desde=dias(-30), devolucion_prevista=dias(-1))
                Prestamo.objects.create(maquina=m, persona=lucia, desde=dias(-60), devuelto_el=dias(-40))
                LineaMovil.objects.create(numero=numero(200 + i), persona=lucia, dispositivo=m)
                AsignacionLicencia.objects.create(licencia=licencia, contacto=lucia, desde=dias(-i - 10))
                AsignacionLicencia.objects.create(licencia=licencia, contacto=lucia, desde=dias(-i - 100),
                                                  hasta=dias(-i - 50))
                Aplicacion.objects.create(nombre=f'APP-{i:03}', responsable=lucia, responsable_funcional=lucia)
                Sede.objects.create(nombre=f'Sede {i:03}', responsable=lucia)
        Contacto.objects.filter(pk=lucia.pk).update(fecha_baja=dias(20))
        # con más de TOPE de cada cosa, para que salgan los «Ver las N»
        self.no_crecen([lucia.get_absolute_url()], crea, n=TOPE // 2 + 1)
