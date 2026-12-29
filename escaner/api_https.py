"""
Las peticiones HTTPS a la API de un equipo (la de los cortafuegos PAN-OS: api_panos.py; la de Proxmox VE y la de
vCenter: hipervisores/), con su certificado comprobado siempre antes de mandarle nada:

- Sin huella en el perfil: la cadena del certificado y el nombre (o la IP) del equipo, contra las autoridades del
  sistema (ssl.create_default_context). Si no se puede comprobar (uno autofirmado, lo normal en un cortafuegos), no se
  le manda nada y el error dice la huella SHA-256 del certificado que ha presentado, para que la administración la
  compare con la del equipo y la pegue en el perfil.
- Con huella: solo vale el certificado con esa huella SHA-256, comparada justo después del saludo TLS y antes de mandar
  nada. La cadena, el nombre y las fechas no se miran: la confianza es la huella (como la clave de un servidor SSH). Un
  perfil que lee varios cortafuegos (o los dos de un par en alta disponibilidad) lleva la de cada uno, una por línea:
  vale el certificado que tenga una de ellas.
- La comprobación nunca se apaga sin más. La única conexión sin comprobar la cadena es la que lee la huella para
  decirla (huella_presentada): solo hace el saludo TLS y se cierra sin mandar nada.
- TLS 1.2 como mínimo, sin proxy (http.client no lee HTTPS_PROXY) y, de la respuesta, MAXIMO bytes como mucho (o el
  máximo de la Sesion, menor).
- Con plazo (Destino.hasta), una petición no pasa nunca de él, con sus reintentos: cada lectura o escritura del socket
  espera como mucho lo que quede (_SocketConPlazo), también con un equipo que responde a gotas.
- Solo los métodos de METODOS: GET para leer y, de las API que lo piden, POST y DELETE para abrir y cerrar la sesión
  (y el POST de las órdenes de lectura de PAN-OS). Una redirección no se sigue nunca (http.client no lo hace): llega
  como su estado HTTP, y quien llama la da por error.
- Una Sesion manda varias peticiones al mismo equipo por la misma conexión (la de un hipervisor hace decenas en cada
  lectura): si el equipo la ha cerrado mientras tanto, se abre otra una vez, comprobando otra vez el certificado. Con
  otro plazo (Sesion.con_plazo), también la conexión que ya está abierta espera con el nuevo.
- La IP a la que se conecta (Destino.comprueba_ip: la del servidor de un hipervisor, que puede ser un nombre y lo
  resuelve el DNS) se mira nada más abrir la conexión, antes del saludo TLS y de mandar nada: nunca una del propio
  servidor (bucle local), sin especificar, de enlace local, de multidifusión ni reservada (NO_SON_EQUIPOS), y una
  pública solo con la huella del certificado en el perfil (como la API de un cortafuegos: probar.donde_api). Si no,
  DestinoNoPermitido (o, la pública sin huella, CertificadoNoValido con la huella que presenta), y no se manda nada.
  Las pruebas, con sus servidores de mentira en 127.0.0.1, la dejan pasar con bucle_local_en_pruebas(); nada de la
  aplicación lo usa.

Los errores (ErrorHTTPS) están en castellano y nunca llevan lo que se manda (las cabeceras ni el cuerpo).
"""
import contextlib
import hashlib
import hmac
import http.client
import ipaddress
import re
import socket
import ssl
import time
from dataclasses import dataclass, replace

