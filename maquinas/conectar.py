"""
«Conectar» en la ficha de una máquina: abrir con un clic el escritorio remoto (RDP), una sesión SSH o su página web.

- RDP: un fichero .rdp que el navegador descarga y Windows abre con «Conexión a Escritorio remoto» (mstsc). Solo lleva
  el equipo (y el usuario, si el acceso lo dice): la contraseña la pide mstsc al conectar, nunca va en el fichero.
- SSH: un enlace ssh:// (lo abre el cliente SSH que el equipo tenga para esos enlaces).
- Y, de cada una, el comando para copiar («mstsc /v:…», «ssh …»), por si el enlace no abre nada.

Sale de los accesos de la máquina (su tarjeta «Accesos») y, si no hay de ese tipo, de su IP principal: RDP si es un
Windows o tiene el 3389 abierto, SSH si es un Linux o un equipo de red o tiene el 22 abierto, y su web si tiene el 443 o
el 80 abiertos. La dirección de un acceso solo se usa si es un equipo y nada más (con su puerto y su usuario): con
espacios, saltos de línea, rutas u otro protocolo no sale, para que nada se cuele en el fichero ni en el enlace.
"""
import ipaddress
import re
from dataclasses import dataclass

from django.http import HttpResponse
from django.urls import reverse

from .models import EstadoMaquina

# un nombre de equipo: letras, números y guiones, separados por puntos (srv-web, srv-web.ejemplo.local)
EQUIPO = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}))*')
# el usuario de un acceso (admin@…); en RDP, también con su dominio delante (DOMINIO\usuario@…)
USUARIO = re.compile(r'[A-Za-z0-9._-]{1,64}')
USUARIO_RDP = re.compile(r'(?:[A-Za-z0-9._-]{1,64}\\)?[A-Za-z0-9._-]{1,64}')
PUERTO = {'rdp': 3389, 'ssh': 22}
# lo que la IP principal tiene abierto y dice qué se le puede abrir
PUERTOS_QUE_CUENTAN = (22, 80, 443, 3389)
# la del botón es la primera que haya en este orden
ORDEN = ('rdp', 'ssh', 'web')


@dataclass(frozen=True)
class Destino:
    equipo: str
    puerto: int | None = None
    usuario: str = ''

    @property
    def es_ipv6(self):
        return ':' in self.equipo

    def con_puerto(self, por_defecto=None):
        """«192.0.2.10», «192.0.2.10:3390», «[2001:db8::1]:3390» (sin el puerto si es el de siempre)."""
        equipo = f'[{self.equipo}]' if self.es_ipv6 else self.equipo
        if self.puerto and self.puerto != por_defecto:
            return f'{equipo}:{self.puerto}'
        return equipo


def destino(texto, esquema):
    """El Destino de la dirección de un acceso de RDP o SSH («192.0.2.10», «rdp://192.0.2.10:3390»,
    «ssh://admin@srv-web», «[2001:db8::1]:22»...), o None si no es solo eso."""
    t = (texto or '').strip()
    if not t or len(t) > 300 or not t.isascii() or any(c.isspace() or not c.isprintable() for c in t):
        return None
    if '://' in t:
        protocolo, t = t.split('://', 1)
        if protocolo.lower() != esquema:
            return None
        if t.endswith('/'):
            t = t[:-1]
    usuario = ''
    if '@' in t:
        usuario, t = t.rsplit('@', 1)
        if not (USUARIO_RDP if esquema == 'rdp' else USUARIO).fullmatch(usuario):
            return None
    puerto = None
    if t.startswith('['):                       # IPv6 con su puerto: [2001:db8::1]:3390
        fin = t.find(']')
        equipo, resto = t[1:fin], t[fin + 1:]
        if fin < 0 or (resto and not resto.startswith(':')):
            return None
        puerto = resto[1:] if resto else None
        if not _es_ipv6(equipo):
            return None
    elif t.count(':') > 1:                      # IPv6 sin puerto
        equipo = t
        if not _es_ipv6(equipo):
            return None
    else:
        equipo, dos_puntos, puerto = t.partition(':')
        puerto = puerto if dos_puntos else None
        if not EQUIPO.fullmatch(equipo):
            return None
    if puerto is not None:
        if not (puerto.isascii() and puerto.isdigit()) or len(puerto) > 5 or not 1 <= int(puerto) <= 65535:
            return None
        puerto = int(puerto)
    return Destino(equipo, puerto, usuario)


def _es_ipv6(texto):
    try:
        ipaddress.IPv6Address(texto)
    except ValueError:
        return False
    return '%' not in texto


def fichero_rdp(d):
    """El contenido del .rdp: el equipo y, si se sabe, el usuario. Nada más (ni contraseña ni carpetas compartidas)."""
    lineas = [f'full address:s:{d.con_puerto(PUERTO["rdp"])}']
    if d.usuario:
        lineas.append(f'username:s:{d.usuario}')
    return ('\r\n'.join(lineas) + '\r\n').encode('ascii')


def nombre_de_fichero(nombre):
    """El nombre del .rdp a partir del de la máquina, solo con letras, números, puntos y guiones."""
    limpio = re.sub(r'[^A-Za-z0-9._-]+', '_', nombre or '').strip('._')[:60]
    return f'{limpio or "maquina"}.rdp'


def descarga_rdp(d, nombre):
    respuesta = HttpResponse(fichero_rdp(d), content_type='application/x-rdp')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre_de_fichero(nombre)}"'
    respuesta['Cache-Control'] = 'no-store'
    return respuesta


