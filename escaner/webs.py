"""
Las webs de la red (la lista «Apps encontradas»: descubrimiento.WebEncontrada). Después del escaneo de puertos
(escaner/puertos.py: lee() va detrás de los certificados, fuera de su transacción) se pide la página de inicio de cada
puerto web que acaba de ver abierto. Solo esas IPs (las de los segmentos con «Escanear»; las de las máquinas excluidas
del descubrimiento, nunca) y esos puertos: nada de internet.

- Qué puertos: los TCP de un servicio web (SERVICIOS_WEB) o con un número de PUERTOS_WEB, y cualquiera que hable HTTP
  (lo ha visto la identificación de servicios, justo antes: escaner/identificacion.py); el que habla otra cosa (SSH en
  el 8080, AJP en el 8009), no, aunque esté en un puerto web. Tampoco los de NO_SON_WEB (WSD y WinRM, de Windows:
  hablan HTTP, pero no son una página).
- Cómo: un GET de «/» con Host = la IP (y el puerto, si no es el de siempre), un User-Agent que dice que es el
  inventario y las cabeceras de cualquier GET (Accept, Accept-Encoding: identity y Connection: close). Nada más: ni
  cookies ni credenciales de ningún tipo. Directo, sin proxy; ESPERA segundos por operación, PLAZO para todo lo de un
  puerto y, de la página, MAXIMO bytes como mucho (el <title> va al principio). Por HTTPS en los puertos TLS (los de
  escaner/certificados y HTTPS_PRIMERO, y los que hablan TLS), sin comprobar el certificado y sin nombre (SNI): se pide a la IP, como un
  navegador con https://IP. Por HTTP en los demás. Si lo que responde dice que era el otro (un 400 como el de «plain
  HTTP request sent to HTTPS port», algo que no es HTTP, un saludo TLS que no sale, una conexión cortada), se prueba el
  otro una vez.
- Por su nombre: un servidor con varias webs en la misma IP enseña cada una solo a quien la pide por su nombre. Así
  que cada puerto se pide además con los nombres que se le conocen (escaner/nombres.py: los del inventario y los del
  certificado que enseña a la IP), el nombre en el saludo TLS (SNI) y en Host. A la misma IP, siempre: el nombre no se
  busca en el DNS. Igual que a la IP: los mismos límites, las mismas cabeceras y las mismas redirecciones. Los nombres
  nuevos se prueban cuando se lee la de la IP (y si responde como web o su saludo TLS no sale: hay servidores que sin
  nombre no saludan), por turnos si no caben todos, y solo se apunta la que enseña algo suyo (sin_nada_propio): con el
  mismo código, la misma ruta, el mismo título y el mismo certificado que la de la IP (la leída en esa pasada o, si no
  toca leerla, lo último que se leyó bien de ella), es la misma web. Una que ya tiene su fila se relee como las demás
  (RELEER; si su última lectura falló, REINTENTAR) y, si ya no enseña nada suyo, se queda lo de antes, con el porqué en
  su error.
- Redirecciones: solo se siguen las que van a la misma IP (o al mismo nombre con el que se está pidiendo, que es la
  misma IP: no se busca en el DNS) y a uno de los puertos web que se acaban de ver abiertos en ella (otro esquema, otra
  ruta o uno de esos puertos), REDIRECCIONES como mucho. La que va a otra máquina u otro nombre, o a otro puerto de la
  IP (uno cerrado, o el 9100 de una impresora, que imprime lo que le llega), se apunta («Redirige a») y no se sigue: no
  se le manda nada.
- Un puerto leído bien hace menos de RELEER no se vuelve a leer (uno que falló, REINTENTAR): una web cambia poco, y así
  cada escaneo de puertos (cada 3 horas por defecto) no las pide todas otra vez.
- Lo que se apunta, una fila por puerto (y nombre): el código HTTP, la URL de la última respuesta (sin lo que va detrás
  de «?», «;» o «#»: puede llevar una sesión), el título (con las entidades traducidas, sin caracteres de control ni
  espacios de más, recortado), la cabecera Server, el tipo de contenido, adónde redirige (si no se sigue: su URL, con
  un nombre de máquina limpio y LARGO_URL como mucho), el último error y cuándo se vio y se leyó; en HTTPS, la huella
  del certificado que presenta y el de Certificados con esa huella (los apunta el paso de los certificados, justo antes,
  a la IP y con cada nombre). Si una lectura falla, se queda lo de la última que salió bien, con el error.
- Cuándo se vio (ultima_vez, con la que la limpieza borra las que no se ven): la de la IP, cada vez que se ve su puerto
  abierto, se lea o no; la leída por un nombre, solo cuando se lee y enseña algo suyo (que su puerto esté abierto no
  dice que ese nombre siga teniendo su web). Así la de un nombre que ya no tiene web deja de verse y se borra.
- Qué es (escaner/huellas_web.py): con lo leído (el título, el servidor, las pistas del principio de su HTML, el
  certificado, el puerto y el servicio) se apunta su categoría y su producto. Del HTML solo se guardan esas pistas (las
  claves de huellas_web.MARCAS que salen en sus primeros PISTAS_HTML bytes), no el HTML.
- La gestión remota de un servidor (un iDRAC, un iLO...) que se reconoce así, leída a la IP: además, sin credenciales
  y solo con GET, lo poco que enseña a cualquiera de su servidor (huellas_web.EXTRA: la raíz de Redfish, el XML del
  iLO), con GESTION_MAXIMO bytes y PLAZO_GESTION segundos como mucho, sin seguir redirecciones. Nunca a los puertos de
  servicios.NO_SE_TOCAN ni a lo que no es gestión remota (una impresora, un autómata). De ahí su nº de serie, su
  modelo y su nombre, con los que se asocia a su máquina (descubrimiento/gestion.py).
- TLS (escaner/saludo_tls.py): si el saludo moderno no sale por lo que pide el equipo (TLS 1.0, una clave DH pequeña,
  un certificado con una firma que ya no se acepta), se repite una vez con lo de antes, solo para leer; la web queda
  con «Cifrado débil» (el protocolo y el cifrado) y, el puerto, con su aviso (C).
Lo que llega de la red no es de fiar: se guarda limpio y recortado, y la web lo enseña como texto. El HTML no se
ejecuta ni se pinta nunca: solo se busca su <title> y sus pistas. Todo queda en el historial firmado «Escáner», con
«Leída en http://ip:puerto» (o «Leída en https://nombre (IP ip)»).
"""
import codecs
import hashlib
import html
import http.client
import io
import ipaddress
import logging
import re
import socket
import ssl
import time
import unicodedata
import zlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import quote, urljoin, urlsplit

import pghistory
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone

from . import certificados, clasificacion, huellas_web, nombres, saludo_tls
from .puertos import SERVICIOS
from .servicios import NO_SE_TOCAN

AUTOR = 'Escáner'
log = logging.getLogger(__name__)
# los servicios de escaner/puertos.SERVICIOS que son una web (una página que se abre con el navegador). No winrm (la
# gestión remota de Windows habla HTTP, pero no tiene página), docker ni kubernetes-api (son APIs), elasticsearch,
# influxdb ni las bases de datos (tampoco son una web), ni impresora-jetdirect (el 9100 imprime lo que le llega)
SERVICIOS_WEB = frozenset({'http', 'http-alt', 'https', 'https-alt', 'proxmox', 'webmin', 'kibana'})
# y los números: los de esos servicios en SERVICIOS (aunque una persona le haya cambiado el servicio al puerto) y los de
# PUERTOS_COMUNES que suelen ser una web: 81-85, 8001, 8002, 8082, 8083, 8090 y 8181 (más HTTP), 444, 7443 y 10443 (más
# HTTPS), 1311, 2301 y 2381 (consolas de gestión de servidores), 2082-2087 y 2096 (paneles de alojamiento web), 4848 y
# 7001 (consolas de servidores de aplicaciones), 8834 (la consola de un escáner de vulnerabilidades) y 16992-16993 (la
# gestión remota de PCs). No los demás de PUERTOS_COMUNES: 8009 (AJP, no es HTTP), 8089 y 8200 (APIs), 5800
# (escritorio remoto), los de impresoras, bases de datos, correo...
PUERTOS_WEB = frozenset({p for p, s in SERVICIOS.items() if s in SERVICIOS_WEB} | {
    81, 82, 83, 84, 85, 444, 1311, 2082, 2083, 2086, 2087, 2096, 2301, 2381, 4848, 7001, 7443, 8001, 8002, 8082, 8083,
    8090, 8181, 8834, 10443, 16992, 16993})
