#!/bin/bash
# Las cuentas con las que la aplicación entra en la base, ninguna superusuario (ni crea bases ni cuentas):
# - «aplicacion»: la de web, tareas y lecturas (su contraseña, INVENTARIO_BD_CLAVE_APLICACION). Es la dueña de la base
#   inventario y de todo lo que hay en ella menos el historial, así que las migraciones pueden cambiar las tablas.
# - «escaner»: la del descubrimiento (INVENTARIO_BD_CLAVE_ESCANER), que es root, va en la red del servidor y lee lo que
#   le llega de la red. No es dueña de nada: lo que puede leer y escribir (lo de la red, y en lo del inventario que toca
#   solo esas columnas) se lo da la aplicación al migrar, como dueña de las tablas (nucleo/cuentas_bd.py).
# - «historial»: no entra (NOLOGIN). Es la dueña de las tablas del historial (los cambios y sus contextos: pghistory),
#   del esquema public y de la función que no deja cambiar los contextos de hace más de una hora. La aplicación y el
#   escáner solo pueden leer el historial y añadirle: ni cambiar ni borrar lo que ya está apuntado, ni tirar sus tablas.
# compose.yaml les da su contraseña a los contenedores en lugar de la de «inventario», el superusuario de la base: ese
# se queda para el mantenimiento (la copia diaria, el paso de versión de PostgreSQL, restaurar una copia), desde dentro
# del contenedor de la base, y su contraseña no llega a la aplicación.
# Se puede lanzar las veces que haga falta, con la base en marcha: crea las cuentas que falten, les pone la contraseña
# del .env y pasa lo que haya en la base a nombre de quien debe (lo de antes de estas cuentas, lo que trae una copia o
# lo que deja cambia_postgres.sh). Todo en una transacción: o todo o nada.
# Con --para-migrar, todo a nombre de aplicacion (también el historial y public): las migraciones pueden cambiar las
# tablas del historial (un campo nuevo en lo que se sigue es una columna nueva en su tabla). Después de migrar, otra vez
# sin la opción. Así lo hacen actualizar.sh (paso 5), docker/local/arrancar.sh y cargar_copia.sh, y al restaurar una
# copia (docs/guia/copias.md). Uso, como root, en la carpeta de la instalación: bash cuenta_bd.sh [--para-migrar]
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
MIGRAR=
for opcion in "$@"; do
  case "$opcion" in
    --para-migrar) MIGRAR=si ;;
    *) echo "Uso: bash $PWD/$(basename "$0") [--para-migrar]"
       echo "«$opcion» no es una opción de cuenta_bd.sh. No se ha cambiado nada."
       exit 1 ;;
  esac
