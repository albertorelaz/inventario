"""
Conflictos de IP: IPs que en los últimos días han tenido más de una MAC, según el escáner (cada 5 min, o los
minutos de Ajustes) o la
escucha pasiva de ARP. Tipos:
- simultaneo: dos MACs usando la IP a la vez (sus periodos se solapan) → IP duplicada.
- intento: una de las MACs solo aparece como "Sonda ARP": otro equipo intentó coger la IP, vio que estaba
  ocupada y se retiró (es cuando Windows enseña el aviso de conflicto de IP).
- cambio: las MACs se turnan sin coincidir: cambio de equipo o dos equipos que la usan por turnos.
En el rango DHCP dinámico solo cuenta el simultáneo (que una IP dinámica cambie de equipo es lo normal).
Un conflicto marcado como revisado no vuelve a salir mientras no aparezca una MAC nueva.
Solo los conflictos "reales" (que se repiten, ver _real) ponen la IP en el estado rojo "Conflicto de IP";
los puntuales (una MAC que aparece un momento y no vuelve) solo se enseñan en la página.
"""
import ipaddress
from collections import defaultdict
from datetime import timedelta

from django.db.models import CharField, F, Func
from django.utils import timezone

from nucleo.campos import normaliza_mac
from nucleo.fabricantes import fabricante

from . import parametros
from .sondas import bonita, mac_limpia

VENTANA_REAL = timedelta(days=7)
# lo que cuenta como «a la vez» sale de los minutos del escáner (Plazos.simultaneo: 10 minutos con pasadas de 5)
MIN_INTENTOS = 2
SENAL_RECIENTE = timedelta(hours=24)

TIPOS = {
    'simultaneo': ('IP duplicada (a la vez)', 'red'),
    'intento': ('Otro equipo intentó usarla', 'orange'),
    'cambio': ('Cambio de equipo', 'secondary'),
}


def _une(periodos):
    """Une los periodos (desde, hasta) que se pisan."""
    unidos = []
    for desde, hasta in sorted(periodos):
        if unidos and desde <= unidos[-1][1]:
            unidos[-1][1] = max(unidos[-1][1], hasta)
        else:
            unidos.append([desde, hasta])
    return unidos


def _solapan(a, b):
    return any(x.desde <= y.hasta and y.desde <= x.hasta for x in a for y in b)


