"""
«Conectada a: switch, puerto» en la ficha de una máquina: la vista más reciente de alguna de sus MACs en un
puerto que no es enlace. Las vistas sin puerto (un puerto interno del switch) no cuentan, ni las que están en un
uplink o troncal hacia otro equipo de red: ahí se ven las MACs de todo lo que va detrás. Una virtual sale donde se
ven sus propias MACs y, si no se han visto, en el puerto de su anfitrión.

Las de la tabla ARP de un router o un cortafuegos (origen «Tabla ARP»: en qué puerto suyo se ve cada MAC) son menos
precisas que las de la tabla de MACs de un switch (detrás de ese puerto puede haber un switch sin gestión o que no se
lee): solo cuentan si ningún switch la ve en un puerto suyo, aunque la del switch sea más antigua (una virtual, en el
puerto de su anfitrión si un switch lo ve). Lo mismo en la ficha de una IP («MAC vista …, en el puerto X de Y»:
donde_se_ve).

donde_se_ven() lo calcula de todas las máquinas a la vez, solo con la tabla de MACs de los switches: los padres de
la exportación a Nagios (nucleo/nagios).
"""
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Case, IntegerField, Value, When

from .models import MacVista, OrigenMacVista, PuertosRed


@dataclass
class Conexion:
    switch: object
    puerto: object
    vlan: int | None
    cuando: datetime
    por: object = None          # el anfitrión, si es la suya (una virtual cuyas MACs no se han visto)
    arp: bool = False           # lo dice la tabla ARP de un router o un cortafuegos, no la tabla de MACs de un switch


def _la_mejor(vistas):
    """De esas MACs vistas, la más reciente en un puerto que no es enlace, primero las de la tabla de MACs (o a mano, o
    por plantilla) y solo si no hay ninguna, las de la tabla ARP. None si ninguna."""
    return (vistas.filter(puerto__isnull=False)
            .filter(~PuertosRed.condicion_es_enlace('puerto__'))
            .annotate(_de_arp=Case(When(origen=OrigenMacVista.ARP, then=Value(1)), default=Value(0),
                                   output_field=IntegerField()))
            .select_related('switch__categoria', 'switch__cluster', 'puerto')
            .order_by('_de_arp', '-ultima_vez', '-pk').first())


def _conexion(vista, por=None):
    return Conexion(vista.switch, vista.puerto, vista.vlan, vista.ultima_vez, por=por,
                    arp=vista.origen == OrigenMacVista.ARP)


def vista_mas_reciente(maquina):
    """La MAC vista más reciente de la máquina en un puerto que no es enlace (las de la tabla ARP, solo si no hay
    otra), o None."""
    from maquinas.models import MAC
    return _la_mejor(MacVista.objects.filter(mac__in=MAC.objects.filter(maquina=maquina).values('direccion'))
                     .exclude(switch=maquina))


def conectada_a(maquina):
    """Dónde está enchufada (Conexion) o None si no se sabe. Una virtual que solo se ve en la tabla ARP de un router,
    en el puerto de su anfitrión si un switch lo ve."""
    vista = vista_mas_reciente(maquina)
    if (vista is None or vista.origen == OrigenMacVista.ARP) and maquina.tipo == 'virtual' and maquina.host_id:
        del_anfitrion = vista_mas_reciente(maquina.host)
        if del_anfitrion is not None and (vista is None or del_anfitrion.origen != OrigenMacVista.ARP):
            return _conexion(del_anfitrion, por=maquina.host)
    return _conexion(vista) if vista is not None else None


def donde_se_ve(mac):
    """Dónde se ve una MAC (Conexion), como conectada_a(): la ficha de una IP, con su MAC vista. None si en ningún
    puerto que no es enlace (o la MAC no vale)."""
    from nucleo.campos import normaliza_mac
    try:
        mac = normaliza_mac(mac)
    except (ValueError, TypeError):
        return None
    vista = _la_mejor(MacVista.objects.filter(mac=mac))
    return _conexion(vista) if vista is not None else None


def donde_se_ven():
    """{pk de máquina: pk del switch} de todas a la vez (los padres de Nagios): la vista más reciente de alguna de sus
    MACs en la tabla de MACs de un switch, en un puerto que no es enlace, como vista_mas_reciente(). Sin las de la tabla
    ARP: dicen el puerto de un router, no el switch. Tres consultas, haya las que haya."""
    from maquinas.models import MAC
    de_quien = dict(MAC.objects.filter(maquina__isnull=False).values_list('direccion', 'maquina_id'))
    vistas = (MacVista.objects.de_tabla_de_macs().filter(puerto__isnull=False)
              .filter(~PuertosRed.condicion_es_enlace('puerto__'))
              .order_by('-ultima_vez', '-pk').values_list('mac', 'switch_id'))
    donde = {}
    for mac, switch in vistas:
        maquina = de_quien.get(mac)
        if maquina is not None and maquina != switch:
            donde.setdefault(maquina, switch)
    return donde
