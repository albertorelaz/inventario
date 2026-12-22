"""
Lo que hace el SNMP con lo que lee de un switch (o router, punto de acceso...) en las conexiones. Lo llamará el
descubrimiento periódico con lo que da el lector (escaner/snmp/lectura.py: Lectura.interfaces, Lectura.macs y
Lectura.vecinos), por escaner/snmp/aplica.aplica_lectura, que las llama en orden.

- aplica_interfaces(): los puertos leídos → los puertos de red, con sus datos [auto] (descripción, estado, velocidad,
  modo y VLANs) y su «visto por última vez».
- aplica_tabla_macs(): la tabla de MACs → las MACs vistas (origen SNMP) y el «visto por última vez» de sus puertos.
- aplica_tabla_arp(): la tabla ARP de un router o un cortafuegos → las MACs vistas en sus puertos (origen «Tabla ARP»).
- aplica_vecinos(): los vecinos LLDP/CDP → los enlaces. Cada vecino se reconoce por su nombre y, si no da una
  sola máquina, por la MAC del chasis y luego por la IP de gestión; el que no se reconoce va a la cola de equipos
  descubiertos.
- desconocidos(): las MACs que no son de ninguna máquina en un puerto donde «a la vez» se ven pocas (en la tabla de
  MACs) → el aviso 'U' y la cola.

Cada una devuelve un Resultado: cuántas filas ha creado y cambiado, los avisos que ha dado (tipo 'L': LLDP/CDP ha
cambiado un enlace apuntado a mano o por plantilla; tipo 'U': equipo desconocido en un puerto) y lo que va a la cola de
equipos descubiertos (ParaLaCola: cada uno, con descubrimiento.apuntar.apunta(**x.argumentos())). Aquí no se importa el
descubrimiento. El historial de lo que cambian lo firma «SNMP», con el motivo de cada cambio (por eso no se llaman
dentro de otro pghistory.context, que se quedaría con un solo motivo para todo).

Un puerto del switch que no estaba apuntado se crea solo con su nombre si lo leído dice que es un puerto de verdad
(Interfaz.es_puerto); lo demás (descripción, estado, velocidad...) lo pone aplica_interfaces().
Una MAC vista en una interfaz que no es un puerto (una VLAN, la CPU) va sin puerto. Los puertos del otro extremo de un
enlace no se crean: si el vecino no los tiene apuntados, el enlace va sin ese puerto.
"""
import ipaddress
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pghistory
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.utils import timezone

from nucleo.campos import normaliza_mac

from .borrar import une_iguales
from .campos import VLAN_MAXIMA, VLAN_MINIMA
from .models import (Enlace, EstadoPuertoRed, MacVista, ModoPuerto, OrigenEnlace, OrigenMacVista, PuertoRed,
                     PuertosRed)

AUTOR = 'SNMP'
# las fuentes de la cola de equipos descubiertos (descubrimiento.models.FuenteDescubierto)
FUENTE_TABLA_MACS = 'snmp_macs'
FUENTE_VECINO = 'snmp_vecino'
# los tipos de aviso del escáner (escaner.models.Aviso.Tipo) que dan las conexiones
AVISO_DESCONOCIDO = 'U'         # equipo desconocido en un puerto
AVISO_LLDP = 'L'                # LLDP/CDP cambia un enlace apuntado a mano o por plantilla
REPETIR_AVISO = timedelta(days=7)       # como el escáner (escaner/motor.py)
MARGEN_A_LA_VEZ = timedelta(hours=1)    # el menor entre una hora y los minutos entre consultas SNMP
MACS_POR_PUERTO = 5                     # el de siempre (si el de Ajustes no vale)
MAQUINAS_EN_EL_MOTIVO = 5
# Mb/s (10 Tb/s): una velocidad leída de más no es la de un puerto (como escaner/snmp/lectura.VELOCIDAD_MAXIMA), y no
# cabe en el campo
VELOCIDAD_MAXIMA = 10_000_000

# los nombres largos de los puertos de Cisco y los cortos con que los da ifName (CDP los anuncia largos)
CORTOS = {'gigabitethernet': 'gi', 'tengigabitethernet': 'te', 'fastethernet': 'fa', 'ethernet': 'et',
          'twogigabitethernet': 'tw', 'fivegigabitethernet': 'fi', 'twentyfivegige': 'twe',
          'fortygigabitethernet': 'fo', 'hundredgige': 'hu', 'port-channel': 'po'}
RE_PUERTO = re.compile(r'^([a-z][a-z-]*?)\s*([0-9].*)$')
RE_MAC = re.compile(r'^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$|^[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}$|^[0-9a-f]{12}$', re.I)


# ---------------------------------------------------------------------------------------------------- lo que devuelve
@dataclass
class ParaLaCola:
    """Un equipo para la cola de equipos descubiertos, con «visto por» = el switch."""
    fuente: str
    visto_por: object
    ahora: datetime
    mac: str | None = None
    ip: str | None = None
    nombre: str = ''
    modelo_detectado: str = ''
    motivo: str = ''            # por qué va (para el registro de quien lo apunta)

    def argumentos(self):
        """Los de descubrimiento.apuntar.apunta()."""
        salida = {'fuente': self.fuente, 'visto_por': self.visto_por, 'ahora': self.ahora, 'mac': self.mac,
                  'ip': self.ip}
        if self.nombre:
            salida['nombre'] = self.nombre
        if self.modelo_detectado:
            salida['modelo_detectado'] = self.modelo_detectado
        return salida


@dataclass
class Resultado:
    creados: int = 0            # MACs vistas o enlaces nuevos
    cambiados: int = 0          # MACs vistas puestas al día, enlaces cambiados o con su última vez puesta al día
    puertos: int = 0            # puertos del switch que no estaban apuntados
    avisos: list = field(default_factory=list)      # los escaner.Aviso creados
    cola: list = field(default_factory=list)        # ParaLaCola


