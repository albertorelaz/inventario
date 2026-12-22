"""
La API XML de los cortafuegos PAN-OS, solo para leer: lo que no publican por SNMP (su tabla ARP, que es lo que se
quiere: las IPs y las MACs de lo que hay detrás del cortafuegos), su sistema y sus interfaces.

- Solo las órdenes de ORDENES, y solo como peticiones operativas (type=op): «show system info», «show interface all» y
  «show arp all». Todo lo que sale pasa por _cuerpo(), que no deja mandar otra cosa (ni type=config, commit, set,
  ninguna otra orden): una prueba lo comprueba. Y, aparte, pedir la clave de API con el usuario y la contraseña
  (type=keygen, pide_clave), que se mandan en el cuerpo de un POST y no se guardan.
- La clave va en la cabecera X-PAN-KEY: nunca en la URL (siempre /api/, con lo demás en el cuerpo del POST) ni en un
  error o un registro. Los errores nunca llevan la clave ni la contraseña (se quitan del texto del equipo, por si
  acaso).
- Por HTTPS con el certificado comprobado (api_https.py): la cadena del sistema o la huella SHA-256 del perfil.
- El XML se lee con defusedxml (sin DTD ni entidades).

Lo leído sale como lo de SNMP (escaner/snmp/lectura.Lectura) para guardarlo igual (snmp/aplica.aplica_lectura): el
sistema (nombre, modelo, nº de serie, versión), los puertos (las interfaces físicas y los agregados), las direcciones
del propio cortafuegos (las de sus interfaces, con su prefijo; la de gestión, sin él) y la tabla ARP.
"""
import ipaddress
import re
import urllib.parse
from dataclasses import dataclass

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as XML

from . import api_https
from .snmp import lectura as L

RUTA = '/api/'
FABRICANTE = 'Palo Alto Networks'           # el de su catálogo casa por sus «Textos que lo identifican»
SISTEMA = 'PAN-OS'                          # su sistema operativo: la descripción empieza por él (casa con el catálogo)
# lo único que se le pide: órdenes operativas de lectura, escritas aquí tal cual
ORDENES = {
    'sistema': '<show><system><info></info></system></show>',
    'interfaces': '<show><interface>all</interface></show>',
    'arp': "<show><arp><entry name='all'/></arp></show>",
}
ESPERA, REINTENTOS = 10, 1                  # los de un perfil nuevo de este tipo (el de SNMP: 2 y 1)
PUERTO = 443
# el tipo de interfaz (el de IF-MIB) de los puertos de verdad: las físicas y los agregados
TIPO_ETHERNET, TIPO_AGREGADO = 6, 161
LARGO_MENSAJE = 300


def clave_valida(clave):
    """Una clave de API que puede ir en la cabecera X-PAN-KEY: solo caracteres ASCII visibles, sin espacios."""
    return bool(clave) and clave.isascii() and clave.isprintable() and not any(c.isspace() for c in clave)


class ErrorAPI(Exception):
    """El cortafuegos no responde, no deja entrar o devuelve un error (el texto dice por qué, sin la clave). huella = la
    del certificado que ha presentado, si no se ha aceptado (para enseñarla y que se pueda copiar); certificado, si no
    se ha aceptado: CERTIFICADO_OTRO (el perfil tiene huella y no es esa) o CERTIFICADO_SIN_COMPROBAR (sin huella en el
    perfil, la cadena del sistema no lo da por bueno). Los dos son de la configuración (snmp/ronda.que_corregir)."""

    def __init__(self, texto, huella='', certificado=''):
        super().__init__(texto)
        self.huella = huella
        self.certificado = certificado


CERTIFICADO_OTRO = 'otro'
CERTIFICADO_SIN_COMPROBAR = 'sin_comprobar'


CLAVE_NO_VALE = ('rechaza la clave de API: no vale, ha caducado o su cuenta no tiene permiso para las peticiones '
                 'operativas de la API XML. Obtén otra (Obtener la clave de API) o escríbela otra vez (Editar)')
CUENTA_NO_VALE = ('rechaza el usuario o la contraseña (o esa cuenta no puede usar la API XML): revisa la cuenta en el '
                  'cortafuegos')


