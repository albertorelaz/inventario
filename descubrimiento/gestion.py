"""
La gestión remota de un servidor (la web de su iDRAC, su iLO, su BMC: «Apps encontradas» con la categoría «Gestión
remota de servidor», escaner/huellas_web.py) y la máquina del inventario que gestiona.

- El escáner la asocia solo (asocia, al leerla o al volver a clasificarla) si el nº de serie que dice de su servidor
  (WebEncontrada.identificadores, sin entrar: el de su certificado de fábrica, el de Redfish o el del XML del iLO) es,
  sin mayúsculas ni espacios, el de una sola máquina del inventario (Maquina.num_serie, sin los de relleno:
  maquinas.catalogo.serie_util). Queda firmado por él en el historial, con el porqué.
- Lo que no está claro se sugiere (sugerencias, se calcula al abrir la página: no se guarda) para que una persona lo
  confirme o lo descarte: un nº de serie que tienen varias máquinas, el nombre de su servidor que dice Redfish, un
  nombre DNS que es el de una máquina con «-idrac», «-ilo», «-bmc»... (huellas_web.servidor_de) y una IP que ya es de
  una máquina.
- Lo que hace una persona no lo deshace el escáner: una asociada a mano (confirma) no la cambia, y una máquina
  descartada para esa web (GestionDescartada: descarta, también al quitar una asociación) no se vuelve a asociar ni a
  sugerir.
- Con una asociada, «Añadir esta IP a la máquina» (anade_ip): la IP de la web pasa a ser de su máquina (si no es de
  otra) y la máquina gana su acceso «iDRAC / iLO / IPMI» con la URL de la web.
"""
from dataclasses import dataclass

import pghistory
from django.db import transaction
from django.db.models import Func, Q, TextField, Value
from django.db.models.functions import Lower, Trim, Upper
from django.utils import timezone

from escaner import huellas_web

from .models import GestionDescartada, GestionWeb, WebEncontrada

# lo que escribe el escáner de cada web al asociarla (con su cuenta: nucleo/cuentas_bd.py)
ESCRITO = ('maquina_gestionada', 'gestion', 'gestion_motivo', 'gestion_por', 'gestion_el')
PERMISOS_IP = ('red.change_direccionip', 'maquinas.add_acceso')
AUTOR = 'Escáner'


class NoSePuede(Exception):
    """Lo que una persona pide y ya no se puede (el texto dice por qué)."""


@dataclass
class Sugerencia:
    maquina: object
    motivo: str


def serie_de(web):
    """El nº de serie del servidor que dice la gestión remota, como se compara (serie_util, en mayúsculas): '' si no
    dice ninguno que sirva."""
    from maquinas.catalogo import serie_util
    return serie_util(str((web.identificadores or {}).get('num_serie') or '')).upper()


def _por_serie(series):
    """{nº de serie: [máquinas con él]} (sin mayúsculas ni espacios), con una consulta para todos."""
    from maquinas.models import Maquina
    series = sorted({s for s in series if s})
    if not series:
        return {}
    salida = {}
    for m in (Maquina.objects.annotate(serie_comparada=Upper(Trim('num_serie'))).filter(serie_comparada__in=series)
              .order_by('pk')):
        salida.setdefault(m.serie_comparada, []).append(m)
    return salida


def _descartadas(webs):
    """{pk de la web: {pk de las máquinas descartadas para ella}}."""
    salida = {}
    for w, m in GestionDescartada.objects.filter(web__in=[w.pk for w in webs]).values_list('web_id', 'maquina_id'):
        salida.setdefault(w, set()).add(m)
    return salida


def asocia(web, ahora=None, autor=AUTOR):
    """La asocia a su máquina si su nº de serie es el de una sola (ver el principio del módulo): solo una gestión
    remota sin asociar o asociada por el escáner (nunca la que confirmó una persona) y nunca a una máquina descartada
    para ella. Devuelve la máquina si la ha asociado ahora (None si no ha cambiado nada)."""
    if web.categoria != huellas_web.GESTION or web.gestion == GestionWeb.CONFIRMADA:
        return None
    serie = serie_de(web)
    if not serie:
        return None
    candidatas = _por_serie([serie]).get(serie, [])
    descartadas = _descartadas([web]).get(web.pk, set())
    candidatas = [m for m in candidatas if m.pk not in descartadas]
    if len(candidatas) != 1 or candidatas[0].pk == web.maquina_gestionada_id:
        return None
    maquina = candidatas[0]
    with pghistory.context(usuario=autor, motivo=f'Gestión remota de «{maquina}»: el mismo nº de serie'):
        web.maquina_gestionada, web.gestion = maquina, GestionWeb.AUTOMATICA
        web.gestion_motivo = f'Su servidor tiene el nº de serie {serie}, el de «{maquina}».'[:300]
        web.gestion_por, web.gestion_el = None, ahora or timezone.now()
        web.save(update_fields=['maquina_gestionada', 'gestion', 'gestion_motivo', 'gestion_por', 'gestion_el',
                                'modificado'])
    return maquina


