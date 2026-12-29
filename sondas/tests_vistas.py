"""
Administración → Sondas: solo la administración (ningún grupo la ve ni entra), el alta con el token una sola vez (y en
la base solo su huella), cambiar el token, revocar, borrar, los segmentos que se le pueden asignar, cómo está cada una
en la lista y la nota en la ficha del segmento.
"""
import hashlib
from datetime import timedelta
from unittest import mock

from django.apps import apps
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from nucleo.pruebas import PruebaWeb, red
from red.models import VRF, Segmento

from . import tokens
from .models import EstadoInforme, ReporteSonda, SegmentoDeSonda, Sonda, TokenSonda

IMAGEN = {'INVENTARIO_IMAGEN': 'registro.example.org/inventario@sha256:' + 'b' * 64,
          'INVENTARIO_IMAGEN_ID': 'sha256:' + 'c' * 64}


class ConSondas(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.almacen = Segmento.objects.create(red=red('10.20.0.0/24'), descripcion='Almacén', escanear=True)
        cls.taller = Segmento.objects.create(red=red('10.20.7.0/24'), descripcion='Taller', escanear=True)
        cls.sin = Segmento.objects.create(red=red('10.20.8.0/24'), escanear=False)
        cls.agrupa = Segmento.objects.create(red=red('10.20.16.0/20'))
        Segmento.objects.create(red=red('10.20.16.0/24'))
        cls.de_vrf = Segmento.objects.create(red=red('10.20.9.0/24'), vrf=VRF.objects.create(nombre='Invitados'))
        cls.v6 = Segmento.objects.create(red=red('2001:db8:20::/64'))
        cls.otra = Sonda.objects.create(nombre='Taller')
        SegmentoDeSonda.objects.create(sonda=cls.otra, segmento=cls.taller)

    def da_de_alta(self, **datos):
        with mock.patch.dict('os.environ', IMAGEN), self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(reverse('sondas:alta'), {'nombre': 'Almacén', 'descripcion': 'Nave 2',
                                                          'segmentos': [self.almacen.pk], **datos})
        self.assertEqual(r.status_code, 200)
        return r, Sonda.objects.get(nombre='Almacén')


class SoloLaAdministracion(ConSondas):
    def urls(self):
        pk = self.otra.pk
        return [('get', reverse('sondas:lista')), ('get', reverse('sondas:alta')), ('post', reverse('sondas:alta')),
                ('get', reverse('sondas:ficha', args=[pk])), ('get', reverse('sondas:editar', args=[pk])),
                ('post', reverse('sondas:token', args=[pk])), ('post', reverse('sondas:revocar', args=[pk])),
                ('get', reverse('sondas:borrar', args=[pk])), ('post', reverse('sondas:borrar', args=[pk]))]

    def test_ningun_grupo(self):
        for grupo in ('Uso diario', 'Solo lectura'):
            usuario = self.usuario_con_grupo(grupo)
            self.client.force_login(usuario)
            self.assertFalse(usuario.has_perm('sondas.view_sonda'), grupo)
            for metodo, url in self.urls():
                with self.subTest(grupo=grupo, url=url, metodo=metodo), self.assertLogs('django.request', 'WARNING'):
                    self.assertEqual(getattr(self.client, metodo)(url).status_code, 403)
            # ni en el menú ni en la ficha del segmento (su nombre sí, sin enlace)
            r = self.abre('/')
            self.assertNotIn('Sondas', [e['texto'] for s in r.context['menu'] for e in s['entradas']])
            r = self.abre(self.taller.get_absolute_url())
            self.assertContains(r, 'Lo escanea la sonda Taller, no el escáner del servidor')
            self.assertNotContains(r, reverse('sondas:ficha', args=[self.otra.pk]))
        self.assertTrue(Sonda.objects.filter(pk=self.otra.pk, revocada=None).exists())

    def test_sin_entrar(self):
        self.client.logout()
        for metodo, url in self.urls():
            with self.subTest(url=url, metodo=metodo):
                r = getattr(self.client, metodo)(url)
                self.assertEqual(r.status_code, 302)
                self.assertIn('/cuentas/login/', r['Location'])

    def test_en_el_menu_de_administracion(self):
        r = self.abre('/')
        secciones = {s['titulo']: [e['texto'] for e in s['entradas']] for s in r.context['menu']}
        self.assertIn('Sondas', secciones['Administración'])
        self.assertContains(r, reverse('sondas:lista'))


class ElAlta(ConSondas):
    def test_el_token_una_sola_vez_y_en_la_base_su_huella(self):
        r, sonda = self.da_de_alta()
        token = r.context['token']
        self.assertTrue(tokens.es_uno(token))
        self.assertContains(r, token)
        self.assertEqual(r['Cache-Control'].replace(' ', '').split(',').count('no-store'), 1)
        # la orden de instalación, con este servidor y la imagen del central
        self.assertContains(r, 'sudo bash instalar.sh --servidor https://testserver')
        self.assertContains(r, f"--imagen '{IMAGEN['INVENTARIO_IMAGEN']}' --imagen-id '{IMAGEN['INVENTARIO_IMAGEN_ID']}'")
        self.assertContains(r, 'TCP 443')
        self.assertEqual(list(sonda.asignados.values_list('segmento', flat=True)), [self.almacen.pk])
        self.assertEqual(TokenSonda.objects.get(sonda=sonda).huella, hashlib.sha256(token.encode()).hexdigest())
        self.assertEqual(tokens.quien(f'Bearer {token}'), sonda)
        # el token no está en ninguna tabla (ni en el historial)
        with connection.cursor() as c:
            for modelo in apps.get_models():
                if not modelo._meta.managed or modelo._meta.proxy:
                    continue
                tabla = modelo._meta.db_table
                columnas = [f.column for f in modelo._meta.concrete_fields
                            if f.get_internal_type() in ('CharField', 'TextField', 'JSONField')]
                for columna in columnas:
                    c.execute(f'SELECT count(*) FROM "{tabla}" WHERE "{columna}"::text LIKE %s',  # noqa: S608
                              [f'%{token[6:]}%'])
                    self.assertEqual(c.fetchone()[0], 0, f'{tabla}.{columna}')
        # ni en la ficha ni en la lista
        for url in (sonda.get_absolute_url(), reverse('sondas:lista')):
            self.assertNotContains(self.abre(url), token[6:])

    def test_sin_la_imagen_en_el_env_del_central(self):
        with mock.patch.dict('os.environ', {'INVENTARIO_IMAGEN': '', 'INVENTARIO_IMAGEN_ID': ''}), \
                self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(reverse('sondas:alta'), {'nombre': 'Almacén', 'segmentos': []})
        self.assertContains(r, "--imagen '&lt;INVENTARIO_IMAGEN del servidor&gt;'")
        self.assertNotContains(r, '--imagen-id')

    def test_los_segmentos_que_se_le_pueden_dar(self):
        r = self.abre(reverse('sondas:alta'))
        opciones = set(r.context['form'].fields['segmentos'].queryset)
        # los de la tabla global, IPv4, que no agrupan otros y no son de otra sonda (sin «Escanear», también)
        self.assertIn(self.almacen, opciones)
        self.assertIn(self.sin, opciones)
        for fuera in (self.taller, self.agrupa, self.de_vrf, self.v6):
            self.assertNotIn(fuera, opciones)
        self.assertContains(r, '10.20.8.0/24 (sin «Escanear»: no se recorre)')
        # el de otra sonda no se le puede dar
        r = self.client.post(reverse('sondas:alta'), {'nombre': 'Almacén', 'segmentos': [self.taller.pk]})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context['form'].errors['segmentos'])
        self.assertFalse(Sonda.objects.filter(nombre='Almacén').exists())
        # al editar, los suyos siguen saliendo
        r = self.abre(reverse('sondas:editar', args=[self.otra.pk]))
        self.assertIn(self.taller, set(r.context['form'].fields['segmentos'].queryset))
        self.assertEqual(r.context['form'].initial['segmentos'], [self.taller.pk])

    def test_editar_sus_segmentos(self):
        _, sonda = self.da_de_alta()
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(reverse('sondas:editar', args=[sonda.pk]),
                                 {'nombre': 'Almacén', 'descripcion': '', 'segmentos': [self.sin.pk]})
        self.assertRedirects(r, sonda.get_absolute_url())
        self.assertEqual(list(sonda.asignados.values_list('segmento', flat=True)), [self.sin.pk])
        self.assertFalse(SegmentoDeSonda.objects.filter(segmento=self.almacen).exists())

    def test_un_nombre_repetido(self):
        r = self.client.post(reverse('sondas:alta'), {'nombre': 'Taller', 'segmentos': []})
        self.assertTrue(r.context['form'].errors['nombre'])
        self.assertEqual(Sonda.objects.count(), 1)


