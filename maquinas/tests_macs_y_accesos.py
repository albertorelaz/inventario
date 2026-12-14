"""
Las MACs, la IP principal y los accesos de una máquina:
- el fabricante de la tarjeta de una MAC se calcula por sus primeros dígitos (la lista de arp-scan, que aquí se
  inyecta) y se casa con el catálogo de fabricantes; sale en la lista de MACs (sin una consulta por fila), en su ficha,
  en la de la máquina y en la exportación, y no se importa;
- la columna «MACs» de la hoja «Máquinas» lleva varias, separadas por comas, y solo añade: la suelta se asigna, la de
  otra máquina es un error; se exportan todas; en el Excel global va vacía (viajan en la hoja MACs);
- en la plantilla de MACs, «(borrar)» en Máquina la deja suelta, y lo fijado desde la lista de una máquina la mueve;
- la IP principal, en «Altas y cambios»: la registrada sin máquina se asigna, la suya se marca, la de otra es un error,
  la nueva se crea, y «(borrar)» deja la máquina sin principal (la IP sigue siendo suya); una fila «Completa» la pone
  si la máquina no tiene ninguna; con «Usa VRF», en el VRF de su columna; la hoja Direcciones IP gana a la de máquinas;
- en el formulario de un acceso, el desplegable IP solo enseña las de la máquina elegida (htmx).
Pocas filas por la web; todo inventado (MACs 02:..., IPs privadas).
"""
import inspect
import io
import unittest
from unittest import mock

from django.db.models import Q
from django.urls import reverse
from openpyxl import load_workbook

from importacion import automaticas
from importacion.exportar import Valores, filas
from importacion.management.commands.exporta_global import EN_SU_HOJA
from importacion.plantillas import por_clave
from importacion.tests_cambios import Cambios
from nucleo.ajustes import usa_vrf
from nucleo.ficha import url_de
from nucleo.models import Ajustes
from nucleo.pruebas import ConsultasFijas
from red.models import DireccionIP

from . import catalogo
from .formularios import AccesoFormulario
from .models import MAC, Acceso, Fabricante, Maquina

# los primeros dígitos de las MACs de estas pruebas, con lo que diría la lista de arp-scan
PREFIJOS = {'02AABB': 'Acme Networks, Inc.', '020000': 'Tarjetas Sueltas Ltd'}


def con_prefijos():
    """La lista de prefijos de nucleo/fabricantes.py, la de PREFIJOS (la de arp-scan no está en las pruebas)."""
    from nucleo import fabricantes
    return mock.patch.object(fabricantes, 'tabla', return_value=(dict(PREFIJOS), [6]))


