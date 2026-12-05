#!/bin/bash
# Prueba de verdad del cortafuegos y la guarda de capa 2 con un servidor de varias IPs y rutas estáticas (docs/
# bastionado.md, «Un servidor con varias IPs y rutas estáticas»). Para un equipo de pruebas con root, nft, ip y
# python3: no toca la red del equipo, lo monta todo en espacios de red (netns) propios que borra al terminar.
#
#   sudo bash prueba_varias_ips.sh
#
# Monta un «switch» con el servidor (la IP principal y dos secundarias en la misma tarjeta), un puesto de la
# administración, uno de usuario en la red de la principal y otro en la de una secundaria (que llega a la principal por
# el cortafuegos), un equipo de una red secundaria y dos routers: el cortafuegos (las rutas estáticas van por él) y
# otro router por el que vuelve un equipo de lejos (ruta asimétrica). Detrás del servidor, dos «contenedores» en un
# puente br-* como los de Docker: la web publicada en el 443 y el de lecturas. Genera el bastionado DENTRO del servidor
# (--genera: ve sus tarjetas e IPs), carga el cortafuegos y la guarda y prueba lo que debe pasar y lo que no. Cada
# equipo contesta con su nombre: lo que llega tiene que ser de quien debe (no de otro que lo haya cogido por el camino).
# Al final, el cortafuegos de la prueba pasa a ser con estado, como suele ser el de la organización: lo que va por él y
# vuelve por otro camino deja de llegar por TCP. Eso es de la red, no del bastionado (docs/bastionado.md).
# Solo direcciones de documentación. Sale con 0 si todo va como debe, 1 si algo no y 77 si no se puede probar aquí.
set -uo pipefail
BASTIONADO=$(cd "$(dirname "$0")" && pwd)
P=bp$$
CARPETA=$(mktemp -d)
for orden in ip nft python3; do
  command -v "$orden" >/dev/null || { echo "Sin $orden: no se puede probar aquí" >&2; exit 77; }
done
[ "$(id -u)" = 0 ] || { echo "Hace falta root (espacios de red)" >&2; exit 77; }
ns() { ip netns exec "$P-$1" "${@:2}"; }
EQUIPOS="sw srv adm usr usr2 dev2 fw rt2 lejos web lec"
limpia() {
  pkill -f "escucha-$P" 2>/dev/null
  for n in $EQUIPOS; do ip netns del "$P-$n" 2>/dev/null; done
  rm -rf "$CARPETA"
}
trap limpia EXIT
ip netns add "$P-sw" 2>/dev/null || { echo "No se pueden crear espacios de red aquí" >&2; exit 77; }
for n in $EQUIPOS; do
  [ "$n" = sw ] || ip netns add "$P-$n" || exit 77
  ns "$n" ip link set lo up
done
par() {   # par NETNS1 NOMBRE1 NETNS2 NOMBRE2: un cable entre dos equipos
  ip link add "${P}t" type veth peer name "${P}u" || exit 77
  ip link set "${P}t" netns "$P-$1"; ip link set "${P}u" netns "$P-$3"
  ns "$1" ip link set "${P}t" name "$2"; ns "$3" ip link set "${P}u" name "$4"
  ns "$1" ip link set "$2" up; ns "$3" ip link set "$4" up
}
puente() {   # puente NETNS NOMBRE: un switch dentro de un equipo
  ns "$1" ip link add "$2" type bridge
  ns "$1" ip link set "$2" up
}
puente sw br0
n=10
for equipo in srv adm usr usr2 dev2 fw rt2; do
  par "$equipo" eth0 sw "p$equipo"
  ns sw ip link set "p$equipo" master br0
  ns "$equipo" ip link set eth0 address "02:00:00:00:00:$n"
  n=$((n + 1))
