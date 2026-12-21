"""
Las webs de la red (la lista «Apps encontradas»: descubrimiento.WebEncontrada). Después del escaneo de puertos
(escaner/puertos.py: lee() va detrás de los certificados, fuera de su transacción) se pide la página de inicio de cada
puerto web que acaba de ver abierto. Solo esas IPs (las de los segmentos con «Escanear»; las de las máquinas excluidas
del descubrimiento, nunca) y esos puertos: nada de internet.

- Qué puertos: los TCP de un servicio web (SERVICIOS_WEB) o con un número de PUERTOS_WEB.
- Cómo: un GET de «/» con Host = la IP (y el puerto, si no es el de siempre), un User-Agent que dice que es el
  inventario y las cabeceras de cualquier GET (Accept, Accept-Encoding: identity y Connection: close). Nada más: ni
  cookies ni credenciales de ningún tipo. Directo, sin proxy; ESPERA segundos por operación, PLAZO para todo lo de un
  puerto y, de la página, MAXIMO bytes como mucho (el <title> va al principio). Por HTTPS en los puertos TLS (los de
  escaner/certificados y HTTPS_PRIMERO), sin comprobar el certificado y sin nombre (SNI): se pide a la IP, como un
  navegador con https://IP. Por HTTP en los demás. Si lo que responde dice que era el otro (un 400 como el de «plain
  HTTP request sent to HTTPS port», algo que no es HTTP, un saludo TLS que no sale, una conexión cortada), se prueba el
  otro una vez.
- Redirecciones: solo se siguen las que van a la misma IP y a uno de los puertos web que se acaban de ver abiertos en
  ella (otro esquema, otra ruta o uno de esos puertos), REDIRECCIONES como mucho. La que va a otra máquina, o a otro
  puerto de la IP (uno cerrado, o el 9100 de una impresora, que imprime lo que le llega), se apunta («Redirige a») y
  no se sigue: no se le manda nada.
- Un puerto leído bien hace menos de RELEER no se vuelve a leer (uno que falló, REINTENTAR): una web cambia poco, y así
  cada escaneo de puertos (cada 3 horas por defecto) no las pide todas otra vez.
- Lo que se apunta, una fila por puerto: el código HTTP, la URL de la última respuesta (sin lo que va detrás de «?»,
  «;» o «#»: puede llevar una sesión), el título (con las entidades traducidas, sin caracteres de control ni espacios de
  más, recortado), la cabecera Server, el tipo de contenido, adónde redirige (si no se sigue: su URL, con un nombre de
  máquina limpio y LARGO_URL como mucho), el último error y cuándo se vio y se leyó; en HTTPS, el certificado de
  Certificados con la huella del que presenta (los apunta el paso de los certificados, justo antes). Si una lectura
  falla, se queda lo de la última que salió bien, con el error.
Lo que llega de la red no es de fiar: se guarda limpio y recortado, y la web lo enseña como texto. El HTML no se
ejecuta ni se pinta nunca: solo se busca su <title>. Todo queda en el historial firmado «Escáner», con «Leída en
http://ip:puerto».
"""
import codecs
import hashlib
import html
import http.client
import io
import ipaddress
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

from . import certificados
from .puertos import SERVICIOS

AUTOR = 'Escáner'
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
# los que se piden primero por HTTPS: los TLS de escaner/certificados (también los de un servicio de SERVICIOS_TLS) y
# estos de PUERTOS_WEB, que suelen ser solo HTTPS
HTTPS_PRIMERO = certificados.PUERTOS_TLS | {444, 1311, 2083, 2087, 2096, 2381, 4848, 8834, 10000, 16993}
SIMULTANEAS = 20            # lecturas a la vez (como los certificados)
ESPERA = 5                  # segundos por operación: conectar, el saludo TLS, mandar la petición y cada lectura
PLAZO = 20                  # segundos para todo lo de un puerto, con el otro esquema y las redirecciones
MAXIMO = 256 * 1024         # bytes de la página, como mucho
CABECERAS = 64 * 1024       # y de la línea de estado y las cabeceras de cada respuesta
REDIRECCIONES = 3           # las que se siguen, como mucho
RELEER = timedelta(hours=20)        # una web leída bien no se vuelve a leer antes (una vez al día, más o menos)
REINTENTAR = timedelta(hours=2)     # ni una que falló (con la frecuencia de siempre, en el siguiente escaneo)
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


@dataclass
class Objetivo:
    """Un puerto web que se lee: su IP (texto), su número, el PuertoAbierto (con su DireccionIP), si se pide primero
    por HTTPS y los puertos web que se han visto abiertos en su IP (los únicos a los que se sigue una redirección)."""
    ip: str
    puerto: int
    abierto: object
    https: bool
    puertos_web: frozenset = frozenset()

    def donde(self):
        esquema = 'https' if self.https else 'http'
        return f'{esquema}://{_host(self.ip, self.puerto, esquema)}'


