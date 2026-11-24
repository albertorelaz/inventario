from django.apps import AppConfig


class DescubrimientoConfig(AppConfig):
    name = 'descubrimiento'
    verbose_name = 'Descubrimiento'

    def ready(self):
        from . import senales  # noqa: F401  (las señales se conectan al importarlas)
