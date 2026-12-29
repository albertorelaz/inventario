"""
El informe de una sonda: cómo es y cómo se comprueba (lo comprueba la web al recibirlo, sondas/api.py, y otra vez el
descubrimiento al apuntarlo, sondas/aplica.py, con los segmentos de ese momento).

Llega como JSON comprimido con gzip, de MAXIMO_COMPRIMIDO bytes como mucho y MAXIMO_JSON sin comprimir. El JSON, sin
claves repetidas, sin NaN ni infinitos y sin anidar más de lo que pide el formato. Cada valor, de su tipo y dentro de
su tope (textos recortados, sin caracteres de control); una clave que no es del formato, o un valor que no es lo que
tiene que ser, rechaza el informe entero (EsquemaNoValido, con un texto corto que no repite lo recibido). Lo que es del
formato pero no de los segmentos de la sonda (una IP o una red de fuera) no se apunta: se quita y se cuenta
(descartados), y lo dice su estado en la página de la sonda.

    {"formato": 1, "tipo": "barrido" | "puertos", "version": "…", "empezado": "<ISO 8601>", "acabado": "<ISO 8601>",
     "barrido": {                       (en los de tipo barrido)
         "tarjetas": [{"interfaz": "eth0", "ip": "192.0.2.5", "red": "192.0.2.0/24", "mac": "00005E005301"}],
         "segmentos": [{"red": "192.0.2.0/24", "metodo": "arp" | "ping", "error": "",
                        "vistos": [{"ip": "192.0.2.10", "metodo": "ARP" | "Ping" | "Servidor del escáner",
                                    "macs": [{"mac": "00005E005310", "fabricante": "…"}]}],
                        "complemento": [{"ip": "192.0.2.20", "metodo": "Ping" | "Puerto 22"}]}]},
     "puertos": {                       (en los de tipo puertos)
         "lista": [22, 80, 443],        los puertos que se han mirado
         "ips": [{"ip": "192.0.2.10", "abiertos": [22, 443], "nombre_dns": "srv.example.org",
                  "conocidos": [8009]}],    (opcional) los que se le conocían, también mirados
         "certificados": [{"ip": "192.0.2.10", "puerto": 443, "nombre": "", "der": "<base64>" | null}],
         "webs": [{"ip": "192.0.2.10", "puerto": 443, "nombre": "", "lectura": {…los campos de webs.Lectura…}}],
         "identificaciones": [{"ip": "192.0.2.10", "puerto": 443,      (opcional)
                               "datos": {…los campos de escaner/servicios.Identificado…}}]}}

Cada lectura de una web lleva además (opcionales: una sonda de antes no las manda) lo que dice qué es
(escaner/huellas_web.py): el sujeto y el emisor de su certificado, sus pistas (claves cortas: las de huellas_web.MARCAS
que salen en su HTML; el HTML no viaja), su cifrado débil (si solo saludó con TLS de antes) y lo que ha dicho su
gestión remota sin entrar (huellas_web.junta: unos pocos textos con su tope, y de dónde sale cada uno). Lo lee la
sonda (escaner/webs.py, en sus segmentos: el central no se conecta a ellos).

«identificaciones» es lo que la sonda ha identificado en cada puerto abierto (escaner/servicios.py, a los que tocaba),
y el central lo apunta como lo suyo (escaner/identificacion.py). Cada una con los campos de servicios.Identificado y
nada más, cada uno de su tipo y con su tope (los de servicios.py): un riesgo que no es de servicios.RIESGOS o una
huella que no es SHA-256 rechazan el informe, y los textos se limpian otra vez (Identificado.de_dict). Solo de los
puertos que el informe trae abiertos en esa IP (y mirados): las demás, y las repetidas, se quitan y se cuentan.
"""
import base64
import binascii
import gzip
import ipaddress
import json
import re
import zlib

from escaner import huellas_web, saludo_tls, servicios, webs
from escaner import sondas as red_local
from escaner.nombres import LARGO_LEIDO, POR_CERTIFICADO

