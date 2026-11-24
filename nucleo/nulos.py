"""
Una dirección con un carácter nulo (%00) en sus parámetros no llega a la página: 400. PostgreSQL no guarda ni compara
textos con él, así que un filtro que lo lleva hasta la base (el autor del registro de cambios, el tipo de los avisos
del escáner) daba un error 500. Lo mismo con lo que se envía (POST): los formularios ya lo rechazan
(ProhibitNullCharactersValidator), pero lo que una página guarda sin formulario (las cabeceras que se marcan
«ignorar» en la revisión de una importación, las MACs de un conflicto de IP revisado) daba un 500.
"""
from django.http import HttpResponseBadRequest


def _con_nulo(parametros):
    """¿Algún parámetro (su nombre o uno de sus valores) lleva un carácter nulo?"""
    return any('\x00' in clave or any('\x00' in valor for valor in valores) for clave, valores in parametros.lists())


class SinNulos:
    """Middleware: 400 si algún parámetro de la dirección o de lo enviado (su nombre o su valor) lleva un carácter
    nulo. Los ficheros que se suben no cuentan (no son parámetros)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if _con_nulo(request.GET):
            return HttpResponseBadRequest('La dirección lleva un carácter nulo (%00).', content_type='text/plain')
        # lo enviado se lee aquí, antes que lo lea la protección CSRF: si no se puede leer (demasiado grande, mal
        # formado), Django responde con un 400, como antes
        if request.method == 'POST' and _con_nulo(request.POST):
            return HttpResponseBadRequest('Lo enviado lleva un carácter nulo.', content_type='text/plain')
        return self.get_response(request)
