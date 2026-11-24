"""
Cada fichero (Excel o CSV) que se sube para cargar datos se guarda tal cual: se comprueba al subirlo, se vuelve a comprobar al
importarlo (por si el inventario ha cambiado entretanto) y luego queda constancia de quién lo cargó, cuándo y qué
se creó o cambió con él. El fichero en sí (lleva datos personales) se borra al importarlo o descartarlo, y los que se
quedan sin importar se descartan solos a los DIAS_SIN_IMPORTAR días.

Modo: «Solo altas» (el de siempre: lo que ya está no se toca) o «Altas y cambios»
(lo que ya está se cambia con lo que traiga el fichero), elegido al subirlo. Un Excel de varias hojas en una
instalación con datos, en la revisión: «Fusionar»
(es «Altas y cambios») o «Sobrescribir» (solo un superusuario: se borra el inventario y se carga el Excel, en la misma
transacción y con una copia cifrada antes; sobrescribir.py). Las cabeceras que no son de la plantilla
bloquean su hoja hasta marcarlas «ignorar» en la revisión: lo marcado se guarda aquí (ignoradas). Lo que se sube desde
una lista filtrada lleva lo que fijan sus filtros (fijos).

Entidad: de qué plantilla son sus hojas, su clave, o «varias» si son de más de una; es_global: si fue una importación
global (un Excel con más de una hoja de plantilla, todo o nada). Se apuntan al subirla y se ponen al día al importarla
(con lo que de verdad se ha leído).
"""
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone


class Importacion(models.Model):
    class Estado(models.TextChoices):
        COMPROBADA = 'comprobada', 'Sin importar'
        HECHA = 'hecha', 'Importada'
        DESCARTADA = 'descartada', 'Descartada'

    class Modo(models.TextChoices):
        ALTAS = 'altas', 'Solo altas'
        CAMBIOS = 'cambios', 'Altas y cambios'
        SOBRESCRIBIR = 'sobrescribir', 'Sobrescribir'

    COLORES = {'comprobada': 'yellow', 'hecha': 'green', 'descartada': 'secondary'}
    DIAS_SIN_IMPORTAR = 30
    VARIAS = 'varias'           # entidad de las de más de una plantilla

    fichero = models.CharField('fichero', max_length=255)
    # un CSV es una sola hoja: la plantilla que se eligió al subirlo (vacía en los Excel)
    plantilla = models.CharField('plantilla', max_length=60, blank=True)
    # la clave de la plantilla de sus hojas, o «varias»
    entidad = models.CharField('entidad', max_length=60, default=VARIAS,
                               help_text='De qué plantilla son sus hojas (su clave), o «varias» si son de más de una.')
    es_global = models.BooleanField('importación global', default=False,
                                    help_text='Un Excel con más de una hoja de plantilla: todo o nada.')
    contenido = models.BinaryField('contenido')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                related_name='importaciones', verbose_name='subida por')
    subida = models.DateTimeField('subida', default=timezone.now)
    estado = models.CharField('estado', max_length=12, choices=Estado.choices, default=Estado.COMPROBADA)
    modo = models.CharField('modo', max_length=12, choices=Modo.choices, default=Modo.ALTAS,
                            help_text='Solo altas: lo que ya está no se toca. Altas y cambios: también se cambia. '
                                      'Sobrescribir: se borra el inventario y se carga el Excel.')
    importada = models.DateTimeField('importada', null=True, blank=True)
    resultado = models.JSONField('resultado', default=dict, blank=True)
    # {hoja: [cabeceras]}: las que no son de la plantilla y se marcaron «ignorar» en la revisión
    ignoradas = models.JSONField('cabeceras ignoradas', default=dict, blank=True,
                                 help_text='Por hoja, las cabeceras que no son de la plantilla marcadas «ignorar» al '
                                           'revisar: no se leen.')
    # {clave de la plantilla: {campo: texto}}: lo que fija la lista filtrada desde la que se subió
    fijos = models.JSONField('valores fijos', default=dict, blank=True,
                             help_text='Subida desde una lista filtrada: lo que sus filtros ponen en todas las filas '
                                       'de la hoja de su plantilla.')

    NO_SE_IMPORTA = True        # la rellena la propia aplicación: solo se exporta

    class Meta:
        ordering = ['-subida']
        verbose_name = 'importación'
        verbose_name_plural = 'importaciones'

    def __str__(self):
        return f'{self.fichero} ({self.subida:%d/%m/%Y %H:%M})'

    def get_absolute_url(self):
        return reverse('importacion:revision', args=[self.pk])

    @property
    def color(self):
        return self.COLORES.get(self.estado, 'secondary')

    @property
    def entidad_texto(self):
        """La entidad como se ve: el nombre de la hoja de su plantilla («Sedes»), «Varias» o, si la plantilla ya no
        existe (una categoría borrada), su clave."""
        return entidad_texto(self.entidad)

    @staticmethod
    def entidad_de(claves):
        """La entidad de unas hojas (las claves de sus plantillas): la de todas, o «varias»."""
        claves = set(claves)
        return claves.pop() if len(claves) == 1 else Importacion.VARIAS

    @property
    def resumen(self):
        """El resultado en pocas palabras («3 altas · 1 cambio · 2 con errores»), solo de las importadas."""
        if self.estado != self.Estado.HECHA:
            return ''
        r = self.resultado or {}
        partes = [f'{r.get("creadas", 0)} alta{"s" if r.get("creadas", 0) != 1 else ""}']
        if borradas := self.borradas:
            partes.insert(0, f'{borradas} borrada{"s" if borradas != 1 else ""}')
        for clave, una, varias in (('cambiadas', 'cambio', 'cambios'), ('completadas', 'completada', 'completadas'),
                                   ('existentes', 'ya estaba', 'ya estaban'), ('errores', 'con errores', 'con errores')):
            if r.get(clave):
                partes.append(f'{r[clave]} {una if r[clave] == 1 else varias}')
        return ' · '.join(partes)

    @property
    def borradas(self):
        """Las filas que borró al sobrescribir (0 si no sobrescribió)."""
        return sum(n for _, n in (self.resultado or {}).get('borradas', ()))

    def descarta(self):
        self.estado, self.contenido = self.Estado.DESCARTADA, b''
        self.save(update_fields=['estado', 'contenido'])

    @classmethod
    def descarta_antiguas(cls, ahora=None):
        """Las que llevan más de DIAS_SIN_IMPORTAR días sin importar se descartan (y se borra su fichero). Lo hace
        la limpieza diaria (importacion/limpiezas.py) y, por si no está en marcha, la página de importar. Devuelve
        cuántas."""
        limite = (ahora or timezone.now()) - timedelta(days=cls.DIAS_SIN_IMPORTAR)
        return cls.objects.filter(estado=cls.Estado.COMPROBADA, subida__lt=limite).update(
            estado=cls.Estado.DESCARTADA, contenido=b'')


def entidad_texto(entidad):
    """Cómo se ve una entidad (Importacion.entidad): el nombre de la hoja de su plantilla, «Varias» o la clave."""
    if entidad == Importacion.VARIAS:
        return 'Varias'
    from .plantillas import por_clave
    p = por_clave(entidad)
    return p.hoja if p is not None else entidad