class FabricanteDeLaTarjeta(Cambios):
    def setUp(self):
        super().setUp()
        self.acme = Fabricante.objects.create(nombre='Acme', textos='Acme Networks')
        parche = con_prefijos()
        parche.start()
        self.addCleanup(parche.stop)

    def test_casa_con_el_catalogo_o_queda_el_texto(self):
        fabricantes = catalogo.Fabricantes()
        self.assertEqual(catalogo.de_la_tarjeta('02-aa-bb-00-00-01', fabricantes, PREFIJOS), self.acme)
        self.assertEqual(catalogo.de_la_tarjeta('02:00:00:00:00:01', fabricantes, PREFIJOS), 'Tarjetas Sueltas Ltd')
        self.assertEqual(catalogo.de_la_tarjeta('06:00:00:00:00:01', fabricantes, PREFIJOS), '')
        self.assertEqual(self.d.mac_pc.fabricante_de_la_tarjeta(), self.acme)

    def test_en_la_lista_la_ficha_y_la_exportacion(self):
        suelta = MAC.objects.create(direccion='02:00:00:00:00:07')
        r = self.abre(reverse('maquinas:mac_lista'))
        self.assertContains(r, 'Fabricante de la tarjeta')
        self.assertContains(r, f'<a href="{self.acme.get_absolute_url()}">Acme</a>', html=True)
        self.assertContains(r, 'Tarjetas Sueltas Ltd')
        self.assertContains(self.abre(suelta.get_absolute_url()), 'tarjeta de Tarjetas Sueltas Ltd')
        self.assertContains(self.abre(self.d.pc.get_absolute_url()), 'Acme')
        # la exportación lo lleva detrás, como lo que solo sale al exportar (no se importa)
        r = self.abre(url_de(MAC, 'exportar') + '?formato=xlsx')
        hoja = load_workbook(io.BytesIO(r.content)).active
        cabeceras = [c.value for c in hoja[1]]
        self.assertEqual(cabeceras[-1], 'Fabricante de la tarjeta')
        por_mac = {f[1]: f[-1] for f in hoja.iter_rows(min_row=2, values_only=True)}
        self.assertEqual((por_mac['02:aa:bb:cc:dd:01'], por_mac['02:00:00:00:00:07']), ('Acme', 'Tarjetas Sueltas Ltd'))

    def test_fuera_de_una_peticion_el_catalogo_se_lee_una_vez(self):
        for n in range(5):
            MAC.objects.create(direccion=f'02:aa:bb:00:00:{n:02x}')
        p = por_clave('macs') or automaticas.plantilla_de(MAC, automaticas.paginas()[MAC])
        list(filas(p, MAC.objects.all()))          # la primera vez se leen los tipos de contenido...
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        # en las dos, una de una máquina: el nombre de una máquina se escribe mirando una vez las retiradas (b-ref)
        with CaptureQueriesContext(connection) as pocas:
            list(filas(p, MAC.objects.filter(Q(pk=self.d.mac_pc.pk) | Q(direccion='02:aa:bb:00:00:00'))))
        with CaptureQueriesContext(connection) as todas:
            list(filas(p, MAC.objects.all()))
        self.assertEqual(len(todas.captured_queries), len(pocas.captured_queries))

    def test_no_se_importa(self):
        _, analisis = self.sube({'MACs': [['Dirección MAC *', 'Fabricante de la tarjeta'],
                                          ['02:00:00:00:00:08', 'Otro']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))


class LaListaDeMACsNoCrece(ConsultasFijas):
    def test_la_lista_de_macs(self):
        Fabricante.objects.create(nombre='Acme', textos='Acme Networks')

        def crea(desde, hasta):
            for n in range(desde, hasta):
                MAC.objects.create(direccion=f'02:aa:bb:01:00:{n:02x}', maquina=self.d.pc if n % 2 else None)
        with con_prefijos():
            self.no_crecen([reverse('maquinas:mac_lista')], crea)


class LasMACsDeLaHoja(Cambios):
    def test_una_nueva_con_varias(self):
        suelta = MAC.objects.create(direccion='02:00:00:13:01:01')
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'MACs'],
                                                        ['PC-DOS-MACS', '02-00-00-13-01-01, 02:00:00:13:01:02']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))
        self.assertEqual(fila.avisos, ['La MAC 02:00:00:13:01:01 ya estaba registrada sin equipo: se le asigna.'])
        self.importa(importacion)
        m = Maquina.objects.get(nombre='PC-DOS-MACS')
        self.assertEqual(sorted(str(x) for x in m.macs.all()), ['02:00:00:13:01:01', '02:00:00:13:01:02'])
        self.assertEqual(MAC.objects.get(pk=suelta.pk).maquina, m)

    def test_la_de_otra_maquina_es_un_error_y_mac_es_su_titulo_de_antes(self):
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'MAC'], ['PC-NUEVO-13', '02:00:00:13:02:01, 02:aa:bb:cc:dd:02']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any(e.startswith('MACs: la MAC 02:AA:BB:CC:DD:02 ya es de srv-web') for e in fila.errores))

    def test_solo_anade_y_se_exportan_todas(self):
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'MACs'],
                                                        [self.d.pc.nombre, '02:aa:bb:cc:dd:01, 02:00:00:13:03:01']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['MACs: 02:AA:BB:CC:DD:01 → 02:AA:BB:CC:DD:01, 02:00:00:13:03:01'])
        self.importa(importacion)
        self.assertEqual(self.d.pc.macs.count(), 2)
        self.assertEqual(Valores(None).de(Maquina.objects.get(pk=self.d.pc.pk), 'macs'),
                         '02:aa:bb:cc:dd:01, 02:00:00:13:03:01')
        # volver a importar lo que se exporta: «Ya está»
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'MACs'],
                                              [self.d.pc.nombre, '02:aa:bb:cc:dd:01, 02:00:00:13:03:01']]})
        self.assertEqual(self.filas(analisis)[0].estado, 'existe')

    def test_en_el_global_va_vacia(self):
        self.assertIn('macs', EN_SU_HOJA['maquinas.Maquina'])
        self.assertIn('vrf_ip', EN_SU_HOJA['maquinas.Maquina'])

    def test_lo_creado_en_el_mismo_libro_se_completa(self):
        importacion, analisis = self.sube({
            'Máquinas': [['Nombre *', 'Categoría', 'MACs'], ['SRV-COMPLETA-13', 'Servidor', '02:00:00:13:04:01']],
            'Servidor': [['Nombre *', 'MACs', 'IP principal'],
                         ['srv-completa-13', '02:00:00:13:04:01, 02:00:00:13:04:02', '10.20.0.200']]}, cambios=False)
        completa, = self.filas(analisis, 'Servidor')
        self.assertEqual(completa.estado, 'completa')
        self.assertEqual(self.cambios(completa), ['MACs: 02:00:00:13:04:01 → 02:00:00:13:04:01, 02:00:00:13:04:02',
                                                  'IP principal: (vacío) → 10.20.0.200'])
        self.importa(importacion)
        m = Maquina.objects.get(nombre='SRV-COMPLETA-13')
        self.assertEqual(m.macs.count(), 2)
        self.assertEqual((m.ip_principal, DireccionIP.objects.get(pk=self.d.ip_revisar.pk).maquina),
                         (self.d.ip_revisar, m))


