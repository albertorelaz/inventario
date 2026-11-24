# gunicorn del inventario, dentro del contenedor "web" de Docker. Lo publica el contenedor "proxy" (nginx); el puerto
# 8000 no se publica, pero el propio servidor y los demás contenedores también llegan a él: la aplicación solo se fía
# de la IP del navegador y del HTTPS que dice el proxy (nucleo/proxy.py).
bind = '0.0.0.0:8000'
workers = 3
timeout = 60
accesslog = '-'
errorlog = '-'
proc_name = 'inventario-web'
# gunicorn 26 abre un socket de control en ~/.gunicorn; el contenedor web es de solo lectura y no se usa
control_socket_disable = True
