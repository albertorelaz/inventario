#!/bin/bash
# Crea, una vez, la clave con la que copia_bd.sh cifra las copias de la base: un par de claves de gpg en su propio
# llavero, /root/.inventario-copias. La pública cifra sin pedir nada; la privada, protegida con la contraseña que se
# elige aquí, es la única que las abre. Si ya hay clave, no la cambia. Cada vez, deja la pública en
# clave-copias/clave-publica.asc, junto a este script: con ella cifra la web la copia que hace antes de sobrescribir
# el inventario con un Excel (compose.yaml le monta esa carpeta, solo para leer). Lo lanza actualizar.sh; a mano:
# sudo bash /srv/inventario/clave_copias.sh (docs/guia/copias.md)
set -euo pipefail
# antes de pedir la contraseña: sin gpg (y su agente, que guarda la clave) no se puede crear ni leer
for orden in gpg gpg-agent; do
  command -v "$orden" >/dev/null || { echo "Falta $orden en el servidor: apt-get install gnupg (sin internet, desde la \
réplica de paquetes interna). No se ha creado la clave."; exit 1; }
done
export GNUPGHOME=${LLAVERO:-/root/.inventario-copias}
# Que no quede ningún agente de gpg con este llavero, y esperar a que se vaya (su socket desaparece al acabar). Al
# acabar este script, para no dejarlo en marcha (gpg lo arranca solo, también para mirar si ya hay clave). Y antes de
# crear una clave: si quedara uno de un llavero que se ha movido o borrado («Si se pierde la clave»), la clave nueva iría
# a él, que la escribiría en la carpeta de antes y fallaría con «agent_genkey failed: No such file or directory». Pasa
# cuando gpg pone los sockets en /run/user/<uid>/gnupg (si existe esa carpeta: una sesión de root, el usuario del
# pipeline), porque el socket no se va con el llavero
para_el_agente() {
  local socket
  socket=$(gpgconf --list-dirs agent-socket 2>/dev/null) || return 0
  socket=$(printf '%b' "${socket//%/\\x}")       # gpgconf escribe los caracteres raros como %XX
  [ -S "$socket" ] || return 0
  gpgconf --kill gpg-agent 2>/dev/null || true
  for _ in $(seq 1 50); do
    [ -S "$socket" ] || return 0
    sleep 0.1
  done
  echo "AVISO: el agente de gpg de $GNUPGHOME no se para (gpgconf --kill gpg-agent)" >&2
}
trap para_el_agente EXIT
# otra carpeta, solo en las pruebas (nucleo/tests_copias.py)
PUBLICA=${CLAVE_PUBLICA:-$(dirname "$(realpath "$0")")/clave-copias}
NOMBRE='Copias del inventario'

# la pública de ahora, también si la clave es nueva o se ha cambiado (docs/guia/copias.md, «Si se pierde la clave»).
# Sustituye a la de antes de una vez: compose.yaml monta la carpeta, así que la web la ve sin rearrancar
publica() {
  local clave
  clave=$(gpg --batch --armor --export "$NOMBRE")
  [ -n "$clave" ] || { echo "No se ha podido sacar la clave pública de las copias"; exit 1; }
  mkdir -p "$PUBLICA"
  chmod 755 "$PUBLICA"
  if [ "$(cat "$PUBLICA/clave-publica.asc" 2>/dev/null)" != "$clave" ]; then
    printf '%s\n' "$clave" > "$PUBLICA/.clave-publica.asc.nueva"
    chmod 644 "$PUBLICA/.clave-publica.asc.nueva"
    mv "$PUBLICA/.clave-publica.asc.nueva" "$PUBLICA/clave-publica.asc"
  fi
}
if gpg --batch --list-secret-keys "$NOMBRE" >/dev/null 2>&1; then
  publica
  exit 0
fi
mkdir -p "$GNUPGHOME"
chmod 700 "$GNUPGHOME"
para_el_agente
echo "== La clave de las copias: van cifradas y solo se abren con la contraseña que elijas ahora (puede ser la"
echo "   misma que tu contraseña de administrador de la aplicación). Al menos 10 caracteres; no sale en pantalla."
# tal cual, con los espacios (IFS=); sin nada que leer (sin terminal), lo dice
{ IFS= read -rsp '   Contraseña: ' CONTRASENA && echo && IFS= read -rsp '   Otra vez: ' OTRA && echo; } ||
  { echo "Hace falta un terminal para elegir la contraseña: no se ha creado la clave"; exit 1; }
[ "$CONTRASENA" = "$OTRA" ] || { echo "No son iguales: no se ha creado la clave"; exit 1; }
[ ${#CONTRASENA} -ge 10 ] || { echo "Tiene menos de 10 caracteres: no se ha creado la clave"; exit 1; }
# la contraseña va a gpg por una tubería (printf es de bash: no sale en la lista de procesos)
con_contrasena() { printf '%s' "$CONTRASENA" | gpg --batch --pinentry-mode loopback --passphrase-fd 0 "$@"; }
# RSA de 4096 bits y no la de curva elíptica que gpg pone por defecto: con gpg 2.4.8 (la de Ubuntu 26.04 y del runner
# de GitHub), esa clave exportada e importada en otro llavero ya no se abre con su contraseña («Bad passphrase»), y la
# copia guardada fuera tiene que servir en un servidor nuevo, sea cual sea su versión de gpg. Una sola clave, que
# cifra (y certifica)
con_contrasena --quick-gen-key "$NOMBRE" rsa4096 encr never
# solo root: va protegida con la contraseña, pero no tiene por qué leerla nadie más (y la carpeta ya es 700)
( umask 077; con_contrasena --armor --export-secret-keys "$NOMBRE" > "$GNUPGHOME/clave-privada.asc" )
chmod 600 "$GNUPGHOME/clave-privada.asc"
para_el_agente      # que no se quede con la contraseña
publica
echo
echo "Clave creada. GUARDA FUERA DEL SERVIDOR (en tu PC, en un USB, en el gestor de contraseñas) este fichero:"
echo "   $GNUPGHOME/clave-privada.asc"
echo "y la contraseña. Sin la contraseña y sin esa clave no se puede abrir ninguna copia: si se pierde el"
echo "servidor, sus copias no sirven de nada."
