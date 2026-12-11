"""
El software instalado que da el SNMP (HOST-RESOURCES-MIB, hrSWInstalledTable: lectura.SoftwareLeido), al software
instalado de la máquina y, si hace falta, al catálogo de software.

Cada programa leído (sin repetir, sin los de «Programas que no se apuntan» de Ajustes y, como mucho, TOPE_SOFTWARE):
1. si casa con uno del catálogo escrito a mano (casa(): sin mayúsculas, tildes ni signos, con los puntos como
   separadores; las palabras de su nombre empiezan el texto y las de su versión vienen después), ese;
2. si no, el del catálogo con su nombre y su versión tal cual (nombre_y_version(): de un paquete de Debian o de RPM,
   o la versión al final del texto), sin mirar mayúsculas;
3. si no está, se da de alta en el catálogo con ese nombre y esa versión (Software.automatico).

planifica() dice lo que se haría (dos consultas, sin escribir: lo usan lee_snmp --simular y manage.py snmp
--software); aplica_plan() lo hace, en una transacción, firmado «SNMP» con el motivo de cada paso:
- lo que no estaba en la máquina, con origen Automático, desde hoy y su «Última vez visto»;
- lo automático que ya estaba, solo su «Última vez visto», en bloque y fuera del historial;
- lo apuntado a mano o importado no se toca;
- con la tabla leída entera (Plan.buena), se quita lo automático que no se ve desde hace más de los días de Ajustes,
  lo que está en «Programas que no se apuntan» y lo que ahora casa con uno escrito a mano. Una máquina que no
  responde no llega aquí: no se quita nada.
Al acabar cada ronda, quita_huerfanos() quita del catálogo lo que dio de alta la lectura y ya no está en ninguna
máquina ni tiene nada de una persona (licencia, fabricante, fin de soporte, comentarios, campos, etiquetas, notas ni
despliegues).
"""
import re
import unicodedata
from collections import namedtuple
from dataclasses import dataclass, field
from datetime import timedelta

from django.utils import timezone

LARGO_LEIDO = 255           # lo que se mira de cada texto leído
LARGO_NOMBRE, LARGO_VERSION = 100, 50     # los de Software.nombre y Software.version
TOPE_SOFTWARE = 5000        # programas por lectura; con más, no se quita nada
DIAS_SIN_VER = 7            # el de Ajustes.dias_software_sin_ver, para Reglas() sin Ajustes
MAX_LINEAS, LARGO_LINEA = 200, 100        # «Programas que no se apuntan»
LOTE = 1000                 # filas por INSERT
MEMORIA = 50000             # lo que recuerda Reglas de una ronda (nombres saltados, textos casados)
# un paquete de Debian como lo da su agente: nombre_versión_arquitectura («openssh-server_1:9.2p1-2+deb12u3_amd64»)
ARQ_DEB = ('amd64', 'i386', 'arm64', 'armhf', 'armel', 'all', 'ppc64el', 's390x', 'riscv64', 'mips64el', 'loong64')
DEB = re.compile(r'([a-z0-9][a-z0-9+.-]+)_(\d[A-Za-z0-9.+~:-]*)_(?:' + '|'.join(ARQ_DEB) + r')', re.ASCII)
# uno de RPM: nombre-versión-release y, si la lleva, su arquitectura («kernel-core-5.14.0-362.8.1.el9_3.x86_64»)
ARQ_RPM = re.compile(r'\.(?:x86_64|i686|i586|i386|noarch|aarch64|ppc64le|ppc64|s390x|armv7hl|riscv64)$', re.ASCII)
VERSION_RPM = re.compile(r'\d[A-Za-z0-9.+~^]*', re.ASCII)       # sin «_»: «postgresql-17_17.2-1» no es de RPM
RELEASE_RPM = re.compile(r'\d[A-Za-z0-9.+~^_]*', re.ASCII)      # «el9_3» sí
# lo demás (Windows, lo escrito a mano): la versión al final, con algún punto («7.0.11», «v2.4», «- 14.38.33130»)
FINAL = re.compile(r'(.*?\S)(?:\s+-\s+|\s+)[vV]?(\d+(?:\.\d+)+)', re.ASCII)
LETRA = re.compile(r'[^\W\d_]')     # una letra (con tildes): Unicode, sin re.ASCII
COMODINES = re.compile(r'\*+')