@dataclass(frozen=True)
class Acceso:
    """Cómo se entra en la API de un cortafuegos: la clave de API (en claro, recién descifrada del perfil), el puerto,
    la huella SHA-256 de su certificado ('' = la cadena del sistema; si son varias, una por línea), la espera de cada
    petición, los reintentos y el plazo de una lectura entera, con sus tres órdenes y sus reintentos (segundos; 0 = sin
    plazo: solo la espera de cada intento)."""
    clave: str = ''
    puerto: int = PUERTO
    huella: str = ''
    espera: float = float(ESPERA)
    reintentos: int = REINTENTOS
    plazo: float = 0.0

    def __repr__(self):                 # que nunca salga la clave en un error ni en un registro
        return f'Acceso(API PAN-OS, puerto={self.puerto}, huella={"sí" if self.huella else "no"})'

    __str__ = __repr__

    def comprueba(self):
        """ErrorAPI si no vale para leer (sin la clave, o con algo que no puede ir en una cabecera HTTP)."""
        if not self.clave:
            raise ErrorAPI('falta la clave de API')
        if not clave_valida(self.clave):
            raise ErrorAPI('la clave de API tiene espacios u otros caracteres que no van en ella: escríbela otra vez')

    def destino(self, host):
        return api_https.Destino(host=host, puerto=self.puerto, huella=self.huella, espera=self.espera,
                                 reintentos=self.reintentos)


# ---------------------------------------------------------------------------------------------------- lo que sale
def _cuerpo(campos):
    """El cuerpo del POST: solo una orden de ORDENES como petición operativa, o pedir la clave. Cualquier otra cosa es
    un ErrorAPI y no sale nada: esta es la única puerta de lo que se le manda al cortafuegos."""
    tipo = campos.get('type')
    if tipo == 'op' and set(campos) == {'type', 'cmd'} and campos['cmd'] in ORDENES.values():
        pass
    elif tipo == 'keygen' and set(campos) == {'type', 'user', 'password'}:
        pass
    else:
        raise ErrorAPI('eso no está en lo que la aplicación puede pedir al cortafuegos (solo lee: show system info, '
                       'show interface all y show arp all)')
    return urllib.parse.urlencode(campos).encode('utf-8')


def _sin(texto, secretos):
    for secreto in secretos:
        if secreto:
            texto = texto.replace(secreto, '…')
    return texto


def _mensaje(raiz, secretos):
    """El texto de error de una respuesta del cortafuegos (msg/line, result/msg...), en una línea y sin los secretos."""
    partes = []
    for nodo in raiz.iter():
        if nodo.tag in ('msg', 'line', 'member') and nodo.text and nodo.text.strip():
            partes.append(nodo.text.strip())
    texto = ' '.join(' '.join(partes).split())[:LARGO_MENSAJE]
    return _sin(texto, secretos) or 'sin más detalle'


def respuesta(estado, datos, rechazo=CLAVE_NO_VALE, secretos=()):
    """El <result> de una respuesta buena de la API (estado = el HTTP; datos = el cuerpo). ErrorAPI si no lo es: con
    `rechazo` si no deja entrar (403)."""
    try:
        raiz = XML.fromstring(datos, forbid_dtd=True)
    except (XML.ParseError, DefusedXmlException, ValueError):
        if estado in (401, 403):
            raise ErrorAPI(rechazo) from None
        raise ErrorAPI(f'responde HTTP {estado} sin el XML de la API: ¿es un cortafuegos PAN-OS y ese el puerto de su '
                       'gestión?') from None
    if raiz.tag != 'response':
        if estado in (401, 403):
            raise ErrorAPI(rechazo)
        raise ErrorAPI(f'responde HTTP {estado} sin el XML de la API: ¿es un cortafuegos PAN-OS?')
    codigo = (raiz.get('code') or '').strip()
    if estado in (401, 403) or codigo == '403':
        raise ErrorAPI(rechazo)
    if raiz.get('status') != 'success':
        raise ErrorAPI(f'responde con un error{f" (código {codigo})" if codigo else ""}: {_mensaje(raiz, secretos)}')
    if estado != 200:
        raise ErrorAPI(f'responde HTTP {estado}')
    resultado = raiz.find('result')
    return resultado if resultado is not None else XML.fromstring('<result/>')     # (sin xml.etree: bandit B405)


def _pide(destino, campos, cabeceras=None, rechazo=CLAVE_NO_VALE, secretos=()):
    cuerpo = _cuerpo(campos)
    cabeceras = {'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/xml',
                 **(cabeceras or {})}
    try:
        estado, datos = api_https.post(destino, RUTA, cuerpo, cabeceras)
    except api_https.ErrorHTTPS as e:
        certificado = ''
        if isinstance(e, api_https.CertificadoNoValido):
            certificado = CERTIFICADO_OTRO if e.otro else CERTIFICADO_SIN_COMPROBAR
        raise ErrorAPI(_sin(str(e), secretos), huella=getattr(e, 'huella', ''), certificado=certificado) from None
    return respuesta(estado, datos, rechazo=rechazo, secretos=secretos)


