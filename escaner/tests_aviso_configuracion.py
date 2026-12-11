"""
Los avisos de configuración de la lectura periódica (snmp/ronda.que_corregir): un error que no es de la red sino de la
configuración (el perfil, sus claves, el certificado del cortafuegos) no se arregla solo en la ronda siguiente. Se
guarda así en su LecturaSNMP (configuracion y corregir) y sale como «Aviso de configuración», con lo que hay que
corregir, distinto de los errores: en Lecturas SNMP (con su filtro), en lo exportado, en la ficha de la máquina y en la
del perfil. Con las consultas de cada página fijas. Los equipos, los perfiles y las IPs son inventados.
"""
import csv
import io
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from descubrimiento.models import PerfilAcceso
from maquinas.models import CategoriaMaquina, Maquina
from nucleo.pruebas import ConsultasFijas

from . import api_panos
from .models import LecturaSNMP
from .snmp import cliente, ronda
from .snmp.cliente import ErrorSNMP
from .tests_ronda import CLAVE, NO_RESPONDE, ConEquipos, una_lectura
from .tests_ronda_api import ConCortafuegos, LectorAPI

# lo que dice el cliente de SNMP cuando la clave de cifrado de SNMP v3 no es la del equipo
CIFRADO_MALO = ErrorSNMP(next(t for t, c in cliente.CORREGIR.items() if c == 'revisa la clave de cifrado del perfil'))


class EnLaRonda(ConEquipos):
    def test_se_guarda_con_lo_que_hay_que_corregir(self):
        _, equipos = self.ronda({'sw-core': CIFRADO_MALO, 'sw-planta1': ErrorSNMP(NO_RESPONDE)},
                                maquinas=[self.core, self.planta])
        core = LecturaSNMP.objects.get(maquina=self.core)
        self.assertEqual((core.error, core.configuracion, core.corregir, core.estado, core.texto_estado()),
                         ('La clave de cifrado no es esa.', True, 'revisa la clave de cifrado del perfil', 'aviso',
                          'Aviso de configuración'))
        # en la línea de la orden, también
        self.assertEqual(equipos['sw-core'].texto(), 'sw-core (sw-core): La clave de cifrado no es esa. Qué corregir: '
                                                     'revisa la clave de cifrado del perfil.')
        # uno que no responde es un error, no un aviso
        planta = LecturaSNMP.objects.get(maquina=self.planta)
        self.assertEqual((planta.configuracion, planta.corregir, planta.estado), (False, '', 'error'))
        # y la siguiente buena lo quita
        self.ronda({'sw-core': una_lectura('sw-core', software=())}, maquinas=[self.core])
        core.refresh_from_db()
        self.assertEqual((core.error, core.configuracion, core.corregir, core.estado), ('', False, '', 'bien'))

    def test_cada_credencial_de_snmp_v3_dice_la_suya(self):
        for texto, corregir in cliente.CORREGIR.items():
            with self.subTest(texto=texto):
                self.ronda({'sw-core': ErrorSNMP(texto)}, maquinas=[self.core])
                lec = LecturaSNMP.objects.get(maquina=self.core)
                self.assertEqual((lec.configuracion, lec.corregir), (True, corregir))
                self.assertTrue(corregir.startswith('revisa '))

    def test_los_de_antes_de_leer(self):
        # sin perfil, sin la clave del servidor, con las claves guardadas con otra o un perfil que no vale
        casos = [({'perfil': None}, ronda.SIN_PERFIL), ({'clave': ''}, ronda.CLAVE_DEL_SERVIDOR),
                 ({'clave': 'otra-clave-del-servidor-para-las-pruebas-2'}, ronda.CLAVES_DEL_PERFIL)]
        for cambio, corregir in casos:
            with self.subTest(cambio=cambio):
                perfil = None if 'perfil' in cambio else self.perfil
                with mock.patch.object(ronda, 'perfil_de', lambda m: perfil), \
                        override_settings(INVENTARIO_CLAVE_CIFRADO=cambio.get('clave', CLAVE)):
                    lector, _ = self.ronda({}, maquinas=[self.core])
                self.assertEqual(lector.pedidos, {})
                lec = LecturaSNMP.objects.get(maquina=self.core)
                self.assertEqual((lec.configuracion, lec.corregir), (True, corregir))
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(comunidad='')
        self.perfil.refresh_from_db()
        self.ronda({}, maquinas=[self.core])
        lec = LecturaSNMP.objects.get(maquina=self.core)
        self.assertEqual((lec.configuracion, lec.corregir), (True, ronda.PERFIL))

    def test_un_fallo_al_guardar_no_es_de_la_configuracion(self):
        with mock.patch.object(ronda, 'aplica_lectura', side_effect=RuntimeError('sin sitio')):
            self.ronda({'srv-ficheros': una_lectura()}, maquinas=[self.srv])
        lec = LecturaSNMP.objects.get(maquina=self.srv)
        self.assertTrue(lec.error.startswith('Se ha leído, pero no se ha podido guardar'))
        self.assertEqual((lec.configuracion, lec.corregir), (False, ''))


