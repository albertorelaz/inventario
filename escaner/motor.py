"""
Una pasada del escáner de IPs (se lanza cada 5 minutos, o los que digan los Ajustes, con `manage.py escaner`).

1. Lee los segmentos que se escanean (Escanear = Sí; los contenedores no, que ya se escanean sus subsegmentos), las
   IPs registradas y la MAC que se espera en cada una (las de su máquina o, si no tiene, la última vista).
2. Barre la red (ver sondas.py). El método lo averigua solo: primero ARP, por la tarjeta del servidor que tiene una
   dirección en el segmento (si ninguna, por la principal, la de la ruta por defecto); si contesta alguien, el
   segmento está en el mismo cable que esa tarjeta (aunque no sea su red). Si no contesta nadie, ping y puertos. En
   los segmentos ARP que no son la red de ninguna tarjeta del servidor, las IPs registradas que no contestan al ARP se
   prueban además con ping y puertos (por si están detrás de un router).
3. Control de calidad: una pasada solo cuenta si contestan al menos la mitad de los equipos "fijos" del segmento
   (los que llevaban más de un día respondiendo sin parar). Si no, se descarta y se crea un aviso E.
4. Actualiza en cada IP la última respuesta, cómo respondió y la MAC vista (sin apuntarlo en el historial) y
   aplica los cambios de estado acordados: cada uno queda en el historial firmado "Escáner" y con su motivo.
   Da de alta las IPs que responden sin estar registradas y enlaza a su máquina las que responden con la MAC de una
   sola (la decisión está en altas.py). Nunca borra ni libera una IP.
5. Guarda el histórico de respuestas (Avistamiento) y los avisos (Aviso).
"""
import ipaddress
import time
import uuid
from collections import Counter, defaultdict
from datetime import timedelta

import pghistory
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from nucleo.campos import normaliza_mac

from . import altas, parametros, sondas
from .altas import visto_por as _visto_por
from .sondas import bonita, mac_limpia

# los días de candidata, los minutos entre pasadas y lo que sale de ellos (el hueco del histórico) son de Ajustes:
# parametros.py, leídos una vez al empezar la pasada
CORTE_COBERTURA = timedelta(hours=24)      # un corte más largo reinicia la cuenta de los días del segmento
FIJO_DESDE = timedelta(hours=24)           # "equipo fijo" para el control de calidad
CALIDAD_MINIMA = 0.5
FIJOS_MINIMOS = 3               # con menos equipos fijos no se aplica el control de calidad
REPETIR_AVISO = timedelta(days=7)

AUTOR = 'Escáner'               # así firma en el historial
NOMBRES = {'asignada': 'Asignada', 'revisar': 'Revisar', 'candidata': 'Candidata a liberar', 'reservada': 'Reservada',
           'dhcp': 'Rango DHCP', 'conflicto': 'Conflicto de IP'}


def _mac(limpia):
    """De la MAC limpia del escáner a lo que se guarda en la base (None si no hay)."""
    return normaliza_mac(limpia) if limpia else None


