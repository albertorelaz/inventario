"""
Lo que se lee de un equipo de red por SNMP, en datos de Python (sin tocar la base de datos):

- sistema: nombre, descripción, fabricante (por su número de empresa), modelo, nº de serie y versión (ENTITY-MIB; lo
  que deja vacío, de las MIBs propias de algunos fabricantes, como los Fortinet: fabricantes.py);
- interfaces: los puertos con su nombre, descripción (ifAlias), estado, velocidad, MAC y, en los switches, si son
  de acceso o troncales y sus VLANs (Q-BRIDGE-MIB o, en Cisco, VTP y VLAN membership; si Q-BRIDGE-MIB no dice qué
  puertos van en cada VLAN, IEEE8021-Q-BRIDGE-MIB o la MIB del fabricante: ver vlans());
- macs: la tabla de MACs (qué MAC se ve en qué puerto y VLAN): Q-BRIDGE-MIB, BRIDGE-MIB o, en los Cisco (que la
  separan por VLAN), una lectura por cada VLAN de VTP. Las que un VOSS da en un MLT que no es un puerto, en el
  primero de sus puertos conectados (RC-MLT-MIB: ver _puertos_de_los_mlt());
- vecinos: lo que anuncian por LLDP y CDP los equipos de al lado (de dónde sale el cable);
- arp: la tabla ARP de un router o switch de capa 3 (qué IP tiene cada MAC en redes que el escáner no ve por ARP);
- direcciones: las IPs del propio equipo con su prefijo y su interfaz (IP-MIB), solo IPv4;
- software: lo instalado según HOST-RESOURCES-MIB (servidores y algunos equipos), sin el sistema operativo ni los
  controladores; y en el sistema, la memoria (hrMemorySize).

Todo con OIDs numéricos (sin cargar MIBs). Si un equipo no tiene una tabla, esa parte sale vacía. Solo se lee: GET y
GETBULK (cliente.py), nunca se escribe nada en el equipo.
"""
import ipaddress
import re
from collections import Counter
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------------------------------- OIDs
SYS_DESCR, SYS_OBJECT, SYS_UPTIME = '1.3.6.1.2.1.1.1.0', '1.3.6.1.2.1.1.2.0', '1.3.6.1.2.1.1.3.0'
SYS_CONTACT, SYS_NAME, SYS_LOCATION = '1.3.6.1.2.1.1.4.0', '1.3.6.1.2.1.1.5.0', '1.3.6.1.2.1.1.6.0'

IF_DESCR, IF_TYPE, IF_SPEED = '1.3.6.1.2.1.2.2.1.2', '1.3.6.1.2.1.2.2.1.3', '1.3.6.1.2.1.2.2.1.5'
IF_MAC, IF_ADMIN, IF_OPER = '1.3.6.1.2.1.2.2.1.6', '1.3.6.1.2.1.2.2.1.7', '1.3.6.1.2.1.2.2.1.8'
IF_NAME, IF_HIGH_SPEED, IF_ALIAS = '1.3.6.1.2.1.31.1.1.1.1', '1.3.6.1.2.1.31.1.1.1.15', '1.3.6.1.2.1.31.1.1.1.18'

ENT_CLASS, ENT_DESCR = '1.3.6.1.2.1.47.1.1.1.1.5', '1.3.6.1.2.1.47.1.1.1.1.2'
ENT_SOFTWARE, ENT_SERIE = '1.3.6.1.2.1.47.1.1.1.1.10', '1.3.6.1.2.1.47.1.1.1.1.11'
ENT_FABRICANTE, ENT_MODELO = '1.3.6.1.2.1.47.1.1.1.1.12', '1.3.6.1.2.1.47.1.1.1.1.13'

PUERTO_A_IF = '1.3.6.1.2.1.17.1.4.1.2'                    # dot1dBasePortIfIndex: puerto del bridge -> ifIndex
FDB_PUERTO, FDB_ESTADO = '1.3.6.1.2.1.17.4.3.1.2', '1.3.6.1.2.1.17.4.3.1.3'           # BRIDGE-MIB
QFDB_PUERTO, QFDB_ESTADO = '1.3.6.1.2.1.17.7.1.2.2.1.2', '1.3.6.1.2.1.17.7.1.2.2.1.3'  # Q-BRIDGE-MIB
Q_VLAN_FDB = '1.3.6.1.2.1.17.7.1.4.2.1.3'                 # dot1qVlanFdbId: VLAN -> base de datos de MACs
Q_EGRESO, Q_SIN_ETIQUETA = '1.3.6.1.2.1.17.7.1.4.2.1.4', '1.3.6.1.2.1.17.7.1.4.2.1.5'  # ...VlanCurrent...
Q_EGRESO_FIJO, Q_SIN_ETIQUETA_FIJO = '1.3.6.1.2.1.17.7.1.4.3.1.2', '1.3.6.1.2.1.17.7.1.4.3.1.4'  # ...VlanStatic...
Q_PVID = '1.3.6.1.2.1.17.7.1.4.5.1.1'
# IEEE8021-Q-BRIDGE-MIB: lo mismo con el componente delante en el índice (los AOS-CX que no lo dan en Q-BRIDGE-MIB)
IEEE_EGRESO, IEEE_SIN_ETIQUETA = '1.3.111.2.802.1.1.4.1.4.3.1.4', '1.3.111.2.802.1.1.4.1.4.3.1.6'  # ...VlanStatic...
IEEE_PVID = '1.3.111.2.802.1.1.4.1.4.5.1.1'
# Juniper, JUNIPER-L2ALD-MIB (jnxL2aldVlanTable): de cada VLAN interna, su número (802.1Q) y su base de datos de MACs
JNX_VLAN_NUMERO, JNX_VLAN_FDB = '1.3.6.1.4.1.2636.3.48.1.3.1.1.3', '1.3.6.1.4.1.2636.3.48.1.3.1.1.5'
# Avaya/Extreme VOSS y BOSS, RAPID-CITY: los puertos de cada VLAN (por su ifIndex) y si cada puerto etiqueta
RC_VLAN_PUERTOS = '1.3.6.1.4.1.2272.1.3.2.1.11'           # rcVlanPortMembers (el bit n es el ifIndex n)
RC_PUERTO_ETIQUETA = '1.3.6.1.4.1.2272.1.3.3.1.8'         # rcVlanPortPerformTagging: 2 = no etiqueta
RC_PUERTO_VLAN = '1.3.6.1.4.1.2272.1.3.3.1.7'             # rcVlanPortDefaultVlanId
# y RC-MLT-MIB (rcMltTable, índice rcMltId): de cada MLT, su ifIndex «lógico» y sus puertos
RC_MLT_INDICE = '1.3.6.1.4.1.2272.1.17.10.1.11'           # rcMltIfIndex (InterfaceIndexOrZero: 0, sin ifIndex)
RC_MLT_PUERTOS = '1.3.6.1.4.1.2272.1.17.10.1.3'           # rcMltPortMembers (PortSet: el bit n es el ifIndex n)
# Extreme EXOS hasta la 15, EXTREME-VLAN-MIB: el número de cada VLAN y sus puertos, ranura a ranura
EXTREME_VLAN_NUMERO = '1.3.6.1.4.1.1916.1.2.1.2.1.10'     # extremeVlanIfVlanId
EXTREME_ETIQUETADOS = '1.3.6.1.4.1.1916.1.2.6.1.1.1'      # extremeVlanOpaqueTaggedPorts (índice: VLAN, ranura)
EXTREME_SUELTOS = '1.3.6.1.4.1.1916.1.2.6.1.1.2'          # extremeVlanOpaqueUntaggedPorts

