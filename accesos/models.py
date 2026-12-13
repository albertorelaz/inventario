"""
Registro de accesos: cada entrada, buena o fallida, con el usuario escrito, la IP del navegador y la hora (ENS
op.acc.6 y op.exp.8). Sirve para bloquear a quien prueba contraseñas (bloqueo.py) y para decirle a cada uno, al
entrar, cuándo fue su último acceso y cuántos intentos fallidos ha habido con su usuario desde entonces. Lo mismo va
también, línea a línea, al registro de la aplicación (el logger «nucleo.acceso»: senales.py). No es parte del
inventario: ni se exporta ni se importa, y una fila se borra sola al cumplir DIAS_QUE_SE_GUARDA.

Aquí también el doble factor de cada cuenta (DobleFactor, accesos/doble_factor.py).
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

DIAS_QUE_SE_GUARDA = 365


class Acceso(models.Model):
    usuario = models.CharField('usuario', max_length=150, db_index=True,
                               help_text='El que se escribió al entrar (exista o no esa cuenta).')
    ip = models.GenericIPAddressField('IP', null=True, blank=True)
    fecha = models.DateTimeField('fecha', default=timezone.now, db_index=True)
    correcto = models.BooleanField('correcto', default=False, help_text='Entró (si no, la contraseña no valía o '
                                                                         'estaba bloqueado).')
    navegador = models.CharField('navegador', max_length=200, blank=True)

    class Meta:
        verbose_name = 'acceso'
        verbose_name_plural = 'registro de accesos'
        ordering = ['-fecha']
        indexes = [models.Index(fields=['usuario', 'ip', 'fecha'], name='accesos_usuario_ip_fecha')]

    def __str__(self):
        return f'{self.usuario} desde {self.ip or "?"} ({"bien" if self.correcto else "fallido"})'


class DobleFactor(models.Model):
    """
    El doble factor de una cuenta (accesos/doble_factor.py): el secreto de su aplicación del móvil y sus códigos de
    recuperación. Mientras no se confirma con un código del móvil (activo=False), es solo el alta a medias y no cuenta.

    - El secreto va cifrado con la clave del servidor (INVENTARIO_CLAVE_CIFRADO, descubrimiento/cifrado.py).
    - ultimo_paso: el último paso de 30 segundos que se usó; un código ya usado no vuelve a valer (accesos/totp.py).
    - De los códigos de recuperación solo se guarda su huella (SHA-256 con la sal de la cuenta): se enseñan una vez, al
      hacerlos, y cada uno vale una sola vez. Al usarse, sale de la lista.
    - El alta a medias es de la sesión que la empezó (marca): otra sesión de la misma cuenta no ve su secreto.
    Sin historial (el secreto no se copia a ningún sitio): lo que pasa (activar, quitar, usar un código de
    recuperación) va al registro de la aplicación.
    """
    # DB_CASCADE: al borrar una cuenta, lo borra la base (también si se vuelve atrás a una versión que no conoce
    # esta tabla y no lo borraría ella)
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.DB_CASCADE, related_name='doble_factor',
                                   verbose_name='usuario')
    secreto = models.TextField('secreto', editable=False)        # cifrado
    activo = models.BooleanField('activo', default=False)
    activado = models.DateTimeField('activado', null=True, blank=True)
    ultimo_paso = models.BigIntegerField('último paso usado', null=True, blank=True, editable=False)
    sal = models.CharField('sal', max_length=32, blank=True, editable=False)
    codigos = models.JSONField('códigos de recuperación', default=list, blank=True, editable=False)
    # del alta a medias: la huella de la marca que guarda en su sesión quien la empezó. Solo esa sesión vuelve a ver
    # el secreto y lo puede confirmar; otra (quien sepa la contraseña, por ejemplo) recibe uno nuevo
    marca = models.CharField('marca del alta', max_length=64, blank=True, editable=False)

    class Meta:
        verbose_name = 'doble factor'
        verbose_name_plural = 'doble factor'
        ordering = ['usuario__username']

    def __str__(self):
        return f'Doble factor de {self.usuario}'
