#!/bin/bash
# shellcheck disable=SC2015  # «condición && ok ... || av ...»: ok acaba siempre bien, así que es un «si no»
# Comprueba el bastionado del servidor del inventario, desde el propio servidor y desde dentro de cada contenedor: que
# no hay salida a internet (tampoco por DNS), qué alcanza un usuario sin root, qué puertos escuchan, qué permisos tiene
# cada contenedor, el cortafuegos y la guarda de capa 2, el SSH, sudo, las cuentas, auditd, los registros (y el
# latido), la hora, las actualizaciones, AIDE, las copias, quién puede leer la clave del certificado y la red del
# servidor (la IP principal, las secundarias y las rutas: que estén y que vuelvan al reiniciar). No cambia nada.
# Como root, en el servidor:
#   bash comprueba_bastionado.sh                  todo
#   bash comprueba_bastionado.sh > informe.txt    para guardarlo (o enseñarlo)
#   bash comprueba_bastionado.sh --sin-sondas     sin las pruebas de salida desde los contenedores (más rápido)
# Cada línea dice OK, AVISO (conviene mirarlo) o FALLO (no cumple el bastionado). Termina con 1 si hay algún FALLO.
set -uo pipefail
shopt -s lastpipe        # los contadores de OK, AVISO y FALLO también dentro de «... | while»

AQUI=$(cd "$(dirname "$(realpath "$0")")" && pwd)
CONF=${BASTIONADO_CONF:-/etc/bastionado/bastionado.conf}
MODO=comprobar
SONDAS=1
for a in "$@"; do
  case "$a" in
    --sin-sondas) SONDAS=0 ;;
    -h | --help) sed -n '2,/^set -uo/p' "$0" | sed '$d'; exit 0 ;;
    *) echo "No sé qué es «$a» (--help)" >&2; exit 2 ;;
  esac
done
# shellcheck source-path=SCRIPTDIR source=comun.sh
. "$AQUI/comun.sh"
[ "$(id -u)" = 0 ] || falla "lánzalo como root (sudo bash $0)"
carga_conf

