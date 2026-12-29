"""
Las apps encontradas (WebEncontrada, la lista «Apps encontradas»): si ya están en el inventario y su revisión (darlas de
alta como aplicación, descartarlas o volver a mostrarlas). Solo estas funciones ponen el estado y la revisión; lo leído
lo pone el escáner (escaner/webs.py).

Una web está en el inventario si su puerto ya está apuntado como de una aplicación:
- el de un despliegue de una aplicación en la máquina de su IP;
- su puerto abierto dice de qué aplicación es (su «Aplicación», en Puertos abiertos);
- o la URL de acceso de una aplicación va a ella: a su IP, o a uno de los nombres de la máquina de su IP (el nombre DNS
  de una de sus IPs o el de la máquina; una IP sin máquina, su nombre DNS), con su puerto (el de la URL; sin él, 80 en
  http y 443 en https; sin http ni https delante, cualquiera de los dos). Un nombre corto vale por el largo que empieza
  por él («intranet» por «intranet.example.org», y al revés).
Su puerto es el suyo y también, si manda a otro de su misma máquina, ese: el de la URL de su última respuesta (el
escáner ha seguido la redirección a otro puerto de su IP: de http a https) y el de adónde redirige, si es su IP o uno de
los nombres de su máquina (a_su_maquina). La que solo manda a la web de una aplicación no queda por revisar. Que esté en
el inventario no se guarda: se calcula al pintar la lista, con unas pocas consultas, las mismas con cualquier número de
filas (indice, a_su_maquina y en_el_inventario), y solo de las nuevas que han respondido como web (a las demás no les
dice nada: su situación es su estado).

Lo de arriba es de las pedidas a la IP. Una leída por un nombre (WebEncontrada.host: un servidor con varias webs en la
misma IP) es una web de las varias que puede haber en ese puerto: un despliegue en la máquina o el puerto abierto no
dicen cuál de ellas es. Y el nombre puede venir del certificado, que lo ha escrito cualquiera: una copia de una
aplicación en otra máquina no es esa aplicación. Así que está en el inventario solo si la URL de acceso de una
aplicación va a su nombre y a uno de sus puertos (el suyo, el de su última respuesta o el de adónde redirige, si es su
misma máquina o su mismo nombre) y el inventario pone esa aplicación en su máquina: está desplegada en ella (en
cualquier puerto) o el nombre de su URL es uno de los de su máquina (el nombre DNS de una de sus IPs o el suyo; una IP
sin máquina, su nombre DNS). Un nombre corto vale por el largo, igual que arriba. Una aplicación cuya URL va a ese
nombre pero que no está desplegada en su máquina no vale, esté desplegada en otra o en ninguna; tampoco la de un proxy
inverso (desplegada en el servidor que hay detrás): para que valga, también tiene que tener su despliegue en el proxy.
La ficha lo dice (sin_desplegar): «añade su despliegue en esta máquina».

Y la pedida a la IP de un puerto con webs leídas por un nombre no casa con las aplicaciones de esas (ajenas: con la
que se dio de alta cada una y con las que casa por su URL): son otras webs de ese puerto, no la que enseña a la IP.
Así, dar de alta una de las leídas por un nombre (que crea su despliegue en la máquina y ese puerto) no saca de «Por
revisar» la web de la IP. Salvo la leída por el nombre al que manda la de la IP (adónde redirige o la URL de su última
respuesta, a ese nombre y a uno de sus puertos): la web de la IP solo lleva a esa, así que sus aplicaciones no son
ajenas y casa también con ellas («redirige a su URL de acceso»). Estas dos, las leídas por un nombre y las de la IP de
su puerto, se calculan en Python (_casan), también en la consulta (_calculadas): unas pocas consultas, con cualquier
número de filas.

La situación de cada una (el filtro «Estado» de la lista): por revisar (nueva, ha respondido como web y no está en el
inventario), ya en el inventario (nueva y lo está), sin web (nueva y nunca ha respondido como web), dada de alta o
descartada.
"""
from collections import defaultdict
from urllib.parse import urlsplit

import pghistory
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.db.models import Case, CharField, Exists, F, Func, IntegerField, OuterRef, Q, Value, When
from django.db.models.functions import Cast, Coalesce, Lower
from django.utils import timezone
from django.utils.html import format_html

from .models import EstadoWeb, WebEncontrada

PERMISO_REVISAR = 'descubrimiento.change_webencontrada'
# dar de alta crea la aplicación y su despliegue
PERMISOS_ALTA = ('aplicaciones.add_aplicacion', 'aplicaciones.add_despliegue')
# las que se dan de alta: las nuevas y las descartadas (una persona puede cambiar de idea)
SE_DAN_DE_ALTA = (EstadoWeb.NUEVA, EstadoWeb.DESCARTADA)
DE_SIEMPRE = {'http': 80, 'https': 443}
FUNCION = 'Frontal web'         # la función del despliegue que propone el alta
# el puerto escrito en una URL de las que apunta el escáner (escaner/webs._url: esquema://host[:puerto]/ruta, con la
# IPv6 entre corchetes)
_PUERTO_EN_LA_URL = r'^https?://(?:\[[^]]*\]|[^/:]*):([0-9]{1,5})'


