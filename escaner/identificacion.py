"""
La identificación de servicios en el escaneo de puertos: a cada puerto TCP abierto se le pregunta qué es (por cómo
saluda: escaner/servicios.py, que solo habla con la red) y aquí se apunta lo que dice en su PuertoAbierto y se avisa de
lo que es peligroso tenerlo abierto.

- Qué puertos: los que acaba de ver abiertos el escaneo (de puertos o amplio) que no se han identificado nunca, los
  nuevos y los que se acaban de abrir otra vez (recien), y los demás cuando hace RELEER de la última vez: lo que hay en
  un puerto cambia poco, y así cada escaneo no les vuelve a preguntar a todos.
- Lo que se apunta: el servicio que se ha reconocido (servicio_visto), el producto y su versión, lo que contesta
  (detalle), el riesgo (uno de servicios.RIESGOS, o ninguno), si habla TLS y si habla HTTP, y cuándo (identificado).
  Si no se ha podido preguntar (ya no acepta la conexión, se acaba el plazo), se queda lo de antes y solo cambia
  cuándo: se vuelve a probar en RELEER. Si contesta y no se reconoce, se apunta lo que dice, sin servicio ni riesgo.
- El servicio de la lista (el que se puede corregir a mano) pasa a ser el reconocido solo si está vacío, si es el que
  se supone por su número (puertos.SERVICIOS) o si es el que se reconoció la vez anterior: el que escribió una persona
  o trajo un escaneo importado se queda. Uno genérico (tls, http, https) no sustituye a otro más concreto.
- Habla TLS: su certificado se lee después (escaner/certificados.py), aunque no sea un puerto de los de siempre. Habla
  HTTP: es una web, que se lee después (escaner/webs.py) y sale en «Apps encontradas», en cualquier puerto.
- El aviso «S · Servicio expuesto»: uno por puerto con riesgo. Sale cuando aparece el riesgo (o cambia por otro) y
  cuando un puerto con riesgo es nuevo o se acaba de abrir otra vez; si ya hay uno sin revisar, no se repite, y si
  alguien lo revisa y el riesgo sigue igual, no vuelve a salir. Cuando el riesgo desaparece (ya pide contraseña, ya no
  hay eso) se da por revisado; cuando el puerto se cierra, también (PuertoAbierto.save()). Como los de «puerto nuevo»,
  solo en la tabla global: el aviso lleva la dirección sin VRF.
Cada puerto se apunta en su transacción, con su motivo en el historial («Identificado en 192.0.2.10:6379»), firmado
«Escáner». La pregunta a la red va antes, fuera de toda transacción. Lo de una sonda remota (sondas/aplica.py) se
apunta igual, con lo que ella preguntó en su red y mandó en su informe (lee() con su lector en vez de
servicios.identifica, firmado «Sonda <nombre>»): el central no se conecta a sus IPs. La sonda decide qué preguntar con
toca() y lo que quedará de cada puerto con queda(), que no usan la base.
"""
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

import pghistory
from django.db import DatabaseError, transaction
from django.utils import timezone

from . import servicios

AUTOR = 'Escáner'
RELEER = timedelta(hours=20)        # lo identificado no se vuelve a preguntar antes (una vez al día, más o menos)
GENERICOS = frozenset({'tls', 'http', 'https'})
log = logging.getLogger(__name__)


@dataclass
class Resultado:
    puertos: int = 0            # los abiertos que acaba de ver el escaneo
    preguntados: int = 0        # los que tocaba identificar (los demás se identificaron hace poco: RELEER)
    reconocidos: int = 0        # de esos, los que se han reconocido
    expuestos: list = field(default_factory=list)   # los PuertoAbierto con un aviso S nuevo
    errores: list = field(default_factory=list)     # (dónde, por qué): lo que no se ha podido apuntar

    def texto(self):
        partes = [f'{self.puertos} puertos abiertos', f'{self.preguntados} preguntados',
                  f'{self.reconocidos} reconocidos', f'{len(self.expuestos)} expuestos nuevos']
        if self.puertos > self.preguntados:
            partes.append(f'{self.puertos - self.preguntados} identificados hace poco (no se les vuelve a preguntar)')
        if self.errores:
            partes.append(f'{len(self.errores)} con error')
        return 'Servicios: ' + ', '.join(partes)