class SuToken(ConSondas):
    def test_cambiarlo(self):
        r, sonda = self.da_de_alta()
        viejo = r.context['token']
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(reverse('sondas:token', args=[sonda.pk]))
        nuevo = r.context['token']
        self.assertNotEqual(nuevo, viejo)
        self.assertEqual(r['Cache-Control'].replace(' ', '').split(',').count('no-store'), 1)
        self.assertIsNone(tokens.quien(f'Bearer {viejo}'))
        self.assertEqual(tokens.quien(f'Bearer {nuevo}'), sonda)
        self.assertEqual(TokenSonda.objects.filter(sonda=sonda).count(), 1)

    def test_revocarla(self):
        r, sonda = self.da_de_alta()
        token = r.context['token']
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(reverse('sondas:revocar', args=[sonda.pk]), follow=True)
        self.assertContains(r, 'revocada: su token ya no vale')
        sonda.refresh_from_db()
        self.assertIsNotNone(sonda.revocada)
        self.assertIsNone(tokens.quien(f'Bearer {token}'))
        self.assertFalse(TokenSonda.objects.filter(sonda=sonda).exists())
        self.assertContains(self.abre(reverse('sondas:lista')), 'Revocada')
        # sus segmentos siguen siendo suyos, y la ficha del segmento lo dice
        self.assertContains(self.abre(self.almacen.get_absolute_url()), 'está revocada')
        # la API, como con un token que no vale
        with self.assertLogs('django.request', 'WARNING'):
            r = self.client.get(reverse('sondas:api_configuracion'), HTTP_AUTHORIZATION=f'Bearer {token}')
        self.assertEqual(r.status_code, 401)
        # con otro token vuelve a valer
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(reverse('sondas:token', args=[sonda.pk]))
        sonda.refresh_from_db()
        self.assertIsNone(sonda.revocada)
        self.assertEqual(tokens.quien(f'Bearer {r.context["token"]}'), sonda)

    def test_solo_por_post(self):
        for nombre in ('sondas:token', 'sondas:revocar'):
            with self.subTest(nombre), self.assertLogs('django.request', 'WARNING'):
                self.assertEqual(self.client.get(reverse(nombre, args=[self.otra.pk])).status_code, 405)


