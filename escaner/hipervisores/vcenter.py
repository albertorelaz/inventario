"""
La API REST de vCenter (la de /api, de vCenter 7.0 U2 en adelante), solo para leer: los hosts y las máquinas virtuales
de un clúster, con una cuenta con el rol «Read-only» y su contraseña. Un ESXi suelto no tiene esta API: se lee a
través de su vCenter.

- La sesión: POST /api/session con el usuario y la contraseña (autenticación HTTP básica), que da el ID de la sesión;
  con él (cabecera vmware-api-session-id), las lecturas; al acabar, haya ido bien o no, DELETE /api/session la cierra
  (con su propio plazo, CIERRE: aunque se haya acabado el de la lectura). Es lo único que no es un GET: todo lo que sale
  pasa por Cliente._pide(), que no deja pedir otra cosa (una prueba lo comprueba). Los ID de la ruta de cada host o
  virtual salen de lo que ha dicho la propia API, y antes de ponerlos en una ruta se comprueba que son un ID de vCenter
  (letras, cifras y guiones).
- Se leen los clústeres (/api/vcenter/cluster) y se queda el que se llama como el del inventario (sin mirar mayúsculas)
  o, si vCenter tiene uno solo y el perfil no lo tiene otro clúster del inventario (unico), ese; los hosts y las
  virtuales de ese clúster (/api/vcenter/host y /api/vcenter/vm, con ?clusters=); en qué host está cada virtual
  (/api/vcenter/vm?hosts=, uno por host); y de cada virtual, su detalle (/api/vcenter/vm/{vm}: sus vCPU, su memoria, sus
  discos, sus tarjetas con su MAC, si está encendida y su UUID de instancia, que es su ID estable). Los hosts que no
  están en un clúster no se leen. Una virtual sin su detalle (no se ha podido leer, o se ha acabado el plazo de la
  lectura antes) se queda con lo de la lista, sin su UUID, sus MACs ni su disco (Virtual.completa), con un aviso que la
  nombra; lo leído vale (y su enlace se encuentra por su ID de vCenter, Virtual.ref).
- Lo de dentro, solo de las encendidas y si se puede: el sistema y el nombre (guest/identity) y las IPs de cada tarjeta
  (guest/networking/interfaces), que da VMware Tools. Que no esté instalado o no responda es normal: esa virtual se
  queda sin ello. Se deja de preguntar si queda poco plazo (RESERVA) o si la cuenta no tiene permiso.
"""
import base64
import ipaddress
import re
from decimal import Decimal

from .. import api_https
from . import acceso as A
from .lectura import Host, Lectura, Tarjeta, Virtual, en_orden, nombres

