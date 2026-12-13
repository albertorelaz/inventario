#!/bin/bash
# La cuenta con la que la aplicación entra en la base: «aplicacion». No es superusuario (ni crea bases ni cuentas) y es
# la dueña de la base inventario y de todo lo que hay en ella, así que las migraciones pueden cambiar las tablas. Su
# contraseña es INVENTARIO_BD_CLAVE_APLICACION, del .env (la pone actualizar.sh). compose.yaml se la da a los
# contenedores de la aplicación en lugar de la de «inventario», el superusuario de la base: ese se queda para el
# mantenimiento (la copia diaria, el paso de versión de PostgreSQL, restaurar una copia), desde dentro del contenedor
# de la base, y su contraseña ya no llega a la aplicación.
# Se puede lanzar las veces que haga falta, con la base en marcha: crea la cuenta si no está, le pone la contraseña del
# .env y le pasa la base y lo que haya en ella a nombre de otro (lo de antes de esta cuenta, lo que trae una copia de
# antes o lo que deja cambia_postgres.sh). Todo en una transacción: o todo o nada. Lo lanza actualizar.sh (paso 5,
# antes de migrar) y docker/local/arrancar.sh. A mano, después de restaurar una copia (docs/guia/copias.md). Uso, como
# root, en la carpeta de la instalación: bash cuenta_bd.sh
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
[ -f .env ] || { echo "Falta $PWD/.env. No se ha cambiado nada."; exit 1; }
# la contraseña, como la lee docker compose: la del entorno, si la hay; si no, la última línea del .env, sin espacios
# ni comillas a los lados
CLAVE=${INVENTARIO_BD_CLAVE_APLICACION:-}
if [ -z "$CLAVE" ]; then
  LINEA='^[[:space:]]*(export[[:space:]]+)?INVENTARIO_BD_CLAVE_APLICACION[[:space:]]*='
  CLAVE=$(grep -E "$LINEA" .env | tail -1 || true)
  CLAVE=${CLAVE#*=}
  CLAVE=${CLAVE//$'\r'/}
  CLAVE=${CLAVE#"${CLAVE%%[![:space:]]*}"}
  CLAVE=${CLAVE%"${CLAVE##*[![:space:]]}"}
  if [[ "$CLAVE" =~ ^\"(.*)\"$ || "$CLAVE" =~ ^\'(.*)\'$ ]]; then CLAVE=${BASH_REMATCH[1]}; fi
fi
# solo letras y cifras: así se lee igual aquí que en docker compose (actualizar.sh pone 64 cifras hexadecimales)
if ! [[ "$CLAVE" =~ ^[0-9A-Za-z]{32,}$ ]]; then
  echo "INVENTARIO_BD_CLAVE_APLICACION, en $PWD/.env, falta o no vale: hacen falta al menos 32 letras o cifras. Deja"
  echo "la línea vacía y lanza actualizar.sh, que pone una nueva. No se ha cambiado nada."
  exit 1
fi
# como superusuario, por el socket de dentro del contenedor de la base (sin contraseña), y parando en el primer error.
# Solo con lo de PostgreSQL (search_path: pg_catalog y nada más): la aplicación es la dueña de la base y de public, y
# podría dejar ahí una función o un operador con el nombre de uno de PostgreSQL (o cambiar el search_path de la base)
# para que el superusuario lo ejecutara sin saberlo. Así, nada de lo suyo se ejecuta como superusuario
psql_bd() {
  docker compose exec -T -e 'PGOPTIONS=-c search_path=pg_catalog,pg_temp' db \
    psql -U inventario -d inventario -X -q -v ON_ERROR_STOP=1 "$@"
}
if ! docker compose exec -T db pg_isready -q -U inventario -d inventario; then
  echo "La base no está en marcha (docker compose up -d --wait db). No se ha cambiado nada."
  exit 1
fi

echo "   La cuenta de la aplicación en la base (aplicacion, sin superusuario)"
# Los objetos de la extensión (btree_gist, pg_trgm, unaccent) se quedan como están: son de la extensión. Los demás de
# public, uno a uno: REASSIGN OWNED BY inventario no vale, porque el superusuario del arranque es también el dueño de
# lo del sistema. Las secuencias de una columna, los índices y los tipos de cada tabla cambian con ella; los arrays y
# los multirangos, con su tipo
psql_bd --single-transaction <<'SQL'
SET search_path = pg_catalog, pg_temp;
SET client_min_messages = warning;
DO $$
DECLARE
  grupo record;
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'aplicacion') THEN
    CREATE ROLE aplicacion LOGIN;
  END IF;
  -- sin ser de otra cuenta (de «inventario» o de pg_execute_server_program, por ejemplo): con SET ROLE tendría lo suyo
  FOR grupo IN
    SELECT m.roleid::regrole AS grupo, m.grantor::regrole AS quien
      FROM pg_auth_members m WHERE m.member = 'aplicacion'::regrole
  LOOP
    EXECUTE format('REVOKE %s FROM aplicacion GRANTED BY %s CASCADE', grupo.grupo, grupo.quien);
  END LOOP;
END
$$;
ALTER ROLE aplicacion LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER DATABASE inventario OWNER TO aplicacion;
-- sin nada puesto para la base (ALTER DATABASE … SET): como dueña, la aplicación podría cambiar ahí el search_path de
-- quien entre, también el del superusuario
ALTER DATABASE inventario RESET ALL;
DO $$
DECLARE
  objeto record;
BEGIN
  -- public es de quien tenga la base (pg_database_owner, como la deja PostgreSQL), si alguien la cambió
  IF (SELECT nspowner FROM pg_namespace WHERE nspname = 'public')
     NOT IN ('pg_database_owner'::regrole, 'aplicacion'::regrole) THEN
    ALTER SCHEMA public OWNER TO pg_database_owner;
  END IF;
  FOR objeto IN
    SELECT c.oid::regclass AS nombre,
           CASE c.relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW'
                          WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'TABLE' END AS clase
      FROM pg_class c
     WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
       AND c.relowner <> 'aplicacion'::regrole
       AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid
                          AND (d.deptype = 'e' OR (c.relkind = 'S' AND d.deptype IN ('a', 'i')
                                                   AND d.refclassid = 'pg_class'::regclass)))
  LOOP
    EXECUTE format('ALTER %s %s OWNER TO aplicacion', objeto.clase, objeto.nombre);
  END LOOP;
  FOR objeto IN
    SELECT t.oid::regtype AS nombre, CASE t.typtype WHEN 'd' THEN 'DOMAIN' ELSE 'TYPE' END AS clase
      FROM pg_type t
     WHERE t.typnamespace = 'public'::regnamespace AND t.typowner <> 'aplicacion'::regrole
       AND t.typtype IN ('c', 'd', 'e', 'r')
       AND (t.typrelid = 0 OR (SELECT relkind FROM pg_class WHERE oid = t.typrelid) = 'c')
       AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_type'::regclass AND d.objid = t.oid
                          AND d.deptype = 'e')
  LOOP
    EXECUTE format('ALTER %s %s OWNER TO aplicacion', objeto.clase, objeto.nombre);
  END LOOP;
  -- las funciones de los disparadores del historial (pghistory, pgtrigger) y las que crea PostgreSQL con un tipo
  FOR objeto IN
    SELECT p.oid::regprocedure AS nombre
      FROM pg_proc p
     WHERE p.pronamespace = 'public'::regnamespace AND p.proowner <> 'aplicacion'::regrole
       AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid
                          AND d.deptype = 'e')
  LOOP
    EXECUTE format('ALTER ROUTINE %s OWNER TO aplicacion', objeto.nombre);
  END LOOP;
  FOR objeto IN
    SELECT format('%I.%I', n.nspname, c.collname) AS nombre
      FROM pg_collation c JOIN pg_namespace n ON n.oid = c.collnamespace
     WHERE n.nspname = 'public' AND c.collowner <> 'aplicacion'::regrole
       AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_collation'::regclass AND d.objid = c.oid
                          AND d.deptype = 'e')
  LOOP
    EXECUTE format('ALTER COLLATION %s OWNER TO aplicacion', objeto.nombre);
  END LOOP;
  FOR objeto IN
    SELECT format('%I.%I', n.nspname, s.stxname) AS nombre
      FROM pg_statistic_ext s JOIN pg_namespace n ON n.oid = s.stxnamespace
     WHERE n.nspname = 'public' AND s.stxowner <> 'aplicacion'::regrole
  LOOP
    EXECUTE format('ALTER STATISTICS %s OWNER TO aplicacion', objeto.nombre);
  END LOOP;
