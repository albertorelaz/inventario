"""
Pruebas de los rangos:
- un rango no puede tocar ni abarcar un subsegmento de su segmento (como si cruzara dos), en el modelo, en el
  formulario y al importar; dentro del subsegmento o fuera de todos, sí; lo de otro VRF no cuenta;
- el servidor DHCP (una máquina, SET_NULL): formulario (sin las retiradas, cuando las haya), ficha, columna, filtro
  oculto (el «Relacionado» de la máquina), plantilla por el nombre de la máquina y exportación, con la hoja después de
  las de máquinas;
- los rangos de los datos de ejemplo cumplen esa regla;
- lo que sale solo al exportar (Direcciones, Segmento y Ocupación (%)), sin una consulta por fila.
Las columnas se buscan por su título y solo se suben las que hacen falta.
"""
import io
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.db.models import Q
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook

from importacion.plantillas import por_clave, todas
from importacion.reglas import orden
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.models import Ajustes
from nucleo.pruebas import inet, red

from . import tests_importar_ips as ips       # por el módulo: con su clase aquí, se volverían a pasar sus pruebas
from .models import Rango, Segmento
from .tests_vrf import con_vrf


def rango(desde, hasta, mascara=16, **campos):
    return Rango(inicio=inet(f'{desde}/{mascara}'), fin=inet(f'{hasta}/{mascara}'), uso='reservado', **campos)


def errores(r):
    try:
        r.full_clean()
    except ValidationError as e:
        return e.messages
    return []


