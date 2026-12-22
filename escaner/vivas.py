"""
Visto por última vez y Apagada automática de las máquinas (al_dia, al final de cada pasada del escáner y de cada ronda
SNMP).

- «Visto» (expresion_visto(), la única definición): lo último que se sabe de la máquina encendida. El máximo de la
  última respuesta de sus IPs, la última vez que un switch ha visto una de sus MACs en su tabla de MACs, su última
  lectura SNMP buena y, de una máquina virtual, la última vez que la API de su hipervisor la ha visto encendida
  (VirtualLeida.encendida_vista: la que el hipervisor dice encendida no pasa a Apagada por no responder a la red). Una
  entrada de la tabla ARP de un router no cuenta: el router la guarda horas y daría por viva una máquina apagada.
- La API del hipervisor, además, pasa ella misma entre Activa y Apagada las virtuales que dice encendidas o apagadas
  (escaner/hipervisores/aplica.py, con las mismas condiciones); una apagada por ella no vuelve a Activa aquí por lo que
  respondió antes de apagarse.
- Maquina.visto_por_ultima_vez: se escribe aquí y en ningún otro sitio, solo hacia delante y fuera del historial (la
  máquina lo deja fuera con @seguir).
- Qué máquinas pasan solas entre Activa y Apagada: solo las de Maquina.LOS_TOCA_EL_ESCANER (Activas y Apagadas sin
  «Excluir del descubrimiento»). Nunca las Averiadas, las Retiradas ni las excluidas.
- Activa → Apagada: la que se ha visto alguna vez, lleva «Horas sin responder para Apagada» de Ajustes o más sin
  verse y está donde el descubrimiento sigue mirando: una IP suya en un segmento con una pasada buena del escáner hace
  poco (Plazos.parado) y que lo ve sin cortes desde antes del plazo, o el switch donde se vio su MAC por última vez
  leído bien por SNMP después del plazo. Si no se cumple ninguna de las dos (el escáner no mira su segmento y ese
  switch no se lee), no se apaga.
- Apagada → Activa: la que se ha visto en esas horas y después de pasar a Apagada (_apagada_desde: el primer cambio a
  Apagada de su historial desde la última vez que tuvo otro estado; sin historial, su última modificación). No hay
  marca de «apagada por el escáner»: una que se apagó a mano y vuelve a responder también pasa a Activa (si responde,
  está encendida); la que respondió antes de apagarla a mano, no.
- La que no se ha visto nunca no se toca.
- Cada cambio va con su historial, firmado «Escáner» y con su motivo. El cambio se hace solo si la máquina sigue en el
  estado de antes: la pasada y la ronda pueden coincidir.
"""
from dataclasses import dataclass, field
from datetime import timedelta

import pghistory
from django.db.models import Exists, F, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone

from . import parametros

AUTOR = 'Escáner'                           # así firma los cambios de estado en el historial
NOMBRES = {'activa': 'Activa', 'apagada': 'Apagada'}


def _maquina():
    from maquinas.models import Maquina
    return Maquina


def _macs_vistas(**filtro):
    """Las MACs vistas de las MACs de la máquina de fuera (la de la consulta en la que va), de la última a la primera.
    Sin las de la tabla ARP de un router: la guarda horas después de que el equipo se apague (no dice que responda)."""
    from conexiones.models import MacVista
    from maquinas.models import MAC
    return (MacVista.objects.de_tabla_de_macs()
            .filter(mac__in=MAC.objects.filter(maquina_id=OuterRef(OuterRef('pk'))).values('direccion'), **filtro)
            .order_by('-ultima_vez'))


def expresion_visto():
    """Para annotate de Maquina: la última vez que se ha visto (None si nunca). El máximo de la última respuesta de sus
    IPs, la última vez vista de sus MACs en las tablas de MACs, su última lectura SNMP buena y la última vez que la API
    de su hipervisor la ha visto encendida."""
    from red.models import DireccionIP

    from .models import LecturaSNMP, VirtualLeida
    ips = (DireccionIP.objects.filter(maquina_id=OuterRef('pk'), ultima_respuesta__isnull=False)
           .order_by('-ultima_respuesta').values('ultima_respuesta')[:1])
    snmp = LecturaSNMP.objects.filter(maquina_id=OuterRef('pk')).values('ultima_buena')[:1]
    encendida = VirtualLeida.objects.filter(maquina_id=OuterRef('pk')).values('encendida_vista')[:1]
    # GREATEST de PostgreSQL no mira los vacíos: vacío solo si todos lo están
    return Greatest(Subquery(ips), Subquery(_macs_vistas().values('ultima_vez')[:1]), Subquery(snmp),
                    Subquery(encendida))


def vistos(maquinas):
    """{id: la última vez vista} de esas máquinas (un queryset); las que no se han visto nunca no salen."""
    return dict(maquinas.order_by().annotate(_visto=expresion_visto()).filter(_visto__isnull=False)
                .values_list('pk', '_visto'))