class Pasada:
    def __init__(self, simular=False, salida=print, detalle=False):
        self.simular = simular
        self.out = salida
        self.detalle = detalle or simular
        self.ahora = timezone.now()
        self.id_pasada = str(uuid.uuid4())
        self.plazos = parametros.Plazos()
        self.cambios = []        # (ip, estado antes, estado después, texto)
        self.altas = []          # (ip nueva, texto)
        self.enlazadas = set()   # pk de las IPs en Revisar que se enlazan a su máquina por la MAC
        self.actualizar = {}     # pk -> ip con la última respuesta / MAC vista cambiadas
        self.avisos = []         # Aviso sin guardar
        self.avisos_e = []       # (red, nota) de los segmentos con la pasada descartada
        self.avisos_cerrados = []
        self.segmentos = []      # (segmento, método, EstadoSegmento, bueno, respuestas, nota)
        self.historico = {}      # (ip, mac) -> (fabricante, método)
        self.entran_conflicto = []   # IPEnConflicto sin guardar
        self.salen_conflicto = []    # IPEnConflicto a borrar
        self.cuenta = Counter()

    # ------------------------------------------------------------------ carga
    def _carga(self):
        from red.models import DireccionIP, Segmento

        self.segmentos_todos = [(s, 'auto' if s.escanear and not s.es_contenedor else 'no')
                                for s in Segmento.objects.filter(vrf__isnull=True).order_by('red') if s.red.version == 4]
        self.ips = {}
        for o in DireccionIP.objects.filter(vrf__isnull=True).select_related('maquina').order_by('pk'):
            if o.direccion.version == 4:
                self.ips.setdefault(str(o.direccion.ip), o)
        # máquinas con «Excluir del descubrimiento»: a sus IPs no se les hace ping ni se les buscan puertos
        self.excluidas = {ip for ip, o in self.ips.items() if o.maquina_id and o.maquina.excluir_descubrimiento}

        self.duenos = altas.duenos()           # MAC -> Dueno (id, nombre y si está excluida del descubrimiento)
        self.macs_maquina = defaultdict(set)   # máquina -> MACs
        self.dueno_mac = {}                    # MAC -> nombre de la máquina
        for m, dueno in self.duenos.items():
            self.macs_maquina[dueno.id].add(m)
            self.dueno_mac[m] = dueno.nombre

        self.dhcp = altas.rangos_dhcp()        # los de la tabla global, como los segmentos que se recorren

    def _esperadas(self, o):
        """MACs que se esperan en una IP: las de su máquina; si no tiene, la última MAC vista."""
        macs = set(self.macs_maquina.get(o.maquina_id, ()))
        if not macs:
            vista = mac_limpia(o.mac_vista)
            if vista:
                macs.add(vista)
        return macs

    def _equipo(self, o):
        return o.maquina.nombre if o.maquina_id else None

    # ------------------------------------------------------------------ barrido
    def _barre(self):
        from .models import Avistamiento, EstadoSegmento

        # las tarjetas del servidor con IPv4: el ARP de cada segmento va por la que tiene una dirección en él (si
        # ninguna, por la principal)
        tarjetas = sondas.interfaces()
        fijos = set(Avistamiento.objects.filter(fuente='escaner', desde__lte=self.ahora - FIJO_DESDE,
                                                hasta__gte=self.ahora - self.plazos.hueco).values_list('ip', flat=True))
        # un corte de más de un día (o de más de un hueco del histórico, si las pasadas se espacian tanto)
        corte = max(CORTE_COBERTURA, self.plazos.hueco)
        self.vistos = {}         # ip -> {'macs': {mac: fabricante}, 'metodo': texto}
        self.segmentos_buenos = []
        for s, metodo in self.segmentos_todos:
            if metodo == 'no':
                self.segmentos.append((s, metodo, None, None, 0, 'Sin cobertura'))
                continue
            red = s.red
            cidr = str(red)
            error, res = None, {}
            try:
                # primero ARP: si contesta alguien, está en el mismo cable que una tarjeta del servidor
                interfaz, ip_origen, _, _ = sondas.tarjeta_de(red, tarjetas)
                for ip, mac, fab in sondas.arp(cidr, interfaz, ip_origen):
                    res.setdefault(ip, {'macs': {}, 'metodo': 'ARP'})['macs'][mac] = fab
                for _, ip_propia, _, mac_propia in tarjetas:
                    if ipaddress.ip_address(ip_propia) in red:
                        res[ip_propia] = {'macs': {mac_propia: ''}, 'metodo': 'Servidor del escáner'}
                metodo = 'arp' if res else 'ping'
                if metodo == 'ping':
                    for ip in sondas.ping([str(h) for h in red.hosts() if str(h) not in self.excluidas]):
                        res[ip] = {'macs': {}, 'metodo': 'Ping'}
            except Exception as e:  # noqa: BLE001  cualquier fallo del barrido = pasada mala
                error = str(e)[:200]
                metodo = 'ping' if metodo == 'auto' else metodo
            n = len(res)

            # control de calidad con los equipos fijos del segmento
            fijos_seg = {ip for ip in fijos if ipaddress.ip_address(ip) in red}
            if error:
                bueno, nota = False, f'Error: {error}'
            elif len(fijos_seg) >= FIJOS_MINIMOS and len(fijos_seg & set(res)) < CALIDAD_MINIMA * len(fijos_seg):
                bueno = False
                nota = (f'Solo han contestado {len(fijos_seg & set(res))} de {len(fijos_seg)} equipos que siempre '
                        f'están encendidos: se descarta la pasada')
            else:
                bueno, nota = True, ''

            # complemento: registradas que no contestan al ARP en segmentos que no son la red del servidor
            callados = [ip for ip, o in self.ips.items()
                        if ipaddress.ip_address(ip) in red and ip not in res and o.estado != 'dhcp']
            if bueno and metodo == 'arp' and not any(red.overlaps(t[2]) for t in tarjetas):
                res.update(self._sondea(callados))
            elif bueno and metodo == 'ping':
                res.update(self._sondea(callados, con_ping=False))

            seg = EstadoSegmento.objects.filter(segmento=s).first() or EstadoSegmento(segmento=s)
            seg.metodo, seg.ultimo_intento, seg.respuestas, seg.nota = metodo, self.ahora, n, nota
            if bueno:
                if not seg.ultimo_ok or self.ahora - seg.ultimo_ok > corte:
                    seg.cobertura_desde = self.ahora
                seg.ultimo_ok = self.ahora
                seg.media = n if not seg.media else round(seg.media * 0.9 + n * 0.1, 1)
                self.vistos.update(res)
                self.segmentos_buenos.append((s, seg))
            self.segmentos.append((s, metodo, seg, bueno, n, nota))
            self._aviso_e(s, bueno, nota)

    def _sondea(self, ips, con_ping=True):
        """Ping y puertos para una lista de IPs registradas. {ip: {'macs': {}, 'metodo': ...}}"""
        res = {}
        ips = [ip for ip in ips if ip not in self.excluidas]
        if not ips:
            return res
        if con_ping:
            for ip in sondas.ping(ips):
                res[ip] = {'macs': {}, 'metodo': 'Ping'}
        objetivos = {ip: list(sondas.PUERTOS_POR_DEFECTO) for ip in ips if ip not in res}
        for ip, puerto in sondas.puertos(objetivos).items():
            res[ip] = {'macs': {}, 'metodo': f'Puerto {puerto}'}
        return res

    # ------------------------------------------------------------------ análisis
    def _cambia(self, o, estado, texto):
        self.cambios.append((o, o.estado, estado, texto))
        self.cuenta[f'{NOMBRES.get(o.estado, o.estado)} → {NOMBRES.get(estado, estado)}'] += 1
        o.estado = estado

    def _aviso(self, tipo, texto, ip=None, mac='', red=None):
        from .models import Aviso
        clave = (tipo, ip, mac_limpia(mac), str(red) if red else '')
        if clave in self.avisos_previos:
            return
        self.avisos_previos.add(clave)
        self.avisos.append(Aviso(tipo=tipo, ip=ip, mac=_mac(mac_limpia(mac)), red=red, texto=texto, creado=self.ahora))

    def _aviso_e(self, segmento, bueno, nota):
        from .models import Aviso
        if bueno:
            self.avisos_cerrados += list(Aviso.objects.filter(tipo='E', red=segmento.red, revisado__isnull=True))
        else:
            self.avisos_e.append((segmento.red, nota))

    def _analiza(self):
        from .models import Aviso

        self.avisos_previos = {(t, ip, mac_limpia(mac), str(red) if red else '') for t, ip, mac, red in Aviso.objects.filter(
            Q(revisado__isnull=True) | Q(creado__gte=self.ahora - REPETIR_AVISO)).values_list('tipo', 'ip', 'mac', 'red')}
        for red, nota in self.avisos_e:
            self._aviso('E', f'El escáner no ve bien la red {red}. {nota}', red=red)

        for s, seg in self.segmentos_buenos:
            red = s.red
            vistos_seg = {ip: v for ip, v in self.vistos.items() if ipaddress.ip_address(ip) in red}
            for ip, v in vistos_seg.items():
                for mac, fab in (v['macs'] or {'': ''}).items():
                    self.historico[(ip, mac)] = (fab, v['metodo'])
                o = self.ips.get(ip)
                if o is None:
                    self._nueva(ip, v, s)
                else:
                    self._vista(o, v)
            for ip, o in self.ips.items():
                # las de máquinas excluidas no cambian de estado (no se les hace ping: callar no dice nada)
                if ip not in vistos_seg and ip not in self.excluidas and ipaddress.ip_address(ip) in red:
                    self._callada(o, seg)
        self._conflictos()

    def _conflictos(self):
        """Estado rojo "Conflicto de IP" para los conflictos reales (que se repiten y siguen dando señales en las
        últimas 24 h; ver conflictos.py). Cuando dejan de serlo, o alguien marca el conflicto como revisado, la IP
        vuelve a su estado anterior (o a Revisar si ahora responde una MAC que no es la de su equipo). Una en «Conflicto
        de IP» que el escáner no apuntó (la trae el Excel entero de otra instalación) pasa a Revisar en cuanto una
        pasada buena de su segmento no ve en ella ningún conflicto real."""
        from .conflictos import calcula
        from .models import IPEnConflicto
        reales = {c['ip']: c for c in calcula(dias=7, plazos=self.plazos) if c['real']}
        guardadas = {p.ip: p for p in IPEnConflicto.objects.all()}

        for ip, c in reales.items():
            o = self.ips.get(ip)
            if o is None or o.estado in ('conflicto', 'dhcp') or ip in self.excluidas:
                continue
            macs = '; '.join(f'{m["mac_bonita"]} ({m["dueno"] or m["fabricante"] or "desconocido"})' for m in c['macs'])
            if ip not in guardadas:
                self.entran_conflicto.append(IPEnConflicto(ip=ip, estado_anterior=o.estado, motivo=c['motivo'][:300]))
            self._cambia(o, 'conflicto', f'Conflicto de IP: {c["motivo"]}. MACs: {macs}.')
            nueva = max(c['macs'], key=lambda m: m['desde'])
            self._aviso('D', f'Conflicto de IP en {ip}: {c["motivo"]}. MACs: {macs}. Pasa a "Conflicto de IP"; '
                             f'detalle en Escáner → Conflictos de IP.', ip=ip, mac=nueva['mac'])

        for ip, p in guardadas.items():
            if ip in reales:
                continue
            self.salen_conflicto.append(p)
            o = self.ips.get(ip)
            if o is None or o.estado != 'conflicto':
                continue                      # ya la ha cambiado alguien a mano
            destino = p.estado_anterior
            suyas = self.macs_maquina.get(o.maquina_id, set())
            vista = mac_limpia(o.mac_vista)
            if suyas and vista and vista not in suyas:
                destino = 'revisar'
            self._cambia(o, destino, 'El conflicto de IP ya no se ve (24 h sin señales o marcado como revisado).'
                         + (' Responde una MAC que no es la de su equipo: revisar.' if destino == 'revisar' else ''))

        # en «Conflicto de IP» sin que lo apuntara el escáner (venía así en el Excel entero de otra instalación, que
        # no trae lo suyo): si en una pasada buena de su segmento no ve ningún conflicto real, a Revisar (no se sabe
        # cuál era su estado anterior); si lo ve, se queda, y sale por aquí cuando deje de verlo
        buenos = [s.red for s, _ in self.segmentos_buenos]
        for ip, o in self.ips.items():
            if (o.estado == 'conflicto' and ip not in guardadas and ip not in reales and ip not in self.excluidas
                    and any(ipaddress.ip_address(ip) in red for red in buenos)):
                self._cambia(o, 'revisar', 'Estaba en «Conflicto de IP» sin que lo apuntara el escáner (por ejemplo, '
                                           'venía así de otra instalación) y no ve ningún conflicto en ella: revisar.')

    def _vista(self, o, v):
        self.cuenta['IPs registradas que responden'] += 1
        macs = {m for m in v['macs'] if m}
        esperadas = self._esperadas(o)
        coinciden = macs & esperadas
        ajenas = macs - esperadas if esperadas else set()
        mac_vista = sorted(coinciden)[0] if coinciden else (sorted(macs)[0] if macs else None)
        o.ultima_respuesta = self.ahora
        o.visto_por = _visto_por(v['metodo'])
        if mac_vista:
            o.mac_vista = _mac(mac_vista)
        self.actualizar[o.pk] = o
        ip = str(o.direccion.ip)
        if ip in self.excluidas:
            return              # «Excluir del descubrimiento»: se apunta que se ha oído, pero no se cambia nada

        def describe(m):
            fab = v['macs'].get(m) or ''
            dueno = self.dueno_mac.get(m)
            return bonita(m) + (f' ({fab})' if fab else '') + (f', que es de {dueno}' if dueno else '')

        if o.estado == 'asignada':
            if ajenas and not coinciden:
                otra = sorted(ajenas)[0]
                de_otra = altas.una_maquina(macs, self.duenos) if o.maquina_id else None
                if de_otra is not None and de_otra.id != o.maquina_id:
                    # solo responde la MAC de otra máquina del inventario: se avisa sin cambiar nada (el aviso sale
                    # en las fichas de las dos máquinas: la de la IP y la de la MAC)
                    self._aviso('A', f'La MAC {bonita(otra)} de {de_otra.nombre} responde en {ip}, que es de '
                                     f'{self._equipo(o)}. No se cambia nada: mira cuál de las dos tiene la IP mal '
                                     f'puesta.', ip=ip, mac=otra)
                else:
                    self._cambia(o, 'revisar', f'Responde con otra MAC: {describe(otra)}. Se esperaba '
                                               f'{", ".join(bonita(m) for m in sorted(esperadas))}.')
                    self._aviso('D', f'{ip} ({self._equipo(o) or o.descripcion or "sin equipo"}) responde con otra '
                                     f'MAC: {describe(otra)}. Pasa a Revisar.', ip=ip, mac=otra)
            # si además responde la suya, es un posible conflicto: lo decide _conflictos si se repite
        elif o.estado == 'revisar' and not o.maquina_id:
            # en Revisar sin máquina y con la MAC de una sola (no excluida): se enlaza a ella y pasa a Asignada
            enlace = altas.enlace_por_mac(macs, self.duenos)
            if enlace is not None:
                o.maquina_id = enlace.id
                self.enlazadas.add(o.pk)
                self.cuenta['IPs enlazadas a su máquina por la MAC'] += 1
                self._cambia(o, 'asignada', enlace.texto)
        elif o.estado in ('candidata', 'reservada'):
            if coinciden and not ajenas:
                self._cambia(o, 'asignada', f'Responde ({v["metodo"]}) con la MAC prevista {bonita(mac_vista)}.')
            elif macs:
                self._cambia(o, 'revisar', f'Responde ({v["metodo"]}) con la MAC {describe(sorted(macs)[0])}; '
                                           f'no se puede confirmar que sea el equipo previsto.')
            else:
                self._cambia(o, 'revisar', f'Responde ({v["metodo"]}) pero sin MAC: no se puede confirmar que sea '
                                           f'el equipo previsto.')

    def _callada(self, o, seg):
        ultima = o.ultima_respuesta
        # Los días de candidata solo cuentan con el escáner viendo el segmento (si no, se cuentan desde que lo ve)
        referencia = max(ultima, seg.cobertura_desde) if ultima and seg.cobertura_desde else (seg.cobertura_desde or self.ahora)
        if o.estado == 'asignada' and self.ahora - referencia >= self.plazos.candidata:
            cuando = f'el {timezone.localtime(ultima):%d/%m/%Y}' if ultima else 'nunca desde que hay escáner'
            self._cambia(o, 'candidata', f'Lleva {self.plazos.texto_candidata} sin responder (última vez: {cuando}).')
        # Reservada sin responder: no se toca nunca (es la forma de decir "ocupada aunque no conteste")

    def _nueva(self, ip, v, segmento):
        if not altas.se_registra(ip, segmento, self.dhcp):
            if altas.en_dhcp(ip, self.dhcp):
                self.cuenta['IPs vivas en el rango DHCP (solo histórico)'] += 1
            return
        o, texto = altas.alta_de_ip(ip, segmento, v['macs'], self.ahora, v['metodo'], self.duenos)
        self.altas.append((o, texto))
        mac = mac_limpia(o.mac_vista)
        fab = v['macs'].get(mac, '') if mac else ''
        dueno = self.dueno_mac.get(mac)
        if o.maquina_id:
            # con la MAC de una sola máquina, Asignada y enlazada a ella; el aviso A sale solo aquí
            self.cuenta['Altas en Asignada (enlazadas por la MAC)'] += 1
            self._aviso('A', f'La MAC {bonita(mac)} de {dueno} aparece en {ip}, que no estaba registrada. '
                             f'Dada de alta en Asignada, en {dueno}.', ip=ip, mac=mac)
            return
        self.cuenta['Altas en Revisar'] += 1
        if dueno:
            self._aviso('A', f'La MAC {bonita(mac)} de {dueno} aparece en {ip}, que no estaba registrada. '
                             f'Dada de alta en Revisar.', ip=ip, mac=mac)
        else:
            self._aviso('B', f'Responde {ip} ({bonita(mac)}{", " + fab if fab else ""}) y no estaba registrada. '
                             f'Dada de alta en Revisar.', ip=ip, mac=mac)

    # ------------------------------------------------------------------ escritura
    def _guarda(self):
        from red.models import DireccionIP

        from .models import Avistamiento

        with transaction.atomic():
            for _, _, seg, *_ in self.segmentos:
                if seg is not None:
                    seg.save()
            # Cada alta y cada cambio va en su propio punto de guardado y con su motivo en el historial
            for o, texto in self.altas:
                try:
                    with transaction.atomic(), pghistory.context(usuario=AUTOR, motivo=texto[:500], pasada=self.id_pasada):
                        o.full_clean()
                        o.save()
                except Exception as e:  # noqa: BLE001
                    self.out(f'  !! No se pudo dar de alta {o.direccion}: {e}')
            for o, antes, despues, texto in self.cambios:
                self.actualizar.pop(o.pk, None)
                resumen = f'{NOMBRES.get(antes, antes)} → {NOMBRES.get(despues, despues)}. {texto}'
                try:
                    with transaction.atomic(), pghistory.context(usuario=AUTOR, motivo=resumen[:500], pasada=self.id_pasada):
                        # la máquina solo se escribe en las que enlaza (si no, pisaría la que alguien haya puesto
                        # a mano durante la pasada)
                        o.save(update_fields=['estado', 'ultima_respuesta', 'visto_por', 'mac_vista', 'modificado']
                               + (['maquina'] if o.pk in self.enlazadas else []))
                except Exception as e:  # noqa: BLE001
                    self.out(f'  !! No se pudo cambiar el estado de {o.direccion}: {e}')
            # la última respuesta y la MAC vista no van al historial (cambian en cada pasada)
            DireccionIP.objects.bulk_update(list(self.actualizar.values()), ['ultima_respuesta', 'visto_por', 'mac_vista'],
                                            batch_size=200)

            # histórico de respuestas: alarga los periodos abiertos y abre los nuevos
            ips_vistas = {ip for ip, _ in self.historico}
            abiertos = {(a.ip, mac_limpia(a.mac)): a.pk for a in Avistamiento.objects.filter(
                fuente='escaner', hasta__gte=self.ahora - self.plazos.hueco, ip__in=ips_vistas).order_by('hasta')}
            seguir = [abiertos[k] for k in self.historico if k in abiertos]
            Avistamiento.objects.filter(pk__in=seguir).update(hasta=self.ahora, veces=F('veces') + 1)
            Avistamiento.objects.bulk_create([
                Avistamiento(ip=ip, mac=_mac(mac), fabricante=fab, metodo=metodo, desde=self.ahora, hasta=self.ahora)
                for (ip, mac), (fab, metodo) in self.historico.items() if (ip, mac) not in abiertos])

            for p in self.entran_conflicto:
                p.save()
            for p in self.salen_conflicto:
                p.delete()
            for a in self.avisos:
                a.save()
            for a in self.avisos_cerrados:
                a.revisado, a.revisado_por = self.ahora, 'Escáner (vuelve a ver la red)'
                a.save()

    # ------------------------------------------------------------------ informe
    def _informe(self, segundos):
        modo = 'SIMULACIÓN (no se ha guardado nada)' if self.simular else 'aplicada'
        self.out(f'Pasada {timezone.localtime(self.ahora):%d/%m/%Y %H:%M} {modo}: {len(self.vistos)} IPs vivas, '
                 f'{len(self.cambios)} cambios de estado, {len(self.altas)} altas, {len(self.avisos)} avisos, '
                 f'{len(self.actualizar)} IPs con la última respuesta actualizada ({segundos:.1f} s)')
        if self.detalle:
            for s, metodo, seg, bueno, n, nota in self.segmentos:
                marca = '—' if bueno is None else ('OK' if bueno else 'DESCARTADA')
                self.out(f'  {str(s.red):18} {metodo:5} {n:4} respuestas  {marca} {nota}')
            for k, v in sorted(self.cuenta.items()):
                self.out(f'  · {k}: {v}')
        for o, antes, despues, texto in self.cambios:
            self.out(f'  ~ {str(o.direccion.ip):16} {NOMBRES.get(antes, antes)} → {NOMBRES.get(despues, despues)}: {texto}')
        for o, texto in self.altas:
            self.out(f'  + {str(o.direccion.ip):16} {texto}')
        for a in self.avisos:
            self.out(f'  ! Aviso {a.tipo}: {a.texto}')

    def ejecuta(self):
        inicio = time.monotonic()
        self._carga()
        self._barre()
        self._analiza()
        if not self.simular:
            self._guarda()
        self._informe(time.monotonic() - inicio)
        return self