# ---------------------------------------------------------------------------------------------------- lo leído
def _limpio(texto):
    """El texto leído, para compararlo y guardarlo: como mucho LARGO_LEIDO caracteres, los de control como espacios,
    sin los demás que no se ven (de formato, de uso privado, sin asignar: U+202E, U+200B...) y con los espacios
    juntos."""
    texto = str(texto or '')[:LARGO_LEIDO]
    if not texto.isprintable():
        texto = ''.join(' ' if unicodedata.category(c) == 'Cc' else c for c in texto
                        if not unicodedata.category(c).startswith('C') or unicodedata.category(c) == 'Cc')
    return ' '.join(texto.split())


def _partido(t):
    """(nombre, versión) de un texto ya limpio (_limpio), o None si no tiene ni una letra ni una cifra."""
    if not any(c.isalnum() for c in t):
        return None
    m = DEB.fullmatch(t)
    if m:
        nombre, version = m.group(1), m.group(2)
    elif ' ' not in t:
        partes = ARQ_RPM.sub('', t).rsplit('-', 2)
        if len(partes) == 3 and partes[0] and VERSION_RPM.fullmatch(partes[1]) and RELEASE_RPM.fullmatch(partes[2]):
            nombre, version = partes[0], f'{partes[1]}-{partes[2]}'
        else:
            nombre, version = t, ''
    else:
        m = FINAL.fullmatch(t)
        if m and LETRA.search(m.group(1)):
            nombre, version = m.group(1), m.group(2)
        else:
            nombre, version = t, ''
    if len(nombre) > LARGO_NOMBRE or len(version) > LARGO_VERSION:
        nombre, version = t[:LARGO_NOMBRE].rstrip(), ''
    return nombre, version


def nombre_y_version(texto):
    """
    (nombre, versión) de un programa leído, o None si no tiene ni una letra ni una cifra («---»):
    - un paquete de Debian («tomcat9_9.0.70-2_all»): su nombre y su versión, sin la arquitectura;
    - uno de RPM («openssh-server-8.7p1-38.el9.x86_64»): su nombre y su versión con su release, sin la arquitectura;
    - lo demás, la versión que va al final con algún punto («Apache Tomcat 7.0.11», «Herramientas v2.4», «… -
      14.38.33130»), si delante hay alguna letra; si no («PostgreSQL 16», «7-Zip 23.01 (x64)», «2015 1.0»), el
      texto entero es el nombre, sin versión.
    Lo que no cabe (un nombre de más de 100 caracteres o una versión de más de 50) va entero en el nombre, cortado a
    100. El texto se limpia antes (_limpio): un texto cortado por el agente se queda entero como nombre.
    """
    return _partido(_limpio(texto))


# ---------------------------------------------------------------------------------------------------- Ajustes
def lineas_que_no_se_apuntan(texto, estricto=True):
    """Las líneas de «Programas que no se apuntan» de Ajustes, limpias (_limpio, con los «**» como uno), sin las
    vacías y sin repetir (sin mirar mayúsculas). estricto (al guardar Ajustes): ValueError con lo que no vale (una
    línea de más de LARGO_LINEA caracteres, una que solo es «*», más de MAX_LINEAS); si no (al leer), se saltan."""
    salida, vistas = [], set()
    for n, bruta in enumerate(str(texto or '').splitlines(), 1):
        linea = COMODINES.sub('*', _limpio(bruta))
        if not linea:
            continue
        if len(linea) > LARGO_LINEA:
            if estricto:
                raise ValueError(f'La línea {n} pasa de {LARGO_LINEA} caracteres.')
            continue
        if not linea.replace('*', '').strip():
            if estricto:
                raise ValueError(f'La línea {n} es solo «*»: no se apuntaría ningún programa.')
            continue
        if linea.lower() in vistas:
            continue
        vistas.add(linea.lower())
        salida.append(linea)
    if len(salida) > MAX_LINEAS:
        if estricto:
            raise ValueError(f'Como mucho {MAX_LINEAS} líneas (hay {len(salida)}).')
        salida = salida[:MAX_LINEAS]
    return salida


def _comodin(partes, texto):
    """¿Casa el texto con una línea con varios «*» (partida por ellos: con '' al principio o al final si empieza o
    acaba en «*»)? Su principio y su final, sin pisarse, y lo de en medio en orden, sin expresiones regulares."""
    if not texto.startswith(partes[0]):
        return False
    desde, final = len(partes[0]), partes[-1]
    if len(texto) - desde < len(final) or not texto.endswith(final):
        return False
    hasta = len(texto) - len(final)
    for trozo in partes[1:-1]:
        i = texto.find(trozo, desde, hasta)
        if i < 0:
            return False
        desde = i + len(trozo)
    return True


