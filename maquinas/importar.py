"""
La plantilla «Categorías de máquina» es la automática (sacada de su formulario: importacion/automaticas.py), con dos
cosas propias:

- Ya está en el inventario la que se llama igual sin mirar las mayúsculas ni las tildes: «portatil» es «Portátil»
  (como en la web, CategoriaMaquina.clean).
- «Se presta» vacía es la de su tipo: Sí en las de usuario; No en las de servidor y dispositivo. Un «Sí» o un «No»
  escritos se respetan. En «Altas y cambios», la celda vacía de una que ya está no la cambia.

La de los clústeres también es la automática, con su «Perfil de acceso» por su nombre: los perfiles no van en el
Excel, así que uno que no existe es un error en una hoja suelta y un aviso (y la celda no cuenta) en una importación
todo o nada (importacion.reglas.perfil_de_acceso, como en la hoja «Máquinas»).

ReglaCategoriaMaquina y ReglaCluster se registran en importacion.reglas.REGLAS al arrancar la aplicación (apps.py).
"""
from importacion import valores as v
from importacion.automaticas import ReglaFormulario
from importacion.reglas import perfil_de_acceso

from .models import CategoriaMaquina


class ReglaCategoriaMaquina(ReglaFormulario):
    def datos(self, l):
        datos, pendientes, crear = super().datos(l)
        if 'se_presta' in self.columnas and v.vacio(l.fila.datos.get('se_presta')):
            datos['se_presta'] = 'on' if CategoriaMaquina.se_presta_de(datos.get('tipo')) else ''
        return datos, pendientes, crear

    def ya_esta(self, formulario, pendientes):
        existente = super().ya_esta(formulario, pendientes)
        if existente is not None or 'nombre' not in self.natural:
            return existente
        nombre = v.texto(formulario['nombre'].data)
        return CategoriaMaquina.objects.filter(nombre__unaccent__iexact=nombre).order_by('pk').first() if nombre else None


class ReglaCluster(ReglaFormulario):
    def datos(self, l):
        if 'perfil_de_acceso' in self.columnas:
            perfil_de_acceso(self, l)       # el que no existe: error de la celda o, todo o nada, aviso y no cuenta
        return super().datos(l)
