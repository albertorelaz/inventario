# Lo común de aplica_bastionado.sh, comprueba_bastionado.sh y deshace_bastionado.sh (se carga con «.», no se lanza):
# leer y comprobar /etc/bastionado/bastionado.conf y unas cuantas ayudas. Usa CONF y MODO del script que lo carga.
# shellcheck shell=bash disable=SC2034  # las variables del .conf las usan los scripts que cargan este
falla() { echo "ERROR: $*" >&2; exit 1; }
AVISOS=0
aviso() { echo "   AVISO: $*"; AVISOS=$((AVISOS + 1)); }
titulo() { echo; echo "== $*"; }
hay() { command -v "$1" >/dev/null 2>&1; }
# La señal de que hay algo a prueba sin confirmar («CARPETA_DEL_APLICAR SEGUNDOS»), en disco: si el servidor se reinicia
# antes de confirmar, bastionado-vuelta-arranque.service la ve y lanza la vuelta atrás (el temporizador no sobrevive)
PRUEBA=/var/lib/bastionado/a-prueba
con_systemd() { [ -d /run/systemd/system ]; }
instalado() { [ "$(dpkg-query -W -f='${Status}' "$1" 2>/dev/null)" = "install ok installed" ]; }
# La IP desde la que se ha entrado por SSH. sudo no pasa SSH_CONNECTION (env_reset): se busca en el entorno con el que
# arrancaron los procesos de los que viene este (el propio sudo, la shell de la sesión), que root puede leer.
cliente_ssh() {
  local c=${SSH_CONNECTION:-} pid=$$
  while [ -z "$c" ] && [ "${pid:-0}" -gt 1 ]; do
    c=$(tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | sed -n 's/^SSH_CONNECTION=//p' | head -1)
    pid=$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')
  done
  echo "${c%% *}"
}
# La IP del servidor por la que ha entrado esa sesión SSH (el tercer campo de SSH_CONNECTION), buscada igual
servidor_ssh() {
  local c=${SSH_CONNECTION:-} pid=$$ a b
  while [ -z "$c" ] && [ "${pid:-0}" -gt 1 ]; do
    c=$(tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | sed -n 's/^SSH_CONNECTION=//p' | head -1)
    pid=$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')
  done
  read -r _ _ a b <<<"$c"
  [ -z "$b" ] || echo "$a"
}