# los que no se leen nunca como web, aunque hablen HTTP: los de Windows que van por HTTP.sys (Microsoft-HTTPAPI) sin
# ser una página. 5357 y 5358, WSD (Web Services for Devices: lo que anuncia un equipo con Windows y sus impresoras y
# escáneres en la red), y 5985, 5986 y 47001, WinRM (la gestión remota de Windows, que es una API). Un equipo con
# Windows tiene el 5357 abierto casi siempre: leídos, llenaban «Apps encontradas» con un 503 por equipo. Se siguen
# escaneando e identificando (escaner/servicios.py: wsd y winrm), solo no se piden como web
NO_SON_WEB = frozenset({5357, 5358, 5985, 5986, 47001})
# los que se piden primero por HTTPS: los TLS de escaner/certificados (también los de un servicio de SERVICIOS_TLS) y
# estos de PUERTOS_WEB, que suelen ser solo HTTPS
HTTPS_PRIMERO = certificados.PUERTOS_TLS | {444, 1311, 2083, 2087, 2096, 2381, 4848, 8834, 10000, 16993}
SIMULTANEAS = 20            # lecturas a la vez (como los certificados)
ESPERA = 5                  # segundos por operación: conectar, el saludo TLS, mandar la petición y cada lectura
PLAZO = 20                  # segundos para todo lo de un puerto, con el otro esquema y las redirecciones
MAXIMO = 256 * 1024         # bytes de la página, como mucho
PISTAS_HTML = 16 * 1024     # y, aunque ya haya llegado el </title>, lo que se lee para las pistas (sin esperar: CORTA)
CORTA = 0.3                 # segundos que se espera cada trozo después del </title>
PLAZO_GESTION = 10          # segundos para lo que se pide además a una gestión remota (huellas_web.EXTRA)
CABECERAS = 64 * 1024       # y de la línea de estado y las cabeceras de cada respuesta
REDIRECCIONES = 3           # las que se siguen, como mucho
RELEER = timedelta(hours=20)        # una web leída bien no se vuelve a leer antes (una vez al día, más o menos)
REINTENTAR = timedelta(hours=2)     # ni una que falló (con la frecuencia de siempre, en el siguiente escaneo)
# lo que dice el error de la leída por un nombre que ha respondido sin nada suyo (sin_nada_propio): se ha leído bien,
# así que se relee como las leídas bien (RELEER)
LO_MISMO_QUE_LA_IP = 'Por este nombre enseña lo mismo que la IP.'
EN_OTRO_PUERTO = 'Por este nombre acaba en otro puerto.'
LEIDA_SIN_NADA_SUYO = frozenset({LO_MISMO_QUE_LA_IP, EN_OTRO_PUERTO})
AGENTE = 'inventario (lectura de webs)'
LARGO_TITULO = 200
LARGO_SERVIDOR = 200
LARGO_URL = 500
LARGO_ERROR = 200
LARGO_RUTA = 2000           # la de una redirección que se sigue

DEFECTO = {'http': 80, 'https': 443}
REDIRIGE = frozenset({301, 302, 303, 307, 308})
# lo que se deja tal cual en la ruta de una petición (lo demás va con %): lo que permite una URL sin espacios
SEGUROS = "/%:@!$&'()*+,;=-._~"
CON_TITULO = ('', 'text/html', 'application/xhtml+xml')     # los tipos en los que se busca (sin tipo, también)

# el <title>: con re.A, para que «ı» o «K» no cuenten como sus letras ASCII
_APERTURA = re.compile(r'<title(?=[\s/>])', re.I | re.A)
_CIERRE = re.compile(r'</title[\s/>]', re.I | re.A)
_CIERRE_BYTES = re.compile(rb'</title[\s/>]', re.I)
_META = re.compile(rb'<meta[^>]{0,500}?charset\s*=\s*["\']?\s*([A-Za-z0-9._:-]{1,40})', re.I)
_CHARSET = re.compile(r'charset\s*=\s*["\']?\s*([A-Za-z0-9._:-]{1,40})', re.I | re.A)
_TIPO = re.compile(r'[a-z0-9][a-z0-9!#$&^_.+-]{0,48}/[a-z0-9][a-z0-9!#$&^_.+-]{0,48}')
# un nombre de máquina (ya en ASCII y en minúsculas): letras, cifras, «-» y «_», en partes de 63 como mucho
_NOMBRE = re.compile(r'[a-z0-9_-]{1,63}(\.[a-z0-9_-]{1,63})*\.?')
LARGO_NOMBRE = 253
_RUTA = re.compile(r'/[!-~]*')
# las codificaciones que no son las de una página: las que los navegadores no usan nunca o no son texto
NO_VALEN = frozenset({'utf-7', 'unicode-escape', 'raw-unicode-escape', 'idna', 'punycode', 'undefined', 'charmap',
                      'mbcs', 'oem'})
# las que los navegadores leen como windows-1252
COMO_1252 = frozenset({'ascii', 'iso8859-1', 'latin-1'})
BOMS = ((codecs.BOM_UTF8, 'utf-8'), (codecs.BOM_UTF16_LE, 'utf-16-le'), (codecs.BOM_UTF16_BE, 'utf-16-be'))


# ------------------------------------------------------------------------------------------------- lo que se apunta
@dataclass
class Lectura:
    """Lo que sale de leer una web (lee_una), con los textos ya limpios y recortados. codigo None: no ha respondido
    nada que sea HTTP (error dice por qué)."""
    esquema: str = ''
    codigo: int | None = None
    url: str = ''
    titulo: str = ''
    servidor: str = ''
    tipo: str = ''
    redirige_a: str = ''
    huella: str = ''            # la SHA-256 del certificado de la última respuesta por HTTPS
    error: str = ''
    # para pedirla después por sus nombres (no se apunta): los nombres DNS del certificado de su propio puerto (el de
    # la primera respuesta), tal cual (escaner/nombres.py los comprueba); el esquema con el que ha respondido su propio
    # puerto (el de la URL puede ser el de otro, tras una redirección), y si no ha respondido porque el saludo TLS no
    # sale (puede que sin nombre no salude)
    nombres_certificado: tuple = field(default=(), compare=False, repr=False)
    en_su_puerto: str = field(default='', compare=False, repr=False)
    fallo_tls: bool = field(default=False, compare=False, repr=False)
    # para saber qué es (huellas_web.clasifica): el sujeto y el emisor de ese certificado, las pistas del HTML de la
    # última respuesta, el protocolo y el cifrado si solo saludó con lo de antes (saludo_tls) y lo que ha dicho su
    # gestión remota (huellas_web.junta)
    sujeto: str = field(default='', compare=False, repr=False)
    emisor: str = field(default='', compare=False, repr=False)
    pistas: tuple = field(default=(), compare=False, repr=False)
    cifrado_debil: str = field(default='', compare=False, repr=False)
    gestion: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass
class Objetivo:
    """Un puerto web que se lee: su IP (texto), su número, el PuertoAbierto (con su DireccionIP), si se pide primero
    por HTTPS y los puertos web que se han visto abiertos en su IP (los únicos a los que se sigue una redirección)."""
    ip: str
    puerto: int
    abierto: object
    https: bool
    puertos_web: frozenset = frozenset()

    def donde(self, nombre=''):
        """Lo que se ha leído, para el historial y los errores: «https://192.0.2.10» o, por un nombre,
        «https://intranet.example.org (IP 192.0.2.10)»."""
        esquema = 'https' if self.https else 'http'
        if nombre:
            return f'{esquema}://{_host(nombre, self.puerto, esquema)} (IP {self.ip})'
        return f'{esquema}://{_host(self.ip, self.puerto, esquema)}'


