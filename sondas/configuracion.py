"""
Lo que el servidor central le dice a una sonda (GET /sondas/api/configuracion/: sondas/api.py), en JSON: solo lo de sus
segmentos, y solo lo que necesita para leerlos como los leería el escáner del central. Ni credenciales (SNMP, API), ni
la clave de cifrado, ni nada de otros segmentos.

    {"formato": 1, "sonda": "<nombre>", "ahora": "<ISO 8601, la hora del central>",
     "imagen": {"nombre": "<INVENTARIO_IMAGEN del central>", "id": "<INVENTARIO_IMAGEN_ID>"},
     "barrido": {"cada": <segundos>},
     "puertos": {"cada": <segundos>, "toca": true | false, "lista": [<puertos>]},
     "segmentos": [{"red": "192.0.2.0/24", "registradas": [<IPs registradas, menos las de DHCP>],
                    "excluidas": [<las de máquinas con «Excluir del descubrimiento»>]}],
     "ips": [{"ip": "192.0.2.10", "nombres": [<sus nombres del inventario: nombres.Conocidos.de>],
              "preferidos": {"<puerto>": [<los de las aplicaciones desplegadas en él>]},
              "tls": [<puertos de sus despliegues que responden «Sí»>],
              "puertos": [{"puerto": 443, "servicio": "https", "cerrado": false,
                           "visto": "https", "tls": true, "http": true, "identificado": "<ISO>" | null,
                           "filas": [{"host": "", "estado": "nueva", "leida": "<ISO>" | null, "error": ""}],
                           "probados": {"webs": {"<nombre>": <ms>}, "certificados": {"<nombre>": <ms>}}}]}]}

Los segmentos son los suyos con «Escanear», de la tabla global y que no agrupan otros (los demás no se recorren, como
en el central). «ips», las registradas en ellos que se escanean en el escaneo de puertos (las de máquinas excluidas
no), con lo que eligen los certificados y las webs que se leen por nombre (escaner/certificados.py y webs.py:
elige_por_nombre). De cada puerto TCP que se le conoce, si está Cerrado (los que no, la sonda los prueba también,
como el central: EscaneoPuertos.conocidos) y lo identificado la última vez (servicio, TLS, HTTP y cuándo: la sonda
solo pregunta qué hay en él si es nuevo, se acaba de abrir otra vez o hace escaner/identificacion.RELEER de la última,
y elige con eso los certificados y las webs que lee, como el central).
"""
import os
from collections import defaultdict

from django.utils import timezone

FORMATO = 1


def segmentos_de(sonda):
    """Los segmentos que recorre una sonda: los suyos con «Escanear», de la tabla global, IPv4 y que no agrupan otros."""
    from red.models import Segmento
    return [s for s in Segmento.objects.filter(sonda_asignada__sonda=sonda, vrf__isnull=True, escanear=True)
            .order_by('red') if s.red.version == 4 and not s.es_contenedor]


def toca_puertos(sonda, ajustes, ahora):
    """¿Le toca a la sonda su escaneo de puertos? Como al del central (escaner/puertos.toca), pero con su último informe
    de puertos (recibido)."""
    from datetime import timedelta

    from escaner import parametros

    from .models import TipoInforme
    ultimo = sonda.informes.filter(tipo=TipoInforme.PUERTOS).order_by('-recibido').values_list(
        'recibido', flat=True).first()
    margen = parametros.Plazos(ajustes).margen_puertos
    return ultimo is None or ahora - ultimo >= timedelta(hours=ajustes.frecuencia_puertos) - margen


