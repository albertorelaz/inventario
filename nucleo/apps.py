from django.apps import AppConfig


class NucleoConfig(AppConfig):
    name = 'nucleo'
    verbose_name = 'Núcleo'

    def ready(self):
        from django.db.models import fields
        from django.db.models.signals import post_delete, post_migrate, post_save

        # la opción vacía de los desplegables: Django 6 pone «- Select an option -», que su catálogo en castellano aún
        # no traduce; la de siempre, como en los campos personalizados (models.py). Va aquí, como dice Django, antes de
        # crear ningún formulario (cada campo lee la etiqueta al crearse)
        fields.BLANK_CHOICE_LABEL = '---------'

        from maquinas.models import CategoriaMaquina
        from red.models import Segmento

        from .cuentas_bd import al_migrar
        from .models import Ajustes, CampoPersonalizado
        from .peticion import olvida
        # lo que se lee una vez por petición (peticion.py): si cambia, lo que se pinte después lo vuelve a leer
        for modelo in (Ajustes, CategoriaMaquina, CampoPersonalizado, Segmento):
            post_save.connect(olvida, sender=modelo, dispatch_uid=f'olvida_{modelo._meta.label}_guardado')
            post_delete.connect(olvida, sender=modelo, dispatch_uid=f'olvida_{modelo._meta.label}_borrado')
        # los permisos del escáner en la base (cuentas_bd.py), al día con las tablas al acabar cada migrate: una vez
        # (sender=self), no una por app
        post_migrate.connect(al_migrar, sender=self, dispatch_uid='nucleo_permisos_escaner')