class Situacion(models.TextChoices):
    POR_REVISAR = 'por_revisar', 'Por revisar'
    EN_EL_INVENTARIO = 'en_el_inventario', 'Ya en el inventario'
    SIN_WEB = 'sin_web', 'Sin web'
    DADA_DE_ALTA = 'dada_de_alta', 'Dada de alta'
    DESCARTADA = 'descartada', 'Descartada'


COLORES = {'por_revisar': 'yellow', 'en_el_inventario': 'azure', 'sin_web': 'secondary', 'dada_de_alta': 'green',
           'descartada': 'secondary'}


class NoSePuede(Exception):
    """No se ha cambiado nada, y el texto dice por qué."""


# ------------------------------------------------------------------------------------------- adónde van las URLs
def de_la_url(url):
    """(host, puertos) de la URL de acceso de una aplicación: su máquina en minúsculas (aplicaciones.nombre_de_la_url)
    y los puertos a los que va: el de la URL o, sin él, 80 en http y 443 en https; sin esquema, los dos. ('', ()) si no
    va a una web: otro esquema (ftp://...), ningún nombre de máquina o un puerto que no se entiende."""
    from aplicaciones.models import nombre_de_la_url
    host = nombre_de_la_url(url)
    if not host:
        return '', ()
    texto = url.strip()
    try:
        partes = urlsplit(texto if '://' in texto else f'//{texto}')
        puerto = partes.port
    except ValueError:
        return '', ()
    esquema = partes.scheme.lower()
    if esquema and esquema not in DE_SIEMPRE:
        return '', ()
    if puerto:
        return host, (puerto,)
    return host, ((DE_SIEMPRE[esquema],) if esquema else tuple(DE_SIEMPRE.values()))


def mismo_nombre(a, b):
    """Dos nombres de máquina (en minúsculas) son el de la misma: iguales, o uno corto (sin puntos) es el principio del
    otro («srv-web» y «srv-web.example.org»)."""
    if a == b:
        return True
    if '.' not in a:
        return b.split('.', 1)[0] == a
    if '.' not in b:
        return a.split('.', 1)[0] == b
    return False


def _primera_parte(expresion):
    return Func(expresion, Value('.'), Value(1), function='split_part', output_field=CharField())


class NombresDeUrls:
    """Los nombres de máquina de las URLs, para buscarlos de una vez en una columna (busca) y saber después de qué
    URLs es cada nombre encontrado (de)."""

    def __init__(self, nombres):
        self.exactos = set(nombres)
        self.cortos = sorted(n for n in nombres if '.' not in n)
        # los nombres largos por su primera parte: los de una URL que va al largo de un nombre corto
        self.por_primera = defaultdict(set)
        for n in nombres:
            if '.' in n:
                self.por_primera[n.split('.', 1)[0]].add(n)
        self.formas = sorted(self.exactos | set(self.por_primera))

    def busca(self, consulta, columna):
        """Las filas cuya columna es el mismo nombre que el de alguna URL (mismo_nombre), sin mayúsculas."""
        return (consulta.annotate(_nombre=Lower(columna), _corto=_primera_parte(Lower(columna)))
                .filter(Q(_nombre__in=self.formas) | Q(_corto__in=self.cortos)))

    def de(self, nombre):
        """Los nombres de las URLs que son ese (mismo_nombre)."""
        from certificados.models import nombre_para_comparar
        nombre = nombre_para_comparar(nombre)
        if not nombre:
            return set()
        salida = {nombre} & self.exactos
        if '.' in nombre:
            corto = nombre.split('.', 1)[0]
            if corto in self.exactos:
                salida.add(corto)
        else:
            salida |= self.por_primera.get(nombre, set())
        return salida


def sitios_de(nombres):
    """
    {nombre: {('maquina', id) o ('ip', id de la IP)}} de esos nombres de máquina (en minúsculas, como los de las URLs):
    las máquinas que lo tienen (el nombre DNS de una de sus IPs o el suyo, mismo_nombre) o, si es el nombre DNS de una
    IP sin máquina, esa IP. El que no es de ninguna no sale. Dos consultas como mucho, con cualquier número de nombres.
    """
    from maquinas.models import Maquina
    from red.models import DireccionIP
    nombres = NombresDeUrls(list(nombres))
    destinos = defaultdict(set)
    if nombres.exactos:
        for pk, maquina, nombre in nombres.busca(DireccionIP.objects.all(), 'nombre_dns').values_list(
                'pk', 'maquina_id', 'nombre_dns'):
            for h in nombres.de(nombre):
                destinos[h].add(('maquina', maquina) if maquina is not None else ('ip', pk))
        for pk, nombre in nombres.busca(Maquina.objects.all(), 'nombre').values_list('pk', 'nombre'):
            for h in nombres.de(nombre):
                destinos[h].add(('maquina', pk))
    return dict(destinos)


