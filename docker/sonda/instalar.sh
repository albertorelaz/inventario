#!/bin/bash
# Instala o actualiza la sonda (docs/guia/sondas.md) en una máquina que solo tiene Docker con su plugin compose. Este
# script no instala nada en la máquina (ni paquetes, ni servicios, ni cron): comprueba que Docker está, deja la carpeta
# de la sonda (compose.yaml, .env y config/.env) y lanza docker compose pull y docker compose up -d. El contenedor
# arranca solo con la máquina (restart: unless-stopped) y repite sus pasadas él mismo. Si a Docker le falta algo, lo dice
# y para.
# Va con los demás ficheros de docker/sonda de la misma versión que el servidor central (compose.yaml, al menos).
# Uso, en la máquina de la sonda:
#   sudo bash instalar.sh --servidor https://<central> (--huella <SHA-256> | --ca <fichero.pem>) \
#        --imagen <INVENTARIO_IMAGEN del central> --imagen-id <INVENTARIO_IMAGEN_ID del central> [--carpeta /srv/sonda]
#   La primera vez pide el token de la sonda (el que enseña «Dar de alta»), sin enseñarlo al escribirlo.
#   Para actualizar, solo --imagen y --imagen-id (lo demás se queda como estaba). Con --token, pide otro token (tras
#   «Cambiar el token» en el central).
#   --sin-descargar   la imagen ya está en la máquina (docker load, sin acceso al registro): no la descarga; entonces
#                     --imagen es su nombre (sin @sha256:) y se comprueba que su id es el de --imagen-id antes de arrancar
set -euo pipefail

CARPETA=/srv/sonda
SERVIDOR='' HUELLA='' CA='' IMAGEN='' IMAGEN_ID='' PIDE_TOKEN='' SIN_DESCARGAR=''
DE_AQUI=$(dirname "$(realpath "$0")")

uso() {
  echo "Uso: sudo bash $(basename "$0") --servidor https://<central> (--huella <SHA-256> | --ca <fichero.pem>)"
  echo "       --imagen <INVENTARIO_IMAGEN> --imagen-id <INVENTARIO_IMAGEN_ID> [--carpeta /srv/sonda] [--token]"
  echo "       [--sin-descargar]        (docs/guia/sondas.md)"
}
para() {
  echo "$1"
  echo "No se ha cambiado nada."
  exit 1
}

while [ $# -gt 0 ]; do
  case "$1" in
    --servidor | --huella | --ca | --imagen | --imagen-id | --carpeta)
      [ $# -ge 2 ] || { uso; para "Falta el valor de $1."; }
      case "$1" in
        --servidor) SERVIDOR=$2 ;;
        --huella) HUELLA=$2 ;;
        --ca) CA=$2 ;;
        --imagen) IMAGEN=$2 ;;
        --imagen-id) IMAGEN_ID=$2 ;;
        --carpeta) CARPETA=$2 ;;
      esac
      shift 2 ;;
    --token) PIDE_TOKEN=si; shift ;;
    --sin-descargar) SIN_DESCARGAR=si; shift ;;
    -h | --help) uso; exit 0 ;;
    *) uso; para "«$1» no es una opción de $(basename "$0")." ;;
  esac
done

# --- 1. Docker y su plugin compose: lo único que hace falta en la máquina. Este script no los instala
if ! command -v docker >/dev/null 2>&1; then
  para "Falta Docker en esta máquina. Instala Docker Engine con su plugin compose (docs/guia/sondas.md, «Preparar la
máquina») y vuelve a lanzar este script: él no instala nada."
fi
if ! docker compose version >/dev/null 2>&1; then
  para "Falta el plugin compose de Docker (docker compose). Instálalo con Docker (docs/guia/sondas.md, «Preparar la
máquina») y vuelve a lanzar este script: él no instala nada."
fi
[ -f "$DE_AQUI/compose.yaml" ] || para "Falta compose.yaml junto a este script: copia aquí los ficheros de docker/sonda."