class Borrarla(ConSondas):
    def test_sus_segmentos_vuelven_al_central(self):
        ReporteSonda.objects.create(sonda=self.otra, recibido=timezone.now(), tipo='barrido', contenido=b'')
        r = self.abre(reverse('sondas:borrar', args=[self.otra.pk]))
        self.assertContains(r, '10.20.7.0/24')
        with self.assertLogs('nucleo.auditoria', 'INFO'):
            r = self.client.post(reverse('sondas:borrar', args=[self.otra.pk]), follow=True)
        self.assertRedirects(r, reverse('sondas:lista'))
        self.assertContains(r, 'Sus segmentos los vuelve a recorrer el escáner del central')
        self.assertFalse(Sonda.objects.filter(pk=self.otra.pk).exists())
        self.assertFalse(ReporteSonda.objects.exists())
        self.assertTrue(Segmento.objects.filter(pk=self.taller.pk).exists())
        self.assertNotContains(self.abre(self.taller.get_absolute_url()), 'Lo escanea la sonda')


class LaLista(ConSondas):
    def test_como_esta_cada_una(self):
        ahora = timezone.now()
        al_dia = Sonda.objects.create(nombre='Al día', ultima_conexion=ahora, version=IMAGEN['INVENTARIO_IMAGEN_ID'],
                                      ultimo_informe=ahora, ultima_ip='192.0.2.40')
        ReporteSonda.objects.create(sonda=al_dia, recibido=ahora, tipo='barrido', contenido=b'',
                                    estado=EstadoInforme.APLICADO, descartados=7)
        vieja = Sonda.objects.create(nombre='Vieja', ultima_conexion=ahora - timedelta(hours=2), version='sha256:otra')
        con_errores = Sonda.objects.create(nombre='Con errores', ultima_conexion=ahora)
        ReporteSonda.objects.create(sonda=con_errores, recibido=ahora, tipo='puertos', contenido=b'',
                                    estado=EstadoInforme.ERROR, errores='RuntimeError: sin base')
        Sonda.objects.create(nombre='Revocada', ultima_conexion=ahora, revocada=ahora)
        with mock.patch.dict('os.environ', IMAGEN):
            r = self.abre(reverse('sondas:lista'))
        estados = {f['s'].nombre: f['estado'] for f in r.context['filas']}
        self.assertEqual(estados, {'Al día': 'Al día', 'Vieja': 'Sin noticias', 'Con errores': 'Con errores',
                                   'Revocada': 'Revocada', 'Taller': 'Aún no se ha conectado'})
        self.assertContains(r, 'La del servidor')
        self.assertContains(r, 'Otra: actualízala')
        self.assertContains(r, 'desde 192.0.2.40')
        fila = next(f for f in r.context['filas'] if f['s'].nombre == 'Al día')
        self.assertEqual(fila['s'].descartados_dias, 7)
        # la ficha, con su último informe y su error
        r = self.abre(reverse('sondas:ficha', args=[con_errores.pk]))
        self.assertContains(r, 'RuntimeError: sin base')
        self.assertContains(r, 'Con errores')
