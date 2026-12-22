"""
El buscador del mapa de red: la caja de la barra del mapa (static/conexiones/mapa-buscar.js). Se escribe un nombre, una
IP, una MAC, un modelo, un fabricante, un número de serie o una categoría y, con Intro, el mapa se aleja hasta verse
entero con todas las máquinas que coinciden resaltadas a la vez (las que de lejos no se ven, «sacadas»).

La búsqueda en sí se hace en el navegador, sobre los datos del mapa ya leídos (al pulsar Intro, sin preguntar): por eso
cada máquina lleva en el JSON, además de lo que ya enseña su panel (su nombre, sus IPs, su categoría, su fabricante y
su modelo), sus MACs y su número de serie (anade_campos: una consulta más, la de las MACs), cada uno solo a quien puede
verlo (las MACs, con ver las MACs; el número de serie, con ver las máquinas).

Aquí, además, lo que coincide y no sale en el mapa (fuera_del_mapa, la dirección mapa_buscar): cuántas y, de las
primeras, su nombre, su ficha y por qué no salen (en una ubicación oculta, fuera de los filtros, sin ubicación,
retirada). Con las mismas reglas que el navegador (Busqueda, la misma en mapa-buscar.js):
- sin tildes ni mayúsculas, y sin separadores: «forti gate», «fortigate» y «Forti-Gate» encuentran FortiGate;
- con varias palabras, todas (cada una, en alguno de los campos: «hooli nas» es un NAS de Hooli);
- una IP entera (10.50.1.10) busca esa IP; el principio de una con puntos (10.50, 10.50.1.), las IPs que empiezan
  así; en los dos casos, no en los textos (así 10.1 no encuentra «pc101»); una red (10.50.1.0/24), sus IPs; un número
  de hasta tres cifras (192), las IPs que empiezan así y los textos que lo tienen;
- una MAC, escrita de cualquier forma: con separadores (: . -), desde 4 cifras hexadecimales; sin ellos, desde 6.
"""
import ipaddress
import re

from nucleo.busqueda import sin_tildes

LIMITE_FUERA = 30           # en la nota, las primeras (por nombre); de las demás, cuántas
VIVO = ('activa', 'apagada', 'averiada')

RE_RED = re.compile(r'(?:[0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}')
RE_IP_ENTERA = re.compile(r'(?:[0-9]{1,3}\.){3}[0-9]{1,3}')
RE_PRINCIPIO_IP = re.compile(r'[0-9]{1,3}(?:\.[0-9]{0,3}){1,3}')
RE_NUMERO = re.compile(r'[0-9]{1,3}')
RE_IPV6 = re.compile(r'[0-9a-f]*:[0-9a-f:]*')
RE_SEPARADORES = re.compile(r'[:.\-]')
RE_HEXA = re.compile(r'[0-9a-f]+')


def normaliza(texto):
    """'Forti-Gate 60F' -> 'fortigate60f': sin tildes, en minúsculas y solo letras y cifras."""
    return ''.join(c for c in sin_tildes(str(texto or '')) if c.isalnum())


def texto_de(*campos):
    """El texto en el que se busca, de los campos de una máquina: cada uno normalizado, separados por un espacio (una
    palabra normalizada no lo tiene: no casa a caballo de dos campos)."""
    return ' '.join(normaliza(c) for c in campos if c)


