"""
La puerta de enlace y la VLAN de los segmentos, leídas por SNMP: puertas_de_enlace() se lanza al acabar una
ronda entera de la lectura periódica (escaner/snmp/ronda.py), con las direcciones de todos los equipos leídos
(lectura.Lectura.direcciones: la IP, el prefijo y la interfaz de cada una).

- Solo los segmentos de la tabla global, IPv4 y que no agrupan a otros (los contenedores). Los de una VRF no se tocan
  (C3): sus direcciones se repiten en otras VRF y el equipo no dice de cuál es cada una.
- Las candidatas de un segmento son las direcciones de los equipos leídos que caen dentro con su mismo prefijo (una
  10.0.10.1/24 en el 10.0.10.0/24; una /32 de gestión, no).
- Con una sola IP candidata (aunque la tengan varios equipos), esa es su puerta de enlace y, si se sabe, su VLAN: la
  del nombre de su interfaz (Vlan10, Vlanif30, irb.20...) o, si es un puerto de acceso, su VLAN de acceso. Son datos
  [auto]: lo escrito a mano se pisa, con historial firmado «SNMP» y el motivo «Leída en «<router>» (antes ...)».
- Con varias (dos routers con HSRP o VRRP, cada uno con su IP), no se cambia nada: el resultado lo dice, para el
  resumen de la ronda.
- Si en la ronda hay un equipo de red que no se ha podido leer, no se cambia ningún segmento: podría ser el otro
  router de uno de ellos, y el que sí se ha leído parecería el único.
"""
import ipaddress
from dataclasses import dataclass, field

import pghistory
from django.core.exceptions import ValidationError
from django.db import transaction

AUTOR = 'SNMP'          # como conexiones/snmp.py


@dataclass
class Resultado:
    """Lo que ha hecho puertas_de_enlace()."""
    cambiados: list = field(default_factory=list)       # [(Segmento, motivo)]
    varias: list = field(default_factory=list)          # [(Segmento, [IPs candidatas])]: no se ha cambiado
    errores: list = field(default_factory=list)         # [(Segmento, por qué no se ha podido guardar)]
    sin_leer: list = field(default_factory=list)        # equipos de red sin leer: esta vez no se ha cambiado nada

    def texto(self):
        """El resumen para la ronda ('' si no hay nada que decir)."""
        partes = []
        if self.sin_leer:
            nombres = ', '.join(f'«{m}»' for m in sorted({str(m) for m in self.sin_leer}))
            partes.append(f'No se ponen las puertas de enlace de los segmentos: no se ha podido leer {nombres} y '
                          f'puede ser otro router del mismo segmento.')
        if self.cambiados:
            partes.append(f'Puerta de enlace o VLAN leída en {len(self.cambiados)} segmento'
                          f'{"s" if len(self.cambiados) != 1 else ""}.')
        for s, ips in self.varias:
            partes.append(f'{s}: {len(ips)} routers candidatos ({", ".join(ips)}), no se cambia su puerta de enlace.')
        for s, error in self.errores:
            partes.append(f'{s}: no se ha podido guardar su puerta de enlace ({error}).')
        return ' '.join(partes)


def _vlan(direccion, lectura):
    """La VLAN de la interfaz de esa dirección: por su nombre o, si es un puerto de acceso, su VLAN de acceso."""
    from escaner.snmp.lectura import vlan_de_la_interfaz
    interfaz = lectura.interfaces.get(direccion.interfaz) if direccion.interfaz is not None else None
    if interfaz is None:
        return None
    vlan = vlan_de_la_interfaz(interfaz.nombre)
    if vlan is None and interfaz.modo == 'acceso':
        vlan = interfaz.vlan_acceso
    return vlan if vlan and 1 <= vlan <= 4094 else None


def _candidatas(lecturas):
    """[(IPv4Interface, la máquina, su VLAN o None)] de las direcciones de los equipos leídos que dicen su prefijo."""
    salida = []
    for maquina, lectura in lecturas:
        for d in getattr(lectura, 'direcciones', None) or ():
            if d.prefijo is None:
                continue
            try:
                ip = ipaddress.IPv4Interface(f'{d.ip}/{d.prefijo}')
            except ValueError:
                continue
            salida.append((ip, maquina, _vlan(d, lectura)))
    return salida


def _antes(segmento):
    puerta = str(segmento.puerta_enlace.ip) if segmento.puerta_enlace else 'sin puerta de enlace'
    return f'{puerta}, VLAN {segmento.vlan}' if segmento.vlan else f'{puerta}, sin VLAN'


def puertas_de_enlace(lecturas, ahora=None, sin_leer=()):
    """lecturas = [(máquina, lectura.Lectura)] de los equipos leídos bien en la ronda. Pone la puerta de enlace y la
    VLAN de cada segmento con una sola candidata (ver arriba). ahora: cuándo se leyó (lo que guarda el historial es
    cuándo se guarda). sin_leer = los equipos de red de la ronda que no se han podido leer: con alguno, no se cambia
    nada (puede ser el otro router de un segmento con HSRP o VRRP, y el que sí se ha leído parecería el único).
    Devuelve un Resultado."""
    from .models import Segmento
    from .ocupacion import marca_contenedores

    r = Resultado()
    if sin_leer:
        r.sin_leer = list(sin_leer)
        return r
    candidatas = _candidatas(lecturas)
    if not candidatas:
        return r
    segmentos = [s for s in marca_contenedores(list(Segmento.objects.filter(vrf__isnull=True)))
                 if isinstance(s.red, ipaddress.IPv4Network) and not s.es_contenedor]
    por_segmento = {}
    for ip, maquina, vlan in candidatas:
        if ip.network.prefixlen >= 31:
            continue            # una /31 o /32 de gestión no es la puerta de enlace de nadie
        for s in segmentos:
            if ip.network == s.red and ip.ip not in (s.red.network_address, s.red.broadcast_address):
                por_segmento.setdefault(s.pk, (s, []))[1].append((ip, maquina, vlan))
    for s, lista in sorted(por_segmento.values(), key=lambda x: x[0].red):
        ips = sorted({ip.ip for ip, _, _ in lista})
        if len(ips) > 1:
            r.varias.append((s, [str(ip) for ip in ips]))
            continue
        ip, maquina, _ = lista[0]
        vlans = {v for _, _, v in lista if v is not None}
        vlan = vlans.pop() if len(vlans) == 1 else None
        puerta = ipaddress.ip_interface(f'{ip.ip}/{s.red.prefixlen}')
        nueva_puerta = s.puerta_enlace != puerta
        nueva_vlan = vlan is not None and s.vlan != vlan
        if not (nueva_puerta or nueva_vlan):
            continue
        routers = ', '.join(f'«{m}»' for m in sorted({str(m) for _, m, _ in lista}))
        motivo = f'Leída en {routers} (antes {_antes(s)}).'
        s.puerta_enlace = puerta
        if nueva_vlan:
            s.vlan = vlan
        try:
            with transaction.atomic(), pghistory.context(usuario=AUTOR, motivo=motivo[:500]):
                s.full_clean()
                s.save()
        except ValidationError as e:
            r.errores.append((s, '; '.join(e.messages)))
            continue
        r.cambiados.append((s, motivo))
    return r
