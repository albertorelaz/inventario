"""
El doble factor al entrar (accesos/doble_factor.py, accesos/vistas.py, accesos/totp.py):
- los códigos del móvil (RFC 6238, con sus vectores de prueba), el margen de un paso y que un código no vale dos veces;
- el alta con el código QR y su confirmación, los códigos de recuperación (cada uno una vez), hacer otros y quitarlo;
- la entrada: contraseña buena → página del código → dentro; un código malo no entra y cuenta para el bloqueo; lo
  pendiente caduca; /admin/login/ no deja entrar solo con la contraseña; también con una cuenta del dominio;
- obligatorio (Ajustes → Seguridad) para los superusuarios o para todos, y que sin la clave de cifrado no se puede;
- un superusuario lo quita (admin y manage.py quita_doble_factor), y el límite de nginx cubre la página del código.
"""
import base64
import io
import re
import unittest
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.management import CommandError, call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from descubrimiento import cifrado
from nucleo.models import Ajustes

from . import bloqueo, doble_factor, totp
from .models import Acceso, DobleFactor
from .vistas import ALTA, PENDIENTE

CLAVE = 'una-clave-de-prueba-larga'
CLAVE_CIFRADO = 'solo-para-las-pruebas-del-doble-factor-0123456789'
RAIZ = Path(settings.BASE_DIR)


def activa_para(usuario):
    """Le pone el doble factor ya activo, sin pasar por la página: (secreto, códigos de recuperación en claro)."""
    secreto = totp.nuevo_secreto()
    doble = DobleFactor(usuario=usuario, secreto=cifrado.cifra(secreto), activo=True, activado=timezone.now())
    codigos = doble_factor._nuevos_codigos(doble)
    doble.save()
    return secreto, codigos


def ahora(secreto, mas=0):
    """El código del móvil de ahora (o del paso siguiente, con mas=1: también vale y no es el mismo)."""
    return totp.codigo(secreto, totp.paso() + mas)