MAXIMO = 32 * 1024 * 1024       # bytes de una respuesta: la tabla ARP de un cortafuegos grande cabe de sobra
METODOS = ('GET', 'POST', 'DELETE')
LARGO_SERVIDOR = 253            # el de un nombre DNS entero
# un nombre DNS: etiquetas de letras, cifras y guiones (sin guion a los lados), separadas por puntos
ETIQUETA = re.compile(r'^(?!-)[a-z0-9-]{1,63}(?<!-)$')
# una etiqueta que es un número (decimal, octal o hexadecimal, como «0x7f»): un nombre hecho solo de ellas es una IPv4
# mal escrita, que la resolución de nombres (inet_aton) lee como una IP («0x7f.1» es 127.0.0.1)
NUMERO = re.compile(r'^(?:[0-9]+|0x[0-9a-f]*)$')
LARGO_HUELLA = 32               # bytes de SHA-256
NO_ES_HEX = re.compile(r'[^0-9a-f]')
MAS_HUELLAS = 20                # las huellas de un perfil, como mucho (una por cortafuegos)
SEPARA_HUELLAS = re.compile(r'[\r\n,;]+')
# las IPs que no son de ningún equipo de la red (como descubrimiento/probar.PROHIBIDAS): (atributo de ipaddress, qué
# es). Un destino que comprueba su IP (Destino.comprueba_ip) no se conecta a ellas
NO_SON_EQUIPOS = (('is_loopback', 'de bucle local (el propio servidor)'), ('is_unspecified', 'sin especificar'),
                  ('is_link_local', 'de enlace local'), ('is_multicast', 'de multidifusión'),
                  ('is_reserved', 'reservada'))
# solo las pruebas (bucle_local_en_pruebas): sus servidores de mentira escuchan en 127.0.0.1
_bucle_local_en_pruebas = False


class ErrorHTTPS(Exception):
    """El equipo no responde, no deja conectar o su certificado no vale (el texto dice por qué)."""


class DestinoNoPermitido(ErrorHTTPS):
    """La IP a la que se ha conectado no es la de un equipo de la red (Destino.comprueba_ip): no se le ha mandado
    nada (ni el saludo TLS)."""


class CertificadoNoValido(ErrorHTTPS):
    """El certificado del equipo no se puede comprobar o no es el de la huella del perfil. huella = la del que ha
    presentado ('' si no se ha podido leer); otro = el perfil tiene huella y no es esa (no es que no se pueda
    comprobar)."""

    def __init__(self, texto, huella='', otro=False):
        super().__init__(texto)
        self.huella = huella
        self.otro = otro


def huella_de(der):
    """La huella SHA-256 de un certificado (en DER), como la enseñan los navegadores: «AB:CD:…», 32 pares."""
    return ':'.join(f'{b:02X}' for b in hashlib.sha256(der).digest())


def normaliza_huella(texto):
    """La huella escrita de cualquier forma (con «:», espacios o sin nada, en mayúsculas o minúsculas, con «SHA256:»
    delante o como la da openssl), como la da huella_de(). '' si está vacía; ValueError si no son 64 cifras
    hexadecimales."""
    texto = (texto or '').strip().lower()
    if 'fingerprint=' in texto:         # lo que da «openssl x509 -noout -fingerprint -sha256»
        texto = texto.split('fingerprint=', 1)[1]
    for prefijo in ('sha-256', 'sha256'):
        texto = texto.removeprefix(prefijo).lstrip(' =:')
    cifras = NO_ES_HEX.sub('', texto)
    if not texto:
        return ''
    if len(cifras) != LARGO_HUELLA * 2 or re.search(r'[g-z]', texto):
        raise ValueError('una huella SHA-256 son 64 cifras hexadecimales (32 pares, con «:» o sin ellos)')
    return ':'.join(cifras[i:i + 2] for i in range(0, len(cifras), 2)).upper()


def normaliza_huellas(texto):
    """Las huellas de un perfil, una por línea (o separadas por «,» o «;»), escritas cada una de cualquier forma
    (normaliza_huella): una por línea como la da huella_de(), sin repetir. '' si no hay ninguna; ValueError si una no
    vale (dice cuál) o son más de MAS_HUELLAS."""
    huellas = []
    trozos = [t for t in SEPARA_HUELLAS.split(texto or '') if t.strip()]
    for n, trozo in enumerate(trozos, 1):
        try:
            huella = normaliza_huella(trozo)
        except ValueError as e:
            raise ValueError(f'{e}' if len(trozos) == 1 else f'la {n}.ª: {e}') from None
        if huella not in huellas:
            huellas.append(huella)
    if len(huellas) > MAS_HUELLAS:
        raise ValueError(f'son {len(huellas)} huellas: como mucho, {MAS_HUELLAS} (una por cortafuegos del perfil)')
    return '\n'.join(huellas)


