"""
Pruebas de los certificados: los nombres se guardan limpios (CN y SAN en minúsculas), las fechas, el alta por la
web con dónde está instalado y quién lo usa, la búsqueda por otros nombres y la ficha.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .models import Certificado


class Certificados(PruebaWeb):
    def test_limpia_los_nombres(self):
        hoy = timezone.localdate()
        c = Certificado(nombre_comun='  Web.Example.ORG ', otros_nombres=[' A.example.org', '', 'B.EXAMPLE.org '], caducidad=hoy)
        c.clean()
        self.assertEqual((c.nombre_comun, c.otros_nombres), ('web.example.org', ['a.example.org', 'b.example.org']))
        with self.assertRaisesMessage(ValidationError, 'Caduca antes de empezar.'):
            Certificado(nombre_comun='x', inicio=hoy, caducidad=hoy - timedelta(days=1)).clean()

    def test_alta_por_la_web(self):
        d = self.d
        r = self.client.post(url_de(Certificado, 'nuevo'), {
            'nombre_comun': 'Nuevo.Example.org', 'otros_nombres': 'www.nuevo.example.org, API.nuevo.example.org',
            'tipo': 'servidor', 'caducidad': '2027-01-31', 'renovacion': 'automatica',
            'maquinas': [d.vm.pk], 'aplicaciones': [d.wiki.pk]})
        c = Certificado.objects.get(nombre_comun='nuevo.example.org')
        self.assertRedirects(r, c.get_absolute_url())
        self.assertEqual(c.otros_nombres, ['www.nuevo.example.org', 'api.nuevo.example.org'])
        self.assertEqual((list(c.maquinas.all()), list(c.aplicaciones.all())), ([d.vm], [d.wiki]))

    def test_buscar_y_filtrar(self):
        d = self.d

        def filtra(consulta):
            return set(self.abre(reverse('certificados:certificado_lista') + consulta).context['filter'].qs)
        self.assertEqual(filtra('?q=antigua'), {d.certificado})              # por otro nombre (SAN)
        self.assertEqual(filtra('?q=pruebas'), {d.certificado, d.certificado_pronto})    # por el emisor
        self.assertEqual(filtra('?situacion=pronto'), {d.certificado_pronto})
        self.assertEqual(filtra(f'?maquinas={d.vm.pk}'), {d.certificado})

    def test_ficha(self):
        r = self.abre(self.d.certificado.get_absolute_url())
        self.assertContains(r, 'srv-web')         # instalado en
        self.assertContains(r, 'WIKI')            # lo usa
        self.assertEqual(self.d.certificado_pronto.get_estado_display(), 'Caduca pronto')
        self.assertEqual(self.d.certificado.get_estado_display(), 'En vigor')
