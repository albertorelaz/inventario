"""
Pruebas de lo que dice qué es una web (escaner/huellas_web.py), sin base de datos ni red:
- cada regla, con sus ejemplos (todas tienen alguno): sale su categoría y su producto, y no la caza otra de antes;
- lo de la gestión remota de un servidor: su nº de serie del nombre de fábrica (en el certificado, en su nombre DNS o
  en su título), lo que dicen la raíz de Redfish y el XML del iLO (sin DTD ni entidades, con su tope), cómo se junta y
  se limpia lo que llega de un informe, y el nombre de su servidor en el de la gestión remota («srv01-idrac»);
- las pistas del HTML (solo claves cortas) y el sujeto y el emisor de un certificado generado aquí.
Todo inventado: los nº de serie son de ejemplo y los nombres, de example.org.
"""
import json

from django.test import SimpleTestCase

from . import huellas_web as h
from .tests_certificados import clave, firma, nombre


def datos(**campos):
    return h.Datos(**campos)


class LasReglas(SimpleTestCase):
    def test_cada_regla_con_sus_ejemplos(self):
        for regla in h.REGLAS:
            with self.subTest(regla=regla.clave):
                self.assertTrue(regla.ejemplos, 'sin ejemplos')
                self.assertIn(regla.categoria, h.CATEGORIAS)
                self.assertIn(regla.confianza, h.CONFIANZAS)
                for campos, producto in regla.ejemplos:
                    c = h.clasifica(datos(**campos))
                    self.assertEqual((c.regla, c.categoria, c.producto), (regla.clave, regla.categoria, producto),
                                     campos)

    def test_claves_sin_repetir(self):
        claves = [r.clave for r in h.REGLAS]
        self.assertEqual(len(claves), len(set(claves)))

    def test_cada_categoria_tiene_alguna_regla(self):
        con_reglas = {r.categoria for r in h.REGLAS}
        self.assertEqual(set(h.CATEGORIAS) - con_reglas, {h.SIN_CLASIFICAR})

    def test_sin_nada_que_diga_que_es(self):
        c = h.clasifica(datos(titulo='Bienvenido', servidor='', tipo='text/html'))
        self.assertEqual((c.categoria, c.producto, c.confianza, c.identificadores), (h.SIN_CLASIFICAR, '', '', {}))

    def test_la_version_sale_del_titulo(self):
        self.assertEqual(h.clasifica(datos(titulo='iDRAC9')).producto, 'iDRAC 9')
        self.assertEqual(h.clasifica(datos(titulo='iDRAC')).producto, 'iDRAC')

    def test_lo_que_casa_con_poco_va_con_confianza_baja(self):
        c = h.clasifica(datos(titulo='Printer status', puerto=631))
        self.assertEqual((c.categoria, c.confianza), ('impresora', h.BAJA))

    def test_una_pagina_por_defecto(self):
        c = h.clasifica(datos(titulo='Welcome to nginx!'))
        self.assertEqual((c.categoria, c.producto), (h.POR_DEFECTO, 'Página por defecto de nginx'))

    def test_lo_que_se_lee_ademas_solo_de_la_gestion_remota(self):
        self.assertEqual(h.extra(h.clasifica(datos(titulo='iDRAC9'))), (h.REDFISH,))
        self.assertEqual(h.extra(h.clasifica(datos(titulo='iLO 5'))), (h.XMLDATA, h.REDFISH))
        self.assertEqual(h.extra(h.clasifica(datos(titulo='Printer status', puerto=631))), ())
        self.assertEqual(h.extra(h.clasifica(datos(titulo='Bienvenido'))), ())

    def test_lo_de_windows_que_no_es_una_web(self):
        """WSD y WinRM, por su puerto y HTTP.sys; en cualquier puerto, HTTP.sys sin web (su 404 o su 503, sin título o
        con el de su página de error). Lo que HTTP.sys sirve de una aplicación (otro código u otro título), no."""
        httpapi = 'Microsoft-HTTPAPI/2.0'
        for campos, producto in (
                ({'puerto': 5358, 'servidor': httpapi, 'codigo': 200}, 'WSD (dispositivos de Windows)'),
                ({'puerto': 5986, 'servidor': httpapi, 'codigo': 404, 'titulo': 'Not Found'}, 'WinRM'),
                ({'puerto': 443, 'servidor': httpapi, 'codigo': 503, 'titulo': 'Service Unavailable'},
                 'HTTP.sys sin web'),
                ({'puerto': 8530, 'servidor': httpapi, 'codigo': 404}, 'HTTP.sys sin web')):
            with self.subTest(**campos):
                c = h.clasifica(datos(**campos))
                self.assertEqual((c.categoria, c.producto), (h.WINDOWS, producto))
        self.assertEqual(h.CATEGORIAS[h.WINDOWS], 'Servicio de Windows')
        for campos in ({'puerto': 80, 'servidor': httpapi, 'codigo': 401, 'titulo': 'Report Server'},
                       {'puerto': 80, 'servidor': httpapi, 'codigo': 404, 'titulo': 'Mi aplicación'},
                       {'puerto': 80, 'servidor': httpapi, 'codigo': 200},
                       {'puerto': 80, 'servidor': httpapi},
                       {'puerto': 80, 'servidor': 'Microsoft-IIS/10.0', 'codigo': 404, 'titulo': 'Not Found'},
                       {'puerto': 5357, 'servidor': 'nginx', 'codigo': 503},
                       {'puerto': 5985, 'servidor': '', 'codigo': 404}):
            with self.subTest(**campos):
                self.assertNotEqual(h.clasifica(datos(**campos)).categoria, h.WINDOWS)

    def test_las_rutas_que_se_leen_ademas_son_get_sin_nada_mas(self):
        # solo las raíces que sus fabricantes documentan como públicas: ni sesiones ni nada con datos de quien entra
        self.assertEqual({r for rutas in h.EXTRA.values() for r in rutas}, {'/redfish/v1/', '/xmldata?item=all'})


