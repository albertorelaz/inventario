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
- Un equipo de red de la ronda que no se ha podido leer (sin_leer) puede ser el otro router de un segmento, y el que
  sí se ha leído parecería el único: no cambian los segmentos de los que puede ser el router (pueden_ser_su_router),
  los que tienen dentro una de sus IPs del inventario (red.DireccionIP de su máquina) o de las direcciones de su
  última lectura buena (escaner.LecturaSNMP.direcciones), o tienen una de ellas de puerta de enlace. Los demás
  segmentos, sí. El resultado dice cuáles no y por qué equipo.
- De un equipo sin leer del que no se sabe ninguna dirección (ni en el inventario ni de una lectura buena: uno
  nuevo que nunca se ha leído, sin su IP registrada) no se sabe de qué segmentos puede ser el router: no frena
  ninguno, y el resultado lo dice. Es lo que se elige perder: si fuera el otro router de un segmento con HSRP o VRRP,
  el leído pasaría por el único hasta que se registre su IP o se lea una vez; si frenara todos, un solo equipo nuevo
  con el perfil mal (o apagado) dejaría sin poner las puertas de enlace de todos los segmentos, ronda tras ronda.
"""
import ipaddress
from dataclasses import dataclass, field

import pghistory
from django.core.exceptions import ValidationError
from django.db import transaction

AUTOR = 'SNMP'          # como conexiones/snmp.py


def _y(cosas):
    """«a, b y c»."""
    cosas = list(cosas)
    return f'{", ".join(cosas[:-1])} y {cosas[-1]}' if len(cosas) > 1 else ''.join(cosas)


def _nombres(maquinas):
    return [f'«{n}»' for n in sorted({str(m) for m in maquinas})]


@dataclass
class Resultado:
    """Lo que ha hecho puertas_de_enlace()."""
    cambiados: list = field(default_factory=list)       # [(Segmento, motivo)]
    varias: list = field(default_factory=list)          # [(Segmento, [IPs candidatas])]: no se ha cambiado
    errores: list = field(default_factory=list)         # [(Segmento, por qué no se ha podido guardar)]
    sin_leer: list = field(default_factory=list)        # los equipos de red sin leer en la ronda
    # [(Segmento, [máquinas de sin_leer que pueden ser su router])]: tenía algo leído que poner y no se ha cambiado
    saltados: list = field(default_factory=list)
    sin_direcciones: list = field(default_factory=list)     # de sin_leer, sin ninguna dirección conocida: no frenan

    def lineas(self):
        """El resumen para la ronda, una frase por línea."""
        partes = []
        por_equipos = {}
        for s, maquinas in self.saltados:
            por_equipos.setdefault(tuple(_nombres(maquinas)), []).append(s)
        for nombres, segmentos in sorted(por_equipos.items()):
            varios = len(nombres) > 1
            partes.append(f'No se cambia la puerta de enlace de {_y(str(s) for s in segmentos)}: no se '
                          f'{"han" if varios else "ha"} podido leer {_y(nombres)}, que '
                          f'{"pueden" if varios else "puede"} ser su router.')
        if self.sin_direcciones:
            nombres = _nombres(self.sin_direcciones)
            varios = len(nombres) > 1
            partes.append(f'No se {"han" if varios else "ha"} podido leer {_y(nombres)} y no se sabe ninguna de sus '
                          f'direcciones (ni en el inventario ni de una lectura buena): no se sabe de qué segmentos '
                          f'{"pueden" if varios else "puede"} ser el router y no se deja sin cambiar ninguno.')
        if self.cambiados:
            partes.append(f'Puerta de enlace o VLAN leída en {len(self.cambiados)} segmento'
                          f'{"s" if len(self.cambiados) != 1 else ""}.')
        for s, ips in self.varias:
            partes.append(f'{s}: {len(ips)} routers candidatos ({", ".join(ips)}), no se cambia su puerta de enlace.')
        for s, error in self.errores:
            partes.append(f'{s}: no se ha podido guardar su puerta de enlace ({error}).')
        return partes

    def texto(self):
        """El resumen para la ronda ('' si no hay nada que decir)."""
        return ' '.join(self.lineas())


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


def _ipv4(texto):
    try:
        ip = ipaddress.ip_interface(str(texto).strip()).ip
    except ValueError:
        return None
    return ip if ip.version == 4 else None


def direcciones_conocidas(maquinas):
    """{pk de cada máquina: {IPv4Address}}: sus IPs del inventario (las DireccionIP de la máquina y su IP principal, de
    cualquier VRF: el equipo no dice de cuál es cada dirección) y las direcciones de su última lectura buena
    (escaner.LecturaSNMP.direcciones, que una lectura con error no cambia)."""
    from escaner.models import LecturaSNMP
    from maquinas.models import Maquina

    from .models import DireccionIP

    pks = [m.pk for m in maquinas]
    salida = {pk: set() for pk in pks}
    if not pks:
        return salida
    textos = list(DireccionIP.objects.filter(maquina_id__in=pks).values_list('maquina_id', 'direccion'))
    textos += (Maquina.objects.filter(pk__in=pks, ip_principal__isnull=False)
               .values_list('pk', 'ip_principal__direccion'))
    for pk, lista in LecturaSNMP.objects.filter(maquina_id__in=pks).values_list('maquina_id', 'direcciones'):
        textos += [(pk, t) for t in (lista if isinstance(lista, list) else ())]
    for pk, texto in textos:
        if (ip := _ipv4(texto)) is not None:
            salida[pk].add(ip)
    return salida


def pueden_ser_su_router(segmento, maquinas, conocidas):
    """De esas máquinas (sin leer), las que pueden ser el router del segmento: con una dirección conocida
    (direcciones_conocidas) dentro de él, o que es su puerta de enlace."""
    puerta = segmento.puerta_enlace.ip if segmento.puerta_enlace else None
    return [m for m in maquinas if any(ip in segmento.red or ip == puerta for ip in conocidas.get(m.pk, ()))]


def _antes(segmento):
    puerta = str(segmento.puerta_enlace.ip) if segmento.puerta_enlace else 'sin puerta de enlace'
    return f'{puerta}, VLAN {segmento.vlan}' if segmento.vlan else f'{puerta}, sin VLAN'


def puertas_de_enlace(lecturas, ahora=None, sin_leer=()):
    """lecturas = [(máquina, lectura.Lectura)] de los equipos leídos bien en la ronda. Pone la puerta de enlace y la
    VLAN de cada segmento con una sola candidata (ver arriba). ahora: cuándo se leyó (lo que guarda el historial es
    cuándo se guarda). sin_leer = los equipos de red de la ronda que no se han podido leer: no cambian los segmentos
    de los que pueden ser el otro router (HSRP o VRRP: el que sí se ha leído parecería el único), por sus direcciones
    conocidas; de uno sin ninguna, ninguno (ver arriba). Devuelve un Resultado."""
    from .models import Segmento
    from .ocupacion import marca_contenedores

    r = Resultado(sin_leer=list(sin_leer))
    conocidas = direcciones_conocidas(r.sin_leer)
    # sin ninguna dirección conocida no frena nada: mejor que frenar todos los segmentos (ver arriba)
    r.sin_direcciones = [m for m in r.sin_leer if not conocidas[m.pk]]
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
        if frenan := pueden_ser_su_router(s, r.sin_leer, conocidas):
            r.saltados.append((s, frenan))
            continue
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
