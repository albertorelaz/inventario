#!/bin/bash
# El pipeline de GitHub (.github/workflows/pipeline.yml) en el PC, para probar una rama o una pull request (también las
# de Dependabot) antes de fusionarla en main: en GitHub el pipeline solo corre en main (lo que va a producción), así que
# esto es lo único que prueba lo demás, sin gastar minutos de Actions. Pasa las mismas pruebas y los mismos exámenes,
# pero sin Sonar, sin subir nada y sin ejecutar los cambios de .github/workflows; para una pull request, mejor sobre su
# fusión con main que sobre la rama sola (docs/contribuir.md). En tres etapas:
#   examenes  los exámenes de seguridad del código (docker/seguridad/examenes.sh: gitleaks en toda la historia,
#             bandit, semgrep, pip-audit, osv-scanner, guarddog, la prueba de puertas traseras, Trivy de la
#             configuración, checkov, hadolint y shellcheck)
#   pruebas   check --deploy, check, makemigrations --check y todas las pruebas con cobertura (en dos procesos, como en
#             GitHub), con un PostgreSQL de usar y tirar, sobre el código de esta carpeta tal cual (también lo que no
#             tiene commit)
#   imagenes  construye las tres imágenes (las :pipeline; las :local de arrancar.sh no se tocan), las revisa con Trivy
#             y examina la aplicación arrancada con OWASP ZAP (si Docker Hub no da la base al día por su límite, 429,
#             con la que ya está en el PC o con la de mirror.gcr.io, y lo dice)
# Al final, siempre, el informe y el «Veredicto de seguridad» (docker/seguridad/informe_seguridad.py): la tabla de
# los exámenes en pantalla y, en informes/seguridad/ de esta carpeta (fuera de git), resumen.md, informe.html (se abre
# con el navegador) y los informes crudos de cada herramienta. Una etapa que falla no para las demás: sale con error
# si falla alguna o si el veredicto no deja publicar.
# Las versiones de las herramientas, de PostgreSQL y de Python las lee de docker/seguridad/Dockerfile (las mismas que
# en GitHub). coverage.xml y las plantillas de importación quedan en /root/inventario-local/pipeline (o en la carpeta
# de SALIDA). Detrás de un proxy, se configura en Docker (~/.docker/config.json, "proxies"): él lo pasa a los
# contenedores y a las construcciones. Como root, con Docker (sin etapas, las tres):
#   bash docker/local/pipeline.sh [examenes] [pruebas] [imagenes]
#   wsl -d Debian -u root -- bash /mnt/c/<ruta del repositorio>/docker/local/pipeline.sh
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
HERRAMIENTAS=$REPO/docker/seguridad/Dockerfile
EXAMENES=$REPO/docker/seguridad/examenes.sh
SALIDA=${SALIDA:-/root/inventario-local/pipeline}
export INFORMES=${INFORMES:-$REPO/informes/seguridad}
# lo que se crea en cada vuelta y se borra al acabar
NOMBRE=inventario-pipeline-$$

[ $# -gt 0 ] || set -- examenes pruebas imagenes
for etapa; do
  case "$etapa" in
    examenes|pruebas|imagenes) ;;
    *) echo "Uso: bash docker/local/pipeline.sh [examenes] [pruebas] [imagenes]" >&2; exit 2 ;;
  esac
done

# las versiones, de docker/seguridad/Dockerfile (Dependabot las pone al día allí)
imagen() { sed -n "s/^FROM \(\S*\) AS $1\$/\1/p" "$HERRAMIENTAS"; }
POSTGRES=$(imagen postgres)
PYTHON=$(imagen python)
# la versión de PostgreSQL (postgres:19@sha256:… → 19): la del pg_dump de las pruebas
VERSION_PG=$(sed -nE 's/^postgres:([0-9]+)[@:.-].*/\1/p' <<<"$POSTGRES")
if [ -z "$POSTGRES" ] || [ -z "$PYTHON" ] || [ -z "$VERSION_PG" ]; then
  echo "No encuentro en $HERRAMIENTAS las imágenes de PostgreSQL (postgres:<versión>) y de Python" >&2
  exit 1
fi

fin() {
  # el PostgreSQL y el contenedor de las pruebas, también si algo falla o con Ctrl-C (-v: y el volumen de los datos)
  docker rm -fv "$NOMBRE-db" "$NOMBRE-python" >/dev/null 2>&1 || true
}
trap fin EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir -p "$SALIDA"

examenes() {
  local examen fallos=0
  for examen in secretos bandit semgrep pip-audit osv-scanner guarddog puertas-traseras trivy-config checkov hadolint \
                shellcheck; do
    bash "$EXAMENES" "$examen" || fallos=$((fallos + 1))
  done
  [ "$fallos" -eq 0 ]
}