ID = r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,78}[A-Za-z0-9])?'
ES_ID = re.compile(f'^{ID}$')
# lo único que se le pide: (método, ruta entera)
RUTAS = tuple((metodo, re.compile(f'^/api/{r}$')) for metodo, r in (
    ('POST', 'session'),
    ('DELETE', 'session'),
    ('GET', 'vcenter/cluster'),
    ('GET', rf'vcenter/host\?clusters={ID}'),
    ('GET', rf'vcenter/vm\?clusters={ID}'),
    ('GET', rf'vcenter/vm\?hosts={ID}'),
    ('GET', 'vcenter/host'),
    ('GET', 'vcenter/vm'),
    ('GET', rf'vcenter/vm/{ID}'),
    ('GET', rf'vcenter/vm/{ID}/guest/identity'),
    ('GET', rf'vcenter/vm/{ID}/guest/networking/interfaces'),
))
LARGO_SESION = 200
MAS_CLUSTERES = 1000
MAS_CPU = 9999
MAS_MB = 2 ** 40
RESERVA = 60                    # como proxmox.RESERVA
MARGEN = 1                      # como proxmox.MARGEN
CIERRE = 5                      # el plazo de cerrar la sesión (segundos, como mucho la espera del perfil)
SIN_RESPUESTA = 3               # como proxmox.SIN_RESPUESTA
# el sistema de su configuración (guest_OS, «UBUNTU_64»), por cómo empieza, si VMware Tools no dice el suyo
SISTEMAS = (('WINDOWS', 'Windows'), ('UBUNTU', 'Ubuntu'), ('DEBIAN', 'Debian'), ('RHEL', 'Red Hat Enterprise Linux'),
            ('CENTOS', 'CentOS'), ('ROCKY', 'Rocky Linux'), ('ALMALINUX', 'AlmaLinux'), ('ORACLE', 'Oracle Linux'),
            ('SLES', 'SUSE Linux Enterprise'), ('OPENSUSE', 'openSUSE'), ('FEDORA', 'Fedora'),
            ('FREEBSD', 'FreeBSD'), ('DARWIN', 'macOS'), ('SOLARIS', 'Solaris'), ('VMWARE_PHOTON', 'Photon OS'),
            ('OTHER_LINUX', 'Linux'), ('OTHER_3X_LINUX', 'Linux'), ('OTHER_4X_LINUX', 'Linux'),
            ('OTHER_5X_LINUX', 'Linux'), ('OTHER_6X_LINUX', 'Linux'), ('OTHER_26X_LINUX', 'Linux'),
            ('OTHER_24X_LINUX', 'Linux'))

CUENTA_RECHAZADA = ('rechaza el usuario o la contraseña (401): revisa el perfil, y que la cuenta exista, no esté '
                    'bloqueada y su contraseña no haya caducado')
SIN_PERMISO = ('no deja leer a la cuenta (403): le falta permiso. Dale el rol «Read-only» en la raíz de vCenter, '
               'propagado a los hijos')
CLUSTER_IGUAL = ('pon al clúster del inventario el nombre que tiene en vCenter, con sus mayúsculas (o cámbiaselo en '
                 'vCenter a uno de los que se llaman igual)')
SIN_API = ('no tiene la API REST de vCenter (/api, de vCenter 7.0 U2 en adelante): ¿es un vCenter? Un ESXi suelto no '
           'la tiene: se lee a través de su vCenter')


def clave_del_nombre(nombre):
    """El nombre de un clúster como se compara con los de vCenter: sin mirar mayúsculas ni espacios de más. Dos
    clústeres del inventario con el mismo perfil y la misma clave leerían el mismo de vCenter (ronda.prepara y
    maquinas.models.Cluster.clean no lo dejan)."""
    return ' '.join((nombre or '').split()).lower()


def permitida(metodo, ruta):
    """¿Se le puede pedir eso? Solo lo de RUTAS, entero (como proxmox.permitida): GET para leer, y POST y DELETE de
    /api/session."""
    return any(metodo == m and r.fullmatch(ruta) for m, r in RUTAS)


class _Opcional(Exception):
    """Lo que no ha podido dar una pregunta opcional (lo de dentro de una virtual): estado = el HTTP (0 si no ha
    respondido)."""

    def __init__(self, estado):
        super().__init__(estado)
        self.estado = estado


class _SinPlazo(Exception):
    """Una pregunta opcional, cortada porque se ha acabado el plazo de la lectura (como proxmox._SinPlazo)."""


