# Inventario de red: una sola imagen para la web (gunicorn) y para el descubrimiento (escáner + escucha
# de ARP). La construye GitHub Actions (.github/workflows/pipeline.yml) y se guarda en ghcr.io. Tres etapas: vendor
# (Tabler, sus iconos, htmx y Cytoscape.js), ldap (compila python-ldap, con su compilador y sus -dev, que no pasan a
# la imagen) y la aplicación, la final.
# La imagen base va fijada por su huella (@sha256): cada construcción parte de la misma, y Dependabot propone la nueva
# cuando la reconstruyen (con sus parches) en una pull request, que se prueba en el PC (docker/local/pipeline.sh) antes
# de fusionarla.

# --- Tabler, sus iconos, htmx y Cytoscape.js (el mapa de la red): las mismas versiones y huellas que ../vendor para
# desarrollar fuera de Docker (README)
FROM python:3.15-slim-trixie@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS vendor
# con pipefail: si curl o printf fallan, la comprobación de las huellas (sha256sum, al final de una tubería) también
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /vendor
# La fuente de los iconos va en trozos, uno por grupo de iconos (core, arrows-1...): su hoja de estilos pide cada trozo
# solo para los suyos (unicode-range), y el navegador baja los que usa la página. Se bajan los de
# docker/vendor/fuentes-iconos.sha256 (con su huella; fuera de /vendor, que se sirve), y la construcción falla si la
# hoja de estilos pide otros (diff)
COPY docker/vendor/fuentes-iconos.sha256 /fuentes-iconos.sha256
RUN set -eux; \
    cdn=https://cdn.jsdelivr.net/npm; \
    mkdir -p tabler tabler-icons/fonts htmx cytoscape; \
    curl -fsSL -o tabler/tabler.min.css "$cdn/@tabler/core@1.8.1/dist/css/tabler.min.css"; \
    curl -fsSL -o tabler/tabler.min.js "$cdn/@tabler/core@1.8.1/dist/js/tabler.min.js"; \
    curl -fsSL -o tabler-icons/tabler-icons.min.css "$cdn/@tabler/icons-webfont@3.55.0/dist/tabler-icons.min.css"; \
    while read -r _ fichero; do \
      curl -fsSL -o "$fichero" "$cdn/@tabler/icons-webfont@3.55.0/dist/fonts/${fichero##*/}"; \
    done < /fuentes-iconos.sha256; \
    diff <(grep -o 'fonts/tabler-icons\.[a-z0-9-]*\.woff2' tabler-icons/tabler-icons.min.css | sort -u) \
         <(grep -o 'fonts/[^ ]*$' /fuentes-iconos.sha256 | sort -u); \
    curl -fsSL -o htmx/htmx.min.js "$cdn/htmx.org@2.0.11/dist/htmx.min.js"; \
    curl -fsSL -o cytoscape/cytoscape.min.js "$cdn/cytoscape@3.35.0/dist/cytoscape.min.js"; \
    { printf '%s\n' \
      '0234dbdc09581f1f2622ea770eee04dce4afdb3cf2ea228429081998e1cb9aee  tabler/tabler.min.css' \
      '8fd15a187ffa605a700bb9549725f5de4411ab0c5b6500c48526a2ad7bc10cb6  tabler/tabler.min.js' \
      'c82580efcce178cc780a9e97d18076f619bbfa5d55c4858b399a28808bf01df4  tabler-icons/tabler-icons.min.css' \
      'd6fdc75f204e6bdefa99b69bf1e6d4ac69b8a364f77929f45c13476b4000f717  htmx/htmx.min.js' \
      '71fa9ebec21a7ca2c40cff6aacc30d1f6464e363662ad4b2c197e1adc770cd94  cytoscape/cytoscape.min.js'; \
      cat /fuentes-iconos.sha256; } \
      | sha256sum -c -