# ---------------------------------------------------------------------------------------------------- utilidades
def clave_puerto(nombre):
    """El nombre de un puerto para compararlo: sin mayúsculas ni espacios y con el nombre corto de Cisco
    (GigabitEthernet1/0/1 = Gi1/0/1)."""
    nombre = ''.join(str(nombre or '').lower().split())
    m = RE_PUERTO.match(nombre)
    if m and m.group(1) in CORTOS:
        return CORTOS[m.group(1)] + m.group(2)
    return nombre


def nombre_de_puerto(nombre):
    """El nombre de un puerto leído como se guarda y como se busca: sin espacios de más (entre palabras, uno) y cortado
    a lo que cabe en el campo. El mismo al crearlo (aplica_interfaces, Puertos.del_switch) y al buscarlo
    (Puertos.busca): si no, el de un nombre que no cabe (los hay de más de 100 caracteres) no se encontraba, y al
    crearlo otra vez chocaba con el que ya estaba (el nombre es único en su máquina)."""
    largo = PuertoRed._meta.get_field('puerto').max_length
    return ' '.join(str(nombre or '').split())[:largo].strip()


def _lado(maquina, puerto):
    return f'{maquina} · {puerto.puerto}' if puerto is not None else str(maquina)


def _interfaz(interfaces, indice):
    """(nombre, es un puerto de verdad) de la interfaz con ese ifIndex en lo leído ('' si no se sabe). interfaces =
    Lectura.interfaces ({ifIndex: Interfaz}) o, más sencillo, {ifIndex: nombre}."""
    if not interfaces or indice is None:
        return '', False
    i = interfaces.get(indice)
    if i is None:
        return '', False
    if isinstance(i, str):
        return i.strip(), True
    return str(getattr(i, 'nombre', '') or '').strip(), bool(getattr(i, 'es_puerto', True))


def _mac(valor):
    """La MAC normalizada si el texto lo es (el chasis de LLDP puede ser también un nombre o una IP), o None."""
    valor = str(valor or '').strip()
    if not RE_MAC.match(valor):
        return None
    try:
        return normaliza_mac(valor)
    except ValueError:
        return None


def _ipv4(maquina):
    """La IP principal de la máquina, si es IPv4 (la de los avisos del escáner), o None."""
    ip = maquina.ip_principal if maquina.ip_principal_id else None
    if ip is None or ip.direccion.version != 4:
        return None
    return str(ip.direccion.ip)


def _avisa(tipo, texto, ahora, ip=None, mac=None, clave=None):
    """Un aviso del escáner, salvo si ya hay uno igual sin revisar o de los últimos 7 días (como escaner/motor.py).
    clave = los campos que lo hacen igual (por defecto, el texto). Devuelve el aviso o None."""
    from escaner.models import Aviso
    iguales = Aviso.objects.filter(tipo=tipo, **(clave or {'texto': texto}))
    if iguales.filter(Q(revisado__isnull=True) | Q(creado__gte=ahora - REPETIR_AVISO)).exists():
        return None
    return Aviso.objects.create(tipo=tipo, ip=ip, mac=mac, texto=texto, creado=ahora)


class Puertos:
    """Los puertos de red de una máquina por su nombre, leídos una vez: sin mayúsculas y, si así no está, con el nombre
    corto de Cisco (si eso da uno solo). Lo que se busca, como se guarda (nombre_de_puerto)."""

    def __init__(self, maquina):
        self.maquina = maquina
        self.exactos, self.cortos = {}, defaultdict(list)
        for p in PuertoRed.objects.filter(maquina=maquina):
            self._apunta(p)

    def _apunta(self, puerto):
        self.exactos[puerto.puerto.lower()] = puerto
        self.cortos[clave_puerto(puerto.puerto)].append(puerto)

    def busca(self, *nombres):
        nombres = [n for n in map(nombre_de_puerto, nombres) if n]
        for n in nombres:
            if n.lower() in self.exactos:
                return self.exactos[n.lower()]
        for n in nombres:
            candidatos = self.cortos.get(clave_puerto(n), [])
            if len(candidatos) == 1:
                return candidatos[0]
        return None

    def del_switch(self, nombre, es_puerto, ahora, resultado):
        """El puerto de la interfaz que ha leído el SNMP: el apuntado o, si es un puerto de verdad y no está, uno nuevo
        (solo con su nombre). None si no se sabe cuál es o si no es un puerto (una VLAN, la CPU)."""
        nombre = nombre_de_puerto(nombre)
        puerto = self.busca(nombre) if nombre else None
        if puerto is not None or not nombre or not es_puerto:
            return puerto
        puerto = PuertoRed(maquina=self.maquina, puerto=nombre, visto_por_ultima_vez=ahora)
        with pghistory.context(usuario=AUTOR, motivo=f'Lo ha leído el SNMP en «{self.maquina}»'):
            puerto.save()
        resultado.puertos += 1
        self._apunta(puerto)
        return puerto


# ---------------------------------------------------------------------------------------------------- puertos
# los datos [auto] de un puerto: los que pone el SNMP en cada lectura (los comentarios y «Es enlace (a mano)», nunca)
DATOS_AUTO = ('descripcion', 'estado', 'velocidad', 'modo', 'vlan_acceso', 'vlans_permitidas')


def _vlan(valor):
    return valor if isinstance(valor, int) and not isinstance(valor, bool) and VLAN_MINIMA <= valor <= VLAN_MAXIMA \
        else None


