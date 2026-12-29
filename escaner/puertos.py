"""
Escaneo de puertos (`manage.py puertos`; el descubrimiento lo lanza cada hora y él mismo mira si toca, según la
frecuencia de Ajustes: cada 3 horas por defecto).

- Qué IPs: las registradas en los segmentos que se escanean (Escanear = Sí), salvo las de máquinas con «Excluir del
  descubrimiento» y las de los segmentos de una sonda (las escanea ella: sondas/). Solo TCP.
- Qué puertos: los de Ajustes o, si está vacío, PUERTOS_COMUNES.
- Un puerto que no estaba: «Nuevo», con un aviso hasta que alguien lo confirma. Uno cerrado que vuelve a abrirse,
  también. Uno que estaba abierto y ya no responde, «Cerrado», pero solo si la IP sigue viva (si el equipo está
  apagado, sus puertos no se cierran).
- El servicio de un puerto que ya estaba solo se rellena si está vacío: este escaneo lo supone por el número del
  puerto, y una persona puede haberlo corregido. El de un escaneo importado sí lo sustituye.
- Un puerto de gestión (SSH, RDP, web...) crea el acceso que le corresponde en la máquina de la IP, si no lo tenía.
- El nombre DNS de cada IP, por DNS inverso: si da otro, sustituye al que había (también al que escribió una
  persona: es un dato del descubrimiento); si no da ninguno, se deja el que hubiera (el DNS puede fallar un momento).
- Después, los certificados de sus puertos TLS (escaner/certificados.py): los que no son autofirmados se apuntan en
  Certificados, con Origen Escáner, instalados en la máquina de la IP.
- Y las webs de sus puertos web (escaner/webs.py): la página de inicio de cada una (su título, su código HTTP...) se
  apunta en «Apps encontradas», para darla de alta como aplicación o descartarla.
Todo queda en el historial firmado «Escáner».
"""
import logging
from datetime import timedelta

import pghistory
from django.db import transaction
from django.utils import timezone

from . import parametros, sondas

AUTOR = 'Escáner'
log = logging.getLogger(__name__)

# lo que suele haber en cada puerto TCP (lo que sale como «servicio»)
SERVICIOS = {
    20: 'ftp-data', 21: 'ftp', 22: 'ssh', 23: 'telnet', 25: 'smtp', 53: 'dns', 80: 'http', 88: 'kerberos',
    110: 'pop3', 111: 'rpcbind', 135: 'msrpc', 139: 'netbios', 143: 'imap', 179: 'bgp', 389: 'ldap', 443: 'https',
    445: 'smb', 465: 'smtps', 514: 'syslog', 515: 'lpd', 548: 'afp', 554: 'rtsp', 587: 'smtp-envio', 631: 'ipp',
    636: 'ldaps', 873: 'rsync', 902: 'vmware-auth', 993: 'imaps', 995: 'pop3s', 1080: 'socks', 1433: 'sql-server',
    1521: 'oracle', 1723: 'pptp', 1883: 'mqtt', 2049: 'nfs', 2179: 'hyper-v-consola', 2375: 'docker', 2376: 'docker-tls',
    3000: 'http-alt', 3128: 'proxy', 3268: 'ldap-catalogo', 3269: 'ldaps-catalogo', 3306: 'mysql', 3389: 'rdp',
    4443: 'https-alt', 5000: 'http-alt', 5060: 'sip', 5061: 'sips', 5432: 'postgresql', 5601: 'kibana', 5666: 'nrpe',
    5900: 'vnc', 5985: 'winrm', 5986: 'winrm-https', 6379: 'redis', 6443: 'kubernetes-api', 8000: 'http-alt',
    8006: 'proxmox', 8008: 'http-alt', 8080: 'http-alt', 8081: 'http-alt', 8086: 'influxdb', 8088: 'http-alt',
    8443: 'https-alt', 8888: 'http-alt', 9000: 'http-alt', 9090: 'http-alt', 9100: 'impresora-jetdirect',
    9200: 'elasticsearch', 9443: 'https-alt', 10000: 'webmin', 10050: 'zabbix-agente', 10051: 'zabbix',
    11211: 'memcached', 27017: 'mongodb', 50000: 'http-alt',
}
# los más comunes: los de arriba más otros de gestión y de equipos de red
PUERTOS_COMUNES = sorted(set(SERVICIOS) | {
    81, 82, 83, 84, 85, 113, 119, 161, 199, 222, 264, 280, 300, 311, 427, 444, 464, 497, 500, 512, 513, 543, 544, 593,
    623, 646, 664, 691, 720, 749, 808, 843, 888, 990, 1025, 1026, 1027, 1110, 1194, 1241, 1311, 1434, 1494, 1500,
    1701, 1720, 1755, 1801, 1900, 2000, 2001, 2002, 2003, 2082, 2083, 2086, 2087, 2096, 2222, 2301, 2381, 2601, 3001,
    3052, 3260, 3333, 3690, 4000, 4001, 4045, 4369, 4444, 4567, 4848, 5001, 5002, 5009, 5222, 5269, 5357, 5631,
    5800, 5938, 6000, 6001, 6112, 6646, 7000, 7001, 7070, 7443, 7547, 8001, 8002, 8009, 8010, 8031, 8082, 8083,
    8089, 8090, 8181, 8200, 8291, 8333, 8834, 9001, 9002, 9091, 9300, 9418, 9999, 10443, 16992, 16993, 17988,
    20000, 32400, 49152, 49153, 49154,
})

