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
  la de una interfaz que no es un puerto (la VLAN de un FortiGate), con el puerto que el equipo dice que tiene debajo
  (IF-MIB, ifStackTable) si es uno solo y no hay nada más, y la VLAN si su nombre la dice y nada la contradice;
- direcciones: las IPs del propio equipo con su prefijo y su interfaz (IP-MIB), solo IPv4;
- enruta: si el equipo enruta (IP-MIB, ipForwarding: 1 sí, 2 no; None si no lo dice), con el sistema: solo las
  direcciones de los que enrutan cuentan para la puerta de enlace de los segmentos (red/snmp.py);
- software: lo instalado según HOST-RESOURCES-MIB (servidores y algunos equipos), sin el sistema operativo ni los
  controladores; y en el sistema, la memoria (hrMemorySize).

Todo con OIDs numéricos (sin cargar MIBs). Si un equipo no tiene una tabla, esa parte sale vacía. Solo se lee: GET,
GETNEXT y GETBULK (cliente.py), nunca se escribe nada en el equipo.

Un valor que no es lo que dice su MIB (un número que llega como texto o con un tamaño imposible, una MAC corta, una
VLAN 0, un texto que no es UTF-8) nunca tira la lectura del equipo: se salta ese valor, o esa fila, y el resto se lee
(entero(), texto(), mac()). Nunca se queda un valor equivocado: lo que no se entiende sale vacío (sin velocidad, sin
VLAN, sin MAC). Lo que no se puede saltar sin cambiar lo que dicen los demás (los puertos de una VLAN en un mapa de bits
que no son bytes: un puerto que no estuviera en ella parecería de acceso en otra; si un puerto etiqueta o es troncal)
hace fallar su parte (bits(), Lector.vlans()). Y si algo que da el equipo hace fallar una parte (las VLANs, la tabla de
MACs, los vecinos, la tabla ARP...), esa parte sale vacía con un aviso y las demás se leen (Lector._parte).

Un error de SNMP (no responde, rechaza las credenciales, un genErr: cliente.ErrorSNMP) es de todo el equipo, salvo en
las tablas que solo afinan lo leído (ifStackTable, el puerto de debajo de la ARP de una VLAN; rcMltTable, el de las
MACs de un MLT): sin ellas, lo leído va como si el equipo no las diera, con un aviso (Lector._opcional).
"""
import codecs
import ipaddress
import re
from collections import Counter
from dataclasses import dataclass, field

from .cliente import NO_RESPONDE, ErrorSNMP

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
# los avisos de un MLT que no es un puerto empiezan así: en la línea de la lectura periódica van detrás de los demás
# (ronda.Equipo._avisos)
AVISO_MLT = 'MLT '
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
# IF-MIB, ifStackStatus: índice = la interfaz de arriba y la de abajo (una VLAN y su puerto); 1 = active
IF_STACK = '1.3.6.1.2.1.31.1.2.1.3'

IP_FORWARDING = '1.3.6.1.2.1.4.1.0'                       # ipForwarding: 1 = enruta, 2 = no (IP-MIB)
ENRUTA = {1: True, 2: False}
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
AGREGADO = re.compile(r'^(?:po|port-channel|trk)\s*[0-9]+$', re.IGNORECASE)
TIPOS_AGREGADO = {53, 54}
# la unidad lógica de un puerto (ge-0/0/0.0 en Junos, Gi0/1.100 en Cisco): lo de antes del punto
UNIDAD = re.compile(r'^(.+)\.[0-9]+$')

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

# los topes de lo que da el equipo: más es un valor que no es de verdad
INDICE_MAXIMO = 2 ** 31 - 1         # ifIndex y puerto del bridge (InterfaceIndex: 1..2147483647)
TOPE_IF_SPEED = 2 ** 32 - 1         # ifSpeed con este valor quiere decir «más de lo que cabe»: no es la velocidad
VELOCIDAD_MAXIMA = 10_000_000       # Mb/s (10 Tb/s): ifHighSpeed de más no es la de un puerto de verdad
TIEMPO_MAXIMO = 2 ** 32 - 1         # sysUpTime (TimeTicks)
MEMORIA_MAXIMA = 2 ** 40            # KB (1 PB)
# lo que cabe del nombre de un puerto en el inventario: el max_length de PuertoRed.puerto (como_se_guarda; lo
# comprueba conexiones.tests_snmp)
LARGO_PUERTO = 100
# lo que hace fallar una parte de la lectura por un valor del equipo que no se esperaba (Lector._parte): no los de la
# red ni los del cliente (ErrorSNMP, OSError), que siguen siendo un error del equipo entero (salvo en una tabla que solo
# afina lo leído: Lector._opcional)
VALOR_RARO = (TypeError, ValueError, ArithmeticError, AttributeError, KeyError, IndexError)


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
    # el equipo da para el puerto una VLAN que no lo es (un PVID 0 o 4095) y nada más dice de él: su modo no se sabe
    sin_vlan: bool = False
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
    # el puerto físico, si el equipo lo dice (la API de un PAN-OS) o, por SNMP, el de debajo de su interfaz cuando no
    # es un puerto (ifStackTable: Lector.arp)
    puerto: str = ''
    # la de esa interfaz, si es una VLAN que dice su número en el nombre (vlan20) y nada la contradice (_vlan_sobre)
    vlan: int | None = None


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
    # si el equipo enruta (ipForwarding; por la API de un cortafuegos, sí): None si no lo dice
    enruta: bool | None = None

    def puertos(self):
        return [i for i in self.interfaces.values() if i.es_puerto]


# ---------------------------------------------------------------------------------------------------- utilidades
# los caracteres de control (los de C0, salvo el tabulador y los saltos de línea, y los de C1): no son de un nombre ni
# de una descripción, y alguno no cabe en la base de datos (el NUL) ni en un Excel
CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]')
CIFRAS = re.compile(r'^[0-9]{1,20}$', re.ASCII)
# un carácter de UTF-8 de más de un byte: el texto que lo tiene está en UTF-8 aunque algún otro byte no lo esté
UTF8_LARGO = re.compile(rb'[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|[\xf0-\xf4][\x80-\xbf]{3}')
# el primer byte en UTF-8 de las letras con tilde, la ñ, «º», «ª», «¿» (C2 y C3) o «€», «–», «“» (E2): solo, al
# final del texto, es media letra; en Latin-1 serían «Â», «Ã» y «â», que no acaban una palabra en español
MEDIA_LETRA = (b'\xc2', b'\xc3', b'\xe2')

# cada byte que no es de UTF-8 en un texto que se lee en UTF-8, en cp1252 (los que no tiene, de control en Latin-1,
# fuera): solo ese byte; el resto del texto sigue en UTF-8
codecs.register_error('inventario.cp1252',
                      lambda error: (error.object[error.start:error.end].decode('cp1252', 'ignore'), error.end))


def decodifica(valor):
    """El texto de unos bytes del equipo, sin los caracteres de control. Nunca falla.

    En UTF-8, y cada byte que no lo es (un equipo que escribe en Latin-1 o en la página de códigos de Windows:
    «Almacén» como b'Almac\\xe9n') en cp1252, solo él: una «º» en Latin-1 en una descripción en UTF-8 no cambia las
    tildes de lo demás. La media letra del final de un texto que el equipo corta por bytes (un ifAlias tiene como mucho
    64), fuera: los bytes del final que empiezan un carácter de UTF-8 y no lo acaban, si son más de uno, si el texto
    tiene otros caracteres de UTF-8 o si es el primero de una letra con tilde (MEDIA_LETRA). Si no, es una letra de
    Latin-1 al final («Café», b'Caf\\xe9')."""
    valor = bytes(valor).replace(b'\x00', b'')      # el NUL de detrás de un texto cortado no deja ver el corte
    lector = codecs.getincrementaldecoder('utf-8')('inventario.cp1252')
    leido = lector.decode(valor, final=False)       # sin acabar: lo que empieza un carácter al final se queda en él
    final = lector.getstate()[0]
    if final and len(final) == 1 and final not in MEDIA_LETRA and not UTF8_LARGO.search(valor[:-1]):
        leido += final.decode('cp1252', 'ignore')
    return CONTROL.sub('', leido)


def texto(valor):
    """El texto de un valor del equipo, sin espacios alrededor ni caracteres de control ('' si no hay)."""
    if valor is None:
        return ''
    if isinstance(valor, (bytes, bytearray)):
        return decodifica(bytes(valor)).strip()
    return CONTROL.sub('', str(valor)).strip()


def como_se_guarda(nombre):
    """El nombre de un puerto como lo guarda el inventario y como se busca en Puertos: sin espacios de más (entre
    palabras, uno; un salto de línea o un tabulador también es un espacio) y cortado a LARGO_PUERTO. Lo mismo que
    conexiones.snmp.nombre_de_puerto, que no se puede usar aquí (es de Django): lo comprueba conexiones.tests_snmp."""
    return ' '.join(str(nombre or '').split())[:LARGO_PUERTO].strip()


def entero(valor, minimo=None, maximo=None):
    """El número que da el equipo, si lo es (un entero, o un texto que solo son cifras, como lo da un equipo que manda
    un número como texto) y está entre minimo y maximo, si se dicen. None si no: unos bytes que no son cifras, un
    número negativo donde no cabe, uno demasiado grande para ser de verdad... El que lo usa se salta ese valor."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (bytes, bytearray, str)):
        valor = texto(valor)
        if not CIFRAS.match(valor):
            return None
        valor = int(valor)
    if not isinstance(valor, int):
        return None
    if (minimo is not None and valor < minimo) or (maximo is not None and valor > maximo):
        return None
    return valor