CISCO_VLANS = '1.3.6.1.4.1.9.9.46.1.3.1.1.2'              # vtpVlanState (1 = operativa)
CISCO_VLAN_PUERTO = '1.3.6.1.4.1.9.9.68.1.2.2.1.2'        # vmVlan: VLAN de un puerto de acceso
CISCO_TRONCAL = '1.3.6.1.4.1.9.9.46.1.6.1.1.14'           # vlanTrunkPortDynamicStatus (1 = troncal)
CISCO_NATIVA = '1.3.6.1.4.1.9.9.46.1.6.1.1.5'
CISCO_PERMITIDAS = ('1.3.6.1.4.1.9.9.46.1.6.1.1.4', '1.3.6.1.4.1.9.9.46.1.6.1.1.17',
                    '1.3.6.1.4.1.9.9.46.1.6.1.1.18', '1.3.6.1.4.1.9.9.46.1.6.1.1.19')   # 0-1023, 1024-2047...

LLDP_LOCAL = '1.0.8802.1.1.2.1.3.7.1'                     # lldpLocPortTable
LLDP_REMOTO = '1.0.8802.1.1.2.1.4.1.1'                    # lldpRemTable
LLDP_DIRECCION = '1.0.8802.1.1.2.1.4.2.1.3'               # lldpRemManAddrIfSubtype (el índice lleva la IP)
CDP = '1.3.6.1.4.1.9.9.23.1.2.1.1'                        # cdpCacheTable

ARP_NUEVA = '1.3.6.1.2.1.4.35.1'                          # ipNetToPhysicalTable
ARP_VIEJA = '1.3.6.1.2.1.4.22.1'                          # ipNetToMediaTable

IP_ADDR = '1.3.6.1.2.1.4.20.1'                            # ipAddrTable: .1 dirección, .2 ifIndex, .3 máscara
IP_ADDRESS = '1.3.6.1.2.1.4.34.1'                         # ipAddressTable: .3 ifIndex, .4 tipo, .5 prefijo
IP_ADDRESS_PREFIJO = '1.3.6.1.2.1.4.32.1.'                # ipAddressPrefixTable (la longitud va al final del OID)

HR_MEMORIA = '1.3.6.1.2.1.25.2.2.0'                       # hrMemorySize, en KB
HR_SOFTWARE = '1.3.6.1.2.1.25.6.3.1'                      # hrSWInstalledTable: .2 nombre, .4 tipo
SOFTWARE_QUE_NO = {2, 3}                                  # hrSWInstalledType: sistema operativo y controlador

# tipos de interfaz que son puertos de verdad (Ethernet, wifi y agregados), no VLANs, loopbacks ni túneles
TIPOS_PUERTO = {6, 62, 69, 71, 117, 161}
# los agregados que no van como 161: el Port-channel de los Cisco (53, el de las interfaces de VLAN) y el Trk de los
# ProCurve (54): por su nombre
AGREGADO = re.compile(r'^(?:po|port-channel|trk)\s*\d+$', re.IGNORECASE)
TIPOS_AGREGADO = {53, 54}
# la unidad lógica de un puerto (ge-0/0/0.0 en Junos, Gi0/1.100 en Cisco): lo de antes del punto
UNIDAD = re.compile(r'^(.+)\.\d+$')

# fabricante por el número de empresa de sysObjectID (1.3.6.1.4.1.<número>...). Los de Enterasys (5624) y los de
# Nortel/Avaya (45, los BOSS; 2272, los VOSS) son hoy de Extreme Networks
FABRICANTES = {
    9: 'Cisco', 11: 'HP', 45: 'Extreme Networks', 171: 'D-Link', 207: 'Allied Telesis', 311: 'Microsoft', 674: 'Dell',
    2011: 'Huawei', 1916: 'Extreme Networks', 2272: 'Extreme Networks', 2620: 'Check Point', 2636: 'Juniper',
    3375: 'F5', 4526: 'Netgear', 5624: 'Extreme Networks', 6027: 'Dell', 6876: 'VMware', 8072: 'Net-SNMP',
    8741: 'SonicWall', 11863: 'TP-Link', 12356: 'Fortinet', 14823: 'Aruba', 14988: 'MikroTik',
    25461: 'Palo Alto Networks', 25506: 'H3C', 30065: 'Arista', 41112: 'Ubiquiti', 47196: 'Aruba',
}
JUNIPER, EXTREME, AVAYA, BOSS = 2636, 1916, 2272, 45
VLANS_RESERVADAS = {1002, 1003, 1004, 1005}                # las de Token Ring y FDDI de los Cisco


# ---------------------------------------------------------------------------------------------------- datos
@dataclass
class Sistema:
    nombre: str = ''
    descripcion: str = ''
    objeto: str = ''
    ubicacion: str = ''
    contacto: str = ''
    activo_desde: int = 0              # centésimas de segundo desde que arrancó
    fabricante: str = ''
    modelo: str = ''
    num_serie: str = ''
    version: str = ''
    memoria_kb: int = 0                # hrMemorySize (0 si no lo da)


