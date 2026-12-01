"""
Periféricos de los puestos de trabajo (monitores, cámaras, micrófonos…): de qué modelo son, quién es su responsable
(normalmente quien lo usa) o su departamento, a qué máquina están conectados (el PC de un puesto, de un carro o de una
sala, si se quiere), dónde están, a quién se compraron y cuándo se vieron por última vez en un recuento.
Una sola tabla con un tipo, como las máquinas: el menú "Periféricos" tiene una opción por tipo.
Los tipos son un catálogo de cada organización (TipoPeriferico: Monitor, Cámara, Micrófono y Otro en una instalación
nueva), con su plural, su icono, su sitio en el menú y si se prestan.
"""
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Trim
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.text import capfirst

from nucleo import iconos
from nucleo.historial import seguir
from nucleo.models import Base
from ubicaciones.models import RE_ICONO

# el icono de un tipo de periférico que no tiene uno propio: Dispositivo USB
ICONO_TIPO = 'ti-device-usb'


@seguir()
class TipoPeriferico(Base):
    """Las clases de periférico de la organización (Monitor, Cámara, Micrófono...), cada una con su icono: de aquí
    salen el menú «Periféricos» y los títulos de sus listas."""
    nombre = models.CharField('nombre', max_length=60, help_text='En singular: Monitor, Cámara, Docking...')
    nombre_plural = models.CharField('nombre en plural', max_length=60, blank=True,
                                     help_text='El del menú y el título de su lista. Vacío: el nombre.')
    icono_propio = models.CharField('icono', max_length=60, blank=True,
                                    help_text='Cualquier icono de Tabler Icons (escribe en inglés para buscarlo: '
                                              'monitor, camera...). Vacío: el de un dispositivo USB.')
    orden = models.PositiveSmallIntegerField('orden', default=0, help_text='Posición en el menú (de menor a mayor).')
    en_menu = models.BooleanField('en el menú', default=True,
                                  help_text='Si sale como opción del menú «Periféricos».')
    se_presta = models.BooleanField('se presta', default=True,
                                    help_text='Si se pueden prestar (micrófonos, cámaras, monitores...).')

    URL = 'tipos'
    CLAVE_NATURAL = ('nombre',)     # importar: la restricción única es sin distinguir mayúsculas (por expresión)
    ICONO = 'ti-devices'

    class Meta:
        ordering = ['orden', 'nombre']
        verbose_name = 'tipo de periférico'
        verbose_name_plural = 'tipos de periférico'
        constraints = [models.UniqueConstraint(Lower('nombre'), name='tipo_periferico_unico',
                                               violation_error_message='Ya hay un tipo de periférico con ese nombre.')]

    def __str__(self):
        return self.nombre

    def clean(self):
        self.nombre = (self.nombre or '').strip()
        self.nombre_plural = (self.nombre_plural or '').strip()
        # único también sin tildes: la hoja de los periféricos busca el tipo sin tildes ni mayúsculas, y con «Camara»
        # y «Cámara» no sabría cuál es. Un índice no puede llevar unaccent (en PostgreSQL no es IMMUTABLE): va aquí
        repetido = TipoPeriferico.objects.filter(nombre__unaccent__iexact=self.nombre).exclude(pk=self.pk)
        if self.nombre and repetido.exists():
            raise ValidationError({'nombre': 'Ya hay un tipo de periférico con ese nombre.'})
        icono = (self.icono_propio or '').strip().lower()
        if icono and not icono.startswith('ti-'):
            icono = f'ti-{icono}'          # «usb» es el icono ti-usb
        if icono and not RE_ICONO.fullmatch(icono):
            raise ValidationError({'icono_propio': 'Tiene que ser el nombre de un icono de Tabler: ti-device-desktop, '
                                                   'ti-microphone...'})
        self.icono_propio = icono

    def plural(self):
        """El del menú y el título de su lista: el suyo o, si no tiene, el nombre."""
        return self.nombre_plural or self.nombre

    def icono_visible(self):
        """El suyo o, si no tiene, el de un dispositivo USB."""
        return self.icono_propio or ICONO_TIPO

    def icono(self):
        return self.icono_visible(), None

    def html_icono_propio(self):
        """En la ficha, el icono además de su nombre."""
        return format_html('{}{}', iconos.html(self.icono_propio, clase='me-1'), self.icono_propio)


class EstadoPeriferico(models.TextChoices):
    EN_USO = 'en_uso', 'En uso'
    ALMACEN = 'almacen', 'En almacén'
    AVERIADO = 'averiado', 'Averiado'
    RETIRADO = 'retirado', 'Retirado'