done
# el servidor: la principal y dos secundarias en la misma tarjeta; rutas estáticas por el cortafuegos y por otro router
ns srv ip addr add 192.0.2.10/24 dev eth0
ns srv ip addr add 198.51.100.10/25 dev eth0
ns srv ip addr add 203.0.113.10/26 dev eth0
ns srv ip route add 203.0.113.128/25 via 192.0.2.1
ns srv ip route add 198.51.100.128/25 via 192.0.2.254
ns srv sysctl -qw net.ipv4.ip_forward=1
ns adm ip addr add 192.0.2.20/24 dev eth0
ns adm ip route add 198.51.100.0/25 dev eth0           # para probar a entrar por una secundaria (el mismo cable)
ns usr ip addr add 192.0.2.150/24 dev eth0
ns usr ip route add 198.51.100.0/25 dev eth0
# un usuario de la red de una secundaria: su puerta es el cortafuegos, que también tiene IP en esa red
ns usr2 ip addr add 198.51.100.30/25 dev eth0
ns usr2 ip route add default via 198.51.100.1
ns dev2 ip addr add 198.51.100.20/25 dev eth0
ns dev2 ip route add 192.0.2.0/24 dev eth0
ns fw ip addr add 192.0.2.1/24 dev eth0
ns fw ip addr add 198.51.100.1/25 dev eth0
ns rt2 ip addr add 192.0.2.254/24 dev eth0
ns rt2 ip route add 203.0.113.0/26 dev eth0
ns rt2 ip route add 198.51.100.0/25 dev eth0
# «lejos» (203.0.113.130): se llega por el cortafuegos y vuelve por el otro router
par fw eth1 lejos eth0
par rt2 eth1 lejos eth1
ns fw ip addr add 203.0.113.129/25 dev eth1
ns rt2 ip addr add 203.0.113.140/25 dev eth1
ns lejos ip addr add 203.0.113.130/25 dev eth0
ns lejos ip addr add 203.0.113.141/25 dev eth1
ns lejos ip route add default via 203.0.113.140 dev eth1 src 203.0.113.130   # contesta siempre con la .130
# los routers no mandan redirecciones ICMP (el de la red secundaria le diría a usr2 que vaya directo a la principal)
for equipo in fw rt2 lejos; do
  ns "$equipo" sysctl -qw net.ipv4.ip_forward=1 net.ipv4.conf.all.rp_filter=0 net.ipv4.conf.default.rp_filter=0 \
    net.ipv4.conf.eth0.rp_filter=0 net.ipv4.conf.eth1.rp_filter=0 net.ipv4.conf.all.send_redirects=0 \
    net.ipv4.conf.eth0.send_redirects=0
done
# «Docker»: la web (10.254.250.11) y lecturas (10.254.250.132) en un puente br-*, la web publicada en el 443 de todas
# las IPs (como con IP_SERVICIO vacío: el cortafuegos es el que deja solo la principal) y la salida con masquerade.
# Como Docker, solo lo que va a una IP del propio servidor (-m addrtype --dst-type LOCAL): lo que lecturas manda al 443
# de un cortafuegos de fuera sale, no va a la web
puente srv br-prueba1
ns srv ip addr add 10.254.250.1/24 dev br-prueba1
for c in web:10.254.250.11 lec:10.254.250.132; do
  par srv "v${c%%:*}" "${c%%:*}" eth0
  ns srv ip link set "v${c%%:*}" master br-prueba1
  ns "${c%%:*}" ip addr add "${c#*:}/24" dev eth0
  ns "${c%%:*}" ip route add default via 10.254.250.1
done
ns srv nft -f - <<'EOF' || exit 1
table ip docker_prueba {
	chain pre { type nat hook prerouting priority dstnat; fib daddr type local tcp dport 443 dnat to 10.254.250.11:443; }
	chain post { type nat hook postrouting priority srcnat; ip saddr 10.254.250.0/24 oifname "eth0" masquerade; }
}
EOF
# lo que escucha: el «SSH» del servidor (en todas las IPs: lo que se mira es el cortafuegos), la web, el puerto 80 de
# los equipos, su SNMP (UDP 161) y la API de lejos (443). Cada uno contesta con el nombre de su equipo
escucha() {   # escucha NETNS PUERTO [udp]
  ns "$1" python3 -c "import socket, sys
nombre = sys.argv[3].encode()
if sys.argv[2] == 'udp':
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('0.0.0.0', $2))
    while True:
        d, a = s.recvfrom(100); s.sendto(nombre, a)
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('0.0.0.0', $2)); s.listen(50)
while True:
    c, _ = s.accept()
    try:
        c.sendall(nombre)
    except OSError:
        pass
    c.close()" "escucha-$P" "${3:-tcp}" "$1" >/dev/null 2>&1 &
}
escucha srv 22; escucha web 443; escucha dev2 80; escucha lejos 80; escucha lejos 22; escucha lejos 443
escucha dev2 161 udp; escucha lejos 161 udp
sleep 1