def indice(peticion=None):
    """
    Adónde van las URLs de acceso de las aplicaciones: {('ip', id de la IP) o ('maquina', id) o ('nombre', nombre):
    {puerto: {ids de las aplicaciones}}}. Una URL a una IP va a esa IP; una a un nombre, a la máquina que lo tiene (el
    nombre DNS de una de sus IPs o el suyo) o, si es el de una IP sin máquina, a esa IP, y también a ese nombre (el de
    las webs leídas por un nombre). De cada nombre, además, ('sitios', nombre): frozenset de esas máquinas e IPs
    (sitios_de; vacío si no es de ninguna), para saber si es de la máquina de una leída por un nombre. Como mucho
    cuatro consultas, con cualquier número de aplicaciones. Con la petición, se calcula una vez por petición (la lista
    lo pide al filtrar y al pintar).
    """
    if peticion is not None and hasattr(peticion, '_indice_de_las_urls'):
        return peticion._indice_de_las_urls
    from aplicaciones.models import Aplicacion
    from certificados.models import como_ip
    from red.models import DireccionIP
    por_host = defaultdict(lambda: defaultdict(set))
    for pk, url in Aplicacion.objects.exclude(url='').values_list('pk', 'url'):
        host, puertos = de_la_url(url)
        for puerto in puertos:
            por_host[host][puerto].add(pk)
    destinos = defaultdict(set)         # host de las URLs -> {('ip', id) o ('maquina', id)}
    ips = {como_ip(h): h for h in por_host if como_ip(h) is not None}
    if ips:
        condicion = Q()
        for h in ips.values():
            condicion |= Q(direccion__host_es=h)
        for pk, direccion in DireccionIP.objects.filter(condicion).values_list('pk', 'direccion'):
            if direccion.ip in ips:
                destinos[ips[direccion.ip]].add(('ip', pk))
    nombres = [h for h in por_host if como_ip(h) is None]
    de_los_nombres = sitios_de(nombres)
    for h, sitios in de_los_nombres.items():
        destinos[h] |= sitios
    resultado = defaultdict(lambda: defaultdict(set))
    for host, sitios in destinos.items():
        for sitio in sitios:
            for puerto, aplicaciones in por_host[host].items():
                resultado[sitio][puerto] |= aplicaciones
    resultado = {sitio: dict(puertos) for sitio, puertos in resultado.items()}
    for host in nombres:
        resultado[('nombre', host)] = dict(por_host[host])
        resultado[('sitios', host)] = frozenset(de_los_nombres.get(host, ()))
    if peticion is not None:
        peticion._indice_de_las_urls = resultado
    return resultado


# ------------------------------------------------------------------------------------------ en el inventario
def puerto_final(web):
    """El puerto de la URL de la última respuesta (la de su IP, tras las redirecciones que se siguen); None sin URL."""
    try:
        partes = urlsplit(web.url)
        return partes.port or DE_SIEMPRE.get(partes.scheme.lower())
    except ValueError:
        return None


def _puerto_final():
    """puerto_final(), en la consulta: el puerto escrito en la URL o, sin él, el del esquema."""
    escrito = Func(F('url'), Value(_PUERTO_EN_LA_URL), function='substring', output_field=CharField())
    return Coalesce(Cast(escrito, IntegerField()),
                    Case(When(url__startswith='https://', then=Value(443)), When(url__startswith='http://', then=Value(80)),
                         default=Value(None), output_field=IntegerField()))


def a_su_maquina(webs):
    """
    {pk: puerto} de las de esas webs que redirigen a su misma máquina: adónde redirige (redirige_a, lo que el escáner
    no ha seguido) va a su IP o a uno de los nombres de la máquina de su IP (el nombre DNS de una de sus IPs o el de la
    máquina; una IP sin máquina, su nombre DNS; la leída por un nombre, también ese; mismo_nombre). El puerto, el de esa
    URL (sin él, 80 en http y 443 en https). Las webs llevan su puerto con su IP (select_related). Como mucho una
    consulta para todas.
    """
    from certificados.models import como_ip, nombre_para_comparar
    from red.models import DireccionIP
    destinos = []           # (web, host de adónde redirige, su puerto)
    for w in webs:
        host, puertos = de_la_url(w.redirige_a) if w.redirige_a else ('', ())
        if host and len(puertos) == 1:
            destinos.append((w, host, puertos[0]))
    maquinas = {w.puerto.ip.maquina_id for w, host, _ in destinos if como_ip(host) is None} - {None}
    nombres = defaultdict(set)          # máquina -> sus nombres
    if maquinas:
        for maquina, nombre_dns, nombre in DireccionIP.objects.filter(maquina_id__in=maquinas).values_list(
                'maquina_id', 'nombre_dns', 'maquina__nombre'):
            nombres[maquina] |= {nombre_para_comparar(nombre_dns), nombre_para_comparar(nombre)}
    salida = {}
    for w, host, puerto in destinos:
        ip = w.puerto.ip
        if como_ip(host) is not None:
            suya = como_ip(host) == ip.direccion.ip
        else:
            suyos = nombres[ip.maquina_id] if ip.maquina_id is not None else {nombre_de_la_ip(ip)}
            suya = any(n and mismo_nombre(host, n) for n in suyos | {w.host})
        if suya:
            salida[w.pk] = puerto
    return salida


