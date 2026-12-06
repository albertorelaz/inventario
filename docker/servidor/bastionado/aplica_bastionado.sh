#!/bin/bash
# Bastionado del servidor del inventario (Debian 12 o 13 con Docker): cortafuegos sin salida a internet (con una guarda
# de capa 2 en cada tarjeta), SSH solo con clave y desde la administración, sudo con contraseña, auditd, registros al
# syslog interno (con latido), hora y paquetes de servidores internos, actualizaciones de seguridad desatendidas,
# AIDE, Docker y los contenedores endurecidos y la carpeta de la que el servidor de copias recoge las copias cifradas.
# Lo explica docs/bastionado.md.
#
# Lo de cada organización va en /etc/bastionado/bastionado.conf (copia de bastionado.conf.ejemplo; no va a git).
# Como root, en el servidor, desde esta carpeta (una copia de docker/servidor/bastionado):
#   bash aplica_bastionado.sh                     enseña lo que cambiaría, sin cambiar nada
#   bash aplica_bastionado.sh --aplicar           lo cambia; antes guarda lo que había en /var/backups/bastionado
#   bash aplica_bastionado.sh --confirmar         desde una sesión SSH NUEVA: se queda el cortafuegos y el SSH nuevos
#   bash aplica_bastionado.sh --solo ssh,sudo     solo esas partes (con o sin --aplicar)
#   bash aplica_bastionado.sh --ventana 30 tcp:192.0.2.90:443    abre esa salida 30 minutos (0: la cierra ya)
#   bash aplica_bastionado.sh --genera CARPETA    solo escribe en CARPETA los ficheros que pondría (sin ser root)
# El cortafuegos, el SSH y la regla NOPASSWD de cloud-init que se quita quedan a prueba MINUTOS_CONFIRMAR minutos: si
# nadie confirma desde una sesión nueva, vuelven solos a como estaban (así nadie se queda fuera), también si el servidor
# se reinicia antes. Se puede lanzar las veces que haga falta: lo que ya está igual no se toca. Para deshacer un
# --aplicar (o una parte de él): deshace_bastionado.sh --carpeta; para volver a como estaba todo antes del primer
# bastionado: deshace_bastionado.sh.
set -euo pipefail
shopt -u patsub_replacement 2>/dev/null || true      # que un «&» de una URL no cambie nada al sustituir
shopt -s lastpipe        # «... | pon»: pon apunta en LISTA, en este mismo proceso

AQUI=$(cd "$(dirname "$(realpath "$0")")" && pwd)
PLANTILLAS=$AQUI/plantillas
CONF=${BASTIONADO_CONF:-/etc/bastionado/bastionado.conf}
COPIAS=/var/backups/bastionado
ORIGINAL=$COPIAS/original
# el SSH y el cortafuegos, al final: desde que se ponen corren los minutos para confirmarlos
PARTES="apt paquetes actualizaciones tiempo registros sysctl cuentas sudo auditd recogida docker compose ssh
cortafuegos aide"
GRUPO_RECOGIDA=recogida-copias
CARPETA_RECOGIDA=/var/lib/inventario-recogida

MODO=ver SOLO="" FORZAR=0 GEN="" MINUTOS_VENTANA="" SALIDAS_VENTANA=()
while [ $# -gt 0 ]; do
  case "$1" in
    --aplicar) MODO=aplicar ;;
    --confirmar) MODO=confirmar ;;
    --forzar) FORZAR=1 ;;
    --solo) SOLO=${2:?--solo necesita las partes, separadas por comas}; shift ;;
    --genera) MODO=genera GEN=${2:?--genera necesita una carpeta}; shift ;;
    --ventana)
      MODO=ventana MINUTOS_VENTANA=${2:?--ventana necesita los minutos}; shift
      while [ $# -gt 1 ] && [[ $2 != --* ]]; do SALIDAS_VENTANA+=("$2"); shift; done ;;
    -h | --help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
    *) echo "No sé qué es «$1» (--help)" >&2; exit 2 ;;
  esac
  shift
done

# lo común a los tres scripts: los datos de bastionado.conf, comprobarlos y ayudas
# shellcheck source-path=SCRIPTDIR source=comun.sh
. "$AQUI/comun.sh"

