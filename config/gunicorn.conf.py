# gunicorn del inventario, dentro del contenedor "web" de Docker. Lo publica el contenedor "proxy" (nginx); el puerto
# 8000 no se publica, pero el propio servidor y los demás contenedores también llegan a él: por eso habla TLS 1.3 y
# solo atiende a quien enseñe un certificado de la autoridad interna (abajo): el del proxy, que también lleva la
# redirección (la misma imagen y configuración), y el de web, para su comprobación de salud. Además, la aplicación solo
# se fía de la IP del navegador y del HTTPS que dice el proxy (nucleo/proxy.py).
import os
import ssl
from pathlib import Path

bind = '0.0.0.0:8000'
workers = 3
timeout = 60
accesslog = '-'
errorlog = '-'
proc_name = 'inventario-web'
# gunicorn 26 abre un socket de control en ~/.gunicorn; el contenedor web es de solo lectura y no se usa
control_socket_disable = True

# Los certificados entre el proxy y la aplicación (nucleo/certificados_internos.py; en el servidor, certs-internos/web,
# que compose.yaml monta en /certs-internos): el de la aplicación, su clave y el de la autoridad, con el que se
# comprueba el del proxy. La imagen dice dónde (INVENTARIO_CERTS_INTERNOS, en el Dockerfile): si faltan, gunicorn no
# arranca, mejor que atender sin cifrar. Sin la variable (gunicorn a mano, fuera de la imagen), sin TLS.
CERTS_INTERNOS = os.environ.get('INVENTARIO_CERTS_INTERNOS', '')
if CERTS_INTERNOS:
    carpeta = Path(CERTS_INTERNOS)
    certfile, keyfile, ca_certs = (str(carpeta / nombre) for nombre in ('web.crt', 'web.key', 'ca.crt'))
    faltan = [nombre for nombre in (certfile, keyfile, ca_certs) if not os.path.isfile(nombre)]
    if faltan:
        raise SystemExit(f'Faltan los certificados internos ({", ".join(faltan)}): los hace actualizar.sh '
                         '(manage.py certificados_internos) en certs-internos/, y compose.yaml los monta.')
    # TLS mutuo: sin un certificado de la autoridad interna, la conexión no pasa del saludo
    cert_reqs = ssl.CERT_REQUIRED

    def ssl_context(conf, default_ssl_context_factory):
        """El de gunicorn (con lo de arriba), solo con TLS 1.3. gunicorn lo hace en cada conexión: lee los ficheros
        cada vez, y un certificado renovado vale sin reiniciar."""
        contexto = default_ssl_context_factory()
        contexto.minimum_version = ssl.TLSVersion.TLSv1_3
        return contexto
