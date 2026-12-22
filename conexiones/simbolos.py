"""
Los símbolos de las máquinas en el mapa de la red (conexiones/mapa.py) y en la vista de cables (conexiones/diagrama.py):
qué es cada una, en qué plataforma funciona y quién la fabrica.

- El icono: el de su categoría (nucleo/iconos.py, el mismo que en el menú y en las listas); las virtuales, el de
  máquina virtual.
- La plataforma (Proxmox VE, VMware ESXi, Hyper-V, TrueNAS, pfSense, Synology DSM...): si se sabe, su logo va en grande
  y el icono de la máquina pasa a una insignia pequeña, arriba a la izquierda (así no se pierde lo que es). Sale de lo
  que ya hay en el inventario, por este orden, y manda la primera que la nombra:
    1. el clúster de una física (el de un hipervisor), si no está retirado;
    2. su sistema operativo;
    3. una aplicación desplegada en ella (o el software sobre el que va el despliegue), si no está retirada;
    4. su software instalado;
    5. un puerto abierto que el escáner reconoce (el 8006, «proxmox»: escaner/puertos.SERVICIOS), solo de una física
       de servidores o aún sin categoría (un PC con VMware Workstation abre el 902 y no es un hipervisor);
    6. el título o la cabecera Server de una web encontrada en ella, si no está descartada.
  De una aplicación, un software o una web solo cuenta lo que es la plataforma, no lo que solo la nombra: su nombre (o
  un trozo del título de la web) empieza por la plataforma («Proxmox VE 8», «pve-manager», «pve1 - Proxmox Virtual
  Environment») y no es un agente, un cliente o una página sobre ella («VMware Tools», «proxmox-backup-client»,
  «Synology Drive Client», «Wiki - Guía de Proxmox»: es_el_producto, de_la_web). Una máquina virtual solo lleva un
  hipervisor (Proxmox VE, VMware, Hyper-V, Nutanix) si lo dice su sistema operativo: lo demás es de su anfitrión.
  Lo que la delata va en la ficha del mapa y en el title de la vista de cables: «Proxmox VE (puerto 8006 abierto)».
  Solo con lo que puede ver quien mira (PERMISOS): sin ver el software instalado, ni su logo ni su nombre.
- El sistema operativo general (Windows, Debian, Ubuntu, Red Hat...), si no hay plataforma: su logo en la insignia de
  arriba a la izquierda (el icono de la máquina sigue en grande: un mapa con cien PCs con Windows no se llena de
  logos de Windows). Solo sale del sistema operativo de la máquina (su nombre o, si no se reconoce, su familia), y
  solo a quien puede ver las máquinas.
- El fabricante de su modelo: una insignia arriba a la derecha con su logo, o con sus iniciales si no hay logo
  (con licencia) de esa marca. Si es el mismo logo que el de la plataforma o el del sistema (un Synology con DSM, un
  Cisco con IOS), no se repite.

Todo se calcula con un número fijo de consultas, sean cuantas sean las máquinas (de_maquinas: cuatro como mucho,
además de lo que ya leen el mapa y la vista de cables con select_related).

Los dibujos son SVG de Tabler Icons (MIT) y de Simple Icons (CC0, solo los que no traen otra licencia), copiados tal
cual de npm con su versión exacta en static/conexiones/iconos, con su huella (huellas.sha256) y la nota de sus
licencias (LICENCIAS.md). Los baja y comprueba docker/vendor/iconos.py. Las marcas son de sus dueños: aquí solo dicen
qué producto es cada cosa. El servidor manda los trazos (solo los que se usan): el mapa los pinta en un canvas y la
vista de cables los pone una vez como <symbol>. Nada sale a internet.
"""
import functools
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path

CARPETA = Path(__file__).resolve().parent / 'static' / 'conexiones' / 'iconos'
VERSION_TABLER = '3.55.0'           # la de la fuente de iconos del Dockerfile
VERSION_SIMPLE_ICONS = '16.41.0'


@dataclass(frozen=True)
class Logo:
    """Una plataforma, un sistema operativo o una marca: su nombre, su dibujo (ti-... de Tabler, si-... de Simple
    Icons; '' si no hay ninguno con licencia), el color de la marca y las palabras que la nombran. Cada palabra vale
    al principio de una palabra del texto («windows» casa con «Windows10»); con un espacio al final, solo entera
    («hp »: no casa con «HPE»). De una plataforma, además, sus firmas: los nombres del producto en sí, con los que
    empieza el nombre de su software («Proxmox VE 8», «pve-manager»; es_el_producto). Sin firmas, sus palabras."""
    clave: str
    nombre: str
    dibujo: str
    color: str
    palabras: tuple
    firmas: tuple = ()


def _logo(clave, nombre, dibujo, color, *palabras, firmas=()):
    return Logo(clave, nombre, dibujo, color, palabras, firmas)


# las plataformas: su logo va en grande. Primero las más concretas («proxmox backup» antes que «proxmox»). Las firmas,
# las de las que tienen programas que no son ellas con el mismo nombre delante («Proxmox Mail Gateway», «VMware
# Workstation», «Synology Drive», «QNAP Qfinder»). De Proxmox, solo el paquete de cada producto: los demás con su
# nombre delante van también en los otros («proxmox-backup-file-restore» y «proxmox-backup-restore-image», en todo
# Proxmox VE; «pve-xtermjs» y «pve-firmware», en Proxmox Backup Server y en Proxmox Mail Gateway)
PLATAFORMAS = (
    _logo('proxmox-backup', 'Proxmox Backup Server', 'si-proxmox', 'E57000', 'proxmox backup',
          firmas=('proxmox backup server',)),
    _logo('proxmox', 'Proxmox VE', 'si-proxmox', 'E57000', 'proxmox', 'pve ',
          firmas=('proxmox ve', 'proxmox virtual environment', 'pve manager')),
    _logo('esxi', 'VMware ESXi', 'si-vmware', '607078', 'esxi', 'vsphere hypervisor',
          firmas=('vmware esxi', 'esxi', 'vmware vsphere hypervisor', 'vsphere hypervisor')),
    _logo('vmware', 'VMware', 'si-vmware', '607078', 'vmware', 'vsphere', 'vcenter',
          firmas=('vmware vcenter', 'vmware vsphere', 'vcenter', 'vsphere')),
    _logo('hyperv', 'Hyper-V', 'ti-brand-windows', '0078D4', 'hyper v', 'hyperv',
          firmas=('hyper v server', 'microsoft hyper v')),
    _logo('nutanix', 'Nutanix', 'si-nutanix', '024DA1', 'nutanix', 'ahv ',
          firmas=('nutanix aos', 'nutanix ahv', 'nutanix acropolis', 'ahv')),
    _logo('kubernetes', 'Kubernetes', 'si-kubernetes', '326CE5', 'kubernetes', 'k8s ', 'k3s '),
    _logo('truenas', 'TrueNAS', 'si-truenas', '0095D5', 'truenas'),
    _logo('freenas', 'FreeNAS', 'si-freenas', '343434', 'freenas'),
    _logo('unraid', 'Unraid', 'si-unraid', 'F15A2C', 'unraid'),
    _logo('openmediavault', 'openmediavault', 'si-openmediavault', '5DACDF', 'openmediavault'),
    _logo('pfsense', 'pfSense', 'si-pfsense', '212121', 'pfsense'),
    _logo('opnsense', 'OPNsense', 'si-opnsense', 'E44A20', 'opnsense'),
    _logo('openwrt', 'OpenWrt', 'si-openwrt', '00B5E2', 'openwrt'),
    _logo('synology', 'Synology DSM', 'si-synology', 'B5B5B6', 'synology', 'diskstation', 'rackstation',
          firmas=('synology dsm', 'synology diskstation', 'synology rackstation', 'synology nas', 'diskstation',
                  'rackstation')),
    _logo('qnap', 'QNAP QTS', 'si-qnap', '0C2E82', 'qnap', 'qts ', 'quts',
          firmas=('qnap qts', 'qnap quts', 'qts', 'quts')),
)
# las que son un hipervisor: una máquina virtual solo las lleva si lo dice su sistema operativo (una virtualización
# anidada); su software («VMware Tools», «hyperv-daemons»), sus puertos y sus webs son los de su anfitrión
HIPERVISORES = frozenset(('proxmox', 'esxi', 'vmware', 'hyperv', 'nutanix'))
# las palabras de lo que acompaña o usa una plataforma sin serlo: los agentes y las herramientas de las máquinas
# virtuales («VMware Tools», «hyperv-daemons»), los clientes («proxmox-backup-client», «Synology Drive Client»), los
# programas de escritorio («VMware Workstation», «VMware Horizon Client») y las páginas que hablan de ella («Wiki -
# Proxmox VE», «Proxmox VE Helper-Scripts»). Un nombre con una de ellas no es la plataforma
NO_ES_EL_PRODUCTO = frozenset((
    'client', 'clients', 'cliente', 'clientes', 'agent', 'agente', 'tools', 'tool', 'herramientas', 'utilities',
    'daemon', 'daemons', 'guest', 'invitado', 'drive', 'driver', 'drivers', 'additions', 'workstation', 'player',
    'fusion', 'horizon', 'remote', 'viewer', 'plugin', 'plug', 'connector', 'exporter', 'sdk', 'cli', 'powercli',
    'converter', 'assistant', 'uploader', 'explorer', 'helper', 'scripts', 'wiki', 'docs', 'documentation',
    'documentacion', 'manual', 'guide', 'guia', 'tutorial', 'forum', 'foro'))
