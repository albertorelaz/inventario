"""
«Columnas» en cada lista (nucleo/inc/lista_tarjeta.html): qué columnas de su tabla se ven, por cuenta y por lista.

- Cada tabla (nucleo.tablas.TablaBase) dice qué columnas ofrece en la lista que se ve y cuáles salen por defecto; la
  primera (el nombre, con su enlace) sale siempre. Una lista es su tabla y, en las máquinas y los periféricos, la
  opción del menú (su categoría, o físicas o virtuales; su tipo): TablaBase.lista().
- Lo elegido se guarda en el servidor (PreferenciaLista): de cada columna ofrecida, si se ve o no; la que llegue
  después (un campo personalizado nuevo) sale como diga su lista. «Restablecer» lo borra. Cada cuenta ve y cambia
  solo lo suyo: la página lo lee y lo guarda siempre de la cuenta que ha entrado.
- Se aplica en el servidor: la tabla solo pinta y lee lo que se ve (TablaBase). Vale para la página de la lista y
  para la pestaña de una ficha con la lista de otra tabla (comparten lo elegido: es la misma tabla), con sus filtros,
  su orden, sus páginas y lo que repinta htmx.
- «Exportar»: lo de siempre lleva las columnas de la plantilla de importación (se puede retocar y volver a importar) y
  no cambia; «Lo que ves» (exporta()) lleva solo las columnas que se ven, con su texto, y no se vuelve a importar.
"""
import html
import re
from urllib.parse import unquote, urlsplit

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, HttpResponseForbidden, HttpResponseRedirect, QueryDict
from django.utils.html import strip_tags
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .htmx import solo_la_tabla

# el id del panel (nucleo/inc/lista_tarjeta.html): lo que repinta htmx al marcar una casilla no vuelve a pintar el
# panel (pisaría la casilla que se acaba de marcar mientras llega la respuesta)
PANEL = 'inv-columnas'
# los botones de una celda (copiar) no son su texto
BOTONES = re.compile(r'<button\b.*?</button>', re.S | re.I)


def elegidas(usuario, lista):
    """{columna: se ve} de lo que la cuenta eligió en esa lista, o None si no ha elegido (lo de la lista)."""
    from .models import PreferenciaLista
    if not getattr(usuario, 'is_authenticated', False):
        return None
    return PreferenciaLista.objects.filter(usuario=usuario, lista=lista).values_list('columnas', flat=True).first()


def kwargs_de_tabla(request, tabla_class, datos):
    """Lo que la tabla necesita para saber qué se ve: los filtros de la lista y lo que eligió la cuenta."""
    return {'datos': datos, 'columnas': elegidas(request.user, tabla_class.lista(datos))}


def panel(request, tabla, filtros, fijos=''):
    """Lo que pinta «Columnas» (nucleo/inc/columnas.html): cada columna que se ofrece, en su orden, si se ve y si es
    la que sale siempre; la tabla y los filtros con los que se guarda. None si la tabla no lo tiene (no es de una
    lista con rutas())."""
    from .rutas import TABLAS
    modelo = getattr(tabla._meta, 'model', None)
    if modelo is None or TABLAS.get(modelo._meta.label_lower) is not type(tabla) or not tabla.disponibles:
        return None
    vistas, todas = set(tabla.columns.names()), tabla.columns.columns     # (todas: también las que no se ven)
    copia = filtros.copy()
    for quitar in ('page', 'exportar', 'formato'):
        copia.pop(quitar, None)
    return {
        'tabla': modelo._meta.label_lower,
        'opciones': [{'nombre': n, 'titulo': str(todas[n].header) or n, 'visible': n in vistas,
                      'obligatoria': n == tabla.obligatoria} for n in tabla.disponibles],
        'elegidas': tabla.elegidas is not None,
        'filtros': copia.urlencode(),
        'fijos': fijos,
        'oob': _repinta(request, type(tabla), filtros, fijos),
    }


def _repinta(request, tabla_class, filtros, fijos):
    """Si la tabla que pide htmx lleva también las casillas de «Columnas» (fuera de banda: nucleo/inc/tabla.html).
    Lo que pide el propio panel, no (pisaría la casilla recién marcada); «Restablecer», sí (vuelven las de la lista).
    Al filtrar (el formulario, sin id), solo si con los filtros nuevos el panel ofrece otra cosa que en la página
    desde la que se pide (HX-Current-URL: otra lista u otras columnas que no aplican): si no, una casilla marcada
    mientras llega la tabla se desmarcaría, y su cambio, que sale detrás (hx-sync), se perdería."""
    if not solo_la_tabla(request):
        return False
    disparo = request.headers.get('HX-Trigger', '')
    if disparo:
        return disparo != PANEL
    actual = urlsplit(request.headers.get('HX-Current-URL', ''))
    if unquote(actual.path) != request.path:
        return True
    pagina = QueryDict(actual.query, mutable=True)
    for clave, valores in QueryDict(fijos).lists():
        pagina.setlist(clave, valores)

    def ofrece(datos):
        return tabla_class.lista(datos), set(tabla_class.no_aplican(datos))
    return ofrece(pagina) != ofrece(filtros)


