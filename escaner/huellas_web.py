"""
Qué es cada web encontrada («Apps encontradas»): su categoría (CATEGORIAS: la gestión remota de un servidor, un
hipervisor, una impresora, una página por defecto...), su producto («iDRAC 9», «iLO 5», «Página por defecto de
nginx»), con qué confianza y, de la gestión remota de un servidor (su BMC: iDRAC, iLO...), lo que dice de él sin
entrar: su nº de serie, su modelo y su nombre.

Sin la base ni la red: clasifica() mira solo lo que ya se ha leído (Datos): el título, la cabecera Server, el código
HTTP, adónde redirige, el tipo de contenido, las pistas del principio de su HTML (pistas_del_html: las claves de
MARCAS que aparecen; el HTML no se guarda), el sujeto, el emisor y los nombres de su certificado, el puerto, el
servicio que identificó escaner/servicios.py, los nombres DNS con los que se conoce su IP y lo que hayan dicho sus
lecturas de la gestión remota (de_redfish, de_xmldata). Así se clasifica igual al leerla (escaner/webs.py, en el
central y en la sonda) que después, con lo guardado (escaner/clasificacion.py y manage.py clasifica_webs).

REGLAS es la tabla: la primera que casa decide. Cada Regla dice su categoría, su producto (con «{n}», el número de su
versión si alguna expresión lo saca con el grupo «n»), su confianza y su familia (la de un BMC: cómo se saca su nº de
serie y qué más se le pide), y cuándo casa: una lista de alternativas, cada una un dict {campo: expresión} en el que
casan todas (ver CAMPOS; «_confianza», la de esa alternativa si no es la de la regla). Cada regla lleva sus
ejemplos, que prueba escaner/tests_huellas_web.py: una regla nueva es una línea más con su ejemplo.

Lo que llega lo ha escrito cualquiera: las expresiones son cortas, sin repeticiones anidadas, y miran textos ya
recortados; lo que se saca (un nº de serie, un nombre) se limpia y se recorta.
"""
import json
import re
import unicodedata
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------------------------- las categorías
GESTION = 'gestion_remota'
WINDOWS = 'windows'         # lo de Windows que habla HTTP sin ser una página (WSD, WinRM, HTTP.sys sin web)
POR_DEFECTO = 'por_defecto'
SIN_CLASIFICAR = 'sin_clasificar'
CATEGORIAS = {
    GESTION: 'Gestión remota de servidor',
    'hipervisor': 'Hipervisor',
    'red': 'Equipo de red',
    'cortafuegos': 'Cortafuegos',
    'impresora': 'Impresora',
    'energia': 'SAI y energía',
    'almacenamiento': 'Almacenamiento',
    'camara': 'Cámara y vídeo',
    'telefonia': 'Telefonía',
    'industrial': 'Climatización e industrial',
    'panel': 'Panel de administración',
    'monitorizacion': 'Monitorización',
    'aplicaciones': 'Servidor de aplicaciones',
    WINDOWS: 'Servicio de Windows',
    POR_DEFECTO: 'Página por defecto',
    SIN_CLASIFICAR: 'Sin clasificar',
}
ALTA, MEDIA, BAJA = 'alta', 'media', 'baja'
CONFIANZAS = {ALTA: 'Alta', MEDIA: 'Media', BAJA: 'Baja'}

HTML = 32 * 1024            # lo que se mira del HTML para las pistas (caracteres)
LARGO_DATO = 100            # cada cosa que se saca (nº de serie, modelo, nombre...)
LARGO_SERIE = 40
LARGO_PISTA = 30
PISTAS = 40                 # pistas de una web, como mucho
GESTION_MAXIMO = 64 * 1024  # bytes de lo que responde cada lectura de la gestión remota (lo lee escaner/webs.py)
# lo que se pide, sin credenciales y solo con GET, a la gestión remota de un servidor ya reconocida, por su familia:
# - /redfish/v1/: la raíz del servicio Redfish (DMTF DSP0266, «Resource and operation authentication requirements»:
#   la raíz del servicio es de lo poco que se lee sin autenticarse). Dell la documenta así en su guía de la API Redfish
#   del iDRAC9 («View service root: authentication required No»), con su Oem.Dell.ServiceTag; HPE, en su guía de la API
#   del iLO («/redfish/v1/ ... requires no headers»), con Oem.Hpe.Manager (HostName, FQDN, ManagerType,
#   ManagerFirmwareVersion) y Oem.Hpe.Sessions.ServerName;
# - /xmldata?item=all: el XML que el iLO da a quien no ha entrado («Anonymous Data», activado de fábrica: HPE iLO 4
#   Scripting and Command Line Guide, «Configuring for unauthenticated XML queries»), con HSI/SBSN (el nº de serie del
#   servidor), HSI/SPN (su modelo) y MP/PN y MP/FWRI (el iLO y su firmware).
REDFISH = '/redfish/v1/'
XMLDATA = '/xmldata?item=all'
EXTRA = {'idrac': (REDFISH,), 'ilo': (XMLDATA, REDFISH), 'bmc': (REDFISH,)}
FUENTES = {'redfish': 'Redfish (/redfish/v1/)', 'xmldata': 'XML del iLO (/xmldata)', 'certificado': 'su certificado',
           'nombre': 'su nombre DNS', 'titulo': 'su título'}
# lo que puede traer una lectura de la gestión remota (de_redfish, de_xmldata): lo que sale de ella, ya limpio
CLAVES_GESTION = ('num_serie', 'modelo', 'nombre', 'nombre_bmc', 'producto', 'fabricante', 'firmware')


def _limpio(texto, largo=LARGO_DATO):
    """Un texto de la red: sin caracteres de control ni invisibles, con los espacios juntos y recortado."""
    texto = ' '.join(str(texto or '').split())[:largo * 2]
    texto = ''.join(c for c in texto if unicodedata.category(c)[0] != 'C')
    return ' '.join(texto.split())[:largo]


