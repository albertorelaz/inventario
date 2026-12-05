"""
Lo que pide htmx (sus cabeceras HX-...) a las listas (nucleo/inc/lista_tarjeta.html).

Sin copias de las páginas en el navegador (htmx-config en base.html): al volver atrás, htmx no tiene la página y la
vuelve a pedir entera (refreshOnHistoryMiss), con lo guardado ahora (las columnas que se eligieron después, por
ejemplo). Un htmx que aún la pida con HX-History-Restore-Request (de una página vieja en la caché del navegador)
recibe también la página entera, no solo la tabla.
"""


def solo_la_tabla(request):
    """Si htmx pide solo la tabla (al filtrar o al marcar una columna): no al volver atrás a una página que no tiene
    (HX-History-Restore-Request), que necesita la página entera."""
    return bool(request.headers.get('HX-Request')) and not request.headers.get('HX-History-Restore-Request')
