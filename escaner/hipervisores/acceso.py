"""
Cómo se entra en la API de un hipervisor y lo que se fía de lo que devuelve.

- Acceso: el servidor (vCenter, o un nodo del clúster de Proxmox VE), su puerto, el usuario (el ID del token de
  Proxmox VE, o la cuenta de vCenter) y su secreto, en claro solo aquí: su repr no lo enseña, y ningún error lo lleva.
- ErrorHipervisor: lo que no ha ido bien, en castellano. Los de la configuración (un token o una contraseña que no
  valen, una cuenta sin permiso, un certificado que no se acepta...) llevan qué hay que corregir en ronda.py.
- json_de(): el JSON de una respuesta, estricto (UTF-8, sin NaN ni Infinity, sin claves repetidas, sin anidar sin
  fin) y con tope de tamaño (lo pone la sesión HTTPS: MAXIMO_RESPUESTA).
- texto(), numero(), mac(): lo que llega no se fía: un texto sin caracteres de control ni de formato (los que dan la
  vuelta a lo que se lee), con espacios sencillos y cortado; un número, solo si es un entero que cabe; una MAC, solo si
  lo es.
"""
import json
import re
import unicodedata
from dataclasses import dataclass

from .. import api_https
from ..api_panos import CERTIFICADO_OTRO, CERTIFICADO_SIN_COMPROBAR, clave_valida
from ..snmp import lectura as L

PROXMOX, VCENTER = 'proxmox', 'vcenter'         # descubrimiento.models.TipoPerfil
NOMBRES = {PROXMOX: 'Proxmox VE', VCENTER: 'vCenter'}
PUERTOS = {PROXMOX: 8006, VCENTER: 443}
ESPERA, REINTENTOS = 10, 1                      # los de un perfil nuevo de estos tipos
# una respuesta, como mucho: la lista de las virtuales de un clúster grande (unos cientos de bytes cada una) cabe de
# sobra, y lo que pase de aquí no es una respuesta normal de la API
MAXIMO_RESPUESTA = 8 * 1024 * 1024
LARGO_TEXTO = 200               # un nombre, el de un host, el sistema...
LARGO_ID = 100                  # el ID de una virtual (un número en Proxmox VE, un UUID en vCenter)
PROFUNDIDAD = 32                # lo más anidado que puede venir un JSON de estas API (las suyas no pasan de 5)
# lo que dice cuántos son, como mucho: más no es un clúster de verdad (y una respuesta así no se recorre entera)
MAS_HOSTS = 1000
MAS_VIRTUALES = 20000
MAS_TARJETAS = 64               # las tarjetas de red de una virtual
MAS_DISCOS = 256
# el ID de un token de Proxmox VE: usuario@reino!nombre (pveum: el usuario no lleva «@» ni «!»... el reino y el nombre
# del token, letras, cifras, «.», «-» y «_»). Va en la cabecera Authorization: nada de espacios, «=» ni «:»
TOKEN = re.compile(r'^[^\s@!=:,;"\\]{1,64}@[A-Za-z0-9][A-Za-z0-9._-]{0,31}![A-Za-z][A-Za-z0-9._-]{0,63}$')
# lo que no se deja en un texto: de control, de formato (las marcas que cambian el sentido de la escritura),
# sustitutos sueltos y de uso privado
SIN_ESTAS = frozenset({'Cc', 'Cf', 'Cs', 'Co'})


class ErrorHipervisor(Exception):
    """La API no responde, no deja entrar o devuelve otra cosa (el texto dice por qué, sin el secreto). huella = la del
    certificado que ha presentado, si no se ha aceptado (para enseñarla y que se pueda copiar); certificado, si no se ha
    aceptado: CERTIFICADO_OTRO o CERTIFICADO_SIN_COMPROBAR (como api_panos.ErrorAPI); corregir = lo que hay que
    corregir, si es de la configuración (no se arregla solo en la ronda siguiente)."""

    def __init__(self, texto, huella='', certificado='', corregir=''):
        super().__init__(texto)
        self.huella = huella
        self.certificado = certificado
        self.corregir = corregir


# lo que hay que corregir (la negrita de Lecturas SNMP): ronda.que_corregir
PERFIL = 'revisa el perfil de acceso del clúster (Editar)'
TOKEN_NO_VALE = 'revisa el ID del token y su secreto en el perfil (o crea otro token en Proxmox VE)'
CUENTA_NO_VALE = 'revisa el usuario y la contraseña del perfil (y que la cuenta no esté bloqueada en vCenter)'
SIN_PERMISO = {PROXMOX: 'dale al token el rol PVEAuditor en «/» (Datacenter → Permissions)',
               VCENTER: 'dale a la cuenta el rol «Read-only» en la raíz de vCenter, propagado a los hijos'}
