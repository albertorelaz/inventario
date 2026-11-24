from django.apps import AppConfig


class AccesosConfig(AppConfig):
    name = 'accesos'
    verbose_name = 'Accesos'
    default_auto_field = 'django.db.models.BigAutoField'

    def ready(self):
        from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed

        from . import senales
        user_login_failed.connect(senales.entrada_fallida, dispatch_uid='accesos_entrada_fallida')
        user_logged_in.connect(senales.entrada, dispatch_uid='accesos_entrada')
        user_logged_out.connect(senales.salida, dispatch_uid='accesos_salida')