def calcula(dias=30, ips=None, revisados=False, red=None, plazos=None):
    """Lista de conflictos (dicts), del más reciente al más antiguo. ips = limitar a esas IPs (texto); red = a las de
    esa red (las de un segmento grande, mejor por su primera y su última dirección que miles una a una). Solo de la
    tabla global: el escáner no ve las VRF. plazos = los de la pasada (si no, los de Ajustes de ahora)."""
    from maquinas.models import MAC
    from red.models import DireccionIP, Rango

    from .models import Avistamiento, ConflictoRevisado

    ahora = timezone.now()
    filas = Avistamiento.objects.filter(hasta__gte=ahora - timedelta(days=dias), mac__isnull=False)
    if ips is not None:
        filas = filas.filter(ip__in=list(ips))
    if red is not None:
        filas = filas.filter(ip__gte=str(red.network_address), ip__lte=str(red.broadcast_address))
    por_ip = defaultdict(lambda: defaultdict(list))
    for a in filas.only('ip', 'mac', 'desde', 'hasta', 'veces', 'metodo', 'fabricante', 'fuente'):
        por_ip[a.ip][mac_limpia(a.mac)].append(a)
    candidatos = {ip: macs for ip, macs in por_ip.items() if len(macs) >= 2}
    if not candidatos:
        return []

    dhcp = [(int(r.inicio.ip), int(r.fin.ip)) for r in Rango.objects.filter(uso='dhcp', vrf__isnull=True)]
    vistos = defaultdict(set)
    for r in ConflictoRevisado.objects.filter(ip__in=list(candidatos)):
        vistos[r.ip] |= set(r.macs.split(','))
    todas = {m for macs in candidatos.values() for m in macs}
    duenos = {}
    for m in MAC.objects.filter(direccion__in=[normaliza_mac(x) for x in todas], maquina__isnull=False).select_related('maquina'):
        duenos[mac_limpia(m.direccion)] = m.maquina
    registradas = {}
    for o in (DireccionIP.objects.filter(vrf__isnull=True).select_related('maquina')
              .annotate(texto=Func(F('direccion'), function='host', output_field=CharField()))
              .filter(texto__in=list(candidatos))):
        registradas[o.texto] = o

    plazos = plazos or parametros.Plazos()
    resultado = []
    for ip, macs in candidatos.items():
        sondas = {m for m, lista in macs.items() if all(a.es_sonda for a in lista)}
        usan = {m: [a for a in lista if not a.es_sonda] for m, lista in macs.items() if m not in sondas}
        claves = list(usan)
        simultaneo = any(_solapan(usan[claves[i]], usan[claves[j]])
                         for i in range(len(claves)) for j in range(i + 1, len(claves)))
        tipo = 'simultaneo' if simultaneo else ('intento' if sondas else 'cambio')
        n = int(ipaddress.ip_address(ip))
        en_dhcp = any(a <= n <= b for a, b in dhcp)
        if tipo != 'simultaneo' and en_dhcp:
            continue
        motivo, senal = _real(macs, sondas, usan, ahora, en_dhcp, plazos.simultaneo)
        if not revisados and set(macs) <= vistos.get(ip, set()):
            continue
        o = registradas.get(ip)
        equipo = o.maquina if o else None
        detalle = []
        for m, lista in macs.items():
            dueno = duenos.get(m)
            detalle.append({
                'mac': m, 'mac_bonita': bonita(m),
                'fabricante': next((a.fabricante for a in lista if a.fabricante), ''),
                # el de sus primeros dígitos, para enseñarlo si el escáner no lo apuntó (o «MAC aleatoria o local»)
                'fabricante_mac': fabricante(m),
                'dueno': dueno, 'es_suya': bool(equipo is not None and dueno is not None and dueno.pk == equipo.pk),
                'desde': min(a.desde for a in lista), 'hasta': max(a.hasta for a in lista),
                'veces': sum(a.veces for a in lista), 'solo_sonda': m in sondas,
                'como': sorted({a.metodo for a in lista}),
            })
        detalle.sort(key=lambda d: d['desde'])
        resultado.append({
            'ip': ip, 'ip_obj': o, 'equipo': equipo, 'tipo': tipo, 'tipo_texto': TIPOS[tipo][0],
            'color': TIPOS[tipo][1], 'macs': detalle, 'macs_txt': ','.join(sorted(macs)),
            'ultimo': max(d['hasta'] for d in detalle),
            'revisado': set(macs) <= vistos.get(ip, set()),
            # conflicto real = se repite (ver _real) y ha dado señales en las últimas 24 h: la IP se pone en rojo
            'motivo': motivo, 'senal': senal,
            'real': bool(motivo) and senal is not None and senal >= ahora - SENAL_RECIENTE,
        })
    resultado.sort(key=lambda c: (c['real'], c['ultimo']), reverse=True)
    return resultado


def _real(macs, sondas, usan, ahora, en_dhcp, simultaneo):
    """¿Es un conflicto que se repite (no una MAC que aparece un momento y no vuelve)? En los últimos 7 días:
    a) dos MACs respondiendo a la vez `simultaneo` o más (10 minutos con pasadas de 5: 3 pasadas del escáner),
    b) otra MAC que ha intentado coger la IP en 2 ocasiones distintas o más,
    c) MACs que se turnan y vuelven (A → B → A).
    Devuelve (motivo, última señal); motivo vacío si no es real."""
    inicio = ahora - VENTANA_REAL
    motivos, senales = [], []
    # periodos de cada MAC unidos (el escáner y la escucha ven los mismos ratos por separado)
    tramos = {m: _une([(a.desde, a.hasta) for a in lista if a.hasta >= inicio]) for m, lista in usan.items()}

    claves = list(tramos)
    junto, fin = timedelta(0), None
    for i in range(len(claves)):
        for j in range(i + 1, len(claves)):
            for x in tramos[claves[i]]:
                for y in tramos[claves[j]]:
                    desde, hasta = max(x[0], y[0], inicio), min(x[1], y[1])
                    if hasta >= desde:
                        junto += hasta - desde
                        fin = max(fin, hasta) if fin else hasta
    if junto >= simultaneo:
        motivos.append(f'dos equipos responden a la vez ({int(junto.total_seconds() // 60)} min en total)')
        senales.append(fin)

    if not en_dhcp:
        for m in sondas:
            episodios = [a for a in macs[m] if a.hasta >= inicio]
            if len(episodios) >= MIN_INTENTOS:
                motivos.append(f'{bonita(m)} ha intentado cogerla {len(episodios)} veces')
                senales.append(max(a.hasta for a in episodios))

        secuencia = []
        for desde, m in sorted((t[0], m) for m, lista in tramos.items() for t in lista):
            if not secuencia or secuencia[-1][1] != m:
                secuencia.append((desde, m))
        if len(secuencia) >= 3 and len({m for _, m in secuencia}) < len(secuencia):
            motivos.append(f'las MACs se turnan ({len(secuencia) - 1} cambios de equipo)')
            senales.append(secuencia[-1][0])

    return '; '.join(motivos), (max(senales) if senales else None)
