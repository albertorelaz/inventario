"""
Lo leído por SNMP de un equipo (lectura.Lectura), al inventario. aplica_lectura() lo hace con un equipo de red
(conexiones.equipos.es_de_red) o con uno que ya tiene puertos de red apuntados, en este orden:

1. conexiones.snmp.aplica_interfaces: sus puertos [auto] (descripción, estado, velocidad, modo y VLANs).
2. conexiones.snmp.aplica_vecinos: los vecinos LLDP/CDP → los enlaces. Van antes que la tabla de MACs: así
   un enlace nuevo entre dos switches ya cuenta como enlace al buscar los desconocidos, y su puerto no da avisos U.
3. conexiones.snmp.aplica_tabla_macs: la tabla de MACs → las MACs vistas (origen SNMP).
4. conexiones.snmp.desconocidos: las MACs sin máquina en un puerto con pocas → el aviso U.
5. escaner.cola.a_la_cola: los vecinos que no se reconocen y los desconocidos, a la cola de equipos descubiertos, con
   cada aviso U enlazado a su fila.
6. conexiones.snmp.aplica_tabla_arp: cada MAC de la tabla ARP (la de un router, un switch de capa 3 o un cortafuegos),
   en las MACs vistas del puerto del equipo por el que se ve (origen «Tabla ARP»): a qué puerto del cortafuegos está
   conectado cada equipo. Menos precisa que la tabla de MACs de un switch: no cuenta para «Conectada a» si un switch
   la ve en uno de sus puertos, ni como que el equipo responda.
7. aplica_arp: la tabla ARP, a la cola, como la ve el escáner: la IP que no estaba registrada se da de alta, con su
   aviso B (o A, si la MAC es de una máquina) que nombra al router.

A los vecinos y a la tabla de MACs se les pasan las interfaces leídas: lo leído lleva el ifIndex y el puerto guarda su
nombre. No va dentro de un pghistory.context: cada paso firma lo suyo («SNMP», con su motivo).

Lo leído por la API de un cortafuegos (escaner/api_panos.py) llega como una Lectura más (sin tabla de MACs, vecinos ni
software) y se guarda igual, con su Origen (API): firmado «API», con «Leído por la API en «…»», y su tabla ARP con la
fuente «API: tabla ARP». Un cortafuegos siempre cuenta como equipo de red (de_red=True).

En las demás máquinas (los servidores) no se apuntan puertos, MACs ni vecinos: solo su software instalado
(snmp/software.py: lo que casa con el catálogo escrito a mano o, si no, el del catálogo con su nombre y su versión, que
se da de alta si no está; lo automático que deja de verse se quita pasados los días de Ajustes).

Antes, en todas, los datos [auto] de la propia máquina (aplica_sistema, con maquinas.catalogo): el sistema
operativo del catálogo que casa con sysDescr (o con la versión; en los Fortinet y Palo Alto, el de su versión exacta,
«FortiOS 7.4.11», nunca el de su rama), el modelo del catálogo de su fabricante (ENTITY-MIB o, si no lo da, el de
fabricantes.py, como en los Fortinet), el nº de serie si sirve y, en las que no son de red, la memoria (hrMemorySize o
la del fabricante). El sistema operativo, el modelo y su fabricante que no casan con el catálogo se dan de alta en él,
si lo leído tiene su forma (catalogo.py: «FortiOS 7.4.11», «FortiGate 200F», «Fortinet»), firmados como la lectura;
lo que no la tiene («Unknown», un número, el nombre del equipo) no cambia lo que hay.
"""
from dataclasses import dataclass, field
from datetime import timedelta

import pghistory
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from nucleo.campos import normaliza_mac

from .lectura import MEMORIA_MAXIMA, entero

FUENTE_ARP = 'snmp_arp'                 # descubrimiento.models.FuenteDescubierto
AUTOR = 'SNMP'                          # así firma en el historial los datos [auto] de la máquina
REPETIR_AVISO = timedelta(days=7)       # como el escáner (escaner/motor.py)


@dataclass(frozen=True)
class Origen:
    """De dónde sale lo leído: quién firma en el historial, cómo se dice en su motivo («Leído por SNMP en «…»») y la
    fuente (descubrimiento.models.FuenteDescubierto) de lo que su tabla ARP manda a la cola."""
    autor: str
    por: str
    fuente_arp: str


SNMP = Origen(AUTOR, 'por SNMP', FUENTE_ARP)
API = Origen('API', 'por la API', 'api_arp')


