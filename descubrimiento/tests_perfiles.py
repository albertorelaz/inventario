"""
Perfiles de acceso: cómo entra la aplicación a leer los equipos. La comunidad y las claves se guardan cifradas con la
clave del servidor (INVENTARIO_CLAVE_CIFRADO) y no salen nunca en la ficha, la lista, el historial, lo exportado
ni los errores; sin esa clave no se guarda ningún perfil; lo que el tipo deja sin usar se borra; los ven los dos
grupos y solo los cambia la administración; y la comprobación de
datos lista los que ya no se pueden leer con la clave de ahora.

La clave del servidor va siempre con override_settings: nunca la del entorno.
"""
import io

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook

from escaner.snmp.cliente import Credenciales
from importacion.plantillas import por_clave
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.menu import secciones
from nucleo.pruebas import ConsultasFijas, PruebaWeb

from . import cifrado
from .comprobaciones import COMPROBACIONES, perfiles_con_claves_ilegibles
from .models import SECRETOS, PerfilAcceso

CLAVE = 'clave-del-servidor-para-las-pruebas-1'
OTRA = 'otra-clave-del-servidor-para-las-pruebas-2'
COMUNIDAD = 'comunidad-de-prueba-1'
DE_AUTENTICACION = 'secreta-autenticacion-1'
DE_CIFRADO = 'secreta-cifrado-1'
# lo que no va en el informe de un error: la comunidad y las claves escritas, también con el prefijo «ventana-» (el
# alta en la ventana de crear al vuelo, nucleo/crear.py)
SIN_INFORME = {'nueva_comunidad', 'nueva_clave_autenticacion', 'nueva_clave_cifrado', 'nueva_clave_api',
               'nueva_contrasena', 'nuevo_secreto_token', 'nueva_contrasena_redfish',
               'ventana-nueva_comunidad', 'ventana-nueva_clave_autenticacion', 'ventana-nueva_clave_cifrado',
               'ventana-nueva_clave_api', 'ventana-nueva_contrasena', 'ventana-nuevo_secreto_token',
               'ventana-nueva_contrasena_redfish'}


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class Cifrado(SimpleTestCase):
    def test_cifra_y_descifra(self):
        guardado = cifrado.cifra(COMUNIDAD)
        self.assertNotIn(COMUNIDAD, guardado)
        self.assertNotEqual(guardado, cifrado.cifra(COMUNIDAD))         # cada vez, distinto
        self.assertEqual(cifrado.descifra(guardado), COMUNIDAD)
        self.assertEqual((cifrado.cifra(''), cifrado.descifra('')), ('', ''))
        self.assertTrue(cifrado.se_lee(guardado))

    def test_con_otra_clave_no_se_lee_y_el_error_no_lleva_nada(self):
        guardado = cifrado.cifra(COMUNIDAD)
        with override_settings(INVENTARIO_CLAVE_CIFRADO=OTRA):
            with self.assertRaises(cifrado.NoSeDescifra) as error:
                cifrado.descifra(guardado)
            self.assertFalse(cifrado.se_lee(guardado))
        self.assertNotIn(COMUNIDAD, str(error.exception))
        self.assertNotIn(guardado, str(error.exception))
        self.assertIsNone(error.exception.__cause__)
        self.assertFalse(cifrado.se_lee('no-es-nada-cifrado'))

    def test_sin_clave_o_con_una_corta(self):
        guardado = cifrado.cifra(COMUNIDAD)
        self.assertEqual(cifrado.problema(), '')
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            self.assertIn('Falta la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO', cifrado.problema())
            with self.assertRaises(cifrado.SinClave):
                cifrado.cifra(COMUNIDAD)
            with self.assertRaises(cifrado.SinClave):
                cifrado.descifra(guardado)
        with override_settings(INVENTARIO_CLAVE_CIFRADO='corta-de-31-caracteres-1234567'):
            self.assertIn(f'al menos {cifrado.MINIMO} caracteres', cifrado.problema())
            with self.assertRaises(cifrado.SinClave):
                cifrado.cifra(COMUNIDAD)


