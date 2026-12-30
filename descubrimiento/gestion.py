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

Por Redfish (una gestión remota con un perfil de Redfish, leída con un usuario de solo lectura: GestionRedfish y
escaner/ronda_redfish.py), lo que dice su servidor:
- La asocia sola (asocia_por_redfish, al guardar cada lectura buena) si una sola máquina física tiene una de las MACs
  de las tarjetas de su servidor (las que sabe el inventario de cada máquina: sus MACs y las vistas o reservadas en sus
  IPs) o su nº de serie (o, en un Dell, su etiqueta de servicio: el SKU de Redfish), sin mayúsculas ni espacios. Queda
  firmado por AUTOR_REDFISH en el historial, con el porqué. Nunca la que confirmó una persona ni con una máquina
  descartada para ella; la que asoció el escáner, sí (lo de Redfish se ha leído con usuario); y si lo leído deja de
  señalar a una sola, la asociación que había se queda.
- Lo demás se sugiere, con su porqué: varias máquinas con esas MACs o ese nº de serie, o el nombre de su servidor
  (el de Redfish, sin el dominio) que es el de una máquina o el de una IP de una máquina.
- Con una asociada, propone (propuestas_para; nunca lo pone solo) el nº de serie y el modelo que dice su servidor, si la
  máquina no los tiene: los acepta o los descarta una persona en la ficha de la máquina (acepta_propuesta,
  descarta_propuesta). Nunca cambia lo que ya tiene.
"""
from dataclasses import dataclass

import pghistory
from django.db import transaction
from django.db.models import Func, Q, TextField, Value
from django.db.models.functions import Lower, Trim, Upper
from django.utils import timezone

from escaner import huellas_web

from .models import GestionDescartada, GestionRedfish, GestionWeb, WebEncontrada

# lo que escribe el escáner de cada web al asociarla (con su cuenta: nucleo/cuentas_bd.py)
ESCRITO = ('maquina_gestionada', 'gestion', 'gestion_motivo', 'gestion_por', 'gestion_el')
PERMISOS_IP = ('red.change_direccionip', 'maquinas.add_acceso')
AUTOR = 'Escáner'
# quien firma en el historial lo que asocia la lectura por Redfish
AUTOR_REDFISH = 'Gestión remota (Redfish)'
# lo que no hace el escáner: lo que ha decidido una persona y lo que se ha leído con usuario
NO_LO_TOCA_EL_ESCANER = (GestionWeb.CONFIRMADA, GestionWeb.REDFISH)
# aceptar o descartar lo que se propone para una máquina (y, un modelo que no está en el catálogo, darlo de alta)
PERMISO_PROPUESTA = 'maquinas.change_maquina'
PERMISO_MODELO = 'maquinas.add_modelo'
# los nombres de servidor que no dicen nada
NOMBRES_VACIOS = {'localhost', 'localhost.localdomain', 'none', 'unknown'}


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
    para ella; tampoco la que se ha asociado por lo que dice su Redfish (eso se ha leído con usuario). Devuelve la
    máquina si la ha asociado ahora (None si no ha cambiado nada)."""
    if web.categoria != huellas_web.GESTION or web.gestion in NO_LO_TOCA_EL_ESCANER:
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
                .exclude(gestion__in=NO_LO_TOCA_EL_ESCANER).filter(Q(gestion='') | Q(gestion=GestionWeb.AUTOMATICA)))
    for web in consulta.iterator(chunk_size=500):
        if asocia(web, ahora, autor) is not None:
            n += 1
    return n


# ------------------------------------------------------------------------------------------------ por Redfish
def es_dell(fabricante):
    """El fabricante que dice Redfish es Dell («Dell Inc.»): su SKU es la etiqueta de servicio."""
    from maquinas.catalogo import normaliza
    return 'dell' in normaliza(fabricante).split()


def series_del_sistema(sistema):
    """[(nº de serie como se compara, como se leyó, qué es)] de un sistema leído por Redfish (un dict de
    GestionRedfish.leido): en un Dell, primero su SKU (la etiqueta de servicio, la que se apunta como nº de serie); y su
    SerialNumber. Sin los de relleno (serie_util)."""
    from maquinas.catalogo import serie_util
    salida = []
    if es_dell(sistema.get('fabricante')):
        sku = serie_util(str(sistema.get('sku') or ''))
        if sku:
            salida.append((sku.upper(), sku, 'la etiqueta de servicio'))
    serie = serie_util(str(sistema.get('num_serie') or ''))
    if serie and serie.upper() not in [s for s, _, _ in salida]:
        salida.append((serie.upper(), serie, 'el nº de serie'))
    return salida


