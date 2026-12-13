#!/bin/bash
# shellcheck disable=SC2329  # cada examen es una función que se llama por su nombre, al final ("$examen")
# Los exámenes de seguridad del inventario, de uno en uno. Los lanzan el pipeline de GitHub (.github/workflows/
# pipeline.yml, un paso por examen) y el del PC (docker/local/pipeline.sh): los dos, igual. Cada herramienta corre en
# su contenedor, con la versión y la huella de docker/seguridad/Dockerfile (las de Python, con las de
# docker/seguridad/requirements*.txt), y el repositorio montado solo para leer.
#
#   bash docker/seguridad/examenes.sh <examen> [...]
#     secretos bandit semgrep pip-audit osv-scanner guarddog puertas-traseras trivy-config checkov hadolint shellcheck
#     trivy-imagen <app|proxy|db> <imagen>          una imagen ya construida (sin darle el socket de Docker)
#     zap <imagen app> <imagen proxy> [<imagen db>]   la aplicación arrancada como en producción, sin DEBUG
#
# Cada examen deja en INFORMES (informes/seguridad del repositorio, si no se dice) su informe crudo (<examen>.json),
# su salida (<examen>.log), la versión de la herramienta (<examen>.version) y el código con el que acabó la herramienta
# (<examen>.codigo). No falla por lo que encuentre, ni porque la herramienta falle: eso lo decide al final
# docker/seguridad/informe_seguridad.py (el «Veredicto de seguridad»), y un examen sin informe sale «no se ejecutó».
# Lo que descarga (los entornos de Python de las herramientas, la base de datos de Trivy) se guarda en CACHE.
set -uo pipefail
REPO=${REPO:-$(cd "$(dirname "$0")/../.." && pwd)}
INFORMES=${INFORMES:-$REPO/informes/seguridad}
CACHE=${CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/inventario-seguridad}
SEGURIDAD=$REPO/docker/seguridad
USUARIO="$(id -u):$(id -g)"
mkdir -p "$INFORMES" "$CACHE/trivy"

# la imagen de una herramienta, por su nombre en docker/seguridad/Dockerfile (FROM <imagen> AS <nombre>)
imagen() { sed -n "s/^FROM \(\S*\) AS $1\$/\1/p" "$SEGURIDAD/Dockerfile"; }
# su versión, la de la etiqueta (ghcr.io/x/y:v1.2.3@sha256:... → v1.2.3)
version_de() { local i=${1%@*}; echo "${i##*:}"; }
PYTHON=$(imagen python)
# el Python de cada grupo de herramientas (entorno y py): el de la aplicación, menos guarddog y checkov, que van con el
# suyo (docker/seguridad/Dockerfile: algunas de sus librerías aún no tienen ruedas para el de la aplicación)
python_de() { case "$1" in guarddog|checkov) imagen python-guarddog-checkov ;; *) echo "$PYTHON" ;; esac; }

# el repositorio, solo para leer; en un worktree, .git es un fichero que apunta a la carpeta común: también, en su ruta
MONTAJES=(-v "$REPO:/repo:ro")
if [ -f "$REPO/.git" ]; then
  comun=$(git -c safe.directory="$REPO" -C "$REPO" rev-parse --path-format=absolute --git-common-dir)
  MONTAJES+=(-v "$comun:$comun:ro")
fi

termina() {  # termina <examen> <código> <versión>: lo que necesita el informe para saber cómo fue
  printf '%s\n' "$2" > "$INFORMES/$1.codigo"
  printf '%s\n' "$3" > "$INFORMES/$1.version"
  echo "   $1: la herramienta acabó con el código $2 (informe en $INFORMES)"
}