FORMATO = 1
MAXIMO_COMPRIMIDO = 2 * 1024 * 1024         # bytes del cuerpo (también lo corta el proxy: docker/proxy/nginx.conf)
MAXIMO_JSON = 16 * 1024 * 1024              # y sin comprimir
LARGO_VERSION = 200
LARGO_TEXTO = 200
LARGO_FABRICANTE = 100
# topes de cada lista (más, y se rechaza el informe: no es una sonda que funciona bien)
TARJETAS = 64
SEGMENTOS = 256
VISTOS = 70_000             # por segmento (un /16 entero)
MACS = 16                   # por IP
IPS = 70_000
PUERTOS = 20_000            # como lista_de_puertos (escaner/puertos.py)
LECTURAS = 50_000           # certificados y webs, cada una
DER = 64 * 1024             # bytes de un certificado
ANIDADO = servicios.ANIDADO  # niveles del JSON, como mucho (un informe bueno lleva unos pocos)
IDENTIFICACION = 4096       # bytes del JSON de cada identificación (en UTF-8: la de la sonda, limpia, no pasa de 3.300)
# los textos de una identificación (servicios.Identificado) y su largo, como mucho
TEXTOS_IDENTIFICACION = {'servicio': servicios.LARGO_SERVICIO, 'producto': servicios.LARGO_PRODUCTO,
                         'version': servicios.LARGO_VERSION, 'detalle': servicios.LARGO_DETALLE,
                         'error': servicios.LARGO_ERROR}
SINO_IDENTIFICACION = ('tls', 'http')

_MAC = re.compile(r'[0-9A-F]{12}')
_IPV4 = re.compile(r'[0-9]{1,3}(\.[0-9]{1,3}){3}')
_RED = re.compile(r'[0-9]{1,3}(\.[0-9]{1,3}){3}/[0-9]{1,2}')
_INTERFAZ = re.compile(r'[A-Za-z0-9_.:@-]{1,32}')
_HUELLA = re.compile(r'[0-9A-F]{64}')
_FECHA = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})')
_HUELLA_IDENTIFICACION = re.compile(r'[0-9A-Fa-f]{64}')
_ESQUEMAS = ('', 'http', 'https')
METODOS_RED = ('arp', 'ping')
METODOS_VISTO = ('ARP', 'Ping', 'Servidor del escáner')
METODOS_COMPLEMENTO = ('Ping', *(f'Puerto {p}' for p in red_local.PUERTOS_POR_DEFECTO))


class EsquemaNoValido(ValueError):
    """El informe no es del formato: se rechaza entero. El texto es corto y no repite lo recibido."""


# ------------------------------------------------------------------------------------------------ el cuerpo
def descomprime(cuerpo, comprimido=MAXIMO_COMPRIMIDO, maximo=MAXIMO_JSON):
    """Los bytes del JSON de un cuerpo gzip, con sus topes (comprimido y sin comprimir). EsquemaNoValido si no es gzip
    o pasa de un tope (sin descomprimir más de lo que cabe)."""
    if len(cuerpo) > comprimido:
        raise EsquemaNoValido('el informe pasa del tamaño máximo')
    try:
        d = zlib.decompressobj(wbits=31)            # solo gzip
        datos = d.decompress(cuerpo, maximo + 1)
        if len(datos) > maximo or d.unconsumed_tail:
            raise EsquemaNoValido('el informe, sin comprimir, pasa del tamaño máximo')
        if not d.eof or d.unused_data:
            raise EsquemaNoValido('el informe no es un gzip entero')
    except zlib.error:
        raise EsquemaNoValido('el informe no es gzip') from None
    return datos


def _sin_repetir(pares):
    salida = {}
    for clave, valor in pares:
        if clave in salida:
            raise EsquemaNoValido('el informe repite una clave')
        salida[clave] = valor
    return salida


def _sin_constantes(nombre):
    raise EsquemaNoValido('el informe lleva NaN o infinito')


