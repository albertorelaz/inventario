#!/bin/bash
# Deshace el bastionado: deja el servidor como estaba antes del primer «aplica_bastionado.sh --aplicar», con lo que
# este guardó en /var/backups/bastionado/original (los ficheros que había y la lista de los que no había). Quita el
# cortafuegos (la tabla inet bastionado, la netdev bastionado_l2 y sus servicios) y vuelve a poner las cuentas como
# estaban. Con --carpeta, solo lo que cambió un --aplicar (su carpeta), y con --solo, solo esas partes de él.
# Como root, en el servidor:
#   bash deshace_bastionado.sh                          enseña lo que haría, sin cambiar nada
#   bash deshace_bastionado.sh --aplicar                lo hace
#   bash deshace_bastionado.sh --carpetas               las carpetas de cada --aplicar y qué partes cambió cada una
#   bash deshace_bastionado.sh --carpeta CARPETA [--solo ssh,sudo] [--aplicar]
#                                                       solo los ficheros de ese --aplicar (de esas partes), uno a uno
# Los paquetes que instaló el bastionado (auditd, aide...) se quedan. Si cambian daemon.json o compose.override.yaml,
# Docker se reinicia y los contenedores se crean otra vez (la web no responde un par de minutos).
set -euo pipefail
shopt -s lastpipe

AQUI=$(cd "$(dirname "$(realpath "$0")")" && pwd)
CONF=${BASTIONADO_CONF:-/etc/bastionado/bastionado.conf}
COPIAS=/var/backups/bastionado
ORIGINAL=$COPIAS/original
MODO=ver CARPETA="" SOLO=""
while [ $# -gt 0 ]; do
  case "$1" in
    --aplicar) MODO=aplicar ;;
    --carpetas) MODO=carpetas ;;
    --carpeta) CARPETA=${2:?--carpeta necesita la carpeta del --aplicar}; shift ;;
    --solo) SOLO=${2:?--solo necesita las partes, separadas por comas}; shift ;;
    -h | --help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
    *) echo "No sé qué es «$1» (--help)" >&2; exit 2 ;;
  esac
  shift
done
# shellcheck source-path=SCRIPTDIR source=comun.sh
. "$AQUI/comun.sh"
[ "$(id -u)" = 0 ] || falla "lánzalo como root (sudo bash $0)"
INVENTARIO_DIR=/srv/inventario
if [ -f "$CONF" ]; then carga_conf; fi
haz() { if [ "$MODO" = aplicar ]; then "$@"; fi; }
recarga() { if con_systemd; then haz systemctl "$@" || aviso "systemctl $* ha fallado"; fi; }

if [ "$MODO" = carpetas ]; then
  echo "Las carpetas de cada --aplicar (de la más vieja a la más nueva) y las partes que cambió:"
  for r in "$COPIAS"/2*; do
    [ -d "$r" ] || continue
    if [ -f "$r/partes.txt" ]; then p=$(awk '{print $1}' "$r/partes.txt" | sort -u | paste -sd ',' -)
    else p="(no lo apuntó: deshacerla entera, sin --solo)"; fi
    echo "   $r: ${p:-nada}"
  done
  exit 0
fi
[ -z "$SOLO" ] || [ -n "$CARPETA" ] || falla "--solo va con --carpeta"
if [ -n "$CARPETA" ]; then
  CARPETA=$(realpath -m "$CARPETA")
  [[ $CARPETA == "$COPIAS"/2* && -d $CARPETA ]] ||
    falla "$CARPETA no es la carpeta de un --aplicar (bash $0 --carpetas)"
  [ ! -f "$PRUEBA" ] ||
    falla "hay algo a prueba sin confirmar: espera a que vuelva solo o lanza ya su vuelta atrás (bash $(cut -d' ' -f1 "$PRUEBA")/vuelta.sh)"
  [ -z "$SOLO" ] || [ -f "$CARPETA/partes.txt" ] ||
    falla "$CARPETA no dice de qué parte es cada fichero (es de antes de apuntarlo): deshazla entera, sin --solo"
else
  [ -d "$ORIGINAL" ] || falla "no hay $ORIGINAL: el bastionado no se ha aplicado aquí (o ya se deshizo)"
fi

if [ "$MODO" != aplicar ]; then echo "Solo se enseña lo que haría. Para hacerlo: --aplicar"
elif [ -n "$CARPETA" ]; then echo "Se DESHACE lo que cambió $CARPETA${SOLO:+ (solo $SOLO)}."
else echo "Se DESHACE el bastionado."; fi

