"""
Los certificados que enseñan los puertos TLS (HTTPS) de las IPs que escanea el escaneo de puertos (escaner/puertos.py:
lee() va después de su transacción). Solo se miran esas IPs, las de los segmentos con «Escanear» (las de las máquinas
excluidas del descubrimiento, nunca), y solo los puertos que acaba de ver abiertos:
- los de un servicio TLS (https, https-alt, proxmox, winrm-https) o con un número de PUERTOS_TLS;
- los que hablan TLS, en cualquier puerto (lo ha visto la identificación de servicios: escaner/identificacion.py);
- el puerto de los despliegues de su máquina que responden «Sí»: un Tomcat en el 8080 con TLS también se lee.
Se lee el certificado sin comprobar su cadena (sondas.certificado), y de él el CN (o el primer nombre DNS de sus
otros nombres), sus otros nombres (SAN, DNS e IP), el emisor, las fechas (locales), el nº de serie y la huella SHA-256.
Lo ha escrito cualquiera: sus textos se guardan sin caracteres de control ni invisibles (un CN con un NUL no se puede
guardar) y recortados, y uno que no se entiende o no se puede apuntar se salta (con su error en el resultado), sin parar
el paso. Primero a la IP, sin nombre (el que ve quien pide https://IP, como la fila de la IP de «Apps encontradas»), y
después con cada nombre que se le conoce a ese puerto (escaner/nombres.py: los de sus webs ya encontradas por nombre,
los del inventario y los del certificado que acaba de enseñar; los nuevos, por turnos si no caben todos), en el saludo
TLS (SNI): un servidor con varias webs enseña el de cada una solo a quien la pide por su nombre, y así cada web de «Apps
encontradas» queda enlazada con el suyo. A la misma IP siempre (el nombre no se busca en el DNS), con los topes de
nombres.py (por puerto, por IP y por pasada). El mismo certificado (la misma huella) leído con varios nombres o en
varios puertos se apunta una vez.

Qué se hace con cada uno:
- un autofirmado (el emisor es el propio sujeto: switches, iDRAC, impresoras) no se apunta, solo se cuenta;
- si ya está por su huella, solo se añade la máquina de la IP a «Instalado en»;
- si no, uno sin huella con el mismo CN, caducidad y nº de serie (escrito a mano o importado) recibe la huella y la
  máquina, y nada más: sigue con su origen;
- si no está, se da de alta con Origen Escáner, de tipo Servidor e instalado en la máquina de la IP;
- renovación: si esa máquina tiene uno de origen Escáner, no retirado, con el mismo CN y una caducidad anterior,
  el nuevo lo sustituye y así lo retira. Uno escrito a mano no se retira nunca solo.
Una IP sin máquina (en Revisar) no da de alta nada: el certificado se cuenta en «sin máquina».
Todo queda en el historial firmado «Escáner», con «Leído en https://ip:puerto» (y el nombre, si se leyó con uno).
Un certificado raro (una caducidad del año 9999, una extensión repetida, un NUL en un nombre) no para los demás: lo
que no se entiende de él se deja (analiza: sin sus otros nombres, o ninguno si no se entiende nada), y lo que aun así
falla con uno (al leerlo o al apuntarlo) se apunta en sus errores y se sigue con el siguiente.
"""
import hashlib
import logging
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timezone as tz

import pghistory
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from . import nombres, sondas

AUTOR = 'Escáner'
log = logging.getLogger(__name__)
# los servicios (de escaner/puertos.SERVICIOS) y los números de puerto en los que se busca un certificado
SERVICIOS_TLS = frozenset({'https', 'https-alt', 'proxmox', 'winrm-https'})
PUERTOS_TLS = frozenset({443, 4443, 7443, 8006, 8443, 9443, 10443})
SIMULTANEAS = 20            # lecturas a la vez
ESPERA = 5                  # segundos por lectura


@dataclass
class Leido:
    """Lo que se saca de un certificado (DER) para apuntarlo."""
    nombre_comun: str
    otros_nombres: list
    emisor: str
    inicio: object
    caducidad: object
    num_serie: str
    huella: str
    autofirmado: bool


