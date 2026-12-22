"""
Pruebas del núcleo: todas las páginas de todos los módulos se abren, el menú, la búsqueda global, el registro de
cambios, las notas, los formularios, los permisos de los grupos, el primer acceso, los campos de red de
PostgreSQL y la caducidad de licencias y certificados.
"""
import io
import ipaddress
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode

import pghistory
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion, Despliegue
from certificados.models import Certificado
from licencias.models import AsignacionLicencia, Licencia
from maquinas.models import MAC, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo
from perifericos.models import Periferico, TipoPeriferico
from personas.models import Contacto, GrupoContactos
from red.models import VRF, DireccionIP, Rango, Segmento
from ubicaciones.models import Sede, Ubicacion

from . import caducidad, iconos
from .acceso import ip_cliente
from .campos import CidrField, InetField, MacField, normaliza_mac
from .ficha import hace, url_de
from .historial import eventos
from .menu import secciones
from .models import URL_PROYECTO, Ajustes, Etiqueta, Nota
from .pruebas import PruebaWeb
from .templatetags.inventario import marca_menu


def objetos(d):
    """(modelo, objeto de ejemplo) de todo lo que tiene páginas propias."""
    return [
        (Etiqueta, d.etiqueta), (Sede, d.sede), (Ubicacion, d.cpd), (Fabricante, d.dell), (Modelo, d.modelo_pc),
        (CategoriaMaquina, d.categorias['Servidor']), (Cluster, d.cluster),
        (Maquina, d.esxi), (Maquina, d.vm), (Maquina, d.pc), (MAC, d.mac_pc),
        (VRF, d.vrf), (Segmento, d.segmento), (Segmento, d.contenedor), (Segmento, d.segmento_sin), (Rango, d.dhcp),
        (DireccionIP, d.ip_pc), (DireccionIP, d.ip_revisar), (DireccionIP, d.ip_candidata), (DireccionIP, d.ip_vrf),
        (GrupoContactos, d.grupo), (Contacto, d.lucia), (Contacto, d.inigo),
        (Aplicacion, d.wiki), (Despliegue, d.despliegue),
        (Licencia, d.licencia_caducada), (Licencia, d.licencia_pronto), (AsignacionLicencia, d.asig_licencia),
        (Certificado, d.certificado), (Periferico, d.monitor), (Periferico, d.camara),
    ]


class Paginas(PruebaWeb):
    """Cada lista, alta, ficha, edición, borrado (la página de confirmar) e historial se abre sin errores."""

    def test_listas_y_altas(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        for modelo in {m for m, _ in objetos(self.d)}:
            with self.subTest(modelo=modelo.__name__):
                self.abre(url_de(modelo, 'lista'))
                self.abre(url_de(modelo, 'lista') + '?q=prueba')
                self.abre(url_de(modelo, 'nuevo'))
                # al filtrar, htmx pide solo la tabla
                r = self.abre(url_de(modelo, 'lista') + '?q=a', HTTP_HX_REQUEST='true')
                self.assertNotIn('<html', r.content.decode().lower())

    def test_fichas(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        for modelo, o in objetos(self.d):
            with self.subTest(objeto=f'{modelo.__name__} {o}'):
                r = self.abre(o.get_absolute_url())
                self.assertContains(r, str(o)[:20])
                self.abre(url_de(modelo, 'editar', o.pk))
                self.abre(url_de(modelo, 'borrar', o.pk))
                self.abre(url_de(modelo, 'historial', o.pk))

    def test_pestanas_propias(self):
        s, ip = self.d.segmento, self.d.ip_pc
        for url in (reverse('red:segmento_ocupacion', args=[s.pk]),
                    reverse('red:segmento_ocupacion', args=[self.d.segmento_sin.pk]),
                    reverse('red:segmento_ocupacion', args=[self.d.contenedor.pk]),
                    reverse('escaner:segmento_avisos', args=[s.pk]),
                    reverse('escaner:segmento_conflictos', args=[s.pk]),
                    reverse('escaner:segmento_conflictos', args=[s.pk]) + '?revisados=1',
                    reverse('escaner:segmento_cambios', args=[s.pk]),
                    reverse('escaner:segmento_cambios', args=[s.pk]) + '?dias=no-es-numero',
                    reverse('escaner:ip_historico', args=[ip.pk]), reverse('escaner:ip_avisos', args=[ip.pk]),
                    reverse('escaner:ip_avisos', args=[self.d.ip_revisar.pk])):
            with self.subTest(url=url):
                self.abre(url)

    def test_listas_con_filtros(self):
        d = self.d
        urls = [
            reverse('maquinas:maquina_lista') + '?tipo=fisica', reverse('maquinas:maquina_lista') + '?tipo=virtual',
            reverse('maquinas:maquina_lista') + '?sin_responsable=true&sin_ip=true',
            reverse('maquinas:maquina_lista') + f'?host={d.esxi.pk}',
            reverse('maquinas:mac_lista') + f'?maquina={d.pc.pk}', reverse('maquinas:mac_lista') + '?sin_maquina=true',
            reverse('red:direccionip_lista') + f'?maquina={d.pc.pk}',
            reverse('red:direccionip_lista') + f'?segmento={d.segmento.pk}&estado=asignada',
            reverse('red:direccionip_lista') + '?actividad=reciente', reverse('red:direccionip_lista') + '?actividad=inactiva',
            reverse('red:direccionip_lista') + '?actividad=dudosa&sin_maquina=true',
            reverse('licencias:licencia_lista') + '?situacion=renovar',
            reverse('licencias:licencia_lista') + '?situacion=caducada',
            reverse('licencias:asignacionlicencia_lista') + '?destino=usuario',
            reverse('licencias:asignacionlicencia_lista') + f'?destino=maquina&maquina={d.vm.pk}',
            reverse('certificados:certificado_lista') + f'?situacion=pronto&maquinas={d.vm.pk}',
            reverse('perifericos:periferico_lista') + f'?tipo={d.tipo_monitor.pk}&responsable={d.lucia.pk}',
            reverse('perifericos:periferico_lista') + '?sin_responsable=true',
            reverse('maquinas:maquina_lista') + f'?responsable={d.lucia.pk}&estado=todas',
            reverse('aplicaciones:despliegue_lista') + f'?aplicacion={d.wiki.pk}',
        ]
        for url in urls:
            with self.subTest(url=url):
                self.abre(url)

    def test_lista_filtrada_por_rol(self):
        r = self.abre(reverse('maquinas:maquina_lista') + '?tipo=fisica&categoria_nombre=Sobremesa')
        self.assertContains(r, 'OFICINAPC042')
        self.assertNotContains(r, 'esxi01')

    def test_boton_anadir_lleva_los_filtros(self):
        r = self.abre(reverse('maquinas:mac_lista') + f'?maquina={self.d.pc.pk}')
        self.assertEqual(r.context['url_nuevo'], reverse('maquinas:mac_nuevo') + f'?maquina={self.d.pc.pk}')

    def test_otras_paginas(self):
        for url in ('/', reverse('escaner:escaner'), reverse('escaner:escaner') + '?tipo=B',
                    reverse('escaner:conflictos'), reverse('escaner:conflictos') + '?revisados=1',
                    reverse('nucleo:registro'), reverse('password_change'), '/admin/'):
            with self.subTest(url=url):
                self.abre(url)


class Menu(PruebaWeb):
    def test_todas_las_opciones_se_abren(self):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        for _, _, opciones in secciones():
            for texto, nombre, filtros, *_ in opciones:
                pares = parse_qsl(filtros)
                url = reverse(nombre) + (f'?{urlencode(pares)}' if pares else '')
                with self.subTest(opcion=texto):
                    self.abre(url)

    def test_marca_la_opcion_mas_concreta(self):
        # la lista de las Surface físicas marca la opción de la categoría (no «Equipos físicos»)
        r = self.abre(reverse('maquinas:maquina_lista') + '?tipo=fisica&categoria_nombre=Surface')
        self.assertEqual(r.context['menu_url_activa'],
                         reverse('maquinas:maquina_lista') + '?' + urlencode({'categoria_nombre': 'Surface'}))

    def test_sin_permisos_no_ve_opciones(self):
        self.client.force_login(get_user_model().objects.create_user('sinpermisos', '', None))
        r = self.abre('/')
        textos = [e['texto'] for s in r.context['menu'] for e in s['entradas']]
        self.assertEqual(textos, ['Inicio', 'Registro de cambios'])

    def secciones(self, url):
        """El menú de una página, ya marcado (lo que pinta la plantilla), por título de sección."""
        r = self.abre(url)
        marcado = marca_menu(r.context['menu'], r.context['menu_url_activa'], r.context['menu_clave'])
        return {s['titulo']: s for s in marcado}

    def test_ips_con_sus_segmentos(self):
        secciones = self.secciones('/')
        self.assertNotIn('Escáner', secciones)                      # va dentro de IPs
        ips = secciones['IPs']['entradas']
        self.assertEqual([e['texto'] for e in ips], ['Segmentos', 'Conflictos de IP', 'Puertos abiertos', 'Avisos del escáner'])
        # los segmentos por red (los de la tabla global primero), con su descripción
        # solo los marcados «En el menú» (el contenedor de los datos de prueba no lo está)
        self.assertEqual([(h['texto'], h['detalle']) for h in ips[0]['hijos']],
                         [('10.20.0.0/23', 'Red principal'), ('192.168.50.0/24', 'Sin cobertura del escáner')])
        # VRF solo con «Usa VRF» en Ajustes
        self.assertNotIn('VRF', [e['texto'] for e in secciones['Catálogos']['entradas']])
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})
        self.assertEqual([e['texto'] for e in self.secciones('/')['Catálogos']['entradas']][-2:], ['Rangos y DHCP', 'VRF'])

    def test_marca_el_segmento_en_el_que_se_esta(self):
        d = self.d
        for url in (d.segmento.get_absolute_url(), reverse('red:segmento_ocupacion', args=[d.segmento.pk]),
                    reverse('escaner:segmento_avisos', args=[d.segmento.pk]), url_de(Segmento, 'editar', d.segmento.pk),
                    d.ip_pc.get_absolute_url(), reverse('escaner:ip_historico', args=[d.ip_pc.pk]),
                    reverse('red:direccionip_lista') + f'?segmento={d.segmento.pk}'):
            with self.subTest(url=url):
                ips = self.secciones(url)['IPs']
                segmentos = ips['entradas'][0]
                self.assertTrue(ips['abierta'] and segmentos['dentro'])
                self.assertEqual([h['texto'] for h in segmentos['hijos'] if h['activo']], ['10.20.0.0/23'])
        # en la lista de segmentos se marca "Segmentos"; en los conflictos, su opción
        self.assertTrue(self.secciones(reverse('red:segmento_lista'))['IPs']['entradas'][0]['activo'])
        self.assertTrue(self.secciones(reverse('escaner:conflictos'))['IPs']['entradas'][1]['activo'])

    def test_lista_plegable(self):
        r = self.abre(self.d.ip_pc.get_absolute_url())
        self.assertContains(r, 'data-bs-target="#menu-redsegmento"')
        self.assertContains(r, 'data-recordar="redsegmento" data-actual="1"')    # la de la página: siempre abierta
        self.assertNotContains(self.abre(reverse('nucleo:registro')), 'data-actual="1"')