class Cliente:
    """Lee un cortafuegos: host = su IP o su nombre; acceso = un Acceso con su clave. El plazo del acceso empieza a
    contar al crearlo."""

    def __init__(self, host, acceso):
        acceso.comprueba()
        self.host, self.acceso = host, acceso
        self.destino = acceso.destino(host).con_plazo(acceso.plazo)

    def orden(self, nombre):
        """El <result> de una orden de ORDENES, por su nombre. ErrorAPI con cualquier otra."""
        if nombre not in ORDENES:
            raise ErrorAPI(f'«{nombre}» no es una de las órdenes que la aplicación puede pedir')
        return _pide(self.destino, {'type': 'op', 'cmd': ORDENES[nombre]},
                     cabeceras={'X-PAN-KEY': self.acceso.clave}, secretos=(self.acceso.clave,))

    def lee(self, arp=True):
        """Una snmp.lectura.Lectura: el sistema, las interfaces, las direcciones del cortafuegos y (con arp) la tabla
        ARP."""
        sistema, gestion = lee_sistema(self.orden('sistema'))
        interfaces, direcciones = lee_interfaces(self.orden('interfaces'))
        if gestion and gestion not in {d.ip for d in direcciones}:
            # la de gestión es suya (no cuenta en su tabla ARP), pero no es la puerta de enlace de nadie: sin prefijo
            direcciones.append(L.DireccionPropia(gestion))
        # un cortafuegos enruta: las direcciones con prefijo que da su API son las de sus interfaces de capa 3 (las de
        # capa 2, virtual-wire o tap no tienen), y cuentan para la puerta de enlace de los segmentos (red/snmp.py)
        lectura = L.Lectura(sistema, interfaces, direcciones=direcciones, enruta=True)
        if arp:
            lectura.arp, aviso = lee_arp(self.orden('arp'), interfaces)
            if aviso:
                lectura.avisos.append(aviso)
        return lectura


def lee_equipo(host, acceso, arp=True):
    """Lee un cortafuegos entero (Cliente.lee). Lo llama la ronda periódica en un hilo (no es asíncrono)."""
    return Cliente(host, acceso).lee(arp=arp)


def pide_clave(destino, usuario, contrasena):
    """La clave de API de esa cuenta (type=keygen, con el usuario y la contraseña en el cuerpo del POST, por la conexión
    HTTPS ya comprobada). La contraseña no se guarda ni sale en ningún error. ErrorAPI si no la da."""
    if not usuario or not contrasena:
        raise ErrorAPI('faltan el usuario o la contraseña')
    resultado = _pide(destino, {'type': 'keygen', 'user': usuario, 'password': contrasena}, rechazo=CUENTA_NO_VALE,
                      secretos=(contrasena,))
    clave = (resultado.findtext('key') or '').strip()
    if not clave:
        raise ErrorAPI('responde sin ninguna clave de API')
    if not clave_valida(clave):
        raise ErrorAPI('responde con una clave de API que no vale (con espacios u otros caracteres que no van en una '
                       'cabecera HTTP): no se ha guardado')
    return clave


# ---------------------------------------------------------------------------------------------------- lo que llega
def _texto(nodo, nombre):
    return ' '.join((nodo.findtext(nombre) or '').split())


def lee_sistema(resultado):
    """(snmp.lectura.Sistema, la IP de gestión o '') de «show system info»."""
    s = resultado.find('system')
    s = s if s is not None else resultado
    version = _texto(s, 'sw-version')
    sistema = L.Sistema(nombre=_texto(s, 'hostname') or _texto(s, 'devicename'),
                        descripcion=f'{SISTEMA} {version}'.strip() if version else '',
                        fabricante=FABRICANTE, modelo=_texto(s, 'model'), num_serie=_texto(s, 'serial'),
                        version=version)
    gestion = _ipv4(_texto(s, 'ip-address'))
    return sistema, gestion


def _ipv4(texto):
    """La IPv4 en texto si lo es y cuenta (no la de bucle local ni 0.0.0.0); '' si no."""
    try:
        ip = ipaddress.IPv4Address(texto)
    except ValueError:
        return ''
    return '' if ip.is_loopback or ip.is_unspecified else str(ip)


def _con_prefijo(texto):
    """(IP, prefijo) de «192.0.2.1/24»; None si no es una IPv4 con su prefijo (N/A, una IPv6...)."""
    try:
        interfaz = ipaddress.IPv4Interface(texto.strip())
    except ValueError:
        return None
    if '/' not in texto or not _ipv4(str(interfaz.ip)):
        return None
    return str(interfaz.ip), interfaz.network.prefixlen


