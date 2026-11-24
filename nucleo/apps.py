from django.apps import AppConfig


class NucleoConfig(AppConfig):
    name = 'nucleo'
    verbose_name = 'Núcleo'

    def ready(self):
        from django.db.models.signals import post_delete, post_save

        from maquinas.models import CategoriaMaquina
        from red.models import Segmento

        from .models import Ajustes, CampoPersonalizado
        from .peticion import olvida
        # lo que se lee una vez por petición (peticion.py): si cambia, lo que se pinte después lo vuelve a leer
        for modelo in (Ajustes, CategoriaMaquina, CampoPersonalizado, Segmento):
            post_save.connect(olvida, sender=modelo, dispatch_uid=f'olvida_{modelo._meta.label}_guardado')
            post_delete.connect(olvida, sender=modelo, dispatch_uid=f'olvida_{modelo._meta.label}_borrado')