def que_identificar(ips, abiertos=None):
    """[(ip, PuertoAbierto)] de los abiertos de esas IPs: ips = {ip (texto): DireccionIP}, las que acaba de escanear;
    abiertos = {ip: {puertos}}, los que acaba de ver abiertos (sin él, los TCP de esas IPs que no están Cerrados)."""
    from red.models import EstadoPuerto, Protocolo, PuertoAbierto
    if not ips:
        return []
    por_id = {o.pk: (ip, o) for ip, o in ips.items()}
    salida = []
    for p in (PuertoAbierto.objects.filter(ip_id__in=por_id, protocolo=Protocolo.TCP)
              .exclude(estado=EstadoPuerto.CERRADO).order_by('ip_id', 'puerto')):
        ip, o = por_id[p.ip_id]
        if abiertos is not None and p.puerto not in abiertos.get(ip, ()):
            continue
        p.ip = o            # ya leída, con su máquina (la usa el aviso)
        salida.append((ip, p))
    return salida


def toca(p, ahora, recien=()):
    """¿Se le pregunta ahora? Al nuevo o recién abierto otra vez (su pk en recien) y al que no se ha identificado
    nunca, siempre; a los demás, si hace RELEER o más."""
    return p.pk in recien or p.identificado is None or ahora - p.identificado >= RELEER


