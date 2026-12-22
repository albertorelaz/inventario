"""
La API de Proxmox VE, solo para leer: sus nodos y sus máquinas virtuales (QEMU) y contenedores (LXC), con un token de
API (cabecera «Authorization: PVEAPIToken=usuario@reino!nombre=secreto»; el token, de una cuenta con el rol
PVEAuditor, que solo ve).

- Solo GET, y solo de las rutas de RUTAS: todo lo que sale pasa por Cliente._pide(), que no deja pedir otra cosa (una
  prueba lo comprueba). Los nodos y los VMID de las rutas de cada virtual salen de lo que ha dicho la propia API, y
  antes de ponerlos en una ruta se comprueba que son un nombre de nodo y un número.
- Se leen la versión (/version), el clúster y la IP de cada nodo (/cluster/status), los nodos y si están en línea
  (/nodes) y las virtuales y los contenedores de todo el clúster (/cluster/resources?type=vm: su nodo, su estado, sus
  vCPU, su memoria y su disco). Las plantillas no son máquinas: se cuentan y no se leen.
- De cada una, su configuración (/nodes/{nodo}/{qemu|lxc}/{vmid}/config): sus MACs (net0, net1...: «virtio=MAC,...»
  en las QEMU, «hwaddr=MAC» en los LXC), el tamaño de sus discos (el disco, solo de aquí: el «maxdisk» de
  /cluster/resources es solo el de arranque) y el tipo de sistema. Si la de una no se puede leer (su nodo no responde),
  se queda con lo de /cluster/resources, sin sus MACs ni su disco, y la lectura sigue, con un aviso. Si se acaba el
  plazo de la lectura, las que faltan se quedan igual (con un aviso que las nombra) y lo leído vale: un clúster muy
  grande no se queda sin leer.
- Las IPs de dentro, solo de las encendidas y si se puede: el agente QEMU (agent/network-get-interfaces, solo si la
  virtual lo tiene activado) y las interfaces de los LXC. Que no responda, no esté instalado o el token no tenga
  permiso para eso es normal: esa virtual se queda sin IPs (y, sin permiso, las demás no se preguntan). Se dejan de
  preguntar si queda poco plazo (RESERVA).
"""
import ipaddress
import re
from decimal import Decimal

from .. import api_https
from . import acceso as A
from .lectura import Host, Lectura, Tarjeta, Virtual, en_orden, nombres

# lo único que se le pide (con GET): la ruta entera, sin nada más
NODO = r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*'
RUTAS = tuple(re.compile(f'^/api2/json/{r}$') for r in (
    r'version',
    r'cluster/status',
    r'nodes',
    r'cluster/resources\?type=vm',
    rf'nodes/{NODO}/(?:qemu|lxc)/[0-9]{{1,9}}/config',
    rf'nodes/{NODO}/qemu/[0-9]{{1,9}}/agent/network-get-interfaces',
    rf'nodes/{NODO}/lxc/[0-9]{{1,9}}/interfaces',
))
ES_NODO = re.compile(f'^{NODO}$')
VMID_MAXIMO = 999_999_999
# los discos de una QEMU (no los «unusedN», que no están conectados, ni los de EFI o TPM, de unos pocos MB) y de un LXC
DISCO_QEMU = re.compile(r'^(?:ide|sata|scsi|virtio)[0-9]{1,3}$')
DISCO_LXC = re.compile(r'^(?:rootfs|mp[0-9]{1,3})$')
TARJETA = re.compile(r'^net([0-9]{1,3})$')
TAMANO = re.compile(r'^([0-9]+(?:\.[0-9]+)?)([KMGT]?)$')
EN_MB = {'': 1 / (1024 * 1024), 'K': 1 / 1024, 'M': 1, 'G': 1024, 'T': 1024 * 1024}
MAS_MB = 2 ** 40                # el disco o la memoria de una virtual, en MB (1 EB): más no es de verdad
MAS_CPU = 9999                  # Maquina.cpu: max_digits=6, decimal_places=2
# el tipo de sistema de la configuración, en lo que se apunta como sistema detectado (para la cola). En las QEMU, la
# familia (win10 también es Windows Server 2016 y 2019)
SISTEMA_QEMU = {'l24': 'Linux', 'l26': 'Linux', 'solaris': 'Solaris', 'wxp': 'Windows', 'w2k': 'Windows',
                'w2k3': 'Windows', 'w2k8': 'Windows', 'wvista': 'Windows', 'win7': 'Windows', 'win8': 'Windows',
                'win10': 'Windows', 'win11': 'Windows'}