@dataclass
class Resultado:
    puertos: int = 0            # puertos web abiertos
    leidas: int = 0             # los que tocaba leer (los demás se leyeron hace poco: RELEER y REINTENTAR)
    responden: int = 0          # de esos, los que responden HTTP
    nuevas: list = field(default_factory=list)      # las WebEncontrada que responden por primera vez
    errores: list = field(default_factory=list)     # (dónde, por qué): lo que no se ha podido apuntar
    por_nombre: int = 0         # lecturas por un nombre (escaner/nombres.py)
    sin_nada_propio: int = 0    # de esas, las de un nombre nuevo que no se apuntan: no enseñan nada suyo
    sin_probar: int = 0         # nombres que no se prueban: no caben en los topes (nombres.que_topes)
    no_valen: int = 0           # nombres de los certificados que no se pueden pedir (no son un nombre que vale)
    ejemplos: list = field(default_factory=list)    # unos pocos de esos, limpios, para el log
    clasificadas: int = 0       # las de antes que se clasifican con lo guardado (clasificacion.pendientes)

    def texto(self):
        partes = [f'{self.puertos} puertos web', f'{self.leidas} leídos', f'{self.responden} responden',
                  f'{len(self.nuevas)} nuevas']
        if self.puertos > self.leidas:
            partes.append(f'{self.puertos - self.leidas} leídos hace poco (no se releen)')
        if self.por_nombre:
            partes.append(f'{self.por_nombre} lecturas por nombre' + (
                f' ({self.sin_nada_propio} sin nada distinto de lo de su IP: no se apuntan)' if self.sin_nada_propio
                else ''))
        if self.sin_probar:
            partes.append(f'{self.sin_probar} nombres sin probar ({nombres.que_topes()})')
        if self.clasificadas:
            partes.append(f'{self.clasificadas} clasificadas con lo guardado')
        if self.errores:
            partes.append(f'{len(self.errores)} con error')
        return 'Webs: ' + ', '.join(partes)


# ---------------------------------------------------------------------------------------------- los textos leídos
def limpio(texto, largo):
    """Un texto de la red, para guardarlo y enseñarlo: sin caracteres de control ni invisibles (los de cambiar el
    sentido de la escritura, los de anchura cero...), con los espacios juntos y recortado a `largo` (con «…»)."""
    texto = ' '.join(str(texto or '').split())[:largo * 2]
    trozos = []
    for c in texto:
        categoria = unicodedata.category(c)
        if categoria == 'Cc':
            trozos.append(' ')
        elif categoria[0] != 'C':
            trozos.append(c)
    texto = ' '.join(''.join(trozos).split())
    return texto if len(texto) <= largo else texto[:largo - 1].rstrip() + '…'


def _de_cabecera(valor):
    """El valor de una cabecera: http.client la lee como latin-1; si eran bytes UTF-8, como UTF-8."""
    valor = str(valor or '')
    try:
        return valor.encode('latin-1').decode('utf-8')
    except UnicodeError:
        return valor


def _codificacion(nombre, de_meta=False):
    """El nombre en Python de la codificación de una página (None si no es una que valga). latin-1 y ASCII, como
    windows-1252 (como los navegadores); UTF-16 en un <meta>, UTF-8 (si se ha leído el <meta>, no es UTF-16)."""
    if isinstance(nombre, bytes):
        nombre = nombre.decode('ascii', errors='replace')
    if not nombre:
        return None
    try:
        info = codecs.lookup(nombre)
    except (LookupError, ValueError):
        return None
    cual = info.name.replace('_', '-')
    if not getattr(info, '_is_text_encoding', True) or cual in NO_VALEN:
        return None
    if cual in COMO_1252:
        return 'cp1252'
    if de_meta and cual.startswith(('utf-16', 'utf-32')):
        return 'utf-8'
    return info.name


def _texto(datos, tipo_cabecera=''):
    """Los bytes de una página como texto: por su BOM, el charset de su Content-Type o el de su <meta> (en los primeros
    4 KB); si no dice nada, UTF-8 si lo es y, si no, windows-1252."""
    for bom, nombre in BOMS:
        if datos.startswith(bom):
            return datos[len(bom):].decode(nombre, errors='replace')
    m = _CHARSET.search(tipo_cabecera or '')
    codificacion = _codificacion(m.group(1)) if m else None
    if codificacion is None:
        m = _META.search(datos, 0, 4096)
        codificacion = _codificacion(m.group(1), de_meta=True) if m else None
    if codificacion:
        return datos.decode(codificacion, errors='replace')
    try:
        # estricto, pero sin quejarse de un carácter cortado al final (la página se corta en MAXIMO)
        return codecs.getincrementaldecoder('utf-8')().decode(datos)
    except UnicodeDecodeError:
        return datos.decode('cp1252', errors='replace')


def _sin_comentarios(texto):
    """El HTML sin sus comentarios (<!-- -->), de una pasada."""
    trozos, i = [], 0
    while True:
        j = texto.find('<!--', i)
        if j < 0:
            trozos.append(texto[i:])
            break
        trozos.append(texto[i:j])
        k = texto.find('-->', j + 4)
        if k < 0:
            break
        i = k + 3
    return ''.join(trozos)


def titulo_de(datos, tipo_cabecera=''):
    """El <title> de una página (sus bytes y su cabecera Content-Type), limpio y recortado ('' si no tiene)."""
    texto = _sin_comentarios(_texto(datos, tipo_cabecera))
    m = _APERTURA.search(texto)
    if m is None:
        return ''
    inicio = texto.find('>', m.end())
    if inicio < 0:
        return ''
    inicio += 1
    fin = _CIERRE.search(texto, inicio)
    contenido = texto[inicio:fin.start() if fin else inicio + LARGO_TITULO * 5]
    return limpio(html.unescape(contenido[:LARGO_TITULO * 5]), LARGO_TITULO)


def _tipo(valor):
    """El tipo de contenido (text/html), sin sus parámetros; '' si no lo parece."""
    tipo = str(valor or '').split(';', 1)[0].strip().lower()
    return tipo if _TIPO.fullmatch(tipo) else ''


# ------------------------------------------------------------------------------------------------------ las URLs
def _host(ip, puerto, esquema):
    """El Host de la petición (y de la URL): la IP (o el nombre; la IPv6, entre corchetes) y el puerto si no es el de
    siempre del esquema."""
    host = f'[{ip}]' if ':' in str(ip) else str(ip)
    return host if not puerto or puerto == DEFECTO[esquema] else f'{host}:{puerto}'


def _ruta(path, query=''):
    """La ruta de una petición: lo que no puede ir en ella (espacios, caracteres de control, letras con tilde...), con
    %; solo ASCII visible."""
    ruta = quote(path or '/', safe=SEGUROS)
    if not ruta.startswith('/'):
        ruta = '/' + ruta
    if query:
        ruta += '?' + quote(query, safe=SEGUROS + '?')
    return ruta


def _url(esquema, host, puerto, ruta):
    """La URL que se apunta (la de la web o adónde redirige): sin usuario ni contraseña ni lo que va detrás de «?», «;»
    o «#» (puede llevar una sesión o un token), y de LARGO_URL como mucho: si no cabe, solo esquema://host:puerto/ y,
    si ni eso cabe, ''."""
    ruta = ruta.split('?', 1)[0].split(';', 1)[0].split('#', 1)[0] or '/'
    base = f'{esquema}://{_host(host, puerto, esquema)}'
    for url in (base + ruta, base + '/'):
        if len(url) <= LARGO_URL:
            return url
    return ''


def _nombre(host):
    """El nombre de máquina de una URL, para apuntarlo: en ASCII (el de otras letras, como lo pide un navegador:
    «xn--...») y solo con letras, cifras, «-», «_» y puntos; '' si no lo es (lleva caracteres de control, los de cambiar
    el sentido de la escritura, espacios...) o pasa de LARGO_NOMBRE."""
    try:
        host = host.encode('idna').decode('ascii').lower()
    except UnicodeError:
        return ''
    return host if len(host) <= LARGO_NOMBRE and _NOMBRE.fullmatch(host) else ''


