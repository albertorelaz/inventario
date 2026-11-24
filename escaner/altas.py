"""
Qué se hace con una IP que responde y con qué máquina se enlaza por su MAC. Lo usa la pasada del escáner
(motor.py) y lo usará el descubrimiento al apuntar lo que ve: por eso nada de aquí depende de la pasada, solo de la
IP, su segmento, las MACs con que responde y la hora.

- se_registra(ip, segmento): una IP que responde sin estar registrada se da de alta, salvo que esté en un rango DHCP
  dinámico (eso solo queda en el histórico) o sea la dirección de red o la de difusión de su segmento.
- enlace_por_mac(macs): la máquina a la que se enlaza una IP por las MACs con que responde. Solo si todas son de una
  misma máquina y esa máquina no tiene «Excluir del descubrimiento»; con MACs de varias máquinas, alguna que no es de
  ninguna o la máquina excluida, no se enlaza.
- alta_de_ip(...): la IP nueva sin guardar y el texto de su alta para el historial: Asignada y enlazada a su máquina
  si la MAC es de una sola; si no, en Revisar y sin máquina.

Las MACs pueden venir escritas de cualquier forma (02:00:5e..., 0200.5e..., 02005E...): se comparan limpias.
"""
import ipaddress
from collections import namedtuple

from nucleo.campos import normaliza_mac

from .sondas import bonita, mac_limpia

# la máquina de una MAC: su id, su nombre y si tiene «Excluir del descubrimiento»
Dueno = namedtuple('Dueno', 'id nombre excluida')
# a qué máquina se enlaza una IP, por qué MAC y el apunte del historial («Enlazada a X por su MAC Y.»)
Enlace = namedtuple('Enlace', 'id nombre mac texto')


def visto_por(metodo):
    """De cómo respondió (ARP, Ping, Puerto 443...) al «Visto por» de la IP."""
    if metodo.startswith('Puerto'):
        return 'puertos'
    return {'ARP': 'arp', 'Servidor del escáner': 'arp', 'Ping': 'ping'}.get(metodo, '')


def _limpias(macs):
    """{MAC limpia: fabricante} de un {MAC: fabricante} o de una lista de MACs (sin las vacías)."""
    pares = macs.items() if isinstance(macs, dict) else ((m, '') for m in macs)
    return {mac_limpia(m): fab or '' for m, fab in pares if mac_limpia(m)}


def duenos(macs=None):
    """{MAC limpia: Dueno} de las MACs que son de una máquina: todas (la pasada las lee una vez) o solo las dadas."""
    from maquinas.models import MAC
    filas = MAC.objects.filter(maquina__isnull=False)
    if macs is not None:
        limpias = _limpias(macs)
        if not limpias:
            return {}
        filas = filas.filter(direccion__in=[normaliza_mac(m) for m in limpias])
    return {mac_limpia(mac): Dueno(maquina, nombre, excluida) for mac, maquina, nombre, excluida in filas.values_list(
        'direccion', 'maquina_id', 'maquina__nombre', 'maquina__excluir_descubrimiento')}


def una_maquina(macs, conocidas=None):
    """La máquina (Dueno) de las MACs si todas son de la misma; None si no hay MACs, si alguna no es de ninguna
    máquina o si son de varias. conocidas: lo que da duenos(), si ya se ha leído."""
    limpias = _limpias(macs)
    if not limpias:
        return None
    if conocidas is None:
        conocidas = duenos(limpias)
    suyas = {conocidas.get(m) for m in limpias}
    return suyas.pop() if len(suyas) == 1 and None not in suyas else None


def enlace_por_mac(macs, conocidas=None):
    """A qué máquina se enlaza una IP que responde con estas MACs: todas de una sola máquina, que no tiene
    «Excluir del descubrimiento». None si no se enlaza."""
    dueno = una_maquina(macs, conocidas)
    if dueno is None or dueno.excluida:
        return None
    mac = sorted(_limpias(macs))[0]
    return Enlace(dueno.id, dueno.nombre, mac, f'Enlazada a {dueno.nombre} por su MAC {bonita(mac)}.')


def rangos_dhcp(vrf_id=None):
    """(primera, última) de los rangos DHCP dinámicos de una VRF (por defecto, de la tabla global)."""
    from red.models import Rango
    return [(r.inicio.ip, r.fin.ip) for r in Rango.objects.filter(uso='dhcp', vrf_id=vrf_id)]


def en_dhcp(ip, dhcp):
    """¿Está la IP en alguno de esos rangos DHCP (los de rangos_dhcp())?"""
    x = ipaddress.ip_address(ip)
    return any(a.version == x.version and a <= x <= b for a, b in dhcp)


def se_registra(ip, segmento, dhcp=None):
    """¿Se da de alta esta IP, que responde sin estar registrada? No si está en un rango DHCP dinámico ni si es la
    dirección de red o la de difusión de su segmento (en los /31 y /32, todas valen).
    segmento: el Segmento o su red; dhcp: lo que da rangos_dhcp(), si ya se ha leído (si no, los de la VRF del
    segmento)."""
    red = getattr(segmento, 'red', segmento)
    if dhcp is None:
        dhcp = rangos_dhcp(getattr(segmento, 'vrf_id', None))
    if en_dhcp(ip, dhcp):
        return False
    x = ipaddress.ip_address(ip)
    return not (red.prefixlen < red.max_prefixlen - 1 and x in (red.network_address, red.broadcast_address))


def alta_de_ip(ip, segmento, macs, ahora, metodo='', conocidas=None):
    """La IP nueva (sin guardar) de una dirección que responde sin estar registrada, y el texto de su alta para el
    historial. Responde con la MAC de una sola máquina que no está excluida del descubrimiento: Asignada y enlazada a
    esa máquina. Si no: en Revisar y sin máquina. Lleva la máscara de su segmento, la MAC vista y la última
    respuesta. No mira se_registra(): eso va antes.
    macs: {MAC: fabricante} (o una lista de MACs) con que ha respondido; metodo: cómo (ARP, Ping, Puerto 443...);
    conocidas: lo que da duenos(), si ya se ha leído."""
    from red.models import DireccionIP
    red = getattr(segmento, 'red', segmento)
    fabricantes = _limpias(macs)
    if conocidas is None:
        conocidas = duenos(fabricantes)
    mac = sorted(fabricantes)[0] if fabricantes else ''
    fab = fabricantes.get(mac, '')
    enlace = enlace_por_mac(fabricantes, conocidas)
    o = DireccionIP(direccion=ipaddress.ip_interface(f'{ip}/{red.prefixlen}'), vrf_id=getattr(segmento, 'vrf_id', None),
                    estado='asignada' if enlace else 'revisar', maquina_id=enlace.id if enlace else None,
                    descripcion=('Detectada por el escáner' + (f' · {fab}' if fab else ''))[:200],
                    ultima_respuesta=ahora, visto_por=visto_por(metodo), mac_vista=normaliza_mac(mac) if mac else None)
    como = f' ({metodo})' if metodo else ''
    if enlace:
        return o, (f'Alta automática en Asignada: respondió{como} y no estaba registrada. '
                   f'{enlace.texto[:-1]}' + (f' ({fab})' if fab else '') + '.')
    dueno = conocidas.get(mac)
    return o, (f'Alta automática en Revisar: respondió{como} con la MAC {bonita(mac)}' + (f' ({fab})' if fab else '')
               + ' y no estaba registrada.'
               + (f' Esa MAC es de {dueno.nombre}: puede ser otra IP del mismo equipo.' if dueno else ''))
