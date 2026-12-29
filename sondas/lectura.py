"""
Lo que lee la sonda (manage.py sonda), sin base de datos: las mismas funciones del escáner del central, con lo que le
dice su configuración (sondas/configuracion.py) en vez de las filas de la base. Devuelve el informe (un dict:
sondas/esquema.py), que el central apunta con su mismo código (sondas/aplica.py).

- barrido(): cada segmento, como el paso 2 de escaner/motor.py (lee_red: ARP o, si no contesta nadie, ping) y el
  complemento de las registradas que no han contestado (completa_con y sondea). El central decide después si la pasada
  es buena (los equipos fijos) y qué cambia.
- puertos(): los puertos abiertos y el DNS inverso de sus IPs (escaner/sondas.py), y los certificados y las webs de
  esos puertos, primero a la IP y después por sus nombres, elegidos como los elige el central
  (escaner/certificados.py y webs.py: elige_por_nombre). Lo que el central pida y la sonda no haya leído (porque algo ha
  cambiado entre la configuración y el informe) se queda sin apuntar hasta el siguiente.

IDENTIFICA: lo que identifica el servicio de cada puerto abierto, si lo hay (una función sin base de datos,
identifica(ip, puerto) → un dict o None, como la que se está preparando para el escáner). Sin ella, el informe no
lleva «identificaciones».
"""
import base64
import ipaddress
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.utils import timezone

from escaner import certificados, motor, nombres, webs
from escaner import sondas as red_local
from escaner.puertos import SERVICIOS

from . import esquema
from .cliente import version

IDENTIFICA = None


class Reloj:
    """La hora del central: la de su configuración más lo que ha pasado desde entonces (el reloj de la sonda puede ir
    a otra hora; esta no)."""

    def __init__(self, config):
        try:
            self.base = datetime.fromisoformat(config['ahora'])
        except (KeyError, TypeError, ValueError):
            self.base = timezone.now()
        self.desde = time.monotonic()

    def ahora(self):
        return self.base + timedelta(seconds=time.monotonic() - self.desde)


def _iso():
    return timezone.now().isoformat(timespec='seconds')


def _informe(tipo, empezado, contenido):
    return {'formato': esquema.FORMATO, 'tipo': tipo, 'version': version(), 'empezado': empezado, 'acabado': _iso(),
            tipo: contenido}


# ---------------------------------------------------------------------------------------------- el barrido
def barrido(config, salida=print):
    """El informe de un barrido de los segmentos de la configuración."""
    empezado = _iso()
    tarjetas = red_local.interfaces()
    segmentos = []
    for s in config.get('segmentos', []):
        red = ipaddress.ip_network(s['red'])
        excluidas = set(s.get('excluidas', []))
        error, metodo, res, complemento = '', 'ping', {}, {}
        try:
            metodo, res = motor.lee_red(red, tarjetas, excluidas)
            con_ping = motor.completa_con(metodo, red, tarjetas)
            if con_ping is not None:
                callados = [ip for ip in s.get('registradas', []) if ip not in res]
                complemento = motor.sondea(callados, excluidas, con_ping)
        except Exception as e:  # noqa: BLE001  como en el central: un fallo del barrido es una pasada mala
            error = (str(e) or type(e).__name__)[:200]
            res, complemento = {}, {}
        salida(f'  {red}: {metodo}, {len(res)} responden' + (f', {len(complemento)} más con ping o puertos'
                                                            if complemento else '') + (f' (error: {error})' if error else ''))
        segmentos.append({
            'red': str(red), 'metodo': metodo, 'error': error,
            'vistos': [{'ip': ip, 'metodo': v['metodo'],
                        'macs': [{'mac': mac, 'fabricante': (fab or '')[:esquema.LARGO_FABRICANTE]}
                                 for mac, fab in v['macs'].items()][:esquema.MACS]}
                       for ip, v in sorted(res.items(), key=lambda x: ipaddress.ip_address(x[0]))],
            'complemento': [{'ip': ip, 'metodo': v['metodo']}
                            for ip, v in sorted(complemento.items(), key=lambda x: ipaddress.ip_address(x[0]))],
        })
    return _informe('barrido', empezado, {
        'tarjetas': [{'interfaz': i, 'ip': ip, 'red': str(r), 'mac': mac or ''} for i, ip, r, mac in tarjetas],
        'segmentos': segmentos})