@dataclass
class Resumen:
    """Lo que ha hecho aplica_lectura() con un equipo."""
    de_red: bool = False            # False: no es un equipo de red ni tiene puertos, y no se ha hecho nada
    puertos_nuevos: int = 0
    puertos_cambiados: int = 0
    macs_nuevas: int = 0
    macs_al_dia: int = 0
    enlaces_nuevos: int = 0
    enlaces_cambiados: int = 0
    cola_nuevos: int = 0
    cola_al_dia: int = 0
    ips_nuevas: int = 0             # las IPs de la tabla ARP que no estaban registradas y se han dado de alta
    avisos: list = field(default_factory=list)          # los escaner.Aviso creados (L, U, y A y B de la tabla ARP)
    no_apuntados: list = field(default_factory=list)    # [(ParaLaCola, por qué)]
    software: object = None         # software.Apuntado, en las máquinas que no son de red
    datos: list = field(default_factory=list)           # los datos [auto] de la máquina que han cambiado (sus nombres)
    altas: str = ''                 # lo dado de alta en los catálogos (catalogo.Altas.texto)
    notas: list = field(default_factory=list)           # lo leído que no se ha puesto y por qué (nº de serie de otra)
    macs_arp_nuevas: int = 0        # las MACs vistas de la tabla ARP (aplica_tabla_arp)
    macs_arp_al_dia: int = 0

    @property
    def programas(self):
        """Cuántos programas se han apuntado en la máquina (LecturaSNMP.software)."""
        return self.software.apuntados if self.software is not None else 0

    @property
    def puertos(self):
        return self.puertos_nuevos + self.puertos_cambiados

    @property
    def macs(self):
        return self.macs_nuevas + self.macs_al_dia

    @property
    def vecinos(self):
        return self.enlaces_nuevos + self.enlaces_cambiados

    @property
    def cola(self):
        return self.cola_nuevos + self.cola_al_dia

    def texto_datos(self):
        """'Cambia en la máquina: sistema operativo y modelo.', con lo dado de alta en los catálogos ('Nuevo en los
        catálogos: el modelo «FortiGate 200F».') y lo leído que no se ha puesto (notas). '' si no ha cambiado nada."""
        notas = ' '.join(self.notas)
        if not self.datos:
            return ' '.join(t for t in (self.altas, notas) if t)
        nombres = f'{", ".join(self.datos[:-1])} y {self.datos[-1]}' if len(self.datos) > 1 else self.datos[0]
        return ' '.join(t for t in (f'Cambia en la máquina: {nombres}.', self.altas, notas) if t)

    def texto(self):
        datos = f' {self.texto_datos()}' if self.texto_datos() else ''
        if not self.de_red:
            texto = 'No es un equipo de red: no se apuntan sus puertos, MACs ni vecinos.'
            if self.software is not None and self.software.texto():
                texto += f' {self.software.texto()}'
            return texto + datos
        partes = [f'{self.puertos_nuevos} puertos nuevos y {self.puertos_cambiados} cambiados',
                  f'{self.macs_nuevas} MACs vistas nuevas y {self.macs_al_dia} puestas al día',
                  f'{self.macs_arp_nuevas} MACs vistas por la tabla ARP nuevas y {self.macs_arp_al_dia} puestas al '
                  f'día',
                  f'{self.enlaces_nuevos} enlaces nuevos y {self.enlaces_cambiados} puestos al día',
                  f'{self.cola_nuevos} equipos nuevos en la cola de equipos descubiertos y {self.cola_al_dia} puestos '
                  f'al día', f'{self.ips_nuevas} IPs de la tabla ARP dadas de alta', f'{len(self.avisos)} avisos']
        if self.no_apuntados:
            partes.append(f'{len(self.no_apuntados)} sin apuntar en la cola')
        return ', '.join(partes) + '.' + datos


def es_para_apuntar(maquina):
    """Los puertos, las MACs vistas y los vecinos solo se apuntan en los equipos de red o en los que ya tienen
    puertos de red apuntados."""
    from conexiones.equipos import es_de_red
    return es_de_red(maquina) or maquina.puertos_red.exists()


