"""
Aplicaciones desplegadas en la infraestructura y dónde está cada una (Despliegue: aplicación + máquina + entorno +
función). Como en el diagrama ER, "despliega" es una relación N:M con atributos (entorno, función, software sobre el
que corre, puerto, notas) y una aplicación puede depender de otras; de cada despliegue se calcula si responde su
puerto, con lo que ve el escáner. Y el catálogo del software (Software) con lo que hay instalado en cada
máquina (Software instalado) y lo que se ha quedado sin soporte. El certificado de su URL se calcula con lo
que cubre cada certificado.
"""
import re
from urllib.parse import urlsplit

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Case, Count, Exists, OuterRef, Q, Value, When
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils import timezone

from nucleo.historial import seguir
from nucleo.models import Base


class EstadoAplicacion(models.TextChoices):
    PRODUCCION = 'produccion', 'Producción'
    PRUEBAS = 'pruebas', 'Pruebas'
    DESARROLLO = 'desarrollo', 'Desarrollo'
    RETIRADA = 'retirada', 'Retirada'


class Criticidad(models.TextChoices):
    ALTA = 'alta', 'Alta'
    MEDIA = 'media', 'Media'
    BAJA = 'baja', 'Baja'


class Alojamiento(models.TextChoices):
    PROPIA = 'propia', 'Propia'
    NUBE = 'nube', 'En la nube (SaaS)'


class Entorno(models.TextChoices):
    PRODUCCION = 'produccion', 'Producción'
    PREPRODUCCION = 'preproduccion', 'Preproducción'
    PRUEBAS = 'pruebas', 'Pruebas'
    DESARROLLO = 'desarrollo', 'Desarrollo'
    FORMACION = 'formacion', 'Formación'


class Responde(models.TextChoices):
    """¿Responde? de un despliegue: lo que ve el escáner de puertos en las IPs de su máquina."""
    SI = 'si', 'Sí'
    NO = 'no', 'No'
    SIN_DATOS = 'sin_datos', 'Sin datos'


COLORES_CRITICIDAD = {'alta': 'red', 'media': 'orange', 'baja': 'blue'}
# la función de un despliegue es texto libre; las habituales llevan su color y, en el diagrama,
# van en este orden (de la web a los datos). Las demás, en gris y detrás. Sin mayúsculas.
FUNCIONES_HABITUALES = {'frontal web': 'blue', 'backend': 'purple', 'base de datos': 'orange', 'ficheros': 'teal'}


