# PostgreSQL del inventario: la imagen oficial, fijada por su huella (@sha256: siempre la misma, y Dependabot propone la
# nueva cuando la reconstruyen), con las actualizaciones de seguridad de Debian que han salido después de ella (la
# oficial tarda en rehacerse: en noviembre de 2026 llevaba 57 fallos altos de krb5 y zlib ya arreglados en Debian).
# La construye el pipeline junto a las otras dos, la revisa con Trivy y la sube a ghcr.io (…/db); el servidor la usa
# si INVENTARIO_BD_IMAGEN lo dice (docker/servidor/compose.yaml). Mismo PostgreSQL, misma carpeta de datos y mismo
# arranque que la oficial (salvo que no empieza como root): se puede cambiar de una a otra sin tocar la base.
# PARCHES (el día, lo pone el pipeline) hace que la capa de los parches se rehaga cada día aunque esté en caché.
FROM postgres:19@sha256:4ea94de574c17f0372722806c949757050fbb1cd7648410fe45d6bba275cc00e
ARG PARCHES=
# Arranca ya como postgres (uid 999, el dueño de la carpeta de datos), no como root: la oficial empieza como root solo
# para dejar esa carpeta a su nombre y bajar a postgres con gosu, y en un volumen de Docker ya es suya. Así gosu no se
# usa y se quita (es un programa de Go que lleva sus propios fallos: 26 altos o críticos en noviembre de 2026)
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
    && rm -f /usr/local/bin/gosu
USER postgres