class Totp(SimpleTestCase):
    def test_vectores_del_rfc_6238(self):
        """Los de SHA-1 del apéndice B (8 cifras); con 6, sus 6 últimas."""
        clave = b'12345678901234567890'
        secreto = base64.b32encode(clave).decode()
        for segundos, esperado in ((59, '94287082'), (1111111109, '07081804'), (1111111111, '14050471'),
                                   (1234567890, '89005924'), (2000000000, '69279037'), (20000000000, '65353130')):
            with self.subTest(segundos):
                self.assertEqual(totp.hotp(clave, segundos // 30, 8), esperado)
                self.assertEqual(totp.codigo(secreto, totp.paso(segundos)), esperado[-6:])
                self.assertEqual(totp.paso_valido(secreto, esperado[-6:], ahora=segundos), segundos // 30)

    def test_solo_cifras_del_0_al_9(self):
        """Las de otros alfabetos (las del teclado de ancho completo o el árabe) no valen: antes llegaban a
        compare_digest, que no compara textos que no son ASCII (un error 500)."""
        secreto = totp.nuevo_secreto()
        bueno = totp.codigo(secreto, totp.paso())
        for cifras in ('０１２３４５６７８９', '٠١٢٣٤٥٦٧٨٩'):
            with self.subTest(cifras):
                self.assertIsNone(totp.paso_valido(secreto, bueno.translate(str.maketrans('0123456789', cifras))))
        self.assertIsNotNone(totp.paso_valido(secreto, bueno))

    def test_el_secreto_en_base32(self):
        secreto = totp.nuevo_secreto()
        self.assertRegex(secreto, r'^[A-Z2-7]{32}$')          # 160 bits, sin los = del final
        self.assertEqual(len(totp.clave(secreto)), 20)
        self.assertEqual(base64.b32encode(totp.clave(secreto)).decode(), secreto)
        # como lo escribe una persona: en minúsculas y en grupos
        escrito = ' '.join(secreto[i:i + 4] for i in range(0, 32, 4)).lower()
        self.assertEqual(totp.clave(escrito), totp.clave(secreto))
        self.assertNotEqual(totp.nuevo_secreto(), secreto)

    def test_un_paso_de_margen(self):
        secreto = totp.nuevo_secreto()
        t = 1_800_000_000
        for desfase, vale in ((-60, False), (-30, True), (0, True), (30, True), (60, False)):
            with self.subTest(desfase):
                codigo = totp.codigo(secreto, totp.paso(t + desfase))
                self.assertEqual(totp.paso_valido(secreto, codigo, ahora=t) is not None, vale)

    def test_un_codigo_no_vale_dos_veces(self):
        secreto = totp.nuevo_secreto()
        t = 1_800_000_000
        codigo = totp.codigo(secreto, totp.paso(t))
        usado = totp.paso_valido(secreto, codigo, ahora=t)
        self.assertIsNone(totp.paso_valido(secreto, codigo, ultimo=usado, ahora=t))
        # ni uno de antes del último usado, aunque esté en el margen
        self.assertIsNone(totp.paso_valido(secreto, totp.codigo(secreto, usado - 1), ultimo=usado, ahora=t))
        # el siguiente, sí
        self.assertEqual(totp.paso_valido(secreto, totp.codigo(secreto, usado + 1), ultimo=usado, ahora=t), usado + 1)

    def test_solo_seis_cifras(self):
        secreto = totp.nuevo_secreto()
        codigo = totp.codigo(secreto, totp.paso())
        self.assertIsNotNone(totp.paso_valido(secreto, f' {codigo[:3]} {codigo[3:]} '))
        for malo in ('', '12345', '1234567', 'abcdef', codigo + '0', None):
            self.assertIsNone(totp.paso_valido(secreto, malo))

    def test_la_uri_del_qr(self):
        uri = totp.uri('JBSWY3DPEHPK3PXP', 'ana.gil')
        self.assertTrue(uri.startswith('otpauth://totp/Inventario:ana.gil?'))
        for parte in ('secret=JBSWY3DPEHPK3PXP', 'issuer=Inventario', 'algorithm=SHA1', 'digits=6', 'period=30'):
            self.assertIn(parte, uri)
        self.assertIn('Inventario:ana%20gil', totp.uri('X', 'ana gil'))


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_CIFRADO, SECURE_SSL_REDIRECT=False)
class Alta(TestCase):
    def setUp(self):
        self.pepa = get_user_model().objects.create_user('pepa', '', CLAVE)
        self.client.force_login(self.pepa)

    def secreto_de_la_pagina(self, r):
        return re.search(r'<code class="text-break">([A-Z2-7 ]+)</code>', r.content.decode()).group(1).replace(' ', '')

    def test_el_menu_lleva_a_la_pagina(self):
        r = self.client.get(reverse('inicio'))
        self.assertContains(r, f'href="{reverse("doble_factor")}"')

    def test_alta(self):
        r = self.client.get(reverse('doble_factor'))
        self.assertContains(r, '<svg viewBox="0 0 ')
        self.assertContains(r, 'aria-label="Código QR para la aplicación del móvil"')
        self.assertNotContains(r, '<script>')
        secreto = self.secreto_de_la_pagina(r)
        alta = DobleFactor.objects.get(usuario=self.pepa)
        self.assertFalse(alta.activo)
        # cifrado: en la base no está en claro
        self.assertNotIn(secreto, alta.secreto)
        self.assertEqual(cifrado.descifra(alta.secreto), secreto)
        # al volver a la página, el mismo (el móvil ya lo puede tener escaneado)
        self.assertEqual(self.secreto_de_la_pagina(self.client.get(reverse('doble_factor'))), secreto)
        self.assertFalse(doble_factor.activo(self.pepa))
        # un código malo no lo activa
        malo = '000000' if ahora(secreto) != '000000' else '111111'
        r = self.client.post(reverse('doble_factor_activar'), {'codigo': malo})
        self.assertContains(r, 'Ese código no vale')
        self.assertFalse(doble_factor.activo(self.pepa))
        # uno bueno, sí: y enseña los 10 códigos de recuperación, que solo se guardan como huella
        with self.assertLogs('nucleo.acceso', 'INFO') as registro:
            r = self.client.post(reverse('doble_factor_activar'), {'codigo': ahora(secreto)})
        self.assertIn("Doble factor activado: usuario='pepa'", registro.output[0])
        codigos = re.findall(r'<code class="fs-3">([a-z0-9-]+)</code>', r.content.decode())
        self.assertEqual(len(codigos), 10)
        self.assertTrue(all(re.fullmatch(r'[2-9a-z]{4}-[2-9a-z]{4}-[2-9a-z]{4}', c) for c in codigos))
        doble = DobleFactor.objects.get(usuario=self.pepa)
        self.assertTrue(doble.activo)
        self.assertEqual(len(doble.codigos), 10)
        for codigo in codigos:
            self.assertNotIn(doble_factor.normaliza(codigo), str(doble.codigos))
        self.assertIn('no-store', r.headers['Cache-Control'])
        # ya activo, la página ya no enseña el QR, sino los códigos que quedan
        r = self.client.get(reverse('doble_factor'))
        self.assertNotContains(r, '<svg viewBox')
        self.assertContains(r, 'Te quedan <strong>10</strong> códigos de recuperación')

    @override_settings(INVENTARIO_CLAVE_CIFRADO='')
    def test_sin_la_clave_de_cifrado_no_se_puede(self):
        r = self.client.get(reverse('doble_factor'))
        self.assertContains(r, 'Falta la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO')
        self.assertNotContains(r, '<svg viewBox')
        self.assertFalse(DobleFactor.objects.exists())
        self.assertIsNone(doble_factor.activa(self.pepa, '123456', ''))

    def test_el_alta_a_medias_solo_la_ve_la_sesion_que_la_empezo(self):
        # otra sesión de la misma cuenta (quien sepa la contraseña, por ejemplo) no ve el secreto del alta a medias:
        # recibe uno nuevo, y el de antes ya no se puede confirmar
        primero = self.secreto_de_la_pagina(self.client.get(reverse('doble_factor')))
        otro = Client()
        otro.force_login(self.pepa)
        segundo = self.secreto_de_la_pagina(otro.get(reverse('doble_factor')))
        self.assertNotEqual(segundo, primero)
        self.assertEqual(cifrado.descifra(DobleFactor.objects.get(usuario=self.pepa).secreto), segundo)
        # en la primera sesión, un código del primero no lo activa (y la página enseña otro secreto)
        r = self.client.post(reverse('doble_factor_activar'), {'codigo': ahora(primero)})
        self.assertContains(r, 'Ese código no vale')
        self.assertFalse(doble_factor.activo(self.pepa))
        tercero = self.secreto_de_la_pagina(r)
        self.assertNotIn(tercero, (primero, segundo))
        # ni en la otra, un código de un secreto que no es el suyo
        r = otro.post(reverse('doble_factor_activar'), {'codigo': ahora(tercero)})
        self.assertContains(r, 'Ese código no vale')
        self.assertFalse(doble_factor.activo(self.pepa))
        # sin la marca de la sesión, tampoco
        self.assertIsNone(doble_factor.activa(self.pepa, ahora(self.secreto_de_la_pagina(r)), ''))
        self.assertIsNone(doble_factor.activa(self.pepa, ahora(self.secreto_de_la_pagina(r)), 'otra-marca'))
        # la marca no se guarda en claro en la base, sino su huella
        alta = DobleFactor.objects.get(usuario=self.pepa)
        self.assertNotEqual(alta.marca, otro.session[ALTA])
        self.assertEqual(len(alta.marca), 64)
        # con el código del suyo, sí; la marca ya no hace falta
        r = otro.post(reverse('doble_factor_activar'), {'codigo': ahora(self.secreto_de_la_pagina(r))})
        self.assertEqual(len(re.findall(r'<code class="fs-3">', r.content.decode())), 10)
        self.assertTrue(doble_factor.activo(self.pepa))
        self.assertEqual(DobleFactor.objects.get(usuario=self.pepa).marca, '')
        self.assertNotIn(ALTA, otro.session)

    def test_codigos_de_recuperacion(self):
        secreto, codigos = activa_para(self.pepa)
        # cada uno, una vez (con mayúsculas, espacios o sin guiones también)
        self.assertEqual(doble_factor.comprueba(self.pepa, codigos[0].upper().replace('-', ' ')),
                         (doble_factor.RECUPERACION, 9))
        self.assertEqual(doble_factor.comprueba(self.pepa, codigos[0]), (None, 9))
        self.assertEqual(doble_factor.comprueba(self.pepa, 'abcd-efgh-jkmn'), (None, 9))
        # hacer otros: con un código malo, nada; con uno bueno, otros 10 y los de antes dejan de valer
        with self.assertLogs('nucleo.acceso', 'WARNING') as registro:
            r = self.client.post(reverse('doble_factor_codigos'), {'codigo': 'mal'})
        self.assertIn("Entrada fallida: usuario='pepa'", registro.output[1])
        self.assertRedirects(r, reverse('doble_factor'))
        self.assertEqual(len(DobleFactor.objects.get(usuario=self.pepa).codigos), 9)
        r = self.client.post(reverse('doble_factor_codigos'), {'codigo': ahora(secreto)})
        nuevos = re.findall(r'<code class="fs-3">([a-z0-9-]+)</code>', r.content.decode())
        self.assertEqual(len(nuevos), 10)
        self.assertEqual(doble_factor.comprueba(self.pepa, codigos[1]), (None, 10))
        self.assertEqual(doble_factor.comprueba(self.pepa, nuevos[0]), (doble_factor.RECUPERACION, 9))
        # el mismo código del móvil ya no vale para otra cosa
        self.assertEqual(doble_factor.comprueba(self.pepa, ahora(secreto))[0], None)

    def test_dentro_un_codigo_malo_cuenta_para_el_bloqueo(self):
        # con una sesión robada (sin la contraseña) tampoco se pueden probar códigos sin fin en «Hacer otros» y
        # «Quitar»: cuentan como intentos fallidos de entrar, y al quinto ni un código bueno vale
        secreto, _ = activa_para(self.pepa)
        malo = '123456' if ahora(secreto) != '123456' else '654321'
        for i in range(bloqueo.intentos()):
            url = 'doble_factor_codigos' if i % 2 else 'doble_factor_quitar'
            with self.assertLogs('nucleo.acceso', 'WARNING') as registro:
                self.assertRedirects(self.client.post(reverse(url), {'codigo': malo}), reverse('doble_factor'))
            self.assertIn("Código del doble factor incorrecto al ", registro.output[0])
        self.assertEqual(Acceso.objects.filter(usuario='pepa', correcto=False).count(), bloqueo.intentos())
        self.assertTrue(bloqueo.bloqueado('pepa', '127.0.0.1'))
        for url in ('doble_factor_quitar', 'doble_factor_codigos'):
            with self.assertLogs('nucleo.acceso', 'WARNING') as registro:
                r = self.client.post(reverse(url), {'codigo': ahora(secreto)}, follow=True)
            self.assertIn("Código del doble factor rechazado (bloqueado): usuario='pepa'", registro.output[0])
            self.assertContains(r, 'Demasiados intentos fallidos: espera 15 minutos')
            self.assertTrue(doble_factor.activo(self.pepa))
        # el código bueno ni se ha mirado: aún vale
        self.assertEqual(doble_factor.comprueba(self.pepa, ahora(secreto))[0], doble_factor.MOVIL)

    def test_un_codigo_con_cifras_de_otro_alfabeto_no_vale_y_cuenta(self):
        secreto, _ = activa_para(self.pepa)
        raro = ahora(secreto).translate(str.maketrans('0123456789', '０１２３４５６７８９'))
        self.assertEqual(doble_factor.comprueba(self.pepa, raro)[0], None)
        with self.assertLogs('nucleo.acceso', 'WARNING') as registro:
            r = self.client.post(reverse('doble_factor_quitar'), {'codigo': raro})
        self.assertRedirects(r, reverse('doble_factor'))
        self.assertIn('Código del doble factor incorrecto al quitarlo', registro.output[0])
        self.assertTrue(doble_factor.activo(self.pepa))
        self.assertEqual(Acceso.objects.filter(usuario='pepa', correcto=False).count(), 1)

    def test_quitarlo_pide_un_codigo(self):
        secreto, _ = activa_para(self.pepa)
        with self.assertLogs('nucleo.acceso', 'WARNING'):
            r = self.client.post(reverse('doble_factor_quitar'), {'codigo': ''})
        self.assertRedirects(r, reverse('doble_factor'))
        self.assertTrue(doble_factor.activo(self.pepa))
        with self.assertLogs('nucleo.acceso', 'INFO') as registro:
            self.client.post(reverse('doble_factor_quitar'), {'codigo': ahora(secreto)})
        self.assertIn("Doble factor quitado: usuario='pepa' (lo quita la propia cuenta)", registro.output[-1])
        self.assertFalse(DobleFactor.objects.exists())

    def test_con_otra_clave_de_cifrado_valen_los_de_recuperacion(self):
        secreto, codigos = activa_para(self.pepa)
        with override_settings(INVENTARIO_CLAVE_CIFRADO='otra-clave-de-cifrado-de-pruebas-0123456789'):
            with self.assertLogs('nucleo.acceso', 'ERROR'):
                self.assertEqual(doble_factor.comprueba(self.pepa, ahora(secreto))[0], None)
            self.assertEqual(doble_factor.comprueba(self.pepa, codigos[3])[0], doble_factor.RECUPERACION)


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_CIFRADO, SECURE_SSL_REDIRECT=False)
class Entrada(TestCase):
    def setUp(self):
        self.pepa = get_user_model().objects.create_user('pepa', '', CLAVE)
        self.secreto, self.codigos = activa_para(self.pepa)

    def entra(self, clave=CLAVE, usuario='pepa', **datos):
        return self.client.post(reverse('login'), {'username': usuario, 'password': clave, **datos})

    def codigo(self, codigo):
        return self.client.post(reverse('segundo_factor'), {'codigo': codigo})

    def dentro(self):
        return '_auth_user_id' in self.client.session

    def test_sin_doble_factor_entra_como_siempre(self):
        DobleFactor.objects.all().delete()
        self.assertRedirects(self.entra(), reverse('inicio'), fetch_redirect_response=False)
        self.assertTrue(self.dentro())

    def test_contrasena_y_codigo(self):
        self.client.get(reverse('login'))
        antes = self.client.session.session_key
        with self.assertLogs('nucleo.acceso', 'INFO') as registro:
            r = self.entra(next='/maquinas/')
        self.assertRedirects(r, reverse('segundo_factor'), fetch_redirect_response=False)
        self.assertIn("Contraseña correcta, falta el código del doble factor: usuario='pepa'", registro.output[0])
        # aún fuera, y con otra clave de sesión
        self.assertFalse(self.dentro())
        self.assertNotEqual(self.client.session.session_key, antes)
        self.assertEqual(self.client.session[PENDIENTE]['usuario'], self.pepa.pk)
        self.assertFalse(Acceso.objects.filter(correcto=True).exists())
        # sin el código, ninguna página
        self.assertRedirects(self.client.get('/maquinas/'), f"{reverse('login')}?next=/maquinas/",
                             fetch_redirect_response=False)
        r = self.client.get(reverse('segundo_factor'))
        self.assertContains(r, 'autocomplete="one-time-code"')
        with self.assertLogs('nucleo.acceso', 'INFO') as registro:
            r = self.codigo(ahora(self.secreto))
        self.assertRedirects(r, '/maquinas/', fetch_redirect_response=False)
        self.assertTrue(self.dentro())
        self.assertEqual(self.client.session['_auth_user_backend'], 'accesos.backend.ConBloqueo')
        self.assertNotIn(PENDIENTE, self.client.session)
        self.assertIn("Entrada: usuario='pepa'", registro.output[-1])
        self.assertTrue(Acceso.objects.filter(usuario='pepa', correcto=True).exists())

    def test_ve_su_ultimo_acceso(self):
        Acceso.objects.create(usuario='pepa', ip='192.0.2.1', correcto=True,
                              fecha=timezone.now() - timezone.timedelta(days=1))
        self.entra()
        self.codigo('999999' if ahora(self.secreto) != '999999' else '888888')
        r = self.codigo(ahora(self.secreto))
        textos = [str(m) for m in get_messages(r.wsgi_request)]
        self.assertTrue(any('Tu último acceso fue el' in t and '1 intento fallido' in t for t in textos), textos)

    def test_un_codigo_malo_no_entra_y_cuenta_para_el_bloqueo(self):
        self.entra()
        malo = '123456' if ahora(self.secreto) != '123456' else '654321'
        for i in range(bloqueo.intentos() - 1):
            with self.assertLogs('nucleo.acceso', 'WARNING') as registro:
                r = self.codigo(malo)
            self.assertContains(r, 'Ese código no vale')
            self.assertFalse(self.dentro())
        self.assertIn("Código del doble factor incorrecto: usuario='pepa'", registro.output[0])
        self.assertIn("Entrada fallida: usuario='pepa'", registro.output[1])
        self.assertEqual(Acceso.objects.filter(usuario='pepa', correcto=False).count(), bloqueo.intentos() - 1)
        # el quinto bloquea: fuera, y ni con la contraseña y el código buenos durante un rato
        with self.assertLogs('nucleo.acceso', 'WARNING'):
            r = self.codigo(malo)
        self.assertRedirects(r, reverse('login'), fetch_redirect_response=False)
        self.assertContains(self.client.get(r.url), 'Demasiados intentos fallidos: espera 15 minutos')
        self.assertTrue(bloqueo.bloqueado('pepa', '127.0.0.1'))
        self.assertNotIn(PENDIENTE, self.client.session)
        with self.assertLogs('nucleo.acceso', 'WARNING'):
            self.assertContains(self.entra(), 'Demasiados intentos fallidos')
        self.assertFalse(self.dentro())

    def test_quien_sabe_la_contrasena_antes_del_alta_no_se_apunta_el_secreto(self):
        # alguien con la contraseña entra antes de que la dueña active el doble factor, abre la página del alta, se
        # apunta el secreto y sale; luego la dueña lo activa. Con lo apuntado no puede entrar: era otro secreto
        DobleFactor.objects.all().delete()
        self.entra()
        self.assertTrue(self.dentro())
        r = self.client.get(reverse('doble_factor'))
        apuntado = re.search(r'<code class="text-break">([A-Z2-7 ]+)</code>', r.content.decode()).group(1)
        apuntado = apuntado.replace(' ', '')
        self.client.post(reverse('logout'))
        duena = Client()
        duena.post(reverse('login'), {'username': 'pepa', 'password': CLAVE})
        r = duena.get(reverse('doble_factor'))
        suyo = re.search(r'<code class="text-break">([A-Z2-7 ]+)</code>', r.content.decode()).group(1).replace(' ', '')
        self.assertNotEqual(suyo, apuntado)
        duena.post(reverse('doble_factor_activar'), {'codigo': ahora(suyo)})
        self.assertTrue(doble_factor.activo(self.pepa))
        self.entra()
        with self.assertLogs('nucleo.acceso', 'WARNING'):
            self.assertContains(self.codigo(ahora(apuntado, 1)), 'Ese código no vale')
        self.assertFalse(self.dentro())

    def test_lo_pendiente_caduca(self):
        self.entra()
        sesion = self.client.session
        sesion[PENDIENTE] = {**sesion[PENDIENTE], 'hora': sesion[PENDIENTE]['hora'] - 5 * 60 - 1}
        sesion.save()
        r = self.codigo(ahora(self.secreto))
        self.assertRedirects(r, reverse('login'), fetch_redirect_response=False)
        self.assertFalse(self.dentro())
        # lo dice la página de entrar
        self.assertContains(self.client.get(r.url), 'Han pasado más de 5 minutos: vuelve a entrar.')
        # sin nada pendiente, la página del código manda a entrar
        self.assertRedirects(self.client.get(reverse('segundo_factor')), reverse('login'),
                             fetch_redirect_response=False)

    def test_una_cuenta_desactivada_mientras_no_entra(self):
        self.entra()
        get_user_model().objects.filter(pk=self.pepa.pk).update(is_active=False)
        self.assertRedirects(self.codigo(ahora(self.secreto)), reverse('login'), fetch_redirect_response=False)
        self.assertFalse(self.dentro())

    def test_con_un_codigo_de_recuperacion(self):
        self.entra()
        with self.assertLogs('nucleo.acceso', 'INFO') as registro:
            r = self.codigo(self.codigos[0])
        self.assertTrue(self.dentro())
        self.assertIn("Código de recuperación usado: usuario='pepa', le quedan 9", '\n'.join(registro.output))
        self.assertIn('Te quedan 9', '\n'.join(str(m) for m in get_messages(r.wsgi_request)))
        # ya no vale
        self.client.logout()
        self.entra()
        with self.assertLogs('nucleo.acceso', 'WARNING'):
            self.assertContains(self.codigo(self.codigos[0]), 'Ese código no vale')

    def test_el_mismo_codigo_no_vale_dos_veces(self):
        codigo = ahora(self.secreto)
        self.entra()
        self.codigo(codigo)
        self.assertTrue(self.dentro())
        self.client.logout()
        self.entra()
        with self.assertLogs('nucleo.acceso', 'WARNING'):
            self.assertContains(self.codigo(codigo), 'Ese código no vale')
        self.codigo(ahora(self.secreto, mas=1))
        self.assertTrue(self.dentro())

    def test_con_otra_cuenta_dentro_sale(self):
        juan = get_user_model().objects.create_user('juan', '', CLAVE)
        self.client.force_login(juan)
        self.entra()
        self.assertFalse(self.dentro())
        self.codigo(ahora(self.secreto))
        self.assertEqual(self.client.session['_auth_user_id'], str(self.pepa.pk))

    def test_a_otra_web_no(self):
        """El «next» lo comprueba la página de entrar; aquí, otra vez."""
        self.entra(next='https://example.org/')
        self.assertRedirects(self.codigo(ahora(self.secreto)), reverse('inicio'), fetch_redirect_response=False)

    def test_el_admin_no_deja_entrar_solo_con_la_contrasena(self):
        get_user_model().objects.filter(pk=self.pepa.pk).update(is_staff=True, is_superuser=True)
        r = self.client.post('/admin/login/?next=/admin/', {'username': 'pepa', 'password': CLAVE,
                                                            'next': '/admin/'})
        self.assertRedirects(r, f"{reverse('login')}?next=%2Fadmin%2F", fetch_redirect_response=False)
        self.assertFalse(self.dentro())
        # sin haber entrado, el admin manda a su /admin/login/, que manda a la página de entrar del inventario
        r = self.client.get('/admin/', follow=True)
        self.assertEqual(r.redirect_chain[-1][0], f"{reverse('login')}?next=%2Fadmin%2F")
        self.assertTemplateUsed(r, 'registration/login.html')
        # y desde ella, con el código, al admin
        self.entra(next='/admin/')
        self.assertRedirects(self.codigo(ahora(self.secreto)), '/admin/', fetch_redirect_response=False)
        self.assertTrue(self.dentro())


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_CIFRADO, SECURE_SSL_REDIRECT=False)
class Obligatorio(TestCase):
    def setUp(self):
        self.jefa = get_user_model().objects.create_superuser('jefa', '', CLAVE)
        self.pepa = get_user_model().objects.create_user('pepa', '', CLAVE)

    def obliga(self, quien):
        Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(doble_factor=quien)

    def solo_puede_activarlo(self, usuario):
        self.client.force_login(usuario)
        for url in (reverse('inicio'), '/maquinas/', '/admin/', reverse('password_change')):
            with self.subTest(url):
                self.assertRedirects(self.client.get(url), reverse('doble_factor'), fetch_redirect_response=False)
        r = self.client.get(reverse('doble_factor'))
        self.assertContains(r, 'El doble factor es obligatorio para tu cuenta: actívalo para seguir.')
        with self.assertLogs('django.request', 'WARNING'):
            self.assertEqual(self.client.get(reverse('nucleo:logo')).status_code, 404)  # sin logo, pero sin desvío
        secreto = cifrado.descifra(DobleFactor.objects.get(usuario=usuario).secreto)
        self.client.post(reverse('doble_factor_activar'), {'codigo': ahora(secreto)})
        self.assertEqual(self.client.get(reverse('inicio')).status_code, 200)
        # quitarlo (para cambiar de móvil) vuelve a dejarlo solo con la página de activarlo
        self.client.post(reverse('doble_factor_quitar'), {'codigo': ahora(secreto, mas=1)})
        self.assertFalse(doble_factor.activo(usuario))
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('doble_factor'), fetch_redirect_response=False)
        self.client.post(reverse('logout'))

    def test_nadie(self):
        for usuario in (self.jefa, self.pepa):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse('inicio')).status_code, 200)

    def test_superusuarios(self):
        self.obliga('superusuarios')
        self.client.force_login(self.pepa)
        self.assertEqual(self.client.get(reverse('inicio')).status_code, 200)
        self.solo_puede_activarlo(self.jefa)

    def test_todos(self):
        self.obliga('todos')
        self.solo_puede_activarlo(self.pepa)
        # salir, siempre
        self.client.force_login(self.jefa)
        self.assertEqual(self.client.post(reverse('logout')).status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_ajustes_sin_la_clave_no_lo_hace_obligatorio(self):
        from nucleo.ajustes import AjustesFormulario, configuracion
        datos = {**configuracion(Ajustes.actuales()), 'quitar_logo': False, 'doble_factor': 'todos'}
        with override_settings(INVENTARIO_CLAVE_CIFRADO=''):
            formulario = AjustesFormulario(datos, instance=Ajustes.actuales())
            self.assertFalse(formulario.is_valid())
            self.assertIn('No se puede hacer obligatorio. Falta la clave de cifrado del servidor',
                          formulario.errors['doble_factor'][0])
            # «nadie», sí
            self.assertTrue(AjustesFormulario({**datos, 'doble_factor': 'nadie'}, instance=Ajustes.actuales())
                            .is_valid())
        formulario = AjustesFormulario(datos, instance=Ajustes.actuales())
        self.assertTrue(formulario.is_valid(), formulario.errors)
        formulario.save()
        self.assertEqual(Ajustes.actuales().doble_factor, 'todos')
        # sin el campo (una configuración de antes), se queda como estaba
        sin = {k: v for k, v in datos.items() if k != 'doble_factor'}
        formulario = AjustesFormulario(sin, instance=Ajustes.actuales())
        self.assertTrue(formulario.is_valid(), formulario.errors)
        self.assertEqual(formulario.save().doble_factor, 'todos')

    def test_en_la_pagina_de_ajustes(self):
        self.client.force_login(self.jefa)
        activa_para(self.jefa)
        r = self.client.get(reverse('nucleo:ajustes'))
        self.assertContains(r, 'Doble factor obligatorio')
        self.assertContains(r, 'Nadie: cada uno decide')


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_CIFRADO, SECURE_SSL_REDIRECT=False)
class Quitarlo(TestCase):
    def setUp(self):
        self.jefa = get_user_model().objects.create_superuser('jefa', '', CLAVE)
        self.pepa = get_user_model().objects.create_user('pepa', '', CLAVE)
        activa_para(self.pepa)

    def test_desde_el_admin_un_superusuario(self):
        doble = DobleFactor.objects.get(usuario=self.pepa)
        url = reverse('admin:accesos_doblefactor_delete', args=[doble.pk])
        # alguien de la administración que no es superusuario, no lo ve
        apoyo = get_user_model().objects.create_user('apoyo', '', CLAVE, is_staff=True)
        self.client.force_login(apoyo)
        with self.assertLogs('django.request', 'WARNING'):
            self.assertEqual(self.client.get(reverse('admin:accesos_doblefactor_changelist')).status_code, 403)
        self.client.force_login(self.jefa)
        r = self.client.get(reverse('admin:accesos_doblefactor_changelist'))
        self.assertContains(r, 'pepa')
        self.assertNotContains(r, doble.secreto)
        with self.assertLogs('nucleo.acceso', 'WARNING') as registro:
            self.client.post(url, {'post': 'yes'})
        self.assertIn("Doble factor quitado: usuario='pepa', por el superusuario 'jefa' (admin)", registro.output[0])
        self.assertFalse(doble_factor.activo(self.pepa))

    def test_con_manage_py(self):
        salida = io.StringIO()
        with self.assertLogs('nucleo.acceso', 'WARNING') as registro:
            call_command('quita_doble_factor', 'PEPA', stdout=salida)
        self.assertIn('Doble factor quitado de «pepa»', salida.getvalue())
        self.assertIn('por manage.py quita_doble_factor', registro.output[0])
        self.assertFalse(DobleFactor.objects.exists())
        call_command('quita_doble_factor', 'pepa', stdout=salida)
        self.assertIn('«pepa» no tenía el doble factor activado', salida.getvalue())
        with self.assertRaisesMessage(CommandError, 'No hay ninguna cuenta «nadie»'):
            call_command('quita_doble_factor', 'nadie')

    def test_al_borrar_la_cuenta_se_borra_en_la_base(self):
        """ON DELETE CASCADE en la base: también si lo borra una versión que no conoce la tabla."""
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM auth_user_groups WHERE user_id = %s', [self.pepa.pk])
            cursor.execute('DELETE FROM auth_user WHERE id = %s', [self.pepa.pk])
        self.assertFalse(DobleFactor.objects.exists())


