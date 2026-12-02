#!/bin/bash
# Enseña la huella de las imágenes del inventario (la de la aplicación, la del proxy y la de la base) y la compara con
# la que tienen que tener: la que dio el pipeline que las construyó, las examinó y las publicó (en el resumen de su
# ejecución y en su artefacto imagenes.sha256). Cada imagen tiene dos, las dos sha256
# (docs/guia/huella-de-las-imagenes.md):
#   huella del registro  la de su manifiesto en el registro: con ella se descarga (INVENTARIO_IMAGEN=…@sha256:…) y se
#                        comprueba en el registro. docker save/load no la lleva
#   id de la imagen      la de su configuración, que lleva la de cada capa: la misma en cualquier Docker y después de
#                        llevarla con docker save/load (INVENTARIO_IMAGEN_ID)
# Uso, como root, en la carpeta de la instalación (bash /srv/inventario/comprueba_imagen.sh) o en una copia de esta:
#   comprueba_imagen.sh                   las imágenes que arranca docker compose en esta carpeta (las del .env, o las
#                                         que ponga un compose.override.yaml o COMPOSE_FILE) y las de los contenedores
#                                         en marcha, con las huellas del .env (la de INVENTARIO_IMAGEN=…@sha256:… y el
#                                         id de INVENTARIO_IMAGEN_ID; lo mismo, las del proxy y las de la base)
#   comprueba_imagen.sh imagenes.sha256   las imágenes que dice ese fichero, con sus huellas, haya .env o no: en el
#                                         puesto de administración antes de docker save, y en el servidor después de
#                                         docker load (antes o después de poner sus líneas en el .env)
#   comprueba_imagen.sh IMAGEN HUELLA...  cada imagen con su huella del registro o su id
# Sale con 0 si todas coinciden, con 1 si alguna no (o no está, o la huella está mal escrita) y con 3 si alguna no
# tiene con qué compararla. actualizar.sh lo usa para saber qué imagen arranca cada servicio (--imagen db, web o
# proxy), para no descargar la que ya está (--ya-esta db, web o proxy, que no dice nada) y para no arrancar una que no
# es (--para-arrancar: solo las que arranca docker compose y, con INVENTARIO_HUELLA_OBLIGATORIA=si, una sin huella
# tampoco).
set -euo pipefail

uso() {
  echo "Uso: bash comprueba_imagen.sh [imagenes.sha256 | IMAGEN HUELLA [IMAGEN HUELLA...]]" >&2
  echo "     (sin nada: las imágenes que arranca docker compose aquí y las de los contenedores en marcha, con las" >&2
  echo "     huellas del .env)" >&2
  exit 2
}

MODO=todo
case "${1:-}" in
  --para-arrancar) MODO=arrancar; shift ;;
  --ya-esta | --imagen) MODO=${1#--}; SERVICIO=${2:-}; shift 2 || uso ;;
  -h | --help) uso ;;