def _ruta_de_esta_web(url, request):
    """La ruta de `url` (una dirección o una ruta) si es de esta web, o None. Mira también la ruta sola: la de
    «http://esta-web//otra.example/x» es «//otra.example/x», que el navegador lee como otra web (y
    «/\\otra.example», igual)."""
    if not url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}):
        return None
    ruta = urlsplit(url).path
    return ruta if ruta.startswith('/') and not ruta.startswith(('//', '/\\')) else None


def _pagina(request):
    """(ruta, filtros) de la lista desde la que se guarda: la dirección de la página para htmx (HX-Current-URL, con
    los filtros de ahora aunque htmx no haya repintado el panel); sin JS, «volver» y los filtros al pintarla. Solo de
    esta web: si no, (None, '')."""
    actual = request.headers.get('HX-Current-URL', '') if request.headers.get('HX-Request') else ''
    if actual and (ruta := _ruta_de_esta_web(actual, request)):
        return ruta, urlsplit(actual).query
    volver = request.POST.get('columnas_volver', '')
    if volver.startswith('/') and (ruta := _ruta_de_esta_web(volver, request)):
        return ruta, request.POST.get('filtros', '')
    return None, ''


@require_POST
@login_required
def guardar(request):
    """Guarda lo elegido en «Columnas» (o lo borra: «Restablecer») para la cuenta que ha entrado y vuelve a la lista;
    con htmx, la lista pide su tabla (la misma dirección, que ya la pinta con lo nuevo). La lista se saca de la tabla
    y de sus filtros, no de lo que llega: solo se guardan columnas que esa lista ofrece."""
    from .ficha import permiso, url_de
    from .models import PreferenciaLista
    from .rutas import TABLAS
    tabla_class = TABLAS.get(request.POST.get('columnas_tabla', ''))
    if tabla_class is None:
        return HttpResponseBadRequest('No existe esa lista.')
    modelo = tabla_class._meta.model
    if not request.user.has_perm(permiso(modelo, 'view')):
        return HttpResponseForbidden('No puedes ver esa lista.')
    ruta, filtros = _pagina(request)
    datos = QueryDict(filtros, mutable=True)
    for clave, valores in QueryDict(request.POST.get('columnas_fijos', '')).lists():
        datos.setlist(clave, valores)
    lista = tabla_class.lista(datos)
    if request.POST.get('columnas_restablecer'):
        PreferenciaLista.objects.filter(usuario=request.user, lista=lista).delete()
    else:
        tabla = tabla_class(modelo._default_manager.none(), datos=datos)
        marcadas = set(request.POST.getlist('columna'))
        columnas = {c: c == tabla.obligatoria or c in marcadas for c in tabla.disponibles}
        PreferenciaLista.objects.update_or_create(usuario=request.user, lista=lista, defaults={'columnas': columnas})
    destino = f'{ruta}?{filtros}' if ruta and filtros else ruta or url_de(modelo, 'lista') or '/'
    return HttpResponseRedirect(destino)


def texto(valor):
    """Lo que va en una celda al exportar lo que se ve: las fechas y los números tal cual; lo demás, el texto que se
    ve en la página (sin su HTML ni sus botones)."""
    if valor is None or not isinstance(valor, str):
        return valor
    sin_html = html.unescape(strip_tags(BOTONES.sub('', valor)))
    return ' '.join(sin_html.split())


def exporta(tabla, nombre, formato):
    """«Exportar» → «Lo que ves»: todas las filas de la tabla (ya con sus filtros y su orden, sin páginas) con las
    columnas que se ven, en CSV o Excel (nucleo.descargas). Como mucho las TOPE_DESCARGAS primeras, en el orden de la
    lista: se lee una más (para saber si hay más) y no el resto. Cada celda, con lo de django-tables2 (el valor de
    exportar de la columna); que mire una vez qué argumentos pide cada función, y no en cada celda, lo arregla
    nucleo/tablas.py (_firma_una_vez)."""
    from django.db.models import QuerySet

    from . import descargas
    columnas = list(tabla.columns)
    if isinstance(getattr(tabla.data, 'data', None), QuerySet):
        tabla.data.data = tabla.data.data[:descargas.TOPE_DESCARGAS + 1]
    tabla.precarga(list(tabla.data))       # lo que las columnas leen de otras tablas, para todas las filas a la vez
    filas = ([texto(_valor(fila, c)) for c in columnas] for fila in tabla.rows)
    return descargas.descarga(nombre, [str(c.header) for c in columnas], filas, formato,
                              aviso_tope=descargas.AVISO_TOPE_LISTA)


def _valor(fila, columna):
    """fila.get_cell_value(columna.name) (el valor de exportar de la celda) con la columna que ya se tiene: por su
    nombre, django-tables2 la busca recorriendo todas las columnas en cada celda."""
    obtiene = getattr(fila, '_get_and_render_with', None)
    if obtiene is None:
        return fila.get_cell_value(columna.name)
    return obtiene(columna, render_func=fila._call_value, default=None)