# ----------------------------------------------------------------------------------------- generar los ficheros
LISTA=()        # "parte|destino|permisos"
pon() {         # pon PARTE DESTINO PERMISOS < contenido
  mkdir -p "$GEN$(dirname "$2")"
  cat > "$GEN$2"
  LISTA+=("$1|$2|$3")
}
plantilla() {   # plantilla NOMBRE [CLAVE VALOR]... → la plantilla con cada @CLAVE@ cambiado por su valor
  local t
  t=$(<"$PLANTILLAS/$1")
  shift
  while [ $# -gt 0 ]; do
    t=${t//"@$1@"/"$2"}
    shift 2
  done
  if [[ $t =~ @[A-Z_]+@ ]]; then falla "plantilla sin rellenar: ${BASH_REMATCH[0]}"; fi
  printf '%s\n' "$t"
}
conjunto() {    # conjunto NOMBRE TIPO CON_INTERVALOS ELEMENTOS... → un set de nftables
  local nombre=$1 tipo=$2 intervalos=$3
  shift 3
  printf '\tset %s {\n\t\ttype %s\n' "$nombre" "$tipo"
  if [ "$intervalos" = si ]; then
    if [[ $tipo == *.* ]]; then printf '\t\tflags interval\n'; else printf '\t\tflags interval\n\t\tauto-merge\n'; fi
  fi
  if [ $# -gt 0 ]; then
    local elementos
    elementos=$(printf '%s, ' "$@")
    printf '\t\telements = { %s }\n' "${elementos%, }"
  fi
  printf '\t}\n'
}
# «tcp:192.0.2.0/24:5000-5010» → «192.0.2.0/24 . tcp . 5000-5010»; «192.0.2.80:80» → «192.0.2.80 . 80»
salidas() { local s p r q; for s in "$@"; do IFS=: read -r p r q <<<"$s"; echo "$r . $p . $q"; done; }
destinos() { local d; for d in "$@"; do echo "${d%:*} . ${d##*:}"; done; }

genera_cortafuegos() {
  local web=() usuarios escaneo dhcp_e="" dhcp_s="" syslog=() a=() uid_apt
  # los puertos que publica el proxy, del .env (PUERTO_HTTP...: 80 y 443 si no los dice) y los de PUERTOS_WEB_EXTRA
  mapfile -t web < <(puertos_web)
  # apt descarga con el usuario _apt (42 en Debian, pero se mira)
  uid_apt=$(id -u _apt 2>/dev/null || echo 42)
  read -ra usuarios <<<"${REDES_USUARIOS:-0.0.0.0/0}"
  read -ra escaneo <<<"${PUERTOS_ESCANEO:-1-65535}"
  [ -z "$SERVIDOR_SYSLOG" ] || syslog=("$SERVIDOR_SYSLOG . $SYSLOG_PROTOCOLO . $SYSLOG_PUERTO")
  if [ "$USA_DHCP" = si ]; then
    dhcp_e=$'\t\t# DHCP (el servidor coge su IP por DHCP)\n\t\tudp sport 67 udp dport 68 accept'
    dhcp_s=$'\t\tudp sport 68 udp dport 67 accept'
  fi
  local c
  c=$(
    # shellcheck disable=SC2086  # las listas del .conf van separadas por espacios
    {
      # la IP principal del servidor: lo único a lo que se entra (SSH, la web, el ping, ENTRADA_EXTRA). Sin IP_PRINCIPAL,
      # cualquiera de las suyas: a la entrada solo llega lo que va a una IP del servidor, y lo que Docker publica, a las
      # que publique (todas, o la de IP_SERVICIO del .env)
      conjunto principal ipv4_addr si "${IP_PRINCIPAL:-0.0.0.0/0}"
      conjunto admin ipv4_addr si $RED_ADMIN
      conjunto monitorizacion ipv4_addr si $RED_MONITORIZACION
      conjunto recogida ipv4_addr si $RECOGIDA_IP
      conjunto usuarios ipv4_addr si "${usuarios[@]}"
      conjunto puertos_web inet_service si "${web[@]}"
      # con RED_CONTENEDORES aunque esté dentro de DOCKER_REDES (lo pide carga_conf): de ella depende que un usuario sin
      # root no llegue a la base por 127.0.0.1 (auto-merge las junta)
      conjunto redes_docker ipv4_addr si $DOCKER_REDES "${DOCKER_BIP%.*}.0/${DOCKER_BIP#*/}" "$RED_CONTENEDORES"
      # el tramo dinámico de las dos redes de compose.override.yaml: solo la web (la base, tareas, lecturas y el proxy,
      # IP fija)
      conjunto contenedores_con_salida ipv4_addr si "$BASE_CONTENEDORES.64/26" "$BASE_CONTENEDORES.192/26"
      # la IP fija de lecturas (la lectura SNMP periódica): solo SNMP y DNS (cadena salida_lecturas)
      conjunto contenedor_lecturas ipv4_addr no "$BASE_CONTENEDORES.132"
      conjunto dns ipv4_addr si $SERVIDORES_DNS
      conjunto ntp ipv4_addr si $SERVIDORES_NTP
      conjunto syslog "ipv4_addr . inet_proto . inet_service" si "${syslog[@]}"
      mapfile -t a < <(destinos $APT_DESTINOS)
      conjunto paquetes "ipv4_addr . inet_service" no "${a[@]}"
      mapfile -t a < <(destinos $REGISTRO_DESTINOS)
      conjunto registro "ipv4_addr . inet_service" no "${a[@]}"
      conjunto correo ipv4_addr si $SERVIDORES_CORREO
      conjunto puertos_correo inet_service si $PUERTOS_CORREO
      conjunto ldap ipv4_addr si $SERVIDORES_LDAP
      conjunto puertos_ldap inet_service si $PUERTOS_LDAP
      conjunto escaneo ipv4_addr si $RANGOS_ESCANEO
      conjunto puertos_escaneo inet_service si "${escaneo[@]}"
      conjunto snmp ipv4_addr si $RANGOS_SNMP
      conjunto puertos_snmp inet_service si $PUERTOS_SNMP
      # la API de los cortafuegos (HTTPS, solo de lecturas y de la web): vacío, a ninguno
      conjunto api ipv4_addr si $RANGOS_API
      conjunto puertos_api inet_service si $PUERTOS_API
      mapfile -t a < <(salidas $SALIDA_EXTRA_SERVIDOR)
      conjunto extra_servidor "ipv4_addr . inet_proto . inet_service" si "${a[@]}"
      mapfile -t a < <(salidas $SALIDA_EXTRA_WEB)
      conjunto extra_web "ipv4_addr . inet_proto . inet_service" si "${a[@]}"
      mapfile -t a < <(salidas $ENTRADA_EXTRA)
      conjunto extra_entrada "ipv4_addr . inet_proto . inet_service" si "${a[@]}"
    } | sed '$!s/^\t}$/\t}\n/'
  )
  plantilla cortafuegos.nft CONJUNTOS "$c" PUERTO_SSH "$PUERTO_SSH" DHCP_ENTRADA "$dhcp_e" DHCP_SALIDA "$dhcp_s" \
    UID_APT "$uid_apt" | sed '/^$/{N;/^\n$/D}' | pon cortafuegos /etc/bastionado/cortafuegos-a-prueba.nft 600
  plantilla bastionado-cortafuegos.service | pon cortafuegos /etc/systemd/system/bastionado-cortafuegos.service 644
  plantilla bastionado-alarma@.service | pon cortafuegos /etc/systemd/system/bastionado-alarma@.service 644
  genera_guarda_l2
}

# ------------------------------------------------------------------------------- la guarda de capa 2 (tarjetas)
# Las tarjetas que se guardan, en TARJETAS_L2: «nombre MAC IP...» cada una. Las de TARJETAS, o todas las que tienen
# IPv4 salvo las de Docker (docker0, br-*, veth*) y lo.
TARJETAS_L2=()
tarjetas_l2() {
  local t mac ips
  TARJETAS_L2=()
  while read -r t; do
    mac=$(cat "/sys/class/net/$t/address" 2>/dev/null || true)
    [[ $mac =~ ^[0-9a-f]{2}(:[0-9a-f]{2}){5}$ ]] || { aviso "la tarjeta $t no existe o no tiene MAC: sin guarda de capa 2"; continue; }
    ips=$(ip -o -4 addr show dev "$t" scope global 2>/dev/null | awk '{split($4, a, "/"); printf "%s ", a[1]}')
    [ -n "$ips" ] || [ "$USA_DHCP" = si ] || { aviso "la tarjeta $t no tiene IPv4: sin guarda de capa 2"; continue; }
    TARJETAS_L2+=("$t $mac $ips")
  done < <(
    if [ -n "$TARJETAS" ]; then
      # shellcheck disable=SC2086  # la lista del .conf va separada por espacios
      printf '%s\n' $TARJETAS
    else
      ip -o -4 addr show scope global 2>/dev/null | awk '{print $2}' | grep -vE '^(lo|docker0|br-.*|veth.*)$' | sort -u
    fi
  )
}
# Lo que el servidor manda por sus tarjetas, también lo que fabrica a mano el descubrimiento (AF_PACKET, con NET_RAW:
# no pasa por las cadenas de IP de cortafuegos.nft): solo con la MAC y las IPs de la tarjeta (la principal y las
# secundarias; sin suplantar a nadie, ni por ARP) y solo a las redes con las que el servidor habla (todas las de
# bastionado.conf). Internet, nunca (salvo que REDES_USUARIOS esté vacío: entonces solo quita la suplantación). Necesita
# núcleo 5.16 y nftables 1.0.1 o más nuevos (Debian 12 y 13). Con GUARDA_L2="no", el fichero solo quita la tabla.
genera_guarda_l2() {
  local permitidas=() t mac ips cadenas="" dispositivos="" n=0 d
  TARJETAS_L2=()
  [ "$GUARDA_L2" = no ] || tarjetas_l2
  # las redes con las que habla el servidor: todas las de bastionado.conf
  read -ra permitidas <<<"${REDES_USUARIOS:-0.0.0.0/0} $RED_ADMIN $RED_MONITORIZACION $RECOGIDA_IP $SERVIDORES_DNS \
    $SERVIDORES_NTP $SERVIDOR_SYSLOG $SERVIDORES_CORREO $SERVIDORES_LDAP $RANGOS_ESCANEO $RANGOS_SNMP $RANGOS_API"
  for d in $APT_DESTINOS $REGISTRO_DESTINOS; do permitidas+=("${d%:*}"); done
  for d in $SALIDA_EXTRA_SERVIDOR $SALIDA_EXTRA_WEB $ENTRADA_EXTRA; do IFS=: read -r _ d _ <<<"$d"; permitidas+=("$d"); done
  # las IPs del servidor son las de cada tarjeta, todas (también las secundarias: el escáner barre por ARP desde la de
  # cada red, y lecturas sale por ellas). Una de IP_PRINCIPAL o IPS_SECUNDARIAS que no está en ninguna, no: con una
  # errata sería la de otro (la puerta de enlace...) y el descubrimiento podría suplantarlo, que es lo que la guarda
  # quita. Cuando esté puesta, se vuelve a aplicar (comprueba_bastionado.sh da FALLO por una IP de la tarjeta que no está
  # en su guarda)
  local faltan=() x
  for x in $IP_PRINCIPAL $IPS_SECUNDARIAS; do
    x=${x%/*}
    for t in "${TARJETAS_L2[@]}"; do [[ " $t " != *" $x "* ]] || continue 2; done
    faltan+=("$x")
  done
  if [ ${#faltan[@]} -gt 0 ] && [ ${#TARJETAS_L2[@]} -gt 0 ]; then
    aviso "${faltan[*]} (IP_PRINCIPAL o IPS_SECUNDARIAS) no está en ninguna tarjeta del servidor: la guarda de capa 2 no la deja salir, ni por ARP (¿falta en la configuración de la red, o es una errata?). Cuando esté puesta: --solo cortafuegos --aplicar"
  fi
  for t in "${TARJETAS_L2[@]}"; do
    read -r t mac ips <<<"$t"
    n=$((n + 1))
    if [ -d "/proc/net/vlan" ] && [ -e "/proc/net/vlan/$t" ] || [ -d "/sys/class/net/$t/bonding" ] || [ -d "/sys/class/net/$t/bridge" ]; then
      aviso "$t es una VLAN, un bond o un puente: la guarda va en $t, pero una trama hecha a mano en la tarjeta de debajo no pasa por ella (lo para el switch: DAI, seguridad de puerto)"
    fi
    cadenas+=$'\n'"	chain egreso_$n {"$'\n'
    cadenas+="		# $t ($mac)"$'\n'
    cadenas+="		type filter hook egress device \"$t\" priority 0; policy drop;"$'\n'
    cadenas+="		ether saddr != $mac counter drop"$'\n'
    if [ "$USA_DHCP" = si ]; then
      # con DHCP la IP puede cambiar: no se mira la de origen (solo la MAC y los destinos)
      cadenas+="		ether type ip udp sport 68 udp dport 67 accept"$'\n'
      cadenas+="		ether type arp arp saddr ether $mac accept"$'\n'
      cadenas+="		ether type ip ip daddr @permitidas accept"$'\n'
    else
      # shellcheck disable=SC2086  # una IP por palabra
      ips=$(printf '%s, ' $ips)
      ips=${ips%, }
      cadenas+="		ether type arp arp saddr ether $mac arp saddr ip { $ips } accept"$'\n'
      cadenas+="		ether type ip ip saddr { $ips } ip daddr @permitidas accept"$'\n'
    fi
    cadenas+="		limit rate 10/minute burst 20 packets log prefix \"bastionado-l2: \" level warn"$'\n'
    cadenas+="		counter drop"$'\n'
    cadenas+="	}"$'\n'
    dispositivos+=" $(nombre_dispositivo "$t")"
  done
  {
    echo "#!/usr/sbin/nft -f"
    echo "# Guarda de capa 2 del servidor del inventario (tabla netdev bastionado_l2). La genera aplica_bastionado.sh con"
    echo "# bastionado.conf y las tarjetas del servidor: no se edita a mano. La carga bastionado-guarda-l2.service al arrancar."
    echo "table netdev bastionado_l2"
    echo "delete table netdev bastionado_l2"
    if [ "$n" -gt 0 ]; then
      echo
      echo "table netdev bastionado_l2 {"
      conjunto permitidas ipv4_addr si "${permitidas[@]}"
      printf '%s' "$cadenas"
      echo "}"
    fi
  } | pon cortafuegos /etc/bastionado/guarda-l2-a-prueba.nft 600
  if [ "$GUARDA_L2" = si ] && [ "$n" = 0 ]; then aviso "GUARDA_L2: no hay tarjetas con IPv4 que guardar (¿TARJETAS?)"; fi
  local espera=""
  for d in $dispositivos; do espera+="Requires=$d"$'\n'"After=$d"$'\n'; done
  plantilla bastionado-guarda-l2.service DISPOSITIVOS "${espera%$'\n'}" |
    pon cortafuegos /etc/systemd/system/bastionado-guarda-l2.service 644
}
nombre_dispositivo() {   # la unidad de systemd de una tarjeta: sys-subsystem-net-devices-eth0.device
  if hay systemd-escape; then systemd-escape -p --suffix=device "/sys/subsystem/net/devices/$1"
  else echo "sys-subsystem-net-devices-${1//-/\\x2d}.device"; fi
}

genera() {
  local codename componentes="main non-free-firmware" llavero s
  codename=$(. /etc/os-release 2>/dev/null && echo "${VERSION_CODENAME:-}")
  codename=${codename:-trixie}

  # apt: de la réplica o del proxy interno
  if [ "$APT_MODO" = replica ]; then
    s=$(sed -n 's/^Components:[[:space:]]*//p' /etc/apt/sources.list.d/debian.sources 2>/dev/null | head -1 || true)
    [ -z "$s" ] || componentes=$s
    # la clave de Debian con la que se comprueban las firmas (.pgp en Debian 13, .gpg en el 12)
    llavero=$(sed -n 's/^Signed-By:[[:space:]]*//p' /etc/apt/sources.list.d/debian.sources 2>/dev/null | head -1 || true)
    for s in /usr/share/keyrings/debian-archive-keyring.pgp /usr/share/keyrings/debian-archive-keyring.gpg; do
      [ -n "$llavero" ] || [ ! -f "$s" ] || llavero=$s
    done
    plantilla apt-replica.sources APT_REPLICA_URL "$APT_REPLICA_URL" APT_REPLICA_SEGURIDAD_URL \
      "$APT_REPLICA_SEGURIDAD_URL" CODENAME "$codename" COMPONENTES "$componentes" \
      LLAVERO "${llavero:-/usr/share/keyrings/debian-archive-keyring.gpg}" |
      pon apt /etc/apt/sources.list.d/debian.sources 644
    # las líneas de sources.list, comentadas: todo sale de la réplica
    if grep -qE '^[[:space:]]*deb' /etc/apt/sources.list 2>/dev/null; then
      sed -E 's/^([[:space:]]*deb)/# (bastionado: de la réplica, en debian.sources) \1/' /etc/apt/sources.list |
        pon apt /etc/apt/sources.list 644
    fi
  else
    plantilla apt-proxy.conf APT_PROXY_URL "$APT_PROXY_URL" | pon apt /etc/apt/apt.conf.d/01bastionado-proxy 644
  fi
  plantilla apt-actualizaciones.conf REINICIO "$([ "$REINICIO_AUTOMATICO" = si ] && echo true || echo false)" \
    HORA_REINICIO "$HORA_REINICIO" | pon actualizaciones /etc/apt/apt.conf.d/52bastionado-actualizaciones 644

  # la hora
  if [ -n "$SERVIDORES_NTP" ]; then
    if hay chronyd || [ -f /etc/chrony/chrony.conf ]; then
      plantilla chrony-bastionado.sources SERVIDORES "$(printf 'server %s iburst\n' $SERVIDORES_NTP)" |
        pon tiempo /etc/chrony/sources.d/bastionado.sources 644
      if grep -qE '^[[:space:]]*(pool|server|peer|sourcedir[[:space:]]+/run/chrony-dhcp)' /etc/chrony/chrony.conf 2>/dev/null; then
        sed -E 's/^([[:space:]]*(pool|server|peer|sourcedir[[:space:]]+\/run\/chrony-dhcp))/# (bastionado: los NTP internos, en sources.d) \1/' \
          /etc/chrony/chrony.conf | pon tiempo /etc/chrony/chrony.conf 644
      fi
    else
      plantilla timesyncd-bastionado.conf SERVIDORES "$SERVIDORES_NTP" |
        pon tiempo /etc/systemd/timesyncd.conf.d/90-bastionado.conf 644
    fi
  fi

  # los registros
  plantilla journald-bastionado.conf | pon registros /etc/systemd/journald.conf.d/90-bastionado.conf 644
  # el latido cada 15 minutos: si deja de llegar al syslog interno, el servidor ha dejado de mandar registros
  plantilla bastionado-latido.service | pon registros /etc/systemd/system/bastionado-latido.service 644
  plantilla bastionado-latido.timer | pon registros /etc/systemd/system/bastionado-latido.timer 644
  if [ -n "$SERVIDOR_SYSLOG" ]; then
    plantilla rsyslog-bastionado.conf SERVIDOR_SYSLOG "$SERVIDOR_SYSLOG" SYSLOG_PUERTO "$SYSLOG_PUERTO" \
      SYSLOG_PROTOCOLO "$SYSLOG_PROTOCOLO" | pon registros /etc/rsyslog.d/90-bastionado.conf 644
  fi

  plantilla sysctl-bastionado.conf | pon sysctl /etc/sysctl.d/90-bastionado.conf 644

  # sudo, con contraseña; si el grupo no es el «sudo» de Debian, se le da
  local regla="# (el grupo sudo ya tiene sudo, con contraseña, en /etc/sudoers)"
  [ "$GRUPO_ADMIN" = sudo ] || regla="%$GRUPO_ADMIN ALL=(ALL:ALL) ALL"
  plantilla sudoers-bastionado REGLA "$regla" | pon sudo /etc/sudoers.d/90-bastionado 440
  # cloud-init (los servidores de nube): que no vuelva a poner la regla NOPASSWD ni a borrar y rehacer las claves SSH
  # del servidor si cambia la instancia. Solo si está (con --genera, siempre: para verlo)
  if [ -f /etc/cloud/cloud.cfg ] || [ "$MODO" = genera ]; then
    plantilla cloud-init-bastionado.cfg | pon sudo /etc/cloud/cloud.cfg.d/99-bastionado.cfg 644
  fi

  # SSH
  local grupos=$GRUPO_ADMIN puerto="" escucha=""
  [ -z "$RECOGIDA_IP" ] || grupos="$grupos $GRUPO_RECOGIDA"
  [ "$PUERTO_SSH" = 22 ] || puerto="Port $PUERTO_SSH"$'\n'
  # solo en la IP principal; ListenAddress no es «el primero que se lee»: se suman todas (también una de sshd_config)
  [ -z "$IP_PRINCIPAL" ] ||
    escucha="# solo en la IP principal del servidor (IP_PRINCIPAL); en las demás no escucha"$'\n'"ListenAddress $IP_PRINCIPAL"$'\n'
  plantilla sshd-bastionado.conf PUERTO "$puerto" ESCUCHA "$escucha" GRUPOS_SSH "$grupos" |
    pon ssh /etc/ssh/sshd_config.d/01-bastionado.conf 644
  # que sshd se reintente al arrancar si la IP principal aún no está (si no, se queda parado: nadie entra). En todos,
  # también sin IP_PRINCIPAL: espera a network-online.target y se reintenta cada 10 segundos, falle por lo que falle
  plantilla ssh-bastionado.conf | pon ssh /etc/systemd/system/ssh.service.d/bastionado.conf 644
  plantilla bastionado-aviso.txt | pon ssh /etc/ssh/bastionado-aviso.txt 644
  plantilla inactividad.sh | pon ssh /etc/profile.d/bastionado-inactividad.sh 644

  # auditd: sin las líneas -w de lo que no existe aquí; con las claves SSH de cada administrador
  local claves="" u casa
  for u in $(miembros_admin); do
    casa=$(getent passwd "$u" | cut -d: -f6)
    [ -z "$casa" ] || [ ! -d "$casa" ] || claves+="-w $casa/.ssh -p wa -k ssh_claves"$'\n'
  done
  plantilla auditd-bastionado.rules CLAVES_SSH "${claves%$'\n'}" INVENTARIO_DIR "$INVENTARIO_DIR" |
    while IFS= read -r linea; do
      if [[ $linea =~ ^-w\ ([^ ]+)\  ]] && [ ! -e "${BASH_REMATCH[1]}" ]; then continue; fi
      printf '%s\n' "$linea"
    done | pon auditd /etc/audit/rules.d/50-bastionado.rules 640
  if [ -n "$SERVIDOR_SYSLOG" ] && [ -f /etc/audit/plugins.d/syslog.conf ]; then
    sed -E 's/^[[:space:]]*active[[:space:]]*=.*/active = yes/' /etc/audit/plugins.d/syslog.conf |
      pon auditd /etc/audit/plugins.d/syslog.conf 640
  fi

  # las copias, para que las recoja el servidor de copias
  if [ -n "$RECOGIDA_IP" ]; then
    plantilla deja-copias.sh DIAS "$RECOGIDA_DIAS" CARPETA "$CARPETA_RECOGIDA" GRUPO "$GRUPO_RECOGIDA" |
      pon recogida /usr/local/sbin/bastionado-deja-copias 755
    plantilla recogida-copias.conf |
      pon recogida /etc/systemd/system/inventario-copia.service.d/bastionado-recogida.conf 644
    printf 'restrict,from="%s",command="/usr/bin/rrsync -ro %s/" %s\n' "$RECOGIDA_IP" "$CARPETA_RECOGIDA" \
      "$RECOGIDA_CLAVE" | pon recogida "/var/lib/$GRUPO_RECOGIDA/.ssh/authorized_keys" 644
  fi

  # Docker: lo que había en daemon.json se queda (las redes, por ejemplo) y se añade lo del bastionado
  local dns=""
  [ -z "$SERVIDORES_DNS" ] || dns="  \"dns\": [$(printf '"%s", ' $SERVIDORES_DNS | sed 's/, $//')],"$'\n'
  plantilla daemon.json DOCKER_BIP "$DOCKER_BIP" DOCKER_REDES "${DOCKER_REDES%% *}" DNS "$dns" > "$GEN/.daemon.json"
  # también sin daemon.json de antes (con {}): así sale igual la primera vez y las siguientes, y lanzarlo otra vez no
  # cambia el fichero ni reinicia Docker
  if hay python3; then
    python3 -I - /etc/docker/daemon.json "$GEN/.daemon.json" <<'EOF' | pon docker /etc/docker/daemon.json 644
import json, os, sys
antes = json.load(open(sys.argv[1])) if os.path.isfile(sys.argv[1]) and os.path.getsize(sys.argv[1]) else {}
antes.update(json.load(open(sys.argv[2])))
print(json.dumps(antes, indent=2, ensure_ascii=False))
EOF
  else
    pon docker /etc/docker/daemon.json 644 < "$GEN/.daemon.json"
  fi
  rm -f "$GEN/.daemon.json"

  # los contenedores (compose.override.yaml, junto a compose.yaml)
  local pull="" pull_comentario=""
  if [ "$IMAGENES" = carga ]; then
    pull="    pull_policy: never"
    pull_comentario="#   - pull_policy: never: las imágenes llegan con carga_imagenes.sh (docker save en el puesto de"$'\n'
    pull_comentario+="#     administración y docker load aquí); el servidor no las descarga nunca y docker compose pull"$'\n'
    pull_comentario+="#     (actualizar.sh) se las salta."
  fi
  plantilla compose.override.yaml PULL "$pull" PULL_COMENTARIO "$pull_comentario" \
    MEMORIA_DB "$MEMORIA_DB" MEMORIA_WEB "$MEMORIA_WEB" MEMORIA_DESCUBRIMIENTO "$MEMORIA_DESCUBRIMIENTO" \
    MEMORIA_PROXY "$MEMORIA_PROXY" MEMORIA_TAREAS "$MEMORIA_TAREAS" MEMORIA_LECTURAS "$MEMORIA_LECTURAS" \
    IP_DB "$BASE_CONTENEDORES.130" IP_TAREAS "$BASE_CONTENEDORES.131" IP_LECTURAS "$BASE_CONTENEDORES.132" \
    IP_PROXY "$BASE_CONTENEDORES.11" \
    IP_REDIRECCION "$BASE_CONTENEDORES.12" BASE "$BASE_CONTENEDORES" | sed '/^$/{N;/^\n$/D}' | grep -v '^$' |
    sed 's/^networks:$/\nnetworks:/' | pon compose "$INVENTARIO_DIR/compose.override.yaml" 644

  genera_cortafuegos

  plantilla aide-bastionado INVENTARIO_DIR "$INVENTARIO_DIR" | pon aide /etc/aide/aide.conf.d/99_aide_bastionado 644
}

# ------------------------------------------------------------------------------------------------ las cuentas
con_clave() {
  local casa
  casa=$(getent passwd "$1" | cut -d: -f6)
  [ -n "$casa" ] && [ -s "$casa/.ssh/authorized_keys" ]
}

# Antes de cambiar el SSH: que quede alguien que pueda entrar
comprueba_ssh() {
  local u con=0 quien=${SUDO_USER:-}
  for u in $(miembros_admin); do
    if con_clave "$u"; then con=$((con + 1)); else aviso "$u (de $GRUPO_ADMIN) no tiene ~/.ssh/authorized_keys: no podrá entrar"; fi
    [ "$(estado_contrasena "$u")" = P ] ||
      aviso "$u no tiene contraseña: podrá entrar, pero sin una regla NOPASSWD no podrá usar sudo (sudo passwd $u)"
  done
  ((con > 0)) || { echo "   Nadie de $GRUPO_ADMIN tiene clave SSH: el SSH nuevo dejaría a todos fuera"; return 1; }
  if [ -n "$quien" ] && [ "$quien" != root ]; then
    miembros_admin | grep -x "$quien" >/dev/null || { echo "   Tú ($quien) no estás en el grupo $GRUPO_ADMIN"; return 1; }
    con_clave "$quien" || { echo "   Tú ($quien) no tienes clave SSH en ~/.ssh/authorized_keys"; return 1; }
  fi
}
# Antes del cortafuegos: que esta sesión venga de la red de administración
comprueba_origen() {
  local c
  c=$(cliente_ssh)
  [ -z "$c" ] || ! es_ip "$c" || en_alguna "$c" "$RED_ADMIN" ||
    { echo "   Esta sesión viene de $c, que no está en RED_ADMIN ($RED_ADMIN): te quedarías fuera"; return 1; }
  comprueba_principal
}
# Antes del SSH y del cortafuegos, con IP_PRINCIPAL: que sea de este servidor, fija, y que esta sesión haya entrado por
# ella (con lo nuevo solo se entra por ella: la confirmación desde una sesión nueva, también)
comprueba_principal() {
  [ -n "$IP_PRINCIPAL" ] || return 0
  local s tipo
  tipo=$(ips_servidor | awk -v p="$IP_PRINCIPAL" '{split($2, a, "/")} a[1] == p && !n++ {print $3}')
  if [ -z "$tipo" ]; then
    echo "   IP_PRINCIPAL ($IP_PRINCIPAL) no es de este servidor (ip -4 addr): el SSH solo contestaría en ella y nadie entraría"
    return 1
  fi
  # una de DHCP caduca: con USA_DHCP="no" el cortafuegos no deja renovarla y, horas después de confirmar, el servidor
  # se queda sin ella y sin nada en lo que contesten el SSH y la web (habría que ir a la consola)
  if [ "$tipo" = dinamica ]; then
    echo "   IP_PRINCIPAL ($IP_PRINCIPAL) la ha dado un DHCP (ip -4 addr: dynamic) y caduca: el cortafuegos no deja renovarla y el SSH y la web, que solo contestan en ella, se quedarían sin IP. Ponla fija en la configuración de la red y vuelve a lanzarlo"
    return 1
  fi
  s=$(servidor_ssh)
  [ -z "$s" ] || [ "$s" = "$IP_PRINCIPAL" ] ||
    { echo "   Esta sesión ha entrado por $s y lo nuevo solo deja entrar por IP_PRINCIPAL ($IP_PRINCIPAL): entra por esa y lánzalo desde ahí"; return 1; }
}

# La red del servidor frente a bastionado.conf (varias IPs y rutas estáticas): solo avisa. Lo mismo, con más detalle,
# en comprueba_bastionado.sh
avisos_red() {
  local t ip tipo n=0 x env
  while read -r t ip tipo; do
    n=$((n + 1))
    if [ "$tipo" = dinamica ] && [ "$USA_DHCP" = no ]; then
      aviso "$ip ($t) es de DHCP y USA_DHCP=\"no\": el cortafuegos no deja renovarla y el servidor se quedaría sin ella"
    fi
    if [ -n "$IP_PRINCIPAL" ] && [ "${ip%/*}" != "$IP_PRINCIPAL" ] && ! [[ " $IPS_SECUNDARIAS " =~ \ ${ip%/*}(/[0-9]+)?\  ]]; then
      aviso "$ip ($t) no está en IP_PRINCIPAL ni en IPS_SECUNDARIAS: ¿es del servidor? (la guarda de capa 2 la deja salir igual)"
    fi
  done < <(ips_servidor)
  if [ -z "$IP_PRINCIPAL" ] && ((n > 1)); then
    aviso "el servidor tiene $n IPs y IP_PRINCIPAL está vacío: SSH, la web y el ping contestan en todas (docs/bastionado.md, «Un servidor con varias IPs y rutas estáticas»)"
  fi
  for x in $IPS_SECUNDARIAS; do
    ips_servidor | awk '{split($2, a, "/"); print a[1]}' | grep -qxF "${x%/*}" ||
      aviso "IPS_SECUNDARIAS: $x no está en ninguna tarjeta (ip -4 addr): el escáner no barre su red desde ella"
    [[ $x != */* ]] || en_alguna "${x%/*}" "$RANGOS_ESCANEO" ||
      aviso "IPS_SECUNDARIAS: la red de $x no está en RANGOS_ESCANEO: el escáner no llega a ella"
  done
  for x in $RUTAS; do
    ruta_esta "$x" || aviso "RUTAS: la ruta a ${x%:*} por ${x#*:} no está (ip -4 route): lo que va por ella no llega"
  done
  if [ -n "$IP_PRINCIPAL" ]; then
    env=$(valor_env IP_SERVICIO)
    [ "$env" = "$IP_PRINCIPAL" ] || [ ! -f "$INVENTARIO_DIR/.env" ] ||
      aviso "IP_SERVICIO del .env es «$env», no IP_PRINCIPAL ($IP_PRINCIPAL): la web se publica en ${env:-todas las IPs} (el cortafuegos solo la deja en la principal). Pon IP_SERVICIO=$IP_PRINCIPAL y actualizar.sh"
  fi
  # lo que no está en la configuración de la red no vuelve al reiniciar: la principal, sobre todo (el SSH y la web solo
  # contestan en ella). Antes de aplicar nada: comprueba_bastionado.sh lo mira después, con más detalle
  local red puerta todos
  todos=$(ficheros_red | paste -sd ' ' -)
  todos=${todos:-no hay ficheros de ifupdown, systemd-networkd, netplan ni NetworkManager}
  if [ -n "$IP_PRINCIPAL" ] && [ -z "$(donde_red "" "$IP_PRINCIPAL")" ]; then
    aviso "IP_PRINCIPAL ($IP_PRINCIPAL) no está en la configuración de la red ($todos): al reiniciar no vuelve, y el SSH y la web solo contestan en ella (habría que ir a la consola). Ponla ahí antes de seguir (docs/bastionado.md, «Un servidor con varias IPs y rutas estáticas»)"
  fi
  for x in $IPS_SECUNDARIAS; do
    [ -n "$(donde_red "" "${x%/*}")" ] ||
      aviso "IPS_SECUNDARIAS: $x no está en la configuración de la red ($todos): al reiniciar no vuelve"
  done
  for x in $RUTAS; do
    read -r red puerta <<<"$(partes_ruta "$x")"
    [ -n "$(donde_red "" "$red" "$puerta")" ] ||
      aviso "RUTAS: la ruta a ${x%:*} por $puerta no está en la configuración de la red ($todos): al reiniciar no vuelve"
  done
  # quien entra a la principal desde la red de una secundaria: ida por el router, vuelta directa por el cable
  entran_desde_secundarias | while read -r x red; do
    aviso "$x tiene equipos en la red de una IP secundaria ($red): llegan a la IP principal por un router y el servidor les contesta directamente por el cable, sin pasar por él. Si ese router es un cortafuegos con estado, solo ve la ida y corta el TCP (el SSH, la web): pruébalo desde uno de ellos antes de confirmar (docs/bastionado.md, «Un servidor con varias IPs y rutas estáticas», y paso 9)"
  done
}

# --------------------------------------------------------------------------------------- poner cada fichero
# guarda y devuelve, en comun.sh (también las usa deshace_bastionado.sh)
declare -A CAMBIADA=()
instala() {   # instala PARTE DESTINO PERMISOS
  local parte=$1 destino=$2 permisos=$3 nuevo=$GEN$2
  if [ -f "$destino" ] && cmp -s "$destino" "$nuevo" && [ "$(stat -c %a "$destino")" = "$permisos" ]; then
    echo "   = $destino"
    return 0
  fi
  if [ -f "$destino" ]; then
    echo "   ~ $destino"
    diff -u "$destino" "$nuevo" | sed -n '3,40p' | sed 's/^/       /' || true
  else
    echo "   + $destino (nuevo)"
  fi
  CAMBIADA[$parte]=1
  [ "$MODO" = aplicar ] || return 0
  guarda "$ORIGINAL" "$destino" "$parte"
  guarda "$RUN" "$destino" "$parte"
  mkdir -p "$(dirname "$destino")"
  install -m "$permisos" -o root -g root "$nuevo" "$destino.bastionado"
  mv "$destino.bastionado" "$destino"
}
instala_parte() {
  local e p d m
  for e in "${LISTA[@]}"; do
    IFS='|' read -r p d m <<<"$e"
    [ "$p" != "$1" ] || instala "$p" "$d" "$m"
  done
}
# un servicio que no se deja recargar no para el bastionado a medias: se avisa y se sigue
recarga() {
  if ! con_systemd; then echo "   (sin systemd: haz «systemctl $*» al arrancar)"; return 0; fi
  systemctl "$@" || aviso "systemctl $* ha fallado (míralo con systemctl status)"
}

# -------------------------------------------------------------------------------------------------- las partes
parte_apt() {
  instala_parte apt
  local f
  for f in /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; do
    [ -e "$f" ] && [ "$f" != /etc/apt/sources.list.d/debian.sources ] || continue
    if grep -qE '^[^#]*https?://' "$f"; then aviso "$f también saca paquetes de fuera: pásalo a la réplica o quítalo"; fi
  done
  if [ "$MODO" = aplicar ] && [ -n "${CAMBIADA[apt]:-}" ]; then
    # apt-get update termina bien aunque no llegue a algún origen: se miran sus errores y avisos
    apt-get update -q >"$RUN/apt-update.txt" 2>&1 || true
    if grep -qE '^(E|W): ' "$RUN/apt-update.txt"; then
      aviso "apt-get update no llega a todo (¿réplica o proxy en APT_DESTINOS?): $(head -2 "$RUN/apt-update.txt" | tr '\n' ' ')"
    else
      echo "   apt-get update: bien"
    fi
  fi
}

parte_paquetes() {
  local falta=() p
  # gnupg: las copias cifradas de la base (clave_copias.sh y copia_bd.sh, en el servidor)
  local quiero="nftables openssh-server sudo auditd unattended-upgrades aide aide-common gnupg"
  [ -z "$SERVIDOR_SYSLOG" ] || quiero+=" rsyslog"
  [ -z "$RECOGIDA_IP" ] || quiero+=" rsync python3"
  instalado chrony || instalado systemd-timesyncd || quiero+=" chrony"
  for p in $quiero; do instalado "$p" || falta+=("$p"); done
  if [ ${#falta[@]} = 0 ]; then echo "   = todos instalados"; return 0; fi
  echo "   faltan: ${falta[*]}"
  CAMBIADA[paquetes]=1
  [ "$MODO" = aplicar ] || return 0
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "${falta[@]}" >/dev/null ||
    aviso "no se han podido instalar (¿llega apt a la réplica?): las partes que los necesitan se saltan"
}

parte_actualizaciones() {
  instala_parte actualizaciones
  [ "$MODO" = aplicar ] && con_systemd || return 0
  systemctl enable --now apt-daily.timer apt-daily-upgrade.timer >/dev/null 2>&1 ||
    aviso "no se han podido activar apt-daily.timer y apt-daily-upgrade.timer"
}

parte_tiempo() {
  [ -n "$SERVIDORES_NTP" ] || { aviso "SERVIDORES_NTP vacío: la hora se queda como esté"; return 0; }
  instala_parte tiempo
  [ "$MODO" = aplicar ] && [ -n "${CAMBIADA[tiempo]:-}" ] || return 0
  if [ -f /etc/chrony/sources.d/bastionado.sources ]; then recarga restart chrony; else recarga restart systemd-timesyncd; fi
}

parte_registros() {
  instalado rsyslog || [ -z "$SERVIDOR_SYSLOG" ] || aviso "falta rsyslog (parte paquetes): no se manda nada al syslog"
  [ -n "$SERVIDOR_SYSLOG" ] || aviso "SERVIDOR_SYSLOG vacío: los registros se quedan solo en este servidor"
  instala_parte registros
  if ! systemctl is-enabled --quiet bastionado-latido.timer 2>/dev/null; then
    echo "   + el latido cada 15 minutos (bastionado-latido.timer)"
    CAMBIADA[registros]=1
  fi
  [ "$MODO" = aplicar ] && [ -n "${CAMBIADA[registros]:-}" ] || return 0
  recarga daemon-reload
  recarga enable --now bastionado-latido.timer
  recarga restart systemd-journald
  if instalado rsyslog; then
    rsyslogd -N1 >/dev/null 2>&1 || aviso "rsyslogd -N1 ve un error en la configuración"
    recarga enable rsyslog
    recarga restart rsyslog
  fi
}

parte_sysctl() {
  # apaga IPv6: una sesión que viene por IPv6 se cortaría a medias
  if [[ $(cliente_ssh) == *:* ]]; then
    aviso "esta sesión viene por IPv6 ($(cliente_ssh)) y el bastionado apaga IPv6: el núcleo no se cambia (entra por IPv4)"
    return 0
  fi
  instala_parte sysctl
  # con IPv6 apagado, ifupdown no puede poner una IPv6 (iface ... inet6): al arrancar daría la tarjeta por fallida
  local f
  ficheros_red | while read -r f; do
    if grep -qE '^[[:space:]]*iface[[:space:]]+[^[:space:]]+[[:space:]]+inet6' "$f"; then
      aviso "$f configura IPv6 (iface ... inet6) y el bastionado apaga IPv6: quita esas líneas, o ifup fallará al arrancar (las IPv4 y las rutas de después, también)"
    fi
  done
  [ "$MODO" = aplicar ] && [ -n "${CAMBIADA[sysctl]:-}" ] || return 0
  sysctl -q -e -p /etc/sysctl.d/90-bastionado.conf || aviso "alguno de los ajustes del núcleo no se ha podido poner"
}

parte_cuentas() {
  local u quien=${SUDO_USER:-}
  if ! getent group "$GRUPO_ADMIN" >/dev/null; then
    echo "   + grupo $GRUPO_ADMIN (nuevo)${quien:+, con $quien dentro}"
    CAMBIADA[cuentas]=1
    if [ "$MODO" = aplicar ]; then
      groupadd "$GRUPO_ADMIN"
      echo "grupo $GRUPO_ADMIN" >> "$ORIGINAL/cuentas.txt"
      [ -z "$quien" ] || [ "$quien" = root ] || usermod -aG "$GRUPO_ADMIN" "$quien"
    fi
  fi
  echo "   Administran (grupo $GRUPO_ADMIN): $(miembros_admin | tr '\n' ' ')"
  # el grupo docker es root sin contraseña: nadie en él
  for u in $(getent group docker | cut -d: -f4 | tr ',' ' '); do
    echo "   - $u sale del grupo docker (es como ser root sin contraseña: sudo docker, con la suya)"
    CAMBIADA[cuentas]=1
    if [ "$MODO" = aplicar ]; then
      gpasswd -d "$u" docker >/dev/null
      echo "docker $u" >> "$ORIGINAL/cuentas.txt"
    fi
  done
  [ ! -s /root/.ssh/authorized_keys ] ||
    aviso "root tiene claves en /root/.ssh/authorized_keys: no sirven (PermitRootLogin no); bórralas"
  local claves
  claves=$(find /root/.ssh /home/*/.ssh -maxdepth 1 -type f -name 'id_*' ! -name '*.pub' 2>/dev/null || true)
  [ -z "$claves" ] || aviso "claves SSH privadas en el servidor (¿a qué otros equipos dan acceso?): $(tr '\n' ' ' <<<"$claves")"
}

parte_sudo() {
  hay visudo || { aviso "falta sudo"; return 0; }
  visudo -cqf "$GEN/etc/sudoers.d/90-bastionado" || falla "visudo no acepta el sudoers generado"
  local cfg=$GEN/etc/cloud/cloud.cfg.d/99-bastionado.cfg f nopasswd hipervisor
  if [ -f "$cfg" ] && hay cloud-init; then
    { echo '#cloud-config'; cat "$cfg"; } > "$GEN/.cloud-config.yaml"
    cloud-init schema -c "$GEN/.cloud-config.yaml" >/dev/null 2>&1 ||
      aviso "cloud-init schema no acepta $(basename "$cfg"): $(cloud-init schema -c "$GEN/.cloud-config.yaml" 2>&1 | tail -1)"
  fi
  instala_parte sudo
  nopasswd_que_se_quita
  nopasswd=$(grep -rlE '^[^#]*(NOPASSWD|!authenticate)' /etc/sudoers /etc/sudoers.d 2>/dev/null || true)
  for f in "${QUITADAS[@]}"; do nopasswd=$(grep -vxF "$f" <<<"$nopasswd" || true); done
  # y lo que dice el propio sudo de cada cuenta: «Defaults !authenticate» o una regla de un @include de fuera también
  # cuentan. Las de la regla de cloud-init que se quita, no (salvo que tengan además !authenticate)
  local quitadas="" linea u cuentas=""
  for f in "${QUITADAS[@]}"; do quitadas+=" $(cuentas_nopasswd "$f" | tr '\n' ' ')"; done
  sudo_sin_contrasena | while read -r linea; do
    u=${linea%%:*}
    if [[ $linea == *'!authenticate'* || " $quitadas " != *" $u "* ]]; then cuentas+="${cuentas:+, }$u (${linea#*: })"; fi
  done
  if [ -n "$nopasswd" ] || [ -n "$cuentas" ]; then
    aviso "sudo sin contraseña${cuentas:+ para $cuentas}${nopasswd:+ en $(paste -sd ' ' - <<<"$nopasswd")} (sudo -l -U CUENTA lo dice). Quítalo: es un root regalado"
  fi
  if cloud_init_activo; then
    hipervisor=$(cloud_init_del_hipervisor)
    [ -z "$hipervisor" ] || aviso "lo que manda el hipervisor a cloud-init (user-data, vendor-data) va por delante de /etc/cloud/cloud.cfg.d y trae $(paste -sd ';' - <<<"$hipervisor"): un reaprovisionamiento puede volver a poner la regla NOPASSWD, bloquear la contraseña o rehacer las claves SSH. Que lo quite el equipo del hipervisor, o desactiva cloud-init si no hace falta (docs/bastionado.md, capa 6)"
  fi
}

# La regla NOPASSWD que deja cloud-init (/etc/sudoers.d/90-cloud-init-users), fuera sin dejar a nadie sin sudo: solo si
# cada cuenta que nombra está en GRUPO_ADMIN (sudo con contraseña) y tiene contraseña; si no, se dice cómo y no se
# toca. Se quita al final del --aplicar (retira_nopasswd) y queda a prueba, como el SSH y el cortafuegos: se confirma
# con «sudo ... --confirmar» desde una sesión nueva, en la que sudo ya pide la contraseña (así se ve que funciona); si
# no se confirma, vuelve sola. En QUITADAS, los ficheros que se quitan (o se quitarían, sin --aplicar).
QUITADAS=()
nopasswd_que_se_quita() {
  local f u bien
  while read -r f; do
    [ -n "$f" ] || continue
    if ! solo_reglas_cloud_init "$f"; then
      aviso "$f es de cloud-init, pero tiene más que sus reglas NOPASSWD: no se toca (quítalas a mano y visudo -c)"
      continue
    fi
    bien=1
    for u in $(cuentas_nopasswd "$f"); do
      if ! miembros_admin | grep -x "$u" >/dev/null; then
        aviso "$u (de la regla NOPASSWD de $f) no está en $GRUPO_ADMIN: sin la regla se quedaría sin sudo (usermod -aG $GRUPO_ADMIN $u)"
        bien=0
      elif [ "$(estado_contrasena "$u")" != P ]; then
        aviso "$u (de la regla NOPASSWD de $f) no tiene contraseña: sin la regla no podría usar sudo. Pónsela con el SSH sin contraseñas («sshd -T | grep -E '^(passwordauthentication|kbdinteractiveauthentication) '»: las dos «no»): sudo passwd $u. Y vuelve a lanzar esto"
        bien=0
      fi
    done
    if [ "$bien" = 0 ]; then
      echo "   La regla NOPASSWD de cloud-init ($f) se queda hasta que esté lo de arriba"
      continue
    fi
    echo "   - $f (la regla NOPASSWD de cloud-init: sudo pedirá la contraseña; se quita al final, a prueba)"
    CAMBIADA[sudo]=1
    QUITADAS+=("$f")
  done < <(nopasswd_cloud_init)
}
retira_nopasswd() {
  local f
  for f in "${QUITADAS[@]}"; do
    guarda "$ORIGINAL" "$f" sudo
    guarda "$RUN" "$f" sudo
    rm -f "$f"
    if ! visudo -cq; then
      devuelve "$RUN" "$f"
      falla "visudo -c no acepta sudoers sin $f: se ha dejado como estaba"
    fi
    echo "   - $f (guardada en $RUN/ficheros$f)"
  done
  A_PRUEBA+=(sudo)
  programa_vuelta
}

parte_ssh() {
  hay sshd || { aviso "falta openssh-server"; return 0; }
  if ! comprueba_ssh || ! comprueba_principal; then
    [ "$FORZAR" = 1 ] || { aviso "el SSH no se cambia (arréglalo y vuelve a lanzarlo, o --forzar)"; return 0; }
  fi
  if systemctl is-enabled --quiet ssh.socket 2>/dev/null; then
    aviso "ssh.socket está activo: entonces sshd no lee ListenAddress ni Port (los pone el socket); el cortafuegos sigue limitando el SSH a la IP principal. Mejor: systemctl disable --now ssh.socket; systemctl enable --now ssh.service"
  fi
  instala_parte ssh
  [ "$MODO" = aplicar ] && [ -n "${CAMBIADA[ssh]:-}" ] || return 0
  if ! sshd -t 2>"$RUN/sshd-t.txt"; then
    devuelve "$RUN" /etc/ssh/sshd_config.d/01-bastionado.conf
    devuelve "$RUN" /etc/ssh/bastionado-aviso.txt
    devuelve "$RUN" /etc/systemd/system/ssh.service.d/bastionado.conf
    falla "sshd -t no acepta la configuración nueva (se ha dejado la de antes): $(cat "$RUN/sshd-t.txt")"
  fi
  A_PRUEBA+=(ssh)
  programa_vuelta
  recarga daemon-reload
  recarga reload ssh
}

parte_auditd() {
  instalado auditd || { aviso "falta auditd (parte paquetes)"; return 0; }
  instala_parte auditd
  [ "$MODO" = aplicar ] && [ -n "${CAMBIADA[auditd]:-}" ] || return 0
  augenrules --load >/dev/null 2>&1 || aviso "augenrules --load ha fallado: mira auditctl -l"
  recarga enable auditd
  # auditd.service no tiene «reload» (en Debian 12 ni en el 13): la configuración nueva (el envío al syslog) la lee
  # con la señal HUP; si no estaba en marcha, se arranca
  if con_systemd && systemctl is-active --quiet auditd; then
    systemctl kill --kill-whom=main --signal=HUP auditd || aviso "no se ha podido avisar a auditd (systemctl restart auditd)"
  else
    recarga start auditd
  fi
}

parte_recogida() {
  [ -n "$RECOGIDA_IP" ] || { echo "   (RECOGIDA_IP vacío: nadie recoge las copias)"; return 0; }
  hay rrsync || [ -x /usr/bin/rrsync ] || aviso "falta /usr/bin/rrsync (paquete rsync, con python3)"
  if ! getent passwd "$GRUPO_RECOGIDA" >/dev/null; then
    echo "   + cuenta $GRUPO_RECOGIDA (sin contraseña, solo lee $CARPETA_RECOGIDA por rrsync)"
    CAMBIADA[recogida]=1
    if [ "$MODO" = aplicar ]; then
      useradd --system --home-dir "/var/lib/$GRUPO_RECOGIDA" --create-home --shell /bin/sh --user-group "$GRUPO_RECOGIDA"
      passwd -l "$GRUPO_RECOGIDA" >/dev/null
      echo "cuenta $GRUPO_RECOGIDA" >> "$ORIGINAL/cuentas.txt"
    fi
  fi
  instala_parte recogida
  [ "$MODO" = aplicar ] || return 0
  # la clave la pone root y la cuenta no la puede cambiar
  chown root:root "/var/lib/$GRUPO_RECOGIDA" "/var/lib/$GRUPO_RECOGIDA/.ssh"
  chmod 755 "/var/lib/$GRUPO_RECOGIDA" "/var/lib/$GRUPO_RECOGIDA/.ssh"
  install -d -m 750 -o root -g "$GRUPO_RECOGIDA" "$CARPETA_RECOGIDA"
  recarga daemon-reload
  bash /usr/local/sbin/bastionado-deja-copias || aviso "no se han podido dejar las copias en $CARPETA_RECOGIDA"
}

RECREAR=0
parte_docker() {
  hay dockerd || { aviso "falta Docker"; return 0; }
  dockerd --validate --config-file="$GEN/etc/docker/daemon.json" >/dev/null 2>&1 ||
    falla "dockerd no acepta el daemon.json generado: $(dockerd --validate --config-file="$GEN/etc/docker/daemon.json" 2>&1)"
  instala_parte docker
  [ "$MODO" = aplicar ] && [ -n "${CAMBIADA[docker]:-}" ] || return 0
  echo "   Docker se reinicia y después los contenedores se vuelven a crear"
  recarga restart docker
  RECREAR=1
}

# Que docker compose acepte el compose.override.yaml generado con el compose.yaml y el .env de la instalación, ANTES de
# cambiar nada: si no, la parte docker reiniciaría Docker con el daemon.json nuevo y los contenedores volverían sin el
# override (sin topes, con la base como root), y no se vería en «docker compose ps». El Docker Compose de Debian (2.26),
# por ejemplo, no deja repetir nada en las listas que suma de los dos ficheros («security_opt array items must be
# unique»). Sin --aplicar, se avisa
comprueba_override() {
  [ -f "$INVENTARIO_DIR/compose.yaml" ] && [ -f "$INVENTARIO_DIR/.env" ] && hay docker || return 0
  local error
  if ! error=$(cd "$INVENTARIO_DIR" && docker compose -f compose.yaml -f "$GEN$INVENTARIO_DIR/compose.override.yaml" \
      config -q 2>&1); then
    error=$(grep -v 'variable is not set' <<<"$error" | tail -2 | tr '\n' ' ')
    [ "$MODO" = aplicar ] || { aviso "docker compose no aceptaría el compose.override.yaml nuevo: $error"; return 0; }
    falla "docker compose no acepta el compose.override.yaml nuevo (no se ha cambiado nada): $error"
  fi
}

parte_compose() {
  [ -f "$INVENTARIO_DIR/compose.yaml" ] && [ -f "$INVENTARIO_DIR/.env" ] ||
    { aviso "no están $INVENTARIO_DIR/compose.yaml y su .env: los contenedores, cuando estén"; return 0; }
  instala_parte compose
  [ "$MODO" = aplicar ] || return 0
  if ! (cd "$INVENTARIO_DIR" && docker compose config -q); then
    devuelve "$RUN" "$INVENTARIO_DIR/compose.override.yaml"
    falla "docker compose no acepta compose.override.yaml (se ha dejado el de antes)"
  fi
  [ -n "${CAMBIADA[compose]:-}" ] || [ "$RECREAR" = 1 ] || return 0
  (
    cd "$INVENTARIO_DIR"
    # si Docker se ha reiniciado, también los que ha parado el reinicio (los que no estaban en marcha antes, también)
    local cuales=(-q)
    [ "$RECREAR" = 0 ] || cuales=(-a -q)
    if [ -z "$(docker compose ps "${cuales[@]}")" ]; then
      echo "   (el inventario no está en marcha: lo nuevo vale al arrancarlo con actualizar.sh)"
      exit 0
    fi
    echo "   Los contenedores se paran y se crean otra vez (la web no responde un par de minutos)"
    docker compose down
    limpia_redes_viejas .
    docker compose up -d
    local estado
    for _ in $(seq 1 36); do
      estado=$(docker compose ps -q | xargs docker inspect -f '{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}')
      grep -qE ' (starting|created|restarting)|unhealthy' <<<"$estado" || break
      sleep 5
    done
    sed 's/^\//     /' <<<"$estado"
    ! grep -qE 'unhealthy|starting|exited|restarting' <<<"$estado" ||
      echo "   AVISO: algún contenedor no está bien: docker compose logs <nombre>"
  )
}

UNIDADES_CORTAFUEGOS="bastionado-cortafuegos.service bastionado-guarda-l2.service bastionado-alarma@.service"
# si la guarda de capa 2 está como dice el fichero: cargada si la define, sin cargar si no (GUARDA_L2="no")
l2_como_dice() {
  if grep -q '^table netdev bastionado_l2 {' "$1"; then nft list table netdev bastionado_l2 >/dev/null 2>&1; return; fi
  if nft list table netdev bastionado_l2 >/dev/null 2>&1; then return 1; fi
}
# Docker solo arranca con el cortafuegos cargado (falla cerrado): el drop-in, cuando ya hay un cortafuegos confirmado
pon_freno_docker() {
  local d=/etc/systemd/system/docker.service.d/bastionado.conf t
  t=$(plantilla docker-bastionado.conf)
  if [ -f "$d" ] && [ "$(cat "$d")" = "$t" ]; then return 0; fi
  echo "   + Docker solo arranca con el cortafuegos cargado ($d)"
  CAMBIADA[cortafuegos]=1
  [ "$MODO" = aplicar ] || [ "$MODO" = confirmar ] || return 0
  guarda "$ORIGINAL" "$d" cortafuegos
  mkdir -p "$(dirname "$d")"
  printf '%s\n' "$t" > "$d.bastionado"
  chmod 644 "$d.bastionado"
  mv "$d.bastionado" "$d"
  recarga daemon-reload
}

parte_cortafuegos() {
  hay nft || { aviso "falta nftables"; return 0; }
  local nuevo=$GEN/etc/bastionado/cortafuegos-a-prueba.nft l2=$GEN/etc/bastionado/guarda-l2-a-prueba.nft u
  nft -c -f "$nuevo" || falla "nft no acepta el cortafuegos generado"
  nft -c -f "$l2" ||
    falla "nft no acepta la guarda de capa 2 generada (necesita núcleo 5.16 y nftables 1.0.1 o más nuevos; sin ella: GUARDA_L2=\"no\")"
  if ! comprueba_origen; then
    [ "$FORZAR" = 1 ] || { aviso "el cortafuegos no se aplica (o --forzar si sabes lo que haces)"; return 0; }
  fi
  if systemctl is-enabled --quiet nftables.service 2>/dev/null && grep -q 'flush ruleset' /etc/nftables.conf 2>/dev/null; then
    aviso "nftables.service está activo y su /etc/nftables.conf hace «flush ruleset»: un «systemctl restart nftables» borra también las reglas de Docker y las del bastionado (bastionado-cortafuegos.service las pone al arrancar). Mejor: systemctl disable nftables"
  fi
  # lo confirmado es /etc/bastionado/cortafuegos.nft y guarda-l2.nft; si lo nuevo es igual y está cargado, no hay nada
  # que hacer
  if cmp -s "$nuevo" /etc/bastionado/cortafuegos.nft 2>/dev/null && nft list table inet bastionado >/dev/null 2>&1 &&
    cmp -s "$l2" /etc/bastionado/guarda-l2.nft 2>/dev/null && l2_como_dice "$l2"; then
    echo "   = el cortafuegos y la guarda de capa 2 (/etc/bastionado/cortafuegos.nft y guarda-l2.nft, cargados y confirmados)"
    for u in $UNIDADES_CORTAFUEGOS; do instala cortafuegos "/etc/systemd/system/$u" 644; done
    [ "$MODO" != aplicar ] || [ -z "${CAMBIADA[cortafuegos]:-}" ] || recarga daemon-reload
    for u in bastionado-cortafuegos.service bastionado-guarda-l2.service; do
      systemctl is-enabled --quiet "$u" 2>/dev/null && continue
      echo "   + que se cargue al arrancar ($u)"
      CAMBIADA[cortafuegos]=1
      [ "$MODO" != aplicar ] || { recarga daemon-reload; recarga enable "$u"; }
    done
    pon_freno_docker
    return 0
  fi
  if [ -f /etc/bastionado/cortafuegos.nft ]; then
    echo "   ~ /etc/bastionado/cortafuegos.nft y guarda-l2.nft (a prueba: cortafuegos-a-prueba.nft y guarda-l2-a-prueba.nft)"
    diff -u /etc/bastionado/cortafuegos.nft "$nuevo" | sed -n '3,60p' | sed 's/^/       /' || true
    diff -u /etc/bastionado/guarda-l2.nft "$l2" 2>/dev/null | sed -n '3,40p' | sed 's/^/       /' || true
  else
    echo "   + el cortafuegos (nuevo): entrada, salida y adelante con política drop. Lo que deja pasar:"
    grep -E '^\s+(ip |ct status|oif|iif|tcp|udp|icmp|meta)' "$nuevo" | grep accept | sed 's/^\s*/       /'
  fi
  if grep -q '^table netdev bastionado_l2 {' "$l2"; then
    echo "   La guarda de capa 2 (lo que sale por cada tarjeta, también lo hecho a mano con AF_PACKET):"
    grep -E '^\s+(# |type filter)' "$l2" | sed 's/^\s*/       /'
  fi
  CAMBIADA[cortafuegos]=1
  for u in $UNIDADES_CORTAFUEGOS; do instala cortafuegos "/etc/systemd/system/$u" 644; done
  [ "$MODO" = aplicar ] || return 0
  install -d -m 700 /etc/bastionado
  install -m 600 "$nuevo" /etc/bastionado/cortafuegos-a-prueba.nft
  install -m 600 "$l2" /etc/bastionado/guarda-l2-a-prueba.nft
  A_PRUEBA+=(cortafuegos)
  programa_vuelta
  nft -f /etc/bastionado/cortafuegos-a-prueba.nft
  nft -f /etc/bastionado/guarda-l2-a-prueba.nft || aviso "la guarda de capa 2 no se ha podido cargar (nft -f /etc/bastionado/guarda-l2-a-prueba.nft)"
  recarga daemon-reload
}

parte_aide() {
  instalado aide && [ -d /etc/aide/aide.conf.d ] || { aviso "falta AIDE (aide y aide-common)"; return 0; }
  instala_parte aide
  [ "$MODO" = aplicar ] || return 0
  # la base de AIDE se hace al final, con todo ya cambiado (tarda unos minutos: en segundo plano)
  if [ ${#CAMBIADA[@]} -gt 0 ] || [ ! -f /var/lib/aide/aide.db ]; then
    rehace_aide
  fi
}
rehace_aide() {
  hay aideinit || return 0
  if con_systemd && systemctl is-active --quiet bastionado-aide.service; then
    echo "   La base de AIDE ya se está haciendo (unos minutos): systemctl status bastionado-aide"
  elif con_systemd; then
    systemctl reset-failed bastionado-aide.service >/dev/null 2>&1 || true
    if systemd-run --quiet --unit=bastionado-aide --nice=10 /usr/sbin/aideinit -y -f >/dev/null 2>&1; then
      echo "   La base de AIDE se está haciendo (unos minutos): systemctl status bastionado-aide"
    else
      aviso "no se ha podido lanzar aideinit: lánzalo a mano (aideinit -y -f)"
    fi
  else
    echo "   (sin systemd: lanza «aideinit -y -f» a mano)"
  fi
}

# -------------------------------------------------------------------- a prueba: la vuelta atrás si no se confirma
A_PRUEBA=()
# la vuelta atrás de lo que está a prueba, y su temporizador (se rehace si después se pone a prueba otra cosa)
# shellcheck disable=SC2016  # lo de comillas simples va tal cual a vuelta.sh: su $1 es «arranque» desde
# bastionado-vuelta-arranque.service
programa_vuelta() {
  local vuelta=$RUN/vuelta.sh f t
  {
    echo '#!/bin/bash'
    echo "# Vuelta atrás del bastionado del $(date '+%d/%m/%Y %H:%M') (aplica_bastionado.sh): si no se confirma en"
    echo "# $MINUTOS_CONFIRMAR minutos, la lanza el temporizador bastionado-vuelta; si antes se reinicia el servidor,"
    echo "# bastionado-vuelta-arranque.service al arrancar. A mano: bash $vuelta"
    echo 'set -u'
    echo 'systemctl stop bastionado-vuelta.timer >/dev/null 2>&1'
    echo 'if [ "${1:-}" = arranque ]; then cuando="El servidor se ha reiniciado sin confirmar"'
    echo "else cuando='Sin confirmar en $MINUTOS_CONFIRMAR minutos'; fi"
    echo "logger -t bastionado \"\$cuando: vuelve lo de antes (${A_PRUEBA[*]})\""
    if [[ " ${A_PRUEBA[*]} " == *" cortafuegos "* ]]; then
      echo 'if [ -f /etc/bastionado/cortafuegos.nft ]; then nft -f /etc/bastionado/cortafuegos.nft'
      echo 'else nft delete table inet bastionado 2>/dev/null; fi'
      echo 'if [ -f /etc/bastionado/guarda-l2.nft ]; then nft -f /etc/bastionado/guarda-l2.nft'
      echo 'else nft delete table netdev bastionado_l2 2>/dev/null; fi'
      echo 'rm -f /etc/bastionado/cortafuegos-a-prueba.nft /etc/bastionado/guarda-l2-a-prueba.nft'
      # sus unidades, como estaban (aún no se han activado: eso, al confirmar). Así un --aplicar después las vuelve a
      # guardar en su carpeta, y deshace_bastionado.sh --carpeta de esa carpeta quita el cortafuegos entero
      ficheros_de_carpeta "$RUN" cortafuegos | while read -r t f; do
        if [ "$t" = "~" ]; then echo "cp -a '$RUN/ficheros$f' '$f'"; else echo "rm -f '$f'"; fi
      done
      echo '[ "${1:-}" = arranque ] || systemctl daemon-reload'
    fi
    if [[ " ${A_PRUEBA[*]} " == *" ssh "* ]]; then
      # los ficheros de la parte ssh que ha cambiado este --aplicar (01-bastionado.conf, el aviso, la inactividad)
      ficheros_de_carpeta "$RUN" ssh | while read -r t f; do
        if [ "$t" = "~" ]; then echo "cp -a '$RUN/ficheros$f' '$f'"; else echo "rm -f '$f'"; fi
      done
      # al arrancar (bastionado-vuelta-arranque.service), antes que el SSH: no hay nada que recargar. Si no, también
      # la unidad (ssh.service.d) y, si sshd se ha parado (no pudo escuchar en la IP principal), se arranca
      echo '[ "${1:-}" = arranque ] || systemctl daemon-reload'
      echo 'if ! sshd -t; then logger -p auth.crit -t bastionado "FALLO: sshd -t no acepta la configuración tras la vuelta atrás"'
      echo 'elif systemctl is-active --quiet ssh; then systemctl reload ssh'
      echo 'elif [ "${1:-}" != arranque ] && systemctl is-enabled --quiet ssh; then systemctl restart ssh; fi'
    fi
    if [[ " ${A_PRUEBA[*]} " == *" sudo "* ]]; then
      # la regla NOPASSWD de cloud-init, otra vez en su sitio
      for f in "${QUITADAS[@]}"; do echo "cp -a '$RUN/ficheros$f' '$f'"; done
      echo "visudo -cq || logger -p auth.crit -t bastionado 'FALLO: visudo -c no acepta sudoers tras la vuelta atrás'"
    fi
    echo "rm -f $PRUEBA"
  } > "$vuelta"
  chmod 700 "$vuelta"
  install -d -m 700 "$(dirname "$PRUEBA")"
  echo "$RUN $(date +%s)" > "$PRUEBA"
  if con_systemd && hay systemd-run; then
    instala_vuelta_arranque
    systemctl stop bastionado-vuelta.timer bastionado-vuelta.service >/dev/null 2>&1 || true
    systemctl reset-failed bastionado-vuelta.timer bastionado-vuelta.service >/dev/null 2>&1 || true
    systemd-run --quiet --unit=bastionado-vuelta --on-active="${MINUTOS_CONFIRMAR}m" \
      --timer-property=AccuracySec=1s /bin/bash "$vuelta"
  elif [ "$FORZAR" = 1 ]; then
    aviso "sin systemd no hay vuelta atrás automática: si algo falla, desde la consola: bash $vuelta"
  else
    bash "$vuelta"
    falla "sin systemd no hay vuelta atrás automática: no se deja nada a prueba (o --forzar)"
  fi
}
# La vuelta atrás al arrancar: el temporizador de systemd-run no sobrevive a un reinicio y la señal está en disco
# ($PRUEBA). Se queda instalada (sin la señal no hace nada); solo la quita deshace_bastionado.sh
instala_vuelta_arranque() {
  local u=/etc/systemd/system/bastionado-vuelta-arranque.service t
  t=$(plantilla bastionado-vuelta-arranque.service PRUEBA "$PRUEBA" COPIAS "$COPIAS")
  if [ ! -f "$u" ] || [ "$(cat "$u")" != "$t" ]; then
    guarda "$ORIGINAL" "$u" prueba
    printf '%s\n' "$t" > "$u.bastionado"
    chmod 644 "$u.bastionado"
    mv "$u.bastionado" "$u"
    systemctl daemon-reload
  fi
  systemctl is-enabled --quiet bastionado-vuelta-arranque.service 2>/dev/null ||
    systemctl enable --quiet bastionado-vuelta-arranque.service ||
    aviso "no se ha podido activar bastionado-vuelta-arranque.service: si se reinicia antes de confirmar, no vuelve solo (bash $RUN/vuelta.sh)"
}
instrucciones_prueba() {
  # con IP_PRINCIPAL, el SSH solo contesta en ella: un nombre que lleve a una secundaria no confirmaría nada
  local destino=este_servidor
  [ -z "$IP_PRINCIPAL" ] || destino=$IP_PRINCIPAL
  cat <<EOF

   *** A PRUEBA: ${A_PRUEBA[*]} ***
   Sin cerrar esta sesión, abre OTRA por SSH desde el puesto, sin reutilizar esta (con ControlMaster o ControlPersist
   en el ~/.ssh/config del puesto, un ssh normal va por la conexión que ya está abierta y no prueba nada):
       ssh -o ControlMaster=no -o ControlPath=none ${SUDO_USER:-tu_usuario}@$destino
EOF
  if [ -n "$IP_PRINCIPAL" ]; then
    echo "   (a la IP principal: el SSH solo contesta en ella; un nombre que lleve a una secundaria no entra)"
  fi
  cat <<EOF
   y, desde ella:
       sudo bash $AQUI/aplica_bastionado.sh --confirmar
EOF
  if [[ " ${A_PRUEBA[*]} " == *" sudo "* ]]; then
    echo "   sudo te pedirá tu contraseña: ya no está la regla NOPASSWD de cloud-init. Si no la acepta, no confirmes."
  fi
  cat <<EOF
   Si en $MINUTOS_CONFIRMAR minutos no se confirma (o se reinicia antes), vuelve solo a como estaba (${A_PRUEBA[*]}).
   Antes de confirmar, comprueba también la web: https://<servidor>/ desde un puesto de los usuarios.
EOF
  # lo avisado antes: desde la red de una secundaria, la vuelta no pasa por el router (docs/bastionado.md, paso 9)
  if [[ " ${A_PRUEBA[*]} " =~ \ (ssh|cortafuegos)\  ]] && [ -n "$(entran_desde_secundarias)" ]; then
    echo "   Y desde un puesto de la red de una IP secundaria (el AVISO de arriba): la web y el SSH a $IP_PRINCIPAL"
    echo "   (nc -zv -w 5 $IP_PRINCIPAL 443; el ping no vale). Si no conecta, no confirmes."
  fi
}

edad_sesion_ssh() {   # segundos desde que empezó la sesión SSH de este proceso (nada si no es una sesión SSH)
  local pid=$$ nombre
  while [ "${pid:-0}" -gt 1 ]; do
    nombre=$(ps -o comm= -p "$pid" 2>/dev/null || true)
    if [[ $nombre == sshd* ]]; then ps -o etimes= -p "$pid" | tr -d ' '; return 0; fi
    pid=$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')
  done
}

confirma() {
  [ -f "$PRUEBA" ] || { echo "No hay nada a prueba: nada que confirmar."; exit 0; }
  local run desde edad
  read -r run desde < "$PRUEBA"
  edad=$(edad_sesion_ssh)
  if [ -z "$edad" ]; then
    [ "$FORZAR" = 1 ] || falla "no estás en una sesión SSH: confirma desde una SSH nueva (en la consola, --forzar)"
  elif (($(date +%s) - edad <= desde)); then
    falla "esta sesión ya estaba abierta antes de aplicar: abre otra por SSH y confirma desde ella (así se ve que se puede entrar)"
  fi
  systemctl stop bastionado-vuelta.timer >/dev/null 2>&1 || true
  if [ -f /etc/bastionado/cortafuegos-a-prueba.nft ]; then
    guarda "$ORIGINAL" /etc/bastionado/cortafuegos.nft cortafuegos
    mv /etc/bastionado/cortafuegos-a-prueba.nft /etc/bastionado/cortafuegos.nft
    if [ -f /etc/bastionado/guarda-l2-a-prueba.nft ]; then
      guarda "$ORIGINAL" /etc/bastionado/guarda-l2.nft cortafuegos
      mv /etc/bastionado/guarda-l2-a-prueba.nft /etc/bastionado/guarda-l2.nft
    fi
    recarga daemon-reload
    recarga enable bastionado-cortafuegos.service
    [ ! -f /etc/bastionado/guarda-l2.nft ] || recarga enable bastionado-guarda-l2.service
    echo "   El cortafuegos y la guarda de capa 2 se quedan (y se cargan al arrancar: bastionado-cortafuegos.service y"
    echo "   bastionado-guarda-l2.service)."
    pon_freno_docker
  fi
  if [ -d "$run/ficheros/etc/sudoers.d" ]; then
    echo "   sudo pide la contraseña: la regla NOPASSWD de cloud-init se queda fuera (guardada en $run/ficheros/etc/sudoers.d)."
  fi
  rm -f "$PRUEBA"
  logger -t bastionado "Confirmado el bastionado de $run por ${SUDO_USER:-root} desde $(cliente_ssh)"
  echo "   Confirmado. Comprueba todo con: sudo bash $AQUI/comprueba_bastionado.sh"
  [ ! -f /var/lib/aide/aide.db ] || rehace_aide
}

# ------------------------------------------------------------------------------- ventana temporal de salida
ventana() {
  if ! [[ $MINUTOS_VENTANA =~ ^[0-9]+$ ]] || ((MINUTOS_VENTANA > 240)); then falla "--ventana: de 0 a 240 minutos"; fi
  nft list chain inet bastionado ventana >/dev/null 2>&1 || falla "el cortafuegos del bastionado no está cargado"
  # el temporizador que la cierra tiene nombre fijo: una ventana nueva o --ventana 0 quitan el de antes
  if con_systemd; then
    systemctl stop bastionado-ventana.timer >/dev/null 2>&1 || true
    systemctl reset-failed bastionado-ventana.timer bastionado-ventana.service >/dev/null 2>&1 || true
  fi
  if [ "$MINUTOS_VENTANA" = 0 ]; then
    nft flush chain inet bastionado ventana
    logger -t bastionado "Ventana de salida cerrada por ${SUDO_USER:-root}"
    echo "Ventana cerrada."
    return 0
  fi
  [ ${#SALIDAS_VENTANA[@]} -gt 0 ] || falla "--ventana MINUTOS tcp:RED:PUERTO... (qué salida se abre)"
  if ! con_systemd || ! hay systemd-run; then falla "sin systemd la ventana no se cerraría sola: no se abre"; fi
  local s p r q hasta
  # todas comprobadas antes de abrir ninguna: que no quede una abierta sin el temporizador que la cierra
  for s in "${SALIDAS_VENTANA[@]}"; do
    es_salida "$s" || falla "«$s» no es protocolo:red:puertos (tcp:192.0.2.90:443)"
  done
  hasta=$(date -d "+$MINUTOS_VENTANA min" '+%H:%M')
  systemd-run --quiet --unit=bastionado-ventana --on-active="${MINUTOS_VENTANA}m" --timer-property=AccuracySec=1s \
    /usr/sbin/nft flush chain inet bastionado ventana
  for s in "${SALIDAS_VENTANA[@]}"; do
    IFS=: read -r p r q <<<"$s"
    nft add rule inet bastionado ventana ip daddr "$r" "$p" dport "$q" accept comment "\"ventana hasta $hasta\""
  done
  logger -t bastionado "Ventana de salida hasta las $hasta por ${SUDO_USER:-root}: ${SALIDAS_VENTANA[*]}"
  echo "Abierta hasta las $hasta: ${SALIDAS_VENTANA[*]} (se cierra sola; antes: --ventana 0)."
}

# ---------------------------------------------------------------------------------------------------- principal
if [ "$MODO" = genera ]; then
  carga_conf
  mkdir -p "$GEN"
  GEN=$(cd "$GEN" && pwd)
  genera
  echo "Generados en $GEN:"
  printf '%s\n' "${LISTA[@]}" | awk -F'|' '{printf "   %-12s %s (%s)\n", $1, $2, $3}'
  exit 0
fi
[ "$(id -u)" = 0 ] || falla "lánzalo como root (sudo bash $0)"
carga_conf
case "$MODO" in
  confirmar) mkdir -p "$ORIGINAL"; confirma; exit 0 ;;
  ventana) ventana; exit 0 ;;
esac
if [ -f "$PRUEBA" ] && [ "$MODO" = aplicar ]; then
  falla "hay un bastionado a prueba sin confirmar: confírmalo (--confirmar, desde una SSH nueva) o espera a que vuelva"
fi

GEN=$(mktemp -d /tmp/bastionado.XXXXXX)
trap 'rm -rf "$GEN"' EXIT
genera
if [ -z "$SOLO" ] || [[ ",$SOLO," == *",compose,"* ]]; then comprueba_override; fi
RUN=$COPIAS/$(date +%Y%m%d-%H%M%S)
if [ "$MODO" = aplicar ]; then
  mkdir -p "$ORIGINAL" "$RUN"
  chmod 700 "$COPIAS"
fi

. /etc/os-release 2>/dev/null || true
echo "Bastionado del servidor del inventario: ${PRETTY_NAME:-?}, Docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?')"
if [ "$MODO" = aplicar ]; then
  echo "Se APLICA. Lo que había se guarda en $ORIGINAL (la primera vez) y en $RUN."
else
  echo "Solo se enseña lo que cambiaría (= igual, ~ cambia, + nuevo, - se quita). Para hacerlo: --aplicar"
fi
[ "${ID:-}" = debian ] || aviso "no es Debian: está pensado para Debian 12 o 13"

# la red del servidor frente a bastionado.conf, antes de cambiar nada, si va el SSH o el cortafuegos (también con
# --solo ssh): con IP_PRINCIPAL, el SSH (ListenAddress) y el cortafuegos solo dejan entrar por ella, y si no está en la
# configuración de la red, al reiniciar no vuelve y habría que ir a la consola
if [ -z "$SOLO" ] || [[ ",$SOLO," == *",ssh,"* ]] || [[ ",$SOLO," == *",cortafuegos,"* ]]; then
  titulo "la red del servidor"
  avisos_antes=$AVISOS
  avisos_red
  [ "$AVISOS" != "$avisos_antes" ] || echo "   Sin avisos."
fi

for parte in $PARTES; do
  if [ -n "$SOLO" ] && [[ ",$SOLO," != *",$parte,"* ]]; then continue; fi
  titulo "$parte"
  "parte_$parte"
  # con los paquetes nuevos (auditd, chrony...), lo que se genera a partir de sus ficheros puede cambiar
  if [ "$parte" = paquetes ] && [ "$MODO" = aplicar ] && [ -n "${CAMBIADA[paquetes]:-}" ]; then
    LISTA=()
    genera
  fi
done

# la regla NOPASSWD de cloud-init, lo último: desde aquí corren los minutos para confirmarla (con el SSH y el
# cortafuegos, si están a prueba)
if [ "$MODO" = aplicar ] && [ ${#QUITADAS[@]} -gt 0 ]; then
  titulo "sudo: fuera la regla NOPASSWD de cloud-init (a prueba)"
  retira_nopasswd
fi
if [ "$MODO" = aplicar ] && [ ${#A_PRUEBA[@]} -gt 0 ]; then
  instrucciones_prueba
fi
echo
if [ ${#CAMBIADA[@]} = 0 ]; then
  echo "Nada que cambiar.${AVISOS:+ Avisos: $AVISOS.}"
elif [ "$MODO" = aplicar ]; then
  echo "Hecho (avisos: $AVISOS). Lo que había antes: $ORIGINAL. Comprobar: bash $AQUI/comprueba_bastionado.sh"
  echo "Para deshacer solo este --aplicar (o una parte, con --solo): bash $AQUI/deshace_bastionado.sh --carpeta $RUN"
else
  echo "Cambiaría: ${!CAMBIADA[*]} (avisos: $AVISOS). Para hacerlo: bash $0 --aplicar"
fi