def aplica_lectura(maquina, lectura, ahora=None, reglas=None, catalogos=None, origen=SNMP, de_red=None):
    """Lo leído de un equipo, al inventario (ver arriba). Devuelve un Resumen. reglas: con qué se apunta el software
    (software.Reglas: el catálogo escrito a mano y lo de Ajustes), unas para toda la ronda; sin ellas, se leen si hacen
    falta. catalogos: los de fabricantes y sistemas operativos (Catalogos), uno para toda la ronda. origen: SNMP o API.
    de_red: si es un equipo de red (None: es_para_apuntar)."""
    from conexiones import snmp

    from ..cola import a_la_cola
    from .catalogo import Altas
    ahora = ahora or timezone.now()
    resumen = Resumen()
    de_red = es_para_apuntar(maquina) if de_red is None else de_red
    catalogos = catalogos or Catalogos()
    altas = Altas(maquina, origen, catalogos)
    resumen.datos = aplica_sistema(maquina, lectura.sistema, ahora, de_red=de_red, catalogos=catalogos, origen=origen,
                                   altas=altas, notas=resumen.notas)
    resumen.altas = altas.texto()
    if not de_red:
        if lectura.software:
            from .software import apunta
            resumen.software = apunta(maquina, lectura.software, ahora, reglas)
        return resumen
    resumen.de_red = True
    puertos = snmp.aplica_interfaces(maquina, lectura.interfaces, ahora, autor=origen.autor, por=origen.por)
    vecinos = snmp.aplica_vecinos(maquina, lectura.vecinos, ahora, interfaces=lectura.interfaces)
    macs = snmp.aplica_tabla_macs(maquina, lectura.macs, ahora, interfaces=lectura.interfaces)
    desconocidos = snmp.desconocidos(maquina, ahora)
    nuevos, al_dia, no_apuntados = a_la_cola(vecinos.cola + desconocidos.cola, desconocidos.avisos)
    resumen.puertos_nuevos = puertos.puertos + vecinos.puertos + macs.puertos
    resumen.puertos_cambiados = puertos.cambiados
    resumen.macs_nuevas, resumen.macs_al_dia = macs.creados, macs.cambiados
    resumen.enlaces_nuevos, resumen.enlaces_cambiados = vecinos.creados, vecinos.cambiados
    resumen.cola_nuevos, resumen.cola_al_dia, resumen.no_apuntados = nuevos, al_dia, no_apuntados
    resumen.avisos = vecinos.avisos + desconocidos.avisos
    propias = [d.ip for d in lectura.direcciones]
    en_puertos = snmp.aplica_tabla_arp(maquina, lectura.arp, ahora, interfaces=lectura.interfaces, propias=propias,
                                       autor=origen.autor)
    resumen.macs_arp_nuevas, resumen.macs_arp_al_dia = en_puertos.creados, en_puertos.cambiados
    arp = aplica_arp(maquina, lectura.arp, ahora, propias=propias, fuente=origen.fuente_arp)
    resumen.cola_nuevos += arp.cola_nuevos
    resumen.cola_al_dia += arp.cola_al_dia
    resumen.ips_nuevas = len(arp.ips)
    resumen.avisos += arp.avisos
    resumen.no_apuntados += arp.no_apuntados
    return resumen


# ---------------------------------------------------------------------------------------------------- la máquina
class Catalogos:
    """Los catálogos con los que se casa lo leído del sistema (maquinas.catalogo): cada uno se lee la primera vez que
    hace falta y vale para toda la ronda (los modelos, una consulta por fabricante y, si hace falta buscar en los de
    todos, una más)."""

    def __init__(self):
        self._fabricantes = self._sistemas = self._todos = None
        self._modelos = {}

    def sistemas(self):
        if self._sistemas is None:
            from maquinas.catalogo import Sistemas
            self._sistemas = Sistemas()
        return self._sistemas

    def fabricantes(self):
        if self._fabricantes is None:
            from maquinas.catalogo import Fabricantes
            self._fabricantes = Fabricantes()
        return self._fabricantes

    def modelos(self, fabricante):
        """{nombre o part number sin mayúsculas, signos ni espacios: Modelo} de ese fabricante."""
        if fabricante.pk not in self._modelos:
            from maquinas.models import Modelo
            por_texto = {}
            for m in Modelo.objects.filter(fabricante=fabricante).order_by('pk'):
                for texto in (m.part_number, m.nombre):         # el nombre gana si choca con un part number
                    if _clave_modelo(texto):
                        por_texto[_clave_modelo(texto)] = m
            self._modelos[fabricante.pk] = por_texto
        return self._modelos[fabricante.pk]

    def de_cualquiera(self, claves):
        """Los modelos de cualquier fabricante con uno de esos nombres o part numbers (claves: como las de modelos()),
        del más antiguo al más nuevo y sin repetir: para lo leído con un fabricante que no es el del modelo en el
        catálogo («HP», el número de empresa de un ArubaOS-Switch, que puede ser «HP Inc.», para el J9775A de un modelo
        de «Hewlett Packard Enterprise»). Todos los modelos, en una consulta la primera vez."""
        if self._todos is None:
            from maquinas.models import Modelo
            self._todos = {}
            for m in Modelo.objects.select_related('fabricante').order_by('pk'):
                for texto in (m.part_number, m.nombre):
                    if _clave_modelo(texto):
                        self._todos.setdefault(_clave_modelo(texto), {})[m.pk] = m
        vistos = {}
        for clave in claves:
            vistos.update(self._todos.get(clave, {}))
        return sorted(vistos.values(), key=lambda m: m.pk)

    def anade_modelo(self, fabricante, modelo):
        """Uno recién dado de alta (catalogo.Altas.modelo), sin volver a leer el catálogo: con su nombre, entre los de
        su fabricante y, si ya se han leído, entre los de todos."""
        clave = _clave_modelo(modelo.nombre)
        self.modelos(fabricante)[clave] = modelo
        if self._todos is not None:
            self._todos.setdefault(clave, {})[modelo.pk] = modelo


