"""
Las grabaciones de snmpsim (.snmprec): lo que contesta un equipo de verdad, una OID por línea («OID|tipo|valor»), para
probar la lectura con él sin tener el equipo (cliente.FuenteFija). Solo para las pruebas: la aplicación no las lee.

Los valores salen como los da cliente.Cliente: los textos y las MACs como bytes, los números como int, las OIDs como
texto y las IPv4 como «a.b.c.d». El tipo es el número de la etiqueta de ASN.1 (2 entero, 4 texto, 5 nulo, 6 OID, 64
IP, 65-67 y 70 contadores y tiempos, 68 opaco), con una «x» detrás si el valor va en hexadecimal (4x, 64x) o una «e»
si va con escapes de Python («\\x07\\xe4»). Lo que no se sabe leer (las respuestas de que no existe, 128-130, y un tipo
desconocido) se salta, como hace el cliente con lo que no existe; las líneas vacías y las que empiezan por # también.

La tabla de MACs de cada VLAN de los Cisco (comunidad@vlan, lectura.Lector.macs) va en otra grabación al lado, con la
VLAN detrás de una @: la de la VLAN 20 de «sw.snmprec» es «sw@20.snmprec».

Muchas grabaciones (las de LibreNMS, por ejemplo) guardan un texto de más de 16 bytes como lo enseña snmpwalk: los 16
primeros tal cual y el resto como texto en hexadecimal («\\n00 11 FF E0 ...»). Un mapa de bits de VLANs grabado así
saldría con unos puertos inventados (los de las letras del texto): se vuelve a juntar como lo da el equipo.
"""
import codecs
import ipaddress
import re
from pathlib import Path

from .cliente import FuenteFija

ENTEROS = {'2', '65', '66', '67', '70', '71'}
TEXTOS = {'4', '68'}


# lo que sigue a los 16 primeros bytes cuando la grabación lo ha guardado como lo enseña snmpwalk: líneas de bytes en
# hexadecimal separados por un espacio (con uno detrás o no), o vacías. Cada línea casa de una sola manera: con dos
# maneras, un volcado cortado a medias («\n00 0») tardaba el doble por cada línea en ver que no casa (2^líneas)
VOLCADO = re.compile(rb'(?:\n(?:[0-9A-Fa-f]{2}(?: [0-9A-Fa-f]{2})* ?)?)+')


def _bytes(valor, codificacion):
    if codificacion == 'x':
        crudo = bytes.fromhex(valor)
        resto = crudo[16:]
        if resto.startswith(b'\n') and re.search(rb'[0-9A-Fa-f]{2}', resto) and VOLCADO.fullmatch(resto):
            return crudo[:16] + bytes.fromhex(resto.decode('ascii').replace('\n', ' '))
        return crudo
    if codificacion == 'e':
        return codecs.escape_decode(valor.encode('latin-1', errors='backslashreplace'))[0]
    return valor.encode('utf-8')


def valor(tipo, crudo):
    """El valor de Python de una línea (None si no se sabe leer o es de los que dicen que no existe)."""
    numero, codificacion = tipo.rstrip('xe'), tipo[len(tipo.rstrip('xe')):]
    try:
        if numero in TEXTOS:
            return _bytes(crudo, codificacion)
        if numero in ENTEROS:
            return int(crudo)
        if numero == '6':
            return crudo.strip().lstrip('.')
        if numero == '64':
            if codificacion:
                return str(ipaddress.IPv4Address(_bytes(crudo, codificacion)))
            return str(ipaddress.IPv4Address(crudo.strip()))
    except (ValueError, UnicodeError):
        return None
    return None


def valores(texto):
    """{oid: valor} de lo que hay en una grabación (texto)."""
    salida = {}
    for linea in texto.splitlines():
        if not linea.strip() or linea.startswith('#') or linea.count('|') < 2:
            continue
        oid, tipo, crudo = linea.split('|', 2)
        oid = oid.strip().lstrip('.')
        if not oid or not all(p.isascii() and p.isdigit() for p in oid.split('.')):
            continue
        v = valor(tipo.strip(), crudo)
        if v is not None:
            salida[oid] = v
    return salida


def fuente(ruta):
    """Una FuenteFija con la grabación de `ruta` y, en vlans, las de sus VLANs que haya al lado (nombre@VLAN)."""
    ruta = Path(ruta)
    vlans = {}
    for otra in ruta.parent.glob(f'{ruta.stem}@*{ruta.suffix}'):
        vlan = otra.stem[len(ruta.stem) + 1:]
        if vlan.isascii() and vlan.isdigit():
            vlans[int(vlan)] = valores(otra.read_text(encoding='utf-8', errors='replace'))
    return FuenteFija(valores(ruta.read_text(encoding='utf-8', errors='replace')), vlans=vlans)