done
[ -f .env ] || { echo "Falta $PWD/.env. No se ha cambiado nada."; exit 1; }
# una contraseña, como la lee docker compose: la del entorno, si la hay; si no, la última línea del .env, sin espacios
# ni comillas a los lados. Solo letras y cifras: así se lee igual aquí que en docker compose (actualizar.sh pone 64
# cifras hexadecimales)
clave() {
  local valor=${!1:-} linea
  if [ -z "$valor" ]; then
    linea="^[[:space:]]*(export[[:space:]]+)?$1[[:space:]]*="
    valor=$(grep -E "$linea" .env | tail -1 || true)
    valor=${valor#*=}
    valor=${valor//$'\r'/}
    valor=${valor#"${valor%%[![:space:]]*}"}
    valor=${valor%"${valor##*[![:space:]]}"}
    if [[ "$valor" =~ ^\"(.*)\"$ || "$valor" =~ ^\'(.*)\'$ ]]; then valor=${BASH_REMATCH[1]}; fi
  fi
  if ! [[ "$valor" =~ ^[0-9A-Za-z]{32,}$ ]]; then
    echo "$1, en $PWD/.env, falta o no vale: hacen falta al menos 32 letras o cifras. Deja la línea vacía y lanza" >&2
    echo "actualizar.sh, que pone una nueva. No se ha cambiado nada." >&2
    return 1
  fi
  printf '%s' "$valor"
}
CLAVE=$(clave INVENTARIO_BD_CLAVE_APLICACION 2>&1) || { echo "$CLAVE"; exit 1; }
CLAVE_ESCANER=$(clave INVENTARIO_BD_CLAVE_ESCANER 2>&1) || { echo "$CLAVE_ESCANER"; exit 1; }
if [ "$CLAVE" = "$CLAVE_ESCANER" ]; then
  echo "INVENTARIO_BD_CLAVE_ESCANER, en $PWD/.env, es la misma que INVENTARIO_BD_CLAVE_APLICACION: el escáner entraría"
  echo "como la aplicación. Deja vacía su línea y lanza actualizar.sh, que pone una nueva. No se ha cambiado nada."
  exit 1
fi
# como superusuario, por el socket de dentro del contenedor de la base (sin contraseña), y parando en el primer error.
# Solo con lo de PostgreSQL (search_path: pg_catalog y nada más): la aplicación es la dueña de la base (y, al migrar,
# de public), y podría dejar ahí una función o un operador con el nombre de uno de PostgreSQL (o cambiar el search_path
# de la base) para que el superusuario lo ejecutara sin saberlo. Así, nada de lo suyo se ejecuta como superusuario
psql_bd() {
  docker compose exec -T -e 'PGOPTIONS=-c search_path=pg_catalog,pg_temp' db \
    psql -U inventario -d inventario -X -q -v ON_ERROR_STOP=1 "$@"
}
if ! docker compose exec -T db pg_isready -q -U inventario -d inventario; then
  echo "La base no está en marcha (docker compose up -d --wait db). No se ha cambiado nada."
  exit 1
fi

if [ -n "$MIGRAR" ]; then
  echo "   Las cuentas de la aplicación en la base, para migrar: todo a nombre de aplicacion, también el historial"
else
  echo "   Las cuentas de la aplicación en la base (aplicacion y escaner, sin superusuario; el historial, de historial)"
fi
# Los objetos de la extensión (btree_gist, pg_trgm, unaccent) se quedan como están: son de la extensión. Los demás de
# public, uno a uno: REASSIGN OWNED BY inventario no vale, porque el superusuario del arranque es también el dueño de
# lo del sistema. Las secuencias de una columna, los índices y los tipos de cada tabla cambian con ella; los arrays y
# los multirangos, con su tipo
psql_bd --single-transaction -v modo="${MIGRAR:+migrar}" <<'SQL'
SET search_path = pg_catalog, pg_temp;
SET client_min_messages = warning;
SET LOCAL cuenta_bd.modo = :'modo';
DO $$
DECLARE
  cuenta text;
  grupo record;
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'aplicacion') THEN
    CREATE ROLE aplicacion LOGIN;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'escaner') THEN
    CREATE ROLE escaner LOGIN;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'historial') THEN
    CREATE ROLE historial NOLOGIN;
  END IF;
  -- sin ser de otra cuenta (de «inventario» o de pg_execute_server_program, por ejemplo): con SET ROLE tendrían lo
  -- suyo. Y nadie es de historial: quien lo fuera podría cambiar el historial
  FOREACH cuenta IN ARRAY ARRAY['aplicacion', 'escaner', 'historial'] LOOP
    FOR grupo IN
      SELECT m.roleid::regrole AS grupo, m.member::regrole AS miembro, m.grantor::regrole AS quien
        FROM pg_auth_members m
       WHERE m.member = cuenta::regrole OR (cuenta = 'historial' AND m.roleid = cuenta::regrole)
    LOOP
      EXECUTE format('REVOKE %s FROM %s GRANTED BY %s CASCADE', grupo.grupo, grupo.miembro, grupo.quien);
    END LOOP;
  END LOOP;
END
$$;
ALTER ROLE aplicacion LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
-- con un tope de conexiones: un escáner que se descontrole no deja a la web sin ellas
ALTER ROLE escaner LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 20;
ALTER ROLE historial NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER DATABASE inventario OWNER TO aplicacion;
-- sin nada puesto para la base (ALTER DATABASE … SET): como dueña, la aplicación podría cambiar ahí el search_path de
-- quien entre, también el del superusuario
ALTER DATABASE inventario RESET ALL;
-- Los contextos del historial (quién, desde dónde, por qué) se escriben al apuntar el primer cambio de cada uno y se
-- completan con lo que se añade después en la misma operación (pghistory: INSERT … ON CONFLICT DO UPDATE). Lo que tiene
-- más de una hora ya no se cambia: el UPDATE no hace nada (y queda en el registro de la base), y lo que se estaba
-- guardando sigue adelante. Es de historial, así que la aplicación no la puede cambiar. Para migrar no se crea: en una
-- base vacía en la que se va a cargar una copia, la trae la copia (y si ya estuviera, la copia no se cargaría entera)
SELECT :'modo' <> 'migrar' AS cierra \gset
\if :cierra
CREATE OR REPLACE FUNCTION public.historial_contexto_reciente() RETURNS trigger
  LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $f$
BEGIN
  IF OLD.created_at < now() - interval '1 hour' THEN
    RAISE WARNING 'Contexto del historial % (de %): no se cambia, tiene más de una hora', OLD.id, OLD.created_at;
    RETURN NULL;
  END IF;
  RETURN NEW;
END
$f$;
\endif
-- las tablas del historial: las de los cambios de pghistory (pgh_id, pgh_created_at y pgh_label) y la de los contextos
DROP TABLE IF EXISTS pg_temp.del_historial;
CREATE TEMP TABLE del_historial ON COMMIT DROP AS
SELECT c.oid FROM pg_class c
 WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
   AND (c.relname = 'pghistory_context'
        OR (SELECT count(*) FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
              AND a.attname IN ('pgh_id', 'pgh_created_at', 'pgh_label')) = 3);
DO $$
DECLARE
  migrar boolean := current_setting('cuenta_bd.modo') = 'migrar';
  historial regrole := (CASE WHEN current_setting('cuenta_bd.modo') = 'migrar' THEN 'aplicacion'
                              ELSE 'historial' END)::regrole;
  funcion regprocedure := to_regprocedure('public.historial_contexto_reciente()');
  objeto record;
BEGIN
  -- public: de historial (la aplicación crea ahí sus tablas, pero no es la dueña: el dueño de un esquema puede tirar
  -- todo lo que hay en él, también el historial). Para migrar, de quien tenga la base, como la deja PostgreSQL. Nadie
  -- más crea nada en él (tampoco el escáner)
  REVOKE CREATE ON SCHEMA public FROM PUBLIC;
  GRANT USAGE ON SCHEMA public TO PUBLIC;
  IF migrar THEN
    IF (SELECT nspowner FROM pg_namespace WHERE nspname = 'public') <> 'pg_database_owner'::regrole THEN
      ALTER SCHEMA public OWNER TO pg_database_owner;
    END IF;
  ELSE
    IF (SELECT nspowner FROM pg_namespace WHERE nspname = 'public') <> 'historial'::regrole THEN
      ALTER SCHEMA public OWNER TO historial;
    END IF;
    GRANT USAGE, CREATE ON SCHEMA public TO aplicacion;
  END IF;
  FOR objeto IN
    SELECT o.nombre, o.clase, o.dueno
      FROM (SELECT c.oid::regclass AS nombre, c.relowner,
                   CASE c.relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW'
                                  WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'TABLE' END AS clase,
                   CASE WHEN c.oid IN (SELECT oid FROM del_historial) THEN historial
                        ELSE 'aplicacion'::regrole END AS dueno
              FROM pg_class c
             WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
               AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid
                                  AND (d.deptype = 'e' OR (c.relkind = 'S' AND d.deptype IN ('a', 'i')
                                                           AND d.refclassid = 'pg_class'::regclass)))) o
     WHERE o.relowner <> o.dueno
  LOOP
    EXECUTE format('ALTER %s %s OWNER TO %s', objeto.clase, objeto.nombre, objeto.dueno);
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
  -- las funciones de los disparadores del historial (pghistory, pgtrigger) y las que crea PostgreSQL con un tipo, de
  -- aplicacion; la de los contextos, de historial
  FOR objeto IN
    SELECT p.oid::regprocedure AS nombre,
           CASE WHEN p.oid = funcion THEN historial ELSE 'aplicacion'::regrole END AS dueno
      FROM pg_proc p
     WHERE p.pronamespace = 'public'::regnamespace
       AND p.proowner <> CASE WHEN p.oid = funcion THEN historial ELSE 'aplicacion'::regrole END
       AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid
                          AND d.deptype = 'e')
  LOOP
    EXECUTE format('ALTER ROUTINE %s OWNER TO %s', objeto.nombre, objeto.dueno);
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
  -- antes de la primera migración aún no hay historial; para migrar, el disparador se queda como esté
  IF NOT migrar AND to_regclass('public.pghistory_context') IS NOT NULL THEN
    CREATE OR REPLACE TRIGGER historial_contexto_reciente BEFORE UPDATE ON public.pghistory_context
      FOR EACH ROW EXECUTE FUNCTION public.historial_contexto_reciente();
  END IF;
  IF NOT migrar THEN
    -- la aplicación lee el historial y le añade; nada más. De los contextos cambia solo lo que completa pghistory.
    -- Las secuencias de sus tablas, para leer: las copia pg_dump (la copia de antes de sobrescribir la hace la
    -- aplicación). Lo que el escáner puede hacer con ellas se lo dio la aplicación al migrar y sigue igual
    FOR objeto IN SELECT oid::regclass AS nombre FROM del_historial LOOP
      EXECUTE format('REVOKE ALL ON TABLE %s FROM aplicacion', objeto.nombre);
      EXECUTE format('GRANT SELECT, INSERT ON TABLE %s TO aplicacion', objeto.nombre);
    END LOOP;
    IF to_regclass('public.pghistory_context') IS NOT NULL THEN
      GRANT UPDATE (metadata, updated_at) ON TABLE public.pghistory_context TO aplicacion;
    END IF;
    FOR objeto IN
      SELECT d.objid::regclass AS nombre
        FROM pg_depend d JOIN pg_class s ON s.oid = d.objid AND s.relkind = 'S'
       WHERE d.classid = 'pg_class'::regclass AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a', 'i')
         AND d.refobjid IN (SELECT oid FROM del_historial)
    LOOP
      EXECUTE format('REVOKE ALL ON SEQUENCE %s FROM aplicacion', objeto.nombre);
      EXECUTE format('GRANT SELECT ON SEQUENCE %s TO aplicacion', objeto.nombre);
    END LOOP;
  END IF;