pruebas() {
  echo "== pruebas: PostgreSQL de usar y tirar ($POSTGRES)"
  rm -rf "$SALIDA/coverage.xml" "$SALIDA/plantillas"
  # como el servicio postgres de pipeline.yml, en un puerto libre del PC
  docker run -d --name "$NOMBRE-db" -p 127.0.0.1::5432 \
    -e POSTGRES_DB=inventario -e POSTGRES_USER=inventario -e POSTGRES_PASSWORD=solo-para-pruebas \
    -e "POSTGRES_INITDB_ARGS=--encoding=UTF8 --locale=C.UTF-8" "$POSTGRES" >/dev/null || return 1
  # por TCP: mientras crea la base, PostgreSQL arranca un rato solo en el socket
  local intento puerto
  for intento in $(seq 60); do
    if docker exec "$NOMBRE-db" pg_isready -U inventario -h 127.0.0.1 -q; then
      break
    elif [ "$intento" -eq 60 ]; then
      docker logs "$NOMBRE-db" >&2
      return 1
    fi
    sleep 1
  done
  puerto=$(docker port "$NOMBRE-db" 5432/tcp)
  puerto=${puerto##*:}

  echo "== pruebas: $PYTHON"
  # el repositorio, solo para leer: se trabaja en una copia. Las variables, las del job sonar-check. En segundo plano y
  # con wait, porque bash no atiende Ctrl-C mientras espera a una orden en primer plano, y docker run no lo pasa (el
  # bash del contenedor no le hace caso): con Ctrl-C, fin() borra el contenedor
  docker run --rm --name "$NOMBRE-python" --network host \
    -v "$REPO:/repo:ro" -v "$SALIDA:/salida" -v inventario-pipeline-pip:/root/.cache/pip \
    -e INVENTARIO_SECRET_KEY=solo-para-pruebas \
    -e INVENTARIO_BD_SERVIDOR=localhost \
    -e INVENTARIO_BD_PUERTO="$puerto" \
    -e INVENTARIO_BD_CLAVE=solo-para-pruebas \
    -e INVENTARIO_GUARDAR_PLANTILLAS=/salida/plantillas \
    -e VERSION_PG="$VERSION_PG" \
    "$PYTHON" bash -c "$(cat <<'EOF'
set -euo pipefail
mkdir -p /trabajo/inventario
# sin los datos de cobertura que haya en la carpeta (de otra vuelta): coverage combine los juntaría con estos
tar -C /repo --exclude=./.git --exclude=__pycache__ --exclude=./informes \
  --exclude=./.coverage --exclude='./.coverage.*' -cf - . | tar -C /trabajo/inventario -xf -
cd /trabajo/inventario
# gpg, pg_dump y jq, que la imagen no trae y ubuntu-latest sí: sin gpg se saltan las pruebas de las copias cifradas,
# y las de la copia de antes de sobrescribir (importacion/copia.py) necesitan los dos. El pg_dump, el de la versión
# del PostgreSQL de las pruebas (no copia una base de una versión más nueva que la suya): el de trixie es el 17, así
# que viene de apt.postgresql.org, con su clave (docker/pgdg), como en la imagen. jq, para las pruebas que lanzan los
# pasos de publicar de pipeline.yml (nucleo/tests_servidor.py), y openssh-client (ssh-keygen) para las de la firma de
# imagenes.sha256 (ubuntu-latest también lo trae)
. /etc/os-release
printf 'Types: deb\nURIs: %s\nSuites: %s-pgdg\nComponents: main\nSigned-By: %s\n' \
  https://apt.postgresql.org/pub/repos/apt "$VERSION_CODENAME" /repo/docker/pgdg/apt.postgresql.org.asc \
  > /etc/apt/sources.list.d/pgdg.sources
apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends gnupg jq \
  openssh-client "postgresql-client-$VERSION_PG" >/dev/null
# python-ldap (llega con django-auth-ldap) se compila: la imagen de Python no trae compilador. slapd y ldap-utils, para
# las pruebas de LDAP, que arrancan su propio slapd (el del paquete no arranca: el /usr/sbin/policy-rc.d de la imagen
# sale con 101)
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends gcc libc6-dev libldap-dev libsasl2-dev \
  slapd ldap-utils >/dev/null
# nagios4-core, para las pruebas que comprueban con nagios4 -v la configuración que exporta (sin él se saltan)
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends nagios4-core >/dev/null
echo "-- Dependencias"
pip install --require-hashes -r requirements-dev.txt
echo "-- Seguridad de Django en producción (check --deploy)"
mkdir -p ../vendor ../estaticos
INVENTARIO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')" \
  python manage.py check --deploy --fail-level WARNING
echo "-- Comprobaciones de Django"
python manage.py check
python manage.py makemigrations --check --dry-run
echo "-- Pruebas"
coverage run manage.py test --noinput -v 2 --parallel 2
coverage combine
coverage report
coverage xml
cp coverage.xml /salida/
EOF
)" &
  wait "$!"
}

