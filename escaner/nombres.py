"""
Los nombres con los que se pide cada web de la red (la lista «Apps encontradas», escaner/webs.py) y su certificado
(escaner/certificados.py). Un servidor con varias webs en la misma IP (varios sitios, un proxy inverso) enseña cada una
solo a quien la pide por su nombre: en el saludo TLS (SNI) y en la cabecera Host. A quien la pide a la IP le enseña la
que tenga por defecto, con su certificado. Así que, además de a la IP, cada puerto web se pide con los nombres que se le
conocen. Siempre a la misma IP: el nombre no se busca en el DNS ni sirve para ir a ninguna otra parte; solo va en el
saludo TLS y en Host.

De dónde salen los nombres de un puerto de una IP (Conocidos y para):
- los que ya tienen su fila en ese puerto (las webs que ya se han encontrado por su nombre), los primeros;
- del inventario: el nombre DNS de la IP, el de su máquina si es un nombre DNS (con algún punto: «srv-web» o
  «OFICINAPC042» son nombres del inventario, no del DNS), y el de las URLs de acceso de las aplicaciones desplegadas
  en esa máquina o que van a uno de esos dos nombres (con un nombre corto por el largo, como «Ya en el inventario»);
- del certificado que enseña ese mismo puerto a quien lo pide a la IP: su CN y sus otros nombres (SAN) DNS, solo los
  completos (con algún punto: «localhost», «router»... son los de serie de los equipos). Un comodín («*.example.org»)
  no se pide nunca: vale por los nombres que ya se conocen y que cubre por una sola parte, como en los navegadores (los
  de arriba y los de las URLs de cualquier aplicación del inventario).
Cada nombre se comprueba (valido) antes de usarlo, porque el del certificado lo ha escrito cualquiera: en ASCII (el de
otras letras, como lo pide un navegador: «xn--...»; un certificado solo puede traerlo así), solo letras, cifras y «-»,
en partes de 63 como mucho y 253 en total, en minúsculas, sin el punto del final y sin repetir. Nada que parezca una IP
(a la IP ya se pide), ni «localhost», ni caracteres de control, invisibles o espacios. Como mucho POR_PUERTO nombres
por puerto (los que ya tienen su fila cuentan) y POR_RONDA lecturas por nombre en cada pasada; a una misma IP, POR_IP a
la vez. Lo que no vale o no cabe se cuenta.
"""
import re
import threading
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

POR_PUERTO = 10         # nombres por puerto, como mucho (también los que ya tienen su fila, que van los primeros)
POR_RONDA = 1000        # lecturas por nombre en cada pasada, como mucho (las webs y los certificados, cada uno las suyas)
POR_IP = 4              # lecturas por nombre a la vez a una misma IP: un servidor con muchas webs no las recibe de golpe
LARGO = 253             # el de un nombre DNS entero (sin el punto del final)
LARGO_LEIDO = 1024      # lo que se mira de un texto que llega de un certificado: más largo, no es un nombre

# una parte del nombre: letras, cifras y «-» (no al principio ni al final), 63 como mucho
_PARTE = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
# la última parte de lo que un navegador toma por una IP: solo cifras («192.0.2.10», «10.1») o en hexadecimal («0x7f»)
_COMO_IP = re.compile(r'[0-9]+|0x[0-9a-f]*')
NO_SE_PIDEN = frozenset({'localhost'})      # como primera o última parte: «localhost.localdomain», «app.localhost»


def _visible(texto):
    """¿Sin caracteres de control, invisibles (los de anchura cero, los de cambiar el sentido de la escritura...),
    espacios ni lo que no tiene letra asignada? (las categorías C y Z de Unicode)"""
    return not any(unicodedata.category(c)[0] in 'CZ' for c in texto)


def _de_otras_letras(parte):
    """¿Es la parte en ASCII de un nombre de otras letras bien escrita («xn--bcher-kva»)? Se pasa a sus letras y de
    vuelta: tiene que dar lo mismo, y sus letras no pueden ser de control ni invisibles."""
    try:
        letras = parte.encode('ascii').decode('idna')
        vuelta = letras.encode('idna').decode('ascii').lower()
    except UnicodeError:
        return False
    return vuelta == parte and _visible(letras)