def _cubiertas(ahora, limite, plazos):
    """Para annotate: ¿una IP suya está en un segmento que el escáner ha visto bien hace poco y sin cortes desde antes
    del límite?"""
    from red.models import DireccionIP

    from .models import EstadoSegmento
    suyas = DireccionIP.objects.filter(maquina_id=OuterRef(OuterRef('pk')), vrf__isnull=True,
                                       direccion__en_red=OuterRef('segmento__red'))
    return Exists(EstadoSegmento.objects.filter(segmento__vrf__isnull=True, ultimo_ok__gte=ahora - plazos.parado,
                                                cobertura_desde__lte=limite).filter(Exists(suyas)))


def _apagada_desde(Maquina):
    """Para annotate: desde cuándo está Apagada. El primer cambio a Apagada de su historial después del último en el
    que tenía otro estado; sin historial, su última modificación."""
    from nucleo.historial import modelo_eventos
    Evento = modelo_eventos(Maquina)
    otro_despues = Evento.objects.filter(pgh_obj_id=OuterRef(OuterRef('pk')), pgh_id__gt=OuterRef('pgh_id')).exclude(
        estado='apagada')
    desde = (Evento.objects.filter(pgh_obj_id=OuterRef('pk'), estado='apagada').exclude(Exists(otro_despues))
             .order_by('pgh_id').values('pgh_created_at')[:1])
    return Coalesce(Subquery(desde), F('modificado'))


@dataclass
class Resultado:
    apagadas: list = field(default_factory=list)    # (máquina, motivo)
    activas: list = field(default_factory=list)
    vistos: int = 0                                 # máquinas con el Visto por última vez puesto al día

    def texto(self):
        """La línea del informe ('' si no ha cambiado de estado ninguna)."""
        partes = []
        if self.apagadas:
            partes.append(f'{len(self.apagadas)} a Apagada')
        if self.activas:
            partes.append(f'{len(self.activas)} a Activa')
        return f'Máquinas: {" y ".join(partes)}.' if partes else ''

    def lineas(self):
        return [f'  ~ {m}: {motivo}' for m, motivo in self.apagadas + self.activas]


def _pon_visto(Maquina):
    """El Visto por última vez de todas las máquinas, en una consulta y solo hacia delante."""
    visto = expresion_visto()
    return (Maquina.objects.annotate(_visto=visto)
            .filter(Q(visto_por_ultima_vez__isnull=True) | Q(visto_por_ultima_vez__lt=F('_visto')),
                    _visto__isnull=False)
            .update(visto_por_ultima_vez=visto))


def _cambia(Maquina, m, antes, despues, motivo, ahora):
    """El cambio de estado, con su historial, si sigue en el de antes. ¿Se ha hecho?"""
    with pghistory.context(usuario=AUTOR, motivo=motivo[:500]):
        return Maquina.objects.filter(pk=m.pk, estado=antes).update(estado=despues, modificado=ahora) == 1


def al_dia(ahora=None, plazos=None):
    """Pone al día el Visto por última vez de las máquinas y pasa entre Activa y Apagada las que toca. plazos = los de
    la pasada (parametros.Plazos, con las «Horas sin responder para Apagada»); si no, los de Ajustes de ahora.
    Devuelve un Resultado."""
    Maquina = _maquina()
    ahora = ahora or timezone.now()
    plazos = plazos or parametros.Plazos()
    limite = ahora - plazos.apagada
    resultado = Resultado(vistos=_pon_visto(Maquina))

    from .models import LecturaSNMP
    switch_leido = LecturaSNMP.objects.filter(maquina_id=OuterRef('switch_id')).values('ultima_buena')[:1]
    maquinas = (Maquina.objects.filter(Maquina.LOS_TOCA_EL_ESCANER).order_by('nombre', 'pk')
                .annotate(_visto=expresion_visto())
                .filter(_visto__isnull=False)                   # las que no se han visto nunca no se tocan
                .annotate(_desde=_apagada_desde(Maquina))
                # la Apagada vuelve si se ha visto en el plazo y después de apagarla (no lo de antes de apagarla)
                .filter(Q(estado='activa', _visto__lte=limite)
                        | (Q(estado='apagada', _visto__gt=limite) & Q(_visto__gt=F('_desde'))))
                .annotate(_cubierta=_cubiertas(ahora, limite, plazos),
                          _switch=Subquery(_macs_vistas().annotate(_leido=Subquery(switch_leido))
                                           .values('_leido')[:1]))
                .only('pk', 'nombre', 'estado'))
    for m in maquinas:
        visto = timezone.localtime(m._visto)
        if m.estado == 'activa':
            # solo si el descubrimiento sigue mirando donde se la veía
            if not (m._cubierta or (m._switch is not None and m._switch > limite)):
                continue
            n = int((ahora - m._visto) / timedelta(hours=1))
            motivo = (f'Activa → Apagada: lleva {n} hora{"" if n == 1 else "s"} sin responder (visto por última '
                      f'vez: {visto:%d/%m/%Y %H:%M}).')
            if _cambia(Maquina, m, 'activa', 'apagada', motivo, ahora):
                resultado.apagadas.append((m, motivo))
        else:
            motivo = 'Apagada → Activa: vuelve a responder.'
            if _cambia(Maquina, m, 'apagada', 'activa', motivo, ahora):
                resultado.activas.append((m, motivo))
    return resultado