@seguir()
class Aplicacion(Base):
    nombre = models.CharField('nombre', max_length=100)
    estado = models.CharField('estado', max_length=20, choices=EstadoAplicacion.choices, default=EstadoAplicacion.PRODUCCION)
    criticidad = models.CharField('criticidad', max_length=10, choices=Criticidad.choices, blank=True)
    alojamiento = models.CharField('alojamiento', max_length=10, choices=Alojamiento.choices, default=Alojamiento.PROPIA,
                                   help_text='En la nube (SaaS), no tener despliegues es lo normal.')
    descripcion = models.CharField('descripción', max_length=200, blank=True)
    url = models.CharField('URL de acceso', max_length=500, blank=True)
    # el campo se sigue llamando «responsable» (como en la base y en lo que ya lo usa); se ve como «responsable técnico»
    responsable = models.ForeignKey('personas.Contacto', models.SET_NULL, null=True, blank=True,
                                    related_name='aplicaciones', verbose_name='responsable técnico',
                                    help_text='Quien la lleva técnicamente (normalmente, de Informática).')
    responsable_funcional = models.ForeignKey(
        'personas.Contacto', models.SET_NULL, null=True, blank=True, related_name='aplicaciones_funcional',
        verbose_name='responsable funcional',
        help_text='La persona del departamento que es dueña de la aplicación y decide sobre ella.')
    proveedor = models.ForeignKey('nucleo.Proveedor', models.PROTECT, null=True, blank=True, related_name='aplicaciones',
                                  verbose_name='proveedor o soporte', help_text='Quién la mantiene o le da soporte.')
    documentacion = models.CharField('documentación', max_length=500, blank=True, help_text='Enlace a la wiki u otra documentación.')
    depende_de = models.ManyToManyField('self', symmetrical=False, blank=True, related_name='necesitada_por',
                                        verbose_name='depende de')
    usada_por = models.ManyToManyField('personas.GrupoContactos', blank=True, related_name='aplicaciones',
                                       verbose_name='usada por',
                                       help_text='Los departamentos que la usan: si falla, a quién afecta.')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='aplicaciones', verbose_name='etiquetas')

    URL = ''
    ICONO = 'ti-apps'
    COLORES_ESTADO = {'produccion': 'green', 'pruebas': 'yellow', 'desarrollo': 'cyan', 'retirada': 'secondary'}
    CLAVE_NATURAL = ('nombre',)     # importar: la restricción única es sin mayúsculas (por expresión)
    RELACIONADOS = ('responsable', 'responsable_funcional', 'proveedor')
    PREFETCH = ('despliegues__maquina',)
    RELACIONADO_COMO = {'responsable': 'responsable técnico', 'responsable_funcional': 'responsable funcional'}

    class Meta:
        ordering = ['nombre']
        verbose_name = 'aplicación'
        verbose_name_plural = 'aplicaciones'
        constraints = [models.UniqueConstraint(Lower('nombre'), name='aplicacion_nombre_unico',
                                               violation_error_message='Ya hay una aplicación con ese nombre.')]

    def __str__(self):
        return self.nombre

    def clean(self):
        from django.core.exceptions import ValidationError
        nombre = (self.nombre or '').strip()
        if nombre and Aplicacion.objects.filter(nombre__iexact=nombre).exclude(pk=self.pk).exists():
            raise ValidationError({'nombre': 'Ya hay una aplicación con ese nombre (aunque cambien las mayúsculas).'})

    @property
    def en_la_nube(self):
        """En la nube (SaaS): no tener despliegues es lo normal, y no cuenta como algo pendiente."""
        return self.alojamiento == Alojamiento.NUBE

    def color_criticidad(self):
        return COLORES_CRITICIDAD.get(self.criticidad, 'secondary')

    @property
    def nombre_de_su_url(self):
        return nombre_de_la_url(self.url)

    def certificado_de_su_url(self):
        """El certificado de su URL: el no retirado que cubre la máquina de su URL de acceso (su CN o un SAN) y caduca
        más tarde, aunque nadie haya marcado que la aplicación lo usa; None si no hay."""
        from certificados.models import Certificado
        return Certificado.el_que_cubre(self.nombre_de_su_url)

    def pestanas_extra(self):
        return [('despliegues', 'Despliegues', reverse('aplicaciones:despliegue_lista') + f'?aplicacion={self.pk}',
                 self.despliegues.count())]


NOMBRE_DE_MAQUINA = re.compile(r'[a-z0-9_-]+(\.[a-z0-9_-]+)*')


def nombre_de_la_url(url):
    """La máquina de una URL de acceso, en minúsculas: «https://Intranet.example.org:8443/wiki» → «intranet.example.org»
    (también sin «https://» delante, y una IP: «https://[2001:db8::10]/» → «2001:db8::10»). '' si no tiene, o si lo que
    hay no es un nombre de máquina ni una IP («Cliente instalado en cada PC»)."""
    from certificados.models import como_ip, nombre_para_comparar
    texto = (url or '').strip()
    if not texto:
        return ''
    try:
        nombre = nombre_para_comparar(urlsplit(texto if '://' in texto else f'//{texto}').hostname)
    except ValueError:          # una IPv6 entre corchetes mal escrita
        return ''
    return nombre if NOMBRE_DE_MAQUINA.fullmatch(nombre) or como_ip(nombre) is not None else ''


