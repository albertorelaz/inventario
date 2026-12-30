"""
Qué servicio hay detrás de un puerto TCP abierto, por cómo saluda (la identificación de servicios del escaneo de
puertos). Solo pregunta a la red: no toca la base de datos ni importa nada de Django, así que lo puede usar cualquier
otro programa (una sonda en otro segmento que manda al servidor lo que ve). Lo que se apunta en la base, y cuándo se
avisa, está en escaner/identificacion.py.

identifica(ip, puerto) da un Identificado: el servicio (ssh, https, ajp13, redis...), el producto, su versión, el
detalle (lo que dice su saludo, limpio), el riesgo (un código de RIESGOS, o vacío), si habla TLS (con la huella SHA-256
de su certificado) y si habla HTTP. Nunca lanza: lo que falla va en su error. identifica_varios() lee muchos a la vez
(SIMULTANEAS). Son datos simples: como_dict() lo deja listo para JSON y de_dict() lo vuelve a leer (y lo limpia otra
vez: puede venir de otra máquina).

Cómo pregunta, de uno en uno y cada uno en su conexión, hasta que uno se reconoce:
- Primero escucha SALUDO segundos sin mandar nada: muchos servicios hablan primero (SSH, FTP, SMTP, POP3, IMAP, VNC,
  MySQL o MariaDB, Telnet). De VNC se sigue su saludo hasta que dice qué seguridad ofrece (se le devuelve su versión del
  protocolo y se cierra sin elegir ninguna). Si el número del puerto apunta a uno que espera a que le hablen (PISTAS:
  Redis en el 6379, AJP en el 8009, HTTP en el 8080...), ese va antes.
- Después, las preguntas de «¿quién eres?» de cada protocolo (SONDAS): TLS (sin comprobar el certificado ni mandar
  nombre; primero el saludo moderno y, si no sale por lo que pide el equipo, con lo de antes, y entonces su detalle
  dice «cifrado débil»: escaner/saludo_tls.py; dentro, un GET de «/»), HTTP (un GET de «/», como escaner/webs.py),
  AJP13 (CPing, que contesta CPong), JDWP (su «JDWP-Handshake»), Java RMI (la cabecera JRMI), Redis (PING: +PONG es
  que no pide contraseña, y entonces HELLO para saber su versión), Memcached («version»), MongoDB (isMaster y buildInfo; y listDatabases, con nameOnly, solo
  para saber si pide usuario: lo que contesta no se lee), AMQP (su cabecera: el servidor dice su producto y su
  versión), MQTT (un CONNECT sin usuario ni contraseña: si lo acepta, DISCONNECT en el momento), RDP (la petición de
  conexión X.224: qué seguridad elige), Zookeeper («srvr») y PostgreSQL (la petición de TLS).
- Lo que habla HTTP (la API de Docker, Kubernetes y el kubelet, Elasticsearch y OpenSearch, Consul, Jenkins, Kibana,
  InfluxDB, CouchDB, los exportadores de Prometheus...) se reconoce por lo que contesta a «/»: sus cabeceras y su JSON.
  Solo a etcd (en sus puertos, si «/» no dice nada) se le pide además «/version».
- Nunca se mandan usuarios ni contraseñas (tampoco las de fábrica), ni órdenes que escriban o cambien algo, ni nada que
  aproveche un fallo. A los puertos de NO_SE_TOCAN (las impresoras, que imprimen lo que les llega, y los autómatas
  industriales) solo se les escucha: nunca se les manda nada.
- ESPERA segundos por operación (conectar, mandar, cada lectura), PLAZO para todo lo de un puerto y MAXIMO bytes de cada
  respuesta. Si el puerto deja de aceptar la conexión, se para ahí (ya no está abierto).
Lo que llega lo ha escrito cualquiera: se lee con topes, sin fiarse de los tamaños que dice, y se guarda limpio (sin
caracteres de control ni invisibles) y recortado. Una respuesta mal hecha no para nada: solo no se reconoce.
"""
import gzip
import hashlib
import ipaddress
import json
import re
import secrets
import socket
import ssl
import struct
import time
import unicodedata
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, fields

from . import saludo_tls

ESPERA = 3                  # segundos por operación: conectar, el saludo TLS, mandar y cada lectura
SALUDO = 2                  # lo que se espera a que hable primero el servidor (SSH, FTP, SMTP...)
MAS = 0.5                   # y, cuando ya ha llegado algo, a que llegue el resto
PLAZO = 25                  # segundos para todo lo de un puerto
MAXIMO = 16 * 1024          # bytes de cada respuesta, como mucho
CUERPO = 8 * 1024           # de ellos, del cuerpo de una respuesta HTTP (para su JSON)
SIMULTANEAS = 20            # puertos a la vez (como los certificados y las webs)
AGENTE = 'inventario (identificar servicios)'        # va en una cabecera HTTP: solo ASCII
LARGO_SERVICIO = 60
LARGO_PRODUCTO = 100
LARGO_VERSION = 60
LARGO_DETALLE = 300
LARGO_ERROR = 200

# lo que se arriesga en un puerto así abierto a la red: (título, qué pasa y qué hacer), en pocas palabras
RIESGOS = {
    'ajp': ('AJP abierto (Ghostcat)',
            'El conector AJP de un servidor Java (Tomcat, JBoss...) contesta a cualquiera. Si no pide secreto, o el '
            'Tomcat es de antes de 9.0.31, 8.5.51 o 7.0.100, se pueden leer ficheros de la aplicación («Ghostcat», '
            'CVE-2020-1938). Ciérralo a la red o exige el secreto (secretRequired).'),
    'jdwp': ('Depuración remota de Java abierta',
             'Un programa Java tiene la depuración remota (JDWP) abierta: quien llegue a este puerto puede ejecutar lo '
             'que quiera en él. Quítala (la opción -agentlib:jdwp) o ciérrala a la red.'),
    'rmi': ('Java RMI abierto',
            'Java RMI contesta a cualquiera: si el Java o sus librerías tienen fallos conocidos, por aquí se puede '
            'ejecutar código en el servidor. Ciérralo a la red, o déjalo solo para la red de administración.'),
    'redis': ('Redis sin contraseña',
              'Redis contesta sin pedir contraseña: cualquiera que llegue puede leer, cambiar o borrar sus datos, y a '
              'veces ejecutar órdenes en el servidor. Ponle contraseña (requirepass o sus ACL) o ciérralo a la red.'),
    'memcached': ('Memcached sin contraseña',
                  'Memcached contesta sin pedir nada: cualquiera que llegue puede leer y borrar lo que guarda. '
                  'Ciérralo a la red (que solo llegue quien lo usa).'),
    'mongodb': ('MongoDB sin contraseña',
                'MongoDB enseña sus bases sin pedir usuario: cualquiera que llegue puede leer y cambiar los datos. '
                'Activa la autenticación (security.authorization) o ciérralo a la red.'),
    'elasticsearch': ('Elasticsearch sin contraseña',
                      'Elasticsearch (u OpenSearch) contesta sin pedir usuario: cualquiera que llegue puede leer y '
                      'borrar sus índices. Activa su seguridad o ciérralo a la red.'),
    'docker': ('API de Docker sin protección',
               'La API de Docker contesta sin certificado de cliente: quien llegue puede arrancar contenedores y '
               'hacerse con el servidor. Ciérrala a la red o exige TLS con certificado de cliente.'),
    'kubelet': ('kubelet sin autenticación',
                'El kubelet de un nodo de Kubernetes contesta sin pedir credenciales: quien llegue puede ver sus pods '
                'y, en el puerto 10250, ejecutar órdenes en ellos. Desactiva el acceso anónimo '
                '(--anonymous-auth=false) y el puerto de solo lectura (10255).'),
    'kubernetes': ('API de Kubernetes con acceso anónimo',
                   'La API de Kubernetes contesta a quien no se ha identificado. Desactiva el acceso anónimo o revisa '
                   'qué puede ver el usuario anónimo.'),
    'etcd': ('etcd sin cifrar',
             'etcd contesta por HTTP, sin TLS ni certificado de cliente: si no tiene usuarios, cualquiera que llegue '
             'puede leer sus claves (en Kubernetes, los secretos del clúster). Exige TLS con certificado de cliente.'),
    'telnet': ('Telnet abierto',
               'Telnet manda el usuario y la contraseña sin cifrar: cualquiera en el camino los ve. Usa SSH y quita '
               'Telnet.'),
    'vnc': ('VNC sin contraseña',
            'El escritorio remoto (VNC) deja entrar sin contraseña: cualquiera que llegue ve y maneja el equipo. '
            'Ponle contraseña o ciérralo a la red.'),
    'mqtt': ('MQTT sin contraseña',
             'El servidor MQTT acepta clientes sin usuario ni contraseña: cualquiera puede leer y publicar mensajes '
             '(en equipos de control o domótica, mandarles órdenes). Exige usuario y contraseña.'),
    'rdp': ('Escritorio remoto sin NLA',
            'El escritorio remoto de Windows no exige NLA: enseña la pantalla de entrar a cualquiera antes de que se '
            'identifique, que es por donde entran algunos ataques conocidos. Activa «Requerir autenticación a nivel '
            'de red».'),
}

# los puertos a los que no se manda nada, solo se escucha: la impresión directa (lo que llega se imprime: 9100-9103) y
# LPD, y los de los autómatas y equipos industriales (S7, Modbus, IEC 104, Niagara Fox, OPC UA, DNP3, EtherNet/IP), que
# pueden bloquearse con lo que no esperan
NO_SE_TOCAN = frozenset({102, 502, 515, 1911, 2404, 4840, 9100, 9101, 9102, 9103, 20000, 44818})