def indice_valido(valor):
    """Un ifIndex o un puerto del bridge que da el equipo (de 1 a INDICE_MAXIMO); None si no lo es (0 es «ninguno»)."""
    return entero(valor, 1, INDICE_MAXIMO)


def vlan_valida(valor):
    """El número de VLAN si lo es: un entero de 1 a 4094 (0 y 4095 son reservadas; lo demás no es una VLAN)."""
    return entero(valor, 1, 4094)


def velocidad(alta, baja):
    """La velocidad en Mb/s de ifHighSpeed (alta, en Mb/s) o, si no la da (o da 0 o algo que no es), de ifSpeed (baja,
    en b/s). 0 si no se sabe: ninguna es un número, o la que da no es de verdad (ifSpeed 4294967295 quiere decir «más
    de lo que cabe», y más de VELOCIDAD_MAXIMA no es la de un puerto)."""
    alta = entero(alta, 1, VELOCIDAD_MAXIMA)
    if alta:
        return alta
    baja = entero(baja, 1, TOPE_IF_SPEED - 1)
    return baja // 1_000_000 if baja else 0


# una MAC en texto: «02:aa:...», «02-aa-...» o «2:a:...»; «02aa.bbcc.ddee» o «02aabbccddee»; «02 aa bb cc dd ee»
MAC_TEXTO = re.compile(r'^(?:[0-9a-f]{1,2}([:-])(?:[0-9a-f]{1,2}\1){4}[0-9a-f]{1,2}'
                       r'|[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}|[0-9a-f]{12}'
                       r'|(?:[0-9a-f]{2} ){5}[0-9a-f]{2})$')


def mac(valor):
    """'aa:bb:cc:dd:ee:ff' de 6 bytes (o 6 números de 0 a 255, los de un índice) o de un texto con una MAC en uno de sus
    formatos («02-AA-BB-CC-DD-EE», «02aa.bbcc.ddee», «02aabbccddee», «2:aa:bb:c:d:e»). '' si no lo es: una MAC corta o
    larga, unos bytes que no son ni 6 ni un texto, un número de más de 255 en el índice o la de todo ceros."""
    if isinstance(valor, (tuple, list)):
        numeros = [entero(n, 0, 255) for n in valor]
        if len(numeros) != 6 or None in numeros:
            return ''
        valor = bytes(numeros)
    if isinstance(valor, (bytes, bytearray)) and len(valor) == 6:
        partes = [f'{b:02x}' for b in valor]
    else:
        if isinstance(valor, (bytes, bytearray)):
            try:
                valor = bytes(valor).decode('ascii')
            except UnicodeDecodeError:
                return ''
        crudo = texto(valor).lower() if isinstance(valor, str) else ''
        if not MAC_TEXTO.match(crudo):
            return ''
        separadas = re.split(r'[:\- ]', crudo)
        if len(separadas) == 6:
            partes = [p.zfill(2) for p in separadas]
        else:               # «02aa.bbcc.ddee» o «02aabbccddee»
            crudo = crudo.replace('.', '')
            partes = [crudo[i:i + 2] for i in range(0, 12, 2)]
    if partes == ['00'] * 6:
        return ''
    return ':'.join(partes)


