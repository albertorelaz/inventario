"""
Cómo entra un equipo en la cola de equipos descubiertos: apunta(), a la que llaman el escáner, la tabla de MACs de los
switches, la tabla ARP de los routers, sus vecinos LLDP/CDP, las máquinas virtuales nuevas de la API de un hipervisor
(escaner/hipervisores) y la plantilla Resultado de escaneo.

- Una fila por equipo: por su MAC o, si no trae una que cuente, por su IP. Si ya está, se pone al día: la última vez
  que se vio, de dónde, la IP y lo detectado (lo vacío no borra lo que ya había).
- una MAC administrada localmente (su segunda cifra es 2, 6, A o E: las aleatorias de los móviles) no cuenta,
  salvo las de las máquinas virtuales QEMU/KVM (52:54:00) y las que da la configuración de una máquina virtual (la API
  de su hipervisor: mac_fija); tampoco las de multidifusión ni la de todo ceros.
- una IP que no está registrada se da de alta como lo hace el escáner (escaner/altas.py), salvo si es de un rango
  DHCP o la de red o la de difusión de su segmento (o no cae en ningún segmento): entonces el equipo se apunta solo
  por su MAC y, sin una que cuente, no se apunta (y se dice por qué). Entra en «Revisar» o, si su MAC es de una sola
  máquina que no está excluida del descubrimiento, Asignada y enlazada a ella.
- Lo que ya está en el inventario no entra: una MAC que es de una máquina o, sin MAC, una IP que es de una. Su IP,
  si no está registrada, se da de alta como hace el escáner (Asignada a esa máquina; si está excluida del
  descubrimiento, en «Revisar»: puede ser otra IP de esa máquina).
- Cada vez que se ve, su fila toma la IP con la que se ha visto; si esa IP no se registra, se queda sin IP (la
  de antes ya no es la suya y, al asociarlo, pasaría a la máquina).
- uno dado de alta o asociado cuya máquina ya no lo tiene (se borró, ya no tiene su MAC o, sin MAC, la IP ya no
  es suya) vuelve a pendiente al verlo; su ficha sigue diciendo con qué máquina se revisó.
Lo que va a hacer apunta() lo dice antes mira(), sin guardar nada (la revisión de la plantilla Resultado de escaneo).
"""
import ipaddress
from contextlib import nullcontext
from dataclasses import dataclass, field

import pghistory
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from nucleo.campos import normaliza_mac

from .models import CON_MAQUINA, DETECTADOS, NO_RESPONDEN, EquipoDescubierto, EstadoDescubierto, FuenteDescubierto

QEMU_KVM = '52:54:00'


@dataclass
class Apunte:
    """Lo que ha hecho apunta(): la fila (None si no se apuntó), si es nueva y lo que hay que contar (por qué no se
    apuntó, o qué no se tuvo en cuenta)."""
    equipo: EquipoDescubierto = None
    nuevo: bool = False
    avisos: list = field(default_factory=list)
    ip: object = None               # la IP que no estaba registrada y se ha dado de alta (en Revisar o, Asignada)

    @property
    def texto(self):
        return ' '.join(self.avisos)


def cuenta(mac):
    """¿La MAC (ya normalizada, aa:bb:cc:dd:ee:ff) identifica a un equipo? No las aleatorias (administradas
    localmente) salvo las de QEMU/KVM, ni las de multidifusión, ni la de todo ceros."""
    if not mac or mac == '00:00:00:00:00:00':
        return False
    primero = int(mac[:2], 16)
    if primero & 1:                                 # multidifusión (y difusión)
        return False
    if primero & 2:                                 # administrada localmente: aleatoria
        return mac.startswith(QEMU_KVM)
    return True


def _segmento(direccion, vrf):
    """El segmento más pequeño que contiene la IP y no agrupa a otros (como DireccionIP.clean: el escáner no recorre
    los contenedores, y una IP que solo cae en uno no tendría su máscara)."""
    from red.models import Segmento, _masklen
    return next((s for s in Segmento.objects.filter(red__contiene=str(direccion), vrf=vrf)
                 .annotate(largo=_masklen('red')).order_by('-largo') if not s.es_contenedor), None)


def con_motivo(motivo):
    """El motivo de lo que se guarda en el historial, salvo si ya lo pone quien llama (una importación: «Importación
    (fichero)»; el escáner, el suyo): pghistory junta los contextos anidados en uno solo, y el motivo de dentro pisaría
    el de fuera para todo lo que se guarda en él (también lo de antes)."""
    from pghistory.runtime import _tracker      # el contexto en el que se está (pghistory no da otra forma de verlo)
    actual = getattr(_tracker, 'value', None)
    if actual is not None and actual.metadata.get('motivo'):
        return nullcontext()
    return pghistory.context(motivo=motivo[:500])