# ------------------------------------------------------------------------------------------ las pistas del HTML
# lo que se busca en el principio del HTML (en minúsculas): solo su clave se guarda, como pista
MARCAS = {
    'idrac': r'idrac|integrated dell remote access',
    'ilo': r'integrated lights-out|\bhpe? ilo\b',
    'xclarity': r'xclarity',
    'imm': r'integrated management module',
    'supermicro': r'supermicro',
    'megarac': r'megarac',
    'irmc': r'\birmc\b',
    'cimc': r'cisco integrated management controller',
    'openbmc': r'openbmc',
    'amt': r'active management technology',
    'onboard_administrator': r'onboard administrator',
    'esxi': r'vmware esxi|esxui',
    'vsphere': r'vsphere',
    'proxmox': r'proxmox',
    'ovirt': r'\bovirt\b',
    'xen_orchestra': r'xen orchestra',
    'nutanix': r'nutanix',
    'fortinet': r'fortinet|fortigate|fortios',
    'paloalto': r'pan-os|palo alto networks|globalprotect',
    'pfsense': r'pfsense',
    'opnsense': r'opnsense',
    'sophos': r'sophos',
    'sonicwall': r'sonicwall',
    'watchguard': r'watchguard',
    'checkpoint': r'check point software|gaia portal',
    'mikrotik': r'mikrotik|routeros',
    'unifi': r'\bunifi\b',
    'omada': r'omada controller|omada software',
    'aruba': r'aruba networks|arubaos',
    'procurve': r'procurve',
    'juniper': r'juniper networks|j-web',
    'hp_impresora': r'hp (?:color )?laserjet|officejet|designjet|pagewide',
    'brother': r'brother industries',
    'kyocera': r'kyocera|command center rx',
    'ricoh': r'web image monitor',
    'xerox': r'centreware|xerox corporation',
    'canon': r'canon inc|remote ui',
    'konica': r'konica minolta|pagescope',
    'lexmark': r'lexmark',
    'epson': r'epsonnet|epson web config',
    'apc': r'network management card',
    'eaton': r'eaton corporation|eaton network',
    'vertiv': r'vertiv|liebert',
    'cyberpower': r'cyberpower',
    'raritan': r'raritan',
    'synology': r'synology',
    'qnap': r'\bqnap\b',
    'truenas': r'truenas|freenas',
    'netapp': r'netapp|ontap',
    'hikvision': r'hikvision',
    'dahua': r'dahua',
    'axis': r'axis communications',
    '3cx': r'\b3cx\b',
    'freepbx': r'freepbx',
    'yealink': r'yealink',
    'grandstream': r'grandstream',
    'polycom': r'polycom',
    'simatic': r'simatic',
    'niagara': r'niagara framework|tridium',
    'carel': r'pcoweb',
    'moxa': r'\bmoxa\b',
    'wago': r'\bwago\b',
    'webmin': r'webmin',
    'cockpit': r'cockpit-ws|cockpit project|id="cockpit',
    'portainer': r'portainer',
    'phpmyadmin': r'phpmyadmin',
    'grafana': r'grafana',
    'zabbix': r'zabbix',
    'kibana': r'kibana',
    'prometheus': r'prometheus time series',
    'nagios': r'nagios',
    'icinga': r'icinga',
    'nginx_defecto': r'welcome to nginx',
    'apache_defecto': r'apache2 (?:ubuntu|debian) default page|test page for the apache',
    'iis_defecto': r'iisstart|internet information services',
}
_MARCAS = {clave: re.compile(expresion) for clave, expresion in MARCAS.items()}
_PISTA = re.compile(r'[a-z0-9_-]{1,%d}' % LARGO_PISTA)


def pistas_del_html(texto):
    """Las claves de MARCAS que salen en el principio del HTML (HTML caracteres), en su orden: lo que se guarda de
    él."""
    texto = str(texto or '')[:HTML].lower()
    return tuple(clave for clave, expresion in _MARCAS.items() if expresion.search(texto))


def pistas_validas(pistas):
    """Las pistas que valen (claves cortas, de letras, cifras, «_» y «-»), sin repetir y PISTAS como mucho: las de un
    informe de una sonda o las guardadas."""
    salida = []
    for p in pistas or ():
        if isinstance(p, str) and _PISTA.fullmatch(p) and p not in salida:
            salida.append(p)
    return tuple(salida[:PISTAS])


# --------------------------------------------------------------------------------------------- el certificado
def del_certificado(der):
    """(sujeto, emisor) de un certificado en DER, como «CN=idrac-abc1234,O=Dell Inc.» (RFC 4514), limpios y de 200
    como mucho; ('', '') si no se entiende. Nunca lanza (tampoco con un nº de serie que no es positivo:
    escaner/certificado_der.py)."""
    from .certificado_der import carga
    try:
        cert = carga(der)
    except Exception:       # noqa: BLE001 — uno mal hecho: como sin certificado
        return '', ''
    salida = []
    for nombre in ('subject', 'issuer'):
        try:
            salida.append(_limpio(getattr(cert, nombre).rfc4514_string(), 200))
        except Exception:   # noqa: BLE001
            salida.append('')
    return tuple(salida)


# ------------------------------------------------------------------------------------------------- lo que se mira
@dataclass
class Datos:
    """Lo que se sabe de una web para clasificarla (todo ya leído y limpio). nombres_certificado: los nombres DNS de
    su certificado (CN y SAN); nombres: los nombres DNS con los que se conoce su IP o con los que se ha leído;
    servicio: el servicio, el identificado y su producto (escaner/servicios.py), juntos; gestion: lo que han dicho las
    lecturas de su gestión remota (CLAVES_GESTION)."""
    titulo: str = ''
    servidor: str = ''
    tipo: str = ''
    codigo: int | None = None   # el código HTTP de la última respuesta
    redirige_a: str = ''
    pistas: tuple = ()
    sujeto: str = ''
    emisor: str = ''
    nombres_certificado: tuple = ()
    nombres: tuple = ()
    puerto: int | None = None
    servicio: str = ''
    gestion: dict = field(default_factory=dict)


# los campos de las condiciones de una regla: el texto (en minúsculas) en el que se busca cada expresión. «pista» es
# una clave de MARCAS (está o no) y «puerto» y «codigo» (el código HTTP), un conjunto de números
CAMPOS = {
    'titulo': lambda d: d.titulo,
    'servidor': lambda d: d.servidor,
    'tipo': lambda d: d.tipo,
    'redirige': lambda d: d.redirige_a,
    'certificado': lambda d: ' | '.join([d.sujeto, d.emisor, *d.nombres_certificado]),
    'nombre': lambda d: ' | '.join(d.nombres),
    'servicio': lambda d: d.servicio,
    'gestion': lambda d: ' | '.join(str(d.gestion.get(c) or '') for c in ('producto', 'fabricante')),
}


@dataclass(frozen=True)
class Regla:
    clave: str
    categoria: str
    producto: str
    si: tuple                   # alternativas: cada una, {campo: expresión} (casan todas)
    confianza: str = ALTA
    familia: str = ''           # la de un BMC (EXTRA): idrac, ilo o bmc
    ejemplos: tuple = ()        # ({campo de Datos: valor}, producto que sale)


@dataclass
class Clasificacion:
    categoria: str = ''
    producto: str = ''
    confianza: str = ''
    familia: str = ''
    regla: str = ''
    identificadores: dict = field(default_factory=dict)


def _r(clave, categoria, producto, *si, confianza=ALTA, familia='', ejemplos=()):
    return Regla(clave, categoria, producto, tuple(si), confianza, familia, tuple(ejemplos))