@dataclass
class Resultado:
    puertos: int = 0            # puertos TLS en los que se ha intentado leer
    leidos: int = 0             # certificados distintos leídos (por su huella)
    nuevos: list = field(default_factory=list)
    renovados: list = field(default_factory=list)       # los nuevos que sustituyen a otro
    al_dia: list = field(default_factory=list)          # los que ya estaban y reciben huella o máquina
    autofirmados: int = 0
    sin_maquina: int = 0
    errores: list = field(default_factory=list)         # (dónde, por qué)
    por_nombre: int = 0         # lecturas con un nombre (SNI): escaner/nombres.py
    sin_probar: int = 0         # nombres que no se prueban: no caben en los topes (nombres.que_topes)
    no_valen: int = 0           # nombres de los certificados que no se pueden pedir
    ejemplos: list = field(default_factory=list)        # unos pocos de esos, limpios, para el log

    def texto(self):
        partes = [f'{self.puertos} puertos TLS', f'{self.leidos} leídos', f'{len(self.nuevos)} nuevos', f'{len(self.renovados)} renovados',
                  f'{self.autofirmados} autofirmados (no se apuntan)']
        if self.al_dia:
            partes.append(f'{len(self.al_dia)} puestos al día')
        if self.sin_maquina:
            partes.append(f'{self.sin_maquina} en IPs sin máquina (no se apuntan)')
        if self.por_nombre:
            partes.append(f'{self.por_nombre} lecturas por nombre')
        if self.sin_probar:
            partes.append(f'{self.sin_probar} nombres sin probar ({nombres.que_topes()})')
        if self.errores:
            partes.append(f'{len(self.errores)} con error')
        return 'Certificados: ' + ', '.join(partes)

    def suma(self, apuntado):
        """Lo apuntado de un certificado (su Resultado), una vez guardado: lo que se deshace no se cuenta. Cada
        certificado, una vez en cada lista (el mismo en dos máquinas, nuevo o al día en la primera)."""
        self.nuevos += [c for c in apuntado.nuevos if c not in self.nuevos]
        self.renovados += [c for c in apuntado.renovados if c not in self.renovados]
        self.al_dia += [c for c in apuntado.al_dia if c not in self.al_dia and c not in self.nuevos]


def _fecha_local(momento):
    """La fecha local; la de UTC si la local no cabe en un datetime («no caduca»: el 31/12/9999 a las 23:59:59 UTC,
    que en Madrid ya es del año 10000)."""
    momento = momento.replace(tzinfo=tz.utc) if momento.tzinfo is None else momento
    try:
        return timezone.localtime(momento).date()
    except OverflowError:
        return momento.date()


def _texto(valor):
    """Un texto de un certificado, para guardarlo: sin caracteres de control ni invisibles (los de las categorías C de
    Unicode: un NUL, los de cambiar el sentido de la escritura, los de anchura cero...) y sin espacios a los lados."""
    return ''.join(c for c in str(valor) if unicodedata.category(c)[0] != 'C').strip()


def analiza(der):
    """Leido de un certificado en DER, o None si no se entiende o no tiene ningún nombre. Nunca lanza: lo ha escrito
    cualquiera, y uno mal hecho no para el paso de los certificados. Si lo que no se entiende son sus extensiones (dos
    veces la misma, otro tipo de nombre que cryptography no conoce...), como sin otros nombres."""
    try:
        return _analiza(der)
    except Exception:       # noqa: BLE001 — uno que no se entiende, como cualquier otro que no se entiende
        return None


def _analiza(der):
    from cryptography import x509
    from cryptography.x509.oid import NameOID

    from certificados.models import normaliza_hex

    from .certificado_der import carga, serie_hex
    try:
        cert = carga(der)           # también con un nº de serie que no es positivo (escaner/certificado_der.py)
    except ValueError:
        return None

    def atributo(nombre, oid):
        try:
            valores = nombre.get_attributes_for_oid(oid)
        except ValueError:
            return ''
        return _texto(valores[0].value) if valores else ''

    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        dns = [n for n in (_texto(n).lower() for n in san.get_values_for_type(x509.DNSName)) if n]
        ips = [str(i) for i in san.get_values_for_type(x509.IPAddress)]
    except Exception:       # noqa: BLE001 — sin ellos (ExtensionNotFound) o mal hechos: como sin ellos
        dns, ips = [], []
    cn = atributo(cert.subject, NameOID.COMMON_NAME).lower() or (dns[0] if dns else '')
    if not cn:
        return None
    otros = list(dict.fromkeys(n for n in [*dns, *ips] if n != cn))
    emisor = atributo(cert.issuer, NameOID.COMMON_NAME) or atributo(cert.issuer, NameOID.ORGANIZATION_NAME)
    return Leido(
        nombre_comun=cn[:255], otros_nombres=[n[:255] for n in otros], emisor=emisor[:150],
        inicio=_fecha_local(cert.not_valid_before_utc), caducidad=_fecha_local(cert.not_valid_after_utc),
        num_serie=normaliza_hex(serie_hex(der))[:100],
        huella=hashlib.sha256(der).hexdigest().upper(), autofirmado=cert.issuer == cert.subject)