def para(sonda, ahora=None):
    """La configuración de una sonda (un dict, para mandarlo en JSON)."""
    from aplicaciones.models import Despliegue, Responde
    from descubrimiento.models import NombresProbados, PasoNombres, WebEncontrada
    from escaner import nombres, parametros
    from escaner.puertos import lista_de_puertos
    from nucleo.models import Ajustes
    from red.models import DireccionIP, EstadoPuerto, Protocolo, PuertoAbierto

    ahora = ahora or timezone.now()
    ajustes = Ajustes.actuales()
    segmentos = segmentos_de(sonda)
    redes = [s.red for s in segmentos]
    try:
        lista = lista_de_puertos(ajustes.puertos_escaner)
    except ValueError:
        lista = lista_de_puertos('')

    registradas = defaultdict(list)
    excluidas = defaultdict(list)
    objetivos = []
    for o in DireccionIP.objects.filter(vrf__isnull=True).select_related('maquina').order_by('direccion'):
        if o.direccion.version != 4:
            continue
        red = next((r for r in redes if o.direccion.ip in r), None)
        if red is None:
            continue
        ip = str(o.direccion.ip)
        excluida = bool(o.maquina_id and o.maquina.excluir_descubrimiento)
        if excluida:
            excluidas[red].append(ip)
        if o.estado != 'dhcp':
            registradas[red].append(ip)
        if not excluida:
            objetivos.append(o)

    # lo de cada IP que se escanea: sus nombres del inventario, sus puertos TCP con sus webs y sus nombres probados
    conocidos = nombres.Conocidos(objetivos) if objetivos else None
    por_id = {o.pk: o for o in objetivos}
    tls = defaultdict(set)
    maquinas = {o.maquina_id for o in objetivos if o.maquina_id}
    if maquinas:
        for maquina, puerto in (Despliegue.objects.con_responde()
                                .filter(maquina_id__in=maquinas, responde=Responde.SI.value, puerto__isnull=False)
                                .values_list('maquina_id', 'puerto')):
            tls[maquina].add(puerto)
    puertos = defaultdict(dict)        # id de la IP -> {id del puerto: su dict}
    for pk, ip_id, numero, servicio, estado, visto, tls_, http, identificado in (
            PuertoAbierto.objects.filter(ip_id__in=por_id, protocolo=Protocolo.TCP)
            .values_list('pk', 'ip_id', 'puerto', 'servicio', 'estado', 'servicio_visto', 'tls', 'http',
                         'identificado')):
        puertos[ip_id][pk] = {'puerto': numero, 'servicio': servicio or '', 'cerrado': estado == EstadoPuerto.CERRADO,
                              'visto': visto or '', 'tls': bool(tls_), 'http': bool(http),
                              'identificado': identificado.isoformat() if identificado else None, 'filas': [],
                              'probados': {'webs': {}, 'certificados': {}}}
    de_puerto = {pk: d for por_ip in puertos.values() for pk, d in por_ip.items()}
    for puerto_id, host, estado, leida, error in (WebEncontrada.objects.filter(puerto_id__in=de_puerto)
                                                  .values_list('puerto_id', 'host', 'estado', 'leida', 'error')):
        de_puerto[puerto_id]['filas'].append({'host': host, 'estado': estado,
                                              'leida': leida.isoformat() if leida else None, 'error': error})
    for puerto_id, paso, probados in (NombresProbados.objects.filter(puerto_id__in=de_puerto)
                                      .values_list('puerto_id', 'paso', 'probados')):
        clave = 'webs' if paso == PasoNombres.WEBS else 'certificados'
        de_puerto[puerto_id]['probados'][clave] = {str(n): int(ms) for n, ms in dict(probados).items()}

    ips = []
    for o in objetivos:
        ips.append({
            'ip': str(o.direccion.ip),
            'nombres': conocidos.de(o),
            'preferidos': {str(p): n for p, n in conocidos.por_puerto(o).items()},
            'tls': sorted(tls.get(o.maquina_id, ())),
            'puertos': sorted(puertos.get(o.pk, {}).values(), key=lambda d: d['puerto']),
        })

    return {
        'formato': FORMATO,
        'sonda': sonda.nombre,
        'ahora': ahora.isoformat(),
        'imagen': {'nombre': os.environ.get('INVENTARIO_IMAGEN', ''), 'id': os.environ.get('INVENTARIO_IMAGEN_ID', '')},
        'barrido': {'cada': parametros.minutos_escaner(ajustes) * 60},
        'puertos': {'cada': max(1, ajustes.frecuencia_puertos) * 3600, 'toca': toca_puertos(sonda, ajustes, ahora),
                    'lista': lista},
        'segmentos': [{'red': str(r), 'registradas': registradas.get(r, []), 'excluidas': excluidas.get(r, [])}
                      for r in redes],
        'ips': ips,
    }