# --- python-ldap (llega con django-auth-ldap, para entrar con las cuentas del dominio): no publica ruedas para Linux y
# se compila aquí. Su código fuente se descarga comprobando la huella de requirements.txt (su entrada, la única que se
# copia a ldap.txt) y la rueda se hace con él; resto.txt es requirements.txt sin esa entrada, lo que la imagen final
# instala comprobando las huellas. La imagen final solo lleva la rueda y las librerías de LDAP
FROM python:3.15-slim-trixie@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS ldap
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev libldap-dev libsasl2-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /ldap
COPY requirements.txt .
RUN python -c "import re; t = open('requirements.txt').read(); e = re.search(r'(?ms)^python-ldap==.*?(?=^\S|\Z)', t).group(0); open('ldap.txt', 'w').write(e); open('resto.txt', 'w').write(t.replace(e, ''))" \
    && pip download --require-hashes --no-deps --no-binary python-ldap --dest /fuente -r ldap.txt \
    && pip wheel --no-deps --wheel-dir /ruedas /fuente/*.tar.gz \
    && cp resto.txt /ruedas/

# --- la aplicación
FROM python:3.15-slim-trixie@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Madrid \
    INVENTARIO_VENDOR=/opt/vendor \
    INVENTARIO_ESTATICOS=/app/estaticos \
    INVENTARIO_CERTS_INTERNOS=/certs-internos
# herramientas del descubrimiento: arp-scan (barrido ARP), fping (ping) e iproute2 (interfaz y ruta del servidor). El
# SNMP lo lee pysnmp: sin el paquete snmp de Debian, que traería las herramientas de net-snmp (y Perl y sus fallos),
# también la que escribe en los equipos (solo lectura hacia los demás equipos, escaner/tests_seguridad.py). gnupg y
# postgresql-client-19: la copia cifrada que hace la web antes de sobrescribir el inventario con un Excel
# (importacion/copia.py, pg_dump | gpg). Su pg_dump tiene que ser el del PostgreSQL de compose.yaml, el 19 (no copia
# una base de una versión más nueva que la suya), y el de Debian trixie es el 17: viene del repositorio de PostgreSQL
# (apt.postgresql.org), firmado con su clave, que va en docker/pgdg (nucleo/tests_servidor.py comprueba su huella).
# libldap2 y libsasl2-2: lo que python-ldap necesita al funcionar (sin compilador ni -dev: la rueda viene de la etapa
# ldap). Antes, las actualizaciones de seguridad de Debian: la imagen de Python tarda unos días en rehacerse cuando
# sale un arreglo (zlib en noviembre de 2026) y Trivy pararía el pipeline. PARCHES (el día, lo pone el pipeline) hace
# que esta capa se rehaga cada día aunque la caché de la construcción la tenga: así entran los arreglos de Debian
# aunque no cambie nada más
COPY docker/pgdg/apt.postgresql.org.asc /etc/apt/keyrings/apt.postgresql.org.asc
ARG PARCHES=
RUN . /etc/os-release \
    && printf 'Types: deb\nURIs: %s\nSuites: %s-pgdg\nComponents: main\nSigned-By: %s\n' \
        https://apt.postgresql.org/pub/repos/apt "$VERSION_CODENAME" /etc/apt/keyrings/apt.postgresql.org.asc \
        > /etc/apt/sources.list.d/pgdg.sources \
    && apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends arp-scan fping gnupg iproute2 libldap2 libsasl2-2 \
        postgresql-client-19 tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin inventario
WORKDIR /app
COPY --from=ldap /ruedas /tmp/ruedas
# Las librerías, exactamente las de requirements.txt (versiones fijas, también las que traen las demás) y comprobando
# la huella de cada fichero que se descarga: lo que no coincida no se instala (requirements.in dice cómo se genera).
# python-ldap, de la rueda de la etapa ldap (aquí no hay compilador), hecha con el código fuente de su huella; las
# demás, de resto.txt (requirements.txt sin python-ldap). pip solo hace falta para instalar: se quita (con las copias
# viejas de urllib3, msgpack y setuptools que lleva dentro, que Trivy marca como fallos) para que la imagen lleve solo
# lo que usa la aplicación
RUN pip install --require-hashes --no-deps -r /tmp/ruedas/resto.txt \
    && pip install --no-deps --no-index /tmp/ruedas/python_ldap-*.whl && rm -rf /tmp/ruedas \
    && python -m pip uninstall --yes pip
COPY --from=vendor /vendor /opt/vendor
# el código, carpeta a carpeta (no «COPY . .»: así no entra nada que no se haya nombrado aquí, aunque .dockerignore
# se quede corto); una carpeta nueva de la aplicación se añade aquí
COPY manage.py ./
COPY accesos/ accesos/
COPY aplicaciones/ aplicaciones/
COPY certificados/ certificados/
COPY conexiones/ conexiones/
COPY config/ config/
COPY descubrimiento/ descubrimiento/
COPY escaner/ escaner/
COPY importacion/ importacion/
COPY licencias/ licencias/
COPY maquinas/ maquinas/
COPY nucleo/ nucleo/
COPY perifericos/ perifericos/
COPY personas/ personas/
COPY prestamos/ prestamos/
COPY red/ red/
COPY ubicaciones/ ubicaciones/
RUN INVENTARIO_SECRET_KEY=solo-para-construir python manage.py collectstatic --noinput >/dev/null
USER inventario
# gunicorn, con TLS 1.3 y solo para el proxy: los certificados de INVENTARIO_CERTS_INTERNOS (arriba), que monta
# compose.yaml; sin ellos no arranca (config/gunicorn.conf.py)
EXPOSE 8000
CMD ["gunicorn", "--config", "config/gunicorn.conf.py", "config.wsgi"]
