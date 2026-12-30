"""
La lectura de la gestión remota de un servidor (su iDRAC, su iLO, su XCC, su BMC) por Redfish, con un usuario de solo
lectura (un perfil de acceso de Redfish), para saber de qué máquina del inventario es: el nº de serie, el SKU (en Dell,
la etiqueta de servicio), el modelo, el fabricante, el nombre y el UUID de su servidor y las MACs de sus tarjetas de
red; y de la propia gestión remota, su firmware, su modelo, su MAC y su nombre. Con eso la asocia a su máquina
descubrimiento/gestion.py. La lanza solo el contenedor lecturas (ronda_redfish.py): las credenciales no salen de él.

- Solo GET, y solo a rutas de Redfish (RUTA: /redfish/v1/…). Sin sesiones de Redfish (no se abre ninguna, así que
  nada se queda abierto en la gestión remota): la autenticación HTTP básica va en cada petición. Se pide la raíz del
  servicio, la colección de sistemas (/redfish/v1/Systems) y cada uno de ellos con sus EthernetInterfaces, y la de
  gestores (/redfish/v1/Managers) con cada uno y sus EthernetInterfaces.
- Por api_https.py, al destino que confirmó una persona: su IP y su puerto, y solo si presenta el certificado de la
  huella que se confirmó (se compara justo después del saludo TLS, antes de mandar nada); TLS 1.2 como mínimo (con una
  que solo habla TLS de antes no hay saludo y no se le manda nada: ANTIGUO); solo a la IP de un equipo de la red
  (comprueba_ip). Una redirección no se sigue (es un error).
- Los enlaces (@odata.id) solo se siguen si son una ruta de RUTA: una URL entera («https://…», «//otro/…»), con «..»,
  «%», «?» o «#» no se sigue. La conexión es siempre la del destino: un enlace nunca lleva a otro equipo.
- Con topes: MAXIMO_RESPUESTA bytes por respuesta, MAS_MIEMBROS miembros seguidos en toda la lectura (sistemas,
  gestores y tarjetas), MAS_PETICIONES peticiones y PLAZO segundos para todo; el JSON, estricto y no muy anidado (el de
  hipervisores/acceso.py).
- Un 401 o un 403: las credenciales no valen (ErrorRedfish.credenciales). Se para ahí, sin ninguna otra petición, y
  quien la lanza no la vuelve a lanzar sola (ronda_redfish.py): así no se bloquea la cuenta.
- Lo que dice se guarda limpio (hipervisores/acceso.texto y mac): sin caracteres de control y recortado.
Los errores (ErrorRedfish) están en castellano y nunca llevan el usuario ni la contraseña: las cabeceras no salen en
los de api_https, y el repr del Acceso no enseña la contraseña.
"""
import base64
import re
from dataclasses import asdict, dataclass, field

from . import api_https
from .hipervisores import acceso as A

RAIZ = '/redfish/v1/'
# una ruta de Redfish: /redfish/v1 y sus segmentos, de letras, cifras y «._~-» (sin «%», «?», «#» ni «//»)
RUTA = re.compile(r'^/redfish/v1(?:/[A-Za-z0-9_.~-]{1,100})*/?$')
LARGO_RUTA = 300
MAXIMO_RESPUESTA = 1024 * 1024  # bytes de una respuesta: la de un sistema entero no pasa de unas decenas de KB
MAS_MIEMBROS = 64               # miembros de las colecciones que se siguen, en toda la lectura
MAS_PETICIONES = 160            # peticiones de una lectura: la raíz, las colecciones y los miembros, con margen
PLAZO = 120                     # segundos para la lectura entera de una gestión remota
LARGO_SERIE = 100               # el de Maquina.num_serie
LARGO_NOMBRE = 253
CABECERAS = {'Accept': 'application/json'}
# lo que hay que corregir en cada aviso de configuración
PERFIL = 'revisa el usuario y la contraseña del perfil de Redfish (Editar), y que la cuenta exista y no esté bloqueada'
CONFIRMAR = 'vuelve a confirmar su destino en su ficha («Apps encontradas»), si el certificado es el suyo'
# lo que dice api_https de un saludo TLS que no sale (con una que solo habla TLS 1.0 o 1.1, por ejemplo)
SALUDO = 'el saludo TLS no sale bien'
ANTIGUO = ('no hay saludo TLS 1.2 o más nuevo: si solo habla TLS de antes (1.0 o 1.1), no se le manda nada (sus '
           'credenciales irían con un cifrado que ya no protege). Actualiza su firmware o activa TLS 1.2 en ella')
