from django.apps import AppConfig


class ConexionesConfig(AppConfig):
    name = 'conexiones'
    verbose_name = 'Conexiones'

    def ready(self):
        from . import borrar  # noqa: F401  lo que pasa al borrar un puerto
