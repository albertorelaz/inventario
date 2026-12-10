#!/bin/bash
# Rehace los índices de la base (REINDEX DATABASE) y los comprueba con amcheck: hace falta una vez cuando la imagen de
# la base cambia de libc o de ICU, como al pasar de la imagen de Debian a la de Alpine (o al volver). Los datos sirven
# tal cual, en el mismo volumen, pero glibc (Debian) y musl (Alpine) no pasan igual a minúsculas todas las letras (Ⓐ,
# por ejemplo: glibc la pasa a ⓐ y musl la deja como está) y cada versión de ICU puede ordenar distinto (orden_natural,
# la de los puertos): los índices hechos con una no valen para la otra. Uno de lower() (los nombres únicos sin
# distinguir mayúsculas) no encontraría esas filas y dejaría entrar un nombre repetido.
# Lo lanza actualizar.sh (paso 5) con --si-cambia: solo hace algo si la libc o el ICU de la imagen de la base del .env
# no son los de la base en marcha. A mano, sin opciones (en la carpeta de la instalación), lo hace siempre: también
# sirve para comprobar la base cuando se quiera.
#   1. A mano, la copia cifrada de la base antes de tocar nada (copia_bd.sh, en /root/backups; desde actualizar.sh, ya
#      la ha hecho él)
#   2. Para lo que escribe en la base (web, tareas, lecturas y descubrimiento, los que estén en marcha; el proxy sigue)
#   3. Arranca la base con la imagen del .env, sobre el mismo volumen: sin copiar ni tocar los datos
#   4. REINDEX DATABASE y, ya rehechos sus índices, la versión de cada intercalación de ICU al día (ALTER COLLATION …
#      REFRESH VERSION: sin ella, PostgreSQL avisa en cada conexión de que la versión no es la suya)
#   5. amcheck de cada índice btree con todas las filas de su tabla: bt_index_check con heapallindexed (y checkunique
#      en los únicos)
#   6. Si todo va bien, vuelve a arrancar lo que había parado (desde actualizar.sh, lo arranca él con lo demás). Si algo
#      falla, vuelve a la imagen de antes, rehace y comprueba igual, vuelve a arrancar lo parado y sale con 1: la base
#      sigue con la imagen de antes. Si tampoco así sale bien, no arranca nada más: hay que cargar la copia
#      (docs/guia/copias.md, «Restaurar una copia»).
# Uso, como root: bash rehace_indices.sh [--si-cambia]
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
USUARIO=inventario
BASE=inventario
# la copia de antes de rehacerlos (a mano) va aquí, como la de antes de actualizar de actualizar.sh
COPIAS=${COPIAS:-/root/backups}
SI_CAMBIA=
for opcion in "$@"; do
  case "$opcion" in
    --si-cambia) SI_CAMBIA=si ;;
    *) echo "Uso: sudo bash $PWD/$(basename "$0") [--si-cambia]"
       echo "«$opcion» no es una opción de rehace_indices.sh. No se ha cambiado nada."
       exit 1 ;;
  esac
done