# ------------------------------------------------------------------------------------------- el cortafuegos
quita_cortafuegos() {
  # primero que Docker no dependa del cortafuegos (si no, no arrancaría sin él)
  if [ -f /etc/systemd/system/docker.service.d/bastionado.conf ]; then
    echo "   - docker.service.d/bastionado.conf (Docker ya no espera al cortafuegos para arrancar)"
    haz rm -f /etc/systemd/system/docker.service.d/bastionado.conf
    recarga daemon-reload
  fi
  if nft list table inet bastionado >/dev/null 2>&1; then
    echo "   - la tabla inet bastionado (el cortafuegos): el servidor se queda sin cortafuegos propio"
    haz nft delete table inet bastionado
  fi
  if nft list table netdev bastionado_l2 >/dev/null 2>&1; then
    echo "   - la tabla netdev bastionado_l2 (la guarda de capa 2)"
    haz nft delete table netdev bastionado_l2
  fi
  local u
  for u in bastionado-cortafuegos.service bastionado-guarda-l2.service; do
    if systemctl is-enabled --quiet "$u" 2>/dev/null; then
      echo "   - $u"
      recarga disable --now "$u"
    fi
  done
  # lo confirmado (lo guarda --confirmar en original, no en la carpeta del --aplicar): si no, la vuelta atrás de un
  # --aplicar después volvería a cargar este
  if [ -n "$CARPETA" ]; then
    for u in /etc/bastionado/cortafuegos.nft /etc/bastionado/guarda-l2.nft /etc/bastionado/cortafuegos-a-prueba.nft \
             /etc/bastionado/guarda-l2-a-prueba.nft; do
      [ -e "$u" ] || continue
      echo "   - $u"
      haz rm -f "$u"
    done
  fi
}

# ------------------------------------------------------------------------------- los ficheros, uno a uno
CAMBIAN=()
vuelven_ficheros() {   # vuelven_ficheros CARPETA [PARTES]: cada fichero como estaba (sin tocar las carpetas de encima)
  local r=$1 t f lineas=() u
  mapfile -t lineas < <(ficheros_de_carpeta "$r" "${2:-}")
  # las unidades de systemd que se quitan, antes paradas y desactivadas (si no, quedan enlaces rotos y en marcha)
  for t in "${lineas[@]}"; do
    f=${t#- }
    [[ $t == "- /etc/systemd/system/"* && -e $f ]] || continue
    u=${f##*/}
    [[ $u != *@.* ]] || continue      # una plantilla (bastionado-alarma@): no se activa, se lanzan sus instancias
    if systemctl is-enabled --quiet "$u" 2>/dev/null || systemctl is-active --quiet "$u" 2>/dev/null; then
      echo "   - $u (se para y se desactiva)"
      recarga disable --now "$u"
    fi
  done
  for t in "${lineas[@]}"; do
    f=${t#? }
    case "$t" in
      "~ "*)
        if [ -e "$f" ] && cmp -s "$r/ficheros$f" "$f" &&
          [ "$(stat -c '%a %u %g' "$f")" = "$(stat -c '%a %u %g' "$r/ficheros$f")" ]; then continue; fi
        echo "   ~ $f (vuelve el de antes)"
        CAMBIAN+=("$f")
        haz devuelve "$r" "$f" ;;
      "- "*)
        [ -e "$f" ] || [ -L "$f" ] || continue
        echo "   - $f (no estaba)"
        CAMBIAN+=("$f")
        haz rm -f "$f" ;;
    esac
  done
  [ ${#CAMBIAN[@]} -gt 0 ] || echo "   (ninguno ha cambiado)"
}
# shellcheck disable=SC2053  # $1 es un patrón (/etc/ssh/*)
cambia() { local f; for f in "${CAMBIAN[@]}"; do [[ $f == $1 ]] && return 0; done; return 1; }

# ------------------------------------------------------------------------------------------------ cuentas
vuelven_cuentas() {
  if [ -f "$ORIGINAL/cuentas.txt" ]; then
    tac "$ORIGINAL/cuentas.txt" | while read -r tipo nombre; do
      case "$tipo" in
        docker) echo "   + $nombre vuelve al grupo docker"; haz gpasswd -a "$nombre" docker >/dev/null ;;
        cuenta)
          echo "   - la cuenta $nombre y sus carpetas (las copias que hay en ellas son copias: las de verdad siguen en /root/backups)"
          haz userdel "$nombre" 2>/dev/null || true
          haz rm -rf "/var/lib/$nombre" /var/lib/inventario-recogida ;;
        grupo)
          echo "   - el grupo $nombre (lo creó el bastionado)"
          haz groupdel "$nombre" 2>/dev/null || aviso "no se ha podido borrar el grupo $nombre (¿es el principal de alguien?)" ;;
      esac
    done
  else
    echo "   (el bastionado no cambió ninguna)"
  fi
}

