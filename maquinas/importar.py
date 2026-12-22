"""
La plantilla «Categorías de máquina» es la automática (sacada de su formulario: importacion/automaticas.py), con dos
cosas propias:

- Ya está en el inventario la que se llama igual sin mirar las mayúsculas ni las tildes: «portatil» es «Portátil»
  (como en la web, CategoriaMaquina.clean).
- «Se presta» vacía es la de su tipo: Sí en las de usuario; No en las demás. Un «Sí» o un «No»
  escritos se respetan. En «Altas y cambios», la celda vacía de una que ya está no la cambia.
- Un Excel de antes del tipo Comunicaciones y seguridad (maquinas 0017) trae «Dispositivo» en las categorías de red
  (Switch, Router...): la que ya está en el inventario con el tipo Comunicaciones y seguridad se queda en él, con un
  aviso, en vez de volver a Dispositivos. Para pasarla a Dispositivos, se cambia en la web.

La de los clústeres también es la automática, con su «Perfil de acceso» por su nombre: los perfiles no van en el
Excel, así que uno que no existe es un error en una hoja suelta y un aviso (y la celda no cuenta) en una importación
todo o nada (importacion.reglas.perfil_de_acceso, como en la hoja «Máquinas»). Lo mismo uno que no es de la API de un
hipervisor (un Excel de antes, con un clúster con un perfil de SNMP).

ReglaCategoriaMaquina y ReglaCluster se registran en importacion.reglas.REGLAS al arrancar la aplicación (apps.py).
"""
from importacion import valores as v
from importacion.automaticas import ReglaFormulario
from importacion.reglas import no_vale_en_un_cluster, perfil_de_acceso, permiso_del_perfil

from .models import CategoriaMaquina, TipoCategoria


class ReglaCategoriaMaquina(ReglaFormulario):
    def datos(self, l):
        datos, pendientes, crear = super().datos(l)
        self._sigue_en_comunicaciones(l, datos)
        if 'se_presta' in self.columnas and v.vacio(l.fila.datos.get('se_presta')):
            datos['se_presta'] = 'on' if CategoriaMaquina.se_presta_de(datos.get('tipo')) else ''
        return datos, pendientes, crear

    @staticmethod
    def _sigue_en_comunicaciones(l, datos):
        """«Dispositivo» en una que ya está en Comunicaciones y seguridad (un Excel de antes de ese tipo): se queda."""
        if datos.get('tipo') != TipoCategoria.DISPOSITIVO:
            return
        nombre = v.texto(datos.get('nombre'))
        if nombre and CategoriaMaquina.objects.filter(nombre__unaccent__iexact=nombre,
                                                      tipo=TipoCategoria.RED).exists():
            datos['tipo'] = TipoCategoria.RED.value
            l.aviso(f'Tipo: «{nombre}» ya es de «{TipoCategoria.RED.label}» y se queda ahí (en los Excel de antes, '
                    'los equipos de red eran «Dispositivo»). Para pasarla a Dispositivos, cámbiala en la web.')

    def ya_esta(self, formulario, pendientes):
        existente = super().ya_esta(formulario, pendientes)
        if existente is not None or 'nombre' not in self.natural:
            return existente
        nombre = v.texto(formulario['nombre'].data)
        return CategoriaMaquina.objects.filter(nombre__unaccent__iexact=nombre).order_by('pk').first() if nombre else None


class ReglaCluster(ReglaFormulario):
    def datos(self, l):
        if 'perfil_de_acceso' in self.columnas:
            # el que no existe o no es de un hipervisor: error de la celda o, todo o nada, aviso y no cuenta
            perfil_de_acceso(self, l, no_vale=no_vale_en_un_cluster)
        return super().datos(l)

    def comprueba(self, l):
        # el perfil de uno nuevo, solo quien puede cambiar los perfiles (como en la web: ClusterFormulario)
        resultado = super().comprueba(l)
        objeto = l.r.datos.get('objeto')
        if getattr(l.r, 'existente', None) is None and objeto is not None and objeto.perfil_de_acceso_id:
            permiso_del_perfil(self, l)
        return resultado

    def cambios(self, l, existente, d):
        # ponerlo, cambiarlo o quitarlo en uno que ya está, lo mismo
        salida = super().cambios(l, existente, d)
        if any(c.campo == 'perfil_de_acceso' for c in salida):
            permiso_del_perfil(self, l)
        return [] if l.r.errores else salida
