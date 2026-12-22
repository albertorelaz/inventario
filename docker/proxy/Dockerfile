# Proxy HTTPS del inventario: nginx de la rama mainline (la más reciente, la que recomienda nginx), en la imagen
# oficial "unprivileged" de NGINX (corre con su usuario nginx, uid 101, nunca como root) y en su variante "slim" (sin
# los módulos que no se usan, como los filtros de imágenes o XSLT: menos librerías que puedan tener fallos). Lo
# construye el pipeline junto a la imagen de la aplicación; Dependabot avisa cuando sale otra versión, y cuando la
# reconstruyen (va fijada por su huella).
# Como no es root, la clave del certificado tiene que poder leerla el grupo 101: lo preparan actualizar.sh (en el
# servidor) y docker/local/arrancar.sh (en el PC).
FROM nginxinc/nginx-unprivileged:1.31-alpine-slim@sha256:a8cb0f33d51fa107c96fd2bd3a71aaf564ec131e9d2bdf8700944f0ed8b170d7
USER root
# Arreglos de seguridad publicados después de la imagen base (Trivy no deja subir la imagen sin ellos). La imagen
# oficial tarda en rehacerse: nginx 1.30.7 salió el 18/11/2026 con 4 fallos críticos arreglados y la etiqueta
# 1.30-alpine-slim seguía en 1.30.6; en diciembre de 2026, la 1.31-alpine-slim va por la 1.31.7 y nginx.org por la
# 1.31.10. "apk upgrade" pone al día los paquetes de Alpine, pero no mueve nginx, que la imagen deja fijado en
# /etc/apk/world: se pide aparte al repositorio mainline de nginx.org (su clave ya está en /etc/apk/keys), dentro de
# la rama de la base (NGINX_VERSION sin el último número: 1.31) y siempre el de nginx.org, nunca el de Alpine, que usa
# otras rutas. Los *.apk-new son las configuraciones de ejemplo del paquete nuevo: sobran.
RUN printf '@nginx https://nginx.org/packages/mainline/alpine/v%s/main\n' "$(cut -d. -f1,2 /etc/alpine-release)" \
        >> /etc/apk/repositories \
    && apk upgrade --no-cache \
    && apk add --no-cache --upgrade "nginx@nginx~${NGINX_VERSION%.*}" \
    && rm -f /etc/nginx/*.apk-new /etc/nginx/conf.d/*.apk-new \
    && nginx -v
COPY nginx.conf /etc/nginx/conf.d/default.conf
# el puerto HTTPS publicado, para las redirecciones a https (lo lanza al arrancar el docker-entrypoint.sh de la imagen)
COPY --chmod=755 puerto-https.sh /docker-entrypoint.d/40-puerto-https.sh
USER 101