def _clave_modelo(texto):
    from maquinas.catalogo import normaliza
    return normaliza(texto).replace(' ', '')


def sistema_de(sistema, catalogos, altas=None):
    """El SistemaOperativo del catálogo de lo leído:
    - de los de fabricantes.py con su versión exacta (FortiOS, FortiWeb y PAN-OS: fabricantes.version_exacta), el de
      esa versión, escrita como sea («FortiOS v7.4.11», «PANOS 10.2.4»: catalogo.de_la_version) o, con altas
      (catalogo.Altas), dado de alta («FortiOS 7.4.11», con el fin de soporte de su rama); nunca el de su rama
      («FortiOS 7.4») ni otro por el que empiece lo leído: lo que quiere el catálogo es la versión que lleva cada uno;
    - de los de fabricantes.py con una versión entera con algo pegado que no se reconoce («10.2.4-h3.1»:
      fabricantes.version_sin_reconocer), el de su rama, escrita como sea o, con altas, dada de alta; nunca el de otra
      versión por la que empiece lo leído («PAN-OS 10.2.4», que es otra versión);
    - de los demás, el que casa con sysDescr o, si no, con la versión (sola, detrás del fabricante o, en los de
      fabricantes.py, detrás del nombre de su sistema: «FortiOS 7.2» de un Fortinet que no dice su versión entera,
      «Junos 18.4R4» de un switch). Si no casa con ninguno, con altas, en un Fortinet o un Palo Alto, el de su rama
      dado de alta («FortiOS 7.2»), si lo leído dice cuál es; de un switch, ninguno (fabricantes.sistema_nuevo).
    Si no, None: la máquina se queda con el que tiene."""
    from maquinas.catalogo import sistema_operativo

    from .catalogo import de_la_rama, de_la_version
    from .fabricantes import (familia_del_sistema, sistema_nuevo, textos_del_sistema, version_exacta,
                              version_sin_reconocer)
    exacta = version_exacta(sistema)
    if exacta is not None:
        if altas is not None:
            return altas.sistema(sistema)
        return de_la_version(catalogos.sistemas(), familia_del_sistema(sistema).sistema, exacta[1])
    if version_sin_reconocer(sistema):
        if altas is not None:
            return altas.sistema(sistema)
        nombre, rama = sistema_nuevo(sistema)
        return (catalogos.sistemas().busca(nombre, exacto=True)
                or de_la_rama(catalogos.sistemas(), familia_del_sistema(sistema).sistema, rama))
    version = (sistema.version or '').strip()
    textos = [sistema.descripcion, version, f'{sistema.fabricante} {version}' if version else '',
              *textos_del_sistema(sistema)]
    for texto in dict.fromkeys(t.strip() for t in textos if t and t.strip()):
        encontrado = sistema_operativo(texto, catalogo=catalogos.sistemas())
        if encontrado is not None:
            return encontrado
    return altas.sistema(sistema) if altas is not None else None