class Cliente:
    """Lee un clúster de vCenter con un acceso (acceso.Acceso de tipo VCENTER). transporte: como en
    proxmox.Cliente, y con con_plazo(segundos), que le pone otro plazo (para cerrar la sesión). El plazo del acceso
    empieza a contar al crearlo."""

    def __init__(self, acceso, transporte=None):
        acceso.comprueba()
        self.acceso = acceso
        self.destino = acceso.destino()
        self.transporte = transporte or api_https.Sesion(self.destino, maximo=A.MAXIMO_RESPUESTA)
        self._sesion = ''
        self._sin_dentro = ''           # por qué ya no se pregunta lo de dentro ('' = se pregunta)
        self._seguidas = 0

    @property
    def _secretos(self):
        return (self.acceso.secreto, self._sesion)

    # ------------------------------------------------------------------ lo que sale
    def _manda(self, metodo, ruta, cabeceras):
        """(estado HTTP, cuerpo) de una petición de RUTAS; ErrorHipervisor si es otra o no se puede mandar."""
        if not permitida(metodo, ruta):
            raise A.ErrorHipervisor('eso no está en lo que la aplicación puede pedir a vCenter (solo lee: los '
                                    'clústeres, sus hosts y sus virtuales)')
        try:
            return self.transporte.pide(metodo, ruta, None, cabeceras)
        except api_https.ErrorHTTPS as e:
            raise A.de_https(e, self._secretos) from None

    def _abre(self):
        """Abre la sesión (POST /api/session con el usuario y la contraseña) y se queda con su ID."""
        par = f'{self.acceso.usuario}:{self.acceso.secreto}'.encode('utf-8')
        cabeceras = {'Authorization': f'Basic {base64.b64encode(par).decode("ascii")}', 'Accept': 'application/json'}
        estado, datos = self._manda('POST', '/api/session', cabeceras)
        if estado == 401:
            raise A.ErrorHipervisor(CUENTA_RECHAZADA, corregir=A.CUENTA_NO_VALE)
        if estado == 403:
            raise A.ErrorHipervisor(SIN_PERMISO, corregir=A.SIN_PERMISO[A.VCENTER])
        if estado in (404, 405):
            raise A.ErrorHipervisor(SIN_API, corregir=A.PERFIL)
        if 300 <= estado < 400:
            raise A.ErrorHipervisor(f'responde con una redirección (HTTP {estado}), que no se sigue: ¿es ese el '
                                    'servidor de vCenter y el puerto de su HTTPS (443)?')
        if estado not in (200, 201):
            raise A.ErrorHipervisor(f'responde HTTP {estado} al abrir la sesión')
        sesion = A.json_de(datos, 'abrir la sesión')
        if (not isinstance(sesion, str) or not sesion or len(sesion) > LARGO_SESION or not sesion.isascii()
                or not sesion.isprintable() or any(c.isspace() for c in sesion)):
            raise A.ErrorHipervisor('al abrir la sesión no da un ID de sesión que valga: ¿es un vCenter?')
        self._sesion = sesion

    def _cierra(self):
        """Cierra la sesión (DELETE /api/session), si se abrió: lo que pase al cerrarla no cambia la lectura."""
        if not self._sesion:
            return
        try:
            # con su propio plazo: si la lectura ha acabado por el suyo, la sesión se cierra igual
            self.transporte.con_plazo(min(self.destino.espera, CIERRE))
            self._manda('DELETE', '/api/session', {'vmware-api-session-id': self._sesion})
        except A.ErrorHipervisor:
            pass
        finally:
            self._sesion = ''

    def _pide(self, ruta, opcional=False):
        """El JSON de un GET a esa ruta, con la sesión abierta. ErrorHipervisor si no se puede (con opcional,
        _Opcional si vCenter responde con un error o no responde: lo que no se pide más que para completar)."""
        try:
            estado, datos = self._manda('GET', ruta, {'vmware-api-session-id': self._sesion,
                                                      'Accept': 'application/json'})
        except A.ErrorHipervisor as e:
            # el certificado o la IP a la que lleva el servidor (de la configuración) paran la lectura
            if opcional and not e.certificado and not e.corregir:
                if self._sin_tiempo(0):
                    raise _SinPlazo from None       # se ha acabado el plazo: lo que falta, sin leer
                raise _Opcional(0) from None
            raise
        if opcional and estado != 200:
            raise _Opcional(estado)
        if estado == 401:
            raise A.ErrorHipervisor('ha cerrado la sesión a media lectura (401): se vuelve a intentar en la ronda '
                                    'siguiente')
        if estado == 403:
            raise A.ErrorHipervisor(SIN_PERMISO, corregir=A.SIN_PERMISO[A.VCENTER])
        if 300 <= estado < 400:
            raise A.ErrorHipervisor(f'responde con una redirección (HTTP {estado}), que no se sigue')
        if estado != 200:
            raise A.ErrorHipervisor(f'responde HTTP {estado} al pedirle {ruta.removeprefix("/api")}'
                                    + (': ¿tiene el clúster más de 4000 virtuales?' if estado == 400 and '/vm?' in ruta
                                       else ''))
        return A.json_de(datos, ruta.removeprefix('/api'))

    # ------------------------------------------------------------------ la lectura
    def lee(self, cluster='', ligera=False, unico=True, pedidos=None):
        """Lectura del clúster de vCenter que se llama `cluster` (sin mirar mayúsculas) o, si tiene uno solo y el
        clúster del inventario es el único con el perfil (unico), ese. ligera (para Probar): sin el detalle de cada
        virtual; sin `cluster`, con varios, los hosts y las virtuales de todo vCenter. pedidos: cuándo se pidió el
        detalle de cada virtual (lectura.en_orden)."""
        try:
            self._abre()
            return self._lee(cluster, ligera, unico, pedidos)
        finally:
            try:
                self._cierra()
            finally:
                self.transporte.cierra()

    def _lee(self, cluster, ligera, unico, pedidos=None):
        lectura = Lectura('vmware', version='vCenter')
        clusteres = {}
        for c in A.lista(self._pide('/api/vcenter/cluster'), MAS_CLUSTERES, 'clústeres'):
            if isinstance(c, dict) and ES_ID.fullmatch(A.texto(c.get('cluster'), 80)):
                clusteres[A.texto(c.get('cluster'), 80)] = A.texto(c.get('name')) or A.texto(c.get('cluster'))
        lectura.clusteres = sorted(clusteres.values(), key=str.lower)
        elegido = self._elige(clusteres, cluster, ligera, unico)
        if elegido is None:
            filtro = ''
            lectura.nombre = ''
        else:
            filtro = f'?clusters={elegido}'
            lectura.nombre = clusteres[elegido]
            if cluster and lectura.nombre.lower() != ' '.join(cluster.split()).lower():
                lectura.avisos.append(f'En vCenter se llama «{lectura.nombre}» (es el único que tiene).')
        lectura.hosts = self._hosts(filtro)
        lista = A.lista(self._pide(f'/api/vcenter/vm{filtro}'), A.MAS_VIRTUALES, 'virtuales')
        for v in lista:
            virtual = _virtual(v)
            if virtual is not None:
                lectura.virtuales.append(virtual)
        if ligera:
            return lectura
        # en qué host está cada una: una lista por host (la de las virtuales no lo dice)
        donde = {}
        for host in lectura.hosts:
            for v in A.lista(self._pide(f'/api/vcenter/vm?hosts={host.id}'), A.MAS_VIRTUALES, 'virtuales'):
                if isinstance(v, dict):
                    donde.setdefault(A.texto(v.get('vm'), 80), host.id)
        for virtual in lectura.virtuales:
            virtual.host = donde.get(virtual.ref, '')
        self._detalles(lectura, pedidos)
        return lectura

    def _sin_tiempo(self, margen=MARGEN):
        """¿Queda menos de `margen` segundos del plazo de la lectura?"""
        queda = self.destino.queda()
        return queda is not None and queda <= margen

    def _detalles(self, lectura, pedidos=None):
        """El detalle de cada virtual (y lo que dé VMware Tools), mientras quede plazo, empezando por las que nunca
        se han pedido y luego por las que hace más (lectura.en_orden): las que faltan al acabarse, o cuyo detalle no se
        puede leer, sin él (un aviso las nombra; la siguiente ronda empieza por ellas); lo leído vale."""
        sin_tiempo = []
        orden = en_orden(lectura.virtuales, pedidos)
        for n, virtual in enumerate(orden):
            if self._sin_tiempo():
                sin_tiempo = orden[n:]
                break
            try:
                self._detalle(virtual)
            except _SinPlazo:
                if virtual.completa:
                    lectura.pedidas.append(virtual.clave)
                sin_tiempo = [v for v in orden[n:] if not v.completa]
                break
            lectura.pedidas.append(virtual.clave)
        cortadas = {id(v) for v in sin_tiempo}
        sin_detalle = [v for v in lectura.virtuales if not v.completa and id(v) not in cortadas]
        if sin_detalle:
            n = len(sin_detalle)
            lectura.avisos.append(f'No se ha podido leer el detalle de {n} virtual{"es" if n != 1 else ""} '
                                  f'({nombres((v.nombre for v in sin_detalle), n)}): se quedan sin sus MACs ni su '
                                  'disco en esta lectura, y sin su UUID (su enlace con el inventario no cambia).')
        if sin_tiempo:
            n = len(sin_tiempo)
            lectura.avisos.append(f'Se ha acabado el plazo de la lectura ({self.acceso.plazo:g} s) antes de leer el '
                                  f'detalle de {n} virtual{"es" if n != 1 else ""} '
                                  f'({nombres((v.nombre for v in sin_tiempo), n)}): se quedan sin sus MACs ni su '
                                  'disco en esta lectura, y sin su UUID (su enlace con el inventario no cambia). Lo '
                                  'demás se ha leído y se guarda.')
        if self._sin_dentro:
            lectura.avisos.append(self._sin_dentro)

    def _elige(self, clusteres, nombre, ligera, unico=True):
        """El ID del clúster de vCenter que se lee: el que se llama `nombre` (sin mirar mayúsculas ni espacios de más;
        si vCenter tiene varios así, el que se llama exactamente igual, y si no hay uno, ErrorHipervisor: no se sabe
        cuál es) o, si tiene uno solo, ese, salvo que el perfil lo tengan varios clústeres del inventario (no unico:
        cada uno leería el mismo y se quitarían sus hosts y sus virtuales en cada ronda). Sin ninguno que valga,
        ErrorHipervisor (de la configuración) o, en una lectura ligera sin nombre, None (todo vCenter)."""
        buscado = clave_del_nombre(nombre)
        iguales = [id_ for id_, n in clusteres.items() if buscado and clave_del_nombre(n) == buscado]
        if len(iguales) > 1:
            exactos = [id_ for id_ in iguales if clusteres[id_] == ' '.join(nombre.split())]
            if len(exactos) == 1:
                return exactos[0]
            lista = ', '.join(f'«{clusteres[i]}»' for i in sorted(iguales, key=lambda i: clusteres[i]))
            raise A.ErrorHipervisor(f'vCenter tiene {len(iguales)} clústeres que se llaman «{nombre}» sin mirar '
                                    f'mayúsculas ({lista}): no se sabe cuál es este', corregir=CLUSTER_IGUAL)
        if iguales:
            return iguales[0]
        if len(clusteres) == 1 and (unico or not buscado):
            return next(iter(clusteres))
        if ligera and not buscado:
            return None
        if not clusteres:
            raise A.ErrorHipervisor('vCenter no tiene ningún clúster (o la cuenta no ve ninguno): sus hosts sueltos no '
                                    'se leen', corregir=A.SIN_PERMISO[A.VCENTER])
        nombres = sorted(clusteres.values(), key=str.lower)
        lista = ', '.join(f'«{n}»' for n in nombres[:20]) + (f' y {len(nombres) - 20} más' if len(nombres) > 20
                                                             else '')
        varios = ('' if unico else ' (el perfil lo tienen varios clústeres del inventario: cada uno lee el de vCenter '
                                   'que se llama como él)')
        raise A.ErrorHipervisor(f'vCenter no tiene un clúster que se llame «{nombre}»; tiene {lista}{varios}',
                                corregir=A.CLUSTER_NO_ESTA)

    def _hosts(self, filtro):
        hosts = []
        for h in A.lista(self._pide(f'/api/vcenter/host{filtro}'), A.MAS_HOSTS, 'hosts'):
            if not isinstance(h, dict):
                continue
            id_ = A.texto(h.get('host'), 80)
            if not ES_ID.fullmatch(id_) or any(x.id == id_ for x in hosts):
                continue
            nombre = A.texto(h.get('name'), 253) or id_
            conexion = A.texto(h.get('connection_state'), 30)
            hosts.append(Host(id=id_, nombre=nombre, ip=_ip(nombre),
                              conectado=None if not conexion else conexion == 'CONNECTED'))
        return hosts

    def _detalle(self, virtual):
        """Pone en la virtual lo de su detalle (sus vCPU, su memoria, sus discos, sus tarjetas, su UUID de instancia)
        y, si está encendida, lo de dentro que dé VMware Tools. Lo que no se puede leer de una sola no para la
        lectura."""
        try:
            d = self._pide(f'/api/vcenter/vm/{virtual.ref}', opcional=True)
        except _Opcional:
            return
        if not isinstance(d, dict):
            return
        identidad = d.get('identity') if isinstance(d.get('identity'), dict) else {}
        # su ID estable, el UUID de instancia ('' si no lo dice: el de vCenter, «vm-101», se repite entre vCenter)
        virtual.id = A.texto(identidad.get('instance_uuid'), A.LARGO_ID)
        virtual.completa = True
        cpu = d.get('cpu') if isinstance(d.get('cpu'), dict) else {}
        memoria = d.get('memory') if isinstance(d.get('memory'), dict) else {}
        n = A.numero(cpu.get('count'), 1, MAS_CPU)
        virtual.cpu = Decimal(n) if n is not None else virtual.cpu
        virtual.memoria_mb = A.numero(memoria.get('size_MiB'), 1, MAS_MB) or virtual.memoria_mb
        virtual.disco_mb = _disco(d.get('disks')) or virtual.disco_mb
        virtual.tarjetas = _tarjetas(d.get('nics'))
        estado = A.texto(d.get('power_state'), 30)
        if estado:
            virtual.estado, virtual.encendida = estado, _encendida(estado)
        virtual.sistema = _sistema(A.texto(d.get('guest_OS'), 60))
        if virtual.encendida:
            self._dentro(virtual)

    def _dentro(self, virtual):
        """Lo que da VMware Tools de una virtual encendida (su sistema, su nombre y las IPs de cada tarjeta), si se
        puede: lo que no sale bien es normal y no para nada."""
        queda = self.destino.queda()
        if self._sin_dentro or (queda is not None and queda < RESERVA):
            if not self._sin_dentro:
                self._sin_dentro = ('Se ha acabado el tiempo para preguntar a VMware Tools: algunas virtuales se '
                                    'quedan sin su sistema y sus IPs.')
            return
        try:
            identidad = self._pide(f'/api/vcenter/vm/{virtual.ref}/guest/identity', opcional=True)
            interfaces = self._pide(f'/api/vcenter/vm/{virtual.ref}/guest/networking/interfaces', opcional=True)
        except _Opcional as e:
            if e.estado == 403:
                self._sin_dentro = ('La cuenta no puede leer lo que da VMware Tools (403): las virtuales se quedan sin '
                                    'su sistema y sus IPs; lo demás se lee igual.')
            elif e.estado == 0:
                self._seguidas += 1
                if self._seguidas >= SIN_RESPUESTA:
                    self._sin_dentro = ('VMware Tools no responde en varias virtuales seguidas: se ha dejado de '
                                        'preguntar en esta lectura.')
            return
        self._seguidas = 0
        if isinstance(identidad, dict):
            nombre = identidad.get('full_name')
            sistema = A.texto(nombre.get('default_message') if isinstance(nombre, dict) else nombre)
            virtual.sistema = sistema or virtual.sistema
            virtual.nombre_dns = A.texto(identidad.get('host_name'), 253)
        ips = _ips(interfaces)
        for tarjeta in virtual.tarjetas:
            tarjeta.ips = ips.get(tarjeta.mac, [])