END
$$;
SQL

# Las contraseñas, con \password de psql: la pide por la entrada (dos veces) y manda a la base solo su resumen
# (SCRAM-SHA-256), nunca la contraseña. Así no sale en la línea de órdenes (ps), ni en el registro de la base (el
# bastionado apunta cada ALTER), ni en el historial. Lo que dice psql al pedirla («Enter new password…»), solo si falla
for cuenta in aplicacion escaner; do
  if [ "$cuenta" = aplicacion ]; then valor=$CLAVE; else valor=$CLAVE_ESCANER; fi
  if ! salida=$(printf '%s\n%s\n' "$valor" "$valor" | psql_bd -c "\\password $cuenta" 2>&1); then
    grep -v '^Enter ' <<<"$salida" || true
    echo "No se ha podido poner la contraseña de la cuenta $cuenta."
    exit 1
  fi
done

# Comprobado: sin superusuario ni ser de otra cuenta (ni nadie de historial), nada puesto para la base, ningún esquema
# más, nada de public a nombre de otro (salvo lo de las extensiones) y, sin --para-migrar, el historial de historial:
# la aplicación y el escáner solo lo leen y le añaden
QUEDA=$(psql_bd -At -v modo="${MIGRAR:+migrar}" <<'SQL'
SET search_path = pg_catalog, pg_temp;
WITH historial AS (
  SELECT c.oid FROM pg_class c
   WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
     AND (c.relname = 'pghistory_context'
          OR (SELECT count(*) FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                AND a.attname IN ('pgh_id', 'pgh_created_at', 'pgh_label')) = 3)),
-- de quién tiene que ser cada cosa de public: lo del historial (sus tablas, con sus índices, secuencias y tipos, y la
-- función de los contextos), de historial; lo demás, de aplicacion. Para migrar, todo de aplicacion
duenos AS (
  SELECT CASE WHEN :'modo' = 'migrar' THEN 'aplicacion' ELSE 'historial' END::regrole AS historial),
objetos AS (
  SELECT 'pg_class'::regclass AS catalogo, c.oid, c.relowner AS dueno, c.oid::regclass::text AS nombre,
         'tabla, índice o secuencia' AS clase,
         c.oid IN (SELECT oid FROM historial)
         OR EXISTS (SELECT FROM pg_index i WHERE i.indexrelid = c.oid AND i.indrelid IN (SELECT oid FROM historial))
         OR EXISTS (SELECT FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid
                       AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a', 'i')
                       AND d.refobjid IN (SELECT oid FROM historial)) AS del_historial
    FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace
  UNION ALL
  SELECT 'pg_proc'::regclass, p.oid, p.proowner, p.oid::regprocedure::text, 'función',
         p.oid IS NOT DISTINCT FROM to_regprocedure('public.historial_contexto_reciente()')
    FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace
  UNION ALL
  SELECT 'pg_type'::regclass, t.oid, t.typowner, t.oid::regtype::text, 'tipo',
         t.typrelid IN (SELECT oid FROM historial)
         OR EXISTS (SELECT FROM pg_type e WHERE e.oid = t.typelem AND e.typrelid IN (SELECT oid FROM historial))
    FROM pg_type t WHERE t.typnamespace = 'public'::regnamespace
  UNION ALL
  SELECT 'pg_collation'::regclass, c.oid, c.collowner, c.collname::text, 'ordenación', false
    FROM pg_collation c WHERE c.collnamespace = 'public'::regnamespace
  UNION ALL
  SELECT 'pg_statistic_ext'::regclass, s.oid, s.stxowner, s.stxname::text, 'estadística', false
    FROM pg_statistic_ext s WHERE s.stxnamespace = 'public'::regnamespace)
SELECT format('la cuenta %s tiene permisos de más', rolname) FROM pg_roles
 WHERE rolname IN ('aplicacion', 'escaner')
   AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolcanlogin)
