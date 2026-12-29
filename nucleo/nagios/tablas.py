"""
Las tablas fijas de la exportación a Nagios: las clases de equipo y sus grupos, las plantillas, las órdenes de
comprobación (solo las de los monitoring-plugins de serie), qué se comprueba en cada puerto y las macros de las claves
de SNMP. Solo constantes: lo que se exporta lo decide inventario.py.
"""
from collections import namedtuple

# todo lo que define la exportación empieza así, para no chocar con lo que ya haya en el servidor de Nagios
PREFIJO = 'inv-'

PERIODO = 'inv-24x7'
CONTACTOS = 'inv-avisos'
PLANTILLA_EQUIPO = 'inv-plantilla-equipo'
PLANTILLA_PUESTO = 'inv-plantilla-puesto'
PLANTILLA_WEB = 'inv-plantilla-web'
PLANTILLA_SERVICIO = 'inv-plantilla-servicio'
PLANTILLA_SNMP = 'inv-plantilla-snmp'
PLANTILLA_CERTIFICADO = 'inv-plantilla-certificado'
PLANTILLA_CERTIFICADO_AUTO = 'inv-plantilla-certificado-auto'

# días que faltan para que caduque un certificado: aviso y crítico (los que se renuevan solos, menos)
AVISO_CERTIFICADO = (30, 15)
AVISO_CERTIFICADO_AUTO = (20, 10)

# la clase de cada equipo: su grupo, el alias del grupo, su plantilla y si lleva los puertos que ha visto el escáner
# (en los puestos de usuario y los teléfonos, no: abren y cierran puertos sin parar). En el orden de los grupos
Clase = namedtuple('Clase', 'grupo alias plantilla puertos_del_escaner')
CLASES = {
    'switch': Clase('inv-switches', 'Switches', PLANTILLA_EQUIPO, True),
    'router': Clase('inv-routers', 'Routers', PLANTILLA_EQUIPO, True),
    'cortafuegos': Clase('inv-cortafuegos', 'Cortafuegos', PLANTILLA_EQUIPO, True),
    'vpn': Clase('inv-vpn', 'VPN', PLANTILLA_EQUIPO, True),
    'waf': Clase('inv-waf', 'WAF (cortafuegos de aplicaciones web)', PLANTILLA_EQUIPO, True),
    'otros-de-red': Clase('inv-otros-de-red', 'Otros equipos de red', PLANTILLA_EQUIPO, True),
    'wifi': Clase('inv-puntos-de-acceso', 'Puntos de acceso wifi', PLANTILLA_EQUIPO, True),
    'servidor': Clase('inv-servidores', 'Servidores', PLANTILLA_EQUIPO, True),
    'hipervisor': Clase('inv-hipervisores', 'Hipervisores', PLANTILLA_EQUIPO, True),
    'almacenamiento': Clase('inv-almacenamiento', 'Almacenamiento (NAS)', PLANTILLA_EQUIPO, True),
    'impresora': Clase('inv-impresoras', 'Impresoras', PLANTILLA_EQUIPO, True),
    'sai': Clase('inv-sai', 'SAI', PLANTILLA_EQUIPO, True),
    'camara': Clase('inv-camaras', 'Cámaras IP', PLANTILLA_EQUIPO, True),
    'telefono': Clase('inv-telefonos', 'Teléfonos IP', PLANTILLA_PUESTO, False),
    'otro-dispositivo': Clase('inv-otros-dispositivos', 'Otros dispositivos', PLANTILLA_EQUIPO, True),
    'puesto': Clase('inv-puestos', 'Puestos de usuario (PCs, portátiles, tablets y móviles)', PLANTILLA_PUESTO, False),
    'sin-categoria': Clase('inv-sin-categoria', 'Sin categoría', PLANTILLA_EQUIPO, True),
}