def bits(valor, desde=0):
    """Los números cuyo bit está encendido en un mapa de bits de SNMP (el primer bit, el más alto del primer
    byte, es el número `desde`); ninguno si no lo hay (None). Un valor que no son bytes (un número, un texto) no es un
    mapa de bits, y no se puede saltar como si no tuviera ninguno (los puertos de una VLAN: uno que no está en ella
    parecería de acceso en otra): ValueError, y su parte de la lectura sale vacía con un aviso (Lector._parte)."""
    if valor is None:
        return []
    if not isinstance(valor, (bytes, bytearray)):
        raise ValueError(f'un mapa de bits que no son bytes ({valor.__class__.__name__})')
    salida = []
    for n, byte in enumerate(valor):
        for b in range(8):
            if byte & (0x80 >> b):
                salida.append(desde + n * 8 + b)
    return salida


LISTA_DE_PUERTOS = re.compile(rb'^[0-9]+(?:,[0-9]+)*$')


def _en_texto(*tablas, juniper=False):
    """Si los puertos de las VLANs van en texto, «3,662,4434», en vez de en un mapa de bits: así los dan los Juniper
    con ELS (EX2300/3400/4300, QFX). Todos los valores tienen que tener esa forma y, si no es un Juniper, alguno con
    una coma (un mapa de bits de verdad casi nunca es todo cifras, pero uno de un byte podría serlo)."""
    valores = [v for t in tablas for v in t.values() if v]
    return (bool(valores) and all(isinstance(v, bytes) and LISTA_DE_PUERTOS.match(v) for v in valores)
            and (juniper or any(b',' in v for v in valores)))


def _puertos_de(valor, en_texto, desde=1):
    """Los puertos de una VLAN: de su lista en texto o de su mapa de bits (lo que no son bytes, ValueError: bits())."""
    if en_texto and isinstance(valor, bytes):
        return [int(p) for p in valor.split(b',')] if valor else []
    return bits(valor, desde=desde)


def _numeros(tabla, largo=1):
    """De un walk de una columna con un índice de `largo` números, {el último número del índice: valor} de los valores
    que son números (entero()): lo que no lo es no se sabe, y se salta."""
    salida = {}
    for k, v in tabla.items():
        if len(k) == largo and entero(v) is not None:
            salida[k[-1]] = entero(v)
    return salida


def _puertos_del_bridge(tabla):
    """{puerto del bridge: ifIndex} de dot1dBasePortIfIndex, con el 0 de los que dicen que no tienen interfaz y None en
    los que dan algo que no es un número de interfaz (un texto, uno negativo, uno enorme): de esos, la interfaz no se
    sabe, y no se toma su número por ella (Lector.interfaz_del_puerto)."""
    return {k[0]: entero(v, 0, INDICE_MAXIMO) for k, v in tabla.items() if len(k) == 1}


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
    """24 de '255.255.255.0' (o de sus 4 bytes); None si no es una máscara (tampoco un número suelto)."""
    if isinstance(mascara, bytes) and len(mascara) == 4:
        mascara = '.'.join(str(b) for b in mascara)
    if not isinstance(mascara, (str, bytes)):
        return None
    try:
        return ipaddress.IPv4Network(f'0.0.0.0/{texto(mascara)}').prefixlen
    except ValueError:
        return None


def _prefijo_del_oid(valor):
    """La longitud que va al final del OID de ipAddressPrefix; None si no apunta a ipAddressPrefixTable (0.0)."""
    valor = texto(valor)
    if not valor.startswith(IP_ADDRESS_PREFIJO):
        return None
    return entero(valor.rsplit('.', 1)[-1], 0, 32)


def _ipv4_propia(ip):
    """La IP en texto si es una IPv4 del equipo que cuenta (no la de loopback ni 0.0.0.0); '' si no."""
    try:
        ip = ipaddress.IPv4Address(ip)
    except ValueError:
        return ''
    return '' if ip.is_loopback or ip.is_unspecified else str(ip)


def _pon_modos(interfaces, pvid, miembros, etiquetadas):
    """El modo y las VLANs de cada interfaz ({ifIndex: ...}; las VLANs de miembros y etiquetadas, ya de 1 a 4094):
    troncal (con todas sus VLANs) si va etiquetada en alguna; si no, de acceso, con su VLAN (PVID) o la primera en la
    que va sin etiqueta. Un PVID que no es una VLAN (0, 4095...) no dice nada: si la interfaz no va en ninguna VLAN, su
    modo no se sabe (sin_vlan), no es «de acceso»."""
    for indice in set(pvid) | set(miembros):
        i = interfaces.get(indice)
        if i is None:
            continue
        vlan = vlan_valida(pvid.get(indice))
        if etiquetadas.get(indice):
            i.modo, i.vlans, i.vlan_acceso = 'troncal', sorted(set(miembros[indice])), None
        elif vlan or miembros.get(indice):
            i.modo, i.vlan_acceso = 'acceso', vlan or miembros[indice][0]
        else:
            i.sin_vlan = True


SVI = re.compile(r'^(?:vlan(?:if)?|vl|irb)[ .]?([0-9]{1,4})$', re.IGNORECASE)


