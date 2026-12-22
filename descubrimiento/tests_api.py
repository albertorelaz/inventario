"""
Los perfiles de la API XML de un cortafuegos (TipoPerfil.PANOS, escaner/api_panos.py):

- el perfil: su clave de API, cifrada con la clave del servidor y que solo se escribe (como la comunidad: ni en la
  ficha, la lista, el historial, el formulario ni lo exportado), la huella SHA-256 del certificado (escrita de
  cualquier forma; la que no lo es, error), el puerto y la espera de la API al pasar de SNMP a la API (y al revés) y lo
  que deja de usarse, que se borra;
- «Probar» por la API (lee sin guardar nada y dice cuántas direcciones propias y entradas ARP tiene; si el certificado
  no se acepta, enseña su huella) y la ficha con los cortafuegos que se leen con él y su lectura;
- «Obtener la clave de API»: solo la administración, solo con su token CSRF, a un cortafuegos del perfil; guarda solo
  la clave, cifrada; la contraseña no se guarda ni sale en la página, el registro, el historial o el informe de un
  error;
- la migración, con perfiles y lecturas de antes, y la fuente «API: tabla ARP» de ida y vuelta en el Excel de todo el
  inventario.

Sin red: el cliente de la API, de mentira (escaner/tests_api_panos.lectura_de_mentira). La clave del servidor, con
override_settings (nunca la del entorno). Nombres, IPs, MACs y claves, inventados.
"""
import io
from unittest import mock

from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from pghistory.models import Events

from escaner import api_panos
from escaner.models import LecturaSNMP
from escaner.tests_api_panos import CLAVE as CLAVE_API
from escaner.tests_api_panos import lectura_de_mentira
from importacion import proceso
from importacion import tests as pruebas_importar
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.models import Ajustes, tal_cual
from nucleo.pruebas import PruebaWeb

from . import probar
from .comprobaciones import perfiles_con_claves_ilegibles
from .models import EquipoDescubierto, PerfilAcceso
from .tests_perfiles import CLAVE, COMUNIDAD, OTRA, ConPerfiles
from .tests_plantilla import COMPLETA, HOJA, fila