class ElNumeroDeSerie(SimpleTestCase):
    def test_del_certificado_de_fabrica_del_idrac(self):
        c = h.clasifica(datos(sujeto='C=US,O=Dell Inc.,OU=Remote Access Group,CN=idrac-ABC1234'))  # gitleaks:allow
        self.assertEqual(c.identificadores['num_serie'], 'ABC1234')
        self.assertEqual(c.identificadores['fuentes']['num_serie'], 'certificado')
        self.assertEqual(c.identificadores['nombre_bmc'], 'idrac-abc1234')

    def test_del_certificado_de_fabrica_del_ilo(self):
        c = h.clasifica(datos(titulo='iLO 5', sujeto='CN=ILOAB12345678.example.org,O=Hewlett Packard Enterprise'))
        self.assertEqual(c.identificadores['num_serie'], 'AB12345678')

    def test_de_su_nombre_dns(self):
        c = h.clasifica(datos(titulo='iDRAC9', nombres=('idrac-xyz9876.example.org',)))
        self.assertEqual((c.identificadores['num_serie'], c.identificadores['fuentes']['num_serie']),
                         ('XYZ9876', 'nombre'))

    def test_un_nombre_que_no_es_el_de_fabrica_no_da_serie(self):
        c = h.clasifica(datos(titulo='iDRAC9', nombres=('srv01-idrac.example.org',)))
        self.assertNotIn('num_serie', c.identificadores)

    def test_lo_de_sus_lecturas_va_antes(self):
        gestion = {'num_serie': 'DEF5678', 'fuentes': {'num_serie': 'redfish'}}
        c = h.clasifica(datos(sujeto='CN=idrac-ABC1234,OU=Remote Access Group', gestion=gestion))
        self.assertEqual((c.identificadores['num_serie'], c.identificadores['fuentes']['num_serie']),
                         ('DEF5678', 'redfish'))

    def test_solo_en_la_gestion_remota(self):
        c = h.clasifica(datos(titulo='Welcome to nginx!', nombres=('idrac-abc1234.example.org',)))
        self.assertEqual(c.identificadores, {})

    def test_lo_que_no_parece_un_numero_de_serie(self):
        for texto in ('', 'AB1', 'ABCDEFG', 'ab<c1234', '-ABC1234', 'X1' * 30):
            with self.subTest(texto=texto):
                self.assertEqual(h.serie(texto), '')
        self.assertEqual(h.serie(' abc 1234 '), 'ABC1234')


