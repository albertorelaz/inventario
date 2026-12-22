#!/bin/bash
# Pone el inventario en las imágenes del .env: la clave de cifrado del .env (si falta), las contraseñas de las cuentas
# de la aplicación y del escáner en la base (si faltan), copia cifrada de la base, lo que necesita la copia que hace la
# web antes de sobrescribir (clave-copias/ y copias/), descarga (o las que ya están, cargadas con docker load),
# comprobación de su huella (comprueba_imagen.sh: si no es la del .env, no arranca), la base a la versión de PostgreSQL
# de su imagen si es otra (cambia_postgres.sh), sus índices rehechos y comprobados si su imagen cambia de libc o de ICU
# (rehace_indices.sh: de Debian a Alpine, por ejemplo), las cuentas en la base (cuenta_bd.sh: para migrar y, después,
# con el historial solo para añadir), migraciones, arranque y copia diaria. La primera vez pide la contraseña de las
# copias (clave_copias.sh).
# Trabaja en la carpeta en la que está: en una segunda instalación del mismo servidor, la suya (con su
# COMPOSE_PROJECT_NAME en el .env: ver env.ejemplo). Va con los demás ficheros de docker/servidor de su misma
# versión: al actualizar, se copian todos antes (docs/guia/instalar.md, «Actualizar»).
# Uso, en el servidor: sudo bash /srv/inventario/actualizar.sh [--lecturas-en-pausa]
#   --lecturas-en-pausa  lecturas (la lectura SNMP periódica) no vuelve a arrancar: para mirar antes lo que hará la
#                        primera ronda (lee_snmp --simular) o dejarla parada hasta que se diga. Al acabar dice cómo
#                        arrancarla. Sin la opción, la arranca (también si se había parado a mano)
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
# lo que no sea la opción (una errata), antes de tocar nada: sin ella, lecturas volvería a arrancar
EN_PAUSA=
for opcion in "$@"; do
  case "$opcion" in
    --lecturas-en-pausa) EN_PAUSA=si ;;
    *) echo "Uso: sudo bash $PWD/$(basename "$0") [--lecturas-en-pausa]"
       echo "«$opcion» no es una opción de actualizar.sh. No se ha cambiado nada."
       exit 1 ;;
  esac
done
# la copia de antes de actualizar va aquí, con el nombre de la carpeta: inventario_antes_actualizar_<fecha>.dump.gpg
# en /srv/inventario (las diarias, aparte: INVENTARIO_COPIAS_DIR de copia_bd.sh)
COPIAS=${COPIAS:-/root/backups}
CARPETA=$(basename "$PWD")
[ -f .env ] || { echo "Falta $PWD/.env: créalo a partir de env.ejemplo (README, «Instalar en un servidor»)"; exit 1; }
# lo que usa, de su misma versión: sin comprueba_imagen.sh no se sabría si las imágenes son las de su huella. Antes de
# tocar nada
FALTAN=''
for fichero in compose.yaml comprueba_imagen.sh clave_copias.sh copia_bd.sh cambia_postgres.sh rehace_indices.sh \
    cuenta_bd.sh; do
  [ -f "$fichero" ] || FALTAN="$FALTAN $fichero"
done
if [ -n "$FALTAN" ]; then
  echo "Falta en $PWD:$FALTAN. Copia aquí los ficheros de docker/servidor de la versión que instalas (todos menos el"
  echo ".env y certs/, que no están ahí): docs/guia/instalar.md, «Actualizar». No se ha cambiado nada."
  exit 1
fi
# gpg cifra las copias de la base en el propio servidor, fuera de los contenedores (clave_copias.sh y copia_bd.sh): sin
# él, la copia de antes de actualizar fallaría a medias. También antes de tocar nada
for orden in gpg gpg-agent; do
  if ! command -v "$orden" >/dev/null; then
    echo "Falta $orden en el servidor: apt-get install gnupg (sin internet, desde la réplica de paquetes interna)."
    echo "No se ha cambiado nada."
    exit 1
  fi
