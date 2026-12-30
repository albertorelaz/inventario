"""
Los nombres con los que se pide cada web de la red (la lista «Apps encontradas», escaner/webs.py) y su certificado
(escaner/certificados.py). Un servidor con varias webs en la misma IP (varios sitios, un proxy inverso) enseña cada una
solo a quien la pide por su nombre: en el saludo TLS (SNI) y en la cabecera Host. A quien la pide a la IP le enseña la
que tenga por defecto, con su certificado. Así que, además de a la IP, cada puerto web se pide con los nombres que se le
conocen. Siempre a la misma IP: el nombre no se busca en el DNS ni sirve para ir a ninguna otra parte; solo va en el
saludo TLS y en Host.

De dónde salen los nombres de un puerto de una IP (Conocidos y para):
- los que ya tienen su fila en ese puerto (las webs que ya se han encontrado por su nombre), los primeros;
- del inventario, solo los que el inventario pone en esa IP o en su máquina: el nombre DNS de la IP, el de su máquina
  si es un nombre DNS (con algún punto: «srv-web» o «OFICINAPC042» son nombres del inventario, no del DNS), los de las
  URLs de acceso de las aplicaciones desplegadas en esa máquina y los de las URLs que van a uno de esos dos nombres (el
  mismo o su forma corta: «srv-web» por «srv-web.example.org»; no al revés, que «web» no dice de qué dominio es). A un
  equipo no se le mandan los nombres de las demás máquinas ni los de las aplicaciones que no son suyas;
- del certificado que enseña ese mismo puerto a quien lo pide a la IP: su CN y sus otros nombres (SAN) DNS, solo los
  completos (con algún punto: «localhost», «router»... son los de serie de los equipos), y POR_CERTIFICADO como mucho
  (los demás no se miran). Un comodín («*.example.org») no se pide nunca ni se completa con otros nombres: los que
  cubre de esa IP son los del inventario, que ya se piden.
Cada nombre se comprueba (valido) antes de usarlo, porque el del certificado lo ha escrito cualquiera: en ASCII (el de
otras letras, como lo pide un navegador: «xn--...»; un certificado solo puede traerlo así), solo letras, cifras y «-»,
en partes de 63 como mucho y 253 en total, en minúsculas, sin el punto del final y sin repetir. Nada que parezca una IP
(a la IP ya se pide), ni «localhost», ni caracteres de control, invisibles o espacios.

Los topes: de los nombres nuevos de un puerto (los que no tienen su fila), POR_PUERTO en cada lectura. Primero los de
las aplicaciones desplegadas en ese puerto (Conocidos.del_puerto) y después, por turnos, los demás: primero los que no
se han pedido nunca y luego los que hace más que no se piden (cuándo se pidió cada uno en cada puerto, en
descubrimiento.NombresProbados: probados_en y apunta_probados). Así se prueban todos, aunque sean más que POR_PUERTO, en
unas pocas lecturas (con N nombres, en las N / POR_PUERTO primeras, más o menos). Los del certificado, solo en lo que
dejan libre las filas que ya tiene el puerto (las descartadas no cuentan: descartarlas libra su sitio). Los que ya
tienen su fila se releen siempre. En cada pasada (topes), POR_IP_EN_RONDA lecturas por nombre a una misma IP, primero
las de los que ya tienen su fila, y POR_RONDA en total; a una misma IP, POR_IP a la vez. Lo que no vale o no cabe se
cuenta.
"""
import logging
import re
import threading
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

POR_PUERTO = 10         # nombres nuevos por puerto, como mucho (los que ya tienen su fila se releen siempre)
POR_CERTIFICADO = 200   # nombres de un certificado que se miran, como mucho: los demás se cuentan, sin mirarlos
POR_RONDA = 1000        # lecturas por nombre en cada pasada, como mucho (las webs y los certificados, las suyas)
POR_IP_EN_RONDA = 30    # y a una misma IP: un equipo con muchos puertos y muchos nombres no alarga la pasada
POR_IP = 4              # lecturas por nombre a la vez a una misma IP: un servidor con muchas webs no las recibe juntas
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