def _puerto_redirige(consulta):
    """a_su_maquina, en la consulta: el puerto de adónde redirige si es su misma máquina (None si no). Se calcula
    antes, con las de la consulta que redirigen: dos consultas como mucho, con cualquier número de filas."""
    webs = consulta.exclude(redirige_a='').select_related('puerto__ip').prefetch_related(None).order_by()
    por_puerto = defaultdict(list)
    for pk, puerto in a_su_maquina(webs).items():
        por_puerto[puerto].append(pk)
    if not por_puerto:
        return Value(None, output_field=IntegerField())
    return Case(*(When(pk__in=sorted(pks), then=Value(puerto)) for puerto, pks in sorted(por_puerto.items())),
                default=Value(None), output_field=IntegerField())


def _de_las_urls(indice_urls):
    """La condición de las pedidas a la IP a las que va la URL de acceso de alguna aplicación (None si a ninguna), por
    su IP o su máquina y por puertos: unas pocas condiciones aunque las aplicaciones sean muchas. (Las leídas por un
    nombre, en _calculadas.)"""
    por_puerto = defaultdict(lambda: {'ip': set(), 'maquina': set()})
    for (que, pk), puertos in indice_urls.items():
        if que in ('ip', 'maquina'):
            for puerto in puertos:
                por_puerto[puerto][que].add(pk)
    condicion = None
    for puerto, sitios in sorted(por_puerto.items()):
        donde = Q()
        if sitios['ip']:
            donde |= Q(host='', puerto__ip_id__in=sorted(sitios['ip']))
        if sitios['maquina']:
            donde |= Q(host='', puerto__ip__maquina_id__in=sorted(sitios['maquina']))
        c = (Q(puerto__puerto=puerto) | Q(_puerto_final=puerto) | Q(_puerto_redirige=puerto)) & donde
        condicion = c if condicion is None else condicion | c
    return condicion


def _calculadas(consulta, indice_urls):
    """{pk: en el inventario} de las de la consulta que se calculan en Python (_casan), no en la consulta: las leídas
    por un nombre (hay que saber de qué máquina es cada nombre) y las de la IP de un puerto con alguna de esas (sin las
    aplicaciones de ellas, ajenas). Una consulta, y las de _casan si hay alguna, con cualquier número de filas."""
    hay_por_nombre = WebEncontrada.objects.filter(puerto_id=OuterRef('puerto_id')).exclude(host='')
    webs = (consulta.filter(~Q(host='') | Exists(hay_por_nombre)).select_related('puerto__ip__maquina')
            .prefetch_related(None).order_by())
    return {pk: bool(suyas) for pk, suyas in _casan(webs, indice_urls).items()}


def con_situacion(consulta, indice_urls=None):
    """Las webs con en_inventario (True o False: ver el principio), calculado en la misma consulta (las de _calculadas,
    antes, por su pk). Solo dice algo de las nuevas que han respondido como web (las demás, False: su situación es su
    estado), y solo esas se leen antes (las de _calculadas y a_su_maquina): con una consulta ya filtrada, solo las que
    quedan. Para unas pocas filas ya leídas (las que se enseñan), pon_situacion."""
    from aplicaciones.models import Despliegue
    if indice_urls is None:
        indice_urls = indice()
    importan = consulta.filter(_NUEVA_CON_WEB)
    calculadas = _calculadas(importan, indice_urls)
    consulta = consulta.annotate(_puerto_final=_puerto_final(), _puerto_redirige=_puerto_redirige(importan))
    despliegue = Despliegue.objects.filter(Q(puerto=OuterRef('puerto__puerto')) | Q(puerto=OuterRef('_puerto_final'))
                                           | Q(puerto=OuterRef('_puerto_redirige')),
                                           maquina_id=OuterRef('puerto__ip__maquina_id'))
    # el despliegue y el puerto abierto, solo de la pedida a la IP: no dicen cuál de las webs del puerto es
    condicion = Q(host='') & (Q(Exists(despliegue)) | Q(puerto__aplicacion__isnull=False))
    urls = _de_las_urls(indice_urls)
    if urls is not None:
        condicion |= urls
    casos = [When(pk__in=sorted(pk for pk, en in calculadas.items() if en is valor), then=Value(valor))
             for valor in (True, False) if valor in calculadas.values()]
    return consulta.annotate(en_inventario=Case(*casos, When(condicion, then=Value(True)), default=Value(False),
                                                output_field=models.BooleanField()))