class Inicio(PruebaWeb):
    def test_resumen(self):
        r = self.abre('/')
        self.assertEqual(r.context['total_ips'], DireccionIP.objects.count())
        pendientes = {p['texto']: p for p in r.context['pendientes']}
        self.assertEqual(pendientes['IPs a revisar']['n'], 1)
        self.assertEqual(pendientes['Candidatas a liberar']['n'], 1)
        # una licencia caducada y otra que caduca pronto: en rojo porque ya hay una caducada
        self.assertEqual((pendientes['Licencias por renovar']['n'], pendientes['Licencias por renovar']['color']), (2, 'red'))
        self.assertEqual((pendientes['Certificados por renovar']['n'], pendientes['Certificados por renovar']['color']),
                         (1, 'orange'))
        self.assertEqual((r.context['n_fisicas'], r.context['n_virtuales']), (2, 1))
        # el contenedor no sale en la ocupación
        self.assertNotIn(self.d.contenedor, [s['s'] for s in r.context['segmentos']])


class PrimerosPasos(PruebaWeb):
    def pasos(self, usuario=None):
        if usuario:
            self.client.force_login(usuario)
        return self.abre('/').context['primeros_pasos']

    def test_salen_hasta_que_esta_todo_hecho(self):
        p = self.pasos()
        self.assertEqual([x['titulo'] for x in p['pasos'] if not x['hecho']],
                         ['El nombre y el logo de tu organización', 'Las cuentas de tus compañeros'])
        self.assertContains(self.abre('/'), 'Primeros pasos')
        Ajustes.objects.update_or_create(pk=1, defaults={'nombre': 'Ayuntamiento de Ejemplo'})
        self.assertEqual(self.pasos()['hechos'], 6)
        get_user_model().objects.create_user('companera', '', None)
        self.assertIsNone(self.pasos())
        self.assertNotContains(self.abre('/'), 'Primeros pasos')

    def test_solo_los_ve_quien_cambia_los_ajustes_y_se_pueden_ocultar(self):
        self.assertIsNone(self.pasos(self.usuario_con_grupo('Uso diario')))
        self.client.post(reverse('nucleo:ocultar_primeros_pasos'))
        self.assertTrue(Ajustes.actuales().primeros_pasos)          # sin permiso, nada (403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('nucleo:ocultar_primeros_pasos')).status_code, 405)
        self.assertRedirects(self.client.post(reverse('nucleo:ocultar_primeros_pasos')), '/')
        self.assertIsNone(self.pasos())
        self.assertFalse(Ajustes.actuales().primeros_pasos)