def asocia_pendientes(ahora=None, autor=AUTOR):
    """asocia todas las gestiones remotas con nº de serie y sin asociar (o asociadas por el escáner): las de las
    máquinas que ganan su nº de serie después. Cuántas ha asociado."""
    n = 0
    consulta = (WebEncontrada.objects.filter(categoria=huellas_web.GESTION, identificadores__has_key='num_serie')
                .exclude(gestion=GestionWeb.CONFIRMADA).filter(Q(gestion='') | Q(gestion=GestionWeb.AUTOMATICA)))
    for web in consulta.iterator(chunk_size=500):
        if asocia(web, ahora, autor) is not None:
            n += 1
    return n


# ------------------------------------------------------------------------------------------------ las sugerencias
def _nombres_de(web):
    """Los nombres cortos del servidor que dice la gestión remota: el que da Redfish (el del servidor) y los que salen
    de sus nombres (el suyo, el de su IP, el de su certificado) sin «-idrac», «-ilo»..."""
    datos = web.identificadores or {}
    salida = []
    if datos.get('nombre'):
        salida.append(str(datos['nombre']).strip().lower().split('.')[0])
    ip = web.puerto.ip
    for nombre in (datos.get('nombre_bmc'), web.host, ip.nombre_dns):
        if base := huellas_web.servidor_de(nombre):
            salida.append(base)
    return [n for n in dict.fromkeys(salida) if n]


def sugerencias_de(webs):
    """{pk de la web: [Sugerencia]} de esas webs (con su puerto y su IP: select_related): solo de las gestiones remotas
    sin asociar, sin las máquinas descartadas para cada una. Unas pocas consultas para todas."""
    from maquinas.models import Maquina
    webs = [w for w in webs if w.categoria == huellas_web.GESTION and not w.maquina_gestionada_id]
    if not webs:
        return {}
    descartadas = _descartadas(webs)
    series = _por_serie([serie_de(w) for w in webs])
    nombres = {w.pk: _nombres_de(w) for w in webs}
    buscados = sorted({n for lista in nombres.values() for n in lista})
    por_nombre = {}
    if buscados:
        corto = Func(Lower('nombre'), Value('.'), Value(1), function='split_part', output_field=TextField())
        for m in Maquina.objects.annotate(nombre_corto=corto).filter(nombre_corto__in=buscados).order_by('pk'):
            por_nombre.setdefault(m.nombre_corto, []).append(m)
    de_las_ips = {w.puerto.ip.maquina_id for w in webs if w.puerto.ip.maquina_id}
    maquinas_ip = Maquina.objects.in_bulk(sorted(de_las_ips)) if de_las_ips else {}
    salida = {}
    for w in webs:
        lista, vistas = [], set(descartadas.get(w.pk, ()))

        def pon(maquina, motivo):
            if maquina.pk not in vistas:
                vistas.add(maquina.pk)
                lista.append(Sugerencia(maquina, motivo))
        serie = serie_de(w)
        mismas = series.get(serie, []) if serie else []
        if len(mismas) > 1:
            for m in mismas:
                pon(m, f'Tiene su mismo nº de serie ({serie}), como otras {len(mismas) - 1}.')
        elif len(mismas) == 1:
            # una sola, pero descartada o ya asociada por el escáner a otra: se sugiere igual (lo decide una persona)
            pon(mismas[0], f'Tiene su mismo nº de serie ({serie}).')
        for nombre in nombres[w.pk]:
            for m in por_nombre.get(nombre, []):
                pon(m, f'Se llama como su servidor («{nombre}»).')
        if w.puerto.ip.maquina_id in maquinas_ip:
            pon(maquinas_ip[w.puerto.ip.maquina_id], 'Su IP ya es de esta máquina.')
        if lista:
            salida[w.pk] = lista
    return salida


def sugeridas_para(maquina, tope=20):
    """[(web, Sugerencia)] de las gestiones remotas sin asociar que sugieren esa máquina (para su ficha)."""
    from maquinas.catalogo import serie_util
    serie = serie_util(maquina.num_serie).upper()
    corto = maquina.nombre.strip().lower().split('.')[0]
    condicion = Q(puerto__ip__maquina=maquina) | Q(host__istartswith=corto) | Q(
        puerto__ip__nombre_dns__istartswith=corto) | Q(identificadores__nombre__istartswith=corto) | Q(
        identificadores__nombre_bmc__istartswith=corto)
    if serie:
        condicion |= Q(identificadores__num_serie__iexact=serie)
    webs = list(WebEncontrada.objects.filter(condicion, categoria=huellas_web.GESTION, maquina_gestionada=None)
                .select_related('puerto__ip').order_by('pk')[:200])
    sugeridas = sugerencias_de(webs)
    salida = [(w, s) for w in webs for s in sugeridas.get(w.pk, []) if s.maquina.pk == maquina.pk]
    return salida[:tope]