END
$$;
SQL

# La contraseña, con \password de psql: la pide por la entrada (dos veces) y manda a la base solo su resumen
# (SCRAM-SHA-256), nunca la contraseña. Así no sale en la línea de órdenes (ps), ni en el registro de la base (el
# bastionado apunta cada ALTER), ni en el historial. Lo que dice psql al pedirla («Enter new password…»), solo si falla
if ! salida=$(printf '%s\n%s\n' "$CLAVE" "$CLAVE" | psql_bd -c '\password aplicacion' 2>&1); then
  grep -v '^Enter ' <<<"$salida" || true
  echo "No se ha podido poner la contraseña de la cuenta aplicacion."
  exit 1
fi

# Comprobado: sin superusuario ni ser de otra cuenta, nada puesto para la base, ningún esquema más y nada de public a
# nombre de otro (salvo lo de las extensiones)
QUEDA=$(psql_bd -At <<'SQL'
SET search_path = pg_catalog, pg_temp;
SELECT 'la cuenta aplicacion tiene permisos de más' FROM pg_roles
 WHERE rolname = 'aplicacion'
   AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolcanlogin)
UNION ALL
SELECT format('la cuenta aplicacion es de la cuenta %s', m.roleid::regrole) FROM pg_auth_members m
 WHERE m.member = 'aplicacion'::regrole
