"""
Borrar un puerto de red (a mano, por la limpieza o con su máquina) sin perder lo que apunta a él:

- Su enlace no se borra: se queda sin ese puerto. Si así queda igual que otro enlace entre los mismos dos equipos (sin
  mirar el orden A/B), se unen en el más antiguo: se guardan el medio y los comentarios (con una nota que lo dice) y,
  si alguno era a mano o de plantilla, ese origen (así la limpieza de los de LLDP/CDP no se lo lleva).
- Sus MACs vistas se quedan sin puerto (las que el switch da en un puerto interno). Si una ya estaba vista sin puerto
  en ese switch y esa VLAN, es la misma: se queda esa, con la primera y la última vez de las dos.

Si lo que se borra es la máquina, sus enlaces y las MACs vistas en su tabla se van con ella: no hay nada que unir.
"""
from django.db.models import Q, QuerySet
from django.db.models.signals import post_delete, pre_delete
from django.dispatch import receiver

from .models import Enlace, MacVista, OrigenEnlace, PuertoRed

# el origen que se queda al unir dos enlaces: el que no se borra solo a los 30 días
PREFERENCIA = (OrigenEnlace.A_MANO, OrigenEnlace.PLANTILLA, OrigenEnlace.SUGERENCIA, OrigenEnlace.LLDP)


def _de_una_maquina(origen):
    from maquinas.models import Maquina
    modelo = origen.model if isinstance(origen, QuerySet) else type(origen)
    return modelo is Maquina


def _nota(comentarios, nota):
    return f'{comentarios.rstrip()}\n\n{nota}' if comentarios.strip() else nota


def suelta_macs(puerto):
    """Las MACs vistas en el puerto, sin él (antes de borrarlo): las que chocarían con una ya vista sin puerto se
    unen a ella. Unas pocas consultas por puerto, no una por MAC."""
    vistas = list(MacVista.objects.filter(puerto=puerto))
    if not vistas:
        return
    sin_puerto = {(v.switch_id, v.mac, v.vlan): v for v in MacVista.objects.filter(
        switch_id__in={v.switch_id for v in vistas}, puerto=None, mac__in=[v.mac for v in vistas])}
    unidas = []
    for v in vistas:
        ya = sin_puerto.get((v.switch_id, v.mac, v.vlan))
        if ya is None:
            continue
        ya.primera_vez, ya.ultima_vez = min(ya.primera_vez, v.primera_vez), max(ya.ultima_vez, v.ultima_vez)
        ya.save(update_fields=['primera_vez', 'ultima_vez', 'modificado'])
        unidas.append(v.pk)
    MacVista.objects.filter(pk__in=unidas).delete()
    MacVista.objects.filter(puerto=puerto).update(puerto=None)


def une_iguales(enlace, motivo):
    """Si el enlace es igual que otros (los mismos equipos y puertos, sin mirar el orden A/B), los une en el más
    antiguo y borra los demás. Devuelve el que queda."""
    iguales = list(Enlace.objects.iguales(enlace.equipo_a_id, enlace.puerto_a_id, enlace.equipo_b_id,
                                          enlace.puerto_b_id).order_by('pk'))
    if len(iguales) < 2:
        return enlace
    queda, sobran = iguales[0], iguales[1:]
    for otro in sobran:
        partes = [f'Unido con otro enlace igual ({otro}) {motivo}.']
        if otro.medio and queda.medio and otro.medio != queda.medio:
            partes.append(f'El otro decía {otro.get_medio_display().lower()}.')
        if otro.comentarios.strip():
            partes.append(f'Sus comentarios: {otro.comentarios.strip()}')
        queda.medio = queda.medio or otro.medio
        queda.origen = min(queda.origen, otro.origen, key=PREFERENCIA.index)
        if otro.ultima_vez and (not queda.ultima_vez or otro.ultima_vez > queda.ultima_vez):
            queda.ultima_vez = otro.ultima_vez
        queda.campos_extra = {**(otro.campos_extra or {}), **(queda.campos_extra or {})}
        queda.comentarios = _nota(queda.comentarios, ' '.join(partes))
    Enlace.objects.filter(pk__in=[o.pk for o in sobran]).delete()
    queda.save()
    return queda


@receiver(pre_delete, sender=PuertoRed)
def antes_de_borrar_un_puerto(sender, instance, origin=None, **kwargs):
    if origin is not None and _de_una_maquina(origin):
        return              # se van con la máquina
    suelta_macs(instance)
    # los enlaces se quedan sin el puerto (SET_NULL) al borrarlo; al acabar, se unen los que hayan quedado iguales
    instance._enlaces = list(Enlace.objects.filter(Q(puerto_a=instance) | Q(puerto_b=instance))
                             .values_list('pk', flat=True))


@receiver(pre_delete, sender='maquinas.Maquina')
def antes_de_borrar_una_maquina(sender, instance, **kwargs):
    """Las MACs vistas en su tabla se van con ella, y antes que sus puertos: Django deja sin puerto (SET_NULL) lo que
    no puede borrar de golpe antes de borrarlo, y con sus notas (Base.notas_objeto) ya no las borra de golpe, así que
    al quedarse sin puerto chocarían entre ellas (la misma MAC, sin puerto, en el mismo switch y la misma VLAN)."""
    MacVista.objects.filter(switch=instance).delete()


@receiver(post_delete, sender=PuertoRed)
def despues_de_borrar_un_puerto(sender, instance, **kwargs):
    for enlace in Enlace.objects.filter(pk__in=getattr(instance, '_enlaces', ())):
        une_iguales(enlace, f'al borrar el puerto «{instance}»')