def datos_del_puerto(interfaz):
    """Lo que el SNMP pone en el puerto de una Interfaz leída: {campo: valor}. La descripción es el ifAlias (cortada a
    lo que cabe; si la Interfaz la trae a None, como la API del cortafuegos, no se toca); la velocidad, en Mb/s (None
    si el equipo da 0, desconectado o no lo sabe, o una que no puede ser). El modo y las VLANs solo si el equipo los
    dice (si no, se queda lo que había): de acceso, su VLAN y sin permitidas; troncal, sus VLANs ordenadas y sin VLAN
    de acceso."""
    largo = PuertoRed._meta.get_field('descripcion').max_length
    velocidad = getattr(interfaz, 'velocidad', 0)
    estado = getattr(interfaz, 'estado', '')
    datos = {'estado': estado if estado in EstadoPuertoRed.values else '',
             'velocidad': velocidad if isinstance(velocidad, int) and not isinstance(velocidad, bool)
             and 0 < velocidad <= VELOCIDAD_MAXIMA else None}
    descripcion = getattr(interfaz, 'descripcion', '')
    if descripcion is not None:         # None: lo leído no la dice (la API del cortafuegos), se queda la que hay
        datos['descripcion'] = ' '.join(str(descripcion or '').split())[:largo].strip()
    modo = getattr(interfaz, 'modo', '')
    if modo == ModoPuerto.ACCESO:
        datos.update(modo=modo, vlan_acceso=_vlan(getattr(interfaz, 'vlan_acceso', None)), vlans_permitidas=[])
    elif modo == ModoPuerto.TRONCAL:
        vlans = sorted({v for v in (getattr(interfaz, 'vlans', None) or []) if _vlan(v) is not None})
        datos.update(modo=modo, vlan_acceso=None, vlans_permitidas=vlans)
    return datos


def aplica_interfaces(switch, interfaces, ahora=None, autor=AUTOR, por='por SNMP'):
    """
    Los puertos leídos de un switch (interfaces = Lectura.interfaces: {ifIndex: Interfaz}, o una lista de Interfaz).
    Por cada interfaz que es un puerto de verdad (Interfaz.es_puerto): el puerto apuntado con ese nombre
    (Puertos.busca: sin mayúsculas o con el nombre corto de Cisco) o, si no está, uno nuevo. Le pone sus datos [auto]
    (datos_del_puerto) y guarda con historial solo los que cambian, firmados «SNMP» con el motivo «Leído por SNMP en
    «<switch>»» (lo leído por la API de un cortafuegos: autor «API», por «por la API»). El «visto por última vez» de
    todos va en bloque, fuera del historial.

    Nunca toca «Es enlace (a mano)» ni los comentarios. Un puerto que no sale en la lectura se queda como estaba (lo
    quita la limpieza de los 30 días). Uno cuyo modo no se sabe (el equipo no lo dice) se queda con el que tenía, salvo
    «de acceso» sin VLAN si el equipo dice que no tiene VLAN (Interfaz.sin_vlan: un PVID 0 o 4095), que pasa a no
    saberse. Unas pocas consultas por switch, no una por puerto. Devuelve un Resultado:
    puertos = los nuevos, cambiados = los que tenían algún dato distinto.
    """
    ahora = ahora or timezone.now()
    lista = list(interfaces.values() if isinstance(interfaces, dict) else interfaces or [])
    for intento in range(2):
        try:
            with transaction.atomic():
                return _aplica_interfaces(switch, lista, ahora, autor, por)
        except IntegrityError:
            # otro lo ha apuntado a la vez (una plantilla): se vuelve a leer lo que hay
            if intento:
                raise
    return None     # (no se llega)


def _aplica_interfaces(switch, interfaces, ahora, autor, por):
    r = Resultado()
    puertos = Puertos(switch)
    nuevos, cambiados, vistos = [], [], set()
    for i in sorted(interfaces, key=lambda i: getattr(i, 'indice', 0) or 0):
        nombre = nombre_de_puerto(getattr(i, 'nombre', ''))
        if not nombre or not getattr(i, 'es_puerto', False):
            continue
        datos = datos_del_puerto(i)
        puerto = puertos.busca(nombre)
        if puerto is None:
            puerto = PuertoRed(maquina=switch, puerto=nombre, visto_por_ultima_vez=ahora, **datos)
            nuevos.append(puerto)
            puertos._apunta(puerto)
            continue
        if puerto.pk is None or puerto.pk in vistos:
            continue            # dos interfaces que dan el mismo puerto: vale la primera
        vistos.add(puerto.pk)
        if getattr(i, 'sin_vlan', False) and puerto.modo == ModoPuerto.ACCESO and puerto.vlan_acceso is None:
            # el equipo dice que no tiene VLAN (PVID 0 o 4095): «de acceso» sin VLAN es lo que dejaba una lectura que
            # tomaba ese PVID por una VLAN, y vuelve a «no se sabe». Con una VLAN (a mano, de plantilla), se queda
            datos = {**datos, 'modo': ''}
        cambia = [campo for campo, valor in datos.items() if getattr(puerto, campo) != valor]
        if cambia:
            for campo in cambia:
                setattr(puerto, campo, datos[campo])
            puerto.modificado = ahora
            cambiados.append(puerto)
    if nuevos or cambiados:
        with pghistory.context(usuario=autor, motivo=f'Leído {por} en «{switch}»'):
            PuertoRed.objects.bulk_create(nuevos)
            PuertoRed.objects.bulk_update(cambiados, [*DATOS_AUTO, 'modificado'])
    if vistos:
        PuertoRed.objects.filter(pk__in=vistos).filter(
            Q(visto_por_ultima_vez__isnull=True) | Q(visto_por_ultima_vez__lt=ahora)).update(visto_por_ultima_vez=ahora)
    r.puertos, r.cambiados = len(nuevos), len(cambiados)
    return r


