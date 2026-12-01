from django.apps import AppConfig


class PerifericosConfig(AppConfig):
    name = 'perifericos'
    verbose_name = 'Periféricos'

    def ready(self):
        from django.db.models.signals import post_delete, post_save

        from nucleo.peticion import olvida

        from .models import TipoPeriferico
        # los tipos se leen una vez por petición (nucleo.peticion.tipos_de_periferico: el menú, los títulos): si
        # cambian, lo que se pinte después lo vuelve a leer
        post_save.connect(olvida, sender=TipoPeriferico, dispatch_uid='olvida_perifericos.TipoPeriferico_guardado')
        post_delete.connect(olvida, sender=TipoPeriferico, dispatch_uid='olvida_perifericos.TipoPeriferico_borrado')