G, H, R, C, I, E, A = GESTION, 'hipervisor', 'red', 'cortafuegos', 'impresora', 'energia', 'almacenamiento'
V, T, Z, P, M, S, D = 'camara', 'telefonia', 'industrial', 'panel', 'monitorizacion', 'aplicaciones', POR_DEFECTO
W = WINDOWS
# las que casan con poco (un número de puerto, una palabra suelta) van las últimas y con confianza baja
REGLAS = (
    # -------------------------------------------------------------------- gestión remota de servidores (BMC)
    _r('idrac', G, 'iDRAC {n}',
       {'titulo': r'\bidrac ?-?(?P<n>[6-9]|1[0-9])\b'}, {'titulo': r'remote access controller (?P<n>[6-9]|1[0-9])\b'},
       {'gestion': r'remote access controller (?P<n>[6-9]|1[0-9])\b'}, {'titulo': r'\bidrac\b'}, {'pista': 'idrac'},
       {'certificado': r'cn=idrac-'}, {'certificado': r'ou=remote access group'}, {'gestion': r'\bdell\b'},
       familia='idrac',
       ejemplos=(({'titulo': 'iDRAC9'}, 'iDRAC 9'),
                 ({'titulo': 'Integrated Dell Remote Access Controller 8'}, 'iDRAC 8'),
                 ({'sujeto': 'C=US,O=Dell Inc.,OU=Remote Access Group,CN=idrac-ABC1234'}, 'iDRAC'),  # gitleaks:allow
                 ({'pistas': ('idrac',)}, 'iDRAC'))),
    _r('ilo', G, 'iLO {n}',
       {'titulo': r'\bilo ?(?P<n>[2-7])\b'}, {'titulo': r'lights-out (?P<n>[2-7])\b'},
       {'gestion': r'\bilo ?(?P<n>[2-7])\b'},
       {'titulo': r'^(?:hpe? )?ilo\b|\bilo:'}, {'servidor': r'hpe?-ilo-server'}, {'pista': 'ilo'},
       {'certificado': r'o=hewlett[- ]packard[^|]*cn=ilo'}, {'certificado': r'cn=default issuer \(do not trust\)'},
       familia='ilo',
       ejemplos=(({'titulo': 'iLO 5'}, 'iLO 5'), ({'servidor': 'HPE-iLO-Server/1.30'}, 'iLO'),
                 ({'sujeto': 'C=US,O=Hewlett Packard Enterprise,OU=ISS,CN=ILOABC1234XY'}, 'iLO'),
                 ({'gestion': {'producto': 'iLO 6'}}, 'iLO 6'))),
    _r('xclarity', G, 'Lenovo XClarity Controller', {'titulo': r'xclarity controller|\bxcc\b'}, {'pista': 'xclarity'},
       familia='bmc', ejemplos=(({'titulo': 'XClarity Controller'}, 'Lenovo XClarity Controller'),)),
    _r('imm', G, 'Lenovo IMM', {'titulo': r'integrated management module'}, {'pista': 'imm'}, familia='bmc',
       ejemplos=(({'titulo': 'Integrated Management Module'}, 'Lenovo IMM'),)),
    _r('supermicro', G, 'BMC de Supermicro', {'titulo': r'supermicro'}, {'pista': 'supermicro'}, familia='bmc',
       ejemplos=(({'pistas': ('supermicro',)}, 'BMC de Supermicro'),)),
    _r('megarac', G, 'MegaRAC (AMI)', {'titulo': r'megarac'}, {'pista': 'megarac'}, familia='bmc',
       ejemplos=(({'titulo': 'MegaRAC SP-X'}, 'MegaRAC (AMI)'),)),
    _r('irmc', G, 'Fujitsu iRMC', {'titulo': r'\birmc\b'}, {'pista': 'irmc'}, familia='bmc',
       ejemplos=(({'titulo': 'iRMC S5 Web Server'}, 'Fujitsu iRMC'),)),
    _r('cimc', G, 'Cisco CIMC', {'titulo': r'cisco integrated management controller|\bcimc\b'}, {'pista': 'cimc'},
       familia='bmc', ejemplos=(({'titulo': 'Cisco Integrated Management Controller'}, 'Cisco CIMC'),)),
    _r('openbmc', G, 'OpenBMC', {'titulo': r'openbmc'}, {'pista': 'openbmc'}, familia='bmc',
       ejemplos=(({'titulo': 'OpenBMC Web UI'}, 'OpenBMC'),)),
    _r('amt', G, 'Intel AMT', {'servidor': r'intel\(r\) active management technology'}, {'pista': 'amt'},
       {'titulo': r'active management technology'},
       ejemplos=(({'servidor': 'Intel(R) Active Management Technology 16.1'}, 'Intel AMT'),)),
    _r('onboard_administrator', G, 'HPE Onboard Administrator', {'titulo': r'onboard administrator'},
       {'pista': 'onboard_administrator'},
       ejemplos=(({'titulo': 'HPE BladeSystem Onboard Administrator'}, 'HPE Onboard Administrator'),)),
    _r('cmc', G, 'Dell CMC', {'titulo': r'chassis management controller'},
       ejemplos=(({'titulo': 'Chassis Management Controller'}, 'Dell CMC'),)),

    # -------------------------------------------------------------------- páginas por defecto
    _r('nginx_defecto', D, 'Página por defecto de nginx', {'titulo': r'welcome to nginx|test page for the nginx'},
       {'pista': 'nginx_defecto'}, ejemplos=(({'titulo': 'Welcome to nginx!'}, 'Página por defecto de nginx'),)),
    _r('apache_defecto', D, 'Página por defecto de Apache',
       {'titulo': r'apache2 (?:ubuntu|debian) default page|test page for the apache|^it works!?$'},
       {'pista': 'apache_defecto'},
       ejemplos=(({'titulo': 'Apache2 Debian Default Page: It works'}, 'Página por defecto de Apache'),
                 ({'titulo': 'It works!'}, 'Página por defecto de Apache'))),
    _r('iis_defecto', D, 'Página por defecto de IIS',
       {'titulo': r'^iis windows(?: server)?$|^iis[0-9]*$|^internet information services'}, {'pista': 'iis_defecto'},
       ejemplos=(({'titulo': 'IIS Windows Server'}, 'Página por defecto de IIS'),)),
    _r('tomcat_defecto', D, 'Página por defecto de Tomcat', {'titulo': r'^apache tomcat/[0-9]'},
       ejemplos=(({'titulo': 'Apache Tomcat/10.1.20'}, 'Página por defecto de Tomcat'),)),
    _r('caddy_defecto', D, 'Página por defecto de Caddy', {'titulo': r'caddy works'},
       ejemplos=(({'titulo': 'Caddy works!'}, 'Página por defecto de Caddy'),)),
    _r('openresty_defecto', D, 'Página por defecto de OpenResty', {'titulo': r'welcome to openresty'},
       ejemplos=(({'titulo': 'Welcome to OpenResty!'}, 'Página por defecto de OpenResty'),)),
    _r('lighttpd_defecto', D, 'Página por defecto de lighttpd', {'titulo': r'lighttpd'},
       ejemplos=(({'titulo': 'Placeholder page (lighttpd)'}, 'Página por defecto de lighttpd'),)),

    # -------------------------------------------------------------------- hipervisores
    _r('esxi', H, 'VMware ESXi', {'titulo': r'vmware esxi'}, {'pista': 'esxi'},
       ejemplos=(({'titulo': 'VMware ESXi'}, 'VMware ESXi'),)),
    _r('vcenter', H, 'VMware vCenter', {'titulo': r'vsphere|vcenter'}, {'pista': 'vsphere'},
       ejemplos=(({'titulo': 'VMware vSphere'}, 'VMware vCenter'),)),
    _r('pbs', A, 'Proxmox Backup Server', {'titulo': r'proxmox backup server'}, {'pista': 'proxmox', 'puerto': {8007}},
       ejemplos=(({'titulo': 'pbs01 - Proxmox Backup Server'}, 'Proxmox Backup Server'),)),
    _r('proxmox', H, 'Proxmox VE', {'titulo': r'proxmox virtual environment'}, {'servidor': r'pve-api-daemon'},
       {'pista': 'proxmox'}, {'servicio': r'\bproxmox\b', '_confianza': MEDIA},
       ejemplos=(({'titulo': 'pve01 - Proxmox Virtual Environment'}, 'Proxmox VE'),
                 ({'servidor': 'pve-api-daemon/3.0'}, 'Proxmox VE'))),
    _r('ovirt', H, 'oVirt', {'titulo': r'\bovirt\b'}, {'pista': 'ovirt'},
       ejemplos=(({'titulo': 'oVirt Engine'}, 'oVirt'),)),
    _r('xen_orchestra', H, 'Xen Orchestra', {'titulo': r'xen orchestra'}, {'pista': 'xen_orchestra'},
       ejemplos=(({'titulo': 'Xen Orchestra'}, 'Xen Orchestra'),)),
    _r('nutanix', H, 'Nutanix Prism', {'titulo': r'nutanix'}, {'pista': 'nutanix'},
       ejemplos=(({'titulo': 'Nutanix Web Console'}, 'Nutanix Prism'),)),

    # -------------------------------------------------------------------- cortafuegos
    _r('globalprotect', C, 'GlobalProtect', {'titulo': r'globalprotect'},
       ejemplos=(({'titulo': 'GlobalProtect Portal'}, 'GlobalProtect'),)),
    _r('panos', C, 'Palo Alto PAN-OS', {'titulo': r'pan-os|palo alto'}, {'pista': 'paloalto'},
       ejemplos=(({'pistas': ('paloalto',)}, 'Palo Alto PAN-OS'),)),
    _r('fortigate', C, 'FortiGate', {'titulo': r'fortigate|fortinet'}, {'pista': 'fortinet'},
       {'certificado': r'o=fortinet|cn=fortigate'},
       ejemplos=(({'titulo': 'FortiGate'}, 'FortiGate'), ({'emisor': 'CN=FGT60F,O=Fortinet,C=US'}, 'FortiGate'))),
    _r('pfsense', C, 'pfSense', {'titulo': r'pfsense'}, {'pista': 'pfsense'},
       ejemplos=(({'titulo': 'pfSense - Login'}, 'pfSense'),)),
    _r('opnsense', C, 'OPNsense', {'titulo': r'opnsense'}, {'pista': 'opnsense'},
       ejemplos=(({'titulo': 'Login | OPNsense'}, 'OPNsense'),)),
    _r('sophos', C, 'Sophos', {'titulo': r'sophos'}, {'pista': 'sophos'},
       ejemplos=(({'titulo': 'Sophos Firewall'}, 'Sophos'),)),
    _r('sonicwall', C, 'SonicWall', {'titulo': r'sonicwall'}, {'servidor': r'sonicwall'}, {'pista': 'sonicwall'},
       ejemplos=(({'servidor': 'SonicWALL'}, 'SonicWall'),)),
    _r('watchguard', C, 'WatchGuard', {'titulo': r'watchguard|fireware'}, {'pista': 'watchguard'},
       ejemplos=(({'titulo': 'Fireware XTM User Authentication'}, 'WatchGuard'),)),
    _r('checkpoint', C, 'Check Point Gaia', {'titulo': r'check ?point'}, {'pista': 'checkpoint'},
       ejemplos=(({'titulo': 'Check Point Gaia'}, 'Check Point Gaia'),)),

    # -------------------------------------------------------------------- equipos de red
    _r('mikrotik', R, 'MikroTik RouterOS', {'titulo': r'routeros|mikrotik'}, {'pista': 'mikrotik'},
       ejemplos=(({'titulo': 'RouterOS router configuration page'}, 'MikroTik RouterOS'),)),
    _r('unifi', R, 'UniFi', {'titulo': r'\bunifi\b'}, {'pista': 'unifi'},
       ejemplos=(({'titulo': 'UniFi Network'}, 'UniFi'),)),
    _r('omada', R, 'TP-Link Omada', {'titulo': r'omada'}, {'pista': 'omada'},
       ejemplos=(({'titulo': 'Omada Controller'}, 'TP-Link Omada'),)),
    _r('aruba', R, 'Aruba', {'titulo': r'\baruba\b'}, {'pista': 'aruba'},
       ejemplos=(({'titulo': 'Aruba Instant'}, 'Aruba'),)),
    _r('procurve', R, 'HPE ProCurve', {'titulo': r'procurve'}, {'pista': 'procurve'},
       ejemplos=(({'titulo': 'ProCurve Switch 2810-24G'}, 'HPE ProCurve'),)),
    _r('juniper', R, 'Juniper J-Web', {'titulo': r'j-web|juniper'}, {'pista': 'juniper'},
       ejemplos=(({'titulo': 'Log In - Juniper Web Device Manager'}, 'Juniper J-Web'),)),
    _r('cisco_ucm', T, 'Cisco Unified CM', {'titulo': r'cisco unified (?:cm|communications)'},
       ejemplos=(({'titulo': 'Cisco Unified CM Console'}, 'Cisco Unified CM'),)),
    _r('cisco_ios', R, 'Cisco IOS', {'servidor': r'cisco[- ]ios'},
       {'titulo': r'cisco (?:catalyst|business|switch|router)'},
       ejemplos=(({'servidor': 'cisco-IOS'}, 'Cisco IOS'),)),

    # -------------------------------------------------------------------- impresoras
    _r('hp_impresora', I, 'Impresora HP', {'titulo': r'hp (?:color )?laserjet|officejet|designjet|pagewide'},
       {'pista': 'hp_impresora'}, {'servidor': r'hp http server'},
       ejemplos=(({'titulo': 'HP Color LaserJet MFP'}, 'Impresora HP'),)),
    _r('brother', I, 'Impresora Brother', {'titulo': r'\bbrother\b'}, {'pista': 'brother'},
       ejemplos=(({'titulo': 'Brother HL-L2350DW'}, 'Impresora Brother'),)),
    _r('kyocera', I, 'Kyocera Command Center', {'titulo': r'kyocera|command center'}, {'pista': 'kyocera'},
       ejemplos=(({'titulo': 'Kyocera Command Center RX'}, 'Kyocera Command Center'),)),
    _r('ricoh', I, 'Ricoh Web Image Monitor', {'titulo': r'web image monitor|ricoh'}, {'pista': 'ricoh'},
       ejemplos=(({'titulo': 'Web Image Monitor'}, 'Ricoh Web Image Monitor'),)),
    _r('xerox', I, 'Xerox CentreWare', {'titulo': r'xerox|centreware'}, {'pista': 'xerox'},
       ejemplos=(({'titulo': 'CentreWare Internet Services'}, 'Xerox CentreWare'),)),
    _r('canon', I, 'Canon Remote UI', {'titulo': r'remote ui|\bcanon\b'}, {'pista': 'canon'},
       ejemplos=(({'titulo': 'Remote UI'}, 'Canon Remote UI'),)),
    _r('konica', I, 'Konica Minolta PageScope', {'titulo': r'pagescope|konica'}, {'pista': 'konica'},
       ejemplos=(({'titulo': 'PageScope Web Connection'}, 'Konica Minolta PageScope'),)),
    _r('lexmark', I, 'Lexmark', {'titulo': r'lexmark'}, {'pista': 'lexmark'},
       ejemplos=(({'titulo': 'Lexmark MS610dn'}, 'Lexmark'),)),
    _r('epson', I, 'Epson Web Config', {'titulo': r'\bepson'}, {'pista': 'epson'},
       ejemplos=(({'titulo': 'EPSON Web Config'}, 'Epson Web Config'),)),
    _r('cups', I, 'CUPS', {'titulo': r'\bcups\b'}, {'servidor': r'\bcups\b'},
       ejemplos=(({'titulo': 'Home - CUPS 2.4.2'}, 'CUPS'),)),

    # -------------------------------------------------------------------- SAI y energía
    _r('apc', E, 'APC Network Management Card', {'titulo': r'^apc\b|\bapc \|'}, {'pista': 'apc'},
       ejemplos=(({'titulo': 'APC | Log On'}, 'APC Network Management Card'),)),
    _r('eaton', E, 'Eaton', {'titulo': r'\beaton\b'}, {'pista': 'eaton'},
       ejemplos=(({'titulo': 'Eaton Network-M2'}, 'Eaton'),)),
    _r('vertiv', E, 'Vertiv', {'titulo': r'vertiv|liebert'}, {'pista': 'vertiv'},
       ejemplos=(({'titulo': 'Vertiv RDU101'}, 'Vertiv'),)),
    _r('cyberpower', E, 'CyberPower', {'titulo': r'cyberpower'}, {'pista': 'cyberpower'},
       ejemplos=(({'titulo': 'CyberPower Systems'}, 'CyberPower'),)),
    _r('raritan', E, 'Raritan PX', {'titulo': r'raritan'}, {'pista': 'raritan'},
       ejemplos=(({'titulo': 'Raritan PX3'}, 'Raritan PX'),)),

    # -------------------------------------------------------------------- almacenamiento
    _r('synology', A, 'Synology DSM', {'titulo': r'synology|diskstation'}, {'pista': 'synology'},
       ejemplos=(({'titulo': 'Synology DiskStation'}, 'Synology DSM'),)),
    _r('qnap', A, 'QNAP QTS', {'titulo': r'\bqnap\b|\bqts\b'}, {'pista': 'qnap'},
       ejemplos=(({'titulo': 'QNAP Turbo NAS'}, 'QNAP QTS'),)),
    _r('truenas', A, 'TrueNAS', {'titulo': r'truenas|freenas'}, {'pista': 'truenas'},
       ejemplos=(({'titulo': 'TrueNAS'}, 'TrueNAS'),)),
    _r('netapp', A, 'NetApp ONTAP', {'titulo': r'netapp|ontap'}, {'pista': 'netapp'},
       ejemplos=(({'titulo': 'ONTAP System Manager'}, 'NetApp ONTAP'),)),
    _r('unisphere', A, 'Dell Unisphere', {'titulo': r'unisphere'},
       ejemplos=(({'titulo': 'Unisphere'}, 'Dell Unisphere'),)),
    _r('powervault', A, 'Dell PowerVault', {'titulo': r'powervault'},
       ejemplos=(({'titulo': 'PowerVault Manager'}, 'Dell PowerVault'),)),
    _r('msa', A, 'HPE MSA', {'titulo': r'msa storage|storage management utility'},
       ejemplos=(({'titulo': 'HPE MSA Storage Management Utility'}, 'HPE MSA'),)),
    _r('minio', A, 'MinIO', {'titulo': r'minio'}, {'servidor': r'minio'}, ejemplos=(({'servidor': 'MinIO'}, 'MinIO'),)),

    # -------------------------------------------------------------------- cámaras y vídeo
    _r('hikvision', V, 'Hikvision', {'titulo': r'hikvision'}, {'pista': 'hikvision'},
       {'servidor': r'app-webs|dnvrs-webs|hikvision'}, ejemplos=(({'servidor': 'App-webs/'}, 'Hikvision'),)),
    _r('dahua', V, 'Dahua', {'titulo': r'dahua'}, {'pista': 'dahua'}, ejemplos=(({'pistas': ('dahua',)}, 'Dahua'),)),
    _r('axis', V, 'Axis', {'titulo': r'\baxis\b'}, {'pista': 'axis'},
       ejemplos=(({'titulo': 'AXIS P1455-LE'}, 'Axis'),)),

    # -------------------------------------------------------------------- telefonía
    _r('3cx', T, '3CX', {'titulo': r'\b3cx\b'}, {'pista': '3cx'}, ejemplos=(({'titulo': '3CX Webclient'}, '3CX'),)),
    _r('freepbx', T, 'FreePBX', {'titulo': r'freepbx'}, {'pista': 'freepbx'},
       ejemplos=(({'titulo': 'FreePBX Administration'}, 'FreePBX'),)),
    _r('issabel', T, 'Issabel / Elastix', {'titulo': r'issabel|elastix'},
       ejemplos=(({'titulo': 'Issabel'}, 'Issabel / Elastix'),)),
    _r('yealink', T, 'Teléfono Yealink', {'titulo': r'yealink'}, {'pista': 'yealink'},
       ejemplos=(({'titulo': 'Yealink T46U Phone'}, 'Teléfono Yealink'),)),
    _r('grandstream', T, 'Grandstream', {'titulo': r'grandstream'}, {'pista': 'grandstream'},
       ejemplos=(({'titulo': 'Grandstream Device Configuration'}, 'Grandstream'),)),
    _r('polycom', T, 'Polycom', {'titulo': r'polycom'}, {'pista': 'polycom'},
       ejemplos=(({'titulo': 'Polycom - SoundPoint IP Configuration Utility'}, 'Polycom'),)),

    # -------------------------------------------------------------------- climatización e industrial
    _r('simatic', Z, 'Siemens SIMATIC', {'titulo': r'simatic'}, {'pista': 'simatic'},
       ejemplos=(({'titulo': 'SIMATIC S7-1200'}, 'Siemens SIMATIC'),)),
    _r('niagara', Z, 'Niagara', {'titulo': r'niagara'}, {'servidor': r'niagara'}, {'pista': 'niagara'},
       ejemplos=(({'servidor': 'Niagara Web Server/4.10'}, 'Niagara'),)),
    _r('carel', Z, 'Carel pCOWeb', {'titulo': r'pcoweb|\bcarel\b'}, {'pista': 'carel'},
       ejemplos=(({'titulo': 'pCOWeb'}, 'Carel pCOWeb'),)),
    _r('moxa', Z, 'Moxa', {'titulo': r'\bmoxa\b'}, {'pista': 'moxa'},
       ejemplos=(({'titulo': 'MOXA NPort 5110'}, 'Moxa'),)),
    _r('wago', Z, 'WAGO', {'titulo': r'\bwago\b'}, {'pista': 'wago'},
       ejemplos=(({'titulo': 'WAGO Web-Based Management'}, 'WAGO'),)),

    # -------------------------------------------------------------------- paneles de administración
    _r('webmin', P, 'Webmin', {'titulo': r'webmin|usermin'}, {'servidor': r'miniserv'}, {'pista': 'webmin'},
       {'servicio': r'\bwebmin\b', '_confianza': MEDIA},
       ejemplos=(({'servidor': 'MiniServ/2.105'}, 'Webmin'),)),
    _r('cockpit', P, 'Cockpit', {'titulo': r'\bcockpit\b'}, {'pista': 'cockpit'},
       ejemplos=(({'titulo': 'Cockpit'}, 'Cockpit'),)),
    _r('portainer', P, 'Portainer', {'titulo': r'portainer'}, {'pista': 'portainer'},
       ejemplos=(({'titulo': 'Portainer'}, 'Portainer'),)),
    _r('phpmyadmin', P, 'phpMyAdmin', {'titulo': r'phpmyadmin'}, {'pista': 'phpmyadmin'},
       ejemplos=(({'titulo': 'phpMyAdmin'}, 'phpMyAdmin'),)),
    _r('pgadmin', P, 'pgAdmin', {'titulo': r'pgadmin'}, ejemplos=(({'titulo': 'pgAdmin 4'}, 'pgAdmin'),)),
    _r('plesk', P, 'Plesk', {'titulo': r'\bplesk\b'}, ejemplos=(({'titulo': 'Plesk Obsidian'}, 'Plesk'),)),
    _r('cpanel', P, 'cPanel', {'titulo': r'cpanel|webhost manager'},
       ejemplos=(({'titulo': 'cPanel Login'}, 'cPanel'),)),
    _r('wac', P, 'Windows Admin Center', {'titulo': r'windows admin center'},
       ejemplos=(({'titulo': 'Windows Admin Center'}, 'Windows Admin Center'),)),
    _r('k8s_dashboard', P, 'Kubernetes Dashboard', {'titulo': r'kubernetes dashboard'},
       ejemplos=(({'titulo': 'Kubernetes Dashboard'}, 'Kubernetes Dashboard'),)),
    _r('rancher', P, 'Rancher', {'titulo': r'\brancher\b'}, ejemplos=(({'titulo': 'Rancher'}, 'Rancher'),)),

    # -------------------------------------------------------------------- monitorización
    _r('zabbix', M, 'Zabbix', {'titulo': r'zabbix'}, {'pista': 'zabbix'}, ejemplos=(({'titulo': 'Zabbix'}, 'Zabbix'),)),
    _r('grafana', M, 'Grafana', {'titulo': r'grafana'}, {'pista': 'grafana'},
       ejemplos=(({'titulo': 'Grafana'}, 'Grafana'),)),
    _r('prometheus', M, 'Prometheus', {'titulo': r'prometheus'}, {'pista': 'prometheus'},
       ejemplos=(({'titulo': 'Prometheus Time Series Collection and Processing Server'}, 'Prometheus'),)),
    _r('nagios', M, 'Nagios', {'titulo': r'nagios'}, {'pista': 'nagios'},
       ejemplos=(({'titulo': 'Nagios Core'}, 'Nagios'),)),
    _r('icinga', M, 'Icinga', {'titulo': r'icinga'}, {'pista': 'icinga'},
       ejemplos=(({'titulo': 'Icinga Web 2 Login'}, 'Icinga'),)),
    _r('kibana', M, 'Kibana', {'titulo': r'kibana'}, {'pista': 'kibana'}, {'servicio': r'kibana', '_confianza': MEDIA},
       ejemplos=(({'servicio': 'kibana'}, 'Kibana'),)),
    _r('prtg', M, 'PRTG', {'titulo': r'\bprtg\b'}, {'servidor': r'\bprtg\b'},
       ejemplos=(({'titulo': 'Welcome | PRTG Network Monitor'}, 'PRTG'),)),
    _r('checkmk', M, 'Checkmk', {'titulo': r'checkmk|check_mk'},
       ejemplos=(({'titulo': 'Checkmk Local site'}, 'Checkmk'),)),
    _r('librenms', M, 'LibreNMS', {'titulo': r'librenms'}, ejemplos=(({'titulo': 'LibreNMS'}, 'LibreNMS'),)),
    _r('observium', M, 'Observium', {'titulo': r'observium'}, ejemplos=(({'titulo': 'Observium'}, 'Observium'),)),
    _r('uptime_kuma', M, 'Uptime Kuma', {'titulo': r'uptime kuma'},
       ejemplos=(({'titulo': 'Uptime Kuma'}, 'Uptime Kuma'),)),
    _r('netdata', M, 'Netdata', {'titulo': r'netdata'}, ejemplos=(({'titulo': 'netdata dashboard'}, 'Netdata'),)),

    # -------------------------------------------------------------------- servidores de aplicaciones
    _r('tomcat', S, 'Apache Tomcat', {'titulo': r'apache tomcat'}, {'servidor': r'apache-coyote|tomcat'},
       confianza=MEDIA, ejemplos=(({'servidor': 'Apache-Coyote/1.1'}, 'Apache Tomcat'),)),
    _r('wildfly', S, 'WildFly / JBoss', {'titulo': r'wildfly|jboss'}, {'servidor': r'wildfly|jboss'},
       confianza=MEDIA, ejemplos=(({'titulo': 'Welcome to WildFly'}, 'WildFly / JBoss'),)),
    _r('weblogic', S, 'Oracle WebLogic', {'titulo': r'weblogic'}, {'servidor': r'weblogic'}, confianza=MEDIA,
       ejemplos=(({'titulo': 'Oracle WebLogic Server Administration Console'}, 'Oracle WebLogic'),)),
    _r('websphere', S, 'IBM WebSphere', {'titulo': r'websphere'}, {'servidor': r'websphere'}, confianza=MEDIA,
       ejemplos=(({'servidor': 'WebSphere Application Server/9.0'}, 'IBM WebSphere'),)),
    _r('glassfish', S, 'GlassFish / Payara', {'titulo': r'glassfish|payara'}, {'servidor': r'glassfish|payara'},
       confianza=MEDIA, ejemplos=(({'servidor': 'Payara Server 6'}, 'GlassFish / Payara'),)),
    _r('jetty', S, 'Jetty', {'servidor': r'\bjetty\b'}, confianza=MEDIA,
       ejemplos=(({'servidor': 'Jetty(9.4.z)'}, 'Jetty'),)),

    # -------------------------------------------------------------------- servicios de Windows (no son una web)
    # lo que Windows sirve con HTTP.sys (su Server: Microsoft-HTTPAPI/2.0) sin ser una página: WSD y WinRM en sus
    # puertos (escaner/webs.NO_SON_WEB: ya no se leen; estas son las de antes, con lo guardado) y, en cualquier puerto,
    # HTTP.sys sin ninguna web (su 404 o su 503, sin título o con el de su página de error)
    _r('wsd', W, 'WSD (dispositivos de Windows)', {'puerto': {5357, 5358}, 'servidor': r'^microsoft-httpapi\b'},
       ejemplos=(({'puerto': 5357, 'servidor': 'Microsoft-HTTPAPI/2.0', 'codigo': 503,
                   'titulo': 'Service Unavailable'}, 'WSD (dispositivos de Windows)'),)),
    _r('winrm', W, 'WinRM', {'puerto': {5985, 5986, 47001}, 'servidor': r'^microsoft-httpapi\b'},
       ejemplos=(({'puerto': 5985, 'servidor': 'Microsoft-HTTPAPI/2.0', 'codigo': 404, 'titulo': 'Not Found'},
                  'WinRM'),
                 ({'puerto': 47001, 'servidor': 'Microsoft-HTTPAPI/2.0', 'codigo': 404}, 'WinRM'))),
    _r('httpsys', W, 'HTTP.sys sin web',
       {'servidor': r'^microsoft-httpapi\b', 'codigo': {404, 503}, 'titulo': r'^(?:not found|service unavailable)?$'},
       confianza=MEDIA,
       ejemplos=(({'puerto': 80, 'servidor': 'Microsoft-HTTPAPI/2.0', 'codigo': 404, 'titulo': 'Not Found'},
                  'HTTP.sys sin web'),
                 ({'puerto': 8530, 'servidor': 'Microsoft-HTTPAPI/2.0', 'codigo': 503}, 'HTTP.sys sin web'))),

    # -------------------------------------------------------------------- las de poca confianza (una palabra suelta)
    _r('impresora', I, 'Impresora', {'titulo': r'\bprinter\b|\bimpresora\b'}, {'puerto': {631}}, confianza=BAJA,
       ejemplos=(({'titulo': 'Network Printer'}, 'Impresora'),)),
    _r('sai', E, 'SAI o PDU', {'titulo': r'\bups\b|\bsai\b|\bpdu\b'}, confianza=BAJA,
       ejemplos=(({'titulo': 'UPS Web Interface'}, 'SAI o PDU'),)),
    _r('camara', V, 'Cámara IP', {'titulo': r'network camera|ip camera|\bnvr\b|\bdvr\b|c[aá]mara'}, confianza=BAJA,
       ejemplos=(({'titulo': 'Network Camera'}, 'Cámara IP'),)),
    _r('industrial', Z, 'Equipo industrial', {'titulo': r'\bplc\b|scada|\bhmi\b|bacnet|climatizaci[oó]n'},
       confianza=BAJA, ejemplos=(({'titulo': 'HMI Panel'}, 'Equipo industrial'),)),
    _r('bmc', G, 'BMC', {'titulo': r'\bbmc\b|\bipmi\b'}, confianza=BAJA, familia='bmc',
       ejemplos=(({'titulo': 'BMC Login'}, 'BMC'),)),
)


