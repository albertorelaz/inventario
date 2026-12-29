"""
Escaneo de puertos (`manage.py puertos`; el descubrimiento lo lanza cada hora y él mismo mira si toca, según la
frecuencia de Ajustes: cada 3 horas por defecto) y escaneo amplio (`manage.py puertos --amplio`: lo mismo con todos
los puertos TCP, de tarde en tarde y a su ritmo; no está en marcha si en Ajustes no se elige su frecuencia).

- Qué IPs: las registradas en los segmentos que se escanean (Escanear = Sí), salvo las de máquinas con «Excluir del
  descubrimiento» y las de los segmentos de una sonda (las escanea ella: sondas/). Solo TCP.
- Qué puertos: los de Ajustes o, si está vacío, PUERTOS_COMUNES; y, en cada IP, los que ya se le conocen abiertos
  aunque no sean de esos (los que encontró el escaneo amplio o trajo un escaneo importado), para ver si se cierran. El
  amplio, los suyos de Ajustes o, si está vacío, todos (1-65535), como mucho a su ritmo de conexiones por segundo
  (sondas.abiertos_a_ritmo), sin DNS inverso, y tampoco en los segmentos de una sonda.
- Un puerto que no estaba: «Nuevo», con un aviso hasta que alguien lo confirma. Uno cerrado que vuelve a abrirse,
  también. Uno que estaba abierto y ya no responde, «Cerrado», pero solo si la IP sigue viva (si el equipo está
  apagado, sus puertos no se cierran) y no lo ha visto abierto otro escaneo que empezó después (el amplio tarda horas
  y el de puertos puede ir mientras tanto: los dos apuntan por turnos, con el mismo cerrojo de la base).
- El servicio de un puerto que ya estaba solo se rellena si está vacío: este escaneo lo supone por el número del
  puerto, y una persona puede haberlo corregido. El de un escaneo importado sí lo sustituye.
- Un puerto de gestión (SSH, RDP, web...) crea el acceso que le corresponde en la máquina de la IP, si no lo tenía.
- El nombre DNS de cada IP, por DNS inverso: si da otro, sustituye al que había (también al que escribió una
  persona: es un dato del descubrimiento); si no da ninguno, se deja el que hubiera (el DNS puede fallar un momento).
- Después, qué hay en cada puerto abierto (escaner/identificacion.py, que pregunta con escaner/servicios.py): el
  servicio, el producto y su versión por cómo saluda, si habla TLS o HTTP y si es peligroso tenerlo abierto (con un
  aviso «Servicio expuesto»).
- Los certificados de sus puertos TLS (escaner/certificados.py): los que no son autofirmados se apuntan en
  Certificados, con Origen Escáner, instalados en la máquina de la IP.
- Y las webs de sus puertos web (escaner/webs.py), en cualquier puerto que hable HTTP: la página de inicio de cada una
  (su título, su código HTTP...) se apunta en «Apps encontradas», para darla de alta como aplicación o descartarla.
Todo queda en el historial firmado «Escáner». Lo que lee una sonda en sus segmentos (los puertos, lo que hay en cada
uno, sus certificados y sus webs) lo apunta este mismo código con su informe (sondas/aplica.py), firmado «Sonda
<nombre>»: el central no se conecta a esas IPs.
"""
import logging
from datetime import timedelta