class Qr(SimpleTestCase):
    def test_el_dibujo_es_el_codigo_qr(self):
        """El trazo de la página pinta justo los módulos negros del código QR de segno (con su borde)."""
        import segno

        from .vistas import qr
        uri = totp.uri(totp.nuevo_secreto(), 'ana.gil')
        lado, trazo = qr(uri)
        pintados = set()
        for x, y, largo in re.findall(r'M(\d+) (\d+)h(\d+)v1h-\3z', trazo):
            pintados |= {(int(x) + i, int(y)) for i in range(int(largo))}
        esperados = {(x, y) for y, fila in enumerate(segno.make(uri, error='m').matrix_iter(scale=1, border=4))
                     for x, oscuro in enumerate(fila) if oscuro}
        self.assertEqual(pintados, esperados)
        self.assertEqual(lado, max(x for x, _ in esperados) + 1 + 4)
        self.assertRegex(trazo, r'^[Mhvz0-9 -]+$')


class Lineas(SimpleTestCase):
    def test_como_mucho_120_caracteres(self):
        ficheros = ['accesos/doble_factor.py', 'accesos/vistas.py', 'accesos/totp.py', 'accesos/admin.py',
                    'accesos/models.py', 'accesos/tests_doble_factor.py',
                    'accesos/management/commands/quita_doble_factor.py']
        for fichero in ficheros:
            for n, linea in enumerate((RAIZ / fichero).read_text(encoding='utf-8').splitlines(), 1):
                self.assertLessEqual(len(linea), 120, f'{fichero}:{n}')