# ---------------------------------------------------------------------------------------------------- tabla de MACs
def aplica_tabla_macs(switch, filas, ahora=None, interfaces=None):
    """
    La tabla de MACs leída de un switch: crea las MACs vistas que no estaban (origen SNMP) y pone al día la última vez
    de las que ya estaban (el mismo switch, puerto, MAC y VLAN; conservan su origen, salvo la de su tabla ARP, que pasa
    a SNMP) y el «visto por última vez» de los puertos donde se ven. filas = Lectura.macs (cada una con mac, interfaz =
    ifIndex o None, vlan); interfaces = Lectura.interfaces. Unas pocas consultas por switch, no una por MAC.
    """
    ahora = ahora or timezone.now()
    for intento in range(2):
        try:
            with transaction.atomic():
                return _aplica_tabla_macs(switch, filas, ahora, interfaces)
        except IntegrityError:
            # otro la ha apuntado a la vez (una plantilla): se vuelve a leer lo que hay
            if intento:
                raise
    return None     # (no se llega)


def _aplica_tabla_macs(switch, filas, ahora, interfaces):
    r = Resultado()
    puertos = Puertos(switch)
    de_interfaz, vistas = {}, set()
    for fila in filas:
        try:
            mac = normaliza_mac(fila.mac)
        except (ValueError, TypeError):
            continue
        vlan = fila.vlan if isinstance(fila.vlan, int) and VLAN_MINIMA <= fila.vlan <= VLAN_MAXIMA else None
        if fila.interfaz not in de_interfaz:
            de_interfaz[fila.interfaz] = puertos.del_switch(*_interfaz(interfaces, fila.interfaz), ahora, r)
        puerto = de_interfaz[fila.interfaz]
        vistas.add((puerto.pk if puerto is not None else None, mac, vlan))
    if not vistas:
        return r

    ya, de_arp = {}, []
    for pk, p, m, v, primera, ultima, origen in MacVista.objects.filter(
            switch=switch, mac__in={m for _, m, _ in vistas}).values_list(
            'pk', 'puerto_id', 'mac', 'vlan', 'primera_vez', 'ultima_vez', 'origen'):
        ya[(p, m, v)] = (pk, primera, ultima)
        if origen == OrigenMacVista.ARP and (p, m, v) in vistas:
            de_arp.append(pk)
    nuevas = [MacVista(switch=switch, puerto_id=p, mac=m, vlan=v, primera_vez=ahora, ultima_vez=ahora,
                       origen=OrigenMacVista.SNMP) for p, m, v in sorted(vistas, key=str) if (p, m, v) not in ya]
    if nuevas or de_arp:
        with pghistory.context(usuario=AUTOR, motivo=f'Tabla de MACs de «{switch}»'):
            MacVista.objects.bulk_create(nuevas)
            # la que estaba por la tabla ARP del mismo equipo pasa a ser de su tabla de MACs, que es más precisa
            MacVista.objects.filter(pk__in=de_arp).update(origen=OrigenMacVista.SNMP)
    viejas = [ya[k] for k in vistas if k in ya]
    # la última vez, la más reciente; la primera, la más antigua (la última no cuenta en el historial)
    r.creados = len(nuevas)
    r.cambiados = MacVista.objects.filter(pk__in=[pk for pk, _, ultima in viejas if ultima < ahora]).update(
        ultima_vez=ahora)
    antes = [pk for pk, primera, _ in viejas if primera > ahora]
    if antes:
        with pghistory.context(usuario=AUTOR, motivo=f'Tabla de MACs de «{switch}»'):
            MacVista.objects.filter(pk__in=antes).update(primera_vez=ahora)
    PuertoRed.objects.filter(pk__in={p for p, _, _ in vistas if p}).filter(
        Q(visto_por_ultima_vez__isnull=True) | Q(visto_por_ultima_vez__lt=ahora)).update(visto_por_ultima_vez=ahora)
    return r


# ---------------------------------------------------------------------------------------------------- tabla ARP
def _fisica(nombre):
    """El nombre de la interfaz física de una subinterfaz («ethernet1/2.20» → «ethernet1/2», «Gi0/0.100» → «Gi0/0»,
    «ae1.20» → «ae1»); '' si no lo es."""
    base, punto, numero = str(nombre or '').strip().rpartition('.')
    return base if punto and base and numero.isascii() and numero.isdigit() else ''


def _cuenta_en_arp(mac):
    """¿Una MAC de la tabla ARP que puede ser de un equipo? No las de multidifusión (ni la de difusión) ni la de todo
    ceros (las aleatorias sí, como en la tabla de MACs)."""
    return bool(mac) and mac != '00:00:00:00:00:00' and not int(mac[:2], 16) & 1


