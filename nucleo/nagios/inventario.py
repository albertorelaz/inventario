"""
Qué se exporta a Nagios (Exportacion). Lo lee todo de la base en un número fijo de consultas, sin las claves de los
perfiles de acceso, y lo deja con los textos tal cual: escribe.py los escapa al escribirlos (los nombres de los
objetos, las descripciones de los servicios y las órdenes ya van listos).

- Los equipos: cada máquina activa o apagada con IP principal (sin las averiadas ni las marcadas como «Excluir del
  descubrimiento»; las retiradas no cuentan para nada) y una web por cada nombre de las URL de las aplicaciones y de
  los certificados que no están en ninguna máquina.
- Los servicios: SNMP, los puertos abiertos y los de los despliegues, las URL de las aplicaciones y los certificados.
- Los grupos: por clase de equipo, sede, sistema operativo, criticidad y VRF; y uno por aplicación con sus servicios.
- Lo que se queda fuera y lo que conviene revisar, para el LEEME.txt.

Sin lo que se ha quitado en «Elegir qué va a Nagios» (eleccion.py): una máquina quitada, como una que no va (sin su
equipo ni sus servicios, tampoco los certificados instalados en ella o con su nombre; su nombre sigue contando para los
de las demás, y lo que colgaba de ella cuelga del siguiente que va); un puerto (el DNS 53 es uno solo, por TCP y UDP),
una URL o un certificado quitados, sin su servicio; una comprobación quitada, sin ningún servicio suyo. Una web que se
queda sin servicios no va. El LEEME.txt cuenta lo quitado que, si no, iría (Exportacion.elegido): lo que no iría de
todos modos no cambia nada.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from django.db.models import Exists, OuterRef, Prefetch
from django.urls import reverse

from aplicaciones.models import NOMBRE_DE_MAQUINA, Aplicacion, Despliegue, EstadoAplicacion
from certificados.models import Certificado, como_ip, nombre_para_comparar
from conexiones.conectada import donde_se_ven
from conexiones.equipos import categoria_de_red
from conexiones.models import Enlace
from descubrimiento.models import PerfilAcceso
from maquinas.models import Criticidad, Familia, Maquina
from nucleo import iconos
from red.models import DireccionIP, PuertoAbierto

from . import escapa, padres
from .eleccion import TODO, Eleccion
from .tablas import (AUTENTICACION, CIFRADO, CLASES, CON_SNI, DE_RED, GRUPO_APLICACION, GRUPO_CERTIFICADOS,
                     GRUPO_CRITICIDAD, GRUPO_DE_RED, GRUPO_PUERTOS, GRUPO_SEDE, GRUPO_SNMP, GRUPO_SO, GRUPO_URLS,
                     GRUPO_VIRTUALES, GRUPO_VRF, GRUPO_WEBS, ICONO_A_CLASE, LARGO_DESCRIPCION, LARGO_VISIBLE,
                     MAX_PERFILES,
                     PLANTILLA_CERTIFICADO, PLANTILLA_CERTIFICADO_AUTO, PLANTILLA_PUESTO, PLANTILLA_SERVICIO,
                     PLANTILLA_SNMP, PLANTILLA_WEB, PREFERIDOS_PARA_VIVO, PREFIJO, PUERTOS_CON_TLS, PUERTOS_TCP,
                     PUERTOS_UDP, SUELEN_SER_UDP, TIPO_A_CLASE, TRANSITO, UDP_CON_OTRO_SERVICIO)

PREFIJO_WEB = f'{PREFIJO}web-'
DE_SERIE = {'http': 80, 'https': 443}


@dataclass
class Equipo:
    """Un host de Nagios: una máquina o una web."""
    nombre: str
    visible: str
    alias: str
    direccion: str          # una IP o un nombre de máquina (NOMBRE_DE_MAQUINA)
    plantilla: str
    grupos: list = field(default_factory=list)
    padres: list = field(default_factory=list)
    notas: str = ''
    url_notas: str = ''
    url_accion: str = ''
    vivo_tcp: int | None = None     # el puerto con el que se sabe si responde (las webs y las no vistas por ping)
    avisa: bool = True
    maquina: int | None = None      # la pk de la máquina; None en las webs
    clase: str = ''


@dataclass
class Servicio:
    equipo: str
    descripcion: str
    plantilla: str
    orden: str
    grupos: list = field(default_factory=list)
    avisa: bool = True
    tipo: str = ''                  # puerto, url, certificado o snmp
    url_notas: str = ''


@dataclass
class Grupo:
    nombre: str
    alias: str
    miembros_grupos: list = field(default_factory=list)


@dataclass
class Macro:
    """Una macro $USERn$ del resource.cfg de Nagios y lo que hay que poner en ella."""
    numero: int
    que: str


@dataclass
class Exportacion:
    equipos: list
    servicios: list
    grupos_de_equipos: list
    grupos_de_servicios: list
    macros: list
    # lo que no va: averiadas, excluidas, sin_principal, urls, certificados, perfiles y despliegues_udp
    fuera: dict
    # apagadas, dhcp_sin_nombre, ip_repetida, ip_principal_rara, tcp_sin_puerto, dns_sin_nombre, snmp_falla y ciclos
    revisa: dict
    cuentas: dict           # sin_ip, udp, certificados_otros, red_sin_camino
    servidor: str           # el nombre del servidor de Nagios, si se eligió
    padres_de_red: str      # con-servidor, sin-servidor o no-conectado (padres.calcula)
    raiz: str               # https://inventario.example.org: los enlaces a las fichas ('' sin enlaces)
    # lo quitado en «Elegir qué va a Nagios» que, si no, iría: maquinas, puertos, urls y certificados (cuántos),
    # comprobaciones (las que no van) y servidor (si el servidor de Nagios es una máquina quitada). Vacío si nada
    elegido: dict = field(default_factory=dict)

    @property
    def cuantas_maquinas(self):
        return sum(1 for e in self.equipos if e.maquina is not None)

    @property
    def cuantas_webs(self):
        return sum(1 for e in self.equipos if e.maquina is None)


def clase_de(maquina, anfitriones):
    """La clase de una máquina (tablas.CLASES): por el icono de su categoría o, si no se conoce, por su tipo. Una
    categoría de red que no da una clase de red, «otros de red»; un servidor físico con clúster o con virtuales
    (anfitriones: las pk de los anfitriones), hipervisor."""
    c = maquina.categoria
    icono = iconos.de_categoria(c, 'fisica')
    clase = ICONO_A_CLASE.get(icono) or (TIPO_A_CLASE.get(c.tipo) if c is not None else None) or 'sin-categoria'
    if c is not None and categoria_de_red(c) and clase not in DE_RED:
        clase = 'otros-de-red'
    if clase == 'servidor' and maquina.tipo == 'fisica' and (maquina.cluster_id or maquina.pk in anfitriones):
        clase = 'hipervisor'
    return clase


GUARDADA = object()


def lee(servidor=None, raiz='', eleccion=GUARDADA):
    """Todo lo que va a Nagios. servidor: la máquina donde está Nagios (para los padres de los equipos de red), o
    None; raiz: el principio de los enlaces a las fichas del inventario (sin la «/» del final), o ''; eleccion: lo que
    se ha quitado en «Elegir qué va a Nagios» (eleccion.Eleccion): por defecto, lo guardado; TODO, nada."""
    if eleccion is GUARDADA:
        eleccion = Eleccion.guardada()
    return _Lector(servidor, raiz, eleccion or TODO).lee()


def _sin_repetir(bases, usados):
    """{pk: nombre}: el suyo (bases) si nadie más lo tiene; si no, todos los que lo comparten, con «-pk» detrás (y
    «-2», «-3»... si aun así se repite). Así un nombre nunca pasa de uno a otro: Nagios guarda por el nombre el estado,
    los comentarios y las paradas programadas. Uno con número es siempre del mismo y uno sin número solo cambia (a uno
    con número) si aparece otro que se llama igual. Apunta los que da en usados."""
    cuantos = Counter(bases.values())
    nombres = {}
    for pk in sorted(bases):
        if cuantos[bases[pk]] == 1 and bases[pk] not in usados:
            nombres[pk] = bases[pk]
            usados.add(bases[pk])
    for pk in sorted(bases):
        if pk not in nombres:
            nombre, n = f'{bases[pk]}-{pk}', 2
            while nombre in usados:
                nombre, n = f'{bases[pk]}-{pk}-{n}', n + 1
            nombres[pk] = nombre
            usados.add(nombre)
    return nombres


def _en_ascii(nombre):
    """Un nombre de máquina con tildes o eñes («compañía.example.org») como lo buscan el DNS y los plugins: en
    punycode («xn--compaa-7va5a.example.org»). Tal cual si ya es ASCII; '' si no se puede pasar."""
    if nombre.isascii():
        return nombre
    try:
        return nombre.encode('idna').decode('ascii')
    except UnicodeError:
        return ''


def _host(nombre):
    """El nombre de una máquina de una URL o de un certificado, para comparar y para las órdenes (en minúsculas y en
    ASCII: _en_ascii), o la IP, escrita como la escribe Python; '' si no es ni lo uno ni lo otro. Una IPv6 con zona
    («fe80::1%eth0»), tampoco: solo vale en la máquina que la usa, y la zona puede llevar de todo."""
    nombre = nombre_para_comparar(nombre)
    ip = como_ip(nombre)
    if ip is not None:
        return '' if getattr(ip, 'scope_id', None) else str(ip)
    nombre = _en_ascii(nombre)
    return nombre if NOMBRE_DE_MAQUINA.fullmatch(nombre) else ''


def nombre_completo(m):
    """El nombre completo de una máquina (con algún punto): el DNS de su IP principal o su propio nombre. '' si no
    tiene ninguno que valga. (También para la ventana: el DNS de una máquina sin él solo va si se ve por TCP.)"""
    for candidato in (m.ip_principal.nombre_dns if m.ip_principal_id else '', m.nombre):
        nombre = _en_ascii(nombre_para_comparar(candidato))
        if '.' in nombre and NOMBRE_DE_MAQUINA.fullmatch(nombre) and como_ip(nombre) is None:
            return nombre
    return ''


def url_que_va(texto):
    """¿Se vigila la URL de una aplicación? Como en _Lector._urls: http o https (sin esquema, uno de los dos), con
    un nombre o una IP que se entiende. Para la ventana: las demás no van nunca, se quiten o no."""
    texto = (texto or '').strip()
    if not texto:
        return False
    if '://' not in texto:
        texto = f'http://{texto}'
    try:
        partes = urlsplit(texto)
        esquema, host, _ = partes.scheme.lower(), _host(partes.hostname), partes.port
    except ValueError:
        return False
    return esquema in DE_SERIE and bool(host)


def _para_comparar(nombre):
    """Un nombre de un certificado como _host, con el «*.» delante si es un comodín: '' si no vale."""
    if nombre.startswith('*.'):
        resto = _host(nombre[2:])
        return f'*.{resto}' if resto and como_ip(resto) is None else ''
    return _host(nombre)


def _sin_nombre(c, donde):
    """Por qué no se puede comprobar un certificado sin un nombre de máquina ni una IP que valga."""
    if any(n.startswith('*.') for n in c.nombres()):
        return f'{c.nombre_comun}: comodín sin {donde}'
    return f'{c.nombre_comun}: sin un nombre de máquina ni una IP que se puedan comprobar'


def _en_url(host):
    return f'[{host}]' if ':' in host else host


@dataclass
class _Web:
    host: str
    puerto: int
    apps: set = field(default_factory=set)
    url_accion: str = ''
    url_notas: str = ''
    certificado: object = None      # el de una web que sale solo de un certificado
    padre: int | None = None


@dataclass
class _Pendiente:
    """Un servicio antes de saber su nombre definitivo (el del equipo, en las webs) y de quitar los repetidos."""
    host: object                    # la pk de la máquina o ('web', host)
    descripcion: str
    plantilla: str
    orden: str
    tipo: str
    clave_de_orden: tuple
    grupos: set = field(default_factory=set)
    apps: set = field(default_factory=set)
    avisa: bool = True
    url_notas: str = ''


class _Lector:
    def __init__(self, servidor, raiz, eleccion=TODO):
        self.servidor = servidor
        self.raiz = raiz or ''
        self.eleccion = eleccion
        # lo quitado en la ventana que iría (Exportacion.elegido): los puertos, sin repetir; los certificados quitados
        # que miraba una URL (sin ellos, la URL va sin su certificado)
        self.elegido = {'urls': 0, 'certificados': 0}
        self.quitadas, self.puertos_quitados, self.quitados_en_url = set(), set(), set()
        self.fuera = defaultdict(list)
        self.revisa = defaultdict(list)
        self.cuentas = {'sin_ip': 0, 'udp': 0, 'certificados_otros': 0, 'red_sin_camino': 0}
        self.pendientes = []
        self.webs = {}

    def _url(self, nombre, pk):
        return f'{self.raiz}{reverse(nombre, args=[pk])}' if self.raiz else ''

    # ------------------------------------------------------------------ las máquinas
    def _maquinas(self):
        maquinas = list(Maquina.objects.exclude(Maquina.RETIRADOS)
                        .select_related('categoria', 'sistema_operativo', 'sede', 'ubicacion__sede', 'host__sede',
                                        'host__ubicacion__sede', 'ip_principal__vrf')
                        .annotate(tiene_ips=Exists(DireccionIP.objects.filter(maquina=OuterRef('pk'))))
                        .order_by('pk'))
        self.universo = {m.pk: m for m in maquinas}
        anfitriones = {m.host_id for m in maquinas if m.tipo == 'virtual' and m.host_id}
        self.clase = {m.pk: clase_de(m, anfitriones) for m in maquinas}
        self.exportadas = []
        for m in maquinas:
            if m.estado == 'averiada':
                self.fuera['averiadas'].append(m.nombre)
            elif m.excluir_descubrimiento:
                self.fuera['excluidas'].append(m.nombre)
            elif not m.ip_principal_id:
                if m.tiene_ips:
                    self.fuera['sin_principal'].append(m.nombre)
                else:
                    self.cuentas['sin_ip'] += 1
            elif m.estado in ('activa', 'apagada'):
                if m.pk in self.eleccion.sin_maquinas:
                    # quitada en la ventana: como las que no van (sin su equipo; su nombre sigue contando abajo)
                    self.quitadas.add(m.pk)
                    continue
                self.exportadas.append(m)
                if m.estado == 'apagada':
                    self.revisa['apagadas'].append(m.nombre)
        # el nombre de cada una, contando con todas las que no están retiradas (aunque no se exporten): el de una
        # máquina no cambia porque otra que se llama igual deje de exportarse o vuelva a exportarse
        self.usados = set()
        todos = _sin_repetir({m.pk: PREFIJO + self._base(m) for m in maquinas}, self.usados)
        self.nombre_de = {m.pk: todos[m.pk] for m in self.exportadas}

    @staticmethod
    def _base(m):
        """El nombre de una máquina en Nagios, sin el prefijo: el suyo o, si no lleva ninguna letra ni cifra que
        valga («$$$», «Сервер»), su IP principal."""
        base = escapa.nombre(m.nombre, vacio='')
        if not base and m.ip_principal_id:
            base = escapa.nombre(str(m.ip_principal), vacio='')
        return base or 'sin-nombre'

    _fqdn = staticmethod(nombre_completo)

    def _equipo(self, m):
        ip = m.ip_principal
        la_ip = str(ip)
        direccion = la_ip
        dinamica = ip.estado == 'dhcp'
        if dinamica:
            direccion = self._fqdn(m) or la_ip
            if direccion == la_ip:
                self.revisa['dhcp_sin_nombre'].append(f'{m.nombre}: {la_ip}')
        if ip.estado in ('candidata', 'conflicto'):
            self.revisa['ip_principal_rara'].append(f'{m.nombre}: {la_ip} ({ip.get_estado_display()})')
        clase = CLASES[self.clase[m.pk]]
        sede = m.sede_y_origen()[0]
        grupos = {clase.grupo}
        if sede is not None:
            grupos.add(self.grupo_de_sede[sede.pk])
        so = m.sistema_operativo
        if so is not None and so.familia:
            grupos.add(GRUPO_SO + escapa.nombre(so.familia))
        if m.criticidad:
            grupos.add(GRUPO_CRITICIDAD + escapa.nombre(m.criticidad))
        if ip.vrf_id:
            grupos.add(self.grupo_de_vrf[ip.vrf_id])
        if m.tipo == 'virtual':
            grupos.add(GRUPO_VIRTUALES[0])
        # sin nada que se pueda escribir del nombre («$$$»), la IP
        visible = m.nombre if escapa.texto(m.nombre, LARGO_VISIBLE) else la_ip
        alias = [visible, m.categoria.nombre if m.categoria_id else 'Sin categoría']
        if sede is not None:
            alias.append(sede.nombre)
        if m.ubicacion_id:
            alias.append(str(m.ubicacion))
        notas = [so.nombre] if so is not None else []
        if m.criticidad:
            notas.append(f'criticidad {m.get_criticidad_display().lower()}')
        if dinamica:
            notas.append('IP dinámica')
        if m.tipo == 'virtual':
            notas.append('máquina virtual')
        # la que el escáner no ha visto por ping (por ARP no se le hace ping), con uno de sus puertos TCP, si se sabe
        vivo_tcp = None
        if ip.visto_por in ('arp', 'escucha', 'puertos'):
            abiertos = self.tcp_de_ip.get(ip.pk, set())
            vivo_tcp = next((p for p in PREFERIDOS_PARA_VIVO if p in abiertos), min(abiertos, default=None))
            if vivo_tcp is None and ip.visto_por == 'puertos':
                self.revisa['tcp_sin_puerto'].append(m.nombre)
        return Equipo(nombre=self.nombre_de[m.pk], visible=visible, alias=' · '.join(alias), direccion=direccion,
                      plantilla=clase.plantilla, grupos=sorted(grupos), notas=' · '.join(notas),
                      url_notas=self._url('maquinas:maquina', m.pk), vivo_tcp=vivo_tcp,
                      avisa=clase.plantilla != PLANTILLA_PUESTO, maquina=m.pk, clase=self.clase[m.pk])

    # ------------------------------------------------------------------ los puertos
    def _lee_puertos(self):
        self.puertos = list(PuertoAbierto.objects.filter(estado__in=('nuevo', 'confirmado'), ip__maquina__isnull=False)
                            .select_related('ip').order_by('pk'))
        # los TCP abiertos de cada IP y de cada máquina (en cualquiera de sus IPs)
        self.tcp_de_ip, self.tcp_de_maquina = defaultdict(set), defaultdict(set)
        for p in self.puertos:
            if p.protocolo == 'tcp':
                self.tcp_de_ip[p.ip_id].add(p.puerto)
                self.tcp_de_maquina[p.ip.maquina_id].add(p.puerto)
        self.despliegues = list(Despliegue.objects.filter(puerto__isnull=False).exclude(aplicacion__estado='retirada')
                                .values_list('maquina_id', 'puerto', 'entorno', 'aplicacion_id').order_by('pk'))
        self.desplegados = defaultdict(set)
        for maquina, puerto, _, _ in self.despliegues:
            self.desplegados[maquina].add(puerto)

    def _puertos(self):
        if not self.eleccion.puertos:
            return
        # (pk de la máquina, IP, protocolo o «dns», puerto) -> lo que se sabe de él
        juntos = {}

        def apunta(m, ip, protocolo, puerto, app, avisa, servicio=''):
            clave = (m.pk, ip, 'dns' if puerto == 53 else protocolo, puerto)
            entrada = juntos.setdefault(clave, {'protocolos': set(), 'apps': set(), 'avisa': False, 'servicio': ''})
            entrada['protocolos'].add(protocolo)
            entrada['avisa'] = entrada['avisa'] or avisa
            entrada['servicio'] = entrada['servicio'] or servicio
            if app in self.apps:
                entrada['apps'].add(app)

        for p in self.puertos:
            m = self.exportada.get(p.ip.maquina_id)
            if m is None or not CLASES[self.clase[m.pk]].puertos_del_escaner:
                continue
            if p.protocolo == 'udp' and p.puerto not in PUERTOS_UDP:
                if p.puerto not in UDP_CON_OTRO_SERVICIO:
                    self.cuentas['udp'] += 1
                continue
            app = self.apps.get(p.aplicacion_id)
            # sin aplicación (o de una retirada) avisa; de una aplicación, si está en producción
            avisa = app is None or app['estado'] == 'produccion'
            apunta(m, str(p.ip), p.protocolo, p.puerto, p.aplicacion_id, avisa, p.servicio)
        for maquina, puerto, entorno, app in self.despliegues:
            m = self.exportada.get(maquina)
            if m is None or app not in self.apps:
                continue
            avisa = entorno == 'produccion' and self.apps[app]['estado'] == 'produccion'
            if puerto in SUELEN_SER_UDP and puerto not in self.tcp_de_maquina.get(m.pk, set()):
                # un despliegue no dice el protocolo: uno que suele ir por UDP, solo si el escáner lo ve por TCP
                if puerto in PUERTOS_UDP:
                    apunta(m, str(m.ip_principal), 'udp', puerto, app, avisa)
                elif puerto not in UDP_CON_OTRO_SERVICIO or m.pk not in self.con_snmp:
                    self.fuera['despliegues_udp'].append(f'{m.nombre}: {puerto} ({self.apps[app]["nombre"]})')
                continue
            apunta(m, str(m.ip_principal), 'tcp', puerto, app, avisa)

        for (pk, ip, protocolo, puerto), entrada in juntos.items():
            m = self.exportada[pk]
            principal = ip == str(m.ip_principal)
            donde = escapa.macro('HOSTADDRESS') if principal else ip
            if puerto == 53:
                fqdn = self._fqdn(m)
                if fqdn:
                    orden = escapa.orden('inv-dns', donde, fqdn)
                elif 'tcp' in entrada['protocolos']:
                    orden = escapa.orden('inv-tcp', donde, puerto)
                else:
                    self.revisa['dns_sin_nombre'].append(m.nombre if principal else f'{m.nombre}: {ip}')
                    continue
                descripcion = 'DNS 53'
            elif protocolo == 'udp':
                etiqueta, comando = PUERTOS_UDP[puerto]
                orden = escapa.orden(comando, donde)
                descripcion = f'{etiqueta} {puerto}/udp'
            else:
                etiqueta, comando = PUERTOS_TCP.get(puerto) or (escapa.descripcion(entrada['servicio'] or 'TCP'),
                                                                 'inv-tcp')
                nombre_tls = self._nombre_tls(m) if comando in CON_SNI else ''
                if nombre_tls:
                    orden = escapa.orden(CON_SNI[comando], donde, puerto, nombre_tls)
                else:
                    orden = escapa.orden(comando, donde, puerto)
                descripcion = f'{etiqueta} {puerto}'
            if not principal:
                descripcion += f' en {ip}'
            # quitado en la ventana: sin su servicio (y se cuenta, porque iría). El DNS es uno solo, por TCP y por
            # UDP: se quita con cualquiera de los dos
            quitado = ({(pk, 'tcp', 53), (pk, 'udp', 53)} if puerto == 53 else {(pk, protocolo, puerto)})
            if quitado & self.eleccion.sin_puertos:
                self.puertos_quitados.add((pk, protocolo, puerto))
                continue
            self.pendientes.append(_Pendiente(
                host=pk, descripcion=descripcion, plantilla=PLANTILLA_SERVICIO, orden=orden, tipo='puerto',
                clave_de_orden=(1, not principal, ip, puerto, protocolo), grupos={GRUPO_PUERTOS[0]},
                apps=entrada['apps'], avisa=entrada['avisa']))

    def _nombre_tls(self, m):
        """El nombre con el que se pide la conexión TLS a una máquina (SNI), para los servidores que no contestan
        sin él: el primero que no es un comodín ni una IP del certificado instalado en ella que caduca más tarde o,
        si no tiene, su nombre completo (_fqdn). '' si no se sabe."""
        for c in sorted(self.de_maquina.get(m.pk, []), key=lambda c: (c.caducidad, c.pk), reverse=True):
            nombre = next((n for n in self.en_ascii[c.pk].nombres() if not n.startswith('*.') and como_ip(n) is None),
                          '')
            if nombre:
                return nombre
        return self._fqdn(m)

    # ------------------------------------------------------------------ los certificados (el índice)
    def _lee_certificados(self):
        certificados = (Certificado.objects.filter(retirado=False)
                        .prefetch_related(Prefetch('maquinas', queryset=Maquina.objects.only('pk')))
                        .order_by('pk'))
        self.certificados = []
        # las máquinas de cada certificado y los certificados de cada máquina
        self.instalado_en, self.de_maquina = {}, defaultdict(list)
        # cada certificado con sus nombres como los de las URL y las máquinas (_para_comparar), para cubre() y nombres()
        self.en_ascii = {}
        self.por_nombre = defaultdict(list)
        for c in certificados:
            if c.tipo != 'servidor':
                self.cuentas['certificados_otros'] += 1
                continue
            self.certificados.append(c)
            self.instalado_en[c.pk] = {m.pk for m in c.maquinas.all()}
            for pk in self.instalado_en[c.pk]:
                self.de_maquina[pk].append(c)
            self.en_ascii[c.pk] = Certificado(otros_nombres=[n for n in map(_para_comparar, c.nombres()) if n])
            for n in self.en_ascii[c.pk].nombres():
                self.por_nombre[n.removeprefix('*.')].append(c)

    def el_que_cubre(self, nombre):
        """El certificado de servidor no retirado que cubre ese nombre y caduca más tarde, o None."""
        nombre = _host(nombre)
        if not nombre:
            return None
        candidatos = self.por_nombre.get(nombre, [])
        if como_ip(nombre) is None:
            candidatos = candidatos + self.por_nombre.get(nombre.partition('.')[2], [])
        return max((c for c in candidatos if self.en_ascii[c.pk].cubre(nombre)), key=lambda c: (c.caducidad, c.pk),
                   default=None)

    # ------------------------------------------------------------------ las webs
    def _web(self, host, puerto):
        """La web de ese nombre (o IP); la crea, con ese puerto para saber si responde, si no la hay."""
        if host not in self.webs:
            self.webs[host] = _Web(host=host, puerto=puerto, padre=self._padre_de_web(host))
        return self.webs[host]

    def _padre_de_web(self, host):
        """La máquina que sirve esa web, si se sabe sin dudas: la que tiene esa IP principal o, si no, la única cuyo
        nombre (o el DNS de su IP principal) es ese."""
        por_ip = self.por_ip.get(host, [])
        if por_ip:
            return por_ip[0] if len(por_ip) == 1 else None
        por_nombre = self.por_nombre_de_maquina.get(host, set())
        return next(iter(por_nombre)) if len(por_nombre) == 1 else None

    def _urls(self):
        for a in self.apps.values():
            texto = (a['url'] or '').strip()
            if not texto or not self.eleccion.urls:
                continue
            if '://' not in texto:
                try:
                    nombre = urlsplit(f'//{texto}').hostname
                except ValueError:
                    nombre = ''
                texto = f'{"https" if nombre and self.el_que_cubre(nombre) else "http"}://{texto}'
            try:
                partes = urlsplit(texto)
                esquema, host, puerto = partes.scheme.lower(), _host(partes.hostname), partes.port
            except ValueError:
                self.fuera['urls'].append(f'{a["nombre"]}: no se entiende la URL')
                continue
            if esquema not in DE_SERIE:
                if host:
                    puerto_texto = f':{puerto}' if puerto else ''
                    self.fuera['urls'].append(f'{a["nombre"]}: {esquema}://{_en_url(host)}{puerto_texto}'
                                              f'{escapa.ruta_de_url(partes.path)} (solo se vigilan http y https)')
                else:
                    self.fuera['urls'].append(f'{a["nombre"]}: {esquema} (solo se vigilan http y https)')
                continue
            if not host:
                self.fuera['urls'].append(f'{a["nombre"]}: no se entiende la URL')
                continue
            if a['id'] in self.eleccion.sin_urls:
                # quitada en la ventana: no va (y se cuenta, porque iría)
                self.elegido['urls'] += 1
                continue
            puerto = puerto or DE_SERIE[esquema]
            ruta = escapa.ruta_de_url(partes.path)
            limpia = (f'{esquema}://{_en_url(host)}{"" if puerto == DE_SERIE[esquema] else f":{puerto}"}{ruta}')
            web = self._web(host, puerto)
            web.apps.add(a['id'])
            if not web.url_accion:
                web.url_accion, web.url_notas = limpia, self._url('aplicaciones:aplicacion', a['id'])
            es_ip = como_ip(host) is not None
            clave = ('url', host, esquema, puerto, ruta)
            comando = 'inv-web' if esquema == 'http' else ('inv-web-tls-ip' if es_ip else 'inv-web-tls')
            if partes.username or partes.password:
                # la web pide entrar y, sin el usuario (que no sale del inventario), contesta 401: también vale
                comando += '-usuario'
            if clave not in self.por_clave:
                con_puerto = '' if puerto == DE_SERIE[esquema] else f' {puerto}'
                self.por_clave[clave] = self._pendiente(_Pendiente(
                    host=('web', host), descripcion=f'{esquema.upper()}{con_puerto} {ruta}',
                    plantilla=PLANTILLA_SERVICIO, orden=escapa.orden(comando, host, puerto, ruta), tipo='url',
                    clave_de_orden=(2, esquema, puerto, ruta), grupos={GRUPO_URLS[0]},
                    url_notas=self._url('aplicaciones:aplicacion', a['id'])))
            elif comando.endswith('-usuario'):
                # la misma URL en otra aplicación, con usuario: también pide entrar
                self.por_clave[clave].orden = escapa.orden(comando, host, puerto, ruta)
            self.por_clave[clave].apps.add(a['id'])
            if esquema == 'https':
                self.https.setdefault(host, set()).add(puerto)
                # su certificado, si van los certificados y no se ha quitado el que lo cubre
                if not self.eleccion.certificados:
                    continue
                cubre = self.el_que_cubre(host)
                if cubre is not None and cubre.pk in self.eleccion.sin_certificados:
                    self.quitados_en_url.add(cubre.pk)
                    continue
                clave = ('certificado', host, host, puerto)
                if clave not in self.por_clave:
                    self.por_clave[clave] = self._pendiente(self._de_certificado(
                        ('web', host), host, puerto, cubre, url_app=self._url('aplicaciones:aplicacion', a['id'])))
                self.por_clave[clave].apps.add(a['id'])

    def _pendiente(self, pendiente):
        self.pendientes.append(pendiente)
        return pendiente

    def _de_certificado(self, host, nombre, puerto, certificado, url_app='', ip_principal=None):
        """El servicio que mira cuándo caduca el certificado que se sirve con ese nombre en ese puerto: en una web
        (host: ('web', nombre); «Certificado») o en una máquina (host: su pk; «Certificado nombre»; ip_principal: la
        suya, que en la orden va como $HOSTADDRESS$). Con la plantilla de los que se renuevan solos, si lo es el del
        inventario (certificado; None si no hay ninguno que cubra ese nombre)."""
        con_puerto = '' if puerto == 443 else f' {puerto}'
        en_web = ip_principal is None
        descripcion = f'Certificado{con_puerto}' if en_web else f'Certificado {nombre}{con_puerto}'
        if como_ip(nombre) is not None:
            donde = escapa.macro('HOSTADDRESS') if en_web or nombre == ip_principal else nombre
            orden = escapa.orden('inv-certificado-ip', donde, puerto)
        else:
            orden = escapa.orden('inv-certificado', nombre, escapa.macro('HOSTADDRESS'), puerto)
        auto = certificado is not None and certificado.renovacion == 'automatica'
        return _Pendiente(
            host=host, descripcion=descripcion, plantilla=PLANTILLA_CERTIFICADO_AUTO if auto else PLANTILLA_CERTIFICADO,
            orden=orden, tipo='certificado', clave_de_orden=(3, nombre, puerto), grupos={GRUPO_CERTIFICADOS[0]},
            url_notas=self._url('certificados:certificado', certificado.pk) if certificado is not None else url_app)

    # ------------------------------------------------------------------ los certificados (los servicios)
    def _certificados(self):
        if not self.eleccion.certificados:
            return
        # los certificados que cubren alguna URL https y las URL https de cada máquina: buscados una vez, por el
        # nombre (por_nombre), y no cada certificado con cada URL (con miles de los dos, la descarga no acabaría)
        self.cubren_url = set()
        self.https_de_maquina = defaultdict(list)
        for host in self.https:
            candidatos = self.por_nombre.get(host, [])
            if como_ip(host) is None:
                candidatos = candidatos + self.por_nombre.get(host.partition('.')[2], [])
            self.cubren_url.update(c.pk for c in candidatos if self.en_ascii[c.pk].cubre(host))
            if self.webs[host].padre is not None:
                self.https_de_maquina[self.webs[host].padre].append(host)
        # primero el que caduca más tarde: el que está en uso si un nombre tiene más de uno sin retirar
        for c in sorted(self.certificados, key=lambda c: (c.caducidad, c.pk), reverse=True):
            if c.pk not in self.eleccion.sin_certificados:
                self._certificado(c)
            elif c.pk in self.quitados_en_url or self._certificado(c, mira=True):
                # quitado en la ventana: no va, y se cuenta si iría (lo miraba una URL o tenía dónde mirarlo)
                self.elegido['certificados'] += 1

    def _certificado(self, c, mira=False):
        """Los servicios de un certificado. mira: solo mira si iría alguno, sin apuntar nada (para contar uno quitado
        en la ventana). True si va (o iría) alguno."""
        nombres = self.en_ascii[c.pk].nombres()
        nombre_sni = next((n for n in nombres if not n.startswith('*.')), '')
        instalado = sorted((pk for pk in self.instalado_en[c.pk] if pk in self.exportada),
                           key=lambda pk: self.nombre_de[pk])
        if instalado:
            # en cada máquina donde está, aunque cubra la URL de una aplicación (_en_maquina no lo repite), con su
            # primer nombre DNS: una IP, solo si no lleva ninguno (es un certificado para esa IP, que puede ser
            # otra de la máquina); sin ninguno de los dos, con el de la máquina si lo cubre
            nombre_dns = next((n for n in nombres if not n.startswith('*.') and como_ip(n) is None), '')
            va = False
            for pk in instalado:
                va = self._en_maquina(c, self.exportada[pk], nombre_dns or nombre_sni, mira=mira) or va
            return va
        if self.instalado_en[c.pk] & self.quitadas:
            return False            # es de una máquina quitada en la ventana: no va, como ella
        if c.pk in self.cubren_url:
            return False            # ya lo mira la URL que lo usa
        padre = self._padre_de_web(nombre_sni) if nombre_sni else None
        if padre is not None:
            # su nombre es el de una máquina: en ella, en el puerto con TLS que tenga
            return self._en_maquina(c, self.exportada[padre], nombre_sni, instalado=False, mira=mira)
        if nombre_sni in self.de_quitadas:
            return False            # su nombre es el de una máquina quitada en la ventana: no va, como ella
        if not nombre_sni:
            if not mira:
                self.fuera['certificados'].append(_sin_nombre(c, 'ningún equipo ni web donde mirarlo'))
            return False
        host = nombre_sni
        clave = ('certificado', host, host, 443)
        if clave in self.por_clave:
            return False
        if not mira:
            web = self._web(host, 443)
            if not web.apps and web.certificado is None:
                web.certificado = c
                web.url_notas = self._url('certificados:certificado', c.pk)
                web.url_accion = f'https://{_en_url(host)}/'
            self.por_clave[clave] = self._pendiente(self._de_certificado(('web', host), host, 443, c))
        return True

    def _en_maquina(self, c, m, nombre, instalado=True, mira=False):
        """El servicio que mira ese certificado en esa máquina con ese nombre (si no lo hay, con el de la máquina, si
        lo cubre): en el 443 o, si no lo tiene, en el primero de sus puertos con TLS. Nada si ya lo mira ahí una URL
        de producción que sirve esa máquina. instalado: si está instalado en ella (si no, lleva su nombre). mira: solo
        mira si iría, sin apuntar nada. True si va (o iría)."""
        if not nombre:
            fqdn = self._fqdn(m)
            if not fqdn or not self.en_ascii[c.pk].cubre(fqdn):
                if not mira:
                    self.fuera['certificados'].append(_sin_nombre(c, f'un nombre que comprobar en {m.nombre}'))
                return False
            nombre = fqdn
        abiertos = self.tcp_de_ip.get(m.ip_principal_id, set()) | self.desplegados.get(m.pk, set())
        if not abiertos or 443 in abiertos:
            puerto = 443
        else:
            puerto = min(abiertos & PUERTOS_CON_TLS, default=None)
            if puerto is None:
                if not mira:
                    como = 'instalado en' if instalado else 'es el nombre de'
                    self.fuera['certificados'].append(
                        f'{c.nombre_comun}: {como} {m.nombre}, pero no se le ve ningún puerto con TLS')
                return False
        if self._lo_mira_una_url(c, m.pk, puerto):
            return False
        clave = ('certificado', m.pk, nombre, puerto)
        if clave in self.por_clave:
            return False
        if not mira:
            self.por_clave[clave] = self._pendiente(self._de_certificado(m.pk, nombre, puerto, c,
                                                                         ip_principal=str(m.ip_principal)))
        return True

    def _lo_mira_una_url(self, c, pk, puerto):
        """¿Ya mira ese certificado en ese puerto de esa máquina la URL https de una aplicación en producción (que
        avisa) servida por ella?"""
        for host in self.https_de_maquina.get(pk, ()):
            if puerto in self.https[host] and self.en_ascii[c.pk].cubre(host):
                # (sin él si se quitó el certificado que la cubre)
                url = self.por_clave.get(('certificado', host, host, puerto))
                if url is not None and any(self.apps[a]['estado'] == 'produccion' for a in url.apps):
                    return True
        return False

    # ------------------------------------------------------------------ SNMP
    def _snmp(self):
        from descubrimiento.probar import destino_por_confirmar
        # cada perfil guarda su primera macro (PerfilAcceso.macro_nagios, la recibe al guardarse): borrar o cambiar
        # otro perfil no la mueve
        perfiles = list(PerfilAcceso.objects.filter(tipo__in=('snmp_v2c', 'snmp_v3'))
                        .values('id', 'nombre', 'tipo', 'autenticacion', 'cifrado', 'puerto', 'macro_nagios')
                        .order_by('pk'))
        # los sitios libres: cuentan todos los perfiles SNMP con sus macros, también los que no usa ninguna máquina
        libres = MAX_PERFILES - sum(p['macro_nagios'] is not None for p in perfiles)
        usados = {m.perfil_de_acceso_id for m in self.exportadas if m.perfil_de_acceso_id}
        self.con_snmp = set()       # las máquinas con su servicio SNMP
        de_perfil, macros = {}, {}
        for p in perfiles:
            if p['id'] not in usados:
                continue
            a = p['macro_nagios']
            nombre, puerto = p['nombre'], p['puerto']
            autenticacion, cifrado = AUTENTICACION.get(p['autenticacion']), CIFRADO.get(p['cifrado'])
            if a is None and libres <= 0:
                problema = (f'no caben más de {MAX_PERFILES} perfiles SNMP (cuentan todos, también los que no usa '
                            'ninguna máquina): borra los que no uses y vuelve a guardar este para que reciba sus '
                            'macros')
            elif a is None:
                # uno que no la recibió: se creó con los contenedores sin actualizar, mientras se migraba la base, o
                # cuando ya había 18 y luego se borró otro. Cada sitio libre, para uno solo
                libres -= 1
                problema = 'sin sus macros de Nagios: vuelve a guardar el perfil para que las reciba'
            elif p['tipo'] == 'snmp_v3' and p['cifrado'] and cifrado is None:
                problema = f'cifrado {p["cifrado"]}, que check_snmp no admite'
            elif p['tipo'] == 'snmp_v3' and p['cifrado'] and not p['autenticacion']:
                problema = 'cifrado sin autenticación'
            elif p['tipo'] == 'snmp_v3' and p['autenticacion'] and autenticacion is None:
                problema = f'autenticación {p["autenticacion"]}, que check_snmp no admite'
            else:
                problema = ''
            if problema:
                if self.eleccion.snmp:
                    self.fuera['perfiles'].append(f'{nombre}: {problema}')
                continue
            # la orden y sus argumentos detrás de la IP de cada máquina
            usuario = escapa.macro(f'USER{a}')
            if p['tipo'] == 'snmp_v2c':
                comando, args = 'inv-snmp-v2c', (puerto, usuario)
                lista = [(a, f'la comunidad del perfil «{nombre}» (SNMP v2c)')]
            else:
                lista = [(a, f'el usuario del perfil «{nombre}» (SNMP v3)')]
                if not autenticacion:
                    comando, args = 'inv-snmp-v3', (puerto, usuario)
                else:
                    clave = escapa.macro(f'USER{a + 1}')
                    lista.append((a + 1, f'la clave de autenticación del perfil «{nombre}» (SNMP v3, {autenticacion})'))
                    if not cifrado:
                        comando, args = 'inv-snmp-v3-auth', (puerto, usuario, autenticacion, clave)
                    else:
                        lista.append((a + 2, f'la clave de cifrado del perfil «{nombre}» (SNMP v3, {cifrado})'))
                        comando, args = 'inv-snmp-v3-priv', (puerto, usuario, autenticacion, clave, cifrado,
                                                             escapa.macro(f'USER{a + 2}'))
            de_perfil[p['id']] = (comando, args, lista)
        fallan = set(Maquina.objects.filter(lectura_snmp__isnull=False).exclude(lectura_snmp__error='')
                     .values_list('pk', flat=True))
        for m in self.exportadas:
            if m.perfil_de_acceso_id not in de_perfil:
                continue
            comando, args, lista = de_perfil[m.perfil_de_acceso_id]
            direccion = self.equipos[m.pk].direccion        # su $HOSTADDRESS$
            if destino_por_confirmar(m) is not None or direccion != m.destino_confirmado:
                # su IP principal o su nombre han cambiado sin la administración: como la lectura del inventario
                # (descubrimiento/probar.comprueba_destino), Nagios no le manda la comunidad ni las claves hasta que se
                # confirme en Lecturas SNMP. Con IP dinámica Nagios la mira por su nombre (_equipo), que cambia quien
                # edita la máquina o la IP y no es el destino confirmado (su IP): tampoco
                if self.eleccion.snmp:
                    self.revisa['snmp_por_confirmar'].append(
                        m.nombre if destino_por_confirmar(m) is not None
                        else f'{m.nombre} (con IP dinámica, Nagios la mira por {direccion})')
                continue
            # check_snmp le pone el puerto detrás («IP:161»): una IPv6, entre corchetes («[IPv6]:161»)
            donde = escapa.macro('HOSTADDRESS')
            if ':' in direccion:
                donde = escapa.Macro(f'[{donde}]')
            orden = escapa.orden(comando, donde, *args)
            # sin SNMP en la ventana, cuenta igual para el 161 de sus despliegues (_puertos): no va aparte
            self.con_snmp.add(m.pk)
            if not self.eleccion.snmp:
                continue
            macros.update(lista)
            self.pendientes.append(_Pendiente(host=m.pk, descripcion='SNMP', plantilla=PLANTILLA_SNMP, orden=orden,
                                              tipo='snmp', clave_de_orden=(0,), grupos={GRUPO_SNMP[0]}))
            if m.pk in fallan:
                self.revisa['snmp_falla'].append(m.nombre)
        self.macros = [Macro(n, que) for n, que in sorted(macros.items())]

    # ------------------------------------------------------------------ los padres
    def _padres(self):
        nodos = set(self.universo)
        transito = {pk for pk, clase in self.clase.items() if clase in TRANSITO}
        wifi = {pk for pk, clase in self.clase.items() if clase == 'wifi'}
        anfitrion = {m.pk: m.host_id for m in self.universo.values()
                     if m.tipo == 'virtual' and m.host_id in nodos and m.host_id != m.pk}
        enlaces = [(a, b) for a, b in Enlace.objects.values_list('equipo_a_id', 'equipo_b_id').order_by('pk')
                   if a in nodos and b in nodos and a != b]
        visto_en = {m: s for m, s in donde_se_ven().items() if m in nodos and s in nodos}
        red = padres.Red(nodos=nodos, transito=transito, wifi=wifi, anfitrion=anfitrion, enlaces=enlaces,
                         visto_en=visto_en)
        servidor = self.servidor.pk if self.servidor is not None else None
        crudos, self.padres_de_red, sin_camino = padres.calcula(red, servidor)
        exportados = set(self.nombre_de)
        resueltos = padres.resuelve(crudos, exportados)
        de_cada_uno, quitados = padres.sin_ciclos(
            {self.nombre_de[m]: sorted(self.nombre_de[p] for p in ps) for m, ps in resueltos.items()})
        for hijo, padre in quitados:
            self.revisa['ciclos'].append(f'{hijo} ya no cuelga de {padre}')
        self.cuentas['red_sin_camino'] = len(sin_camino & exportados)
        return de_cada_uno

    # ------------------------------------------------------------------ todo junto
    def lee(self):
        self._maquinas()
        self.exportada = {m.pk: m for m in self.exportadas}
        self._lee_puertos()
        self.apps = {a['id']: a for a in Aplicacion.objects.exclude(estado='retirada')
                     .values('id', 'nombre', 'estado', 'url').order_by('pk')}
        self._lee_certificados()
        # los grupos que salen del inventario (sedes y VRF de las que se exportan), sin repetir
        sedes = {}
        for m in self.exportadas:
            sede = m.sede_y_origen()[0]
            if sede is not None:
                sedes[sede.pk] = sede
        vrfs = {m.ip_principal.vrf_id: m.ip_principal.vrf for m in self.exportadas if m.ip_principal.vrf_id}
        # la sede, por su código o, si no tiene (o no lleva ninguna letra ni cifra), por su nombre
        self.grupo_de_sede = _sin_repetir({
            pk: GRUPO_SEDE + (escapa.nombre(s.codigo, vacio='') or escapa.nombre(s.nombre)) for pk, s in sedes.items()
        }, set())
        self.grupo_de_vrf = _sin_repetir({pk: GRUPO_VRF + escapa.nombre(v.nombre) for pk, v in vrfs.items()}, set())
        self.grupo_de_app = _sin_repetir({pk: GRUPO_APLICACION + escapa.nombre(a['nombre'])
                                          for pk, a in self.apps.items()}, set())
        self.equipos = equipos = {m.pk: self._equipo(m) for m in self.exportadas}
        # las webs: por la IP principal o por el nombre de la máquina que las sirve
        self.por_ip = defaultdict(list)
        self.por_nombre_de_maquina = defaultdict(set)
        for m in self.exportadas:
            self.por_ip[str(m.ip_principal)].append(m.pk)
            for nombre in (m.ip_principal.nombre_dns, m.nombre):
                nombre = _en_ascii(nombre_para_comparar(nombre))
                if nombre:
                    self.por_nombre_de_maquina[nombre].add(m.pk)
        # lo mismo de las quitadas en la ventana: un certificado con su nombre no va (es suyo, y ellas no van)
        self.de_quitadas = set()
        for pk in self.quitadas:
            m = self.universo[pk]
            self.de_quitadas.add(str(m.ip_principal))
            self.de_quitadas.update(n for n in (_en_ascii(nombre_para_comparar(x)) for x in
                                                (m.ip_principal.nombre_dns, m.nombre)) if n)
        # las URL https: {nombre o IP: sus puertos}
        self.por_clave, self.https = {}, {}
        self._snmp()
        self._puertos()
        self._urls()
        self._certificados()
        de_cada_uno = self._padres()
        for e in equipos.values():
            e.padres = de_cada_uno.get(e.nombre, [])
        # la misma IP (o el mismo nombre) en dos máquinas: en VRF distintas
        por_direccion = defaultdict(list)
        for m in self.exportadas:
            por_direccion[equipos[m.pk].direccion].append(m.nombre)
        for direccion, nombres in por_direccion.items():
            if len(nombres) > 1:
                self.revisa['ip_repetida'].append(f'{direccion}: {", ".join(sorted(nombres, key=str.lower))}')
        webs = self._equipos_web()
        todos = {**{('maquina', pk): e for pk, e in equipos.items()}, **webs}
        servicios = self._servicios(todos)
        return Exportacion(
            equipos=sorted(todos.values(), key=lambda e: e.nombre), servicios=servicios,
            grupos_de_equipos=self._grupos_de_equipos(todos.values()),
            grupos_de_servicios=self._grupos_de_servicios(servicios), macros=self.macros,
            fuera={k: sorted(set(v), key=lambda t: (t.lower(), t)) for k, v in self.fuera.items()},
            revisa={k: sorted(set(v), key=lambda t: (t.lower(), t)) for k, v in self.revisa.items()},
            cuentas=self.cuentas, servidor=self.servidor.nombre if self.servidor is not None else '',
            padres_de_red=self.padres_de_red, raiz=self.raiz, elegido=self._elegido())

    def _elegido(self):
        """Lo quitado en la ventana que, si no, iría (Exportacion.elegido): sin lo que es cero."""
        elegido = {'maquinas': len(self.quitadas), 'puertos': len(self.puertos_quitados), **self.elegido,
                   'comprobaciones': list(self.eleccion.comprobaciones_fuera),
                   'servidor': self.servidor is not None and self.servidor.pk in self.quitadas}
        return {k: v for k, v in elegido.items() if v}

    def _equipos_web(self):
        """Los equipos de las webs, con su nombre (detrás de los de las máquinas: si se repite, con «-2», «-3»...)."""
        salida = {}
        # (una web sin ningún servicio, porque se ha quitado lo suyo en la ventana, no va)
        con_servicios = {p.host for p in self.pendientes if isinstance(p.host, tuple)}
        for host in sorted(self.webs):
            web = self.webs[host]
            if ('web', host) not in con_servicios:
                continue
            nombre, n = PREFIJO_WEB + escapa.nombre(host), 2
            while nombre in self.usados:
                nombre, n = f'{PREFIJO_WEB}{escapa.nombre(host)}-{n}', n + 1
            self.usados.add(nombre)
            if web.apps:
                apps = sorted((self.apps[a] for a in web.apps), key=lambda a: (a['nombre'].lower(), a['id']))
                alias = f'{host} · web de {", ".join(a["nombre"] for a in apps)}'
                notas = 'Aplicaciones: ' + ' · '.join(
                    f'{a["nombre"]} en {EstadoAplicacion(a["estado"]).label.lower()}' for a in apps)
                avisa = any(a['estado'] == 'produccion' for a in apps)
            else:
                c = web.certificado
                alias = f'{host} · certificado'
                notas = f'Certificado {c.nombre_comun}, caduca el {c.caducidad:%d/%m/%Y}' if c is not None else ''
                avisa = True
            padre = self.nombre_de.get(web.padre) if web.padre is not None else None
            salida[('web', host)] = Equipo(
                nombre=nombre, visible=host, alias=alias, direccion=host, plantilla=PLANTILLA_WEB,
                grupos=[GRUPO_WEBS[0]], padres=[padre] if padre else [], notas=notas, url_notas=web.url_notas,
                url_accion=web.url_accion, vivo_tcp=web.puerto, avisa=avisa)
        return salida

    def _servicios(self, todos):
        """Los servicios, con el nombre de su equipo, sin descripciones repetidas en un mismo equipo (« 2», « 3»...),
        con sus grupos y si avisan; por equipo y descripción."""
        por_equipo = defaultdict(list)
        for p in self.pendientes:
            por_equipo[('maquina', p.host) if not isinstance(p.host, tuple) else p.host].append(p)
        salida = []
        for clave, lista in por_equipo.items():
            equipo = todos[clave]
            vistas = set()
            for p in sorted(lista, key=lambda p: p.clave_de_orden):
                base = escapa.descripcion(p.descripcion)
                descripcion, n = base, 2
                while descripcion in vistas:
                    sufijo = f' {n}'
                    descripcion = base[:LARGO_DESCRIPCION - len(sufijo)].rstrip(' -') + sufijo
                    n += 1
                vistas.add(descripcion)
                grupos = set(p.grupos) | {self.grupo_de_app[a] for a in p.apps}
                if p.tipo in ('url', 'certificado') and p.apps:
                    avisa = any(self.apps[a]['estado'] == 'produccion' for a in p.apps)
                else:
                    avisa = p.avisa
                salida.append(Servicio(equipo=equipo.nombre, descripcion=descripcion, plantilla=p.plantilla,
                                       orden=p.orden, grupos=sorted(grupos), avisa=avisa and equipo.avisa,
                                       tipo=p.tipo, url_notas=p.url_notas))
        return sorted(salida, key=lambda s: (s.equipo, s.descripcion))

    def _grupos_de_equipos(self, equipos):
        alias = {c.grupo: c.alias for c in CLASES.values()}
        alias.update(dict([GRUPO_VIRTUALES, GRUPO_WEBS]))
        for m in self.exportadas:
            sede = m.sede_y_origen()[0]
            if sede is not None:
                alias[self.grupo_de_sede[sede.pk]] = sede.nombre
            vrf = m.ip_principal.vrf
            if vrf is not None:
                alias[self.grupo_de_vrf[vrf.pk]] = f'VRF {vrf.nombre}'
        for familia in Familia:
            alias[GRUPO_SO + escapa.nombre(familia.value)] = f'Sistema operativo: {familia.label}'
        for criticidad in Criticidad:
            alias[GRUPO_CRITICIDAD + escapa.nombre(criticidad.value)] = f'Criticidad {criticidad.label.lower()}'
        usados = {g for e in equipos for g in e.grupos}
        grupos = [Grupo(nombre=g, alias=alias.get(g, g)) for g in sorted(usados)]
        de_red = sorted(CLASES[c].grupo for c in DE_RED if CLASES[c].grupo in usados)
        if de_red:
            grupos.append(Grupo(nombre=GRUPO_DE_RED[0], alias=GRUPO_DE_RED[1], miembros_grupos=de_red))
        return sorted(grupos, key=lambda g: g.nombre)

    def _grupos_de_servicios(self, servicios):
        alias = dict([GRUPO_PUERTOS, GRUPO_URLS, GRUPO_CERTIFICADOS, GRUPO_SNMP])
        alias.update({self.grupo_de_app[pk]: f'Aplicación {a["nombre"]}' for pk, a in self.apps.items()})
        usados = {g for s in servicios for g in s.grupos}
        return [Grupo(nombre=g, alias=alias.get(g, g)) for g in sorted(usados)]