class Palabra:
    """Una palabra de la búsqueda y dónde se busca: en el texto (sin separadores), en las IPs (una entera, esa; si no,
    las que empiezan así), en una red (IPv4) o dentro de las MACs (sus cifras hexadecimales)."""

    def __init__(self, palabra):
        palabra = sin_tildes(palabra)
        self.texto, self.ip, self.exacta, self.red, self.mac = normaliza(palabra), None, False, None, None
        if RE_RED.fullmatch(palabra):
            try:
                self.red, self.texto = ipaddress.ip_network(palabra, strict=False), None
            except ValueError:
                pass
            return
        if RE_PRINCIPIO_IP.fullmatch(palabra):
            self.ip, self.texto = palabra, None
            self.exacta = bool(RE_IP_ENTERA.fullmatch(palabra))
            return
        hexa = RE_SEPARADORES.sub('', palabra)
        if RE_NUMERO.fullmatch(palabra) or (RE_IPV6.fullmatch(palabra) and hexa):
            self.ip = palabra
        if RE_HEXA.fullmatch(hexa) and len(hexa) >= (4 if hexa != palabra else 6):
            self.mac = hexa

    def __bool__(self):
        return bool(self.texto or self.ip or self.red or self.mac)

    def casa(self, texto, ips, macs):
        """Si está en el texto de una máquina, en una de sus IPs (en texto: '10.50.1.10'; entera, o su principio), en
        la red o dentro de una de sus MACs (las 12 cifras, sin separadores)."""
        return bool((self.texto and self.texto in texto)
                    or (self.ip and any(ip == self.ip if self.exacta else ip.startswith(self.ip) for ip in ips))
                    or (self.red is not None and any(_en_red(ip, self.red) for ip in ips))
                    or (self.mac and any(self.mac in mac for mac in macs)))


def _en_red(ip, red):
    try:
        return ipaddress.ip_address(ip) in red
    except ValueError:
        return False


class Busqueda:
    """Lo escrito, en palabras (separadas por espacios): una máquina casa si casan todas. Vacía (o sin nada que
    buscar: «-»), falsa."""

    def __init__(self, q):
        self.q = str(q or '').strip()[:200]
        self.palabras = [p for p in (Palabra(w) for w in self.q.lower().split()) if p]

    def __bool__(self):
        return bool(self.palabras)

    def casa(self, texto, ips, macs):
        return all(p.casa(texto, ips, macs) for p in self.palabras)


def _mac(direccion):
    return re.sub(r'[^0-9a-f]', '', str(direccion or '').lower())


# ------------------------------------------------------------------------------------------------ los datos del mapa
def anade_campos(elementos, lectura, usuario=None):
    """A cada máquina del mapa (su nodo, en info), lo que hace falta para buscarla y no enseña ya su panel: sus MACs
    (como se guardan: aa:bb:cc:dd:ee:ff; con ver las MACs) y su número de serie (con ver las máquinas). Una consulta
    (las MACs de las del mapa), sean cuantas sean; sin MACs ni número de serie, nada (no hace crecer el JSON)."""
    from maquinas.models import MAC
    puede = usuario.has_perm if usuario is not None else (lambda permiso: False)
    ver_macs, ver_serie = puede('maquinas.view_mac'), puede('maquinas.view_maquina')
    macs = {}
    if ver_macs and lectura.maquinas:
        for maquina, direccion in (MAC.objects.filter(maquina__in=list(lectura.maquinas))
                                   .order_by('direccion').values_list('maquina_id', 'direccion')):
            macs.setdefault(maquina, []).append(str(direccion))
    for e in elementos:
        datos = e['data']
        if datos['tipo'] != 'maquina':
            continue
        pk = int(datos['id'][1:])
        info = datos['info']
        if macs.get(pk):
            info['macs'] = macs[pk]
        m = lectura.maquinas.get(pk)
        if ver_serie and m is not None and (m.num_serie or '').strip():
            info['serie'] = m.num_serie.strip()


def dibujadas(lectura, mapa):
    """Las máquinas que se dibujan (sus pk), como en Mapa.monta: las que van en una ubicación que sale (o en «Sin
    ubicación») y las virtuales dentro de su anfitrión, si él se dibuja."""
    sueltas, dentro = set(), {}
    for pk, m in lectura.maquinas.items():
        if m.tipo == 'virtual' and m.host_id in lectura.maquinas:
            dentro[pk] = m.host_id
        elif mapa.sitio(m) is not None:
            sueltas.add(pk)
    return sueltas | {pk for pk, host in dentro.items() if host in sueltas}


