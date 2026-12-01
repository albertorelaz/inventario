#!/bin/bash
# La conversión de una base con datos, de las migraciones iniciales a las de hoy, comprobada campo a campo
# (docs/conversion/README.md). Uso, desde la raíz del repositorio (el código de después):
#
#   bash docs/conversion/comprueba.sh <carpeta con el código de antes> <base vacía> <carpeta para los ficheros>
#
# Con el código de antes: migrate, datos_de_ejemplo, filas_extra.py, el Excel de inventario (antes.xlsx), raras.py y
# la foto de la base (antes.json). Con el de después, sobre la misma base: migrate (migrate.log), la foto (despues.json)
# y el Excel (despues.xlsx). Al final, comprueba.py compara las dos fotos y los dos Excel y dice lo que no cuadra.
# Necesita el entorno de manage.py (INVENTARIO_BD_* y lo demás); la base la toma del segundo argumento.
set -euo pipefail
ANTES=$(cd "$1" && pwd)
export INVENTARIO_BD=$2
mkdir -p "$3"
SALIDA=$(cd "$3" && pwd)
AQUI=$(pwd)
PYTHON=${PYTHON:-python}
CONVERSION="$AQUI/docs/conversion"

echo "== Con el código de antes ($ANTES), en la base $INVENTARIO_BD"
cd "$ANTES"
"$PYTHON" manage.py migrate --noinput >/dev/null
"$PYTHON" manage.py datos_de_ejemplo >/dev/null
"$PYTHON" manage.py shell -c "exec(open('$CONVERSION/filas_extra.py').read())"
"$PYTHON" manage.py exporta_global "$SALIDA/antes.xlsx" >"$SALIDA/exporta_antes.log"
"$PYTHON" manage.py shell -c "exec(open('$CONVERSION/raras.py').read())"
FOTO="$SALIDA/antes.json" "$PYTHON" manage.py shell -c "exec(open('$CONVERSION/foto.py').read())"

echo "== Con el código de después ($AQUI), en la misma base"
cd "$AQUI"
"$PYTHON" manage.py migrate --noinput >"$SALIDA/migrate.log"
FOTO="$SALIDA/despues.json" "$PYTHON" manage.py shell -c "exec(open('$CONVERSION/foto.py').read())"
"$PYTHON" manage.py exporta_global "$SALIDA/despues.xlsx" >"$SALIDA/exporta_despues.log"
"$PYTHON" "$CONVERSION/comprueba.py" "$SALIDA"