# lo que se prueba primero en cada puerto, por su número (después, lo demás: ORDEN)
PISTAS = {
    **dict.fromkeys((80, 81, 3000, 4040, 5000, 5601, 5984, 7474, 8000, 8008, 8080, 8081, 8086, 8088, 8161, 8500,
                     8761, 8880, 8888, 8983, 9000, 9090, 9200, 9600, 15672, 50000), ('http',)),
    **dict.fromkeys((443, 636, 993, 995, 2376, 4443, 5671, 5986, 6443, 7443, 8006, 8443, 8883, 9443, 10250, 10443),
                    ('tls',)),
    **dict.fromkeys((2375, 2379, 2380, 4001, 10255), ('http', 'tls')),
    **dict.fromkeys((8009, 8109, 8209, 8309), ('ajp',)),
    **dict.fromkeys((5005, 8787, 9009), ('jdwp',)),
    **dict.fromkeys((1098, 1099, 9010), ('rmi',)),
    **dict.fromkeys((6379, 6380, 26379), ('redis',)),
    11211: ('memcached',),
    **dict.fromkeys((27017, 27018, 27019), ('mongodb',)),
    **dict.fromkeys((5432, 5433), ('postgresql',)),
    3389: ('rdp',),
    5672: ('amqp',),
    1883: ('mqtt',),
    2181: ('zookeeper',),
}
# los que hablan primero: con ellos se empieza por escuchar
HABLAN_PRIMERO = frozenset({21, 22, 23, 25, 110, 143, 587, 2222, 3306, 5900, 5901, 5902, 5903})
# los de siempre de Windows, DNS, LDAP, NFS, las bases de datos que no son de las de SONDAS...: de lo demás de ORDEN no
# puede haber nada ahí, así que solo se escucha y se prueban TLS y HTTP
BASICOS = frozenset({53, 88, 111, 135, 139, 179, 389, 445, 464, 548, 593, 873, 1433, 1521, 1723, 2049, 3260, 3268,
                     3269, 5060, 5061})
# el orden de lo que se prueba en un puerto que no se reconoce al escucharlo
ORDEN = ('tls', 'http', 'ajp', 'jdwp', 'rmi', 'redis', 'memcached', 'mongodb', 'amqp', 'mqtt', 'rdp', 'zookeeper',
         'postgresql')


# ---------------------------------------------------------------------------------------------------- el resultado
@dataclass
class Identificado:
    """Lo que se sabe de un puerto (identifica). servicio vacío: no se ha reconocido (detalle puede decir qué ha
    contestado); error: por qué no se ha podido preguntar (no conecta, se ha acabado el plazo)."""
    servicio: str = ''
    producto: str = ''
    version: str = ''
    detalle: str = ''
    riesgo: str = ''            # un código de RIESGOS ('': ninguno)
    tls: bool = False           # habla TLS (aunque no se haya podido acabar el saludo)
    http: bool = False          # habla HTTP (por TLS, si tls)
    huella: str = ''            # la SHA-256 del certificado TLS, si lo ha enseñado
    error: str = ''

    @property
    def reconocido(self):
        return bool(self.servicio)

    @property
    def conecto(self):
        """Se ha podido preguntar: el puerto acepta la conexión (aunque no se reconozca lo que hay)."""
        return not self.error or bool(self.servicio or self.detalle)

    def como_dict(self):
        return asdict(self)

    @classmethod
    def de_dict(cls, datos):
        """Uno a partir de lo de como_dict() (de JSON, quizá de otra máquina): lo que no es de su tipo se deja vacío y
        los textos, limpios y recortados; un riesgo que no es de RIESGOS, ninguno."""
        datos = datos if isinstance(datos, dict) else {}
        valores = {}
        for campo in fields(cls):
            valor = datos.get(campo.name)
            if campo.type in (bool, 'bool'):
                valores[campo.name] = valor is True
            else:
                valores[campo.name] = valor if isinstance(valor, str) else ''
        return cls(**valores).limpio()

    def limpio(self):
        """El mismo, con sus textos limpios y recortados (y el riesgo, uno de RIESGOS o ninguno)."""
        self.servicio = _palabra(self.servicio, LARGO_SERVICIO)
        self.producto = limpio(self.producto, LARGO_PRODUCTO)
        self.version = _version(self.version)
        self.detalle = limpio(self.detalle, LARGO_DETALLE)
        self.riesgo = self.riesgo if self.riesgo in RIESGOS else ''
        self.huella = self.huella.upper() if re.fullmatch(r'[0-9A-Fa-f]{64}', self.huella or '') else ''
        self.error = limpio(self.error, LARGO_ERROR)
        self.tls, self.http = bool(self.tls), bool(self.http)
        return self


def titulo_riesgo(codigo):
    return RIESGOS.get(codigo, ('', ''))[0]


def explicacion_riesgo(codigo):
    return RIESGOS.get(codigo, ('', ''))[1]


# ----------------------------------------------------------------------------------------------- los textos leídos
def limpio(texto, largo):
    """Un texto de la red, para guardarlo y enseñarlo: sin caracteres de control ni invisibles (los de cambiar el
    sentido de la escritura, los de anchura cero...), con los espacios juntos y recortado a `largo` (con «…»). Como
    escaner/webs.limpio, sin Django."""
    if isinstance(texto, (bytes, bytearray)):
        texto = bytes(texto).decode('utf-8', errors='replace')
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


def _palabra(texto, largo):
    """Un nombre corto (el del servicio): minúsculas, letras, cifras, «-», «_», «.» y «/»."""
    texto = limpio(texto, largo * 2).lower().replace(' ', '-')
    return re.sub(r'[^a-z0-9._/+-]', '', texto)[:largo]


def _version(texto):
    """Una versión: «9.2p1», «8.0.35-0ubuntu0.22.04.1», «v1.28.3»; solo ASCII visible sin espacios."""
    texto = limpio(texto, LARGO_VERSION * 2)
    texto = re.sub(r'[^0-9A-Za-z._+:~-]', '', texto.split(' ', 1)[0] if texto else '')
    return texto[:LARGO_VERSION]


def _texto(datos, largo=LARGO_DETALLE):
    """Bytes de la red como texto limpio (UTF-8; lo que no lo es, como latin-1)."""
    datos = bytes(datos or b'')
    try:
        texto = datos.decode('utf-8')
    except UnicodeDecodeError:
        texto = datos.decode('latin-1')
    return limpio(texto, largo)


def _es_texto(datos):
    """¿Son casi todo letras, cifras y signos (ASCII que se ve, espacios y saltos de línea)?"""
    return bool(datos) and sum(32 <= b < 127 or b in (9, 10, 13) for b in datos) >= len(datos) * 0.8


def _primera_linea(datos, largo=200):
    return _texto(bytes(datos or b'').split(b'\n', 1)[0], largo)


# ------------------------------------------------------------------------------------------------------- la red
class _NoConecta(Exception):
    """El puerto no acepta la conexión (ya no está abierto, o no se llega): no se sigue preguntando."""


class _Plazo:
    """El plazo de un puerto: cada operación espera como mucho `espera` o lo que quede (TimeoutError si nada)."""

    def __init__(self, segundos, espera):
        self.hasta = time.monotonic() + segundos
        self.espera = espera

    def ahora(self, espera=None):
        queda = self.hasta - time.monotonic()
        if queda <= 0:
            raise TimeoutError('se ha acabado el plazo')
        return min(self.espera if espera is None else espera, queda)


def _conecta(ip, puerto, plazo):
    try:
        sock = socket.create_connection((ip, puerto), timeout=plazo.ahora())
    except TimeoutError:
        if plazo.hasta <= time.monotonic():
            raise
        raise _NoConecta(f'No responde en {plazo.espera:g} s.') from None
    except ConnectionRefusedError:
        raise _NoConecta('Rechaza la conexión.') from None
    except OSError as e:
        raise _NoConecta(f'No se llega ({limpio(e.strerror or type(e).__name__, 80)}).') from None
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    return sock


def _lee(sock, plazo, espera=None, basta=None, hasta=MAXIMO):
    """Lo que manda el servidor: hasta `hasta` bytes, hasta que cierre, hasta que basta(datos) diga que ya está o
    hasta que pase el tiempo sin que llegue nada (`espera` la primera vez; MAS cuando ya ha llegado algo). (bytes, el
    error de TLS que ha cortado la lectura, si lo hay)."""
    datos = bytearray()
    while len(datos) < hasta:
        try:
            sock.settimeout(plazo.ahora(espera if not datos else min(MAS, espera or MAS)))
            trozo = sock.recv(min(4096, hasta - len(datos)))
        except ssl.SSLError as e:
            return bytes(datos), e
        except (TimeoutError, OSError):
            break
        if not trozo:
            break
        datos += trozo
        if basta is not None and basta(bytes(datos)):
            break
    return bytes(datos), None


def _manda(sock, plazo, mensaje):
    sock.settimeout(plazo.ahora())
    sock.sendall(mensaje)


def _cierra(sock):
    try:
        sock.close()
    except OSError:
        pass


