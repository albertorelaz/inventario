#!/bin/bash
# Las imágenes del inventario sin que el servidor salga a internet (IMAGENES="carga" en bastionado.conf): se
# descargan en el puesto de administración, se llevan al servidor por SSH y se cargan aquí. Dos pasos:
#
# 1. En el puesto de administración (con Docker e internet; por ejemplo el Debian de WSL de docker/local), con las
#    tres imágenes del .env del servidor (la aplicación, el proxy y la base), mejor cada una con su digest
#    (nombre:etiqueta@sha256:...: la «huella del registro» de cada una, en el resumen de la ejecución del pipeline que
#    la publicó y en su imagenes.sha256, docs/guia/huella-de-las-imagenes.md):
#      bash carga_imagenes.sh --prepara inventario-imagenes.tar.gz \
#        ghcr.io/USUARIO/REPOSITORIO:<versión>@sha256:... ghcr.io/USUARIO/REPOSITORIO/proxy:<versión>@sha256:... \
#        ghcr.io/USUARIO/REPOSITORIO/db:<versión>@sha256:...
#    Con el digest, Docker solo acepta esa imagen exacta (si alguien cambia la del registro, no coincide); con solo la
#    etiqueta, la que haya en ese momento (avisa). Deja el fichero, su .sha256 y su .imagenes (el identificador, las
#    capas y el digest de cada imagen). El .sha256 viaja con el fichero: protege de un fichero roto o cambiado por
#    error, no de quien pueda cambiar los dos; lo que ata la imagen al pipeline es el digest.
# 2. Se copian los tres ficheros al servidor (scp, desde la red de administración) y allí, como root:
#      bash carga_imagenes.sh inventario-imagenes.tar.gz
#    Comprueba la huella del fichero, carga las imágenes, comprueba que cada una es la que se preparó y que son las
#    del .env. Después, sudo bash /srv/inventario/comprueba_imagen.sh imagenes.sha256 (cada una, con el id que dio el
#    pipeline) y, como siempre, sudo bash /srv/inventario/actualizar.sh (con pull_policy: never, el «docker compose
#    pull» de actualizar.sh se las salta y usa estas; y no arranca una que no sea la de su huella).
set -euo pipefail