def nombre_corto(nombre):
    """El nombre de un servidor sin el dominio y en minúsculas ('' si no dice nada: «localhost»...)."""
    texto = str(nombre or '').strip().lower()
    if not texto or texto in NOMBRES_VACIOS:
        return ''
    return texto.split('.')[0]


def indice(leido):
    """Lo leído (escaner/redfish.Lectura.como_json), con lo que se busca en la base: las MACs de sus servidores, sus nº
    de serie (como se comparan) y los nombres cortos de sus servidores."""
    sistemas = [s for s in leido.get('sistemas') or [] if isinstance(s, dict)]
    leido['macs'] = sorted({m for s in sistemas for m in s.get('macs') or [] if isinstance(m, str) and m})
    leido['series'] = sorted({x for s in sistemas for x, _, _ in series_del_sistema(s)})
    leido['nombres'] = sorted({n for s in sistemas if (n := nombre_corto(s.get('nombre')))})
    return leido


def _por_mac(macs):
    """{MAC: {pk de las máquinas físicas que la tienen}}: las MACs de sus tarjetas en el inventario y las vistas o
    reservadas en sus IPs."""
    from maquinas.models import MAC, TipoMaquina
    from red.models import DireccionIP
    macs = sorted({m for m in macs if m})
    salida = {}
    if not macs:
        return salida
    filas = list(MAC.objects.filter(direccion__in=macs, maquina__tipo=TipoMaquina.FISICA)
                 .values_list('direccion', 'maquina_id'))
    for campo in ('mac_vista', 'reserva_mac'):
        filas += list(DireccionIP.objects.filter(**{f'{campo}__in': macs}, maquina__tipo=TipoMaquina.FISICA)
                      .values_list(campo, 'maquina_id'))
    for mac, maquina in filas:
        salida.setdefault(str(mac).lower(), set()).add(maquina)
    return salida


def pruebas_redfish(lecturas):
    """{pk de la GestionRedfish: {pk de la máquina: [por qué]}} de esas lecturas: las máquinas físicas con una MAC de
    las tarjetas de sus servidores o con su nº de serie (o su etiqueta de servicio). Unas pocas consultas para todas."""
    from maquinas.models import TipoMaquina
    lecturas = [g for g in lecturas if g.sistemas]
    por_mac = _por_mac(m for g in lecturas for m in (g.leido or {}).get('macs') or [])
    por_serie = _por_serie({x for g in lecturas for s in g.sistemas for x, _, _ in series_del_sistema(s)})
    salida = {}
    for g in lecturas:
        cuales = {}
        for mac in (g.leido or {}).get('macs') or []:
            for pk in sorted(por_mac.get(mac, ())):
                cuales.setdefault(pk, []).append(f'la MAC {mac.upper()} de una tarjeta de su servidor')
        for s in g.sistemas:
            for comparada, leida, que in series_del_sistema(s):
                for m in por_serie.get(comparada, []):
                    if m.tipo == TipoMaquina.FISICA:
                        cuales.setdefault(m.pk, []).append(f'{que} de su servidor, {leida}')
        salida[g.pk] = cuales
    return salida


def asocia_por_redfish(lectura, ahora=None):
    """La asocia a su máquina por lo que dice su Redfish (ver el principio del módulo), firmado por AUTOR_REDFISH.
    Devuelve la máquina si la ha asociado ahora (None si no ha cambiado nada)."""
    from maquinas.models import Maquina
    with transaction.atomic():
        web = _bloquea(lectura.web)
        if web.categoria != huellas_web.GESTION or web.gestion == GestionWeb.CONFIRMADA:
            return None
        descartadas = _descartadas([web]).get(web.pk, set())
        cuales = {pk: por_que for pk, por_que in pruebas_redfish([lectura]).get(lectura.pk, {}).items()
                  if pk not in descartadas}
        if len(cuales) != 1:
            return None
        (pk, por_que), = cuales.items()
        if web.maquina_gestionada_id == pk and web.gestion == GestionWeb.REDFISH:
            return None
        maquina = Maquina.objects.get(pk=pk)
        with pghistory.context(usuario=AUTOR_REDFISH, motivo=f'Gestión remota de «{maquina}»: por lo que dice su '
                                                             'Redfish'):
            web.maquina_gestionada, web.gestion = maquina, GestionWeb.REDFISH
            web.gestion_motivo = f'Su Redfish dice {por_que[0]}, que es de «{maquina}».'[:300]
            web.gestion_por, web.gestion_el = None, ahora or timezone.now()
            web.save(update_fields=['maquina_gestionada', 'gestion', 'gestion_motivo', 'gestion_por', 'gestion_el',
                                    'modificado'])
    return maquina