@dataclass
class Resultado:
    puertos: int = 0            # puertos web abiertos
    leidas: int = 0             # los que tocaba leer (los demás se leyeron hace poco: RELEER y REINTENTAR)
    responden: int = 0          # de esos, los que responden HTTP
    nuevas: list = field(default_factory=list)      # las WebEncontrada que responden por primera vez
    errores: list = field(default_factory=list)     # (dónde, por qué): lo que no se ha podido apuntar

    def texto(self):
        partes = [f'{self.puertos} puertos web', f'{self.leidas} leídos', f'{self.responden} responden',
                  f'{len(self.nuevas)} nuevas']
        if self.puertos > self.leidas:
            partes.append(f'{self.puertos - self.leidas} leídos hace poco (no se releen)')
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


def _destino(ip, esquema, puerto, ruta, location):
    """Adónde va una redirección: (esquema, puerto, ruta) si es a la misma IP; si es a otra máquina, el texto de su URL
    (para apuntarlo); None si no se entiende o no es http ni https."""
    location = _de_cabecera(location).strip()
    if not location or len(location) > LARGO_RUTA:
        return None
    try:
        partes = urlsplit(urljoin(f'{esquema}://{_host(ip, puerto, esquema)}{ruta}', location))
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
        ruta = _ruta(partes.path, partes.query)
        if len(ruta) > LARGO_RUTA or not _RUTA.fullmatch(ruta):
            return None
        return nuevo, otro_puerto or DEFECTO[nuevo], ruta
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
    """Una petición que no sale: el texto del error y si apunta a que el puerto es del otro esquema."""

    def __init__(self, texto, otro_esquema=False):
        super().__init__(texto)
        self.otro_esquema = otro_esquema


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

    def readable(self):
        return True

    def readinto(self, b):
        n = min(len(b), self.quedan)
        if n <= 0:
            return 0
        self._sock.settimeout(self._plazo.ahora())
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


def _contexto():
    """TLS sin comprobar el certificado ni su nombre: no se le manda nada que no pueda ver cualquiera y solo se lee lo
    que enseña (y la huella del certificado, para enlazarlo con el de Certificados)."""
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    contexto.check_hostname = False
    contexto.verify_mode = ssl.CERT_NONE
    contexto.set_alpn_protocols(['http/1.1'])
    return contexto