SISTEMA_LXC = {'debian': 'Debian', 'ubuntu': 'Ubuntu', 'centos': 'CentOS', 'fedora': 'Fedora', 'opensuse': 'openSUSE',
               'archlinux': 'Arch Linux', 'alpine': 'Alpine Linux', 'gentoo': 'Gentoo', 'nixos': 'NixOS',
               'devuan': 'Devuan'}
# lo que queda de plazo (segundos) por debajo de lo cual ya no se pregunta a los agentes: lo que falta es lo
# imprescindible, la configuración de cada virtual
RESERVA = 60
# y por debajo de lo cual ya no se pide la configuración de otra virtual: no daría tiempo
MARGEN = 1
# lo que dice que el nodo de una virtual no responde: no ha respondido nada (0) o Proxmox VE no ha llegado a él (595 y
# 596: los códigos de su proxy cuando el nodo no responde o corta)
NODO_NO_RESPONDE = (0, 595, 596)
# preguntas a los agentes seguidas que no responden (no que digan que no hay agente): las siguientes ya no se hacen
SIN_RESPUESTA = 3

TOKEN_RECHAZADO = ('rechaza el token (401): el ID o el secreto no valen, o el token ha caducado o se ha borrado. '
                   'Revisa el perfil')
SIN_PERMISO = ('no deja leer al token (403): le falta permiso. Dale el rol PVEAuditor en «/» (si el token tiene '
               'separados sus privilegios, también al token)')


def permitida(metodo, ruta):
    """¿Se le puede pedir eso? Solo GET de una de RUTAS, entera (fullmatch: con match, el «$» deja pasar un salto de
    línea al final)."""
    return metodo == 'GET' and any(r.fullmatch(ruta) for r in RUTAS)


class _Opcional(Exception):
    """Lo que no ha podido dar una pregunta opcional (la configuración de una virtual, su agente): estado = el HTTP (0
    si no ha respondido)."""

    def __init__(self, estado):
        super().__init__(estado)
        self.estado = estado


class _SinPlazo(Exception):
    """Una pregunta opcional, cortada porque se ha acabado el plazo de la lectura: lo que falta se queda sin leer, y lo
    leído vale."""


