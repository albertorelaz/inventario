"""
El acceso SNMP a un equipo: solo GET, GETNEXT y GETBULK (la aplicación nunca escribe en los equipos). Devuelve
valores de Python sin tipos de pysnmp: textos y MACs como bytes (los traduce lectura.py), números como int, OIDs
como texto.

Una Fuente es cualquier cosa con get() y walk(): el Cliente de verdad o, en las pruebas, una tabla fija.
"""
import asyncio
from contextlib import contextmanager
from dataclasses import dataclass

from pyasn1.error import PyAsn1Error
from pysnmp.error import PySnmpError
from pysnmp.proto import errind

# protocolos de SNMP v3, por el nombre con el que se eligen
AUTH = ('MD5', 'SHA', 'SHA224', 'SHA256', 'SHA384', 'SHA512')
PRIV = ('DES', '3DES', 'AES', 'AES192', 'AES256')
CLAVE_MINIMA = 8                        # RFC 3414: las de menos no las acepta ni pysnmp ni el equipo


class ErrorSNMP(Exception):
    """El equipo no responde, rechaza las credenciales o devuelve un error."""


# los errores de pysnmp, en cristiano: por el texto de cada uno, el de sus propios objetos (pysnmp.proto.errind), que
# es lo que llega (los informes del equipo, como usmStatsDecryptionErrors, también llegan así)
NO_RESPONDE = 'no responde: ¿la IP, el puerto, la comunidad o un firewall?'
ERRORES = {
    str(errind.requestTimedOut): NO_RESPONDE,
    str(errind.wrongDigest): 'la clave de autenticación no es esa',
    str(errind.unknownUserName): 'el equipo no conoce ese usuario',
    str(errind.unsupportedSecurityLevel): 'el equipo no admite ese nivel de seguridad (autenticación y cifrado)',
    str(errind.decryptionError): 'la clave de cifrado no es esa',
    str(errind.encryptionError): 'falta la librería de cifrado (cryptography)',
}
# los de unas credenciales de SNMP v3 que el equipo no acepta: de la configuración (del perfil o del equipo), no de la
# red; hasta que se corrijan, cada ronda da lo mismo (ronda.de_configuracion). En v2c, una comunidad que no vale no da
# error, el equipo no responde. Con lo que hay que corregir de cada uno (ronda.que_corregir, en Lecturas SNMP)
CORREGIR = {
    ERRORES[str(errind.wrongDigest)]: 'revisa la clave de autenticación del perfil',
    ERRORES[str(errind.unknownUserName)]: 'revisa el usuario de SNMP v3 del perfil (y que el equipo lo tenga)',
    ERRORES[str(errind.unsupportedSecurityLevel)]: ('revisa el nivel de seguridad del perfil (autenticación y '
                                                    'cifrado) y el del usuario en el equipo'),
    ERRORES[str(errind.decryptionError)]: 'revisa la clave de cifrado del perfil',
}
DE_CREDENCIALES = frozenset(CORREGIR)
NO_ACEPTA = 'pysnmp no acepta estas credenciales o esta consulta (sin más detalle: el suyo puede llevar la clave)'


@contextmanager
def _sin_detalle(mensaje):
    """Las excepciones de pysnmp y pyasn1 llevan dentro el valor que rechazan, que puede ser una clave: se cambian
    por un ErrorSNMP sin la original (ni en el mensaje ni encadenada en la traza)."""
    try:
        yield
    except (PySnmpError, PyAsn1Error):
        raise ErrorSNMP(mensaje) from None


@dataclass(frozen=True)
class Credenciales:
    version: str = '2c'                 # '2c' o '3'
    comunidad: str = ''
    usuario: str = ''
    auth: str = ''                      # uno de AUTH; vacío = sin autenticación
    auth_clave: str = ''
    priv: str = ''                      # uno de PRIV; vacío = sin cifrado
    priv_clave: str = ''
    puerto: int = 161
    espera: float = 2.0                 # segundos por intento
    reintentos: int = 1

    def __repr__(self):                 # que nunca salgan las claves en un error ni en un registro
        return f'Credenciales(SNMP v{self.version}, usuario={self.usuario!r})'

    __str__ = __repr__

    def comprueba(self):
        """ErrorSNMP si no valen. Antes de llamar a pysnmp: sus errores con estas cosas repiten la clave."""
        if self.version not in ('2c', '3'):
            raise ErrorSNMP(f'versión de SNMP desconocida: {self.version}')
        if self.version == '2c':
            if not self.comunidad:
                raise ErrorSNMP('falta la comunidad')
            return
        if not self.usuario:
            raise ErrorSNMP('en SNMP v3 hace falta el usuario')
        if self.auth not in ('', *AUTH) or self.priv not in ('', *PRIV):
            raise ErrorSNMP(f'protocolo desconocido: autenticación de {", ".join(AUTH)} y cifrado de '
                            f'{", ".join(PRIV)}')
        if self.priv and not self.auth:
            raise ErrorSNMP('en SNMP v3 no hay cifrado sin autenticación')
        for protocolo, clave, que in ((self.auth, self.auth_clave, 'autenticación'),
                                      (self.priv, self.priv_clave, 'cifrado')):
            if protocolo and len(clave) < CLAVE_MINIMA:
                raise ErrorSNMP(f'la clave de {que} tiene que tener al menos {CLAVE_MINIMA} caracteres')