def aplica_tabla_arp(router, entradas, ahora=None, interfaces=None, propias=(), autor=AUTOR):
    """
    La tabla ARP leída de un router, un switch de capa 3 o un cortafuegos, en las MACs vistas de sus puertos (origen
    «Tabla ARP»): a qué puerto del cortafuegos está conectado cada equipo. entradas = Lectura.arp (cada una con ip, mac,
    interfaz = el ifIndex de la interfaz por la que la ve y, si el equipo lo dice, puerto = el nombre de su puerto
    físico, como la API de un PAN-OS o, por SNMP, el de debajo de una VLAN según ifStackTable, y su vlan);
    interfaces = Lectura.interfaces; propias = las IPs del propio equipo.

    - El puerto: el que dice la entrada (con la VLAN de la entrada, si la dice: la de la VLAN de un FortiGate) o, si
      no, el de su interfaz (Puertos.busca: el apuntado con ese nombre) o, si es una subinterfaz (ethernet1/2.20,
      Gi0/0.100), el de su interfaz física, con la VLAN de la subinterfaz si se sabe. No se crean puertos (los ha
      puesto ya aplica_interfaces con lo leído): lo visto en una interfaz que no es un puerto ni de uno (un túnel, una
      VLAN sin un solo puerto debajo) no se apunta.
    - Las nuevas (otro router, puerto, MAC o VLAN), con su historial («SNMP» o, por la API, «API», con el motivo
      «Tabla ARP de «<router>»»). Las que ya estaban de la tabla ARP solo cambian su última vez (sin historial). Si
      esa MAC ya está en ese puerto y esa VLAN por la tabla de MACs (o a mano, o por plantilla), no se toca: la tabla
      ARP no dice que el equipo responda (el router la guarda horas después de que se apague).
    - No cuentan las direcciones del propio equipo ni las MACs de multidifusión o de todo ceros. La misma MAC con varias
      IPs (un proxy ARP) va una vez.
    Unas pocas consultas por equipo, no una por entrada. Devuelve un Resultado: creados = las nuevas, cambiados = las
    puestas al día.
    """
    ahora = ahora or timezone.now()
    for intento in range(2):
        try:
            with transaction.atomic():
                return _aplica_tabla_arp(router, entradas, ahora, interfaces, propias, autor)
        except IntegrityError:
            # otro la ha apuntado a la vez (una plantilla): se vuelve a leer lo que hay
            if intento:
                raise
    return None     # (no se llega)


def _de_la_entrada(puertos, interfaces, entrada):
    """(el PuertoRed del router de una entrada ARP o None, su VLAN o None)."""
    i = interfaces.get(entrada.interfaz) if interfaces and entrada.interfaz is not None else None
    vlan = None
    if i is not None and not isinstance(i, str) and getattr(i, 'modo', '') == ModoPuerto.ACCESO:
        vlan = _vlan(getattr(i, 'vlan_acceso', None))
    if vlan is None:            # la de la VLAN por la que la ve, si su nombre la dice (lectura.Lector.arp)
        vlan = _vlan(getattr(entrada, 'vlan', None))
    nombre, es_puerto = _interfaz(interfaces, entrada.interfaz)
    fisico = str(getattr(entrada, 'puerto', '') or '').strip()
    puerto = puertos.busca(fisico) if fisico else None
    if puerto is None and nombre:
        fisico = nombre if es_puerto else _fisica(nombre)
        puerto = puertos.busca(fisico) if fisico else None
    return puerto, vlan


def _aplica_tabla_arp(router, entradas, ahora, interfaces, propias, autor):
    r = Resultado()
    propias = {str(p).strip() for p in propias}
    puertos = Puertos(router)
    vistas = set()
    for e in entradas:
        if str(e.ip).strip() in propias:
            continue
        try:
            mac = normaliza_mac(e.mac)
        except (ValueError, TypeError):
            continue
        if not _cuenta_en_arp(mac):
            continue
        puerto, vlan = _de_la_entrada(puertos, interfaces, e)
        if puerto is not None and puerto.pk is not None:
            vistas.add((puerto.pk, mac, vlan))
    if not vistas:
        return r
    ya = {(p, m, v): (pk, origen, ultima) for pk, p, m, v, origen, ultima in MacVista.objects.filter(
        switch=router, puerto__in={p for p, _, _ in vistas}, mac__in={m for _, m, _ in vistas}).values_list(
        'pk', 'puerto_id', 'mac', 'vlan', 'origen', 'ultima_vez')}
    nuevas = [MacVista(switch=router, puerto_id=p, mac=m, vlan=v, primera_vez=ahora, ultima_vez=ahora,
                       origen=OrigenMacVista.ARP) for p, m, v in sorted(vistas, key=str) if (p, m, v) not in ya]
    if nuevas:
        with pghistory.context(usuario=autor, motivo=f'Tabla ARP de «{router}»'):
            MacVista.objects.bulk_create(nuevas)
    r.creados = len(nuevas)
    # las de la tabla ARP, su última vez (la de la tabla de MACs, a mano o de plantilla no se tocan)
    al_dia = [pk for k, (pk, origen, ultima) in ya.items() if k in vistas and origen == OrigenMacVista.ARP
              and ultima < ahora]
    if al_dia:
        r.cambiados = MacVista.objects.filter(pk__in=al_dia).update(ultima_vez=ahora)
    return r


# ---------------------------------------------------------------------------------------------------- vecinos
def _por_nombre(nombre):
    """Las máquinas que se llaman así (sin mayúsculas). Si ninguna, por el nombre corto: sw-core.example.org =
    sw-core, y sw-core = sw-core.example.org."""
    from maquinas.models import Maquina
    nombre = ' '.join(str(nombre or '').split())
    if not nombre:
        return []
    exactas = list(Maquina.objects.filter(nombre__iexact=nombre).order_by('pk'))
    if exactas:
        return exactas
    try:
        ipaddress.ip_address(nombre)
        return []
    except ValueError:
        pass
    corto = nombre.split('.')[0]
    if not corto:
        return []
    return list(Maquina.objects.filter(Q(nombre__iexact=corto) | Q(nombre__istartswith=f'{corto}.')).order_by('pk'))


def _por_mac(chasis):
    from maquinas.models import MAC
    mac = _mac(chasis)
    if mac is None:
        return []
    return [m.maquina for m in MAC.objects.filter(direccion=mac, maquina__isnull=False).select_related('maquina')]


def _por_ip(ip):
    from red.models import DireccionIP
    try:
        direccion = ipaddress.ip_address(str(ip or '').strip())
    except ValueError:
        return []
    maquinas = {}
    for o in DireccionIP.objects.filter(direccion__host_es=str(direccion), maquina__isnull=False).select_related(
            'maquina'):
        maquinas[o.maquina_id] = o.maquina
    return list(maquinas.values())