def _con_su_largo(desde, hasta, mas=0):
    """Para `basta`: la respuesta está entera cuando llega lo que dice su largo (los bytes [desde:hasta], de mayor a
    menor) más `mas`. Uno que miente (dice más de lo que manda) no la acaba: la corta MAXIMO o el plazo."""
    return lambda d: len(d) >= hasta and len(d) >= mas + int.from_bytes(d[desde:hasta], 'big')


def _pregunta(ip, puerto, plazo, mensaje, basta=None, espera=None):
    """Conecta, manda `mensaje` y lee la respuesta (bytes; b'' si no contesta o corta)."""
    sock = _conecta(ip, puerto, plazo)
    try:
        try:
            _manda(sock, plazo, mensaje)
        except OSError:
            return b''
        return _lee(sock, plazo, espera, basta)[0]
    finally:
        _cierra(sock)


# ---------------------------------------------------------------------------------- lo que dicen al saludar
_SSH = re.compile(rb'SSH-([0-9.]{1,10})-([!-~]{1,200})(?: ([ -~]{0,200}))?')
_RFB = re.compile(rb'RFB ([0-9]{3})\.([0-9]{3})\n')
_PRODUCTOS_SSH = (('OpenSSH', 'OpenSSH'), ('dropbear', 'Dropbear'), ('libssh', 'libssh'), ('Cisco', 'Cisco SSH'),
                  ('RomSShell', 'RomSShell'), ('WeOnlyDo', 'WeOnlyDo'), ('Bitvise', 'Bitvise SSH Server'))
# los productos que se reconocen en el saludo de FTP y SMTP: (lo que dice, el producto, la expresión de su versión)
_FTP = (('vsftpd', 'vsftpd', rb'vsFTPd ([0-9][0-9.]*)'), ('proftpd', 'ProFTPD', rb'ProFTPD ([0-9][0-9.a-z]*)'),
        ('pure-ftpd', 'Pure-FTPd', None), ('filezilla', 'FileZilla Server', rb'FileZilla Server ([0-9][0-9.]*)'),
        ('microsoft ftp', 'Microsoft FTP Service', None), ('serv-u', 'Serv-U', rb'Serv-U FTP Server v ?([0-9][0-9.]*)'))
_SMTP = (('postfix', 'Postfix', None), ('exim', 'Exim', rb'Exim ([0-9][0-9.]*)'),
         ('sendmail', 'Sendmail', rb'Sendmail ([0-9][0-9./]*)'), ('microsoft esmtp', 'Microsoft Exchange', None),
         ('exchange', 'Microsoft Exchange', None), ('opensmtpd', 'OpenSMTPD', None))
_POP_IMAP = (('dovecot', 'Dovecot'), ('cyrus', 'Cyrus'), ('courier', 'Courier'), ('exchange', 'Microsoft Exchange'),
             ('zimbra', 'Zimbra'))


def _de_lista(texto, lista):
    """(producto, versión) del primero de `lista` [(lo que dice, producto, expresión)] que sale en el saludo."""
    bajo = texto.lower()
    for clave, producto, expresion in lista:
        if clave.encode() in bajo:
            m = re.search(expresion, texto, re.I) if expresion else None
            return producto, m.group(1).decode('ascii', 'replace') if m else ''
    return '', ''


def _ssh(datos):
    m = _SSH.match(datos)
    if not m:
        return None
    programa = m.group(2).decode('ascii', 'replace')
    producto, version = '', ''
    for clave, nombre in _PRODUCTOS_SSH:
        if programa.lower().startswith(clave.lower()):
            producto = nombre
            version = programa[len(clave):].lstrip('_-')
            break
    else:
        partes = re.split(r'[_-]', programa, maxsplit=1)
        producto, version = partes[0], partes[1] if len(partes) > 1 else ''
    protocolo = m.group(1).decode('ascii', 'replace')
    detalle = _primera_linea(datos)
    if protocolo.startswith('1.') and protocolo != '1.99':
        detalle = f'{detalle} (protocolo SSH antiguo)'
    return Identificado(servicio='ssh', producto=producto, version=version, detalle=detalle)


def _telnet(datos, puerto):
    """Telnet: empieza negociando (IAC y WILL, WONT, DO o DONT) o, en el 23, pide entrar."""
    if len(datos) >= 3 and datos[0] == 0xFF and datos[1] in (0xFB, 0xFC, 0xFD, 0xFE):
        texto = bytes(b for b in datos if b < 0x80 and b != 0xFF)
        return Identificado(servicio='telnet', detalle=_texto(texto, 120) or 'Negocia como Telnet.', riesgo='telnet')
    if puerto == 23 and re.search(rb'(login|username|user name|password)\s*:', datos[:2048], re.I):
        return Identificado(servicio='telnet', detalle=_primera_linea(datos), riesgo='telnet')
    return None


def _banner_texto(datos, puerto):
    """FTP, SMTP, POP3 e IMAP: lo que dicen al conectar."""
    linea = bytes(datos).split(b'\n', 1)[0]
    detalle = _primera_linea(datos)
    if re.match(rb'220[ -]', linea):
        bajo = datos[:2048].lower()
        es_ftp = b'ftp' in bajo or puerto in (21, 990, 2121)
        es_smtp = (any(p in bajo for p in (b'smtp', b'esmtp', b'mail', b'postfix', b'exim', b'sendmail'))
                   or puerto in (25, 465, 587, 2525))
        if es_ftp and not (es_smtp and puerto in (25, 465, 587, 2525)):
            producto, version = _de_lista(datos[:2048], _FTP)
            return Identificado(servicio='ftp', producto=producto, version=version, detalle=detalle)
        if es_smtp:
            producto, version = _de_lista(datos[:2048], _SMTP)
            return Identificado(servicio='smtp', producto=producto, version=version, detalle=detalle)
        return Identificado(detalle=detalle)
    if linea.startswith(b'+OK'):
        producto = next((p for clave, p in _POP_IMAP if clave.encode() in datos[:2048].lower()), '')
        return Identificado(servicio='pop3', producto=producto, detalle=detalle)
    if re.match(rb'\* (OK|PREAUTH)\b', linea) and (b'imap' in linea.lower() or puerto in (143, 993)
                                                    or b'ready' in linea.lower()):
        producto = next((p for clave, p in _POP_IMAP if clave.encode() in datos[:2048].lower()), '')
        return Identificado(servicio='imap', producto=producto, detalle=detalle)
    return None


def _mysql(datos):
    """El saludo de MySQL o MariaDB: un paquete (3 bytes de largo, 1 de secuencia) con el protocolo 10 y la versión del
    servidor; o el error que da a una IP que no deja entrar («Host ... is not allowed»)."""
    if len(datos) < 5:
        return None
    largo, secuencia = int.from_bytes(datos[:3], 'little'), datos[3]
    if secuencia != 0 or not (5 <= largo <= 1024) or len(datos) < 4 + min(largo, 32):
        return None
    paquete = datos[4:4 + largo]
    if paquete[0] == 10:
        fin = paquete.find(b'\x00', 1, 64)
        if fin < 2:
            return None
        version = paquete[1:fin]
        if not re.fullmatch(rb'[0-9]{1,3}\.[0-9]{1,3}[!-~]*', version):
            return None
        texto = version.decode('ascii')
        producto = 'MariaDB' if 'mariadb' in texto.lower() else 'MySQL'
        if texto.startswith('5.5.5-') and producto == 'MariaDB':
            texto = texto[len('5.5.5-'):]       # MariaDB dice 5.5.5- delante, por los clientes de antes
        return Identificado(servicio='mysql', producto=producto, version=texto.split('-', 1)[0],
                            detalle=f'Saludo de {producto}: {limpio(texto, 100)}.')
    if paquete[0] == 0xFF and len(paquete) > 3:
        texto = _texto(paquete[3:], 200)
        if re.search(r'mysql|mariadb|is not allowed to connect', texto, re.I):
            producto = 'MariaDB' if 'mariadb' in texto.lower() else 'MySQL'
            return Identificado(servicio='mysql', producto=producto, detalle=f'No deja entrar desde aquí: {texto}')
    return None


def _vnc(sock, datos, plazo):
    """VNC (RFB): su versión y qué seguridad ofrece. Se le devuelve su misma versión (3.3, 3.7 o 3.8) y se lee la lista
    de tipos de seguridad; con «None» (1), entra cualquiera sin contraseña. Se cierra sin elegir ninguno."""
    m = _RFB.match(datos)
    mayor, menor = int(m.group(1)), int(m.group(2))
    version = f'{mayor}.{menor}'
    res = Identificado(servicio='vnc', producto='VNC (RFB)', version=version, detalle=f'Protocolo RFB {version}.')
    if mayor != 3:
        return res
    menor = 8 if menor >= 8 else 7 if menor == 7 else 3
    try:
        _manda(sock, plazo, b'RFB 003.%03d\n' % menor)
        respuesta, _ = _lee(sock, plazo, basta=lambda d: len(d) >= (4 if menor == 3 else 1 + (d[0] if d else 0)),
                            hasta=300)
    except (OSError, TimeoutError):
        return res
    tipos = []
    if menor == 3 and len(respuesta) >= 4:
        tipos = [int.from_bytes(respuesta[:4], 'big')]
    elif menor != 3 and respuesta:
        tipos = list(respuesta[1:1 + respuesta[0]])
    nombres = {1: 'sin contraseña', 2: 'contraseña de VNC', 5: 'RA2', 16: 'Tight', 18: 'TLS', 19: 'VeNCrypt',
               30: 'de Apple', 113: 'de Microsoft'}
    if tipos and tipos != [0]:
        res.detalle = f'Protocolo RFB {version}; seguridad: {", ".join(nombres.get(t, str(t)) for t in tipos[:8])}.'
        if 1 in tipos:
            res.riesgo = 'vnc'
    return res