# el bastionado, generado dentro del servidor con el ejemplo y su red, y cargado en él
CONF=$CARPETA/bastionado.conf
sed -e 's|^IP_PRINCIPAL=.*|IP_PRINCIPAL="192.0.2.10"|' \
    -e 's|^IPS_SECUNDARIAS=.*|IPS_SECUNDARIAS="198.51.100.10/25 203.0.113.10/26"|' \
    -e 's|^RUTAS=.*|RUTAS="203.0.113.128/25:192.0.2.1 198.51.100.128/25:192.0.2.254"|' \
    -e 's|^REDES_USUARIOS=.*|REDES_USUARIOS="192.0.2.128/25 198.51.100.30"|' \
    -e 's|^RANGOS_ESCANEO=.*|RANGOS_ESCANEO="198.51.100.0/25 203.0.113.0/26 203.0.113.128/25"|' \
    -e 's|^RANGOS_SNMP=.*|RANGOS_SNMP="198.51.100.0/25 203.0.113.128/25"|' \
    -e 's|^RANGOS_API=.*|RANGOS_API="203.0.113.130"|' \
    "$BASTIONADO/bastionado.conf.ejemplo" > "$CONF"
ns srv env BASTIONADO_CONF="$CONF" bash "$BASTIONADO/aplica_bastionado.sh" --genera "$CARPETA/gen" >/dev/null || exit 1
ns srv nft -f "$CARPETA/gen/etc/bastionado/cortafuegos-a-prueba.nft" || exit 1
ns srv nft -f "$CARPETA/gen/etc/bastionado/guarda-l2-a-prueba.nft" || exit 1

BIEN=0 MAL=0
resultado() {   # resultado DESCRIPCIÓN ESPERADO SALE
  if [ "$3" = "$2" ]; then BIEN=$((BIEN + 1)); echo "bien  $1 ($3)"
  else MAL=$((MAL + 1)); echo "MAL   $1 (sale «$3», se esperaba «$2»)"; fi
}
# «si» si contesta QUIEN (el equipo al que se quiere llegar), «otro: NOMBRE» si contesta otro (lo ha cogido algo por el
# camino) y «no» si no contesta nadie
prueba() {   # prueba DESCRIPCIÓN ESPERADO(si|no) NETNS tcp|udp IP PUERTO QUIEN [IP_ORIGEN]
  local r
  r=$(ns "$3" python3 -c "import socket, sys
_, proto, ip, puerto, quien, origen = sys.argv
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM if proto == 'udp' else socket.SOCK_STREAM); s.settimeout(2)
if origen: s.bind((origen, 0))
try:
    if proto == 'udp':
        s.sendto(b'x', (ip, int(puerto))); d = s.recvfrom(100)[0]
    else:
        s.connect((ip, int(puerto))); d = s.recv(100)
except OSError:
    d = b''
d = d.decode(errors='replace')
print('no' if not d else 'si' if d == quien else 'otro: ' + d)" "$4" "$5" "$6" "$7" "${8:-}" 2>/dev/null)
  resultado "$1" "$2" "${r:-no}"
}
prueba "administración → SSH en la IP principal" si adm tcp 192.0.2.10 22 srv
prueba "administración → SSH en una secundaria" no adm tcp 198.51.100.10 22 srv
prueba "usuario → web (443) en la IP principal" si usr tcp 192.0.2.10 443 web
prueba "usuario → web (443) en una secundaria" no usr tcp 198.51.100.10 443 web
prueba "usuario → SSH en la IP principal" no usr tcp 192.0.2.10 22 srv
prueba "equipo de una red secundaria → SSH en la secundaria" no dev2 tcp 198.51.100.10 22 srv
# por el cortafuegos (sin estado, aquí) y la respuesta directa por el cable: el servidor tiene IP en la red de usr2
prueba "usuario de una red secundaria → web (443) en la IP principal, por el cortafuegos" si usr2 tcp 192.0.2.10 443 web
prueba "usuario de una red secundaria → web (443) en la secundaria" no usr2 tcp 198.51.100.10 443 web
prueba "escáner (root) → equipo de una red secundaria, desde la secundaria" si srv tcp 198.51.100.20 80 dev2
prueba "escáner (root) → equipo detrás del cortafuegos (vuelve por el otro router)" si srv tcp 203.0.113.130 80 lejos
prueba "escáner (root) → equipo detrás del cortafuegos, saliendo con una secundaria" si srv tcp 203.0.113.130 80 lejos \
  203.0.113.10
