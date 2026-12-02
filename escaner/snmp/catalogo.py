"""
Lo que da de alta una lectura (por SNMP o por la API de un cortafuegos) en los catálogos de sistemas operativos,
modelos de equipo y fabricantes, cuando lo leído no casa con ninguno: «el SNMP manda». Lo usa
aplica.datos_de_la_maquina, para enlazar la máquina con lo dado de alta en vez de dejar el dato como estaba.

- Solo después de buscarlo como siempre (aplica.sistema_de y aplica.modelo_de, con maquinas/catalogo.py: sin mirar
  mayúsculas, tildes ni espacios, por los «Textos que lo identifican» del fabricante o del sistema operativo y, en los
  modelos, también por su part number y por los otros nombres del mismo modelo). Solo si no casa con ninguno.
- Solo con lo que tiene la forma de lo que es (fabricantes.sistema_nuevo, modelo_nuevo y fabricante_nuevo): nunca con
  lo vacío, «Unknown», «To be filled by O.E.M.», solo cifras, el nombre del equipo o su nº de serie.
- El sistema operativo, uno por rama (la versión mayor y la menor: «FortiOS 7.4», con su versión «7.4», familia
  Firmware y su fabricante), como los del catálogo: el fin de soporte es de la rama. Una lectura con otra rama da de
  alta (o encuentra) la suya y cambia la máquina; con otra versión de la misma rama, nada.
- El modelo, con el fabricante que casa con lo leído o, si no casa ninguno, el dado de alta (el fabricante solo se da
  de alta para el modelo o el sistema operativo que lo necesita, nunca suelto).
- Cada alta sale en su historial firmada como la lectura («SNMP» o «API»), con el motivo «Creado por la lectura de
  «fw-sede»». Si otro lo ha dado de alta a la vez (la restricción única), se usa ese.
- Lo dado de alta entra en los catálogos de la ronda (aplica.Catalogos): la siguiente máquina ya lo encuentra.
"""
import pghistory
from django.db import IntegrityError, transaction

from . import fabricantes as F

FIRMWARE = 'firmware'       # maquinas.models.Familia: FortiOS, FortiWeb y PAN-OS son el firmware de un equipo de red


class Altas:
    """Las altas en los catálogos de la lectura de una máquina. creados = [(qué, objeto)], en el orden en que se han
    dado de alta: ('fabricante', <Fabricante Fortinet>), ('sistema operativo', <SistemaOperativo FortiOS 7.4>)..."""

    def __init__(self, maquina, origen, catalogos):
        self.maquina, self.origen, self.catalogos = maquina, origen, catalogos
        self.creados = []

    def texto(self):
        """'Nuevo en los catálogos: el fabricante «Fortinet» y el sistema operativo «FortiOS 7.4».' ('' si nada)."""
        if not self.creados:
            return ''
        partes = [f'el {que} «{objeto}»' for que, objeto in self.creados]
        juntas = f'{", ".join(partes[:-1])} y {partes[-1]}' if len(partes) > 1 else partes[0]
        return f'Nuevo en los catálogos: {juntas}.'

    def _crea(self, que, modelo, busca, **datos):
        """(el objeto, nuevo): el dado de alta, firmado como la lectura; si otro lo ha dado de alta a la vez, el que
        hay (busca: cómo encontrarlo)."""
        motivo = f'Creado por la lectura de «{self.maquina}»'[:500]
        try:
            with transaction.atomic(), pghistory.context(usuario=self.origen.autor, motivo=motivo):
                objeto = modelo.objects.create(**datos)
        except IntegrityError:
            return modelo.objects.filter(**busca).order_by('pk').first(), False
        self.creados.append((que, objeto))
        return objeto, True

    def fabricante(self, nombre):
        """El Fabricante del catálogo que casa con ese nombre o, si no hay ninguno, el dado de alta con él. None si no
        hay nombre."""
        from maquinas.models import Fabricante
        nombre = ' '.join(str(nombre or '').split())[:100]
        if not nombre:
            return None
        catalogo = self.catalogos.fabricantes()
        encontrado = catalogo.busca(nombre)
        if encontrado is not None:
            return encontrado
        fabricante, nuevo = self._crea('fabricante', Fabricante, {'nombre__iexact': nombre}, nombre=nombre)
        if nuevo:
            catalogo.anade(fabricante)
        return fabricante

    def sistema(self, sistema):
        """El SistemaOperativo de lo leído (lectura.Sistema) que no casa con el catálogo: el de su rama, dado de alta
        si no está. None si lo leído no dice cuál es (fabricantes.sistema_nuevo)."""
        from maquinas.models import SistemaOperativo
        nuevo = F.sistema_nuevo(sistema)
        if nuevo is None:
            return None
        nombre, rama = nuevo
        catalogo = self.catalogos.sistemas()
        encontrado = catalogo.busca(nombre)
        if encontrado is not None:
            return encontrado
        fabricante = self.fabricante(F.fabricante_nuevo(sistema))
        so, creado = self._crea('sistema operativo', SistemaOperativo, {'nombre__iexact': nombre}, nombre=nombre,
                                familia=FIRMWARE, fabricante=fabricante, version=rama)
        if creado:
            catalogo.anade(so)
        return so

    def modelo(self, sistema, suyo=None):
        """El Modelo de lo leído que no casa con el catálogo, dado de alta con su fabricante: suyo (el del catálogo que
        casa con lo leído) o, si no hay, el que se da de alta (fabricantes.fabricante_nuevo). None si lo leído no tiene
        la forma de un modelo o no se sabe su fabricante."""
        from maquinas.models import Modelo

        from .aplica import _clave_modelo
        nombre = F.modelo_nuevo(sistema)[:100]
        if not nombre:
            return None
        fabricante = suyo or self.fabricante(F.fabricante_nuevo(sistema))
        if fabricante is None:
            return None
        modelos = self.catalogos.modelos(fabricante)
        if _clave_modelo(nombre) in modelos:
            return modelos[_clave_modelo(nombre)]
        modelo, creado = self._crea('modelo', Modelo, {'fabricante': fabricante, 'nombre__iexact': nombre},
                                    fabricante=fabricante, nombre=nombre)
        if creado:
            modelos[_clave_modelo(nombre)] = modelo
        return modelo
