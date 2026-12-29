from django.utils.html import format_html

from escaner.parametros import Plazos
from nucleo.vistas import ConAvisos, Editar, Ficha, Lista, Nuevo, PestanaLista

from . import filtros, general, ocupacion, tablas
from .models import DireccionIP, EstadoPuerto, PuertoAbierto, actividades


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


class ServiciosExpuestos(Lista):
    """«Servicios expuestos» (Descubrimiento): los puertos abiertos (no cerrados) con algo peligroso de tener abierto a
    la red, según la identificación de servicios (su riesgo: escaner/identificacion.py). Es la lista de los puertos
    abiertos, con el riesgo delante y lo que contesta cada uno; sus filtros son los de esa lista (el riesgo, el
    segmento, el estado...) y «Exportar» lleva la de los puertos abiertos con «Expuesto»."""
    model = PuertoAbierto
    table_class = tablas.ServicioExpuestoTabla
    filterset_class = filtros.ServicioExpuestoFiltro
    titulo = 'Servicios expuestos'

    def get_queryset(self):
        return super().get_queryset().exclude(riesgo='').exclude(estado=EstadoPuerto.CERRADO)

    def clave_menu(self):
        return 'red.serviciosexpuestos'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = self.titulo
        if ctx.get('url_exportar'):
            # lo mismo que se ve: los expuestos que no están cerrados (si no se ha elegido estado)
            fijos = 'expuesto=true&' + ('' if self.request.GET.get('estado') else 'estado=nuevo&estado=confirmado&')
            ruta, _, resto = ctx['url_exportar'].partition('?')
            ctx['url_exportar'] = f'{ruta}?{fijos}{resto}'
        ctx['puede_importar'] = False       # se importan en la lista de los puertos abiertos
        return ctx


class DireccionIPFicha(Ficha):
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ip = self.object
        plazos = Plazos()
        g = general.ip(ip)
        ctx.update({
            'g': g,
            'actividad': actividades(plazos)[ip.actividad],
            'explicacion': explicacion(ip.estado, plazos),
        })
        # «MAC vista …, en el puerto X de Y»: dónde se ve esa MAC (la tabla de MACs de un switch o, si ningún switch la
        # ve, la tabla ARP de un router o un cortafuegos: conexiones/conectada.py), para quien ve las MACs vistas
        if g['mac_vista'] and self.request.user.has_perm('conexiones.view_macvista'):
            from conexiones.conectada import donde_se_ve
            ctx['donde_se_ve'] = donde_se_ve(g['mac_vista'])
        return ctx
