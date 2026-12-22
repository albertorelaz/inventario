"""
Pruebas de lo que cada app pone en Inicio (nucleo/pendientes.py y los <app>/inicio.py): las líneas de Pendientes de
los equipos descubiertos, de las apps encontradas por revisar, del software sin soporte instalado, de las garantías de máquinas y periféricos, de los
préstamos vencidos y de las líneas por renovar, con su número, su enlace y su permiso; las tarjetas de las apps; que una función que falla no para Inicio; el filtro
Instalado de la lista de Software; y que las consultas de Inicio no crecen con las filas.
"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.utils import timezone

import aplicaciones.inicio
import descubrimiento.inicio
import maquinas.inicio
from aplicaciones.models import Software, SoftwareInstalado
from descubrimiento.models import EquipoDescubierto, EstadoDescubierto, EstadoWeb, WebEncontrada
from maquinas.models import Maquina
from perifericos.models import Periferico
from prestamos.lineas import con_digito_de_control
from prestamos.models import LineaMovil, Prestamo
from red.models import PuertoAbierto
from ubicaciones.tests_fichas import retirada

from .ficha import url_de
from .models import Ajustes
from .pruebas import ConsultasFijas, PruebaWeb

DESCUBIERTOS = 'Equipos descubiertos pendientes'
APPS_ENCONTRADAS = 'Apps encontradas por revisar'
SIN_SOPORTE = 'Software sin soporte instalado'
GARANTIAS_MAQUINAS = 'Garantías de máquinas que caducan pronto'
GARANTIAS_PERIFERICOS = 'Garantías de periféricos que caducan pronto'
PRESTAMOS_VENCIDOS = 'Préstamos vencidos'
LINEAS_POR_RENOVAR = 'Líneas por renovar'
SUGERIDOS = 'Enlaces sugeridos por revisar'


def dias(n):
    return timezone.localdate() + timedelta(days=n)


def numero(n):
    """Un número de los reservados para la ficción: +44 7700 900000 a 900999."""
    return f'+447700900{n:03}'


def iccid(n):
    """Un ICCID inventado de 19 cifras, con su dígito de control."""
    return con_digito_de_control(f'8944{n:014}')


class EnInicio(PruebaWeb):
    def lineas(self):
        """{texto: línea} de la tarjeta Pendientes de Inicio."""
        return {p['texto']: p for p in self.abre('/').context['pendientes']}

    def filas(self, url):
        """Las filas que enseña la lista enlazada."""
        return list(self.abre(url).context['table'].data)

    def cuenta(self, *codenames):
        usuario = get_user_model().objects.create_user('_'.join(codenames), '', None)
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        self.client.force_login(usuario)
        return usuario


class LoDeCadaApp(EnInicio):
    def test_salen_detras_de_las_de_siempre(self):
        textos = [p['texto'] for p in self.abre('/').context['pendientes']]
        self.assertEqual(textos[:5], ['IPs a revisar', 'Candidatas a liberar', 'Conflictos de IP', 'Licencias por renovar',
                                      'Certificados por renovar'])
        self.assertEqual(set(textos[5:]), {DESCUBIERTOS, APPS_ENCONTRADAS, SIN_SOPORTE, GARANTIAS_MAQUINAS,
                                           GARANTIAS_PERIFERICOS, PRESTAMOS_VENCIDOS, LINEAS_POR_RENOVAR, SUGERIDOS})
        # salen aunque sean 0 (en gris), como las de las licencias
        html = self.abre('/').content.decode()
        self.assertIn(GARANTIAS_PERIFERICOS, html)

    def test_cada_linea_con_su_permiso(self):
        for codename, texto in (('view_equipodescubierto', DESCUBIERTOS), ('view_webencontrada', APPS_ENCONTRADAS),
                                ('view_software', SIN_SOPORTE),
                                ('view_maquina', GARANTIAS_MAQUINAS), ('view_periferico', GARANTIAS_PERIFERICOS),
                                ('view_prestamo', PRESTAMOS_VENCIDOS), ('view_lineamovil', LINEAS_POR_RENOVAR),
                                ('view_enlace', SUGERIDOS)):
            with self.subTest(codename=codename):
                self.cuenta(codename)
                r = self.abre('/')
                self.assertEqual([p['texto'] for p in r.context['pendientes']], [texto])
                self.assertFalse(r.context['nada_que_ver'])
                self.assertContains(r, 'Pendientes')
        # sin ninguno de esos (ni lo demás que resume Inicio), nada
        self.cuenta('view_aplicacion')
        r = self.abre('/')
        self.assertEqual(r.context['pendientes'], [])
        self.assertTrue(r.context['nada_que_ver'])

    def test_solo_el_catalogo_de_software_ve_pendientes(self):
        self.cuenta('view_software')
        r = self.abre('/')
        self.assertContains(r, 'Pendientes')
        self.assertContains(r, SIN_SOPORTE)
        self.assertNotContains(r, 'Aquí no hay nada que esta cuenta pueda ver')


class Descubiertos(EnInicio):
    def test_cuenta_los_pendientes_y_abre_la_cola(self):
        for i, estado in enumerate((EstadoDescubierto.PENDIENTE, EstadoDescubierto.PENDIENTE,
                                    EstadoDescubierto.IGNORADO)):
            EquipoDescubierto.objects.create(mac=f'00:00:5e:00:53:{i + 1:02x}', fuente='escaner', estado=estado)
        linea = self.lineas()[DESCUBIERTOS]
        self.assertEqual((linea['n'], linea['color']), (2, 'yellow'))
        # la cola sin filtros: los pendientes
        self.assertEqual(linea['url'], url_de(EquipoDescubierto, 'lista'))
        self.assertEqual(len(self.filas(linea['url'])), 2)


def web(ip, puerto, estado=EstadoWeb.NUEVA, esquema='http'):
    """Una app encontrada en ese puerto de la IP, como la apunta el escáner."""
    abierto = PuertoAbierto.objects.create(ip=ip, puerto=puerto, servicio='http')
    url = f'{esquema}://{ip.direccion.ip}:{puerto}/' if esquema else ''
    return WebEncontrada.objects.create(puerto=abierto, esquema=esquema, codigo=200 if esquema else None, url=url,
                                        estado=estado)


class AppsEncontradas(EnInicio):
    def test_cuenta_las_por_revisar_y_abre_la_lista(self):
        d = self.d
        web(d.ip_vm, 8081)                                   # por revisar
        web(d.ip_vm, 8082)                                   # por revisar
        web(d.ip_vm, 443, esquema='https')                   # ya en el inventario: el despliegue de WIKI
        web(d.ip_vm, 8083, esquema='')                       # nunca respondió como web
        web(d.ip_vm, 8084, estado=EstadoWeb.DESCARTADA)
        linea = self.lineas()[APPS_ENCONTRADAS]
        self.assertEqual((linea['n'], linea['color']), (2, 'yellow'))
        # la lista sin filtros: las por revisar
        self.assertEqual(linea['url'], url_de(WebEncontrada, 'lista'))
        self.assertEqual(sorted(w.numero for w in self.filas(linea['url'])), [8081, 8082])

    def test_no_lee_las_que_no_pueden_estar_por_revisar(self):
        """Para contar las por revisar, si ya están en el inventario se calcula solo de las nuevas que han respondido
        como web: las descartadas y las dadas de alta (aquí, leídas por un nombre, que se calculan en Python) no se
        leen."""
        from .pruebas import filas_leidas
        d = self.d
        web(d.ip_vm, 8081)                                   # por revisar
        for i, estado in enumerate((EstadoWeb.DESCARTADA, EstadoWeb.DADA_DE_ALTA)):
            de_la_ip = web(d.ip_vm, 8090 + i, estado=estado)
            for n in range(20):
                WebEncontrada.objects.create(puerto=de_la_ip.puerto, host=f'n{n}.example.org', esquema='http',
                                             codigo=200, url=f'http://n{n}.example.org:{8090 + i}/', estado=estado)
        with filas_leidas('descubrimiento_webencontrada') as filas:
            self.assertEqual(self.lineas()[APPS_ENCONTRADAS]['n'], 1)
        self.assertLessEqual(filas['descubrimiento_webencontrada'], 1)         # la cuenta


class SinSoporte(EnInicio):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.viejo = Software.objects.create(nombre='Visor sin soporte', version='3.1', fin_soporte=dias(-30))
        SoftwareInstalado.objects.create(maquina=d.pc, software=cls.viejo)
        cls.sin_instalar = Software.objects.create(nombre='Visor sin soporte', version='3.0', fin_soporte=dias(-300))
        cls.con_soporte = Software.objects.create(nombre='Suite ofimática E3', version='2026', fin_soporte=dias(300))
        SoftwareInstalado.objects.create(maquina=d.pc, software=cls.con_soporte)
        # solo en el ESXi, que las pruebas retiran
        cls.del_retirado = Software.objects.create(nombre='Agente Acme', version='3', fin_soporte=dias(-1))
        SoftwareInstalado.objects.create(maquina=d.esxi, software=cls.del_retirado)

    def test_cuenta_el_instalado_en_maquinas_sin_retirar(self):
        linea = self.lineas()[SIN_SOPORTE]
        self.assertEqual((linea['n'], linea['color']), (2, 'orange'))
        self.assertEqual(set(self.filas(linea['url'])), {self.viejo, self.del_retirado})
        # el de una máquina retirada no cuenta
        with retirada(self.d.esxi):
            linea = self.lineas()[SIN_SOPORTE]
            self.assertEqual(linea['n'], 1)
            self.assertEqual(self.filas(linea['url']), [self.viejo])

    def test_con_el_fin_de_soporte_de_hoy_aun_lo_tiene(self):
        Software.objects.filter(pk=self.viejo.pk).update(fin_soporte=dias(0))
        self.assertEqual(self.lineas()[SIN_SOPORTE]['n'], 1)

    def test_el_filtro_instalado(self):
        lista = url_de(Software, 'lista')
        instalados = {self.viejo, self.con_soporte, self.del_retirado, self.d.tomcat}
        self.assertEqual(set(self.filas(f'{lista}?instalado=true')), instalados)
        self.assertEqual(set(self.filas(f'{lista}?instalado=false')),
                         set(Software.objects.all()) - instalados)
        self.assertIn(self.sin_instalar, self.filas(f'{lista}?instalado=false'))
        self.assertEqual(len(self.filas(lista)), Software.objects.count())
        # lo que solo está en una máquina retirada no cuenta como instalado
        with retirada(self.d.esxi):
            self.assertNotIn(self.del_retirado, self.filas(f'{lista}?instalado=true'))
            self.assertIn(self.del_retirado, self.filas(f'{lista}?instalado=false'))
        self.assertContains(self.abre(lista), 'name="instalado"')


class Garantias(EnInicio):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.pronto = []
        for nombre, fin in (('gar-hoy', 0), ('gar-pronto', 30), ('gar-al-limite', 90), ('gar-vencida', -1),
                            ('gar-lejos', 91), ('gar-sin-fecha', None)):
            m = Maquina.objects.create(nombre=nombre, tipo='fisica', fin_garantia=None if fin is None else dias(fin))
            if fin is not None and 0 <= fin <= 90:
                cls.pronto.append(m)
        cls.periferico_pronto = Periferico.objects.create(tipo=d.monitor.tipo, num_serie='GAR-P1',
                                                          fin_garantia=dias(10))
        Periferico.objects.create(tipo=d.monitor.tipo, num_serie='GAR-P2', fin_garantia=dias(-10))
        Periferico.objects.create(tipo=d.monitor.tipo, num_serie='GAR-P3', fin_garantia=dias(200))
        cls.periferico_retirado = Periferico.objects.create(tipo=d.monitor.tipo, num_serie='GAR-P4', estado='retirado',
                                                            fin_garantia=dias(5))

    def test_las_de_maquinas_en_el_plazo(self):
        linea = self.lineas()[GARANTIAS_MAQUINAS]
        self.assertEqual((linea['n'], linea['color']), (3, 'orange'))
        self.assertEqual(linea['url'], url_de(Maquina, 'lista') + '?garantia=pronto')
        # la de una retirada no cuenta
        with retirada(self.pronto[0]):
            self.assertEqual(self.lineas()[GARANTIAS_MAQUINAS]['n'], 2)

    def test_las_de_perifericos_en_el_plazo(self):
        linea = self.lineas()[GARANTIAS_PERIFERICOS]
        # ni la vencida, ni la lejana, ni la del retirado
        self.assertEqual((linea['n'], linea['color']), (1, 'orange'))
        self.assertEqual(linea['url'], url_de(Periferico, 'lista') + '?garantia=pronto')

    def test_el_plazo_es_el_de_los_dias_de_aviso(self):
        ajustes = Ajustes.actuales()
        ajustes.dias_aviso = 20
        ajustes.save()
        lineas = self.lineas()
        self.assertEqual(lineas[GARANTIAS_MAQUINAS]['n'], 1)          # solo la de hoy
        self.assertEqual(lineas[GARANTIAS_PERIFERICOS]['n'], 1)

    def test_el_enlace_de_las_maquinas_filtra(self):
        linea = self.lineas()[GARANTIAS_MAQUINAS]
        self.assertEqual(set(self.filas(linea['url'])), set(self.pronto))

    def test_el_enlace_de_los_perifericos_filtra(self):
        linea = self.lineas()[GARANTIAS_PERIFERICOS]
        # la lista de periféricos enseña también los retirados; el número de Inicio no los cuenta
        self.assertEqual([p for p in self.filas(linea['url']) if p.estado != 'retirado'], [self.periferico_pronto])


class PrestamosYLineas(EnInicio):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.vencido = Prestamo.objects.create(periferico=d.monitor, persona=d.inigo, desde=dias(-10),
                                              devolucion_prevista=dias(-1))
        # en curso: con la devolución hoy o más adelante, o sin devolución prevista (no vence nunca)
        Prestamo.objects.create(periferico=d.camara, persona=d.lucia, desde=dias(-3), devolucion_prevista=dias(0))
        Prestamo.objects.create(maquina=d.pc, persona=d.lucia, desde=dias(-300))
        # devuelto tarde: ya no cuenta
        Prestamo.objects.create(maquina=d.vm, persona=d.inigo, desde=dias(-20), devolucion_prevista=dias(-10),
                                devuelto_el=dias(-2))
        cls.renovar = LineaMovil.objects.create(numero=numero(101), iccid=iccid(101), fin_permanencia=dias(20))
        LineaMovil.objects.create(numero=numero(102), iccid=iccid(102), fin_permanencia=dias(0), estado='suspendida')
        # ya pasada (ya no tiene permanencia), lejana, sin fecha y de baja: no cuentan
        LineaMovil.objects.create(numero=numero(103), iccid=iccid(103), fin_permanencia=dias(-1))
        LineaMovil.objects.create(numero=numero(104), fin_permanencia=dias(200))
        LineaMovil.objects.create(numero=numero(105))
        LineaMovil.objects.create(numero=numero(106), fin_permanencia=dias(10), estado='baja')

    def test_los_prestamos_vencidos(self):
        linea = self.lineas()[PRESTAMOS_VENCIDOS]
        self.assertEqual((linea['n'], linea['color']), (1, 'red'))
        self.assertEqual(linea['url'], url_de(Prestamo, 'lista') + '?estado=vencido')
        self.assertEqual(self.filas(linea['url']), [self.vencido])
        # al devolverlo, deja de contar
        self.vencido.devuelve()
        self.assertEqual(self.lineas()[PRESTAMOS_VENCIDOS]['n'], 0)

    def test_las_lineas_por_renovar(self):
        linea = self.lineas()[LINEAS_POR_RENOVAR]
        # siempre en naranja: la que ya pasó no cuenta (no hay caducadas)
        self.assertEqual((linea['n'], linea['color']), (2, 'orange'))
        self.assertEqual(linea['url'], url_de(LineaMovil, 'lista') + '?situacion=renovar')
        self.assertEqual({str(x) for x in self.filas(linea['url'])}, {numero(101), numero(102)})

    def test_el_plazo_es_el_de_los_dias_de_aviso(self):
        ajustes = Ajustes.actuales()
        ajustes.dias_aviso = 10
        ajustes.save()
        self.assertEqual(self.lineas()[LINEAS_POR_RENOVAR]['n'], 1)          # solo la de hoy

    def test_sin_permiso_no_salen(self):
        self.cuenta('view_maquina', 'view_periferico', 'view_contacto')
        lineas = self.lineas()
        self.assertNotIn(PRESTAMOS_VENCIDOS, lineas)
        self.assertNotIn(LINEAS_POR_RENOVAR, lineas)
        self.cuenta('view_lineamovil')
        self.assertEqual(list(self.lineas()), [LINEAS_POR_RENOVAR])


def falla(peticion):
    raise RuntimeError('Una línea rota')


def falla_en_la_base(peticion):
    with connection.cursor() as cursor:
        cursor.execute('SELECT * FROM tabla_que_no_existe')


class LoQueFalla(EnInicio):
    def test_una_funcion_que_falla_no_para_inicio(self):
        for rota in (falla, falla_en_la_base):
            with self.subTest(rota=rota.__name__):
                with mock.patch.object(maquinas.inicio, 'PENDIENTES', [rota, maquinas.inicio.garantias]), \
                        self.assertLogs('nucleo.pendientes', 'ERROR') as log:
                    lineas = self.lineas()
                # las demás salen (también la de su misma app, que va detrás)
                for texto in (GARANTIAS_MAQUINAS, DESCUBIERTOS, SIN_SOPORTE, 'IPs a revisar'):
                    self.assertIn(texto, lineas)
                self.assertIn(f'maquinas.inicio.{rota.__name__}', log.output[0])

    def test_una_tarjeta_que_falla_tampoco(self):
        with mock.patch.object(descubrimiento.inicio, 'TARJETAS', [falla], create=True), \
                self.assertLogs('nucleo.pendientes', 'ERROR'):
            r = self.abre('/')
        self.assertEqual(r.context['tarjetas_inicio'], [])
        self.assertIn(DESCUBIERTOS, [p['texto'] for p in r.context['pendientes']])


class Tarjetas(EnInicio):
    def test_salen_las_que_dan_datos(self):
        tarjeta = {'plantilla': 'nucleo/inc/partes.html', 'partes': []}
        with mock.patch.object(aplicaciones.inicio, 'TARJETAS', [lambda p: None, lambda p: tarjeta], create=True):
            r = self.abre('/')
        self.assertEqual(r.context['tarjetas_inicio'], [tarjeta])
        self.assertTemplateUsed(r, 'nucleo/inc/partes.html')

    def test_una_tarjeta_basta_para_no_salir_en_blanco(self):
        self.cuenta('view_aplicacion')
        tarjeta = {'plantilla': 'nucleo/inc/partes.html'}
        with mock.patch.object(aplicaciones.inicio, 'TARJETAS', [lambda p: tarjeta], create=True):
            self.assertFalse(self.abre('/').context['nada_que_ver'])
        self.assertTrue(self.abre('/').context['nada_que_ver'])


class Rendimiento(ConsultasFijas):
    def test_inicio_no_crece(self):
        d = self.d

        def crea(desde, hasta):
            for i in range(desde, hasta):
                EquipoDescubierto.objects.create(mac=f'00:00:5e:00:53:{i + 1:02x}', fuente='escaner')
                s = Software.objects.create(nombre=f'Programa {i}', version='1', fin_soporte=dias(-i - 1))
                m = Maquina.objects.create(nombre=f'garantia-{i}', tipo='fisica', fin_garantia=dias(i))
                SoftwareInstalado.objects.create(maquina=m, software=s)
                SoftwareInstalado.objects.create(maquina=d.pc, software=s)
                p = Periferico.objects.create(tipo=d.monitor.tipo, num_serie=f'REND-{i}', fin_garantia=dias(i))
                Prestamo.objects.create(periferico=p, persona=d.lucia, desde=dias(-30), devolucion_prevista=dias(-1))
                LineaMovil.objects.create(numero=numero(200 + i), iccid=iccid(200 + i), fin_permanencia=dias(i))
                web(d.ip_vm, 20000 + i)
        self.no_crecen(['/'], crea)
        lineas = {p['texto']: p['n'] for p in self.abre('/').context['pendientes']}
        n = 2 * self.N
        self.assertEqual((lineas[DESCUBIERTOS], lineas[SIN_SOPORTE], lineas[GARANTIAS_MAQUINAS],
                          lineas[GARANTIAS_PERIFERICOS], lineas[PRESTAMOS_VENCIDOS], lineas[LINEAS_POR_RENOVAR],
                          lineas[APPS_ENCONTRADAS]),
                         (n, n, n, n, n, n, n))