def _tipo(nombre):
    if nombre.startswith('ethernet') and '.' not in nombre:
        return TIPO_ETHERNET
    if re.fullmatch(r'ae[0-9]+', nombre):
        return TIPO_AGREGADO
    return 0


def _velocidad(texto):
    """La velocidad en Mb/s que dice el cortafuegos («1000»); 0 si no es un número («auto», «ukn») o no puede ser."""
    return L.entero(texto, 1, L.VELOCIDAD_MAXIMA) or 0


def lee_interfaces(resultado):
    """({índice: snmp.lectura.Interfaz}, [snmp.lectura.DireccionPropia]) de «show interface all». Los índices los pone
    la lectura (el orden de las interfaces), no el cortafuegos.

    - Los puertos son las interfaces físicas (ethernetX/Y) y los agregados (aeN) de <hw>, con su estado, su velocidad y
      su MAC. Su descripción no la da esta orden: se queda la que tenga el puerto (descripcion=None).
    - Las lógicas de <ifnet> (subinterfaces, VLAN, bucle local, túneles) no son puertos; una subinterfaz con su
      etiqueta de VLAN la lleva como VLAN de acceso, para la VLAN del segmento de su dirección (red/snmp.py).
    - La zona de cada una (la de <ifnet>), en Interfaz.zona: «Probar» las dice.
    - Las direcciones, las IPv4 de <ifnet> con su prefijo (la principal, las de <addr> y las de DHCP)."""
    interfaces, por_nombre = {}, {}

    def interfaz(nombre):
        if nombre not in por_nombre:
            indice = len(interfaces) + 1
            por_nombre[nombre] = interfaces[indice] = L.Interfaz(indice=indice, nombre=nombre, descripcion=None,
                                                                tipo=_tipo(nombre))
        return por_nombre[nombre]

    for e in resultado.findall('hw/entry'):
        nombre = _texto(e, 'name')
        if not nombre:
            continue
        i = interfaz(nombre)
        estado = _texto(e, 'state').lower()
        i.estado = 'conectado' if estado == 'up' else 'desconectado'
        i.velocidad = _velocidad(_texto(e, 'speed'))
        i.mac = L.mac(_texto(e, 'mac'))
    direcciones, vistas = [], set()
    for e in resultado.findall('ifnet/entry'):
        nombre = _texto(e, 'name')
        if not nombre:
            continue
        i = interfaz(nombre)
        i.zona = _texto(e, 'zone') or i.zona
        etiqueta = _texto(e, 'tag')
        if not i.es_puerto and L.vlan_valida(etiqueta):
            i.modo, i.vlan_acceso = 'acceso', L.vlan_valida(etiqueta)
        textos = [_texto(e, 'ip')] + [' '.join((m.text or '').split()) for m in e.findall('addr/member')]
        textos += [' '.join((m.text or '').split()) for m in e.findall('dyn-addr/member')]
        for texto in textos:
            par = _con_prefijo(texto)
            if par is not None and par[0] not in vistas:
                vistas.add(par[0])
                direcciones.append(L.DireccionPropia(par[0], par[1], i.indice))
    return interfaces, direcciones


def lee_arp(resultado, interfaces=None):
    """([snmp.lectura.EntradaArp], aviso o '') de «show arp all»: las completas y las estáticas (no las incompletas, sin
    MAC), una por IP. interfaz = el índice de la interfaz por su nombre (el de lee_interfaces), si se sabe; puerto = el
    puerto físico por el que la ve (<port>: el mismo en una subinterfaz o una interfaz de VLAN). El aviso, si el
    cortafuegos dice que tiene más de las que ha dado."""
    indices = {i.nombre: n for n, i in (interfaces or {}).items()}
    salida, vistas = [], set()
    for e in resultado.findall('entries/entry'):
        estado = _texto(e, 'status').lower()
        ip, mac = _ipv4(_texto(e, 'ip')), L.mac(_texto(e, 'mac'))
        if 'i' in estado or not ip or not mac or ip in vistas:
            continue
        vistas.add(ip)
        salida.append(L.EntradaArp(ip, mac, indices.get(_texto(e, 'interface')), _texto(e, 'port')))
    total = _texto(resultado, 'total')
    dadas = len(resultado.findall('entries/entry'))
    aviso = ''
    if (L.entero(total) or 0) > dadas:
        aviso = f'El cortafuegos dice que su tabla ARP tiene {total} entradas y ha dado {dadas}.'
    return salida, aviso
