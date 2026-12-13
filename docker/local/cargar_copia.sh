#!/bin/bash
# Carga en la base del PC una copia de la base del servidor (pg_dump -Fc) y BORRA lo que hubiera en la del PC: así se
# prueba una copia (docs/guia/copias.md) o una actualización en el PC antes de hacerla en el servidor.
# La copia lleva datos personales: se queda en el PC y el fichero se borra al acabar. Como root, con el
# inventario del PC ya creado (arrancar.sh):
#   wsl -d Debian -u root -- bash /mnt/c/<ruta del repositorio>/docker/local/cargar_copia.sh <fichero.dump>
set -euo pipefail
COPIA=${1:?Uso: cargar_copia.sh FICHERO.dump}
[ -s "$COPIA" ] || { echo "No existe o está vacía: $COPIA"; exit 1; }
cd /root/inventario-local

echo "== 1. Base del PC vacía"
docker compose stop web proxy >/dev/null 2>&1 || true
docker compose up -d --wait db
docker compose exec -T db dropdb -U inventario --if-exists --force inventario
docker compose exec -T db createdb -U inventario inventario

echo "== 2. Copia"
# sin dueños ni permisos del servidor (allí la base es de otro usuario); los avisos de eso no cuentan
docker compose exec -T db pg_restore -U inventario -d inventario --no-owner --no-privileges < "$COPIA" \
  || echo "   (pg_restore ha avisado de algo; se comprueba abajo)"
contar() { docker compose exec -T db psql -U inventario -d inventario -Atc "select count(*) from $1"; }
echo "   IPs: $(contar red_direccionip) · máquinas: $(contar maquinas_maquina) · personas: $(contar personas_contacto)"

echo "== 3. Al día con el código y arranque"
# lo cargado es de «inventario» (--no-owner): a nombre de la cuenta de la aplicación, con la que entra (arrancar.sh)
bash cuenta_bd.sh
docker compose run --rm --no-deps web python manage.py migrate --noinput
docker compose up -d --wait
shred -u "$COPIA" 2>/dev/null || rm -f "$COPIA"
echo "   fichero de la copia borrado"
echo "Listo: https://localhost:9443 (entra con tu cuenta del servidor)"
