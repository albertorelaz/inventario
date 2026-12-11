"""
Ajustes del escáner (horas sin responder para Apagada, MACs por puerto sin avisar y días que se guardan los
avistamientos), los del software instalado que apunta la lectura SNMP (días sin ver un programa para quitarlo y
programas que no se apuntan) y lo que ya estaba: el logo en PNG, JPEG o WebP y los casi 200 puertos por defecto.
"""
import json

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from .ajustes import AjustesFormulario, tipo_de_imagen
from .models import URL_PROYECTO, Ajustes
from .pruebas import PruebaWeb

JPEG = b'\xff\xd8\xff\xe0' + bytes(40)
WEBP = b'RIFF' + bytes(4) + b'WEBPVP8 ' + bytes(40)


class DelEscaner(PruebaWeb):
    def guarda(self, **datos):
        base = {'nombre': '', 'subtitulo': 'Red e inventario', 'pie': '', 'enlace_codigo': 'on',
                'url_codigo': URL_PROYECTO, 'frecuencia_puertos': '3', 'puertos_escaner': ''}
        return self.client.post(reverse('nucleo:ajustes'), {**base, **datos})

    def test_valores_por_defecto(self):
        ajustes = Ajustes.actuales()
        self.assertEqual((ajustes.horas_apagada, ajustes.macs_por_puerto, ajustes.dias_avistamientos), (24, 5, 365))

    def test_en_su_bloque_de_la_pagina(self):
        r = self.abre(reverse('nucleo:ajustes'))
        bloques = {b['titulo']: [c.name for c in b['campos']] for b in r.context['form'].bloques()}
        # con los minutos del escáner y los del SNMP (tests_ajustes_formato.py)
        self.assertEqual(bloques['Escáner'], ['minutos_escaner', 'horas_apagada', 'macs_por_puerto',
                                              'dias_avistamientos', 'minutos_snmp'])
        self.assertContains(r, 'Vacío: 24.')

    def test_se_cambian_y_quedan_en_el_historial(self):
        r = self.guarda(horas_apagada='48', macs_por_puerto='8', dias_avistamientos='730')
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        ajustes = Ajustes.actuales()
        self.assertEqual((ajustes.horas_apagada, ajustes.macs_por_puerto, ajustes.dias_avistamientos), (48, 8, 730))
        ultima = Ajustes.pgh_event_model.objects.order_by('-pgh_id').first()
        self.assertEqual((ultima.horas_apagada, ultima.macs_por_puerto, ultima.dias_avistamientos), (48, 8, 730))

    def test_vacios_vuelven_a_su_valor_por_defecto(self):
        self.guarda(horas_apagada='48', macs_por_puerto='8', dias_avistamientos='730')
        r = self.guarda(horas_apagada='', macs_por_puerto='', dias_avistamientos='')
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        ajustes = Ajustes.actuales()
        self.assertEqual((ajustes.horas_apagada, ajustes.macs_por_puerto, ajustes.dias_avistamientos), (24, 5, 365))

    def test_positivos(self):
        for campo in AjustesFormulario.CON_DEFECTO:
            for valor in ('0', '-3', 'muchas'):
                with self.subTest(campo=campo, valor=valor):
                    r = self.guarda(**{campo: valor})
                    self.assertEqual(r.status_code, 200)
                    self.assertIn(campo, r.context['form'].errors)
        self.assertEqual(Ajustes.actuales().horas_apagada, 24)