HUELLA = ':'.join(f'{n:02X}' for n in range(32))
CONTRASENA = 'contrasena-de-la-cuenta-9'
NUEVA = 'LUFRPT-clave-recien-generada-de-pruebas=='


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class PerfilDeAPI(ConPerfiles):
    def api(self, **datos):
        r = self.alta(**{'nombre': 'Cortafuegos', 'tipo': 'panos', 'nueva_clave_api': CLAVE_API,
                         'huella_tls': HUELLA.replace(':', '').lower(), **datos})
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        return PerfilAcceso.objects.get(nombre='Cortafuegos')

    def test_alta_con_la_clave_cifrada_y_lo_de_la_api(self):
        perfil = self.api()
        self.assertTrue(perfil.es_api)
        self.assertNotIn(CLAVE_API, perfil.clave_api)
        self.assertEqual(perfil.lee('clave_api'), CLAVE_API)
        self.assertIsNotNone(perfil.clave_api_escrita)
        # la huella, como la enseñan los navegadores; el puerto y la espera de serie de SNMP pasan a los de la API
        self.assertEqual((perfil.huella_tls, perfil.puerto, perfil.espera, perfil.reintentos), (HUELLA, 443, 10, 1))
        acceso = perfil.acceso_api()
        self.assertEqual((acceso.clave, acceso.puerto, acceso.huella, acceso.espera), (CLAVE_API, 443, HUELLA, 10.0))
        self.assertEqual(perfil.estado_claves(), ('Guardadas', 'green'))
        self.assertEqual(perfil.usuario, '')

    def test_la_clave_pegada_con_espacios_alrededor(self):
        perfil = self.api(nueva_clave_api=f'  {CLAVE_API}\n')
        self.assertEqual(perfil.lee('clave_api'), CLAVE_API)
        r = self.editar(perfil, nueva_clave_api='dos trozos')
        self.assertEqual(r.context['form'].errors['nueva_clave_api'],
                         ['Una clave de API no lleva espacios ni otros caracteres que no se ven: cópiala otra vez.'])
        self.assertNotContains(r, 'dos trozos')

    def test_un_puerto_o_una_espera_escritos_se_quedan(self):
        perfil = self.api(puerto='8443', espera='20')
        self.assertEqual((perfil.puerto, perfil.espera), (8443, 20))

    def test_la_clave_no_sale_en_ninguna_pagina(self):
        perfil = self.api()
        for url in (url_de(PerfilAcceso, 'lista'), perfil.get_absolute_url(), url_de(PerfilAcceso, 'historial',
                                                                                     perfil.pk),
                    url_de(PerfilAcceso, 'editar', perfil.pk)):
            with self.subTest(url=url):
                html = self.abre(url).content.decode()
                self.assertNotIn(CLAVE_API, html)
                self.assertNotIn(perfil.clave_api, html)
        ficha = self.abre(perfil.get_absolute_url())
        datos = {c['etiqueta']: str(c['valor']) for c in ficha.context['campos']}
        self.assertIn('Guardada el', datos['Clave de API'])
        self.assertIn('solo se escribe', datos['Clave de API'])
        self.assertIn(HUELLA, datos['Huella SHA-256 del certificado'])
        self.assertNotIn('Clave de API (escrita el)', datos)
        self.assertContains(ficha, 'show arp all')
        formulario = self.abre(url_de(PerfilAcceso, 'editar', perfil.pk)).context['form']
        self.assertIn('type="password"', str(formulario['nueva_clave_api']))
        self.assertNotIn('value=', str(formulario['nueva_clave_api']))
        self.assertContains(self.abre(url_de(PerfilAcceso, 'lista')), '>Guardadas</span>')

    def test_ni_en_lo_exportado_ni_en_el_historial(self):
        perfil = self.api()
        texto = self.abre(url_de(PerfilAcceso, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.assertNotIn(CLAVE_API, texto)
        self.assertNotIn(perfil.clave_api, texto)
        self.assertIn('Huella SHA-256 del certificado', texto.splitlines()[0])
        self.assertIn(HUELLA, texto)
        libro = load_workbook(io.BytesIO(self.abre(url_de(PerfilAcceso, 'exportar') + '?formato=xlsx').content))
        celdas = ' '.join(str(c.value) for hoja in libro for f in hoja.iter_rows() for c in f if c.value)
        self.assertNotIn(CLAVE_API, celdas)
        evento = [e for e in Events.objects.all() if e.pgh_obj_model == 'descubrimiento.PerfilAcceso']
        self.assertTrue(evento)
        self.assertNotIn(CLAVE_API, str([e.pgh_data for e in evento]))
        self.assertNotIn(perfil.clave_api, str([e.pgh_data for e in evento]))

    def test_vacia_al_editar_se_queda_la_que_habia(self):
        perfil = self.api()
        guardada = perfil.clave_api
        self.assertEqual(self.editar(perfil, huella_tls=HUELLA).status_code, 302)
        perfil.refresh_from_db()
        self.assertEqual((perfil.clave_api, perfil.puerto, perfil.espera), (guardada, 443, 10))

    def test_con_una_huella_nueva_o_sin_ninguna_la_clave_no_se_queda(self):
        # con una huella nueva (o sin ninguna) la clave iría a otro certificado: sin escribirla otra vez, se borra (y lo
        # dice); se puede volver a obtener con la huella ya guardada. Quitar una de varias, o cambiar el puerto, no
        from django.contrib.messages import get_messages
        otra = ':'.join(['0F'] * 32)
        perfil = self.api()
        r = self.editar(perfil, huella_tls=f'{HUELLA}\n{otra}')
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        perfil.refresh_from_db()
        self.assertEqual((perfil.huellas, perfil.clave_api, perfil.clave_api_escrita), ((HUELLA, otra), '', None))
        self.assertTrue(any('Se ha borrado la clave de API que tenía guardada' in str(m)
                            for m in get_messages(r.wsgi_request)))
        self.abre(perfil.get_absolute_url())        # la página que enseña el aviso (ya no se vuelve a enseñar)
        r = self.editar(perfil, huella_tls=f'{HUELLA}\n{otra}', nueva_clave_api=CLAVE_API)
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        r = self.editar(perfil, huella_tls=otra, puerto='8443')
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        perfil.refresh_from_db()
        self.assertEqual((perfil.huella_tls, perfil.puerto, perfil.lee('clave_api')), (otra, 8443, CLAVE_API))
        self.assertFalse(any('Se ha borrado' in str(m) for m in get_messages(r.wsgi_request)))
        self.assertEqual(self.editar(perfil, huella_tls='').status_code, 302)
        perfil.refresh_from_db()
        self.assertEqual((perfil.huella_tls, perfil.clave_api), ('', ''))

    def test_una_huella_que_no_vale(self):
        r = self.alta(nombre='Cortafuegos', tipo='panos', huella_tls='AB:CD:EF')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].errors['huella_tls'],
                         ['Una huella SHA-256 son 64 cifras hexadecimales (32 pares, con «:» o sin ellos).'])

    def test_la_huella_pegada_de_cualquier_forma_y_varias(self):
        """Como la dan OpenSSL («sha256 Fingerprint=…», 114 caracteres) o «SHA256:…» (102), por el formulario de
        verdad: se guarda como la enseñan los navegadores. Varias, una por línea (un perfil con varios cortafuegos)."""
        otra = ':'.join(['0F'] * 32)
        perfil = self.api(huella_tls=f'sha256 Fingerprint={HUELLA}')
        self.assertEqual(perfil.huella_tls, HUELLA)
        for escrita, guardada in ((f'SHA256:{HUELLA}', HUELLA),
                                  (f'sha256 Fingerprint={HUELLA}\r\n{otra.lower()}\n', f'{HUELLA}\n{otra}'),
                                  (f'{HUELLA}\n{HUELLA.lower()}', HUELLA)):
            with self.subTest(escrita):
                r = self.editar(perfil, huella_tls=escrita)
                self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
                perfil.refresh_from_db()
                self.assertEqual(perfil.huella_tls, guardada)
        self.editar(perfil, huella_tls=f'{HUELLA}\n{otra}')
        perfil.refresh_from_db()
        self.assertEqual(perfil.huellas, (HUELLA, otra))
        self.assertEqual(perfil.acceso_api().huella, f'{HUELLA}\n{otra}')
        # en el formulario, un cuadro de texto sin largo máximo (el navegador no corta lo pegado)
        campo = str(self.abre(url_de(PerfilAcceso, 'editar', perfil.pk)).context['form']['huella_tls'])
        self.assertIn('<textarea', campo)
        self.assertNotIn('maxlength', campo)
        # en la ficha, una por línea
        ficha = self.abre(perfil.get_absolute_url())
        self.assertContains(ficha, f'<code class="text-break">{HUELLA}</code><br><code class="text-break">{otra}'
                                   '</code>', html=True)
        self.assertContains(ficha, 'certificado por sus 2 huellas')
        # una que no vale, dice cuál
        r = self.editar(perfil, huella_tls=f'{HUELLA}\nAB:CD')
        self.assertEqual(r.context['form'].errors['huella_tls'],
                         ['La 2.ª: una huella SHA-256 son 64 cifras hexadecimales (32 pares, con «:» o sin ellos).'])

    def test_de_la_api_a_snmp_se_borran_la_clave_y_la_huella(self):
        perfil = self.api()
        r = self.editar(perfil, tipo='snmp_v2c', nueva_comunidad=COMUNIDAD)
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        perfil.refresh_from_db()
        self.assertEqual((perfil.clave_api, perfil.clave_api_escrita, perfil.huella_tls, perfil.puerto,
                          perfil.espera), ('', None, '', 161, 2))
        self.assertEqual(perfil.lee('comunidad'), COMUNIDAD)

    def test_de_snmp_a_la_api_se_borra_la_comunidad(self):
        perfil = self.v2c()
        r = self.editar(perfil, tipo='panos', nueva_clave_api=CLAVE_API)
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        perfil.refresh_from_db()
        self.assertEqual((perfil.comunidad, perfil.puerto, perfil.espera), ('', 443, 10))
        self.assertEqual(perfil.lee('clave_api'), CLAVE_API)

    def test_sin_clave_faltan_y_con_otra_no_se_leen(self):
        sin = self.api(nombre='Cortafuegos', nueva_clave_api='')
        self.assertEqual(sin.estado_claves(), ('Faltan', 'orange'))
        PerfilAcceso.objects.filter(pk=sin.pk).delete()
        perfil = self.api()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=OTRA):
            (encontrado, texto), = perfiles_con_claves_ilegibles()
            self.assertEqual(encontrado, perfil)
            self.assertEqual(texto, 'No se puede leer la clave de API con la clave de cifrado del servidor '
                                    '(INVENTARIO_CLAVE_CIFRADO): se guardó con otra. Hay que volver a escribirla '
                                    '(Editar).')
            r = self.editar(perfil, comentarios='Sin tocar la clave')
            self.assertEqual(r.context['form'].errors['nueva_clave_api'],
                             ['La que había no se puede leer con la clave de cifrado del servidor (se guardó con '
                              'otra): escríbela otra vez.'])

    def test_el_tipo_se_puede_elegir(self):
        html = str(self.abre(url_de(PerfilAcceso, 'nuevo')).context['form']['tipo'])
        self.assertInHTML('<option value="panos">API XML del cortafuegos (PAN-OS)</option>', html)


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class ConUnCortafuegos(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            cls.perfil = PerfilAcceso(nombre='Cortafuegos', tipo='panos', puerto=443, espera=10, huella_tls=HUELLA)
            cls.perfil.pon('clave_api', CLAVE_API)
            cls.perfil.save()
        cls.fw = Maquina.objects.create(nombre='fw-sede', perfil_de_acceso=cls.perfil)
        Maquina.objects.filter(pk=cls.d.vm.pk).update(perfil_de_acceso=cls.d.perfil)

    def url(self, accion, perfil=None):
        return url_de(PerfilAcceso, accion, (perfil or self.perfil).pk)


class ProbarPorLaAPI(ConUnCortafuegos):
    def prueba(self, **lee):
        lee.setdefault('side_effect', lambda equipo, acceso: lectura_de_mentira(equipo, acceso))
        with mock.patch('descubrimiento.probar.lee_api', **lee) as lee_api:
            r = self.client.post(self.url('probar'), {'maquina': self.fw.pk})
        self.assertEqual(r.status_code, 200)
        return r, lee_api

    def test_lee_las_tres_ordenes_sin_guardar_nada(self):
        antes = Events.objects.count()
        with CaptureQueriesContext(connection) as consultas:
            r, lee_api = self.prueba()
        resultado = r.context['resultado']
        self.assertEqual((resultado.error, resultado.nombre, resultado.modelo, resultado.num_serie, resultado.puertos,
                          resultado.direcciones, resultado.arp),
                         ('', 'fw-sede', 'PA-3220', 'SERIE-PRUEBA-0001', 4, 6, 6))
        for texto in ('Entradas ARP', 'Direcciones propias', 'show arp all', 'No se ha guardado nada'):
            self.assertContains(r, texto)
        # su versión, como por SNMP; la memoria no la dice «show system info»: sin su fila
        self.assertEqual((resultado.version, resultado.memoria_mb), ('11.1.3', 0))
        self.assertContains(r, 'su versión, su memoria (si la dice)')
        self.assertNotContains(r, '<dt class="col-5">Memoria</dt>')
        # por su nombre (no tiene IP), con la clave del perfil, su huella y la espera corta de la API
        equipo, acceso = lee_api.call_args.args
        self.assertEqual((equipo, acceso.clave, acceso.huella, acceso.espera, acceso.reintentos),
                         ('fw-sede', CLAVE_API, HUELLA, float(probar.ESPERA_API), probar.REINTENTOS_API))
        escrituras = [c['sql'] for c in consultas.captured_queries
                      if c['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))
                      and 'django_session' not in c['sql']]
        self.assertEqual(escrituras, [])
        self.assertEqual(Events.objects.count(), antes)
        self.assertNotContains(r, CLAVE_API)

    def test_un_certificado_que_no_se_acepta_dice_su_huella(self):
        otra = ':'.join(['0F'] * 32)
        error = api_panos.ErrorAPI(f'no se puede comprobar su certificado (self-signed certificate). No se le ha '
                                   f'mandado nada. La huella SHA-256 del certificado que presenta es {otra}', otra)
        r, _ = self.prueba(side_effect=error)
        self.assertTrue(r.context['resultado'].error.startswith('fw-sede: No se puede comprobar su certificado'))
        self.assertContains(r, f'<code class="d-block text-break mt-1">{otra}</code>', html=True)

    def test_con_su_plazo_y_sus_zonas(self):
        """Un plazo para la lectura entera (la página nunca se corta, responda como responda) y las zonas leídas."""
        r, lee_api = self.prueba()
        _, acceso = lee_api.call_args.args
        self.assertEqual(acceso.plazo, float(probar.PLAZO_API))
        self.assertLess(probar.PLAZO_API, probar.LIMITE)
        self.assertEqual(r.context['resultado'].zonas, ['dmz', 'exterior', 'gestion', 'interior', 'invitados', 'vpn'])
        self.assertContains(r, 'dmz, exterior, gestion, interior, invitados, vpn')

    def test_sin_su_clave(self):
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(clave_api='', clave_api_escrita=None)
        r, lee_api = self.prueba()
        lee_api.assert_not_called()
        self.assertEqual(r.context['resultado'].error, 'El perfil no vale para leer: Falta la clave de API. Obtenla '
                                                       '(Obtener la clave de API) o escríbela (Editar).')

    def test_la_ficha_con_sus_cortafuegos_y_su_lectura(self):
        LecturaSNMP.objects.create(maquina=self.fw, perfil=self.perfil, ultima=timezone.now(), metodo='api',
                                   error='Rechaza la clave de API: no vale.')
        r = self.abre(self.perfil.get_absolute_url())
        self.assertContains(r, 'Equipos que se leen con este perfil (1)')
        self.assertContains(r, 'Rechaza la clave de API: no vale.')
        self.assertContains(r, f'href="{self.url("probar")}"')
        self.assertContains(r, f'href="{self.url("clave_api")}"')
        self.assertContains(r, 'certificado por su huella')
        # en la de uno de SNMP, «Obtener la clave de API» no sale
        self.assertNotContains(self.abre(self.d.perfil.get_absolute_url()), 'Obtener la clave de API')
        lecturas = self.abre(reverse('escaner:lecturas_snmp'))
        self.assertContains(lecturas, '<td class="small">API</td>', html=True)
        self.assertNotContains(r, 'cada cortafuegos presenta su certificado')

    def test_mas_cortafuegos_que_huellas(self):
        """Con huella, cada cortafuegos del perfil necesita la suya: si son más que las huellas, la ficha lo dice."""
        Maquina.objects.create(nombre='fw-sede-b', perfil_de_acceso=self.perfil)
        r = self.abre(self.perfil.get_absolute_url())
        self.assertContains(r, 'Se leen con él 2 cortafuegos y tiene 1')
        self.assertContains(r, 'cada cortafuegos presenta su certificado')
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(huella_tls=f'{HUELLA}\n{":".join(["0F"] * 32)}')
        r = self.abre(self.perfil.get_absolute_url())
        self.assertNotContains(r, 'cada cortafuegos presenta su certificado')
        self.assertContains(r, 'certificado por sus 2 huellas')
        # sin huella (la cadena del sistema), tampoco
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(huella_tls='')
        r = self.abre(self.perfil.get_absolute_url())
        self.assertNotContains(r, 'cada cortafuegos presenta su certificado')
        self.assertContains(r, 'certificado por la cadena del sistema')
        self.assertContains(r, 'sin mandarle nada')


class SinHuellaSoloEnSuIP(ConUnCortafuegos):
    """Sin la huella de su certificado en el perfil (la cadena del sistema), un cortafuegos solo se lee en su IP
    principal de la red de dentro: su nombre o una IP pública los pone quien edita la máquina (también «Uso diario»), y
    con ellos decidiría adónde van la clave de API o la contraseña. Ni la lectura periódica, ni «Probar», ni «Obtener la
    clave de API»."""

    def setUp(self):
        super().setUp()
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(huella_tls='')
        self.perfil.refresh_from_db()

    def con_ip(self, texto):
        import ipaddress

        from red.models import DireccionIP
        ip = DireccionIP.objects.create(direccion=ipaddress.ip_interface(texto), maquina=self.fw)
        Maquina.objects.filter(pk=self.fw.pk).update(ip_principal=ip)
        self.confirmado()

    def confirmado(self):
        """Su destino de ahora, confirmado (Lecturas SNMP): aun así, sin huella, solo en su IP principal de dentro."""
        self.fw.refresh_from_db()
        probar.confirma_destino(self.fw)

    def no_se_manda_nada(self, motivo):
        from escaner.snmp import ronda
        equipo = ronda.prepara(Maquina.objects.select_related('ip_principal').get(pk=self.fw.pk))
        self.assertIn(motivo.lower(), equipo.error.lower())
        # un aviso de configuración, con lo que hay que corregir (como todos los de prepara)
        self.assertEqual((equipo.configuracion, equipo.corregir), (True, ronda.DONDE_API))
        self.assertIsNone(equipo.credenciales)
        with mock.patch('descubrimiento.probar.lee_api') as lee_api:
            r = self.client.post(self.url('probar'), {'maquina': self.fw.pk})
        lee_api.assert_not_called()
        self.assertIn(motivo.lower(), ' '.join(r.context['form'].errors['maquina']).lower())
        with mock.patch('escaner.api_panos.pide_clave') as pide_clave:
            r = self.client.post(self.url('clave_api'), {'maquina': self.fw.pk, 'usuario': 'lector-api',
                                                         'contrasena': CONTRASENA})
        pide_clave.assert_not_called()
        self.assertIn(motivo.lower(), ' '.join(r.context['form'].errors['maquina']).lower())
        self.assertNotContains(r, CONTRASENA)

    def test_por_su_nombre_no(self):
        # la de «Uso diario»: el nombre de un equipo suyo (o «localhost»), sin IP, con el perfil del cortafuegos (y
        # aunque alguien confirme ese destino)
        Maquina.objects.filter(pk=self.fw.pk).update(nombre='localhost')
        self.confirmado()
        self.no_se_manda_nada('no tiene IP principal y el perfil no tiene la huella de su certificado')

    def test_en_una_ip_publica_o_del_propio_servidor_no(self):
        import ipaddress
        self.con_ip('127.0.0.1/8')
        self.no_se_manda_nada('es una dirección de bucle local (el propio servidor)')
        self.con_ip('203.0.113.10/24')      # (de documentación: aquí, como si fuera pública)
        with mock.patch.object(ipaddress.IPv4Address, 'is_global', new=property(lambda ip: True)):
            self.no_se_manda_nada('es pública y el perfil no tiene la huella de su certificado')

    def test_en_su_ip_principal_de_dentro_si(self):
        from escaner.snmp import ronda
        self.con_ip('10.30.0.1/24')
        self.assertEqual(ronda.prepara(self.fw).donde, '10.30.0.1')
        with mock.patch('descubrimiento.probar.lee_api', side_effect=lectura_de_mentira) as lee_api:
            r = self.client.post(self.url('probar'), {'maquina': self.fw.pk})
        self.assertEqual(r.context['resultado'].error, '')
        self.assertEqual(lee_api.call_args.args[0], '10.30.0.1')
        with mock.patch('escaner.api_panos.pide_clave', return_value=NUEVA) as pide_clave:
            self.client.post(self.url('clave_api'), {'maquina': self.fw.pk, 'usuario': 'lector-api',
                                                     'contrasena': CONTRASENA})
        self.assertEqual(pide_clave.call_args.args[0].host, '10.30.0.1')

    def test_con_huella_por_su_nombre_si(self):
        Maquina.objects.filter(pk=self.fw.pk).update(nombre='fw-sede-b')
        self.confirmado()
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(huella_tls=HUELLA)
        from escaner.snmp import ronda
        equipo = ronda.prepara(Maquina.objects.get(pk=self.fw.pk))
        self.assertEqual((equipo.error, equipo.donde), ('', 'fw-sede-b'))


class ObtenerLaClave(ConUnCortafuegos):
    def pide(self, datos=None, cliente=None, **pide):
        pide.setdefault('return_value', NUEVA)
        datos = {'maquina': self.fw.pk, 'usuario': 'lector-api', 'contrasena': CONTRASENA} if datos is None else datos
        with mock.patch('escaner.api_panos.pide_clave', **pide) as pide_clave:
            r = (cliente or self.client).post(self.url('clave_api'), datos)
        return r, pide_clave

    def test_guarda_solo_la_clave(self):
        with self.assertLogs('nucleo.auditoria', 'INFO') as registro:
            r, pide_clave = self.pide()
        self.assertRedirects(r, self.perfil.get_absolute_url(), fetch_redirect_response=False)
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.lee('clave_api'), NUEVA)
        # a ese cortafuegos (por su nombre), con el puerto, la huella del perfil y la espera corta
        destino, usuario, contrasena = pide_clave.call_args.args
        self.assertEqual((destino.host, destino.puerto, destino.huella, destino.espera, destino.reintentos, usuario,
                          contrasena), ('fw-sede', 443, HUELLA, float(probar.ESPERA_API), probar.REINTENTOS_API,
                                        'lector-api', CONTRASENA))
        self.assertIsNotNone(destino.hasta)     # con plazo: la página nunca se corta
        # la contraseña, en ningún sitio: ni en el registro, ni en el historial, ni en el informe de un error
        self.assertIn("cuenta='lector-api' guardada", registro.output[0])
        self.assertNotIn(CONTRASENA, ' '.join(registro.output))
        self.assertNotIn(NUEVA, ' '.join(registro.output))
        self.assertNotIn(CONTRASENA, str(list(Events.objects.values())))
        self.assertNotIn(CONTRASENA, str(list(PerfilAcceso.objects.values())))
        self.assertEqual(list(r.wsgi_request.sensitive_post_parameters), ['contrasena'])
        ficha = self.client.get(self.perfil.get_absolute_url())
        self.assertContains(ficha, 'Clave de API de «lector-api» guardada en «Cortafuegos», cifrada')
        self.assertNotContains(ficha, NUEVA)

    def test_si_falla_dice_por_que_y_la_huella(self):
        otra = ':'.join(['0F'] * 32)
        antes = self.perfil.clave_api
        r, _ = self.pide(side_effect=api_panos.ErrorAPI(api_panos.CUENTA_NO_VALE))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'fw-sede: Rechaza el usuario o la contraseña')
        self.assertNotContains(r, CONTRASENA)
        r, _ = self.pide(side_effect=api_panos.ErrorAPI('no se puede comprobar su certificado', otra))
        self.assertContains(r, otra)
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.clave_api, antes)

    def test_solo_la_administracion(self):
        for grupo in ('Solo lectura', 'Uso diario'):
            with self.subTest(grupo):
                self.client.force_login(self.usuario_con_grupo(grupo))
                self.abre(self.url('clave_api'), 403)
                r, pide_clave = self.pide()
                self.assertEqual(r.status_code, 403)
                pide_clave.assert_not_called()
                self.assertNotContains(self.abre(self.perfil.get_absolute_url()), self.url('clave_api'))
        self.client.logout()
        r, pide_clave = self.pide()
        self.assertEqual(r.status_code, 302)
        self.assertIn('login', r['Location'])
        pide_clave.assert_not_called()

    def test_sin_su_token_csrf_no(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.admin)
        r, pide_clave = self.pide(cliente=cliente)
        self.assertEqual(r.status_code, 403)
        pide_clave.assert_not_called()
        # con el de su formulario, sí
        formulario = cliente.get(self.url('clave_api'))
        token = formulario.context['csrf_token']
        r, pide_clave = self.pide({'maquina': self.fw.pk, 'usuario': 'lector-api', 'contrasena': CONTRASENA,
                                   'csrfmiddlewaretoken': str(token)}, cliente=cliente)
        self.assertEqual(r.status_code, 302)
        pide_clave.assert_called_once()

    def test_solo_a_un_cortafuegos_del_perfil(self):
        r, pide_clave = self.pide({'maquina': self.d.vm.pk, 'usuario': 'lector-api', 'contrasena': CONTRASENA})
        self.assertEqual(r.context['form'].errors['maquina'], ['Esa máquina no se lee con este perfil.'])
        pide_clave.assert_not_called()
        r, pide_clave = self.pide({'maquina': self.fw.pk, 'usuario': 'lector-api', 'contrasena': ''})
        self.assertIn('contrasena', r.context['form'].errors)
        pide_clave.assert_not_called()

    def test_un_perfil_de_snmp_no_tiene(self):
        r = self.client.get(url_de(PerfilAcceso, 'clave_api', self.d.perfil.pk))
        self.assertRedirects(r, self.d.perfil.get_absolute_url(), fetch_redirect_response=False)

    def test_sin_la_clave_del_servidor_no_se_pide(self):
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            r, pide_clave = self.pide()
        self.assertContains(r, 'Falta la clave de cifrado del servidor')
        pide_clave.assert_not_called()

    def test_con_varios_cortafuegos_avisa_de_que_la_clave_es_una(self):
        self.assertNotContains(self.abre(self.url('clave_api')), 'la usan sus')
        Maquina.objects.create(nombre='fw-sede-b', perfil_de_acceso=self.perfil)
        self.assertContains(self.abre(self.url('clave_api')), 'La clave se guarda en el perfil y la usan sus 2 '
                                                              'cortafuegos')

    def test_la_pagina(self):
        r = self.abre(self.url('clave_api'))
        self.assertContains(r, 'la contraseña no se guarda')
        self.assertContains(r, 'type="password"')
        self.assertEqual(r.headers.get('Cache-Control', '').count('no-store'), 1)
        self.assertEqual(list(r.context['form'].fields['maquina'].queryset), [self.fw])


