#!/bin/bash
# Deja las copias cifradas de los últimos @DIAS@ días en @CARPETA@, que el servidor de copias recoge por SSH (solo
# lectura, rrsync). Solo los .dump.gpg: nada en claro. La lanza inventario-copia.service después de cada copia; la
# pone aplica_bastionado.sh.
set -euo pipefail
ORIGEN=${INVENTARIO_COPIAS_DIR:-/root/backups/inventario_diarias}
DESTINO=@CARPETA@
[ -d "$ORIGEN" ] || exit 0         # aún no hay copias
install -d -m 750 -o root -g @GRUPO@ "$DESTINO"
find "$ORIGEN" -maxdepth 1 -name 'inventario_*.dump.gpg' -mtime -@DIAS@ -print0 |
  while IFS= read -r -d '' copia; do
    nombre=$(basename "$copia")
    [ -e "$DESTINO/$nombre" ] && continue
    cp --preserve=timestamps "$copia" "$DESTINO/.$nombre.parcial"
    chgrp @GRUPO@ "$DESTINO/.$nombre.parcial"
    chmod 640 "$DESTINO/.$nombre.parcial"
    mv "$DESTINO/.$nombre.parcial" "$DESTINO/$nombre"
  done
find "$DESTINO" -maxdepth 1 -name 'inventario_*.dump.gpg' -mtime +@DIAS@ -delete