# el icono de la categoría (nucleo/iconos.py, el de una física) -> la clase; si no está, la del tipo de la categoría
ICONO_A_CLASE = {
    'ti-topology-star-3': 'switch',
    'ti-router': 'router',
    'ti-wall': 'cortafuegos',
    'ti-lock-access': 'vpn',
    'ti-shield-check': 'waf',
    'ti-wifi': 'wifi',
    'ti-network': 'otros-de-red',
    'ti-server': 'servidor',
    'ti-server-2': 'hipervisor',
    'ti-database': 'almacenamiento',
    'ti-printer': 'impresora',
    'ti-battery-charging': 'sai',
    'ti-device-cctv': 'camara',
    'ti-phone': 'telefono',
    'ti-devices-pc': 'puesto',
    'ti-device-laptop': 'puesto',
    'ti-device-tablet': 'puesto',
    'ti-box': 'puesto',
    'ti-device-ipad-horizontal': 'puesto',
    'ti-device-mobile': 'puesto',
    'ti-device-desktop': 'puesto',
    'ti-cpu': 'otro-dispositivo',
    'ti-device-unknown': 'sin-categoria',
}
TIPO_A_CLASE = {'usuario': 'puesto', 'servidor': 'servidor', 'red': 'otros-de-red', 'dispositivo': 'otro-dispositivo'}

# los equipos por los que pasa el tráfico hacia otros (los padres de la red); con los puntos de acceso, los de red
TRANSITO = frozenset({'switch', 'router', 'cortafuegos', 'vpn', 'waf', 'otros-de-red'})
DE_RED = TRANSITO | {'wifi'}

# los grupos fijos: (nombre, alias)
GRUPO_DE_RED = ('inv-equipos-de-red', 'Equipos de red')
GRUPO_VIRTUALES = ('inv-virtuales', 'Máquinas virtuales')
GRUPO_WEBS = ('inv-webs', 'Webs de las aplicaciones y certificados')
GRUPO_PUERTOS = ('inv-puertos', 'Puertos abiertos y de los despliegues')
GRUPO_URLS = ('inv-urls', 'URL de las aplicaciones')
GRUPO_CERTIFICADOS = ('inv-certificados', 'Caducidad de los certificados')
GRUPO_SNMP = ('inv-snmp', 'SNMP')
# los que salen de lo que hay en el inventario: el prefijo y, detrás, el nombre de la sede, la aplicación...
GRUPO_SEDE = 'inv-sede-'
GRUPO_SO = 'inv-so-'
GRUPO_CRITICIDAD = 'inv-criticidad-'
GRUPO_VRF = 'inv-vrf-'
GRUPO_APLICACION = 'inv-app-'

# las plantillas, el periodo y el grupo de contactos (00-plantillas.cfg): (tipo, [(directiva, valor)]). Los equipos
# avisan de caído y de recuperado, no de inalcanzable: de lo que queda detrás de un padre caído avisa el padre
PLANTILLAS = [
    ('timeperiod', [('timeperiod_name', PERIODO), ('alias', 'Siempre (inventario)'),
                    *((dia, '00:00-24:00') for dia in ('sunday', 'monday', 'tuesday', 'wednesday', 'thursday',
                                                         'friday', 'saturday'))]),
    ('contactgroup', [('contactgroup_name', CONTACTOS), ('alias', 'Avisos del inventario')]),
    ('host', [('name', PLANTILLA_EQUIPO), ('check_command', 'inv-ping'), ('max_check_attempts', '3'),
              ('check_interval', '5'), ('retry_interval', '1'), ('check_period', PERIODO),
              ('notification_interval', '60'), ('notification_period', PERIODO), ('notification_options', 'd,r'),
              ('contact_groups', CONTACTOS), ('register', '0')]),
    ('host', [('name', PLANTILLA_PUESTO), ('use', PLANTILLA_EQUIPO), ('check_interval', '15'),
              ('notifications_enabled', '0'), ('register', '0')]),
    ('host', [('name', PLANTILLA_WEB), ('use', PLANTILLA_EQUIPO), ('check_command', 'inv-vivo-tcp'),
              ('register', '0')]),
    ('service', [('name', PLANTILLA_SERVICIO), ('max_check_attempts', '3'), ('check_interval', '5'),
                 ('retry_interval', '1'), ('check_period', PERIODO), ('notification_interval', '60'),
                 ('notification_period', PERIODO), ('notification_options', 'w,u,c,r'),
                 ('contact_groups', CONTACTOS), ('register', '0')]),
    ('service', [('name', PLANTILLA_SNMP), ('use', PLANTILLA_SERVICIO), ('check_interval', '10'),
                 ('register', '0')]),
    ('service', [('name', PLANTILLA_CERTIFICADO), ('use', PLANTILLA_SERVICIO), ('check_interval', '720'),
                 ('retry_interval', '60'), ('notification_interval', '1440'),
                 ('_CERT_AVISO', str(AVISO_CERTIFICADO[0])), ('_CERT_CRITICO', str(AVISO_CERTIFICADO[1])),
                 ('register', '0')]),
    ('service', [('name', PLANTILLA_CERTIFICADO_AUTO), ('use', PLANTILLA_CERTIFICADO),
                 ('_CERT_AVISO', str(AVISO_CERTIFICADO_AUTO[0])), ('_CERT_CRITICO', str(AVISO_CERTIFICADO_AUTO[1])),
                 ('register', '0')]),
]