def huellas_de(texto):
    """Las huellas (ya normalizadas: normaliza_huellas) de un texto con una por línea, en una tupla."""
    return tuple(h.strip() for h in (texto or '').splitlines() if h.strip())


def normaliza_servidor(texto):
    """El servidor de una API como se guarda: un nombre DNS (en minúsculas, sin el punto final) o una IP (la IPv6, sin
    corchetes). '' si está vacío; ValueError (en castellano) si no es ninguna de las dos: con «https://», una ruta o el
    puerto, lo dice."""
    import ipaddress
    texto = (texto or '').strip()
    if not texto:
        return ''
    if '://' in texto or '/' in texto:
        raise ValueError('solo el nombre o la IP, sin «https://» ni la ruta (el puerto va en su campo)')
    sin_corchetes = texto[1:-1] if texto.startswith('[') and texto.endswith(']') else texto
    try:
        return str(ipaddress.ip_address(sin_corchetes))
    except ValueError:
        pass
    if ':' in texto:
        raise ValueError('solo el nombre o la IP, sin el puerto (va en su campo)')
    nombre = texto.lower().removesuffix('.')
    if len(nombre) > LARGO_SERVIDOR or not all(ETIQUETA.fullmatch(e) for e in nombre.split('.')):
        raise ValueError('no es un nombre DNS ni una IP: letras sin acentos, cifras, guiones y puntos '
                         '(vcenter.example.org) o una IP (192.0.2.21)')
    if all(NUMERO.fullmatch(e) for e in nombre.split('.')):
        # solo cifras (o «0x7f.1», que la resolución de nombres lee como 127.0.0.1): una IP mal escrita
        raise ValueError('no es una IP válida')
    return nombre


@dataclass(frozen=True)
class Destino:
    """Dónde y cómo se conecta: el equipo (IP o nombre), su puerto, la huella del perfil ('' = la cadena del sistema;
    si son varias, una por línea), la espera de cada intento (segundos), los reintentos de lo que no responde y el plazo
    (hasta: un time.monotonic(); None = sin plazo, solo la espera de cada intento)."""
    host: str
    puerto: int = 443
    huella: str = ''
    espera: float = 10.0
    reintentos: int = 1
    hasta: float | None = None
    # qué hacer si el certificado es de otro equipo que también lee el perfil (en el error de la huella)
    otro_del_perfil: str = ('si es otro cortafuegos del perfil, añade la suya (una por línea) o dale su propio '
                            'perfil')
    # la IP a la que se conecta se mira antes de mandar nada (_abre y _Conexion._conecta): la de un equipo de la red y,
    # si es pública, solo con huella. La del servidor de un hipervisor (hipervisores/acceso.Acceso.destino), que puede
    # ser un nombre: el DNS decide a qué IP va. La de un cortafuegos ya se elige antes (probar.donde_api)
    comprueba_ip: bool = False
    # sin huella, la autoridad con la que se comprueba la cadena: un fichero PEM ('' = las del sistema). La de la sonda,
    # la de la organización que firma el certificado del servidor central (sondas/cliente.py)
    ca: str = ''

    def con_plazo(self, segundos):
        """El mismo destino con plazo: de aquí a esos segundos (None o 0: sin plazo)."""
        return replace(self, hasta=time.monotonic() + segundos if segundos else None)

    def queda(self):
        """Los segundos que quedan del plazo (None sin plazo)."""
        return None if self.hasta is None else self.hasta - time.monotonic()

    def espera_ahora(self):
        """La espera de la siguiente operación: la de cada intento o, si queda menos del plazo, lo que quede."""
        queda = self.queda()
        return self.espera if queda is None else max(0.0, min(self.espera, queda))