class LoQueDiceSinEntrar(SimpleTestCase):
    def test_raiz_de_redfish_de_dell(self):
        raiz = {'@odata.id': '/redfish/v1', 'Vendor': 'Dell', 'Product': 'Integrated Dell Remote Access Controller',
                'Oem': {'Dell': {'ServiceTag': 'abc1234', 'IsBranded': 0}}}
        self.assertEqual(h.de_redfish(json.dumps(raiz).encode()), {
            'fabricante': 'Dell', 'producto': 'Integrated Dell Remote Access Controller', 'num_serie': 'ABC1234'})

    def test_raiz_de_redfish_de_hpe(self):
        raiz = {'Vendor': 'HPE', 'Oem': {'Hpe': {
            'Manager': [{'FQDN': 'srv01-ilo.example.org', 'ManagerType': 'iLO 5', 'ManagerFirmwareVersion': '2.10'}],
            'Sessions': {'ServerName': 'srv01.example.org'}}}}
        self.assertEqual(h.de_redfish(json.dumps(raiz).encode()), {
            'fabricante': 'HPE', 'producto': 'iLO 5', 'nombre_bmc': 'srv01-ilo.example.org', 'firmware': '2.10',
            'nombre': 'srv01.example.org'})

    def test_lo_que_no_es_redfish(self):
        for cuerpo in (b'', b'<html></html>', b'[1, 2]', b'{"Vendor": ["x"]}', b'{' * 100000):
            with self.subTest(cuerpo=cuerpo[:20]):
                self.assertEqual(h.de_redfish(cuerpo), {})

    def test_xml_del_ilo(self):
        xml = (b'<?xml version="1.0"?><RIMP><HSI><SBSN>AB12345678 </SBSN><SPN>ProLiant DL360 Gen10</SPN></HSI>'
               b'<MP><PN>Integrated Lights-Out 5 (iLO 5)</PN><FWRI>2.10</FWRI></MP></RIMP>')
        self.assertEqual(h.de_xmldata(xml), {'num_serie': 'AB12345678', 'modelo': 'ProLiant DL360 Gen10',
                                             'producto': 'Integrated Lights-Out 5 (iLO 5)', 'firmware': '2.10',
                                             'fabricante': 'HPE'})

    def test_un_xml_con_dtd_o_entidades_no_se_lee(self):
        for xml in (b'<?xml version="1.0"?><!DOCTYPE RIMP [<!ENTITY a "x">]><RIMP><HSI><SBSN>&a;</SBSN></HSI></RIMP>',
                    b'<OTRO><HSI><SBSN>AB12345678</SBSN></HSI></OTRO>', b'no es xml', b'<RIMP>' + b'x' * 70000):
            with self.subTest(xml=xml[:30]):
                self.assertEqual(h.de_xmldata(xml), {})

    def test_se_junta_lo_primero_que_dice_cada_cosa(self):
        junto = h.junta([('xmldata', {'num_serie': 'AB12345678', 'producto': 'iLO 5'}),
                         ('redfish', {'num_serie': 'OTRO1234', 'nombre': 'srv01'})])
        self.assertEqual(junto, {'num_serie': 'AB12345678', 'producto': 'iLO 5', 'nombre': 'srv01',
                                 'fuentes': {'num_serie': 'xmldata', 'producto': 'xmldata', 'nombre': 'redfish'}})
        self.assertEqual(h.junta([]), {})

    def test_lo_que_llega_de_fuera_se_limpia(self):
        llega = {'num_serie': 'abc1234', 'producto': 'iDRAC\x00 9', 'otra': 'x', 'modelo': 5,
                 'fuentes': {'num_serie': 'redfish', 'producto': 'inventada', 'otra': 'redfish'}}
        self.assertEqual(h.gestion_valida(llega), {'num_serie': 'ABC1234', 'producto': 'iDRAC 9',
                                                   'fuentes': {'num_serie': 'redfish'}})
        self.assertEqual(h.gestion_valida(['x']), {})


class ElNombreDeSuServidor(SimpleTestCase):
    def test_con_lo_de_la_gestion_remota(self):
        for nombre_, servidor in (('srv01-idrac.example.org', 'srv01'), ('SRV02-ILO', 'srv02'),
                                  ('idrac-srv03.example.org', 'srv03'), ('srv04_bmc', 'srv04'),
                                  ('srv05-mgmt2', 'srv05')):
            with self.subTest(nombre=nombre_):
                self.assertEqual(h.servidor_de(nombre_), servidor)

    def test_sin_ello_o_el_de_fabrica(self):
        for nombre_ in ('', 'srv01', 'idrac-abc1234.example.org', 'iloab12345678', 'web-ilox', 'x-idrac'):
            with self.subTest(nombre=nombre_):
                self.assertEqual(h.servidor_de(nombre_), '')


class LasPistas(SimpleTestCase):
    def test_del_html(self):
        html = '<html><head><title>Login</title><script src="/js/idrac.js"></script></head></html>'
        self.assertIn('idrac', h.pistas_del_html(html))
        self.assertEqual(h.pistas_del_html(''), ())

    def test_solo_las_que_valen(self):
        self.assertEqual(h.pistas_validas(['idrac', 'idrac', 'a b', '<x>', 5, 'x' * 31, 'ilo']), ('idrac', 'ilo'))
        self.assertEqual(len(h.pistas_validas([f'p{i}' for i in range(100)])), h.PISTAS)

    def test_del_certificado(self):
        k = clave()
        der, _ = firma(nombre('idrac-abc1234', 'Dell Inc.'), k, nombre('Emisor de pruebas'), k)
        sujeto, emisor = h.del_certificado(der)
        self.assertIn('CN=idrac-abc1234', sujeto)
        self.assertEqual(emisor, 'CN=Emisor de pruebas')
        self.assertEqual(h.del_certificado(b'no es un certificado'), ('', ''))
