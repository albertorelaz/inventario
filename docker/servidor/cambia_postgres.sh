#!/bin/bash
# Pasa la base a la versión de PostgreSQL de la imagen de la base (la del .env) cuando hace falta, sin perder nada: la
# de antes se queda como estaba, para volver atrás. Lo lanza actualizar.sh (paso 5, antes de arrancar la base con la
# configuración nueva) y docker/local/arrancar.sh, en la carpeta de la instalación (la de compose.yaml y el .env).
# Hace falta si la base en marcha es de otra versión (PostgreSQL 17 → 19) o tiene sus datos en el sitio de antes (el
# volumen «datos» en /var/lib/postgresql/data, el de las imágenes hasta la 17). Desde la 18, las imágenes los guardan
# en /var/lib/postgresql/<versión>/docker: compose.yaml monta el volumen «postgres» en /var/lib/postgresql, y la
# versión siguiente puede estar en el mismo volumen junto a la de antes. Si no hace falta, no hace nada ni para nada.
# Cómo: para lo que escribe en la base (web, tareas, lecturas y descubrimiento, los que estén en marcha; el proxy sigue)
# y arranca la base nueva aparte, con docker compose run: otro contenedor del servicio db, con la imagen y el volumen de
# la configuración nueva (sin red), sin tocar el que está en marcha. Le pasa la de antes con pg_dump | pg_restore (sin
# nada en el disco, ni en claro ni a medias; en una sola transacción: entera o nada), comprueba que cada tabla tiene las
# mismas filas que antes y la para. Después actualizar.sh arranca la base con la configuración nueva, que ya tiene los
# datos, y lo demás. Si algo falla, quita lo que haya empezado de la base nueva, vuelve a arrancar lo que había parado y
# sale con 1: todo sigue como estaba, con la base de antes. La de antes no se borra: al acabar dice cómo borrarla cuando
# ya no haga falta para volver atrás (docs/guia/instalar.md, «Volver atrás»).
# Sin el contenedor de la base de antes (la primera instalación, o quitado con docker compose down) no hay nada que
# leer: si sus datos no son ya de esta versión, no sigue (la base arrancaría vacía).
# Uso, como root: bash cambia_postgres.sh
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
USUARIO=inventario
BASE=inventario
# las consultas de abajo, como superusuario, solo con lo de PostgreSQL (search_path): la aplicación es la dueña de la
# base y de public, y podría dejar ahí una función o un operador con el nombre de uno de PostgreSQL para que el
# superusuario lo ejecutara sin saberlo
SOLO_POSTGRES=(-e 'PGOPTIONS=-c search_path=pg_catalog,pg_temp')
# cada tabla de la aplicación con sus filas, una por línea: lo mismo en las dos bases
CUENTA="select c.relname || ' ' || (xpath('/row/n/text()', query_to_xml(format('select count(*) as n from public.%I', \
c.relname), false, true, '')))[1]::text from pg_class c join pg_namespace n on n.oid = c.relnamespace \
where n.nspname = 'public' and c.relkind in ('r', 'p') order by c.relname"
TABLAS="select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace \
where n.nspname = 'public' and c.relkind in ('r', 'p')"
# el volumen montado en una carpeta de un contenedor (nada si no lo tiene)
montado() {
  docker inspect --format "{{range .Mounts}}{{if eq .Destination \"$2\"}}{{.Name}}{{end}}{{end}}" "$1"
}
# el volumen de esta instalación con ese nombre en compose.yaml, si existe: «postgres», el de ahora, o «datos», el de
# las imágenes hasta la 17
volumen() {
  docker volume ls -q --filter "label=com.docker.compose.project=$PROYECTO" \
    --filter "label=com.docker.compose.volume=$1"
}
# si un volumen tiene la carpeta de una versión (la de sus datos, desde la 18)
tiene_version() {
  docker run --rm -v "$1:/v:ro" --entrypoint ls "$IMAGEN" -d "/v/$2" >/dev/null 2>&1
}
# cuándo se usó por última vez la base de una carpeta de un volumen (su pg_control, que se escribe en cada checkpoint
# y al pararla), en segundos; 0 si no tiene
usada() {
  docker run --rm -v "$1:/v:ro" --entrypoint stat "$IMAGEN" -c %Y "/v/$2/global/pg_control" 2>/dev/null || echo 0
}

echo "   Versión de PostgreSQL de la base"
IMAGEN=$(bash comprueba_imagen.sh --imagen db)
NUEVA=$(docker run --rm --entrypoint postgres "$IMAGEN" --version \
  | sed -nE 's/^postgres \(PostgreSQL\) ([0-9]+).*/\1/p')
if ! [[ "$NUEVA" =~ ^[0-9]+$ ]]; then
  echo "No se sabe qué versión de PostgreSQL lleva la imagen de la base ($IMAGEN). No se ha cambiado nada."
  exit 1
