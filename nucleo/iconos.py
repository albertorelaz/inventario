"""
El icono propio de cada máquina, periférico y clúster: el que sale en las listas, en las fichas, en la búsqueda y en
el menú.

- Máquinas: por su categoría: las físicas, el icono de su categoría o, si no tiene, el de su tipo (de usuario,
  servidor, comunicaciones y seguridad o dispositivo); las virtuales, siempre el de máquina virtual (una caja). Las
  físicas con clúster (los hipervisores), el logo de la plataforma de su clúster, si tiene logo. Las categorías que
  trae la instalación llevan su icono puesto (los de POR_CATEGORIA, maquinas 0007 y 0017).
- Periféricos: por su tipo.
- Sistema operativo: el logo de su marca, si se reconoce en el texto; los del catálogo que no son de una marca
  conocida, el de su familia.

Son de Tabler Icons (los que ya carga la aplicación), salvo los logos de VMware y Proxmox, que Tabler no tiene: van
aquí como SVG. El de VMware, imitado («vm», con el trazo de Tabler); el de Proxmox, con la forma de Simple Icons
(CC0). Las marcas son de sus dueños: aquí solo dicen en qué plataforma está cada máquina.
"""
import re

from django.utils.html import format_html
from django.utils.safestring import mark_safe

VIRTUAL = 'ti-box'          # el de máquina virtual: todas las virtuales, sea cual sea su categoría
SERVIDOR = {'virtual': VIRTUAL, 'fisica': 'ti-server'}
SIN_CATEGORIA = {'virtual': VIRTUAL, 'fisica': 'ti-device-unknown'}     # se ve que falta clasificarla
# una categoría sin icono propio: el de su tipo
POR_TIPO = {'usuario': 'ti-device-desktop', 'servidor': SERVIDOR, 'red': 'ti-network', 'dispositivo': 'ti-cpu'}

# los iconos iniciales: los de las categorías que trae la instalación (y los de la VPN, el WAF y el móvil), por su
# nombre en minúsculas -> icono, o {física o virtual: icono}. Ya no se buscan por el nombre: la migración maquinas
# 0007 los puso como icono propio de cada categoría que se llamaba así, y conexiones/equipos.py saca de aquí los de
# los equipos de red
POR_CATEGORIA = {
    'vdi': 'ti-box',
    'sobremesa': 'ti-devices-pc',
    'portátil': 'ti-device-laptop',
    'tablet': 'ti-device-tablet',
    'sharedpc': 'ti-devices-pc',
    'surface': 'ti-device-ipad-horizontal',
    'servidor': SERVIDOR,
    'hipervisor': 'ti-server-2',            # si su clúster es de una plataforma conocida, el logo (PLATAFORMAS)
    'nas': 'ti-database',
    'switch': 'ti-topology-star-3',
    'punto de acceso wifi': 'ti-wifi',
    'router': 'ti-router',
    'firewall': 'ti-wall',
    'vpn': 'ti-lock-access',
    'waf': 'ti-shield-check',
    'impresora': 'ti-printer',
    'sai': 'ti-battery-charging',
    'cámara ip': 'ti-device-cctv',
    'teléfono ip': 'ti-phone',
    'móvil': 'ti-device-mobile',
}

CLUSTER = 'ti-server-2'

# palabra en el nombre del clúster o de su tipo -> logo de la plataforma
PLATAFORMAS = (('vmware', 'logo-vmware'), ('esxi', 'logo-vmware'), ('proxmox', 'logo-proxmox'))

# palabra en el sistema operativo -> (icono, color de la marca)
SISTEMAS = (
    ('windows', 'ti-brand-windows', '0078d4'),
    ('debian', 'ti-brand-debian', 'a81d33'),
    ('ubuntu', 'ti-brand-ubuntu', 'e95420'),
    ('red hat', 'ti-brand-redhat', 'ee0000'),
    ('rhel', 'ti-brand-redhat', 'ee0000'),
    ('android', 'ti-brand-android', '3ddc84'),
    ('macos', 'ti-brand-apple', None),
    ('mac os', 'ti-brand-apple', None),
    ('esxi', 'logo-vmware', None),
    ('vmware', 'logo-vmware', None),
    ('proxmox', 'logo-proxmox', None),
)
# un sistema operativo del catálogo cuyo nombre no es de una marca conocida: el de su familia (o, si no, SISTEMA)
SISTEMA = 'ti-device-desktop-cog'
POR_FAMILIA = {'windows': 'ti-brand-windows', 'linux': 'ti-terminal-2', 'macos': 'ti-brand-apple',
               'unix': 'ti-terminal-2', 'android': 'ti-brand-android', 'ios': 'ti-brand-apple',
               'hipervisor': 'ti-box-multiple', 'firmware': 'ti-cpu-2', 'otro': SISTEMA}