class Busqueda(PruebaWeb):
    def busca(self, texto):
        return self.abre(reverse('buscar') + '?' + urlencode({'q': texto}))

    def titulos(self, r):
        return {g['titulo']: [f['texto'] for f in g['filas']] for g in r.context['grupos']}

    def test_ip_exacta_va_a_su_ficha(self):
        r = self.client.get(reverse('buscar') + '?q=10.20.0.145')
        self.assertRedirects(r, self.d.ip_vm.get_absolute_url())

    def test_ip_repetida_en_otro_vrf_salen_las_dos(self):
        self.assertEqual(len(self.titulos(self.busca('10.20.0.171'))['Direcciones IP']), 2)

    def test_principio_de_ip_y_segmento_que_la_contiene(self):
        grupos = self.titulos(self.busca('10.20.0.1'))
        self.assertIn('10.20.0.171', grupos['Direcciones IP'])
        self.assertIn('10.20.0.145', grupos['Direcciones IP'])
        self.assertNotIn('10.20.0.200', grupos['Direcciones IP'])
        self.assertIn('10.20.0.0/23', grupos['Segmentos'])

    def test_nombre_por_parecido_y_sin_tildes(self):
        self.assertIn('OFICINAPC042', self.titulos(self.busca('pc042'))['Máquinas'])
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», no salen VRF
        self.assertIn('Gestión', self.titulos(self.busca('gestion'))['VRF'])

    def test_mac_escrita_de_cualquier_forma(self):
        for texto in ('02aabbccdd01', '02-AA-BB-CC-DD-01', '02aa.bbcc'):
            with self.subTest(mac=texto):
                self.assertIn('02:AA:BB:CC:DD:01', self.titulos(self.busca(texto))['MACs'])
        self.assertIn('10.20.0.171', self.titulos(self.busca('02aabbccdd01'))['IPs vistas con esa MAC'])

    def test_licencias_certificados_y_perifericos(self):
        self.assertIn('FortiGuard UTP', self.titulos(self.busca('fortiguard'))['Licencias'])
        self.assertIn('web.example.org', self.titulos(self.busca('antigua'))['Certificados'])    # por otro nombre (SAN)
        self.assertIn(str(self.d.monitor), self.titulos(self.busca('MON-0001'))['Periféricos'])

    def test_vacia_y_sin_resultados(self):
        self.assertEqual(self.busca('').context['total'], 0)
        self.assertEqual(self.busca('zzzz-no-existe').context['grupos'], [])

    def test_personas_por_nombre_con_o_sin_tildes(self):
        for texto in ('Lucía', 'lucia', 'LUCIA PRUEBAS', 'Íñigo', 'inigo'):
            with self.subTest(texto):
                personas = self.titulos(self.busca(texto))['Personas']
                self.assertTrue(any('Lucía Pruebas' in p or 'Íñigo Ejemplo' in p for p in personas), personas)
        self.assertIn('inigo.ejemplo · Íñigo Ejemplo', self.titulos(self.busca('inigo'))['Personas'])

    def test_personas_por_un_trozo_y_por_parecido(self):
        self.assertIn('lucia.pruebas · Lucía Pruebas', self.titulos(self.busca('prueb'))['Personas'])
        # con una letra cambiada, por parecido (pg_trgm), sin tildes
        self.assertIn('lucia.pruebas · Lucía Pruebas', self.titulos(self.busca('lucia prvebas'))['Personas'])

    def test_personas_por_login_correo_y_mas(self):
        Contacto.objects.filter(pk=self.d.inigo.pk).update(codigo='EMP-0099', telefono='600000099',
                                                           cargo='Técnico de sistemas', empresa=self.d.proveedor)
        for texto in ('lucia.pruebas', 'lucia.pruebas@example', 'EMP-0099', '600000099', 'tecnico de sistemas',
                      'Soporte Ejemplo'):
            with self.subTest(texto):
                personas = self.titulos(self.busca(texto)).get('Personas', [])
                self.assertTrue(personas, texto)
        # su detalle: correo · cargo · empresa
        grupo = next(g for g in self.busca('EMP-0099').context['grupos'] if g['titulo'] == 'Personas')
        self.assertEqual(grupo['filas'][0]['detalle'], 'Técnico de sistemas · Soporte Ejemplo S.L.')
        grupo = next(g for g in self.busca('lucia.pruebas').context['grupos'] if g['titulo'] == 'Personas')
        self.assertEqual(grupo['filas'][0]['detalle'], 'lucia.pruebas@example.org')

    def test_la_que_ya_no_esta_lo_dice(self):
        Contacto.objects.filter(pk=self.d.inigo.pk).update(activo=False)
        grupo = next(g for g in self.busca('inigo').context['grupos'] if g['titulo'] == 'Personas')
        self.assertIn('ya no está', grupo['filas'][0]['detalle'])

    def test_personas_solo_para_quien_puede_verlas(self):
        from django.contrib.auth.models import Permission
        u = get_user_model().objects.create_user('sin.personas', '', None)
        u.user_permissions.add(Permission.objects.get(codename='view_maquina'))
        self.client.force_login(u)
        titulos = self.titulos(self.busca('lucia'))
        self.assertNotIn('Personas', titulos)
        self.assertNotIn('Grupos de personas', self.titulos(self.busca('Unidad de Pruebas')))
        u.user_permissions.add(Permission.objects.get(codename='view_contacto'))
        u = get_user_model().objects.get(pk=u.pk)
        self.client.force_login(u)
        self.assertIn('Personas', self.titulos(self.busca('lucia')))

    def test_grupos_aplicaciones_software_y_accesos(self):
        from maquinas.models import Acceso
        Acceso.objects.create(maquina=self.d.esxi, tipo='web', direccion='https://bmc-esxi01.example.org')
        self.assertIn('Unidad de Pruebas', self.titulos(self.busca('unidad de prueb'))['Grupos de personas'])
        self.assertIn('WIKI', self.titulos(self.busca('wiki'))['Aplicaciones'])
        self.assertIn('WIKI', self.titulos(self.busca('wiki.example.org'))['Aplicaciones'])       # por su URL
        self.assertTrue(self.titulos(self.busca('tomcat'))['Software'])
        accesos = self.titulos(self.busca('bmc-esxi01'))['Accesos']
        self.assertEqual(len(accesos), 1)

    def test_sistemas_operativos_tipos_de_periferico_lineas_e_imei(self):
        from maquinas.models import Maquina, SistemaOperativo
        from prestamos.models import LineaMovil
        SistemaOperativo.objects.create(nombre='Sistema de la búsqueda 11', familia='linux')
        Maquina.objects.create(nombre='MOVIL-BUSQUEDA', imei='350000000000014')
        LineaMovil.objects.create(numero='+447700900401', extension='7401')
        self.assertIn('Sistema de la búsqueda 11', self.titulos(self.busca('sistema de la busqueda'))[
            'Sistemas operativos'])
        self.assertIn('Monitor', self.titulos(self.busca('monitor'))['Tipos de periférico'])
        self.assertIn('MOVIL-BUSQUEDA', self.titulos(self.busca('35 0000 0000 0001 4'))['Máquinas'])     # el IMEI
        for texto in ('+447700900401', '447700900401', '7401'):
            with self.subTest(texto):
                self.assertIn('+447700900401', self.titulos(self.busca(texto))['Líneas móviles'])


class Registro(PruebaWeb):
    def test_cambios_y_filtros(self):
        url = reverse('nucleo:registro')
        r = self.abre(url + '?dias=30')
        self.assertGreater(r.context['total'], 20)
        self.assertIn('Pruebas', {f['quien'] for f in r.context['filas']})
        self.assertIn('Datos de ejemplo', {f['motivo'] for f in r.context['filas']})
        r = self.abre(url + '?tipo=red.segmento&dias=1')
        self.assertEqual({f['tipo'] for f in r.context['filas']}, {'Segmento'})
        r = self.abre(url + '?' + urlencode({'autor': 'Escáner'}))
        self.assertEqual(r.context['filas'], [])
        r = self.abre(url + f'?autor=u{self.admin.pk}&dias=no-es-numero')
        self.assertEqual(r.context['dias'], 7)

    def test_cambio_desde_la_web_lleva_el_usuario(self):
        antes = self.d.dell.nombre
        r = self.client.post(url_de(Fabricante, 'editar', self.d.dell.pk), {'nombre': f'{antes} Technologies'})
        self.assertEqual(r.status_code, 302)
        cambio = eventos(Fabricante.objects.get(pk=self.d.dell.pk))[0]
        self.assertEqual((cambio['accion'], cambio['quien']), ('Cambio', 'Admin'))
        self.assertIn(('Nombre', antes, f'{antes} Technologies'), cambio['cambios'])

    def test_borrado_sale_en_el_registro(self):
        with pghistory.context(usuario='Pruebas', motivo='Ya no existe'):
            self.d.inigo.delete()
        r = self.abre(reverse('nucleo:registro') + '?tipo=personas.contacto')
        baja = next(f for f in r.context['filas'] if f['accion'] == 'delete')
        self.assertEqual((baja['nombre'], baja['motivo'], baja['url']), ('Íñigo Ejemplo', 'Ya no existe', None))


