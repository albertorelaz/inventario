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
echo "== La clave de las copias: van cifradas y solo se abren con la contraseña que elijas ahora (puede ser la"
echo "   misma que tu contraseña de administrador de la aplicación). Al menos 10 caracteres; no sale en pantalla."
# tal cual, con los espacios (IFS=); sin nada que leer (sin terminal), lo dice
{ IFS= read -rsp '   Contraseña: ' CONTRASENA && echo && IFS= read -rsp '   Otra vez: ' OTRA && echo; } ||
  { echo "Hace falta un terminal para elegir la contraseña: no se ha creado la clave"; exit 1; }
[ "$CONTRASENA" = "$OTRA" ] || { echo "No son iguales: no se ha creado la clave"; exit 1; }
[ ${#CONTRASENA} -ge 10 ] || { echo "Tiene menos de 10 caracteres: no se ha creado la clave"; exit 1; }
# la contraseña va a gpg por una tubería (printf es de bash: no sale en la lista de procesos)
con_contrasena() { printf '%s' "$CONTRASENA" | gpg --batch --pinentry-mode loopback --passphrase-fd 0 "$@"; }
con_contrasena --quick-gen-key "$NOMBRE" default default never
con_contrasena --armor --export-secret-keys "$NOMBRE" > "$GNUPGHOME/clave-privada.asc"
gpgconf --kill gpg-agent      # que no se quede con la contraseña
publica
echo
echo "Clave creada. GUARDA FUERA DEL SERVIDOR (en tu PC, en un USB, en el gestor de contraseñas) este fichero:"
echo "   $GNUPGHOME/clave-privada.asc"
echo "y la contraseña. Sin la contraseña y sin esa clave no se puede abrir ninguna copia: si se pierde el"
echo "servidor, sus copias no sirven de nada."
