#!/bin/sh
# Al arrancar el proxy (lo lanza el docker-entrypoint.sh de la imagen de nginx, como los demás de /docker-entrypoint.d):
# el puerto HTTPS publicado en el servidor (PUERTO_HTTPS del .env, que le pasa compose.yaml), para las redirecciones a
# https de nginx.conf, que si no mandarían siempre al 443 (en una segunda instalación con el 9443, a la primera). nginx
# no lee variables de entorno: se le deja un fichero en /tmp (lo único en lo que se escribe: el contenedor es de solo
# lectura), que incluye nginx.conf. Con el 443, o con algo que no es un puerto, no se deja nada y la redirección va sin
# puerto, al 443. Nunca falla: si fallara, el proxy no arrancaría
destino=/tmp/inventario
puerto=${PUERTO_HTTPS:-443}
case "$puerto" in
  ''|*[!0-9]*|0*) exit 0 ;;
esac
if [ "$puerto" -le 65535 ] && [ "$puerto" -ne 443 ]; then
  mkdir -p "$destino" 2>/dev/null \
    && printf 'set $puerto_https ":%s";\n' "$puerto" > "$destino/puerto_https.conf" 2>/dev/null
fi
exit 0