class DelSoftwareInstalado(PruebaWeb):
    """Los días sin ver un programa para quitarlo y los programas que no se apuntan (escaner/snmp/software.py)."""
    BASE = {'nombre': '', 'subtitulo': 'Red e inventario', 'pie': '', 'enlace_codigo': 'on', 'url_codigo': URL_PROYECTO,
            'frecuencia_puertos': '3', 'puertos_escaner': ''}

    def guarda(self, **datos):
        return self.client.post(reverse('nucleo:ajustes'), {**self.BASE, **datos})

    def carga(self, datos):
        fichero = SimpleUploadedFile('configuracion.json', json.dumps(datos).encode(), 'application/json')
        return self.client.post(reverse('nucleo:cargar_configuracion'), {'configuracion': fichero}, follow=True)

    @staticmethod
    def guardados():
        ajustes = Ajustes.actuales()
        return ajustes.dias_software_sin_ver, ajustes.software_que_no_se_apunta

    def test_en_su_bloque_con_sus_valores_por_defecto(self):
        self.assertEqual(self.guardados(), (7, ''))
        r = self.abre(reverse('nucleo:ajustes'))
        bloques = {b['titulo']: [c.name for c in b['campos']] for b in r.context['form'].bloques()}
        self.assertEqual(bloques['Software instalado'], ['dias_software_sin_ver', 'software_que_no_se_apunta'])
        self.assertContains(r, 'ni lo que tiene comentarios, campos personalizados o notas. Vacío: 7.')
        self.assertContains(r, 'Como mucho, 200 líneas de 100 caracteres.')
        caja = r.context['form'].fields['software_que_no_se_apunta'].widget.attrs
        self.assertEqual((caja['rows'], caja['spellcheck'], caja['autocapitalize']), (6, 'false', 'off'))

    def test_vacio_son_7_dias(self):
        self.assertRedirects(self.guarda(dias_software_sin_ver='30'), reverse('nucleo:ajustes'))
        self.assertEqual(self.guardados(), (30, ''))
        self.assertRedirects(self.guarda(dias_software_sin_ver=''), reverse('nucleo:ajustes'))
        self.assertEqual(self.guardados(), (7, ''))

    def test_de_1_a_3650_dias(self):
        for valor in ('0', '3651'):
            with self.subTest(valor=valor):
                r = self.guarda(dias_software_sin_ver=valor)
                self.assertEqual(r.status_code, 200)
                self.assertIn('dias_software_sin_ver', r.context['form'].errors)
        self.assertEqual(self.guardados(), (7, ''))
        for valor in (1, 3650):
            self.assertRedirects(self.guarda(dias_software_sin_ver=str(valor)), reverse('nucleo:ajustes'))
            self.assertEqual(self.guardados(), (valor, ''))

    def test_las_lineas_se_guardan_limpias(self):
        texto = '  lib*  \r\n\r\nfonts-**\r\nLIB*\r\n *-doc\t \r\nfonts  de\x1bejemplo\n'
        r = self.guarda(software_que_no_se_apunta=texto)
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        self.assertEqual(self.guardados(), (7, 'lib*\nfonts-*\n*-doc\nfonts de ejemplo'))
        self.assertRedirects(self.guarda(software_que_no_se_apunta=' \r\n '), reverse('nucleo:ajustes'))
        self.assertEqual(self.guardados(), (7, ''))

    def test_lo_que_no_vale(self):
        for texto, error in (('lib*\n' + 'x' * 101, 'La línea 2 pasa de 100 caracteres.'),
                             ('lib*\n**', 'La línea 2 es solo «*»: no se apuntaría ningún programa.'),
                             ('\n'.join(f'paquete-{n}' for n in range(201)), 'Como mucho 200 líneas (hay 201).')):
            with self.subTest(error=error):
                r = self.guarda(software_que_no_se_apunta=texto)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.context['form'].errors['software_que_no_se_apunta'], [error])
        self.assertEqual(self.guardados(), (7, ''))
        # 200 distintas sí (las repetidas no cuentan)
        texto = '\n'.join(f'paquete-{n % 200}' for n in range(400))
        self.assertRedirects(self.guarda(software_que_no_se_apunta=texto), reverse('nucleo:ajustes'))
        self.assertEqual(len(self.guardados()[1].splitlines()), 200)

    def test_sin_permiso_para_cambiar_los_ajustes(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        self.assertEqual(self.client.get(reverse('nucleo:ajustes')).status_code, 403)
        r = self.guarda(dias_software_sin_ver='30', software_que_no_se_apunta='lib*')
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.guardados(), (7, ''))

    def test_queda_en_el_historial(self):
        self.guarda(dias_software_sin_ver='30', software_que_no_se_apunta='lib*\n*-doc')
        ultima = Ajustes.pgh_event_model.objects.order_by('-pgh_id').first()
        self.assertEqual((ultima.dias_software_sin_ver, ultima.software_que_no_se_apunta), (30, 'lib*\n*-doc'))

    def test_en_la_configuracion(self):
        self.guarda(dias_software_sin_ver='30', software_que_no_se_apunta='lib*')
        descargada = json.loads(self.abre(reverse('nucleo:descargar_configuracion')).content)
        self.assertEqual((descargada['dias_software_sin_ver'], descargada['software_que_no_se_apunta']), (30, 'lib*'))
        # al cargarla pasa por el formulario: se guarda limpia, y lo que no vale no se carga
        r = self.carga({**descargada, 'dias_software_sin_ver': 3, 'software_que_no_se_apunta': ' fonts-** \nFONTS-*'})
        self.assertContains(r, 'Configuración cargada.')
        self.assertEqual(self.guardados(), (3, 'fonts-*'))
        for datos, error in (({'software_que_no_se_apunta': '*'}, 'La línea 1 es solo «*»'),
                             ({'dias_software_sin_ver': 0}, 'dias_software_sin_ver: '),
                             ({'dias_software_sin_ver': '3'}, 'dias_software_sin_ver: no es del tipo')):
            with self.subTest(**datos):
                r = self.carga(datos)
                self.assertContains(r, 'No se ha cargado la configuración: ')
                self.assertContains(r, error)
                self.assertEqual(self.guardados(), (3, 'fonts-*'))


class LoQueYaEstaba(PruebaWeb):
    def test_el_logo_en_png_jpeg_o_webp(self):
        self.assertEqual(tipo_de_imagen(JPEG), 'image/jpeg')
        self.assertEqual(tipo_de_imagen(WEBP), 'image/webp')
        self.assertIsNone(tipo_de_imagen(b'<svg></svg>'))
        r = self.client.post(reverse('nucleo:ajustes'), {
            'subtitulo': 'Red e inventario', 'enlace_codigo': 'on', 'url_codigo': URL_PROYECTO, 'frecuencia_puertos': '3',
            'logo_fichero': SimpleUploadedFile('logo.webp', WEBP, 'image/webp')})
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        self.assertEqual(self.client.get(reverse('nucleo:logo'))['Content-Type'], 'image/webp')

    def test_los_puertos_por_defecto_los_dice_el_modelo(self):
        # la ayuda la daba el formulario porque la del modelo se había quedado en «unos 150»
        self.assertIn('casi 200', str(Ajustes._meta.get_field('puertos_escaner').help_text))
        self.assertNotIn('puertos_escaner', AjustesFormulario.Meta.__dict__.get('help_texts', {}))