# el contador de tiempo encendido (sysUpTime, en centésimas de segundo): menos de una hora es que se ha reiniciado el
# equipo o su agente SNMP (en un servidor, snmpd; en un switch o un router, el agente es parte del equipo)
OID_ENCENDIDO = '1.3.6.1.2.1.1.3.0'
_SNMP = f'-o {OID_ENCENDIDO} -w 360000: -l Encendido'
# lo que vale en una web que pide entrar (su URL lleva usuario, que no sale del inventario): 2xx, 3xx y 401; con -e,
# cualquier otra respuesta es crítico
_PIDE_ENTRAR = '-e 200,201,202,203,204,205,206,300,301,302,303,304,307,308,401'

# las órdenes de comprobación (01-comandos.cfg), en este orden: (nombre, línea). Las claves de SNMP llegan en los
# argumentos como macros $USERn$ (las del resource.cfg de Nagios), entre comillas simples; la IP, también como
# argumento: check_snmp le pone el puerto detrás («IP:161») y una IPv6 tiene que ir entre corchetes. Los
# certificados, con check_tcp: solo la conexión TLS, que vale en cualquier puerto (check_http y check_curl piden
# además una web)
COMANDOS = [
    ('inv-ping', '$USER1$/check_ping -H $HOSTADDRESS$ -w 3000.0,80% -c 5000.0,100% -p 5'),
    ('inv-vivo-tcp', '$USER1$/check_tcp -H $HOSTADDRESS$ -p $_HOSTPUERTO$'),
    ('inv-tcp', '$USER1$/check_tcp -H $ARG1$ -p $ARG2$'),
    ('inv-tcp-tls', '$USER1$/check_tcp -H $ARG1$ -p $ARG2$ -S'),
    ('inv-tcp-tls-sni', '$USER1$/check_tcp -H $ARG1$ -p $ARG2$ -S --sni=$ARG3$'),
    ('inv-ssh', '$USER1$/check_ssh -H $ARG1$ -p $ARG2$'),
    ('inv-ftp', '$USER1$/check_ftp -H $ARG1$ -p $ARG2$'),
    ('inv-smtp', '$USER1$/check_smtp -H $ARG1$ -p $ARG2$'),
    ('inv-pop', '$USER1$/check_pop -H $ARG1$ -p $ARG2$'),
    ('inv-pop-tls', '$USER1$/check_pop -H $ARG1$ -p $ARG2$ -S'),
    ('inv-pop-tls-sni', '$USER1$/check_pop -H $ARG1$ -p $ARG2$ -S --sni=$ARG3$'),
    ('inv-imap', '$USER1$/check_imap -H $ARG1$ -p $ARG2$'),
    ('inv-imap-tls', '$USER1$/check_imap -H $ARG1$ -p $ARG2$ -S'),
    ('inv-imap-tls-sni', '$USER1$/check_imap -H $ARG1$ -p $ARG2$ -S --sni=$ARG3$'),
    ('inv-dns', '$USER1$/check_dns -H $ARG2$ -s $ARG1$'),
    ('inv-ldap', "$USER1$/check_ldap -H $ARG1$ -p $ARG2$ -b '' -3"),
    ('inv-ntp', '$USER1$/check_ntp_time -H $ARG1$ -w 0.5 -c 1'),
    ('inv-http', '$USER1$/check_http -I $ARG1$ -p $ARG2$ -e HTTP/'),
    ('inv-https', '$USER1$/check_http -I $ARG1$ -p $ARG2$ -S -e HTTP/'),
    ('inv-https-sni', '$USER1$/check_http -H $ARG3$ -I $ARG1$ -p $ARG2$ -S --sni -e HTTP/'),
    ('inv-web', "$USER1$/check_http -H $ARG1$ -p $ARG2$ -u '$ARG3$'"),
    ('inv-web-tls', "$USER1$/check_http -H $ARG1$ -p $ARG2$ -u '$ARG3$' -S --sni"),
    ('inv-web-tls-ip', "$USER1$/check_http -H $ARG1$ -p $ARG2$ -u '$ARG3$' -S"),
    ('inv-web-usuario', f"$USER1$/check_http -H $ARG1$ -p $ARG2$ -u '$ARG3$' {_PIDE_ENTRAR}"),
    ('inv-web-tls-usuario', f"$USER1$/check_http -H $ARG1$ -p $ARG2$ -u '$ARG3$' -S --sni {_PIDE_ENTRAR}"),
    ('inv-web-tls-ip-usuario', f"$USER1$/check_http -H $ARG1$ -p $ARG2$ -u '$ARG3$' -S {_PIDE_ENTRAR}"),
    ('inv-certificado', '$USER1$/check_tcp -H $ARG2$ -p $ARG3$ -S --sni=$ARG1$ '
                        '-D $_SERVICECERT_AVISO$,$_SERVICECERT_CRITICO$'),
    ('inv-certificado-ip', '$USER1$/check_tcp -H $ARG1$ -p $ARG2$ -S -D $_SERVICECERT_AVISO$,$_SERVICECERT_CRITICO$'),
    ('inv-snmp-v2c', f"$USER1$/check_snmp -H '$ARG1$' -p $ARG2$ -P 2c -C '$ARG3$' {_SNMP}"),
    ('inv-snmp-v3', f"$USER1$/check_snmp -H '$ARG1$' -p $ARG2$ -P 3 -L noAuthNoPriv -U '$ARG3$' {_SNMP}"),
    ('inv-snmp-v3-auth', f"$USER1$/check_snmp -H '$ARG1$' -p $ARG2$ -P 3 -L authNoPriv -U '$ARG3$' -a $ARG4$ "
                         f"-A '$ARG5$' {_SNMP}"),
    ('inv-snmp-v3-priv', f"$USER1$/check_snmp -H '$ARG1$' -p $ARG2$ -P 3 -L authPriv -U '$ARG3$' -a $ARG4$ "
                         f"-A '$ARG5$' -x $ARG6$ -X '$ARG7$' {_SNMP}"),
]

