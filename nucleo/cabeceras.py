"""
Cabeceras de seguridad que pone la aplicación (las demás, el proxy y SecurityMiddleware).

Content-Security-Policy en todas las respuestas: el navegador solo carga scripts, estilos, imágenes y fuentes de la
propia aplicación (Tabler, htmx y los iconos van en /static), no deja enmarcar las páginas ni mandar formularios a
otra web. Las imágenes, también de data: y de blob: (las que hace en el navegador un script de la página: los iconos
del mapa de red, que en blob: se dibujan más deprisa; una imagen no ejecuta nada). Los scripts, solo de ficheros de
/static: ni <script> en la página ni onclick="..." en los atributos (los comportamientos van en
nucleo/static/inventario/inventario.js y tema.js), así que si algún día se colara HTML en una página, su script no se
ejecutaría. 'unsafe-inline' sigue en los estilos, por los atributos style de los colores (un estilo no ejecuta nada).
Una respuesta que ya trae la suya (el logo) se queda con la suya.

Lo que ve quien ha entrado (las listas, las fichas, las exportaciones) no se guarda en la caché del navegador
(Cache-Control: no-store): en un puesto compartido, el siguiente no lo ve con «Atrás» ni en la caché del disco. Ni en
su almacenamiento: htmx no guarda copias de las páginas (htmx-config en base.html) y «Atrás» las vuelve a pedir, y
tema.js, en cada página (también en la de entrar, a la que lleva «Salir»), borra las que guardaba antes.
"""
from django.utils.cache import add_never_cache_headers

POLITICA = '; '.join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))


class PoliticaDeContenido:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        respuesta = self.get_response(request)
        respuesta.headers.setdefault('Content-Security-Policy', POLITICA)
        return respuesta


class SinCacheConSesion:
    """Middleware, después de AuthenticationMiddleware (los estáticos no llegan aquí: los sirve antes WhiteNoise). Una
    respuesta que ya dice su Cache-Control (el logo) se queda con el suyo."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        respuesta = self.get_response(request)
        if request.user.is_authenticated and 'Cache-Control' not in respuesta:
            add_never_cache_headers(respuesta)
        return respuesta
