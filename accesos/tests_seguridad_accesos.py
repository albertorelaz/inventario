"""
Entradas a la aplicación:
- quien prueba contraseñas queda bloqueado: 5 fallos seguidos de un usuario desde una IP, o 20 desde cualquiera, en 15
  minutos; mientras, ni la buena entra; también en /admin/login/, y se bloquea igual exista o no la cuenta;
- cada entrada, buena o fallida, y cada salida se apuntan (logger «nucleo.acceso» y Acceso) con el usuario, la IP real
  y el navegador, sin la contraseña;
- al entrar se dice cuándo fue el último acceso y los intentos fallidos desde entonces;
- la sesión caduca sin usarse, al cerrar el navegador y, aunque se use, a las 12 horas de entrar.
"""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import bloqueo
from .models import DIAS_QUE_SE_GUARDA, Acceso
from .senales import ENTRADA

CLAVE = 'una-clave-de-prueba-larga'


@override_settings(SECURE_SSL_REDIRECT=False)
class Bloqueo(TestCase):
    def setUp(self):
        self.pepa = get_user_model().objects.create_user('pepa', '', CLAVE)

    def entra(self, clave, usuario='pepa', url=None, **extra):
        return self.client.post(url or reverse('login'), {'username': usuario, 'password': clave}, **extra)

    def test_cinco_fallos_bloquean_y_ni_la_buena_entra(self):
        for _ in range(4):
            self.assertEqual(self.entra('mala').status_code, 200)
        # con 4, la buena aún entra (y vuelve a contar desde cero)
        self.assertEqual(self.entra(CLAVE).status_code, 302)
        self.client.logout()
        for _ in range(5):
            self.assertEqual(self.entra('mala').status_code, 200)
        r = self.entra(CLAVE)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].errors.as_data()['__all__'][0].code, 'bloqueado')
        self.assertContains(r, 'Demasiados intentos fallidos: espera 15 minutos')
        self.assertNotIn('_auth_user_id', self.client.session)
        # tampoco por el admin de Django
        r = self.entra(CLAVE, url=reverse('admin:login'))
        self.assertNotIn('_auth_user_id', self.client.session)
        # pasados los 15 minutos, entra
        Acceso.objects.update(fecha=timezone.now() - timedelta(minutes=16))
        self.assertEqual(self.entra(CLAVE).status_code, 302)

    def test_es_por_usuario_y_por_ip(self):
        for _ in range(5):
            self.entra('mala', REMOTE_ADDR='192.0.2.1')
        # la misma cuenta desde otra IP, y otra cuenta desde la misma, entran
        self.assertEqual(self.entra(CLAVE, REMOTE_ADDR='192.0.2.2').status_code, 302)
        self.client.logout()
        get_user_model().objects.create_user('juan', '', CLAVE)
        self.assertEqual(self.entra(CLAVE, usuario='juan', REMOTE_ADDR='192.0.2.1').status_code, 302)

    def test_un_ataque_repartido_entre_ips_tambien(self):
        for i in range(bloqueo.intentos_usuario()):
            self.entra('mala', REMOTE_ADDR=f'192.0.2.{i + 1}')
        r = self.entra(CLAVE, REMOTE_ADDR='192.0.2.200')
        self.assertContains(r, 'Demasiados intentos fallidos')

    def test_cambiar_las_mayusculas_no_da_mas_intentos(self):
        """El directorio (LDAP) encuentra la misma cuenta con «pepa» y con «PePa»: el bloqueo cuenta igual, desde una
        IP y desde muchas. En el registro queda lo que se escribió."""
        variantes = ['pepa', 'Pepa', 'PEPA', 'pePa', 'PEpa']
        for usuario in variantes:
            self.entra('mala', usuario=usuario, REMOTE_ADDR='192.0.2.1')
        for usuario in ('pepa', 'Pepa', 'pEPA'):
            with self.subTest(usuario):
                self.assertTrue(bloqueo.bloqueado(usuario, '192.0.2.1'))
        self.assertContains(self.entra(CLAVE, REMOTE_ADDR='192.0.2.1'), 'Demasiados intentos fallidos')
        self.assertEqual(sorted(set(Acceso.objects.values_list('usuario', flat=True))), sorted(variantes))
        # desde otra IP, aún entra; con los 20 de cualquier IP (cada uno con otras mayúsculas), ya no
        self.assertFalse(bloqueo.bloqueado('PEPA', '192.0.2.2'))
        for i in range(bloqueo.intentos_usuario()):
            bloqueo.apunta(variantes[i % len(variantes)], f'198.51.100.{i + 1}', False)
        self.assertTrue(bloqueo.bloqueado('pEpA', '192.0.2.2'))
        self.assertContains(self.entra(CLAVE, REMOTE_ADDR='192.0.2.2'), 'Demasiados intentos fallidos')

    def test_exista_o_no_la_cuenta(self):
        """El bloqueo no dice qué cuentas existen: se bloquea igual una que no existe."""
        for _ in range(5):
            self.entra('mala', usuario='no.existe')
        self.assertContains(self.entra('otra', usuario='no.existe'), 'Demasiados intentos fallidos')

    @override_settings(INVENTARIO_PROXIES=['127.0.0.1'])
    def test_cuenta_la_ip_que_pone_el_proxy(self):
        for _ in range(5):
            self.entra('mala', HTTP_X_FORWARDED_FOR='198.51.100.7')
        self.assertEqual(set(Acceso.objects.values_list('ip', flat=True)), {'198.51.100.7'})
        self.assertContains(self.entra(CLAVE, HTTP_X_FORWARDED_FOR='198.51.100.7'), 'Demasiados intentos')
        self.assertEqual(self.entra(CLAVE, HTTP_X_FORWARDED_FOR='198.51.100.8').status_code, 302)

    def test_con_una_sesion_ajena_tampoco_se_prueban_contrasenas_al_cambiarla(self):
        """Cambiar mi contraseña pide la actual: cada una mala se apunta como un intento fallido de entrar y cuenta para
        el mismo bloqueo; bloqueada, ni la buena la cambia. La del admin de Django manda a esta."""
        self.client.force_login(self.pepa)
        url, nueva = reverse('password_change'), 'otra-clave-de-prueba-larga'

        def cambia(actual):
            return self.client.post(url, {'old_password': actual, 'new_password1': nueva, 'new_password2': nueva},
                                    REMOTE_ADDR='192.0.2.7')
        with self.assertLogs('nucleo.acceso', 'WARNING') as registro:
            for _ in range(5):
                r = cambia('mala')
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.context['form'].has_error('old_password', 'password_incorrect'))
        self.assertIn("Contraseña actual mala al cambiarla: usuario='pepa' ip=192.0.2.7", '\n'.join(registro.output))
        self.assertEqual(Acceso.objects.filter(usuario='pepa', ip='192.0.2.7', correcto=False).count(), 5)
        self.assertTrue(bloqueo.bloqueado('pepa', '192.0.2.7'))
        with self.assertLogs('nucleo.acceso', 'WARNING') as registro:
            r = cambia(CLAVE)
        self.assertRedirects(r, url, fetch_redirect_response=False)
        self.assertIn('Cambio de contraseña rechazado (bloqueado)', '\n'.join(registro.output))
        self.assertIn('Demasiados intentos fallidos: espera 15 minutos',
                      ' '.join(str(m) for m in get_messages(r.wsgi_request)))
        self.pepa.refresh_from_db()
        self.assertTrue(self.pepa.check_password(CLAVE))
        self.assertEqual(Acceso.objects.filter(correcto=False).count(), 6)
        # pasado el bloqueo, la buena la cambia (y no apunta ningún fallo)
        Acceso.objects.update(fecha=timezone.now() - timedelta(minutes=16))
        self.assertRedirects(cambia(CLAVE), reverse('password_change_done'), fetch_redirect_response=False)
        self.pepa.refresh_from_db()
        self.assertTrue(self.pepa.check_password(nueva))
        self.assertEqual(Acceso.objects.filter(correcto=False).count(), 6)
        # la del admin
        self.pepa.is_staff = True
        self.pepa.save()
        self.client.force_login(self.pepa)
        self.assertRedirects(self.client.get('/admin/password_change/'), url, fetch_redirect_response=False)

    def test_lo_viejo_se_borra_solo(self):
        Acceso.objects.create(usuario='pepa', ip='192.0.2.1', fecha=timezone.now() - timedelta(DIAS_QUE_SE_GUARDA + 1))
        self.entra('mala')
        self.assertEqual(Acceso.objects.count(), 1)


