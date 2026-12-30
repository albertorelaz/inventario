"""
Lo que hace la administración con la lectura por Redfish de la gestión remota de los servidores (GestionRedfish; la
lectura, en escaner/ronda_redfish.py, solo en el contenedor lecturas):

- asigna(): un perfil de Redfish a una gestión remota (o a muchas, desde «Apps encontradas»: el mismo usuario de solo
  lectura en todos los iDRAC). Solo a las que se pueden leer (gestion.no_se_lee_por_redfish). Con otro perfil, el
  destino que estaba confirmado deja de estarlo.
- confirma(): una persona da por bueno su destino, el que ha visto en la ficha: su IP, su puerto y la huella del
  certificado que presenta (por_confirmar). Se fija esa huella: solo se le mandan las credenciales si presenta ese
  certificado. Si ha cambiado algo desde que lo vio, no se confirma nada. Queda en su historial y en el registro de la
  aplicación (logger «nucleo.auditoria»).
- pide(): «Leer ahora»: la lee la siguiente vuelta del contenedor lecturas (en 5 minutos como mucho). La web no la lee:
  no descifra la contraseña del perfil.
- quita(): ya no se lee por Redfish (se borra lo leído; la asociación a su máquina se queda).
Todo pide PERMISO, el de cambiar los perfiles de acceso (la administración).
"""
import logging
from dataclasses import dataclass

import pghistory
from django.db import transaction
from django.utils import timezone

from . import gestion
from .models import GestionRedfish, PerfilAcceso, TipoPerfil, WebEncontrada

PERMISO = 'descubrimiento.change_perfilacceso'
registro = logging.getLogger('nucleo.auditoria')


class NoSePuede(Exception):
    """Lo que se pide y no se puede (el texto dice por qué)."""


def perfiles():
    """Los perfiles de Redfish, por nombre."""
    return PerfilAcceso.objects.filter(tipo=TipoPerfil.REDFISH).order_by('nombre')


@dataclass
class PorConfirmar:
    """Lo que una persona tiene que ver para confirmar un destino: adónde iría (IP:puerto), qué es (el producto) y la
    huella del certificado que presenta (la que vio la lectura, si no es la confirmada; si no, la que apuntó el
    escáner).
    Sin huella no se puede confirmar (motivo dice por qué)."""
    destino: str
    producto: str
    huella: str
    de_la_lectura: bool = False
    motivo: str = ''


def por_confirmar(g):
    """El PorConfirmar de una GestionRedfish (con su web)."""
    from escaner.api_https import normaliza_huella
    web = g.web
    huella, de_la_lectura = g.huella_vista, bool(g.huella_vista)
    if not huella and web.huella:
        try:
            huella = normaliza_huella(web.huella)
        except ValueError:
            huella = ''
    motivo = '' if huella else ('Aún no se sabe la huella de su certificado: la apunta el escaneo de puertos al leer '
                                'su web por HTTPS. Sin ella no se puede confirmar.')
    return PorConfirmar(g.destino, web.producto or 'Gestión remota', huella, de_la_lectura, motivo)


def _bloquea(web):
    return GestionRedfish.objects.select_for_update().select_related('web__puerto__ip', 'perfil').filter(
        web=web).first()


def asigna(web, perfil, usuario):
    """Le pone ese perfil de Redfish (NoSePuede si no se puede leer con él). Devuelve True si ha cambiado algo."""
    por_que = gestion.no_se_lee_por_redfish(web, perfil)
    if por_que:
        raise NoSePuede(por_que)
    with transaction.atomic(), pghistory.context(motivo=f'Redfish: con el perfil «{perfil}»'):
        g = _bloquea(web)
        if g is None:
            GestionRedfish.objects.create(web=web, perfil=perfil)
        elif g.perfil_id == perfil.pk:
            return False
        else:
            # las credenciales de otro perfil no van al destino que se confirmó para este: se vuelve a confirmar
            g.perfil, g.destino_confirmado, g.huella_confirmada = perfil, '', ''
            g.confirmado_por, g.confirmado_el, g.rechazada = None, None, False
            g.save()
    registro.info('Redfish, perfil: usuario=%r web=%s (%s) perfil=%r', usuario.get_username(), web.pk, web.donde,
                  str(perfil))
    return True


def confirma(web, destino, huella, usuario):
    """Confirma su destino, si es el que vio la persona (destino y huella, como los dio por_confirmar): NoSePuede si no
    tiene perfil, si no se puede leer o si ha cambiado algo desde entonces. Pide leerla en la siguiente vuelta."""
    with transaction.atomic():
        g = _bloquea(web)
        if g is None:
            raise NoSePuede('No tiene un perfil de Redfish.')
        por_que = gestion.no_se_lee_por_redfish(g.web, g.perfil)
        if por_que:
            raise NoSePuede(por_que)
        ahora = por_confirmar(g)
        if ahora.motivo:
            raise NoSePuede(ahora.motivo)
        if (destino, huella) != (ahora.destino, ahora.huella):
            raise NoSePuede(f'Ha cambiado desde que lo viste: ahora iría a {ahora.destino}, con el certificado de '
                            f'huella {ahora.huella}. Míralo otra vez antes de confirmarlo.')
        with pghistory.context(motivo=f'Redfish: destino {ahora.destino} confirmado'):
            g.destino_confirmado, g.huella_confirmada = ahora.destino, ahora.huella
            g.confirmado_por, g.confirmado_el, g.pedida = usuario, timezone.now(), timezone.now()
            g.huella_vista = ''
            g.save()
    registro.info('Redfish, confirmar destino: usuario=%r web=%s destino=%r huella=%r perfil=%r',
                  usuario.get_username(), web.pk, ahora.destino, ahora.huella, str(g.perfil))
    return g


def pide(web, usuario):
    """«Leer ahora» (solo con el destino confirmado). NoSePuede si no se puede."""
    with transaction.atomic():
        g = _bloquea(web)
        if g is None:
            raise NoSePuede('No tiene un perfil de Redfish.')
        if not g.confirmada:
            raise NoSePuede('Su destino está por confirmar: hasta que se confirme no se le manda nada.')
        g.pedida = timezone.now()
        g.save(update_fields=['pedida'])
    registro.info('Redfish, leer ahora: usuario=%r web=%s', usuario.get_username(), web.pk)
    return g


def quita(web, usuario):
    """Ya no se lee por Redfish. Devuelve True si tenía perfil."""
    with transaction.atomic(), pghistory.context(motivo='Redfish: sin perfil'):
        g = _bloquea(web)
        if g is None:
            return False
        g.delete()
    registro.info('Redfish, quitar: usuario=%r web=%s', usuario.get_username(), web.pk)
    return True


def webs_de_gestion():
    """Las apps encontradas de gestión remota, con lo que hace falta para decidir si se leen por Redfish."""
    from escaner.huellas_web import GESTION
    return WebEncontrada.objects.filter(categoria=GESTION).select_related('puerto__ip', 'redfish__perfil')
