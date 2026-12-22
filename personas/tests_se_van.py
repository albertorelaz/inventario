"""
Pruebas de lo que tiene una persona (personas/lo_suyo.py), de la tarjeta «Se va» de su ficha y de «Personas que se
van con cosas» en Inicio (personas/inicio.py), con el filtro Se van de la lista de personas: qué cuenta (máquinas y
periféricos sin retirar, préstamos sin devolver, líneas móviles que no están de baja y licencias que sigue teniendo),
quién se va, lo que la cuenta no puede ver, el botón «Liberar sus licencias» y que las consultas no crecen con las
filas.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from licencias.models import AsignacionLicencia, Licencia
from maquinas.models import Maquina
from nucleo.caducidad import dias_aviso
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from perifericos.models import Periferico
from prestamos.lineas import con_digito_de_control
from prestamos.models import LineaMovil, Prestamo

from . import lo_suyo
from .models import Contacto

# lo que tiene Lucía en Datos: d.pc (es su responsable), d.monitor y una licencia
COSAS_DE_LUCIA = {'Máquinas': 1, 'Periféricos': 1, 'Licencias': 1}
CLAVES_DE_LUCIA = {'maquinas', 'perifericos', 'licencias'}
EN_INICIO = 'personas/inc/inicio_se_van.html'


def dias(n):
    return timezone.localdate() + timedelta(days=n)


def numero(n):
    """Un número de los reservados para la ficción: +44 7700 900000 a 900999."""
    return f'+447700900{n:03}'


def iccid(n):
    """Un ICCID inventado de 19 cifras, con su dígito de control."""
    return con_digito_de_control(f'8944{n:014}')


def tarjeta(lista, plantilla):
    return next((t for t in lista if t['plantilla'] == plantilla), None)


class ConPersonas(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        # Lucía se va dentro de los días de aviso con d.monitor, una licencia (d.asig_licencia) y d.pc
        Contacto.objects.filter(pk=d.lucia.pk).update(fecha_baja=dias(10))
        d.lucia.refresh_from_db()

    def peticion(self, usuario=None):
        peticion = RequestFactory().get('/')
        peticion.user = usuario or self.admin
        return peticion

    def cuenta(self, *codenames):
        usuario = get_user_model().objects.create_user('_'.join(codenames)[:150], '', None)
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        return usuario

    def periferico(self, persona, **campos):
        n = Periferico.objects.count()
        return Periferico.objects.create(tipo=self.d.monitor.tipo, num_inventario=f'MON-9{n:03}',
                                         responsable=persona, **campos)

    def en_inicio(self):
        return tarjeta(self.abre('/').context['tarjetas_inicio'], EN_INICIO)


class LoSuyo(ConPersonas):
    def test_periferico_y_licencias(self):
        cosas = {c.clave: c for c in lo_suyo.de(self.d.lucia, self.peticion())}
        self.assertEqual(cosas['perifericos'].n, 1)
        self.assertEqual(cosas['perifericos'].primeras, [self.d.monitor])
        self.assertEqual(cosas['perifericos'].url, f'/perifericos/?responsable={self.d.lucia.pk}')
        self.assertEqual(cosas['licencias'].primeras, [self.d.asig_licencia])
        self.assertIn('vigencia=vigentes', cosas['licencias'].url)
        self.assertEqual(self.abre(cosas['licencias'].url).context['table'].data.data.count(), 1)

    def test_un_periferico_retirado_no_cuenta(self):
        self.periferico(self.d.lucia, estado='retirado')
        cosas = {c.clave: c.n for c in lo_suyo.de(self.d.lucia, self.peticion())}
        self.assertEqual(cosas['perifericos'], 1)

    def test_una_licencia_terminada_no_cuenta(self):
        AsignacionLicencia.objects.filter(pk=self.d.asig_licencia.pk).update(desde=dias(-60), hasta=dias(-1))
        self.assertNotIn('licencias', {c.clave for c in lo_suyo.de(self.d.lucia, self.peticion())})

    def test_maquinas_de_las_que_es_responsable(self):
        Maquina.objects.filter(pk=self.d.vm.pk).update(responsable=self.d.lucia)
        cosas = {c.clave: c for c in lo_suyo.de(self.d.lucia, self.peticion())}
        self.assertEqual(set(cosas['maquinas'].primeras), {self.d.pc, self.d.vm})
        self.assertEqual(cosas['maquinas'].url, f'/maquinas/?responsable={self.d.lucia.pk}')
        # una retirada ya no cuenta (ni sale en su lista sin ?estado=todas)
        Maquina.objects.filter(pk=self.d.vm.pk).update(estado='retirada')
        cosas = {c.clave: c for c in lo_suyo.de(self.d.lucia, self.peticion())}
        self.assertEqual(cosas['maquinas'].primeras, [self.d.pc])
        self.assertEqual(list(self.abre(cosas['maquinas'].url).context['filter'].qs), [self.d.pc])

    def test_solo_lo_que_la_cuenta_puede_ver(self):
        cuenta = self.cuenta('view_contacto', 'view_periferico')
        self.assertEqual([c.clave for c in lo_suyo.de(self.d.lucia, self.peticion(cuenta))], ['perifericos'])
        nada = self.cuenta('view_contacto')
        self.assertEqual(lo_suyo.de(self.d.lucia, self.peticion(nada)), [])
        self.assertFalse(lo_suyo.con_cosas(Contacto.objects.all(), self.peticion(nada)).exists())

    def test_la_ficha_y_la_lista_sin_lo_de_otras_tablas_que_no_ve(self):
        """Una cuenta que solo ve personas (un grupo «Recepción» hecho a mano) no ve sus líneas móviles (la fila
        «Móvil» y la cabecera), ni cuántas máquinas, licencias, periféricos o préstamos tiene (las pestañas), ni los
        nombres de sus máquinas en la lista de personas. Con los permisos, sí."""
        LineaMovil.objects.create(numero=numero(401), extension='7401', persona=self.d.lucia)
        url_lista = reverse('personas:contacto_lista')
        r = self.abre(self.d.lucia.get_absolute_url())
        self.assertIn('Móvil', [c['etiqueta'] for c in r.context['campos']])
        self.assertIn(numero(401), r.context['movil'])
        self.assertEqual([p['clave'] for p in r.context['pestanas']],
                         ['general', 'maquinas', 'licencias', 'perifericos', 'prestamos', 'historial'])
        self.assertContains(self.abre(f'{url_lista}?activo=todas'), self.d.pc.get_absolute_url())
        self.client.force_login(self.cuenta('view_contacto'))
        r = self.abre(self.d.lucia.get_absolute_url())
        self.assertNotIn('Móvil', [c['etiqueta'] for c in r.context['campos']])
        self.assertIsNone(r.context['movil'])
        self.assertNotContains(r, numero(401))
        self.assertEqual([p['clave'] for p in r.context['pestanas']], ['general', 'historial'])
        r = self.abre(f'{url_lista}?activo=todas')
        self.assertNotIn('maquinas', [c.name for c in r.context['table'].columns])
        self.assertNotContains(r, self.d.pc.get_absolute_url())
        exportado = self.abre(f'{url_lista}?activo=todas&exportar=csv').content.decode('utf-8-sig')
        self.assertNotIn(str(self.d.pc), exportado)
        # con permiso para cada una, cada una
        self.client.force_login(self.cuenta('view_contacto', 'view_lineamovil', 'view_maquina', 'view_prestamo'))
        r = self.abre(self.d.lucia.get_absolute_url())
        self.assertIn(numero(401), r.context['movil'])
        self.assertEqual([p['clave'] for p in r.context['pestanas']], ['general', 'maquinas', 'prestamos', 'historial'])
        self.assertContains(self.abre(f'{url_lista}?activo=todas'), self.d.pc.get_absolute_url())

    def test_responsable_de(self):
        a_cargo = {c.clave: c for c in lo_suyo.responsable_de(self.d.lucia, self.peticion())}
        self.assertEqual(a_cargo['aplicaciones'].primeras, [self.d.wiki])
        self.assertEqual(a_cargo['licencias_a_cargo'].primeras, [self.d.licencia_pronto])
        self.assertEqual(a_cargo['aplicaciones'].url, f'/aplicaciones/?responsable={self.d.lucia.pk}')
        self.assertNotIn('certificados_a_cargo', a_cargo)

    def test_se_van(self):
        d = self.d
        Contacto.objects.filter(pk=d.inigo.pk).update(fecha_baja=dias(365))
        ya_no = Contacto.objects.create(nombre='Pablo Ejemplo', login='pablo.ejemplo', activo=False)
        en_el_limite = Contacto.objects.create(nombre='Nora Ejemplo', fecha_baja=dias(dias_aviso()))
        fuera = Contacto.objects.create(nombre='Olga Ejemplo', fecha_baja=dias(dias_aviso() + 1))
        se_van = set(Contacto.objects.filter(lo_suyo.se_van()))
        self.assertEqual(se_van, {d.lucia, ya_no, en_el_limite})
        self.assertNotIn(fuera, se_van)


class EnInicio(ConPersonas):
    def test_sale_la_que_se_va_con_cosas(self):
        d = self.d
        self.periferico(d.inigo)
        Contacto.objects.filter(pk=d.inigo.pk).update(fecha_baja=dias(365))        # dentro de un año: no
        Contacto.objects.create(nombre='Pablo Ejemplo', login='pablo.ejemplo', activo=False)     # sin cosas: no
        t = self.en_inicio()
        self.assertEqual(t['n'], 1)
        fila = t['filas'][0]
        self.assertEqual(fila['c'], d.lucia)
        self.assertEqual({x['texto']: x['n'] for x in fila['cosas']}, COSAS_DE_LUCIA)
        self.assertEqual(t['url'], '/personas/?activo=todas&se_van=true')
        self.assertContains(self.abre('/'), 'Personas que se van con cosas')

    def test_por_fecha_de_baja(self):
        ya_no = Contacto.objects.create(nombre='Aitor Ejemplo', login='aitor.ejemplo', activo=False)
        antes = Contacto.objects.create(nombre='Zoe Ejemplo', login='zoe.ejemplo', fecha_baja=dias(-3))
        for c in (ya_no, antes):
            self.periferico(c)
        self.assertEqual([f['c'] for f in self.en_inicio()['filas']], [antes, self.d.lucia, ya_no])

    def test_sin_nada_que_contar_no_sale(self):
        Contacto.objects.filter(pk=self.d.lucia.pk).update(fecha_baja=None)
        self.assertIsNone(self.en_inicio())

    def test_lo_que_la_cuenta_no_puede_ver_no_cuenta(self):
        # sin ver máquinas, periféricos ni licencias, Lucía no tiene nada que se vea
        self.client.force_login(self.cuenta('view_contacto', 'view_aplicacion'))
        self.assertIsNone(self.en_inicio())
        self.client.force_login(self.cuenta('view_contacto', 'view_maquina'))
        self.assertEqual([x['texto'] for x in self.en_inicio()['filas'][0]['cosas']], ['Máquinas'])
        self.client.force_login(self.cuenta('view_contacto', 'view_asignacionlicencia'))
        t = self.en_inicio()
        self.assertEqual([x['texto'] for x in t['filas'][0]['cosas']], ['Licencias'])
        # sin ver personas, la tarjeta no sale
        self.client.force_login(self.cuenta('view_periferico', 'view_asignacionlicencia'))
        self.assertIsNone(self.en_inicio())

    def test_el_filtro_se_van(self):
        lista = list(self.abre('/personas/?activo=todas&se_van=true').context['table'].data)
        self.assertEqual(lista, [self.d.lucia])
        lista = list(self.abre('/personas/?activo=todas&se_van=false').context['table'].data)
        self.assertNotIn(self.d.lucia, lista)
        self.assertIn(self.d.inigo, lista)
        # solo cuenta lo que la cuenta ve
        self.client.force_login(self.cuenta('view_contacto', 'view_aplicacion'))
        self.assertEqual(list(self.abre('/personas/?activo=todas&se_van=true').context['table'].data), [])


class PrestamosYLineas(ConPersonas):
    """Pablo ya no está y no tiene ni periféricos ni licencias: solo lo que se le prestó o la línea que usa."""
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.pablo = Contacto.objects.create(nombre='Pablo Ejemplo', login='pablo.ejemplo', activo=False,
                                            fecha_baja=dias(-5))

    def se_van(self):
        return list(self.abre('/personas/?activo=todas&se_van=true').context['table'].data)

    def en_inicio_pablo(self):
        t = self.en_inicio()
        return next((f for f in t['filas'] if f['c'] == self.pablo), None) if t else None

    def test_con_un_prestamo_sin_devolver(self):
        prestamo = Prestamo.objects.create(periferico=self.d.camara, persona=self.pablo, desde=dias(-30),
                                           devolucion_prevista=dias(-6))
        cosas = {c.clave: c for c in lo_suyo.de(self.pablo, self.peticion())}
        self.assertEqual(list(cosas), ['prestamos'])
        self.assertEqual(cosas['prestamos'].primeras, [prestamo])
        url = cosas['prestamos'].url
        self.assertEqual(url, f'/prestamos/?persona={self.pablo.pk}&estado=por_devolver')
        self.assertEqual(list(self.abre(url).context['table'].data), [prestamo])
        self.assertEqual({x['texto']: x['n'] for x in self.en_inicio_pablo()['cosas']}, {'Préstamos': 1})
        self.assertIn(self.pablo, self.se_van())
        respuesta = self.abre(self.pablo.get_absolute_url())
        self.assertEqual({c.clave for c in respuesta.context['se_va']['cosas']}, {'prestamos'})
        self.assertContains(respuesta, prestamo.get_absolute_url())
        # devuelto, ya no
        prestamo.devuelve()
        self.assertEqual(lo_suyo.de(self.pablo, self.peticion()), [])
        self.assertIsNone(self.en_inicio_pablo())
        self.assertNotIn(self.pablo, self.se_van())

    def test_con_una_linea_viva(self):
        linea = LineaMovil.objects.create(numero=numero(301), iccid=iccid(301), persona=self.pablo,
                                          estado='suspendida')
        cosas = {c.clave: c for c in lo_suyo.de(self.pablo, self.peticion())}
        self.assertEqual(list(cosas), ['lineas_moviles'])
        self.assertEqual(cosas['lineas_moviles'].primeras, [linea])
        url = cosas['lineas_moviles'].url
        self.assertEqual(url, f'/prestamos/lineas-moviles/?persona={self.pablo.pk}')
        self.assertEqual(list(self.abre(url).context['table'].data), [linea])
        self.assertEqual({x['texto']: x['n'] for x in self.en_inicio_pablo()['cosas']}, {'Líneas móviles': 1})
        self.assertIn(self.pablo, self.se_van())
        # de baja, ya no (y la lista enlazada tampoco la enseña)
        linea.estado = 'baja'
        linea.save()
        self.assertEqual(lo_suyo.de(self.pablo, self.peticion()), [])
        self.assertIsNone(self.en_inicio_pablo())
        self.assertNotIn(self.pablo, self.se_van())
        self.assertEqual(list(self.abre(url).context['table'].data), [])

    def test_solo_con_su_permiso(self):
        Prestamo.objects.create(periferico=self.d.camara, persona=self.pablo, desde=dias(-30))
        LineaMovil.objects.create(numero=numero(302), persona=self.pablo)
        cuenta = self.cuenta('view_contacto', 'view_lineamovil')
        self.assertEqual([c.clave for c in lo_suyo.de(self.pablo, self.peticion(cuenta))], ['lineas_moviles'])
        self.client.force_login(cuenta)
        self.assertEqual([x['texto'] for x in self.en_inicio_pablo()['cosas']], ['Líneas móviles'])


class TarjetaSeVa(ConPersonas):
    def test_con_su_boton(self):
        respuesta = self.abre(self.d.lucia.get_absolute_url())
        t = respuesta.context['se_va']
        self.assertEqual(t['cuando'], f'Se va el {dias(10):%d/%m/%Y}')
        self.assertEqual({c.clave for c in t['cosas']}, CLAVES_DE_LUCIA)
        self.assertIn('aplicaciones', {c.clave for c in t['a_cargo']})
        self.assertEqual(t['liberar']['n'], 1)
        url = reverse('licencias:liberar_sus_licencias', args=[self.d.lucia.pk])
        self.assertContains(respuesta, url)
        self.assertContains(respuesta, 'Liberar sus licencias (1)')

    def test_sin_permiso_sin_boton(self):
        self.client.force_login(self.cuenta('view_contacto', 'view_periferico', 'view_asignacionlicencia'))
        respuesta = self.abre(self.d.lucia.get_absolute_url())
        t = respuesta.context['se_va']
        self.assertIsNone(t['liberar'])
        self.assertNotContains(respuesta, reverse('licencias:liberar_sus_licencias', args=[self.d.lucia.pk]))

    def test_ya_no_esta(self):
        Contacto.objects.filter(pk=self.d.lucia.pk).update(activo=False, fecha_baja=dias(-5))
        t = self.abre(self.d.lucia.get_absolute_url()).context['se_va']
        self.assertEqual(t['cuando'], f'Ya no está desde el {dias(-5):%d/%m/%Y}')

    def test_la_que_sigue_no_la_tiene(self):
        self.assertIsNone(self.abre(self.d.inigo.get_absolute_url()).context['se_va'])


class Rendimiento(ConsultasFijas):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Contacto.objects.filter(pk=cls.d.lucia.pk).update(fecha_baja=dias(10))

    def test_no_crecen(self):
        lucia = self.d.lucia

        def crea(desde, hasta):
            for i in range(desde, hasta):
                persona = Contacto.objects.create(nombre=f'Persona {i:03}', login=f'persona.{i:03}',
                                                  fecha_baja=dias(i % 30))
                licencia = Licencia.objects.create(producto=f'Acme {i:03}', puestos=3)
                for quien in (persona, lucia):
                    p = Periferico.objects.create(tipo=self.d.monitor.tipo, num_inventario=f'P-{i:03}-{quien.pk}',
                                                  responsable=quien)
                    AsignacionLicencia.objects.create(licencia=licencia, contacto=quien)
                    Prestamo.objects.create(periferico=p, persona=quien, desde=dias(-30))
                    LineaMovil.objects.create(numero=numero(2 * i + (quien == lucia)), persona=quien)
        self.no_crecen(['/', lucia.get_absolute_url(), '/personas/?activo=todas&se_van=true'], crea)
