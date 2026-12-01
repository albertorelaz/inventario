"""
Lo que el SNMP manda a la cola de equipos descubiertos: a_la_cola() pasa cada ParaLaCola de conexiones/snmp.py (la
tabla de MACs de un switch, sus vecinos LLDP/CDP que no se reconocen) por descubrimiento.apuntar.apunta y enlaza los
avisos con la fila de su misma MAC. desconocidos() no da un aviso U por cada equipo que va a la cola (no repite el de
los últimos 7 días), así que se unen por la MAC, no por su orden.

Cada llamada va en su punto de guardado y firmada «SNMP» en el historial (salvo si quien llama ya firma), sin motivo:
apunta() pone el suyo donde hace falta (con_motivo). Si una falla, las demás siguen: sale en lo que no se ha apuntado.
"""
from contextlib import nullcontext

import pghistory
from django.db import transaction

from nucleo.campos import normaliza_mac

AUTOR = 'SNMP'          # como conexiones/snmp.py


def _firmado():
    """Firmado «SNMP» en el historial, salvo si quien llama ya firma (los datos de ejemplo): pghistory junta los
    contextos anidados en uno solo, y el usuario de dentro pisaría el de fuera para todo lo que se guarda en él."""
    from pghistory.runtime import _tracker      # el contexto en el que se está (como descubrimiento/apuntar.con_motivo)
    if getattr(_tracker, 'value', None) is not None:
        return nullcontext()
    return pghistory.context(usuario=AUTOR)


def _normal(mac):
    try:
        return normaliza_mac(mac) if mac else None
    except ValueError:
        return None


def a_la_cola(para_la_cola, avisos=()):
    """
    para_la_cola = los ParaLaCola de conexiones/snmp.py (Resultado.cola); avisos = los escaner.Aviso ya guardados que
    van con ellos (Resultado.avisos). Devuelve (nuevos, puestos_al_dia, no_apuntados): cuántas filas se han creado,
    cuántas se han puesto al día y [(ParaLaCola, por qué)] de los que no se han apuntado (su MAC ya es de una máquina,
    no traen nada que identifique al equipo o ha fallado).
    """
    from descubrimiento.apuntar import apunta

    from .models import Aviso
    nuevos = puestos_al_dia = 0
    no_apuntados = []
    filas = {}              # MAC -> su fila en la cola
    for x in para_la_cola:
        try:
            with transaction.atomic(), _firmado():
                apunte = apunta(**x.argumentos())
        except Exception as e:  # noqa: BLE001  uno que falla no para a los demás
            no_apuntados.append((x, f'No se ha podido apuntar: {e}'))
            continue
        if apunte.equipo is None:
            no_apuntados.append((x, apunte.texto))
            continue
        if apunte.nuevo:
            nuevos += 1
        else:
            puestos_al_dia += 1
        if apunte.equipo.mac:
            filas[str(apunte.equipo.mac)] = apunte.equipo
    enlazados = []
    for aviso in avisos:
        fila = filas.get(_normal(aviso.mac))
        if fila is not None and aviso.equipo_descubierto_id != fila.pk:
            aviso.equipo_descubierto = fila
            enlazados.append(aviso)
    Aviso.objects.bulk_update(enlazados, ['equipo_descubierto'])
    return nuevos, puestos_al_dia, no_apuntados
