"""
Lo que da de alta una lectura (por SNMP o por la API de un cortafuegos) en los catálogos de sistemas operativos,
modelos de equipo y fabricantes, cuando lo leído no casa con ninguno: «el SNMP manda». Lo usa
aplica.datos_de_la_maquina, para enlazar la máquina con lo dado de alta en vez de dejar el dato como estaba.

- Solo después de buscarlo como siempre (aplica.sistema_de y aplica.modelo_de, con maquinas/catalogo.py: sin mirar
  mayúsculas, tildes ni espacios, por los «Textos que lo identifican» del fabricante o del sistema operativo y, en los
  modelos, también por su part number y por los otros nombres del mismo modelo). Solo si no casa con ninguno, y
  tampoco con uno parecido:
  - el fabricante, con los que se le parecen (Fabricantes.parecidos: otros espacios, «Forti net»; uno que empieza por
    lo leído, «Cisco Systems» para «Cisco», el nombre corto que da el número de empresa): si es uno, ese (y el modelo se
    busca entre los suyos); si son varios, no se sabe cuál es: no se da de alta ni el fabricante ni su modelo, y se dice
    (dudas);
  - el sistema operativo, con los de la misma rama escritos de otra forma (fabricantes.rama_del_nombre: «FortiOS
    v7.2», «FortiOS 7.2.x», «PANOS 10.2», «Palo Alto PAN-OS 10.2»): el más antiguo.
- Solo con lo que tiene la forma de lo que es (fabricantes.sistema_nuevo, modelo_nuevo y fabricante_nuevo): nunca con
  lo vacío, «Unknown», «To be filled by O.E.M.», solo cifras, el nombre del equipo o su nº de serie.
- El sistema operativo, uno por rama (la versión mayor y la menor: «FortiOS 7.4», con su versión «7.4», familia
  Firmware y su fabricante), como los del catálogo: el fin de soporte es de la rama. Una lectura con otra rama da de
  alta (o encuentra) la suya y cambia la máquina; con otra versión de la misma rama, nada.
- El modelo, con el fabricante que casa con lo leído o, si no casa ninguno, el dado de alta (el fabricante solo se da
  de alta para el modelo o el sistema operativo que lo necesita, nunca suelto).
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


class Altas:
    """Las altas en los catálogos de la lectura de una máquina. creados = [(qué, objeto)], en el orden en que se han
    dado de alta: ('fabricante', <Fabricante Fortinet>), ('sistema operativo', <SistemaOperativo FortiOS 7.4>)...;
    dudas = {nombre leído: [los fabricantes del catálogo a los que se parece]}, lo que no se da de alta por eso."""

    def __init__(self, maquina, origen, catalogos):
        self.maquina, self.origen, self.catalogos = maquina, origen, catalogos
        self.creados = []
        self.dudas = {}

    def texto(self, simulado=False):
        """'Nuevo en los catálogos: el fabricante «Fortinet» y el sistema operativo «FortiOS 7.4».', con lo que no se
        ha dado de alta por parecerse a varios ('' si nada). simulado: como lo dice lee_snmp --simular («Se daría de
        alta en los catálogos: …»)."""
        frases = []
        if self.creados:
            nuevo = _y([f'el {que} «{objeto}»' for que, objeto in self.creados])
            frases.append(f'Se daría de alta en los catálogos: {nuevo}.' if simulado
                          else f'Nuevo en los catálogos: {nuevo}.')
        for nombre, parecidos in self.dudas.items():
            frases.append(f'No se {"daría" if simulado else "da"} de alta el fabricante «{nombre}» ni su modelo: se '
                          f'parece a {_y([f"«{f}»" for f in parecidos])}; pon «{nombre}» en los «Textos que lo '
                          f'identifican» del que es.')
        return ' '.join(frases)

    def _crea(self, que, modelo, busca, **datos):
        """(el objeto, nuevo): el dado de alta, firmado como la lectura; si otro lo ha dado de alta a la vez, el que
        hay (busca: cómo encontrarlo; None si tampoco se encuentra)."""
        motivo = f'Creado por la lectura de «{self.maquina}»'[:500]
        try:
            with transaction.atomic(), pghistory.context(usuario=self.origen.autor, motivo=motivo):
                objeto = modelo.objects.create(**datos)
        except IntegrityError:
            return modelo.objects.filter(**busca).order_by('pk').first(), False
        self.creados.append((que, objeto))
        return objeto, True

    def busca_fabricante(self, nombre):
        """El Fabricante del catálogo que es ese nombre, sin dar de alta nada: el que casa con él como siempre
        (maquinas.catalogo: igual, o el más largo por el que empieza) o, si no, el único que se le parece
        (Fabricantes.parecidos: «Cisco Systems» para «Cisco», «Forti net» para «Fortinet»). None si no hay ninguno o
        si se parece a varios (entonces lo apunta en dudas: no se sabe cuál es)."""
        nombre = _limpio(nombre)
        if not nombre:
            return None
        catalogo = self.catalogos.fabricantes()
        encontrado = catalogo.busca(nombre)
        if encontrado is not None:
            return encontrado
        parecidos = catalogo.parecidos(nombre)
        if len(parecidos) > 1:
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
        """El SistemaOperativo de lo leído (lectura.Sistema) que no casa con el catálogo: el de su rama, el que ya
        está escrito de otra forma (fabricantes.rama_del_nombre: el más antiguo) o, si no hay ninguno, el dado de alta.
        None si lo leído no dice cuál es (fabricantes.sistema_nuevo)."""
        from maquinas.models import SistemaOperativo
        nuevo = F.sistema_nuevo(sistema)
        if nuevo is None:
            return None
        nombre, rama = nuevo
        catalogo = self.catalogos.sistemas()
        encontrado = catalogo.busca(nombre)
        if encontrado is not None:
            return encontrado
        suyo = F.familia_del_sistema(sistema).sistema
        de_la_rama = {id(o): o for texto, o in catalogo.exactos.items() if F.rama_del_nombre(texto, suyo) == rama}
        if de_la_rama:
            return min(de_la_rama.values(), key=lambda o: o.pk)
        fabricante = self.fabricante(F.fabricante_nuevo(sistema))
        so, _ = self._crea('sistema operativo', SistemaOperativo, {'nombre__iexact': nombre}, nombre=nombre,
                           familia=FIRMWARE, fabricante=fabricante, version=rama)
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
            modelos[_clave_modelo(nombre)] = modelo
        return modelo