class Documentacion(SimpleTestCase):
    def test_las_librerias_de_python_en_la_documentacion_tecnica(self):
        # cuántas son y una fila por cada una: al añadir segno se quedó atrás
        texto = (RAIZ / 'docs/tecnica/08-desarrollo.md').read_text(encoding='utf-8')
        directas = [linea.split('>')[0].split('=')[0].split('[')[0].strip()
                    for linea in (RAIZ / 'requirements.in').read_text(encoding='utf-8').splitlines()
                    if linea.strip() and not linea.startswith('#')]
        todas = re.findall(r'^\S+==', (RAIZ / 'requirements.txt').read_text(encoding='utf-8'), re.M)
        self.assertIn(f'son {len(directas)} directas ({len(todas)} contando las que traen ellas)', texto)
        tabla = texto.split('| Librería | Para qué |')[1].split('\n\n')[0].lower()
        for libreria in directas:
            self.assertIn(libreria.lower(), tabla)

    def test_las_copias_avisan_de_la_clave_del_doble_factor(self):
        texto = (RAIZ / 'docs/guia/copias.md').read_text(encoding='utf-8')
        self.assertIn('(doble-factor.md#la-clave-de-cifrado-del-servidor)', texto)
        self.assertIn('quita_doble_factor', texto)