# --- las herramientas de Python: cada grupo (requirements[-grupo].txt) en su entorno, en la caché, con su huella en
# el nombre (si cambia el fichero, se hace otro). Se instalan comprobando la huella de cada fichero (--require-hashes)
entorno() {
  local fichero=requirements${1:+-$1}.txt
  local huella
  huella=$(cat "$SEGURIDAD/$fichero" "$SEGURIDAD/Dockerfile" | sha256sum | cut -c1-12)
  ENTORNO=/cache/python-${1:-base}-$huella
  if [ ! -f "$CACHE/${ENTORNO#/cache/}/listo" ]; then
    rm -rf "${CACHE:?}/${ENTORNO#/cache/}"
    docker run --rm --user "$USUARIO" -e HOME=/tmp -v "$SEGURIDAD:/seguridad:ro" -v "$CACHE:/cache" \
      "$(python_de "$1")" sh -c "python -m venv $ENTORNO && $ENTORNO/bin/pip install -q --disable-pip-version-check \
             --no-cache-dir --require-hashes -r /seguridad/$fichero && touch $ENTORNO/listo" >&2 || return 1
  fi
}
# py <grupo> <red: none|bridge> <orden...>: una orden de ese entorno, en /repo, con /informes. Con tope de pila (8 MiB,
# hasta 1 GiB) por semgrep: con Python 3.15, «sin tope» ya no es -1 sino un número enorme, semgrep le pone a
# semgrep-core un tercio de él y semgrep-core se cae (-11). Con el tope, le pone 1.000.000.000 bytes, como con el 3.13
py() {
  local grupo=$1 red=$2 orden=$3
  shift 3
  entorno "$grupo" || return 1
  docker run --rm --user "$USUARIO" -e HOME=/tmp --network "$red" --ulimit stack=8388608:1073741824 -w /repo \
    "${MONTAJES[@]}" -v "$INFORMES:/informes" -v "$CACHE:/cache" "$(python_de "$grupo")" "$ENTORNO/bin/$orden" "$@"
}
version_py() {  # la versión fijada en requirements*.txt
  sed -n "s/^$1==\([^ ]*\).*/$1 \1/p" "$SEGURIDAD"/requirements*.txt | head -1
}

secretos() {
  local gitleaks codigo
  gitleaks=$(imagen gitleaks)
  # toda la historia de git (con .gitleaksignore: los falsos positivos ya revisados), sin red y con el dueño del
  # repositorio (si no, git no lo abre); los valores salen tapados (--redact)
  docker run --rm --network none --user "$(stat -c %u:%g "$REPO")" "${MONTAJES[@]}" -v "$INFORMES:/informes" \
    "$gitleaks" git --redact --verbose --exit-code 0 --report-format json --report-path /informes/secretos.json /repo \
    > "$INFORMES/secretos.log" 2>&1
  codigo=$?
  # si no puede leer la historia, gitleaks dice «no leaks found» sin haber mirado nada
  if [ "$codigo" -eq 0 ] && ! grep -qE '[1-9][0-9]* commits scanned' "$INFORMES/secretos.log"; then
    echo "gitleaks no ha mirado ningún commit" >> "$INFORMES/secretos.log"
    codigo=90
  fi
  termina secretos "$codigo" "gitleaks $(version_de "$gitleaks")"
}

bandit() {
  # el código de la aplicación: sin las pruebas, las migraciones ni lo que no va en la imagen
  py "" none bandit -r . -q --exit-zero -f json -o /informes/bandit.json \
    -x './.git,./docker,./docs,./informes,*/migrations/*,*/tests*.py,*/tests/*,./nucleo/pruebas.py' \
    > "$INFORMES/bandit.log" 2>&1
  termina bandit $? "$(version_py bandit)"
}