_NUEVA_CON_WEB = Q(estado=EstadoWeb.NUEVA) & ~Q(esquema='')
CONDICIONES = {
    Situacion.POR_REVISAR: _NUEVA_CON_WEB & Q(en_inventario=False),
    Situacion.EN_EL_INVENTARIO: _NUEVA_CON_WEB & Q(en_inventario=True),
    Situacion.SIN_WEB: Q(estado=EstadoWeb.NUEVA, esquema=''),
    Situacion.DADA_DE_ALTA: Q(estado=EstadoWeb.DADA_DE_ALTA),
    Situacion.DESCARTADA: Q(estado=EstadoWeb.DESCARTADA),
}


def filtra(consulta, situaciones, indice_urls=None):
    """Las webs de alguna de esas situaciones (Situacion); sin ninguna, todas."""
    situaciones = [s for s in situaciones if s in CONDICIONES]
    if not situaciones:
        return consulta
    if {Situacion.POR_REVISAR, Situacion.EN_EL_INVENTARIO} & set(situaciones):
        consulta = con_situacion(consulta, indice_urls)
    condicion = Q()
    for s in situaciones:
        condicion |= CONDICIONES[s]
    return consulta.filter(condicion)


def por_revisar(peticion=None):
    """Las que hay que revisar (la lista sin filtros y la línea de Inicio)."""
    return filtra(WebEncontrada.objects.all(), [Situacion.POR_REVISAR], indice(peticion))


def pon_situacion(webs, indice_urls=None):
    """A cada una de esas webs (ya leídas, con su puerto y su IP: select_related) le pone su en_inventario, como
    con_situacion, en Python (en_el_inventario): para las pocas que se enseñan (el buscador de arriba), sin
    calcularlo de ninguna otra. Unas pocas consultas, ninguna sin webs."""
    webs = list(webs)
    if not webs:
        return webs
    casan = _casan(webs, indice() if indice_urls is None else indice_urls)
    for w in webs:
        w.en_inventario = bool(casan.get(w.pk))
    return webs


def situacion(web, en_inventario):
    """La situación de una web (Situacion), con lo que da en_el_inventario de ella."""
    if web.estado != EstadoWeb.NUEVA:
        return Situacion(web.estado)
    if not web.esquema:
        return Situacion.SIN_WEB
    return Situacion.EN_EL_INVENTARIO if en_inventario else Situacion.POR_REVISAR


def _por_su_nombre(webs, puertos, indice_urls):
    """
    ({pk de cada una de esas leídas por un nombre: {aplicación: 'su URL de acceso'}}, {pk: {aplicaciones sin
    desplegar}}): las aplicaciones cuya URL va a su nombre y a uno de sus puertos (puertos: {pk: puertos}) y que el
    inventario pone en su máquina (ver el principio): desplegadas en ella o, el nombre de su URL, uno de los de su
    máquina o de su IP (sitios de indice). Y aparte, para decir por qué no casan (sin_desplegar), las que van a ese
    mismo nombre (no a uno corto por el largo) pero no son de su máquina. Una consulta como mucho (los despliegues de
    esas aplicaciones en esas máquinas), con cualquier número.
    """
    from aplicaciones.models import Despliegue
    from certificados.models import nombre_para_comparar
    urls_por_nombre = NombresDeUrls([h for que, h in indice_urls if que == 'nombre'])
    candidatas = {}         # pk -> [(aplicación, nombre de su URL, ¿el mismo?)]
    for w in webs:
        nombre = nombre_para_comparar(w.host)
        candidatas[w.pk] = [(a, h, h == nombre) for h in sorted(urls_por_nombre.de(nombre))
                            for puerto in sorted(puertos[w.pk])
                            for a in sorted(indice_urls.get(('nombre', h), {}).get(puerto, ()))]
    aplicaciones = {a for lista in candidatas.values() for a, _, _ in lista}
    maquinas = {w.puerto.ip.maquina_id for w in webs} - {None}
    desplegadas = set()         # (aplicación, máquina)
    if aplicaciones and maquinas:
        desplegadas = set(Despliegue.objects.filter(aplicacion_id__in=aplicaciones, maquina_id__in=maquinas)
                          .values_list('aplicacion_id', 'maquina_id'))
    casan, sin_desplegar = {}, {}
    for w in webs:
        ip = w.puerto.ip
        suyos = {('ip', ip.pk)} | ({('maquina', ip.maquina_id)} if ip.maquina_id is not None else set())
        suyas, faltan = {}, set()
        for a, h, mismo in candidatas[w.pk]:
            if (a, ip.maquina_id) in desplegadas or indice_urls.get(('sitios', h), frozenset()) & suyos:
                suyas.setdefault(a, 'su URL de acceso')
            elif mismo:
                faltan.add(a)
        casan[w.pk], sin_desplegar[w.pk] = suyas, faltan - set(suyas)
    return casan, sin_desplegar