def _destino(ip, esquema, puerto, ruta, location, nombre=''):
    """Adónde va una redirección de lo que se ha pedido a la IP o, con `nombre`, por ese nombre: (esquema, puerto, ruta,
    nombre) si es a la misma IP: a la IP (nombre '') o al mismo nombre (que es la misma IP: el nombre no se busca en el
    DNS); si es a otra máquina o a otro nombre, el texto de su URL (para apuntarlo); None si no se entiende o no es
    http ni https."""
    location = _de_cabecera(location).strip()
    if not location or len(location) > LARGO_RUTA:
        return None
    try:
        partes = urlsplit(urljoin(f'{esquema}://{_host(nombre or ip, puerto, esquema)}{ruta}', location))
        nuevo = partes.scheme.lower()
        host = partes.hostname or ''
        otro_puerto = partes.port
    except ValueError:
        return None
    if nuevo not in DEFECTO or not host:
        return None
    try:
        otra_ip = ipaddress.ip_address(host)
    except ValueError:
        otra_ip = None
    if otra_ip == ip:
        mismo = ''
    elif nombre and otra_ip is None and nombres.valido(host) == nombre:
        mismo = nombre
    else:
        mismo = None
    if mismo is not None:
        ruta = _ruta(partes.path, partes.query)
        if len(ruta) > LARGO_RUTA or not _RUTA.fullmatch(ruta):
            return None
        return nuevo, otro_puerto or DEFECTO[nuevo], ruta, mismo
    # otra máquina: una IP o un nombre. Una IPv6 con zona («fe80::1%eth0») no es de otra máquina, y lo que va detrás
    # del «%» puede ser cualquier cosa: no se entiende
    if otra_ip is not None:
        if getattr(otra_ip, 'scope_id', None):
            return None
        host = str(otra_ip)
    else:
        host = _nombre(host)
        if not host:
            return None
    return _url(nuevo, host, otro_puerto, _ruta(partes.path)) or None


# --------------------------------------------------------------------------------------------------------- la red
class _Fallo(Exception):
    """Una petición que no sale: el texto del error, si apunta a que el puerto es del otro esquema, si es el saludo TLS
    lo que no sale (tls) y, si el saludo salió, el certificado (der)."""

    def __init__(self, texto, otro_esquema=False, tls=False, der=None):
        super().__init__(texto)
        self.otro_esquema = otro_esquema
        self.tls = tls
        self.der = der


class _Plazo:
    """El plazo de una lectura: cada operación espera como mucho `espera` o lo que quede, si es menos (recortada: la
    última ha sido así, o ya no quedaba nada)."""

    def __init__(self, segundos, espera):
        self.hasta = time.monotonic() + segundos
        self.espera = espera
        self.recortada = False

    def ahora(self):
        """La espera de la siguiente operación. TimeoutError si ya no queda nada."""
        queda = self.hasta - time.monotonic()
        self.recortada = queda < self.espera
        if queda <= 0:
            raise TimeoutError('se ha acabado el plazo')
        return min(self.espera, queda)


class _Lector(io.RawIOBase):
    """Lo que lee http.client del socket: cada lectura espera como mucho lo que diga el plazo, y en total no pasan de
    `quedan` bytes (después, como si se hubiera cerrado)."""

    def __init__(self, sock, plazo, quedan):
        super().__init__()
        self._sock = sock
        self._plazo = plazo
        self.quedan = quedan
        self.corta = None       # si se pone, cada lectura espera como mucho eso (lo de después del </title>)

    def readable(self):
        return True

    def readinto(self, b):
        n = min(len(b), self.quedan)
        if n <= 0:
            return 0
        espera = self._plazo.ahora()
        self._sock.settimeout(espera if self.corta is None else min(espera, self.corta))
        leidos = self._sock.recv_into(b, n)
        self.quedan -= leidos
        return leidos


class _Socket:
    """Lo único que usa http.client.HTTPResponse de su socket: makefile('rb'), aquí con el _Lector."""

    def __init__(self, lector):
        self._lector = lector

    def makefile(self, *args, **kwargs):
        return io.BufferedReader(self._lector)


@dataclass
class _Respuesta:
    codigo: int
    servidor: str = ''
    tipo: str = ''              # la cabecera Content-Type, tal cual
    location: str = ''
    cuerpo: bytes = b''
    huella: str = ''
    der: bytes = b''            # el certificado, en HTTPS
    cifrado_debil: str = ''     # si solo ha saludado con lo de antes (saludo_tls)


def _contexto(antiguo=False):
    """TLS sin comprobar el certificado ni su nombre: no se le manda nada que no pueda ver cualquiera y solo se lee lo
    que enseña (y la huella del certificado, para enlazarlo con el de Certificados). El nombre, si se pide por uno, va
    en el saludo (SNI): solo para que el servidor sepa qué web enseñar. antiguo: el de un equipo viejo (saludo_tls),
    solo después de que el moderno no salga."""
    return saludo_tls.antiguo(alpn=True) if antiguo else saludo_tls.moderno(alpn=True)


ACEPTA = 'text/html,application/xhtml+xml,*/*;q=0.8'
ACEPTA_GESTION = 'application/json,text/xml,*/*;q=0.8'


def _peticion(host, ruta, acepta=ACEPTA):
    """Lo que se manda, entero: un GET sin cookies ni credenciales."""
    if not _RUTA.fullmatch(ruta):
        raise ValueError('ruta no válida')
    return (f'GET {ruta} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: {AGENTE}\r\n'
            f'Accept: {acepta}\r\nAccept-Encoding: identity\r\n'
            'Connection: close\r\n\r\n').encode('ascii')


def _por_que(e, plazo):
    """El texto del error de una petición."""
    if isinstance(e, TimeoutError):
        if plazo.recortada:
            return f'No acaba de responder en {PLAZO:g} s.'
        return f'No responde en {plazo.espera:g} s.'
    if isinstance(e, ConnectionRefusedError):
        return 'Rechaza la conexión.'
    if isinstance(e, http.client.RemoteDisconnected):
        return 'Cierra la conexión sin responder.'
    if isinstance(e, ConnectionError):
        return 'Corta la conexión.'
    if isinstance(e, ssl.SSLError):
        return f'El saludo TLS no sale bien ({limpio(e.reason or type(e).__name__, 60)}).'
    if isinstance(e, http.client.BadStatusLine):
        return 'Lo que responde no es HTTP.'
    if isinstance(e, http.client.HTTPException):
        return 'Su respuesta no es HTTP válido.'
    if isinstance(e, OSError):
        return f'No se llega ({limpio(e.strerror or type(e).__name__, 80)}).'
    return f'No se ha podido leer ({type(e).__name__}).'


def _cuerpo(respuesta, lector=None, maximo=None, hasta_el_titulo=True):
    """El principio del cuerpo: hasta MAXIMO bytes (o `maximo`) o el final del <title>, lo que llegue antes; tras el
    </title>, hasta PISTAS_HTML bytes de lo que ya esté llegando (cada trozo espera CORTA como mucho: una página que no
    se cierra nunca no hace esperar). hasta_el_titulo=False: todo, hasta `maximo` (lo de la gestión remota). Si se
    corta o se acaba el plazo, lo que haya llegado."""
    maximo = MAXIMO if maximo is None else maximo
    datos = bytearray()
    titulo = False
    try:
        while len(datos) < maximo:
            trozo = respuesta.read1(min(16384, maximo - len(datos)))
            if not trozo:
                break
            desde = max(0, len(datos) - 8)
            datos += trozo
            if hasta_el_titulo and not titulo and _CIERRE_BYTES.search(datos, desde):
                titulo = True
                if lector is None:
                    break
                lector.corta = CORTA
            if titulo and len(datos) >= PISTAS_HTML:
                break
    except http.client.IncompleteRead as e:
        datos += e.partial[:maximo - len(datos)]
    except (OSError, http.client.HTTPException, ValueError):
        pass
    return bytes(datos)


def _descomprime(datos, codificacion):
    """El cuerpo sin comprimir (gzip o deflate, aunque se ha pedido sin), MAXIMO bytes como mucho; b'' si no se puede."""
    codificacion = (codificacion or '').strip().lower()
    if codificacion in ('', 'identity'):
        return datos
    formatos = {'gzip': (16 + zlib.MAX_WBITS,), 'x-gzip': (16 + zlib.MAX_WBITS,),
                'deflate': (zlib.MAX_WBITS, -zlib.MAX_WBITS)}.get(codificacion, ())
    for wbits in formatos:
        try:
            return zlib.decompressobj(wbits).decompress(datos, MAXIMO)
        except zlib.error:
            continue
    return b''