_COMPILADAS = {}


def _expresion(texto):
    e = _COMPILADAS.get(texto)
    if e is None:
        e = _COMPILADAS[texto] = re.compile(texto)
    return e


def _casa(alternativa, datos, textos):
    """None si no casa; si casa, la versión que saca (el grupo «n» de alguna de sus expresiones) o ''."""
    n = ''
    for campo, condicion in alternativa.items():
        if campo.startswith('_'):
            continue
        if campo == 'pista':
            if condicion not in datos.pistas:
                return None
            continue
        if campo in ('puerto', 'codigo'):
            if getattr(datos, campo) not in condicion:
                return None
            continue
        m = _expresion(condicion).search(textos[campo])
        if m is None:
            return None
        n = n or (m.groupdict().get('n') or '')
    return n


def _producto(regla, n):
    if n:
        return regla.producto.replace('{n}', n)
    return re.sub(r'\s*\{n\}', '', regla.producto)


def clasifica(datos):
    """La Clasificacion de una web (ver el principio del módulo): la de la primera regla de REGLAS que casa, con los
    identificadores que salen de su familia (identificadores); sin ninguna, SIN_CLASIFICAR."""
    textos = {campo: (sacar(datos) or '').lower() for campo, sacar in CAMPOS.items()}
    for regla in REGLAS:
        for alternativa in regla.si:
            n = _casa(alternativa, datos, textos)
            if n is not None:
                c = Clasificacion(categoria=regla.categoria, producto=_producto(regla, n),
                                  confianza=alternativa.get('_confianza', regla.confianza), familia=regla.familia,
                                  regla=regla.clave)
                if regla.categoria == GESTION:
                    c.identificadores = identificadores(datos, regla.familia)
                return c
    return Clasificacion(categoria=SIN_CLASIFICAR)