# las de una página que habla de una plataforma: un título con una de ellas suelta no es la plataforma, aunque otro
# de sus trozos lo sea («Wiki - Proxmox VE»). Las demás de NO_ES_EL_PRODUCTO, solo en su trozo; y estas, si van
# pegadas a otras: es el nombre de la máquina («NAS-CLIENTES - Synology DiskStation», «TrueNAS - nas-docs»)
SOBRE_EL_PRODUCTO = frozenset(('wiki', 'docs', 'documentation', 'documentacion', 'manual', 'guide', 'guia', 'tutorial',
                               'forum', 'foro'))
# la cabecera Server de una plataforma, que no empieza por su nombre -> la plataforma
SERVIDORES = (('pve api daemon', 'proxmox'),)
# lo que puede seguir al nombre de una plataforma y no cambia de qué producto es: su versión («Proxmox 8», «7u3»)
VERSION = re.compile(r'v?[0-9][a-z0-9]*')
# los trozos del título de una web: «pve1 - Proxmox Virtual Environment», «Login | OPNsense», «Tower/Login»
TROZOS_TITULO = re.compile(r'\s+[-–—]\s+|\s*[|·•»:/]\s*')
# lo que separa las palabras sueltas de un trozo del título: todo menos letras, números y lo que va dentro de un
# nombre de máquina (guiones, puntos, guiones bajos: «nas-docs», «docs.example.org» son una sola, y no van sueltas)
SUELTAS = re.compile(r'[^\w.-]+')
# el nombre de un programa con su extensión, que es esa palabra («Wiki.js», el título de cada página de su wiki)
CON_EXTENSION = re.compile(r'([^\W_]+)\.js', re.I)

# los sistemas operativos generales y los firmwares de red: su logo va en una insignia. Primero los más concretos
# («windows server» antes que «windows», «cisco ios» antes que «ios»); Linux, al final
SISTEMAS = (
    _logo('windows-server', 'Windows Server', 'ti-brand-windows', '0078D4', 'windows server', 'windows 20'),
    _logo('windows', 'Windows', 'ti-brand-windows', '0078D4', 'windows', 'win7', 'win8', 'win10', 'win11'),
    _logo('ubuntu', 'Ubuntu', 'si-ubuntu', 'E95420', 'ubuntu', 'kubuntu', 'xubuntu', 'lubuntu'),
    _logo('debian', 'Debian', 'ti-brand-debian', 'A81D33', 'debian'),
    _logo('redhat', 'Red Hat', 'si-redhat', 'EE0000', 'red hat', 'redhat', 'rhel'),
    _logo('centos', 'CentOS', 'si-centos', '262577', 'centos'),
    _logo('almalinux', 'AlmaLinux', 'si-almalinux', '0F4266', 'almalinux', 'alma linux'),
    _logo('opensuse', 'openSUSE', 'si-opensuse', '73BA25', 'opensuse'),
    _logo('suse', 'SUSE', 'si-suse', '30BA78', 'suse', 'sles '),
    _logo('archlinux', 'Arch Linux', 'si-archlinux', '1793D1', 'arch linux', 'archlinux'),
    _logo('linuxmint', 'Linux Mint', 'si-linuxmint', '86BE43', 'linux mint', 'linuxmint'),
    _logo('kalilinux', 'Kali Linux', 'si-kalilinux', '557C94', 'kali '),
    _logo('manjaro', 'Manjaro', 'si-manjaro', '35BFA4', 'manjaro'),
    _logo('alpinelinux', 'Alpine Linux', 'si-alpinelinux', '0D597F', 'alpine'),
    _logo('raspberrypi-os', 'Raspberry Pi OS', 'si-raspberrypi', 'A22846', 'raspbian', 'raspberry pi os'),
    _logo('freebsd', 'FreeBSD', 'si-freebsd', 'AB2B28', 'freebsd'),
    _logo('openbsd', 'OpenBSD', 'si-openbsd', 'F2CA30', 'openbsd'),
    _logo('netbsd', 'NetBSD', 'si-netbsd', 'FF6600', 'netbsd'),
    _logo('cisco', 'Cisco IOS', 'si-cisco', '1BA0D7', 'cisco', 'ios xe', 'ios xr', 'nx os', 'nxos'),
    _logo('routeros', 'RouterOS', 'si-mikrotik', '293239', 'routeros', 'mikrotik'),
    _logo('fortios', 'FortiOS', 'si-fortinet', 'EE3124', 'fortios', 'fortinet', 'fortigate'),
    _logo('panos', 'PAN-OS', 'si-paloaltonetworks', 'F04E23', 'pan os', 'panos', 'palo alto'),
    _logo('junos', 'Junos', 'si-junipernetworks', '84B135', 'junos', 'juniper'),
    _logo('sonicos', 'SonicOS', 'si-sonicwall', 'FF791A', 'sonicos', 'sonicwall'),
    _logo('unifi', 'UniFi OS', 'si-ubiquiti', '0559C9', 'unifi', 'edgeos', 'airos', 'ubiquiti'),
    _logo('macos', 'macOS', 'si-apple', '000000', 'macos', 'mac os', 'os x', 'osx '),
    _logo('ios', 'iOS', 'si-apple', '000000', 'ios ', 'ipados'),
    _logo('android', 'Android', 'ti-brand-android', '3DDC84', 'android'),
    _logo('linux', 'Linux', 'si-linux', 'FCC624', 'linux', 'gnu '),
)
# la familia de un sistema operativo del catálogo cuyo nombre no se reconoce -> su logo
POR_FAMILIA = {'windows': 'windows', 'linux': 'linux', 'macos': 'macos', 'ios': 'ios', 'android': 'android'}

