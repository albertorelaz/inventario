"""
«Probar» un perfil de acceso: lee un equipo con el perfil y enseña su nombre, su fabricante, su modelo, su nº de
serie, su versión, su memoria (si la dice) y cuántos puertos tiene, sin guardar nada (escaner/snmp/cliente.lee_ya, sin
la tabla de MACs, los vecinos ni la tabla ARP). Solo la administración (la que cambia los perfiles): manda las
credenciales guardadas al equipo.

Un perfil de la API de un cortafuegos (escaner/api_panos.py) lee además cuántas direcciones propias y cuántas entradas
ARP tiene y sus zonas (las tres órdenes que lee la lectura periódica: así se sabe que su cuenta puede con todas), con
su espera corta propia (ESPERA_API, REINTENTOS_API) y, con ellas, un plazo (PLAZO_API) para que la página nunca se
corte. Si su certificado no se acepta, lo dice con la huella que presenta.

- Mientras las máquinas no tengan su perfil de acceso (Maquina.perfil_de_acceso, de b-maq), el equipo se escribe (su
  IP o su nombre) y se lee con la espera y los reintentos del perfil; si con ellos la página se cortaría antes de saber
  que un equipo no responde, se dice antes de probar.
- Cuando lo tengan, solo se eligen máquinas de ese perfil y se leen con una espera corta propia (ESPERA, REINTENTOS):
  nadie manda las credenciales a un equipo cualquiera, y el «no responde» llega siempre antes de que se corte. Y solo
  en el destino que dejó quien puede cambiar los perfiles (comprueba_destino, como la lectura periódica): el perfil de
  una máquina solo lo pone o lo cambia él, pero su IP principal o su nombre los cambia también quien edita las
  máquinas o las IPs. Un
  cortafuegos de un perfil de la API sin la huella de su certificado, solo en su IP principal de la red de dentro
  (donde_api(), como la lectura periódica y «Obtener la clave de API»): su nombre o una IP pública los puede poner
  quien edita la máquina, y con ellos decidiría adónde va la clave.

Un perfil de la API de un hipervisor (Proxmox VE o vCenter: escaner/hipervisores) no lee un equipo: lee su servidor
(el del perfil, que solo cambia la administración) con una lectura ligera, sin el detalle de cada virtual
(prueba_hipervisor()), con la espera corta y el plazo de la API, y enseña su versión, su clúster (o los de vCenter),
sus hosts y cuántas virtuales y plantillas tiene. Tampoco guarda nada.

Mientras se escribe, las credenciales solo van a un equipo del inventario (ip_del_destino): una IP de alguno de sus
segmentos o una IP registrada, nunca una del propio servidor (bucle local), de enlace local, de multidifusión, sin
especificar o reservada. Un nombre se resuelve una vez y se lee esa IP (no se vuelve a preguntar al DNS). Así nadie
saca la comunidad guardada (que la interfaz no enseña) mandándola a su propio PC o fuera de la red. Cada prueba se
apunta en el registro de la aplicación (logger «nucleo.auditoria»): quién, qué perfil, contra qué equipo y cómo fue.
"""
import ipaddress
import logging
import re
import socket
from dataclasses import dataclass, field, replace

from escaner.api_panos import ErrorAPI
from escaner.api_panos import lee_equipo as lee_api
from escaner.snmp.cliente import ErrorSNMP, lee_ya

from . import cifrado
from .models import SE_LEEN

PERMISO = 'descubrimiento.change_perfilacceso'      # el de cambiar los perfiles: solo la administración
ESPERA, REINTENTOS = 3, 1           # la espera corta propia, con las máquinas del perfil
# la de la API: tres peticiones HTTPS de 10 s como mucho, sin reintentos (el «no responde» llega antes de los 60 s)
ESPERA_API, REINTENTOS_API = 10, 0
LIMITE = 60                         # lo que espera el servidor web antes de cortar una página (config/gunicorn.conf.py)
MARGEN = 10                         # lo que tarda lo demás: leer el sistema y las interfaces de uno que sí responde
PLAZO_API = LIMITE - MARGEN         # el de una lectura por la API entera, con las esperas que sean (api_panos.Acceso)
# lo que nunca es un equipo del inventario, aunque caiga dentro de un segmento: (atributo de ipaddress, qué es)
PROHIBIDAS = (('is_loopback', 'de bucle local (el propio servidor)'), ('is_link_local', 'de enlace local'),
              ('is_multicast', 'de multidifusión'), ('is_unspecified', 'sin especificar'),
              ('is_reserved', 'reservada'))
