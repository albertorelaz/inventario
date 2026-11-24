"""
Lo que la limpieza diaria borra de las conexiones (nucleo las encuentra en LIMPIEZAS: cada una, f(ahora), devuelve
cuántas filas ha borrado):

- los enlaces de LLDP/CDP que no se ven desde hace más de 30 días (los apuntados a mano o por plantilla, nunca);
- los puertos de red que el SNMP no ve desde hace más de 30 días. Los apuntados a mano o por plantilla no tienen «visto
  por última vez» y no se borran mientras el SNMP no los vea; en cuanto ve MACs en uno (snmp.aplica_tabla_macs), se
  borra como los demás. Se borran como a mano (conexiones/borrar.py): su enlace se queda sin ellos (y se une con
  otro igual) y sus MACs vistas, sin puerto.

Primero los enlaces: uno de LLDP/CDP que ya no se ve no se une con otro al borrar sus puertos (si no, se quedaría con el
origen del otro y no se borraría nunca). Las MACs vistas no se borran por antigüedad.
"""
from datetime import timedelta

import pghistory
from django.db import transaction

from .models import Enlace, OrigenEnlace, PuertoRed

DIAS_SIN_VER = 30
AUTOR = 'Limpieza diaria'


def _borra(objetos, motivo):
    with transaction.atomic(), pghistory.context(usuario=AUTOR, motivo=motivo):
        borrados = objetos.delete()[1]
    return borrados.get(objetos.model._meta.label, 0)


def enlaces_que_ya_no_se_ven(ahora):
    """Enlaces de LLDP/CDP que no se ven desde hace más de 30 días."""
    limite = ahora - timedelta(days=DIAS_SIN_VER)
    return _borra(Enlace.objects.filter(origen=OrigenEnlace.LLDP, ultima_vez__lt=limite),
                  f'LLDP/CDP no lo ve desde hace más de {DIAS_SIN_VER} días')


def puertos_que_ya_no_se_ven(ahora):
    """Puertos de red que el SNMP no ve desde hace más de 30 días."""
    limite = ahora - timedelta(days=DIAS_SIN_VER)
    return _borra(PuertoRed.objects.filter(visto_por_ultima_vez__lt=limite),
                  f'El SNMP no lo ve desde hace más de {DIAS_SIN_VER} días')


LIMPIEZAS = [enlaces_que_ya_no_se_ven, puertos_que_ya_no_se_ven]
