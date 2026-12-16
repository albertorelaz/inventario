#!/bin/bash
# Copia diaria de la base del inventario en Docker (la lanza inventario-copia.timer a las 02:30, que actualizar.sh
# instala y activa). Guarda 30 días en /root/backups/inventario_diarias, cifradas con la clave de clave_copias.sh:
# solo se abren con su clave privada y su contraseña. Con un fichero de argumento, la copia va ahí y no se borra sola
# (la de antes de actualizar de actualizar.sh).
# Restaurar una copia (con la web y el descubrimiento parados), en una base vacía: --clean sobre la que hay no borra
# las tablas que añadió una actualización posterior y la copia no se carga (docs/guia/copias.md). En /srv/inventario:
#   docker compose exec -T db dropdb -U inventario --force inventario
#   docker compose exec -T db createdb -U inventario --template=template0 inventario
#   bash cuenta_bd.sh --para-migrar     (la base, a nombre de la cuenta de la aplicación, que es la que carga la copia)
#   gpg --homedir /root/.inventario-copias -d FICHERO \
#     | docker compose exec -T db pg_restore -U inventario --role=aplicacion --no-owner -d inventario
#   docker compose run --rm --no-deps web python manage.py migrate --noinput
#   docker compose run --rm --no-deps web python manage.py prepara_grupos
#   bash cuenta_bd.sh     (el historial, otra vez solo para leer y añadir)
set -euo pipefail
# lo que escribe (la copia, la carpeta), solo para root: 600 y 700, también si se lanza a mano o desde actualizar.sh
umask 077
command -v gpg >/dev/null || { echo "Falta gpg en el servidor: apt-get install gnupg (sin internet, desde la réplica \
de paquetes interna). No se ha hecho la copia."; exit 1; }
cd "$(dirname "$0")"
export GNUPGHOME=${LLAVERO:-/root/.inventario-copias}
DIR=${INVENTARIO_COPIAS_DIR:-/root/backups/inventario_diarias}
FICHERO=${1:-$DIR/inventario_$(date +%Y%m%d_%H%M).dump.gpg}
if ! gpg --batch --list-keys 'Copias del inventario' >/dev/null 2>&1; then
  echo "No hay clave para cifrar las copias: créala con sudo bash /srv/inventario/clave_copias.sh"
  exit 1
fi
mkdir -p "$DIR"
chmod 700 "$DIR"
# una cada vez: la segunda espera (si no, en el mismo minuto, las dos escribirían el mismo .parcial)
exec 9>"$DIR/.bloqueo"
flock 9
# se cifra según sale: en el disco no queda nada en claro, ni a medias. Tiene que empezar por PGDMP (pg_dump -Fc):
# vacía o con otra cosa (un error de docker que sale con 0), falla
if ! docker compose exec -T db pg_dump -U inventario -Fc inventario |
     { read -r -n 5 inicio && [ "$inicio" = PGDMP ] && printf %s "$inicio" && cat; } |
     gpg --batch --yes --trust-model always -r 'Copias del inventario' -o "$FICHERO.parcial" --encrypt; then
  rm -f "$FICHERO.parcial"
  echo "La copia ha fallado o ha salido vacía"
  exit 1
fi
mv "$FICHERO.parcial" "$FICHERO"
# las de más de 30 días
find "$DIR" -name 'inventario_*.dump*' -mtime +30 -delete
# las copias cifradas que hay donde se ha dejado esta (con FICHERO, su carpeta; si no, la de las diarias)
CARPETA=$(dirname "$FICHERO")
echo "Copia hecha: $FICHERO ($(du -h "$FICHERO" | cut -f1)); copias guardadas en $CARPETA:" \
  "$(find "$CARPETA" -maxdepth 1 -type f -name '*.dump.gpg' | wc -l)"