@override_settings(SECURE_SSL_REDIRECT=False)
class Registro(TestCase):
    def setUp(self):
        self.pepa = get_user_model().objects.create_user('pepa', '', CLAVE)

    def test_entradas_fallos_y_salidas(self):
        with self.assertLogs('nucleo.acceso', 'INFO') as log:
            self.client.post(reverse('login'), {'username': 'pepa\nfalsa', 'password': 'mala'},
                             HTTP_USER_AGENT='Navegador de prueba')
            self.client.post(reverse('login'), {'username': 'pepa', 'password': CLAVE}, REMOTE_ADDR='192.0.2.40')
            self.client.post(reverse('logout'))
        fallo, entrada, salida = log.records
        self.assertEqual(fallo.levelname, 'WARNING')
        # el usuario con repr(): un salto de línea no inventa otra línea en el registro
        self.assertEqual(fallo.getMessage(),
                         "Entrada fallida: usuario='pepa\\nfalsa' ip=127.0.0.1 navegador='Navegador de prueba'")
        self.assertEqual(entrada.levelname, 'INFO')
        self.assertIn("Entrada: usuario='pepa' ip=192.0.2.40", entrada.getMessage())
        self.assertEqual(salida.getMessage(), "Salida: usuario='pepa' ip=127.0.0.1")
        self.assertNotIn('mala', '\n'.join(log.output))
        self.assertNotIn(CLAVE, '\n'.join(log.output))
        self.assertEqual(list(Acceso.objects.order_by('fecha').values_list('usuario', 'correcto')),
                         [('pepa\nfalsa', False), ('pepa', True)])

    def test_el_bloqueo_sale_como_error(self):
        with self.assertLogs('nucleo.acceso', 'INFO') as log:
            for _ in range(6):
                self.client.post(reverse('login'), {'username': 'pepa', 'password': 'mala'})
        niveles = [r.levelname for r in log.records]
        self.assertEqual(niveles, ['WARNING'] * 4 + ['ERROR', 'WARNING'])
        self.assertIn('Bloqueado 15 minutos', log.records[4].getMessage())
        self.assertIn('Entrada rechazada (bloqueado)', log.records[5].getMessage())

    def test_al_entrar_el_ultimo_acceso_y_los_fallos(self):
        antes = timezone.now() - timedelta(days=2)
        Acceso.objects.create(usuario='pepa', ip='192.0.2.1', correcto=True, fecha=antes)
        Acceso.objects.create(usuario='pepa', ip='198.51.100.9', correcto=False, fecha=antes + timedelta(hours=1))
        Acceso.objects.create(usuario='pepa', ip='198.51.100.9', correcto=False, fecha=antes + timedelta(hours=2))
        r = self.client.post(reverse('login'), {'username': 'pepa', 'password': CLAVE})
        [mensaje] = list(get_messages(r.wsgi_request))
        self.assertEqual(mensaje.level_tag, 'warning')
        self.assertIn(f'Tu último acceso fue el {timezone.localtime(antes):%d/%m/%Y a las %H:%M}.', mensaje.message)
        self.assertIn('Desde entonces ha habido 2 intentos fallidos de entrar con tu usuario', mensaje.message)
        # la siguiente vez, sin fallos en medio: solo la fecha
        self.client.logout()
        r = self.client.post(reverse('login'), {'username': 'pepa', 'password': CLAVE})
        [mensaje] = list(get_messages(r.wsgi_request))
        self.assertEqual(mensaje.level_tag, 'info')
        self.assertNotIn('intento', mensaje.message)

    def test_los_fallos_con_otras_mayusculas_tambien_se_cuentan(self):
        antes = timezone.now() - timedelta(days=2)
        Acceso.objects.create(usuario='Pepa', ip='192.0.2.1', correcto=True, fecha=antes)
        Acceso.objects.create(usuario='PEPA', ip='198.51.100.9', correcto=False, fecha=antes + timedelta(hours=1))
        r = self.client.post(reverse('login'), {'username': 'pepa', 'password': CLAVE})
        [mensaje] = list(get_messages(r.wsgi_request))
        self.assertIn(f'Tu último acceso fue el {timezone.localtime(antes):%d/%m/%Y a las %H:%M}.', mensaje.message)
        self.assertIn('Desde entonces ha habido 1 intento fallido', mensaje.message)

    def test_el_registro_se_ve_en_el_admin_sin_cambiarlo(self):
        admin = get_user_model().objects.create_superuser('admin', '', CLAVE)
        Acceso.objects.create(usuario='pepa', ip='192.0.2.1', correcto=False)
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse('admin:accesos_acceso_changelist')), '192.0.2.1')
        self.assertEqual(self.client.get(reverse('admin:accesos_acceso_add')).status_code, 403)