N_OK=0 N_AVISO=0 N_FALLO=0
ok() { echo "  OK     $*"; N_OK=$((N_OK + 1)); }
av() { echo "  AVISO  $*"; N_AVISO=$((N_AVISO + 1)); }
mal() { echo "  FALLO  $*"; N_FALLO=$((N_FALLO + 1)); }
dato() { echo "         $*"; }
primera_ip() {   # primera_ip RED: la primera dirección de equipo de una red (la propia IP si es una sola)
  local r=$1 n
  if [[ $r != */* ]] || [ "${r#*/}" -ge 31 ]; then echo "${r%/*}"; return 0; fi
  n=$(($(ip_num "${r%/*}") + 1))
  echo "$((n >> 24 & 255)).$((n >> 16 & 255)).$((n >> 8 & 255)).$((n & 255))"
}
valor_sshd() { awk -v c="$1" '$1 == c {$1 = ""; sub(/^ /, ""); print; exit}' <<<"$SSHD_T"; }

. /etc/os-release 2>/dev/null || true
echo "Comprobación del bastionado: $(hostname) · ${PRETTY_NAME:-?} · $(date '+%d/%m/%Y %H:%M')"

# ---------------------------------------------------------------------------------------------- el cortafuegos
titulo "Cortafuegos (tabla inet bastionado)"
if nft list table inet bastionado >/dev/null 2>&1; then
  ok "cargado"
  for cadena in entrada salida adelante; do
    if nft list chain inet bastionado "$cadena" 2>/dev/null | grep 'policy drop' >/dev/null; then
      ok "$cadena: política drop (lo que no está permitido, fuera)"
    else
      mal "$cadena: no tiene política drop"
    fi
  done
  for cadena in entrada salida adelante; do
    n=$(nft list chain inet bastionado "$cadena" | awk '/counter packets [0-9]+ bytes [0-9]+ drop/ {print $3}' | tail -1)
    dato "tirados en $cadena desde que se cargó: ${n:-0} paquetes"
  done
  if nft list chain inet bastionado ventana | grep accept >/dev/null; then
    av "hay una ventana de salida abierta: $(nft list chain inet bastionado ventana | grep accept | sed 's/^\s*//' | tr '\n' ';')"
  fi
  # lo del escáner, solo root: si no, cualquier usuario del servidor llega a SSH, SMB, RDP... de los equipos escaneados
  salida=$(nft -n list chain inet bastionado salida 2>/dev/null)
  sin_uid=$(grep -E '@(escaneo|snmp|paquetes|registro|redes_docker)|oifname "(br-\*|docker0)"' <<<"$salida" | grep -v skuid || true)
  if [ -z "$sin_uid" ]; then
    ok "salida: el escáner, los contenedores, los paquetes y el registro, solo root (y _apt para los paquetes)"
  else
    mal "salida: reglas sin «meta skuid» (cualquier usuario del servidor pasa): $(tr -s '\t' ' ' <<<"$sin_uid" | tr '\n' ';')"
  fi
else
  mal "no está cargado: el servidor no tiene cortafuegos propio (aplica_bastionado.sh --solo cortafuegos --aplicar)"
fi
if [ "$GUARDA_L2" = no ]; then
  av "GUARDA_L2=\"no\": lo que fabrica a mano el descubrimiento (AF_PACKET) solo lo para el perimetral"
elif nft list table netdev bastionado_l2 >/dev/null 2>&1; then
  L2=$(nft list table netdev bastionado_l2)
  guardadas=$(sed -nE 's/.*hook egress device "?([^" ;]+)"? .*policy drop.*/\1/p' <<<"$L2" | sort -u)
  for t in $(ip -o -4 addr show scope global | awk '{print $2}' | grep -vE '^(lo|docker0|br-.*|veth.*)$' | sort -u); do
    if grep -qx "$t" <<<"$guardadas"; then ok "guarda de capa 2 en $t: solo sale con su MAC y sus IPs, y a las redes del .conf"
    else mal "la tarjeta $t no tiene guarda de capa 2 (aplica_bastionado.sh --solo cortafuegos --aplicar)"; continue; fi
    [ "$USA_DHCP" = no ] || continue
    # cada IP de la tarjeta (también una secundaria puesta después de aplicarlo), en su guarda: si no, tira lo suyo
    propias=$(awk -v t="$t" '/hook egress device/ {d = $0; sub(/.*device "?/, "", d); sub(/"? .*/, "", d)}
      d == t && /arp saddr ip/ {s = $0; sub(/.*arp saddr ip \{? ?/, "", s); sub(/ ?\}? accept.*/, "", s); gsub(/, /, "\n", s); print s}' <<<"$L2")
    for ip in $(ip -o -4 addr show dev "$t" scope global | awk '{split($4, a, "/"); print a[1]}'); do
      grep -qxF "$ip" <<<"$propias" ||
        mal "$ip ($t) no está en la guarda de capa 2: tira lo que sale con ella, también el ARP (aplica_bastionado.sh --solo cortafuegos --aplicar)"
    done
  done
  n=$(nft list table netdev bastionado_l2 | awk '/counter packets [0-9]+ bytes [0-9]+ drop/ {s += $3} END {print s + 0}')
  dato "tramas tiradas por la guarda de capa 2 desde que se cargó: $n"
else
  mal "la guarda de capa 2 (tabla netdev bastionado_l2) no está cargada: el descubrimiento puede sacar tramas hechas a mano a cualquier sitio"
fi
if [ -f "$PRUEBA" ]; then
  av "hay un bastionado a prueba sin confirmar (vuelve solo si no se confirma: aplica_bastionado.sh --confirmar)"
else
  for u in bastionado-cortafuegos bastionado-guarda-l2; do
    if systemctl is-enabled --quiet "$u.service" 2>/dev/null; then ok "se carga al arrancar ($u.service)"
    elif [ "$u" = bastionado-guarda-l2 ] && [ "$GUARDA_L2" = no ]; then :
    else mal "no se carga al arrancar: $u.service no está activo"; fi
  done
  if [ -f /etc/systemd/system/docker.service.d/bastionado.conf ]; then
    ok "Docker no arranca sin el cortafuegos (docker.service.d/bastionado.conf: falla cerrado)"
  else
    av "Docker arranca aunque el cortafuegos no cargue (falta docker.service.d/bastionado.conf: aplica_bastionado.sh)"
  fi
fi
if systemctl is-enabled --quiet nftables.service 2>/dev/null && grep -q 'flush ruleset' /etc/nftables.conf 2>/dev/null; then
  av "nftables.service está activo y hace «flush ruleset»: un restart suyo borra el cortafuegos y las reglas de Docker"
fi
if hay journalctl; then
  intentos=$(journalctl -k --since '-24h' --no-pager -q 2>/dev/null | grep -c 'bastionado-salida' || true)
  dato "intentos de salida apuntados en las últimas 24 horas: $intentos"
  journalctl -k --since '-24h' --no-pager -q 2>/dev/null | grep 'bastionado-salida' | tail -3 |
    sed -E 's/.*(bastionado-salida: )/\1/; s/ (MACSRC|MACDST|MACPROTO|TOS|PREC|TTL|ID|DF|WINDOW|RES|URGP|LEN)=[^ ]*//g' |
    sed 's/^/           /'
fi

# ------------------------------------------------------------------- la red: IP principal, secundarias y rutas
titulo "La red del servidor (IP principal, secundarias y rutas estáticas)"
IPS_AHORA=$(ips_servidor)
SOLO_IPS=$(awk '{split($2, a, "/"); print a[1]}' <<<"$IPS_AHORA")
# que una dirección (o una ruta: su red y su puerta) esté en la configuración de la red, para que vuelva al reiniciar
persiste() {   # persiste QUÉ DIRECCIÓN...
  local que=$1 ficheros todos
  shift
  ficheros=$(donde_red "" "$@")
  todos=$(ficheros_red | paste -sd ' ' -)
  if [ -z "$ficheros" ]; then
    av "$que no está en la configuración de la red (${todos:-no hay ficheros de ifupdown, systemd-networkd, netplan ni NetworkManager}): al reiniciar no vuelve (docs/bastionado.md, «Un servidor con varias IPs y rutas estáticas»)"
  elif cloud_init_hace_la_red && ! grep -v cloud-init <<<"$ficheros" >/dev/null; then
    av "$que solo está en lo que escribe cloud-init ($(paste -sd ' ' - <<<"$ficheros")): si cambia la instancia, lo vuelve a escribir sin ella. En un fichero propio, o «network: {config: disabled}» en /etc/cloud/cloud.cfg.d"
  else
    ok "$que vuelve al reiniciar ($(paste -sd ' ' - <<<"$ficheros"))"
  fi
}
if [ -n "$IP_PRINCIPAL" ]; then
  if grep -qxF "$IP_PRINCIPAL" <<<"$SOLO_IPS"; then ok "IP principal $IP_PRINCIPAL: puesta"
  else mal "IP principal $IP_PRINCIPAL: no está en ninguna tarjeta (ip -4 addr), y SSH y la web solo contestan en ella"; fi
  persiste "La IP principal $IP_PRINCIPAL" "$IP_PRINCIPAL"
  v=$(valor_env IP_SERVICIO)
  if [ ! -f "$INVENTARIO_DIR/.env" ] || [ "$v" = "$IP_PRINCIPAL" ]; then ok "la web se publica solo en la IP principal (IP_SERVICIO del .env)"
  else av "IP_SERVICIO del .env es «$v»: la web se publica en ${v:-todas las IPs} (el cortafuegos solo la deja en $IP_PRINCIPAL). IP_SERVICIO=$IP_PRINCIPAL y actualizar.sh"; fi
elif [ "$(grep -c . <<<"$IPS_AHORA")" -gt 1 ]; then
  av "el servidor tiene varias IPs y IP_PRINCIPAL está vacío: SSH, la web y el ping contestan en todas"
fi
for x in $IPS_SECUNDARIAS; do
  if grep -qxF "${x%/*}" <<<"$SOLO_IPS"; then ok "IP secundaria $x: puesta"
  else mal "IP secundaria $x: no está en ninguna tarjeta (ip -4 addr): el escáner no barre su red desde ella"; fi
  persiste "La IP secundaria $x" "${x%/*}"
done
while read -r t ip tipo; do
  [ -n "$t" ] || continue
  dato "$t: $ip${tipo/fija/}"
  if [ "$tipo" = dinamica ] && [ "$USA_DHCP" = no ]; then
    mal "$ip ($t) la ha dado un DHCP y USA_DHCP=\"no\": el cortafuegos no deja renovarla y el servidor se quedará sin ella"
  fi
  if [ -n "$IP_PRINCIPAL" ] && [ "${ip%/*}" != "$IP_PRINCIPAL" ] && ! [[ " $IPS_SECUNDARIAS " =~ \ ${ip%/*}(/[0-9]+)?\  ]]; then
    av "$ip ($t) no está en IP_PRINCIPAL ni en IPS_SECUNDARIAS de bastionado.conf"
  fi
done <<<"$IPS_AHORA"
for r in $RUTAS; do
  # la red sin su máscara y la puerta (una ruta a un solo equipo puede ir sin máscara)
  read -r red puerta <<<"$(partes_ruta "$r")"
  if ruta_esta "$r"; then ok "ruta a ${r%:*} por $puerta: puesta"
  else mal "ruta a ${r%:*} por $puerta: no está (ip -4 route): lo que va por ella no llega"; fi
  persiste "La ruta a ${r%:*} por $puerta" "$red" "$puerta"
done
# quien entra a la principal desde la red de una secundaria: ida por un router, vuelta directa por el cable
entran_desde_secundarias | while read -r v redes; do
  av "$v tiene equipos en la red de una IP secundaria ($redes): llegan a la IP principal por un router y el servidor les contesta directamente por el cable; si ese router es un cortafuegos con estado, corta el TCP (el SSH, la web). Pruébalo desde uno de ellos (docs/bastionado.md, «Un servidor con varias IPs y rutas estáticas»)"
done
v=$(ip -4 route show default 2>/dev/null | head -1)
dato "ruta por defecto: ${v:-ninguna}"
# a lo que tiene que llegar el inventario (lo que escanea, el SNMP, la API), por alguna ruta
for x in $(tr ' ' '\n' <<<"$RANGOS_ESCANEO $RANGOS_SNMP $RANGOS_API" | sort -u); do
  ip -4 route get "$(primera_ip "$x")" >/dev/null 2>&1 || mal "no hay ruta a $x (de RANGOS_ESCANEO, RANGOS_SNMP o RANGOS_API): ¿falta una de RUTAS?"
done
# con IPv6 apagado, ifupdown no puede poner una IPv6 y al arrancar da la tarjeta por fallida (con lo que venga después)
ficheros_red | while read -r f; do
  if grep -qE '^[[:space:]]*iface[[:space:]]+[^[:space:]]+[[:space:]]+inet6' "$f"; then
    av "$f configura IPv6 (iface ... inet6) y el bastionado apaga IPv6: al arrancar, ifup fallará (quita esas líneas)"
  fi
done

# --------------------------------------------------------------------------------------- puertos que escuchan
titulo "Puertos abiertos hacia dentro"
# en todas las IPs del servidor (0.0.0.0, «*», [::]) o en una
en_todas() { [[ $1 == 0.0.0.0 || $1 == '*' || $1 == '[::]' || $1 == '::' ]]; }
# con IP_PRINCIPAL: si escucha solo en ella (OK), en todas (AVISO: el cortafuegos la limita) o en otra (FALLO)
donde_escucha() {   # donde_escucha QUÉ DIRECCIÓN LOCAL CÓMO_ARREGLARLO
  if [ -z "$IP_PRINCIPAL" ]; then ok "$3: $1"
  elif [ "$2" = "$IP_PRINCIPAL" ]; then ok "$3: $1, solo en la IP principal"
  elif en_todas "$2"; then av "$3: $1 escucha en todas las IPs del servidor (el cortafuegos solo lo deja en la principal, $IP_PRINCIPAL): $4"
  else mal "$3: $1 escucha en $2, que no es la IP principal ($IP_PRINCIPAL): ahí el cortafuegos no lo deja. $4"; fi
}
if hay ss; then
  ss -H -tulpn 2>/dev/null | while read -r proto _ _ _ local _ proceso; do
    direccion=${local%:*}
    puerto=${local##*:}
    nombre=$(sed -nE 's/.*\(\("([^"]+)".*/\1/p' <<<"$proceso")
    case "$direccion" in 127.* | '[::1]' | '::1' | '[::ffff:127.0.0.1]') continue ;; esac
    if [[ $nombre == sshd* ]] && [ "$puerto" = "$PUERTO_SSH" ]; then
      donde_escucha "SSH (el cortafuegos solo lo deja a la administración)" "$direccion" "$proto $local" \
        "ListenAddress en sshd_config.d/01-bastionado.conf (aplica_bastionado.sh --solo ssh) y ninguna otra en sshd_config"
    elif [ "$nombre" = docker-proxy ] || [ "$nombre" = dockerd ]; then
      donde_escucha "puerto publicado por Docker (ver abajo; dockerd lo reserva aunque no lo use)" "$direccion" \
        "$proto $local" "IP_SERVICIO=$IP_PRINCIPAL en el .env y actualizar.sh"
    else
      av "$proto $local: ${nombre:-?} escucha fuera de 127.0.0.1 (el cortafuegos lo tapa, pero ¿hace falta?)"
    fi
  done
fi
if hay docker && docker info >/dev/null 2>&1; then
  esperados=$(puertos_web | tr '\n' ' ')
  docker ps --format '{{.Names}}|{{.Ports}}' | while IFS='|' read -r nombre puertos; do
    tr ',' '\n' <<<"$puertos" | grep -- '->' | sed 's/^ *//' | while read -r p; do
      ip_puerto=${p%%->*}
      puerto=${ip_puerto##*:}
      ip=${ip_puerto%:*}
      if [[ $ip == 127.0.0.1 || $ip == '[::1]' ]]; then
        ok "$nombre publica $ip_puerto: solo para el propio servidor"
      elif todos_en_puertos "$puerto" "$esperados"; then
        donde_escucha "para los usuarios: el cortafuegos lo limita a REDES_USUARIOS" "$ip" "$nombre publica $ip_puerto" \
          "IP_SERVICIO=$IP_PRINCIPAL en el .env y actualizar.sh"
      else
        mal "$nombre publica $ip_puerto, que no es de los previstos (${esperados% }; PUERTOS_WEB_EXTRA si es otra instalación)"
      fi
    done
  done
fi

# ---------------------------------------------------------------------------------------- salida a internet
PY_SONDA=$(cat <<'EOF'
import socket, sys
PREGUNTA = (b'\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00'
            b'\x03www\x06debian\x03org\x00\x00\x01\x00\x01')
for prueba in sys.argv[1:]:
    tipo, destino, puerto = prueba.split(':')
    try:
        if tipo == 'nombre':
            socket.getaddrinfo(destino, 443)
            r = 'RESUELVE'
        elif tipo == 'tcp':
            with socket.create_connection((destino, int(puerto)), timeout=2):
                r = 'SALE'
        else:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(2)
                s.sendto(PREGUNTA, (destino, int(puerto)))
                s.recvfrom(512)
                r = 'SALE'
    except ConnectionRefusedError:
        r = 'LLEGA'
    except (socket.timeout, TimeoutError):
        r = 'bloqueada'
    except OSError as e:
        r = 'bloqueada' if tipo != 'nombre' else 'no resuelve'
        r += ' (%s)' % (e.strerror or e)
    print(prueba, r, flush=True)
EOF
)
PRUEBAS=(nombre:www.debian.org:0)
for ip in $PRUEBAS_INTERNET; do PRUEBAS+=("tcp:$ip:443" "udp:$ip:53"); done
juzga() {   # juzga QUIEN < salida de la sonda
  local prueba r
  while read -r prueba r; do
    case "$r" in
      SALE | LLEGA) mal "$1 → $prueba: $r (hay salida a internet)" ;;
      RESUELVE) mal "$1 → resuelve www.debian.org: los DNS de SERVIDORES_DNS resuelven internet para este servidor (se puede sacar información en las preguntas: docs/bastionado.md, «El DNS»)" ;;
      *) ok "$1 → $prueba: $r" ;;
    esac
  done
}

titulo "Sin salida a internet: desde el servidor (y el contenedor descubrimiento, que usa su red)"
IMAGEN=""
if hay docker && docker info >/dev/null 2>&1; then
  IMAGEN=$(cd "$INVENTARIO_DIR" 2>/dev/null && docker compose images -q web 2>/dev/null | head -1 || true)
  [ -n "$IMAGEN" ] || IMAGEN=$(sed -n 's/^INVENTARIO_IMAGEN=//p' "$INVENTARIO_DIR/.env" 2>/dev/null | tail -1)
  docker image inspect "$IMAGEN" >/dev/null 2>&1 || IMAGEN=""
fi
sonda() {   # sonda RED_DE_DOCKER [PRUEBA...]: la sonda en Python, con la imagen de la aplicación, sin permisos y sin root
  local red=$1
  shift
  [ $# -gt 0 ] || set -- "${PRUEBAS[@]}"
  docker run --rm --network "$red" --read-only --cap-drop ALL --security-opt no-new-privileges --user 10001 \
    --pids-limit 32 --memory 64m --pull never --entrypoint python "$IMAGEN" -I -c "$PY_SONDA" "$@" 2>&1
}
if [ -n "$IMAGEN" ]; then
  sonda host | juzga "servidor"
else
  # sin la imagen: solo TCP, con bash
  for ip in $PRUEBAS_INTERNET; do
    if timeout 3 bash -c "exec 3<>/dev/tcp/$ip/443" 2>/dev/null; then mal "servidor → tcp:$ip:443: SALE"
    else ok "servidor → tcp:$ip:443: bloqueada"; fi
  done
  if getent ahostsv4 www.debian.org >/dev/null 2>&1; then
    mal "servidor → resuelve www.debian.org: los DNS internos resuelven internet para este servidor (docs/bastionado.md, «El DNS»)"
  fi
fi

titulo "Sin root no se llega a lo que solo usa root (el escáner, la base, los paquetes)"
# Un usuario sin privilegios (10001, como la sonda) no tiene que llegar a los equipos escaneados, a la base ni al proxy
# o la réplica de paquetes. El SNMP (UDP) lo dice bien: si lo tira el cortafuegos del servidor, el núcleo contesta
# «Operation not permitted» al momento; si no, el paquete sale (y se queda sin respuesta o contesta el equipo).
juzga_sin_root() {
  local prueba r
  while read -r prueba r; do
    case "$prueba|$r" in
      udp:*"Operation not permitted"*) ok "sin root → $prueba: $r (lo tira el cortafuegos del servidor)" ;;
      udp:*) mal "sin root → $prueba: $r: el paquete sale (cualquier usuario del servidor llega a los equipos escaneados; solo tendría que llegar root)" ;;
      *"|SALE"* | *"|LLEGA"*) mal "sin root → $prueba: $r (cualquier usuario del servidor llega; solo tendría que llegar root)" ;;
      *) ok "sin root → $prueba: $r" ;;
    esac
  done
}
if [ -n "$IMAGEN" ]; then
  read -r red_snmp _ <<<"$RANGOS_SNMP"
  read -r puerto_snmp _ <<<"$PUERTOS_SNMP"
  SIN_ROOT=()
  [ -z "$red_snmp" ] || SIN_ROOT+=("udp:$(primera_ip "$red_snmp"):${puerto_snmp%-*}")
  for d in $APT_DESTINOS $REGISTRO_DESTINOS; do SIN_ROOT+=("tcp:$d"); done
  # la base, publicada en 127.0.0.1, si está en marcha (si no, no hay nada a lo que llegar)
  if [ -n "$(cd "$INVENTARIO_DIR" 2>/dev/null && docker compose ps --status running -q db 2>/dev/null)" ]; then
    SIN_ROOT+=("tcp:127.0.0.1:$(puerto_env PUERTO_BD 5433)")
  fi
  if [ ${#SIN_ROOT[@]} -gt 0 ]; then sonda host "${SIN_ROOT[@]}" | juzga_sin_root; fi
else
  av "sin la imagen de la aplicación no se prueba qué alcanza un usuario sin root"
fi
if [ "$APT_MODO" = proxy ]; then
  # el proxy de paquetes, como root: no tiene que traer lo que no es de Debian (si no, es una salida a internet)
  hp=${APT_PROXY_URL#*://}
  hp=${hp%%/*}
  h=${hp%:*} p=${hp##*:}
  [ "$h" != "$hp" ] || p=80
  # shellcheck disable=SC2016  # las variables, dentro del bash -c
  linea=$(timeout 20 bash -c 'exec 3<>"/dev/tcp/$0/$1" && printf "GET http://example.org/bastionado-prueba.deb HTTP/1.0\r\nHost: example.org\r\n\r\n" >&3 && head -1 <&3' "$h" "$p" 2>/dev/null | tr -d '\r')
  case "$linea" in
    *" 200 "* | *" 30"[0-9]" "*) mal "el proxy de paquetes trae de cualquier sitio («$linea» para http://example.org/...deb): es una salida a internet (docs/bastionado.md, capa 9)" ;;
    *" 403 "*) ok "el proxy de paquetes no trae lo que no es de Debian («$linea»)" ;;
    "") av "el proxy de paquetes ($APT_PROXY_URL) no contesta" ;;
    *) av "el proxy de paquetes contesta «$linea» para una URL que no es de Debian: compruébalo a mano (docs/bastionado.md, capa 9)" ;;
  esac
fi

titulo "Contenedores: sin salida a internet y sus permisos"
if ! hay docker || ! docker info >/dev/null 2>&1; then
  av "Docker no responde: no se comprueban los contenedores"
else
  NNP_DAEMON=no
  grep -qE '"no-new-privileges"[[:space:]]*:[[:space:]]*true' /etc/docker/daemon.json 2>/dev/null && NNP_DAEMON=si
  printf '         %-26s %-9s %-9s %-15s %-6s %-8s %-6s %s\n' contenedor usuario red "permisos añadidos" "s/lect" memoria procs salud
  FORMATO='{{.Name}}|{{.Config.User}}|{{.HostConfig.Privileged}}|{{.HostConfig.NetworkMode}}|{{.HostConfig.CapAdd}}|{{.HostConfig.CapDrop}}|{{.HostConfig.ReadonlyRootfs}}|{{.HostConfig.SecurityOpt}}|{{.AppArmorProfile}}|{{.HostConfig.Memory}}|{{.HostConfig.PidsLimit}}|{{.HostConfig.PidMode}}|{{.HostConfig.IpcMode}}|{{range .Mounts}}{{.Source}} {{end}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|{{.Id}}'
  docker ps -q | xargs -r docker inspect -f "$FORMATO" | sort | while IFS='|' read -r nombre usuario privilegiado red anadidos quitados lectura opciones apparmor memoria procesos pid ipc montajes salud id; do
    nombre=${nombre#/}
    # lo que no está puesto sale «<no value>» o «[]» según la versión de Docker
    anadidos=${anadidos//<no value>/}
    anadidos=${anadidos//[\[\]]/}
    quitados=${quitados//<no value>/}
    opciones=${opciones//<no value>/}
    memoria_txt=$([ "$memoria" = 0 ] && echo "-" || echo "$((memoria / 1048576))m")
    printf '         %-26s %-9s %-9s %-15s %-6s %-8s %-6s %s\n' "$nombre" "${usuario:-root}" "${red##*_}" \
      "${anadidos:--}" "$([ "$lectura" = true ] && echo si || echo no)" "$memoria_txt" "${procesos/<nil>/-}" "${salud:--}"
    es_descubrimiento=no
    [[ $nombre == *descubrimiento* ]] && es_descubrimiento=si
    [ "$privilegiado" = true ] && mal "$nombre: privilegiado (puede con todo el servidor)"
    [[ $montajes == *docker.sock* ]] && mal "$nombre: tiene el socket de Docker (es root en el servidor)"
    [ "$pid" = host ] && mal "$nombre: ve los procesos del servidor (pid host)"
    [ "$ipc" = host ] && mal "$nombre: comparte la memoria del servidor (ipc host)"
    [[ $opciones == *unconfined* || $apparmor == unconfined ]] && mal "$nombre: sin seccomp o sin AppArmor"
    for c in $anadidos; do
      if [ "$es_descubrimiento" = si ] && [[ $c == NET_RAW || $c == CAP_NET_RAW ]]; then continue; fi
      mal "$nombre: tiene el permiso $c"
    done
    [[ $quitados == *ALL* ]] || av "$nombre: no quita todos los permisos (cap_drop: [ALL])"
    if [ "$red" = host ] && [ "$es_descubrimiento" = no ]; then mal "$nombre: usa la red del servidor"; fi
    if [[ -z $usuario || $usuario == root || $usuario == 0 || $usuario == 0:* ]] && [ "$es_descubrimiento" = no ]; then
      av "$nombre: corre como root"
    fi
    [ "$lectura" = true ] || av "$nombre: su sistema de ficheros se puede escribir (read_only)"
    [[ $opciones == *no-new-privileges* || $NNP_DAEMON == si ]] || av "$nombre: sin no-new-privileges"
    [ "$memoria" != 0 ] || av "$nombre: sin límite de memoria"
    [[ $procesos =~ ^[1-9][0-9]*$ ]] || av "$nombre: sin límite de procesos"
    case "$salud" in
      unhealthy) mal "$nombre: unhealthy (docker inspect $nombre)" ;;
      starting) av "$nombre: arrancando todavía" ;;
    esac
    if [ "$SONDAS" = 1 ] && [ -n "$IMAGEN" ] && [ "$red" != host ]; then
      sonda "container:$id" < /dev/null | juzga "$nombre"
    fi
  done
fi

# --------------------------------------------------------------------------------------------------- Docker
titulo "Docker"
if [ -f /etc/docker/daemon.json ]; then
  for clave in '"icc": false' '"no-new-privileges": true' '"userland-proxy": false' '"live-restore": true'; do
    patron=${clave/\": /\"[[:space:]]*:[[:space:]]*}
    if grep -qE "$patron" /etc/docker/daemon.json; then ok "daemon.json: $clave"; else av "daemon.json: falta $clave"; fi
  done
  grep -qE '"log-driver"[[:space:]]*:[[:space:]]*"journald"' /etc/docker/daemon.json &&
    ok "daemon.json: los registros de los contenedores van al diario (y de ahí al syslog interno)" ||
    av "daemon.json: los registros de los contenedores no van al diario (log-driver journald)"
  ! grep -qE '"iptables"[[:space:]]*:[[:space:]]*false' /etc/docker/daemon.json || mal "daemon.json: iptables false"
else
  mal "no hay /etc/docker/daemon.json"
fi
if grep -qE '"(auth|identitytoken|credsStore|credHelpers)"' /root/.docker/config.json 2>/dev/null; then
  av "hay un docker login guardado en /root/.docker/config.json (una credencial del registro en el servidor): docker logout <registro>"
else
  ok "ninguna credencial de registros de imágenes guardada (/root/.docker/config.json)"
fi
docker_grupo=$(getent group docker | cut -d: -f4)
if [ -n "$docker_grupo" ]; then mal "en el grupo docker (root sin contraseña): $docker_grupo"; else ok "nadie en el grupo docker"; fi
if [ -f "$INVENTARIO_DIR/compose.override.yaml" ]; then
  ok "$INVENTARIO_DIR/compose.override.yaml (límites, red fija, base sin root)"
  # un servicio de compose.yaml que no está en el override (uno nuevo de una versión del inventario, como lecturas) se
  # queda sin topes y en la red «default», donde no llega a la base: el override es de antes y hay que volver a generarlo
  for servicio in $(awk '/^services:/ {s = 1; next} /^[^ #]/ {s = 0}
                         s && /^  [a-z][a-z0-9_-]*:[[:space:]]*$/ {sub(/:.*/, ""); sub(/^ +/, ""); print}' \
                        "$INVENTARIO_DIR/compose.yaml" 2>/dev/null); do
    grep -q "^  $servicio:" "$INVENTARIO_DIR/compose.override.yaml" ||
      mal "$servicio no está en compose.override.yaml: aplica_bastionado.sh --solo compose,cortafuegos --aplicar"
  done
else
  av "falta $INVENTARIO_DIR/compose.override.yaml"
fi

# ------------------------------------------------------------------------------------------------------ SSH
titulo "SSH"
if hay sshd && SSHD_T=$(sshd -T -C "user=nadie,host=prueba,addr=192.0.2.1" 2>/dev/null); then
  for par in "permitrootlogin no" "passwordauthentication no" "kbdinteractiveauthentication no" \
             "permitemptypasswords no" "disableforwarding yes" "x11forwarding no" "allowtcpforwarding no" \
             "allowagentforwarding no" "permittunnel no" "permituserenvironment no"; do
    clave=${par% *}
    v=$(valor_sshd "$clave")
    if [ "$v" = "${par#* }" ]; then ok "$par"; else mal "$clave es «$v» (tiene que ser ${par#* })"; fi
  done
  v=$(valor_sshd allowgroups)
  if [ -n "$v" ]; then ok "solo entran los grupos: $v"; else mal "AllowGroups vacío: puede entrar cualquier cuenta"; fi
  v=$(valor_sshd authenticationmethods)
  [ "$v" = publickey ] && ok "solo con clave (authenticationmethods publickey)" || av "authenticationmethods: $v"
  # ListenAddress se suma (una de sshd_config también vale): todas las que salen, en una línea
  v=$(awk '$1 == "listenaddress" {printf "%s ", $2}' <<<"$SSHD_T")
  if [ -n "$IP_PRINCIPAL" ]; then
    if [ "${v% }" = "$IP_PRINCIPAL:$PUERTO_SSH" ]; then ok "sshd solo escucha en la IP principal ($v)"
    else av "sshd escucha en: ${v:-todas} (con IP_PRINCIPAL, solo en $IP_PRINCIPAL:$PUERTO_SSH: aplica_bastionado.sh --solo ssh, y ninguna ListenAddress en sshd_config)"; fi
  fi
  if systemctl is-enabled --quiet ssh.socket 2>/dev/null; then
    av "ssh.socket está activo: el socket decide dónde escucha el SSH, no ListenAddress (systemctl disable --now ssh.socket; systemctl enable --now ssh.service)"
  fi
else
  av "no se puede leer la configuración de sshd (sshd -T)"
fi

# ------------------------------------------------------------------------------------------ cuentas y sudo
titulo "Cuentas y sudo"
# lo que dice el propio sudo de cada cuenta («Defaults !authenticate» o un @include de fuera tampoco piden la
# contraseña), y en qué ficheros está
nopasswd=$(grep -rlE '^[^#]*(NOPASSWD|!authenticate)' /etc/sudoers /etc/sudoers.d 2>/dev/null || true)
sin_contrasena=$(sudo_sin_contrasena)
if [ -n "$sin_contrasena" ]; then
  while read -r linea; do
    mal "sudo no le pide la contraseña a ${linea%%:*} (${linea#*: }: sudo -l -U ${linea%%:*})"
  done <<<"$sin_contrasena"
  [ -z "$nopasswd" ] || dato "está en: $(paste -sd ' ' - <<<"$nopasswd")"
  [ -z "$(nopasswd_cloud_init)" ] ||
    dato "la regla de cloud-init la quita, a prueba, aplica_bastionado.sh --solo sudo --aplicar (docs/bastionado.md, paso 7)"
elif [ -n "$nopasswd" ]; then
  mal "sudo sin contraseña (NOPASSWD o !authenticate) en: $(tr '\n' ' ' <<<"$nopasswd")"
else
  ok "sudo siempre con contraseña (sudo -l de cada cuenta con shell)"
fi
# sin contraseña (o con ella bloqueada, como la deja cloud-init con lock_passwd), un administrador no puede usar sudo
for u in $(miembros_admin); do
  case "$(estado_contrasena "$u")" in
    P) ok "$u (de $GRUPO_ADMIN) tiene contraseña para sudo" ;;
    L) mal "$u (de $GRUPO_ADMIN) tiene la contraseña bloqueada: no puede usar sudo (¿cloud-init, lock_passwd? docs/bastionado.md, capa 6)" ;;
    *) mal "$u (de $GRUPO_ADMIN) no tiene contraseña: no puede usar sudo (sudo passwd $u)" ;;
  esac
