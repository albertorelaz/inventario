"""
Sondas de red del escáner. No tocan la base de datos: solo preguntan a la red y devuelven quién ha respondido.

- arp(): barrido ARP de un segmento del mismo cable (lo más fiable: no lo bloquea ningún firewall y da la MAC).
- ping(): ICMP con fping, para redes enrutadas.
- puertos(): conexión TCP; cuenta como viva si algún puerto acepta la conexión.
- abiertos(): los puertos TCP abiertos de cada IP (el escaneo de puertos); abiertos_a_ritmo(), lo mismo para todos los
  puertos (el escaneo amplio), a un ritmo de conexiones por segundo.
- nombres_dns(): el nombre de cada IP por DNS inverso (lo usa el escaneo de puertos).
- certificado(): el certificado TLS que enseña un puerto (lo usa la lectura de certificados, escaner/certificados.py).
Las MACs van "limpias" (AABBCCDDEEFF) dentro del escáner; en la base se guardan con el tipo macaddr.
"""
import asyncio
import ipaddress
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time

from nucleo import fabricantes

# arp-scan y fping, por su ruta completa (no por el PATH): Alpine, el de la imagen, los pone en /usr/bin y /usr/sbin, y
# Debian al revés
ARP_SCAN = shutil.which('arp-scan', path='/usr/bin:/usr/sbin') or '/usr/bin/arp-scan'
FPING = shutil.which('fping', path='/usr/sbin:/usr/bin') or '/usr/sbin/fping'
PUERTOS_POR_DEFECTO = (22, 80, 135, 443, 445, 3389, 9100)


def mac_limpia(texto):
    """'aa:bb:cc:Dd:ee:FF' -> 'AABBCCDDEEFF' ('' si no parece una MAC)."""
    m = re.sub(r'[^0-9A-Fa-f]', '', texto or '').upper()
    return m if len(m) == 12 else ''


def bonita(mac):
    """'AABBCCDDEEFF' -> 'AA:BB:CC:DD:EE:FF'."""
    m = mac_limpia(mac)
    return ':'.join(m[i:i + 2] for i in range(0, 12, 2)) if m else '—'


def _mac_de(interfaz):
    with open(f'/sys/class/net/{interfaz}/address') as f:
        return mac_limpia(f.read())


def interfaz_local():
    """(interfaz, IP, red, MAC) de la ruta por defecto del servidor."""
    salida = subprocess.run(['ip', '-o', '-4', 'route', 'show', 'default'], capture_output=True, text=True).stdout.split()
    interfaz = salida[salida.index('dev') + 1]
    linea = subprocess.run(['ip', '-o', '-4', 'addr', 'show', 'dev', interfaz], capture_output=True, text=True).stdout.split()
    cidr = linea[linea.index('inet') + 1]
    red = ipaddress.ip_interface(cidr)
    return interfaz, str(red.ip), red.network, _mac_de(interfaz)


def interfaz_de_docker(nombre):
    """Los puentes y pares virtuales que crea Docker (docker0, br-<id>, veth…): sus redes son las de los contenedores
    del propio servidor, no la red que hay que vigilar; escuchar ARP o barrer por ellas solo da avisos de los
    contenedores (también de los de otra aplicación del mismo servidor)."""
    return bool(re.fullmatch(r'docker[0-9]*|br-[0-9a-f]{6,}|veth\w*', nombre))


def interfaces():
    """Las tarjetas de red del servidor con IPv4: [(interfaz, IP, red, MAC)], la principal (la de la ruta por defecto)
    la primera; sin la de bucle local (lo). Si no hay ruta por defecto, la principal es la primera que tenga IPv4.
    Lanza RuntimeError si no tiene ninguna."""
    tarjetas = []
    salida = subprocess.run(['ip', '-o', '-4', 'addr', 'show'], capture_output=True, text=True).stdout
    for linea in salida.splitlines():
        partes = linea.split()
        if 'inet' not in partes or len(partes) < 4:
            continue
        interfaz = partes[1].split('@')[0]
        cidr = ipaddress.ip_interface(partes[partes.index('inet') + 1])
        if interfaz == 'lo' or cidr.ip.is_loopback or interfaz_de_docker(interfaz):
            continue
        try:
            mac = _mac_de(interfaz)
        except OSError:
            mac = ''
        tarjetas.append((interfaz, str(cidr.ip), cidr.network, mac))
    try:
        principal = interfaz_local()
    except (ValueError, IndexError, OSError):       # sin ruta por defecto
        principal = None
    if principal is not None:
        tarjetas = [principal, *(t for t in tarjetas if t[:2] != principal[:2])]
    if not tarjetas:
        raise RuntimeError('El servidor no tiene ninguna tarjeta de red con IPv4.')
    return tarjetas