# los fabricantes. Los que no tienen dibujo ('') salen con sus iniciales; van aquí los que no se distinguirían solos
# («Hewlett Packard Enterprise» no es HP)
MARCAS = (
    _logo('hpe', 'HPE', '', '', 'hewlett packard enterprise', 'hpe ', 'aruba'),
    _logo('apc', 'APC', '', '', 'apc '),
    # ordenadores, servidores y componentes
    _logo('hp', 'HP', 'si-hp', '0096D6', 'hp ', 'hewlett'),
    _logo('dell', 'Dell', 'si-dell', '007DB8', 'dell'),
    _logo('lenovo', 'Lenovo', 'si-lenovo', 'E2231A', 'lenovo', 'thinkpad', 'thinkcentre'),
    _logo('apple', 'Apple', 'si-apple', '000000', 'apple '),
    _logo('microsoft', 'Microsoft', 'ti-brand-windows', '0078D4', 'microsoft'),
    _logo('asus', 'ASUS', 'si-asus', '000000', 'asus'),
    _logo('acer', 'Acer', 'si-acer', '83B81A', 'acer '),
    _logo('msi', 'MSI', 'si-msi', 'FF0000', 'msi ', 'micro star'),
    _logo('samsung', 'Samsung', 'si-samsung', '1428A0', 'samsung'),
    _logo('fujitsu', 'Fujitsu', 'si-fujitsu', 'FF0000', 'fujitsu'),
    _logo('toshiba', 'Toshiba', 'si-toshiba', 'FF0000', 'toshiba'),
    _logo('lg', 'LG', 'si-lg', 'A50034', 'lg '),
    _logo('sony', 'Sony', 'si-sony', '000000', 'sony '),
    _logo('panasonic', 'Panasonic', 'si-panasonic', '0049AB', 'panasonic'),
    _logo('framework', 'Framework', 'si-framework', '000000', 'framework computer'),
    _logo('system76', 'System76', 'si-system76', '585048', 'system76'),
    _logo('tuxedo', 'TUXEDO Computers', 'si-tuxedocomputers', '000000', 'tuxedo'),
    _logo('raspberrypi', 'Raspberry Pi', 'si-raspberrypi', 'A22846', 'raspberry'),
    _logo('supermicro', 'Supermicro', 'si-supermicro', '151F6D', 'supermicro', 'super micro'),
    _logo('intel', 'Intel', 'si-intel', '0071C5', 'intel '),
    _logo('amd', 'AMD', 'si-amd', 'ED1C24', 'amd ', 'advanced micro devices'),
    _logo('nvidia', 'NVIDIA', 'si-nvidia', '76B900', 'nvidia'),
    _logo('huawei', 'Huawei', 'si-huawei', 'FF0000', 'huawei'),
    _logo('xiaomi', 'Xiaomi', 'si-xiaomi', 'FF6900', 'xiaomi'),
    _logo('google', 'Google', 'si-google', '4285F4', 'google'),
    _logo('oneplus', 'OnePlus', 'si-oneplus', 'F5010C', 'oneplus'),
    _logo('motorola', 'Motorola', 'si-motorola', 'E1140A', 'motorola'),
    _logo('nokia', 'Nokia', 'si-nokia', '005AFF', 'nokia'),
    _logo('nec', 'NEC', 'si-nec', '1414A0', 'nec '),
    _logo('hitachi', 'Hitachi', 'si-hitachi', 'E60027', 'hitachi'),
    _logo('siemens', 'Siemens', 'si-siemens', '009999', 'siemens'),
    _logo('bosch', 'Bosch', 'si-bosch', 'EA0016', 'bosch'),
    # red y seguridad
    _logo('cisco', 'Cisco', 'si-cisco', '1BA0D7', 'cisco', 'meraki'),
    _logo('ubiquiti', 'Ubiquiti', 'si-ubiquiti', '0559C9', 'ubiquiti', 'unifi'),
    _logo('mikrotik', 'MikroTik', 'si-mikrotik', '293239', 'mikrotik', 'routerboard'),
    _logo('fortinet', 'Fortinet', 'si-fortinet', 'EE3124', 'fortinet', 'fortigate'),
    _logo('juniper', 'Juniper Networks', 'si-junipernetworks', '84B135', 'juniper'),
    _logo('paloalto', 'Palo Alto Networks', 'si-paloaltonetworks', 'F04E23', 'palo alto'),
    _logo('sonicwall', 'SonicWall', 'si-sonicwall', 'FF791A', 'sonicwall'),
    _logo('tplink', 'TP-Link', 'si-tplink', '4ACBD6', 'tp link', 'tplink'),
    _logo('netgear', 'NETGEAR', 'si-netgear', '2C262D', 'netgear'),
    _logo('linksys', 'Linksys', 'si-linksys', '000000', 'linksys'),
    _logo('glinet', 'GL.iNet', 'si-gldotinet', '636363', 'gl inet', 'glinet'),
    _logo('avm', 'AVM', 'si-avm', 'E2001A', 'avm ', 'fritz'),
    _logo('ericsson', 'Ericsson', 'si-ericsson', '0082F0', 'ericsson'),
    _logo('f5', 'F5', 'si-f5', 'E4002B', 'f5 '),
    # almacenamiento
    _logo('synology', 'Synology', 'si-synology', 'B5B5B6', 'synology'),
    _logo('qnap', 'QNAP', 'si-qnap', '0C2E82', 'qnap'),
    _logo('netapp', 'NetApp', 'si-netapp', '0067C5', 'netapp'),
    _logo('seagate', 'Seagate', 'si-seagate', '6EBE49', 'seagate'),
    _logo('kingston', 'Kingston', 'si-kingstontechnology', '000000', 'kingston'),
    # impresoras, teléfonos y lo demás
    _logo('epson', 'Epson', 'si-epson', '003399', 'epson'),
    _logo('kyocera', 'Kyocera', 'si-kyocera', 'DF0522', 'kyocera'),
    _logo('sharp', 'Sharp', 'si-sharp', '99CC00', 'sharp '),
    _logo('zebra', 'Zebra', 'si-zebratechnologies', '000000', 'zebra'),
    _logo('poly', 'Poly', 'si-poly', 'EB3C00', 'poly ', 'polycom', 'plantronics'),
    _logo('schneider', 'Schneider Electric', 'si-schneiderelectric', '3DCD58', 'schneider'),
)

# el servicio que el escáner pone a un puerto (escaner/puertos.SERVICIOS) -> la plataforma que lo abre
POR_SERVICIO = {'proxmox': 'proxmox', 'vmware-auth': 'vmware', 'hyper-v-consola': 'hyperv'}
# la plataforma de un clúster (maquinas.models.Plataforma) -> la suya
POR_CLUSTER = {'proxmox': 'proxmox', 'vmware': 'vmware', 'hyperv': 'hyperv', 'nutanix': 'nutanix',
               'kubernetes': 'kubernetes'}

# de dónde sale la plataforma, de más a menos fuerte
FUENTES = ('cluster', 'sistema', 'despliegue', 'software', 'puerto', 'web')
# el permiso para ver cada una: lo que no puede ver quien mira no cuenta (ni su logo, que también lo delataría: el de
# Proxmox de un puerto dice que el 8006 está abierto). El sistema operativo es un dato de la máquina (como su número de
# serie): sin ver las máquinas, ni su logo ni su nombre
PERMISOS = {'cluster': 'maquinas.view_cluster', 'sistema': 'maquinas.view_maquina',
            'despliegue': 'aplicaciones.view_despliegue', 'software': 'aplicaciones.view_softwareinstalado',
            'puerto': 'red.view_puertoabierto', 'web': 'descubrimiento.view_webencontrada'}
# las categorías de las que vale un puerto abierto (como el clúster, solo de una física): las de servidores y las
# que aún no tienen ('otro'); un PC con VMware Workstation (el 902) no es un hipervisor
TIPOS_CON_PUERTO = ('servidor', 'otro')

_PLATAFORMA = {p.clave: p for p in PLATAFORMAS}
_SISTEMA = {s.clave: s for s in SISTEMAS}
# los fondos del tema claro y del oscuro (--tblr-bg-surface de Tabler 1.8): el color de cada logo se ajusta a cada uno
FONDO_CLARO, FONDO_OSCURO = 'ffffff', '262626'
CONTRASTE = 3.0             # como poco, el de un gráfico (WCAG 1.4.11)
LETRAS_MOTIVO = 60          # lo que se cuenta de un título o de un nombre en el motivo; entero, nunca (va al title)