def _oid(texto):
    return tuple(int(x) for x in texto.strip('.').split('.'))


def _valor(v):
    """De un valor de pysnmp a uno de Python (None si es noSuchObject, noSuchInstance o endOfMibView)."""
    nombre = v.__class__.__name__
    if nombre in ('NoSuchObject', 'NoSuchInstance', 'EndOfMibView', 'Null'):
        return None
    if nombre in ('OctetString', 'Opaque', 'Bits'):
        return bytes(v)
    if nombre == 'IpAddress':
        return '.'.join(str(b) for b in bytes(v))
    if nombre == 'ObjectIdentifier' or nombre == 'ObjectName':
        return str(v)
    try:
        return int(v)
    except (TypeError, ValueError):
        return v.prettyPrint()


class Cliente:
    """Lee un equipo. contexto = la VLAN para la tabla de MACs de los switches que la separan por VLAN (en v2c va
    como comunidad@vlan; en v3, como el contexto vlan-N)."""

    REPETICIONES = 25

    def __init__(self, host, credenciales, contexto=None):
        credenciales.comprueba()
        self.host, self.credenciales, self.contexto = host, credenciales, contexto
        self._motor = None
        self._destino = None

    def en_vlan(self, vlan):
        otro = Cliente(self.host, self.credenciales, contexto=vlan)
        otro._motor = self._motor
        return otro

    # ------------------------------------------------------------------ pysnmp
    def _autenticacion(self):
        import pysnmp.hlapi.v3arch.asyncio as h
        c = self.credenciales
        if c.version == '2c':
            comunidad = c.comunidad + (f'@{self.contexto}' if self.contexto is not None else '')
            return h.CommunityData(comunidad, mpModel=1)
        auth = {'': h.usmNoAuthProtocol, 'MD5': h.usmHMACMD5AuthProtocol, 'SHA': h.usmHMACSHAAuthProtocol,
                'SHA224': h.usmHMAC128SHA224AuthProtocol, 'SHA256': h.usmHMAC192SHA256AuthProtocol,
                'SHA384': h.usmHMAC256SHA384AuthProtocol, 'SHA512': h.usmHMAC384SHA512AuthProtocol}[c.auth]
        priv = {'': h.usmNoPrivProtocol, 'DES': h.usmDESPrivProtocol, '3DES': h.usm3DESEDEPrivProtocol,
                'AES': h.usmAesCfb128Protocol, 'AES192': h.usmAesCfb192Protocol,
                'AES256': h.usmAesCfb256Protocol}[c.priv]
        return h.UsmUserData(c.usuario, authKey=c.auth_clave or None, privKey=c.priv_clave or None,
                             authProtocol=auth, privProtocol=priv)

    def _contexto(self):
        import pysnmp.hlapi.v3arch.asyncio as h
        if self.credenciales.version == '3' and self.contexto is not None:
            return h.ContextData(contextName=f'vlan-{self.contexto}'.encode())
        return h.ContextData()

    async def _preparado(self):
        import pysnmp.hlapi.v3arch.asyncio as h
        if self._motor is None:
            self._motor = h.SnmpEngine()
        if self._destino is None:
            c = self.credenciales
            with _sin_detalle('no se encuentra: ¿el nombre o la IP?'):
                self._destino = await h.UdpTransportTarget.create((self.host, c.puerto), timeout=c.espera,
                                                                  retries=c.reintentos)
        return self._motor, self._destino

    @staticmethod
    def _comprueba(error, estado, indice):
        if error:
            raise ErrorSNMP(ERRORES.get(str(error), str(error)))
        if estado and int(estado):
            raise ErrorSNMP(f'el equipo responde con error {estado.prettyPrint()} (posición {indice})')

    async def get(self, *oids):
        """{oid: valor} de los que existen."""
        import pysnmp.hlapi.v3arch.asyncio as h
        motor, destino = await self._preparado()
        with _sin_detalle(NO_ACEPTA):
            error, estado, indice, filas = await h.get_cmd(
                motor, self._autenticacion(), destino, self._contexto(),
                *[h.ObjectType(h.ObjectIdentity(o)) for o in oids], lookupMib=False)
        self._comprueba(error, estado, indice)
        salida = {}
        for nombre, valor in filas:
            v = _valor(valor)
            if v is not None:
                salida[str(nombre)] = v
        return salida

    async def walk(self, oid):
        """{índice (tupla de enteros, lo que va detrás de oid): valor} de toda la columna o tabla.

        Cada petición empieza en el último OID de la respuesta anterior: una respuesta que no acaba más allá (el mismo
        OID que se pide, o uno de antes) haría pedir lo mismo sin fin, y pysnmp no lo mira (bulk_walk_cmd nunca da
        OidNotIncreasing). Es un ErrorSNMP, «el equipo da un OID que no avanza»: la lectura acaba enseguida, no al
        LIMITE de la ronda (ni nunca, en manage.py snmp). Una fila repetida en una respuesta que avanza (un FortiGate
        con un snmp-index repetido), no. Un noSuchName (en SNMP v1, «no hay nada detrás») acaba la tabla, como en
        pysnmp, que lo esconde dando otra vez la respuesta anterior (la misma lista) o, en la primera petición, la
        propia petición (el OID de la tabla, sin valor: ninguna fila). A media tabla, un GETNEXT desde la última fila
        dice si de verdad no hay más: si sigue en la tabla, el equipo la ha cortado (en v2c y v3 un GETBULK no da
        noSuchName), y es un ErrorSNMP, no media tabla sin avisar (en ifStackTable, un puerto de debajo que no es)."""
        import pysnmp.hlapi.v3arch.asyncio as h
        motor, destino = await self._preparado()
        base = _oid(oid)
        salida, hasta, anterior = {}, base, None
        with _sin_detalle(NO_ACEPTA):
            async for error, estado, indice, filas in h.bulk_walk_cmd(
                    motor, self._autenticacion(), destino, self._contexto(), 0, self.REPETICIONES,
                    h.ObjectType(h.ObjectIdentity(oid)), lexicographicMode=False, lookupMib=False):
                self._comprueba(error, estado, indice)
                if filas is anterior:           # el noSuchName a media tabla: la respuesta anterior, otra vez
                    if await self._sigue_en(base, hasta):
                        raise ErrorSNMP('el equipo corta la tabla con un error noSuchName (sigue detrás de '
                                        f'{".".join(map(str, hasta))})')
                    break
                for nombre, valor in filas:
                    numeros = tuple(nombre)
                    if numeros[:len(base)] != base:
                        return salida
                    v = _valor(valor)
                    if v is not None:
                        salida[numeros[len(base):]] = v
                if not filas:
                    continue
                ultimo = tuple(filas[-1][0])
                # sin avanzar; salvo la petición que devuelve pysnmp con el noSuchName de la primera (sin ninguna fila)
                if ultimo <= hasta and (ultimo != base or salida):
                    raise ErrorSNMP(f'el equipo da un OID que no avanza ({".".join(map(str, ultimo))})')
                hasta, anterior = ultimo, filas
        return salida

    async def _sigue_en(self, base, desde):
        """Si lo que va detrás de desde (un GETNEXT) es aún de la tabla base. Si el equipo no responde a eso o da un
        error (otro noSuchName: de verdad no hay más), no: la tabla acaba ahí."""
        import pysnmp.hlapi.v3arch.asyncio as h
        motor, destino = await self._preparado()
        with _sin_detalle(NO_ACEPTA):
            error, estado, _, filas = await h.next_cmd(
                motor, self._autenticacion(), destino, self._contexto(),
                h.ObjectType(h.ObjectIdentity('.'.join(map(str, desde)))), lookupMib=False)
        if error or (estado and int(estado)) or not filas:
            return False
        nombre, valor = filas[0]
        numeros = tuple(nombre)
        return numeros > desde and numeros[:len(base)] == base and _valor(valor) is not None

    def cierra(self):
        """Suelta el socket (dentro del bucle de asyncio en el que se ha leído)."""
        if self._motor is not None:
            self._motor.close_dispatcher()
            self._motor = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *error):
        self.cierra()