def _saluda(ip, puerto, plazo, nombre):
    """(conexión TLS ya saludada, cifrado débil): con el saludo moderno y, si no sale por lo que pide el equipo
    (saludo_tls.vale_el_antiguo), una vez más, en otra conexión, con lo de antes (cifrado débil: su protocolo y su
    cifrado). _Fallo si no sale ninguno (con el porqué del moderno). Del moderno se guarda solo el porqué, no su error:
    con su traceback, que lleva este marco, haría un ciclo con él y, por su f_back, con el de _pide (su respuesta, su
    lector y su conexión), que solo deshace el recolector de basura, en cualquier orden."""
    primero = ''
    for antiguo in (False, True):
        try:
            tcp = socket.create_connection((str(ip), puerto), timeout=plazo.ahora())
        except OSError as e:
            otra = bool(primero)
            raise _Fallo(primero or _por_que(e, plazo), otro_esquema=otra, tls=otra) from None
        sock = tcp
        try:
            sock = _contexto(antiguo).wrap_socket(tcp, server_hostname=nombre or None, do_handshake_on_connect=False)
            sock.settimeout(plazo.ahora())
            sock.do_handshake()
        except (ssl.SSLError, ConnectionError) as e:
            sock.close()
            if not antiguo and saludo_tls.vale_el_antiguo(e):
                primero = _por_que(e, plazo)
                continue
            raise _Fallo(primero or _por_que(e, plazo), otro_esquema=True, tls=True) from None
        except OSError as e:
            sock.close()
            if primero:
                raise _Fallo(primero, otro_esquema=True, tls=True) from None
            raise _Fallo(_por_que(e, plazo)) from None
        return sock, saludo_tls.cifrado_de(sock) if antiguo else ''
    raise _Fallo(primero, otro_esquema=True, tls=True)      # no llega: el antiguo responde o falla


def _pide(ip, puerto, esquema, ruta, plazo, nombre='', acepta=ACEPTA, todo=False, maximo=None):
    """Una petición a la IP o, con `nombre`, por ese nombre (en el saludo TLS y en Host; la conexión, a la misma IP): la
    _Respuesta, con el cuerpo solo si puede tener un <title> (no en una redirección) o, con `todo`, cualquier cuerpo
    (hasta `maximo` bytes). _Fallo si no responde HTTP. Al acabar, bien o mal, se cierra la respuesta (y con ella su
    lector) y después la conexión: la que no se ha leído entera (una página larga, una redirección) no se queda
    abierta para cuando la recoja el recolector de basura, que puede cerrar antes su lector y entonces el cierre de la
    respuesta falla («Exception ignored while finalizing file <http.client.HTTPResponse>»)."""
    maximo = MAXIMO if maximo is None else maximo
    huella, der, debil = '', b'', ''
    if esquema == 'https':
        sock, debil = _saluda(ip, puerto, plazo, nombre)
        der = sock.getpeercert(binary_form=True) or b''
        huella = hashlib.sha256(der).hexdigest().upper() if der else ''
    else:
        try:
            sock = socket.create_connection((str(ip), puerto), timeout=plazo.ahora())
        except OSError as e:
            raise _Fallo(_por_que(e, plazo)) from None
    respuesta = None
    try:
        lector = _Lector(sock, plazo, maximo + CABECERAS)
        try:
            sock.settimeout(plazo.ahora())
            sock.sendall(_peticion(_host(nombre or ip, puerto, esquema), ruta, acepta))
            respuesta = http.client.HTTPResponse(_Socket(lector), method='GET')
            respuesta.begin()
        except (http.client.HTTPException, ConnectionError) as e:
            raise _Fallo(_por_que(e, plazo), otro_esquema=esquema == 'http', der=der) from None
        except OSError as e:
            raise _Fallo(_por_que(e, plazo), der=der) from None
        r = _Respuesta(codigo=respuesta.status, servidor=respuesta.getheader('Server') or '',
                       tipo=respuesta.getheader('Content-Type') or '', location=respuesta.getheader('Location') or '',
                       huella=huella, der=der, cifrado_debil=debil)
        if todo:
            r.cuerpo = _descomprime(_cuerpo(respuesta, maximo=maximo, hasta_el_titulo=False),
                                    respuesta.getheader('Content-Encoding'))[:maximo]
        elif not (r.codigo in REDIRIGE and r.location) and _tipo(r.tipo) in CON_TITULO:
            r.cuerpo = _descomprime(_cuerpo(respuesta, lector), respuesta.getheader('Content-Encoding'))
        return r
    finally:
        try:
            if respuesta is not None:
                respuesta.close()
        except (OSError, ValueError):
            pass
        finally:
            sock.close()


def _sigue(ip, puerto, esquema, plazo, puertos_web, nombre=''):
    """Pide «/» (a la IP o, con `nombre`, por ese nombre) y sigue las redirecciones a la misma IP (o al mismo nombre),
    solo a uno de sus puertos web abiertos (`puertos_web`): (Lectura, otro_esquema). La que va a otro puerto, a otra
    máquina o a otro nombre se apunta en redirige_a y no se sigue. otro_esquema: la primera respuesta dice que el puerto
    es del otro esquema (se prueba)."""
    lectura = Lectura()
    ruta, host, en_su_puerto = '/', nombre, esquema
    vistas = {(esquema, puerto, ruta, host)}
    del_certificado = ()            # los nombres del certificado de su propio puerto: el de la primera respuesta
    sujeto = emisor = debil = ''    # y su sujeto y su emisor; el cifrado débil, el de cualquiera de las respuestas
    for salto in range(REDIRECCIONES + 1):
        try:
            r = _pide(ip, puerto, esquema, ruta, plazo, host)
        except _Fallo as fallo:
            lectura.error = str(fallo)
            if salto == 0:
                lectura.fallo_tls = fallo.tls
                lectura.nombres_certificado = tuple(nombres.del_certificado(fallo.der)) if fallo.der else ()
            return lectura, salto == 0 and fallo.otro_esquema
        if salto == 0 and r.der:
            del_certificado = tuple(nombres.del_certificado(r.der))
            sujeto, emisor = huellas_web.del_certificado(r.der)
        debil = debil or r.cifrado_debil
        lectura = Lectura(esquema=esquema, codigo=r.codigo, url=_url(esquema, host or ip, puerto, ruta),
                          titulo=titulo_de(r.cuerpo, r.tipo) if r.cuerpo else '',
                          servidor=limpio(_de_cabecera(r.servidor), LARGO_SERVIDOR), tipo=_tipo(r.tipo),
                          huella=r.huella, nombres_certificado=del_certificado, en_su_puerto=en_su_puerto,
                          sujeto=sujeto, emisor=emisor, cifrado_debil=debil,
                          pistas=huellas_web.pistas_del_html(_texto(r.cuerpo, r.tipo)) if r.cuerpo else ())
        if not (r.codigo in REDIRIGE and r.location):
            return lectura, salto == 0 and esquema == 'http' and r.codigo == 400
        destino = _destino(ip, esquema, puerto, ruta, r.location, host)
        if destino is None:
            lectura.error = 'Redirige a una URL que no se entiende o que no es una web.'
            return lectura, False
        if isinstance(destino, str):
            lectura.redirige_a = limpio(destino, LARGO_URL)
            return lectura, False
        if destino[1] not in puertos_web:
            # un puerto de la IP que no se ha visto abierto como web: no se le manda nada (puede estar cerrado, o ser
            # el de una impresora, que imprime lo que le llega)
            lectura.redirige_a = _url(destino[0], destino[3] or ip, destino[1], destino[2])
            return lectura, False
        if destino in vistas:
            lectura.error = 'Redirige en bucle.'
            return lectura, False
        if salto == REDIRECCIONES:
            break
        vistas.add(destino)
        esquema, puerto, ruta, host = destino
    lectura.error = f'Más de {REDIRECCIONES} redirecciones: no se siguen más.'
    return lectura, False