@override_settings(SECURE_SSL_REDIRECT=False)
class Sesion(TestCase):
    def test_ajustes(self):
        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)
        self.assertLessEqual(settings.SESSION_COOKIE_AGE, 60 * 60)

    def test_la_cookie_no_sobrevive_al_navegador_y_se_renueva_con_el_uso(self):
        get_user_model().objects.create_user('pepa', '', CLAVE)
        r = self.client.post(reverse('login'), {'username': 'pepa', 'password': CLAVE})
        cookie = r.cookies[settings.SESSION_COOKIE_NAME]
        self.assertEqual(cookie['max-age'], '')                         # de sesión del navegador: sin Max-Age
        r = self.client.get('/')
        self.assertIn(settings.SESSION_COOKIE_NAME, r.cookies)          # cada petición la renueva

    def test_a_las_12_horas_hay_que_volver_a_entrar(self):
        pepa = get_user_model().objects.create_superuser('pepa', '', CLAVE)
        self.client.force_login(pepa)
        self.assertEqual(self.client.get('/').status_code, 200)
        sesion = self.client.session
        sesion[ENTRADA] = (timezone.now() - timedelta(hours=12, minutes=1)).timestamp()
        sesion.save()
        r = self.client.get('/personas/')
        self.assertRedirects(r, f"{reverse('login')}?next=/personas/", fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_una_sesion_sin_hora_de_entrada_empieza_a_contar(self):
        pepa = get_user_model().objects.create_superuser('pepa', '', CLAVE)
        self.client.force_login(pepa)
        sesion = self.client.session
        del sesion[ENTRADA]
        sesion.save()
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertAlmostEqual(self.client.session[ENTRADA], timezone.now().timestamp(), delta=60)

    def test_la_limpieza_diaria_borra_las_caducadas(self):
        """Django no borra solo las sesiones caducadas de la base: lo hace la limpieza diaria (accesos/limpiezas.py)."""
        import io

        from django.contrib.sessions.models import Session
        from django.core.management import call_command

        from nucleo import registros

        from .limpiezas import LIMPIEZAS, sesiones_caducadas
        pepa = get_user_model().objects.create_user('pepa', '', CLAVE)
        self.client.force_login(pepa)
        viva = self.client.session.session_key
        ahora = timezone.now()
        for n in range(3):
            Session.objects.create(session_key=f'caducada{n:032d}', session_data='', expire_date=ahora - timedelta(n))
        self.assertEqual(sesiones_caducadas(ahora + timedelta(seconds=1))[0], 3)
        self.assertEqual(list(Session.objects.values_list('session_key', flat=True)), [viva])
        self.assertEqual(self.client.get('/').status_code, 200)        # la que sigue viva, sirve
        # la encuentra la limpieza diaria
        self.assertIn(sesiones_caducadas, [r.funcion for r in registros.limpiezas()])
        self.assertEqual(LIMPIEZAS, [sesiones_caducadas])
        Session.objects.create(session_key='caducada' + 'x' * 32, session_data='', expire_date=ahora - timedelta(1))
        salida = io.StringIO()
        call_command('limpieza_diaria', stdout=salida, no_color=True)
        self.assertIn('Sesiones caducadas (se borran: ya no sirven para entrar): 1 fila', salida.getvalue())
        self.assertEqual(list(Session.objects.values_list('session_key', flat=True)), [viva])