@dataclass
class Interfaz:
    indice: int
    nombre: str = ''
    descripcion: str = ''              # ifAlias: la que se configura en el equipo
    tipo: int = 0
    estado: str = ''                   # conectado / desconectado / deshabilitado
    velocidad: int = 0                 # Mb/s
    mac: str = ''
    modo: str = ''                     # acceso / troncal ('' si no se sabe)
    vlan_acceso: int | None = None
    vlans: list = field(default_factory=list)
    zona: str = ''                     # por la API de un cortafuegos: su zona (no la da SNMP)

    @property
    def es_puerto(self):
        return self.tipo in TIPOS_PUERTO or (self.tipo in TIPOS_AGREGADO and bool(AGREGADO.match(self.nombre)))


@dataclass
class MacVista:
    mac: str
    interfaz: int | None               # ifIndex (None si el puerto del bridge no tiene interfaz)
    vlan: int | None = None


@dataclass
class Vecino:
    interfaz: int | None               # ifIndex del puerto local
    protocolo: str                     # LLDP / CDP
    nombre: str = ''
    puerto: str = ''
    descripcion_puerto: str = ''
    chasis: str = ''
    ip: str = ''
    plataforma: str = ''


@dataclass
class EntradaArp:
    ip: str
    mac: str
    interfaz: int | None = None        # ifIndex de la interfaz por la que la ve (por la API, el índice de su nombre)
    puerto: str = ''                   # el puerto físico, si el equipo lo dice (la API de un PAN-OS); por SNMP, no


@dataclass
class DireccionPropia:
    ip: str
    prefijo: int | None = None         # None si el equipo no lo dice
    interfaz: int | None = None        # ifIndex


@dataclass
class SoftwareLeido:
    nombre: str
    tipo: int = 1                      # hrSWInstalledType: 1 desconocido, 4 aplicación


@dataclass
class Lectura:
    sistema: Sistema
    interfaces: dict = field(default_factory=dict)        # ifIndex -> Interfaz
    macs: list = field(default_factory=list)
    vecinos: list = field(default_factory=list)
    arp: list = field(default_factory=list)
    direcciones: list = field(default_factory=list)
    software: list = field(default_factory=list)
    avisos: list = field(default_factory=list)

    def puertos(self):
        return [i for i in self.interfaces.values() if i.es_puerto]


# ---------------------------------------------------------------------------------------------------- utilidades
def texto(valor):
    if valor is None:
        return ''
    if isinstance(valor, bytes):
        return valor.replace(b'\x00', b'').decode('utf-8', errors='replace').strip()
    return str(valor).strip()


def mac(valor):
    """'aa:bb:cc:dd:ee:ff' de 6 bytes o de un texto con una MAC en cualquier formato ('' si no lo es)."""
    if isinstance(valor, (tuple, list)):
        valor = bytes(valor)
    if isinstance(valor, bytes) and len(valor) == 6:
        crudo = valor.hex()
    else:
        crudo = ''.join(c for c in texto(valor).lower() if c in '0123456789abcdef')
    if len(crudo) != 12 or crudo == '0' * 12:
        return ''
    return ':'.join(crudo[i:i + 2] for i in range(0, 12, 2))


def bits(valor, desde=0):
    """Los números cuyo bit está encendido en un mapa de bits de SNMP (el primer bit, el más alto del primer
    byte, es el número `desde`)."""
    salida = []
    for n, byte in enumerate(valor or b''):
        for b in range(8):
            if byte & (0x80 >> b):
                salida.append(desde + n * 8 + b)
    return salida


LISTA_DE_PUERTOS = re.compile(rb'^\d+(?:,\d+)*$')


def _en_texto(*tablas, juniper=False):
    """Si los puertos de las VLANs van en texto, «3,662,4434», en vez de en un mapa de bits: así los dan los Juniper
    con ELS (EX2300/3400/4300, QFX). Todos los valores tienen que tener esa forma y, si no es un Juniper, alguno con
    una coma (un mapa de bits de verdad casi nunca es todo cifras, pero uno de un byte podría serlo)."""
    valores = [v for t in tablas for v in t.values() if v]
    return (bool(valores) and all(isinstance(v, bytes) and LISTA_DE_PUERTOS.match(v) for v in valores)
            and (juniper or any(b',' in v for v in valores)))


def _puertos_de(valor, en_texto, desde=1):
    """Los puertos de una VLAN: de su lista en texto o de su mapa de bits."""
    if en_texto:
        return [int(p) for p in valor.split(b',')] if valor else []
    return bits(valor, desde=desde)


def _por_columna(tabla, columna):
    """De un walk de una tabla entera, {índice: valor} de una columna."""
    return {k[1:]: v for k, v in tabla.items() if k and k[0] == columna}


def _ip_del_indice(partes):
    """La IP que va al final de un índice (tipo, longitud, bytes...) o los 4 últimos números."""
    try:
        if len(partes) >= 6 and partes[0] in (1, 2) and partes[1] in (4, 16) and len(partes) >= 2 + partes[1]:
            return str(ipaddress.ip_address(bytes(partes[2:2 + partes[1]])))
        return str(ipaddress.ip_address(bytes(partes[-4:])))
    except (ValueError, TypeError):
        return ''


def _prefijo_de_la_mascara(mascara):
    """24 de '255.255.255.0' (o de sus 4 bytes); None si no es una máscara."""
    if isinstance(mascara, bytes) and len(mascara) == 4:
        mascara = '.'.join(str(b) for b in mascara)
    try:
        return ipaddress.IPv4Network(f'0.0.0.0/{texto(mascara)}').prefixlen
    except ValueError:
        return None


def _prefijo_del_oid(valor):
    """La longitud que va al final del OID de ipAddressPrefix; None si no apunta a ipAddressPrefixTable (0.0)."""
    valor = texto(valor)
    if not valor.startswith(IP_ADDRESS_PREFIJO):
        return None
    ultimo = valor.rsplit('.', 1)[-1]
    return int(ultimo) if ultimo.isdigit() and int(ultimo) <= 32 else None


def _ipv4_propia(ip):
    """La IP en texto si es una IPv4 del equipo que cuenta (no la de loopback ni 0.0.0.0); '' si no."""
    try:
        ip = ipaddress.IPv4Address(ip)
    except ValueError:
        return ''
    return '' if ip.is_loopback or ip.is_unspecified else str(ip)


def _pon_modos(interfaces, pvid, miembros, etiquetadas):
    """El modo y las VLANs de cada interfaz ({ifIndex: ...}): troncal (con todas sus VLANs) si va etiquetada en
    alguna; si no, de acceso, con su VLAN (PVID) o la única en la que va."""
    for indice in set(pvid) | set(miembros):
        i = interfaces.get(indice)
        if i is None:
            continue
        if etiquetadas.get(indice):
            i.modo, i.vlans, i.vlan_acceso = 'troncal', sorted(set(miembros[indice])), None
        else:
            i.modo, i.vlan_acceso = 'acceso', pvid.get(indice) or (miembros.get(indice) or [None])[0]


