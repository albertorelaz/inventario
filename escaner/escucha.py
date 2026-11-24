"""
Escucha pasiva de ARP (la lanza el contenedor descubrimiento, siempre en marcha).

Todo equipo que usa una IP envía de vez en cuando peticiones ARP "en abierto" (a todos) con su IP y su MAC, y
cuando un Windows intenta coger una IP manda antes una "sonda ARP" (origen 0.0.0.0) preguntando si alguien la
tiene. Si la tiene otro, Windows se retira y muestra el aviso de conflicto: un barrido no lo ve nunca, la escucha sí.

Se guarda en el histórico (Avistamiento, fuente "escucha") agrupado por minuto:
- "Escucha ARP": la MAC estaba usando esa IP.
- "Sonda ARP": la MAC quería usar esa IP (si la IP es de otro equipo, es un conflicto).
No se guardan los paquetes que envía el propio servidor ni las respuestas a los barridos del escáner.
Solo se apuntan las IPs de los segmentos que el escáner barre por ARP (los del mismo cable). Se escucha en todas las
tarjetas del servidor con IPv4 (las mismas por las que barre el escáner: sondas.interfaces()).
"""
import ipaddress
import signal
import socket
import struct
import time
from datetime import timedelta

from django.db import close_old_connections, transaction
from django.db.models import F
from django.utils import timezone

from nucleo.campos import normaliza_mac

from . import parametros, sondas

ETH_P_ARP = 0x0806
VOLCADO = 60                          # segundos entre escrituras en la base de datos
RECARGA = 600                         # cada cuánto se vuelve a leer la lista de segmentos
HUECO = timedelta(minutes=20)         # igual que en el escáner (parametros.py, se relee con los segmentos): más
                                      # tiempo sin verse = periodo nuevo
SONDA = 'Sonda ARP (quiere usar la IP)'
USO = 'Escucha ARP'


class Escucha:
    def __init__(self, salida=print):
        self.out = salida
        tarjetas = sondas.interfaces()
        self.interfaces = [t[0] for t in tarjetas]
        self.ips_propias = {t[1] for t in tarjetas}
        self.macs_propias = {t[3] for t in tarjetas if t[3]}
        self.redes = []
        self.pendientes = {}          # (ip, mac, metodo) -> [desde, hasta, veces]
        self.hueco = HUECO
        self.parar = False

    def _carga_redes(self):
        from red.models import Segmento
        try:
            close_old_connections()
            # las que se escanean: el ARP de las que no están en el mismo cable que el servidor no llega nunca
            redes = [s.red for s in Segmento.objects.filter(vrf__isnull=True, escanear=True) if s.red.version == 4]
            self.hueco = parametros.Plazos().hueco
        except Exception as e:  # noqa: BLE001  si la base no responde, se sigue con la lista anterior
            self.out(f'No se pudo leer la lista de segmentos: {e}')
            return
        if redes != self.redes:
            self.redes = redes
            self.out(f'Redes escuchadas: {", ".join(str(r) for r in redes) or "ninguna"}')

    def _nuestra(self, ip):
        a = ipaddress.ip_address(ip)
        return any(a in r for r in self.redes)

    def _anota(self, datos):
        if len(datos) < 42:
            return
        _, ptype, hlen, plen, op = struct.unpack('!HHBBH', datos[14:22])
        if ptype != 0x0800 or hlen != 6 or plen != 4:
            return
        mac = datos[22:28].hex().upper()
        origen = socket.inet_ntoa(datos[28:32])
        destino = socket.inet_ntoa(datos[38:42])
        if mac in ('000000000000', 'FFFFFFFFFFFF') or mac in self.macs_propias:
            return
        if origen == '0.0.0.0':
            if op != 1:
                return
            clave = (destino, mac, SONDA)
        elif op == 2 and destino in self.ips_propias:
            return                    # respuesta a un barrido del escáner: eso ya lo guarda el escáner
        else:
            clave = (origen, mac, USO)
        if not self._nuestra(clave[0]):
            return
        ahora = timezone.now()
        p = self.pendientes.get(clave)
        if p:
            p[1] = ahora
            p[2] += 1
        else:
            self.pendientes[clave] = [ahora, ahora, 1]

    def _vuelca(self):
        from .models import Avistamiento
        if not self.pendientes:
            return
        pendientes, self.pendientes = self.pendientes, {}
        try:
            close_old_connections()
            with transaction.atomic():
                ips = {ip for ip, _, _ in pendientes}
                # ordenados de más antiguo a más reciente: si hay varios, se queda el último periodo
                abiertos = {(a.ip, sondas.mac_limpia(a.mac), a.metodo): a for a in Avistamiento.objects.filter(
                    fuente='escucha', ip__in=ips,
                    hasta__gte=timezone.now() - self.hueco - timedelta(seconds=2 * VOLCADO)).order_by('hasta')}
                nuevos = []
                for (ip, mac, metodo), (desde, hasta, veces) in pendientes.items():
                    a = abiertos.get((ip, mac, metodo))
                    if a and desde - a.hasta <= self.hueco:
                        Avistamiento.objects.filter(pk=a.pk).update(hasta=hasta, veces=F('veces') + veces)
                    else:
                        nuevos.append(Avistamiento(ip=ip, mac=normaliza_mac(mac), fabricante=sondas.fabricante(mac),
                                                   fuente='escucha', metodo=metodo, desde=desde, hasta=hasta, veces=veces))
                Avistamiento.objects.bulk_create(nuevos)
        except Exception as e:  # noqa: BLE001  si la base de datos falla, se pierde ese minuto y se sigue
            self.out(f'No se pudo guardar lo escuchado ({len(pendientes)} entradas): {e}')

    def ejecuta(self):
        def fin(*_):
            self.parar = True
        signal.signal(signal.SIGTERM, fin)
        signal.signal(signal.SIGINT, fin)
        self._carga_redes()
        # sin bind() oye todas las tarjetas: se queda con lo que llega por las suyas (no por la de bucle local ni
        # por las que no tienen IPv4)
        s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETH_P_ARP))
        s.settimeout(5)
        self.out(f'Escuchando ARP en {", ".join(self.interfaces)}')
        ultimo = recarga = time.monotonic()
        while not self.parar:
            try:
                datos, direccion = s.recvfrom(2048)
                if direccion[2] != socket.PACKET_OUTGOING and direccion[0] in self.interfaces:
                    self._anota(datos)
            except socket.timeout:
                pass
            if time.monotonic() - ultimo >= VOLCADO:
                self._vuelca()
                ultimo = time.monotonic()
            if time.monotonic() - recarga >= RECARGA:
                self._carga_redes()
                recarga = time.monotonic()
        self._vuelca()
        self.out('Escucha detenida')