def _peticion(host, ruta):
    """Lo que se manda, entero: un GET sin cookies ni credenciales."""
    if not _RUTA.fullmatch(ruta):
        raise ValueError('ruta no válida')
    return (f'GET {ruta} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: {AGENTE}\r\n'
            'Accept: text/html,application/xhtml+xml,*/*;q=0.8\r\nAccept-Encoding: identity\r\n'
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


def _cuerpo(respuesta):
    """El principio del cuerpo: hasta MAXIMO bytes o el final del <title>, lo que llegue antes. Si se corta o se acaba
    el plazo, lo que haya llegado."""
    datos = bytearray()
    try:
        while len(datos) < MAXIMO:
            trozo = respuesta.read1(min(16384, MAXIMO - len(datos)))
            if not trozo:
                break
            desde = max(0, len(datos) - 8)
            datos += trozo
            if _CIERRE_BYTES.search(datos, desde):
                break
    except http.client.IncompleteRead as e:
        datos += e.partial[:MAXIMO - len(datos)]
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


def _pide(ip, puerto, esquema, ruta, plazo):
    """Una petición: la _Respuesta, con el cuerpo solo si puede tener un <title> (no en una redirección). _Fallo si no
    responde HTTP."""
    try:
        tcp = socket.create_connection((str(ip), puerto), timeout=plazo.ahora())
    except OSError as e:
        raise _Fallo(_por_que(e, plazo)) from None
    sock, huella = tcp, ''
    try:
        if esquema == 'https':
            try:
                sock = _contexto().wrap_socket(tcp, server_hostname=None, do_handshake_on_connect=False)
                sock.settimeout(plazo.ahora())
                sock.do_handshake()
            except (ssl.SSLError, ConnectionError) as e:
                raise _Fallo(_por_que(e, plazo), otro_esquema=True) from None
            except OSError as e:
                raise _Fallo(_por_que(e, plazo)) from None
            der = sock.getpeercert(binary_form=True)
            huella = hashlib.sha256(der).hexdigest().upper() if der else ''
        try:
            sock.settimeout(plazo.ahora())
            sock.sendall(_peticion(_host(ip, puerto, esquema), ruta))
            respuesta = http.client.HTTPResponse(_Socket(_Lector(sock, plazo, MAXIMO + CABECERAS)), method='GET')
            respuesta.begin()
        except (http.client.HTTPException, ConnectionError) as e:
            raise _Fallo(_por_que(e, plazo), otro_esquema=esquema == 'http') from None
        except OSError as e:
            raise _Fallo(_por_que(e, plazo)) from None
        r = _Respuesta(codigo=respuesta.status, servidor=respuesta.getheader('Server') or '',
                       tipo=respuesta.getheader('Content-Type') or '', location=respuesta.getheader('Location') or '',
                       huella=huella)
        if not (r.codigo in REDIRIGE and r.location) and _tipo(r.tipo) in CON_TITULO:
            r.cuerpo = _descomprime(_cuerpo(respuesta), respuesta.getheader('Content-Encoding'))
        return r
    finally:
        sock.close()


def _sigue(ip, puerto, esquema, plazo, puertos_web):
    """Pide «/» y sigue las redirecciones a la misma IP, solo a uno de sus puertos web abiertos (`puertos_web`):
    (Lectura, otro_esquema). La que va a otro puerto o a otra máquina se apunta en redirige_a y no se sigue.
    otro_esquema: la primera respuesta dice que el puerto es del otro esquema (se prueba)."""
    lectura = Lectura()
    ruta = '/'
    vistas = {(esquema, puerto, ruta)}
    for salto in range(REDIRECCIONES + 1):
        try:
            r = _pide(ip, puerto, esquema, ruta, plazo)
        except _Fallo as fallo:
            lectura.error = str(fallo)
            return lectura, salto == 0 and fallo.otro_esquema
        lectura = Lectura(esquema=esquema, codigo=r.codigo, url=_url(esquema, ip, puerto, ruta),
                          titulo=titulo_de(r.cuerpo, r.tipo) if r.cuerpo else '',
                          servidor=limpio(_de_cabecera(r.servidor), LARGO_SERVIDOR), tipo=_tipo(r.tipo),
                          huella=r.huella)
        if not (r.codigo in REDIRIGE and r.location):
            return lectura, salto == 0 and esquema == 'http' and r.codigo == 400
        destino = _destino(ip, esquema, puerto, ruta, r.location)
        if destino is None:
            lectura.error = 'Redirige a una URL que no se entiende o que no es una web.'
            return lectura, False
        if isinstance(destino, str):
            lectura.redirige_a = limpio(destino, LARGO_URL)
            return lectura, False
        if destino[1] not in puertos_web:
            # un puerto de la IP que no se ha visto abierto como web: no se le manda nada (puede estar cerrado, o ser
            # el de una impresora, que imprime lo que le llega)
            lectura.redirige_a = _url(destino[0], ip, destino[1], destino[2])
            return lectura, False
        if destino in vistas:
            lectura.error = 'Redirige en bucle.'
            return lectura, False
        if salto == REDIRECCIONES:
            break
        vistas.add(destino)
        esquema, puerto, ruta = destino
    lectura.error = f'Más de {REDIRECCIONES} redirecciones: no se siguen más.'
    return lectura, False


def lee_una(ip, puerto, https_primero=False, puertos_web=()):
    """Lee la web de un puerto de una IP (ver el principio del módulo). puertos_web: los puertos web que se han visto
    abiertos en esa IP, los únicos a los que se sigue una redirección a otro puerto (sin ellos, a ninguno). Una
    Lectura; nunca lanza: lo que falla va en su error."""
    try:
        ip = ipaddress.ip_address(str(ip))
        puerto = int(puerto)
        puertos_web = frozenset(puertos_web) | {puerto}
        plazo = _Plazo(PLAZO, ESPERA)
        primero, otro = ('https', 'http') if https_primero else ('http', 'https')
        lectura, probar_otro = _sigue(ip, puerto, primero, plazo, puertos_web)
        if probar_otro:
            segunda, _ = _sigue(ip, puerto, otro, plazo, puertos_web)
            if segunda.codigo is not None:
                lectura = segunda
    except Exception as e:      # noqa: BLE001 — una lectura que falla no para las demás: se apunta su error
        lectura = Lectura(error=f'No se ha podido leer ({type(e).__name__}).')
    lectura.error = limpio(lectura.error, LARGO_ERROR)
    return lectura


# ------------------------------------------------------------------------------------------------ en el escaneo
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
        servicio = (p.servicio or '').strip().lower()
        if servicio in SERVICIOS_WEB or p.puerto in PUERTOS_WEB:
            p.ip = o
            https = servicio in certificados.SERVICIOS_TLS or p.puerto in HTTPS_PRIMERO
            salida.append(Objetivo(ip, p.puerto, p, https))
    # de cada IP, sus puertos web abiertos: a ellos (y a ningún otro) se sigue una redirección de una de sus webs
    por_ip = defaultdict(set)
    for t in salida:
        por_ip[t.ip].add(t.puerto)
    for t in salida:
        t.puertos_web = frozenset(por_ip[t.ip])
    return sorted(salida, key=lambda t: (ipaddress.ip_address(t.ip), t.puerto))


def toca(web, ahora):
    """¿Se lee ahora? Una que no estaba, sí; si no, si se leyó bien hace RELEER o más, o falló hace REINTENTAR."""
    if web is None or web.leida is None:
        return True
    return ahora - web.leida >= (REINTENTAR if web.error else RELEER)


def lee(ips, ahora=None, abiertos=None, lector=None):
    """Lee y apunta las webs de los puertos web de esas IPs (ver el principio del módulo). Devuelve un Resultado. Las
    lecturas van a la vez (SIMULTANEAS) y fuera de cualquier transacción; cada web se apunta en la suya."""
    from certificados.models import Certificado
    from descubrimiento.models import WebEncontrada
    ahora = ahora or timezone.now()
    lector = lector or lee_una
    objetivos = que_leer(ips, abiertos)
    resultado = Resultado(puertos=len(objetivos))
    if not objetivos:
        return resultado
    ya = {w.puerto_id: w for w in WebEncontrada.objects.filter(puerto__in=[t.abierto for t in objetivos])}
    if ya:
        with transaction.atomic():          # las que ya estaban se han visto ahora, también las que no toca leer
            WebEncontrada.objects.filter(pk__in=[w.pk for w in ya.values()]).update(ultima_vez=ahora)
    leer = [t for t in objetivos if toca(ya.get(t.abierto.pk), ahora)]
    resultado.leidas = len(leer)
    if not leer:
        return resultado

    def una(t):
        return t, lector(t.ip, t.puerto, https_primero=t.https, puertos_web=t.puertos_web)

    with ThreadPoolExecutor(max_workers=min(SIMULTANEAS, len(leer))) as hilos:
        leidas = list(hilos.map(una, leer))

    huellas = {lectura.huella for _, lectura in leidas if lectura.huella}
    por_huella = {}
    if huellas:
        for pk, huella in Certificado.objects.filter(huella__in=huellas).order_by('-pk').values_list('pk', 'huella'):
            por_huella[huella] = pk
    for t, lectura in leidas:
        if lectura.codigo is not None:
            resultado.responden += 1
        try:
            apunta(t, lectura, ya.get(t.abierto.pk), por_huella.get(lectura.huella), ahora, resultado)
        except DatabaseError as e:
            resultado.errores.append((t.donde(), str(e).splitlines()[0] if str(e) else type(e).__name__))
    return resultado


# lo que pone cada lectura que responde (si falla, se queda lo de la anterior)
LEIDO = ('esquema', 'codigo', 'url', 'titulo', 'servidor', 'tipo', 'redirige_a', 'certificado_id')


def apunta(objetivo, lectura, web, certificado_id, ahora, resultado):
    """Apunta una lectura en la web de su puerto (la crea si no estaba): solo lo leído, nunca su estado ni su revisión
    (una persona puede estar cambiándolos a la vez)."""
    from descubrimiento.models import WebEncontrada
    valores = {}
    if lectura.codigo is not None:
        valores = {'esquema': lectura.esquema, 'codigo': lectura.codigo, 'url': lectura.url,
                   'titulo': lectura.titulo, 'servidor': lectura.servidor, 'tipo': lectura.tipo,
                   'redirige_a': lectura.redirige_a, 'certificado_id': certificado_id}
    with pghistory.context(usuario=AUTOR, motivo=f'Leída en {objetivo.donde()}'), transaction.atomic():
        if web is None:
            try:
                with transaction.atomic():
                    web = WebEncontrada.objects.create(puerto=objetivo.abierto, primera_vez=ahora, ultima_vez=ahora,
                                                       leida=ahora, error=lectura.error, **valores)
            except IntegrityError:
                web = WebEncontrada.objects.get(puerto=objetivo.abierto)      # otra pasada la ha apuntado a la vez
            else:
                if lectura.codigo is not None:
                    resultado.nuevas.append(web)
                return
        cambian = [campo for campo, valor in valores.items() if getattr(web, campo) != valor]
        if valores and not web.esquema:
            resultado.nuevas.append(web)        # no había respondido nunca: ahora sale en la lista por revisar
        for campo, valor in valores.items():
            setattr(web, campo, valor)
        web.leida, web.error, web.ultima_vez = ahora, lectura.error, ahora
        web.save(update_fields=['leida', 'error', 'ultima_vez', *cambian, *(['modificado'] if cambian else [])])