def vlan_de_la_interfaz(nombre):
    """El número de VLAN de una interfaz de VLAN (SVI): «Vlan20», «Vl20», «Vlanif20», «vlan.20», «irb.20» o
    «VLAN 20» dan 20. None si el nombre no es el de una SVI."""
    encaja = SVI.match(texto(nombre))
    if not encaja:
        return None
    vlan = int(encaja.group(1))
    return vlan if 1 <= vlan <= 4094 else None


def _vlan_sobre(vlan_de, puerto, en_la_tabla=()):
    """La VLAN de lo que se ve por una interfaz de VLAN (vlan_de, su nombre: vlan_de_la_interfaz) en el puerto de
    debajo. El nombre lo escribe quien la configura («VLAN2» puede no ser la 2): vale si nada de lo que dice el equipo
    lo contradice. Si dice las VLANs de ese puerto, tiene que ir en ella; si su tabla de MACs ve esa MAC en ese puerto
    (en_la_tabla: sus VLANs), tiene que ser en ella. Si no dice nada de eso (un FortiGate), la del nombre."""
    vlan = vlan_de_la_interfaz(vlan_de)
    if vlan is None:
        return None
    if puerto.modo and vlan != puerto.vlan_acceso and vlan not in puerto.vlans:
        return None
    return None if en_la_tabla and vlan not in en_la_tabla else vlan


def _sin_puerto(interfaz):
    """¿Una interfaz leída que no es un puerto (una VLAN, un túnel), con nombre?"""
    return interfaz is not None and not interfaz.es_puerto and bool(interfaz.nombre)


def _puertos_debajo(indice, abajo, interfaces):
    """Los ifIndex de los primeros puertos debajo de una interfaz (abajo = {la de arriba: {las de abajo}}, de
    ifStackTable): de una VLAN sobre un agregado, el agregado (es un puerto), no sus miembros. Las de en medio que no
    son puertos se cruzan; una tabla con un ciclo no da vueltas. Si una rama acaba en algo que no es un puerto (una
    interfaz sin nada debajo que no es un puerto, como el lado del cable de un bridge de un CMTS, o una que no está
    entre las leídas), por ahí hay equipos que no se ven por ningún puerto: ninguno (lo de debajo no se sabe)."""
    puertos, vistas, pendientes = set(), {indice}, list(abajo.get(indice, ()))
    while pendientes:
        n = pendientes.pop()
        if n in vistas:
            continue
        vistas.add(n)
        i = interfaces.get(n)
        if i is not None and i.es_puerto and i.nombre:
            puertos.add(n)
        elif abajo.get(n):
            pendientes.extend(abajo[n])
        else:
            return set()
    return puertos