def puertos_que_busca():
    """Los puertos que busca el escáner (los de Ajustes; vacío: los más comunes). Ninguno si el texto de Ajustes no
    se entiende (entonces el escáner tampoco busca nada)."""
    from escaner.puertos import lista_de_puertos
    from nucleo.models import Ajustes
    try:
        return lista_de_puertos(Ajustes.actuales().puertos_escaner)
    except ValueError:
        return []


def en_los_puertos(campo, puertos):
    """Q de «el campo es uno de esos puertos», con los seguidos en un rango (1-1024 es una condición, no 1024); None
    si no hay ninguno."""
    tramos = []
    for p in sorted(set(puertos)):
        if tramos and p == tramos[-1][1] + 1:
            tramos[-1][1] = p
        else:
            tramos.append([p, p])
    sueltos = [p for a, b in tramos if b - a < 2 for p in range(a, b + 1)]
    condiciones = [Q(**{f'{campo}__range': (a, b)}) for a, b in tramos if b - a >= 2]
    if sueltos:
        condiciones.append(Q(**{f'{campo}__in': sueltos}))
    q = None
    for c in condiciones:
        q = c if q is None else q | c
    return q


class DespliegueQuerySet(models.QuerySet):
    def con_responde(self):
        """Cada despliegue con su «¿Responde?» (responde: si / no / sin_datos), calculado en la misma consulta (sin
        una por fila), con lo que ha visto el escáner de puertos (solo TCP) en las IPs de su máquina:
        - Sí: ve ese puerto abierto (Nuevo o Confirmado) en alguna de ellas;
        - No: ya ha visto algún puerto en esa máquina (abierto o cerrado), el del despliegue es de los que busca y no
          está abierto (no lo ha visto nunca, o lo vio y se cerró);
        - Sin datos: lo demás (sin puerto, sin IPs, nada visto nunca en ella o un puerto que el escáner no busca)."""
        from red.models import EstadoPuerto, Protocolo, PuertoAbierto
        vistos = PuertoAbierto.objects.filter(ip__maquina=OuterRef('maquina'), protocolo=Protocolo.TCP)
        casos = [When(Exists(vistos.filter(puerto=OuterRef('puerto')).exclude(estado=EstadoPuerto.CERRADO)),
                      then=Value(Responde.SI.value))]
        busca = en_los_puertos('puerto', puertos_que_busca())
        if busca is not None:
            casos.append(When(Q(Exists(vistos)) & busca, then=Value(Responde.NO.value)))
        return self.annotate(responde=Case(*casos, default=Value(Responde.SIN_DATOS.value),
                                           output_field=models.CharField()))


