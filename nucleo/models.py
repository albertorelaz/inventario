import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils import timezone

from .campos import VariasOpcionesField
from .historial import seguir

_TAL_CUAL = ContextVar('tal_cual', default=False)


@contextmanager
def tal_cual():
    """Lo que se guarda dentro no pasa las comprobaciones de los modelos (full_clean): importa_global carga lo que trae
    el Excel de inventario (el de exporta_global) y entra igual, aunque las reglas de la web no lo dejen escribir
    (una VLAN 0, un login con espacios...). La base de datos sigue comprobando lo suyo."""
    marca = _TAL_CUAL.set(True)
    try:
        yield
    finally:
        _TAL_CUAL.reset(marca)


class Base(models.Model):
    """Lo que tienen todos los objetos del inventario: comentarios, fechas, su ficha y su color de estado."""
    comentarios = models.TextField('comentarios', blank=True)
    # los valores de los campos personalizados de su tabla (CampoPersonalizado): {clave: valor}
    campos_extra = models.JSONField('campos personalizados', default=dict, blank=True, editable=False)
    creado = models.DateTimeField('creado', auto_now_add=True)
    modificado = models.DateTimeField('modificado', auto_now=True)
    # sus notas (las de la pestaña Historial): se borran con él. No es un campo de la tabla (ni de su historial, sus
    # formularios o sus plantillas). No se llama «notas»: Despliegue y Asignación de licencia tienen un campo así
    notas_objeto = GenericRelation('nucleo.Nota', content_type_field='tipo_objeto', object_id_field='id_objeto')

    URL = None                 # tramo de la URL de la lista: 'segmentos' -> /red/segmentos/
    ICONO = 'ti-point'         # icono de Tabler
    COLORES_ESTADO = {}        # estado -> color de Tabler (azure, yellow...)
    RELACIONADOS = ()          # select_related de la lista y de la ficha
    PREFETCH = ()              # prefetch_related de la lista (lo que enseña cada fila de otras tablas)
    NO_FICHA = ()              # campos que la ficha no enseña en "Datos"
    # su texto se copia a menudo (el nombre de una máquina, una IP, una MAC...): el título de su ficha y los datos que la
    # enlazan desde otra llevan el botón de copiar
    COPIABLE = False
    # la ayuda de su lista y su ficha, en el panel de la derecha (nucleo/inc/ayuda.html):
    # {'clave': tipo de página, 'titulo': ..., 'plantilla': ...}
    AYUDA = None
    RELACIONADO_COMO = {}      # en la tarjeta "Relacionado" del otro objeto: {'responsable': 'a su cargo'}

    class Meta:
        abstract = True

    def full_clean(self, *args, **kwargs):
        if not _TAL_CUAL.get():
            super().full_clean(*args, **kwargs)

    def get_absolute_url(self):
        return reverse(f'{self._meta.app_label}:{self._meta.model_name}', args=[self.pk])

    def color_estado(self):
        return self.COLORES_ESTADO.get(getattr(self, 'estado', None), 'secondary')

    def pestanas_extra(self):
        """Pestañas propias de la ficha entre "General" e "Historial": [(clave, texto, url, contador)]."""
        return []

    def clave_menu(self):
        """La opción del menú que marcan sus páginas, si no es la de su tipo (un segmento marca su sitio en la
        lista de segmentos del menú). None = la de su tipo."""
        return None


# lo que no puede llevar el nombre de una etiqueta: en las plantillas separan una etiqueta de otra
SEPARA_ETIQUETAS = re.compile(r'[,;\r\n]')
COLOR_POR_DEFECTO = '9e9e9e'


def tablas_con_etiquetas():
    """[(app.Modelo, nombre)] de las tablas que llevan etiquetas, por nombre: las opciones de «Se usa en». Salen de
    los modelos (los que tienen un campo de varios a Etiqueta): una tabla que gana etiquetas sale sola."""
    from django.utils.text import capfirst
    tablas = {r.related_model._meta.label: capfirst(str(r.related_model._meta.verbose_name_plural))
              for r in Etiqueta._meta.related_objects if r.many_to_many}
    return sorted(tablas.items(), key=lambda t: t[1])