def iconos_de_tabler():
    """Los iconos de Tabler que van dibujados: los de las categorías (nucleo.iconos) y los de las marcas que usa. Uno
    que no está aquí (el propio que ponga el administrador) se pinta en el mapa con la fuente de iconos y, en la vista
    de cables, con el de su tipo."""
    from nucleo import iconos

    def planos(valores):
        for v in valores:
            yield from (v.values() if isinstance(v, dict) else (v,))
    base = set(planos([*iconos.POR_CATEGORIA.values(), *iconos.POR_TIPO.values(), iconos.SIN_CATEGORIA,
                       iconos.VIRTUAL, iconos.CLUSTER]))
    marcas = {x.dibujo for x in (*PLATAFORMAS, *SISTEMAS, *MARCAS) if x.dibujo.startswith('ti-')}
    return base | marcas


def necesarios():
    """Los nombres de todos los dibujos que van en static/conexiones/iconos: (de Tabler, de Simple Icons)."""
    logos = {x.dibujo for x in (*PLATAFORMAS, *SISTEMAS, *MARCAS) if x.dibujo}
    return sorted(iconos_de_tabler()), sorted(d for d in logos if d.startswith('si-'))


def fichero(nombre):
    """El SVG de un dibujo, relativo a CARPETA: ti-x → tabler/x.svg, si-x → simple-icons/x.svg."""
    familia, _, resto = nombre.partition('-')
    return {'ti': 'tabler', 'si': 'simple-icons'}[familia] + f'/{resto}.svg'


# ------------------------------------------------------------------------------------------------- los dibujos
RE_D = re.compile(r'[MmLlHhVvCcSsQqTtAaZz0-9eE.,\s+-]+')
# una etiqueta entera: su nombre y sus atributos, cada uno con comillas dobles y sin nada más entre ellos. Un atributo
# con comillas simples, sin comillas o con un espacio antes del «=» (que no se podría comprobar) no la deja casar
RE_ETIQUETA = re.compile(r'<(/?)([a-zA-Z]+)((?:\s+[a-zA-Z][\w:-]*="[^"<>]*")*)\s*(/?)>')
RE_ATRIBUTO = re.compile(r'\s+([a-zA-Z][\w:-]*)="([^"<>]*)"')
RE_TEXTO_TITULO = re.compile(r'[^<>]*')
_NUMERO_SVG = r'[0-9]+(?:\.[0-9]+)?'
_COLOR_SVG = re.compile(r'none|currentColor|#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}')
# lo único que vale en un SVG de Tabler o de Simple Icons: atributo -> lo que puede llevar. Del <svg>, su tamaño, su
# viewBox, sus colores y trazos (sin url() ni style), su class y su role; de un <path>, su d, su trazo y su relleno
ATRIBUTOS_SVG = {
    'xmlns': re.compile(re.escape('http://www.w3.org/2000/svg')), 'width': re.compile(_NUMERO_SVG),
    'height': re.compile(_NUMERO_SVG), 'viewBox': re.compile(rf'{_NUMERO_SVG}(?: {_NUMERO_SVG}){{3}}'),
    'fill': _COLOR_SVG, 'stroke': _COLOR_SVG, 'stroke-width': re.compile(_NUMERO_SVG),
    'stroke-linecap': re.compile('round|butt|square'), 'stroke-linejoin': re.compile('round|miter|bevel'),
    'class': re.compile(r'[a-z0-9 -]*'), 'role': re.compile('img')}
ATRIBUTOS_TRAZO = {'d': RE_D, 'stroke': _COLOR_SVG, 'fill': _COLOR_SVG}


class DibujoNoValido(ValueError):
    pass


def _atributos(trozo, validos):
    """{atributo: valor} de una etiqueta (lo que casó RE_ETIQUETA), si cada uno está en validos (una vez) y su valor
    es lo que puede llevar; DibujoNoValido si no."""
    salida = {}
    for nombre, valor in RE_ATRIBUTO.findall(trozo):
        if nombre in salida or nombre not in validos or not validos[nombre].fullmatch(valor):
            raise DibujoNoValido(f'un atributo que no vale: {nombre}={valor[:40]!r}')
        salida[nombre] = valor
    return salida


def lee_svg(texto):
    """Los trazos (los d de sus <path>) de un SVG de Tabler (trazo: dibujo de líneas; sin el cuadro invisible del
    principio, el de stroke="none") o de Simple Icons (relleno). Solo vale lo que traen, entero y sin nada más: un
    <svg> con sus atributos (ATRIBUTOS_SVG) y, dentro, un <title> con texto y <path> con su d (números y órdenes de
    trazo: ATRIBUTOS_TRAZO). Cualquier otra etiqueta, atributo, valor o texto es un error: no va nada de un fichero a
    la página sin pasar por aquí, y docker/vendor/iconos.py no copia un SVG que no pasa. DibujoNoValido si no."""
    texto, trazos = texto.strip(), []
    m = RE_ETIQUETA.match(texto)
    if not m or m.group(1) or m.group(2) != 'svg' or m.group(4):
        raise DibujoNoValido(f'no empieza por <svg>: {texto[:40]!r}')
    _atributos(m.group(3), ATRIBUTOS_SVG)
    pos = m.end()
    while True:
        pos += len(texto[pos:]) - len(texto[pos:].lstrip())
        m = RE_ETIQUETA.match(texto, pos)
        if not m:
            raise DibujoNoValido(f'no se entiende: {texto[pos:pos + 40]!r}')
        cierre, nombre, atributos, sola = m.groups()
        pos = m.end()
        if cierre and (atributos or sola):
            raise DibujoNoValido(f'un cierre que no vale: {m.group(0)[:40]!r}')
        if (cierre, nombre) == ('/', 'svg'):
            break
        if (cierre, nombre, atributos, sola) == ('', 'title', '', ''):
            pos = RE_TEXTO_TITULO.match(texto, pos).end()
            if not texto.startswith('</title>', pos):
                raise DibujoNoValido(f'un <title> sin cerrar: {texto[pos:pos + 40]!r}')
            pos += len('</title>')
            continue
        if cierre or nombre != 'path':
            raise DibujoNoValido(f'una etiqueta que no vale: {m.group(0)[:40]!r}')
        valores = _atributos(atributos, ATRIBUTOS_TRAZO)
        if not sola:
            if not texto.startswith('</path>', pos):
                raise DibujoNoValido(f'un <path> sin cerrar: {texto[pos:pos + 40]!r}')
            pos += len('</path>')
        if valores.get('stroke') == 'none':         # el cuadro de 24 × 24 de Tabler, que no se ve
            continue
        if 'd' not in valores:
            raise DibujoNoValido('un <path> sin trazo')
        trazos.append(valores['d'])
    if texto[pos:].strip():
        raise DibujoNoValido(f'algo detrás de </svg>: {texto[pos:pos + 40]!r}')
    if not trazos:
        raise DibujoNoValido('sin trazos')
    return tuple(trazos)


@functools.cache
def dibujo(nombre):
    """Los trazos de un dibujo (ti-... o si-...): de su SVG, leído una vez. None si no está."""
    if not re.fullmatch(r'(ti|si)-[a-z0-9-]+', nombre or ''):
        return None
    ruta = CARPETA / fichero(nombre)
    if not ruta.is_file():
        return None
    return lee_svg(ruta.read_text(encoding='utf-8'))


# lo que ocupa un dibujo: los logos que son un rótulo (VMware, QNAP, Netgear: muy anchos para su alto) van en una
# píldora en vez de en un círculo, y en la leyenda, recortados y más anchos; si no, no se leerían
_ORDEN = re.compile(r'[\s,]*([MmLlHhVvCcSsQqTtAaZz])')
_NUMERO = re.compile(r'[\s,]*([-+]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?)')
_BANDERA = re.compile(r'[\s,]*([01])')
_CUANTOS = {'m': 2, 'l': 2, 'h': 1, 'v': 1, 'c': 6, 's': 4, 'q': 4, 't': 2, 'a': 7, 'z': 0}
ANCHO = 2.4                 # desde qué proporción (ancho / alto) un logo es un rótulo