class NoSeApuntan:
    """«Programas que no se apuntan» (lineas_que_no_se_apuntan), para comparar con el nombre de cada programa, sin
    mirar mayúsculas: las líneas sin «*», tal cual; con uno al final o al principio, por cómo empieza o acaba; las
    demás, con _comodin. Recuerda lo ya visto (como mucho MEMORIA nombres)."""

    def __init__(self, lineas=()):
        self.exactos, prefijos, sufijos, self.otros = set(), [], [], []
        for linea in lineas:
            linea = linea.lower()
            estrellas = linea.count('*')
            if not estrellas:
                self.exactos.add(linea)
            elif estrellas == 1 and linea.endswith('*'):
                prefijos.append(linea[:-1])
            elif estrellas == 1 and linea.startswith('*'):
                sufijos.append(linea[1:])
            else:
                self.otros.append(linea.split('*'))
        self.prefijos, self.sufijos = tuple(prefijos), tuple(sufijos)
        self._memo = {}

    def __bool__(self):
        return bool(self.exactos or self.prefijos or self.sufijos or self.otros)

    def salta(self, nombre):
        """¿Ese programa (su nombre, sin su versión) no se apunta?"""
        nombre = str(nombre or '').lower()
        if nombre not in self._memo:
            if len(self._memo) >= MEMORIA:
                self._memo.clear()
            self._memo[nombre] = (nombre in self.exactos or bool(self.prefijos and nombre.startswith(self.prefijos))
                                  or bool(self.sufijos and nombre.endswith(self.sufijos))
                                  or any(_comodin(partes, nombre) for partes in self.otros))
        return self._memo[nombre]


# ---------------------------------------------------------------------------------------------------- el catálogo
def palabras(texto):
    """Las palabras de un texto para comparar: sin mayúsculas, tildes ni signos, y los puntos también separan."""
    from descubrimiento.catalogo import normaliza
    return tuple(normaliza(str(texto or '').replace('.', ' ')).split())


def _sigue(trozo, texto, desde):
    """¿Las palabras de trozo están seguidas en texto, en algún sitio a partir de la posición desde?"""
    n = len(trozo)
    return any(texto[i:i + n] == trozo for i in range(desde, len(texto) - n + 1))


def preparado(catalogo=None):
    """El catálogo escrito a mano como [(palabras del nombre, palabras de la versión, Software)], una vez para muchas
    lecturas. catalogo: los Software (sin él, los del catálogo que no dio de alta la lectura, en una consulta). Los que
    dio de alta la lectura (automatico) no entran: solo casan con su nombre y su versión tal cual."""
    from aplicaciones.models import Software
    if catalogo is None:
        catalogo = Software.objects.filter(automatico=False)
    if isinstance(catalogo, list) and all(isinstance(c, tuple) for c in catalogo):
        return catalogo             # ya preparado
    salida = []
    for s in catalogo:
        nombre = palabras(s.nombre)
        if nombre and not s.automatico:
            salida.append((nombre, palabras(s.version), s))
    return salida


def _uno(leido, catalogo):
    """El Software del catálogo (ya preparado) que casa con las palabras de un texto leído (palabras()), o None."""
    mejores, mejor = [], None
    for nombre, version, software in catalogo:
        if leido[:len(nombre)] != nombre or (version and not _sigue(version, leido, len(nombre))):
            continue
        largo = (len(nombre), len(version))
        if mejor is None or largo > mejor:
            mejores, mejor = [software], largo
        elif largo == mejor:
            mejores.append(software)
    return mejores[0] if len(mejores) == 1 else None


def uno(texto, catalogo):
    """El Software del catálogo (ya preparado) que casa con un texto leído, o None (ninguno, o empatan). Se compara sin
    mayúsculas, tildes ni signos (descubrimiento.catalogo.normaliza, con los puntos como separadores: «17.2» son las
    palabras «17» y «2»). Un Software casa con un texto leído si las palabras de su nombre empiezan el texto y, si
    tiene versión, las palabras de la versión vienen después, seguidas: «PostgreSQL» 17 casa con «postgresql-17_17.2-1»
    y con «PostgreSQL 17.2», y no con «PostgreSQL 16». Si casan varios, gana el de nombre más largo y, con el mismo
    nombre, el de versión más larga («PostgreSQL» 17 antes que «PostgreSQL» sin versión); si empatan, ninguno."""
    leido = palabras(texto)
    return _uno(leido, catalogo) if leido else None


def casa(textos, catalogo=None):
    """{texto leído: Software} de los textos que casan con el catálogo escrito a mano (uno()). Nunca crea software."""
    catalogo = preparado(catalogo)
    salida = {}
    for texto in textos:
        software = uno(texto, catalogo)
        if software is not None:
            salida[texto] = software
    return salida