def lee_una(ip, puerto, https_primero=False, puertos_web=(), nombre=''):
    """Lee la web de un puerto de una IP (ver el principio del módulo): a la IP o, con `nombre`, por ese nombre (uno de
    escaner/nombres.py; la conexión va a la misma IP). puertos_web: los puertos web que se han visto abiertos en esa
    IP, los únicos a los que se sigue una redirección a otro puerto (sin ellos, a ninguno). Una Lectura; nunca lanza:
    lo que falla va en su error."""
    try:
        ip = ipaddress.ip_address(str(ip))
        puerto = int(puerto)
        if nombre and nombres.valido(nombre) != nombre:
            raise ValueError('nombre no válido')
        puertos_web = frozenset(puertos_web) | {puerto}
        plazo = _Plazo(PLAZO, ESPERA)
        primero, otro = ('https', 'http') if https_primero else ('http', 'https')
        lectura, probar_otro = _sigue(ip, puerto, primero, plazo, puertos_web, nombre)
        if probar_otro:
            segunda, _ = _sigue(ip, puerto, otro, plazo, puertos_web, nombre)
            if segunda.codigo is not None:
                lectura = segunda
            else:
                # tampoco: si alguno de los dos no saludó por TLS, puede que sin nombre no salude (se prueba con ellos)
                lectura.fallo_tls = lectura.fallo_tls or segunda.fallo_tls
                lectura.nombres_certificado = lectura.nombres_certificado or segunda.nombres_certificado
        if not nombre and lectura.codigo is not None:
            try:
                lectura.gestion = lee_gestion(ip, puerto, lectura)
            except Exception:   # noqa: BLE001 — lo de la gestión remota es aparte: si falla, la web se apunta igual
                lectura.gestion = {}
    except Exception as e:      # noqa: BLE001 — una lectura que falla no para las demás: se apunta su error
        lectura = Lectura(error=f'No se ha podido leer ({type(e).__name__}).')
    lectura.error = limpio(lectura.error, LARGO_ERROR)
    return lectura


def datos_de_la_lectura(lectura, puerto=None, servicio='', nombres_dns=()):
    """Los huellas_web.Datos de una Lectura (lo que se sabe al leerla)."""
    return huellas_web.Datos(titulo=lectura.titulo, servidor=lectura.servidor, tipo=lectura.tipo, codigo=lectura.codigo,
                             redirige_a=lectura.redirige_a, pistas=tuple(lectura.pistas), sujeto=lectura.sujeto,
                             emisor=lectura.emisor, nombres_certificado=tuple(lectura.nombres_certificado),
                             nombres=tuple(nombres_dns), puerto=puerto, servicio=servicio, gestion=lectura.gestion)


def lee_gestion(ip, puerto, lectura):
    """Si la web leída a la IP es la gestión remota de un servidor que se conoce (huellas_web: idrac, ilo, bmc), lo que
    enseña de él a cualquiera (huellas_web.EXTRA: GET sin credenciales, sin seguir redirecciones), en el puerto y con
    el esquema con los que ha respondido (es la misma IP), PLAZO_GESTION segundos para todo y GESTION_MAXIMO bytes de
    cada respuesta: huellas_web.junta de lo que diga ({} si nada). Nunca a los puertos de NO_SE_TOCAN ni a lo que no
    es gestión remota (una impresora, un autómata). Nunca lanza."""
    try:
        partes = urlsplit(lectura.url)
        esquema, otro = partes.scheme, partes.port or DEFECTO.get(partes.scheme)
    except ValueError:
        return {}
    rutas = huellas_web.extra(huellas_web.clasifica(datos_de_la_lectura(lectura, puerto)))
    if not rutas or esquema not in DEFECTO or not otro or {puerto, otro} & NO_SE_TOCAN:
        return {}
    plazo = _Plazo(PLAZO_GESTION, ESPERA)
    leidas = []
    for ruta in rutas:
        try:
            r = _pide(ip, otro, esquema, ruta, plazo, acepta=ACEPTA_GESTION, todo=True,
                      maximo=huellas_web.GESTION_MAXIMO)
        except (_Fallo, TimeoutError, OSError, ValueError, http.client.HTTPException):
            continue
        if r.codigo != 200 or not r.cuerpo:
            continue
        if ruta == huellas_web.REDFISH:
            leidas.append(('redfish', huellas_web.de_redfish(r.cuerpo)))
        elif ruta == huellas_web.XMLDATA:
            leidas.append(('xmldata', huellas_web.de_xmldata(r.cuerpo)))
    return huellas_web.junta(leidas)


# ------------------------------------------------------------------------------------------------ en el escaneo
def como_web(servicio, puerto, servicio_visto='', http=False, tls=False):
    """None si el puerto no se lee como web; si se lee, True si se pide primero por HTTPS. Una web es la de un servicio
    web o un puerto de PUERTOS_WEB y, en cualquier puerto, la que habla HTTP (escaner/identificacion.py); la que habla
    otra cosa, aunque esté en un puerto web (SSH en el 8080, AJP en el 8009), no, ni los de NO_SON_WEB (WSD y WinRM,
    que hablan HTTP sin ser una página). Sin la base: lo usa también la sonda remota (sondas/lectura.py), para elegir lo
    mismo."""
    servicio = (servicio or '').strip().lower()
    no_es_web = servicio_visto and servicio_visto != 'tls' and not http
    if not (servicio in SERVICIOS_WEB or puerto in PUERTOS_WEB or http) or no_es_web or puerto in NO_SON_WEB:
        return None
    return servicio in certificados.SERVICIOS_TLS or puerto in HTTPS_PRIMERO or bool(tls)


def que_leer(ips, abiertos=None):
    """[Objetivo] de lo que se lee. ips = {ip (texto): DireccionIP}, las que acaba de escanear el escaneo de puertos;
    abiertos = {ip: {puertos}}, los que acaba de ver abiertos (sin él, los TCP de esas IPs que no están Cerrados)."""
    from red.models import EstadoPuerto, Protocolo, PuertoAbierto
    if not ips:
        return []
    por_id = {o.pk: (ip, o) for ip, o in ips.items()}
    salida = []
    for p in (PuertoAbierto.objects.filter(ip_id__in=por_id, protocolo=Protocolo.TCP)
              .exclude(estado=EstadoPuerto.CERRADO)):
        ip, o = por_id[p.ip_id]
        if abiertos is not None and p.puerto not in abiertos.get(ip, ()):
            continue
        https = como_web(p.servicio, p.puerto, p.servicio_visto, p.http, p.tls)
        if https is not None:
            p.ip = o
            salida.append(Objetivo(ip, p.puerto, p, https))
    # de cada IP, sus puertos web abiertos: a ellos (y a ningún otro) se sigue una redirección de una de sus webs
    por_ip = defaultdict(set)
    for t in salida:
        por_ip[t.ip].add(t.puerto)
    for t in salida:
        t.puertos_web = frozenset(por_ip[t.ip])
    return sorted(salida, key=lambda t: (ipaddress.ip_address(t.ip), t.puerto))


def toca(web, ahora):
    """¿Se lee ahora? Una que no estaba, sí; si no, si se leyó bien hace RELEER o más (también la de un nombre que ha
    respondido sin nada suyo: LEIDA_SIN_NADA_SUYO), o falló hace REINTENTAR."""
    if web is None or web.leida is None:
        return True
    fallo = web.error and web.error not in LEIDA_SIN_NADA_SUYO
    return ahora - web.leida >= (REINTENTAR if fallo else RELEER)