# la libc y el ICU de una imagen de la base, lo que decide cómo se pasan a minúsculas y se ordenan los textos: «glibc
# 2.41 ICU 76» en la de Debian, «musl 1.2.6 ICU 78» en la de Alpine
libc_e_icu() {
  docker run --rm --network none --entrypoint sh "$1" -c \
    '{ ldd --version; } 2>&1 | head -n 2; ls /usr/lib/libicuuc.so.* /usr/lib/*/libicuuc.so.* 2>/dev/null' \
    | sed -nE -e 's/^ldd .*GLIBC.* ([0-9.]+)$/glibc \1/p' -e 's/^Version ([0-9.]+)$/musl \1/p' \
      -e 's/.*libicuuc\.so\.([0-9]+)$/ICU \1/p' | paste -sd ' ' -
}
psql_base() {
  docker compose exec -T db psql -X -q -v ON_ERROR_STOP=1 -U "$USUARIO" -d "$BASE" "$@"
}
# en la base en marcha: REINDEX, las intercalaciones al día y amcheck. Lo que encuentra amcheck, con WARNING; si algo
# falla, sale con error
rehace_y_comprueba() {
  echo "   REINDEX DATABASE $BASE"
  psql_base -c "REINDEX DATABASE $BASE" || return 1
  # solo las que tienen versión aquí y allí (las de ICU) y no es la misma; también la de la base, si la tiene (con
  # C.UTF-8, la de compose.yaml, no tiene)
  psql_base <<'SQL' || return 1
DO $$
DECLARE c record; n int := 0;
BEGIN
  PERFORM set_config('client_min_messages', 'warning', true);
  FOR c IN SELECT oid::regcollation AS nombre FROM pg_collation
           WHERE collversion <> pg_collation_actual_version(oid) LOOP
    EXECUTE format('ALTER COLLATION %s REFRESH VERSION', c.nombre);
    n := n + 1;
  END LOOP;
  IF (SELECT datcollversion <> pg_database_collation_actual_version(oid) FROM pg_database
      WHERE datname = current_database()) THEN
    EXECUTE format('ALTER DATABASE %I REFRESH COLLATION VERSION', current_database());
  END IF;
  PERFORM set_config('client_min_messages', 'notice', true);
  RAISE NOTICE 'intercalaciones con la versión al día: %', n;
END $$;
SQL
  echo "   amcheck"
  # amcheck solo mientras comprueba: si no estaba, se quita al acabar (y, si algo falla, con todo lo demás)
  psql_base <<'SQL' || return 1
DO $$
DECLARE
  i record;
  mal int := 0;
  total int := 0;
  estaba boolean := EXISTS (SELECT FROM pg_extension WHERE extname = 'amcheck');
BEGIN
  IF NOT estaba THEN
    CREATE EXTENSION amcheck;
  END IF;
  FOR i IN SELECT c.oid::regclass AS indice, x.indisunique AS unico
           FROM pg_index x JOIN pg_class c ON c.oid = x.indexrelid JOIN pg_am a ON a.oid = c.relam
           WHERE a.amname = 'btree' AND c.relpersistence <> 't' AND x.indisvalid AND x.indisready
           ORDER BY c.oid LOOP
    total := total + 1;
    BEGIN
      PERFORM bt_index_check(i.indice, heapallindexed => true, checkunique => i.unico);
    EXCEPTION WHEN OTHERS THEN
      mal := mal + 1;
      RAISE WARNING 'índice %: %', i.indice, SQLERRM;
    END;
  END LOOP;
  IF NOT estaba THEN
    DROP EXTENSION amcheck;
  END IF;
  IF mal > 0 THEN
    RAISE EXCEPTION 'amcheck: % de los % índices btree no están bien', mal, total;
  END IF;
  RAISE NOTICE 'amcheck: % índices btree, todos bien (con todas las filas de sus tablas)', total;
END $$;
SQL
}

[ -z "$SI_CAMBIA" ] || echo "   Índices de la base (si cambia la libc o el ICU de su imagen)"
IMAGEN=$(bash comprueba_imagen.sh --imagen db)
# el nombre de esta instalación, el de sus contenedores (COMPOSE_PROJECT_NAME del .env, o «inventario»)
PROYECTO=$(docker compose config | sed -n 's/^name: //p')
if [ -z "$PROYECTO" ]; then
  echo "No se sabe el nombre de esta instalación (docker compose config). No se ha cambiado nada."
  exit 1
fi
# el contenedor de la base (el del servicio db, no uno de docker compose run) y su imagen, para volver a ella
DE_LA_BASE=(--filter "label=com.docker.compose.project=$PROYECTO" --filter label=com.docker.compose.service=db
            --filter label=com.docker.compose.oneoff=False)
