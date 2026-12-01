from django.apps import AppConfig


class ConexionesConfig(AppConfig):
    name = 'conexiones'
    verbose_name = 'Conexiones'

    def ready(self):
        from . import borrar  # noqa: F401  lo que pasa al borrar un puerto
        # en las fichas de las ubicaciones y las sedes, la fila «Mapa de red» con el enlace al mapa
        from nucleo.ficha import CAMPOS_DE_FUERA

        from . import mapa
        for etiqueta, funcion in (('ubicaciones.Ubicacion', mapa.fila_ubicacion), ('ubicaciones.Sede', mapa.fila_sede)):
            if funcion not in CAMPOS_DE_FUERA[etiqueta]:
                CAMPOS_DE_FUERA[etiqueta].append(funcion)
