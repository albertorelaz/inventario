"""
Lo que hace el descubrimiento cuando cambia algo de otra tabla (lo conecta apps.py).

- al borrar una dirección IP, los equipos descubiertos que se apuntaron solo por ella (sin MAC) se borran con
  ella: sin MAC ni IP ya no identifican nada. Los que tienen MAC se quedan sin IP (la relación es SET_NULL).
"""
from django.db.models.signals import pre_delete
from django.dispatch import receiver


@receiver(pre_delete, sender='red.DireccionIP', dispatch_uid='descubrimiento_borra_los_de_la_ip')
def borra_los_que_solo_tenian_esa_ip(sender, instance, **kwargs):
    from .models import EquipoDescubierto
    EquipoDescubierto.objects.filter(ip=instance, mac__isnull=True).delete()