def en_segmento_de_sonda(ip):
    """La IP (una DireccionIP) está en un segmento de la tabla global que lee una sonda: el servidor central no se
    conecta ahí (las sondas tampoco llevan credenciales)."""
    from red.models import Segmento
    return Segmento.objects.filter(vrf__isnull=True, sonda_asignada__isnull=False,
                                   red__contiene=str(ip.direccion.ip)).exists()


def no_se_lee_por_redfish(web, perfil=None):
    """Por qué esa app encontrada no se puede leer por Redfish (con ese perfil, si se dice): '' si se puede. Solo la
    gestión remota de un servidor, leída por su IP (no por un nombre), por HTTPS (nunca por HTTP) y sin cifrado débil
    (solo TLS de antes), en la tabla global y fuera de los segmentos de las sondas; con un perfil, de Redfish y en su
    mismo puerto."""
    ip = web.puerto.ip
    if web.categoria != huellas_web.GESTION:
        return 'No es la gestión remota de un servidor.'
    if web.esquema != 'https':
        return 'No responde por HTTPS: por HTTP no se le mandan credenciales.'
    if web.host:
        return 'Es la leída por un nombre: el perfil va en la de su IP.'
    if web.cifrado_debil:
        return (f'Solo saluda con TLS de antes ({web.cifrado_debil}): no se le mandan credenciales. Activa TLS 1.2 (o '
                'más nuevo) en ella.')
    if ip.vrf_id:
        return 'Su IP es de una VRF: el servidor no se conecta ahí.'
    if en_segmento_de_sonda(ip):
        return ('Está en un segmento de una sonda: el servidor central no se conecta ahí y las sondas no llevan '
                'credenciales.')
    if perfil is not None and not perfil.es_redfish:
        return f'«{perfil}» no es un perfil de Redfish.'
    if perfil is not None and web.numero != perfil.puerto:
        return f'Está en el puerto {web.numero} y el perfil «{perfil}» es del {perfil.puerto}.'
    return ''


def _de_redfish(webs):
    """{pk de la web: su GestionRedfish} de las que la tienen."""
    return {g.web_id: g for g in GestionRedfish.objects.filter(web__in=[w.pk for w in webs])}


def _por_nombre_dns(nombres):
    """{nombre corto: [máquinas con una IP con ese nombre DNS (sin el dominio)]}."""
    from maquinas.models import Maquina
    from red.models import DireccionIP
    if not nombres:
        return {}
    corto = Func(Lower('nombre_dns'), Value('.'), Value(1), function='split_part', output_field=TextField())
    pares = (DireccionIP.objects.annotate(nombre_corto=corto).filter(nombre_corto__in=sorted(nombres))
             .exclude(maquina=None).values_list('nombre_corto', 'maquina_id').distinct())
    pares = list(pares)
    maquinas = Maquina.objects.in_bulk(sorted({m for _, m in pares}))
    salida = {}
    for nombre, pk in sorted(pares):
        salida.setdefault(nombre, []).append(maquinas[pk])
    return salida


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
    # lo que dice su Redfish: las máquinas con sus MACs o su nº de serie, y los nombres de sus servidores
    redfish = _de_redfish(webs)
    pruebas = pruebas_redfish(redfish.values())
    con_pruebas = Maquina.objects.in_bulk(sorted({pk for c in pruebas.values() for pk in c})) if pruebas else {}
    de_redfish = {pk: list((g.leido or {}).get('nombres') or []) for pk, g in redfish.items()}
    por_dns = _por_nombre_dns({n for lista in de_redfish.values() for n in lista})
    buscados = sorted({n for lista in [*nombres.values(), *de_redfish.values()] for n in lista})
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
        cuales = pruebas.get(redfish[w.pk].pk, {}) if w.pk in redfish else {}
        for pk, por_que in cuales.items():
            varias = f'; lo que dice señala a {len(cuales)} máquinas' if len(cuales) > 1 else ''
            pon(con_pruebas[pk], f'Su Redfish dice {por_que[0]}{varias}.')
        for nombre in de_redfish.get(w.pk, []):
            for m in [*por_nombre.get(nombre, []), *por_dns.get(nombre, [])]:
                pon(m, f'Su servidor se llama «{nombre}» (por Redfish), como la máquina o una de sus IPs.')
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
        condicion |= Q(identificadores__num_serie__iexact=serie) | Q(redfish__leido__series__contains=[serie])
    # lo que dice su Redfish: el nombre de su servidor (el de la máquina o el de una de sus IPs) y sus MACs
    for nombre in {corto, *(nombre_corto(n) for n in maquina.ips.exclude(nombre_dns='')
                            .values_list('nombre_dns', flat=True)[:20])}:
        if nombre:
            condicion |= Q(redfish__leido__nombres__contains=[nombre])
    for mac in _macs_de(maquina)[:40]:
        condicion |= Q(redfish__leido__macs__contains=[mac])
    webs = list(WebEncontrada.objects.filter(condicion, categoria=huellas_web.GESTION, maquina_gestionada=None)
                .select_related('puerto__ip').order_by('pk')[:200])
    sugeridas = sugerencias_de(webs)
    salida = [(w, s) for w in webs for s in sugeridas.get(w.pk, []) if s.maquina.pk == maquina.pk]
    return salida[:tope]