def es_tls(servicio, puerto, tls=False, desplegado=False):
    """¿Se lee el certificado de este puerto? Su servicio, su número, que hable TLS (identificacion.py) o que lo diga
    un despliegue de su máquina (ver el principio del módulo). Sin la base: lo usa también la sonda remota
    (sondas/lectura.py), para elegir lo mismo."""
    return (servicio or '').strip().lower() in SERVICIOS_TLS or puerto in PUERTOS_TLS or bool(tls) or desplegado


def que_leer(ips, abiertos=None):
    """[(ip, puerto, DireccionIP)] de lo que se lee. ips = {ip (texto): DireccionIP}, las que acaba de escanear el
    escaneo de puertos; abiertos = {ip: {puertos}} los que acaba de ver abiertos (sin él, los TCP de esas IPs que no
    están Cerrados)."""
    from aplicaciones.models import Despliegue, Responde
    from red.models import EstadoPuerto, Protocolo, PuertoAbierto
    if not ips:
        return []
    por_id = {o.pk: (ip, o) for ip, o in ips.items()}
    filas = (PuertoAbierto.objects.filter(ip_id__in=por_id, protocolo=Protocolo.TCP)
             .exclude(estado=EstadoPuerto.CERRADO).values_list('ip_id', 'puerto', 'servicio', 'tls'))
    maquinas = {o.maquina_id for o in ips.values() if o.maquina_id}
    despliegues = set()
    if maquinas:
        despliegues = set(Despliegue.objects.con_responde().filter(
            maquina_id__in=maquinas, responde=Responde.SI.value, puerto__isnull=False)
            .values_list('maquina_id', 'puerto'))
    salida = []
    for ip_id, puerto, servicio, tls in filas:
        ip, o = por_id[ip_id]
        if abiertos is not None and puerto not in abiertos.get(ip, ()):
            continue
        if es_tls(servicio, puerto, tls, (o.maquina_id, puerto) in despliegues):
            salida.append((ip, puerto, o))
    return sorted(set(salida), key=lambda t: (t[0], t[1]))


def lee(ips, ahora=None, abiertos=None, sonda=None, autor=AUTOR):
    """Lee y apunta los certificados de los puertos TLS de esas IPs (ver el principio del módulo): a la IP y con cada
    nombre de cada puerto. Devuelve un Resultado. Las lecturas van a la vez (SIMULTANEAS; con nombre, nombres.POR_IP
    como mucho a una misma IP) y fuera de cualquier transacción; cada certificado se apunta en la suya, firmado por
    autor. sonda: la que lee cada uno (sondas.certificado); la de los informes de una sonda (sondas/aplica.py) da lo
    que ella ha leído (None, lo que no ha leído o no enseña certificado)."""
    ahora = ahora or timezone.now()
    sonda = sonda or sondas.certificado
    objetivos = que_leer(ips, abiertos)
    resultado = Resultado(puertos=len(objetivos))
    if not objetivos:
        return resultado

    def una(t):
        ip, puerto, _, nombre = t
        return sonda(ip, puerto, nombre=nombre or None, espera=ESPERA)

    a_la_ip = [(ip, puerto, o, '') for ip, puerto, o in objetivos]
    with ThreadPoolExecutor(max_workers=min(SIMULTANEAS, len(a_la_ip))) as hilos:
        leidas = list(zip(a_la_ip, hilos.map(una, a_la_ip)))
    trabajos = que_leer_por_nombre(leidas, resultado, ahora)
    resultado.por_nombre = len(trabajos)
    leidas += nombres.a_la_vez(trabajos, una, SIMULTANEAS, ip_de=lambda t: t[0])

    huellas = set()
    vistos = set()          # (huella, IP): el mismo certificado con varios nombres o en varios puertos, una vez
    for (ip, puerto, o, nombre), der in leidas:
        donde = f'https://{ip}:{puerto}' + (f' ({nombre})' if nombre else '')
        try:
            datos = analiza(der) if der else None
        except Exception as e:  # noqa: BLE001  uno raro no para los demás (analiza no lanza: por si acaso)
            # y sale una vez, como uno que se apunta: no otra por cada nombre con el que se ha leído
            if (clave := (hashlib.sha256(der).hexdigest().upper(), o.pk)) not in vistos:
                vistos.add(clave)
                resultado.errores.append((donde, f'no se entiende el certificado: {_mensaje(e)}'))
            continue
        if datos is None:
            continue
        if datos.huella not in huellas:
            huellas.add(datos.huella)
            resultado.leidos += 1
            if datos.autofirmado:
                resultado.autofirmados += 1
        if datos.autofirmado or (datos.huella, o.pk) in vistos:
            continue
        vistos.add((datos.huella, o.pk))
        if not o.maquina_id:
            resultado.sin_maquina += 1
            continue
        apuntado = Resultado()
        try:
            # cada uno en lo suyo: uno que la base no admite (o que no se puede guardar) no deja la conexión a medias
            # ni para los demás
            with transaction.atomic():
                # el autor, solo si no es el de siempre (el de los informes de una sonda): apunta sigue admitiendo
                # lo mismo que antes
                apunta(datos, o.maquina, donde, apuntado, **({} if autor == AUTOR else {'autor': autor}))
        except Exception as e:  # noqa: BLE001  también un error de la base: uno no para los demás
            resultado.errores.append((donde, _mensaje(e)))
        else:       # se cuenta cuando su savepoint ha salido bien: el que se deshace no está apuntado
            resultado.suma(apuntado)
    if resultado.no_valen or resultado.sin_probar:
        log.info('Certificados: %s nombres de los certificados no se piden porque no valen (%s) y %s nombres se quedan '
                 'sin probar (%s)', resultado.no_valen, ', '.join(resultado.ejemplos) or '-', resultado.sin_probar,
                 nombres.que_topes())
    return resultado