CLUSTER_NO_ESTA = 'pon al clúster del inventario el nombre que tiene en vCenter'
CORREGIR_CERTIFICADO = {
    CERTIFICADO_OTRO: ('compara la huella que presenta con la de su consola y, solo si es la suya, cámbiala en el '
                       'perfil (Editar)'),
    CERTIFICADO_SIN_COMPROBAR: ('compara la huella que presenta con la de su consola y, solo si es la suya, cópiala en '
                                'el perfil (Editar)'),
}


def token_valido(texto):
    """¿Es el ID de un token de Proxmox VE (usuario@reino!nombre), que puede ir en la cabecera Authorization?"""
    return bool(TOKEN.fullmatch(texto or ''))


def usuario_valido(texto):
    """¿Puede ser la cuenta de vCenter? Sin «:» (separa el usuario de la contraseña en la autenticación HTTP básica),
    sin espacios ni caracteres que no se ven, y no muy larga."""
    return (bool(texto) and len(texto) <= 100 and texto.isprintable() and ':' not in texto
            and not any(c.isspace() for c in texto))


@dataclass(frozen=True)
class Acceso:
    """Cómo se entra en la API: el tipo (PROXMOX o VCENTER), el servidor y su puerto, el usuario (el ID del token, o la
    cuenta) y su secreto (el del token o la contraseña, en claro: recién descifrado del perfil), la huella SHA-256 del
    certificado ('' = la cadena del sistema), la espera de cada petición, los reintentos y el plazo de la lectura entera
    (segundos; 0 = sin plazo: solo la espera de cada petición)."""
    tipo: str
    servidor: str
    puerto: int = 0
    usuario: str = ''
    secreto: str = ''
    huella: str = ''
    espera: float = float(ESPERA)
    reintentos: int = REINTENTOS
    plazo: float = 0.0

    def __repr__(self):                 # que nunca salga el secreto en un error ni en un registro
        return (f'Acceso({NOMBRES.get(self.tipo, self.tipo)}, {self.servidor}:{self.puerto}, '
                f'huella={"sí" if self.huella else "no"})')

    __str__ = __repr__

    @property
    def nombre(self):
        """«Proxmox VE» o «vCenter»."""
        return NOMBRES.get(self.tipo, self.tipo)

    def comprueba(self):
        """ErrorHipervisor (de la configuración) si no vale para leer: sin servidor, sin usuario o sin secreto, o con
        algo que no puede ir en una cabecera HTTP."""
        if self.tipo not in NOMBRES:
            raise ErrorHipervisor(f'el tipo «{self.tipo}» no es el de la API de un hipervisor', corregir=PERFIL)
        if not self.servidor:
            raise ErrorHipervisor('falta el servidor de la API', corregir=PERFIL)
        try:
            if api_https.normaliza_servidor(self.servidor) != self.servidor:
                raise ValueError
        except ValueError:
            raise ErrorHipervisor('el servidor de la API no es un nombre ni una IP', corregir=PERFIL) from None
        if not self.usuario:
            raise ErrorHipervisor('falta el ' + ('ID del token' if self.tipo == PROXMOX else 'usuario'),
                                  corregir=PERFIL)
        if not self.secreto:
            raise ErrorHipervisor('falta ' + ('el secreto del token' if self.tipo == PROXMOX else 'la contraseña'),
                                  corregir=PERFIL)
        if self.tipo == PROXMOX:
            if not token_valido(self.usuario):
                raise ErrorHipervisor('el ID del token no es usuario@reino!nombre', corregir=PERFIL)
            if not clave_valida(self.secreto):      # como la clave de API de PAN-OS: ASCII visible, sin espacios
                raise ErrorHipervisor('el secreto del token tiene espacios u otros caracteres que no van en él: '
                                      'escríbelo otra vez', corregir=PERFIL)
        elif not usuario_valido(self.usuario):
            raise ErrorHipervisor('el usuario no puede ir en la autenticación de vCenter (lleva «:», espacios u otros '
                                  'caracteres que no se ven)', corregir=PERFIL)
        elif not self.secreto.isprintable():
            raise ErrorHipervisor('la contraseña lleva saltos de línea u otros caracteres que no se ven: escríbela '
                                  'otra vez', corregir=PERFIL)

    def destino(self):
        """El api_https.Destino de la API, con el plazo de la lectura entera (empieza a contar ahora)."""
        otro = ('si vCenter (o el nodo de Proxmox VE) ha cambiado de certificado, la de ahora es la que vale: solo se '
                'guarda una por perfil de hipervisor salvo que añadas otra (una por línea)')
        # el servidor puede ser un nombre: la IP a la que lleva el DNS se mira antes de mandarle nada (una del propio
        # servidor o de enlace local no vale, y una pública solo con huella)
        return api_https.Destino(host=self.servidor, puerto=self.puerto or PUERTOS[self.tipo], huella=self.huella,
                                 espera=self.espera, reintentos=self.reintentos, otro_del_perfil=otro,
                                 comprueba_ip=True).con_plazo(self.plazo)


