"""
Lo que da de alta una lectura (por SNMP o por la API de un cortafuegos) en los catálogos de sistemas operativos,
modelos de equipo y fabricantes, cuando lo leído no casa con ninguno: «el SNMP manda». Lo usa
aplica.datos_de_la_maquina, para enlazar la máquina con lo dado de alta en vez de dejar el dato como estaba.

- Solo después de buscarlo como siempre (aplica.sistema_de y aplica.modelo_de, con maquinas/catalogo.py: sin mirar
  mayúsculas, tildes ni espacios, por los «Textos que lo identifican» del fabricante o del sistema operativo y, en los
  modelos, también por su part number, por los otros nombres del mismo modelo y, en los Fortinet y Palo Alto, por su
  código: del_mismo_codigo). Solo si no casa con ninguno, y tampoco con uno parecido:
  - el fabricante, con los que se le parecen (Fabricantes.parecidos: otros espacios, «Forti net»; uno que empieza por
    lo leído, «Cisco Systems» para «Cisco», el nombre corto que da el número de empresa): si es uno, ese (y el modelo se
    busca entre los suyos); si son varios, no se sabe cuál es: no se da de alta ni el fabricante ni su modelo, y se dice
    (dudas);
  - el sistema operativo de una versión exacta, con la misma versión escrita de otra forma (de_la_version: «FortiOS
    v7.4.11», «FortiOS 7.4.11 build2878», «FortiOS 7.4.11 GA», «Fortinet FortiOS 7.4.11», «Fortinet 7.4.11»,
    «FortiGate 7.4.11», «PANOS 10.2.4», «PAN-OS 10.2.4 Hotfix 3»); el de una rama, con la misma rama escrita de otra
    forma (de_la_rama: «FortiOS v7.2», «FortiOS 7.2.x», «FortiOS 7.0 LTS», «PANOS 10.2», «Palo Alto PAN-OS 10.2»).
    Si hay varios, el más antiguo. Antes que ninguno, el que ya tiene la máquina, si es esa versión (Altas.el_que_tiene:
    también con otro nombre que la lleva, «Cortafuegos 7.4.11 (sede)»).
- Solo con lo que tiene la forma de lo que es (fabricantes.version_exacta, sistema_nuevo, modelo_nuevo y
  fabricante_nuevo): nunca con lo vacío, «Unknown», «To be filled by O.E.M.», solo cifras, el nombre del equipo o su nº
  de serie.
- El sistema operativo de los que se sabe cuál es (FortiOS, FortiWeb y PAN-OS, por SNMP o por la API:
  fabricantes.CON_VERSION_EXACTA; el de un switch, «Junos 18.4R4», solo casa por sus textos), el de su versión exacta
  (fabricantes.version_exacta: «FortiOS 7.4.11», sin el build; «PAN-OS 10.2.4-h3», con su hotfix, que es otra versión
  que la 10.2.4). Aquí no se busca como siempre (aplica.sistema_de): la
  máquina nunca se enlaza con su rama ni con otro por el que empiece lo leído (el «FortiOS 7.4» del catálogo), solo con
  esa versión escrita como sea (de_la_version, por su nombre o sus textos; uno que se llama como una rama no vale,
  aunque lleve la versión en sus textos). Si no está, se da de alta con su versión, familia Firmware, su fabricante y,
  si su rama («FortiOS 7.4») está en el catálogo, el fin de soporte de la rama (si está escrita de varias formas, el de
  la más antigua que lo tiene) y su fabricante, si lo tiene. Una lectura con otra versión, también de la misma rama,
  enlaza la máquina con la suya. Si lo leído no dice la versión entera (solo «7.4»), o la dice con algo pegado que no
  se reconoce («10.2.4-h3.1»: fabricantes.version_sin_reconocer), como antes: uno por rama («FortiOS 7.4», con su
  versión «7.4»), nunca el de otra versión.
- El modelo, con el fabricante que casa con lo leído o, si no casa ninguno, el dado de alta (el fabricante solo se da
  de alta para el modelo o el sistema operativo que lo necesita, nunca suelto). Antes, aplica.modelo_de lo busca
  también entre los modelos de todos los fabricantes, por su nombre o su part number enteros (el J9775A de un
  ArubaOS-Switch, que dice «HP», es el modelo de «Hewlett Packard Enterprise» que lo lleva): si es uno, ese; si son
  varios, no se sabe cuál es: no se da de alta otro, y se dice (dudas_de_fabricantes).
- Cada alta sale en su historial firmada como la lectura («SNMP» o «API»), con el motivo «Creado por la lectura de
  «fw-sede»». Si otro lo ha dado de alta a la vez (la restricción única), se usa ese.
- Lo dado de alta (o el que había dado de alta otro a la vez) entra en los catálogos de la ronda (aplica.Catalogos):
  la siguiente máquina ya lo encuentra.
"""
import pghistory
from django.db import IntegrityError, transaction