def _adonde_va(w):
    """{(nombre, puerto)} adonde manda una web: adónde redirige y la URL de su última respuesta, si van a un nombre (no
    a una IP) y a un puerto que se sabe."""
    from certificados.models import como_ip
    salida = set()
    for url in (w.redirige_a, w.url):
        host, puertos = de_la_url(url) if url else ('', ())
        if host and como_ip(host) is None and len(puertos) == 1:
            salida.add((host, puertos[0]))
    return salida


def _casan(webs, indice_urls, sin_desplegar=None):
    """{pk de cada una de esas webs: {id de la aplicación: por qué}}: lo de en_el_inventario, sin leer las aplicaciones.
    De las pedidas a la IP, lee también las leídas por un nombre de sus puertos (aunque no sean de esas webs): sus
    aplicaciones son ajenas, salvo las de la leída por el nombre al que manda la de la IP, con las que también casa.
    sin_desplegar: un dict en el que poner, de las leídas por un nombre, las aplicaciones que van a su nombre pero no
    están desplegadas en su máquina (_por_su_nombre). Unas pocas consultas para todas."""
    from aplicaciones.models import Despliegue
    from certificados.models import nombre_para_comparar
    webs = list(webs)
    if not webs:
        return {}
    de_la_ip = {w.puerto_id for w in webs if not w.host}
    vistas = {w.pk for w in webs}
    hermanas = []           # las leídas por un nombre de esos puertos que no son de esas webs
    if de_la_ip:
        hermanas = [w for w in WebEncontrada.objects.filter(puerto_id__in=de_la_ip).exclude(host='')
                    .select_related('puerto__ip__maquina') if w.pk not in vistas]
    todas = webs + hermanas
    redirigen = a_su_maquina(todas)
    puertos = {w.pk: {w.puerto.puerto, puerto_final(w), redirigen.get(w.pk)} - {None} for w in todas}
    por_web, faltan = _por_su_nombre([w for w in todas if w.host], puertos, indice_urls)
    if sin_desplegar is not None:
        sin_desplegar.update({w.pk: faltan[w.pk] for w in webs if w.host})
    por_nombre = defaultdict(list)          # puerto -> las leídas por un nombre en él
    for w in todas:
        if w.host:
            por_nombre[w.puerto_id].append(w)
    maquinas = {w.puerto.ip.maquina_id for w in webs if not w.host} - {None}
    desplegadas = defaultdict(set)          # (máquina, puerto) -> {aplicaciones}
    if maquinas:
        for maquina, puerto, aplicacion in (Despliegue.objects.filter(
                maquina_id__in=maquinas, puerto__in={p for w in webs for p in puertos[w.pk]})
                .values_list('maquina_id', 'puerto', 'aplicacion_id')):
            desplegadas[(maquina, puerto)].add(aplicacion)
    for w in webs:
        if w.host:
            continue
        ip = w.puerto.ip
        suyas = {}
        for puerto in sorted(puertos[w.pk]):
            for a in sorted(desplegadas.get((ip.maquina_id, puerto), ())):
                suyas.setdefault(a, f'su despliegue en «{ip.maquina}»')
        if w.puerto.aplicacion_id:
            suyas.setdefault(w.puerto.aplicacion_id, 'su puerto abierto')
        for sitio in (('ip', ip.pk), ('maquina', ip.maquina_id)):
            for puerto in sorted(puertos[w.pk]):
                for a in sorted(indice_urls.get(sitio, {}).get(puerto, ())):
                    suyas.setdefault(a, 'su URL de acceso')
        # las leídas por un nombre de su puerto: la del nombre al que manda es la suya; las demás, otras webs
        va_a = _adonde_va(w)
        propias, ajenas = set(), set()
        for otra in sorted(por_nombre[w.puerto_id], key=lambda o: o.pk):
            nombre = nombre_para_comparar(otra.host)
            if any(p in puertos[otra.pk] and mismo_nombre(h, nombre) for h, p in va_a):
                propias |= set(por_web[otra.pk])
            else:
                ajenas |= set(por_web[otra.pk]) | ({otra.aplicacion_id} if otra.aplicacion_id else set())
        for a in sorted(propias):
            suyas.setdefault(a, 'redirige a su URL de acceso')
        por_web[w.pk] = {a: por_que for a, por_que in suyas.items() if a in propias or a not in ajenas}
    return {w.pk: por_web[w.pk] for w in webs}