def extra(clasificacion):
    """Lo que se pide además a su gestión remota (EXTRA), si es una que se conoce: las rutas, en su orden."""
    if clasificacion.categoria != GESTION:
        return ()
    return EXTRA.get(clasificacion.familia, ())


# --------------------------------------------------------------------------------------- los identificadores
# el nombre DNS de fábrica de la gestión remota, con el nº de serie del servidor: «idrac-» y su etiqueta de servicio
# (las de Dell tienen 7 caracteres: guía del iDRAC, «DNS RAC Name», idrac-<etiqueta de servicio>) e «ILO» y su nº de
# serie (los de HPE, 10)
DE_FABRICA = {'idrac': re.compile(r'(?<![a-z0-9])idrac-([a-z0-9]{7})(?![a-z0-9])'),
              'ilo': re.compile(r'(?<![a-z0-9])ilo([a-z0-9]{10})(?![a-z0-9])')}
_SERIE = re.compile(r'[A-Z0-9][A-Z0-9-]{3,%d}' % (LARGO_SERIE - 1))
_CN = re.compile(r'(?:^|,)cn=([^,|]+)')


def serie(texto):
    """Un nº de serie leído, limpio: sin espacios, en mayúsculas y solo con letras, cifras y «-» ('' si no lo
    parece)."""
    texto = re.sub(r'\s+', '', _limpio(texto, LARGO_SERIE * 2)).upper()
    return texto if _SERIE.fullmatch(texto) and re.search('[0-9]', texto) else ''


