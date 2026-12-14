#!/bin/bash
# Arranca en el PC (en el Debian de WSL) el inventario con el código de esta carpeta: construye las dos imágenes y
# levanta la base, la web y el proxy en https://localhost:9443. Sin el descubrimiento: el escáner no debe barrer la
# red desde el PC. Los ajustes van en /root/inventario-local y la base en un volumen de Docker: fuera del repositorio.
# Después de cambiar el código se vuelve a lanzar y se queda con lo nuevo. Como root:
#   wsl -d Debian -u root -- bash /mnt/c/<ruta del repositorio>/docker/local/arrancar.sh
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
LOCAL=${INVENTARIO_LOCAL:-/root/inventario-local}     # otra carpeta, solo en las pruebas (nucleo/tests_servidor.py)
mkdir -p "$LOCAL/certs"
# con los dos scripts que pasan la base a la versión de PostgreSQL de su imagen y el de las cuentas en la base (paso
# 3)
for fichero in compose.yaml comprueba_imagen.sh cambia_postgres.sh cuenta_bd.sh; do
  cp "$REPO/docker/servidor/$fichero" "$LOCAL/$fichero"
done
cd "$LOCAL"

echo "== 1. Ajustes del PC"
if [ ! -f .env ]; then
  # claves aleatorias que nadie necesita saber; sin primer acceso por la web (la copia de la base trae las cuentas)
  ( umask 077
    cat > .env <<EOF
INVENTARIO_IMAGEN=inventario:local
INVENTARIO_PROXY_IMAGEN=inventario-proxy:local
INVENTARIO_SECRET_KEY=$(openssl rand -hex 32)
INVENTARIO_BD_CLAVE=$(openssl rand -hex 24)
INVENTARIO_CLAVE_CIFRADO=$(openssl rand -hex 32)
INVENTARIO_BD_CLAVE_APLICACION=$(openssl rand -hex 32)
INVENTARIO_BD_CLAVE_ESCANER=$(openssl rand -hex 32)
INVENTARIO_HOSTS=localhost,127.0.0.1
INVENTARIO_ORIGENES=https://localhost:9443,https://127.0.0.1:9443
INVENTARIO_PRIMER_ACCESO=
TZ=Europe/Madrid
PUERTO_HTTP=9080
PUERTO_HTTPS=9443
INVENTARIO_COOKIE_PREFIJO=inventario_local
COMPOSE_PROFILES=
EOF
  )
  echo "   creados en $LOCAL/.env"
else
  echo "   los de siempre ($LOCAL/.env)"
fi
# la que cifra las credenciales SNMP de los perfiles de acceso: si el .env no la lleva, o la lleva vacía (cuenta la
# última, sin espacios ni comillas, como la leen docker compose y la aplicación)
if [ -z "$(sed -n 's/^INVENTARIO_CLAVE_CIFRADO=//p' .env | tail -1 | tr -d "[:space:]\"'")" ]; then
  ( umask 077
    { grep -v '^INVENTARIO_CLAVE_CIFRADO=' .env || true; echo "INVENTARIO_CLAVE_CIFRADO=$(openssl rand -hex 32)"; } \
      > .env.nuevo
    mv .env.nuevo .env )
  echo "   con la clave de cifrado nueva (INVENTARIO_CLAVE_CIFRADO)"
fi
# las de las cuentas de la aplicación y del escáner en la base (cuenta_bd.sh, en el paso 3), igual: un .env de antes
# no las lleva. En el PC no hay escáner, pero cuenta_bd.sh crea su cuenta y compose.yaml pide su contraseña
for variable in INVENTARIO_BD_CLAVE_APLICACION INVENTARIO_BD_CLAVE_ESCANER; do
  if [ -z "$(sed -n "s/^$variable=//p" .env | tail -1 | tr -d "[:space:]\"'")" ]; then
    ( umask 077
      { grep -v "^$variable=" .env || true; echo "$variable=$(openssl rand -hex 32)"; } > .env.nuevo
      mv .env.nuevo .env )
    echo "   con la contraseña nueva de una cuenta en la base ($variable)"
  fi
done
if [ ! -f certs/inventario.crt ]; then
  # autofirmado para localhost: el navegador avisa la primera vez
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
    -keyout certs/inventario.key -out certs/inventario.crt 2>/dev/null
fi
# el proxy no es root: la clave la lee el grupo 101 (como en el servidor, ver actualizar.sh)
chgrp 101 certs certs/inventario.key
chmod 750 certs
chmod 640 certs/inventario.key
# la copia de antes de sobrescribir con un Excel: la carpeta es de la web (usuario 10001), como en el servidor. En el
# PC no hay clave de las copias: para probar «Sobrescribir», pon una pública en clave-copias/clave-publica.asc
mkdir -p clave-copias copias
chown 10001 copias
chmod 700 copias

echo "== 2. Imágenes con el código de $REPO"
docker build -q -t inventario:local "$REPO" >/dev/null
docker build -q -t inventario-proxy:local "$REPO/docker/proxy" >/dev/null
echo "   hechas"
# los certificados entre el proxy y la aplicación (certs-internos/), con la imagen recién hecha y como en el servidor
# (docker/servidor/actualizar.sh, paso 4b, que dice por qué con docker run): la primera vez, y después solo lo que
# falta o caduca pronto
mkdir -p certs-internos
chmod 700 certs-internos
docker run --rm --network none --read-only --user 0 --cap-drop ALL --cap-add CHOWN --cap-add DAC_OVERRIDE \
  --cap-add FOWNER --security-opt no-new-privileges -e INVENTARIO_SECRET_KEY=solo-para-los-certificados \
  -v "$PWD/certs-internos:/genera" inventario:local python manage.py certificados_internos /genera

echo "== 3. Base de datos al día"
# con otra versión de PostgreSQL en la imagen (o los datos en el volumen de antes), se pasan a la nueva y la de antes
# se queda (docker/servidor/cambia_postgres.sh)
bash cambia_postgres.sh
# la cola de las importaciones, parada antes de migrar: no atiende nada con el código de antes y la base de después. Lo
# que estuviera en marcha queda «Interrumpida», sin nada guardado (una revisión vuelve sola a la cola al arrancar)
docker compose stop tareas
docker compose up -d --wait db
# la aplicación entra en la base con su cuenta, sin superusuario, como en el servidor: para migrar, todo suyo (también
# el historial); después, el historial solo para leer y añadir (docker/servidor/cuenta_bd.sh)
bash cuenta_bd.sh --para-migrar
docker compose run --rm --no-deps web python manage.py migrate --noinput
docker compose run --rm --no-deps web python manage.py prepara_grupos
bash cuenta_bd.sh

echo "== 4. Arranque"
docker compose up -d --remove-orphans --wait
# nginx lee los certificados internos solo al arrancar o al recargar (web, en cada conexión): se recarga siempre (la
# señal HUP, sin cortar nada), también si up no ha recreado el proxy y los suyos han cambiado
if ! docker compose kill -s HUP proxy >/dev/null 2>&1; then
  echo "   AVISO: no se ha podido recargar el proxy (docker compose kill -s HUP proxy)"
fi
docker image prune -f >/dev/null
docker compose ps --format '   {{.Service}}: {{.Status}}'
echo "Listo: https://localhost:9443"