def en_el_inventario(webs, indice_urls=None):
    """
    {pk de cada una de esas webs: [(aplicación, por qué)]}: las aplicaciones del inventario con las que casa (ver el
    principio), cada una una vez y por nombre; por qué: «su despliegue en «srv-web»», «su URL de acceso», «su puerto
    abierto» o «redirige a su URL de acceso» (la leída por un nombre, solo «su URL de acceso»). Las webs llevan su
    puerto con su IP (select_related). Unas pocas consultas para todas.
    """
    from aplicaciones.models import Aplicacion
    webs = list(webs)
    if not webs:
        return {}
    if indice_urls is None:
        indice_urls = indice()
    por_web = _casan(webs, indice_urls)
    todas = {a for suyas in por_web.values() for a in suyas}
    aplicaciones = Aplicacion.objects.in_bulk(todas) if todas else {}
    return {pk: sorted(((aplicaciones[a], por_que) for a, por_que in suyas.items() if a in aplicaciones),
                       key=lambda x: (x[0].nombre.lower(), x[0].pk))
            for pk, suyas in por_web.items()}


def sin_desplegar(web, indice_urls=None):
    """De una leída por un nombre, las aplicaciones (por nombre) cuya URL de acceso va a ese nombre y a uno de sus
    puertos pero que no casan con ella porque no están desplegadas en su máquina (ver el principio): si es esa web
    (la sirve esta máquina, como un proxy inverso), le falta su despliegue en ella. [] de la de la IP."""
    from aplicaciones.models import Aplicacion
    if not web.host:
        return []
    faltan = {}
    _casan([web], indice() if indice_urls is None else indice_urls, faltan)
    return list(Aplicacion.objects.filter(pk__in=faltan.get(web.pk, ())).order_by(Lower('nombre'), 'pk'))


def insignia(web):
    """La situación de una web como en la lista (su nombre, del color de COLORES), con el en_inventario que le pone
    con_situacion: la del buscador de arriba."""
    s = situacion(web, web.en_inventario)
    return format_html('<span class="badge bg-{}-lt">{}</span>', COLORES[s], s.label)


# --------------------------------------------------------------------------------------------- el alta
def nombre_de_la_ip(ip):
    """El nombre DNS de la IP en minúsculas, si es un nombre de máquina ('' si no)."""
    from aplicaciones.models import NOMBRE_DE_MAQUINA
    from certificados.models import nombre_para_comparar
    nombre = nombre_para_comparar(ip.nombre_dns)
    return nombre if NOMBRE_DE_MAQUINA.fullmatch(nombre) else ''


def _host(host, puerto, esquema):
    """host[:puerto], sin el puerto si es el de siempre del esquema (la IPv6, entre corchetes)."""
    host = f'[{host}]' if ':' in host else host
    return host if puerto == DE_SIEMPRE.get(esquema) else f'{host}:{puerto}'


def url_propuesta(web):
    """La URL de acceso que propone el alta: adónde redirige, si es a su misma máquina (a_su_maquina); si no, la de la
    web. Si va a su IP, con el nombre con el que se ha leído la web en vez de la IP o, si es la de la IP, con el nombre
    DNS de la IP, si lo tiene."""
    from certificados.models import como_ip
    url = web.redirige_a if web.pk in a_su_maquina([web]) else web.url
    nombre = web.host or nombre_de_la_ip(web.puerto.ip)
    if not (nombre and url):
        return url
    try:
        partes = urlsplit(url)
        esquema = partes.scheme.lower()
        puerto = partes.port or DE_SIEMPRE[esquema]
    except (KeyError, ValueError):
        return url
    if como_ip(partes.hostname or '') != web.puerto.ip.direccion.ip:          # ya va a un nombre
        return url
    return f'{esquema}://{_host(nombre, puerto, esquema)}{partes.path or "/"}'


def host_de(web):
    """Cómo se llama la web si no tiene título: el nombre con el que se ha leído o, la de la IP, el nombre DNS de su IP
    (o la IP), con el puerto si no es el de siempre."""
    nombre = web.host or nombre_de_la_ip(web.puerto.ip) or web.ip_texto
    return _host(nombre, web.numero, web.esquema or 'http')


def iniciales_del_alta(web):
    """Con qué sale relleno el formulario de la aplicación nueva: el nombre (el título de la página o, sin él,
    host_de; si ya hay una aplicación que se llama así, con su host detrás), su URL de acceso (url_propuesta) y, si la
    IP es de una máquina, su despliegue en ella: en Producción, de «Frontal web» y en el puerto de la aplicación
    (puerto_del_despliegue)."""
    from aplicaciones.models import Aplicacion, Entorno
    largo = Aplicacion._meta.get_field('nombre').max_length
    host = host_de(web)
    nombre = (web.titulo or host)[:largo].strip()
    if Aplicacion.objects.filter(nombre__iexact=nombre).exists() and nombre != host:
        detras = f' ({host})'
        nombre = f'{nombre[:largo - len(detras)].strip()}{detras}'
    datos = {'nombre': nombre, 'url': url_propuesta(web)}
    if web.maquina is not None:
        datos.update(entorno=Entorno.PRODUCCION, funcion=FUNCION, puerto=puerto_del_despliegue(web))
    return datos