class Cliente:
    """Lee un clúster de Proxmox VE con un acceso (acceso.Acceso de tipo PROXMOX). transporte: lo que manda las
    peticiones (pide(método, ruta, cuerpo, cabeceras) -> (estado, bytes), y cierra()): el de verdad es una
    api_https.Sesion con el servidor del acceso; en las pruebas, uno que contesta lo que se quiera. El plazo del acceso
    empieza a contar al crearlo."""

    def __init__(self, acceso, transporte=None):
        acceso.comprueba()
        self.acceso = acceso
        self.destino = acceso.destino()
        self.transporte = transporte or api_https.Sesion(self.destino, maximo=A.MAXIMO_RESPUESTA)
        self._cabeceras = {'Authorization': f'PVEAPIToken={acceso.usuario}={acceso.secreto}',
                           'Accept': 'application/json'}
        self._sin_agente = ''           # por qué ya no se pregunta a los agentes ('' = se pregunta)
        self._seguidas = 0              # preguntas a los agentes seguidas sin respuesta
        self._nodos_caidos = set()      # los nodos que no están en línea o no dan la configuración de sus virtuales

    # ------------------------------------------------------------------ lo que sale
    def _pide(self, ruta, opcional=False):
        """El «data» del JSON de un GET a esa ruta. ErrorHipervisor si no se puede (con opcional, _Opcional si la API
        responde con un error: lo que no se pide más que para completar)."""
        if not permitida('GET', ruta):
            raise A.ErrorHipervisor('eso no está en lo que la aplicación puede pedir a Proxmox VE (solo lee: la '
                                    'versión, el clúster, los nodos y las virtuales con su configuración)')
        try:
            estado, datos = self.transporte.pide('GET', ruta, None, self._cabeceras)
        except (api_https.CertificadoNoValido, api_https.DestinoNoPermitido) as e:
            # el certificado, o la IP a la que lleva el servidor: nunca es de una sola virtual, se para la lectura
            raise A.de_https(e, (self.acceso.secreto,)) from None
        except api_https.ErrorHTTPS as e:
            if opcional:
                if self._sin_tiempo(0):
                    raise _SinPlazo from None       # se ha acabado el plazo: lo que falta, sin leer
                raise _Opcional(0) from None        # no responde (esa virtual, su nodo o su agente)
            raise A.de_https(e, (self.acceso.secreto,)) from None
        if estado == 401:
            raise A.ErrorHipervisor(TOKEN_RECHAZADO, corregir=A.TOKEN_NO_VALE)
        if opcional and estado != 200:
            raise _Opcional(estado)
        if estado == 403:
            raise A.ErrorHipervisor(SIN_PERMISO, corregir=A.SIN_PERMISO[A.PROXMOX])
        if 300 <= estado < 400:
            raise A.ErrorHipervisor(f'responde con una redirección (HTTP {estado}), que no se sigue: ¿es ese el puerto '
                                    'de su API (8006)?')
        if estado != 200:
            raise A.ErrorHipervisor(f'responde HTTP {estado} al pedirle {ruta.removeprefix("/api2/json")}')
        valor = A.json_de(datos, ruta.removeprefix('/api2/json'))
        if not isinstance(valor, dict) or 'data' not in valor:
            raise A.ErrorHipervisor('su respuesta no es la de la API de Proxmox VE (no trae «data»): ¿es ese el '
                                    'servidor y el puerto (8006)?')
        return valor['data']

    # ------------------------------------------------------------------ la lectura
    def lee(self, ligera=False, pedidos=None):
        """Lectura del clúster entero. ligera (para Probar): sin la configuración ni los agentes de cada virtual.
        pedidos: cuándo se pidió la de cada una (lectura.en_orden)."""
        try:
            return self._lee(ligera, pedidos)
        finally:
            self.transporte.cierra()

    def _lee(self, ligera, pedidos=None):
        version = self._pide('/api2/json/version')
        lectura = Lectura('proxmox')
        if isinstance(version, dict):
            numero = A.texto(version.get('version'), 40)
            lectura.version = f'Proxmox VE {numero}' if numero else 'Proxmox VE'
        estado = A.lista(self._pide('/api2/json/cluster/status'), A.MAS_HOSTS + 1, 'nodos y clústeres')
        nodos = A.lista(self._pide('/api2/json/nodes'), A.MAS_HOSTS, 'nodos')
        lectura.nombre, lectura.hosts = self._hosts(estado, nodos)
        recursos = A.lista(self._pide('/api2/json/cluster/resources?type=vm'), A.MAS_VIRTUALES, 'virtuales')
        for r in recursos:
            if not isinstance(r, dict) or r.get('type') not in ('qemu', 'lxc'):
                continue
            if A.numero(r.get('template'), 0, 1) == 1:
                lectura.plantillas += 1
                continue
            virtual = _virtual(r)
            if virtual is not None:
                lectura.virtuales.append(virtual)
        if not ligera:
            self._configuraciones(lectura, pedidos)
        return lectura

    def _sin_tiempo(self, margen=MARGEN):
        """¿Queda menos de `margen` segundos del plazo de la lectura?"""
        queda = self.destino.queda()
        return queda is not None and queda <= margen

    def _configuraciones(self, lectura, pedidos=None):
        """La configuración de cada virtual (y lo que diga su agente), mientras quede plazo, empezando por las que
        nunca se han pedido y luego por las que hace más (lectura.en_orden): las que faltan al acabarse, sin ella (un
        aviso las nombra; la siguiente ronda empieza por ellas); lo leído vale."""
        self._nodos_caidos = {h.id for h in lectura.hosts if h.conectado is False}
        sin_configuracion, sin_tiempo = 0, []
        orden = en_orden(lectura.virtuales, pedidos)
        for n, virtual in enumerate(orden):
            if self._sin_tiempo():
                sin_tiempo = orden[n:]
                break
            try:
                if not self._configuracion(virtual):
                    sin_configuracion += 1
            except _SinPlazo:
                if virtual.completa:
                    lectura.pedidas.append(virtual.clave)
                sin_tiempo = [v for v in orden[n:] if not v.completa]
                break
            lectura.pedidas.append(virtual.clave)
        if sin_configuracion:
            lectura.avisos.append(f'No se ha podido leer la configuración de {sin_configuracion} '
                                  f'virtual{"es" if sin_configuracion != 1 else ""} (¿su nodo no responde?): se '
                                  'quedan sin sus MACs ni su disco en esta lectura.')
        if sin_tiempo:
            n = len(sin_tiempo)
            lectura.avisos.append(f'Se ha acabado el plazo de la lectura ({self.acceso.plazo:g} s) antes de leer la '
                                  f'configuración de {n} virtual{"es" if n != 1 else ""} '
                                  f'({nombres((v.nombre for v in sin_tiempo), n)}): se quedan sin sus MACs ni su '
                                  'disco en esta lectura. Lo demás se ha leído y se guarda.')
        if self._sin_agente:
            lectura.avisos.append(self._sin_agente)

    @staticmethod
    def _hosts(estado, nodos):
        """(el nombre del clúster, [Host]) de /cluster/status y /nodes. Un nodo suelto (sin clúster) se llama como
        él."""
        nombre, ips = '', {}
        for e in estado:
            if not isinstance(e, dict):
                continue
            if e.get('type') == 'cluster':
                nombre = A.texto(e.get('name'))
            elif e.get('type') == 'node':
                ip = _ip(e.get('ip'))
                if ip:
                    ips[A.texto(e.get('name'), 63)] = ip
        hosts = []
        for n in nodos:
            if not isinstance(n, dict):
                continue
            nodo = A.texto(n.get('node'), 253)
            if not ES_NODO.fullmatch(nodo) or any(h.id == nodo for h in hosts):
                continue
            estado_nodo = A.texto(n.get('status'), 20)
            hosts.append(Host(id=nodo, nombre=nodo, ip=ips.get(nodo, ''),
                              conectado=None if not estado_nodo else estado_nodo == 'online'))
        if not nombre and len(hosts) == 1:
            nombre = hosts[0].nombre
        return nombre, hosts

    def _configuracion(self, virtual):
        """Pone en la virtual lo de su configuración (sus MACs, sus discos, su sistema) y, si está encendida, las IPs
        que da su agente. ¿Se ha podido leer?"""
        if virtual.host in self._nodos_caidos:
            return False                # su nodo no responde: cada pregunta esperaría lo suyo para nada
        ruta = f'/api2/json/nodes/{virtual.host}/{virtual.clase}/{virtual.id}/config'
        try:
            config = self._pide(ruta, opcional=True)
        except _Opcional as e:
            if e.estado in NODO_NO_RESPONDE:
                self._nodos_caidos.add(virtual.host)
            return False
        if not isinstance(config, dict):
            return False
        virtual.completa = True
        virtual.tarjetas = _tarjetas(config)
        virtual.disco_mb = _disco(config, DISCO_QEMU if virtual.clase == 'qemu' else DISCO_LXC)
        tipo = A.texto(config.get('ostype'), 20).lower()
        virtual.sistema = (SISTEMA_QEMU if virtual.clase == 'qemu' else SISTEMA_LXC).get(tipo, '')
        if virtual.clase == 'lxc':
            virtual.nombre_dns = A.texto(config.get('hostname'), 253)
        if virtual.encendida and virtual.tarjetas and _con_agente(virtual, config):
            self._ips(virtual)
        return True

    def _ips(self, virtual):
        """Las IPs de dentro de una virtual encendida (su agente QEMU o las interfaces de su LXC), si se puede: lo que
        no sale bien es normal y no para nada."""
        queda = self.destino.queda()
        if self._sin_agente or (queda is not None and queda < RESERVA):
            if not self._sin_agente:
                self._sin_agente = ('Se ha acabado el tiempo para preguntar a los agentes de las virtuales: algunas se '
                                    'quedan sin sus IPs.')
            return
        if virtual.clase == 'qemu':
            ruta = f'/api2/json/nodes/{virtual.host}/qemu/{virtual.id}/agent/network-get-interfaces'
        else:
            ruta = f'/api2/json/nodes/{virtual.host}/lxc/{virtual.id}/interfaces'
        try:
            datos = self._pide(ruta, opcional=True)
        except _Opcional as e:
            if e.estado == 403:
                self._sin_agente = ('El token no puede leer los agentes de las virtuales (403): se quedan sin sus IPs. '
                                    'Es normal con solo PVEAuditor; lo demás se lee igual.')
            elif e.estado == 0:
                self._seguidas += 1
                if self._seguidas >= SIN_RESPUESTA:
                    self._sin_agente = ('Los agentes de las virtuales no responden: se han dejado de preguntar en esta '
                                        'lectura (algunas se quedan sin sus IPs).')
            return
        self._seguidas = 0
        ips = _ips_qemu(datos) if virtual.clase == 'qemu' else _ips_lxc(datos)
        for tarjeta in virtual.tarjetas:
            tarjeta.ips = ips.get(tarjeta.mac, [])