class ConElCodigoDeAntes(ConEquipos):
    """El código de antes con la base de después (actualizar.sh pasa las migraciones con los contenedores de antes en
    marcha; o se vuelve a las imágenes de antes sin la copia) guarda la lectura de un equipo nuevo sin los campos que no
    conoce: configuracion y corregir (migración 0007), puertas_sin_cambiar (0008), enruta (0010) y software_leido
    (0011). La base les pone su valor (db_default; a enruta y a software_leido, que pueden ser nulos, ninguno: no se
    sabe); sin él, no la deja guardar y la ronda entera se cae en ese equipo, en cada ronda."""
    NUEVOS = ('configuracion', 'corregir', 'puertas_sin_cambiar', 'enruta', 'software_leido')

    def test_guarda_una_lectura_sin_los_campos_que_no_conoce(self):
        campos = [f for f in LecturaSNMP._meta.concrete_fields if not f.primary_key and f.name not in self.NUEVOS]
        # como la guarda Model.save() del código de antes: un INSERT con sus campos, sin los nuevos
        LecturaSNMP.objects._insert([LecturaSNMP(maquina=self.core, ultima=self.ahora)], fields=campos)
        lec = LecturaSNMP.objects.get(maquina=self.core)
        self.assertEqual((lec.configuracion, lec.corregir, lec.puertas_sin_cambiar, lec.enruta, lec.software_leido,
                          lec.estado), (False, '', [], None, None, 'bien'))


class ElCortafuegos(ConCortafuegos):
    def test_su_certificado_y_su_clave(self):
        for error, corregir in (
                (api_panos.ErrorAPI('el certificado que presenta no es el de la huella del perfil', huella='AB',
                                    certificado=api_panos.CERTIFICADO_OTRO),
                 'compara la huella que presenta con la de su consola y, solo si es la suya, cámbiala o añádela en '
                 'el perfil (Editar)'),
                (api_panos.ErrorAPI('no se puede comprobar su certificado', huella='AB',
                                    certificado=api_panos.CERTIFICADO_SIN_COMPROBAR),
                 'compara la huella que presenta con la de su consola y, solo si es la suya, cópiala en el perfil '
                 '(Editar)'),
                (api_panos.ErrorAPI(api_panos.CLAVE_NO_VALE), 'obtén otra clave de API para el perfil o escríbela '
                                                              'otra vez'),
                (api_panos.ErrorAPI('responde HTTP 500'), '')):
            with self.subTest(corregir=corregir):
                _, _, equipos = self.ronda(lector_api=LectorAPI(error), maquinas=[self.fw])
                lec = LecturaSNMP.objects.get(maquina=self.fw)
                self.assertEqual((lec.configuracion, lec.corregir), (bool(corregir), corregir))
                self.assertEqual(equipos['fw-sede'].configuracion, bool(corregir))

    def test_sin_huella_fuera_de_su_ip_de_dentro(self):
        # el perfil sin huella y la máquina sin IP principal (probar.donde_api): no se le manda nada, y se dice qué
        # corregir, como los demás de antes de leer
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(huella_tls='')
        _, lector_api, equipos = self.ronda(maquinas=[Maquina.objects.get(pk=self.fw.pk)])
        self.assertEqual(lector_api.llamadas, [])
        lec = LecturaSNMP.objects.get(maquina=self.fw)
        self.assertEqual((lec.configuracion, lec.corregir, lec.estado), (True, ronda.DONDE_API, 'aviso'))
        self.assertTrue(lec.error.startswith('No tiene IP principal y el perfil no tiene la huella de su certificado'))
        self.assertTrue(equipos['fw-sede'].texto().endswith(f' Qué corregir: {ronda.DONDE_API}.'))