# ---------------------------------------------------------------------------------------------------- lo que llega
def _ip(valor):
    """La IP de un texto, si lo es y es de un equipo; '' si no (como proxmox._ip)."""
    texto = A.texto(valor, 50)
    try:
        ip = ipaddress.ip_address(texto)
    except ValueError:
        return ''
    if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        return ''
    return str(ip)


def _encendida(estado):
    return {'POWERED_ON': True, 'POWERED_OFF': False}.get(estado)


def _virtual(v):
    """La Virtual de una fila de /api/vcenter/vm (None si no trae un ID que valga). Su ID de vCenter («vm-101») va en
    ref; su ID estable, el UUID de instancia, llega con su detalle (hasta entonces, '')."""
    if not isinstance(v, dict):
        return None
    moref = A.texto(v.get('vm'), 80)
    if not ES_ID.fullmatch(moref):
        return None
    estado = A.texto(v.get('power_state'), 30)
    cpu = A.numero(v.get('cpu_count'), 1, MAS_CPU)
    return Virtual(id='', nombre=A.texto(v.get('name')) or moref, clase='vm', encendida=_encendida(estado),
                   estado=estado, cpu=Decimal(cpu) if cpu is not None else None,
                   memoria_mb=A.numero(v.get('memory_size_MiB'), 1, MAS_MB), ref=moref)


