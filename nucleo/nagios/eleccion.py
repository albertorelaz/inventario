"""
Lo que se elige en «Elegir qué va a Nagios» (Ajustes → Exportar a Nagios): vale para todas las descargas. Solo se
guarda lo que se quita, así lo nuevo va solo; sin nada quitado, la exportación sale igual que sin la ventana.

- Las máquinas, una a una (MaquinaFueraDeNagios). Se eligen las que pueden ir (PUEDEN_IR); una quitada se trata como
  una que no puede ir: ni su equipo ni sus servicios, y lo que colgaba de ella en Nagios cuelga del siguiente que va.
- Las comprobaciones (los campos nagios_* de Ajustes): los puertos (los del escáner y los de los despliegues), SNMP, la
  caducidad de los certificados y las URL de las aplicaciones. La del propio equipo (el ping, o un puerto TCP) va
  siempre: Nagios no tiene un equipo sin ella. Para no vigilar un equipo, se quita la máquina.
- Las URL de las aplicaciones (UrlFueraDeNagios) y los certificados (CertificadoFueraDeNagios), uno a uno.
- Los puertos de cada máquina, uno a uno (PuertoFueraDeNagios): por su protocolo y su número, no por su fila de puerto
  abierto, que el escáner y las importaciones pueden borrar y volver a crear.

Aquí: qué se ha elegido (Eleccion), las máquinas que pueden ir, sus puertos como los exporta inventario.py y las URL
como se enseñan en la ventana (sin usuario, contraseña ni lo que va detrás de «?»).
"""
from collections import defaultdict
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from django.db.models import CharField, IntegerField, Q, Value

from aplicaciones.models import Despliegue
from maquinas.models import Maquina
from red.models import PuertoAbierto

from .tablas import CLASES, PUERTOS_TCP, PUERTOS_UDP, SUELEN_SER_UDP

# las máquinas que pueden ir a Nagios (las demás, en «Lo que no va» del LEEME.txt; las retiradas, ni eso)
PUEDEN_IR = Maquina.LOS_TOCA_EL_ESCANER & Q(ip_principal__isnull=False)
# las comprobaciones que se pueden quitar: (campo de Ajustes, cómo se llama en la ventana y en el LEEME.txt)
COMPROBACIONES = (
    ('nagios_puertos', 'puertos abiertos'),
    ('nagios_snmp', 'SNMP'),
    ('nagios_certificados', 'caducidad de los certificados'),
    ('nagios_urls', 'URL de las aplicaciones'),
)


def por_que_no(m):
    """Por qué una máquina que no está retirada no puede ir a Nagios ('' si puede), como lo cuenta el LEEME.txt."""
    if m.estado == 'averiada':
        return 'averiada'
    if m.excluir_descubrimiento:
        return 'marcada como «Excluir del descubrimiento»'
    if not m.ip_principal_id:
        return 'sin IP principal'
    return '' if m.estado in ('activa', 'apagada') else m.get_estado_display().lower()


@dataclass(frozen=True)
class Eleccion:
    """Lo que no va: las pk de las máquinas, las aplicaciones (su URL) y los certificados quitados; los puertos, como
    (pk de la máquina, protocolo, número); y qué comprobaciones van."""
    sin_maquinas: frozenset = frozenset()
    sin_puertos: frozenset = frozenset()
    sin_urls: frozenset = frozenset()
    sin_certificados: frozenset = frozenset()
    puertos: bool = True
    snmp: bool = True
    certificados: bool = True
    urls: bool = True
    comprobaciones_fuera: tuple = field(default=())

    @classmethod
    def guardada(cls, ajustes=None):
        """La que está guardada: lo quitado, en una consulta (las cuatro tablas juntas), y las comprobaciones, de los
        Ajustes (que se leen si no se dan)."""
        from nucleo.models import (Ajustes, CertificadoFueraDeNagios, MaquinaFueraDeNagios, PuertoFueraDeNagios,
                                   UrlFueraDeNagios)
        texto, numero = CharField(), IntegerField()

        def filas(modelo, que, pk, protocolo=None, puerto=None):
            return modelo.objects.order_by().values_list(
                Value(que, output_field=texto), pk, protocolo or Value('', output_field=texto),
                puerto or Value(0, output_field=numero))

        juntas = filas(MaquinaFueraDeNagios, 'maquina', 'maquina_id').union(
            filas(PuertoFueraDeNagios, 'puerto', 'maquina_id', 'protocolo', 'puerto'),
            filas(UrlFueraDeNagios, 'url', 'aplicacion_id'),
            filas(CertificadoFueraDeNagios, 'certificado', 'certificado_id'), all=True)
        de = defaultdict(set)
        for que, pk, protocolo, puerto in juntas:
            de[que].add((pk, protocolo, puerto) if que == 'puerto' else pk)
        ajustes = ajustes if ajustes is not None else Ajustes.actuales()
        van = {campo: getattr(ajustes, campo) for campo, _ in COMPROBACIONES}
        return cls(sin_maquinas=frozenset(de['maquina']), sin_puertos=frozenset(de['puerto']),
                   sin_urls=frozenset(de['url']), sin_certificados=frozenset(de['certificado']),
                   puertos=van['nagios_puertos'], snmp=van['nagios_snmp'], certificados=van['nagios_certificados'],
                   urls=van['nagios_urls'],
                   comprobaciones_fuera=tuple(nombre for campo, nombre in COMPROBACIONES if not van[campo]))