def _macs_de(maquina):
    """Las MACs que sabe el inventario de una máquina: las de sus tarjetas y las vistas o reservadas en sus IPs."""
    macs = {str(m).lower() for m in maquina.macs.values_list('direccion', flat=True)}
    for vista, reserva in maquina.ips.values_list('mac_vista', 'reserva_mac'):
        macs.update(str(m).lower() for m in (vista, reserva) if m)
    return sorted(macs)


# ------------------------------------------------------------------------------------- lo que se propone a la máquina
@dataclass
class Propuesta:
    """Un dato que dice su Redfish y que su máquina no tiene: el nº de serie o el modelo (campo), con lo que se pondría
    (valor), de dónde sale (motivo) y, si no se puede poner tal cual, por qué (aviso). En el modelo, el del catálogo
    (modelo) o, si no está, el fabricante del catálogo con el que se daría de alta."""
    web: object
    campo: str
    valor: str
    motivo: str
    aviso: str = ''
    modelo: object = None
    fabricante: object = None

    @property
    def texto_campo(self):
        return 'Nº de serie' if self.campo == 'num_serie' else 'Modelo'

    @property
    def nuevo(self):
        """Un modelo que no está en el catálogo: se da de alta al aceptarlo."""
        return self.campo == 'modelo' and self.modelo is None


def _sistema_de(lectura, maquina, macs, serie):
    """El sistema leído que es el de la máquina: el único, o el único con una de sus MACs o su nº de serie (None si no
    se sabe cuál)."""
    sistemas = lectura.sistemas
    if len(sistemas) == 1:
        return sistemas[0]
    suyos = [s for s in sistemas if set(s.get('macs') or []) & set(macs)
             or (serie and serie in [x for x, _, _ in series_del_sistema(s)])]
    return suyos[0] if len(suyos) == 1 else None


def _modelo_del_catalogo(fabricante, nombre):
    """El Modelo del catálogo de ese fabricante con ese nombre o part number (sin mayúsculas, signos ni espacios)."""
    from maquinas.catalogo import normaliza
    clave = normaliza(nombre).replace(' ', '')
    if not clave:
        return None
    for m in fabricante.modelos.order_by('pk'):
        if clave in (normaliza(m.nombre).replace(' ', ''), normaliza(m.part_number).replace(' ', '')):
            return m
    return None