def _disco(discos):
    """La capacidad de sus discos (en bytes en vCenter), sumada, en MB; None si no dice la de ninguno."""
    if not isinstance(discos, dict):
        return None
    total, alguno = 0, False
    for d in list(discos.values())[:A.MAS_DISCOS]:
        n = A.numero(d.get('capacity'), 0, MAS_MB * 1024 * 1024) if isinstance(d, dict) else None
        if n is not None:
            total += n // (1024 * 1024)
            alguno = True
    return min(total, MAS_MB) if alguno and total else None


def _tarjetas(nics):
    """Las tarjetas de red de su detalle (por su clave: «4000», «4001»...), con su MAC."""
    salida = []
    if not isinstance(nics, dict):
        return salida
    for clave in sorted(nics, key=lambda c: (len(str(c)), str(c)))[:A.MAS_TARJETAS]:
        nic = nics[clave]
        mac = A.mac(nic.get('mac_address')) if isinstance(nic, dict) else ''
        if mac and all(t.mac != mac for t in salida):
            salida.append(Tarjeta(mac))
    return salida


def _sistema(guest_os):
    """El sistema de su configuración («UBUNTU_64» → «Ubuntu»); '' si no se sabe."""
    return next((nombre for empieza, nombre in SISTEMAS if guest_os.startswith(empieza)), '')


def _ips(interfaces):
    """{MAC: [IP]} de guest/networking/interfaces."""
    salida = {}
    for i in interfaces if isinstance(interfaces, list) else ():
        if not isinstance(i, dict):
            continue
        mac = A.mac(i.get('mac_address'))
        ip = i.get('ip') if isinstance(i.get('ip'), dict) else {}
        direcciones = ip.get('ip_addresses')
        if not mac or not isinstance(direcciones, list):
            continue
        for d in direcciones[:A.MAS_TARJETAS]:
            if isinstance(d, dict):
                texto = _ip(d.get('ip_address'))
                if texto:
                    salida.setdefault(mac, []).append(texto)
    return salida


def lee(acceso, cluster='', ligera=False, transporte=None, unico=True, pedidos=None):
    """Lee el clúster de vCenter que se llama `cluster` (unico: si es el único clúster del inventario con el perfil;
    pedidos: cuándo se pidió el detalle de cada virtual, lectura.en_orden). Lo llama la ronda en un hilo (no es
    asíncrono)."""
    return Cliente(acceso, transporte).lee(cluster, ligera=ligera, unico=unico, pedidos=pedidos)