class LaPlantillaDeMACs(Cambios):
    """La columna Máquina de la plantilla de MACs."""

    def test_borrar_la_deja_suelta(self):
        importacion, analisis = self.sube({'MACs': [['Dirección MAC *', 'Máquina'], ['02:aa:bb:cc:dd:01', '(borrar)']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'cambia')
        self.importa(importacion)
        self.assertIsNone(MAC.objects.get(pk=self.d.mac_pc.pk).maquina)

    def test_desde_la_lista_de_una_maquina_la_mueve(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from importacion.models import Importacion
        from importacion.tests import excel_con
        contenido = excel_con({'MACs': [['Dirección MAC *'], ['02:aa:bb:cc:dd:02']]})
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('macs.xlsx', contenido), 'cambios': 'on', 'desde': 'macs',
            'filtros': f'maquina={self.d.pc.pk}'})
        importacion = Importacion.objects.order_by('-pk').first()
        fila, = self.filas(self.abre(r['Location']).context['analisis'])
        self.assertEqual(self.cambios(fila), [f'Máquina: srv-web → {self.d.pc.nombre}'])
        self.importa(importacion)
        self.assertEqual(MAC.objects.get(pk=self.d.mac_vm.pk).maquina, self.d.pc)


class LaIPPrincipal(Cambios):
    HOJA = ['Nombre *', 'IP principal']

    def principal(self, maquina):
        return Maquina.objects.get(pk=maquina.pk).ip_principal

    def test_la_suya_pasa_a_ser_la_principal(self):
        importacion, analisis = self.sube({'Máquinas': [self.HOJA, [self.d.pc.nombre, '10.20.0.171']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, self.cambios(fila)), ('cambia', ['IP principal: (vacío) → 10.20.0.171']))
        self.importa(importacion)
        self.assertEqual(self.principal(self.d.pc), self.d.ip_pc)

    def test_la_registrada_sin_maquina_se_le_asigna(self):
        importacion, analisis = self.sube({'Máquinas': [self.HOJA, [self.d.vm.nombre, '10.20.0.200']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['IP principal: 10.20.0.145 → 10.20.0.200'])
        self.assertTrue(any('ya estaba registrada sin equipo' in a for a in fila.avisos))
        self.importa(importacion)
        self.assertEqual(self.principal(self.d.vm), self.d.ip_revisar)
        # la de antes sigue siendo suya
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_vm.pk).maquina, self.d.vm)

    def test_la_de_otra_es_un_error(self):
        _, analisis = self.sube({'Máquinas': [self.HOJA, [self.d.pc.nombre, '10.20.0.145']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any(e.startswith('IP principal: la IP 10.20.0.145 ya es de srv-web') for e in fila.errores))

    def test_una_nueva_se_crea(self):
        importacion, _ = self.sube({'Máquinas': [self.HOJA, [self.d.esxi.nombre, '10.20.0.60']]})
        self.importa(importacion)
        ip = self.principal(self.d.esxi)
        self.assertEqual((str(ip.direccion.ip), ip.maquina), ('10.20.0.60', self.d.esxi))

    def test_la_misma_ya_esta_y_borrar_la_quita(self):
        _, analisis = self.sube({'Máquinas': [self.HOJA, [self.d.vm.nombre, '10.20.0.145']]})
        self.assertEqual(self.filas(analisis)[0].estado, 'existe')
        importacion, analisis = self.sube({'Máquinas': [self.HOJA, [self.d.vm.nombre, '(borrar)']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['IP principal: 10.20.0.145 → (vacío)'])
        self.importa(importacion)
        self.assertIsNone(self.principal(self.d.vm))
        self.assertEqual(DireccionIP.objects.get(pk=self.d.ip_vm.pk).maquina, self.d.vm)

    def test_en_un_vrf(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        self.assertTrue(usa_vrf())
        titulos = [c.titulo for c in por_clave('maquinas').en_fichero]
        self.assertEqual(titulos[titulos.index('IP principal') + 1], 'VRF de la IP principal')
        # la de la tabla global es del PC; la del VRF, suelta: se le asigna a la nueva
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'IP principal', 'VRF de la IP principal'],
                                                        ['GESTION-13', '10.20.0.171', 'Gestión']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))
        self.importa(importacion)
        m = Maquina.objects.get(nombre='GESTION-13')
        self.assertEqual(m.ip_principal, self.d.ip_vrf)
        self.assertEqual(Valores(None).de(Maquina.objects.select_related('ip_principal__vrf').get(pk=m.pk), 'vrf_ip'),
                         'Gestión')
        # un VRF que no existe
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'IP principal', 'VRF de la IP principal'],
                                              ['GESTION-14', '10.20.0.172', 'Inventado']]})
        self.assertTrue(any(e.startswith('VRF de la IP principal: no existe') for e in self.filas(analisis)[0].errores))

    def test_sin_usa_vrf_no_sale(self):
        self.assertNotIn('VRF de la IP principal', [c.titulo for c in por_clave('maquinas').en_fichero])

    def test_la_hoja_de_ips_gana_a_la_de_maquinas(self):
        importacion, analisis = self.sube({
            'Máquinas': [['Nombre *', 'Categoría', 'IP principal'], ['PORTATIL-IPS-13', 'Portátil', '10.20.0.150']],
            'Direcciones IP': [['Dirección *', 'Máquina', 'Principal'], ['10.20.0.151', 'PORTATIL-IPS-13', 'Sí']]},
            cambios=False)
        ip, = self.filas(analisis, 'Direcciones IP')
        self.assertEqual(ip.avisos, ['La IP principal de PORTATIL-IPS-13 pasa a ser 10.20.0.151 (la hoja de máquinas '
                                     'decía 10.20.0.150).'])
        self.importa(importacion)
        self.assertEqual(str(Maquina.objects.get(nombre='PORTATIL-IPS-13').ip_principal.direccion.ip), '10.20.0.151')