def _de_fabrica(familia, datos):
    """(nº de serie, de dónde) del nombre de fábrica de la gestión remota: en su certificado, en sus nombres DNS o en
    su título."""
    patron = DE_FABRICA.get(familia)
    if patron is None:
        return '', ''
    for fuente, textos in (('certificado', [datos.sujeto, *datos.nombres_certificado]), ('nombre', datos.nombres),
                           ('titulo', [datos.titulo])):
        for texto in textos:
            m = patron.search(str(texto or '').lower())
            if m and (encontrado := serie(m.group(1))):
                return encontrado, fuente
    return '', ''


def _nombre_del_certificado(datos):
    """El nombre de la gestión remota en su certificado (su CN, si es un nombre de máquina y no una IP)."""
    m = _CN.search(datos.sujeto.lower())
    nombre = m.group(1).strip() if m else ''
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,252}', nombre) or re.fullmatch(r'[0-9.]+', nombre):
        return ''
    return nombre


def identificadores(datos, familia=''):
    """Lo que dice de su servidor la gestión remota, sin entrar: {num_serie, modelo, nombre (el del servidor),
    nombre_bmc (el de la propia gestión remota), firmware, fuentes: {clave: de dónde}}, solo lo que se sabe. Primero
    lo de sus lecturas (Redfish, el XML del iLO), después su nombre de fábrica (en el certificado, sus nombres DNS o su
    título)."""
    salida, fuentes = {}, {}
    gestion = datos.gestion or {}
    for clave in ('num_serie', 'modelo', 'nombre', 'nombre_bmc', 'firmware'):
        valor = gestion.get(clave) or ''
        if clave == 'num_serie':
            valor = serie(valor)
        if valor:
            salida[clave] = valor
            fuentes[clave] = (gestion.get('fuentes') or {}).get(clave, '')
    if 'num_serie' not in salida:
        encontrado, fuente = _de_fabrica(familia, datos)
        if encontrado:
            salida['num_serie'], fuentes['num_serie'] = encontrado, fuente
    if 'nombre_bmc' not in salida and (nombre := _nombre_del_certificado(datos)):
        salida['nombre_bmc'], fuentes['nombre_bmc'] = nombre, 'certificado'
    if salida:
        salida['fuentes'] = {k: v for k, v in fuentes.items() if v}
    return salida


