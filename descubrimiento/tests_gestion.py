"""
Lo de qué es cada app encontrada en la aplicación: la categoría y el producto en la lista «Apps encontradas» (con sus
filtros, cuántas hay de cada categoría y «Descartar las de este filtro», con su confirmación y su permiso), la tarjeta
«Gestión remota» de su ficha (lo que dice de su servidor, la máquina asociada, las sugeridas, «Es esta», «No es esta» y
«Añadir esta IP a la máquina», con sus permisos), la línea de la ficha de la máquina y las columnas de la exportación.
Lo que apunta el escáner, en escaner/tests_clasificacion.py.

IPs y nombres de los datos de las pruebas (10.20.x, example.org); los nº de serie son inventados.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse

from escaner import huellas_web
from maquinas.models import Acceso, Maquina
from nucleo.ficha import url_de
from nucleo.historial import modelo_eventos
from nucleo.pruebas import PruebaWeb, inet
from red.models import DireccionIP

from . import gestion
from .models import EstadoWeb, GestionDescartada, WebEncontrada
from .tests_encontradas import web


def idrac(ip, puerto=443, **campos):
    return web(ip, puerto, 'https', titulo='iDRAC9', categoria=huellas_web.GESTION, producto='iDRAC 9',
               confianza=huellas_web.ALTA, **{'identificadores': {'num_serie': 'ABC1234', 'modelo': 'PowerEdge R650',
                                                                  'fuentes': {'num_serie': 'redfish'}}, **campos})


class ConGestion(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.srv01 = Maquina.objects.create(nombre='srv01', num_serie='ABC1234')
        cls.ip_bmc = DireccionIP.objects.create(direccion=inet('10.20.0.41/23'), nombre_dns='srv01-idrac.example.org')

    def gestion_url(self, w):
        return reverse('descubrimiento:webencontrada_gestion', args=[w.pk])


class TarjetaDeLaFicha(ConGestion):
    def test_lo_que_dice_y_la_asociada(self):
        w = idrac(self.ip_bmc)
        gestion.asocia(w)
        r = self.abre(w.get_absolute_url())
        self.assertContains(r, 'id="gestion-remota"')
        self.assertContains(r, 'ABC1234')
        self.assertContains(r, 'Redfish (/redfish/v1/)')
        self.assertContains(r, 'PowerEdge R650')
        self.assertContains(r, f'Gestiona a <a href="{self.srv01.get_absolute_url()}">srv01</a>', html=False)
        self.assertContains(r, 'Añadir esta IP a la máquina')
        # lo de la red, como texto
        self.assertEqual([c['etiqueta'] for c in r.context['campos'] if c['campo'] == 'categoria'], ['Categoría'])
        # una que no es gestión remota no tiene la tarjeta
        otra = web(self.ip_bmc, 8080, titulo='Wiki', categoria='panel')
        self.assertNotContains(self.abre(otra.get_absolute_url()), 'id="gestion-remota"')

    def test_las_sugeridas(self):
        w = idrac(self.ip_bmc, identificadores={})
        r = self.abre(w.get_absolute_url())
        self.assertEqual([(s.maquina, s.motivo) for s in r.context['gestion_sugerencias']],
                         [(self.srv01, 'Se llama como su servidor («srv01»).')])
        self.assertContains(r, 'Puede ser la de:')
        self.assertContains(r, 'Es esta')
        # quien solo ve, sin botones
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(w.get_absolute_url())
        self.assertContains(r, 'Puede ser la de:')
        self.assertNotContains(r, 'Es esta')

    def test_es_esta_y_no_es_esta(self):
        w = idrac(self.ip_bmc, identificadores={})
        r = self.client.post(self.gestion_url(w), {'accion': 'confirmar', 'maquina': self.srv01.pk})
        self.assertRedirects(r, f'{w.get_absolute_url()}#gestion-remota', fetch_redirect_response=False)
        w.refresh_from_db()
        self.assertEqual((w.maquina_gestionada, w.gestion, w.gestion_por), (self.srv01, 'confirmada', self.admin))
        self.assertEqual(w.gestion_motivo, 'Se llama como su servidor («srv01»).')
        evento = modelo_eventos(WebEncontrada).objects.filter(pgh_obj_id=w.pk).select_related('pgh_context').latest(
            'pgh_id')
        self.assertEqual(evento.pgh_context.metadata.get('motivo'), 'Gestión remota de «srv01», confirmada')
        # «No es esta»: se quita y no se vuelve a sugerir
        self.client.post(self.gestion_url(w), {'accion': 'descartar', 'maquina': self.srv01.pk})
        w.refresh_from_db()
        self.assertEqual((w.maquina_gestionada, w.gestion), (None, ''))
        self.assertTrue(GestionDescartada.objects.filter(web=w, maquina=self.srv01, por=self.admin).exists())
        self.assertEqual(self.abre(w.get_absolute_url()).context['gestion_sugerencias'], [])

    def test_solo_con_las_sugeridas(self):
        w = idrac(self.ip_bmc, identificadores={})
        otra = Maquina.objects.create(nombre='srv09')
        r = self.client.post(self.gestion_url(w), {'accion': 'confirmar', 'maquina': otra.pk}, follow=True)
        self.assertContains(r, 'Esa máquina no es una de las que se sugieren.')
        for maquina in ('x', '', '-1'):
            self.client.post(self.gestion_url(w), {'accion': 'confirmar', 'maquina': maquina})
        w.refresh_from_db()
        self.assertIsNone(w.maquina_gestionada)

    def test_anadir_su_ip_a_la_maquina(self):
        w = idrac(self.ip_bmc)
        gestion.asocia(w)
        self.client.post(self.gestion_url(w), {'accion': 'anadir_ip'})
        self.ip_bmc.refresh_from_db()
        self.assertEqual(self.ip_bmc.maquina, self.srv01)
        acceso = Acceso.objects.get(maquina=self.srv01)
        self.assertEqual((acceso.tipo, acceso.direccion, acceso.ip, acceso.descripcion),
                         ('gestion', 'https://10.20.0.41/', self.ip_bmc, 'iDRAC 9 (de «Apps encontradas»)'))
        # otra vez: ya está
        r = self.client.post(self.gestion_url(w), {'accion': 'anadir_ip'}, follow=True)
        self.assertContains(r, 'Su IP ya es de la máquina, con su acceso de gestión remota.')
        self.assertEqual(Acceso.objects.filter(maquina=self.srv01).count(), 1)

    def test_no_se_quita_la_ip_a_otra_maquina(self):
        otra = Maquina.objects.create(nombre='srv02')
        DireccionIP.objects.filter(pk=self.ip_bmc.pk).update(maquina=otra)
        w = idrac(self.ip_bmc)
        gestion.asocia(w)
        r = self.client.post(self.gestion_url(w), {'accion': 'anadir_ip'}, follow=True)
        self.assertContains(r, 'Su IP ya es de otra máquina («srv02»).')
        self.ip_bmc.refresh_from_db()
        self.assertEqual(self.ip_bmc.maquina, otra)
        self.assertFalse(Acceso.objects.exists())

    def test_los_permisos(self):
        w = idrac(self.ip_bmc)
        gestion.asocia(w)
        lectura = self.usuario_con_grupo('Solo lectura')
        self.client.force_login(lectura)
        for datos in ({'accion': 'confirmar', 'maquina': self.srv01.pk}, {'accion': 'anadir_ip'}):
            self.assertEqual(self.client.post(self.gestion_url(w), datos).status_code, 403)
        # con el de revisar apps encontradas pero sin el de cambiar IPs: confirma, pero no añade su IP
        revisa = get_user_model().objects.create_user('revisa', '', None)
        revisa.user_permissions.add(*Permission.objects.filter(codename__in=('view_webencontrada',
                                                                             'change_webencontrada')))
        self.client.force_login(revisa)
        self.assertEqual(self.client.post(self.gestion_url(w), {'accion': 'anadir_ip'}).status_code, 403)
        self.assertEqual(self.client.post(self.gestion_url(w), {'accion': 'confirmar', 'maquina': self.srv01.pk})
                         .status_code, 302)
        self.ip_bmc.refresh_from_db()
        self.assertIsNone(self.ip_bmc.maquina)
        self.assertEqual(self.client.get(self.gestion_url(w)).status_code, 405)


class FichaDeLaMaquina(ConGestion):
    def test_su_gestion_remota_en_accesos(self):
        w = idrac(self.ip_bmc)
        gestion.asocia(w)
        r = self.abre(self.srv01.get_absolute_url())
        self.assertContains(r, 'Gestión remota</span>')
        self.assertContains(r, f'<a href="{w.get_absolute_url()}">iDRAC 9</a>', html=False)
        self.assertContains(r, '10.20.0.41')
        # una sugerida, por confirmar
        WebEncontrada.objects.filter(pk=w.pk).update(maquina_gestionada=None, gestion='')
        r = self.abre(self.srv01.get_absolute_url())
        self.assertContains(r, '¿Gestión remota?')
        self.assertContains(r, 'Por confirmar.')


class LaLista(ConGestion):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.bmc = idrac(cls.ip_bmc)
        cls.nginx = web(d.ip_pc, 8080, titulo='Welcome to nginx!', categoria=huellas_web.POR_DEFECTO,
                        producto='Página por defecto de nginx', confianza=huellas_web.ALTA)
        cls.otra_nginx = web(d.ip_pc, 8081, titulo='Welcome to nginx!', categoria=huellas_web.POR_DEFECTO,
                             producto='Página por defecto de nginx', confianza=huellas_web.ALTA)
        cls.sin = web(d.ip_pc, 8082, titulo='Algo')         # aún sin clasificar
        cls.lista = url_de(WebEncontrada, 'lista')

    def filas(self, url):
        return set(self.abre(url).context['table'].data)

    def test_filtros(self):
        self.assertEqual(self.filas(f'{self.lista}?estado=&categoria=por_defecto'), {self.nginx, self.otra_nginx})
        self.assertEqual(self.filas(f'{self.lista}?estado=&categoria=sin_clasificar'), {self.sin})
        self.assertEqual(self.filas(f'{self.lista}?estado=&producto=iDRAC 9'), {self.bmc})
        self.assertEqual(self.filas(f'{self.lista}?estado=&gestion=sin_asociar'), {self.bmc})
        gestion.asocia(self.bmc)
        self.assertEqual(self.filas(f'{self.lista}?estado=&gestion=asociada'), {self.bmc})
        self.assertEqual(self.filas(f'{self.lista}?estado=&gestion=automatica'), {self.bmc})
        self.assertEqual(self.filas(f'{self.lista}?maquina_gestionada={self.srv01.pk}'), {self.bmc})
        WebEncontrada.objects.filter(pk=self.nginx.pk).update(cifrado_debil='TLSv1 · ECDHE-RSA-AES256-SHA')
        self.assertEqual(self.filas(f'{self.lista}?estado=&cifrado_debil=true'), {self.nginx})

    def test_cuantas_de_cada_categoria(self):
        r = self.abre(self.lista)
        cuentas = {clave: n for clave, _, n, _, _ in r.context['categorias']}
        self.assertEqual(cuentas, {'gestion_remota': 1, 'por_defecto': 2, 'sin_clasificar': 1})
        self.assertContains(r, 'Página por defecto · 2')
        # con htmx, también (fuera de la tabla)
        r = self.abre(f'{self.lista}?estado=por_revisar&q=nginx', HTTP_HX_REQUEST='true')
        self.assertContains(r, 'hx-swap-oob="outerHTML"')
        self.assertEqual({clave: n for clave, _, n, _, _ in r.context['categorias']}, {'por_defecto': 2})

    def test_la_columna(self):
        r = self.abre(f'{self.lista}?estado=')
        self.assertContains(r, 'Página por defecto</span>')
        self.assertContains(r, 'Por clasificar')
        self.assertContains(r, '1 posible')       # el iDRAC sin asociar: srv01, por su nº de serie y su nombre

    def test_descartar_las_de_este_filtro(self):
        url = reverse('descubrimiento:webencontrada_descartar_varias')
        filtros = 'estado=por_revisar&categoria=por_defecto'
        r = self.client.post(url, {'filtros': filtros})
        self.assertContains(r, '¿Descartar 2 apps encontradas?')
        self.assertContains(r, 'Página por defecto: 2')
        self.assertEqual(WebEncontrada.objects.filter(estado=EstadoWeb.DESCARTADA).count(), 0)    # aún nada
        r = self.client.post(url, {'filtros': filtros, 'confirmado': 'si'}, follow=True)
        self.assertContains(r, '2 apps encontradas descartadas.')
        self.assertEqual(set(WebEncontrada.objects.filter(estado=EstadoWeb.DESCARTADA)), {self.nginx, self.otra_nginx})
        evento = modelo_eventos(WebEncontrada).objects.filter(pgh_obj_id=self.nginx.pk).select_related(
            'pgh_context').latest('pgh_id')
        self.assertEqual(evento.pgh_context.metadata.get('motivo'), 'Descartada en bloque en «Apps encontradas»')
        self.assertEqual(WebEncontrada.objects.get(pk=self.bmc.pk).estado, EstadoWeb.NUEVA)
        # sin filtros, las por revisar (como la lista)
        r = self.client.post(url, {'filtros': ''})
        self.assertContains(r, '¿Descartar 2 apps encontradas?')

    def test_descartar_varias_con_su_permiso(self):
        url = reverse('descubrimiento:webencontrada_descartar_varias')
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.assertNotContains(self.abre(self.lista), 'Descartar las de este filtro')
        self.assertEqual(self.client.post(url, {'filtros': '', 'confirmado': 'si'}).status_code, 403)
        self.assertFalse(WebEncontrada.objects.filter(estado=EstadoWeb.DESCARTADA).exists())

    def test_exportar(self):
        gestion.asocia(self.bmc)
        r = self.abre(f'{url_de(WebEncontrada, "exportar")}?estado=&categoria=gestion_remota&formato=csv')
        texto = r.content.decode('utf-8-sig')
        cabecera, fila = texto.splitlines()[:2]
        for columna in ('Categoría', 'Producto', 'Confianza', 'Nº de serie del servidor', 'Cifrado débil',
                        'Gestiona a', 'Asociada'):
            self.assertIn(columna, cabecera)
        for valor in ('Gestión remota de servidor', 'iDRAC 9', 'Alta', 'ABC1234', 'srv01', 'Por su nº de serie'):
            self.assertIn(valor, fila)