def lee(ips, ahora=None, abiertos=None, lector=None, autor=AUTOR):
    """Lee y apunta las webs de los puertos web de esas IPs (ver el principio del módulo): primero a la IP y después por
    sus nombres. Devuelve un Resultado. Las lecturas van a la vez (SIMULTANEAS) y fuera de cualquier transacción; cada
    web se apunta en la suya, firmada por autor. lector: el que lee cada una (lee_una); el de los informes de una sonda
    (sondas/aplica.py) da lo que ella ha leído, y None en lo que no ha leído: eso no se apunta, como si no tocara."""
    from certificados.models import Certificado
    from descubrimiento.models import WebEncontrada
    ahora = ahora or timezone.now()
    lector = lector or lee_una
    objetivos = que_leer(ips, abiertos)
    resultado = Resultado(puertos=len(objetivos))
    if not objetivos:
        return resultado
    ya = {(w.puerto_id, w.host): w for w in WebEncontrada.objects.filter(puerto__in=[t.abierto for t in objetivos])}
    de_ips = [w.pk for (_, host), w in ya.items() if not host]
    if de_ips:
        # las de la IP que ya estaban se han visto ahora, también las que no toca leer; las de un nombre, solo cuando se
        # leen y enseñan algo suyo (apunta)
        with transaction.atomic():
            WebEncontrada.objects.filter(pk__in=de_ips).update(ultima_vez=ahora)
    leer = [t for t in objetivos if toca(ya.get((t.abierto.pk, '')), ahora)]
    resultado.leidas = len(leer)

    def una(t):
        return t, lector(t.ip, t.puerto, https_primero=t.https, puertos_web=t.puertos_web)

    leidas = []
    if leer:
        with ThreadPoolExecutor(max_workers=min(SIMULTANEAS, len(leer))) as hilos:
            leidas = [(t, lectura) for t, lectura in hilos.map(una, leer) if lectura is not None]
        resultado.leidas = len(leidas)
    de_la_ip = {t.abierto.pk: lectura for t, lectura in leidas}

    # por sus nombres: los que ya tienen su fila, si toca, y los nuevos de las que se acaban de leer a la IP
    def por_nombre(trabajo):
        t, nombre, https = trabajo
        return lector(t.ip, t.puerto, https_primero=https, puertos_web=t.puertos_web, nombre=nombre)

    trabajos = que_leer_por_nombre(objetivos, de_la_ip, ya, ahora, resultado)
    resultado.por_nombre = len(trabajos)
    por_nombres = [(trabajo, lectura) for trabajo, lectura
                   in nombres.a_la_vez(trabajos, por_nombre, SIMULTANEAS, ip_de=lambda trabajo: trabajo[0].ip)
                   if lectura is not None]

    huellas = {lectura.huella for _, lectura in [*leidas, *por_nombres] if lectura.huella}
    por_huella = {}
    if huellas:
        for pk, huella in Certificado.objects.filter(huella__in=huellas).order_by('-pk').values_list('pk', 'huella'):
            por_huella[huella] = pk
    for t, lectura in leidas:
        if lectura.codigo is not None:
            resultado.responden += 1
        _apunta(t, lectura, ya.get((t.abierto.pk, '')), por_huella.get(lectura.huella), ahora, resultado,
                autor=autor)
    for (t, nombre, _), lectura in por_nombres:
        web = ya.get((t.abierto.pk, nombre))
        por_que = sin_nada_propio(lectura, la_de_la_ip(de_la_ip.get(t.abierto.pk), ya.get((t.abierto.pk, ''))), t,
                                  nombre)
        if web is None and por_que:
            resultado.sin_nada_propio += 1
            continue
        _apunta(t, lectura, web, por_huella.get(lectura.huella), ahora, resultado, nombre, sin_nada=por_que,
                autor=autor)
    if resultado.no_valen or resultado.sin_probar:
        log.info('Webs: %s nombres de los certificados no se piden porque no valen (%s) y %s nombres se quedan sin '
                 'probar (%s)', resultado.no_valen, ', '.join(resultado.ejemplos) or '-', resultado.sin_probar,
                 nombres.que_topes())
    # las de antes de la clasificación (las que no se han leído desde entonces), con lo guardado
    try:
        resultado.clasificadas = clasificacion.pendientes(ahora, autor)
    except DatabaseError as e:
        resultado.errores.append(('Clasificar con lo guardado', str(e).splitlines()[0] if str(e) else type(e).__name__))
    return resultado


def que_leer_por_nombre(objetivos, de_la_ip, ya, ahora, resultado):
    """
    [(Objetivo, nombre, https primero)] de lo que se lee por nombre en esta pasada (escaner/nombres.py):
    - los nombres que ya tienen su fila en el puerto, si toca leerla (toca), como cualquier otra;
    - y, de los puertos que se acaban de leer a la IP (de_la_ip: {id del PuertoAbierto: Lectura}), los nombres nuevos
      (los del inventario y los del certificado que ha enseñado), si ha respondido como web o su saludo TLS no ha salido
      (hay servidores que sin nombre no saludan). Uno que no responde ni eso no tiene web que pedir por nombre. Primero
      los de las aplicaciones desplegadas en ese puerto y los demás por turnos (nombres.para): se apunta cuándo se pide
      cada uno (nombres.apunta_probados).
    Por el esquema con el que ha respondido el puerto a la IP, si se sabe, para no repetir el cambio de esquema.
    Con los topes de nombres.para (por puerto) y nombres.topes (por IP y por pasada): lo que no cabe se cuenta en el
    resultado (y lo que no vale de los certificados).
    """
    from descubrimiento.models import PasoNombres
    # los nombres del inventario, solo si hay alguna recién leída a la IP (si no, solo se releen los que tienen fila)
    conocidos = nombres.Conocidos([t.abierto.ip for t in objetivos]) if de_la_ip else None
    probados = nombres.probados_en(de_la_ip, PasoNombres.WEBS)
    trabajos, candidatos = elige_por_nombre(objetivos, de_la_ip, ya, ahora, resultado, conocidos, probados)
    pedidos = defaultdict(list)
    for t, nombre, _ in trabajos:
        if (t.abierto.pk, nombre) not in ya:
            pedidos[t.abierto.pk].append(nombre)
    nombres.apunta_probados(PasoNombres.WEBS, pedidos, candidatos, probados, ahora)
    return trabajos


def elige_por_nombre(objetivos, de_la_ip, ya, ahora, resultado, conocidos, probados):
    """Lo de que_leer_por_nombre sin la base: ([(Objetivo, nombre, https primero)], {id del puerto: candidatos}).
    ya: {(id del puerto, host): la fila (leida, error y estado)}; conocidos: los nombres del inventario (de y
    del_puerto, como nombres.Conocidos, de t.abierto.ip); probados: nombres.probados_en. La sonda (sondas/lectura.py)
    elige así lo que lee, con lo que le manda el servidor central en vez de las filas."""
    from descubrimiento.models import EstadoWeb
    con_fila, descartadas = defaultdict(list), defaultdict(list)
    for (pk, host), web in ya.items():
        if host:
            con_fila[pk].append(host)
            if web.estado == EstadoWeb.DESCARTADA:
                descartadas[pk].append(host)
    trabajos, candidatos = [], {}
    for t in objetivos:
        pk = t.abierto.pk
        tienen = sorted(con_fila.get(pk, ()))
        lectura = de_la_ip.get(pk)
        if lectura is not None and (lectura.codigo is not None or lectura.fallo_tls):
            lista = nombres.para(conocidos.de(t.abierto.ip), lectura.nombres_certificado, tienen,
                                 descartadas=descartadas.get(pk, ()),
                                 preferidos=conocidos.del_puerto(t.abierto.ip, t.puerto), probados=probados.get(pk))
            resultado.no_valen += lista.no_valen
            resultado.sin_probar += lista.no_caben
            if lista.ejemplo and len(resultado.ejemplos) < 5:
                resultado.ejemplos.append(lista.ejemplo)
            candidatos[pk] = lista.candidatos
            nuevos = lista.nombres
        else:
            nuevos = tienen
        for nombre in nuevos:
            web = ya.get((pk, nombre))
            if web is not None and not toca(web, ahora):
                continue
            # por el esquema con el que ha respondido el puerto a la IP: así no se repite el cambio de esquema
            esquema = lectura.en_su_puerto if lectura is not None else ''
            trabajos.append((t, nombre, esquema == 'https' if esquema else t.https))
    trabajos, no_caben = nombres.topes(trabajos, ip_de=lambda trabajo: trabajo[0].ip,
                                       releer=lambda trabajo: (trabajo[0].abierto.pk, trabajo[1]) in ya)
    resultado.sin_probar += no_caben
    return trabajos, candidatos


def la_de_la_ip(leida, fila):
    """Con qué se compara la leída por un nombre en un puerto (sin_nada_propio): la de su IP leída en esta pasada
    (leida) si ha respondido o, si no (no tocaba leerla, o ahora no responde), lo último que se leyó bien de ella
    (fila: su WebEncontrada, como estaba antes de esta pasada), si alguna vez respondió. None si no hay con qué."""
    if (leida is None or leida.codigo is None) and fila is not None and fila.esquema:
        return Lectura(esquema=fila.esquema, codigo=fila.codigo, url=fila.url, titulo=fila.titulo,
                       servidor=fila.servidor, tipo=fila.tipo, redirige_a=fila.redirige_a, huella=fila.huella)
    return leida