def _reconoce(datos, puerto):
    """Lo que se reconoce de lo que ha mandado el servidor (sin más preguntas), venga de escuchar o de lo que contesta a
    otra cosa: SSH, Telnet, MySQL, FTP, SMTP, POP3, IMAP, HTTP, TLS, AJP, JDWP, AMQP, Redis. None si nada."""
    if not datos:
        return None
    for prueba in (_ssh, _mysql):
        r = prueba(datos)
        if r is not None:
            return r
    for prueba in (_telnet, _banner_texto):
        r = prueba(datos, puerto)
        if r is not None and r.servicio:
            return r
    if datos.startswith(b'HTTP/'):
        r = _respuesta_http(datos)
        if r is not None:
            return _reconoce_http(*r, tls=False, puerto=puerto)
    if len(datos) >= 5 and datos[0] in (0x15, 0x16) and datos[1] == 3 and datos[2] <= 4:
        return Identificado(servicio='tls', tls=True, detalle='Contesta con un registro TLS.')
    if datos.startswith(_CPONG):
        return _ajp()
    if datos.startswith(_JDWP):
        return _jdwp()
    if datos.startswith(b'AMQP') and len(datos) >= 8:
        return Identificado(servicio='amqp', detalle=f'AMQP {datos[5]}.{datos[6]}.{datos[7]}')
    m = re.match(rb'@RSYNCD: ([0-9]{1,3}(?:\.[0-9]{1,3})?)', datos)
    if m:
        return Identificado(servicio='rsync', producto='rsync', detalle=f'rsync, protocolo {m.group(1).decode()}.')
    if re.match(rb'-(DENIED|NOAUTH) ', datos):
        return _redis(datos)
    return None


def _sonda_saludo(ip, puerto, plazo, espera=None):
    """Escucha sin mandar nada; si es VNC, sigue su saludo hasta saber qué seguridad ofrece."""
    sock = _conecta(ip, puerto, plazo)
    try:
        datos, _ = _lee(sock, plazo, espera=espera or SALUDO)
        if _RFB.match(datos):
            return _vnc(sock, datos, plazo)
        r = _reconoce(datos, puerto)
        if r is not None:
            return r
        if not datos:
            return None
        if not _es_texto(datos[:512]):
            return Identificado(detalle=f'Al conectar manda {len(datos)} bytes que no son texto.')
        return Identificado(detalle=f'Dice al conectar: {_primera_linea(datos, 150)}')
    finally:
        _cierra(sock)


# ------------------------------------------------------------------------------------------------------------ HTTP
def _peticion(host, ruta='/'):
    """Lo que se manda por HTTP, entero: un GET sin cookies ni credenciales."""
    return (f'GET {ruta} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: {AGENTE}\r\nAccept: */*\r\n'
            'Accept-Encoding: identity\r\nConnection: close\r\n\r\n').encode('ascii')


def _host(ip, puerto):
    return f'[{ip}]:{puerto}' if ':' in ip else f'{ip}:{puerto}'


def _completa(datos):
    """¿Ha llegado ya la respuesta HTTP entera (o lo bastante de su cuerpo)?"""
    fin = datos.find(b'\r\n\r\n')
    if fin < 0:
        return False
    cabeceras = datos[:fin].lower()
    cuerpo = len(datos) - fin - 4
    m = re.search(rb'\r\ncontent-length:\s*([0-9]{1,10})', cabeceras)
    if m:
        return cuerpo >= min(int(m.group(1)), CUERPO)
    if b'\r\ntransfer-encoding:' in cabeceras and b'chunked' in cabeceras:
        return datos.endswith(b'0\r\n\r\n') or cuerpo >= CUERPO
    return cuerpo >= CUERPO


def _sin_trozos(cuerpo):
    """El cuerpo de una respuesta «chunked», sin sus marcas (lo que se entienda, hasta CUERPO bytes)."""
    salida, i = bytearray(), 0
    while i < len(cuerpo) and len(salida) < CUERPO:
        fin = cuerpo.find(b'\r\n', i, i + 20)
        if fin < 0:
            break
        try:
            largo = int(cuerpo[i:fin].split(b';', 1)[0].strip() or b'x', 16)
        except ValueError:
            break
        if largo <= 0:
            break
        salida += cuerpo[fin + 2:fin + 2 + largo]
        i = fin + 2 + largo + 2
    return bytes(salida[:CUERPO])


def _respuesta_http(datos):
    """(código, {cabecera en minúsculas: valor}, cuerpo) de una respuesta HTTP, o None si no lo es."""
    m = re.match(rb'HTTP/[0-9](?:\.[0-9])? ([1-5][0-9]{2})(?: [^\r\n]{0,200})?\r?\n', datos)
    if not m:
        return None
    codigo = int(m.group(1))
    fin = datos.find(b'\r\n\r\n')
    bloque, cuerpo = (datos[m.end():fin], datos[fin + 4:]) if fin >= 0 else (datos[m.end():], b'')
    cabeceras = {}
    for linea in bloque.split(b'\r\n')[:100]:
        nombre, dos_puntos, valor = linea.partition(b':')
        if not dos_puntos or not re.fullmatch(rb'[!#$%&\'*+.^_`|~0-9A-Za-z-]{1,60}', nombre):
            continue
        clave = nombre.decode('ascii').lower()
        if clave not in cabeceras:
            cabeceras[clave] = valor.strip().decode('latin-1')[:500]
    if 'chunked' in cabeceras.get('transfer-encoding', '').lower():
        cuerpo = _sin_trozos(cuerpo)
    cuerpo = cuerpo[:CUERPO]
    codificacion = cabeceras.get('content-encoding', '').strip().lower()
    if codificacion in ('gzip', 'x-gzip', 'deflate'):
        try:
            wbits = 16 + zlib.MAX_WBITS if 'gzip' in codificacion else zlib.MAX_WBITS
            cuerpo = zlib.decompressobj(wbits).decompress(cuerpo, CUERPO)
        except (zlib.error, gzip.BadGzipFile):
            cuerpo = b''
    return codigo, cabeceras, cuerpo


# los niveles de un JSON, como mucho (más, y no se lee): se cuentan antes de leerlo (anida_de_mas)
ANIDADO = 32
_CADENA_JSON = re.compile(rb'"[^"\\]*(?:\\.[^"\\]*)*"', re.S)
_LLAVE_JSON = re.compile(rb'[\[\]{}]')


def anida_de_mas(datos, maximo=ANIDADO):
    """¿Anida ese JSON (bytes) más de maximo niveles? Se cuenta antes de leerlo, sin recursión y sin contar lo que va
    dentro de los textos: lo que hace json.loads con uno muy anidado (un RecursionError, o leerlo entero) depende de
    la pila de cada máquina, así que no vale esperar a su error."""
    nivel = 0
    for llave in _LLAVE_JSON.finditer(_CADENA_JSON.sub(b'""', datos)):
        if llave.group() in (b'[', b'{'):
            nivel += 1
            if nivel > maximo:
                return True
        else:
            nivel -= 1
    return False


def _json(cuerpo):
    """El JSON de un cuerpo (un dict o una lista), o None."""
    texto = cuerpo.strip()
    if not texto[:1] in (b'{', b'[') or anida_de_mas(texto):
        return None
    try:
        valor = json.loads(texto.decode('utf-8', errors='replace'))
    except (ValueError, RecursionError):
        return None
    return valor if isinstance(valor, (dict, list)) else None


def _de(valor, *camino):
    """Lo que hay en ese camino de un JSON ('' si no está o no es texto ni número)."""
    for clave in camino:
        valor = valor.get(clave) if isinstance(valor, dict) else None
    return str(valor) if isinstance(valor, (str, int, float)) and not isinstance(valor, bool) else ''


# el producto de la cabecera Server: «nginx/1.24.0», «Apache/2.4.57 (Debian)», «Jetty(9.4.51)», «Microsoft-IIS/10.0»
_SERVIDOR = re.compile(r'([A-Za-z][A-Za-z0-9._ -]{0,40}?)(?:/| v|\()v?([0-9][0-9A-Za-z._+-]{0,40})')
_NOMBRES_SERVIDOR = {'apache': 'Apache httpd', 'apache-coyote': 'Apache Tomcat', 'microsoft-iis': 'Microsoft IIS',
                     'microsoft-httpapi': 'Microsoft HTTPAPI', 'nginx': 'nginx', 'openresty': 'OpenResty',
                     'lighttpd': 'lighttpd', 'jetty': 'Jetty', 'caddy': 'Caddy', 'envoy': 'Envoy',
                     'werkzeug': 'Werkzeug', 'gunicorn': 'gunicorn', 'kestrel': 'Kestrel', 'tengine': 'Tengine'}


def _del_servidor(servidor):
    """(producto, versión) de la cabecera Server."""
    servidor = limpio(servidor, 200)
    if not servidor:
        return '', ''
    m = _SERVIDOR.match(servidor)
    if m:
        nombre = m.group(1).strip()
        return _NOMBRES_SERVIDOR.get(nombre.lower(), nombre), m.group(2)
    nombre = servidor.split(' ', 1)[0]
    return _NOMBRES_SERVIDOR.get(nombre.lower(), nombre), ''