registro = logging.getLogger('nucleo.auditoria')
NOMBRE = re.compile(r'^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9_-]{0,62})(\.[A-Za-z0-9]([A-Za-z0-9_-]{0,62}))*\.?$')


def maquinas_del_perfil(perfil):
    """Las máquinas que se leen con ese perfil; None mientras las máquinas no tengan su perfil de acceso (entonces el
    equipo se escribe)."""
    from maquinas.models import Maquina
    if not hasattr(Maquina, 'perfil_de_acceso'):
        return None
    return Maquina.objects.filter(perfil_de_acceso=perfil).select_related('ip_principal').order_by('nombre')


def donde(maquina):
    """Dónde se lee una máquina: en su IP principal o, si no tiene, por su nombre."""
    return str(maquina.ip_principal) if maquina.ip_principal_id else maquina.nombre


def destino_por_confirmar(maquina):
    """El destino de una máquina con perfil (donde()) si no es el que dejó quien puede cambiar los perfiles
    (Maquina.destino_confirmado); None si lo es o si no tiene perfil. El perfil solo lo pone o lo cambia la
    administración (el formulario y la importación lo comprueban), y al ponerlo su destino queda confirmado
    (Maquina.save), pero la IP principal o el nombre los cambia también quien edita las máquinas o las IPs, el escáner
    o una importación: así nadie que no pueda ver los perfiles decide adónde van sus credenciales."""
    if not maquina.perfil_de_acceso_id:
        return None
    ahora = donde(maquina)
    return ahora if ahora != maquina.destino_confirmado else None


def comprueba_destino(maquina):
    """donde(maquina), o DestinoNoValido si ha cambiado y nadie con PERMISO lo ha confirmado (destino_por_confirmar):
    la lectura periódica y «Probar» no le mandan nada."""
    ahora = destino_por_confirmar(maquina)
    if ahora is None:
        return donde(maquina)
    antes = maquina.destino_confirmado
    raise DestinoNoValido(
        f'ha cambiado adónde se lee: ahora sería {ahora}' + (f' (antes, {antes})' if antes else '')
        + ', y no lo ha confirmado nadie que pueda cambiar los perfiles de acceso. No se le ha mandado nada.')


def confirma_destino(maquina):
    """Su destino de ahora (donde()) queda confirmado, con su historial; sin perfil, ninguno. Solo quien puede cambiar
    los perfiles: «Confirmar» en Lecturas SNMP, al guardar la máquina en su formulario o al darla de alta con una
    importación."""
    maquina.destino_confirmado = donde(maquina) if maquina.perfil_de_acceso_id else ''
    type(maquina).objects.filter(pk=maquina.pk).update(destino_confirmado=maquina.destino_confirmado)