SVI = re.compile(r'^(?:vlan(?:if)?|vl|irb)[ .]?(\d{1,4})$', re.IGNORECASE)


def vlan_de_la_interfaz(nombre):
    """El número de VLAN de una interfaz de VLAN (SVI): «Vlan20», «Vl20», «Vlanif20», «vlan.20», «irb.20» o
    «VLAN 20» dan 20. None si el nombre no es el de una SVI."""
    encaja = SVI.match(texto(nombre))
    if not encaja:
        return None
    vlan = int(encaja.group(1))
    return vlan if 1 <= vlan <= 4094 else None


# ---------------------------------------------------------------------------------------------------- lectura
class Lector:
    """Lee un equipo desde una Fuente (cliente.Cliente o cliente.FuenteFija)."""

    def __init__(self, fuente):
        self.f = fuente
        self.avisos = []
        self._puerto_a_if = None
        self.empresa = None             # el número de empresa de su sysObjectID (lo pone sistema())
        self.descripcion = ''           # su sysDescr (también)
        self._interfaces = {}           # las leídas (lo pone interfaces())
        self._puertos_por_nombre = None
        self._bordes_de = None          # la tabla de puertos del bridge de la que son los bordes (_bordes())

    async def lee(self, macs=True, vecinos=True, arp=True, direcciones=True, software=False):
        sistema = await self.sistema()
        interfaces = await self.interfaces()
        lectura = Lectura(sistema, interfaces)
        es_cisco = sistema.objeto.startswith('1.3.6.1.4.1.9.')
        await self.vlans(interfaces, es_cisco)
        if macs:
            lectura.macs = await self.macs(es_cisco)
        if vecinos:
            lectura.vecinos = await self.vecinos(interfaces)
        if arp:
            lectura.arp = await self.arp()
        if direcciones:
            lectura.direcciones = await self.direcciones()
        if software:
            lectura.software = await self.software()
        lectura.avisos = self.avisos
        return lectura

    # ------------------------------------------------------------------ sistema
    async def sistema(self):
        v = await self.f.get(SYS_DESCR, SYS_OBJECT, SYS_UPTIME, SYS_CONTACT, SYS_NAME, SYS_LOCATION, HR_MEMORIA)
        memoria = v.get(HR_MEMORIA)
        s = Sistema(nombre=texto(v.get(SYS_NAME)), descripcion=texto(v.get(SYS_DESCR)), objeto=texto(v.get(SYS_OBJECT)),
                    ubicacion=texto(v.get(SYS_LOCATION)), contacto=texto(v.get(SYS_CONTACT)),
                    activo_desde=v.get(SYS_UPTIME) or 0,
                    memoria_kb=memoria if isinstance(memoria, int) and memoria > 0 else 0)
        partes = s.objeto.split('.')
        if s.objeto.startswith('1.3.6.1.4.1.') and len(partes) > 6 and partes[6].isdigit():
            self.empresa = int(partes[6])
            s.fabricante = FABRICANTES.get(self.empresa, '')
        self.descripcion = s.descripcion
        # el chasis de ENTITY-MIB (clase 3): el primero que tenga nº de serie
        clases = await self.f.walk(ENT_CLASS)
        chasis = sorted(k for k, c in clases.items() if c == 3)
        if chasis:
            series = await self.f.walk(ENT_SERIE)
            elegido = next((k for k in chasis if texto(series.get(k))), chasis[0])
            s.num_serie = texto(series.get(elegido))
            s.modelo = (texto((await self.f.walk(ENT_MODELO)).get(elegido))
                        or texto((await self.f.walk(ENT_DESCR)).get(elegido)))
            s.version = texto((await self.f.walk(ENT_SOFTWARE)).get(elegido))
            s.fabricante = texto((await self.f.walk(ENT_FABRICANTE)).get(elegido)) or s.fabricante
        # lo que ENTITY-MIB y HOST-RESOURCES-MIB han dejado vacío, con lo propio de su fabricante (Fortinet, Palo
        # Alto, Juniper, HPE/Aruba, Extreme): una consulta GET más como mucho (fabricantes.py)
        from .fabricantes import completa
        await completa(self.f, s, self.avisos)
        return s

    # ------------------------------------------------------------------ interfaces
    async def interfaces(self):
        descr, tipos = await self.f.walk(IF_DESCR), await self.f.walk(IF_TYPE)
        nombres, alias = await self.f.walk(IF_NAME), await self.f.walk(IF_ALIAS)
        admin, oper = await self.f.walk(IF_ADMIN), await self.f.walk(IF_OPER)
        alta, baja, macs = await self.f.walk(IF_HIGH_SPEED), await self.f.walk(IF_SPEED), await self.f.walk(IF_MAC)
        salida = {}
        for k in sorted(set(descr) | set(tipos) | set(nombres)):
            if len(k) != 1:
                continue
            i = k[0]
            if admin.get(k) == 2:
                estado = 'deshabilitado'
            elif oper.get(k) == 1:
                estado = 'conectado'
            else:
                estado = 'desconectado'
            velocidad = alta.get(k) or (baja.get(k, 0) // 1_000_000 if baja.get(k) else 0)
            salida[i] = Interfaz(indice=i, nombre=texto(nombres.get(k)) or texto(descr.get(k)), tipo=tipos.get(k, 0),
                                 descripcion=texto(alias.get(k)), estado=estado, velocidad=velocidad,
                                 mac=mac(macs.get(k)))
        self._interfaces, self._puertos_por_nombre = salida, None
        return salida

    async def puerto_a_if(self):
        """Puerto del bridge -> ifIndex (en muchos switches no coinciden)."""
        if self._puerto_a_if is None:
            self._puerto_a_if = {k[0]: v for k, v in (await self.f.walk(PUERTO_A_IF)).items() if len(k) == 1}
        return self._puerto_a_if

    def interfaz_del_puerto(self, puerto, puertos):
        """El ifIndex de un puerto del bridge: el de dot1dBasePortIfIndex o, si ahí no está o es 0, el propio número si
        es una interfaz (hay equipos que dan directamente el ifIndex: los VOSS, que dan 0 en esa tabla o no la dan, la
        agregación de un BOSS, los RouterOS, los Microsens). Pero no si el número cae entre los puertos de la tabla y
        esa interfaz ya es la de otro puerto: es un puerto del bridge que falta en ella, y su interfaz no se sabe (un
        Dell SONiC con el puerto 52 en la interfaz 53 no da el 53). Sin esa tabla, el número tal cual. None si no se
        sabe."""
        indice = puertos.get(puerto)
        if indice:
            return indice
        if not puertos:
            return puerto
        if puerto not in self._interfaces:
            return None
        primero, ultimo, ocupadas = self._bordes(puertos)
        return None if primero is not None and primero <= puerto <= ultimo and puerto in ocupadas else puerto

    def _bordes(self, puertos):
        """De la tabla puerto del bridge -> ifIndex, el primer y el último puerto con interfaz y las interfaces que ya
        son de un puerto (se calcula una vez por tabla: se pregunta por cada MAC)."""
        if self._bordes_de is None or self._bordes_de[0] is not puertos:
            con_interfaz = {p: i for p, i in puertos.items() if i}
            self._bordes_de = (puertos, min(con_interfaz, default=None), max(con_interfaz, default=None),
                               set(con_interfaz.values()))
        return self._bordes_de[1:]

    def fisica(self, indice):
        """La interfaz física de una unidad lógica (ge-0/0/0.0 de Junos, Gi0/1.100 de Cisco): el puerto que se llama
        como ella sin el «.N». La misma interfaz si no es una unidad, si es la de una VLAN (vlan.2 e irb.20 de Junos,
        que no están en ningún puerto) o si no hay ese puerto."""
        interfaz = self._interfaces.get(indice)
        if interfaz is None or interfaz.es_puerto or vlan_de_la_interfaz(interfaz.nombre) is not None:
            return indice
        unidad = UNIDAD.match(interfaz.nombre)
        if unidad is None:
            return indice
        if self._puertos_por_nombre is None:
            self._puertos_por_nombre = {i.nombre: i.indice for i in self._interfaces.values() if i.es_puerto}
        return self._puertos_por_nombre.get(unidad[1], indice)

    # ------------------------------------------------------------------ VLANs
    async def vlans(self, interfaces, es_cisco):
        """Si cada puerto es de acceso o troncal, y sus VLANs. En los Cisco, de VTP; en los demás, de Q-BRIDGE-MIB (con
        la VLAN de cada puerto, PVID, y los puertos de cada VLAN, con o sin etiqueta) y, si esta no dice los puertos de
        cada VLAN, de IEEE8021-Q-BRIDGE-MIB (AOS-CX) o de la MIB del fabricante (RAPID-CITY en los VOSS y BOSS;
        EXTREME-VLAN-MIB en los EXOS de antes de la 16): solo se recorren si hacen falta."""
        if es_cisco and await self._vlans_cisco(interfaces):
            return
        puertos = await self.puerto_a_if()
        pvid = {k[0]: v for k, v in (await self.f.walk(Q_PVID)).items() if len(k) == 1}
        egreso, sin_etiqueta = await self.f.walk(Q_EGRESO), await self.f.walk(Q_SIN_ETIQUETA)
        if egreso:      # el índice de las tablas «Current» lleva delante una marca de tiempo
            egreso = {k[-1]: v for k, v in egreso.items()}
            sin_etiqueta = {k[-1]: v for k, v in sin_etiqueta.items()}
        else:
            egreso = {k[-1]: v for k, v in (await self.f.walk(Q_EGRESO_FIJO)).items()}
            sin_etiqueta = {k[-1]: v for k, v in (await self.f.walk(Q_SIN_ETIQUETA_FIJO)).items()}
        if not egreso:  # la misma tabla con el componente delante en el índice (componente, VLAN)
            egreso = {k[-1]: v for k, v in (await self.f.walk(IEEE_EGRESO)).items() if len(k) == 2}
            if egreso:
                sin_etiqueta = {k[-1]: v for k, v in (await self.f.walk(IEEE_SIN_ETIQUETA)).items() if len(k) == 2}
                if not pvid:
                    pvid = {k[-1]: v for k, v in (await self.f.walk(IEEE_PVID)).items() if len(k) == 2}
        # todo por puerto del bridge
        en_texto = _en_texto(egreso, sin_etiqueta, juniper=self.empresa == JUNIPER)
        miembros, etiquetadas = {}, {}
        for vlan, valor in egreso.items():
            sueltos = set(_puertos_de(sin_etiqueta.get(vlan), en_texto))
            for p in _puertos_de(valor, en_texto):
                miembros.setdefault(p, []).append(vlan)
                if p not in sueltos:
                    etiquetadas.setdefault(p, []).append(vlan)
        # y por interfaz
        de = {p: self.interfaz_del_puerto(p, puertos) for p in set(pvid) | set(miembros)}
        pvid = {de[p]: v for p, v in pvid.items() if de[p] is not None}
        miembros, etiquetadas = ({de[p]: v for p, v in t.items() if de[p] is not None} for t in (miembros, etiquetadas))
        if not miembros:
            if self.empresa in (AVAYA, BOSS) or (self.empresa == EXTREME and not self.es_exos):
                miembros, etiquetadas, propio = await self._vlans_rapid_city()
                pvid = {**propio, **pvid}
            elif self.es_exos:
                miembros, etiquetadas = await self._vlans_extreme()
        _pon_modos(interfaces, pvid, miembros, etiquetadas)

    @property
    def es_exos(self):
        return self.empresa == EXTREME and self.descripcion.startswith('ExtremeXOS')

    async def _vlans_rapid_city(self):
        """Los VOSS y los BOSS: los puertos de cada VLAN, por su ifIndex (rcVlanPortMembers, el bit n es el ifIndex
        n), y si cada puerto etiqueta (rcVlanPortPerformTagging) y su VLAN (rcVlanPortDefaultVlanId).
        ({ifIndex: VLANs}, {ifIndex: VLANs etiquetadas}, {ifIndex: VLAN de acceso})."""
        miembros, etiquetadas = {}, {}
        tabla = await self.f.walk(RC_VLAN_PUERTOS)
        if not tabla:
            return {}, {}, {}
        etiqueta = {k[0]: v for k, v in (await self.f.walk(RC_PUERTO_ETIQUETA)).items() if len(k) == 1}
        propia = {k[0]: v for k, v in (await self.f.walk(RC_PUERTO_VLAN)).items() if len(k) == 1 and v}
        for k, valor in tabla.items():
            if len(k) != 1:
                continue
            for i in bits(valor, desde=0):
                miembros.setdefault(i, []).append(k[0])
                if etiqueta.get(i, 2) != 2:          # 1 todas, 3 solo la suya, 4 todas menos la suya
                    etiquetadas.setdefault(i, []).append(k[0])
        return miembros, etiquetadas, propia

    async def _vlans_extreme(self):
        """Los EXOS de antes de la 16: el número de cada VLAN (extremeVlanIfVlanId) y sus puertos con y sin etiqueta,
        ranura a ranura (el puerto n de la ranura s es el ifIndex 1000·s + n). ({ifIndex: VLANs}, {ifIndex: VLANs
        etiquetadas})."""
        numeros = {k[0]: v for k, v in (await self.f.walk(EXTREME_VLAN_NUMERO)).items() if len(k) == 1}
        miembros, etiquetadas = {}, {}
        if not numeros:
            return miembros, etiquetadas
        for tabla, etiquetada in ((await self.f.walk(EXTREME_ETIQUETADOS), True),
                                  (await self.f.walk(EXTREME_SUELTOS), False)):
            for k, valor in tabla.items():
                if len(k) != 2 or numeros.get(k[0]) not in range(1, 4095):
                    continue
                vlan, ranura = numeros[k[0]], k[1]
                for n in bits(valor, desde=1):
                    i = 1000 * ranura + n
                    if i in self._interfaces:
                        miembros.setdefault(i, []).append(vlan)
                        if etiquetada:
                            etiquetadas.setdefault(i, []).append(vlan)
        return miembros, etiquetadas

    async def _vlans_cisco(self, interfaces):
        acceso = {k[0]: v for k, v in (await self.f.walk(CISCO_VLAN_PUERTO)).items() if len(k) == 1}
        troncal = {k[0]: v for k, v in (await self.f.walk(CISCO_TRONCAL)).items() if len(k) == 1}
        if not acceso and not troncal:
            return False
        for i, vlan in acceso.items():
            if i in interfaces and troncal.get(i) != 1:
                interfaces[i].modo, interfaces[i].vlan_acceso = 'acceso', vlan
        permitidas = [await self.f.walk(o) for o in CISCO_PERMITIDAS]
        for i, estado in troncal.items():
            if estado == 1 and i in interfaces:
                vlans = []
                for n, tabla in enumerate(permitidas):
                    vlans += bits(tabla.get((i,)), desde=n * 1024)
                interfaces[i].modo, interfaces[i].vlan_acceso = 'troncal', None
                interfaces[i].vlans = [v for v in vlans if 1 <= v <= 4094 and v not in VLANS_RESERVADAS]
        return True

    # ------------------------------------------------------------------ tabla de MACs
    async def macs(self, es_cisco):
        salida = await self._macs_qbridge()
        if salida:
            return salida
        vlans = []
        if es_cisco and hasattr(self.f, 'en_vlan'):
            vlans = sorted(k[-1] for k, estado in (await self.f.walk(CISCO_VLANS)).items()
                           if estado == 1 and k[-1] not in VLANS_RESERVADAS)
        if vlans:
            # los Cisco separan la tabla por VLAN y, sin decir cuál, solo dan la de la 1: una lectura por VLAN
            # (comunidad@vlan o contexto vlan-N), la 1 incluida, aunque la de por defecto ya traiga MACs
            fallos = {}
            for vlan in vlans:
                try:
                    salida += await self._macs_bridge(self.f.en_vlan(vlan), vlan)
                except Exception as e:      # noqa: BLE001  una VLAN sin acceso no tira las demás
                    fallos[vlan] = e
            if salida or 0 < len(fallos) < len(vlans):
                self.avisos += [f'VLAN {v}: no se ha podido leer su tabla de MACs ({e})' for v, e in fallos.items()]
                return salida
            defecto = await self._macs_bridge(self.f, None)
            if fallos:      # ninguna se deja leer por VLAN (p. ej. un usuario v3 sin acceso a los contextos vlan-N)
                self.avisos.append(f'No se ha podido leer la tabla de MACs por VLAN ({fallos[vlans[0]]}): sale solo la '
                                   'de la VLAN por defecto, sin saber de qué VLAN es cada MAC.')
            elif defecto:   # todas vacías, sin error: lo mismo, si el equipo no deja ver esos contextos
                self.avisos.append('Ninguna VLAN ha dado su tabla de MACs (¿el usuario de SNMP v3 no tiene acceso a '
                                   'los contextos vlan-N?): sale solo la de la VLAN por defecto, sin saber de qué VLAN '
                                   'es cada MAC.')
            return defecto
        return await self._macs_bridge(self.f, None)

    async def _macs_qbridge(self):
        puertos_fdb, estados = await self.f.walk(QFDB_PUERTO), await self.f.walk(QFDB_ESTADO)
        if not puertos_fdb:
            return []
        puertos = await self.puerto_a_if()
        # la base de datos de MACs de cada VLAN (casi siempre es el mismo número, pero no en todos)
        vlan_de = {fdb: k[-1] for k, fdb in (await self.f.walk(Q_VLAN_FDB)).items()}
        if self.empresa == JUNIPER and any(k[0] > 4094 and k[0] not in vlan_de for k in puertos_fdb):
            vlan_de = {**(await self._fdb_juniper()), **vlan_de}
        filas = []
        for k, puerto in puertos_fdb.items():
            if len(k) != 7 or estados.get(k, 3) != 3 or not puerto:       # 3 = aprendida
                continue
            m = mac(k[1:])
            vlan = vlan_de.get(k[0], k[0])
            if m:
                filas.append((m, puerto, vlan if 1 <= vlan <= 4094 else None))
        return await self._vistas(filas, puertos)

    async def _vistas(self, filas, puertos):
        """Las MacVista de las filas (MAC, puerto de la tabla de MACs, VLAN): cada una en la interfaz de su puerto o,
        si es el de un MLT de un VOSS que no es un puerto, en el primero de sus puertos conectados."""
        mlt = await self._puertos_de_los_mlt([p for _, p, _ in filas], puertos)
        return [MacVista(m, mlt[p] if p in mlt else self.fisica(self.interfaz_del_puerto(p, puertos)), vlan)
                for m, p, vlan in filas]

    def _es_puerto(self, indice):
        interfaz = self._interfaces.get(indice)
        return interfaz is not None and interfaz.es_puerto

    async def _puertos_de_los_mlt(self, numeros, puertos):
        """Los VOSS (y los BOSS) dan en su tabla de MACs lo aprendido por un MLT (un agregado) con el ifIndex del MLT
        (6144 en el VSP 8608 de la grabación), que no siempre está entre sus interfaces: esas MACs se quedarían sin
        puerto. RC-MLT-MIB dice de cada MLT su ifIndex «lógico» (rcMltIfIndex) y sus puertos (rcMltPortMembers, un
        PortSet: el bit n es el ifIndex n, como rcVlanPortMembers). Como con los agregados de los demás fabricantes
        (Po1, ae0, Trk1, lag1), si el MLT es un puerto entre sus interfaces, en él (eso ya lo hace
        interfaz_del_puerto); si no, en el primero de sus puertos conectados (el de ifIndex más bajo; si no hay
        ninguno conectado, el primero de todos), y la lectura lo dice en un aviso. {número de la tabla de MACs:
        ifIndex}, solo de los que van a un MLT; vacío si no es un VOSS o un BOSS, si todas tienen ya su puerto o si el
        equipo no da rcMltTable (entonces van sin puerto). Solo se recorre si hace falta."""
        if not (self.empresa in (AVAYA, BOSS) or (self.empresa == EXTREME and not self.es_exos)):
            return {}
        # el ifIndex de cada número que no es un puerto (sin interfaz en dot1dBasePortIfIndex: el propio número)
        sueltos = {}
        for p in set(numeros):
            indice = self.interfaz_del_puerto(p, puertos)
            if not self._es_puerto(indice):
                sueltos[p] = p if indice is None else indice
        if not sueltos:
            return {}
        indices = {v: k[0] for k, v in (await self.f.walk(RC_MLT_INDICE)).items()
                   if len(k) == 1 and isinstance(v, int) and v > 0}
        if not set(sueltos.values()) & set(indices):
            return {}
        miembros = {k[0]: v for k, v in (await self.f.walk(RC_MLT_PUERTOS)).items() if len(k) == 1}
        cuantas, macs, salida = Counter(numeros), Counter(), {}
        for p, indice in sueltos.items():
            if indice in indices:
                macs[indice] += cuantas[p]
        for indice in sorted(macs):
            mlt = indices[indice]
            suyas = 'su MAC va' if macs[indice] == 1 else f'sus {macs[indice]} MACs van'
            suyos = sorted(i for i in bits(miembros.get(mlt), desde=0) if self._es_puerto(i))
            if not suyos:
                self.avisos.append(f'MLT {mlt} (ifIndex {indice}): no es un puerto del switch y no dice sus puertos '
                                   f'(rcMltPortMembers): {suyas} sin puerto.')
                continue
            # rcMltPortMembers es lo configurado: también los puertos caídos (un MLT tiene varios para seguir si cae
            # alguno). El primero de los conectados y, si no hay ninguno, el primero
            conectados = [i for i in suyos if self._interfaces[i].estado == 'conectado']
            destino = (conectados or suyos)[0]
            for p, i in sueltos.items():
                if i == indice:
                    salida[p] = destino
            # entre comillas: hay nombres con comas («Slot 6, Port 1» en los VSP 9000)
            nombres = ', '.join(f'«{self._interfaces[i].nombre}»' for i in suyos)
            cual = (f'el primero de sus puertos conectados (sus puertos: {nombres})' if conectados else
                    f'el primero de sus puertos (ninguno conectado; sus puertos: {nombres})')
            self.avisos.append(f'MLT {mlt} (ifIndex {indice}) no es un puerto del switch: {suyas} en '
                               f'«{self._interfaces[destino].nombre}», {cual}.')
        return salida

    async def _fdb_juniper(self):
        """{base de datos de MACs: VLAN} de los Juniper con ELS, que no dan dot1qVlanFdbId: de JUNIPER-L2ALD-MIB, la
        base de datos (jnxL2aldVlanFdbId) y el número (jnxL2aldVlanTag) de cada VLAN interna. Si el equipo no da su base
        de datos, la que se ve en ellos: el número interno por 65536."""
        numeros = {k[0]: v for k, v in (await self.f.walk(JNX_VLAN_NUMERO)).items() if len(k) == 1}
        if not numeros:
            return {}
        fdbs = {k[0]: v for k, v in (await self.f.walk(JNX_VLAN_FDB)).items() if len(k) == 1 and v}
        return {fdbs.get(interna, interna << 16): vlan for interna, vlan in numeros.items()}

    async def _macs_bridge(self, fuente, vlan):
        puertos_fdb, estados = await fuente.walk(FDB_PUERTO), await fuente.walk(FDB_ESTADO)
        if not puertos_fdb:
            return []
        if fuente is self.f:
            puertos = await self.puerto_a_if()
        else:       # en otra VLAN, la correspondencia puerto -> interfaz se lee en esa VLAN
            puertos = {k[0]: v for k, v in (await fuente.walk(PUERTO_A_IF)).items() if len(k) == 1}
        filas = []
        for k, puerto in puertos_fdb.items():
            direccion = k[1:] if len(k) == 7 and k[0] == 6 else k      # los AOS-CX 10.04 ponen delante su longitud
            if len(direccion) != 6 or estados.get(k, 3) != 3 or not puerto:
                continue
            m = mac(direccion)
            if m:
                filas.append((m, puerto, vlan))
        return await self._vistas(filas, puertos)

    # ------------------------------------------------------------------ vecinos
    async def vecinos(self, interfaces):
        return await self._lldp(interfaces) + await self._cdp(interfaces)

    async def _interfaz_lldp(self, interfaces, numero, locales):
        """El ifIndex de un puerto local de LLDP: por su nombre o MAC o, si no, por su número (que unos equipos
        dan como ifIndex y otros como puerto del bridge). Si es una unidad lógica (ge-0/0/0.0 de los Juniper sin ELS
        y los SRX), su puerto físico (ge-0/0/0)."""
        return self.fisica(await self._interfaz_lldp_tal_cual(interfaces, numero, locales))

    async def _interfaz_lldp_tal_cual(self, interfaces, numero, locales):
        subtipo, ident = locales.get('subtipo', {}).get((numero,)), locales.get('id', {}).get((numero,))
        descripcion = texto(locales.get('descr', {}).get((numero,)))
        if subtipo == 3:
            m = mac(ident)
            encontradas = [i.indice for i in interfaces.values() if m and i.mac == m]
            if len(encontradas) == 1:
                return encontradas[0]
        nombre = texto(ident)
        for valor in (nombre, descripcion):
            if valor:
                for i in interfaces.values():
                    if valor in (i.nombre, i.descripcion):
                        return i.indice
        puertos = await self.puerto_a_if()
        if numero in puertos and puertos[numero] in interfaces:
            return puertos[numero]
        return numero if numero in interfaces else None

    async def _lldp(self, interfaces):
        remotos = await self.f.walk(LLDP_REMOTO)
        if not remotos:
            return []
        local = await self.f.walk(LLDP_LOCAL)
        locales = {'subtipo': _por_columna(local, 2), 'id': _por_columna(local, 3), 'descr': _por_columna(local, 4)}
        ips = {}
        for k in (await self.f.walk(LLDP_DIRECCION)):
            # índice: marca de tiempo, puerto local, índice del vecino, tipo de dirección, longitud, dirección...
            if len(k) >= 5:
                ip = _ip_del_indice(k[3:])
                if ip:
                    ips.setdefault(k[1:3], ip)
        columnas = {n: _por_columna(remotos, n) for n in (4, 5, 6, 7, 8, 9)}
        salida = []
        for k in sorted(columnas[5] or columnas[9]):
            if len(k) != 3:
                continue
            numero = k[1]
            chasis = columnas[5].get(k)
            puerto = columnas[7].get(k)
            salida.append(Vecino(
                interfaz=await self._interfaz_lldp(interfaces, numero, locales), protocolo='LLDP',
                nombre=texto(columnas[9].get(k)),
                chasis=(mac(chasis) if columnas[4].get(k) == 4 else texto(chasis)) if chasis is not None else '',
                puerto=(mac(puerto) if columnas[6].get(k) == 3 else texto(puerto)) if puerto is not None else '',
                descripcion_puerto=texto(columnas[8].get(k)), ip=ips.get(k[1:3], '')))
        return salida

    async def _cdp(self, interfaces):
        tabla = await self.f.walk(CDP)
        if not tabla:
            return []
        direcciones, nombres = _por_columna(tabla, 4), _por_columna(tabla, 6)
        puertos, plataformas, tipos = _por_columna(tabla, 7), _por_columna(tabla, 8), _por_columna(tabla, 3)
        salida = []
        for k in sorted(nombres):
            if len(k) != 2:
                continue
            ip = ''
            d = direcciones.get(k)
            if isinstance(d, bytes) and len(d) == 4 and tipos.get(k, 1) == 1:
                ip = str(ipaddress.ip_address(d))
            salida.append(Vecino(interfaz=k[0] if k[0] in interfaces else None, protocolo='CDP',
                                 nombre=texto(nombres.get(k)), puerto=texto(puertos.get(k)), ip=ip,
                                 plataforma=texto(plataformas.get(k))))
        return salida

    # ------------------------------------------------------------------ ARP
    async def arp(self):
        salida, vistas = [], set()
        tabla = await self.f.walk(ARP_NUEVA)
        macs, tipos = _por_columna(tabla, 4), _por_columna(tabla, 6)      # PhysAddress, Type
        for k, valor in macs.items():
            # índice: ifIndex, tipo de dirección (1 = IPv4), longitud, dirección
            if len(k) < 3 or k[1] != 1 or tipos.get(k) == 2:          # 2 = no válida
                continue
            ip, m = _ip_del_indice(k[1:]), mac(valor)
            if ip and m and ip not in vistas:
                vistas.add(ip)
                salida.append(EntradaArp(ip, m, k[0]))
        if not salida:
            tabla = await self.f.walk(ARP_VIEJA)
            macs, tipos = _por_columna(tabla, 2), _por_columna(tabla, 4)
            for k, valor in macs.items():
                if len(k) != 5 or tipos.get(k) == 2:
                    continue
                ip, m = _ip_del_indice(k[1:]), mac(valor)
                if ip and m and ip not in vistas:
                    vistas.add(ip)
                    salida.append(EntradaArp(ip, m, k[0]))
        return salida

    # ------------------------------------------------------------------ direcciones del equipo
    async def direcciones(self):
        """Las IPv4 del propio equipo: de ipAddrTable (la de siempre) o, si no la tiene, de ipAddressTable."""
        salida, vistas = [], set()
        tabla = await self.f.walk(IP_ADDR)
        indices, mascaras = _por_columna(tabla, 2), _por_columna(tabla, 3)
        for k in sorted(set(_por_columna(tabla, 1)) | set(indices)):
            ip = _ipv4_propia('.'.join(str(n) for n in k)) if len(k) == 4 else ''
            if ip and ip not in vistas:
                vistas.add(ip)
                interfaz = indices.get(k)
                salida.append(DireccionPropia(ip, _prefijo_de_la_mascara(mascaras.get(k)),
                                              interfaz if isinstance(interfaz, int) and interfaz else None))
        if salida:
            return salida
        tabla = await self.f.walk(IP_ADDRESS)
        indices, tipos, prefijos = _por_columna(tabla, 3), _por_columna(tabla, 4), _por_columna(tabla, 5)
        for k in sorted(set(indices) | set(tipos) | set(prefijos)):
            # índice: tipo de dirección (1 = IPv4), longitud (4) y la dirección; tipo 1 = unicast
            if len(k) != 6 or k[:2] != (1, 4) or tipos.get(k, 1) != 1:
                continue
            ip = _ipv4_propia('.'.join(str(n) for n in k[2:]))
            if ip and ip not in vistas:
                vistas.add(ip)
                interfaz = indices.get(k)
                salida.append(DireccionPropia(ip, _prefijo_del_oid(prefijos.get(k)),
                                              interfaz if isinstance(interfaz, int) and interfaz else None))
        return salida

    # ------------------------------------------------------------------ software instalado
    async def software(self):
        """hrSWInstalledTable sin el sistema operativo ni los controladores; cada nombre, una vez."""
        tabla = await self.f.walk(HR_SOFTWARE)
        nombres, tipos = _por_columna(tabla, 2), _por_columna(tabla, 4)
        salida, vistos = [], set()
        for k in sorted(nombres):
            nombre, tipo = texto(nombres[k]), tipos.get(k, 1)
            tipo = tipo if isinstance(tipo, int) else 1
            if nombre and tipo not in SOFTWARE_QUE_NO and nombre not in vistos:
                vistos.add(nombre)
                salida.append(SoftwareLeido(nombre, tipo))
        return salida


async def lee(fuente, **partes):
    """Lee un equipo entero (ver Lector.lee)."""
    return await Lector(fuente).lee(**partes)