def no_se_registra(direccion, vrf=None):
    """(Por qué una IP no registrada no se da de alta, su segmento). El motivo es '' si se da de alta (lo decide
    escaner/altas.se_registra, como en la pasada del escáner); si no: es de un rango DHCP, es la de red o la de difusión
    de su segmento, o no cae en ningún segmento."""
    from escaner import altas
    segmento = _segmento(direccion, vrf)
    if segmento is None:
        return 'no cae en ningún segmento', None
    dhcp = altas.rangos_dhcp(segmento.vrf_id)
    if altas.se_registra(direccion, segmento, dhcp):
        return '', segmento
    if altas.en_dhcp(direccion, dhcp):
        return 'es de un rango DHCP', segmento
    red = segmento.red
    return f'es la dirección {"de red" if direccion == red.network_address else "de difusión"} de {red}', segmento


def enlace_por_su_mac(mac):
    """Como escaner/altas.enlace_por_mac: la máquina (altas.Enlace) a la que se enlaza la IP que se da de alta, si su
    MAC es de una sola que no está excluida del descubrimiento; si no, None (entra en «Revisar», sin máquina)."""
    from escaner.altas import enlace_por_mac
    return enlace_por_mac([mac]) if mac else None


def da_de_alta_la_ip(direccion, segmento, vrf, mac, fuente, ahora, visto_por=None):
    """La IP que no estaba registrada, como la da de alta el escáner (escaner/altas.alta_de_ip): Asignada y enlazada a
    su máquina si su MAC es de una sola que no está excluida del descubrimiento; si no, en «Revisar».
    Una de la tabla ARP de un router o un cortafuegos (por SNMP o por su API) no cuenta como respuesta: el router guarda
    la entrada horas después de que el equipo se apague, así que la IP se queda sin «Última respuesta» (y el motivo
    nombra al router). Tampoco la de una máquina virtual que da la API de su hipervisor: la dice el agente de dentro,
    no ha respondido a nadie (el motivo nombra al host)."""
    from escaner.altas import alta_de_ip
    from red.models import DireccionIP
    quien = FuenteDescubierto(fuente).label
    o, _ = alta_de_ip(direccion, segmento, [mac] if mac else [], ahora)
    if fuente in NO_RESPONDEN:
        o.ultima_respuesta, o.visto_por = None, ''
        if visto_por is not None:
            quien = f'{quien} de «{visto_por}»'
    o.descripcion = f'Detectada por el descubrimiento · {quien}'[:200]
    if o.maquina_id:
        motivo = (f'Alta automática en Asignada: la ha visto el descubrimiento ({quien}) con la MAC {mac.upper()} y no '
                  f'estaba registrada. Enlazada a {o.maquina} por su MAC.')
    else:
        motivo = (f'Alta automática en Revisar: la ha visto el descubrimiento ({quien})'
                  + (f' con la MAC {mac.upper()}' if mac else '') + ' y no estaba registrada.')
    try:
        with transaction.atomic(), con_motivo(motivo):
            o.full_clean()
            o.save()
    except (ValidationError, IntegrityError):
        # la ha dado de alta otro a la vez (el escáner): esa
        otra = DireccionIP.objects.filter(direccion__host_es=str(direccion), vrf=vrf).first()
        if otra is None:
            raise
        return otra
    return o


def _ip(ip, vrf, apunte):
    """(dirección o None, DireccionIP registrada o None) de lo que llega: una DireccionIP o un texto («10.20.0.5» o
    con su máscara), que se busca en la VRF que se diga (vacía: la tabla global)."""
    from red.models import DireccionIP
    if ip is None or ip == '':
        return None, None
    if isinstance(ip, DireccionIP):
        return ip.direccion.ip, ip
    try:
        direccion = ipaddress.ip_interface(str(ip).strip()).ip
    except ValueError:
        apunte.avisos.append(f'«{ip}» no es una dirección IP: no se tiene en cuenta.')
        return None, None
    return direccion, DireccionIP.objects.filter(direccion__host_es=str(direccion), vrf=vrf).first()


def _mac(mac, apunte, fija=False):
    """(la MAC normalizada si cuenta o None, la MAC normalizada tal cual). fija = la MAC sale de la configuración del
    equipo (la de una máquina virtual que da su hipervisor), no de lo que se ve en la red: una administrada localmente
    no es aleatoria y cuenta (las de multidifusión y la de todo ceros, no)."""
    if not mac:
        return None, None
    try:
        normal = normaliza_mac(mac)
    except ValueError:
        apunte.avisos.append(f'«{mac}» no es una MAC: no se tiene en cuenta.')
        return None, None
    if fija and normal != '00:00:00:00:00:00' and not int(normal[:2], 16) & 1:
        return normal, normal
    if not cuenta(normal):
        apunte.avisos.append(f'La MAC {normal.upper()} es aleatoria, de multidifusión o vacía: no identifica al '
                             f'equipo.')
        return None, normal
    return normal, normal