class LasPaginas(ConsultasFijas):
    def setUp(self):
        super().setUp()
        self.ahora = timezone.now()
        Maquina.objects.filter(pk__in=[self.d.esxi.pk, self.d.pc.pk]).update(perfil_de_acceso=self.d.perfil)
        self.bien = LecturaSNMP.objects.create(maquina=self.d.esxi, perfil=self.d.perfil, ultima=self.ahora,
                                               ultima_buena=self.ahora, puertos=4)
        self.error = LecturaSNMP.objects.create(maquina=self.d.pc, perfil=self.d.perfil, ultima=self.ahora,
                                                error='No responde: ¿la IP, el puerto, la comunidad o un firewall?')
        self.sw = Maquina.objects.create(nombre='sw-aviso', categoria=CategoriaMaquina.objects.get(nombre='Switch'),
                                         perfil_de_acceso=self.d.perfil)
        self.aviso = LecturaSNMP.objects.create(maquina=self.sw, perfil=self.d.perfil, ultima=self.ahora,
                                                error='La clave de cifrado no es esa.', configuracion=True,
                                                corregir='revisa la clave de cifrado del perfil')

    def test_la_lista_y_sus_filtros(self):
        url = reverse('escaner:lecturas_snmp')
        r = self.abre(url)
        self.assertEqual((r.context['n'], r.context['n_con_error'], r.context['n_con_aviso']), (3, 1, 1))
        self.assertContains(r, 'Con error <b class="ms-1">1</b>', html=False)
        self.assertContains(r, 'Aviso de configuración <b class="ms-1">1</b>', html=False)
        self.assertContains(r, '<span class="badge bg-orange-lt">Aviso de configuración</span>', html=True)
        self.assertContains(r, 'Qué corregir: <b>revisa la clave de cifrado del perfil</b>.', html=False)
        # «Con error», sin los avisos; «Aviso de configuración», solo ellos
        self.assertEqual([lec.maquina for lec in self.abre(url + '?error=1').context['lecturas']], [self.d.pc])
        r = self.abre(url + '?aviso=1')
        self.assertEqual([lec.maquina for lec in r.context['lecturas']], [self.sw])
        self.assertTrue(r.context['con_aviso'])
        self.assertContains(r, reverse('escaner:lecturas_snmp_exportar') + '?aviso=1&amp;formato=csv')
        # con el perfil: las cuentas, las suyas
        LecturaSNMP.objects.filter(pk=self.aviso.pk).update(perfil=None)
        r = self.abre(url + f'?perfil={self.d.perfil.pk}&aviso=1')
        self.assertEqual((r.context['lecturas'], r.context['n_con_aviso'], r.context['n_con_error']), ([], 0, 1))
        self.assertContains(r, 'Ningún equipo tiene un aviso de configuración.')

    def test_la_descarga(self):
        url = reverse('escaner:lecturas_snmp_exportar')
        filas = list(csv.reader(io.StringIO(self.abre(url + '?formato=csv').content.decode('utf-8-sig')),
                                delimiter=';'))
        self.assertEqual(filas[0], ['Equipo', 'Perfil de acceso', 'Última lectura', 'Última buena', 'Estado', 'Error',
                                    'Qué corregir', 'Segundos', 'Puertos', 'MACs', 'Vecinos', 'ARP', 'Software',
                                    'Software leído', 'Cómo', 'Direcciones', 'Puerta de enlace sin cambiar'])
        por_equipo = {f[0]: f for f in filas[1:]}
        self.assertEqual(por_equipo['sw-aviso'][4:7], ['Aviso de configuración', 'La clave de cifrado no es esa.',
                                                       'revisa la clave de cifrado del perfil'])
        self.assertEqual(por_equipo[str(self.d.pc)][4:7], ['Error', self.error.error, ''])
        self.assertEqual(por_equipo[str(self.d.esxi)][4:7], ['Bien', '', ''])
        filas = list(csv.reader(io.StringIO(self.abre(url + '?formato=csv&aviso=1').content.decode('utf-8-sig')),
                                delimiter=';'))
        self.assertEqual([f[0] for f in filas[1:]], ['sw-aviso'])

    def test_la_ficha_de_la_maquina_y_la_del_perfil(self):
        r = self.abre(self.sw.get_absolute_url())
        self.assertContains(r, 'Lectura periódica')
        self.assertContains(r, '<span class="badge bg-orange-lt">Aviso de configuración</span>', html=True)
        self.assertContains(r, 'Qué corregir: <b>revisa la clave de cifrado del perfil</b>.', html=False)
        self.assertContains(r, 'La clave de cifrado no es esa.')
        # un error de la red, sin «Aviso de configuración»
        r = self.abre(self.d.pc.get_absolute_url())
        self.assertContains(r, '<span class="text-danger text-break">No responde: ¿la IP, el puerto, la comunidad o '
                               'un firewall?</span>', html=True)
        self.assertNotContains(r, 'Aviso de configuración')
        r = self.abre(self.d.perfil.get_absolute_url())
        self.assertContains(r, 'Qué corregir: <b>revisa la clave de cifrado del perfil</b>.', html=False)
        self.assertContains(r, 'No responde: ¿la IP')

    def test_sin_la_clave_del_servidor_con_el_servidor_ya_con_ella(self):
        """Un «Falta la clave de cifrado del servidor» de una lectura sin ella, con el servidor (la web) ya con la
        clave: qué corregir es esperar a la siguiente lectura, no poner la clave (otra dejaría sin leer lo cifrado con
        la de ahora), en todas partes; en la ficha del perfil, junto a que el error es de antes. Sin la clave en el
        servidor, ponerla."""
        from descubrimiento import cifrado
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            sin_clave = cifrado.problema()
        LecturaSNMP.objects.filter(pk=self.aviso.pk).update(error=sin_clave, corregir=ronda.CLAVE_DEL_SERVIDOR)
        paginas = [reverse('escaner:lecturas_snmp'), self.sw.get_absolute_url(), self.d.perfil.get_absolute_url()]
        exportar = reverse('escaner:lecturas_snmp_exportar') + '?formato=csv&aviso=1'
        for clave, corregir, otro in ((CLAVE, LecturaSNMP.CLAVE_YA_PUESTA, ronda.CLAVE_DEL_SERVIDOR),
                                      ('', ronda.CLAVE_DEL_SERVIDOR, LecturaSNMP.CLAVE_YA_PUESTA)):
            with override_settings(INVENTARIO_CLAVE_CIFRADO=clave):
                for url in paginas:
                    with self.subTest(clave=bool(clave), url=url):
                        r = self.abre(url)
                        self.assertContains(r, f'Qué corregir: <b>{corregir}</b>.', count=1, html=False)
                        self.assertNotContains(r, otro)
                        if url == self.d.perfil.get_absolute_url():
                            self.assertContains(r, 'El servidor ya tiene la clave: este error es de una lectura sin '
                                                   'ella', count=1 if clave else 0)
                filas = list(csv.reader(io.StringIO(self.abre(exportar).content.decode('utf-8-sig')), delimiter=';'))
                self.assertEqual([f[6] for f in filas[1:]], [corregir])

    def test_las_consultas_no_crecen(self):
        categoria = CategoriaMaquina.objects.get(nombre='Switch')

        def crea(desde, hasta):
            for n in range(desde, hasta):
                m = Maquina.objects.create(nombre=f'sw-{n:02d}', categoria=categoria, perfil_de_acceso=self.d.perfil)
                # uno bien, uno con error y uno con un aviso de configuración, por turnos
                error = ('', 'No responde.', 'La clave de cifrado no es esa.')[n % 3]
                LecturaSNMP.objects.create(maquina=m, perfil=self.d.perfil, ultima=self.ahora, error=error,
                                           configuracion=n % 3 == 2,
                                           corregir='revisa la clave de cifrado del perfil' if n % 3 == 2 else '')

        lista, exportar = reverse('escaner:lecturas_snmp'), reverse('escaner:lecturas_snmp_exportar')
        self.no_crecen([lista, lista + '?error=1', lista + '?aviso=1', exportar + '?formato=csv',
                        exportar + '?formato=csv&aviso=1', self.d.perfil.get_absolute_url()], crea, n=6)

    def test_la_ficha_con_un_aviso_no_hace_mas_consultas(self):
        # la ficha de la máquina, las mismas con su lectura bien, con un error o con un aviso de configuración
        cuantas = {}
        for error, configuracion in (('', False), ('No responde.', False), ('La clave de cifrado no es esa.', True)):
            LecturaSNMP.objects.filter(pk=self.aviso.pk).update(error=error, configuracion=configuracion)
            cuantas[error] = self.consultas(self.sw.get_absolute_url())
        self.assertEqual(len(set(cuantas.values())), 1, cuantas)
