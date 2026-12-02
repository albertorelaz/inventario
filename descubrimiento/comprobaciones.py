"""
Lo que la comprobación de datos tiene que listar del descubrimiento. Cada función devuelve [(objeto, texto)]; su
título es la primera línea de su docstring. nucleo las descubre solas (COMPROBACIONES).
"""
from django.db.models import OuterRef, Subquery

from .models import EquipoDescubierto, EstadoDescubierto, PerfilAcceso


def perfiles_con_claves_ilegibles():
    """Perfiles de acceso cuyas claves no se pueden leer con la clave de cifrado del servidor

    Se guardaron con otra clave (o falta la del .env): hasta que se vuelvan a escribir, ese perfil no sirve para leer
    ningún equipo.
    """
    salida = []
    for perfil in PerfilAcceso.objects.exclude(comunidad='', clave_autenticacion='', clave_cifrado='',
                                                 clave_api=''):
        aviso = perfil.aviso_claves()
        if aviso:
            salida.append((perfil, aviso))
    return salida


def pendientes_con_mac_de_una_maquina():
    """Equipos descubiertos pendientes cuya MAC ya es de una máquina

    Alguien le puso esa MAC a una máquina después de que se descubriera: hay que asociarlos a ella (Asociar, en su
    ficha) para que dejen de estar pendientes.
    """
    from maquinas.models import MAC
    de_maquina = MAC.objects.filter(direccion=OuterRef('mac'), maquina__isnull=False)
    equipos = (EquipoDescubierto.objects.filter(estado=EstadoDescubierto.PENDIENTE, mac__isnull=False)
               .annotate(dueno=Subquery(de_maquina.values('maquina__nombre')[:1]))
               .exclude(dueno=None).order_by('mac'))
    return [(e, f'Su MAC {str(e.mac).upper()} es de «{e.dueno}»: asócialo a ella.') for e in equipos]


COMPROBACIONES = [perfiles_con_claves_ilegibles, pendientes_con_mac_de_una_maquina]