# ------------------------------------------------------------------------------------------- comprobar los datos
es_ip() {
  local IFS=. o
  [[ $1 =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || return 1
  for o in $1; do ((10#$o <= 255)) || return 1; done
}
es_red() {
  es_ip "${1%/*}" || return 1
  [[ $1 != */* ]] || { [[ ${1#*/} =~ ^[0-9]{1,2}$ ]] && ((10#${1#*/} <= 32)); }
}
es_puerto() { [[ $1 =~ ^[0-9]{1,5}$ ]] && ((10#$1 >= 1 && 10#$1 <= 65535)); }
es_puertos() {
  if [[ $1 == *-* ]]; then
    es_puerto "${1%-*}" && es_puerto "${1#*-}" && ((10#${1%-*} <= 10#${1#*-}))
  else es_puerto "$1"; fi
}
es_tarjeta() { [[ $1 =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}$ ]]; }                     # nombre de una tarjeta de red
es_destino() { es_ip "${1%:*}" && es_puerto "${1##*:}" && [[ $1 == *:* ]]; }       # IP:puerto
es_ruta() { [[ $1 == *:* && ${1#*:} != *:* ]] && es_red "${1%:*}" && es_ip "${1#*:}"; }   # RED:PUERTA
es_salida() {                                                                       # proto:red:puertos
  local proto red puertos
  IFS=: read -r proto red puertos <<<"$1"
  [[ $proto =~ ^(tcp|udp)$ ]] && es_red "$red" && es_puertos "$puertos" && [ "$1" = "$proto:$red:$puertos" ]
}
comprueba_lista() {   # comprueba_lista VARIABLE función
  local v
  for v in ${!1}; do "$2" "$v" || falla "$1 en $CONF: «$v» no vale"; done
}
ip_num() {
  local IFS=. a b c d
  read -r a b c d <<<"$1"
  echo $(((10#$a << 24) + (10#$b << 16) + (10#$c << 8) + 10#$d))
}
en_red() {   # en_red IP RED
  local m=32 mascara
  [[ $2 != */* ]] || m=${2#*/}
  mascara=$(((0xFFFFFFFF << (32 - m)) & 0xFFFFFFFF))
  (( ($(ip_num "$1") & mascara) == ($(ip_num "${2%/*}") & mascara) ))
}
en_alguna() {   # en_alguna IP "RED RED..."
  local r
  for r in $2; do en_red "$1" "$r" && return 0; done
  return 1
}

carga_conf() {
  [ -f "$CONF" ] || falla "falta $CONF: cópialo de $AQUI/bastionado.conf.ejemplo y rellénalo (docs/bastionado.md)"
  if [ "$MODO" != genera ]; then
    # lo lee root como código: solo puede escribirlo root
    [ "$(stat -c %u "$CONF")" = 0 ] || falla "$CONF tiene que ser de root (chown root:root)"
    (((8#$(stat -c %a "$CONF") & 8#022) == 0)) || falla "$CONF lo pueden escribir otros: chmod 600 $CONF"
  fi
  RED_ADMIN="" REDES_USUARIOS="" PUERTOS_REDIRECCION=no PUERTOS_WEB_EXTRA="" RED_MONITORIZACION="" PUERTO_SSH=22
  ENTRADA_EXTRA="" RANGOS_ESCANEO="" PUERTOS_ESCANEO="" RANGOS_SNMP="" PUERTOS_SNMP=161
  RANGOS_API="" PUERTOS_API=443  # gitleaks:allow (son nombres de variables, no una clave)
  SERVIDORES_DNS="" SERVIDORES_NTP="" SERVIDOR_SYSLOG="" SYSLOG_PROTOCOLO=tcp SYSLOG_PUERTO=514
  SERVIDORES_LDAP="" PUERTOS_LDAP=636 SERVIDORES_CORREO="" PUERTOS_CORREO=25
  APT_MODO=replica APT_REPLICA_URL="" APT_REPLICA_SEGURIDAD_URL="" APT_PROXY_URL="" APT_DESTINOS=""
  REINICIO_AUTOMATICO=no HORA_REINICIO=03:30 IMAGENES=carga REGISTRO_DESTINOS=""
  RECOGIDA_IP="" RECOGIDA_CLAVE="" RECOGIDA_DIAS=7
  GRUPO_ADMIN=sudo MINUTOS_CONFIRMAR=5 INVENTARIO_DIR=/srv/inventario USA_DHCP=no GUARDA_L2=si TARJETAS=""
  IP_PRINCIPAL="" IPS_SECUNDARIAS="" RUTAS=""
  DOCKER_BIP=10.254.255.1/24 DOCKER_REDES=10.254.0.0/16 RED_CONTENEDORES=10.254.250.0/24
  MEMORIA_DB=2g MEMORIA_WEB=2g MEMORIA_DESCUBRIMIENTO=1g MEMORIA_PROXY=256m MEMORIA_TAREAS=2g MEMORIA_LECTURAS=512m
  SALIDA_EXTRA_SERVIDOR="" SALIDA_EXTRA_WEB="" PRUEBAS_INTERNET="1.1.1.1 8.8.8.8 9.9.9.9"
  # shellcheck source-path=SCRIPTDIR source=bastionado.conf.ejemplo
  . "$CONF"

  [ -n "$RED_ADMIN" ] || falla "RED_ADMIN está vacío en $CONF: sin él nadie podría entrar por SSH"
  local v
  for v in RED_ADMIN REDES_USUARIOS RED_MONITORIZACION RANGOS_ESCANEO RANGOS_SNMP RANGOS_API SERVIDORES_DNS \
           SERVIDORES_NTP SERVIDORES_LDAP SERVIDORES_CORREO DOCKER_REDES; do
    comprueba_lista "$v" es_red
  done
  for v in SERVIDOR_SYSLOG RECOGIDA_IP; do comprueba_lista "$v" es_ip; done
  for v in PUERTOS_ESCANEO PUERTOS_LDAP PUERTOS_CORREO PUERTOS_WEB_EXTRA PUERTOS_SNMP PUERTOS_API; do
    comprueba_lista "$v" es_puertos
  done
  [ -n "$PUERTOS_SNMP" ] || falla "PUERTOS_SNMP vacío: el de serie es 161"
  [ -n "$PUERTOS_API" ] || falla "PUERTOS_API vacío: el de serie es 443"
  for v in APT_DESTINOS REGISTRO_DESTINOS; do comprueba_lista "$v" es_destino; done
  for v in SALIDA_EXTRA_SERVIDOR SALIDA_EXTRA_WEB ENTRADA_EXTRA; do comprueba_lista "$v" es_salida; done
  comprueba_lista TARJETAS es_tarjeta
  comprueba_lista IPS_SECUNDARIAS es_red
  comprueba_lista RUTAS es_ruta
  if [ -n "$IP_PRINCIPAL" ]; then
    es_ip "$IP_PRINCIPAL" || falla "IP_PRINCIPAL en $CONF: «$IP_PRINCIPAL» no es una IP (una sola y sin máscara: 192.0.2.10)"
    # con DHCP la IP puede cambiar, y el SSH (que solo contesta en IP_PRINCIPAL) se quedaría cerrado para todos
    [ "$USA_DHCP" = no ] || falla "IP_PRINCIPAL es de un servidor con las IPs fijas (USA_DHCP=\"no\"): con DHCP puede cambiar y nadie podría entrar por SSH"
    for v in $IPS_SECUNDARIAS; do
      [ "${v%/*}" != "$IP_PRINCIPAL" ] || falla "IPS_SECUNDARIAS: $v es IP_PRINCIPAL (ahí solo van las demás)"
    done
  elif [ -n "$IPS_SECUNDARIAS" ]; then
    falla "IPS_SECUNDARIAS sin IP_PRINCIPAL: con varias IPs, IP_PRINCIPAL dice en cuál contestan el SSH y la web"
  fi
  es_puerto "$PUERTO_SSH" || falla "PUERTO_SSH no vale"
  es_puerto "$SYSLOG_PUERTO" || falla "SYSLOG_PUERTO no vale"
  [[ $SYSLOG_PROTOCOLO =~ ^(tcp|udp)$ ]] || falla "SYSLOG_PROTOCOLO: tcp o udp"
  [[ $APT_MODO =~ ^(replica|proxy)$ ]] || falla "APT_MODO: replica o proxy"
  [[ $IMAGENES =~ ^(carga|registro)$ ]] || falla "IMAGENES: carga o registro"
  for v in PUERTOS_REDIRECCION REINICIO_AUTOMATICO USA_DHCP GUARDA_L2; do
    [[ ${!v} =~ ^(si|no)$ ]] || falla "$v: si o no"
  done
  [[ $HORA_REINICIO =~ ^[0-2][0-9]:[0-5][0-9]$ ]] || falla "HORA_REINICIO: HH:MM"
  if ! [[ $MINUTOS_CONFIRMAR =~ ^[0-9]+$ ]] || ((MINUTOS_CONFIRMAR < 2 || MINUTOS_CONFIRMAR > 60)); then
    falla "MINUTOS_CONFIRMAR: de 2 a 60"
  fi
  if ! [[ $RECOGIDA_DIAS =~ ^[0-9]+$ ]] || ((RECOGIDA_DIAS < 1)); then falla "RECOGIDA_DIAS: un número de días"; fi
  [[ $GRUPO_ADMIN =~ ^[a-z_][a-z0-9_-]*$ ]] || falla "GRUPO_ADMIN no es un nombre de grupo"
  [[ $INVENTARIO_DIR == /* ]] || falla "INVENTARIO_DIR tiene que ser una ruta completa"
  es_red "$DOCKER_BIP" && [[ $DOCKER_BIP == */* ]] || falla "DOCKER_BIP: IP/máscara (10.254.255.1/24)"
  es_red "$RED_CONTENEDORES" && [[ $RED_CONTENEDORES =~ ^([0-9]+\.[0-9]+\.[0-9]+)\.0/24$ ]] ||
    falla "RED_CONTENEDORES: una red /24 (10.254.250.0/24)"
  BASE_CONTENEDORES=${BASH_REMATCH[1]}
  # dentro de una de DOCKER_REDES, como dice el ejemplo: la base (en esa red) es de Docker para todo el bastionado
  local dentro=no
  for v in $DOCKER_REDES; do
    if en_red "$BASE_CONTENEDORES.0" "$v" && en_red "$BASE_CONTENEDORES.255" "$v"; then dentro=si; fi
  done
  [ "$dentro" = si ] || falla "RED_CONTENEDORES ($RED_CONTENEDORES) tiene que estar dentro de DOCKER_REDES ($DOCKER_REDES): si se cambia una, la otra también"
  for v in MEMORIA_DB MEMORIA_WEB MEMORIA_DESCUBRIMIENTO MEMORIA_PROXY MEMORIA_TAREAS MEMORIA_LECTURAS; do
    [[ ${!v} =~ ^[0-9]+[mg]$ ]] || falla "$v: un número con m o g (512m, 2g)"
  done
  if [ -n "$RECOGIDA_IP" ]; then
    [[ $RECOGIDA_CLAVE =~ ^(ssh-ed25519|ecdsa-sha2-nistp(256|384|521)|ssh-rsa)\ [A-Za-z0-9+/=]+(\ [^\"]*)?$ ]] ||
      falla "RECOGIDA_CLAVE: la clave pública del servidor de copias (ssh-ed25519 AAAA...), en una línea"
  fi
  [ -n "$RANGOS_SNMP" ] || RANGOS_SNMP=$RANGOS_ESCANEO
  if [ "$APT_MODO" = replica ]; then
    [[ $APT_REPLICA_URL =~ ^https?://[^[:space:]\"]+$ && $APT_REPLICA_SEGURIDAD_URL =~ ^https?://[^[:space:]\"]+$ ]] ||
      falla "APT_REPLICA_URL y APT_REPLICA_SEGURIDAD_URL: las URLs de la réplica"
  else
    [[ $APT_PROXY_URL =~ ^https?://[^[:space:]\"]+$ ]] || falla "APT_PROXY_URL: la URL del proxy de paquetes"
  fi
}

# ------------------------------------------------------------------------ la red del servidor: varias IPs y rutas
# Las IPv4 del servidor, «tarjeta IP/máscara fija|dinamica», una por línea: todas las de cada tarjeta (también las
# secundarias), sin las de Docker ni la de bucle local. Dinámica: la ha dado un DHCP (caduca y hay que renovarla)
ips_servidor() {
  ip -o -4 addr show scope global 2>/dev/null |
    awk '$2 !~ /^(lo|docker[0-9]*|br-.*|veth.*)$/ {print $2, $4, (/ dynamic / ? "dinamica" : "fija")}' || true
}
ruta_esta() {   # ruta_esta RED:PUERTA: si la ruta está puesta ahora (en la tabla principal)
  local puerta=${1#*:} r
  r=$(ip -4 route show exact "${1%:*}" 2>/dev/null) || return 1
  grep -qE "(^| )via ${puerta//./\\.}( |$)" <<<"$r"
}
# Lo que se busca de una ruta en la configuración de la red: «RED PUERTA», la red sin su máscara. Una ruta a un solo
# equipo puede ir sin máscara (203.0.113.5:192.0.2.254)
partes_ruta() {   # partes_ruta RED:PUERTA
  local red=${1%:*}
  echo "${red%/*} ${1#*:}"
}
se_solapan() {   # se_solapan RED RED: si tienen alguna dirección en común (una IP sin máscara es solo ella)
  en_red "${1%/*}" "$2" || en_red "${2%/*}" "$1"
}
# Las redes de las IPs del servidor que no son la principal, «IP/máscara», una por línea: las que tiene puestas y las de
# IPS_SECUNDARIAS con máscara, sin las /32 (no tienen red en el cable). Sin IP_PRINCIPAL, ninguna: el SSH y la web
# contestan en todas sus IPs
redes_secundarias() {
  [ -n "$IP_PRINCIPAL" ] || return 0
  local x
  { ips_servidor | awk '{print $2}'; for x in $IPS_SECUNDARIAS; do echo "$x"; done; } | sort -u | while read -r x; do
    if [[ $x == */* && ${x#*/} != 32 ]] && ! en_red "$IP_PRINCIPAL" "$x"; then echo "$x"; fi
  done
}
# Los que entran a la IP principal (RED_ADMIN, REDES_USUARIOS, RED_MONITORIZACION, RECOGIDA_IP y los orígenes de
# ENTRADA_EXTRA) que tienen equipos en la red de una IP secundaria: «VARIABLE RED_SECUNDARIA...», una por línea. Esos
# equipos llegan a la principal por un router y el servidor les contesta directamente por el cable (tiene una IP en su
# red): un cortafuegos con estado en ese router solo ve la ida y corta la conexión. REDES_USUARIOS vacío: cualquiera
entran_desde_secundarias() {
  local secundarias v lista r s cuales
  secundarias=$(redes_secundarias)
  [ -n "$secundarias" ] || return 0
  for v in RED_ADMIN REDES_USUARIOS RED_MONITORIZACION RECOGIDA_IP ENTRADA_EXTRA; do
    lista=${!v}
    [ "$v" != REDES_USUARIOS ] || lista=${REDES_USUARIOS:-0.0.0.0/0}
    cuales=""
    for r in $lista; do
      [ "$v" != ENTRADA_EXTRA ] || IFS=: read -r _ r _ <<<"$r"
      for s in $secundarias; do
        if se_solapan "$r" "$s" && [[ " $cuales " != *" $s "* ]]; then cuales+=" $s"; fi
      done
    done
    if [ -n "$cuales" ]; then echo "$v$cuales"; fi
  done
}
# Los ficheros de la red que se leen al arrancar (ifupdown, systemd-networkd, netplan, NetworkManager), uno por línea
ficheros_red() {   # ficheros_red [RAIZ]
  local f
  for f in "${1:-}"/etc/network/interfaces "${1:-}"/etc/network/interfaces.d/* "${1:-}"/etc/systemd/network/*.network \
           "${1:-}"/etc/systemd/network/*.network.d/*.conf "${1:-}"/etc/netplan/*.yaml \
           "${1:-}"/etc/NetworkManager/system-connections/*; do
    if [ -f "$f" ]; then echo "$f"; fi
  done
}
# Los ficheros de la red que tienen todas esas direcciones (una IP, o la red y la puerta de una ruta), como palabra
# entera (192.0.2.1 no vale por 192.0.2.10): así vuelven al arrancar. Uno por línea
donde_red() {   # donde_red RAIZ DIRECCION...
  local raiz=$1 f v
  shift
  ficheros_red "$raiz" | while read -r f; do
    for v in "$@"; do
      grep -qE "(^|[^0-9.])${v//./\\.}([^0-9.]|\$)" "$f" 2>/dev/null || continue 2
    done
    echo "$f"
  done
}
# Si cloud-init puede volver a escribir la configuración de la red (la suya, 50-cloud-init...): está activo y no tiene
# «network: {config: disabled}»
cloud_init_hace_la_red() {
  cloud_init_activo &&
    ! grep -rqsE '^[[:space:]]*(network:[[:space:]]*\{[[:space:]]*)?config:[[:space:]]*disabled' /etc/cloud/cloud.cfg /etc/cloud/cloud.cfg.d
}
# Un valor del .env del inventario (IP_SERVICIO...), sin cargarlo: el último, sin comillas; vacío si no está
valor_env() {   # valor_env VARIABLE
  sed -nE "s/^[[:space:]]*(export[[:space:]]+)?$1[[:space:]]*=[[:space:]]*[\"']?([^\"'[:space:]]*)[\"']?[[:space:]]*$/\2/p" \
    "$INVENTARIO_DIR/.env" 2>/dev/null | tail -1 || true
}

# Un puerto del .env del inventario (PUERTO_HTTP...), sin cargarlo (no se ejecuta nada de él): el número, o el de serie
# si no está, está vacío o no se puede leer (en --genera, sin ser root; o sin .env). «IP:puerto» también vale (compose
# lo admite). Si sed no puede leerlo, el de serie: con pipefail y errexit, el fallo de sed acabaría con quien lo llama
# (puertos_web) sin dar ninguno, y el cortafuegos saldría sin los puertos de la web
puerto_env() {   # puerto_env VARIABLE DE_SERIE
  local v
  v=$(sed -nE "s/^[[:space:]]*(export[[:space:]]+)?$1[[:space:]]*=[[:space:]]*[\"']?([0-9.]+:)?([0-9]+)[\"']?[[:space:]]*$/\3/p" \
    "$INVENTARIO_DIR/.env" 2>/dev/null | tail -1) || v=""
  if es_puerto "$v"; then echo "$v"; else echo "$2"; fi
}
# Los puertos de la web a los que llegan los usuarios, uno por línea: los que publica el inventario (los del .env, o
# 80 y 443; con PUERTOS_REDIRECCION, los de la redirección, 8443 y 8444 si no dice otros) y los de PUERTOS_WEB_EXTRA
# (una segunda instalación)
puertos_web() {
  local p
  {
    puerto_env PUERTO_HTTP 80
    puerto_env PUERTO_HTTPS 443
    if [ "$PUERTOS_REDIRECCION" != no ]; then
      puerto_env PUERTO_REDIRECCION_1 8443
      puerto_env PUERTO_REDIRECCION_2 8444
    fi
    for p in $PUERTOS_WEB_EXTRA; do echo "$p"; done
  } | sort -u | sort -n     # sin repetir y por número (80 antes que 443); sort -un juntaría 9000 y 9000-9010
}
en_puertos() {   # en_puertos PUERTO "22 80 1000-2000": si está en la lista
  local p
  for p in $2; do
    if [[ $p == *-* ]]; then ((10#$1 >= 10#${p%-*} && 10#$1 <= 10#${p#*-})) && return 0
    elif ((10#$1 == 10#$p)); then return 0; fi
  done
  return 1
}
# Un puerto que publica Docker, o un rango: «docker ps» junta los seguidos de un mismo contenedor (8443-8444)
todos_en_puertos() {   # todos_en_puertos "8443-8444" "80 443 8443 8444": si están todos en la lista
  local desde=${1%-*} hasta=${1#*-} p
  es_puerto "$desde" && es_puerto "$hasta" && ((10#$desde <= 10#$hasta)) || return 1
  for ((p = 10#$desde; p <= 10#$hasta; p++)); do en_puertos "$p" "$2" || return 1; done
}

# La regla de sudo sin contraseña que deja cloud-init (/etc/sudoers.d/90-cloud-init-users: «cuenta ALL=(ALL)
# NOPASSWD:ALL», una por cuenta). Solo los ficheros de cloud-init que no tienen nada más que eso: otro NOPASSWD lo ha
# puesto alguien a propósito y no se toca (se avisa)
REGLA_CLOUD_INIT='^[a-z_][a-z0-9_.-]*[[:space:]]+ALL=\(ALL(:ALL)?\)[[:space:]]+NOPASSWD:[[:space:]]*ALL[[:space:]]*$'
nopasswd_cloud_init() {   # nopasswd_cloud_init [CARPETA]: los ficheros, uno por línea
  local f
  for f in "${1:-/etc/sudoers.d}"/*; do
    if [ ! -f "$f" ] || ! grep -qE '^[^#]*NOPASSWD' "$f"; then continue; fi
    [[ ${f##*/} == *cloud-init* ]] || grep -q '^# Created by cloud-init' "$f" || continue
    echo "$f"
  done
}
solo_reglas_cloud_init() {   # solo_reglas_cloud_init FICHERO: si no tiene más que reglas como las de cloud-init
  local linea
  while IFS= read -r linea || [ -n "$linea" ]; do
    [[ $linea =~ ^[[:space:]]*$ ]] && continue
    # «#include» y «#includedir» no son comentarios, y «#1000» es una cuenta por su uid
    [[ $linea =~ ^[[:space:]]*#(include|[0-9]) ]] && return 1
    [[ $linea =~ ^[[:space:]]*# ]] && continue
    [[ $linea =~ $REGLA_CLOUD_INIT ]] || return 1
  done < "$1"
}
cuentas_nopasswd() {   # cuentas_nopasswd FICHERO: las cuentas de sus reglas, una por línea
  grep -E "$REGLA_CLOUD_INIT" "$1" | awk '{print $1}' | sort -u
}
# La contraseña de una cuenta según passwd -S: P (tiene), L (bloqueada), NP (sin contraseña)
estado_contrasena() { passwd -S "$1" 2>/dev/null | awk '{print $2}'; }
# Las cuentas del grupo de administración (también las que lo tienen como grupo principal), sin root
miembros_admin() {
  local g gid
  g=$(getent group "$GRUPO_ADMIN") || return 0
  gid=$(cut -d: -f3 <<<"$g")
  { tr ',' '\n' <<<"$(cut -d: -f4 <<<"$g")"; getent passwd | awk -F: -v g="$gid" '$4 == g {print $1}'; } |
    grep -v '^$' | grep -vx root | sort -u
}

# cloud-init: si está y no se ha desactivado (/etc/cloud/cloud-init.disabled o cloud-init=disabled al arrancar)
cloud_init_activo() {
  [ -f /etc/cloud/cloud.cfg ] && [ ! -e /etc/cloud/cloud-init.disabled ] &&
    ! grep -qw 'cloud-init=disabled' /proc/cmdline 2>/dev/null
}
# Lo que manda el hipervisor a cloud-init (user-data y vendor-data) va por delante de /etc/cloud/cloud.cfg.d: si trae
# cuentas, contraseñas o ssh_deletekeys, el 99-bastionado.cfg no basta. Solo los nombres de las claves, sin sus valores:
# «fichero: clave clave», uno por línea
cloud_init_del_hipervisor() {   # cloud_init_del_hipervisor [CARPETA de la instancia]
  local f claves
  for f in "${1:-/var/lib/cloud/instance}"/{cloud-config,vendor-cloud-config,vendor2-cloud-config}.txt; do
    [ -f "$f" ] || continue
    claves=$(grep -oE '^(user|users|password|chpasswd|ssh_deletekeys):' "$f" | tr -d : | sort -u | paste -sd ' ' -) ||
      true
    [ -z "$claves" ] || echo "${f##*/}: $claves"
  done
}

# Las cuentas a las que sudo no les pide la contraseña, según el propio sudo («sudo -l -U»), no según los ficheros: así
# también «Defaults !authenticate», «Defaults:cuenta !authenticate» y lo que viene de un @include de fuera de
# /etc/sudoers.d. Las de GRUPO_ADMIN y las que tienen shell de entrada, sin root: «cuenta: NOPASSWD !authenticate» (lo
# que sale), una por línea. Como root
sudo_sin_contrasena() {
  local u l
  { miembros_admin; getent passwd | awk -F: '$1 != "root" && $7 !~ /(nologin|false|sync|shutdown|halt)$/ {print $1}'; } |
    sort -u | while read -r u; do
      [ -n "$u" ] || continue
      l=$(sudo -n -l -U "$u" 2>/dev/null | grep -oE 'NOPASSWD|!authenticate' | sort -u | paste -sd ' ' -) || l=""
      [ -z "$l" ] || echo "$u: $l"
    done
}

# ------------------------------------------------------------------- lo que guarda cada --aplicar y su vuelta atrás
# Cada --aplicar guarda en su carpeta (/var/backups/bastionado/AAAAMMDD-HHMMSS, y la primera vez en .../original) lo
# que había: los ficheros en CARPETA/ficheros/RUTA, los que no había en CARPETA/nuevos.txt y de qué parte es cada uno
# en CARPETA/partes.txt («parte RUTA»). Con eso deshace_bastionado.sh --carpeta deshace solo una parte (--solo ssh) y
# fichero a fichero (sin tocar los permisos de las carpetas de encima)
guarda() {   # guarda CARPETA FICHERO [PARTE]: lo que había (o que no había nada), una sola vez por carpeta
  [ ! -e "$1/ficheros$2" ] || return 0
  ! grep -qxF "$2" "$1/nuevos.txt" 2>/dev/null || return 0
  if [ -e "$2" ]; then
    mkdir -p "$1/ficheros$(dirname "$2")"
    cp -a "$2" "$1/ficheros$2"
  else
    echo "$2" >> "$1/nuevos.txt"
  fi
  [ -z "${3:-}" ] || echo "$3 $2" >> "$1/partes.txt"
}
devuelve() {   # devuelve CARPETA FICHERO: lo deja como lo guardó guarda
  if [ -e "$1/ficheros$2" ] || [ -L "$1/ficheros$2" ]; then cp -a "$1/ficheros$2" "$2"
  elif grep -qxF "$2" "$1/nuevos.txt" 2>/dev/null; then rm -f "$2"; fi
}
# Lo que guardó un --aplicar, de las partes que se piden (todas si no se dice ninguna): «~ RUTA» si había un fichero
# (vuelve ese) y «- RUTA» si no había (se quita), uno por línea. Con partes y sin partes.txt (una carpeta de antes de
# apuntarlas), nada
ficheros_de_carpeta() {   # ficheros_de_carpeta CARPETA [PARTE,PARTE...]
  local r=$1 solo=${2:-} t f p
  [ -z "$solo" ] || [ -f "$r/partes.txt" ] || return 0
  {
    if [ -d "$r/ficheros" ]; then find "$r/ficheros" \( -type f -o -type l \) -printf '~ /%P\n'; fi
    if [ -f "$r/nuevos.txt" ]; then sed 's/^/- /' "$r/nuevos.txt"; fi
  } | sort -k2 -u | while read -r t f; do
    if [ -n "$solo" ]; then
      p=$(awk -v f="$f" '$2 == f {print $1; exit}' "$r/partes.txt")
      [[ -n $p && ",$solo," == *",$p,"* ]] || continue
    fi
    echo "$t $f"
  done
}

# Las redes de Docker del proyecto que ya no están en su compose (la «default» de antes del bastionado, o «frontal» y
# «datos» al deshacerlo): fuera, para que la nueva no choque con ellas. Con los contenedores parados (docker compose down).
limpia_redes_viejas() {   # limpia_redes_viejas CARPETA
  local proyecto declaradas red etiqueta config
  # «docker compose config --networks» no existe en el Docker Compose de Debian (2.26): las redes, del apartado
  # «networks:» de primer nivel de la configuración completa
  config=$(cd "$1" && docker compose config 2>/dev/null) || return 0
  proyecto=$(sed -n 's/^name: //p' <<<"$config" | head -1)
  declaradas=" $(awk '/^[^ #]/ {dentro = ($0 == "networks:")} dentro && /^  [^ #][^ ]*:$/ {
    sub(/^  /, ""); sub(/:$/, ""); printf "%s ", $0}' <<<"$config") "
  [ -n "$proyecto" ] || return 0
  docker network ls --filter "label=com.docker.compose.project=$proyecto" \
    --format '{{.Name}}|{{.Label "com.docker.compose.network"}}' | while IFS='|' read -r red etiqueta; do
    [[ $declaradas == *" $etiqueta "* ]] && continue
    if docker network rm "$red" >/dev/null 2>&1; then
      echo "   - la red $red (ya no está en el compose)"
    else
      aviso "no se ha podido quitar la red $red (¿algún contenedor la usa?)"
    fi
  done
}
