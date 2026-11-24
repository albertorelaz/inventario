from django.apps import AppConfig


class PersonasConfig(AppConfig):
    name = 'personas'
    verbose_name = 'Personas'

    def ready(self):
        # al crear una cuenta o cambiarle el usuario, se enlaza sola con su persona
        from django.contrib.auth import get_user_model
        from django.db.models.signals import post_save, pre_save

        from . import cuentas
        pre_save.connect(cuentas.antes_de_guardar, sender=get_user_model(), dispatch_uid='personas.cuentas.antes')
        post_save.connect(cuentas.al_guardar, sender=get_user_model(), dispatch_uid='personas.cuentas.despues')
        # la plantilla «Grupos de personas» es la automática, con su «Dentro de» por ruta (importar.py)
        from importacion.reglas import REGLAS

        from .importar import ReglaGrupo
        REGLAS.setdefault('personas.GrupoContactos', ReglaGrupo)