def donde_api(maquina, perfil):
    """Dónde se lee un cortafuegos por la API (donde()), o DestinoNoValido. Con la huella de su certificado en el
    perfil, donde diga la máquina: solo se le manda algo si presenta ese certificado. Sin ella, la confianza es la cadena
    del sistema y el nombre o la IP, que cambia quien puede editar la máquina (no solo la administración): solo en su IP
    principal, nunca una del propio servidor, de enlace local... (PROHIBIDAS) ni una pública, para la que cualquiera
    puede tener un certificado de una autoridad de confianza. Por su nombre, el DNS (o quien cambie el nombre de la
    máquina) decidiría adónde van la clave de API o la contraseña de «Obtener la clave de API»."""
    if perfil.huellas:
        return donde(maquina)
    try:
        ip = ipaddress.ip_address(donde(maquina)) if maquina.ip_principal_id else None
    except ValueError:
        ip = None
    if ip is None:
        raise DestinoNoValido(
            'no tiene IP principal y el perfil no tiene la huella de su certificado: sin huella, un cortafuegos solo se '
            'lee en su IP principal (por su nombre, el DNS, o quien cambie el nombre de la máquina, decidiría adónde '
            'van la clave y la contraseña). Ponle su IP principal (la de su gestión) o pon en el perfil la huella de su '
            'certificado. No se le ha mandado nada.')
    for atributo, que in PROHIBIDAS:
        if getattr(ip, atributo):
            raise DestinoNoValido(f'su IP principal, {ip}, es una dirección {que}: ahí no se mandan las credenciales '
                                  'del perfil. No se le ha mandado nada.')
    if ip.is_global:
        raise DestinoNoValido(
            f'su IP principal, {ip}, es pública y el perfil no tiene la huella de su certificado: sin huella, un '
            'cortafuegos solo se lee en una IP de la red de dentro (para una pública, cualquiera puede tener un '
            'certificado de una autoridad de confianza). Pon en el perfil la huella de su certificado. No se le ha '
            'mandado nada.')
    return str(ip)


def es_equipo(texto):
    """¿Es una IP o un nombre de equipo (sin espacios, ni nada que no lleve un nombre DNS)?"""
    try:
        ipaddress.ip_address(texto)
        return True
    except ValueError:
        return bool(NOMBRE.match(texto))


class DestinoNoValido(ValueError):
    """El equipo escrito no es uno al que se puedan mandar las credenciales (el texto dice por qué)."""


def resuelve(texto):
    """La IP de `texto` (una IP o un nombre, que se resuelve aquí, una vez)."""
    try:
        ip = ipaddress.ip_address(texto)
    except ValueError:
        try:
            infos = socket.getaddrinfo(texto, None, proto=socket.IPPROTO_UDP)
        except (OSError, UnicodeError):
            raise DestinoNoValido(f'«{texto}» no se encuentra en el DNS del servidor.') from None
        ip = ipaddress.ip_address(infos[0][4][0].split('%', 1)[0])
    return ip.ipv4_mapped if getattr(ip, 'ipv4_mapped', None) else ip


def ip_del_destino(texto):
    """La IP a la que se mandan las credenciales al probar `texto`; DestinoNoValido si no es un equipo del inventario."""
    from red.models import DireccionIP, Segmento
    ip = resuelve(texto)
    for atributo, que in PROHIBIDAS:
        if getattr(ip, atributo):
            raise DestinoNoValido(f'{ip} es una dirección {que}: ahí no se mandan las credenciales del perfil.')
    if not (Segmento.objects.filter(red__contiene=str(ip)).exists()
            or DireccionIP.objects.filter(direccion__host_es=str(ip)).exists()):
        raise DestinoNoValido(f'{ip} no es de ningún segmento del inventario ni una IP registrada: las credenciales '
                              'del perfil solo se mandan a los equipos de la red de la organización. Si es uno de '
                              'ellos, da de alta antes su segmento (Red → Segmentos).')
    return str(ip)


def apunta(usuario, perfil, equipo, ip, resultado):
    """La línea del registro de la aplicación de una prueba (sin las credenciales)."""
    como = f'error: {resultado.error}' if resultado.error else f'responde ({resultado.nombre or "sin nombre"})'
    registro.info('Probar perfil de acceso: usuario=%r perfil=%r (%s) equipo=%r ip=%s %s', usuario, str(perfil),
                  perfil.pk, equipo, ip, como)


def aviso_de_espera(perfil):
    """Si con la espera y los reintentos del perfil la página se cortaría antes de saber que un equipo no responde, lo
    que hay que saber ('' si no)."""
    segundos = perfil.espera * (perfil.reintentos + 1)
    if segundos <= LIMITE - MARGEN:
        return ''
    reintentos = f'{perfil.reintentos} reintento{"s" if perfil.reintentos != 1 else ""}'
    return (f'Con una espera de {perfil.espera} s y {reintentos}, un equipo que no responde tarda hasta {segundos} s '
            f'en decirlo, y esta página se corta a los {LIMITE} s: si no responde, aquí no se llegará a saber. Para '
            'probarlo, baja la espera o los reintentos del perfil.')


