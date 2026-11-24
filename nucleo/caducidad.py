"""
Caducidad: lo común de lo que caduca (licencias, certificados). El estado (en vigor, caduca pronto, caducada o
retirada) se calcula con la fecha cada vez: no se guarda, así nunca se queda viejo. «Caduca pronto» es caducar en
los días de aviso de Ajustes (dias_aviso, 90 por defecto) o menos.
"""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from django.utils.functional import lazy
from django.utils.html import format_html

COLORES_SITUACION = {'vigente': 'green', 'pronto': 'orange', 'caducada': 'red', 'retirada': 'secondary'}


def dias_aviso():
    """Los días de aviso de Ajustes: lo que caduca en estos días o menos «caduca pronto» (una vez por petición)."""
    from .ajustes import leidos
    return leidos().dias_aviso


def situacion(caducidad, de_baja):
    """'vigente', 'pronto' (caduca en los días de aviso de Ajustes o menos), 'caducada' o 'retirada'."""
    if de_baja:
        return 'retirada'
    if caducidad is None:
        return 'vigente'
    hoy = timezone.localdate()
    if caducidad < hoy:
        return 'caducada'
    return 'pronto' if caducidad <= hoy + timedelta(days=dias_aviso()) else 'vigente'


def filtra_situacion(queryset, valor, campo_baja):
    """Filtra por estado sin guardarlo. 'renovar' = caducadas o que caducan pronto: lo que hay que mirar."""
    hoy = timezone.localdate()
    limite = hoy + timedelta(days=dias_aviso())
    if valor == 'retirada':
        return queryset.filter(**{campo_baja: True})
    activas = queryset.filter(**{campo_baja: False})
    if valor == 'caducada':
        return activas.filter(caducidad__lt=hoy)
    if valor == 'pronto':
        return activas.filter(caducidad__gte=hoy, caducidad__lte=limite)
    if valor == 'renovar':
        return activas.filter(caducidad__lte=limite)
    if valor == 'vigente':
        return activas.filter(Q(caducidad__isnull=True) | Q(caducidad__gt=limite))
    return queryset


def _por_renovar(caducada):
    return f'Por renovar ({caducada} o caduca en {dias_aviso()} días)'


# el texto se escribe al pintarlo: dice los días de aviso de ese momento, aunque las opciones se hayan sacado al
# cargar el filtro (sin leer la base al arrancar)
_por_renovar_al_pintar = lazy(_por_renovar, str)


def situaciones(modelo):
    """Opciones del filtro "Estado" de una lista, con los textos del modelo (caducada / caducado...). La de «Por
    renovar» dice los días de aviso de Ajustes cuando se pinta."""
    t = modelo.TEXTOS_ESTADO
    return [('renovar', _por_renovar_al_pintar(t['caducada'].lower())),
            ('vigente', t['vigente']), ('pronto', t['pronto']), ('caducada', t['caducada']), ('retirada', t['retirada'])]


def caducidad_html(obj):
    """Para las tablas: dd/mm/aaaa y, en gris, lo que falta (o desde cuándo está caducado)."""
    if obj.caducidad is None:
        # Django 6 ya no admite format_html() sin valores
        return format_html('<span class="text-secondary">{}</span>', 'No caduca')
    return format_html('{} <span class="text-secondary small">· {}</span>', f'{obj.caducidad:%d/%m/%Y}', obj.falta())


class Caduca:
    """
    Mezcla para los modelos con fecha de caducidad (campo `caducidad`) y una casilla de baja (CAMPO_BAJA).
    Da el estado calculado con sus textos y colores, lo que falta, y las consultas de lo que hay que renovar.
    """
    CAMPO_BAJA = 'retirada'
    TEXTOS_ESTADO = {}
    COLORES_ESTADO = COLORES_SITUACION

    @property
    def estado(self):
        return situacion(self.caducidad, getattr(self, self.CAMPO_BAJA))

    def get_estado_display(self):
        return self.TEXTOS_ESTADO[self.estado]

    def dias_para_caducar(self):
        return None if self.caducidad is None else (self.caducidad - timezone.localdate()).days

    def falta(self):
        """'faltan 20 días', 'caduca hoy', 'caducó hace 3 días' o '' si no caduca."""
        dias = self.dias_para_caducar()
        if dias is None:
            return ''
        if dias < 0:
            return f'caducó hace {-dias} día' + ('s' if dias != -1 else '')
        if dias == 0:
            return 'caduca hoy'
        return f'faltan {dias} día' + ('s' if dias != 1 else '')

    @classmethod
    def por_renovar(cls):
        return filtra_situacion(cls.objects.all(), 'renovar', cls.CAMPO_BAJA)

    @classmethod
    def caducadas(cls):
        return filtra_situacion(cls.objects.all(), 'caducada', cls.CAMPO_BAJA)