# ------------------------------------------------------------------------- lo que responde la gestión remota
def _texto_json(valor):
    return _limpio(valor) if isinstance(valor, (str, int, float)) and not isinstance(valor, bool) else ''


def de_redfish(datos):
    """Lo que dice la raíz de Redfish (/redfish/v1/, sin entrar): {fabricante, producto, num_serie
    (Oem.Dell.ServiceTag), nombre_bmc (Oem.Hpe.Manager[0]: FQDN o HostName), producto (ManagerType, si lo dice),
    firmware, nombre (Oem.Hpe.Sessions.ServerName)}, solo lo que trae; {} si no es JSON o no se entiende.
    GESTION_MAXIMO bytes como mucho."""
    if not datos or len(datos) > GESTION_MAXIMO:
        return {}
    try:
        raiz = json.loads(bytes(datos).decode('utf-8', errors='replace'))
    except (ValueError, RecursionError):
        return {}
    if not isinstance(raiz, dict):
        return {}
    salida = {'fabricante': _texto_json(raiz.get('Vendor')), 'producto': _texto_json(raiz.get('Product'))}
    oem = raiz.get('Oem') if isinstance(raiz.get('Oem'), dict) else {}
    dell = oem.get('Dell') if isinstance(oem.get('Dell'), dict) else {}
    salida['num_serie'] = serie(_texto_json(dell.get('ServiceTag')))
    hpe = next((oem[c] for c in ('Hpe', 'Hp') if isinstance(oem.get(c), dict)), {})
    gestores = hpe.get('Manager') if isinstance(hpe.get('Manager'), list) else []
    gestor = gestores[0] if gestores and isinstance(gestores[0], dict) else {}
    salida['nombre_bmc'] = _texto_json(gestor.get('FQDN')) or _texto_json(gestor.get('HostName'))
    if tipo := _texto_json(gestor.get('ManagerType')):
        salida['producto'] = tipo
    salida['firmware'] = _texto_json(gestor.get('ManagerFirmwareVersion'))
    sesiones = hpe.get('Sessions') if isinstance(hpe.get('Sessions'), dict) else {}
    salida['nombre'] = _texto_json(sesiones.get('ServerName'))
    return {k: v for k, v in salida.items() if v}