UNION ALL
SELECT 'la cuenta historial tiene permisos de más' FROM pg_roles
 WHERE rolname = 'historial'
   AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR rolcanlogin)
UNION ALL
SELECT format('la cuenta %s es de la cuenta %s', m.member::regrole, m.roleid::regrole) FROM pg_auth_members m
 WHERE m.member IN ('aplicacion'::regrole, 'escaner'::regrole, 'historial'::regrole)
    OR m.roleid = 'historial'::regrole
UNION ALL
SELECT 'la base inventario no es de aplicacion' FROM pg_database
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
SELECT format('el esquema public es de %s', n.nspowner::regrole) FROM pg_namespace n
 WHERE n.nspname = 'public'
   AND n.nspowner <> CASE WHEN :'modo' = 'migrar' THEN 'pg_database_owner' ELSE 'historial' END::regrole
UNION ALL
SELECT 'la cuenta escaner puede crear en public' FROM pg_roles
 WHERE rolname = 'escaner' AND has_schema_privilege(oid, 'public', 'CREATE')
UNION ALL
SELECT format('%s %s (de %s)', o.clase, o.nombre, o.dueno::regrole)
  FROM objetos o
 WHERE o.dueno <> CASE WHEN o.del_historial THEN (SELECT historial FROM duenos) ELSE 'aplicacion'::regrole END
   AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid = o.catalogo AND d.objid = o.oid AND d.deptype = 'e')
   -- los arrays y los multirangos de un tipo de una extensión, con él
   AND NOT EXISTS (SELECT FROM pg_type t JOIN pg_depend d ON d.classid = 'pg_type'::regclass AND d.objid = t.oid
                     AND d.deptype = 'e'
                    WHERE o.catalogo = 'pg_type'::regclass
                      AND (t.typarray = o.oid OR o.oid IN (SELECT rngmultitypid FROM pg_range
                                                            WHERE rngtypid = t.oid)))