class LosAccesos(Cambios):
    def test_el_desplegable_ip_solo_con_las_de_su_maquina(self):
        formulario = AccesoFormulario(initial={'maquina': self.d.pc.pk})
        opciones = [str(o) for _, o in formulario.fields['ip'].widget.choices if _]
        self.assertEqual(opciones, ['10.20.0.171'])
        self.assertEqual(list(AccesoFormulario().fields['ip'].widget.choices)[1:], [])
        self.assertEqual(formulario.fields['maquina'].widget.attrs['hx-get'], reverse('maquinas:acceso_ips'))
        # la vista que pide htmx al cambiar la máquina
        r = self.abre(reverse('maquinas:acceso_ips') + f'?maquina={self.d.vm.pk}')
        self.assertContains(r, '10.20.0.145')
        self.assertNotContains(r, '10.20.0.171')
        # lo que llega lo comprueba el modelo: una IP de otra máquina no vale
        mal = AccesoFormulario(data={'maquina': self.d.pc.pk, 'tipo': 'web', 'direccion': 'https://pc.example.org',
                                     'ip': self.d.ip_vm.pk})
        self.assertFalse(mal.is_valid())
        self.assertIn('ip', mal.errors)

    def test_con_el_prefijo_de_la_ventana(self):
        # en la ventana de crear al vuelo (nucleo/crear.py) los campos llevan «ventana-» delante; el que vuelve, también
        r = self.abre(reverse('maquinas:acceso_ips') + f'?prefijo=ventana&ventana-maquina={self.d.vm.pk}')
        self.assertContains(r, 'name="ventana-ip"')
        self.assertContains(r, str(self.d.ip_vm.direccion.ip))

    def test_la_ip_se_busca_dentro_de_su_maquina(self):
        self.assertEqual(Acceso.BUSCA_DENTRO, {'ip': 'maquina'})

    @unittest.skipUnless('BUSCA_DENTRO' in inspect.getsource(automaticas), 'el mecanismo es de b-ref')
    def test_la_ip_de_un_acceso_en_su_plantilla(self):
        importacion, analisis = self.sube({'Accesos': [['Máquina *', 'Tipo de acceso *', 'URL o dirección *', 'IP'],
                                                       [self.d.pc.nombre, 'Web', 'https://pc.example.org', '10.20.0.171']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.errores, [])
        self.importa(importacion)
        self.assertEqual(Acceso.objects.get(direccion='https://pc.example.org').ip, self.d.ip_pc)