def _busca(mac, registrada):
    """La fila del equipo: por su MAC (o la que se apuntó antes solo por esa IP, que es él con su MAC) o, sin MAC, por
    su IP (la que no tiene MAC; si no, la que se vio por última vez en ella)."""
    filas = EquipoDescubierto.objects.select_related('ip', 'maquina')
    if mac:
        equipo = filas.filter(mac=mac).first()
        if equipo is None and registrada is not None:
            equipo = filas.filter(ip=registrada, mac__isnull=True).first()
        return equipo
    if registrada is None:
        return None
    return filas.filter(ip=registrada).order_by(F('mac').asc(nulls_first=True), '-ultima_vez').first()


@dataclass
class Plan:
    """Lo que hará apunta() con un equipo, sin guardar nada (mira()): lo que la plantilla Resultado de escaneo enseña
    al revisar el fichero, antes de importarlo."""
    avisos: list = field(default_factory=list)      # lo mismo que dirá apunta() (salvo el alta de la IP)
    mac: str = None                 # la MAC, si cuenta (normalizada)
    mac_vista: str = None           # la que trae, aunque no cuente
    direccion: object = None        # la IP (ipaddress), si trae una que vale
    registrada: object = None       # su DireccionIP, si ya está registrada
    segmento: object = None         # si hay que darla de alta: su segmento
    enlace: object = None           # si se da de alta Asignada y enlazada a una máquina: altas.Enlace
    equipo: EquipoDescubierto = None    # su fila en la cola, si ya la tiene
    dueno: object = None            # la máquina de la que es (su MAC o, sin MAC, su IP): ya está en el inventario
    se_apunta: bool = False

    @property
    def nuevo(self):
        """Se crearía una fila en la cola."""
        return self.se_apunta and self.equipo is None

    @property
    def solo_la_ip(self):
        """No entra en la cola (su MAC ya es de una máquina), pero su IP se da de alta (Asignada a esa máquina)."""
        return not self.se_apunta and self.segmento is not None

    @property
    def alta_de_la_ip(self):
        """Cómo se da de alta su IP («en Revisar», o Asignada y enlazada a su máquina), para los avisos."""
        if self.enlace is not None:
            return f'como Asignada, enlazada a «{self.enlace.nombre}» por su MAC'
        return 'en Revisar'


def mira(*, ip=None, mac=None, vrf=None, mac_fija=False):
    """Lo que hará apunta() con ese equipo (los mismos ip, mac, vrf y mac_fija), sin guardar nada: un Plan."""
    from maquinas.models import MAC
    plan = Plan()
    plan.mac, plan.mac_vista = _mac(mac, plan, fija=mac_fija)
    plan.direccion, plan.registrada = _ip(ip, vrf, plan)
    if plan.mac is None and plan.direccion is None:
        plan.avisos.append('Sin una MAC que cuente ni una IP: no se apunta.')
        return plan
    plan.equipo = _busca(plan.mac, plan.registrada)

    # lo que ya está en el inventario no entra en la cola (si ya tenía fila, se pone al día)
    if plan.equipo is None:
        dueno = (MAC.objects.filter(direccion=plan.mac, maquina__isnull=False).select_related('maquina').first()
                 if plan.mac else None)
        if dueno is not None:
            plan.dueno = dueno.maquina
            plan.avisos.append(f'La MAC {plan.mac.upper()} es de «{dueno.maquina}»: ya está en el inventario.')
            # su IP, si no está registrada, sí se da de alta, como lo hace el escáner (escaner/altas.py)
            if plan.direccion is not None and plan.registrada is None:
                motivo, segmento = no_se_registra(plan.direccion, vrf)
                plan.segmento = None if motivo else segmento
                plan.enlace = enlace_por_su_mac(plan.mac_vista) if plan.segmento is not None else None
            return plan
        if plan.mac is None and plan.registrada is not None and plan.registrada.maquina_id:
            plan.dueno = plan.registrada.maquina
            plan.avisos.append(f'La IP {plan.direccion} es de «{plan.registrada.maquina}»: ya está en el inventario.')
            return plan

    # la IP que no está registrada se da de alta en Revisar, si se puede
    if plan.direccion is not None and plan.registrada is None:
        motivo, segmento = no_se_registra(plan.direccion, vrf)
        if motivo and plan.mac is None:
            plan.avisos.append(f'La IP {plan.direccion} {motivo}: no se da de alta en Revisar y, sin una MAC que '
                               f'cuente, el equipo no se apunta.')
            return plan
        if motivo:
            plan.avisos.append(f'La IP {plan.direccion} {motivo}: no se da de alta en Revisar y el equipo se apunta '
                               f'solo por su MAC.')
        else:
            plan.segmento = segmento
            plan.enlace = enlace_por_su_mac(plan.mac_vista)
    plan.se_apunta = True
    return plan