class _SocketConPlazo(ssl.SSLSocket):
    """Un socket TLS que, con plazo (destino: un Destino con hasta), antes de cada lectura o escritura espera como mucho
    lo que quede (y la espera de cada intento): un equipo que responde a gotas no lo alarga. Sin tiempo,
    TimeoutError."""
    destino = None

    def _al_plazo(self):
        if self.destino is not None and self.destino.hasta is not None:
            espera = self.destino.espera_ahora()
            if espera <= 0:
                raise TimeoutError('se ha acabado el plazo')
            self.settimeout(espera)

    def recv(self, *args, **kwargs):
        self._al_plazo()
        return super().recv(*args, **kwargs)

    def recv_into(self, *args, **kwargs):
        self._al_plazo()
        return super().recv_into(*args, **kwargs)

    def send(self, *args, **kwargs):
        self._al_plazo()
        return super().send(*args, **kwargs)

    def sendall(self, *args, **kwargs):
        self._al_plazo()
        return super().sendall(*args, **kwargs)


def _minimo(contexto):
    contexto.minimum_version = ssl.TLSVersion.TLSv1_2
    contexto.sslsocket_class = _SocketConPlazo
    return contexto


def contexto_con_cadena(ca=''):
    """El de sin huella: la cadena y el nombre (o la IP), contra las autoridades del sistema (o, con ca, contra la de
    ese fichero PEM)."""
    return _minimo(ssl.create_default_context(cafile=ca or None))


def contexto_para_la_huella():
    """El de con huella (y el de leerla): la cadena no se mira aquí porque lo que vale es la huella, que se compara
    después del saludo y antes de mandar nada (_Conexion.connect)."""
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    contexto.check_hostname = False
    contexto.verify_mode = ssl.CERT_NONE
    return _minimo(contexto)


def es_una_de(vista, huellas):
    """La huella vista es una de esas (comparadas todas, en tiempo constante)."""
    return any([hmac.compare_digest(vista, h) for h in huellas])


@contextlib.contextmanager
def bucle_local_en_pruebas():
    """Solo para las pruebas: mientras dura, un destino que comprueba su IP (Destino.comprueba_ip) puede estar en una
    de bucle local, la de sus servidores de mentira (127.0.0.1). Las demás que no son de un equipo, igual que siempre.
    Nada de la aplicación lo usa (escaner/tests_hipervisores.py lo comprueba)."""
    global _bucle_local_en_pruebas
    antes, _bucle_local_en_pruebas = _bucle_local_en_pruebas, True
    try:
        yield
    finally:
        _bucle_local_en_pruebas = antes


def _ip_del_par(tcp):
    """La IP del otro lado de una conexión (la IPv4 de una IPv6 de las que la llevan dentro, «::ffff:…»)."""
    ip = ipaddress.ip_address(str(tcp.getpeername()[0]).split('%', 1)[0])
    return ip.ipv4_mapped if getattr(ip, 'ipv4_mapped', None) else ip


def no_es_de_un_equipo(ip):
    """Qué es una IP que no es la de ningún equipo de la red (NO_SON_EQUIPOS: «de bucle local (el propio servidor)»,
    «de enlace local»...); '' si lo es."""
    for atributo, que in NO_SON_EQUIPOS:
        if getattr(ip, atributo) and not (atributo == 'is_loopback' and _bucle_local_en_pruebas):
            return que
    return ''


def _quien(destino, ip):
    """«192.0.2.21» o «vcenter.example.org (en 192.0.2.21)»: el equipo del destino y la IP a la que se ha conectado."""
    return str(ip) if destino.host == str(ip) else f'{destino.host} (en {ip})'


def _abre(destino, espera):
    """La conexión TCP con el equipo del destino (el saludo TLS va después). Con Destino.comprueba_ip, su IP se mira
    nada más abrirla, antes del saludo y de mandar nada: si no es la de un equipo de la red, se cierra y
    DestinoNoPermitido."""
    tcp = socket.create_connection((destino.host, destino.puerto), timeout=espera)
    if destino.comprueba_ip:
        try:
            ip = _ip_del_par(tcp)
            que = no_es_de_un_equipo(ip)
        except (OSError, ValueError):
            tcp.close()
            raise DestinoNoPermitido('no se sabe a qué IP se ha conectado: no se le ha mandado nada') from None
        if que:
            tcp.close()
            raise DestinoNoPermitido(f'{_quien(destino, ip)} es una dirección {que}: ahí no se mandan las credenciales '
                                     'del perfil. No se le ha mandado nada')
    return tcp