def de_xmldata(datos):
    """Lo que dice el XML del iLO a quien no ha entrado (/xmldata?item=all): {num_serie (HSI/SBSN), modelo (HSI/SPN),
    producto (MP/PN), firmware (MP/FWRI)}, solo lo que trae; {} si no se entiende. Sin DTD ni entidades (uno con ellas
    no se lee) y GESTION_MAXIMO bytes como mucho."""
    import xml.etree.ElementTree as ET
    if not datos or len(datos) > GESTION_MAXIMO:
        return {}
    datos = bytes(datos)
    if b'<!' in datos.replace(b'<![CDATA[', b''):
        return {}
    try:
        raiz = ET.fromstring(datos)
    except (ET.ParseError, ValueError):
        return {}
    if raiz.tag.upper() != 'RIMP':
        return {}

    def de(ruta):
        nodo = raiz.find(ruta)
        return _limpio(nodo.text) if nodo is not None and nodo.text else ''
    salida = {'num_serie': serie(de('HSI/SBSN')), 'modelo': de('HSI/SPN'), 'producto': de('MP/PN'),
              'firmware': de('MP/FWRI')}
    if salida['producto']:
        salida['fabricante'] = 'HPE'
    return {k: v for k, v in salida.items() if v}


def junta(lecturas):
    """Lo de varias lecturas de la gestión remota ([(fuente, dict)]), en un dict de CLAVES_GESTION (lo primero que dice
    cada cosa) con sus fuentes: {clave: valor, ..., 'fuentes': {clave: fuente}}; {} si ninguna dice nada."""
    salida, fuentes = {}, {}
    for fuente, leido in lecturas:
        for clave in CLAVES_GESTION:
            if leido.get(clave) and clave not in salida:
                salida[clave], fuentes[clave] = leido[clave], fuente
    if salida:
        salida['fuentes'] = fuentes
    return salida


def gestion_valida(valor):
    """Lo de las lecturas de la gestión remota (junta) que llega de un informe o de lo guardado, limpio: solo
    CLAVES_GESTION (textos) y sus fuentes (de FUENTES); {} si no es un dict."""
    if not isinstance(valor, dict):
        return {}
    salida = {}
    for clave in CLAVES_GESTION:
        texto = valor.get(clave)
        if isinstance(texto, str) and (texto := _limpio(texto)):
            salida[clave] = serie(texto) if clave == 'num_serie' else texto
    salida = {k: v for k, v in salida.items() if v}
    fuentes = valor.get('fuentes') if isinstance(valor.get('fuentes'), dict) else {}
    fuentes = {k: v for k, v in fuentes.items() if k in salida and v in FUENTES}
    if salida and fuentes:
        salida['fuentes'] = fuentes
    return salida


# --------------------------------------------------------------------- el nombre del servidor de un BMC
# lo que lleva el nombre de una gestión remota además del de su servidor: «srv01-idrac», «srv01-ilo», «idrac-srv01»,
# «srv01-bmc», «srv01-mgmt»...
AFIJOS = r'idrac|ilo|ilom|bmc|ipmi|imm|xcc|irmc|cimc|mgmt|mgt|oob|drac|rmc'
_DETRAS = re.compile(r'^(?P<base>[a-z0-9][a-z0-9_-]*?)[-_.](?:%s)[0-9]?$' % AFIJOS)
_DELANTE = re.compile(r'^(?:%s)[-_.](?P<base>[a-z0-9][a-z0-9_-]*)$' % AFIJOS)


def servidor_de(nombre):
    """El nombre corto del servidor que dice el de su gestión remota («srv01-idrac.example.org» → «srv01»), o ''. No el
    nombre de fábrica (idrac-<etiqueta de servicio>: eso es su nº de serie)."""
    corto = str(nombre or '').strip().lower().split('.')[0]
    if not corto or any(p.fullmatch(corto) for p in DE_FABRICA.values()):
        return ''
    for patron in (_DETRAS, _DELANTE):
        m = patron.fullmatch(corto)
        if m and len(m.group('base')) >= 2:
            return m.group('base').rstrip('-_.')
    return ''