UNION ALL
SELECT 'la base inventario no es suya' FROM pg_database
 WHERE datname = 'inventario' AND datdba <> 'aplicacion'::regrole
UNION ALL
SELECT 'la base inventario tiene algo puesto (ALTER DATABASE … SET)' FROM pg_db_role_setting s
  JOIN pg_database b ON b.oid = s.setdatabase
 WHERE b.datname = 'inventario' AND s.setrole = 0
UNION ALL
-- todo va en public: otro esquema (uno que se llamara «inventario» iría antes que public para el superusuario) no
-- se espera
SELECT format('esquema %I (de %s)', n.nspname, n.nspowner::regrole) FROM pg_namespace n
 WHERE n.nspname NOT IN ('public', 'pg_catalog', 'information_schema', 'pg_toast')
   AND n.nspname !~ '^pg_(toast_)?temp_[0-9]+$'
UNION ALL
SELECT format('%s %s (de %s)', o.clase, o.nombre, o.dueno::regrole)
  FROM (SELECT 'pg_class'::regclass AS catalogo, c.oid, c.relowner AS dueno, c.oid::regclass::text AS nombre,
               'tabla, índice o secuencia' AS clase
          FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace
        UNION ALL
        SELECT 'pg_proc'::regclass, p.oid, p.proowner, p.oid::regprocedure::text, 'función'
          FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace
        UNION ALL
        SELECT 'pg_type'::regclass, t.oid, t.typowner, t.oid::regtype::text, 'tipo'
          FROM pg_type t WHERE t.typnamespace = 'public'::regnamespace
        UNION ALL
        SELECT 'pg_collation'::regclass, c.oid, c.collowner, c.collname::text, 'ordenación'
          FROM pg_collation c WHERE c.collnamespace = 'public'::regnamespace
        UNION ALL
        SELECT 'pg_statistic_ext'::regclass, s.oid, s.stxowner, s.stxname::text, 'estadística'
          FROM pg_statistic_ext s WHERE s.stxnamespace = 'public'::regnamespace) o
 WHERE o.dueno <> 'aplicacion'::regrole
   AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = o.catalogo AND d.objid = o.oid AND d.deptype = 'e')
   -- los arrays y los multirangos de un tipo de una extensión, con él
   AND NOT EXISTS (SELECT FROM pg_type t JOIN pg_depend d ON d.classid = 'pg_type'::regclass AND d.objid = t.oid
                     AND d.deptype = 'e'
                    WHERE o.catalogo = 'pg_type'::regclass
                      AND (t.typarray = o.oid OR o.oid IN (SELECT rngmultitypid FROM pg_range
                                                            WHERE rngtypid = t.oid)))
 ORDER BY 1;
SQL
)
if [ -n "$QUEDA" ]; then
  echo "$QUEDA" | head -20
  echo "La cuenta de la aplicación no ha quedado como debe (arriba, lo que falla)."
  exit 1
fi
echo "   Hecho: la base y todo lo suyo son de aplicacion, que no es superusuario."