# logos que no están en Tabler: (nombre, color de la marca, viewBox, dibujo). El de Proxmox llena todo su cuadro: con
# un margen, para que se vea del tamaño de los iconos de Tabler (que dejan 2 de margen en 24)
LOGOS = {
    'logo-vmware': ('VMware', '607078', '0 0 24 24',
                    '<path d="M3 8l3.5 9l3.5 -9"/>'
                    '<path d="M12 17v-6.75a2.25 2.25 0 0 1 4.5 0v6.75m0 -6.75a2.25 2.25 0 0 1 4.5 0v6.75"/>'),
    'logo-proxmox': ('Proxmox', 'e57000', '-2.5 -2.5 29 29',
                     '<path fill="currentColor" stroke="none" d="'
                     'M4.928 1.825c-1.09.553-1.09.64-.07 1.78 5.655 6.295 7.004 7.782 7.107 7.782.139.017 7.971-8.542 8.05'
                     '8-8.801.034-.07-.208-.312-.519-.536-.415-.312-.864-.433-1.712-.467-1.59-.104-2.144.242-4.115 2.455-.'
                     '899 1.003-1.66 1.833-1.66 1.833-.017 0-.76-.813-1.642-1.798S8.473 2.1 8.127 1.91c-.796-.45-2.421-.48'
                     '4-3.2-.086zM1.297 4.367C.45 4.695 0 5.007 0 5.248c0 .121 1.331 1.678 2.94 3.459 1.625 1.78 2.939 3.2'
                     '68 2.939 3.302 0 .035-1.331 1.522-2.94 3.303C1.314 17.11.017 18.683.035 18.822c.086.467 1.504 1.055 '
                     '2.541 1.055 1.678-.018 2.058-.312 5.603-4.202 1.78-1.954 3.233-3.614 3.233-3.666 0-.069-1.435-1.694-'
                     '3.199-3.63-2.3-2.508-3.423-3.632-3.96-3.874-.812-.398-2.126-.467-2.956-.138zm18.467.12c-.502.26-1.76'
                     '4 1.505-3.943 3.891-1.763 1.937-3.199 3.562-3.199 3.631 0 .07 1.453 1.712 3.234 3.666 3.544 3.89 3.9'
                     '25 4.184 5.602 4.202 1.038 0 2.455-.588 2.542-1.055.017-.156-1.28-1.712-2.905-3.493-1.608-1.78-2.94-'
                     '3.285-2.94-3.32 0-.034 1.332-1.539 2.94-3.32C22.72 6.91 24.017 5.352 24 5.214c-.087-.45-1.366-.968-2'
                     '.473-1.038-.795-.034-1.21.035-1.763.312zM7.954 16.973c-2.144 2.369-3.908 4.374-3.943 4.46-.034.07.20'
                     '8.312.52.537.414.311.864.432 1.711.467 1.574.103 2.161-.26 4.15-2.508.864-.968 1.608-1.78 1.625-1.78'
                     's.761.812 1.643 1.798c2.023 2.248 2.559 2.576 4.132 2.49.848-.035 1.297-.156 1.712-.467.311-.225.553'
                     '-.467.519-.536-.087-.26-7.92-8.819-8.058-8.801-.069 0-1.867 1.954-4.011 4.34z'
                     '"/>'),
}

RE_COLOR = re.compile(r'[0-9a-fA-F]{6}')


def html(icono, color=None, titulo='', clase=''):
    """El icono listo para la página: <i> de Tabler, o el SVG de un logo. Con color (hexadecimal sin #, el del rol o
    el de la marca) lleva la clase inv-color, que lo aclara en el tema oscuro."""
    mas = f' {clase}' if clase else ''
    if icono in LOGOS:
        nombre, color, caja, dibujo = LOGOS[icono]
        # el dibujo es fijo, de este módulo (nunca viene de los datos)
        return format_html(
            '<svg class="inv-icono inv-color{}" style="--c:#{}" viewBox="{}" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><title>{}</title>{}</svg>',
            mas, color, caja, titulo or nombre, mark_safe(dibujo))
    if color and RE_COLOR.fullmatch(color):
        mas = f' inv-color{mas}'
        estilo = format_html(' style="--c:#{}"', color)
    else:
        estilo = ''
    return format_html('<i class="ti {}{}"{}{} aria-hidden="true"></i>', icono, mas, estilo,
                       format_html(' title="{}"', titulo) if titulo else '')


def de_categoria(categoria, tipo):
    """Icono de una categoría (o None) para una máquina física o virtual (tipo): una virtual, siempre el de máquina
    virtual; una física, el icono propio de su categoría o, si no tiene, el de su tipo (sin mirar el nombre)."""
    if tipo == 'virtual':
        return VIRTUAL
    if categoria is None:
        return SIN_CATEGORIA['fisica']
    if categoria.icono_propio:
        return categoria.icono_propio
    icono = POR_TIPO.get(categoria.tipo, POR_TIPO['usuario'])
    return icono['fisica'] if isinstance(icono, dict) else icono


def plataforma(*textos):
    """El logo de la plataforma (VMware, Proxmox) si alguno de los textos la nombra; None si no."""
    texto = ' '.join(t for t in textos if t).lower()
    return next((logo for palabra, logo in PLATAFORMAS if palabra in texto), None)


def de_cluster(cluster):
    return plataforma(cluster.plataforma) or CLUSTER


def de_maquina(m):
    """(icono, color) de una máquina: el de su categoría; una física con clúster (un hipervisor, sea cual sea el nombre
    de su categoría), el logo de la plataforma de su clúster, si tiene logo."""
    if m.tipo != 'virtual' and m.cluster_id:
        logo = plataforma(m.cluster.plataforma)
        if logo:
            return logo, None
    return de_categoria(m.categoria if m.categoria_id else None, m.tipo), None


def de_sistema(texto):
    """(icono, color) del sistema operativo, o None si no es de una marca conocida."""
    texto = (texto or '').lower()
    return next(((icono, color) for palabra, icono, color in SISTEMAS if palabra in texto), None)


def de(obj, clase=''):
    """El icono propio de un objeto que lo tiene (método icono() → (icono, color)); '' si no tiene."""
    if not hasattr(obj, 'icono'):
        return ''
    icono, color = obj.icono()
    return html(icono, color, clase=clase)