def del_certificado(der):
    """Los nombres DNS de un certificado (en DER), tal cual (sin comprobar): sus CN y sus otros nombres (SAN) DNS. []
    si no se entiende. Nunca lanza: el certificado lo ha escrito cualquiera, y uno mal hecho (dos veces la misma
    extensión, otro tipo de nombre que cryptography no conoce...) solo deja sin lo que no se entiende, no la lectura de
    la web ni el paso de los certificados."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID

    from .certificado_der import carga
    try:
        cert = carga(der)           # también con un nº de serie que no es positivo (escaner/certificado_der.py)
    except Exception:       # noqa: BLE001 — cualquier cosa que no se entiende
        return []
    salida = []
    try:
        salida += [a.value for a in cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)]
    except Exception:       # noqa: BLE001
        pass
    try:
        salida += cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
            x509.DNSName)
    except Exception:       # noqa: BLE001 — sin ellos (ExtensionNotFound) o mal hechos: como sin ellos
        pass
    return [n for n in salida if isinstance(n, str)]


# ------------------------------------------------------------------------------------------------- del inventario
class Conocidos:
    """Los nombres que el inventario pone en las IPs de una pasada (de) y en cada uno de sus puertos (del_puerto): los
    de las URLs de acceso de las aplicaciones (urls, todas) que van a ellas. Todo de una vez: dos consultas como mucho,
    con cualquier número de IPs y de aplicaciones."""

    def __init__(self, direcciones):
        """direcciones: las DireccionIP de la pasada, con su máquina."""
        from aplicaciones.models import Aplicacion, Despliegue
        from descubrimiento.encontradas import de_la_url
        hosts = {}              # aplicación -> el nombre de su URL de acceso (no una IP: esa ya se pide)
        for pk, url in Aplicacion.objects.exclude(url='').values_list('pk', 'url'):
            host = valido(de_la_url(url)[0])
            if host:
                hosts[pk] = host
        self.urls = frozenset(hosts.values())
        maquinas = {o.maquina_id for o in direcciones if o.maquina_id}
        self._desplegadas = defaultdict(set)        # máquina -> los nombres de las aplicaciones desplegadas en ella
        self._en_el_puerto = defaultdict(set)       # (máquina, puerto) -> los de las desplegadas en ese puerto
        if hosts and maquinas:
            for maquina, puerto, aplicacion in (Despliegue.objects.filter(maquina_id__in=maquinas)
                                                .values_list('maquina_id', 'puerto', 'aplicacion_id')):
                if aplicacion in hosts:
                    self._desplegadas[maquina].add(hosts[aplicacion])
                    if puerto:
                        self._en_el_puerto[(maquina, puerto)].add(hosts[aplicacion])

    def de(self, ip):
        """Los nombres del inventario de una DireccionIP, en orden: su nombre DNS, el de su máquina (si es un nombre
        DNS) y, por orden, los de las URLs de las aplicaciones desplegadas en su máquina y los de las que van a uno de
        esos dos nombres (el mismo o su forma corta)."""
        maquina = ip.maquina if ip.maquina_id else None
        propios = [valido(ip.nombre_dns), valido(maquina.nombre) if maquina is not None else '']
        salida = [propios[0]] + ([propios[1]] if '.' in propios[1] else [])
        de_urls = set(self._desplegadas.get(ip.maquina_id, ()))
        for nombre in propios:
            corto = nombre.split('.', 1)[0]
            de_urls |= {nombre, corto} & self.urls
        salida += sorted(de_urls)
        return list(dict.fromkeys(n for n in salida if n))

    def del_puerto(self, ip, puerto):
        """Los nombres de las URLs de las aplicaciones desplegadas en ese puerto de la máquina de una DireccionIP (los
        primeros que se piden en él), por orden."""
        return sorted(self._en_el_puerto.get((ip.maquina_id, puerto), ())) if ip.maquina_id else []

    def por_puerto(self, ip):
        """{puerto: del_puerto(ip, puerto)} de los puertos de su máquina con alguna (para la sonda, que no tiene base:
        sondas/configuracion.py)."""
        if not ip.maquina_id:
            return {}
        return {puerto: sorted(nombres) for (maquina, puerto), nombres in self._en_el_puerto.items()
                if maquina == ip.maquina_id}


# --------------------------------------------------------------------------------------------- los de un puerto
@dataclass
class Nombres:
    """Los nombres con los que se pide un puerto (para) y lo que se ha quedado fuera: no_valen (los del certificado que
    no son un nombre que se pueda pedir; ejemplo, el primero, limpio) y no_caben (más de POR_PUERTO, y los del
    certificado de más de POR_CERTIFICADO). candidatos: todos los nombres nuevos (sin fila) que podían pedirse, los que
    entran y los que no (para apunta_probados)."""
    nombres: list
    no_valen: int = 0
    no_caben: int = 0
    ejemplo: str = ''
    candidatos: list = field(default_factory=list)


def para(inventario=(), certificado=(), ya=(), tope=POR_PUERTO, descartadas=(), preferidos=(), probados=None):
    """
    Los nombres de un puerto (Nombres), sin repetir y en este orden: los que ya tienen su fila en él (ya: todos) y, de
    los nuevos, `tope` como mucho: primero los de las aplicaciones desplegadas en ese puerto (preferidos: de los del
    inventario, Conocidos.del_puerto) y después, por turnos, los demás de su IP en el inventario (inventario:
    Conocidos.de) y los de su certificado (certificado: los de del_certificado, tal cual; POR_CERTIFICADO como mucho):
    los que no se han pedido nunca y luego los que hace más que no se piden (probados: {nombre: cuándo se pidió}); a la
    par, los del inventario antes. Los del certificado, solo en lo que dejen libre de `tope` las filas que ya tiene (sin
    las descartadas: descartadas, sus nombres). Un comodín del certificado no añade nada: los nombres que cubre de esa
    IP son los del inventario.
    """
    from .webs import limpio
    probados = probados or {}
    salida = Nombres(nombres=list(dict.fromkeys(n for n in map(valido, ya) if n)))
    certificado = list(certificado)
    sin_mirar = max(0, len(certificado) - POR_CERTIFICADO)
    exactos = []
    for texto in certificado[:POR_CERTIFICADO]:
        nombre = valido(texto, de_certificado=True)
        if nombre:
            exactos.append(nombre)
        elif not comodin(texto):
            salida.no_valen += 1
            salida.ejemplo = salida.ejemplo or limpio(repr(texto), 80)
    del_inventario = [n for n in dict.fromkeys(inventario) if n not in salida.nombres]
    del_certificado_ = [n for n in dict.fromkeys(exactos) if n not in salida.nombres and n not in del_inventario]
    cuentan = len(set(salida.nombres) - {valido(n) for n in descartadas})
    elegidos = [n for n in dict.fromkeys(preferidos) if n in del_inventario][:tope]
    # los demás, por turnos: los que no se han pedido nunca (-1) y los que hace más; a la par, en su orden
    turno = sorted([*((n, 0) for n in del_inventario), *((n, 1) for n in del_certificado_)],
                   key=lambda par: (probados.get(par[0], -1), par[1]))
    for nombre, del_cert in turno:
        if len(elegidos) >= tope:
            break
        # los del certificado, en lo que dejan libre las filas que ya tiene el puerto
        if nombre not in elegidos and not (del_cert and len(elegidos) + cuentan >= tope):
            elegidos.append(nombre)
    salida.nombres += elegidos
    salida.candidatos = del_inventario + del_certificado_
    salida.no_caben = len(salida.candidatos) - len(elegidos) + sin_mirar
    return salida


def probados_en(puertos, paso):
    """{id del PuertoAbierto: {nombre: cuándo se pidió (en milisegundos)}}: los nombres nuevos que ya se han pedido en
    esos puertos (ids) en ese paso ('webs' o 'certificados'). Una consulta."""
    from descubrimiento.models import NombresProbados
    if not puertos:
        return {}
    return {pk: dict(p) for pk, p in NombresProbados.objects.filter(puerto_id__in=list(puertos), paso=paso)
            .values_list('puerto_id', 'probados')}


def apunta_probados(paso, pedidos, candidatos, antes, ahora):
    """Apunta que los nombres nuevos de cada puerto que se piden en esta pasada (pedidos: {id del PuertoAbierto:
    [nombres]}) se han pedido ahora, con los de antes (antes: probados_en) que siguen siendo nombres del puerto
    (candidatos: {id: Nombres.candidatos}); los que ya no lo son, se olvidan. Una consulta, solo si algo cambia. Si no
    se puede (la base no deja), lo dice en el log y sigue: lo peor es que los nombres se turnan peor."""
    from django.db import DatabaseError, transaction

    from descubrimiento.models import NombresProbados
    momento = int(ahora.timestamp() * 1000)
    filas = []
    for pk, lista in candidatos.items():
        anteriores = antes.get(pk, {})
        ahora_ = {n: anteriores[n] for n in lista if n in anteriores}
        ahora_.update({n: momento for n in pedidos.get(pk, ())})
        if ahora_ != anteriores:
            filas.append(NombresProbados(puerto_id=pk, paso=paso, probados=ahora_))
    if not filas:
        return
    try:
        with transaction.atomic():
            NombresProbados.objects.bulk_create(filas, update_conflicts=True, unique_fields=['puerto', 'paso'],
                                                update_fields=['probados'])
    except DatabaseError as e:
        log.warning('%s: no se ha podido apuntar cuándo se ha pedido cada nombre (%s)', paso.capitalize(),
                    str(e).splitlines()[0] if str(e) else type(e).__name__)


def que_topes():
    """Los topes, para el resultado y el log: «más de 10 por puerto, de 30 por IP o de 1000 por pasada»."""
    return f'más de {POR_PUERTO} por puerto, de {POR_IP_EN_RONDA} por IP o de {POR_RONDA} por pasada'


def topes(trabajos, ip_de, releer=lambda trabajo: False):
    """(los trabajos de una pasada que se hacen, cuántos no): como mucho POR_IP_EN_RONDA a una misma IP (ip_de(trabajo))
    y POR_RONDA en total. Primero los de releer(trabajo) (los nombres que ya tienen su fila: que no se queden sin
    releer), y luego los demás, cada uno en su orden."""
    por_ip = Counter()
    salida = []
    for t in [*(t for t in trabajos if releer(t)), *(t for t in trabajos if not releer(t))]:
        if len(salida) < POR_RONDA and por_ip[ip_de(t)] < POR_IP_EN_RONDA:
            por_ip[ip_de(t)] += 1
            salida.append(t)
    return salida, len(trabajos) - len(salida)


# -------------------------------------------------------------------------------------------------- a la vez
def a_la_vez(trabajos, lee, simultaneas, ip_de):
    """[(trabajo, lee(trabajo))] de todos, en su orden: `simultaneas` a la vez y, a una misma IP (ip_de(trabajo)),
    POR_IP como mucho. Se reparten intercalando las IPs, para que los hilos no se queden esperando a la misma."""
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