UNION ALL
-- el historial: solo historial (su dueña) tiene más que leer y añadir; nadie puede dar permisos sobre él. Leerlo sí
-- puede otra cuenta (una de solo lectura para consultas, por ejemplo), pero no todo el mundo (PUBLIC)
SELECT format('%s puede %s en %s', CASE WHEN p.grantee = 0 THEN 'PUBLIC' ELSE p.grantee::regrole::text END,
              p.privilege_type || CASE WHEN p.is_grantable THEN ' (y darlo)' ELSE '' END, c.oid::regclass)
  FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) p
 WHERE :'modo' <> 'migrar' AND c.oid IN (SELECT oid FROM historial) AND p.grantee <> 'historial'::regrole
   AND (p.is_grantable OR p.grantee = 0
        OR NOT (p.privilege_type = 'SELECT'
                OR (p.privilege_type = 'INSERT' AND p.grantee IN ('aplicacion'::regrole, 'escaner'::regrole))))
UNION ALL
SELECT format('%s puede %s la columna %s de %s',
              CASE WHEN p.grantee = 0 THEN 'PUBLIC' ELSE p.grantee::regrole::text END, p.privilege_type,
              a.attname, c.oid::regclass)
  FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid CROSS JOIN LATERAL aclexplode(a.attacl) p
 WHERE :'modo' <> 'migrar' AND c.oid IN (SELECT oid FROM historial) AND p.grantee <> 'historial'::regrole
   AND (p.is_grantable OR p.grantee = 0
        OR NOT (p.privilege_type = 'SELECT'
                OR (c.relname = 'pghistory_context' AND a.attname IN ('metadata', 'updated_at')
                    AND p.privilege_type = 'UPDATE' AND p.grantee IN ('aplicacion'::regrole, 'escaner'::regrole))))