def reconoce(vecino):
    """
    La máquina que es un vecino LLDP/CDP: por su nombre; si eso no da una sola, por la MAC del chasis, y si
    tampoco, por la IP de gestión. Devuelve (máquina, cómo se ha reconocido) o (None, por qué no).
    """
    caminos = (('su nombre', lambda: _por_nombre(vecino.nombre)),
               ('la MAC del chasis', lambda: _por_mac(vecino.chasis)),
               ('la IP de gestión', lambda: _por_ip(vecino.ip)))
    varias = []
    for camino, busca in caminos:
        candidatas = busca()
        if len(candidatas) == 1:
            return candidatas[0], f'por {camino}'
        if candidatas:
            nombres = ', '.join(f'«{m}»' for m in candidatas[:MAQUINAS_EN_EL_MOTIVO])
            varias.append(f'{camino} casa con {len(candidatas)} máquinas ({nombres})')
    if varias:
        return None, '; '.join(varias) + ': no se sabe cuál es'
    return None, 'no es ninguna máquina del inventario'


@dataclass
class _Visto:
    """Un vecino reconocido: el cable va del puerto p del switch (None si no se sabe) al puerto q de la máquina."""
    maquina: object
    p: object = None
    q: object = None

    def cabe(self, otro):
        """El otro dice lo mismo o menos (el mismo vecino por LLDP y por CDP)."""
        return (self.maquina.pk == otro.maquina.pk and (otro.p is None or self.p is not None and otro.p.pk == self.p.pk)
                and (otro.q is None or self.q is not None and otro.q.pk == self.q.pk))