def tarjeta_de(red, tarjetas):
    """Por qué tarjeta va el ARP de un segmento: la que tiene una dirección en él; si ninguna, la que está en una red
    que lo toca (un /24 de la /23 del servidor); si no, la principal (la primera de interfaces()): si alguien contesta
    por ella, el segmento está en su mismo cable aunque no sea su red."""
    for t in tarjetas:
        if t[2].version == red.version and ipaddress.ip_address(t[1]) in red:
            return t
    for t in tarjetas:
        if t[2].version == red.version and t[2].overlaps(red):
            return t
    return tarjetas[0]


def arp(cidr, interfaz, ip_origen, reintentos=2, tiempo_max=90):
    """Barrido ARP de una red. Devuelve [(ip, mac, fabricante), ...]; si dos equipos responden por la misma IP
    salen las dos filas. Lanza RuntimeError si arp-scan falla."""
    orden = [ARP_SCAN, '-x', '-r', str(reintentos), '-I', interfaz, f'--arpspa={ip_origen}', cidr]
    r = subprocess.run(orden, capture_output=True, text=True, timeout=tiempo_max)
    if r.returncode != 0:
        raise RuntimeError(f'arp-scan {cidr}: {r.stderr.strip()[:200]}')
    vistos = []
    for linea in r.stdout.splitlines():
        partes = linea.split('\t')
        if len(partes) < 2:
            continue
        fabricante = re.sub(r'\s*\(DUP: [0-9]+\)$', '', partes[2]).strip() if len(partes) > 2 else ''
        if fabricante.startswith('(Unknown'):
            fabricante = ''
        vistos.append((partes[0], mac_limpia(partes[1]), fabricante[:100]))
    return vistos


def ping(ips, tiempo_max=60):
    """IPs que responden a ping (fping, un reintento)."""
    if not ips:
        return set()
    r = subprocess.run([FPING, '-a', '-q', '-r', '1', '-t', '400'], input='\n'.join(ips),
                       capture_output=True, text=True, timeout=tiempo_max)
    return {linea.strip() for linea in r.stdout.splitlines() if linea.strip()}


def puertos(objetivos, espera=1.0, simultaneas=200):
    """objetivos = {ip: [puertos]}. Devuelve {ip: puerto que respondió} (el primero que conteste)."""
    async def prueba(sem, ip, puerto):
        async with sem:
            # Solo cuenta un puerto abierto: un rechazo (RST) puede venir de un firewall intermedio y no del equipo
            try:
                _, w = await asyncio.wait_for(asyncio.open_connection(ip, puerto), espera)
                w.close()
                return ip, puerto
            except (OSError, asyncio.TimeoutError):
                return ip, None

    async def todo():
        sem = asyncio.Semaphore(simultaneas)
        tareas = [prueba(sem, ip, p) for ip, lista in objetivos.items() for p in lista]
        vivos = {}
        for ip, puerto in await asyncio.gather(*tareas):
            if puerto and ip not in vivos:
                vivos[ip] = puerto
        return vivos

    return asyncio.run(todo()) if objetivos else {}


def fabricante(mac):
    """Fabricante de una MAC según la lista del IEEE que trae arp-scan ('' si no se conoce): nucleo/fabricantes.py."""
    return fabricantes.registrado(mac)


def abiertos(objetivos, espera=0.8, simultaneas=400):
    """objetivos = {ip: [puertos]}. Devuelve {ip: {puertos abiertos}} (todos, no solo el primero): el escaneo de
    puertos. Solo cuenta la conexión aceptada; un rechazo o un silencio es «cerrado»."""
    async def prueba(sem, ip, puerto):
        async with sem:
            try:
                _, w = await asyncio.wait_for(asyncio.open_connection(ip, puerto), espera)
                w.close()
                return ip, puerto
            except (OSError, asyncio.TimeoutError):
                return ip, None

    async def todo():
        sem = asyncio.Semaphore(simultaneas)
        tareas = [prueba(sem, ip, p) for ip, lista in objetivos.items() for p in lista]
        salida = {ip: set() for ip in objetivos}
        for ip, puerto in await asyncio.gather(*tareas):
            if puerto:
                salida[ip].add(puerto)
        return salida

    return asyncio.run(todo()) if objetivos else {}


def en_orden(objetivos):
    """(ip, puerto) de objetivos = {ip: [puertos]}, puerto a puerto: el primero de cada IP, luego el segundo... Así
    ninguna IP recibe todas sus conexiones seguidas (lo que un cortafuegos o un IDS toma por un ataque). Sin hacer la
    lista entera: con todos los puertos y muchas IPs serían millones."""
    listas = [(ip, list(puertos)) for ip, puertos in objetivos.items()]
    largo = max((len(puertos) for _, puertos in listas), default=0)
    for i in range(largo):
        for ip, puertos in listas:
            if i < len(puertos):
                yield ip, puertos[i]