CREDENCIALES = ('credenciales no válidas: rechaza el usuario y la contraseña del perfil ({estado}). No se vuelve a '
                'probar sola hasta que cambie el perfil o se pida «Leer ahora»')


class ErrorRedfish(Exception):
    """Lo que no ha ido bien, en castellano. credenciales: rechaza el usuario o la contraseña (401 o 403); corregir: qué
    hay que corregir, si es de la configuración (el perfil, el destino); huella: la del certificado que presenta, si no
    es el confirmado."""

    def __init__(self, texto, credenciales=False, corregir='', huella=''):
        super().__init__(texto)
        self.credenciales = credenciales
        self.corregir = corregir
        self.huella = huella


@dataclass(frozen=True)
class Acceso:
    """El usuario de solo lectura y su contraseña (en claro: recién descifrada del perfil, en el contenedor lecturas),
    el puerto, la espera de cada petición y los reintentos de lo que no responde."""
    usuario: str
    contrasena: str = field(default='', repr=False)
    puerto: int = 443
    espera: float = 10.0
    reintentos: int = 1

    def __repr__(self):                 # que nunca salga la contraseña en un error ni en un registro
        return f'Acceso(Redfish, usuario {self.usuario}, puerto {self.puerto})'

    __str__ = __repr__

    def comprueba(self):
        """ErrorRedfish (de la configuración) si no vale para leer: sin usuario o sin contraseña, o con algo que no
        puede ir en la autenticación HTTP básica."""
        if not self.usuario:
            raise ErrorRedfish('falta el usuario del perfil', corregir=PERFIL)
        if not A.usuario_valido(self.usuario):
            raise ErrorRedfish('el usuario no puede ir en la autenticación HTTP básica (lleva «:», espacios u otros '
                               'caracteres que no se ven)', corregir=PERFIL)
        if not self.contrasena:
            raise ErrorRedfish('falta la contraseña del perfil', corregir=PERFIL)
        if not self.contrasena.isprintable():
            raise ErrorRedfish('la contraseña lleva saltos de línea u otros caracteres que no se ven: escríbela otra '
                               'vez', corregir=PERFIL)

    def autorizacion(self):
        """La cabecera Authorization de la autenticación HTTP básica."""
        par = f'{self.usuario}:{self.contrasena}'.encode('utf-8')
        return f'Basic {base64.b64encode(par).decode("ascii")}'


# ---------------------------------------------------------------------------------------------------- lo que se lee
@dataclass
class Sistema:
    """Un ComputerSystem: el servidor."""
    ruta: str
    num_serie: str = ''
    sku: str = ''
    modelo: str = ''
    fabricante: str = ''
    nombre: str = ''                # su HostName
    uuid: str = ''
    macs: list = field(default_factory=list)


@dataclass
class Gestor:
    """Un Manager: la propia gestión remota."""
    ruta: str
    firmware: str = ''
    modelo: str = ''
    nombre: str = ''                # el HostName (o el FQDN) de su tarjeta
    macs: list = field(default_factory=list)


@dataclass
class Lectura:
    version: str = ''               # RedfishVersion
    producto: str = ''              # Product
    fabricante: str = ''            # Vendor
    sistemas: list = field(default_factory=list)
    gestores: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    peticiones: int = 0

    def como_json(self):
        """Lo que se guarda (GestionRedfish.leido): todo, con las MACs de los sistemas sin las de los gestores."""
        de_gestores = {m for g in self.gestores for m in g.macs}
        sistemas = []
        for s in self.sistemas:
            datos = asdict(s)
            datos['macs'] = [m for m in s.macs if m not in de_gestores]
            sistemas.append(datos)
        return {'version': self.version, 'producto': self.producto, 'fabricante': self.fabricante,
                'sistemas': sistemas, 'gestores': [asdict(g) for g in self.gestores], 'avisos': list(self.avisos),
                'peticiones': self.peticiones}