@dataclass
class Resultado:
    """Lo que se ha leído de un equipo (o por qué no se ha podido)."""
    equipo: str
    error: str = ''
    nombre: str = ''
    descripcion: str = ''
    fabricante: str = ''
    modelo: str = ''
    num_serie: str = ''
    version: str = ''
    memoria_mb: int = 0             # 0 si el equipo no la dice
    puertos: int = 0
    avisos: list = field(default_factory=list)
    por_api: bool = False
    direcciones: int = 0            # por la API: sus direcciones propias
    arp: int = 0                    # por la API: las entradas de su tabla ARP
    huella: str = ''                # por la API: la del certificado que presenta, si no se ha aceptado
    zonas: list = field(default_factory=list)       # por la API: las zonas de sus interfaces


@dataclass
class ResultadoHipervisor:
    """Lo que se ha leído de la API de un hipervisor (o por qué no se ha podido)."""
    equipo: str                     # el servidor del perfil
    error: str = ''
    huella: str = ''                # la del certificado que presenta, si no se ha aceptado
    api: str = ''                   # «Proxmox VE» o «vCenter»
    version: str = ''
    nombre: str = ''                # el del clúster de Proxmox VE (o su nodo, si va solo)
    clusteres: list = field(default_factory=list)   # vCenter: los nombres de sus clústeres
    hosts: list = field(default_factory=list)       # sus nombres, los MAS_HOSTS primeros
    n_hosts: int = 0
    virtuales: int = 0
    encendidas: int = 0
    plantillas: int = 0
    avisos: list = field(default_factory=list)
    en_inventario: list = field(default_factory=list)   # los clústeres del inventario con este perfil
    por_hipervisor: bool = True


MAS_HOSTS = 50                      # los nombres de los hosts que enseña la prueba


def prueba_hipervisor(perfil):
    """Lee la API del hipervisor del perfil (su servidor) sin guardar nada: un ResultadoHipervisor. Con la espera
    corta propia de la API y su plazo (la página nunca se corta); los errores nunca llevan el secreto."""
    from escaner.hipervisores.acceso import NOMBRES, ErrorHipervisor
    from escaner.hipervisores.ronda import LECTORES
    from maquinas.models import Cluster
    r = ResultadoHipervisor(perfil.servidor or '—', api=NOMBRES.get(perfil.tipo, ''),
                            en_inventario=list(Cluster.objects.filter(perfil_de_acceso=perfil).order_by('nombre')))
    try:
        acceso = perfil.acceso_hipervisor()
    except (cifrado.SinClave, cifrado.NoSeDescifra):
        r.error = (cifrado.problema() or perfil.aviso_claves()
                   or 'No se puede leer su secreto: hay que volver a escribirlo (Editar).')
        return r
    acceso = replace(acceso, espera=float(ESPERA_API), reintentos=REINTENTOS_API, plazo=float(PLAZO_API))
    try:
        acceso.comprueba()
    except ErrorHipervisor as e:
        r.error = f'El perfil no vale para leer: {frase(e)} Corrígelo (Editar).'
        return r
    try:
        lectura = LECTORES[perfil.tipo](acceso, ligera=True)
    except ErrorHipervisor as e:
        r.error, r.huella = f'{r.equipo}: {frase(e)}', e.huella
        return r
    except OSError as e:            # la red del servidor no llega (sin ruta, sin red...)
        r.error = f'{r.equipo}: no se llega desde el servidor ({e.strerror or e.__class__.__name__}).'
        return r
    nombres = sorted((h.nombre for h in lectura.hosts), key=str.lower)
    r.version, r.nombre, r.clusteres = lectura.version, lectura.nombre, lectura.clusteres
    r.hosts, r.n_hosts = nombres[:MAS_HOSTS], len(nombres)
    r.virtuales, r.plantillas = len(lectura.virtuales), lectura.plantillas
    r.encendidas = sum(1 for v in lectura.virtuales if v.encendida)
    r.avisos = lectura.avisos
    return r