class FuenteDeLaAPIEnElExcel(PruebaWeb):
    """La fuente «API: tabla ARP» de un equipo descubierto, de ida y vuelta: sale así en lo exportado y el Excel de
    todo el inventario la carga tal cual."""

    def test_ida_y_vuelta(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})     # la plantilla lleva la columna VRF
        contenido = pruebas_importar.excel_con({HOJA: [COMPLETA, [
            *fila(mac='00:00:5e:00:53:61'), '', 'API: tabla ARP', 'esxi01', '01/12/2026 08:00', '02/12/2026 09:00',
            'Pendiente', '', '', '', '']]})
        with transaction.atomic(), tal_cual():
            proceso.Analisis(contenido, grande=True).sin_errores()
        e = EquipoDescubierto.objects.get(mac='00:00:5e:00:53:61')
        self.assertEqual((e.fuente, e.visto_por), ('api_arp', self.d.esxi))
        texto = self.abre(url_de(EquipoDescubierto, 'exportar') + '?formato=csv&estado=pendiente').content.decode(
            'utf-8-sig')
        self.assertIn('API: tabla ARP', texto)


class LaMigracion(TransactionTestCase):
    """descubrimiento 0003 y escaner 0005 sobre una base con perfiles y lecturas: los perfiles siguen como estaban (sin
    clave de API ni huella) y las lecturas son de SNMP."""
    serialized_rollback = True
    ANTES = [('descubrimiento', '0002_initial'), ('escaner', '0004_lecturasnmp')]

    def test_lo_que_ya_estaba(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.ANTES)
        # con las máquinas como están (con su perfil de acceso)
        viejas = ejecutor.loader.project_state([*self.ANTES, *ejecutor.loader.graph.leaf_nodes('maquinas')]).apps
        Perfil = viejas.get_model('descubrimiento', 'PerfilAcceso')
        Lectura = viejas.get_model('escaner', 'LecturaSNMP')
        MaquinaAntes = viejas.get_model('maquinas', 'Maquina')
        perfil = Perfil.objects.create(nombre='Switches de antes', tipo='snmp_v2c', comunidad='cifrada-de-antes',
                                       puerto=161, espera=2, reintentos=1)
        maquina = MaquinaAntes.objects.create(nombre='sw-de-antes', perfil_de_acceso_id=perfil.pk)
        Lectura.objects.create(maquina_id=maquina.pk, perfil_id=perfil.pk, ultima=timezone.now(), puertos=24)

        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        perfil = PerfilAcceso.objects.get(pk=perfil.pk)
        self.assertEqual((perfil.tipo, perfil.comunidad, perfil.clave_api, perfil.clave_api_escrita, perfil.huella_tls,
                          perfil.puerto), ('snmp_v2c', 'cifrada-de-antes', '', None, '', 161))
        self.assertEqual(LecturaSNMP.objects.get(maquina_id=maquina.pk).metodo, 'snmp')

    def test_la_huella_de_antes_sigue(self):
        """descubrimiento 0004 (la huella, de una a varias) sobre un perfil de la API con su huella: sigue igual."""
        antes = [('descubrimiento', '0003_perfil_api_cortafuegos')]
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(antes)
        Perfil = ejecutor.loader.project_state(antes).apps.get_model('descubrimiento', 'PerfilAcceso')
        perfil = Perfil.objects.create(nombre='Cortafuegos de antes', tipo='panos', huella_tls=HUELLA, puerto=443,
                                       espera=10, reintentos=1)
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        perfil = PerfilAcceso.objects.get(pk=perfil.pk)
        self.assertEqual((perfil.huella_tls, perfil.huellas), (HUELLA, (HUELLA,)))