# ---------------------------------------------------------------------------------------------------- lo que llega
def _ip(valor):
    """La IP de un texto de la API, si lo es y es de un equipo (ni de bucle local, ni de enlace local, ni sin
    especificar, ni de multidifusión); '' si no."""
    texto = A.texto(valor, 50)
    try:
        ip = ipaddress.ip_interface(texto).ip if '/' in texto else ipaddress.ip_address(texto)
    except ValueError:
        return ''
    if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        return ''
    return str(ip)


def _mb(bytes_, maximo=MAS_MB):
    """MB (redondeando hacia abajo) de unos bytes de la API; None si no es un número que valga."""
    n = A.numero(bytes_, 0, maximo * 1024 * 1024)
    return None if n is None else n // (1024 * 1024)


def _virtual(r):
    """La Virtual de una fila de /cluster/resources (None si no trae un VMID y un nodo que valgan). Sin su disco: el
    «maxdisk» de aquí es solo el de arranque (en un LXC, su rootfs), y el disco es la suma de todos (_configuracion)."""
    vmid = A.numero(r.get('vmid'), 1, VMID_MAXIMO)
    nodo = A.texto(r.get('node'), 253)
    if vmid is None or not ES_NODO.fullmatch(nodo):
        return None
    estado = A.texto(r.get('status'), 30)
    cpu = A.numero(r.get('maxcpu'), 1, MAS_CPU)
    memoria = _mb(r.get('maxmem'))
    return Virtual(id=str(vmid), nombre=A.texto(r.get('name')) or f'VM {vmid}', host=nodo, clase=r['type'],
                   encendida={'running': True, 'stopped': False}.get(estado), estado=estado,
                   cpu=Decimal(cpu) if cpu is not None else None, memoria_mb=memoria or None)