@seguir()
class Etiqueta(Base):
    """Etiqueta libre para cualquier objeto (por ejemplo el departamento "Informática")."""
    nombre = models.CharField('nombre', max_length=100)
    color = models.CharField('color', max_length=6, default=COLOR_POR_DEFECTO,
                             help_text='Seis cifras hexadecimales, con o sin #: 2196f3.')
    descripcion = models.CharField('descripción', max_length=200, blank=True)
    se_usa_en = VariasOpcionesField(
        models.CharField(max_length=60, choices=tablas_con_etiquetas), verbose_name='se usa en', blank=True,
        default=list, help_text='Las tablas en cuyos desplegables sale (por su nombre, como en el menú: Máquinas, '
                                'Segmentos...). Vacío: en todas.')

    URL = 'etiquetas'
    ICONO = 'ti-tags'
    CLAVE_NATURAL = ('nombre',)     # importar: la restricción única es sin mayúsculas (por expresión)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'etiqueta'
        verbose_name_plural = 'etiquetas'
        constraints = [models.UniqueConstraint(Lower('nombre'), name='etiqueta_nombre_unico',
                                               violation_error_message='Ya hay una etiqueta con ese nombre.')]

    def __str__(self):
        return self.nombre

    def clean(self):
        from django.core.exceptions import ValidationError
        nombre = (self.nombre or '').strip()
        if SEPARA_ETIQUETAS.search(nombre):
            raise ValidationError({'nombre': 'Sin comas, puntos y comas ni saltos de línea: en las plantillas separan '
                                             'una etiqueta de otra.'})
        if nombre and Etiqueta.objects.filter(nombre__iexact=nombre).exclude(pk=self.pk).exists():
            raise ValidationError({'nombre': 'Ya hay una etiqueta con ese nombre (aunque cambien las mayúsculas).'})

    @classmethod
    def de_la_tabla(cls, tabla, tambien=()):
        """Las que salen en los desplegables de una tabla ('app.Modelo'): las de todas («Se usa en» vacío), las de
        esa tabla y las de `tambien` (ids o una subconsulta: las que ya tiene la fila, aunque no sean de su tabla)."""
        condicion = models.Q(se_usa_en=[]) | models.Q(se_usa_en__contains=[tabla])
        if isinstance(tambien, models.QuerySet) or tambien:
            condicion |= models.Q(pk__in=tambien)
        return cls.objects.filter(condicion)


class TipoProveedor(models.TextChoices):
    DISTRIBUIDOR = 'distribuidor', 'Distribuidor'
    SOPORTE = 'soporte', 'Soporte'
    OPERADOR = 'operador', 'Operador'
    OTRO = 'otro', 'Otro'


@seguir()
class Proveedor(Base):
    """
    Quién vende, mantiene o da soporte: distribuidores, empresas de soporte, operadores de telefonía.

    Quién fabrica algo es otra cosa: Fabricante. Lo que se le compra o lo que soporta (licencias, certificados,
    aplicaciones, máquinas, periféricos) apunta aquí y sale en su ficha, en «Relacionado».
    """
    nombre = models.CharField('nombre', max_length=150)
    tipo = VariasOpcionesField(
        models.CharField(max_length=15, choices=TipoProveedor.choices), verbose_name='tipo', blank=True, default=list,
        help_text='Uno o varios (un distribuidor que además da soporte): Distribuidor, Soporte, Operador u Otro.')
    web = models.URLField('web', blank=True)
    soporte = models.CharField('teléfono o correo de soporte', max_length=150, blank=True)
    num_cliente = models.CharField('nº de cliente', max_length=60, blank=True,
                                   help_text='El nuestro con este proveedor (lo piden al llamar a soporte).')
    etiquetas = models.ManyToManyField(Etiqueta, blank=True, related_name='proveedores', verbose_name='etiquetas')

    URL = 'proveedores'
    ICONO = 'ti-truck-delivery'
    CLAVE_NATURAL = ('nombre',)     # importar: la restricción única es sin mayúsculas (por expresión)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'proveedor'
        verbose_name_plural = 'proveedores'
        constraints = [models.UniqueConstraint(Lower('nombre'), name='proveedor_nombre_unico',
                                               violation_error_message='Ya hay un proveedor con ese nombre.')]

    def __str__(self):
        return self.nombre

    def clean(self):
        from django.core.exceptions import ValidationError
        nombre = (self.nombre or '').strip()
        if nombre and Proveedor.objects.filter(nombre__iexact=nombre).exclude(pk=self.pk).exists():
            raise ValidationError({'nombre': 'Ya hay un proveedor con ese nombre (aunque cambien las mayúsculas).'})

    def tipos(self):
        """'Distribuidor, Soporte'."""
        return self._meta.get_field('tipo').texto(self.tipo)

    @property
    def contactos(self):
        """Las personas cuya «Empresa» es este proveedor (las externas: el comercial, el técnico de soporte...). Esa
        relación la pone la tabla de personas, con su campo «empresa»; mientras no lo tenga, None."""
        relacion = next((r for r in self._meta.related_objects if r.one_to_many and r.field.name == 'empresa'), None)
        if relacion is None:
            return None
        return relacion.related_model._default_manager.filter(empresa=self)


class Nota(models.Model):
    """Nota sobre cualquier objeto. Se ven en la pestaña Historial."""
    class Tipo(models.TextChoices):
        INFO = 'info', 'Información'
        EXITO = 'exito', 'Correcto'
        AVISO = 'aviso', 'Atención'
        PELIGRO = 'peligro', 'Importante'

    COLORES = {'info': 'azure', 'exito': 'green', 'aviso': 'yellow', 'peligro': 'red'}
    NO_SE_IMPORTA = True        # las notas solo se escriben en la aplicación (y las antiguas no se importan)

    tipo_objeto = models.ForeignKey(ContentType, models.CASCADE, verbose_name='tipo de objeto')
    id_objeto = models.PositiveBigIntegerField('objeto')
    objeto = GenericForeignKey('tipo_objeto', 'id_objeto')
    tipo = models.CharField('tipo', max_length=10, choices=Tipo.choices, default=Tipo.INFO)
    texto = models.TextField('texto')
    autor = models.CharField('autor', max_length=150, blank=True)
    creado = models.DateTimeField('creada', default=timezone.now, db_index=True)

    class Meta:
        ordering = ('-creado',)
        verbose_name = 'nota'
        verbose_name_plural = 'notas'
        indexes = [models.Index(fields=['tipo_objeto', 'id_objeto'], name='nota_objeto')]

    def __str__(self):
        return self.texto[:60]

    @property
    def color(self):
        return self.COLORES.get(self.tipo, 'secondary')