def apunta(*, fuente, ip=None, mac=None, visto_por=None, ahora=None, vrf=None, mac_fija=False, **detectado):
    """
    Apunta en la cola un equipo visto en la red, o pone al día su fila. ip = una DireccionIP o un texto (en la VRF
    vrf; vacía, la tabla global); mac = escrita de cualquier forma; mac_fija = la MAC sale de su configuración (la de
    una máquina virtual que da su hipervisor: una administrada localmente también cuenta); fuente = un
    FuenteDescubierto; visto_por = la máquina de cuya tabla sale (vacío: el propio servidor; de una máquina virtual, su
    host); ahora = cuándo se vio; detectado = lo que se sabe de él (models.DETECTADOS: nombre, sistema_detectado,
    fabricante_detectado, modelo_detectado, num_serie). Devuelve un Apunte. Lo que va a hacer lo dice antes mira(), sin
    guardar nada.
    """
    if fuente not in FuenteDescubierto.values:
        raise ValueError(f'fuente desconocida: {fuente!r}')
    sobran = set(detectado) - set(DETECTADOS)
    if sobran:
        raise TypeError(f'apunta() no sabe qué es {", ".join(sorted(sobran))}')
    ahora = ahora or timezone.now()
    plan = mira(ip=ip, mac=mac, vrf=vrf, mac_fija=mac_fija)
    apunte = Apunte(avisos=plan.avisos)
    if plan.segmento is not None:
        apunte.ip = registrada = da_de_alta_la_ip(plan.direccion, plan.segmento, vrf, plan.mac_vista, fuente, ahora,
                                                    visto_por)
        apunte.avisos.append(f'La IP {plan.direccion} no estaba registrada: se ha dado de alta {plan.alta_de_la_ip}'
                             + (f' (puede ser otra IP de «{plan.dueno}»).' if plan.dueno is not None
                                and plan.enlace is None else '.'))
    if not plan.se_apunta:
        return apunte
    mac, registrada, equipo = plan.mac, apunte.ip or plan.registrada, plan.equipo
    if apunte.ip is not None and mac is None:
        equipo = _busca(None, registrada)
    # se ha visto con una IP que no se registra: se queda sin IP
    sin_ip = plan.direccion is not None and registrada is None

    try:
        with transaction.atomic():
            return _guarda(apunte, equipo, mac, registrada, sin_ip, fuente, visto_por, ahora, detectado)
    except IntegrityError:
        # otro lo apuntó a la vez (el escáner y una importación): se pone al día la suya
        with transaction.atomic():
            return _guarda(apunte, _busca(mac, registrada), mac, registrada, sin_ip, fuente, visto_por, ahora,
                           detectado)


def _guarda(apunte, equipo, mac, registrada, sin_ip, fuente, visto_por, ahora, detectado):
    apunte.nuevo = equipo is None
    if equipo is None:
        equipo = EquipoDescubierto(mac=mac, primera_vez=ahora, ultima_vez=ahora)
    equipo.primera_vez = min(equipo.primera_vez, ahora)
    if apunte.nuevo or ahora >= equipo.ultima_vez:
        # lo más reciente manda (un resultado de escaneo antiguo no pisa lo que se vio después)
        equipo.ultima_vez, equipo.fuente, equipo.visto_por = ahora, fuente, visto_por
        if mac and not equipo.mac:
            equipo.mac = mac                    # se vio antes solo por su IP
        if registrada is not None:
            equipo.ip = registrada
        elif sin_ip and equipo.ip_id is not None:
            apunte.avisos.append(f'Se queda sin IP: la de antes ({equipo.ip.direccion.ip}) ya no es la suya.')
            equipo.ip = None
        for campo in DETECTADOS:
            valor = ' '.join(str(detectado.get(campo) or '').split())
            if valor:
                setattr(equipo, campo, valor[:EquipoDescubierto._meta.get_field(campo).max_length])
    if not apunte.nuevo and equipo.estado in CON_MAQUINA and equipo.ya_no_lo_tiene():
        cual = equipo.revisado_con()
        equipo.estado = EstadoDescubierto.PENDIENTE
        apunte.avisos.append(f'Vuelve a pendiente: {f"«{cual[0]}»" if cual else "su máquina"} ya no lo tiene.')
        with con_motivo(apunte.avisos[-1]):
            equipo.save()
    else:
        equipo.save()
    apunte.equipo = equipo
    return apunte