prueba "lecturas → SNMP de un equipo de una red secundaria" si lec udp 198.51.100.20 161 dev2
prueba "lecturas → SNMP del equipo detrás del cortafuegos" si lec udp 203.0.113.130 161 lejos
prueba "lecturas → API (443) del equipo detrás del cortafuegos" si lec tcp 203.0.113.130 443 lejos
prueba "lecturas → SSH del equipo detrás del cortafuegos" no lec tcp 203.0.113.130 22 lejos
# ARP hecho a mano (AF_PACKET, como arp-scan): con una IP del servidor sale; con otra, la guarda lo tira
arp() {   # arp IP_ORIGEN IP_DESTINO: «sale» o el error
  ns srv python3 -c "import socket, sys
mac = bytes.fromhex(open('/sys/class/net/eth0/address').read().strip().replace(':', ''))
o, d = socket.inet_aton(sys.argv[1]), socket.inet_aton(sys.argv[2])
t = b'\xff' * 6 + mac + b'\x08\x06' + b'\x00\x01\x08\x00\x06\x04\x00\x01' + mac + o + b'\x00' * 6 + d
s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW); s.bind(('eth0', 0))
try:
    s.send(t); print('sale')
except OSError as e:
    print('no sale:', e.strerror)" "$1" "$2"
}
for caso in 192.0.2.10:192.0.2.20 198.51.100.10:198.51.100.20 203.0.113.10:203.0.113.20; do
  resultado "ARP del escáner desde ${caso%%:*}" sale "$(arp "${caso%%:*}" "${caso#*:}")"
done
r=$(arp 198.51.100.99 198.51.100.20)
resultado "ARP desde una IP que no es del servidor" "no sale" "${r%%:*}"
# el ARP del propio núcleo desde una secundaria: el equipo de esa red aprende la MAC del servidor
ns dev2 ip neigh flush all; ns srv ip neigh flush all
prueba "escáner (root) → equipo de una red secundaria, otra vez y sin caché ARP" si srv tcp 198.51.100.20 80 dev2 \
  198.51.100.10
r=no; ns dev2 ip neigh show 198.51.100.10 | grep -q lladdr && r=si
resultado "el equipo de la red secundaria ve al servidor por ARP" si "$r"

# el cortafuegos, con estado (tira lo que no casa con una conexión que ha visto empezar): lo que va por él y vuelve
# por otro camino solo lo ve en un sentido y corta el TCP. No es del bastionado (sin él pasa lo mismo): es la red, y
# lo que dicen el aviso de los dos scripts y docs/bastionado.md
ns fw nft -f - <<'EOF' || exit 1
table inet con_estado {
	chain reenvio {
		type filter hook forward priority filter; policy accept;
		ct state invalid drop
	}
}
EOF
prueba "con estado: usuario → web (443) en la IP principal (el mismo cable)" si usr tcp 192.0.2.10 443 web
prueba "con estado: lecturas → SNMP del equipo detrás del cortafuegos (UDP: la respuesta llega igual)" si lec udp \
  203.0.113.130 161 lejos
prueba "con estado: usuario de una red secundaria → web en la IP principal (la respuesta no pasa por él)" no usr2 tcp \
  192.0.2.10 443 web
prueba "con estado: escáner (root) → equipo detrás del cortafuegos que vuelve por el otro router (TCP)" no srv tcp \
  203.0.113.130 80 lejos
echo "Resumen: $BIEN bien, $MAL mal"
[ "$MAL" = 0 ]