def que_leer_por_nombre(leidas, resultado, ahora):
    """[(ip, puerto, DireccionIP, nombre)] de lo que se lee con nombre (escaner/nombres.py), con lo leído a la IP
    (leidas: [((ip, puerto, DireccionIP, ''), DER o None)]): de cada puerto, los nombres de sus webs ya encontradas por
    nombre (para que cada una siga enlazada con el suyo) y los nuevos: los de su IP en el inventario y los del
    certificado que acaba de enseñar a la IP, primero los de las aplicaciones desplegadas en ese puerto y los demás por
    turnos (se apunta cuándo se pide cada uno: nombres.apunta_probados). También si no ha enseñado ninguno: hay
    servidores que sin nombre no saludan. Con los topes de nombres.para (por puerto) y nombres.topes (por IP y por
    pasada): lo que no cabe se cuenta en el resultado."""
    from descubrimiento.models import EstadoWeb, PasoNombres, WebEncontrada
    from red.models import Protocolo, PuertoAbierto
    direcciones = {o.pk: o for (_, _, o, _), _ in leidas}
    conocidos = nombres.Conocidos(list(direcciones.values()))
    con_fila, descartadas = defaultdict(list), defaultdict(list)
    for ip_id, puerto, host, estado in (WebEncontrada.objects.filter(puerto__ip_id__in=direcciones).exclude(host='')
                                        .values_list('puerto__ip_id', 'puerto__puerto', 'host', 'estado')):
        con_fila[(ip_id, puerto)].append(host)
        if estado == EstadoWeb.DESCARTADA:
            descartadas[(ip_id, puerto)].append(host)
    abiertos = {(ip_id, puerto): pk for pk, ip_id, puerto in PuertoAbierto.objects.filter(
        ip_id__in=direcciones, protocolo=Protocolo.TCP).values_list('pk', 'ip_id', 'puerto')}
    probados = nombres.probados_en(abiertos.values(), PasoNombres.CERTIFICADOS)
    trabajos, candidatos = elige_por_nombre(leidas, resultado, conocidos, con_fila, descartadas, abiertos, probados)
    pedidos = defaultdict(list)
    for _, puerto, o, nombre in trabajos:
        if (o.pk, puerto) in abiertos and nombre not in con_fila.get((o.pk, puerto), ()):
            pedidos[abiertos[(o.pk, puerto)]].append(nombre)
    nombres.apunta_probados(PasoNombres.CERTIFICADOS, pedidos, candidatos, probados, ahora)
    return trabajos