def _partes(valor):
    """{clave: valor} de una línea de la configuración («virtio=00:00:5E:00:53:01,bridge=vmbr0,firewall=1»); lo que
    va sin «=» (el volumen de un disco: «local-lvm:vm-100-disk-0»), con la clave ''."""
    salida = {}
    for trozo in A.texto(valor, 1000).split(','):
        clave, igual, dato = trozo.partition('=')
        if igual:
            salida.setdefault(clave.strip().lower(), dato.strip())
        else:
            salida.setdefault('', clave.strip())
    return salida


def _tarjetas(config):
    """Las tarjetas de red de la configuración (net0, net1...), en su orden: la MAC es la de «hwaddr» (LXC), la de
    «macaddr» o la del modelo de tarjeta (QEMU: «virtio=MAC»)."""
    salida = []
    tarjetas = [c for c in config if TARJETA.fullmatch(str(c))]
    for clave in sorted(tarjetas, key=lambda c: int(TARJETA.fullmatch(c).group(1))):
        partes = _partes(config[clave])
        mac = A.mac(partes.get('hwaddr') or partes.get('macaddr') or '')
        if not mac:
            mac = next((A.mac(v) for k, v in partes.items() if k and A.mac(v)), '')
        if mac and all(t.mac != mac for t in salida):
            salida.append(Tarjeta(mac))
        if len(salida) >= A.MAS_TARJETAS:
            break
    return salida