class PreferenciaLista(models.Model):
    """Las columnas que una cuenta ha elegido ver en una lista (el botón «Columnas», nucleo/columnas.py): una fila por
    cuenta y lista. Cada cuenta ve y cambia solo las suyas; no es del inventario (no va en el Excel ni en el historial,
    y se queda al sobrescribir)."""
    NO_SE_IMPORTA = True

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name='preferencias_lista',
                                verbose_name='cuenta')
    # la tabla y, si su lista cambia con la opción del menú, cuál (maquinas.maquina:categoria:switch)
    lista = models.CharField('lista', max_length=200)
    # {columna: True si se ve, False si no}: las que no están (una columna nueva) salen como diga su lista
    columnas = models.JSONField('columnas', default=dict)
    modificada = models.DateTimeField('modificada', auto_now=True)

    class Meta:
        verbose_name = 'preferencia de lista'
        verbose_name_plural = 'preferencias de lista'
        constraints = [models.UniqueConstraint(fields=['usuario', 'lista'], name='preferencia_lista_unica')]

    def __str__(self):
        return f'{self.usuario} · {self.lista}'


# el proyecto: lo que enlaza el pie si el administrador no pone otra dirección
URL_PROYECTO = 'https://github.com/albertorelaz/inventario'


SEPARADORES_DECIMALES = [(',', 'Coma: 1.250,50'), ('.', 'Punto: 1,250.50')]


# quién tiene que entrar con el doble factor (Ajustes.doble_factor)
DOBLE_FACTOR = [
    ('nadie', 'Nadie: cada uno decide'),
    ('superusuarios', 'Los superusuarios'),
    ('todos', 'Todos'),
]