@seguir()
class Periferico(Base):
    tipo = models.ForeignKey(TipoPeriferico, models.PROTECT, related_name='perifericos', verbose_name='tipo',
                             help_text='Del catálogo (Catálogos → Tipos de periférico).')
    modelo = models.ForeignKey('maquinas.Modelo', models.PROTECT, null=True, blank=True, related_name='perifericos',
                               verbose_name='modelo', help_text='Del catálogo de modelos (lleva el fabricante).')
    num_inventario = models.CharField('nº de inventario', max_length=50, blank=True,
                                      help_text='No se puede repetir, tampoco con el de una máquina.')
    num_serie = models.CharField('nº de serie', max_length=100, blank=True)
    estado = models.CharField('estado', max_length=10, choices=EstadoPeriferico.choices, default=EstadoPeriferico.EN_USO)
    fecha_baja = models.DateField('fecha de baja', null=True, blank=True,
                                  help_text='Se pone sola (hoy) al pasarlo a Retirado, si está vacía, y se vacía al '
                                            'sacarlo de Retirado.')
    # quién lo tiene y dónde está
    responsable = models.ForeignKey('personas.Contacto', models.SET_NULL, null=True, blank=True,
                                    related_name='perifericos', verbose_name='responsable',
                                    help_text='La persona responsable, normalmente quien lo usa. Su departamento sale '
                                              'de la persona.')
    departamento = models.ForeignKey(
        'personas.GrupoContactos', models.SET_NULL, null=True, blank=True, related_name='perifericos',
        verbose_name='departamento',
        help_text='El departamento responsable, si es de uso compartido; además de la persona o en vez de ella.')
    conectado_a = models.ForeignKey('maquinas.Maquina', models.SET_NULL, null=True, blank=True,
                                    related_name='perifericos_conectados', verbose_name='conectado a',
                                    help_text='Puesto, carro o sala.')
    ubicacion = models.ForeignKey('ubicaciones.Ubicacion', models.PROTECT, null=True, blank=True,
                                  related_name='perifericos', verbose_name='ubicación')
    proveedor = models.ForeignKey('nucleo.Proveedor', models.PROTECT, null=True, blank=True, related_name='perifericos',
                                  verbose_name='proveedor', help_text='Quién lo vendió o lo mantiene (para la garantía).')
    fecha_compra = models.DateField('fecha de compra', null=True, blank=True)
    fin_garantia = models.DateField('fin de garantía', null=True, blank=True)
    ultima_verificacion = models.DateField('última verificación', null=True, blank=True,
                                           help_text='El último recuento físico.')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='perifericos', verbose_name='etiquetas')

    URL = ''
    ICONO = 'ti-devices'
    # el menú «Periféricos» tiene una opción por tipo (nucleo/menu.py, TiposDePeriferico): sus páginas marcan la suya
    MENU_POR_TIPO = True
    COLORES_ESTADO = {'en_uso': 'green', 'almacen': 'purple', 'averiado': 'red', 'retirado': 'secondary'}
    # los retirados no se ofrecen para lo nuevo (los desplegables que apuntan a un periférico y las listas de las
    # plantillas), pero la lista de periféricos los sigue enseñando
    RETIRADOS = Q(estado=EstadoPeriferico.RETIRADO)
    RETIRADO_COMO = 'está retirado'
    # la ubicación con su sede: la lista la enseña con ella delante
    RELACIONADOS = ('tipo', 'modelo__fabricante', 'responsable', 'departamento', 'conectado_a', 'proveedor',
                    'ubicacion__sede')
    # cómo sale en el «Relacionado» de la persona, el grupo y la máquina
    RELACIONADO_COMO = {'responsable': 'a su cargo', 'departamento': 'del departamento',
                        'conectado_a': 'conectados a ella'}
    # los campos personalizados de un tipo (los «Solo para el tipo de periférico»: importacion.automaticas)
    CAMPOS_DE_TIPO = ('tipo', 'tipo_periferico')
    # su plantilla escribe la ubicación por su ruta dentro de la sede de la columna Sede (importacion.exportar)
    POR_SU_RUTA = ('ubicacion',)

    class Meta:
        ordering = ['tipo__orden', 'tipo__nombre', 'modelo__nombre', 'num_inventario', 'num_serie']
        verbose_name = 'periférico'
        verbose_name_plural = 'periféricos'
        # sin distinguir mayúsculas (Periferico.clean le quita los espacios); el de una máquina, en clean
        constraints = [models.UniqueConstraint(Lower('num_inventario'), condition=~Q(num_inventario=''),
                                               name='periferico_inventario_unico',
                                               violation_error_message='Ya hay un periférico con ese nº de inventario.')]

    def __str__(self):
        tipo = self.su_tipo()
        texto = tipo.nombre if tipo else capfirst(self._meta.verbose_name)
        if self.modelo_id:
            texto += f' {self.modelo}'
        identificador = self.num_inventario or self.num_serie
        if identificador:
            return f'{texto} · {identificador}'
        return f'{texto} #{self.pk}' if self.pk else texto

    def en_celda(self):
        """Cómo se escribe en una celda de otra plantilla (la columna Periférico de los préstamos): su nº de
        inventario o, si no tiene, su nº de serie (perifericos.busqueda.texto), lo que de_celda vuelve a encontrar."""
        from .busqueda import texto
        return texto(self)

    @classmethod
    def de_celda(cls, texto, consulta=None):
        """El periférico escrito así en una celda (perifericos.busqueda.busca), entre los de `consulta` (todos, si no
        se dice), o None si no hay ninguno. Si hay varios, importacion.valores.Invalido con su mensaje."""
        from importacion.valores import Invalido

        from . import busqueda
        try:
            return busqueda.busca(texto, consulta)
        except busqueda.NoEncontrado:
            return None
        except busqueda.Ambiguo as e:
            raise Invalido(str(e)) from None

    def su_tipo(self):
        """Su tipo del catálogo, o None si aún no tiene (un formulario a medias)."""
        try:
            return self.tipo
        except TipoPeriferico.DoesNotExist:
            return None

    def icono(self):
        """(icono, color): el de su tipo del catálogo (un micrófono, una webcam...)."""
        tipo = self.su_tipo()
        return (tipo.icono_visible() if tipo else self.ICONO), None

    def html_responsable(self):
        """En la ficha, la persona con sus grupos al lado: su departamento sale de ella (espec.)."""
        persona = self.responsable
        enlace = format_html('<a href="{}">{}</a>', persona.get_absolute_url(), persona)
        grupos = list(persona.grupos.all())
        if not grupos:
            return enlace
        return format_html('{} <span class="text-secondary">· {}</span>', enlace, format_html_join(
            ', ', '<a href="{}" class="text-reset">{}</a>', ((g.get_absolute_url(), g) for g in grupos)))

    def html_ubicacion(self):
        """En la ficha, con su sede delante: el periférico no tiene sede propia."""
        return format_html('<a href="{}">{}</a>', self.ubicacion.get_absolute_url(), self.ubicacion.texto_completo())

    @classmethod
    def con_inventario(cls, numero, excluir=None):
        """Los periféricos con ese nº de inventario, sin mayúsculas ni espacios a los lados (vacío: ninguno), sin
        `excluir` (uno o su pk). Para quien tenga que mirarlo desde otra tabla (Maquina.clean)."""
        numero = (numero or '').strip().lower()
        if not numero:
            return cls.objects.none()
        consulta = cls.objects.alias(inventario=Lower(Trim('num_inventario'))).filter(inventario=numero)
        if excluir is not None:
            consulta = consulta.exclude(pk=getattr(excluir, 'pk', excluir))
        return consulta

    def clean(self):
        self.num_inventario = self.num_inventario.strip()
        self.num_serie = self.num_serie.strip()
        # el nº de inventario es único también frente a las máquinas: entre periféricos lo dice la
        # restricción de la base
        if self.num_inventario:
            from maquinas.models import Maquina
            maquina = (Maquina.objects.alias(inventario=Lower(Trim('num_inventario')))
                       .filter(inventario=self.num_inventario.lower()).order_by('pk').first())
            if maquina is not None:
                raise ValidationError({'num_inventario': f'Ese nº de inventario es el de la máquina «{maquina}».'})
        if self.fecha_compra and self.fin_garantia and self.fin_garantia < self.fecha_compra:
            raise ValidationError({'fin_garantia': 'La garantía acaba antes de la compra.'})

    def save(self, *args, **kwargs):
        """Al pasar a Retirado, la fecha de baja se pone sola (hoy) si está vacía; al salir de Retirado, se vacía (el
        historial guarda la de antes), como con las personas. Solo cuando cambia el estado de uno ya guardado: lo
        que se da de alta ya retirado entra como viene (no se inventa una fecha)."""
        campos = kwargs.get('update_fields')
        if self.pk and (campos is None or 'estado' in campos):
            antes = Periferico.objects.filter(pk=self.pk).values_list('estado', flat=True).first()
            retirado = EstadoPeriferico.RETIRADO
            if antes is not None and (antes == retirado) != (self.estado == retirado):
                if self.estado != retirado:
                    self.fecha_baja = None
                elif not self.fecha_baja:
                    self.fecha_baja = timezone.localdate()
                if campos is not None:
                    kwargs['update_fields'] = {*campos, 'fecha_baja'}
        super().save(*args, **kwargs)