def comando_rdp(d):
    return f'mstsc /v:{d.con_puerto(PUERTO["rdp"])}'


def enlace_ssh(d):
    usuario = f'{d.usuario}@' if d.usuario else ''
    return f'ssh://{usuario}{d.con_puerto(PUERTO["ssh"])}'


def comando_ssh(d):
    puerto = f'-p {d.puerto} ' if d.puerto and d.puerto != PUERTO['ssh'] else ''
    usuario = f'{d.usuario}@' if d.usuario else ''
    return f'ssh {puerto}{usuario}{d.equipo}'


def donde_ssh(d):
    usuario = f'{d.usuario}@' if d.usuario else ''
    return f'{usuario}{d.con_puerto(PUERTO["ssh"])}'


@dataclass
class Opcion:
    tipo: str               # rdp, ssh o web
    titulo: str
    donde: str              # a qué se conecta, como se ve
    url: str
    comando: str = ''       # para copiar
    origen: str = ''        # «acceso» o «IP principal»

    @property
    def icono(self):
        return {'rdp': 'ti-device-desktop', 'ssh': 'ti-terminal-2'}.get(self.tipo, 'ti-world')

    @property
    def corto(self):
        return {'rdp': 'RDP', 'ssh': 'SSH'}.get(self.tipo, 'web')

    @property
    def nueva_pestana(self):
        return self.tipo == 'web'


@dataclass
class Conectar:
    opciones: list

    @property
    def principal(self):
        """La del botón: el escritorio remoto, si no SSH, si no la web (van en ese orden)."""
        return self.opciones[0] if self.opciones else None

    @property
    def comandos(self):
        return [o for o in self.opciones if o.comando]


def _abiertos(ip):
    """Los puertos de PUERTOS_QUE_CUENTAN que el escáner ve abiertos (TCP) en esa IP."""
    from red.models import EstadoPuerto, Protocolo
    return set(ip.puertos_abiertos.filter(protocolo=Protocolo.TCP, puerto__in=PUERTOS_QUE_CUENTAN)
               .exclude(estado=EstadoPuerto.CERRADO).values_list('puerto', flat=True))


def que_abrir(maquina, abiertos, con_accesos=False):
    """Qué se le puede abrir por su IP principal (rdp, ssh, web), por su sistema, su categoría y sus puertos abiertos.
    Sin sistema ni puertos, solo por su categoría (un equipo de usuario o un servidor), únicamente si no tiene ya un
    acceso de escritorio remoto o SSH apuntado: el acceso dice cómo se entra."""
    familia = maquina.sistema_operativo.familia if maquina.sistema_operativo_id else ''
    tipo = maquina.tipo_categoria
    a_ciegas = not familia and not con_accesos
    rdp = familia == 'windows' or 3389 in abiertos or (a_ciegas and tipo in ('usuario', 'servidor'))
    ssh = (22 in abiertos or familia in ('linux', 'unix', 'hipervisor') or tipo == 'red'
           or (a_ciegas and tipo == 'servidor'))
    web = 'https' if 443 in abiertos else 'http' if 80 in abiertos else ''
    return rdp, ssh, web


def opciones(maquina, accesos, ver_accesos=True):
    """Las formas de conectar con la máquina (Conectar), y la url_conectar de cada acceso de RDP o SSH (la tarjeta
    «Accesos» la enlaza). Las de sus accesos primero; de su IP principal, solo las que no tengan ya un acceso. Una
    retirada, ninguna: su IP o su nombre pueden ser ya de otro equipo."""
    lista = []
    retirada = maquina.estado == EstadoMaquina.RETIRADA
    for a in accesos:
        a.url_conectar = ''
        if not ver_accesos or retirada:
            continue
        if a.es_enlace:
            lista.append(Opcion('web', a.get_tipo_display(), a.direccion, a.direccion, origen='acceso'))
        elif a.tipo in PUERTO and (d := destino(a.direccion, a.tipo)):
            if a.tipo == 'rdp':
                url = reverse('maquinas:acceso_rdp', args=[a.pk])
                lista.append(Opcion('rdp', 'Escritorio remoto (RDP)', d.con_puerto(PUERTO['rdp']), url,
                                    comando_rdp(d), 'acceso'))
            else:
                url = enlace_ssh(d)
                lista.append(Opcion('ssh', 'SSH', donde_ssh(d), url, comando_ssh(d), 'acceso'))
            a.url_conectar = url
    ip = maquina.ip_principal if maquina.ip_principal_id else None
    if ip is not None and not retirada:
        tiene = {o.tipo for o in lista}
        rdp, ssh, web = que_abrir(maquina, _abiertos(ip), con_accesos=bool(tiene & set(PUERTO)))
        d = Destino(str(ip.direccion.ip))
        if rdp and 'rdp' not in tiene:
            lista.append(Opcion('rdp', 'Escritorio remoto (RDP)', d.equipo, reverse('maquinas:maquina_rdp',
                                args=[maquina.pk]), comando_rdp(d), 'IP principal'))
        if ssh and 'ssh' not in tiene:
            lista.append(Opcion('ssh', 'SSH', d.equipo, enlace_ssh(d), comando_ssh(d), 'IP principal'))
        if web and 'web' not in tiene:
            url = f'{web}://{d.con_puerto()}/'
            lista.append(Opcion('web', 'Su página web', url, url, origen='IP principal'))
    # en el desplegable, primero el escritorio remoto, después SSH y después las webs (cada una en su orden)
    lista.sort(key=lambda o: ORDEN.index(o.tipo))
    return Conectar(lista)