def modelo_de(sistema, catalogos, altas=None):
    """El Modelo del catálogo de lo leído: el del fabricante que casa con su texto (por sus «Textos que lo
    identifican») con ese nombre o part number, sin mayúsculas, signos ni espacios; si no, con uno de los otros nombres
    del mismo modelo (fabricantes.otros_nombres: «FGT_200F» también es «FortiGate 200F» y «FG-200F»); si no, en un
    Fortinet o un Palo Alto, el único de ese fabricante que lleva su código como palabra entera
    (catalogo.del_mismo_codigo: «61F», «FortiGate 61F (FG-61F)», «Palo Alto PA-3220»; si son varios, no se sabe cuál
    es: ninguno, y con altas se dice). Con altas (catalogo.Altas), el fabricante es también el único que se le parece
    («Cisco Systems» para lo leído «Cisco»: Altas.busca_fabricante). Si ese fabricante no lo tiene (o no se sabe cuál
    es), el único modelo del catálogo de cualquier fabricante con ese nombre o part number, si lo leído tiene la forma
    de un modelo (Catalogos.de_cualquiera: el J9775A de un ArubaOS-Switch, que dice «HP», es el «Aruba 2530-48G» de
    «Hewlett Packard Enterprise» con ese part number, aunque «HP» sea «HP Inc.»; si son varios, no se sabe cuál es:
    ninguno, y con altas se dice). Si no hay ninguno, con altas, el dado de alta con ese fabricante (o con el suyo,
    dado de alta también), si lo leído tiene la forma de un modelo; si no, None."""
    from maquinas.catalogo import fabricante

    from .catalogo import del_mismo_codigo
    from .fabricantes import fabricante_nuevo, modelo_nuevo, otros_nombres
    claves = [c for c in dict.fromkeys(_clave_modelo(t) for t in (sistema.modelo, *otros_nombres(sistema))) if c]
    if not claves:
        return None
    suyo = (fabricante(sistema.fabricante, catalogo=catalogos.fabricantes()) if (sistema.fabricante or '').strip()
            else None)
    if suyo is None and altas is not None:
        # sin apuntar la duda si se parece a varios: si el modelo está en el catálogo, no hace falta (Altas.modelo la
        # apunta si hay que darlo de alta)
        suyo = altas.busca_fabricante(fabricante_nuevo(sistema), apunta=False)
    if suyo is not None:
        modelos = catalogos.modelos(suyo)
        encontrado = next((modelos[c] for c in claves if c in modelos), None)
        if encontrado is not None:
            return encontrado
        parecidos = del_mismo_codigo(sistema, modelos)
        if len(parecidos) == 1:
            return parecidos[0]
        if parecidos:
            if altas is not None:
                altas.duda_de_modelo(sistema, parecidos)
            return None
    de_otros = catalogos.de_cualquiera(claves) if modelo_nuevo(sistema) else []
    if len(de_otros) == 1:
        return de_otros[0]
    if de_otros:
        if altas is not None:
            altas.duda_de_fabricantes(sistema, de_otros)
        return None
    return altas.modelo(sistema, suyo, claves) if altas is not None else None