@seguir()
class Despliegue(Base):
    """En qué máquina está una aplicación, en qué entorno, con qué función y en qué puerto."""
    aplicacion = models.ForeignKey(Aplicacion, models.CASCADE, related_name='despliegues', verbose_name='aplicación')
    maquina = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='despliegues', verbose_name='máquina')
    entorno = models.CharField('entorno', max_length=20, choices=Entorno.choices, default=Entorno.PRODUCCION)
    funcion = models.CharField('función', max_length=100, blank=True,
                               help_text='El papel de esa máquina en la aplicación (Frontal web, Base de datos...).')
    # no se borra un software sobre el que corre algo: el despliegue se quedaría a medias sin que nadie lo vea
    sobre = models.ForeignKey('Software', models.PROTECT, null=True, blank=True, related_name='despliegues',
                              verbose_name='sobre', help_text='El software sobre el que corre en esa máquina.')
    puerto = models.PositiveIntegerField('puerto', null=True, blank=True,
                                         validators=[MinValueValidator(1), MaxValueValidator(65535)])
    notas = models.CharField('notas', max_length=200, blank=True)

    objects = DespliegueQuerySet.as_manager()

    URL = 'despliegues'
    ICONO = 'ti-server-bolt'
    RELACIONADOS = ('aplicacion', 'maquina', 'sobre')
    # exporta_global: lo que ya está no se repite (la clave única, con la función sin mayúsculas: despliegue_unico)
    CLAVE_NATURAL = ('aplicacion', 'maquina', 'entorno', 'funcion')
    # se exporta y no se importa: se calcula (para_exportar lo lee para todas las filas en la misma consulta)
    SOLO_EXPORTACION = [('¿Responde?', 'responde_texto')]
    COLORES_RESPONDE = {'si': 'green', 'no': 'red', 'sin_datos': 'secondary'}

    class Meta:
        ordering = ['aplicacion__nombre', 'funcion', 'maquina__nombre']
        verbose_name = 'despliegue'
        verbose_name_plural = 'despliegues'
        constraints = [models.UniqueConstraint(
            'aplicacion', 'maquina', 'entorno', Lower('funcion'), name='despliegue_unico',
            violation_error_message='Esa aplicación ya está en esa máquina con esa función y en ese entorno.')]

    def __str__(self):
        return f'{self.aplicacion} en {self.maquina}'

    def color_funcion(self):
        return FUNCIONES_HABITUALES.get(self.funcion.strip().lower(), 'secondary')

    @classmethod
    def para_exportar(cls, qs):
        return qs.con_responde()

    def valor_responde(self):
        """Sí / No / Sin datos: el que trae de con_responde() o, si no viene de ahí, calculado ahora."""
        if 'responde' not in self.__dict__:
            self.responde = (type(self).objects.filter(pk=self.pk).con_responde().values_list('responde', flat=True)
                             .first() or Responde.SIN_DATOS.value)
        return self.responde

    @property
    def responde_texto(self):
        return Responde(self.valor_responde()).label

    def color_responde(self):
        return self.COLORES_RESPONDE[self.valor_responde()]

    def no_responde(self):
        """El aviso de la ficha de la aplicación: «srv-web01:443 no responde» (solo con No)."""
        return self.valor_responde() == Responde.NO

    @classmethod
    def funciones_usadas(cls):
        """Las funciones que ya se usan, sin repetir las que solo cambian en mayúsculas (de cada una, como se escribe
        más veces) y en orden alfabético: lo que sugiere el formulario y ofrece el filtro."""
        cuentas = (cls.objects.exclude(funcion='').order_by().values('funcion').annotate(n=Count('id'))
                   .values_list('funcion', 'n'))
        mejor = {}
        for funcion, n in sorted(cuentas, key=lambda x: (-x[1], x[0])):
            mejor.setdefault(funcion.strip().lower(), funcion)
        return [mejor[k] for k in sorted(mejor)]


@seguir()
class Software(Base):
    """El software que se instala en las máquinas (sobre todo en los servidores): Tomcat 9.0.85, PostgreSQL 16..."""
    nombre = models.CharField('nombre', max_length=100)
    version = models.CharField('versión', max_length=50, blank=True)
    fabricante = models.ForeignKey('maquinas.Fabricante', models.PROTECT, null=True, blank=True,
                                   related_name='software', verbose_name='fabricante')
    fin_soporte = models.DateField('fin de soporte', null=True, blank=True,
                                   help_text='Cuando el fabricante deja de darle soporte.')
    licencia = models.ForeignKey('licencias.Licencia', models.SET_NULL, null=True, blank=True,
                                 related_name='software', verbose_name='licencia',
                                 help_text='Si es de pago: la licencia que lo cubre.')
    # lo pone la lectura SNMP o la importación de una auditoría al darlo de alta (escaner/snmp/software.py) y nada lo
    # quita. Con db_default: el código de antes, que no lo conoce, sigue creando software con la base ya migrada
    automatico = models.BooleanField('alta automática', default=False, db_default=False, editable=False,
                                     help_text='Lo dio de alta la lectura SNMP o una auditoría al verlo instalado en '
                                               'un servidor: así lo reconoce, por su nombre y su versión tal cual.')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='software', verbose_name='etiquetas')

    URL = 'software'
    CLAVE_NATURAL = ('nombre', 'version')   # la restricción única es sin distinguir mayúsculas (por expresión)
    ICONO = 'ti-package'
    RELACIONADOS = ('fabricante', 'licencia')
    # se exporta y no se importa, salvo en importa_global (importacion.reglas.ReglaSoftware._automatico)
    SOLO_EXPORTACION = [('Alta automática', 'automatico')]

    class Meta:
        ordering = ['nombre', 'version']
        verbose_name = 'software'
        verbose_name_plural = 'software'
        constraints = [models.UniqueConstraint(Lower('nombre'), Lower('version'), name='software_unico',
                                               violation_error_message='Ese software ya está en el catálogo con esa '
                                                                       'versión.')]

    def __str__(self):
        return f'{self.nombre} {self.version}'.strip()

    @property
    def sin_soporte(self):
        """Su fin de soporte ya ha pasado."""
        return bool(self.fin_soporte and self.fin_soporte < timezone.localdate())