imagen_de_la_base() {
  local contenedor
  contenedor=$(docker ps -aq "${DE_LA_BASE[@]}")
  [ -z "$contenedor" ] || docker inspect --format '{{.Image}}' "$contenedor"
}
ANTES=$(imagen_de_la_base)
if [ -n "$SI_CAMBIA" ]; then
  if [ -z "$ANTES" ]; then
    echo "   no hay base todavía (primera instalación): no hay índices que rehacer"
    exit 0
  fi
  if [ "$(docker image inspect --format '{{.Id}}' "$IMAGEN" 2>/dev/null || true)" = "$ANTES" ]; then
    echo "   la imagen de la base no cambia: no hay índices que rehacer"
    exit 0
  fi
  DE=$(libc_e_icu "$ANTES" || true)
  A=$(libc_e_icu "$IMAGEN" || true)
  if [ -n "$DE" ] && [ "$DE" = "$A" ]; then
    echo "   la imagen nueva de la base tiene la misma libc y el mismo ICU ($DE): no hay índices que rehacer"
    exit 0
  fi
  echo "   la base pasa de ${DE:-?} a ${A:-?}: se rehacen sus índices"
else
  if ! docker image inspect "$IMAGEN" >/dev/null 2>&1; then
    echo "No está la imagen de la base del .env ($IMAGEN): actualizar.sh la descarga, comprueba su huella y rehace los"
    echo "índices si hace falta. No se ha cambiado nada."
    exit 1
  fi
  echo "== Copia cifrada de la base antes de tocar nada"
  if ! docker compose ps --status running db | grep -q db; then
    echo "La base no está en marcha: sin ella no se puede hacer la copia. Arráncala (docker compose up -d db) y vuelve"
    echo "a lanzarlo. No se ha cambiado nada."
    exit 1
  fi
  [ -d "$COPIAS" ] || (umask 077 && mkdir -p "$COPIAS")
  bash copia_bd.sh "$COPIAS/$(basename "$PWD")_antes_rehacer_indices_$(date +%Y%m%d_%H%M%S).dump.gpg"
  echo "== Índices de la base, con la imagen $IMAGEN"
fi

PARADOS=()
falla() {
  echo "$1"
  if [ -n "$ANTES" ] && [ "$(imagen_de_la_base)" != "$ANTES" ]; then
    echo "   Vuelta a la imagen de antes ($ANTES), con los índices rehechos y comprobados igual"
    if INVENTARIO_BD_IMAGEN=$ANTES docker compose up -d --wait db && rehace_y_comprueba; then
      if [ ${#PARADOS[@]} -gt 0 ]; then
        docker compose start "${PARADOS[@]}" || true
      fi
      echo "La base sigue con la imagen de antes, bien, y lo que estaba en marcha, otra vez en marcha. El .env aún"
      echo "dice la nueva: hasta saber qué ha pasado, no lances docker compose up ni actualizar.sh (o vuelve a poner la"
      echo "de antes en INVENTARIO_BD_IMAGEN). Si arriba dice «could not create unique index … is duplicated», con la"
      echo "imagen nueva dos nombres cuentan como el mismo: cambia uno de los dos en la aplicación y vuelve a lanzarlo"
      echo "(docs/guia/instalar.md, «Volver atrás»)."
      exit 1
    fi
  fi
  echo "La base no ha quedado bien y lo que escribe en ella sigue parado: carga la copia de antes de tocar nada"
  echo "(docs/guia/copias.md, «Restaurar una copia»)."
  exit 1
}
# lo que escribe en la base, parado (desde actualizar.sh lo arranca él al acabar; si algo falla, se vuelve a arrancar
# aquí)
mapfile -t PARADOS < <(docker compose ps --services --status running | grep -vxE 'db|proxy|redireccion' || true)
if [ ${#PARADOS[@]} -gt 0 ]; then
  docker compose stop "${PARADOS[@]}"
fi
docker compose up -d --wait db || falla "La base no arranca con la imagen del .env ($IMAGEN)."
rehace_y_comprueba || falla "Los índices no se han podido rehacer o no están bien con la imagen del .env ($IMAGEN)."
if [ -z "$SI_CAMBIA" ] && [ ${#PARADOS[@]} -gt 0 ]; then
  docker compose start "${PARADOS[@]}"
fi
echo "   Hecho: índices rehechos y comprobados con amcheck, todos bien."