# ------------------------------------------------------------------------------------------- lo que hace una persona
def _bloquea(web):
    return (WebEncontrada.objects.select_for_update(of=('self',)).select_related('puerto__ip__maquina')
            .get(pk=web.pk))


def confirma(web, maquina, usuario, motivo=''):
    """Una persona la asocia a esa máquina (la de una sugerencia): el escáner ya no la cambia. Si estaba descartada
    para ella, deja de estarlo."""
    with transaction.atomic(), pghistory.context(motivo=f'Gestión remota de «{maquina}», confirmada'):
        web = _bloquea(web)
        if web.categoria != huellas_web.GESTION:
            raise NoSePuede(f'«{web}» no es la gestión remota de un servidor.')
        GestionDescartada.objects.filter(web=web, maquina=maquina).delete()
        web.maquina_gestionada, web.gestion = maquina, GestionWeb.CONFIRMADA
        web.gestion_motivo = (motivo or 'Asociada por una persona.')[:300]
        web.gestion_por, web.gestion_el = usuario, timezone.now()
        web.save(update_fields=['maquina_gestionada', 'gestion', 'gestion_motivo', 'gestion_por', 'gestion_el',
                                'modificado'])
    return web


def descarta(web, maquina, usuario):
    """Esa máquina no es la que gestiona: no se vuelve a sugerir ni la asocia el escáner. Si era la asociada (por el
    escáner o por una persona), la asociación se quita."""
    with transaction.atomic(), pghistory.context(motivo=f'Gestión remota: no es de «{maquina}»'):
        web = _bloquea(web)
        GestionDescartada.objects.get_or_create(web=web, maquina=maquina, defaults={'por': usuario})
        if web.maquina_gestionada_id == maquina.pk:
            web.maquina_gestionada, web.gestion, web.gestion_motivo = None, '', ''
            web.gestion_por, web.gestion_el = usuario, timezone.now()
            web.save(update_fields=['maquina_gestionada', 'gestion', 'gestion_motivo', 'gestion_por', 'gestion_el',
                                    'modificado'])
    return web


def ip_por_anadir(web):
    """¿Se puede «Añadir esta IP a la máquina»? '' si sí; si no, por qué (sin asociar, la IP es de otra máquina o ya
    está todo)."""
    from maquinas.models import Acceso
    m = web.maquina_gestionada
    if m is None:
        return 'No está asociada a ninguna máquina.'
    ip = web.puerto.ip
    if ip.maquina_id and ip.maquina_id != m.pk:
        return f'Su IP ya es de otra máquina («{ip.maquina}»).'
    if ip.maquina_id == m.pk and Acceso.objects.filter(maquina=m, ip=ip, tipo='gestion').exists():
        return 'Su IP ya es de la máquina, con su acceso de gestión remota.'
    return ''


def anade_ip(web, usuario):
    """La IP de la web pasa a ser de su máquina (si no es de otra) y la máquina gana su acceso «iDRAC / iLO / IPMI» con
    la URL de la web (si no lo tiene ya). NoSePuede si no (ip_por_anadir)."""
    from maquinas.models import Acceso, TipoAcceso
    from red.models import DireccionIP
    with transaction.atomic(), pghistory.context(motivo='Gestión remota: su IP, a su máquina'):
        web = _bloquea(web)
        por_que = ip_por_anadir(web)
        if por_que:
            raise NoSePuede(por_que)
        m = web.maquina_gestionada
        ip = DireccionIP.objects.select_for_update().get(pk=web.puerto.ip_id)
        if ip.maquina_id is None:
            ip.maquina = m
            ip.save(update_fields=['maquina', 'modificado'])
        direccion = web.url or f'{web.esquema or "https"}://{ip.direccion.ip}'
        acceso = Acceso.objects.filter(maquina=m, direccion=direccion).first()
        if acceso is None:
            descripcion = f'{web.producto} (de «Apps encontradas»)' if web.producto else 'De «Apps encontradas»'
            Acceso.objects.create(maquina=m, tipo=TipoAcceso.GESTION, direccion=direccion[:300], ip=ip,
                                  descripcion=descripcion[:200])
        elif acceso.ip_id is None:
            acceso.ip = ip
            acceso.save(update_fields=['ip', 'modificado'])
    return web