# sin nada quitado: lo que exporta inventario.lee si no se le da otra
TODO = Eleccion()


def clave_de_puerto(protocolo, puerto):
    """El puerto como sale en la ventana y en la exportación: (protocolo, número). El DNS (53) es uno solo por TCP y
    por UDP: ('tcp', 53)."""
    return ('tcp', 53) if puerto == 53 else (protocolo, puerto)


def puertos_de(maquinas, clase_de):
    """Los puertos que irían a Nagios de cada máquina (las de la página de la ventana), como los exporta inventario.py:
    los que ha visto el escáner (nuevos o confirmados, en cualquiera de sus IPs; no en los puestos de usuario ni en los
    teléfonos; por UDP, solo DNS y NTP) y los de los despliegues de las aplicaciones que no están retiradas (por TCP;
    los que suelen ir por UDP, solo si el escáner los ve por TCP, o el NTP). El DNS, uno solo (clave_de_puerto), si se
    ve por TCP o la máquina tiene un nombre completo (si no, no va). {pk: [{'protocolo', 'puerto', 'etiqueta',
    'nombre', 'clave', 'apps'}]}, por protocolo y número. Dos consultas para todas. clase_de(m): la clase de la máquina
    (tablas.CLASES). Las máquinas, con su IP principal (select_related): el nombre completo sale de ella."""
    from .inventario import nombre_completo
    por_pk = {m.pk: m for m in maquinas}
    vistos, de_despliegue, tcp = defaultdict(dict), defaultdict(dict), defaultdict(set)
    for pk, protocolo, puerto, servicio in (
            PuertoAbierto.objects.filter(estado__in=('nuevo', 'confirmado'), ip__maquina__in=list(por_pk))
            .order_by().values_list('ip__maquina_id', 'protocolo', 'puerto', 'servicio')):
        if protocolo == 'tcp':
            tcp[pk].add(puerto)
        if not CLASES[clase_de(por_pk[pk])].puertos_del_escaner:
            continue
        if protocolo == 'udp' and puerto not in PUERTOS_UDP:
            continue
        vistos[pk].setdefault((protocolo, puerto), servicio)
    for pk, puerto, app in (Despliegue.objects.filter(maquina__in=list(por_pk), puerto__isnull=False)
                            .exclude(aplicacion__estado='retirada').order_by()
                            .values_list('maquina_id', 'puerto', 'aplicacion__nombre')):
        if puerto in SUELEN_SER_UDP and puerto not in tcp[pk]:
            if puerto not in PUERTOS_UDP:
                continue
            clave = ('udp', puerto)
        else:
            clave = ('tcp', puerto)
        de_despliegue[pk].setdefault(clave, set()).add(app)
    salida = {}
    for pk, m in por_pk.items():
        claves = {*vistos[pk], *de_despliegue[pk]}
        dns = {c for c in claves if c[1] == 53}
        claves -= dns
        if ('tcp', 53) in dns or (dns and nombre_completo(m)):
            claves.add(('tcp', 53))
        lista = []
        for protocolo, puerto in sorted(claves):
            if puerto == 53:
                nombre, etiqueta = 'DNS', '53/tcp y udp'
            elif protocolo == 'udp':
                nombre, etiqueta = PUERTOS_UDP[puerto][0], f'{puerto}/udp'
            else:
                nombre = (PUERTOS_TCP.get(puerto) or (vistos[pk].get((protocolo, puerto)) or 'TCP',))[0]
                etiqueta = f'{puerto}/tcp'
            fuentes = dns if puerto == 53 else {(protocolo, puerto)}
            apps = set().union(*(de_despliegue[pk].get(c, ()) for c in fuentes))
            lista.append({'protocolo': protocolo, 'puerto': puerto, 'etiqueta': etiqueta, 'nombre': nombre,
                          'clave': f'{protocolo}/{puerto}', 'apps': sorted(apps, key=str.lower)})
        salida[pk] = lista
    return salida


def url_visible(texto):
    """La URL de una aplicación como se enseña en la ventana: sin el usuario y la contraseña y sin lo que va detrás de
    «?» o «#» (tampoco van a Nagios). Si no se entiende, su principio hasta «@», «?» o «#»."""
    texto = (texto or '').strip()
    try:
        partes = urlsplit(texto if '://' in texto else f'//{texto}')
        host = partes.hostname or ''
        puerto = f':{partes.port}' if partes.port else ''
    except ValueError:
        return texto.split('?')[0].split('#')[0].rsplit('@', 1)[-1]
    host = f'[{host}]' if ':' in host else host
    esquema = f'{partes.scheme}://' if partes.scheme else ''
    return f'{esquema}{host}{puerto}{partes.path}'