@dataclass
class Reglas:
    """Con qué se apunta lo leído, una vez para toda la ronda: el catálogo escrito a mano (preparado()), «Programas que
    no se apuntan» (NoSeApuntan) y los días sin ver un programa para quitarlo, de Ajustes."""
    catalogo: list = None           # preparado(); None: el de la base (una consulta)
    no_se_apuntan: object = None    # NoSeApuntan; None: vacía
    dias: int = DIAS_SIN_VER

    def __post_init__(self):
        self.catalogo = preparado(self.catalogo)
        if self.no_se_apuntan is None:
            self.no_se_apuntan = NoSeApuntan()
        # las del catálogo por la primera palabra de su nombre: solo casa una con la misma primera palabra que el
        # texto (uno()), y así no se mira todo el catálogo por cada programa
        self.indice = {}
        for entrada in self.catalogo:
            self.indice.setdefault(entrada[0][0], []).append(entrada)
        self._memo = {}

    @classmethod
    def actuales(cls, ajustes=None):
        """Las de ahora: el catálogo y los Ajustes (dos consultas; una, si se dan los Ajustes)."""
        from nucleo.models import Ajustes
        a = ajustes or Ajustes.actuales()
        return cls(preparado(), NoSeApuntan(lineas_que_no_se_apuntan(a.software_que_no_se_apunta, estricto=False)),
                   a.dias_software_sin_ver or DIAS_SIN_VER)

    def del_catalogo(self, texto):
        """El Software escrito a mano que casa con un texto leído (uno()), o None."""
        if texto not in self._memo:
            if len(self._memo) >= MEMORIA:
                self._memo.clear()
            leido = palabras(texto)
            self._memo[texto] = _uno(leido, self.indice.get(leido[0], ())) if leido else None
        return self._memo[texto]


# ---------------------------------------------------------------------------------------------------- el plan
@dataclass(frozen=True)
class Programa:
    """Un programa leído: su texto (limpio) y su nombre y su versión (nombre_y_version())."""
    texto: str
    nombre: str
    version: str

    @property
    def clave(self):
        """Lo que lo identifica en el catálogo (la restricción software_unico): nombre y versión sin mayúsculas."""
        return self.nombre.lower(), self.version.lower()

    def __str__(self):
        return f'{self.nombre} {self.version}'.strip()


# una fila del software instalado de la máquina, con el nombre y la versión de su Software
Fila = namedtuple('Fila', 'pk software_id origen ultima_vez creado nombre version')


def _dias(dias):
    return '1 día' if dias == 1 else f'{dias} días'


def _y(partes):
    """'a', 'a y b', 'a, b y c'."""
    return f'{", ".join(partes[:-1])} y {partes[-1]}' if len(partes) > 1 else ''.join(partes)


def _lista(programas, n):
    """«tomcat9 9.0.70-2», «libc6 2.36-9» y «x 1.0»; con más de n, los n primeros y cuántos más."""
    nombres = [f'«{p}»' for p in programas[:n]]
    if len(programas) > n:
        return f'{", ".join(nombres)} y {len(programas) - n} más'
    return _y(nombres)