def _leidos(maquina, sistema, de_red, catalogos, altas, notas=None):
    """{campo: (valor, lo que es)} de lo leído para los datos [auto] de la máquina, sin mirar lo que tiene: el
    sistema operativo y el modelo (su pk y el objeto), el nº de serie (si no es el de otro equipo físico: entonces no
    se pone, y se dice en notas) y, en las que no son de red, la memoria."""
    from maquinas.catalogo import serie_util
    datos = {}
    so = sistema_de(sistema, catalogos, altas)
    if so is not None:
        datos['sistema_operativo_id'] = (so.pk, so)
    modelo = modelo_de(sistema, catalogos, altas)
    if modelo is not None:
        datos['modelo_id'] = (modelo.pk, modelo)
    serie = serie_util(sistema.num_serie)[:100].strip()
    # solo si cambia: el que ya tiene no puede ser el de otra (la base no lo deja)
    otra = _con_la_serie(maquina, serie) if serie and serie != maquina.num_serie else None
    if otra is not None:
        if notas is not None:
            notas.append(f'El nº de serie leído, «{serie}», es el de la máquina «{otra}»: no se pone (no se puede '
                         'repetir entre los equipos físicos).')
    elif serie:
        datos['num_serie'] = (serie, serie)
    memoria = entero(sistema.memoria_kb, 1024, MEMORIA_MAXIMA)        # lo que no es un número, nada
    if not de_red and memoria:
        datos['memoria_mb'] = (memoria // 1024, f'{memoria // 1024} MB')
    return datos


def _con_la_serie(maquina, serie):
    """El otro equipo físico que ya tiene ese nº de serie, sin mirar mayúsculas (la base no deja repetirlo), o None.
    En una virtual se puede repetir: None."""
    from maquinas.models import Maquina, TipoMaquina
    if maquina.tipo == TipoMaquina.VIRTUAL:
        return None
    return (Maquina.objects.exclude(tipo=TipoMaquina.VIRTUAL).filter(num_serie__iexact=serie).exclude(pk=maquina.pk)
            .order_by('pk').first())


def datos_de_la_maquina(maquina, sistema, de_red, catalogos=None, altas=None, notas=None):
    """{campo: valor} de los datos [auto] de la máquina que lo leído cambia: solo lo que no está vacío y es distinto.
    altas: un catalogo.Altas, para dar de alta lo que no casa con los catálogos (sin él, no se da de alta nada).
    notas: una lista, donde se dice lo leído que no se pone (_leidos)."""
    catalogos = catalogos or Catalogos()
    return {campo: valor for campo, (valor, _) in _leidos(maquina, sistema, de_red, catalogos, altas, notas).items()
            if getattr(maquina, campo) != valor}


def simula_sistema(maquina, sistema, de_red=False, origen=None, catalogos=None):
    """
    Lo que haría aplica_sistema con lo leído, sin guardar nada (manage.py lee_snmp --simular): antes de la primera
    ronda, qué se daría de alta en los catálogos y qué cambiaría en cada máquina, también lo escrito a mano (que lo
    leído pisa). 'Si se guardara, cambiaría en la máquina: sistema operativo («FortiOS 7.4» → «FortiOS 7.4.11») y
    modelo (vacío → «Fortinet FortiGate 200F»). Se daría de alta en los catálogos: el sistema operativo «FortiOS 7.4.11»
    (con el fin de soporte de «FortiOS 7.4», 31/03/2028).' ('' si no cambiaría nada).

    Lo hace de verdad dentro de una transacción que se deshace (no queda nada, ni en el historial). Lo que daría de
    alta entra en catalogos, como en una ronda: el siguiente equipo de la simulación lo encuentra y no lo repite.
    """
    from maquinas.models import Maquina

    from .catalogo import Altas
    catalogos = catalogos or Catalogos()
    with transaction.atomic():
        altas = Altas(maquina, origen or SNMP, catalogos)
        partes, notas = [], []
        for campo, (valor, nuevo) in _leidos(maquina, sistema, de_red, catalogos, altas, notas).items():
            if getattr(maquina, campo) == valor:
                continue
            nombre = campo.removesuffix('_id')
            antes = getattr(maquina, nombre)
            if antes not in (None, '') and campo == 'memoria_mb':
                antes = f'{antes} MB'
            antes = f'«{antes}»' if antes not in (None, '') else 'vacío'
            partes.append(f'{Maquina._meta.get_field(nombre).verbose_name} ({antes} → «{nuevo}»)')
        nuevos = altas.texto(simulado=True)
        transaction.set_rollback(True)
    cambia = (f'Si se guardara, cambiaría en la máquina: {", ".join(partes[:-1])} y {partes[-1]}.' if len(partes) > 1
              else f'Si se guardara, cambiaría en la máquina: {partes[0]}.' if partes else '')
    return ' '.join(t for t in (cambia, nuevos, *notas) if t)


def aplica_sistema(maquina, sistema, ahora=None, de_red=False, catalogos=None, origen=SNMP, altas=None, notas=None):
    """Los datos [auto] de la máquina, con lo leído de su sistema: se pisan cuando lo leído no está vacío y es
    distinto, con su historial («SNMP», «Leído por SNMP en «equipo»»; por la API, «API», «Leído por la API en
    «equipo»») solo si algo cambia. Lo que no casa con los catálogos se da de alta en ellos (catalogo.Altas: el de
    altas, si se da, que apunta lo dado de alta). notas: una lista, donde se dice lo leído que no se pone (el nº de
    serie de otro equipo físico). Devuelve los nombres de lo que ha cambiado."""
    from maquinas.models import Maquina

    from .catalogo import Altas
    catalogos = catalogos or Catalogos()
    altas = altas if altas is not None else Altas(maquina, origen, catalogos)
    cambios = datos_de_la_maquina(maquina, sistema, de_red, catalogos, altas, notas)
    if not cambios:
        return []
    ahora = ahora or timezone.now()
    with pghistory.context(usuario=origen.autor, motivo=f'Leído {origen.por} en «{maquina}»'[:500]):
        Maquina.objects.filter(pk=maquina.pk).update(**cambios, modificado=ahora)
    for campo, valor in cambios.items():
        setattr(maquina, campo, valor)
    return [Maquina._meta.get_field(campo.removesuffix('_id')).verbose_name for campo in cambios]


# ---------------------------------------------------------------------------------------------------- la tabla ARP
@dataclass
class ResultadoArp:
    """Lo que ha hecho aplica_arp() con la tabla ARP de un equipo."""
    entradas: int = 0
    conocidas: int = 0              # su MAC es de una máquina y su IP ya está registrada: nada
    no_cuentan: int = 0             # MAC aleatoria, de multidifusión o que no es una MAC, o la IP no vale
    propias: int = 0                # las direcciones del propio equipo
    repetidas: int = 0              # la misma MAC desconocida en otra IP (proxy ARP): solo cuenta una
    cola_nuevos: int = 0
    cola_al_dia: int = 0
    ips: list = field(default_factory=list)             # las DireccionIP dadas de alta (en Revisar o, Asignada)
    avisos: list = field(default_factory=list)          # los escaner.Aviso A y B creados
    no_apuntados: list = field(default_factory=list)    # [(EntradaArp, por qué)]


def _entradas(entradas, propias, r):
    """Las entradas que cuentan, una por IP: (ip en texto, MAC normalizada, la entrada)."""
    import ipaddress

    from descubrimiento.apuntar import cuenta
    propias = {str(p) for p in propias}
    vistas, salida = set(), []
    for e in entradas:
        r.entradas += 1
        try:
            ip = ipaddress.IPv4Address(str(e.ip).strip())
            mac = normaliza_mac(e.mac)
        except (ValueError, TypeError):
            r.no_cuentan += 1
            continue
        if str(ip) in propias:
            r.propias += 1
            continue
        if not cuenta(mac) or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
            r.no_cuentan += 1
            continue
        if ip in vistas:
            continue
        vistas.add(ip)
        salida.append((ip, mac, e))
    return salida


def _texto_aviso(router, ip, mac, dueno, ip_nueva):
    """El aviso de una IP de la tabla ARP que se ha dado de alta: el mismo que daría el escáner, con el router."""
    from ..sondas import bonita
    if dueno is None:
        return 'B', (f'Aparece {ip} ({bonita(mac)}) en la tabla ARP de «{router}» y no estaba registrada. Dada de alta '
                     f'en Revisar.')
    donde = f'Asignada, en {dueno}' if ip_nueva.maquina_id else 'Revisar'
    return 'A', (f'La MAC {bonita(mac)} de {dueno} aparece en {ip}, en la tabla ARP de «{router}», que no estaba '
                 f'registrada. Dada de alta en {donde}.')


def aplica_arp(router, entradas, ahora=None, propias=(), fuente=FUENTE_ARP):
    """
    La tabla ARP de un equipo (lectura.EntradaArp: ip, mac), a la cola de equipos descubiertos, en la tabla global
    (fuente: «SNMP: tabla ARP» o, la de la API de un cortafuegos, «API: tabla ARP»):
    - Las entradas cuya MAC es de una máquina y cuya IP ya está registrada se saltan de una vez, con dos consultas (la
      mayoría, en un router que lleva tiempo leyéndose). También, con cuatro más, las de la MAC de una máquina con una
      IP que no se da de alta (un rango DHCP...: _no_se_dan_de_alta), las direcciones del propio equipo (propias) y las
      que no identifican a un equipo (MACs aleatorias, de multidifusión...).
    - Las demás pasan por descubrimiento.apuntar.apunta (con su fuente, visto por el router): la IP que no
      estaba registrada se da de alta como lo hace el escáner y lleva el mismo aviso que daría el escáner,
      con el router en el texto: B si la MAC no es de nadie, enlazado a su fila; A si es de una máquina (sin fila: ya
      está en el inventario). No se repite en 7 días.
    - Las que ya tienen su fila pendiente o ignorada con esa MAC y esa IP (o, en un rango DHCP, sin IP) solo ponen al
      día su última vez visto, en bloque. Una MAC que no es de nadie cuenta una vez (si responde por varias IPs, un
      proxy ARP: la de su fila, o la primera).
    Una entrada ARP no cuenta como que el equipo responda: no cambia la última respuesta de ninguna IP (la que se da
    de alta se queda sin ella) ni el Visto por última vez de ninguna máquina. Devuelve un ResultadoArp.
    """
    from maquinas.models import MAC
    from red.models import DireccionIP

    ahora = ahora or timezone.now()
    r = ResultadoArp()
    filas = _entradas(entradas, propias, r)
    if not filas:
        return r
    duenos = {normaliza_mac(m): nombre for m, nombre in MAC.objects.filter(
        direccion__in=sorted({mac for _, mac, _ in filas}), maquina__isnull=False).values_list('direccion',
                                                                                              'maquina__nombre')}
    registradas = {str(d.ip): pk for pk, d in DireccionIP.objects.filter(
        vrf__isnull=True, direccion__en_alguna_red=[f'{ip}/32' for ip, _, _ in filas]).values_list('pk', 'direccion')}
    sin_alta = _no_se_dan_de_alta([(ip, mac) for ip, mac, _ in filas if mac in duenos and str(ip) not in registradas])
    resto = []
    for ip, mac, e in filas:
        if mac in duenos and (str(ip) in registradas or ip in sin_alta):
            r.conocidas += 1
        else:
            resto.append((ip, mac, e))
    if resto:
        _a_la_cola(router, resto, duenos, registradas, ahora, r, fuente)
    return r


def _no_se_dan_de_alta(pares):
    """De esos (ip, mac), con la MAC de una máquina y la IP sin registrar, las IPs con las que apunta() no haría nada:
    no la daría de alta (de un rango DHCP, la de red o la de difusión de su segmento, o en ningún segmento, como
    descubrimiento.apuntar.no_se_registra) y su MAC no tiene fila en la cola. Un router con cientos de clientes DHCP
    que ya están en el inventario las tiene todas así: se saltan de una vez, con cuatro consultas, como hace el
    escáner con las suyas."""
    if not pares:
        return set()
    from descubrimiento.models import EquipoDescubierto
    from red.models import Segmento
    from red.ocupacion import marca_contenedores

    from ..altas import rangos_dhcp, se_registra

    con_fila = {normaliza_mac(m) for m in EquipoDescubierto.objects.filter(
        mac__in=sorted({mac for _, mac in pares})).values_list('mac', flat=True)}
    segmentos = sorted((s for s in marca_contenedores(list(Segmento.objects.filter(vrf__isnull=True)))
                        if s.red is not None and s.red.version == 4),
                       key=lambda s: -s.red.prefixlen)
    dhcp = rangos_dhcp(None)
    salida = set()
    for ip, mac in pares:
        if mac in con_fila:
            continue
        # el más pequeño que la contiene y no agrupa a otros (como apuntar._segmento)
        segmento = next((s for s in segmentos if ip in s.red and not s.es_contenedor), None)
        if segmento is None or not se_registra(ip, segmento, dhcp):
            salida.add(ip)
    return salida


def _a_la_cola(router, resto, duenos, registradas, ahora, r, fuente):
    from descubrimiento.apuntar import apunta
    from descubrimiento.models import EquipoDescubierto, EstadoDescubierto

    from ..altas import en_dhcp, rangos_dhcp
    from ..cola import _firmado
    from ..models import Aviso

    filas = {str(f['mac']): f for f in EquipoDescubierto.objects.filter(
        mac__in=sorted({mac for _, mac, _ in resto if mac not in duenos})).values('pk', 'mac', 'ip_id', 'estado')}
    dhcp = rangos_dhcp(None)
    se_ponen = (EstadoDescubierto.PENDIENTE, EstadoDescubierto.IGNORADO)

    # una vez cada MAC que no es de nadie: la IP de su fila, si está, o la primera
    por_mac = {}
    for ip, mac, e in resto:
        if mac in duenos:
            continue
        fila, otra = filas.get(mac), por_mac.get(mac)
        suya = fila is not None and fila['ip_id'] is not None and registradas.get(str(ip)) == fila['ip_id']
        if otra is None or (suya and not otra[3]):
            por_mac[mac] = (ip, mac, e, suya)
    al_dia, nuevas = set(), []
    for ip, mac, e in resto:
        if mac not in duenos:
            if por_mac[mac][0] != ip:
                r.repetidas += 1
                continue
            fila = filas.get(mac)
            if fila is not None and fila['estado'] in se_ponen and (
                    (fila['ip_id'] is not None and registradas.get(str(ip)) == fila['ip_id'])
                    or (fila['ip_id'] is None and str(ip) not in registradas and en_dhcp(ip, dhcp))):
                al_dia.add(fila['pk'])
                continue
        try:
            with transaction.atomic(), _firmado():
                apunte = apunta(fuente=fuente, ip=str(ip), mac=mac, visto_por=router, ahora=ahora)
        except Exception as error:  # noqa: BLE001  una que falla no para a las demás
            r.no_apuntados.append((e, f'No se ha podido apuntar: {error}'))
            continue
        if apunte.equipo is not None:
            if apunte.nuevo:
                r.cola_nuevos += 1
            else:
                r.cola_al_dia += 1
        elif apunte.ip is None and mac not in duenos:
            r.no_apuntados.append((e, apunte.texto))
        if apunte.ip is not None:
            r.ips.append(apunte.ip)
            nuevas.append((ip, mac, apunte))
    if al_dia:
        # como el escáner: lo que no cuenta como cambio en el historial, sin save() fila a fila
        r.cola_al_dia += EquipoDescubierto.objects.filter(pk__in=al_dia, ultima_vez__lte=ahora).update(
            ultima_vez=ahora, fuente=fuente, visto_por=router)
    if not nuevas:
        return
    previos = {(t, str(i), normaliza_mac(m) if m else None) for t, i, m in Aviso.objects.filter(
        Q(revisado__isnull=True) | Q(creado__gte=ahora - REPETIR_AVISO), tipo__in=('A', 'B'),
        ip__in=[str(ip) for ip, _, _ in nuevas]).values_list('tipo', 'ip', 'mac')}
    avisos = []
    for ip, mac, apunte in nuevas:
        tipo, texto = _texto_aviso(router, ip, mac, duenos.get(mac), apunte.ip)
        if (tipo, str(ip), mac) in previos:
            continue
        previos.add((tipo, str(ip), mac))
        avisos.append(Aviso(tipo=tipo, ip=str(ip), mac=mac, texto=texto, creado=ahora,
                            equipo_descubierto=apunte.equipo if tipo == 'B' else None))
    r.avisos = Aviso.objects.bulk_create(avisos)
