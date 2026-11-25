from django.contrib import messages
from django.utils.html import format_html

from escaner.parametros import Plazos
from nucleo.vistas import Editar, Ficha, Nuevo, PestanaLista

from . import filtros, general, ocupacion, tablas
from .models import DireccionIP, PuertoAbierto, actividades


def explicacion(estado, plazos=None):
    """Por qué una IP está en su estado y quién lo cambia (lo que se acordó para el escáner), con los días de
    Ajustes."""
    dias = (plazos or Plazos()).texto_candidata
    return {
        'asignada': f'En uso por un equipo conocido. Si pasa {dias} sin responder mientras el escáner ve la red, '
                    'pasa a «Candidata a liberar».',
        'revisar': 'Hay algo que mirar: responde una MAC que no es la esperada o apareció sin estar registrada. '
                   'Este estado solo lo quita una persona, salvo en una IP sin máquina que responde con la MAC de una '
                   'sola: el escáner la enlaza a esa máquina y la pasa a «Asignada».',
        'candidata': f'Lleva {dias} o más sin responder. Liberarla (borrarla) lo decide siempre una persona; '
                     'si vuelve a responder con su MAC, pasa sola a «Asignada».',
        'reservada': 'Ocupada aunque no responda (equipo apagado, persona de baja...). El escáner nunca la envejece.',
        'dhcp': 'La reparte el servidor DHCP.',
        'conflicto': 'Dos equipos la usan a la vez o se la disputan. La pone y la quita el escáner.',
    }.get(estado, '')


class SegmentoFicha(Ficha):
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        s = self.object
        g = general.segmento(s)
        router = s.router()
        ctx.update({
            'resumen': g['resumen'],
            'g': g,
            'padre': s.padre(),
            'subsegmentos': list(s.subsegmentos()[:50]),
            'rangos': list(s.rangos()),
            'router': router,
        })
        # en «Datos», el router (se calcula) junto a la puerta de enlace
        if 'campos' in ctx:
            valor = format_html('<a href="{}">{}</a>', router.get_absolute_url(), router) if router else None
            fila = {'campo': 'router', 'etiqueta': 'Router', 'valor': valor, 'vacio': valor is None}
            sitio = next((n + 1 for n, c in enumerate(ctx['campos']) if c.get('campo') == 'puerta_enlace'),
                         len(ctx['campos']))
            ctx['campos'].insert(sitio, fila)
            ctx['vacios'] = sum(1 for c in ctx['campos'] if c['vacio'])
        return ctx


class ConAvisos:
    """Alta y edición que, al guardar, enseñan los avisos del formulario (form.avisos(): lo que se guarda pero
    conviene saber)."""

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        for texto in form.avisos():
            messages.warning(self.request, texto)
        return respuesta


class SegmentoNuevo(ConAvisos, Nuevo):
    pass


class SegmentoEditar(ConAvisos, Editar):
    pass


class SegmentoOcupacion(Ficha):
    pestana = 'ocupacion'
    template_name = 'red/segmento_ocupacion.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['mapa'] = ocupacion.construye(self.object)
        return ctx


class SegmentoIPs(PestanaLista):
    """La pestaña «Direcciones IP» del segmento: la lista de IPs (la de /red/ips/?segmento=<id>) dentro de su ficha."""
    pestana = 'ips'
    lista = (DireccionIP, tablas.DireccionIPTabla, filtros.DireccionIPFiltro)
    filtro = 'segmento'


class DireccionIPPuertos(PestanaLista):
    """La pestaña «Puertos abiertos» de la IP: la lista de puertos (la de /red/puertos/?ip=<id>) dentro de su ficha."""
    pestana = 'puertos'
    lista = (PuertoAbierto, tablas.PuertoAbiertoTabla, filtros.PuertoAbiertoFiltro)
    filtro = 'ip'


class DireccionIPFicha(Ficha):
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ip = self.object
        plazos = Plazos()
        ctx.update({
            'g': general.ip(ip),
            'actividad': actividades(plazos)[ip.actividad],
            'explicacion': explicacion(ip.estado, plazos),
        })
        return ctx