def _lo_que_se_ve(lectura, ip, nombre):
    """Lo que enseña una lectura, sin el nombre con el que se ha pedido (en la URL, ni en adónde redirige si es a sí
    misma): para comparar la de un nombre con la de su IP."""
    def sin_host(url):
        try:
            partes = urlsplit(url)
            esquema = partes.scheme.lower()
            if partes.hostname not in (ip, nombre):
                return url
            return esquema, partes.port or DEFECTO.get(esquema), partes.path
        except ValueError:
            return url
    return (lectura.esquema, lectura.codigo, sin_host(lectura.url), lectura.titulo, lectura.servidor, lectura.tipo,
            sin_host(lectura.redirige_a) if lectura.redirige_a else '', lectura.huella)


def _puerto_de(url):
    try:
        partes = urlsplit(url)
        return partes.port or DEFECTO.get(partes.scheme.lower())
    except ValueError:
        return None


def sin_nada_propio(por_nombre, de_la_ip, objetivo, nombre):
    """Por qué la leída por un nombre no enseña nada suyo (el texto), o '' si enseña algo suyo. La de un nombre nuevo
    que no enseña nada suyo no se apunta (no hace falta otra fila); la de uno que ya tenía su fila se queda como estaba,
    con este texto en su error y sin verse ahora (apunta):
    - si no ha respondido como web: ese nombre no tiene web (la fila de la IP ya dice qué pasa en el puerto);
    - si ha acabado en otro puerto de su IP, siguiendo una redirección (de http a https): es la web de ese puerto, que
      se pide también por su nombre;
    - o si enseña lo mismo que la de su IP en ese puerto (de_la_ip: la_de_la_ip, la leída en esta pasada o lo último que
      se leyó bien de ella; el mismo esquema, código, ruta, título, servidor, tipo, adónde redirige y certificado): es
      la misma web, la que el servidor enseña con cualquier nombre. Así un servidor con una sola web no llena la lista
      con una fila por cada nombre que se le conoce, y la de un nombre que deja de tener su web deja de verse aunque la
      de la IP no se lea en la misma pasada."""
    if por_nombre.codigo is None:
        return por_nombre.error or 'No responde como web.'
    if _puerto_de(por_nombre.url) != objetivo.puerto:
        return EN_OTRO_PUERTO
    if de_la_ip is not None and (_lo_que_se_ve(por_nombre, objetivo.ip, nombre)
                                 == _lo_que_se_ve(de_la_ip, objetivo.ip, '')):
        return LO_MISMO_QUE_LA_IP
    return ''


def _apunta(objetivo, lectura, web, certificado_id, ahora, resultado, nombre='', sin_nada='', autor=AUTOR):
    """apunta, con lo que no se puede apuntar en los errores del resultado."""
    try:
        # el autor, solo si no es el de siempre (el de los informes de una sonda): así, apunta sigue admitiendo lo
        # mismo que antes (las pruebas la cambian por funciones con esos argumentos)
        apunta(objetivo, lectura, web, certificado_id, ahora, resultado, nombre, sin_nada,
               **({} if autor == AUTOR else {'autor': autor}))
    except DatabaseError as e:
        resultado.errores.append((objetivo.donde(nombre), str(e).splitlines()[0] if str(e) else type(e).__name__))


# lo que pone cada lectura que responde (si falla, se queda lo de la anterior), con lo de qué es
# (clasificacion.valores_de_la_lectura)
LEIDO = ('esquema', 'codigo', 'url', 'titulo', 'servidor', 'tipo', 'redirige_a', 'certificado_id', 'huella')


def apunta(objetivo, lectura, web, certificado_id, ahora, resultado, nombre='', sin_nada='', autor=AUTOR):
    """Apunta una lectura en la web de su puerto y su nombre ('': la de la IP; la crea si no estaba): solo lo leído,
    nunca su estado ni su revisión (una persona puede estar cambiándolos a la vez). sin_nada: la de un nombre que ya no
    enseña nada suyo (sin_nada_propio, el porqué): se queda lo de antes, con ese error, y no se ha visto ahora."""
    from descubrimiento import gestion
    from descubrimiento.models import WebEncontrada
    valores, clasificada = {}, {}
    if sin_nada and web is not None:
        with pghistory.context(usuario=autor, motivo=f'Leída en {objetivo.donde(nombre)}'), transaction.atomic():
            web.leida, web.error = ahora, limpio(sin_nada, LARGO_ERROR)
            web.save(update_fields=['leida', 'error'])
        return
    if lectura.codigo is not None:
        valores = {'esquema': lectura.esquema, 'codigo': lectura.codigo, 'url': lectura.url,
                   'titulo': lectura.titulo, 'servidor': lectura.servidor, 'tipo': lectura.tipo,
                   'redirige_a': lectura.redirige_a, 'certificado_id': certificado_id, 'huella': lectura.huella,
                   **clasificacion.valores_de_la_lectura(lectura, web, objetivo.abierto, nombre)}
        clasificada = {'clasificada': ahora}
    with pghistory.context(usuario=autor, motivo=f'Leída en {objetivo.donde(nombre)}'), transaction.atomic():
        if web is None:
            try:
                with transaction.atomic():
                    web = WebEncontrada.objects.create(puerto=objetivo.abierto, host=nombre, primera_vez=ahora,
                                                       ultima_vez=ahora, leida=ahora, error=lectura.error, **valores,
                                                       **clasificada)
            except IntegrityError:
                # otra pasada la ha apuntado a la vez
                web = WebEncontrada.objects.get(puerto=objetivo.abierto, host=nombre)
            else:
                if lectura.codigo is not None:
                    resultado.nuevas.append(web)
                    gestion.asocia(web, ahora, autor)
                    if not nombre:
                        avisa_cifrado(objetivo, lectura, ahora, autor)
                return
        cambian = [campo for campo, valor in valores.items() if getattr(web, campo) != valor]
        if valores and not web.esquema:
            resultado.nuevas.append(web)        # no había respondido nunca: ahora sale en la lista por revisar
        for campo, valor in {**valores, **clasificada}.items():
            setattr(web, campo, valor)
        web.leida, web.error, web.ultima_vez = ahora, lectura.error, ahora
        web.save(update_fields=['leida', 'error', 'ultima_vez', *clasificada, *cambian,
                                *(['modificado'] if cambian else [])])
        if valores:
            gestion.asocia(web, ahora, autor)
            if not nombre:
                avisa_cifrado(objetivo, lectura, ahora, autor)


def texto_del_aviso(objetivo, cifrado):
    """«Puerto 443/tcp en 192.0.2.10 (srv-web): cifrado débil (TLSv1 · ...)» (empieza como los de «puerto nuevo»: así
    se cierra al cerrarse el puerto)."""
    o = objetivo.abierto.ip
    equipo = f' ({o.maquina})' if o.maquina_id else ''
    return (f'Puerto {objetivo.puerto}/tcp en {o.direccion.ip}{equipo}: cifrado débil ({cifrado}). Solo saluda con TLS '
            'de antes (un protocolo, un cifrado, una clave o un certificado que ya no se aceptan): lo que viaja se '
            'puede leer o cambiar por el camino. Hay que actualizar su firmware o su configuración de TLS.')


def avisa_cifrado(objetivo, lectura, ahora, autor=AUTOR):
    """El aviso C de un puerto (solo de la tabla global, como los de «puerto nuevo»): se da si su web, leída a la IP en
    su propio puerto, solo saluda con TLS de antes, y se cierra cuando ya saluda bien. El nuevo, o None."""
    from .models import Aviso
    o = objetivo.abierto.ip
    if o.vrf_id is not None or lectura.esquema != 'https' or _puerto_de(lectura.url) != objetivo.puerto:
        return None
    abiertos = Aviso.objects.filter(tipo='C', ip=str(o.direccion.ip), revisado__isnull=True,
                                    texto__startswith=f'Puerto {objetivo.puerto}/tcp ')
    if not lectura.cifrado_debil:
        abiertos.update(revisado=ahora, revisado_por=f'{autor} (ya saluda con TLS de hoy)')
        return None
    if abiertos.exists():
        return None
    return Aviso.objects.create(tipo='C', ip=str(o.direccion.ip), creado=ahora,
                                texto=texto_del_aviso(objetivo, lectura.cifrado_debil))
