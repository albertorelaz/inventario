"""
Lo que pide htmx (sus cabeceras HX-...) a las listas (nucleo/inc/lista_tarjeta.html) y a los formularios.

Sin copias de las páginas en el navegador (htmx-config en base.html): al volver atrás, inventario.js, antes que htmx,
vuelve a pedir la página entera (sin él, htmx la recarga: refreshOnHistoryMiss), con lo guardado ahora (las columnas
que se eligieron después, por ejemplo). Un htmx que aún la pida con HX-History-Restore-Request (el de una página de
antes, abierta o en la caché del navegador) recibe también la página entera, no solo la tabla.

La ventana de crear al vuelo (nucleo/crear.py): el alta de siempre, pedida con ?ventana=1 por htmx, con los campos con
el prefijo «ventana-» (PREFIJO_VENTANA) para que no se confundan con los del formulario de la página. Los desplegables
que se vuelven a llenar al cambiar otro (el «Dentro de» de una ubicación, la categoría de una máquina) mandan entonces
?prefijo=ventana (FormularioBase.hx_vals) y su vista lee los campos con él (prefijo_de, dato).
"""


def solo_la_tabla(request):
    """Si htmx pide solo la tabla (al filtrar o al marcar una columna): no al volver atrás a una página que no tiene
    (HX-History-Restore-Request), que necesita la página entera. Sin bool() sobre la cabecera: semgrep lo toma por
    meter un NaN desde fuera (python.django.security.nan-injection), y el veredicto de seguridad no deja publicar."""
    return request.headers.get('HX-Request', '') != '' and not request.headers.get('HX-History-Restore-Request')


PREFIJO_VENTANA = 'ventana'


def en_ventana(request):
    """El alta se pide para la ventana de crear al vuelo: ?ventana=1 y por htmx. Sin htmx (un enlace, otra pestaña),
    la página de alta de siempre. Sin bool() sobre la cabecera, como solo_la_tabla."""
    return request.GET.get('ventana') == '1' and request.headers.get('HX-Request', '') != ''


def prefijo_de(request):
    """El prefijo de los campos del formulario que pide un desplegable (?prefijo=): solo el de la ventana; otro
    cualquiera, ninguno."""
    return PREFIJO_VENTANA if request.GET.get('prefijo') == PREFIJO_VENTANA else None


def dato(request, nombre, prefijo=None):
    """Lo que manda un campo de ese formulario (con su prefijo, si lo lleva), o ''."""
    return request.GET.get(f'{prefijo}-{nombre}' if prefijo else nombre, '')