class _Vecinos:
    def __init__(self, switch, ahora, interfaces):
        self.s, self.ahora, self.interfaces = switch, ahora, interfaces
        self.r = Resultado()
        self.puertos = {switch.pk: Puertos(switch)}
        self.cogidos = set()
        self._ip = False

    def puertos_de(self, maquina):
        if maquina.pk not in self.puertos:
            self.puertos[maquina.pk] = Puertos(maquina)
        return self.puertos[maquina.pk]

    # ---------------------------------------------------------------- qué ve
    def vistos(self, vecinos):
        vistos = []
        for v in vecinos:
            maquina, como = reconoce(v)
            if maquina is None:
                self.r.cola.append(ParaLaCola(
                    fuente=FUENTE_VECINO, visto_por=self.s, ahora=self.ahora, mac=_mac(v.chasis),
                    ip=str(v.ip or '').strip() or None, nombre=' '.join(str(v.nombre or '').split()),
                    modelo_detectado=' '.join(str(getattr(v, 'plataforma', '') or '').split()),
                    motivo=f'Vecino {getattr(v, "protocolo", "") or "LLDP/CDP"} de «{self.s}»: {como}.'))
                continue
            if maquina.pk == self.s.pk:
                continue            # se ve a sí mismo (un cable entre dos puertos suyos): un enlace une dos equipos
            p = self.puertos[self.s.pk].del_switch(*_interfaz(self.interfaces, v.interfaz), self.ahora, self.r)
            q = self.puertos_de(maquina).busca(v.puerto, getattr(v, 'descripcion_puerto', ''))
            vistos.append(_Visto(maquina, p, q))
        # el mismo vecino por LLDP y por CDP es uno; dos vecinos en el mismo puerto: el segundo, sin ese puerto
        salida, usados = [], set()
        for o in sorted(vistos, key=lambda o: -((o.p is not None) + (o.q is not None))):
            if o.p is not None and o.p.pk in usados:
                o.p = None
            if o.q is not None and o.q.pk in usados:
                o.q = None
            if any(k.cabe(o) for k in salida):
                continue
            salida.append(o)
            usados |= {x.pk for x in (o.p, o.q) if x is not None}
        return salida

    # ---------------------------------------------------------------- qué enlace es cada uno
    def lados(self, enlace, maquina):
        """(letra del switch, letra de la máquina) en el enlace: 'a', 'b' o None si no está en él."""
        def letra(m):
            return 'a' if enlace.equipo_a_id == m.pk else 'b' if enlace.equipo_b_id == m.pk else None
        return letra(self.s), letra(maquina)

    def encaje(self, o, enlace):
        """Para elegir el enlace de lo visto (lo menor, mejor): primero los que unen los mismos dos equipos y no chocan
        (como mucho, les faltan puertos); luego los demás (los mismos dos equipos con otros puertos, o el que tiene uno
        de sus puertos con otro equipo). En cada grupo, el que coincide en más puertos, el de los mismos dos equipos y,
        al final, el más antiguo."""
        ls, lm = self.lados(enlace, o.maquina)
        pareja = ls is not None and lm is not None
        if pareja:
            ps, pm = getattr(enlace, f'puerto_{ls}_id'), getattr(enlace, f'puerto_{lm}_id')
            coinciden = (o.p is not None and ps == o.p.pk) + (o.q is not None and pm == o.q.pk)
            choca = (o.p is not None and ps is not None and ps != o.p.pk) or (
                o.q is not None and pm is not None and pm != o.q.pk)
        else:
            coinciden, choca = 1, True      # tiene su puerto, pero con otro equipo
        return bool(choca), -coinciden, not pareja, enlace.pk

    def candidatos(self, o):
        condicion = (Q(equipo_a=self.s, equipo_b=o.maquina) | Q(equipo_a=o.maquina, equipo_b=self.s))
        for x in (o.p, o.q):
            if x is not None:
                condicion |= Q(puerto_a=x) | Q(puerto_b=x)
        return list(Enlace.objects.filter(condicion))

    def asigna(self, vistos):
        """{índice de lo visto: enlace}: cada uno, el que mejor encaja (sin que dos se queden con el mismo)."""
        parejas = sorted((self.encaje(o, e), i, e) for i, o in enumerate(vistos) for e in self.candidatos(o))
        asignados = {}
        for _, i, e in parejas:
            if i not in asignados and e.pk not in self.cogidos:
                asignados[i] = e
                self.cogidos.add(e.pk)
        return asignados

    # ---------------------------------------------------------------- cambiarlo
    def aplica(self, vecinos):
        vistos = self.vistos(vecinos)
        asignados = self.asigna(vistos)
        for i, o in enumerate(vistos):
            self.aplica_uno(o, asignados.get(i))
        return self.r

    def al_dia(self, o, enlace):
        """El enlace leído de nuevo: puede haber cambiado al aplicar lo demás (se le ha quitado un puerto) o haberse
        unido con otro igual; entonces, el que mejor encaje de los que no son de otro."""
        if enlace is None:
            return None
        enlace = Enlace.objects.filter(pk=enlace.pk).first()
        if enlace is None:
            libres = [e for e in self.candidatos(o) if e.pk not in self.cogidos]
            enlace = min(libres, key=lambda e: self.encaje(o, e), default=None)
            if enlace is not None:
                self.cogidos.add(enlace.pk)
        return enlace

    def visto(self, o):
        return f'LLDP/CDP ve «{_lado(self.s, o.p)}» conectado a «{_lado(o.maquina, o.q)}»'

    def aviso(self, texto):
        if self._ip is False:
            self._ip = _ipv4(self.s)
        aviso = _avisa(AVISO_LLDP, texto, self.ahora, ip=self._ip)
        if aviso is not None:
            self.r.avisos.append(aviso)

    def suelta(self, o, enlace):
        """Los puertos de lo visto, fuera de los demás enlaces (un puerto va en uno solo)."""
        for puerto in (o.p, o.q):
            if puerto is None:
                continue
            otros = Enlace.objects.de_puerto(puerto)
            if enlace is not None:
                otros = otros.exclude(pk=enlace.pk)
            for otro in otros:
                antes = str(otro)
                letra = 'a' if otro.puerto_a_id == puerto.pk else 'b'
                setattr(otro, f'puerto_{letra}', None)
                motivo = f'{self.visto(o)}: el enlace se queda sin «{puerto}»'
                with pghistory.context(usuario=AUTOR, motivo=motivo):
                    otro.save()
                    une_iguales(otro, 'al verlo LLDP/CDP en otro sitio')
                self.r.cambiados += 1
                if otro.origen != OrigenEnlace.LLDP:
                    self.aviso(f'{self.visto(o)}: el enlace apuntado {_como(otro)} «{antes}» se queda sin ese puerto.')

    def aplica_uno(self, o, enlace):
        enlace = self.al_dia(o, enlace)
        self.suelta(o, enlace)
        enlace = self.al_dia(o, enlace)
        if enlace is None:
            nuevo = Enlace(equipo_a=self.s, puerto_a=o.p, equipo_b=o.maquina, puerto_b=o.q, origen=OrigenEnlace.LLDP,
                           ultima_vez=self.ahora)
            with pghistory.context(usuario=AUTOR, motivo=f'Lo ha visto LLDP/CDP desde «{self.s}»'):
                nuevo.save()
            self.r.creados += 1
            return
        antes, como = str(enlace), _como(enlace)
        ls, lm = self.lados(enlace, o.maquina)
        # el lado que no es de ninguno de los dos (el cable iba a otro equipo) pasa a ser el del que falta
        ls = ls or ('b' if lm == 'a' else 'a')
        lm = lm or ('b' if ls == 'a' else 'a')
        despues = {}
        for letra, maquina, puerto in ((ls, self.s, o.p), (lm, o.maquina, o.q)):
            ya_era = getattr(enlace, f'equipo_{letra}_id') == maquina.pk
            despues[f'equipo_{letra}_id'] = maquina.pk
            despues[f'puerto_{letra}_id'] = (puerto.pk if puerto is not None
                                             else getattr(enlace, f'puerto_{letra}_id') if ya_era else None)
        cambia = {campo: valor for campo, valor in despues.items() if getattr(enlace, campo) != valor}
        # no choca si solo se le rellenan los puertos que le faltaban: conserva su origen
        choca = any(not campo.startswith('puerto_') or getattr(enlace, campo) is not None for campo in cambia)
        for campo, valor in cambia.items():
            setattr(enlace, campo, valor)
        enlace.ultima_vez = self.ahora
        if not cambia:
            enlace.save(update_fields=['ultima_vez'])
            self.r.cambiados += 1
            return
        gana = choca and enlace.origen != OrigenEnlace.LLDP
        if gana:
            enlace.origen = OrigenEnlace.LLDP
        if not choca:
            motivo = f'{self.visto(o)}: se rellenan los puertos que faltaban'
        elif gana:
            motivo = f'{self.visto(o)}: gana LLDP/CDP sobre lo apuntado {como} («{antes}»)'
        else:
            motivo = f'{self.visto(o)}: el cable ha cambiado de sitio (antes, «{antes}»)'
        with pghistory.context(usuario=AUTOR, motivo=motivo):
            enlace.save()
            une_iguales(enlace, 'al verlo LLDP/CDP')
        self.r.cambiados += 1
        if gana:
            self.aviso(f'{self.visto(o)}: el enlace apuntado {como} «{antes}» pasa a ser «{enlace}», con origen '
                       f'LLDP/CDP.')


def _como(enlace):
    return {OrigenEnlace.A_MANO: 'a mano', OrigenEnlace.PLANTILLA: 'por plantilla',
            OrigenEnlace.SUGERENCIA: 'al aceptar una sugerencia'}.get(enlace.origen, 'por LLDP/CDP')