@dataclass
class Plan:
    """Lo que se haría con el software leído de una máquina (planifica()), sin haber escrito nada."""
    maquina: object
    ahora: object
    dias: int = DIAS_SIN_VER
    leidos: int = 0                 # los textos que da el SNMP
    no_se_entienden: int = 0        # sin letras ni cifras (nombre_y_version() da None)
    cortada: int = 0                # los programas que da, si son más de TOPE_SOFTWARE
    programas: list = field(default_factory=list)       # [Programa] que se apuntan (sin repetir clave ni saltados)
    saltados: list = field(default_factory=list)        # [Programa] de «Programas que no se apuntan»
    capturados: dict = field(default_factory=dict)      # {clave: (Programa, Software)} casan con uno escrito a mano
    exactos: dict = field(default_factory=dict)         # {clave: (Programa, pk, nombre, version)} ya en el catálogo
    altas: list = field(default_factory=list)           # [Programa] que se darían de alta en el catálogo
    instalar: list = field(default_factory=list)        # [software_id] no instalados aún (sin los de altas)
    al_dia: list = field(default_factory=list)          # [pk de SoftwareInstalado] automáticos que se ven
    de_otro_origen: list = field(default_factory=list)  # [pk de SoftwareInstalado] a mano o importados que se ven
    viejos: list = field(default_factory=list)          # [Fila] automáticos sin ver desde hace más de dias
    en_la_lista: list = field(default_factory=list)     # [Fila] automáticos de «Programas que no se apuntan»
    reemplazados: list = field(default_factory=list)    # [Fila] automáticos que ahora casan con uno escrito a mano

    @property
    def buena(self):
        """Si la tabla se ha leído entera, y así puede quitar de la máquina lo que no trae: con algún programa que se
        entienda y sin pasar de TOPE_SOFTWARE."""
        return bool(self.programas or self.saltados) and not self.cortada

    @property
    def nuevos(self):
        return len(self.instalar) + len(self.altas)

    @property
    def texto_dias(self):
        """Los días de Ajustes, para las frases: «1 día», «7 días»."""
        return _dias(self.dias)

    def a_quitar(self):
        return self.viejos + self.en_la_lista + self.reemplazados

    def partes_a_quitar(self):
        """Lo que se quita, por qué: ['2 que no se ven desde hace más de 7 días', ...] (sin los que no hay)."""
        return _partes_quitadas(len(self.viejos), len(self.en_la_lista), len(self.reemplazados), self.dias)

    def prevision(self):
        """Lo que se haría, en una línea (lee_snmp --simular): '' si no se ha leído ningún programa."""
        if not self.leidos:
            return ''
        texto = f'Software: se apuntarían {self.nuevos} y se pondrían al día {len(self.al_dia)}'
        if self.de_otro_origen:
            texto += f', {len(self.de_otro_origen)} ya apuntados a mano o importados'
        if self.altas:
            texto += f'; se darían de alta en el catálogo {len(self.altas)}: {_lista(self.altas, 10)}'
        texto += '.'
        if self.saltados:
            texto += f' {len(self.saltados)} no se apuntarían (en «Programas que no se apuntan» de Ajustes).'
        partes = self.partes_a_quitar()
        if partes:
            texto += f' Se quitarían de la máquina {len(self.a_quitar())}: {_y(partes)}.'
        if self.cortada:
            texto += (f' La máquina da {self.cortada} programas: se apuntarían los {TOPE_SOFTWARE} primeros y no se '
                      'quitaría ninguno.')
        return texto


def _partes_quitadas(viejos, en_la_lista, reemplazados, dias):
    partes = [f'{viejos} que no se ven desde hace más de {_dias(dias)}' if viejos else '',
              f'{en_la_lista} de «Programas que no se apuntan»' if en_la_lista else '',
              f'{reemplazados} que ahora casan con uno del catálogo escrito a mano' if reemplazados else '']
    return [p for p in partes if p]


def planifica(maquina, leidos, ahora=None, reglas=None):
    """
    El Plan del software leído de una máquina (lectura.SoftwareLeido o textos): qué se apunta, qué se da de alta en el
    catálogo y qué se quita de la máquina (ver arriba). No escribe nada: como mucho dos consultas, la del catálogo por
    el nombre de lo que no casa con uno escrito a mano (por la restricción software_unico) y la del software de la
    máquina. maquina None (manage.py snmp sin máquina): sin la segunda. reglas: Reglas (sin ellas, las de ahora).
    """
    from django.db.models.functions import Lower

    from aplicaciones.models import OrigenSoftware, Software, SoftwareInstalado
    ahora = ahora or timezone.now()
    reglas = reglas or Reglas.actuales()
    plan = Plan(maquina, ahora, reglas.dias)
    textos = [getattr(s, 'nombre', s) for s in leidos]
    plan.leidos = len(textos)
    candidatos, claves = [], set()
    for texto in textos:
        t = _limpio(texto)
        partido = _partido(t)
        if partido is None:
            plan.no_se_entienden += 1
            continue
        p = Programa(t, *partido)
        if p.clave in claves:
            continue
        claves.add(p.clave)
        (plan.saltados if reglas.no_se_apuntan.salta(p.nombre) else candidatos).append(p)
    if len(candidatos) > TOPE_SOFTWARE:
        plan.cortada = len(candidatos)
        candidatos = candidatos[:TOPE_SOFTWARE]
    resto = []
    for p in candidatos:
        software = reglas.del_catalogo(p.texto)
        if software is None:
            resto.append(p)
        elif reglas.no_se_apuntan.salta(software.nombre):
            plan.saltados.append(p)
            continue
        else:
            plan.capturados[p.clave] = (p, software)
        plan.programas.append(p)
    if resto:
        # por el índice de la restricción software_unico (Lower(nombre), Lower(version))
        en_el_catalogo = {}
        for pk, nombre, version in (Software.objects.annotate(n=Lower('nombre'))
                                    .filter(n__in=sorted({p.nombre.lower() for p in resto}))
                                    .values_list('pk', 'nombre', 'version')):
            en_el_catalogo.setdefault((nombre.lower(), version.lower()), (pk, nombre, version))
        for p in resto:
            if p.clave in en_el_catalogo:
                plan.exactos[p.clave] = (p, *en_el_catalogo[p.clave])
            else:
                plan.altas.append(p)
    vistos = {s.pk for _, s in plan.capturados.values()} | {e[1] for e in plan.exactos.values()}
    if maquina is None or not (vistos or plan.buena):
        return plan
    limite = ahora - timedelta(days=plan.dias)
    instalados = set()
    filas = (SoftwareInstalado.objects.filter(maquina=maquina)
             .order_by('software__nombre', 'software__version', 'pk')
             .values_list('pk', 'software_id', 'origen', 'ultima_vez', 'creado', 'software__nombre',
                          'software__version'))
    for f in map(Fila._make, filas):
        instalados.add(f.software_id)
        automatico = f.origen == OrigenSoftware.AUTOMATICO
        if f.software_id in vistos:
            (plan.al_dia if automatico else plan.de_otro_origen).append(f.pk)
        elif automatico and plan.buena:
            if reglas.no_se_apuntan.salta(f.nombre):
                plan.en_la_lista.append(f)
            elif (f.nombre.lower(), f.version.lower()) in plan.capturados:
                plan.reemplazados.append(f)
            elif (f.ultima_vez or f.creado) < limite:
                plan.viejos.append(f)
    plan.instalar = sorted(vistos - instalados)
    return plan


