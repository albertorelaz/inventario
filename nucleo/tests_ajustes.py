"""
Ajustes del escáner (horas sin responder para Apagada, MACs por puerto sin avisar y días que se guardan los
avistamientos) y lo que ya estaba: el logo en PNG, JPEG o WebP y los casi 200 puertos por defecto.
"""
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