def _puntos(d):
    """Los puntos de un trazo (los extremos y los de control: su caja es la del trazo o algo más; de un arco, sus
    extremos), en coordenadas absolutas."""
    pos, x, y, x0, y0, orden = 0, 0.0, 0.0, 0.0, 0.0, ''
    while True:
        m = _ORDEN.match(d, pos)
        if m:
            orden, pos = m.group(1), m.end()
        elif not d[pos:].strip(' ,\t\n'):
            return
        elif not orden or orden in 'zZ':
            raise DibujoNoValido(f'un trazo que no se entiende: {d[pos:pos + 20]!r}')
        o, rel = orden.lower(), orden.islower()
        valores = []
        for i in range(_CUANTOS[o]):
            n = (_BANDERA if o == 'a' and i in (3, 4) else _NUMERO).match(d, pos)
            if not n:
                raise DibujoNoValido(f'un trazo que no se entiende: {d[pos:pos + 20]!r}')
            valores.append(float(n.group(1)))
            pos = n.end()
        if o == 'z':
            x, y = x0, y0
            orden = ''
            continue
        if o == 'h':
            x = x + valores[0] if rel else valores[0]
            yield x, y
        elif o == 'v':
            y = y + valores[0] if rel else valores[0]
            yield x, y
        else:
            pares = [valores[5:7]] if o == 'a' else [valores[i:i + 2] for i in range(0, len(valores), 2)]
            for px, py in pares:
                yield (x + px, y + py) if rel else (px, py)
            x, y = (x + pares[-1][0], y + pares[-1][1]) if rel else tuple(pares[-1])
        if o == 'm':
            x0, y0 = x, y
            orden = 'l' if rel else 'L'      # lo que sigue a un M sin otra orden son líneas


@functools.cache
def caja(nombre):
    """(x, y, ancho, alto) de lo que ocupa un dibujo en su cuadro de 24; None si no está."""
    trazos = dibujo(nombre)
    if trazos is None:
        return None
    xs, ys = zip(*(p for d in trazos for p in _puntos(d)))
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def rotulo(nombre):
    """La franja (y, alto, en el cuadro de 24) de un logo que es un rótulo (su ancho, ANCHO veces su alto o más), con
    un poco de aire; None si no lo es (un icono de Tabler, nunca)."""
    c = caja(nombre) if (nombre or '').startswith('si-') else None
    if not c or not c[3] or c[2] / c[3] < ANCHO:
        return None
    aire = max(c[3] * 0.12, 0.4)
    return round(c[1] - aire, 2), round(c[3] + 2 * aire, 2)