# ----------------------------------------------------------------------------------------------- servicios
vuelven_servicios() {
  if [ "$MODO" != aplicar ]; then
    echo "   (se recargan los que tocan: ssh, sudo, sysctl, auditd, journald, rsyslog, la hora, Docker y los contenedores)"
    return 0
  fi
  recarga daemon-reload
  if cambia '/etc/ssh/*'; then
    if sshd -t; then systemctl is-active --quiet ssh && recarga reload ssh
    else aviso "sshd -t no acepta la configuración: revisa /etc/ssh antes de cerrar la sesión"; fi
  fi
  if cambia '/etc/sudoers*'; then
    visudo -cq || aviso "visudo -c no acepta sudoers: arréglalo antes de cerrar la sesión (visudo -c)"
  fi
  if cambia '/etc/sysctl.d/*'; then
    sysctl -q --system >/dev/null 2>&1 || true
    echo "   El núcleo: lo que puso el bastionado y no tiene otro valor en /etc/sysctl.d (IPv6 apagado...) sigue hasta"
    echo "   reiniciar. IPv6, si se usaba: sysctl -w net.ipv6.conf.all.disable_ipv6=0 net.ipv6.conf.default.disable_ipv6=0"
  fi
  if cambia '/etc/audit/*' && hay augenrules; then augenrules --load >/dev/null 2>&1 || aviso "augenrules --load ha fallado"; fi
  if cambia '/etc/systemd/journald.conf.d/*'; then recarga restart systemd-journald; fi
  if cambia '/etc/rsyslog.d/*' && instalado rsyslog; then recarga restart rsyslog; fi
  if cambia '/etc/chrony/*'; then recarga restart chrony; fi
  if cambia '/etc/systemd/timesyncd.conf.d/*'; then recarga restart systemd-timesyncd; fi
  if cambia /etc/docker/daemon.json; then
    echo "   Docker se reinicia"
    recarga restart docker
  fi
  if cambia "$INVENTARIO_DIR/compose.override.yaml" || cambia /etc/docker/daemon.json; then
    # también los parados: al volver a un daemon.json sin live-restore, el reinicio de Docker los para y no vuelven
    # solos a arrancar
    if [ -f "$INVENTARIO_DIR/compose.yaml" ] && [ -n "$(cd "$INVENTARIO_DIR" && docker compose ps -a -q 2>/dev/null)" ]; then
      echo "   Los contenedores se crean otra vez"
      (cd "$INVENTARIO_DIR" && docker compose down && limpia_redes_viejas . && docker compose up -d)
    fi
  fi
}

if [ -n "$CARPETA" ]; then
  # el cortafuegos que trajo este --aplicar, entero: sin sus unidades no se cargaría al arrancar y Docker (que lo
  # exige) no arrancaría
  # (sin «| grep -q»: con pipefail, grep -q sale en cuanto lo ve y el SIGPIPE de quien escribe daría «no está»)
  if [[ $'\n'$(ficheros_de_carpeta "$CARPETA" "$SOLO")$'\n' == *$'\n- /etc/systemd/system/bastionado-cortafuegos.service\n'* ]]; then
    titulo "El cortafuegos (lo trajo este --aplicar)"
    quita_cortafuegos
  fi
  titulo "Los ficheros de $CARPETA${SOLO:+ (solo $SOLO)}, como estaban"
  vuelven_ficheros "$CARPETA" "$SOLO"
  titulo "Servicios"
  vuelven_servicios
  if [ "$MODO" = aplicar ]; then
    logger -t bastionado "Deshecho $CARPETA${SOLO:+ (solo $SOLO)} por ${SUDO_USER:-root}"
    echo
    echo "Hecho (avisos: $AVISOS). Lo que no es un fichero (cuentas, grupos, la base de AIDE...), como diga docs/bastionado.md."
  else
    echo
    echo "Para hacerlo: bash $0 --carpeta $CARPETA${SOLO:+ --solo $SOLO} --aplicar"
  fi
  exit 0
fi

titulo "Lo que está a prueba y el cortafuegos"
if [ -f "$PRUEBA" ]; then
  echo "   - el bastionado a prueba sin confirmar (y su temporizador)"
  haz systemctl stop bastionado-vuelta.timer >/dev/null 2>&1 || true
  haz rm -f "$PRUEBA"
fi
if systemctl is-enabled --quiet bastionado-vuelta-arranque.service 2>/dev/null; then
  recarga disable bastionado-vuelta-arranque.service
fi
quita_cortafuegos
if systemctl is-enabled --quiet bastionado-latido.timer 2>/dev/null; then
  echo "   - bastionado-latido.timer"
  recarga disable --now bastionado-latido.timer
fi

titulo "Los ficheros, como estaban"
vuelven_ficheros "$ORIGINAL"

titulo "Cuentas"
vuelven_cuentas

titulo "Servicios"
vuelven_servicios
if [ "$MODO" = aplicar ]; then
  mv "$ORIGINAL" "$ORIGINAL.deshecho-$(date +%Y%m%d-%H%M%S)"
  rmdir "$(dirname "$PRUEBA")" 2>/dev/null || true
  logger -t bastionado "Bastionado deshecho por ${SUDO_USER:-root}"
fi

echo
if [ "$MODO" = aplicar ]; then
  echo "Hecho (avisos: $AVISOS). Lo guardado sigue en $ORIGINAL.deshecho-*. /etc/bastionado/bastionado.conf se queda."
else
  echo "Para hacerlo: bash $0 --aplicar"
fi
