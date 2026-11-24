from django.apps import AppConfig


class UbicacionesConfig(AppConfig):
    name = 'ubicaciones'
    verbose_name = 'Ubicaciones'

    def ready(self):
        # la plantilla «Ubicaciones» es la automática, con su «Dentro de» por ruta (importar.py)
        from importacion.reglas import REGLAS

        from .importar import ReglaUbicacion
        REGLAS.setdefault('ubicaciones.Ubicacion', ReglaUbicacion)