def _huella_en(tcp, host):
    """La huella del certificado que presenta el equipo de una conexión TCP ya abierta ('' si no se puede leer): solo
    el saludo TLS, sin mandar nada y sin fiarse de él; la conexión se cierra."""
    try:
        with contexto_para_la_huella().wrap_socket(tcp, server_hostname=host) as tls:
            return huella_de(tls.getpeercert(binary_form=True) or b'')
    except (OSError, ValueError):
        return ''
    finally:
        tcp.close()


class _Conexion(http.client.HTTPSConnection):
    """Una conexión HTTPS que, con huella, la compara nada más acabar el saludo TLS: si no es esa (ni ninguna de las del
    perfil, si son varias), se cierra sin haber mandado nada (http.client conecta al mandar la petición, y si connect()
    falla no sale nada). Con Destino.comprueba_ip, antes del saludo mira la IP a la que se ha conectado (_conecta)."""

    def __init__(self, destino):
        # el contexto, por las huellas que se van a comparar: una huella que solo son espacios o saltos de línea no es
        # ninguna, y sin comparar nada no se puede dejar de comprobar la cadena
        huellas = huellas_de(destino.huella)
        contexto = contexto_para_la_huella() if huellas else contexto_con_cadena(destino.ca)
        super().__init__(destino.host, destino.puerto, timeout=destino.espera_ahora(), context=contexto)
        self._destino = destino
        self._huellas = huellas
        # la conexión TCP de http.client (HTTPConnection.connect), con su IP comprobada antes del saludo TLS
        self._create_connection = self._conecta

    def _conecta(self, _direccion, espera, _origen=None):
        """La conexión TCP (_abre). Con Destino.comprueba_ip y sin huella en el perfil, una IP pública no vale: para
        ella, cualquiera puede tener un certificado de una autoridad de confianza. Se cierra sin mandar nada (solo el
        saludo TLS para leer su huella) y CertificadoNoValido con la huella que presenta."""
        tcp = _abre(self._destino, espera)
        if not self._destino.comprueba_ip or self._huellas:
            return tcp
        try:
            ip = _ip_del_par(tcp)
        except (OSError, ValueError):
            tcp.close()
            raise DestinoNoPermitido('no se sabe a qué IP se ha conectado: no se le ha mandado nada') from None
        if not ip.is_global:
            return tcp
        huella = _huella_en(tcp, self.host)
        texto = (f'{_quien(self._destino, ip)} es una IP pública y el perfil no tiene la huella de su certificado: sin '
                 'huella, solo se lee en una IP de la red de dentro (para una pública, cualquiera puede tener un '
                 'certificado de una autoridad de confianza). No se le ha mandado nada')
        if huella:
            texto += (f'. La huella SHA-256 del certificado que presenta es {huella}: si es la suya (compárala con la '
                      'de su consola), cópiala en «Huella SHA-256 del certificado» del perfil (Editar)')
        raise CertificadoNoValido(texto, huella)

    def pon_destino(self, destino):
        """El mismo equipo con otro plazo (Sesion.con_plazo): también para el socket ya abierto, que esperaba con el de
        antes."""
        self._destino = destino
        self.timeout = destino.espera_ahora()
        if self.sock is not None:
            if isinstance(self.sock, _SocketConPlazo):
                self.sock.destino = destino
            if self.timeout > 0:
                self.sock.settimeout(self.timeout)

    def connect(self):
        super().connect()
        if isinstance(self.sock, _SocketConPlazo):
            self.sock.destino = self._destino
        if self._huellas:
            vista = huella_de(self.sock.getpeercert(binary_form=True) or b'')
            if not es_una_de(vista, self._huellas):
                self.close()
                cual = ('la huella del perfil' if len(self._huellas) == 1 else
                        f'ninguna de las {len(self._huellas)} huellas del perfil')
                raise CertificadoNoValido(
                    f'el certificado que presenta no es el de {cual} (presenta {vista}). No se le ha mandado nada. Si '
                    'el equipo ha cambiado de certificado (compruébalo en su consola), cambia su huella en el perfil '
                    f'(Editar); {self._destino.otro_del_perfil}; si no, alguien puede estar haciéndose pasar por '
                    'él', vista, otro=True)