class PisaUnSubsegmento(ips.ConImportar):
    """Con 10.99.0.0/16, su 10.99.1.0/24 (con una /25 dentro) y una 10.99.2.0/24 de otro VRF."""

    def setUp(self):
        super().setUp()
        Segmento.objects.create(red=red('10.99.0.0/16'))
        Segmento.objects.create(red=red('10.99.1.0/24'))
        Segmento.objects.create(red=red('10.99.1.128/25'))
        Segmento.objects.create(red=red('10.99.2.0/24'), vrf=self.d.vrf)

    def test_toca_o_abarca(self):
        pisa = 'El rango pisa el segmento 10.99.1.0/24: escríbelo dentro de él o fuera.'
        self.assertEqual(errores(rango('10.99.0.250', '10.99.1.10')), [pisa])          # lo toca
        self.assertEqual(errores(rango('10.99.0.250', '10.99.2.10')), [pisa])          # lo abarca entero
        # dentro de la /24, pero tocando la /25 que tiene dentro: se nombra esa
        self.assertEqual(errores(rango('10.99.1.100', '10.99.1.130', 24)),
                         ['El rango pisa el segmento 10.99.1.128/25: escríbelo dentro de él o fuera.'])

    def test_dentro_o_fuera(self):
        self.assertEqual(errores(rango('10.99.1.20', '10.99.1.50', 24)), [])           # dentro del subsegmento
        self.assertEqual(errores(rango('10.99.1.130', '10.99.1.140', 25)), [])         # dentro del de dentro
        self.assertEqual(errores(rango('10.99.5.1', '10.99.5.50')), [])                 # fuera de todos
        # la 10.99.2.0/24 es de otro VRF: en la tabla global, el rango es de la /16
        self.assertEqual(errores(rango('10.99.2.1', '10.99.2.20')), [])
        # y lo de antes sigue igual: cruzar dos segmentos, o no estar en ninguno
        self.assertEqual(errores(rango('10.99.1.20', '10.99.3.10', 24)),
                         ['El rango cruza dos segmentos: empieza en 10.99.1.0/24 y acaba fuera de él.'])
        self.assertEqual(errores(rango('10.98.0.1', '10.98.0.9')),
                         ['El rango no está dentro de ningún segmento: da de alta antes su segmento.'])

    def test_en_el_formulario_y_al_importar(self):
        r = self.client.post(url_de(Rango, 'nuevo'), {'inicio': '10.99.0.250', 'fin': '10.99.1.10', 'uso': 'reservado'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'El rango pisa el segmento 10.99.1.0/24: escríbelo dentro de él o fuera.')
        _, analisis = self.comprueba({'Rangos de IPs': [['Primera dirección *', 'Última dirección *', 'Uso *'],
                                                        ['10.99.0.250', '10.99.2.10', 'Reservado'],
                                                        ['10.99.5.1', '10.99.5.50', 'Reservado']]})
        filas = self.filas(analisis, 'Rangos de IPs')
        self.assertEqual([f.estado for f in filas], ['error', 'nueva'])
        self.assertIn('El rango pisa el segmento 10.99.1.0/24: escríbelo dentro de él o fuera.', filas[0].errores)


class ServidorDHCP(ips.ConImportar):
    def setUp(self):
        super().setUp()
        self.fw = Maquina.objects.create(nombre='fw-dhcp', categoria=self.d.categorias['Firewall'])
        self.rango = self.d.dhcp
        self.rango.servidor_dhcp = self.fw
        self.rango.save()

    def test_formulario_y_ficha(self):
        r = self.abre(url_de(Rango, 'nuevo'))
        self.assertIn('servidor_dhcp', r.context['form'].fields)
        r = self.client.post(url_de(Rango, 'nuevo'), {'inicio': '10.20.1.200', 'fin': '10.20.1.220', 'uso': 'dhcp',
                                                      'servidor_dhcp': self.d.esxi.pk})
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000])
        nuevo = Rango.objects.get(inicio__host_es='10.20.1.200')
        self.assertEqual(nuevo.servidor_dhcp, self.d.esxi)
        r = self.abre(nuevo.get_absolute_url())
        fila = next(c for c in r.context['campos'] if c['campo'] == 'servidor_dhcp')
        self.assertEqual((str(fila['etiqueta']), fila['vacio']), ('Servidor DHCP', False))
        self.assertIn(self.d.esxi.get_absolute_url(), str(fila['valor']))
        # y en su historial
        evento = modelo_eventos(Rango).objects.filter(pgh_obj_id=nuevo.pk).latest('pgh_id')
        self.assertEqual(evento.servidor_dhcp_id, self.d.esxi.pk)

    def test_sin_las_maquinas_retiradas(self):
        # Maquina aún no dice cuáles están retiradas (b-maq): con su RETIRADOS, el desplegable no las ofrece
        self.fw.estado = 'retirandose'
        self.fw.save()
        with mock.patch.object(Maquina, 'RETIRADOS', Q(estado='retirandose'), create=True):
            r = self.abre(url_de(Rango, 'nuevo'))
            self.assertNotIn(self.fw, r.context['form'].fields['servidor_dhcp'].queryset)
            self.assertIn(self.d.esxi, r.context['form'].fields['servidor_dhcp'].queryset)
            # la que ya tiene un rango se le sigue ofreciendo, con el aviso
            campo = self.abre(url_de(Rango, 'editar', self.rango.pk)).context['form'].fields['servidor_dhcp']
            self.assertIn(self.fw, campo.queryset)
            self.assertIn('«fw-dhcp» está retirada', campo.help_text)

    def test_lista_columna_y_filtro(self):
        otro = Rango.objects.create(inicio=inet('10.20.1.200/23'), fin=inet('10.20.1.220/23'), uso='reservado')
        r = self.abre(url_de(Rango, 'lista'))
        self.assertContains(r, 'Servidor DHCP')
        self.assertContains(r, f'<a href="{self.fw.get_absolute_url()}">fw-dhcp</a>')
        self.abre(url_de(Rango, 'lista') + '?sort=servidor_dhcp')
        r = self.abre(url_de(Rango, 'lista') + f'?servidor_dhcp={self.fw.pk}')
        self.assertEqual([x.record for x in r.context['table'].page.object_list], [self.rango])
        self.assertNotIn(otro, [x.record for x in r.context['table'].page.object_list])
        self.assertContains(r, 'Servidor DHCP: fw-dhcp')
        # el «Relacionado» de la ficha de la máquina lleva ahí
        relacionado = next(x for x in self.abre(self.fw.get_absolute_url()).context['relacionados']
                           if x['url'] and 'servidor_dhcp' in x['url'])
        self.assertEqual((relacionado['texto'], relacionado['n']), ('Rangos de IPs (servidor DHCP)', 1))
        self.assertTrue(relacionado['url'].endswith(f'?servidor_dhcp={self.fw.pk}'))
        # desde ahí, «Añadir» lo trae puesto
        r = self.abre(url_de(Rango, 'nuevo') + f'?servidor_dhcp={self.fw.pk}')
        self.assertEqual(str(r.context['form']['servidor_dhcp'].value()), str(self.fw.pk))

    def test_borrar_la_maquina_lo_deja_vacio(self):
        self.fw.delete()
        self.assertIsNone(Rango.objects.get(pk=self.rango.pk).servidor_dhcp)

    def test_plantilla_exportacion_e_importacion(self):
        columna = next(c for c in por_clave('rangos-de-ips').columnas if c.campo == 'servidor_dhcp')
        self.assertEqual((columna.titulo, columna.lista, columna.obligatoria),
                         ('Servidor DHCP', 'objetos:maquinas.Maquina', False))
        # exportado, por el nombre de la máquina; vuelto a importar, ya está
        r = self.abre(url_de(Rango, 'exportar') + '?formato=xlsx')
        hoja = load_workbook(io.BytesIO(r.content))['Rangos de IPs']
        cabeceras = [c.value for c in hoja[1]]
        servidores = [fila[cabeceras.index('Servidor DHCP')] for fila in hoja.iter_rows(min_row=2, values_only=True)]
        self.assertEqual(servidores, ['fw-dhcp'])
        importacion, analisis = self.comprueba(contenido=r.content)
        self.assertEqual([f.estado for f in self.filas(analisis, 'Rangos de IPs')], ['existe'])
        # uno nuevo, con su servidor por el nombre (sin mirar mayúsculas); uno que no existe es un error
        importacion, analisis = self.comprueba({'Rangos de IPs': [
            ['Primera dirección *', 'Última dirección *', 'Uso *', 'Servidor DHCP'],
            ['10.20.1.200', '10.20.1.220', 'DHCP dinámico', 'ESXI01'], ['10.20.1.100', '10.20.1.110', 'Reservado', 'no-existe']]})
        filas = self.filas(analisis, 'Rangos de IPs')
        self.assertEqual([f.estado for f in filas], ['nueva', 'error'])
        self.assertEqual(filas[1].errores, ['Servidor DHCP: no existe «no-existe» (máquinas)'])

    def test_una_maquina_del_mismo_libro(self):
        claves = orden()
        maquinas = [p.clave for p in todas() if p.modelo == 'maquinas.Maquina']
        self.assertGreater(claves.index('rangos-de-ips'), max(claves.index(c) for c in maquinas))
        importacion, analisis = self.comprueba({
            'Rangos de IPs': [['Primera dirección *', 'Última dirección *', 'Uso *', 'Servidor DHCP'],
                              ['10.20.1.200', '10.20.1.220', 'DHCP dinámico', 'FW-NUEVO']],
            'Firewall': [['Nombre *'], ['FW-NUEVO']]})
        self.assertEqual([(h.titulo, f.estado) for h in analisis.hojas for f in h.filas],
                         [('Firewall', 'nueva'), ('Rangos de IPs', 'nueva')])
        self.assertEqual(self.importa(importacion)['creadas'], 2)
        self.assertEqual(Rango.objects.get(inicio__host_es='10.20.1.200').servidor_dhcp.nombre, 'FW-NUEVO')


