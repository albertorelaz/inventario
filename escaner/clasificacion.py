"""
Lo que se apunta de qué es cada web encontrada (escaner/huellas_web.py): su categoría, su producto, su confianza y, de
la gestión remota de un servidor, lo que dice de él (identificadores), con lo que se asocia a su máquina
(descubrimiento/gestion.py).

- Al leerla (escaner/webs.py: apunta), con lo leído: valores_de_la_lectura da lo que se guarda (sus pistas, el
  certificado que enseña, lo que ha dicho su gestión remota) y clasificacion_de, lo que sale de ello.
- Sin leerla (con lo guardado): las que aún no se han clasificado, en cada escaneo de puertos (pendientes, PENDIENTES
  como mucho cada vez), y todas con manage.py clasifica_webs (reclasifica). Lo de la red que no se guarda (el HTML) ya
  está resumido en sus pistas.
Todo firmado por quien lo hace (el escáner, o «clasifica_webs»), en el historial de cada web, solo si cambia algo.
"""
import pghistory
from django.db import transaction
from django.utils import timezone

from . import huellas_web

AUTOR = 'Escáner'
PENDIENTES = 5000           # las que se clasifican con lo guardado en cada escaneo de puertos, como mucho
NOMBRES = 20                # del certificado, los que se guardan
CAMPOS = ('categoria', 'producto', 'confianza', 'identificadores')
# lo que escribe de cada web (con la cuenta del escáner: nucleo/cuentas_bd.py), además de lo leído (webs.LEIDO)
ESCRITO = ('pistas', 'certificado_visto', 'lectura_gestion', 'cifrado_debil', *CAMPOS, 'clasificada')


def _servicio(puerto):
    return ' '.join(x for x in (puerto.servicio, puerto.servicio_visto, puerto.producto) if x)


def _nombres_dns(web, puerto):
    return tuple(n for n in (web.host if web is not None else '', puerto.ip.nombre_dns) if n)


def certificado_visto(lectura):
    """Lo que se guarda del certificado que enseña (también uno autofirmado): {sujeto, emisor, nombres}; {} sin él."""
    if not (lectura.sujeto or lectura.emisor or lectura.nombres_certificado):
        return {}
    return {'sujeto': lectura.sujeto, 'emisor': lectura.emisor,
            'nombres': [str(n)[:253] for n in lectura.nombres_certificado][:NOMBRES]}


def valores_de_la_lectura(lectura, web, puerto, nombre=''):
    """Lo que se guarda de una lectura que ha respondido para volver a clasificarla (pistas, certificado_visto,
    lectura_gestion, cifrado_debil) y lo que sale de clasificarla (CAMPOS). Lo de su gestión remota, si ahora no se ha
    leído (no responde, o es la leída por un nombre), se queda lo de antes mientras siga siendo gestión remota."""
    gestion = huellas_web.gestion_valida(lectura.gestion)
    if not gestion and web is not None and not lectura.gestion:
        gestion = huellas_web.gestion_valida(web.lectura_gestion)
    valores = {'pistas': list(huellas_web.pistas_validas(lectura.pistas)),
               'certificado_visto': certificado_visto(lectura) if lectura.esquema == 'https' else {},
               'cifrado_debil': str(lectura.cifrado_debil or '')[:100]}
    datos = huellas_web.Datos(titulo=lectura.titulo, servidor=lectura.servidor, tipo=lectura.tipo,
                              codigo=lectura.codigo, redirige_a=lectura.redirige_a, pistas=tuple(valores['pistas']),
                              sujeto=valores['certificado_visto'].get('sujeto', ''),
                              emisor=valores['certificado_visto'].get('emisor', ''),
                              nombres_certificado=tuple(valores['certificado_visto'].get('nombres', ())),
                              nombres=tuple(n for n in (nombre, puerto.ip.nombre_dns) if n), puerto=puerto.puerto,
                              servicio=_servicio(puerto), gestion=gestion)
    c = huellas_web.clasifica(datos)
    valores['lectura_gestion'] = gestion if c.categoria == huellas_web.GESTION else {}
    valores.update(_de(c))
    return valores


