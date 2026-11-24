"""
Periféricos de los puestos de trabajo (monitores, cámaras, micrófonos…): de qué modelo son, quién los usa y
dónde están. Se asignan solo a usuarios, nunca a máquinas (lo decidió el usuario el 09/10).
Una sola tabla con un tipo, como las máquinas: el menú "Periféricos" tiene una opción por tipo.
"""
from decimal import Decimal

from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.db import models

from nucleo import iconos
from nucleo.historial import seguir
from nucleo.models import Base


class TipoPeriferico(models.TextChoices):
    MONITOR = 'monitor', 'Monitor'
    CAMARA = 'camara', 'Cámara'
    MICROFONO = 'microfono', 'Micrófono'
    OTRO = 'otro', 'Otro'


class EstadoPeriferico(models.TextChoices):
    EN_USO = 'en_uso', 'En uso'
    ALMACEN = 'almacen', 'En almacén'
    AVERIADO = 'averiado', 'Averiado'
    RETIRADO = 'retirado', 'Retirado'


@seguir()
class Periferico(Base):
    tipo = models.CharField('tipo', max_length=10, choices=TipoPeriferico.choices, default=TipoPeriferico.MONITOR)
    modelo = models.ForeignKey('maquinas.Modelo', models.PROTECT, null=True, blank=True, related_name='perifericos',
                               verbose_name='modelo', help_text='Del catálogo de modelos (lleva el fabricante).')
    num_inventario = models.CharField('nº de inventario', max_length=50, blank=True)
    num_serie = models.CharField('nº de serie', max_length=100, blank=True)
    estado = models.CharField('estado', max_length=10, choices=EstadoPeriferico.choices, default=EstadoPeriferico.EN_USO)
    conexiones = ArrayField(models.CharField(max_length=30), verbose_name='conexiones', blank=True, default=list,
                            help_text='Separadas por comas: HDMI, DisplayPort, USB-C, VGA, jack…')
    # solo monitores
    pulgadas = models.DecimalField('pulgadas', max_digits=4, decimal_places=1, null=True, blank=True)
    resolucion = models.CharField('resolución', max_length=20, blank=True, help_text='Por ejemplo 1920×1080.')
    # quién lo usa y dónde está
    usuario = models.ForeignKey('personas.Contacto', models.SET_NULL, null=True, blank=True, related_name='perifericos',
                                verbose_name='usuario', help_text='La persona que lo usa. Vacío si está en el almacén.')
    ubicacion = models.ForeignKey('ubicaciones.Ubicacion', models.PROTECT, null=True, blank=True,
                                  related_name='perifericos', verbose_name='ubicación')
    fecha_compra = models.DateField('fecha de compra', null=True, blank=True)
    fin_garantia = models.DateField('fin de garantía', null=True, blank=True)
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='perifericos', verbose_name='etiquetas')

    URL = ''
    ICONO = 'ti-devices'
    MENU_POR_TIPO = True
    COLORES_ESTADO = {'en_uso': 'green', 'almacen': 'purple', 'averiado': 'red', 'retirado': 'secondary'}
    # la ubicación con su sede: la lista la enseña con ella delante
    RELACIONADOS = ('modelo__fabricante', 'usuario', 'ubicacion__sede')

    class Meta:
        ordering = ['tipo', 'modelo__nombre', 'num_inventario', 'num_serie']
        verbose_name = 'periférico'
        verbose_name_plural = 'periféricos'

    def __str__(self):
        texto = self.get_tipo_display()
        if self.modelo_id:
            texto += f' {self.modelo}'
        identificador = self.num_inventario or self.num_serie
        if identificador:
            return f'{texto} · {identificador}'
        return f'{texto} #{self.pk}' if self.pk else texto

    def icono(self):
        """(icono, color): el de su tipo (un micrófono, una webcam...)."""
        return iconos.PERIFERICOS.get(self.tipo, self.ICONO), None

    def caracteristicas(self):
        """Para las listas: «24″ · 1920×1080» en los monitores."""
        partes = []
        if self.pulgadas:
            # de la base llega Decimal('24.0'): sin normalizar se vería «24.0″»
            partes.append(f'{Decimal(str(self.pulgadas)).normalize():f}″')
        if self.resolucion:
            partes.append(self.resolucion)
        return ' · '.join(partes)

    def clean(self):
        self.num_inventario = self.num_inventario.strip()
        self.num_serie = self.num_serie.strip()
        self.conexiones = [c.strip() for c in self.conexiones or [] if c.strip()]
        if self.fecha_compra and self.fin_garantia and self.fin_garantia < self.fecha_compra:
            raise ValidationError({'fin_garantia': 'La garantía acaba antes de la compra.'})
