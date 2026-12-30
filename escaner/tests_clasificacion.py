"""
Pruebas de lo que se apunta de qué es cada web (escaner/clasificacion.py) y de la gestión remota de un servidor
asociada a su máquina (descubrimiento/gestion.py), en el escaneo de puertos con la lectura simulada:
- se guarda su categoría, su producto, su confianza y lo que dice de su servidor, y lo guardado para volver a
  clasificarla, todo firmado «Escáner» en el historial;
- con el nº de serie de una sola máquina se asocia sola; con el de varias, o con su nombre, solo se sugiere; lo que
  asoció o descartó una persona no lo cambia el escáner;
- el aviso «C · Cifrado débil» se da una vez y se cierra cuando ya saluda con TLS de hoy (o se cierra el puerto);
- las de antes de la clasificación se clasifican con lo guardado en el siguiente escaneo, y con manage.py
  clasifica_webs (--simular: solo los totales, sin IPs ni nombres).
IPs de las pruebas (10.20.x) y nombres de example.org; los nº de serie son inventados.
"""
import io
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from descubrimiento import gestion
from descubrimiento.models import EstadoWeb, GestionDescartada, WebEncontrada
from maquinas.models import Maquina
from nucleo.historial import modelo_eventos
from nucleo.models import Ajustes
from nucleo.pruebas import inet, red
from red.models import DireccionIP, EstadoPuerto, PuertoAbierto, Segmento

from . import clasificacion, huellas_web, identificacion, sondas, webs
from .models import Aviso
from .puertos import EscaneoPuertos
from .tests import equipo

IDRAC = 'C=US,O=Dell Inc.,OU=Remote Access Group,CN=idrac-ABC1234'  # gitleaks:allow
DEBIL = 'TLSv1 · ECDHE-RSA-AES256-SHA'


def bmc(**campos):
    """La lectura de la web de un iDRAC (con su certificado de fábrica)."""
    return webs.Lectura(**{'esquema': 'https', 'codigo': 200, 'url': 'https://10.20.0.41/', 'titulo': 'iDRAC9',
                           'tipo': 'text/html', 'sujeto': IDRAC, 'emisor': IDRAC, 'pistas': ('idrac',), **campos})


class ConEscaneo(TestCase):
    """El escaneo de puertos con la lectura de las webs simulada: lecturas = {(ip, puerto): Lectura}."""
    ABIERTOS = {'10.20.0.41': {443}}

    @classmethod
    def setUpTestData(cls):
        Segmento.objects.create(red=red('10.20.0.0/23'), escanear=True)
        cls.srv01 = Maquina.objects.create(nombre='srv01', num_serie=' abc1234 ')
        cls.ip_srv01 = DireccionIP.objects.create(direccion=inet('10.20.0.40/23'), maquina=cls.srv01)
        cls.ip_bmc = DireccionIP.objects.create(direccion=inet('10.20.0.41/23'), nombre_dns='srv01-idrac.example.org')

    def escanea(self, lecturas, abiertos=None):
        abiertos = self.ABIERTOS if abiertos is None else abiertos

        def lector(ip, puerto, https_primero=False, puertos_web=frozenset(), nombre=''):
            if nombre:
                return webs.Lectura(error='Lo que responde no es HTTP.')
            return lecturas.get((ip, puerto), webs.Lectura(error='Lo que responde no es HTTP.'))
        salida = []
        with mock.patch.object(sondas, 'abiertos', side_effect=lambda o: {ip: set(abiertos.get(ip, ())) for ip in o}), \
                mock.patch.object(sondas, 'nombres_dns', return_value={}), \
                mock.patch.object(sondas, 'certificado', return_value=None), \
                mock.patch.object(identificacion, 'lee', return_value=identificacion.Resultado()), \
                mock.patch.object(webs, 'lee_una', side_effect=lector):
            e = EscaneoPuertos(salida=salida.append).ejecuta(Ajustes.actuales())
        self.salida = salida
        return e

    def otra_vez(self, lecturas, abiertos=None):
        WebEncontrada.objects.update(leida=timezone.now() - timedelta(hours=21))
        return self.escanea(lecturas, abiertos)

    def web(self, ip='10.20.0.41', puerto=443):
        return WebEncontrada.objects.get(puerto__ip__direccion=inet(f'{ip}/23'), puerto__puerto=puerto, host='')