class Notas(PruebaWeb):
    def nota(self, **datos):
        tipo = ContentType.objects.get_for_model(Maquina)
        return self.client.post(reverse('nucleo:nota_nueva'), {'tipo_objeto': tipo.pk, 'id_objeto': self.d.pc.pk, **datos})

    def ultima(self):
        return Nota.objects.filter(id_objeto=self.d.pc.pk).first()

    def test_anadir_nota(self):
        r = self.nota(texto='  Monitor nuevo  ', tipo='aviso')
        self.assertRedirects(r, url_de(Maquina, 'historial', self.d.pc.pk))
        nota = self.ultima()
        self.assertEqual((nota.texto, nota.color, nota.autor), ('Monitor nuevo', 'yellow', 'Admin'))
        r = self.abre(url_de(Maquina, 'historial', self.d.pc.pk))
        self.assertContains(r, 'Monitor nuevo')
        self.assertContains(r, 'Cambiado el disco')

    def test_tipo_inventado_queda_en_informacion(self):
        self.nota(texto='Hola', tipo='<script>')
        self.assertEqual(self.ultima().tipo, 'info')

    def test_vacia_no_se_guarda_y_get_no_vale(self):
        antes = Nota.objects.count()
        self.nota(texto=' ')
        self.assertEqual(Nota.objects.count(), antes)
        self.assertEqual(self.client.get(reverse('nucleo:nota_nueva')).status_code, 403)

    def test_datos_malos(self):
        url = reverse('nucleo:nota_nueva')
        self.assertEqual(self.client.post(url, {'texto': 'x'}).status_code, 400)
        self.assertEqual(self.nota(texto='x', id_objeto='abc').status_code, 400)
        self.assertEqual(self.nota(texto='x', id_objeto=999999).status_code, 400)
        # algo que no es del inventario (una cuenta de la aplicación): no
        cuentas = ContentType.objects.get_for_model(get_user_model())
        r = self.client.post(url, {'tipo_objeto': cuentas.pk, 'id_objeto': self.admin.pk, 'texto': 'x'})
        self.assertEqual(r.status_code, 403)