def _de(c):
    return {'categoria': c.categoria, 'producto': c.producto[:100], 'confianza': c.confianza,
            'identificadores': c.identificadores}


def datos_de(web):
    """Los huellas_web.Datos de una WebEncontrada con lo guardado (con su puerto y su IP)."""
    puerto = web.puerto
    visto = web.certificado_visto if isinstance(web.certificado_visto, dict) else {}
    return huellas_web.Datos(titulo=web.titulo, servidor=web.servidor, tipo=web.tipo, codigo=web.codigo,
                             redirige_a=web.redirige_a, pistas=huellas_web.pistas_validas(web.pistas),
                             sujeto=str(visto.get('sujeto') or ''), emisor=str(visto.get('emisor') or ''),
                             nombres_certificado=tuple(str(n) for n in visto.get('nombres') or () if n),
                             nombres=_nombres_dns(web, puerto), puerto=puerto.puerto, servicio=_servicio(puerto),
                             gestion=huellas_web.gestion_valida(web.lectura_gestion))


def clasificacion_de(web):
    """Lo de CAMPOS que sale de clasificarla con lo guardado ({} si nunca ha respondido como web: no hay qué)."""
    if not web.esquema:
        return {}
    return _de(huellas_web.clasifica(datos_de(web)))


def apunta(web, valores, ahora, autor=AUTOR, motivo='Clasificada con lo guardado'):
    """Guarda lo que cambia de valores (con cuándo se clasificó) y la asocia a su máquina si toca
    (descubrimiento/gestion.asocia). (si ha cambiado algo, la máquina a la que se ha asociado ahora o None)."""
    from descubrimiento import gestion
    cambian = [c for c, v in valores.items() if getattr(web, c) != v]
    with pghistory.context(usuario=autor, motivo=motivo), transaction.atomic():
        for campo, valor in valores.items():
            setattr(web, campo, valor)
        web.clasificada = ahora
        web.save(update_fields=['clasificada', *cambian, *(['modificado'] if cambian else [])])
        asociada = gestion.asocia(web, ahora, autor)
    return bool(cambian), asociada


def pendientes(ahora=None, autor=AUTOR, tope=PENDIENTES):
    """Clasifica con lo guardado las que han respondido como web y aún no se han clasificado (las de antes de la
    clasificación), tope como mucho. Cuántas."""
    from descubrimiento.models import WebEncontrada
    ahora = ahora or timezone.now()
    n = 0
    webs = (WebEncontrada.objects.filter(clasificada=None).exclude(esquema='').select_related('puerto__ip')
            .order_by('pk')[:tope])
    for web in webs:
        apunta(web, clasificacion_de(web), ahora, autor)
        n += 1
    return n


def reclasifica(simular=False, ahora=None, autor='clasifica_webs'):
    """Todas otra vez con lo guardado (manage.py clasifica_webs): {categoría: {producto: cuántas}}, sin clasificar (las
    que nunca han respondido), cuántas cambian y cuántas se asocian a su máquina. simular: sin guardar nada."""
    from descubrimiento.models import WebEncontrada
    ahora = ahora or timezone.now()
    totales, sin, cambian, asociadas = {}, 0, 0, 0
    for web in WebEncontrada.objects.select_related('puerto__ip').order_by('pk').iterator(chunk_size=500):
        valores = clasificacion_de(web)
        if not valores:
            sin += 1
            continue
        por_producto = totales.setdefault(valores['categoria'], {})
        por_producto[valores['producto']] = por_producto.get(valores['producto'], 0) + 1
        if any(getattr(web, c) != v for c, v in valores.items()):
            cambian += 1
        if not simular:
            _, asociada = apunta(web, valores, ahora, autor, motivo='Clasificada otra vez (clasifica_webs)')
            asociadas += asociada is not None
    return totales, sin, cambian, asociadas