import pghistory
from django.db import connection, transaction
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
    # los de las aplicaciones y la infraestructura (Java, colas, bases de datos, contenedores, monitorización...)
    1099: 'java-rmi', 2181: 'zookeeper', 2379: 'etcd', 2380: 'etcd-nodos', 4040: 'spark', 4848: 'glassfish-admin',
    5005: 'jdwp', 5044: 'logstash-beats', 5671: 'amqps', 5672: 'amqp', 5984: 'couchdb', 6380: 'redis',
    7001: 'weblogic', 7199: 'cassandra-jmx', 7474: 'neo4j', 7687: 'neo4j-bolt', 8009: 'ajp13', 8109: 'ajp13',
    8161: 'activemq-web', 8500: 'consul', 8761: 'eureka', 8880: 'websphere', 8883: 'mqtt-tls', 8983: 'solr',
    9042: 'cassandra', 9092: 'kafka', 9093: 'alertmanager', 9300: 'elasticsearch-nodos', 10250: 'kubelet',
    10255: 'kubelet-lectura', 15672: 'rabbitmq-gestion', 26379: 'redis-sentinel', 61616: 'activemq',
}
# los más comunes: los de arriba más otros de gestión, de equipos de red y de aplicaciones
PUERTOS_COMUNES = sorted(set(SERVICIOS) | {
    81, 82, 83, 84, 85, 113, 119, 161, 199, 222, 264, 280, 300, 311, 427, 444, 464, 497, 500, 512, 513, 543, 544, 593,
    623, 646, 664, 691, 720, 749, 808, 843, 888, 990, 1025, 1026, 1027, 1110, 1194, 1241, 1311, 1434, 1494, 1500,
    1701, 1720, 1755, 1801, 1900, 2000, 2001, 2002, 2003, 2082, 2083, 2086, 2087, 2096, 2222, 2301, 2381, 2601, 3001,
    3052, 3260, 3333, 3690, 4000, 4001, 4045, 4369, 4444, 4567, 5001, 5002, 5009, 5222, 5269, 5357, 5631,
    5800, 5938, 6000, 6001, 6112, 6646, 7000, 7070, 7443, 7547, 8001, 8002, 8010, 8031, 8082, 8083,
    8089, 8090, 8181, 8200, 8291, 8333, 8834, 9001, 9002, 9091, 9418, 9999, 10443, 16992, 16993, 17988,
    20000, 32400, 49152, 49153, 49154,
    # de aplicaciones: Hadoop, Spark, Couchbase, Mattermost, Odoo, Consul, Nacos, WebSphere, los exportadores de
    # Prometheus, Zipkin, Jaeger, Kubernetes...
    5050, 5555, 7077, 8020, 8042, 8060, 8065, 8069, 8085, 8091, 8096, 8100, 8300, 8301, 8600, 8848, 9043, 9060,
    9094, 9104, 9113, 9115, 9116, 9117, 9121, 9160, 9187, 9411, 9600, 10251, 10252, 10256, 10257, 10259, 16686,
    18080, 27018, 50070,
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


TODOS = range(1, 65536)
# el cerrojo de la base con el que apuntan los puertos por turnos el escaneo de puertos y el amplio (pg_advisory_xact_lock)
CERROJO = 7_000_001
# lo que puede adelantarse el amplio: se mira cada hora si toca, y el último empezó unos segundos después de su hora
MARGEN_AMPLIO = timedelta(minutes=30)


def lista_amplia(texto):
    """Los puertos del escaneo amplio: los de un texto como el de lista_de_puertos (sin su tope) o, vacío, todos."""
    texto = (texto or '').strip()
    if not texto:
        return list(TODOS)
    puertos = set()
    for trozo in texto.replace(';', ',').split(','):
        trozo = trozo.strip()
        if not trozo:
            continue
        desde, _, hasta = trozo.partition('-')
        try:
            a, b = int(desde), int(hasta or desde)
        except ValueError:
            raise ValueError(f'«{trozo}» no es un puerto ni un rango (por ejemplo 1-10000).') from None
        if not (1 <= a <= b <= 65535):
            raise ValueError(f'«{trozo}»: los puertos van de 1 a 65535.')
        puertos.update(range(a, b + 1))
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


def toca_amplio(ajustes, ahora=None):
    """¿Toca el escaneo amplio? Si tiene frecuencia en Ajustes y ha pasado desde el último (con MARGEN_AMPLIO)."""
    ahora = ahora or timezone.now()
    if not ajustes.frecuencia_amplio:
        return False
    ultimo = ajustes.ultimo_escaneo_amplio
    return ultimo is None or ahora - ultimo >= timedelta(hours=ajustes.frecuencia_amplio) - MARGEN_AMPLIO


def duracion_amplio(ips, puertos, ritmo):
    """Lo que tarda, como poco, un escaneo amplio (segundos): todas las conexiones a su ritmo."""
    return ips * puertos / max(1, ritmo)


class EscaneoPuertos:
    """Un escaneo de puertos de las IPs de los segmentos con «Escanear», menos las de las sondas: las escanea cada una
    en su segmento, y el de sus informes (sondas/aplica.py: EscaneoPuertosDeSonda, este mismo con lo que ha leído la
    sonda) lo apunta igual, firmado «Sonda <nombre>»."""
    QUE = 'Escaneo de puertos'
    autor = AUTOR           # así firma en el historial
    # quién pregunta qué hay en cada puerto y quién lee los certificados y las webs (None: identificacion.lee,
    # certificados.lee y webs.lee leen la red, con servicios.identifica, sondas.certificado y webs.lee_una); el de los
    # informes de una sonda, lo que ella ha leído (el central no se conecta a sus IPs)
    lector_servicios = None
    lector_certificados = None
    lector_webs = None

    def __init__(self, salida=print):
        self.out = salida
        self.ahora = timezone.now()
        self.nuevos, self.cerrados, self.reabiertos, self.accesos = [], [], [], []
        self.dns = []           # (IP, nombre de antes, nombre nuevo)
        self.servicios = None       # el Resultado de identificacion.lee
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

    def conocidos(self, ips):
        """{ip: {puertos}} de los TCP que ya se conocen abiertos (no Cerrados) en esas IPs."""
        from red.models import EstadoPuerto, Protocolo, PuertoAbierto
        por_id = {o.pk: ip for ip, o in ips.items()}
        salida = {ip: set() for ip in ips}
        for ip_id, puerto in (PuertoAbierto.objects.filter(ip_id__in=por_id, protocolo=Protocolo.TCP)
                              .exclude(estado=EstadoPuerto.CERRADO).values_list('ip_id', 'puerto')):
            salida[por_id[ip_id]].add(puerto)
        return salida

    def _lee(self, ips, puertos):
        """Lo que se lee de la red: ({ip: {puertos abiertos}}, {ip: nombre por DNS inverso}), con puertos = {ip: [los
        que se prueban en ella]}. El de los informes de una sonda, de su informe."""
        return sondas.abiertos(puertos), sondas.nombres_dns(list(ips))

    def _puertos_que_se_miran(self, ajustes):
        return lista_de_puertos(ajustes.puertos_escaner)

    def _hecho(self, ajustes):
        """Apunta cuándo ha sido el último escaneo (el de una sonda no: cada una lleva su cuenta)."""
        ajustes.ultimo_escaneo_puertos = self.ahora
        ajustes.save(update_fields=['ultimo_escaneo_puertos'])

    def ejecuta(self, ajustes):
        ips = self.objetivos()
        comunes = self._puertos_que_se_miran(ajustes)
        # y, en cada IP, los que ya se le conocen abiertos (los del escaneo amplio, los importados): si se cierran, se ve
        conocidos = self.conocidos(ips)
        puertos = {ip: sorted(set(comunes) | conocidos[ip]) for ip in ips}
        abiertos, nombres = self._lee(ips, puertos)
        vivas_hace = self.ahora - timedelta(hours=max(1, ajustes.frecuencia_puertos))
        with transaction.atomic():
            self._nombres_dns(ips, nombres)
            self._puertos(ips, puertos, abiertos, vivas_hace)
            self._hecho(ajustes)
        self.out(f'Escaneo de puertos: {len(ips)} IPs, {len(comunes)} puertos; {len(self.nuevos)} nuevos, '
                 f'{len(self.reabiertos)} reabiertos, {len(self.cerrados)} cerrados, {len(self.accesos)} accesos creados, '
                 f'{len(self.dns)} nombres DNS cambiados')
        self._despues(ips, abiertos)
        return self

    def _despues(self, ips, abiertos):
        """Lo que va después de apuntar los puertos, cada paso fuera de su transacción: qué hay en cada uno, sus
        certificados y sus webs (en ese orden: los certificados y las webs leen lo que se ha identificado)."""
        self._servicios(ips, abiertos)
        self._certificados(ips, abiertos)
        self._webs(ips, abiertos)

    def _servicios(self, ips, abiertos):
        """Qué hay en cada puerto abierto (escaner/identificacion.py): si falla, el escaneo de puertos ya está guardado
        y se dice en el resultado."""
        from . import identificacion
        try:
            self.servicios = identificacion.lee(ips, self.ahora, abiertos=abiertos,
                                                recien={p.pk for p in [*self.nuevos, *self.reabiertos]},
                                                sonda=self.lector_servicios, autor=self.autor)
        except Exception as e:      # noqa: BLE001 — los puertos ya están guardados: se cuenta y se sigue
            log.exception('%s: no se pudo identificar qué hay en los puertos', self.QUE)
            self.out(f'  !! No se pudo identificar qué hay en los puertos: {type(e).__name__}: {e}')
            return
        if self.servicios.puertos:
            self.out(self.servicios.texto())
        for donde, por_que in self.servicios.errores:
            self.out(f'  !! {donde}: {por_que}')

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
        """Apunta lo que se ha visto: puertos = los que se han probado, los mismos en todas las IPs o {ip: [puertos]}.
        Dentro de una transacción, con el cerrojo de la base que comparte con el escaneo amplio (CERROJO)."""
        from red.models import EstadoPuerto, PuertoAbierto
        if connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_xact_lock(%s)', [CERROJO])
        todos = None if isinstance(puertos, dict) else set(puertos)
        with pghistory.context(usuario=self.autor, motivo=self.QUE):
            for ip, o in ips.items():
                vistos = abiertos.get(ip, set())
                probados = todos if todos is not None else set(puertos.get(ip, ()))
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
                        # otro escaneo que empezó después puede haberlo visto ya (el amplio tarda horas)
                        p.ultima = max(p.ultima, self.ahora)
                        p.servicio = p.servicio or SERVICIOS.get(numero, '')
                        if p.estado == EstadoPuerto.CERRADO:
                            p.estado = EstadoPuerto.NUEVO
                            self.reabiertos.append(p)
                            avisa(p, 'abierto otra vez')
                        p.save()
                    self._acceso(o, numero)
                # cerrados: solo si la IP sigue viva (algún puerto abierto o ha respondido hace poco) y no lo ha visto
                # abierto otro escaneo que empezó después de este
                viva = bool(vistos) or (o.ultima_respuesta and o.ultima_respuesta >= vivas_hace)
                if viva:
                    for numero, p in conocidos.items():
                        if numero not in vistos and numero in probados and p.estado != EstadoPuerto.CERRADO \
                                and p.ultima <= self.ahora:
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


class EscaneoAmplio(EscaneoPuertos):
    """
    El escaneo amplio (`manage.py puertos --amplio`): como el de puertos, pero con todos los puertos TCP (o los de
    Ajustes), a un ritmo de conexiones por segundo (Ajustes) y sin DNS inverso. Apunta cuándo empezó antes de empezar:
    tarda horas y, si se para a medias, no vuelve a empezar cada hora. Lo que encuentra lo vigila después el de puertos
    (los que ya se conocen abiertos en cada IP).
    """
    QUE = 'Escaneo amplio'
    ESPERA = 1.0        # segundos que se espera a que un puerto acepte la conexión (en la misma red, sobra)

    def ejecuta(self, ajustes):
        ips = self.objetivos()
        puertos = lista_amplia(ajustes.puertos_amplio)
        ajustes.ultimo_escaneo_amplio = self.ahora
        ajustes.save(update_fields=['ultimo_escaneo_amplio'])
        segundos = duracion_amplio(len(ips), len(puertos), ajustes.ritmo_amplio)
        self.out(f'Escaneo amplio: {len(ips)} IPs, {len(puertos)} puertos a {ajustes.ritmo_amplio} por segundo '
                 f'(unos {_tiempo(segundos)})')
        abiertos = sondas.abiertos_a_ritmo(
            {ip: puertos for ip in ips}, ritmo=ajustes.ritmo_amplio, espera=self.ESPERA,
            al_avanzar=lambda hechas, total: self.out(f'  … {hechas} de {total} conexiones'))
        vivas_hace = timezone.now() - timedelta(hours=max(1, ajustes.frecuencia_puertos))
        with transaction.atomic():
            self._puertos(ips, puertos, abiertos, vivas_hace)
        self.out(f'Escaneo amplio: {sum(len(v) for v in abiertos.values())} abiertos; {len(self.nuevos)} nuevos, '
                 f'{len(self.reabiertos)} reabiertos, {len(self.cerrados)} cerrados, {len(self.accesos)} accesos '
                 'creados')
        self._despues(ips, abiertos)
        return self


def _tiempo(segundos):
    """«40 s», «12 min», «3 h 20 min»."""
    segundos = int(round(segundos))
    if segundos < 60:
        return f'{segundos} s'
    minutos = segundos // 60
    if minutos < 60:
        return f'{minutos} min'
    return f'{minutos // 60} h' + (f' {minutos % 60} min' if minutos % 60 else '')
