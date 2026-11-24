from django.db.models import Prefetch
from django.utils.html import format_html, format_html_join

from nucleo.vistas import Ficha


class CertificadoFicha(Ficha):
    def precarga(self):
        from maquinas.models import Maquina

        from .models import Certificado
        # tarjeta "Instalado en": la IP principal y la categoría de cada máquina; «Lo renueva», los que lo sustituyen
        return (Prefetch('maquinas', Maquina.objects.select_related('ip_principal', 'categoria')), 'aplicaciones',
                'etiquetas', Prefetch('sustituido_por', Certificado.objects.order_by('-caducidad', 'pk')))

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        campos = ctx.get('campos')
        if campos is not None:
            # «Lo renueva», detrás de «Sustituye a»: los certificados que lo sustituyen
            nuevos = list(self.object.sustituido_por.all())
            valor = format_html_join(', ', '<a href="{}">{}</a> (caduca el {})', (
                (c.get_absolute_url(), c, f'{c.caducidad:%d/%m/%Y}') for c in nuevos)) if nuevos else None
            sitio = next((i for i, c in enumerate(campos) if c.get('campo') == 'sustituye_a'), None)
            anterior = self.object.sustituye_a
            if sitio is not None and anterior is not None:
                # «Sustituye a», con su caducidad (las renovaciones de un certificado se llaman igual)
                campos[sitio]['valor'] = format_html('<a href="{}">{}</a> (caduca el {})', anterior.get_absolute_url(),
                                                     anterior, f'{anterior.caducidad:%d/%m/%Y}')
            campos.insert(len(campos) if sitio is None else sitio + 1,
                          {'campo': 'sustituido_por', 'etiqueta': 'Lo renueva', 'valor': valor, 'vacio': valor is None})
            ctx['vacios'] = sum(1 for c in campos if c['vacio'])
        return ctx