# los del kubelet (el de leer y escribir y el de solo leer) y los de etcd (a etcd se le pide además «/version»)
PUERTOS_KUBELET = frozenset({10250, 10255})
PUERTOS_ETCD = frozenset({2379, 2380, 4001})
# lo que contesta un servidor HTTPS a quien le habla en HTTP (nginx, Apache, Go)
_PIDE_HTTPS = ('plain http request was sent to https port', 'speaking plain http to an ssl-enabled server',
               'client sent an http request to an https server', 'requires tls')


def _titulo(cuerpo):
    m = re.search(rb'<title[^>]{0,100}>([^<]{1,300})</title', cuerpo[:CUERPO], re.I)
    return _texto(m.group(1), 120) if m else ''


def _reconoce_http(codigo, cabeceras, cuerpo, tls, puerto):
    """Qué hay detrás de una respuesta HTTP a «/», por sus cabeceras y su cuerpo (sin pedir nada más)."""
    servidor = cabeceras.get('server', '')
    producto, version = _del_servidor(servidor)
    res = Identificado(servicio='https' if tls else 'http', producto=producto, version=version, tls=tls, http=True)
    partes = [f'HTTP {codigo}']
    if servidor:
        partes.append(f'Server: {limpio(servidor, 100)}')
    titulo = _titulo(cuerpo)
    if titulo:
        partes.append(f'título «{titulo}»')
    res.detalle = ', '.join(partes)
    datos = _json(cuerpo)
    texto = cuerpo[:CUERPO].decode('utf-8', errors='replace').lower()
    if codigo == 400 and not tls and any(t in texto for t in _PIDE_HTTPS):
        return Identificado(servicio='tls', tls=True, http=True, producto=producto, version=version,
                            detalle='Contesta en HTTP que hay que entrar por HTTPS.')
    sin_clave = 200 <= codigo < 300

    def es(servicio, producto_, version_='', riesgo=''):
        res.servicio, res.producto, res.version = servicio, producto_, version_ or ''
        res.riesgo = riesgo
        return res

    # la API de Docker: Api-Version y «Docker/24.0.5 (linux)» (contesta a quien llegue: no tiene usuarios)
    if 'api-version' in cabeceras and ('docker' in servidor.lower() or 'docker-experimental' in cabeceras
                                       or 'ostype' in cabeceras):
        _, v = _del_servidor(servidor)
        return es('docker', 'API de Docker', v, 'docker')
    if 'docker-distribution-api-version' in cabeceras:
        return es('docker-registry', 'Registro de Docker', cabeceras['docker-distribution-api-version'])
    # Kubernetes: su JSON («kind»: «Status», o la lista de «paths»); el kubelet, en sus puertos
    if isinstance(datos, dict):
        if datos.get('kind') == 'Status' and 'apiVersion' in datos:
            mensaje = _de(datos, 'message').lower()
            if puerto in PUERTOS_KUBELET or 'resource=nodes' in mensaje:
                return es('kubelet', 'kubelet de Kubernetes')
            return es('kubernetes-api', 'API de Kubernetes')
        if isinstance(datos.get('paths'), list) and any(p == '/api' for p in datos['paths'] if isinstance(p, str)):
            return es('kubernetes-api', 'API de Kubernetes', riesgo='kubernetes' if sin_clave else '')
        # Elasticsearch y OpenSearch: su «tagline» o su «cluster_name» con la versión
        if datos.get('tagline') or ('cluster_name' in datos and isinstance(datos.get('version'), dict)):
            opensearch = ('opensearch' in _de(datos, 'version', 'distribution').lower()
                          or 'opensearch' in _de(datos, 'tagline').lower())
            return es('elasticsearch', 'OpenSearch' if opensearch else 'Elasticsearch',
                      _de(datos, 'version', 'number'), 'elasticsearch' if sin_clave else '')
        if 'etcdserver' in datos:
            return es('etcd', 'etcd', _de(datos, 'etcdserver'), '' if tls else 'etcd')
        if datos.get('couchdb'):
            return es('couchdb', 'CouchDB', _de(datos, 'version'))
        if 'neo4j_version' in datos:
            return es('neo4j', 'Neo4j', _de(datos, 'neo4j_version'))
    if 'x-elastic-product' in cabeceras:
        return es('elasticsearch', 'Elasticsearch', '', 'elasticsearch' if sin_clave else '')
    if puerto in PUERTOS_KUBELET and codigo == 404 and texto.strip() == '404 page not found':
        # el kubelet que deja entrar al anónimo: «/» no existe (sin acceso anónimo, 401; sin permiso, 403)
        return es('kubelet', 'kubelet de Kubernetes', riesgo='kubelet')
    if puerto in PUERTOS_KUBELET and codigo in (401, 403) and texto.strip() in ('unauthorized', 'forbidden'):
        return es('kubelet', 'kubelet de Kubernetes')
    if 'x-jenkins' in cabeceras or 'x-hudson' in cabeceras:
        return es('jenkins', 'Jenkins', cabeceras.get('x-jenkins') or cabeceras.get('x-hudson', ''))
    if 'kbn-name' in cabeceras or 'kbn-license-sig' in cabeceras or 'kbn-xpack-sig' in cabeceras:
        return es('kibana', 'Kibana', cabeceras.get('kbn-version', ''))
    if 'x-influxdb-version' in cabeceras:
        return es('influxdb', 'InfluxDB', cabeceras['x-influxdb-version'])
    if any(c.startswith('x-consul-') for c in cabeceras) or (
            puerto == 8500 and cabeceras.get('location', '').startswith('/ui')):
        return es('consul', 'Consul')
    if 'grafana' in titulo.lower() or cabeceras.get('location', '').startswith('/login') and puerto == 3000:
        return es('grafana', 'Grafana')
    if 'rabbitmq' in titulo.lower():
        return es('rabbitmq-gestion', 'RabbitMQ (gestión)')
    if puerto == 9090 and re.match(r'/(graph|query)\b', cabeceras.get('location', '')):
        return es('prometheus', 'Prometheus')
    if 'prometheus time series' in titulo.lower():
        return es('prometheus', 'Prometheus')
    if re.search(r'href=["\']?/metrics\b', texto) and ('exporter' in texto or 'metrics' in titulo.lower()
                                                       or len(texto) < 2000):
        return es('prometheus-exportador', titulo or 'Exportador de Prometheus')
    if 'minio' in servidor.lower() or any(c.startswith('x-minio-') for c in cabeceras):
        return es('minio', 'MinIO')
    m = re.search(r'apache tomcat/([0-9][0-9.]*)', titulo.lower())
    if m or producto == 'Apache Tomcat':
        return es('https' if tls else 'http', 'Apache Tomcat', m.group(1) if m else version)
    if puerto in (5985, 5986, 47001) and producto == 'Microsoft HTTPAPI':
        return es('winrm', 'Windows Remote Management (WinRM)', version)
    if puerto in (5357, 5358) and producto == 'Microsoft HTTPAPI':
        # lo que anuncia un equipo con Windows (y sus impresoras y escáneres) en la red, por HTTP.sys
        return es('wsd', 'Web Services for Devices (WSD)', version)
    return res


def _lee_http(sock, plazo):
    datos, error = _lee(sock, plazo, basta=_completa)
    return datos, error


def _web(ip, puerto, plazo, sock, tls):
    """Un GET de «/» por esa conexión (ya abierta; por TLS, si tls) y lo que se reconoce. Para etcd (en sus puertos,
    si «/» no dice nada), además «/version», en otra conexión."""
    try:
        _manda(sock, plazo, _peticion(_host(ip, puerto)))
    except OSError:
        return None
    datos, error = _lee_http(sock, plazo)
    if error is not None and not datos:
        razon = str(getattr(error, 'reason', '') or error).upper()
        if 'CERTIFICATE_REQUIRED' in razon or 'BAD_CERTIFICATE' in razon or 'HANDSHAKE_FAILURE' in razon:
            return Identificado(servicio='tls', tls=True, detalle='Pide un certificado de cliente.')
        return None
    r = _respuesta_http(datos)
    if r is None:
        return _reconoce(datos, puerto) if datos else None
    res = _reconoce_http(*r, tls=tls, puerto=puerto)
    if res.servicio in ('http', 'https') and puerto in PUERTOS_ETCD and r[0] == 404:
        otra = _otra_ruta(ip, puerto, plazo, tls, '/version')
        if otra is not None and 'etcdserver' in (otra[2] or b'').decode('utf-8', 'replace'):
            res = _reconoce_http(*otra, tls=tls, puerto=puerto)
    return res


def _otra_ruta(ip, puerto, plazo, tls, ruta):
    """(código, cabeceras, cuerpo) de un GET de otra ruta, o None."""
    try:
        sock = _conecta(ip, puerto, plazo)
    except _NoConecta:
        return None
    try:
        if tls:
            sock = _contexto().wrap_socket(sock, server_hostname=None)
        _manda(sock, plazo, _peticion(_host(ip, puerto), ruta))
        return _respuesta_http(_lee_http(sock, plazo)[0])
    except (OSError, ssl.SSLError, TimeoutError):
        return None
    finally:
        _cierra(sock)


def _sonda_http(ip, puerto, plazo):
    sock = _conecta(ip, puerto, plazo)
    try:
        return _web(ip, puerto, plazo, sock, tls=False)
    finally:
        _cierra(sock)