class Formularios(PruebaWeb):
    """Altas, cambios y borrados por la web, con las comprobaciones de cada modelo."""

    def test_alta_de_ip_sin_mascara_toma_la_del_segmento(self):
        r = self.client.post(url_de(DireccionIP, 'nuevo'), {'direccion': '10.20.0.77', 'estado': 'asignada'})
        ip = DireccionIP.objects.get(direccion__host_es='10.20.0.77')
        self.assertRedirects(r, ip.get_absolute_url())
        self.assertEqual(str(ip.direccion), '10.20.0.77/23')

    def test_ip_repetida_en_el_mismo_vrf(self):
        r = self.client.post(url_de(DireccionIP, 'nuevo'), {'direccion': '10.20.0.171/24', 'estado': 'asignada'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Esa dirección IP ya está registrada en ese VRF.')

    def test_segmento_con_bits_de_equipo(self):
        r = self.client.post(url_de(Segmento, 'nuevo'), {'red': '10.20.2.5/23', 'estado': 'activo'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '10.20.2.0/23')    # le propone la red correcta

    def test_rangos_que_se_solapan(self):
        r = self.client.post(url_de(Rango, 'nuevo'), {'inicio': '10.20.1.250', 'fin': '10.20.1.252', 'uso': 'reservado'})
        self.assertContains(r, 'Se solapa con otro rango del mismo VRF.')

    def test_rango_dentro_de_un_solo_segmento(self):
        for inicio, fin, error in (('172.31.0.1', '172.31.0.9', 'no está dentro de ningún segmento'),
                                   ('10.20.1.200', '10.20.2.10', 'cruza dos segmentos')):
            with self.subTest(error):
                r = self.client.post(url_de(Rango, 'nuevo'), {'inicio': inicio, 'fin': fin, 'uso': 'reservado'})
                self.assertContains(r, error)

    def test_alta_de_maquina_y_volver(self):
        datos = {'tipo': 'virtual', 'nombre': 'vm-nueva', 'estado': 'activa', 'host': self.d.esxi.pk}
        r = self.client.post(url_de(Maquina, 'nuevo') + '?volver=/maquinas/?tipo=virtual', datos)
        self.assertRedirects(r, '/maquinas/?tipo=virtual')
        self.assertEqual(Maquina.objects.get(nombre='vm-nueva').host, self.d.esxi)

    def test_volver_no_lleva_a_otra_web(self):
        r = self.client.post(url_de(Fabricante, 'nuevo') + '?volver=https://otra-web.example.com/', {'nombre': 'HP'})
        self.assertRedirects(r, Fabricante.objects.get(nombre='HP').get_absolute_url())

    def test_fisica_alojada_en_otra(self):
        datos = {'tipo': 'fisica', 'nombre': 'pc-raro', 'estado': 'activa', 'host': self.d.esxi.pk}
        r = self.client.post(url_de(Maquina, 'nuevo'), datos)
        self.assertContains(r, 'Solo una máquina virtual puede estar alojada en otra.')
        self.assertFalse(Maquina.objects.filter(nombre='pc-raro').exists())

    def test_valores_iniciales_desde_la_url(self):
        r = self.abre(url_de(MAC, 'nuevo') + f'?maquina={self.d.pc.pk}&inventado=1')
        self.assertEqual(r.context['form'].initial['maquina'], str(self.d.pc.pk))
        self.assertNotIn('inventado', r.context['form'].initial)

    def test_borrar(self):
        r = self.client.post(url_de(Etiqueta, 'borrar', self.d.etiqueta.pk))
        self.assertRedirects(r, url_de(Etiqueta, 'lista'))
        self.assertFalse(Etiqueta.objects.filter(pk=self.d.etiqueta.pk).exists())

    def test_borrar_algo_que_se_usa(self):
        rol = self.d.categorias['Sobremesa']
        r = self.client.post(url_de(CategoriaMaquina, 'borrar', rol.pk), follow=True)
        self.assertRedirects(r, rol.get_absolute_url())
        self.assertContains(r, 'No se puede borrar: lo usan Máquina «OFICINAPC042»')
        self.assertTrue(CategoriaMaquina.objects.filter(pk=rol.pk).exists())


class Permisos(PruebaWeb):
    def test_sin_entrar_va_al_login(self):
        self.client.logout()
        for url in ('/', url_de(Maquina, 'lista'), reverse('buscar'), reverse('escaner:escaner')):
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 302)
                self.assertTrue(r['Location'].startswith(reverse('login')))

    def test_sin_permisos(self):
        self.client.force_login(get_user_model().objects.create_user('nadie', '', None))
        self.abre(url_de(Maquina, 'lista'), 403)
        self.abre(self.d.pc.get_absolute_url(), 403)
        self.abre(reverse('escaner:escaner'), 403)

    def test_solo_lectura(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.abre(url_de(Maquina, 'lista'))
        self.abre(self.d.pc.get_absolute_url())
        self.abre(url_de(Maquina, 'nuevo'), 403)
        self.abre(url_de(Maquina, 'editar', self.d.pc.pk), 403)
        self.assertEqual(self.client.post(url_de(Maquina, 'borrar', self.d.pc.pk)).status_code, 403)
        self.assertEqual(self.client.post(reverse('escaner:aviso_revisar', args=[self.d.aviso.pk])).status_code, 403)
        self.abre('/admin/', 302)

    def test_uso_diario(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        for url in (url_de(Maquina, 'nuevo'), url_de(DireccionIP, 'nuevo'), url_de(Licencia, 'nuevo'),
                    url_de(Periferico, 'editar', self.d.monitor.pk)):
            with self.subTest(url=url):
                self.abre(url)
        for url in (url_de(Segmento, 'nuevo'), url_de(Rango, 'nuevo'), url_de(CategoriaMaquina, 'nuevo'),
                    url_de(Sede, 'editar', self.d.sede.pk)):
            with self.subTest(url=url):
                self.abre(url, 403)
        self.assertEqual(self.client.post(reverse('escaner:aviso_revisar', args=[self.d.aviso.pk])).status_code, 302)


@override_settings(SECURE_SSL_REDIRECT=False, INVENTARIO_PRIMER_ACCESO=['192.0.2.10'])
class PrimerAcceso(TestCase):
    url = '/cuentas/primer-acceso/'
    datos = {'usuario': 'admin', 'nombre': 'Administración', 'clave1': 'caballo-bateria-grapa',
             'clave2': 'caballo-bateria-grapa'}

    @override_settings(INVENTARIO_PROXIES=['127.0.0.1'])
    def test_ip_del_cliente(self):
        f = RequestFactory()
        self.assertEqual(ip_cliente(f.get('/', REMOTE_ADDR='192.0.2.1')), '192.0.2.1')
        # la última de X-Forwarded-For es la que pone nuestro proxy; las anteriores las puede inventar cualquiera
        self.assertEqual(ip_cliente(f.get('/', HTTP_X_FORWARDED_FOR='192.0.2.10, 192.0.2.99')), '192.0.2.99')
        # y solo si viene del proxy (nucleo/proxy.py): quien llega directo a gunicorn no la elige
        self.assertEqual(ip_cliente(f.get('/', REMOTE_ADDR='10.254.1.1', HTTP_X_FORWARDED_FOR='192.0.2.10')),
                         '10.254.1.1')

    def test_login_ofrece_el_primer_acceso_solo_desde_su_pc(self):
        r = self.client.get(reverse('login'), REMOTE_ADDR='192.0.2.10')
        self.assertTrue(r.context['primer_acceso'])
        r = self.client.get(reverse('login'), REMOTE_ADDR='192.0.2.99')
        self.assertFalse(r.context['primer_acceso'])
        self.assertTrue(r.context['sin_cuentas'])

    def test_desde_otra_ip(self):
        self.assertEqual(self.client.get(self.url, REMOTE_ADDR='192.0.2.99').status_code, 403)
        # poner la IP buena delante en X-Forwarded-For no sirve
        self.assertEqual(self.client.get(self.url, HTTP_X_FORWARDED_FOR='192.0.2.10, 192.0.2.99').status_code, 403)

    def test_crea_la_cuenta_y_entra(self):
        self.assertEqual(self.client.get(self.url, REMOTE_ADDR='192.0.2.10').status_code, 200)
        r = self.client.post(self.url, self.datos, REMOTE_ADDR='192.0.2.10')
        self.assertRedirects(r, '/')
        usuario = get_user_model().objects.get()
        self.assertTrue(usuario.is_superuser)
        self.assertTrue(usuario.check_password('caballo-bateria-grapa'))
        # en cuanto hay una cuenta, la página ya no existe
        self.client.logout()
        self.assertRedirects(self.client.get(self.url, REMOTE_ADDR='192.0.2.10'), reverse('login'))

    def test_contrasenas_malas(self):
        r = self.client.post(self.url, {**self.datos, 'clave2': 'otra-cosa-distinta'}, REMOTE_ADDR='192.0.2.10')
        self.assertContains(r, 'Las dos contraseñas no coinciden.')
        # las reglas de los ajustes: ni solo números ni menos de 10 caracteres
        for clave in ('1234567890', 'Corta-1'):
            with self.subTest(clave=clave):
                r = self.client.post(self.url, {**self.datos, 'clave1': clave, 'clave2': clave}, REMOTE_ADDR='192.0.2.10')
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.context['form'].non_field_errors())
        self.assertFalse(get_user_model().objects.exists())


class Campos(TestCase):
    """Los campos con los tipos de red de PostgreSQL y sus búsquedas."""

    def test_normaliza_mac(self):
        for texto in ('02-AA-BB-CC-DD-01', '02aa.bbcc.dd01', '02:aa:bb:cc:dd:01', '02AABBCCDD01'):
            self.assertEqual(normaliza_mac(texto), '02:aa:bb:cc:dd:01')
        for malo in ('02:aa:bb', 'no es una mac', '02AABBCCDD0100'):
            with self.subTest(malo=malo), self.assertRaises(ValueError):
                normaliza_mac(malo)

    def test_to_python(self):
        self.assertEqual(InetField().to_python(' 10.20.0.5/23 '), ipaddress.ip_interface('10.20.0.5/23'))
        self.assertIsNone(InetField().to_python(''))
        self.assertEqual(CidrField().to_python('10.20.0.0/23'), ipaddress.ip_network('10.20.0.0/23'))
        self.assertEqual(MacField().to_python('02AABBCCDD01'), '02:aa:bb:cc:dd:01')
        with self.assertRaisesMessage(ValidationError, 'no es una dirección IP válida'):
            InetField().to_python('10.20.300.1')
        with self.assertRaisesMessage(ValidationError, '¿querías decir 10.20.0.0/23?'):
            CidrField().to_python('10.20.0.5/23')
        with self.assertRaisesMessage(ValidationError, 'no es una red válida'):
            CidrField().to_python('hola')
        with self.assertRaisesMessage(ValidationError, 'no es una dirección MAC válida'):
            MacField().to_python('xx')

    def test_busquedas_de_red(self):
        grande = Segmento.objects.create(red=ipaddress.ip_network('10.20.0.0/16'))
        s = Segmento.objects.create(red=ipaddress.ip_network('10.20.0.0/23'))
        ip = DireccionIP.objects.create(direccion=ipaddress.ip_interface('10.20.1.7/23'))
        DireccionIP.objects.create(direccion=ipaddress.ip_interface('192.168.1.7/24'))
        self.assertEqual(list(Segmento.objects.filter(red__contiene='10.20.1.7').order_by('red')), [grande, s])
        self.assertEqual(list(Segmento.objects.filter(red__contiene_estricto='10.20.0.0/23')), [grande])
        self.assertEqual(list(Segmento.objects.filter(red__contiene_alguna=['10.20.1.7', '192.0.2.1'])
                              .order_by('red')), [grande, s])
        self.assertEqual(list(Segmento.objects.filter(red__contiene_alguna=['10.20.9.1', '192.0.2.1'])), [grande])
        self.assertEqual(list(Segmento.objects.filter(red__contiene_alguna=['192.0.2.1'])), [])
        self.assertEqual(list(Segmento.objects.filter(red__dentro_de='10.20.0.0/16').order_by('red')), [grande, s])
        self.assertEqual(list(Segmento.objects.filter(red__dentro_de_estricto='10.20.0.0/16')), [s])
        self.assertEqual(list(DireccionIP.objects.filter(direccion__en_red='10.20.0.0/23')), [ip])
        self.assertEqual(list(DireccionIP.objects.filter(direccion__host_es='10.20.1.7/32')), [ip])
        self.assertEqual(s.padre(), grande)
        self.assertEqual(list(grande.subsegmentos()), [s])
        self.assertEqual(ip.segmento(), s)
        self.assertEqual(list(s.ips()), [ip])


class Caducidad(TestCase):
    def test_situacion(self):
        hoy = timezone.localdate()
        self.assertEqual(caducidad.situacion(None, False), 'vigente')
        self.assertEqual(caducidad.situacion(hoy + timedelta(days=91), False), 'vigente')
        self.assertEqual(caducidad.situacion(hoy + timedelta(days=90), False), 'pronto')
        self.assertEqual(caducidad.situacion(hoy, False), 'pronto')
        self.assertEqual(caducidad.situacion(hoy - timedelta(days=1), False), 'caducada')
        self.assertEqual(caducidad.situacion(hoy - timedelta(days=1), True), 'retirada')

    def test_falta_y_estado(self):
        hoy = timezone.localdate()
        casos = {None: '', 0: 'caduca hoy', 1: 'faltan 1 día', 20: 'faltan 20 días', -1: 'caducó hace 1 día',
                 -3: 'caducó hace 3 días'}
        for dias, texto in casos.items():
            with self.subTest(dias=dias):
                lic = Licencia(producto='x', caducidad=None if dias is None else hoy + timedelta(days=dias))
                self.assertEqual(lic.falta(), texto)
        self.assertEqual(Licencia(producto='x', caducidad=hoy - timedelta(days=1)).get_estado_display(), 'Caducada')
        self.assertEqual(Certificado(nombre_comun='x', caducidad=hoy - timedelta(days=1)).get_estado_display(), 'Caducado')
        self.assertEqual(Certificado(nombre_comun='x', caducidad=hoy, retirado=True).estado, 'retirada')
        self.assertIn('No caduca', caducidad.caducidad_html(Licencia(producto='x')))
        self.assertIn('caduca hoy', caducidad.caducidad_html(Licencia(producto='x', caducidad=hoy)))

    def test_filtros(self):
        hoy = timezone.localdate()
        caducada = Licencia.objects.create(producto='a', caducidad=hoy - timedelta(days=5))
        pronto = Licencia.objects.create(producto='b', caducidad=hoy + timedelta(days=5))
        vigente = Licencia.objects.create(producto='c', caducidad=hoy + timedelta(days=500))
        sin_fecha = Licencia.objects.create(producto='d')
        retirada = Licencia.objects.create(producto='e', caducidad=hoy - timedelta(days=5), retirada=True)

        def filtra(valor):
            return set(caducidad.filtra_situacion(Licencia.objects.all(), valor, 'retirada'))
        self.assertEqual(filtra('caducada'), {caducada})
        self.assertEqual(filtra('pronto'), {pronto})
        self.assertEqual(filtra('renovar'), {caducada, pronto})
        self.assertEqual(filtra('vigente'), {vigente, sin_fecha})
        self.assertEqual(filtra('retirada'), {retirada})
        self.assertEqual(len(filtra('')), 5)
        self.assertEqual(set(Licencia.por_renovar()), {caducada, pronto})
        self.assertEqual(set(Licencia.caducadas()), {caducada})
        self.assertEqual(caducidad.situaciones(Certificado)[3], ('caducada', 'Caducado'))


class DatosDeEjemplo(TestCase):
    def test_carga_una_organizacion_inventada_solo_en_una_base_vacia(self):
        from django.core.management import CommandError, call_command
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        self.assertEqual((Maquina.objects.count(), Contacto.objects.count(), Aplicacion.objects.count()), (54, 22, 6))
        self.assertEqual(Ajustes.actuales().nombre, 'Organización de Ejemplo')
        self.assertFalse(DireccionIP.objects.exclude(mac_vista__isnull=True).exclude(mac_vista__startswith='02:')
                         .exclude(mac_vista__startswith='00:00:5e:00:53:').exists())    # las de la cola: documentación
        r = self.client
        r.force_login(get_user_model().objects.create_superuser('admin', '', None))
        for url in ('/', reverse('red:segmento_lista'), reverse('maquinas:maquina_lista'), reverse('licencias:licencia_lista')):
            self.assertEqual(r.get(url, secure=True).status_code, 200, url)       # sin DEBUG, http manda a https
        with self.assertRaisesMessage(CommandError, 'ya tiene datos'):
            call_command('datos_de_ejemplo', stdout=io.StringIO())


class Utilidades(TestCase):
    def test_hace(self):
        una = timezone.make_aware(datetime(2026, 10, 15, 1, 0))      # la una de la madrugada en Madrid
        tres = timezone.make_aware(datetime(2026, 10, 15, 15, 0))
        self.assertEqual(hace(None), '')
        self.assertEqual(hace(una - timedelta(minutes=5), una), 'hace 5 min')
        self.assertEqual(hace(una - timedelta(hours=3), una), 'ayer 22:00')     # antes decía «hoy 22:00»
        self.assertEqual(hace(tres - timedelta(hours=3), tres), 'hoy 12:00')
        self.assertEqual(hace(una - timedelta(days=3), una), '12/10/2026 (hace 3 días)')

    def test_url_de_lo_que_no_existe(self):
        self.assertIsNone(url_de(Maquina, 'inventada'))


class Iconos(PruebaWeb):
    """Cada máquina con el icono de su rol (o el logo de su plataforma), cada periférico con el de su tipo."""

    def test_por_categoria_tipo_y_plataforma(self):
        d = self.d
        self.assertEqual(d.pc.icono(), ('ti-devices-pc', None))                 # el de su categoría (sin color)
        self.assertEqual(d.vm.icono()[0], 'ti-box')                             # servidor virtual
        self.assertEqual(Maquina(tipo='fisica', categoria=d.categorias['Servidor']).icono()[0], 'ti-server')
        self.assertEqual(Maquina(tipo='virtual', categoria=d.categorias['VDI']).icono()[0], 'ti-box')
        self.assertEqual(Maquina(tipo='fisica', categoria=d.categorias['Surface']).icono()[0], 'ti-device-ipad-horizontal')
        self.assertEqual(Maquina(tipo='fisica').icono(), ('ti-device-unknown', None))     # sin categoría: falta clasificarla
        self.assertEqual(Maquina(tipo='virtual').icono(), ('ti-box', None))
        nuevo = CategoriaMaquina.objects.create(nombre='Quiosco', tipo='usuario')    # sin icono propio: el de su tipo
        self.assertEqual(Maquina(tipo='fisica', categoria=nuevo).icono()[0], 'ti-device-desktop')
        self.assertEqual(Maquina(tipo='virtual', categoria=nuevo).icono()[0], 'ti-box')
        nuevo.icono_propio = 'ti-building-store'
        self.assertEqual(Maquina(tipo='fisica', categoria=nuevo).icono()[0], 'ti-building-store')
        # los hipervisores y los clústeres, con el logo de su plataforma
        self.assertEqual(d.esxi.icono(), ('logo-vmware', None))
        self.assertEqual(d.cluster.icono(), ('logo-vmware', None))
        proxmox = Cluster.objects.create(nombre='Pruebas PVE', plataforma='proxmox')
        self.assertEqual(proxmox.icono()[0], 'logo-proxmox')
        self.assertEqual(Maquina(tipo='fisica', categoria=d.categorias['Hipervisor'], cluster=proxmox).icono()[0], 'logo-proxmox')
        otro = Cluster.objects.create(nombre='Otro', plataforma='hyperv')
        self.assertEqual(Maquina(tipo='fisica', categoria=d.categorias['Hipervisor'], cluster=otro).icono()[0], 'ti-server-2')
        self.assertEqual((d.monitor.icono()[0], d.camara.icono()[0]), ('ti-device-desktop', 'ti-device-computer-camera'))
        microfono = Periferico(tipo=TipoPeriferico.objects.get(nombre='Micrófono'))
        self.assertEqual(microfono.icono()[0], 'ti-microphone')
        docking = TipoPeriferico.objects.create(nombre='Docking')                    # sin icono propio
        self.assertEqual(Periferico(tipo=docking).icono()[0], 'ti-device-usb')

    def test_html(self):
        self.assertEqual(iconos.html('ti-box'), '<i class="ti ti-box" aria-hidden="true"></i>')
        self.assertEqual(iconos.html('ti-box', '7c3aed', clase='me-2'),
                         '<i class="ti ti-box inv-color me-2" style="--c:#7c3aed" aria-hidden="true"></i>')
        self.assertNotIn('style', iconos.html('ti-box', 'red;x'))          # un color que no es hexadecimal no se usa
        logo = iconos.html('logo-vmware')
        self.assertIn('<svg class="inv-icono inv-color" style="--c:#607078"', logo)
        self.assertIn('<title>VMware</title>', logo)

    def test_sistema_operativo(self):
        self.assertEqual(iconos.de_sistema('Windows 11 Pro'), ('ti-brand-windows', '0078d4'))
        self.assertEqual(iconos.de_sistema('VMware ESXi 8.0')[0], 'logo-vmware')
        self.assertIsNone(iconos.de_sistema('FreeBSD 14'))
        self.assertIsNone(iconos.de_sistema(''))

    def test_en_las_paginas(self):
        pc = 'ti ti-devices-pc'
        vmware = 'class="inv-icono inv-color me-2" style="--c:#607078"'
        lista = self.abre(reverse('maquinas:maquina_lista')).content.decode()
        self.assertIn(f'{pc} me-2', lista)
        self.assertIn(vmware, lista)                                               # el ESXi
        virtuales = self.abre(reverse('maquinas:maquina_lista') + '?tipo=virtual').content.decode()
        self.assertIn('ti-brand-debian inv-color me-1', virtuales)                # su sistema operativo
        self.assertIn(vmware, self.abre(self.d.esxi.get_absolute_url()).content.decode())       # título de la ficha
        self.assertIn('ti-brand-debian', self.abre(self.d.vm.get_absolute_url()).content.decode())
        self.assertIn(f'{pc} me-1', self.abre(reverse('buscar') + '?q=OFICINAPC').content.decode())
        self.assertIn(f'{pc} me-1', self.abre(self.d.lucia.get_absolute_url()).content.decode())  # sus máquinas
        perifericos = self.abre(reverse('perifericos:periferico_lista')).content.decode()
        self.assertIn('ti ti-device-computer-camera me-2', perifericos)

    def test_menu(self):
        r = self.abre('/')
        secciones = {s['titulo']: [e['texto'] for e in s['entradas']] for s in r.context['menu']}
        # una opción por categoría, por nombre, bajo la sección de su tipo
        self.assertEqual(secciones['Máquinas de usuario'],
                         ['Móvil', 'Portátil', 'SharedPC', 'Sobremesa', 'Surface', 'Tablet', 'VDI'])
        self.assertEqual(secciones['Servidores'], ['Hipervisor', 'Servidor'])
        self.assertIn('Teléfono IP', secciones['Dispositivos'])
        html = r.content.decode()
        self.assertIn('<i class="ti ti-box dropdown-item-icon"', html)       # cada opción con su icono (VDI)
        # una categoría nueva sale sola en el menú
        CategoriaMaquina.objects.create(nombre='Quiosco', tipo='usuario')
        textos = [e['texto'] for s in self.abre('/').context['menu'] for e in s['entradas']]
        self.assertIn('Quiosco', textos)


PNG = b'\x89PNG\r\n\x1a\n' + bytes(40)


class AjustesPagina(PruebaWeb):
    """La ventana de Ajustes: nombre, subtítulo, pie, logo y enlace al código fuente, en todas las páginas."""

    def guarda(self, **datos):
        base = {'nombre': '', 'subtitulo': 'Red e inventario', 'pie': '', 'enlace_codigo': 'on',
                'url_codigo': URL_PROYECTO, 'frecuencia_puertos': '3', 'puertos_escaner': ''}
        return self.client.post(reverse('nucleo:ajustes'), {**base, **datos})

    def test_sin_tocar_nada(self):
        html = self.abre('/').content.decode()
        self.assertIn('<title>Inicio · Inventario</title>', html)
        self.assertIn('<span class="inv-marca-nombre">Inventario</span>', html)
        self.assertIn(f'href="{URL_PROYECTO}"', html)
        self.assertIn('Código fuente', html)

    def test_nombre_pie_y_enlace(self):
        r = self.guarda(nombre='Ayuntamiento de Ejemplo', subtitulo='Informática', pie='Servicio de Sistemas',
                        url_codigo='https://git.example.org/inventario')
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        html = self.abre('/').content.decode()
        self.assertIn('<title>Inicio · Ayuntamiento de Ejemplo</title>', html)
        self.assertIn('inv-marca-largo', html)                                 # nombre largo: letra más pequeña
        self.assertIn('Ayuntamiento de Ejemplo · Servicio de Sistemas', html)
        self.assertIn('href="https://git.example.org/inventario"', html)
        self.client.logout()
        self.assertIn('<title>Entrar · Ayuntamiento de Ejemplo</title>', self.abre(reverse('login')).content.decode())

    def test_sin_enlace_al_codigo(self):
        self.guarda(enlace_codigo='', url_codigo='')
        self.assertNotIn('Código fuente', self.abre('/').content.decode())
        r = self.guarda(url_codigo='')                                          # con enlace, hace falta la dirección
        self.assertEqual(r.status_code, 200)
        self.assertIn('url_codigo', r.context['form'].errors)

    def test_logo(self):
        self.assertEqual(self.client.get(reverse('nucleo:logo')).status_code, 404)
        self.guarda(logo_fichero=SimpleUploadedFile('escudo.png', PNG, 'image/png'))
        ajustes = Ajustes.actuales()
        self.assertEqual((bytes(ajustes.logo), ajustes.logo_nombre), (PNG, 'escudo.png'))
        self.client.logout()                                                    # sale también al entrar
        r = self.client.get(reverse('nucleo:logo'))
        self.assertEqual((r.status_code, r['Content-Type'], r.content), (200, 'image/png', PNG))
        self.assertEqual(r['Content-Security-Policy'], "default-src 'none'")
        self.assertIn('class="inv-marca-logo"', self.abre(reverse('login')).content.decode())
        self.client.force_login(self.admin)
        self.guarda(quitar_logo='on')
        self.assertFalse(Ajustes.actuales().tiene_logo)

    def test_logo_que_no_vale(self):
        for nombre, datos in (('dibujo.svg', b'<svg onload="alert(1)"></svg>'), ('grande.png', PNG + bytes(300 * 1024))):
            with self.subTest(nombre):
                r = self.guarda(logo_fichero=SimpleUploadedFile(nombre, datos))
                self.assertEqual(r.status_code, 200)
                self.assertIn('logo_fichero', r.context['form'].errors)
        self.assertFalse(Ajustes.actuales().tiene_logo)

    def test_solo_el_administrador(self):
        for grupo in ('Uso diario', 'Solo lectura'):
            with self.subTest(grupo):
                self.client.force_login(self.usuario_con_grupo(grupo))
                self.assertEqual(self.client.get(reverse('nucleo:ajustes')).status_code, 403)
                textos = [e['texto'] for s in self.abre('/').context['menu'] for e in s['entradas']]
                self.assertNotIn('Ajustes', textos)

    def test_escaneo_de_puertos(self):
        r = self.guarda(frecuencia_puertos='24', puertos_escaner='22, 8000-8100')
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        self.assertEqual((Ajustes.actuales().frecuencia_puertos, Ajustes.actuales().puertos_escaner), (24, '22, 8000-8100'))
        r = self.guarda(puertos_escaner='22, ochenta')
        self.assertIn('puertos_escaner', r.context['form'].errors)

    def test_una_sola_fila_con_historial(self):
        self.guarda(nombre='Primera')
        self.guarda(nombre='Segunda')
        self.assertEqual(Ajustes.objects.count(), 1)
        self.assertEqual([e.nombre for e in Ajustes.pgh_event_model.objects.order_by('pgh_id')][-2:], ['Primera', 'Segunda'])


class CamposPersonalizados(PruebaWeb):
    """Campos que el administrador añade a una tabla: formulario, ficha, lista, filtros e importación."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from .models import CampoPersonalizado
        cls.contable = CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Activo contable',
                                                         en_lista=True, filtrable=True)
        cls.nucleos = CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Núcleos', tipo='numero',
                                                        categoria=cls.d.categorias['Hipervisor'])
        cls.turno = CampoPersonalizado.objects.create(tabla='ubicaciones.Sede', nombre='Turno', tipo='lista',
                                                      valores='Mañana\nTarde', obligatorio=True)

    def test_en_el_formulario_segun_la_categoria(self):
        hipervisor = self.abre(url_de(Maquina, 'editar', self.d.esxi.pk)).context['form']
        pc = self.abre(url_de(Maquina, 'editar', self.d.pc.pk)).context['form']
        self.assertIn('extra_nucleos', hipervisor.fields)
        self.assertNotIn('extra_nucleos', pc.fields)
        self.assertIn('extra_activo_contable', pc.fields)
        self.assertEqual(hipervisor.bloques()[-1]['titulo'], 'Campos personalizados')

    def test_se_guarda_y_sale_en_la_ficha_la_lista_y_los_filtros(self):
        datos = {'tipo': 'fisica', 'nombre': 'esxi01', 'estado': 'activa', 'categoria': self.d.categorias['Hipervisor'].pk,
                 'cluster': self.d.cluster.pk, 'extra_activo_contable': 'AC-0099', 'extra_nucleos': '64'}
        r = self.client.post(url_de(Maquina, 'editar', self.d.esxi.pk), datos)
        self.assertEqual(r.status_code, 302, r.context['form'].errors if r.status_code == 200 else '')
        self.d.esxi.refresh_from_db()
        self.assertEqual(self.d.esxi.campos_extra, {'activo_contable': 'AC-0099', 'nucleos': '64'})
        ficha = self.abre(self.d.esxi.get_absolute_url())
        self.assertIn({'etiqueta': 'Núcleos', 'valor': '64', 'vacio': False}, ficha.context['campos'])
        lista = self.abre(reverse('maquinas:maquina_lista'))
        self.assertContains(lista, 'Activo contable')
        self.assertContains(lista, 'AC-0099')
        filtrada = self.abre(reverse('maquinas:maquina_lista') + '?extra_activo_contable=ac-00')
        self.assertEqual(list(filtrada.context['filter'].qs), [self.d.esxi])

    def test_un_numero_con_tope_de_cifras(self):
        """Sin tope, «1e999999» guardaba un millón de cifras y «1e1000000» daba un error de la aplicación: en el
        formulario y al importar, como mucho CampoPersonalizado.CIFRAS cifras, DECIMALES de ellas decimales (20
        enteras). Las enteras de más no valen; los decimales de más se redondean (de un Excel, 0,1 + 0,2 llega como
        0.30000000000000004 y 1/3 como 0.3333333333333333: no valían)."""
        from importacion.automaticas import valor_extra
        from importacion.valores import Invalido
        url = url_de(Maquina, 'editar', self.d.esxi.pk)
        datos = {'tipo': 'fisica', 'nombre': 'esxi01', 'estado': 'activa', 'categoria': self.d.categorias['Hipervisor'].pk,
                 'cluster': self.d.cluster.pk}
        # 99…9,99999999999 se redondea a 21 cifras enteras
        for valor in ('1e1000000', '1e999999', '1e20', '1' * 21, '1' * 31, '9' * 20 + '.' + '9' * 11):
            with self.subTest(valor):
                r = self.client.post(url, {**datos, 'extra_nucleos': valor})
                self.assertEqual(r.status_code, 200)
                self.assertIn('extra_nucleos', r.context['form'].errors)
                with self.assertRaises(Invalido):
                    valor_extra(self.nucleos, valor)
        for valor, guardado in (('1e19', '1' + '0' * 19), ('0.30000000000000004', '0.3'),
                                ('0.3333333333333333', '0.3333333333'), ('0.66666666666666666', '0.6666666667'),
                                ('1e-11', '0'), ('12345678901234567890.1234567891', '12345678901234567890.1234567891')):
            with self.subTest(valor):
                r = self.client.post(url, {**datos, 'extra_nucleos': valor})
                self.assertEqual(r.status_code, 302, r.context['form'].errors if r.status_code == 200 else '')
                self.d.esxi.refresh_from_db()
                self.assertEqual(self.d.esxi.campos_extra['nucleos'], guardado)
                self.assertEqual(valor_extra(self.nucleos, valor), guardado)
        self.assertEqual(valor_extra(self.nucleos, '2,5'), '2.5')
        self.assertEqual(valor_extra(self.nucleos, 0.1 + 0.2), '0.3')
        self.assertEqual(valor_extra(self.nucleos, 1 / 3), '0.3333333333')

    def test_un_numero_de_antes_del_tope_no_impide_guardar(self):
        """Una máquina con un número de más de DECIMALES decimales (guardado antes del tope) se guarda cambiando otra
        cosa: el formulario lo trae ya redondeado y lo guarda así; no da error en un campo que no se ha tocado."""
        Maquina.objects.filter(pk=self.d.esxi.pk).update(campos_extra={'nucleos': '0.3333333333333333'})
        url = url_de(Maquina, 'editar', self.d.esxi.pk)
        form = self.abre(url).context['form']
        self.assertEqual(form['extra_nucleos'].value(), '0.3333333333')
        datos = {}
        for campo in form:          # lo que manda el navegador sin tocar nada
            valor = campo.value()
            if valor not in (None, '', False, []):
                datos[campo.html_name] = 'on' if valor is True else valor
        datos['comentarios'] = 'Revisada'
        r = self.client.post(url, datos)
        self.assertEqual(r.status_code, 302, r.context['form'].errors if r.status_code == 200 else '')
        self.d.esxi.refresh_from_db()
        self.assertEqual(self.d.esxi.comentarios, 'Revisada')
        self.assertEqual(self.d.esxi.campos_extra['nucleos'], '0.3333333333')
        # y con lo que había, tal cual (un navegador con la página de antes)
        Maquina.objects.filter(pk=self.d.esxi.pk).update(campos_extra={'nucleos': '0.3333333333333333'})
        r = self.client.post(url, {**datos, 'extra_nucleos': '0.3333333333333333', 'comentarios': 'Otra vez'})
        self.assertEqual(r.status_code, 302, r.context['form'].errors if r.status_code == 200 else '')
        self.d.esxi.refresh_from_db()
        self.assertEqual(self.d.esxi.campos_extra['nucleos'], '0.3333333333')

    def test_valores_que_no_valen(self):
        r = self.client.post(url_de(Sede, 'nuevo'), {'nombre': 'Sede nueva', 'estado': 'activa',
                                                    'zona_horaria': 'Europe/Madrid', 'extra_turno': 'Noche'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('extra_turno', r.context['form'].errors)
        r = self.client.post(url_de(Sede, 'nuevo'), {'nombre': 'Sede nueva', 'estado': 'activa', 'zona_horaria': 'Europe/Madrid'})
        self.assertIn('extra_turno', r.context['form'].errors)                     # obligatorio

    def test_la_definicion(self):
        from .models import CampoPersonalizado
        for datos, campo in (({'tabla': 'ubicaciones.Sede', 'nombre': 'X', 'categoria': self.d.categorias['VDI']}, 'categoria'),
                             ({'tabla': 'ubicaciones.Sede', 'nombre': 'Y', 'tipo': 'lista'}, 'valores'),
                             ({'tabla': 'ubicaciones.Sede', 'nombre': 'turno'}, 'nombre')):
            with self.subTest(campo), self.assertRaises(ValidationError) as e:
                CampoPersonalizado(**datos).full_clean()
            self.assertIn(campo, e.exception.message_dict)
        self.assertIn(('maquinas.Maquina', 'Máquinas'), CampoPersonalizado.tablas())
        self.abre(url_de(CampoPersonalizado, 'nuevo'))

    def test_en_las_plantillas_y_al_importar(self):
        from importacion.models import Importacion
        from importacion.plantillas import por_clave
        # los de una categoría van en la hoja «Máquinas» (de todas), y no son obligatorios en su cabecera
        nucleos = next(c for c in por_clave('maquinas').columnas if c.campo == 'extra_nucleos')
        self.assertFalse(nucleos.obligatoria)
        sedes = {c.campo: c for c in por_clave('sedes').columnas}
        self.assertTrue(sedes['extra_turno'].obligatoria)
        texto = ('Nombre *;Categoría;Clúster;Núcleos;Activo contable\r\nhv-2;Hipervisor;VMware Pruebas;treinta;\r\n'
                 'hv-3;Hipervisor;VMware Pruebas;32;AC-3\r\n')
        r = self.client.post(reverse('importacion:subir'), {'fichero': SimpleUploadedFile('h.csv', texto.encode()),
                                                            'plantilla': 'maquinas'})
        importacion = Importacion.objects.order_by('-pk').first()
        analisis = self.abre(r['Location']).context['analisis']
        mala, buena = analisis.hojas[0].filas
        self.assertIn('Núcleos: «treinta» no es un número', mala.errores)
        huella = analisis.huella()
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        self.assertEqual(Maquina.objects.get(nombre='hv-3').campos_extra, {'nucleos': '32', 'activo_contable': 'AC-3'})
        # y en una automática (sedes), con su lista
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('s.csv', 'Nombre *;Turno *\r\nSede T;tarde\r\n'.encode()), 'plantilla': 'sedes'})
        importacion = Importacion.objects.order_by('-pk').first()
        analisis = self.abre(r['Location']).context['analisis']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': analisis.huella()})
        self.assertEqual(Sede.objects.get(nombre='Sede T').campos_extra, {'turno': 'Tarde'})