semgrep() {
  # reglas del registro de Semgrep: Python, Django, OWASP Top 10 y secretos; sin enviar métricas. Hasta 30 s por regla
  # y fichero (los 5 de serie no bastan para importacion/reglas.py en un equipo cargado) y sin dejar de mirar un
  # fichero porque se le agote el tiempo a alguna regla (de serie, a la tercera se lo salta entero); lo que aun así no
  # acaba sale en la nota del informe
  py "" bridge semgrep scan --metrics=off --disable-version-check --quiet --timeout 30 --timeout-threshold 0 \
    --config p/python --config p/django --config p/owasp-top-ten --config p/secrets \
    --exclude 'tests*.py' --exclude 'tests' --exclude 'migrations' --exclude 'informes' --exclude 'pruebas.py' \
    --exclude 'docker/vendor' --json-output /informes/semgrep.json --sarif-output /informes/semgrep.sarif . \
    > "$INFORMES/semgrep.log" 2>&1
  termina semgrep $? "$(version_py semgrep)"
}

pip-audit() {
  # las librerías de la imagen, exactamente las de requirements.txt (versión y huella), sin instalarlas
  py "" bridge pip-audit --disable-pip --require-hashes --progress-spinner off --desc on --format json \
    --output /informes/pip-audit.json -r requirements.txt > "$INFORMES/pip-audit.log" 2>&1
  termina pip-audit $? "$(version_py pip-audit)"
}

osv-scanner() {
  local osv
  osv=$(imagen osv-scanner)
  # las de la imagen, las de las pruebas y las librerías web (docker/vendor); lo aceptado, en osv-scanner.toml
  docker run --rm --user "$USUARIO" -e HOME=/tmp -w /repo "${MONTAJES[@]}" -v "$INFORMES:/informes" "$osv" scan source \
    --config docker/seguridad/osv-scanner.toml -L requirements.txt -L requirements-dev.txt \
    -L docker/vendor/package-lock.json --format json --output-file /informes/osv-scanner.json \
    > "$INFORMES/osv-scanner.log" 2>&1
  termina osv-scanner $? "osv-scanner $(version_de "$osv")"
}

guarddog() {
  # cada librería de requirements-dev.txt (que lleva todas las de requirements.txt, con las mismas versiones, y las
  # de las pruebas): la descarga y la revisa sin instalarla
  py guarddog bridge guarddog pypi verify requirements-dev.txt --output-format json \
    > "$INFORMES/guarddog.json" 2> "$INFORMES/guarddog.log"
  termina guarddog $? "$(version_py guarddog)"
}

puertas-traseras() {
  # la prueba propia (nucleo/puertas_traseras.py, solo con la biblioteca estándar), sin red
  docker run --rm --network none --user "$USUARIO" -w /repo "${MONTAJES[@]}" -v "$INFORMES:/informes" "$PYTHON" \
    python -I nucleo/puertas_traseras.py --json /informes/puertas-traseras.json > "$INFORMES/puertas-traseras.log" 2>&1
  termina puertas-traseras $? "propia (ast, $(docker run --rm "$PYTHON" python -V 2>&1))"
}

trivy-config() {
  local trivy
  trivy=$(imagen trivy)
  # los Dockerfile del repositorio (docker/seguridad/Dockerfile no se construye: es la lista de herramientas)
  docker run --rm --user "$USUARIO" -e HOME=/tmp "${MONTAJES[@]}" -v "$INFORMES:/informes" -v "$CACHE/trivy:/cache" "$trivy" \
    config --cache-dir /cache --quiet --skip-files docker/seguridad/Dockerfile --format json \
    --output /informes/trivy-config.json /repo > "$INFORMES/trivy-config.log" 2>&1
  termina trivy-config $? "Trivy $(version_de "$trivy")"
}

checkov() {
  py checkov none checkov --directory . --framework dockerfile github_actions --skip-path docker/seguridad/Dockerfile \
    --skip-path informes --skip-download --soft-fail --output json > "$INFORMES/checkov.json" 2> "$INFORMES/checkov.log"
  termina checkov $? "$(version_py checkov)"
}