class Exportar(TestCase):
    """Direcciones, Segmento y Ocupación (%) solo salen al exportar (SOLO_EXPORTACION): para_exportar los calcula
    para todos a la vez."""

    @classmethod
    def setUpTestData(cls):
        cls.segmento = Segmento.objects.create(red=red('10.40.0.0/24'))
        cls.rangos = [Rango.objects.create(inicio=inet(f'10.40.0.{n * 10 + 1}/24'), fin=inet(f'10.40.0.{n * 10 + 4}/24'),
                                           uso='reservado') for n in range(3)]
        from .models import DireccionIP
        DireccionIP.objects.create(direccion=inet('10.40.0.2/24'))

    def leidos(self, objetos):
        return [(r.tamano, r.segmento(), r.ocupacion()) for r in objetos]

    def test_las_columnas(self):
        self.assertEqual([t for t, _ in Rango.SOLO_EXPORTACION], ['Direcciones', 'Segmento', 'Ocupación (%)'])
        esperado = [(4, self.segmento, 25), (4, self.segmento, 0), (4, self.segmento, 0)]
        todos = Rango.objects.order_by('inicio')
        self.assertEqual(self.leidos(Rango.para_exportar(todos)), esperado)
        self.assertEqual(self.leidos(todos), esperado)              # lo mismo fila a fila

    def test_sin_una_consulta_por_fila(self):
        def consultas():
            objetos = Rango.para_exportar(Rango.objects.all()).select_related('vrf', 'servidor_dhcp')
            with CaptureQueriesContext(connection) as c:
                self.leidos(objetos)
            return len(c)

        Ajustes.actuales()          # la primera vez se crean
        pocas = consultas()
        for n in range(3, 20):
            Rango.objects.create(inicio=inet(f'10.40.0.{n * 10 + 1}/24'), fin=inet(f'10.40.0.{n * 10 + 4}/24'),
                                 uso='dhcp')
        self.assertEqual(consultas(), pocas)
        self.assertLessEqual(pocas, 5)          # los rangos, sus segmentos, sus IPs, Ajustes y lo que ha respondido


class ConLosDatosDeEjemplo(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('datos_de_ejemplo', stdout=io.StringIO())

    def test_sus_rangos_no_tocan_un_subsegmento(self):
        self.assertEqual({str(r): errores(r) for r in Rango.objects.all()}, {str(r): [] for r in Rango.objects.all()})
        self.assertEqual(Rango.objects.get(descripcion='DHCP de los puestos').servidor_dhcp.nombre, 'fw01')