# ------------------------------------------------------------------------------------------------------------- TLS
# lo que dice OpenSSL cuando lo que contesta no es TLS (o no contesta nada)
NO_ES_TLS = ('WRONG_VERSION_NUMBER', 'PACKET_LENGTH_TOO_LONG', 'RECORD_LENGTH_MISMATCH', 'UNEXPECTED_EOF',
             'RECORD_LAYER_FAILURE', 'HTTP_REQUEST', 'UNEXPECTED_RECORD', 'EOF')


def _contexto():
    """TLS sin comprobar el certificado ni su nombre, y con lo de antes (TLS 1.0, cifrados débiles) para que un equipo
    viejo también salude: no se manda nada que no pueda ver cualquiera, y solo se lee su certificado."""
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    contexto.check_hostname = False
    contexto.verify_mode = ssl.CERT_NONE
    try:
        contexto.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
        contexto.set_ciphers('ALL:@SECLEVEL=0')
    except (ValueError, ssl.SSLError):
        pass
    return contexto


def resumen_certificado(der):
    """«Certificado de web.example.org (lo emite CA de pruebas), caduca el 31/12/2027», o '' si no se entiende."""
    try:
        from cryptography.x509.oid import NameOID

        from .certificado_der import carga
        cert = carga(der)           # también con un nº de serie que no es positivo (escaner/certificado_der.py)

        def atributo(nombre, oid):
            valores = nombre.get_attributes_for_oid(oid)
            return limpio(valores[0].value, 80) if valores else ''
        cn = atributo(cert.subject, NameOID.COMMON_NAME) or atributo(cert.subject, NameOID.ORGANIZATION_NAME)
        emisor = atributo(cert.issuer, NameOID.COMMON_NAME) or atributo(cert.issuer, NameOID.ORGANIZATION_NAME)
        caduca = cert.not_valid_after_utc
        texto = f'Certificado de {cn or "sin nombre"}'
        if cert.issuer == cert.subject:
            texto += ' (autofirmado)'
        elif emisor:
            texto += f' (lo emite {emisor})'
        return f'{texto}, caduca el {caduca:%d/%m/%Y}'
    except Exception:       # noqa: BLE001 — un certificado mal hecho: solo no se resume
        return ''


def _saludo(ip, puerto, plazo, sock):
    """(conexión TLS ya saludada, cifrado débil): con el saludo moderno y, si no sale por lo que pide el otro lado
    (escaner/saludo_tls.py), una vez más, en otra conexión, con lo de antes (cifrado débil: su protocolo y su cifrado,
    como en las webs y los certificados). Si tampoco, lanza el error del moderno, desde su propio except: guardado en
    una variable, con su traceback, que lleva este marco, haría un ciclo con él y con el de quien llama (por su
    f_back), que solo deshace el recolector de basura."""
    tls = saludo_tls.moderno().wrap_socket(sock, server_hostname=None, do_handshake_on_connect=False)
    try:
        tls.settimeout(plazo.ahora())
        tls.do_handshake()
        return tls, ''
    except ssl.SSLError as e:
        _cierra(tls)
        if not saludo_tls.vale_el_antiguo(e):
            raise
        antiguo = _saludo_antiguo(ip, puerto, plazo)
        if antiguo is None:
            raise
    return antiguo, saludo_tls.cifrado_de(antiguo)


def _saludo_antiguo(ip, puerto, plazo):
    """La conexión TLS saludada con lo de antes, en otra conexión al mismo puerto, o None si no sale."""
    try:
        otro = _conecta(ip, puerto, plazo)
    except (_NoConecta, OSError):
        return None
    tls = saludo_tls.antiguo().wrap_socket(otro, server_hostname=None, do_handshake_on_connect=False)
    try:
        tls.settimeout(plazo.ahora())
        tls.do_handshake()
    except (OSError, ValueError):
        _cierra(tls)
        return None
    return tls


def _sonda_tls(ip, puerto, plazo):
    sock = _conecta(ip, puerto, plazo)
    tls, debil = None, ''
    try:
        try:
            tls, debil = _saludo(ip, puerto, plazo, sock)
        except ssl.SSLError as e:
            razon = str(e.reason or e).upper()
            if any(n in razon for n in NO_ES_TLS):
                return None
            if 'ALERT' in razon or 'CERTIFICATE' in razon:
                detalle = ('Pide un certificado de cliente.' if 'CERTIFICATE' in razon
                           else f'Habla TLS, pero no acaba el saludo ({limpio(e.reason or "", 60)}).')
                return Identificado(servicio='tls', tls=True, detalle=detalle)
            return None
        except (OSError, TimeoutError):
            return None
        der = tls.getpeercert(binary_form=True) or b''
        huella = hashlib.sha256(der).hexdigest().upper() if der else ''
        certificado = resumen_certificado(der) if der else ''
        version_tls = tls.version() or ''
        res = _web(ip, puerto, plazo, tls, tls=True)
        if res is None or not res.servicio:
            res = Identificado(servicio='tls', detalle='Habla TLS; dentro no contesta a HTTP.')
        elif res.servicio in ('ftp', 'smtp', 'pop3', 'imap'):
            res.servicio += 's'
        res.tls, res.huella = True, huella
        extra = ', '.join(p for p in (f'cifrado débil ({debil})' if debil else version_tls, certificado) if p)
        if extra:
            res.detalle = f'{res.detalle} · {extra}' if res.detalle else extra
        return res
    finally:
        _cierra(tls or sock)


# -------------------------------------------------------------------------------------- los demás protocolos
_CPING = b'\x12\x34\x00\x01\x0a'
_CPONG = b'AB\x00\x01\x09'
_JDWP = b'JDWP-Handshake'


def _ajp():
    return Identificado(servicio='ajp13', producto='AJP (Apache JServ Protocol)',
                        detalle='Contesta al CPing de AJP con un CPong.', riesgo='ajp')


def _jdwp():
    return Identificado(servicio='jdwp', producto='Depuración remota de Java (JDWP)',
                        detalle='Contesta al saludo de JDWP.', riesgo='jdwp')


def _sonda_ajp(ip, puerto, plazo):
    datos = _pregunta(ip, puerto, plazo, _CPING, basta=lambda d: len(d) >= 5)
    if datos.startswith(_CPONG):
        return _ajp()
    return _reconoce(datos, puerto)


def _sonda_jdwp(ip, puerto, plazo):
    datos = _pregunta(ip, puerto, plazo, _JDWP, basta=lambda d: len(d) >= len(_JDWP))
    if datos.startswith(_JDWP):
        return _jdwp()
    return _reconoce(datos, puerto)


def _sonda_rmi(ip, puerto, plazo):
    """Java RMI: la cabecera JRMI (la del protocolo 2, StreamProtocol). Contesta ProtocolAck (0x4E) con la IP y el
    puerto con los que le ve. No se le manda nada más."""
    datos = _pregunta(ip, puerto, plazo, b'JRMI\x00\x02\x4b', basta=_con_su_largo(1, 3, mas=7))
    if len(datos) >= 3 and datos[0] == 0x4E:
        largo = int.from_bytes(datos[1:3], 'big')
        if 0 < largo <= 255 and len(datos) >= 3 + largo:
            return Identificado(servicio='java-rmi', producto='Java RMI', detalle='Contesta a la cabecera de Java RMI.',
                                riesgo='rmi')
    return _reconoce(datos, puerto)


def _redis(datos, version='', producto='Redis'):
    if datos.startswith(b'+PONG'):
        return Identificado(servicio='redis', producto=producto, version=version, riesgo='redis',
                            detalle='Contesta a PING sin pedir contraseña.')
    if datos.startswith(b'-NOAUTH') or datos.startswith(b'-ERR operation not permitted'):
        return Identificado(servicio='redis', producto=producto, detalle='Pide contraseña.')
    if datos.startswith(b'-DENIED'):
        return Identificado(servicio='redis', producto=producto,
                            detalle='En modo protegido: no deja entrar desde la red sin contraseña.')
    return None


def _sonda_redis(ip, puerto, plazo):
    """PING (como lo manda un cliente de Redis); si contesta +PONG (no pide contraseña), HELLO: el servidor dice quién
    es y su versión (en uno de antes de la 6, un error: sin versión)."""
    sock = _conecta(ip, puerto, plazo)
    try:
        try:
            _manda(sock, plazo, b'*1\r\n$4\r\nPING\r\n')
        except OSError:
            return None
        datos, _ = _lee(sock, plazo, basta=lambda d: b'\r\n' in d, hasta=512)
        if not datos.startswith(b'+PONG'):
            return _redis(datos) or _reconoce(datos, puerto)
        version, producto = '', 'Redis'
        try:
            _manda(sock, plazo, b'*1\r\n$5\r\nHELLO\r\n')
            hola, _ = _lee(sock, plazo, basta=lambda d: b'$7\r\nversion\r\n' in d and d.count(b'\r\n') >= 8, hasta=2048)
        except (OSError, TimeoutError):
            hola = b''
        m = re.search(rb'\$7\r\nversion\r\n\$[0-9]{1,3}\r\n([0-9][0-9A-Za-z.+-]{0,30})\r\n', hola)
        if m:
            version = m.group(1).decode('ascii')
        m = re.search(rb'\$6\r\nserver\r\n\$[0-9]{1,3}\r\n([A-Za-z][A-Za-z0-9 ._-]{0,30})\r\n', hola)
        if m and m.group(1).lower() != b'redis':
            producto = m.group(1).decode('ascii').capitalize()
        return _redis(datos, version, producto)
    finally:
        _cierra(sock)