def huella_presentada(destino):
    """La huella del certificado que presenta el equipo ('' si no se puede leer): solo el saludo TLS, sin mandar nada
    y sin fiarse de él para nada más que para decirla. Con Destino.comprueba_ip, solo de la IP de un equipo (_abre)."""
    try:
        tcp = _abre(destino, destino.espera)
    except (OSError, ValueError, ErrorHTTPS):
        return ''
    return _huella_en(tcp, destino.host)


def _no_comprobado(destino, error):
    """El error de un certificado que no se puede comprobar con la cadena del sistema, con la huella que presenta."""
    motivo = getattr(error, 'verify_message', '') or 'la cadena o el nombre no valen'
    huella = huella_presentada(destino)
    if not huella:
        return CertificadoNoValido(f'no se puede comprobar su certificado ({motivo}) y no se ha podido leer su huella. '
                                   'No se le ha mandado nada')
    return CertificadoNoValido(
        f'no se puede comprobar su certificado ({motivo}). No se le ha mandado nada. La huella SHA-256 del certificado '
        f'que presenta es {huella}: si es la del equipo (compárala con la que da su consola o el navegador desde un PC '
        'de la administración), cópiala en «Huella SHA-256 del certificado» del perfil (Editar) y solo se aceptará ese '
        'certificado', huella)


def _plural(n, texto):
    return f'{n} {texto}{"s" if n != 1 else ""}'


def _fuera_de_plazo(destino):
    return ErrorHTTPS(f'no ha acabado de responder en el plazo de su lectura ({destino.espera:g} s por intento): '
                      '¿responde muy despacio o algo lo corta por el camino?')


def _en_mb(n):
    return f'{n / (1024 * 1024):g} MB'


# lo que pasa cuando el equipo ha cerrado una conexión que ya había llevado peticiones (la cierra tras un rato sin
# usarla): se abre otra, una vez
CERRADA = (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, http.client.RemoteDisconnected,
           http.client.CannotSendRequest, http.client.ResponseNotReady, ssl.SSLEOFError, ssl.SSLZeroReturnError)
# lo que no responde (o corta a medias): se repite, con los reintentos del destino
SIN_RESPUESTA = (TimeoutError, ConnectionResetError, ConnectionAbortedError, http.client.RemoteDisconnected)


