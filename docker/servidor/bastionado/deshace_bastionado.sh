#!/bin/bash
# Deshace el bastionado: deja el servidor como estaba antes del primer «aplica_bastionado.sh --aplicar», con lo que
# este guardó en /var/backups/bastionado/original (los ficheros que había y la lista de los que no había). Quita el
# cortafuegos (la tabla inet bastionado, la netdev bastionado_l2 y sus servicios) y vuelve a poner las cuentas como
# estaban.
# Como root, en el servidor:
#   bash deshace_bastionado.sh             enseña lo que haría, sin cambiar nada
#   bash deshace_bastionado.sh --aplicar   lo hace
# Los paquetes que instaló el bastionado (auditd, aide...) se quedan. Si cambian daemon.json o compose.override.yaml,
# Docker se reinicia y los contenedores se crean otra vez (la web no responde un par de minutos).
set -euo pipefail
shopt -s lastpipe

AQUI=$(cd "$(dirname "$(realpath "$0")")" && pwd)
CONF=${BASTIONADO_CONF:-/etc/bastionado/bastionado.conf}
ORIGINAL=/var/backups/bastionado/original
MODO=ver
for a in "$@"; do
  case "$a" in
    --aplicar) MODO=aplicar ;;
    -h | --help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
    *) echo "No sé qué es «$a» (--help)" >&2; exit 2 ;;
  esac
done
# shellcheck source-path=SCRIPTDIR source=comun.sh
. "$AQUI/comun.sh"
[ "$(id -u)" = 0 ] || falla "lánzalo como root (sudo bash $0)"
INVENTARIO_DIR=/srv/inventario
if [ -f "$CONF" ]; then carga_conf; fi
[ -d "$ORIGINAL" ] || falla "no hay $ORIGINAL: el bastionado no se ha aplicado aquí (o ya se deshizo)"
haz() { if [ "$MODO" = aplicar ]; then "$@"; fi; }
recarga() { if con_systemd; then haz systemctl "$@" || aviso "systemctl $* ha fallado"; fi; }

[ "$MODO" = aplicar ] && echo "Se DESHACE el bastionado." || echo "Solo se enseña lo que haría. Para hacerlo: --aplicar"

titulo "Lo que está a prueba y el cortafuegos"
if [ -f /run/bastionado/a-prueba ]; then
  echo "   - el bastionado a prueba sin confirmar (y su temporizador)"
  haz systemctl stop bastionado-vuelta.timer >/dev/null 2>&1 || true
  haz rm -f /run/bastionado/a-prueba
fi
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
for u in bastionado-cortafuegos.service bastionado-guarda-l2.service bastionado-latido.timer; do
  if systemctl is-enabled --quiet "$u" 2>/dev/null; then
    echo "   - $u"
    recarga disable --now "$u"
  fi
done

titulo "Los ficheros, como estaban"
CAMBIAN=()
if [ -d "$ORIGINAL/ficheros" ]; then
  find "$ORIGINAL/ficheros" -type f -o -type l | sort | while read -r guardado; do
    f=${guardado#"$ORIGINAL/ficheros"}
    if [ -e "$f" ] && cmp -s "$guardado" "$f"; then continue; fi
    echo "   ~ $f (vuelve el de antes)"
    CAMBIAN+=("$f")
    haz cp -a "$guardado" "$f"
  done
fi
if [ -f "$ORIGINAL/nuevos.txt" ]; then
  sort -u "$ORIGINAL/nuevos.txt" | while read -r f; do
    [ -e "$f" ] || continue
    echo "   - $f (no estaba)"
    CAMBIAN+=("$f")
    haz rm -f "$f"
  done
fi
[ ${#CAMBIAN[@]} -gt 0 ] || echo "   (ninguno ha cambiado)"
# shellcheck disable=SC2053  # $1 es un patrón (/etc/ssh/*)
cambia() { local f; for f in "${CAMBIAN[@]}"; do [[ $f == $1 ]] && return 0; done; return 1; }

titulo "Cuentas"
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

titulo "Servicios"
if [ "$MODO" != aplicar ]; then
  echo "   (se recargan los que tocan: ssh, sysctl, auditd, journald, rsyslog, la hora, Docker y los contenedores)"
else
  recarga daemon-reload
  if cambia '/etc/ssh/*'; then
    if sshd -t; then recarga reload ssh
    else aviso "sshd -t no acepta la configuración: revisa /etc/ssh antes de cerrar la sesión"; fi
  fi
  if cambia '/etc/sysctl.d/*'; then
    sysctl -q --system >/dev/null 2>&1 || true
    echo "   El núcleo: lo que puso el bastionado y no tiene otro valor en /etc/sysctl.d (IPv6 apagado...) sigue hasta"
    echo "   reiniciar. IPv6, si se usaba: sysctl -w net.ipv6.conf.all.disable_ipv6=0 net.ipv6.conf.default.disable_ipv6=0"
  fi
  if cambia '/etc/audit/*' && hay augenrules; then augenrules --load >/dev/null 2>&1 || aviso "augenrules --load ha fallado"; fi
  cambia '/etc/systemd/journald.conf.d/*' && recarga restart systemd-journald
  cambia '/etc/rsyslog.d/*' && instalado rsyslog && recarga restart rsyslog
  cambia '/etc/chrony/*' && recarga restart chrony
  cambia '/etc/systemd/timesyncd.conf.d/*' && recarga restart systemd-timesyncd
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
  mv "$ORIGINAL" "$ORIGINAL.deshecho-$(date +%Y%m%d-%H%M%S)"
  logger -t bastionado "Bastionado deshecho por ${SUDO_USER:-root}"
fi

echo
if [ "$MODO" = aplicar ]; then
  echo "Hecho (avisos: $AVISOS). Lo guardado sigue en $ORIGINAL.deshecho-*. /etc/bastionado/bastionado.conf se queda."
else
  echo "Para hacerlo: bash $0 --aplicar"
fi
