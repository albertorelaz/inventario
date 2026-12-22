"""
Lo leído de un clúster por la API de su hipervisor, al inventario (aplica()), todo o nada, en una transacción. Lo que
cambia en las máquinas va firmado en el historial: «API», con el motivo «Leído por la API de Proxmox VE en «clúster»»
(o de vCenter). Simulando, lo mismo en una transacción que se deshace: dice lo que cambiaría y no guarda nada.

- Los hosts: cada uno, con su máquina física sin retirar, por su IP (la que da la API), por su nombre o por su nombre
  corto (lo de antes del primer punto, en los dos lados), si es una sola. Ni por su IP ni por su nombre, una que es de
  otro clúster que también se lee por su API y cuya última lectura buena la sigue dando como host
  (LecturaCluster.hosts_leidos: por su nombre, su nombre corto o una de sus IPs): dos clústeres con un nodo «pve2», o
  dos sedes que repiten las IPs de sus nodos, se la quitarían en cada ronda. Con esa, un aviso; cuando el otro deja de
  darla (el host ha pasado de verdad a este clúster), sí. Solo se usa la de una categoría de tipo Servidor (como pide
  «Alojada en»); a esa se le pone el clúster, y lo llevan sus virtuales (cada una, en lo que cambia). Los que no casan
  con ninguna, en los avisos: no se da de alta nada.
- Cada virtual, con su máquina virtual: primero por su ID estable (VirtualLeida: el VMID de Proxmox VE en su clúster;
  el UUID de instancia de vCenter, también si viene de otro clúster de vCenter), después por su MAC (la de una sola
  máquina virtual, que no vaya ya con una virtual de otro clúster que su lectura sigue viendo, salvo que esta esté
  encendida y aquella no: la copia de otro CPD con la misma MAC no se la quita en cada ronda) y, si no, por su nombre
  o su nombre corto (de una sola, y que no vaya ya con otra virtual, de este clúster o de otro: una nueva que se llama
  como una borrada no es ella). Una máquina, con una sola virtual por lectura. En Proxmox VE un VMID se vuelve a usar
  al borrar una virtual: si el de antes iba con otro nombre y ninguna de sus MACs es de la máquina ni de las que tenía
  en la lectura anterior (VirtualLeida.macs), es otra virtual y no se usa ese enlace; sin su configuración no se sabe:
  no se casa ni se olvida (esa máquina no cambia en esta lectura, queda reservada, y ninguna otra virtual se la lleva
  por su MAC ni por su nombre).
- Una virtual que no se ha leído entera (Virtual.completa: sin su configuración o su detalle, porque no se ha podido o
  porque se ha acabado el plazo) no tiene sus MACs ni su disco: el disco no cambia y no va a la cola. Una de vCenter
  sin su detalle no tiene su UUID: se busca su enlace en este clúster por su ID de vCenter («vm-101», VirtualLeida.ref:
  no por su nombre), y su enlace no cambia de ID (el de vCenter se repite entre un vCenter y otro). Un enlace de antes
  de guardar ese ID, con su nombre en la API: no se sabe si es ella, no se casa ni se olvida.
- De cada una se pone al día lo que es de la API: el anfitrión y el clúster (si su host está en el inventario; si no,
  no se cambia el anfitrión, y a una sin anfitrión se le pone el clúster), las vCPU, la memoria y el disco (si los
  dice) y, en las de Maquina.LOS_TOCA_EL_ESCANER, Activa o Apagada según esté encendida o apagada (una en pausa o
  suspendida, no). Nada más: el nombre, la categoría, el responsable, los comentarios... son de quien los escribe. Las
  excluidas del descubrimiento no se tocan, ni las retiradas (de una retirada que sigue en el clúster, un aviso).
- Las nuevas (ninguna máquina casa con ellas; las plantillas no son máquinas): a la cola de equipos descubiertos
  (descubrimiento/apuntar.apunta, con la fuente «API de un hipervisor», su MAC, la IP que dé su agente, su nombre, su
  sistema y su host como «visto por»: al darla de alta, el formulario sale como virtual alojada en él). No se da de
  alta ninguna máquina sola.
- Las virtuales del clúster en el inventario (o enlazadas a él) que la API ya no da: un aviso, nunca se borran ni se
  retiran.
"""
import operator
from dataclasses import dataclass, field
from decimal import Decimal
from functools import reduce