# ---------------------------------------------------------------------------------------------------- aplicarlo
@dataclass
class Apuntado:
    """Lo que ha hecho aplica_plan() con el software leído de una máquina."""
    plan: Plan
    altas: int = 0                  # dados de alta en el catálogo (con alta automática)
    nuevos: int = 0                 # apuntados ahora, con origen Automático (también si a la vez se apuntó a mano)
    al_dia: int = 0                 # automáticos que ya estaban: su «Última vez visto»
    de_otro_origen: int = 0         # ya estaban a mano o importados: no se tocan
    quitados: dict = field(default_factory=lambda: {'viejos': 0, 'en_la_lista': 0, 'reemplazados': 0})
    sin_apuntar: list = field(default_factory=list)     # [Programa] que chocan en el catálogo y no se apuntan

    @property
    def leidos(self):
        return self.plan.leidos

    @property
    def apuntados(self):
        """Los programas del catálogo apuntados en la máquina con esta lectura (LecturaSNMP.software)."""
        return self.nuevos + self.al_dia + self.de_otro_origen

    @property
    def buena(self):
        return self.plan.buena

    def texto(self):
        """Lo hecho, en una línea (la de la máquina en lee_snmp): '' si no se ha leído ningún programa."""
        if not self.leidos:
            return ''
        texto = f'Software: {self.nuevos} apuntados y {self.al_dia} puestos al día'
        if self.de_otro_origen:
            texto += f', {self.de_otro_origen} ya apuntados a mano o importados'
        if self.altas:
            texto += f'; {self.altas} dados de alta en el catálogo'
        texto += '.'
        if self.plan.saltados:
            texto += f' {len(self.plan.saltados)} no se apuntan (en «Programas que no se apuntan» de Ajustes).'
        partes = _partes_quitadas(self.quitados['viejos'], self.quitados['en_la_lista'], self.quitados['reemplazados'],
                                  self.plan.dias)
        if partes:
            texto += f' Quitados de la máquina: {_y(partes)}.'
        if self.plan.cortada:
            texto += (f' La máquina da {self.plan.cortada} programas: se apuntan los {TOPE_SOFTWARE} primeros y no se '
                      'quita ninguno.')
        if self.sin_apuntar:
            texto += (f' {len(self.sin_apuntar)} sin apuntar: chocan en el catálogo con otro que solo cambia en '
                      f'mayúsculas ({_lista(self.sin_apuntar, 3)}).')
        return texto


