"""
Las sondas: una máquina pequeña (una VM con Docker) en un segmento al que no llega el escáner del servidor central. Lee
la red de sus segmentos con la misma imagen y las mismas funciones que el escáner (docker/sonda, manage.py sonda) y
manda lo leído al central por HTTPS (sondas/api.py), que lo apunta como si lo hubiera leído él (sondas/aplica.py).

- Sonda: su nombre, si está revocada y lo último que se sabe de ella (cuándo se conectó, desde qué IP, con qué
  versión, su último informe y cuántos se han rechazado).
- SegmentoDeSonda: qué segmentos lee cada una. Un segmento, de una sola sonda; el escáner del central no lo recorre
  mientras esté asignado (también si la sonda está revocada: así no se mezclan dos que lo ven desde sitios distintos).
- TokenSonda: la huella SHA-256 de su token, nunca el token (se enseña una vez, al darla de alta o cambiarlo). Va
  aparte para que la cuenta del escáner, que lee las sondas, no lea las huellas (nucleo/cuentas_bd.py: NO_LEE).
- ReporteSonda: cada informe tal y como ha llegado (ya comprobado y sin lo que no es de sus segmentos), comprimido,
  hasta que el descubrimiento lo apunta (manage.py informes_sondas) y lo que salió de apuntarlo.
"""
from django.db import models

from nucleo.historial import seguir


@seguir('ultima_conexion', 'ultima_ip', 'version', 'ultimo_informe', 'ultima_configuracion', 'rechazados',
        'ultimo_rechazo')
class Sonda(models.Model):
    nombre = models.CharField('nombre', max_length=60, unique=True,
                              help_text='Para reconocerla: el sitio o el segmento que lee (por ejemplo, «Almacén»).')
    descripcion = models.CharField('descripción', max_length=200, blank=True)
    creada = models.DateTimeField('dada de alta', auto_now_add=True)
    revocada = models.DateTimeField('revocada', null=True, blank=True,
                                    help_text='Desde cuándo no se acepta su token. No se puede deshacer: para volver '
                                              'a usarla, cambia el token.')
    token_creado = models.DateTimeField('token creado', null=True, blank=True)
    ultima_conexion = models.DateTimeField('última conexión', null=True, blank=True)
    ultima_ip = models.GenericIPAddressField('desde la IP', null=True, blank=True)
    version = models.CharField('versión', max_length=200, blank=True)
    ultima_configuracion = models.DateTimeField('última configuración', null=True, blank=True)
    ultimo_informe = models.DateTimeField('último informe', null=True, blank=True)
    rechazados = models.PositiveIntegerField('informes rechazados', default=0)
    ultimo_rechazo = models.CharField('último rechazo', max_length=200, blank=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'sonda'
        verbose_name_plural = 'sondas'

    def __str__(self):
        return self.nombre

    @property
    def autor(self):
        """Así firma en el historial lo que se apunta de sus informes."""
        return f'Sonda {self.nombre}'[:150]

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse('sondas:ficha', args=[self.pk])


class SegmentoDeSonda(models.Model):
    sonda = models.ForeignKey(Sonda, models.CASCADE, related_name='asignados', verbose_name='sonda')
    segmento = models.OneToOneField('red.Segmento', models.CASCADE, related_name='sonda_asignada',
                                    verbose_name='segmento')

    class Meta:
        ordering = ['segmento__red']
        verbose_name = 'segmento de una sonda'
        verbose_name_plural = 'segmentos de las sondas'

    def __str__(self):
        return f'{self.segmento} ({self.sonda})'


class TokenSonda(models.Model):
    sonda = models.OneToOneField(Sonda, models.CASCADE, related_name='token', verbose_name='sonda')
    huella = models.CharField('huella SHA-256', max_length=64, unique=True)
    creado = models.DateTimeField('creado')

    class Meta:
        verbose_name = 'token de una sonda'
        verbose_name_plural = 'tokens de las sondas'

    def __str__(self):
        return f'Token de {self.sonda}'


class TipoInforme(models.TextChoices):
    BARRIDO = 'barrido', 'Barrido de IPs'
    PUERTOS = 'puertos', 'Escaneo de puertos'


class EstadoInforme(models.TextChoices):
    PENDIENTE = 'pendiente', 'Pendiente'
    APLICADO = 'aplicado', 'Apuntado'
    ERROR = 'error', 'Con error'
    DESCARTADO = 'descartado', 'Descartado'


class ReporteSonda(models.Model):
    sonda = models.ForeignKey(Sonda, models.CASCADE, related_name='informes', verbose_name='sonda')
    recibido = models.DateTimeField('recibido', db_index=True)
    tipo = models.CharField('tipo', max_length=10, choices=TipoInforme.choices)
    version = models.CharField('versión', max_length=200, blank=True)
    contenido = models.BinaryField('contenido (JSON comprimido)')
    tamano = models.PositiveIntegerField('tamaño (bytes sin comprimir)', default=0)
    estado = models.CharField('estado', max_length=10, choices=EstadoInforme.choices, default=EstadoInforme.PENDIENTE,
                              db_index=True)
    procesado = models.DateTimeField('apuntado', null=True, blank=True)
    descartados = models.PositiveIntegerField('datos descartados', default=0,
                                              help_text='Lo que traía de fuera de sus segmentos: no se apunta.')
    errores = models.TextField('errores', blank=True)
    resumen = models.TextField('resumen', blank=True)

    class Meta:
        ordering = ['-recibido', '-pk']
        verbose_name = 'informe de una sonda'
        verbose_name_plural = 'informes de las sondas'
        indexes = [models.Index(fields=['sonda', 'recibido'], name='informe_sonda_recibido')]

    def __str__(self):
        return f'{self.get_tipo_display()} de {self.sonda} ({self.recibido:%d/%m/%Y %H:%M})'
