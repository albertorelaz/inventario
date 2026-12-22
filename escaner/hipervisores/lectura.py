"""
Lo leído de un clúster por la API de su hipervisor, igual para Proxmox VE y vCenter: lo que aplica.py pone en el
inventario. Todo llega ya limpio (acceso.texto, acceso.numero, acceso.mac).
"""
from dataclasses import dataclass, field
from decimal import Decimal

MAS_NOMBRES = 20                # los nombres de un aviso, como mucho (los demás, contados)


def nombres(lista, total=None):
    """«a», «b» y «c», en orden y sin repetir: los MAS_NOMBRES primeros y, del resto (hasta total, si se dice), cuántos
    más son. Para los avisos de la lectura y de lo que cambia en el inventario."""
    lista = sorted({str(n) for n in lista}, key=str.lower)
    total = max(total or 0, len(lista))
    texto = ', '.join(f'«{n}»' for n in lista[:MAS_NOMBRES])
    return texto + (f' y {total - min(len(lista), MAS_NOMBRES)} más' if total > MAS_NOMBRES else '')


@dataclass
class Host:
    """Un host del clúster: su ID en la API (el nombre del nodo en Proxmox VE, «host-12» en vCenter), su nombre, su IP
    (la que dice la API, si la dice) y si está conectado (None si no lo dice)."""
    id: str
    nombre: str
    ip: str = ''
    conectado: bool | None = None


@dataclass
class Tarjeta:
    """Una tarjeta de red de una virtual: su MAC (la de su configuración) y las IPs que le da el agente de dentro (si
    lo hay y se ha podido leer)."""
    mac: str
    ips: list = field(default_factory=list)


@dataclass
class Virtual:
    """
    Una máquina virtual (o un contenedor LXC de Proxmox VE): su ID estable en la API (el VMID en Proxmox VE, el UUID de
    instancia en vCenter; '' si no se sabe: en vCenter llega con su detalle), su nombre, el ID del host en el que está
    (Host.id; '' si no se sabe), qué es («qemu», «lxc» o «vm»), si está encendida (None: ni encendida ni apagada, como
    una en pausa o suspendida) con el estado tal como lo dice la API, sus vCPU, su memoria y su disco (en MB; None si no
    los dice), sus tarjetas de red y, si lo da el agente de dentro, su sistema operativo y su nombre DNS.

    completa: se ha leído su configuración (Proxmox VE) o su detalle (vCenter). Sin ella no tiene sus MACs ni su disco
    y, en vCenter, tampoco su ID estable.
    """
    id: str
    nombre: str
    host: str = ''
    clase: str = ''
    encendida: bool | None = None
    estado: str = ''
    cpu: Decimal | None = None
    memoria_mb: int | None = None
    disco_mb: int | None = None
    tarjetas: list = field(default_factory=list)
    sistema: str = ''
    nombre_dns: str = ''
    ref: str = ''               # vCenter: su ID de vCenter («vm-101»), con el que se pide su detalle
    completa: bool = False

    @property
    def macs(self):
        """Sus MACs, sin repetir, en su orden."""
        return list(dict.fromkeys(t.mac for t in self.tarjetas if t.mac))

    def ip_de(self, mac):
        """La primera IPv4 de la tarjeta de esa MAC que dice el agente ('' si no dice ninguna)."""
        for t in self.tarjetas:
            if t.mac == mac:
                return next((ip for ip in t.ips if '.' in ip), '')
        return ''


@dataclass
class Lectura:
    """Lo leído de un clúster: la plataforma (como Cluster.plataforma: «proxmox» o «vmware»), la versión de la API (la
    que diga), el nombre del clúster en ella, sus hosts y sus virtuales (sin las plantillas, que solo se cuentan) y los
    avisos de la lectura (lo que no se ha podido leer y no la para)."""
    plataforma: str
    version: str = ''
    nombre: str = ''
    hosts: list = field(default_factory=list)
    virtuales: list = field(default_factory=list)
    plantillas: int = 0
    avisos: list = field(default_factory=list)
    clusteres: list = field(default_factory=list)       # vCenter: los nombres de todos sus clústeres (para Probar)