def aplica_vecinos(switch, vecinos, ahora=None, interfaces=None):
    """
    Los vecinos LLDP/CDP leídos de un switch. vecinos = Lectura.vecinos (cada uno con interfaz = ifIndex del
    puerto del switch, nombre, puerto, chasis, ip...); interfaces = Lectura.interfaces.

    - El vecino que no se reconoce (reconoce()) va a la cola de equipos descubiertos, con «visto por» = el switch.
    - Reconocido y sin enlace: se crea con origen LLDP/CDP.
    - Con un enlace que solo dice menos (le faltan puertos): se le rellenan y conserva su origen.
    - Con uno que dice otra cosa: si es de LLDP/CDP, el cable ha cambiado de sitio y el enlace se mueve; si está
      apuntado a mano o por plantilla, gana LLDP/CDP: se cambia, pasa a origen LLDP/CDP y queda un aviso 'L'. No se
      crea otro. Un enlace que tenía el puerto y va a otro equipo se queda sin él (con aviso, si no era de LLDP/CDP).
    - Todos los vistos, con la última vez visto de ahora.
    """
    ahora = ahora or timezone.now()
    with transaction.atomic():
        return _Vecinos(switch, ahora, interfaces).aplica(vecinos)


# ---------------------------------------------------------------------------------------------------- desconocidos
def _vale(valor):
    """Un número entero de Ajustes que vale: de 1 en adelante."""
    return isinstance(valor, int) and not isinstance(valor, bool) and valor >= 1


def margen_a_la_vez(ajustes=None):
    """Lo que es «a la vez» desde lo más reciente de un switch: el menor entre una hora y los minutos entre
    consultas SNMP de los Ajustes (una hora si su valor no vale)."""
    from nucleo.models import Ajustes
    minutos = (Ajustes.actuales() if ajustes is None else ajustes).minutos_snmp
    return min(MARGEN_A_LA_VEZ, timedelta(minutes=minutos)) if _vale(minutos) else MARGEN_A_LA_VEZ


def macs_por_puerto(ajustes=None):
    """Las «MACs por puerto sin avisar» de los Ajustes (las de siempre si su valor no vale)."""
    from nucleo.models import Ajustes
    valor = (Ajustes.actuales() if ajustes is None else ajustes).macs_por_puerto
    return valor if _vale(valor) else MACS_POR_PUERTO


def desconocidos(switch, ahora=None):
    """
    Las MACs que no son de ninguna máquina vistas en un puerto del switch que no es enlace en el que «a la vez» se
    ven tantas MACs como «MACs por puerto sin avisar» de los Ajustes, o menos (en uno con más, un punto de acceso o un
    hipervisor, no se avisa). «A la vez» = lo visto en la última lectura del switch: desde lo más reciente de su tabla
    de MACs, con el margen de margen_a_la_vez(). Da el aviso 'U' de cada una (no se repite en 7 días, como los del
    escáner) y las devuelve todas para la cola.
    """
    from escaner.models import Aviso
    from maquinas.models import MAC
    from nucleo.models import Ajustes
    ahora = ahora or timezone.now()
    r = Resultado()
    # solo la tabla de MACs: la tabla ARP de un router ya manda lo suyo a la cola (escaner/snmp/aplica.aplica_arp)
    ultima = MacVista.objects.de_tabla_de_macs().filter(switch=switch).aggregate(ultima=Max('ultima_vez'))['ultima']
    if ultima is None:
        return r
    ajustes = Ajustes.actuales()
    vistas = (MacVista.objects.de_tabla_de_macs().filter(switch=switch, puerto__isnull=False,
                                                         ultima_vez__gte=ultima - margen_a_la_vez(ajustes))
              .filter(~PuertosRed.condicion_es_enlace('puerto__')).select_related('puerto')
              .order_by('-ultima_vez', '-pk'))
    por_puerto = defaultdict(dict)          # puerto -> {MAC: la vista más reciente}
    for v in vistas:
        por_puerto[v.puerto].setdefault(v.mac, v)
    limite = macs_por_puerto(ajustes)
    candidatas = {}
    for puerto, macs in por_puerto.items():
        if len(macs) <= limite:
            for mac, v in macs.items():
                if mac not in candidatas or v.ultima_vez > candidatas[mac].ultima_vez:
                    candidatas[mac] = v
    if not candidatas:
        return r
    conocidas = set(MAC.objects.filter(direccion__in=list(candidatas), maquina__isnull=False)
                    .values_list('direccion', flat=True))
    ya_avisadas = set(Aviso.objects.filter(tipo=AVISO_DESCONOCIDO, mac__in=list(candidatas)).filter(
        Q(revisado__isnull=True) | Q(creado__gte=ahora - REPETIR_AVISO)).values_list('mac', flat=True))
    nuevos = []
    for mac, v in sorted(candidatas.items(), key=lambda x: (x[1].puerto.puerto, x[0])):
        if mac in conocidas:
            continue
        donde = f'«{switch} · {v.puerto.puerto}»' + (f' (VLAN {v.vlan})' if v.vlan else '')
        if mac not in ya_avisadas:
            nuevos.append(Aviso(tipo=AVISO_DESCONOCIDO, mac=mac, creado=ahora, texto=(
                f'Equipo desconocido en {donde}: la MAC {mac.upper()} no es de ninguna máquina del inventario.')))
        r.cola.append(ParaLaCola(fuente=FUENTE_TABLA_MACS, visto_por=switch, ahora=v.ultima_vez, mac=mac,
                                 motivo=f'MAC sin máquina en {donde}.'))
    r.avisos = Aviso.objects.bulk_create(nuevos)
    return r