# puerto TCP -> (cómo se llama, la orden que lo comprueba). Los que no están, con el servicio que les puso el escáner
# (o «TCP») y que acepten conexiones (inv-tcp). El 53, con inv-dns si se sabe el nombre de la máquina (si no, inv-tcp
# si está abierto por TCP). LDAPS, como los demás con TLS: check_ldap -S pide un certificado de una CA en la que
# confíe el servidor de Nagios y con la IP entre sus nombres, y daría crítico siempre con los de una CA interna
_HTTP = ('HTTP', 'inv-tcp')
_HTTPS = ('HTTPS', 'inv-tcp-tls')
PUERTOS_TCP = {
    20: ('FTP datos', 'inv-tcp'), 21: ('FTP', 'inv-ftp'), 22: ('SSH', 'inv-ssh'), 23: ('Telnet', 'inv-tcp'),
    25: ('SMTP', 'inv-smtp'), 53: ('DNS', 'inv-dns'), 80: ('HTTP', 'inv-http'), 88: ('Kerberos', 'inv-tcp'),
    110: ('POP3', 'inv-pop'), 111: ('RPC', 'inv-tcp'), 135: ('RPC Windows', 'inv-tcp'), 139: ('NetBIOS', 'inv-tcp'),
    143: ('IMAP', 'inv-imap'), 179: ('BGP', 'inv-tcp'), 389: ('LDAP', 'inv-ldap'), 443: ('HTTPS', 'inv-https'),
    445: ('SMB', 'inv-tcp'), 465: ('SMTPS', 'inv-tcp-tls'), 514: ('Syslog', 'inv-tcp'), 515: ('LPD', 'inv-tcp'),
    548: ('AFP', 'inv-tcp'), 554: ('RTSP', 'inv-tcp'), 587: ('SMTP', 'inv-smtp'), 631: ('IPP', 'inv-tcp'),
    636: ('LDAPS', 'inv-tcp-tls'), 873: ('Rsync', 'inv-tcp'), 902: ('VMware', 'inv-tcp'),
    993: ('IMAPS', 'inv-imap-tls'), 995: ('POP3S', 'inv-pop-tls'), 1080: ('SOCKS', 'inv-tcp'),
    1433: ('SQL Server', 'inv-tcp'), 1521: ('Oracle', 'inv-tcp'), 1723: ('PPTP', 'inv-tcp'), 1883: ('MQTT', 'inv-tcp'),
    2049: ('NFS', 'inv-tcp'), 2179: ('Hyper-V', 'inv-tcp'), 2375: ('Docker', 'inv-tcp'),
    2376: ('Docker', 'inv-tcp-tls'), 3000: _HTTP, 3128: ('Proxy', 'inv-tcp'), 3268: ('LDAP', 'inv-ldap'),
    3269: ('LDAPS', 'inv-tcp-tls'), 3306: ('MySQL', 'inv-tcp'), 3389: ('RDP', 'inv-tcp'), 4443: _HTTPS, 5000: _HTTP,
    5060: ('SIP', 'inv-tcp'), 5061: ('SIPS', 'inv-tcp-tls'), 5432: ('PostgreSQL', 'inv-tcp'),
    5601: ('Kibana', 'inv-tcp'), 5666: ('NRPE', 'inv-tcp'), 5900: ('VNC', 'inv-tcp'), 5985: ('WinRM', 'inv-tcp'),
    5986: ('WinRM', 'inv-tcp-tls'), 6379: ('Redis', 'inv-tcp'), 6443: ('Kubernetes', 'inv-tcp-tls'), 7443: _HTTPS,
    8000: _HTTP, 8006: ('Proxmox', 'inv-tcp-tls'), 8008: _HTTP, 8080: _HTTP, 8081: _HTTP,
    8086: ('InfluxDB', 'inv-tcp'), 8088: _HTTP, 8443: _HTTPS, 8888: _HTTP, 9000: _HTTP, 9090: _HTTP,
    9100: ('Impresora', 'inv-tcp'), 9200: ('Elasticsearch', 'inv-tcp'), 9443: _HTTPS, 10000: ('Webmin', 'inv-tcp'),
    10050: ('Zabbix', 'inv-tcp'), 10051: ('Zabbix', 'inv-tcp'), 10443: _HTTPS, 11211: ('Memcached', 'inv-tcp'),
    27017: ('MongoDB', 'inv-tcp'), 50000: _HTTP,
    # los de aplicaciones y plataformas (los del escáner: escaner/puertos.py SERVICIOS); con TLS, los que lo llevan
    # siempre (AMQPS, MQTT con TLS, el kubelet)
    1099: ('Java RMI', 'inv-tcp'), 2181: ('Zookeeper', 'inv-tcp'), 2379: ('etcd', 'inv-tcp'),
    2380: ('etcd', 'inv-tcp'), 4040: _HTTP, 4848: ('GlassFish', 'inv-tcp'), 5005: ('JDWP', 'inv-tcp'),
    5044: ('Logstash', 'inv-tcp'), 5671: ('AMQPS', 'inv-tcp-tls'), 5672: ('AMQP', 'inv-tcp'), 5984: _HTTP,
    6380: ('Redis', 'inv-tcp'), 7001: ('WebLogic', 'inv-tcp'), 7199: ('Cassandra', 'inv-tcp'), 7474: _HTTP,
    7687: ('Neo4j', 'inv-tcp'), 8009: ('AJP', 'inv-tcp'), 8109: ('AJP', 'inv-tcp'), 8161: _HTTP,
    8500: ('Consul', 'inv-tcp'), 8761: _HTTP, 8880: ('WebSphere', 'inv-tcp'), 8883: ('MQTT', 'inv-tcp-tls'),
    8983: ('Solr', 'inv-tcp'), 9042: ('Cassandra', 'inv-tcp'), 9092: ('Kafka', 'inv-tcp'),
    9093: ('Alertmanager', 'inv-tcp'), 9300: ('Elasticsearch', 'inv-tcp'), 10250: ('Kubelet', 'inv-tcp-tls'),
    10255: ('Kubelet', 'inv-tcp'), 15672: ('RabbitMQ', 'inv-tcp'), 26379: ('Redis Sentinel', 'inv-tcp'),
    61616: ('ActiveMQ', 'inv-tcp'),
}
# puerto UDP -> (cómo se llama, la orden): el resto no se puede comprobar con los plugins de serie (se cuentan)
PUERTOS_UDP = {53: ('DNS', 'inv-dns'), 123: ('NTP', 'inv-ntp')}
# el de SNMP ya tiene su servicio (SNMP), con el perfil de acceso: no se cuenta como uno que no se vigila
UDP_CON_OTRO_SERVICIO = frozenset({161})
# los que suelen ir por UDP (DHCP, TFTP, NTP, SNMP, IPsec, syslog, RADIUS, OpenVPN, WireGuard...): un despliegue, que
# no dice el protocolo, en uno de ellos solo se vigila por TCP si el escáner lo ha visto abierto por TCP en esa
# máquina; si no, el 123 con inv-ntp y el resto, en «Lo que no va»
SUELEN_SER_UDP = frozenset({67, 68, 69, 123, 137, 138, 161, 162, 500, 514, 520, 1194, 1812, 1813, 1900, 2055, 3478,
                            4500, 4789, 5353, 6343, 51820})