fi
# con las de antes de la 18, el volumen en /var/lib/postgresql no vale: su VOLUME (/var/lib/postgresql/data) monta otro
# volumen, anónimo, encima, y los datos irían a él
if [ "$NUEVA" -lt 18 ]; then
  echo "La imagen de la base ($IMAGEN) es PostgreSQL $NUEVA, y este compose.yaml necesita la 18 o una más nueva."
  echo "Pon en INVENTARIO_BD_IMAGEN la de esta versión (docs/guia/huella-de-las-imagenes.md). No se ha cambiado nada."
  exit 1
fi
# el nombre de esta instalación, el de sus contenedores y volúmenes (COMPOSE_PROJECT_NAME del .env, o «inventario»)
PROYECTO=$(docker compose config | sed -n 's/^name: //p')
if [ -z "$PROYECTO" ]; then
  echo "No se sabe el nombre de esta instalación (docker compose config). No se ha cambiado nada."
  exit 1
fi
# el contenedor de la base (el del servicio db, no uno de docker compose run, como el de la base nueva de abajo)
DE_LA_BASE=(--filter "label=com.docker.compose.project=$PROYECTO" --filter label=com.docker.compose.service=db
            --filter label=com.docker.compose.oneoff=False)
ANTES=$(docker ps -q "${DE_LA_BASE[@]}")
if [ -z "$ANTES" ]; then
  # sin base en marcha: si hay un contenedor de la base parado, el de antes, se arranca para leerla
  ANTES=$(docker ps -aq "${DE_LA_BASE[@]}")
  if [ -n "$ANTES" ]; then
    docker start "$ANTES" >/dev/null
    for _ in $(seq 60); do
      docker exec "$ANTES" pg_isready -q -U "$USUARIO" -d "$BASE" && break
      sleep 1
    done
  fi