def frase(texto):
    """Con mayúscula y punto al final (si no acaba ya en uno, o en «?» o «!»)."""
    texto = str(texto).strip()
    texto = f'{texto[:1].upper()}{texto[1:]}'
    return texto if texto.endswith(('.', '?', '!')) else f'{texto}.'


def prueba(perfil, equipo, corta=False, ip=None):
    """Lee el equipo (su IP o su nombre) con el perfil, sin guardar nada: un Resultado. corta = con la espera corta
    propia (las máquinas del perfil); ip = la IP en la que se lee (la de ip_del_destino), si no es la del equipo. Los
    errores nunca llevan la comunidad ni las claves (escaner/snmp/cliente.py)."""
    if perfil.es_hipervisor:
        return prueba_hipervisor(perfil)
    if perfil.tipo not in SE_LEEN:
        return Resultado(equipo, error=f'Un perfil «{perfil.get_tipo_display()}» todavía no se puede probar.')
    if perfil.es_api:
        return _prueba_api(perfil, equipo, corta, ip)
    try:
        credenciales = perfil.credenciales()
    except (cifrado.SinClave, cifrado.NoSeDescifra):
        return Resultado(equipo, error=cifrado.problema() or perfil.aviso_claves()
                         or 'No se pueden leer sus claves: hay que volver a escribirlas (Editar).')
    if corta:
        credenciales = replace(credenciales, espera=float(ESPERA), reintentos=REINTENTOS)
    try:
        credenciales.comprueba()
    except ErrorSNMP as e:
        return Resultado(equipo, error=f'El perfil no vale para leer: {frase(e)} Corrígelo (Editar).')
    try:
        lectura = lee_ya(ip or equipo, credenciales, macs=False, vecinos=False, arp=False)
    except ErrorSNMP as e:
        return Resultado(equipo, error=f'{equipo}: {frase(e)}')
    except OSError as e:            # la red del servidor no llega (sin ruta, sin red...)
        motivo = e.strerror or e.__class__.__name__
        return Resultado(equipo, error=f'{equipo}: no se llega desde el servidor ({motivo}).')
    s = lectura.sistema
    return Resultado(equipo, nombre=s.nombre, descripcion=s.descripcion, fabricante=s.fabricante, modelo=s.modelo,
                     num_serie=s.num_serie, version=s.version, memoria_mb=s.memoria_kb // 1024,
                     puertos=len(lectura.puertos()), avisos=lectura.avisos)


def _prueba_api(perfil, equipo, corta, ip):
    """prueba() de un perfil de la API de un cortafuegos: las tres órdenes de la lectura periódica, sin guardar nada."""
    try:
        acceso = perfil.acceso_api()
    except (cifrado.SinClave, cifrado.NoSeDescifra):
        return Resultado(equipo, por_api=True, error=cifrado.problema() or perfil.aviso_claves()
                         or 'No se puede leer su clave de API: hay que volver a escribirla (Editar).')
    if corta:
        acceso = replace(acceso, espera=float(ESPERA_API), reintentos=REINTENTOS_API)
    acceso = replace(acceso, plazo=float(PLAZO_API))
    try:
        acceso.comprueba()
    except ErrorAPI as e:
        return Resultado(equipo, por_api=True, error=f'El perfil no vale para leer: {frase(e)} Obtenla (Obtener la '
                                                     'clave de API) o escríbela (Editar).')
    try:
        lectura = lee_api(ip or equipo, acceso)
    except ErrorAPI as e:
        return Resultado(equipo, por_api=True, error=f'{equipo}: {frase(e)}', huella=e.huella)
    s = lectura.sistema
    return Resultado(equipo, nombre=s.nombre, descripcion=s.descripcion, fabricante=s.fabricante, modelo=s.modelo,
                     num_serie=s.num_serie, version=s.version, memoria_mb=s.memoria_kb // 1024,
                     puertos=len(lectura.puertos()), avisos=lectura.avisos, por_api=True,
                     direcciones=len(lectura.direcciones), arp=len(lectura.arp),
                     zonas=sorted({i.zona for i in lectura.interfaces.values() if i.zona}))