# el valor de una variable en un fichero como el .env: la última línea que la pone, sin espacios a los lados
valor_env() {
  local linea
  [ -f "$1" ] || return 0
  linea=$(grep -E "^[[:space:]]*$2[[:space:]]*=" "$1" | tail -1 || true)
  linea=${linea#*=}
  linea=${linea//$'\r'/}
  linea=${linea#"${linea%%[![:space:]]*}"}
  linea=${linea%"${linea##*[![:space:]]}"}
  printf '%s' "$linea"
}

# --- 2. lo que se ha dicho (o, si no, lo que ya había) y que todo valga, antes de escribir nada
ENV=$CARPETA/.env
CONFIG=$CARPETA/config/.env
[ -n "$SERVIDOR" ] || SERVIDOR=$(valor_env "$CONFIG" INVENTARIO_SONDA_SERVIDOR)
[ -n "$IMAGEN" ] || IMAGEN=$(valor_env "$ENV" INVENTARIO_IMAGEN)
[ -n "$IMAGEN_ID" ] || IMAGEN_ID=$(valor_env "$ENV" INVENTARIO_IMAGEN_ID)
TOKEN=$(valor_env "$CONFIG" INVENTARIO_SONDA_TOKEN)
CA_DENTRO=
if [ -z "$HUELLA" ] && [ -z "$CA" ]; then
  HUELLA=$(valor_env "$CONFIG" INVENTARIO_SONDA_HUELLA)
  CA_DENTRO=$(valor_env "$CONFIG" INVENTARIO_SONDA_CA)
fi
[ -z "$HUELLA" ] || [ -z "$CA" ] || para "O --huella o --ca: las dos a la vez, no."

SERVIDOR=${SERVIDOR%/}
NOMBRE='[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?'
if ! [[ "$SERVIDOR" =~ ^https://($NOMBRE(\.$NOMBRE)*|\[[0-9A-Fa-f:.]+\])(:[0-9]{1,5})?$ ]]; then
  para "--servidor: hace falta la URL del servidor central, https://<su nombre o su IP> (con :puerto si no es
el 443), sin nada detrás."
fi
if [ -n "$HUELLA" ]; then
  HUELLA=${HUELLA//:/}
  HUELLA=${HUELLA,,}
  [[ "$HUELLA" =~ ^[0-9a-f]{64}$ ]] || para "--huella: la huella SHA-256 del certificado del central son 64 cifras
hexadecimales (con o sin «:»): docs/guia/sondas.md, «La huella del certificado del central»."
elif [ -n "$CA" ]; then
  if ! [ -f "$CA" ] || ! grep -q -- '-----BEGIN CERTIFICATE-----' "$CA"; then
    para "--ca: $CA no es un certificado PEM (la autoridad que firma el certificado del central)."
  fi
elif [ "$CA_DENTRO" != /config/ca.crt ] || ! [ -f "$CARPETA/config/ca.crt" ]; then
  para "Falta --huella (la huella SHA-256 del certificado del central) o --ca (la autoridad que lo firma): sin una de
las dos, la sonda no sabría si habla con el central de verdad."
fi
if [ -n "$SIN_DESCARGAR" ]; then
  [[ "$IMAGEN" =~ ^[a-z0-9][a-z0-9._/:-]*$ ]] || para "--imagen: con --sin-descargar, el nombre de la imagen que se
cargó con docker load (sin @sha256:)."
  [[ "$IMAGEN_ID" =~ ^sha256:[0-9a-f]{64}$ ]] || para "--imagen-id: con --sin-descargar hace falta el id de la imagen
(INVENTARIO_IMAGEN_ID del .env del central, sha256:…): es lo que dice que es la del central."
else
  [[ "$IMAGEN" =~ ^[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}$ ]] || para "--imagen: la del .env del central fijada
por su huella del registro (…@sha256:…), como INVENTARIO_IMAGEN: docs/guia/huella-de-las-imagenes.md."
  [ -z "$IMAGEN_ID" ] || [[ "$IMAGEN_ID" =~ ^sha256:[0-9a-f]{64}$ ]] || para "--imagen-id: el id de la imagen
(INVENTARIO_IMAGEN_ID del .env del central) es sha256: y 64 cifras hexadecimales."
fi

# el token: el que había o, la primera vez (o con --token), el que se escribe ahora, sin que se vea ni quede en el
# historial de la consola
if [ -z "$TOKEN" ] || [ -n "$PIDE_TOKEN" ]; then
  TOKEN=
  if [ -t 0 ]; then
    read -rsp "Token de la sonda (el que enseña «Dar de alta» en el central; no se ve al escribirlo): " TOKEN || true
    echo
  else
    read -r TOKEN || true
  fi
  TOKEN=${TOKEN//[[:space:]]/}
fi
[[ "$TOKEN" =~ ^sonda-[A-Za-z0-9_-]{43}$ ]] || para "Ese no es un token de sonda: es el que enseña el central una sola
vez al darla de alta (o con «Cambiar el token»), empieza por «sonda-»."

# --- 3. la carpeta: compose.yaml, .env (la imagen) y config/.env (adónde habla y con qué: solo para root)
umask 077
mkdir -p "$CARPETA/config"
chmod 755 "$CARPETA"
chmod 700 "$CARPETA/config"
if [ "$(realpath "$DE_AQUI")" != "$(realpath "$CARPETA")" ]; then
  cp "$DE_AQUI/compose.yaml" "$CARPETA/compose.yaml.nuevo"
  mv "$CARPETA/compose.yaml.nuevo" "$CARPETA/compose.yaml"
  chmod 644 "$CARPETA/compose.yaml"
fi
if [ -n "$CA" ]; then
  cp "$CA" "$CARPETA/config/ca.crt.nuevo"
  mv "$CARPETA/config/ca.crt.nuevo" "$CARPETA/config/ca.crt"
  CA_DENTRO=/config/ca.crt
fi
{
  echo "# La imagen de la sonda: la misma que la del central (instalar.sh; docs/guia/sondas.md)"
  echo "INVENTARIO_IMAGEN=$IMAGEN"
  echo "INVENTARIO_IMAGEN_ID=$IMAGEN_ID"
} > "$ENV.nuevo"
{
  echo "# Adónde habla la sonda y con qué (instalar.sh; docs/guia/sondas.md). Solo para root"
  echo "INVENTARIO_SONDA_SERVIDOR=$SERVIDOR"
  echo "INVENTARIO_SONDA_TOKEN=$TOKEN"
  if [ -n "$HUELLA" ]; then
    echo "INVENTARIO_SONDA_HUELLA=$HUELLA"
  else
    echo "INVENTARIO_SONDA_CA=$CA_DENTRO"
  fi
} > "$CONFIG.nuevo"
mv "$ENV.nuevo" "$ENV"
mv "$CONFIG.nuevo" "$CONFIG"
chmod 600 "$ENV" "$CONFIG"

# --- 4. la imagen y el arranque
cd "$CARPETA"
if [ -n "$SIN_DESCARGAR" ]; then
  ID=$(docker image inspect --format '{{.Id}}' "$IMAGEN" 2>/dev/null || true)
  [ -n "$ID" ] || { echo "No está la imagen $IMAGEN en esta máquina: cárgala antes con docker load."; exit 1; }
  [ "$ID" = "$IMAGEN_ID" ] || { echo "La imagen $IMAGEN no es la del central: su id es $ID y tendría que ser
$IMAGEN_ID. No se arranca."; exit 1; }
  docker compose up -d --pull never
else
  docker compose pull
  docker compose up -d
fi
echo "La sonda está en marcha en $CARPETA: arranca sola con la máquina y repite sus pasadas ella misma."
echo "Para ver que llega al central: cd $CARPETA && docker compose exec sonda python manage.py sonda --comprobar"
echo "Su registro: cd $CARPETA && docker compose logs --tail 50"