@seguir('logo', 'ultimo_escaneo_puertos', 'ultimo_escaneo_amplio')
class Ajustes(models.Model):
    """
    La ventana de Ajustes: lo que cambia el administrador desde la aplicación, sin tocar el servidor. Hay una sola
    fila (pk=1), que crea su migración (nucleo 0002_datos_iniciales) con los valores por defecto; Ajustes.actuales() la
    vuelve a crear si falta (una base vaciada a mano, las pruebas que vacían las tablas).
    """
    nombre = models.CharField('nombre de la organización', max_length=80, blank=True,
                              help_text='Arriba a la izquierda y en el título de cada página. Vacío: «Inventario».')
    subtitulo = models.CharField('subtítulo', max_length=80, blank=True, default='Red e inventario',
                                 help_text='Debajo del nombre.')
    pie = models.CharField('texto del pie', max_length=150, blank=True,
                           help_text='Al pie de cada página, junto al nombre (por ejemplo, el departamento).')
    # la imagen va en la base (sin carpeta de ficheros que guardar aparte); el historial guarda solo su nombre
    logo = models.BinaryField('logo', blank=True, null=True)
    logo_nombre = models.CharField('logo', max_length=120, blank=True)
    enlace_codigo = models.BooleanField('enlace al código fuente', default=True,
                                        help_text='Un icono de GitHub y «Código fuente» al pie de cada página.')
    url_codigo = models.URLField('dirección del código fuente', blank=True, default=URL_PROYECTO)
    puertos_escaner = models.CharField(
        'puertos que busca el escáner', max_length=500, blank=True,
        help_text='Vacío: unos 260, los más comunes (servicios, gestión, bases de datos, aplicaciones, hipervisores...). '
                  'O una lista con rangos: 1-1024, 3389, 8006.')
    frecuencia_puertos = models.PositiveIntegerField(
        'frecuencia del escaneo de puertos', default=3,
        choices=[(1, 'Cada hora'), (3, 'Cada 3 horas'), (6, 'Cada 6 horas'), (24, 'Diaria'), (168, 'Semanal')],
        help_text='El ping y el ARP van en cada pasada del escáner (Minutos entre pasadas del escáner).')
    ultimo_escaneo_puertos = models.DateTimeField('último escaneo de puertos', null=True, blank=True, editable=False)
    # el escaneo amplio (escaner/puertos.py, EscaneoAmplio): todos los puertos TCP, a su ritmo y de tarde en tarde. Con
    # su valor en la base (db_default), como doble_factor
    frecuencia_amplio = models.PositiveIntegerField(
        'escaneo amplio', default=0, db_default=0,
        choices=[(0, 'No'), (24, 'Cada día'), (168, 'Cada semana'), (720, 'Cada 30 días')],
        help_text='Busca en todos los puertos TCP, no solo en los de arriba, para encontrar lo que se ha publicado en '
                  'un puerto raro. Va despacio, a su ritmo: con 50 IPs, a 300 por segundo, unas 3 horas.')
    puertos_amplio = models.CharField(
        'puertos del escaneo amplio', max_length=500, blank=True, default='', db_default='',
        help_text='Vacío: todos (1-65535). O una lista con rangos: 1-10000, 27017.')
    ritmo_amplio = models.PositiveIntegerField(
        'ritmo del escaneo amplio', default=300, db_default=300,
        validators=[MinValueValidator(10), MaxValueValidator(5000)],
        help_text='Conexiones por segundo, como mucho, entre todas las IPs. Más rápido acaba antes, pero carga más la '
                  'red y sus cortafuegos.')
    ultimo_escaneo_amplio = models.DateTimeField('último escaneo amplio', null=True, blank=True, editable=False)
    usa_vrf = models.BooleanField('usa VRF', default=False,
                                  help_text='Tablas de enrutamiento virtuales (casi ninguna organización las usa). Sin '
                                            'marcar, no sale nada de VRF: ni su página ni su columna en segmentos, '
                                            'rangos e IPs.')
    primeros_pasos = models.BooleanField(
        'primeros pasos en Inicio', default=True,
        help_text='La lista de lo que conviene hacer al empezar (sedes, segmentos, personas, máquinas...). Se quita '
                  'sola cuando está todo hecho.')
    # lo que el escáner y el descubrimiento hacen solos (los leen sus fases: aquí, solo el valor)
    horas_apagada = models.PositiveIntegerField(
        'horas sin responder para Apagada', default=24, validators=[MinValueValidator(1)],
        help_text='Una máquina que lleva estas horas sin responder pasa a Apagada (y a Activa cuando vuelve). Con 24, '
                  'un PC que se apaga por la noche no cambia de estado cada tarde.')
    macs_por_puerto = models.PositiveIntegerField(
        'MACs por puerto sin avisar', default=5, validators=[MinValueValidator(1)],
        help_text='Un puerto de switch donde se ven más MACs a la vez (un punto de acceso, un hipervisor, un switch sin '
                  'gestión) no da avisos de equipo desconocido.')
    dias_avistamientos = models.PositiveIntegerField(
        'días que se guardan los avistamientos', default=365, validators=[MinValueValidator(1)],
        help_text='Cuándo respondió cada IP (su histórico): lo más antiguo se borra.')
    # el formato de los números y los importes (nucleo/formato.py; al leer, importacion/valores.py)
    moneda = models.CharField(
        'moneda', max_length=3, default='EUR',
        validators=[RegexValidator(r'^[A-Z]{3}$', 'Tres letras: el código ISO de la moneda (EUR, USD, GBP, CHF...).')],
        help_text='El código ISO de tres letras (EUR, USD, GBP, CHF...): la de los importes de licencias, certificados '
                  'y líneas móviles. EUR, USD, GBP y JPY salen con su símbolo (1.250,50 €); las demás, con su código '
                  '(1.250,50 CHF).')
    separador_decimal = models.CharField(
        'separador decimal', max_length=1, default=',', choices=SEPARADORES_DECIMALES,
        help_text='El de los decimales al importar un CSV o un Excel, en los CSV que se descargan y en los importes de '
                  'las fichas y las listas. Con la coma, «1.250» es mil doscientos cincuenta; con el punto, uno con '
                  'veinticinco. El Excel que se descarga lleva números: el separador lo pone Excel.')
    # los plazos que el código daba por hechos (los leen sus apps: la caducidad, la red, el escáner y el SNMP)
    dias_aviso = models.PositiveIntegerField(
        'días de aviso de lo que caduca', default=90, validators=[MinValueValidator(1), MaxValueValidator(3650)],
        help_text='Una licencia o un certificado que caduca en estos días o menos sale «Caduca pronto», en Pendientes '
                  'y en el filtro «Por renovar».')
    dias_ip_reciente = models.PositiveIntegerField(
        'días de IP reciente', default=7, validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text='Una IP que ha respondido en estos días está en uso (●); si respondió antes, es dudosa (◐).')
    dias_candidata = models.PositiveIntegerField(
        'días sin responder para candidata a liberar', default=45,
        validators=[MinValueValidator(1), MaxValueValidator(3650)],
        help_text='Una IP asignada que lleva estos días sin responder pasa a «Candidata a liberar» (○). Más que los '
                  'días de IP reciente.')
    minutos_escaner = models.PositiveIntegerField(
        'minutos entre pasadas del escáner', default=5, validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text='Cada cuánto hace el escáner su ping y su ARP. Los plazos que cuentan pasadas (un segmento que va '
                  'con retraso, un corte del histórico) se calculan con este valor.')
    minutos_snmp = models.PositiveIntegerField(
        'minutos entre consultas SNMP', default=60, validators=[MinValueValidator(5), MaxValueValidator(1440)],
        help_text='Cada cuánto se leen por SNMP los switches (sus puertos, las MACs que ven y sus vecinos). Para el '
                  'aviso de equipo desconocido, «a la vez» es lo visto con un margen de estos minutos (una hora como '
                  'mucho).')
    # el software instalado que apunta la lectura SNMP (escaner/snmp/software.py)
    dias_software_sin_ver = models.PositiveIntegerField(
        'días sin ver un programa para quitarlo', default=7, validators=[MinValueValidator(1), MaxValueValidator(3650)],
        help_text='Lo que la lectura SNMP apuntó sola en un servidor y ya no ve se quita de él pasados estos días, en una '
                  'lectura que lee entera su tabla de software. Lo apuntado a mano o importado no se quita nunca, ni lo '
                  'que tiene comentarios, campos personalizados o notas.')
    software_que_no_se_apunta = models.TextField(
        'programas que no se apuntan', blank=True, default='',
        help_text='Uno por línea, sin mirar mayúsculas; * vale por cualquier texto (lib*, *-doc). Se compara con el nombre '
                  'del programa, sin su versión. Como mucho, 200 líneas de 100 caracteres. La lectura SNMP no los apunta, '
                  'aunque estén en el catálogo, y quita de las máquinas los que apuntó ella.')
    # quién tiene que entrar con el doble factor (accesos/doble_factor.py); sin la clave de cifrado del servidor no se
    # puede pedir a nadie (nucleo/ajustes.py)
    doble_factor = models.CharField(
        'doble factor obligatorio', max_length=15, choices=DOBLE_FACTOR, default='nadie', db_default='nadie',
        help_text='Quién tiene que entrar con un código del móvil además de la contraseña. Quien lo tiene que usar y '
                  'aún no lo ha activado, al entrar solo puede activarlo. Cada uno puede activarlo aunque no sea '
                  'obligatorio, en su menú → Doble factor.')
    # Exportar a Nagios (nucleo/nagios): el servidor de Nagios de la última descarga y las comprobaciones que van (las
    # que se quitan en «Elegir qué va a Nagios»), para todas las descargas. Con su valor en la base (db_default), como
    # doble_factor: el código de antes, mientras se migra, crea la fila con todo lo de siempre
    nagios_servidor = models.ForeignKey(
        'maquinas.Maquina', models.SET_NULL, null=True, blank=True, related_name='+', verbose_name='servidor de Nagios',
        help_text='El de la última descarga: la siguiente sale con él elegido.')
    nagios_puertos = models.BooleanField(
        'puertos abiertos', default=True, db_default=True,
        help_text='Los puertos que ha visto el escáner y los de los despliegues, cada uno con su comprobación.')
    nagios_snmp = models.BooleanField(
        'SNMP', default=True, db_default=True,
        help_text='En los equipos con un perfil de acceso SNMP: que respondan y que no se hayan reiniciado.')
    nagios_certificados = models.BooleanField(
        'caducidad de los certificados', default=True, db_default=True,
        help_text='Los certificados de servidor del inventario y los de las URL https de las aplicaciones.')
    nagios_urls = models.BooleanField(
        'URL de las aplicaciones', default=True, db_default=True,
        help_text='Que la web de cada aplicación conteste.')
    id_instalacion = models.UUIDField('identificador de la instalación', default=uuid.uuid4, editable=False)
    modificado = models.DateTimeField('modificado', auto_now=True)

    NOMBRE_POR_DEFECTO = 'Inventario'
    NO_SE_IMPORTA = True        # se cambian en su página

    class Meta:
        verbose_name = 'ajustes'
        verbose_name_plural = 'ajustes'

    def __str__(self):
        return 'Ajustes'

    def clean(self):
        super().clean()
        if self.dias_candidata is not None and self.dias_ip_reciente is not None \
                and self.dias_candidata <= self.dias_ip_reciente:
            # una IP no puede estar en uso y ser candidata a liberar a la vez
            raise ValidationError({'dias_candidata': f'Tienen que ser más que los días de IP reciente '
                                                     f'({self.dias_ip_reciente}).'})

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def actuales(cls):
        """La fila de Ajustes (la crea su migración; si falta, se vuelve a crear con los valores por defecto)."""
        return cls.objects.get_or_create(pk=1)[0]

    @property
    def nombre_visible(self):
        return self.nombre or self.NOMBRE_POR_DEFECTO

    @property
    def tiene_logo(self):
        return bool(self.logo)