def ruta_de(valor):
    """La ruta de un enlace (el @odata.id de un objeto o el propio texto) si se sigue: una de RUTA, sin «.» ni «..» de
    segmento. '' si no."""
    if isinstance(valor, dict):
        valor = valor.get('@odata.id')
    if not isinstance(valor, str) or len(valor) > LARGO_RUTA or not RUTA.fullmatch(valor):
        return ''
    if any(parte in ('.', '..') for parte in valor.split('/')):
        return ''
    return valor


def mac(valor):
    """La MAC de un texto de Redfish ('' si no lo es, si es la de todo ceros o si es de multidifusión)."""
    m = A.mac(valor)
    if not m or int(m[:2], 16) & 1:
        return ''
    return m


def _json(datos, ruta):
    try:
        valor = A.json_de(datos, ruta)
    except A.ErrorHipervisor:
        raise ErrorRedfish(f'su respuesta a {ruta} no es JSON válido: ¿es Redfish ese puerto?') from None
    if not isinstance(valor, dict):
        raise ErrorRedfish(f'su respuesta a {ruta} no es un objeto de Redfish')
    return valor


class Cliente:
    """Las peticiones GET de una lectura, por una sola conexión HTTPS (api_https.Sesion) al destino confirmado, con la
    autenticación básica en cada una y los topes de la lectura."""

    def __init__(self, acceso, host, huella, plazo=PLAZO):
        destino = api_https.Destino(host=host, puerto=acceso.puerto, huella=huella, espera=acceso.espera,
                                    reintentos=acceso.reintentos, comprueba_ip=True,
                                    otro_del_perfil='si es el suyo, vuelve a confirmar su destino en su ficha')
        self.sesion = api_https.Sesion(destino.con_plazo(plazo), maximo=MAXIMO_RESPUESTA)
        self._cabeceras = {**CABECERAS, 'Authorization': acceso.autorizacion()}
        self.peticiones = 0
        self.miembros = 0
        self.avisos = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sesion.cierra()

    def get(self, ruta):
        """El objeto de esa ruta (una de RUTA), o None si no está (404). ErrorRedfish si no se puede."""
        if not ruta_de(ruta):
            raise ErrorRedfish(f'«{ruta[:100]}» no es una ruta de Redfish: no se pide')
        if self.peticiones >= MAS_PETICIONES:
            raise ErrorRedfish(f'pasa de {MAS_PETICIONES} peticiones: se para ahí')
        self.peticiones += 1
        try:
            estado, cuerpo = self.sesion.pide('GET', ruta, cabeceras=self._cabeceras)
        except api_https.CertificadoNoValido as e:
            if e.otro:
                raise ErrorRedfish(
                    f'el certificado que presenta no es el que se confirmó (presenta {e.huella}). No se le ha mandado '
                    'nada. Si ha cambiado de certificado (compruébalo en su consola o en el navegador), vuelve a '
                    'confirmar su destino en su ficha; si no, alguien puede estar haciéndose pasar por ella',
                    corregir=CONFIRMAR, huella=e.huella) from None
            raise ErrorRedfish(f'{e}', corregir=CONFIRMAR, huella=e.huella) from None
        except api_https.DestinoNoPermitido as e:
            raise ErrorRedfish(f'{e}', corregir=CONFIRMAR) from None
        except api_https.ErrorHTTPS as e:
            if str(e).startswith(SALUDO):
                raise ErrorRedfish(ANTIGUO, corregir='activa TLS 1.2 (o más nuevo) en su gestión remota') from None
            raise ErrorRedfish(f'{e}') from None
        if estado in (401, 403):
            raise ErrorRedfish(CREDENCIALES.format(estado=estado), credenciales=True, corregir=PERFIL)
        if estado == 404:
            return None
        if 300 <= estado < 400:
            raise ErrorRedfish(f'responde con una redirección ({estado}) a {ruta}: no se sigue')
        if estado != 200:
            raise ErrorRedfish(f'responde {estado} a {ruta}')
        return _json(cuerpo, ruta)

    def coleccion(self, ruta, que):
        """Las rutas de los miembros de una colección (las que se siguen: ruta_de), con el tope de MAS_MIEMBROS en toda
        la lectura; lo que no se sigue, en los avisos."""
        if not ruta:
            return []
        datos = self.get(ruta)
        if datos is None:
            return []
        miembros = datos.get('Members')
        if not isinstance(miembros, list):
            self.avisos.append(f'{que}: su colección no trae la lista de sus miembros')
            return []
        rutas = [ruta_de(m) for m in miembros]
        if not all(rutas):
            self.avisos.append(f'{que}: {sum(1 for r in rutas if not r)} enlaces que no son rutas de Redfish de la '
                               'misma gestión remota, que no se siguen')
        rutas = [r for r in dict.fromkeys(rutas) if r]
        queda = MAS_MIEMBROS - self.miembros
        if len(rutas) > queda:
            self.avisos.append(f'{que}: {len(rutas)} miembros y solo se siguen {max(queda, 0)} (como mucho '
                               f'{MAS_MIEMBROS} en cada lectura)')
            rutas = rutas[:max(queda, 0)]
        if datos.get('Members@odata.nextLink'):
            self.avisos.append(f'{que}: tiene más páginas, que no se leen')
        self.miembros += len(rutas)
        return rutas

    def macs(self, objeto, que):
        """Las MACs de las EthernetInterfaces de un sistema o un gestor, y el nombre que dicen (HostName o FQDN)."""
        macs, nombre = [], ''
        for ruta in self.coleccion(ruta_de(objeto.get('EthernetInterfaces')), que):
            tarjeta = self.get(ruta)
            if tarjeta is None:
                continue
            for clave in ('MACAddress', 'PermanentMACAddress'):
                m = mac(tarjeta.get(clave))
                if m and m not in macs:
                    macs.append(m)
            nombre = nombre or A.texto(tarjeta.get('HostName'), LARGO_NOMBRE) or A.texto(tarjeta.get('FQDN'),
                                                                                       LARGO_NOMBRE)
        return macs, nombre