def puerto_del_despliegue(web):
    """El de la aplicación, el de la URL que propone el alta: el de adónde redirige, si es a su misma máquina
    (a_su_maquina); si no, el de la URL de su última respuesta (el escáner ha seguido la redirección a otro puerto de
    su IP: de http a https) o, sin ella, el de la web."""
    return a_su_maquina([web]).get(web.pk) or puerto_final(web) or web.numero


# ------------------------------------------------------------------------------------------------ la revisión
def se_da_de_alta(web):
    """¿Se puede dar de alta? Una nueva o una descartada que ha respondido como web alguna vez."""
    return web.estado in SE_DAN_DE_ALTA and bool(web.esquema)


def no_se_da_de_alta(web):
    """El texto de por qué no se puede dar de alta."""
    if web.estado not in SE_DAN_DE_ALTA:
        return f'«{web}» ya está {web.get_estado_display().lower()}: no hay nada que dar de alta.'
    return f'«{web}» nunca ha respondido como web: no hay nada que dar de alta.'


def se_descarta(web):
    """¿Se puede descartar? Una nueva que ha respondido como web alguna vez: una «Sin web» no tiene nada que revisar
    (ni que dar de alta: se_da_de_alta)."""
    return web.estado == EstadoWeb.NUEVA and bool(web.esquema)


def _bloquea(web):
    """La vuelve a leer, bloqueada hasta el final de la transacción (que no la revisen dos a la vez)."""
    return (WebEncontrada.objects.select_for_update(of=('self',)).select_related('puerto__ip__maquina')
            .get(pk=web.pk))


def _marca(web, estado, usuario, aplicacion=None, despliegue=None):
    web.estado, web.aplicacion, web.despliegue = estado, aplicacion, despliegue
    web.revisada_por, web.revisada = usuario, timezone.now()
    web.save(update_fields=['estado', 'aplicacion', 'despliegue', 'revisada_por', 'revisada', 'modificado'])


def da_de_alta(web, formulario, usuario):
    """La aplicación del formulario de alta (formularios.AltaWebFormulario, ya validado) y, si la IP de la web es de una
    máquina, su despliegue en ella con el entorno, la función y el puerto del formulario; la web queda dada de alta con
    ellos. Todo o nada. Devuelve (aplicación, despliegue o None). NoSePuede si ya no se puede dar de alta."""
    from aplicaciones.models import Despliegue, Entorno
    motivo = f'Dada de alta desde «Apps encontradas» ({web.donde})'
    with transaction.atomic(), pghistory.context(motivo=motivo):
        web = _bloquea(web)
        if not se_da_de_alta(web):
            raise NoSePuede(no_se_da_de_alta(web))
        try:
            with transaction.atomic():
                aplicacion = formulario.save()
        except IntegrityError:          # otra con ese nombre, creada mientras se rellenaba el formulario
            raise NoSePuede('Ya hay una aplicación con ese nombre (aunque cambien las mayúsculas).') from None
        despliegue = None
        if web.maquina is not None:
            datos = formulario.cleaned_data
            despliegue = Despliegue(aplicacion=aplicacion, maquina=web.maquina,
                                    entorno=datos.get('entorno') or Entorno.PRODUCCION,
                                    funcion=datos.get('funcion') or '',
                                    puerto=datos.get('puerto') or puerto_del_despliegue(web))
            try:
                despliegue.full_clean()
            except ValidationError as e:
                raise NoSePuede(f'Su despliegue no se puede guardar: {" ".join(e.messages)}') from None
            despliegue.save()
        _marca(web, EstadoWeb.DADA_DE_ALTA, usuario, aplicacion, despliegue)
    return aplicacion, despliegue


def descarta(web, usuario, motivo='Descartada en «Apps encontradas»'):
    """La descarta: no es una aplicación (o no interesa). Sigue en la lista, con «Estado: Descartada». NoSePuede si no
    se puede (se_descarta)."""
    with transaction.atomic(), pghistory.context(motivo=motivo):
        web = _bloquea(web)
        if web.estado != EstadoWeb.NUEVA:
            raise NoSePuede(f'«{web}» ya está {web.get_estado_display().lower()}: solo se descarta una nueva.')
        if not se_descarta(web):
            raise NoSePuede(f'«{web}» nunca ha respondido como web: no hay nada que descartar.')
        _marca(web, EstadoWeb.DESCARTADA, usuario)
    return web


def vuelve_a_mostrar(web, usuario):
    """Una descartada vuelve a la lista de las nuevas, sin su revisión (el historial la guarda). NoSePuede si no está
    descartada."""
    with transaction.atomic(), pghistory.context(motivo='Vuelve a mostrarse en «Apps encontradas»'):
        web = _bloquea(web)
        if web.estado != EstadoWeb.DESCARTADA:
            raise NoSePuede(f'«{web}» no está descartada: no hay nada que deshacer.')
        web.estado, web.revisada_por, web.revisada = EstadoWeb.NUEVA, None, None
        web.save(update_fields=['estado', 'revisada_por', 'revisada', 'modificado'])
    return web