# Lo que se quita en Ajustes → Exportar a Nagios → «Elegir qué va a Nagios» (nucleo/nagios/eleccion.py): solo lo
# quitado, así lo nuevo va solo. Una fila por cosa, que se borra con ella (CASCADE); sin relación de vuelta (related_name
# «+»): no sale en la tarjeta «Relacionado» de la ficha. No es del inventario: no va en el Excel ni se importa, y al
# sobrescribir el inventario se vacía con él. Cada alta y cada baja quedan en el historial.
@seguir()
class MaquinaFueraDeNagios(models.Model):
    """Una máquina que no va a Nagios (con sus servicios)."""
    maquina = models.OneToOneField('maquinas.Maquina', models.CASCADE, related_name='+', verbose_name='máquina')

    NO_SE_IMPORTA = True

    class Meta:
        verbose_name = 'máquina que no va a Nagios'
        verbose_name_plural = 'máquinas que no van a Nagios'

    def __str__(self):
        return str(self.maquina)


@seguir()
class PuertoFueraDeNagios(models.Model):
    """Un puerto de una máquina que no va a Nagios: por su número y su protocolo, no por su fila de puerto abierto (el
    escáner y las importaciones la pueden borrar y volver a crear; y los de los despliegues no tienen ninguna)."""
    maquina = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='+', verbose_name='máquina')
    protocolo = models.CharField('protocolo', max_length=3, choices=[('tcp', 'TCP'), ('udp', 'UDP')])
    puerto = models.PositiveIntegerField('puerto', validators=[MinValueValidator(1), MaxValueValidator(65535)])

    NO_SE_IMPORTA = True

    class Meta:
        verbose_name = 'puerto que no va a Nagios'
        verbose_name_plural = 'puertos que no van a Nagios'
        constraints = [models.UniqueConstraint(fields=['maquina', 'protocolo', 'puerto'],
                                               name='puerto_fuera_de_nagios_unico')]

    def __str__(self):
        return f'{self.maquina} {self.puerto}/{self.protocolo}'