def propuestas_para(maquina):
    """[Propuesta] de una máquina física con su gestión remota asociada y leída por Redfish: su nº de serie si no tiene
    (la etiqueta de servicio en un Dell) y su modelo si no tiene (si su fabricante está en el catálogo), sin los que una
    persona ya descartó para esa gestión remota. Nunca lo que ya tiene."""
    from maquinas.catalogo import fabricante as del_catalogo
    from maquinas.catalogo import serie_util
    from maquinas.models import Maquina, TipoMaquina
    if maquina.tipo != TipoMaquina.FISICA or (maquina.num_serie.strip() and maquina.modelo_id):
        return []
    webs = list(WebEncontrada.objects.filter(maquina_gestionada=maquina, redfish__isnull=False)
                .select_related('redfish', 'puerto__ip').order_by('pk'))
    if not webs:
        return []
    macs, serie = _macs_de(maquina), serie_util(maquina.num_serie).upper()
    salida, campos = [], set()
    for w in webs:
        g = w.redfish
        sistema = _sistema_de(g, maquina, macs, serie)
        if sistema is None:
            continue
        descartadas = {tuple(p) for p in g.propuestas_descartadas or [] if isinstance(p, list) and len(p) == 2}
        series = series_del_sistema(sistema)
        if not maquina.num_serie.strip() and series and 'num_serie' not in campos:
            comparada, leida, que = series[0]
            if ('num_serie', leida) not in descartadas:
                otra = (Maquina.objects.filter(tipo=TipoMaquina.FISICA).exclude(pk=maquina.pk)
                        .annotate(serie_comparada=Upper(Trim('num_serie'))).filter(serie_comparada=comparada).first())
                aviso = (f'Ya lo tiene «{otra}»: un nº de serie no se repite entre los equipos físicos.'
                         if otra else '')
                salida.append(Propuesta(w, 'num_serie', leida, f'{que[:1].upper()}{que[1:]} de su servidor, según su '
                                                               'Redfish.', aviso=aviso))
                campos.add('num_serie')
        nombre = str(sistema.get('modelo') or '').strip()[:100]
        if not maquina.modelo_id and nombre and 'modelo' not in campos and ('modelo', nombre) not in descartadas:
            fabricante = del_catalogo(sistema.get('fabricante') or '')
            if fabricante is not None:
                modelo = _modelo_del_catalogo(fabricante, nombre)
                aviso = '' if modelo else f'No está en el catálogo: se da de alta como modelo de «{fabricante}».'
                salida.append(Propuesta(w, 'modelo', nombre, f'El modelo de su servidor, según su Redfish '
                                                             f'({fabricante}).', aviso=aviso, modelo=modelo,
                                        fabricante=fabricante))
                campos.add('modelo')
    return salida


def _propuesta(web, maquina, campo, valor):
    for p in propuestas_para(maquina):
        if p.web.pk == web.pk and p.campo == campo and p.valor == valor:
            return p
    raise NoSePuede('Esa propuesta ya no está: la máquina ya tiene ese dato, o lo leído ha cambiado.')


def acepta_propuesta(web, maquina, campo, valor, usuario, puede_crear_modelo=False):
    """Pone en la máquina el nº de serie o el modelo que se le propone (los de propuestas_para ahora: si ya no está,
    NoSePuede). Un modelo que no está en el catálogo se da de alta, si se puede (puede_crear_modelo). Queda en el
    historial de la máquina con su motivo; firma quien lo acepta."""
    from django.db import IntegrityError

    from maquinas.models import Maquina, Modelo
    with transaction.atomic():
        maquina = Maquina.objects.select_for_update().get(pk=maquina.pk)
        p = _propuesta(web, maquina, campo, valor)
        if p.aviso and campo == 'num_serie':
            raise NoSePuede(p.aviso)
        if campo == 'num_serie':
            with pghistory.context(motivo=f'Nº de serie de su gestión remota (Redfish): {valor}'):
                maquina.num_serie = valor
                try:
                    with transaction.atomic():
                        maquina.save(update_fields=['num_serie', 'modificado'])
                except IntegrityError:
                    raise NoSePuede('Ese nº de serie ya lo tiene otra máquina.') from None
            return maquina
        modelo = p.modelo
        if modelo is None:
            if not puede_crear_modelo:
                raise NoSePuede('Ese modelo no está en el catálogo, y darlo de alta pide el permiso de añadir modelos.')
            with pghistory.context(motivo=f'Modelo de la gestión remota de «{maquina}» (Redfish)'):
                modelo = (Modelo.objects.filter(fabricante=p.fabricante, nombre__iexact=valor).first()
                          or Modelo.objects.create(fabricante=p.fabricante, nombre=valor))
        with pghistory.context(motivo=f'Modelo de su gestión remota (Redfish): {modelo}'):
            maquina.modelo = modelo
            maquina.save(update_fields=['modelo', 'modificado'])
    return maquina


def descarta_propuesta(web, maquina, campo, valor):
    """Ese valor no se pone en la máquina: no se vuelve a proponer con esa gestión remota (mientras diga lo mismo)."""
    with transaction.atomic(), pghistory.context(motivo=f'Gestión remota (Redfish): no se pone «{valor}» en '
                                                       f'«{maquina}»'):
        g = GestionRedfish.objects.select_for_update().get(web=web)
        _propuesta(web, maquina, campo, valor)
        descartadas = [p for p in g.propuestas_descartadas or [] if isinstance(p, list)]
        if [campo, valor] not in descartadas:
            g.propuestas_descartadas = [*descartadas, [campo, valor]][-50:]
            g.save(update_fields=['propuestas_descartadas'])
    return g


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