esac
FICHERO=
PARES=()
if [ "$MODO" != todo ]; then
  [ $# = 0 ] || uso
elif [ $# = 1 ]; then
  [ -f "$1" ] || { echo "No existe el fichero $1" >&2; exit 2; }
  FICHERO=$(realpath "$1")
elif [ $# -gt 1 ]; then
  [ $(($# % 2)) = 0 ] || uso
  PARES=("$@")
fi
cd "$(dirname "$(realpath "$0")")"

# cada grupo: la variable de su imagen (INVENTARIO_<grupo> y su id, INVENTARIO_<grupo>_ID), su servicio principal, su
# nombre, sus servicios en compose.yaml (nucleo/tests_servidor.py) y lo que no es si no coincide
GRUPOS=("IMAGEN|web|la aplicación|web descubrimiento tareas lecturas|la imagen que publicó el pipeline"
        "PROXY_IMAGEN|proxy|el proxy|proxy redireccion|la imagen que publicó el pipeline"
        "BD_IMAGEN|db|la base|db|la imagen que publicó el pipeline")
BASE_DE_COMPOSE=postgres:17     # la de la base si no se dice INVENTARIO_BD_IMAGEN (compose.yaml)

# el valor de una variable en un fichero con la forma del .env: el de la última línea que la pone, sin espacios ni
# comillas a los lados ni el comentario de detrás
del_fichero() {
  local linea valor
  linea=$(grep -E "^[[:space:]]*(export[[:space:]]+)?$1[[:space:]]*=" "$2" | tail -1 || true)
  valor=${linea#*=}
  valor=${valor//$'\r'/}
  valor=${valor#"${valor%%[![:space:]]*}"}
  if [[ "$valor" =~ ^\"([^\"]*)\" || "$valor" =~ ^\'([^\']*)\' ]]; then
    valor=${BASH_REMATCH[1]}
  else
    valor=${valor%%[[:space:]]#*}
    valor=${valor%"${valor##*[![:space:]]}"}
  fi
  printf '%s\n' "$valor"
}
# el de una variable del .env tal como la ve docker compose (la del entorno, si está ahí, antes que la del .env): de
# docker compose config --environment o, si este docker compose no lo tiene, leída aquí igual
ENTORNO=
del_env() {
  if [ -n "$ENTORNO" ]; then
    { grep -E "^$1=" <<<"$ENTORNO" || true; } | tail -1 | cut -d= -f2-
  elif [ -n "${!1+x}" ]; then
    printf '%s\n' "${!1}"
  else
    del_fichero "$1" .env
  fi
}
# la huella de una referencia con @sha256:… (nada si va por etiqueta)
huella_de() {
  case "$1" in *@*) printf '%s\n' "${1##*@}" ;; esac
}
bien_escrita() {
  [[ "$1" =~ ^sha256:[0-9a-f]{64}$ ]]
}

# lo que arranca docker compose en esta carpeta, con el compose.override.yaml o el COMPOSE_FILE que haya: una línea
# «servicio|imagen» por cada servicio activo. Sale de su configuración en JSON, leída por su sangría (la de docker
# compose: sin jq, que no está en todos los servidores)
SERVICIOS=''
lee_compose() {
  local json linea dentro='' servicio=''
  local re_servicio='^    "([^"]+)": \{$' re_imagen='^      "image": "([^"]*)",?$'
  if ! json=$(docker compose config --format json 2>/dev/null); then
    echo "docker compose no entiende la configuración de $PWD (compose.yaml y .env):" >&2
    docker compose config --quiet >&2 || true
    exit 2
  fi
  while IFS= read -r linea; do
    if [ "$linea" = '  "services": {' ]; then
      dentro=1
    elif [[ "$linea" =~ ^\ \ [^\ ] ]]; then
      dentro=''
    elif [ -n "$dentro" ] && [[ "$linea" =~ $re_servicio ]]; then
      servicio=${BASH_REMATCH[1]}
    elif [ -n "$dentro" ] && [[ "$linea" =~ $re_imagen ]]; then
      SERVICIOS+="$servicio|${BASH_REMATCH[1]}"$'\n'
    fi
  done <<<"$json"
}
imagen_de() {
  { grep -m1 "^$1|" <<<"$SERVICIOS" || true; } | cut -d'|' -f2-
}

# el almacén de imágenes de este Docker: con el de containerd (el de Docker 29 en una instalación nueva), el id que da
# Docker es el de su manifiesto, no el de su configuración. Si no se sabe, como si fuera ese: así sale bien siempre
ALMACEN=''
almacen() {
  local estado
  if [ -z "$ALMACEN" ]; then
    estado=$(docker info --format '{{.DriverStatus}}' 2>/dev/null || true)
    ALMACEN=containerd
    [[ -z "$estado" || "$estado" == *io.containerd.snapshotter* ]] || ALMACEN=clasico
  fi
  [ "$ALMACEN" = "$1" ]
}

# lo que sabe este Docker de una imagen (por su nombre o su id): L_ID, el id (sha256 de la configuración), L_HUELLAS,
# sus huellas de manifiesto (las del registro con las que se descargó, si las sabe), L_DOCKER, el id que le da
# Docker, y L_VERSION. Si no está o no se puede saber su id, falla y lo dice en L_FALLO. Con el almacén de containerd,
# el id de la configuración sale del manifest.json de docker save. Cada dato, con una plantilla aparte que entienden
# todos los docker (una con .Descriptor, por ejemplo, falla en los que no lo tienen)
lee_imagen() {
  local digests version revision configs
  L_ID='' L_HUELLAS='' L_DOCKER='' L_VERSION=''
  L_FALLO="no está en este Docker (descárgala o cárgala con docker load)"
  L_DOCKER=$(docker image inspect --format '{{.Id}}' "$1" 2>/dev/null) || return 1
  bien_escrita "$L_DOCKER" || return 1
  digests=$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$1" 2>/dev/null || true)
  version=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.version"}}' "$1" \
    2>/dev/null || true)
  revision=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$1" \
    2>/dev/null || true)
  L_HUELLAS=$(while read -r d; do echo "${d##*@}"; done <<<"$digests")
  if almacen containerd; then
    L_HUELLAS=$(printf '%s\n%s\n' "$L_HUELLAS" "$L_DOCKER")
    L_FALLO="no se ha podido leer su configuración (docker save)"
    configs=$(docker save "$1" | tar -xOf - manifest.json | grep -oE '"Config": *"(blobs/sha256/)?[0-9a-f]{64}' |
      grep -oE '[0-9a-f]{64}$') || return 1
    # una sola plataforma: con varias, no se sabría cuál es la que arranca
    L_FALLO="trae $(wc -l <<<"$configs") plataformas: no se sabe cuál comprobar"
    [ "$(wc -l <<<"$configs")" = 1 ] || return 1
    L_ID=sha256:$configs
  else
    L_ID=$L_DOCKER
  fi
  L_HUELLAS=$(grep -E '^sha256:[0-9a-f]{64}$' <<<"$L_HUELLAS" | sort -u | tr '\n' ' ' || true)
  L_HUELLAS=${L_HUELLAS% }
  L_VERSION=${version}${revision:+ (commit $revision)}
  L_FALLO=''
}

# compara lo que hay (lee_imagen) con lo que se espera: el id, la huella del registro o una que vale por cualquiera
# de las dos (las de IMAGEN HUELLA). Deja en RESULTADO bien, mal o sin (si no se espera nada) y en MOTIVO por qué
compara() {
  local id=$1 huella=$2 cualquiera=$3 huellas=${L_HUELLAS// /$'\n'}
  RESULTADO=bien MOTIVO=''
  if [ -z "$id$huella$cualquiera" ]; then
    RESULTADO=sin
    return
  fi
  if [ -n "$id" ] && [ "$id" != "$L_ID" ]; then
    RESULTADO=mal MOTIVO="su id no es el que se espera"
  fi
  if [ -n "$huella" ] && ! grep -qxF "$huella" <<<"$huellas"; then
    RESULTADO=mal MOTIVO="${MOTIVO:+$MOTIVO y }su huella del registro no es la que se espera"
    [ -n "$L_HUELLAS" ] || MOTIVO="$MOTIVO (Docker no se la sabe: si se cargó con docker load, compara su id)"
  fi
  if [ -n "$cualquiera" ] && [ "$cualquiera" != "$L_ID" ] && ! grep -qxF "$cualquiera" <<<"$huellas"; then
    RESULTADO=mal MOTIVO="ni su id ni su huella del registro son esa"
  fi
}

dato() { echo "   $1 $2"; }

ERRORES=0
SIN=0
GRUPO=IMAGEN
QUE="la imagen que publicó el pipeline"
# una imagen: la enseña, la compara y la cuenta (GRUPO y QUE, los de su grupo; sin GRUPO, la de otro servicio)
comprueba() {  # título referencia id_esperado huella_esperada cualquiera origen [nota]
  local titulo=$1 ref=$2 id=$3 huella=$4 cualquiera=$5 origen=$6 nota=${7:-} valor
  echo "== $titulo: ${ref:-(sin imagen)}"
  [ -z "$nota" ] || echo "   $nota"
  for valor in "$id" "$huella" "$cualquiera"; do
    if [ -n "$valor" ] && ! bien_escrita "$valor"; then
      echo "   MAL: «$valor» ($origen) no es una huella: tiene que ser sha256: y 64 cifras hexadecimales"
      ERRORES=$((ERRORES + 1))
      return
    fi
  done
  if [ -z "$ref" ] || ! lee_imagen "$ref"; then
    echo "   MAL: ${L_FALLO:-no está en este Docker}"
    ERRORES=$((ERRORES + 1))
    return
  fi
  dato "id de la imagen:    " "$L_ID"
  dato "huella del registro:" "${L_HUELLAS:-ninguna (Docker no la sabe: la imagen se cargó con docker load)}"
  [ -z "$L_VERSION" ] || dato "versión:            " "$L_VERSION"
  compara "$id" "$huella" "$cualquiera"
  [ -z "$id" ] || dato "id esperado:        " "$id ($origen)"
  [ -z "$huella" ] || dato "huella esperada:    " "$huella ($origen)"
  [ -z "$cualquiera" ] || dato "huella esperada:    " "$cualquiera (la del id o la del registro)"
  case $RESULTADO in
    bien) echo "   BIEN: es la imagen de esa huella" ;;
    mal)
      echo "   MAL: $MOTIVO: no es $QUE"
      ERRORES=$((ERRORES + 1)) ;;
    sin)
      if [ -z "$GRUPO" ]; then
        echo "   AVISO: no es un servicio del inventario (¿un compose.override.yaml?): no hay con qué compararla"
      else
        echo "   AVISO: no hay con qué compararla (ni INVENTARIO_${GRUPO}=…@sha256:… ni INVENTARIO_${GRUPO}_ID en"
        echo "   $origen): no se sabe si es $QUE"
      fi
      SIN=$((SIN + 1)) ;;
  esac
}

# los contenedores en marcha de esta instalación con la imagen de un grupo: los que la usan y los que usan otra (que
# también se comparan)
contenedores() {  # "servicios…" id_del_docker_de_la_imagen id_esperado huella_esperada origen
  local servicios=$1 la_de_compose=$2 id=$3 huella=$4 origen=$5 nombre servicio imagen mismos=''
  local -A otros=()
  while IFS='|' read -r nombre servicio imagen; do
    [[ " $servicios " == *" $servicio "* ]] || continue
    if [ "$imagen" = "$la_de_compose" ]; then
      mismos="${mismos:+$mismos, }${nombre#/}"
    else
      otros[$imagen]="${otros[$imagen]:+${otros[$imagen]}, }${nombre#/}"
    fi
  done <<<"$EN_MARCHA"
  [ -z "$mismos" ] || dato "en marcha:          " "$mismos (con esta imagen)"
  for imagen in "${!otros[@]}"; do
    comprueba "En marcha con otra imagen (${otros[$imagen]})" "$imagen" "$id" "$huella" "" "$origen"
  done
}

if [ ${#PARES[@]} -gt 0 ]; then
  for ((i = 0; i < ${#PARES[@]}; i += 2)); do
    valor=${PARES[i + 1]}
    comprueba "Imagen" "${PARES[i]}" "" "" "${valor,,}" "la que se ha dicho"
  done
elif [ -n "$FICHERO" ]; then
  # las imágenes del fichero con sus huellas. El .env, si lo hay, solo para decir si ya las arranca
  origen=$(basename "$FICHERO")
  [ ! -f .env ] || ENTORNO=$(docker compose config --environment 2>/dev/null || true)
  for grupo in "${GRUPOS[@]}"; do
    IFS='|' read -r GRUPO principal titulo servicios QUE <<<"$grupo"
    ref=$(del_fichero "INVENTARIO_$GRUPO" "$FICHERO")
    # el pipeline escribe las tres: uno al que le falta una (recortado o mal copiado) no vale
    if [ -z "$ref" ]; then
      echo "== ${titulo^} ($servicios): (sin imagen)"
      echo "   MAL: $origen no trae INVENTARIO_$GRUPO: no es el que escribe el pipeline (vuelve a copiarlo entero)"
      ERRORES=$((ERRORES + 1))
      continue
    fi
    id=$(del_fichero "INVENTARIO_${GRUPO}_ID" "$FICHERO")
    id=${id,,}
    nota=''
    if [ -f .env ]; then
      ref_env=$(del_env "INVENTARIO_$GRUPO")
      id_env=$(del_env "INVENTARIO_${GRUPO}_ID")
      [ -n "$ref_env" ] || [ "$GRUPO" != BD_IMAGEN ] || ref_env=$BASE_DE_COMPOSE
      if [ "$ref_env" != "$ref" ] || [ "${id_env,,}" != "$id" ]; then
        nota="en el .env, otra: ${ref_env:-(ninguna)}${id_env:+ con el id $id_env} (para arrancar estas, sus líneas"
        nota="$nota INVENTARIO_* en el .env)"
      fi
    fi
    huella=$(huella_de "$ref")
    comprueba "${titulo^} ($servicios)" "$ref" "$id" "${huella,,}" "" "$origen" "$nota"
  done
else
  if [ ! -f .env ]; then
    echo "Falta $PWD/.env: lánzalo en la carpeta de la instalación o di un imagenes.sha256 (o IMAGEN HUELLA)" >&2
    exit 2
  fi
  ENTORNO=$(docker compose config --environment 2>/dev/null || true)
  lee_compose
  EN_MARCHA=''
  if [ "$MODO" = todo ]; then
    cids=$(docker compose ps -q --status running 2>/dev/null || true)
    if [ -n "$cids" ]; then
      # shellcheck disable=SC2086
      EN_MARCHA=$(docker inspect --format \
        '{{.Name}}|{{index .Config.Labels "com.docker.compose.service"}}|{{.Image}}' $cids 2>/dev/null || true)
    fi
  fi
  DEL_INVENTARIO=''
  for grupo in "${GRUPOS[@]}"; do
    IFS='|' read -r GRUPO principal titulo servicios QUE <<<"$grupo"
    DEL_INVENTARIO="$DEL_INVENTARIO $servicios"
    [[ "$MODO" != ya-esta && "$MODO" != imagen ]] || [ "$SERVICIO" = "$principal" ] || continue
    # la que arranca docker compose; lo que se espera, lo del .env
    ref=$(imagen_de "$principal")
    if [ "$MODO" = imagen ]; then
      printf '%s\n' "$ref"
      exit
    fi
    ref_env=$(del_env "INVENTARIO_$GRUPO")
    id=$(del_env "INVENTARIO_${GRUPO}_ID")
    huella=$(huella_de "$ref_env")
    id=${id,,} huella=${huella,,}
    if [ "$MODO" = ya-esta ]; then
      # sin decir nada: 0 si ya está la de su huella (y no hace falta descargarla)
      [ -n "$id$huella" ] && { [ -z "$id" ] || bien_escrita "$id"; } && { [ -z "$huella" ] || bien_escrita "$huella"; } &&
        lee_imagen "$ref" && compara "$id" "$huella" "" && [ "$RESULTADO" = bien ]
      exit
    fi
    nota=''
    if [ -n "$ref_env" ] && [ "$ref_env" != "$ref" ]; then
      nota="en el .env: $ref_env (docker compose arranca la de arriba: la cambia un compose.override.yaml o COMPOSE_FILE)"
    fi
    L_DOCKER=''
    comprueba "${titulo^} ($servicios)" "$ref" "$id" "$huella" "" .env "$nota"
    la_de_compose=${L_DOCKER:-ninguna}
    # los demás servicios del grupo, si docker compose les pone otra
    for servicio in $servicios; do
      imagen=$(imagen_de "$servicio")
      if [ -n "$imagen" ] && [ "$imagen" != "$ref" ]; then
        comprueba "${servicio^} arranca con otra imagen" "$imagen" "$id" "$huella" "" .env \
          "(la cambia un compose.override.yaml o COMPOSE_FILE)"
      fi
    done
    [ -z "$EN_MARCHA" ] || contenedores "$servicios" "$la_de_compose" "$id" "$huella" .env
  done
  [[ "$MODO" != ya-esta && "$MODO" != imagen ]] || uso
  # y un servicio que no es del inventario (de un compose.override.yaml, por ejemplo): no hay con qué compararlo
  GRUPO=''
  while IFS='|' read -r servicio imagen; do
    [ -n "$servicio" ] && [[ " $DEL_INVENTARIO " != *" $servicio "* ]] || continue
    comprueba "Otro servicio ($servicio)" "$imagen" "" "" "" .env
  done <<<"$SERVICIOS"
fi

echo
MAL_PUESTA=''
if [ -z "$FICHERO" ] && [ ${#PARES[@]} = 0 ]; then
  # si, sí, yes, true o 1: sin huella no se arranca; no, false, 0 o nada: avisa y sigue; otra cosa, mejor no adivinarla
  OBLIGATORIA=$(del_env INVENTARIO_HUELLA_OBLIGATORIA)
  obligatoria=${OBLIGATORIA,,}
  obligatoria=${obligatoria//Í/í}
  case "$obligatoria" in
    si | sí | s | yes | y | true | 1)
      if [ "$MODO" = arrancar ] && [ "$SIN" -gt 0 ]; then
        echo "ERROR: con INVENTARIO_HUELLA_OBLIGATORIA=si, cada imagen tiene que tener su huella en el .env"
        ERRORES=$((ERRORES + SIN))
      fi ;;
    '' | no | n | false | 0) ;;
    *)
      echo "ERROR: INVENTARIO_HUELLA_OBLIGATORIA=«$OBLIGATORIA» en el .env: tiene que ser si o no"
      MAL_PUESTA=si ;;
  esac
fi
if [ "$ERRORES" -gt 0 ]; then
  echo "ERROR: $ERRORES de las imágenes no $([ "$ERRORES" = 1 ] && echo es || echo son) la de su huella o no se han podido"
  echo "comprobar (docs/guia/huella-de-las-imagenes.md)"
  exit 1
elif [ -n "$MAL_PUESTA" ]; then
  exit 1
elif [ "$SIN" -gt 0 ]; then
  echo "AVISO: $SIN de las imágenes sin huella con la que compararla: pon la de su versión en el .env"
  echo "(docs/guia/huella-de-las-imagenes.md)"
  exit 3
fi
echo "Bien: cada imagen es la de su huella."
