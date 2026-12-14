# PostgreSQL del inventario: la imagen oficial sobre Alpine (musl y busybox en vez de glibc y Debian: menos programas y
# librerías, y menos fallos que vigilar), fijada por su huella (@sha256: siempre la misma, y Dependabot propone la nueva
# cuando la reconstruyen), con las actualizaciones de seguridad de Alpine que han salido después de ella (la oficial
# tarda en rehacerse: en noviembre de 2026, la de Debian llevaba 57 fallos altos de krb5 y zlib ya arreglados).
# La construye el pipeline junto a las otras dos, la revisa con Trivy y la sube a ghcr.io (…/db); el servidor la usa
# si INVENTARIO_BD_IMAGEN lo dice (docker/servidor/compose.yaml). Mismo PostgreSQL, misma carpeta de datos, mismo
# usuario y mismo arranque que la oficial de Debian (salvo que no empieza como root): sirve el volumen que ya hay, sin
# copiar los datos. Lo único que cambia con ella es cómo pasan a minúsculas algunas letras y la versión de ICU (el
# orden de la intercalación orden_natural): al cambiar de una a otra, los índices se rehacen una vez y se comprueban
# con amcheck, que va en la imagen (docker/servidor/rehace_indices.sh).
# PARCHES (el día, lo pone el pipeline) hace que la capa de los parches se rehaga cada día aunque esté en caché.
FROM postgres:19-alpine3.25@sha256:ccbaa9d38cdd48ded82d58c008539b7548dc854a5691aa1807f07f64d4104f54
ARG PARCHES=
# Arranca ya como postgres, no como root: la oficial empieza como root solo para dejar la carpeta de datos a su nombre
# y bajar a postgres con gosu, y en un volumen de Docker ya es suya. Así gosu no se usa y se quita (es un programa de
# Go que lleva sus propios fallos: 26 altos o críticos en noviembre de 2026).
# postgres, con el uid y el gid de la de Debian (999; en la de Alpine son el 70, y el gid 999 es el grupo ping, que aquí
# no se usa): el volumen que ya tiene el servidor sigue siendo suyo, sin chown, y se puede volver a la de Debian. Sus
# carpetas, las de los datos y la del socket, pasan a su nombre
RUN apk upgrade --no-cache \
    && rm -f /usr/local/bin/gosu \
    && delgroup ping \
    && sed -i 's/^postgres:x:70:70:/postgres:x:999:999:/' /etc/passwd \
    && sed -i 's/^postgres:x:70:/postgres:x:999:/' /etc/group \
    && chown -R postgres:postgres /var/lib/postgresql /run/postgresql \
    && [ "$(id -u postgres):$(id -g postgres)" = 999:999 ]
USER postgres