def elige_por_nombre(leidas, resultado, conocidos, con_fila, descartadas, abiertos, probados):
    """Lo de que_leer_por_nombre sin la base: ([(ip, puerto, DireccionIP, nombre)], {id del puerto: candidatos}).
    con_fila y descartadas: {(id de la IP, puerto): [hosts]} de sus webs por nombre (todas y las descartadas);
    abiertos: {(id de la IP, puerto): id del puerto}; conocidos: los nombres del inventario (de y del_puerto, como
    nombres.Conocidos); probados: nombres.probados_en. La sonda (sondas/lectura.py) elige así lo que lee, con lo que le
    manda el servidor central en vez de las filas."""
    trabajos, candidatos = [], {}
    for (ip, puerto, o, _), der in leidas:
        abierto = abiertos.get((o.pk, puerto))
        lista = nombres.para(conocidos.de(o), nombres.del_certificado(der) if der else (),
                             sorted(con_fila.get((o.pk, puerto), ())), descartadas=descartadas.get((o.pk, puerto), ()),
                             preferidos=conocidos.del_puerto(o, puerto), probados=probados.get(abierto))
        resultado.no_valen += lista.no_valen
        resultado.sin_probar += lista.no_caben
        if lista.ejemplo and len(resultado.ejemplos) < 5:
            resultado.ejemplos.append(lista.ejemplo)
        if abierto is not None:
            candidatos[abierto] = lista.candidatos
        trabajos += [(ip, puerto, o, nombre) for nombre in lista.nombres]
    trabajos, no_caben = nombres.topes(trabajos, ip_de=lambda t: t[0],
                                       releer=lambda t: t[3] in con_fila.get((t[2].pk, t[1]), ()))
    resultado.sin_probar += no_caben
    return trabajos, candidatos


def _mensaje(e):
    """El texto de un error al apuntar un certificado, para el resultado y el log: limpio y corto (puede llevar algo
    del certificado)."""
    from .webs import limpio
    if isinstance(e, ValidationError):
        return limpio('; '.join(e.messages), 300)
    return limpio(str(e).splitlines()[0] if str(e) else type(e).__name__, 300)


def _ya_esta(datos):
    """El que ya está: por su huella o, uno sin huella, por su CN, caducidad y nº de serie."""
    from certificados.models import Certificado
    c = Certificado.objects.filter(huella=datos.huella).first()
    if c is None:
        c = (Certificado.objects.annotate(_cn=Lower('nombre_comun'))
             .filter(_cn=datos.nombre_comun, caducidad=datos.caducidad, num_serie=datos.num_serie, huella='').first())
    return c


def apunta(datos, maquina, donde, resultado, autor=AUTOR):
    """Apunta un certificado leído (no autofirmado) en la máquina de su IP."""
    from certificados.models import Certificado
    with pghistory.context(usuario=autor, motivo=f'Leído en {donde}'):
        intento = Resultado()
        try:
            with transaction.atomic():
                _apunta(datos, maquina, intento)
        except IntegrityError:
            # otro lo ha apuntado a la vez: ya está, por su huella (lo del intento, deshecho, no se cuenta)
            c = Certificado.objects.filter(huella=datos.huella).first()
            if c is None:
                raise
            intento = Resultado()
            with transaction.atomic():
                _instalado_en(c, maquina, intento)
    resultado.suma(intento)


def _instalado_en(c, maquina, resultado):
    if not c.maquinas.filter(pk=maquina.pk).exists():
        c.maquinas.add(maquina)
        if c not in resultado.al_dia and c not in resultado.nuevos:
            resultado.al_dia.append(c)


def _apunta(datos, maquina, resultado):
    from certificados.models import Certificado, OrigenCertificado, TipoCertificado
    c = _ya_esta(datos)
    if c is not None:
        if not c.huella:
            c.huella = datos.huella
            c.full_clean()
            c.save(update_fields=['huella', 'modificado'])
            if c not in resultado.al_dia:
                resultado.al_dia.append(c)
        _instalado_en(c, maquina, resultado)
        return
    anterior = (Certificado.objects.annotate(_cn=Lower('nombre_comun'))
                .filter(Q(maquinas=maquina), _cn=datos.nombre_comun, origen=OrigenCertificado.ESCANER, retirado=False,
                        caducidad__lt=datos.caducidad)
                .order_by('-caducidad', '-pk').first())
    c = Certificado(nombre_comun=datos.nombre_comun, otros_nombres=datos.otros_nombres, emisor=datos.emisor,
                    inicio=datos.inicio, caducidad=datos.caducidad, num_serie=datos.num_serie, huella=datos.huella,
                    tipo=TipoCertificado.SERVIDOR, origen=OrigenCertificado.ESCANER, sustituye_a=anterior)
    c.full_clean()
    c.save()
    c.maquinas.add(maquina)
    resultado.nuevos.append(c)
    if anterior is not None:
        resultado.renovados.append(c)