class EnElEscaneo(ConEscaneo):
    def test_clasifica_y_asocia_por_su_numero_de_serie(self):
        e = self.escanea({('10.20.0.41', 443): bmc()})
        w = self.web()
        self.assertEqual((w.categoria, w.producto, w.confianza, w.clasificada),
                         (huellas_web.GESTION, 'iDRAC 9', huellas_web.ALTA, e.ahora))
        self.assertEqual(w.identificadores['num_serie'], 'ABC1234')
        self.assertEqual(w.identificadores['fuentes']['num_serie'], 'certificado')
        self.assertEqual((w.pistas, w.certificado_visto['sujeto']), (['idrac'], IDRAC))
        self.assertEqual((w.maquina_gestionada, w.gestion, w.gestion_por), (self.srv01, 'automatica', None))
        self.assertIn('ABC1234', w.gestion_motivo)
        eventos = modelo_eventos(WebEncontrada).objects.filter(pgh_obj_id=w.pk).select_related('pgh_context')
        self.assertIn(('Escáner', 'Gestión remota de «srv01»: el mismo nº de serie'),
                      {(ev.pgh_context.metadata['usuario'], ev.pgh_context.metadata['motivo']) for ev in eventos})
        # otra lectura igual: nada nuevo en el historial
        antes = eventos.count()
        self.otra_vez({('10.20.0.41', 443): bmc()})
        self.assertEqual(eventos.count(), antes)

    def test_sin_numero_de_serie_se_sugiere_por_su_ip(self):
        # (dos máquinas no pueden tener el mismo nº de serie: lo que hay que decidir sale de su nombre o de su IP)
        otra = Maquina.objects.create(nombre='srv02')
        DireccionIP.objects.filter(pk=self.ip_bmc.pk).update(maquina=otra)
        self.escanea({('10.20.0.41', 443): bmc(sujeto='CN=bmc.example.org', emisor='CN=bmc.example.org')})
        w = WebEncontrada.objects.select_related('puerto__ip').get(pk=self.web().pk)
        self.assertIsNone(w.maquina_gestionada)
        self.assertEqual([(s.maquina, s.motivo) for s in gestion.sugerencias_de([w])[w.pk]],
                         [(self.srv01, 'Se llama como su servidor («srv01»).'), (otra, 'Su IP ya es de esta máquina.')])

    def test_sin_numero_de_serie_se_sugiere_por_su_nombre(self):
        self.escanea({('10.20.0.41', 443): bmc(sujeto='CN=bmc.example.org', emisor='CN=bmc.example.org')})
        w = WebEncontrada.objects.select_related('puerto__ip').get(pk=self.web().pk)
        self.assertNotIn('num_serie', w.identificadores)
        self.assertIsNone(w.maquina_gestionada)
        [s] = gestion.sugerencias_de([w])[w.pk]
        self.assertEqual((s.maquina, s.motivo), (self.srv01, 'Se llama como su servidor («srv01»).'))
        self.assertEqual([(x.pk, y.maquina) for x, y in gestion.sugeridas_para(self.srv01)], [(w.pk, self.srv01)])

    def test_lo_de_una_persona_no_lo_cambia_el_escaner(self):
        persona = get_user_model().objects.create_user('ana.gil', '', None)
        otra = Maquina.objects.create(nombre='srv02')
        self.escanea({('10.20.0.41', 443): bmc()})
        w = self.web()
        gestion.confirma(w, otra, persona)
        self.otra_vez({('10.20.0.41', 443): bmc()})
        w.refresh_from_db()
        self.assertEqual((w.maquina_gestionada, w.gestion, w.gestion_por), (otra, 'confirmada', persona))
        # «No es esta» a la que dice su nº de serie: el escáner no la vuelve a asociar
        gestion.descarta(w, otra, persona)
        w.refresh_from_db()
        self.assertEqual((w.maquina_gestionada, w.gestion), (None, ''))
        self.otra_vez({('10.20.0.41', 443): bmc()})
        w.refresh_from_db()
        self.assertEqual(w.maquina_gestionada, self.srv01)          # la de su nº de serie, que nadie ha descartado
        gestion.descarta(w, self.srv01, persona)
        self.otra_vez({('10.20.0.41', 443): bmc()})
        w.refresh_from_db()
        self.assertIsNone(w.maquina_gestionada)
        self.assertEqual(GestionDescartada.objects.filter(web=w).count(), 2)
        w = WebEncontrada.objects.select_related('puerto__ip').get(pk=w.pk)
        self.assertEqual(gestion.sugerencias_de([w]), {})             # ni se sugieren

    def test_un_numero_de_relleno_no_asocia(self):
        Maquina.objects.filter(pk=self.srv01.pk).update(num_serie='0000000')
        self.escanea({('10.20.0.41', 443): bmc(sujeto='CN=idrac-0000000', emisor='CN=idrac-0000000')})
        self.assertIsNone(self.web().maquina_gestionada)

    def test_el_aviso_de_cifrado_debil(self):
        self.escanea({('10.20.0.41', 443): bmc(cifrado_debil=DEBIL)})
        self.assertEqual(self.web().cifrado_debil, DEBIL)
        aviso = Aviso.objects.get(tipo='C')
        self.assertEqual(aviso.ip, '10.20.0.41')
        self.assertTrue(aviso.texto.startswith(f'Puerto 443/tcp en 10.20.0.41: cifrado débil ({DEBIL}).'))
        self.otra_vez({('10.20.0.41', 443): bmc(cifrado_debil=DEBIL)})
        self.assertEqual(Aviso.objects.filter(tipo='C').count(), 1)              # una vez
        self.otra_vez({('10.20.0.41', 443): bmc()})
        aviso.refresh_from_db()
        self.assertIsNotNone(aviso.revisado)
        self.assertEqual(self.web().cifrado_debil, '')

    def test_el_aviso_se_cierra_al_cerrarse_el_puerto(self):
        self.escanea({('10.20.0.41', 443): bmc(cifrado_debil=DEBIL)})
        p = PuertoAbierto.objects.get(ip=self.ip_bmc, puerto=443)
        p.estado = EstadoPuerto.CERRADO
        p.save()
        self.assertIsNotNone(Aviso.objects.get(tipo='C').revisado)

    def test_las_de_antes_se_clasifican_con_lo_guardado(self):
        p = PuertoAbierto.objects.create(ip=self.ip_srv01, puerto=8080, servicio='http')
        antes = WebEncontrada.objects.create(puerto=p, esquema='http', codigo=200, url='http://10.20.0.40:8080/',
                                             titulo='Welcome to nginx!', leida=timezone.now(),
                                             ultima_vez=timezone.now())
        nunca = WebEncontrada.objects.create(puerto=PuertoAbierto.objects.create(ip=self.ip_srv01, puerto=8443),
                                             error='No responde.')
        self.escanea({}, abiertos={'10.20.0.40': {8080, 8443}})
        antes.refresh_from_db()
        nunca.refresh_from_db()
        self.assertEqual((antes.categoria, antes.producto), (huellas_web.POR_DEFECTO, 'Página por defecto de nginx'))
        self.assertIsNotNone(antes.clasificada)
        self.assertEqual((nunca.categoria, nunca.clasificada), ('', None))       # nunca ha respondido: nada
        self.assertTrue(any('clasificadas con lo guardado' in linea for linea in self.salida))


