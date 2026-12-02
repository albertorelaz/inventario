"""
Qué es un equipo de red: una máquina cuya categoría es de tipo Comunicaciones y seguridad (la sección del menú de los
switches, routers, firewalls, puntos de acceso wifi, WAF...) o, sea del tipo que sea, lleva hoy el icono de un
switch, un punto de acceso wifi, un router, un firewall, una VPN o un WAF (nucleo/iconos.py), el que le da su nombre
(Switch, Router...) o el propio que le ponga el administrador: una categoría que se quedó en Dispositivos con uno de
esos iconos lo sigue siendo. Las categorías iniciales ya traen su tipo y esos iconos: funciona sin configurar nada.

Decide qué fichas llevan las pestañas de conexiones (también cualquier máquina que ya tenga algo de eso: cualquier
máquina puede tener puertos, por ejemplo un hipervisor con los suyos escritos a mano) y qué enlaces marcan sus puertos
como «Es enlace» (los que unen dos equipos de red).
"""
from django.db.models import Q
from django.urls import reverse

from nucleo import iconos

# los de nucleo.iconos.POR_CATEGORIA para esas categorías (si cambia allí el icono de una, cambia aquí)
ICONOS_DE_RED = frozenset(iconos.POR_CATEGORIA[c] for c in ('switch', 'punto de acceso wifi', 'router', 'firewall',
                                                             'vpn', 'waf'))


# el tipo de categoría de los equipos de red (maquinas.models.TipoCategoria.RED)
TIPO_DE_RED = 'red'


def categoria_de_red(categoria):
    """La categoría es de equipos de red: por su tipo (Comunicaciones y seguridad) o por el icono que llevan sus
    máquinas (el mismo en físicas y virtuales: un firewall virtual también lo es)."""
    return categoria is not None and (categoria.tipo == TIPO_DE_RED
                                      or iconos.de_categoria(categoria, 'fisica') in ICONOS_DE_RED)


def es_de_red(maquina):
    """La máquina es un equipo de red (por su categoría; sin categoría, no)."""
    return categoria_de_red(maquina.categoria if maquina.categoria_id else None)


def categorias_de_red():
    """Los ids de las categorías de red. Las categorías se leen una vez por petición (nucleo.peticion)."""
    from nucleo.peticion import categorias
    return [c.pk for c in categorias() if categoria_de_red(c)]


def de_red(campo='', categorias=None):
    """La condición de las listas: las máquinas de red (campo = el camino hasta la máquina: 'maquina__'), sin una
    consulta por fila."""
    return Q(**{f'{campo}categoria__in': categorias_de_red() if categorias is None else categorias})


def pestanas(maquina):
    """Las pestañas de conexiones de la ficha de una máquina (Maquina.pestanas_extra): Puertos, MACs vistas (las de
    su tabla de MACs y, en un router o un cortafuegos, las de su tabla ARP) y Enlaces, en los equipos de red y, cada
    una, en las máquinas que ya tienen algo de eso. Y, en las que tienen algún enlace, Cables: la vista de cables
    alrededor de ella (sin número, como General)."""
    from .models import Enlace, MacVista
    de_red = es_de_red(maquina)
    enlaces = Enlace.objects.de_maquina(maquina).count()
    salida = []
    for clave, texto, url, n in (
            ('puertos_red', 'Puertos', reverse('conexiones:puertored_lista') + f'?maquina={maquina.pk}',
             maquina.puertos_red.count()),
            ('macs_vistas', 'MACs vistas', reverse('conexiones:macvista_lista') + f'?switch={maquina.pk}',
             MacVista.objects.filter(switch=maquina).count()),
            ('enlaces', 'Enlaces', reverse('conexiones:enlace_lista') + f'?maquina={maquina.pk}', enlaces)):
        if n or de_red:
            salida.append((clave, texto, url, n))
    if enlaces:
        salida.append(('diagrama', 'Cables', reverse('conexiones:diagrama') + f'?maquina={maquina.pk}', None))
    return salida
