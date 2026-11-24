"""
Registro de accesos: cada entrada, buena o fallida, con el usuario escrito, la IP del navegador y la hora (ENS
op.acc.6 y op.exp.8). Sirve para bloquear a quien prueba contraseñas (bloqueo.py) y para decirle a cada uno, al
entrar, cuándo fue su último acceso y cuántos intentos fallidos ha habido con su usuario desde entonces. Lo mismo va
también, línea a línea, al registro de la aplicación (el logger «nucleo.acceso»: senales.py). No es parte del
inventario: ni se exporta ni se importa, y una fila se borra sola al cumplir DIAS_QUE_SE_GUARDA.
"""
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