import pghistory
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .acceso import NOMBRES, PROXMOX
from .lectura import MAS_NOMBRES
from .lectura import nombres as _nombres

AUTOR = 'API'                   # como la de los cortafuegos (escaner/snmp/aplica.API)
FUENTE = 'api_hipervisor'       # descubrimiento.models.FuenteDescubierto.API_HIPERVISOR
PLATAFORMA_TIPO = {'proxmox': PROXMOX, 'vmware': 'vcenter'}


@dataclass
class Cambio:
    """Lo que cambia (o cambiaría) en una máquina: [«qué: antes → después»]."""
    maquina: object
    textos: list = field(default_factory=list)

    def texto(self):
        return f'«{self.maquina}»: {", ".join(self.textos)}'


@dataclass
class Resultado:
    """Lo que ha hecho aplica() (o, simulando, lo que haría)."""
    hosts: int = 0
    hosts_casados: int = 0
    virtuales: int = 0
    casadas: int = 0
    cambios: list = field(default_factory=list)         # [Cambio], de hosts y de virtuales
    a_la_cola: list = field(default_factory=list)       # los nombres de las nuevas propuestas en la cola
    avisos: list = field(default_factory=list)

    @property
    def cambiadas(self):
        return sum(1 for c in self.cambios if c.maquina.tipo == 'virtual')

    def texto(self, simular=False):
        """Lo hecho, en una frase."""
        n, cola = len(self.cambios), len(self.a_la_cola)
        if simular:
            cambian = f'{_n(n, "máquina cambiaría", "máquinas cambiarían")}'
            nuevas = f'{_n(cola, "nueva se propondría", "nuevas se propondrían")} en la cola'
        else:
            cambian = f'{_n(n, "máquina cambiada", "máquinas cambiadas")}'
            nuevas = f'{_n(cola, "nueva propuesta", "nuevas propuestas")} en la cola'
        return (f'{self.hosts_casados} de {_n(self.hosts, "host", "hosts")} y {self.casadas} de '
                f'{_n(self.virtuales, "virtual", "virtuales")} en el inventario; {cambian}; {nuevas}.')

    def lineas(self):
        """Lo cambiado, una línea por máquina, y los avisos."""
        return [f'  ~ {c.texto()}' for c in self.cambios] + [f'  ! {a}' for a in self.avisos]


def _n(n, uno, varios):
    return f'{n} {uno if n == 1 else varios}'


def _corto(nombre):
    """El nombre corto (lo de antes del primer punto), en minúsculas, salvo si es una IP."""
    nombre = (nombre or '').strip().lower()
    sin_puntos = nombre.replace('.', '')
    return nombre if sin_puntos.isascii() and sin_puntos.isdigit() else nombre.split('.', 1)[0]


def _unica(lista):
    return lista[0] if len(lista) == 1 else None


def _gb(mb):
    from maquinas.recursos import texto_gb
    return texto_gb(mb) if mb is not None else '—'


def _cpu(cpu):
    return '—' if cpu is None else f'{Decimal(cpu).normalize():f}'