def valido(texto, de_certificado=False):
    """El nombre, listo para el saludo TLS y la cabecera Host (en ASCII, en minúsculas y sin el punto del final), o ''
    si no vale (ver el principio del módulo). de_certificado: el de un certificado, que solo puede venir en ASCII (las
    otras letras, ya en «xn--...») y tiene que ser completo (con algún punto)."""
    if not isinstance(texto, str) or len(texto) > LARGO_LEIDO:
        return ''
    nombre = texto.strip()
    if nombre.endswith('.'):
        nombre = nombre[:-1]            # un nombre absoluto: el punto del final no va en el saludo TLS
    if not nombre or not _visible(nombre):
        return ''
    if not nombre.isascii():
        if de_certificado:
            return ''
        try:
            nombre = nombre.encode('idna').decode('ascii')      # como lo pide un navegador: «xn--...»
        except UnicodeError:
            return ''
    nombre = nombre.lower()
    partes = nombre.split('.')
    if len(nombre) > LARGO or not all(_PARTE.fullmatch(p) for p in partes):
        return ''
    # «ab--cd» está reservado: solo vale «xn--», bien escrito
    if any(p[2:4] == '--' and not (p.startswith('xn--') and _de_otras_letras(p)) for p in partes):
        return ''
    if _COMO_IP.fullmatch(partes[-1]) or NO_SE_PIDEN & {partes[0], partes[-1]}:
        return ''
    if de_certificado and len(partes) < 2:
        return ''
    return nombre


def comodin(texto):
    """Lo que cubre un comodín de un certificado («*.Example.org» → «example.org»), o '' si no lo es o no vale: solo
    «*.» delante de un nombre completo que vale (ni «*.org», ni «a*.example.org», ni «*.*.example.org»)."""
    if not isinstance(texto, str) or not texto.startswith('*.'):
        return ''
    return valido(texto[2:], de_certificado=True)


def cubre(base, nombre):
    """¿Lo cubre el comodín de esa base? «*.example.org» cubre «intranet.example.org», no «example.org» ni
    «a.intranet.example.org» (como Certificado.cubre)."""
    return nombre.partition('.')[2] == base