hadolint() {
  local hadolint
  hadolint=$(imagen hadolint)
  docker run --rm --network none --user "$USUARIO" "${MONTAJES[@]}" "$hadolint" hadolint --no-fail --format json \
    /repo/Dockerfile /repo/docker/proxy/Dockerfile /repo/docker/db/Dockerfile \
    > "$INFORMES/hadolint.json" 2> "$INFORMES/hadolint.log"
  termina hadolint $? "hadolint $(version_de "$hadolint")"
}

shellcheck() {
  local scripts
  # los scripts del servidor, del PC y de los exámenes (rutas desde la raíz del repositorio)
  mapfile -t scripts < <(cd "$REPO" && find docker -name '*.sh' | sort)
  py "" none shellcheck --format json1 --external-sources "${scripts[@]}" \
    > "$INFORMES/shellcheck.json" 2> "$INFORMES/shellcheck.log"
  termina shellcheck $? "$(version_py shellcheck-py)"
}

trivy-imagen() {
  local nombre=$1 cual=$2 trivy tar codigo
  trivy=$(imagen trivy)
  echo "$cual $(docker image inspect --format '{{.Id}}' "$cual" 2>/dev/null)" > "$INFORMES/trivy-$nombre.imagen"
  # la imagen, como fichero: Trivy la lee sin el socket de Docker (con él podría manejar el Docker del equipo)
  tar=$(mktemp -p "$CACHE" "imagen-$nombre-XXXXXX.tar")
  if docker save "$cual" -o "$tar"; then
    chmod 644 "$tar"
    docker run --rm --user "$USUARIO" -e HOME=/tmp -v "$tar:/imagen.tar:ro" -v "$INFORMES:/informes" -v "$CACHE/trivy:/cache" \
      "$trivy" image --cache-dir /cache --quiet --scanners vuln --input /imagen.tar --format json \
      --output "/informes/trivy-$nombre.json" > "$INFORMES/trivy-$nombre.log" 2>&1
    codigo=$?
  else
    codigo=91
  fi
  rm -f "$tar"
  termina "trivy-$nombre" "$codigo" "Trivy $(version_de "$trivy")"
}

espera() {  # espera <veces> <segundos entre una y otra> <orden...>: hasta que la orden salga bien (1 si nunca)
  local veces=$1 pausa=$2 intento
  shift 2
  for intento in $(seq "$veces"); do
    "$@" && return 0
    [ "$intento" -lt "$veces" ] && sleep "$pausa"
  done
  return 1
}