def _disco(config, discos):
    """El tamaño de sus discos (size=), sumado, en MB; None si no dice el de ninguno. Sin los CD-ROM."""
    total, alguno = 0, False
    for clave in [c for c in config if discos.fullmatch(str(c))][:A.MAS_DISCOS]:
        partes = _partes(config[clave])
        if partes.get('media') == 'cdrom' or partes.get('') == 'none':
            continue
        m = TAMANO.fullmatch(partes.get('size', ''))
        if m is None:
            continue
        total += int(Decimal(m.group(1)) * Decimal(EN_MB[m.group(2)]))
        alguno = True
    return min(total, MAS_MB) if alguno else None


def _con_agente(virtual, config):
    """¿Se le pregunta al agente? Un LXC, siempre (sus interfaces las da Proxmox VE); una QEMU, si tiene el agente
    activado en su configuración («agent: 1» o «agent: enabled=1,...»)."""
    if virtual.clase == 'lxc':
        return True
    partes = _partes(config.get('agent', ''))
    return partes.get('') == '1' or partes.get('enabled') == '1'


def _ips_qemu(datos):
    """{MAC: [IP]} de agent/network-get-interfaces (las IPs de cada tarjeta, sin las de bucle local ni de enlace
    local)."""
    resultado = datos.get('result') if isinstance(datos, dict) else None
    salida = {}
    for i in resultado if isinstance(resultado, list) else ():
        if not isinstance(i, dict):
            continue
        mac = A.mac(i.get('hardware-address'))
        direcciones = i.get('ip-addresses')
        if not mac or not isinstance(direcciones, list):
            continue
        ips = [_ip(d.get('ip-address')) for d in direcciones[:A.MAS_TARJETAS] if isinstance(d, dict)]
        salida.setdefault(mac, []).extend(ip for ip in ips if ip)
    return salida


def _ips_lxc(datos):
    """{MAC: [IP]} de las interfaces de un LXC («inet»: «192.0.2.5/24», o varias)."""
    salida = {}
    for i in datos if isinstance(datos, list) else ():
        if not isinstance(i, dict):
            continue
        mac = A.mac(i.get('hwaddr'))
        if not mac:
            continue
        for campo in ('inet', 'inet6'):
            valor = i.get(campo)
            for texto in (valor if isinstance(valor, list) else [valor])[:A.MAS_TARJETAS]:
                ip = _ip(texto)
                if ip:
                    salida.setdefault(mac, []).append(ip)
    return salida


def lee(acceso, cluster='', ligera=False, transporte=None, unico=True, pedidos=None):
    """Lee el clúster de Proxmox VE del acceso (cluster y unico: el nombre del clúster del inventario y si es el único
    con el perfil, que en Proxmox VE no hacen falta: un perfil lee un clúster entero y va en uno solo; pedidos: cuándo
    se pidió la configuración de cada virtual, lectura.en_orden). Lo llama la ronda en un hilo (no es asíncrono)."""
    return Cliente(acceso, transporte).lee(ligera=ligera, pedidos=pedidos)