def _sonda_memcached(ip, puerto, plazo):
    datos = _pregunta(ip, puerto, plazo, b'version\r\n', basta=lambda d: b'\r\n' in d)
    m = re.match(rb'VERSION ([0-9][0-9A-Za-z.+-]{0,30})\r\n', datos)
    if m:
        return Identificado(servicio='memcached', producto='Memcached', version=m.group(1).decode('ascii'),
                            detalle='Contesta a «version» sin pedir nada.', riesgo='memcached')
    return _reconoce(datos, puerto)


# --- MongoDB: lo justo de BSON para mandar una orden y leer lo de arriba de su respuesta
def _bson(documento):
    """{clave: int, str o bool} en BSON."""
    partes = []
    for clave, valor in documento.items():
        nombre = clave.encode() + b'\x00'
        if isinstance(valor, bool):
            partes.append(b'\x08' + nombre + (b'\x01' if valor else b'\x00'))
        elif isinstance(valor, int):
            partes.append(b'\x10' + nombre + struct.pack('<i', valor))
        else:
            texto = str(valor).encode() + b'\x00'
            partes.append(b'\x02' + nombre + struct.pack('<i', len(texto)) + texto)
    cuerpo = b''.join(partes) + b'\x00'
    return struct.pack('<i', len(cuerpo) + 4) + cuerpo


# los tamaños fijos de cada tipo de BSON (los demás: texto, documento, lista, binario, expresión...)
_FIJOS = {0x01: 8, 0x07: 12, 0x08: 1, 0x09: 8, 0x0A: 0, 0x10: 4, 0x11: 8, 0x12: 8, 0x13: 16, 0x7F: 0, 0xFF: 0}


def _de_bson(datos):
    """Las claves de arriba de un documento BSON con su valor si es texto, número o sí/no (los documentos y las listas
    se saltan). Lo que no se entiende corta la lectura: {} o lo leído hasta ahí."""
    salida = {}
    if len(datos) < 5:
        return salida
    largo = int.from_bytes(datos[:4], 'little', signed=True)
    if not 5 <= largo <= len(datos):
        return salida
    i, fin = 4, largo - 1
    while i < fin and len(salida) < 200:
        tipo = datos[i]
        j = datos.find(b'\x00', i + 1, fin)
        if j < 0:
            break
        clave = datos[i + 1:j].decode('utf-8', 'replace')
        i = j + 1
        if tipo in _FIJOS:
            n = _FIJOS[tipo]
            if i + n > fin:
                break
            trozo = datos[i:i + n]
            if tipo == 0x01:
                salida[clave] = struct.unpack('<d', trozo)[0]
            elif tipo == 0x08:
                salida[clave] = trozo != b'\x00'
            elif tipo == 0x10:
                salida[clave] = struct.unpack('<i', trozo)[0]
            elif tipo == 0x12:
                salida[clave] = struct.unpack('<q', trozo)[0]
            i += n
        elif tipo in (0x02, 0x0D, 0x0E):        # texto
            if i + 4 > fin:
                break
            n = int.from_bytes(datos[i:i + 4], 'little', signed=True)
            if not 1 <= n <= fin - i - 4 + 1:
                break
            salida[clave] = datos[i + 4:i + 4 + n - 1].decode('utf-8', 'replace')
            i += 4 + n
        elif tipo in (0x03, 0x04):              # documento o lista: se salta
            if i + 4 > fin:
                break
            n = int.from_bytes(datos[i:i + 4], 'little', signed=True)
            if not 5 <= n <= fin - i + 1:
                break
            i += n
        elif tipo == 0x05:                      # binario
            if i + 5 > fin:
                break
            n = int.from_bytes(datos[i:i + 4], 'little', signed=True)
            if not 0 <= n <= fin - i - 5 + 1:
                break
            i += 5 + n
        else:
            break
    return salida


def _mongo_mensaje(orden, opcode, ident):
    """Una orden a la base admin: OP_QUERY (2004, todas las versiones) u OP_MSG (2013, desde la 3.6)."""
    if opcode == 2004:
        cuerpo = struct.pack('<i', 0) + b'admin.$cmd\x00' + struct.pack('<ii', 0, -1) + _bson(orden)
    else:
        cuerpo = struct.pack('<I', 0) + b'\x00' + _bson({**orden, '$db': 'admin'})
    return struct.pack('<iiii', 16 + len(cuerpo), ident, 0, opcode) + cuerpo


def _mongo_respuesta(datos):
    """El documento de la respuesta (OP_REPLY u OP_MSG), leído con _de_bson; None si no lo es."""
    if len(datos) < 16:
        return None
    largo, _, _, opcode = struct.unpack('<iiii', datos[:16])
    if not 16 < largo <= MAXIMO or len(datos) < largo:
        return None
    if opcode == 1 and largo >= 36:
        return _de_bson(datos[36:largo])
    if opcode == 2013 and largo >= 21 and datos[20] == 0:
        return _de_bson(datos[21:largo])
    return None


def _mongo_orden(sock, plazo, orden, opcode, ident):
    _manda(sock, plazo, _mongo_mensaje(orden, opcode, ident))
    datos, _ = _lee(sock, plazo, basta=lambda d: len(d) >= 4 and len(d) >= int.from_bytes(d[:4], 'little'))
    return datos


def _sonda_mongodb(ip, puerto, plazo):
    sock = _conecta(ip, puerto, plazo)
    try:
        try:
            datos = _mongo_orden(sock, plazo, {'isMaster': 1}, 2004, 1)
        except (OSError, TimeoutError):
            return None
        hola = _mongo_respuesta(datos)
        if not hola or not ({'ismaster', 'isWritablePrimary', 'maxWireVersion'} & set(hola)):
            return _reconoce(datos, puerto)
        res = Identificado(servicio='mongodb', producto='MongoDB')
        partes = []
        if hola.get('msg') == 'isdbgrid':
            partes.append('mongos (enrutador de un clúster)')
        if isinstance(hola.get('setName'), str):
            partes.append(f'réplica {limpio(hola["setName"], 40)}')
        opcode = 2013 if isinstance(hola.get('maxWireVersion'), int) and hola['maxWireVersion'] >= 6 else 2004
        try:
            info = _mongo_respuesta(_mongo_orden(sock, plazo, {'buildInfo': 1}, opcode, 2)) or {}
            res.version = str(info.get('version', '')) if isinstance(info.get('version'), str) else ''
            bases = _mongo_respuesta(_mongo_orden(sock, plazo, {'listDatabases': 1, 'nameOnly': True}, opcode, 3))
        except (OSError, TimeoutError):
            bases = None
        if bases is not None:
            if bases.get('ok') in (1, 1.0, True) and 'code' not in bases:
                res.riesgo = 'mongodb'
                partes.append('enseña sus bases sin pedir usuario')
            elif bases.get('code') in (13, 18) or 'auth' in str(bases.get('errmsg', '')).lower():
                partes.append('pide usuario')
        res.detalle = 'MongoDB' + (f': {", ".join(partes)}.' if partes else '.')
        return res
    finally:
        _cierra(sock)


def _sonda_amqp(ip, puerto, plazo):
    """La cabecera de AMQP 0-9-1: el servidor contesta Connection.Start con su producto y su versión (o, si no habla
    esa, su propia cabecera). Se cierra sin seguir."""
    trama = _con_su_largo(3, 7, mas=8)
    datos = _pregunta(ip, puerto, plazo, b'AMQP\x00\x00\x09\x01',
                      basta=lambda d: d.startswith(b'AMQP') and len(d) >= 8 or trama(d))
    if datos.startswith(b'AMQP') and len(datos) >= 8:
        return Identificado(servicio='amqp', detalle=f'Habla AMQP {datos[5]}.{datos[6]}.{datos[7]}.')
    if len(datos) < 12 or datos[0] != 1 or datos[7:11] != b'\x00\x0a\x00\x0a':
        return _reconoce(datos, puerto)
    propiedades = _tabla_amqp(datos[13:])
    producto = limpio(propiedades.get('product', ''), LARGO_PRODUCTO) or 'AMQP'
    detalle = f'AMQP {datos[11]}-{datos[12]}'
    if propiedades.get('platform'):
        detalle += f', {limpio(propiedades["platform"], 60)}'
    return Identificado(servicio='amqp', producto=producto, version=propiedades.get('version', ''), detalle=detalle)


def _tabla_amqp(datos):
    """Los textos (tipo S) de una tabla de AMQP: {nombre: valor}. Lo que no se entiende corta la lectura."""
    salida = {}
    if len(datos) < 4:
        return salida
    largo = int.from_bytes(datos[:4], 'big')
    fin = min(len(datos), 4 + largo)
    i = 4
    fijos = {b't': 1, b'b': 1, b'B': 1, b'U': 2, b'u': 2, b's': 2, b'I': 4, b'i': 4, b'L': 8, b'l': 8, b'f': 4,
             b'd': 8, b'D': 5, b'T': 8, b'V': 0}
    while i < fin and len(salida) < 50:
        n = datos[i]
        nombre = datos[i + 1:i + 1 + n].decode('utf-8', 'replace')
        i += 1 + n
        if i >= fin:
            break
        tipo = datos[i:i + 1]
        i += 1
        if tipo in fijos:
            i += fijos[tipo]
        elif tipo in (b'S', b'F', b'A', b'x'):
            if i + 4 > fin:
                break
            n = int.from_bytes(datos[i:i + 4], 'big')
            if i + 4 + n > fin:
                break
            if tipo == b'S':
                salida[nombre] = datos[i + 4:i + 4 + n].decode('utf-8', 'replace')
            i += 4 + n
        else:
            break
    return salida