def a_la_vez(objetivos, sonda, simultaneas=servicios.SIMULTANEAS, por_ip=4):
    """[(objetivo, Identificado)] de [(ip, PuertoAbierto)]: `simultaneas` a la vez y, a una misma IP, por_ip como
    mucho (un equipo con muchos puertos abiertos no recibe todas las preguntas de golpe), turnándose entre las IPs."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    if not objetivos:
        return []
    por_ips = defaultdict(list)
    for t in objetivos:
        por_ips[t[0]].append(t)
    turnos = [t for grupo in _turnos(list(por_ips.values())) for t in grupo]
    huecos = defaultdict(lambda: threading.Semaphore(por_ip))
    cerrojo = threading.Lock()

    def una(t):
        with cerrojo:
            hueco = huecos[t[0]]
        with hueco:
            return t, sonda(t[0], t[1].puerto)
    with ThreadPoolExecutor(max_workers=max(1, min(simultaneas, len(turnos)))) as hilos:
        return list(hilos.map(una, turnos))


def _turnos(listas):
    """[[el primero de cada lista], [el segundo de cada una]...]."""
    salida, i = [], 0
    while True:
        fila = [lista[i] for lista in listas if i < len(lista)]
        if not fila:
            return salida
        salida.append(fila)
        i += 1


def lee(ips, ahora=None, abiertos=None, recien=(), sonda=None, autor=AUTOR):
    """Identifica y apunta los puertos abiertos de esas IPs que toca (ver el principio del módulo). recien: los pk de
    los nuevos y los recién abiertos otra vez. sonda(ip, puerto) da un servicios.Identificado (por defecto,
    servicios.identifica) o su dict; el de los informes de una sonda remota, lo que ella mandó, o None si no le
    preguntó (no se apunta nada de ese puerto). autor: quien firma en el historial. Devuelve un Resultado."""
    ahora = ahora or timezone.now()
    sonda = sonda or servicios.identifica
    recien = frozenset(recien)
    objetivos = que_identificar(ips, abiertos)
    resultado = Resultado(puertos=len(objetivos))
    preguntar = [t for t in objetivos if toca(t[1], ahora, recien)]
    respuestas = [(t, identificado) for t, identificado in a_la_vez(preguntar, sonda) if identificado is not None]
    resultado.preguntados = len(respuestas)
    for (ip, p), identificado in respuestas:
        try:
            if apunta(p, identificado, ahora, recien=p.pk in recien, resultado=resultado, autor=autor):
                resultado.reconocidos += 1
        except DatabaseError as e:
            # el puerto ya no está (se ha borrado su IP mientras se le preguntaba) o la base falla: se cuenta y se sigue
            log.warning('Servicios: no se ha podido apuntar %s:%s: %s', ip, p.puerto, e)
            resultado.errores.append((f'{ip}:{p.puerto}', f'No se ha podido apuntar ({type(e).__name__}).'))
    return resultado


def servicio_para_la_lista(actual, visto_antes, puerto, nuevo):
    """El servicio que se queda en la lista con el que se acaba de reconocer (ver el principio del módulo)."""
    from .puertos import SERVICIOS
    if not nuevo or nuevo == actual:
        return actual
    if not actual or actual == visto_antes:
        return nuevo
    if actual != SERVICIOS.get(puerto, ''):
        return actual               # lo escribió una persona o lo trajo un escaneo importado
    if nuevo in GENERICOS or actual.startswith(nuevo):
        return actual               # «https-alt» por «https», «smtp-envio» por «smtp»: el de antes dice más
    return nuevo


def limpio(identificado):
    """El servicios.Identificado de uno o de su como_dict() (quizá de otra máquina), limpio otra vez."""
    if isinstance(identificado, dict):
        return servicios.Identificado.de_dict(identificado)
    return servicios.Identificado.de_dict(identificado.como_dict())


def queda(servicio, servicio_visto, puerto, identificado):
    """Lo que queda en un puerto (su servicio de la lista y lo identificado) con lo que se acaba de identificar, o
    None si no se ha podido preguntar (se queda lo de antes). Sin la base: lo usa también la sonda remota, para elegir
    como el central los certificados y las webs que lee (sondas/lectura.py)."""
    identificado = limpio(identificado)
    if identificado.error and not identificado.servicio and not identificado.detalle:
        return None
    return {'servicio_visto': identificado.servicio, 'producto': identificado.producto,
            'version': identificado.version, 'detalle': identificado.detalle or identificado.error,
            'riesgo': identificado.riesgo, 'tls': identificado.tls, 'http': identificado.http,
            'servicio': servicio_para_la_lista(servicio, servicio_visto, puerto, identificado.servicio)}


def apunta(p, identificado, ahora=None, recien=False, resultado=None, autor=AUTOR):
    """Apunta en el puerto p (un PuertoAbierto con su IP) lo que se ha identificado (un servicios.Identificado o su
    como_dict(): se vuelve a limpiar), en su transacción, y da o cierra su aviso S. True si se ha reconocido. autor:
    quien firma en el historial y en los avisos que cierra."""
    from red.models import PuertoAbierto
    ahora = ahora or timezone.now()
    identificado = limpio(identificado)
    o = p.ip
    with transaction.atomic(), pghistory.context(usuario=autor, motivo=f'Identificado en {o.direccion.ip}:{p.puerto}'):
        # el de ahora (una persona puede haberle cambiado el servicio mientras se le preguntaba), bloqueado: el
        # escaneo de puertos o el amplio pueden estar apuntando el mismo
        actual = PuertoAbierto.objects.select_for_update(of=('self',)).filter(pk=p.pk).first()
        if actual is None:
            return False
        actual.ip = o
        riesgo_antes = actual.riesgo
        actual.identificado = ahora
        nuevos = queda(actual.servicio, actual.servicio_visto, actual.puerto, identificado)
        if nuevos is None:
            # no se ha podido preguntar: lo de antes se queda (y su aviso, si lo tiene)
            actual.save(update_fields=['identificado'])
        else:
            for campo, valor in nuevos.items():
                maximo = PuertoAbierto._meta.get_field(campo).max_length
                setattr(actual, campo, valor[:maximo] if maximo else valor)
            actual.save(update_fields=['identificado', *nuevos, 'modificado'])
            if avisa(actual, riesgo_antes, recien, ahora, autor) is not None and resultado is not None:
                resultado.expuestos.append(actual)
    # lo de p, como ha quedado (lo usan quienes vienen después en el mismo escaneo)
    for campo in ('servicio', 'servicio_visto', 'producto', 'version', 'detalle', 'riesgo', 'tls', 'http',
                  'identificado'):
        setattr(p, campo, getattr(actual, campo))
    return identificado.reconocido


def texto_del_aviso(p):
    """«Puerto 6379/tcp en 192.0.2.10 (srv-cache): Redis sin contraseña (Redis 7.2.4). Redis contesta...» (empieza
    como los de «puerto nuevo»: así se cierran al cerrarse el puerto)."""
    o = p.ip
    equipo = f' ({o.maquina})' if o.maquina_id else ''
    programa = ' '.join(x for x in (p.producto, p.version) if x)
    programa = f' ({programa})' if programa else ''
    return (f'Puerto {p.puerto}/{p.protocolo} en {o.direccion.ip}{equipo}: {servicios.titulo_riesgo(p.riesgo)}'
            f'{programa}. {servicios.explicacion_riesgo(p.riesgo)}')


def avisa(p, riesgo_antes, recien, ahora, autor=AUTOR):
    """Da o cierra el aviso S del puerto p según su riesgo (ver el principio del módulo); el nuevo, o None."""
    from .models import Aviso
    o = p.ip
    if o.vrf_id is not None:
        return None
    sin_revisar = Aviso.objects.filter(tipo='S', ip=str(o.direccion.ip), revisado__isnull=True,
                                       texto__startswith=f'Puerto {p.puerto}/{p.protocolo} ')
    if not p.riesgo:
        sin_revisar.update(revisado=ahora, revisado_por=f'{autor} (ya no está expuesto)')
        return None
    if p.riesgo != riesgo_antes:
        sin_revisar.update(revisado=ahora, revisado_por=f'{autor} (ha cambiado lo que hay en el puerto)')
    elif not recien or sin_revisar.exists():
        return None
    return Aviso.objects.create(tipo='S', ip=str(o.direccion.ip), texto=texto_del_aviso(p), creado=ahora)