class _Aplica:
    def __init__(self, cluster, lectura, ahora):
        self.cluster, self.lectura, self.ahora = cluster, lectura, ahora
        self.api = NOMBRES[PLATAFORMA_TIPO.get(lectura.plataforma, PROXMOX)]
        self.motivo = f'Leído por la API de {self.api} en «{cluster}»'[:500]
        self.r = Resultado(hosts=len(lectura.hosts), virtuales=len(lectura.virtuales))
        self.usadas = set()             # las máquinas ya casadas con una virtual en esta lectura (o reservadas: _duda)
        self.dudosas = set()            # las que siguen con su enlace sin saber si es su virtual (no cambian)
        self.contadas = set()           # las virtuales de la API que no van a la cola (casadas o con aviso)
        self._cambio = {}               # el Cambio de cada máquina (pk): una línea por máquina

    def hace(self):
        with pghistory.context(usuario=AUTOR, motivo=self.motivo):
            hosts = self._hosts()
            casadas = self._casa()
            for virtual, maquina in casadas:
                self._pon(virtual, maquina, hosts)
        # la cola, con el motivo de cada cosa (apunta: el alta de una IP lleva el suyo)
        with pghistory.context(usuario=AUTOR):
            self._a_la_cola(hosts)
        self._desaparecidas()
        return self.r

    def _anota(self, maquina, textos):
        """Lo que cambia en una máquina, junto a lo que ya cambiaba en ella."""
        cambio = self._cambio.get(maquina.pk)
        if cambio is None:
            cambio = self._cambio[maquina.pk] = Cambio(maquina)
            self.r.cambios.append(cambio)
        cambio.textos.extend(textos)

    # ------------------------------------------------------------------ los hosts
    def _ajenos(self):
        """{pk: nombre} de los demás clústeres sin retirar que se leen por la API de su hipervisor."""
        from descubrimiento.models import DE_HIPERVISOR
        from maquinas.models import Cluster, EstadoCluster
        return dict(Cluster.objects.filter(perfil_de_acceso__tipo__in=list(DE_HIPERVISOR))
                    .exclude(estado=EstadoCluster.RETIRADO).exclude(pk=self.cluster.pk).values_list('pk', 'nombre'))

    def _de_otro_que_las_ve(self, fisicas):
        """{pk: nombre del clúster} de las máquinas físicas de otro clúster sin retirar que también se lee por su API y
        cuya última lectura buena las sigue dando como host (por su nombre, su nombre corto o una de sus IPs): esas no
        se las lleva este. Si ese clúster tuvo una lectura buena sin guardar sus hosts (de antes de guardarlos), no se
        sabe: tampoco."""
        from red.models import DireccionIP

        from ..models import LecturaCluster
        ajenos = self._ajenos()
        suyas = [m for m in fisicas if m.cluster_id in ajenos]
        if not suyas:
            return {}
        lecturas = {x.cluster_id: x for x in LecturaCluster.objects.filter(cluster__in={m.cluster_id for m in suyas})
                    .only('cluster_id', 'ultima_buena', 'hosts', 'hosts_leidos')}
        ips = {}
        for ip in DireccionIP.objects.filter(maquina__in=[m.pk for m in suyas]).only('direccion', 'maquina_id'):
            ips.setdefault(ip.maquina_id, set()).add(str(ip.direccion.ip))
        salida = {}
        for m in suyas:
            lectura = lecturas.get(m.cluster_id)
            if lectura is None or lectura.ultima_buena is None:
                continue                # nunca se ha leído bien: no la está dando
            leidos = [h for h in lectura.hosts_leidos if isinstance(h, dict)] if isinstance(
                lectura.hosts_leidos, list) else []
            if not leidos and lectura.hosts:
                salida[m.pk] = ajenos[m.cluster_id]         # leída antes de guardar sus hosts: no se sabe
                continue
            nombre, corto, suyas_ips = m.nombre.strip().lower(), _corto(m.nombre), ips.get(m.pk, set())
            if any(str(h.get('ip') or '') in suyas_ips or str(h.get('nombre') or '').strip().lower() == nombre
                   or _corto(str(h.get('nombre') or '')) == corto for h in leidos):
                salida[m.pk] = ajenos[m.cluster_id]
        return salida

    def _hosts(self):
        """{Host.id: su máquina física} de los hosts que casan con una que puede alojar virtuales, con el clúster
        puesto."""
        from maquinas.models import Maquina, TipoCategoria
        from red.models import DireccionIP
        fisicas = list(Maquina.objects.filter(tipo='fisica').exclude(Maquina.RETIRADOS).select_related('categoria')
                       .only('pk', 'nombre', 'tipo', 'estado', 'cluster_id', 'excluir_descubrimiento',
                             'categoria__tipo'))
        # ni por su IP ni por su nombre, la de otro clúster que la sigue dando como host
        vistas = self._de_otro_que_las_ve(fisicas)
        por_nombre, por_corto = {}, {}
        for m in fisicas:
            if m.pk not in vistas:
                por_nombre.setdefault(m.nombre.strip().lower(), []).append(m)
                por_corto.setdefault(_corto(m.nombre), []).append(m)
        por_pk = {m.pk: m for m in fisicas}
        de_ip = {}
        ips = [h.ip for h in self.lectura.hosts if h.ip]
        if ips:
            filtro = reduce(operator.or_, (Q(direccion__host_es=i) for i in ips))
            for ip in DireccionIP.objects.filter(filtro, maquina__isnull=False).only('direccion', 'maquina_id'):
                if ip.maquina_id in por_pk:
                    de_ip.setdefault(str(ip.direccion.ip), set()).add(ip.maquina_id)
        salida, sin_casar, no_sirven, de_otro = {}, [], [], []
        for host in self.lectura.hosts:
            maquina = otra = None
            de_su_ip = de_ip.get(host.ip, ()) if host.ip else ()
            if len(de_su_ip) == 1:
                pk = next(iter(de_su_ip))
                if pk in vistas:
                    otra = (por_pk[pk], f'tiene la IP de «{por_pk[pk]}» ({host.ip})')
                else:
                    maquina = por_pk[pk]
            # por su nombre (si su IP es la de una de otro clúster, puede ser otra máquina: dos sedes que repiten las
            # IPs de sus nodos)
            maquina = (maquina or _unica(por_nombre.get(host.nombre.lower(), []))
                       or _unica(por_corto.get(_corto(host.nombre), [])))
            if maquina is None:
                otra = otra or next(((m, f'se llama como «{m}»') for m in fisicas if m.pk in vistas and (
                    m.nombre.strip().lower() == host.nombre.lower() or _corto(m.nombre) == _corto(host.nombre))),
                    None)
                if otra is not None:
                    de_otro.append((host.nombre, *otra, vistas[otra[0].pk]))
                else:
                    sin_casar.append(host.nombre)
                continue
            if maquina.tipo_categoria != TipoCategoria.SERVIDOR:
                no_sirven.append((host.nombre, maquina))
                continue
            self.r.hosts_casados += 1
            salida[host.id] = maquina
            if maquina.cluster_id != self.cluster.pk and not maquina.excluir_descubrimiento:
                self._cluster_del_host(maquina)
        if sin_casar:
            self.r.avisos.append(f'{len(sin_casar)} host{"s" if len(sin_casar) != 1 else ""} no '
                                 f'{"están" if len(sin_casar) != 1 else "está"} en el inventario (ninguna máquina '
                                 f'física casa por su nombre o su IP): {_nombres(sin_casar)}. Sus virtuales no '
                                 'cambian de anfitrión.')
        for nombre, maquina in no_sirven:
            self.r.avisos.append(f'El host «{nombre}» casa con «{maquina}», que no es de una categoría de tipo '
                                 'Servidor: no se le ponen virtuales.')
        for nombre, _maquina, como, cluster in de_otro:
            self.r.avisos.append(f'El host «{nombre}» {como}, que es del clúster «{cluster}» (que también se lee por '
                                 'su API y en su última lectura buena la sigue dando como host): no se cambia de '
                                 'clúster, y sus virtuales no cambian de anfitrión. Si ha pasado de verdad a este '
                                 f'clúster, cambiará en cuanto «{cluster}» deje de darla; si no es esa máquina (dos '
                                 'clústeres con un nodo que se llama igual o con la misma IP), da de alta la suya con '
                                 'el nombre que le da la API.')
        return salida

    def _cluster_del_host(self, maquina):
        """El clúster al host, y a sus virtuales alojadas (como Maquina.lleva_su_cluster_a_sus_virtuales), cada una en
        lo que cambia (también simulando)."""
        from maquinas.models import Cluster, Maquina
        antes = Cluster.objects.filter(pk=maquina.cluster_id).first() if maquina.cluster_id else None
        Maquina.objects.filter(pk=maquina.pk).update(cluster=self.cluster, modificado=self.ahora)
        maquina.cluster_id = self.cluster.pk
        self._anota(maquina, [f'clúster: {antes or "—"} → {self.cluster}'])
        alojadas = list(Maquina.objects.filter(host=maquina, tipo='virtual').exclude(cluster=self.cluster)
                        .select_related('cluster').only('pk', 'nombre', 'tipo', 'cluster__nombre').order_by('nombre'))
        for virtual in alojadas:
            self._anota(virtual, [f'clúster: {virtual.cluster or "—"} → {self.cluster} (el de su host)'])
        Maquina.objects.filter(pk__in=[v.pk for v in alojadas]).update(cluster=self.cluster, modificado=self.ahora)

    # ------------------------------------------------------------------ las virtuales
    def _casa(self):
        """[(Virtual, Maquina)]: cada virtual con su máquina, por su ID, su MAC y su nombre (en ese orden)."""
        from maquinas.models import MAC, Maquina

        from ..models import VirtualLeida
        virtuales = self.lectura.virtuales
        ids = [v.id for v in virtuales if v.id]
        enlaces = {e.id_externo: e for e in VirtualLeida.objects.filter(cluster=self.cluster, id_externo__in=ids)
                   .select_related('maquina')}
        if self.lectura.plataforma == 'vmware':
            # el UUID de instancia es único en vCenter: una que viene de otro clúster sigue siendo la misma
            for e in (VirtualLeida.objects.filter(cluster__plataforma='vmware', id_externo__in=ids)
                      .exclude(cluster=self.cluster).select_related('maquina')):
                enlaces.setdefault(e.id_externo, e)
        # sin su ID estable (vCenter sin su detalle): su enlace de este clúster, por su ID de vCenter (el moref). Los
        # enlaces de antes de guardarlo (sin él), por el nombre que tenía en la API, solo para no tocarla: no se sabe
        # si es ella (una nueva que se llama como una borrada no lo es)
        por_ref, sin_ref = {}, {}
        if any(not v.id for v in virtuales):
            for e in VirtualLeida.objects.filter(cluster=self.cluster).select_related('maquina'):
                if e.ref:
                    por_ref.setdefault(e.ref, []).append(e)
                else:
                    sin_ref.setdefault(e.nombre.strip().lower(), []).append(e)
        todas = [m for v in virtuales for m in v.macs]
        de_mac = {m.direccion: m.maquina for m in MAC.objects.filter(direccion__in=todas, maquina__isnull=False)
                  .select_related('maquina')}
        # los enlaces con otro clúster de las máquinas de esas MACs (el paso 2 no se las quita si aún las ve)
        self._de_otro = {e.maquina_id: e for e in VirtualLeida.objects
                         .filter(maquina__in={m.pk for m in de_mac.values()}).exclude(cluster=self.cluster)
                         .select_related('cluster', 'cluster__lectura_api')}
        casadas = []

        def casa(virtual, maquina):
            casadas.append((virtual, maquina))
            self.usadas.add(maquina.pk)
            self.contadas.add(id(virtual))

        # 1. por su ID (y, las que no lo traen, por su ID de vCenter)
        for v in sorted(virtuales, key=lambda v: not v.id):
            if v.id:
                e = enlaces.get(v.id)
            elif (e := _unica(por_ref.get(v.ref, []) if v.ref else [])) is None:
                antiguo = _unica(sin_ref.get(v.nombre.strip().lower(), []))
                if antiguo is not None and antiguo.maquina_id not in self.usadas:
                    self._duda(v, antiguo)
                continue
            if e is None or e.maquina_id in self.usadas:
                continue
            if self.lectura.plataforma == 'proxmox':
                mismo = self._mismo_vmid(v, e, de_mac)
                if mismo is None:           # sin su configuración no se sabe: ni se usa ni se borra
                    self._duda(v, e)
                    continue
                if not mismo:
                    continue
            casa(v, e.maquina)
        # 2. por su MAC
        for v in virtuales:
            if id(v) in self.contadas:
                continue
            duenas = {de_mac[m].pk: de_mac[m] for m in v.macs if m in de_mac}
            if len(duenas) > 1:
                self.r.avisos.append(f'Las MACs de la virtual «{v.nombre}» son de varias máquinas '
                                     f'({_nombres(duenas.values())}): no se cambia ninguna ni se propone.')
                self.contadas.add(id(v))
                continue
            if not duenas:
                continue
            maquina = next(iter(duenas.values()))
            if maquina.tipo != 'virtual':
                self.r.avisos.append(f'La MAC de la virtual «{v.nombre}» es de «{maquina}», que es un equipo físico: '
                                     'no se cambia ni se propone (¿está mal apuntada la MAC?).')
                self.contadas.add(id(v))
            elif maquina.estado == 'retirada':
                self.r.avisos.append(f'«{maquina}» está retirada y sigue en el clúster (la virtual «{v.nombre}»): no '
                                     'se cambia.')
                self.contadas.add(id(v))
            elif maquina.pk in self.usadas:
                continue
            elif (otra := self._de_otro_cluster(maquina, v)) is not None:
                self.r.avisos.append(f'La MAC de la virtual «{v.nombre}» es de «{maquina}», que va con la virtual '
                                     f'«{otra.nombre}» del clúster «{otra.cluster}» (que la sigue viendo): no se '
                                     'cambia ni se propone. ¿Es una copia con la misma MAC?')
                self.contadas.add(id(v))
            else:
                casa(v, maquina)
        # 3. por su nombre (o su nombre corto), entre las virtuales sin retirar que no van con otra virtual (de este
        #    clúster o de otro): una nueva que se llama como una borrada no se lleva la máquina de aquella, y dos
        #    clústeres con una virtual que se llama igual no se la quitan el uno al otro en cada ronda
        libres = [v for v in virtuales if id(v) not in self.contadas]
        if libres:
            candidatas = [m for m in Maquina.objects.filter(tipo='virtual', virtual_leida__isnull=True)
                          .exclude(Maquina.RETIRADOS).exclude(pk__in=self.usadas)]
            por_nombre, por_corto = {}, {}
            for m in candidatas:
                por_nombre.setdefault(m.nombre.strip().lower(), []).append(m)
                por_corto.setdefault(_corto(m.nombre), []).append(m)
            for v in libres:
                maquina = (_unica(por_nombre.get(v.nombre.lower(), []))
                           or _unica(por_corto.get(_corto(v.nombre), [])))
                if maquina is not None and maquina.pk not in self.usadas:
                    casa(v, maquina)
        self.r.casadas = len(casadas)
        return casadas

    def _duda(self, virtual, enlace):
        """No se sabe si la virtual es la del enlace (sin su configuración o su detalle): no se casa ni se olvida. Su
        máquina queda reservada en esta lectura (ninguna otra virtual se la lleva por su MAC ni por su nombre), no
        cambia y no se dice que ya no está; la virtual no va a la cola."""
        self.contadas.add(id(virtual))
        self.dudosas.add(enlace.maquina_id)
        self.usadas.add(enlace.maquina_id)

    def _de_otro_cluster(self, maquina, virtual):
        """El enlace de la máquina con una virtual de otro clúster sin retirar cuya lectura la sigue viendo (estaba en
        su última lectura buena), salvo que esta virtual esté encendida y aquella no (la que funciona es la de verdad):
        con él, la MAC no le quita la máquina. None si no lo hay."""
        from maquinas.models import EstadoCluster
        e = self._de_otro.get(maquina.pk)
        if e is None or e.cluster.estado == EstadoCluster.RETIRADO:
            return None
        try:
            ultima_buena = e.cluster.lectura_api.ultima_buena
        except ObjectDoesNotExist:
            return None
        if ultima_buena is None or e.vista < ultima_buena:
            return None                 # su clúster ya no la ve: se ha movido (o es la copia que queda)
        if virtual.encendida and e.encendida_vista != e.vista:
            return None
        return e

    def _mismo_vmid(self, virtual, enlace, de_mac):
        """¿Es la misma virtual de Proxmox VE que la del enlace? Su VMID se vuelve a usar al borrarla: si ahora se
        llama de otra forma y ninguna de sus MACs es de la máquina del enlace ni de las que tenía en la lectura
        anterior, es otra (y el enlace ya no vale: False). None si no se sabe (sin su configuración, no se tienen sus
        MACs)."""
        if enlace.nombre.strip().lower() == virtual.nombre.strip().lower():
            return True
        if not virtual.completa:
            return None
        if set(virtual.macs) & set(enlace.macs or ()):
            return True
        if any(de_mac.get(m) is not None and de_mac[m].pk == enlace.maquina_id for m in virtual.macs):
            return True
        enlace.delete()
        return False

    def _pon(self, virtual, maquina, hosts):
        """Lo de la API, en la máquina (con su historial, solo si cambia algo), y su enlace."""
        from maquinas.models import Maquina

        from ..models import VirtualLeida
        if maquina.estado == 'retirada':
            self.r.avisos.append(f'«{maquina}» está retirada y sigue en el clúster: no se cambia.')
            return
        if maquina.tipo != 'virtual':
            self.r.avisos.append(f'«{maquina}» iba con la virtual «{virtual.nombre}», pero es un equipo físico: no se '
                                 'cambia.')
            return
        if maquina.excluir_descubrimiento:
            return                      # el descubrimiento no la lee ni la cambia
        cambios, textos = {}, []
        host = hosts.get(virtual.host)
        if host is not None:
            if maquina.host_id != host.pk:
                antes = Maquina.objects.filter(pk=maquina.host_id).first() if maquina.host_id else None
                cambios['host'] = host
                textos.append(f'host: {antes or "—"} → {host}')
            if maquina.cluster_id != host.cluster_id:
                cambios['cluster_id'] = host.cluster_id
        elif not maquina.host_id and maquina.cluster_id != self.cluster.pk:
            cambios['cluster_id'] = self.cluster.pk
        if 'cluster_id' in cambios:
            from maquinas.models import Cluster
            antes = Cluster.objects.filter(pk=maquina.cluster_id).first() if maquina.cluster_id else None
            despues = Cluster.objects.filter(pk=cambios['cluster_id']).first() if cambios['cluster_id'] else None
            textos.append(f'clúster: {antes or "—"} → {despues or "—"}')
        if virtual.cpu is not None and maquina.cpu != virtual.cpu:
            cambios['cpu'] = virtual.cpu
            textos.append(f'CPU: {_cpu(maquina.cpu)} → {_cpu(virtual.cpu)}')
        for campo, nombre in (('memoria_mb', 'memoria'), ('disco_mb', 'disco')):
            nuevo = getattr(virtual, campo)
            if nuevo is not None and getattr(maquina, campo) != nuevo:
                cambios[campo] = nuevo
                textos.append(f'{nombre}: {_gb(getattr(maquina, campo))} → {_gb(nuevo)}')
        if cambios:
            Maquina.objects.filter(pk=maquina.pk).update(**cambios, modificado=self.ahora)
        estado = {True: 'activa', False: 'apagada'}.get(virtual.encendida)
        if estado and maquina.estado in ('activa', 'apagada') and maquina.estado != estado:
            # solo si sigue como estaba: el escáner puede cambiarla a la vez (escaner/vivas.py)
            sigue = Maquina.objects.filter(pk=maquina.pk, estado=maquina.estado)
            if sigue.update(estado=estado, modificado=self.ahora):
                textos.append(f'estado: {maquina.get_estado_display()} → {estado.capitalize()} ({virtual.estado} en '
                              f'{self.api})')
        if textos:
            self._anota(maquina, textos)
        visto = {'host': (host.nombre if host is not None else self._nombre_host(virtual.host))[:253],
                 'estado_api': virtual.estado[:30], 'vista': self.ahora}
        if virtual.encendida:
            visto['encendida_vista'] = self.ahora
        if not virtual.id:
            # sin su ID estable (vCenter sin su detalle, encontrada por su ID de vCenter): su enlace no cambia de ID
            # ni de clúster, solo lo visto
            VirtualLeida.objects.filter(maquina=maquina, cluster=self.cluster).update(
                nombre=virtual.nombre[:200], **visto)
            return
        # el enlace: ni el ID de la API ni el de vCenter los puede tener otra (la de antes con ellos ya no es esta)
        VirtualLeida.objects.filter(cluster=self.cluster, id_externo=virtual.id).exclude(maquina=maquina).delete()
        if virtual.ref:
            VirtualLeida.objects.filter(cluster=self.cluster, ref=virtual.ref).exclude(maquina=maquina).update(ref='')
        datos = {'cluster': self.cluster, 'id_externo': virtual.id, 'nombre': virtual.nombre[:200],
                 'ref': virtual.ref[:80], **visto}
        if virtual.completa:
            datos['macs'] = virtual.macs
        VirtualLeida.objects.update_or_create(maquina=maquina, defaults=datos)

    def _nombre_host(self, id_):
        return next((h.nombre for h in self.lectura.hosts if h.id == id_), id_ or '')

    # ------------------------------------------------------------------ las nuevas y las que ya no están
    def _a_la_cola(self, hosts):
        """Las virtuales con las que no casa ninguna máquina, a la cola de equipos descubiertos (por su primera MAC y,
        si la da su agente, la IP de esa tarjeta)."""
        from descubrimiento.apuntar import apunta
        sin_proponer = []
        for v in self.lectura.virtuales:
            if id(v) in self.contadas or not v.completa:
                continue                # sin leerla entera no se sabe su MAC: ya lo dicen los avisos de la lectura
            mac = next(iter(v.macs), '')
            ip = v.ip_de(mac) if mac else ''
            if not mac and not ip:
                sin_proponer.append(v.nombre)
                continue
            apunte = apunta(fuente=FUENTE, mac=mac or None, mac_fija=True, ip=ip or None,
                            visto_por=hosts.get(v.host), ahora=self.ahora, nombre=v.nombre,
                            sistema_detectado=v.sistema)
            if apunte.equipo is not None:
                self.r.a_la_cola.append(v.nombre)
            else:
                sin_proponer.append(f'{v.nombre} ({apunte.texto.rstrip(".")})' if apunte.texto else v.nombre)
        if sin_proponer:
            n = len(sin_proponer)
            self.r.avisos.append(f'{_n(n, "virtual nueva", "virtuales nuevas")} sin proponer en la cola (sin una MAC '
                                 f'ni una IP que valgan, o ya son de otra cosa): {_nombres(sin_proponer)}. Dala'
                                 f'{"s" if n != 1 else ""} de alta a mano si hace falta.')

    def _desaparecidas(self):
        """Las virtuales sin retirar del clúster en el inventario (o enlazadas a él) que la API ya no da: un aviso."""
        from maquinas.models import Maquina
        ya_no = (Maquina.objects.filter(Q(cluster=self.cluster) | Q(virtual_leida__cluster=self.cluster),
                                        tipo='virtual').exclude(Maquina.RETIRADOS)
                 .exclude(pk__in=self.usadas | self.dudosas)
                 .order_by('nombre').distinct())
        nombres = list(ya_no.values_list('nombre', flat=True)[:MAS_NOMBRES])
        if nombres:
            n = ya_no.count()
            self.r.avisos.append(f'{_n(n, "virtual", "virtuales")} del clúster en el inventario no '
                                 f'{"están" if n != 1 else "está"} en la API: {_nombres(nombres, n)}. No se borra ni '
                                 'se retira nada: si ya no existe, retírala a mano.')


def aplica(cluster, lectura, ahora=None, simular=False):
    """Pone en el inventario lo leído de un clúster (lectura.Lectura), todo o nada. Simulando, lo mismo en una
    transacción que se deshace (no se guarda nada). Devuelve un Resultado."""
    ahora = ahora or timezone.now()
    with transaction.atomic():
        resultado = _Aplica(cluster, lectura, ahora).hace()
        if simular:
            transaction.set_rollback(True)
    return resultado