done
if [ -f /etc/cloud/cloud.cfg ]; then
  if ! cloud_init_activo; then
    ok "cloud-init desactivado: no vuelve a crear cuentas ni la regla NOPASSWD, ni rehace las claves SSH"
  else
    ci=$(python3 -I -c 'from cloudinit import util; c = util.read_conf_with_confd("/etc/cloud/cloud.cfg"); print(c.get("users"), c.get("ssh_deletekeys"))' 2>/dev/null)
    case "$ci" in
      "[] False") ok "cloud-init no crea cuentas ni borra las claves SSH del servidor si cambia la instancia (/etc/cloud/cloud.cfg.d/99-bastionado.cfg)" ;;
      "") av "no se puede leer la configuración de cloud-init (python3 -c 'from cloudinit import util')" ;;
      *) mal "cloud-init, si cambia la instancia, puede volver a poner la regla NOPASSWD y borrar y rehacer las claves SSH del servidor (users y ssh_deletekeys: $ci): aplica_bastionado.sh --solo sudo --aplicar" ;;
    esac
    hipervisor=$(cloud_init_del_hipervisor)
    [ -z "$hipervisor" ] ||
      av "lo que manda el hipervisor a cloud-init va por delante de /etc/cloud/cloud.cfg.d y trae $(paste -sd ';' - <<<"$hipervisor"): un reaprovisionamiento puede volver a poner la regla NOPASSWD o bloquear la contraseña (docs/bastionado.md, capa 6)"
  fi