def _sonda_mqtt(ip, puerto, plazo):
    """Un CONNECT de MQTT 3.1.1 sin usuario ni contraseña, con un nombre de cliente que no es de nadie (si otro
    cliente usara el mismo, el servidor lo echaría). Si lo acepta, DISCONNECT en el momento."""
    cliente = b'inventario-' + secrets.token_hex(4).encode()
    variable = b'\x00\x04MQTT\x04\x02\x00\x3c' + struct.pack('!H', len(cliente)) + cliente
    sock = _conecta(ip, puerto, plazo)
    try:
        try:
            _manda(sock, plazo, b'\x10' + bytes([len(variable)]) + variable)
        except OSError:
            return None
        datos, _ = _lee(sock, plazo, basta=lambda d: len(d) >= 4, hasta=64)
        if len(datos) < 4 or datos[0] != 0x20 or datos[1] != 2:
            return _reconoce(datos, puerto)
        codigo = datos[3]
        if codigo == 0:
            try:
                _manda(sock, plazo, b'\xe0\x00')
            except (OSError, TimeoutError):
                pass
            return Identificado(servicio='mqtt', producto='MQTT', riesgo='mqtt',
                                detalle='Acepta clientes sin usuario ni contraseña.')
        textos = {1: 'no admite MQTT 3.1.1', 2: 'no admite el nombre de cliente', 3: 'no está disponible',
                  4: 'pide usuario y contraseña', 5: 'pide usuario y contraseña'}
        return Identificado(servicio='mqtt', producto='MQTT', detalle=f'MQTT: {textos.get(codigo, "no acepta")}.')
    finally:
        _cierra(sock)


def _sonda_rdp(ip, puerto, plazo):
    """La petición de conexión X.224 de RDP, ofreciendo TLS y NLA (CredSSP): el servidor dice cuál elige (y si no
    elige NLA, la pantalla de entrar la ve cualquiera)."""
    peticion = b'\x03\x00\x00\x13\x0e\xe0\x00\x00\x00\x00\x00\x01\x00\x08\x00\x03\x00\x00\x00'
    datos = _pregunta(ip, puerto, plazo, peticion, basta=_con_su_largo(2, 4))
    if len(datos) < 11 or datos[:2] != b'\x03\x00' or datos[5] != 0xD0:
        return _reconoce(datos, puerto)
    res = Identificado(servicio='rdp', producto='Escritorio remoto (RDP)')
    if len(datos) >= 19 and datos[11] == 0x02:
        elegido = int.from_bytes(datos[15:19], 'little')
        if elegido & 0x0A:
            res.detalle = 'Exige NLA (CredSSP).'
        else:
            res.detalle = 'Sin NLA: ' + ('solo TLS.' if elegido == 1 else 'con la seguridad de RDP de siempre.')
            res.riesgo = 'rdp'
    elif len(datos) >= 19 and datos[11] == 0x03:
        fallo = int.from_bytes(datos[15:19], 'little')
        textos = {1: 'Exige TLS.', 2: 'Solo admite la seguridad de RDP de siempre.', 5: 'Exige NLA (CredSSP).'}
        res.detalle = textos.get(fallo, f'No acepta la conexión (código {fallo}).')
        if fallo == 2:
            res.riesgo = 'rdp'
    else:
        res.detalle = 'Sin NLA: con la seguridad de RDP de siempre.'
        res.riesgo = 'rdp'
    return res


def _sonda_zookeeper(ip, puerto, plazo):
    datos = _pregunta(ip, puerto, plazo, b'srvr')
    m = re.match(rb'Zookeeper version: ([0-9][0-9A-Za-z.+_]{0,30})', datos)
    if m:
        modo = re.search(rb'\nMode: ([a-z]{1,20})', datos)
        detalle = 'Zookeeper' + (f', modo {modo.group(1).decode()}' if modo else '') + '.'
        return Identificado(servicio='zookeeper', producto='Apache ZooKeeper', version=m.group(1).decode('ascii'),
                            detalle=detalle)
    if datos.startswith(b'srvr is not executed'):
        return Identificado(servicio='zookeeper', producto='Apache ZooKeeper',
                            detalle='Zookeeper (no contesta a «srvr»: no está en su lista de órdenes permitidas).')
    return _reconoce(datos, puerto)


def _sonda_postgresql(ip, puerto, plazo):
    """La petición de TLS de PostgreSQL (SSLRequest): contesta una letra, S (admite TLS) o N. Con S se hace el saludo
    TLS para leer su certificado; luego se cierra, sin pedir entrar."""
    sock = _conecta(ip, puerto, plazo)
    try:
        try:
            _manda(sock, plazo, struct.pack('!ii', 8, 80877103))
        except OSError:
            return None
        datos, _ = _lee(sock, plazo, hasta=1)
        if datos not in (b'S', b'N'):
            return _reconoce(datos, puerto)
        if datos == b'N':
            return Identificado(servicio='postgresql', producto='PostgreSQL', detalle='No admite TLS.')
        res = Identificado(servicio='postgresql', producto='PostgreSQL', detalle='Admite TLS.')
        try:
            tls = _contexto().wrap_socket(sock, server_hostname=None, do_handshake_on_connect=False)
            tls.settimeout(plazo.ahora())
            tls.do_handshake()
            der = tls.getpeercert(binary_form=True) or b''
            sock = tls
            if der:
                res.detalle = f'Admite TLS · {resumen_certificado(der)}'.rstrip(' ·')
                res.huella = hashlib.sha256(der).hexdigest().upper()
        except (OSError, ssl.SSLError, TimeoutError):
            pass
        return res
    finally:
        _cierra(sock)


SONDAS = {
    'saludo': _sonda_saludo, 'tls': _sonda_tls, 'http': _sonda_http, 'ajp': _sonda_ajp, 'jdwp': _sonda_jdwp,
    'rmi': _sonda_rmi, 'redis': _sonda_redis, 'memcached': _sonda_memcached, 'mongodb': _sonda_mongodb,
    'amqp': _sonda_amqp, 'mqtt': _sonda_mqtt, 'rdp': _sonda_rdp, 'zookeeper': _sonda_zookeeper,
    'postgresql': _sonda_postgresql,
}


# ---------------------------------------------------------------------------------------------------- identifica
def orden_de(puerto):
    """Lo que se prueba en ese puerto, en orden: sus PISTAS (si hablan primero, después de escuchar), escuchar y lo
    demás de ORDEN (en los de BASICOS, solo TLS y HTTP)."""
    pistas = PISTAS.get(puerto, ())
    primero = () if puerto in HABLAN_PRIMERO else pistas
    return list(dict.fromkeys([*primero, 'saludo', *pistas, *(('tls', 'http') if puerto in BASICOS else ORDEN)]))


def identifica(ip, puerto, espera=ESPERA, plazo=PLAZO, saludo=SALUDO):
    """Qué hay en ese puerto TCP de esa IP (ver el principio del módulo): un Identificado. Nunca lanza."""
    try:
        ip = str(ipaddress.ip_address(str(ip)))
        puerto = int(puerto)
        if not 1 <= puerto <= 65535:
            raise ValueError('puerto fuera de 1-65535')
    except (ValueError, TypeError):
        return Identificado(error='No es una IP y un puerto.')
    tiempo = _Plazo(plazo, espera)
    visto = None            # lo que ha contestado algo que no se reconoce
    try:
        if puerto in NO_SE_TOCAN:
            r = _sonda_saludo(ip, puerto, tiempo, espera=saludo)
            r = r or Identificado(detalle='Solo se escucha: a este puerto no se le manda nada.')
            return r.limpio()
        hechas = set()
        for nombre in orden_de(puerto):
            hechas.add(nombre)
            if nombre == 'saludo':
                r = _sonda_saludo(ip, puerto, tiempo, espera=saludo)
            else:
                r = SONDAS[nombre](ip, puerto, tiempo)
            if r is None:
                continue
            if r.servicio == 'tls' and not r.huella and 'tls' not in hechas:
                # ha contestado como TLS a otra cosa (o pide HTTPS): el saludo TLS, para leer su certificado
                hechas.add('tls')
                r = _sonda_tls(ip, puerto, tiempo) or r
            if r.servicio:
                return r.limpio()
            visto = visto or r
        return (visto or Identificado(detalle='No contesta a ningún saludo conocido.')).limpio()
    except _NoConecta as e:
        return _con_error(visto or Identificado(), str(e))
    except TimeoutError:
        return _con_error(visto or Identificado(), f'No acaba en {plazo:g} s.')
    except Exception as e:      # noqa: BLE001 — un puerto que falla no para los demás
        return _con_error(visto or Identificado(), f'No se ha podido identificar ({type(e).__name__}).')


def _con_error(identificado, error):
    identificado.error = error
    return identificado.limpio()


def identifica_varios(objetivos, simultaneas=SIMULTANEAS, sonda=None, **opciones):
    """[(ip, puerto, Identificado)] de [(ip, puerto)], SIMULTANEAS a la vez."""
    objetivos = list(objetivos)
    sonda = sonda or identifica
    if not objetivos:
        return []

    def uno(objetivo):
        ip, puerto = objetivo
        return ip, puerto, sonda(ip, puerto, **opciones)
    with ThreadPoolExecutor(max_workers=max(1, min(simultaneas, len(objetivos)))) as hilos:
        return list(hilos.map(uno, objetivos))