from . import fabricantes as F

FIRMWARE = 'firmware'       # maquinas.models.Familia: FortiOS, FortiWeb y PAN-OS son el firmware de un equipo de red


def _y(partes):
    """['a', 'b', 'c'] -> 'a, b y c'."""
    return f'{", ".join(partes[:-1])} y {partes[-1]}' if len(partes) > 1 else ''.join(partes)


def _limpio(nombre):
    return ' '.join(str(nombre or '').split())[:100]


def _el_mas_antiguo(objetos):
    objetos = {id(o): o for o in objetos}
    return min(objetos.values(), key=lambda o: (o.pk is None, o.pk or 0)) if objetos else None


def _textos(objeto):
    from maquinas.catalogo import textos_de
    return (objeto.nombre, *textos_de(objeto))


def de_la_version(catalogo, suyo, version):
    """El SistemaOperativo del catálogo (maquinas.catalogo.Sistemas) que es esa versión exacta («7.4.11», «10.2.4-h3»)
    de ese sistema («FortiOS», «PAN-OS») escrita como sea, por su nombre o por uno de sus textos
    (fabricantes.version_del_nombre: «FortiOS v7.4.11», «FortiOS 7.4.11 build2878», «FortiOS 7.4.11 GA», «Fortinet
    7.4.11», «PANOS 10.2.4», «Palo Alto Networks 10.2.4-h3»): el más antiguo. Nunca uno que se llama como una rama
    («FortiOS 7.4»), aunque lleve la versión en sus textos: la máquina va con su versión, no con su rama. Se miran
    todos los del catálogo (Sistemas.objetos), también uno cuyo nombre es un texto de otro más antiguo (el «FortiOS
    7.4.11» dado de alta cuando la rama lleva ese texto). None si no hay ninguno."""
    return _el_mas_antiguo(o for o in catalogo.objetos
                           if any(F.version_del_nombre(t, suyo) == version for t in _textos(o))
                           and F.rama_del_nombre(o.nombre, suyo) is None)


def ramas(catalogo, suyo, rama):
    """Los SistemaOperativo del catálogo que son esa rama («7.4») de ese sistema escrita como sea, por su nombre o por
    uno de sus textos (fabricantes.rama_del_nombre: «FortiOS 7.4», «FortiOS v7.4», «FortiOS 7.4.x», «FortiOS 7.0 LTS»,
    «PANOS 10.2»), del más antiguo al más nuevo."""
    return sorted((o for o in catalogo.objetos if any(F.rama_del_nombre(t, suyo) == rama for t in _textos(o))),
                  key=lambda o: (o.pk is None, o.pk or 0))


def de_la_rama(catalogo, suyo, rama):
    """El SistemaOperativo del catálogo que es esa rama (ramas()): el más antiguo. None si no hay ninguno."""
    return next(iter(ramas(catalogo, suyo, rama)), None)