UNION ALL
SELECT format('la aplicación no puede %s en %s', permiso, c.oid::regclass)
  FROM pg_class c CROSS JOIN (VALUES ('SELECT'), ('INSERT')) v(permiso)
 WHERE :'modo' <> 'migrar' AND c.oid IN (SELECT oid FROM historial)
   AND NOT has_table_privilege('aplicacion', c.oid, permiso)
UNION ALL
SELECT 'los contextos del historial de hace más de una hora se pueden cambiar' FROM pg_class c
 WHERE :'modo' <> 'migrar' AND c.oid = to_regclass('public.pghistory_context')
   AND NOT EXISTS (SELECT FROM pg_trigger t WHERE t.tgrelid = c.oid AND t.tgname = 'historial_contexto_reciente'
                      AND t.tgfoid = to_regprocedure('public.historial_contexto_reciente()') AND t.tgenabled <> 'D')
 ORDER BY 1;
SQL
)
if [ -n "$QUEDA" ]; then
  echo "$QUEDA" | head -20
  echo "Las cuentas de la aplicación no han quedado como deben (arriba, lo que falla)."
  exit 1
fi
if [ -n "$MIGRAR" ]; then
  echo "   Hecho: la base y todo lo suyo son de aplicacion, para migrar. Después, bash cuenta_bd.sh sin --para-migrar."
else
  echo "   Hecho: la base y todo lo suyo son de aplicacion, que no es superusuario, y el historial, de historial: la"
  echo "   aplicación y el escáner solo lo leen y le añaden."
fi