class ElComando(ConEscaneo):
    def test_simular_solo_dice_los_totales(self):
        self.escanea({('10.20.0.41', 443): bmc()})
        WebEncontrada.objects.update(categoria='', producto='', maquina_gestionada=None, gestion='')
        texto = io.StringIO()
        call_command('clasifica_webs', '--simular', stdout=texto)
        salida = texto.getvalue()
        self.assertIn('Gestión remota de servidor: 1', salida)
        self.assertIn('iDRAC 9: 1', salida)
        self.assertIn('Cambiarían: 1', salida)
        for nada in ('10.20.', 'srv01', 'ABC1234', 'example.org'):
            self.assertNotIn(nada, salida)
        w = self.web()
        self.assertEqual((w.categoria, w.maquina_gestionada), ('', None))       # sin guardar nada

    def test_vuelve_a_clasificar_y_asocia(self):
        self.escanea({('10.20.0.41', 443): bmc()})
        WebEncontrada.objects.update(categoria='', producto='', maquina_gestionada=None, gestion='')
        texto = io.StringIO()
        call_command('clasifica_webs', stdout=texto)
        w = self.web()
        self.assertEqual((w.categoria, w.producto, w.maquina_gestionada), (huellas_web.GESTION, 'iDRAC 9',
                                                                           self.srv01))
        self.assertIn('Asociadas a su máquina por su nº de serie: 1', texto.getvalue())
        eventos = modelo_eventos(WebEncontrada).objects.filter(pgh_obj_id=w.pk).select_related('pgh_context')
        self.assertIn('clasifica_webs', {ev.pgh_context.metadata['usuario'] for ev in eventos})

    def test_lo_de_windows_que_ya_estaba(self):
        """Las de WSD, WinRM y HTTP.sys sin web que ya estaban apuntadas (ya no se leen: escaner/webs.NO_SON_WEB) son
        «Servicio de Windows» con lo guardado (su puerto, su servidor, su código y su título), sin cambiar su
        estado: se descartan de una vez con su filtro. Una web de verdad detrás de HTTP.sys, no."""
        ahora = timezone.now()
        filas = {}
        for puerto, codigo, titulo, estado in ((5357, 503, 'Service Unavailable', EstadoWeb.NUEVA),
                                               (5985, 404, 'Not Found', EstadoWeb.DESCARTADA),
                                               (8530, 503, '', EstadoWeb.NUEVA),
                                               (8080, 401, 'Report Server', EstadoWeb.NUEVA)):
            p = PuertoAbierto.objects.create(ip=self.ip_srv01, puerto=puerto)
            filas[puerto] = WebEncontrada.objects.create(
                puerto=p, esquema='http', codigo=codigo, url=f'http://10.20.0.40:{puerto}/', titulo=titulo,
                servidor='Microsoft-HTTPAPI/2.0', estado=estado, leida=ahora, ultima_vez=ahora, clasificada=ahora,
                categoria=huellas_web.SIN_CLASIFICAR)
        texto = io.StringIO()
        call_command('clasifica_webs', stdout=texto)
        self.assertIn('Servicio de Windows: 3', texto.getvalue())
        for puerto, que in ((5357, ('windows', 'WSD (dispositivos de Windows)', EstadoWeb.NUEVA)),
                            (5985, ('windows', 'WinRM', EstadoWeb.DESCARTADA)),
                            (8530, ('windows', 'HTTP.sys sin web', EstadoWeb.NUEVA)),
                            (8080, (huellas_web.SIN_CLASIFICAR, '', EstadoWeb.NUEVA))):
            with self.subTest(puerto=puerto):
                w = filas[puerto]
                w.refresh_from_db()
                self.assertEqual((w.categoria, w.producto, w.estado), que)
                self.assertIsNone(w.revisada)