def de_https(error, secretos=()):
    """El ErrorHipervisor de un api_https.ErrorHTTPS (con la huella y el tipo de problema del certificado, si es eso),
    sin los secretos. El servidor que lleva a una IP que no es de un equipo (api_https.DestinoNoPermitido) es de la
    configuración: el perfil."""
    texto = str(error)
    for secreto in secretos:
        if secreto:
            texto = texto.replace(secreto, '…')
    if isinstance(error, api_https.DestinoNoPermitido):
        return ErrorHipervisor(texto, corregir=PERFIL)
    if isinstance(error, api_https.CertificadoNoValido):
        certificado = CERTIFICADO_OTRO if error.otro else CERTIFICADO_SIN_COMPROBAR
        return ErrorHipervisor(texto, huella=error.huella, certificado=certificado,
                               corregir=CORREGIR_CERTIFICADO[certificado])
    return ErrorHipervisor(texto)


# ---------------------------------------------------------------------------------------------------- lo que llega
def _sin_repetir(pares):
    """Un objeto JSON, sin claves repetidas (con dos, ¿cuál vale?)."""
    objeto = {}
    for clave, valor in pares:
        if clave in objeto:
            raise ValueError('una clave repetida')
        objeto[clave] = valor
    return objeto


def _no_vale(constante):
    raise ValueError(f'{constante} no es JSON')


def _profundidad(valor):
    """ValueError si el JSON ya leído está más anidado que PROFUNDIDAD (sin recursión: una lista de lo pendiente)."""
    pendientes = [(valor, 0)]
    while pendientes:
        valor, n = pendientes.pop()
        if n > PROFUNDIDAD:
            raise ValueError('demasiado anidado')
        if isinstance(valor, dict):
            pendientes.extend((v, n + 1) for v in valor.values())
        elif isinstance(valor, list):
            pendientes.extend((v, n + 1) for v in valor)


def json_de(datos, donde=''):
    """El JSON de una respuesta (bytes), estricto: UTF-8 (sin BOM), sin NaN ni Infinity, sin claves repetidas y no
    más anidado que PROFUNDIDAD. ErrorHipervisor si no lo es (sin repetir lo que llega)."""
    try:
        texto = bytes(datos).decode('utf-8')
        if texto.startswith('\ufeff'):
            raise ValueError('con BOM')
        valor = json.loads(texto, object_pairs_hook=_sin_repetir, parse_constant=_no_vale)
        _profundidad(valor)
    except (ValueError, RecursionError, TypeError):
        raise ErrorHipervisor(f'su respuesta{f" a {donde}" if donde else ""} no es JSON válido: ¿es la API de un '
                              'hipervisor ese servidor y ese puerto?') from None
    return valor


def texto(valor, largo=LARGO_TEXTO):
    """El texto de un valor de la API, si es un texto (o un número): sin caracteres de control ni de formato, con los
    espacios de seguido en uno y cortado a `largo`. '' si no es un texto."""
    if isinstance(valor, bool) or not isinstance(valor, (str, int)):
        return ''
    limpio = ''.join(c if unicodedata.category(c) not in SIN_ESTAS else ' ' for c in str(valor)[:largo * 4])
    return ' '.join(limpio.split())[:largo].strip()


def numero(valor, minimo=0, maximo=2 ** 63 - 1):
    """El entero de un valor de la API (un entero, un real sin decimales o un texto de cifras) entre minimo y maximo;
    None si no lo es."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, float):
        if not valor.is_integer():
            return None
        valor = int(valor)
    return L.entero(valor, minimo, maximo)


def mac(valor):
    """La MAC (en minúsculas, con dos puntos) de un texto de la API; '' si no es una MAC o es la de todo ceros."""
    if not isinstance(valor, str) or len(valor) > 40:
        return ''
    return L.mac(valor)


def lista(valor, maximo, que):
    """La lista de la API, con `maximo` elementos como mucho (ErrorHipervisor si son más: no es un clúster de verdad o
    algo va mal), o ErrorHipervisor si no es una lista."""
    if not isinstance(valor, list):
        raise ErrorHipervisor(f'su respuesta con {que} no es una lista: ¿es la API de un hipervisor?')
    if len(valor) > maximo:
        raise ErrorHipervisor(f'dice que hay {len(valor)} {que}, y más de {maximo} no se leen')
    return valor