def del_certificado(der):
    """Los nombres DNS de un certificado (en DER), tal cual (sin comprobar): sus CN y sus otros nombres (SAN) DNS. []
    si no se entiende."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    try:
        cert = x509.load_der_x509_certificate(der)
    except (TypeError, ValueError):
        return []
    salida = []
    try:
        salida += [a.value for a in cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)]
    except ValueError:
        pass
    try:
        salida += cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
            x509.DNSName)
    except (x509.ExtensionNotFound, ValueError):
        pass
    return [n for n in salida if isinstance(n, str)]


# ------------------------------------------------------------------------------------------------- del inventario
class Conocidos:
    """Los nombres que el inventario conoce de las IPs de una pasada (de) y los de las URLs de acceso de todas las
    aplicaciones (urls, con los que se completa un comodín). Todo de una vez: dos consultas, con cualquier número de
    IPs y de aplicaciones."""

    def __init__(self, direcciones):
        """direcciones: las DireccionIP de la pasada, con su máquina."""
        from aplicaciones.models import Aplicacion, Despliegue
        from descubrimiento.encontradas import NombresDeUrls, de_la_url
        hosts = {}              # aplicación -> el nombre de su URL de acceso (no una IP: esa ya se pide)
        for pk, url in Aplicacion.objects.exclude(url='').values_list('pk', 'url'):
            host = valido(de_la_url(url)[0])
            if host:
                hosts[pk] = host
        self.urls = frozenset(hosts.values())
        self._urls = NombresDeUrls(list(self.urls))
        maquinas = {o.maquina_id for o in direcciones if o.maquina_id}
        self._desplegadas = defaultdict(set)        # máquina -> los nombres de las aplicaciones desplegadas en ella
        if maquinas and hosts:
            for maquina, aplicacion in (Despliegue.objects.filter(maquina_id__in=maquinas)
                                        .values_list('maquina_id', 'aplicacion_id')):
                if aplicacion in hosts:
                    self._desplegadas[maquina].add(hosts[aplicacion])

    def de(self, ip):
        """Los nombres del inventario de una DireccionIP, en orden: su nombre DNS, el de su máquina (si es un nombre DNS)
        y los de las URLs de las aplicaciones de su máquina o de esos nombres."""
        maquina = ip.maquina if ip.maquina_id else None
        propios = [ip.nombre_dns, maquina.nombre if maquina is not None else '']
        salida = [valido(ip.nombre_dns)]
        completo = valido(propios[1])
        if '.' in completo:
            salida.append(completo)
        de_urls = set(self._desplegadas.get(ip.maquina_id, ()))
        for nombre in propios:
            if nombre:
                de_urls |= self._urls.de(nombre)
        salida += sorted(de_urls)
        return list(dict.fromkeys(n for n in salida if n))


# --------------------------------------------------------------------------------------------- los de un puerto
@dataclass
class Nombres:
    """Los nombres con los que se pide un puerto (para) y lo que se ha quedado fuera: no_valen (los del certificado que
    no son un nombre que se pueda pedir; ejemplo, el primero, limpio) y no_caben (más de POR_PUERTO)."""
    nombres: list
    no_valen: int = 0
    no_caben: int = 0
    ejemplo: str = ''


def para(inventario=(), certificado=(), ya=(), urls=(), tope=POR_PUERTO):
    """
    Los nombres de un puerto (Nombres): los que ya tienen su fila en él (ya: todos, los primeros), los de su IP en el
    inventario (inventario: Conocidos.de) y los de su certificado (certificado: los de del_certificado, tal cual), en
    ese orden, sin repetir y como mucho `tope`. Un comodín del certificado vale por los nombres conocidos que cubre: los
    de su IP y los de las URLs de las aplicaciones (urls: Conocidos.urls).
    """
    from .webs import limpio
    salida = Nombres(nombres=list(dict.fromkeys(n for n in map(valido, ya) if n)))
    exactos, bases = [], []
    for texto in certificado:
        nombre = valido(texto, de_certificado=True)
        base = '' if nombre else comodin(texto)
        if nombre:
            exactos.append(nombre)
        elif base:
            bases.append(base)
        else:
            salida.no_valen += 1
            salida.ejemplo = salida.ejemplo or limpio(repr(texto), 80)
    conocidos = sorted(set(inventario) | set(urls))
    cubiertos = sorted({n for base in bases for n in conocidos if cubre(base, n)})
    cabe = max(0, tope - len(salida.nombres))
    nuevos = [n for n in dict.fromkeys([*inventario, *exactos, *cubiertos]) if n not in salida.nombres]
    salida.nombres += nuevos[:cabe]
    salida.no_caben = max(0, len(nuevos) - cabe)
    return salida


# -------------------------------------------------------------------------------------------------- a la vez
def a_la_vez(trabajos, lee, simultaneas, ip_de):
    """[(trabajo, lee(trabajo))] de todos, en su orden: `simultaneas` a la vez y, a una misma IP (ip_de(trabajo)), POR_IP
    como mucho. Se reparten intercalando las IPs, para que los hilos no se queden esperando a la misma."""
    if not trabajos:
        return []
    turnos = {ip: threading.BoundedSemaphore(POR_IP) for ip in {ip_de(t) for t in trabajos}}
    por_ip = defaultdict(list)
    for i, t in enumerate(trabajos):
        por_ip[ip_de(t)].append(i)
    orden = []
    colas = list(por_ip.values())
    while colas:
        orden += [cola.pop(0) for cola in colas]
        colas = [cola for cola in colas if cola]

    def uno(i):
        with turnos[ip_de(trabajos[i])]:
            return i, lee(trabajos[i])

    with ThreadPoolExecutor(max_workers=min(simultaneas, len(trabajos))) as hilos:
        hechos = dict(hilos.map(uno, orden))
    return [(t, hechos[i]) for i, t in enumerate(trabajos)]