class ConPerfiles(PruebaWeb):
    def alta(self, **datos):
        base = {'nombre': 'Routers', 'tipo': 'snmp_v2c', 'puerto': '161', 'espera': '2', 'reintentos': '1'}
        return self.client.post(url_de(PerfilAcceso, 'nuevo'), {**base, **datos})

    def editar(self, perfil, **datos):
        # como el navegador: lo que no se escribe, como estaba (también la huella: sin ninguna, se pide la clave)
        base = {'nombre': perfil.nombre, 'tipo': perfil.tipo, 'usuario': perfil.usuario,
                'autenticacion': perfil.autenticacion, 'cifrado': perfil.cifrado, 'puerto': perfil.puerto,
                'espera': perfil.espera, 'reintentos': perfil.reintentos, 'comentarios': perfil.comentarios,
                'huella_tls': perfil.huella_tls}
        return self.client.post(url_de(PerfilAcceso, 'editar', perfil.pk), {**base, **datos})

    def v2c(self):
        r = self.alta(nueva_comunidad=COMUNIDAD)
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        return PerfilAcceso.objects.get(nombre='Routers')

    def v3(self, nombre='Firewalls'):
        r = self.alta(nombre=nombre, tipo='snmp_v3', usuario='lector', autenticacion='SHA256',
                      nueva_clave_autenticacion=DE_AUTENTICACION, cifrado='AES', nueva_clave_cifrado=DE_CIFRADO)
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        return PerfilAcceso.objects.get(nombre=nombre)

    def no_sale(self, texto, *perfiles):
        """Ni los secretos en claro ni cifrados."""
        prohibido = [COMUNIDAD, DE_AUTENTICACION, DE_CIFRADO]
        for perfil in perfiles:
            prohibido += [getattr(perfil, s) for s in SECRETOS if getattr(perfil, s)]
        for secreto in prohibido:
            self.assertNotIn(secreto, texto)


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class Paginas(ConPerfiles):
    def test_en_el_menu_despues_de_ips(self):
        titulos = [s for s, _, _ in secciones()]
        # después de las IPs y de lo que está enchufado a qué (Conexiones)
        self.assertEqual(titulos[titulos.index('IPs') + 1:titulos.index('IPs') + 3], ['Conexiones', 'Descubrimiento'])
        opciones = dict((s, o) for s, _, o in secciones())['Descubrimiento']
        self.assertIn(('Perfiles de acceso', 'descubrimiento:perfilacceso_lista'), [(o[0], o[1]) for o in opciones])
        r = self.abre(url_de(PerfilAcceso, 'lista'))
        self.assertContains(r, 'Switches de planta')
        self.assertNotContains(r, 'Falta la clave de cifrado')

    def test_alta_v2c_cifrada(self):
        perfil = self.v2c()
        self.assertTrue(perfil.comunidad)
        self.assertNotIn(COMUNIDAD, perfil.comunidad)
        self.assertEqual(perfil.lee('comunidad'), COMUNIDAD)
        self.assertIsNotNone(perfil.comunidad_escrita)
        self.assertEqual((perfil.usuario, perfil.clave_autenticacion, perfil.clave_cifrado), ('', '', ''))
        credenciales = perfil.credenciales()
        self.assertEqual((credenciales.version, credenciales.comunidad, credenciales.puerto), ('2c', COMUNIDAD, 161))

    def test_alta_v3_cifrada(self):
        perfil = self.v3()
        self.assertEqual((perfil.lee('clave_autenticacion'), perfil.lee('clave_cifrado')),
                         (DE_AUTENTICACION, DE_CIFRADO))
        self.assertEqual(perfil.comunidad, '')
        credenciales = perfil.credenciales()
        self.assertEqual(credenciales, Credenciales(version='3', usuario='lector', auth='SHA256',
                                                    auth_clave=DE_AUTENTICACION, priv='AES', priv_clave=DE_CIFRADO))
        self.no_sale(repr(credenciales), perfil)

    def test_las_claves_no_salen_en_ninguna_pagina(self):
        v2c, v3 = self.v2c(), self.v3()
        for url in (url_de(PerfilAcceso, 'lista'), url_de(PerfilAcceso, 'lista') + '?q=routers',
                    v2c.get_absolute_url(), v3.get_absolute_url(), url_de(PerfilAcceso, 'historial', v2c.pk),
                    url_de(PerfilAcceso, 'historial', v3.pk), url_de(PerfilAcceso, 'editar', v2c.pk),
                    url_de(PerfilAcceso, 'editar', v3.pk), reverse('nucleo:registro')):
            with self.subTest(url=url):
                self.no_sale(self.abre(url).content.decode(), v2c, v3)
        ficha = self.abre(v3.get_absolute_url())
        datos = {c['etiqueta']: str(c['valor']) for c in ficha.context['campos']}
        self.assertIn('Guardada el', datos['Clave de autenticación'])
        self.assertIn('solo se escribe', datos['Clave de cifrado'])
        self.assertNotIn('Comunidad (escrita el)', datos)
        lista = self.abre(url_de(PerfilAcceso, 'lista'))
        self.assertContains(lista, '>Guardadas</span>')

    def test_ni_en_lo_exportado(self):
        v2c, v3 = self.v2c(), self.v3()
        texto = self.abre(url_de(PerfilAcceso, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.no_sale(texto, v2c, v3)
        cabeceras = texto.split('\r\n')[0].split(';')
        for titulo in ('Nombre', 'Tipo', 'Usuario', 'Autenticación', 'Cifrado', 'Puerto'):
            self.assertTrue(any(c.startswith(titulo) for c in cabeceras), titulo)
        self.assertFalse([c for c in cabeceras if 'omunidad' in c or 'lave' in c])
        libro = load_workbook(io.BytesIO(self.abre(url_de(PerfilAcceso, 'exportar') + '?formato=xlsx').content))
        celdas = ' '.join(str(c.value) for hoja in libro for fila in hoja.iter_rows() for c in fila if c.value)
        self.no_sale(celdas, v2c, v3)
        self.assertIn('Firewalls', celdas)
        # la plantilla que sale de su formulario, tampoco (el motor de importar no la ofrece: NO_SE_IMPORTA)
        self.assertTrue(PerfilAcceso.NO_SE_IMPORTA)
        p = por_clave('perfiles-de-acceso')
        if p is not None:
            self.assertFalse({c.campo for c in p.columnas} & {*SECRETOS, 'nueva_comunidad'})
            self.assertFalse([c.titulo for c in p.columnas if 'omunidad' in c.titulo or 'lave' in c.titulo])

    def test_el_historial_dice_que_cambio_sin_ensenarla(self):
        perfil = self.v2c()
        evento = modelo_eventos(PerfilAcceso)
        self.assertFalse({f.name for f in evento._meta.fields} & set(SECRETOS))      # ni cifrados
        antes = perfil.comunidad_escrita
        self.assertEqual(self.editar(perfil, nueva_comunidad='otra-comunidad-2').status_code, 302)
        perfil.refresh_from_db()
        self.assertEqual(perfil.lee('comunidad'), 'otra-comunidad-2')
        self.assertGreater(perfil.comunidad_escrita, antes)
        r = self.abre(url_de(PerfilAcceso, 'historial', perfil.pk))
        cambios = [c for e in r.context['eventos'] for c in e['cambios']]
        self.assertEqual([c[0] for c in cambios].count('Comunidad (escrita el)'), 2)      # alta y cambio
        self.assertNotContains(r, 'otra-comunidad-2')
        self.no_sale(r.content.decode(), perfil)

    def test_vacia_al_editar_se_queda_la_que_habia(self):
        perfil = self.v3()
        guardadas = [getattr(perfil, s) for s in SECRETOS], [getattr(perfil, f'{s}_escrita') for s in SECRETOS]
        self.assertEqual(self.editar(perfil, comentarios='Solo los de la sede central').status_code, 302)
        perfil.refresh_from_db()
        self.assertEqual(([getattr(perfil, s) for s in SECRETOS], [getattr(perfil, f'{s}_escrita') for s in SECRETOS]),
                         guardadas)
        self.assertEqual(perfil.comentarios, 'Solo los de la sede central')
        # los campos de las claves salen vacíos: nunca con lo guardado
        formulario = self.abre(url_de(PerfilAcceso, 'editar', perfil.pk)).context['form']
        for campo in ('nueva_comunidad', 'nueva_clave_autenticacion', 'nueva_clave_cifrado'):
            self.assertIn('type="password"', str(formulario[campo]))
            self.assertNotIn('value=', str(formulario[campo]))

    def test_las_comprobaciones_del_cliente_snmp_sin_repetir_lo_escrito(self):
        casos = [
            ({'nueva_comunidad': ''}, 'nueva_comunidad', 'Falta la comunidad.'),
            ({'tipo': 'snmp_v3'}, 'usuario', 'En SNMP v3 hace falta el usuario.'),
            ({'tipo': 'snmp_v3', 'usuario': 'lector', 'cifrado': 'AES', 'nueva_clave_cifrado': DE_CIFRADO},
             'cifrado', 'En SNMP v3 no hay cifrado sin autenticación.'),
            ({'tipo': 'snmp_v3', 'usuario': 'lector', 'autenticacion': 'SHA', 'nueva_clave_autenticacion': 'corta77'},
             'nueva_clave_autenticacion', 'La clave de autenticación tiene que tener al menos 8 caracteres.'),
            ({'tipo': 'snmp_v3', 'usuario': 'lector', 'autenticacion': 'SHA',
              'nueva_clave_autenticacion': DE_AUTENTICACION, 'cifrado': 'AES', 'nueva_clave_cifrado': 'corta88'},
             'nueva_clave_cifrado', 'La clave de cifrado tiene que tener al menos 8 caracteres.'),
        ]
        for datos, campo, error in casos:
            with self.subTest(error):
                r = self.alta(**datos)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.context['form'].errors[campo], [error])
                html = r.content.decode()
                for escrito in (DE_AUTENTICACION, DE_CIFRADO, 'corta77', 'corta88'):
                    self.assertNotIn(escrito, html)
                # ni en el informe de un error, si algo fallara al guardar
                self.assertEqual(set(r.wsgi_request.sensitive_post_parameters), SIN_INFORME)
        self.assertFalse(PerfilAcceso.objects.filter(nombre='Routers').exists())

    def test_en_la_ventana_tampoco(self):
        # el alta en la ventana de crear al vuelo (nucleo/crear.py), con los campos con «ventana-» delante
        datos = {'nombre': 'Routers', 'tipo': 'snmp_v3', 'puerto': '161', 'espera': '2', 'reintentos': '1',
                 'usuario': 'lector', 'autenticacion': 'SHA', 'nueva_clave_autenticacion': DE_AUTENTICACION,
                 'cifrado': 'AES', 'nueva_clave_cifrado': 'corta88'}
        r = self.client.post(url_de(PerfilAcceso, 'nuevo') + '?ventana=1',
                             {f'ventana-{k}': v for k, v in datos.items()}, HTTP_HX_REQUEST='true')
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'nucleo/ventana.html')
        self.assertEqual(r.context['form'].errors['nueva_clave_cifrado'],
                         ['La clave de cifrado tiene que tener al menos 8 caracteres.'])
        html = r.content.decode()
        for escrito in (DE_AUTENTICACION, 'corta88'):
            self.assertNotIn(escrito, html)
        self.assertEqual(set(r.wsgi_request.sensitive_post_parameters), SIN_INFORME)
        self.assertFalse(PerfilAcceso.objects.filter(nombre='Routers').exists())

    def test_limites_y_nombre_unico(self):
        r = self.alta(nueva_comunidad=COMUNIDAD, espera='61', reintentos='11', puerto='70000')
        self.assertEqual(set(r.context['form'].errors), {'espera', 'reintentos', 'puerto'})
        r = self.alta(nombre='SWITCHES DE PLANTA', nueva_comunidad=COMUNIDAD)
        self.assertIn('Ya hay un perfil de acceso con ese nombre', r.context['form'].errors['nombre'][0])
        self.assertNotIn(COMUNIDAD, r.content.decode())

    def test_los_tipos_de_hipervisor_se_eligen_con_lo_suyo(self):
        # ya no hay tipos «más adelante»: los de Proxmox VE y vCenter se eligen, y piden su usuario (con el nombre de
        # cada uno), su secreto y el servidor de su API (escaner/tests_hipervisores_perfil.py, el resto)
        r = self.abre(url_de(PerfilAcceso, 'nuevo'))
        html = str(r.context['form']['tipo'])
        self.assertInHTML('<option value="vcenter">API de vCenter</option>', html)
        self.assertInHTML('<option value="proxmox">API de Proxmox VE</option>', html)
        self.assertInHTML('<option value="snmp_v2c" selected>SNMP v2c</option>', html)
        self.assertInHTML('<option value="redfish">Redfish (gestión remota de servidores)</option>', html)
        for tipo, campos in (('proxmox', {'id_token', 'nuevo_secreto_token', 'servidor'}),
                             ('vcenter', {'cuenta', 'nueva_contrasena', 'servidor'}),
                             ('redfish', {'usuario_redfish', 'nueva_contrasena_redfish'})):
            with self.subTest(tipo):
                r = self.alta(tipo=tipo)
                self.assertEqual(set(r.context['form'].errors), campos)
                self.assertEqual(set(r.wsgi_request.sensitive_post_parameters), SIN_INFORME)
        self.assertFalse(PerfilAcceso.objects.filter(nombre='Routers').exists())


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class LoQueDejaDeUsarse(ConPerfiles):
    """No se guardan credenciales que ya no se usan."""

    def test_de_v2c_a_v3_se_borra_la_comunidad(self):
        perfil = self.v2c()
        r = self.editar(perfil, tipo='snmp_v3', usuario='lector')
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        perfil.refresh_from_db()
        self.assertEqual((perfil.comunidad, perfil.comunidad_escrita, perfil.usuario), ('', None, 'lector'))

    def test_de_v3_a_v2c_se_borran_el_usuario_y_las_claves(self):
        perfil = self.v3()
        r = self.editar(perfil, tipo='snmp_v2c', nueva_comunidad=COMUNIDAD)
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        perfil.refresh_from_db()
        self.assertEqual((perfil.usuario, perfil.autenticacion, perfil.cifrado), ('', '', ''))
        self.assertEqual((perfil.clave_autenticacion, perfil.clave_cifrado), ('', ''))
        self.assertEqual((perfil.clave_autenticacion_escrita, perfil.clave_cifrado_escrita), (None, None))
        self.assertEqual(perfil.lee('comunidad'), COMUNIDAD)

    def test_la_clave_de_lo_que_pasa_a_ninguno(self):
        perfil = self.v3()
        self.assertEqual(self.editar(perfil, cifrado='').status_code, 302)
        perfil.refresh_from_db()
        self.assertEqual((perfil.clave_cifrado, perfil.clave_cifrado_escrita), ('', None))
        self.assertEqual(perfil.lee('clave_autenticacion'), DE_AUTENTICACION)
        self.assertEqual(self.editar(perfil, autenticacion='').status_code, 302)
        perfil.refresh_from_db()
        self.assertEqual(perfil.guardados(), [])
        self.assertEqual(perfil.estado_claves(), ('No lleva', 'secondary'))

    def test_lo_escrito_para_otro_tipo_no_se_guarda(self):
        r = self.alta(tipo='snmp_v3', usuario='lector', nueva_comunidad=COMUNIDAD)
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        self.assertEqual(PerfilAcceso.objects.get(nombre='Routers').guardados(), [])