def aplica_plan(plan):
    """Lo que dice el Plan de una máquina, en una transacción: cada paso firmado «SNMP» con su motivo, en su propio
    pghistory.context (lo que pone el contexto dura hasta el final de la transacción). Devuelve un Apuntado."""
    import pghistory
    from django.db import transaction
    from django.db.models import Q
    from django.db.models.functions import Lower

    from aplicaciones.models import OrigenSoftware, Software, SoftwareInstalado
    from conexiones.snmp import AUTOR
    assert plan.maquina is not None, 'el plan de una máquina'
    m, ahora = plan.maquina, plan.ahora
    r = Apuntado(plan)
    with transaction.atomic():
        instalar = list(plan.instalar)
        if plan.altas:
            with pghistory.context(usuario=AUTOR, motivo=f'Leído por SNMP en «{m}»: no estaba en el catálogo'):
                # si a la vez una persona o una importación crea el mismo, se queda el suyo (y se usa ese)
                Software.objects.bulk_create([Software(nombre=p.nombre, version=p.version, automatico=True)
                                              for p in plan.altas], ignore_conflicts=True, batch_size=LOTE)
            creados = {}
            for pk, nombre, version, automatico in (Software.objects.annotate(n=Lower('nombre'))
                                                    .filter(n__in=sorted({p.nombre.lower() for p in plan.altas}))
                                                    .values_list('pk', 'nombre', 'version', 'automatico')):
                creados.setdefault((nombre.lower(), version.lower()), (pk, automatico))
            for p in plan.altas:
                if p.clave not in creados:
                    # Python y PostgreSQL no pasan igual a minúsculas algún carácter: choca con otro del catálogo
                    r.sin_apuntar.append(p)
                    continue
                pk, automatico = creados[p.clave]
                instalar.append(pk)
                r.altas += automatico
        if plan.al_dia:
            # como el «Visto por última vez» de los puertos: no cuenta como cambio (@seguir('ultima_vez'))
            r.al_dia = SoftwareInstalado.objects.filter(pk__in=plan.al_dia).update(ultima_vez=ahora)
        r.de_otro_origen = len(plan.de_otro_origen)
        nuevos = sorted(set(instalar))
        if nuevos:
            with pghistory.context(usuario=AUTOR, motivo=f'Leído por SNMP en «{m}»'):
                # si a la vez alguien lo apunta a mano, se queda el suyo; el resumen lo cuenta igual entre los apuntados
                # (saber cuántos han entrado de verdad costaría otra consulta por máquina y ronda, para un caso rarísimo)
                SoftwareInstalado.objects.bulk_create(
                    [SoftwareInstalado(maquina=m, software_id=pk, origen=OrigenSoftware.AUTOMATICO,
                                       desde=timezone.localdate(ahora), ultima_vez=ahora) for pk in nuevos],
                    ignore_conflicts=True, batch_size=LOTE)
            r.nuevos = len(nuevos)
        if plan.buena:
            limite = ahora - timedelta(days=plan.dias)
            pasos = [('viejos', plan.viejos, Q(ultima_vez__lt=limite) | Q(ultima_vez=None, creado__lt=limite),
                      f'El SNMP no lo ve en «{m}» desde hace más de {_dias(plan.dias)}'),
                     ('en_la_lista', plan.en_la_lista, Q(),
                      f'Está en «Programas que no se apuntan» de Ajustes (leído por SNMP en «{m}»)'),
                     ('reemplazados', plan.reemplazados, Q(),
                      f'Leído por SNMP en «{m}»: ahora casa con uno del catálogo escrito a mano')]
            for clave, filas, extra, motivo in pasos:
                if not filas:
                    continue
                with pghistory.context(usuario=AUTOR, motivo=motivo):
                    # por su pk y, otra vez, automático y de esta máquina: lo que una persona ha cambiado a la vez no
                    # se quita
                    _, por_tabla = SoftwareInstalado.objects.filter(
                        extra, pk__in=[f.pk for f in filas], maquina=m, origen=OrigenSoftware.AUTOMATICO).delete()
                r.quitados[clave] = por_tabla.get('aplicaciones.SoftwareInstalado', 0)
    return r


def apunta(maquina, leidos, ahora=None, reglas=None):
    """El software leído de una máquina (lectura.SoftwareLeido o textos), a su software instalado y, si hace falta, al
    catálogo (ver arriba): planifica() y aplica_plan(). aplica.aplica_lectura lo llama en las máquinas que no son de
    red. reglas: las de la ronda (Reglas.actuales(), una vez); sin ellas, se leen."""
    return aplica_plan(planifica(maquina, leidos, ahora or timezone.now(), reglas or Reglas.actuales()))