# ---------------------------------------------------------------------------------------------- los puertos
@dataclass
class _IP:
    """Lo que el central sabe de una IP (su configuración), como lo leen certificados y webs: pk es la propia IP."""
    pk: str
    nombres: list = field(default_factory=list)
    preferidos: dict = field(default_factory=dict)
    tls: frozenset = frozenset()
    puertos: dict = field(default_factory=dict)        # número -> su dict de la configuración


@dataclass
class _Puerto:
    """Un PuertoAbierto, como lo lee webs.Objetivo: pk = (IP, número), ip = su _IP."""
    pk: tuple
    ip: _IP


@dataclass
class _Fila:
    """Una WebEncontrada, como la leen webs.toca y elige_por_nombre."""
    leida: datetime | None
    error: str
    estado: str


class _Conocidos:
    """Los nombres del inventario de cada IP, como nombres.Conocidos, de la configuración."""

    @staticmethod
    def de(o):
        return list(o.nombres)

    @staticmethod
    def del_puerto(o, puerto):
        return list(o.preferidos.get(str(puerto), ()))


def _ips(config):
    salida = {}
    for x in config.get('ips', []):
        salida[x['ip']] = _IP(pk=x['ip'], nombres=list(x.get('nombres', [])), preferidos=dict(x.get('preferidos', {})),
                              tls=frozenset(x.get('tls', [])), puertos={p['puerto']: p for p in x.get('puertos', [])})
    return salida


def _servicio(o, numero):
    """El servicio de un puerto, como queda en el central al apuntar el escaneo (el que tenía o el de su número)."""
    p = o.puertos.get(numero)
    return ((p or {}).get('servicio') or SERVICIOS.get(numero, '')).strip().lower()


def _fecha(texto):
    try:
        return datetime.fromisoformat(texto) if texto else None
    except (TypeError, ValueError):
        return None


def lee_certificados(ips, abiertos):
    """[(ip, puerto, nombre, DER o None)] de los puertos TLS abiertos: como certificados.lee, sin apuntar nada."""
    objetivos = sorted({(ip, puerto) for ip, o in ips.items() for puerto in abiertos.get(ip, ())
                        if _servicio(o, puerto) in certificados.SERVICIOS_TLS or puerto in certificados.PUERTOS_TLS
                        or puerto in o.tls})
    if not objetivos:
        return []

    def una(t):
        ip, puerto, _, nombre = t
        return red_local.certificado(ip, puerto, nombre=nombre or None, espera=certificados.ESPERA)

    a_la_ip = [(ip, puerto, ips[ip], '') for ip, puerto in objetivos]
    with ThreadPoolExecutor(max_workers=min(certificados.SIMULTANEAS, len(a_la_ip))) as hilos:
        leidas = list(zip(a_la_ip, hilos.map(una, a_la_ip)))
    con_fila, descartadas, de_puerto, probados = {}, {}, {}, {}
    for ip, o in ips.items():
        for numero in abiertos.get(ip, ()):
            de_puerto[(o.pk, numero)] = (ip, numero)
            p = o.puertos.get(numero) or {}
            filas = [f for f in p.get('filas', []) if f.get('host')]
            con_fila[(o.pk, numero)] = [f['host'] for f in filas]
            descartadas[(o.pk, numero)] = [f['host'] for f in filas if f.get('estado') == 'descartada']
            probados[(ip, numero)] = dict((p.get('probados') or {}).get('certificados') or {})
    trabajos, _ = certificados.elige_por_nombre(leidas, certificados.Resultado(), _Conocidos, con_fila, descartadas,
                                                de_puerto, probados)
    leidas += nombres.a_la_vez(trabajos, una, certificados.SIMULTANEAS, ip_de=lambda t: t[0])
    return [(ip, puerto, nombre, der) for (ip, puerto, _, nombre), der in leidas]