class FuenteFija:
    """Una Fuente de mentira para las pruebas: {oid completo: valor}. en_vlan(n) usa la tabla de esa VLAN si la
    hay (vlans={20: {...}})."""

    def __init__(self, datos, vlans=None):
        self.datos = {_oid(k): v for k, v in datos.items()}
        self.vlans = vlans or {}
        self.pedidos = []

    def en_vlan(self, vlan):
        return FuenteFija(self.vlans.get(vlan, {}))

    async def get(self, *oids):
        return {o: self.datos[_oid(o)] for o in oids if _oid(o) in self.datos}

    async def walk(self, oid):
        self.pedidos.append(oid)
        base = _oid(oid)
        return {k[len(base):]: v for k, v in sorted(self.datos.items()) if k[:len(base)] == base and len(k) > len(base)}

    def cierra(self):
        pass


async def lee_equipo(host, credenciales, **partes):
    """Lee un equipo entero (ver lectura.Lector.lee) y suelta el socket."""
    from .lectura import lee
    async with Cliente(host, credenciales) as cliente:
        return await lee(cliente, **partes)


def lee_ya(host, credenciales, **partes):
    """lee_equipo() desde código que no es asíncrono (los comandos)."""
    return asyncio.run(lee_equipo(host, credenciales, **partes))