fi
[ -f /etc/sudoers.d/90-bastionado ] && ok "sudo apunta cada orden (/var/log/sudo.log, use_pty)" || av "falta /etc/sudoers.d/90-bastionado"
vacias=$(awk -F: '$2 == "" {print $1}' /etc/shadow)
[ -z "$vacias" ] && ok "ninguna cuenta sin contraseña" || mal "cuentas con la contraseña vacía: $vacias"
ceros=$(awk -F: '$3 == 0 && $1 != "root" {print $1}' /etc/passwd)
[ -z "$ceros" ] && ok "solo root tiene el uid 0" || mal "otras cuentas con uid 0: $ceros"
admin=$(getent group "$GRUPO_ADMIN" | cut -d: -f4)
dato "administran (grupo $GRUPO_ADMIN): ${admin:-nadie}"
dato "cuentas con shell: $(awk -F: '$7 !~ /(nologin|false|sync|shutdown|halt)$/ {printf "%s ", $1}' /etc/passwd)"
[ -s /root/.ssh/authorized_keys ] && av "root tiene claves SSH (no sirven con PermitRootLogin no: bórralas)"
claves=$(find /root/.ssh /home/*/.ssh -maxdepth 1 -type f -name 'id_*' ! -name '*.pub' 2>/dev/null)
if [ -n "$claves" ]; then
  av "claves SSH privadas en el servidor: ¿a qué otros equipos dan acceso? $(tr '\n' ' ' <<<"$claves")"
else
  ok "ninguna clave SSH privada (el servidor no puede entrar en otros equipos)"
fi

# ----------------------------------------------------------------------------- auditoría, registros y hora
titulo "Auditoría, registros y hora"
if systemctl is-active --quiet auditd 2>/dev/null; then
  n=$(auditctl -l 2>/dev/null | grep -cE 'key=(docker|sudoers|ssh|cuentas|inventario|bastionado|comandos_root|modulos)' || true)
  [ "${n:-0}" -gt 20 ] && ok "auditd en marcha, con $n reglas del bastionado" || av "auditd en marcha, pero solo $n reglas del bastionado"
else
  mal "auditd no está en marcha"
fi
[ -d /var/log/journal ] && ok "el diario se guarda en disco (/var/log/journal)" || av "el diario no se guarda en disco"
if [ -n "$SERVIDOR_SYSLOG" ]; then
  if systemctl is-active --quiet rsyslog 2>/dev/null && [ -f /etc/rsyslog.d/90-bastionado.conf ]; then
    ok "rsyslog manda una copia a $SERVIDOR_SYSLOG ($SYSLOG_PROTOCOLO/$SYSLOG_PUERTO)"
    logger -t bastionado "Prueba de comprueba_bastionado.sh: si se ve en el syslog interno, llega"
    dato "mira en el syslog interno la línea «Prueba de comprueba_bastionado.sh» de $(hostname)"
  else
    mal "no se mandan los registros al syslog interno (rsyslog y /etc/rsyslog.d/90-bastionado.conf)"
  fi
else
  av "SERVIDOR_SYSLOG vacío: los registros se quedan solo aquí"
fi
if systemctl is-active --quiet bastionado-latido.timer 2>/dev/null; then
  ok "latido cada 15 minutos al syslog interno («bastionado: latido»: que el SIEM avise si falta 30 minutos)"
else
  av "sin latido (bastionado-latido.timer): si el servidor deja de mandar registros, nadie se entera"
fi
if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ]; then ok "hora sincronizada"; else av "la hora no está sincronizada por NTP"; fi
hay chronyc && chronyc -n sources 2>/dev/null | awk 'NR > 2 {print "         fuente NTP: " $2}' | head -4

# ------------------------------------------------------------------------------------------- actualizaciones
titulo "Actualizaciones"
origenes=$(grep -rhE '^[^#]*https?://' /etc/apt/sources.list /etc/apt/sources.list.d 2>/dev/null |
  grep -oE 'https?://[^/[:space:]]+' | sort -u)
dato "apt saca los paquetes de: $(tr '\n' ' ' <<<"${origenes:-nada}")"
if [ "$APT_MODO" = replica ]; then
  propios=$(grep -oE 'https?://[^/[:space:]]+' <<<"$APT_REPLICA_URL $APT_REPLICA_SEGURIDAD_URL" | sort -u)
  otros=$(comm -23 <(echo "$origenes") <(echo "$propios") | grep . || true)
  [ -z "$otros" ] && ok "solo de la réplica interna" || av "apt también saca paquetes de: $(tr '\n' ' ' <<<"$otros")"
else
  proxy=$(apt-config dump 2>/dev/null | sed -n 's/^Acquire::http::Proxy "\(.*\)";/\1/p' | tail -1)
  [ "$proxy" = "$APT_PROXY_URL" ] && ok "por el proxy de paquetes $proxy" || av "apt no usa el proxy de paquetes ($APT_PROXY_URL)"
fi
if [ "$(apt-config dump 2>/dev/null | sed -n 's/^APT::Periodic::Unattended-Upgrade "\(.*\)";/\1/p' | tail -1)" = 1 ] && instalado unattended-upgrades; then
  ok "actualizaciones de seguridad desatendidas, cada día"
else
  mal "sin actualizaciones desatendidas (unattended-upgrades)"
fi
ultima=$(stat -c %Y /var/lib/apt/periodic/unattended-upgrades-stamp 2>/dev/null || echo 0)
[ "$ultima" -gt $(($(date +%s) - 3 * 86400)) ] && ok "la última pasada de unattended-upgrades es de hace menos de 3 días" ||
  av "unattended-upgrades no ha pasado en los últimos 3 días (¿llega a la réplica?)"
pendientes=$(apt-get -s -o Debug::NoLocking=1 upgrade 2>/dev/null | grep -c '^Inst' || true)
dato "paquetes con actualización pendiente (según la última lista descargada): $pendientes"

# ----------------------------------------------------------------------------------------- integridad (AIDE)
titulo "Integridad (AIDE)"
if [ -f /var/lib/aide/aide.db ]; then
  ok "base de AIDE del $(date -d "@$(stat -c %Y /var/lib/aide/aide.db)" '+%d/%m/%Y %H:%M')"
  systemctl is-enabled --quiet dailyaidecheck.timer 2>/dev/null && ok "comprobación diaria (dailyaidecheck.timer)" ||
    av "dailyaidecheck.timer no está activo"
else
  av "sin base de AIDE (aideinit -y -f)"
fi

# ---------------------------------------------------------------------------------------------------- copias
titulo "Copias de la base"
systemctl is-active --quiet inventario-copia.timer 2>/dev/null && ok "copia diaria activa (inventario-copia.timer)" ||
  mal "la copia diaria no está activa (inventario-copia.timer)"
ultima=$(find /root/backups/inventario_diarias -maxdepth 1 -name 'inventario_*.dump.gpg' -printf '%T@ %p\n' 2>/dev/null | sort -n | tail -1)
if [ -n "$ultima" ] && [ "${ultima%%.*}" -gt $(($(date +%s) - 26 * 3600)) ]; then ok "copia de hace menos de 26 horas: ${ultima#* }"
else av "no hay copia de las últimas 26 horas en /root/backups/inventario_diarias"; fi
# todo lo que no es .gpg: también un .sql o un .tgz de otra instalación, y los ocultos (salvo el .bloqueo de copia_bd.sh
# y la que se está haciendo)
claras=$(find /root/backups -type f ! -name '*.gpg' ! -name '*.gpg.parcial' ! -name .bloqueo 2>/dev/null | head -3)
[ -z "$claras" ] && ok "ninguna copia sin cifrar en /root/backups (todo es .gpg)" ||
  mal "ficheros sin cifrar en /root/backups (todo lo que no es .gpg cuenta): $(tr '\n' ' ' <<<"$claras")"
legibles=$(find /root/backups -type f -perm /077 2>/dev/null | head -3)
[ -z "$legibles" ] || av "copias que pueden leer otros además de root: $(tr '\n' ' ' <<<"$legibles")(chmod -R go-rwx /root/backups)"
[ -f /root/.inventario-copias/clave-privada.asc ] &&
  av "la clave privada de las copias sigue en /root/.inventario-copias/clave-privada.asc: guárdala fuera y bórrala (shred -u)"
if [ -n "$RECOGIDA_IP" ]; then
  if grep -q 'restrict,from=' "/var/lib/recogida-copias/.ssh/authorized_keys" 2>/dev/null; then
    ok "las recoge $RECOGIDA_IP por SSH, solo lectura (rrsync -ro) y solo esa carpeta"
  else
    mal "RECOGIDA_IP puesto, pero la cuenta recogida-copias no está bien (aplica_bastionado.sh --solo recogida)"
  fi
else
  av "nadie recoge las copias desde fuera (RECOGIDA_IP): si se pierde el disco, se pierden con él"
fi

# ---------------------------------------------------------------------------------------------- el inventario
titulo "Secretos del inventario"
if [ -f "$INVENTARIO_DIR/.env" ]; then
  p=$(stat -c '%a %U' "$INVENTARIO_DIR/.env")
  [ "$p" = "600 root" ] && ok ".env: 600 root" || mal ".env: $p (tiene que ser 600 root)"
fi
for k in "$INVENTARIO_DIR"/certs/*.key; do
  [ -e "$k" ] || continue
  p=$(stat -c '%a %U %g' "$k")
  [[ $p =~ ^(600|640)\ root ]] && ok "$(basename "$k"): $p" || mal "$(basename "$k"): $p (640 root, grupo 101)"
done
# la clave la lee el gid 101 (el del proxy): en el servidor, ese gid puede ser de otro (en Debian 13, _ssh)
g101=$(getent group 101 || true)
miembros=$(cut -d: -f4 <<<"$g101" | tr ',' ' ')
primarios=$(awk -F: '$4 == 101 {printf "%s ", $1}' /etc/passwd)
if [ -z "$g101" ]; then
  ok "el gid 101 (el del proxy, que lee la clave del certificado) no es de nadie en el servidor"
elif [ -n "${miembros// /}${primarios// /}" ]; then
  mal "el gid 101 («${g101%%:*}»), que lee la clave del certificado, lo tienen: $miembros $primarios(sácalos de ese grupo)"
else
  av "el gid 101 es «${g101%%:*}» en el servidor, sin cuentas: un proceso con ese grupo leería la clave del certificado (docs/bastionado.md, Pendiente)"
fi

# ---------------------------------------------------------------------------------------------------- núcleo
titulo "Núcleo"
for par in kernel.kptr_restrict=2 kernel.dmesg_restrict=1 kernel.unprivileged_bpf_disabled=1 \
           net.ipv4.conf.all.accept_redirects=0 net.ipv4.conf.all.send_redirects=0 \
           net.ipv4.conf.all.accept_source_route=0 fs.protected_symlinks=1 fs.suid_dumpable=0; do
  v=$(sysctl -n "${par%=*}" 2>/dev/null)
  if [ "$v" = "${par#*=}" ] || { [ "${par%=*}" = kernel.unprivileged_bpf_disabled ] && [ "$v" = 2 ]; }; then ok "$par"
  else av "${par%=*} = ${v:-?} (se esperaba ${par#*=})"; fi
done

# el filtro de origen, «flexible» (2) o apagado (0): el estricto (1) tira lo que vuelve por otro camino que el de ida
for par in net.ipv4.conf.all.rp_filter net.ipv4.conf.default.rp_filter; do
  v=$(sysctl -n "$par" 2>/dev/null)
  if [ "$v" = 1 ]; then av "$par = 1 (estricto): con rutas por varias puertas, una respuesta que vuelve por otro camino se tira (se esperaba 2)"
  else ok "$par = ${v:-?} (no estricto)"; fi
done

v=$(sysctl -n net.ipv6.conf.all.disable_ipv6 2>/dev/null)
case "$v" in
  1 | "") ok "IPv6 apagado (net.ipv6.conf.all.disable_ipv6${v:+ = 1}${v:-: el núcleo no lo tiene})" ;;
  *) av "net.ipv6.conf.all.disable_ipv6 = $v (se esperaba 1: un anuncio de router le daría una IPv6 global)" ;;
esac
if ip -6 addr show scope global 2>/dev/null | grep -q inet6; then
  mal "el servidor tiene IPv6 global: $(ip -6 -o addr show scope global | awk '{printf "%s %s ", $2, $4}')"
fi

echo
echo "Resumen: $N_OK OK, $N_AVISO avisos, $N_FALLO fallos."
[ "$N_FALLO" = 0 ]
