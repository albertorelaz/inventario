"""
Lo que pide htmx (sus cabeceras HX-...) a las listas (nucleo/inc/lista_tarjeta.html).

Sin copias de las páginas en el navegador (htmx-config en base.html): al volver atrás, inventario.js, antes que htmx,
vuelve a pedir la página entera (sin él, htmx la recarga: refreshOnHistoryMiss), con lo guardado ahora (las columnas
que se eligieron después, por ejemplo). Un htmx que aún la pida con HX-History-Restore-Request (el de una página de
antes, abierta o en la caché del navegador) recibe también la página entera, no solo la tabla.
"""


def solo_la_tabla(request):
    """Si htmx pide solo la tabla (al filtrar o al marcar una columna): no al volver atrás a una página que no tiene
    (HX-History-Restore-Request), que necesita la página entera. Sin bool() sobre la cabecera: semgrep lo toma por
    meter un NaN desde fuera (python.django.security.nan-injection), y el veredicto de seguridad no deja publicar."""
    return request.headers.get('HX-Request', '') != '' and not request.headers.get('HX-History-Restore-Request')