class Sesion:
    """
    Varias peticiones al mismo destino por la misma conexión HTTPS (keep-alive): pide() las manda de una en una. El
    certificado se comprueba al abrirla (y al abrir otra). maximo = los bytes de cada respuesta, como mucho (no más de
    MAXIMO). Se cierra con cierra() o al salir de un with.

    Lo que no responde se repite `reintentos` veces, dentro del plazo del destino si lo tiene; un certificado que no
    vale, nunca. Si el equipo ha cerrado la conexión de una petición anterior, la siguiente va por otra nueva sin
    contar como reintento (solo una vez seguida).
    """

    def __init__(self, destino, maximo=MAXIMO):
        self.destino = destino
        self.maximo = min(maximo, MAXIMO)
        self._conexion = None
        self._usada = False         # la conexión abierta ya ha llevado una petición: el equipo puede haberla cerrado

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.cierra()

    def cierra(self):
        if self._conexion is not None:
            self._conexion.close()
        self._conexion, self._usada = None, False

    def con_plazo(self, segundos):
        """Lo que se pida desde ahora, con otro plazo: de aquí a esos segundos (para cerrar lo abierto aunque se haya
        acabado el de la lectura: escaner/hipervisores/vcenter.py). También por la conexión que ya está abierta: su
        socket deja de esperar con el plazo de antes."""
        self.destino = self.destino.con_plazo(segundos)
        if self._conexion is not None:
            self._conexion.pon_destino(self.destino)

    def pide(self, metodo, ruta, cuerpo=None, cabeceras=None):
        """Manda una petición (un método de METODOS) a https://host:puerto/ruta con ese cuerpo y esas cabeceras (que
        nunca salen en un error) y devuelve (estado HTTP, cuerpo de la respuesta). ErrorHTTPS (o CertificadoNoValido)
        si no se puede."""
        if metodo not in METODOS:
            raise ErrorHTTPS(f'el método {metodo} no está entre los que la aplicación manda ({", ".join(METODOS)})')
        destino = self.destino
        intento, de_nuevo = 0, False
        while True:
            if destino.hasta is not None and destino.espera_ahora() <= 0:
                self.cierra()
                raise _fuera_de_plazo(destino)
            reusada = self._conexion is not None and self._usada
            if self._conexion is None:
                self._conexion, self._usada = _Conexion(destino), False
            try:
                return self._una(metodo, ruta, cuerpo, cabeceras)
            except ErrorHTTPS:
                self.cierra()
                raise
            except Exception as e:
                self.cierra()
                if reusada and not de_nuevo and isinstance(e, CERRADA):
                    de_nuevo = True             # la cerró el equipo: otra conexión, sin contar como reintento
                    continue
                if not isinstance(e, SIN_RESPUESTA):
                    error = _otro_error(destino, e)
                    if error is None:
                        raise
                    raise error from None
                if destino.hasta is not None and destino.espera_ahora() <= 0:
                    raise _fuera_de_plazo(destino) from None
                if intento < destino.reintentos:
                    intento += 1
                    continue
                raise _no_responde(destino) from None

    def _una(self, metodo, ruta, cuerpo, cabeceras):
        conexion = self._conexion
        conexion.request(metodo, ruta, body=cuerpo, headers=cabeceras or {})
        self._usada = True
        respuesta = conexion.getresponse()
        datos = respuesta.read(self.maximo + 1)
        if len(datos) > self.maximo:
            raise ErrorHTTPS(f'su respuesta pasa de {_en_mb(self.maximo)}: no se lee')
        if not respuesta.isclosed() or respuesta.will_close:
            # lo que no se ha leído entero, o lo que el equipo va a cerrar, no sirve para la siguiente
            self.cierra()
        return respuesta.status, datos


def _no_responde(destino):
    return ErrorHTTPS(
        f'no responde en {destino.espera:g} s ({_plural(destino.reintentos, "reintento")}): ¿la IP, el puerto '
        f'({destino.puerto}), que deje entrar HTTPS desde el servidor del inventario o un cortafuegos en medio?')


def _otro_error(destino, e):
    """El ErrorHTTPS de lo que no es que no responda (ni el plazo), sin lo que se manda; None si no es de la red ni de
    HTTP (un fallo de la aplicación: sale tal cual)."""
    if isinstance(e, ssl.SSLCertVerificationError):
        return _no_comprobado(destino, e)
    if isinstance(e, ssl.SSLError):
        return ErrorHTTPS(f'el saludo TLS no sale bien ({e.reason or e.__class__.__name__}): ¿es HTTPS ese puerto '
                          f'({destino.puerto})?')
    if isinstance(e, ConnectionRefusedError):
        return ErrorHTTPS(f'rechaza la conexión al puerto {destino.puerto}: ¿tiene HTTPS en esa interfaz (su perfil '
                          'de gestión)?')
    if isinstance(e, socket.gaierror):
        return ErrorHTTPS('no se encuentra: ¿el nombre o la IP?')
    if isinstance(e, http.client.HTTPException):
        return ErrorHTTPS(f'su respuesta no es HTTP válido ({e.__class__.__name__})')
    if isinstance(e, ValueError):       # una cabecera que http.client no deja mandar: su error la repite, no se dice
        return ErrorHTTPS('lo que se le iba a mandar no se puede mandar por HTTP')
    if isinstance(e, OSError):
        return ErrorHTTPS(f'no se llega desde el servidor ({e.strerror or e.__class__.__name__})')
    return None


def post(destino, ruta, cuerpo, cabeceras):
    """Manda un POST a https://host:puerto/ruta con ese cuerpo y esas cabeceras (que nunca salen en un error), por una
    conexión solo para él, y devuelve (estado HTTP, cuerpo de la respuesta). Como Sesion.pide."""
    with Sesion(destino) as sesion:
        return sesion.pide('POST', ruta, cuerpo, cabeceras)