# ---------------------------------------------------------------------------------------------------- lectura
class Lector:
    """Lee un equipo desde una Fuente (cliente.Cliente o cliente.FuenteFija)."""

    def __init__(self, fuente):
        self.f = fuente
        self.avisos = []
        self._puerto_a_if = None
        self.empresa = None             # el número de empresa de su sysObjectID (lo pone sistema())
        self.descripcion = ''           # su sysDescr (también)
        self.enruta = None              # si enruta, de su ipForwarding (también; None si no lo dice)
        self._interfaces = {}           # las leídas (lo pone interfaces())
        self._puertos_por_nombre = None
        self._bordes_de = None          # la tabla de puertos del bridge de la que son los bordes (_bordes())

    async def lee(self, macs=True, vecinos=True, arp=True, direcciones=True, software=False):
        sistema = await self.sistema()
        interfaces = await self.interfaces()
        lectura = Lectura(sistema, interfaces, enruta=self.enruta)
        es_cisco = sistema.objeto.startswith('1.3.6.1.4.1.9.')
        if await self._parte('las VLANs de los puertos', self.vlans(interfaces, es_cisco), False) is False:
            for i in interfaces.values():       # ni a medias: sin modo ni VLANs, como un equipo que no las da
                i.modo, i.vlan_acceso, i.vlans, i.sin_vlan = '', None, [], False
        if macs:
            lectura.macs = await self._parte('la tabla de MACs', self.macs(es_cisco), [])
        if vecinos:
            lectura.vecinos = await self._parte('los vecinos (LLDP y CDP)', self.vecinos(interfaces), [])
        if arp:
            lectura.arp = await self._parte('la tabla ARP', self.arp(interfaces, lectura.macs), [])
        if direcciones:
            # vacías querrían decir «ninguna» (la ronda las guardaría como las de la última buena y, para la puerta de
            # enlace de los segmentos, no lo contaría como sin leer): direcciones() salta lo que no entiende fila a
            # fila y no falla por un valor del equipo (tests_valores.SusDireccionesNoFallan)
            lectura.direcciones = await self._parte('las direcciones del equipo', self.direcciones(), [])
        if software:
            lectura.software = await self._parte('el software instalado', self.software(), [])
        lectura.avisos = self.avisos
        return lectura

    async def _parte(self, que, corrutina, vacio):
        """Lo que da la corrutina de una parte de la lectura o, si un valor del equipo que no se esperaba la hace
        fallar (VALOR_RARO), `vacio` y un aviso: el resto del equipo se lee igual. Los errores del equipo (no responde,
        rechaza las credenciales: ErrorSNMP) y de la red siguen siendo de todo el equipo."""
        try:
            return await corrutina
        except VALOR_RARO as e:
            self.avisos.append(f'No se ha podido leer {que}: el equipo da un valor que no se entiende '
                               f'({e.__class__.__name__}). Sale vacío; lo demás se ha leído.')
            return vacio

    async def _opcional(self, oid, tabla, sin_ella):
        """El walk de una tabla que solo afina lo leído (ifStackTable, rcMltTable) o, si el equipo da un error de SNMP
        en ella (un genErr, un OID que no avanza, no responde a esa tabla: ErrorSNMP), None y un aviso con lo que pasa
        sin ella: lo leído va como si el equipo no la diera, como antes de leerla, y el equipo no sale entero en error
        (si era un router, tampoco frena la puerta de enlace de sus segmentos). Solo esas: las tablas de las que sale
        una parte (las interfaces, la tabla de MACs, la ARP...) siguen dando el error de todo el equipo. Si no ha
        respondido a tiempo, el aviso no manda a mirar la IP, el puerto, la comunidad o un firewall (el NO_RESPONDE del
        cliente): ha respondido a todo lo de antes."""
        try:
            return await self.f.walk(oid)
        except ErrorSNMP as e:
            que = 'el equipo responde, pero no a tiempo a esa tabla' if str(e) == NO_RESPONDE else e
            self.avisos.append(f'No se ha podido leer {tabla} ({que}): {sin_ella}.')
            return None

    # ------------------------------------------------------------------ sistema
    async def sistema(self):
        # ipForwarding va en la misma consulta (como hrMemorySize, que muchos no tienen): lo que no tiene un equipo no
        # da error, sale sin valor
        v = await self.f.get(SYS_DESCR, SYS_OBJECT, SYS_UPTIME, SYS_CONTACT, SYS_NAME, SYS_LOCATION, HR_MEMORIA,
                             IP_FORWARDING)
        self.enruta = ENRUTA.get(entero(v.get(IP_FORWARDING)))
        s = Sistema(nombre=texto(v.get(SYS_NAME)), descripcion=texto(v.get(SYS_DESCR)), objeto=texto(v.get(SYS_OBJECT)),
                    ubicacion=texto(v.get(SYS_LOCATION)), contacto=texto(v.get(SYS_CONTACT)),
                    activo_desde=entero(v.get(SYS_UPTIME), 0, TIEMPO_MAXIMO) or 0,
                    memoria_kb=entero(v.get(HR_MEMORIA), 1, MEMORIA_MAXIMA) or 0)
        partes = s.objeto.split('.')
        if s.objeto.startswith('1.3.6.1.4.1.') and len(partes) > 6 and entero(partes[6]) is not None:
            self.empresa = entero(partes[6])
            s.fabricante = FABRICANTES.get(self.empresa, '')
        self.descripcion = s.descripcion
        # el chasis de ENTITY-MIB (clase 3): el primero que tenga nº de serie
        clases = await self.f.walk(ENT_CLASS)
        chasis = sorted(k for k, c in clases.items() if entero(c) == 3)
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
            # el índice 0 no es un ifIndex (son de 1 en adelante), pero algún equipo numera así un puerto de verdad
            # («Management Interface 0»): se lee. Donde se apunta a una interfaz, 0 sigue siendo «ninguna»
            if len(k) != 1 or entero(k[0], 0, INDICE_MAXIMO) is None:
                continue
            i = k[0]
            if entero(admin.get(k)) == 2:
                estado = 'deshabilitado'
            elif entero(oper.get(k)) == 1:
                estado = 'conectado'
            else:
                estado = 'desconectado'
            salida[i] = Interfaz(indice=i, nombre=texto(nombres.get(k)) or texto(descr.get(k)),
                                 tipo=entero(tipos.get(k), 0) or 0, descripcion=texto(alias.get(k)), estado=estado,
                                 velocidad=velocidad(alta.get(k), baja.get(k)), mac=mac(macs.get(k)))
        self._interfaces, self._puertos_por_nombre = salida, None
        return salida

    async def puerto_a_if(self):
        """Puerto del bridge -> ifIndex (en muchos switches no coinciden)."""
        if self._puerto_a_if is None:
            self._puerto_a_if = _puertos_del_bridge(await self.f.walk(PUERTO_A_IF))
        return self._puerto_a_if

    def interfaz_del_puerto(self, puerto, puertos):
        """El ifIndex de un puerto del bridge: el de dot1dBasePortIfIndex o, si ahí no está o es 0, el propio número si
        es una interfaz (hay equipos que dan directamente el ifIndex: los VOSS, que dan 0 en esa tabla o no la dan, la
        agregación de un BOSS, los RouterOS, los Microsens). Pero no si el número cae entre los puertos de la tabla y
        esa interfaz ya es la de otro puerto: es un puerto del bridge que falta en ella, y su interfaz no se sabe (un
        Dell SONiC con el puerto 52 en la interfaz 53 no da el 53). Sin esa tabla, el número tal cual. None si no se
        sabe: también si la tabla da para ese puerto algo que no es una interfaz (-1, un texto: un Linux que hace de
        bridge da -1 en todos), que no es «no la tiene» ni deja tomar el número por ella."""
        indice = puertos.get(puerto)
        if indice:
            return indice
        if indice is None and puerto in puertos:
            return None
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
        EXTREME-VLAN-MIB en los EXOS de antes de la 16): solo se recorren si hacen falta. Lo que dice qué puertos van
        en cada VLAN y cómo (sus mapas de bits, si un puerto etiqueta o es troncal, el número de una VLAN con puertos)
        no se salta si no se entiende: sin eso, lo demás diría otro modo (ValueError, y ningún puerto sale con modo)."""
        if es_cisco and await self._vlans_cisco(interfaces):
            return
        puertos = await self.puerto_a_if()
        pvid = _numeros(await self.f.walk(Q_PVID))
        egreso, sin_etiqueta = await self.f.walk(Q_EGRESO), await self.f.walk(Q_SIN_ETIQUETA)
        if egreso:      # el índice de las tablas «Current» lleva delante una marca de tiempo
            egreso = {k[-1]: v for k, v in egreso.items() if k}
            sin_etiqueta = {k[-1]: v for k, v in sin_etiqueta.items() if k}
        else:
            egreso = {k[-1]: v for k, v in (await self.f.walk(Q_EGRESO_FIJO)).items() if k}
            sin_etiqueta = {k[-1]: v for k, v in (await self.f.walk(Q_SIN_ETIQUETA_FIJO)).items() if k}
        if not egreso:  # la misma tabla con el componente delante en el índice (componente, VLAN)
            egreso = {k[-1]: v for k, v in (await self.f.walk(IEEE_EGRESO)).items() if len(k) == 2}
            if egreso:
                sin_etiqueta = {k[-1]: v for k, v in (await self.f.walk(IEEE_SIN_ETIQUETA)).items() if len(k) == 2}
                if not pvid:
                    pvid = _numeros(await self.f.walk(IEEE_PVID), largo=2)
        # todo por puerto del bridge. La VLAN 0 o la 4095 no son VLANs: sus puertos no van en ellas, y lo que den da
        # igual
        egreso = {vlan: v for vlan, v in egreso.items() if vlan_valida(vlan)}
        sin_etiqueta = {vlan: v for vlan, v in sin_etiqueta.items() if vlan_valida(vlan)}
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
                # la VLAN de cada puerto: la de Q-BRIDGE-MIB o, si esa no es una VLAN, la de RAPID-CITY
                pvid = {i: pvid[i] if vlan_valida(pvid.get(i)) else propio.get(i, pvid.get(i))
                        for i in set(propio) | set(pvid)}
            elif self.es_exos:
                miembros, etiquetadas = await self._vlans_extreme()
        _pon_modos(interfaces, pvid, miembros, etiquetadas)

    @property
    def es_exos(self):
        return self.empresa == EXTREME and self.descripcion.startswith('ExtremeXOS')

    async def _vlans_rapid_city(self):
        """Los VOSS y los BOSS: los puertos de cada VLAN, por su ifIndex (rcVlanPortMembers, el bit n es el ifIndex
        n), y si cada puerto etiqueta (rcVlanPortPerformTagging) y su VLAN (rcVlanPortDefaultVlanId).
        ({ifIndex: VLANs}, {ifIndex: VLANs etiquetadas}, {ifIndex: VLAN de acceso}). Si de un puerto que va en alguna
        VLAN no se entiende si etiqueta (ni 1, 2, 3 ni 4), no se sabe si es troncal: ValueError."""
        miembros, etiquetadas = {}, {}
        tabla = await self.f.walk(RC_VLAN_PUERTOS)
        if not tabla:
            return {}, {}, {}
        etiqueta = {k[0]: v for k, v in (await self.f.walk(RC_PUERTO_ETIQUETA)).items() if len(k) == 1}
        propia = _numeros(await self.f.walk(RC_PUERTO_VLAN))       # la que no es una VLAN no cuenta (_pon_modos)
        for k, valor in tabla.items():
            if len(k) != 1 or not vlan_valida(k[0]):
                continue
            for i in bits(valor, desde=0):
                como = entero(etiqueta.get(i, 2), 1, 4)     # sin el valor, 2: no etiqueta
                if como is None:
                    raise ValueError(f'rcVlanPortPerformTagging del ifIndex {i}: no se entiende')
                miembros.setdefault(i, []).append(k[0])
                if como != 2:          # 1 todas, 3 solo la suya, 4 todas menos la suya
                    etiquetadas.setdefault(i, []).append(k[0])
        return miembros, etiquetadas, propia

    async def _vlans_extreme(self):
        """Los EXOS de antes de la 16: el número de cada VLAN (extremeVlanIfVlanId) y sus puertos con y sin etiqueta,
        ranura a ranura (el puerto n de la ranura s es el ifIndex 1000·s + n). ({ifIndex: VLANs}, {ifIndex: VLANs
        etiquetadas}). Las que no son VLANs (la 4095 es la de gestión) no cuentan; una con puertos de la que no se
        entiende el número, o que no lo tiene, no se sabe cuál es: ValueError."""
        numeros = {k[0]: v for k, v in (await self.f.walk(EXTREME_VLAN_NUMERO)).items() if len(k) == 1}
        miembros, etiquetadas = {}, {}
        if not numeros:
            return miembros, etiquetadas
        for tabla, etiquetada in ((await self.f.walk(EXTREME_ETIQUETADOS), True),
                                  (await self.f.walk(EXTREME_SUELTOS), False)):
            for k, valor in tabla.items():
                if len(k) != 2:
                    continue
                vlan, ranura = entero(numeros.get(k[0])), k[1]
                if vlan is None and bits(valor):
                    raise ValueError(f'extremeVlanIfVlanId de la VLAN {k[0]}: no se entiende')
                if not vlan_valida(vlan):
                    continue
                for n in bits(valor, desde=1):
                    i = 1000 * ranura + n
                    if i in self._interfaces:
                        miembros.setdefault(i, []).append(vlan)
                        if etiquetada:
                            etiquetadas.setdefault(i, []).append(vlan)
        return miembros, etiquetadas

    async def _vlans_cisco(self, interfaces):
        """Los Cisco: la VLAN de cada puerto de acceso (vmVlan) y, de los troncales (vlanTrunkPortDynamicStatus 1),
        sus VLANs permitidas. False si no dan ninguna de las dos. Si de una interfaz no se entiende si es troncal (ni 1
        ni 2), su VLAN de acceso podría ser la de un troncal: ValueError."""
        acceso = _numeros(await self.f.walk(CISCO_VLAN_PUERTO))
        troncal = {k[0]: v for k, v in (await self.f.walk(CISCO_TRONCAL)).items() if len(k) == 1}
        if not acceso and not troncal:
            return False
        for i, estado in troncal.items():
            if i in interfaces and entero(estado, 1, 2) is None:
                raise ValueError(f'vlanTrunkPortDynamicStatus de la interfaz {i}: no se entiende')
        troncal = {i: entero(estado) for i, estado in troncal.items()}
        for i, vlan in acceso.items():
            if i in interfaces and troncal.get(i) != 1:
                if vlan_valida(vlan):
                    interfaces[i].modo, interfaces[i].vlan_acceso = 'acceso', vlan
                else:       # vmVlan 0 (un puerto de VLAN dinámica sin asignar) o 4095: no se sabe
                    interfaces[i].sin_vlan = True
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
                           if k and entero(estado) == 1 and vlan_valida(k[-1]) and k[-1] not in VLANS_RESERVADAS)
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
        vlan_de = {entero(fdb): k[-1] for k, fdb in (await self.f.walk(Q_VLAN_FDB)).items()
                   if k and entero(fdb) is not None}
        if self.empresa == JUNIPER and any(k and k[0] > 4094 and k[0] not in vlan_de for k in puertos_fdb):
            vlan_de = {**(await self._fdb_juniper()), **vlan_de}
        filas = []
        for k, puerto in puertos_fdb.items():
            # la fila entera fuera si su puerto no es un número o su estado no es «aprendida» (3)
            puerto = indice_valido(puerto)
            if len(k) != 7 or entero(estados.get(k, 3)) != 3 or puerto is None:
                continue
            m = mac(k[1:])
            if m:
                filas.append((m, puerto, vlan_valida(vlan_de.get(k[0], k[0]))))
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
        equipo no da rcMltTable (entonces van sin puerto; con un error de SNMP en ella, también, y un aviso:
        _opcional). Solo se recorre si hace falta."""
        if not (self.empresa in (AVAYA, BOSS) or (self.empresa == EXTREME and not self.es_exos)):
            return {}
        # el ifIndex de cada número que no es un puerto (sin interfaz en dot1dBasePortIfIndex: el propio número)
        sueltos = {}
        for p in set(numeros):
            if p in puertos and puertos[p] is None:     # la tabla da algo que no es una interfaz: no se sabe
                continue
            indice = self.interfaz_del_puerto(p, puertos)
            if not self._es_puerto(indice):
                sueltos[p] = p if indice is None else indice
        if not sueltos:
            return {}
        sin_ella = 'las MACs de los MLT van sin puerto'
        tabla = await self._opcional(RC_MLT_INDICE, 'rcMltTable', sin_ella)
        if tabla is None:
            return {}
        indices = {indice_valido(v): k[0] for k, v in tabla.items() if len(k) == 1 and indice_valido(v)}
        if not set(sueltos.values()) & set(indices):
            return {}
        tabla = await self._opcional(RC_MLT_PUERTOS, 'rcMltTable', sin_ella)
        if tabla is None:
            return {}
        miembros = {k[0]: v for k, v in tabla.items() if len(k) == 1}
        cuantas, macs, salida = Counter(numeros), Counter(), {}
        for p, indice in sueltos.items():
            if indice in indices:
                macs[indice] += cuantas[p]
        for indice in sorted(macs):
            mlt = indices[indice]
            suyas = 'su MAC va' if macs[indice] == 1 else f'sus {macs[indice]} MACs van'
            try:
                suyos = sorted(i for i in bits(miembros.get(mlt), desde=0) if self._es_puerto(i))
            except ValueError:      # no es un mapa de bits: sus puertos no se saben (no tira la tabla de MACs)
                suyos = []
            if not suyos:
                self.avisos.append(f'{AVISO_MLT}{mlt} (ifIndex {indice}): no es un puerto del switch y no dice sus '
                                   f'puertos (rcMltPortMembers): {suyas} sin puerto.')
                continue
            # rcMltPortMembers es lo configurado: también los puertos caídos (un MLT tiene varios para seguir si cae
            # alguno). El primero de los conectados y, si no hay ninguno, el primero
            conectados = [i for i in suyos if self._interfaces[i].estado == 'conectado']
            destino = (conectados or suyos)[0]
            for p, i in sueltos.items():
                if i == indice:
                    salida[p] = destino
            # cada nombre como se guarda (como_se_guarda: sin espacios de más y cortado a lo que cabe), para que se
            # pueda buscar tal cual en Puertos y marcarlo como enlace; los caracteres de control que queden en la línea
            # los escribe ronda.Equipo.texto como en Python. Y entre comillas: hay nombres con comas («Slot 6, Port 1»
            # en los VSP 9000)
            nombre = {i: como_se_guarda(self._interfaces[i].nombre) for i in suyos}
            nombres = ', '.join(f'«{nombre[i]}»' for i in suyos)
            cual = (f'el primero de sus puertos conectados (sus puertos: {nombres})' if conectados else
                    f'el primero de sus puertos (ninguno conectado; sus puertos: {nombres})')
            self.avisos.append(f'{AVISO_MLT}{mlt} (ifIndex {indice}) no es un puerto del switch: {suyas} en '
                               f'«{nombre[destino]}», {cual}.')
        return salida

    async def _fdb_juniper(self):
        """{base de datos de MACs: VLAN} de los Juniper con ELS, que no dan dot1qVlanFdbId: de JUNIPER-L2ALD-MIB, la
        base de datos (jnxL2aldVlanFdbId) y el número (jnxL2aldVlanTag) de cada VLAN interna. Si el equipo no da su base
        de datos, la que se ve en ellos: el número interno por 65536."""
        numeros = _numeros(await self.f.walk(JNX_VLAN_NUMERO))
        if not numeros:
            return {}
        fdbs = {interna: v for interna, v in _numeros(await self.f.walk(JNX_VLAN_FDB)).items() if v}
        return {fdbs.get(interna, interna << 16): vlan for interna, vlan in numeros.items()}

    async def _macs_bridge(self, fuente, vlan):
        puertos_fdb, estados = await fuente.walk(FDB_PUERTO), await fuente.walk(FDB_ESTADO)
        if not puertos_fdb:
            return []
        if fuente is self.f:
            puertos = await self.puerto_a_if()
        else:       # en otra VLAN, la correspondencia puerto -> interfaz se lee en esa VLAN
            puertos = _puertos_del_bridge(await fuente.walk(PUERTO_A_IF))
        filas = []
        for k, puerto in puertos_fdb.items():
            direccion = k[1:] if len(k) == 7 and k[0] == 6 else k      # los AOS-CX 10.04 ponen delante su longitud
            puerto = indice_valido(puerto)
            if len(direccion) != 6 or entero(estados.get(k, 3)) != 3 or puerto is None:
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
        if entero(subtipo) == 3:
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
        if numero in puertos and puertos[numero] and puertos[numero] in interfaces:
            return puertos[numero]
        return numero if numero and numero in interfaces else None      # 0: ninguno (ni la interfaz 0)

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
            # el chasis con el subtipo 4 y el puerto con el 3 son una MAC; si no, un texto
            salida.append(Vecino(
                interfaz=await self._interfaz_lldp(interfaces, numero, locales), protocolo='LLDP',
                nombre=texto(columnas[9].get(k)),
                chasis=(mac(chasis) if entero(columnas[4].get(k)) == 4 else texto(chasis)) if chasis is not None
                else '',
                puerto=(mac(puerto) if entero(columnas[6].get(k)) == 3 else texto(puerto)) if puerto is not None
                else '',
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
            if isinstance(d, bytes) and len(d) == 4 and entero(tipos.get(k, 1)) == 1:
                ip = str(ipaddress.ip_address(d))
            salida.append(Vecino(interfaz=k[0] if k[0] in interfaces else None, protocolo='CDP',
                                 nombre=texto(nombres.get(k)), puerto=texto(puertos.get(k)), ip=ip,
                                 plataforma=texto(plataformas.get(k))))
        return salida

    # ------------------------------------------------------------------ ARP
    async def arp(self, interfaces=None, tabla_de_macs=()):
        """La tabla ARP (ipNetToPhysicalTable o, si está vacía, ipNetToMediaTable). Con las interfaces leídas, a las
        entradas de una que no es un puerto, el de debajo (_puertos_de_abajo; con la tabla de MACs leída, para su
        VLAN)."""
        salida, vistas = [], set()
        tabla = await self.f.walk(ARP_NUEVA)
        macs, tipos = _por_columna(tabla, 4), _por_columna(tabla, 6)      # PhysAddress, Type
        for k, valor in macs.items():
            # índice: ifIndex, tipo de dirección (1 = IPv4), longitud, dirección
            if len(k) < 3 or k[1] != 1 or entero(tipos.get(k)) == 2:          # 2 = no válida
                continue
            ip, m = _ip_del_indice(k[1:]), mac(valor)
            if ip and m and ip not in vistas:
                vistas.add(ip)
                salida.append(EntradaArp(ip, m, indice_valido(k[0])))
        if not salida:
            tabla = await self.f.walk(ARP_VIEJA)
            macs, tipos = _por_columna(tabla, 2), _por_columna(tabla, 4)
            for k, valor in macs.items():
                if len(k) != 5 or entero(tipos.get(k)) == 2:
                    continue
                ip, m = _ip_del_indice(k[1:]), mac(valor)
                if ip and m and ip not in vistas:
                    vistas.add(ip)
                    salida.append(EntradaArp(ip, m, indice_valido(k[0])))
        if interfaces and any(_sin_puerto(interfaces.get(e.interfaz)) for e in salida):
            await self._puertos_de_abajo(salida, interfaces, tabla_de_macs)
        return salida

    async def _puertos_de_abajo(self, entradas, interfaces, tabla_de_macs=()):
        """A cada entrada ARP vista por una interfaz que no es un puerto (una VLAN de un FortiGate, que no tiene
        tabla de MACs), el puerto que el equipo dice que tiene debajo (ifStackTable, solo las filas activas), si es uno
        solo y no hay nada más debajo (_puertos_debajo): su nombre en EntradaArp.puerto y, si el nombre de la VLAN la
        dice (vlan20) y el puerto no dice otra cosa (_vlan_sobre), su número en EntradaArp.vlan. Con varios debajo
        (una VLAN sobre dos puertos sueltos), ninguno: no se sabe por cuál. Un recorrido más, solo si alguna entrada es
        de una interfaz así; si el equipo da un error de SNMP en él, ninguna, con un aviso (_opcional)."""
        pila = await self._opcional(IF_STACK, 'ifStackTable',
                                    'las entradas ARP de las VLANs van sin el puerto de debajo')
        if pila is None:
            return
        abajo = {}
        for k, estado in pila.items():
            if len(k) != 2 or entero(estado) != 1:
                continue
            arriba, debajo = indice_valido(k[0]), indice_valido(k[1])
            if arriba and debajo and arriba != debajo:
                abajo.setdefault(arriba, set()).add(debajo)
        en_la_tabla = {}        # (MAC, ifIndex): las VLANs en las que la ve la tabla de MACs del equipo
        for m in tabla_de_macs or ():
            en_la_tabla.setdefault((m.mac, m.interfaz), set()).add(m.vlan)
        for e in entradas:
            i = interfaces.get(e.interfaz)
            if not _sin_puerto(i) or e.puerto:
                continue
            puertos = _puertos_debajo(e.interfaz, abajo, interfaces)
            if len(puertos) == 1:
                puerto = interfaces[puertos.pop()]
                e.puerto = puerto.nombre
                e.vlan = _vlan_sobre(i.nombre, puerto, en_la_tabla.get((e.mac, puerto.indice)))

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
                salida.append(DireccionPropia(ip, _prefijo_de_la_mascara(mascaras.get(k)),
                                              indice_valido(indices.get(k))))
        if salida:
            return salida
        tabla = await self.f.walk(IP_ADDRESS)
        indices, tipos, prefijos = _por_columna(tabla, 3), _por_columna(tabla, 4), _por_columna(tabla, 5)
        for k in sorted(set(indices) | set(tipos) | set(prefijos)):
            # índice: tipo de dirección (1 = IPv4), longitud (4) y la dirección; tipo 1 = unicast
            if len(k) != 6 or k[:2] != (1, 4) or entero(tipos.get(k, 1)) != 1:
                continue
            ip = _ipv4_propia('.'.join(str(n) for n in k[2:]))
            if ip and ip not in vistas:
                vistas.add(ip)
                salida.append(DireccionPropia(ip, _prefijo_del_oid(prefijos.get(k)), indice_valido(indices.get(k))))
        return salida

    # ------------------------------------------------------------------ software instalado
    async def software(self):
        """hrSWInstalledTable sin el sistema operativo ni los controladores; cada nombre, una vez."""
        tabla = await self.f.walk(HR_SOFTWARE)
        nombres, tipos = _por_columna(tabla, 2), _por_columna(tabla, 4)
        salida, vistos = [], set()
        for k in sorted(nombres):
            nombre, tipo = texto(nombres[k]), entero(tipos.get(k, 1)) or 1
            if nombre and tipo not in SOFTWARE_QUE_NO and nombre not in vistos:
                vistos.add(nombre)
                salida.append(SoftwareLeido(nombre, tipo))
        return salida


async def lee(fuente, **partes):
    """Lee un equipo entero (ver Lector.lee)."""
    return await Lector(fuente).lee(**partes)