class Proxy(SimpleTestCase):
    def test_nginx_limita_la_pagina_del_codigo(self):
        conf = (RAIZ / 'docker/proxy/nginx.conf').read_text(encoding='utf-8')
        regla = re.search(r'location ~ (\S+) \{\s*limit_req zone=entrar', conf).group(1)
        for url in (reverse('login'), reverse('segundo_factor'), reverse('doble_factor_activar'),
                    reverse('doble_factor_quitar'), '/admin/login/', reverse('password_change'),
                    '/admin/password_change/'):
            with self.subTest(url):
                self.assertRegex(url, regla)
        self.assertNotRegex('/maquinas/', regla)


try:
    from nucleo.pruebas_ldap import CLAVES, ENTRADA, hay_slapd
    from nucleo.tests_ldap import EnElDirectorio
    from nucleo.tests_ldap import tearDownModule as para_el_directorio
except ImportError:            # sin python-ldap
    hay_slapd = lambda: False   # noqa: E731
    EnElDirectorio = object


def tearDownModule():
    if hay_slapd():
        para_el_directorio()


@unittest.skipUnless(hay_slapd(), 'faltan slapd y ldap-utils (docs/contribuir.md)')
@override_settings(SECURE_SSL_REDIRECT=False)
class ConElDominio(EnElDirectorio, TestCase):
    """Una cuenta del dominio: su contraseña es la del dominio y el código, el del inventario."""

    def test_cuenta_del_dominio_con_doble_factor(self):
        ana = self.entra_bien('ana.gil')
        self.client.logout()
        # la clave de cifrado del servidor, la de las pruebas del dominio (con_ldap)
        secreto, _ = activa_para(ana)
        r = self.entra('ana.gil', CLAVES['ana.gil'])
        self.assertRedirects(r, reverse('segundo_factor'), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.session[PENDIENTE]['backend'], ENTRADA)
        with self.assertLogs('nucleo.acceso', 'WARNING'):
            self.assertContains(self.client.post(reverse('segundo_factor'), {'codigo': 'mal'}), 'Ese código no vale')
        self.client.post(reverse('segundo_factor'), {'codigo': ahora(secreto)})
        self.assertEqual(self.client.session['_auth_user_id'], str(ana.pk))
        self.assertEqual(self.client.session['_auth_user_backend'], ENTRADA)
        # con la contraseña mala del dominio, ni la página del código
        self.no_entra('ana.gil', 'mala')
        self.assertNotIn(PENDIENTE, self.client.session)