def abiertos_a_ritmo(objetivos, ritmo=300, espera=1.0, simultaneas=None, al_avanzar=None):
    """Como abiertos(), pero para muchos puertos (el escaneo amplio: todos los TCP): como mucho `ritmo` conexiones
    nuevas por segundo entre todas las IPs y `simultaneas` a la vez (sin decirlo, las que hacen falta para ir a ese
    ritmo aunque ningún puerto conteste: ritmo × espera, y la mitad más, hasta 1000), en el orden de en_orden(), y sin
    tener todas las conexiones pendientes en memoria (unas pocas tareas van cogiendo la siguiente).
    al_avanzar(hechas, total), si se da, cada 10.000 (para decir por dónde va). Tarda, como poco, total / ritmo
    segundos."""
    total = sum(len(puertos) for puertos in objetivos.values())
    salida = {ip: set() for ip in objetivos}
    if not total:
        return salida
    ritmo = max(1, int(ritmo))
    if simultaneas is None:
        simultaneas = max(10, min(1000, int(ritmo * espera * 1.5) + 1))
    pendientes = en_orden(objetivos)
    hechas = [0]

    async def todo():
        cerrojo = asyncio.Lock()
        inicio = time.monotonic()
        turno = [0]         # la siguiente conexión sale en inicio + turno / ritmo

        async def toca():
            # el cubo de fichas: cada conexión espera a su turno (ritmo por segundo, sin ráfagas)
            async with cerrojo:
                cuando = inicio + turno[0] / ritmo
                turno[0] += 1
            espera_ = cuando - time.monotonic()
            if espera_ > 0:
                await asyncio.sleep(espera_)

        async def trabajador():
            for ip, puerto in pendientes:
                await toca()
                try:
                    _, w = await asyncio.wait_for(asyncio.open_connection(ip, puerto), espera)
                    w.close()
                    salida[ip].add(puerto)
                except (OSError, asyncio.TimeoutError):
                    pass
                hechas[0] += 1
                if al_avanzar is not None and hechas[0] % 10000 == 0:
                    al_avanzar(hechas[0], total)

        await asyncio.gather(*(trabajador() for _ in range(max(1, min(simultaneas, total)))))

    asyncio.run(todo())
    return salida


def inverso(ip):
    """El nombre de una IP por DNS inverso (sin el punto final), o '' si no tiene (o el DNS no contesta)."""
    try:
        nombre = socket.gethostbyaddr(ip)[0]
    except (OSError, UnicodeError):         # socket.herror y socket.gaierror son OSError
        return ''
    nombre = (nombre or '').strip().rstrip('.')
    return '' if nombre == ip else nombre


def nombres_dns(ips, espera=2.0, simultaneas=20, tiempo_max=300):
    """{ip: nombre} por DNS inverso de las IPs que tienen nombre. Como mucho `simultaneas` consultas a la vez; la que
    tarda más de `espera` segundos cuenta como sin nombre, y las que no han empezado al cabo de `tiempo_max` segundos
    se quedan sin preguntar (un DNS caído no alarga el escaneo más de eso). Cada consulta va en su hilo (la de la
    biblioteca del sistema no se puede cortar): si una se queda colgada, no impide que acabe la orden."""
    salida, cerrojo = {}, threading.Lock()
    huecos = threading.Semaphore(simultaneas)
    fin = time.monotonic() + tiempo_max
    hilos = []

    def consulta(ip, hasta):
        try:
            nombre = inverso(ip)
        finally:
            huecos.release()
        if nombre and time.monotonic() <= hasta:
            with cerrojo:
                salida[ip] = nombre

    for ip in ips:
        if not huecos.acquire(timeout=max(0, fin - time.monotonic())):
            break
        hasta = time.monotonic() + espera
        hilo = threading.Thread(target=consulta, args=(ip, hasta), daemon=True)
        hilo.start()
        hilos.append((hilo, hasta))
    for hilo, hasta in hilos:
        hilo.join(max(0, hasta - time.monotonic()))
    with cerrojo:
        return dict(salida)


def certificado(ip, puerto, nombre=None, espera=5):
    """El certificado (en DER) que enseña un puerto TLS, o None si no hay TLS, no contesta o falla cualquier cosa: nunca
    lanza. Solo se mira el certificado: no se comprueba la cadena ni el nombre (se lee también el de una CA interna o
    uno autofirmado) y no se envía nada después del saludo TLS. `nombre` va como SNI (uno de los de ese puerto:
    escaner/nombres.py), porque un servidor con varios sitios enseña el de ese nombre; sin él, el que dé por defecto. La
    conexión va siempre a la IP: el nombre no se busca en el DNS. Si el saludo moderno no sale por lo que pide el equipo
    (TLS 1.0, una clave DH pequeña...), una vez más con lo de antes (escaner/saludo_tls.py: solo para leer)."""
    from . import saludo_tls
    for antiguo in (False, True):
        contexto = saludo_tls.antiguo() if antiguo else saludo_tls.moderno()
        try:
            with socket.create_connection((str(ip), int(puerto)), timeout=espera) as conexion:
                conexion.settimeout(espera)
                with contexto.wrap_socket(conexion, server_hostname=nombre or None) as tls:
                    return tls.getpeercert(binary_form=True) or None
        except ssl.SSLError as e:
            if antiguo or not saludo_tls.vale_el_antiguo(e):
                return None
        except Exception:   # noqa: BLE001 — una sonda: lo que falle es que no hay certificado que leer
            return None
    return None