# ------------------------------------------------------------------------------------------------ lo que no sale
def fuera_del_mapa(consulta, usuario=None):
    """Lo que coincide con la búsqueda (q) y no sale en el mapa con esos filtros (los de la página: sede, ubicacion,
    segmento, sin_ubicacion): {'q', 'total', 'lista': las primeras LIMITE_FUERA por nombre, cada una con su nombre, su
    ficha (si se puede ver) y por qué no sale (motivo)}. Las retiradas también. En un número fijo de consultas (lo del
    mapa, y todas las máquinas con sus IPs y sus MACs: se busca aquí, con las reglas del navegador)."""
    from maquinas.models import MAC, Maquina
    from red.models import DireccionIP

    from .mapa import Mapa, MapaFiltro, lee
    busqueda = Busqueda((consulta or {}).get('q', ''))
    salida = {'q': busqueda.q, 'total': 0, 'lista': []}
    if not busqueda:
        return salida
    puede = usuario.has_perm if usuario is not None else (lambda permiso: False)
    valores, _ = MapaFiltro(consulta or None).valores()
    lectura = lee(valores)
    en_el_mapa = dibujadas(lectura, Mapa(lectura, usuario, valores))
    filas = {f[0]: f for f in Maquina.objects.values_list(
        'pk', 'nombre', 'estado', 'tipo', 'ubicacion_id', 'host_id', 'num_serie', 'categoria__nombre',
        'modelo__nombre', 'modelo__fabricante__nombre')}
    ips, macs = {}, {}
    for maquina, direccion in DireccionIP.objects.filter(maquina__isnull=False).values_list('maquina_id', 'direccion'):
        if maquina not in en_el_mapa:
            ips.setdefault(maquina, []).append(str(getattr(direccion, 'ip', direccion)))
    if puede('maquinas.view_mac'):
        for maquina, direccion in MAC.objects.filter(maquina__isnull=False).values_list('maquina_id', 'direccion'):
            if maquina not in en_el_mapa:
                macs.setdefault(maquina, []).append(_mac(direccion))
    ver_serie = puede('maquinas.view_maquina')
    halladas = []
    for pk, (_, nombre, _, _, _, _, serie, categoria, modelo, fabricante) in filas.items():
        if pk in en_el_mapa:
            continue
        texto = texto_de(nombre, categoria, fabricante, modelo, serie if ver_serie else '')
        if busqueda.casa(texto, ips.get(pk, ()), macs.get(pk, ())):
            halladas.append(pk)
    halladas.sort(key=lambda pk: (filas[pk][1].lower(), pk))
    salida['total'] = len(halladas)
    for pk in halladas[:LIMITE_FUERA]:
        salida['lista'].append({
            'nombre': filas[pk][1], 'motivo': motivo(filas[pk], filas, lectura, valores),
            'url': Maquina(pk=pk).get_absolute_url() if puede('maquinas.view_maquina') else None})
    return salida


def motivo(fila, filas, lectura, valores):
    """Por qué no sale una máquina en el mapa: retirada; en una ubicación oculta (la que la oculta: sin marcar
    «Mostrar en el mapa», ella o una de arriba), también la de su anfitrión (una virtual va con él); en una ubicación
    o una sede retirada; sin ubicación (sin la casilla que las pide); o fuera de los filtros."""
    _, _, estado, _, ubicacion, host_id, *_ = fila
    if estado == 'retirada':
        return 'retirada'
    host = filas.get(host_id) if host_id else None
    if host is not None and host[2] not in VIVO:
        host = None                 # un anfitrión retirado no se la lleva: va por la suya
    if host is not None and host[4] in lectura.ocultas:
        return f'ubicación oculta «{_ruta(lectura, lectura.ocultas[host[4]])}», la de su anfitrión'
    if ubicacion is None and host is not None:
        ubicacion = host[4]
    filtrado = any(valores.get(c) is not None for c in ('sede', 'ubicacion', 'segmento'))
    if ubicacion is None:
        return 'fuera de los filtros' if valores.get('sin_ubicacion') else 'sin ubicación'
    if ubicacion in lectura.ocultas:
        return f'ubicación oculta «{_ruta(lectura, lectura.ocultas[ubicacion])}»'
    u = lectura.ubicaciones.get(ubicacion)
    if u is not None and u.estado == 'retirada':
        return 'ubicación retirada'
    if u is not None and lectura.sedes.get(u.sede_id, ('', False))[1]:
        return 'sede retirada'
    return 'fuera de los filtros' if filtrado else 'no sale en el mapa'


def _ruta(lectura, pk):
    u = lectura.ubicaciones.get(pk)
    return str(u) if u is not None else ''