fi
if [ -z "$ANTES" ]; then
  # sin contenedor de la base: la primera instalación, o se ha quitado (docker compose down) y los datos siguen en su
  # volumen. Si no son de esta versión, sin él no se leen, y con esta configuración la base arrancaría vacía
  DATOS=$(volumen datos)
  POSTGRES=$(volumen postgres)
  if [ -z "$DATOS$POSTGRES" ]; then
    echo "   no hay base todavía (primera instalación): será PostgreSQL $NUEVA"
    exit 0
  fi
  if [ -n "$POSTGRES" ] && tiene_version "$POSTGRES" "$NUEVA"; then
    # ya pasada (la de antes, si sigue, es para volver atrás). Pero si una de antes se ha usado después (se volvió
    # atrás y se siguió con ella), lo de la nueva es de antes de eso: la buena es la que se usó la última
    AHORA=$(usada "$POSTGRES" "$NUEVA/docker")
    OTRAS=()
    if [ -n "$DATOS" ]; then OTRAS+=("$DATOS:"); fi
    mapfile -t CARPETAS < <(docker run --rm -v "$POSTGRES:/v:ro" --entrypoint ls "$IMAGEN" /v)
    for carpeta in "${CARPETAS[@]}"; do
      if [ "$carpeta" != "$NUEVA" ]; then OTRAS+=("$POSTGRES:$carpeta/docker"); fi
    done
    for otra in "${OTRAS[@]}"; do
      if [ "$(usada "${otra%%:*}" "${otra#*:}")" -gt "$AHORA" ]; then
        echo "La base de antes (volumen ${otra%%:*}) se ha usado después de pasarla a PostgreSQL $NUEVA"
        echo "(¿se volvió atrás?), y no está su contenedor (¿docker compose down?): con esta configuración arrancaría"
        echo "la de PostgreSQL $NUEVA, sin lo de después. Arranca la de antes con su configuración (el compose.yaml y"
        echo "la imagen de la base de antes: docker compose up -d db), quita la carpeta $NUEVA/ del volumen $POSTGRES"
        echo "(docker run --rm -v $POSTGRES:/v --entrypoint rm $IMAGEN -rf /v/$NUEVA) y vuelve a lanzarlo con la de"
        echo "ahora. No se ha cambiado nada."
        exit 1
      fi
    done
    echo "   ya es PostgreSQL $NUEVA: nada que pasar"
    exit 0
  fi
  echo "Hay datos de una base de antes (volumen ${POSTGRES:-$DATOS}) y no su contenedor (¿docker compose down?): con"
  echo "esta configuración, la base arrancaría vacía. Arráncala con la de antes (el compose.yaml y la imagen de la base"
  echo "de antes: docker compose up -d db) y vuelve a lanzarlo con la de ahora. No se ha cambiado nada."
  exit 1
fi
VIEJA=$(docker exec "$ANTES" psql -U "$USUARIO" -d "$BASE" -tAc 'show server_version_num' || true)
if ! [[ "$VIEJA" =~ ^[0-9]+$ ]]; then
  echo "No se puede leer la versión de la base en marcha. No se ha cambiado nada."
  exit 1
fi
VIEJA=$((VIEJA / 10000))
VIEJO=$(montado "$ANTES" /var/lib/postgresql/data)
if [ "$VIEJA" = "$NUEVA" ] && [ -z "$VIEJO" ]; then
  echo "   ya es PostgreSQL $NUEVA: nada que pasar"
  exit 0
fi
if [ "$VIEJA" = "$NUEVA" ]; then
  echo "   PostgreSQL $VIEJA, con los datos en el volumen de antes: se pasan al de ahora"
else
  echo "   PostgreSQL $VIEJA → $NUEVA: se pasan los datos a la base nueva"
fi

PARADOS=()
COPIA=$(basename "$PWD")-postgres-$NUEVA-$$
VOLUMEN=
CREADA=
falla() {
  echo "$1"
  # de la base nueva, solo lo que ha empezado esta vuelta: su contenedor (con -v, también un volumen anónimo que se
  # haya creado con él, nunca uno con nombre) y el volumen entero si lo ha creado, o su carpeta
  if [ -n "$CREADA" ]; then
    docker rm -fv "$COPIA" >/dev/null 2>&1 || true
  fi
  if [ "$CREADA" = volumen ]; then
    VOLUMEN=$(volumen postgres || true)
    if [ -n "$VOLUMEN" ]; then
      docker volume rm "$VOLUMEN" >/dev/null || echo "   No se ha podido quitar el volumen $VOLUMEN: bórralo a mano."
    fi
  elif [ "$CREADA" = carpeta ]; then
    docker run --rm -v "$VOLUMEN:/v" --entrypoint rm "$IMAGEN" -rf "/v/$NUEVA" \
      || echo "   No se ha podido quitar $NUEVA/ del volumen $VOLUMEN: bórrala a mano."
  fi
  if [ ${#PARADOS[@]} -gt 0 ]; then
    docker compose start "${PARADOS[@]}" || true
    echo "La base sigue como estaba (PostgreSQL $VIEJA), con lo que estaba en marcha otra vez. No se ha cambiado nada."
  else
    echo "La base sigue como estaba (PostgreSQL $VIEJA). No se ha cambiado nada."
  fi
  exit 1
}
# el volumen de la base nueva, si ya existe (si no, lo crea docker compose run): si ya tiene la carpeta de esta versión
# (de un intento anterior que no acabó), no se le pasa nada encima
YA_ESTABA=$(volumen postgres)
if [ -n "$YA_ESTABA" ] && tiene_version "$YA_ESTABA" "$NUEVA"; then
  falla "El volumen $YA_ESTABA ya tiene una carpeta $NUEVA/ (¿de un intento anterior?): no se le pasa nada encima. Mira
qué tiene; si sobra, bórrala (solo esa carpeta: docker run --rm -v $YA_ESTABA:/v --entrypoint rm $IMAGEN -rf /v/$NUEVA)
y vuelve a lanzarlo."
fi
# lo que escribe en la base, parado (lo arranca actualizar.sh al acabar; si algo falla, se vuelve a arrancar aquí)
mapfile -t PARADOS < <(docker compose ps --services --status running | grep -vxE 'db|proxy|redireccion' || true)
if [ ${#PARADOS[@]} -gt 0 ]; then
  docker compose stop "${PARADOS[@]}"
fi
if [ -n "$YA_ESTABA" ]; then CREADA=carpeta; VOLUMEN=$YA_ESTABA; else CREADA=volumen; fi
# la base nueva, sin red: no le hace falta (los datos le llegan por docker exec), nadie se conecta a ella a medias y no
# choca con la IP fija que el bastionado le da a la base. Con la configuración que lee docker compose aquí (los ficheros
# de COMPOSE_FILE, del entorno o del .env; si no, compose.yaml y compose.override.yaml, si está) y uno más que le quita
# la red
SIN_RED=$(mktemp)
trap 'rm -f "$SIN_RED"' EXIT
printf 'services:\n  db:\n    network_mode: none\n    networks: !reset {}\n    ports: !reset []\n' > "$SIN_RED"
FICHEROS=${COMPOSE_FILE:-}
if [ -z "$FICHEROS" ] && [ -f .env ]; then
  FICHEROS=$(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?COMPOSE_FILE[[:space:]]*=[[:space:]]*//p' .env | tail -1 \
    | tr -d "\"'\r")
fi
if [ -z "$FICHEROS" ]; then
  FICHEROS=compose.yaml
  if [ -f compose.override.yaml ]; then FICHEROS+=:compose.override.yaml; fi
fi
COMPOSE_FILE="$FICHEROS:$SIN_RED" docker compose run -d --no-deps --name "$COPIA" db >/dev/null \
  || falla "No arranca la base nueva."
VOLUMEN=$(montado "$COPIA" /var/lib/postgresql)
[ -n "$VOLUMEN" ] || falla "La base nueva no tiene su volumen en /var/lib/postgresql: ¿es el compose.yaml de antes?"
# hasta que está lista por TCP: mientras se crea, PostgreSQL arranca un rato solo en el socket (initdb y su servidor de
# un momento), y lo que se le pasara entonces se perdería al pararlo
LISTA=
for _ in $(seq 180); do
  [ "$(docker inspect --format '{{.State.Running}}' "$COPIA" 2>/dev/null || true)" = true ] || break
  if docker exec "$COPIA" pg_isready -q -h 127.0.0.1 -U "$USUARIO" -d "$BASE"; then
    LISTA=si
    break
  fi
  sleep 1
done
[ -n "$LISTA" ] \
  || falla "La base nueva no ha llegado a estar lista: $(docker logs --tail 5 "$COPIA" 2>&1 | tr '\n' ' ')"
[ "$(docker exec "${SOLO_POSTGRES[@]}" "$COPIA" psql -U "$USUARIO" -d "$BASE" -tAc "$TABLAS")" = 0 ] \
  || falla "La base nueva no está vacía: no se le pasa nada encima."

echo "   Pasando los datos (pg_dump | pg_restore, en una sola transacción)"
# Los carga la cuenta de la aplicación (--role=aplicacion), no el superusuario: lo que se ejecuta al cargarlos (las
# comprobaciones de las tablas, los índices) es de la aplicación, y así no se ejecuta como superusuario. La base nueva
# solo tiene a «inventario»: las cuentas se crean aquí, sin entrar (cuenta_bd.sh, que actualizar.sh lanza después, les
# pone la contraseña), la de la aplicación dueña de la base. Sin los dueños de la copia (--no-owner): todo queda a su
# nombre, también el historial (cuenta_bd.sh lo devuelve a historial). Los permisos de la copia (los del escáner, lo
# que la aplicación puede hacer con el historial) sí van: por eso hacen falta las otras dos
docker exec "${SOLO_POSTGRES[@]}" "$COPIA" psql -U "$USUARIO" -d "$BASE" -X -q -v ON_ERROR_STOP=1 \
  -c "DO \$\$ DECLARE cuenta text; BEGIN FOREACH cuenta IN ARRAY ARRAY['aplicacion', 'escaner', 'historial'] LOOP \
IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = cuenta) THEN EXECUTE format('CREATE ROLE %I NOLOGIN', cuenta); \
END IF; END LOOP; END \$\$; ALTER DATABASE $BASE OWNER TO aplicacion" \
  || falla "No se han podido crear las cuentas de la aplicación en la base nueva."
docker exec "$ANTES" pg_dump -U "$USUARIO" -Fc "$BASE" \
  | docker exec -i "$COPIA" pg_restore -U "$USUARIO" --role=aplicacion -d "$BASE" --no-owner --exit-on-error \
      --single-transaction \
  || falla "No se han podido pasar los datos."
echo "   Comprobando que cada tabla tiene las mismas filas"
cuenta_antes=$(docker exec "${SOLO_POSTGRES[@]}" "$ANTES" psql -U "$USUARIO" -d "$BASE" -tAc "$CUENTA") || cuenta_antes=
cuenta_ahora=$(docker exec "${SOLO_POSTGRES[@]}" "$COPIA" psql -U "$USUARIO" -d "$BASE" -tAc "$CUENTA") || cuenta_ahora=
if [ -z "$cuenta_antes" ] || [ "$cuenta_antes" != "$cuenta_ahora" ]; then
  diff <(echo "$cuenta_antes") <(echo "$cuenta_ahora") | head -20 || true
  falla "La base nueva no tiene las mismas filas que la de antes."
fi
# con tiempo para que acabe de escribir (Docker, sin -t, la mata a los 10 s)
docker stop -t 120 "$COPIA" >/dev/null
docker rm -v "$COPIA" >/dev/null
echo "   Hecho: $(wc -l <<<"$cuenta_antes") tablas, todas con las mismas filas, en PostgreSQL $NUEVA" \
  "(volumen $VOLUMEN)."
if [ -n "$VIEJO" ]; then
  echo "   La de antes sigue en el volumen $VIEJO, sin tocar (para volver atrás). Cuando ya no haga falta:"
  echo "      docker volume rm $VIEJO"
else
  echo "   La de antes sigue en $VIEJA/ del volumen $VOLUMEN, sin tocar (para volver atrás). Cuando ya no haga falta:"
  echo "      docker run --rm -v $VOLUMEN:/v --entrypoint rm $IMAGEN -rf /v/$VIEJA"
fi
