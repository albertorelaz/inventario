"""
Pruebas de la tarjeta «Relacionado» de las fichas y de los filtros a los que lleva: enlaza a
<lista>?<campo>=<id> y, sin un filtro con ese nombre, la lista no filtraría y enseñaría todas las filas.
- cada enlace que va a una lista de red o del escáner, o que sale de una de sus fichas, tiene su filtro;
- la ficha de una etiqueta lleva a sus IPs y a sus segmentos (y solo a esos);
- la ficha de una IP lleva a sus accesos.
"""
import pghistory
from django.apps import apps
from django.urls import resolve

from maquinas.models import Acceso
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .models import DireccionIP, Segmento

APPS = ('red', 'escaner')
PENDIENTES = set()          # los que aún no tienen su filtro


def filtro_de_la_lista(modelo):
    url = url_de(modelo, 'lista')
    return resolve(url).func.view_initkwargs.get('filterset_class') if url else None


class Relacionado(PruebaWeb):
    def enlace(self, obj, modelo):
        """El enlace de la tarjeta «Relacionado» de la ficha de obj a la lista de ese modelo."""
        r = self.abre(obj.get_absolute_url())
        url = url_de(modelo, 'lista')
        enlaces = [x for x in r.context['relacionados'] if x['url'] and x['url'].startswith(url + '?')]
        self.assertEqual(len(enlaces), 1, r.context['relacionados'])
        return enlaces[0]

    def filas(self, url):
        return list(self.abre(url).context['table'].data)

    def test_cada_enlace_tiene_su_filtro(self):
        vistos = set()
        for modelo in apps.get_models():
            if issubclass(modelo, pghistory.models.Event):
                continue
            for rel in modelo._meta.related_objects:
                destino = rel.related_model
                if (not (rel.one_to_many or rel.many_to_many) or issubclass(destino, pghistory.models.Event)
                        or APPS.count(modelo._meta.app_label) + APPS.count(destino._meta.app_label) == 0):
                    continue
                filtro = filtro_de_la_lista(destino)
                if filtro is None or (destino._meta.label, rel.field.name) in PENDIENTES:
                    continue
                vistos.add((destino._meta.label, rel.field.name))
                with self.subTest(de=modelo._meta.label, a=destino._meta.label, campo=rel.field.name):
                    self.assertIn(rel.field.name, filtro.base_filters)
        # los que faltaban
        self.assertLessEqual({('red.Segmento', 'etiquetas'), ('red.DireccionIP', 'etiquetas'),
                              ('maquinas.Acceso', 'ip'), ('red.PuertoAbierto', 'aplicacion')}, vistos)

    def test_las_ips_y_los_segmentos_de_una_etiqueta(self):
        self.d.ip_vm.etiquetas.add(self.d.etiqueta)
        self.d.segmento_sin.etiquetas.add(self.d.etiqueta)
        for modelo, suyo in ((DireccionIP, self.d.ip_vm), (Segmento, self.d.segmento_sin)):
            with self.subTest(modelo=modelo.__name__):
                enlace = self.enlace(self.d.etiqueta, modelo)
                self.assertEqual(enlace['n'], 1)
                self.assertEqual(self.filas(enlace['url']), [suyo])
                self.assertGreater(len(self.filas(url_de(modelo, 'lista'))), 1)       # sin el filtro, todas

    def test_el_filtro_de_etiquetas_en_la_lista(self):
        self.d.ip_pc.etiquetas.add(self.d.etiqueta)
        r = self.abre(url_de(DireccionIP, 'lista'))
        self.assertIn('etiquetas', r.context['filter'].form.fields)
        self.assertEqual(list(r.context['filter'].form.fields['etiquetas'].queryset), [self.d.etiqueta])

    def test_los_accesos_de_una_ip(self):
        suyo = Acceso.objects.create(maquina=self.d.vm, tipo='ssh', direccion='ssh://10.20.0.145', ip=self.d.ip_vm)
        Acceso.objects.create(maquina=self.d.vm, tipo='web', direccion='https://srv-web.example.org')
        enlace = self.enlace(self.d.ip_vm, Acceso)
        self.assertEqual(enlace['n'], 1)
        self.assertEqual(self.filas(enlace['url']), [suyo])
        # y su chip dice qué IP es
        self.assertIn('IP: 10.20.0.145', self.abre(enlace['url']).content.decode())