def lee(acceso, host, huella, plazo=PLAZO):
    """La Lectura de la gestión remota en host (su IP) y el puerto del acceso, si presenta el certificado de esa huella
    (la confirmada: sin ella no se conecta). ErrorRedfish si no se puede."""
    acceso.comprueba()
    if not api_https.huellas_de(huella):
        raise ErrorRedfish('su destino no está confirmado con la huella de su certificado: no se le manda nada',
                           corregir=CONFIRMAR)
    with Cliente(acceso, host, huella, plazo=plazo) as c:
        raiz = c.get(RAIZ)
        if raiz is None:
            raise ErrorRedfish(f'no tiene {RAIZ}: ¿tiene Redfish (y activado) esa gestión remota?')
        lectura = Lectura(version=A.texto(raiz.get('RedfishVersion'), 20), producto=A.texto(raiz.get('Product')),
                          fabricante=A.texto(raiz.get('Vendor')))
        for ruta in c.coleccion(ruta_de(raiz.get('Systems')), 'Sistemas'):
            datos = c.get(ruta)
            if datos is None:
                continue
            sistema = Sistema(ruta=ruta, num_serie=A.texto(datos.get('SerialNumber'), LARGO_SERIE),
                              sku=A.texto(datos.get('SKU'), LARGO_SERIE), modelo=A.texto(datos.get('Model'), 100),
                              fabricante=A.texto(datos.get('Manufacturer'), 100),
                              nombre=A.texto(datos.get('HostName'), LARGO_NOMBRE),
                              uuid=A.texto(datos.get('UUID'), 64))
            sistema.macs, _ = c.macs(datos, f'Tarjetas de {ruta}')
            lectura.sistemas.append(sistema)
        for ruta in c.coleccion(ruta_de(raiz.get('Managers')), 'Gestores'):
            datos = c.get(ruta)
            if datos is None:
                continue
            gestor = Gestor(ruta=ruta, firmware=A.texto(datos.get('FirmwareVersion'), 100),
                            modelo=A.texto(datos.get('Model'), 100))
            gestor.macs, gestor.nombre = c.macs(datos, f'Tarjetas de {ruta}')
            lectura.gestores.append(gestor)
        if not lectura.sistemas:
            c.avisos.append('no da ningún sistema: ¿tiene el usuario permiso para leerlos (el rol ReadOnly)?')
        lectura.avisos = c.avisos
        lectura.peticiones = c.peticiones
    return lectura