def del_mismo_codigo(sistema, modelos):
    """De esos modelos (los del catálogo de su fabricante: {clave: Modelo} de aplica.Catalogos.modelos), los que llevan
    el código del modelo leído como palabra entera en su nombre o su part number (fabricantes.CodigoDeModelo: «61F»,
    «FortiGate 61F (FG-61F)» o «Cortafuegos 61F» para un FGT_61F, sin otra línea de Fortinet; «Palo Alto PA-3220» o
    «PA-3220 Firewall» para un PA-3220), del más antiguo al más nuevo. [] si lo leído no es de un Fortinet o un Palo
    Alto con un código de modelo, o si ninguno lo lleva. Para no dar de alta otro igual cuando no casa por su nombre
    entero: aplica.modelo_de lo usa solo si es uno."""
    codigo = F.codigo_del_modelo(sistema)
    if codigo is None:
        return []
    vistos = {id(m): m for m in modelos.values() if codigo.casa(m.nombre) or codigo.casa(m.part_number)}
    return sorted(vistos.values(), key=lambda m: (m.pk is None, m.pk or 0))


class Altas:
    """Las altas en los catálogos de la lectura de una máquina. creados = [(qué, objeto, nota)], en el orden en que se
    han dado de alta: ('fabricante', <Fabricante Fortinet>, ''), ('sistema operativo', <SistemaOperativo FortiOS
    7.4.11>, 'con el fin de soporte de «FortiOS 7.4», 31/03/2028')...; dudas = {nombre leído: [los fabricantes del
    catálogo a los que se parece]} y dudas_de_modelo = {nombre leído: [los modelos de su fabricante que llevan su
    código]} y dudas_de_fabricantes = {nombre leído: [los modelos de varios fabricantes con ese nombre o part
    number]}, lo que no se da de alta por eso."""

    def __init__(self, maquina, origen, catalogos):
        self.maquina, self.origen, self.catalogos = maquina, origen, catalogos
        self.creados = []
        self.dudas = {}
        self.dudas_de_modelo = {}
        self.dudas_de_fabricantes = {}

    def texto(self, simulado=False):
        """'Nuevo en los catálogos: el fabricante «Fortinet» y el sistema operativo «FortiOS 7.4».', con lo que no se
        ha dado de alta por parecerse a varios ('' si nada). simulado: como lo dice lee_snmp --simular («Se daría de
        alta en los catálogos: …»)."""
        frases = []
        if self.creados:
            nuevo = _y([f'el {que} «{objeto}»' + (f' ({nota})' if nota else '') for que, objeto, nota in self.creados])
            frases.append(f'Se daría de alta en los catálogos: {nuevo}.' if simulado
                          else f'Nuevo en los catálogos: {nuevo}.')
        for nombre, parecidos in self.dudas.items():
            frases.append(f'No se {"daría" if simulado else "da"} de alta el fabricante «{nombre}» ni su modelo: se '
                          f'parece a {_y([f"«{f}»" for f in parecidos])}; pon «{nombre}» en los «Textos que lo '
                          f'identifican» del que es.')
        for nombre, parecidos in self.dudas_de_modelo.items():
            frases.append(f'No se {"daría" if simulado else "da"} de alta el modelo «{nombre}» ni cambia el de la '
                          f'máquina: su código está en {_y([f"«{m}»" for m in parecidos])}; pon «{nombre}» de part '
                          f'number del que es.')
        for nombre, parecidos in self.dudas_de_fabricantes.items():
            frases.append(f'No se {"daría" if simulado else "da"} de alta el modelo «{nombre}» ni cambia el de la '
                          f'máquina: es el nombre o el part number de {_y([f"«{m}»" for m in parecidos])}, de '
                          f'fabricantes distintos; déjalo solo en el que es.')
        return ' '.join(frases)

    def duda_de_modelo(self, sistema, parecidos):
        """Lo leído lleva el código de varios modelos de su fabricante (catalogo.del_mismo_codigo): no se sabe cuál
        es, y no se da de alta otro."""
        nombre = F.modelo_nuevo(sistema) or _limpio(sistema.modelo)
        self.dudas_de_modelo[nombre] = parecidos

    def duda_de_fabricantes(self, sistema, parecidos):
        """El nombre o el part number leído es el de modelos de varios fabricantes (aplica.Catalogos.de_cualquiera), y
        ninguno es el del fabricante leído: no se sabe cuál es, y no se da de alta otro."""
        nombre = F.modelo_nuevo(sistema) or _limpio(sistema.modelo)
        self.dudas_de_fabricantes[nombre] = parecidos

    def _crea(self, que, modelo, busca, nota='', **datos):
        """(el objeto, nuevo): el dado de alta, firmado como la lectura; si otro lo ha dado de alta a la vez, el que
        hay (busca: cómo encontrarlo; None si tampoco se encuentra). nota: lo que dice texto() detrás de él."""
        motivo = f'Creado por la lectura de «{self.maquina}»'[:500]
        try:
            with transaction.atomic(), pghistory.context(usuario=self.origen.autor, motivo=motivo):
                objeto = modelo.objects.create(**datos)
        except IntegrityError:
            return modelo.objects.filter(**busca).order_by('pk').first(), False
        self.creados.append((que, objeto, nota))
        return objeto, True

    def busca_fabricante(self, nombre, apunta=True):
        """El Fabricante del catálogo que es ese nombre, sin dar de alta nada: el que casa con él como siempre
        (maquinas.catalogo: igual, o el más largo por el que empieza) o, si no, el único que se le parece
        (Fabricantes.parecidos: «Cisco Systems» para «Cisco», «Forti net» para «Fortinet»). None si no hay ninguno o
        si se parece a varios (entonces, con apunta, lo apunta en dudas: no se sabe cuál es)."""
        nombre = _limpio(nombre)
        if not nombre:
            return None
        catalogo = self.catalogos.fabricantes()
        encontrado = catalogo.busca(nombre)
        if encontrado is not None:
            return encontrado
        parecidos = catalogo.parecidos(nombre)
        if len(parecidos) > 1:
            if apunta:
                self.dudas[nombre] = parecidos
            return None
        return parecidos[0] if parecidos else None

    def fabricante(self, nombre):
        """El Fabricante del catálogo que es ese nombre (busca_fabricante) o, si no hay ninguno, el dado de alta con
        él. None si no hay nombre o si se parece a varios del catálogo (no se da de alta)."""
        from maquinas.models import Fabricante
        nombre = _limpio(nombre)
        encontrado = self.busca_fabricante(nombre)
        if encontrado is not None or not nombre or nombre in self.dudas:
            return encontrado
        fabricante, _ = self._crea('fabricante', Fabricante, {'nombre__iexact': nombre}, nombre=nombre)
        if fabricante is not None:
            self.catalogos.fabricantes().anade(fabricante)
        return fabricante

    def sistema(self, sistema):
        """El SistemaOperativo de lo leído (lectura.Sistema) de uno de los que se sabe cuál es (un Fortinet o un Palo
        Alto: fabricantes.CON_VERSION_EXACTA), si lo leído dice cuál es; si no (también un switch: su sistema solo casa
        por sus textos, aplica.sistema_de), None:
        - con su versión exacta (fabricantes.version_exacta), el de esa versión: el del catálogo escrito como sea
          (de_la_version) o, si no hay ninguno, el dado de alta con el fin de soporte de su rama;
        - si solo se sabe su rama (fabricantes.sistema_nuevo), el que no casa con el catálogo: el de su rama, el que ya
          está escrito de otra forma (de_la_rama) o, si no hay ninguno, el dado de alta."""
        from maquinas.models import SistemaOperativo
        exacta = F.version_exacta(sistema)
        if exacta is not None:
            return self._de_la_version(sistema, *exacta)
        nuevo = F.sistema_nuevo(sistema)
        if nuevo is None:
            return None
        nombre, rama = nuevo
        catalogo = self.catalogos.sistemas()
        encontrado = catalogo.busca(nombre) or de_la_rama(catalogo, F.familia_del_sistema(sistema).sistema, rama)
        if encontrado is not None:
            return encontrado
        fabricante = self.fabricante(F.fabricante_nuevo(sistema))
        so, _ = self._crea('sistema operativo', SistemaOperativo, {'nombre__iexact': nombre}, nombre=nombre,
                           familia=FIRMWARE, fabricante=fabricante, version=rama)
        if so is not None:
            catalogo.anade(so)
        return so

    def el_que_tiene(self, catalogo, suyo, version):
        """El sistema operativo que ya tiene la máquina, si es esa versión escrita como sea, también de una forma que
        de_la_version no reconoce: no es una rama, lleva la versión con sus números enteros en su nombre o en sus
        textos (fabricantes.lleva_la_version: «FortiOS 7.4.11», «Cortafuegos 7.4.11 (sede)») y no es la de otro sistema
        («FortiWeb 7.4.11» para un FortiGate). Lo eligió quien lo puso (o una lectura de antes): se queda, aunque haya
        otro de la misma versión. None si no."""
        pk = getattr(self.maquina, 'sistema_operativo_id', None)
        actual = next((o for o in catalogo.objetos if pk is not None and o.pk == pk), None)
        if actual is None or F.rama_del_nombre(actual.nombre, suyo) is not None:
            return None
        otros = {f.sistema for f in F.FAMILIAS if f.sistema} - {suyo}
        textos = _textos(actual)
        if any(F.version_del_nombre(t, otro, otros=False) or F.rama_del_nombre(t, otro, otros=False)
               for t in textos for otro in otros):
            return None
        return actual if any(F.lleva_la_version(t, version) for t in textos) else None

    def _de_la_version(self, sistema, nombre, version, rama):
        """El SistemaOperativo de esa versión exacta («FortiOS 7.4.11», '7.4.11', '7.4'): el que ya tiene la máquina si
        es esa versión (el_que_tiene), el del catálogo que es esa versión escrita como sea (de_la_version) o, si no hay
        ninguno, el dado de alta con su versión, familia Firmware y, de su rama del catálogo (ramas: «FortiOS 7.4»), si
        está, su fin de soporte (el de la más antigua que lo tiene) y su fabricante (si no lo tiene, el de lo leído,
        como siempre)."""
        from maquinas.models import SistemaOperativo
        catalogo = self.catalogos.sistemas()
        suyo = F.familia_del_sistema(sistema).sistema
        encontrado = self.el_que_tiene(catalogo, suyo, version) or de_la_version(catalogo, suyo, version)
        if encontrado is not None:
            return encontrado
        de_su_rama = ramas(catalogo, suyo, rama)
        la_rama = next((r for r in de_su_rama if r.fin_soporte), de_su_rama[0] if de_su_rama else None)
        con_fabricante = next((r for r in [la_rama, *de_su_rama] if r is not None and r.fabricante_id), None)
        if con_fabricante is not None:
            fabricante = con_fabricante.fabricante
        else:
            fabricante = self.fabricante(F.fabricante_nuevo(sistema))
        fin = la_rama.fin_soporte if la_rama is not None else None
        nota = f'con el fin de soporte de «{la_rama}», {fin:%d/%m/%Y}' if fin else ''
        so, _ = self._crea('sistema operativo', SistemaOperativo, {'nombre__iexact': nombre}, nota=nota, nombre=nombre,
                           familia=FIRMWARE, fabricante=fabricante, version=version, fin_soporte=fin)
        if so is not None:
            catalogo.anade(so)
        return so

    def modelo(self, sistema, suyo=None, claves=()):
        """El Modelo de lo leído que no casa con el catálogo, dado de alta con su fabricante: suyo (el del catálogo que
        casa con lo leído) o, si no hay, el que es (busca_fabricante) o se da de alta (fabricantes.fabricante_nuevo);
        antes, el que ya tenga ese fabricante con uno de sus nombres (claves: los de aplica.modelo_de). None si lo
        leído no tiene la forma de un modelo o no se sabe su fabricante."""
        from maquinas.models import Modelo

        from .aplica import _clave_modelo
        nombre = F.modelo_nuevo(sistema)[:100]
        if not nombre:
            return None
        fabricante = suyo or self.fabricante(F.fabricante_nuevo(sistema))
        if fabricante is None:
            return None
        modelos = self.catalogos.modelos(fabricante)
        for clave in (*claves, _clave_modelo(nombre)):
            if clave in modelos:
                return modelos[clave]
        modelo, _ = self._crea('modelo', Modelo, {'fabricante': fabricante, 'nombre__iexact': nombre},
                               fabricante=fabricante, nombre=nombre)
        if modelo is not None:
            self.catalogos.anade_modelo(fabricante, modelo)
        return modelo