class OrigenSoftware(models.TextChoices):
    A_MANO = 'a_mano', 'A mano'
    IMPORTACION = 'importacion', 'Importación'
    AUTOMATICO = 'automatico', 'Automático'         # la lectura SNMP
    AUDITORIA = 'auditoria', 'Auditoría'            # el fichero de una auditoría (importacion/auditoria.py)


# lo que apunta lo que se lee de la máquina (la lectura SNMP o una auditoría), no una persona: es lo que la máquina
# tiene, así que no sale marcado en su formulario ni se quita al guardarlo, y no se cambia de máquina ni de software
LEIDOS = (OrigenSoftware.AUTOMATICO, OrigenSoftware.AUDITORIA)


@seguir('ultima_vez')
class SoftwareInstalado(Base):
    """El software de una máquina, del catálogo: una fila por cada uno (en la máquina se eligen varios)."""
    maquina = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='software_instalado',
                                verbose_name='máquina')
    software = models.ForeignKey(Software, models.PROTECT, related_name='instalaciones', verbose_name='software')
    origen = models.CharField('origen', max_length=20, choices=OrigenSoftware.choices, default=OrigenSoftware.A_MANO,
                              editable=False)
    desde = models.DateField('desde', default=timezone.localdate)
    # solo lo leído (LEIDOS): la última lectura SNMP que lo vio, o el día de la última auditoría que lo traía (no cuenta
    # como cambio en el historial). Con ella o, si está vacía, con «creado», se quita lo automático que deja de verse
    # (escaner/snmp/software.py); lo de una auditoría se quita con la siguiente auditoría de la máquina que no lo trae
    ultima_vez = models.DateTimeField('última vez visto', null=True, blank=True, editable=False)

    URL = 'software-instalado'
    ICONO = 'ti-package'
    RELACIONADOS = ('maquina', 'software')
    # se exportan y no se importan, salvo en importa_global (importacion.reglas.ReglaSoftwareInstalado: _origen y
    # _ultima_vez)
    SOLO_EXPORTACION = [('Origen', 'get_origen_display'), ('Última vez visto', 'ultima_vez')]

    class Meta:
        ordering = ['software__nombre', 'software__version', 'maquina__nombre']
        verbose_name = 'software instalado'
        verbose_name_plural = 'software instalado'
        constraints = [models.UniqueConstraint(fields=['maquina', 'software'], name='software_instalado_unico',
                                               violation_error_message='Esa máquina ya tiene ese software.')]

    def __str__(self):
        return f'{self.software} en {self.maquina}'


def sin_soporte_en(maquina):
    """El software instalado en la máquina que ya no tiene soporte del fabricante, el que lleva más tiempo sin él
    primero: el aviso de su ficha (solo para quien puede ver el catálogo de software)."""
    return list(SoftwareInstalado.objects.filter(maquina=maquina, software__fin_soporte__lt=timezone.localdate())
                .select_related('software').order_by('software__fin_soporte', 'software__nombre', 'software__version'))