# puerto -> (tipo de acceso, cómo se escribe su dirección): los de gestión crean su acceso en la máquina
ACCESOS = {
    22: ('ssh', 'ssh://{ip}'),
    3389: ('rdp', 'rdp://{ip}'),
    443: ('web', 'https://{ip}'),
    8443: ('web', 'https://{ip}:8443'),
    8006: ('consola', 'https://{ip}:8006'),
    80: ('web', 'http://{ip}'),
    17988: ('gestion', 'https://{ip}'),                 # iLO (consola remota)
    16992: ('gestion', 'http://{ip}:16992'),            # Intel AMT
}


def lista_de_puertos(texto):
    """Los puertos de un texto «1-1024, 3389, 8006» (vacío: PUERTOS_COMUNES). ValueError si no se entiende."""
    texto = (texto or '').strip()
    if not texto:
        return list(PUERTOS_COMUNES)
    puertos = set()
    for trozo in texto.replace(';', ',').split(','):
        trozo = trozo.strip()
        if not trozo:
            continue
        desde, _, hasta = trozo.partition('-')
        try:
            a, b = int(desde), int(hasta or desde)
        except ValueError:
            raise ValueError(f'«{trozo}» no es un puerto ni un rango (por ejemplo 1-1024).') from None
        if not (1 <= a <= b <= 65535):
            raise ValueError(f'«{trozo}»: los puertos van de 1 a 65535.')
        puertos.update(range(a, b + 1))
    if len(puertos) > 20000:
        raise ValueError('Son demasiados puertos (más de 20.000): cada escaneo tardaría horas.')
    return sorted(puertos)


def avisa(p, que):
    """El aviso P de un puerto abierto nuevo o que se abre otra vez (que = 'nuevo' o 'abierto otra vez'), del escaneo
    o de una importación: dura hasta que alguien lo confirma (PuertoAbierto.save() lo da por revisado, por cómo
    empieza su texto). Solo en la tabla global: el aviso lleva la dirección sin VRF, así que el de un puerto de una IP de
    un VRF saldría en la IP global con esa dirección (el puerto entra Nuevo igual y se ve en la lista)."""
    from .models import Aviso
    o = p.ip
    if o.vrf_id is not None:
        return None
    equipo = f' ({o.maquina})' if o.maquina_id else ''
    servicio = f' · {p.servicio}' if p.servicio else ''
    return Aviso.objects.create(tipo='P', ip=str(o.direccion.ip),
                                texto=f'Puerto {p.puerto}/{p.protocolo} {que} en {o.direccion.ip}{equipo}{servicio}.')


def toca(ajustes, ahora=None):
    """¿Ha pasado ya el tiempo de la frecuencia de Ajustes desde el último escaneo? Con un margen (parametros.py),
    porque se mira cada hora en punto y el último empezó unos segundos después de su hora."""
    ahora = ahora or timezone.now()
    ultimo = ajustes.ultimo_escaneo_puertos
    margen = parametros.Plazos(ajustes).margen_puertos
    return ultimo is None or ahora - ultimo >= timedelta(hours=ajustes.frecuencia_puertos) - margen