# ---------------------------------------------------------------------------------------------------- el catálogo
@dataclass
class ResultadoCatalogo:
    """Lo dado de alta y lo quitado en el catálogo de software en una ronda (o, simulado, lo que se haría)."""
    altas: int = 0
    quitados: int = 0
    error: str = ''
    simulado: bool = False

    def texto(self):
        """En una línea, al final de lee_snmp: '' si no hay nada que decir."""
        if self.simulado:
            if self.error:
                return f'Catálogo de software: no se ha podido simular ({self.error}).'
            partes = ([f'se darían de alta {self.altas} programas distintos'] if self.altas else []) + (
                [f'se quitarían {self.quitados} que ya no estarían en ninguna máquina'] if self.quitados else [])
            return f'Catálogo de software: {" y ".join(partes)}.' if partes else ''
        partes = ([f'{self.altas} dados de alta'] if self.altas else []) + (
            [f'{self.quitados} quitados que ya no estaban en ninguna máquina'] if self.quitados else [])
        texto = f'Catálogo de software: {" y ".join(partes)}.' if partes else ''
        if self.error:
            error = (f'no se han podido quitar los que ya no están en ninguna máquina ({self.error}); se intenta en la '
                     'ronda siguiente.')
            texto = f'{texto} {error[:1].upper()}{error[1:]}' if texto else f'Catálogo de software: {error}'
        return texto


def huerfanos(sin=(), con=()):
    """Los Software que dio de alta la lectura y ya no están en ninguna máquina ni tienen nada de una persona: ni
    licencia, fabricante, fin de soporte, comentarios, campos personalizados, etiquetas ni notas, ni nada que los use
    (un despliegue sobre él...). sin: pks de SoftwareInstalado que no cuentan (los que se quitarían); con: pks de
    Software que no son huérfanos (los que se apuntarían). Un QuerySet, en una sola consulta."""
    from django.db.models import Exists, OuterRef

    from aplicaciones.models import Software, SoftwareInstalado
    from nucleo.comprobaciones import enlaces
    from nucleo.models import Nota
    filas = Software.objects.filter(automatico=True, licencia=None, fabricante=None, fin_soporte=None, comentarios='',
                                    campos_extra={})
    for r in enlaces(Software):
        if r.many_to_many and getattr(r, 'through', None) is SoftwareInstalado:
            continue            # Maquina.software: son las filas de SoftwareInstalado
        usan = r.related_model._base_manager.filter(**{f'{r.field.name}__pk': OuterRef('pk')})
        if r.related_model is SoftwareInstalado:
            usan = usan.exclude(pk__in=list(sin))
        filas = filas.filter(~Exists(usan))
    notas = Software._meta.get_field('notas_objeto')       # la GenericRelation de nucleo.models.Base
    tipo = notas.content_type_field_name
    return filas.filter(
        ~Exists(Software.etiquetas.through.objects.filter(software=OuterRef('pk'))),
        ~Exists(Nota.objects.filter(**{f'{tipo}__app_label': Software._meta.app_label,
                                       f'{tipo}__model': Software._meta.model_name,
                                       notas.object_id_field_name: OuterRef('pk')}))).exclude(pk__in=list(con))


def quita_huerfanos(altas=0):
    """Al acabar una ronda que guarda (con su candado): quita del catálogo los huérfanos (huerfanos()), firmado «SNMP».
    Si falla (lo protege algo que se ha añadido a la vez, o una importación le apunta una instalación al mismo
    tiempo y PostgreSQL lo para al confirmar), no quita ninguno y se dice: se intenta en la ronda siguiente. altas: lo
    dado de alta en la ronda, para el texto. Devuelve un ResultadoCatalogo."""
    import pghistory
    from django.db import transaction

    from conexiones.snmp import AUTOR
    r = ResultadoCatalogo(altas=altas)
    try:
        with transaction.atomic(), pghistory.context(
                usuario=AUTOR, motivo='Ya no está instalado en ninguna máquina (lo dio de alta la lectura SNMP)'):
            _, por_tabla = huerfanos().delete()
        r.quitados = por_tabla.get('aplicaciones.Software', 0)
    except Exception as e:  # noqa: BLE001  ProtectedError, RestrictedError o IntegrityError: no para la ronda
        r.error = e.__class__.__name__
    return r


def huerfanos_previstos(planes):
    """Simulando (los Plan de la ronda): cuántos se darían de alta en el catálogo (sin repetir) y cuántos se quitarían
    de él al acabar, con lo que se quitaría y se apuntaría en cada máquina. Una consulta."""
    planes = list(planes)
    sin = [f.pk for p in planes if p.buena for f in p.a_quitar()]
    con = [pk for p in planes for pk in p.instalar]
    altas = len({programa.clave for p in planes for programa in p.altas})
    try:
        quitados = huerfanos(sin, con).count()
    except Exception as e:  # noqa: BLE001  la simulación no para la orden
        return ResultadoCatalogo(altas=altas, error=e.__class__.__name__, simulado=True)
    return ResultadoCatalogo(altas=altas, quitados=quitados, simulado=True)