# ------------------------------------------------------------------------------------------------- los colores
def _lineal(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _luz(rgb):
    r, g, b = (_lineal(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _rgb(hexa):
    return tuple(int(hexa[i:i + 2], 16) for i in (0, 2, 4))


def contraste(a, b):
    la, lb = sorted((_luz(_rgb(a)), _luz(_rgb(b))), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def ajusta(color, fondo):
    """El color de una marca sobre un fondo, mezclado con el blanco o con el negro (lo que más se aleja del fondo) hasta
    que se distinga de él (CONTRASTE): el negro de Apple, gris claro en el tema oscuro; el gris de Synology, más oscuro
    en el claro."""
    color = color.lower()
    hacia = (0, 0, 0) if _luz(_rgb(fondo)) > 0.18 else (255, 255, 255)
    rgb = _rgb(color)
    for paso in range(11):
        t = paso / 10
        mezcla = ''.join(f'{round(c + (h - c) * t):02x}' for c, h in zip(rgb, hacia))
        if contraste(mezcla, fondo) >= CONTRASTE:
            return mezcla
    return ''.join(f'{h:02x}' for h in hacia)


@functools.cache
def colores(color):
    """(claro, oscuro): el color de una marca para cada tema; ('', '') sin color (los iconos de Tabler: van del color
    del tipo de la máquina)."""
    if not re.fullmatch(r'[0-9a-fA-F]{6}', color or ''):
        return '', ''
    return ajusta(color, FONDO_CLARO), ajusta(color, FONDO_OSCURO)


@functools.cache
def _color_de_dibujo():
    """{dibujo: color de su marca}: el mismo dibujo, el mismo color (Windows, Hyper-V y Microsoft)."""
    salida = {}
    for x in (*PLATAFORMAS, *SISTEMAS, *MARCAS):
        if x.dibujo and x.color:
            salida.setdefault(x.dibujo, x.color)
    return salida


def color_de(nombre):
    """El color de la marca de un dibujo ('' si no tiene: los iconos de Tabler)."""
    return _color_de_dibujo().get(nombre, '')


def estilo(nombre):
    """El style del color de un logo en los dos temas (simbolos.css: --m y --mo); '' sin color."""
    claro, oscuro = colores(color_de(nombre))
    return f'--m:#{claro};--mo:#{oscuro}' if claro else ''


def tabla(nombres):
    """{dibujo: {'d': [trazos], 'r': 1 si es de relleno, 'c': color en el tema claro, 'o': en el oscuro, 'f': [y,
    alto] de su franja si es un rótulo} de los que están (los que no, no: el mapa los pinta con la fuente de iconos)."""
    salida = {}
    for nombre in sorted(set(nombres)):
        trazos = dibujo(nombre)
        if trazos is None:
            continue
        claro, oscuro = colores(color_de(nombre))
        salida[nombre] = {'d': list(trazos), 'r': int(nombre.startswith('si-')), 'c': claro, 'o': oscuro}
        if rotulo(nombre):
            salida[nombre]['f'] = list(rotulo(nombre))
    return salida


# la figura de una máquina en la vista de cables: un cuadro de LADO con el dibujo de en medio (DIBUJO) y las insignias
# (de radio INSIGNIA) montadas en sus esquinas de arriba (un rótulo, en una píldora de PILDORA veces el radio, que no
# pasa de la insignia de la izquierda ni del nombre); en una fila de un racimo, solo el dibujo de en medio, de FILA
LADO, DIBUJO, INSIGNIA, FILA, PILDORA = 34, 22, 9, 18, 3


def figuras(idents):
    """Las figuras de la vista de cables, para los <defs> de la página: {(tipo, grande, izquierda, derecha, letras): id}
    con cada pieza (dibujo, estilo), un <g> con el cuadro, el dibujo de en medio y las insignias (que usan los dibujos
    de sprite()); {(tipo, grande): id}, el de una fila de un racimo. Cada caja solo pone <use href="#id" x y>: con
    cientos de switches iguales, la figura va una vez. El color de los iconos, el de su tipo; el de los logos, el
    suyo."""
    from django.utils.html import format_html, format_html_join
    from django.utils.safestring import mark_safe

    def uso(pieza, x, y, lado):
        nombre, estilo_ = pieza
        if estilo_:
            return format_html('<use href="#inv-d-{}" x="{}" y="{}" width="{}" height="{}" class="inv-logo" '
                               'style="{}"/>', nombre, x, y, lado, lado, estilo_)
        return format_html('<use href="#inv-d-{}" x="{}" y="{}" width="{}" height="{}"/>', nombre, x, y, lado, lado)
    medio, dentro = (LADO - DIBUJO) / 2, round(INSIGNIA * 1.5, 2)

    def pildora(pieza, cx):
        """Un rótulo en su píldora, con el borde derecho donde el de la insignia redonda."""
        ancho, alto = INSIGNIA * PILDORA, INSIGNIA * 1.6
        x, lado = cx + INSIGNIA - ancho, ancho - INSIGNIA * 0.8
        y, alto_franja = rotulo(pieza[0])
        arriba = 3 - (y + alto_franja / 2) * lado / 24
        return [format_html('<rect x="{}" y="{}" width="{}" height="{}" rx="{}" class="inv-sim-insignia"/>',
                            _n(x), _n(3 - alto / 2), _n(ancho), _n(alto), _n(alto / 2)),
                uso(pieza, _n(x + INSIGNIA * 0.4), _n(arriba), _n(lado))]
    salida = []
    for clave, ident in idents.items():
        if len(clave) == 2:             # una fila de un racimo: solo lo de en medio (nunca un rótulo: de_fila)
            tipo, grande = clave
            salida.append(format_html('<g id="{}" class="inv-t-{}">{}</g>', ident, tipo, uso(grande, 0, 0, FILA)))
            continue
        tipo, grande, izquierda, derecha, letras = clave
        partes = [format_html('<rect width="{}" height="{}" rx="8" class="inv-sim-fondo"/>', LADO, LADO)]
        if rotulo(grande[0]):           # un rótulo en medio, a lo ancho del cuadro
            y, alto = rotulo(grande[0])
            partes.append(uso(grande, 3, _n(LADO / 2 - (y + alto / 2) * (LADO - 6) / 24), LADO - 6))
        else:
            partes.append(uso(grande, medio, medio, DIBUJO))
        for pieza, cx, texto in ((izquierda, 3, ''), (derecha, LADO - 3, letras)):
            if pieza[0] and cx > 3 and rotulo(pieza[0]):
                partes += pildora(pieza, cx)
            elif pieza[0]:
                partes += [format_html('<circle cx="{}" cy="3" r="{}" class="inv-sim-insignia"/>', cx, INSIGNIA),
                           uso(pieza, _n(cx - dentro / 2), _n(3 - dentro / 2), dentro)]
            elif texto:
                # la letra, más pequeña cuantas más (como en el mapa): «HPE» o «ATEN» caben dentro del aro
                partes += [format_html('<circle cx="{}" cy="3" r="{}" class="inv-sim-insignia inv-sim-sin-logo"/>',
                                       cx, INSIGNIA),
                           format_html('<text x="{}" y="3" class="inv-sim-letras inv-sim-letras-{}">{}</text>', cx,
                                       min(len(texto), 4), texto)]
        salida.append(format_html('<g id="{}" class="inv-t-{}">{}</g>', ident, tipo,
                                  format_html_join('', '{}', ((p,) for p in partes))))
    return mark_safe(''.join(salida))


def _n(x):
    """Un número para un atributo, ya en texto (una plantilla lo pondría con coma decimal, es-ES): con dos decimales
    como mucho y sin ceros de más."""
    return f'{x:.2f}'.rstrip('0').rstrip('.')


def sprite(nombres):
    """Los <symbol> de los dibujos (para un <svg> oculto de la página: <use href="#inv-d-...">). Los trazos son de los
    ficheros de CARPETA, ya comprobados (lee_svg): solo números y órdenes."""
    from django.utils.html import format_html, format_html_join
    from django.utils.safestring import mark_safe
    simbolos = []
    for nombre in sorted(set(nombres)):
        trazos = dibujo(nombre)
        if trazos is None:
            continue
        caminos = format_html_join('', '<path d="{}"/>', ((d,) for d in trazos))
        if nombre.startswith('ti-'):
            dentro = format_html('<g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
                                 'stroke-linejoin="round">{}</g>', caminos)
        else:
            dentro = format_html('<g fill="currentColor">{}</g>', caminos)
        simbolos.append(format_html('<symbol id="inv-d-{}" viewBox="0 0 24 24">{}</symbol>', nombre, dentro))
    return mark_safe(''.join(simbolos))


# ------------------------------------------------------------------------------------------------- reconocer
def normaliza(texto):
    """« vmware esxi 8 0 »: sin tildes, en minúsculas, cada cosa que no es letra o número un espacio, y con un espacio
    delante y otro detrás (las palabras de Logo se buscan con el de delante)."""
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode().lower()
    return f" {re.sub(r'[^a-z0-9]+', ' ', texto).strip()} "


def reconoce(texto, catalogo):
    """El primer Logo del catálogo que nombra el texto (en cualquier sitio), o None. Para lo que se escribe para decir
    qué es (el sistema operativo de una máquina, un fabricante)."""
    texto = normaliza(texto)
    if texto == '  ':
        return None
    return next((x for x in catalogo if any(f' {p}' in texto for p in x.palabras)), None)


def _es(palabras, logo):
    """Si unas palabras (normaliza) son el producto de una plataforma: empiezan por una de sus firmas (palabras
    enteras: «Proxmox VE 8», «pve-manager», «TrueNAS SCALE») o son una de sus palabras, sola o con su versión
    («Proxmox», «VMware 8»)."""
    for firma in logo.firmas or logo.palabras:
        firma = firma.split()
        if palabras[:len(firma)] == firma:
            return True
    for palabra in logo.palabras:
        palabra = palabra.split()
        if palabras[:len(palabra)] == palabra and all(VERSION.fullmatch(p) for p in palabras[len(palabra):]):
            return True
    return False


def es_el_producto(texto, catalogo=PLATAFORMAS):
    """La plataforma que ES un software o una aplicación (su nombre empieza por ella: _es), no la que solo nombra
    («VMware Tools», «proxmox-backup-client», «Synology Drive Client», «Guía de Proxmox»: NO_ES_EL_PRODUCTO), o
    None."""
    palabras = normaliza(texto).split()
    if not palabras or NO_ES_EL_PRODUCTO.intersection(palabras):
        return None
    return next((x for x in catalogo if _es(palabras, x)), None)


def de_la_web(texto, cabecera=False):
    """La plataforma de una web: la que es uno de los trozos de su título («pve1 - Proxmox Virtual Environment», «Login
    | OPNsense», «TrueNAS - nas-01»), o su cabecera Server («pve-api-daemon/3.0»: SERVIDORES); no la de un título que
    solo la nombra («Wiki interna - Guía de Proxmox»: SOBRE_EL_PRODUCTO). None si no."""
    texto = str(texto or '')
    if cabecera:
        palabras = normaliza(texto).split()
        propia = next((_PLATAFORMA[clave] for firma, clave in SERVIDORES
                       if palabras[:len(firma.split())] == firma.split()), None)
        return propia or es_el_producto(texto)
    if _habla_de_ella(texto):
        return None
    return next((x for x in map(es_el_producto, TROZOS_TITULO.split(texto)) if x), None)


def _habla_de_ella(titulo):
    """Si el título de una web tiene una palabra de SOBRE_EL_PRODUCTO suelta en alguno de sus trozos: separada de
    las demás por espacios, por los separadores del título o por otros signos («Wiki - Proxmox VE», «Wiki:Proxmox VE»,
    «Docs|Proxmox VE», «Proxmox VE | Wiki.js»), no pegada a otras con un guion o un punto, que es el nombre de una
    máquina («TrueNAS - nas-docs», «docs.example.org - Proxmox VE»)."""
    for trozo in TROZOS_TITULO.split(unicodedata.normalize('NFKC', titulo)):
        for suelta in SUELTAS.split(trozo):
            suelta = suelta.strip('.-_')
            programa = CON_EXTENSION.fullmatch(suelta)
            if normaliza(programa[1] if programa else suelta).strip() in SOBRE_EL_PRODUCTO:
                return True
    return False


def _regex_bd(catalogo):
    """Una expresión para que la base de datos solo devuelva lo que puede nombrar algo del catálogo (sin distinguir
    mayúsculas: iregex). Más amplia que reconoce (un guion o nada entre dos palabras); lo de verdad lo dice él."""
    palabras = sorted({p.strip() for x in catalogo for p in x.palabras})
    return '|'.join(re.escape(p).replace('\\ ', '.?') for p in palabras)


def corta(texto, letras=LETRAS_MOTIVO):
    texto = ' '.join(str(texto or '').split())
    return texto if len(texto) <= letras else texto[:letras - 1].rstrip() + '…'


SUFIJOS = re.compile(r'\b(inc|corp|corporation|co|company|ltd|limited|gmbh|ag|sa|sl|sas|srl|spa|bv|nv|plc|llc|kk|'
                     r'technologies|technology|electronics|systems|international|group|holdings)\b\.?', re.I)


def iniciales(nombre):
    """Las de un fabricante sin logo: su nombre si es corto y en mayúsculas («APC», «ZTE»); si tiene varias palabras,
    la primera letra de cada una, como mucho tres («Umbrella Robotics» → «UR»); si no, su primera letra («Globex» →
    «G»)."""
    palabras = re.findall(r'[A-Za-z0-9]+', SUFIJOS.sub(' ', normaliza_mayusculas(nombre)))
    palabras = [p for p in palabras if p.lower() not in ('by', 'and', 'the', 'de', 'of', 'y')] or \
        re.findall(r'[A-Za-z0-9]+', normaliza_mayusculas(nombre))
    if not palabras:
        return ''
    if len(palabras) == 1:
        p = palabras[0]
        return p if len(p) <= 4 and p.isupper() else p[0].upper()
    return ''.join(p[0] for p in palabras[:3]).upper()


def normaliza_mayusculas(texto):
    return unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode()


# ------------------------------------------------------------------------------------------------- el símbolo
@dataclass
class Simbolo:
    """Lo que se dibuja de una máquina: su icono (el de su categoría), el color de su tipo, su plataforma con el
    motivo, su sistema operativo (su logo y su nombre tal cual), su marca y su fabricante (con sus iniciales)."""
    base: str
    tipo: str
    plataforma: Logo = None
    motivo: str = ''
    sistema: Logo = None
    sistema_texto: str = ''
    marca: Logo = None
    fabricante: str = ''

    @property
    def grande(self):
        """El dibujo de en medio: el logo de la plataforma o el icono de la máquina."""
        return self.plataforma.dibujo if self.plataforma else self.base

    @property
    def izquierda(self):
        """La insignia de arriba a la izquierda: el icono de la máquina (con plataforma) o el logo de su sistema
        operativo; '' si no hay, o si es el mismo que el de la marca (un Cisco con IOS: ya lo dice su marca)."""
        if self.plataforma:
            return self.base
        if self.sistema and self.sistema.dibujo and not (self.marca and self.marca.dibujo == self.sistema.dibujo):
            return self.sistema.dibujo
        return ''

    @property
    def derecha(self):
        """La insignia de arriba a la derecha: el logo del fabricante, si no es el de en medio."""
        if self.marca and self.marca.dibujo and self.marca.dibujo != self.grande:
            return self.marca.dibujo
        return ''

    @property
    def letras(self):
        """Las iniciales del fabricante, si no tiene logo (y no lo dice ya la plataforma)."""
        if not self.fabricante or (self.marca and self.marca.dibujo):
            return ''
        return iniciales(self.marca.nombre if self.marca else self.fabricante)

    @property
    def figura(self):
        """«grande|izquierda|derecha|iniciales»: lo que pinta el mapa (y la clave de su imagen)."""
        return '|'.join((self.grande, self.izquierda, self.derecha, self.letras))

    def dibujos(self):
        return {d for d in (self.grande, self.izquierda, self.derecha) if d}

    @property
    def texto_plataforma(self):
        if not self.plataforma:
            return ''
        return f'{self.plataforma.nombre} ({self.motivo})' if self.motivo else self.plataforma.nombre

    def lineas(self):
        """Lo que añade a su title: la plataforma (y por qué) y el sistema operativo (el fabricante ya va en su
        modelo)."""
        return [x for x in (f'Plataforma: {self.texto_plataforma}' if self.plataforma else '',
                            f'Sistema operativo: {self.sistema_texto}' if self.sistema_texto else '') if x]


def _marca(fabricante):
    if fabricante is None:
        return None
    return reconoce(fabricante.nombre, MARCAS) or reconoce(getattr(fabricante, 'textos', ''), MARCAS)


def fuentes_de(usuario):
    """Las fuentes de la plataforma (FUENTES) que puede ver el usuario (PERMISOS); sin usuario, ninguna."""
    if usuario is None:
        return frozenset()
    return frozenset(fuente for fuente in FUENTES if usuario.has_perm(PERMISOS[fuente]))


def simbolo(m, senales=(), fuentes=frozenset()):
    """El Simbolo de una máquina (con su categoría, su modelo con su fabricante, su sistema operativo y su clúster ya
    leídos), con las señales de las otras tablas: [(fuente, Logo, motivo)] (senales). Solo con lo de las fuentes que
    puede ver quien mira (fuentes_de): sin ninguna, su icono y su fabricante."""
    from maquinas.models import EstadoCluster
    from nucleo import iconos
    virtual = m.tipo == 'virtual'
    categoria = m.categoria if m.categoria_id else None
    base = iconos.de_categoria(categoria, m.tipo)
    tipo = 'virtual' if virtual else ((categoria.tipo if categoria else '') or 'otro')
    candidatas = []
    # el clúster, solo de una física (el de una virtual es el de su anfitrión) y si no está retirado
    if ('cluster' in fuentes and not virtual and m.cluster_id and m.cluster.estado != EstadoCluster.RETIRADO
            and POR_CLUSTER.get(m.cluster.plataforma)):
        candidatas.append(('cluster', _PLATAFORMA[POR_CLUSTER[m.cluster.plataforma]],
                           f'clúster «{corta(m.cluster.nombre)}»'))
    so = m.sistema_operativo if m.sistema_operativo_id and 'sistema' in fuentes else None
    sistema = None
    if so is not None:
        plataforma = reconoce(so.nombre, PLATAFORMAS)
        if plataforma:
            candidatas.append(('sistema', plataforma, f'sistema operativo «{corta(so.nombre)}»'))
        else:
            sistema = reconoce(so.nombre, SISTEMAS) or _SISTEMA.get(POR_FAMILIA.get(so.familia, ''))
    for fuente, plataforma, motivo in senales:
        if fuente not in fuentes or (virtual and plataforma.clave in HIPERVISORES):
            continue
        if fuente == 'puerto' and (virtual or tipo not in TIPOS_CON_PUERTO):
            continue
        candidatas.append((fuente, plataforma, motivo))
    plataforma, motivo = None, ''
    if candidatas:
        _, plataforma, motivo = min(candidatas, key=lambda c: FUENTES.index(c[0]))
    fabricante = m.modelo.fabricante if m.modelo_id else None
    return Simbolo(base=base, tipo=tipo, plataforma=plataforma, motivo=motivo, sistema=sistema,
                   sistema_texto=so.nombre if so is not None else '', marca=_marca(fabricante),
                   fabricante=fabricante.nombre if fabricante is not None else '')


def senales(pks, fuentes):
    """{máquina: [(fuente, Logo de su plataforma, motivo)]} de las otras tablas, en cuatro consultas como mucho (sean
    cuantas sean, y solo las de las fuentes que se pueden ver): sus despliegues (de aplicaciones que no están
    retiradas), su software instalado, sus puertos abiertos (que el escáner reconoce) y sus webs encontradas (las no
    descartadas). La base solo devuelve lo que puede nombrar una plataforma (_regex_bd); de eso, cuenta lo que es ella
    (es_el_producto, de_la_web), no lo que solo la nombra."""
    from django.db.models import Q

    from aplicaciones.models import Despliegue, EstadoAplicacion, SoftwareInstalado
    from descubrimiento.models import EstadoWeb, WebEncontrada
    from red.models import EstadoPuerto, PuertoAbierto
    salida = defaultdict(list)
    pks = sorted(set(pks))
    if not pks:
        return salida
    patron = _regex_bd(PLATAFORMAS)

    def apunta(pk, fuente, plataforma, motivo):
        if plataforma is not None:
            salida[pk].append((fuente, plataforma, motivo))
    if 'despliegue' in fuentes:
        for pk, aplicacion, sobre in (Despliegue.objects.filter(maquina__in=pks)
                                      .exclude(aplicacion__estado=EstadoAplicacion.RETIRADA)
                                      .filter(Q(aplicacion__nombre__iregex=patron) | Q(sobre__nombre__iregex=patron))
                                      .order_by('pk').values_list('maquina_id', 'aplicacion__nombre', 'sobre__nombre')):
            for texto in (aplicacion, sobre):
                apunta(pk, 'despliegue', es_el_producto(texto), f'aplicación desplegada «{corta(texto)}»')
    if 'software' in fuentes:
        for pk, nombre in (SoftwareInstalado.objects.filter(maquina__in=pks, software__nombre__iregex=patron)
                           .order_by('pk').values_list('maquina_id', 'software__nombre')):
            apunta(pk, 'software', es_el_producto(nombre), f'software instalado «{corta(nombre)}»')
    if 'puerto' in fuentes:
        for pk, puerto, servicio in (PuertoAbierto.objects.filter(ip__maquina__in=pks, servicio__in=POR_SERVICIO)
                                     .exclude(estado=EstadoPuerto.CERRADO).order_by('puerto', 'pk')
                                     .values_list('ip__maquina_id', 'puerto', 'servicio')):
            apunta(pk, 'puerto', _PLATAFORMA[POR_SERVICIO[servicio]], f'puerto {puerto} abierto')
    if 'web' in fuentes:
        for pk, puerto, titulo, servidor in (WebEncontrada.objects.filter(puerto__ip__maquina__in=pks)
                                             .exclude(puerto__estado=EstadoPuerto.CERRADO)
                                             .exclude(estado=EstadoWeb.DESCARTADA)
                                             .filter(Q(titulo__iregex=patron) | Q(servidor__iregex=patron))
                                             .order_by('puerto__puerto', 'pk')
                                             .values_list('puerto__ip__maquina_id', 'puerto__puerto', 'titulo',
                                                          'servidor')):
            for texto, cabecera in ((titulo, False), (servidor, True)):
                if texto:
                    apunta(pk, 'web', de_la_web(texto, cabecera), f'web «{corta(texto)}» en el puerto {puerto}')
    return salida


def de_maquinas(maquinas, fuentes):
    """{pk: Simbolo} de las máquinas (con select_related de categoria, modelo__fabricante, sistema_operativo y cluster),
    con las cuatro consultas de senales() como mucho, y solo con lo que puede ver quien mira (fuentes: fuentes_de)."""
    maquinas = list(maquinas)
    otras = senales((m.pk for m in maquinas), fuentes)
    return {m.pk: simbolo(m, otras.get(m.pk, ()), fuentes) for m in maquinas}


def comun(simbolos):
    """El de varias máquinas juntas («NAS ×7», «3 hipervisores»): el icono y el tipo de la primera, y la plataforma, el
    sistema y la marca si son los de todas."""
    simbolos = list(simbolos)
    primero = simbolos[0]

    def igual(atributo):
        valores = {getattr(s, atributo) for s in simbolos}
        return valores.pop() if len(valores) == 1 else None
    plataforma, sistema, marca = igual('plataforma'), igual('sistema'), igual('marca')
    fabricantes = {s.fabricante for s in simbolos}
    return Simbolo(base=primero.base, tipo=primero.tipo, plataforma=plataforma,
                   motivo=primero.motivo if plataforma and len({s.motivo for s in simbolos}) == 1 else '',
                   sistema=sistema, marca=marca, fabricante=fabricantes.pop() if len(fabricantes) == 1 else '')


def de_fila(s):
    """Lo que se dibuja de una máquina en una fila de un racimo de la vista de cables: solo lo de en medio, sin
    insignias (ni su sistema operativo ni su fabricante). Un logo que es un rótulo (VMware, Synology, QNAP...), que en
    una fila no se leería, deja su sitio al icono de la máquina; su plataforma sigue en su title."""
    plataforma = s.plataforma if s.plataforma and not rotulo(s.plataforma.dibujo) else None
    return replace(s, plataforma=plataforma, motivo=s.motivo if plataforma else '', sistema=None, marca=None,
                   fabricante='')


def _en_leyenda(nombre):
    """Cómo va un dibujo en la leyenda: un rótulo, recortado a su franja y a lo ancho (del alto de las letras, y hasta
    56 px de ancho), para que se lea; lo demás, en su cuadro de 24, de 16 px."""
    franja = rotulo(nombre)
    if not franja:
        return {'vista': '0 0 24 24', 'ancho': 16, 'alto': 16}
    y, alto = franja
    ancho = min(56, round(12 * 24 / alto))
    return {'vista': f'0 {_n(y)} 24 {_n(alto)}', 'ancho': ancho, 'alto': _n(ancho * alto / 24)}


GRUPOS_LEYENDA = (('tipos', 'Qué es'), ('plataformas', 'Plataformas (su logo, en medio)'),
                  ('sistemas', 'Sistemas operativos (arriba a la izquierda)'),
                  ('marcas', 'Fabricantes (arriba a la derecha)'))


def leyenda(pares):
    """La leyenda de lo dibujado, de [(Simbolo, nombre de su categoría)]: [{'clave', 'titulo', 'filas'}] con los iconos
    (por categoría), las plataformas, los sistemas operativos (los que salen en su insignia) y los fabricantes. Cada
    fila, con su dibujo (svg: si va dibujado; si no, es un icono de la fuente) o sus iniciales, el estilo de su color,
    su nombre y cuántas; de más a menos y, a igualdad, por nombre."""
    filas = {clave: {} for clave, _ in GRUPOS_LEYENDA}

    def suma(grupo, clave, dibujo_='', letras='', **datos):
        fila = filas[grupo].setdefault(clave, {'dibujo': dibujo_, 'svg': dibujo(dibujo_) is not None,
                                               'letras': letras, 'tipo': '', 'estilo': estilo(dibujo_), **datos,
                                               'n': 0, **_en_leyenda(dibujo_)})
        fila['n'] += 1
    for s, categoria in pares:
        nombre = 'Máquina virtual' if s.tipo == 'virtual' else (categoria or 'Sin categoría')
        suma('tipos', (s.base, nombre), s.base, nombre=nombre, tipo=s.tipo)
        if s.plataforma:
            suma('plataformas', s.plataforma.clave, s.plataforma.dibujo, nombre=s.plataforma.nombre)
        elif s.izquierda:
            suma('sistemas', s.sistema.clave, s.sistema.dibujo, nombre=s.sistema.nombre)
        if s.marca and s.marca.dibujo:
            suma('marcas', s.marca.clave, s.marca.dibujo, nombre=s.marca.nombre)
        elif s.fabricante:
            nombre = s.marca.nombre if s.marca else s.fabricante
            suma('marcas', normaliza(nombre), '', s.letras, nombre=nombre)
    return [{'clave': clave, 'titulo': titulo,
             'filas': sorted(filas[clave].values(), key=lambda f: (-f['n'], f['nombre'].lower()))}
            for clave, titulo in GRUPOS_LEYENDA]


# el ejemplo de la leyenda: un PC de sobremesa con Proxmox VE, de Dell
MUESTRA = ('si-proxmox', 'ti-devices-pc', 'si-dell')


def muestra():
    """El ejemplo de la leyenda: sus tres dibujos y el estilo (el color de su marca en cada tema) de los logos."""
    grande, izquierda, derecha = MUESTRA
    return {'dibujos': MUESTRA, 'g': grande, 'i': izquierda, 'd': derecha, 'eg': estilo(grande),
            'ed': estilo(derecha), 'texto': 'Un PC de sobremesa con Proxmox VE, de Dell'}


def de_tipo(tipo_categoria):
    """El icono dibujado de un tipo de categoría (para uno propio que no va dibujado): el de nucleo.iconos.POR_TIPO."""
    from nucleo import iconos
    icono = iconos.POR_TIPO.get(tipo_categoria, iconos.SIN_CATEGORIA)
    return icono['fisica'] if isinstance(icono, dict) else icono