class EscaneoPuertos:
    """Un escaneo de puertos de las IPs de los segmentos con «Escanear», menos las de las sondas: las escanea cada una
    en su segmento, y el de sus informes (sondas/aplica.py: EscaneoPuertosDeSonda, este mismo con lo que ha leído la
    sonda) lo apunta igual, firmado «Sonda <nombre>»."""
    autor = AUTOR           # así firma en el historial
    # quién lee los certificados y las webs (None: certificados.lee y webs.lee leen la red, con sondas.certificado y
    # webs.lee_una); el de los informes de una sonda, lo que ella ha leído
    lector_certificados = None
    lector_webs = None

    def __init__(self, salida=print):
        self.out = salida
        self.ahora = timezone.now()
        self.nuevos, self.cerrados, self.reabiertos, self.accesos = [], [], [], []
        self.dns = []           # (IP, nombre de antes, nombre nuevo)
        self.certificados = None    # el Resultado de certificados.lee
        self.webs = None            # el de webs.lee

    def _redes(self):
        """(las redes que se escanean, las que no aunque estén dentro de una de ellas): las de los segmentos de la tabla
        global con «Escanear», menos las de las sondas (también las de dentro de un segmento que agrupa otros)."""
        from red.models import Segmento
        redes = [s.red for s in Segmento.objects.filter(vrf__isnull=True, escanear=True) if s.red.version == 4]
        de_sondas = [s.red for s in Segmento.objects.filter(vrf__isnull=True, sonda_asignada__isnull=False)
                     if s.red.version == 4]
        return redes, de_sondas

    def objetivos(self):
        """{ip (texto): DireccionIP} de lo que se escanea."""
        from red.models import DireccionIP
        redes, fuera = self._redes()
        salida = {}
        for o in DireccionIP.objects.filter(vrf__isnull=True).select_related('maquina'):
            if o.direccion.version != 4 or (o.maquina_id and o.maquina.excluir_descubrimiento):
                continue
            if any(o.direccion.ip in r for r in redes) and not any(o.direccion.ip in r for r in fuera):
                salida[str(o.direccion.ip)] = o
        return salida

    def _lee(self, ips, puertos):
        """Lo que se lee de la red: ({ip: {puertos abiertos}}, {ip: nombre por DNS inverso}). El de los informes de una
        sonda, de su informe."""
        return sondas.abiertos({ip: puertos for ip in ips}), sondas.nombres_dns(list(ips))

    def _puertos_que_se_miran(self, ajustes):
        return lista_de_puertos(ajustes.puertos_escaner)

    def _hecho(self, ajustes):
        """Apunta cuándo ha sido el último escaneo (el de una sonda no: cada una lleva su cuenta)."""
        ajustes.ultimo_escaneo_puertos = self.ahora
        ajustes.save(update_fields=['ultimo_escaneo_puertos'])

    def ejecuta(self, ajustes):
        ips = self.objetivos()
        puertos = self._puertos_que_se_miran(ajustes)
        abiertos, nombres = self._lee(ips, puertos)
        vivas_hace = self.ahora - timedelta(hours=max(1, ajustes.frecuencia_puertos))
        with transaction.atomic():
            self._nombres_dns(ips, nombres)
            self._puertos(ips, puertos, abiertos, vivas_hace)
            self._hecho(ajustes)
        self.out(f'Escaneo de puertos: {len(ips)} IPs, {len(puertos)} puertos; {len(self.nuevos)} nuevos, '
                 f'{len(self.reabiertos)} reabiertos, {len(self.cerrados)} cerrados, {len(self.accesos)} accesos creados, '
                 f'{len(self.dns)} nombres DNS cambiados')
        self._certificados(ips, abiertos)
        self._webs(ips, abiertos)
        return self

    def _certificados(self, ips, abiertos):
        """Los certificados de los puertos TLS que acaba de ver abiertos, fuera de su transacción: si falla, el
        escaneo de puertos ya está guardado y se dice en el resultado."""
        from . import certificados
        try:
            self.certificados = certificados.lee(ips, self.ahora, abiertos=abiertos, sonda=self.lector_certificados,
                                                 autor=self.autor)
        except Exception as e:      # noqa: BLE001 — los puertos ya están guardados: se cuenta y se sigue
            self.out(f'  !! No se pudieron leer los certificados: {type(e).__name__}: {e}')
            return
        if self.certificados.puertos:
            self.out(self.certificados.texto())
        for donde, por_que in self.certificados.errores:
            self.out(f'  !! {donde}: {por_que}')

    def _webs(self, ips, abiertos):
        """Las webs de los puertos web que acaba de ver abiertos (la lista «Apps encontradas»), fuera de su transacción
        y después de los certificados (para enlazar el de cada web HTTPS): si falla, el escaneo de puertos ya está
        guardado y se dice en el resultado."""
        from . import webs
        try:
            self.webs = webs.lee(ips, self.ahora, abiertos=abiertos, lector=self.lector_webs, autor=self.autor)
        except Exception as e:      # noqa: BLE001 — los puertos ya están guardados: se cuenta y se sigue
            log.exception('Escaneo de puertos: no se pudieron leer las webs')      # con su traza, en el log
            self.out(f'  !! No se pudieron leer las webs: {type(e).__name__}: {e}')
            return
        if self.webs.puertos:
            self.out(self.webs.texto())
        for donde, por_que in self.webs.errores:
            self.out(f'  !! {donde}: {por_que}')

    def _nombres_dns(self, ips, nombres):
        """El nombre DNS de cada IP que da otro por DNS inverso, cada uno con su motivo en el historial (sin nombre,
        se deja el que había)."""
        from red.models import DireccionIP
        maximo = DireccionIP._meta.get_field('nombre_dns').max_length
        for ip, o in ips.items():
            nuevo = nombres.get(ip, '')[:maximo]
            if not nuevo or nuevo.casefold() == o.nombre_dns.casefold():
                continue
            antes = o.nombre_dns
            motivo = f'DNS inverso: antes {antes}.' if antes else 'DNS inverso: antes no tenía nombre.'
            with pghistory.context(usuario=self.autor, motivo=motivo):
                o.nombre_dns = nuevo
                o.save(update_fields=['nombre_dns', 'modificado'])
            self.dns.append((ip, antes, nuevo))

    def _puertos(self, ips, puertos, abiertos, vivas_hace):
        from red.models import EstadoPuerto, PuertoAbierto
        with pghistory.context(usuario=self.autor, motivo='Escaneo de puertos'):
            for ip, o in ips.items():
                vistos = abiertos.get(ip, set())
                conocidos = {p.puerto: p for p in PuertoAbierto.objects.filter(ip=o, protocolo='tcp')}
                for p in conocidos.values():
                    p.ip = o            # ya leída, con su máquina (la usa el aviso)
                for numero in sorted(vistos):
                    p = conocidos.get(numero)
                    if p is None:
                        p = PuertoAbierto.objects.create(ip=o, puerto=numero, servicio=SERVICIOS.get(numero, ''),
                                                         primera=self.ahora, ultima=self.ahora)
                        self.nuevos.append(p)
                        avisa(p, 'nuevo')
                    else:
                        p.ultima = self.ahora
                        p.servicio = p.servicio or SERVICIOS.get(numero, '')
                        if p.estado == EstadoPuerto.CERRADO:
                            p.estado = EstadoPuerto.NUEVO
                            self.reabiertos.append(p)
                            avisa(p, 'abierto otra vez')
                        p.save()
                    self._acceso(o, numero)
                # cerrados: solo si la IP sigue viva (algún puerto abierto o ha respondido hace poco)
                viva = bool(vistos) or (o.ultima_respuesta and o.ultima_respuesta >= vivas_hace)
                if viva:
                    for numero, p in conocidos.items():
                        if numero not in vistos and numero in puertos and p.estado != EstadoPuerto.CERRADO:
                            p.estado = EstadoPuerto.CERRADO
                            p.save()
                            self.cerrados.append(p)

    def _acceso(self, o, numero):
        """El acceso de un puerto de gestión, en la máquina de la IP (si lo tiene y no estaba)."""
        from maquinas.models import Acceso
        if not o.maquina_id or numero not in ACCESOS:
            return
        tipo, plantilla = ACCESOS[numero]
        direccion = plantilla.format(ip=o.direccion.ip)
        _, creado = Acceso.objects.get_or_create(maquina=o.maquina, direccion=direccion,
                                                 defaults={'tipo': tipo, 'ip': o, 'descripcion': 'Lo encontró el escáner'})
        if creado:
            self.accesos.append(direccion)