@seguir()
class UrlFueraDeNagios(models.Model):
    """La URL de una aplicación que no va a Nagios (ni el certificado que se mira con ella)."""
    aplicacion = models.OneToOneField('aplicaciones.Aplicacion', models.CASCADE, related_name='+',
                                      verbose_name='aplicación')

    NO_SE_IMPORTA = True

    class Meta:
        verbose_name = 'URL que no va a Nagios'
        verbose_name_plural = 'URL que no van a Nagios'

    def __str__(self):
        return str(self.aplicacion)


@seguir()
class CertificadoFueraDeNagios(models.Model):
    """Un certificado cuya caducidad no va a Nagios."""
    certificado = models.OneToOneField('certificados.Certificado', models.CASCADE, related_name='+',
                                       verbose_name='certificado')

    NO_SE_IMPORTA = True

    class Meta:
        verbose_name = 'certificado que no va a Nagios'
        verbose_name_plural = 'certificados que no van a Nagios'

    def __str__(self):
        return str(self.certificado)


class TipoDirectorio(models.TextChoices):
    DIRECTORIO_ACTIVO = 'active-directory', 'Directorio Activo'
    OPENLDAP = 'openldap', 'OpenLDAP u otro LDAP'


# la contraseña de la cuenta de búsqueda no entra en el historial, ni cifrada; cuándo se escribió (clave_escrita), sí
@seguir('clave')
class Dominio(models.Model):
    """
    Entrar con las cuentas del dominio (un Directorio Activo o un OpenLDAP): lo configura la administración en Ajustes
    → Dominio (nucleo/ajustes_dominio.py) y lo usa la entrada con LDAP (nucleo/entrada_ldap.py). Hay una sola fila
    (pk=1): Dominio.actual() la crea, desactivada, si falta.

    Quien entra por primera vez con su cuenta del dominio tiene «Solo lectura». El permiso de edición («Uso diario») se
    lo da la administración, y el dominio no lo toca después.

    La contraseña de la cuenta de búsqueda se guarda cifrada con la clave del servidor (INVENTARIO_CLAVE_CIFRADO,
    descubrimiento/cifrado.py), no se vuelve a enseñar y no entra en el historial (sí cuándo se escribió). Lo que se
    escribe aquí lo comprueba nucleo/dominio.py.
    """
    activo = models.BooleanField(
        'entrar con las cuentas del dominio', default=False,
        help_text='Cada persona entra con su usuario y su contraseña del dominio. La primera vez se crea su cuenta, '
                  'en «Solo lectura». Las cuentas locales siguen entrando igual.')
    tipo = models.CharField(
        'tipo de directorio', max_length=20, choices=TipoDirectorio.choices, default=TipoDirectorio.DIRECTORIO_ACTIVO,
        help_text='Para buscar a cada persona por su usuario: sAMAccountName en el Directorio Activo y uid en los '
                  'demás.')
    servidores = models.CharField(
        'servidores', max_length=500, blank=True,
        help_text='ldaps://dc1.example.org (cifrado desde el principio, puerto 636) o ldap://dc1.example.org (cifrado '
                  'con StartTLS, puerto 389). Varios, separados por espacios: si uno no responde, se prueba el '
                  'siguiente. El nombre, el que lleva su certificado.')
    base = models.CharField(
        'dónde se buscan las personas', max_length=500, blank=True,
        help_text='El DN de la carpeta del directorio, con sus subcarpetas: dc=example,dc=org para todo el dominio, u '
                  'ou=Personas,dc=example,dc=org.')
    cuenta = models.CharField(
        'cuenta de búsqueda', max_length=500, blank=True,
        help_text='Una cuenta de solo lectura, sin permisos para cambiar nada en el directorio (nunca la de un '
                  'administrador): lector@example.org o su DN. Vacía: se busca sin entrar, si el servidor lo deja.')
    clave = models.TextField('contraseña de la cuenta de búsqueda', blank=True, editable=False)    # cifrada
    clave_escrita = models.DateTimeField('contraseña de la cuenta de búsqueda escrita', null=True, blank=True,
                                         editable=False)
    ca = models.TextField(
        'certificado de la CA', blank=True,
        help_text='En PEM (empieza por -----BEGIN CERTIFICATE-----), si el certificado de los servidores lo firma una CA '
                  'de la organización. Vacío: las CA públicas del sistema.')
    filtro = models.CharField(
        'filtro de búsqueda', max_length=500, blank=True,
        help_text='Opcional: cómo se busca a cada persona; %(user)s es el usuario que se escribe al entrar. Vacío: '
                  '(sAMAccountName=%(user)s) en el Directorio Activo y (uid=%(user)s) en los demás.')
    modificado = models.DateTimeField('modificado', auto_now=True)

    class Meta:
        verbose_name = 'dominio'
        verbose_name_plural = 'dominio'

    def __str__(self):
        return 'Dominio'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def actual(cls):
        """La fila del dominio (si falta, se crea desactivada)."""
        return cls.objects.get_or_create(pk=1)[0]

    def pon_clave(self, texto):
        """Guarda cifrada la contraseña de la cuenta de búsqueda ('' la quita) y apunta cuándo se escribió.
        cifrado.SinClave si falta la clave del servidor."""
        from descubrimiento import cifrado
        self.clave = cifrado.cifra(texto)
        self.clave_escrita = timezone.now() if texto else None

    def lee_clave(self):
        """La contraseña de la cuenta de búsqueda, en claro. cifrado.SinClave o cifrado.NoSeDescifra si no se puede
        leer."""
        from descubrimiento import cifrado
        return cifrado.descifra(self.clave)

    @property
    def clave_legible(self):
        """Hay contraseña guardada y se puede leer con la clave del servidor de ahora."""
        from descubrimiento import cifrado
        return bool(self.clave) and cifrado.se_lee(self.clave)


