"""
Los certificados que enseñan los puertos TLS (HTTPS) de las IPs que escanea el escaneo de puertos (escaner/puertos.py:
lee() va después de su transacción). Solo se miran esas IPs, las de los segmentos con «Escanear» (las de las máquinas
excluidas del descubrimiento, nunca), y solo los puertos que acaba de ver abiertos:
- los de un servicio TLS (https, https-alt, proxmox, winrm-https) o con un número de PUERTOS_TLS;
- el puerto de los despliegues de su máquina que responden «Sí»: un Tomcat en el 8080 con TLS también se lee.
Se lee el certificado sin comprobar su cadena (sondas.certificado), y de él el CN (o el primer nombre DNS de sus
otros nombres), sus otros nombres (SAN, DNS e IP), el emisor, las fechas (locales), el nº de serie y la huella SHA-256.

Qué se hace con cada uno:
- un autofirmado (el emisor es el propio sujeto: switches, iDRAC, impresoras) no se apunta, solo se cuenta;
- si ya está por su huella, solo se añade la máquina de la IP a «Instalado en»;
- si no, uno sin huella con el mismo CN, caducidad y nº de serie (escrito a mano o importado) recibe la huella y la
  máquina, y nada más: sigue con su origen;
- si no está, se da de alta con Origen Escáner, de tipo Servidor e instalado en la máquina de la IP;
- renovación: si esa máquina tiene uno de origen Escáner, no retirado, con el mismo CN y una caducidad anterior,
  el nuevo lo sustituye y así lo retira. Uno escrito a mano no se retira nunca solo.
Una IP sin máquina (en Revisar) no da de alta nada: el certificado se cuenta en «sin máquina».
Todo queda en el historial firmado «Escáner», con «Leído en https://ip:puerto».
Un certificado raro (una caducidad del año 9999, una extensión repetida, un NUL en un nombre) no para los demás: lo
que falla con uno se apunta en sus errores y se sigue con el siguiente.
"""
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timezone as tz

import pghistory
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from . import sondas

AUTOR = 'Escáner'
# los servicios (de escaner/puertos.SERVICIOS) y los números de puerto en los que se busca un certificado
SERVICIOS_TLS = frozenset({'https', 'https-alt', 'proxmox', 'winrm-https'})
PUERTOS_TLS = frozenset({443, 4443, 7443, 8006, 8443, 9443, 10443})
SIMULTANEAS = 20            # lecturas a la vez
ESPERA = 5                  # segundos por lectura
# los caracteres de control de un nombre (un NUL no cabe en la base): fuera
CONTROL = re.compile(r'[\x00-\x1f\x7f]')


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

    def texto(self):
        partes = [f'{self.puertos} puertos TLS', f'{self.leidos} leídos', f'{len(self.nuevos)} nuevos', f'{len(self.renovados)} renovados',
                  f'{self.autofirmados} autofirmados (no se apuntan)']
        if self.al_dia:
            partes.append(f'{len(self.al_dia)} puestos al día')
        if self.sin_maquina:
            partes.append(f'{self.sin_maquina} en IPs sin máquina (no se apuntan)')
        if self.errores:
            partes.append(f'{len(self.errores)} con error')
        return 'Certificados: ' + ', '.join(partes)


def _fecha_local(momento):
    """La fecha local; la de UTC si la local no cabe en un datetime («no caduca»: el 31/12/9999 a las 23:59:59 UTC,
    que en Madrid ya es del año 10000)."""
    momento = momento.replace(tzinfo=tz.utc) if momento.tzinfo is None else momento
    try:
        return timezone.localtime(momento).date()
    except OverflowError:
        return momento.date()