def lee_webs(ips, abiertos, ahora):
    """[(ip, puerto, nombre, webs.Lectura)] de los puertos web abiertos: como webs.lee, sin apuntar nada (con la hora
    del central: lo leído hace poco no se relee, como allí)."""
    objetivos = []
    for ip, o in ips.items():
        for numero in abiertos.get(ip, ()):
            servicio = _servicio(o, numero)
            if servicio in webs.SERVICIOS_WEB or numero in webs.PUERTOS_WEB:
                https = servicio in certificados.SERVICIOS_TLS or numero in webs.HTTPS_PRIMERO
                objetivos.append(webs.Objetivo(ip, numero, _Puerto(pk=(ip, numero), ip=o), https))
    por_ip = {}
    for t in objetivos:
        por_ip.setdefault(t.ip, set()).add(t.puerto)
    for t in objetivos:
        t.puertos_web = frozenset(por_ip[t.ip])
    objetivos.sort(key=lambda t: (ipaddress.ip_address(t.ip), t.puerto))
    if not objetivos:
        return []
    ya = {}
    for t in objetivos:
        for f in (t.abierto.ip.puertos.get(t.puerto) or {}).get('filas', []):
            ya[(t.abierto.pk, f.get('host', ''))] = _Fila(_fecha(f.get('leida')), f.get('error', ''), f.get('estado', ''))
    leer = [t for t in objetivos if webs.toca(ya.get((t.abierto.pk, '')), ahora)]

    def una(t):
        return t, webs.lee_una(t.ip, t.puerto, https_primero=t.https, puertos_web=t.puertos_web)

    leidas = []
    if leer:
        with ThreadPoolExecutor(max_workers=min(webs.SIMULTANEAS, len(leer))) as hilos:
            leidas = list(hilos.map(una, leer))
    de_la_ip = {t.abierto.pk: lectura for t, lectura in leidas}
    probados = {t.abierto.pk: dict(((t.abierto.ip.puertos.get(t.puerto) or {}).get('probados') or {}).get('webs')
                                   or {}) for t in objetivos}

    def por_nombre(trabajo):
        t, nombre, https = trabajo
        return webs.lee_una(t.ip, t.puerto, https_primero=https, puertos_web=t.puertos_web, nombre=nombre)

    trabajos, _ = webs.elige_por_nombre(objetivos, de_la_ip, ya, ahora, webs.Resultado(), _Conocidos, probados)
    por_nombres = nombres.a_la_vez(trabajos, por_nombre, webs.SIMULTANEAS, ip_de=lambda trabajo: trabajo[0].ip)
    return ([(t.ip, t.puerto, '', lectura) for t, lectura in leidas]
            + [(t.ip, t.puerto, nombre, lectura) for (t, nombre, _), lectura in por_nombres])


def puertos(config, reloj=None, salida=print):
    """El informe de un escaneo de puertos de las IPs de la configuración."""
    empezado = _iso()
    reloj = reloj or Reloj(config)
    lista = sorted({int(p) for p in config.get('puertos', {}).get('lista', [])})
    ips = _ips(config)
    abiertos = red_local.abiertos({ip: lista for ip in ips}) if ips and lista else {}
    abiertos = {ip: set(p) & set(lista) for ip, p in abiertos.items()}
    nombres_dns = red_local.nombres_dns(list(ips)) if ips else {}
    leidos = lee_certificados(ips, abiertos)
    lecturas = lee_webs(ips, abiertos, reloj.ahora())
    contenido = {
        'lista': lista,
        'ips': [{'ip': ip, 'abiertos': sorted(abiertos.get(ip, ())), 'nombre_dns': (nombres_dns.get(ip) or '')[:253]}
                for ip in ips],
        'certificados': [{'ip': ip, 'puerto': puerto, 'nombre': nombre,
                          'der': base64.b64encode(der).decode() if der and len(der) <= esquema.DER else None}
                         for ip, puerto, nombre, der in leidos],
        'webs': [{'ip': ip, 'puerto': puerto, 'nombre': nombre, 'lectura': esquema.de_lectura(lectura)}
                 for ip, puerto, nombre, lectura in lecturas],
    }
    if IDENTIFICA is not None:
        contenido['identificaciones'] = identifica(abiertos)
    n = sum(len(p) for p in abiertos.values())
    salida(f'  {len(ips)} IPs, {len(lista)} puertos: {n} abiertos, {len(leidos)} lecturas de certificados, '
           f'{len(lecturas)} de webs')
    return _informe('puertos', empezado, contenido)


def identifica(abiertos):
    """Lo que dice IDENTIFICA de cada puerto abierto (lo que falla o no dice nada, no va)."""
    salida = []
    for ip, numeros in sorted(abiertos.items()):
        for numero in sorted(numeros):
            try:
                datos = IDENTIFICA(ip, numero)
            except Exception:  # noqa: BLE001  una identificación que falla no para el informe
                continue
            if isinstance(datos, dict) and datos:
                salida.append({'ip': ip, 'puerto': numero, 'datos': datos})
    return salida