@override_settings(INVENTARIO_CLAVE_CIFRADO='')
class SinClave(ConPerfiles):
    def test_la_lista_el_formulario_y_la_ficha_lo_dicen(self):
        for url in (url_de(PerfilAcceso, 'lista'), url_de(PerfilAcceso, 'nuevo'),
                    url_de(PerfilAcceso, 'editar', self.d.perfil.pk), self.d.perfil.get_absolute_url()):
            with self.subTest(url=url):
                self.assertContains(self.abre(url), 'Falta la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO')

    def test_no_se_guarda_ningun_perfil(self):
        r = self.alta(nueva_comunidad=COMUNIDAD)
        self.assertEqual(r.status_code, 200)
        self.assertIn('Falta la clave de cifrado del servidor', r.context['form'].non_field_errors()[0])
        self.assertNotIn(COMUNIDAD, r.content.decode())
        r = self.editar(self.d.perfil, comentarios='Sin clave')
        self.assertEqual(r.status_code, 200)
        self.d.perfil.refresh_from_db()
        self.assertEqual(self.d.perfil.comentarios, '')
        self.assertFalse(PerfilAcceso.objects.filter(nombre='Routers').exists())

    def test_con_una_clave_corta_tampoco(self):
        with override_settings(INVENTARIO_CLAVE_CIFRADO='corta-de-31-caracteres-1234567'):
            r = self.alta(nueva_comunidad=COMUNIDAD)
            self.assertIn('es demasiado corta', r.context['form'].non_field_errors()[0])
            self.assertContains(self.abre(url_de(PerfilAcceso, 'lista')), 'es demasiado corta')
        self.assertFalse(PerfilAcceso.objects.filter(nombre='Routers').exists())


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class ConOtraClave(ConPerfiles):
    """La clave del .env cambió; lo guardado ya no se puede leer y hay que volver a escribirlo."""

    def test_la_ficha_la_lista_y_la_comprobacion_lo_dicen(self):
        v2c, v3 = self.v2c(), self.v3()
        self.assertEqual(perfiles_con_claves_ilegibles(), [])
        with override_settings(INVENTARIO_CLAVE_CIFRADO=OTRA):
            r = self.abre(v3.get_absolute_url())
            self.assertContains(r, 'No se pueden leer la clave de autenticación y la clave de cifrado con la clave de '
                                   'cifrado del servidor (INVENTARIO_CLAVE_CIFRADO): se guardaron con otra. Hay que '
                                   'volver a escribirlas (Editar).')
            self.no_sale(r.content.decode(), v2c, v3)
            self.assertContains(self.abre(url_de(PerfilAcceso, 'lista')), '>No se pueden leer</span>', count=2)
            self.assertIn(perfiles_con_claves_ilegibles, COMPROBACIONES)
            self.assertEqual(perfiles_con_claves_ilegibles.__doc__.splitlines()[0],
                             'Perfiles de acceso cuyas claves no se pueden leer con la clave de cifrado del servidor')
            # el perfil de los datos de las pruebas no tiene claves: no sale
            lista = perfiles_con_claves_ilegibles()
            self.assertEqual([p for p, _ in lista], [v3, v2c])
            self.assertEqual(lista[1][1], 'No se puede leer la comunidad con la clave de cifrado del servidor '
                                          '(INVENTARIO_CLAVE_CIFRADO): se guardó con otra. Hay que volver a escribirla '
                                          '(Editar).')
            for _, texto in lista:
                self.no_sale(texto, v2c, v3)

    def test_hay_que_volver_a_escribirla(self):
        perfil = self.v2c()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=OTRA):
            r = self.editar(perfil, comentarios='Sin tocar la comunidad')
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.context['form'].errors['nueva_comunidad'],
                             ['La que había no se puede leer con la clave de cifrado del servidor (se guardó con '
                              'otra): escríbela otra vez.'])
            self.assertEqual(self.editar(perfil, nueva_comunidad=COMUNIDAD).status_code, 302)
            perfil.refresh_from_db()
            self.assertEqual(perfil.lee('comunidad'), COMUNIDAD)
            self.assertEqual(perfiles_con_claves_ilegibles(), [])

    def test_sin_clave_tambien_se_listan(self):
        perfil = self.v2c()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            (encontrado, texto), = perfiles_con_claves_ilegibles()
        self.assertEqual(encontrado, perfil)
        self.assertIn('falta la clave de cifrado del servidor', texto)


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class Permisos(ConPerfiles):
    """Los dos grupos ven los perfiles, sin sus claves; solo la administración los crea, cambia y borra."""

    def test_los_grupos_los_ven_pero_no_los_cambian(self):
        perfil = self.v2c()
        lectura, diario = self.usuario_con_grupo('Solo lectura'), self.usuario_con_grupo('Uso diario')
        for usuario in (lectura, diario):
            with self.subTest(usuario=usuario.username):
                self.client.force_login(usuario)
                for url in (url_de(PerfilAcceso, 'lista'), perfil.get_absolute_url(),
                            url_de(PerfilAcceso, 'historial', perfil.pk)):
                    self.no_sale(self.abre(url).content.decode(), perfil)
                lista = self.abre(url_de(PerfilAcceso, 'lista'))
                self.assertNotContains(lista, url_de(PerfilAcceso, 'nuevo'))
                self.assertNotContains(self.abre(perfil.get_absolute_url()), url_de(PerfilAcceso, 'editar', perfil.pk))
                for url in (url_de(PerfilAcceso, 'nuevo'), url_de(PerfilAcceso, 'editar', perfil.pk),
                            url_de(PerfilAcceso, 'borrar', perfil.pk)):
                    self.abre(url, 403)
                    self.assertEqual(self.client.post(url, {'nombre': 'Otro', 'tipo': 'snmp_v2c'}).status_code, 403)
        self.assertTrue(PerfilAcceso.objects.filter(pk=perfil.pk, nombre='Routers').exists())

    def test_la_administracion_si(self):
        perfil = self.v2c()
        administrador = get_user_model().objects.create_user('otra.admin', '', None, is_superuser=True)
        self.client.force_login(administrador)
        self.assertEqual(self.editar(perfil, nombre='Routers de la sede').status_code, 302)
        r = self.client.post(url_de(PerfilAcceso, 'borrar', perfil.pk))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(PerfilAcceso.objects.filter(pk=perfil.pk).exists())


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class Rendimiento(ConsultasFijas):
    def crea(self, desde, cuantas):
        for i in range(desde, desde + cuantas):
            perfil = PerfilAcceso(nombre=f'Perfil {i}', tipo='snmp_v2c')
            perfil.pon('comunidad', f'comunidad-{i}')
            perfil.save()

    def test_la_lista_y_lo_exportado(self):
        self.no_crecen([url_de(PerfilAcceso, 'lista'), url_de(PerfilAcceso, 'exportar') + '?formato=csv'], self.crea)