class LoGuardado(TestCase):
    """Lo de la lectura que se guarda y lo que sale de ello (sin escaneo)."""

    @classmethod
    def setUpTestData(cls):
        cls.ip = DireccionIP.objects.create(direccion=inet('10.20.0.42/23'), nombre_dns='idrac-xyz9876.example.org')
        cls.puerto = PuertoAbierto.objects.create(ip=cls.ip, puerto=443, servicio='https')

    def test_lo_de_su_gestion_remota_se_queda_si_ahora_no_se_ha_leido(self):
        w = WebEncontrada(puerto=self.puerto, lectura_gestion={'num_serie': 'DEF5678', 'fuentes': {
            'num_serie': 'redfish'}})
        valores = clasificacion.valores_de_la_lectura(bmc(sujeto='', emisor=''), w, self.puerto)
        self.assertEqual(valores['lectura_gestion']['num_serie'], 'DEF5678')
        self.assertEqual(valores['identificadores']['num_serie'], 'DEF5678')
        # si ya no es una gestión remota, se olvida
        valores = clasificacion.valores_de_la_lectura(webs.Lectura(esquema='http', codigo=200, titulo='Wiki'), w,
                                                      self.puerto)
        self.assertEqual((valores['lectura_gestion'], valores['identificadores']), ({}, {}))

    def test_el_numero_de_serie_de_su_nombre_dns(self):
        valores = clasificacion.valores_de_la_lectura(bmc(sujeto='', emisor='', pistas=()), None, self.puerto)
        self.assertEqual((valores['identificadores']['num_serie'], valores['identificadores']['fuentes']['num_serie']),
                         ('XYZ9876', 'nombre'))
        self.assertEqual(valores['certificado_visto'], {})