done
# el valor de una variable en un fichero como el .env: la última línea que la pone, sin espacios ni comillas a los lados
# (como lo lee docker compose)
valor_env() {
  local linea
  linea=$(grep -E "^[[:space:]]*(export[[:space:]]+)?$2[[:space:]]*=" "$1" | tail -1 || true)
  linea=${linea#*=}
  linea=${linea//$'\r'/}
  linea=${linea#"${linea%%[![:space:]]*}"}
  linea=${linea%"${linea##*[![:space:]]}"}
  if [[ "$linea" =~ ^\"(.*)\"$ || "$linea" =~ ^\'(.*)\'$ ]]; then linea=${BASH_REMATCH[1]}; fi
  printf '%s' "$linea"
}
# las contraseñas de las cuentas de la aplicación y del escáner en la base (abajo, en el paso 1), si ya las hay, tienen
# que valer para cuenta_bd.sh (paso 5): mejor decirlo antes de tocar nada
for variable in INVENTARIO_BD_CLAVE_APLICACION INVENTARIO_BD_CLAVE_ESCANER; do
  valor=$(valor_env .env "$variable")
  if [ -n "$valor" ] && ! [[ "$valor" =~ ^[0-9A-Za-z]{32,}$ ]]; then
    echo "$variable, en $PWD/.env, no vale: hacen falta al menos 32 letras o cifras. Deja la línea"
    echo "vacía y vuelve a lanzar actualizar.sh, que pone una nueva. No se ha cambiado nada."
    exit 1
  fi
done
if [ -n "$(valor_env .env INVENTARIO_BD_CLAVE_ESCANER)" ] \
   && [ "$(valor_env .env INVENTARIO_BD_CLAVE_ESCANER)" = "$(valor_env .env INVENTARIO_BD_CLAVE_APLICACION)" ]; then
  echo "INVENTARIO_BD_CLAVE_ESCANER, en $PWD/.env, es la misma que INVENTARIO_BD_CLAVE_APLICACION: el escáner entraría"
  echo "como la aplicación. Deja vacía su línea y vuelve a lanzar actualizar.sh, que pone una nueva. No se ha cambiado"
  echo "nada."
  exit 1
fi
# esta carpeta (el .env, la clave del certificado, las de las copias): solo root y su grupo, nadie más del servidor
chmod 750 .
# la clave del certificado la lee el grupo 101 (el del proxy, abajo): si en este servidor ese grupo tiene personas, la
# pueden leer ellas también
if miembros=$(getent group 101 | cut -d: -f4) && [ -n "$miembros" ]; then
  echo "AVISO: el grupo 101 de este servidor ($(getent group 101 | cut -d: -f1)) tiene miembros ($miembros): pueden leer"
  echo "       la clave del certificado (certs/). Sácalos de ese grupo."
fi

echo "== 1. Clave de cifrado de las credenciales SNMP (INVENTARIO_CLAVE_CIFRADO, en el .env)"
AVISO="Guarda una copia del .env fuera del servidor: la copia de la base no lleva esta clave; si se pierde, hay que \
volver a escribir las credenciales SNMP de los perfiles (el inventario no se pierde)"
LINEA='^[[:space:]]*(export[[:space:]]+)?INVENTARIO_CLAVE_CIFRADO[[:space:]]*='
VACIA="${LINEA}[[:space:]]*(\"\"|'')?[[:space:]]*\$"
# la que cuenta es la última; su valor, sin espacios ni comillas a los lados (como lo lee docker compose)
ultima=$(grep -E "$LINEA" .env | tail -1 || true)
valor=${ultima#*=}
valor=${valor//$'\r'/}
valor=${valor#"${valor%%[![:space:]]*}"}
valor=${valor%"${valor##*[![:space:]]}"}
if [[ "$valor" =~ ^\"(.*)\"$ || "$valor" =~ ^\'(.*)\'$ ]]; then valor=${BASH_REMATCH[1]}; fi
CLAVE_NUEVA=
if [ -z "$valor" ]; then
  # 64 cifras hexadecimales (32 bytes al azar); sin openssl, que no está en todas partes
  CLAVE_NUEVA=$(od -An -tx1 -N32 /dev/urandom | tr -d '[:space:]')
  [[ "$CLAVE_NUEVA" =~ ^[0-9a-f]{64}$ ]] || { echo "No se ha podido generar la clave"; exit 1; }
  # en un temporal que solo lee root (como el .env: 600) y que lo sustituye de una vez; el resto, igual
  ( umask 077
    if [ -n "$ultima" ]; then
      # la línea vacía (la de env.ejemplo), en su sitio. Línea a línea en bash, y no con sed: la clave iría en su línea
      # de órdenes, y ps la enseña (como en pon_clave_bd, abajo)
      while IFS= read -r l || [ -n "$l" ]; do
        if [[ "$l" =~ $VACIA ]]; then
          echo "INVENTARIO_CLAVE_CIFRADO=$CLAVE_NUEVA"
        else
          printf '%s\n' "$l"
        fi
      done < .env > .env.nuevo
    else
      { cat .env
        [ -z "$(tail -c1 .env)" ] || echo
        echo "# cifra las credenciales SNMP de los perfiles de acceso; la puso actualizar.sh el $(date '+%d/%m/%Y')"
        echo "INVENTARIO_CLAVE_CIFRADO=$CLAVE_NUEVA"; } > .env.nuevo
    fi
    if [ "$(grep -E "$LINEA" .env.nuevo | tail -1)" != "INVENTARIO_CLAVE_CIFRADO=$CLAVE_NUEVA" ]; then
      rm -f .env.nuevo
      echo "No se ha podido escribir la clave en el .env: no se ha cambiado nada"
      exit 1
    fi
    mv .env.nuevo .env )
  echo "   Generada y escrita en $PWD/.env."
  echo "   $AVISO."
elif [ ${#valor} -lt 32 ]; then
  # cambiarla dejaría sin leer las credenciales que se guardaron con ella
  echo "   AVISO: tiene ${#valor} caracteres y hacen falta al menos 32 (mientras, no se pueden guardar perfiles de"
  echo "   acceso). No se cambia sola: con otra clave no se leerían las credenciales SNMP guardadas con esta. Si no"
  echo "   hay ninguna, deja vacía la línea en el .env y vuelve a lanzar actualizar.sh, que pondrá una nueva."
else
  echo "   ya está en el .env: se deja"
fi
# Las contraseñas de las cuentas con las que entran en la base la aplicación («aplicacion») y el descubrimiento
# («escaner»), sin superusuario: las crea cuenta_bd.sh en el paso 5. compose.yaml no arranca nada sin ellas, así que
# van antes de cualquier docker compose. Si falta o está vacía, una nueva, como la de arriba. No hace falta guardarlas:
# cuenta_bd.sh se la pone a su cuenta cada vez, así que, si se pierde, basta con dejar la línea vacía
pon_clave_bd() {
  local variable=$1 cuenta=$2 valor linea vacia
  echo "   Contraseña de la cuenta $cuenta en la base ($variable, en el .env)"
  if [ -n "$(valor_env .env "$variable")" ]; then
    echo "   ya está en el .env: se deja"
    return
  fi
  valor=$(od -An -tx1 -N32 /dev/urandom | tr -d '[:space:]')
  [[ "$valor" =~ ^[0-9a-f]{64}$ ]] || { echo "No se ha podido generar la contraseña de la base"; exit 1; }
  linea="^[[:space:]]*(export[[:space:]]+)?${variable}[[:space:]]*="
  ( umask 077
    if grep -qE "$linea" .env; then
      # la línea vacía (la de env.ejemplo), en su sitio. Línea a línea en bash, y no con sed: la contraseña iría en su
      # línea de órdenes, y ps la enseña
      vacia="${linea}[[:space:]]*(\"\"|'')?[[:space:]]*\$"
      while IFS= read -r l || [ -n "$l" ]; do
        if [[ "$l" =~ $vacia ]]; then
          echo "$variable=$valor"
        else
          printf '%s\n' "$l"
        fi
      done < .env > .env.nuevo
    else
      { cat .env
        [ -z "$(tail -c1 .env)" ] || echo
        echo "# la de la cuenta $3 en la base (cuenta_bd.sh); la puso actualizar.sh el $(date +%d/%m/%Y)"
        echo "$variable=$valor"; } > .env.nuevo
    fi
    if [ "$(valor_env .env.nuevo "$variable")" != "$valor" ]; then
      rm -f .env.nuevo
      echo "No se ha podido escribir la contraseña de la base en el .env: no se ha cambiado"
      exit 1
    fi
    mv .env.nuevo .env )
  echo "   Generada y escrita en $PWD/.env."
}
pon_clave_bd INVENTARIO_BD_CLAVE_APLICACION 'de la aplicación' 'de la aplicación'
pon_clave_bd INVENTARIO_BD_CLAVE_ESCANER 'del escáner (escaner)' 'del escáner (escaner)'

echo "== 2. Copia cifrada de la base antes de tocar nada"
bash clave_copias.sh
# Hay base si está su contenedor (el del servicio db), en marcha o parado (docker compose stop, o se ha caído): parado,
# se arranca, como hace cambia_postgres.sh, y se queda en marcha, como si no se hubiera parado. Sin contenedor (docker
# compose down) sus datos siguen en su volumen, pero no se sabe con qué imagen ni con qué compose.yaml leerlos (los de
# ahora pueden ser ya de otra versión de PostgreSQL): sin la copia no se sigue, y se dice cómo arrancarla como estaba.
# Solo sin contenedor ni volumen es la primera instalación
HAY_BASE=si
if ! docker compose ps --status running db | grep -q db; then
  # el nombre de esta instalación, el de sus contenedores y volúmenes (COMPOSE_PROJECT_NAME del .env, o «inventario»)
  PROYECTO=$(docker compose config | sed -n 's/^name: //p')
  if [ -z "$PROYECTO" ]; then
    echo "No se sabe el nombre de esta instalación (docker compose config), ni si tiene base. No se ha tocado la base."
    exit 1
  fi
  PARADA=$(docker ps -aq --filter "label=com.docker.compose.project=$PROYECTO" \
             --filter label=com.docker.compose.service=db --filter label=com.docker.compose.oneoff=False | head -1)
  if [ -n "$PARADA" ]; then
    echo "   la base está parada: se arranca para la copia"
    LISTA=
    if docker start "$PARADA" >/dev/null; then
      for _ in $(seq 60); do
        if docker exec "$PARADA" pg_isready -q -U inventario -d inventario; then LISTA=si; break; fi
        sleep 1
      done
    fi
    if [ -z "$LISTA" ]; then
      echo "No se ha podido arrancar la base para hacer la copia de antes de actualizar: mira por qué (docker compose"
      echo "logs db) y vuelve a lanzar actualizar.sh. No se ha tocado la base."
      exit 1
    fi
  else
    # el de ahora (postgres) y el de antes de PostgreSQL 18 (datos), como en cambia_postgres.sh
    POSTGRES=$(docker volume ls -q --filter "label=com.docker.compose.project=$PROYECTO" \
                 --filter label=com.docker.compose.volume=postgres)
    DATOS=$(docker volume ls -q --filter "label=com.docker.compose.project=$PROYECTO" \
              --filter label=com.docker.compose.volume=datos)
    if [ -n "$POSTGRES$DATOS" ]; then
      # arrancada con otra configuración (la imagen de otra versión de PostgreSQL o, una de antes de la 18, con este
      # compose.yaml, que no monta su volumen donde ella guarda los datos), la base arranca vacía: la copia y lo demás
      # serían de esa base vacía, y los datos de verdad se quedarían en su volumen sin que nadie los vea
      echo "La base no tiene contenedor (docker compose down), pero sus datos siguen en su volumen" \
           "(${POSTGRES}${POSTGRES:+${DATOS:+, }}${DATOS}): sin él no se puede hacer la copia de antes de actualizar."
      echo "Arráncala como estaba y vuelve a lanzar actualizar.sh, que la pasará a la nueva si es otra:"
      if [ -n "$DATOS" ]; then
        echo "- Si era PostgreSQL 17 o anterior (el volumen $DATOS), con los ficheros de docker/servidor de antes (su"
        echo "  compose.yaml) y la INVENTARIO_BD_IMAGEN del .env de antes: docker compose up -d db. Con el compose.yaml"
        echo "  de ahora arrancaría una base vacía."
      fi
      if [ -n "$POSTGRES" ]; then
        echo "- Si era PostgreSQL 18 o posterior (el volumen $POSTGRES), con la INVENTARIO_BD_IMAGEN del .env de antes:"
        echo "  docker compose up -d db. Con la imagen de otra versión arrancaría una base vacía."
      fi
      echo "Antes de volver a lanzarlo, mira que tiene tus datos: docker compose exec db psql -U inventario -d"
      echo "inventario -tAc 'select count(*) from maquinas_maquina' tiene que dar tus máquinas, no 0 ni un error."
      echo "No se ha tocado la base."
      exit 1
    fi
    HAY_BASE=
    echo "   (no hay base todavía: primera instalación)"
  fi
fi
if [ -n "$HAY_BASE" ]; then
  [ -d "$COPIAS" ] || (umask 077 && mkdir -p "$COPIAS")
  bash copia_bd.sh "$COPIAS/${CARPETA}_antes_actualizar_$(date +%Y%m%d_%H%M%S).dump.gpg"
fi

echo "== 3. Lo que usan los contenedores, que no son root (esta carpeta solo la ven root y docker)"
# el certificado lo lee el proxy (grupo 101)
chgrp 101 certs certs/*.key
chmod 750 certs
chmod 640 certs/*.key
# la carpeta de la copia que hacen web y tareas antes de sobrescribir el inventario con un Excel: es suya (el usuario
# 10001 de la imagen) y nadie más la ve. La clave pública con la que la cifra ya la ha dejado clave_copias.sh en
# clave-copias/
mkdir -p copias
chown 10001 copias
chmod 700 copias

echo "== 4. Imágenes nuevas, comprobadas con su huella (comprueba_imagen.sh)"
# la de la base, la de la aplicación y la del proxy (las que arranca docker compose): si ya está la de la huella del
# .env (descargada antes o cargada con docker load), no se descarga; si no, se descarga (por su huella si va con
# @sha256:…). Se apunta la que tenía su nombre para devolvérselo si no se sigue; si no había ninguna, a la descargada
# se le quita el nombre. Así docker compose up no arranca una sin comprobar
declare -A ANTES=()
devuelve_los_nombres() {
  local imagen
  for imagen in "${!ANTES[@]}"; do
    # con @sha256:… no hace falta: el nombre es siempre el de esa imagen
    [[ "$imagen" != *@* ]] || continue
    if [ -n "${ANTES[$imagen]}" ]; then
      docker tag "${ANTES[$imagen]}" "$imagen"
    elif docker image inspect "$imagen" >/dev/null 2>&1; then
      if docker image rm "$imagen" >/dev/null; then
        echo "   $imagen: no había otra con ese nombre; a la descargada se le quita (docker image rm)"
      fi
    fi
  done
}
for servicio in db web proxy; do
  if bash comprueba_imagen.sh --ya-esta "$servicio"; then
    echo "   $servicio: ya está la imagen de su huella"
    continue
  fi
  imagen=$(bash comprueba_imagen.sh --imagen "$servicio")
  [ -z "$imagen" ] || ANTES[$imagen]=$(docker image inspect --format '{{.Id}}' "$imagen" 2>/dev/null || true)
  docker compose pull "$servicio" && continue
  if [ "$servicio" = db ] && [ -n "${ANTES[$imagen]:-}" ]; then
    # sin internet (un servidor sin salida: docs/guia/huella-de-las-imagenes.md), la de la base que ya está: si el
    # .env trae su id, se compara abajo como las otras
    echo "   AVISO: no se ha podido descargar la imagen de la base ($imagen): se queda la que ya está"
    continue
  fi
  devuelve_los_nombres
  echo "No se ha podido descargar $imagen. Sin internet, cárgala con docker load; si ya está cargada, mira su id en"
  echo "el .env (bash comprueba_imagen.sh). Ver docs/guia/huella-de-las-imagenes.md. Los contenedores siguen como"
  echo "estaban."
  exit 1
done
# no se arranca nada (ni se pasan las migraciones, que van en la imagen nueva) con una imagen que no es la de su huella
comprobacion=0
bash comprueba_imagen.sh --para-arrancar || comprobacion=$?
if [ "$comprobacion" = 3 ]; then
  echo "   Sigue sin comprobar las que no tienen huella en el .env (arriba, AVISO). Para que sin huella no arranque:"
  echo "   INVENTARIO_HUELLA_OBLIGATORIA=si"
elif [ "$comprobacion" != 0 ]; then
  devuelve_los_nombres
  echo "No se arranca: las imágenes no son las de la huella del .env. Los contenedores siguen como estaban, con las de"
  echo "antes. Mira la huella de la versión (docs/guia/huella-de-las-imagenes.md) y vuelve a lanzar actualizar.sh. Con"
  echo "la clave de la firma (firma-imagenes.pub), copia aquí también el imagenes.sha256 y el imagenes.sha256.sig de la"
  echo "versión del .env."
  exit 1
fi

echo "== 4b. Certificados entre el proxy y la aplicación (certs-internos/)"
# Del proxy a la web va cifrado (TLS 1.3) y la web solo atiende al proxy, con certificados de una autoridad propia de
# esta instalación: los hace la primera vez, y después solo lo que falta o caduca en menos de 60 días, manage.py
# certificados_internos con la imagen de la aplicación ya comprobada (en el servidor no hace falta nada más). Como root
# dentro del contenedor y con los permisos justos para dejar cada clave a nombre de quien la usa: la de web, del
# usuario 10001; la del proxy, del grupo 101; la de la autoridad, solo de root, y no la monta ningún contenedor. Sin
# red ni más carpetas que esa, y con docker run, no docker compose run: este crearía ya el volumen de la base, y en la
# primera instalación cambia_postgres.sh (paso 5) lo tomaría por los datos de una base sin su contenedor. La clave de
# Django, una cualquiera: la orden no firma nada (como collectstatic en el Dockerfile). Aún no recrea nada ni toca la
# base: si falla, para aquí, y la próxima vez rehace lo que haya quedado a medias
mkdir -p certs-internos
chmod 700 certs-internos
IMAGEN_WEB=$(bash comprueba_imagen.sh --imagen web)
if ! INTERNOS=$(docker run --rm --network none --read-only --user 0 --cap-drop ALL --cap-add CHOWN \
                  --cap-add DAC_OVERRIDE --cap-add FOWNER --security-opt no-new-privileges \
                  -e INVENTARIO_SECRET_KEY=solo-para-los-certificados -v "$PWD/certs-internos:/genera" \
                  "$IMAGEN_WEB" python manage.py certificados_internos /genera); then
  echo "No se han podido hacer los certificados de certs-internos/ (¿la imagen de la aplicación del .env es de esta"
  echo "versión?). No se ha recreado ningún contenedor ni se ha tocado la base: arregla lo que dice arriba y vuelve a"
  echo "lanzar actualizar.sh, que rehace lo que haya quedado a medias."
  exit 1
fi
echo "$INTERNOS"
# nginx lee los certificados internos solo al arrancar o al recargar (la señal HUP: sin cortar ninguna conexión); web,
# en cada conexión. Si los del proxy son nuevos (también con otra autoridad), el proxy que está en marcha los lee ya:
# con otra autoridad, hasta recargarlo, ni él se fiaría de web ni web de él, y el paso 5 tiene la aplicación en marcha.
# Si es uno de antes, sin TLS hacia web, vuelve a leer lo suyo; si no hay proxy (la primera vez), no hace nada
recarga_proxy() {
  if ! docker compose kill -s HUP proxy >/dev/null 2>&1; then
    echo "   AVISO: no se ha podido recargar el proxy (docker compose kill -s HUP proxy): mira docker compose ps"
  fi
}
if grep -q '^   proxy: nuevo' <<<"$INTERNOS"; then
  recarga_proxy
fi

echo "== 5. Base de datos al día"
# si la imagen de la base trae otra versión de PostgreSQL (o los datos están en el volumen de antes), se pasan a la
# nueva, comprobando cada tabla, y la de antes se queda como estaba (para volver atrás). Si no puede, no sigue: todo
# sigue como estaba, con la base de antes
bash cambia_postgres.sh
# si los índices de la base no son de la libc y el ICU de su imagen (de la de Debian a la de Alpine, o al volver; o
# una vuelta anterior que no acabó), los datos sirven pero sus índices no: con una copia antes, los rehace con ella y
# los comprueba con amcheck, con lo que escribe en la base parado. Si no puede, vuelve a la imagen de antes y no sigue
bash rehace_indices.sh --si-cambia
# desde aquí, lo que escribe en la base puede estar parado (rehace_indices.sh lo para y lo arranca el paso 6): si algo
# falla antes, se dice, para no dejar la aplicación parada sin saberlo
trap 'echo "La actualización no ha acabado y la web y lo que escribe en la base pueden estar parados (docker compose
ps). Corrige lo que dice arriba y vuelve a lanzar actualizar.sh (los índices ya hechos no se rehacen), o vuelve atrás
(docs/guia/instalar.md, «Volver atrás»). Si ha fallado al migrar, el historial sigue a nombre de la aplicación hasta
que acabe bien (o hasta bash cuenta_bd.sh)."' ERR
# la cola de las importaciones y la lectura SNMP periódica, paradas antes de migrar: no escriben nada con el código de
# antes y la base de después. Lo que estuviera en marcha en tareas queda «Interrumpida», sin nada guardado (una revisión
# vuelve sola a la cola al arrancar); una lectura SNMP a medias se queda con lo que ya había guardado de cada equipo y
# la siguiente los vuelve a leer todos. Las dos vuelven a arrancar en el paso 6
docker compose stop tareas lecturas
docker compose up -d --wait db
# las cuentas de la aplicación y del escáner en la base, sin superusuario y con la contraseña del .env (cuenta_bd.sh):
# las migraciones van ya con la de la aplicación, que para migrar tiene todo, también el historial (--para-migrar), y
# al acabar le da al escáner lo suyo. Después, el historial vuelve a historial: la aplicación y el escáner solo lo leen
# y le añaden. Lo que está en marcha (la web) sigue con la configuración de antes hasta el paso 6
bash cuenta_bd.sh --para-migrar
docker compose run --rm --no-deps web python manage.py migrate --noinput
docker compose run --rm --no-deps web python manage.py prepara_grupos
bash cuenta_bd.sh

echo "== 6. Arranque"
# con --lecturas-en-pausa, todos menos lecturas. Su contenedor (parado en el paso 5, con la imagen de antes) se quita:
# un docker compose start lo arrancaría con el código de antes y la base de después; docker compose up -d lecturas lo
# crea con la de ahora
SIN_LECTURAS=()
if [ -n "$EN_PAUSA" ]; then
  SERVICIOS=$(docker compose config --services)
  if grep -qx lecturas <<<"$SERVICIOS"; then
    docker compose rm -sf lecturas
    mapfile -t SIN_LECTURAS < <(grep -vx lecturas <<<"$SERVICIOS")
  else
    EN_PAUSA=
    echo "   (--lecturas-en-pausa: lecturas no va en COMPOSE_PROFILES, así que no hay lectura SNMP periódica que parar)"
  fi
fi
docker compose up -d --remove-orphans "${SIN_LECTURAS[@]}"
trap - ERR
# el proxy vuelve a leer los certificados internos (paso 4b) siempre, aunque esta vez no hayan cambiado: up no recrea
# un proxy que no cambia, y si otra vez se cortó entre que se hicieron y se recargó, aún tendría los de antes
recarga_proxy
# up no para el contenedor de un perfil que se ha quitado de COMPOSE_PROFILES (y --remove-orphans tampoco: el
# servicio sigue en compose.yaml); config --services solo lista los activos, y rm -sf lo quita por su nombre
ACTIVOS=$(docker compose config --services)
for servicio in descubrimiento lecturas redireccion; do      # los servicios con profiles: en compose.yaml
  if ! grep -qx "$servicio" <<<"$ACTIVOS"; then
    docker compose rm -sf "$servicio"
  fi
done
docker image prune -f >/dev/null
docker compose ps
# con el bastionado (su compose.override.yaml), un servicio que no está en el override (uno nuevo de esta versión, como
# lecturas) se queda sin topes y en la red «default», en la que no está la base: el override es de antes
if [ -f compose.override.yaml ]; then
  for servicio in $ACTIVOS; do
    if ! grep -q "^  $servicio:" compose.override.yaml; then
      echo "   AVISO: $servicio no está en compose.override.yaml (el del bastionado, de antes de ese servicio): sin"
      echo "   topes y sin llegar a la base. Vuelve a generarlo: sudo bash $PWD/bastionado/aplica_bastionado.sh"
      echo "   --solo compose,cortafuegos --aplicar (y --confirmar desde una sesión SSH nueva; docs/bastionado.md)"
    fi
  done
fi

echo "== 7. Copia diaria (inventario-copia.timer)"
# el servicio lanza el copia_bd.sh de /srv/inventario y deja las copias con el nombre de esa: en otra carpeta no vale
DIARIA=$(sed -n 's|^ExecStart=/bin/bash \(/.*\)/copia_bd\.sh$|\1|p' inventario-copia.service 2>/dev/null || true)
DIARIA=${DIARIA:-/srv/inventario}
if [ "$PWD" != "$(realpath -m "$DIARIA")" ]; then
  echo "   (solo en $DIARIA: esta carpeta no tiene copia diaria)"
elif ! systemctl is-active --quiet inventario-copia.timer; then
  cp inventario-copia.service inventario-copia.timer /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable --now inventario-copia.timer
fi

if [ -n "$CLAVE_NUEVA" ]; then
  echo
  echo "La clave de cifrado de las credenciales SNMP es nueva. $AVISO."
fi
if [ -n "$EN_PAUSA" ]; then
  echo
  echo "lecturas, en pausa (--lecturas-en-pausa): la lectura SNMP periódica no lee nada hasta que la arranques (o hasta"
  echo "otro docker compose up -d, como el de actualizar.sh sin la opción). Lo que hará la primera ronda, sin guardar"
  echo "nada (docs/guia/snmp.md, «Lo que no está en el catálogo»):"
  echo "   sudo bash -c 'cd $PWD && docker compose exec web python manage.py lee_snmp --simular'"
  echo "Para que vuelva a leer:"
  echo "   sudo bash -c 'cd $PWD && docker compose up -d lecturas'"
fi