def analiza(der):
    """Leido de un certificado en DER, o None si no se entiende o no tiene ningún nombre."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID

    from certificados.models import normaliza_hex
    try:
        cert = x509.load_der_x509_certificate(der)
    except ValueError:
        return None

    def atributo(nombre, oid):
        try:
            valores = nombre.get_attributes_for_oid(oid)
        except ValueError:
            return ''
        return CONTROL.sub('', str(valores[0].value)).strip() if valores else ''

    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        dns = [d for n in san.get_values_for_type(x509.DNSName) if (d := CONTROL.sub('', n).strip().lower())]
        ips = [str(i) for i in san.get_values_for_type(x509.IPAddress)]
    except (x509.ExtensionNotFound, x509.DuplicateExtension, ValueError):
        dns, ips = [], []
    cn = atributo(cert.subject, NameOID.COMMON_NAME).lower() or (dns[0] if dns else '')
    if not cn:
        return None
    otros = list(dict.fromkeys(n for n in [*dns, *ips] if n != cn))
    emisor = atributo(cert.issuer, NameOID.COMMON_NAME) or atributo(cert.issuer, NameOID.ORGANIZATION_NAME)
    return Leido(
        nombre_comun=cn[:255], otros_nombres=[n[:255] for n in otros], emisor=emisor[:150],
        inicio=_fecha_local(cert.not_valid_before_utc), caducidad=_fecha_local(cert.not_valid_after_utc),
        num_serie=normaliza_hex(format(cert.serial_number, 'X'))[:100],
        huella=hashlib.sha256(der).hexdigest().upper(), autofirmado=cert.issuer == cert.subject)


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
             .exclude(estado=EstadoPuerto.CERRADO).values_list('ip_id', 'puerto', 'servicio'))
    maquinas = {o.maquina_id for o in ips.values() if o.maquina_id}
    despliegues = set()
    if maquinas:
        despliegues = set(Despliegue.objects.con_responde().filter(
            maquina_id__in=maquinas, responde=Responde.SI.value, puerto__isnull=False)
            .values_list('maquina_id', 'puerto'))
    salida = []
    for ip_id, puerto, servicio in filas:
        ip, o = por_id[ip_id]
        if abiertos is not None and puerto not in abiertos.get(ip, ()):
            continue
        if (servicio or '').strip().lower() in SERVICIOS_TLS or puerto in PUERTOS_TLS \
                or (o.maquina_id, puerto) in despliegues:
            salida.append((ip, puerto, o))
    return sorted(set(salida), key=lambda t: (t[0], t[1]))


def lee(ips, ahora=None, abiertos=None, sonda=None):
    """Lee y apunta los certificados de los puertos TLS de esas IPs (ver el principio del módulo). Devuelve un
    Resultado. Las lecturas van a la vez (SIMULTANEAS) y fuera de cualquier transacción; cada certificado se apunta
    en la suya."""
    ahora = ahora or timezone.now()
    sonda = sonda or sondas.certificado
    objetivos = que_leer(ips, abiertos)
    resultado = Resultado(puertos=len(objetivos))
    if not objetivos:
        return resultado

    def una(t):
        ip, puerto, o = t
        return t, sonda(ip, puerto, nombre=(o.nombre_dns or None), espera=ESPERA)

    with ThreadPoolExecutor(max_workers=min(SIMULTANEAS, len(objetivos))) as hilos:
        leidas = list(hilos.map(una, objetivos))

    huellas = set()
    for (ip, puerto, o), der in leidas:
        donde = f'https://{ip}:{puerto}'
        try:
            datos = analiza(der) if der else None
        except Exception as e:  # noqa: BLE001  uno raro no para los demás
            resultado.errores.append((donde, f'no se entiende el certificado: {_mensaje(e)}'))
            continue
        if datos is None:
            continue
        if datos.huella not in huellas:
            huellas.add(datos.huella)
            resultado.leidos += 1
            if datos.autofirmado:
                resultado.autofirmados += 1
        if datos.autofirmado:
            continue
        if not o.maquina_id:
            resultado.sin_maquina += 1
            continue
        try:
            apunta(datos, o.maquina, donde, resultado)
        except Exception as e:  # noqa: BLE001  también un error de la base: uno no para los demás
            resultado.errores.append((donde, _mensaje(e)))
    return resultado


def _mensaje(e):
    if isinstance(e, ValidationError):
        return '; '.join(e.messages)
    return str(e).splitlines()[0] if str(e) else type(e).__name__


def _ya_esta(datos):
    """El que ya está: por su huella o, uno sin huella, por su CN, caducidad y nº de serie."""
    from certificados.models import Certificado
    c = Certificado.objects.filter(huella=datos.huella).first()
    if c is None:
        c = (Certificado.objects.annotate(_cn=Lower('nombre_comun'))
             .filter(_cn=datos.nombre_comun, caducidad=datos.caducidad, num_serie=datos.num_serie, huella='').first())
    return c


def apunta(datos, maquina, donde, resultado):
    """Apunta un certificado leído (no autofirmado) en la máquina de su IP."""
    from certificados.models import Certificado
    with pghistory.context(usuario=AUTOR, motivo=f'Leído en {donde}'):
        try:
            with transaction.atomic():
                _apunta(datos, maquina, resultado)
        except IntegrityError:
            # otro lo ha apuntado a la vez: ya está, por su huella
            c = Certificado.objects.filter(huella=datos.huella).first()
            if c is None:
                raise
            with transaction.atomic():
                _instalado_en(c, maquina, resultado)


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