class TipoDato(models.TextChoices):
    TEXTO = 'texto', 'Texto'
    TEXTO_LARGO = 'texto_largo', 'Texto largo'
    NUMERO = 'numero', 'Número'
    SI_NO = 'si_no', 'Sí/no'
    FECHA = 'fecha', 'Fecha'
    LISTA = 'lista', 'Lista de valores'
    URL = 'url', 'URL'
    CORREO = 'correo', 'Correo'


@seguir()
class CampoPersonalizado(Base):
    """
    Un atributo que el administrador añade a una tabla desde la aplicación, sin programar (Persona: «Extensión»;
    Impresora: «Modelo de tóner»). Puede limitarse a una categoría de máquina o a un tipo de periférico. Sale en el
    formulario, la ficha, la lista (si se marca), los filtros y las plantillas de importación. Los valores van en
    cada fila (campos_extra) y quedan en el historial. No enlaza con otras tablas: eso se programa.
    """
    # un número, con como mucho estas cifras, de ellas como mucho estos decimales (así, 20 enteras), en el formulario y
    # al importar: sin tope, «1e999999» guardaba un millón de cifras y «1e1000000» daba un error de la aplicación. Las
    # cifras enteras de más no valen; los decimales de más se redondean (redondea)
    CIFRAS, DECIMALES = 30, 10

    tabla = models.CharField('tabla', max_length=60, help_text='En qué tabla va.')
    categoria = models.ForeignKey('maquinas.CategoriaMaquina', models.CASCADE, null=True, blank=True,
                                  related_name='campos_personalizados', verbose_name='solo para la categoría',
                                  help_text='Opcional, en Máquinas: solo las de esa categoría lo llevan.')
    tipo_periferico = models.ForeignKey('perifericos.TipoPeriferico', models.CASCADE, null=True, blank=True,
                                        related_name='campos_personalizados',
                                        verbose_name='solo para el tipo de periférico',
                                        help_text='Opcional, en Periféricos: solo los de ese tipo lo llevan.')
    nombre = models.CharField('nombre', max_length=60, help_text='Lo que sale como columna y en el formulario.')
    clave = models.SlugField('clave', max_length=60, editable=False)
    tipo = models.CharField('tipo de dato', max_length=12, choices=TipoDato.choices, default=TipoDato.TEXTO)
    valores = models.TextField('valores posibles', blank=True, help_text='Para «Lista de valores»: uno por línea.')
    obligatorio = models.BooleanField('obligatorio', default=False)
    en_lista = models.BooleanField('columna en la lista', default=False,
                                   help_text='Sale como columna en la página de su tabla.')
    filtrable = models.BooleanField('se puede filtrar', default=False)

    URL = 'campos-personalizados'
    ICONO = 'ti-forms'
    # importar: la tabla y el nombre sin mayúsculas, lo que no se puede repetir (la clave no va en la plantilla): en
    # «Altas y cambios», la misma fila con otra categoría o tipo de periférico es ese campo, que cambia
    CLAVE_NATURAL = ('tabla', 'nombre')
    RELACIONADOS = ('categoria', 'tipo_periferico')

    class Meta:
        ordering = ['pk']           # en el orden en que se crearon
        verbose_name = 'campo personalizado'
        verbose_name_plural = 'campos personalizados'
        constraints = [models.UniqueConstraint(fields=['tabla', 'clave'], name='campo_personalizado_unico',
                                               violation_error_message='Esa tabla ya tiene un campo con ese nombre.')]

    def __str__(self):
        return self.nombre

    @property
    def nombre_campo(self):
        """El nombre del campo en los formularios y en las plantillas de importación."""
        return f'extra_{self.clave}'

    @property
    def lista_valores(self):
        return [v.strip() for v in self.valores.splitlines() if v.strip()]

    @staticmethod
    def tablas():
        """[(app.Modelo, nombre)] de las tablas que pueden llevar campos personalizados (las que tienen páginas)."""
        from django.urls import get_resolver
        from django.utils.text import capfirst

        from .rutas import PAGINAS
        get_resolver().url_patterns         # registra las páginas, si no se habían cargado
        return sorted(((m._meta.label, capfirst(str(m._meta.verbose_name_plural))) for m in PAGINAS
                       if issubclass(m, Base) and m is not CampoPersonalizado), key=lambda x: x[1])

    def save(self, *args, **kwargs):
        # la clave se fija al crearlo: si se cambia el nombre, las filas siguen teniendo sus valores
        if not self.clave:
            self.clave = self.clave_libre()
        super().save(*args, **kwargs)

    def clave_libre(self):
        """La clave para un campo nuevo: su nombre en minúsculas y sin tildes, sin repetir otra de su tabla."""
        from django.utils.text import slugify
        base = slugify(self.nombre).replace('-', '_')[:55] or 'campo'
        clave, n = base, 2
        while CampoPersonalizado.objects.filter(tabla=self.tabla, clave=clave).exclude(pk=self.pk).exists():
            clave, n = f'{base}_{n}', n + 1
        return clave

    def clean(self):
        from django.core.exceptions import ValidationError
        errores = {}
        if self.categoria_id and self.tabla != 'maquinas.Maquina':
            errores['categoria'] = 'La categoría solo vale para campos de Máquinas.'
        if self.tipo_periferico_id and self.tabla != 'perifericos.Periferico':
            errores['tipo_periferico'] = 'El tipo de periférico solo vale para campos de Periféricos.'
        if self.tipo == TipoDato.LISTA and not self.lista_valores:
            errores['valores'] = 'Pon los valores de la lista, uno por línea.'
        if self.nombre and CampoPersonalizado.objects.filter(tabla=self.tabla, nombre__iexact=self.nombre.strip()
                                                             ).exclude(pk=self.pk).exists():
            errores['nombre'] = 'Esa tabla ya tiene un campo con ese nombre.'
        if errores:
            raise ValidationError(errores)

    def campo_formulario(self):
        """El campo del formulario que le corresponde (impide valores equivocados)."""
        from django import forms
        comun = {'label': self.nombre, 'required': self.obligatorio and self.tipo != TipoDato.SI_NO}
        if self.tipo == TipoDato.TEXTO_LARGO:
            return forms.CharField(widget=forms.Textarea(attrs={'rows': 3}), **comun)
        if self.tipo == TipoDato.NUMERO:
            from .formularios import NumeroRedondeado
            return NumeroRedondeado(**comun)
        if self.tipo == TipoDato.SI_NO:
            return forms.BooleanField(**comun)
        if self.tipo == TipoDato.FECHA:
            return forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'), **comun)
        if self.tipo == TipoDato.LISTA:
            return forms.ChoiceField(choices=[('', '---------'), *((v, v) for v in self.lista_valores)], **comun)
        if self.tipo == TipoDato.URL:
            return forms.URLField(**comun)
        if self.tipo == TipoDato.CORREO:
            return forms.EmailField(**comun)
        return forms.CharField(max_length=300, **comun)

    @classmethod
    def redondea(cls, numero):
        """Un número (Decimal) de un campo de tipo Número, con DECIMALES decimales: los de más se redondean (de un
        Excel, 0,1 + 0,2 llega como 0.30000000000000004 y 1/3 como 0.3333333333333333), y el que no cabe en CIFRAS
        cifras (más de CIFRAS - DECIMALES enteras) no vale: ValidationError."""
        from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation

        from django.core.validators import DecimalValidator
        try:
            # con la precisión de CIFRAS cifras: si no caben, InvalidOperation sin llegar a escribirlas (1e999999)
            return numero.quantize(Decimal(1).scaleb(-cls.DECIMALES), rounding=ROUND_HALF_UP,
                                   context=Context(prec=cls.CIFRAS))
        except InvalidOperation:
            raise ValidationError(DecimalValidator.messages['max_whole_digits'], code='max_whole_digits',
                                  params={'max': cls.CIFRAS - cls.DECIMALES}) from None

    def a_guardar(self, valor):
        """Del valor del formulario a lo que se guarda en campos_extra (None = no se guarda)."""
        from datetime import date
        from decimal import Context, Decimal
        if valor in (None, ''):
            return None
        if isinstance(valor, Decimal):
            # 100, no 1E+2; 1.50 -> 1.5. Con la precisión de sus cifras: la de siempre (28) redondeaba las 30 de
            # CIFRAS
            return format(valor.normalize(Context(prec=max(len(valor.as_tuple().digits), 1))), 'f')
        if isinstance(valor, date):
            return valor.isoformat()
        return valor

    def de_guardado(self, valor):
        """De lo guardado al valor inicial del formulario."""
        from datetime import date
        if valor in (None, ''):
            return None
        if self.tipo == TipoDato.FECHA:
            try:
                return date.fromisoformat(str(valor))
            except ValueError:
                return None
        if self.tipo == TipoDato.NUMERO:
            # como se guardará: con los decimales de más ya redondeados (uno de antes del tope); el que no cabe, como
            # está, y el formulario dice por qué no vale
            from decimal import Decimal, InvalidOperation
            try:
                return self.a_guardar(self.redondea(Decimal(str(valor))))
            except (InvalidOperation, ValueError, ValidationError):
                return valor
        return valor

    def visible(self, valor):
        """Cómo se enseña en la ficha y en la lista."""
        from datetime import date
        if valor in (None, ''):
            return None
        if self.tipo == TipoDato.SI_NO:
            return 'Sí' if valor else 'No'
        if self.tipo == TipoDato.FECHA:
            try:
                return date.fromisoformat(str(valor)).strftime('%d/%m/%Y')
            except ValueError:
                return str(valor)
        return str(valor)
