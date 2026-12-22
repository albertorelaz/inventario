#!/bin/bash
# Rehace los índices de la base (REINDEX DATABASE) y los comprueba con amcheck: hace falta una vez cuando la imagen de
# la base cambia de libc o de ICU, como al pasar de la imagen de Debian a la de Alpine (o al volver). Los datos sirven
# tal cual, en el mismo volumen, pero glibc (Debian) y musl (Alpine) no pasan igual a minúsculas todas las letras (Ⓐ,
# por ejemplo: glibc la pasa a ⓐ y musl la deja como está) y cada versión de ICU puede ordenar distinto (orden_natural,
# la de los puertos): los índices hechos con una no valen para la otra. Uno de lower() (los nombres únicos sin
# distinguir mayúsculas) no encontraría esas filas y dejaría entrar un nombre repetido.
# Apunta en la base (su comentario) con qué libc e ICU los rehízo y comprobó la última vez: «índices: musl 1.2.6 ICU
# 78» (y, mientras, «índices: a medio rehacer»).
# Lo lanza actualizar.sh (paso 5) con --si-cambia: solo los rehace si no son de la libc y el ICU de la imagen de la
# base del .env, o si no se sabe. Lo sabe por lo apuntado o, sin nada apuntado (una base que nunca ha pasado por este
# script, o cargada de una copia), por la imagen de su contenedor, salvo que PostgreSQL vea intercalaciones de otra
# versión de ICU o que no esté su contenedor (docker compose down). Si la base acaba de pasar a otra versión de
# PostgreSQL (cambia_postgres.sh), sus datos ya los ha cargado la imagen nueva: no hace nada. A mano, sin opciones (en
# la carpeta de la instalación), lo hace siempre, con la base en marcha y su imagen, que tiene que ser la del .env
# (cambiarla es cosa de actualizar.sh): sirve para comprobar la base cuando se quiera.
#   1. La copia cifrada de la base antes de tocar nada (copia_bd.sh, en /root/backups; también desde actualizar.sh,
#      aunque él ya ha hecho la suya en su paso 2: esta es la de justo antes de rehacerlos)
#   2. Para lo que escribe en la base (web, tareas, lecturas y descubrimiento, los que estén en marcha; el proxy sigue)
#   3. Con --si-cambia, arranca la base con la imagen del .env, sobre el mismo volumen: sin copiar ni tocar los datos
#   4. REINDEX DATABASE y, ya rehechos sus índices, la versión de cada intercalación de ICU al día (ALTER COLLATION …
#      REFRESH VERSION: sin ella, PostgreSQL avisa en cada conexión de que la versión no es la suya)
#   5. amcheck de cada índice btree con todas las filas de su tabla: bt_index_check con heapallindexed (y checkunique
#      en los únicos). Si están bien, lo apunta en la base
#   6. Si todo va bien, vuelve a arrancar lo que había parado (desde actualizar.sh, lo arranca él con lo demás). Si algo
#      falla con la imagen nueva, vuelve a la de antes, rehace y comprueba igual, vuelve a arrancar lo parado y sale con
#      1: la base sigue con la imagen de antes. Si falla REINDEX sin cambiar de imagen, los datos siguen como estaban:
#      vuelve a arrancar lo parado y sale con 1. Si no, no arranca nada más: hay que cargar la copia
#      (docs/guia/copias.md, «Restaurar una copia»).
# Uso, como root: bash rehace_indices.sh [--si-cambia]
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
USUARIO=inventario
BASE=inventario
# la copia de antes de rehacerlos va aquí, como la de antes de actualizar de actualizar.sh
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
# la versión de PostgreSQL de una imagen de la base (19)
version_pg() {
  docker run --rm --network none --entrypoint postgres "$1" --version \
    | sed -nE 's/^postgres \(PostgreSQL\) ([0-9]+).*/\1/p'
}
# como superusuario, solo con lo de PostgreSQL (search_path: pg_catalog y nada más), como cuenta_bd.sh: la aplicación
# es la dueña de la base y de public, y podría dejar ahí una función o un operador con el nombre de uno de PostgreSQL
# para que el superusuario lo ejecutara sin saberlo
psql_base() {
  docker compose exec -T -e 'PGOPTIONS=-c search_path=pg_catalog,pg_temp' db \
    psql -X -q -v ON_ERROR_STOP=1 -U "$USUARIO" -d "$BASE" "$@"
}
# lo apuntado en la base y cuántas intercalaciones tiene con otra versión que la de su ICU (las de ICU, si su imagen
# ha cambiado de ICU sin rehacer los índices): «índices: musl 1.2.6 ICU 78|0»
LO_APUNTADO="SELECT coalesce(shobj_description(oid, 'pg_database'), '') || '|' || (SELECT count(*) FROM pg_collation c \
WHERE c.collversion <> pg_collation_actual_version(c.oid)) FROM pg_database WHERE datname = current_database()"
# apunta en la base con qué libc e ICU están hechos y comprobados sus índices (vacío, lo quita: no se sabe)
apunta() {
  if [ -n "$1" ]; then
    psql_base -c "COMMENT ON DATABASE $BASE IS 'índices: $1'"
  else
    psql_base -c "COMMENT ON DATABASE $BASE IS NULL"
  fi
}
rehace() {
  echo "   REINDEX DATABASE $BASE"
  psql_base -c "REINDEX DATABASE $BASE"
}
# las intercalaciones al día y amcheck. Lo que encuentra amcheck, con WARNING; si algo falla, sale con error
comprueba() {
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
  # amcheck solo mientras comprueba: si no estaba, se pone en un esquema suyo (no en public, que es de la aplicación:
  # podría tener ya ahí una función con su nombre) y se quita al acabar (y, si algo falla, con todo lo demás). Si ya
  # estaba, la suya, por el nombre de su esquema
  psql_base <<'SQL' || return 1
DO $$
DECLARE
  i record;
  mal int := 0;
  total int := 0;
  estaba boolean := EXISTS (SELECT FROM pg_extension WHERE extname = 'amcheck');
  esquema text;
BEGIN
  IF NOT estaba THEN
    CREATE SCHEMA rehace_indices_amcheck;
    CREATE EXTENSION amcheck SCHEMA rehace_indices_amcheck;
  END IF;
  SELECT n.nspname INTO esquema FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
   WHERE e.extname = 'amcheck';
  FOR i IN SELECT c.oid::regclass AS indice, x.indisunique AS unico
           FROM pg_index x JOIN pg_class c ON c.oid = x.indexrelid JOIN pg_am a ON a.oid = c.relam
           WHERE a.amname = 'btree' AND c.relpersistence <> 't' AND x.indisvalid AND x.indisready
           ORDER BY c.oid LOOP
    total := total + 1;
    BEGIN
      EXECUTE format('SELECT %I.bt_index_check($1, heapallindexed => true, checkunique => $2)', esquema)
        USING i.indice, i.unico;
    EXCEPTION WHEN OTHERS THEN
      mal := mal + 1;
      RAISE WARNING 'índice %: %', i.indice, SQLERRM;
    END;
  END LOOP;
  IF NOT estaba THEN
    DROP EXTENSION amcheck;
    DROP SCHEMA rehace_indices_amcheck;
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
ID=$(docker image inspect --format '{{.Id}}' "$IMAGEN" 2>/dev/null || true)
if [ -n "$SI_CAMBIA" ]; then
  if [ -z "$ANTES" ]; then
    if [ -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$PROYECTO" \
                 --filter label=com.docker.compose.volume=postgres)" ]; then
      echo "   no hay base todavía (primera instalación): no hay índices que rehacer"
      exit 0
    fi
    # sin su contenedor (docker compose down) no se sabe con qué imagen estaba: se arranca con la del .env, ya
    # comprobada, para leer lo apuntado en ella
    echo "   no está el contenedor de la base (¿docker compose down?): se arranca con la imagen del .env para ver sus"
    echo "   índices"
    if ! docker compose up -d --wait db; then
      echo "La base no arranca con la imagen del .env ($IMAGEN): docker compose logs db. No se han tocado sus índices."
      exit 1
    fi
  else
    VIEJA=$(version_pg "$ANTES" || true)
    NUEVA=$(version_pg "$IMAGEN" || true)
    if [ -n "$VIEJA" ] && [ -n "$NUEVA" ] && [ "$VIEJA" != "$NUEVA" ]; then
      echo "   la base acaba de pasar de PostgreSQL $VIEJA a $NUEVA (cambia_postgres.sh) con la imagen del .env: sus"
      echo "   índices ya son de ella"
      exit 0
    fi
  fi
  if ! ESTADO=$(psql_base -At -c "$LO_APUNTADO"); then
    echo "No se puede leer la base (¿está en marcha?). No se ha cambiado nada."
    exit 1
  fi
  APUNTADO=${ESTADO%|*}
  A=$(libc_e_icu "$IMAGEN" || true)
  DE=
  if [[ "$APUNTADO" == "índices: "* ]]; then
    DE=${APUNTADO#índices: }
    if [ -n "$A" ] && [ "$DE" = "$A" ]; then
      echo "   sus índices ya están rehechos y comprobados con $A, la libc y el ICU de su imagen: no hay que rehacerlos"
      exit 0
    fi
  elif [ -n "$ANTES" ] && [ "${ESTADO##*|}" = 0 ]; then
    # sin nada apuntado (una base que nunca ha pasado por este script, o cargada de una copia): los de la imagen de su
    # contenedor
    if [ "$ID" = "$ANTES" ]; then
      echo "   la imagen de la base no cambia: no hay índices que rehacer"
      exit 0
    fi
    DE=$(libc_e_icu "$ANTES" || true)
    if [ -n "$DE" ] && [ "$DE" = "$A" ]; then
      echo "   la imagen nueva de la base tiene la misma libc y el mismo ICU ($DE): no hay índices que rehacer"
      exit 0
    fi
  fi
  if [ "$DE" = 'a medio rehacer' ]; then
    echo "   sus índices se quedaron a medio rehacer (una vuelta anterior no acabó): se rehacen con ${A:-?}"
  elif [ -z "$APUNTADO" ] && [ -z "$ANTES" ]; then
    echo "   no se sabe con qué libc se hicieron sus índices: se rehacen con ${A:-?}"
  elif [ -z "$APUNTADO" ] && [ "${ESTADO##*|}" != 0 ]; then
    echo "   PostgreSQL ve ${ESTADO##*|} intercalaciones de otra versión de ICU: se rehacen sus índices con ${A:-?}"
  else
    echo "   la base pasa de ${DE:-?} a ${A:-?}: se rehacen sus índices"
  fi
  echo "   Copia cifrada de la base antes de tocar nada"
else
  if ! docker compose ps --status running db | grep -q db; then
    echo "La base no está en marcha: sin ella no se puede hacer la copia. Arráncala (docker compose up -d db) y vuelve"
    echo "a lanzarlo. No se ha cambiado nada."
    exit 1
  fi
  # con la imagen que tiene: arrancarla con otra (la del .env, al actualizar) es cosa de actualizar.sh, que
  # comprueba su huella y, si es de otra versión de PostgreSQL, le pasa los datos
  if [ "$ID" != "$ANTES" ]; then
    echo "La base no está en marcha con la imagen del .env ($IMAGEN): para cambiarla, actualizar.sh, que comprueba su"
    echo "huella, le pasa los datos si hace falta y rehace sus índices. No se ha cambiado nada."
    exit 1
  fi
  A=$(libc_e_icu "$IMAGEN" || true)
  echo "== Copia cifrada de la base antes de tocar nada"
fi
[ -d "$COPIAS" ] || (umask 077 && mkdir -p "$COPIAS")
bash copia_bd.sh "$COPIAS/$(basename "$PWD")_antes_rehacer_indices_$(date +%Y%m%d_%H%M%S).dump.gpg"
[ -n "$SI_CAMBIA" ] || echo "== Índices de la base, con la imagen $IMAGEN"

PARADOS=()
arranca_parados() {
  if [ ${#PARADOS[@]} -gt 0 ]; then
    docker compose start "${PARADOS[@]}" || true
  fi
}
# $1, lo que ha fallado; $2, «reindex» si ha sido REINDEX (o antes): no cambia los datos, y el índice que no ha podido
# rehacer se queda como estaba
falla() {
  echo "$1"
  if [ -n "$ANTES" ] && [ "$(imagen_de_la_base)" != "$ANTES" ]; then
    echo "   Vuelta a la imagen de antes ($ANTES), con los índices rehechos y comprobados igual"
    if INVENTARIO_BD_IMAGEN=$ANTES docker compose up -d --wait db && rehace && comprueba \
        && apunta "$(libc_e_icu "$ANTES" || true)"; then
      arranca_parados
      echo "La base sigue con la imagen de antes, bien, y lo que estaba en marcha, otra vez en marcha. El .env aún"
      echo "dice la nueva: hasta saber qué ha pasado, no lances docker compose up ni el bastionado (la arrancarían con"
      echo "ella sin rehacer sus índices); después, actualizar.sh lo intenta otra vez, o vuelve a poner la de antes en"
      echo "INVENTARIO_BD_IMAGEN. Si arriba dice «could not create unique index … is duplicated», con la imagen nueva"
      echo "dos nombres cuentan como el mismo: cambia uno de los dos en la aplicación y vuelve a lanzarlo"
      echo "(docs/guia/instalar.md, «Volver atrás»)."
      exit 1
    fi
  elif [ "${2:-}" = reindex ]; then
    arranca_parados
    echo "La base sigue como estaba (REINDEX no cambia los datos, y el índice que no ha podido rehacer se queda como"
    echo "estaba), y lo que estaba en marcha, otra vez en marcha."
    echo "Si arriba dice «could not create unique index … is duplicated», con la libc de esta imagen dos nombres"
    echo "cuentan como el mismo: cambia uno de los dos en la aplicación (si está parada, con la base en la imagen de"
    echo "antes: docs/guia/instalar.md, «Volver atrás») y vuelve a lanzarlo."
    exit 1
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
# si se corta a medias (Ctrl-C, la sesión SSH), la vuelta siguiente lo sabe y los rehace
apunta 'a medio rehacer' || falla "No se puede escribir en la base." reindex
if [ -n "$SI_CAMBIA" ]; then
  docker compose up -d --wait db || falla "La base no arranca con la imagen del .env ($IMAGEN)."
fi
rehace || falla "No se han podido rehacer los índices con la imagen del .env ($IMAGEN)." reindex
{ comprueba && apunta "$A"; } || falla "Los índices no están bien con la imagen del .env ($IMAGEN)."
if [ -z "$SI_CAMBIA" ] && [ ${#PARADOS[@]} -gt 0 ]; then
  docker compose start "${PARADOS[@]}"
fi
echo "   Hecho: índices rehechos y comprobados con amcheck, todos bien."
