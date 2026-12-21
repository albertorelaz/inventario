"""
Lo que hace el descubrimiento cuando cambia algo de otra tabla (lo conecta apps.py).

- al borrar una dirección IP, los equipos descubiertos que se apuntaron solo por ella (sin MAC) se borran con
  ella: sin MAC ni IP ya no identifican nada. Los que tienen MAC se quedan sin IP (la relación es SET_NULL).
- al borrar una aplicación, las apps encontradas que se dieron de alta como ella vuelven a ser nuevas (a «Por revisar»,
  si nada más del inventario va a ellas): la web sigue ahí. Guardan quién las revisó y cuándo, para que su ficha diga
  que volvieron. El historial apunta el cambio con el motivo del borrado (sin uno propio, que lo taparía).
"""
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils import timezone


@receiver(pre_delete, sender='red.DireccionIP', dispatch_uid='descubrimiento_borra_los_de_la_ip')
def borra_los_que_solo_tenian_esa_ip(sender, instance, **kwargs):
    from .models import EquipoDescubierto
    EquipoDescubierto.objects.filter(ip=instance, mac__isnull=True).delete()


@receiver(pre_delete, sender='aplicaciones.Aplicacion', dispatch_uid='descubrimiento_webs_de_la_aplicacion')
def vuelven_las_webs_de_la_aplicacion(sender, instance, **kwargs):
    from .models import EstadoWeb, WebEncontrada
    WebEncontrada.objects.filter(aplicacion=instance, estado=EstadoWeb.DADA_DE_ALTA).update(
        estado=EstadoWeb.NUEVA, modificado=timezone.now())
