"""
Las peticiones HTTPS a la API de un equipo (hoy, la de los cortafuegos PAN-OS: api_panos.py), con su certificado
comprobado siempre antes de mandarle nada:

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
- TLS 1.2 como mínimo, sin proxy (http.client no lee HTTPS_PROXY) y, de la respuesta, MAXIMO bytes como mucho.
- Con plazo (Destino.hasta), una petición no pasa nunca de él, con sus reintentos: cada lectura o escritura del socket
  espera como mucho lo que quede (_SocketConPlazo), también con un equipo que responde a gotas.

Los errores (ErrorHTTPS) están en castellano y nunca llevan lo que se manda (las cabeceras ni el cuerpo).
"""
import hashlib
import hmac
import http.client
import re
import socket
import ssl
import time
from dataclasses import dataclass, replace

MAXIMO = 32 * 1024 * 1024       # bytes de una respuesta: la tabla ARP de un cortafuegos grande cabe de sobra
LARGO_HUELLA = 32               # bytes de SHA-256
NO_ES_HEX = re.compile(r'[^0-9a-f]')
MAS_HUELLAS = 20                # las huellas de un perfil, como mucho (una por cortafuegos)
SEPARA_HUELLAS = re.compile(r'[\r\n,;]+')


class ErrorHTTPS(Exception):
    """El equipo no responde, no deja conectar o su certificado no vale (el texto dice por qué)."""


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


def contexto_con_cadena():
    """El de sin huella: la cadena y el nombre (o la IP), contra las autoridades del sistema."""
    return _minimo(ssl.create_default_context())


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


class _Conexion(http.client.HTTPSConnection):
    """Una conexión HTTPS que, con huella, la compara nada más acabar el saludo TLS: si no es esa (ni ninguna de las del
    perfil, si son varias), se cierra sin haber mandado nada (http.client conecta al mandar la petición, y si connect()
    falla no sale nada)."""

    def __init__(self, destino):
        # el contexto, por las huellas que se van a comparar: una huella que solo son espacios o saltos de línea no es
        # ninguna, y sin comparar nada no se puede dejar de comprobar la cadena
        huellas = huellas_de(destino.huella)
        contexto = contexto_para_la_huella() if huellas else contexto_con_cadena()
        super().__init__(destino.host, destino.puerto, timeout=destino.espera_ahora(), context=contexto)
        self._destino = destino
        self._huellas = huellas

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
                    '(Editar); si es otro cortafuegos del perfil, añade la suya (una por línea) o dale su propio '
                    'perfil; si no, alguien puede estar haciéndose pasar por él', vista, otro=True)


def huella_presentada(destino):
    """La huella del certificado que presenta el equipo ('' si no se puede leer): solo el saludo TLS, sin mandar nada
    y sin fiarse de él para nada más que para decirla."""
    try:
        with socket.create_connection((destino.host, destino.puerto), timeout=destino.espera) as tcp:
            with contexto_para_la_huella().wrap_socket(tcp, server_hostname=destino.host) as tls:
                return huella_de(tls.getpeercert(binary_form=True) or b'')
    except (OSError, ValueError):
        return ''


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


def post(destino, ruta, cuerpo, cabeceras):
    """Manda un POST a https://host:puerto/ruta con ese cuerpo y esas cabeceras (que nunca salen en un error) y
    devuelve (estado HTTP, cuerpo de la respuesta). Lo que no responde se repite `reintentos` veces, dentro del plazo
    del destino si lo tiene; un certificado que no vale, nunca. ErrorHTTPS (o CertificadoNoValido) si no se puede."""
    for intento in range(destino.reintentos + 1):
        if destino.hasta is not None and destino.espera_ahora() <= 0:
            raise _fuera_de_plazo(destino)
        conexion = _Conexion(destino)
        try:
            conexion.request('POST', ruta, body=cuerpo, headers=cabeceras)
            respuesta = conexion.getresponse()
            datos = respuesta.read(MAXIMO + 1)
            if len(datos) > MAXIMO:
                raise ErrorHTTPS(f'su respuesta pasa de {MAXIMO // (1024 * 1024)} MB: no se lee')
            return respuesta.status, datos
        except ssl.SSLCertVerificationError as e:
            raise _no_comprobado(destino, e) from None
        except ssl.SSLError as e:
            raise ErrorHTTPS(f'el saludo TLS no sale bien ({e.reason or e.__class__.__name__}): ¿es HTTPS ese puerto '
                             f'({destino.puerto})?') from None
        except (TimeoutError, ConnectionResetError, ConnectionAbortedError, http.client.RemoteDisconnected):
            if destino.hasta is not None and destino.espera_ahora() <= 0:
                raise _fuera_de_plazo(destino) from None
            if intento < destino.reintentos:
                continue
            raise ErrorHTTPS(
                f'no responde en {destino.espera:g} s ({_plural(destino.reintentos, "reintento")}): ¿la IP, el puerto '
                f'({destino.puerto}), que deje entrar HTTPS desde el servidor del inventario o un cortafuegos en '
                'medio?') from None
        except ConnectionRefusedError:
            raise ErrorHTTPS(f'rechaza la conexión al puerto {destino.puerto}: ¿tiene HTTPS en esa interfaz (su perfil '
                             'de gestión)?') from None
        except socket.gaierror:
            raise ErrorHTTPS('no se encuentra: ¿el nombre o la IP?') from None
        except http.client.HTTPException as e:
            raise ErrorHTTPS(f'su respuesta no es HTTP válido ({e.__class__.__name__})') from None
        except ValueError:          # una cabecera que http.client no deja mandar: su error la repite, no se dice
            raise ErrorHTTPS('lo que se le iba a mandar no se puede mandar por HTTP') from None
        except OSError as e:
            raise ErrorHTTPS(f'no se llega desde el servidor ({e.strerror or e.__class__.__name__})') from None
        finally:
            conexion.close()
    raise ErrorHTTPS('no responde')     # (no se llega)