def lee_json(datos):
    """El JSON de unos bytes (UTF-8): sin claves repetidas, sin NaN ni infinitos y sin anidar de más."""
    try:
        texto = datos.decode('utf-8')
    except UnicodeDecodeError:
        raise EsquemaNoValido('el informe no es UTF-8') from None
    # contado antes de leerlo: con uno muy anidado, json.loads da un RecursionError o lo lee entero según la máquina
    if servicios.anida_de_mas(datos, ANIDADO):
        raise EsquemaNoValido('el informe anida de más')
    try:
        return json.loads(texto, object_pairs_hook=_sin_repetir, parse_constant=_sin_constantes)
    except RecursionError:
        raise EsquemaNoValido('el informe anida de más') from None
    except ValueError as e:
        if isinstance(e, EsquemaNoValido):
            raise
        raise EsquemaNoValido('el informe no es JSON') from None


def comprime(datos):
    """El JSON de un informe (o de una configuración), comprimido con gzip: lo que se manda y lo que se guarda."""
    return gzip.compress(json.dumps(datos, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode(),
                         compresslevel=6, mtime=0)


# ------------------------------------------------------------------------------------------------ los valores
def _dict(valor, donde, obligatorias, opcionales=()):
    if not isinstance(valor, dict):
        raise EsquemaNoValido(f'{donde}: no es un objeto')
    claves = set(valor)
    if not set(obligatorias) <= claves or not claves <= set(obligatorias) | set(opcionales):
        raise EsquemaNoValido(f'{donde}: claves que no son las del formato')
    return valor


def _lista(valor, donde, tope):
    if not isinstance(valor, list):
        raise EsquemaNoValido(f'{donde}: no es una lista')
    if len(valor) > tope:
        raise EsquemaNoValido(f'{donde}: más de {tope}')
    return valor


def _texto(valor, donde, largo=LARGO_TEXTO, vacio=True):
    if not isinstance(valor, str) or len(valor) > largo * 4:
        raise EsquemaNoValido(f'{donde}: no es un texto (o es demasiado largo)')
    limpio = webs.limpio(valor, largo)
    if not limpio and not vacio:
        raise EsquemaNoValido(f'{donde}: vacío')
    return limpio


def _entero(valor, donde, desde, hasta):
    if type(valor) is not int or not desde <= valor <= hasta:
        raise EsquemaNoValido(f'{donde}: no es un número de {desde} a {hasta}')
    return valor


def _booleano(valor, donde):
    if type(valor) is not bool:
        raise EsquemaNoValido(f'{donde}: no es sí o no')
    return valor


def _ip(valor, donde):
    if not isinstance(valor, str) or not _IPV4.fullmatch(valor):
        raise EsquemaNoValido(f'{donde}: no es una IPv4')
    try:
        return str(ipaddress.IPv4Address(valor))
    except ValueError:
        raise EsquemaNoValido(f'{donde}: no es una IPv4') from None


def _red(valor, donde):
    if not isinstance(valor, str) or not _RED.fullmatch(valor):
        raise EsquemaNoValido(f'{donde}: no es una red IPv4')
    try:
        return ipaddress.IPv4Network(valor, strict=True)
    except ValueError:
        raise EsquemaNoValido(f'{donde}: no es una red IPv4') from None


def _mac(valor, donde):
    if valor == '':
        return ''
    if not isinstance(valor, str) or not _MAC.fullmatch(valor):
        raise EsquemaNoValido(f'{donde}: no es una MAC')
    return valor


def _fecha(valor, donde):
    if not isinstance(valor, str) or not _FECHA.fullmatch(valor):
        raise EsquemaNoValido(f'{donde}: no es una fecha')
    return valor


def _de_las(valor, donde, validos):
    if valor not in validos:
        raise EsquemaNoValido(f'{donde}: no es uno de los del formato')
    return valor


def _puerto(valor, donde):
    return _entero(valor, donde, 1, 65535)


class Dentro:
    """Las redes de la sonda (sus segmentos, ya como ipaddress): si una IP o una red es suya, y cuántas cosas se han
    quitado por no serlo."""

    def __init__(self, redes):
        self.redes = [ipaddress.ip_network(r) for r in redes]
        self.descartados = 0

    def ip(self, ip):
        x = ipaddress.ip_address(ip)
        return any(x in r for r in self.redes)

    def red(self, red):
        return red in self.redes

    def quita(self, n=1):
        self.descartados += n


# ------------------------------------------------------------------------------------------------ el informe
def comprueba(datos, redes):
    """(el informe limpio, cuántas cosas se han quitado por no ser de sus redes): lo que se guarda y se apunta.
    datos = el JSON ya leído; redes = las de los segmentos de la sonda. EsquemaNoValido si no es del formato."""
    _dict(datos, 'informe', ('formato', 'tipo', 'version', 'empezado', 'acabado'), ('barrido', 'puertos'))
    if type(datos['formato']) is not int or datos['formato'] != FORMATO:
        raise EsquemaNoValido('informe: formato que no es el de esta versión')
    tipo = _de_las(datos['tipo'], 'tipo', ('barrido', 'puertos'))
    if set(datos) & {'barrido', 'puertos'} != {tipo}:
        raise EsquemaNoValido('informe: le falta (o le sobra) lo de su tipo')
    dentro = Dentro(redes)
    salida = {'formato': FORMATO, 'tipo': tipo, 'version': _texto(datos['version'], 'version', LARGO_VERSION),
              'empezado': _fecha(datos['empezado'], 'empezado'), 'acabado': _fecha(datos['acabado'], 'acabado')}
    if tipo == 'barrido':
        salida['barrido'] = _barrido(datos['barrido'], dentro)
    else:
        salida['puertos'] = _puertos(datos['puertos'], dentro)
    return salida, dentro.descartados


def _barrido(valor, dentro):
    _dict(valor, 'barrido', ('tarjetas', 'segmentos'))
    tarjetas = []
    for n, t in enumerate(_lista(valor['tarjetas'], 'tarjetas', TARJETAS)):
        donde = f'tarjeta {n + 1}'
        _dict(t, donde, ('interfaz', 'ip', 'red', 'mac'))
        if not isinstance(t['interfaz'], str) or not _INTERFAZ.fullmatch(t['interfaz']):
            raise EsquemaNoValido(f'{donde}: no es el nombre de una tarjeta')
        ip, red = _ip(t['ip'], donde), _red(t['red'], donde)
        if ipaddress.IPv4Address(ip) not in red:
            raise EsquemaNoValido(f'{donde}: su IP no es de su red')
        tarjetas.append({'interfaz': t['interfaz'], 'ip': ip, 'red': str(red), 'mac': _mac(t['mac'], donde)})
    segmentos, vistas = [], set()
    for n, s in enumerate(_lista(valor['segmentos'], 'segmentos', SEGMENTOS)):
        donde = f'segmento {n + 1}'
        _dict(s, donde, ('red', 'metodo', 'error', 'vistos', 'complemento'))
        red = _red(s['red'], donde)
        metodo = _de_las(s['metodo'], donde, METODOS_RED)
        error = _texto(s['error'], donde)
        vistos = _lista(s['vistos'], f'{donde}, vistos', VISTOS)
        complemento = _lista(s['complemento'], f'{donde}, complemento', VISTOS)
        if not dentro.red(red) or str(red) in vistas:
            # no es uno de sus segmentos (o viene dos veces): nada de él
            dentro.quita(1 + len(vistos) + len(complemento))
            continue
        vistas.add(str(red))
        limpio = {'red': str(red), 'metodo': metodo, 'error': error, 'vistos': [], 'complemento': []}
        ips = set()
        for m, v in enumerate(vistos):
            aqui = f'{donde}, visto {m + 1}'
            _dict(v, aqui, ('ip', 'metodo', 'macs'))
            ip = _ip(v['ip'], aqui)
            macs = []
            for k, x in enumerate(_lista(v['macs'], aqui, MACS)):
                _dict(x, f'{aqui}, MAC {k + 1}', ('mac', 'fabricante'))
                macs.append({'mac': _mac(x['mac'], aqui), 'fabricante': _texto(x['fabricante'], aqui, LARGO_FABRICANTE)})
            metodo_v = _de_las(v['metodo'], aqui, METODOS_VISTO)
            if ipaddress.IPv4Address(ip) not in red or ip in ips:
                dentro.quita()
                continue
            ips.add(ip)
            limpio['vistos'].append({'ip': ip, 'metodo': metodo_v, 'macs': macs})
        for m, v in enumerate(complemento):
            aqui = f'{donde}, complemento {m + 1}'
            _dict(v, aqui, ('ip', 'metodo'))
            ip = _ip(v['ip'], aqui)
            metodo_v = _de_las(v['metodo'], aqui, METODOS_COMPLEMENTO)
            if ipaddress.IPv4Address(ip) not in red or ip in ips:
                dentro.quita()
                continue
            ips.add(ip)
            limpio['complemento'].append({'ip': ip, 'metodo': metodo_v})
        if limpio['error']:
            # un barrido que ha fallado no dice nada de lo que ha visto (como en el central: pasada mala)
            limpio['vistos'], limpio['complemento'] = [], []
        segmentos.append(limpio)
    return {'tarjetas': tarjetas, 'segmentos': segmentos}


def _puertos(valor, dentro):
    _dict(valor, 'puertos', ('lista', 'ips', 'certificados', 'webs'), ('identificaciones',))
    lista = sorted({_puerto(p, 'lista') for p in _lista(valor['lista'], 'lista', PUERTOS)})
    ips, vistas = [], set()
    for n, x in enumerate(_lista(valor['ips'], 'ips', IPS)):
        donde = f'IP {n + 1}'
        _dict(x, donde, ('ip', 'abiertos', 'nombre_dns'), ('conocidos',))
        ip = _ip(x['ip'], donde)
        abiertos = sorted({_puerto(p, donde) for p in _lista(x['abiertos'], donde, PUERTOS)})
        nombre = _texto(x['nombre_dns'], donde, 253)
        conocidos = None
        if 'conocidos' in x:
            conocidos = sorted({_puerto(p, donde) for p in _lista(x['conocidos'], donde, 65535)})
        if not dentro.ip(ip) or ip in vistas:
            dentro.quita()
            continue
        vistas.add(ip)
        ips.append({'ip': ip, 'abiertos': abiertos, 'nombre_dns': nombre,
                    **({'conocidos': conocidos} if conocidos is not None else {})})
    certificados = []
    for n, c in enumerate(_lista(valor['certificados'], 'certificados', LECTURAS)):
        donde = f'certificado {n + 1}'
        _dict(c, donde, ('ip', 'puerto', 'nombre', 'der'))
        ip, puerto, nombre = _ip(c['ip'], donde), _puerto(c['puerto'], donde), _nombre(c['nombre'], donde)
        der = None
        if c['der'] is not None:
            if not isinstance(c['der'], str) or len(c['der']) > DER * 4 // 3 + 4:
                raise EsquemaNoValido(f'{donde}: no es un certificado')
            try:
                der = base64.b64decode(c['der'], validate=True)
            except (binascii.Error, ValueError):
                raise EsquemaNoValido(f'{donde}: no es un certificado') from None
            if not der or len(der) > DER:
                raise EsquemaNoValido(f'{donde}: no es un certificado')
        if not dentro.ip(ip):
            dentro.quita()
            continue
        certificados.append({'ip': ip, 'puerto': puerto, 'nombre': nombre,
                             'der': base64.b64encode(der).decode() if der else None})
    lecturas = []
    for n, w in enumerate(_lista(valor['webs'], 'webs', LECTURAS)):
        donde = f'web {n + 1}'
        _dict(w, donde, ('ip', 'puerto', 'nombre', 'lectura'))
        ip, puerto, nombre = _ip(w['ip'], donde), _puerto(w['puerto'], donde), _nombre(w['nombre'], donde)
        lectura = _lectura(w['lectura'], donde)
        if not dentro.ip(ip):
            dentro.quita()
            continue
        lecturas.append({'ip': ip, 'puerto': puerto, 'nombre': nombre, 'lectura': lectura})
    salida = {'lista': lista, 'ips': ips, 'certificados': certificados, 'webs': lecturas}
    if 'identificaciones' in valor:
        # solo de los puertos que trae abiertos (y mirados: los de la lista o los que se le conocían) en sus IPs
        mirados = {x['ip']: set(x['abiertos']) & (set(lista) | set(x.get('conocidos', ()))) for x in ips}
        salida['identificaciones'], hechas = [], set()
        for n, i in enumerate(_lista(valor['identificaciones'], 'identificaciones', LECTURAS)):
            donde = f'identificación {n + 1}'
            _dict(i, donde, ('ip', 'puerto', 'datos'))
            ip, puerto = _ip(i['ip'], donde), _puerto(i['puerto'], donde)
            datos = _identificacion(i['datos'], donde)
            if puerto not in mirados.get(ip, ()) or (ip, puerto) in hechas:
                dentro.quita()
                continue
            hechas.add((ip, puerto))
            salida['identificaciones'].append({'ip': ip, 'puerto': puerto, 'datos': datos})
    return salida


def _nombre(valor, donde):
    """El nombre con el que se ha leído ('' a la IP): uno que vale (escaner/nombres.py), tal cual."""
    from escaner.nombres import valido
    if valor == '':
        return ''
    if not isinstance(valor, str) or len(valor) > 253 or valido(valor) != valor:
        raise EsquemaNoValido(f'{donde}: el nombre no vale')
    return valor


LECTURA_OPCIONALES = ('sujeto', 'emisor', 'pistas', 'cifrado_debil', 'gestion')


def _gestion(valor, donde):
    """Lo que ha dicho una gestión remota (huellas_web.junta): solo sus claves, textos con su tope y sus fuentes."""
    _dict(valor, donde, (), (*huellas_web.CLAVES_GESTION, 'fuentes'))
    for clave in huellas_web.CLAVES_GESTION:
        if clave in valor:
            _texto(valor[clave], donde, huellas_web.LARGO_DATO)
    fuentes = valor.get('fuentes', {})
    _dict(fuentes, donde, (), huellas_web.CLAVES_GESTION)
    for fuente in fuentes.values():
        _de_las(fuente, donde, tuple(huellas_web.FUENTES))
    return huellas_web.gestion_valida(valor)


def _lectura(valor, donde):
    """Una webs.Lectura en un dict, con sus textos limpios y con sus topes (los de webs.py)."""
    _dict(valor, donde, ('esquema', 'codigo', 'url', 'titulo', 'servidor', 'tipo', 'redirige_a', 'huella', 'error',
                         'nombres_certificado', 'en_su_puerto', 'fallo_tls'), LECTURA_OPCIONALES)
    codigo = valor['codigo']
    if codigo is not None:
        _entero(codigo, donde, 100, 999)
    huella = valor['huella']
    if huella != '' and (not isinstance(huella, str) or not _HUELLA.fullmatch(huella)):
        raise EsquemaNoValido(f'{donde}: la huella no vale')
    nombres = [_texto(n, donde, LARGO_LEIDO) for n in _lista(valor['nombres_certificado'], donde, POR_CERTIFICADO)]
    pistas = [_texto(p, donde, huellas_web.LARGO_PISTA) for p in _lista(valor.get('pistas', []), donde,
                                                                          huellas_web.PISTAS)]
    if list(huellas_web.pistas_validas(pistas)) != pistas:
        raise EsquemaNoValido(f'{donde}: unas pistas que no valen')
    return {'esquema': _de_las(valor['esquema'], donde, _ESQUEMAS), 'codigo': codigo,
            'url': _texto(valor['url'], donde, webs.LARGO_URL), 'titulo': _texto(valor['titulo'], donde, webs.LARGO_TITULO),
            'servidor': _texto(valor['servidor'], donde, webs.LARGO_SERVIDOR), 'tipo': _texto(valor['tipo'], donde, 100),
            'redirige_a': _texto(valor['redirige_a'], donde, webs.LARGO_URL), 'huella': huella,
            'error': _texto(valor['error'], donde, webs.LARGO_ERROR), 'nombres_certificado': nombres,
            'en_su_puerto': _de_las(valor['en_su_puerto'], donde, _ESQUEMAS),
            'fallo_tls': _booleano(valor['fallo_tls'], donde),
            'sujeto': _texto(valor.get('sujeto', ''), donde), 'emisor': _texto(valor.get('emisor', ''), donde),
            'pistas': pistas, 'cifrado_debil': _texto(valor.get('cifrado_debil', ''), donde, saludo_tls.LARGO),
            'gestion': _gestion(valor.get('gestion', {}), donde)}


def _identificacion(valor, donde):
    """Lo identificado en un puerto: un servicios.Identificado en un dict (como_dict), con sus campos y nada más, cada
    uno de su tipo y con su tope, y de IDENTIFICACION bytes como mucho. Se devuelve limpio otra vez
    (Identificado.de_dict: sin caracteres de control ni invisibles, recortado)."""
    _dict(valor, donde, (*TEXTOS_IDENTIFICACION, *SINO_IDENTIFICACION, 'riesgo', 'huella'))
    if len(json.dumps(valor, ensure_ascii=False, allow_nan=False).encode()) > IDENTIFICACION:
        raise EsquemaNoValido(f'{donde}: demasiado grande')
    for campo, largo in TEXTOS_IDENTIFICACION.items():
        _texto(valor[campo], donde, largo)
    for campo in SINO_IDENTIFICACION:
        _booleano(valor[campo], donde)
    if valor['riesgo'] != '':
        _de_las(valor['riesgo'], donde, tuple(servicios.RIESGOS))
    huella = valor['huella']
    if huella != '' and (not isinstance(huella, str) or not _HUELLA_IDENTIFICACION.fullmatch(huella)):
        raise EsquemaNoValido(f'{donde}: la huella no vale')
    return servicios.Identificado.de_dict(valor).como_dict()


def lectura_de(d):
    """La webs.Lectura de un dict de _lectura (ya comprobado)."""
    return webs.Lectura(esquema=d['esquema'], codigo=d['codigo'], url=d['url'], titulo=d['titulo'],
                        servidor=d['servidor'], tipo=d['tipo'], redirige_a=d['redirige_a'], huella=d['huella'],
                        error=d['error'], nombres_certificado=tuple(d['nombres_certificado']),
                        en_su_puerto=d['en_su_puerto'], fallo_tls=d['fallo_tls'], sujeto=d.get('sujeto', ''),
                        emisor=d.get('emisor', ''), pistas=tuple(d.get('pistas', ())),
                        cifrado_debil=d.get('cifrado_debil', ''), gestion=dict(d.get('gestion') or {}))


def de_lectura(lectura):
    """El dict de una webs.Lectura, para el informe."""
    return {'esquema': lectura.esquema, 'codigo': lectura.codigo, 'url': lectura.url, 'titulo': lectura.titulo,
            'servidor': lectura.servidor, 'tipo': lectura.tipo, 'redirige_a': lectura.redirige_a,
            'huella': lectura.huella, 'error': lectura.error,
            'nombres_certificado': [str(n) for n in lectura.nombres_certificado][:POR_CERTIFICADO],
            'en_su_puerto': lectura.en_su_puerto, 'fallo_tls': bool(lectura.fallo_tls),
            'sujeto': lectura.sujeto, 'emisor': lectura.emisor,
            'pistas': list(huellas_web.pistas_validas(lectura.pistas)), 'cifrado_debil': lectura.cifrado_debil,
            'gestion': huellas_web.gestion_valida(lectura.gestion)}