# construye <etiqueta> <carpeta> [opciones de docker build]: la imagen con su base al día (--pull). Si Docker Hub no
# la da por su límite a quien no se identifica (429, «toomanyrequests»), la construye con la base que ya está en el PC
# o, si no está, con la de su copia en mirror.gcr.io (la de Google), y lo dice: Trivy la revisa igual. Las bases van
# por su huella (nombre:etiqueta@sha256:...): la del espejo es la misma imagen, y se le pone el nombre sin la huella
# (docker tag no acepta una huella; la construcción la encuentra por ella). Lo demás que falle, falla
construye() {
  local etiqueta=$1 carpeta=$2 base espejo registro=$SALIDA/construye.txt
  shift 2
  if docker build --pull --network host "$@" -t "$etiqueta" "$carpeta" 2>&1 | tee "$registro"; then
    return 0
  fi
  grep -qiE '429 Too Many Requests|toomanyrequests' "$registro" || return 1
  echo "   Docker Hub no da la base al día (su límite: 429): se construye con la que ya está en el PC" >&2
  while read -r base; do
    docker image inspect "$base" >/dev/null 2>&1 && continue
    espejo=mirror.gcr.io/$base
    [[ $base == */* ]] || espejo=mirror.gcr.io/library/$base
    echo "   $base no está en el PC: la de $espejo" >&2
    docker pull "$espejo" </dev/null && docker tag "$espejo" "${base%@*}" || return 1
  done < <(sed -n 's/^FROM \([^ ]*\).*/\1/p' "$carpeta/Dockerfile" | sort -u)
  docker build --network host "$@" -t "$etiqueta" "$carpeta"
}

imagenes() {
  local fallos=0
  echo "== imagenes: aplicación, proxy y base de datos"
  # con la red del PC, como Trivy: así llegan al proxy del PC aunque esté en localhost. PARCHES: el día, como en
  # GitHub (la capa de los parches de Debian se rehace cada día)
  construye inventario:pipeline "$REPO" --build-arg PARCHES="$(date -u +%F)" || fallos=$((fallos + 1))
  construye inventario-proxy:pipeline "$REPO/docker/proxy" || fallos=$((fallos + 1))
  construye inventario-db:pipeline "$REPO/docker/db" --build-arg PARCHES="$(date -u +%F)" || fallos=$((fallos + 1))
  # los exámenes, aunque alguna no se haya construido (su examen saldrá «no se ejecutó»)
  bash "$EXAMENES" trivy-imagen app inventario:pipeline
  bash "$EXAMENES" trivy-imagen proxy inventario-proxy:pipeline
  bash "$EXAMENES" trivy-imagen db inventario-db:pipeline
  bash "$EXAMENES" zap inventario:pipeline inventario-proxy:pipeline inventario-db:pipeline
  [ "$fallos" -eq 0 ]
}

informe() {
  local commit rama cambios=()
  commit=$(git -c safe.directory="$REPO" -C "$REPO" rev-parse HEAD 2>/dev/null || echo '?')
  rama=$(git -c safe.directory="$REPO" -C "$REPO" rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')
  [ -z "$(git -c safe.directory="$REPO" -C "$REPO" status --porcelain --untracked-files=no 2>/dev/null)" ] ||
    cambios=(--con-cambios)
  echo
  echo "== Veredicto de seguridad"
  # con el Python de las herramientas: el del PC puede no tener tomllib (3.11 o más nuevo)
  docker run --rm --network none --user "$(id -u):$(id -g)" -v "$REPO:/repo:ro" -v "$INFORMES:/informes" "$PYTHON" \
    python -I /repo/docker/seguridad/informe_seguridad.py --carpeta /informes --commit "$commit" --rama "$rama" "${cambios[@]}"
}

rm -rf "$INFORMES"
mkdir -p "$INFORMES"
FALLAN=()
for etapa; do
  echo "=== Etapa: $etapa"
  "$etapa" || FALLAN+=("$etapa")
done
informe
VEREDICTO=$?
# la ruta del informe, como la ve el PC (no la del contenedor)
echo "Informe completo: $INFORMES/informe.html (y resumen.md y los informes crudos de cada herramienta)"
if [ ${#FALLAN[@]} -gt 0 ]; then
  echo "== Falla: ${FALLAN[*]}" >&2
  exit 1
fi
[ "$VEREDICTO" -eq 0 ] || { echo "== El veredicto de seguridad no deja publicar" >&2; exit 1; }
echo "== Bien: $*"