zap() {
  local app=$1 proxy=$2 db=${3:-$(imagen postgres)} zap red clave certs codigo=0
  zap=$(imagen zap)
  red=inventario-zap-$$
  clave=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
  certs=$(mktemp -d -p "$CACHE" certs-XXXXXX)
  # la pila de compose.yaml en pequeño, sin publicar nada: base, web (sin DEBUG, como en producción) y proxy con un
  # certificado de usar y tirar; ZAP llega al proxy por la red de Docker. Del proxy a web, TLS con los certificados
  # internos (los hace la imagen de la aplicación, como actualizar.sh; sus claves, para todos: son de usar y tirar)
  limpia() { docker rm -fv "$red-db" "$red-web" "$red-proxy" >/dev/null 2>&1; docker network rm "$red" >/dev/null 2>&1
             rm -rf "$certs"; }
  trap limpia RETURN
  {
    docker network create "$red" >/dev/null &&
    docker run -d --name "$red-db" --network "$red" --network-alias db -e POSTGRES_DB=inventario \
      -e POSTGRES_USER=inventario -e POSTGRES_PASSWORD="$clave" "$db" >/dev/null &&
    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=proxy -addext subjectAltName=DNS:proxy \
      -keyout "$certs/inventario.key" -out "$certs/inventario.crt" 2>/dev/null &&
    chmod 755 "$certs" && chmod 644 "$certs/inventario.key" && mkdir "$certs/internos" &&
    docker run --rm --user "$USUARIO" --read-only --cap-drop ALL --cap-add CHOWN --cap-add DAC_OVERRIDE \
      --cap-add FOWNER --security-opt no-new-privileges -e INVENTARIO_SECRET_KEY="$clave$clave" \
      -v "$certs/internos:/genera" "$app" python manage.py certificados_internos /genera &&
    chmod 644 "$certs/internos/web/web.key" "$certs/internos/proxy/proxy.key" &&
    espera 60 1 docker exec "$red-db" pg_isready -h 127.0.0.1 -U inventario -q &&
    docker run -d --name "$red-web" --network "$red" --network-alias web --read-only --tmpfs /tmp \
      --cap-drop ALL --security-opt no-new-privileges -e INVENTARIO_SECRET_KEY="$clave$clave" \
      -e INVENTARIO_BD_SERVIDOR=db -e INVENTARIO_BD_CLAVE="$clave" -e INVENTARIO_HOSTS=proxy \
      -e INVENTARIO_ORIGENES=https://proxy -v "$certs/internos/web:/certs-internos:ro" "$app" \
      sh -c 'python manage.py migrate --noinput >/dev/null && exec gunicorn --config config/gunicorn.conf.py config.wsgi' \
      >/dev/null &&
    docker run -d --name "$red-proxy" --network "$red" --network-alias proxy --read-only --tmpfs /tmp \
      --cap-drop ALL --security-opt no-new-privileges -v "$certs:/etc/nginx/certs:ro" \
      -v "$certs/internos/proxy:/etc/nginx/certs-internos:ro" "$proxy" >/dev/null &&
    espera 90 2 docker exec "$red-web" python -c "import ssl, urllib.request as u; \
      u.urlopen('https://proxy/cuentas/login/', context=ssl._create_unverified_context(), timeout=3)"
  } > "$INFORMES/zap.log" 2>&1 || {
    { echo "La aplicación no ha arrancado:"; docker logs --tail 30 "$red-web"; docker logs --tail 10 "$red-proxy"; } \
      >> "$INFORMES/zap.log" 2>&1
    termina zap 92 "ZAP $(version_de "$zap")"
    return
  }
  # baseline: solo mira (pasivo), un par de minutos; -I: los avisos no cambian el código de salida (el veredicto lo
  # decide informe_seguridad.py por el riesgo de cada alerta)
  mkdir -p "$INFORMES/zap" && chmod 777 "$INFORMES/zap"
  docker run --rm --network "$red" -v "$INFORMES/zap:/zap/wrk:rw" "$zap" zap-baseline.py -t https://proxy/ -m 2 -I \
    -J zap.json -r zap.html >> "$INFORMES/zap.log" 2>&1
  codigo=$?
  cp "$INFORMES/zap/zap.json" "$INFORMES/zap.json" 2>/dev/null
  cp "$INFORMES/zap/zap.html" "$INFORMES/zap-informe.html" 2>/dev/null
  { echo "--- web"; docker logs --tail 40 "$red-web"; } >> "$INFORMES/zap.log" 2>&1
  termina zap "$codigo" "ZAP $(version_de "$zap")"
}

EXAMENES="secretos bandit semgrep pip-audit osv-scanner guarddog puertas-traseras trivy-config checkov hadolint shellcheck"
[ $# -gt 0 ] || { echo "Uso: bash docker/seguridad/examenes.sh <examen> [...] (${EXAMENES// /, }, trivy-imagen, zap)" >&2
                  exit 2; }
examen=$1
shift
case "$examen" in
  trivy-imagen) [ $# -eq 2 ] || { echo "Uso: examenes.sh trivy-imagen <app|proxy|db> <imagen>" >&2; exit 2; } ;;
  zap) [ $# -ge 2 ] || { echo "Uso: examenes.sh zap <imagen app> <imagen proxy> [<imagen db>]" >&2; exit 2; } ;;
  *) [[ " $EXAMENES " == *" $examen "* ]] || { echo "No conozco el examen «$examen»" >&2; exit 2; } ;;
esac
echo "== Examen: $examen $*"
"$examen" "$@"
exit 0