falla() { echo "ERROR: $*" >&2; exit 1; }
# La huella de las capas de una imagen (su contenido, tal cual): es la misma en cualquier Docker. El identificador
# (.Id) no: un Docker con el almacén de imágenes de containerd (Docker Desktop, Docker 29) da el del índice y el de
# Debian, el de la configuración, así que con dos Docker distintos no coincidiría aunque la imagen sea la misma.
huella_capas() { docker image inspect -f '{{join .RootFS.Layers ","}}' "$1" | sha256sum | cut -c1-64; }
# el digest del registro de una imagen descargada (el de su nombre, o el primero), o «-»
digest_de() {
  local todos d
  todos=$(docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' "$1")
  d=$(grep -F "${2}@sha256:" <<<"$todos" | head -1)
  [ -n "$d" ] || d=$(head -1 <<<"$todos")
  echo "${d#*@}" | grep -E '^sha256:[0-9a-f]{64}$' || echo -
}

if [ "${1:-}" = --prepara ]; then
  FICHERO=${2:?Uso: carga_imagenes.sh --prepara FICHERO.tar.gz IMAGEN[@sha256:DIGEST]...}
  shift 2
  [ $# -gt 0 ] || falla "faltan las imágenes"
  IMAGENES=() DIGESTS=()
  for ref in "$@"; do
    digest=""
    if [[ $ref == *@* ]]; then
      digest=${ref##*@}
      ref=${ref%@*}
      [[ $digest =~ ^sha256:[0-9a-f]{64}$ ]] || falla "«$digest» no es un digest (sha256: y 64 cifras hexadecimales)"
    fi
    # el nombre y la etiqueta (la que pone el .env): «registro:5000/a/b:etiqueta»; sin etiqueta, latest
    if [[ ${ref##*/} == *:* ]]; then nombre=${ref%:*} etiqueta=${ref##*:}; else nombre=$ref etiqueta=latest; fi
    if [ -n "$digest" ]; then
      docker pull "$nombre@$digest"
      docker tag "$nombre@$digest" "$nombre:$etiqueta"
    else
      echo "AVISO: $nombre:$etiqueta sin digest: se prepara la que tenga el registro ahora (mejor $nombre:$etiqueta@sha256:...)" >&2
      docker pull "$nombre:$etiqueta"
    fi
    if [ -n "$digest" ]; then
      docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' "$nombre:$etiqueta" | grep -qF "@$digest" ||
        falla "$nombre:$etiqueta: no tiene el digest que se pidió ($digest)"
      hay_digest=$digest
    else
      hay_digest=$(digest_de "$nombre:$etiqueta" "$nombre")
    fi
    IMAGENES+=("$nombre:$etiqueta")
    DIGESTS+=("$hay_digest")
  done
  docker save "${IMAGENES[@]}" | gzip > "$FICHERO"
  sha256sum "$FICHERO" | sed 's#  .*/#  #' > "$FICHERO.sha256"
  for i in "${!IMAGENES[@]}"; do
    imagen=${IMAGENES[$i]}
    echo "$imagen $(docker image inspect -f '{{.Id}}' "$imagen") $(huella_capas "$imagen") ${DIGESTS[$i]}"
  done > "$FICHERO.imagenes"
  echo "Hecho: $FICHERO ($(du -h "$FICHERO" | cut -f1)), $FICHERO.sha256 y $FICHERO.imagenes. Los digest (compáralos"
  echo "con los del pipeline, paso «Subir a ghcr.io», y con los de la página de cada imagen en el registro):"
  awk '{printf "   %s  %s\n", $1, ($4 == "" ? "-" : $4)}' "$FICHERO.imagenes"
  echo "Llévalos al servidor (scp) y allí: sudo bash carga_imagenes.sh $(basename "$FICHERO")"
  exit 0
fi

FICHERO=${1:?Uso: carga_imagenes.sh FICHERO.tar.gz (en el servidor) o --prepara (en el puesto)}
INVENTARIO_DIR=${INVENTARIO_DIR:-/srv/inventario}
[ "$(id -u)" = 0 ] || falla "lánzalo como root (sudo bash $0 $FICHERO)"
[ -f "$FICHERO.sha256" ] && [ -f "$FICHERO.imagenes" ] || falla "faltan $FICHERO.sha256 y $FICHERO.imagenes (los deja --prepara)"

echo "== La huella del fichero"
(cd "$(dirname "$FICHERO")" && sha256sum -c "$(basename "$FICHERO").sha256") || falla "la huella no coincide: no se carga"

echo "== Carga"
gunzip -c "$FICHERO" | docker load

echo "== Cada imagen, la que se preparó"
while read -r imagen id capas digest; do
  [ -n "$imagen" ] || continue
  aqui=$(docker image inspect -f '{{.Id}}' "$imagen" 2>/dev/null || true)
  [ -n "$aqui" ] || falla "$imagen: no está aquí después de cargar el fichero"
  # docker load no trae el digest del registro: se enseña el que se comprobó al prepararla
  origen="digest en el puesto: ${digest:--}"
  [ "${digest:--}" != - ] || origen="SIN DIGEST: se preparó por etiqueta"
  if [ "$aqui" = "$id" ]; then
    echo "   $imagen: bien ($origen)"
  elif [ -n "${capas:-}" ] && [ "$(huella_capas "$imagen")" = "$capas" ]; then
    echo "   $imagen: bien (las mismas capas; el identificador cambia de un Docker a otro; $origen)"
  else
    falla "$imagen: aquí es $aqui, y se preparó $id (con otras capas)"
  fi
done < "$FICHERO.imagenes"

if [ -f "$INVENTARIO_DIR/.env" ]; then
  echo "== Las del .env"
  for v in INVENTARIO_IMAGEN INVENTARIO_PROXY_IMAGEN INVENTARIO_BD_IMAGEN; do
    imagen=$(sed -n "s/^$v=//p" "$INVENTARIO_DIR/.env" | tail -1)
    # sin la de la base, la de compose.yaml
    [ -n "$imagen" ] || [ "$v" != INVENTARIO_BD_IMAGEN ] || imagen=postgres:19
    if docker image inspect "$imagen" >/dev/null 2>&1; then echo "   $v=$imagen: cargada"
    else echo "   AVISO: $v=$imagen no está cargada (¿otro nombre en el puesto?)"; fi
  done
fi
echo
echo "Ahora: sudo bash $INVENTARIO_DIR/actualizar.sh"