# los que llevan TLS: donde se mira el certificado instalado en una máquina si no tiene el 443
ORDENES_CON_TLS = frozenset({'inv-https', 'inv-tcp-tls', 'inv-imap-tls', 'inv-pop-tls'})
# las mismas, con el nombre de la máquina para la conexión TLS (SNI), si se sabe: un argumento más
CON_SNI = {'inv-https': 'inv-https-sni', 'inv-tcp-tls': 'inv-tcp-tls-sni', 'inv-imap-tls': 'inv-imap-tls-sni',
           'inv-pop-tls': 'inv-pop-tls-sni'}
PUERTOS_CON_TLS = frozenset(p for p, (_, orden) in PUERTOS_TCP.items() if orden in ORDENES_CON_TLS)
# con qué puerto se sabe si responde una máquina que no responde al ping (si tiene varios abiertos)
PREFERIDOS_PARA_VIVO = (22, 443, 80, 3389, 445, 9100)

# las claves de SNMP: cada perfil tiene tres macros $USERn$ seguidas, desde la 201 (Nagios llega a la 256). La primera
# la guarda el perfil (PerfilAcceso.macro_nagios): la recibe al guardarse y no cambia mientras siga siendo SNMP
PRIMERA_MACRO = 201
MACROS_POR_PERFIL = 3
MAX_PERFILES = 18
# la autenticación y el cifrado de un perfil (descubrimiento) -> como los pide check_snmp (snmpget). AES-192 y AES-256,
# con la clave como la calcula el inventario (la variante «-C» de net-snmp); 3DES no lo admite check_snmp
AUTENTICACION = {'MD5': 'MD5', 'SHA': 'SHA', 'SHA224': 'SHA-224', 'SHA256': 'SHA-256', 'SHA384': 'SHA-384',
                 'SHA512': 'SHA-512'}
CIFRADO = {'DES': 'DES', 'AES': 'AES', 'AES192': 'AES-192-C', 'AES256': 'AES-256-C'}

# lo largo de los textos (los nombres de los objetos, LARGO_NOMBRE detrás del prefijo)
LARGO_ALIAS = 200
LARGO_VISIBLE = 150
LARGO_NOTAS = 300
LARGO_DESCRIPCION = 80
LARGO_NOMBRE = 60
# las listas del LEEME.txt: hasta aquí y «… y N más»
MAX_LINEAS = 200
