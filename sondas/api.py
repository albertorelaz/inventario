"""
La API de las sondas: lo único que una sonda puede pedir al servidor central, siempre ella al central (el central no se
conecta nunca a la sonda) y por el proxy, en HTTPS (docker/proxy/nginx.conf: su location, con su propio tope de
peticiones y de tamaño).

- GET /sondas/api/configuracion/: lo que tiene que leer (sondas/configuracion.py), solo de sus segmentos.
- POST /sondas/api/informe/: lo que ha leído, en JSON comprimido con gzip (sondas/esquema.py). La web solo lo comprueba
  y lo guarda tal cual (ReporteSonda, ya sin lo que no es de sus segmentos); lo apunta el descubrimiento, con la cuenta
  del escáner (manage.py informes_sondas: sondas/aplica.py).

Cada petición lleva el token de la sonda («Authorization: Bearer <token>»: sondas/tokens.py). Sin él, con uno que no
vale o con el de una sonda revocada, 401 sin nada más (las tres, igual). No usa la sesión ni las cookies: por eso no
pide el token CSRF (un navegador no puede mandar esa cabecera a otra web sin preguntar antes, y aquí no se le
contesta). Topes: una configuración cada ESPERA_CONFIGURACION y POR_VENTANA informes cada VENTANA por sonda (429),
POR_APUNTAR informes sin apuntar como mucho (503: el descubrimiento no está apuntando), y el tamaño (413). Un informe
que no es del formato se rechaza entero (400, sin repetir lo recibido) y se cuenta en la sonda.
"""
import json
import logging
import re
from datetime import timedelta

from django.db.models import F, Q
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from nucleo.acceso import ip_cliente

from . import configuracion as config_de
from . import esquema, tokens

log = logging.getLogger('sondas')

ESPERA_CONFIGURACION = timedelta(seconds=20)
VENTANA = timedelta(minutes=10)
POR_VENTANA = 12
POR_APUNTAR = 50
_CIFRAS = re.compile(r'[0-9]{1,12}')


def _sin_cache(respuesta):
    respuesta['Cache-Control'] = 'no-store'
    return respuesta


def _no_autorizado():
    respuesta = HttpResponse(status=401)
    respuesta['WWW-Authenticate'] = 'Bearer'
    return _sin_cache(respuesta)


def _texto(estado, texto, **cabeceras):
    respuesta = JsonResponse({'error': texto}, status=estado)
    for nombre, valor in cabeceras.items():
        respuesta[nombre.replace('_', '-')] = valor
    return _sin_cache(respuesta)


def _version(request):
    return esquema.webs.limpio(request.headers.get('X-Inventario-Version', ''), esquema.LARGO_VERSION)


def _conectada(sonda, request, ahora, **mas):
    """Lo último que se sabe de ella: cuándo se ha conectado, desde dónde y con qué versión."""
    from .models import Sonda
    campos = {'ultima_conexion': ahora, 'ultima_ip': ip_cliente(request) or None, **mas}
    version = _version(request)
    if version:
        campos['version'] = version
    Sonda.objects.filter(pk=sonda.pk).update(**campos)


def _rechaza(sonda, request, ahora, estado, texto):
    """Un informe que no se guarda: se cuenta en la sonda, con el porqué (corto, sin nada de lo recibido)."""
    log.warning('Sonda %s: informe rechazado (%s)', sonda.nombre, texto)
    _conectada(sonda, request, ahora, rechazados=F('rechazados') + 1, ultimo_rechazo=texto[:200])
    return _texto(estado, texto)


@csrf_exempt
@require_GET
def configuracion(request):
    from .models import Sonda
    sonda = tokens.quien(request.headers.get('Authorization'))
    if sonda is None:
        return _no_autorizado()
    ahora = timezone.now()
    # una cada ESPERA_CONFIGURACION: la que llega antes, sin hacer nada (la marca de la anterior, en la misma consulta)
    if not Sonda.objects.filter(Q(ultima_configuracion__isnull=True) | Q(ultima_configuracion__lte=ahora -
                                                                          ESPERA_CONFIGURACION),
                                pk=sonda.pk).update(ultima_configuracion=ahora):
        return _texto(429, 'demasiadas peticiones', Retry_After=str(int(ESPERA_CONFIGURACION.total_seconds())))
    _conectada(sonda, request, ahora)
    cuerpo = esquema.comprime(config_de.para(sonda, ahora))
    respuesta = HttpResponse(cuerpo, content_type='application/json')
    respuesta['Content-Encoding'] = 'gzip'
    return _sin_cache(respuesta)


@csrf_exempt
@require_POST
def informe(request):
    from .models import EstadoInforme, ReporteSonda
    sonda = tokens.quien(request.headers.get('Authorization'))
    if sonda is None:
        return _no_autorizado()
    ahora = timezone.now()
    tipo = request.content_type or ''
    if tipo != 'application/json' or request.headers.get('Content-Encoding', '').strip().lower() != 'gzip':
        return _rechaza(sonda, request, ahora, 415, 'el informe va en JSON comprimido con gzip')
    largo = request.META.get('CONTENT_LENGTH', '')
    if not _CIFRAS.fullmatch(largo or ''):
        return _rechaza(sonda, request, ahora, 411, 'falta el tamaño del informe')
    if int(largo) > esquema.MAXIMO_COMPRIMIDO:
        return _rechaza(sonda, request, ahora, 413, 'el informe pasa del tamaño máximo')
    recientes = sonda.informes.filter(recibido__gte=ahora - VENTANA).count()
    if recientes >= POR_VENTANA:
        _conectada(sonda, request, ahora)
        return _texto(429, 'demasiados informes', Retry_After=str(int(VENTANA.total_seconds())))
    if ReporteSonda.objects.filter(estado=EstadoInforme.PENDIENTE).count() >= POR_APUNTAR:
        _conectada(sonda, request, ahora)
        return _texto(503, 'el servidor no está apuntando los informes', Retry_After='300')

    cuerpo = request.read(esquema.MAXIMO_COMPRIMIDO + 1)
    try:
        if len(cuerpo) > esquema.MAXIMO_COMPRIMIDO:
            raise esquema.EsquemaNoValido('el informe pasa del tamaño máximo')
        crudo = esquema.descomprime(cuerpo)
        datos, descartados = esquema.comprueba(esquema.lee_json(crudo),
                                               [s.red for s in config_de.segmentos_de(sonda)])
    except esquema.EsquemaNoValido as e:
        return _rechaza(sonda, request, ahora, 400, f'informe no válido: {e}')
    contenido = esquema.comprime(datos)
    tamano = len(json.dumps(datos, ensure_ascii=False, separators=(',', ':')).encode())
    informe = ReporteSonda.objects.create(sonda=sonda, recibido=ahora, tipo=datos['tipo'], version=datos['version'],
                                          contenido=contenido, tamano=tamano, descartados=descartados)
    _conectada(sonda, request, ahora, ultimo_informe=ahora)
    if descartados:
        log.warning('Sonda %s: %s datos de fuera de sus segmentos, descartados', sonda.nombre, descartados)
    return _sin_cache(JsonResponse({'informe': informe.pk, 'recibido': ahora.isoformat(), 'descartados': descartados},
                                   status=202))
